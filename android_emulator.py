"""CLI controls for local Android Studio virtual devices."""

import asyncio
import math
import os
import re
import shutil
import subprocess
import time
from contextlib import AsyncExitStack
from pathlib import Path

from telemetry import distance_metres


def tool(name, sdk):
    filename = name + (".exe" if os.name == "nt" else "")
    folder = "platform-tools" if name == "adb" else "emulator"
    roots = [sdk] if sdk else [
        os.getenv("ANDROID_HOME"), os.getenv("ANDROID_SDK_ROOT"),
        Path.home() / "Library/Android/sdk", Path.home() / "Android/Sdk",
        Path.home() / "AppData/Local/Android/Sdk",
    ]
    for root in roots:
        if root:
            path = Path(root).expanduser() / folder / filename
            if path.is_file():
                return str(path)
    if not sdk and (found := shutil.which(filename)):
        return found
    raise RuntimeError(f"未找到 {name}，请用 --sdk 指定 Android SDK 目录。")


def command(*args, timeout=15):
    try:
        result = subprocess.run(args, capture_output=True, text=True, errors="replace",
                                stdin=subprocess.DEVNULL, timeout=timeout)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(f"{Path(args[0]).name} 命令超时") from error
    output = result.stdout.strip()
    if result.returncode or output.startswith(("KO", "Error:", "Failure [")):
        raise RuntimeError(result.stderr.strip() or output or "Android 命令失败")
    return output


class AndroidEmulator:
    def __init__(self, sdk=None, avd=None, serial=None):
        if serial and not re.fullmatch(r"emulator-\d+", serial):
            raise ValueError("--serial 只接受 Android 模拟器编号，例如 emulator-5554")
        self.sdk, self.avd, self.serial = sdk, avd, serial
        self.adb = tool("adb", sdk)

    def avds(self):
        return command(tool("emulator", self.sdk), "-list-avds").splitlines()

    def devices(self):
        devices = {}
        for line in command(self.adb, "devices").splitlines():
            fields = line.split()
            if len(fields) >= 2 and re.fullmatch(r"emulator-\d+", fields[0]):
                devices[fields[0]] = fields[1]
        return devices

    def select(self):
        ready = []
        for serial, state in self.devices().items():
            if state != "device" or (self.serial and serial != self.serial):
                continue
            if self.avd:
                name = command(self.adb, "-s", serial, "emu", "avd", "name")
                if name.splitlines()[:1] != [self.avd]:
                    continue
            ready.append(serial)
        if len(ready) > 1:
            raise RuntimeError("多台模拟器在线，请用 --serial 或 --avd 指定：" + ", ".join(ready))
        if not ready:
            return False
        self.serial = ready[0]
        return True

    def execute(self, *args, timeout=15):
        if not self.serial:
            raise RuntimeError("尚未选择模拟器")
        return command(self.adb, "-s", self.serial, *args, timeout=timeout)

    def booted(self):
        return self.execute("shell", "getprop", "sys.boot_completed") == "1"

    def start(self):
        if self.serial:
            raise ValueError("启动模拟器请使用 --avd，不指定 --serial")
        names = self.avds()
        if not self.avd and len(names) == 1:
            self.avd = names[0]
        if not self.avd or self.avd not in names:
            raise ValueError("请用 --avd 选择已有虚拟机：" + ", ".join(names))
        process = None
        if not self.select():
            with (Path.home() / ".android" / "realrun-emulator.log").open("ab") as log:
                process = subprocess.Popen(
                    [tool("emulator", self.sdk), "-avd", self.avd],
                    stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                    start_new_session=True)
        deadline = time.monotonic() + 150
        while time.monotonic() < deadline:
            if self.select() and self.booted():
                return
            if process and process.poll() is not None:
                raise RuntimeError("模拟器退出，请检查 ~/.android/realrun-emulator.log")
            time.sleep(1)
        raise RuntimeError("等待开机超时，请检查模拟器窗口")

    def manage(self, args):
        if args.list_avds:
            print("\n".join(self.avds()) or "没有已配置的虚拟机")
            return
        if args.start:
            self.start()
        elif not self.select():
            raise RuntimeError("未找到匹配的在线模拟器，请先使用 --backend android --start")
        if args.stop:
            print(self.execute("emu", "kill"))
            return
        if not self.booted():
            raise RuntimeError("模拟器尚未完成开机")
        name = self.execute("emu", "avd", "name").splitlines()[0]
        version = self.execute("shell", "getprop", "ro.build.version.release")
        print(f"{name} / {self.serial} / Android {version} 已就绪", flush=True)
        if args.sensors:
            print(self.execute("emu", "sensor", "status"))
            features = self.execute("shell", "pm", "list", "features")
            for sensor in ("stepcounter", "stepdetector"):
                supported = f"android.hardware.sensor.{sensor}" in features
                print(sensor, "系统声明支持" if supported else "系统未声明支持")
        elif args.install:
            path = args.install.expanduser().resolve()
            if path.suffix.lower() != ".apk" or not path.is_file():
                raise ValueError("请提供存在的 APK 文件")
            print(self.execute("install", str(path), timeout=180))
        elif args.open:
            package = args.open
            if not re.fullmatch(r"[a-zA-Z]\w*(?:\.[a-zA-Z]\w*)+", package):
                raise ValueError("无效的 Android 包名")
            intent = ("-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER")
            output = self.execute("shell", "cmd", "package", "resolve-activity", "--brief", *intent, package)
            component = next((line for line in output.splitlines()
                              if re.fullmatch(re.escape(package) + r"/[\w.$]+", line)), None)
            if not component:
                raise RuntimeError("没有找到应用启动入口，请确认已安装")
            print(self.execute("shell", "am", "start", "-W", *intent, "-n", component, timeout=45))


