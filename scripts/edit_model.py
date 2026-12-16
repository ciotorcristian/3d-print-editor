r"""Non-destructive CLI editor, build-plate splitter, & format converter for 3D
printable files (STEP/STP, BREP, IGES, FCStd, STL, 3MF, OBJ) with built-in FDM
audit and optional 6-view preview rendering in a single run.

Usage:
    python scripts/run_freecad.py scripts/edit_model.py <input> <output> [options] [--preview out.png]
"""

import argparse
import math
import os
import sys

import FreeCAD
import Mesh
import MeshPart
import Part

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cad_helpers
import inspect_model
import render_preview

MESH_EXTS = inspect_model.MESH_EXTS
BREP_EXTS = inspect_model.BREP_EXTS


def parse_floats(val, count, name):
    parts = [float(x.strip()) for x in val.split(",")]
    if len(parts) != count:
        raise ValueError(f"{name} expects {count} comma-separated numbers, got: {val}")
    return parts


def parse_hole(val):
    parts = [x.strip() for x in val.split(",")]
    if len(parts) not in (5, 6):
        raise ValueError("--add-hole expects x,y,z,diameter,depth[,axis]")
    x, y, z, d, depth = [float(v) for v in parts[:5]]
    axis = parts[5].lower() if len(parts) == 6 else "z"
    if axis not in ("x", "y", "z"):
        raise ValueError(f"Invalid hole axis '{axis}'; expected x, y, or z.")
    return x, y, z, d, depth, axis


def rotate_mesh_around_center(mesh, rx, ry, rz):
    """Rotate mesh around BoundBox.Center consistently with B-Rep shape.rotate()."""
    c = mesh.BoundBox.Center
    mesh.translate(-c.x, -c.y, -c.z)
    if rx:
        mesh.rotate(math.radians(rx), 0.0, 0.0)
    if ry:
        mesh.rotate(0.0, math.radians(ry), 0.0)
    if rz:
        mesh.rotate(0.0, 0.0, math.radians(rz))
    mesh.translate(c.x, c.y, c.z)


def save_output(path, shape, mesh, linear_deflection=0.05, angular_deflection=0.10):
    ext = os.path.splitext(path)[1].lower()
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)

    if ext in (".step", ".stp"):
        if shape is None:
            shape = cad_helpers.mesh_to_solid(mesh)
        shape.exportStep(path)
        return shape, mesh

    if ext in (".brep", ".brp"):
        if shape is None:
            shape = cad_helpers.mesh_to_solid(mesh)
        shape.exportBrep(path)
        return shape, mesh

    if ext == ".3mf":
        mesh = cad_helpers.write_3mf(
            path,
            shape=shape,
            mesh=mesh,
            linear_deflection=linear_deflection,
            angular_deflection=angular_deflection,
        )
        return shape, mesh

    if ext in MESH_EXTS:
        if shape is not None and mesh is None:
            mesh = MeshPart.meshFromShape(
                Shape=shape,
                LinearDeflection=linear_deflection,
                AngularDeflection=angular_deflection,
                Relative=False,
            )
        mesh.write(path)
        return shape, mesh

    raise ValueError(f"Unsupported output extension: {ext}")


