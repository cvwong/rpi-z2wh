"""Privileged helpers for remote access, clock, services and menu updates."""

from __future__ import annotations

import json
import py_compile
import shutil
import socket
import subprocess
import tarfile
import tempfile
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Optional

RUN_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
PACKAGE_DIR = Path("/usr/local/lib/lcdhat")
VERSION_FILE = PACKAGE_DIR / "VERSION"
BACKUP_DIR = Path("/var/lib/lcdhat/backups")
REPO = "cvwong/rpi-z2wh"
TARBALL_URL = f"https://codeload.github.com/{REPO}/tar.gz/refs/heads/main"
PACKAGE_PREFIX = f"{REPO.split('/')[-1]}-main/stage2/05-lcdhat/files/lcdhat/"


def run(args: list[str], timeout: float = 15.0) -> subprocess.CompletedProcess:
    env = {"PATH": RUN_PATH, "LC_ALL": "C", "LANG": "C"}
    try:
        return subprocess.run(
            args, capture_output=True, text=True, timeout=timeout, env=env
        )
    except FileNotFoundError as exc:
        return subprocess.CompletedProcess(args, 127, "", str(exc))
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 124, "", f"timed out after {int(timeout)}s")
    except OSError as exc:
        return subprocess.CompletedProcess(args, 1, "", str(exc))


def _output(proc: subprocess.CompletedProcess) -> str:
    return (proc.stdout + proc.stderr).strip()


def hostname() -> str:
    return socket.gethostname() or "unknown"


def _unit_state(unit: str) -> tuple[bool, bool]:
    active = run(["systemctl", "is-active", unit], timeout=5).stdout.strip()
    enabled = run(["systemctl", "is-enabled", unit], timeout=5).stdout.strip()
    return enabled in ("enabled", "enabled-runtime"), active in ("active", "activating", "reloading")


def ssh_status() -> dict:
    service_enabled, service_active = _unit_state("ssh.service")
    socket_enabled, socket_active = _unit_state("ssh.socket")
    return {
        "enabled": service_enabled or socket_enabled,
        "active": service_active or socket_active,
        "service_enabled": service_enabled,
        "service_active": service_active,
        "socket_enabled": socket_enabled,
        "socket_active": socket_active,
    }


def set_ssh(enabled: bool) -> tuple[bool, str]:
    flags = (Path("/boot/firmware/ssh"), Path("/boot/firmware/ssh.txt"),
             Path("/boot/ssh"), Path("/boot/ssh.txt"))
    if enabled:
        proc = run(["systemctl", "enable", "--now", "ssh.service"], timeout=20)
        if proc.returncode != 0:
            return False, _output(proc) or "could not enable SSH"
        return True, "SSH enabled"
    messages = []
    for unit in ("ssh.service", "ssh.socket"):
        proc = run(["systemctl", "disable", "--now", unit], timeout=20)
        if proc.returncode != 0:
            messages.append(_output(proc))
    for flag in flags:
        try:
            flag.unlink()
        except OSError:
            pass
    if messages:
        # A missing ssh.socket is normal on minimal OpenSSH installs.
        return True, "SSH disabled"
    return True, "SSH disabled"


def mdns_active() -> bool:
    return run(["systemctl", "is-active", "avahi-daemon.service"], timeout=5).stdout.strip() == "active"


def _timedatectl_value(prop: str) -> str:
    proc = run(["timedatectl", "show", f"-p{prop}", "--value"], timeout=5)
    return proc.stdout.strip() if proc.returncode == 0 else ""


def time_status() -> dict:
    return {
        "ntp": _timedatectl_value("NTP") or "unknown",
        "synchronized": _timedatectl_value("NTPSynchronized") or "unknown",
        "timezone": _timedatectl_value("Timezone") or "unknown",
        "time": _timedatectl_value("TimeUSec") or datetime.now().isoformat(timespec="seconds"),
        "rtc": _timedatectl_value("RTCTimeUSec"),
    }


def time_report() -> str:
    status = time_status()
    sections = [
        f"NTP enabled: {status['ntp']}",
        f"NTP synchronized: {status['synchronized']}",
        f"Timezone: {status['timezone']}",
        f"System time: {status['time']}",
        f"RTC time: {status['rtc'] or 'not available'}",
    ]
    proc = run(["timedatectl", "status", "--no-pager"], timeout=5)
    if proc.returncode == 0 and proc.stdout.strip():
        sections.extend(["", proc.stdout.strip()])
    proc = run(["timedatectl", "timesync-status", "--no-pager"], timeout=5)
    if proc.returncode == 0 and proc.stdout.strip():
        sections.extend(["", proc.stdout.strip()])
    return "\n".join(sections)


def timezone_list() -> list[str]:
    proc = run(["timedatectl", "list-timezones"], timeout=10)
    if proc.returncode == 0:
        zones = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
        if zones:
            return zones
    root = Path("/usr/share/zoneinfo")
    zones = []
    try:
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            rel = path.relative_to(root).as_posix()
            if rel.startswith(("posix/", "right/")) or rel in {
                "posix", "right", "localtime", "posixrules", "zone.tab",
                "zone1970.tab", "iso3166.tab", "leap-seconds.list",
            }:
                continue
            zones.append(rel)
    except OSError:
        pass
    return sorted(zones)


def set_timezone(zone: str) -> tuple[bool, str]:
    if not zone or ".." in zone or zone.startswith("/"):
        return False, "invalid timezone"
    proc = run(["timedatectl", "set-timezone", zone], timeout=15)
    return proc.returncode == 0, _output(proc) or f"timezone set to {zone}"


