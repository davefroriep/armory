# Cardio Drop-In USB-C Phone Docks — Production Specification (`AirBike v1.4` + `T101 v1.4`)

## Executive Summary

Ultra-low-profile, **left-side (`-X`) wire exit** **PETG Drop-In USB-C Phone Docks** engineered for Dave Froriep's **Google Pixel 10 Pro XL in a Spigen Tough Armor MagFit case** (plus `+3.00 mm` extra width & tighter `R = 8.50 mm` bottom corners on the Horizon T101 for Jenna's case) paired with an **AINOPE 240W Right-Angle USB-C cable**. Both docks route the cable exclusively out the left (`-X`) side via a two-stage taper (`Ø8.10 mm` stalk pocket → `Ø7.60 mm` boot channel to `5.0 mm` from the left edge → `Ø5.20 mm` final `5.0 mm` exit collar), while leaving the **entire right (`+X`) side 100% solid PETG** for stiffness and retention.

- **Assault AirBike Elite (`airbike_dock_v1_4_base.step` + `airbike_dock_v1_4_cap.step` — Full-Width Pocket Base + `6.65 mm` Lower Seamless Front):** Fixes `v1.3`'s high perch and half-support wobble by running the Base pocket tongue (`Y ∈ [0.00, 12.50 mm]`, `4.80 mm` heel slope, `6.00 mm` nose) across the **entire `89.90 mm` width** inside the hard-plastic pocket, dropping the phone shelf `6.65 mm` lower (`Y_shelf = 18.55 mm`), tapering the seamless front Cap at a clean `34.6°` bevel (`Y = 6.50 → 10.30 mm`), and floating ONLY the right upper Cap/wing (`X > +19.00 mm`, `Y > 12.50 mm`) `2.50 mm` clear above `CONNECT Bluetooth` / `CHANGE UNITS` / Clock / Speaker buttons, locked with `3×` wide-spaced `DRC 10` cantilever snaps (`-36`, `+14.3`, `+32 mm`).
- **Horizon T101 Treadmill (`t101_dock_v1_4_base.step` + `t101_dock_v1_4_cap.step` — 2-Piece Open-Back Snap-Fit):** `14.50 mm` total depth, `1.00 mm` ultra-low bottom floor (`Y_shelf = 11.70 mm`, only `4.60 mm` above the `7.10 mm` T101 lip), `86.44 mm` inner wing span (`+2.00 mm` wider than `v1.3` for Jenna's case, `29.00 mm` tall, `R = 8.50 mm` bottom inner corner radii), `3×` `DRC 10` cantilever snap tabs (`±41.50 mm` upper + `+28.00 mm` lower-right) + left-end registration pin, and twin `8.50 mm` front corner catch lips (`68.50 mm` open swipe zone).
- **Headless Spin Bike (`spin_dock` — Pending Measurements):** Tighter `83.44 mm` flush handlebar "bathtub tray" planned once caliper measurements `S1–S6` are provided.

---

## 1. Ground-Truth Caliper & Production Dimensions

| Subsystem | Parameter | Production Value | Notes |
| :--- | :--- | :--- | :--- |
| **Shared Wing & USB Interface** | Landing Shelf Above USB Barrel | `2.60 mm` | `2.75 mm` measured gap (`0.15 mm` positive-click margin) |
| | Neck Slot (`X × Z`) | `12.20 × 6.10 mm` | `0.40 mm` top bevel; clears `11.48 × 5.78 mm` AINOPE neck |
| | Center `Ø8.10 mm` Barrel Nest | `X ∈ [-14.50, +10.50]` (`25.0 mm`) | `+2.0 mm` longer on left; `+1.75 mm` spare past `8.75 mm` right cap |
| | First Taper (`Ø7.60 mm`, `-X` only) | `X ∈ [-(half_w - 5.0), -14.50]` | Runs to `5.00 mm` from left outer edge |
| | Final Exit (`Ø5.20 mm`, `-X` only) | `5.00 mm` collar at `-X` edge | Right side (`X > +10.50 mm`) **100% solid PETG** |
| | Wing Height & Lead-In Bevel | `29.00 mm` / `2.0 × 45°` | `47.0 mm` below Vol- button (`R = 17.00` AirBike, `R = 8.50` T101) |
| **Assault AirBike Elite (`v1.4`)** | Inner Wing Span / Outer Width | `83.44 mm` / `89.90 mm` | Snug pocket (`R = 17.00 mm`) for Dave's Spigen Pixel 10 Pro XL (`83.34 mm`) |
| | Full-Width Pocket Tongue | `89.90 mm` W (`Y ∈ [0, 12.50]`), `Z = 6.00 → 8.80 mm` | Full-width bottom stability in pocket (`4.80 mm` heel slope); upper stops `X = +19` |
| | Seamless Front Cap & Right Relief | `Z_total = 14.30 mm`, `Z_right_back = 2.50 mm` | `34.6°` front bevel (`Y = 6.50 → 10.30`); `Y > 12.50` floats `2.50 mm` above buttons |
| | Low Profile USB, Snaps & Catch Lips | `Y_barrel_ctr = 11.90`, `Y_shelf = 18.55 mm` | `6.65 mm` lower than `v1.3`; `3× DRC 10` snaps (`-36, +14.3, +32`) + `14.20 mm` lips |
| **Horizon T101 Treadmill (`v1.4`)** | Inner Wing Span / Outer Width | `86.44 mm` / `92.90 mm` | `+2.00 mm` wider (`84.44 → 86.44 mm`), `R = 8.50 mm` corners for Jenna's case |
| | Open-Back Depth & Floor | `14.50 mm` deep / `1.00 mm` floor | `-0.50 mm` slimmer than `v1.2`; `Y_barrel_ctr = 5.05`, `Y_shelf = 11.70` |
| | Split Plane / Corner Catch Lips | `Z_split = 8.80 mm` / `8.50 mm` tall | `3× DRC 10` tabs (`±41.50 mm`, `+28.00 mm`) + `68.50 mm` swipe zone |

---

## 2. Bill of Materials (BOM)

| Item | Qty | Specification / Part | Purpose | Source / Status |
| :--- | :--- | :--- | :--- | :--- |
| 1 | 2 | **AirBike Elite 2-Piece Dock** (`airbike_dock_v1_4_base.step`, `airbike_dock_v1_4_cap.step`) | Full-width `89.90 mm` pocket Base + low `18.55 mm` seamless Cap (`2.5 mm` relief) | `models/` (Flash Studio PETG) |
| 2 | 2 | **Horizon T101 2-Piece Dock** (`t101_dock_v1_4_base.step`, `t101_dock_v1_4_cap.step`) | Open-back `14.50 mm` (`86.44 mm` / `R8.5`) cradle + `3×` snap Cap | `models/` (Flash Studio PETG) |
| 3 | 2–3 | **AINOPE 240W Right-Angle USB-C Cable** (`6.6 ft`, USB-C to USB-C) | Left-exiting (`-X`) right-angle charge lead | Purchased (in hand) |
| 4 | 2–3 | **20 W–45 W USB-C PD Wall Adapter** | Cool-running wired PPS/PD charging supply | Gym outlet / power strip |
| 5 | 2 strips | **3M VHB Heavy-Duty Mounting Tape** (`~85 × 12 mm`, `1.1 mm` thick) | Secures AirBike heel / T101 floor in console slot | Shop stock |

---

## 3. Flash Studio Production Print Settings (Adventurer 5M Pro)

- **Filament Preset:** `PETG - Anti-Stringing`
- **Process Preset:** `PETG - Strength 0.20mm` (no new preset needed — already uses Arachne, 6 walls, 50% gyroid, 5 top/bottom layers, slow walls for snap strength, and 0% supports)
- **Orientation:** Import `.step` directly — all 4 parts (`airbike_dock_v1_4_base.step`, `airbike_dock_v1_4_cap.step`, `t101_dock_v1_4_base.step`, `t101_dock_v1_4_cap.step`) already sit flat at `Z = 0.00 mm` with zero supports needed.

---

## 4. Gate 4 & Gate 5 Verification + Interactive Inspector

- **Gate 4 OpenCASCADE BRep Verification (100% PASS on both production docks):**
  - **Assault AirBike Elite `v1.4` (`verify_cad_kernel.py`):** Single valid watertight solids (`Check 1, 2, 2b`), 0 slicer overhangs (`DRC 29`), `0.000000 mm³` mated Base + Cap interference (`Check 5`), split-line chiral parity verified (`DRC 34`), `3/3` slotted cantilever snap tabs passing (`Check 8g-snap`), `0.000000 mm³` collision against `DavePhone(83.34 mm, R17)` + seated `-X` AINOPE plug, and `DRC 22` spec check passing.
  - **Horizon T101 `v1.4` (`verify_cad_kernel.py`):** Single valid watertight solids (`Check 1, 2, 2b`), 0 slicer overhangs (`DRC 29`), `0.000000 mm³` mated Base + Cap interference (`Check 5`), `60.9%` (`56/92`) split-line chiral parity verified (`DRC 34`), `3/3` slotted cantilever snap tabs passing (`Check 8g-snap`), `0.000000 mm³` collision against Jenna's `86.34 mm` (`R = 8.50 mm`) case + Dave's `83.34 mm` (`R = 17.00 mm`) case + `-X` AINOPE plug, and `DRC 22` spec check passing.
- **Interactive Pan-and-Zoom Visual Inspector (`DRC 43`):** [cardio_phone_docks_inspector.html](file:///C:/Users/davef/.gemini/antigravity/brain/7961387b-ce2c-4c21-9c91-72d9289be6d7/cardio_phone_docks_inspector.html)
- **PyVista 3D Production Renders:**
  - [airbike_v1_4_exploded_3d.png](file:///C:/Users/davef/.gemini/antigravity/brain/7961387b-ce2c-4c21-9c91-72d9289be6d7/airbike_v1_4_exploded_3d.png) | [airbike_v1_4_brep_3d.png](file:///C:/Users/davef/.gemini/antigravity/brain/7961387b-ce2c-4c21-9c91-72d9289be6d7/airbike_v1_4_brep_3d.png)
  - [t101_v1_4_exploded_3d.png](file:///C:/Users/davef/.gemini/antigravity/brain/7961387b-ce2c-4c21-9c91-72d9289be6d7/t101_v1_4_exploded_3d.png) | [t101_v1_4_brep_3d.png](file:///C:/Users/davef/.gemini/antigravity/brain/7961387b-ce2c-4c21-9c91-72d9289be6d7/t101_v1_4_brep_3d.png)
