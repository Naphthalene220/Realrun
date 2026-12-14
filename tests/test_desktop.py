import json
import io
from pathlib import Path
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest.mock import Mock, patch

from desktop_server import DesktopServer
from desktop_service import DesktopService
from desktop_tools import _app_url, _github_url
from session_control import RunStopped


def fix(sequence, **values):
    return {"type": "location", "sequence": sequence, "latitude": 30.3, "longitude": 120.1,
            "distance": sequence, "elapsed": sequence / 5, "speed": 4.8, **values}


class DesktopStateTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.service = DesktopService(Path(self.directory.name), headless=True)

    def tearDown(self):
        self.service.close()
        self.directory.cleanup()

    def test_point_cursor_resets_for_new_run_and_rejects_invalid_fixes(self):
        self.service.state["run"]["id"] = "new-run"
        self.service._consume_event(fix(1))
        self.service._consume_event(fix(2))
        self.service._consume_event(fix(2))
        self.service._consume_event(fix(3, latitude=float("nan")))
        changed = self.service.snapshot(99, "previous-run")
        self.assertTrue(changed["run"]["reset"])
        self.assertEqual(len(changed["run"]["points"]), 2)
        self.assertEqual([p["sequence"] for p in self.service.snapshot(1, "new-run")["run"]["points"]], [2])
        self.assertEqual(self.service.state["run"]["pointCount"], 2)

    def test_long_trail_is_bounded_without_losing_start_and_latest_point(self):
        for sequence in range(1, 8300):
            self.service._consume_event(fix(sequence))
        self.assertLess(len(self.service.points), 8193)
        self.assertEqual(self.service.points[0]["sequence"], 1)
        self.assertEqual(self.service.points[-1]["sequence"], 8299)

    def test_jobs_are_serialized_and_stop_does_not_wait_for_completion(self):
        started, released = threading.Event(), threading.Event()

        def hold(*_):
            started.set()
            released.wait(3)

        with patch.object(self.service, "_perform", side_effect=hold):
            self.service.dispatch("check")
            self.assertTrue(started.wait(1))
            with self.assertRaisesRegex(ValueError, "任务"):
                self.service.dispatch("run")
            before = time.monotonic()
            self.service.stop()
            self.assertLess(time.monotonic() - before, .2)
            self.assertTrue(self.service.stop_flag.exists())
            released.set()
            self.service.thread.join(2)
        self.assertEqual(self.service.state["task"]["status"], "stopped")

    def test_failure_does_not_mark_the_device_ready(self):
        with patch.object(self.service, "_perform", side_effect=RuntimeError("not connected")):
            self.service.dispatch("check")
            self.service.thread.join(2)
        self.assertEqual(self.service.state["device"]["status"], "error")
        self.assertEqual(self.service.state["task"]["status"], "error")

    def test_moving_a_point_keeps_one_job_and_stop_cleans_its_target_file(self):
        started, released = threading.Event(), threading.Event()

        def hold(*_):
            started.set()
            released.wait(3)

        with patch.object(self.service, "_perform", side_effect=hold) as job:
            self.service.dispatch("point_start", {"latitude": 48.85, "longitude": 2.35})
            try:
                self.assertTrue(started.wait(1))
                path = self.service.point_file
                self.service.dispatch("point_move", {"latitude": 35.68, "longitude": 139.76})
                target = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(target, {"latitude": 35.68, "longitude": 139.76, "revision": 2})
                self.service._consume_event({"type": "point_set", **target})
                self.service._consume_event({"type": "point_set", "latitude": 48.85, "longitude": 2.35, "revision": 1})
                self.assertEqual(self.service.snapshot()["point"]["applied"], target)
                with self.assertRaisesRegex(ValueError, "任务"):
                    self.service.dispatch("run")
                self.service.stop()
            finally:
                released.set()
                self.service.thread.join(2)
        job.assert_called_once()
        self.assertFalse(path.exists())
        self.assertEqual(self.service.snapshot()["point"]["status"], "stopped")

    def test_iphone_mount_and_run_are_allowed_without_administrator(self):
        self.service.settings["backend"] = "ios"
        with patch.object(self.service, "is_admin", return_value=False), \
             patch.object(self.service, "_worker") as worker:
            self.service._perform("mount", {})
            self.service._perform("run", {})
        self.assertEqual(worker.call_args_list[0].args[0], ["--mount"])
        self.assertIn("--run", worker.call_args_list[1].args[0])

    def test_worker_cleanup_failure_is_visible_even_after_stop_was_requested(self):
        self.service.stopping = True
        process = type("FailedWorker", (), {"stdout": io.StringIO(""), "wait": lambda _: 1})()
        with patch("desktop_service.subprocess.Popen", return_value=process):
            with self.assertRaisesRegex(RuntimeError, "退出码 1"):
                self.service._worker(["--run"])

    def test_worker_error_reaches_the_user_without_an_exit_code_only_message(self):
        self.service.settings["backend"] = "ios"
        output = io.StringIO("准备设备\n错误：清除模拟定位失败，请解锁并重新连接设备。\n")
        process = type("FailedWorker", (), {"stdout": output, "wait": lambda _: 1})()
        with patch("desktop_service.subprocess.Popen", return_value=process):
            self.service.dispatch("point_start", {"latitude": 1, "longitude": 2})
            self.service.thread.join(2)
        snapshot = self.service.snapshot()
        self.assertIn("重新连接设备", snapshot["task"]["label"])
        self.assertEqual(snapshot["device"]["status"], "error")

    def test_fresh_ios_clear_action_is_only_available_for_ios(self):
        with patch.object(self.service, "_worker") as worker:
            self.service.settings["backend"] = "ios"
            self.service.dispatch("clear_location")
            self.service.thread.join(2)
            self.assertEqual(self.service.snapshot()["task"]["status"], "success")
            self.assertIn("已恢复真实定位", self.service.snapshot()["task"]["label"])
            self.service.settings["backend"] = "android"
            self.service.dispatch("clear_location")
            self.service.thread.join(2)
            self.assertEqual(self.service.snapshot()["task"]["status"], "error")
            worker.assert_called_once_with(["--clear-location"])

    def test_after_switching_android_device_old_package_versions_disappear(self):
        self.service.settings["backend"] = "android"
        self.service.state["apps"]["tyys"].update(installed=True, version="2.9.7")
        self.service.save_preferences({"avd": "NewDevice"})
        info = self.service.snapshot()["apps"]["tyys"]
        self.assertIsNone(info["installed"])
        self.assertFalse(info["version"])

    def test_shutdown_releases_device_status_but_keeps_the_login_marker(self):
        self.service.settings.update(backend="android", login_tyys="confirmed")
        self.service.state["device"].update(status="ready", serial="emulator-5554")
        with patch("android_workspace.shutdown_device", return_value=True):
            self.service.dispatch("shutdown_phone")
            self.service.thread.join(2)
        state = self.service.snapshot()
        self.assertEqual(state["task"]["status"], "success")
        self.assertEqual(state["device"]["status"], "off")
        self.assertEqual(state["device"]["serial"], "")
        self.assertEqual(state["apps"]["tyys"]["confirmedAt"], "confirmed")

    def test_stream_quality_survives_restart_and_rejects_unknown_modes(self):
        self.service.save_preferences({"android_quality": "light"})
        restored = DesktopService(self.directory.name, headless=True)
        self.addCleanup(restored.close)
        self.assertEqual(restored.settings["android_quality"], "light")
        with self.assertRaises(ValueError):
            restored.save_preferences({"android_quality": "invalid"})

    def test_opening_installed_app_while_running_does_not_start_an_install_job(self):
        self.service.settings["backend"] = "android"
        start, release = threading.Event(), threading.Event()
        def running(*_):
            self.service.state["device"].update(status="ready", serial="emulator-5554")
            start.set()
            release.wait(3)

        with patch.object(self.service, "_perform", side_effect=running), \
             patch("android_emulator.AndroidEmulator") as emulator, \
             patch("desktop_service.app_inventory", return_value={
                 "ding": {"installed": True, "version": "9.0.5"},
                 "tyys": {"installed": False, "version": ""},
             }), \
             patch("desktop_service.open_app") as open_app:
            self.service.dispatch("run")
            try:
                self.assertTrue(start.wait(1))
                self.service.dispatch("open_app", {"app": "ding"})
                self.service.phone_thread.join(2)
                open_app.assert_called_once_with(emulator.return_value, "ding")
                self.assertEqual(self.service.snapshot()["task"]["action"], "run")
                self.assertTrue(self.service.snapshot()["busy"])
                emulator.return_value.install_apk.assert_not_called()
            finally:
                release.set()
                self.service.thread.join(3)

    def test_headless_open_uses_the_app_without_starting_a_visible_mirror(self):
        self.service.settings["backend"] = "android"
        device = Mock(serial="emulator-5554")
        inventory = {"tyys": {"installed": True, "version": "2.9.7"}}
        with patch.object(self.service, "_device", return_value=device), \
             patch.object(self.service, "_inventory", return_value=inventory), \
             patch("desktop_service.open_app") as launch:
            self.service.dispatch("open_app", {"app": "tyys"})
            self.service.thread.join(2)
        result = self.service.snapshot()
        self.assertEqual(result["task"]["status"], "success", result["task"]["label"])
        self.assertIn("浙大体艺", result["task"]["label"])
        launch.assert_called_once_with(device, "tyys")
        self.assertEqual(result["phone"]["status"], "closed")

    def test_stopping_waiting_login_or_setup_cannot_leave_stale_flags(self):
        paused = threading.Event()
        release = threading.Event()
        def starting(*_):
            paused.set()
            release.wait(2)
            raise RunStopped()
        with patch.object(self.service, "_perform", side_effect=starting):
            self.service.dispatch("run")
            try:
                self.assertTrue(paused.wait(1))
                self.service.stop()
                self.service.stop()
                self.assertTrue(self.service.snapshot()["stopping"])
            finally:
                release.set()
                self.service.thread.join(3)
        self.assertIsNone(self.service.stop_flag)
        self.assertIsNone(self.service.pause_flag)
        self.assertFalse(list(self.service.storage.glob("*.flag")))
        self.assertFalse(self.service.snapshot()["stopping"])
        self.assertNotIn("恢复真实定位", self.service.snapshot()["task"]["label"])

    def test_invalid_serial_is_rejected_before_saving_credentials_or_starting(self):
        for serial in ("emulator-5555", "emulator-5590"):
            with self.subTest(serial=serial), self.assertRaisesRegex(ValueError, "编号"):
                self.service.save_preferences({"serial": serial})
        self.assertFalse(self.service.settings["serial"])

    def test_monitor_can_be_opened_during_point_session_without_delaying_stop(self):
        self.service.settings["backend"] = "android"
        self.service.headless = False
        start, release, mirrored = threading.Event(), threading.Event(), threading.Event()
        device = Mock(serial="emulator-5554")

        def running(*_):
            self.service.state["device"].update(status="ready", serial="emulator-5554")
            start.set()
            release.wait(3)

        with patch.object(self.service, "_perform", side_effect=running), \
             patch("android_emulator.AndroidEmulator", return_value=device), \
             patch.object(self.service, "_mirror", side_effect=lambda *_: mirrored.set()):
            self.service.dispatch("point_start", {"latitude": 10, "longitude": 20})
            try:
                self.assertTrue(start.wait(1))
                self.service.dispatch("phone_show")
                self.assertTrue(mirrored.wait(1))
                self.assertTrue(self.service.snapshot()["busy"])
                self.assertEqual(self.service.snapshot()["point"]["status"], "starting")
                self.service.stop()
            finally:
                release.set()
                self.service.thread.join(3)

    def test_login_confirmation_persists_but_changes_of_device_clear_it(self):
        self.service.save_preferences({"login_tyys": "confirmed", "speed": "5.2"})
        restored = DesktopService(Path(self.directory.name), headless=True)
        self.assertEqual(restored.settings["login_tyys"], "confirmed")
        restored.save_preferences({"avd": "Another_Device"})
        self.assertEqual(restored.settings["login_tyys"], "")
        self.assertEqual(restored.settings["speed"], "5.2")
        restored.close()

    def test_switching_backend_requires_a_new_device_check(self):
        self.service.settings["backend"] = "android"
        self.service.state["device"].update(status="ready", serial="emulator-5554")
        self.service.save_preferences({"backend": "ios"})
        self.assertEqual(self.service.state["device"]["status"], "unknown")
        self.assertEqual(self.service.state["device"]["serial"], "")

    def test_route_keeps_its_original_device_and_goals_after_preferences_change(self):
        self.service.save_preferences({"backend": "android", "minutes": "15", "distance_km": "2"})
        with patch.object(self.service, "_perform"):
            self.service.dispatch("run")
            self.service.thread.join(2)
        self.service.save_preferences({"backend": "ios", "minutes": "25", "distance_km": "3"})
        last = self.service.snapshot()["run"]
        self.assertEqual(last["backend"], "android")
        self.assertEqual(last["distanceKm"], 2.0)
        self.assertEqual(last["minutes"], 15)

    def test_route_and_settings_do_not_accept_arbitrary_files_or_passwords(self):
        with self.assertRaises(ValueError):
            self.service.route("../settings.json")
        with self.assertRaises(ValueError):
            self.service.save_preferences({"password": "should not be stored"})

    def test_saved_places_are_local_deduplicated_and_can_be_removed(self):
        point = {"label": "  西田径场  ", "latitude": 30.3, "longitude": 120.1}
        self.service.dispatch("save_place", point)
        self.service.dispatch("save_place", {**point, "label": "西田径场"})
        restored = DesktopService(self.directory.name, headless=True)
        self.addCleanup(restored.close)
        self.assertEqual(restored.snapshot()["places"], [{**point, "label": "西田径场"}])
        restored.dispatch("remove_place", point)
        self.assertEqual(restored.snapshot()["places"], [])
        for value in ({"latitude": "nan"}, {"longitude": 181}, {"label": "  "}):
            with self.assertRaises(ValueError):
                restored.dispatch("save_place", {**point, **value})

    def test_failure_saving_places_does_not_change_visible_state(self):
        point = {"label": "Sydney", "latitude": -33.865, "longitude": 151.21}
        with patch("os.replace", side_effect=PermissionError("read-only")), self.assertRaises(PermissionError):
            self.service.dispatch("save_place", point)
        self.assertEqual(self.service.snapshot()["places"], [])

    def test_route_snapshot_includes_the_complete_closed_loop_and_length(self):
        data = self.service.route("ZJGWestTrack.geojson")
        self.assertAlmostEqual(data["length"], 400, delta=1)
        self.assertEqual(data["coordinates"][0], data["coordinates"][-1])

    def test_stop_zeros_instantaneous_speed_and_preserves_average_inputs(self):
        self.service._consume_event(fix(1, speed=4.8, distance=48, elapsed=10))
        self.service._consume_event({"type": "run_state", "state": "stopped"})
        result = self.service.snapshot()["run"]
        self.assertEqual(result["speed"], 0)
        self.assertEqual(result["distance"] / result["elapsed"], 4.8)

    def test_start_resets_old_metrics_before_device_preparation_finishes(self):
        self.service.state["run"]["id"] = "previous-run"
        self.service._consume_event(fix(1, speed=4.8, distance=48, elapsed=10))
        started, released = threading.Event(), threading.Event()

        def prepare(*_):
            started.set()
            released.wait(3)

        with patch.object(self.service, "_perform", side_effect=prepare):
            self.service.dispatch("run")
            try:
                self.assertTrue(started.wait(1))
                result = self.service.snapshot()["run"]
                self.assertNotEqual(result["id"], "previous-run")
                self.assertEqual(result["status"], "starting")
                self.assertEqual((result["speed"], result["distance"], result["elapsed"], result["pointCount"]), (0, 0, 0, 0))
            finally:
                released.set()
                self.service.thread.join(2)

    def test_cancelling_preparation_leaves_a_stopped_run(self):
        with patch.object(self.service, "_perform", side_effect=RunStopped()):
            self.service.dispatch("run")
            self.service.thread.join(2)
        self.assertEqual(self.service.state["run"]["status"], "stopped")
        self.assertEqual(self.service.state["run"]["speed"], 0)


