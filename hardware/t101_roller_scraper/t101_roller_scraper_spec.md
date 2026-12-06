# Horizon T101 Treadmill Roller Scrapers — Hardware Specification (`v1.0`)

## Executive Summary

Custom **100% support-free PETG roller scraper heads** engineered for Dave Froriep's **Horizon T101** treadmill to clear caked lint, dust, and light grime from both the **Front Drive Roller (`Ø46.0 mm`)** and **Rear Idler Roller (`Ø42.0 mm`)** without removing the belt or deck. Each scraper pairs a `90°` roller-matched concave C-blade featuring **dual longitudinal (`35°`) and leading axial (`45°`) non-marring `0.80 mm` PETG chisel edges** with an ultra-low-profile (`+10.0 mm` total radial thickness) **universal dual-orientation stick spine** so a paint stir stick, yardstick, or dowel can be zip-tied either **parallel** (`Z`) or **perpendicular/tangential** (`X`) to reach through tight frame and belt gaps.

---

## 1. Ground-Truth Roller & Scraper Dimensions

| Parameter | Front Roller Scraper (`v1.0`) | Rear Roller Scraper (`v1.0`) | Engineering Notes |
| :--- | :---: | :---: | :--- |
| **Target Horizon T101 Roller OD** | `Ø46.00 mm` (`R_in = 23.00 mm`) | `Ø42.00 mm` (`R_in = 21.00 mm`) | Matches Horizon T101 `46 / 42 mm` roller spec (front matches `45.0 mm` within `<= 0.20 mm` across arc) |
| **Concave Blade Arc & Height** | `90°` (`±45°`) × `60.00 mm` | `90°` (`±45°`) × `60.00 mm` | Full-stroke contact without digging into deck or belt edge |
| **Blade Wall / Scraping Nose** | `4.20 mm` body / `0.80 mm` nose | `4.20 mm` body / `0.80 mm` nose | `2` solid PETG perimeters at tip — rigid yet softer than steel rollers |
| **Chisel Bevel Geometry** | `35°` flanks + `45°` top axial | `35°` flanks + `45°` top axial | Scrapes on both axial push strokes and circumferential roller rotation |
| **Radial Profile (`R_in` to Back)** | `+10.00 mm` (`Y_back = 33.00 mm`) | `+10.00 mm` (`Y_back = 31.00 mm`) | Ultra-slim profile slides easily into tight roller-to-deck clearances |
| **Stick Spine Width & Seat** | `20.00 mm` (`2× 7.0 mm` flat rails + `120°` V-groove) | `20.00 mm` (`2× 7.0 mm` flat rails + `120°` V-groove) | Flat paint sticks/yardsticks sit flush; round dowels self-center in `1.20 mm` V-groove |
| **Zip-Tie Pass-Through Tunnels** | `2×` Transverse `X` (`6.5 × 2.6 mm`, `45°` peak) + `1×` Vertical `Z` (`6.5 × 2.6 mm`) | `2×` Transverse `X` (`6.5 × 2.6 mm`, `45°` peak) + `1×` Vertical `Z` (`6.5 × 2.6 mm`) | Fits standard `4.8 mm` nylon cable ties in either stick orientation |
| **Build-Plate Anti-Elephant Chamfer** | `0.80 mm × 45°` (`DRC 29`) | `0.80 mm × 45°` (`DRC 29`) | Clean `Z = 0.00 mm` perimeter relief on outer arc & spine |

---

## 2. Bill of Materials (BOM)

| Item | Qty | Specification / Part | Purpose | Source / Status |
| :---: | :---: | :--- | :--- | :--- |
| 1 | 1 | **Front Roller Scraper (`v1.0`)** (`models/t101_roller_scraper_front_46mm_v1_0.step`) | Scrapes caked lint off Horizon T101 front drive roller (`Ø46.0 mm`) | Flash Studio PETG (`models/`) |
| 2 | 1 | **Rear Roller Scraper (`v1.0`)** (`models/t101_roller_scraper_rear_42mm_v1_0.step`) | Scrapes caked lint off Horizon T101 rear idler roller (`Ø42.0 mm`) | Flash Studio PETG (`models/`) |
| 3 | 1–2 | **Wood Paint Stir Stick / Yardstick / `Ø10–19 mm` Dowel** | Rigid extension handle strapped to `+Y` spine | Shop stock / hardware store |
| 4 | 2–4 | **Standard Nylon Cable Ties (`4.8 mm` width, `>= 150 mm` long)** | Locks handle in parallel (`X` tunnels) or tangential (`Z` channel) orientation | Shop stock |

---

## 3. Flash Studio Production Print Settings (Adventurer 5M Pro)

- **Filament Preset:** `PETG - Anti-Stringing`
- **Process Preset:** `PETG - Strength 0.20mm`
- **Orientation & Supports:** Import both `.step` files directly — both parts already rest flat on `Z = 0.00 mm` (`90°` blade axis vertical) with **0% supports** (`DRC 29` verified).

---

## 4. Gate 4 & Gate 5 Verification + Interactive Inspector

- **Gate 4 OpenCASCADE BRep Verification (`build_t101_roller_scraper_cad.py` + `verify_cad_kernel.py --mechanical` — 100% PASS):**
  - **Front `46.0 mm` (`t101_roller_scraper_front_46mm_v1_0.step`):** Single valid watertight solid (`33.66 × 16.74 × 60.00 mm`, `13,882.0 mm³`, `179.3 mm²` flat `Z = 0` bed, `0` overhangs per `DRC 29`), `0.0000 mm³` roller intrusion, `0.0000 mm³` collision across `2×` transverse & `1×` vertical zip ties + flat stick.
  - **Rear `42.0 mm` (`t101_roller_scraper_rear_42mm_v1_0.step`):** Single valid watertight solid (`30.83 × 16.15 × 60.00 mm`, `13,261.9 mm³`, `170.2 mm²` flat `Z = 0` bed, `0` overhangs per `DRC 29`), `0.0000 mm³` roller intrusion, `0.0000 mm³` collision across `2×` transverse & `1×` vertical zip ties + flat stick.
  - **Spec Compliance (`DRC 22 --mechanical`):** Executive Summary & BOM table verified via `verify_cad_kernel.py`.
- **Interactive Pan-and-Zoom Visual Inspector (`DRC 43`):** [t101_roller_scraper_inspector.html](file:///C:/Users/davef/.gemini/antigravity/brain/39455f05-653d-4b55-b719-ffca6370317a/t101_roller_scraper_inspector.html)
- **PyVista 3D Verification Renders (`DRC 33`):**
  - [t101_roller_scraper_brep_3d.png](file:///C:/Users/davef/.gemini/antigravity/brain/39455f05-653d-4b55-b719-ffca6370317a/t101_roller_scraper_brep_3d.png)
  - [t101_roller_scraper_context_3d.png](file:///C:/Users/davef/.gemini/antigravity/brain/39455f05-653d-4b55-b719-ffca6370317a/t101_roller_scraper_context_3d.png)
