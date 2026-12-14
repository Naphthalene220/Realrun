import configparser
import copy
import hashlib
import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from app_update import ASSET_NAME, GITHUB_REPOSITORY, UpdateError, download_update, parse_release, validate_download_url
from desktop_tools import ensure_scrcpy


PAYLOAD = b"installer fixture"


class InstallerUpgradeTests(unittest.TestCase):
    def test_v150_can_find_the_installer_and_reuse_its_original_install_mode(self):
        # v1.5.0 requires an exact asset URL and passes /DIR without a scope flag.
        script = (Path(__file__).resolve().parents[1] / "installer.iss").read_text(encoding="utf-8-sig")
        config = configparser.ConfigParser(interpolation=None)
        config.read_string("[Setup]" + script.split("[Setup]", 1)[1].split("\n[", 1)[0])
        setup = config["Setup"]
        self.assertEqual(GITHUB_REPOSITORY, "Obladi0617/Realrun")
        self.assertEqual(ASSET_NAME, "iOS-RealRun-Setup.exe")
        self.assertEqual(setup["OutputBaseFilename"] + ".exe", ASSET_NAME)
        self.assertEqual(setup["AppId"], "{{8DB6C5C5-4F4D-4AA8-AF5A-2EAA4A153C5F}")
        self.assertIn("dialog", setup["PrivilegesRequiredOverridesAllowed"].split())
        self.assertTrue(setup.getboolean("UsePreviousPrivileges", fallback=True))


def release(version="v99.0.0"):
    return {
        "tag_name": version, "draft": False, "prerelease": False,
        "assets": [{"name": ASSET_NAME, "state": "uploaded", "size": len(PAYLOAD),
                    "digest": "sha256:" + hashlib.sha256(PAYLOAD).hexdigest(),
                    "browser_download_url": f"https://github.com/{GITHUB_REPOSITORY}/releases/download/{version}/{ASSET_NAME}"}],
    }


class DownloadResponse(io.BytesIO):
    status = 200

    def __init__(self, payload):
        super().__init__(payload)
        self.headers = {"Content-Length": str(len(payload))}

    def geturl(self):
        return "https://release-assets.githubusercontent.com/test"


class PhoneToolTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.addCleanup(patch.stopall)
        patch("desktop_tools.data_dir", return_value=self.root).start()
        patch("desktop_tools.shutil.which", return_value=None).start()
        self.releases = patch("desktop_tools.urllib.request.urlopen").start()
        self.fetch = patch("desktop_tools.download_file", side_effect=self.make_archive).start()

    def make_archive(self, url, target, validator, *args, **kwargs):
        target.parent.mkdir(exist_ok=True)
        with zipfile.ZipFile(target, "w") as archive:
            archive.writestr(target.stem + "/scrcpy.exe", b"test-only")
        return target

    def provide(self, version, **overrides):
        import json
        name = f"scrcpy-win64-{version}.zip"
        asset = {"name": name, "digest": "sha256:" + "b" * 64, "size": 100,
                 "browser_download_url": f"https://github.com/Genymobile/scrcpy/releases/download/{version}/{name}"}
        self.releases.return_value = io.BytesIO(json.dumps({
            "tag_name": version, "assets": [{**asset, **overrides}]
        }).encode())

    def test_two_and_three_part_tags_and_explicit_tool_refresh(self):
        self.provide("v5.0.1")
        old = ensure_scrcpy()
        self.provide("v5.1")
        self.assertEqual(old, ensure_scrcpy())
        current = ensure_scrcpy(refresh=True)
        self.assertIn("v5.1", current.parts)
        self.assertEqual(current, ensure_scrcpy())
        self.assertEqual(self.fetch.call_count, 2)

    def test_bootstrap_from_two_part_stable_tag(self):
        self.provide("v5.1")
        self.assertEqual(ensure_scrcpy().name, "scrcpy.exe")
        self.assertEqual(self.fetch.call_args.args[4:6], ("b" * 64, 100))

    def test_incomplete_and_redirected_tool_releases_remain_blocked(self):
        for tag, overrides in (("v5", {}), ("v5.1-beta", {}), ("v5.1", {"digest": None}),
                              ("v5.1", {"browser_download_url": "https://github.com/other/download"})):
            with self.subTest(tag=tag, overrides=overrides):
                self.provide(tag, **overrides)
                with self.assertRaises(ValueError):
                    ensure_scrcpy()
        self.fetch.assert_not_called()


class UpdatesTests(unittest.TestCase):
    def test_update_download_recovers_after_a_temporary_timeout(self):
        with tempfile.TemporaryDirectory() as folder, patch("time.sleep"), \
             patch("app_update.urllib.request.build_opener") as opener:
            opener.return_value.open.side_effect = [TimeoutError(), DownloadResponse(PAYLOAD)]
            path = download_update(parse_release(release()), directory=folder)
            self.assertEqual(path.read_bytes(), PAYLOAD)
            self.assertEqual(opener.return_value.open.call_count, 2)

    def test_verified_cached_installer_is_reused_but_replacement_is_detected(self):
        import app_update

        with tempfile.TemporaryDirectory() as directory:
            update = parse_release(release())
            path = self.download(PAYLOAD, directory)
            with patch("app_update.urllib.request.build_opener", side_effect=AssertionError("extra network call")) as opener:
                self.assertEqual(download_update(update, directory=directory), path)
                opener.assert_not_called()
            path.write_bytes(b"X" * len(PAYLOAD))
            with self.assertRaises(UpdateError):
                app_update.verify_installer(path, update)

    def test_only_new_stable_release(self):
        self.assertIsNotNone(parse_release(release("v1.10.0"), "1.9.9"))
        self.assertIsNone(parse_release(release("v1.3.0"), "1.3.0"))
        preview = release()
        preview["prerelease"] = True
        self.assertIsNone(parse_release(preview))

    def test_untrusted_asset_and_missing_hash_are_rejected(self):
        for field, value in (("browser_download_url", "https://example.com/install.exe"),
                             ("digest", None), ("size", 0)):
            with self.subTest(field=field):
                data = copy.deepcopy(release())
                data["assets"][0][field] = value
                with self.assertRaises(UpdateError):
                    parse_release(data)

    def test_redirects_must_stay_on_https_github_asset_hosts(self):
        for url in ("http://github.com/file", "https://github.com.attacker.test/file", "https://localhost/file",
                    "https://user:pass@github.com/file"):
            with self.subTest(url=url), self.assertRaises(UpdateError):
                validate_download_url(url)

    def download(self, body, directory):
        with patch("app_update.urllib.request.build_opener") as opener:
            opener.return_value.open.return_value = DownloadResponse(body)
            return download_update(parse_release(release()), directory=directory)

    def test_verified_download_is_saved(self):
        with tempfile.TemporaryDirectory() as directory:
            result = self.download(PAYLOAD, directory)
            self.assertEqual(result.read_bytes(), PAYLOAD)
            self.assertEqual(list(Path(directory).glob("*.part")), [])

    def test_corrupt_truncated_and_oversized_downloads_are_removed(self):
        for body in (PAYLOAD[:-1], b"X" * len(PAYLOAD), PAYLOAD + b"extra"):
            with self.subTest(body=body), tempfile.TemporaryDirectory() as directory:
                with self.assertRaises(UpdateError):
                    self.download(body, directory)
                self.assertEqual(list(Path(directory).iterdir()), [])
