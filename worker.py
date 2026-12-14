import argparse
import asyncio
import multiprocessing
import os
import sys
from pathlib import Path

from app_info import APP_VERSION
from app_settings import DEFAULTS, ROUTES, validate_run
from session_control import RunStopped, raise_if_stopped


def apply_profile(variation, profile, distance_km=None):
    result = dict(variation or {})
    if distance_km is not None:
        result["targetDistance"] = float(distance_km) * 1000
    if profile:
        for key in ("cvPercent", "correlationTime", "fatiguePercent", "lapPercent"):
            result.pop(key, None)
        result["profile"] = profile
    return result


def diagnose_runtime():
    """Check frozen imports and route data offline without connecting to any device."""
    from driver.connect import get_usbmux_lockdownclient
    from pymobiledevice3.cli.lockdown import async_cli_start_tunnel
    from pymobiledevice3.remote.userspace_tunnel import UserspaceRsdTunnel
    from pymobiledevice3.services.mobile_image_mounter import auto_mount
    from pymobiledevice3.services.dvt.instruments.dvt_provider import DvtProvider
    from pymobiledevice3.services.dvt.instruments.location_simulation import LocationSimulation
    from android_workspace import ensure_device
    from util.route import load_route
    root = Path(__file__).resolve().parent
    for name in ROUTES:
        if len(load_route(root / name)) < 2:
            raise ValueError(f"路线数据不完整：{name}")
    print(f"RealRun {APP_VERSION} · iOS / Android 依赖加载成功，{len(ROUTES)} 条路线可用。")


async def check_device():
    from ios_session import check_device as check_ios
    await check_ios()


async def mount_image():
    from ios_session import mount_image as mount_ios
    await mount_ios()


async def start_tunnel():
    from pymobiledevice3.cli.lockdown import async_cli_start_tunnel
    from pymobiledevice3.lockdown import create_using_usbmux

    await async_cli_start_tunnel(await create_using_usbmux(), script_mode=True)


def run_main(args):
    import config
    from ios_session import run_async, run_ios
    from util.route import load_route

    route_path = (Path(__file__).resolve().parent / args.route).resolve()
    loc = load_route(route_path)
    variation = apply_profile(getattr(config.config, "speedVariation", {}), args.profile, args.distance_km)
    duration = args.minutes * 60 if args.minutes > 0 else None
    run_async(run_ios(loc, args.speed, duration, variation))


