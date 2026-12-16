r"""Shared parametric CAD, safe B-Rep fillet/chamfer, Gridfinity & enclosure
hardware primitives, mesh-to-solid, support-free build-plate splitting, multi-object
3MF export, and 1-call export + DFM audit + 6-view preview library for FreeCAD 1.0+.

Import in parametric scripts:
    import sys; sys.path.insert(0, "<SKILL_DIR>/scripts")
    from cad_helpers import (
        FreeCAD, Part, Vector, FASTENER_SPECS, rounded_box, bottle_pocket,
        rounded_pocket, counterbore_hole, hex_nut_trap, teardrop_hole,
        heat_set_boss, gridfinity_base, gridfinity_bin, bottom_edges, top_edges,
        vertical_edges, safe_chamfer, safe_fillet, cut_all, fuse_all,
        split_with_pins, emboss_text, write_3mf, export_and_verify,
    )
"""

import inspect as _py_inspect
import math
import os
import shutil
import sys
import zipfile

import FreeCAD
import Mesh
import MeshPart
import Part

Vector = FreeCAD.Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import inspect_model
import render_preview

DEFAULT_TTF_FONTS = (
    r"C:\Windows\Fonts\arialbd.ttf",
    r"C:\Windows\Fonts\segoeuib.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
)

# Metric fastener & heat-set insert dimensions (mm) for 0.4 mm FDM nozzle
FASTENER_SPECS = {
    "M2": {
        "clear_close": 2.20, "clear": 2.35, "tap": 1.75,
        "insert": 3.20, "insert_voron": 3.20, "boss_od": 6.4,
        "cb_d": 4.3, "cb_h": 2.2, "nut_af": 4.2, "nut_h": 1.8,
    },
    "M2.5": {
        "clear_close": 2.75, "clear": 2.90, "tap": 2.20,
        "insert": 3.50, "insert_voron": 4.00, "boss_od": 7.2,
        "cb_d": 5.0, "cb_h": 2.7, "nut_af": 5.2, "nut_h": 2.2,
    },
    "M3": {
        "clear_close": 3.25, "clear": 3.40, "tap": 2.70,
        "insert": 4.00, "insert_voron": 4.60, "boss_od": 8.0,
        "cb_d": 6.0, "cb_h": 3.2, "nut_af": 5.7, "nut_h": 2.6,
    },
    "M4": {
        "clear_close": 4.30, "clear": 4.50, "tap": 3.60,
        "insert": 5.60, "insert_voron": 5.60, "boss_od": 10.0,
        "cb_d": 7.6, "cb_h": 4.2, "nut_af": 7.2, "nut_h": 3.4,
    },
    "M5": {
        "clear_close": 5.30, "clear": 5.50, "tap": 4.50,
        "insert": 6.40, "insert_voron": 6.40, "boss_od": 11.6,
        "cb_d": 9.2, "cb_h": 5.2, "nut_af": 8.2, "nut_h": 4.2,
    },
    "M6": {
        "clear_close": 6.40, "clear": 6.60, "tap": 5.40,
        "insert": 8.00, "insert_voron": 8.00, "boss_od": 14.0,
        "cb_d": 11.0, "cb_h": 6.2, "nut_af": 10.3, "nut_h": 5.2,
    },
}


# ---------------------------------------------------------------------------
# Edge Selectors & Crash-Proof Fillet / Chamfer
# ---------------------------------------------------------------------------

def vertical_edges(shape, min_len=0.15, tol=1e-4):
    """Select strictly linear vertical edges parallel to Z (rejects vertical circular arcs)."""
    out = []
    for e in shape.Edges:
        if e.Length < min_len or len(e.Vertexes) != 2:
            continue
        ebb = e.BoundBox
        if ebb.XLength >= tol or ebb.YLength >= tol:
            continue
        curve = getattr(e, "Curve", None)
        if curve is not None and not isinstance(curve, (Part.Line, Part.LineSegment)):
            continue
        out.append(e)
    return out


def bottom_edges(shape, z_tol=1e-3, min_len=0.15, z_level=None):
    """Select horizontal edges at ZMin (or an explicit z_level)."""
    target_z = shape.BoundBox.ZMin if z_level is None else float(z_level)
    return [
        e for e in shape.Edges
        if e.Length >= min_len
        and abs(e.BoundBox.ZMin - target_z) < z_tol
        and abs(e.BoundBox.ZMax - target_z) < z_tol
    ]


def top_edges(shape, z_tol=1e-3, min_len=0.15, z_level=None):
    """Select horizontal edges at ZMax (or an explicit z_level for stepped tiers)."""
    target_z = shape.BoundBox.ZMax if z_level is None else float(z_level)
    return [
        e for e in shape.Edges
        if e.Length >= min_len
        and abs(e.BoundBox.ZMin - target_z) < z_tol
        and abs(e.BoundBox.ZMax - target_z) < z_tol
    ]


def safe_chamfer(shape, size, edges=None):
    """Apply chamfer with automatic radius backoff if tight adjacent walls collide."""
    if size <= 0.02:
        return shape
    target_edges = edges if edges is not None else bottom_edges(shape)
    target_edges = [e for e in target_edges if e.Length > 0.15]
    if not target_edges:
        return shape

    for factor in (1.0, 0.75, 0.5):
        s = round(size * factor, 3)
        if s < 0.15:
            break
        try:
            res = shape.makeChamfer(s, target_edges)
            if res.isValid() and res.Volume > 0:
                if factor < 1.0:
                    print(f"  [NOTE] safe_chamfer auto-clamped {size}mm -> {s}mm to fit tight wall geometry.")
                return res
        except Exception:
            continue

    print(f"  [WARN] safe_chamfer({size}mm) skipped on {len(target_edges)} tight edge(s) to preserve valid B-Rep.")
    return shape


