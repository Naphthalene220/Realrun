"""Desktop jobs and state. The web UI and CLI tests use the same controller."""

from collections import deque
from bisect import bisect_right
from dataclasses import asdict
from datetime import datetime, timezone
import json
import ctypes
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
import uuid

from app_info import APP_VERSION
from app_settings import DEFAULTS, ROUTES, data_dir, installer_android_enabled, load_settings, save_json, save_settings, validate_run
from android_emulator import emulator_port
from android_workspace import app_inventory, ensure_device, environment_info, foreground_status, open_app, restart_device
from android_performance import GRAPHICS_MODES, mirror_video_options
from android_runtime import COMPONENTS, prepare_runtime, runtime_sdk
from desktop_tools import APPS, download_app, ensure_scrcpy
from external_process import external_popen, external_run
from fixed_location import load_places, validate_place, validate_point, write_point
from map_search import CAMPUS_HOME
from session_control import PAUSE_FILE_ENV, RunStopped, STOP_FILE_ENV, raise_if_stopped
from telemetry import PREFIX


ROOT = Path(__file__).resolve().parent
APP_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else ROOT
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


def android_state(settings):
    if settings["android_enabled"] == "yes":
        return environment_info(settings)
    return {"sdk": "", "home": "", "avd": "", "created": False, "ready": False, "hint": ""}


def unknown_apps():
    return {key: {"name": app["name"], "installed": None, "version": ""} for key, app in APPS.items()}


def login_prompt(key, status):
    name = APPS[key]["name"]
    if status == "starting":
        return f"{name}仍在启动，请等待应用打开后确认。"
    if status == "permission":
        return f"请在虚拟手机上处理{name}的权限提示，完成登录后继续。"
    if status == "privacy":
        return f"请在{name}中查看隐私协议，完成登录后继续。"
    if status == "login":
        return f"{name}正在显示登录页，请重新登录后继续。"
    if status is None:
        return f"请先将{name}切换到前台，再确认登录。"
    return f"请在虚拟手机上确认已登录{name}，以后将沿用该应用的登录状态。"


