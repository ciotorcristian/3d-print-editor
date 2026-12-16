# Advanced FreeCAD Parametric Recipes (`cad_helpers` + `Part`)

Supplement to `SKILL.md`. All standard primitives (`FASTENER_SPECS`, `rounded_box`, `bottle_pocket`, `rounded_pocket`, `counterbore_hole`, `hex_nut_trap`, `teardrop_hole`, `heat_set_boss`, `gridfinity_base`, `gridfinity_bin`, `bottom_edges`, `top_edges`, `vertical_edges`, `safe_chamfer`, `safe_fillet`, `cut_all`, `fuse_all`, `mesh_to_solid`, `split_with_pins`, `emboss_text`, `write_3mf`, `export_and_verify`) are ready to import from `cad_helpers.py`.

## 1. Multi-Tier / Stepped Organizer (With Per-Tier Top Fillets)
```python
import sys
sys.path.insert(0, r"<SKILL_DIR>/scripts")
from cad_helpers import (
    Part, Vector, rounded_box, bottle_pocket, bottom_edges, top_edges,
    safe_chamfer, safe_fillet, cut_all, export_and_verify,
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

    body = cut_all(body, pockets)
    # Optional outer rim softening on both stepped top levels:
    body = safe_fillet(body, 0.6, top_edges(body, z_level=h_front) + top_edges(body, z_level=h_back))
    return body
```

## 2. Electronics Enclosure With Heat-Set Bosses & Lid (`expected_shells=2`)
```python
from cad_helpers import (
    Part, rounded_box, heat_set_boss, teardrop_hole, bottom_edges,
    safe_chamfer, fuse_all, cut_all, export_and_verify,
)

def build_enclosure(L=90.0, W=60.0, H_box=30.0, wall=2.4, r=4.5, fit_gap=0.20):
    box = safe_chamfer(rounded_box(L, W, H_box, r=r), 0.8)
    cav = rounded_box(L - 2 * wall, W - 2 * wall, H_box, r=max(r - wall, 0.5), x0=wall, y0=wall, z0=wall)
    box = box.cut(cav).removeSplitter()

    # Add four M3 brass heat-set insert standoffs on interior floor (Z = wall)
    bosses = [
        heat_set_boss(x, y, z0=wall, height=10.0, size="M3")
        for x in (wall + 5.5, L - wall - 5.5)
        for y in (wall + 5.5, W - wall - 5.5)
    ]
    box = fuse_all([box] + bosses)
    # Support-free horizontal cable gland bore centered on X = L/2 through front wall (Y = wall/2)
    box = cut_all(box, [teardrop_hole(L / 2.0, wall / 2.0, wall + 12.0, diameter=8.0, length=wall + 3.0, axis="y")])

    # Lid printed upside-down on Z=0 (exported as a separate 3MF object via multi-object write_3mf)
    lid_top = safe_chamfer(rounded_box(L, W, wall, r=r, x0=0, y0=W + 12.0, z0=0), 0.8)
    lip_w, lip_off = 1.6, wall + fit_gap
    lip_outer = rounded_box(L - 2 * lip_off, W - 2 * lip_off, 3.6, r=max(r - lip_off, 0.5), x0=lip_off, y0=W + 12.0 + lip_off, z0=wall)
    lip_inner = rounded_box(
        L - 2 * (lip_off + lip_w), W - 2 * (lip_off + lip_w), 4.5,
        r=max(r - lip_off - lip_w, 0.3), x0=lip_off + lip_w, y0=W + 12.0 + lip_off + lip_w, z0=wall,
    )
    lid = lid_top.fuse(lip_outer.cut(lip_inner)).removeSplitter()
    return Part.makeCompound([box, lid])

# Pass expected_shells=2 so export_and_verify writes a 2-object 3MF and suppresses MULTI-SHELL warnings:
# export_and_verify(build_enclosure(), out_dir="out", stem="esp32_enclosure", expected_shells=2)
```

## 3. Gridfinity Storage Bins & Custom Tool Holders (`42 mm` Pitch)
```python
from cad_helpers import gridfinity_bin, gridfinity_base, bottle_pocket, rounded_pocket, cut_all

# A) Ready-to-print subdivided storage bin (supports integer or 0.5 half-grid footprints):
bin_2x3 = gridfinity_bin(2, 3, height_mm=42.0, dividers_x=1, dividers_y=2, stacking_lip=True, magnet_holes=True)

# B) Custom tool holder atop a solid Gridfinity stepped base + solid block:
base_solid = gridfinity_bin(2, 2, height_mm=35.0, floor_z=30.0, stacking_lip=True, magnet_holes=True)
tool_cuts = [
    bottle_pocket(25.0, 41.75, z_bottom=7.0, z_top=35.0, diameter=18.5, lead_in=1.2),
    rounded_pocket(60.0, 41.75, z_bottom=7.0, z_top=35.0, dx=22.0, dy=64.0, r=3.0, lead_in=1.0),
]
custom_holder = cut_all(base_solid, tool_cuts)
```

## 4. Debossing / Embossing Text on Top or Front Vertical Face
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

## 5. Custom B-Rep Surgery on an Existing Mesh (`.stl` / `.3mf`)
```python
import Mesh
from cad_helpers import mesh_to_solid, counterbore_hole, cut_all, export_and_verify

mesh = Mesh.Mesh("original.stl")
solid = mesh_to_solid(mesh, tol=0.1)  # Repairs, preserves multi-shell components & verifies volume!
# Support-free bottom counterbore with 0.4mm (2-layer) sacrificial bridge diaphragm:
hole = counterbore_hole(
    cx=25.0, cy=25.0, z_bottom=0.0, z_top=12.0,
    shaft_d=3.4, head_d=6.0, head_depth=3.2,
    from_top=False, sacrificial_bridge=0.4,
)
edited = cut_all(solid, [hole])
export_and_verify(edited, out_dir="out", stem="original_m3_edited")
```
