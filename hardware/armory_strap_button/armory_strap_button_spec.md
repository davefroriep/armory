# ArmoryClicker Polar Soap-Bar Pod — Master Engineering Spec (`Rev v5.3` — Flat Paddle Underside / No `y_rib`, 80% Straight-Strap Bridge & Eased Wings, FW `Rev v3.6.1`)

> **Visual Inspector (`DRC 43`):** [armoryclicker_v5_inspector.html](file:///C:/Users/davef/.gemini/antigravity/brain/2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb/armoryclicker_v5_inspector.html) *(interactive pan-and-zoom `DRC 42` wiring blueprint + 3D BRep renders)*  
> **Audio, Radio & Decision Ledger:** See [clicker.md](../../docs/context/clicker.md), [ARMORY_CLICKER_MASTER_REFERENCE.md](../../docs/ARMORY_CLICKER_MASTER_REFERENCE.md), and `python scripts/catalog.py search clicker`. *(Archived `v4.4` STEPs live in `hardware/armory_strap_button/archive_v4/`; `vX` JLCPCB concept lives in `archive_vx/`.)*

## Executive Summary

**ArmoryClicker (`Rev v5.3`)** removes `P1`'s `0.80 mm` underside paddle **`y_rib`** (which collided with the XIAO ESP32-C6 metal RF shield can in bench fitment — leaving a flat `1.75 mm` paddle ceiling with **`2.51–2.71 mm` clear height** above the XIAO PCB) and keeps all `v5.2` shell features (**`1.40 mm` `80%` straight-through strap gap**, `Z = 0..1.60 mm` flat crossbars, `Z = 3.00 mm` pod belly, `14.10 mm` mated, smooth **`R = 18.3 mm` ski-tip swept side rails**, continuous **`0.55 mm` × 45° skin-side crossbar bevels**, **`R = 2.40 mm` rounded wing tips**, **`R = 0.55 mm` strap-top roll**, **`R = 0.60 mm` rail-top rounding**, and full-radius **`R = 2.00 mm` rounded haptic pod belly**):

1. **Part 1 — `P1` Front Housing (`models/armoryclicker_v5_front.step`, prints face-down at `Z = 0`, `6.06 mm` tall):** Identical print height (`6.06 mm`), **flat `1.75 mm` paddle underside (`y_rib` removed for XIAO RF shield can clearance)**, single `MK1` `INMP441` cup (`45°` `A2` snorkel), components-UP `XIAO ESP32-C6` (`CHG1`/`D4` `0.40 mm` front LED windows; 1-piece `11.00 × 4.00 mm` `-Y` USB-C stadium), upside-down `SW1`, `LP502030` LiPo, `22.80 × 21.60 mm` paddle (`0.34 mm` slit + `0.60 mm` 3-layer straps), empty `20 × 15 × 3.5 mm` `+Y` wire-sweep void, and 3-line `42°` flush inlay pocket **`"ARMORY"` / `"CLICK"` / `"V5.3"` (`3.9 mm`)**.
2. **Part 1B — `P1_TEXT` Flush Inlay (`models/armoryclicker_v5_front_text_inlay.step`, prints face-down `Z = 0.00–0.40 mm`):** Optional 2-color `42°` dovetail inlay (`"ARMORY / CLICK / V5.3"`) + `0.20 mm` alignment ring (`0.000 mm` center match).
3. **Part 2 — `P2` Winged Chest Backplate (`models/armoryclicker_v5_backplate.step`, prints chest-down at `Z = 0` w/ build-plate supports, `11.70 mm` tall):** Flush `66.90 mm` Polar strap wings with **only the 2 outer crossbars touching `Z = 0`** (`Z = 0.00–1.60 mm`, continuous `0.55 mm` × 45° skin-side bevel, `R = 2.40 mm` rounded wing tips, `R = 0.55 mm` strap-top roll), **smooth `R = 18.3 mm` ski-tip swept side rails** (`R = 0.60 mm` rail-top rounding, **zero** chest-poking feet at `X = 7.50 / 41.30`), **elevated `Z = 3.00 mm` pod belly** (**`1.40 mm` uniform straight-through strap gap = `80%` of `1.75 mm` Polar silicone strap**), **full-radius `R = 2.00 mm` rounded pod bottom** (min wall `1.22 mm` to cavity / `1.25 mm` to motor pocket; zero bottom chamfer or ramps!), solid unbroken `+Y` tongue, `9.0 mm` `DIV1` book-hinge notch, `SW1` post (`0.24 mm` free travel), and open-bench low-rail Bay 2 cradles:
   - `M1` `1034` (`10 × 3.4 mm`) coin motor (`0.60 mm` floor, **wide `6.0 mm` `+Y` runway** straight into the `2.80 mm` junction plaza)
   - `Q1` `BOJACK 2N2222` `TO-92` **laid flat** (`0.40 mm` recess → `Z = 0.60..4.20 mm`, `>= 0.84 mm` clear under `XIAO`, leads `+X`)
   - `D1` **`SMA` (`DO-214AC`) diode (`ES1J` / `ES1D` / `M7`)** (`5.60 × 3.20 mm` open-ended cradle, pre-soldered pigtails)
   - `R3` `330 Ω` (`9.80 × 2.60 mm`, clear of `xiao_backstop_l` & `xiao_shelf_r`)
   - `R1` & `R2` `220 kΩ` (vertical `9.20 × 2.70 mm` in open North Bay right beside `DIV1` book-hinge notch)
4. **Only 4 Flexible `30 AWG` FEP Seam Leads (`BAT+`, `GND`, `D10`, `D0`):** Open `P1` and `P2` side-by-side like a book, solder the 4 color-coded leads across the wide `DIV1` notch, test everything over USB-C, and close `P2` onto `P1` — wires sweep freely into the empty `+Y` Bay 1 void with zero folding under the `XIAO`.

---

## 1. What Changed from `v4.4` → `v5.0` (7 Fixes + Single-Mic Consolidation)

| Area | `v4.4` Issue | `v5.0` Fix |
|---|---|---|
| **Mics & RF** | Dual-mic `MK2` (`0/22` NLMS wins in `D052`, `0/78` live clips; `-75..-77 dBm` stereo stalls) | **Single-Mic `MK1` only.** Halves Wi-Fi TX (`32 KB/s`), doubles ring pre-roll (`2.048 s`), removes `5` jumpers, seals `+Y` tongue, opens `20 × 15 × 3.5 mm` wire-sweep void |
| **Motor Wire Exit** | `R1` south wall (`Y = -3.60`) blocked motor wire notch (`Y = -3.90`) | **Wide `6.0 mm` `+Y` collar notch** opens onto `2.00 mm` floor runway straight into `2.80 mm` open junction plaza |
| **`D1` Diode Cradle** | `5.0 × 2.3 mm` `DO-35` trough could not fit `SMA` diode | **`5.60 × 3.20 mm` `SMA` (`DO-214AC`) open-ended cradle** (`Z = 1.00` floor-level exits) for `ES1J`/`ES1D`/`M7` |
| **`R3` (`330 Ω`)** | South slot exited into `7.20 mm` `xiao_backstop_l` | Moved to **`X = 29.40..39.20, Y = +2.10..+4.70`** (`0.90 mm` clear of backstop L, `2.40 mm` clear of shelf R) |
| **`Q1` (`2N2222`)** | Standing "legs UP" hit `Z = 8.1–9.1 mm` near `SW1` & flexing paddle | **Laid flat** in `0.40 mm` recess (`Z = 0.60..4.20 mm`), leads `+X` into junction plaza (`>= 0.84 mm` under `XIAO`) |
| **Resistors (`R1–R3`)** | `8.60 mm` closed troughs cramped `1/4 W` lead bends | **`9.20–9.80 mm` open-ended cradles** with low `1.50 mm` locating rails |
| **LiPo & Strap Bridge** | `7.20 × 2.80 mm` ramp + `4.0 mm` S-bend stressed silicone strap & risked airgap; `v5.1` left 4 sharp rail feet | **80% Straight-Strap Bridge (`v5.2`):** flat `Z = 0..1.60 mm` crossbars (`0.55 mm` bevel) + elevated `Z = 3.00 mm` pod (**`1.40 mm` clear gap = `80%` of `1.75 mm` Polar silicone strap**) + **`R = 18.3 mm` ski-tip swept wings** (zero chest feet!) + **`R = 2.00 mm` rounded belly** (`14.10 mm` mated) |
| **FDM Quantization** | `0.08 mm` `SW1` gap & `0.70 mm` hinge rounded by `0.20 mm` layers | **`0.24 mm` `SW1` free travel (`Z = 7.00 mm` post / `+4.00` above `POD_Z0`)** & **`0.60 mm` (3-layer) living hinge** |

---

## 2. Mechanical Envelope & Key Clearances (`14.10 mm` Mated Height, `POD_Z0 = 3.00 mm`)

- **Pod Footprint:** `48.80 mm (L) × 38.60 mm (W) × 14.10 mm (H)` (`66.90 mm` wing-to-wing; `POD_Z0 = 3.00 mm`, `FLOOR_Z = 4.00 mm`, `H_SHELF = 8.50 mm`, `TONGUE_H = 3.20 mm`, `LID_CEIL_Z = 12.35 mm`, `ROOF_T = 1.75 mm`).
- **80% Straight-Strap Bridge & Eased Wings (`P2`):** `WING_EXT = 9.05 mm`, `32.60 × 6.05 mm` buckle slot, **flat `Z = 0.00..1.60 mm` crossbars ONLY touching `Z = 0`** (`0.55 mm` × 45° skin-side bevel, `R = 2.40 mm` wing tips, `R = 0.55 mm` strap-top roll), **`1.40 mm` uniform clear gap (`80%` of `1.75 mm` Polar silicone strap)** under the **`R = 2.00 mm` full-radius rounded pod belly** (no bottom chamfer, no strap ramps). Wing side rails (`|Y| >= 16.30`) sweep smoothly up along an **`R = 18.3 mm` ski-tip arc** from `(-6.05, 0.00)` to `(6.50, 5.00)` (zero abrupt chest feet at `X = 7.50 / 41.30`).
- **Unbroken Sweat-Sealed `+Y` Tongue:** Smooth `1.45 mm` barb-free slip tongue (`0.12 mm` radial clearance) with `-Y` `MK1` corner notch ONLY.
- **Single `MK1` Cup (`P1`):** `(13.80, -7.90)`, `Ø14.40 mm` cup, `seal_z0 = 8.60 mm`, `cup_z0 = 7.75 mm` (`0.85 mm` rim for easy pad soldering), `45°` `-Y` snorkel exiting `(1.90, -17.40)`.
- **Front-Facing `XIAO ESP32-C6` & `SW1` (`P1`):** South ceiling piers (`Y <= -8.20 mm`, `Z = 6.64..10.10 mm`), front `0.40 mm` `CHG1`/`D4` windows, 1-piece `11.00 × 4.00 mm` `-Y` USB-C stadium at `Z = 8.27 mm`, upside-down `SW1` U-cradle at `(38.60, +10.90)` over `P2`'s fixed `Ø4.0 mm` post (`Z = 4.00 mm`, `0.24 mm` free travel).
- **Open-Bench `P2` Cradles (`RAIL_W = 0.80 mm`, `RAIL_TOP_Z = 2.50 mm`):**
  - `M1` `1034` motor: `Ø10.60 mm` @ `(35.21, -10.90)`, `0.60 mm` floor, `6.0 mm` wide `+Y` runway (`X = 32.21..38.21`).
  - `Q1` `2N2222` flat: `X = 26.80..31.60, Y = -3.80..+1.00`, floor `Z = 0.60 mm` (`0.40 mm` recess), leads `+X` into `2.80 mm` open junction plaza.
  - `D1` `SMA` (`DO-214AC`): `X = 34.40..40.00, Y = -2.80..+0.40`, floor `Z = 1.00 mm`, open `-X`/`+X` ends.
  - `R3` `330 Ω`: `X = 29.40..39.20, Y = +2.10..+4.70`, floor `Z = 1.00 mm`, open `-X`/`+X` ends.
  - `R1` / `R2` `220 kΩ`: `X = 28.80..31.50` & `32.30..35.00, Y = +6.40..+15.60`, open `-Y`/`+Y` ends, `1.90 mm` book-hinge gutter on `-X`.

---

## 3. Open-Book Bench Assembly Workflow

1. **Bench Pre-Assembly (Before Touching Plastic):**
   - **Check `BOJACK 2N2222` pinout:** Facing the flat plastic face with legs pointing **toward `+X`** (down/right on your bench), put a multimeter in diode mode with **Red on Base (`B`, middle leg)**: the leg reading **higher Vf (~5–20 mV) is Emitter (`E`)**, the **lower leg is Collector (`C`)** — flip flat face down if `C/E` are swapped.
   - **Pre-solder `SMA` (`ES1J` / `ES1D` / `M7`) diode pigtails:** Tape the diode upside-down on Kapton/blue tape, tin both big flat end-tabs, and tack two `20 mm` offcut resistor leads (or `30 AWG` FEP pigtails) straight onto the ends. **Mark the banded cathode end (`+` / `BAT+` / `Motor+`)!**
   - **Snip `+X` legs off `SW1`** (`6×6 × 5.1 mm` tactile switch from `Box 1` `HiLetgo` kit).
2. **`P1` Front Housing (Sub-Assembly #1 — 100% Testable Alone):**
   - Seat **`MK1`** (`L/R → GND`) port-down into the single `-Y` cup; verify pads face `+Z`.
   - Pre-solder `D2, D3, D4, D5` (`28 AWG` enamel) + `GND` (`30 AWG`) onto `XIAO`, drop `XIAO` components-down onto the south piers feeding wires through the `-12.2..-9.2` `DIV1` slot, and solder to `MK1`.
   - Bond upside-down `SW1` flat into `P1`'s 3-wall U-cradle (`-X` legs out) and run `D1` & `GND` (`30 AWG`) across the open `+Y` corridor.
   - Drop `LP502030` flat into Bay 1, solder `BAT+`/`BAT-` (`30 AWG`), plug in USB-C, and verify mic, switch, LEDs, and Wi-Fi before touching `P2`.
3. **`P2` Chest Backplate (Sub-Assembly #2 — Zero Tight-Wall Wrestling):**
   - Bed `1034` motor baseplate-down into `Ø10.60 mm` pocket (keep factory thin acrylic tape or smear 2-part epoxy — avoid liquid CA near motor) with leads straight out the `6.0 mm` `+Y` runway.
   - Drop **flat `Q1`** (leads `+X`), **pre-pigtailed `D1`** (**banded cathode toward `+X`**), **`R3` (`330 Ω`)**, and **`R1`/`R2` (`220 kΩ`)** into their low-rail open-ended cradles.
   - Solder the **`2.80 mm` open junction plaza**: `Motor-` + `Q1 Collector` + `D1 Anode (unbanded)`. Connect `Motor+` + `D1 Cathode (banded)` straight north along the east wall to `BAT+` (`R1` north end). Connect `Q1 Base` to `R3` east end, `Q1 Emitter` to `GND` (`R2` north end), and tie `R1` + `R2` south ends together (`D0` midpoint).
4. **Open-Book Final Join (Only 4 Wires!) & Seal:**
   - Lay `P1` and `P2` side-by-side open like a book. Solder the **4 `30 AWG` FEP seam wires** (`BAT+`, `GND`, `D10`, `D0`) across the wide `9.0 mm` `DIV1` book-hinge notch.
   - Smoke-test over USB-C: check `1×` click (`TICK` haptic), `Hold` (`VOICE_READY` buzz), `/api/haptic` (`error`), `/api/mic/level`, and battery voltage on `A0`.
   - Close `P2` onto `P1` (the 4 wires sweep straight into the empty `+Y` Bay 1 void!), dry-fit verify crisp `SW1` click + USB-C plug fit, then wick thin/medium CA around the perimeter slip seam.

---

## 4. Bill of Materials (BOM)

| Ref | Component | Qty | Dimensions / Rating | Inventory Box / Sourcing |
|---|---|---|---|---|
| `D1` | **`SMA` (`DO-214AC`) Diode (`ES1J` / `ES1D` / `M7`)** | 1 | `~4.5–5.2 × 2.6–2.8 × 2.1–2.3 mm`, `1 A` flyback | **`On Workbench`** (`semi-sma-diode-kit-200`, 200-pc kit) |
| `Q1` | **`BOJACK 2N2222` NPN Transistor (`TO-92`)** | 1 | `4.6 × 3.6 × 4.6 mm`, `60 V / 0.8 A` (mounted **flat**) | **`On Workbench`** (`semi-bojack-2n2222-npn-200`, 200 pcs) |
| `R1, R2` | **`220 kΩ` `1/4 W` ±1% Metal Film Resistor** | 2 | `~6.3 × Ø2.4 mm` axial (`VBAT/2` divider) | **`On Workbench`** (`res-allecin-025w-50val-kit`) |
| `R3` | **`330 Ω` `1/4 W` ±1% Metal Film Resistor** | 1 | `~6.3 × Ø2.4 mm` axial (`~8 mA` `D10` base limit) | **`On Workbench`** (`res-allecin-025w-50val-kit`) |
| `MK1` | **EC Buying `INMP441` I2S MEMS Mic Breakout** | 1 | `Ø14.0 × ~2.3 mm` (`L/R → GND`, Left slot) | **`On Workbench`** (`audio-inmp441-i2s-mems-mic`, ~1–2 left) |
| `SW1` | **HiLetgo `6×6 mm` DIP-4 Tactile Switch (`5 mm` stem)** | 1 | `6.05 × 6.05 × 5.11 mm` (snip `+X` legs) | **`Box 1`** (`sw-tact-6x6-kit-200`, ~195–200 pcs) |
| `W_FEP` | **Striveday `30 AWG` Stranded FEP Teflon Wire** | 8 pcs | `~0.60–0.68 mm` OD, `200 °C` (5 colors) | **`On Workbench`** (`wire-striveday-30awg-fep`) |
| `W_EN` | **BNTECHGO `28 AWG` Enameled Magnet Wire** | 4 pcs | `0.31 mm` solid Cu, `155 °C` (`D2–D5` under-C6) | **`On Workbench`** (`wire-bntechgo-28awg-magnet`) |
| `M1` | **Coin ERM Vibration Motor (`1034`)** | 1 | `Ø10.0 × 3.4 mm`, `3 V` DC (`~70–90 mA`) | Check drawer / Amazon (`B0B4SMWM52`, `$5.99/10`) |
| `U1` | **Seeed Studio XIAO ESP32-C6** | 1 | `20.96 × 17.78 × 4.53 mm` (`FW Rev v3.6.1`) | Parts drawer / Seeed (confirm on hand) |
| `BT1` | **3.7 V `LP502030` LiPo Pouch w/ PCM** | 1 | `250 mAh`, `4.76 × 19.92 × 30.75 mm` | Parts drawer (flat in Bay 1) |
| `P1` | **`models/armoryclicker_v5_front.step`** | 1 | `48.80 × 38.60 × 6.06 mm` (`14.10` mated) PETG | Printed face-down `Z = 0` |
| `P1_TEXT` | **`models/armoryclicker_v5_front_text_inlay.step`** | 0 / 1 | `0.40 mm` 2-layer `42°` inlay + `0.20 mm` align ring | Optional Print #1 (Blue PETG or White PLA) |
| `P2` | **`models/armoryclicker_v5_backplate.step`** | 1 | `66.90 × 38.60 × 11.70 mm` printed PETG | Printed chest-down `Z = 0` w/ supports |
| `P3` | **`models/armoryclicker_v5_haptic_coupling_dome.step`** | 0 / 1 | `Ø10.40 × 0.90 mm` optional exterior dome | Printed flat `Z = 0` |

---

## 5. Consolidated Electrical Netlist & Wire Cut Lengths (`Rev v5.0`, `DRC 16`)

Longest single run: **`BAT+_SEAM` = `45 mm`** (incl. `+5 mm` strip/snip excess per `DRC 16`).

| Net Name | From | To | Wire Type | Zone | Cut Length | MCU GPIO / Role |
|---|---|---|---|---|---|---|
| `BAT+` | `BT1 (+ Red PCM)` | `U1 (BAT+)` | `30 AWG` FEP Red | `P1` Bay 1 | **`28 mm`** | LiPo `+` / USB-C charge |
| `BAT+_SEAM` | `U1 (BAT+)` / `BT1+` (`P1`) | `R1 (+Y)` + `D1 (Cathode)` / `M1+` (`P2`) | `30 AWG` FEP Red | Book-hinge | **`45 mm`** | Motor + divider `+V` rail |
| `BAT-` / `GND` | `BT1 (- Blk PCM)` | `U1 (BAT-)` & `U1 (GND)` | `30 AWG` FEP Blk | `P1` Bay 1 | **`28 mm`** | LiPo ground return |
| `GND_SEAM` | `U1 (GND)` (`P1`) | `R2 (+Y)` & `Q1 (Emitter)` (`P2`) | `30 AWG` FEP Blk | Book-hinge | **`42 mm`** | Divider + NPN Emitter GND |
| `DIV_D0` | `R1+R2 (-Y Midpoint)` (`P2`) | `U1 (D0 / GPIO0)` (`P1`) | `30 AWG` FEP Cyan | Book-hinge | **`40 mm`** | `VBAT/2` battery ADC sense |
| `HAPTIC_D10` | `U1 (D10 / GPIO18)` (`P1`) | `R3 (-X)` (`P2`) | `30 AWG` FEP Yellow | Book-hinge | **`36 mm`** | Haptic pulse trigger (`Rev v3.6.1`) |
| `HAPTIC_BASE` | `R3 (+X)` | `Q1 (2N2222 Base)` | `30 AWG` / lead | `P2` mid-bay | **`14 mm`** | Limits `D10` drive to `~8 mA` |
| `HAPTIC_COL` | `Q1 (Collector)` | `M1 (Motor-)` + `D1 (Anode)` | Factory + pigtail | `P2` plaza | **`10 mm`** | Low-side ERM sink + flyback |
| `BTN1_D1` | `U1 (D1 / GPIO1)` | `SW1 (-X Upper Leg)` | `30 AWG` FEP Blue | `P1` `+Y` slot | **`34 mm`** | LP-GPIO Wake (`LOW`) + `INPUT_PULLUP` |
| `GND_SW` | `U1 (GND)` | `SW1 (-X Lower Leg)` | `30 AWG` FEP Blk | `P1` `+Y` slot | **`34 mm`** | Switch ground return |
| `MIC_3V3` | `U1 (D5 / GPIO23)` | `MK1 (VDD)` | `28 AWG` Enamel | `P1` under-C6 | **`28 mm`** | `PIN_MIC_PWR` (`0 µA` sleep cut) |
| `MIC_GND` | `U1 (GND)` | `MK1 (GND + L/R shunt)` | `30 AWG` FEP Blk | `P1` `DIV1` | **`25 mm`** | I2S GND + Left slot select |
| `MIC_SCK` | `U1 (D2 / GPIO2)` | `MK1 (SCK)` | `28 AWG` Enamel | `P1` under-C6 | **`34 mm`** | I2S Bit Clock (`16 kHz`) |
| `MIC_WS` | `U1 (D3 / GPIO21)` | `MK1 (WS)` | `28 AWG` Enamel | `P1` under-C6 | **`32 mm`** | I2S Word Select |
| `MIC_SD` | `U1 (D4 / GPIO22)` | `MK1 (SD)` | `28 AWG` Enamel | `P1` under-C6 | **`30 mm`** | I2S Serial Data |

---

## 6. Flash Studio Slicer Profiles (`Flashforge Adventurer 5M Pro`)

`P1` (`armoryclicker_v5_front.step`), `P1_TEXT` (`armoryclicker_v5_front_text_inlay.step`), and `P3` (`armoryclicker_v5_haptic_coupling_dome.step`) print flat at `Z = 0.00 mm` with **Supports OFF**. `P2` (`armoryclicker_v5_backplate.step`) prints with its two eased skin-side crossbars **flat on the `Z = 0.00 mm` PEI plate** and uses **Tree (auto) → On build plate only** under the elevated `Z = 3.00 mm` rounded pod belly and swept ski-tip rails (hidden behind the strap when worn — zero support scars touch skin!).

- **Single-Color `P1`, `P3` (or Print #2 Black PETG `P1`):** **`PETG - Anti-Stringing`** + **`PETG - Strength 0.20mm`** (Supports OFF).
- **Optional Two-Print #1 Flush Inlay (`P1_TEXT`):**
  - *Blue PETG:* **`PETG - Anti-Stringing`** + **`PETG - Normal 0.20mm`**
  - *White PLA:* **`PLA - White Anti-Warp`** + **`PLA - Normal 0.20mm`**
  - *Between Print #1 & #2:* Leave outer alignment ring on plate, keep bed hot (`70 °C`), Auto-Leveling OFF, `0.8 mm` Z-hop on Print #2.
- **`P2` (`armoryclicker_v5_backplate.step`):** **`PETG - Anti-Stringing`** + **`PETG - Strength 0.20mm`** (Tree supports on build plate only).

---

## 7. Firmware `Rev v3.6.1` Highlights (`hardware/armory_strap_button/PlatformIO/`)

- **Hardware-Timed Haptic Driver (`include/haptic.h`, `PIN_HAPTIC = 18` / `D10`):** Uses **`esp_timer`** one-shot callbacks (stops buzzing on the exact millisecond even during blocking Wi-Fi/HTTP/LED/ESP-NOW loops — zero stuck-on rumble into `MK1`!). ERM spin-up tuned patterns: `1× check` (`TICK`, `75 ms`), `2× record` (`DOUBLE_TICK`, `60/75/60 ms`), `3× undo` (`TRIPLE_TICK`, `55/70/55/70/55 ms`), `Hold voice` (`VOICE_READY`, `85 ms`), `CONFIRM` (`75 ms`), `ERROR` (`140/80/140 ms`), plus `POST /api/haptic` (`ms` clamped `20–300 ms`), custom `Pulse ms` input, and NVS `haptic_en` toggle on pod `web_ui.h`.
- **Deep-Sleep Leak Clamp & Wake Clear (`enterDeepSleep()` + `setup()`):** Calls `haptic.stop()` before battery sampling, clamps `GPIO18` with `sleepHpPad(PIN_HAPTIC, GPIO_PULLDOWN_ONLY)`, and clears `SLP_SEL` on wake via `PIN_HAPTIC` in `setup()` (`<0.3%/day` sleep target preserved; verified via RISC-V ELF disassembly + `esp_timer_start_once` symbol check in `stress_test_clicker.py`).
- **Auto-Sync w/ OptiPlex:** `armory_cam_server.py` reads `FW_REVISION = "Rev v3.6.1"` directly from `pins_config.h`.
