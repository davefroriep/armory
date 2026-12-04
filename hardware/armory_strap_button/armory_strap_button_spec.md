# ArmoryClicker Polar Soap-Bar Pod Family — Master Engineering Spec (`Rev v3.12` & `v3.12F` — Dual-Mic A/B Lids, `-Y` / `+Y` Clamshell Spines, Stereo FW `Rev v3.4.1`)

> **Audio, Firmware (`Rev v3.4.1`), Server DSP & Benchmark Ledger:** See [ARMORY_CLICKER_MASTER_REFERENCE.md](../../docs/ARMORY_CLICKER_MASTER_REFERENCE.md) and [`dual_mic_dsp.py`](../../server/armory_cam/dual_mic_dsp.py) for the radio stack, NLMS adaptive noise cancellation DSP, and settled benchmarks.

## Executive Summary

**ArmoryClicker (`Rev v3.12` & Flipped `Rev v3.12F`)** refines the Polar chest-strap pod (`66.90 × 38.60 × 10.70 mm` wing-to-wing) with **zero extra board-to-board connectors**, flush comfort-contoured strap wings, **3 swappable Dual-Mic Acoustic A/B Lids (`D1 / D2 / D3`)** + Single-Mic Lid on **two selectable Clamshell Book-Spine wiring families**:
1. **Flush, Nub-Free Straight-Taper Strap Wings (`66.90 mm` overall span):** Eliminates protruding watch-lug nubs (`WING_EXT = 9.05 mm` flush with `BAR_OUTER_X`), rounds outer corners (`R = 3.00 mm`), replaces the two-knee S-curve with **one unbroken `10.2°` straight taper** from `4.70 mm` at pod tangent to `1.90 mm` at outer tip (`2.44 mm` at the inner crossbar corner, `2.17 mm` at center), and keeps the seamless `32.60 × 6.05 mm` Polar H10 buckle slot and **`1.90 mm × 45° + R = 1.20 mm`** under-case chest strap-entry ramp.
2. **Two Clamshell Book-Spine Families (Both Drop-In Wired Outside the Case, Folded `180°` Cleanly):**
   - **Standard `-Y` USB-C Spine (`v3.12`):** Base & Lid open flat along the `-Y` (`Y = -19.30 mm`) USB-C wall via matched `-Y` Ribbon Docks (`X = 20.20..26.00 mm, Y = -16.60..-15.10 mm`) and alignment index notches (`X = 22.20..24.00 mm`).
   - **Alternate Flipped `+Y` Under-C6 Switch-Window Spine (`v3.12F`):** Moves the Ribbon Dock & `6.0 mm` flat fold saddle onto the **`+Y` edge** (`X = 25.20..30.80 mm, Y = +14.50..+16.00 mm`) directly behind the left `SW1` under-C6 drop-in window (`X = 29.00..31.40 mm`). Lets you solder long `30 AWG` FEP leads to the XIAO ESP32-C6 on the bench, drop the C6 face-down with leads tucked inside its **`3.30 mm` airgap**, feed the 5 mic wires out the left `SW1` window into the `+Y` dock, and fold across `+Y` into `MK1/MK2` (button paddle shifted `-1.00 mm` to `Y = +14.00 mm`; plunger stays at `(35.21, +8.96)`).
3. **3 Swappable Dual-Mic Stereo A/B Lids (`D1 / D2 / D3`) + Stereo Capture (`Rev v3.4.1`):** Alongside Single-Mic (`MK1` `-Y` `45°` mouth snorkel, `Ø14.40 mm` friction cup), three A/B test lids add `MK2` (`L/R → VDD`, Right channel) across a **`1.40 mm` acoustic septum**:
   - **`D1` (`v3.12D` / `v3.12F1`) Down & Center:** `MK2` `45°` corner snorkel at `(-X, +Y)`, **`34.8 mm`** port baseline.
   - **`D2` (`v3.12D2` / `v3.12F2`) Down & Out:** `MK2` `~28.5°` outboard tunnel exiting `+Y` wall at `(20.0, +19.3)`, **`40.0 mm`** max baseline (tongue notch + cleared groove keep tunnel floor 100% sealed).
   - **`D3` (`v3.12D3` / `v3.12F3`) Front Ambient:** `MK2` `Ø2.80 → Ø4.20 mm` `45°` countersunk front face port at `(13.8, +7.9)`, **`27.6 mm`** baseline, zero shirt rustle.
   - **OptiPlex Stereo Acoustic Lab:** Firmware `Rev v3.4.1` adds `GET /api/mic/stereo-level` & `GET /api/mic/record?sec=N&ch=2` (`16 kHz / 16-bit` stereo WAV, `L = MK1 Mouth`, `R = MK2 Cancel`); the `#clicker` dashboard **Dual-Mic A/B Acoustic Lab** card + `scripts/analyze_dual_mic_ab.py` run voice-gated NLMS adaptive cancellation and play back `Mouth (L)`, `Cancel (R)`, and `NLMS Cleaned` side-by-side.

