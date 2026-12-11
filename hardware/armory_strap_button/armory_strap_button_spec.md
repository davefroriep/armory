# ArmoryClicker Polar Soap-Bar Pod — Master Engineering Spec (`Rev v3.13` — `-Y` USB-C Clamshell Spine, `D2` Dual-Mic & Single-Mic, FW `Rev v3.4.7`)

> **Audio, Firmware (`Rev v3.4.7`), Server DSP & Benchmark Ledger:** See [ARMORY_CLICKER_MASTER_REFERENCE.md](../../docs/ARMORY_CLICKER_MASTER_REFERENCE.md) and [`dual_mic_dsp.py`](../../server/armory_cam/dual_mic_dsp.py) for the radio stack, NLMS adaptive noise cancellation DSP, and settled benchmarks.

## Executive Summary

**ArmoryClicker (`Rev v3.13`)** is Dave Froriep's Polar chest-strap Wi-Fi/ESP-NOW button & push-to-talk lavalier microphone pod (`66.90 × 38.60 × 10.70 mm` wing-to-wing) built around a **zero-connector `-Y` USB-C Clamshell Book-Spine** with flush comfort-contoured strap wings, **full 360° unbroken mic retaining pockets (`+0.25 mm` taller walls, `0.95 mm` rim above seal ring)**, and **two supported Lid builds** sharing one Base (`armoryclicker_v313_base.step`):
1. **Flush, Nub-Free Straight-Taper Strap Wings (`66.90 mm` overall span):** Eliminates protruding watch-lug nubs (`WING_EXT = 9.05 mm` flush with `BAR_OUTER_X`), rounds outer corners (`R = 3.00 mm`), uses **one unbroken `10.2°` straight taper** from `4.70 mm` at pod tangent to `1.90 mm` at outer tip (`2.44 mm` at the inner crossbar corner, `R = 0.75 mm` top fillet, `0.60 mm × 45°` + `R = 0.35 mm` `Z=0` roll), and preserves the seamless `32.60 × 6.05 mm` Polar H10 buckle slot and **`1.90 mm × 45° + R = 1.20 mm`** under-case chest strap-entry ramp.
2. **Standard `-Y` USB-C Clamshell Book-Spine (Drop-In Wired Outside the Case, Folded `180°` Cleanly):** Base & Lid open flat along the `-Y` (`Y = -19.30 mm`) USB-C wall via matched `-Y` Ribbon Docks (`X = 20.20..26.00 mm, Y = -16.60..-15.10 mm`) and internal alignment index notches (`X = 22.20..24.00 mm`).
3. **Full `360°` Mic Pockets (`+0.25 mm` Taller Rim) — Two Active Lids (`D2 Down & Out` Dual-Mic & `Single-Mic`):**
   - **Single-Mic Lid (`armoryclicker_v313_lid_single.step`):** `MK1` (`L/R → GND`, Left channel) in a `-Y` `45°` mouth snorkel (`Ø14.40 mm` friction cup, `3.43 mm²` port).
   - **`D2 Down & Out` Dual-Mic Lid (`armoryclicker_v313_lid_d2_down_out.step`):** Symmetric `MK1` (`L/R → GND`, Left/Mouth) + `MK2` (`L/R → VDD`, Right/Cancel) separated by a **`1.40 mm` full figure-8 acoustic septum**, with `MK2` exiting via a **`~28.5°` outboard tunnel** through the `+Y` wall at `(20.00, +19.30)` for a **`40.0 mm` port-to-port baseline** (tongue notch + cleared groove keep the tunnel floor 100% sealed).
   - **OptiPlex Stereo Acoustic Lab:** Firmware `Rev v3.4.6` supports `GET /api/mic/stereo-level` & `GET /api/mic/record?sec=N&ch=2` (`16 kHz / 16-bit` stereo WAV, `L = MK1 Mouth`, `R = MK2 Cancel`); the `#clicker` dashboard **Dual-Mic A/B Acoustic Lab** card + [`analyze_dual_mic_ab.py`](../../scripts/analyze_dual_mic_ab.py) run voice-gated NLMS adaptive cancellation and play back `Mouth (L)`, `Cancel (R)`, and `NLMS Cleaned` side-by-side.

