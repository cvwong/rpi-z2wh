"""The joystick-driven menu for the Raspberry Pi Zero 2 W LCD HAT."""

from __future__ import annotations

import ipaddress
import logging
import queue
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from PIL import Image

from . import admin, sysinfo
from .battery import BatteryInfo, BatteryReader
from .config import (
    JOYSTICK_NATIVE_ROTATION,
    ROTATIONS,
    SCREEN_TIMEOUT_CHOICES,
    Settings,
    read_overlay_rotation,
    set_overlay_rotation,
)
from .events import Event
from .framebuffer import Framebuffer, wait_for_panel
from .input import GpioInput
from .keyboard import KeyboardState, Result
from .netinfo import default_gateway, ethernet_interface, ethernet_info, ip_addresses
from .ui import MenuEntry, Renderer, StatusSnapshot
from .wifi import Network, WifiManager

log = logging.getLogger(__name__)

CZ_ETH = "/usr/local/bin/cz-eth"
RUN_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"


class GoHome(Exception):
    """The KEY2/home button was pressed somewhere in the page stack."""


class BlankController:
    """Panel backlight, falling back to FBIOBLANK when gpio-backlight is absent."""

    def __init__(
        self,
        fb_device: Optional[Path] = None,
        backlight_root: Path = Path("/sys/class/backlight"),
    ):
        self.fb_device = fb_device
        self.backlight_root = backlight_root

    def _backlight_paths(self):
        paths = []
        try:
            for entry in sorted(self.backlight_root.glob("*")):
                brightness = entry / "brightness"
                maximum = entry / "max_brightness"
                power = entry / "bl_power"
                if brightness.exists() and maximum.exists():
                    try:
                        max_value = int(maximum.read_text().strip())
                    except (OSError, ValueError):
                        continue
                    if max_value > 0:
                        paths.append(("brightness", brightness, max_value))
                    elif power.exists():
                        # The fbtft backlight has max_brightness 0 and uses
                        # only bl_power (0=on, 4=off).
                        paths.append(("power", power, 0))
                    else:
                        paths.append(("brightness", brightness, max_value))
                elif power.exists():
                    paths.append(("power", power, 0))
        except OSError:
            pass
        return paths

    def set(self, on: bool) -> bool:
        controlled = False
        for kind, path, maximum in self._backlight_paths():
            try:
                if kind == "power":
                    path.write_text("0" if on else "4")
                else:
                    path.write_text(str(maximum) if on else "0")
                controlled = True
            except OSError:
                continue
        if controlled:
            return True
        return self._fb_blank(not on)

    def _fb_blank(self, blank: bool) -> bool:
        if not self.fb_device:
            return False
        try:
            import fcntl

            fd = self.fb_device.open("r+b", buffering=0)
            try:
                fcntl.ioctl(fd.fileno(), 0x4611, 4 if blank else 0)
            finally:
                fd.close()
            return True
        except OSError:
            return False