async def android_action(args):
    from android_emulator import AndroidEmulator, run_android

    if args.start_emulator and args.headless and (args.android_home or not args.avd or args.managed):
        from android_workspace import ensure_device
        settings = {"sdk": args.sdk, "avd": args.avd, "serial": args.serial,
                    "android_home": args.android_home, "android_gpu": args.gpu}
        device = await asyncio.to_thread(ensure_device, settings, lambda text: print(text, flush=True))
        print("Android 模拟器已就绪：" + device.serial, flush=True)
        return

    device = AndroidEmulator(args.sdk or None, args.serial or None)
    if args.list_android:
        devices = await asyncio.to_thread(device.devices)
        print("Android 模拟器：" + ("、".join(f"{serial} ({state})" for serial, state in devices) or "无"), flush=True)
        try:
            print("可用 AVD：" + ("、".join(await asyncio.to_thread(device.avds)) or "无，请先创建虚拟设备"), flush=True)
        except RuntimeError as error:
            print(str(error), flush=True)
    elif args.start_emulator:
        from android_performance import optimize_display
        print("Android 模拟器已就绪：" + await device.start(args.avd, headless=args.headless, graphics=args.gpu), flush=True)
        await asyncio.to_thread(optimize_display, device, lambda text: print(text, flush=True))
    elif args.install_apk:
        print(await asyncio.to_thread(device.install_apk, args.install_apk), flush=True)
        print("APK 安装完成。请在模拟器内打开应用并登录。", flush=True)
    elif args.check:
        print("Android 模拟器已就绪：" + await asyncio.to_thread(device.check), flush=True)
    elif args.hold_point:
        from functools import partial
        from android_emulator import EmulatorLocation
        from fixed_location import hold_point

        serial = await asyncio.to_thread(device.check)
        async with EmulatorLocation(serial) as location:
            await hold_point(partial(location.set, stationary=True), args.hold_point,
                             check_connection=location.check_connection)
    elif args.run:
        import config
        from util.route import load_route

        route_path = (Path(__file__).resolve().parent / args.route).resolve()
        loc = load_route(route_path)
        variation = apply_profile(getattr(config.config, "speedVariation", {}), args.profile, args.distance_km)
        await run_android(loc, args.speed, args.minutes, variation, args.sdk, args.serial)
    else:
        raise ValueError("Android 模式支持 --check、--run、--list-android、--start-emulator、--install-apk。")


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    parser = argparse.ArgumentParser()
    parser.add_argument("--version", action="version", version=APP_VERSION)
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--diagnose-runtime", action="store_true", help="离线检查设备依赖和内置路线")
    actions.add_argument("--tunnel", action="store_true")
    actions.add_argument("--check", action="store_true")
    actions.add_argument("--mount", action="store_true")
    actions.add_argument("--clear-location", action="store_true", help="重新连接 iPhone 或 iPad 并清除模拟定位")
    actions.add_argument("--run", action="store_true")
    actions.add_argument("--hold-point", type=Path, help=argparse.SUPPRESS)
    actions.add_argument("--list-android", action="store_true")
    actions.add_argument("--start-emulator", action="store_true")
    actions.add_argument("--install-apk", metavar="APK")
    parser.add_argument("--backend", choices=("ios", "android"), default="ios")
    parser.add_argument("--sdk", default="")
    parser.add_argument("--android-home", default="", help="无窗口启动时复用桌面版的虚拟设备数据目录")
    parser.add_argument("--managed", action="store_true", help="从桌面版的虚拟手机目录创建或连接设备")
    parser.add_argument("--serial", default="")
    parser.add_argument("--avd", default="")
    parser.add_argument("--headless", action="store_true", help="启动 Android 模拟器时不显示窗口")
    parser.add_argument("--gpu", choices=("auto", "host", "swiftshader"), default="auto", help="Android 图形模式，默认自动选择显卡加速")
    parser.add_argument("--events", action="store_true", help="输出桌面工作台使用的结构化位置事件")
    parser.add_argument("--route", default="ZJGroute.txt")
    parser.add_argument("--speed", type=float, default=float(DEFAULTS["speed"]))
    parser.add_argument("--profile", default=None)
    parser.add_argument("--minutes", type=int, default=30)
    parser.add_argument("--distance-km", type=float, help="目标公里数，0 表示仅按时长停止，省略时沿用配置文件")
    args = parser.parse_args()
    if (args.managed or args.android_home) and not (args.backend == "android" and args.start_emulator and args.headless):
        parser.error("--managed 和 --android-home 需要同时启用 --backend android --start-emulator --headless")
    if args.events:
        os.environ["IOSREALRUN_EVENTS"] = "1"
    try:
        validate_run(args.speed, args.minutes, args.distance_km)
        raise_if_stopped()
        if args.diagnose_runtime:
            diagnose_runtime()
        elif args.backend == "android":
            asyncio.run(android_action(args))
        elif args.list_android or args.start_emulator or args.install_apk:
            parser.error("Android 操作需要 --backend android")
        elif args.tunnel:
            asyncio.run(start_tunnel())
        elif args.check:
            from ios_session import run_async
            run_async(check_device())
        elif args.mount:
            from ios_session import run_async
            run_async(mount_image())
        elif args.clear_location:
            from ios_session import clear_ios, run_async
            run_async(clear_ios())
        elif args.hold_point:
            from ios_session import hold_ios, run_async
            run_async(hold_ios(args.hold_point))
        elif args.run:
            run_main(args)
        else:
            parser.error("需要指定 --check、--mount 或 --run")
    except RunStopped:
        print("操作已停止", flush=True)
    except KeyboardInterrupt:
        print("操作已取消", flush=True)
        raise SystemExit(130)
    except Exception as error:
        print(f"错误：{error}", flush=True)
        raise SystemExit(1)


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