---

## 1. Mechanical Envelope, Wing Profile & Spine Geometry (`Method 2`, `DRC 8, 10, 13, 14, 22, 29, 30, 34`)

- **Pod Footprint & Mated Height:** `48.80 mm (L) × 38.60 mm (W) × 10.70 mm (H)` (`66.90 mm` overall strap-wing span; `h_shelf = 5.60 mm`, `lid_ceil_z = 8.95 mm`, `ROOF_T = 1.75 mm`, `+0.75 mm` C6 ceiling pocket `Y = -14.80..-1.60`).
- **Flush Straight-Taper Strap Wings (`66.90 mm` span):** `WING_EXT = 9.05 mm` flush with `BAR_OUTER_X = -9.05 mm`, `R = 3.00 mm` outer corners, `R = 0.80 mm` inner slot corners (`32.60 × 6.05 mm` loop), one unbroken `10.2°` straight taper from `4.70 mm` at pod tangent (`X = 6.50 mm`) to `1.90 mm` at outer tip (`2.44 mm` inner crossbar corner, `R = 0.75 mm` top fillet, `0.60 mm × 45°` + `R = 0.35 mm` Z=0 roll), and `1.90 mm × 45° + R = 1.20 mm` under-case strap-entry ramp (`|Y| <= 9.50 mm` easing to `Y = ±13.60 mm`).
- **Standard `-Y` USB-C Clamshell Dock (`v3.12` Base & Lids):**
  - Base dock `X = 20.20..26.00 mm, Y = -16.60..-15.10 mm, Z = 5.20..6.20 mm` (`3.70 mm` channel beside `31.40 mm` LiPo bay) + mirrored Lid dock (`Z = 7.95..8.95 mm`, `1.75 mm` mated vertical clearance) + `1.80 × 0.55 mm` alignment notches at `X = 22.20..24.00, Y = -16.60`. Mated interference = **`0.132000 mm³`**.
- **Flipped `+Y` Under-C6 Switch-Window Clamshell Dock (`v3.12F` Base & Lids):**
  - Removes the `-Y` dock (giving full `32.60 mm` LiPo bay length) and places Base dock (`Z = 5.20..6.20 mm`, `3.60 mm` clear) + Lid dock (`Z = 7.95..8.95 mm`, `1.75 mm` clear) at **`X = 25.20..30.80 mm, Y = +14.50..+16.00 mm`**, directly aligned behind the left `SW1` under-C6 drop-in window (`X = 29.00..31.40 mm`).
  - A **`6.00 mm` flat wire fold saddle** (`X = 25.00..31.00 mm`, down to `Z = 6.20 mm` flush with the Base dock cheeks, leaving `2.75 mm` vertical clearance under the Lid roof) crosses the `+Y` registration tongue (`+Y` carries zero snap tabs).
  - Lid button paddle shifts `-1.00 mm` on `+Y` (`paddle_y1 = +14.00`, `btn_cy = +6.40`; plunger stalk remains centered on `SW1` at `(35.21, +8.96)`), preserving a 100% rigid Lid roof along `Y = +14.60..+16.00 mm` above the `+Y` dock. Mated interference = **`0.072000 mm³`**.
- **Mic Cups (`Ø14.40 mm` Friction Fit, `seal_z0 = 8.20 mm`) & Acoustic A/B Tunnels:**
  - **Single (`lid_single`):** `MK1` at `(13.80, -7.30)` with `3.20 × 1.45 mm` (`3.43 mm²`) `45°` corner snorkel at `(-X, -Y)`.
  - **Dual A/B (`D1 / D2 / D3`):** Symmetric `MK1` at `(13.80, -7.90)` and `MK2` at `(13.80, +7.90)` (`15.80 mm` center-to-center, `1.40 mm` septum, `3.8 mm` center `+X` slot `X = 14.20..18.00, Y = -1.20..+1.20` for `MK1↔MK2` jumpers). `D1` aims `45°` down & center (`34.8 mm`); `D2` aims `~28.5°` down & out (`40.0 mm`, `+Y` tongue notch kept 100% floor-sealed); `D3` uses a flush `Ø2.80 → Ø4.20 mm` `45°` front ambient port at `(13.80, +7.90)` (`27.6 mm`).

