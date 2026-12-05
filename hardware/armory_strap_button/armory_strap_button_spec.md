# ArmoryClicker Polar Soap-Bar Pod Family — Master Engineering Spec (`Rev v3.13` & `v3.13F` — 360° Mic Pockets, Dual-Mic A/B Lids, `-Y` / `+Y` Clamshell Spines, Stereo FW `Rev v3.4.5`)

> **Audio, Firmware (`Rev v3.4.5`), Server DSP & Benchmark Ledger:** See [ARMORY_CLICKER_MASTER_REFERENCE.md](../../docs/ARMORY_CLICKER_MASTER_REFERENCE.md) and [`dual_mic_dsp.py`](../../server/armory_cam/dual_mic_dsp.py) for the radio stack, NLMS adaptive noise cancellation DSP, and settled benchmarks.

## Executive Summary

**ArmoryClicker (`Rev v3.13` & Flipped `Rev v3.13F`)** refines the Polar chest-strap pod (`66.90 × 38.60 × 10.70 mm` wing-to-wing) with **zero extra board-to-board connectors**, flush comfort-contoured strap wings, **full 360° unbroken mic retaining pockets (`+0.25 mm` taller walls, `0.95 mm` rim above seal ring)**, **3 swappable Dual-Mic Acoustic A/B Lids (`D1 / D2 / D3`)** + Single-Mic Lid on **two selectable Clamshell Book-Spine wiring families** (100% drop-in compatible with already-printed `v3.12` / `v3.12F` bases):
1. **Flush, Nub-Free Straight-Taper Strap Wings (`66.90 mm` overall span):** Eliminates protruding watch-lug nubs (`WING_EXT = 9.05 mm` flush with `BAR_OUTER_X`), rounds outer corners (`R = 3.00 mm`), replaces the two-knee S-curve with **one unbroken `10.2°` straight taper** from `4.70 mm` at pod tangent to `1.90 mm` at outer tip (`2.44 mm` at the inner crossbar corner, `R = 0.75 mm` top fillet, `0.60 mm × 45°` + `R = 0.35 mm` Z=0 roll), and keeps the seamless `32.60 × 6.05 mm` Polar H10 buckle slot and **`1.90 mm × 45° + R = 1.20 mm`** under-case chest strap-entry ramp.
2. **Two Clamshell Book-Spine Families (Both Drop-In Wired Outside the Case, Folded `180°` Cleanly):**
   - **Standard `-Y` USB-C Spine (`v3.13`):** Base & Lid open flat along the `-Y` (`Y = -19.30 mm`) USB-C wall via matched `-Y` Ribbon Docks (`X = 20.20..26.00 mm, Y = -16.60..-15.10 mm`) and alignment index notches (`X = 22.20..24.00 mm`).
   - **Alternate Flipped `+Y` Under-C6 Switch-Window Spine (`v3.13F`):** Moves the Ribbon Dock & `6.0 mm` flat fold saddle onto the **`+Y` edge** (`X = 25.20..30.80 mm, Y = +14.50..+16.00 mm`) directly behind the left `SW1` under-C6 drop-in window (`X = 29.00..31.40 mm`). Lets you solder long `30 AWG` FEP leads to the XIAO ESP32-C6 on the bench, drop the C6 face-down with leads tucked inside its **`3.30 mm` airgap**, feed the 5 mic wires out the left `SW1` window into the `+Y` dock, and fold across `+Y` over the `360°` mic cup rim (`Z = 6.75 mm`) into `MK1/MK2` (button paddle shifted `-1.00 mm` to `Y = +14.00 mm`; plunger stays at `(35.21, +8.96)`).
