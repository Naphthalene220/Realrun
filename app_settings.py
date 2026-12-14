"""Keep user preferences outside the installation directory."""

import configparser
import json
import math
import os
import tempfile
from pathlib import Path


DEFAULTS = {
    "backend": "ios",
    "android_enabled": "no",
    "route": "ZJGroute.txt",
    "speed": "3.3333",  # 5:00 per kilometre.
    "minutes": "30",
    "distance_km": "4",
    "profile": "recreational",
    "serial": "",
    "avd": "",
    "sdk": "",
    "app": "tyys",
    "launch_app": "yes",
    "android_home": "",
    "android_gpu": "auto",
    "android_quality": "balanced",
    "scrcpy": "",
    "login_tyys": "",
    "login_ding": "",
}
ROUTES = ("ZJGroute.txt", "ZJGWestTrack.geojson", "YQroute.txt", "HNroute.txt")


def data_dir() -> Path:
    override = os.environ.get("IOSREALRUN_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    base = os.environ.get("LOCALAPPDATA")
    return (Path(base) if base else Path.home() / ".local" / "share") / "iOSRealRun"


def validate_run(speed, minutes, distance_km=None):
    try:
        speed, minutes = float(speed), int(minutes)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError("请输入有效的速度和整分钟数。") from error
    if not math.isfinite(speed) or not 0.1 <= speed <= 100 or minutes < 0:
        raise ValueError("速度范围为 0.1–100 m/s，时长必须是非负整数。")
    if distance_km is not None:
        try:
            distance = float(distance_km)
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError("请输入有效的目标里程。") from error
        if not math.isfinite(distance * 1000) or distance < 0 or 0 < distance < 0.001:
            raise ValueError("目标里程至少为 0.001 公里，填 0 仅按时长停止。")
        if not distance and not minutes:
            raise ValueError("目标里程和时长至少设置一项。")
    return speed, minutes


def installer_android_enabled(app_dir):
    """Only a first-run default. A saved user preference always takes priority."""
    ini = configparser.ConfigParser(interpolation=None)
    try:
        ini.read(Path(app_dir) / "RealRun.ini", encoding="utf-8-sig")
        return ini.getboolean("Features", "Android", fallback=False)
    except (OSError, UnicodeError, ValueError, configparser.Error):
        return False


def load_settings(path=None, *, android_default=False):
    result = dict(DEFAULTS)
    try:
        saved = json.loads((Path(path) if path else data_dir() / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError, OverflowError):
        saved = {}
    if not isinstance(saved, dict):
        saved = {}
    result.update({key: value for key, value in saved.items() if key in DEFAULTS and isinstance(value, str)})
    if saved.get("android_enabled") not in ("yes", "no"):
        configured = any(result[key] for key in ("sdk", "avd", "android_home", "serial", "scrcpy", "login_tyys", "login_ding"))
        if android_default or configured or result["backend"] == "android":
            result["android_enabled"] = "yes"
            if android_default and "backend" not in saved:
                result["backend"] = "android"
        else:
            result["android_enabled"] = "no"
    if result["android_enabled"] == "no":
        result["backend"] = "ios"
    for key in ("speed", "minutes", "distance_km"):
        values = {**DEFAULTS, key: result[key]}
        try:
            validate_run(values["speed"], values["minutes"], values["distance_km"])
        except ValueError:
            result[key] = DEFAULTS[key]
    if not float(result["distance_km"]) and not int(result["minutes"]):
        result["distance_km"] = DEFAULTS["distance_km"]
    if result["backend"] not in ("ios", "android"):
        result["backend"] = DEFAULTS["backend"]
    if result["route"] not in ROUTES:
        result["route"] = DEFAULTS["route"]
    if result["profile"] not in ("constant", "steady", "recreational", "variable"):
        result["profile"] = DEFAULTS["profile"]
    if result["android_gpu"] not in ("auto", "host", "swiftshader"):
        result["android_gpu"] = DEFAULTS["android_gpu"]
    if result["android_quality"] not in ("balanced", "light"):
        result["android_quality"] = DEFAULTS["android_quality"]
    if result["app"] not in ("tyys", "ding"):
        result["app"] = DEFAULTS["app"]
    if result["launch_app"] not in ("yes", "no"):
        result["launch_app"] = DEFAULTS["launch_app"]
    return result


def save_settings(settings, path=None):
    target = Path(path) if path else data_dir() / "settings.json"
    saved = {key: str(settings.get(key, default)) for key, default in DEFAULTS.items()}
    if saved["backend"] == "android":
        saved["android_enabled"] = "yes"
    save_json(target, saved)


def save_json(target, value):
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=target.stem + "-", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
        os.replace(temporary, target)
    finally:
        Path(temporary).unlink(missing_ok=True)
