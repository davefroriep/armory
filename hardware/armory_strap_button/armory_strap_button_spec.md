# ArmoryClicker Polar Soap-Bar Pod — Master Engineering Spec (`Rev v7.4` Print-Ready DRC 46 Open-Workroom Flat-Bar + `vX-C6 Rev 2` Tucked-Bar JLCPCB Carrier, FW `Rev v3.6.2`)

> **Interactive Visual Inspector (`DRC 43`, 8 Views w/ 4× Real-Metal Macro):** [armoryclicker_v7_inspector.html](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/armoryclicker_v7_inspector.html)  
> **Interactive Open-Bench Build & Wiring Guide (`DRC 45`):** [armoryclicker_v7_wiring_guide.html](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/armoryclicker_v7_wiring_guide.html) | [v74_populated_bench.png](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/v74_populated_bench.png) | [v74_discrete_macro.png](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/v74_discrete_macro.png)  
> **Gate 5 BRep Visuals:** [v74_brep_3d.png](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/v74_brep_3d.png) | [v74_internal_mechanics.png](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/v74_internal_mechanics.png) | [pcb_r2_brep_3d.png](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/pcb_r2_brep_3d.png) | [pcb_r2_internal_mechanics.png](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/pcb_r2_internal_mechanics.png)  
> **Archives:** `v4.4` (`archive_v4/`), `v5.3` (`archive_v5/`), `v6.0` (`archive_v6/`), legacy chip-down `vX` (`archive_vx/`).  
> **Live Context:** [clicker.md](../../docs/context/clicker.md) and `python scripts/catalog.py search clicker`.

## Executive Summary

Following a first-principles bottom-up redesign (after `v5.2`/`v6.0` revealed that cramming `~1,765 mm²` of hand-wired parts into the legacy `1,304 mm²` `v1–v4` clamshell forced 3-layer stacking, lid wires, upside-down moving `SW1`, starved paddle clearance, and `18.1 mm` of wasted side-wing span), this revision delivers **two verified wingless, empty-lid, tucked-strap-bar builds**:

1. **`ArmoryClicker v7.4` — Print-Ready DRC 46 Open-Workroom Empty-Lid Flat-Bar Hand-Wired (`63.00 × 41.00 × 12.50 mm`, tucked strap bars):**
   - **Honest size tradeoff vs. `v6.0` (`48.80 × 38.60 × 14.10 mm` body + `66.90 mm` flat wings):** The pod body itself is **larger** (`63.0 × 41.0 mm` = `2,583 mm²` face / `~32.3 cm³` vs. `1,884 mm²` / `~26.5 cm³` — `+37%` larger face footprint, `+22%` larger box volume), traded explicitly to make the pod **`1.60 mm` thinner off the chest**, eliminate vertical stacking, eliminate side wings, and fit all hand-wired parts flat in one layer.
   - **DRC 46 Anti-Fragile Monolithic Chassis & Iron-Safe `0.95 mm` Open Workroom:** Zero snap-off nubs or thin fences (`Check 8i` PASS: `0` fragile ribs/posts). Every load-bearing interior wall is **`>= 1.20 mm`** (`lipo_div` & `xiao_right_rail` `1.25 mm`, `1034` 3-wall-fused open-east collar `1.25 mm`, `INMP441` cup & `SW1` cradle `1.20 mm`), and all 4 XIAO corner piers are fused directly into adjacent walls. The discrete bay uses a raised `+0.20 mm` deck with **`0.25 mm` sunken nests** (`D1` `5.40 × 3.20 mm`, `R1–R3` `7.20 × 2.65 mm`, `Q1` `5.00 × 5.00 mm`) leaving **`0.95 mm` (~5 layers) of solid PETG under the soldering iron**.
   - **True `DRC 10` Slotted Cantilever Side Snaps (`Check 8g-snap` PASS) + Relocated Pry Dimple:** Opposed `8.0 mm` cantilever snap tabs (`3.40 mm` tall, `0.85 mm` flanking relief slots, `0.58 mm` proud / **`0.46 mm` net interference**, `1.20 mm` solid Lid backing wall, `1.25 mm` locking lip); `-X` thumbnail pry dimple relocated to `Y = -12.5..-6.5` completely clear of the snap tab.
   - **Flush `-Y` USB-C Wall (`1.90 mm`) + Deepened `1.30 mm` Under-XIAO Trough:** XIAO PCB sits `0.15 mm` behind the `1.90 mm` front wall (`CAV_CORNER_R = 2.80 mm` keeps front corners `2.20 mm` thick), placing the USB-C metal face only `~0.75 mm` inside the `11.6 × 4.20 mm` 1-piece Lid stadium port so standard USB-C cable collars click home cleanly. Deepened `0.30 mm` center floor channel gives `1.30 mm` vertical room under XIAO's underside `BAT+/BAT-` solder pads + tall `1.70 mm` backstop arch.
   - **Stationary Upright `SW1` (`6 mm` stem from Box 1) + `0.36 mm` Pre-Load-Proof Free Travel:** `SW1` (`SW_CY = +2.80 mm`) sits on a center support pad flanked by `0.40 mm` clipped-leg relief channels so leg burrs can never lift it; `LID_CEIL_Z = 10.85 mm` gives a sturdy `0.49 mm` Ø3.6 mm pusher nub (`0.36 mm` free travel, `0.10 mm` off `SW1` Y), **`2.05 mm` open-air clearance above the XIAO RF shield**, and `2.10 mm` solid bridge to the `CHG1` LED window.
   - **Direct Chest-Center `1034` Haptic (`0.60 mm` floor) + Raised `-Y` `INMP441` Duct:** `1034` sits over `0.60 mm` solid floor directly on the Polar strap center; `INMP441` sits pads-UP on a `Z = 5.45` sealing ring feeding a raised `Z = 4.45..5.15` straight `-Y` acoustic duct (`0.55 mm` solid outer bottom lip).
   - **Short-Margin Wrapped `R1`/`R2` Rails (`19.1 mm` / `20.9 mm`, ZERO separate bus wires):** Unclipped right steel legs of `R1` (**`19.1 mm`** total) and `R2` (**`20.9 mm`** total — safe even for short-lead `1/4 W` kits) wrap into the `0.25 mm` floor grooves to become the unbroken `BAT+` and `GND` rails. Vertical `D1` bridges the exact **`4.23 mm`** span between `BAT+` (`Y = 16.85`) and `Q1-C` (`Y = 12.62`), landing dead-center on both SMA endcaps.

2. **`ArmoryClicker vX-C6 Rev 2` — Wingless Tucked-Bar Enclosure (`50.00 × 42.00 × 12.20 mm`) + 0-DRC JLCPCB Carrier PCB (`40.72 × 36.00 × 0.80 mm`):**
   - **Slices `18.1 mm` off Rev 1's `68.10 mm` wing span** by applying the exact same flush tucked-under straight-strap crossbars + positive-click side snap beads + `"PCB2"` flush inlay.
   - **0-DRC JLCPCB PCB untouched & ready to order (`jlcpcb_c6_carrier/jlcpcb_output/{gerbers.zip,bom_jlcpcb.csv,cpl_jlcpcb.csv}`):** Reuses Seeed Studio XIAO ESP32-C6 (`1.10 mm` back PTH holes under `BAT+`/`BAT-`), 9 JLCPCB SMT parts (7 Basic `$0` fee + 1 Extended `MSM261S4030H0R` top-port I2S mic = `~$3` setup fee total), empty lid, `22.6 × 21.6 mm` (`488 mm²`) paddle (`1.85 mm` RF-can gap), and **only 4 wires Dave solders** (`BAT+`, `BAT-`, `M+`, `M-`).