---

## 1. Mechanical Envelope, Wing Profile & `-Y` Spine Geometry (`Method 2`, `DRC 8, 10, 13, 14, 22, 29, 30, 34`)

- **Pod Footprint & Mated Height:** `48.80 mm (L) × 38.60 mm (W) × 10.70 mm (H)` (`66.90 mm` overall strap-wing span; `h_shelf = 5.60 mm`, `lid_ceil_z = 8.95 mm`, `ROOF_T = 1.75 mm`, `+0.75 mm` C6 ceiling pocket `Y = -14.80..-1.60`).
- **Flush Straight-Taper Strap Wings (`66.90 mm` span):** `WING_EXT = 9.05 mm` flush with `BAR_OUTER_X = -9.05 mm`, `R = 3.00 mm` outer corners, `R = 0.80 mm` inner slot corners (`32.60 × 6.05 mm` loop), one unbroken `10.2°` straight taper from `4.70 mm` at pod tangent (`X = 6.50 mm`) to `1.90 mm` at outer tip (`2.44 mm` inner crossbar corner, `R = 0.75 mm` top fillet, `0.60 mm × 45°` + `R = 0.35 mm` `Z=0` roll), and `1.90 mm × 45° + R = 1.20 mm` under-case strap-entry ramp (`|Y| <= 9.50 mm` easing to `Y = ±13.60 mm`).
- **`-Y` USB-C Clamshell Dock:** Base dock `X = 20.20..25.00 mm, Y = -16.60..-15.40 mm, Z = 5.20..6.20 mm` (`3.80 mm` channel beside `31.40 mm` LiPo bay) + mirrored Lid dock (`X = 20.20..26.00 mm, Y = -16.40..-15.10 mm, Z = 7.95..8.95 mm`, `1.75 mm` mated vertical clearance) + `1.80 × 0.55 mm` internal alignment notches at `X = 22.20..24.00, Y = -16.60`.
- **Full `360°` Mic Cups (`Ø14.40 mm` Friction Fit, `cup_z0 = 7.25 mm`, `seal_z0 = 8.20 mm`):**
  - **Unbroken `360°` Retaining Ring + `+0.25 mm` Taller Rim:** Every `MK1` and `MK2` cup forms a continuous `360°` wall (`1.70 mm` tall below `lid_ceil_z = 8.95 mm`, **`0.95 mm` rim above `seal_z0 = 8.20 mm`**, leaving **`1.29 mm`** clear above the `5.96 mm` LiPo and `1.05 mm` above `6.20 mm` Base internals). `30 AWG` leads and `MK1↔MK2` jumpers dress cleanly **over** the cup rim (`Z = 6.75 mm`).
  - **Single-Mic (`lid_single`):** `MK1` at `(13.80, -7.30)` with `3.20 × 1.45 mm` (`3.43 mm²`) `45°` corner snorkel at `(-X, -Y)`.
  - **`D2 Down & Out` (`lid_d2_down_out`):** Symmetric `MK1` at `(13.80, -7.90)` (`45°` mouth snorkel) and `MK2` at `(13.80, +7.90)` (`~28.5°` outboard tunnel exiting `+Y` wall at `(20.00, +19.30)` -> **`40.0 mm`** port-to-port baseline; `15.80 mm` center-to-center across the `1.40 mm` figure-8 septum; `+Y` tongue notch `X = 15.20..22.40` keeps tunnel floor 100% sealed).
- **Base Internals & Light/Reset Access:** Inverted `belly_down=True` XIAO ESP32-C6 on `3.30 mm` corner piers (`USB-C` flush in `-Y` stadium cutout), shared-wall `SW1` cradle (`(35.21, +8.96)`) with dual `2.40 mm` under-C6 drop-in wire slots, `DIV1` middle-2/3 wire saddle (`Z = 5.20`) + `+Y` battery corridor (`Y = +12..+16`), recessed `0.40 mm` translucent floor LED windows beneath `CHG1`/`D4`, and `Ø1.80 mm` countersunk `RST` pinhole (`K1`).