def emulator_port(serial):
    match = re.fullmatch(r"emulator-(\d{4})", serial)
    if not match or not 5554 <= int(match[1]) <= 5584 or int(match[1]) % 2:
        raise ValueError("设备编号需为 emulator-5554 至 emulator-5584 的偶数编号。")
    return int(match[1])


def device_axes(gravity, vector):
    """Map runner (forward, left, up) onto device axes, assuming screen toward runner."""
    norm = math.hypot(*gravity)
    if norm < 1e-6:
        raise ValueError("加速度基线接近零，无法确定重力方向")
    x, y, z = up = tuple(v / norm for v in gravity)
    # Prefer device -X as the runner's left. Switch axes for landscape.
    n = math.hypot(y, z)
    forward = (0., z / n, -y / n) if n else (0., 0., -1.)
    a, b, c = forward
    left = (y * c - z * b, z * a - x * c, x * b - y * a)
    return tuple(sum(v * axis for v, axis in zip(vector, row))
                 for row in zip(forward, left, up))


class EmulatorLocation:
    """Reuse one authenticated console connection for the complete route."""

    def __init__(self, serial, token_path=None, clock=None, *, gyro=False, accel=False):
        self.port = emulator_port(serial)
        self.gyro = gyro
        self.accel = accel
        self.original = {}
        self.cleanup = AsyncExitStack()
        self.token_path = Path(token_path) if token_path else Path.home() / ".emulator_console_auth_token"
        self.reader = self.writer = None
        self.clock = clock or time.monotonic
        self.last_fix = None
        self.last_fix_time = None

    async def response(self):
        lines = []
        for _ in range(64):
            data = await asyncio.wait_for(self.reader.readline(), timeout=5)
            if not data:
                raise RuntimeError("模拟器定位连接已断开。")
            line = data.decode("utf-8", errors="replace").strip()
            if line == "OK":
                return "\n".join(lines)
            if line.startswith("KO"):
                raise RuntimeError("模拟器定位命令失败：" + line)
            lines.append(line)
        raise RuntimeError("模拟器返回了无法识别的响应。")

    async def command(self, text):
        self.writer.write((text + "\n").encode("ascii"))
        await self.writer.drain()
        return await self.response()

    async def __aenter__(self):
        try:
            self.reader, self.writer = await asyncio.wait_for(
                asyncio.open_connection("127.0.0.1", self.port), timeout=5)
            greeting = await self.response()
            if "Authentication required" in greeting:
                try:
                    token = self.token_path.read_text(encoding="utf-8").strip()
                except OSError as error:
                    raise RuntimeError("无法读取 Android 模拟器的控制台认证文件。") from error
                if not re.fullmatch(r"[A-Za-z0-9+/=_-]+", token):
                    raise RuntimeError("Android 控制台认证文件格式无效。")
                await self.command("auth " + token)
            for name, enabled in (("gyroscope", self.gyro), ("acceleration", self.accel)):
                if enabled:
                    response = await self.command("sensor get " + name)
                    values = tuple(map(float, response.partition("=")[2].strip().split(":")))
                    if len(values) != 3 or not all(map(math.isfinite, values)):
                        raise RuntimeError(f"模拟器未返回有效的 {name} 读数")
                    self.original[name] = values
            if self.accel:
                device_axes(self.original["acceleration"], (0., 0., 0.))
            for name, values in self.original.items():
                self.cleanup.push_async_callback(self.write_sensor, name, values)
            return self
        except BaseException:
            await self.__aexit__(None, None, None)
            raise

    async def __aexit__(self, *_):
        if not self.writer:
            return
        try:
            async with self.cleanup:
                if self.last_fix is not None:
                    await self.set(*self.last_fix)
        finally:
            self.writer.close()
            try:
                await self.writer.wait_closed()
            except OSError:
                pass

    async def write_sensor(self, name, values):
        if len(values) != 3 or not all(map(math.isfinite, values)):
            raise ValueError(f"无效的 {name} 读数")
        await self.command(f"sensor set {name} " + ":".join(f"{v:.8f}" for v in values))

    async def update_motion(self, motion):
        if motion is None:  # Paused
            for name, values in self.original.items():
                await self.write_sensor(name, values)
            return
        if self.accel:
            gravity = self.original["acceleration"]
            linear = device_axes(gravity, motion.acceleration)
            await self.write_sensor("acceleration", tuple(g + a for g, a in zip(gravity, linear)))
        if self.gyro:
            gyro = device_axes(gravity, motion.gyro) if self.accel else motion.gyro
            await self.write_sensor("gyroscope", gyro)

    async def set(self, latitude, longitude, altitude=0.0):
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180 and math.isfinite(altitude)):
            raise ValueError("无效的经纬度或海拔")
        now = self.clock()
        speed = 0.0
        if self.last_fix and now > self.last_fix_time:
            speed = distance_metres(self.last_fix, (latitude, longitude)) / (now - self.last_fix_time)
        await self.command(f"geo fix {longitude:.8f} {latitude:.8f} {altitude:.4f} 8 {speed * 1.94384449:.6f}")
        self.last_fix = (latitude, longitude, altitude)
        self.last_fix_time = now
