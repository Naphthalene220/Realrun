import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from iap2loc import BluetoothLocation
from main import main
from motion import Motion
from run import follow_route
from util.route import FixedRoute


class BluetoothTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.session = dict(id="s1", transport="bt", running=True, authenticated=True,
                            subscribed=True, sent=1)
        self.sessions = [self.session]
        self.sentences = "gga,rmc"
        self.points = []
        self.location = BluetoothLocation()
        self.location.request = AsyncMock(side_effect=self.reply)
        self.route = FixedRoute([{"lat": 30, "lng": 120, "altitude": 4},
                                 {"lat": 30.001, "lng": 120.001, "altitude": 8}])

    def reply(self, path, data=None):
        if path == "state":
            return {"sessions": self.sessions}
        if path.startswith("log?"):
            text = f"rx 0xFFFA StartLocationInformation, sentences=[{self.sentences}], requested=[none]"
            return dict(last=1, entries=[dict(text=text)])
        if path == "target":
            self.points.append(data)
            return dict(ok=True, target=dict(data, resolvedAltitude=data["altitude"]))
        if path == "sessions/remove":
            self.assertEqual(data, {"id": "s1"})
            return dict(ok=True)
        self.fail(path)

    async def test_fixed_cli_without_subscription(self):
        self.session.update(subscribed=False, sent=0)
        with patch("iap2loc.BluetoothLocation", return_value=self.location), \
                patch("sys.argv", ["main.py", "--backend", "iap2loc", "--altitude", "-4.5", "--seconds", "1"]):
            await main()
        self.location.request.assert_awaited_with("sessions/remove", {"id": "s1"})
        self.assertEqual({p["altitude"] for p in self.points}, {-4.5})
        self.assertTrue(all({"speed", "bearing", "rate"}.isdisjoint(p) for p in self.points))

    async def test_wrong_session_or_subscription(self):
        self.sentences = "rmc"
        with self.assertRaisesRegex(RuntimeError, "GGA"):
            await self.location.check()
        self.session["subscribed"] = False
        with self.assertRaisesRegex(RuntimeError, "订阅"):
            await self.location.check()
        self.sessions.append(dict(self.session, id="s2"))
        with self.assertRaisesRegex(RuntimeError, "一个"):
            await self.location.clear()
        self.assertFalse(self.points)

    async def test_wrong_height(self):
        self.location.request.side_effect = [self.reply("state"),
            dict(ok=True, target=dict(mode="point", jitterAltitude=False, resolvedAltitude=0))]
        with self.assertRaisesRegex(RuntimeError, "海拔"):
            await self.location.set(30, 120, 4.5)

    async def test_check_is_read_only(self):
        with patch("iap2loc.interruptible_sleep", side_effect=lambda _: self.session.update(sent=2)):
            await self.location.check()
        self.assertFalse(self.points)

    async def test_dry_run_and_clear(self):
        with patch("sys.argv", ["main.py", "--backend", "iap2loc", "--dry-run", "--seconds", "1"]), \
                patch("iap2loc.BluetoothLocation") as backend:
            await main()
            backend.assert_not_called()
        await self.location.clear()
        self.location.request.assert_awaited_with("sessions/remove", {"id": "s1"})

    async def test_subscription_changes_keep_five_hz_and_altitude(self):
        motion = Motion(None, 3)
        def respond(path, data=None):
            if path == "state":
                self.session.update(subscribed=2 <= len(self.points) < 4, sent=0)
            self.assertIn(path, ("state", "target"))
            return self.reply(path, data)
        self.location.request.side_effect = respond
        await follow_route(self.location, self.route, 3, 1, {"profile": "constant"},
                           motion, offline=True, with_altitude=True)
        self.assertEqual(len(self.points), 6)
        for key in ("latitude", "longitude", "altitude"):
            self.assertTrue(all(a[key] < b[key] for a, b in zip(self.points, self.points[1:])))
        self.assertAlmostEqual(motion.distance, 3)
        self.assertAlmostEqual(motion.elapsed, 1)

    async def test_manual_start_only_waits_for_enter(self):
        self.session.update(subscribed=False, sent=0)
        with patch("iap2loc.wait_for_enter", new_callable=AsyncMock) as prompt:
            await follow_route(self.location, self.route, 3, 1, motion=Motion(None, 3),
                               offline=True, with_altitude=True, before_start=self.location.hold_start)
        prompt.assert_awaited_once()
        self.assertEqual(self.points[0], self.points[1])
        self.assertGreater(self.points[-1]["longitude"], self.points[0]["longitude"])

    async def test_disconnected_session_still_stops(self):
        self.session.update(subscribed=False, running=False)
        with self.assertRaisesRegex(RuntimeError, "未连接"):
            await self.location.set(30, 120, 4)
        self.assertFalse(self.points)

    async def test_cancel_while_waiting_disconnects(self):
        with patch("iap2loc.BluetoothLocation", return_value=self.location), \
                patch("sys.argv", ["main.py", "--backend", "iap2loc", "--wait-start"]), \
                patch("iap2loc.wait_for_enter", side_effect=asyncio.CancelledError):
            with self.assertRaises(asyncio.CancelledError):
                await main()
        self.location.request.assert_awaited_with("sessions/remove", {"id": "s1"})

    async def test_error_after_target_disconnects_only_original_session(self):
        with self.assertRaisesRegex(RuntimeError, "回放出错"):
            async with self.location:
                await self.location.set(30, 120, 4)
                self.sessions.append(dict(self.session, id="s2"))
                raise RuntimeError("回放出错")
        self.location.request.assert_awaited_with("sessions/remove", {"id": "s1"})

    async def test_replaced_session_not_removed(self):
        self.session["address"] = "original"
        with self.assertRaisesRegex(RuntimeError, "会话已更换"):
            async with self.location:
                await self.location.set(30, 120, 4)
                self.session["address"] = "replacement"
        self.location.request.assert_awaited_with("state")

    async def test_failed_auth_does_not_disconnect(self):
        self.session["authenticated"] = False
        with self.assertRaisesRegex(RuntimeError, "认证"):
            async with self.location:
                await self.location.set(30, 120, 4)
        self.location.request.assert_awaited_once_with("state")
