#!/usr/bin/env python3
"""Make the HUB-adapted PiSugar 3 + 1.44in LCD HAT case parts.

Requires: cadquery, trimesh, manifold3d (pip install cadquery trimesh manifold3d).
Run from the 3d directory.
"""
import cadquery as cq
import shutil
import trimesh
from pathlib import Path

ref = Path("references")
out = Path("stl")
out.mkdir(exist_ok=True)


def cut_mesh(src, name, extents, center):
    mesh = trimesh.load(str(ref / src))
    box = trimesh.creation.box(extents=extents)
    box.apply_translation(center)
    result = trimesh.boolean.difference([mesh, box], engine="manifold")
    result.export(str(out / name))
    print(name, "watertight", result.is_watertight)


# Lower shell: open the front wall for the HUB's 3 USB-A + RJ45 cluster.
cut_mesh("pisugar3_shell_xl.STL", "pisugar3_shell_xl_hubcut.stl",
         [59.0, 5.7, 6.0], [37.5, 28.15, 34.0])

# Cap: remove the 2 mm front top strip so the ports and RJ45 latch are reachable.
# Coordinates are the cap STL's local coordinates.
cut_mesh("1.44lcd_cap.STL", "1.44lcd_cap_hubcut.stl",
         [59.0, 3.0, 4.5], [37.89, 10.0, 80.78])

# 8.1 mm perimeter riser; front opened for the HUB ports.
riser = (
    cq.Workplane("XY").box(75, 36, 8.1).translate((37.5, 4.05, 18))
    .cut(cq.Workplane("XY").box(68.0, 8.1, 18.5).translate((37.5, 4.05, 18)))
    .cut(cq.Workplane("XY").box(59.0, 8.1, 5.0).translate((37.5, 4.05, 33.5)))
)
cq.exporters.export(riser, str(out / "hub_riser_8.1mm.stl"),
                    tolerance=0.05, angularTolerance=0.1)

# 1.5 mm ring adapter: fills the gap between the base rim and the raised cap boss.
adapter = (
    cq.Workplane("XY").box(68.0, 1.5, 18.5).translate((37.5, 0.75, 18))
    .cut(cq.Workplane("XY").box(67.5, 1.5, 18.0).translate((37.5, 0.75, 18)))
)
cq.exporters.export(adapter, str(out / "cap_boss_adapter_1.5mm.stl"),
                    tolerance=0.05, angularTolerance=0.1)

shutil.copyfile(ref / "1.44lcd_button_stick.STL",
                out / "1.44lcd_button_stick.stl")
print("done")
