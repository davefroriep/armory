# ArmoryClicker Polar Soap-Bar Pod Family — Master Engineering Spec (`Rev v3.5` — `v3.1` +Mic Base & `v3.5 A2` Normal-Button / Full Wire-Relief Lid)

## Executive Summary

**ArmoryClicker (`Rev v3.5` — `+Mic` `10.70 mm` Shared Base & `v3.5 A2` Lid)** wraps your chest-strap Wi-Fi button pod in a **true Polar-H10 soap-bar shell** (`48.80 × 38.60 mm`, `R = 6.50 mm` capsule corners, **`2.30 mm × 45° -> R = 2.00 mm`** deep chest-side boat-hull bevel, and **`1.65 mm × 45° -> R = 2.60 mm`** full soap-bar Lid dome) with **indestructible closed un-slotted strap loops** (`32.60 mm` slot clears the Polar H10 plastic buckle clip so the outer `1.50 × 3.20 mm` rounded-oval bar stays 100% unbroken, supported by **full-height tapered-triangle side buttresses** running from near full body height down to `1.50 mm` wing tips) and **recessed `0.40 mm` (2-layer) translucent PETG floor windows** directly under both XIAO ESP32-C6 LEDs (`CHG1` red charge + `D4` yellow user) while keeping the `Z = 0` chest underside 100% smooth and continuous. **`Rev v3.5 A2`** pairs the exact original crisp **`v3.2 A2` normal button (`20.90 × 15.20 mm`, `3` grip grooves) & normal stalk (`6.56 mm`)** with ALL internal closure fixes (`10.70 mm` unchanged height): an **expanded full-XIAO `+0.75 mm` wire/resistor ceiling pocket (`Y = -15.00..-1.60`)**, shortened **`1.45 mm` `+X/+Y`-open mic cup skirt (`cup_z0 = 7.50 mm`)**, dual Saturday/Sunday Base compatibility (`clr_groove`), and the untouched **`3.20 × 1.45 mm` (`3.43 mm²`) `45°` corner acoustic tunnel**.

---

## 1. Mechanical Envelope & Polar Soap-Bar Stackup (`Method 2`, `DRC 10 / 13 / 14 / 34 / 36`)

- **Footprint (Both Slim `v3.0.1` & `+Mic v3.1`):** `48.80 mm (L) × 38.60 mm (W)` main pod | **`67.60 × 38.60 mm`** overall wing-to-wing
- **Heights:** **Slim (`v3.0.1` file) = `8.90 mm`** | **`+Mic` (`v3.1` file) = `10.70 mm`** (`+1.80 mm` headroom above `LP502030` for `INMP441` cup + acoustic seal)
- **True Polar Soap-Bar Shell & Deep Chest-Comfort Underside:**
  - `R = 6.50 mm` capsule plan corners (concentric `R = 3.65/3.75 mm` `+Y` tongue starting at `Y = -13.60 mm` for thick `>= 1.56 mm` Lid corner skirts)
  - **Chest-Side Boat-Hull Base Bevel:** **`2.30 mm × 45°` underside chest chamfer flowing tangentially into `R = 2.00 mm` roll** (`Z = 0.00..3.13 mm`) for Polar-grade skin comfort (`34.00 mm` flat bed pad cushioned squarely on the `31.00 mm` strap)
  - **Full Soap-Bar Lid Dome:** **`1.65 mm × 45°` lead-in flowing tangentially into `R = 2.60 mm` full-radius roll** (`dz = 2.73 mm`; zero overhangs)
- **Indestructible Closed Un-Slotted Strap Loops & Full-Height Tapered-Triangle Buttresses:**
  - **Zero slip-in slits:** `6.20 × 32.60 mm` closed strap loops (`Y in [-16.30, +16.30]`) pass the Polar H10 plastic buckle clip directly while keeping a **solid unbroken `1.50 × 3.20 mm` rounded-oval outer strap bar** (`0.70 mm × 45°` dual chest bevels + `R = 0.80 mm` top crest, `1.80 mm` bed contact)
  - **Full-Height Tapered-Triangle Side Bridge Buttresses:** `3.00 mm` wide side arms along `|Y| = 16.30..19.30 mm` start at **`3.45 mm` (Slim)** / **`5.20 mm` (`+Mic`)** inside the `R = 6.50 mm` pod walls and taper continuously down to `1.50 mm` at wing tips with `R = 1.40 mm` concave XY root flares, seamless `0.70 → 2.30 mm` bottom bevel loft, `0.65 mm` eased top edge, and `2.60 mm -> R = 1.60 mm` Base underside strap ramps across `32.20 mm`
