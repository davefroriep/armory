# Armory 4-Mic Room Array Hub (`Rev v1.4` Flush-RJ45 Direct-Leg) — Master Engineering Spec

## Executive Summary
- **Purpose:** Central ceiling/joist-mounted 4-channel I2S microphone hub for the Armory gym voice system (`armory_cam_server.py` `:8766`). Houses one right-side-up **`ESP32-S3-DevKitC-1` (`WROOM-1-N16R8`, `B0FPLSL9Z5`)** with its factory pre-soldered `2×22` male headers left intact, wired over native **USB-CDC** (`< 15 ft` passive USB-C cable) to the OptiPlex (`192.168.1.152`), driving **4× top-exit Honbay `180°` vertical RJ45 jacks (`B078SQPJHB`)** feeding 4 overhead `INMP441` ceiling drops (`J1` Smith Machine, `J2` Power Rack, `J3` Leg Curl/Ext, `J4` Chest Fly) with 0-sample shared `I2S0`/`I2S1` clock lock.
- **Rev `v1.4` Flush-RJ45 & Lid-Alignment Polish (vs `v1.3`):** Trimmed **`2.00 mm`** of unused headroom out of the Base walls & Lid roof (`H_TOTAL: 21.80 → 19.80 mm`, `H_BASE: 16.50 → 15.05 mm`, `S3_FLOOR_Z: 1.20 → 0.96 mm`, `S3_PCB_BOT_Z: 10.00 → 9.65 mm`, `ROOF_T: 1.80 → 1.50 mm` w/ `0.30 mm` deboss) so the 4 Honbay Cat5 sockets (`19.65 mm` top) sit **`0.15 mm` flush** with the finished Lid roof while keeping `Z = 0` flush pins (`3.25 mm` floor) and full S3 header pin airgap. Shifted the 4 Lid RJ45 cutouts **`+0.25 mm` toward the S3 (`-27.55 mm`)** from Dave's live test-fit photo (`PXL_20261227_134152348.jpg`) for dead-even left/right clearance, upgraded the dual USB-C ports to open-top stadium U-cradles closed cleanly by the flat un-notched Lid skirt, and retained the calibrated **open `Ø3.30 mm` through-hole hollow LED stalk** at `(+17.20, -20.00 mm)` (`4.65 mm` stalk below Lid ceiling, `0.80 mm` air gap above `12.85 mm` LED top).
- **Direct-Leg Layout:** Eliminates **11 topside silicone wires and 11 solder joints** by aligning all `9` series resistors (`R_RC 10 Ω` + `R1–R8 47 Ω`) dead-level horizontally (`ΔY = 0.00 mm`, `>= 5.08 mm` pitch = `4.53 mm` bare-leg air gap) with S3 Left Header (`J1`) pins `1, 4, 6, 8, 10, 12, 15, 17, 19` over the insulated `Z = 11.05 mm` PETG rest wall. `R_PD0`/`R_PD1` (`100 kΩ` SD pulldowns, optional if using firmware internal pulldowns) stagger in X from the ruler-straight `Z=0` `GND` spine (`X = -0.20`) onto `P5 (G5)` and `P16 (G10)`; `R_PU2`/`R_PU4` (`10 kΩ` L/R pull-ups) stand upright (`3.60 mm` pitch) directly bridging `J2/J4 P8 ↔ V3V3`; `GND_POST` stubs bare straight onto `P22 (GND)`. Only **7 short topside silicone hops** (`3` red `3.3 V` + `4` blue `SD`) remain across the entire Hub.
- **Dimensions & Mounting:** Main body **`80.40 × 82.40 × 19.80 mm`** (`108.40 mm` ear-to-ear across two flat `Z=0..4.50 mm` joist screw ears with `Ø4.40 mm` `#8` wood screw bores centered along `Y`, clear of the top antenna and bottom dual USB-C ports). Snaps shut via **4× slotted cantilever positive-click Lid tabs** (`DRC 10`, `0.51 mm` net interference) with `16.05 mm` RJ45 top openings (`+0.25 mm` centered), the open `Ø3.30 mm` through-hole hollow LED stalk, and bold `0.30 mm` debossed labels (`4-MIC HUB v1.4`, `J1–J4`, `USB`, `COM`).
- **Flash Studio Named Presets (Supports OFF, Brim OFF):**
  - **`armory_4mic_hub_v1_4_base.step`** (`Z_print = 0.00..18.10 mm`, flat bottom down): Filament **`PETG - Fast`** + Process **`PETG - Fast 0.24mm`**
  - **`armory_4mic_hub_v1_4_lid.step`** (`Z_print = 0.00..6.15 mm`, roof down): Filament **`PETG - Fast`** + Process **`PETG - Fast 0.24mm`**
