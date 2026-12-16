# Armory Ceiling Mic Drop — Master Engineering Spec (`Rev v1.0` — `INMP441` Cat5e Zip-Tie Drop)

## Executive Summary

**Armory Ceiling Mic Drop (`Rev v1.0`)** is a compact, two-part PETG drop-on-pins ceiling capsule (`28.00 × 26.00 × 17.80 mm`) designed to terminate a stripped `T568B` Cat5e ceiling drop onto a `Ø14.0 mm` `INMP441` I2S MEMS microphone with zero hand-crimped terminal blocks, zero support material, and positive mechanical strain relief:

1. **Part 1 — `P1` Wiring Deck & Solder Jig (`models/armory_mic_drop_base.step`, prints bottom-down at `Z = 0`):** Houses a `3.00 mm` wire-guide deck with **6 `1:1` aligned through-bores** (`Ø1.35 mm`, `45°` entry funnels) matching the `INMP441` pin grid so stripped solid `24 AWG` Cat5e conductors protrude out the flat bottom face like header pins — drop the `INMP441` straight onto the copper pins and solder cleanly in open air. Includes an internal **`GND` 3-wire splice trough** (joins Pins `2`, `5`, `6` onto one `GND` tail), a **`47 Ω` axial resistor cradle** inline on `SD`, a **`43.3°` support-free conical MEMS relief pocket** (`1.30 mm` solid PETG roof above the apex), and two opposed **`DRC 10` slotted cantilever positive-click snap tabs**.
2. **Part 2 — `P2` Streamlined Zip-Tie Cap (`models/armory_mic_drop_cap.step`, prints roof-down at `Z = 0`):** Features a central **`Ø6.20 mm` Cat5e pass-through bore** above an **internal keyhole zip-tie stop collar** (`4.20 mm` tall, capturing a `2.5–3.6 mm` nylon zip tie and ratchet head directly against the `2.00 mm` solid ceiling so hanging cable weight never pulls on solder joints), bold debossed **`MIC`** / **`v1.0`** labels, and matching locking skirt grooves.

> **[VERIFY WITH CALIPERS BEFORE PRINTING]**  
> `INMP441` row-to-row pin spacing is modeled at **`10.16 mm` (`X = ±5.08 mm`)** and pin-to-pin pitch at **`2.54 mm` (`Y = -2.54, 0.00, +2.54 mm`)** on a **`Ø14.0 mm`** circular PCB. Measure your purchased `INMP441` batch with calipers (some clones use `7.62 mm` or `8.89 mm` row spacing) and update `INMP_ROW_PITCH` in `scripts/build_ceiling_mic_drop_cad.py` if needed before printing.

---

## 1. Mechanical Envelope & Bottom-Up Z-Stackup (`Unified Mated Coordinates`)

- **Outer Envelope (`P1 + P2` Mated):** `28.00 mm (X) × 26.00 mm (Y) × 17.80 mm (Z)` rounded squircle (`R = 6.00 mm`, `0.80 mm × 45°` anti-elephant-foot chamfers on both $Z=0$ build-plate faces).
- **Wall & Snap Architecture (`DRC 10`, `DRC 30`, `DRC 34`):**
  - `WALL_T = 3.20 mm` (`1.65 mm` Lid skirt + `0.10 mm` radial slip clearance + `1.45 mm` Base tongue).
  - Interior wiring bay: `21.60 × 19.60 mm` (`X ∈ [-10.80, +10.80]`, `Y ∈ [-9.80, +9.80]`).
  - Split line at `Z = 9.40 mm`; Base tongue rises `3.40 mm` (`Z = 9.40..12.80 mm`).
  - Two opposed `8.40 mm`-wide slotted cantilever snap tabs on `-Y` and `+Y` (`0.80 mm` flanking relief slots down to `Z = 9.65 mm`, `0.55 mm` barb proud = `0.45 mm` net interference, `0.60 mm` flat crest, `45°` locking shoulder, `1.30 mm` solid Lid retaining lip).