def safe_fillet(shape, radius, edges=None):
    """Apply fillet with automatic radius backoff if tight adjacent walls collide."""
    if radius <= 0.02:
        return shape
    target_edges = edges if edges is not None else top_edges(shape)
    target_edges = [e for e in target_edges if e.Length > 0.15]
    if not target_edges:
        return shape

    for factor in (1.0, 0.75, 0.5):
        r = round(radius * factor, 3)
        if r < 0.15:
            break
        try:
            res = shape.makeFillet(r, target_edges)
            if res.isValid() and res.Volume > 0:
                if factor < 1.0:
                    print(f"  [NOTE] safe_fillet auto-clamped {radius}mm -> {r}mm to fit tight wall geometry.")
                return res
        except Exception:
            continue

    print(f"  [WARN] safe_fillet({radius}mm) skipped on {len(target_edges)} tight edge(s) to preserve valid B-Rep.")
    return shape


# ---------------------------------------------------------------------------
# Batch Booleans & Parametric Primitives
# ---------------------------------------------------------------------------

def _bboxes_overlap(b1, b2, tol=1e-3):
    return (
        b1.XMin <= b2.XMax + tol and b1.XMax >= b2.XMin - tol
        and b1.YMin <= b2.YMax + tol and b1.YMax >= b2.YMin - tol
        and b1.ZMin <= b2.ZMax + tol and b1.ZMax >= b2.ZMin - tol
    )


def _flatten_solids(shapes):
    out = []
    for s in shapes:
        if s is None or s.isNull():
            continue
        if s.Solids:
            out.extend(s.Solids)
        else:
            out.append(s)
    return out


def _unwrap_single_solid(shape):
    return shape.Solids[0] if (shape is not None and len(shape.Solids) == 1) else shape


def fuse_all(shapes):
    """Fast batch union of a list of B-Rep shapes/compounds (unwraps single Solid)."""
    items = _flatten_solids(shapes)
    if not items:
        raise ValueError("fuse_all received no valid shapes.")
    if len(items) == 1:
        return _unwrap_single_solid(items[0])
    return _unwrap_single_solid(items[0].fuse(items[1:]).removeSplitter())


def cut_all(body, cutters):
    """Fast, self-intersection-free batch boolean cut (flattens compounds & fuses overlapping cutters)."""
    items = _flatten_solids(cutters)
    if not items:
        return _unwrap_single_solid(body)
    if len(items) == 1:
        return _unwrap_single_solid(body.cut(items[0]).removeSplitter())

    bbs = [c.BoundBox for c in items]
    has_overlap = False
    for i in range(len(bbs)):
        for j in range(i + 1, len(bbs)):
            if _bboxes_overlap(bbs[i], bbs[j]):
                has_overlap = True
                break
        if has_overlap:
            break

    if has_overlap:
        tool = items[0].fuse(items[1:])
        return _unwrap_single_solid(body.cut(tool).removeSplitter())
    return _unwrap_single_solid(body.cut(items).removeSplitter())


def rounded_box(dx, dy, dz, r=0.0, x0=0.0, y0=0.0, z0=0.0, center_xy=False):
    if center_xy:
        x0 -= dx / 2.0
        y0 -= dy / 2.0
    box = Part.makeBox(dx, dy, dz, Vector(x0, y0, z0))
    r_safe = min(r, dx / 2.0 - 0.05, dy / 2.0 - 0.05)
    if r_safe > 0.05:
        v_edges = vertical_edges(box)
        if v_edges:
            box = box.makeFillet(r_safe, v_edges)
    return box


def bottle_pocket(cx, cy, z_bottom, z_top, diameter, lead_in=1.2):
    """Cylindrical drop-in pocket cutter with 45-deg top lead-in cone (+1mm top overshoot)."""
    r = diameter / 2.0
    h = (z_top - z_bottom) + 1.0
    cyl = Part.makeCylinder(r, h, Vector(cx, cy, z_bottom))
    if lead_in > 0.05 and (z_top - z_bottom) > lead_in + 0.5:
        cone = Part.makeCone(r, r + lead_in + 0.4, lead_in + 0.4, Vector(cx, cy, z_top - lead_in))
        return cyl.fuse(cone)
    return cyl


def rounded_pocket(cx, cy, z_bottom, z_top, dx, dy, r=3.0, lead_in=1.0):
    """Rounded rectangular pocket cutter with optional 45-deg top lead-in flare."""
    body = rounded_box(dx, dy, (z_top - z_bottom) + 1.0, r=r, x0=cx, y0=cy, z0=z_bottom, center_xy=True)
    if lead_in > 0.05 and (z_top - z_bottom) > lead_in + 0.5:
        w0 = rounded_box(dx, dy, 0.2, r=r, x0=cx, y0=cy, z0=z_top - lead_in, center_xy=True)
        flare = lead_in + 0.3
        b1 = rounded_box(
            dx + 2 * flare, dy + 2 * flare, 0.2,
            r=r + flare, x0=cx, y0=cy, z0=z_top + 0.3, center_xy=True
        )
        try:
            f0 = sorted(w0.Faces, key=lambda f: f.CenterOfMass.z)[0]
            f1 = sorted(b1.Faces, key=lambda f: f.CenterOfMass.z)[-1]
            loft = Part.makeLoft([f0.OuterWire, f1.OuterWire], True, False)
            return body.fuse(loft)
        except Exception:
            return body
    return body


