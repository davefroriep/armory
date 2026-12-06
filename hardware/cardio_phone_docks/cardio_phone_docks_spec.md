# Cardio Drop-In USB-C Phone Docks (`v1.1`) — Master Engineering Specification

## Executive Summary

Low-profile, two-piece snap-fit **PETG Drop-In USB-C Phone Docks (`v1.1`)** engineered specifically for Dave Froriep's **Google Pixel 10 Pro XL in a Spigen Tough Armor MagFit case** paired with an **AINOPE 240W Right-Angle USB-C cable** across the home cardio fleet. Each dock locks the rigid AINOPE aluminum L-barrel dead-center beneath a solid `2.60 mm` PETG landing shelf (`0.15 mm` positive-click engagement margin under the `2.75 mm` measured case-to-barrel gap) so all phone weight and treadmill/bike vibration transfers into the shelf rather than the USB-C port, while `29.0 mm`-tall flared side wings with `R = 17.00 mm` bottom inner corner radii funnel and cradle the phone one-handed (`83.44 mm` snug inner span) with a two-stage symmetric left-or-right cord taper.

- **Assault AirBike Elite (`airbike_dock_v1_1`):** Flat LCD back (`Z = 0`), monolithic tapered pocket plug (`13.00 mm` at pod top `Y = 10.30 mm` tapering down to `10.00 mm` at the sloped `6.64 → 10.29 mm` pocket floor), `Z_split = 8.20 mm` snap-cap barrel cradle above the pod rim (`Y_shelf_top = 25.20 mm`), and open back above the shelf so the phone rests directly against the Assault LCD bezel.
- **Horizon T101 Treadmill (`t101_dock_v1_2`):** Open-back square-bottom shoe (`15.00 mm` deep, `z_backplate = 0.00 mm`) seats cleanly inside the `16.91 mm` top "Bluetooth" reading trough (`7.10 mm` front lip) so the phone lies dead-flat against the Horizon console wall with zero cocking, framed by `29.0 mm` wings (`R = 17.00 mm`) and twin `8.50 mm` front corner catch lips (`14.20 mm` wide, `61.5 mm` open center swipe zone).
- **Headless Spin Bike (`spin_dock` — Pending Measurements):** Flush handlebar "bathtub tray" architecture planned once caliper measurements `S1–S6` of the two inner handlebar stubs are provided.

---

## 1. Ground-Truth Caliper Inputs & `v1.1` Revisions

| Subsystem | Parameter | Value (`v1.1`) | Design Allocation |
| :--- | :--- | :--- | :--- |
| **Pixel 10 Pro XL + Spigen Tough Armor MagFit** | Overall Width (`P1`) | `83.34 mm` | Wing inner span `83.44 mm` (`+0.05 mm`/side, `0.50 mm` closer than `v1.0`), outer width `89.90 mm` |
| | Thickness (`P2`) | `13.07 mm` | T101 open-back (`13.32 mm` wings); AirBike open-back (`13.00 mm` wings) |
| | Side Wing Height & Bottom Corner Radius | `29.00 mm` / `R = 17.00 mm` | `+5.0 mm` taller than `v1.0` (`47 mm` below Vol- button); `R = 17.00 mm` inner corner fillets |
| | USB-C Center from Case Back (`P4`) | `7.50 mm` | Offset `1.0 mm` toward screen (`5.57 mm` from front) |
| | Case USB-C Cutout (`P5`) / Bottom Wall | `14.28 × 7.50 mm` / `3.13 mm` | Clears `11.48 × 5.78 mm` AINOPE step-neck |
| | Lowest Side Button (`P6`) | `76.00 mm` | `47.00 mm` clearance above `29.00 mm` wing tops |
| **AINOPE 240W Right-Angle USB-C** | Center Barrel Nest (`\|X\| <= 14.50 mm`) | `Ø8.10 mm × 29.00 mm` | `+2.0 mm`/side longer than `v1.0` (`BARREL_ZONE_HALF_X = 14.50 mm`) |
| | First Taper Zone (`\|X\| ∈ [14.50, 39.95]`) | `Ø7.60 mm` | `+2.0 mm` wider than `v1.0`, running to outer end minus `5.00 mm` |
| | Final Exit Collar (`\|X\| ∈ [39.95, 44.95]`) | `Ø5.20 mm × 5.00 mm` | `+1.0 mm` wider than `v1.0` at both L/R exits |
| | Black Step-Neck (`W × D × H`) | `11.48 × 5.78 × 5.36 mm` | `12.20 × 6.10 mm` stadium shelf slot + `0.40 mm` bevel |
| | Exposed Neck Gap (Barrel Top to Case) | `2.75 mm` | `SHELF_T = 2.60 mm` (`0.15 mm` click-home margin) |
| **Assault AirBike Elite Slot** | Flat-Back Tapered Pocket Plug (`Y ∈ [0, 10.30]`) | `13.00 mm` top → `10.00 mm` bot | `1.0 mm` narrower at pod top (`13.00 mm`), sloped bottom `3.65 → 0.00 mm` |
| **Horizon T101 Top Shelf** | Pocket Depth / Front Lip Height | `16.91 mm` / `7.10 mm` | `v1.2` open-back `15.00 mm` deep (`z_backplate = 0.00 mm`); `8.50 mm` front catch lips |

