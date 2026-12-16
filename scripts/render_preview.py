r"""Render a token-optimized 6-view (1200x776) shaded engineering contact sheet:
  1. ISO Front-Right (+X,-Y,+Z) with Z=0 bed grid & RGB XYZ axis triad
  2. ISO Rear-Left   (-X,+Y,+Z) with Z=0 bed grid
  3. TOP (+Z, XY)    orthographic with X/Y coordinate bounds
  4. BOTTOM (-Z)     orthographic highlighting Z=0 bed contact faces in green
  5. FRONT (-Y, XZ)  orthographic elevation
  6. MID SECTION     3D cutaway showing internal wall & floor thicknesses in amber

Usage:
    python scripts/run_freecad.py scripts/render_preview.py <input_file> <output.png> [--section-axis auto|x|y] [--section-pos MM]
"""

import argparse
import math
import os
import shutil
import sys
import tempfile

import FreeCAD
import Mesh
import MeshPart
import Part
import vtk
from PIL import Image, ImageDraw, ImageFont

if hasattr(vtk, "vtkLogger"):
    vtk.vtkLogger.SetStderrVerbosity(vtk.vtkLogger.VERBOSITY_WARNING)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import inspect_model


FONT_CANDIDATES = (
    # Windows
    r"C:\Windows\Fonts\segoeuib.ttf",
    r"C:\Windows\Fonts\arialbd.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    # macOS
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    # Linux
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
)


def _fmt_int_coord(val):
    iv = int(round(val))
    return "0" if iv == 0 else str(iv)


def _text_width(draw, text, font):
    try:
        bbox = draw.textbbox((0, 0), text, font=font)
        return bbox[2] - bbox[0]
    except Exception:
        return len(text) * 7


def _truncate_to_width(draw, text, font, max_px):
    if _text_width(draw, text, font) <= max_px:
        return text
    ell = "..."
    lo, hi = 0, len(text)
    best = ell
    while lo <= hi:
        mid = (lo + hi) // 2
        cand = text[:mid].rstrip() + ell
        if _text_width(draw, cand, font) <= max_px:
            best = cand
            lo = mid + 1
        else:
            hi = mid - 1
    return best


def make_bed_grid_actor(bb):
    cx = (bb.XMin + bb.XMax) / 2.0
    cy = (bb.YMin + bb.YMax) / 2.0
    span = max(bb.XLength, bb.YLength, 40.0) * 1.40
    step = 10.0 if span <= 150.0 else (20.0 if span <= 300.0 else 50.0)
    half = math.ceil((span / 2.0) / step) * step

    pts = vtk.vtkPoints()
    lines = vtk.vtkCellArray()
    idx = 0
    x = cx - half
    while x <= cx + half + 1e-3:
        pts.InsertNextPoint(x, cy - half, 0.0)
        pts.InsertNextPoint(x, cy + half, 0.0)
        line = vtk.vtkLine()
        line.GetPointIds().SetId(0, idx)
        line.GetPointIds().SetId(1, idx + 1)
        lines.InsertNextCell(line)
        idx += 2
        x += step

    y = cy - half
    while y <= cy + half + 1e-3:
        pts.InsertNextPoint(cx - half, y, 0.0)
        pts.InsertNextPoint(cx + half, y, 0.0)
        line = vtk.vtkLine()
        line.GetPointIds().SetId(0, idx)
        line.GetPointIds().SetId(1, idx + 1)
        lines.InsertNextCell(line)
        idx += 2
        y += step

    poly = vtk.vtkPolyData()
    poly.SetPoints(pts)
    poly.SetLines(lines)
    mapper = vtk.vtkPolyDataMapper()
    mapper.SetInputData(poly)
    actor = vtk.vtkActor()
    actor.SetMapper(mapper)
    actor.GetProperty().SetColor(0.82, 0.85, 0.89)
    actor.GetProperty().SetLineWidth(1.0)
    return actor


