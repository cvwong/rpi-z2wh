import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "stage2" / "05-lcdhat" / "files"))

from lcdhat.events import Event
from lcdhat.keyboard import KeyboardState, PAGES, Result


class KeyboardTests(unittest.TestCase):
    def test_layout_is_rectangular(self):
        for page in PAGES:
            self.assertEqual(len(page), 5)
            for row in page:
                self.assertEqual(len(row), 6)

    def test_type_letter_and_space(self):
        state = KeyboardState()
        self.assertEqual(state.handle(Event.SELECT), (Result.CONTINUE, "a"))
        state.focus, state.func = "func", 3
        self.assertEqual(state.handle(Event.SELECT), (Result.CONTINUE, "a "))
        self.assertEqual(state.value, "a ")

    def test_mode_cycles(self):
        state = KeyboardState()
        state.focus, state.func = "func", 0
        for page in (1, 2, 3, 0):
            state.handle(Event.SELECT)
            self.assertEqual(state.page, page)
            self.assertEqual(
                state.function_labels()[0], ("abc", "ABC", "123", "#+=")[page]
            )

    def test_delete_and_escape(self):
        state = KeyboardState(value="abc")
        state.focus, state.func = "func", 4
        state.handle(Event.SELECT)
        self.assertEqual(state.value, "ab")
        state.func = 5
        self.assertEqual(state.handle(Event.SELECT), (Result.CANCEL, "ab"))
        self.assertEqual(state.handle(Event.BACK), (Result.CANCEL, "ab"))

    def test_ok_and_empty_validation(self):
        state = KeyboardState(allow_empty=False)
        state.focus, state.func = "func", 6
        result, _ = state.handle(Event.SELECT)
        self.assertEqual(result, Result.CONTINUE)
        self.assertIn("Type", state.message)
        state.value = "x"
        self.assertEqual(state.handle(Event.SELECT), (Result.DONE, "x"))

    def test_empty_open_password_is_allowed(self):
        state = KeyboardState(allow_empty=True)
        state.focus, state.func = "func", 6
        self.assertEqual(state.handle(Event.SELECT), (Result.DONE, ""))

    def test_max_length(self):
        state = KeyboardState(value="abc", max_len=3)
        state._add("d")
        self.assertEqual(state.value, "abc")
        self.assertIn("Max", state.message)

    def test_masking(self):
        state = KeyboardState(value="secret", mask=True)
        self.assertEqual(state.masked_value(), "******")

    def test_default_cursor_at_end(self):
        self.assertEqual(KeyboardState(value="abc").cursor, 3)

    def test_cursor_keys_and_middle_insert(self):
        state = KeyboardState(value="abc")
        state.focus, state.func = "func", 1
        state.handle(Event.SELECT)
        self.assertEqual(state.cursor, 2)
        state.handle(Event.SELECT)
        self.assertEqual(state.cursor, 1)
        state.focus, state.row, state.col = "grid", 0, 1
        state.handle(Event.SELECT)
        self.assertEqual(state.value, "abbc")
        self.assertEqual(state.cursor, 2)
        state.focus, state.func = "func", 4
        state.handle(Event.SELECT)
        self.assertEqual(state.value, "abc")
        self.assertEqual(state.cursor, 1)
        state.focus, state.func = "func", 2
        state.handle(Event.SELECT)
        self.assertEqual(state.cursor, 2)

    def test_function_row_has_cursor_keys(self):
        labels = KeyboardState().function_labels()
        self.assertEqual(labels[1:], ("<", ">", "SPC", "DEL", "ESC", "OK"))

    def test_grid_wraps_to_function_row(self):
        state = KeyboardState(row=4, col=2)
        state.handle(Event.DOWN)
        self.assertEqual(state.focus, "func")
        self.assertEqual(state.func, 2)
        state.handle(Event.UP)
        self.assertEqual(state.focus, "grid")
        self.assertEqual(state.row, 4)
        self.assertEqual(state.col, 2)

    def test_left_right_wrap(self):
        state = KeyboardState(row=0, col=0)
        state.handle(Event.LEFT)
        self.assertEqual((state.row, state.col), (4, 5))
        state.handle(Event.RIGHT)
        self.assertEqual((state.row, state.col), (0, 0))

    def test_upper_page(self):
        state = KeyboardState(page=1)
        self.assertEqual(state.char_at(0, 0), "A")


if __name__ == "__main__":
    unittest.main()