3. **Full `360°` Mic Pockets (`+0.25 mm` Taller Rim) & 3 Swappable Dual-Mic Stereo A/B Lids (`D1 / D2 / D3`):** Alongside Single-Mic (`MK1` `-Y` `45°` mouth snorkel, `Ø14.40 mm` friction cup), three A/B test lids add `MK2` (`L/R → VDD`, Right channel) across a **`1.40 mm` full figure-8 acoustic septum**. All 8 lids upgrade every `MK1`/`MK2` pocket to an **unbroken `360°` perimeter wall** (`cup_z0 = 7.25 mm`, `1.70 mm` tall below ceiling / `0.95 mm` above `seal_z0 = 8.20 mm`, keeping `1.29 mm` LiPo headroom) with over-rim `30 AWG` wire routing (`Z = 6.75 mm`):
   - **`D1` (`v3.13D1` / `v3.13F1`) Down & Center:** `MK2` `45°` corner snorkel at `(-X, +Y)`, **`34.8 mm`** port baseline.
   - **`D2` (`v3.13D2` / `v3.13F2`) Down & Out:** `MK2` `~28.5°` outboard tunnel exiting `+Y` wall at `(20.0, +19.3)`, **`40.0 mm`** max baseline (tongue notch + cleared groove keep tunnel floor 100% sealed).
   - **`D3` (`v3.13D3` / `v3.13F3`) Front Ambient:** `MK2` `Ø2.80 → Ø4.20 mm` `45°` countersunk front face port at `(13.8, +7.9)`, **`27.6 mm`** baseline, zero shirt rustle.
   - **OptiPlex Stereo Acoustic Lab:** Firmware `Rev v3.4.1+` (`Rev v3.4.5` live) adds `GET /api/mic/stereo-level` & `GET /api/mic/record?sec=N&ch=2` (`16 kHz / 16-bit` stereo WAV, `L = MK1 Mouth`, `R = MK2 Cancel`); the `#clicker` dashboard **Dual-Mic A/B Acoustic Lab** card + `scripts/analyze_dual_mic_ab.py` run voice-gated NLMS adaptive cancellation and play back `Mouth (L)`, `Cancel (R)`, and `NLMS Cleaned` side-by-side.

---

## 1. Mechanical Envelope, Wing Profile & Spine Geometry (`Method 2`, `DRC 8, 10, 13, 14, 22, 29, 30, 34`)

- **Pod Footprint & Mated Height:** `48.80 mm (L) × 38.60 mm (W) × 10.70 mm (H)` (`66.90 mm` overall strap-wing span; `h_shelf = 5.60 mm`, `lid_ceil_z = 8.95 mm`, `ROOF_T = 1.75 mm`, `+0.75 mm` C6 ceiling pocket `Y = -14.80..-1.60`).
- **Flush Straight-Taper Strap Wings (`66.90 mm` span):** `WING_EXT = 9.05 mm` flush with `BAR_OUTER_X = -9.05 mm`, `R = 3.00 mm` outer corners, `R = 0.80 mm` inner slot corners (`32.60 × 6.05 mm` loop), one unbroken `10.2°` straight taper from `4.70 mm` at pod tangent (`X = 6.50 mm`) to `1.90 mm` at outer tip (`2.44 mm` inner crossbar corner, `R = 0.75 mm` top fillet, `0.60 mm × 45°` + `R = 0.35 mm` Z=0 roll), and `1.90 mm × 45° + R = 1.20 mm` under-case strap-entry ramp (`|Y| <= 9.50 mm` easing to `Y = ±13.60 mm`).
- **Standard `-Y` USB-C Clamshell Dock (`v3.13` Base & Lids):**
  - Base dock `X = 20.20..26.00 mm, Y = -16.60..-15.10 mm, Z = 5.20..6.20 mm` (`3.70 mm` channel beside `31.40 mm` LiPo bay) + mirrored Lid dock (`Z = 7.95..8.95 mm`, `1.75 mm` mated vertical clearance) + `1.80 × 0.55 mm` alignment notches at `X = 22.20..24.00, Y = -16.60`. Identical Base geometry to `v3.12` (100% drop-in interchangeable).
- **Flipped `+Y` Under-C6 Switch-Window Clamshell Dock (`v3.13F` Base & Lids):**
  - Removes the `-Y` dock (giving full `32.60 mm` LiPo bay length) and places Base dock (`Z = 5.20..6.20 mm`, `3.60 mm` clear) + Lid dock (`Z = 7.95..8.95 mm`, `1.75 mm` clear) at **`X = 25.20..30.80 mm, Y = +14.50..+16.00 mm`**, directly aligned behind the left `SW1` under-C6 drop-in window (`X = 29.00..31.40 mm`). Identical Base geometry to `v3.12F` (100% drop-in interchangeable).
  - A **`6.00 mm` flat wire fold saddle** (`X = 25.00..31.00 mm`, down to `Z = 6.20 mm` flush with the Base dock cheeks, leaving `2.75 mm` vertical clearance under the Lid roof) crosses the `+Y` registration tongue (`+Y` carries zero snap tabs).
  - Lid button paddle shifts `-1.00 mm` on `+Y` (`paddle_y1 = +14.00`, `btn_cy = +6.40`; plunger stalk remains centered on `SW1` at `(35.21, +8.96)`), preserving a 100% rigid Lid roof along `Y = +14.60..+16.00 mm` above the `+Y` dock.