---

## 2. Bench Assembly & Dual Clamshell Folding Workflows

- **Recommended Wire (`30 AWG` Stranded FEP Teflon Multi-Color Kit):** Use `30 AWG` stranded FEP Teflon (~`0.56–0.65 mm` OD, high heat resistance, zero work-hardening) for BOTH fixed runs and either clamshell fold spine (reserve any solid-core `30 AWG` Kynar strictly for fixed non-flex jumpers).
- **Workflow A (`v3.12` `-Y` USB-C Spine):** Seat `U1` C6, `SW1`, and `BT1` in `v3.12_base`; press-fit `MK1` (`L/R→GND`) + `MK2` (`L/R→VDD`) into the tight `Ø14.40 mm` Lid cup(s); lay Base & Lid side-by-side touching along **`-Y` USB-C** (`X = 22.2..24.0` notches aligned); anchor the 5 FEP wires across the `-Y` docks (Kapton or tiny dot of hot glue), solder `MK1↔MK2` + XIAO pins, and fold `180°` shut.
- **Workflow B (`v3.12F` Flipped `+Y` Under-C6 Switch-Window Spine):**
  1. Press-fit `MK1/MK2` into `v3.12f_lid_*`, wire `MK1↔MK2`, and solder the 5 long (`~45–52 mm`) `30 AWG` FEP mic leads + `SW1` leads + `BT1` leads to the XIAO ESP32-C6 **completely outside the case on the bench** (easy pad access).
  2. Lay `v3.12f_base` and `v3.12f_lid_*` touching along their **`+Y` top wall**.
  3. Tuck the slack under-board wiring into the **`3.30 mm` under-C6 airgap**, seat the XIAO C6 **face-down/belly-down** onto its 4 corner piers, feed `SW1` leads to `SW1` and feed the 5 mic leads out through the **left `SW1` under-C6 drop-in window** (`X = 29.0..31.4 mm`) into the **`+Y` Base/Lid Ribbon Docks**.
  4. Anchor the `+Y` ribbon in both docks and fold the Lid `180°` closed around the `+Y` spine until the `-X/+X` snap tabs lock.

---

## 3. Bill of Materials (BOM)

| Ref | Component | Qty | Dimensions / Spec | Purpose / Sourcing |
|---|---|---|---|---|
| `U1` | **Seeed Studio XIAO ESP32-C6** | 1 | `20.96 × 17.78 × 4.50 mm` (`1.27 mm` PCB) | ESP-NOW / Wi-Fi MCU (`FW Rev v3.4.1`), USB-C charger, `D1` LP wake |
| `BT1` | **3.7 V `LP502030` LiPo Pouch w/ PCM** | 1 | `250 mAh`, `4.76 × 19.92 × 30.75 mm` | Internal LiPo battery (Bay 1: `31.40 mm` `v3.12` / `32.60 mm` `v3.12F`) |
| `SW1` | **Tactile Push-Button Switch** | 1 | `6.05 × 6.05 × 5.11 mm` 4-pin | Paddle trigger (`1×`, `2×`, `3×`, `Hold` PTT) |
| `MK1` | **INMP441 I2S MEMS Mic (Left / Mouth)** | 1 | `Ø14.0 × ~2.3 mm` (`L/R → GND`, Ch L) | `-Y` `45°` corner snorkel aiming up toward mouth (`3.43 mm²`) |
| `MK2` | **INMP441 I2S MEMS Mic (Right / Cancel)** | 0 / 1 | `Ø14.0 × ~2.3 mm` (`L/R → VDD`, Ch R) | Swappable A/B ref mic (`D1` Down-Ctr, `D2` Down-Out, `D3` Front) |
| `R1/R2` | **Voltage Divider Resistors** *(optional)* | 2 | `100 kΩ + 100 kΩ` (`1/8W` or SMD flat) | `BAT+ → R1 → D0 → R2 → GND` (tucked below `Z = 6.0 mm`) |
| `W1–W14` | **`30 AWG` Stranded FEP Teflon Kit** | 9 / 14 | `~0.6 mm` OD multi-color stranded FEP | `4` Base leads + `5` spine bridge leads (+ `5` Lid jumpers on Dual) |
| `P1` | **`armoryclicker_v312_base.step`** | 0 / 1 | `66.90 × 38.60 × 8.80 mm` PETG | Standard **`-Y` USB-C Clamshell Spine** Base |
| `P2a–d` | **`armoryclicker_v312_lid_{single,d1_down_ctr,d2_down_out,d3_front}.step`** | 0–4 | `48.80 × 38.60 × 5.10 mm` PETG | Standard `-Y` Spine Lids: `Single`, `D1 (34.8mm)`, `D2 (40.0mm)`, `D3 (27.6mm)` |
| `F1` | **`armoryclicker_v312f_base.step`** | 0 / 1 | `66.90 × 38.60 × 8.80 mm` PETG | Flipped **`+Y` Under-C6 Switch-Window Spine** Base |
| `F2a–d` | **`armoryclicker_v312f_lid_{single,d1_down_ctr,d2_down_out,d3_front}.step`** | 0–4 | `48.80 × 38.60 × 5.10 mm` PETG | Flipped `+Y` Spine Lids: `Single`, `D1`, `D2`, `D3` (paddle `-1.0 mm`) |

