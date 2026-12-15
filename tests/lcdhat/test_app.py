import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "stage2" / "05-lcdhat" / "files"))

from lcdhat.app import App, GoHome
from lcdhat.config import Settings
from lcdhat.events import Event


class FakeScreen:
    width = 128
    height = 128
    device = None

    def __init__(self):
        self.images = []

    def show(self, image):
        self.images.append(image)

    def close(self):
        pass


class FakeBattery:
    def read(self):
        from lcdhat.battery import BatteryInfo

        return BatteryInfo(percent=55, voltage=3.9, plugged=False, model="fake")


class FakeWifi:
    def snapshot(self):
        return {
            "wifi_present": True,
            "wifi_radio": True,
            "wifi_connected": True,
            "eth_present": True,
            "eth_up": False,
        }


def make_app(td):
    settings = Settings(Path(td) / "settings.json")
    settings.screen_timeout_minutes = 0
    screen = FakeScreen()
    app = App(
        screen=screen,
        settings=settings,
        wifi=FakeWifi(),
        battery=FakeBattery(),
    )
    return app, screen


class AppTests(unittest.TestCase):
    def test_refresh_status(self):
        with tempfile.TemporaryDirectory() as td:
            app, _ = make_app(td)
            app.refresh_status(force=True)
            self.assertEqual(app.status.battery, 55)
            self.assertTrue(app.status.wifi_connected)
            self.assertTrue(app.status.eth_present)
            self.assertFalse(app.status.eth_up)
            self.assertRegex(app.status.clock, r"^\d\d:\d\d$")

    def test_wait_event_returns_input(self):
        with tempfile.TemporaryDirectory() as td:
            app, _ = make_app(td)
            app.events.put(Event.DOWN)
            self.assertIs(app.wait_event(), Event.DOWN)

    def test_home_raises(self):
        with tempfile.TemporaryDirectory() as td:
            app, _ = make_app(td)
            app.events.put(Event.HOME)
            with self.assertRaises(GoHome):
                app.wait_event()

    def test_tick(self):
        with tempfile.TemporaryDirectory() as td:
            app, _ = make_app(td)
            start = time.monotonic()
            event = app.wait_event(refresh=0.05)
            self.assertIs(event, Event.TICK)
            self.assertGreaterEqual(time.monotonic() - start, 0.04)

    def test_screen_off_draws_black_without_backlight(self):
        with tempfile.TemporaryDirectory() as td:
            app, screen = make_app(td)
            app._blank_screen()
            self.assertTrue(app._blanked)
            self.assertTrue(screen.images)
            self.assertEqual(screen.images[-1].getpixel((0, 0)), (0, 0, 0))


if __name__ == "__main__":
    unittest.main()
