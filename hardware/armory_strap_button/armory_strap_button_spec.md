# ArmoryClicker Polar Soap-Bar Pod Family — Master Engineering Spec (`Rev v3.11` — Closed North C6 Pocket Wall, Watch-Lug Rails & `1.90 mm` Strap-Entry Ramp)

> **Audio, Firmware (`Rev v3.2.5`), Server DSP & Benchmark Ledger:** See [ARMORY_CLICKER_MASTER_REFERENCE.md](../../docs/ARMORY_CLICKER_MASTER_REFERENCE.md) for the complete electrical/acoustic/ASR reference and settled benchmark table.

## Executive Summary

**ArmoryClicker (`Rev v3.11` — `armoryclicker_v311_base.step` & `armoryclicker_v311_lid.step`)** refines the `v3.10` watch-lug enclosure (`48.80 × 38.60 mm`, **`69.20 mm`** lug-to-lug, `10.70 mm` mated height) by scoping the `1.00 mm` `DIV1` wirepath saddle drop (`Z = 6.20 → 5.20 mm`) strictly to the **middle `2/3` of the XIAO ESP32-C6 pocket (`Y = -13.03..+1.23 mm`)**, so the divider rises back to full `6.20 mm` height at `Y = +1.23 mm` (`3.57 mm` BEFORE the north end of the C6 pocket at `+4.795 mm`) and closes the C6 pocket cleanly at full height on both ends. Retains the `v3.10` **watch-lug strap wing architecture** (`4.70 → 3.30 mm` straight-taper lugs flanking a recessed `3.00 × 2.15 mm` crossbar), the **`1.90 mm × 45°` + `R = 1.20 mm` rolled under-case pod strap-entry bevel**, `SLOT_GAP = 0.34 mm`, and `180°` flipped `"ARMORY"` / `"v3.11"` Lid debossing.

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
  - **`Lid B1` / `Lid B2` (`armoryclicker_v31_lid_b1_flat_same.step` / `armoryclicker_v31_lid_b2_flat_opp.step`):** Same-side (`+Y`) & Opposite-side (`-Y`) direct `Ø2.80 mm` bore with a crisp **`45°` countersink (`Ø2.80 → Ø4.20 mm`)** printing flush flat at `Z = 0` (zero bridged hollow!)

---

### Rev v3.11 — Full-Height North XIAO C6 Pocket Closure, Watch-Lug Rails & Deep `1.90 mm` Strap-Entry Ramp

- **`DIV1` C6-Scoped Middle-2/3 Wirepath Saddle (Base):** Computes the `1.00 mm` saddle drop (`Z = 6.20 → 5.20 mm`) across the middle `2/3` of the XIAO ESP32-C6 pocket length (`CAV_Y0 = -16.60..XIAO_POCK_Y1 = +4.795 mm`), placing the drop across **`Y = -13.03..+1.23 mm`** so `DIV1` returns to full `6.20 mm` height **`3.57 mm` before the north edge of the C6** and closes both south-west and north-west C6 corners completely.
- **Watch-Lug Side Rails & Recessed Crossbar (Base):** `WING_EXT = 10.20 mm` (`69.20 mm` lug-to-lug); beefy `3.00 mm` side lugs (`|Y| = 16.30..19.30 mm`) hold `4.70 mm` at the pod wall and taper linearly across an `R = 5.00 mm` G1 knee down to `3.30 mm` at the rounded nose (`R = 1.85 / 0.85 mm`, zero premature S-curve drop). The sleek unbroken crossbar (`3.00 × 2.15 mm`, `R = 0.75 mm` crown, `R = 0.95 mm` cheek saddle fillet) sits tucked `1.15 mm` inside the lug nose at `X = -9.05..-6.05 mm` (`6.05 × 32.60 mm` Polar buckle slot), cradling the chest strap below the protective lug cheeks.
- **2.5× Deeper Under-Case Pod Strap-Entry Bevel (Base):** Uniform `0.80 mm × 45°` (`R = 0.45 mm` shoulder roll) `Z = 0` chamfer transitions via a smooth cosine loft (`Y = ±9.50..±14.40 mm`) into a deep **`1.90 mm × 45°` + `R = 1.20 mm` rolled strap-entry ramp** along the `-X` (`X = 0.00`) and `+X` (`X = 48.80`) pod chest walls (`100%` support-free `<= 45°` overhangs, zero corner spikes, zero sharp ridges, `100%` watertight STL tessellation).
- **Preserved Lid Upgrades:** `SLOT_GAP = 0.34 mm` button U-slot (`0.25 mm` plunger stalk gap) and `180°` rotated `"ARMORY"` / `"v3.11"` Lid text (`Y = +5.2 / +10.8 mm`) for right-chest wear.
- **Current Production Set (`v3.11`): ONE Base + ONE Lid:** `armoryclicker_v311_base.step` + `armoryclicker_v311_lid.step` (`< 0.10 mm³` mated interference on both Saturday 1-notch & Sunday 2-notch Bases).
- **Recommended Wire:** Use thin-wall `30 AWG` PTFE/FEP stranded hookup wire (or `30 AWG` Kynar wire-wrap / `32–34 AWG` solderable magnet wire for short mic signal runs); avoid thick-jacket silicone or PVC wire.