- **`0.40 mm` Translucent PETG LED Floor Windows & Underside `RESET` Pinhole:**
  - **LED Floor Windows (`CHG1` & `D4`):** `Ø3.40 mm` pockets recessed strictly **inside** the Base floor (`Z = 0.40..1.20 mm`) beneath `(29.34, -11.98)` (red charge `CHG1`) and `(41.02, -11.98)` (yellow user `D4`), leaving a crisp **`0.40 mm` (2-layer) translucent PETG window** and a 100% smooth `Z = 0` chest underside
  - **`RESET (K1)` Paperclip Pinhole:** Flush **`Ø1.80 mm` through-floor pinhole** with a **`0.35 mm × 45°` chest-side countersink** at `(28.63, -15.30)` directly over XIAO `K1` (`RESET / CHIP_EN`, `D0` side) for effortless external paperclip reset without pulling the glued Lid or flipping the belly-down XIAO
  - `LP502030` LiPo (`19.92 × 30.75 × 4.76 mm` incl. PCM) in `20.60 × 32.60 mm` Bay 1 (`Z = 1.20..5.96 mm`) with **`DIV1` (`X = 24.90..26.10`) stopping at `Y = +12.00 mm`** for a **`4.00 mm` flush `+Y` battery wire corridor**
  - Floated XIAO ESP32-C6 (`20.96 × 17.78 × 4.50 mm`, `1.27 mm` PCB) centered at `(35.21, -5.90)` on `3.30 mm` piers (`wall_top_z = 6.00 mm`) + flush `SlotOverall(10.00, 3.60)` USB-C port (`DRC 14`) + **dual `2.40 mm` open-top drop-in wire slots** (`X = 29.00..31.40` & `39.02..41.42`) in the XIAO north (`+Y`) wall flanking `SW1`
  - Single `6.05 × 6.05 × 5.11 mm` switch (`SW1`) at `(35.21, +8.96)` sharing the XIAO `+Y` `1.00 mm` wall in a tight `6.33 × 6.33 mm` cradle w/ `3.00 mm` center bars (`0.25 mm` rest gap under `Z = 6.56 mm` plunger nub)
  - Oversized `20.90 × 15.20 mm` (`R = 4.00 mm`) flex-paddle w/ tight **`0.45 mm` U-slot** (`SLOT_GAP = 0.45`) & bold **`16.40 × 12.60 mm` (`R = 3.60 mm`) Option 2 tactile perimeter moat + 3 finger-grip grooves** (plus optional glue-on **`armoryclicker_halo_frame.step`** or `armoryclicker_button_cap.step`) + `2×` `10 mm` slotted cantilever snap tabs (`TONGUE_H = 3.20 mm`, `0.45 mm` net interference)
  - **Firmware Telemetry & Browser Recovery (`Rev v3.0.5`):** Zero-delay battery boot (`0 ms` OTA block), panic-free Wi-Fi sleep teardown, static IP `192.168.1.34` fast-wake, Boot & Wake Diagnostics Log, dark-mode dashboard + `75 ms` real-time Gesture Simulator & Timing Trainer at `http://armoryclicker.local/` (`/update` `.bin` browser OTA, `WIFI_PS_MIN_MODEM`, `10 min` sleep, RTC fast-wake)
