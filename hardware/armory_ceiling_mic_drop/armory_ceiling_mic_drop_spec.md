# Armory Ceiling Mic Drop (`Rev v2.0`) — Master Engineering Spec

## Executive Summary
- **Form Factor:** 3-part sleek cylindrical ceiling pendant (`Ø26.00 × 28.20 mm` assembled) with recessed bottom `INMP441` capsule cup, snap-on `45°` acoustic bezel ring, and smooth conical zip-tie strain-relief top cap.
- **Material & Slicer Target:** **PETG** via **Flash Studio** (`Supports: OFF`, `Brim: OFF`).
  - `P1 Core` (`armory_mic_drop_v2_core.step`): **`PETG - Anti-Stringing`** (`0.20 mm` layer height, `Z = 0.00..14.35 mm` flat bottom).
  - `P2 Cone` (`armory_mic_drop_v2_cone.step`): **`PETG - Strength 0.20mm`** (`0.20 mm` layer height, `Z = 0.00..12.45 mm` base-down).
  - `P3 Bezel` (`armory_mic_drop_v2_bezel.step`): **`PETG - Anti-Stringing`** (`0.20 mm` layer height, `Z = 0.00..8.80 mm` acoustic-face-down).
- **Hardware Tolerance Callout:** `[VERIFY WITH CALIPERS BEFORE PRINTING]` — Standard `INMP441` purple/black breakout clones measure `Ø14.00 mm` PCB with `10.16 mm` row spacing (`X = ±5.08 mm`) × `2.54 mm` pin pitch (`Y = -2.54, 0.00, +2.54 mm`). Some vendors ship `7.62 mm` or `8.89 mm` row spacing; verify your batch with calipers before batch-printing.

---

## 1. Unified 3-Part Architecture & Axial Stackup
All parts share a unified mated coordinate datum (`Z_mated = -3.20 .. +25.00 mm`) and pass support-free `DRC 29` overhang rules (`<= 45°` from vertical):

| Part | STEP Filename (`models/`) | Mated `Z` Span | Printable `Z` Span | Key Mechanical Features |
|---|---|---|---|---|
| **P3 Bezel** | `armory_mic_drop_v2_bezel.step` | `-3.20 .. +5.60 mm` | `0.00 .. 8.80 mm` | `45°` acoustic bevel (`Ø11.40 → Ø6.00 mm`), `Ø14.50 × 1.65 mm` `INMP441` cup, `2` solder-fillet troughs (`1.10 mm` deep), `2` slotted `±Y` lower snap tongues (`0.55 mm` barb, `0.45 mm` net interference). |
| **P1 Core** | `armory_mic_drop_v2_core.step` | `+1.85 .. +16.20 mm` | `0.00 .. 14.35 mm` | Flat `Z=0` base, `42.6°` MEMS dome (`Z=1.85..3.85`), `6` tapered pin funnels, `47Ω` resistor cradle (`-Y`), `3-wire GND` splice trough (`+Y`), `2` `±Y` upper snap tongues. |
| **P2 Cone** | `armory_mic_drop_v2_cone.step` | `+12.55 .. +25.00 mm` | `0.00 .. 12.45 mm` | `40.7°` outer teardrop cone, `45.0°` inner zip-tie locking throat ending in `Ø6.20 mm` exit bore (`1.55 mm` collar wall), internal `±Y` snap grooves (`1.55 mm` backing wall). |

---