def make_xyz_triad_actors(bb):
    """Build crisp RGB (+X=Red, +Y=Green, +Z=Blue) axis arrows near front-left corner."""
    L = max(bb.XLength, bb.YLength, bb.ZLength, 20.0) * 0.24
    ox = bb.XMin - L * 0.45
    oy = bb.YMin - L * 0.38
    oz = max(bb.ZMin, 0.0)

    axes = [
        ((ox + L, oy, oz), (0.88, 0.20, 0.20), "X"),
        ((ox, oy + L, oz), (0.15, 0.68, 0.34), "Y"),
        ((ox, oy, oz + L), (0.18, 0.44, 0.88), "Z"),
    ]
    actors = []
    for end_pt, col, label in axes:
        line_src = vtk.vtkLineSource()
        line_src.SetPoint1(ox, oy, oz)
        line_src.SetPoint2(*end_pt)
        mapper = vtk.vtkPolyDataMapper()
        mapper.SetInputConnection(line_src.GetOutputPort())
        act = vtk.vtkActor()
        act.SetMapper(mapper)
        act.GetProperty().SetColor(*col)
        act.GetProperty().SetLineWidth(2.6)
        actors.append(act)

        txt = vtk.vtkVectorText()
        txt.SetText(label)
        tmap = vtk.vtkPolyDataMapper()
        tmap.SetInputConnection(txt.GetOutputPort())
        tact = vtk.vtkFollower()
        tact.SetMapper(tmap)
        s = L * 0.22
        tact.SetScale(s, s, s)
        tact.SetPosition(end_pt[0], end_pt[1], end_pt[2])
        tact.GetProperty().SetColor(*col)
        actors.append(tact)
    return actors


def make_bed_contact_polydata(poly_data, zmin):
    """Extract triangles lying on Z ~= ZMin facing downward so bottom bed contact lights up green."""
    out_pts = vtk.vtkPoints()
    out_polys = vtk.vtkCellArray()
    src_pts = poly_data.GetPoints()
    if src_pts is None:
        return None
    out_pts.DeepCopy(src_pts)

    z_tol = zmin + 0.08
    n_cells = poly_data.GetNumberOfCells()
    id_list = vtk.vtkIdList()
    added = 0
    for cid in range(n_cells):
        poly_data.GetCellPoints(cid, id_list)
        if id_list.GetNumberOfIds() != 3:
            continue
        p0 = out_pts.GetPoint(id_list.GetId(0))
        p1 = out_pts.GetPoint(id_list.GetId(1))
        p2 = out_pts.GetPoint(id_list.GetId(2))
        if p0[2] <= z_tol and p1[2] <= z_tol and p2[2] <= z_tol:
            ux, uy = p1[0] - p0[0], p1[1] - p0[1]
            vx, vy = p2[0] - p0[0], p2[1] - p0[1]
            cz = ux * vy - uy * vx
            if cz < -1e-7:
                out_polys.InsertNextCell(id_list)
                added += 1

    if added == 0:
        return None
    bed_pd = vtk.vtkPolyData()
    bed_pd.SetPoints(out_pts)
    bed_pd.SetPolys(out_polys)
    return bed_pd


def _measure_cut_contour_length(reader, origin, normal):
    """Measure total 3D cut-contour perimeter length to avoid slicing through solid ribs between pockets."""
    plane = vtk.vtkPlane()
    plane.SetOrigin(*origin)
    plane.SetNormal(*normal)
    cutter = vtk.vtkCutter()
    cutter.SetCutFunction(plane)
    cutter.SetInputConnection(reader.GetOutputPort())
    cutter.Update()
    pd = cutter.GetOutput()
    if pd is None or pd.GetNumberOfCells() == 0:
        return 0.0
    pts = pd.GetPoints()
    id_list = vtk.vtkIdList()
    total_len = 0.0
    for cid in range(pd.GetNumberOfCells()):
        pd.GetCellPoints(cid, id_list)
        n_ids = id_list.GetNumberOfIds()
        for k in range(n_ids - 1):
            p0 = pts.GetPoint(id_list.GetId(k))
            p1 = pts.GetPoint(id_list.GetId(k + 1))
            total_len += math.sqrt(
                (p1[0] - p0[0]) ** 2 + (p1[1] - p0[1]) ** 2 + (p1[2] - p0[2]) ** 2
            )
    return total_len


