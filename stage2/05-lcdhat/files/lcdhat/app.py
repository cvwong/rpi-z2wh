"""The joystick-driven menu for the Raspberry Pi Zero 2 W LCD HAT."""

from __future__ import annotations

import logging
import queue
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from PIL import Image

from . import sysinfo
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
from .netinfo import ethernet_interface, ethernet_info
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
            MenuEntry("Forget current network", self.wifi_forget),
        ]

    def wifi_page(self) -> None:
        self.run_menu(
            "WI-FI",
            self._wifi_entries,
            hint="press: open",
        )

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
        ok, text = self.wifi.device_info()
        self.show_pager("WI-FI INFO", f"SSID: {ssid}\n\n{text}")

    def wifi_forget(self) -> None:
        ssid = self.wifi.current_ssid()
        if not ssid:
            self.show_pager("WI-FI", "No active Wi-Fi network to forget.")
            return
        if not self.confirm("FORGET WI-FI", f"Remove the saved connection for '{ssid}'?"):
            return
        ok, message = self.wifi.forget(ssid)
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
    def system_page(self) -> None:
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
        self.show_pager("SYSTEM", text)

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
