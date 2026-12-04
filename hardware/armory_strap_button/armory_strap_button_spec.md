# ArmoryClicker Polar Soap-Bar Pod Family — Master Engineering Spec (`Rev v3.12` — Flush Pillowed Strap Wings, `-Y` Clamshell Book-Spine Wiring, Single + Dual-Mic Lids)

> **Audio, Firmware (`Rev v3.4.0`), Server DSP & Benchmark Ledger:** See [ARMORY_CLICKER_MASTER_REFERENCE.md](../../docs/ARMORY_CLICKER_MASTER_REFERENCE.md) for the complete electrical/acoustic/ASR reference, ESP-NOW 3-mode radio stack, and settled benchmark table.

## Executive Summary

**ArmoryClicker (`Rev v3.12` — `armoryclicker_v312_base.step`, `armoryclicker_v312_lid_single.step`, `armoryclicker_v312_lid_dual.step`)** refines the Polar soap-bar chest pod (`48.80 × 38.60 × 10.70 mm`) around Dave's hardware, comfort, and bench-wiring workflow:
1. **Flush, Nub-Free Pillowed Strap Wings (`66.90 mm` wing-to-wing):** Eliminates the `1.15 mm` protruding watch-lug nubs (`WING_EXT = 9.05 mm` flush with `BAR_OUTER_X = -9.05 mm`), rounds the outer plan corners generously (`R = 3.00 mm`), slims the crossbar height (`BAR_H = 1.85 mm`), and keeps the seamless `32.60 × 6.05 mm` Polar H10 buckle slot and deep **`1.90 mm × 45° + R = 1.20 mm`** under-case chest strap-entry ramp.
2. **`-Y` USB-C Wall Clamshell Book-Spine Wiring Architecture (Zero Extra Connectors):** Positions both halves side-by-side along their flat `-Y` (`Y = -19.30 mm`) USB-C wall during bench soldering. Dedicated **`-Y` Clamshell Ribbon Docks** (`U`-channels with `1.00 mm` PETG cheeks) and internal fold-alignment index notches on both Base (`Z = 5.20..6.20 mm`) and Lid (`Z = 7.95..8.95 mm`, `1.75 mm` mated vertical clearance) capture all 5 `30 AWG` mic wires (`3V3`, `GND`, `SCK`, `WS`, `SD`) cleanly along one strain-relieved fold spine so the Lid swings `180°` open or closed like a book without pulling solder pads.
3. **Single-Mic (`v3.12`) & Dual-Mic Stereo ANC (`v3.12D`) Drop-In Lids on One Shared Base:** Preserves the exact friction-fit **`Ø14.40 mm`** mic cup (`seal_z0 = 8.20 mm`) and **`3.20 × 1.45 mm` (`3.43 mm²`) `45°` support-free corner acoustic tunnel**, plus an optional **`v3.12D` Dual-Mic Lid** (`±7.90 mm` centered cups with a `1.40 mm` solid septum and `5.0 mm` center jumper pass-through) aiming `-Y` (`A2` mouth-facing, `L/R → GND` Left) and `+Y` (`A1` belly-facing, `L/R → VDD` Right) for OptiPlex adaptive noise cancellation & near-field voice gating.

---

## 1. Mechanical Envelope & Clamshell Stackup (`Method 2`, `DRC 8, 10, 13, 14, 22, 29, 30, 34`)

- **Pod Footprint & Mated Height:** `48.80 mm (L) × 38.60 mm (W) × 10.70 mm (H)` (`h_shelf = 5.60 mm`, `lid_ceil_z = 8.95 mm`, `ROOF_T = 1.75 mm`, `+0.75 mm` C6 ceiling pocket `Y = -14.80..-1.60`).
- **Flush Strap Wing Geometry (`66.90 mm` overall span):**
  - **Zero Protruding Nubs:** `WING_EXT = 9.05 mm` flush with `BAR_OUTER_X = -9.05 mm`, generous **`R = 3.00 mm`** pillowed outer plan corners, `R = 0.80 mm` inner buckle-slot corners (`32.60 × 6.05 mm` closed loop), and `BAR_H = 1.85 mm` sleek continuous crossbar.
  - **Chest-Comfort Contour:** `LUG_ROOT_H = 4.70 mm` pod rails transition smoothly across `R = 2.50 mm` / `R = 2.00 mm` knees to `1.85 mm` crossbars (`R = 0.75 mm` top fillet, `0.60 mm × 45°` `Z=0` chamfer + `R = 0.35 mm` roll), paired with the **`1.90 mm × 45° + R = 1.20 mm`** under-case strap-entry ramp (`|Y| <= 9.50 mm` cosine-eased to `Y = ±13.60 mm`).
