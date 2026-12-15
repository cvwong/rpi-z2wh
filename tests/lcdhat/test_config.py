import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "stage2" / "05-lcdhat" / "files"))

from lcdhat.config import (
    DEFAULT_ROTATION,
    Settings,
    read_overlay_rotation,
    set_overlay_rotation,
)


class ConfigTests(unittest.TestCase):
    def test_rotation_round_trip(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / "config.txt"
            cfg.write_text(
                "dtoverlay=vc4-kms-v3d\n"
                "dtoverlay=lcdhat-st7735r,rotate=180,speed=32000000\n",
                encoding="utf-8",
            )
            self.assertEqual(read_overlay_rotation(cfg), 180)
            set_overlay_rotation(90, cfg)
            self.assertEqual(read_overlay_rotation(cfg), 90)
            text = cfg.read_text(encoding="utf-8")
            self.assertIn("dtoverlay=vc4-kms-v3d", text)
            self.assertIn("speed=32000000", text)
            set_overlay_rotation(270, cfg)
            self.assertEqual(read_overlay_rotation(cfg), 270)

    def test_rotation_added_when_missing(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / "config.txt"
            cfg.write_text("dtoverlay=lcdhat-st7735r\n", encoding="utf-8")
            self.assertEqual(read_overlay_rotation(cfg), DEFAULT_ROTATION)
            set_overlay_rotation(0, cfg)
            self.assertIn("rotate=0", cfg.read_text(encoding="utf-8"))

    def test_rotation_search_is_last_overlay(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / "config.txt"
            cfg.write_text(
                "dtoverlay=lcdhat-st7735r,rotate=90\n"
                "dtoverlay=lcdhat-st7735r,rotate=180\n",
                encoding="utf-8",
            )
            self.assertEqual(read_overlay_rotation(cfg), 180)

    def test_missing_overlay_raises(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / "config.txt"
            cfg.write_text("dtparam=spi=on\n", encoding="utf-8")
            with self.assertRaises(RuntimeError):
                set_overlay_rotation(90, cfg)

    def test_settings_round_trip(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "settings.json"
            settings = Settings(path)
            self.assertEqual(settings.screen_timeout_minutes, 5)
            settings.set_screen_timeout(10)
            loaded = Settings(path)
            self.assertEqual(loaded.screen_timeout_minutes, 10)
            self.assertEqual(
                json.loads(path.read_text()),
                {"screen_timeout_minutes": 10, "wifi_interface": "auto"},
            )

    def test_wifi_device_round_trip(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "settings.json"
            settings = Settings(path)
            settings.set_wifi_interface("wlan1")
            self.assertEqual(Settings(path).wifi_interface, "wlan1")

    def test_invalid_settings_fall_back(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "settings.json"
            path.write_text("{not json", encoding="utf-8")
            self.assertEqual(Settings(path).screen_timeout_minutes, 5)
            path.write_text('{"screen_timeout_minutes": 7}', encoding="utf-8")
            self.assertEqual(Settings(path).screen_timeout_minutes, 5)

    def test_rejects_unsupported_timeout(self):
        settings = Settings(Path("/nonexistent/settings.json"))
        with self.assertRaises(ValueError):
            settings.set_screen_timeout(3)


if __name__ == "__main__":
    unittest.main()