---

## 2. Bill of Materials (BOM)

| Ref | Component | Qty | Dimensions / Spec | Purpose / Sourcing |
|---|---|---|---|---|
| `U1` | **Seeed Studio XIAO ESP32-C6** | 1 | `20.96 × 17.78 × 4.50 mm` (`1.27 mm` PCB) | Wi-Fi MCU, USB-C 100 mA charger, LP-GPIO deep-sleep wake |
| `BT1` | **3.7 V `LP502030` LiPo Pouch w/ PCM** | 1 | `250 mAh`, `4.76 × 19.92 × 30.75 mm` (calipered) | Internal LiPo battery |
| `SW1` | **Tactile Push-Button Switch** | 1 | `6.05 × 6.05 × 5.11 mm` (`3.86 mm` body) 4-pin | Oversized scoop-paddle trigger (`1×`, `2×`, `3×`, `Hold`) |
| `MK1` | **INMP441 I2S MEMS Mic** *(+Mic)* | 1 | `Ø14.0 × ~2.3 mm` bottom-port round PCB (no header pins) | Push-to-talk chest lavalier (`L/R` jumpered to `GND`) + stretched PTFE tape |
| `W1–W9` | **30 AWG Thin-Wall Hookup Wire** | 4 / 9 | `30 AWG` thin-wall PTFE/FEP or Kynar wire-wrap | `4` leads (`144 mm`) for Slim; `+5` I2S leads (`+175 mm`) for +Mic |
| `P1` | `armoryclicker_v311_base.step` | 1 | `69.2 × 38.6 × 8.8 mm` PETG | **`v3.11` watch-lug Base** (`10.70 mm` mated, closed north C6 pocket wall w/ `DIV1` saddle `-13.03..+1.23 mm`, watch-lug rails, tucked `3.00×2.15 mm` bar, `1.90 mm` strap ramp, `0.40 mm` LED windows) |
| `P2` | `armoryclicker_v311_lid.step` | 1 | `48.8 × 38.6 × 5.1 mm` PETG | **Production `v3.11` Lid** (`15.20 mm` button, `0.34 mm` U-slot, `6.56 mm` stalk, `+0.75 mm` C6 pocket, open `1.45 mm` mic cup, `180°` flipped `ARMORY v3.11`) |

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

- **Filament:** PETG — keep global XY elephant-foot compensation OFF (`0.80 mm` / `1.90 mm × 45°` rolled Base / `1.65 mm × 45°` Lid bed chamfers prevent bottom-layer curl cleanly).
- **Layer Height:** `0.20 mm` (or `0.16 mm` for ultra-silky `R = 2.60 mm` soap-bar domes & `0.40 mm` LED light windows) — **Supports: OFF (both `.step` files rest flat at `Z = 0.00 mm`, `0` overhangs)**.
- **Line Width / Walls:** `0.40 mm` nozzle, **`3` wall loops**, `25%` Gyroid or Grid infill.

