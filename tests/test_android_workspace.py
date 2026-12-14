import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import android_workspace as workspace
from android_emulator import AndroidEmulator, find_tool
from desktop_tools import APPS, download_app
from session_control import RunStopped


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.home = self.root / "profile"
        self.sdk = self.root / "sdk"
        self.settings = {"sdk": str(self.sdk), "android_home": str(self.home),
                         "avd": "Example", "serial": "emulator-5556"}
        self.addCleanup(patch.stopall)
        patch.dict(os.environ, {}).start()
        self.device = Mock(serial="emulator-5556", sdk=str(self.sdk))
        self.device.devices.return_value = [("emulator-5556", "device")]
        self.device.avds.return_value = ["Example"]
        self.device.start = AsyncMock(side_effect=AssertionError("started a second emulator"))
        patch("android_workspace.configure", return_value=(self.sdk, self.home)).start()
        patch("android_workspace.AndroidEmulator", return_value=self.device).start()
        patch("android_workspace.optimize_display").start()

    def test_attaches_to_the_matching_device_while_it_is_still_booting(self):
        self.device.command.side_effect = ["Example\nOK", str(self.home / "avd" / "Example.avd") + "\nOK"]
        self.device.check.side_effect = [RuntimeError("正在开机"), "emulator-5556"]
        self.device.wait_until_ready = AsyncMock(return_value="emulator-5556")
        result = workspace.ensure_device(self.settings)
        self.assertEqual(result.serial, "emulator-5556")
        self.device.start.assert_not_called()

    def test_explicit_device_and_avd_must_match_before_any_action(self):
        self.device.command.return_value = "OtherProfile\nOK"
        with self.assertRaisesRegex(RuntimeError, "不一致|其他|占用"):
            workspace.ensure_device(self.settings)
        self.device.start.assert_not_called()

    def test_shutdown_does_not_boot_an_absent_emulator(self):
        self.device.devices.return_value = []
        self.assertFalse(workspace.shutdown_device(self.settings))
        self.device.start.assert_not_called()
        self.device.command.assert_not_called()

    def test_shutdown_does_not_touch_an_unrelated_avd_at_the_same_port(self):
        self.device.command.return_value = "Unrelated\nOK"
        with self.assertRaisesRegex(RuntimeError, "不一致|取消|占用"):
            workspace.shutdown_device(self.settings)
        self.assertNotIn(("emu", "kill"), [call.args for call in self.device.command.call_args_list])

    def test_app_launch_waits_for_an_actual_foreground_window(self):
        outputs = iter(("mCurrentFocus=null", "mCurrentFocus=Window{a u0 net.crigh.mysport/.Home}"))
        def shell(*args, **_):
            if "resolve-activity" in args:
                return "net.crigh.mysport/.NewLauncher"
            if "start" in args:
                return "Status: ok\nComplete"
            if "dumpsys" in args:
                return next(outputs)
            raise AssertionError(args)

        self.device.command.side_effect = shell
        with patch("android_workspace.time.sleep"):
            workspace.open_app(self.device, "tyys")
        self.assertEqual(list(outputs), [])
        self.assertTrue(any("net.crigh.mysport/.NewLauncher" in call.args
                            for call in self.device.command.call_args_list))

    def test_android_rejecting_an_app_is_not_reported_as_success(self):
        self.device.command.return_value = "Error type 3\nActivity class does not exist."
        with self.assertRaisesRegex(RuntimeError, "入口|启动|不存在|无法"):
            workspace.open_app(self.device, "ding")

    def test_preserves_the_selected_miniprogram_when_dingtalk_is_already_foreground(self):
        self.device.command.return_value = "mCurrentFocus=Window{123 u0 com.alibaba.android.rimet/.MiniAppActivity}"
        self.assertEqual(workspace.open_app(self.device, "ding"), "foreground")
        self.device.command.assert_called_once_with("shell", "dumpsys", "window", "displays")

    def test_launch_does_not_assume_the_splash_is_a_logged_in_screen(self):
        self.device.command.side_effect = [
            "mCurrentFocus=null", "net.crigh.mysport/.ZdSplashActivity", "Status: ok",
            "mCurrentFocus=Window{101 u0 net.crigh.mysport/.ZdSplashActivity}",
            "mCurrentFocus=Window{102 u0 net.crigh.mysport/.LoginActivity}",
        ]
        with patch("android_workspace.time.sleep"):
            self.assertEqual(workspace.open_app(self.device, "tyys"), "login")

    def test_permission_dialog_must_belong_to_the_requested_app(self):
        def command(*args, **_):
            if "resolve-activity" in args:
                return "com.alibaba.android.rimet/.Home"
            if "start" in args:
                return "Status: ok"
            if "activity" in args:
                return "launchedFromPackage=net.crigh.mysport launchedFromFeature=null"
            return "mCurrentFocus=Window{a u0 com.android.permissioncontroller/.GrantPermissionsActivity}"

        self.device.command.side_effect = command
        with patch("android_workspace.time.monotonic", side_effect=[0, 0, 50]), \
             patch("android_workspace.time.sleep"), self.assertRaisesRegex(RuntimeError, "前台"):
            workspace.open_app(self.device, "ding")

    def test_first_use_discovers_versioned_command_line_tools_and_an_existing_avd(self):
        for folder, name in (("emulator", "emulator"), ("platform-tools", "adb")):
            binary = self.sdk / folder / (name + (".exe" if os.name == "nt" else ""))
            binary.parent.mkdir(parents=True)
            binary.touch()
        avd = self.home / "avd" / "Example.ini"
        avd.parent.mkdir(parents=True)
        avd.touch()
        info = workspace.environment_info(self.settings)
        self.assertTrue(info["ready"])
        self.assertTrue(info["created"])
        self.assertEqual(info["avd"], "Example")
        avd.unlink()
        self.assertFalse(workspace.environment_info(self.settings)["ready"])
        for version in ("9.0", "16.0"):
            manager = self.sdk / "cmdline-tools" / version / "bin" / "avdmanager.bat"
            manager.parent.mkdir(parents=True)
            manager.touch()
        self.assertEqual(workspace.avd_manager(self.sdk), manager)

    def test_unselected_virtual_device_is_never_shut_down_by_name_alone(self):
        self.device.command.side_effect = ["Example\nOK", str(self.root / "another.avd") + "\nOK"]
        with self.assertRaisesRegex(RuntimeError, "目录"):
            workspace.shutdown_device(self.settings)
        self.assertNotIn(("emu", "kill"), [call.args for call in self.device.command.call_args_list])

    def test_same_name_in_another_directory_cannot_receive_location_or_login(self):
        self.device.command.side_effect = ["Example\nOK", str(self.root / "another.avd") + "\nOK"]
        with self.assertRaisesRegex(RuntimeError, "目录"):
            workspace.ensure_device(self.settings)
        self.device.check.assert_not_called()

    def test_restart_of_powered_off_device_starts_once_without_kill(self):
        self.device.devices.return_value = []
        self.device.start = AsyncMock(return_value=self.device.serial)
        self.device.command.return_value = str(self.home / "avd" / "Example.avd") + "\nOK"
        self.assertEqual(workspace.restart_device(self.settings), self.device)
        self.device.start.assert_awaited_once()
        self.assertEqual([call.args for call in self.device.command.call_args_list], [("emu", "avd", "path")])

    def test_missing_version_does_not_make_installed_app_disappear(self):
        self.device.command.side_effect = ["package:net.crigh.mysport", RuntimeError("no version name")]
        info = workspace.app_inventory(self.device)
        self.assertTrue(info["tyys"]["installed"])
        self.assertEqual(info["tyys"]["version"], "")

    def test_accidental_wrong_sdk_path_is_not_replaced_by_another_sdk(self):
        fallback = self.root / "other" / "platform-tools" / ("adb.exe" if os.name == "nt" else "adb")
        fallback.parent.mkdir(parents=True)
        fallback.touch()
        with patch.dict(os.environ, {"ANDROID_HOME": str(fallback.parents[1])}):
            with self.assertRaisesRegex(RuntimeError, "SDK"):
                find_tool("adb", self.sdk)

    def test_previously_downloaded_official_package_can_be_used_offline(self):
        target = self.root / "downloads" / "tyys.apk"
        target.parent.mkdir()
        target.write_bytes(b"signed apk fixture")
        with patch("desktop_tools.data_dir", return_value=self.root), \
             patch("desktop_tools.apk_certificate", return_value=APPS["tyys"]["certificate"]), \
             patch("desktop_tools.urllib.request.build_opener", side_effect=AssertionError("unexpected download")):
            self.assertEqual(download_app("tyys", use_cache=True), target)

    def test_invalid_cached_package_is_never_selected(self):
        target = self.root / "downloads" / "dingtalk.apk"
        target.parent.mkdir()
        target.write_bytes(b"not an apk")
        with patch("desktop_tools.data_dir", return_value=self.root), \
             patch("desktop_tools.download_file", side_effect=RuntimeError("no network")):
            with self.assertRaisesRegex(RuntimeError, "no network"):
                download_app("ding", use_cache=True)