- **`v3.2` / `v3.3` / `v3.4` Swappable Mic Lids (`A1`/`A2` `45°` Corner Tunnels & `B1`/`B2` Clean Countersinks on Shared `+Mic` Base):**
  - **`Lid A1` (`armoryclicker_v31_lid_a1_corner_same.step`, Same-Side `+Y`):** `Ø14.40 mm` cup (`Z = 6.55..8.95 mm`) at `(13.80, +7.30)` (button on TOP), `0.75 mm` deep flat ceiling / airtight bottom-port `Ø6.0/Ø3.0` seal ring (`seal_z0 = 8.20 mm` w/ zero protruding rib inside the cup), and an enlarged support-free **`3.20 × 1.45 mm` (`3.43 mm²`) `45°` zero-bridge acoustic arch** (`Z = 8.60..10.05 mm`) w/ a continuous sealed floor all the way to the `-X/+Y` soap-bar exterior corner clear of the under-pec fold
  - **`Lid A2` (`armoryclicker_v31_lid_a2_corner_opp.step`, Opposite-Side `-Y`):** Mic mirrored to `(13.80, -7.30)` with the identical flat `seal_z0 = 8.20 mm` cup seat, flush coplanar rib, and enlarged **`3.20 × 1.45 mm` (`3.43 mm²`) `45°` zero-bridge acoustic arch** (`Z = 8.60..10.05 mm`) exiting cleanly out the `-X/-Y` soap-bar corner + `"ARMORY v3.2 A2"` on `+Y` corner (wear flipped `180°` on strap with button on **BOTTOM** so tunnel aims `45°` UP & OUT toward chin)
  - **`Lid v3.3 A2` (`armoryclicker_v33_lid_a2_corner_opp.step`, Superseded Drop-In Lid at Unchanged `10.70 mm` Height):** `+0.75 mm` C6/`DIV1` ceiling relief, shortened `+X/+Y`-open mic cup, `clr_groove` dual-base compatibility, `+46%` split-hinge paddle w/ narrow Y-rib (replaced by `v3.4 A2` rigid box-slab).
  - **`Lid v3.4 A2` (`armoryclicker_v34_lid_a2_corner_opp.step`, Superseded):** Expanded `+46%` rigid-slab button + `+0.20 mm` stalk (replaced by `v3.5 A2` returning to original `v3.2` button & stalk).
  - **`Lid v3.5 A2` (`armoryclicker_v35_lid_a2_corner_opp.step`, Production Failsafe at Unchanged `10.70 mm` Height):**
    - **Original `v3.2` Normal Button & Stalk Feel:** Exact `20.90 × 15.20 mm` (`R = 4.00 mm`) flex-paddle (`Y = -0.20..+15.00`), `0.45 mm` U-slot, `16.40 × 12.60 mm` Option 2 moat + `3` grip grooves, `1.10 mm` living hinge, and normal **`plunger_bot_z = 6.56 mm`** (`0.25 mm` rest gap above `SW1` stem).
    - **Full-XIAO `+0.75 mm` Wire/Resistor Ceiling Pocket:** Because the normal paddle stops at `Y = -0.20`, the ceiling pocket expands cleanly across **`X = 22.40..42.60`, `Y = -15.00..-1.60`** (`Z = 8.95 → 9.70 mm`, leaving **`1.00 mm` = 5 solid PETG layers** roof) — giving generous overhead room for both `1/4W` resistors, `D1–D4` leads, and the `DIV1` crossing with zero thinning above the mic.
    - **Open + Shortened Mic Cup Skirt & Dual-Base Fit:** Keeps `cup_z0 = 7.50 mm` (`1.45 mm` skirt, **`1.54 mm` clear above `5.96 mm` LiPo**), `+X/+Y` quadrant opened to `Z = 8.85 mm`, `clr_groove` dual Saturday/Sunday Base compatibility (`0.072 mm³`), and the untouched **`3.20 × 1.45 mm` (`3.43 mm²`) `45°` corner acoustic tunnel** (`seal_z0 = 8.20 mm`). Debossed **`"ARMORY v3.5 A2"`**.
  - **`Lid v3.5F A2` (`armoryclicker_v35f_lid_a2_fatbtn.step`, Fat-Button Alternate at Unchanged `10.70 mm` Height):**
    - **Skinny Over Fat Silicone Wires, Thick Past the Stalk Rib:** Keeps the ENTIRE `-X` wire zone (`X = 25.40..34.01 mm`) 100% flat skinny ceiling (`Z = 8.95 mm`, full `2.85 mm` over XIAO PCB) so thick silicone leads never collide with the paddle underside; thickens ONLY the outer `+X` half (`X = 34.01..42.60 mm`, `Y = -6.70..+14.50 mm`, `R = 3.50`, `Z = 7.70..10.70 mm` = `3.00 mm` slab) from the stalk rib to the tip, paired with a light `0.85 mm` un-split living hinge, `4` grip grooves (`0.40 mm`), normal **`6.56 mm` plunger stalk**, south `c6_pocket` (`Y = -15.00..-8.40`), shortened `+X/+Y`-open mic cup, and `clr_groove` dual-base fit. Debossed **`"ARMORY v3.5F A2"`**.
  - **`Lid B1` / `Lid B2` (`armoryclicker_v31_lid_b1_flat_same.step` / `armoryclicker_v31_lid_b2_flat_opp.step`):** Same-side (`+Y`) & Opposite-side (`-Y`) direct `Ø2.80 mm` bore with a crisp **`45°` countersink (`Ø2.80 → Ø4.20 mm`)** printing flush flat at `Z = 0` (zero bridged hollow!)

