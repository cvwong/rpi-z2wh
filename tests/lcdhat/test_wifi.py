import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "stage2" / "05-lcdhat" / "files"))

from lcdhat import wifi


def cp(stdout="", returncode=0, stderr=""):
    return subprocess.CompletedProcess(["nmcli"], returncode, stdout, stderr)


class WifiTests(unittest.TestCase):
    def test_parse_terse(self):
        self.assertEqual(wifi.parse_terse(r"a\:b:c"), ["a:b", "c"])
        self.assertEqual(wifi.parse_terse("a:b"), ["a", "b"])
        self.assertEqual(wifi.parse_terse(r"a\\b:c"), ["a\\b", "c"])

    def test_network_flags(self):
        self.assertTrue(wifi.Network("x", 50, "WPA2").secure)
        self.assertFalse(wifi.Network("x", 50, "--").secure)
        self.assertTrue(wifi.Network("x", 50, "WPA2 802.1X").enterprise)

    def test_scan_deduplicates_and_sorts(self):
        manager = wifi.WifiManager()
        manager.interface = lambda: "wlan0"
        output = (
            "Home:40:WPA2\n"
            "Home:80:WPA2\n"
            "Open:90:--\n"
            ":50:WPA2\n"
            "Work:60:WPA2 802.1X\n"
        )
        with mock.patch.object(wifi, "run", return_value=cp(output)):
            ok, networks, err = manager.scan()
        self.assertTrue(ok)
        self.assertEqual(err, "")
        self.assertEqual([n.ssid for n in networks], ["Open", "Home", "Work"])
        self.assertEqual(networks[1].signal, 80)
        self.assertTrue(networks[2].enterprise)

    def test_scan_command_uses_iface(self):
        manager = wifi.WifiManager()
        manager.interface = lambda: "wlan0"
        seen = {}

        def fake_run(args, timeout=20.0):
            seen["args"] = args
            return cp("Home:50:WPA2\n")

        with mock.patch.object(wifi, "run", side_effect=fake_run):
            manager.scan()
        self.assertIn("wlan0", seen["args"])
        self.assertIn("--rescan", seen["args"])
        self.assertIn("yes", seen["args"])

    def test_connect_open(self):
        manager = wifi.WifiManager()
        manager.interface = lambda: "wlan0"
        calls = []

        def fake_run(args, timeout=20.0):
            calls.append(args)
            return cp()

        with mock.patch.object(wifi, "run", side_effect=fake_run):
            ok, msg = manager.connect("Cafe", "", "--")
        self.assertTrue(ok)
        add = [c for c in calls if c[:3] == ["connection", "add", "type"]][0]
        self.assertIn("Cafe", add)
        self.assertIn("Cafe (wlan0)", add)
        self.assertNotIn("wifi-sec.psk", add)
        self.assertFalse(any("wifi-sec.key-mgmt" in c for c in calls))

    def test_connect_wpa3_falls_back(self):
        manager = wifi.WifiManager()
        manager.interface = lambda: "wlan0"
        calls = []

        def fake_run(args, timeout=20.0):
            calls.append(args)
            if args[:2] == ["connection", "add"] and "sae" in args:
                return cp("sae failed", 1)
            return cp()

        with mock.patch.object(wifi, "run", side_effect=fake_run):
            ok, _ = manager.connect("Home", "password", "WPA2 WPA3")
        self.assertTrue(ok)
        adds = [c for c in calls if c[:2] == ["connection", "add"]]
        self.assertTrue(any("sae" in c for c in adds))
        self.assertTrue(any("wpa-psk" in c for c in adds))

    def test_connect_validation(self):
        manager = wifi.WifiManager()
        manager.interface = lambda: "wlan0"
        self.assertFalse(manager.connect("Home", "short", "WPA2")[0])
        self.assertFalse(manager.connect("Home", "x" * 64, "WPA2")[0])
        self.assertFalse(manager.connect("Home", "password", "WPA2 802.1X")[0])
        self.assertFalse(manager.connect("", "password", "WPA2")[0])

    def test_connect_hidden_sets_flag(self):
        manager = wifi.WifiManager()
        manager.interface = lambda: "wlan0"
        calls = []

        def fake_run(args, timeout=20.0):
            calls.append(args)
            return cp()

        with mock.patch.object(wifi, "run", side_effect=fake_run):
            ok, _ = manager.connect("Hidden", "password", "", hidden=True)
        self.assertTrue(ok)
        add = [c for c in calls if c[:3] == ["connection", "add", "type"]][0]
        self.assertIn("wifi.hidden", add)

    def test_connection_name(self):
        manager = wifi.WifiManager()
        manager.interface = lambda: "wlan0"
        with mock.patch.object(wifi, "run", return_value=cp("Home:wlan0\n")):
            self.assertEqual(manager.connection_name(), "Home")

    def test_ipv4_mode(self):
        manager = wifi.WifiManager()
        with mock.patch.object(wifi, "run", return_value=cp("auto\n")):
            self.assertEqual(manager.ipv4_mode("Home"), "auto")

    def test_set_ipv4_manual(self):
        manager = wifi.WifiManager()
        calls = []

        def fake(args, timeout=20.0):
            calls.append(args)
            return cp()

        with mock.patch.object(wifi, "run", side_effect=fake):
            ok, _ = manager.set_ipv4(
                "Home", "manual", "192.168.1.50/24", "192.168.1.1", "1.1.1.1"
            )
        self.assertTrue(ok)
        modify = calls[0]
        self.assertIn("manual", modify)
        self.assertIn("192.168.1.50/24", modify)
        self.assertIn("192.168.1.1", modify)
        self.assertIn("1.1.1.1", modify)
        self.assertEqual(calls[1][:5], ["-w", "45", "connection", "up", "id"])

    def test_set_ipv4_rejects_empty_static(self):
        manager = wifi.WifiManager()
        self.assertFalse(manager.set_ipv4("Home", "manual")[0])

    def test_connection_details(self):
        manager = wifi.WifiManager()
        manager.interface = lambda: "wlan0"

        def fake(args, timeout=20.0):
            if any("GENERAL.CONNECTION" in arg for arg in args):
                return cp(
                    "GENERAL.CONNECTION:Home\n"
                    "GENERAL.STATE:100 (connected)\n"
                    "GENERAL.HWADDR:AA:BB:CC:DD:EE:FF\n"
                    "IP4.ADDRESS[1]:192.168.1.50/24\n"
                    "IP4.GATEWAY:192.168.1.1\n"
                    "IP4.DNS[1]:1.1.1.1\n"
                )
            if args[:2] == ["-g", "ipv4.method"]:
                return cp("auto\n")
            if "wifi" in args and "list" in args:
                return cp("*:Home:80:WPA2:2412 MHz:6\n")
            return cp("")

        with mock.patch.object(wifi, "run", side_effect=fake):
            ok, text = manager.connection_details()
        self.assertTrue(ok)
        self.assertIn("IPv4: 192.168.1.50/24", text)
        self.assertIn("Signal: 80%", text)
        self.assertIn("Band/channel: 2.4GHz / 6", text)

    def test_devices_marks_usb_and_driver(self):
        manager = wifi.WifiManager()
        out = "wlan0:wifi:connected:home\nwlan1:wifi:disconnected:\n"
        with mock.patch.object(wifi, "run", return_value=cp(out)), \
                mock.patch.object(manager, "_is_usb",
                                  side_effect=lambda name: name == "wlan1"), \
                mock.patch.object(manager, "_driver",
                                  side_effect=lambda name: "rtw88_8822bu"
                                  if name == "wlan1" else "brcmfmac"):
            devices = manager.devices()
        self.assertEqual([device.name for device in devices], ["wlan0", "wlan1"])
        self.assertFalse(devices[0].usb)
        self.assertTrue(devices[1].usb)
        self.assertEqual(devices[1].driver, "rtw88_8822bu")
        self.assertEqual(devices[1].label, "USB (wlan1)")
        self.assertTrue(devices[0].connected)
        self.assertFalse(devices[1].connected)

    def test_auto_prefers_usb_even_when_builtin_connected(self):
        manager = wifi.WifiManager()
        devices = [
            wifi.WifiDevice("wlan0", "connected", "home", usb=False),
            wifi.WifiDevice("wlan1", "disconnected", "", usb=True),
        ]
        with mock.patch.object(manager, "devices", return_value=devices):
            self.assertEqual(manager.interface(), "wlan1")
        manager.set_preferred("wlan0")
        with mock.patch.object(manager, "devices", return_value=devices):
            self.assertEqual(manager.interface(), "wlan0")
        manager.set_preferred("auto")
        with mock.patch.object(manager, "devices", return_value=devices):
            self.assertEqual(manager.interface(), "wlan1")

    def test_usb_sysfs_path_with_usbN(self):
        manager = wifi.WifiManager()

        class FakePath:
            def __init__(self, _path):
                self.parts = ("/", "sys", "devices", "usb1", "1-1", "1-1.3")

            def resolve(self):
                return self

        with mock.patch.object(wifi, "Path", FakePath):
            self.assertTrue(manager._is_usb("wlan1"))

    def test_snapshot_follows_selected_usb(self):
        manager = wifi.WifiManager()
        devices = [
            wifi.WifiDevice("wlan0", "connected", "home", usb=False),
            wifi.WifiDevice("wlan1", "disconnected", "", usb=True),
        ]

        def fake(args, timeout=20.0):
            if args[:2] == ["radio", "wifi"]:
                return cp("enabled\n")
            if args[:3] == ["-t", "-f", "DEVICE,TYPE,STATE"]:
                return cp("eth0:ethernet:connected\n")
            return cp("")

        with mock.patch.object(manager, "devices", return_value=devices), \
                mock.patch.object(wifi, "run", side_effect=fake):
            snap = manager.snapshot()
        self.assertTrue(snap["wifi_present"])
        self.assertFalse(snap["wifi_connected"])
        self.assertEqual(snap["wifi_interface"], "wlan1")

    def test_forget_deletes_connection_name(self):
        manager = wifi.WifiManager()
        seen = {}

        def fake(args, timeout=20.0):
            seen["args"] = args
            return cp()

        with mock.patch.object(wifi, "run", side_effect=fake):
            manager.forget("Cafe (wlan0)")
        self.assertEqual(seen["args"], ["connection", "delete", "id", "Cafe (wlan0)"])


if __name__ == "__main__":
    unittest.main()
