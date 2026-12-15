"""PiSugar 2/3 and generic power-supply battery telemetry."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

log = logging.getLogger(__name__)

POWER_SUPPLY = Path("/sys/class/power_supply")
I2C_DEV = Path("/dev")

# PiSugar 3 / IP5312; descending voltage (V) -> percent.
PISUGAR3_CURVE = (
    (4.10, 100.0),
    (4.05, 95.0),
    (3.90, 88.0),
    (3.80, 77.0),
    (3.70, 65.0),
    (3.62, 55.0),
    (3.58, 49.0),
    (3.49, 25.6),
    (3.32, 4.5),
    (3.10, 0.0),
)

# PiSugar 2 / IP5209; descending voltage (V) -> percent.
PISUGAR2_CURVE = (
    (4.16, 100.0),
    (4.05, 95.0),
    (4.00, 80.0),
    (3.92, 65.0),
    (3.86, 40.0),
    (3.79, 25.5),
    (3.66, 10.0),
    (3.52, 6.5),
    (3.49, 3.2),
    (3.10, 0.0),
)


@dataclass
class BatteryInfo:
    percent: Optional[int] = None
    voltage: Optional[float] = None  # volts
    plugged: Optional[bool] = None
    model: str = ""


def voltage_to_percent(voltage: float, curve) -> int:
    """Interpolate the PiSugar curve.  Voltages above the first point = 100."""

    if voltage <= 0:
        return 0
    for i, (v_low, l_low) in enumerate(curve):
        if voltage >= v_low:
            if i == 0:
                return int(round(l_low))
            v_high, l_high = curve[i - 1]
            ratio = (voltage - v_low) / (v_high - v_low)
            return int(round(l_low + ratio * (l_high - l_low)))
    return 0


def decode_pisugar3_voltage(low: int, high: int) -> Optional[float]:
    """Decode the IP5312 D0/D1 voltage registers (V)."""

    raw = ((high & 0x3F) << 8) | low
    if raw == 0:
        return None
    voltage = raw * 0.26855 + 2600.0
    voltage /= 1000.0
    return voltage if 2.0 <= voltage <= 4.6 else None


def decode_pisugar2_voltage(low: int, high: int) -> Optional[float]:
    """Decode the IP5209 A2/A3 voltage registers (V)."""

    if high & 0x20:
        raw = (((high | 0xC0) << 8) | low) & 0xFFFF
        if raw & 0x8000:
            raw -= 0x10000
        voltage = (2600.0 - raw * 0.26855) / 1000.0
    else:
        raw = ((high & 0x1F) << 8) | low
        voltage = (2600.0 + raw * 0.26855) / 1000.0
    return voltage if 2.0 <= voltage <= 4.6 else None


class BatteryReader:
    def __init__(self, cache_seconds: float = 5.0):
        self.cache_seconds = cache_seconds
        self._value = BatteryInfo()
        self._timestamp = 0.0
        self._no_i2c_until = 0.0

    def read(self, force: bool = False) -> BatteryInfo:
        now = time.monotonic()
        if not force and now - self._timestamp < self.cache_seconds:
            return self._value
        self._timestamp = now
        self._value = self._read_sysfs() or self._read_i2c()
        return self._value

    # ------------------------------------------------------------------ sysfs
    def _read_sysfs(self) -> Optional[BatteryInfo]:
        try:
            candidates = sorted(POWER_SUPPLY.iterdir())
        except OSError:
            return None
        for entry in candidates:
            try:
                capacity = int((entry / "capacity").read_text().strip())
            except (OSError, ValueError):
                continue
            status = ""
            try:
                status = (entry / "status").read_text().strip().lower()
            except OSError:
                pass
            voltage = None
            try:
                voltage = int((entry / "voltage_now").read_text().strip()) / 1_000_000
            except (OSError, ValueError):
                pass
            return BatteryInfo(
                percent=max(0, min(100, capacity)),
                voltage=voltage,
                plugged=status in ("charging", "full") if status else None,
                model=f"sysfs:{entry.name}",
            )
        return None

    # ------------------------------------------------------------------ I2C
    def _bus_numbers(self) -> list[int]:
        numbers = []
        try:
            for entry in I2C_DEV.glob("i2c-*"):
                try:
                    numbers.append(int(entry.name.split("-", 1)[1]))
                except ValueError:
                    pass
        except OSError:
            pass
        return sorted(set(numbers)) or [1]

    def _read_i2c(self) -> BatteryInfo:
        now = time.monotonic()
        if now < self._no_i2c_until:
            return BatteryInfo()
        try:
            from smbus2 import SMBus
        except ImportError:
            return BatteryInfo()
        for bus_number in self._bus_numbers():
            try:
                bus = SMBus(bus_number)
            except OSError:
                continue
            try:
                result = self._probe(bus)
                if result is not None:
                    return result
            finally:
                try:
                    bus.close()
                except OSError:
                    pass
        # No gauge answered.  Re-probe periodically in case the HAT was
        # attached after the menu started.
        self._no_i2c_until = now + 15.0
        return BatteryInfo()

    def _probe(self, bus) -> Optional[BatteryInfo]:
        # PiSugar 3 / IP5312.
        try:
            low = bus.read_byte_data(0x57, 0xD0)
            high = bus.read_byte_data(0x57, 0xD1)
        except OSError:
            low = high = None
        voltage = (
            decode_pisugar3_voltage(low, high)
            if low is not None and high is not None
            else None
        )
        if voltage is not None:
            percent = None
            try:
                direct = bus.read_byte_data(0x57, 0x2A)
                if 0 <= direct <= 100:
                    percent = direct
            except OSError:
                pass
            if percent is None or (percent == 0 and voltage > 3.5):
                percent = voltage_to_percent(voltage, PISUGAR3_CURVE)
            plugged = None
            try:
                plugged = bus.read_byte_data(0x57, 0xDD) == 0x1F
            except OSError:
                pass
            return BatteryInfo(percent=percent, voltage=voltage, plugged=plugged,
                               model="PiSugar 3")

        # PiSugar 2 / IP5209.
        try:
            low = bus.read_byte_data(0x75, 0xA2)
            high = bus.read_byte_data(0x75, 0xA3)
        except OSError:
            return None
        voltage = decode_pisugar2_voltage(low, high)
        if voltage is None:
            return None
        plugged = None
        try:
            plugged = bool(bus.read_byte_data(0x75, 0x55) & 0x10)
        except OSError:
            pass
        return BatteryInfo(
            percent=voltage_to_percent(voltage, PISUGAR2_CURVE),
            voltage=voltage,
            plugged=plugged,
            model="PiSugar 2",
        )
