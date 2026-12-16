r"""Inspect any 3D printable model (STL, 3MF, STEP/STP, OBJ, BREP, IGES, FCStd)
for dimensions, real Z=0 bed contact area, Center-of-Mass stability, overhangs,
elevated bridges/ceilings, shell count, filament weight, and Bambu build-plate fit.

Usage:
    python scripts/run_freecad.py scripts/inspect_model.py <input_file> [--render preview.png] [--compact] [--json]
"""

import argparse
import json
import math
import os
import sys

import FreeCAD
import Mesh
import MeshPart
import Part


MESH_EXTS = {".stl", ".3mf", ".obj", ".ply", ".off", ".amf"}
BREP_EXTS = {".step", ".stp", ".iges", ".igs", ".brep", ".brp"}

PLATES = [
    ("A1_mini_180", (180.0, 180.0, 180.0)),
    ("A1_P1_X1_256", (256.0, 256.0, 256.0)),
    ("H2D_350x320", (350.0, 320.0, 325.0)),
]


def load_model(path, deflection=0.08, angular_deflection=0.15):
    if not os.path.exists(path):
        raise FileNotFoundError(f"File not found: {path}")

    ext = os.path.splitext(path)[1].lower()
    info = {
        "file": os.path.abspath(path),
        "format": ext.lstrip(".").upper(),
        "file_size_kb": round(os.path.getsize(path) / 1024.0, 1),
    }

    if ext in MESH_EXTS:
        mesh = Mesh.Mesh(path)
        return info, None, mesh

    if ext in BREP_EXTS:
        shape = Part.read(path)
        mesh = MeshPart.meshFromShape(
            Shape=shape,
            LinearDeflection=deflection,
            AngularDeflection=angular_deflection,
            Relative=False,
        )
        return info, shape, mesh

    if ext == ".fcstd":
        doc = FreeCAD.openDocument(path)
        try:
            shapes = []
            meshes = []
            for obj in doc.Objects:
                vis = getattr(obj, "Visibility", True)
                if not vis:
                    continue
                if hasattr(obj, "Shape") and not obj.Shape.isNull() and obj.Shape.Volume > 0:
                    shapes.append(obj.Shape.copy())
                elif hasattr(obj, "Mesh") and obj.Mesh.CountFacets > 0:
                    meshes.append(obj.Mesh.copy())
            if shapes:
                shape = Part.makeCompound(shapes) if len(shapes) > 1 else shapes[0]
                mesh = MeshPart.meshFromShape(
                    Shape=shape,
                    LinearDeflection=deflection,
                    AngularDeflection=angular_deflection,
                    Relative=False,
                )
                return info, shape, mesh
            if meshes:
                combined = Mesh.Mesh()
                for m in meshes:
                    combined.addMesh(m)
                return info, None, combined
            raise ValueError("No visible solid or mesh objects found in FCStd file.")
        finally:
            FreeCAD.closeDocument(doc.Name)

    raise ValueError(f"Unsupported file format: {ext}")


def fits_plate(dx, dy, dz, plate):
    px, py, pz = plate
    return dz <= pz and ((dx <= px and dy <= py) or (dy <= px and dx <= py))


def fits_plate_diagonal_45(dx, dy, dz, side=256.0, pz=256.0):
    if dz > pz:
        return False
    proj = (dx + dy) / math.sqrt(2.0)
    return proj <= (side - 2.0)


