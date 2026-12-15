import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "stage2" / "05-lcdhat" / "files"))

from lcdhat import battery


class FakeBus:
    def __init__(self, values):
        self.values = values

    def read_byte_data(self, address, register):
        try:
            return self.values[(address, register)]
        except KeyError as exc:
            raise OSError("no device") from exc

    def close(self):
        pass


class BatteryTests(unittest.TestCase):
    def test_curves(self):
        self.assertEqual(battery.voltage_to_percent(4.2, battery.PISUGAR2_CURVE), 100)
        self.assertEqual(battery.voltage_to_percent(4.00, battery.PISUGAR2_CURVE), 80)
        self.assertEqual(battery.voltage_to_percent(3.0, battery.PISUGAR2_CURVE), 0)
        self.assertEqual(battery.voltage_to_percent(3.58, battery.PISUGAR3_CURVE), 49)

    def test_pisugar3_voltage(self):
        raw = int((3.94 * 1000 - 2600) / 0.26855)
        self.assertAlmostEqual(
            battery.decode_pisugar3_voltage(raw & 0xFF, raw >> 8), 3.94, places=2
        )
        self.assertIsNone(battery.decode_pisugar3_voltage(0, 0))

    def test_pisugar2_voltage(self):
        raw = int((3.9 * 1000 - 2600) / 0.26855)
        self.assertAlmostEqual(
            battery.decode_pisugar2_voltage(raw & 0xFF, raw >> 8), 3.9, places=2
        )

    def test_probe_pisugar3(self):
        raw = int((3.95 * 1000 - 2600) / 0.26855)
        bus = FakeBus({
            (0x57, 0xD0): raw & 0xFF,
            (0x57, 0xD1): raw >> 8,
            (0x57, 0x2A): 77,
            (0x57, 0xDD): 0x1F,
        })
        info = battery.BatteryReader()._probe(bus)
        self.assertEqual(info.model, "PiSugar 3")
        self.assertEqual(info.percent, 77)
        self.assertTrue(info.plugged)

    def test_probe_pisugar2(self):
        raw = int((3.9 * 1000 - 2600) / 0.26855)
        bus = FakeBus({
            (0x75, 0xA2): raw & 0xFF,
            (0x75, 0xA3): raw >> 8,
            (0x75, 0x55): 0x10,
        })
        info = battery.BatteryReader()._probe(bus)
        self.assertEqual(info.model, "PiSugar 2")
        self.assertAlmostEqual(info.voltage, 3.9, places=2)
        self.assertTrue(info.plugged)

    def test_sysfs_battery(self):
        with tempfile.TemporaryDirectory() as td:
            ps = Path(td) / "power_supply" / "BAT0"
            ps.mkdir(parents=True)
            (ps / "capacity").write_text("64\n")
            (ps / "status").write_text("Charging\n")
            (ps / "voltage_now").write_text("3950000\n")
            with mock.patch.object(battery, "POWER_SUPPLY", Path(td) / "power_supply"):
                info = battery.BatteryReader()._read_sysfs()
            self.assertEqual(info.percent, 64)
            self.assertTrue(info.plugged)
            self.assertAlmostEqual(info.voltage, 3.95)


if __name__ == "__main__":
    unittest.main()