- **`-Y` Clamshell Book-Spine Ribbon Docks (`X = 20.20..26.00 mm, Y = -16.60..-15.10 mm`):**
  - **Base Dock (`Z = 1.20..6.20 mm`):** Solid floor plinth (`Z = 5.20 mm`) + `1.00 mm` left cheek (`X = 20.20..21.20 mm`) + `DIV1` right cheek (`X = 24.90..26.10 mm`) create a **`3.70 × 1.00 mm`** recessed U-channel beside the `31.40 mm` LiPo bay (`Y = -15.40..+16.00 mm`).
  - **Lid Dock (`Z = 7.95..8.95 mm`):** Matched `1.00 mm` cheeks at `X = 20.20..21.20` and `25.00..26.00 mm` form a **`3.80 mm`** ceiling U-channel sitting **`1.75 mm`** cleanly above Base cheeks (`0.000 mm³` mated interference; `3.75 mm` fold-bend height).
  - **Internal Alignment Index Notches:** Matching `1.80 × 0.55 mm` internal lip notches at `X = 22.20..24.00 mm, Y = -16.60 mm` (`Z = h_shelf`) keep both housings aligned when opened flat `180°` side-by-side.
- **Mic Cup & Tunnel Variants (`v3.12` Single vs. `v3.12D` Dual):**
  - **Single-Mic Lid (`armoryclicker_v312_lid_single.step`):** `MK1` (`Ø14.40 mm`, `cup_z0 = 7.50 mm`, `seal_z0 = 8.20 mm`) at `(13.80, -7.30)` with `+X` wire arc open toward the `-Y` ribbon dock and `45°` corner tunnel exiting `(-X, -Y)` (`ARMORY v3.12` rotated `180°` on `+Y` roof).
  - **Dual-Mic Lid (`armoryclicker_v312_lid_dual.step`):** Symmetric `MK1` at `(13.80, -7.90)` and `MK2` at `(13.80, +7.90)` (`15.80 mm` center-to-center, `1.40 mm` solid separator septum, `3.8 mm` center `+X` slot `X = 14.20..18.00, Y = -1.20..+1.20` for flat `30 AWG` Kynar daisy-chain jumpers, `34.8 mm` acoustic port baseline) with `ARMORY v3.12D` centered on the `1.75 mm` central roof band (`Y = -2.1 / +2.2 mm`).
- **Base Internals Preserved:** `LP502030` LiPo in Bay 1 (`31.40 mm` clear), floated XIAO ESP32-C6 (`3.30 mm` piers, `DIV1` middle-2/3 saddle `Y = -13.03..+1.23 mm`, flush `SlotOverall(10.00, 3.60)` USB-C, dual `2.40 mm` drop-in wire slots, `0.40 mm` `CHG1`/`D4` LED floor windows, `Ø1.80 mm` `RESET` pinhole), `SW1` cradle + `0.34 mm` U-slot paddle, and `2×` `10 mm` slotted cantilever snap tabs (`0.45 mm` net interference).

---

## 2. Bench Assembly & `-Y` Clamshell Wiring Guide

1. **Wire Selection (`30 AWG` Kynar + Flexible Spine Bridge):**
   - Use **`30 AWG` Kynar (`0.50 mm` OD solid-core)** for all **fixed non-flex runs**: XIAO→`SW1`, `D0` battery divider (`R1/R2` resistors laid flat or tucked into the `3.30 mm` airgap under the XIAO C6), and the short **5-wire `MK2 ↔ MK1` jumpers** inside the Dual-Mic Lid.
   - Because solid-core Kynar work-hardens if repeatedly bent across a hinge, use **`30 AWG` stranded PTFE/FEP wire** (or stranded `30 AWG` ribbon / gentle slack U-loop of silicone `30 AWG` — keep repeated flex off solid Kynar) for the short **`18 mm` `-Y` Clamshell spine bridge** between the Base and Lid docks!
2. **Step-by-Step `-Y` Book-Spine Fold Workflow:**
   - **Pre-seat hardware first:** Drop/hot-glue XIAO C6, `SW1`, and `LP502030` into Base; press-fit `MK1` (`L/R → GND` bridge) and optional `MK2` (`L/R → VDD` bridge) into the tight `Ø14.40 mm` Lid cup(s) so the Lid acts as a soldering vise.
   - **Lay Base & Lid flat side-by-side** touching along their **`-Y` USB-C edges** (align the internal `-Y` index notches at `X = 22.2..24.0 mm`; Base open up, Lid cavity facing up).
   - **Route the 5-wire flat ribbon** side-by-side (`3V3`, `GND`, `SCK`, `WS`, `SD`) across the aligned `-Y` docks, secure each dock with a tiny strip of Kapton tape or a drop of hot glue so pull loads NEVER reach solder pads, solder the Lid end cleanly to `MK1` (and daisy-chain `MK2`), solder the Base end to XIAO (`3V3`, `GND`, `D2`, `D3`, `D4`), and fold the Lid `180°` onto the Base until the `-X/+X` cantilever tabs click shut.

