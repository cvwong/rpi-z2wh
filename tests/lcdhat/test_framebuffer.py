import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "stage2" / "05-lcdhat" / "files"))

from lcdhat import framebuffer


class FramebufferTests(unittest.TestCase):
    def test_32bpp_bytes(self):
        img = Image.new("RGB", (2, 1))
        img.putpixel((0, 0), (255, 0, 0))
        img.putpixel((1, 0), (0, 255, 0))
        self.assertEqual(
            framebuffer.image_bytes(img, 32),
            bytes([0x00, 0x00, 0xFF, 0x00, 0x00, 0xFF, 0x00, 0x00]),
        )

    def test_rgb565_bytes(self):
        img = Image.new("RGB", (2, 1))
        img.putpixel((0, 0), (255, 0, 0))
        img.putpixel((1, 0), (0, 255, 0))
        self.assertEqual(
            framebuffer.rgb565(img),
            bytes([0x00, 0xF8, 0xE0, 0x07]),
        )

    def test_find_panel(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "fb0").mkdir()
            (root / "fb0" / "virtual_size").write_text("1024,768\n")
            (root / "fb0" / "name").write_text("vc4drmfb\n")
            (root / "fb1").mkdir()
            (root / "fb1" / "virtual_size").write_text("128,128\n")
            (root / "fb1" / "name").write_text("st7735r\n")
            self.assertEqual(framebuffer.find_panel(root), "fb1")

    def test_find_panel_missing(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertIsNone(framebuffer.find_panel(Path(td)))


if __name__ == "__main__":
    unittest.main()
