# ArmoryClicker Polar Soap-Bar Pod — Master Engineering Spec (`Rev v7.1` Zero-Post Direct-Leg Empty-Lid Flat-Bar + `vX-C6 Rev 2` Tucked-Bar JLCPCB Carrier, FW `Rev v3.6.2`)

> **Interactive Visual Inspector (`DRC 43`, 8 Views w/ 4× Real-Metal Macro):** [armoryclicker_v7_inspector.html](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/armoryclicker_v7_inspector.html)  
> **Interactive Open-Bench Build & Wiring Guide (`DRC 45`):** [armoryclicker_v7_wiring_guide.html](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/armoryclicker_v7_wiring_guide.html) | [v71_populated_bench.png](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/v71_populated_bench.png) | [v71_discrete_macro.png](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/v71_discrete_macro.png)  
> **Gate 5 BRep Visuals:** [v71_brep_3d.png](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/v71_brep_3d.png) | [v71_internal_mechanics.png](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/v71_internal_mechanics.png) | [pcb_r2_brep_3d.png](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/pcb_r2_brep_3d.png) | [pcb_r2_internal_mechanics.png](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/pcb_r2_internal_mechanics.png)  
> **Archives:** `v4.4` (`archive_v4/`), `v5.3` (`archive_v5/`), `v6.0` (`archive_v6/`), legacy chip-down `vX` (`archive_vx/`).  
> **Live Context:** [clicker.md](../../docs/context/clicker.md) and `python scripts/catalog.py search clicker`.

## Executive Summary

Following a first-principles bottom-up redesign (after `v5.2`/`v6.0` revealed that cramming `~1,765 mm²` of hand-wired parts into the legacy `1,304 mm²` `v1–v4` clamshell forced 3-layer stacking, lid wires, upside-down moving `SW1`, starved paddle clearance, and `18.1 mm` of wasted side-wing span), this revision delivers **two verified wingless, empty-lid, tucked-strap-bar builds**:

1. **`ArmoryClicker v7.1` — Bottom-Up Zero-Post Direct-Leg Empty-Lid Flat-Bar Hand-Wired (`63.00 × 41.00 × 12.25 mm`, ZERO side wings):**
   - **Smaller AND thinner than `v6.0` (`66.90 × 38.60 × 14.10 mm`):** Reclaims the wasted side wings by tucking the `3.00 mm` straight-strap crossbars (`1.40 mm` = 80% Polar gap, `0.55 mm` skin bevel, `R = 0.55 mm` strap roll, `R = 2.00 mm` rounded belly) flush inside the smooth pebble silhouette — **`3.9 mm` narrower overall and `1.85 mm` thinner off the chest**.
   - **100% of electronics stationary single-layer in `P2` Base (ZERO stacking, ZERO lid wires):** Build, solder, plug in USB-C, test the mic, click `SW1`, and feel the `150 ms` haptic buzz completely open on the bench before snapping on the empty plastic lid.
   - **Upright `XIAO ESP32-C6` + monolithic Base `+Y` backstop wall:** Sits on `1.00 mm` corner piers (`BAT+`/`BAT-` flat under-PCB trough + center wall arch), `D0–D6` facing right toward `INMP441`, `SW1`, and `R1–R3`; full-height `1.20 mm` solid `+Y` Base wall stops USB-C pushout open OR closed.
   - **Stationary upright `SW1` (`6 mm` stem from Box 1 kit) + giant `564 mm²` paddle:** `SW1` stands up to `Z = 10.00 mm`, giving the empty lid (`LID_CEIL_Z = 10.60 mm`) **`1.80 mm` open-air clearance above the XIAO RF shield** (`1.30 mm` left at full click!), a `Ø3.60 mm` solid pusher nub (`0.22 mm` free travel) centered only `0.30 mm` off `SW1` Y, and `0.96 mm` solid PETG bridge to the `CHG1` LED window.
   - **Direct chest-center `1034` haptic (`0.60 mm` floor) + Base-sealed `INMP441`:** `1034` sits directly in the center of the Polar strap (not under XIAO); `INMP441` sits pads-UP on a Base sealing ring feeding a short `9.5 mm` straight `-Y` Base acoustic duct (zero lid gasket needed).
   - **Zero-Post Direct Leg-to-Rail Discrete Deck (`Q1`, vertical `D1`, `R1–R3`, only 2 straight copper bars `BAT+`/`GND`):** Eliminates loose floating `M1`/`A0` scraps — `Q1` (`BOJACK 2N2222`, flat UP, legs RIGHT) sends its continuous bare steel `C` leg straight under vertical `D1`'s bottom `A` endcap (`1034 M-` solders on the `1.8 mm` open span left of `D1`), `D1`'s top silver `K` endcap sits directly on the `BAT+` copper rail (zero wires on `D1`), `Q1-E` bends `90°` straight onto the `GND` rail, `Q1-B` lap-solders flat to `R3-L`, and `R1`'s own continuous bent left leg snaps into the `A0` clamp for `R2-L` + `D0` (zero crossing steel legs!).

