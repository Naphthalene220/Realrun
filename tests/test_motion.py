import csv
import io
import json
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from main import main
from motion import Motion
from run import MetricRoute, follow_route
from util.route import FixedRoute, load_route


TRACK = FixedRoute([{"lat": 0, "lng": 0}, {"lat": 0, "lng": .001},
                    {"lat": .001, "lng": .001}])


def rows(stream):
    return [{k: float(v) for k, v in r.items()} for r in csv.DictReader(stream.getvalue().splitlines())]


class MotionTests(unittest.IsolatedAsyncioTestCase):
    async def test_fixed_altitude_overrides_profile_and_lap_offsets(self):
        route = load_route(Path(__file__).resolve().parents[1] / "ZJGWestTrack.geojson")
        for height in (0.0, -2.5, 4.5):
            device = AsyncMock()
            stream = io.StringIO()
            motion = Motion(stream, 3, fixed_altitude=height)
            await follow_route(device, route, 3, 1, motion=motion, offline=True, with_altitude=True)
            self.assertEqual({call.args[2] for call in device.set.await_args_list}, {height})
            self.assertEqual({(r["altitude_m"], r["grade_pct"], r["ascent_m"]) for r in rows(stream)},
                             {(height, 0, 0)})

    async def test_unsupported_altitude_rejected_before_device_access(self):
        for flags in (["--altitude", "4"], ["--dry-run", "--altitude", "nan"],
                      ["--backend", "android", "--check", "--altitude", "0"]):
            with patch("sys.argv", ["main.py", *flags]), patch("sys.stderr", io.StringIO()), \
                    patch("main.run_ios") as ios, patch("android_emulator.AndroidEmulator") as android:
                with self.assertRaises(SystemExit):
                    await main()
                ios.assert_not_called()
                android.assert_not_called()

    async def test_offline_cli_never_contacts_device_or_overwrites_recording(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "run.csv"
            track = Path(__file__).resolve().parents[1] / "ZJGWestTrack.geojson"
            argv = ["main.py", "--dry-run", "--seconds", "1", "--csv", str(output), "--route", str(track)]
            with patch("sys.argv", argv), patch("main.run_ios") as device:
                await main()
                with self.assertRaises(FileExistsError):
                    await main()
                device.assert_not_awaited()
            self.assertEqual(len(output.read_text().splitlines()), 52)

    async def test_motion_tracks_time_distance_and_steps(self):
        stream = io.StringIO()
        motion = Motion(stream, 3)
        device = AsyncMock()
        await follow_route(device, TRACK, 3, 10, {"profile": "constant"}, motion, offline=True)
        data = rows(stream)
        self.assertEqual(len(data), 501)
        self.assertTrue(all(len(c.args) == 2 for c in device.set.await_args_list))
        self.assertEqual(data[-1]["distance_m"], 30)
        self.assertEqual(data[-1]["steps"], 28)
        self.assertGreater(data[-1]["altitude_m"], 10)
        self.assertGreater(data[-1]["heart_rate_bpm"], 80)
        for i, row in enumerate(data):
            self.assertEqual(row["time_s"], i / 50)
            self.assertTrue(all(map(math.isfinite, row.values())))
            if i:
                self.assertGreaterEqual(row["steps"], data[i-1]["steps"])
                self.assertAlmostEqual(row["step_length_m"] * row["cadence_spm"] / 60, 3)
        for key in data[0]:
            if key.startswith(("gyro_", "accel_")):
                self.assertGreater(len({r[key] for r in data}), 20)

    async def test_unacknowledged_movement_does_not_generate_samples(self):
        motion = Motion(io.StringIO(), 3)
        device = AsyncMock()
        device.set.side_effect = [None, RuntimeError("USB")]
        with self.assertRaisesRegex(RuntimeError, "USB"):
            await follow_route(device, TRACK, 3, 1, motion=motion, offline=True)
        self.assertEqual(motion.fixes, 1)
        self.assertEqual(motion.phase, 0)

    def test_geojson_elevation_interpolation_and_lap_wrap(self):
        with tempfile.TemporaryDirectory() as folder:
            route = Path(folder) / "track.geojson"
            coords = [[0, 0, 15], [.001, 0, 20], [0, 0, 15]]
            route.write_text(json.dumps({"geometry": {"type": "LineString", "coordinates": coords}}))
            path = MetricRoute(load_route(route))
            motion = Motion(None, 3)
            self.assertAlmostEqual(motion.elevation(path, path.length / 4), 17.5)
            self.assertAlmostEqual(motion.elevation(path, path.length), 15)
            coords[0].pop()
            route.write_text(json.dumps({"geometry": {"type": "LineString", "coordinates": coords}}))
            with self.assertRaises(ValueError):
                load_route(route)

    def test_flat_route_and_fractional_last_sample(self):
        stream = io.StringIO()
        motion = Motion(stream, 3, altitude=42, amplitude=0)
        path = MetricRoute(TRACK)
        motion.record(path, 0, 0, 0)
        motion.record(path, .075, .025, .075, final=True)
        self.assertEqual([r["time_s"] for r in rows(stream)], [0, .02, .025])
        self.assertEqual(motion.height, 42)
        self.assertEqual(motion.ascent, 0)
