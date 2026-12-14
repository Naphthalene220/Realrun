"""Opt-in Google Android Emulator components, installed outside the application."""
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import stat
import tempfile
import zipfile

from desktop_tools import download_file
from session_control import raise_if_stopped


@dataclass(frozen=True)
class Component:
    name: str
    source: str
    folder: str
    size: int
    checksum: str
    required: tuple[str, ...]

    @property
    def url(self):
        return "https://dl.google.com/android/repository/" + self.source


# Google stable Windows x64 channel. Archive lengths and checksums are pinned from
# repository2-3.xml and sys-img/google_apis/sys-img2-3.xml. Never accept a mirror.
IMAGE = "system-images/android-35/google_apis/x86_64"
COMPONENTS = (
    Component("设备工具", "platform-tools_r37.0.3-win.zip", "platform-tools", 8188601,
              "7fea85bc18d0480bc81d3603952d666f49496e5a", ("adb.exe",)),
    Component("模拟器", "emulator-windows_x64-16970787.zip", "emulator", 456613348,
              "7599293267e61ce67423f87848ff8219da09258b", ("emulator.exe",)),
    Component("Android 15 镜像", "sys-img/google_apis/x86_64-35_r09.zip", IMAGE, 1738815903,
              "0103e6dab21290c4b9d16550a3ce99476f884eef", ("system.img", "vendor.img", "kernel-ranchu")),
)
MARKER = ".realrun-android-35"


def runtime_sdk(storage):
    return Path(storage) / "Android" / "Sdk"


def runtime_ready(sdk):
    return (sdk / MARKER).is_file() and all((sdk / part.folder / name).is_file()
        for part in COMPONENTS for name in part.required)


def check_download_url(url):
    if url not in {part.url for part in COMPONENTS}:
        raise ValueError("Android 组件下载地址与 Google 官方清单不符。")


def verify_archive(path, part):
    if path.stat().st_size != part.size:
        raise ValueError(f"{part.name}下载长度校验失败。")
    # Google's repository uses SHA-1. Verify the pinned value in addition to HTTPS and size.
    digest = hashlib.sha1(usedforsecurity=False)
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            raise_if_stopped()
            digest.update(chunk)
    if digest.hexdigest() != part.checksum:
        raise ValueError(f"{part.name}下载校验失败，请重试。")


def unpack_component(archive, part, stage):
    """Extract only the named component into an empty, private staging directory."""
    target = stage / part.folder
    root = target.name
    total = 0
    with zipfile.ZipFile(archive) as source:
        entries = []
        for entry in source.infolist():
            names = entry.filename.rstrip("/").split("/")
            total += entry.file_size
            if (names[0] != root or stat.S_ISLNK(entry.external_attr >> 16)
                    or any(not token or token in (".", "..") or token.endswith((" ", "."))
                           or ":" in token or "\\" in token or PureWindowsPath(token).is_reserved() for token in names)
                    or total > 6 * 1024**3 or len(entries) > 30000):
                raise ValueError(f"{part.name}压缩包的路径或大小无效。")
            if not entry.is_dir():
                entries.append((entry, target.joinpath(*names[1:])))
        for entry, destination in entries:
            raise_if_stopped()
            destination.parent.mkdir(parents=True, exist_ok=True)
            with source.open(entry) as reader, destination.open("xb") as output:
                while chunk := reader.read(1024 * 1024):
                    raise_if_stopped()
                    output.write(chunk)
    if not all((target / name).is_file() for name in part.required):
        raise ValueError(f"{part.name}不完整，请检查组件版本。")


def check_space(path):
    if shutil.disk_usage(path).free < 12 * 1024**3:
        raise RuntimeError("请为 Android 组件和虚拟手机预留至少 12 GB 可用空间，或使用已有 SDK。")


