# 3D-printable case: Pi Zero 2W + PiSugar 3 + Ethernet/USB HUB HAT + 1.44" LCD HAT

This case is a stack-specific adaptation of PiSugar's official models:

- `references/pisugar3_shell_xl.*` — PiSugar 3 (1200 mAh) lower shell.
- `references/1.44lcd_cap.STL` — official 1.44" LCD HAT cap (joystick on the **right**, keys on the left, matching the running device).
- `references/1.44lcd_button_stick.STL` — official key-button extensions.
- `references/1.44inch_LCD_HAT` geometry was used to confirm the screen/joystick/key positions (joystick at x ≈ +25.4 mm, keys at x ≈ −24.8 mm, screen active area 25.5 × 26.5 mm).

The PiSugar 3 case fits the PiSugar 3 + Pi Zero. This adaptation adds the
Ethernet/USB HUB HAT between the Pi Zero and the LCD HAT.

## Files

| File | Purpose |
| --- | --- |
| `stl/pisugar3_shell_xl_hubcut.stl` | Official lower shell; the front wall is opened for the HUB's 3 USB-A + RJ45 ports. |
| `stl/hub_riser_8.1mm.stl` | 8.1 mm tall perimeter riser for the HUB layer; front is opened for the ports. |
| `stl/cap_boss_adapter_1.5mm.stl` | 1.5 mm ring adapter between the base rim and the raised cap boss. |
| `stl/1.44lcd_cap_hubcut.stl` | Official 1.44" LCD cap; the front 2 mm top strip is removed so the HUB ports/RJ45 latch are accessible. |
| `stl/1.44lcd_button_stick.stl` | Official button extensions for the three keys. |
| `build_case.py` | Reproducible CadQuery/trimesh script that creates the cuts/riser/adapter from the references. |

## Stack and dimensions used

From bottom to top:

1. PiSugar 3 battery (10 mm cell) + PiSugar 3 board — under the Pi.
2. Pi Zero 2W (65 × 30 mm; mounting holes 58 × 23 mm, 2.75 mm holes).
3. Waveshare Ethernet/USB HUB HAT (65 × 30 mm) — HUB board top is about 25.3 mm above the case bottom; HUB port tops about 38.8 mm.
4. Waveshare 1.44" LCD HAT (65 × 30.2 mm) — board top about 35.4 mm.
5. Cap — top surface about 41.1 mm; riser is 31.0 → 39.1 mm, cap sits at 32.5 → 41.1 mm.

The HUB is 10.1 mm taller than the direct LCD-HAT stack, which is why the
riser is 8.1 mm and the adapter is 1.5 mm. These heights assume the standard
8.5 mm 40-pin female headers and the official PiSugar 3 case stack.

## Orientation

- Joystick: right of the screen (matches the official 1.44" cap and the current
  image orientation with `rotate=270`).
- Ethernet/USB ports: front long edge, opposite the 40-pin header.
- PiSugar 3 USB-C/power button: the original openings in the official lower
  shell are retained.
- The 40-pin stack is at the back long edge.

## Print / assembly

- Material: PLA or PETG. Layer height 0.2 mm, 3–4 perimeters; supports as
  needed for the official base/cap overhangs.
- Print the base and cap in the orientation supplied. The riser/adapter are
  already in their own print coordinates (height along Y in the STL).
- Stack the PiSugar 3 + Pi Zero + HUB + LCD HAT, place the base under the
  PiSugar, fit the 1.5 mm adapter and the 8.1 mm riser, then the cap.
- Use the four long M2.5 screws through the LCD HAT/40-pin stack/Pi into the
  PiSugar 3 screw nuts (measure the stack; about 35 mm). The official button
  stick goes under the three key holes.
- The cap's front top strip is intentionally absent for the HUB port/RJ45
  latch clearance. The HUB's 3 USB-A + RJ45 port cluster faces the front
  opening.

## Caveats

- **First revision; not test-printed.** It uses published dimensions and
  PiSugar's official models, not measurements of the particular board stack.
  Check the actual HUB board height, 40-pin header height and HUB-to-Pi
  micro-USB link before committing to a long print.
- The 59 mm × 5.7 mm base opening and the cap front notch cover the
  RJ45 + 3 USB cluster; trim if your HUB revision has different port spacing.
- The HUB's micro-USB data connection to the Pi Zero and the 40-pin stacking
  header must fit in the 31–41 mm layer; route the link before closing.
- The 1.5 mm adapter/riser are separate parts; glue or clamp them as needed.
- The official base's PiSugar 3 USB-C and button openings are retained; the
  Pi's SD card opening is the official base's.

## License and credit

The PiSugar 3 shell and 1.44" LCD cap are from the PiSugar project
(https://github.com/PiSugar/PiSugar and
https://github.com/PiSugar/pisugar-case-pihat-cap), licensed GPL-3.0. See
`references/PiSugar-LICENSE` and `references/pihat-cap-LICENSE`. The modified
files in this directory are released under GPL-3.0 as well. The HUB riser,
adapter and cuts were made for this project.
