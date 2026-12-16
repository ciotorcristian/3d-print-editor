r"""Automated end-to-end smoke test suite for 3d-print-editor.

Exercises parametric primitives, edge selectors, support-free split pins,
multi-object 3MF export, connected-patch FDM printability auditing, smart 6-view
preview rendering, CLI STEP/3MF splitting, and slicer handoff dry-run resolution.

Run:
    python scripts/run_freecad.py tests/test_smoke.py
"""

import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS_DIR = os.path.join(REPO_ROOT, "scripts")
sys.path.insert(0, SCRIPTS_DIR)

import FreeCAD  # noqa: E402, F401
import Mesh  # noqa: E402
import MeshPart  # noqa: E402
import Part  # noqa: E402

import cad_helpers  # noqa: E402
import inspect_model  # noqa: E402
import render_preview  # noqa: E402
import send_to_bambu  # noqa: E402


def test_primitives_and_selectors():
    # 1. teardrop_hole symmetric centering along both X and Y
    td_x = cad_helpers.teardrop_hole(30.0, 12.0, 10.0, diameter=4.5, length=16.0, axis="x")
    assert abs(td_x.BoundBox.XMin - 22.0) < 1e-3 and abs(td_x.BoundBox.XMax - 38.0) < 1e-3
    td_y = cad_helpers.teardrop_hole(30.0, 12.0, 10.0, diameter=4.5, length=16.0, axis="y")
    assert abs(td_y.BoundBox.YMin - 4.0) < 1e-3 and abs(td_y.BoundBox.YMax - 20.0) < 1e-3

    # 2. vertical_edges ignores vertical circular arcs on horizontal bores
    blk = Part.makeBox(30.0, 10.0, 30.0)
    bore = Part.makeCylinder(6.0, 20.0, cad_helpers.Vector(15.0, -5.0, 15.0), cad_helpers.Vector(0, 1, 0))
    cut_blk = blk.cut(bore).removeSplitter()
    assert len(cad_helpers.vertical_edges(cut_blk)) == 4

    # 3. top_edges explicit z_level selection on multi-tier geometry
    stepped = cad_helpers.fuse_all([
        Part.makeBox(40.0, 20.0, 18.0),
        Part.makeBox(40.0, 20.0, 36.0, cad_helpers.Vector(0, 20.0, 0)),
    ])
    assert len(cad_helpers.top_edges(stepped, z_level=18.0)) >= 3

    # 4. counterbore_hole from_top=False sacrificial_bridge diaphragm
    plate = Part.makeBox(20.0, 20.0, 12.0)
    cb = cad_helpers.counterbore_hole(
        10.0, 10.0, 0.0, 12.0,
        shaft_d=3.4, head_d=6.0, head_depth=3.2,
        from_top=False, sacrificial_bridge=0.4,
    )
    drilled = cad_helpers.cut_all(plate, [cb])
    assert drilled.isValid()
    assert drilled.isInside(cad_helpers.Vector(10.0, 10.0, 3.4), 0.02, True)
    assert not drilled.isInside(cad_helpers.Vector(10.0, 10.0, 1.5), 0.02, True)
    assert not drilled.isInside(cad_helpers.Vector(10.0, 10.0, 7.0), 0.02, True)

    # 5. heat_set_boss & fractional Gridfinity bin
    boss = cad_helpers.heat_set_boss(12.0, 12.0, 2.4, height=8.0, size="M3")
    assert boss.isValid() and boss.Volume > 40.0

    gbin = cad_helpers.gridfinity_bin(1.5, 1.0, height_mm=35.0, dividers_x=1)
    assert gbin.isValid()
    assert abs(gbin.BoundBox.XLength - (1.5 * 42.0 - 0.5)) < 1e-2


def test_audit_patch_clustering_and_weight():
    # Gridfinity bin with magnet pockets must NOT trigger false FLAT CEILING warnings
    gbin = cad_helpers.gridfinity_bin(1.0, 1.0, height_mm=28.0, magnet_holes=True)
    rep_ok = inspect_model.inspect_geometry(shape=gbin)
    assert rep_ok["on_bed_z0"] is True
    assert not any("FLAT CEILING" in w for w in rep_ok["warnings"]), rep_ok["warnings"]
    assert rep_ok["fdm_printability"]["self_bridging_pockets_count"] >= 4

    # Wide open upside-down cavity (30 x 30 mm ceiling) MUST trigger FLAT CEILING warning
    outer = Part.makeBox(36.0, 36.0, 20.0)
    cav = Part.makeBox(30.0, 30.0, 17.0, cad_helpers.Vector(3.0, 3.0, -1.0))
    arch = outer.cut(cav).removeSplitter()
    rep_ceil = inspect_model.inspect_geometry(shape=arch)
    assert any("FLAT CEILING" in w for w in rep_ceil["warnings"]), rep_ceil["warnings"]

    # Shell-aware weight: thin 2mm hollow box has higher effective fill % than chunky 60mm solid cube
    thin_shell = Part.makeBox(40.0, 40.0, 40.0).cut(
        Part.makeBox(36.0, 36.0, 38.0, cad_helpers.Vector(2.0, 2.0, 2.0))
    )
    solid_cube = Part.makeBox(60.0, 60.0, 60.0)
    r_thin = inspect_model.inspect_geometry(shape=thin_shell)
    r_cube = inspect_model.inspect_geometry(shape=solid_cube)
    assert r_thin["weight_estimate_g"]["effective_fill_pct"] > r_cube["weight_estimate_g"]["effective_fill_pct"] + 25.0


