r"""Inspect any 3D printable model (STL, 3MF, STEP/STP, OBJ, BREP, IGES, FCStd)
for dimensions, real Z=0 bed contact area, Center-of-Mass stability, connected
overhang & bridge-span patches, shell count, shell-aware filament weight, and
Bambu build-plate fit.

Usage:
    python scripts/run_freecad.py scripts/inspect_model.py <input_file> [--render preview.png] [--compact] [--json]
"""

import argparse
from collections import deque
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


def _rasterize_triangle_cells(pts, cell_xy=2.0, cell_z=1.5):
    """Return 3D grid cells covered by a triangle's full 2D interior, edges, and vertices."""
    inv_xy = 1.0 / cell_xy
    inv_z = 1.0 / cell_z
    cz_cell = int(math.floor(((pts[0][2] + pts[1][2] + pts[2][2]) / 3.0) * inv_z))

    v2d = sorted((p[0] * inv_xy, p[1] * inv_xy) for p in pts)
    # Sort strictly by Y coordinate for scanline interior fill
    (xa, ya), (xb, yb), (xc, yc) = sorted(v2d, key=lambda v: v[1])

    cells = {
        (int(math.floor(xa)), int(math.floor(ya)), cz_cell),
        (int(math.floor(xb)), int(math.floor(yb)), cz_cell),
        (int(math.floor(xc)), int(math.floor(yc)), cz_cell),
        (int(math.floor((xa + xb + xc) / 3.0)), int(math.floor((ya + yb + yc) / 3.0)), cz_cell),
    }

    # Add edge boundary samples so thin diagonal slivers never disconnect across row boundaries
    for (x0, y0), (x1, y1) in (((xa, ya), (xb, yb)), ((xb, yb), (xc, yc)), ((xa, ya), (xc, yc))):
        dx, dy = x1 - x0, y1 - y0
        steps = min(int(math.hypot(dx, dy) * 1.5), 80)
        for s in range(1, steps + 1):
            t = s / float(steps + 1)
            cells.add((int(math.floor(x0 + dx * t)), int(math.floor(y0 + dy * t)), cz_cell))

    # Fill 2D triangle interior across Y scanlines (critical for 2-triangle CAD planar ceilings)
    total_dy = yc - ya
    if total_dy > 0.25:
        iy_min = int(math.floor(ya))
        iy_max = int(math.floor(yc))
        if (iy_max - iy_min) <= 250:
            for iy in range(iy_min, iy_max + 1):
                ys = min(max(iy + 0.5, ya + 1e-4), yc - 1e-4)
                x_ac = xa + (xc - xa) * ((ys - ya) / total_dy)
                if ys <= yb:
                    seg_dy = yb - ya
                    x_other = xa if seg_dy < 1e-6 else (xa + (xb - xa) * ((ys - ya) / seg_dy))
                else:
                    seg_dy = yc - yb
                    x_other = xb if seg_dy < 1e-6 else (xb + (xc - xb) * ((ys - yb) / seg_dy))
                x_lo, x_hi = (x_ac, x_other) if x_ac <= x_other else (x_other, x_ac)
                for ix in range(int(math.floor(x_lo)), int(math.floor(x_hi)) + 1):
                    cells.add((ix, iy, cz_cell))
    return cells


def _inscribed_xy_span(xy_cells, bbox_min_span, cell_xy=2.0):
    """Compute true maximum 2D bridge width via multi-source BFS distance to nearest supporting wall."""
    if not xy_cells or bbox_min_span <= cell_xy * 2.0:
        return bbox_min_span
    dist = {}
    q = deque()
    for cx, cy in xy_cells:
        if (
            (cx - 1, cy) not in xy_cells
            or (cx + 1, cy) not in xy_cells
            or (cx, cy - 1) not in xy_cells
            or (cx, cy + 1) not in xy_cells
        ):
            dist[(cx, cy)] = 1
            q.append((cx, cy))
    max_d = 1
    while q:
        cx, cy = q.popleft()
        nd = dist[(cx, cy)] + 1
        for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
            if (nx, ny) in xy_cells and (nx, ny) not in dist:
                dist[(nx, ny)] = nd
                if nd > max_d:
                    max_d = nd
                q.append((nx, ny))
    inscribed_span = (2 * max_d - 0.5) * cell_xy
    return min(bbox_min_span, inscribed_span)