def counterbore_hole(
    cx,
    cy,
    z_bottom,
    z_top,
    shaft_d,
    head_d,
    head_depth,
    from_top=True,
    sacrificial_bridge=0.0,
):
    """Metric socket-head cap screw counterbore cutter along Z.

    When `from_top=False` (recessed counterbore facing Z=0), set `sacrificial_bridge=0.4`
    to leave a 2-layer bridgeable diaphragm across the shaft opening so no mid-air circle sags.
    """
    if from_top:
        shaft = Part.makeCylinder(shaft_d / 2.0, (z_top - z_bottom) + 2.0, Vector(cx, cy, z_bottom - 1.0))
        head = Part.makeCylinder(head_d / 2.0, head_depth + 1.0, Vector(cx, cy, z_top - head_depth))
        return shaft.fuse(head)

    head = Part.makeCylinder(head_d / 2.0, head_depth + 1.0, Vector(cx, cy, z_bottom - 1.0))
    if sacrificial_bridge and sacrificial_bridge > 0.01:
        shaft_z0 = z_bottom + head_depth + float(sacrificial_bridge)
        shaft_h = max((z_top - shaft_z0) + 1.0, 0.5)
        shaft = Part.makeCylinder(shaft_d / 2.0, shaft_h, Vector(cx, cy, shaft_z0))
        return Part.makeCompound([head, shaft])

    shaft = Part.makeCylinder(shaft_d / 2.0, (z_top - z_bottom) + 2.0, Vector(cx, cy, z_bottom - 1.0))
    return shaft.fuse(head)


def hex_nut_trap(cx, cy, z0, across_flats, depth, rot_deg=0.0):
    """6-sided captive metric hex nut pocket cutter along Z."""
    r_circ = across_flats / math.sqrt(3.0)
    pts = []
    for k in range(7):
        ang = math.radians(rot_deg + 60.0 * (k % 6))
        pts.append(Vector(cx + r_circ * math.cos(ang), cy + r_circ * math.sin(ang), z0))
    wire = Part.makePolygon(pts)
    face = Part.Face(wire)
    return face.extrude(Vector(0, 0, depth))


def teardrop_hole(cx, cy, cz, diameter, length, axis="y"):
    """Support-free horizontal hole cutter centered on (cx, cy, cz) along X or Y with 45-deg roof."""
    ax = axis.lower()
    if ax not in ("x", "y"):
        raise ValueError(f"teardrop_hole axis must be 'x' or 'y', got '{axis}'.")

    r = diameter / 2.0
    half_l = length / 2.0
    s45 = math.sqrt(0.5)
    p_right = Vector(r * s45, -half_l, r * s45)
    p_top = Vector(0.0, -half_l, r * math.sqrt(2.0))
    p_left = Vector(-r * s45, -half_l, r * s45)
    p_bot = Vector(0.0, -half_l, -r)

    arc = Part.Arc(p_left, p_bot, p_right)
    l1 = Part.LineSegment(p_right, p_top)
    l2 = Part.LineSegment(p_top, p_left)
    wire = Part.Wire([arc.toShape(), l1.toShape(), l2.toShape()])
    prism = Part.Face(wire).extrude(Vector(0, length, 0))
    if ax == "x":
        prism.rotate(Vector(0, 0, 0), Vector(0, 0, 1), -90.0)
    prism.translate(Vector(cx, cy, cz))
    return prism


def heat_set_boss(
    cx,
    cy,
    z0,
    height,
    size="M3",
    voron=False,
    boss_od=None,
    bore_depth=None,
    lead_in=0.5,
):
    """Build a ready-to-fuse cylindrical heat-set insert boss with pilot bore & top lead-in cone."""
    key = size.upper()
    if key not in FASTENER_SPECS:
        raise ValueError(f"Unsupported metric size '{size}'. Choose from {tuple(FASTENER_SPECS)}.")
    spec = FASTENER_SPECS[key]
    od = float(boss_od if boss_od is not None else spec["boss_od"])
    bore_d = float(spec["insert_voron" if voron else "insert"])
    if od <= bore_d + 1.2:
        raise ValueError(f"boss_od ({od} mm) is too thin for {key} insert bore ({bore_d} mm).")

    b_depth = float(
        bore_depth if bore_depth is not None else min(max(height - 1.2, bore_d), max(bore_d * 1.6, 4.0))
    )
    b_depth = min(b_depth, height)

    outer = Part.makeCylinder(od / 2.0, height, Vector(cx, cy, z0))
    bore_z0 = z0 + height - b_depth
    bore = Part.makeCylinder(bore_d / 2.0, b_depth + 1.0, Vector(cx, cy, bore_z0))
    if lead_in > 0.05 and height > lead_in + 0.5:
        cone = Part.makeCone(
            bore_d / 2.0,
            min(bore_d / 2.0 + lead_in + 0.2, od / 2.0 - 0.3),
            lead_in + 0.2,
            Vector(cx, cy, z0 + height - lead_in),
        )
        bore = bore.fuse(cone)
    return _unwrap_single_solid(outer.cut(bore).removeSplitter())