## 2. Bill of Materials (BOM)
| Qty / Drop | Component | Specification / Notes | Source / Box |
|---:|---|---|---|
| 1 | `P1 Core` (`armory_mic_drop_v2_core.step`) | PETG (`PETG - Anti-Stringing`, Supports OFF) | 3D Printed (`models/`) |
| 1 | `P2 Cone` (`armory_mic_drop_v2_cone.step`) | PETG (`PETG - Strength 0.20mm`, Supports OFF) | 3D Printed (`models/`) |
| 1 | `P3 Bezel` (`armory_mic_drop_v2_bezel.step`) | PETG (`PETG - Anti-Stringing`, Supports OFF) | 3D Printed (`models/`) |
| 1 | `INMP441` I2S MEMS Microphone Breakout | `Ø14.00 mm` PCB, `10.16 × 2.54 mm` pads `[VERIFY WITH CALIPERS]` | Electronics Stock |
| 1 | `47 Ω` `1/4W` Axial Resistor | `6.5 mm` body, series `SD` line damping at drop | Electronics Stock |
| 1 | Miniature Nylon Zip Tie | `2.5 × 100 mm`, cinched on Cat5e jacket inside `P2` cone throat | Shop Fasteners |
| ~6 ft | `24 AWG` Cat5e UTP Solid-Core Drop Cable | `Ø5.2–5.5 mm` outer jacket, `T568B` RJ45 terminated at S3 hub | Networking Stock |

---

## 3. Consolidated Electrical Netlist (`T568B` Cat5e → `INMP441`)
Looking top-down at `P1` internal wiring floor (`Z = +4.20 mm`, matching `INMP441` pads underneath with `MEMS` metal can facing `+Z` into `P1` and gold port facing `-Z` down into `P3` bevel):

| RJ45 Pin (`T568B`) | Cat5e Conductor | `P1` Route / Cradle | `INMP441` Pad `(X, Y mm)` | Signal Function |
|---|---|---|---|---|
| Pin 1 | Orange / White (`Org/W`) | Direct funnel bore | `SCK (+5.08, -2.54)` | I2S Bit Clock (`BCLK`) |
| Pin 3 | Green / White (`Grn/W`) | Direct funnel bore | `WS (+5.08, 0.00)` | I2S Word Select (`LRCLK`) |
| Pin 4 | Blue (`Blu`) | `-Y` **`47Ω` Axial Cradle** | `SD (-5.08, -2.54)` | Series-damped I2S Data (`DOUT`) |
| Pin 7 | Brown / White (`Brn/W`) | Direct funnel bore | `VDD (-5.08, 0.00)` | `3.3 V` Supply Rail |
| Pin 8 | Brown (`Brn`) | Direct funnel bore | `L/R (+5.08, +2.54)` | Left/Right Channel Select (tied at hub/drop as configured) |
| Pins 2 + 5 + 6 | `Org` + `Blu/W` + `Grn` | `+Y` **3-Wire `GND` Splice Trough** | `GND (-5.08, +2.54)` | Unified Return Reference |

---

## 4. Bench Assembly Order
1. **Cable & Zip-Tie Anchor:** Feed the unstripped Cat5e drop down through the top `Ø6.20 mm` bore of **`P2 Cone`**, strip `22 mm` of outer jacket, cinch one `2.5 mm` zip tie tightly around the jacket at the strip line, trim the tail, and pull upward to confirm the zip-tie head wedges firmly inside `P2`'s `44.3°` conical throat.
2. **Pre-Strip & Top-Side `P1` Wiring:** Strip `8 mm` off `Org`, `Blu/W`, `Grn` and twist + solder together in the `+Y` `GND` trough, routing `1` lead straight down into `GND (-5.08, +2.54)`. Place the `47 Ω` resistor flat in the `-Y` cradle, solder `Blu` to its right lead, and drop its left lead straight down into `SD (-5.08, -2.54)`. Thread `Org/W`, `Grn/W`, `Brn/W`, and `Brn` down through their `Ø2.05 → Ø1.35 mm` funnel bores.
3. **Seat & Solder `INMP441`:** Flip `P1` upside-down, slip the `INMP441` PCB into the `Ø14.50 × 2.00 mm` pocket (`MEMS` can facing into `P1`, gold acoustic port facing out), solder all 6 pad fillets cleanly, trim flush (`< 0.9 mm` protrusion clears `P3` solder troughs), and continuity-check before closing.
4. **Snap Closed (`P3` then `P2`):** Align **`P3 Bezel`** over `P1`'s lower spigot (`±Y` snaps) and press firmly until flush (`Z = 0` seam). Pull gentle slack up through **`P2 Cone`** so the zip-tie seats cleanly, align `±Y` snaps with `P1` upper spigot, and snap **`P2`** closed onto **`P1`**.
