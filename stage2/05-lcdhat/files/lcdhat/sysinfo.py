"""Small /proc and /sys readers for the System page."""

from __future__ import annotations

import platform
import shutil
import socket
from pathlib import Path
from typing import Optional

from .battery import BatteryInfo
from .netinfo import ip_addresses


def _read(path: str, default: str = "") -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return default


def hostname() -> str:
    return socket.gethostname() or _read("/etc/hostname", "unknown")


def os_name() -> str:
    for line in _read("/etc/os-release").splitlines():
        if line.startswith("PRETTY_NAME="):
            return line.split("=", 1)[1].strip().strip('"')
    return "Raspberry Pi OS"


def temperature() -> Optional[float]:
    raw = _read("/sys/class/thermal/thermal_zone0/temp")
    if not raw:
        return None
    try:
        return int(raw) / 1000.0
    except ValueError:
        return None


def uptime() -> str:
    raw = _read("/proc/uptime")
    try:
        seconds = int(float(raw.split()[0]))
    except (IndexError, ValueError):
        return "?"
    days, seconds = divmod(seconds, 86400)
    hours, seconds = divmod(seconds, 3600)
    minutes, _ = divmod(seconds, 60)
    if days:
        return f"{days}d {hours}h {minutes}m"
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def load_average() -> str:
    raw = _read("/proc/loadavg")
    return " ".join(raw.split()[:3]) or "?"


def memory() -> str:
    values = {}
    for line in _read("/proc/meminfo").splitlines():
        key, _, rest = line.partition(":")
        try:
            values[key] = int(rest.strip().split()[0])
        except (IndexError, ValueError):
            continue
    total = values.get("MemTotal", 0)
    available = values.get("MemAvailable", 0)
    used = max(0, total - available)
    return f"{used // 1024} / {total // 1024} MB"


def disk() -> str:
    try:
        usage = shutil.disk_usage("/")
        return f"{usage.used // (1024**3)} / {usage.total // (1024**3)} GB"
    except OSError:
        return "?"


def battery_line(battery: BatteryInfo) -> str:
    if battery.percent is None:
        return "not detected"
    parts = [f"{battery.percent}%"]
    if battery.voltage is not None:
        parts.append(f"{battery.voltage:.2f}V")
    if battery.plugged:
        parts.append("plugged in")
    if battery.model:
        parts.append(battery.model)
    return "  ".join(parts)


def gather(
    battery: BatteryInfo,
    wifi_ssid: Optional[str],
    eth_iface: Optional[str],
    wifi_present: bool = True,
) -> list[str]:
    temp = temperature()
    wifi_line = (
        "no Wi-Fi hardware"
        if not wifi_present
        else wifi_ssid or "not connected"
    )
    lines = [
        f"Host: {hostname()}",
        f"OS: {os_name()}",
        f"Kernel: {platform.release()}",
        f"Uptime: {uptime()}",
        f"Load: {load_average()}",
        f"Temperature: {temp:.1f} C" if temp is not None else "Temperature: ?",
        f"Memory: {memory()}",
        f"Disk: {disk()}",
        f"Battery: {battery_line(battery)}",
        f"Wi-Fi: {wifi_line}",
        f"Ethernet: {eth_iface or 'not detected'}",
    ]
    addresses = ip_addresses()
    if addresses:
        lines.append("IPv4:")
        lines.extend(f"  {line}" for line in addresses)
    else:
        lines.append("IPv4: none")
    lines.append("Display: ST7735S 128x128 (fbtft fb_st7735r)")
    return lines
