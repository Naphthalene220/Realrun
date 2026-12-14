"""Opt-in CLI integration test for a disposable AVD and the offline Session Probe."""

import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from android_emulator import AndroidEmulator
from desktop_service import DesktopService
from desktop_tools import APPS, apk_certificate


def wait(service, condition, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = service.snapshot()
        if state["task"]["status"] == "error":
            raise RuntimeError(state["task"]["label"])
        if condition(state):
            return state
        time.sleep(.15)
    raise TimeoutError(str(state["task"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("sdk", "home", "avd", "serial"):
        parser.add_argument("--" + key, required=True)
    parser.add_argument("--apk", type=Path, required=True)
    parser.add_argument("--restart", action="store_true", help="Restart only the named disposable test device.")
    args = parser.parse_args()
    os.environ["IOSREALRUN_DATA_DIR"] = str(Path(args.home) / "state")
    device = AndroidEmulator(args.sdk, args.serial)
    package = "local.realrun.sessionprobe"

    def verify_device():
        path = device.command("emu", "avd", "path").splitlines()[0].strip()
        expected = Path(args.home) / "avd" / (args.avd + ".avd")
        if Path(path).resolve() != expected.resolve() or "qa" not in args.avd.lower():
            raise RuntimeError("Only an explicitly named QA device can run this check.")

    def set_local_session(ready):
        verify_device()
        device.command("shell", "am", "start", "-W", "-S", "-n", package + "/.SessionProbe",
                       "--ez", "ready", str(ready).lower())

    def started(state):
        return state["run"]["pointCount"] >= 4

    def idle(state):
        return not state["busy"]

    def waiting(state):
        return state["login"] and not state["login"]["checking"]

    verify_device()
    previous = "package:" + package in device.command("shell", "pm", "list", "packages").splitlines()
    if previous:
        set_local_session(False)
    report = {"testPackage": package, "freshInstall": not previous}
    # Substitute a fixture in the test process only. Neither vendor app is launched.
    fixture = {"name": "Session Probe", "package": package, "certificate": apk_certificate(args.apk)}
    with patch.dict(APPS, {"tyys": fixture}):
        # The emulator keeps a log handle open until it exits.
        storage = Path(tempfile.mkdtemp(prefix="session-", dir=args.home))
        (storage / "downloads").mkdir()
        shutil.copyfile(args.apk, storage / "downloads" / "tyys.apk")
        settings = {"backend": "android", "sdk": args.sdk, "avd": args.avd,
                    "serial": args.serial, "android_home": args.home, "profile": "constant"}
        service = DesktopService(storage, headless=True)
        try:
            service.save_preferences(settings)
            service.dispatch("run", {"app": "tyys"})
            first = wait(service, waiting, 100)
            assert not first["run"]["pointCount"] and first["apps"]["tyys"]["installed"]
            service.dispatch("confirm_login", {"app": "tyys"})
            assert wait(service, waiting)["run"]["pointCount"] == 0
            set_local_session(True)
            service.dispatch("confirm_login", {"app": "tyys"})
            first = wait(service, started)
            confirmation = first["apps"]["tyys"]["confirmedAt"]
            assert confirmation and first["login"] is None
            service.stop()
            wait(service, idle)
            report["confirmed"] = True
            print("First use and explicit confirmation passed", flush=True)
            if args.restart:
                service.dispatch("restart_phone")
                wait(service, idle, 445)
                verify_device()
                report["restarted"] = True
                print("Android restarted", flush=True)
        finally:
            service.close()

        service = DesktopService(storage, headless=True)
        try:
            service.dispatch("run", {"app": "tyys"})
            second = wait(service, lambda state: started(state) or waiting(state))
            assert started(second) and not second["login"], second["task"]
            assert second["apps"]["tyys"]["confirmedAt"] == confirmation
            report["reused"] = True
            service.stop()
            wait(service, idle)
            set_local_session(False)
            service.dispatch("run", {"app": "tyys"})
            expired = wait(service, lambda state: started(state) or waiting(state))
            assert waiting(expired) and expired["run"]["pointCount"] == 0, expired["task"]
            assert not expired["apps"]["tyys"]["confirmedAt"]
            report["expiredBlocked"] = True
            service.stop()
            wait(service, idle)
        finally:
            service.close()
    print(json.dumps(report))


if __name__ == "__main__":
    main()