def _cluster_patch_stats(tri_records, cell_xy=2.0, cell_z=1.5):
    """Cluster downward triangles into connected 3D patches and measure per-patch area & true bridge span.

    Each item in tri_records is (pts, area).
    Returns list of dicts sorted by area descending:
        {"area": float, "min_span": float, "max_span": float, "z_avg": float}
    """
    if not tri_records:
        return []

    cell_to_tris = {}
    tri_cells = []
    for tidx, (pts, _area) in enumerate(tri_records):
        cset = _rasterize_triangle_cells(pts, cell_xy=cell_xy, cell_z=cell_z)
        tri_cells.append(cset)
        for c in cset:
            cell_to_tris.setdefault(c, []).append(tidx)

    visited = [False] * len(tri_records)
    neighbors_26 = [
        (dx, dy, dz)
        for dx in (-1, 0, 1)
        for dy in (-1, 0, 1)
        for dz in (-1, 0, 1)
    ]

    patches = []
    for start_idx in range(len(tri_records)):
        if visited[start_idx]:
            continue
        visited[start_idx] = True
        queue = deque([start_idx])
        visited_cells = set()
        patch_xy_cells = set()

        p_area = 0.0
        z_weighted = 0.0
        xmin = ymin = float("inf")
        xmax = ymax = float("-inf")

        while queue:
            cur = queue.popleft()
            pts, area = tri_records[cur]
            p_area += area
            z_tri = (pts[0][2] + pts[1][2] + pts[2][2]) / 3.0
            z_weighted += z_tri * area
            for p in pts:
                if p[0] < xmin:
                    xmin = p[0]
                if p[0] > xmax:
                    xmax = p[0]
                if p[1] < ymin:
                    ymin = p[1]
                if p[1] > ymax:
                    ymax = p[1]

            for cx, cy, cz in tri_cells[cur]:
                patch_xy_cells.add((cx, cy))
                for ox, oy, oz in neighbors_26:
                    nc = (cx + ox, cy + oy, cz + oz)
                    if nc in visited_cells:
                        continue
                    visited_cells.add(nc)
                    for nb in cell_to_tris.get(nc, ()):
                        if not visited[nb]:
                            visited[nb] = True
                            queue.append(nb)

        sx = max(xmax - xmin, 0.0)
        sy = max(ymax - ymin, 0.0)
        true_span = _inscribed_xy_span(patch_xy_cells, min(sx, sy), cell_xy=cell_xy)
        patches.append({
            "area": p_area,
            "min_span": true_span,
            "max_span": max(sx, sy),
            "z_avg": round(z_weighted / max(p_area, 1e-6), 1),
        })

    patches.sort(key=lambda p: p["area"], reverse=True)
    return patches