- **Full `360°` Mic Cups (`Ø14.40 mm` Friction Fit, `cup_z0 = 7.25 mm`, `seal_z0 = 8.20 mm`) & Acoustic A/B Tunnels:**
  - **Unbroken `360°` Retaining Ring + `+0.25 mm` Taller Rim:** Every `MK1` and `MK2` cup now forms a complete continuous `360°` wall (`1.70 mm` tall below `lid_ceil_z = 8.95 mm`, **`0.95 mm` rim above `seal_z0 = 8.20 mm`** vs `0.70 mm` in `v3.12`, leaving **`1.29 mm`** clear above the `5.96 mm` LiPo and `1.05 mm` above `6.20 mm` Base internals). `30 AWG` leads and `MK1↔MK2` jumpers dress cleanly **over** the cup rim (`Z = 6.75 mm`).
  - **Single (`lid_single`):** `MK1` at `(13.80, -7.30)` with `3.20 × 1.45 mm` (`3.43 mm²`) `45°` corner snorkel at `(-X, -Y)`.
  - **Dual A/B (`D1 / D2 / D3`):** Symmetric `MK1` at `(13.80, -7.90)` and `MK2` at `(13.80, +7.90)` (`15.80 mm` center-to-center, full-width `1.40 mm` figure-8 center septum, `0.80 mm` outer `+Y` tangent wall inside `CAV_Y1 - 0.10 = +15.90 mm`). `D1` aims `45°` down & center (`34.8 mm`); `D2` aims `~28.5°` down & out (`40.0 mm`, `+Y` tongue notch kept 100% floor-sealed); `D3` uses a flush `Ø2.80 → Ø4.20 mm` `45°` front ambient port at `(13.80, +7.90)` (`27.6 mm`).

---

## 2. Bench Assembly & Dual Clamshell Folding Workflows

- **Recommended Wire (`30 AWG` Stranded FEP Teflon Multi-Color Kit):** Use `30 AWG` stranded FEP Teflon (~`0.56–0.65 mm` OD, high heat resistance, zero work-hardening) for BOTH fixed runs and either clamshell fold spine (reserve any solid-core `30 AWG` Kynar strictly for fixed non-flex jumpers).
- **Workflow A (`v3.13` `-Y` USB-C Spine):** Seat `U1` C6, `SW1`, and `BT1` in `v3.13_base` (or existing `v3.12_base`); press-fit `MK1` (`L/R→GND`) + `MK2` (`L/R→VDD`) into the full `360°` `Ø14.40 mm` Lid cup(s); lay Base & Lid side-by-side touching along **`-Y` USB-C** (`X = 22.2..24.0` notches aligned); dress the 5 FEP leads & `MK1↔MK2` jumpers cleanly **over** the `7.25 mm` rim (`Z = 6.75 mm` plane) across the `-Y` docks (Kapton or tiny dot of hot glue), solder, and fold `180°` shut.
- **Workflow B (`v3.13F` Flipped `+Y` Under-C6 Switch-Window Spine):**
  1. Press-fit `MK1/MK2` into `v3.13f_lid_*`, wire `MK1↔MK2` over the center septum (`Z = 6.75 mm`), and solder the 5 long (`~45–52 mm`) `30 AWG` FEP mic leads + `SW1` leads + `BT1` leads to the XIAO ESP32-C6 **completely outside the case on the bench** (easy pad access).
  2. Lay `v3.13f_base` (or existing `v3.12f_base`) and `v3.13f_lid_*` touching along their **`+Y` top wall**.
  3. Tuck the slack under-board wiring into the **`3.30 mm` under-C6 airgap**, seat the XIAO C6 **face-down/belly-down** onto its 4 corner piers, feed `SW1` leads to `SW1` and feed the 5 mic leads out through the **left `SW1` under-C6 drop-in window** (`X = 29.0..31.4 mm`) into the **`+Y` Base/Lid Ribbon Docks**.
  4. Anchor the `+Y` ribbon in both docks, dress leads cleanly over the `7.25 mm` rim, and fold the Lid `180°` closed around the `+Y` spine until the `-X/+X` snap tabs lock.