3. **Flash Studio Printing Presets (Adventurer 5M Pro):**
   - **Filament Preset:** `PETG - Anti-Stringing`
   - **Process Preset:** `PETG - Strength 0.20mm`
   - **Base `P2` Supports:** Enable supports with **`On build plate only` CHECKED** (supports the flat center belly off the PEI bed while leaving the two `1.40 mm` strap-bar tunnels **100% support-free** across the `3.0 mm` bridge!). Empty Lid `P1` prints face-down at `Z = 0` **100% support-free**.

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
| `v7.3` | `Wire` | `30 AWG` FEP + `28 AWG` enamel (ZERO separate bus wire needed — `R1`/`R2` own legs!) | — | On Workbench (`wire-striveday-30awg-fep`, `wire-bntechgo-28awg-magnet`) |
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
| `VBAT` | Unclipped `R1` right leg (**`19.1 mm`** wrapped in `0.25 mm` groove on `0.95 mm` floor = `BAT+` rail): `LiPo+ & XIAO BAT+ → B1`, `1034 M+ → B2`, `D1-K` centered on `B3` | `J_BAT_P` → `U1` PTH `23` → `D1-K`, `J_MOT_P`, `R1` | LiPo `+` / USB-C charge |
| `GND` | Unclipped `R2` right leg (**`20.9 mm`** wrapped in `0.25 mm` groove on `0.95 mm` floor = `GND` rail): `LiPo- & XIAO GND → G1`, `XIAO BAT- → G2`, `Q1-E → G3` (`90°` DN), `MK1 & SW1-G → G4` | `J_BAT_N` → `U1` `13` & PTH `24` → `Q1-S`, `R4`, `SW1`, `R2`, `C1`, `MK1` | Common ground return |
| `ADC_A0` | `R1-L` bent `90°` DOWN in `0.25 mm` floor groove ← `R2-L` (`A0-1`) + `XIAO D0` (`34 mm` 30 AWG FEP cyan, `A0-2`) | `R1`/`R2` mid → `U1` pad `1` | `D0 / GPIO0` (`VBAT/2`) |
| `BTN_D1` | `SW1` bot-left (`S1`) → `XIAO D1` (`18 mm` 30 AWG FEP blue) | `SW1` pins `1/2` → `U1` pad `2` | `D1 / GPIO1` LP wake |
| `I2S_SCK` | `MK1 SCK` → `XIAO D2` (`20 mm` 28 AWG enamel around south arc) | `MK1` pin `6` → `U1` pad `3` | `D2 / GPIO2` I2S clock |
| `I2S_WS` | `MK1 WS` → `XIAO D3` (`22 mm` 28 AWG enamel around south arc) | `MK1` pin `3` → `U1` pad `4` | `D3 / GPIO21` word select |
| `I2S_SD` | `MK1 SD` → `XIAO D4` (`12 mm` 28 AWG enamel direct) | `MK1` pin `7` → `U1` pad `5` | `D4 / GPIO22` serial data |
| `MIC_VDD` | `XIAO D5` → `MK1 VDD` (`12 mm` 28 AWG enamel direct) | `U1` pad `6` → `MK1` pins `4/8` + `C1` | `D5 / GPIO23` sleep gate |
| `HAPTIC_D10` | `XIAO D10` → `H1 (R3-R)` (`36 mm` 30 AWG yellow along backstop) → `R3-L` flat lap-soldered to `Q1-B` | `U1` pad `11` → `R3` → `Q1-G` (+ `R4` `100 kΩ` PD) | `D10 / GPIO18` (`150 ms` min) |
| `MOTOR_MINUS` | `Q1-C` straight continuous bare steel leg (`4.2 mm`) ← `1034 M-` (`M1`, `1.8 mm` open span) + vertical `D1-A` bottom endcap resting directly on `Q1-C` (`M2`) | `Q1-D` → `D1-A` → `J_MOT_N` | Low-side ERM sink + flyback |
