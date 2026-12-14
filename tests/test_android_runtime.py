from dataclasses import replace
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

import android_runtime as runtime
from desktop_service import DesktopService
from session_control import RunStopped


class AndroidRuntimeTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.directory = self.root / 'prefs'
        self.fixture = self.root / 'local.zip'

    def archive(self, extra=None):
        part = runtime.COMPONENTS[0]
        with zipfile.ZipFile(self.fixture, "w") as file:
            file.writestr("platform-tools/adb.exe", b"offline test stub")
            if extra:
                file.writestr(extra, b"bad")
        return replace(part, size=self.fixture.stat().st_size, checksum=hashlib.sha1(self.fixture.read_bytes()).hexdigest())

    def test_install_cannot_be_started_without_explicit_consent_or_when_disabled(self):
        service = DesktopService(self.directory, headless=True)
        self.addCleanup(service.close)
        with patch("android_runtime.download_file") as network:
            with self.assertRaises(ValueError):
                service.dispatch("setup_android", {"accepted": True})
            service.save_preferences({"backend": "android"})
            for values in ({}, {"accepted": False}, {"accepted": "true"}):
                with self.assertRaises(ValueError):
                    service.dispatch("setup_android", values)
            network.assert_not_called()

    def test_pinned_digests_and_zip_paths_are_checked_before_install(self):
        target = self.root / "stage"
        part = self.archive()
        with self.assertRaisesRegex(ValueError, "校验"):
            runtime.verify_archive(self.fixture, replace(part, checksum="0" * 40))
        for bad in ("platform-tools/../../outside", "../outside", "platform-tools/C:/outside",
                    "platform-tools/data:stream", "emulator/wrong-root", "platform-tools/CON"):
            with self.subTest(name=bad):
                with self.assertRaises(ValueError):
                    runtime.unpack_component(self.fixture, self.archive(bad), target)
        self.assertFalse((self.root / "outside").exists())

    def test_preparation_with_local_fixtures_selects_verified_sdk_and_keeps_download_optional(self):
        service = DesktopService(self.directory, headless=True)
        self.addCleanup(service.close)
        service.save_preferences({"backend": "android", "sdk": str(self.root / "no-sdk")})
        sdk = runtime.runtime_sdk(self.directory)
        for component in runtime.COMPONENTS:
            for name in component.required:
                path = sdk / component.folder / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
        (sdk / runtime.MARKER).touch()
        with patch("android_runtime.download_file") as network, patch("android_workspace.java_environment") as java:
            service.dispatch("setup_android", {"accepted": True})
            service.thread.join(3)
            status = service.snapshot()
            self.assertEqual(status["task"]["status"], "success", status["task"])
            self.assertTrue(status["android"]["ready"])
            self.assertFalse(status["android"]["created"])
            self.assertEqual(status["settings"]["sdk"], str(sdk))
            with self.assertRaisesRegex(ValueError, "已有"):
                service.dispatch("setup_android", {"accepted": True})
            network.assert_not_called()
            java.assert_not_called()

    def test_stopped_download_does_not_override_the_selected_sdk(self):
        service = DesktopService(self.directory, headless=True)
        self.addCleanup(service.close)
        previous = str(self.root / "previous")
        service.save_preferences({"backend": "android", "sdk": previous})
        def cancel(storage, message, progress):
            progress(400, 800)
            self.assertEqual(service.snapshot()["transfer"]["done"], 400)
            raise RunStopped()
        with patch("desktop_service.prepare_runtime", side_effect=cancel):
            service.dispatch("setup_android", {"accepted": True})
            service.thread.join(3)
        status = service.snapshot()
        self.assertEqual(status["settings"]["sdk"], previous)
        self.assertEqual(status["task"]["status"], "stopped")
        self.assertIsNone(status.get("transfer"))

    def test_successful_parts_survive_cancellation_and_existing_files_are_preserved(self):
        part = self.archive()
        def local_source(url, target, *args, **kwargs):
            Path(target).parent.mkdir(parents=True, exist_ok=True)
            Path(target).write_bytes(self.fixture.read_bytes())
            kwargs["validate_file"](Path(target))
            return Path(target)
        with patch.object(runtime, "COMPONENTS", (part,)), patch.object(runtime, "download_file", side_effect=local_source) as fetch, \
                patch.object(runtime, "check_space"):
            with patch.object(runtime, "unpack_component", side_effect=RunStopped()):
                with self.assertRaises(RunStopped):
                    runtime.prepare_runtime(self.directory)
            sdk = runtime.prepare_runtime(self.directory)
            fetch.assert_called_once()
            self.assertEqual((sdk / "platform-tools/adb.exe").read_bytes(), b"offline test stub")
            (sdk / "note").write_text("existing")
            self.assertEqual(runtime.prepare_runtime(self.directory), sdk)
            self.assertEqual((sdk / "note").read_text(), "existing")
            fetch.assert_called_once()

    def test_unmanaged_directories_are_never_overwritten(self):
        root = runtime.runtime_sdk(self.directory)
        root.mkdir(parents=True)
        (root / "personal.txt").write_text("leave")
        with patch.object(runtime, "download_file") as download, self.assertRaises(RuntimeError):
            runtime.prepare_runtime(self.directory)
        download.assert_not_called()
        self.assertEqual((root / "personal.txt").read_text(), "leave")

    def test_own_profile_is_created_once_without_java_and_cannot_replace_an_existing_avd(self):
        home = self.root / "phone"
        runtime.create_profile(home, "Local_15")
        ini = home / "avd/Local_15.ini"
        config = home / "avd/Local_15.avd/config.ini"
        self.assertIn("target=android-35", ini.read_text())
        self.assertIn("hw.lcd.width=720", config.read_text())
        config.write_text("existing")
        with self.assertRaises(RuntimeError):
            runtime.create_profile(home, "Local_15")
        self.assertEqual(config.read_text(), "existing")
        with self.assertRaises(ValueError):
            runtime.create_profile(home, "../elsewhere")

    def test_only_pinned_google_archives_are_accepted_and_size_is_reported(self):
        for component in runtime.COMPONENTS:
            runtime.check_download_url(component.url)
        self.assertEqual(sum(part.size for part in runtime.COMPONENTS), 2203617852)
        for url in ("http://dl.google.com/android/repository/foo.zip", "https://dl.google.com.example/x",
                    "https://dl.google.com/android/repository/another.zip"):
            with self.assertRaises(ValueError):
                runtime.check_download_url(url)
