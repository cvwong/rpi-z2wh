#!/usr/bin/env python3
"""Render the menu screens to PNG without any Raspberry Pi hardware.

Usage: python3 tools/lcdhat-screenshots.py [output-dir]

The generated images are the same 128x128 framebuffer frames the device
draws, scaled 4x for a human to read in documentation.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "stage2" / "05-lcdhat" / "files"))

from lcdhat.keyboard import KeyboardState
from lcdhat.ui import MenuEntry, Renderer, StatusSnapshot


def save(renderer, output, name, image):
    image.resize((512, 512)).save(output / name)


def main():
    output = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "docs" / "screenshots"
    output.mkdir(parents=True, exist_ok=True)
    renderer = Renderer()
    status = StatusSnapshot(
        battery=85,
        charging=False,
        wifi_present=True,
        wifi_radio=True,
        wifi_connected=True,
        eth_present=True,
        eth_up=True,
        clock="14:25",
    )
    none = lambda: None

    save(renderer, output, "splash.png", renderer.splash(status))
    save(
        renderer,
        output,
        "main.png",
        renderer.menu(
            "PIZERO",
            [
                MenuEntry("Wi-Fi", none),
                MenuEntry("Ethernet", none),
                MenuEntry("System", none),
                MenuEntry("Remote", none),
                MenuEntry("Display", none),
                MenuEntry("Power", none),
            ],
            0,
            0,
            status,
            hint="press: select",
        ),
    )
    save(
        renderer,
        output,
        "wifi.png",
        renderer.menu(
            "WI-FI",
            [
                MenuEntry("Scan networks", none),
                MenuEntry("Connect hidden network", none),
                MenuEntry("Wi-Fi radio", none, right="ON"),
                MenuEntry("Current connection", none),
                MenuEntry("Wi-Fi device", none, right="auto"),
                MenuEntry("IPv4 settings", none),
                MenuEntry("Forget current network", none),
            ],
            0,
            0,
            status,
            hint="press: open",
        ),
    )
    networks = [
        MenuEntry("Rescan", none),
        MenuEntry("HomeNet-5G", none, right=82, lock=True),
        MenuEntry("CoffeeShop", none, right=45),
        MenuEntry("Neighbour 2.4", none, right=30, lock=True),
        MenuEntry("Long SSID name here", none, right=65, lock=True),
        MenuEntry("Another network", none, right=20, lock=True),
        MenuEntry("One more", none, right=15),
    ]
    save(
        renderer,
        output,
        "scan.png",
        renderer.menu("WI-FI", networks, 1, 0, status, hint="press: connect"),
    )
    keyboard = KeyboardState(value="secret12", mask=True, allow_empty=False)
    keyboard.focus, keyboard.row, keyboard.col = "grid", 2, 3
    save(
        renderer,
        output,
        "keyboard.png",
        renderer.keyboard("PW: HomeNet-5G", keyboard, status),
    )
    keyboard = KeyboardState(value="homenet", page=2, focus="func", func=2)
    save(renderer, output, "keyboard_123.png", renderer.keyboard("HIDDEN SSID", keyboard, status))
    save(
        renderer,
        output,
        "dialog.png",
        renderer.dialog("POWER", ["Power off now?"], ["NO", "YES"], 0, status),
    )
    system = (
        "Host: pizero-lcdhat\n"
        "OS: Debian GNU/Linux 13 (trixie)\n"
        "Kernel: 6.18.39+rpt-rpi-v8\n"
        "Uptime: 0h 12m\n"
        "Battery: 85% 3.95V  PiSugar 3\n"
        "Wi-Fi: HomeNet-5G\n"
        "Ethernet: eth0\n"
        "IPv4:\n"
        "  wlan0 192.168.1.5/24\n"
        "  eth0 192.168.1.6/24\n"
    )
    save(
        renderer,
        output,
        "overview.png",
        renderer.pager("OVERVIEW", renderer.wrap_text(system), 0, status,
                       hint="up/down scroll"),
    )
    save(
        renderer,
        output,
        "system.png",
        renderer.menu(
            "SYSTEM",
            [
                MenuEntry("Overview", none),
                MenuEntry("Network tools", none),
                MenuEntry("Remote access", none),
                MenuEntry("Time & clock", none),
                MenuEntry("Maintenance", none),
                MenuEntry("Software", none),
            ],
            0,
            0,
            status,
            hint="press: open",
        ),
    )
    save(
        renderer,
        output,
        "remote.png",
        renderer.menu(
            "REMOTE",
            [
                MenuEntry("SSH server", none, right="OFF"),
                MenuEntry("Hostname & mDNS", none),
                MenuEntry("IPv4 addresses", none),
                MenuEntry("Default password", none),
            ],
            0,
            0,
            status,
            hint="press: toggle",
        ),
    )
    print(output)


if __name__ == "__main__":
    main()