class DesktopService:
    def __init__(self, storage=None, headless=False):
        self.storage = Path(storage) if storage else data_dir()
        self.storage.mkdir(parents=True, exist_ok=True)
        self.settings_path = self.storage / "settings.json"
        self.places_path = self.storage / "places.json"
        self.settings = load_settings(self.settings_path, android_default=installer_android_enabled(APP_DIR))
        self.headless = headless
        self.lock = threading.RLock()
        self.thread = self.process = self.mirror = self.phone_thread = None
        self.mirror_generation = 0
        self.login_confirmed = threading.Event()
        self.stop_flag = None
        self.pause_flag = None
        self.point_file = None
        self.stopping = self.closing = False
        self.log_sequence = 0
        self.logs = deque(maxlen=400)
        self.points = []
        self.state = {
            "task": {"status": "idle", "label": "等待操作", "action": ""},
            "device": {"status": "unknown", "serial": "", "label": "设备尚未检查"},
            "apps": unknown_apps(),
            "android": android_state(self.settings),
            "home": dict(CAMPUS_HOME),
            "phone": {"status": "closed"},
            "login": None,
            "update": {"status": "idle"},
            "run": {"id": "", "status": "idle", "cursor": 0, "pointCount": 0, "distance": 0, "elapsed": 0, "speed": 0, "reason": ""},
            "point": {"status": "idle", "target": None, "applied": None},
            "places": load_places(self.places_path),
        }
        self.pick_file = None
        self.request_close = None
        self.open_map_window = None
        self.elevate = None
        self.message("工作台已就绪。")

    def message(self, text):
        text = ANSI.sub("", str(text)).strip()[:6000]
        if not text:
            return
        with self.lock:
            self.log_sequence += 1
            entry = {"id": self.log_sequence, "text": text, "time": datetime.now().strftime("%H:%M:%S")}
            self.logs.append(entry)
            if self.state["task"]["status"] == "busy":
                self.state["task"]["label"] = text[:100]
                transfer = self.state.get("transfer")
                if transfer and not text.startswith(transfer["label"]):
                    self.state.pop("transfer", None)
        try:
            path = self.storage / "desktop.log"
            if path.exists() and path.stat().st_size > 2 * 1024 * 1024:
                path.replace(path.with_suffix(".previous.log"))
            with path.open("a", encoding="utf-8") as output:
                output.write(f"{entry['time']} {text}\n")
        except OSError:
            pass

    def snapshot(self, cursor=0, run_id="", log_cursor=0):
        with self.lock:
            result = json.loads(json.dumps(self.state))
            result.update(version=APP_VERSION, settings=dict(self.settings), busy=self.thread is not None and self.thread.is_alive(), stopping=self.stopping)
            result["capabilities"] = {"nativeWindows": not self.headless, "admin": self.is_admin()}
            result["phoneBusy"] = self.phone_thread is not None and self.phone_thread.is_alive()
            if self.settings["android_enabled"] == "yes":
                result["android"]["setupSize"] = sum(part.size for part in COMPONENTS)
                result["android"]["setupPath"] = str(runtime_sdk(self.storage))
            reset = run_id != self.state["run"]["id"]
            result["run"]["reset"] = reset
            first = 0 if reset else bisect_right(self.points, cursor, key=lambda point: point["sequence"])
            result["run"]["points"] = [dict(point) for point in self.points[first:]]
            result["logs"] = [dict(line) for line in self.logs if line["id"] > log_cursor]
            result["logCursor"] = self.log_sequence
            for key in APPS:
                result["apps"][key]["confirmedAt"] = self.settings.get("login_" + key, "")
            if self.mirror is not None and (code := self.mirror.poll()) is not None:
                result["phone"] = self.state["phone"] = ({"status": "closed"} if code == 0 else
                    {"status": "error", "error": "手机窗口连接中断，可以重新连接。"})
                self.mirror = None
            return result

    def save_preferences(self, values):
        if not isinstance(values, dict) or set(values) - set(DEFAULTS):
            raise ValueError("设置字段无效。")
        with self.lock:
            if (self.thread is not None and self.thread.is_alive()
                    or self.phone_thread is not None and self.phone_thread.is_alive()):
                raise ValueError("请先停止当前任务再修改设置。")
            settings = {**self.settings, **{key: str(value) for key, value in values.items()}}
            if settings["android_enabled"] not in ("yes", "no"):
                raise ValueError("Android 开关设置无效。")
            if values.get("android_enabled") == "no":
                settings["backend"] = "ios"
            elif settings["backend"] == "android":
                settings["android_enabled"] = "yes"
            changed_feature = settings["android_enabled"] != self.settings["android_enabled"]
            validate_run(settings["speed"], settings["minutes"], settings["distance_km"])
            if settings["backend"] not in ("ios", "android") or settings["route"] not in ROUTES or settings["app"] not in APPS:
                raise ValueError("设备类型、应用或路线无效。")
            if settings["profile"] not in ("constant", "steady", "recreational", "variable"):
                raise ValueError("配速档位无效。")
            if settings["launch_app"] not in ("yes", "no"):
                raise ValueError("启动应用设置无效。")
            if settings["android_gpu"] not in GRAPHICS_MODES:
                raise ValueError("Android 图形模式无效。")
            if settings["android_quality"] not in ("balanced", "light"):
                raise ValueError("虚拟手机画质设置无效。")
            if settings["serial"] and ("serial" in values or settings["backend"] == "android"):
                emulator_port(settings["serial"])
            check_android = settings["android_enabled"] == "yes"
            if (check_android or "android_home" in values) and settings["android_home"] and not settings["android_home"].isascii():
                raise ValueError("虚拟手机目录请使用英文路径。")
            if (check_android or "avd" in values) and settings["avd"] and not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,99}", settings["avd"]):
                raise ValueError("虚拟设备名称格式无效。")
            changed_device = any(settings[key] != self.settings[key] for key in ("sdk", "avd", "android_home", "serial"))
            if changed_device:
                settings.update(login_tyys="", login_ding="")
            save_settings(settings, self.settings_path)
            if changed_feature or changed_device or any(key in values for key in ("sdk", "avd", "android_home")):
                self.state["android"] = android_state(settings)
            if changed_device or settings["backend"] != self.settings["backend"]:
                self.state["device"] = {"status": "unknown", "serial": "", "label": "设备尚未检查"}
                self.state["apps"] = unknown_apps()
                self.hide_phone()
            self.settings = settings
        return {"ok": True, "settings": dict(settings)}

    def route(self, name):
        if name not in ROUTES:
            raise ValueError("未知路线。")
        from run import MetricRoute, route_wgs84
        from util.route import load_route
        route = MetricRoute(route_wgs84(load_route(ROOT / name)))
        return {"name": name, "coordinates": [list(point) for point in route.points],
                "length": route.length, "coordinateSystem": "WGS84"}

    def _consume_event(self, event):
        with self.lock:
            if event.get("type") == "point_set":
                state = self.state["point"]
                if state["status"] not in ("starting", "active"):
                    return
                try:
                    revision = int(event["revision"])
                    point = validate_point(event["latitude"], event["longitude"])
                except (KeyError, TypeError, ValueError, OverflowError):
                    return
                previous = state["applied"]["revision"] if state["applied"] else 0
                if previous < revision <= state["target"]["revision"]:
                    state.update(status="active", applied={**point, "revision": revision})
                    if self.settings["backend"] == "ios":
                        self.state["device"].update(status="ready", label="iOS 设备已连接")
                    if not self.stopping:
                        self.state["task"]["label"] = "正在定点定位"
            elif event.get("type") == "location":
                try:
                    fields = {key: float(event[key]) for key in ("latitude", "longitude", "distance", "elapsed", "speed")}
                    sequence = int(event["sequence"])
                except (KeyError, TypeError, ValueError, OverflowError):
                    return
                if not all(math.isfinite(value) for value in fields.values()) or not (-90 <= fields["latitude"] <= 90 and -180 <= fields["longitude"] <= 180):
                    return
                if sequence <= self.state["run"]["cursor"] or min(fields["distance"], fields["elapsed"], fields["speed"]) < 0:
                    return
                point = {"sequence": sequence, **fields}
                if not self.points and self.settings["backend"] == "ios":
                    self.state["device"].update(status="ready", label="iOS 设备已连接")
                self.points.append(point)
                if len(self.points) > 8192:
                    self.points = self.points[::2]
                    if self.points[-1]["sequence"] != sequence:
                        self.points.append(point)
                self.state["run"].update(status="running", cursor=sequence, pointCount=sequence,
                                         distance=fields["distance"], elapsed=fields["elapsed"], speed=fields["speed"],
                                         lastFixAt=time.time())
            elif event.get("type") == "run_state":
                self.state["run"].update(status=event.get("state", "unknown"), reason=event.get("reason", ""))
                if event.get("state") in ("stopped", "paused"):
                    self.state["run"]["speed"] = 0.0
                if not self.stopping and event.get("state") in ("running", "paused"):
                    self.state["task"]["label"] = "路线已暂停" if event["state"] == "paused" else "正在沿路线定位"
                    self.state["run"].pop("lastFixAt", None)

    def _worker(self, arguments):
        command = [str(APP_DIR / "iOSRealRun-worker.exe")] if getattr(sys, "frozen", False) else [sys.executable, str(ROOT / "worker.py")]
        environment = dict(os.environ, PYTHONIOENCODING="utf-8", IOSREALRUN_EVENTS="1", IOSREALRUN_DATA_DIR=str(self.storage))
        environment[STOP_FILE_ENV] = str(self.stop_flag)
        process = subprocess.Popen([*command, *arguments, "--events"], cwd=ROOT, env=environment,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
        with self.lock:
            self.process = process
        failure = ""
        try:
            for line in process.stdout:
                if line.startswith(PREFIX):
                    try:
                        event = json.loads(line[len(PREFIX):])
                        if isinstance(event, dict):
                            self._consume_event(event)
                    except (ValueError, TypeError):
                        self.message("收到无法识别的位置事件。")
                else:
                    self.message(line)
                    if line.startswith("错误："):
                        failure = line.removeprefix("错误：").strip()
            code = process.wait()
            if code:
                raise RuntimeError(failure or f"任务退出码 {code}，请查看运行日志。")
            return code
        finally:
            process.stdout.close()
            with self.lock:
                self.process = None

    def _device(self):
        with self.lock:
            self.state["device"] = {"status": "starting", "serial": "", "label": "正在检查虚拟手机"}
        try:
            device = ensure_device(dict(self.settings), self.message)
        except Exception as error:
            with self.lock:
                self.state["device"].update(status="error", label=str(error))
            raise
        with self.lock:
            self.state["device"] = {"status": "ready", "serial": device.serial, "label": "Android 虚拟手机已就绪"}
            self.state["android"] = environment_info(self.settings)
        return device

    def _inventory(self, device):
        inventory = app_inventory(device)
        with self.lock:
            self.state["apps"] = inventory
            for key, info in inventory.items():
                if not info["installed"] and self.settings.get("login_" + key):
                    self._mark_login(key, False)
        return inventory

    def _mark_login(self, key, confirmed):
        with self.lock:
            value = datetime.now(timezone.utc).isoformat() if confirmed else ""
            updated = {**self.settings, "login_" + key: value}
            save_settings(updated, self.settings_path)
            self.settings = updated

    def _install_if_needed(self, device, key, update=False):
        if key not in APPS:
            raise ValueError("未知应用。")
        if self._inventory(device)[key]["installed"] and not update:
            return
        name = APPS[key]["name"]
        self.message(f"正在获取{name}官方 APK…")
        path = download_app(key, self._progress("下载 APK"), use_cache=not update, home=self.state["android"]["home"])
        raise_if_stopped()
        self.message(f"正在安装{name}…")
        self.message(device.install_apk(path, message=self.message))
        if not self._inventory(device)[key]["installed"]:
            raise RuntimeError("安装后未找到所选应用，请检查安装包。")

    def _prepare_session(self, device, key):
        """Open the app once. Wait on first use or a known login/permission screen."""
        self._install_if_needed(device, key)
        name = APPS[key]["name"]
        self.message(f"正在打开{name}…")
        status = open_app(device, key)
        if self.settings["login_" + key] and status == "foreground":
            # Some apps briefly display a launcher before redirecting to sign-in.
            for _ in range(4):
                raise_if_stopped()
                time.sleep(.25)
            status = foreground_status(device, key)
            if status == "foreground":
                return
        if self.settings["login_" + key] and status == "login":
            self._mark_login(key, False)
        if not self.headless:
            self._mirror(device)
        while True:
            raise_if_stopped()
            prompt = login_prompt(key, status)
            with self.lock:
                self.login_confirmed.clear()
                self.state["login"] = {"app": key, "message": prompt, "checking": False}
                self.message(prompt)
            while not self.login_confirmed.wait(.2):
                raise_if_stopped()
            raise_if_stopped()
            status = foreground_status(device, key)
            if status == "foreground":
                self._mark_login(key, True)
                with self.lock:
                    self.state["login"] = None
                self.message(f"{name}登录已由你确认，正在启动定位…")
                return

    def _progress(self, label):
        last_time, last_detail = 0.0, ""

        def update(done, total):
            nonlocal last_time, last_detail
            raise_if_stopped()
            now = time.monotonic()
            if now - last_time < 0.5 and done != total:
                return
            detail = f"{done * 100 // total}%" if total else f"{done // 1048576} MB"
            if detail == last_detail:
                return
            last_time, last_detail = now, detail
            with self.lock:
                self.state["transfer"] = {"label": label, "done": done, "total": total or 0}
            self.message(f"{label} {detail}")
        return update

    def _mirror(self, device):
        if self.headless:
            raise RuntimeError("命令行服务模式不启动可见手机窗口；可使用 prepare_phone 准备工具。")
        with self.lock:
            if self.mirror is not None and self.mirror.poll() is None:
                return
            generation = self.mirror_generation
        self.message("正在准备手机窗口工具…")
        tool = ensure_scrcpy(self._progress("下载手机窗口工具"), self.settings.get("scrcpy", ""))
        raise_if_stopped()
        if self.closing:
            raise RunStopped()
        log_path = self.storage / "phone-window.log"
        if log_path.exists() and log_path.stat().st_size > 2 * 1024 * 1024:
            log_path.replace(log_path.with_suffix(".previous.log"))
        options = mirror_video_options(self.settings["android_quality"])
        with self.lock, log_path.open("ab") as log:
            if generation != self.mirror_generation or self.closing:
                return
            process = external_popen([str(tool), "--serial", device.serial, "--no-audio", "--no-clipboard-autosync",
                                      "--window-title", "RealRun · 虚拟手机", *options],
                                     cwd=tool.parent, env=dict(os.environ, ADB=device.adb),
                                     stdin=subprocess.DEVNULL, stdout=log, stderr=log, creationflags=NO_WINDOW)
            self.mirror = process
        # A short wait catches missing DLLs or incompatible command-line options.
        time.sleep(0.6)
        with self.lock:
            if generation != self.mirror_generation:
                return
            if process.poll() is not None:
                self.mirror = None
                raise RuntimeError("手机窗口启动失败，请检查 scrcpy 或切换轻量画质后重连。")
            self.state["phone"] = {"status": "open"}
        self.message("手机窗口已打开，请在官方 App 中完成登录。")

    def hide_phone(self):
        with self.lock:
            self.mirror_generation += 1
            process, self.mirror = self.mirror, None
            self.state["phone"] = {"status": "closed"}
        if process is not None and process.poll() is None:
            process.terminate()
        return {"ok": True}

    def _perform(self, action, values):
        backend = self.settings["backend"]
        key = values.get("app", self.settings["app"])
        if action == "check":
            if backend == "android":
                self._inventory(self._device())
            else:
                self._worker(["--check"])
                raise_if_stopped()
                with self.lock:
                    self.state["device"] = {"status": "ready", "serial": "", "label": "iOS 设备已连接"}
        elif action in ("mount", "clear_location"):
            if backend != "ios":
                raise ValueError("这项操作仅支持 iPhone 或 iPad。")
            self._worker(["--mount" if action == "mount" else "--clear-location"])
            with self.lock:
                self.state["device"].update(status="ready", label="iOS 设备已连接")
        elif action in ("run", "point_start"):
            if action == "point_start":
                arguments = ["--hold-point", str(self.point_file)]
            else:
                arguments = ["--run", "--route", self.settings["route"], "--speed", self.settings["speed"],
                             "--minutes", self.settings["minutes"], "--distance-km", self.settings["distance_km"],
                             "--profile", self.settings["profile"]]
            if backend == "android":
                device = self._device()
                if "app" in values:
                    self._prepare_session(device, key)
                    raise_if_stopped()
                arguments.extend(("--backend", "android", "--sdk", str(Path(device.adb).parent.parent), "--serial", device.serial))
            self._worker(arguments)
            if action == "run":
                with self.lock:
                    self.state["run"]["status"] = "stopped"
        elif action in ("prepare_app", "open_app", "update_app", "install_apk", "confirm_login"):
            if backend != "android":
                raise ValueError("应用与手机窗口功能请切换到 Android 模式。")
            if key not in APPS:
                raise ValueError("未知应用。")
            device = self._device()
            if action == "confirm_login":
                status = foreground_status(device, key)
                if status != "foreground":
                    raise ValueError(login_prompt(key, status))
                self._mark_login(key, True)
                return
            if action == "install_apk":
                path = values.get("path")
                if not path:
                    if not self.pick_file:
                        raise ValueError("命令行模式安装 APK 时需要提供 path。")
                    path = self.pick_file()
                if not path:
                    raise RunStopped()
                self.message(device.install_apk(path, message=self.message))
                self._inventory(device)
            else:
                self._install_if_needed(device, key, update=action == "update_app")
            if action == "open_app":
                self.message("正在打开" + APPS[key]["name"] + "…")
                if open_app(device, key) == "login" and self.settings["login_" + key]:
                    self._mark_login(key, False)
                if not self.headless:
                    self._mirror(device)
            if action != "install_apk":
                self.message(APPS[key]["name"] + "已准备，登录状态需在 App 中确认。")
        elif action == "setup_android":
            sdk = prepare_runtime(self.storage, self.message, self._progress("下载 Android 组件"))
            raise_if_stopped()
            with self.lock:
                updated = {**self.settings, "sdk": str(sdk)}
                if updated["sdk"] != self.settings["sdk"]:
                    updated.update(login_tyys="", login_ding="")
                info = environment_info(updated)
                if not info["ready"]:
                    raise RuntimeError(info["hint"])
                save_settings(updated, self.settings_path)
                self.settings = updated
                self.state["android"] = info
                self.state["device"] = {"status": "unknown", "serial": "", "label": "虚拟手机尚未启动"}
                self.state["apps"] = unknown_apps()
        elif action == "shutdown_phone":
            from android_workspace import shutdown_device
            if backend != "android":
                raise ValueError("请先切换到 Android 模式。")
            self.hide_phone()
            shutdown_device(dict(self.settings), self.message)
            with self.lock:
                self.state["device"] = {"status": "off", "serial": "", "label": "虚拟手机已关闭"}
                self.state["apps"] = unknown_apps()
            self.message("虚拟手机已关闭，应用数据已保留。")
        elif action == "restart_phone":
            if backend != "android":
                raise ValueError("重启虚拟手机请切换到 Android 模式。")
            self.hide_phone()
            with self.lock:
                self.state["device"] = {"status": "starting", "serial": "", "label": "虚拟手机正在重启"}
            device = restart_device(dict(self.settings), self.message)
            with self.lock:
                self.state["device"] = {"status": "ready", "serial": device.serial, "label": "Android 虚拟手机已就绪"}
            self._inventory(device)
            self.message("虚拟手机已重启；可重新打开手机窗口继续使用。")
        elif action in ("phone_show", "phone_reconnect", "prepare_phone"):
            if backend != "android":
                raise ValueError("手机窗口功能请切换到 Android 模式。")
            if action == "prepare_phone":
                tool = ensure_scrcpy(self._progress("下载手机窗口工具"), self.settings.get("scrcpy", ""), refresh=True)
                self.message("手机窗口工具已就绪：" + str(tool))
            else:
                if action == "phone_reconnect":
                    self.hide_phone()
                self._mirror(self._device())
        elif action == "check_update":
            from app_update import latest_update
            update = latest_update()
            with self.lock:
                self.state["update"] = {"status": "available", **asdict(update)} if update else {"status": "latest", "version": APP_VERSION}
        elif action == "download_update":
            from app_update import Update, download_update
            with self.lock:
                update = dict(self.state["update"])
            if update.get("status") != "available":
                raise ValueError("请先检查新版本。")
            path = download_update(Update(**{key: update[key] for key in ("version", "url", "size", "sha256")}), progress=self._progress("下载安装包"))
            with self.lock:
                self.state["update"].update(status="ready", path=str(path))
        elif action == "install_update":
            from app_update import Update, UpdateError, verify_installer
            if self.headless:
                raise ValueError("命令行服务模式不启动安装向导。")
            update = dict(self.state["update"])
            path = update.get("path")
            if update.get("status") != "ready" or not path:
                raise ValueError("请先下载新版本。")
            try:
                verify_installer(Path(path), Update(**{key: update[key] for key in ("version", "url", "size", "sha256")}))
            except UpdateError:
                with self.lock:
                    self.state["update"].update(status="available", path="")
                raise
            raise_if_stopped()
            self.hide_phone()
            # Existing machine-wide installations still need the administrator installer mode.
            machine_install = any(APP_DIR.is_relative_to(Path(root)) for name in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432")
                                  if (root := os.environ.get(name)))
            scope = "/ALLUSERS" if machine_install else "/CURRENTUSER"
            external_popen([path, scope, f"/DIR={APP_DIR}", "/NORESTART"], creationflags=NO_WINDOW)
            if self.request_close:
                threading.Timer(0.5, self.request_close).start()
        else:
            raise ValueError("未知操作。")

    def _completion_message(self, action, values):
        if action in ("run", "point_start"):
            moved = self.state["run"]["pointCount"] if action == "run" else self.state["point"]["applied"]
            if not moved:
                return "定位任务已结束，未收到位置确认"
            if self.settings["backend"] == "ios":
                return "已结束模拟，已恢复真实定位"
            return "定位已停止，虚拟手机保留最后的位置"
        if self.stopping:
            return "任务已取消"
        app = APPS[self.settings["app"]]["name"]
        if action in ("open_app", "update_app", "confirm_login", "prepare_app"):
            app = APPS[values.get("app", self.settings["app"])]["name"]
        return {
            "check": self.state["device"]["label"],
            "mount": "开发者镜像已就绪",
            "clear_location": "已恢复真实定位",
            "open_app": f"已打开{app}",
            "update_app": f"{app}已安装",
            "confirm_login": f"已记录你对{app}的登录确认",
            "prepare_app": f"{app}已就绪",
            "install_apk": "已安装本机 APK",
            "prepare_phone": "手机窗口工具已就绪",
            "setup_android": "Android 组件已就绪，可以从工作台开始",
            "phone_show": "手机窗口已打开",
            "phone_reconnect": "手机窗口已重新连接",
            "restart_phone": "虚拟手机已重启，应用数据已保留",
            "shutdown_phone": "虚拟手机已关闭，应用数据已保留",
            "check_update": "已是最新版本" if self.state["update"]["status"] == "latest" else "发现新版本",
            "download_update": "安装包已下载并通过校验",
        }.get(action, "操作完成")

    def dispatch(self, action, values=None):
        values = values or {}
        if not isinstance(values, dict):
            raise ValueError("操作参数无效。")
        if action == "stop":
            return self.stop()
        if action in ("save_place", "remove_place"):
            place = validate_place(values)
            with self.lock:
                places = [previous for previous in self.state["places"] if previous != place]
                if action == "save_place":
                    if len(places) >= 50:
                        raise ValueError("收藏已满，请先移除一个地点。")
                    places.insert(0, place)
                save_json(self.places_path, places)
                self.state["places"] = places
            return {"ok": True}
        if action in ("pause", "resume"):
            with self.lock:
                expected = "running" if action == "pause" else "paused"
                if (self.closing or self.stopping or self.pause_flag is None
                        or self.state["task"]["action"] != "run"
                        or self.state["run"]["status"] != expected):
                    raise ValueError("当前路线状态不支持该操作。")
                if action == "pause":
                    self.pause_flag.touch()
                else:
                    self.pause_flag.unlink(missing_ok=True)
            return {"ok": True}
        if action == "point_move":
            point = validate_point(values.get("latitude"), values.get("longitude"))
            with self.lock:
                state = self.state["point"]
                if self.closing or self.stopping or self.point_file is None or state["status"] not in ("starting", "active"):
                    raise ValueError("请先开始定点定位。")
                target = {**point, "revision": state["target"]["revision"] + 1}
                write_point(self.point_file, target)
                state["target"] = target
            return {"ok": True}
        if action == "phone_hide":
            return self.hide_phone()
        if action in ("map_window", "elevate"):
            callback = self.open_map_window if action == "map_window" else self.elevate
            if not callback:
                raise ValueError("当前命令行服务不创建可见窗口。")
            callback()
            return {"ok": True}
        if (action in ("phone_show", "phone_reconnect", "open_app")
                and self.state["task"].get("action") in ("run", "point_start")
                and self.thread is not None and self.thread.is_alive()):
            if self.settings["backend"] != "android":
                raise ValueError("手机窗口功能请切换到 Android 模式。")
            if self.headless and action != "open_app":
                raise ValueError("当前命令行服务不创建可见手机窗口。")
            if self.stopping or self.closing or self.state["device"]["status"] != "ready":
                raise ValueError("请等待虚拟手机就绪。")
            def phone_work():
                from android_emulator import AndroidEmulator
                try:
                    device = AndroidEmulator(self.settings["sdk"] or None, serial)
                    device.check()
                    if action == "open_app":
                        key = values.get("app", self.settings["app"])
                        if key not in APPS or not self._inventory(device)[key]["installed"]:
                            raise ValueError("请先停止定位，再安装所选应用。")
                        open_app(device, key)
                    if action == "phone_reconnect":
                        self.hide_phone()
                    if not self.headless and not self.stopping and not self.closing:
                        self._mirror(device)
                except Exception as error:
                    with self.lock:
                        self.state["phone"] = {"status": "open" if self.mirror else "error", "error": str(error)}
                    self.message(str(error))
            with self.lock:
                if self.phone_thread is not None and self.phone_thread.is_alive():
                    return {"ok": True}
                serial = self.state["device"]["serial"]
                if not serial:
                    raise ValueError("正在连接虚拟手机，请稍后再试。")
                self.state["phone"].pop("error", None)
                self.phone_thread = threading.Thread(target=phone_work, name="realrun-phone", daemon=True)
                self.phone_thread.start()
            return {"ok": True}
        if action == "confirm_login":
            key = values.get("app", self.settings["app"])
            if key not in APPS:
                raise ValueError("未知应用。")
            with self.lock:
                login = self.state["login"]
                if login:
                    if (self.stopping or self.closing or login["app"] != key or login["checking"]
                            or not values.get("confirmed", True)):
                        raise ValueError("请确认当前等待登录的应用。")
                    login["checking"] = True
                    self.login_confirmed.set()
                    return {"ok": True}
            if not values.get("confirmed", True):
                return self.save_preferences({"login_" + key: ""})
        allowed = {"check", "mount", "clear_location", "run", "point_start", "prepare_app", "open_app", "update_app",
                   "install_apk", "phone_show", "phone_reconnect", "prepare_phone", "restart_phone", "shutdown_phone",
                   "check_update", "download_update", "install_update", "confirm_login", "setup_android"}
        if action not in allowed:
            raise ValueError("未知操作。")
        with self.lock:
            if (self.closing or self.thread is not None and self.thread.is_alive()
                    or self.phone_thread is not None and self.phone_thread.is_alive()):
                raise ValueError("已有任务正在进行，请先停止或等待完成。")
            if action == "setup_android":
                if self.settings["backend"] != "android" or self.settings["android_enabled"] != "yes":
                    raise ValueError("请先启用并选择 Android 虚拟手机。")
                if values.get("accepted") is not True:
                    raise ValueError("下载前请阅读并确认 Google 的 Android SDK 许可协议。")
                if self.state["android"]["ready"]:
                    raise ValueError("已有可用的 Android SDK，无需重复准备。")
            if action in ("run", "point_start") and "app" in values:
                if self.settings["backend"] != "android" or values["app"] not in APPS:
                    raise ValueError("请在 Android 模式选择已知应用。")
            if action == "point_start":
                point = validate_point(values.get("latitude"), values.get("longitude"))
                target = {**point, "revision": 1}
                point_file = self.storage / ("point-" + uuid.uuid4().hex + ".json")
                write_point(point_file, target)
                self.point_file = point_file
                self.state["point"] = {"status": "starting", "target": target, "applied": None}
            self.stopping = False
            self.stop_flag = self.storage / ("stop-" + uuid.uuid4().hex + ".flag")
            self.state["task"] = {"status": "busy", "label": "正在准备…", "action": action}
            if action == "run":
                self.points = []
                self.pause_flag = self.storage / ("pause-" + uuid.uuid4().hex + ".flag")
                self.state["run"] = {
                    "id": uuid.uuid4().hex, "status": "starting", "cursor": 0, "pointCount": 0,
                    "distance": 0, "elapsed": 0, "speed": 0, "reason": "",
                    "route": self.settings["route"], "backend": self.settings["backend"],
                    "distanceKm": float(self.settings["distance_km"]), "minutes": int(self.settings["minutes"]),
                }

            def work():
                previous = {key: os.environ.get(key) for key in (
                    STOP_FILE_ENV, PAUSE_FILE_ENV, "IOSREALRUN_DATA_DIR", "ANDROID_HOME", "ANDROID_USER_HOME",
                    "ANDROID_EMULATOR_HOME", "ANDROID_AVD_HOME", "ANDROID_EMULATOR_DISCOVERY_DIR")}
                os.environ.update({STOP_FILE_ENV: str(self.stop_flag), "IOSREALRUN_DATA_DIR": str(self.storage)})
                if self.pause_flag is not None:
                    os.environ[PAUSE_FILE_ENV] = str(self.pause_flag)
                try:
                    self._perform(action, values)
                    with self.lock:
                        self.state["task"].update(status="stopped" if self.stopping else "success",
                                                  label=self._completion_message(action, values))
                        if action == "point_start":
                            self.state["point"]["status"] = "stopped"
                except RunStopped:
                    with self.lock:
                        self.state["task"].update(status="stopped", label="已停止")
                        if action == "run":
                            self.state["run"].update(status="stopped", reason="stopped", speed=0.0)
                        elif action == "point_start":
                            self.state["point"]["status"] = "stopped"
                except Exception as error:
                    self.message(str(error))
                    with self.lock:
                        self.state["task"].update(status="error", label=str(error))
                        if action == "run":
                            self.state["run"].update(status="error", reason=str(error), speed=0.0)
                        elif action == "point_start":
                            self.state["point"]["status"] = "error"
                        if action in ("check", "restart_phone", "shutdown_phone", "mount", "clear_location", "run", "point_start"):
                            self.state["device"].update(status="error", label=str(error))
                finally:
                    with self.lock:
                        self.state["login"] = None
                        self.state.pop("transfer", None)
                        for path in (self.stop_flag, self.point_file, self.pause_flag):
                            if path is not None:
                                try:
                                    path.unlink(missing_ok=True)
                                except OSError:
                                    self.message("未能清理本次任务的临时文件。")
                        self.stop_flag = self.point_file = self.pause_flag = None
                    for key, value in previous.items():
                        if value is None:
                            os.environ.pop(key, None)
                        else:
                            os.environ[key] = value
                    with self.lock:
                        self.stopping = False

            self.thread = threading.Thread(target=work, name="realrun-job", daemon=True)
            self.thread.start()
        return {"ok": True}

    def stop(self):
        with self.lock:
            if self.thread is None or not self.thread.is_alive() or self.stopping or self.stop_flag is None:
                return {"ok": True}
            flag = self.stop_flag
            flag.write_text("stop", encoding="utf-8")
            self.stopping = True
            self.state["task"]["label"] = "正在停止，请等待定位连接清理…"
            process = self.process
        if process is not None:
            def wait():
                try:
                    process.wait(timeout=25)
                except subprocess.TimeoutExpired:
                    if process.poll() is None:
                        self.message("定位进程没有及时退出，正在强制结束。")
                        if os.name == "nt":
                            external_run(["taskkill", "/F", "/T", "/PID", str(process.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW, check=False, timeout=10)
                        else:
                            process.kill()
            threading.Thread(target=wait, daemon=True).start()
        return {"ok": True}

    def close(self):
        self.closing = True
        self.stop()
        self.hide_phone()
        if self.thread is not None:
            self.thread.join(timeout=35)
        if self.phone_thread is not None:
            self.phone_thread.join(timeout=3)
        self.hide_phone()

    @staticmethod
    def is_admin():
        return bool(ctypes.windll.shell32.IsUserAnAdmin()) if os.name == "nt" else True
