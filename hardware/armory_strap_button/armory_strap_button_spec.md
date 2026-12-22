# ArmoryClicker Polar Soap-Bar Pod — Master Engineering Spec (`Rev v8.0` Dual-Handed `v8r` Right-Chest & `v8l` Left-Chest, FW `Rev v3.6.2`)

> **Flash Studio Quick-Browse Folder (Pure Printable STEPs Only):** [N:\Documents\Antigravity\Armory Clicker](file:///N:/Documents/Antigravity/Armory%20Clicker) (`armoryclicker_v8r_base.step`, `armoryclicker_v8r_lid.step`, `armoryclicker_v8l_base.step`, `armoryclicker_v8l_lid.step`, optional 5-min `armoryclicker_support_peel_test.step`, plus archived `v7` files)  
> **Interactive Visual Inspector (`DRC 43`, 8 Views w/ 4× Real-Metal Macro):** [armoryclicker_v8_inspector.html](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/armoryclicker_v8_inspector.html)  
> **Interactive Dual-Handed Open-Bench Build & Wiring Guide (`DRC 45`):** [armoryclicker_v8_wiring_guide.html](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/armoryclicker_v8_wiring_guide.html) | [v8_populated_bench.png](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/v8_populated_bench.png) | [v8_discrete_macro.png](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/v8_discrete_macro.png)  
> **Gate 5 BRep Visuals:** [v8r_brep_3d.png](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/v8r_brep_3d.png) | [v8r_internal_mechanics.png](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/v8r_internal_mechanics.png) | [v8l_brep_3d.png](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/v8l_brep_3d.png) | [v8l_internal_mechanics.png](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/v8l_internal_mechanics.png)  
> **Archives:** `v4.4` (`archive_v4/`), `v5.3` (`archive_v5/`), `v6.0` (`archive_v6/`), legacy chip-down `vX` (`archive_vx/`), prior `v7.5.8` (`build_armoryclicker_v7_cad.py`).  
> **Live Context:** [clicker.md](../../docs/context/clicker.md) and `python scripts/catalog.py search clicker`.

## Executive Summary

**`ArmoryClicker Rev v8.0` (`v8r` Right Chest & `v8l` Left Chest)** upgrades the proven `v7.5.8` winged convex-crown chassis (`63.00 × 41.00 mm` box, `77.20 mm` wing-to-wing × `12.50 mm` thick) into a matched **left-chest and right-chest pair** where **USB-C ALWAYS points straight DOWN (`-Y`)** to shed sweat by gravity and the **100% open-top uncollapsible `2.40 × 1.50 mm` mic U-trench ALWAYS exits the TOP-INNER short side facing the Polar H10 sternum sensor** (`+X` at `Y = +9.10` on `v8r`, `-X` at `Y = +9.10` on `v8l`). Both pods run the exact same unchanged `FW Rev v3.6.2` firmware.

1. **Dual-Handed Chest Ergonomics (`v8r` Right Chest vs `v8l` Left Chest):**
   - **`v8r` (Right Chest, left of Polar H10 looking at chest):** `USB-C` straight DOWN (`-Y`), top-inner `+X` open-top mic trench (`X = 63.00, Y = +9.10`), `526 mm²` (`21.2 × 24.8 mm`) inboard `+X` living-hinge paddle & upright stationary `SW1` (`6 mm` stem, `60%` lever sweet spot) beside the Polar H10, `LiPo` on the `-X` outboard side.
   - **`v8l` (Left Chest, right of Polar H10 looking at chest):** Exact `Plane.YZ` mirror across `X = 31.50` — `USB-C` straight DOWN (`-Y`), top-inner `-X` open-top mic trench (`X = 0.00, Y = +9.10`), `526 mm²` inboard `-X` living-hinge paddle & `SW1` beside the Polar H10, `LiPo` on the `+X` outboard side.
   - **Exact Non-Mirrored `XIAO` & `2N2222` Engineering:** Because `XIAO ESP32-C6` and `BOJACK 2N2222` cannot be mirrored, `v8r_lid` and `v8l_lid` each cut exact individual `0.40 mm` translucent PETG LED windows (`CHG1` & `D4`, separated from the paddle U-slot by a solid `1.41 mm` 4-perimeter PETG bridge — lids are side-specific, do not swap!). On `v8l`, opening the middle span (`Y = -15.60..+0.55`) of the `XIAO` side rail and widening the recessed `1.30 mm` under-`XIAO` wire trough (`Z = 3.70..5.00`) lets `D0–D5` bottom-pad leads glide flat straight underneath `XIAO` to Bay B, `SW1`, and `MK1` with zero wall collisions. On both sides, `Q1` sits **FLAT FACE UP, LEGS DOWN (`-Y`)** (`E-B-C` left-to-right), and `D1` sits vertically with its **silver `K` stripe AT THE BOTTOM** directly on `R1`'s wrapped `BAT+` rail.
2. **All Proven `v7.5.8` Mechanical Upgrades Preserved Bit-for-Bit on Both Sides:**
   - **Straight `22.0°` Belly-to-Foot Diagonal Wing Arms (`5.41 mm` Clip Throat):** `SLOT_X = 4.30 mm` + `BEVEL_X = 1.10 mm` (`77.20 mm` wing-to-wing), straight underside `(-3.80, 0.00) → (+4.50, 3.35)` w/ smooth `R = 2.50 mm` foot transition radius & `R = 3.60 mm` outer tips (`16` clean `Z=0` crossbar edges, `16.04 mm²` peak at body face, zero backside nub, zero hollow, zero S-curve; verified with rigid `5.20 × 32.0 × 20.0 mm` Polar clip sweep @ `35°`, `0.000 mm³` interference).
   - **100% Open-Top Uncollapsible Mic U-Trench:** `2.40 × 1.50 mm` (`Z = 4.65..6.15 mm` @ `Y = +9.10`, `6.00 mm` clear south of upper wing arm, `1.3+ mm` above Polar strap, clear of overhanging pecs) with zero printed roof or bridging anywhere — capped flat by `INMP441` PCB underside (`Z = 6.15 mm`) inside the cup and the matching smooth Lid outer wall (`Z = 5.80 mm`).
   - **Gentle Convex Haptic Crown & Wide-Open Dual Discrete Bays:** `1.20 mm` center gap on `0.60 mm` solid chest floor under `1034` motor (`100%` on the flat center plateau on both `v8r` and `v8l`) arcing gently to `1.90 mm` at wing slots. Short `1.15 mm` midsection body-cradle nubs (`0.90 mm` wide, `DRC 46` PASS, zero hairline slits) hold `Q1`/`R3` (Bay A top-center) and `D1`/`R1`/`R2` + wrapped `BAT+`/`GND` rails (Bay B bottom-inboard), plus grounded `XIAO` backstop (`0` floating interior overhangs) and `DRC 10` slotted `0.46 mm` cantilever snaps (`SNAP_TAB_CY = -1.50`, `4.55 mm` clear south of the top mic trench).
3. **Flash Studio Printing Presets (Adventurer 5M Pro):**
   - **Filament Preset:** `PETG - Anti-Stringing`
   - **Base (`v8r_base` / `v8l_base`) & Optional 5-Min Peel Swatch:** **`PETG - Strength Supports 0.20mm`** (prints upright at `Z = 0`, bed-only supports).
   - **Smooth Lid (`v8r_lid` / `v8l_lid`):** **`PETG - Strength 0.20mm`** (prints face-down at `Z = 0`, **100% support-free**, pure plastic with zero lid wires).
4. **Parked `vX-C6` JLCPCB Carrier:** 0-DRC carrier PCB (`jlcpcb_c6_carrier/jlcpcb_output/`) remains parked on disk; do NOT print legacy `Rev 2` tucked-bar enclosure without first porting `v8` wings, convex crown, slotted snaps, and `1.90 mm` USB-C wall into `Rev 3`.

---

## Bill of Materials (BOM) — Per `v8r` or `v8l` Pod

| Build | Ref | Component / LCSC | Qty | Inventory Box / Source |
|---|---|---|---|---|
| `v8r/v8l` | `U1` | Seeed Studio XIAO ESP32-C6 | 1 | On Workbench (`FW Rev v3.6.2`, identical binary on both sides) |
| `v8r/v8l` | `BT1` | `LP502030` `250 mAh` LiPo (`4.76 × 19.92 × 30.75 mm`) | 1 | On Workbench |
| `v8r/v8l` | `M1` | `1034` Coin ERM (`Ø10.0 × 3.40 mm`, `>= 150 ms` spin-up) | 1 | On Workbench |
| `v8r/v8l` | `MK1` | `INMP441` I2S MEMS Breakout (`Ø14.0 mm`, `L/R→GND`) | 1 | On Workbench (`audio-inmp441-i2s-mems-mic`) |
| `v8r/v8l` | `SW1` | `6×6 mm` DIP-4 Tactile Switch (**`6 mm` stem height**) | 1 | **Box 1** (`sw-tact-6x6-kit-200`, 20 pcs of 6 mm) |
| `v8r/v8l` | `Q1` | `BOJACK 2N2222` NPN (`TO-92`, bench `E-B-C` flat legs down) | 1 | On Workbench (`semi-bojack-2n2222-npn-200`) |
| `v8r/v8l` | `D1` | `SMA` `ES1J`/`M7` Diode (`DO-214AC`, Black=`K` @ `~0.55 V`) | 1 | On Workbench (`semi-sma-diode-kit-200`) |
| `v8r/v8l` | `R1,R2,R3` | `2× 220 kΩ`, `1× 330 Ω` `1/4 W` Metal Film Resistors | 3 | On Workbench (`res-allecin-025w-50val-kit`) |
| `v8r/v8l` | `Wire` | `30 AWG` FEP + `28 AWG` enamel (`R1`/`R2` own legs form `BAT+`/`GND` rails) | — | On Workbench (`wire-striveday-30awg-fep`, `wire-bntechgo-28awg-magnet`) |
| `v8r` | `P1r,P2r` | `models/armoryclicker_v8r_{lid,base}.step` (Right Chest) | 2 | Print (`PETG - Anti-Stringing` + `PETG - Strength Supports 0.20mm` Base / `PETG - Strength 0.20mm` Lid) |
| `v8l` | `P1l,P2l` | `models/armoryclicker_v8l_{lid,base}.step` (Left Chest) | 2 | Print (`PETG - Anti-Stringing` + `PETG - Strength Supports 0.20mm` Base / `PETG - Strength 0.20mm` Lid) |
| `vX-C6` | `PCB` | Parked `jlcpcb_c6_carrier/jlcpcb_output/gerbers.zip` (`0.80 mm` FR-4, 9 SMT) | 1 | Parked (0 DRC violations; queued for `Rev 3` winged enclosure before printing) |

---

## Consolidated Electrical Netlist & Wire Cut Lengths (`DRC 16`)

| Net Name | `v8r` (Right Chest) Open-Bench Path | `v8l` (Left Chest) Open-Bench Path | MCU Pin / Role |
|---|---|---|---|
| `VBAT` | Unclipped `R1` outer leg (`~18 mm`) wrapped `90°` DN & inward along `Y=-17.55` (`B1`: `LiPo+` `36 mm` & `XIAO BAT+` `26 mm`; `B2`: `1034 M+` `30 mm`; `B3`: `D1-K` bottom endcap) | Mirrored Bay B `BAT+` rail (`Y=-17.55`; `B1`: `LiPo+` `36 mm` & `XIAO BAT+` `26 mm`; `B2`: `1034 M+` `30 mm`; `B3`: `D1-K` bottom endcap) | LiPo `+` / USB-C charge |
| `GND` | Unclipped `R2` outer leg (`~18 mm`) wrapped `90°` UP & inward along `Y=-8.85` (`G1`: `LiPo-` `34 mm` & `XIAO GND` `22 mm` under trough; `G2`: `XIAO BAT-` `20 mm` & `SW1` top-inner `10 mm`; `G3`: `Q1-E` `22 mm` & `MK1 GND` `22 mm`) | Mirrored Bay B `GND` rail (`Y=-8.85`; `G1`: `LiPo-` `34 mm` & `XIAO GND` `6 mm` direct!; `G2`: `XIAO BAT-` `20 mm` & `SW1` top-inner `10 mm`; `G3`: `Q1-E` `22 mm` & `MK1 GND` `22 mm`) | Common ground return |
| `ADC_A0` | `R1` inner leg bent `90°` UP onto `R2` inner leg (`A0`, `X=50.35`) ← `XIAO D0` (`14 mm` 30 AWG cyan direct) | Mirrored `A0` (`X=12.65`) ← `XIAO D0` (`28 mm` 30 AWG cyan soldered flat on bottom pad, glides straight through `1.30 mm` under-XIAO trough!) | `D0 / GPIO0` (`VBAT/2`) |
| `BTN_D1` | `SW1` bot-inner leg (`Y=-5.90`, `S1`) → `XIAO D1` (`14 mm` 30 AWG blue direct) | `SW1` bot-inner leg (`Y=-5.90`, `S1`) → `XIAO D1` (`26 mm` 30 AWG blue flat under XIAO trough!) | `D1 / GPIO1` LP wake |
| `I2S_SCK` | `MK1 SCK` → `XIAO D2` (`26 mm` 28 AWG enamel via W/SW mic slot) | `MK1 SCK` → `XIAO D2` (`38 mm` 28 AWG enamel flat under XIAO trough!) | `D2 / GPIO2` I2S clock |
| `I2S_WS` | `MK1 WS` → `XIAO D3` (`24 mm` 28 AWG enamel via W/SW mic slot) | `MK1 WS` → `XIAO D3` (`36 mm` 28 AWG enamel flat under XIAO trough!) | `D3 / GPIO21` word select |
| `I2S_SD` | `MK1 SD` → `XIAO D4` (`18 mm` 28 AWG enamel via W/SW mic slot) | `MK1 SD` → `XIAO D4` (`32 mm` 28 AWG enamel flat under XIAO trough!) | `D4 / GPIO22` serial data |
| `MIC_VDD` | `XIAO D5` → `MK1 VDD` (`18 mm` 28 AWG enamel via W/SW mic slot) | `XIAO D5` → `MK1 VDD` (`32 mm` 28 AWG enamel flat under XIAO trough!) | `D5 / GPIO23` sleep gate |
| `HAPTIC_D10` | `XIAO D10` → `R3-L` (`24 mm` 30 AWG yellow up left of XIAO & along backstop) → `R3-R` → `6 mm` yellow jumper to `Q1-B` (mid leg) | `XIAO D10` → `R3-R` (`14 mm` 30 AWG yellow straight up left of XIAO!) → `R3-L` → `6 mm` yellow jumper to `Q1-B` (mid leg) | `D10 / GPIO18` (`150 ms` min) |
| `MOTOR_MINUS` | `Q1-C` (right leg, `Y=+8.0..+11.8`): `1034 M-` (`M1`, `8 mm`) + pink `24 mm` wire (`M2`) down corridor to `D1-A` (top endcap) | `Q1-C` (right leg — **right beside 1034 on `v8l`!**): `1034 M-` (`M1`, `6 mm`) + pink `24 mm` wire (`M2`) down corridor to `D1-A` (top endcap) | Low-side ERM sink + flyback |
