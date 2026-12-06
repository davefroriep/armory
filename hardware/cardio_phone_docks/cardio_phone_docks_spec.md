# Cardio Drop-In USB-C Phone Docks (`v1.0`) — Master Engineering Specification

## Executive Summary

Low-profile, two-piece snap-fit **PETG Drop-In USB-C Phone Docks (`v1.0`)** engineered specifically for Dave Froriep's **Google Pixel 10 Pro XL in a Spigen Tough Armor MagFit case** paired with an **AINOPE 240W Right-Angle USB-C cable** across the home cardio fleet. Each dock locks the rigid AINOPE aluminum L-barrel dead-center beneath a solid `2.60 mm` PETG landing shelf (`0.15 mm` positive-click engagement margin under the `2.75 mm` measured case-to-barrel gap) so all phone weight and treadmill/bike vibration transfers into the shelf rather than the USB-C port, while `24.0 mm` flared side wings funnel the phone straight onto the plug one-handed with symmetric left-or-right cord exit.

- **Assault AirBike Elite (`airbike_dock_v1_0`):** Contoured `6.64 → 10.29 mm` sloped-wedge bottom shoe (`14.10 mm` deep) keys snugly into the console pod slot beneath the LCD (`107.98 mm` wide, `14.16 mm` off LCD), leaving the back open above the shelf so the phone rests directly against the Assault LCD bezel.
- **Horizon T101 Treadmill (`t101_dock_v1_0`):** Square-bottom shoe (`16.60 mm` deep) seats flush inside the `16.91 mm` top "Bluetooth" reading trough (`7.10 mm` front lip) with a `1.60 mm` rear backplate and twin `8.50 mm` front corner catch lips (leaving the center `68.0 mm` wide open for swipe-up home gestures and keeping the amber LED display unobstructed below).
- **Headless Spin Bike (`spin_dock` — Pending Measurements):** Flush handlebar "bathtub tray" architecture planned once caliper measurements `S1–S6` of the two inner handlebar stubs are provided.

---

## 1. Ground-Truth Caliper Inputs

| Subsystem | Parameter | Measured Value | Design Allocation |
| :--- | :--- | :--- | :--- |
| **Pixel 10 Pro XL + Spigen Tough Armor MagFit** | Overall Width (`P1`) | `83.34 mm` | Wing inner span `83.94 mm` (`+0.30 mm`/side), outer width `90.40 mm` |
| | Thickness (`P2`) | `13.07 mm` | T101 slot `13.32 mm`; AirBike open-back (`13.50 mm` wings) |
| | Total Height (`P3`) | `170.00 mm` | Spin Bike tray reference |
| | USB-C Center from Case Back (`P4`) | `7.50 mm` | Offset `1.0 mm` toward screen (`5.57 mm` from front) |
| | Case USB-C Cutout (`P5`) | `14.28 × 7.50 mm` | Clears `11.48 × 5.78 mm` AINOPE step-neck |
| | Case Bottom Wall Thickness (`P5`) | `3.13 mm` | Seated gap check confirms `2.75 mm` exposed neck |
| | Lowest Side Button (`P6`) | `76.00 mm` | Side wings stop at `24.00 mm` (`52 mm` below Vol-) |
| **AINOPE 240W Right-Angle USB-C** | Metal L-Barrel Diameter | `7.84 × 7.87 mm` | `Ø8.10 mm` circular split-line nest (`|X| <= 12.50 mm`) |
| | Metal L-Barrel Length | `14.86 mm` | Symmetric `-X` or `+X` cable orientation |
| | End-Cap Overhang Past Neck | `3.01 mm` | Fits inside `25.00 mm` center cavity (`±12.50 mm`) |
| | Black Step-Neck (`W × D × H`) | `11.48 × 5.78 × 5.36 mm` | `12.20 × 6.10 mm` stadium shelf slot + `0.40 mm` bevel |
| | Exposed Neck Gap (Barrel Top to Case) | `2.75 mm` | `SHELF_T = 2.60 mm` (`0.15 mm` click-home margin) |
| **Assault AirBike Elite Slot** | Pod Width / Height Off LCD | `107.98 mm` / `14.16 mm` | Shoe `90.40 × 14.10 mm` keys flush inside pod |
| | Sloped Bottom Depth (`Z=0 → 14.10`) | `6.64 → 10.29 mm` | `3.65 mm` bottom wedge (`Y_floor = 3.65 → 0.00 mm`) |
| **Horizon T101 Top Shelf** | Pocket Depth / Front Lip Height | `16.91 mm` / `7.10 mm` | Shoe `16.60 mm` deep; `8.50 mm` front corner catch lips |

---

## 2. Mechanical Stackup & DRC Verification Summary

- **Unified Mated Coordinate Space (`DRC 34`):** Both Base and Cap are built in mated space (`X ∈ [-45.20, +45.20]`, `Y` bottom-up, `Z` rear-to-front); each Cap STEP is exported `180°` flipped about `Axis.Y` onto `Z_print = 0.00 mm` for 100% support-free FDM printing (`DRC 29`).
- **4× Slotted Cantilever Snap Tabs (`DRC 10`):** Two upper (`+Y`) and two lower (`-Y`) `10.0 mm`-wide tongues (`1.50 mm` thick, `0.80 mm` flanking relief slots, `0.55 mm` barb proud / `0.45 mm` net interference past `0.10 mm` gap, `>= 1.25 mm` solid Cap locking lips):
  - **AirBike:** `Z_split = 8.90 mm`, `Z_total = 14.10 mm`, `TONGUE_H = 3.20 mm`, `Y_barrel_bot = 6.00 mm`, `Y_shelf_top = 16.60 mm`.
  - **Horizon T101:** `Z_split = 10.60 mm`, `Z_total = 16.60 mm`, `TONGUE_H = 3.40 mm`, `Y_barrel_bot = 3.40 mm`, `Y_shelf_top = 14.00 mm`.
