"""NetworkManager helpers used by the joystick menu."""

from __future__ import annotations

import logging
import shutil
import subprocess
from dataclasses import dataclass
from typing import Optional

log = logging.getLogger(__name__)

NMCLI = shutil.which("nmcli") or "/usr/bin/nmcli"


@dataclass
class Network:
    ssid: str
    signal: int
    security: str

    @property
    def secure(self) -> bool:
        return bool(self.security and self.security.strip() not in ("", "--"))

    @property
    def enterprise(self) -> bool:
        return "802.1X" in self.security or "EAP" in self.security


def parse_terse(line: str) -> list[str]:
    """Split one nmcli -t line, decoding its backslash escapes."""

    fields: list[str] = []
    current: list[str] = []
    escaped = False
    for ch in line:
        if escaped:
            current.append(ch)
            escaped = False
        elif ch == "\\":
            escaped = True
        elif ch == ":":
            fields.append("".join(current))
            current = []
        else:
            current.append(ch)
    fields.append("".join(current))
    return fields


def run(args: list[str], timeout: float = 20.0) -> subprocess.CompletedProcess:
    env = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
           "LC_ALL": "C", "LANG": "C"}
    return subprocess.run(
        [NMCLI] + args,
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env,
    )


class WifiManager:
    def __init__(self):
        self._iface: Optional[str] = None
        self._iface_checked = 0.0

    # --------------------------------------------------------------- topology
    def interface(self) -> Optional[str]:
        try:
            proc = run(["-t", "-f", "DEVICE,TYPE", "device"], timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            return None
        if proc.returncode != 0:
            return None
        for line in proc.stdout.splitlines():
            fields = parse_terse(line)
            if len(fields) >= 2 and fields[1] == "wifi":
                self._iface = fields[0]
                return self._iface
        return None

    def snapshot(self) -> dict:
        """One cheap call for the status header."""

        result = {
            "wifi_present": False,
            "wifi_radio": True,
            "wifi_connected": False,
            "eth_present": False,
            "eth_up": False,
        }
        try:
            proc = run(["-t", "-f", "DEVICE,TYPE,STATE", "device"], timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            return result
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                fields = parse_terse(line)
                if len(fields) < 3:
                    continue
                _, kind, state = fields[0], fields[1], fields[2]
                if kind == "wifi":
                    result["wifi_present"] = True
                    if state.startswith("connected"):
                        result["wifi_connected"] = True
                elif kind == "ethernet":
                    result["eth_present"] = True
                    if state.startswith("connected"):
                        result["eth_up"] = True
        try:
            radio = run(["radio", "wifi"], timeout=5)
            result["wifi_radio"] = radio.stdout.strip() == "enabled"
        except (OSError, subprocess.TimeoutExpired):
            pass
        return result

    # ------------------------------------------------------------------ wifi
    def radio(self) -> bool:
        try:
            proc = run(["radio", "wifi"], timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            return False
        return proc.stdout.strip() == "enabled"

    def set_radio(self, enabled: bool) -> tuple[bool, str]:
        try:
            proc = run(["radio", "wifi", "on" if enabled else "off"], timeout=8)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return False, str(exc)
        return proc.returncode == 0, (proc.stdout + proc.stderr).strip()

    def scan(self) -> tuple[bool, list[Network], str]:
        iface = self.interface()
        if not iface:
            return False, [], "No Wi-Fi device found"
        try:
            proc = run(
                ["-t", "-f", "SSID,SIGNAL,SECURITY", "device", "wifi", "list",
                 "ifname", iface, "--rescan", "yes"],
                timeout=30,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return False, [], str(exc)
        if proc.returncode != 0:
            return False, [], (proc.stdout + proc.stderr).strip()

        by_ssid: dict[str, Network] = {}
        for line in proc.stdout.splitlines():
            fields = parse_terse(line)
            if len(fields) < 3:
                continue
            ssid, signal_raw, security = fields[0], fields[1], fields[2]
            if not ssid:
                continue
            try:
                signal = max(0, min(100, int(signal_raw)))
            except ValueError:
                signal = 0
            network = Network(ssid=ssid, signal=signal, security=security)
            old = by_ssid.get(ssid)
            if old is None or network.signal > old.signal:
                by_ssid[ssid] = network
        networks = sorted(by_ssid.values(), key=lambda n: (-n.signal, n.ssid.lower()))
        return True, networks, ""

    def current_ssid(self) -> Optional[str]:
        iface = self.interface()
        if not iface:
            return None
        try:
            proc = run(["-t", "-f", "ACTIVE,SSID", "device", "wifi", "list",
                        "ifname", iface], timeout=8)
        except (OSError, subprocess.TimeoutExpired):
            return None
        if proc.returncode != 0:
            return None
        for line in proc.stdout.splitlines():
            fields = parse_terse(line)
            if len(fields) >= 2 and fields[0] == "yes":
                return fields[1] or None
        return None

    def device_info(self, iface: Optional[str] = None) -> tuple[bool, str]:
        iface = iface or self.interface()
        if not iface:
            return False, "No interface found"
        try:
            proc = run(["device", "show", iface], timeout=10)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return False, str(exc)
        return proc.returncode == 0, (proc.stdout + proc.stderr).strip()

    def connection_name(self, iface: Optional[str] = None) -> Optional[str]:
        iface = iface or self.interface()
        if not iface:
            return None
        try:
            proc = run(
                ["-t", "-f", "NAME,DEVICE", "connection", "show", "--active"],
                timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        if proc.returncode != 0:
            return None
        for line in proc.stdout.splitlines():
            fields = parse_terse(line)
            if len(fields) >= 2 and fields[1] == iface and fields[0]:
                return fields[0]
        return None

    def ipv4_mode(self, name: Optional[str], iface: Optional[str] = None) -> str:
        if not name:
            name = self.connection_name(iface)
        if not name:
            return "unknown"
        try:
            proc = run(
                ["-g", "ipv4.method", "connection", "show", "id", name],
                timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired):
            return "unknown"
        if proc.returncode != 0:
            return "unknown"
        return proc.stdout.strip() or "unknown"

    def set_ipv4(
        self,
        name: str,
        mode: str,
        address: str = "",
        gateway: str = "",
        dns: str = "",
    ) -> tuple[bool, str]:
        if mode not in ("auto", "manual"):
            return False, "invalid IPv4 mode"
        if not name:
            return False, "no active Wi-Fi connection"
        if mode == "manual" and not address:
            return False, "a static address is required"
        args = ["connection", "modify", "id", name, "ipv4.method", mode]
        args += ["ipv4.addresses", address if mode == "manual" else ""]
        args += ["ipv4.gateway", gateway if mode == "manual" else ""]
        args += ["ipv4.dns", dns if mode == "manual" else ""]
        try:
            changed = run(args, timeout=15)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return False, str(exc)
        if changed.returncode != 0:
            return False, (changed.stdout + changed.stderr).strip() or "could not change IPv4"
        try:
            up = run(["-w", "45", "connection", "up", "id", name], timeout=55)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return False, str(exc)
        if up.returncode != 0:
            return False, (up.stdout + up.stderr).strip() or "could not reactivate connection"
        return True, "IPv4 set to " + ("DHCP" if mode == "auto" else address)

    def connection_details(self, iface: Optional[str] = None) -> tuple[bool, str]:
        iface = iface or self.interface()
        if not iface:
            return False, "No Wi-Fi device found."
        try:
            proc = run(
                [
                    "-t",
                    "-f",
                    "GENERAL.CONNECTION,GENERAL.STATE,GENERAL.HWADDR,"
                    "IP4.ADDRESS,IP4.GATEWAY,IP4.DNS",
                    "device",
                    "show",
                    iface,
                ],
                timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return False, str(exc)
        if proc.returncode != 0:
            return False, (proc.stdout + proc.stderr).strip() or "No information"
        values: dict[str, list[str]] = {}
        for line in proc.stdout.splitlines():
            key, sep, value = line.partition(":")
            if not sep:
                continue
            values.setdefault(key.split("[", 1)[0], []).append(value)
        name = (values.get("GENERAL.CONNECTION") or ["--"])[0]
        lines = [
            f"Interface: {iface}",
            f"Connection: {name}",
            f"State: {(values.get('GENERAL.STATE') or ['?'])[0]}",
            f"HW address: {(values.get('GENERAL.HWADDR') or ['?'])[0]}",
        ]
        if name and name != "--":
            try:
                mode = run(
                    ["-g", "ipv4.method", "connection", "show", "id", name],
                    timeout=10,
                )
                if mode.returncode == 0:
                    lines.append(f"IPv4 method: {mode.stdout.strip() or 'unknown'}")
            except (OSError, subprocess.TimeoutExpired):
                pass
        for address in values.get("IP4.ADDRESS", []):
            lines.append(f"IPv4: {address}")
        for gateway in values.get("IP4.GATEWAY", []):
            lines.append(f"Gateway: {gateway}")
        for dns in values.get("IP4.DNS", []):
            lines.append(f"DNS: {dns}")
        try:
            wifi = run(
                [
                    "-t",
                    "-f",
                    "IN-USE,SSID,SIGNAL,SECURITY,FREQ,CHAN",
                    "device",
                    "wifi",
                    "list",
                    "ifname",
                    iface,
                ],
                timeout=15,
            )
        except (OSError, subprocess.TimeoutExpired):
            wifi = None
        if wifi is not None and wifi.returncode == 0:
            for line in wifi.stdout.splitlines():
                fields = parse_terse(line)
                if len(fields) < 6 or fields[0].strip() != "*":
                    continue
                signal, freq, chan = fields[2], fields[4], fields[5]
                try:
                    mhz = int(float(freq.split()[0]))
                    band = "2.4GHz" if mhz < 3000 else f"{mhz // 1000}GHz"
                except (ValueError, IndexError):
                    band = "?"
                lines.append(f"SSID: {fields[1]}")
                lines.append(f"Signal: {signal}%")
                lines.append(f"Security: {fields[3]}")
                lines.append(f"Band/channel: {band} / {chan}")
                break
        return True, "\n".join(lines)

    # ------------------------------------------------------------- connecting
    def connect(
        self,
        ssid: str,
        password: str = "",
        security: str = "",
        hidden: bool = False,
    ) -> tuple[bool, str]:
        if not ssid:
            return False, "SSID cannot be empty"
        if len(ssid.encode("utf-8")) > 32:
            return False, "SSID is longer than 32 bytes"
        if "802.1X" in security or "EAP" in security:
            return False, "Enterprise (802.1X) networks are not supported"
        if "WEP" in security.upper():
            return False, "WEP networks are not supported"

        secure = bool(password)
        if security.strip() not in ("", "--") and not secure:
            return False, "This network needs a password"
        if secure and len(password) not in range(8, 65):
            return False, "WPA password must be 8-63 characters"
        if len(password) == 64 and any(c not in "0123456789abcdefABCDEF" for c in password):
            return False, "64-character WPA key must be hex"

        iface = self.interface()
        if not iface:
            return False, "No Wi-Fi device found"

        if not secure:
            candidates = [None]
        elif "SAE" in security or "WPA3" in security:
            candidates = ["sae", "wpa-psk"]
        elif hidden and not security:
            # A hidden AP gives us no security field to inspect.
            candidates = ["wpa-psk", "sae"]
        else:
            candidates = ["wpa-psk"]

        last = ""
        for key_mgmt in candidates:
            try:
                run(["connection", "delete", "id", ssid], timeout=8)
            except (OSError, subprocess.TimeoutExpired):
                pass
            args = ["connection", "add", "type", "wifi", "con-name", ssid,
                    "ifname", iface, "ssid", ssid]
            if hidden:
                args += ["wifi.hidden", "yes"]
            if key_mgmt:
                args += ["wifi-sec.key-mgmt", key_mgmt, "wifi-sec.psk", password]
            try:
                add = run(args, timeout=10)
            except (OSError, subprocess.TimeoutExpired) as exc:
                last = str(exc)
                continue
            if add.returncode != 0:
                last = (add.stdout + add.stderr).strip()
                continue
            try:
                up = run(["-w", "45", "connection", "up", "id", ssid], timeout=55)
            except (OSError, subprocess.TimeoutExpired) as exc:
                last = str(exc)
                continue
            if up.returncode == 0:
                return True, (up.stdout + up.stderr).strip()
            last = (up.stdout + up.stderr).strip()
        return False, last or "could not connect"

    def forget(self, ssid: str) -> tuple[bool, str]:
        try:
            proc = run(["connection", "delete", "id", ssid], timeout=10)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return False, str(exc)
        return proc.returncode == 0, (proc.stdout + proc.stderr).strip()