---

## 3. Bill of Materials (BOM)

| Ref | Component | Qty | Dimensions / Spec | Purpose / Sourcing |
|---|---|---|---|---|
| `U1` | **Seeed Studio XIAO ESP32-C6** | 1 | `20.96 × 17.78 × 4.50 mm` (`1.27 mm` PCB) | ESP-NOW / Wi-Fi MCU, USB-C charger, `D1` LP-GPIO wake |
| `BT1` | **3.7 V `LP502030` LiPo Pouch w/ PCM** | 1 | `250 mAh`, `4.76 × 19.92 × 30.75 mm` | Internal LiPo battery (`31.40 mm` clear Bay 1) |
| `SW1` | **Tactile Push-Button Switch** | 1 | `6.05 × 6.05 × 5.11 mm` 4-pin | Paddle trigger (`1×`, `2×`, `3×`, `Hold` PTT) |
| `MK1` | **INMP441 I2S MEMS Mic (Primary/Mouth)** | 1 | `Ø14.0 × ~2.3 mm` (`L/R → GND`, Left ch) | `-Y` corner tunnel aiming `45°` up toward chin |
| `MK2` | **INMP441 I2S MEMS Mic (ANC Ref)** *(Dual only)* | 0 / 1 | `Ø14.0 × ~2.3 mm` (`L/R → VDD`, Right ch) | `+Y` corner tunnel aiming `45°` down for stereo ANC / near-field gating |
| `R1/R2` | **Voltage Divider Resistors** *(optional vbat)* | 2 | `100 kΩ + 100 kΩ` (`1/8W` or SMD flat in C6 airgap) | `BAT+ → R1 → D0 → R2 → GND` (lay flat below `Z = 6.0 mm`) |
| `W1–W9` | **`30 AWG` Kynar + Stranded Spine Wire** | 9 / 14 | `0.50 mm` Kynar fixed + `30 AWG` PTFE/FEP spine | `4` Base leads + `5` `-Y` Clamshell leads (+`5` Lid jumpers on `v3.12D`) |
| `P1` | **`armoryclicker_v312_base.step`** | 1 | `66.90 × 38.60 × 8.80 mm` PETG | Shared `v3.12` Flush Strap-Wing Base w/ `-Y` Clamshell Ribbon Dock |
| `P2a` | **`armoryclicker_v312_lid_single.step`** | 1 | `48.80 × 38.60 × 5.10 mm` PETG | Single-Mic Lid (`ARMORY v3.12`) w/ `-Y` Clamshell Dock |
| `P2b` | **`armoryclicker_v312_lid_dual.step`** | 0 / 1 | `48.80 × 38.60 × 5.10 mm` PETG | Dual-Mic Stereo ANC Lid (`ARMORY v3.12D`) w/ `-Y` Dock & `1.40 mm` septum |

---

## 4. Consolidated Electrical Netlist & Wire Cut Lengths (`DRC 16`)

*(Fixed internal jumpers use `30 AWG` Kynar; the 5 Base↔Lid clamshell spine leads route through the `-Y` docks (`X = 21.2..24.9, Y = -16.0`) with an `~8 mm` U-bend service loop + `4.0 mm` strip + `+5.0 mm` snip excess. Longest single run = `33 mm` Base↔Lid (`42 mm` pre-strip cut); total wire stock = **`144 mm` (Base fixed) + `195 mm` (5 Clamshell spine) + `125 mm` (`MK1↔MK2` Dual Lid jumpers) = `464 mm` max**.)*

