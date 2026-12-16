r"""Shared parametric CAD, safe B-Rep fillet/chamfer, mesh-to-solid, build-plate
splitting, and 1-call export + DFM audit + 6-view preview library for FreeCAD 1.0+.

Import in parametric scripts:
    import sys; sys.path.insert(0, "<SKILL_DIR>/scripts")
    from cad_helpers import (
        FreeCAD, Part, Vector, rounded_box, bottle_pocket, rounded_pocket,
        counterbore_hole, hex_nut_trap, teardrop_hole, bottom_edges, top_edges,
        vertical_edges, safe_chamfer, safe_fillet, cut_all, fuse_all,
        split_with_pins, emboss_text, export_and_verify,
    )
"""

import math
import os
import shutil
import sys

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


# ---------------------------------------------------------------------------
# Edge Selectors & Crash-Proof Fillet / Chamfer
# ---------------------------------------------------------------------------

def vertical_edges(shape, min_len=0.15, tol=1e-4):
    return [
        e for e in shape.Edges
        if e.Length >= min_len
        and len(e.Vertexes) == 2
        and abs(e.Vertexes[0].X - e.Vertexes[1].X) < tol
        and abs(e.Vertexes[0].Y - e.Vertexes[1].Y) < tol
    ]


def bottom_edges(shape, z_tol=1e-3, min_len=0.15):
    zmin = shape.BoundBox.ZMin
    return [
        e for e in shape.Edges
        if e.Length >= min_len
        and abs(e.BoundBox.ZMin - zmin) < z_tol
        and abs(e.BoundBox.ZMax - zmin) < z_tol
    ]