---

## 2. Bench Assembly (`-Y` USB-C Clamshell Fold Workflow)

- **Recommended Wire (`30 AWG` Stranded FEP Teflon Multi-Color Kit):** Use `30 AWG` stranded FEP Teflon (`~0.56–0.65 mm` OD, high heat resistance, zero work-hardening) for both fixed Base runs and the `-Y` clamshell fold spine.
- **Assembly Sequence:**
  1. Seat `BT1` (`LP502030` LiPo, `+Y` Kapton PCM top), `U1` (XIAO ESP32-C6 belly-down on corner piers), `R1/R2` (`2×220 kΩ` divider), and `SW1` in `armoryclicker_v313_base.step`. Route `BAT+` / `BAT-` through the `+Y` corridor and `BTN1_D1` / `GND_SW` to `SW1`.
  2. Press-fit `MK1` (`L/R → GND`, gold acoustic port DOWN into seal ring) — plus `MK2` (`L/R → VDD`) for `D2` — into the `360°` `Ø14.40 mm` Lid cup(s). On `D2`, dress the 5× `25 mm` `MK1↔MK2` jumpers cleanly over the `1.40 mm` center septum (`Z = 6.75 mm`).
  3. Lay Base and Lid side-by-side touching along **`-Y` USB-C** (`X = 22.20..24.00` alignment notches facing), dress the 5× `30 AWG` FEP spine leads (`D5/GPIO23, GND, D2, D3, D4`) across the `-Y` docks over the `7.25 mm` cup rim (`Z = 6.75 mm`), secure strain-relief in both `-Y` docks with Kapton (or tiny dot of hot glue), verify stereo levels over HTTP, and fold `180°` shut until the `-X/+X` snap tabs lock.

---

## 3. Bill of Materials (BOM)

| Ref | Component | Qty | Dimensions / Spec | Purpose / Sourcing |
|---|---|---|---|---|
| `U1` | **Seeed Studio XIAO ESP32-C6** | 1 | `20.96 × 17.78 × 4.50 mm` (`1.27 mm` PCB) | ESP-NOW / Wi-Fi MCU (`FW Rev v3.4.7`), USB-C charger, `D1` LP wake, `D5` switched mic rail |
| `BT1` | **3.7 V `LP502030` LiPo Pouch w/ PCM** | 1 | `250 mAh`, `4.76 × 19.92 × 30.75 mm` | Internal LiPo battery (`31.40 mm` Bay 1) |
| `SW1` | **Tactile Push-Button Switch** | 1 | `6.05 × 6.05 × 5.11 mm` 4-pin | Paddle trigger (`1×`, `2×`, `3×`, `Hold` PTT) |
| `MK1` | **INMP441 I2S MEMS Mic (Left / Mouth)** | 1 | `Ø14.0 × ~2.3 mm` (`L/R → GND`, Ch L) | `-Y` `45°` corner snorkel aiming up toward mouth (`3.43 mm²`), `360°` pocket |
| `MK2` | **INMP441 I2S MEMS Mic (Right / Cancel)** | 0 / 1 | `Ø14.0 × ~2.3 mm` (`L/R → VDD`, Ch R) | `D2` `28.5°` outboard cancel mic (`40.0 mm` baseline), `360°` pocket |
| `R1/R2` | **Voltage Divider Resistors** *(optional)* | 2 | `220 kΩ + 220 kΩ` (`1/8W` or SMD flat) | `BAT+ → R1 → D0 → R2 → GND` (tucked below `Z = 6.0 mm`) |
| `W1–W14` | **`30 AWG` Stranded FEP Teflon Kit** | 9 / 14 | `~0.6 mm` OD multi-color stranded FEP | `4` Base leads + `5` `-Y` spine bridge leads (+ `5` Lid jumpers on `D2`) |
| `P1` | **`armoryclicker_v313_base.step`** | 1 | `66.90 × 38.60 × 8.80 mm` PETG | **`-Y` USB-C Clamshell Spine** Base |
| `P2a` | **`armoryclicker_v313_lid_d2_down_out.step`** | 0 / 1 | `48.80 × 38.60 × 5.10 mm` PETG | **`D2` Down & Out Dual-Mic Lid** (`40.0 mm` baseline, `360°` cups) |
| `P2b` | **`armoryclicker_v313_lid_single.step`** | 0 / 1 | `48.80 × 38.60 × 5.10 mm` PETG | **Single-Mic Lid** (`360°` cup, `-Y` `45°` snorkel) |

