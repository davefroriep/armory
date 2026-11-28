# ArmoryClicker Polar-Pebble Pod Family — Master Engineering Spec (`Rev v3.0.1` & `v3.1 +Mic`)

## Executive Summary

**ArmoryClicker (`Rev v3.0.1` Slim & `Rev v3.1 +Mic`)** wraps your chest-strap Wi-Fi button pod in a sleek **Polar-H10-inspired pebble contour** (`R = 4.50 mm` plan corners, compound `1.15 mm × 45°` bed chamfer flowing tangentially into an `R = 2.00 mm` full-radius pebble roll, `R = 3.60 mm` lozenge strap wings) paired with **Option 1 ultra-shallow `~10.5°` glide strap wings** (`1.60 × 3.40 mm` rounded lozenge C-bars, `6.00 mm` slots, and `2.60 mm` tangent-rolled underside ramps across `32.00 mm`) so the silicone-embedded Polar strap bends smoothly without kinks. Build **`v3.0.1` (`8.90 mm`)** today without a mic to dial in fit/firmware, or print **`v3.1` (`10.70 mm` Shared Base + swappable Lid A `+Y` Chin Snorkel & Lid B Direct Roof Scoop)** to run without a mic now and snap in the **`Ø14 mm INMP441`** I2S MEMS mic tomorrow.

---

## 1. Mechanical Envelope & Polar-Pebble Stackup (`Method 2`, `DRC 10 / 13 / 14 / 34`)

- **Footprint (Both `v3.0.1` & `v3.1`):** `47.00 mm (L) × 37.60 mm (W)` main pod | **`65.80 × 37.60 mm`** overall wing-to-wing (`~10.5°` gentle glide, matching Polar H10 `65 mm`)
- **Heights:** **`v3.0.1` = `8.90 mm`** (`1.1 mm` thinner than Polar H10) | **`v3.1` = `10.70 mm`** (`+1.80 mm` headroom above `LP502030` for `INMP441` cup + acoustic seal)
- **Compound FDM Pebble Shell & Deep Chest-Comfort Underside:**
  - `R = 4.50 mm` outer plan corners (concentric `R = 2.55 mm` `+Y` tongue, front `-X/+X` tongues start at `Y = -15.60 mm` clear of front corners)
  - **Asymmetric Chest-Side Boat-Hull Base Bevel:** **`1.80 mm × 45°` underside chest chamfer flowing tangentially into `R = 2.00 mm` full-radius roll** (`Z = 0.00..2.63 mm`) for skin comfort, while keeping the top Lid rim at `1.15 mm × 45° -> R = 2.00 mm` (`100%` drop-in compatible with already-printed Lids; zero overhangs)
- **Option 1 Ultra-Shallow `~10.5°` Glide Strap Wings & 3D Flared Buttress Roots:**
  - `6.00 mm` open zero-stub slots (`32.00 mm` tall for calipered `31.00 mm` Polar Pro strap), **`2.60 mm` (`45°`) -> `R = 1.60 mm` tangent-rolled Base underside ramps** (`Z = 0.00..3.26 mm` across `31.60 mm`), `R = 3.60 mm` outer-only lozenge corners (zero body-side pinch), **`0.75 mm × 45°` dual-sided chest bevels + `R = 0.85 mm` top crest** forming a seamless pillow-oval `1.60 × 3.40 mm` C-bar (`1.90 mm` bed contact), **`0.55 mm` inner bridge-arm chest bevels**, and `2.80 → 4.70 mm` hourglass slip-in slits w/ `0.45 mm` top + **`0.50 mm` chest-side bottom bevels**
  - **Monolithic Flared Attachment Roots (`12×` Root Cross-Section):** `2.40 mm` thick side bridge arms along `|Y| = 16.00..18.80 mm` smoothly flare up to **`3.40 mm` tall × `4.20 mm` wide buttresses** (with `R = 1.40 mm` concave inner slot fillets, seamless `0.75 → 1.80 mm` bed chamfer transition, and `0.55 mm` eased top outer bevel) fusing deep into the `R = 4.50 mm` pod corners below `h_shelf` (`0.00 mm` Lid collision)