# ---------------------------------------------------------------------------
# Parametric Gridfinity Base & Bin Helpers (Integer & Half-Grid Support)
# ---------------------------------------------------------------------------

def _rounded_rect_wire(cx, cy, z, dx, dy, r):
    r = min(r, dx / 2.0 - 0.05, dy / 2.0 - 0.05)
    hx, hy = dx / 2.0, dy / 2.0
    if r <= 0.05:
        return Part.makePolygon([
            Vector(cx - hx, cy - hy, z),
            Vector(cx + hx, cy - hy, z),
            Vector(cx + hx, cy + hy, z),
            Vector(cx - hx, cy + hy, z),
            Vector(cx - hx, cy - hy, z),
        ])

    p0 = Vector(cx - hx + r, cy - hy, z)
    p1 = Vector(cx + hx - r, cy - hy, z)
    p2 = Vector(cx + hx, cy - hy + r, z)
    p3 = Vector(cx + hx, cy + hy - r, z)
    p4 = Vector(cx + hx - r, cy + hy, z)
    p5 = Vector(cx - hx + r, cy + hy, z)
    p6 = Vector(cx - hx, cy + hy - r, z)
    p7 = Vector(cx - hx, cy - hy + r, z)

    s45 = math.sqrt(0.5)
    c_br = Vector(cx + hx - r + r * s45, cy - hy + r - r * s45, z)
    c_tr = Vector(cx + hx - r + r * s45, cy + hy - r + r * s45, z)
    c_tl = Vector(cx - hx + r - r * s45, cy + hy - r + r * s45, z)
    c_bl = Vector(cx - hx + r - r * s45, cy - hy + r - r * s45, z)

    return Part.Wire([
        Part.LineSegment(p0, p1).toShape(),
        Part.Arc(p1, c_br, p2).toShape(),
        Part.LineSegment(p2, p3).toShape(),
        Part.Arc(p3, c_tr, p4).toShape(),
        Part.LineSegment(p4, p5).toShape(),
        Part.Arc(p5, c_tl, p6).toShape(),
        Part.LineSegment(p6, p7).toShape(),
        Part.Arc(p7, c_bl, p0).toShape(),
    ])


def _gridfinity_cell_spans(units, unit_pitch=42.0, clearance=0.5):
    if units < 0.5 - 1e-4:
        raise ValueError(f"Gridfinity units must be >= 0.5, got {units}.")
    spans = []
    pos = 0.0
    rem = float(units)
    while rem > 1e-4:
        u = 1.0 if rem >= 1.0 - 1e-4 else rem
        pitch = u * unit_pitch
        size = pitch - clearance
        spans.append((pos + size / 2.0, size))
        pos += pitch
        rem -= u
    return spans


def _make_gridfinity_foot(cx, cy, dx, dy, top_stub=0.25):
    wires = [
        _rounded_rect_wire(cx, cy, 0.0, dx - 5.90, dy - 5.90, 0.80),
        _rounded_rect_wire(cx, cy, 0.80, dx - 4.30, dy - 4.30, 1.60),
        _rounded_rect_wire(cx, cy, 2.60, dx - 4.30, dy - 4.30, 1.60),
        _rounded_rect_wire(cx, cy, 4.75, dx, dy, 3.75),
    ]
    if top_stub > 1e-3:
        wires.append(_rounded_rect_wire(cx, cy, 4.75 + top_stub, dx, dy, 3.75))
    return Part.makeLoft(wires, True, True)


def _make_gridfinity_magnet_cutters(x_cells, y_cells, magnet_d=6.2, magnet_depth=2.15):
    cutters = []
    r = magnet_d / 2.0
    for cx, dx in x_cells:
        xs = [cx - 12.75, cx + 12.75] if dx >= 35.0 else [cx]
        for cy, dy in y_cells:
            ys = [cy - 12.75, cy + 12.75] if dy >= 35.0 else [cy]
            for mx in xs:
                for my in ys:
                    cutters.append(Part.makeCylinder(r, magnet_depth + 0.5, Vector(mx, my, -0.5)))
    return cutters


def gridfinity_base(
    grid_x,
    grid_y,
    deck_thickness=2.25,
    unit_pitch=42.0,
    clearance=0.5,
    magnet_holes=True,
    magnet_d=6.2,
    magnet_depth=2.15,
):
    """Build a solid stepped 4.75mm Gridfinity base + top deck (default Z=0..7.0mm) ready for custom holders."""
    L = grid_x * unit_pitch - clearance
    W = grid_y * unit_pitch - clearance
    x_cells = _gridfinity_cell_spans(grid_x, unit_pitch, clearance)
    y_cells = _gridfinity_cell_spans(grid_y, unit_pitch, clearance)

    stub = 0.25 if deck_thickness > 0.05 else 0.0
    feet = [_make_gridfinity_foot(cx, cy, dx, dy, top_stub=stub) for cx, dx in x_cells for cy, dy in y_cells]
    parts = list(feet)
    if deck_thickness > 0.05:
        parts.append(rounded_box(L, W, deck_thickness, r=3.75, x0=0.0, y0=0.0, z0=4.75))
    base = fuse_all(parts)

    if magnet_holes and magnet_d > 0 and magnet_depth > 0:
        base = cut_all(base, _make_gridfinity_magnet_cutters(x_cells, y_cells, magnet_d, magnet_depth))
    return base