---

## 4. Consolidated Electrical Netlist & Wire Cut Lengths (`DRC 16`)

*(Maximum single-wire cut length = `42 mm` [`MIC_GND`], including `+5 mm` trim excess.)*

| Net Name | From (Pin / Pad) | To (Pin / Pad) | Wire Type / Color | Path (`-Y` Spine) | Cut Length (`+5 mm`) | MCU GPIO / Role |
|---|---|---|---|---|---|---|
| `BAT+` | `BT1 (+ Red PCM)` | `U1 (BAT+ Underside)` | 30 AWG FEP Red | `23 mm` | **`33 mm`** | LiPo + `100 mA` USB-C charge |
| `BAT-` | `BT1 (- Black PCM)` | `U1 (BAT- Underside)` | 30 AWG FEP Black | `23 mm` | **`33 mm`** | LiPo ground return |
| `BTN1_D1` | `U1 (D1 / GPIO1)` | `SW1 (Left Leg Pair)` | 30 AWG FEP Blue | `30 mm` | **`40 mm`** | LP-GPIO Wake (`LOW`) + `INPUT_PULLUP` |
| `GND_SW` | `U1 (GND)` | `SW1 (Right Leg Pair)` | 30 AWG FEP Slate | `28 mm` | **`38 mm`** | Switch ground return |
| `MIC_3V3` | `U1 (D5 / GPIO23)` → `-Y` Dock | `MK1 (VDD)` | 30 AWG FEP Red | `30 mm` | **`40 mm`** | `PIN_MIC_PWR` (`40 mA` drive cap — cuts `0.80 mA/mic` standby leak to `0 µA`) |
| `MIC_GND` | `U1 (GND)` → `-Y` Dock | `MK1 (GND + L/R)` | 30 AWG FEP Black | `33 mm` | **`42 mm`** | I2S GND + `MK1` Left channel (`L/R → GND`) |
| `MIC_SCK` | `U1 (D2 / GPIO2)` → `-Y` Dock | `MK1 (SCK)` | 30 AWG FEP Violet | `28 mm` | **`38 mm`** | I2S Bit Clock |
| `MIC_WS` | `U1 (D3 / GPIO21)` → `-Y` Dock | `MK1 (WS)` | 30 AWG FEP Green | `28 mm` | **`38 mm`** | I2S Word Select |
| `MIC_SD` | `U1 (D4 / GPIO22)` → `-Y` Dock | `MK1 (SD)` | 30 AWG FEP Amber | `27 mm` | **`37 mm`** | I2S Serial Data `16 kHz` |
| `MK2_BUS` *(D2)* | `MK1 (VDD, GND, SCK, WS, SD)` | `MK2 (VDD+L/R, GND, SCK, WS, SD)` | 5× 30 AWG FEP | `16 mm` *(over septum)* | **`25 mm` × 5** | Parallel Right-channel I2S bus (`L/R → VDD`) |

---

## 5. Flash Studio Slicer Profiles (`Flashforge Adventurer 5M Pro`)

