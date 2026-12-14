"""A stable Android home and AVD, shared by startup, app login and route jobs."""

import asyncio
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

from android_emulator import AndroidEmulator, find_tool, sdk_roots
from android_performance import optimize_display, prepare_new_display
from android_runtime import create_profile, runtime_ready
from desktop_tools import APPS
from external_process import external_run
from session_control import raise_if_stopped


DEFAULT_AVD = "RealRun_Android15"


def installed_sdk(configured=""):
    suffix = ".exe" if os.name == "nt" else ""
    return next((root.resolve() for root in sdk_roots(configured)
                 if (root / "emulator" / ("emulator" + suffix)).is_file()
                 and (root / "platform-tools" / ("adb" + suffix)).is_file()), None)


def avd_manager(sdk):
    tools = sdk / "cmdline-tools"
    latest = tools / "latest" / "bin" / "avdmanager.bat"
    if latest.is_file():
        return latest
    versions = [path for path in tools.glob("*/bin/avdmanager.bat")
                if re.fullmatch(r"\d+(?:\.\d+)*", path.parents[1].name)]
    return max(versions, key=lambda item: tuple(map(int, item.parents[1].name.split("."))), default=latest)


def java_environment():
    environment = os.environ.copy()
    configured = environment.get("JAVA_HOME")
    if configured and (Path(configured) / "bin" / "java.exe").is_file():
        return environment
    bundled = Path(environment.get("ProgramFiles", "C:/Program Files")) / "Android" / "Android Studio" / "jbr"
    if (bundled / "bin" / "java.exe").is_file():
        environment["JAVA_HOME"] = str(bundled)
    elif shutil.which("java"):
        environment.pop("JAVA_HOME", None)
    else:
        raise RuntimeError("首次创建虚拟手机需要 Java。请安装 JDK 17 或带有 Java 运行环境的 Android Studio。")
    return environment


def environment_info(settings):
    """Cheap local checks for the setup page. Never starts adb or boots an AVD."""
    avd = settings.get("avd") or DEFAULT_AVD
    info = {"sdk": "", "home": "", "avd": avd, "created": False, "ready": False, "hint": ""}
    try:
        sdk = installed_sdk(settings.get("sdk"))
        if not sdk:
            info["hint"] = "请选择含 Emulator 和 Platform-Tools 的 Android SDK 目录。"
            return info
        root = Path(settings.get("android_home") or sdk.parent / "RealRunTest").expanduser().resolve()
        info.update(sdk=str(sdk), home=str(root))
        if not str(root).isascii():
            info["hint"] = "请选择英文路径作为虚拟手机数据目录。"
            return info
        info["created"] = (root / "avd" / (avd + ".ini")).is_file()
        if info["created"]:
            info["hint"] = "已有虚拟手机，打开应用或开始定位时自动连接。"
        elif runtime_ready(sdk):
            info["hint"] = "Android 组件已就绪，首次使用时会自动创建虚拟手机。"
        else:
            missing = []
            if not avd_manager(sdk).is_file():
                missing.append("Command-line Tools")
            image = sdk / "system-images" / "android-35" / "google_apis" / "x86_64" / "system.img"
            if not image.is_file():
                missing.append("Android 15 Google APIs x86_64 镜像")
            if missing:
                info["hint"] = "首次创建虚拟手机还需要 " + "、".join(missing) + "。"
                return info
            java_environment()
            info["hint"] = "环境已就绪，首次打开时将自动创建虚拟手机。"
        info["ready"] = True
    except (OSError, ValueError, RuntimeError) as error:
        info["hint"] = str(error)
    return info


def configure(settings):
    sdk = installed_sdk(settings.get("sdk"))
    if not sdk:
        find_tool("emulator", settings.get("sdk"))
        find_tool("adb", settings.get("sdk"))
        raise RuntimeError("请在设置中选择同时包含 emulator 和 platform-tools 的 Android SDK 目录。")
    root = Path(settings.get("android_home") or sdk.parent / "RealRunTest").expanduser().resolve()
    if not str(root).isascii():
        raise ValueError("虚拟手机数据目录请使用英文路径，例如 D:\\Android\\RealRunTest。")
    for name in ("avd", "state", "discovery"):
        (root / name).mkdir(parents=True, exist_ok=True)
    values = {"ANDROID_HOME": str(sdk), "ANDROID_USER_HOME": str(root), "ANDROID_EMULATOR_HOME": str(root),
              "ANDROID_AVD_HOME": str(root / "avd"), "ANDROID_EMULATOR_DISCOVERY_DIR": str(root / "discovery")}
    os.environ.update(values)
    return sdk, root