def analyze_facets_fdm(mesh, zmin):
    """Single-pass FDM printability analysis with connected-patch clustering for overhangs & bridges."""
    count = int(mesh.CountFacets)
    if count == 0:
        return {
            "bed_contact_area_mm2": 0.0,
            "contact_bounds": None,
            "overhang_45_area_mm2": 0.0,
            "overhang_55_area_mm2": 0.0,
            "significant_overhang_55_area_mm2": 0.0,
            "max_overhang_patch_area_mm2": 0.0,
            "flat_ceiling_area_mm2": 0.0,
            "unsupported_ceiling_area_mm2": 0.0,
            "max_bridge_span_mm": 0.0,
            "self_bridging_pockets_count": 0,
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

    bed_z_tol = zmin + 0.08
    # Standard bottom 45-deg chamfers are 0.8-1.2mm; ignore <=45-deg slopes in bottom 1.25mm band
    ignore_chamfer_45_z = zmin + 1.25
    ignore_steep_z = zmin + 0.30

    ceil_tris = []
    steep_non_ceil_tris = []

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

        if f_zmin > ignore_chamfer_45_z and nz < -0.7071:
            ov45_area += area

        if f_zmin > ignore_steep_z:
            if nz < -0.8192:
                ov55_area += area
                if nz >= -0.965:
                    steep_non_ceil_tris.append((pts, area))
            if nz < -0.965:
                ceil_area += area
                ceil_tris.append((pts, area))

    # Connected-patch analysis: separate tiny self-bridging magnet/screw holes (<10.5mm span) from real ceilings
    unsupported_ceil_area = 0.0
    max_bridge_span = 0.0
    self_bridging_count = 0
    unsupported_z_levels = []

    if ceil_area >= 20.0:
        ceil_patches = _cluster_patch_stats(ceil_tris, cell_xy=2.0, cell_z=1.2)
        for cp in ceil_patches:
            # Small pockets/grooves whose true 2D bridge span is <= 8.5mm (& <350mm2) or <=10.0mm (& <85mm2) self-bridge cleanly
            if cp["min_span"] <= 4.5 or (cp["min_span"] <= 8.5 and cp["area"] < 350.0) or (cp["min_span"] <= 10.0 and cp["area"] < 85.0):
                if cp["area"] >= 4.0:
                    self_bridging_count += 1
            elif cp["area"] >= 35.0:
                unsupported_ceil_area += cp["area"]
                if cp["min_span"] > max_bridge_span:
                    max_bridge_span = cp["min_span"]
                unsupported_z_levels.append(cp["z_avg"])

    merged_ceilings = []
    for z in sorted(unsupported_z_levels):
        if not merged_ceilings or abs(z - merged_ceilings[-1]) > 0.35:
            merged_ceilings.append(z)

    # Steep non-ceiling overhangs (>55 deg): ignore micro roof-arcs of small (<8mm) horizontal wall holes
    sig_ov55_area = unsupported_ceil_area
    max_ov_patch = unsupported_ceil_area
    if steep_non_ceil_tris and (ov55_area - ceil_area) >= 25.0:
        ov_patches = _cluster_patch_stats(steep_non_ceil_tris, cell_xy=1.8, cell_z=1.8)
        for op in ov_patches:
            if op["area"] >= 22.0 or op["max_span"] > 8.5:
                sig_ov55_area += op["area"]
                if op["area"] > max_ov_patch:
                    max_ov_patch = op["area"]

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
        "significant_overhang_55_area_mm2": round(sig_ov55_area, 1),
        "max_overhang_patch_area_mm2": round(max_ov_patch, 1),
        "flat_ceiling_area_mm2": round(ceil_area, 1),
        "unsupported_ceiling_area_mm2": round(unsupported_ceil_area, 1),
        "max_bridge_span_mm": round(max_bridge_span, 1),
        "self_bridging_pockets_count": self_bridging_count,
        "ceiling_z_levels_mm": merged_ceilings[:8],
        "total_surface_area_mm2": round(total_area, 1),
    }


def _compute_center_of_mass(shape, mesh, bb):
    """Safely compute 3D Center of Mass across B-Rep Solids, Compounds, and pure Meshes."""
    try:
        if shape is not None:
            if getattr(shape, "ShapeType", "") == "Solid":
                return shape.CenterOfMass
            if shape.Solids:
                tot_v = sum(abs(s.Volume) for s in shape.Solids)
                if tot_v > 1e-6:
                    return FreeCAD.Vector(
                        sum(s.CenterOfMass.x * abs(s.Volume) for s in shape.Solids) / tot_v,
                        sum(s.CenterOfMass.y * abs(s.Volume) for s in shape.Solids) / tot_v,
                        sum(s.CenterOfMass.z * abs(s.Volume) for s in shape.Solids) / tot_v,
                    )
        if mesh is not None and hasattr(mesh, "CenterOfGravity"):
            cog = mesh.CenterOfGravity
            if cog is not None:
                return cog
    except Exception:
        pass
    return bb.Center


