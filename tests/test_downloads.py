import hashlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from desktop_tools import download_file
from session_control import RunStopped


class Response(io.BytesIO):
    def __init__(self, payload, *, start=0, total=10, version='"file-v1"'):
        super().__init__(payload)
        self.status = 206 if start else 200
        self.headers = {"Content-Length": str(total - start), "ETag": version}
        if start:
            self.headers["Content-Range"] = f"bytes {start}-{total - 1}/{total}"

    def geturl(self):
        return "https://example.test/app.apk"


class DownloadTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.file = Path(temp.name) / "app.apk"
        self.addCleanup(patch.stopall)
        self.remote = patch("desktop_tools.urllib.request.build_opener").start().return_value.open
        self.check = Mock()
        self.progress = Mock()

    def fetch(self):
        with patch("time.sleep"):
            return download_file("https://example.test/app.apk", self.file, self.check, self.progress,
                                 hashlib.sha256(b"0123456789").hexdigest(), 10)

    def test_interrupted_transfer_continues_at_verified_offset(self):
        self.remote.side_effect = [Response(b"0123"), Response(b"456789", start=4)]
        self.assertEqual(self.fetch().read_bytes(), b"0123456789")
        headers = dict(self.remote.call_args.args[0].header_items())
        self.assertEqual(headers["Range"], "bytes=4-")
        self.assertEqual(headers["If-range"], '"file-v1"')
        self.progress.assert_called_with(10, 10)

    def test_server_ignoring_range_restarts_without_mixing_versions(self):
        self.remote.side_effect = [Response(b"bad"), Response(b"0123456789", version='"file-v2"')]
        self.assertEqual(self.fetch().read_bytes(), b"0123456789")
        self.assertEqual(self.remote.call_count, 2)

    def test_wrong_range_never_replaces_a_previous_offline_copy(self):
        self.file.write_bytes(b"old")
        self.remote.side_effect = [Response(b"0123"), Response(b"56789", start=5)]
        with self.assertRaises(ValueError):
            self.fetch()
        self.assertEqual(self.file.read_bytes(), b"old")
        self.assertEqual(list(self.file.parent.glob("*.part")), [])

    def test_timeouts_are_bounded_and_cancel_is_never_retried(self):
        self.remote.side_effect = TimeoutError()
        with self.assertRaisesRegex(RuntimeError, "下载"):
            self.fetch()
        self.assertEqual(self.remote.call_count, 3)
        self.remote.reset_mock()
        self.remote.side_effect = [Response(b"0123")]
        self.progress.side_effect = RunStopped()
        with self.assertRaises(RunStopped):
            self.fetch()
        self.assertEqual(self.remote.call_count, 1)
        self.assertEqual(list(self.file.parent.iterdir()), [])
