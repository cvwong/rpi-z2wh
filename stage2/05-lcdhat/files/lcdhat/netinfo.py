"""Interface discovery and short network summaries."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Optional

from .wifi import NMCLI, parse_terse, run as run_nmcli

SYSFS_NET = Path("/sys/class/net")


def ethernet_interface() -> Optional[str]:
    try:
        proc = run_nmcli(["-t", "-f", "DEVICE,TYPE", "device"], timeout=5)
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                fields = parse_terse(line)
                if len(fields) >= 2 and fields[1] == "ethernet":
                    return fields[0]
    except (OSError, subprocess.TimeoutExpired):
        pass
    # Fallback for a system without NetworkManager.
    try:
        for entry in sorted(SYSFS_NET.iterdir()):
            name = entry.name
            if name == "lo" or name.startswith(("wlan", "wl", "ap", "p2p")):
                continue
            try:
                if (entry / "type").read_text().strip() == "1":
                    return name
            except OSError:
                continue
    except OSError:
        pass
    return None


def ethernet_info(iface: Optional[str] = None) -> tuple[bool, str]:
    iface = iface or ethernet_interface()
    if not iface:
        return False, "No Ethernet interface found.\nPlug in the Waveshare USB/Ethernet HAT."
    try:
        proc = run_nmcli(["device", "show", iface], timeout=10)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    text = (proc.stdout + proc.stderr).strip()
    return proc.returncode == 0, text or "No information"


def ip_addresses() -> list[str]:
    ip = shutil.which("ip")
    if ip:
        try:
            proc = subprocess.run(
                [ip, "-4", "-br", "addr", "show", "scope", "global"],
                capture_output=True,
                text=True,
                timeout=5,
                env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"},
            )
            if proc.returncode == 0:
                return [line.strip() for line in proc.stdout.splitlines() if line.strip()]
        except (OSError, subprocess.TimeoutExpired):
            pass
    return []


def interface_label(iface: str) -> str:
    return f"{iface} (USB Ethernet)" if iface.startswith(("eth", "en")) else iface


def default_gateway() -> Optional[str]:
    ip = shutil.which("ip")
    if not ip:
        return None
    try:
        proc = subprocess.run(
            [ip, "-4", "route", "show", "default"],
            capture_output=True,
            text=True,
            timeout=5,
            env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"},
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    for line in proc.stdout.splitlines():
        fields = line.split()
        if "via" in fields:
            index = fields.index("via") + 1
            if index < len(fields):
                return fields[index]
    return None