def running_device(device, settings):
    """Identify an existing AVD before starting or stopping anything on a shared SDK."""
    avd = settings.get("avd") or DEFAULT_AVD
    conflict = None
    for serial, _ in device.devices():
        if device.serial and serial != device.serial:
            continue
        candidate = AndroidEmulator(device.sdk, serial)
        try:
            response = candidate.command("emu", "avd", "name", timeout=5).splitlines()
        except RuntimeError:
            if device.serial:
                raise RuntimeError(f"无法确认 {serial} 的虚拟设备名称，请等待设备就绪后重试。")
            continue
        name = response[0].strip() if response else ""
        if not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,99}", name) or name == "OK":
            if device.serial:
                raise RuntimeError(f"无法确认 {serial} 的虚拟设备名称。")
            continue
        if name != avd and (not device.serial or settings.get("avd")):
            if device.serial:
                raise RuntimeError(f"{serial} 已被 {name} 占用，与所选设备 {avd} 不一致。")
            continue
        try:
            verify_device_home(candidate, settings, name)
        except RuntimeError as error:
            if device.serial:
                raise
            conflict = error
            continue
        return candidate, name
    if conflict:
        raise conflict
    return None


def verify_device_home(device, settings, avd):
    expected_root = settings.get("android_home") or Path(device.sdk).parent / "RealRunTest"
    expected = Path(expected_root).expanduser() / "avd" / (avd + ".avd")
    path = device.command("emu", "avd", "path", timeout=5).splitlines()
    if not path or Path(path[0].strip()).resolve() != expected.resolve():
        raise RuntimeError("虚拟手机数据目录与当前设置不一致。请检查设备编号和数据目录。")


def ensure_device(settings, message=lambda _: None):
    sdk, root = configure(settings)
    avd = settings.get("avd") or DEFAULT_AVD
    if not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,99}", avd):
        raise ValueError("AVD 名称请以英文字母、数字、下划线或连字符开头，长度不超过 100。")
    device = AndroidEmulator(str(sdk), settings.get("serial") or None)
    existing = running_device(device, settings)
    if existing:
        candidate, name = existing
        try:
            candidate.check()
        except RuntimeError:
            message("已找到正在启动的虚拟手机，正在等待开机…")
            asyncio.run(candidate.wait_until_ready(name, message))
        raise_if_stopped()
        optimize_display(candidate, message)
        return candidate
    raise_if_stopped()
    available = device.avds()
    if avd not in available and runtime_ready(sdk):
        message("正在创建本机 Android 15 虚拟手机…")
        create_profile(root, avd)
    elif avd not in available:
        image = sdk / "system-images" / "android-35" / "google_apis" / "x86_64"
        manager = avd_manager(sdk)
        if not image.is_dir() or not manager.is_file():
            raise RuntimeError("请先安装 Android SDK 的 cmdline-tools 与 Android 15 Google APIs x86_64 镜像，然后在设置中选择 SDK。")
        message("正在创建固定虚拟手机…")
        result = external_run([str(manager), "create", "avd", "--name", avd, "--package", "system-images;android-35;google_apis;x86_64", "--device", "pixel_5"],
                              input="no\n", capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), env=java_environment())
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or result.stdout.strip() or "创建虚拟手机失败，请检查 JDK。")
        config = root / "avd" / (avd + ".avd") / "config.ini"
        if config.resolve().is_relative_to(root.resolve()) and prepare_new_display(config):
            message("已为新虚拟手机设置轻量渲染分辨率。")
    raise_if_stopped()
    message("正在启动虚拟手机，等待 Android 开机…")
    asyncio.run(device.start(avd, headless=True, graphics=settings.get("android_gpu") or "auto", message=message))
    verify_device_home(device, settings, avd)
    device.check()
    optimize_display(device, message)
    return device


def app_inventory(device):
    installed = set(device.command("shell", "pm", "list", "packages").splitlines())
    result = {}
    for key, app in APPS.items():
        exists = "package:" + app["package"] in installed
        version = ""
        if exists:
            try:
                package = device.command("shell", "dumpsys", "package", app["package"], "|", "grep", "-m", "1", "versionName=")
            except RuntimeError:
                # A package may have no versionName. Its presence was determined by pm.
                package = ""
            match = re.search(r"\bversionName=([^\s]+)", package)
            version = match[1] if match else ""
        result[key] = {"name": app["name"], "package": app["package"], "installed": exists, "version": version}
    return result