def gridfinity_bin(
    grid_x,
    grid_y,
    height_mm=42.0,
    wall=2.4,
    floor_z=7.0,
    stacking_lip=True,
    magnet_holes=True,
    magnet_d=6.2,
    magnet_depth=2.15,
    dividers_x=0,
    dividers_y=0,
    divider_wall=1.6,
    unit_pitch=42.0,
    clearance=0.5,
):
    """Build an authentic Gridfinity storage bin (supports integer or 0.5 half-grid units, 4.4mm stacking lip, magnets & dividers)."""
    if height_mm < floor_z + 6.0:
        raise ValueError(f"height_mm ({height_mm}) must be >= floor_z + 6.0 ({floor_z + 6.0}).")

    L = grid_x * unit_pitch - clearance
    W = grid_y * unit_pitch - clearance
    r = 3.75
    x_cells = _gridfinity_cell_spans(grid_x, unit_pitch, clearance)
    y_cells = _gridfinity_cell_spans(grid_y, unit_pitch, clearance)

    feet = [_make_gridfinity_foot(cx, cy, dx, dy, top_stub=0.25) for cx, dx in x_cells for cy, dy in y_cells]
    outer_body = rounded_box(L, W, height_mm - 4.75, r=r, x0=0.0, y0=0.0, z0=4.75)
    solid_bin = fuse_all(feet + [outer_body])

    cx, cy = L / 2.0, W / 2.0
    if stacking_lip:
        inward_ledge = max(wall, 2.60) + 0.70
        lip_profile = [
            (floor_z, wall),
            (height_mm - 4.40 - (inward_ledge - wall), wall),
            (height_mm - 4.40, inward_ledge),
            (height_mm - 3.70, 2.60),
            (height_mm - 1.90, 2.60),
            (height_mm, 0.70),
            (height_mm + 1.0, 0.70),
        ]
        cav_wires = [
            _rounded_rect_wire(cx, cy, z, L - 2.0 * ins, W - 2.0 * ins, max(r - ins, 0.5))
            for z, ins in lip_profile
        ]
        cavity = Part.makeLoft(cav_wires, True, True)
        div_top_z = height_mm - 4.80
    else:
        cavity = rounded_box(
            L - 2.0 * wall, W - 2.0 * wall, (height_mm - floor_z) + 1.0,
            r=max(r - wall, 0.5), x0=wall, y0=wall, z0=floor_z,
        )
        div_top_z = height_mm - 0.80

    hollow_bin = _unwrap_single_solid(solid_bin.cut(cavity).removeSplitter())

    if magnet_holes and magnet_d > 0 and magnet_depth > 0:
        hollow_bin = cut_all(hollow_bin, _make_gridfinity_magnet_cutters(x_cells, y_cells, magnet_d, magnet_depth))

    dividers = []
    div_h = max(div_top_z - floor_z, 0.0)
    if div_h > 1.0:
        inner_l = L - 2.0 * wall
        inner_w = W - 2.0 * wall
        for i in range(1, int(dividers_x) + 1):
            dx_pos = wall + inner_l * (i / float(dividers_x + 1)) - divider_wall / 2.0
            dividers.append(Part.makeBox(divider_wall, W - 2.0 * wall + 0.8, div_h + 0.4, Vector(dx_pos, wall - 0.4, floor_z - 0.4)))
        for j in range(1, int(dividers_y) + 1):
            dy_pos = wall + inner_w * (j / float(dividers_y + 1)) - divider_wall / 2.0
            dividers.append(Part.makeBox(L - 2.0 * wall + 0.8, divider_wall, div_h + 0.4, Vector(wall - 0.4, dy_pos, floor_z - 0.4)))
    if dividers:
        hollow_bin = fuse_all([hollow_bin] + dividers)

    return hollow_bin


def _find_default_ttf(font_path=None):
    if font_path and os.path.isfile(font_path):
        return font_path
    for candidate in DEFAULT_TTF_FONTS:
        if os.path.isfile(candidate):
            return candidate
    raise FileNotFoundError(
        "No TrueType (.ttf) font found in standard Windows/macOS/Linux font paths. Pass font_path explicitly."
    )


def emboss_text(text, height_mm=8.0, depth_mm=0.8, font_path=None):
    """Create a 3D extruded text compound on XY plane starting at Z=0 (cross-platform fonts)."""
    resolved_font = _find_default_ttf(font_path)
    wires_per_char = Part.makeWireString(text, resolved_font, float(height_mm), 0.0)
    faces = []
    for char_wires in wires_per_char:
        if char_wires:
            faces.append(Part.makeFace(char_wires, "Part::FaceMakerBullseye"))
    if not faces:
        raise ValueError(f"Could not generate text faces for '{text}'.")
    return Part.Compound(faces).extrude(Vector(0, 0, float(depth_mm)))


# ---------------------------------------------------------------------------
# Robust Multi-Shell Mesh -> B-Rep Solid & Support-Free Split With Pins
# ---------------------------------------------------------------------------

def repair_mesh(mesh):
    m = mesh.copy()
    m.removeDuplicatedPoints()
    m.removeDuplicatedFacets()
    m.removeDegenerates()
    m.removeNonManifolds()
    m.harmonizeNormals()
    if not m.isSolid():
        m.fillupHoles()
        m.harmonizeNormals()
    return m