- **Caliper-Verified Internals & Wireways:**
  - `LP502030` LiPo (`19.92 × 30.75 × 4.76 mm` incl. PCM) in `20.60 × 32.60 mm` Bay 1 (`Z = 1.20..5.96 mm`) with **`DIV1` terminating at `Y = +11.40 mm`** for a **`4.00 mm` flush `+Y` battery wire corridor** straight down to `Z = 1.20 mm` against the perimeter wall
  - Floated XIAO ESP32-C6 (`20.96 × 17.78 × 4.50 mm`, `1.27 mm` PCB) on `3.30 mm` piers (`wall_top_z = 6.00 mm`) + flush `SlotOverall(10.00, 3.60)` USB-C port (`DRC 14`) + **dual `2.40 mm` open-top drop-in wire slots** (`X = 28.10..30.50` & `38.12..40.52`) in the XIAO north (`+Y`) wall flanking `SW1` for optional under-PCB pin-barrel routing
  - Single `6.05 × 6.05 × 5.11 mm` switch (`SW1`) at `(34.31, +8.36)` sharing the XIAO `+Y` `1.00 mm` wall in a tight `6.33 × 6.33 mm` cradle w/ `3.00 mm` center bars (`0.25 mm` rest gap under `Z = 6.56 mm` plunger nub)
  - Oversized `20.90 × 15.20 mm` rounded-far-corner (`R = 4.00 mm`) flex-paddle w/ tight **`0.45 mm` U-slot** (`SLOT_GAP = 0.45`, SOP zero-weld PETG clearance) & bold **`16.40 × 12.60 mm` (`R = 3.60 mm`) rounded-square Option 2 tactile perimeter moat + 3 finger-grip grooves** (plus optional glue-on **`armoryclicker_halo_frame.step`** `25.75 × 20.20 × 1.90 mm` protective "Halo Picture Frame" or `armoryclicker_button_cap.step`) + `2×` `10 mm` slotted cantilever snap tabs (`TONGUE_H = 3.20 mm`, `0.45 mm` net interference)
  - **Firmware Telemetry & Browser Recovery (`Rev v3.0.4`):** Dark-mode dashboard + `75 ms` real-time Gesture Simulator & Timing Trainer at `http://armoryclicker.local/` (`/update` `.bin` browser OTA, `5 s` boot `ArduinoOTA` rescue + panic crash guard, `WIFI_PS_MIN_MODEM`, `10 min` sleep, RTC fast-wake, auto-detect `A0` / estimated battery telemetry)
- **`v3.1` Swappable Mic Lids (`A1`/`A2` `45°` Corner Tunnels & `B1`/`B2` Clean Countersinks on Shared `v3.1` Base):**
  - **`Lid A1` (`armoryclicker_v31_lid_a1_corner_same.step`, Same-Side `+Y`):** `Ø14.40 mm` cup (`Z = 6.55..8.95 mm`) at `(12.90, +7.10)` (button on TOP), `0.35 mm` `Ø6.0/Ø3.0` airtight bottom-port seal ring, **`45°` support-free gable acoustic tunnel** exiting the `-X/+Y` pebble corner clear of the under-pec fold
  - **`Lid A2` (`armoryclicker_v31_lid_a2_corner_opp.step`, Opposite-Side `-Y`):** Mic mirrored to `(12.90, -7.10)` with **`45°` gable tunnel** exiting `-X/-Y` corner + `"ARMORY v3.1 A2"` on `+Y` corner (wear flipped `180°` on strap with button on **BOTTOM** so tunnel aims `45°` UP & OUT toward chin)
  - **`Lid B1` / `Lid B2` (`armoryclicker_v31_lid_b1_flat_same.step` / `armoryclicker_v31_lid_b2_flat_opp.step`):** Same-side (`+Y`) & Opposite-side (`-Y`) direct `Ø2.80 mm` bore with a crisp **`45°` countersink (`Ø2.80 → Ø4.20 mm`)** printing flush flat at `Z = 0` (zero bridged hollow!)

---

## 2. Bill of Materials (BOM)