def analyze_facets_fdm(mesh, zmin):
    """Single-pass FDM printability analysis over mesh facets (auto-strided on huge meshes)."""
    count = int(mesh.CountFacets)
    if count == 0:
        return {
            "bed_contact_area_mm2": 0.0,
            "contact_bounds": None,
            "overhang_45_area_mm2": 0.0,
            "overhang_55_area_mm2": 0.0,
            "flat_ceiling_area_mm2": 0.0,
            "ceiling_z_levels_mm": [],
            "total_surface_area_mm2": 0.0,
        }

    facets = mesh.Facets
    stride = max(1, count // 50000)
    scale = float(stride)

    bed_area = 0.0
    ov45_area = 0.0
    ov55_area = 0.0
    ceil_area = 0.0
    total_area = 0.0

    c_xmin = float("inf")
    c_xmax = float("-inf")
    c_ymin = float("inf")
    c_ymax = float("-inf")
    ceiling_buckets = {}

    bed_z_tol = zmin + 0.08
    ignore_bottom_chamfer_z = zmin + 0.65

    for i in range(0, count, stride):
        f = facets[i]
        area = f.Area * scale
        total_area += area
        nz = f.Normal.z
        pts = f.Points
        z0, z1, z2 = pts[0][2], pts[1][2], pts[2][2]
        f_zmax = max(z0, z1, z2)
        f_zmin = min(z0, z1, z2)

        if nz < -0.90 and f_zmax <= bed_z_tol:
            bed_area += area
            for p in pts:
                if p[0] < c_xmin:
                    c_xmin = p[0]
                if p[0] > c_xmax:
                    c_xmax = p[0]
                if p[1] < c_ymin:
                    c_ymin = p[1]
                if p[1] > c_ymax:
                    c_ymax = p[1]
            continue

        if f_zmin > ignore_bottom_chamfer_z:
            if nz < -0.7071:
                ov45_area += area
            if nz < -0.8192:
                ov55_area += area
            if nz < -0.965:
                ceil_area += area
                z_key = round((z0 + z1 + z2) / 3.0, 1)
                ceiling_buckets[z_key] = ceiling_buckets.get(z_key, 0.0) + area

    sig_ceilings = sorted(z for z, a in ceiling_buckets.items() if a >= 25.0)
    merged_ceilings = []
    for z in sig_ceilings:
        if not merged_ceilings or abs(z - merged_ceilings[-1]) > 0.35:
            merged_ceilings.append(z)

    contact_bounds = (
        [round(c_xmin, 2), round(c_xmax, 2), round(c_ymin, 2), round(c_ymax, 2)]
        if c_xmin <= c_xmax
        else None
    )

    return {
        "bed_contact_area_mm2": round(bed_area, 1),
        "contact_bounds": contact_bounds,
        "overhang_45_area_mm2": round(ov45_area, 1),
        "overhang_55_area_mm2": round(ov55_area, 1),
        "flat_ceiling_area_mm2": round(ceil_area, 1),
        "ceiling_z_levels_mm": merged_ceilings[:8],
        "total_surface_area_mm2": round(total_area, 1),
    }


def inspect_geometry(shape=None, mesh=None, file_path="<memory>", format_name=None, file_size_kb=None):
    if shape is None and mesh is None:
        raise ValueError("inspect_geometry requires at least shape or mesh.")

    if mesh is None:
        mesh = MeshPart.meshFromShape(
            Shape=shape, LinearDeflection=0.08, AngularDeflection=0.15, Relative=False
        )

    if format_name is None:
        ext = os.path.splitext(file_path)[1].lower()
        format_name = ext.lstrip(".").upper() if ext else ("BREP" if shape is not None else "MESH")
    if file_size_kb is None:
        file_size_kb = round(os.path.getsize(file_path) / 1024.0, 1) if os.path.exists(file_path) else 0.0

    bb = shape.optimalBoundingBox(False) if shape is not None else mesh.BoundBox
    dx, dy, dz = bb.XLength, bb.YLength, bb.ZLength
    footprint_mm2 = max(dx * dy, 1e-6)

    vol_mm3 = shape.Volume if shape is not None else mesh.Volume
    vol_cm3 = abs(vol_mm3) / 1000.0
    pla_solid_g = vol_cm3 * 1.24
    pla_typical_g = pla_solid_g * 0.38
    petg_typical_g = vol_cm3 * 1.27 * 0.38

    is_solid = bool(mesh.isSolid())
    components = int(mesh.countComponents())
    non_manifolds = bool(mesh.hasNonManifolds())
    self_intersections = bool(mesh.hasSelfIntersections())
    bad_orient = int(mesh.countNonUniformOrientedFacets())
    brep_valid = bool(shape.isValid()) if shape is not None else None

    fdm = analyze_facets_fdm(mesh, bb.ZMin)
    bed_pct = round(100.0 * fdm["bed_contact_area_mm2"] / footprint_mm2, 1)
    ov55_pct = round(
        100.0 * fdm["overhang_55_area_mm2"] / max(fdm["total_surface_area_mm2"], 1e-6), 1
    )

    stable_on_bed = True
    try:
        if hasattr(shape, "CenterOfMass"):
            com = shape.CenterOfMass
        elif shape is not None and shape.Solids:
            tot_v = sum(abs(s.Volume) for s in shape.Solids) or 1.0
            com = FreeCAD.Vector(
                sum(s.CenterOfMass.x * abs(s.Volume) for s in shape.Solids) / tot_v,
                sum(s.CenterOfMass.y * abs(s.Volume) for s in shape.Solids) / tot_v,
                sum(s.CenterOfMass.z * abs(s.Volume) for s in shape.Solids) / tot_v,
            )
        else:
            com = bb.Center
        cb = fdm["contact_bounds"]
        if cb is not None:
            cx0, cx1, cy0, cy1 = cb
            if not (cx0 - 1.0 <= com.x <= cx1 + 1.0 and cy0 - 1.0 <= com.y <= cy1 + 1.0):
                stable_on_bed = False
    except Exception:
        pass

    on_bed_z0 = abs(bb.ZMin) <= 0.05
    warnings = []

    if not on_bed_z0:
        warnings.append(
            f"OFF BED: ZMin = {bb.ZMin:.2f} mm (expected 0.00 mm). Use --place-on-bed."
        )
    elif fdm["bed_contact_area_mm2"] < 15.0 or (bed_pct < 3.0 and fdm["bed_contact_area_mm2"] < 80.0):
        warnings.append(
            f"LOW BED ADHESION: Only {fdm['bed_contact_area_mm2']:.1f} mm2 ({bed_pct:.1f}% of XY footprint) touches Z=0. Check orientation or enable brim."
        )
    if not stable_on_bed:
        warnings.append("TIPPING RISK: Center of Mass projects outside Z=0 contact base.")
    if brep_valid is False:
        warnings.append("INVALID B-REP: OpenCASCADE shape.isValid() returned False.")
    if not is_solid:
        warnings.append("NON-WATERTIGHT MESH: Open boundaries/holes detected. Run --repair.")
    if components > 1:
        warnings.append(
            f"MULTI-SHELL ({components} disconnected components): Verify no unintended floating pieces or unfused bosses."
        )
    if non_manifolds:
        warnings.append("NON-MANIFOLD EDGES detected in mesh.")
    if self_intersections:
        warnings.append("SELF-INTERSECTING FACETS detected in mesh.")
    if bad_orient > 0:
        warnings.append(f"INVERTED NORMALS: {bad_orient} inconsistently oriented facets.")
    if max(dx, dy, dz) < 3.0 or min(dx, dy, dz) < 0.8:
        warnings.append(
            f"TINY DIMENSION ({dx:.2f}x{dy:.2f}x{dz:.2f} mm): Verify units are mm (not m/cm/in)."
        )

    fits_map = {name: fits_plate(dx, dy, dz, dims) for name, dims in PLATES}
    diag_256 = (not fits_map["A1_P1_X1_256"]) and fits_plate_diagonal_45(dx, dy, dz, 256.0, 256.0)
    if not fits_map["A1_P1_X1_256"]:
        if diag_256:
            warnings.append(
                f"Exceeds 256mm orthogonal ({max(dx, dy):.1f} mm), but FITS 256x256 plate rotated 45 deg diagonally!"
            )
        else:
            warnings.append(
                f"EXCEEDS 256mm PLATE ({dx:.1f}x{dy:.1f}x{dz:.1f} mm): Split with edit_model.py --split-x/--split-y or print on H2D."
            )
    elif max(dx, dy) > 246.0:
        warnings.append(
            "NEAR 256mm LIMIT: On Bambu P1/X1, note the 18x28mm front-left cutter exclusion zone."
        )

    if fdm["flat_ceiling_area_mm2"] >= 40.0:
        lvls = ", ".join(f"{z:.1f}" for z in fdm["ceiling_z_levels_mm"])
        warnings.append(
            f"FLAT CEILING / BRIDGE ({fdm['flat_ceiling_area_mm2']:.0f} mm2 at Z={lvls} mm): Ensure bridge span <= 30mm or enable supports."
        )
    elif fdm["overhang_55_area_mm2"] >= 60.0:
        warnings.append(
            f"STEEP OVERHANGS >55 deg ({fdm['overhang_55_area_mm2']:.0f} mm2 / {ov55_pct:.1f}%): Consider supports or 45 deg chamfers."
        )

    return {
        "file": os.path.abspath(file_path) if os.path.exists(file_path) else file_path,
        "format": format_name,
        "file_size_kb": file_size_kb,
        "dimensions_mm": {"x": round(dx, 2), "y": round(dy, 2), "z": round(dz, 2)},
        "bounds_mm": {
            "x": [round(bb.XMin, 2), round(bb.XMax, 2)],
            "y": [round(bb.YMin, 2), round(bb.YMax, 2)],
            "z": [round(bb.ZMin, 2), round(bb.ZMax, 2)],
        },
        "on_bed_z0": on_bed_z0,
        "stable_on_bed": stable_on_bed,
        "volume_cm3": round(vol_cm3, 2),
        "weight_estimate_g": {
            "pla_typical_15pct_infill": round(pla_typical_g, 1),
            "petg_typical_15pct_infill": round(petg_typical_g, 1),
            "pla_100pct_solid": round(pla_solid_g, 1),
        },
        "fdm_printability": {
            "bed_contact_area_mm2": fdm["bed_contact_area_mm2"],
            "bed_contact_footprint_pct": bed_pct,
            "overhang_gt45_area_mm2": fdm["overhang_45_area_mm2"],
            "overhang_gt55_area_mm2": fdm["overhang_55_area_mm2"],
            "flat_ceiling_area_mm2": fdm["flat_ceiling_area_mm2"],
            "ceiling_z_levels_mm": fdm["ceiling_z_levels_mm"],
            "supports_likely_needed": (
                fdm["overhang_55_area_mm2"] > max(120.0, fdm["flat_ceiling_area_mm2"] * 1.05)
            ),
        },
        "geometry": {
            "facets": int(mesh.CountFacets),
            "points": int(mesh.CountPoints),
            "components": components,
            "brep_valid": brep_valid,
            "brep_solids": len(shape.Solids) if shape is not None else None,
            "brep_faces": len(shape.Faces) if shape is not None else None,
            "is_solid_watertight": is_solid,
            "has_non_manifolds": non_manifolds,
            "has_self_intersections": self_intersections,
            "non_uniform_oriented_facets": bad_orient,
        },
        "plate_fit": {
            **fits_map,
            "A1_P1_X1_256_diagonal45": fits_map["A1_P1_X1_256"] or diag_256,
        },
        "warnings": warnings,
    }


def inspect(path):
    info, shape, mesh = load_model(path)
    return inspect_geometry(
        shape=shape,
        mesh=mesh,
        file_path=info["file"],
        format_name=info["format"],
        file_size_kb=info["file_size_kb"],
    )


def print_report(r, compact=False):
    d = r["dimensions_mm"]
    b = r["bounds_mm"]
    g = r["geometry"]
    w = r["weight_estimate_g"]
    f = r["fdm_printability"]
    pf = r["plate_fit"]

    name = os.path.basename(r["file"])
    print(
        f"[AUDIT] {name} ({r['format']}, {r['file_size_kb']} KB) | "
        f"Size: {d['x']:.2f} x {d['y']:.2f} x {d['z']:.2f} mm | "
        f"Vol: {r['volume_cm3']:.2f} cm3 (~{w['pla_typical_15pct_infill']:.0f}g PLA / ~{w['petg_typical_15pct_infill']:.0f}g PETG)"
    )
    print(
        f"  Bounds : X[{b['x'][0]:.2f}..{b['x'][1]:.2f}] Y[{b['y'][0]:.2f}..{b['y'][1]:.2f}] "
        f"Z[{b['z'][0]:.2f}..{b['z'][1]:.2f}] ({'Z=0 OK' if r['on_bed_z0'] else 'OFF BED!'})"
    )
    brep_tag = f", brepValid={g['brep_valid']} ({g['brep_solids']}s/{g['brep_faces']}f)" if g["brep_valid"] is not None else ""
    print(
        f"  Mesh   : solid={g['is_solid_watertight']}, shells={g['components']}, "
        f"nonManifold={g['has_non_manifolds']}, selfInt={g['has_self_intersections']}, "
        f"badNormals={g['non_uniform_oriented_facets']}, facets={g['facets']}{brep_tag}"
    )
    print(
        f"  FDM    : bedContact={f['bed_contact_area_mm2']:.0f} mm2 ({f['bed_contact_footprint_pct']:.1f}% XY), "
        f"stable={r['stable_on_bed']}, overhang>45={f['overhang_gt45_area_mm2']:.0f} mm2, "
        f"overhang>55={f['overhang_gt55_area_mm2']:.0f} mm2, flatCeil={f['flat_ceiling_area_mm2']:.0f} mm2"
    )
    if not compact:
        print(
            f"  Plates : A1mini(180)={'YES' if pf['A1_mini_180'] else 'NO'} | "
            f"A1/P1/X1(256)={'YES' if pf['A1_P1_X1_256'] else ('DIAG-45' if pf['A1_P1_X1_256_diagonal45'] else 'NO')} | "
            f"H2D(350x320)={'YES' if pf['H2D_350x320'] else 'NO'}"
        )
    if r["warnings"]:
        for msg in r["warnings"]:
            print(f"  [WARN] {msg}")
    else:
        print("  Status : PASS - Watertight, seated on Z=0, print-ready.")


def main():
    parser = argparse.ArgumentParser(description="Inspect 3D print model geometry and FDM printability.")
    parser.add_argument("input", help="Path to STL, 3MF, STEP, OBJ, BREP, or FCStd file")
    parser.add_argument("--json", action="store_true", help="Output JSON report")
    parser.add_argument("--compact", action="store_true", help="Ultra-compact output")
    parser.add_argument("--render", help="Optional output PNG path to also render 6-view preview in one run")
    args = parser.parse_args()

    try:
        info, shape, mesh = load_model(args.input)
        report = inspect_geometry(
            shape=shape,
            mesh=mesh,
            file_path=info["file"],
            format_name=info["format"],
            file_size_kb=info["file_size_kb"],
        )
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            print_report(report, compact=args.compact)

        if args.render:
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            import render_preview
            render_preview.render_from_loaded(
                input_path=info["file"],
                output_path=args.render,
                shape=shape,
                mesh=mesh,
                report=report,
            )
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