---

## 4. Consolidated Electrical Netlist & Wire Cut Lengths (`DRC 16`)

*(Cut lengths below list **Standard `-Y` Spine (`v3.12`)** first; for **Flipped `+Y` Under-C6 (`v3.12F`)**, add `+10–12 mm` slack on the 5 `MIC_*` leads `[~45–52 mm total cut]` so the XIAO C6 can be soldered outside the Base, tucked into its `3.30 mm` airgap, and exited through the left `SW1` window into the `+Y` dock.)*

| Net Name | From (Pin / Pad) | To (Pin / Pad) | Wire Type / Color | Path (`-Y` / `+Y` Spine) | Cut Length (`+5 mm`) | MCU GPIO / Role |
|---|---|---|---|---|---|---|
| `BAT+` | `BT1 (+ Red PCM)` | `U1 (BAT+ Underside)` | 30 AWG FEP Red | `23 mm` | **`33 mm`** | LiPo + 100 mA USB-C charge |
| `BAT-` | `BT1 (- Black PCM)` | `U1 (BAT- Underside)` | 30 AWG FEP Black | `23 mm` | **`33 mm`** | LiPo ground return |
| `BTN1_D1` | `U1 (D1 / GPIO1)` | `SW1 (Left Leg Pair)` | 30 AWG FEP Blue | `30 mm` | **`40 mm`** | LP-GPIO Wake (`LOW`) + `INPUT_PULLUP` |
| `GND_SW` | `U1 (GND)` | `SW1 (Right Leg Pair)` | 30 AWG FEP Slate | `28 mm` | **`38 mm`** | Switch ground return |
| `MIC_3V3` | `U1 (3V3)` → Spine Dock (`-Y` or `+Y`) | `MK1 (VDD)` | 30 AWG FEP Red | `30 mm` / `40 mm` | **`40 mm`** / **`50 mm`** | Regulated 3.3 V I2S supply |
| `MIC_GND` | `U1 (GND)` → Spine Dock (`-Y` or `+Y`) | `MK1 (GND + L/R)` | 30 AWG FEP Black | `33 mm` / `42 mm` | **`42 mm`** / **`52 mm`** | I2S GND + `MK1` Left channel (`L/R→GND`) |
| `MIC_SCK` | `U1 (D2 / GPIO2)` → Spine Dock | `MK1 (SCK)` | 30 AWG FEP Violet | `28 mm` / `38 mm` | **`38 mm`** / **`48 mm`** | I2S Bit Clock |
| `MIC_WS` | `U1 (D3 / GPIO21)` → Spine Dock | `MK1 (WS)` | 30 AWG FEP Green | `28 mm` / `38 mm` | **`38 mm`** / **`48 mm`** | I2S Word Select |
| `MIC_SD` | `U1 (D4 / GPIO22)` → Spine Dock | `MK1 (SD)` | 30 AWG FEP Amber | `27 mm` / `36 mm` | **`37 mm`** / **`46 mm`** | I2S Serial Data `16 kHz` |
| `MK2_BUS` *(Dual)* | `MK1 (VDD, GND, SCK, WS, SD)` | `MK2 (VDD+L/R, GND, SCK, WS, SD)` | 5× 30 AWG FEP | `16 mm` *(via center slot)* | **`25 mm` × 5** | Parallel Right-channel I2S bus (`L/R→VDD`) |

