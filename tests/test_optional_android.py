import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from desktop_service import DesktopService


class OptionalAndroidTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        installer = patch("desktop_service.APP_DIR", self.root)
        installer.start()
        self.addCleanup(installer.stop)
        discovery = patch("desktop_service.environment_info", return_value={"ready": True, "sdk": "D:/Sdk"})
        self.discover = discovery.start()
        self.addCleanup(discovery.stop)

    def start(self):
        service = DesktopService(self.root / "prefs", headless=True)
        self.addCleanup(service.close)
        return service

    def test_new_iphone_install_does_not_probe_android(self):
        service = self.start()
        self.discover.assert_not_called()
        self.assertEqual(service.settings["backend"], "ios")
        self.assertEqual(service.settings["android_enabled"], "no")
        self.assertFalse(service.snapshot()["android"]["ready"])
        self.assertFalse(service.snapshot()["busy"])
        self.assertIsNone(service.snapshot()["point"]["target"])
        self.assertAlmostEqual(service.snapshot()["home"]["latitude"], 30.305078)
        self.assertAlmostEqual(service.snapshot()["home"]["longitude"], 120.0753432)

    def test_installer_opt_in_can_be_switched_off_without_forgetting_apps(self):
        (self.root / "RealRun.ini").write_text("[Features]\nAndroid=1\n", encoding="utf-8")
        service = self.start()
        self.assertEqual(service.settings["backend"], "android")
        self.assertEqual(service.settings["android_enabled"], "yes")
        self.discover.assert_called_once()
        service.save_preferences({"sdk": "D:/Sdk"})
        service.save_preferences({"login_tyys": "old-confirmation", "app": "ding"})
        self.discover.reset_mock()
        service.save_preferences({"android_enabled": "no"})
        self.assertEqual(service.settings["backend"], "ios")
        self.assertFalse(service.snapshot()["android"]["ready"])
        service.close()
        restored = self.start()
        self.discover.assert_not_called()
        self.assertEqual(restored.settings["android_enabled"], "no")
        restored.save_preferences({"backend": "android"})
        self.discover.assert_called_once()
        self.assertEqual(restored.settings["android_enabled"], "yes")
        self.assertEqual(restored.settings["login_tyys"], "old-confirmation")
        self.assertEqual(restored.settings["app"], "ding")
        self.assertEqual(restored.settings["sdk"], "D:/Sdk")
        with self.assertRaises(ValueError):
            restored.save_preferences({"android_enabled": "maybe"})

    def test_existing_configuration_remains_available_on_upgrade(self):
        prefs = self.root / "prefs"
        prefs.mkdir()
        (prefs / "settings.json").write_text(json.dumps({"backend": "ios", "avd": "Existing", "speed": "3.8"}))
        (self.root / "RealRun.ini").write_text("[Features]\nAndroid=0\n", encoding="utf-8")
        service = self.start()
        self.assertEqual(service.settings["android_enabled"], "yes")
        self.assertEqual(service.settings["backend"], "ios")
        self.assertEqual(service.settings["speed"], "3.8")
        self.assertEqual(service.settings["avd"], "Existing")

    def test_unreadable_installer_defaults_fall_back_to_iphone(self):
        (self.root / "RealRun.ini").write_bytes(b"\xffbad")
        self.assertEqual(self.start().settings["android_enabled"], "no")
        self.discover.assert_not_called()
