import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "stage2" / "05-lcdhat" / "files"))

from lcdhat.keyboard import KeyboardState
from lcdhat.ui import HEIGHT, WIDTH, MenuEntry, Renderer, StatusSnapshot


class UiTests(unittest.TestCase):
    def setUp(self):
        self.renderer = Renderer()
        self.status = StatusSnapshot(
            battery=83,
            charging=True,
            wifi_present=True,
            wifi_radio=True,
            wifi_connected=True,
            eth_present=True,
            eth_up=True,
            clock="14:25",
        )

    def assert_image(self, image):
        self.assertEqual(image.size, (WIDTH, HEIGHT))
        self.assertEqual(image.mode, "RGB")

    def test_splash(self):
        self.assert_image(self.renderer.splash(self.status))

    def test_menu(self):
        entries = [MenuEntry("A", lambda: None), MenuEntry("B", lambda: None)]
        self.assert_image(self.renderer.menu("PIZERO", entries, 0, 0, self.status))

    def test_menu_many_entries_scrolls(self):
        entries = [
            MenuEntry(f"Network {i}", lambda: None, right=50, lock=True)
            for i in range(12)
        ]
        self.assert_image(self.renderer.menu("WI-FI", entries, 8, 4, self.status))

    def test_empty_status(self):
        status = StatusSnapshot(battery=None, wifi_present=False, eth_present=False)
        self.assert_image(
            self.renderer.menu("PIZERO", [MenuEntry("X", lambda: None)], 0, 0, status)
        )

    def test_keyboard(self):
        state = KeyboardState(value="abc", mask=True, allow_empty=False)
        self.assert_image(self.renderer.keyboard("PW: test", state, self.status))
        state.page, state.focus, state.func = 2, "func", 4
        self.assert_image(self.renderer.keyboard("SSID", state, self.status))

    def test_pager_and_dialog(self):
        lines = self.renderer.wrap_text("line one\nline two\nline three")
        self.assert_image(self.renderer.pager("SYSTEM", lines, 0, self.status))
        self.assert_image(
            self.renderer.dialog("POWER", ["Reboot now?"], ["NO", "YES"], 1, self.status)
        )

    def test_busy(self):
        self.assert_image(self.renderer.busy("WI-FI", "Scanning", 3, self.status))

    def test_wrap_text(self):
        text = "Battery: 85% 3.95V PiSugar 3"
        lines = self.renderer.wrap_text(text)
        self.assertTrue(lines)
        self.assertTrue(all(len(line) <= 26 for line in lines))
        self.assertEqual("".join(lines).replace(" ", ""), text.replace(" ", ""))

    def test_wrap_keeps_long_words_broken(self):
        lines = self.renderer.wrap_text("x" * 80)
        self.assertTrue(lines)
        self.assertTrue(all(len(line) <= 26 for line in lines))


if __name__ == "__main__":
    unittest.main()
