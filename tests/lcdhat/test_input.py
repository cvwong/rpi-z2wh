import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "stage2" / "05-lcdhat" / "files"))

from lcdhat.events import Event
from lcdhat.input import rotate_event


class RotateEventTests(unittest.TestCase):
    def test_identity(self):
        for event in (Event.UP, Event.DOWN, Event.LEFT, Event.RIGHT):
            self.assertIs(rotate_event(event, 0), event)

    def test_half_turn_inverts_both_axes(self):
        self.assertIs(rotate_event(Event.UP, 180), Event.DOWN)
        self.assertIs(rotate_event(Event.DOWN, 180), Event.UP)
        self.assertIs(rotate_event(Event.LEFT, 180), Event.RIGHT)
        self.assertIs(rotate_event(Event.RIGHT, 180), Event.LEFT)

    def test_quarter_turns(self):
        self.assertIs(rotate_event(Event.UP, 90), Event.RIGHT)
        self.assertIs(rotate_event(Event.RIGHT, 90), Event.DOWN)
        self.assertIs(rotate_event(Event.UP, 270), Event.LEFT)
        self.assertIs(rotate_event(Event.LEFT, 270), Event.DOWN)

    def test_non_direction_events_are_never_rotated(self):
        for event in (Event.SELECT, Event.BACK, Event.HOME, Event.SCREEN, Event.TICK):
            self.assertIs(rotate_event(event, 180), event)


if __name__ == "__main__":
    unittest.main()