def inspect_geometry(
    shape=None,
    mesh=None,
    file_path="<memory>",
    format_name=None,
    file_size_kb=None,
    expected_shells=None,
):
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

    vol_mm3 = abs(shape.Volume if shape is not None else mesh.Volume)
    vol_cm3 = vol_mm3 / 1000.0

    is_solid = bool(mesh.isSolid())
    components = int(mesh.countComponents())
    non_manifolds = bool(mesh.hasNonManifolds())
    self_intersections = bool(mesh.hasSelfIntersections())
    bad_orient = int(mesh.countNonUniformOrientedFacets())
    brep_valid = bool(shape.isValid()) if shape is not None else None

    fdm = analyze_facets_fdm(mesh, bb.ZMin)
    area_mm2 = fdm["total_surface_area_mm2"]

    # Shell-aware filament weight model (3 walls + 4 top/bottom layers ~= 0.95mm avg shell + 15% interior infill)
    if vol_mm3 > 1e-3 and area_mm2 > 1e-3:
        shell_frac = min(0.95, (area_mm2 * 0.95) / vol_mm3)
        eff_fill_ratio = shell_frac + (1.0 - shell_frac) * 0.15
    else:
        eff_fill_ratio = 0.38

    pla_solid_g = vol_cm3 * 1.24
    pla_typical_g = pla_solid_g * eff_fill_ratio
    petg_typical_g = vol_cm3 * 1.27 * eff_fill_ratio

    bed_pct = round(100.0 * fdm["bed_contact_area_mm2"] / footprint_mm2, 1)
    sig_ov55_pct = round(
        100.0 * fdm["significant_overhang_55_area_mm2"] / max(area_mm2, 1e-6), 1
    )

    stable_on_bed = True
    com = _compute_center_of_mass(shape, mesh, bb)
    cb = fdm["contact_bounds"]
    if cb is not None:
        cx0, cx1, cy0, cy1 = cb
        if not (cx0 - 1.0 <= com.x <= cx1 + 1.0 and cy0 - 1.0 <= com.y <= cy1 + 1.0):
            stable_on_bed = False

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
    if components > 1 and (expected_shells is None or components != int(expected_shells)):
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

    if fdm["unsupported_ceiling_area_mm2"] >= 40.0:
        lvls = ", ".join(f"{z:.1f}" for z in fdm["ceiling_z_levels_mm"])
        warnings.append(
            f"FLAT CEILING / BRIDGE ({fdm['unsupported_ceiling_area_mm2']:.0f} mm2, span ~{fdm['max_bridge_span_mm']:.1f}mm at Z={lvls} mm): Ensure bridge span <= 25mm or enable supports."
        )
    elif (fdm["significant_overhang_55_area_mm2"] - fdm["unsupported_ceiling_area_mm2"]) >= 50.0:
        warnings.append(
            f"STEEP OVERHANGS >55 deg ({fdm['significant_overhang_55_area_mm2']:.0f} mm2 / {sig_ov55_pct:.1f}%): Consider supports or 45 deg chamfers."
        )

    supports_needed = (
        fdm["max_bridge_span_mm"] > 28.0
        or (fdm["significant_overhang_55_area_mm2"] - fdm["unsupported_ceiling_area_mm2"]) >= 80.0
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
            "effective_fill_pct": round(eff_fill_ratio * 100.0, 1),
        },
        "fdm_printability": {
            "bed_contact_area_mm2": fdm["bed_contact_area_mm2"],
            "bed_contact_footprint_pct": bed_pct,
            "overhang_gt45_area_mm2": fdm["overhang_45_area_mm2"],
            "overhang_gt55_area_mm2": fdm["overhang_55_area_mm2"],
            "significant_overhang_gt55_area_mm2": fdm["significant_overhang_55_area_mm2"],
            "flat_ceiling_area_mm2": fdm["flat_ceiling_area_mm2"],
            "unsupported_ceiling_area_mm2": fdm["unsupported_ceiling_area_mm2"],
            "max_bridge_span_mm": fdm["max_bridge_span_mm"],
            "self_bridging_pockets_count": fdm["self_bridging_pockets_count"],
            "ceiling_z_levels_mm": fdm["ceiling_z_levels_mm"],
            "supports_likely_needed": supports_needed,
        },
        "geometry": {
            "facets": int(mesh.CountFacets),
            "points": int(mesh.CountPoints),
            "components": components,
            "expected_shells": int(expected_shells) if expected_shells is not None else None,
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


def inspect(path, expected_shells=None):
    info, shape, mesh = load_model(path)
    return inspect_geometry(
        shape=shape,
        mesh=mesh,
        file_path=info["file"],
        format_name=info["format"],
        file_size_kb=info["file_size_kb"],
        expected_shells=expected_shells,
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
    sb_tag = f" ({f['self_bridging_pockets_count']} small self-bridging)" if f.get("self_bridging_pockets_count") else ""
    print(
        f"  FDM    : bedContact={f['bed_contact_area_mm2']:.0f} mm2 ({f['bed_contact_footprint_pct']:.1f}% XY), "
        f"stable={r['stable_on_bed']}, overhang>45={f['overhang_gt45_area_mm2']:.0f} mm2, "
        f"overhang>55={f['significant_overhang_gt55_area_mm2']:.0f} mm2, "
        f"flatCeil={f['unsupported_ceiling_area_mm2']:.0f} mm2{sb_tag}"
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
    parser.add_argument("--expected-shells", type=int, default=None, help="Expected disconnected shell count for multi-part models")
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
            expected_shells=args.expected_shells,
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