def top_edges(shape, z_tol=1e-3, min_len=0.15):
    zmax = shape.BoundBox.ZMax
    return [
        e for e in shape.Edges
        if e.Length >= min_len
        and abs(e.BoundBox.ZMin - zmax) < z_tol
        and abs(e.BoundBox.ZMax - zmax) < z_tol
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


def counterbore_hole(cx, cy, z_bottom, z_top, shaft_d, head_d, head_depth, from_top=True):
    """Metric socket-head cap screw counterbore through-hole cutter along Z."""
    shaft = Part.makeCylinder(shaft_d / 2.0, (z_top - z_bottom) + 2.0, Vector(cx, cy, z_bottom - 1.0))
    if from_top:
        head = Part.makeCylinder(head_d / 2.0, head_depth + 1.0, Vector(cx, cy, z_top - head_depth))
    else:
        head = Part.makeCylinder(head_d / 2.0, head_depth + 1.0, Vector(cx, cy, z_bottom - 1.0))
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
    """Support-free horizontal hole cutter with 45-deg teardrop roof along +Z."""
    r = diameter / 2.0
    s45 = math.sqrt(0.5)
    p_right = Vector(r * s45, 0, r * s45)
    p_top = Vector(0, 0, r * math.sqrt(2.0))
    p_left = Vector(-r * s45, 0, r * s45)
    p_bot = Vector(0, 0, -r)

    arc = Part.Arc(p_left, p_bot, p_right)
    l1 = Part.LineSegment(p_right, p_top)
    l2 = Part.LineSegment(p_top, p_left)
    wire = Part.Wire([arc.toShape(), l1.toShape(), l2.toShape()])
    face = Part.Face(wire)
    prism = face.extrude(Vector(0, length, 0))
    if axis.lower() == "x":
        prism.rotate(Vector(0, 0, 0), Vector(0, 0, 1), -90.0)
        prism.translate(Vector(cx, cy, cz))
    else:
        prism.translate(Vector(cx, cy - length / 2.0, cz))
    return prism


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
# Robust Multi-Shell Mesh -> B-Rep Solid & Smart Split With Alignment Pins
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


def split_with_pins(shape, axis="x", cut_pos=None, pin_d=4.0, pin_len=8.0, clearance=0.20):
    """Split a large part along X or Y and add alignment pins ONLY inside verified solid cut walls."""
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
        pin_dir = Vector(1, 0, 0)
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
        pin_dir = Vector(0, 1, 0)

    part_a = shape.common(box_a)
    part_b = shape.common(box_b)

    cross = shape.common(slab)
    candidates = sorted(cross.Solids, key=lambda s: s.Volume, reverse=True)
    pins_added = 0
    half_len = pin_len / 2.0

    for reg in candidates[:3]:
        rbb = reg.BoundBox
        span_lat = rbb.YLength if axis == "x" else rbb.XLength
        span_z = rbb.ZLength
        min_span = min(span_lat, span_z)
        d_use = pin_d if min_span >= (pin_d + 2.4) else (2.6 if min_span >= 5.0 else 0.0)
        if d_use <= 0.0:
            continue

        fracs = (0.28, 0.72) if span_lat >= (d_use * 4.5) else (0.5,)
        for frac in fracs:
            lat = (rbb.YMin if axis == "x" else rbb.XMin) + span_lat * frac
            zc = rbb.Center.z
            probe_pt = Vector(pos, lat, zc) if axis == "x" else Vector(lat, pos, zc)
            if not reg.isInside(probe_pt, 0.1, True):
                probe_pt = reg.CenterOfMass
                lat = probe_pt.y if axis == "x" else probe_pt.x
                zc = probe_pt.z

            if axis == "x":
                tip = Part.makeCone(d_use / 2.0, max(d_use / 2.0 - 0.6, 0.5), 0.6, Vector(pos + half_len - 0.6, lat, zc), pin_dir)
                pin_full = Part.makeCylinder(d_use / 2.0, half_len + 0.4, Vector(pos - 1.0, lat, zc), pin_dir).fuse(tip)
                sock_b = Part.makeCylinder((d_use + 2 * clearance) / 2.0, half_len + 0.8, Vector(pos - 0.2, lat, zc), pin_dir)
            else:
                tip = Part.makeCone(d_use / 2.0, max(d_use / 2.0 - 0.6, 0.5), 0.6, Vector(lat, pos + half_len - 0.6, zc), pin_dir)
                pin_full = Part.makeCylinder(d_use / 2.0, half_len + 0.4, Vector(lat, pos - 1.0, zc), pin_dir).fuse(tip)
                sock_b = Part.makeCylinder((d_use + 2 * clearance) / 2.0, half_len + 0.8, Vector(lat, pos - 0.2, zc), pin_dir)

            part_a = part_a.fuse(pin_full)
            part_b = part_b.cut(sock_b)
            pins_added += 1
            if pins_added >= 3:
                break
        if pins_added >= 3:
            break

    if pins_added == 0:
        print("  [NOTE] Cut cross-section walls are thin (<5mm); split cleanly without alignment pins.")
    else:
        print(f"  [SPLIT] Added {pins_added} verified solid-wall alignment pin(s) (clearance={clearance}mm).")

    return part_a.removeSplitter(), part_b.removeSplitter()


# ---------------------------------------------------------------------------
# Single-Call Export + DFM Audit + 6-View Preview Pipeline
# ---------------------------------------------------------------------------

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
):
    """Clean B-Rep, seat on Z=0, export STEP/STL/3MF, run FDM audit, and render 6-view preview in ONE run."""
    if shape is None or shape.isNull():
        raise ValueError("Cannot export null or empty shape.")

    shape = shape.removeSplitter()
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
        mesh.write(threemf_p)
        exported["3mf"] = threemf_p

    primary_file = exported.get("3mf") or exported.get("stl") or exported.get("step")
    print(f"[EXPORT] {', '.join(os.path.basename(v) for v in exported.values())}")

    report = inspect_model.inspect_geometry(
        shape=shape,
        mesh=mesh,
        file_path=primary_file,
    )
    inspect_model.print_report(report)

    if preview_path is False:
        return report, exported

    if preview_path is None:
        preview_path = prefix + "_preview.png"

    render_preview.render_from_loaded(
        input_path=exported.get("stl") or primary_file,
        output_path=preview_path,
        shape=shape,
        mesh=mesh,
        report=report,
    )
    exported["preview"] = preview_path

    if artifact_preview_path:
        os.makedirs(os.path.dirname(os.path.abspath(artifact_preview_path)), exist_ok=True)
        shutil.copy2(preview_path, artifact_preview_path)
        exported["artifact_preview"] = artifact_preview_path
        print(f"[ARTIFACT_PREVIEW] {os.path.abspath(artifact_preview_path)}")

    return report, exported
