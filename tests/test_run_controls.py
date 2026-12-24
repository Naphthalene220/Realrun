import asyncio
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, Mock, patch

from run import follow_route
from util.route import FixedRoute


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