---

## 5. Gate 4 & Gate 5 Verification

All mated assemblies (including **`v3.11` Watch-Lug Base + `v3.11` Lid** on both Saturday 1-notch & Sunday 2-notch Bases) passed 100% of Gate 4 OpenCASCADE verification (`Checks 1/2/2b` watertight slicer tessellation, `Check 3` 45 clean `Z = 0` edges, `DRC 29` `0` overhangs on Base & Lid, `0.072 mm³` mated interference, `DRC 34` chiral parity, `DRC 14` stadium USB-C, `DRC 10/13/22/24/27/36/37/39`) and Gate 5 visual inspection:

- **Interactive Mobile-Ready WebGL 3D STEP Viewer (`v3.11` Base + Lid):** [`armoryclicker_v311_step_viewer.html`](file:///C:/Users/davef/.gemini/antigravity/brain/f9f302f9-914c-4450-9d80-012f387858bd/armoryclicker_v311_step_viewer.html)
- **`v3.11` 6-Panel Proof Sheet (Watch Lugs, Low Bar, `1.90 mm` Ramp, Closed C6 Pocket `DIV1`, Flipped Text):** [`armoryclicker_v311_review.png`](file:///C:/Users/davef/.gemini/antigravity/brain/f9f302f9-914c-4450-9d80-012f387858bd/armoryclicker_v311_review.png)
- **`v3.11` BRep 3D Verification & Internal Mechanics:** [`armoryclicker_v311_verification.png`](file:///C:/Users/davef/.gemini/antigravity/brain/f9f302f9-914c-4450-9d80-012f387858bd/armoryclicker_v311_verification.png) | [`armoryclicker_v311_internal_mechanics.png`](file:///C:/Users/davef/.gemini/antigravity/brain/f9f302f9-914c-4450-9d80-012f387858bd/armoryclicker_v311_internal_mechanics.png)

- **Interactive Pan-and-Zoom Inspector (`v3.5 A2` Normal-Button Failsafe, `DRC 43`):** [`armoryclicker_pebble_v35_inspector.html`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_v35_inspector.html)
- **`v3.5 A2` Lid BRep 3D & Internals:** [`armoryclicker_pebble_v35_a2_verification.png`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_v35_a2_verification.png) | [`armoryclicker_pebble_v35_a2_internal_mechanics.png`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_v35_a2_internal_mechanics.png)
- **Interactive Pan-and-Zoom Inspector (`v3.3 A2`, `DRC 43`):** [`armoryclicker_pebble_v33_inspector.html`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_v33_inspector.html)
- **`v3.3 A2` Drop-In Lid BRep 3D & Internals:** [`armoryclicker_pebble_v33_a2_verification.png`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_v33_a2_verification.png) | [`armoryclicker_pebble_v33_a2_internal_mechanics.png`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_v33_a2_internal_mechanics.png)
- **Interactive Pan-and-Zoom Inspector (`v3.2` Family, `DRC 43`):** [`armoryclicker_pebble_inspector.html`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_inspector.html)
- **DRC 42 Workbench Wiring & I2S Blueprint:** [`armoryclicker_pebble_wiring_blueprint.png`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_wiring_blueprint.png) ([SVG](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_wiring_blueprint.svg))
- **Soap-Bar Family 3D Showcase (`v3.2` Slim / `A1` / `A2` / `B2`):** [`armoryclicker_pebble_family_3d.png`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_family_3d.png)
- **`v3.2` Slim (`v301`) BRep 3D & Internals:** [`armoryclicker_pebble_v301_verification.png`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_v301_verification.png) | [`armoryclicker_pebble_v301_internal_mechanics.png`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_v301_internal_mechanics.png)
- **`v3.2` +Mic (`v31`) BRep 3D & Internals:** [`armoryclicker_pebble_v31_verification.png`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_v31_verification.png) | [`armoryclicker_pebble_v31_internal_mechanics.png`](file:///C:/Users/davef/.gemini/antigravity/brain/56cb6b62-18d8-4348-a2a7-c3fc7b3057b1/armoryclicker_pebble_v31_internal_mechanics.png)
