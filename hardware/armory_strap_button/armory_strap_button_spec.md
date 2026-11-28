# ArmoryClicker Chest Strap Wi-Fi Button Pod — Master Engineering Spec (`Rev v3.0`)

## Executive Summary

**ArmoryClicker (`Rev v3.0`)** is an ultra-low-profile (`47.00 × 37.60 × 8.90 mm` main pod; `62.20 × 37.60 mm` wing-to-wing) single-button chest-strap Wi-Fi trigger housing a caliper-verified **`LP502030` 250 mAh 3.7 V LiPo pouch** (`19.92 × 30.75 × 4.76 mm`), floated **Seeed Studio XIAO ESP32-C6** (`4.50 mm` overall height, `1.27 mm` PCB), and single **`6.05 × 6.05 × 5.11 mm` tactile switch (`SW1`)**. `Rev v3.0` drops the `-X/+X/+Y` split shoulder to `Z = 3.80 mm` (stepping up to `5.60 mm` flat butt seam at the `-Y` USB-C wall only), shrinks pod height by `1.60 mm` (`10.50 → 8.90 mm`), moves `SW1` down to share the C6 `+Y` pocket wall in a tight `6.33 × 6.33 mm` cradle, widens the strap slots to `32.00 mm` for the calipered `31.00 mm` Polar Pro strap with heavier `1.20 mm` case / `1.10 mm` C-bar chamfers, and expands the lid paddle `+82%` (`319.5 mm²`) with a broad tactile finger-scoop recess over a short `0.59 mm` plunger nub.

---

## 1. Mechanical Envelope & Z-Stackup (`Method 2` Solid Floor, `DRC 13 / 34`)

- **Main Pod Body (`v3.0`):** `47.00 mm (L) × 37.60 mm (W) × 8.90 mm (H)` (`1.60 mm` thinner than v2.2; `1.10 mm` thinner than Polar H10)
- **Wi-Fi / mDNS Identity:** **`ArmoryClicker`** (`armoryclicker.local`, `15 ms` debounce fast-tap, zero min-hold rejection)
- **Overall Width w/ Eased 32 mm Strap Wings:** **`62.20 mm (L) × 37.60 mm (W)`** (`0.00 mm` added Z thickness; `2.8 mm` shorter than Polar H10)
- **Eased-Transition Monolithic Strap Wings (`Z = 0.00..2.60 mm`):**
  - Zero inner stub: **`4.80 mm` wide open slots** (`32.00 mm` tall for `31.00 mm` Polar Pro strap) start flush against Base walls (`X = 0.00` / `X = 47.00`)
  - **Base Underside Transition Ramps:** **`2.00 × 2.00 mm`** (`45°`) bevels along `-X` and `+X` (`6.80 mm` lead-in) + **`0.90 mm × 45°`** outer wing bottom chamfers
  - **Outer Slotted C-Bars:** **`2.60 mm` tall × `2.80 mm` wide** with **`1.10 mm` top-edge bevels**, centered `2.80 -> 4.70 mm` flared slip-in slits, and `0.55 mm × 45°` top-entry throat bevels (clears Polar plastic end clips smoothly)
- **Bottom-Up Z-Stackup (mated coordinates):**
  - `Z = 0.00..1.20 mm` (`1.20 mm`): 100% solid continuous PETG bottom floor (`Method 2`), `1.20 mm × 45°` outer perimeter chamfer (`DRC 29`)
  - `Z = 1.20..4.50 mm` (`3.30 mm`): Floated XIAO ESP32-C6 corner support piers (`component_lib` bare-PCB zones only; open airgap beneath `ANT1` & header pins per `DRC 24/37`; pocket walls lowered to `Z = 6.00 mm`, `+0.23 mm` above real `1.27 mm` PCB)
  - `Z = 1.20..4.80 mm` (`3.60 mm`): True `SlotOverall(10.00, 3.60)` stadium USB-C port flush in `-Y` stepped wall (`WALL_USB = 1.60 mm`, `H_USB_WALL = 5.60 mm` flat butt seam per `DRC 14`)
  - `Z = 1.20..6.31 mm`: Single `6.05 × 6.05 × 5.11 mm` tactile switch (`SW1`) seated at `(34.31, +8.36)` in a tight `6.33 × 6.33 mm` cradle sharing the XIAO `+Y` `1.00 mm` wall + `+Y` top bar + `3.00 mm` `-X/+X` center bars (clearing all 4 corner switch legs cleanly)
  - `Z = 3.80 mm`: Dropped Base/Lid split shoulder around `-X/+X/+Y` (stepped to `5.60 mm` on `-Y` USB wall only)
  - `Z = 3.80..7.00 mm` (`3.20 mm`): Stepped `1.45 mm` shoulder tongue on `-X/+X/+Y` with **2× `10 mm` slotted cantilever snap tabs** (`0.55 mm` barb, `0.10 mm` radial gap = **`0.45 mm` net interference**, `>= 1.15 mm` solid Lid retaining lip per `DRC 10/30`)
  - `Z = 6.56..7.15 mm`: Short **`0.59 mm` plunger nub** centered over `SW1` (`0.25 mm` clean rest gap above `6.31 mm` stem)
  - `Z = 7.15..8.90 mm` (`1.75 mm`): Oversized `21.30 × 15.00 mm` (`319.5 mm²`) flex-paddle Lid roof (`1.20 mm` top perimeter chamfer, `0.40 mm` `ARMORY v3.0` deboss leaves `1.35 mm` backing; `0.55 mm` tapered stadium finger scoop + `0.45 mm` outer tactile frame leaves `>= 1.20 mm` backing per `DRC 8`)

