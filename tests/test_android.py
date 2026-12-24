import asyncio
import io
import unittest
from contextlib import redirect_stderr
from unittest.mock import AsyncMock, Mock, patch

from android_emulator import AndroidEmulator, EmulatorLocation
from main import main
from motion import Motion
from run import follow_route
from util.route import FixedRoute


class AndroidTests(unittest.IsolatedAsyncioTestCase):
    def test_ignore_usb_and_require_selection(self):
        with patch("android_emulator.tool", return_value="adb"), patch("android_emulator.command") as cmd:
            device = AndroidEmulator()
            cmd.return_value = "List of devices attached\nphone123 device\nemulator-5554 offline"
            self.assertFalse(device.select())
            cmd.return_value = "emulator-5554 device\nemulator-5556 device"
            with self.assertRaisesRegex(RuntimeError, "多台"):
                device.select()
            with self.assertRaises(ValueError):
                AndroidEmulator(serial="phone123")
            device = AndroidEmulator(serial="emulator-5556")
            self.assertTrue(device.select())
            self.assertEqual(device.serial, "emulator-5556")

    def test_pick_named_avd(self):
        with patch("android_emulator.tool", return_value="adb"), patch("android_emulator.command") as cmd:
            cmd.side_effect = ["emulator-5554 device\nemulator-5556 device", "Other\nOK", "Pixel\nOK"]
            device = AndroidEmulator(avd="Pixel")
            self.assertTrue(device.select())
            self.assertEqual(device.serial, "emulator-5556")

    async def test_ios_default_and_invalid_mixed_options(self):
        with patch("sys.argv", ["main.py", "--check"]), patch("main.check_device") as check:
            await main()
            check.assert_awaited_once()
        for flags in (["--gyro"], ["--accel"], ["--backend", "android", "--accel", "--dry-run"], ["--start"], ["--backend", "android", "--clear"],
                      ["--backend", "android", "--stop", "--seconds", "1"]):
            with patch("sys.argv", ["main.py", *flags]), redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    await main()

    async def test_android_playback_defaults_and_overrides(self):
        cases = [
            ([], True, True, False),
            (["--live"], True, True, True),
            (["--no-gyro"], False, True, False),
            (["--no-accel", "--no-live"], True, False, False),
            (["--no-gyro", "--no-accel"], False, False, False),
            (["--gyro", "--accel", "--live"], True, True, True),
        ]
        for flags, gyro, accel, live in cases:
            with self.subTest(flags=flags), patch("sys.argv", ["main.py", "--backend", "android", *flags]), \
                    patch("android_emulator.AndroidEmulator"), patch("android_emulator.EmulatorLocation") as loc, \
                    patch("main.follow_route") as run:
                await main()
                self.assertEqual(loc.call_args.kwargs, dict(gyro=gyro, accel=accel))
                self.assertIs(run.await_args.args[-1].live, live)
                self.assertEqual(run.await_args.kwargs["on_motion"] is not None, gyro or accel)

    async def test_android_dry_run_stays_offline_and_quiet(self):
        with patch("sys.argv", ["main.py", "--backend", "android", "--dry-run"]), \
                patch("android_emulator.AndroidEmulator") as device, patch("main.follow_route") as run:
            await main()
            device.assert_not_called()
            self.assertIs(run.await_args.args[-1].live, False)

    async def test_android_check_skips_ios_and_route(self):
        with patch("sys.argv", ["main.py", "--backend", "android", "--check"]), \
                patch("android_emulator.AndroidEmulator") as emulator, patch("main.check_device") as ios:
            await main()
            emulator.return_value.manage.assert_called_once()
            ios.assert_not_called()

    async def test_console_uses_knots_and_preserves_altitude_on_stop(self):
        location = EmulatorLocation("emulator-5554", clock=Mock(side_effect=[0., 1., 2.]))
        location.command = AsyncMock()
        location.writer = Mock(wait_closed=AsyncMock())
        await location.set(0, 100, 32)
        await location.set(0, 100.0000089932, 33.5)
        await location.__aexit__(None, None, None)
        commands = [call.args[0].split() for call in location.command.await_args_list]
        self.assertEqual(commands[0][2:5], ["100.00000000", "0.00000000", "32.0000"])
        self.assertAlmostEqual(float(commands[1][-1]), 1.94384, places=4)
        self.assertEqual(commands[2][-3:], ["33.5000", "8", "0.000000"])
        location.writer.close.assert_called_once()

    async def test_gyro_is_restored_on_cancellation(self):
        location = EmulatorLocation("emulator-5554", gyro=True)
        writer = Mock(wait_closed=AsyncMock())
        location.response = AsyncMock(return_value="OK")
        location.command = AsyncMock(return_value="gyroscope = 0.1:-0.2:0")
        with patch("asyncio.open_connection", return_value=(Mock(), writer)):
            with self.assertRaises(asyncio.CancelledError):
                async with location:
                    await location.update_motion(Mock(gyro=(1., 2., 3.)))
                    raise asyncio.CancelledError()
        location.command.assert_awaited_with("sensor set gyroscope 0.10000000:-0.20000000:0.00000000")
        writer.close.assert_called_once()

    async def test_3d_route_and_gyro_without_csv(self):
        route = FixedRoute([dict(lat=0, lng=0, altitude=10), dict(lat=0, lng=.001, altitude=15)])
        motion = Motion(None, 3)
        device = AsyncMock()
        await follow_route(device, route, 3, 2, {"profile": "constant"}, motion,
                           offline=True, with_altitude=True, on_motion=device.gyro)
        self.assertEqual(device.set.await_args_list[0].args, (0, 0, 10))
        self.assertGreater(device.set.await_args.args[2], 10)
        self.assertEqual(device.gyro.await_count, device.set.await_count)
        self.assertNotEqual(device.gyro.await_args.args[0].gyro, (0., 0., 0.))
        self.assertEqual(int(motion.phase), 5)

    async def test_console_failure_is_reported(self):
        location = EmulatorLocation("emulator-5554")
        location.reader = Mock(readline=AsyncMock(return_value=b"KO: unsupported\r\n"))
        with self.assertRaisesRegex(RuntimeError, "unsupported"):
            await location.response()

    async def test_accel_only_keeps_gravity_and_restores_on_pause(self):
        location = EmulatorLocation("emulator-5554", accel=True)
        location.original["acceleration"] = (0., 9.81, 0.)
        location.command = AsyncMock()
        await location.update_motion(Mock(acceleration=(1., 2., 3.)))
        location.command.assert_awaited_once_with(
            "sensor set acceleration -2.00000000:12.81000000:-1.00000000")
        await location.update_motion(None)
        location.command.assert_awaited_with("sensor set acceleration 0.00000000:9.81000000:0.00000000")

    async def test_sensor_cleanup_attempts_both_after_failure(self):
        location = EmulatorLocation("emulator-5554", gyro=True, accel=True)
        writer = Mock(wait_closed=AsyncMock())
        location.response = AsyncMock(return_value="OK")
        location.command = AsyncMock(side_effect=["gyroscope = 0:0:0", "acceleration = 0:9.8:0",
                                                   RuntimeError("restore failed"), "OK"])
        with patch("asyncio.open_connection", return_value=(Mock(), writer)):
            with self.assertRaisesRegex(RuntimeError, "restore failed"):
                async with location:
                    pass
        location.command.assert_awaited_with("sensor set gyroscope 0.00000000:0.00000000:0.00000000")
        writer.close.assert_called_once()

    def test_device_axes_preserve_magnitude(self):
        from android_emulator import device_axes
        from math import hypot
        for baseline in ((0, 9.8, .8), (9.8, 0, 0), (0, 0, 9.8), (-2, 4, -7)):
            vector = device_axes(baseline, (1, 2, 3))
            self.assertAlmostEqual(hypot(*vector), hypot(1, 2, 3))
        with self.assertRaises(ValueError):
            device_axes((0, 0, 0), (1, 2, 3))

    async def test_accel_routes_without_csv(self):
        route = FixedRoute([dict(lat=0, lng=0), dict(lat=0, lng=.001)])
        location = EmulatorLocation("emulator-5554", accel=True)
        location.original["acceleration"] = (0., 9.8, 0.)
        location.command = AsyncMock()
        await follow_route(AsyncMock(), route, 3, 1, {"profile": "constant"}, Motion(None, 3),
                           offline=True, on_motion=location.update_motion)
        samples = {call.args[0] for call in location.command.await_args_list}
        self.assertGreater(len(samples), 15)
        self.assertTrue(all(value.startswith("sensor set acceleration ") for value in samples))