def set_ntp(enabled: bool) -> tuple[bool, str]:
    proc = run(["timedatectl", "set-ntp", "true" if enabled else "false"], timeout=15)
    return proc.returncode == 0, _output(proc)


def sync_now() -> tuple[bool, str]:
    proc = run(["timedatectl", "set-ntp", "true"], timeout=15)
    if proc.returncode != 0:
        return False, _output(proc) or "could not enable NTP"
    proc = run(["systemctl", "restart", "systemd-timesyncd.service"], timeout=20)
    if proc.returncode != 0:
        return False, _output(proc) or "could not restart timesyncd"
    return True, "NTP sync requested"


def set_time(text: str) -> tuple[bool, str]:
    try:
        when = datetime.strptime(text.strip(), "%Y-%m-%d %H:%M")
    except ValueError:
        return False, "use YYYY-MM-DD HH:MM"
    run(["timedatectl", "set-ntp", "false"], timeout=10)
    proc = run(["timedatectl", "set-time", when.strftime("%Y-%m-%d %H:%M:%S")], timeout=15)
    return proc.returncode == 0, _output(proc) or "system time set"


def services_report() -> str:
    lines = []
    proc = run(["systemctl", "is-system-running"], timeout=5)
    lines.append(f"System state: {proc.stdout.strip() or 'unknown'}")
    for unit in (
        "lcdhat-menu.service",
        "NetworkManager.service",
        "lldpd.service",
        "ssh.service",
        "ssh.socket",
        "systemd-timesyncd.service",
        "avahi-daemon.service",
    ):
        active = run(["systemctl", "is-active", unit], timeout=5).stdout.strip() or "unknown"
        enabled = run(["systemctl", "is-enabled", unit], timeout=5).stdout.strip() or "unknown"
        lines.append(f"{unit}: {active}, {enabled}")
    return "\n".join(lines)


def restart_network() -> tuple[bool, str]:
    proc = run(["systemctl", "restart", "NetworkManager.service"], timeout=30)
    return proc.returncode == 0, _output(proc) or "NetworkManager restarted"


def version() -> str:
    try:
        return VERSION_FILE.read_text(encoding="utf-8").strip() or "unknown"
    except OSError:
        return "unknown"


def latest_commit() -> tuple[bool, dict]:
    request = urllib.request.Request(
        f"https://api.github.com/repos/{REPO}/commits/main",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "lcdhat-menu"},
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            data = json.loads(response.read().decode("utf-8"))
    except Exception as exc:  # network, TLS, JSON, rate limit
        return False, {"error": str(exc)}
    return True, {
        "sha": str(data.get("sha", "")),
        "date": str(data.get("commit", {}).get("committer", {}).get("date", "")),
        "message": str(data.get("commit", {}).get("message", "")).splitlines()[0],
    }


def check_update() -> tuple[bool, str]:
    ok, latest = latest_commit()
    if not ok:
        return False, f"Could not reach GitHub:\n{latest.get('error', 'unknown error')}"
    current = version()
    sha = latest["sha"]
    available = current != "unknown" and not sha.startswith(current)
    lines = [
        f"Current: {current}",
        f"Latest: {sha[:12]}  {latest['date']}",
        latest["message"],
        "",
        "Update available." if available else (
            "Already on the latest commit." if current != "unknown"
            else "Current version unknown; update will install main."
        ),
    ]
    return True, "\n".join(lines)


def _install_from_dir(source: Path) -> None:
    files = sorted(source.glob("*.py")) + [source / "README.md"]
    for path in files:
        if path.suffix == ".py":
            py_compile.compile(str(path), doraise=True)
        if path.exists():
            target = PACKAGE_DIR / path.name
            shutil.copyfile(path, target)
            target.chmod(0o644)
    cache = PACKAGE_DIR / "__pycache__"
    if cache.exists():
        shutil.rmtree(cache, ignore_errors=True)


def update_menu() -> tuple[bool, str]:
    ok, latest = latest_commit()
    if not ok:
        return False, f"Could not reach GitHub: {latest.get('error', 'unknown error')}"
    with tempfile.TemporaryDirectory(prefix="lcdhat-update-") as tmp:
        archive = Path(tmp) / "main.tar.gz"
        try:
            request = urllib.request.Request(TARBALL_URL, headers={"User-Agent": "lcdhat-menu"})
            with urllib.request.urlopen(request, timeout=60) as response:
                with archive.open("wb") as target:
                    shutil.copyfileobj(response, target)
        except Exception as exc:
            return False, f"Download failed: {exc}"
        try:
            with tarfile.open(archive, "r:gz") as tf:
                members = [m for m in tf.getmembers() if m.name.startswith(PACKAGE_PREFIX)]
                tf.extractall(tmp, members=members, filter="data")
        except Exception as exc:
            return False, f"Extract failed: {exc}"
        source = Path(tmp) / PACKAGE_PREFIX.rstrip("/")
        if not source.is_dir():
            return False, "The downloaded package was not found."
        backup = BACKUP_DIR / datetime.now().strftime("%Y%m%d-%H%M%S")
        try:
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(PACKAGE_DIR, backup, ignore=shutil.ignore_patterns("__pycache__"))
            _install_from_dir(source)
            VERSION_FILE.write_text(latest["sha"] + "\n", encoding="utf-8")
        except Exception as exc:
            return False, f"Install failed: {exc}"
    run(["systemctl", "restart", "--no-block", "lcdhat-menu.service"], timeout=15)
    return True, f"Updated to {latest['sha'][:12]}; restarting the menu."