- **Interactive Visual Inspector (`DRC 43` — 9 Views w/ Layer Toggle, Cross-View Net Highlight, Collapsible Checklist Drawer & HD Hand-Soldered Reality Renders):** [armory_4mic_hub_v1_4_inspector.html](file:///C:/Users/davef/.gemini/antigravity/brain/16cd61e2-9f2d-4e88-bc00-8adda46dec3d/armory_4mic_hub_v1_4_inspector.html) *(View #1 Silkscreen Bench Map & Key · View #2 Full X-Ray Top-Solid / Bottom-Dashed Layout + Clickable Multimeter Beep Table · View #3 Logical Electrical Schematic · View #4 3.5× Real-Metal Direct-Leg Macro · View #5 2-Panel Top + Labeled Flipped Z=0 BRep Slice · View #6 HD Hand-Soldered Topside · View #7 HD Hand-Soldered Flipped Underside Z=0 · View #8 3D BRep Verify · View #9 Ground-Truth Internal Mechanics)*.

---

## 1. Unified Mated Dimensions & Bottom-Up Z-Stackup (`DRC 13`, `DRC 34`)
| Feature / Datum | Coordinate / Span (mm) | Notes / Verification Basis |
|---|---|---|
| **Main Body Outer Envelope** | `X: -40.20 .. +40.20` (`80.40`), `Y: -40.00 .. +42.40` (`82.40`), `Z: 0.00 .. 19.80` | `-2.00 mm` slimmer than `v1.3`; `0.80 mm × 45°` anti-elephant-foot chamfers (`DRC 29`) |
| **External Joist Ears (`2×`)** | `X: ±40.20 .. ±54.20`, `Y: -9.00 .. +9.00`, `Z: 0.00 .. 4.50` | `Ø4.40 mm` (`#8` wood screw) bores at `X = ±47.70, Y = 0.00` |
| **Recessed RJ45 Pockets (`JACK_FLOOR_Z`)** | `16.80 (X) × 15.80 (Y) mm` @ `17.60 mm` pitch; floor **`Z = 3.25 mm`** | Honbay pins sit **flush at `Z = 0`** inside `5.60 mm`-wide windows (`WIN_X1 = -31.15`); top socket face at `19.65 mm` sits **`0.15 mm` flush** with `19.80 mm` Lid roof! |
| **Passives / Resistor Floor (`WELL_FLOOR_Z`)** | `Z = 0.00 .. 4.50 mm` | Full `4.50 mm` PETG thermal shield for `Z=0` discrete moats & `1.15 mm` cradle ribs |
| **S3 Solid Bottom & Pin Troughs** | Floor `Z = 0.00 .. 0.96 mm` (`4 × 0.24 mm`); pin airgap `0.96 .. 9.65 mm` | `4× 5×5 mm` piers support S3 PCB underside at `Z = 9.65 mm`; `8.50 mm` headers hang to `Z = 1.15 mm` (`0.19 mm` air gap, `8.69 mm` under-PCB airgap) |
| **Insulated Direct-Leg Rest Wall** | `X = +7.20 .. +8.60`, `Z = 0.96 .. 11.05 mm` | Supports all `11` unclipped resistor right legs flush with S3 PCB top (`Z = 11.15 mm`) for straight horizontal landings onto S3 `J1` (`X = +10.10`) |
| **S3 PCB, Open U-Cradle USB-C & Backstops** | PCB `Z = 9.65 .. 11.15 mm`; USB-C `9.80 × 3.65 mm` U-cradle `11.40 .. 15.05 mm` (`Z_ctr = 13.25`) | Flush `1.60 mm` `-Y` wall (`DRC 14`/`DRC 21`), flat un-notched Lid closes top cleanly; dual bare-corner backstops (`Y = +18.80 .. +21.30`, `11.6+ mm` antenna clearance) |
| **Base / Lid Split & Snaps** | `H_BASE = 15.05 mm`; tongue `Z = 15.05 .. 18.10 mm` (`3.05 × 1.45 mm`) | `4×` slotted cantilever snaps (`±X`, `Y = ±19.0`, `0.60 mm` barb, `0.09 mm` gap = `0.51 mm` net interference, `DRC 10`); flat butt seam on thin `-Y` USB wall |
| **Lid Ceiling, Roof, LED Stalk & Cutouts** | Ceiling `Z = 18.30 mm`; Roof `18.30 .. 19.80 mm` (`1.50 mm`); Hollow LED stalk `Z = 13.65 .. 18.30 mm` | `4×` top-exit cutouts (`17.20 × 16.05 mm`, shifted **`+0.25 mm` toward S3** at `X = -27.55 mm`); open through-hole hollow LED stalk at `(+17.20, -20.00)` (`Ø3.30 mm` ID open straight through `Z_print = 0` roof / `Ø6.10 mm` OD, `0.80 mm` air gap above `12.85 mm` LED top); `0.30 mm` deboss (`1.20 mm` backing) |
| **Generous Cap Bay (`C1`, `C2`)** | `X: -16.0 .. +7.0`, `Y: +29.5 .. +39.2`, `Z: 4.50 .. 18.30` (`23 × 9.7 × 13.8 mm`) | Fits `10–47 µF` electrolytic upright up to `Ø9 × 13 mm` or laid flat + `0.1 µF (104)` ceramic disc (`5.00 mm` lead bore pitch) |

---

## 2. Bill of Materials (BOM)
All components verified against [components_inventory.json](file:///N:/Documents/Antigravity/components_inventory.json) (`updated_at: 2026-12-25`).

| Qty | Component | Specification / Notes | Source / Inventory Box |
|---:|---|---|---|
| 1 | **Hub Base** (`armory_4mic_hub_v1_4_base.step`) | PETG (`PETG - Fast` + `PETG - Fast 0.24mm`, Supports OFF; flush-RJ45 `-2.00 mm` profile) | 3D Printed (`models/`) |
| 1 | **Hub Lid** (`armory_4mic_hub_v1_4_lid.step`) | PETG (`PETG - Fast` + `PETG - Fast 0.24mm`, Supports OFF; `+0.25 mm` RJ45 shift + open `Ø3.30 mm` LED stalk) | 3D Printed (`models/`) |
| 1 | **`ESP32-S3-DevKitC-1` (`WROOM-1-N16R8`)** | `28.0 × 56.87 mm` PCB (`63.01 mm` w/ antenna), pre-soldered `2×22` headers (`8.5 mm` below `1.5 mm` PCB), dual USB-C (`USB` left, `COM` right, ctr `2.10 mm` above PCB top) | **On Workbench** (`B0FPLSL9Z5`, `mcu-esp32-s3-devkitc1-n16r8-3pk`) |
| 4 | **Honbay Vertical `180°` RJ45 `8P8C` Jack** | `15.35 (Y) × 16.41 (X) × 15.88 mm` body (`~16.8 mm` w/ flange), `3.25 mm` seated rear pin reach (flush at `Z = 0` on `3.25 mm` floor), `2× Ø2.88 mm` pegs (`11.43 mm` C-to-C); hot-glue outer walls ONLY (keep glue off open `-X` contact face) | **Box 1** (`B078SQPJHB`, `conn-rj45-8p8c-pcb`, 20 on hand) |
| 8 | **`47 Ω` `1/4W` ±1% Metal Film Resistor** (`R1–R8`) | Blue body `6.3 × 2.3 mm`, left leg in `X = -8.20` moat, unclipped right leg straight onto S3 pin; 5-band: **Yel–Vio–Blk–Gld–Brn** | **On Workbench** (`B0CDWVLTM1`, ALLECIN `1/4W` kit) |
| 2 | **`100 kΩ` `1/4W` ±1% Metal Film Resistor** (`R_PD0`, `R_PD1`) | Staggered `I2S0/I2S1 SD` pulldowns (`X = -0.20` GND moat → body `+0.60..+6.90` → S3 `P5/P16`); 5-band: **Brn–Blk–Blk–Org–Brn** | **On Workbench** (`B0CDWVLTM1`, ALLECIN `1/4W` kit) |
| 2 | **`10 kΩ` `1/4W` ±1% Metal Film Resistor** (`R_PU2`, `R_PU4`) | Upright hairpin (`3.60 mm` pitch at `X = -15.80`) directly bridging `J2/J4 P8 ↔ V3V3_2/4`; 5-band: **Brn–Blk–Blk–Red–Brn** | **On Workbench** (`B0CDWVLTM1`, ALLECIN `1/4W` kit) |
| 1 | **`10 Ω` `1/4W` ±1% Metal Film Resistor** (`R_RC`) | Direct-leg `3.3 V` RC filter (`X = -8.20` moat → S3 `P1 3V3`; swap for `0 Ω` jumper if no USB SOF noise); 5-band: **Brn–Blk–Blk–Gld–Brn** | **On Workbench** (`B0CDWVLTM1`, ALLECIN `1/4W` kit) |
| 1 | **`47 µF` Electrolytic Capacitor** (`C1`, `>= 10 V`) | Radial can (`10–47 µF`, fits up to `Ø9×15 mm`), white `−` stripe on right (`X = -0.20` `GND`) | ELEGOO Kit (`B01ERP6WL4`) |
| 1 | **`0.1 µF` (`104`) Ceramic Disc Capacitor** (`C2`) | Non-polarized yellow/orange disc stamped `104`, across `3.3 V` (`-5.20`) and `GND` (`-0.20`) | ELEGOO Kit (`B01ERP6WL4`) |
| ~0.85 m | **`24 AWG` Bare Solid Tinned Copper Bus Wire** | `0.51 mm` dia (`19` underside `Z=0` traces + unified `GND` spine + stub-up posts) | **On Workbench** (`B00B8866TW`, Jameco `3819-100`) |
| ~0.22 m | **`24 AWG` Silicone Stranded Hookup Wire** | `200 °C` iron-proof jacket (Red & Blue — ONLY `7` short topside hops total!) | **On Workbench** (`B0C7T9YK2N`, SCHDRA kit) |
| 2 | **`#8 × 1"` Pan/Washer-Head Wood Screws** | Mounts Hub joist ears (`Ø4.40 mm` bores) directly to ceiling joist | Shop Fasteners |
| 1 strip | **Kapton or Vinyl Electrical Tape** | Seals `Z=0` underside RJ45 solder windows & traces after continuity verification | Shop Consumables |

---

## 3. Consolidated Electrical Netlist & Wire Cut Lengths (`DRC 16`)

### 3A. Direct-to-S3 Left Header (`J1`) Connections (ZERO Wires — Bare Component Legs!)
All `12` MCU connections use **Left Header (`J1`) ONLY** — avoiding strapping (`0, 3, 45, 46`), Octal PSRAM (`35–37`), native USB (`19, 20`), UART0 (`43, 44`), and RGB LED (`48`). Every adjacent series resistor pair is **`>= 5.08 mm` apart (`4.53 mm` air gap)**, with `0` diagonal crossings.

| S3 Pin (`J1`) | Y (mm) | Component / Direct Landing | Left Moat (`Z=0`) | Signal Function |
|---|---:|---|---|---|
| **Pin 1 (`3V3`)** | `+16.70` | **`R_RC` (`10 Ω`)** right leg direct | `(-8.20, +16.70)` (`3V3_MIC`) | `3.3 V` feed into RC filter & cap bay |
| **Pin 4 (`GPIO 4`)** | `+9.08` | **`R2` (`47 Ω`)** right leg direct | `(-8.20, +9.08)` (`J1_WS`) | `J1` (Smith) `I2S0` Master `WS` |
| **Pin 5 (`GPIO 5`)** | `+6.54` | **`R_PD0` (`100 kΩ`)** staggered right leg direct + Blue `SD` hop | `(-0.20, +6.54)` (`GND`) | `I2S0_SD` (`J1` L + `J2` R, `100 kΩ` pulldown) |
| **Pin 6 (`GPIO 6`)** | `+4.00` | **`R1` (`47 Ω`)** right leg direct | `(-8.20, +4.00)` (`J1_SCK`) | `J1` (Smith) `I2S0` Master `SCK` |
| **Pin 8 (`GPIO 15`)** | `-1.08` | **`R4` (`47 Ω`)** right leg direct | `(-8.20, -1.08)` (`J2_WS`) | `J2` (Rack) `I2S0` Master `WS` |
| **Pin 10 (`GPIO 17`)** | `-6.16` | **`R3` (`47 Ω`)** right leg direct | `(-8.20, -6.16)` (`J2_SCK`) | `J2` (Rack) `I2S0` Master `SCK` |
| **Pin 12 (`GPIO 8`)** | `-11.24` | **`R6` (`47 Ω`)** right leg direct | `(-8.20, -11.24)` (`J3_WS`) | `J3` (Legs) `I2S0` Shared `WS` |
| **Pin 15 (`GPIO 9`)** | `-18.86` | **`R5` (`47 Ω`)** right leg direct | `(-8.20, -18.86)` (`J3_SCK`) | `J3` (Legs) `I2S0` Shared `SCK` |
| **Pin 16 (`GPIO 10`)** | `-21.40` | **`R_PD1` (`100 kΩ`)** staggered right leg direct + Blue `SD` hop | `(-0.20, -21.40)` (`GND`) | `I2S1_SD` (`J3` L + `J4` R, `100 kΩ` pulldown) |
| **Pin 17 (`GPIO 11`)** | `-23.94` | **`R8` (`47 Ω`)** right leg direct | `(-8.20, -23.94)` (`J4_WS`) | `J4` (Fly) `I2S0` Shared `WS` |
| **Pin 19 (`GPIO 13`)** | `-29.02` | **`R7` (`47 Ω`)** right leg direct | `(-8.20, -29.02)` (`J4_SCK`) | `J4` (Fly) `I2S0` Shared `SCK` |
| **Pin 22 (`GND`)** | `-36.64` | **`GND_POST`** continuous bare `24 AWG` stub-up bends direct | `(-0.20, -34.00)` (`GND`) | Unified Ground Return |

### 3B. Topside `24 AWG` Silicone Hops (ONLY `7` Short Hops Across Entire Hub!)
Upright `10 kΩ` pull-ups `R_PU2` (`-15.80, +15.00 ↔ +11.40`) and `R_PU4` (`-15.80, -19.80 ↔ -23.40`) bridge `L/R ↔ 3.3 V` directly at `3.60 mm` pitch with zero wires.

| Net | Hop Route (Topside) | Silicone Color | Cut Length | Notes |
|---|---|---|---:|---|
| `3V3_MIC` | `R_RC_L (-8.20, +16.70)` → `V3V3_2 (-15.80, +11.40)` | Red | `20 mm` | Feeds `J2 P7` + upright `R_PU2` bottom leg |
| `3V3_MIC` | `V3V3_2 (-15.80, +11.40)` → `V3V3_3 (-15.80, -8.60)` | Red | `28 mm` | Feeds `J3 P7` |
| `3V3_MIC` | `V3V3_3 (-15.80, -8.60)` → `V3V3_4 (-15.80, -23.40)` | Red | `24 mm` | Feeds `J4 P7` + upright `R_PU4` bottom leg |
| `I2S0_SD` | `SD_J1 (-15.80, +26.40)` → `SD_J2 (-15.80, +7.60)` | Blue | `26 mm` | Bridges `J1` (Left) + `J2` (Right) `SD` |
| `I2S0_SD` | `SD_J2 (-15.80, +7.60)` → `S3 P5 G5 (+10.10, +6.54)` | Blue | `36 mm` | Lands on S3 `P5` alongside `R_PD0` right leg |
| `I2S1_SD` | `SD_J3 (-15.80, -11.60)` → `SD_J4 (-15.80, -27.00)` | Blue | `24 mm` | Bridges `J3` (Left) + `J4` (Right) `SD` |
| `I2S1_SD` | `SD_J4 (-15.80, -27.00)` → `S3 P16 G10 (+10.10, -21.40)` | Blue | `36 mm` | Lands on S3 `P16` alongside `R_PD1` right leg |

### 3C. Underside `Z=0` Bare `24 AWG` Copper Traces (Exact Length + `10 mm` Trim Margin)
All `19` traces verified `>= 1.02 mm` solid PETG wall (`DRC 5`), `>= 1.10 mm` foreign pin/peg wall (`DRC 4`), `R >= 1.00 mm` bends (`DRC 11`), and `>= 1.21 mm` open-window air gap (`DRC 40`).

| `Z=0` Net | Endpoints (RJ45 Window → Discrete / Stub) | Path Length | Cut Length |
|---|---|---:|---:|
| `GND` | `J1(8,6,4,2)` → `J2(6,4,2)` → `J3(8,6,4,2)` → `J4(6,4,2)` → `GND_POST` → `R_PD1` → `R_PD0` → `C2−` → `C1−` | `181.5 mm` | `192 mm` *(+`15 mm` if looping `GND_POST` stub)* |
| `3V3_MIC` | `J1 P7` → `C1+` → `C2+` → `R_RC_L` | `55.3 mm` | `66 mm` |
| `J1_SCK` / `J1_WS` | `J1 P1 → R1_L` / `J1 P3 → R2_L` | `45.7 / 42.0 mm` | `56 / 53 mm` |
| `J2_SCK` / `J2_WS` | `J2 P1 → R3_L` / `J2 P3 → R4_L` | `34.9 / 31.6 mm` | `45 / 42 mm` |
| `J3_SCK` / `J3_WS` | `J3 P1 → R5_L` / `J3 P3 → R6_L` | `31.1 / 31.0 mm` | `42 / 42 mm` |
| `J4_WS` / `J4_SCK` | `J4 P3 → R8_L` / `J4 P1 → R7_L` | `32.1 / 30.0 mm` | `43 / 40 mm` |
| `J2_LR` / `J4_LR` | `J2 P8 → R_PU2_T` / `J4 P8 → R_PU4_T` | `26.7 / 27.2 mm` | `37 / 38 mm` |
| `SD_J1..J4` (`4×`) | `J1..J4 P5` → `SD_J1..SD_J4` stub-up bores | `17.2–17.5 mm` | `28 mm` ea |
| `J2–J4 3V3` (`3×`) | `J2..J4 P7` → `V3V3_2..V3V3_4` stub-up bores | `17.3–18.3 mm` | `29 mm` ea |

### 3D. Locked `T568B` RJ45 Pinout (All 4 Jacks — Verify Pin 1–8 Beep Before Soldering)
| RJ45 Pin | Cat5e/Cat6 Wire | Hub Connection (`Rev v1.4`) | Signal |
|---|---|---|---|
| **Pin 1** | `Org/W` | `47 Ω` (`R1/R3/R5/R7`) direct → `G6/G17/G9/G13` | `SCK` (`I2S0` Master `BCLK`) |
| **Pin 3** | `Grn/W` | `47 Ω` (`R2/R4/R6/R8`) direct → `G4/G15/G8/G11` | `WS` (`I2S0` Master `LRCLK`) |
| **Pin 5** | `Blu/W` | `J1+J2 → G5` (`100 kΩ` `R_PD0`); `J3+J4 → G10` (`100 kΩ` `R_PD1`) | `SD` (inline `47 Ω` at each mic drop) |
| **Pin 7** | `Brn/W` | Filtered `3V3_MIC` (`10 Ω` `R_RC` + `47 µF` + `0.1 µF`) | `VDD` (`3.3 V`) |
| **Pin 8** | `Brn` | `J1/J3 → GND` (Left); `J2/J4 → 10 kΩ (R_PU2/4) → 3.3 V` (Right) | `L/R` Channel Select |
| **Pins 2+4+6** | `Org + Blu + Grn` | Continuous `Z=0` bare `24 AWG` `GND` bus → `S3 P22` | Unified `GND` |

---

## 4. Bench Assembly & Verification Order
1. **Verify Honbay Pin 1 Orientation (5 sec):** Plug a crimped `T568B` patch cable into one Honbay jack and beep `Pin 1 (Org/W)` and `Pin 8 (Brn)` with a multimeter confirming `Pin 1 = -Y inner (+X) row` and `Pin 8 = +Y outer (-X) row` when the open contact window faces `-X`.
2. **Seat & Hot-Glue 4× Honbay Jacks:** Drop `J1–J4` into their pockets (pegs lock into `Ø3.25 mm` bores, open contact faces toward `-X`, plug latches toward `+X`). Apply hot glue strictly along the `+X` latch wall and pocket dividers — **zero glue on the `-X` open contact face**.
3. **Seat Discretes & Caps (Leave S3 Right Legs Unclipped!):**
   - Drop the left legs of `R_RC (10 Ω)` and `R1–R8 (47 Ω)` into the `X = -8.20` bores, seat bodies between the `1.15 mm` cradle ribs, and leave the full-length right legs pointing straight toward S3.
   - Drop the left legs of `R_PD0` and `R_PD1 (100 kΩ)` into the `X = -0.20` (`GND`) bores at `P5`/`P16`, seat bodies along `X = +0.60..+6.90`, leaving right legs pointing toward S3.
   - Bend `R_PU2` and `R_PU4 (10 kΩ)` into upright hairpins (`3.60 mm` leg pitch); drop top leg into `R_PU2_T`/`R_PU4_T` (`Z=0` moat) and leave bottom leg resting topside at `V3V3_2`/`V3V3_4` stub-up.
   - Drop `C1 (47 µF, − stripe toward +X)` and `C2 (104)` in the top cap bay (`-5.20 / -0.20`).
4. **Wire & Solder `Z=0` Underside:** Flip Base upside-down, press the `19` bare `24 AWG` traces into their `0.72 × 0.95 mm` grooves (stubbing `SD_J1..4`, `V3V3_2..4`, and `GND_POST` up `~5–15 mm` on top), solder all RJ45 window pins & discrete moats (`< 1 s`, `330 °C`, `63/37`), continuity-check `3.3 V ↔ GND` (`> 10 kΩ`, zero shorts), and seal the `Z=0` underside with Kapton/vinyl tape.
5. **Seat S3 & Land Direct Legs + 7 Silicone Hops:** Drop the `ESP32-S3-DevKitC-1` right-side up onto its `4` piers (headers hang freely in the open troughs, dual USB-C flush at `-Y`, hot-glue bare top corners only). Stair-step the `11` unclipped resistor right legs over the insulated `Z = 11.05 mm` PETG rest wall straight onto S3 `J1` pins (optional: slip an `8 mm` piece of stripped silicone jacket onto the bare spans if desired), bend the bare `GND_POST` stub onto `P22 (GND)`, solder the `3` red `3.3 V` and `4` blue `SD` topside silicone hops, snap the Lid shut, and mount to the ceiling joist via the two `#8` screw ears.
