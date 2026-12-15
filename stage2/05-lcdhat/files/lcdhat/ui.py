"""Pillow renderers for the 128x128 LCD HAT."""

from __future__ import annotations

import textwrap
from dataclasses import dataclass
from functools import lru_cache
from typing import Callable, Iterable, Optional

from PIL import Image, ImageDraw, ImageFont

from .keyboard import KeyboardState

WIDTH = 128
HEIGHT = 128

BG = (7, 12, 20)
PANEL = (16, 24, 37)
CELL = (22, 32, 48)
TEXT = (232, 240, 248)
MUTED = (128, 145, 165)
DIM = (74, 88, 106)
ACCENT = (55, 190, 255)
GREEN = (65, 220, 145)
YELLOW = (255, 205, 80)
RED = (255, 100, 100)
BLUE = (90, 150, 255)

_FONT_REG = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
_FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"


@lru_cache(maxsize=None)
def font(size: int, bold: bool = False):
    path = _FONT_BOLD if bold else _FONT_REG
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.load_default()


@dataclass
class StatusSnapshot:
    battery: Optional[int] = None
    charging: bool = False
    wifi_present: bool = True
    wifi_radio: bool = True
    wifi_connected: bool = False
    eth_present: bool = False
    eth_up: bool = False
    clock: str = ""


@dataclass
class MenuEntry:
    label: str
    action: Callable[[], None]
    right: object = None  # int signal 0..100, str, or None
    lock: bool = False


def _truncate(draw: ImageDraw.ImageDraw, text: str, fnt, max_width: float) -> str:
    if draw.textlength(text, font=fnt) <= max_width:
        return text
    ellipsis = "…"
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        candidate = text[:mid] + ellipsis
        if draw.textlength(candidate, font=fnt) <= max_width:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo] + ellipsis