---

## 2. Bill of Materials (BOM)

| Ref | Component | Qty | Dimensions / Spec | Purpose / Sourcing |
|---|---|---|---|---|
| `U1` | **Seeed Studio XIAO ESP32-C6** | 1 | `20.96 × 17.78 × 4.50 mm` (`1.27 mm` PCB, built-in 100 mA LiPo charger) | Wi-Fi MCU, USB-C rechargeable, LP-GPIO deep-sleep wake |
| `BT1` | **3.7 V `LP502030` LiPo Pouch w/ PCM** | 1 | `250 mAh`, `4.76 × 19.92 × 30.75 mm` (calipered incl. Kapton PCM) | Internal battery (~10–15 hr active workout runtime, months shelf) |
| `SW1` | **Tactile Push-Button Switch** | 1 | `6.05 × 6.05 × 5.11 mm` (`3.86 mm` housing) 4-pin momentary | Single oversized scoop-paddle button (`1× Check`, `2× Record`, `3× Undo`, `Hold Voice`) |
| `W1–W4` | **30 AWG Silicone Hookup Wire** | 4 | Ultra-flexible `200 °C` silicone stranded (Red/Black/Blue/Slate) | Direct-soldered flexible point-to-point leads (~144 mm total) |
| `P1` | `armoryclicker_base.step` | 1 | `62.2 × 37.6 × 7.0 mm` PETG (~6.6 g) | Monolithic Base + eased `32 mm` strap wings + `LP502030` + XIAO + shared-wall `SW1` |
| `P2` | `armoryclicker_lid.step` | 1 | `47.0 × 37.6 × 5.1 mm` PETG (~4.3 g) | Oversized `319.5 mm²` flex-paddle + finger-scoop lid (`ARMORY v3.0`) |

---

## 3. Consolidated Electrical Netlist & Wire Cut Lengths (`DRC 16`)

*(Direct-soldered belly-down `U1` pads to `SW1` and `BT1`; **longest single wire run = `30 mm`**, jacket strip allowance = **`4.0 mm` per end**, total wire stock **`144 mm`**, including `+5.0 mm` snip excess per run.)*

| Net Name | From (Pin / Pad) | To (Pin / Pad) | Gauge / Color | Geometric Path Length | Cut Length (`+5 mm` Trim & Strip) | MCU GPIO / Role |
|---|---|---|---|---|---|---|
| `BAT+` | `BT1 (+ Red PCM Lead)` | `U1 (BAT+ Underside Pad)` | 30 AWG Red | `23 mm` | **`33 mm`** (trim factory `BT1` lead) | Unregulated `3.0–4.2 V` LiPo + 100 mA USB-C charge |
| `BAT-` | `BT1 (- Black PCM Lead)` | `U1 (BAT- Underside Pad)` | 30 AWG Black | `23 mm` | **`33 mm`** (trim factory `BT1` lead) | LiPo ground return via PCM |
| `BTN1_D1` | `U1 (D1 / GPIO1)` | `SW1 (Left Leg Pair)` | 30 AWG Blue | `30 mm` | **`40 mm`** | LP-GPIO Wake (`LOW`) + `INPUT_PULLUP` -> `SW1` (`ONE_BUTTON`) |
| `GND_SW` | `U1 (GND)` | `SW1 (Right Leg Pair)` | 30 AWG Slate | `28 mm` | **`38 mm`** | Switch ground return |

---

## 4. Flash Studio Slicer Profile (`Flashforge Adventurer 5M Pro` — PETG)

- **Filament:** PETG (already in shop) — do NOT enable extra global XY elephant-foot compensation (built-in `1.20 mm × 45°` perimeter chamfers keep `ARMORY v3.0` sharp).
- **Layer Height:** `0.20 mm` (`0.20 mm` initial layer) — **Supports: OFF (both `.step` parts print flat at `Z = 0.00 mm`, `0` overhangs)**.
- **Line Width / Walls:** `0.40 mm` nozzle, **`3` wall loops**, `25%` Gyroid or Grid infill.

---

## 5. Gate 5 Visual Verification & Workbench Blueprint

Both printable `.step` files (`models/`) passed Gate 4 OpenCASCADE kernel verification (`0.000000 mm³` mated interference, `100%` support-free printability at `Z = 0.00 mm`, `DRC 10/13/14/22/24/29/34/37/39`) and Gate 5 visual inspection:

- **Interactive Pan-and-Zoom Inspector (`DRC 43`):** [`armoryclicker_inspector.html`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_inspector.html)
- **3D Component & Build-Plate Sheet:** [`armoryclicker_verification.png`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_verification.png)
- **True BRep Internal Cross-Sections:** [`armoryclicker_internal_mechanics.png`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_internal_mechanics.png)
- **31 mm Polar Strap Eased Flow & Exploded 3D:** [`armoryclicker_context_exploded_3d.png`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_context_exploded_3d.png)
- **DRC 42 Workbench Wiring & Strap Transition Blueprint:** [`armoryclicker_wiring_blueprint.png`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_wiring_blueprint.png) ([SVG](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_wiring_blueprint.svg))
