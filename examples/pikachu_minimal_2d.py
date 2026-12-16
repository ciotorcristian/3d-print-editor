r"""Example: Hyperminimalist 2D/2.5D Pikachu Figurine (~46 x 55 x 7 mm).

Run from repository root:
    python scripts/run_freecad.py examples/pikachu_minimal_2d.py
"""

import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "scripts"))

from cad_helpers import (  # noqa: E402
    Part,
    Vector,
    bottom_edges,
    export_and_verify,
    fuse_all,
    rounded_box,
    safe_chamfer,
    vertical_edges,
)

OUT_DIR = os.path.join(REPO_ROOT, "examples", "output")

PARAMS = {
    "base_thickness": 6.4,
    "relief_height": 0.6,
    "bottom_chamfer": 0.6,
    "cheek_radius": 2.65,
    "left_ear_angle": 23.0,
    "right_ear_angle": -46.0,
}


def make_ear(length=20.5, half_w=3.35, thickness=6.4, tip_fillet=0.95):
    p_bl = Vector(-half_w * 0.72, -2.5, 0)
    p_br = Vector(half_w * 0.72, -2.5, 0)
    p_ml = Vector(-half_w, length * 0.42, 0)
    p_mr = Vector(half_w, length * 0.42, 0)
    p_tip = Vector(0.0, length, 0)

    arc_l = Part.Arc(p_bl, p_ml, p_tip).toShape()
    arc_r = Part.Arc(p_tip, p_mr, p_br).toShape()
    seg_b = Part.LineSegment(p_br, p_bl).toShape()
    ear = Part.Face(Part.Wire([arc_l, arc_r, seg_b])).extrude(Vector(0, 0, thickness))

    tip_edges = [
        e for e in vertical_edges(ear)
        if abs(e.Vertexes[0].Y - length) < 0.25 and abs(e.Vertexes[0].X) < 0.25
    ]
    if tip_edges:
        ear = ear.makeFillet(tip_fillet, tip_edges)
    return ear


def make_ear_with_tip_relief(pivot_x, pivot_y, angle_deg, base_t, relief_h):
    ear_base = make_ear(thickness=base_t)
    ear_tall = make_ear(thickness=base_t + relief_h)

    tip_mask = Part.makeBox(20.0, 20.0, relief_h + 0.4, Vector(-10.0, 12.8, base_t - 0.2))
    tip_mask.rotate(Vector(0, 12.8, 0), Vector(0, 0, 1), -12.0 if angle_deg >= 0 else 12.0)
    ear_tip = ear_tall.common(tip_mask)

    for sh in (ear_base, ear_tip):
        sh.rotate(Vector(0, 0, 0), Vector(0, 0, 1), angle_deg)
        sh.translate(Vector(pivot_x, pivot_y, 0))
    return ear_base, ear_tip


def make_lightning_tail(thickness):
    pts = [
        Vector(7.5, 11.2, 0),
        Vector(15.2, 16.8, 0),
        Vector(12.8, 19.6, 0),
        Vector(20.4, 25.8, 0),
        Vector(17.6, 28.8, 0),
        Vector(27.0, 36.8, 0),
        Vector(31.2, 29.8, 0),
        Vector(23.2, 23.2, 0),
        Vector(25.5, 20.4, 0),
        Vector(18.0, 14.2, 0),
        Vector(19.8, 11.8, 0),
        Vector(9.5, 5.2, 0),
        Vector(7.5, 11.2, 0),
    ]
    tail = Part.Face(Part.makePolygon(pts)).extrude(Vector(0, 0, thickness))
    ext_v_edges = [e for e in vertical_edges(tail) if e.Vertexes[0].X > 11.5]
    if ext_v_edges:
        tail = tail.makeFillet(0.45, ext_v_edges)
    return tail


def build_pikachu(p):
    t = p["base_thickness"]
    rh = p["relief_height"]

    torso_pts = [
        Vector(-12.2, 0.0, 0),
        Vector(13.2, 0.0, 0),
        Vector(14.2, 9.5, 0),
        Vector(10.6, 23.5, 0),
        Vector(-10.6, 23.5, 0),
        Vector(-14.2, 9.5, 0),
        Vector(-12.2, 0.0, 0),
    ]
    torso = Part.Face(Part.makePolygon(torso_pts)).extrude(Vector(0, 0, t))
    torso = torso.makeFillet(2.0, [e for e in vertical_edges(torso) if abs(e.Vertexes[0].Y) < 0.2])
    torso = torso.makeFillet(7.5, [e for e in vertical_edges(torso) if 8.0 < e.Vertexes[0].Y < 11.0])

    head = rounded_box(25.2, 21.4, t, r=9.8, x0=0.0, y0=29.0, z0=0.0, center_xy=True)
    core = torso.fuse(head).removeSplitter()
    neck_edges = [
        e for e in vertical_edges(core)
        if 18.0 < e.Vertexes[0].Y < 23.0 and 9.5 < abs(e.Vertexes[0].X) < 12.5
    ]
    if neck_edges:
        core = core.makeFillet(4.0, neck_edges)

    ear_l, tip_l = make_ear_with_tip_relief(-7.0, 36.8, p["left_ear_angle"], t, rh)
    ear_r, tip_r = make_ear_with_tip_relief(7.0, 36.0, p["right_ear_angle"], t, rh)
    tail = make_lightning_tail(t)

    silhouette = fuse_all([core, ear_l, ear_r, tail])
    silhouette = safe_chamfer(silhouette, p["bottom_chamfer"], bottom_edges(silhouette))

    cheek_l = Part.makeCylinder(p["cheek_radius"], rh + 0.4, Vector(-7.2, 26.4, t - 0.4))
    cheek_r = Part.makeCylinder(p["cheek_radius"], rh + 0.4, Vector(7.2, 26.4, t - 0.4))
    return fuse_all([silhouette, cheek_l, cheek_r, tip_l, tip_r])


if __name__ == "__main__":
    export_and_verify(build_pikachu(PARAMS), out_dir=OUT_DIR, stem="pikachu_minimal_2d")