---

## 2. Mechanical Stackup & DRC Verification Summary

- **Unified Mated Coordinate Space (`DRC 34`):** Both Base and Cap are built in mated space (`X ∈ [-44.95, +44.95]`, `Y` bottom-up, `Z` rear-to-front); each Cap STEP is exported `180°` flipped about `Axis.Y` onto `Z_print = 0.00 mm` for 100% support-free FDM printing (`DRC 29`).
- **4× Relocated Slotted Cantilever Snap Tabs (`DRC 10`):** Centered at `X = ±35.50 mm` (`8.00 mm` wide, `0.80 mm` flanking relief slots, `1.50 mm` thick, `0.55 mm` barb proud / `0.45 mm` net interference past `0.10 mm` gap, `>= 1.20 mm` solid Cap locking lips), sitting cleanly clear of the widened `Ø7.60 mm` first taper trough:
  - **AirBike (`v1.1`):** `Z_split = 8.20 mm`, `Z_total = 13.00 mm`, `TONGUE_H = 3.20 mm`, `Y_pod_top = 10.30 mm`, `Y_barrel_bot = 14.60 mm`, `Y_shelf_top = 25.20 mm`.
  - **Horizon T101 (`v1.2`):** `z_backplate = 0.00 mm`, `Z_split = 9.00 mm`, `Z_total = 15.00 mm`, `TONGUE_H = 3.40 mm`, `Y_barrel_bot = 4.20 mm`, `Y_shelf_top = 14.80 mm`.
- **Anti-Elephant-Foot & Labels (`DRC 8`, `DRC 29`):** `0.70 mm × 45°` `Z=0` outer perimeter chamfers and mirrored bed labels (`AIRBIKE v1.1` / `AIRBIKE BASE v1.1`, `T101 v1.2` / `T101 BASE v1.2`; `0.25 mm` deboss on AirBike Cap to preserve `1.20 mm` solid barrel backing, `0.40 mm` elsewhere).

---

## 3. Bill of Materials (BOM)