def _choose_section_position(reader, bb, use_x_cut, section_pos=None):
    """Select section plane position; auto-shifts off solid mid-ribs on even-numbered pocket grids."""
    cx = (bb.XMin + bb.XMax) / 2.0
    cy = (bb.YMin + bb.YMax) / 2.0
    cz = (bb.ZMin + bb.ZMax) / 2.0

    if section_pos is not None:
        return float(section_pos)

    umin = bb.XMin if use_x_cut else bb.YMin
    span = bb.XLength if use_x_cut else bb.YLength
    normal = (1.0, 0.0, 0.0) if use_x_cut else (0.0, 1.0, 0.0)
    mid_pos = cx if use_x_cut else cy

    if span < 8.0:
        return mid_pos

    def _len_at(pos):
        orig = (pos, cy, cz) if use_x_cut else (cx, pos, cz)
        return _measure_cut_contour_length(reader, orig, normal)

    len_mid = _len_at(mid_pos)
    best_pos = mid_pos
    best_len = len_mid
    for frac in (0.375, 0.625):
        cand_pos = umin + span * frac
        cand_len = _len_at(cand_pos)
        # Only shift away from midpoint if an offset cut reveals >=18% more internal contour detail
        if cand_len > max(best_len, len_mid * 1.18):
            best_len = cand_len
            best_pos = cand_pos
    return best_pos


def add_three_point_lights(ren):
    ren.AutomaticLightCreationOff()
    for pos, intensity in [
        ((1.2, -1.4, 1.8), 0.90),
        ((-1.5, 1.0, 1.2), 0.50),
        ((0.0, 1.8, -0.8), 0.32),
    ]:
        light = vtk.vtkLight()
        light.SetLightTypeToCameraLight()
        light.SetPosition(*pos)
        light.SetIntensity(intensity)
        ren.AddLight(light)


def add_cad_mesh_actors(ren, poly_port, base_color=(0.24, 0.56, 0.78)):
    normals = vtk.vtkPolyDataNormals()
    normals.SetInputConnection(poly_port)
    normals.SetFeatureAngle(34.0)
    normals.SplittingOn()
    normals.ConsistencyOn()
    normals.AutoOrientNormalsOff()
    normals.Update()

    mapper = vtk.vtkPolyDataMapper()
    mapper.SetInputConnection(normals.GetOutputPort())
    mapper.ScalarVisibilityOff()

    actor = vtk.vtkActor()
    actor.SetMapper(mapper)
    prop = actor.GetProperty()
    prop.SetColor(*base_color)
    prop.SetAmbient(0.23)
    prop.SetDiffuse(0.75)
    prop.SetSpecular(0.24)
    prop.SetSpecularPower(28.0)
    ren.AddActor(actor)

    feat = vtk.vtkFeatureEdges()
    feat.SetInputConnection(poly_port)
    feat.BoundaryEdgesOn()
    feat.FeatureEdgesOn()
    feat.SetFeatureAngle(32.0)
    feat.ManifoldEdgesOff()
    feat.NonManifoldEdgesOn()
    feat_mapper = vtk.vtkPolyDataMapper()
    feat_mapper.SetInputConnection(feat.GetOutputPort())
    feat_mapper.ScalarVisibilityOff()
    feat_actor = vtk.vtkActor()
    feat_actor.SetMapper(feat_mapper)
    feat_actor.GetProperty().SetColor(0.10, 0.22, 0.34)
    feat_actor.GetProperty().SetLineWidth(1.15)
    ren.AddActor(feat_actor)


