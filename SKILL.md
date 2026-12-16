---
name: 3d-print-editor
description: >-
  Use this skill whenever the user wants to create, inspect, modify, repair,
  convert, prepare, preview, or send 3D printable files (STL, 3MF, STEP/STP,
  OBJ, FCStd) to Bambu Studio or OrcaSlicer — including parametric functional
  designs (organizers, holders, stands, boxes, adapters, brackets, figurines,
  Gridfinity bins), editing existing meshes or CAD solids (resizing, adding
  holes/cutouts/slots/text, splitting for the build plate with alignment pins,
  aligning flat to Z=0), running FDM printability audits, or rendering 3D previews.
---

# 3D Print Parametric CAD, Editor & Bambu Studio Pipeline

Build, edit, verify, preview, and slice print-ready 3D models using **FreeCAD 1.0+** (`Part`, `Mesh`, `MeshPart`, `VTK`, `Pillow`). Let `<SKILL_DIR>` denote the directory containing this `SKILL.md` file. *(Note: On Windows machines without system Python where `python` hits the Microsoft Store stub, invoke FreeCAD's bundled `"C:\Program Files\FreeCAD 1.1\bin\python.exe"` directly.)*

## Cross-Platform Single-Pass Architecture (Low-Token Execution)

Avoid multi-turn shell loops. Run **build + export + FDM audit + 6-view PNG preview in ONE command** via [run_freecad.py](./scripts/run_freecad.py) (auto-locates FreeCAD's Python across Windows, macOS, and Linux, or set `FREECAD_PYTHON`):

- **1-Pass Parametric Build (`cad_helpers.export_and_verify`)**: Exports `.step` + `.stl` + multi-object `.3mf`, runs connected-patch FDM audit + shell-aware weight estimate, and renders the 6-view contact sheet (`1200×776`) in one FreeCAD invocation. Pass `artifact_preview_path="<ARTIFACT_DIR>/<stem>_preview.png"` when embedding previews in Antigravity artifacts, and `expected_shells=N` for intentional multi-part assemblies (e.g., `box + lid`).
- **1-Pass Inspect + Preview** ([inspect_model.py](./scripts/inspect_model.py)):
  ```bash
  python "<SKILL_DIR>/scripts/run_freecad.py" "<SKILL_DIR>/scripts/inspect_model.py" "<input>" --render "<preview.png>"
  ```
- **1-Pass CLI Edit / Split + Audit + Preview** ([edit_model.py](./scripts/edit_model.py)):
  ```bash
  python "<SKILL_DIR>/scripts/run_freecad.py" "<SKILL_DIR>/scripts/edit_model.py" "<input>" "<out_edited.step>" --also-export "<out_edited.3mf>" --also-export "<out_edited.stl>" [flags] --preview "<preview.png>"
  ```
  Flags: `--place-on-bed`, `--center-xy`, `--scale F`, `--scale-xyz sx,sy,sz`, `--rotate rx,ry,rz`, `--mirror x|y|z`, `--cut-z-min Z`, `--cut-z-max Z`, `--add-hole x,y,z,d,depth[,axis]`, `--add-box-cut x,y,z,dx,dy,dz`, `--split-x [X]`, `--split-y [Y]`, `--expected-shells N`, `--repair`, `--to-solid`.
- **Send to Bambu Studio / OrcaSlicer** ([send_to_bambu.py](./scripts/send_to_bambu.py) — pure stdlib Python, no FreeCAD startup needed):
  ```bash
  python "<SKILL_DIR>/scripts/send_to_bambu.py" "<model.step|.3mf|.stl>"
  ```
  By default (`--format auto`), selects the most slicer-compatible sibling: native Bambu `.3mf` → fresh `.step` (true `G2/G3` CAD arcs + zero modal warning) → `.stl`. For split models, pass `"<stem>_partA.step" "<stem>_partB.step"` (or multi-object `"<stem>.3mf"`). Add `--package-3mf "<out_bambu.3mf>"` for headless `.3mf` packaging.
  - **Sandbox & Windows Job-Object Rule**: Desktop slicers require access to user profile directories (`%APPDATA%\BambuStudio` or `OrcaSlicer`, `~/Library/Application Support/...`, `~/.config/...`). If a sandboxed command exits with code `2` (`[SANDBOX_BLOCKED]`), re-run outside the sandbox (e.g., `BypassSandbox: true` in Antigravity, `dangerouslyDisableSandbox: true` in Claude Code, or unsandboxed approval in Codex). On Windows job-object runners (like Antigravity), also pass `IsDaemon: true` (`WaitMsBeforeAsync: 6000`) so the GUI window stays alive after the command returns.

## Built-In FDM Defaults (0.4 mm Nozzle — Skip Reading References Unless Needed)

| Parameter | Default Value | Rule / Gotcha |
| :--- | :--- | :--- |
| **Clearances (total gap/dia)** | Press `0.15 mm` · Snug `0.35 mm` · Drop-in `0.8–1.2 mm` · Glass bottles `+1.5–2.0 mm` | Add `1.0–1.5 mm` 45° top lead-in flare (`bottle_pocket` / `rounded_pocket`). |
| **Walls & Floors** | Outer wall `>= 1.6 mm` (load `2.4–3.2 mm`) · Pocket floor `>= 2.5–4.0 mm` | Keep `>= 2.0 mm` solid wall between adjacent pockets. |
| **Z=0 Bed & Edges** | Seat largest flat face on `Z = 0` · Bottom edge: **45° chamfer (`0.8 mm`)** | **Never fillet `Z = 0` edges** (causes 0° droopy overhang); fillet vertical/top edges *last* via `safe_fillet` (`top_edges(body, z_level=...)`). |
| **Metric Screws & Bosses** | `FASTENER_SPECS["M2".."M6"]` · `heat_set_boss(..., size="M3")` | Horizontal holes: `teardrop_hole` (centered on `cx,cy,cz`); bottom counterbores: `counterbore_hole(..., from_top=False, sacrificial_bridge=0.4)`. |
| **Gridfinity (`42 mm` Pitch)** | `gridfinity_bin(gx, gy, height_mm, dividers_x=..., dividers_y=...)` & `gridfinity_base(gx, gy)` | Supports integer & `0.5` half-grid units, 4.75 mm stepped feet, `6.2×2.15 mm` magnet holes & 4.4 mm stacking lip. |
| **Bambu Build Plates** | A1 mini `180³` · A1/P1/X1 `256³` (`<=246` avoids P1/X1 cutter corner) · H2D `350×320×325` | Parts `>256 mm`: check 45° diagonal fit first, else `split_with_pins` (support-free 45° diamond pins). |

Read [fdm-design-rules.md](./references/fdm-design-rules.md) or [freecad-recipes.md](./references/freecad-recipes.md) **only** for snap-fits, bearings/magnets, text embossing, lofts, or custom B-Rep surgery.

## Workflows

### Mode A: New Parametric Part (`cad_helpers` Single-Run Pattern)
1. Clarify missing critical dimensions (or state sensible defaults in `PARAMS`).
2. Write `<part_name>.py` importing `cad_helpers` from `<SKILL_DIR>/scripts` (use `fuse_all` / `cut_all`, `gridfinity_bin`, `heat_set_boss`, etc.):
   ```python
   import sys
   sys.path.insert(0, r"<SKILL_DIR>/scripts")
   from cad_helpers import (
       Part, Vector, rounded_box, bottle_pocket, rounded_pocket, gridfinity_bin,
       heat_set_boss, bottom_edges, top_edges, safe_chamfer, safe_fillet, cut_all, export_and_verify,
   )

   PARAMS = {"length": 120.0, "width": 56.0, "height": 35.0, "r": 4.0, "floor": 3.0}

   def build(p):
       body = rounded_box(p["length"], p["width"], p["height"], r=p["r"])
       body = safe_chamfer(body, 0.8, bottom_edges(body))
       cutters = [bottle_pocket(60.0, 28.0, p["floor"], p["height"], diameter=20.0, lead_in=1.2)]
       return cut_all(body, cutters)

   if __name__ == "__main__":
       export_and_verify(build(PARAMS), out_dir=r"<PROJECT_DIR>", stem="<Part_Name>")
   ```
3. Run once via `run_freecad.py` — it exports `.step`, `.stl`, `.3mf`, prints the FDM audit, and renders `<Part_Name>_preview.png`.

### Mode B: Editing an Existing Model (`.stl`, `.3mf`, `.step`, `.fcstd`, `.obj`)
1. Run `inspect_model.py "<input>" --render "<orig_preview.png>"` and visually inspect `<orig_preview.png>` (check **Tile 1 XYZ axes**, **Tile 4 green Z=0 bed contact**, and **Tile 6 amber section cut**) before choosing edit coordinates.
2. Never overwrite the input file; save to `<name>_edited.<ext>`.
3. Use `edit_model.py ... --preview "<edited_preview.png>"` for transforms, holes, box cuts, repairs, or `--split-x`/`--split-y`, or write a script using `cad_helpers.mesh_to_solid` + `export_and_verify`.

## Mandatory Pre-Delivery Verification & User Preview
1. **Visual Self-Check**: Open the rendered 6-view `<Part_Name>_preview.png` with your file/image reader tool (`read_file` / `Read`). Confirm Tile 4 shows solid green `Z=0` bed contact, Tile 6 amber cross-section confirms intact floors/walls, `solid=True`, and `shells=1` (or `expected_shells`).
2. **Always Present Final Preview to the User**:
   - Link or embed the 6-view engineering sheet (`<Part_Name>_preview.png`) and exported files (`.step`, `.3mf`, `.stl`).
   - If an interactive 3D viewport MCP tool is available (e.g., `gemcad_viewer_open` in Antigravity), also call `gemcad_viewer_open(path_or_demo="<final_output.step>")` (`compare_with="<original.step>"` for 3D revision diffs).
3. **Slicer Handoff**:
   - If the user asked to open/send to Bambu Studio (or OrcaSlicer), execute `send_to_bambu.py` before finishing.
   - Otherwise, summarize dimensions (`X × Y × Z mm`), shell-aware filament estimate (`~g PLA`), slicer tips (`0.20 mm` layer, `3–4` walls, `15%` Gyroid, support-free vs. supports), and offer to open it directly in **Bambu Studio**.
