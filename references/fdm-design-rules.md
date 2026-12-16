# Advanced FDM 3D Printing Design Rules & Hardware Tables

Reference supplement to `SKILL.md` for **0.4 mm nozzle** on modern FDM printers (**Bambu Lab A1 mini / A1 / P1P / P1S / X1C / H2D**, Prusa, Voron, CoreXY) with PLA, PETG, ABS, ASA, or TPU.

## 1. Complete Metric Fastener & Insert Table (mm — `cad_helpers.FASTENER_SPECS`)
| Size | Clearance (Close / Normal) | Self-Tapping Plastic Pilot | Heat-Set Insert Bore (Standard / Voron) | Insert Min Boss OD | Socket Head Counterbore (Dia × Depth) | Hex Nut Trap (Across Flats × Depth) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **M2** | 2.2 / 2.35 | 1.75 | 3.2 | 6.4 | 4.3 × 2.2 | 4.2 × 1.8 |
| **M2.5** | 2.75 / 2.9 | 2.20 | 3.5 / 4.0 | 7.2 | 5.0 × 2.7 | 5.2 × 2.2 |
| **M3** | 3.25 / 3.4 | 2.70 | 4.0 / 4.6 (Voron) | 8.0 | 6.0 × 3.2 | 5.7 × 2.6 |
| **M4** | 4.3 / 4.5 | 3.60 | 5.6 | 10.0 | 7.6 × 4.2 | 7.2 × 3.4 |
| **M5** | 5.3 / 5.5 | 4.50 | 6.4 | 11.6 | 9.2 × 5.2 | 8.2 × 4.2 |
| **M6** | 6.4 / 6.6 | 5.40 | 8.0 | 14.0 | 11.0 × 6.2 | 10.3 × 5.2 |

- **Built-in helpers**: Use `heat_set_boss(cx, cy, z0, height, size="M3", voron=False)` for pre-chamfered brass insert standoffs, and `counterbore_hole(..., from_top=False, sacrificial_bridge=0.4)` whenever a screw enters from `Z=0` upward into a recessed counterbore ceiling so no floating circular ring droops in mid-air.

## 2. Press Magnets, Bearings & Dowels
- **Round Neodymium Magnets (`6×2 mm`, `6×3 mm`, `8×3 mm`, `10×3 mm`)**:
  - Glue-in pocket: `+0.20 mm` diameter, `+0.15 mm` depth (e.g., `6.20 × 2.15 mm` standard Gridfinity `6×2` magnet pocket, or `6.20 × 3.15 mm` for `6×3`).
  - Friction press-fit (PLA): `+0.10 mm` diameter with a `1.5 mm` rear ejection hole or crush ribs.
- **Ball Bearings (608: `22 × 8 × 7 mm`, 625ZZ: `16 × 5 × 5 mm`)**:
  - Outer bore press-fit: `+0.10 to +0.15 mm` on OD (`22.12 mm` for 608) + `0.6 mm` 45° entry chamfer + `1.0 mm` axial seating shoulder (`OD - 2.5 mm`).
  - Inner shaft post: `-0.10 mm` on ID (`7.90 mm` for 608) with a central M3/M4 screw reinforcement bore so layer lines do not shear.

## 3. Cantilever Snap-Fits & Living Hinges
- **Orientation rule**: Always orient cantilever snap hooks so bending stress runs **along printed filament perimeters (XY plane)** — never bend a thin vertical post across Z layer lines.
- **PLA cantilever dimensions**: Thickness `1.2–1.6 mm`, length `>= 8 × thickness` (`10–15 mm`), undercut catch `0.6–0.9 mm`, entry ramp `25–30°`, root fillet `>= 1.2 mm`. PETG tolerates ~2× more deflection than matte/silk PLA.

## 4. Text, Logos & Surface Detailing
- **XY top/bottom face text**: Stroke width `>= 0.85 mm` (`>= 0.60 mm` with Arachne wall generator), cap height `>= 6.0 mm`, deboss/emboss `0.60 mm` (3 layers at `0.20 mm`).
- **Vertical wall text (XZ / YZ)**: Renders sharper than top-surface text; keep depth `0.5–0.7 mm`.

## 5. Bambu Lab Printer Build Volumes & Slicer Notes
- **A1 mini**: `180 × 180 × 180 mm`
- **A1**: `256 × 256 × 256 mm` (full plate usable)
- **P1P / P1S / X1C / X1E**: `256 × 256 × 256 mm` (default `18 × 28 mm` front-left filament-cutter keep-out zone; keep full-width rectangular footprints `<= 246 mm` in X or Y, or shift past `Y > 28 mm`).
- **H2D**: `350 × 320 × 325 mm` (single nozzle) / `300 × 320 × 325 mm` (dual-nozzle overlap zone).
- **Diagonal fit formula**: A narrow bar of width `W` and length `L` fits a square bed of side `S` at 45° when `(L + W) / 1.4142 <= S - 2` (e.g., a `300 × 45 mm` bar fits a `256 × 256 mm` bed at 45°).