| Item | Qty | Specification / Part | Purpose | Source / Status |
| :--- | :--- | :--- | :--- | :--- |
| 1 | 2 | **AirBike Dock Printed Parts** (`airbike_dock_v1_1_base.step`, `airbike_dock_v1_1_cap.step`) | PETG tapered-pocket wedge + `R=17` wing cradle | `models/` (Flash Studio PETG) |
| 2 | 2 | **Horizon T101 Printed Parts** (`t101_dock_v1_2_base.step`, `t101_dock_v1_2_cap.step`) | PETG open-back `15.00 mm` cradle + `R=17` wing + catch-lip cap | `models/` (Flash Studio PETG) |
| 3 | 2–3 | **AINOPE 240W Right-Angle USB-C Cable** (`6.6 ft`, USB-C to USB-C) | Captive right-angle power/charge lead | Purchased (in hand) |
| 4 | 2–3 | **20 W–45 W USB-C PD Wall Adapter** | Cool-running wired PPS/PD charging supply | Gym outlet / power strip |
| 5 | 2 strips | **3M VHB Heavy-Duty Mounting Tape** (`~85 × 12 mm`, `1.1 mm` thick) | Secures bottom/back of each Dock Shoe into console slot | Shop stock |
| 6 | 1–2 | **Small Zip-Tie / Adhesive Cable Clip** | Strain-relieves AINOPE cord down console mast | Shop stock |

---

## 4. Flash Studio Print Settings & Assembly

- **Printer / Slicer:** Flashforge Adventurer 5M Pro — **Flash Studio** (`0.40 mm` nozzle).
- **Material:** **PETG** (required for gym/sweat durability and cantilever snap elasticity; do not use brittle PLA for the `1.50 mm` snap tabs).
- **Recommended Profile:** `0.20 mm` layer height, `4` wall loops, `25%` Gyroid infill, **Supports: OFF (0% supports)**, Brim: OFF (built-in `0.70 mm × 45°` anti-elephant-foot chamfers on `Z=0`).
- **Assembly:**
  1. Choose left or right cord exit direction and lay the AINOPE 90° barrel + boot into the Base pocket.
  2. Press the Cap straight down onto the Base until all 4 cantilever tabs click firmly into place.
  3. Test-drop the Spigen-cased Pixel 10 Pro XL straight into the wings — verify smooth entry and instant charging handshake, then apply 3M VHB tape and seat into the console pocket.

---

## 5. Gate 4 & Gate 5 Verification + Interactive Inspector

- **Gate 4 OpenCASCADE BRep Verification (`verify_cad_kernel.py` — 100% PASS on `T101 v1.2` & `AirBike v1.1`):**
  - Single valid watertight solid per part (`Check 1, 2, 2b`), 0 unbridged slicer overhangs (`DRC 29`), `0.000000 mm³` mated Base + Cap interference (`Check 5`), split-line chiral parity `61.7%` T101 `v1.2` / `100.0%` AirBike `v1.1` (`DRC 34`), `4/4` slotted cantilever snap tabs passing (`Check 8g-snap`), `0.000000 mm³` mock `R=17 mm` phone + AINOPE plug/boot/cord collision (`-X` and `+X` exits), and `DRC 22` spec sheet check passing.
- **Interactive Pan-and-Zoom Visual Inspector (`DRC 43`):** [cardio_phone_docks_inspector.html](file:///C:/Users/davef/.gemini/antigravity/brain/7961387b-ce2c-4c21-9c91-72d9289be6d7/cardio_phone_docks_inspector.html)
- **PyVista 3D Renders:**
  - [t101_v1_2_exploded_3d.png](file:///C:/Users/davef/.gemini/antigravity/brain/7961387b-ce2c-4c21-9c91-72d9289be6d7/t101_v1_2_exploded_3d.png) | [t101_v1_2_brep_3d.png](file:///C:/Users/davef/.gemini/antigravity/brain/7961387b-ce2c-4c21-9c91-72d9289be6d7/t101_v1_2_brep_3d.png)
  - [airbike_v1_1_exploded_3d.png](file:///C:/Users/davef/.gemini/antigravity/brain/7961387b-ce2c-4c21-9c91-72d9289be6d7/airbike_v1_1_exploded_3d.png) | [airbike_v1_1_brep_3d.png](file:///C:/Users/davef/.gemini/antigravity/brain/7961387b-ce2c-4c21-9c91-72d9289be6d7/airbike_v1_1_brep_3d.png) | [airbike_profile_test_5mm.png](file:///C:/Users/davef/.gemini/antigravity/brain/7961387b-ce2c-4c21-9c91-72d9289be6d7/airbike_profile_test_5mm.png)