class LocalApiTests(unittest.TestCase):
    def test_api_requires_token_and_rejects_cross_origin_requests(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "index.html").write_text("test", encoding="utf-8")
            service = DesktopService(root / "state", headless=True)
            server = DesktopServer(service, root)
            server.start()
            try:
                with self.assertRaises(urllib.error.HTTPError) as rejected:
                    urllib.request.urlopen(server.origin + "/api/state")
                self.assertEqual(rejected.exception.code, 403)
                request = urllib.request.Request(server.origin + "/api/state", headers={"Authorization": "Bearer " + server.token})
                with urllib.request.urlopen(request) as response:
                    self.assertIn("settings", json.load(response))
                request.add_header("Origin", "https://untrusted.example")
                with self.assertRaises(urllib.error.HTTPError) as rejected:
                    urllib.request.urlopen(request)
                self.assertEqual(rejected.exception.code, 403)
            finally:
                server.close()
                service.close()


class DownloadOriginTests(unittest.TestCase):
    def test_official_app_and_tool_redirects_cannot_escape_allowed_origins(self):
        for key, url in (("tyys", "http://tyys.zju.edu.cn.attacker.test/cgapp-server/a.apk"),
                         ("tyys", "http://tyys.zju.edu.cn/not-the-download/a.apk"),
                         ("ding", "http://www.dingtalk.com/android/d/"),
                         ("ding", "https://user:pass@www.dingtalk.com/file.apk")):
            with self.subTest(url=url), self.assertRaises(ValueError):
                _app_url(key, url)
        with self.assertRaises(ValueError):
            _github_url("https://github.com.attacker.test/a.zip")
