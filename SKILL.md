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

Build, edit, verify, preview, and slice print-ready 3D models using **FreeCAD 1.0+** (`Part`, `Mesh`, `MeshPart`, `VTK`, `Pillow`). Let `<SKILL_DIR>` denote the directory containing this `SKILL.md` file.

## Cross-Platform Single-Pass Architecture (Low-Token Execution)

Avoid multi-turn shell loops. Run **build + export + FDM audit + 6-view PNG preview in ONE command** via [run_freecad.py](./scripts/run_freecad.py) (which auto-locates FreeCAD's Python across Windows, macOS, and Linux, or set `FREECAD_PYTHON`):

- **1-Pass Parametric Build (`cad_helpers.export_and_verify`)**: Exports `.step` + `.stl` + `.3mf`, runs in-memory FDM audit, and renders the 6-view contact sheet (`1200×776`) in one FreeCAD invocation.
- **1-Pass Inspect + Preview** ([inspect_model.py](./scripts/inspect_model.py)):
  ```bash
  python "<SKILL_DIR>/scripts/run_freecad.py" "<SKILL_DIR>/scripts/inspect_model.py" "<input>" --render "<preview.png>"
  ```
- **1-Pass CLI Edit / Split + Audit + Preview** ([edit_model.py](./scripts/edit_model.py)):
  ```bash
  python "<SKILL_DIR>/scripts/run_freecad.py" "<SKILL_DIR>/scripts/edit_model.py" "<input>" "<out_edited.3mf>" --also-export "<out_edited.step>" --also-export "<out_edited.stl>" [flags] --preview "<preview.png>"
  ```
  Flags: `--place-on-bed`, `--center-xy`, `--scale F`, `--scale-xyz sx,sy,sz`, `--rotate rx,ry,rz`, `--mirror x|y|z`, `--cut-z-min Z`, `--cut-z-max Z`, `--add-hole x,y,z,d,depth[,axis]`, `--add-box-cut x,y,z,dx,dy,dz`, `--split-x [X]`, `--split-y [Y]`, `--repair`, `--to-solid`.
- **Send to Bambu Studio / OrcaSlicer** ([send_to_bambu.py](./scripts/send_to_bambu.py)):
  ```bash
  python "<SKILL_DIR>/scripts/run_freecad.py" "<SKILL_DIR>/scripts/send_to_bambu.py" "<model.step|.3mf|.stl>"
  ```
  By default (`--format auto`), selects the most slicer-compatible sibling: native Bambu `.3mf` → fresh `.step` (true `G2/G3` CAD arcs + zero modal warning) → `.stl`. Add `--package-3mf "<out_bambu.3mf>"` for headless `.3mf` packaging.
  - **Sandbox & Windows Job-Object Rule**: Desktop slicers require access to user profile directories (`%APPDATA%\BambuStudio`, `~/Library/Application Support/BambuStudio`, `~/.config/BambuStudio`). If a sandboxed command exits with code `2` (`[SANDBOX_BLOCKED]`), re-run outside the sandbox (e.g., `BypassSandbox: true` in Antigravity, `dangerouslyDisableSandbox: true` in Claude Code, or unsandboxed approval in Codex). On Windows job-object runners (like Antigravity), also pass `IsDaemon: true` (`WaitMsBeforeAsync: 6000`) so the GUI window stays alive after the command returns.

## Built-In FDM Defaults (0.4 mm Nozzle — Skip Reading References Unless Needed)

| Parameter | Default Value | Rule / Gotcha |
| :--- | :--- | :--- |
| **Clearances (total gap/dia)** | Press `0.15 mm` · Snug `0.35 mm` · Drop-in `0.8–1.2 mm` · Glass bottles `+1.5–2.0 mm` | Add `1.0–1.5 mm` 45° top lead-in flare (`bottle_pocket` / `rounded_pocket`). |
| **Walls & Floors** | Outer wall `>= 1.6 mm` (load `2.4–3.2 mm`) · Pocket floor `>= 2.5–4.0 mm` | Keep `>= 2.0 mm` solid wall between adjacent pockets. |
| **Z=0 Bed & Edges** | Seat largest flat face on `Z = 0` · Bottom edge: **45° chamfer (`0.8 mm`)** | **Never fillet `Z = 0` edges** (causes 0° droopy overhang); fillet vertical/top edges *last* via `safe_fillet`. |
| **Metric Screws (M3 / M4)** | M3: clear `3.4`, tap `2.7`, insert `4.0`, hex `5.7` · M4: clear `4.5`, insert `5.6`, hex `7.2` | Horizontal holes: use `teardrop_hole` (45° roof) so top arc never sags. |
| **Bambu Build Plates** | A1 mini `180³` · A1/P1/X1 `256³` (`<=246` avoids P1/X1 cutter corner) · H2D `350×320×325` | Parts `>256 mm`: check 45° diagonal fit first, else `split_with_pins`. |

Read [fdm-design-rules.md](./references/fdm-design-rules.md) or [freecad-recipes.md](./references/freecad-recipes.md) **only** for M2/M5/M6 hardware, snap-fits, text embossing, lofts, or custom B-Rep surgery.

## Workflows

### Mode A: New Parametric Part (`cad_helpers` Single-Run Pattern)
1. Clarify missing critical dimensions (or state sensible defaults in `PARAMS`).
2. Write `<part_name>.py` importing `cad_helpers` from `<SKILL_DIR>/scripts` (use `fuse_all` / `cut_all` instead of loop booleans):
   ```python
   import sys
   sys.path.insert(0, r"<SKILL_DIR>/scripts")
   from cad_helpers import (
       Part, Vector, rounded_box, bottle_pocket, rounded_pocket,
       bottom_edges, top_edges, safe_chamfer, safe_fillet, cut_all, export_and_verify,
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
1. **Visual Self-Check**: Open the rendered 6-view `<Part_Name>_preview.png` with your file/image reader tool (`read_file` / `Read`). Confirm Tile 4 shows solid green `Z=0` bed contact, Tile 6 amber cross-section confirms intact floors/walls, `solid=True`, and `shells=1` (unless multi-part).
2. **Always Present Final Preview to the User**:
   - Link or embed the 6-view engineering sheet (`<Part_Name>_preview.png`) and exported files (`.step`, `.3mf`, `.stl`).
   - If an interactive 3D viewport MCP tool is available (e.g., `gemcad_viewer_open` in Antigravity), also call `gemcad_viewer_open(path_or_demo="<final_output.step or .3mf>")` (`compare_with="<original.step>"` for 3D revision diffs).
3. **Slicer Handoff**:
   - If the user asked to open/send to Bambu Studio (or OrcaSlicer), execute `send_to_bambu.py` before finishing.
   - Otherwise, summarize dimensions (`X × Y × Z mm`), filament estimate (`~g PLA`), slicer tips (`0.20 mm` layer, `3–4` walls, `15%` Gyroid, support-free vs. supports), and offer to open it directly in **Bambu Studio**.