def main():
    p = argparse.ArgumentParser(description="Edit, split, & convert 3D printable models.")
    p.add_argument("input", help="Input file (STEP, FCStd, STL, 3MF, OBJ, BREP)")
    p.add_argument("output", help="Output file (STEP, STL, 3MF, OBJ, BREP) — never overwrite original!")
    p.add_argument("--also-export", action="append", default=[], help="Additional output path(s), e.g. .step / .3mf")
    p.add_argument("--scale", type=float, help="Uniform scale factor (e.g., 1.1)")
    p.add_argument("--scale-xyz", help="Non-uniform scale sx,sy,sz (e.g., 1.0,1.2,0.8)")
    p.add_argument("--rotate", help="Rotate degrees rx,ry,rz around BoundBox center")
    p.add_argument("--mirror", choices=["x", "y", "z"], help="Mirror across YZ(x), XZ(y), or XY(z) plane")
    p.add_argument("--cut-z-min", type=float, help="Trim away geometry below Z=value (mm)")
    p.add_argument("--cut-z-max", type=float, help="Trim away geometry above Z=value (mm)")
    p.add_argument("--add-hole", action="append", default=[], help="Drill hole: x,y,z,diameter,depth[,axis=z]")
    p.add_argument("--add-box-cut", action="append", default=[], help="Cut box pocket: x,y,z,dx,dy,dz")
    p.add_argument("--split-x", nargs="?", const="mid", help="Split part along X (optional X mm, default midpoint) with alignment pins")
    p.add_argument("--split-y", nargs="?", const="mid", help="Split part along Y (optional Y mm, default midpoint) with alignment pins")
    p.add_argument("--pin-dia", type=float, default=4.0, help="Alignment pin diameter mm for --split-x/--split-y (default 4.0)")
    p.add_argument("--repair", action="store_true", help="Run mesh repair / hole fill / normal fix")
    p.add_argument("--place-on-bed", action="store_true", help="Translate so ZMin = 0.0 mm")
    p.add_argument("--center-xy", action="store_true", help="Center X and Y around 0.0 mm")
    p.add_argument("--to-solid", action="store_true", help="Convert input mesh to B-Rep solid")
    p.add_argument("--deflection", type=float, default=0.05, help="STL/3MF linear deflection mm (default 0.05)")
    p.add_argument("--expected-shells", type=int, default=None, help="Expected shell count for multi-part outputs")
    p.add_argument("--preview", help="Render 6-view preview PNG of final edited model in the same run")
    p.add_argument("--no-audit", action="store_true", help="Skip automatic post-edit FDM audit printout")
    args = p.parse_args()

    all_targets = [args.output] + list(args.also_export)
    in_abs = os.path.abspath(args.input)
    for tgt in all_targets:
        if in_abs == os.path.abspath(tgt):
            print("ERROR: Refusing to overwrite input file in place. Write to <name>_edited.<ext>.", file=sys.stderr)
            sys.exit(1)

    in_ext = os.path.splitext(args.input)[1].lower()
    out_exts = [os.path.splitext(x)[1].lower() for x in all_targets]

    shape = None
    mesh = None

    if in_ext in BREP_EXTS or in_ext == ".fcstd":
        _, shape, mesh_tmp = inspect_model.load_model(args.input)
        if shape is None:
            mesh = mesh_tmp
    elif in_ext in MESH_EXTS:
        mesh = Mesh.Mesh(args.input)
        if args.repair:
            mesh = cad_helpers.repair_mesh(mesh)
    else:
        print(f"ERROR: Unsupported input format: {in_ext}", file=sys.stderr)
        sys.exit(1)

    needs_brep = (
        args.to_solid
        or args.cut_z_min is not None
        or args.cut_z_max is not None
        or bool(args.add_hole)
        or bool(args.add_box_cut)
        or args.split_x is not None
        or args.split_y is not None
        or any(e in BREP_EXTS for e in out_exts)
    )

    if shape is None and needs_brep:
        print(f"[CONVERT] Mesh ({mesh.CountFacets} facets, {mesh.countComponents()} shell(s)) -> B-Rep solid...")
        shape = cad_helpers.mesh_to_solid(mesh)
        mesh = None

    if args.scale is not None or args.scale_xyz is not None:
        if args.scale is not None:
            sx = sy = sz = args.scale
        else:
            sx, sy, sz = parse_floats(args.scale_xyz, 3, "--scale-xyz")
        mat = FreeCAD.Matrix()
        mat.scale(sx, sy, sz)
        if shape is not None:
            shape = shape.transformGeometry(mat)
        else:
            mesh.transform(mat)

    if args.rotate is not None:
        rx, ry, rz = parse_floats(args.rotate, 3, "--rotate")
        if shape is not None:
            if rx:
                shape.rotate(shape.BoundBox.Center, FreeCAD.Vector(1, 0, 0), rx)
            if ry:
                shape.rotate(shape.BoundBox.Center, FreeCAD.Vector(0, 1, 0), ry)
            if rz:
                shape.rotate(shape.BoundBox.Center, FreeCAD.Vector(0, 0, 1), rz)
        else:
            rotate_mesh_around_center(mesh, rx, ry, rz)

    if args.mirror is not None:
        normal = {"x": FreeCAD.Vector(1, 0, 0), "y": FreeCAD.Vector(0, 1, 0), "z": FreeCAD.Vector(0, 0, 1)}[args.mirror]
        if shape is not None:
            shape = shape.mirror(shape.BoundBox.Center, normal)
        else:
            c = mesh.BoundBox.Center
            mesh.translate(-c.x, -c.y, -c.z)
            mat = FreeCAD.Matrix()
            mat.scale(-1 if args.mirror == "x" else 1, -1 if args.mirror == "y" else 1, -1 if args.mirror == "z" else 1)
            mesh.transform(mat)
            mesh.flipNormals()
            mesh.translate(c.x, c.y, c.z)

    if args.cut_z_min is not None:
        bb = shape.BoundBox
        pad = 20.0
        keep = Part.makeBox(
            bb.XLength + 2 * pad,
            bb.YLength + 2 * pad,
            max(bb.ZMax - args.cut_z_min + pad, 1.0),
            FreeCAD.Vector(bb.XMin - pad, bb.YMin - pad, args.cut_z_min),
        )
        shape = shape.common(keep)

    if args.cut_z_max is not None:
        bb = shape.BoundBox
        pad = 20.0
        keep = Part.makeBox(
            bb.XLength + 2 * pad,
            bb.YLength + 2 * pad,
            max(args.cut_z_max - bb.ZMin + pad, 1.0),
            FreeCAD.Vector(bb.XMin - pad, bb.YMin - pad, bb.ZMin - pad),
        )
        shape = shape.common(keep)

    cutters = []
    for hole_spec in args.add_hole:
        x, y, z, d, depth, axis = parse_hole(hole_spec)
        vec = {"x": FreeCAD.Vector(1, 0, 0), "y": FreeCAD.Vector(0, 1, 0), "z": FreeCAD.Vector(0, 0, 1)}[axis]
        cutters.append(Part.makeCylinder(d / 2.0, depth, FreeCAD.Vector(x, y, z), vec))

    for box_spec in args.add_box_cut:
        x, y, z, dx, dy, dz = parse_floats(box_spec, 6, "--add-box-cut")
        cutters.append(Part.makeBox(dx, dy, dz, FreeCAD.Vector(x, y, z)))

    if cutters:
        shape = cad_helpers.cut_all(shape, cutters)

    bb = shape.optimalBoundingBox(False) if shape is not None else mesh.BoundBox
    tx = -((bb.XMin + bb.XMax) / 2.0) if args.center_xy else 0.0
    ty = -((bb.YMin + bb.YMax) / 2.0) if args.center_xy else 0.0
    tz = -bb.ZMin if args.place_on_bed else 0.0
    if abs(tx) > 1e-6 or abs(ty) > 1e-6 or abs(tz) > 1e-6:
        if shape is not None:
            shape.translate(FreeCAD.Vector(tx, ty, tz))
        else:
            mesh.translate(tx, ty, tz)

    expected_shells = args.expected_shells
    both_halves_fit_256 = False

    if args.split_x is not None or args.split_y is not None:
        sp_axis = "x" if args.split_x is not None else "y"
        raw_val = args.split_x if sp_axis == "x" else args.split_y
        cut_pos = None if raw_val == "mid" else float(raw_val)
        part_a, part_b = cad_helpers.split_with_pins(shape, axis=sp_axis, cut_pos=cut_pos, pin_d=args.pin_dia)

        mesh_a_cache = None
        mesh_b_cache = None
        saved_halves = []
        for target_p in all_targets:
            base, ext = os.path.splitext(target_p)
            path_a = f"{base}_partA{ext}"
            path_b = f"{base}_partB{ext}"
            _, mesh_a_cache = save_output(path_a, part_a, mesh_a_cache, linear_deflection=args.deflection)
            _, mesh_b_cache = save_output(path_b, part_b, mesh_b_cache, linear_deflection=args.deflection)
            saved_halves.extend([path_a, path_b])
        print(f"[SAVED SPLIT] {', '.join(saved_halves)}")

        bba, bbb = part_a.BoundBox, part_b.BoundBox
        both_halves_fit_256 = (
            inspect_model.fits_plate(bba.XLength, bba.YLength, bba.ZLength, (256.0, 256.0, 256.0))
            and inspect_model.fits_plate(bbb.XLength, bbb.YLength, bbb.ZLength, (256.0, 256.0, 256.0))
        )

        shift = FreeCAD.Vector(15.0, 0, 0) if sp_axis == "x" else FreeCAD.Vector(0, 15.0, 0)
        pb_vis = part_b.copy()
        pb_vis.translate(shift)
        vis_comp = Part.makeCompound([part_a, pb_vis])
        vis_mesh = MeshPart.meshFromShape(
            Shape=vis_comp, LinearDeflection=args.deflection, AngularDeflection=0.10, Relative=False
        )
        for target_p in all_targets:
            save_output(target_p, vis_comp, vis_mesh, linear_deflection=args.deflection)
        shape, mesh = vis_comp, vis_mesh
        if expected_shells is None:
            expected_shells = len(vis_comp.Solids)
    else:
        out_mesh_cache = mesh
        for out_path in all_targets:
            shape, out_mesh_cache = save_output(out_path, shape, out_mesh_cache, linear_deflection=args.deflection)
        mesh = out_mesh_cache
        print(f"[SAVED] {', '.join(all_targets)}")

    report = None
    if not args.no_audit or args.preview:
        report = inspect_model.inspect_geometry(
            shape=shape,
            mesh=mesh,
            file_path=args.output,
            expected_shells=expected_shells,
        )
        if both_halves_fit_256:
            report["plate_fit"]["A1_P1_X1_256"] = True
            report["plate_fit"]["A1_P1_X1_256_diagonal45"] = True
            report["warnings"] = [
                w for w in report["warnings"]
                if "256mm" not in w and "256x256" not in w
            ]
        if not args.no_audit:
            inspect_model.print_report(report)

    if args.preview:
        render_preview.render_from_loaded(
            input_path=args.output,
            output_path=args.preview,
            shape=shape,
            mesh=mesh,
            report=report,
        )


if __name__ == "__main__":
    main()