def mesh_to_solid(mesh, tol=0.1):
    """Convert single- or multi-component mesh to valid B-Rep solid(s) without silent shell loss."""
    orig_vol = abs(mesh.Volume)
    m = mesh if mesh.isSolid() else repair_mesh(mesh)

    components = m.getSeparateComponents() if m.countComponents() > 1 else [m]
    solids = []
    for comp in components:
        if comp.CountFacets < 4:
            continue
        sh = Part.Shape()
        sh.makeShapeFromMesh(comp.Topology, tol)
        sh = sh.removeSplitter()
        shells = sh.Shells if sh.Shells else [sh]
        for shell in shells:
            try:
                sld = Part.makeSolid(shell)
                if not sld.isValid():
                    sld.fix(1e-3, 1e-3, 1e-3)
                if abs(sld.Volume) > 1e-4:
                    solids.append(sld)
            except Exception:
                continue

    if not solids:
        raise RuntimeError(
            f"Could not convert mesh ({mesh.CountFacets} facets) into a closed B-Rep solid."
        )

    result = solids[0] if len(solids) == 1 else Part.makeCompound(solids)
    if orig_vol > 1.0:
        ratio = abs(result.Volume) / orig_vol
        if ratio < 0.93 or ratio > 1.07:
            raise RuntimeError(
                f"Mesh-to-BRep volume mismatch ({result.Volume:.1f} vs {orig_vol:.1f} mm3; ratio={ratio:.2f}) — mesh may have open shells."
            )
    return result


def _make_support_free_pin_and_socket(pos, lat, zc, r, half_len, clearance, axis):
    """Build a 100% support-free horizontal diamond/hex pin (45-deg roof + 45-deg keel + 45-deg front ramp) and socket."""
    def _diamond_hex_prism(rad, start_u, end_u):
        flank = rad * 0.30
        peak = rad * 1.30
        pts = [
            Vector(0.0, start_u, -peak),
            Vector(rad, start_u, -flank),
            Vector(rad, start_u, flank),
            Vector(0.0, start_u, peak),
            Vector(-rad, start_u, flank),
            Vector(-rad, start_u, -flank),
            Vector(0.0, start_u, -peak),
        ]
        return Part.Face(Part.makePolygon(pts)).extrude(Vector(0, end_u - start_u, 0))

    peak_r = r * 1.30
    # Build in local coordinates where cut plane is Y=0, protruding into +Y, Z=0 is pin center
    pin_raw = _diamond_hex_prism(r, -1.0, half_len)
    # Trim bottom keel overhang with a 45-deg upward ramp starting at Y=0.25, Z=-peak_r -> Y <= Z + peak_r + 0.25
    ramp_span = half_len + peak_r * 2.5 + 4.0
    ramp_pts = [
        Vector(-ramp_span, 0.25, -peak_r - 1.0),
        Vector(-ramp_span, 0.25 + ramp_span, -peak_r - 1.0 + ramp_span),
        Vector(-ramp_span, 0.25 + ramp_span, -peak_r - 1.0),
        Vector(-ramp_span, 0.25, -peak_r - 1.0),
    ]
    ramp_cut = Part.Face(Part.makePolygon(ramp_pts)).extrude(Vector(2.0 * ramp_span, 0, 0))
    pin_local = pin_raw.cut(ramp_cut).removeSplitter()

    # Offset radial clearance by sqrt(2) on 45-deg slopes via uniform profile expansion
    r_sock = r + clearance * 1.25
    sock_local = _diamond_hex_prism(r_sock, -0.25, half_len + 0.65)

    if axis == "x":
        pin_local.rotate(Vector(0, 0, 0), Vector(0, 0, 1), -90.0)
        sock_local.rotate(Vector(0, 0, 0), Vector(0, 0, 1), -90.0)
    pin_local.translate(Vector(pos, lat, zc) if axis == "x" else Vector(lat, pos, zc))
    sock_local.translate(Vector(pos, lat, zc) if axis == "x" else Vector(lat, pos, zc))
    return pin_local, sock_local


