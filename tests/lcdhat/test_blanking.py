import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "stage2" / "05-lcdhat" / "files"))

from lcdhat.app import BlankController


class BlankControllerTests(unittest.TestCase):
    def test_gpio_backlight_uses_brightness(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "backlight"
            entry = root / "backlight"
            entry.mkdir(parents=True)
            (entry / "max_brightness").write_text("1\n")
            (entry / "brightness").write_text("0\n")
            controller = BlankController(backlight_root=root)
            self.assertTrue(controller.set(True))
            self.assertEqual((entry / "brightness").read_text().strip(), "1")
            self.assertTrue(controller.set(False))
            self.assertEqual((entry / "brightness").read_text().strip(), "0")

    def test_fbtft_backlight_uses_bl_power(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "backlight"
            entry = root / "fb_st7735r"
            entry.mkdir(parents=True)
            (entry / "max_brightness").write_text("0\n")
            (entry / "brightness").write_text("0\n")
            (entry / "bl_power").write_text("4\n")
            controller = BlankController(backlight_root=root)
            self.assertTrue(controller.set(True))
            self.assertEqual((entry / "bl_power").read_text().strip(), "0")
            self.assertTrue(controller.set(False))
            self.assertEqual((entry / "bl_power").read_text().strip(), "4")

    def test_no_backlight_and_no_fb_returns_false(self):
        with tempfile.TemporaryDirectory() as td:
            controller = BlankController(backlight_root=Path(td))
            self.assertFalse(controller.set(True))


if __name__ == "__main__":
    unittest.main()