class App:
    def __init__(
        self,
        screen=None,
        input_source=None,
        settings: Optional[Settings] = None,
        wifi: Optional[WifiManager] = None,
        battery: Optional[BatteryReader] = None,
    ):
        self.settings = settings or Settings()
        self.renderer = Renderer()
        self.status = StatusSnapshot()
        self.battery = battery or BatteryReader()
        self.wifi = wifi or WifiManager()
        if hasattr(self.wifi, "set_preferred"):
            self.wifi.set_preferred(self.settings.wifi_interface)
        self.events: "queue.Queue[Event]" = queue.Queue()
        self.screen = screen
        self.input = input_source
        self._last_activity = time.monotonic()
        self._status_at = 0.0
        self._battery_info = BatteryInfo()
        self._blanked = False
        self._blank = BlankController(
            getattr(screen, "device", None) if screen is not None else None
        )

    # --------------------------------------------------------------- lifecycle
    def run(self) -> int:
        if self.screen is None:
            self.screen = Framebuffer(wait_for_panel())
            self._blank = BlankController(self.screen.device)
        self._blank.set(True)
        self.show(self.renderer.splash(self.status))
        time.sleep(1.0)
        if self.input is None:
            rotation = (read_overlay_rotation() - JOYSTICK_NATIVE_ROTATION) % 360
            self.input = GpioInput(self.events, rotation=rotation)
        self._drain_events()
        while True:
            try:
                self.main_menu()
            except GoHome:
                continue

    def close(self) -> None:
        if self.input is not None and hasattr(self.input, "close"):
            self.input.close()
        if self.screen is not None:
            self.screen.close()

    # ------------------------------------------------------------ input/waiting
    def _drain_events(self) -> None:
        while True:
            try:
                self.events.get_nowait()
            except queue.Empty:
                return

    def _blank_screen(self) -> None:
        if self._blanked:
            return
        controlled = self._blank.set(False)
        if not controlled:
            self.show(Image.new("RGB", (self.screen.width, self.screen.height), (0, 0, 0)))
        self._blanked = True

    def _wake_screen(self) -> None:
        if not self._blanked:
            return
        self._blank.set(True)
        self._blanked = False
        self._last_activity = time.monotonic()

    def wait_event(self, refresh: Optional[float] = None) -> Optional[Event]:
        """Wait for input.

        None means "the screen was just woken; repaint and keep waiting".
        Event.TICK asks the page to repaint for a status refresh.
        """

        refresh_at = None if refresh is None else time.monotonic() + refresh
        while True:
            now = time.monotonic()
            if self._blanked:
                # Any input only wakes the panel; it is deliberately consumed.
                self.events.get()
                self._wake_screen()
                return None

            idle = self.settings.screen_timeout_seconds
            idle_left = None
            if idle > 0:
                idle_left = self._last_activity + idle - now
                if idle_left <= 0:
                    self._blank_screen()
                    continue
            refresh_left = None if refresh_at is None else refresh_at - now
            if refresh_left is not None and refresh_left <= 0:
                return Event.TICK
            timeout = None
            for candidate in (idle_left, refresh_left):
                if candidate is not None and (timeout is None or candidate < timeout):
                    timeout = candidate

            try:
                event = self.events.get(timeout=timeout)
            except queue.Empty:
                continue
            self._last_activity = time.monotonic()

            if event is Event.SCREEN:
                self._blank_screen()
                continue
            if event is Event.HOME:
                raise GoHome()
            return event

    # ---------------------------------------------------------------- rendering
    def show(self, image: Image.Image) -> None:
        if self.screen is not None:
            self.screen.show(image)

    def refresh_status(self, force: bool = False) -> None:
        now = time.monotonic()
        if force or now - self._status_at >= 4.0:
            info = self.battery.read()
            self._battery_info = info
            snap = self.wifi.snapshot()
            self.status.battery = info.percent
            self.status.charging = bool(info.plugged)
            self.status.wifi_present = snap["wifi_present"]
            self.status.wifi_radio = snap["wifi_radio"]
            self.status.wifi_connected = snap["wifi_connected"]
            self.status.eth_present = snap["eth_present"]
            self.status.eth_up = snap["eth_up"]
            self._status_at = now
        self.status.clock = datetime.now().strftime("%H:%M")

    # ------------------------------------------------------------------- menus
    def run_menu(
        self,
        title: str,
        entries,
        hint: str = "",
        can_back: bool = True,
        visible: int = 5,
    ) -> None:
        selected = 0
        top = 0
        while True:
            self.refresh_status()
            current = entries() if callable(entries) else entries
            current = list(current)
            if not current:
                return
            selected = max(0, min(selected, len(current) - 1))
            max_top = max(0, len(current) - visible)
            if selected < top:
                top = selected
            if selected >= top + visible:
                top = selected - visible + 1
            top = max(0, min(top, max_top))

            self.show(
                self.renderer.menu(
                    title, current, selected, top, self.status, hint=hint, visible=visible
                )
            )
            event = self.wait_event(refresh=5)
            if event is None or event is Event.TICK:
                continue
            if event is Event.UP:
                selected = (selected - 1) % len(current)
            elif event is Event.DOWN:
                selected = (selected + 1) % len(current)
            elif event is Event.LEFT or event is Event.BACK:
                if can_back:
                    return
            elif event is Event.SELECT:
                current[selected].action()

    def confirm(self, title: str, message: str, yes: str = "YES", no: str = "NO") -> bool:
        lines = self.renderer.wrap_text(message)[:5]
        selected = 0
        while True:
            self.refresh_status()
            self.show(self.renderer.dialog(title, lines, [no, yes], selected, self.status))
            event = self.wait_event(refresh=5)
            if event is None or event is Event.TICK:
                continue
            if event in (Event.LEFT, Event.RIGHT, Event.UP, Event.DOWN):
                selected = 1 - selected
            elif event is Event.SELECT:
                return selected == 1
            elif event is Event.BACK:
                return False

    def show_pager(self, title: str, text: str, hint: str = "up/down scroll") -> None:
        lines = self.renderer.wrap_text(text)
        if not lines:
            lines = ["(no output)"]
        visible = 9
        top = 0
        max_top = max(0, len(lines) - visible)
        while True:
            self.refresh_status()
            self.show(self.renderer.pager(title, lines, top, self.status, hint=hint))
            event = self.wait_event(refresh=5)
            if event is None or event is Event.TICK:
                continue
            if event is Event.LEFT or event is Event.BACK:
                return
            if event is Event.UP:
                top = max(0, top - 1)
            elif event is Event.DOWN:
                top = min(max_top, top + 1)
            elif event is Event.SELECT:
                top = min(max_top, top + visible)

    def ask_text(
        self,
        title: str,
        *,
        mask: bool = False,
        max_len: int = 63,
        allow_empty: bool = True,
    ) -> Optional[str]:
        state = KeyboardState(max_len=max_len, mask=mask, allow_empty=allow_empty)
        while True:
            self.refresh_status()
            self.show(self.renderer.keyboard(title, state, self.status))
            event = self.wait_event()
            if event is None or event is Event.TICK:
                continue
            result, value = state.handle(event)
            if result is Result.DONE:
                return value
            if result is Result.CANCEL:
                return None

    # ------------------------------------------------------------------ helpers
    def busy(self, title: str, message: str, func):
        result: dict = {}

        def worker():
            try:
                result["value"] = func()
            except Exception as exc:  # re-raised in the UI thread below
                result["error"] = exc

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        frame = 0
        while thread.is_alive():
            self._drain_events()
            self.show(self.renderer.busy(title, message, frame, self.status))
            frame += 1
            thread.join(0.15)
        thread.join()
        self._last_activity = time.monotonic()
        if "error" in result:
            raise result["error"]
        return result.get("value")

    def run_command(self, title: str, args: list[str], timeout: float = 60.0) -> None:
        def work():
            try:
                proc = subprocess.run(
                    args,
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                    env={"PATH": RUN_PATH, "LC_ALL": "C", "LANG": "C"},
                )
            except FileNotFoundError:
                return f"{args[0]}: not found"
            except subprocess.TimeoutExpired:
                return f"{args[0]}: timed out after {int(timeout)}s"
            except OSError as exc:
                return f"{args[0]}: {exc}"
            text = (proc.stdout + proc.stderr).strip()
            if proc.returncode != 0:
                text = (text + f"\n\n(exit {proc.returncode})").strip()
            return text or "(no output)"

        text = self.busy(title, "running", work)
        self.show_pager(title, text)

    # --------------------------------------------------------------- main menu
    def _main_entries(self):
        return [
            MenuEntry("Wi-Fi", self.wifi_page),
            MenuEntry("Ethernet", self.ethernet_page),
            MenuEntry("System", self.system_page),
            MenuEntry("Remote", self.remote_page),
            MenuEntry("Display", self.display_page),
            MenuEntry("Power", self.power_page),
        ]

    def main_menu(self) -> None:
        self.run_menu(
            "PIZERO",
            self._main_entries,
            hint="press: select",
            can_back=False,
        )

    # --------------------------------------------------------------------- wifi
    def _wifi_entries(self):
        return [
            MenuEntry("Scan networks", self.wifi_scan),
            MenuEntry("Connect hidden network", self.wifi_hidden),
            MenuEntry(
                "Wi-Fi radio",
                self.wifi_toggle_radio,
                right="ON" if self.status.wifi_radio else "OFF",
            ),
            MenuEntry("Current connection", self.wifi_current),
            MenuEntry("Wi-Fi device", self.wifi_devices_page,
                      right=self.settings.wifi_interface),
            MenuEntry("IPv4 settings", self.wifi_ipv4_page),
            MenuEntry("Forget current network", self.wifi_forget),
        ]

    def wifi_page(self) -> None:
        self.run_menu(
            "WI-FI",
            self._wifi_entries,
            hint="press: open",
        )

    def wifi_devices_page(self) -> None:
        devices = self.wifi.devices()
        if not devices:
            self.show_pager("WI-FI DEVICE", "No Wi-Fi devices found.")
            return

        def choose(value: str) -> None:
            self.settings.set_wifi_interface(value)
            self.wifi.set_preferred(value)
            self.refresh_status(force=True)
            label = "Auto (USB first)" if value == "auto" else value
            self.show_pager("WI-FI DEVICE", f"Using {label}.")

        def entries():
            preferred = self.settings.wifi_interface
            result = [
                MenuEntry(
                    ("* " if preferred == "auto" else "") + "Auto (USB first)",
                    lambda: choose("auto"),
                    right="ON" if preferred == "auto" else None,
                )
            ]
            for device in devices:
                label = ("* " if device.name == preferred else "") + device.label
                result.append(
                    MenuEntry(
                        label,
                        lambda name=device.name: choose(name),
                        right=device.state,
                    )
                )
            result.append(MenuEntry("Rescan devices", self.wifi_devices_page))
            return result

        self.run_menu("WI-FI DEVICE", entries, hint="press: use")

    def wifi_toggle_radio(self) -> None:
        target = not self.status.wifi_radio
        ok, message = self.wifi.set_radio(target)
        self.refresh_status(force=True)
        if not ok:
            self.show_pager("WI-FI", message or "could not change the radio")

    def wifi_scan(self) -> None:
        if not self.status.wifi_radio:
            self.show_pager("WI-FI", "Wi-Fi is turned off.\nTurn it on from the Wi-Fi menu.")
            return
        if not self.wifi.interface():
            self.show_pager("WI-FI", "No Wi-Fi device found.")
            return
        ok, networks, error = self.busy("WI-FI", "Scanning networks", self.wifi.scan)
        if not ok:
            self.show_pager("WI-FI", error or "scan failed")
            return
        if not networks:
            self.show_pager("WI-FI", "No networks found.")
            return
        self.show_wifi_networks(networks)

    def show_wifi_networks(self, networks: list[Network]) -> None:
        entries = [MenuEntry("Rescan", self.wifi_scan)]
        for network in networks:
            entries.append(
                MenuEntry(
                    network.ssid,
                    lambda net=network: self.wifi_connect_network(net),
                    right=network.signal,
                    lock=network.secure,
                )
            )
        self.run_menu("WI-FI", entries, hint="press: connect")

    def wifi_connect_network(self, network: Network) -> None:
        if network.enterprise:
            self.show_pager(
                "WI-FI",
                "Enterprise (802.1X) networks are not supported by this menu.",
            )
            return
        password = ""
        if network.secure:
            password = self.ask_text(
                f"PW: {network.ssid}",
                mask=True,
                max_len=64,
                allow_empty=False,
            )
            if password is None:
                return
        ok, message = self.busy(
            "WI-FI",
            "Connecting",
            lambda: self.wifi.connect(network.ssid, password, network.security),
        )
        self.refresh_status(force=True)
        if ok:
            self.show_pager("WI-FI", f"Connected to {network.ssid}.")
        else:
            self.show_pager("WI-FI", f"Could not connect to {network.ssid}.\n\n{message}")

    def wifi_hidden(self) -> None:
        if not self.status.wifi_radio:
            self.show_pager("WI-FI", "Wi-Fi is turned off.\nTurn it on from the Wi-Fi menu.")
            return
        ssid = self.ask_text("HIDDEN SSID", max_len=32, allow_empty=False)
        if ssid is None:
            return
        password = self.ask_text(
            "HIDDEN PASSWORD",
            mask=True,
            max_len=64,
            allow_empty=True,
        )
        if password is None:
            return
        ok, message = self.busy(
            "WI-FI",
            "Connecting",
            lambda: self.wifi.connect(ssid, password, "", hidden=True),
        )
        self.refresh_status(force=True)
        if ok:
            self.show_pager("WI-FI", f"Connected to {ssid}.")
        else:
            self.show_pager("WI-FI", f"Could not connect to {ssid}.\n\n{message}")

    def wifi_current(self) -> None:
        if not self.status.wifi_connected:
            self.show_pager("WI-FI", "Not connected.")
            return
        ssid = self.wifi.current_ssid() or "(unknown SSID)"
        ok, text = self.wifi.connection_details()
        if not ok:
            ok, text = self.wifi.device_info()
        self.show_pager("WI-FI INFO", f"SSID: {ssid}\n\n{text}")

    def wifi_ipv4_page(self) -> None:
        if not self.status.wifi_connected:
            self.show_pager("WI-FI IPV4", "Not connected.")
            return
        name = self.wifi.connection_name()
        if not name:
            self.show_pager("WI-FI IPV4", "No active Wi-Fi connection profile.")
            return
        state = {"mode": self.wifi.ipv4_mode(name)}

        def set_dhcp() -> None:
            if not self.confirm(
                "WI-FI IPV4",
                "Switch this connection to DHCP?\n"
                "The current static address will be cleared.",
            ):
                return
            ok, message = self.busy(
                "WI-FI IPV4",
                "Switching to DHCP",
                lambda: self.wifi.set_ipv4(name, "auto"),
            )
            self.refresh_status(force=True)
            state["mode"] = self.wifi.ipv4_mode(name)
            self.show_pager("WI-FI IPV4", message if ok else (message or "could not change IPv4"))

        def set_static() -> None:
            address = self.ask_text(
                "IP/CIDR e.g. 192.168.1.50/24",
                max_len=18,
                allow_empty=False,
            )
            if address is None:
                return
            address = address.strip()
            try:
                interface = ipaddress.ip_interface(address)
            except ValueError:
                self.show_pager("WI-FI IPV4", "Invalid IP/CIDR. Example: 192.168.1.50/24")
                return
            gateway = self.ask_text(
                "GATEWAY (blank = none)",
                max_len=15,
                allow_empty=True,
            )
            if gateway is None:
                return
            gateway = gateway.strip()
            if gateway:
                try:
                    ipaddress.ip_address(gateway)
                except ValueError:
                    self.show_pager("WI-FI IPV4", "Invalid gateway address.")
                    return
            dns_text = self.ask_text(
                "DNS comma-separated (blank = none)",
                max_len=63,
                allow_empty=True,
            )
            if dns_text is None:
                return
            dns_entries = [part.strip() for part in dns_text.split(",") if part.strip()]
            for entry in dns_entries:
                try:
                    ipaddress.ip_address(entry)
                except ValueError:
                    self.show_pager("WI-FI IPV4", f"Invalid DNS address: {entry}")
                    return
            summary = (
                f"Profile: {name}\nAddress: {interface}\nGateway: {gateway or 'none'}\n"
                f"DNS: {', '.join(dns_entries) or 'none'}\n\nApply?"
            )
            if not self.confirm("SET STATIC IPV4", summary):
                return
            dns_value = ",".join(dns_entries)
            ok, message = self.busy(
                "WI-FI IPV4",
                "Applying static IPv4",
                lambda: self.wifi.set_ipv4(
                    name, "manual", str(interface), gateway, dns_value
                ),
            )
            self.refresh_status(force=True)
            state["mode"] = self.wifi.ipv4_mode(name)
            self.show_pager("WI-FI IPV4", message if ok else (message or "could not change IPv4"))

        def entries():
            return [
                MenuEntry("IPv4 method", self.wifi_current, right=state["mode"]),
                MenuEntry("Use DHCP", set_dhcp),
                MenuEntry("Set static IPv4", set_static),
                MenuEntry("Connection details", self.wifi_current),
            ]

        self.run_menu("WI-FI IPV4", entries, hint="press: change")

    def wifi_forget(self) -> None:
        name = self.wifi.connection_name()
        ssid = self.wifi.current_ssid() or name
        if not name:
            self.show_pager("WI-FI", "No active Wi-Fi network to forget.")
            return
        if not self.confirm(
            "FORGET WI-FI",
            f"Remove the saved connection for '{ssid}'?\nProfile: {name}",
        ):
            return
        ok, message = self.wifi.forget(name)
        self.refresh_status(force=True)
        self.show_pager("WI-FI", "Connection removed." if ok else (message or "could not remove"))

    # ----------------------------------------------------------------- ethernet
    def _ethernet_entries(self):
        return [
            MenuEntry("Status", lambda: self.run_command("ETH STATUS", [CZ_ETH, "status"])),
            MenuEntry("Link", lambda: self.run_command("ETH LINK", [CZ_ETH, "link"])),
            MenuEntry("DHCP lease", lambda: self.run_command("ETH LEASE", [CZ_ETH, "lease"])),
            MenuEntry("Switch LLDP", lambda: self.run_command("ETH LLDP", [CZ_ETH, "lldp"])),
            MenuEntry("Internet check", self.ethernet_internet_check),
            MenuEntry("ARP sweep", lambda: self.run_command("ETH ARP", [CZ_ETH, "arp"], 120)),
            MenuEntry("TCP ports", lambda: self.run_command("ETH PORTS", [CZ_ETH, "ports"])),
        ]

    def ethernet_page(self) -> None:
        self.run_menu("ETHERNET", self._ethernet_entries, hint="press: run")

    def ethernet_internet_check(self) -> None:
        def work():
            parts = []
            for args in ([CZ_ETH, "ping"], [CZ_ETH, "dns"]):
                try:
                    proc = subprocess.run(
                        args,
                        capture_output=True,
                        text=True,
                        timeout=30,
                        env={"PATH": RUN_PATH, "LC_ALL": "C", "LANG": "C"},
                    )
                    parts.append((proc.stdout + proc.stderr).strip())
                except (OSError, subprocess.TimeoutExpired) as exc:
                    parts.append(f"{args[0]}: {exc}")
            return "\n\n".join(part for part in parts if part) or "(no output)"

        text = self.busy("ETHERNET", "Checking internet", work)
        self.show_pager("INTERNET CHECK", text)

    # ------------------------------------------------------------------- system
    def _system_entries(self):
        return [
            MenuEntry("Overview", self.system_overview),
            MenuEntry("Network tools", self.network_tools_page),
            MenuEntry("Remote access", self.remote_page),
            MenuEntry("Time & clock", self.time_page),
            MenuEntry("Maintenance", self.maintenance_page),
            MenuEntry("Software", self.software_page),
        ]

    def system_page(self) -> None:
        self.run_menu("SYSTEM", self._system_entries, hint="press: open")

    def system_overview(self) -> None:
        self.refresh_status(force=True)
        wifi_ssid = self.wifi.current_ssid() if self.status.wifi_present else None
        eth_iface = ethernet_interface() if self.status.eth_present else None
        text = "\n".join(
            sysinfo.gather(
                self._battery_info,
                wifi_ssid,
                eth_iface,
                wifi_present=self.status.wifi_present,
            )
        )
        self.show_pager("OVERVIEW", text)

    # ------------------------------------------------------------------- remote
    def remote_page(self) -> None:
        self.refresh_status(force=True)
        state = {"ssh": admin.ssh_status(), "mdns": admin.mdns_active()}

        def toggle():
            self.remote_toggle_ssh(state)

        def entries():
            ssh = state["ssh"]
            return [
                MenuEntry(
                    "SSH server",
                    toggle,
                    right="ON" if ssh["active"] else "OFF",
                ),
                MenuEntry("Hostname & mDNS", self.remote_hostname),
                MenuEntry("IPv4 addresses", self.remote_ip),
                MenuEntry("Default password", self.remote_password),
            ]

        self.run_menu("REMOTE", entries, hint="press: toggle")

    def remote_toggle_ssh(self, state: dict) -> None:
        target = not state["ssh"]["active"]
        if target:
            message = (
                "Enable the SSH server?\n\n"
                "User: pi\nPassword: raspberry (default)\n"
                "Change the password after enabling."
            )
        else:
            message = "Disable the SSH server and socket?"
        if not self.confirm("REMOTE ACCESS", message):
            return
        ok, message = self.busy(
            "REMOTE", "Updating SSH", lambda: admin.set_ssh(target)
        )
        state["ssh"] = admin.ssh_status()
        if not ok:
            self.show_pager("REMOTE", message or "could not change SSH")

    def remote_hostname(self) -> None:
        host = admin.hostname()
        mdns = admin.mdns_active()
        self.show_pager(
            "REMOTE",
            "\n".join(
                [
                    f"Hostname: {host}",
                    f"mDNS: {host}.local",
                    f"mDNS service: {'active' if mdns else 'inactive'}",
                    f"SSH: {'active' if admin.ssh_status()['active'] else 'inactive'}",
                    "SSH port: 22",
                ]
            ),
        )

    def remote_ip(self) -> None:
        addresses = ip_addresses()
        self.show_pager(
            "REMOTE",
            "\n".join(addresses) if addresses else "No global IPv4 addresses.",
        )

    def remote_password(self) -> None:
        self.show_pager(
            "REMOTE",
            "The pi user still uses the image default password.\n\n"
            "Change it after enabling SSH:\n"
            "  passwd\n\n"
            "Then disable SSH from this menu when you no longer need it.",
        )

    # ------------------------------------------------------------------ network
    def _network_entries(self):
        return [
            MenuEntry(
                "Interfaces",
                lambda: self.run_command(
                    "INTERFACES", ["ip", "-4", "-br", "addr", "show"], 10
                ),
            ),
            MenuEntry(
                "Routing table",
                lambda: self.run_command("ROUTES", ["ip", "-4", "route", "show"], 10),
            ),
            MenuEntry("Ping gateway", self.network_ping_gateway),
            MenuEntry("Ping 1.1.1.1", lambda: self.network_ping("1.1.1.1")),
            MenuEntry("DNS lookup", self.network_dns),
            MenuEntry("Traceroute", self.network_traceroute),
            MenuEntry("Wi-Fi details", self.wifi_current),
            MenuEntry("IPv4 settings", self.wifi_ipv4_page),
        ]

    def network_tools_page(self) -> None:
        self.run_menu("NETWORK", self._network_entries, hint="press: run")

    def network_ping_gateway(self) -> None:
        gateway = default_gateway()
        if not gateway:
            self.show_pager("NETWORK", "No default gateway.")
            return
        self.network_ping(gateway)

    def network_ping(self, target: str) -> None:
        self.run_command(
            f"PING {target}",
            ["ping", "-c", "4", "-W", "2", target],
            timeout=20,
        )

    def network_dns(self) -> None:
        host = self.ask_text("LOOKUP HOSTNAME", max_len=253, allow_empty=False)
        if host is None:
            return
        self.run_command("DNS LOOKUP", ["getent", "hosts", host.strip()], timeout=15)

    def network_traceroute(self) -> None:
        if not shutil.which("traceroute", path=RUN_PATH):
            self.show_pager("TRACEROUTE", "traceroute is not installed.")
            return
        host = self.ask_text("TRACE HOSTNAME", max_len=253, allow_empty=False)
        if host is None:
            return
        self.run_command(
            "TRACEROUTE",
            ["traceroute", "-n", "-w", "2", "-q", "1", host.strip()],
            timeout=60,
        )

    # --------------------------------------------------------------------- time
    def time_page(self) -> None:
        self.refresh_status(force=True)
        state = {"status": admin.time_status()}

        def toggle_ntp() -> None:
            target = state["status"]["ntp"] != "yes"
            ok, message = self.busy(
                "TIME", "Updating NTP", lambda: admin.set_ntp(target)
            )
            state["status"] = admin.time_status()
            if not ok:
                self.show_pager("TIME", message or "could not change NTP")

        def sync() -> None:
            ok, message = self.busy("TIME", "Syncing clock", admin.sync_now)
            state["status"] = admin.time_status()
            self.show_pager("TIME", message if ok else (message or "could not sync"))

        def set_clock() -> None:
            if state["status"]["ntp"] == "yes":
                if not self.confirm(
                    "TIME",
                    "NTP is on. Setting the clock will turn NTP off. Continue?",
                ):
                    return
            text = self.ask_text(
                "DATE YYYY-MM-DD HH:MM",
                max_len=16,
                allow_empty=False,
            )
            if text is None:
                return
            ok, message = self.busy(
                "TIME", "Setting clock", lambda: admin.set_time(text)
            )
            state["status"] = admin.time_status()
            self.show_pager("TIME", message if ok else (message or "could not set time"))

        def timezone() -> None:
            self.timezone_menu()
            state["status"] = admin.time_status()

        def entries():
            status = state["status"]
            return [
                MenuEntry("Current time", self.time_current),
                MenuEntry("Set timezone", timezone),
                MenuEntry("Set date/time", set_clock),
                MenuEntry(
                    "NTP",
                    toggle_ntp,
                    right="ON" if status["ntp"] == "yes" else "OFF",
                ),
                MenuEntry("Sync now", sync),
            ]

        self.run_menu("TIME", entries, hint="press: open")

    def time_current(self) -> None:
        self.show_pager("TIME", admin.time_report())

    def timezone_menu(self) -> None:
        current = admin.time_status()["timezone"]
        zones = admin.timezone_list()
        if current not in zones and current != "unknown":
            zones.insert(0, current)
        ordered = ([current] if current in zones else []) + [
            zone for zone in zones if zone != current
        ]
        if not ordered:
            self.show_pager("TIMEZONE", "No timezones found.")
            return
        entries = [
            MenuEntry(
                ("* " if zone == current else "") + zone,
                lambda selected=zone: self.set_timezone(selected),
            )
            for zone in ordered
        ]
        self.run_menu("TIMEZONE", entries, hint="press: set")

    def set_timezone(self, zone: str) -> None:
        ok, message = self.busy(
            "TIMEZONE", "Setting timezone", lambda: admin.set_timezone(zone)
        )
        self.refresh_status(force=True)
        self.show_pager("TIMEZONE", message if ok else (message or "could not set timezone"))

    # --------------------------------------------------------------- maintenance
    def _maintenance_entries(self):
        return [
            MenuEntry("Service status", self.maintenance_services),
            MenuEntry(
                "Menu log",
                lambda: self.run_command(
                    "MENU LOG",
                    ["journalctl", "-u", "lcdhat-menu", "-n", "300", "--no-pager"],
                    20,
                ),
            ),
            MenuEntry(
                "Network log",
                lambda: self.run_command(
                    "NETWORK LOG",
                    ["journalctl", "-u", "NetworkManager", "-n", "300", "--no-pager"],
                    20,
                ),
            ),
            MenuEntry(
                "Warnings",
                lambda: self.run_command(
                    "WARNINGS",
                    ["journalctl", "-b", "-p", "warning", "-n", "200", "--no-pager"],
                    20,
                ),
            ),
            MenuEntry("Restart network", self.maintenance_restart_network),
        ]

    def maintenance_page(self) -> None:
        self.run_menu("MAINTENANCE", self._maintenance_entries, hint="press: run")

    def maintenance_services(self) -> None:
        self.show_pager("SERVICES", admin.services_report())

    def maintenance_restart_network(self) -> None:
        if not self.confirm(
            "NETWORK",
            "Restart NetworkManager?\nThe Wi-Fi/Ethernet link will drop briefly.",
        ):
            return
        ok, message = self.busy(
            "NETWORK", "Restarting network", admin.restart_network
        )
        self.refresh_status(force=True)
        self.show_pager("NETWORK", message if ok else (message or "could not restart"))

    # ------------------------------------------------------------------ software
    def _software_entries(self):
        return [
            MenuEntry("Version", self.software_version),
            MenuEntry("Check GitHub", self.software_check),
            MenuEntry("Update menu", self.software_update),
        ]

    def software_page(self) -> None:
        self.run_menu("SOFTWARE", self._software_entries, hint="press: open")

    def software_version(self) -> None:
        self.show_pager(
            "SOFTWARE",
            f"Menu version: {admin.version()}\n\n"
            f"Repository: {admin.REPO}\n"
            f"Package: {admin.PACKAGE_DIR}",
        )

    def software_check(self) -> None:
        ok, message = self.busy(
            "SOFTWARE", "Checking GitHub", admin.check_update
        )
        self.show_pager("SOFTWARE", message)

    def software_update(self) -> None:
        if not self.confirm(
            "SOFTWARE",
            "Download and install the latest menu from GitHub main?\n"
            "The menu service will restart.",
        ):
            return
        ok, message = self.busy(
            "SOFTWARE", "Downloading update", admin.update_menu
        )
        if not ok:
            self.show_pager("SOFTWARE", message)

    # ------------------------------------------------------------------ display
    def _display_entries(self):
        timeout = self.settings.screen_timeout_minutes
        timeout_label = "never" if timeout == 0 else f"{timeout}m"
        return [
            MenuEntry("Screen timeout", self.timeout_menu, right=timeout_label),
            MenuEntry("Rotation", self.rotation_menu,
                      right=str(read_overlay_rotation())),
            MenuEntry("Turn screen off", self.screen_off),
        ]

    def display_page(self) -> None:
        self.run_menu("DISPLAY", self._display_entries, hint="press: change")

    def timeout_menu(self) -> None:
        def entries():
            cur = self.settings.screen_timeout_minutes
            result = []
            for minutes in SCREEN_TIMEOUT_CHOICES:
                label = "Never" if minutes == 0 else f"{minutes} min"
                if minutes == cur:
                    label = "* " + label
                result.append(
                    MenuEntry(
                        label,
                        lambda m=minutes: self.settings.set_screen_timeout(m),
                    )
                )
            return result

        self.run_menu("SCREEN TIMEOUT", entries, hint="press: choose")

    def rotation_menu(self) -> None:
        def entries():
            current = read_overlay_rotation()
            result = []
            for degrees in ROTATIONS:
                label = f"{degrees} degrees"
                if degrees == current:
                    label = "* " + label
                result.append(
                    MenuEntry(
                        label,
                        lambda d=degrees: self.set_rotation(d),
                    )
                )
            return result

        self.run_menu("SCREEN ROTATION", entries, hint="press: choose")

    def set_rotation(self, degrees: int) -> None:
        if degrees == read_overlay_rotation():
            return
        if not self.confirm(
            "SCREEN ROTATION",
            f"Set rotation to {degrees} degrees and reboot now?",
        ):
            return
        try:
            set_overlay_rotation(degrees)
        except (OSError, RuntimeError, ValueError) as exc:
            self.show_pager("SCREEN ROTATION", f"Could not update config.txt:\n{exc}")
            return
        self.power_action("reboot")

    def screen_off(self) -> None:
        self._blank_screen()

    # -------------------------------------------------------------------- power
    def _power_entries(self):
        return [
            MenuEntry("Reboot", lambda: self.power_confirm("reboot")),
            MenuEntry("Shutdown", lambda: self.power_confirm("poweroff")),
        ]

    def power_page(self) -> None:
        self.run_menu("POWER", self._power_entries, hint="press: choose")

    def power_confirm(self, action: str) -> None:
        word = "Reboot" if action == "reboot" else "Power off"
        if not self.confirm("POWER", f"{word} now?"):
            return
        self.power_action(action)

    def power_action(self, action: str) -> None:
        message = "Rebooting..." if action == "reboot" else "Powering off..."
        self.show(self.renderer.busy("POWER", message, 0, self.status))
        try:
            proc = subprocess.run(
                ["systemctl", action],
                capture_output=True,
                text=True,
                timeout=15,
                env={"PATH": RUN_PATH, "LC_ALL": "C", "LANG": "C"},
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            self.show_pager("POWER", f"systemctl {action} failed:\n{exc}")
            return
        if proc.returncode != 0:
            text = (proc.stdout + proc.stderr).strip() or f"exit {proc.returncode}"
            self.show_pager("POWER", f"systemctl {action} failed:\n{text}")
            return
        # Keep painting until systemd stops this unit as part of the shutdown.
        frame = 1
        while True:
            self.show(self.renderer.busy("POWER", message, frame, self.status))
            frame += 1
            time.sleep(1.0)


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    if sys.version_info < (3, 9):
        log.error("Python 3.9 or newer is required")
        return 1
    app = App()
    try:
        return app.run()
    finally:
        app.close()


if __name__ == "__main__":
    raise SystemExit(main())