---

## 3. Bill of Materials (BOM)

| Ref | Component | Qty | Dimensions / Spec | Purpose / Sourcing |
|---|---|---|---|---|
| `U1` | **Seeed Studio XIAO ESP32-C6** | 1 | `20.96 × 17.78 × 4.50 mm` (`1.27 mm` PCB) | ESP-NOW / Wi-Fi MCU (`FW Rev v3.4.5`), USB-C charger, `D1` LP wake, `D5` switched mic rail |
| `BT1` | **3.7 V `LP502030` LiPo Pouch w/ PCM** | 1 | `250 mAh`, `4.76 × 19.92 × 30.75 mm` | Internal LiPo battery (Bay 1: `31.40 mm` `v3.13` / `32.60 mm` `v3.13F`) |
| `SW1` | **Tactile Push-Button Switch** | 1 | `6.05 × 6.05 × 5.11 mm` 4-pin | Paddle trigger (`1×`, `2×`, `3×`, `Hold` PTT) |
| `MK1` | **INMP441 I2S MEMS Mic (Left / Mouth)** | 1 | `Ø14.0 × ~2.3 mm` (`L/R → GND`, Ch L) | `-Y` `45°` corner snorkel aiming up toward mouth (`3.43 mm²`), `360°` pocket |
| `MK2` | **INMP441 I2S MEMS Mic (Right / Cancel)** | 0 / 1 | `Ø14.0 × ~2.3 mm` (`L/R → VDD`, Ch R) | Swappable A/B ref mic (`D1` Down-Ctr, `D2` Down-Out, `D3` Front), `360°` pocket |
| `R1/R2` | **Voltage Divider Resistors** *(optional)* | 2 | `220 kΩ + 220 kΩ` (`1/8W` or SMD flat) | `BAT+ → R1 → D0 → R2 → GND` (tucked below `Z = 6.0 mm`) |
| `W1–W14` | **`30 AWG` Stranded FEP Teflon Kit** | 9 / 14 | `~0.6 mm` OD multi-color stranded FEP | `4` Base leads + `5` spine bridge leads (+ `5` Lid jumpers on Dual) |
| `P1` | **`armoryclicker_v313_base.step`** | 0 / 1 | `66.90 × 38.60 × 8.80 mm` PETG | Standard **`-Y` USB-C Clamshell Spine** Base |
| `P2a–d` | **`armoryclicker_v313_lid_{single,d1_down_ctr,d2_down_out,d3_front}.step`** | 0–4 | `48.80 × 38.60 × 5.10 mm` PETG | Standard `-Y` Spine `360°`-Cup Lids: `Single`, `D1 (34.8mm)`, `D2 (40.0mm)`, `D3 (27.6mm)` |
| `F1` | **`armoryclicker_v313f_base.step`** | 0 / 1 | `66.90 × 38.60 × 8.80 mm` PETG | Flipped **`+Y` Under-C6 Switch-Window Spine** Base |
| `F2a–d` | **`armoryclicker_v313f_lid_{single,d1_down_ctr,d2_down_out,d3_front}.step`** | 0–4 | `48.80 × 38.60 × 5.10 mm` PETG | Flipped `+Y` Spine `360°`-Cup Lids: `Single`, `D1`, `D2`, `D3` (paddle `-1.0 mm`) |

---

## 4. Consolidated Electrical Netlist & Wire Cut Lengths (`DRC 16`)

*(Cut lengths below list **Standard `-Y` Spine (`v3.13`)** first; for **Flipped `+Y` Under-C6 (`v3.13F`)**, add `+10–12 mm` slack on the 5 `MIC_*` leads `[~45–52 mm total cut]` so the XIAO C6 can be soldered outside the Base, tucked into its `3.30 mm` airgap, and exited through the left `SW1` window into the `+Y` dock and over the `360°` cup rim.)*