def split_with_pins(shape, axis="x", cut_pos=None, pin_d=4.0, pin_len=7.6, clearance=0.20):
    """Split a large part along X or Y and add support-free alignment pins ONLY inside verified deep solid walls."""
    axis = axis.lower()
    if axis not in ("x", "y"):
        raise ValueError("split_with_pins axis must be 'x' or 'y'.")

    bb = shape.BoundBox
    pad = 25.0
    if axis == "x":
        pos = cut_pos if cut_pos is not None else (bb.XMin + bb.XMax) / 2.0
        box_a = Part.makeBox(
            pos - bb.XMin + pad, bb.YLength + 2 * pad, bb.ZLength + 2 * pad,
            Vector(bb.XMin - pad, bb.YMin - pad, bb.ZMin - pad)
        )
        box_b = Part.makeBox(
            bb.XMax - pos + pad, bb.YLength + 2 * pad, bb.ZLength + 2 * pad,
            Vector(pos, bb.YMin - pad, bb.ZMin - pad)
        )
        slab = Part.makeBox(
            0.4, bb.YLength + 2 * pad, bb.ZLength + 2 * pad,
            Vector(pos - 0.2, bb.YMin - pad, bb.ZMin - pad)
        )
    else:
        pos = cut_pos if cut_pos is not None else (bb.YMin + bb.YMax) / 2.0
        box_a = Part.makeBox(
            bb.XLength + 2 * pad, pos - bb.YMin + pad, bb.ZLength + 2 * pad,
            Vector(bb.XMin - pad, bb.YMin - pad, bb.ZMin - pad)
        )
        box_b = Part.makeBox(
            bb.XLength + 2 * pad, bb.YMax - pos + pad, bb.ZLength + 2 * pad,
            Vector(bb.XMin - pad, pos, bb.ZMin - pad)
        )
        slab = Part.makeBox(
            bb.XLength + 2 * pad, 0.4, bb.ZLength + 2 * pad,
            Vector(bb.XMin - pad, pos - 0.2, bb.ZMin - pad)
        )

    part_a = shape.common(box_a)
    part_b = shape.common(box_b)

    cross = shape.common(slab)
    candidates = sorted(cross.Solids, key=lambda s: s.Volume, reverse=True)
    pins_added = 0

    for reg in candidates[:3]:
        rbb = reg.BoundBox
        span_lat = rbb.YLength if axis == "x" else rbb.XLength
        span_z = rbb.ZLength
        min_span = min(span_lat, span_z)
        # Teardrop peak reaches r * sqrt(2) above center; ensure top/bottom wall margin >= 1.2mm
        d_use = pin_d if min_span >= (pin_d * 1.25 + 2.6) else (2.6 if min_span >= 5.6 else 0.0)
        if d_use <= 0.0:
            continue

        r_use = d_use / 2.0
        fracs = (0.28, 0.72) if span_lat >= (d_use * 4.5) else (0.5,)
        for frac in fracs:
            lat = (rbb.YMin if axis == "x" else rbb.XMin) + span_lat * frac
            zc = rbb.Center.z
            probe_pt = Vector(pos, lat, zc) if axis == "x" else Vector(lat, pos, zc)
            if not reg.isInside(probe_pt, 0.1, True):
                probe_pt = reg.CenterOfMass
                lat = probe_pt.y if axis == "x" else probe_pt.x
                zc = probe_pt.z

            # Verify axial solid depth inside BOTH part_a and part_b so socket never punches through thin ribs
            chosen_half_len = None
            for try_hl in (min(pin_len / 2.0, d_use * 0.95), 2.4):
                if try_hl < 2.0:
                    continue
                sock_check_u = pos + try_hl + 1.8
                anchor_check_u = pos - 1.6
                roof_z = zc + r_use * 1.32 + clearance * 1.3 + 0.8
                floor_z_chk = zc - r_use * 1.32 - clearance * 1.3 - 0.8
                pts_a = [Vector(anchor_check_u, lat, zc) if axis == "x" else Vector(lat, anchor_check_u, zc)]
                pts_b = [
                    Vector(sock_check_u, lat, zc) if axis == "x" else Vector(lat, sock_check_u, zc),
                    Vector(pos + try_hl * 0.6, lat, roof_z) if axis == "x" else Vector(lat, pos + try_hl * 0.6, roof_z),
                    Vector(pos + try_hl * 0.6, lat, floor_z_chk) if axis == "x" else Vector(lat, pos + try_hl * 0.6, floor_z_chk),
                ]
                if all(part_a.isInside(pt, 0.05, True) for pt in pts_a) and all(
                    part_b.isInside(pt, 0.05, True) for pt in pts_b
                ):
                    chosen_half_len = try_hl
                    break

            if chosen_half_len is None:
                continue

            pin_full, sock_b = _make_support_free_pin_and_socket(
                pos, lat, zc, r_use, chosen_half_len, clearance, axis
            )
            part_a = part_a.fuse(pin_full)
            part_b = part_b.cut(sock_b)
            pins_added += 1
            if pins_added >= 3:
                break
        if pins_added >= 3:
            break

    if pins_added == 0:
        print("  [NOTE] Cut cross-section walls are thin; split cleanly without alignment pins.")
    else:
        print(f"  [SPLIT] Added {pins_added} support-free solid-wall alignment pin(s) (clearance={clearance}mm).")

    return _unwrap_single_solid(part_a.removeSplitter()), _unwrap_single_solid(part_b.removeSplitter())


# ---------------------------------------------------------------------------
# Multi-Object 3MF Writer & Single-Call Export + DFM Audit + 6-View Preview
# ---------------------------------------------------------------------------

