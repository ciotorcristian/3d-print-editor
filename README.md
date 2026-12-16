# 3D Print Editor — AI Agent Skill (`SKILL.md`)

[![Agent Skills Standard](https://img.shields.io/badge/Agent_Skills-SKILL.md-2563eb)](https://agentskills.io)
[![FreeCAD 1.0+](https://img.shields.io/badge/FreeCAD-1.0%2B%20%2F%201.1-cb3837)](https://www.freecad.org/)
[![Slicers](https://img.shields.io/badge/Slicer-Bambu%20Studio%20%7C%20OrcaSlicer-16a34a)](https://bambulab.com/en/download/studio)
[![Platform](https://img.shields.io/badge/OS-Windows%20%7C%20macOS%20%7C%20Linux-475569)](#prerequisites)
[![License: MIT](https://img.shields.io/badge/License-MIT-f59e0b.svg)](./LICENSE)

A token-optimized, mistake-proof **3D Printing & Parametric CAD Agent Skill** powered by **FreeCAD's bundled OpenCASCADE + VTK Python engine**, with connected-patch FDM printability auditing, 6-view engineering contact sheets (including `Z = 0` bed-contact highlights, smart 3D cross-section cutaways, and inline warning banners), built-in **Gridfinity & heat-set insert** helpers, multi-object `.3mf` export, and direct **Bambu Studio / OrcaSlicer** desktop & CLI handoff.

Built on the open **`SKILL.md`** specification — works seamlessly across **Google Antigravity, Claude Code, OpenAI Codex CLI, Gemini CLI, Cursor, GitHub Copilot, Windsurf, Cline, and Roo Code**.

---

## Visual Preview & Automated FDM Audit

Every build or edit produces a **6-view engineering contact sheet (`1200×776`)** in a single pass so both the AI agent (via vision self-check) and you can immediately inspect geometry before slicing:

![Tiered Organizer 6-View Audit & Cross-Section](./assets/tiered_holder_preview.png)

![Hyperminimalist 2D Pikachu Figurine 6-View Preview](./assets/pikachu_minimal_preview.png)

### Why 6 Views Eliminate AI CAD Mistakes
1. **Front-Right Isometric + RGB `X/Y/Z` Triad**: Prevents `+X/-X` and `+Y/-Y` coordinate confusion during follow-up edits.
2. **Rear-Left Isometric**: Exposes rear walls, ports, and multi-tier features.
3. **Top Orthographic (`+Z`)**: Displays exact `X` and `Y` coordinate bounds.
4. **Bottom Bed Contact (`-Z` in Emerald Green)**: Highlights every square millimeter actually touching `Z = 0` in **green** against recessed cavities in **blue** — instantly catching floating models, elephant-foot fillets, or accidental floor punch-throughs.
5. **Front Elevation (`-Y`)**: Confirms overall height and vertical alignment.
6. **Smart 3D Cross-Section Cutaway (Amber)**: Automatically shifts off solid mid-ribs on even-numbered pocket grids to slice right through internal pockets, floors, and hollow shells so wall and floor thicknesses are verified visually.

---

## Multi-Agent Compatibility & Installation

This repository uses the **Single-Skill Root Layout** (`SKILL.md` at the repository root), making it compatible with both automated skill managers (`npx skills`) and direct `git clone` across all major AI coding agents.

### Option A: One-Command Install via `npx skills` (Multi-Agent)
Automatically detects and installs into Claude Code, Cursor, Codex, Gemini CLI, GitHub Copilot, Windsurf, Cline, or Roo Code:

```bash
npx skills add ciotorcristian/3d-print-editor
```

### Option B: Direct `git clone` for Any Specific Agent

| AI Agent | Global Install Path (All Projects) | Project-Level Path (Single Repo) |
| :--- | :--- | :--- |
| **Google Antigravity** | `~/.gemini/config/skills/3d-print-editor` | `.agents/skills/3d-print-editor` |
| **Claude Code** | `~/.claude/skills/3d-print-editor` | `.claude/skills/3d-print-editor` |
| **OpenAI Codex CLI** | `~/.codex/skills/3d-print-editor` | `.agents/skills/3d-print-editor` |
| **Gemini CLI** | `~/.gemini/skills/3d-print-editor` | `.agents/skills/3d-print-editor` |
| **Cursor** | `~/.cursor/skills/3d-print-editor` | `.agents/skills/3d-print-editor` |
| **GitHub Copilot (VS Code)** | `~/.copilot/skills/3d-print-editor` | `.github/skills/3d-print-editor` |
| **Windsurf / Cline / Roo Code** | `~/.agents/skills/3d-print-editor` | `.agents/skills/3d-print-editor` |

**Example (macOS / Linux):**
```bash
# Google Antigravity (Global)
git clone https://github.com/ciotorcristian/3d-print-editor.git ~/.gemini/config/skills/3d-print-editor

# Claude Code (Global)
git clone https://github.com/ciotorcristian/3d-print-editor.git ~/.claude/skills/3d-print-editor
```

**Example (Windows PowerShell):**
```powershell
# Google Antigravity (Global)
git clone https://github.com/ciotorcristian/3d-print-editor.git "$HOME\.gemini\config\skills\3d-print-editor"

# Claude Code (Global)
git clone https://github.com/ciotorcristian/3d-print-editor.git "$HOME\.claude\skills\3d-print-editor"
```

> **Bonus in Google Antigravity**: When paired with the `cad` (GemCAD) MCP plugin, the skill also opens a live interactive WebGL **3D CAD Viewport** right inside the IDE Side Panel (`gemcad_viewer_open`) alongside the 6-view engineering sheet.

---

## Prerequisites

1. **[FreeCAD 1.0 or 1.1+](https://www.freecad.org/downloads.php)** *(Required — zero `pip install` needed!)*
   - FreeCAD ships with its own self-contained Python 3, OpenCASCADE (`Part`, `Mesh`, `MeshPart`), `VTK` offscreen renderer, and `Pillow`.
   - `scripts/run_freecad.py` automatically discovers FreeCAD across **Windows** (`C:\Program Files\FreeCAD *`, AppData, Scoop, Chocolatey), **macOS** (`/Applications/FreeCAD.app`, Homebrew), and **Linux** (`/usr/lib/freecad-python3`, Conda, system `freecadcmd`). You can also override it via `FREECAD_PYTHON=/path/to/python`.
   - Quick install:
     - **Windows**: `winget install FreeCAD.FreeCAD`
     - **macOS**: `brew install --cask freecad`
     - **Ubuntu / Debian**: `sudo apt install freecad`
2. **[Bambu Studio](https://bambulab.com/en/download/studio)** or **[OrcaSlicer](https://github.com/SoftFever/OrcaSlicer)** *(Optional — required only for one-click slicer handoff or headless `.3mf` packaging)*.

---

## Key Features & Low-Token Architecture

Traditional CAD agent workflows burn tokens across 4–5 shell turns per edit (build script → separate mesh audit → separate preview render → retry broken fillets). **`3d-print-editor` collapses the entire loop into a single FreeCAD execution (~65% lower token usage)**:

* **Single-Pass `export_and_verify()`**: Cleans B-Rep splitters, computes exact analytical bounds (`optimalBoundingBox`), seats `ZMin = 0.000 mm`, exports `.step` + `.stl` + multi-object `.3mf` (preserving multi-part compounds like `box + lid` as individually arrangeable slicer objects), runs the full in-memory FDM audit, and renders the 6-view PNG in **one** command (~2–4 seconds).
* **Connected-Patch FDM Printability Audit (`inspect_model.py`)**:
  * Exact `Z = 0` bed contact area (`mm²` and `%` of XY footprint) + Center-of-Mass XY tipping check across Solids, Compounds, and Meshes.
  * 2D scanline + multi-source BFS inscribed bridge-span clustering — distinguishes tiny self-bridging magnet pockets or perforated wall holes from real unsupported horizontal ceilings and steep overhangs (`> 45°` / `> 55°`).
  * Surface-area-aware filament weight estimator (models 3 perimeters + top/bottom shells + 15% infill accurately across both thin-walled enclosures and chunky blocks).
  * Build-plate fit checks for **Bambu Lab A1 mini (`180³`)**, **A1 / P1P / P1S / X1C (`256³`)**, and **H2D (`350×320×325`)**, including **45° diagonal XY bed fit** detection before splitting.
* **Crash-Proof Parametric Primitives (`cad_helpers.py`)**:
  * `safe_chamfer` & `safe_fillet` automatically back off radii on tight walls instead of crashing with `BRep_API: command not done`; `top_edges(..., z_level=...)` and arc-safe `vertical_edges(...)` simplify stepped multi-tier fillets.
  * `cut_all` & `fuse_all` flatten compounds and auto-fuse overlapping cutters to prevent self-intersecting meshes.
  * Built-in **`gridfinity_bin`** & **`gridfinity_base`** (supporting integer and `0.5` half-grid footprints, 4.75 mm stepped feet, `6.2×2.15 mm` magnet holes, 4.4 mm stacking lip, and sub-compartment dividers), **`heat_set_boss`** (`FASTENER_SPECS["M2".."M6"]`), `rounded_box`, `bottle_pocket`, `rounded_pocket`, `counterbore_hole(..., sacrificial_bridge=0.4)`, `hex_nut_trap`, centered `teardrop_hole`, `emboss_text`, `mesh_to_solid`, and **`split_with_pins`** (100% support-free 45° diamond/keel alignment pins placed strictly inside verified deep solid walls).
* **Smart Bambu Studio & OrcaSlicer Handoff (`send_to_bambu.py`)**:
  * Pure stdlib Python launcher (zero FreeCAD startup overhead) with `--format auto`: native Bambu `.3mf` → fresh `.step` (true smooth `G2/G3` arc toolpaths + zero raw-3MF warning modal) → `.stl`.
  * Probes Bambu Studio or OrcaSlicer profile write permissions (`[SANDBOX_BLOCKED]` exit code 2), strips conflicting CAD env vars, handles Windows `SW_SHOWNORMAL` foreground activation & Job-Object daemon persistence, and supports headless `--package-3mf`.

---

## Repository Structure

```text
3d-print-editor/
├── SKILL.md                        # Agent skill entry point (YAML frontmatter + concise runbook)
├── README.md                       # Documentation & multi-agent installation guide
├── LICENSE                         # MIT License
├── scripts/
│   ├── run_freecad.py              # Cross-platform FreeCAD Python auto-locator & runner
│   ├── cad_helpers.py              # Parametric primitives, Gridfinity/heat-set, multi-object 3MF & export_and_verify()
│   ├── inspect_model.py            # Connected-patch FDM printability & topology auditor (+ --render flag)
│   ├── render_preview.py           # 6-view VTK + Pillow engineering sheet renderer
│   ├── edit_model.py               # Non-destructive CLI editor, converter & STEP/3MF build-plate splitter
│   └── send_to_bambu.py            # Bambu Studio / OrcaSlicer GUI launcher & headless 3MF packager
├── references/
│   ├── fdm-design-rules.md         # M2–M6 fastener tables, inserts, bearings, magnets, snap-fits
│   └── freecad-recipes.md          # Advanced multi-tier organizers, enclosures, text & Gridfinity
├── examples/
│   └── pikachu_minimal_2d.py       # Runnable single-pass parametric example
├── tests/
│   └── test_smoke.py               # Automated end-to-end FreeCAD kernel & CLI smoke test suite
└── assets/
    ├── tiered_holder_preview.png   # Sample 6-view audit & cross-section render (with inline warning banner)
    └── pikachu_minimal_preview.png # Sample 2.5D figurine 6-view render
```

---

## Quick Test & CLI Usage

Verify FreeCAD auto-discovery, run the smoke test suite, and build the included example from the repository root:

```bash
# 1. Print detected FreeCAD Python executable
python scripts/run_freecad.py --print-python

# 2. Run the automated end-to-end FreeCAD smoke test suite
python scripts/run_freecad.py tests/test_smoke.py

# 3. Build, export (.step/.stl/.3mf), audit, and render 6-view preview in ONE command
python scripts/run_freecad.py examples/pikachu_minimal_2d.py

# 4. Inspect + render preview for any existing STL / 3MF / STEP / FCStd
python scripts/run_freecad.py scripts/inspect_model.py examples/output/pikachu_minimal_2d.stl --render preview.png

# 5. Edit or split an existing model with support-free solid-wall alignment pins
python scripts/run_freecad.py scripts/edit_model.py input.step output_split.step --also-export output_split.3mf --split-x --place-on-bed --preview split_preview.png

# 6. Open directly in Bambu Studio (or OrcaSlicer)
python scripts/send_to_bambu.py examples/output/pikachu_minimal_2d.step
```

---

## Example Prompts to Try With Your AI Agent

* **Electronics Enclosure**: *"Design a two-piece enclosure for an ESP32 dev board (56 × 29 × 15 mm internal clearance) with a USB-C port cutout, top ventilation slots, four M2.5 heat-set insert bosses, and open it in Bambu Studio."*
* **Gridfinity Workshop Bin**: *"Create a 2×3 Gridfinity organizer bin with custom pockets for digital calipers, hex driver bits, and 4 SD/microSD card slots, seated flat on Z=0 with bottom chamfers."*
* **Functional Desk / Wall Mount**: *"Build a heavy-duty under-desk clamp hook for headphones (fits a 28 mm desk thickness) with 3.2 mm walls, filleted inner corners, and a support-free teardrop horizontal M4 bolt hole."*
* **Edit & Repair an Existing STL**: *"Inspect `nema17_bracket.stl`, fix any mesh holes, widen the center bore to 22.5 mm, drill four M3 counterbored holes on a 31 × 31 mm pattern, and show me the 6-view cross-section preview."*
* **Split Oversized Parts for the Build Plate**: *"This 320 mm mechanical keyboard wrist rest exceeds my 256×256 mm plate — split it in half with alignment pins, align both halves on Z=0, and export print-ready STEP and 3MF files."*

---

## License

Released under the [MIT License](./LICENSE).