| Net Name | From (Pin / Pad) | To (Pin / Pad) | Wire Type / Color | Path (`-Y` / `+Y` Spine) | Cut Length (`+5 mm`) | MCU GPIO / Role |
|---|---|---|---|---|---|---|
| `BAT+` | `BT1 (+ Red PCM)` | `U1 (BAT+ Underside)` | 30 AWG FEP Red | `23 mm` | **`33 mm`** | LiPo + 100 mA USB-C charge |
| `BAT-` | `BT1 (- Black PCM)` | `U1 (BAT- Underside)` | 30 AWG FEP Black | `23 mm` | **`33 mm`** | LiPo ground return |
| `BTN1_D1` | `U1 (D1 / GPIO1)` | `SW1 (Left Leg Pair)` | 30 AWG FEP Blue | `30 mm` | **`40 mm`** | LP-GPIO Wake (`LOW`) + `INPUT_PULLUP` |
| `GND_SW` | `U1 (GND)` | `SW1 (Right Leg Pair)` | 30 AWG FEP Slate | `28 mm` | **`38 mm`** | Switch ground return |
| `MIC_3V3` | `U1 (D5 / GPIO23)` → Spine Dock (`-Y` or `+Y`) | `MK1 (VDD)` | 30 AWG FEP Red | `30 mm` / `40 mm` | **`40 mm`** / **`50 mm`** | `PIN_MIC_PWR` (`40 mA` drive cap — cuts `0.80 mA/mic` standby leak to `0 µA` on single & dual-mic builds; backward-compatible with legacy `3V3`) |
| `MIC_GND` | `U1 (GND)` → Spine Dock (`-Y` or `+Y`) | `MK1 (GND + L/R)` | 30 AWG FEP Black | `33 mm` / `42 mm` | **`42 mm`** / **`52 mm`** | I2S GND + `MK1` Left channel (`L/R→GND`) |
| `MIC_SCK` | `U1 (D2 / GPIO2)` → Spine Dock | `MK1 (SCK)` | 30 AWG FEP Violet | `28 mm` / `38 mm` | **`38 mm`** / **`48 mm`** | I2S Bit Clock |
| `MIC_WS` | `U1 (D3 / GPIO21)` → Spine Dock | `MK1 (WS)` | 30 AWG FEP Green | `28 mm` / `38 mm` | **`38 mm`** / **`48 mm`** | I2S Word Select |
| `MIC_SD` | `U1 (D4 / GPIO22)` → Spine Dock | `MK1 (SD)` | 30 AWG FEP Amber | `27 mm` / `36 mm` | **`37 mm`** / **`46 mm`** | I2S Serial Data `16 kHz` |
| `MK2_BUS` *(Dual)* | `MK1 (VDD, GND, SCK, WS, SD)` | `MK2 (VDD+L/R, GND, SCK, WS, SD)` | 5× 30 AWG FEP | `16 mm` *(over septum)* | **`25 mm` × 5** | Parallel Right-channel I2S bus (`L/R→VDD`) |

---

## 5. Flash Studio Slicer Profile (`Flashforge Adventurer 5M Pro` — PETG)

- **Filament:** PETG — keep global XY elephant-foot compensation OFF (`0.60 mm` wing bevel, `1.90 mm × 45°` pod ramp, and `1.65 mm × 45°` Lid bed chamfers stay self-cleaning).
- **Layer Height:** `0.16 mm` (recommended for smooth `R = 3.00 / 2.60 mm` soap-bar rolls, `Ø2.80 → Ø4.20 mm` `D3` countersink, and sharp `0.40 mm` LED windows) or `0.20 mm` — **Supports: OFF (`0` overhangs, all 10 `.step` files rest flat at `Z = 0.00 mm`)**.
- **Line Width / Walls:** `0.40 mm` nozzle, **`3` wall loops**, `25%` Gyroid or Grid infill.

---

## 6. Gate 4, Gate 5 & Dual-Mic Stereo Lab Verification (`Rev v3.13` / `v3.4.5`)