---

"### Rev v3.6 — Skin-Safe Strap Wings (Base only; Lids unchanged and still fit)

- **Outer corners:** wing arms are now clipped to the R = 3.80 mm rounded wing footprint (the old square arm-tip block that stuck out past the rounded corner is gone), and the outer |Y| = 19.30 chest bevel now starts at the wing tip ( .70 mm) so no unbevelled corner block touches skin.
- **Strap-loop interior:** removed the R = 1.40 mm body-side corner flares and the  .20 mm ramp/slot width mismatch that left small hook/post slivers; the whole slot loop now gets one continuous  .70 mm × 45° chest-side chamfer (offset-loft cutter, no cusps) and the arm-edge bevel tapers out smoothly where the strap ramp meets the flat pod bottom.
- **File:** rmoryclicker_v36_base.step replaces rmoryclicker_v31_base.step. Z=0 edge count 61 (was 73). Mated Lid interference unchanged ( .072 mm³). The kernel's DRC 36 interior-groove check flags the strap-bar spandrels on both old and new Base (pre-existing false positive).

---

"### Rev v3.7 — Softer Wing Corners (Base only)

- Outer wing corner radius R = 3.80 → 5.00 mm (min. corner material ≈ 2.6 mm vs 3.0 mm straight bar/arm — still fully structural).
-  .60 mm bullnose round on the entire top outer wing rim; arm top-edge eases  .65 → 1.00 mm along the buttress, tip eased  .60 mm to match.
- Z=0 edge count 65; mated Lid interference unchanged ( .072 mm³). File rmoryclicker_v37_base.step replaces 36.

---

## 2. Bill of Materials (BOM)""

| Ref | Component | Qty | Dimensions / Spec | Purpose / Sourcing |
|---|---|---|---|---|
| `U1` | **Seeed Studio XIAO ESP32-C6** | 1 | `20.96 × 17.78 × 4.50 mm` (`1.27 mm` PCB) | Wi-Fi MCU, USB-C 100 mA charger, LP-GPIO deep-sleep wake |
| `BT1` | **3.7 V `LP502030` LiPo Pouch w/ PCM** | 1 | `250 mAh`, `4.76 × 19.92 × 30.75 mm` (calipered) | Internal LiPo battery |
| `SW1` | **Tactile Push-Button Switch** | 1 | `6.05 × 6.05 × 5.11 mm` (`3.86 mm` body) 4-pin | Oversized scoop-paddle trigger (`1×`, `2×`, `3×`, `Hold`) |
| `MK1` | **INMP441 I2S MEMS Mic** *(+Mic)* | 1 | `Ø14.0 × ~2.3 mm` bottom-port round PCB (no header pins) | Push-to-talk chest lavalier (`L/R` jumpered to `GND`) + stretched PTFE tape |
| `W1–W9` | **30 AWG Silicone Hookup Wire** | 4 / 9 | Ultra-flexible `200 °C` silicone stranded | `4` leads (`144 mm`) for Slim; `+5` I2S leads (`+175 mm`) for +Mic |
| `P1` | `armoryclicker_v31_base.step` | 1 | `67.6 × 38.6 × 8.8 mm` PETG | Latest +Mic Shared Soap-Bar Base (`10.70 mm` mated, `2.30 mm` chest bevel, `32.6 mm` closed strap loops, `0.40 mm` LED windows) |
| `P2` | `armoryclicker_v35_lid_a2_corner_opp.step` | 1 | `48.8 × 38.6 × 5.1 mm` PETG | **Production Failsafe `v3.5 A2` Lid** (Original `v3.2` `15.20 mm` button + `6.56 mm` stalk, full-XIAO `+0.75 mm` wire pocket `Y=-15..-1.6`, open `1.45 mm` cup, fits Sat & Sun Bases) |
| `P3` | `armoryclicker_v35f_lid_a2_fatbtn.step` | 1 | `48.8 × 38.6 × 5.1 mm` PETG | **Fat-Button Alternate `v3.5F A2` Lid** (`22.20 mm` paddle, skinny flat over `-X` wires `X<34.01`, thick `3.00 mm` outer half `X>=34.01`, normal `6.56 mm` stalk, `0.85 mm` hinge, open `1.45 mm` cup, fits Sat & Sun Bases) |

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