def render_view(reader, bb, view_cfg, width, height, tmp_png, bed_pd=None):
    rw = vtk.vtkRenderWindow()
    rw.SetOffScreenRendering(1)
    rw.SetSize(width, height)
    rw.SetMultiSamples(4)

    ren = vtk.vtkRenderer()
    ren.SetBackground(0.965, 0.975, 0.988)
    rw.AddRenderer(ren)

    followers = []

    if view_cfg.get("section_plane") is not None:
        origin, normal = view_cfg["section_plane"]
        plane = vtk.vtkPlane()
        plane.SetOrigin(*origin)
        plane.SetNormal(*normal)
        planes = vtk.vtkPlaneCollection()
        planes.AddItem(plane)

        clipper = vtk.vtkClipClosedSurface()
        clipper.SetInputConnection(reader.GetOutputPort())
        clipper.SetClippingPlanes(planes)
        clipper.GenerateClipFaceOutputOn()
        clipper.SetScalarModeToNone()
        clipper.Update()

        add_cad_mesh_actors(ren, clipper.GetOutputPort())

        cap_pd = clipper.GetClipFaceOutput()
        if cap_pd is not None and cap_pd.GetNumberOfCells() > 0:
            cap_map = vtk.vtkPolyDataMapper()
            cap_map.SetInputData(cap_pd)
            cap_map.ScalarVisibilityOff()
            cap_act = vtk.vtkActor()
            cap_act.SetMapper(cap_map)
            cap_act.SetPosition(-normal[0] * 0.04, -normal[1] * 0.04, -normal[2] * 0.04)
            cap_act.GetProperty().SetColor(0.95, 0.56, 0.14)
            cap_act.GetProperty().SetAmbient(0.35)
            cap_act.GetProperty().SetDiffuse(0.75)
            ren.AddActor(cap_act)

        cutter = vtk.vtkCutter()
        cutter.SetCutFunction(plane)
        cutter.SetInputConnection(reader.GetOutputPort())
        cut_map = vtk.vtkPolyDataMapper()
        cut_map.SetInputConnection(cutter.GetOutputPort())
        cut_map.ScalarVisibilityOff()
        cut_act = vtk.vtkActor()
        cut_act.SetMapper(cut_map)
        cut_act.GetProperty().SetColor(0.62, 0.22, 0.04)
        cut_act.GetProperty().SetLineWidth(2.2)
        ren.AddActor(cut_act)
    else:
        add_cad_mesh_actors(ren, reader.GetOutputPort())

    if view_cfg.get("highlight_bed", False) and bed_pd is not None:
        bed_map = vtk.vtkPolyDataMapper()
        bed_map.SetInputData(bed_pd)
        bed_map.ScalarVisibilityOff()
        bed_act = vtk.vtkActor()
        bed_act.SetMapper(bed_map)
        bed_act.SetPosition(0.0, 0.0, -0.03)
        bed_act.GetProperty().SetColor(0.14, 0.74, 0.44)
        bed_act.GetProperty().SetAmbient(0.35)
        bed_act.GetProperty().SetDiffuse(0.75)
        ren.AddActor(bed_act)

    if view_cfg.get("show_grid", False):
        ren.AddActor(make_bed_grid_actor(bb))

    if view_cfg.get("show_triad", False):
        for act in make_xyz_triad_actors(bb):
            ren.AddActor(act)
            if isinstance(act, vtk.vtkFollower):
                followers.append(act)

    add_three_point_lights(ren)

    cx = (bb.XMin + bb.XMax) / 2.0
    cy = (bb.YMin + bb.YMax) / 2.0
    cz = (bb.ZMin + bb.ZMax) / 2.0
    diag = max(math.sqrt(bb.XLength ** 2 + bb.YLength ** 2 + bb.ZLength ** 2), 10.0)

    cam = ren.GetActiveCamera()
    cam.SetFocalPoint(cx, cy, cz)
    dx, dy, dz = view_cfg["dir"]
    dist = diag * 2.2
    cam.SetPosition(cx + dx * dist, cy + dy * dist, cz + dz * dist)
    cam.SetViewUp(*view_cfg["up"])
    if view_cfg.get("parallel", False):
        cam.ParallelProjectionOn()

    if view_cfg.get("show_triad", False):
        pad = max(bb.XLength, bb.YLength, bb.ZLength, 20.0) * 0.14
        ren.ResetCamera(bb.XMin - pad, bb.XMax, bb.YMin - pad, bb.YMax, bb.ZMin, bb.ZMax)
    else:
        ren.ResetCamera(bb.XMin, bb.XMax, bb.YMin, bb.YMax, bb.ZMin, bb.ZMax)
    cam.Zoom(view_cfg.get("zoom", 1.06))

    for flw in followers:
        flw.SetCamera(cam)

    rw.Render()
    w2i = vtk.vtkWindowToImageFilter()
    w2i.SetInput(rw)
    w2i.Update()

    writer = vtk.vtkPNGWriter()
    writer.SetFileName(tmp_png)
    writer.SetInputConnection(w2i.GetOutputPort())
    writer.Write()
    return Image.open(tmp_png).convert("RGB")


def load_font(size):
    for path in FONT_CANDIDATES:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                pass
    return ImageFont.load_default()