- **Symmetric Left/Right Cable Exit (`DRC 21`):** Center `Ø8.10 mm` barrel pocket (`|X| <= 12.50 mm`), stepped `Ø5.60 mm` strain-relief boot zone (`|X| ∈ [12.50, 20.00]`), and `Ø4.20 mm` braided cord exit channels (`|X| ∈ [20.00, 45.20]`) allow routing the AINOPE cable out either side cleanly.
- **Anti-Elephant-Foot & Labels (`DRC 8`, `DRC 29`):** `0.70 mm × 45°` `Z=0` outer perimeter chamfers and `0.40 mm`-deep mirrored bed labels (`AIRBIKE v1.0` / `AIRBIKE BASE v1.0`, `T101 v1.0` / `T101 BASE v1.0`).

---

## 3. Bill of Materials (BOM)

| Item | Qty | Specification / Part | Purpose | Source / Status |
| :--- | :--- | :--- | :--- | :--- |
| 1 | 2 | **AirBike Dock Printed Parts** (`airbike_dock_v1_0_base.step`, `airbike_dock_v1_0_cap.step`) | PETG sloped-wedge cradle + snap retainer | `models/` (Flash Studio PETG) |
| 2 | 2 | **Horizon T101 Printed Parts** (`t101_dock_v1_0_base.step`, `t101_dock_v1_0_cap.step`) | PETG square-pocket cradle + corner-lip cap | `models/` (Flash Studio PETG) |
| 3 | 2–3 | **AINOPE 240W Right-Angle USB-C Cable** (`6.6 ft`, USB-C to USB-C) | Captive right-angle power/charge lead | Purchased (in hand) |
| 4 | 2–3 | **20 W–45 W USB-C PD Wall Adapter** | Cool-running wired PPS/PD charging supply | Gym outlet / power strip |
| 5 | 2 strips | **3M VHB Heavy-Duty Mounting Tape** (`~85 × 12 mm`, `1.1 mm` thick) | Secures bottom of each Dock Shoe into console slot | Shop stock |
| 6 | 1–2 | **Small Zip-Tie / Adhesive Cable Clip** | Strain-relieves AINOPE cord down console mast | Shop stock |

---

## 4. Flash Studio Print Settings & Assembly

- **Printer / Slicer:** Flashforge Adventurer 5M Pro — **Flash Studio** (`0.40 mm` nozzle).
- **Material:** **PETG** (required for gym/sweat durability and cantilever snap elasticity; do not use brittle PLA for the `1.50 mm` snap tabs).
- **Recommended Profile:** `0.20 mm` layer height, `4` wall loops, `25%` Gyroid infill, **Supports: OFF (0% supports)**, Brim: OFF (built-in `0.70 mm × 45°` anti-elephant-foot chamfers on `Z=0`).
- **Assembly:**
  1. Choose left or right cord exit direction and lay the AINOPE 90° barrel + neck into the Base pocket.
  2. Press the Cap straight down onto the Base until all 4 cantilever tabs click firmly into place.
  3. Test-drop the Spigen-cased Pixel 10 Pro XL straight into the wings — verify smooth entry and instant charging handshake, then apply 3M VHB tape to the underside of the shoe and seat into the console pocket.

---

## 5. Gate 4 & Gate 5 Verification + Interactive Inspector

- **Gate 4 OpenCASCADE BRep Verification (`verify_cad_kernel.py` — 100% PASS on both docks):**
  - Single valid watertight solid per part (`Check 1, 2, 2b`), 0 unbridged slicer overhangs (`DRC 29`), `0.000000 mm³` mated Base + Cap interference (`Check 5`), `56.1%` split-line chiral parity (`DRC 34`), `4/4` slotted cantilever snap tabs passing (`Check 8g-snap`), `0.000000 mm³` mock phone + AINOPE plug collision (`-X` and `+X` exits), and `DRC 22` spec sheet check passing.
- **Interactive Pan-and-Zoom Visual Inspector (`DRC 43`):** [cardio_phone_docks_inspector.html](file:///C:/Users/davef/.gemini/antigravity/brain/7961387b-ce2c-4c21-9c91-72d9289be6d7/cardio_phone_docks_inspector.html)
- **PyVista 3D Renders:**
  - [airbike_v1_0_exploded_3d.png](file:///C:/Users/davef/.gemini/antigravity/brain/7961387b-ce2c-4c21-9c91-72d9289be6d7/airbike_v1_0_exploded_3d.png) | [airbike_v1_0_brep_3d.png](file:///C:/Users/davef/.gemini/antigravity/brain/7961387b-ce2c-4c21-9c91-72d9289be6d7/airbike_v1_0_brep_3d.png)
  - [t101_v1_0_exploded_3d.png](file:///C:/Users/davef/.gemini/antigravity/brain/7961387b-ce2c-4c21-9c91-72d9289be6d7/t101_v1_0_exploded_3d.png) | [t101_v1_0_brep_3d.png](file:///C:/Users/davef/.gemini/antigravity/brain/7961387b-ce2c-4c21-9c91-72d9289be6d7/t101_v1_0_brep_3d.png)