class Renderer:
    def __init__(self):
        self.title_font = font(10, bold=True)
        self.menu_font = font(10)
        self.body_font = font(8)
        self.small_font = font(7)
        self.splash_big = font(24, bold=True)
        self.splash_mid = font(10)
        self.key_font = font(9)
        self.key_func_font = font(8)
        self.header_font = font(8)

    # ------------------------------------------------------------------ shared
    def _image(self) -> tuple[Image.Image, ImageDraw.ImageDraw]:
        img = Image.new("RGB", (WIDTH, HEIGHT), BG)
        return img, ImageDraw.Draw(img)

    def _header(
        self,
        draw: ImageDraw.ImageDraw,
        title: str,
        status: StatusSnapshot,
    ) -> None:
        # Right-hand status area is built right-to-left so long titles can be
        # trimmed without ever crushing the battery or W/E markers.
        right = 124.0
        battery = "??" if status.battery is None else f"{status.battery}%"
        batt_font = self.header_font
        batt_color = MUTED
        if status.battery is not None:
            batt_color = (
                GREEN if status.battery > 50 else YELLOW if status.battery > 20 else RED
            )
        batt_w = draw.textlength(battery, font=batt_font)
        draw.text((right - batt_w, 2), battery, font=batt_font, fill=batt_color)
        right -= batt_w + 3

        if status.eth_present:
            color = GREEN if status.eth_up else YELLOW
            draw.text((right - 7, 2), "E", font=self.header_font, fill=color)
            right -= 8

        if status.wifi_present:
            if not status.wifi_radio:
                color = DIM
            elif status.wifi_connected:
                color = GREEN
            else:
                color = YELLOW
            draw.text((right - 8, 2), "W", font=self.header_font, fill=color)
            right -= 9

        draw.text((4, 1), _truncate(draw, title, self.title_font, max(10, right - 4)),
                  font=self.title_font, fill=TEXT)
        draw.line((2, 13, WIDTH - 3, 13), fill=PANEL)

    def _footer(
        self,
        draw: ImageDraw.ImageDraw,
        hint: str = "",
        clock: str = "",
    ) -> None:
        draw.line((2, 114, WIDTH - 3, 114), fill=PANEL)
        clock_w = draw.textlength(clock, font=self.small_font) if clock else 0
        if hint:
            available = WIDTH - 8 - (clock_w + 3 if clock_w else 0)
            draw.text(
                (4, 116),
                _truncate(draw, hint, self.small_font, available),
                font=self.small_font,
                fill=MUTED,
            )
        if clock:
            draw.text((WIDTH - 4 - clock_w, 116), clock, font=self.small_font, fill=MUTED)

    def _signal(self, draw: ImageDraw.ImageDraw, x: float, y: float, signal: int, color) -> None:
        bars = 0 if signal <= 0 else max(1, min(4, (signal + 24) // 25))
        for i in range(4):
            h = 3 + i * 2
            bx = x + i * 5
            draw.rectangle(
                (bx, y + 9 - h, bx + 2, y + 9),
                fill=color if i < bars else DIM,
            )

    def _lock(self, draw: ImageDraw.ImageDraw, x: float, y: float, color) -> None:
        draw.arc((x, y, x + 5, y + 6), 180, 360, fill=color, width=1)
        draw.rectangle((x, y + 3, x + 5, y + 8), fill=color)

    # ------------------------------------------------------------------ screens
    def splash(self, status: StatusSnapshot) -> Image.Image:
        img, draw = self._image()
        draw.line((14, 34, WIDTH - 15, 34), fill=ACCENT)
        draw.text((WIDTH // 2, 52), "PIZERO", font=self.splash_big, fill=TEXT, anchor="mm")
        draw.text((WIDTH // 2, 78), "1.44\" LCD HAT", font=self.splash_mid,
                  fill=MUTED, anchor="mm")
        draw.line((14, 96, WIDTH - 15, 96), fill=ACCENT)
        draw.text((WIDTH // 2, 110), "starting menu", font=self.small_font,
                  fill=ACCENT, anchor="mm")
        return img

    def menu(
        self,
        title: str,
        entries: Iterable[MenuEntry],
        selected: int,
        top: int,
        status: StatusSnapshot,
        hint: str = "",
        visible: int = 5,
    ) -> Image.Image:
        img, draw = self._image()
        entries = list(entries)
        self._header(draw, title, status)

        row_h = 19
        list_top = 16
        for i in range(visible):
            idx = top + i
            if idx >= len(entries):
                break
            entry = entries[idx]
            y = list_top + i * row_h
            is_sel = idx == selected
            if is_sel:
                draw.rounded_rectangle((2, y, WIDTH - 3, y + row_h - 2), radius=3,
                                       fill=ACCENT)
                fg = BG
                deco = BG
            else:
                fg = TEXT
                deco = MUTED
            text_right = 122
            # Right-hand decorations.
            if entry.lock:
                self._lock(draw, text_right - 5, y + 4, deco)
                text_right -= 9
            if isinstance(entry.right, int):
                self._signal(draw, text_right - 18, y + 4, entry.right, deco)
                text_right -= 21
            elif isinstance(entry.right, str) and entry.right:
                w = draw.textlength(entry.right, font=self.header_font)
                draw.text((text_right - w, y + 4), entry.right,
                          font=self.header_font, fill=deco)
                text_right -= w + 3
            max_label = text_right - 8
            draw.text(
                (6, y + row_h // 2 - 1),
                _truncate(draw, entry.label, self.menu_font, max_label),
                font=self.menu_font,
                fill=fg,
                anchor="lm",
            )

        self._footer(draw, hint, status.clock)
        if len(entries) > visible:
            # Tiny scrollbar, using the empty area just above the footer.
            draw.rectangle((WIDTH - 5, 17, WIDTH - 4, 111), fill=PANEL)
            thumb_h = max(10, int((111 - 17) * visible / len(entries)))
            thumb_y = 17 + int((111 - 17 - thumb_h) * top / max(1, len(entries) - visible))
            draw.rectangle((WIDTH - 5, thumb_y, WIDTH - 4, thumb_y + thumb_h), fill=ACCENT)
        return img

    def pager(
        self,
        title: str,
        lines: list[str],
        top: int,
        status: StatusSnapshot,
        hint: str = "",
        visible: int = 9,
    ) -> Image.Image:
        img, draw = self._image()
        self._header(draw, title, status)
        for i in range(visible):
            idx = top + i
            if idx >= len(lines):
                break
            draw.text((4, 16 + i * 11), lines[idx], font=self.body_font, fill=TEXT)
        self._footer(draw, hint, status.clock)
        return img

    def wrap_text(self, text: str, font_size: int = 8) -> list[str]:
        fnt = font(font_size)
        char_w = max(1.0, fnt.getlength("M"))
        cols = max(6, int((WIDTH - 8) / char_w))
        result: list[str] = []
        for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
            raw_line = raw_line.expandtabs(8).rstrip()
            if len(raw_line) <= cols:
                result.append(raw_line)
            else:
                wrapped = textwrap.wrap(
                    raw_line,
                    width=cols,
                    break_long_words=True,
                    break_on_hyphens=False,
                    replace_whitespace=False,
                    drop_whitespace=True,
                )
                result.extend(wrapped or [""])
        return result

    def dialog(
        self,
        title: str,
        lines: list[str],
        choices: list[str],
        selected: int,
        status: StatusSnapshot,
    ) -> Image.Image:
        img, draw = self._image()
        self._header(draw, title, status)
        for i, line in enumerate(lines[:5]):
            draw.text((6, 20 + i * 11), line, font=self.body_font, fill=TEXT)
        n = len(choices)
        if n:
            gap = 3
            total = WIDTH - 8
            button_w = (total - gap * (n - 1)) / n
            y0, y1 = 96, 112
            for i, label in enumerate(choices):
                x0 = 4 + i * (button_w + gap)
                x1 = x0 + button_w
                fill = ACCENT if i == selected else CELL
                draw.rounded_rectangle((x0, y0, x1, y1), radius=3, fill=fill)
                draw.text(
                    ((x0 + x1) / 2, (y0 + y1) / 2 - 1),
                    label,
                    font=self.menu_font,
                    fill=BG if i == selected else TEXT,
                    anchor="mm",
                )
        self._footer(draw, "left/right", status.clock)
        return img

    def keyboard(
        self,
        title: str,
        state: KeyboardState,
        status: StatusSnapshot,
    ) -> Image.Image:
        img, draw = self._image()
        self._header(draw, state.message or title, status)

        # Input field.
        draw.rounded_rectangle((3, 15, WIDTH - 4, 30), radius=3, outline=ACCENT)
        value = state.masked_value()
        cursor = state.cursor if state.cursor is not None else len(value)
        cursor = max(0, min(cursor, len(value)))
        max_width = WIDTH - 16
        display = value[:cursor] + "|" + value[cursor:]
        display_cursor = cursor
        trimmed_left = trimmed_right = False
        while len(display) > 1 and draw.textlength(display, font=self.menu_font) > max_width:
            if display_cursor > len(display) // 2:
                display = display[1:]
                display_cursor -= 1
                trimmed_left = True
            else:
                display = display[:-1]
                trimmed_right = True
        if trimmed_left and draw.textlength("…" + display, font=self.menu_font) <= max_width:
            display = "…" + display
        if trimmed_right and draw.textlength(display + "…", font=self.menu_font) <= max_width:
            display += "…"
        draw.text((6, 22), display, font=self.menu_font, fill=TEXT, anchor="lm")

        # Key grid.
        cells = state.cells()
        for r in range(5):
            for c in range(6):
                x0 = 2 + c * 21
                y0 = 34 + r * 15
                is_sel = state.focus == "grid" and state.row == r and state.col == c
                ch = cells[r][c]
                if ch == " ":
                    if is_sel:
                        draw.rounded_rectangle((x0, y0, x0 + 20, y0 + 14), radius=3,
                                               fill=ACCENT)
                    continue
                draw.rounded_rectangle(
                    (x0, y0, x0 + 20, y0 + 14),
                    radius=3,
                    fill=ACCENT if is_sel else CELL,
                )
                draw.text(
                    (x0 + 10, y0 + 7),
                    ch,
                    font=self.key_font,
                    fill=BG if is_sel else TEXT,
                    anchor="mm",
                )

        # Function row.
        labels = state.function_labels()
        for i, label in enumerate(labels):
            x0 = 1 + i * 18
            y0 = 110
            is_sel = state.focus == "func" and state.func == i
            draw.rounded_rectangle(
                (x0, y0, x0 + 17, y0 + 14),
                radius=3,
                fill=ACCENT if is_sel else CELL,
            )
            draw.text(
                (x0 + 8.5, y0 + 7),
                label,
                font=self.key_func_font,
                fill=BG if is_sel else TEXT,
                anchor="mm",
            )
        return img

    def busy(
        self,
        title: str,
        message: str,
        frame: int,
        status: StatusSnapshot,
    ) -> Image.Image:
        img, draw = self._image()
        self._header(draw, title, status)
        draw.text((WIDTH // 2, 50), message, font=self.menu_font, fill=TEXT, anchor="mm")
        start = (frame * 30) % 360
        draw.arc((WIDTH // 2 - 13, 68, WIDTH // 2 + 13, 94), start, start + 90,
                 fill=ACCENT, width=3)
        draw.text((WIDTH // 2, 112), "please wait", font=self.small_font,
                  fill=MUTED, anchor="mm")
        return img