---

## 5. Flash Studio Slicer Profile (`Flashforge Adventurer 5M Pro` — PETG)

- **Filament:** PETG — keep global XY elephant-foot compensation OFF (`0.60 mm` wing bevel, `1.90 mm × 45°` pod ramp, and `1.65 mm × 45°` Lid bed chamfers stay self-cleaning).
- **Layer Height:** `0.16 mm` (recommended for smooth `R = 3.00 / 2.60 mm` soap-bar rolls, `Ø2.80 → Ø4.20 mm` `D3` countersink, and sharp `0.40 mm` LED windows) or `0.20 mm` — **Supports: OFF (`0` overhangs, all 10 `.step` files rest flat at `Z = 0.00 mm`)**.
- **Line Width / Walls:** `0.40 mm` nozzle, **`3` wall loops**, `25%` Gyroid or Grid infill.

---

## 6. Gate 4, Gate 5 & Dual-Mic Stereo Lab Verification (`Rev v3.4.1`)

- **Gate 4 OpenCASCADE Verification (`verify_cad_kernel.py`):** Zero-overhang `DRC 29`, watertight STEP-roundtrip tessellation, `0.132 mm³` (`v3.12`) & `0.072 mm³` (`v3.12F`) mated interference (`< 1.5 mm³`), chiral parity (`DRC 34`), `Check 8g-snap`, `Check 8f` keep-outs, zero wire collisions (`DRC 27`), and `DRC 22` spec check.
- **Firmware `Rev v3.4.1` & OptiPlex Dual-Mic A/B Lab:** [`mic_i2s.h`](PlatformIO/include/mic_i2s.h) (`I2S_SLOT_MODE_STEREO` `16 kHz / 16-bit`, `/api/mic/stereo-level`, `/api/mic/record?sec=N&ch=2`), [`dual_mic_dsp.py`](../../server/armory_cam/dual_mic_dsp.py) (voice-gated NLMS + coherence metrics), [`analyze_dual_mic_ab.py`](../../scripts/analyze_dual_mic_ab.py), and live `#clicker` **Dual-Mic A/B Acoustic Lab** UI (`126/126` unit tests + live Playwright check passing).
- **Interactive Side-Pane Pan-and-Zoom Inspector (`DRC 43`, `12×` Vector Zoom, 6 Views):** [`armoryclicker_v312_inspector.html`](file:///C:/Users/davef/.gemini/antigravity/brain/d72da35d-77a1-49a9-9b4d-07c4404b7148/armoryclicker_v312_inspector.html)
- **Clamshell Bench-Wiring Blueprint (`DRC 42`):** [`armoryclicker_v312_wiring_blueprint.png`](file:///C:/Users/davef/.gemini/antigravity/brain/d72da35d-77a1-49a9-9b4d-07c4404b7148/armoryclicker_v312_wiring_blueprint.png) ([SVG](file:///C:/Users/davef/.gemini/antigravity/brain/d72da35d-77a1-49a9-9b4d-07c4404b7148/armoryclicker_v312_wiring_blueprint.svg))
- **Gate 5 3D BRep Verification Renders:** [`D1 Down & Center`](file:///C:/Users/davef/.gemini/antigravity/brain/d72da35d-77a1-49a9-9b4d-07c4404b7148/armoryclicker_v312_dual_verification.png) | [`D2 Down & Out`](file:///C:/Users/davef/.gemini/antigravity/brain/d72da35d-77a1-49a9-9b4d-07c4404b7148/armoryclicker_v312_d2_verification.png) | [`D3 Front Ambient`](file:///C:/Users/davef/.gemini/antigravity/brain/d72da35d-77a1-49a9-9b4d-07c4404b7148/armoryclicker_v312_d3_verification.png) | [`v3.12F Flipped +Y Spine`](file:///C:/Users/davef/.gemini/antigravity/brain/d72da35d-77a1-49a9-9b4d-07c4404b7148/armoryclicker_v312f_d2_verification.png) | [`Single-Mic`](file:///C:/Users/davef/.gemini/antigravity/brain/d72da35d-77a1-49a9-9b4d-07c4404b7148/armoryclicker_v312_single_verification.png) | [`Internal Mechanics`](file:///C:/Users/davef/.gemini/antigravity/brain/d72da35d-77a1-49a9-9b4d-07c4404b7148/armoryclicker_v312_internal_mechanics.png)