- **Bottom-Up Z-Stackup:**
  - `Z = -1.60..0.00 mm`: External `Ø14.0 mm` `INMP441` PCB seated flush on `P1`'s flat bottom face (gold acoustic port facing straight **DOWN** toward floor; `4.72 × 3.76 × 1.00 mm` MEMS shield can tucked into `Ø6.60 → Ø3.40 mm` conical pocket `Z = 0.00..1.70 mm`).
  - `Z = 0.00..3.00 mm`: `P1` wire-guide deck (`6 × Ø1.35 mm` bores + `Ø2.20 mm` top funnels; `1.30 mm` solid PETG above MEMS cone).
  - `Z = 3.00..6.40 mm`: `GND` 3-wire splice trough (`X ∈ [-10.80, -7.40], Y ∈ [+1.60, +8.00]`, exit notch at `Y = +2.54`) and `47 Ω` resistor cradle (`X ∈ [-6.80, -0.60], Y ∈ [-9.80, -6.80]`).
  - `Z = 6.40..11.60 mm`: Open `5.20 mm` headroom for Cat5e wire fan-out and loops.
  - `Z = 11.60..15.80 mm`: `P2` internal keyhole zip-tie stop collar (`Ø9.20 mm` strap seat + `+X` ratchet alcove `7.40 × 4.60 mm`).
  - `Z = 15.80..17.80 mm`: `2.00 mm` solid `P2` top roof (`Ø6.20 mm` central Cat5e bore + `0.40 mm` debossed `"MIC"` / `"v1.0"` keeping `1.60 mm` solid backing).

---

## 2. Bench Assembly Workflow

1. **Prep Cat5e Pigtail (`32 mm` Strip):** Strip `32 mm` of outer Cat5e jacket cleanly (giving `+5 mm` snip margin past the `27 mm` internal fan-out + through-floor pin drop).
2. **Thread Through Cap & Lock Zip Tie:** Feed the Cat5e cable from the outside down through `P2`'s `Ø6.20 mm` top hole, wrap a `2.5–3.6 mm` nylon zip tie tightly around the outer jacket right inside `P2`'s `4.20 mm` keyhole pocket (ratchet head tucked into the `+X` alcove), cinch firmly, and snip the tie tail flush.
3. **Wire `P1` Bay:**
   - Twist and solder the **3 `GND` strands** (`P2 Org`, `P5 Blu/W`, `P6 Grn`) together in the `GND` trough onto one `24 AWG` solid copper tail and push it out the `Y = +2.54` exit notch and down the `GND` bore (`-5.08, +2.54`).
   - Seat the **`47 Ω` axial resistor** in the `-Y` cradle, drop its `-X` lead up/over into the `SD` bore (`-5.08, -2.54`), and solder its `+X` lead to **`P4 Blu`**.
   - Feed **`P7 Brn/W` (`VDD`)**, **`P8 Brn` (`L/R`)**, **`P3 Grn/W` (`WS`)**, and **`P1 Org/W` (`SCK`)** straight down their `Ø2.20 mm` funnel bores until `~3 mm` of bare copper protrudes past `Z = 0`.
4. **Drop-On `INMP441` & Snap Shut:**
   - Slip the `Ø14.0 mm` `INMP441` PCB onto all 6 protruding copper tails (**MEMS metal can UP** into the center pocket, **gold acoustic port facing OUT/DOWN**).
   - Solder all 6 pads cleanly in open air (`315–330 °C`, `< 1 s` dwell), snip protruding leads flush, test audio on the hub, and snap `P2` onto `P1` until both cantilever tabs click home.

---

## 3. Bill of Materials (BOM)