2. **`ArmoryClicker vX-C6 Rev 2` — Wingless Tucked-Bar Enclosure (`50.00 × 42.00 × 12.20 mm`) + 0-DRC JLCPCB Carrier PCB (`40.72 × 36.00 × 0.80 mm`):**
   - **Slices `18.1 mm` off Rev 1's `68.10 mm` wing span** by applying the exact same flush tucked-under straight-strap crossbars + positive-click side snap beads + `"PCB2"` flush inlay.
   - **0-DRC JLCPCB PCB untouched & ready to order (`jlcpcb_c6_carrier/jlcpcb_output/{gerbers.zip,bom_jlcpcb.csv,cpl_jlcpcb.csv}`):** Reuses Seeed Studio XIAO ESP32-C6 (`1.10 mm` back PTH holes under `BAT+`/`BAT-`), 9 JLCPCB SMT parts (7 Basic `$0` fee + 1 Extended `MSM261S4030H0R` top-port I2S mic = `~$3` setup fee total), empty lid, `22.6 × 21.6 mm` (`488 mm²`) paddle (`1.85 mm` RF-can gap), and **only 4 wires Dave solders** (`BAT+`, `BAT-`, `M+`, `M-`).

3. **Flash Studio Printing Presets (Adventurer 5M Pro):**
   - **Filament Preset:** `PETG - Anti-Stringing`
   - **Process Preset:** `PETG - Strength 0.20mm` (Base `P2` prints upright at `Z=0` with standard bed supports under the `1.40 mm` strap bridge; Empty Lid `P1` prints face-down at `Z=0` **100% support-free**).