class AndroidBootTests(unittest.IsolatedAsyncioTestCase):
    async def test_cli_start_reuses_the_same_managed_profile_as_desktop(self):
        from worker import android_action
        args = SimpleNamespace(sdk="D:/Sdk", serial="emulator-5560", avd="QA_Avd", gpu="host",
                               android_home="D:/Profile", headless=True, start_emulator=True, list_android=False)
        with patch("android_workspace.ensure_device", return_value=Mock(serial=args.serial)) as ensure, \
             patch("android_emulator.AndroidEmulator", side_effect=AssertionError("duplicate boot")):
            await android_action(args)
        settings = ensure.call_args.args[0]
        self.assertEqual(settings["avd"], args.avd)
        self.assertEqual(settings["android_home"], args.android_home)
        self.assertEqual(settings["serial"], args.serial)

    async def test_startup_honours_the_requested_serial_even_when_names_match(self):
        with patch("android_emulator.find_tool", return_value="adb"):
            device = AndroidEmulator(serial="emulator-5556")
        device.devices = Mock(return_value=[("emulator-5554", "device"), ("emulator-5556", "device")])
        async def fail_wait(*_):
            raise AssertionError("ignored a ready device")
        def command(_self, *args, **kwargs):
            return "Example\nOK" if args[0] == "emu" else "1"
        with tempfile.TemporaryDirectory() as tmp, \
             patch("android_emulator.find_tool", return_value="adb"), \
             patch.object(AndroidEmulator, "command", command), \
             patch("android_emulator.interruptible_sleep", side_effect=fail_wait):
            log = Path(tmp) / "boot.log"
            log.touch()
            serial = await device._wait_for_startup("Example", Mock(poll=lambda: None), log)
        self.assertEqual(serial, "emulator-5556")