| Ref | Component | Qty | Dimensions / Spec | Purpose / Sourcing |
|---|---|---|---|---|
| `U1` | **Seeed Studio XIAO ESP32-C6** | 1 | `20.96 × 17.78 × 4.50 mm` (`1.27 mm` PCB) | Wi-Fi MCU, USB-C 100 mA charger, LP-GPIO deep-sleep wake |
| `BT1` | **3.7 V `LP502030` LiPo Pouch w/ PCM** | 1 | `250 mAh`, `4.76 × 19.92 × 30.75 mm` (calipered) | Internal LiPo battery |
| `SW1` | **Tactile Push-Button Switch** | 1 | `6.05 × 6.05 × 5.11 mm` (`3.86 mm` body) 4-pin | Oversized scoop-paddle trigger (`1×`, `2×`, `3×`, `Hold`) |
| `MK1` | **INMP441 I2S MEMS Mic** *(v3.1)* | 1 | `Ø14.0 × ~2.3 mm` bottom-port round PCB (no header pins) | Push-to-talk chest lavalier (`L/R` jumpered to `GND`) + stretched PTFE tape |
| `W1–W9` | **30 AWG Silicone Hookup Wire** | 4 / 9 | Ultra-flexible `200 °C` silicone stranded | `4` leads (`144 mm`) for v3.0.1; `+5` I2S leads (`+175 mm`) for v3.1 |
| `P1` | `armoryclicker_v301_base.step` | 1 | `65.8 × 37.6 × 7.0 mm` PETG | Slim Pebble Base (`8.90 mm` mated, `10.5°` glide wings, flush wireway) |
| `P2` | `armoryclicker_v301_lid.step` | 1 | `47.0 × 37.6 × 5.1 mm` PETG | Slim Pebble Lid (`ARMORY v3.0.1`, Option 2 rounded-square paddle) |
| `P3` | `armoryclicker_v31_base.step` | 1 | `65.8 × 37.6 × 8.8 mm` PETG | +Mic Shared Pebble Base (`10.70 mm` mated, `1.80 mm` chest bevel, works w/ all 4 Lids) |
| `P4a` | `armoryclicker_v31_lid_a1_corner_same.step` | 1 | `47.0 × 37.6 × 5.1 mm` PETG | +Mic Lid A1 (Same-Side `+Y` mic, `45°` `-X/+Y` corner tunnel — wear button TOP) |
| `P4b` | `armoryclicker_v31_lid_a2_corner_opp.step` | 1 | `47.0 × 37.6 × 5.1 mm` PETG | +Mic Lid A2 (Opp-Side `-Y` mic, `45°` `-X/-Y` corner tunnel — wear button BOTTOM) |
| `P5a` | `armoryclicker_v31_lid_b1_flat_same.step` | 1 | `47.0 × 37.6 × 5.1 mm` PETG | +Mic Lid B1 (Same-Side `+Y` mic, clean `45°` countersunk flat bore) |
| `P5b` | `armoryclicker_v31_lid_b2_flat_opp.step` | 1 | `47.0 × 37.6 × 5.1 mm` PETG | +Mic Lid B2 (Opp-Side `-Y` mic, clean `45°` countersunk flat bore) |
| `P6` | `armoryclicker_button_cap.step` *(Opt.)* | 1 | `16.4 × 12.6 × 1.45 mm` PETG | Universal glue-on raised concave thumb cap (fits all 5 Lids) |
| `P7` | `armoryclicker_halo_frame.step` *(Opt.)* | 1 | `25.75 × 20.20 × 1.90 mm` PETG | Universal glue-on protective "Halo Picture Frame" matched to `0.45 mm` slot |

---

## 3. Consolidated Electrical Netlist & Wire Cut Lengths (`DRC 16`)

*(Direct-soldered flexible 30 AWG silicone leads; **longest single run = `30 mm` (`v3.0.1`) / `34 mm` (`v3.1`)**, jacket strip allowance **`4.0 mm` per end**, total wire stock **`144 mm` (`v3.0.1`) / `319 mm` (`v3.1`)** incl. `+5.0 mm` snip excess per run.)*

