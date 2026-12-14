import asyncio
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import AsyncMock, Mock, patch

from app_settings import load_settings
from desktop_service import DesktopService
from run import build_pace_model, follow_route
from util.route import FixedRoute
from worker import apply_profile


class RunSettingsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.service = DesktopService(self.temp.name, headless=True)
        self.addCleanup(self.service.close)
        self.service.settings["backend"] = "ios"

    def test_distance_is_visible_and_forwarded_to_both_workers(self):
        self.assertEqual(self.service.snapshot()["settings"].get("distance_km"), "4")
        for backend in ("ios", "android"):
            with self.subTest(backend=backend):
                self.service.save_preferences({"backend": backend, "distance_km": "0.4", "minutes": "0"})
                self.assertEqual(load_settings(self.service.settings_path)["distance_km"], "0.4")
                device = Mock(adb="SDK/platform-tools/adb.exe", serial="emulator-5554")
                with patch.object(self.service, "_device", return_value=device), \
                     patch.object(self.service, "_worker") as worker:
                    self.service._perform("run", {})
                args = worker.call_args.args[0]
                self.assertEqual(args[args.index("--distance-km") + 1], "0.4")

    def test_time_only_has_no_hidden_distance_cap_and_cli_keeps_config(self):
        config = {"targetDistance": 5000, "profile": "steady"}
        self.assertEqual(apply_profile(config, None)["targetDistance"], 5000)
        variation = apply_profile(config, "constant", distance_km=0)
        model = build_pace_model(5, duration_seconds=3600, variation=variation)
        model.step(dt=1200)
        self.assertFalse(model.reached_target())
        self.assertNotIn("inf", model.describe())
        self.assertEqual(apply_profile(config, "steady", distance_km=.4)["targetDistance"], 400)

    def test_at_least_one_valid_limit_is_required(self):
        for distance, minutes in (("0", "0"), ("-1", "1"), ("inf", "1"), ("nan", "1"), ("", "2")):
            with self.subTest(distance=distance), self.assertRaises(ValueError):
                self.service.save_preferences({"distance_km": distance, "minutes": minutes})
        self.service.save_preferences({"distance_km": "0", "minutes": "30"})
        self.assertEqual(self.service.settings["distance_km"], "0")

    def test_unrelated_settings_survive_a_bad_run_value_after_upgrade(self):
        self.service.settings_path.write_text(
            '{"backend":"android","sdk":"D:/Sdk","profile":"constant","speed":"nan","login_tyys":"saved"}',
            encoding="utf-8")
        settings = load_settings(self.service.settings_path)
        self.assertEqual(settings["sdk"], "D:/Sdk")
        self.assertEqual(settings["login_tyys"], "saved")
        self.assertEqual(round(1000 / float(settings["speed"])), 300)

    def test_pause_and_resume_only_control_the_current_route_job(self):
        ready = threading.Event()
        released = threading.Event()
        flags = []

        def run_job(*_):
            flags.append(os.environ.get("IOSREALRUN_PAUSE_FILE"))
            self.service._consume_event({"type": "run_state", "state": "running"})
            ready.set()
            released.wait(3)

        with self.assertRaises(ValueError):
            self.service.dispatch("pause")
        with patch.object(self.service, "_perform", side_effect=run_job):
            self.service.dispatch("run")
            try:
                self.assertTrue(ready.wait(1))
                self.assertTrue(flags[0])
                marker = Path(flags[0])
                self.service.dispatch("pause")
                self.assertTrue(marker.exists())
                self.service._consume_event({"type": "run_state", "state": "paused"})
                self.assertEqual(self.service.snapshot()["run"]["status"], "paused")
                self.service.dispatch("resume")
                self.assertFalse(marker.exists())
                self.service._consume_event({"type": "run_state", "state": "running"})
                self.service.dispatch("pause")
                self.service.stop()
                with self.assertRaises(ValueError):
                    self.service.dispatch("resume")
            finally:
                released.set()
                self.service.thread.join(3)
        self.assertFalse(marker.exists())


class RunTimingTests(unittest.IsolatedAsyncioTestCase):
    async def test_duration_sends_final_partial_interval_before_stopping(self):
        route = FixedRoute([{"lat": 0, "lng": 0}, {"lat": 0, "lng": .01}])
        positions = []
        async def write(lat, lng):
            positions.append(lng * 111195.08)
            await asyncio.sleep(.012)
        provider = Mock(set=AsyncMock(side_effect=write))
        with patch("run.DT", .2), patch("run.emit") as events:
            await asyncio.wait_for(follow_route(provider, route, 5, .31, {"profile": "constant"}), 1.5)
        self.assertAlmostEqual(positions[-1], 1.55, places=4)
        self.assertEqual(events.call_args.kwargs["reason"], "duration")

    async def test_pause_excludes_wall_time_and_does_not_jump_on_resume(self):
        route = FixedRoute([{"lat": 0, "lng": 0}, {"lat": 0, "lng": .01}])
        events = []
        coords = []
        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / "paused"

            async def accept(lat, lng):
                coords.append((lat, lng))
                if len(coords) == 2:
                    marker.touch()
                    asyncio.get_running_loop().call_later(.65, marker.unlink, True)

            def capture(event, **params):
                events.append((event, params))

            provider = Mock(set=AsyncMock(side_effect=accept))
            with patch.dict(os.environ, {"IOSREALRUN_PAUSE_FILE": str(marker)}), \
                 patch("run.emit", side_effect=capture), patch("run.DT", .04):
                start = time.monotonic()
                await asyncio.wait_for(follow_route(provider, route, 5, .44,
                                                   {"profile": "constant"}), 2.5)
            elapsed = time.monotonic() - start
        self.assertIn("paused", [e["state"] for kind, e in events if kind == "run_state"])
        self.assertGreater(elapsed, .95)
        self.assertLess(elapsed, 1.65)
        self.assertGreater(len(coords), 4)
        self.assertLess(max((b[1] - a[1]) * 111195 for a, b in zip(coords, coords[1:])), 1)
        self.assertAlmostEqual(coords[-1][1] * 111195, 2.2, places=3)

    async def test_stop_while_paused_does_not_resume_or_send_another_moving_fix(self):
        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / "pause"
            stop = Path(directory) / "stop"
            positions = []
            async def accept(lat, lng):
                positions.append((lat, lng))
                if len(positions) == 1:
                    marker.touch()
                    asyncio.get_running_loop().call_later(.23, stop.touch)

            route = FixedRoute([{"lat": 0, "lng": 0}, {"lat": 0, "lng": 1}])
            with patch.dict(os.environ, {"IOSREALRUN_PAUSE_FILE": str(marker), "IOSREALRUN_STOP_FILE": str(stop)}), \
                 patch("run.DT", .04):
                await asyncio.wait_for(follow_route(Mock(set=AsyncMock(side_effect=accept)),
                                                   route, 5, 5, {"profile": "constant"}), 1)
            self.assertEqual(len(set(positions)), 1)