def write_3mf(path, shape=None, mesh=None, linear_deflection=0.05, angular_deflection=0.10):
    """Write a standard millimeter .3mf file, preserving multi-solid compounds as separate slicer objects."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)

    sub_meshes = []
    if shape is not None and len(shape.Solids) > 1:
        for idx, sld in enumerate(shape.Solids, start=1):
            m_sub = MeshPart.meshFromShape(
                Shape=sld,
                LinearDeflection=linear_deflection,
                AngularDeflection=angular_deflection,
                Relative=False,
            )
            if m_sub.CountFacets > 0:
                sub_meshes.append((f"Part_{idx}", m_sub))
    elif shape is None and mesh is not None and mesh.countComponents() > 1:
        for idx, comp in enumerate(mesh.getSeparateComponents(), start=1):
            if comp.CountFacets > 0:
                sub_meshes.append((f"Part_{idx}", comp))

    if len(sub_meshes) <= 1:
        if mesh is None:
            mesh = MeshPart.meshFromShape(
                Shape=shape,
                LinearDeflection=linear_deflection,
                AngularDeflection=angular_deflection,
                Relative=False,
            )
        mesh.write(path)
        return mesh

    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
        '  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
        '  <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>\n'
        '</Types>\n'
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        '  <Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>\n'
        '</Relationships>\n'
    )

    obj_blocks = []
    item_blocks = []
    for obj_id, (obj_name, m_sub) in enumerate(sub_meshes, start=1):
        pts, tris = m_sub.Topology
        v_lines = [f'          <vertex x="{p.x:.5f}" y="{p.y:.5f}" z="{p.z:.5f}"/>' for p in pts]
        t_lines = [f'          <triangle v1="{t[0]}" v2="{t[1]}" v3="{t[2]}"/>' for t in tris]
        obj_blocks.append(
            f'    <object id="{obj_id}" name="{obj_name}" type="model">\n'
            '      <mesh>\n'
            '        <vertices>\n'
            + "\n".join(v_lines)
            + '\n        </vertices>\n'
            '        <triangles>\n'
            + "\n".join(t_lines)
            + '\n        </triangles>\n'
            '      </mesh>\n'
            '    </object>'
        )
        item_blocks.append(f'    <item objectid="{obj_id}"/>')

    model_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel">\n'
        '  <metadata name="Application">FreeCAD-3d-print-editor</metadata>\n'
        '  <resources>\n'
        + "\n".join(obj_blocks)
        + '\n  </resources>\n'
        '  <build>\n'
        + "\n".join(item_blocks)
        + '\n  </build>\n'
        '</model>\n'
    )

    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels_xml)
        zf.writestr("3D/3dmodel.model", model_xml)

    if mesh is None:
        combined = Mesh.Mesh()
        for _, m_sub in sub_meshes:
            combined.addMesh(m_sub)
        mesh = combined
    return mesh


def export_and_verify(
    shape,
    out_dir,
    stem,
    preview_path=None,
    artifact_preview_path=None,
    deflection=0.05,
    angular_deflection=0.10,
    place_on_bed=True,
    zero_xy=True,
    formats=("step", "stl", "3mf"),
    expected_shells=None,
    section_axis="auto",
    section_pos=None,
):
    """Clean B-Rep, seat on Z=0, export STEP/STL/3MF, run FDM audit, and render 6-view preview in ONE run."""
    if shape is None or shape.isNull():
        raise ValueError("Cannot export null or empty shape.")

    shape = shape.copy().removeSplitter()
    if not shape.isValid():
        shape.fix(1e-4, 1e-4, 1e-4)
    if abs(shape.Volume) <= 1e-4:
        raise ValueError(f"Invalid zero-volume shape (Volume={shape.Volume}).")

    bb = shape.optimalBoundingBox(False)
    tx = -bb.XMin if zero_xy else 0.0
    ty = -bb.YMin if zero_xy else 0.0
    tz = -bb.ZMin if place_on_bed else 0.0
    if abs(tx) > 1e-6 or abs(ty) > 1e-6 or abs(tz) > 1e-6:
        shape.translate(Vector(tx, ty, tz))

    os.makedirs(out_dir, exist_ok=True)
    prefix = os.path.join(out_dir, stem)
    exported = {}

    if "step" in formats:
        step_p = prefix + ".step"
        shape.exportStep(step_p)
        exported["step"] = step_p

    mesh = MeshPart.meshFromShape(
        Shape=shape,
        LinearDeflection=deflection,
        AngularDeflection=angular_deflection,
        Relative=False,
    )

    if "stl" in formats:
        stl_p = prefix + ".stl"
        mesh.write(stl_p)
        exported["stl"] = stl_p

    if "3mf" in formats:
        threemf_p = prefix + ".3mf"
        write_3mf(
            threemf_p,
            shape=shape,
            mesh=mesh,
            linear_deflection=deflection,
            angular_deflection=angular_deflection,
        )
        exported["3mf"] = threemf_p

    primary_file = exported.get("3mf") or exported.get("stl") or exported.get("step")
    print(f"[EXPORT] {', '.join(os.path.basename(v) for v in exported.values())}")

    insp_kwargs = {"shape": shape, "mesh": mesh, "file_path": primary_file}
    if "expected_shells" in _py_inspect.signature(inspect_model.inspect_geometry).parameters:
        insp_kwargs["expected_shells"] = expected_shells
    report = inspect_model.inspect_geometry(**insp_kwargs)
    inspect_model.print_report(report)

    if preview_path is False:
        return report, exported

    if preview_path is None:
        preview_path = prefix + "_preview.png"

    ren_kwargs = {
        "input_path": exported.get("stl") or primary_file,
        "output_path": preview_path,
        "shape": shape,
        "mesh": mesh,
        "report": report,
        "section_axis": section_axis,
    }
    if "section_pos" in _py_inspect.signature(render_preview.render_from_loaded).parameters:
        ren_kwargs["section_pos"] = section_pos
    render_preview.render_from_loaded(**ren_kwargs)
    exported["preview"] = preview_path

    if artifact_preview_path:
        os.makedirs(os.path.dirname(os.path.abspath(artifact_preview_path)), exist_ok=True)
        shutil.copy2(preview_path, artifact_preview_path)
        exported["artifact_preview"] = artifact_preview_path
        print(f"[ARTIFACT_PREVIEW] {os.path.abspath(artifact_preview_path)}")

    return report, exported
