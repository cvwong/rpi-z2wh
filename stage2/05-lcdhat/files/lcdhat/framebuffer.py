"""Direct Linux framebuffer output for the ST7735S panel."""

from __future__ import annotations

import logging
import mmap
import os
import time
from pathlib import Path

from PIL import Image

log = logging.getLogger(__name__)

SYS_GRAPHICS = Path("/sys/class/graphics")
DEV_ROOT = Path("/dev")


class PanelNotFound(RuntimeError):
    pass


def find_panel(sys_graphics: Path = SYS_GRAPHICS) -> str | None:
    """Return the fbN name of the 128x128 ST7735 framebuffer, if present."""

    for entry in sorted(sys_graphics.glob("fb[0-9]*")):
        virtual_size = entry / "virtual_size"
        name = entry / "name"
        try:
            size = virtual_size.read_text().strip()
        except OSError:
            continue
        try:
            fbname = name.read_text().strip()
        except OSError:
            fbname = ""
        if size == "128,128" or "st7735" in fbname.lower():
            return entry.name
    return None


def wait_for_panel(timeout: float = 30.0, sys_graphics: Path = SYS_GRAPHICS) -> str:
    deadline = time.monotonic() + timeout
    while True:
        panel = find_panel(sys_graphics)
        if panel:
            return panel
        if time.monotonic() >= deadline:
            raise PanelNotFound("no 128x128 ST7735 framebuffer found")
        time.sleep(0.25)


def rgb565(image: Image.Image) -> bytes:
    """Encode an RGB image as little-endian RGB565."""

    raw = image.convert("RGB").tobytes()
    out = bytearray((len(raw) // 3) * 2)
    j = 0
    for i in range(0, len(raw), 3):
        r, g, b = raw[i], raw[i + 1], raw[i + 2]
        value = ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)
        out[j] = value & 0xFF
        out[j + 1] = value >> 8
        j += 2
    return bytes(out)


def image_bytes(image: Image.Image, bits_per_pixel: int) -> bytes:
    if bits_per_pixel == 32:
        # DRM's XRGB8888 fbdev on little-endian: B, G, R, X.
        return image.convert("RGB").tobytes("raw", "BGRX")
    if bits_per_pixel == 16:
        return rgb565(image)
    raise ValueError(f"unsupported framebuffer depth: {bits_per_pixel} bpp")


class Framebuffer:
    def __init__(self, panel: str | None = None, sys_graphics: Path = SYS_GRAPHICS):
        self.panel = panel or wait_for_panel(sys_graphics=sys_graphics)
        self.sys = sys_graphics / self.panel
        self.device = DEV_ROOT / self.panel
        self.width, self.height = (
            int(x) for x in (self.sys / "virtual_size").read_text().strip().split(",")
        )
        self.bits_per_pixel = int(
            (self.sys / "bits_per_pixel").read_text().strip()
        )
        stride = (self.sys / "stride")
        if stride.exists():
            self.stride = int(stride.read_text().strip())
        else:
            self.stride = self.width * (self.bits_per_pixel // 8)
        self._fd = os.open(self.device, os.O_RDWR)
        self._size = self.stride * self.height
        try:
            self.mem = mmap.mmap(
                self._fd,
                self._size,
                flags=mmap.MAP_SHARED,
                prot=mmap.PROT_READ | mmap.PROT_WRITE,
            )
        finally:
            os.close(self._fd)
        log.info(
            "panel %s: %dx%d %dbpp stride %d",
            self.device,
            self.width,
            self.height,
            self.bits_per_pixel,
            self.stride,
        )

    def show(self, image: Image.Image) -> None:
        if image.size != (self.width, self.height):
            image = image.resize((self.width, self.height))
        data = image_bytes(image, self.bits_per_pixel)
        row_bytes = self.width * (self.bits_per_pixel // 8)
        if self.stride == row_bytes:
            self.mem[: len(data)] = data
            return
        for y in range(self.height):
            src = y * row_bytes
            dst = y * self.stride
            self.mem[dst : dst + row_bytes] = data[src : src + row_bytes]

    def close(self) -> None:
        try:
            self.mem.close()
        except (AttributeError, BufferError):
            pass