| Net Name | From (Pin / Pad) | To (Pin / Pad) | Gauge / Color | Geometric Path | Cut Length (`+5 mm`) | MCU GPIO / Role |
|---|---|---|---|---|---|---|
| `BAT+` | `BT1 (+ Red PCM)` | `U1 (BAT+ Underside)` | 30 AWG Red | `23 mm` | **`33 mm`** | LiPo + 100 mA USB-C charge |
| `BAT-` | `BT1 (- Black PCM)` | `U1 (BAT- Underside)` | 30 AWG Black | `23 mm` | **`33 mm`** | LiPo ground return |
| `BTN1_D1` | `U1 (D1 / GPIO1)` | `SW1 (Left Leg Pair)` | 30 AWG Blue | `30 mm` | **`40 mm`** | LP-GPIO Wake (`LOW`) + `INPUT_PULLUP` |
| `GND_SW` | `U1 (GND)` | `SW1 (Right Leg Pair)` | 30 AWG Slate | `28 mm` | **`38 mm`** | Switch ground return |
| `MIC_3V3` *(v3.1)* | `U1 (3V3)` | `MK1 (VDD)` | 30 AWG Red | `28 mm` | **`38 mm`** | Regulated 3.3 V I2S mic supply |
| `MIC_GND` *(v3.1)* | `U1 (GND)` | `MK1 (GND + L/R jumper)` | 30 AWG Black | `27 mm` | **`37 mm`** | Mic ground + Left-channel select |
| `MIC_SCK` *(v3.1)* | `U1 (D2 / GPIO2)` | `MK1 (SCK)` | 30 AWG Violet | `24 mm` | **`34 mm`** | I2S Bit Clock |
| `MIC_WS` *(v3.1)* | `U1 (D3 / GPIO21)` | `MK1 (WS)` | 30 AWG Green | `23 mm` | **`33 mm`** | I2S Word Select (LRCLK) |
| `MIC_SD` *(v3.1)* | `U1 (D4 / GPIO22)` | `MK1 (SD)` | 30 AWG Amber | `23 mm` | **`33 mm`** | I2S Serial Audio Data (`16 kHz` PCM) |

---

## 4. Flash Studio Slicer Profile (`Flashforge Adventurer 5M Pro` — PETG)

- **Filament:** PETG — keep global XY elephant-foot compensation OFF (`1.80 mm × 45°` Base / `1.15 mm × 45°` Lid bed chamfers prevent bottom-layer curl cleanly).
- **Layer Height:** `0.20 mm` (or `0.16 mm` for extra-silky `R = 2.00 mm` pebble domes) — **Supports: OFF (all 5 `.step` files rest flat at `Z = 0.00 mm`, `0` overhangs)**.
- **Line Width / Walls:** `0.40 mm` nozzle, **`3` wall loops**, `25%` Gyroid or Grid infill.

---

## 5. Gate 4 & Gate 5 Verification

All 3 mated assemblies (`v3.0.1`, `v3.1 A Snorkel`, `v3.1 B Scoop`) passed Gate 4 OpenCASCADE verification (`0` overhangs, watertight slicer tessellation, `< 0.15 mm³` interference, `DRC 10/13/14/22/24/29/34/37/39`) and Gate 5 visual inspection:

- **Interactive Pan-and-Zoom Inspector (`DRC 43`):** [`armoryclicker_pebble_inspector.html`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_inspector.html)
- **DRC 42 Workbench Wiring & I2S Blueprint:** [`armoryclicker_pebble_wiring_blueprint.png`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_wiring_blueprint.png) ([SVG](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_wiring_blueprint.svg))
- **Pebble Family 3D Showcase (`v3.0.1` / `v3.1 A` / `v3.1 B`):** [`armoryclicker_pebble_family_3d.png`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_family_3d.png)
- **`v3.0.1` BRep 3D & Internals:** [`armoryclicker_pebble_v301_verification.png`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_v301_verification.png) | [`armoryclicker_pebble_v301_internal_mechanics.png`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_v301_internal_mechanics.png)
- **`v3.1` BRep 3D & Internals:** [`armoryclicker_pebble_v31_verification.png`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_v31_verification.png) | [`armoryclicker_pebble_v31_internal_mechanics.png`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_v31_internal_mechanics.png)
