import argparse
import math
from contextlib import nullcontext
from pathlib import Path

from ios_session import check_device, clear_ios, run_async, run_ios
from motion import Motion
from run import follow_route
from session_control import RunStopped
from util.route import load_route


class OfflineLocation:
    async def set(self, latitude, longitude):
        pass


async def main():
    parser = argparse.ArgumentParser(description="iOS / Android 模拟器路线回放与运动数据测试")
    parser.add_argument("--backend", choices=["ios", "iap2loc", "android"], default="ios", help="默认 ios")
    parser.add_argument("--wait-start", action="store_true", help="蓝牙保持起点和海拔，按回车后起跑")
    parser.add_argument("--iap2loc-port", type=int, help="本机 iap2loc Web 端口（默认 8737）")
    parser.add_argument("--sdk", type=Path, help="Android SDK 根目录")
    target_device = parser.add_mutually_exclusive_group()
    target_device.add_argument("--avd", help="虚拟设备名称")
    target_device.add_argument("--serial", help="在线模拟器编号，如 emulator-5554")
    parser.add_argument("--gyro", action=argparse.BooleanOptionalAction, help="Android 回放默认开启，向 Android 模拟器发送三轴陀螺仪测试数据")
    parser.add_argument("--accel", action=argparse.BooleanOptionalAction, help="Android 回放默认开启，向 Android 模拟器发送含重力的三轴加速度")
    parser.add_argument("--live", action=argparse.BooleanOptionalAction, help="每秒打印模拟步数、海拔及三轴运动数据（默认关闭）")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="检查 iOS 隧道、蓝牙订阅或 Android 模拟器状态")
    mode.add_argument("--list-avds", action="store_true", help="列出 Android 虚拟机")
    mode.add_argument("--start", action="store_true", help="启动或复用 Android 虚拟机")
    mode.add_argument("--stop", action="store_true", help="关闭模拟器，保留数据")
    mode.add_argument("--install", type=Path, help="安装 APK")
    mode.add_argument("--open", metavar="PACKAGE", help="打开指定包名的应用")
    mode.add_argument("--sensors", action="store_true", help="列出模拟器的传感器")
    mode.add_argument("--clear", action="store_true", help="请求恢复真实定位")
    mode.add_argument("--dry-run", action="store_true", help="离线加速回放，不连接设备")
    duration = parser.add_mutually_exclusive_group()
    duration.add_argument("-m", "--minutes", type=int, help="最长运行分钟数")
    duration.add_argument("--seconds", type=int, help="最长运行秒数")
    parser.add_argument("--route", type=Path, help="覆盖配置中的路线")
    parser.add_argument("--altitude", type=float, metavar="METRES",
                        help="固定全程海拔（米），支持离线、iap2loc 和 Android 模拟器")
    parser.add_argument("--csv", type=Path, help="保存本地模拟数据，文件必须不存在")
    args = parser.parse_args()
    android = args.backend == "android"
    bluetooth = args.backend == "iap2loc"
    if args.wait_start and (not bluetooth or args.dry_run or args.check or args.clear):
        parser.error("--wait-start 仅适用于 iap2loc 蓝牙回放")
    if args.iap2loc_port is not None and (not bluetooth or not 1 <= args.iap2loc_port <= 65535):
        parser.error("--iap2loc-port 需要 --backend iap2loc 和 1–65535 的端口号")
    sensor_flags = args.gyro is not None or args.accel is not None
    management = any((args.list_avds, args.start, args.stop, args.install, args.open, args.sensors))
    if not android and (management or args.sdk or args.avd or args.serial or sensor_flags):
        parser.error("Android 选项需要 --backend android")
    if android and args.clear:
        parser.error("--clear 仅适用于 iOS，模拟器回放结束后停在最后一点")
    if (args.check or args.clear or management) and any(
            (args.route, args.csv, args.altitude is not None, args.seconds is not None,
             args.minutes is not None, args.live is not None, sensor_flags)):
        parser.error("设备管理与路线回放参数不能混用")
    if args.altitude is not None:
        if not math.isfinite(args.altitude):
            parser.error("--altitude 必须是有限数值（米）")
        if args.backend == "ios" and not args.dry_run:
            parser.error("USB 接口只能发送经纬度。请使用 --backend iap2loc 或 --dry-run。")
    if (args.gyro or args.accel) and args.dry_run:
        parser.error("--dry-run 只在本地计算运动数据，不能使用 --gyro 或 --accel 发送")
    if android and not args.dry_run:
        from android_emulator import AndroidEmulator, EmulatorLocation
        device = AndroidEmulator(args.sdk, args.avd, args.serial)
        device.manage(args)
        if management or args.check:
            return
        args.gyro = args.gyro is not False
        args.accel = args.accel is not False
    elif bluetooth and not args.dry_run:
        from iap2loc import BluetoothLocation
        location = BluetoothLocation(args.iap2loc_port or 8737)
        if args.clear:
            return await location.clear()
        if args.check:
            return await location.check()
    elif args.check:
        return await check_device()
    if args.clear:
        return await clear_ios()

    from config import config
    seconds = args.seconds if args.seconds is not None else (args.minutes or 0) * 60
    variation = getattr(config, "speedVariation", {}) or {}
    target = float(variation.get("targetDistance", 4000))
    if seconds < 0 or args.seconds == 0:
        parser.error("时长应为正数，-m 0 表示不限时")
    if not math.isfinite(target) or target < 0 or (not seconds and not target):
        parser.error("目标距离必须为非负有限值，距离为 0 时需指定时长")
    speed = float(config.v)
    if not math.isfinite(speed) or speed <= 0:
        parser.error("速度必须是正的有限值")
    route = load_route(args.route or Path(config.routeConfig))
    with (args.csv.open("x", newline="", encoding="utf-8") if args.csv else nullcontext()) as stream:
        motion = Motion(stream, speed, fixed_altitude=args.altitude, **getattr(config, "motion", {}))
        motion.live = bool(args.live)
        options = (route, speed, seconds or None, variation, motion)
        if args.dry_run:
            print("离线回放，不连接设备")
            await follow_route(OfflineLocation(), *options, offline=True)
        elif bluetooth:
            print("通过 iap2loc 回放位置和海拔。结束或中断时自动断开本次蓝牙定位会话。", flush=True)
            async with location:
                await follow_route(location, *options, with_altitude=True,
                                   before_start=location.hold_start if args.wait_start else None)
        elif android:
            print("模拟器接收 GPS 和海拔，步数仅本地统计，结束后停在最后一点。", flush=True)
            async with EmulatorLocation(device.serial, gyro=args.gyro, accel=args.accel) as location:
                await follow_route(location, *options, with_altitude=True,
                                   on_motion=location.update_motion if args.gyro or args.accel else None)
        else:
            print("仅经纬度发送到设备，海拔、步数和运动传感器数据只在本地模拟", flush=True)
            await run_ios(*options)
        print(motion.summary())


if __name__ == "__main__":
    try:
        run_async(main())
    except (RunStopped, KeyboardInterrupt):
        print("操作已停止", flush=True)
    except (OSError, ValueError, RuntimeError) as error:
        raise SystemExit(f"运行失败：{error}") from error
