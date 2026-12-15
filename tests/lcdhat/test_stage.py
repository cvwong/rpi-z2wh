import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STAGE = ROOT / "stage2" / "05-lcdhat"


class StageTests(unittest.TestCase):
    def read(self, path):
        return Path(path).read_text(encoding="utf-8")

    def test_legacy_cardputerzero_stages_are_skipped(self):
        self.assertTrue((ROOT / "stage2" / "05-cardputerzero" / "SKIP").exists())
        self.assertTrue((ROOT / "stage2" / "06-cpz-features" / "SKIP").exists())

    def test_build_config_is_a_menu_image(self):
        cfg = self.read(ROOT / "config.pizero-lcdhat")
        self.assertIn("STAGE_LIST=\"stage0 stage1 stage2\"", cfg)
        self.assertIn("ENABLE_SSH=0", cfg)
        self.assertIn("DISABLE_FIRST_BOOT_USER_RENAME=1", cfg)
        self.assertIn("WPA_COUNTRY='MY'", cfg)
        self.assertIn("IMG_NAME='pizero2w-lcdhat'", cfg)

    def test_overlay_and_pins(self):
        script = self.read(STAGE / "01-run.sh")
        self.assertIn(
            "dtoverlay=lcdhat-st7735r,rotate=180",
            script,
        )
        self.assertIn("lcdhat-st7735r.dtbo", script)
        self.assertIn("dtparam=spi=on", script)
        self.assertIn("dtparam=i2c_arm=on", script)
        self.assertIn("systemctl mask getty@tty1.service", script)

    def test_packages(self):
        packages = self.read(STAGE / "00-packages")
        for name in (
            "python3-pil",
            "fonts-dejavu-core",
            "python3-gpiozero",
            "python3-rpi-lgpio",
            "python3-smbus2",
            "lldpd",
            "netcat-openbsd",
            "traceroute",
            "avahi-daemon",
            "libnss-mdns",
            "firmware-misc-nonfree",
        ):
            self.assertIn(name, packages)

    def test_service_is_enabled_and_not_a_getty(self):
        script = self.read(STAGE / "02-run.sh")
        self.assertIn("systemctl enable lcdhat-menu.service", script)
        self.assertIn("systemctl mask getty@tty1.service", script)
        self.assertIn("lcdhat/VERSION", script)

    def test_service_unit(self):
        unit = self.read(STAGE / "files" / "lcdhat-menu.service")
        self.assertIn("ExecStart=/usr/local/bin/lcdhat-menu", unit)
        self.assertIn("Restart=always", unit)
        self.assertIn("WantedBy=multi-user.target", unit)
        self.assertIn("Conflicts=getty@tty1.service", unit)

    def test_menu_is_not_installed_by_the_old_feature_stage(self):
        self.assertFalse((STAGE / "files" / "cz-firstboot").exists())


if __name__ == "__main__":
    unittest.main()