def prepare_runtime(storage, message=lambda _: None, progress=lambda _n, _total: None):
    """A failed, stopped or partial download must never replace a working SDK."""
    sdk = runtime_sdk(storage)
    if not str(sdk).isascii():
        raise ValueError("当前用户目录含非英文字符，请在设置中指定英文路径下的现有 Android SDK。")
    if sdk.parent.resolve().parent != Path(storage).resolve() or sdk.resolve() != sdk.parent.resolve() / "Sdk":
        raise ValueError("Android 安装路径异常，请选择本机已有的 SDK。")
    if runtime_ready(sdk):
        return sdk
    if sdk.exists():
        raise RuntimeError("准备目录已存在，已保留其中的文件。请检查 Android SDK 路径。")
    sdk.parent.mkdir(parents=True, exist_ok=True)
    check_space(sdk.parent)
    total = sum(part.size for part in COMPONENTS)
    done = 0
    completed = []
    with tempfile.TemporaryDirectory(prefix="setup-", dir=sdk.parent) as temp:
        stage = Path(temp) / "Sdk"
        for part in COMPONENTS:
            raise_if_stopped()
            archive = sdk.parent / Path(part.source).name
            usable = False
            if archive.is_file() and not archive.is_symlink():
                message(f"正在核对已下载的{part.name}…")
                try:
                    verify_archive(archive, part)
                    usable = True
                except ValueError:
                    pass
            if not usable:
                message(f"正在从 Google 下载{part.name}…")
                download_file(part.url, archive, check_download_url, expected_size=part.size,
                              progress=lambda count, _: progress(done + count, total),
                              validate_file=lambda file: verify_archive(file, part))
            done += part.size
            progress(done, total)
            message(f"正在解压{part.name}，已完成下载 {done * 100 // total}%…")
            unpack_component(archive, part, stage)
            completed.append(archive)
        raise_if_stopped()
        (stage / MARKER).write_text("RealRun Android 15\n", encoding="ascii")
        if sdk.exists():
            raise RuntimeError("安装过程中目标目录已出现，请重新检查 SDK。")
        stage.rename(sdk)
    for archive in completed:
        try:
            archive.unlink()
        except OSError:
            pass
    return sdk


def create_profile(home, name):
    """Create a private Android 15 AVD for the optional runtime without a JDK."""
    if not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,99}", name):
        raise ValueError("虚拟设备名称无效。")
    root = Path(home) / "avd"
    root.mkdir(parents=True, exist_ok=True)
    folder = root / (name + ".avd")
    pointer = root / (name + ".ini")
    if folder.exists() or pointer.exists():
        raise RuntimeError("同名虚拟手机已存在，已保留原有数据。请检查虚拟设备名称和目录。")
    settings = {
        "avd.ini.encoding": "UTF-8", "avd.ini.displayname": name,
        "abi.type": "x86_64", "tag.id": "google_apis", "tag.display": "Google APIs",
        "image.sysdir.1": IMAGE.replace("/", os.sep) + os.sep,
        "hw.cpu.arch": "x86_64", "hw.cpu.ncore": "4", "hw.ramSize": "2048",
        "hw.lcd.width": "720", "hw.lcd.height": "1560", "hw.lcd.density": "293",
        "hw.keyboard": "yes", "hw.gps": "yes", "hw.gpu.enabled": "yes", "hw.gpu.mode": "auto",
        "hw.camera.front": "none", "hw.camera.back": "none", "hw.audioInput": "no",
        "disk.dataPartition.size": "6G", "vm.heapSize": "228", "showDeviceFrame": "no",
        "fastboot.forceFastBoot": "yes",
    }
    folder.mkdir()
    config = folder / "config.ini"
    try:
        with config.open("x", encoding="utf-8") as handle:
            handle.writelines(f"{key}={value}\n" for key, value in settings.items())
        with pointer.open("x", encoding="utf-8") as handle:
            handle.write(f"avd.ini.encoding=UTF-8\npath={folder.resolve()}\npath.rel=avd{os.sep}{folder.name}\ntarget=android-35\n")
    except OSError:
        config.unlink(missing_ok=True)
        folder.rmdir()
        raise
