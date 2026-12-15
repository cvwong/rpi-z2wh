"""Small persisted settings and boot-overlay helpers."""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path

SETTINGS_PATH = Path("/var/lib/lcdhat/settings.json")
CONFIG_PATHS = (Path("/boot/firmware/config.txt"), Path("/boot/config.txt"))

SCREEN_TIMEOUT_CHOICES = (0, 1, 5, 10, 30)  # minutes; 0 means never
DEFAULT_SCREEN_TIMEOUT = 5
ROTATIONS = (0, 90, 180, 270)
DEFAULT_ROTATION = 180
# Overlay rotation at which the physical joystick's up/down/left/right
# directions line up with the menu's logical directions.  The LCD HAT's
# joystick and panel are mounted 90 degrees apart on the board.
JOYSTICK_NATIVE_ROTATION = 90

OVERLAY_PREFIX = "dtoverlay=lcdhat-st7735r"


def _atomic_write(path: Path, data: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass


def find_config_path() -> Path:
    for path in CONFIG_PATHS:
        if path.exists():
            return path
    return CONFIG_PATHS[0]


class Settings:
    def __init__(self, path: Path = SETTINGS_PATH):
        self.path = path
        self.screen_timeout_minutes = DEFAULT_SCREEN_TIMEOUT
        self.wifi_interface = "auto"
        self.load()

    def load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        value = data.get("screen_timeout_minutes", DEFAULT_SCREEN_TIMEOUT)
        if isinstance(value, int) and value in SCREEN_TIMEOUT_CHOICES:
            self.screen_timeout_minutes = value
        value = data.get("wifi_interface", "auto")
        if isinstance(value, str):
            self.wifi_interface = value

    def save(self) -> None:
        try:
            _atomic_write(
                self.path,
                json.dumps(
                    {
                        "screen_timeout_minutes": self.screen_timeout_minutes,
                        "wifi_interface": self.wifi_interface,
                    },
                    indent=2,
                )
                + "\n",
            )
        except OSError:
            # A read-only or full filesystem must not take the menu down.
            pass

    def set_screen_timeout(self, minutes: int) -> None:
        if minutes not in SCREEN_TIMEOUT_CHOICES:
            raise ValueError(f"unsupported screen timeout: {minutes}")
        self.screen_timeout_minutes = minutes
        self.save()

    def set_wifi_interface(self, value: str) -> None:
        self.wifi_interface = value or "auto"
        self.save()

    @property
    def screen_timeout_seconds(self) -> int:
        return self.screen_timeout_minutes * 60


def _overlay_parts(line: str) -> list[str]:
    return line.strip().split(",")


def read_overlay_rotation(config_path: Path | None = None) -> int:
    """Return the rotate= value on the active lcdhat-st7735r overlay line."""

    path = config_path or find_config_path()
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return DEFAULT_ROTATION

    for line in reversed(lines):
        stripped = line.strip()
        if not stripped.startswith(OVERLAY_PREFIX):
            continue
        for part in _overlay_parts(stripped)[1:]:
            if part.startswith("rotate="):
                try:
                    value = int(part.split("=", 1)[1])
                except ValueError:
                    break
                if value in ROTATIONS:
                    return value
                break
        break
    return DEFAULT_ROTATION


def set_overlay_rotation(degrees: int, config_path: Path | None = None) -> None:
    """Rewrite the rotate= parameter on the active lcdhat-st7735r overlay line.

    Raises ValueError if the language is unsupported, RuntimeError if no
    overlay line exists, and OSError if the config file cannot be written.
    """

    if degrees not in ROTATIONS:
        raise ValueError(f"unsupported rotation: {degrees}")
    path = config_path or find_config_path()
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    changed = False
    for idx in range(len(lines) - 1, -1, -1):
        raw = lines[idx]
        stripped = raw.strip()
        if not stripped.startswith(OVERLAY_PREFIX):
            continue
        parts = _overlay_parts(stripped)
        replaced = False
        for i in range(1, len(parts)):
            if parts[i] == "rotate" or parts[i].startswith("rotate="):
                parts[i] = f"rotate={degrees}"
                replaced = True
        if not replaced:
            parts.append(f"rotate={degrees}")
        lines[idx] = ",".join(parts) + ("\n" if raw.endswith("\n") else "")
        changed = True
        break
    if not changed:
        raise RuntimeError("lcdhat-st7735r overlay not found in config.txt")
    _atomic_write(path, "".join(lines))