class ApkInstallerTests(unittest.TestCase):
    def test_installer_reports_compilation_progress_and_handles_slow_large_apks(self):
        process = Mock(returncode=0)
        process.communicate.side_effect = [subprocess.TimeoutExpired("adb", 3),
                                           ("Performing Streamed Install\nSuccess\n", None)]
        messages = []
        with tempfile.TemporaryDirectory() as tmp, patch("android_emulator.find_tool", return_value="adb"), \
             patch("android_emulator.data_dir", return_value=Path(tmp)), \
             patch("android_emulator.external_popen", return_value=process):
            device = AndroidEmulator(serial="emulator-5554")
            device.check = Mock()
            apk = Path(tmp) / "large.apk"
            apk.touch()
            self.assertIn("Success", device.install_apk(apk, message=messages.append))
        self.assertTrue(any("安装" in message for message in messages))

    def test_cancel_ends_only_the_adb_install_client(self):
        process = Mock()
        process.poll.return_value = None
        process.communicate.side_effect = subprocess.TimeoutExpired("adb", 3)
        with tempfile.TemporaryDirectory() as tmp, patch("android_emulator.find_tool", return_value="adb"), \
             patch("android_emulator.data_dir", return_value=Path(tmp)), \
             patch("android_emulator.external_popen", return_value=process), \
             patch("android_emulator.raise_if_stopped", side_effect=[None, RunStopped()]):
            device = AndroidEmulator(serial="emulator-5554")
            device.check = Mock()
            apk = Path(tmp) / "cancel.apk"
            apk.touch()
            with self.assertRaises(RunStopped):
                device.install_apk(apk, message=lambda _: None)
            process.terminate.assert_called_once()
