# Advanced FreeCAD Parametric Recipes (`cad_helpers` + `Part`)

Supplement to `SKILL.md`. All standard primitives (`rounded_box`, `bottle_pocket`, `rounded_pocket`, `counterbore_hole`, `hex_nut_trap`, `teardrop_hole`, `safe_chamfer`, `safe_fillet`, `cut_all`, `fuse_all`, `mesh_to_solid`, `split_with_pins`, `emboss_text`, `export_and_verify`) are ready to import from `cad_helpers.py`.

## 1. Multi-Tier / Stepped Organizer
```python
import sys
sys.path.insert(0, r"<SKILL_DIR>/scripts")
from cad_helpers import (
    Part, Vector, rounded_box, bottle_pocket, bottom_edges, safe_chamfer, cut_all, export_and_verify
)

def build_stepped_holder(length=150.0, tier_depth=32.0, h_front=30.0, h_back=56.0, r=4.0, floor=3.5):
    # Overlap front tier by +r into back tier so outer vertical corner fillets join seamlessly
    front = rounded_box(length, tier_depth + r, h_front, r=r, x0=0, y0=0, z0=0)
    back = rounded_box(length, tier_depth, h_back, r=r, x0=0, y0=tier_depth, z0=0)
    body = front.fuse(back).removeSplitter()
    body = safe_chamfer(body, 0.8, bottom_edges(body))

    pockets = []
    for i in range(4):
        cx = (i + 0.5) * (length / 4.0)
        pockets.append(bottle_pocket(cx, tier_depth * 0.5, floor, h_front, diameter=22.0, lead_in=1.2))
        pockets.append(bottle_pocket(cx, tier_depth * 1.5, floor, h_back, diameter=25.0, lead_in=1.2))

    return cut_all(body, pockets)
```

## 2. Hollow Box / Enclosure With Lid Lip (Zero-Support Print Orientation)
```python
def build_box_and_lid(L=100.0, W=70.0, H_box=35.0, wall=2.4, r=5.0, fit_gap=0.20):
    box = rounded_box(L, W, H_box, r=r)
    box = safe_chamfer(box, 0.8, bottom_edges(box))
    cav = rounded_box(L - 2 * wall, W - 2 * wall, H_box, r=max(r - wall, 0.5), x0=wall, y0=wall, z0=wall)
    box = box.cut(cav)

    # Lid printed upside-down on Z=0 (flat top on bed, inner lip pointing +Z -> zero supports!)
    lid_top = rounded_box(L, W, wall, r=r, x0=0, y0=W + 12.0, z0=0)
    lid_top = safe_chamfer(lid_top, 0.8, bottom_edges(lid_top))
    lip_w = 1.6
    lip_offset = wall + fit_gap
    lip_outer = rounded_box(
        L - 2 * lip_offset, W - 2 * lip_offset, 4.0,
        r=max(r - lip_offset, 0.5), x0=lip_offset, y0=W + 12.0 + lip_offset, z0=wall
    )
    lip_inner = rounded_box(
        L - 2 * (lip_offset + lip_w), W - 2 * (lip_offset + lip_w), 5.0,
        r=max(r - lip_offset - lip_w, 0.3),
        x0=lip_offset + lip_w, y0=W + 12.0 + lip_offset + lip_w, z0=wall
    )
    lid = lid_top.fuse(lip_outer.cut(lip_inner))
    return Part.makeCompound([box.removeSplitter(), lid.removeSplitter()])
```

## 3. Debossing / Embossing Text on Top or Front Vertical Face
```python
from cad_helpers import emboss_text, Vector

# A) Top horizontal face deboss (Z = top_z - 0.6 .. top_z + 0.2):
txt = emboss_text("ORGANIZER", height_mm=8.0, depth_mm=0.8)  # Auto-finds Windows/macOS/Linux bold font
tbb = txt.BoundBox
txt.translate(Vector(cx - tbb.Center.x, cy - tbb.Center.y, top_z - 0.6))
body = body.cut(txt)

# B) Front vertical face (-Y face at Y = 0) deboss by 0.6 mm into +Y:
txt_v = emboss_text("FRONT", height_mm=7.5, depth_mm=0.8)
txt_v.rotate(Vector(0, 0, 0), Vector(1, 0, 0), 90.0)
vbb = txt_v.BoundBox
txt_v.translate(Vector(cx - vbb.Center.x, 0.6 - vbb.YMax, cz - vbb.Center.z))
body = body.cut(txt_v)
```

## 4. Gridfinity Base Profile Rules (42 mm Pitch)
- Grid pitch: `42.0 × 42.0 mm` per unit; actual bin outer XY dimensions: `(42 * nx - 0.5) × (42 * ny - 0.5) mm` (`0.25 mm` per-side clearance), outer corner radius `3.75 mm` (`7.5 mm` diameter).
- Standard stepped base foot height: `4.75 mm` (`0.8 mm` bottom 45° chamfer → `1.8 mm` vertical wall → `2.15 mm` upper 45° chamfer). Height unit `1U = 7.0 mm` (+ `4.4 mm` stacking lip).

## 5. Custom B-Rep Surgery on an Existing Mesh (`.stl` / `.3mf`)
```python
import Mesh
from cad_helpers import mesh_to_solid, counterbore_hole, export_and_verify

mesh = Mesh.Mesh("original.stl")
solid = mesh_to_solid(mesh, tol=0.1)  # Repairs, preserves multi-shell components & verifies volume!
hole = counterbore_hole(cx=25.0, cy=25.0, z_bottom=0.0, z_top=12.0, shaft_d=3.4, head_d=6.0, head_depth=3.2)
edited = solid.cut(hole)
export_and_verify(edited, out_dir="out", stem="original_m3_edited")
```
