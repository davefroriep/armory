# Cardio Drop-In USB-C Phone Docks — Production Specification (`AirBike v1.5` + `T101 v1.4` + `T101 Flex v1.0`)

## Executive Summary

Ultra-low-profile, **left-side (`-X`) wire exit** **PETG Drop-In USB-C Phone Docks** engineered for Dave Froriep's **Google Pixel 10 Pro XL in a Spigen Tough Armor MagFit case** (plus `+3.00 mm` extra width & tighter `R = 8.50 mm` bottom corners on the Horizon T101 for Jenna's case) paired with an **AINOPE 240W Right-Angle USB-C cable**. All docks route the cable exclusively out the left (`-X`) side via a two-stage taper (`Ø8.10 mm` stalk pocket → `Ø7.60 mm` boot channel to `5.0 mm` from the left edge → `Ø5.20 mm` final `5.0 mm` exit collar), while leaving the **entire right (`+X`) side 100% solid PETG** for stiffness and retention.

- **Assault AirBike Elite (`airbike_dock_v1_5_base.step` + `airbike_dock_v1_5_cap.step` — Full-Width Pocket Base + `-1.50 mm` Tip-Exposed Shelf, `R = 13.00 mm`, `82.94 mm` Width):** Preserves the `v1.4` USB-C barrel position (`Y_barrel_ctr = 11.90 mm`), full-width `89.40 mm` bottom pocket support (`Y ∈ [0.00, 12.50 mm]`), `34.6°` front Cap bevel, and `2.50 mm` floating right button relief (`X > +19.00 mm`, `Y > 12.50 mm`), while dropping the phone pocket floor by `1.50 mm` (`SHELF_T = 1.10 mm` → `Y_shelf = 17.05 mm`) to expose `+1.50 mm` more USB-C charger tip, tightening bottom corner radii by `4.00 mm` (`R = 17.00 → 13.00 mm`), and narrowing overall pocket width by `0.50 mm` (`83.44 → 82.94 mm`), locked with `3×` `DRC 10` cantilever snaps (`-39.75`, `+14.3`, `+32 mm`).
- **Horizon T101 Treadmill (`t101_dock_v1_4_base.step` + `t101_dock_v1_4_cap.step` — 2-Piece Open-Back Snap-Fit):** `14.50 mm` total depth, `1.00 mm` ultra-low bottom floor (`Y_shelf = 11.70 mm`, only `4.60 mm` above the `7.10 mm` T101 lip), `86.44 mm` inner wing span (`+2.00 mm` wider than `v1.3` for Jenna's case, `29.00 mm` tall, `R = 8.50 mm` bottom inner corner radii), `3×` `DRC 10` cantilever snap tabs (`±41.50 mm` upper + `+28.00 mm` lower-right) + left-end registration pin, and twin `8.50 mm` front corner catch lips (`68.50 mm` open swipe zone).
- **Horizon T101 Flex-Cheek Adjustable (`t101_dock_flex_v1_0_base.step` + `t101_dock_flex_v1_0_cap.step` + `t101_dock_flex_v1_0_pocket_test_5mm.step` — Dual-Phone Anti-Rattle Rev):** Preserves the identical `T101 v1.4` lower cradle, `14.50 mm` open-back Cap, and full `86.44 mm` (`R = 8.50 mm`) bottom flare clearance across the first `20.00 mm` (`Y ∈ [11.70, 31.70 mm]`) for Jenna's case, while extending side arms `+25.00 mm` taller (`54.00 mm` total above shelf, `Y_top = 65.70 mm`, `22 mm` below Vol-) with twin print-in-place `1.50 mm` PETG cantilever flex cheeks (`79.60 mm` resting crown width across `h = 43..47 mm`, `85.80 mm` lead-in mouth, `1.20 mm` U-slotted relief gap, `2.80 mm` rigid outer backing spine hard-stopping at `88.84 mm`). Includes a standalone `5.00 mm` thick pocket test slice (`t101_dock_flex_v1_0_pocket_test_5mm.step`) for fast fit verification.
- **Headless Spin Bike (`spin_dock` — Pending Measurements):** Tighter `83.44 mm` flush handlebar "bathtub tray" planned once caliper measurements `S1–S6` are provided.

---

## 1. Ground-Truth Caliper & Production Dimensions

| Subsystem | Parameter | Production Value | Notes |
| :--- | :--- | :--- | :--- |
| **Shared Wing & USB Interface** | T101 Shelf / AirBike Exposed Shelf | `2.60 mm` / `1.10 mm` | T101 `2.60 mm`; AirBike `1.10 mm` (`-1.50 mm` lower for `+1.50 mm` USB-C tip) |
| | Neck Slot (`X × Z`) | `12.20 × 6.10 mm` | `0.40 mm` top bevel; clears `11.48 × 5.78 mm` AINOPE neck |
| | Center `Ø8.10 mm` Barrel Nest | `X ∈ [-14.50, +10.50]` (`25.0 mm`) | `+2.0 mm` longer on left; `+1.75 mm` spare past `8.75 mm` right cap |
| | First Taper (`Ø7.60 mm`, `-X` only) | `X ∈ [-(half_w - 5.0), -14.50]` | Runs to `5.00 mm` from left outer edge |
| | Final Exit (`Ø5.20 mm`, `-X` only) | `5.00 mm` collar at `-X` edge | Right side (`X > +10.50 mm`) **100% solid PETG** |
| | Wing Height & Lead-In Bevel | `29.00 mm` / `2.0 × 45°` | `47.0 mm` below Vol- button (`R = 13.00` AirBike, `R = 8.50` T101) |
| **Assault AirBike Elite (`v1.5`)** | Inner Wing Span / Outer Width | `82.94 mm` / `89.40 mm` | `-0.50 mm` snugger width + `R = 13.00 mm` (`-4.00 mm` corners) |
| | Full-Width Pocket Tongue | `89.40 mm` W (`Y ∈ [0, 12.50]`), `Z = 6.00 → 8.80 mm` | Full-width bottom stability in pocket (`4.80 mm` heel slope); upper stops `X = +19` |
| | Seamless Front Cap & Right Relief | `Z_total = 14.30 mm`, `Z_right_back = 2.50 mm` | `34.6°` front bevel (`Y = 6.50 → 10.30`); `Y > 12.50` floats `2.50 mm` above buttons |
| | Low Profile USB, Snaps & Catch Lips | `Y_barrel_ctr = 11.90`, `Y_shelf = 17.05 mm` | `1.10 mm` shelf (`+1.5 mm` tip); `3× DRC 10` snaps (`-39.75, +14.3, +32`) + `14.20 mm` lips |
| **Horizon T101 Treadmill (`v1.4`)** | Inner Wing Span / Outer Width | `86.44 mm` / `92.90 mm` | `+2.00 mm` wider (`84.44 → 86.44 mm`), `R = 8.50 mm` corners for Jenna's case |
| | Open-Back Depth & Floor | `14.50 mm` deep / `1.00 mm` floor | `-0.50 mm` slimmer than `v1.2`; `Y_barrel_ctr = 5.05`, `Y_shelf = 11.70` |
| | Split Plane / Corner Catch Lips | `Z_split = 8.80 mm` / `8.50 mm` tall | `3× DRC 10` tabs (`±41.50 mm`, `+28.00 mm`) + `68.50 mm` swipe zone |
| **Horizon T101 Flex (`v1.0`)** | Lower Flare Pocket (`0–20 mm`) | `86.44 mm` W / `R = 8.50 mm` | Preserves full bottom flare clearance across `Y ∈ [11.70, 31.70 mm]` |
| | Tall Arms / Rest Crown / Mouth | `54.00 mm` / `79.60 mm` / `85.80 mm` | `+25.00 mm` taller arms (`Y_top = 65.70 mm`), `1.50 mm` PETG flex cheeks (`h = 43..47 mm`) |
| | Relief Slot / Backing Spine | `1.20 mm` U-slot / `2.80 mm` spine | Outer `|X| = 48.72 mm` (`97.44 mm` total W); hard stops flex at `88.84 mm` |
| | Pocket Test Print (`test_5mm`) | `5.00 mm` Z-height (`97.44 × 65.70 mm`) | Standalone pocket-only test slice (zero USB pocket/Cap; `0.38×` spring force of full dock) |

---

## 2. Bill of Materials (BOM)

| Item | Qty | Specification / Part | Purpose | Source / Status |
| :--- | :--- | :--- | :--- | :--- |
| 1 | 2 | **AirBike Elite 2-Piece Dock** (`airbike_dock_v1_5_base.step`, `airbike_dock_v1_5_cap.step`) | Full-width `89.40 mm` pocket Base + `-1.5 mm` `Y_shelf=17.05 mm` (`R13`/`82.94`) Cap | `models/` (Flash Studio PETG) |
| 2 | 2 | **Horizon T101 2-Piece Dock** (`t101_dock_v1_4_base.step`, `t101_dock_v1_4_cap.step`) | Open-back `14.50 mm` (`86.44 mm` / `R8.5`) cradle + `3×` snap Cap | `models/` (Flash Studio PETG) |
| 3 | 3 | **Horizon T101 Flex-Cheek v1.0** (`t101_dock_flex_v1_0_base.step`, `t101_dock_flex_v1_0_cap.step`, `t101_dock_flex_v1_0_pocket_test_5mm.step`) | `+25 mm` tall dual-phone flex-cheek dock + standalone `5.00 mm` pocket test print | `models/` (Flash Studio PETG) |
| 4 | 2–3 | **AINOPE 240W Right-Angle USB-C Cable** (`6.6 ft`, USB-C to USB-C) | Left-exiting (`-X`) right-angle charge lead | Purchased (in hand) |
| 5 | 2–3 | **20 W–45 W USB-C PD Wall Adapter** | Cool-running wired PPS/PD charging supply | Gym outlet / power strip |
| 6 | 2 strips | **3M VHB Heavy-Duty Mounting Tape** (`~85 × 12 mm`, `1.1 mm` thick) | Secures AirBike heel / T101 floor in console slot | Shop stock |

---

## 3. Flash Studio Production Print Settings (Adventurer 5M Pro)

- **Filament Preset:** `PETG - Anti-Stringing`
- **Process Preset:** `PETG - Strength 0.20mm` (no new preset needed — already uses Arachne, 6 walls, 50% gyroid, 5 top/bottom layers, slow walls for snap strength, and 0% supports)
- **Orientation:** Import `.step` directly — all 7 parts (`airbike_dock_v1_5_base.step`, `airbike_dock_v1_5_cap.step`, `t101_dock_v1_4_base.step`, `t101_dock_v1_4_cap.step`, `t101_dock_flex_v1_0_base.step`, `t101_dock_flex_v1_0_cap.step`, and `t101_dock_flex_v1_0_pocket_test_5mm.step`) already sit flat at `Z = 0.00 mm` with zero supports needed.

---

## 4. Gate 4 & Gate 5 Verification + Interactive Inspector

- **Gate 4 OpenCASCADE BRep Verification (100% PASS across all production docks):**
  - **Assault AirBike Elite `v1.5` (`verify_cad_kernel.py`):** Single valid watertight solids (`Check 1, 2, 2b`), 0 slicer overhangs (`DRC 29`), `0.000000 mm³` mated Base + Cap interference (`Check 5`), split-line chiral parity verified (`DRC 34`), `3/3` slotted cantilever snap tabs passing (`Check 8g-snap`), `0.000000 mm³` collision against `Phone(82.84 mm, R13)` + seated `-X` AINOPE plug, and `DRC 22` spec check passing.
  - **Horizon T101 `v1.4` (`verify_cad_kernel.py`):** Single valid watertight solids (`Check 1, 2, 2b`), 0 slicer overhangs (`DRC 29`), `0.000000 mm³` mated Base + Cap interference (`Check 5`), `60.9%` (`56/92`) split-line chiral parity verified (`DRC 34`), `3/3` slotted cantilever snap tabs passing (`Check 8g-snap`), `0.000000 mm³` collision against Jenna's `86.34 mm` (`R = 8.50 mm`) case + Dave's `83.34 mm` (`R = 17.00 mm`) case + `-X` AINOPE plug, and `DRC 22` spec check passing.
  - **Horizon T101 Flex-Cheek `v1.0` + `5 mm` Pocket Test (`verify_cad_kernel.py` + OCCT `test_5mm` check):** Single valid watertight solids (`Check 1, 2, 2b`), 0 slicer overhangs (`DRC 29`), `0.000000 mm³` mated Base + Cap interference (`Check 5`), split-line chiral parity verified (`DRC 34`), `3/3` snaps passing (`Check 8g-snap`), `0.000000 mm³` collision against `JennaFlare(86.34, R8.5, H20)`, `RestingThroat(79.50)`, `SlotGap (>= 1.00 mm)`, and `-X` AINOPE plug, and `DRC 22` spec check passing.
- **Interactive Pan-and-Zoom Visual Inspector (`DRC 43`):** [cardio_phone_docks_inspector.html](file:///C:/Users/davef/.gemini/antigravity/brain/7961387b-ce2c-4c21-9c91-72d9289be6d7/cardio_phone_docks_inspector.html)
- **PyVista 3D Production Renders:**
  - [airbike_v1_5_exploded_3d.png](file:///C:/Users/davef/.gemini/antigravity/brain/7961387b-ce2c-4c21-9c91-72d9289be6d7/airbike_v1_5_exploded_3d.png) | [airbike_v1_5_brep_3d.png](file:///C:/Users/davef/.gemini/antigravity/brain/7961387b-ce2c-4c21-9c91-72d9289be6d7/airbike_v1_5_brep_3d.png)
  - [t101_v1_4_exploded_3d.png](file:///C:/Users/davef/.gemini/antigravity/brain/7961387b-ce2c-4c21-9c91-72d9289be6d7/t101_v1_4_exploded_3d.png) | [t101_v1_4_brep_3d.png](file:///C:/Users/davef/.gemini/antigravity/brain/7961387b-ce2c-4c21-9c91-72d9289be6d7/t101_v1_4_brep_3d.png)
  - [t101_flex_v1_0_exploded_3d.png](file:///C:/Users/davef/.gemini/antigravity/brain/7961387b-ce2c-4c21-9c91-72d9289be6d7/t101_flex_v1_0_exploded_3d.png) | [t101_flex_v1_0_brep_3d.png](file:///C:/Users/davef/.gemini/antigravity/brain/7961387b-ce2c-4c21-9c91-72d9289be6d7/t101_flex_v1_0_brep_3d.png) | [t101_flex_v1_0_pocket_test_5mm_3d.png](file:///C:/Users/davef/.gemini/antigravity/brain/7961387b-ce2c-4c21-9c91-72d9289be6d7/t101_flex_v1_0_pocket_test_5mm_3d.png)