| Ref | Component | Qty / Drop | Specs / Dimensions | Notes |
|---|---|---|---|---|
| `P1` | **`models/armory_mic_drop_base.step`** | 1 | `28.00 × 26.00 × 12.80 mm` PETG | Prints flat `Z = 0`, Supports OFF |
| `P2` | **`models/armory_mic_drop_cap.step`** | 1 | `28.00 × 26.00 × 8.40 mm` PETG | Prints roof-down `Z = 0`, Supports OFF |
| `MK1` | **INMP441 I2S MEMS Mic Breakout** | 1 | `Ø14.0 mm`, `2.54 × 10.16 mm` pins | Verify row pitch w/ calipers (`[RFI]`) |
| `R1` | **`47 Ω` Axial Resistor (`1/4 W` or `1/8 W`)** | 1 | `≤ Ø2.4 × 6.2 mm` body | `SD` line reflection damping at mic |
| `J_TIE` | **Nylon Cable Zip Tie** | 1 | `2.5–3.6 mm` wide | Cinched inside `P2` keyhole collar |
| `W_CAT` | **Cat5e Patch Cable (`T568B`, `24 AWG` Solid)** | 1 | `3–6 ft` drop (`Ø5.5–6.0 mm` jacket) | Pre-strip `32 mm` (`+5 mm` snip margin) |

---

## 4. Consolidated Electrical Netlist & Wire Cut Lengths (`Rev v1.0`)

*(Longest internal strand run: `27 mm` from `P2` cable center to `SD` bore via `47 Ω` cradle; master jacket pre-strip length = **`32 mm`** including `+5.0 mm` snip excess per `DRC 16`.)*

| Net Name | Cat5e `T568B` Pin / Wire | From | To (`P1` Bore Coord) | Pre-Strip / Lead Length | Role |
|---|---|---|---|---|---|
| `I2S_SCK` | `P1` (Orange/White) | `P2` Cat5e entry `(0, 0)` | `MK1 SCK` (`+5.08, -2.54`) | **`32 mm` strip** | Bit clock (`1.024 MHz`, `47 Ω` at S3 hub) |
| `I2S_WS` | `P3` (Green/White) | `P2` Cat5e entry `(0, 0)` | `MK1 WS` (`+5.08, 0.00`) | **`32 mm` strip** | Word select (`16 kHz`, `47 Ω` at S3 hub) |
| `I2S_SD_IN` | `P4` (Blue) | `P2` Cat5e entry `(0, 0)` | `R1 (47 Ω)` `+X` lead (`-0.60, -8.30`) | **`32 mm` strip** | Series damped data return to S3 |
| `I2S_SD_PIN` | `R1` `-X` axial lead | `R1 (47 Ω)` `-X` (`-6.80, -8.30`) | `MK1 SD` (`-5.08, -2.54`) | **Factory lead (`18 mm`)** | Damped `SD` into `INMP441` pad |
| `PWR_3V3` | `P7` (Brown/White) | `P2` Cat5e entry `(0, 0)` | `MK1 VDD` (`-5.08, 0.00`) | **`32 mm` strip** | `3.3 V` supply (`~1.4 mA`) |
| `LR_SEL` | `P8` (Brown) | `P2` Cat5e entry `(0, 0)` | `MK1 L/R` (`+5.08, +2.54`) | **`32 mm` strip** | Hub-port `GND`/`3.3V` Left/Right ID |
| `GND_BUS` | `P2` (Org) + `P5` (Blu/W) + `P6` (Grn) | `P2` Cat5e entry `(0, 0)` | `GND` Trough (`-9.1, +5.0`) → `MK1 GND` (`-5.08, +2.54`) | **`32 mm` strip** + `14 mm` tail | Twisted-pair `GND` return bus |

---

## 5. Flash Studio Slicer Profiles (`Flashforge Adventurer 5M Pro`)

Both parts rest flat at `Z = 0.00 mm` with **zero overhangs** (`Supports OFF`).
- **Filament Preset:** **`PETG - Anti-Stringing`** *(PETG required so the `3.40 mm` cantilever snap tabs flex without cracking)*
- **Process Preset:** **`PETG - Strength 0.20mm`** *(Supports OFF)*
