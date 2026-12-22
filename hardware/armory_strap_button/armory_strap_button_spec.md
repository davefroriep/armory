# ArmoryClicker Polar Soap-Bar Pod — Master Engineering Spec (`Rev v7.5.6` Full-Thickness Tapered Arms + 100% Open-Top Mic U-Trench + Midsection Nubs, FW `Rev v3.6.2`)

> **Flash Studio Quick-Browse Folder (Pure Printable STEPs Only):** [N:\Documents\Antigravity\Armory Clicker](file:///N:/Documents/Antigravity/Armory%20Clicker) (`armoryclicker_v7_base.step`, `armoryclicker_v7_lid.step`, optional 5-min `armoryclicker_support_peel_test.step`)  
> **Interactive Visual Inspector (`DRC 43`, 8 Views w/ 4× Real-Metal Macro):** [armoryclicker_v7_inspector.html](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/armoryclicker_v7_inspector.html)  
> **Interactive Open-Bench Build & Wiring Guide (`DRC 45`):** [armoryclicker_v7_wiring_guide.html](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/armoryclicker_v7_wiring_guide.html) | [v756_populated_bench.png](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/v756_populated_bench.png) | [v756_discrete_macro.png](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/v756_discrete_macro.png)  
> **Gate 5 BRep Visuals:** [v756_brep_3d.png](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/v756_brep_3d.png) | [v756_internal_mechanics.png](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/v756_internal_mechanics.png) | [pcb_r2_brep_3d.png](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/pcb_r2_brep_3d.png) | [pcb_r2_internal_mechanics.png](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/pcb_r2_internal_mechanics.png)  
> **Archives:** `v4.4` (`archive_v4/`), `v5.3` (`archive_v5/`), `v6.0` (`archive_v6/`), legacy chip-down `vX` (`archive_vx/`).  
> **Live Context:** [clicker.md](../../docs/context/clicker.md) and `python scripts/catalog.py search clicker`.

## Executive Summary

Following a first-principles bottom-up redesign (after `v5.2`/`v6.0` revealed that cramming `~1,765 mm²` of hand-wired parts into the legacy `1,304 mm²` `v1–v4` clamshell forced 3-layer stacking, lid wires, upside-down moving `SW1`, and starved paddle clearance), this revision maintains **one print-ready winged smooth-lid hand-wired build (`v7.5.6`)** and **one parked JLCPCB carrier build (`vX-C6`, queued for `Rev 3` wings)**:

1. **`ArmoryClicker v7.5.6` — Print-Ready Smooth-Lid Winged Convex-Crown Hand-Wired (`63.00 × 41.00 mm` box, `78.20 mm` wing-to-wing × `12.50 mm` thick):**
   - **Full-Thickness Straight-Taper Wing Arms (`v7.5.5` Root-Cause Structural Fix — Zero S-Curve, Zero Reverse Taper):** Replaced `v7.5.4`'s `1.13 mm` reverse-tapered underside neck with flat-on-PEI (`Z = 0.00`) side arms that run continuously into the pod corner (`X = +3.50`, `45°` ramp into belly; `264.6 mm²` PEI bed contact) and flare monotonically to full Base body height (**`Z = 0.00..5.48 mm` = `23.0 mm²` solid continuous-XY-grain root**, `~4.8×` cross-sectional area of `v7.5.4`), tapering in one straight `27.0°` line down to `1.60 mm` at the crossbar tip (`0.45 mm` skin bevel, `6.41 mm` rigid diagonal Polar clip throat verified with `6.20 × 32.00 × 20.00 mm` clip sweep @ `40°`, `0.000000 mm³` collision). Enforced permanently by an automated monotonic wing-root cross-section check in `build_armoryclicker_v7_cad.py` and `DRC 46`.
   - **Midsection Body-Cradle Nubs, Open Solder Bays & `R3`/`SW1-G` Insulating Barrier (`v7.5.4` + `DRC 46`):** Replaced full-length solder-blocking walls with **10 short `1.15 mm`-tall midsection body nubs** cradling generous max-spec footprints (`Q1` `5.35 × 5.35 mm`, `D1` `3.30 mm` lane on `3.75 mm` span clearing `Y = 17.50`, `R1–R3` `2.65 mm` lanes, centered `BAT+` keeper @ `Y = 16.50` = `1.00 mm` clear of north snap tongue, `GND` keeper @ `Y = 7.60`) so every component stays put for gluing while leaving **`>= 2.0–2.7 mm` open iron clearance at every joint (`B1–B3, G1–G4, M1–M2, A0, H1`)**. Added a solid **`1.00 × 1.50 mm` PETG insulating barrier** physically isolating `R3-R` from `SW1` top-left `GND` leg (`Y = 5.05`).
   - **100% Grounded `XIAO` Backstop (`0` Floating Cantilevers) & Thickened `SW1` Cradle:** Split the `0.30 mm` under-`XIAO` trough at `Y = 2.625` so it passes through the backstop ONLY inside the `X = 31.20..37.20` wire arch, grounding both pillars solid (`0` floating interior overhangs verified by hardened Gate 4). Thickened `SW1` east wall to `1.50 mm` with twin `0.60 mm`-deep × `1.80 mm`-wide east leg-knee reliefs (`Y = 5.05 / 0.55`).
   - **100% Open-Top Uncollapsible `INMP441` Mic U-Trench (`v7.5.6` Root-Cause Fix — Compatible w/ Existing `v7.5.1` Smooth Lid!):** Eliminated the thin `0.60 mm` bridged tunnel roof (which rounded to 2 layers and tore open in `v7.5.4`) by carving a **100% open-top `2.80 × 1.60 mm` vertical U-trench** (`Z = 4.55..6.15 mm`, zero bridging, zero overhang, visually inspectable off the bed!) between two solid `1.20 mm` sealing walls feeding the `Ø3.00 mm` center basin. The dead-flat bottom of the `INMP441` PCB caps the trench inside the cup (`Z = 6.15 mm`, `+0.76 mm` below hard-pressed Lid paddle; pad-clear `R = 6.60..7.25 mm` perimeter ledge; clean W & SE wire slots), and the existing smooth Lid caps the front `-Y` wall port at `Z = 5.80 mm`.
   - **Reuse Your Existing `v7.5.1` Smooth Lid (`5695.2817 mm³`, Bit-for-Bit Identical!):** Zero Lid geometry changed (`0.000000 mm³` mated collision, `2,110.4 mm²` PEI bed area, `100%` support-free). Obsolete `haptic_coupling_dome.step` retired; added optional 5-minute `26 × 26 mm` **`armoryclicker_support_peel_test.step`** (`0.60 mm` motor-floor swatch) to test PETG support release before committing a Base print.
   - **Honest size tradeoff vs. `v6.0` (`48.80 × 38.60 × 14.10 mm` box, `66.90 mm` wings):** The pod box is **`63.0 × 41.0 mm`** (`+37%` face area / `+22%` volume) and **`78.20 mm` wing-to-wing** (`+11.3 mm` wider than `v6.0`), traded explicitly to make the pod **`1.60 mm` thinner**, keep 100% of hand-wired electronics single-layer in the Base with zero lid wires, and clear the `6.00 mm` Polar H10 strap end clip cleanly without weak split bars.
   - **Gentle Convex Haptic Crown (`+0.00 mm` added height):** A `16.0 mm`-wide flat center plateau (`Z = 2.80 mm`, **`1.20 mm` gap** above `1.60 mm` bars = `~69%` of `1.75 mm` silicone strap) concentrates clamping pressure squarely onto the **`1034` motor's `0.60 mm` solid chest floor**, then arcs smoothly (`R = 330.5 mm`, `< 2°`) up to **`Z = 3.50 mm` (`1.90 mm` gap = `109%` of strap)** at the wing slots for zero strap kinking.
   - **All `v7.4` Print-Audit Fixes Retained:** True `DRC 10` slotted `0.46 mm` cantilever side snaps (`Check 8g-snap` PASS, `1.20 mm` Lid wall, relocated `-X` pry dimple `Y = -12.5..-6.5`), `1.90 mm` flush `-Y` USB-C wall (`~0.75 mm` recess, `11.6 × 4.20 mm` 1-pc port, `2.20 mm` front corners), deepened `1.30 mm` under-`XIAO` trough (`0.90 mm` floor), and `0.36 mm` `SW1` free travel (`2.05 mm` RF gap).

2. **`ArmoryClicker vX-C6` JLCPCB Carrier — PARKED (Deferred Update Queue Before Printing Enclosure):**
   - **0-DRC Carrier PCB (`jlcpcb_c6_carrier/jlcpcb_output/{gerbers.zip,bom_jlcpcb.csv,cpl_jlcpcb.csv}`):** Untouched & ready to order (`40.72 × 36.00 × 0.80 mm`, 9 SMT parts = 7 Basic + `MSM261S4030H0R`, only 4 wires Dave solders).
   - **WARNING — Do NOT print `vX-C6 Rev 2` enclosure as-is!** Its tucked-under `1.40 mm` strap tunnels cannot pass the `6.00 mm` Polar end clip. If we un-park `vX-C6` into **`Rev 3`**, apply these 6 exact updates from `v7.4`/`v7.5`:
     1. Replace tucked-under bars with `v7.5` unbroken ski-tip side wings (`4.80 × 32.60 mm` slot + `2.00 mm × 45°` entry bevel = **`6.41 mm` diagonal clip throat**, **`65.2 mm` wing-to-wing** — narrower than `v5.2`!).
     2. Add the `v7.5` gentle convex haptic crown (`1.20 mm` center gap under `1034` motor / `1.90 mm` at wing slots, `0.60 mm` flat motor floor).
     3. Thin `-Y` USB-C wall from `2.70 → 1.90 mm` w/ concentric cavity corners (`~0.75 mm` USB-C recess for standard cable collars).
     4. Upgrade side retention to `DRC 10` slotted `0.46 mm` cantilever snap tabs (`Check 8g-snap` PASS, `1.20 mm` Lid backing wall) + relocate `-X` pry dimple clear of the snap tab.
     5. Bump `SW1` free travel from `0.20 → 0.35 mm` (`+0.25 mm` Lid height, `2.10 mm` RF gap).
     6. Bump flush inlay `"PCB2"` → `"PCB3"` and run the 3D `6.20 × 32.0 mm` rigid clip sweep + Gate 4 `Check 8g-snap` & `Check 8i`.

3. **Flash Studio Printing Presets (Adventurer 5M Pro — Restart Flash Studio Before Slicing):**
   - **Filament Preset:** `PETG - Anti-Stringing` (updated for gentle low-layer overhang cooling).
   - **Base (`P2`) & Optional 5-Min Peel Swatch Process Preset:** **`PETG - Strength Supports 0.20mm`** (prints upright at `Z = 0`; de-risked PETG bed-only support release over the `0.60 mm` motor floor + clean 1-piece PEI plate peel).
   - **Smooth Lid (`P1`) Process Preset:** **`PETG - Strength 0.20mm`** (prints face-down at `Z = 0`, **100% support-free**, single color — **reuse your existing `v7.5.1` smooth Lid**, zero Lid reprint needed).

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
| `v7.5.6` | `P1,P2` | `models/armoryclicker_v7_{lid,base}.step` + optional `armoryclicker_support_peel_test.step` (mirrored to `N:\Documents\Antigravity\Armory Clicker\`) | 2 | Print (`PETG - Anti-Stringing` + `PETG - Strength Supports 0.20mm` Base / reuse `v7.5.1` Smooth Lid) |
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
| `VBAT` | Unclipped `R1` right leg (**`~19.5 mm`** wrapped `90°` UP & LEFT to `Y=16.50` = `1.00 mm` clear of north snap tongue): `LiPo+ & XIAO BAT+ → B1`, `1034 M+ → B2`, `D1-K` centered on `B3` | `J_BAT_P` → `U1` PTH `23` → `D1-K`, `J_MOT_P`, `R1` | LiPo `+` / USB-C charge |
| `GND` | Unclipped `R2` right leg (**`~20.0 mm`** wrapped `90°` DN & LEFT to `Y=7.60`): `LiPo- & XIAO GND → G1`, `XIAO BAT- → G2`, `Q1-E → G3` (`90°` DN), `MK1 & SW1-G (Y=5.05) → G4` | `J_BAT_N` → `U1` `13` & PTH `24` → `Q1-S`, `R4`, `SW1`, `R2`, `C1`, `MK1` | Common ground return |
| `ADC_A0` | `R1-L` bent `90°` DOWN in wide-open `2.70 mm` bay (`X=50.35`) ← `R2-L` + `XIAO D0` (`34 mm` 30 AWG FEP cyan) | `R1`/`R2` mid → `U1` pad `1` | `D0 / GPIO0` (`VBAT/2`) |
| `BTN_D1` | `SW1` bot-left (`Y=0.55`, `S1`) → `XIAO D1` (`18 mm` 30 AWG FEP blue) | `SW1` pins `1/2` → `U1` pad `2` | `D1 / GPIO1` LP wake |
| `I2S_SCK` | `MK1 SCK` → `XIAO D2` (`20 mm` 28 AWG enamel via SE wire slot) | `MK1` pin `6` → `U1` pad `3` | `D2 / GPIO2` I2S clock |
| `I2S_WS` | `MK1 WS` → `XIAO D3` (`22 mm` 28 AWG enamel via SE wire slot) | `MK1` pin `3` → `U1` pad `4` | `D3 / GPIO21` word select |
| `I2S_SD` | `MK1 SD` → `XIAO D4` (`12 mm` 28 AWG enamel direct via W wire slot) | `MK1` pin `7` → `U1` pad `5` | `D4 / GPIO22` serial data |
| `MIC_VDD` | `XIAO D5` → `MK1 VDD` (`12 mm` 28 AWG enamel direct via W wire slot) | `U1` pad `6` → `MK1` pins `4/8` + `C1` | `D5 / GPIO23` sleep gate |
| `HAPTIC_D10` | `XIAO D10` → `H1 (R3-L)` (`24 mm` 30 AWG yellow along grounded backstop) → `R3` (kept left of `1.00×1.50 mm` PETG barrier!) → `9 mm` insulated yellow FEP hop over `GND` to `Q1-B` | `U1` pad `11` → `R3` → `Q1-G` (+ `R4` `100 kΩ` PD) | `D10 / GPIO18` (`150 ms` min) |
| `MOTOR_MINUS` | `Q1-C` straight continuous bare steel leg (`Y=12.75`) ← `1034 M-` (`M1`) + vertical `D1-A` bottom endcap resting directly on `Q1-C` (`M2`, `3.75 mm` SMA span!) | `Q1-D` → `D1-A` → `J_MOT_N` | Low-side ERM sink + flyback |