All 3 `.step` files rest flat at `Z = 0.00 mm` with **zero overhangs** (Supports OFF; global XY elephant-foot compensation OFF — `0.60 mm` wing bevel, `1.90 mm × 45°` pod ramp, and `1.65 mm × 45°` Lid bed chamfers are built in).
- **Filament Preset:** `PETG - Anti-Stringing`
- **Process Preset:** `PETG - Normal 0.20mm` (or `PETG - Fine 0.12mm` for extra-smooth `R = 3.00 / 2.60 mm` soap-bar rolls and crisp `0.40 mm` LED windows)

---

## 6. Gate 4, Gate 5 & Visual Inspector Deliverables (`Rev v3.13` / `v3.4.7`)

- **Gate 4 OpenCASCADE Verification (`verify_cad_kernel.py` — Passing w/ `D5 / GPIO23` Netlist):** Zero-overhang `DRC 29`, watertight STEP-roundtrip tessellation across all 3 `v3.13` parts, `0.132000 mm³` mated interference (`< 1.5 mm³`), chiral parity (`75.0%`, `DRC 34`), `Check 8g-snap`, `Check 8f` keep-outs, zero wire collisions, unbroken `360°` cup wall & zero `Ø14.30 mm` interior intrusion, and `DRC 22` spec check.
- **Firmware `Rev v3.4.7` & OptiPlex Dual-Mic A/B Lab:** [`mic_i2s.h`](PlatformIO/include/mic_i2s.h) (`2.048 s` FreeRTOS ring buffer + `I2S_SLOT_MODE_STEREO` `16 kHz / 16-bit`, `/api/mic/stereo-level`, `/api/mic/record?sec=N&ch=2`), [`dual_mic_dsp.py`](../../server/armory_cam/dual_mic_dsp.py), [`analyze_dual_mic_ab.py`](../../scripts/analyze_dual_mic_ab.py), and live `#clicker` **Dual-Mic A/B Acoustic Lab** UI.
- **Realistic Installed Component BRep Vector Views (SVG):**
  - **D2 Base — Fully Installed Components:** [`armoryclicker_v313_base_installed.svg`](armoryclicker_v313_base_installed.svg)
  - **D2 Lid — Fully Installed Components:** [`armoryclicker_v313_d2_lid_installed.svg`](armoryclicker_v313_d2_lid_installed.svg)
- **Exact `MK1 → MK2 → XIAO ESP32-C6` Pin-to-Pin Vector Wiring Diagram (`D5 / GPIO23` Switched Power):** [`armoryclicker_mk1_mk2_c6_wiring.svg`](armoryclicker_mk1_mk2_c6_wiring.svg)
- **KiCad-Level Full Electrical Schematic (`v3.13`, `D2` Dual-Mic, FW `Rev v3.4.6`):** [`armoryclicker_v313_d2_schematic.svg`](armoryclicker_v313_d2_schematic.svg) · [`armoryclicker_v313_d2_schematic.kicad_sch`](armoryclicker_v313_d2_schematic.kicad_sch) · [`generate_kicad_schematic.py`](scripts/generate_kicad_schematic.py)
- **Interactive Side-Pane Pan-and-Zoom Inspector (`DRC 43`, `12×` Vector Zoom, 6 Views):** [`armoryclicker_v313_inspector.html`](file:///C:/Users/davef/.gemini/antigravity/brain/b68c5e17-a69b-4910-96ad-6b498629f262/armoryclicker_v313_inspector.html)
- **Gate 5 3D BRep Verification Renders:** [`D2 Down & Out`](file:///C:/Users/davef/.gemini/antigravity/brain/b68c5e17-a69b-4910-96ad-6b498629f262/armoryclicker_v313_d2_verification.png) | [`Single-Mic`](file:///C:/Users/davef/.gemini/antigravity/brain/b68c5e17-a69b-4910-96ad-6b498629f262/armoryclicker_v313_single_verification.png) | [`Internal Mechanics`](file:///C:/Users/davef/.gemini/antigravity/brain/b68c5e17-a69b-4910-96ad-6b498629f262/armoryclicker_v313_internal_mechanics.png)