def render_from_loaded(
    input_path,
    output_path,
    shape=None,
    mesh=None,
    report=None,
    section_axis="auto",
    section_pos=None,
):
    tmp_dir = tempfile.mkdtemp(prefix="fc_preview_")
    try:
        caller_supplied_geom = (mesh is not None) or (shape is not None)
        if mesh is None and shape is None:
            _, shape, mesh = inspect_model.load_model(input_path)
        elif mesh is None:
            mesh = MeshPart.meshFromShape(
                Shape=shape, LinearDeflection=0.08, AngularDeflection=0.15, Relative=False
            )

        if report is None:
            report = inspect_model.inspect_geometry(shape=shape, mesh=mesh, file_path=input_path)

        # Always serialize in-memory mesh when shape/mesh was supplied so edits never render a stale disk STL
        if (not caller_supplied_geom) and os.path.exists(input_path) and os.path.splitext(input_path)[1].lower() == ".stl":
            stl_path = input_path
        else:
            stl_path = os.path.join(tmp_dir, "preview.stl")
            mesh.write(stl_path)

        bb = shape.optimalBoundingBox(False) if shape is not None else mesh.BoundBox
        reader = vtk.vtkSTLReader()
        reader.SetFileName(stl_path)
        reader.Update()
        poly_data = reader.GetOutput()
        bed_pd = make_bed_contact_polydata(poly_data, bb.ZMin)

        cx = (bb.XMin + bb.XMax) / 2.0
        cy = (bb.YMin + bb.YMax) / 2.0
        cz = (bb.ZMin + bb.ZMax) / 2.0

        use_x_cut = (bb.XLength >= bb.YLength) if section_axis == "auto" else (section_axis == "x")
        cut_coord = _choose_section_position(reader, bb, use_x_cut, section_pos=section_pos)
        if use_x_cut:
            sec_plane = ((cut_coord, cy, cz), (1.0, 0.0, 0.0))
            sec_dir = (-0.95, -0.58, 0.42)
            sec_label = f"SECTION X={cut_coord:.1f}mm (amber = cut wall/floor)"
        else:
            sec_plane = ((cx, cut_coord, cz), (0.0, 1.0, 0.0))
            sec_dir = (0.58, -0.95, 0.42)
            sec_label = f"SECTION Y={cut_coord:.1f}mm (amber = cut wall/floor)"

        warnings_list = report.get("warnings") or []
        tile_w, tile_h = 392, 350
        header_h = 78 if warnings_list else 58
        gap = 6

        bed_pct = report["fdm_printability"]["bed_contact_footprint_pct"]
        x0_s, x1_s = _fmt_int_coord(bb.XMin), _fmt_int_coord(bb.XMax)
        y0_s, y1_s = _fmt_int_coord(bb.YMin), _fmt_int_coord(bb.YMax)
        views = [
            {
                "label": "1. ISO FRONT-RIGHT (+X=Red, +Y=Grn, +Z=Blu)",
                "dir": (1.0, -1.1, 0.82),
                "up": (0, 0, 1),
                "show_grid": True,
                "show_triad": True,
                "zoom": 1.08,
            },
            {
                "label": "2. ISO REAR-LEFT",
                "dir": (-1.0, 1.1, 0.76),
                "up": (0, 0, 1),
                "show_grid": True,
                "zoom": 1.10,
            },
            {
                "label": f"3. TOP (+Z | X:{x0_s}..{x1_s}, Y:{y0_s}..{y1_s})",
                "dir": (0.0, 0.0, 1.0),
                "up": (0, 1, 0),
                "parallel": True,
                "zoom": 1.07,
            },
            {
                "label": f"4. BOTTOM BED (-Z | Z=0 contact {bed_pct:.0f}% in green)",
                "dir": (0.0, 0.0, -1.0),
                "up": (0, -1, 0),
                "parallel": True,
                "highlight_bed": True,
                "zoom": 1.07,
            },
            {
                "label": f"5. FRONT (-Y | {bb.XLength:.1f} x {bb.ZLength:.1f} mm)",
                "dir": (0.0, -1.0, 0.0),
                "up": (0, 0, 1),
                "parallel": True,
                "zoom": 1.07,
            },
            {
                "label": f"6. {sec_label}",
                "dir": sec_dir,
                "up": (0, 0, 1),
                "section_plane": sec_plane,
                "zoom": 1.10,
            },
        ]

        canvas_w = tile_w * 3 + gap * 4
        canvas_h = header_h + tile_h * 2 + gap * 3
        canvas = Image.new("RGB", (canvas_w, canvas_h), (228, 233, 240))
        draw = ImageDraw.Draw(canvas)

        draw.rectangle([0, 0, canvas_w, header_h], fill=(20, 30, 44))
        title_font = load_font(17)
        sub_font = load_font(13)
        label_font = load_font(12)

        fname = os.path.basename(input_path)
        g = report["geometry"]
        w = report["weight_estimate_g"]
        is_solid = g["is_solid_watertight"]
        shells = g["components"]
        shell_word = "shell" if shells == 1 else "shells"

        draw.text((14, 7), f"3D Print Audit & Preview: {fname}", fill=(255, 255, 255), font=title_font)

        if is_solid and report["on_bed_z0"] and not warnings_list:
            badge_txt = f"PRINT-READY ({shells} {shell_word})"
            badge_col = (110, 231, 183)
        elif is_solid and report["on_bed_z0"]:
            note_word = "note" if len(warnings_list) == 1 else "notes"
            badge_txt = f"WATERTIGHT ({len(warnings_list)} {note_word})"
            badge_col = (253, 224, 71)
        else:
            badge_txt = "CHECK WARNINGS!"
            badge_col = (252, 165, 165)

        bed_txt = "Z=0 OK" if report["on_bed_z0"] else f"ZMin={bb.ZMin:.1f}mm!"
        meta = (
            f"{bb.XLength:.1f} x {bb.YLength:.1f} x {bb.ZLength:.1f} mm  |  "
            f"Vol: {report['volume_cm3']:.1f} cm3 (~{w['pla_typical_15pct_infill']:.0f}g PLA)  |  "
            f"Bed: {report['fdm_printability']['bed_contact_area_mm2']:.0f} mm2 ({bed_pct:.0f}%)  |  "
            f"Facets: {g['facets']:,}  |  {bed_txt}"
        )
        draw.text((14, 33), meta, fill=(203, 213, 225), font=sub_font)
        badge_x = max(canvas_w - _text_width(draw, badge_txt, sub_font) - 16, 760)
        draw.text((badge_x, 10 if warnings_list else 19), badge_txt, fill=badge_col, font=sub_font)

        if warnings_list:
            extra = f" (+{len(warnings_list) - 1} more)" if len(warnings_list) > 1 else ""
            raw_warn = f"Note: {warnings_list[0]}{extra}"
            warn_txt = _truncate_to_width(draw, raw_warn, label_font, canvas_w - 28)
            draw.text((14, 56), warn_txt, fill=badge_col, font=label_font)

        for idx, vcfg in enumerate(views):
            col_idx = idx % 3
            row_idx = idx // 3
            px = gap + col_idx * (tile_w + gap)
            py = header_h + gap + row_idx * (tile_h + gap)
            tmp_png = os.path.join(tmp_dir, f"v{idx}.png")
            img = render_view(reader, bb, vcfg, tile_w, tile_h, tmp_png, bed_pd=bed_pd)
            canvas.paste(img, (px, py))

            lbl = _truncate_to_width(draw, vcfg["label"], label_font, tile_w - 28)
            pill_w = min(tile_w - 14, _text_width(draw, lbl, label_font) + 14)
            draw.rectangle([px + 7, py + 7, px + 7 + pill_w, py + 27], fill=(20, 30, 44))
            draw.text((px + 14, py + 9), lbl, fill=(241, 245, 249), font=label_font)

        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        canvas.save(output_path, optimize=True)
        print(f"[PREVIEW] {os.path.abspath(output_path)} ({canvas_w}x{canvas_h})")
        return output_path
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def render_contact_sheet(input_path, output_path, section_axis="auto", section_pos=None):
    return render_from_loaded(input_path, output_path, section_axis=section_axis, section_pos=section_pos)


def main():
    parser = argparse.ArgumentParser(description="Render 6-view 3D engineering & printability preview PNG.")
    parser.add_argument("input", help="Input 3D model (STL, 3MF, STEP, OBJ, BREP, FCStd)")
    parser.add_argument("output", help="Output PNG image path")
    parser.add_argument("--section-axis", choices=["auto", "x", "y"], default="auto")
    parser.add_argument("--section-pos", type=float, default=None, help="Explicit section plane X or Y position (mm)")
    args = parser.parse_args()

    try:
        render_contact_sheet(
            args.input,
            args.output,
            section_axis=args.section_axis,
            section_pos=args.section_pos,
        )
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
