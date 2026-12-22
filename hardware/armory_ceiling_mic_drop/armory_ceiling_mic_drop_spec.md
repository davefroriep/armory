# Armory Ceiling Mic Drop (`Rev v3.0`) — Master Engineering Spec

## Executive Summary
- **Form Factor:** 2-part seamless cylindrical ceiling pendant (`Ø23.40 × 33.40 mm` assembled) with a coarse **`3.00 mm`-pitch** screw-on bottom acoustic bezel, **`45.0°` acoustic bevel**, **`360°` annular solder-fillet groove**, open hollow inline-wiring barrel, and smooth conical zip-tie strain-relief neck — paired with a companion **Cat5e 90° Ceiling Bend Mount (`Rev v1.0.1`)** (`50.00 × 34.00 × 13.00 mm`, smooth analytical BRep curves + upright debossed `CAT5 v1.0.1` label) that clips directly over the drop cable with a **`12.70 mm` (`1/2"`) rear bugle-head screw eye** for a single `#6 × 1"` drywall screw biting `1/2"` into the ceiling plywood.
- **Material & Slicer Target:** **PETG** via **Flash Studio** (`Supports: OFF`, `Brim: OFF`).
  - `P1 Body` (`armory_mic_drop_v3_body.step`): **`PETG - Strength 0.20mm`** (`0.20 mm` layer height, `Z = 0.00..28.95 mm` base-down, `1.75 mm` 4-perimeter walls).
  - `P2 Bezel` (`armory_mic_drop_v3_bezel.step`): **`PETG - Anti-Stringing`** (`0.20 mm` layer height, `Z = 0.00..10.00 mm` acoustic-face-down, `1.70 mm` 4-perimeter threaded spigot).
  - `P3 Ceiling Mount` (`armory_cat5_ceiling_mount_v1_0_1.step`): **`PETG - Anti-Stringing`** + **`PETG - Strength 0.20mm`** (`Z = 0.00..13.00 mm` flat back-wall-down, `749.0 mm²` bed area, `Supports: OFF`, `Brim: OFF`).
