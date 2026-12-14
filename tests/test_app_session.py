import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

import android_workspace
from desktop_service import DesktopService
from desktop_tools import APPS, download_app


class AppSessionTests(unittest.TestCase):
    """Only the app gets to handle credentials. Location waits for first-time setup."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.service = DesktopService(self.root, headless=True)
        self.service.save_preferences({"backend": "android"})
        self.device = Mock(serial="emulator-5556", adb="D:/Sdk/platform-tools/adb.exe")
        self.addCleanup(patch.stopall)
        patch.object(self.service, "_device", return_value=self.device).start()
        self.worker = patch.object(self.service, "_worker").start()
        self.inventory = patch("desktop_service.app_inventory", return_value=self.packages(True)).start()
        self.launch = patch("desktop_service.open_app", return_value="foreground").start()
        self.focus = patch("desktop_service.foreground_status", create=True, return_value="foreground").start()
        self.download = patch("desktop_service.download_app", return_value="tyys.apk").start()
        self.addCleanup(self.service.close)

    @staticmethod
    def packages(installed):
        return {"tyys": {"installed": installed, "version": "2.9.7" if installed else ""},
                "ding": {"installed": True, "version": "9.0.5"}}

    def pending(self, key):
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            state = self.service.snapshot()
            login = state.get("login")
            if login and login["app"] == key and not login["checking"]:
                self.worker.assert_not_called()
                return login
            if not state["busy"]:
                break
            time.sleep(.01)
        self.fail("未等待登录就继续了 " + str(state["task"]))

    def done(self, status="success"):
        self.service.thread.join(3)
        state = self.service.snapshot()
        self.assertFalse(state["busy"])
        self.assertEqual(state["task"]["status"], status, state["task"])
        self.assertIsNone(state.get("login"))

    def test_first_run_installs_once_and_waits_for_explicit_confirmation(self):
        self.inventory.side_effect = [self.packages(False), self.packages(True)]
        self.service.dispatch("run", {"app": "tyys"})
        self.pending("tyys")
        self.download.assert_called_once()
        self.device.install_apk.assert_called_once()
        self.launch.assert_called_once_with(self.device, "tyys")
        with self.assertRaises(ValueError):
            self.service.dispatch("confirm_login", {"app": "ding"})
        self.service.dispatch("confirm_login", {"app": "tyys"})
        self.done()
        self.worker.assert_called_once()
        data = json.loads(self.service.settings_path.read_text(encoding="utf-8"))
        self.assertTrue(data["login_tyys"])
        self.assertFalse(data["login_ding"])
        self.assertFalse({"password", "cookies", "token"} & data.keys())

    def test_confirmed_app_goes_directly_to_location_without_reinstall_or_window(self):
        self.service.save_preferences({"login_tyys": "previous"})
        self.service.dispatch("run", {"app": "tyys"})
        self.done()
        self.launch.assert_called_once_with(self.device, "tyys")
        self.worker.assert_called_once()
        self.download.assert_not_called()
        self.device.install_apk.assert_not_called()

    def test_login_page_overrides_saved_confirmation_and_rechecks_before_start(self):
        self.service.save_preferences({"login_ding": "previous", "login_tyys": "unchanged"})
        self.launch.return_value = "login"
        self.focus.return_value = "login"
        self.service.dispatch("point_start", {"app": "ding", "latitude": 22, "longitude": 110})
        self.assertIn("登录", self.pending("ding")["message"])
        self.assertFalse(self.service.settings["login_ding"])
        self.service.dispatch("confirm_login", {"app": "ding"})
        self.pending("ding")
        self.focus.return_value = "foreground"
        self.service.dispatch("confirm_login", {"app": "ding"})
        self.done()
        self.worker.assert_called_once()
        self.assertTrue(self.service.settings["login_ding"])
        self.assertEqual(self.service.settings["login_tyys"], "unchanged")

    def test_reinstall_clears_old_marker_and_cancel_sends_no_coordinate(self):
        self.inventory.side_effect = [self.packages(False), self.packages(True)]
        self.service.save_preferences({"login_tyys": "previous"})
        self.service.dispatch("run", {"app": "tyys"})
        self.pending("tyys")
        self.service.stop()
        self.done("stopped")
        self.assertFalse(self.service.settings["login_tyys"])
        self.worker.assert_not_called()
        self.assertEqual(self.service.snapshot()["run"]["pointCount"], 0)

    def test_pure_location_never_opens_a_third_party_app(self):
        self.service.dispatch("run")
        self.done()
        self.launch.assert_not_called()
        self.inventory.assert_not_called()
        self.worker.assert_called_once()

    def test_login_confirmation_is_not_accepted_on_an_unrelated_screen(self):
        self.focus.return_value = None
        self.service.dispatch("confirm_login", {"app": "tyys"})
        self.done("error")
        self.assertFalse(self.service.settings["login_tyys"])

    def test_device_app_cache_only_accepts_verified_packages(self):
        apks = self.root / "apks"
        apks.mkdir()
        (apks / "ZjuTyys-2.9.8.apk").write_bytes(b"invalid")
        official = apks / "ZjuTyys-2.9.7.apk"
        official.write_bytes(b"official")
        def certificate(path):
            return APPS["tyys"]["certificate"] if path == official else "wrong"
        with patch("desktop_tools.data_dir", return_value=self.root), \
             patch("desktop_tools.apk_certificate", side_effect=certificate), \
             patch("desktop_tools.urllib.request.build_opener", side_effect=AssertionError("unexpected download")):
            self.assertEqual(download_app("tyys", use_cache=True, home=self.root), official)


class ForegroundTests(unittest.TestCase):
    def test_identifies_only_explicit_app_and_system_prompts(self):
        device = Mock()
        for component, expected in (
            ("com.alibaba.android.rimet/.PrivacyPolicyActivity", "privacy"),
            ("com.alibaba.android.rimet/.SplashActivity", "starting"),
            ("com.alibaba.android.rimet/com.alibaba.login.UserLoginActivity", "login"),
            ("com.alibaba.android.rimet/.MainActivity", "foreground"),
            ("net.crigh.mysport/.LoginActivity", None),
            ("com.example.com.alibaba.android.rimet/.MainActivity", None),
        ):
            with self.subTest(component=component):
                device.command.return_value = "mCurrentFocus=Window{012 u0 " + component + "}"
                self.assertEqual(android_workspace.foreground_status(device, "ding"), expected)

    def test_only_permission_prompt_for_the_selected_package_is_accepted(self):
        device = Mock()
        device.command.side_effect = [
            "mCurrentFocus=Window{012 u0 com.android.permissioncontroller/.GrantPermissionsActivity}",
            "launchedFromPackage=net.crigh.mysport launchedFromFeature=null",
        ]
        self.assertEqual(android_workspace.foreground_status(device, "tyys"), "permission")
