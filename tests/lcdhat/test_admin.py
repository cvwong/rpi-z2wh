import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "stage2" / "05-lcdhat" / "files"))

from lcdhat import admin


def cp(stdout="", returncode=0, stderr=""):
    return subprocess.CompletedProcess(["cmd"], returncode, stdout, stderr)


class AdminTests(unittest.TestCase):
    def test_ssh_status(self):
        def fake(args, timeout=15.0):
            if args[1] == "is-active":
                return cp("active" if args[2] == "ssh.service" else "inactive")
            if args[1] == "is-enabled":
                return cp("enabled" if args[2] == "ssh.service" else "disabled")
            return cp()

        with mock.patch.object(admin, "run", side_effect=fake):
            status = admin.ssh_status()
        self.assertTrue(status["active"])
        self.assertTrue(status["enabled"])
        self.assertFalse(status["socket_active"])

    def test_enable_ssh(self):
        calls = []

        def fake(args, timeout=15.0):
            calls.append(args)
            return cp()

        with mock.patch.object(admin, "run", side_effect=fake):
            ok, _ = admin.set_ssh(True)
        self.assertTrue(ok)
        self.assertIn(["systemctl", "enable", "--now", "ssh.service"], calls)

    def test_set_time_rejects_bad_format(self):
        with mock.patch.object(admin, "run") as run:
            ok, message = admin.set_time("15/12/2026 19:00")
        self.assertFalse(ok)
        self.assertIn("YYYY-MM-DD", message)
        run.assert_not_called()

    def test_set_time_uses_expected_command(self):
        calls = []

        def fake(args, timeout=15.0):
            calls.append(args)
            return cp()

        with mock.patch.object(admin, "run", side_effect=fake):
            ok, _ = admin.set_time("2026-12-15 19:00")
        self.assertTrue(ok)
        self.assertIn(
            ["timedatectl", "set-time", "2026-12-15 19:00:00"], calls
        )
        self.assertIn(["timedatectl", "set-ntp", "false"], calls)

    def test_timezone_validation(self):
        with mock.patch.object(admin, "run") as run:
            ok, _ = admin.set_timezone("../etc/passwd")
        self.assertFalse(ok)
        run.assert_not_called()

    def test_timezone_list(self):
        with mock.patch.object(
            admin, "run", return_value=cp("UTC\nAsia/Kuala_Lumpur\n")
        ):
            self.assertEqual(admin.timezone_list(), ["UTC", "Asia/Kuala_Lumpur"])

    def test_check_update_compares_version(self):
        latest = {"sha": "abcdef1234567890", "date": "2026-12-15T19:00:00Z", "message": "Test"}
        with mock.patch.object(admin, "latest_commit", return_value=(True, latest)), \
                mock.patch.object(admin, "version", return_value="abcdef1"):
            ok, message = admin.check_update()
        self.assertTrue(ok)
        self.assertIn("Already on the latest commit", message)

    def test_check_update_network_error(self):
        with mock.patch.object(
            admin, "latest_commit", return_value=(False, {"error": "no route"})
        ):
            ok, message = admin.check_update()
        self.assertFalse(ok)
        self.assertIn("no route", message)


if __name__ == "__main__":
    unittest.main()