def stop_device(device, settings, message):
    result = device.command("emu", "avd", "name").splitlines()
    avd = result[0].strip() if result else ""
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", avd):
        raise RuntimeError("无法确认当前虚拟设备名称，已取消重启。")
    if (not settings.get("serial") or settings.get("avd")) and avd != (settings.get("avd") or DEFAULT_AVD):
        raise RuntimeError("当前虚拟设备与所选设备不一致，已取消重启。")
    if settings.get("serial") and device.serial != settings["serial"]:
        raise RuntimeError("当前虚拟设备编号与所选设备不一致，已取消操作。")
    raise_if_stopped()
    verify_device_home(device, settings, avd)
    message("正在关闭所选虚拟手机，保留应用数据…")
    device.command("emu", "kill")
    begin = time.monotonic()
    while time.monotonic() - begin < 45:
        raise_if_stopped()
        if device.serial not in dict(device.devices()) and time.monotonic() - begin >= 4:
            return avd
        time.sleep(.5)
    else:
        raise RuntimeError("虚拟手机未能及时退出，请稍后重试。")


def _selected_device(settings):
    sdk, _ = configure(settings)
    return running_device(AndroidEmulator(str(sdk), settings.get("serial") or None), settings)


def shutdown_device(settings, message=lambda _: None):
    selected = _selected_device(settings)
    if not selected:
        return False
    device, name = selected
    stop_device(device, {**settings, "avd": name}, message)
    return True


def restart_device(settings, message=lambda _: None):
    selected = _selected_device(settings)
    if not selected:
        return ensure_device(settings, message)
    device, _ = selected
    avd = stop_device(device, settings, message)
    raise_if_stopped()
    message("正在使用新的性能设置启动虚拟手机…")
    asyncio.run(device.start(avd, headless=True, graphics=settings.get("android_gpu") or "auto", message=message))
    verify_device_home(device, settings, avd)
    device.check()
    optimize_display(device, message)
    return device


def foreground_status(device, key):
    """Recognize a few explicit blockers without reading accounts, screen text or tokens."""
    package = APPS[key]["package"]
    windows = device.command("shell", "dumpsys", "window", "displays")
    focus = next((line for line in windows.splitlines() if "mCurrentFocus=" in line), "")
    match = re.search(r"(?:^|\s)" + re.escape(package) + r"/([\w.$]+)", focus)
    if match:
        activity = match[1].split(".")[-1].lower()
        if "splash" in activity:
            return "starting"
        if any(word in activity for word in ("privacy", "agreement", "consent")):
            return "privacy"
        if any(word in activity for word in ("login", "signin", "sign_in", "password", "accountverify")):
            return "login"
        return "foreground"
    if "GrantPermissionsActivity" in focus:
        activities = device.command("shell", "dumpsys", "activity", "activities")
        caller = re.search(r"launchedFromPackage=(\S+)", activities)
        if caller and caller[1] == package:
            return "permission"
    return None


def _launch(device, app):
    package = app["package"]
    launcher = device.command("shell", "cmd", "package", "resolve-activity", "--brief",
                              "-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER", package)
    component = next((line.strip() for line in launcher.splitlines()
                      if re.fullmatch(re.escape(package) + r"/[\w.$]+", line.strip())), None)
    if not component:
        raise RuntimeError(f"无法找到{app['name']}的启动入口，请检查应用是否已完成安装。")
    raise_if_stopped()
    result = device.command("shell", "am", "start", "-a", "android.intent.action.MAIN",
                            "-c", "android.intent.category.LAUNCHER", "-f", "0x10200000",
                            "-n", component, timeout=15)
    if "Error" in result or "Exception" in result or "Status: timeout" in result:
        raise RuntimeError(f"{app['name']}启动失败。{result[:300]}")


def open_app(device, key):
    if key not in APPS:
        raise ValueError("未知应用。")
    app = APPS[key]
    # Launching MAIN again can discard a selected mini program or a sign-in flow.
    status = foreground_status(device, key)
    if status and status != "starting":
        return status
    if not status:
        _launch(device, app)
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        raise_if_stopped()
        status = foreground_status(device, key)
        if status and status != "starting":
            return status
        time.sleep(.4)
    raise RuntimeError(f"{app['name']}未出现在前台，请打开手机窗口查看系统提示后重试。")
