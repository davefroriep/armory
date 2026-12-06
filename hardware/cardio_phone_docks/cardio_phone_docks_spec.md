# Cardio Drop-In USB-C Phone Docks — Production Specification (`AirBike v1.2` + `T101 v1.3`)

## Executive Summary

Ultra-low-profile, **left-side (`-X`) wire exit** **PETG Drop-In USB-C Phone Docks** engineered for Dave Froriep's **Google Pixel 10 Pro XL in a Spigen Tough Armor MagFit case** (plus `+1.00 mm` extra width on the Horizon T101 for his wife's phone) paired with an **AINOPE 240W Right-Angle USB-C cable**. Both docks route the cable exclusively out the left (`-X`) side via a two-stage taper (`Ø8.10 mm` stalk pocket → `Ø7.60 mm` boot channel to `5.0 mm` from the left edge → `Ø5.20 mm` final `5.0 mm` exit collar), while leaving the **entire right (`+X`) side 100% solid PETG** for stiffness and retention.

- **Assault AirBike Elite (`airbike_dock_v1_2.step` — 1-Piece Monolithic PETG):** Zero-lift open-front snap-in U-channel (`Y_shelf = 15.15 mm`, `10.05 mm` lower than `v1.1`) with Dave's `2.00 mm` heel trim (`5.65 → 0.00 mm` bottom slope), `10.00 → 13.00 mm` tapered front pod plug, `7.55 mm` captive snap-in throat (`Ø8.10 mm` barrel seat), `83.44 mm` snug inner wing span (`29.00 mm` tall, `R = 17.00 mm` bottom inner corner radii), and open LCD back.
- **Horizon T101 Treadmill (`t101_dock_v1_3_base.step` + `t101_dock_v1_3_cap.step` — 2-Piece Open-Back Snap-Fit):** `14.50 mm` total depth (`-0.50 mm` slimmer than `v1.2`), `1.00 mm` ultra-low bottom floor (`Y_shelf = 11.70 mm`, only `4.60 mm` above the `7.10 mm` T101 lip), `84.44 mm` inner wing span (`+1.00 mm` wider for wife's phone, `29.00 mm` tall, `R = 17.00 mm`), `3×` `DRC 10` cantilever snap tabs + left-end registration pin, and twin `8.50 mm` front corner catch lips (`62.5 mm` open swipe zone).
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
| | Wing Height & Bottom Corner Radius | `29.00 mm` / `R = 17.00 mm` | `47.0 mm` below Vol- button; `2.0 × 45°` top lead-in bevels |
| **Assault AirBike Elite (`v1.2`)** | Inner Wing Span / Outer Width | `83.44 mm` / `89.90 mm` | Tighter pocket for Dave's Spigen Pixel 10 Pro XL (`83.34 mm`) |
| | Profile (`2 mm` Heel Trim + Taper) | `Z = 0..10.00 → 13.00 mm`, `Y_floor = 5.65 → 0.00` | `Y_barrel_ctr = 8.50 mm`, `Y_shelf = 15.15 mm` (1-piece snap-in U) |
| | Captive Snap-In U-Throat (`+Z` front) | `7.55 mm` (`Ø8.10 mm` barrel seat) | `52°` support-free retention lip (`0.32 mm` snap click) |
| **Horizon T101 Treadmill (`v1.3`)** | Inner Wing Span / Outer Width | `84.44 mm` / `90.90 mm` | `+1.00 mm` wider (`83.44 → 84.44 mm`) for wife's phone too |
| | Open-Back Depth & Floor | `14.50 mm` deep / `1.00 mm` floor | `-0.50 mm` slimmer than `v1.2`; `Y_barrel_ctr = 5.05`, `Y_shelf = 11.70` |
| | Split Plane / Corner Catch Lips | `Z_split = 8.80 mm` / `8.50 mm` tall | `3× DRC 10` tabs (`TONGUE_H = 3.20`) + `-X` locating pin |

---

## 2. Bill of Materials (BOM)

| Item | Qty | Specification / Part | Purpose | Source / Status |
| :--- | :--- | :--- | :--- | :--- |
| 1 | 1 | **AirBike Elite 1-Piece Dock** (`airbike_dock_v1_2.step`) | Monolithic PETG open-front snap-in cradle | `models/` (Flash Studio PETG) |
| 2 | 2 | **Horizon T101 2-Piece Dock** (`t101_dock_v1_3_base.step`, `t101_dock_v1_3_cap.step`) | Open-back `14.50 mm` cradle + `3×` snap Cap | `models/` (Flash Studio PETG) |
| 3 | 2–3 | **AINOPE 240W Right-Angle USB-C Cable** (`6.6 ft`, USB-C to USB-C) | Left-exiting (`-X`) right-angle charge lead | Purchased (in hand) |
| 4 | 2–3 | **20 W–45 W USB-C PD Wall Adapter** | Cool-running wired PPS/PD charging supply | Gym outlet / power strip |
| 5 | 2 strips | **3M VHB Heavy-Duty Mounting Tape** (`~85 × 12 mm`, `1.1 mm` thick) | Secures AirBike heel / T101 floor in console slot | Shop stock |

---

## 3. Flash Studio Production Print Settings (Adventurer 5M Pro)

- **Material:** **PETG** (mandatory for `7.55 mm` U-channel snap flexibility, `1.50 mm` cantilever tabs, and gym sweat/heat durability; do not use brittle PLA).
- **Orientation:** Import `.step` directly — all 3 parts already rest flat at `Z = 0.00 mm` (`AIRBIKE v1.2` flat on LCD back, `T101 BASE v1.3` flat on back, `T101 v1.3` Cap flat on front face).
- **Quality & Strength:** `0.20 mm` layer height (`0.40 mm` nozzle), **4 wall loops**, **5 top / 5 bottom shell layers**, **25% Gyroid infill**, **Wall generator: Arachne** (recommended so `1.00 mm` floor & thin lips print cleanly).
- **Supports & Adhesion:** **Supports: OFF (0% supports)**, **Brim: OFF** (all parts include built-in `Z = 0` anti-elephant-foot chamfers), **Seam position: Aligned or Back** (keeps the inside wing guide rails smooth).
- **Speed / Cooling:** Standard Flash Studio Generic PETG profile (`245–250 °C` nozzle, `75–80 °C` textured PEI bed, part fan `30–40%` max for strong layer adhesion across the `Z`-axis snap tabs).

---

## 4. Gate 4 & Gate 5 Verification + Interactive Inspector

- **Gate 4 OpenCASCADE BRep Verification (100% PASS on both production docks):**
  - **Horizon T101 `v1.3` (`verify_cad_kernel.py`):** Single valid watertight solids (`Check 1, 2, 2b`), 0 slicer overhangs (`DRC 29`), `0.000000 mm³` mated Base + Cap interference (`Check 5`), `64.6%` (`62/96`) split-line chiral parity (`DRC 34`), `3/3` slotted cantilever snap tabs passing (`Check 8g-snap`), `0.000000 mm³` collision against `84.34 mm` wide `R = 17` phone + `-X` AINOPE plug, and `DRC 22` spec check passing.
  - **Assault AirBike Elite `v1.2` (`DRC 29` + watertight BRep):** Single valid watertight solid (`89.90 × 44.15 × 13.00 mm`, `1009.2 mm²` flat `Z = 0` bed, `13986.51 mm³`), 0 slicer overhangs (`52°` snap-in throat & `2 mm`-trimmed heel verified), and `0.000000 mm³` collision against `R = 17` phone + seated `-X` AINOPE plug.
- **Interactive Pan-and-Zoom Visual Inspector (`DRC 43`):** [cardio_phone_docks_inspector.html](file:///C:/Users/davef/.gemini/antigravity/brain/7961387b-ce2c-4c21-9c91-72d9289be6d7/cardio_phone_docks_inspector.html)
- **PyVista 3D Production Renders:**
  - [airbike_v1_2_context_3d.png](file:///C:/Users/davef/.gemini/antigravity/brain/7961387b-ce2c-4c21-9c91-72d9289be6d7/airbike_v1_2_context_3d.png)
  - [t101_v1_3_exploded_3d.png](file:///C:/Users/davef/.gemini/antigravity/brain/7961387b-ce2c-4c21-9c91-72d9289be6d7/t101_v1_3_exploded_3d.png) | [t101_v1_3_brep_3d.png](file:///C:/Users/davef/.gemini/antigravity/brain/7961387b-ce2c-4c21-9c91-72d9289be6d7/t101_v1_3_brep_3d.png)