- **Interactive Inspector (`DRC 43`):** [armory_cat5_ceiling_mount_v1_0_1_inspector.html](file:///C:/Users/davef/.gemini/antigravity/brain/2efde03f-b256-405a-b002-cdc9586b11dc/armory_cat5_ceiling_mount_v1_0_1_inspector.html) (Vector SVG Blueprint + Canonical 4-Panel Light-Mode Smooth BRep Sheet + 2-Panel Installed Ceiling Context).
- **Hardware Tolerance Callout:** `[VERIFY WITH CALIPERS BEFORE PRINTING]` — Modeled for standard `Ø14.00 × 1.60–1.80 mm` `INMP441` circular breakouts inside a `Ø14.50 mm` cup. Because `Rev v3.0` removes the rigid 6-hole internal plate in favor of open-air inline soldering and a `360°` solder-fillet ring groove (`R = 3.85..6.45 mm`), **all clone pin-row pitches (`7.62`, `8.89`, `10.16 mm`) fit automatically** once the board OD is `<= Ø14.3 mm`.

---

## 1. Unified 2-Part Architecture & Axial Stackup
All parts share a unified mated coordinate datum (`Z_mated = -2.40 .. +31.00 mm`) and pass support-free `DRC 29` overhang rules (`<= 45°` from vertical, zero layer-stressed snap tabs):

| Part | STEP Filename (`models/`) | Mated `Z` Span | Printable `Z` Span | Key Mechanical Features |
|---|---|---|---|---|
| **P2 Bezel** | `armory_mic_drop_v3_bezel.step` | `-2.40 .. +7.60 mm` | `0.00 .. 10.00 mm` | `45.0°` acoustic bevel (`Ø9.60 → Ø5.40 mm`), `0.25 mm` raised gold-port sealing lip, **`360°` annular solder groove** (`R = 3.85..6.45 mm × 1.10 mm`), `Ø14.50 mm` PCB cup, coarse `3.00 mm` male thread (`R = 8.95..9.70 mm`, `41.1°` flanks). |
| **P1 Body** | `armory_mic_drop_v3_body.step` | `+2.05 .. +31.00 mm` | `0.00 .. 28.95 mm` | Flush seamless `Ø23.40 mm` barrel (`1.75 mm` walls), `3.00 mm` female thread (`R = 9.20..9.95 mm`, `0.25 mm` radial clearance), empty `Ø19.90 mm` hollow inline-wiring chamber, `40.7°` conical zip-tie throat, **`Ø5.80 × 3.60 mm` straight plumb neck**. |
| **P3 Ceiling Mount** | `armory_cat5_ceiling_mount_v1_0_1.step` | Ceiling plywood face | `0.00 .. 13.00 mm` | `50.00 × 34.00 × 13.00 mm` smooth analytical `R = 22.00 mm` Cat5e bend (`5.60 mm` side-loading groove w/ 3 opposing `0.30 mm` chamfered snap nubs narrowing to `5.00 mm`, debossed `CAT5 v1.0.1` on `Z = 0`), **`12.70 mm` (`1/2"`) rear screw eye** w/ `Ø4.00 mm` teardrop bore + `Ø8.60 mm` `45°` bugle countersink (`10.30 mm` bit clearance). |

---

## 2. Bill of Materials (BOM)
| Qty / Drop | Component | Specification / Notes | Source / Box |
|---:|---|---|---|
| 1 | `P1 Body` (`armory_mic_drop_v3_body.step`) | PETG (`PETG - Strength 0.20mm`, Supports OFF) | 3D Printed (`models/`) |
| 1 | `P2 Bezel` (`armory_mic_drop_v3_bezel.step`) | PETG (`PETG - Anti-Stringing`, Supports OFF) | 3D Printed (`models/`) |
| 1 | `P3 Ceiling Mount` (`armory_cat5_ceiling_mount_v1_0_1.step`) | PETG (`PETG - Anti-Stringing` + `PETG - Strength 0.20mm`, Supports OFF, Brim OFF) | 3D Printed (`models/`) |
| 1 | `#6 × 1"` (`25.4 mm`) Bugle-Head Drywall Screw | Drops into `12.70 mm` (`1/2"`) rear eye → exact `1/2"` engagement into ceiling plywood | Shop Fasteners |
| 1 | `INMP441` I2S MEMS Microphone Breakout | `Ø14.00 mm` PCB (`[VERIFY WITH CALIPERS]` board OD `<= 14.3 mm`) | Electronics Stock |
| 1 | `47 Ω` `1/4W` Axial Resistor | Soldered inline + heat-shrunk on `P5 (Blu/W)` → `SD` | ALLECIN `1/4W` Kit (On Workbench) |
| 1 | Miniature Nylon Zip Tie | `2.5 × 100 mm`, cinched on Cat5e jacket inside `P1` cone throat | Shop Fasteners |
| Pinch | Loose Polyfill / Cotton | Optional internal cavity damping tucked above wires | Craft / Shop Stock |
| ~6 ft | `24 AWG` Cat5e UTP Solid-Core Drop Cable | `Ø5.2–5.5 mm` outer jacket, `T568B` RJ45 terminated at S3 hub | Networking Stock |

---

## 3. Consolidated Electrical Netlist (`T568B` Cat5e → `INMP441`)
All splices (`GND` 3-wire join & `47 Ω` inline resistor) are soldered neatly in open air before pulling slack up into the hollow `Ø19.90 mm` `P1` barrel:

| RJ45 Pin (`T568B`) | Cat5e Conductor | Drop Wiring Treatment | `INMP441` Pad | Signal Function |
|---|---|---|---|---|
| Pin 1 | Orange / White (`Org/W`) | Direct wire to PCB pad | `SCK` | I2S Bit Clock (`BCLK`) |
| Pin 3 | Green / White (`Grn/W`) | Direct wire to PCB pad | `WS` | I2S Word Select (`LRCLK`) |
| Pin 5 | Blue / White (`Blu/W`) | **Inline `47 Ω` resistor** + heat-shrink | `SD` | Series-damped I2S Data (`DOUT`) |
| Pin 7 | Brown / White (`Brn/W`) | Direct wire to PCB pad | `VDD` | `3.3 V` Supply Rail |
| Pin 8 | Brown (`Brn`) | Direct wire to PCB pad (`L` or `R` tied) | `L/R` | Left/Right Channel Select |
| Pins 2 + 4 + 6 | `Org` + `Blu` + `Grn` | **Inline 3-wire twist + solder + sleeve** | `GND` | Unified Return Reference (straight back row on hub) |

---

## 4. Bench Assembly Order
1. **Feed Cable Through `P1 Body`:** Pass `~4 in` of unstripped Cat5e down through the `Ø5.80 mm` plumb neck and out the open threaded bottom of **`P1 Body`**. Strip `22–25 mm` of outer jacket.
2. **Zip-Tie Strain Relief:** Cinch one `2.5 mm` nylon zip tie tightly around the Cat5e jacket right behind the strip point and snip the tail flush (`~Ø9.8 mm` collar — cannot pull out the `Ø5.80 mm` neck).
3. **Inline Splice & Solder `INMP441` Out in the Open:** Twist & solder `Org + Blu + Grn` inline to `GND` (heat-shrink sleeve), solder the `47 Ω` axial resistor inline on `Blu/W → SD` (heat-shrink sleeve), and solder `Org/W → SCK`, `Grn/W → WS`, `Brn/W → VDD`, and `Brn → L/R` directly onto the `INMP441` breakout (`MEMS` metal can facing up toward the cable, gold acoustic ring facing down).
4. **Tuck Slack & Dampen:** Tuck a small pinch of loose polyfill/cotton up into the top cone if desired, then gently pull the Cat5e cable upward from the top neck until the zip-tie collar seats snugly in the `40.7°` cone throat and the `INMP441` rests just below `P1`'s mouth.
5. **Drop Into `P2 Bezel` & Screw Home:** Seat the `INMP441` cleanly onto **`P2 Bezel`**'s `Z = +0.25 mm` sealing lip (all bottom solder beads sit inside the `360°` annular relief groove at any orientation), then thread **`P2`** clockwise into **`P1`** until the `Ø23.40 mm` cylinder closes flush.
6. **Mount Overhead With `P3 Ceiling Mount`:** Press the Cat5e cable sideways into the `5.60 mm` `90°` channel (clicks past the 3 opposing snap nubs to hold hands-free), hold the flat ceiling face flush against the plywood subfloor, and drive one **`#6 × 1"` bugle-head drywall screw** straight up through the `12.70 mm` (`1/2"`) rear eye (`1/2"` plywood bite).
