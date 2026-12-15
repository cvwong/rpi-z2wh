"""GPIO input for the Waveshare 1.44" LCD HAT."""

from __future__ import annotations

import logging
import queue

from .events import Event

log = logging.getLogger(__name__)

# BCM GPIO numbers from the Waveshare 1.44" LCD HAT schematic.
PINS = {
    "up": 6,
    "down": 19,
    "left": 5,
    "right": 26,
    "select": 13,
    "back": 21,   # KEY1 (leftmost of the three keys on the LCD HAT)
    "home": 20,   # KEY2
    "screen": 16, # KEY3
}

_DIRECTIONS = {Event.UP, Event.DOWN, Event.LEFT, Event.RIGHT}
_ROTATED = {
    90: {
        Event.UP: Event.RIGHT,
        Event.RIGHT: Event.DOWN,
        Event.DOWN: Event.LEFT,
        Event.LEFT: Event.UP,
    },
    180: {
        Event.UP: Event.DOWN,
        Event.DOWN: Event.UP,
        Event.LEFT: Event.RIGHT,
        Event.RIGHT: Event.LEFT,
    },
    270: {
        Event.UP: Event.LEFT,
        Event.LEFT: Event.DOWN,
        Event.DOWN: Event.RIGHT,
        Event.RIGHT: Event.UP,
    },
}


def rotate_event(event: Event, rotation: int) -> Event:
    """Map a physical joystick direction to its on-screen direction."""

    rotation %= 360
    if rotation in _ROTATED and event in _DIRECTIONS:
        return _ROTATED[rotation][event]
    return event


class GpioInput:
    def __init__(self, events: "queue.Queue[Event]", rotation: int = 0):
        self.events = events
        self.rotation = rotation % 360
        self.buttons = []
        try:
            from gpiozero import Button
        except Exception as exc:  # pragma: no cover - hardware only
            raise RuntimeError(f"gpiozero is unavailable: {exc}") from exc

        self._add(Button, "up", Event.UP, repeat=True)
        self._add(Button, "down", Event.DOWN, repeat=True)
        self._add(Button, "left", Event.LEFT, repeat=True)
        self._add(Button, "right", Event.RIGHT, repeat=True)
        self._add(Button, "select", Event.SELECT)
        self._add(Button, "back", Event.BACK)
        self._add(Button, "home", Event.HOME)
        self._add(Button, "screen", Event.SCREEN)
        log.info("GPIO input ready: %s (direction rotation %s)", PINS, self.rotation)

    def _add(self, Button, name: str, event: Event, repeat: bool = False) -> None:
        kwargs = dict(
            pin=PINS[name],
            pull_up=True,
            bounce_time=0.05,
        )
        if repeat:
            kwargs.update(hold_time=0.35, hold_repeat=True)
        button = Button(**kwargs)
        mapped = rotate_event(event, self.rotation)
        button.when_pressed = lambda ev=mapped: self.events.put(ev)
        if repeat:
            button.when_held = lambda ev=mapped: self.events.put(ev)
        self.buttons.append(button)

    def close(self) -> None:
        for button in self.buttons:
            try:
                button.when_pressed = None
                button.when_held = None
                button.close()
            except Exception:
                pass
        self.buttons.clear()
