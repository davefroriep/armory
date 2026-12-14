# ArmoryClicker Polar Soap-Bar Pod — Master Engineering Spec (`Rev v4.0` — 2-Part Front-Housing-First Haptic Pod, `D2` Dual-Mic, FW `Rev v3.4.10`)

> **Audio, Firmware (`Rev v3.4.10`), Server DSP & Benchmark Ledger:** See [ARMORY_CLICKER_MASTER_REFERENCE.md](../../docs/ARMORY_CLICKER_MASTER_REFERENCE.md) and [`dual_mic_dsp.py`](../../server/armory_cam/dual_mic_dsp.py) for the radio stack, NLMS adaptive noise cancellation DSP, and settled benchmarks. *(Archived `vX` JLCPCB single-board concept lives in `hardware/armory_strap_button/sandbox_v4/`.)*

## Executive Summary

**ArmoryClicker (`Rev v4.0`)** upgrades Dave Froriep's Polar chest-strap Wi-Fi/ESP-NOW button & dual-mic PTT pod (`48.80 × 38.60 × 11.10 mm` body, `66.90 mm` wing-to-wing) by adding a **`10 × 3.4 mm` (`1034`) chest-coupled coin haptic motor** (`D10/GPIO18` via `2N2222A + 330 Ω + 1N4148`), **topside `0.40 mm` translucent LED windows**, a **1-piece `-Y` USB-C dock cutout**, and a **crisp `0.70 mm` split-bridge paddle** in a **2-part Front-Housing-First (`P1` + `P2`)** enclosure with **zero wire folding** and **barb-free `0.12 mm` slip-fit walls** ready for clean dry-fit testing followed by CA glue sealing:

1. **Part 1 — `P1` Front Housing (`models/armoryclicker_v4_front_d2.step`, prints face-down at `Z = 0`):** Holds the integral `D2 Down & Out` `40.0 mm` dual-mic cups (`0.85 mm` proud-pad rims for in-situ jumper soldering), components-UP `XIAO ESP32-C6` (`CHG1` & `D4` visible from the chest front; 1-piece `11.00 × 4.00 mm` `-Y` USB-C stadium; open-top under-C6 wire-pass slots), `LP502030` LiPo, and **upside-down `SW1`** in a 3-wall U-cradle (`-X` open) beneath the `0.70 mm` split-bridge flex-paddle (`~12 gf` parasitic spring).
2. **Part 2 — `P2` Winged Chest Backplate (`models/armoryclicker_v4_backplate.step`, prints chest-down at `Z = 0`):** Carries the flush `10.2°` Polar strap wings (`66.90 mm`), a **`0.60 mm` (3-layer) chest-floor `Ø10.60 mm` motor pocket** (`0.59–1.37 mm` deterministic air gap below `XIAO` back), **5 molded PETG-walled discrete component pockets** (`R1/R2 220 kΩ` divider north of the motor collar; `330 Ω`, keyed `TO-92` `2N2222A`, and `1N4148` in the `+Y` driver bay), and a fixed **`Ø4.0 mm` `SW1` plunger post** (`0.08 mm` zero-creep gap below `SW1`'s inverted stem).
3. **Only 4 Flexible Seam Wires (`BAT+, GND, D10, D0`):** Mic jumpers stay in `P1`, motor leads stay in `P2`, and closing `P2` onto `P1` drops those 4 `30 AWG` FEP leads into `2–5 mm` of open vertical headroom with zero pinch points.

---

## 1. Mechanical Envelope & Key Clearances (`Method 2`, `11.10 mm` Mated Height)

- **Pod Footprint & Mated Split:** `48.80 mm (L) × 38.60 mm (W) × 11.10 mm (H)` (`66.90 mm` wing-to-wing; `FLOOR_T = 1.00 mm`, `H_SHELF = 5.50 mm`, `TONGUE_H = 3.20 mm` [`Z = 5.50..8.70 mm`], `LID_CEIL_Z = 9.35 mm`, `ROOF_T = 1.75 mm`).
- **Flush Polar Strap Wings (`P2`):** `WING_EXT = 9.05 mm` flush with `BAR_OUTER_X`, `32.60 × 6.05 mm` buckle slot, straight `10.2°` taper (`4.70 mm` root → `1.90 mm` tip), `1.90 mm × 45° + R = 1.20 mm` under-case strap-entry ramp.
- **Barb-Free Slip-Fit Perimeter Tongue:** Smooth `1.45 mm` tongue (`y >= -13.60 mm`) with `0.12 mm` radial slip clearance (no snap ridges, no flanking slots) so `P1` and `P2` open/close cleanly during bench fit-checks before perimeter CA glue sealing.
- **Integral `D2 Down & Out` `40.0 mm` Mic Cups (`P1`):** `MK1` (`13.80, -7.90`, `-Y` `45°` snorkel) + `MK2` (`13.80, +7.90`, `28.5°` `+Y` exit at `(20.00, +19.30)`), `1.40 mm` septum, `seal_z0 = 8.60 mm`, `cup_z0 = 7.75 mm` (`0.85 mm` rim leaves `INMP441` pads proud for in-situ soldering).
- **Front-Facing XIAO C6 & 1-Piece USB-C (`P1`):** Mounted on 4 ceiling piers (`Z = 6.64..10.10 mm`; `0.20 mm` USB-C roof clearance; PCB `Z = 5.04..6.64 mm` max). Front `0.40 mm` translucent windows over `CHG1` `(41.08, -11.98)` and `D4` `(29.40, -11.98)`. Pure `11.00 × 4.00 mm` `-Y` USB-C stadium at `Z = 8.27 mm` (`0.77 mm` solid `P1` wall above `H_SHELF = 5.50 mm`, `>= 0.12 mm` shroud clearance). Open-top under-C6 wire slots cut through `DIV1` (`X = 24.9..26.1`) and XIAO `+Y` wall (`Y = 4.8..5.6`).
- **Upside-Down `SW1` & Fixed Plunger (`(38.60, +10.90)`):** `0.70 mm` split-bridge living hinge at `X = 23.80` (`2 × 2.70 mm` straps + `4.40 mm` center slot, paddle `Y = +6.00..+15.80`). `SW1` (`+X` legs snipped) bonds upside-down into `P1`'s 3-wall U-cradle (`-X` open; stem tip `Z = 4.24 mm`) over `P2`'s fixed `Ø4.0 mm` plunger post (`Z = 4.16 mm`, `0.08 mm` gap).
- **`P2` Chest Motor & Discrete Pockets (`wt = 0.80 mm`):**
  - `10 × 3.4 mm` Motor pocket: `Ø10.60 mm` at `(35.21, -10.90)`, `0.60 mm` floor (`Z = 0.60..4.00 mm` bare CA / `4.45 mm` w/ tape) → **`0.59–1.37 mm`** air gap below XIAO back; `+Y` collar wire notch. Optional external dome (`armoryclicker_v4_haptic_coupling_dome.step`, `Ø10.40 × 0.90 mm`) glues to chest exterior if Polar strap air-gaps the pod.
  - `R1` (`BAT+ → D0`) & `R2` (`D0 → GND`) `220 kΩ` troughs: `X = 28.2..36.8, Y = -2.8..-0.2` & `+0.6..+3.2`, slotted `X` ends, `Z = 1.00..3.10 mm` (`1.94–2.27 mm` below XIAO).
  - Driver bay (`+Y`): `330 Ω` (`26.9..29.5 × 6.4..15.0`), keyed `TO-92` `2N2222A` (`30.3..35.0 × 6.4..10.2`), `1N4148` (`30.3..35.3 × 11.4..13.7`).

---

## 2. Bench Assembly Workflow (In-Situ `P1` + `P2`, Zero Wire Folding)

1. **Bench Prep:** Check `2N2222A` pinout (`PN2222A` = `E-B-C` vs `P2N2222A` = `C-B-E` facing flat `-Y` side with legs pointing **UP**). Snip `+X` legs off `SW1`.
2. **`P1` Front Housing (open face-down on bench):**
   - Press `MK1` (`L/R → GND`) and `MK2` (`L/R → VDD`) into `P1`'s `360°` cups (gold ports down into seal rings; pads facing UP). *(Note: on purple `INMP441`, one 3-pad edge is `SCK/WS/L/R` and the other is `SD/VDD/GND`.)* Solder all `5×` rigid `28 AWG` copper `MK1 ↔ MK2` jumpers + `L/R` shunts **in-situ**.
   - Pre-solder `D2, D3, D4, D5` (`28 AWG` enamel) + `GND` (`30 AWG`) under-C6 crossing tails onto `XIAO` (`X = 42.83` side for `D2–D5`), drop `XIAO` components-down onto the 4 ceiling piers guiding wires through the open-top `DIV1` slots, and solder onto `MK1` pads.
   - Glue upside-down `SW1` flat into `P1`'s 3-wall U-cradle (`-X` legs protruding) and solder `D1` & `GND` (`30 AWG`) through the `+Y` XIAO wall slots.
3. **`P2` Winged Chest Backplate:**
   - CA-glue the `10 × 3.4 mm` motor flat into the `Ø10.60 mm` chest pocket with its leads exiting the `+Y` collar notch.
   - Drop `R1`/`R2` (`220 kΩ`), `330 Ω`, `2N2222A` (legs UP), and `1N4148` (banded cathode toward `+X`) into their molded `P2` pockets and solder internal ties (`Motor+` & `R1` to `1N4148` cathode / `BAT+`, `R1+R2` `+X` legs to `D0` midpoint, `R2` `-X` & `2N2222A` Emitter to `GND`, `330 Ω` to `2N2222A` Base, `Motor-` & `1N4148` Anode to `2N2222A` Collector).
4. **Join `4` Flexible `30 AWG` Seam Leads & Seal:**
   - Solder `BAT+`, `GND`, `D10` (`330 Ω` free end), and `D0` (`R1/R2` midpoint) to `XIAO` (`~35 mm` `30 AWG` FEP pigtails).
   - Tape Kapton over `MK1`/`MK2` joints, drop `LP502030` into Bay 1, solder `BAT+`/`BAT-`, verify mic, switch, LED windows, and haptic over USB-C, dry-fit test `P1 ↔ P2` (check crisp `SW1` click & USB-C dock fit), then wick thin/medium CA glue around the perimeter tongue seam.

---

## 3. Bill of Materials (BOM)

| Ref | Component | Qty | Dimensions / Rating | Status / Sourcing |
|---|---|---|---|---|
| `M1` | **Coin ERM Vibration Motor (`1034`)** | 1 | `Ø10.0 × 3.4 mm`, `3 V` DC (`~70–90 mA`) | **Amazon Cart:** `DIANN 10pcs 10x3.4mm` (`B0B4SMWM52`, `$5.99/10`) |
| `W_EN` | **`28 AWG` Enameled Magnet Wire** | 1 spool | Solid copper (`~0.35 mm` OD) — mic jumpers & under-C6 | **Amazon Cart:** `BNTECHGO 28 AWG 2 oz Red` (`B07P2H6KR5`, `$8.79`) |
| `U1` | **Seeed Studio XIAO ESP32-C6** | 1 | `20.96 × 17.78 × 4.53 mm` (`1.27 mm` nom / `1.60` max PCB) | Parts drawer / Seeed (`FW Rev v3.4.10`, `D10` haptic added) |
| `BT1` | **3.7 V `LP502030` LiPo Pouch w/ PCM** | 1 | `250 mAh`, `4.76 × 19.92 × 30.75 mm` | Parts drawer (internal Bay 1) |
| `MK1, MK2` | **INMP441 I2S MEMS Mic Breakout** | 2 | `Ø14.0 × ~2.3 mm` (`MK1: L/R→GND`, `MK2: L/R→VDD`) | Parts drawer (`40.0 mm` baseline `D2`) |
| `SW1` | **Tactile Momentary Push-Button** | 1 | `6.05 × 6.05 × 5.11 mm` 4-pin (snip `+X` legs) | Parts drawer (`6×6 mm` stock) |
| `Q1` | **`2N2222A` NPN Transistor (`TO-92`)** | 1 | `4.6 × 3.6 × 4.6 mm` thru-hole (`500–800 mA` NPN) | Parts drawer (`PN2222A` or `2N2222A`; verify `E/B/C`) |
| `D1` | **`1N4148` Fast Switching Diode (`DO-35`)** | 1 | `Ø1.8 × 3.8 mm` axial glass (flyback clamp) | Parts drawer (`1N4148` or `1N4001`–`1N4007` if `≤2.4 mm`) |
| `R3` | **`330 Ω` Axial Resistor** *(base limit)* | 1 | `1/8 W` or `1/4 W` (`≤Ø2.4 × 6.5 mm`, `~8 mA` `D10` limit) | Parts drawer (`220 Ω–470 Ω` acceptable) |
| `R1, R2` | **`220 kΩ` Axial Resistors** *(VBAT divider)* | 2 | `1/8 W` or `1/4 W` (`≤Ø2.4 × 6.5 mm`, `1%` pref.) | Parts drawer (`BAT+ → R1 → D0 ← R2 ← GND`) |
| `W_FEP` | **`30 AWG` Stranded FEP Wire** | 6–8 pcs | `~0.6 mm` OD flexible insulated (`25–40 mm` cuts) | Parts drawer (`4` seam bridges + `SW1` + `GND`) |
| `M_MISC` | **Kapton Tape + CA Superglue Gel/Thin** | — | Insulation over `MK1/MK2` + `P1↔P2` seam seal | Bench stock |
| `P1` | **`models/armoryclicker_v4_front_d2.step`** | 1 | `48.80 × 38.60 × 5.60 mm` printed (`11.10` mated) PETG | Printed face-down `Z = 0` |
| `P2` | **`models/armoryclicker_v4_backplate.step`** | 1 | `66.90 × 38.60 × 8.70 mm` printed PETG | Printed chest-down `Z = 0` |
| `P3` | **`models/armoryclicker_v4_haptic_coupling_dome.step`** | 0 / 1 | `Ø10.40 × 0.90 mm` optional exterior dome | Printed flat `Z = 0` |

---

## 4. Consolidated Electrical Netlist & Wire Cut Lengths (`Rev v4.0`)

| Net Name | From | To | Wire Type | Zone | Cut Length | MCU GPIO / Role |
|---|---|---|---|---|---|---|
| `BAT+` | `BT1 (+ Red PCM)` → `P2` | `U1 (BAT+)` + `D1(Cath)`/`M1+`/`R1` | `30 AWG` FEP Red | `P1` + seam | **`28 + 32 mm`** | LiPo `+` / USB-C charge / Motor supply |
| `BAT-` / `GND` | `BT1 (- Blk PCM)` | `U1 (BAT-)` & `U1 (GND)` | `30 AWG` FEP Blk | `P1` | **`28 mm`** | LiPo ground return |
| `GND_SEAM` | `U1 (GND)` (`P1`) | `R2` `-X` & `Q1 (Emitter)` (`P2`) | `30 AWG` FEP Blk | Seam bridge | **`35 mm`** | Divider + NPN Emitter ground |
| `DIV_D0` | `R1/R2 (+X Midpoint)` (`P2`) | `U1 (D0 / GPIO0)` (`P1`) | `30 AWG` FEP Cyan | Seam bridge | **`35 mm`** | `VBAT/2` battery ADC sense |
| `HAPTIC_D10` | `U1 (D10 / GPIO18)` (`P1`) | `R3 (330 Ω)` free end (`P2`) | `30 AWG` FEP Pink | Seam bridge | **`35 mm`** | Haptic PWM / pulse trigger |
| `HAPTIC_BASE` | `R3 (330 Ω)` | `Q1 (2N2222A Base)` | Component lead | `P2` pocket | Axial lead | Limits `D10` current to `~8 mA` |
| `HAPTIC_COL` | `Q1 (Collector)` | `M1 (Motor-)` + `D1 (Anode)` | Motor lead + lead | `P2` pocket | Factory lead | Low-side ERM sink + flyback |
| `BTN1_D1` | `U1 (D1 / GPIO1)` | `SW1 (-X Upper Leg)` | `30 AWG` FEP Blue | `P1` `+Y` slot | **`34 mm`** | LP-GPIO Wake (`LOW`) + `INPUT_PULLUP` |
| `GND_SW` | `U1 (GND)` | `SW1 (-X Lower Leg)` | `30 AWG` FEP Slate | `P1` `+Y` slot | **`34 mm`** | Switch ground return |
| `MIC_3V3` | `U1 (D5 / GPIO23)` | `MK1 (VDD)` → `MK2 (VDD+L/R)` | `28 AWG` Enamel | `P1` under-C6 | **`28 + 18 mm`** | `PIN_MIC_PWR` (`0 µA` sleep cut) |
| `MIC_GND` | `U1 (GND)` | `MK1 (GND+L/R)` → `MK2 (GND)` | `28 AWG` / `30 AWG` | `P1` `DIV1` | **`25 + 18 mm`** | I2S GND + `MK1` Left (`L/R→GND`) |
| `MIC_SCK` | `U1 (D2 / GPIO2)` | `MK1 (SCK)` → `MK2 (SCK)` | `28 AWG` Enamel | `P1` under-C6 | **`34 + 18 mm`** | I2S Bit Clock |
| `MIC_WS` | `U1 (D3 / GPIO21)` | `MK1 (WS)` → `MK2 (WS)` | `28 AWG` Enamel | `P1` under-C6 | **`32 + 18 mm`** | I2S Word Select |
| `MIC_SD` | `U1 (D4 / GPIO22)` | `MK1 (SD)` → `MK2 (SD)` | `28 AWG` Enamel | `P1` under-C6 | **`30 + 18 mm`** | I2S Serial Data `16 kHz` |

---

## 5. Flash Studio Slicer Profiles (`Flashforge Adventurer 5M Pro`)

All `.step` files in `hardware/armory_strap_button/models/` rest flat at `Z = 0.00 mm` with **zero overhangs** (Supports OFF; XY elephant-foot compensation OFF).
- **Filament Preset:** `PETG - Anti-Stringing`
- **Process Preset:** `PETG - Normal 0.20mm` (or `PETG - Fine 0.12mm` for smoother `R = 2.60/3.00 mm` rolls and crisp `0.40 mm` LED windows; `3–4` bottom/top layers, `≥3` perimeters, `100%` or `30%` gyroid infill).