4. **Haptic Timing Finding (`FW Rev v3.6.2`):** The `1034` coin ERM motor needs **`>= 150 ms` minimum** to spin up strongly (`150 ms` Single/Double/Triple tuned live via [ArmoryClicker Web UI](http://192.168.1.34/)).

---

## Bill of Materials (BOM) — `v7.0` Hand-Wired & `vX-C6 Rev 2` JLCPCB Carrier

| Build | Ref | Component / LCSC | Qty | Inventory Box / Source |
|---|---|---|---|---|
| `v7.0` | `U1` | Seeed Studio XIAO ESP32-C6 | 1 | On Workbench (`FW Rev v3.6.2`) |
| `v7.0` | `BT1` | `LP502030` `250 mAh` LiPo (`4.76 × 19.92 × 30.75 mm`) | 1 | On Workbench |
| `v7.0` | `M1` | `1034` Coin ERM (`Ø10.0 × 3.40 mm`, `150 ms` min) | 1 | On Workbench |
| `v7.0` | `MK1` | `INMP441` I2S MEMS Breakout (`Ø14.0 mm`, `L/R→GND`) | 1 | On Workbench (`audio-inmp441-i2s-mems-mic`) |
| `v7.0` | `SW1` | `6×6 mm` DIP-4 Tactile Switch (**`6 mm` stem height**) | 1 | **Box 1** (`sw-tact-6x6-kit-200`, 20 pcs of 6 mm) |
| `v7.0` | `Q1` | `BOJACK 2N2222` NPN (`TO-92`, bench `E-B-C` flat legs down) | 1 | On Workbench (`semi-bojack-2n2222-npn-200`) |
| `v7.0` | `D1` | `SMA` `ES1J`/`M7` Diode (`DO-214AC`, Black=`K` @ `~0.55 V`) | 1 | On Workbench (`semi-sma-diode-kit-200`) |
| `v7.0` | `R1,R2,R3` | `2× 220 kΩ`, `1× 330 Ω` `1/4 W` Metal Film Resistors | 3 | On Workbench (`res-allecin-025w-50val-kit`) |
| `v7.0` | `Wire` | `24 AWG` bare solid Cu bus + `30 AWG` FEP + `28 AWG` enamel | — | On Workbench (`wire-jameco-24awg-bare-tinned`, `wire-striveday-30awg-fep`, `wire-bntechgo-28awg-magnet`) |
| `v7.0` | `P1,P2` | `models/armoryclicker_v7_{lid,base,front_text_inlay}.step` | 3 | Print (`PETG - Anti-Stringing` / `PETG - Strength 0.20mm`) |
| `vX-C6` | `PCB` | `jlcpcb_c6_carrier/jlcpcb_output/gerbers.zip` (`0.80 mm` FR-4) | 1 | JLCPCB (`0` DRC violations, order 5 pcs) |
| `vX-C6` | `Q1` | `AO3400A` SOT-23 (`C20917`, Basic) | 1 | JLCPCB SMT (`$0` fee) |
| `vX-C6` | `D1` | `SS14` SMA (`C2480`, Basic) | 1 | JLCPCB SMT (`$0` fee) |
| `vX-C6` | `R1,R2` | `220 kΩ` 0603 (`C22961`, Basic) | 2 | JLCPCB SMT (`$0` fee) |
| `vX-C6` | `R3,R4` | `330 Ω` (`C23138`), `100 kΩ` (`C25803`, Basic) | 2 | JLCPCB SMT (`$0` fee) |
| `vX-C6` | `C1` | `100 nF` X7R 0603 (`C14663`, Basic) | 1 | JLCPCB SMT (`$0` fee) |
| `vX-C6` | `SW1` | `TS-1187A-B-A-B` (`C318884`, Basic, `160 gf`) | 1 | JLCPCB SMT (`$0` fee) |
| `vX-C6` | `MK1` | `MSM261S4030H0R` (`C2840615`, Extended, top-port I2S) | 1 | JLCPCB SMT (`~$3` setup fee) |
| `vX-C6` | `Enc` | `jlcpcb_c6_carrier/models/armoryclicker_pcb_*.step` (`Rev 2`) | 3 | `50.0 × 42.0 × 12.2 mm` wingless tucked-bar, empty lid |

---

## Consolidated Electrical Netlist & Wire Cut Lengths (`DRC 16`)

| Net Name | `v7.0` Open-Bench Base Path & Cut Length | `vX-C6 Rev 2` Carrier PCB Path | MCU Pin / Role |
|---|---|---|---|
| `VBAT` | `LiPo+ → B1` (`26 mm`), `XIAO BAT+ → B1` (`30 mm` 30 AWG under arch), `1034 M+ → B2` (`14 mm`), `D1-K` direct on `B3`, `R1-R → B4` (`90°` UP) on `21 mm` bare Cu `BAT+` rail | `J_BAT_P` → `U1` PTH `23` → `D1-K`, `J_MOT_P`, `R1` | LiPo `+` / USB-C charge |
| `GND` | `LiPo- → G1` (`32 mm`), `XIAO GND → G1` (`24 mm`), `XIAO BAT- → G2` (`28 mm` under arch), `Q1-E → G3` (`90°` DOWN), `MK1 GND/LR` & `SW1-G → G4`, `R2-R → G5` (`90°` DOWN) on `21 mm` bare Cu `GND` rail | `J_BAT_N` → `U1` `13` & PTH `24` → `Q1-S`, `R4`, `SW1`, `R2`, `C1`, `MK1` | Common ground return |
| `ADC_A0` | `R1-L` bent `90°` DOWN into `A0` clamp ← `R2-L` (`A0-1`) + `XIAO D0` (`34 mm` 30 AWG FEP cyan, `A0-2`) | `R1`/`R2` mid → `U1` pad `1` | `D0 / GPIO0` (`VBAT/2`) |
| `BTN_D1` | `SW1` bot-left (`S1`) → `XIAO D1` (`18 mm` 30 AWG FEP blue) | `SW1` pins `1/2` → `U1` pad `2` | `D1 / GPIO1` LP wake |
| `I2S_SCK` | `MK1 SCK` → `XIAO D2` (`20 mm` 28 AWG enamel around south arc) | `MK1` pin `6` → `U1` pad `3` | `D2 / GPIO2` I2S clock |
| `I2S_WS` | `MK1 WS` → `XIAO D3` (`22 mm` 28 AWG enamel around south arc) | `MK1` pin `3` → `U1` pad `4` | `D3 / GPIO21` word select |
| `I2S_SD` | `MK1 SD` → `XIAO D4` (`12 mm` 28 AWG enamel direct) | `MK1` pin `7` → `U1` pad `5` | `D4 / GPIO22` serial data |
| `MIC_VDD` | `XIAO D5` → `MK1 VDD` (`12 mm` 28 AWG enamel direct) | `U1` pad `6` → `MK1` pins `4/8` + `C1` | `D5 / GPIO23` sleep gate |
| `HAPTIC_D10` | `XIAO D10` → `H1 (R3-R)` (`36 mm` 30 AWG yellow along backstop) → `R3-L` flat lap-soldered to `Q1-B` | `U1` pad `11` → `R3` → `Q1-G` (+ `R4` `100 kΩ` PD) | `D10 / GPIO18` (`150 ms` min) |
| `MOTOR_MINUS` | `Q1-C` straight continuous bare steel leg (`4.2 mm`) ← `1034 M-` (`M1`, `1.8 mm` open span) + vertical `D1-A` bottom endcap resting directly on `Q1-C` (`M2`) | `Q1-D` → `D1-A` → `J_MOT_N` | Low-side ERM sink + flyback |