def test_multi_object_3mf_and_expected_shells(tmp_dir):
    comp = Part.makeCompound([
        Part.makeBox(15.0, 15.0, 10.0),
        Part.makeBox(15.0, 15.0, 4.0, cad_helpers.Vector(0.0, 22.0, 0.0)),
    ])
    report, exported = cad_helpers.export_and_verify(
        comp,
        out_dir=tmp_dir,
        stem="box_and_lid",
        expected_shells=2,
    )
    assert report["warnings"] == [], report["warnings"]
    assert os.path.isfile(exported["preview"])

    with zipfile.ZipFile(exported["3mf"], "r") as zf:
        model_xml = zf.read("3D/3dmodel.model").decode("utf-8")
    assert model_xml.count('<object id="') == 2
    assert Mesh.Mesh(exported["3mf"]).countComponents() == 2


def test_split_cli_and_section_offset(tmp_dir):
    # 1. Even 2x2 pocket block: midpoint X=40 hits solid rib; auto section position should shift off 40.0
    blk = cad_helpers.rounded_box(80.0, 50.0, 24.0, r=3.0)
    pockets = [
        cad_helpers.bottle_pocket(x, y, 3.0, 24.0, diameter=18.0)
        for x in (22.0, 58.0)
        for y in (15.0, 35.0)
    ]
    even_org = cad_helpers.cut_all(blk, pockets)
    stl_p = os.path.join(tmp_dir, "even_2x2.stl")
    MeshPart.meshFromShape(Shape=even_org, LinearDeflection=0.06, AngularDeflection=0.12, Relative=False).write(stl_p)

    import vtk
    reader = vtk.vtkSTLReader()
    reader.SetFileName(stl_p)
    reader.Update()
    pos = render_preview._choose_section_position(reader, even_org.BoundBox, use_x_cut=True)
    assert abs(pos - 40.0) > 5.0, f"Expected section plane to shift off solid mid-rib X=40, got {pos}"

    # 2. edit_model.py --split-x to .step primary + --also-export .3mf
    in_step = os.path.join(tmp_dir, "bar_300.step")
    out_step = os.path.join(tmp_dir, "bar_split.step")
    out_3mf = os.path.join(tmp_dir, "bar_split.3mf")
    out_png = os.path.join(tmp_dir, "bar_split_preview.png")
    cad_helpers.safe_chamfer(cad_helpers.rounded_box(300.0, 60.0, 14.0, r=4.0), 0.8).exportStep(in_step)

    edit_py = os.path.join(SCRIPTS_DIR, "edit_model.py")
    res = subprocess.run(
        [
            sys.executable, edit_py, in_step, out_step,
            "--also-export", out_3mf, "--split-x", "--place-on-bed", "--preview", out_png,
        ],
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, res.stderr
    assert "Status : PASS" in res.stdout, res.stdout
    for p in (
        out_step,
        out_3mf,
        out_png,
        os.path.join(tmp_dir, "bar_split_partA.step"),
        os.path.join(tmp_dir, "bar_split_partB.step"),
        os.path.join(tmp_dir, "bar_split_partA.3mf"),
        os.path.join(tmp_dir, "bar_split_partB.3mf"),
    ):
        assert os.path.isfile(p) and os.path.getsize(p) > 0, f"Missing expected split output: {p}"

    # 3. send_to_bambu resolve_file prefers fresh sibling .step over raw .3mf
    resolved = send_to_bambu.resolve_file(out_3mf, fmt="auto")
    assert resolved.lower().endswith(".step"), resolved


def main():
    tmp_dir = tempfile.mkdtemp(prefix="3d_print_skill_smoke_")
    try:
        print("[1/4] Testing parametric primitives, selectors & Gridfinity/heat-set helpers...")
        test_primitives_and_selectors()
        print("[2/4] Testing connected-patch FDM printability audit & shell-aware filament weight...")
        test_audit_patch_clustering_and_weight()
        print("[3/4] Testing multi-object 3MF export & expected_shells verification...")
        test_multi_object_3mf_and_expected_shells(tmp_dir)
        print("[4/4] Testing CLI STEP/3MF build-plate splitting & smart section-plane offset...")
        test_split_cli_and_section_offset(tmp_dir)
        print("[PASS] All 3d-print-editor smoke tests succeeded!")
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
