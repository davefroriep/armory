# ArmoryClicker Polar Soap-Bar Pod — Master Engineering Spec (`Rev v7.5.3` Stout Guide Cradles + 45° Gable Mic Duct + Smooth Lid + Parked `vX-C6`, FW `Rev v3.6.2`)

> **Flash Studio Quick-Browse Folder (Pure Printable STEPs Only):** [N:\Documents\Antigravity\Armory Clicker](file:///N:/Documents/Antigravity/Armory%20Clicker) (auto-synced by `scripts/build_armoryclicker_v7_cad.py` alongside `models/`)  
> **Interactive Visual Inspector (`DRC 43`, 8 Views w/ 4× Real-Metal Macro):** [armoryclicker_v7_inspector.html](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/armoryclicker_v7_inspector.html)  
> **Interactive Open-Bench Build & Wiring Guide (`DRC 45`):** [armoryclicker_v7_wiring_guide.html](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/armoryclicker_v7_wiring_guide.html) | [v753_populated_bench.png](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/v753_populated_bench.png) | [v753_discrete_macro.png](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/v753_discrete_macro.png)  
> **Gate 5 BRep Visuals:** [v753_brep_3d.png](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/v753_brep_3d.png) | [v753_internal_mechanics.png](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/v753_internal_mechanics.png) | [pcb_r2_brep_3d.png](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/pcb_r2_brep_3d.png) | [pcb_r2_internal_mechanics.png](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/pcb_r2_internal_mechanics.png)  
> **Archives:** `v4.4` (`archive_v4/`), `v5.3` (`archive_v5/`), `v6.0` (`archive_v6/`), legacy chip-down `vX` (`archive_vx/`).  
> **Live Context:** [clicker.md](../../docs/context/clicker.md) and `python scripts/catalog.py search clicker`.

## Executive Summary

Following a first-principles bottom-up redesign (after `v5.2`/`v6.0` revealed that cramming `~1,765 mm²` of hand-wired parts into the legacy `1,304 mm²` `v1–v4` clamshell forced 3-layer stacking, lid wires, upside-down moving `SW1`, and starved paddle clearance), this revision maintains **one print-ready winged smooth-lid hand-wired build (`v7.5.3`)** and **one parked JLCPCB carrier build (`vX-C6`, queued for `Rev 3` wings)**:

1. **`ArmoryClicker v7.5.3` — Print-Ready Smooth-Lid Winged Convex-Crown Hand-Wired (`63.00 × 41.00 mm` box, `78.20 mm` wing-to-wing × `12.50 mm` thick):**
   - **Stout `1.00 × 1.15 mm` Component Guide Cradles & Rail Channels (`v7.5.3` + Updated `DRC 46`):** Replaced invisible `0.25 mm` floor scratches with squat, unbreakable `1.00 mm`-wide × `1.15 mm`-tall (`1.15:1` ratio) PETG guide rails cradling **`Q1`, `D1`, `R1`, `R2`, `R3` (in its own dedicated lane below `GND` rail), `BAT+` channel, and `GND` channel** so every part drops cleanly into place for gluing/soldering with zero flopping, while keeping everything above `Z = 5.15 mm` 100% open to tweezers & soldering iron (`Check 8i` PASS: `0` fragile tall stalks!). Compatible 100% with Dave's already-printed `v7.5.1` smooth Lid (`0.000000 mm³` collision).
   - **Self-Supporting `45°` Gable Mic Duct & Open-Top Front U-Port (`v7.5.2` Root-Cause Fix — Compatible w/ Existing `v7.5.1` Smooth Lid!):** Raised `INMP441` shelf `5.45 → 6.60 mm` (`2.65 mm` clear below Lid ceiling) so the inner tunnel is a **`3.20 × 1.20 mm` `45°` gable** (`1.00 mm` apex, zero flat-bridge collapse) under **`0.80 mm` (4 solid layers)** of PETG roof, fed by a crisp **`3.20 × 1.20 mm` open-top U-port** through the `-Y` wall (`0.60 mm` solid outer lip, capped dead-flat by the existing smooth Lid at `Z = 5.80 mm`). Enforced by automated per-mm BRep assertions (`>= 1.20 mm` open height, `>= 0.75 mm` solid roof, `>= 0.50 mm` outer lip).
   - **Smooth Clean-Lid Outer Face (`DRC 8` explicit `"smooth"` override):** Removed the `4.2 mm` dovetail text pocket and separate inlay STEP (`armoryclicker_v7_lid.step` prints 100% smooth/flat on PEI with `2,110.4 mm²` bed area, zero PETG micro-lettering drag, and zero color-change pass). Printable STEPs auto-sync to `N:\Documents\Antigravity\Armory Clicker\` for 1-click Flash Studio browsing.
   - **Honest size tradeoff vs. `v6.0` (`48.80 × 38.60 × 14.10 mm` box, `66.90 mm` wings):** The pod box is **`63.0 × 41.0 mm`** (`+37%` face area / `+22%` volume) and **`78.20 mm` wing-to-wing** (`+11.3 mm` wider than `v6.0`), traded explicitly to make the pod **`1.60 mm` thinner**, keep 100% of hand-wired electronics single-layer in the Base with zero lid wires, and clear the `6.00 mm` Polar H10 strap end clip cleanly without weak split bars.
   - **Verified `6.41 mm` Diagonal Polar Clip Ski-Tip Wings (ZERO split-bar weakness, ZERO trapped bar supports):** Unbroken `2.80 × 1.60 mm` flat PEI crossbars (`0.55 mm` skin bevel, `R = 0.55 mm` strap roll) + `4.80 × 32.60 mm` horizontal slots + `2.00 mm × 45°` pod underside entry bevels give a **`6.41 mm` rigid diagonal throat** (`2.90 mm` narrower than naive `81.1 mm` wings). Verified by sweeping a rigid **`6.20 × 32.00 × 20.00 mm` test clip solid at `40°`** through both left & right slots against Base and Mated Lid (`0.000000 mm³` collision).
   - **Gentle Convex Haptic Crown (`+0.00 mm` added height):** A `16.0 mm`-wide flat center plateau (`Z = 2.80 mm`, **`1.20 mm` gap** above `1.60 mm` bars = `~69%` of `1.75 mm` silicone strap) concentrates clamping pressure squarely onto the **`1034` motor's `0.60 mm` solid chest floor**, then arcs smoothly (`R = 330.5 mm`, `< 2°`) up to **`Z = 3.50 mm` (`1.90 mm` gap = `109%` of strap)** at the wing slots for zero strap kinking.
   - **DRC 46 Anti-Fragile Monolithic Chassis & Iron-Safe `0.80–1.25 mm` Open Workroom:** Zero snap-off nubs (`Check 8i` PASS: `0` fragile ribs/posts); all load-bearing walls `>= 1.20 mm`; raised `+0.35 mm` discrete deck (`Z = 4.35`) with `0.25 mm` full-size nests (`D1` `5.40 × 3.20 mm`, `R1–R3` `7.20 × 2.65 mm`, `Q1` `5.00 × 5.00 mm`) over **`0.80–1.25 mm` solid floor**; short **`19.1 mm` (`R1`) / `20.9 mm` (`R2`)** wrapped rails on a `4.23 mm` dead-center SMA span.
   - **All `v7.4` Print-Audit Fixes Retained:** True `DRC 10` slotted `0.46 mm` cantilever side snaps (`Check 8g-snap` PASS, `1.20 mm` Lid wall, relocated `-X` pry dimple `Y = -12.5..-6.5`), `1.90 mm` flush `-Y` USB-C wall (`~0.75 mm` recess, `11.6 × 4.20 mm` 1-pc port, `2.20 mm` front corners), deepened `1.30 mm` under-XIAO trough (`0.90 mm` floor), `0.36 mm` `SW1` free travel (`2.05 mm` RF gap) + `0.25 mm` clipped-leg relief channels (`0.60 mm` floor), and raised `Z = 4.55..5.20` `-Y` `INMP441` duct (`0.65 mm` outer bottom lip).

2. **`ArmoryClicker vX-C6` JLCPCB Carrier — PARKED (Deferred Update Queue Before Printing Enclosure):**
   - **0-DRC Carrier PCB (`jlcpcb_c6_carrier/jlcpcb_output/{gerbers.zip,bom_jlcpcb.csv,cpl_jlcpcb.csv}`):** Untouched & ready to order (`40.72 × 36.00 × 0.80 mm`, 9 SMT parts = 7 Basic + `MSM261S4030H0R`, only 4 wires Dave solders).
   - **WARNING — Do NOT print `vX-C6 Rev 2` enclosure as-is!** Its tucked-under `1.40 mm` strap tunnels cannot pass the `6.00 mm` Polar end clip. If we un-park `vX-C6` into **`Rev 3`**, apply these 6 exact updates from `v7.4`/`v7.5`:
     1. Replace tucked-under bars with `v7.5` unbroken ski-tip side wings (`4.80 × 32.60 mm` slot + `2.00 mm × 45°` entry bevel = **`6.41 mm` diagonal clip throat**, **`65.2 mm` wing-to-wing** — narrower than `v5.2`!).
     2. Add the `v7.5` gentle convex haptic crown (`1.20 mm` center gap under `1034` motor / `1.90 mm` at wing slots, `0.60 mm` flat motor floor).
     3. Thin `-Y` USB-C wall from `2.70 → 1.90 mm` w/ concentric cavity corners (`~0.75 mm` USB-C recess for standard cable collars).
     4. Upgrade side retention to `DRC 10` slotted `0.46 mm` cantilever snap tabs (`Check 8g-snap` PASS, `1.20 mm` Lid backing wall) + relocate `-X` pry dimple clear of the snap tab.
     5. Bump `SW1` free travel from `0.20 → 0.35 mm` (`+0.25 mm` Lid height, `2.10 mm` RF gap).
     6. Bump flush inlay `"PCB2"` → `"PCB3"` and run the 3D `6.20 × 32.0 mm` rigid clip sweep + Gate 4 `Check 8g-snap` & `Check 8i`.

3. **Flash Studio Printing Presets (Adventurer 5M Pro):**
   - **Filament Preset:** `PETG - Anti-Stringing`
   - **Base (`P2`) Process Preset:** **`PETG - Strength Supports 0.20mm`** (prints upright at `Z = 0`; Snug `Rectilinear Grid` bed-only supports with `15%` / `0 mm` PEI footprint for 1-piece plate release + tightened `0.17 mm` Z gap / `0.20 mm` 3-layer interface roof / `25 mm/s` `1.02` flow bridging for fused, non-stringy bottom skin lamination!).
   - **Smooth Lid (`P1`) Process Preset:** **`PETG - Strength 0.20mm`** (prints face-down at `Z = 0`, **100% support-free**, single color — zero text inlay needed).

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
| `v7.5.3` | `P1,P2` | `models/armoryclicker_v7_{lid,base}.step` (mirrored to `N:\Documents\Antigravity\Armory Clicker\`) | 2 | Print (`PETG - Anti-Stringing` + `PETG - Strength Supports 0.20mm` Base / `PETG - Strength 0.20mm` Smooth Lid) |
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
| `HAPTIC_D10` | `XIAO D10` → `H1 (R3-L)` (`24 mm` 30 AWG yellow along backstop) → `R3` (in south cradle below `GND`) → `9 mm` insulated yellow FEP hop over `GND` to `Q1-B` | `U1` pad `11` → `R3` → `Q1-G` (+ `R4` `100 kΩ` PD) | `D10 / GPIO18` (`150 ms` min) |
| `MOTOR_MINUS` | `Q1-C` straight continuous bare steel leg (`4.2 mm`) ← `1034 M-` (`M1`, `1.8 mm` open span) + vertical `D1-A` bottom endcap resting directly on `Q1-C` (`M2`) | `Q1-D` → `D1-A` → `J_MOT_N` | Low-side ERM sink + flyback |
