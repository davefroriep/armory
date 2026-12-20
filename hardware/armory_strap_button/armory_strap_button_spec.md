# ArmoryClicker Polar Soap-Bar Pod — Master Engineering Spec (`Rev v6.0` Hand-Wired Clean-Deck Bus-Bar + `vX-C6` JLCPCB XIAO Carrier PCB, FW `Rev v3.6.2`)

> **Wiring Blueprint & Interactive Guide (`DRC 45`):** [armoryclicker_v6_wiring_guide.html](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/armoryclicker_v6_wiring_guide.html) | [v60_wiring_blueprint.png](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/v60_wiring_blueprint.png)  
> **Archives:** `v4.4` in `archive_v4/`, `v5.3` in `archive_v5/`, legacy raw chip-down `vX` concept in `archive_vx/`.  
> **Live Context:** [clicker.md](../../docs/context/clicker.md) and `python scripts/catalog.py search clicker`.

## Executive Summary

Following live bench assembly and testing of `v5.2` (where solder buildup + `Q1`/`D1`/`R3` under `XIAO` shoved the overlapping button paddle `2 mm` out past flush, floating 3-way T/Y splices made wiring brutal, `P1` lacked a `+Y` anti-pushout back wall when open, and `1034` needed `>= 150 ms` to spin up), this revision ships **two verified builds**:

1. **`ArmoryClicker v6.0` — Hand-Wired Clean-Deck + Anchored Bus-Bar Shell (`48.80 × 38.60 × 14.10 mm`, `66.90 mm` wings):**
   - **Button isolated off `XIAO`:** Fixed roof over entire `XIAO`, moving thumb paddle strictly north (`Y = +6.30..+15.80 mm`, `21.60 × 9.50 mm`), `0.24 mm` `SW1` free travel, zero `y_rib`.
   - **Anti-pushout built into `P1`:** All 4 `XIAO` corner piers + 2 solid `+Y` backstop walls (`Z = 7.64..12.35 mm`, open center wire gap `X = 30.2..40.2 mm`) lock `XIAO` during USB-C insertion even when `P1` is open.
   - **Clean deck under `XIAO`:** Only `1034` coin motor sits under the south half; the north half directly beneath `BAT+/BAT-` is a `4.04 mm` completely empty canyon (`Z = 4.00..8.04 mm`).
   - **Zero floating 3-way T/Y splices:** `R1` (`220 kΩ`), `R2` (`220 kΩ`), `R3` (`330 Ω`), and `D1` (`SMA` `M7`/`ES1J`) sit on `P1`'s wide-open former-`MK2` ceiling (`>= 1.95 mm` clear above `LP502030`) with 3 snapped bare-copper bus bars (`BAT+`, `GND`, `M-`) + `A0` post. `Q1` (`BOJACK 2N2222`, bench-verified `E-B-C` facing flat legs down) sits in `P2` North Bay next to the `SW1` stalk (`8.35 mm` headroom, 1 wire per leg).
   - **Preserves `v5.2` skin ergonomics:** `1.40 mm` (80%) straight-strap gap, `R = 18.3 mm` ski-tip swept wings, `0.55 mm` skin bevel, `R = 2.00 mm` rounded belly.

2. **`ArmoryClicker vX-C6` — Production JLCPCB XIAO ESP32-C6 Carrier PCB (`40.72 × 36.00 × 0.80 mm`) + Compact Enclosure (`50.00 × 42.00 × 12.20 mm`):**
   - **Reuses Seeed Studio XIAO ESP32-C6** (castellated SMD + `1.10 mm` drill PTH holes directly under underside `BAT+`/`BAT-` pads for iron soldering from the back).
   - **9 JLCPCB SMT parts (7 Basic `$0` fee + 1 Extended `MSM261S4030H0R` top-port I2S mic = `~$3` setup fee total)** — `kicad-cli pcb drc --severity-all` **0 violations, 0 unconnected items**.
   - **Full-size `22.60 × 11.40 mm` chest paddle** on an empty removable lid (zero wires in lid!), `TS-1187A-B-A-B` switch, `-Y` chin USB-C, short `6 mm` `-Y` chin mic snorkel, **`1.90 mm` thinner than `v5.2`**, and **only 4 wires Dave solders** (`BAT+`, `BAT-`, `M+`, `M-`).

3. **Haptic Timing Finding (`FW Rev v3.6.2`):** The `1034` coin ERM motor needs **`>= 150 ms` minimum** to spin up strongly for workout triggers (`150 ms` Single/Double/Triple tuned via `http://192.168.1.34/`). Keep OptiPlex room chime on for now while validating timing.

---

## Bill of Materials (BOM) — `v6.0` Hand-Wired & `vX-C6` JLCPCB Carrier