| Net Name | From (Pin / Pad) | To (Pin / Pad) | Wire Type / Color | Geometric Path | Cut Length (`+5 mm`) | MCU GPIO / Role |
|---|---|---|---|---|---|---|
| `BAT+` | `BT1 (+ Red PCM)` | `U1 (BAT+ Underside)` | 30 AWG Red Kynar | `23 mm` | **`33 mm`** | LiPo + 100 mA USB-C charge |
| `BAT-` | `BT1 (- Black PCM)` | `U1 (BAT- Underside)` | 30 AWG Black Kynar | `23 mm` | **`33 mm`** | LiPo ground return |
| `BTN1_D1` | `U1 (D1 / GPIO1)` | `SW1 (Left Leg Pair)` | 30 AWG Blue Kynar | `30 mm` | **`40 mm`** | LP-GPIO Wake (`LOW`) + `INPUT_PULLUP` |
| `GND_SW` | `U1 (GND)` | `SW1 (Right Leg Pair)` | 30 AWG Slate Kynar | `28 mm` | **`38 mm`** | Switch ground return |
| `MIC_3V3` | `U1 (3V3)` → Base `-Y` Dock → Lid `-Y` Dock | `MK1 (VDD)` | 30 AWG PTFE Red | `30 mm` *(incl. U-bend)* | **`40 mm`** | Regulated 3.3 V I2S supply (spine bridge) |
| `MIC_GND` | `U1 (GND)` → Base `-Y` Dock → Lid `-Y` Dock | `MK1 (GND + L/R)` | 30 AWG PTFE Black | `33 mm` *(incl. U-bend)* | **`42 mm`** | I2S GND + `MK1` Left channel (`L/R→GND`) |
| `MIC_SCK` | `U1 (D2 / GPIO2)` → `-Y` Docks | `MK1 (SCK)` | 30 AWG PTFE Violet | `28 mm` *(incl. U-bend)* | **`38 mm`** | I2S Bit Clock (spine bridge) |
| `MIC_WS` | `U1 (D3 / GPIO21)` → `-Y` Docks | `MK1 (WS)` | 30 AWG PTFE Green | `28 mm` *(incl. U-bend)* | **`38 mm`** | I2S Word Select (spine bridge) |
| `MIC_SD` | `U1 (D4 / GPIO22)` → `-Y` Docks | `MK1 (SD)` | 30 AWG PTFE Amber | `27 mm` *(incl. U-bend)* | **`37 mm`** | I2S Serial Data `16 kHz` (spine bridge) |
| `MK2_BUS` *(v3.12D)* | `MK1 (VDD, GND, SCK, WS, SD)` | `MK2 (VDD+L/R, GND, SCK, WS, SD)` | 5× 30 AWG Kynar | `16 mm` each *(via center slot)* | **`25 mm` × 5** | Parallel Right-channel I2S bus (`L/R→VDD`) |

---

## 5. Flash Studio Slicer Profile (`Flashforge Adventurer 5M Pro` — PETG)

- **Filament:** PETG — keep global XY elephant-foot compensation OFF (`0.60 mm` wing bevel, `1.90 mm × 45°` pod ramp, and `1.65 mm × 45°` Lid bed chamfers stay self-cleaning).
- **Layer Height:** `0.16 mm` (recommended for smooth `R = 3.00 / 2.60 mm` soap-bar rolls and sharp `0.40 mm` LED windows) or `0.20 mm` — **Supports: OFF (`0` overhangs, all 3 `.step` files rest flat at `Z = 0.00 mm`)**.
- **Line Width / Walls:** `0.40 mm` nozzle, **`3` wall loops**, `25%` Gyroid or Grid infill.

---

## 6. Gate 4 & Gate 5 Verification (`v3.12`)

Verified via OpenCASCADE Gate 4 (`verify_cad_kernel.py` — both Single-Mic `v3.12` & Dual-Mic `v3.12D` pairs, watertight STL tessellation, `0` overhangs, `< 0.15 mm³` mated interference, chiral parity, `Check 8g-snap`, `Check 8f`, `DRC 22`) and Gate 5 3D/Blueprint inspection:

- **Interactive Side-Pane Pan-and-Zoom Inspector (`DRC 43`, `12×` Vector Zoom):** [`armoryclicker_v312_inspector.html`](file:///C:/Users/davef/.gemini/antigravity/brain/d72da35d-77a1-49a9-9b4d-07c4404b7148/armoryclicker_v312_inspector.html)
- **Clamshell Bench-Wiring Blueprint (`DRC 42`, `.png` + `.svg`):** [`armoryclicker_v312_wiring_blueprint.png`](file:///C:/Users/davef/.gemini/antigravity/brain/d72da35d-77a1-49a9-9b4d-07c4404b7148/armoryclicker_v312_wiring_blueprint.png) ([SVG](file:///C:/Users/davef/.gemini/antigravity/brain/d72da35d-77a1-49a9-9b4d-07c4404b7148/armoryclicker_v312_wiring_blueprint.svg))
- **Gate 5 3D BRep Verification (Dual-Mic & Single-Mic):** [`armoryclicker_v312_dual_verification.png`](file:///C:/Users/davef/.gemini/antigravity/brain/d72da35d-77a1-49a9-9b4d-07c4404b7148/armoryclicker_v312_dual_verification.png) | [`armoryclicker_v312_single_verification.png`](file:///C:/Users/davef/.gemini/antigravity/brain/d72da35d-77a1-49a9-9b4d-07c4404b7148/armoryclicker_v312_single_verification.png)
- **Gate 5 Internal Mechanics & `-Y` Spine Cross-Section:** [`armoryclicker_v312_internal_mechanics.png`](file:///C:/Users/davef/.gemini/antigravity/brain/d72da35d-77a1-49a9-9b4d-07c4404b7148/armoryclicker_v312_internal_mechanics.png)