- **Gate 4 OpenCASCADE Verification (`verify_cad_kernel.py` — Passing w/ `D5 / GPIO23` Netlist):** Zero-overhang `DRC 29`, watertight STEP-roundtrip tessellation across all 10 `v3.13` / `v3.13F` parts, `0.132000 mm³` (`v3.13`) & `0.072000 mm³` (`v3.13F`) mated interference (`< 1.5 mm³`), chiral parity (`75.0%` `v3.13` / `83.3%` `v3.13F`, `DRC 34`), `Check 8g-snap`, `Check 8f` keep-outs, zero wire collisions (`DRC 27` `MIC_PWR_D5` + over-rim `Z = 6.75 mm`), unbroken `360°` cup wall & zero `Ø14.30 mm` interior intrusion, and `DRC 22` spec check.
- **Firmware `Rev v3.4.5` & OptiPlex Dual-Mic A/B Lab:** [`mic_i2s.h`](PlatformIO/include/mic_i2s.h) (`I2S_SLOT_MODE_STEREO` `16 kHz / 16-bit`, `/api/mic/stereo-level`, `/api/mic/record?sec=N&ch=2`), [`dual_mic_dsp.py`](../../server/armory_cam/dual_mic_dsp.py) (voice-gated NLMS + coherence metrics), [`analyze_dual_mic_ab.py`](../../scripts/analyze_dual_mic_ab.py), and live `#clicker` **Dual-Mic A/B Acoustic Lab** UI (`126/126` unit tests + live Playwright check passing).
- **Exact `MK1 → MK2 → XIAO ESP32-C6` Pin-to-Pin Vector Wiring Diagram (Workspace SVG, `D5 / GPIO23` Switched Power):** [`armoryclicker_mk1_mk2_c6_wiring.svg`](armoryclicker_mk1_mk2_c6_wiring.svg) ([Artifact SVG](file:///C:/Users/davef/.gemini/antigravity/brain/073456a5-b87d-4645-b08e-5702af201feb/armoryclicker_v313_mk1_mk2_c6_wiring.svg) | [2× PNG](file:///C:/Users/davef/.gemini/antigravity/brain/073456a5-b87d-4645-b08e-5702af201feb/armoryclicker_v313_mk1_mk2_c6_wiring.png))
- **KiCad-Level Full Electrical Schematic (`v3.13 / v3.13F`, `D2` Dual-Mic, FW `Rev v3.4.5`):** [`armoryclicker_v313_d2_schematic.svg`](armoryclicker_v313_d2_schematic.svg) · [`armoryclicker_v313_d2_schematic.kicad_sch`](armoryclicker_v313_d2_schematic.kicad_sch) · [`generate_kicad_schematic.py`](scripts/generate_kicad_schematic.py)
- **Interactive Side-Pane Pan-and-Zoom Inspector (`DRC 43`, `12×` Vector Zoom, 7 Views):** [`armoryclicker_v313_inspector.html`](file:///C:/Users/davef/.gemini/antigravity/brain/073456a5-b87d-4645-b08e-5702af201feb/armoryclicker_v313_inspector.html)
- **Gate 5 3D BRep Verification Renders:** [`D1 Down & Center`](file:///C:/Users/davef/.gemini/antigravity/brain/073456a5-b87d-4645-b08e-5702af201feb/armoryclicker_v313_dual_verification.png) | [`D2 Down & Out`](file:///C:/Users/davef/.gemini/antigravity/brain/073456a5-b87d-4645-b08e-5702af201feb/armoryclicker_v313_d2_verification.png) | [`D3 Front Ambient`](file:///C:/Users/davef/.gemini/antigravity/brain/073456a5-b87d-4645-b08e-5702af201feb/armoryclicker_v313_d3_verification.png) | [`v3.13F Flipped +Y Spine`](file:///C:/Users/davef/.gemini/antigravity/brain/073456a5-b87d-4645-b08e-5702af201feb/armoryclicker_v313f_d2_verification.png) | [`Single-Mic`](file:///C:/Users/davef/.gemini/antigravity/brain/073456a5-b87d-4645-b08e-5702af201feb/armoryclicker_v313_single_verification.png) | [`Internal Mechanics`](file:///C:/Users/davef/.gemini/antigravity/brain/073456a5-b87d-4645-b08e-5702af201feb/armoryclicker_v313_internal_mechanics.png)