| Build | Ref | Component / LCSC | Qty | Notes / Source |
|---|---|---|---|---|
| `v6.0` | `U1` | Seeed Studio XIAO ESP32-C6 | 1 | Reused from Pod #1 (`FW Rev v3.6.2`) |
| `v6.0` | `BT1` | `LP502030` `250 mAh` LiPo | 1 | `4.76 × 19.92 × 30.75 mm`, Bay 1 |
| `v6.0` | `M1` | `1034` Coin ERM (`Ø10 × 3.4 mm`) | 1 | `150 ms` minimum spin-up |
| `v6.0` | `MK1` | `INMP441` I2S MEMS Breakout | 1 | On workbench, `L/R → GND`, single-mic |
| `v6.0` | `SW1` | `6×6 mm` DIP-4 Tactile (`5 mm` stem) | 1 | `Box 1`, upside-down in isolated paddle |
| `v6.0` | `Q1` | `BOJACK 2N2222` NPN (`TO-92`) | 1 | On workbench (`E-B-C` flat face legs down) |
| `v6.0` | `D1` | `SMA` `M7`/`ES1J` Diode (`DO-214AC`) | 1 | On workbench (DMM Black = `K` at `~0.55 V`) |
| `v6.0` | `R1,R2,R3` | `2× 220 kΩ`, `1× 330 Ω` `1/4 W` | 3 | On workbench (`P1` ceiling cradles + bus bars) |
| `v6.0` | `P1,P2` | `models/armoryclicker_v6_{front,backplate}.step` | 2 | `P1` face-down support-free; `P2` w/ supports |
| `vX-C6` | `PCB` | `jlcpcb_c6_carrier/jlcpcb_output/gerbers.zip` | 1 | `0.80 mm` 2-layer FR-4, 0 DRC errors |
| `vX-C6` | `Q1` | `AO3400A` SOT-23 (`C20917`, Basic) | 1 | JLCPCB SMT (`$0` fee) |
| `vX-C6` | `D1` | `SS14` SMA (`C2480`, Basic) | 1 | JLCPCB SMT (`$0` fee) |
| `vX-C6` | `R1,R2` | `220 kΩ` 0603 (`C22961`, Basic) | 2 | JLCPCB SMT (`$0` fee) |
| `vX-C6` | `R3,R4` | `330 Ω` (`C23138`), `100 kΩ` (`C25803`, Basic) | 2 | JLCPCB SMT (`$0` fee) |
| `vX-C6` | `C1` | `100 nF` X7R 0603 (`C14663`, Basic) | 1 | JLCPCB SMT (`$0` fee) |
| `vX-C6` | `SW1` | `TS-1187A-B-A-B` (`C318884`, Basic) | 1 | JLCPCB SMT (`$0` fee, `160 gf`) |
| `vX-C6` | `MK1` | `MSM261S4030H0R` (`C2840615`, Extended) | 1 | JLCPCB SMT (`~$3` setup fee, top-port I2S) |
| `vX-C6` | `Enc` | `jlcpcb_c6_carrier/models/armoryclicker_pcb_*.step` | 2 | `50.0 × 42.0 × 12.2 mm`, empty lid |

---

## Consolidated Electrical Netlist (`v6.0` & `vX-C6`)

| Net Name | `v6.0` Hand-Wired Path | `vX-C6` Carrier PCB Path | MCU Pin / Role |
|---|---|---|---|
| `VBAT` | `LiPo+` → `BAT+` bus bar ← `XIAO BAT+`, `R1`, `D1-K`, `M1+` | `J_BAT_P` → `U1` PTH `23` → `D1-K`, `J_MOT_P`, `R1` | LiPo `+` / USB-C charge |
| `GND` | `LiPo-` → `GND` bus bar ← `XIAO GND`, `R2`, `MK1 GND/LR`, `SW1`, `Q1-E` | `J_BAT_N` → `U1` `13` & PTH `24` → `Q1-S`, `R4`, `SW1`, `R2`, `C1`, `MK1` | Common ground return |
| `ADC_A0` | `R1`+`R2` → `A0` post → `XIAO D0` | `R1`/`R2` mid → `U1` pad `1` | `D0 / GPIO0` (`VBAT/2`) |
| `BTN_D1` | `SW1` (`P1` isolated paddle) → `XIAO D1` | `SW1` pins `1/2` → `U1` pad `2` | `D1 / GPIO1` LP wake |
| `I2S_SCK` | `MK1 SCK` → `XIAO D2` (`28 AWG` enamel) | `MK1` pin `6` → `U1` pad `3` | `D2 / GPIO2` I2S clock |
| `I2S_WS` | `MK1 WS` → `XIAO D3` (`28 AWG` enamel) | `MK1` pin `3` → `U1` pad `4` | `D3 / GPIO21` word select |
| `I2S_SD` | `MK1 SD` → `XIAO D4` (`28 AWG` enamel) | `MK1` pin `7` → `U1` pad `5` | `D4 / GPIO22` serial data |
| `MIC_VDD` | `XIAO D5` → `MK1 VDD` (`28 AWG` enamel) | `U1` pad `6` → `MK1` pins `4/8` + `C1` | `D5 / GPIO23` sleep gate |
| `HAPTIC_D10` | `XIAO D10` → `R3` (`330 Ω`) → `Q1-B` | `U1` pad `11` → `R3` → `Q1-G` (+ `R4` `100 kΩ` PD) | `D10 / GPIO18` (`150 ms` min) |
| `MOTOR_MINUS` | `Q1-C` → `M-` bus bar ← `D1-A`, `M1-` | `Q1-D` → `D1-A` → `J_MOT_N` | Low-side ERM sink + flyback |
