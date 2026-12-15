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


if __name__ == "__main__":
    unittest.main()