- **Filament:** PETG — keep global XY elephant-foot compensation OFF (`2.30 mm × 45°` Base / `1.65 mm × 45°` Lid bed chamfers prevent bottom-layer curl cleanly).
- **Layer Height:** `0.20 mm` (or `0.16 mm` for ultra-silky `R = 2.60 mm` soap-bar domes & `0.40 mm` LED light windows) — **Supports: OFF (all 3 `.step` files rest flat at `Z = 0.00 mm`, `0` overhangs)**.
- **Line Width / Walls:** `0.40 mm` nozzle, **`3` wall loops**, `25%` Gyroid or Grid infill.

---

## 5. Gate 4 & Gate 5 Verification

All mated assemblies (including **`v3.5 A2` Failsafe Lid** and **`v3.5F A2` Fat-Button Alternate Lid** on both Saturday 1-notch & Sunday 2-notch Bases) passed Gate 4 OpenCASCADE verification (`0` overhangs, watertight slicer tessellation, `0.072 mm³` interference, `DRC 10/13/14/22/24/27/29/34/36/37/39`) and Gate 5 visual inspection:

- **Interactive Pan-and-Zoom Inspector (`v3.5F A2` Fat-Button Alternate, `DRC 43`):** [`armoryclicker_pebble_v35f_inspector.html`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_v35f_inspector.html)
- **`v3.5F A2` Lid BRep 3D & Internals:** [`armoryclicker_pebble_v35f_a2_verification.png`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_v35f_a2_verification.png) | [`armoryclicker_pebble_v35f_a2_internal_mechanics.png`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_v35f_a2_internal_mechanics.png)
- **Interactive Pan-and-Zoom Inspector (`v3.5 A2` Normal-Button Failsafe, `DRC 43`):** [`armoryclicker_pebble_v35_inspector.html`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_v35_inspector.html)
- **`v3.5 A2` Lid BRep 3D & Internals:** [`armoryclicker_pebble_v35_a2_verification.png`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_v35_a2_verification.png) | [`armoryclicker_pebble_v35_a2_internal_mechanics.png`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_v35_a2_internal_mechanics.png)
- **Interactive Pan-and-Zoom Inspector (`v3.3 A2`, `DRC 43`):** [`armoryclicker_pebble_v33_inspector.html`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_v33_inspector.html)
- **`v3.3 A2` Drop-In Lid BRep 3D & Internals:** [`armoryclicker_pebble_v33_a2_verification.png`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_v33_a2_verification.png) | [`armoryclicker_pebble_v33_a2_internal_mechanics.png`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_v33_a2_internal_mechanics.png)
- **Interactive Pan-and-Zoom Inspector (`v3.2` Family, `DRC 43`):** [`armoryclicker_pebble_inspector.html`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_inspector.html)
- **DRC 42 Workbench Wiring & I2S Blueprint:** [`armoryclicker_pebble_wiring_blueprint.png`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_wiring_blueprint.png) ([SVG](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_wiring_blueprint.svg))
- **Soap-Bar Family 3D Showcase (`v3.2` Slim / `A1` / `A2` / `B2`):** [`armoryclicker_pebble_family_3d.png`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_family_3d.png)
- **`v3.2` Slim (`v301`) BRep 3D & Internals:** [`armoryclicker_pebble_v301_verification.png`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_v301_verification.png) | [`armoryclicker_pebble_v301_internal_mechanics.png`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_v301_internal_mechanics.png)
- **`v3.2` +Mic (`v31`) BRep 3D & Internals:** [`armoryclicker_pebble_v31_verification.png`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_v31_verification.png) | [`armoryclicker_pebble_v31_internal_mechanics.png`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_v31_internal_mechanics.png)
