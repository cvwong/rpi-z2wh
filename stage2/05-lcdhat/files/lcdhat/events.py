from enum import Enum


class Event(Enum):
    """Logical events delivered to the menu, after joystick/button mapping."""

    UP = "up"
    DOWN = "down"
    LEFT = "left"
    RIGHT = "right"
    SELECT = "select"
    BACK = "back"
    HOME = "home"
    SCREEN = "screen"
    TICK = "tick"
