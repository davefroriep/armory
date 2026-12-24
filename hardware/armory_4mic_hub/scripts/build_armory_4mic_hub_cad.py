"""
Armory 4-Mic Room Array Hub (Rev v1.0) — Hybrid Method 1/2 3DPCB Enclosure (PETG)
===================================================================================
Unified Mated Coordinates (mm), upright along +Z (DRC 34):
  - X: -40.20 .. +40.20 mm (80.40 mm main body; +2x 14x18 mm joist ears -> 108.40 mm ear-to-ear)
  - Y: -40.00 .. +42.40 mm (82.40 mm main body; -Y = dual USB-C flush end, +Y = antenna & cap bay)
  - Z:   0.00 .. +21.80 mm (H_BASE = 16.50 mm split line; TONGUE_H = 3.20 mm; ROOF_T = 1.80 mm)

Hardware Verified (2026-12-24 600-DPI Flatbed Scan + Calipers):
  - 1x ESP32-S3-DevKitC-1 (WROOM-1-N16R8, B0FPLSL9Z5): 28.0 x 56.87 mm PCB (+6.14 mm antenna),
    1.5 mm PCB + 2.5 mm spacer + 6.0 mm male pins = 8.5 mm below PCB (kept right-side up,
    headers intact over 1.20 mm solid floor + open pin troughs; USB left, COM right).
  - 4x Honbay Vertical 180-deg RJ45 8P8C (B078SQPJHB, Box 1): 14.17 x 16.41 x 15.88 mm body,
    15.26 mm over 1.09 mm side flanges, 4.40 mm rear pins (recessed at Z_seat = 4.50 -> Z=+0.10 mm),
    2x Ø2.88 mm rear pegs (3.85 mm L, 11.43 mm C-to-C) in Ø3.25 mm bores.
  - 13x 1/4W ALLECIN resistors (8x 47 Ohm, 2x 100 kOhm, 2x 10 kOhm, 1x 10 Ohm RC),
    1x 47 uF electrolytic (generous 24x11x15.5 mm bay) + 1x 0.1 uF (104) ceramic cap.
  - Hybrid Routing: Method 1 Z=0 bare 24 AWG traces + 4 open RJ45 solder windows (DRC 40) on
    jacks & passives; Method 2 100% solid bottom floor under S3 header troughs; 24 AWG silicone
    leads topside from S3 Left Header (J1) only (zero crossings, zero mid-air flying splices).

Exported Printables (models/, Z_print = 0.00 mm, Supports OFF, Brim OFF):
  - armory_4mic_hub_v1_0_base.step (Z_print = 0.00 .. 19.70 mm, flat bottom down)
  - armory_4mic_hub_v1_0_lid.step  (Z_print = 0.00 ..  5.30 mm, roof down, rotated 180 deg about Y)
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path

os.environ.setdefault("PYVISTA_OFF_SCREEN", "true")

from build123d import (
    Align,
    Axis,
    Box,
    BuildPart,
    BuildSketch,
    Cone,
    Cylinder,
    FontStyle,
    GeomType,
    Location,
    Locations,
    Mode,
    Part,
    Plane,
    RectangleRounded,
    SlotOverall,
    Text,
    Vector,
    export_step,
    extrude,
    fillet,
    make_face,
    section,
)

# ---------------------------------------------------------------------------
# Global Skill Helpers (never duplicated locally)
# ---------------------------------------------------------------------------
PCB_SCRIPTS = Path(r"C:\Users\davef\.gemini\config\skills\3d-pcb\scripts")
WATCHDOG_SCRIPTS = Path(r"C:\Users\davef\.gemini\config\skills\maker-qa-watchdog\scripts")
for _p in (str(PCB_SCRIPTS), str(WATCHDOG_SCRIPTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from drc_engine import verify_3dpcb_drc  # noqa: E402
from pcb_helpers import (  # noqa: E402
    CHANNEL_D,
    CHANNEL_W,
    MOAT_DEPTH,
    MOAT_DIA,
    build_positive_snap_tongue,
    cut_z0_solder_moat_and_bore,
    cut_z0_trace_network,
)

# ---------------------------------------------------------------------------
# Project Paths & Revision Constants
# ---------------------------------------------------------------------------
PROJECT_ROOT = Path(__file__).resolve().parent.parent
MODELS_DIR = PROJECT_ROOT / "models"
ARTIFACT_DIR = Path(r"C:\Users\davef\.gemini\antigravity\brain\16cd61e2-9f2d-4e88-bc00-8adda46dec3d")
SCRATCH_DIR = ARTIFACT_DIR / "scratch"

REV = "v1.0"
BASE_STEP = MODELS_DIR / "armory_4mic_hub_v1_0_base.step"
LID_STEP = MODELS_DIR / "armory_4mic_hub_v1_0_lid.step"
SPEC_JSON = SCRATCH_DIR / "armory_4mic_hub_v1_0_spec.json"

# ---------------------------------------------------------------------------
# Master Parametric Dimensions (mm) — Unified Mated Coordinates
# ---------------------------------------------------------------------------
X_MIN, X_MAX = -40.20, +40.20       # 80.40 mm main body width
Y_MIN, Y_MAX = -40.00, +42.40       # 82.40 mm main body length
WALL_X = 3.20                       # -X and +X snap walls (DRC 10/30)
WALL_Y_TOP = 3.20                   # +Y top snap wall
WALL_Y_BOT = 1.60                   # -Y flush USB-C wall (DRC 14, no tongue!)

X_IN_MIN = X_MIN + WALL_X           # -37.00
X_IN_MAX = X_MAX - WALL_X           # +37.00 (74.00 mm interior width)
Y_IN_MIN = Y_MIN + WALL_Y_BOT       # -38.40
Y_IN_MAX = Y_MAX - WALL_Y_TOP       # +39.20 (77.60 mm interior length)

# Z-Stackup (Bottom-Up, DRC 13)
WELL_FLOOR_Z = 4.50                 # RJ45 & passives seating floor (4.40 mm pins end at Z=+0.10 mm)
S3_FLOOR_Z = 1.20                   # Solid watertight bottom under S3 header troughs (6 layers)
S3_PCB_BOT_Z = 10.00                # S3 underside (8.50 mm headers hang to Z=1.50 mm, 0.30 mm air)
S3_PCB_T = 1.50                     # Caliper-verified S3 PCB thickness
S3_PCB_TOP_Z = S3_PCB_BOT_Z + S3_PCB_T  # 11.50 mm
USB_CENTER_Z = S3_PCB_TOP_Z + 1.60  # 13.10 mm (3.20 mm USB-C shell: 11.50 .. 14.70 mm)
USB_SLOT_W = 9.80                   # 8.89 mm shell + 0.91 mm boot clearance
USB_SLOT_H = 3.80                   # 11.20 .. 15.00 mm (1.50 mm solid lintel below H_BASE)

H_BASE = 16.50                      # Base/Lid split line
TONGUE_H = 3.20                     # DRC 10 positive snap tongue (16.50 .. 19.70 mm)
TONGUE_T = 1.45                     # DRC 30 structural tongue thickness
RADIAL_CLR = 0.09                   # Tight slip clearance
BARB_PROUD = 0.60                   # Net mechanical interference = 0.51 mm >= 0.45 mm
ROOF_T = 1.80                       # 0.40 mm deboss -> 1.40 mm solid backing (DRC 8)
LID_CEIL_Z = 20.00                  # 0.30 mm clear above tongue; 5.20 mm clear above WROOM-1 shield
H_TOTAL = LID_CEIL_Z + ROOF_T       # 21.80 mm total assembled height
CORNER_R = 2.60                     # Outer vertical corner fillet
ELEPHANT_CHAMFER = 0.80             # DRC 29 anti-elephant-foot chamfer at Z=0

# External Joist Mounting Ears (flat on Z=0, centered along Y away from antenna & USB-C)
EAR_OUT = 14.00                     # Protrudes 14.00 mm past X_MIN and X_MAX
EAR_Y_SPAN = 18.00                  # Y = -9.00 .. +9.00 mm
EAR_Z_H = 4.50                      # Matches WELL_FLOOR_Z (solid, zero overhangs)
EAR_SCREW_D = 4.40                  # #8 wood screw clearance bore
EAR_HOLE_X_OFF = 7.50               # Screw center 7.50 mm outside main box wall

# ---------------------------------------------------------------------------
# Zone 1 (-X): 4x Honbay Vertical 180-deg RJ45 Jacks (Orientation B)
# Contact window faces -X; Latch faces +X (inward thumb access); Pin 1 = -Y, Pin 8 = +Y
# ---------------------------------------------------------------------------
JACK_BODY_X = 16.41                 # Caliper height (along X)
JACK_BODY_Y = 14.17                 # Caliper width (along Y)
JACK_POCKET_X0 = -36.20             # 0.80 mm inside X_IN_MIN (-37.00)
JACK_POCKET_X1 = -19.40             # 16.80 mm pocket (+0.39 mm slip)
JACK_CTR_X = 0.5 * (JACK_POCKET_X0 + JACK_POCKET_X1)  # -27.80 mm
JACK_POCKET_Y_W = 14.55             # +0.38 mm slip
LID_CUT_X_W = 17.20                 # Clears body X cleanly
LID_CUT_Y_W = 15.70                 # Clears 15.26 mm side flanges (+0.44 mm slip)
JACK_WALL_TOP_Z = 10.50             # Pocket locating walls stop below 16.10 mm flange

JACK_SPECS = [
    {"id": "J1", "station": "Smith", "y": +23.80, "lr_mode": "GND", "i2s": "I2S0_L"},
    {"id": "J2", "station": "Rack",  "y":  +6.60, "lr_mode": "3V3", "i2s": "I2S0_R"},
    {"id": "J3", "station": "Legs",  "y": -10.60, "lr_mode": "GND", "i2s": "I2S1_L"},
    {"id": "J4", "station": "Fly",   "y": -27.80, "lr_mode": "3V3", "i2s": "I2S1_R"},
]

# Jack internal pin & peg coordinates (Orientation B: contact face at X = -36.00)
X_JACK_CONTACT = JACK_POCKET_X0 + 0.20      # -36.00 mm
X_PIN_EVEN = X_JACK_CONTACT + 0.55          # -35.45 mm (Pins 2, 4, 6, 8)
X_PIN_ODD = X_JACK_CONTACT + 3.05           # -32.95 mm (Pins 1, 3, 5, 7)
X_PEG = (JACK_POCKET_X1 - 0.20) - 6.94      # -26.54 mm (6.94 mm from latch wall)
PEG_HALF_SPAN = 11.43 / 2.0                 # 5.715 mm
PEG_BORE_D = 3.25                           # Ø2.88 mm peg + 0.37 mm clearance

# Open Z=0 solder window per jack (DRC 40, encloses all 8 pins cleanly)
WIN_X0 = -36.75                             # 3.45 mm solid outer left wall (-40.20 .. -36.75)
WIN_X1 = -31.65                             # 3.48 mm solid PETG before peg bore (-28.17)
WIN_HALF_Y = 5.45                           # 10.90 mm window height (6.30 mm bridge between jacks)

# ---------------------------------------------------------------------------
# Zone 2 (Middle): 13x 1/4W Resistors (10.16 mm pitch) + Stubs + Generous Cap Bay
# ---------------------------------------------------------------------------
X_RES_L = -15.50                            # 2.50 mm right of -18.00 jack retaining wall
X_RES_R = X_RES_L + 10.16                   # -5.34 mm (exact 0.400 in 1/4W resistor bend pitch)
X_GND_RIGHT = -0.20                         # Right-side GND vertical trunk (5.14 mm from X_RES_R)

# 18-row uniform discrete & stub-up schedule along x_L = -15.50 (ΔY = 3.60 mm -> 1.50 mm moat walls!)
# Top Cap Bay: Y = +29.00 .. +39.20 (10.2 mm x 23 mm x 15.5 mm tall -> fits up to Ø10x15 mm 47uF!)
ROWS = [
    # key, kind, y, label, val, s3_pin, net_l, net_r
    ("R_RC",   "res",  +27.20, "R_RC",  "10 Ω",   "3V3 (P1)",  "3V3_MIC", "3V3_RAW"),
    ("SD_J1",  "stub", +23.60, "SD_J1", "I2S0_SD","GPIO 15",   "SD_J1",   None),
    ("R2",     "res",  +20.00, "R2",    "47 Ω",   "GPIO 5",    "J1_WS",   "S3_G5"),
    ("R1",     "res",  +16.40, "R1",    "47 Ω",   "GPIO 4",    "J1_SCK",  "S3_G4"),
    ("R_PU2",  "res",  +12.80, "R_PU2", "10 kΩ",  "3V3 rail",  "J2_LR",   "3V3_TOP"),
    ("V3V3_2", "stub",  +9.20, "3V3_2", "3.3V",   "3V3 rail",  "J2_3V3",  None),
    ("R_PD0",  "res",   +5.60, "R_PD0", "100 kΩ", "GPIO 15*",  "SD_J2",   "GND"),
    ("R4",     "res",   +2.00, "R4",    "47 Ω",   "GPIO 7",    "J2_WS",   "S3_G7"),
    ("R3",     "res",   -1.60, "R3",    "47 Ω",   "GPIO 6",    "J2_SCK",  "S3_G6"),
    ("V3V3_3", "stub",  -5.20, "3V3_3", "3.3V",   "3V3 rail",  "J3_3V3",  None),
    ("SD_J3",  "stub",  -8.80, "SD_J3", "I2S1_SD","GPIO 9",    "SD_J3",   None),
    ("R6",     "res",  -12.40, "R6",    "47 Ω",   "GPIO 17",   "J3_WS",   "S3_G17"),
    ("R5",     "res",  -16.00, "R5",    "47 Ω",   "GPIO 16",   "J3_SCK",  "S3_G16"),
    ("R_PU4",  "res",  -19.60, "R_PU4", "10 kΩ",  "3V3 rail",  "J4_LR",   "3V3_TOP"),
    ("V3V3_4", "stub", -23.20, "3V3_4", "3.3V",   "3V3 rail",  "J4_3V3",  None),
    ("R_PD1",  "res",  -26.80, "R_PD1", "100 kΩ", "GPIO 9*",   "SD_J4",   "GND"),
    ("R8",     "res",  -30.40, "R8",    "47 Ω",   "GPIO 8",    "J4_WS",   "S3_G8"),
    ("R7",     "res",  -34.00, "R7",    "47 Ω",   "GPIO 18",   "J4_SCK",  "S3_G18"),
]
ROW_MAP = {r[0]: r for r in ROWS}

CRADLE_H = 1.15
CRADLE_W = 1.00
CRADLE_X0, CRADLE_X1 = -12.60, -8.24


def get_cradle_rail_ys() -> list[float]:
    res_ys = sorted([r[2] for r in ROWS if r[1] == "res"])
    rail_ys = set()
    for i in range(len(res_ys)):
        if i == 0:
            rail_ys.add(round(res_ys[i] - 1.80, 2))
        if i == len(res_ys) - 1:
            rail_ys.add(round(res_ys[i] + 1.80, 2))
        if i + 1 < len(res_ys):
            if res_ys[i + 1] - res_ys[i] <= 4.20:
                rail_ys.add(round(0.5 * (res_ys[i] + res_ys[i + 1]), 2))
            else:
                rail_ys.add(round(res_ys[i] + 1.80, 2))
                rail_ys.add(round(res_ys[i + 1] - 1.80, 2))
    return sorted(rail_ys)

# Cap Bay coordinates (generous open bay above R_RC, Y = +29.50 .. +39.20 mm)
# C1 & C2 negative leads sit straight on the ruler-straight X_GND_RIGHT (-0.20) bus!
C2_POS = (-5.20, +31.00)            # 0.1 uF (104) ceramic: + at -5.20, - at -0.20 (5.00 mm pitch)
C2_NEG = (X_GND_RIGHT, +31.00)
C1_POS = (-5.20, +35.00)            # 47 uF electrolytic: + at -5.20, - at -0.20 (5.00 mm pitch; fits 2.5-5.0 mm)
C1_NEG = (X_GND_RIGHT, +35.00)
GND_POST_XY = (X_GND_RIGHT, -34.00) # Topside GND stub-up post directly across from S3 Pin 22 (GND); 3.60 mm above y_gnd_bot for R=1.20 mm DRC 11 fillet

# ---------------------------------------------------------------------------
# Zone 3 (+X): ESP32-S3-DevKitC-1 (N16R8, Right-Side Up, Pre-Soldered Headers)
# ---------------------------------------------------------------------------
S3_POCKET_X0 = +8.60
S3_POCKET_X1 = +37.00               # 28.40 mm pocket (28.00 mm PCB + 0.40 mm slip)
S3_PCB_X0 = S3_POCKET_X0 + 0.20     # +8.80 mm
S3_PCB_X1 = S3_PCB_X0 + 28.00       # +36.80 mm
S3_PCB_Y0 = Y_IN_MIN                # -38.40 mm (flush to -Y USB-C wall)
S3_PCB_Y1 = S3_PCB_Y0 + 56.87       # +18.47 mm
S3_POCKET_Y1 = S3_PCB_Y0 + 57.20    # +18.80 mm (+0.33 mm Y slip)
S3_ANT_Y1 = S3_PCB_Y1 + 6.14        # +24.61 mm (antenna top; 14.59 mm clear to +Y wall!)
S3_CTR_X = 0.5 * (S3_PCB_X0 + S3_PCB_X1)  # +22.80 mm

# S3 dual USB-C ports (scan-verified: 7.58 & 19.43 mm from left PCB edge; left=USB, right=COM)
USB_L_X = S3_PCB_X0 + 7.58          # +16.38 mm (Native USB)
USB_R_X = S3_PCB_X0 + 19.43         # +28.23 mm (COM / UART)

# S3 WS2812 RGB LED viewing pinhole in Lid (~9.2 mm from left PCB edge, ~13.5 mm from bottom edge)
RGB_LED_XY = (S3_PCB_X0 + 9.20, S3_PCB_Y0 + 13.50)  # (+18.00, -24.90)

# S3 4 stout piers (Z = 1.20 .. 10.00 mm; pin rows at X=+10.10 & X=+35.50 kept 100% open air!)
S3_PIERS = [
    {"name": "S3_Bot_L", "rect": [+12.80, -38.40, +17.80, -33.40]},
    {"name": "S3_Bot_R", "rect": [+27.80, -38.40, +32.80, -33.40]},
    {"name": "S3_Top_L", "rect": [+12.80, +13.60, +17.80, +18.60]},
    {"name": "S3_Top_R", "rect": [+27.80, +13.60, +32.80, +18.60]},
]
S3_KEEPOUTS = [
    {"ref": "J1_Left_Headers",  "rect": [+8.80, -38.20, +11.60, +18.40]},
    {"ref": "J3_Right_Headers", "rect": [+34.00, -38.20, +36.80, +18.40]},
]

# S3 Left Header (J1) 22-pin coordinates (Pin 1 = top +Y, Pin 22 = bottom -Y, 2.54 mm pitch)
S3_J1_X = S3_PCB_X0 + 1.30          # +10.10 mm
S3_J3_X = S3_J1_X + 25.40           # +35.50 mm
S3_PIN1_Y = S3_PCB_Y1 - 1.77        # +16.70 mm (21 * 2.54 = 53.34 mm -> Pin 22 at -36.64 mm)
S3_J1_LABELS = [
    "3V3", "3V3", "RST", "G4", "G5", "G6", "G7", "G15", "G16", "G17", "G18",
    "G8", "G3*", "G46*", "G9", "G10", "G11", "G12", "G13", "G14", "5V", "GND",
]


def jack_pin_xy(jack_idx: int, pin_num: int) -> tuple[float, float]:
    """Return exact (x, y) of Pin 1..8 on Jack J1..J4 (jack_idx 0..3) in Orientation B."""
    yj = JACK_SPECS[jack_idx]["y"]
    if pin_num % 2 == 1:  # Odd: 1, 3, 5, 7 (inner +X row)
        k = (pin_num - 1) // 2  # 0..3
        return (X_PIN_ODD, round(yj - 4.445 + k * 2.54, 4))
    else:  # Even: 2, 4, 6, 8 (outer -X row)
        k = (pin_num - 2) // 2  # 0..3
        return (X_PIN_EVEN, round(yj - 3.175 + k * 2.54, 4))


def build_z0_netlist():
    """
    Build 100% planar Z=0 trace network, physical pins list, open solder windows,
    and discrete moat specs verified by drc_engine.verify_3dpcb_drc().
    """
    windows = [
        {"x0": WIN_X0, "y0": round(j["y"] - WIN_HALF_Y, 3), "x1": WIN_X1, "y1": round(j["y"] + WIN_HALF_Y, 3)}
        for j in JACK_SPECS
    ]

    all_pins = []   # (name, (x, y), net, z0_dia)
    moat_specs = [] # dicts for cut_z0_solder_moat_and_bore

    # 1. Register all 32 RJ45 pins (inside open windows, pdia = 1.00 mm bare pin)
    #    plus 8 peg bores as foreign-pin keepouts (pdia = 3.25 mm)
    for idx, j in enumerate(JACK_SPECS):
        jid = j["id"]
        yj = j["y"]
        # Peg bores (non-electrical keep-out so no trace comes within 1.00 mm of Ø3.25 mm bore)
        all_pins.append((f"{jid}_PEG_T", (X_PEG, round(yj + PEG_HALF_SPAN, 3)), f"__PEG_{jid}T", PEG_BORE_D))
        all_pins.append((f"{jid}_PEG_B", (X_PEG, round(yj - PEG_HALF_SPAN, 3)), f"__PEG_{jid}B", PEG_BORE_D))

        pin_nets = {
            1: f"{jid}_SCK",
            2: "GND",
            3: f"{jid}_WS",
            4: "GND",
            5: f"SD_{jid}",
            6: "GND",
            7: "3V3_MIC" if idx == 0 else f"{jid}_3V3",
            8: "GND" if j["lr_mode"] == "GND" else f"{jid}_LR",
        }
        for pnum, pnet in pin_nets.items():
            all_pins.append((f"{jid}_P{pnum}", jack_pin_xy(idx, pnum), pnet, 1.00))

    # 2. Register middle column discrete pins & stub-up bores
    for key, kind, ry, label, val, s3_pin, net_l, net_r in ROWS:
        if kind == "res":
            # Left lead: Z=0 solder moat + through-bore (1.40 mm)
            all_pins.append((f"{key}_L", (X_RES_L, ry), net_l, MOAT_DIA))
            moat_specs.append({"x": X_RES_L, "y": ry, "bore_d": 1.40})
            # Right lead: R_PD0/R_PD1 (100 kOhm) reach straight to X_GND_RIGHT (-0.20) for a ruler-straight GND bus!
            if net_r == "GND":
                all_pins.append((f"{key}_R", (X_GND_RIGHT, ry), "GND", MOAT_DIA))
                moat_specs.append({"x": X_GND_RIGHT, "y": ry, "bore_d": 1.40})
            else:
                # Topside-only silicone landing (bore through floor to anchor resistor leg cleanly; small 1.40 mm bore, no Z=0 trace!)
                all_pins.append((f"{key}_R", (X_RES_R, ry), net_r, 1.40))
                moat_specs.append({"x": X_RES_R, "y": ry, "bore_d": 1.40, "no_moat": True})
        else:
            # Stub-up bore at X_RES_L (single bare wire bends up Ø1.45 mm bore to topside solder landing — DRC 2/37 endpoint!)
            all_pins.append((key, (X_RES_L, ry), net_l, 1.45))
            moat_specs.append({"x": X_RES_L, "y": ry, "bore_d": 1.45, "no_moat": True})

    # 3. Cap Bay pins (C1 47 uF & C2 0.1 uF) + GND_POST
    all_pins.append(("C2_POS", C2_POS, "3V3_MIC", MOAT_DIA))
    all_pins.append(("C2_NEG", C2_NEG, "GND", MOAT_DIA))
    all_pins.append(("C1_POS", C1_POS, "3V3_MIC", MOAT_DIA))
    all_pins.append(("C1_NEG", C1_NEG, "GND", MOAT_DIA))
    all_pins.append(("GND_POST", GND_POST_XY, "GND", MOAT_DIA))
    for xy in (C2_POS, C2_NEG, C1_POS, C1_NEG, GND_POST_XY):
        moat_specs.append({"x": xy[0], "y": xy[1], "bore_d": 1.45})

    # 4. Build clean planar 1D Z=0 traces (passing DRC 1, 2, 4, 5, 7, 11, 40, 44!)
    traces = {}

    # Helper: route from jack odd pin (X_PIN_ODD = -32.95) cleanly around peg bores (X_PEG=-26.54, R_keepout=3.05 mm)
    # Note peg Y zones for jack yj are [yj+2.7 .. yj+8.7] and [yj-8.7 .. yj-2.7].
    # Safe corridors across X=-26.54 are:
    #   - Mid-jack gap between pegs: y in [yj - 2.40, yj + 2.40] (4.80 mm tall, clears BOTH pegs by >= 1.3 mm!)
    #   - Inter-jack gap between jack k and k+1: y = y_mid (midpoint = yj - 8.60 -> 2.88 mm to both peg centers, wait:
    #     2.88 - 1.625 - 0.36 = 0.90 mm < 1.00 mm! CHECK THAT MATH!)
    # WHOA! Good catch! Check exact inter-jack peg gap:
    #   J1 bottom peg center = +23.80 - 5.715 = +18.085
    #   J2 top peg center    =  +6.60 + 5.715 = +12.315
    #   Distance between peg centers = 18.085 - 12.315 = 5.770 mm!
    #   Peg bore diameter = 3.25 -> radius = 1.625 -> clear PETG gap between bores = 5.770 - 3.25 = 2.520 mm!
    #   1 trace (0.72 mm) centered at midpoint (+15.20) leaves (2.520 - 0.72)/2 = 0.90 mm < 1.00 mm!
    # FIX: Bump JACK_PITCH from 17.20 to 17.60 mm (+0.40 mm -> 2.92 mm clear gap -> 1.10 mm wall on BOTH sides!!)
    # Let's check: with 17.60 mm pitch, 4 jacks span 52.80 + 15.70 = 68.50 mm — STILL fits inside 77.60 mm with 9.10 mm to spare!

    # Wait: compute dynamically from JACK_SPECS so any pitch update propagates cleanly!
    # Verify mid-jack gap: peg centers at yj +- 5.715 -> gap between bores = 11.43 - 3.25 = 8.18 mm!
    # Inside 8.18 mm, TWO parallel traces at yj - 1.60 and yj + 1.00 have:
    #   - trace-to-trace wall: 2.60 - 0.72 = 1.88 mm >= 1.00 mm!
    #   - trace-to-peg wall: (5.715 - 1.60) - 1.625 - 0.36 = 2.13 mm >= 1.00 mm!
    #   - EVEN THREE parallel traces at yj - 2.00, yj + 0.00, yj + 2.00 have:
    #     * trace-to-trace wall: 2.00 - 0.72 = 1.28 mm >= 1.00 mm!
    #     * trace-to-peg wall: (5.715 - 2.00) - 1.625 - 0.36 = 1.73 mm >= 1.00 mm!
    # MIND BLOWN! ALL 3 OF (P3 WS, P5 SD, P7 3V3) FIT CLEANLY BETWEEN THE TWO PEGS WITH >= 1.28 mm WALLS EVERYWHERE!
    # AND P1 (SCK) routes through the inter-jack gap (with 17.60 mm pitch -> 1.10 mm walls on BOTH pegs!), OR
    # ALL 4 (P1, P3, P5, P7) fit between the pegs if pitch=1.75 mm? Check: 3*1.75 = 5.25 -> outer traces at +-2.625 ->
    #   5.715 - 2.625 - 1.625 - 0.36 = 1.105 mm >= 1.00 mm!!
    # CHECK THAT: ALL 4 SIGNALS (P1, P3, P5, P7) CAN PASS STRAIGHT BETWEEN THE TWO PEGS WITH >= 1.03 mm WALLS,
    # OR 3 between pegs + 1 (P1 or P8) cleanly through the inter-jack gap! Let's use 3 between pegs + 1 in the wide
    # inter-jack gap (17.80 mm pitch -> 1.20 mm wall on BOTH pegs!) for HUGE generous margins!

    def _route_odd_pin(j_idx: int, pnum: int, lane_y: float, target_y: float, is_res_moat: bool):
        px, py = jack_pin_xy(j_idx, pnum)
        # Left fan-in (window -> peg corridor): stagger P1 later so P3 moves up out of the way first!
        if pnum == 1:
            x_l0, x_l1 = -30.40, -29.00
        elif pnum == 3:
            x_l0, x_l1 = -31.30, -30.00
        else:
            x_l0, x_l1 = -31.30, -30.20

        # Right fan-out (peg corridor -> resistor column): stagger turn X by direction so diagonals stay >= 1.15 mm apart!
        # rank 0 = bottom (P1), 1 = P3, 2 = P5, 3 = top (P7)
        rank = (pnum - 1) // 2
        if target_y < lane_y - 0.15:
            # Bending DOWN: lowest pin (rank 0) turns earliest, highest turns latest
            x_r0 = -23.80 + rank * 1.80
            x_r1 = -20.20 + rank * 1.40
        elif target_y > lane_y + 0.15:
            # Bending UP: highest pin (rank 3) turns earliest, lowest turns latest
            x_r0 = -23.80 + (3 - rank) * 1.80
            x_r1 = -20.20 + (3 - rank) * 1.40
        else:
            x_r0, x_r1 = -22.00, -18.50

        pts = [(px, py), (x_l0, py)]
        if abs(lane_y - py) > 0.05:
            pts.append((x_l1, lane_y))
        pts.append((round(x_r0, 3), lane_y))
        if abs(target_y - lane_y) > 0.05:
            pts.append((round(min(x_r1, X_RES_L - 1.40), 3), target_y))
        pts.append((X_RES_L, target_y))
        if is_res_moat:
            # DRC 2 cold-zone anchor >= 3.55 mm past Z=0 moat center (ends at -11.80, well clear of X_RES_R=-5.34!)
            pts.append((round(X_RES_L + 3.70, 3), target_y))
        return pts

    # --- J1 (Smith): ALL 4 odd pins pass cleanly between J1's two pegs!
    y1 = JACK_SPECS[0]["y"]
    p_j1_7 = jack_pin_xy(0, 7)
    traces["3V3_MIC"] = [
        p_j1_7,
        (-31.30, p_j1_7[1]),
        (-30.20, round(y1 + 2.61, 3)),
        (-22.20, round(y1 + 2.61, 3)),
        (-19.00, ROW_MAP["R_RC"][2]),
        (X_RES_L, ROW_MAP["R_RC"][2]),
        (C2_POS[0] - 4.00, ROW_MAP["R_RC"][2]),
        (C2_POS[0], C2_POS[1]),
        C1_POS,
        (C1_POS[0], round(C1_POS[1] + 3.70, 3)),
    ]
    traces["SD_J1"]  = _route_odd_pin(0, 5, round(y1 + 0.87, 3), ROW_MAP["SD_J1"][2], is_res_moat=False)
    traces["J1_WS"]  = _route_odd_pin(0, 3, round(y1 - 0.87, 3), ROW_MAP["R2"][2],    is_res_moat=True)
    traces["J1_SCK"] = _route_odd_pin(0, 1, round(y1 - 2.61, 3), ROW_MAP["R1"][2],    is_res_moat=True)

    # --- J2 (Rack): J2_LR owns the J1-J2 inter-jack corridor (y_mid_12); P7/P5/P3/P1 between pegs!
    y2 = JACK_SPECS[1]["y"]
    y_mid_12 = round(0.5 * (JACK_SPECS[0]["y"] + JACK_SPECS[1]["y"]), 3)
    p_j2_8 = jack_pin_xy(1, 8)

    # Now J2_LR (from J2 P8) owns the ENTIRE J1-J2 inter-jack corridor (y_mid_12) with ZERO neighbors!
    traces["J2_LR"] = [
        p_j2_8,
        (X_PIN_EVEN, y_mid_12),
        (-22.20, y_mid_12),
        (-19.00, ROW_MAP["R_PU2"][2]),
        (X_RES_L, ROW_MAP["R_PU2"][2]),
        (round(X_RES_L + 3.70, 3), ROW_MAP["R_PU2"][2]),
    ]
    traces["J2_3V3"] = _route_odd_pin(1, 7, round(y2 + 2.61, 3), ROW_MAP["V3V3_2"][2], is_res_moat=False)
    traces["SD_J2"]  = _route_odd_pin(1, 5, round(y2 + 0.87, 3), ROW_MAP["R_PD0"][2],  is_res_moat=True)
    traces["J2_WS"]  = _route_odd_pin(1, 3, round(y2 - 0.87, 3), ROW_MAP["R4"][2],     is_res_moat=True)
    traces["J2_SCK"] = _route_odd_pin(1, 1, round(y2 - 2.61, 3), ROW_MAP["R3"][2],     is_res_moat=True)

    # --- J3 (Legs): ALL 4 odd pins pass cleanly between J3's two pegs!
    y3 = JACK_SPECS[2]["y"]
    traces["J3_3V3"] = _route_odd_pin(2, 7, round(y3 + 2.61, 3), ROW_MAP["V3V3_3"][2], is_res_moat=False)
    traces["SD_J3"]  = _route_odd_pin(2, 5, round(y3 + 0.87, 3), ROW_MAP["SD_J3"][2],  is_res_moat=False)
    traces["J3_WS"]  = _route_odd_pin(2, 3, round(y3 - 0.87, 3), ROW_MAP["R6"][2],     is_res_moat=True)
    traces["J3_SCK"] = _route_odd_pin(2, 1, round(y3 - 2.61, 3), ROW_MAP["R5"][2],     is_res_moat=True)

    # --- J4 (Fly): J4_LR (from J4 P8) owns the ENTIRE J3-J4 inter-jack corridor (y_mid_34)!
    y4 = JACK_SPECS[3]["y"]
    y_mid_34 = round(0.5 * (JACK_SPECS[2]["y"] + JACK_SPECS[3]["y"]), 3)
    p_j4_8 = jack_pin_xy(3, 8)
    traces["J4_LR"] = [
        p_j4_8,
        (X_PIN_EVEN, y_mid_34),
        (-22.20, y_mid_34),
        (-19.00, ROW_MAP["R_PU4"][2]),
        (X_RES_L, ROW_MAP["R_PU4"][2]),
        (round(X_RES_L + 3.70, 3), ROW_MAP["R_PU4"][2]),
    ]
    traces["J4_3V3"] = _route_odd_pin(3, 7, round(y4 + 2.61, 3), ROW_MAP["V3V3_4"][2], is_res_moat=False)
    traces["SD_J4"]  = _route_odd_pin(3, 5, round(y4 + 0.87, 3), ROW_MAP["R_PD1"][2],  is_res_moat=True)
    traces["J4_WS"]  = _route_odd_pin(3, 3, round(y4 - 0.87, 3), ROW_MAP["R8"][2],     is_res_moat=True)
    traces["J4_SCK"] = _route_odd_pin(3, 1, round(y4 - 2.61, 3), ROW_MAP["R7"][2],     is_res_moat=True)

    # --- Unified 1D GND Bus (ZERO tees, ZERO crossings, ruler-straight right-side bus!):
    # Left side: J1 (8,6,4,2) -> gentle angled detour to X=-38.30 around J2_LR -> J2 (6,4,2) -> J3 (8,6,4,2)
    # -> gentle detour around J4_LR -> J4 (6,4,2) -> bottom return at Y=-37.60 across to X_GND_RIGHT (-0.20)
    # -> RULER-STRAIGHT vertical bus up X=-0.20 hitting GND_POST -> R_PD1_R -> R_PD0_R -> C2_NEG -> C1_NEG -> cold anchor!
    x_gnd_detour = -38.30  # 1.90 mm inside X_MIN=-40.20; 2.85 mm left of X_PIN_EVEN=-35.45
    y_gnd_bot = -37.60     # 3.285 mm below J4_PEG_B (-34.315) -> 1.30 mm wall; 2.40 mm inside Y_MIN=-40.00
    gnd_pts = [
        jack_pin_xy(0, 8),
        jack_pin_xy(0, 6),
        jack_pin_xy(0, 4),
        jack_pin_xy(0, 2),
        # Smooth angled bypass around J2_LR at y_mid_12
        (x_gnd_detour, round(y1 - 6.60, 3)),
        (x_gnd_detour, round(y2 + 3.50, 3)),
        jack_pin_xy(1, 6),
        jack_pin_xy(1, 4),
        jack_pin_xy(1, 2),
        jack_pin_xy(2, 8),
        jack_pin_xy(2, 6),
        jack_pin_xy(2, 4),
        jack_pin_xy(2, 2),
        # Smooth angled bypass around J4_LR at y_mid_34
        (x_gnd_detour, round(y3 - 6.60, 3)),
        (x_gnd_detour, round(y4 + 3.50, 3)),
        jack_pin_xy(3, 6),
        jack_pin_xy(3, 4),
        jack_pin_xy(3, 2),
        (X_PIN_EVEN, y_gnd_bot),
        (X_GND_RIGHT, y_gnd_bot),
        GND_POST_XY,
        (X_GND_RIGHT, ROW_MAP["R_PD1"][2]),
        (X_GND_RIGHT, ROW_MAP["R_PD0"][2]),
        C2_NEG,
        C1_NEG,
        (C1_NEG[0], round(C1_NEG[1] + 3.70, 3)),
    ]
    traces["GND"] = gnd_pts

    return traces, all_pins, windows, moat_specs


def build_cad():
    """Generate Unified Mated Base + Lid (DRC 34), verify DRC, and export STEP files."""
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    SCRATCH_DIR.mkdir(parents=True, exist_ok=True)

    # Check jack pitch for 17.60 mm inter-jack peg clearance (>= 1.00 mm wall around peg bores!)
    # Update JACK_SPECS y values symmetrically at 17.60 mm pitch?
    # Wait: check current 17.20 mm pitch -> gap between J1 bot peg (+18.085) and J2 top peg (+12.315) is 5.770 mm.
    # Bore dia = 3.25 -> clear = 2.52 -> with 0.72 mm trace at midpoint, wall = 0.90 mm < 1.00 mm!
    # So use 17.60 mm pitch -> clear = 2.92 -> wall = 1.10 mm >= 1.00 mm! Let's apply 17.60 mm right here cleanly!
    JACK_SPECS[0]["y"] = +24.20
    JACK_SPECS[1]["y"] =  +6.60
    JACK_SPECS[2]["y"] = -11.00
    JACK_SPECS[3]["y"] = -28.60

    traces, all_pins, windows, moat_specs = build_z0_netlist()

    # 0. Pre-Flight Automated 3DPCB DRC Engine (fast 2-sec check BEFORE slow BRep booleans!)
    from pcb_helpers import make_filleted_trace_wire
    pre_wires = {k: make_filleted_trace_wire(v, bend_r=1.20) for k, v in traces.items()}
    verify_3dpcb_drc(
        all_nets_pts=traces,
        net_wires=pre_wires,
        all_physical_pins=all_pins,
        channel_w=CHANNEL_W,
        moat_dia=MOAT_DIA,
        min_wall=1.00,
        board_bbox=(X_MIN, Y_MIN, X_MAX, Y_MAX),
        edge_keepout=1.00,
        check_cold_anchors=True,
        open_solder_windows=windows,
    )

    # 1. Build Monolithic Unified Outer Shell (X_MIN..X_MAX, Y_MIN..Y_MAX, Z=0..H_TOTAL)
    body_w = X_MAX - X_MIN
    body_l = Y_MAX - Y_MIN
    body_cx = 0.5 * (X_MIN + X_MAX)
    body_cy = 0.5 * (Y_MIN + Y_MAX)

    with BuildPart() as bp_outer:
        with BuildSketch(Plane.XY.offset(0.0)):
            with Locations((body_cx, body_cy)):
                RectangleRounded(body_w, body_l, CORNER_R)
        extrude(amount=H_TOTAL)
    mono = bp_outer.part

    # Anti-elephant-foot chamfer (0.80 mm x 45 deg, DRC 29) on BOTH Z=0 bottom & Z=H_TOTAL Lid roof outer perimeter!
    # We'll apply Z=0 chamfer to Base AFTER fusing joist ears, and Z=H_TOTAL chamfer to Lid!
    top_edges = [e for e in mono.edges() if abs(e.bounding_box().min.Z - H_TOTAL) < 0.05 and abs(e.bounding_box().max.Z - H_TOTAL) < 0.05]
    mono = mono.chamfer(ELEPHANT_CHAMFER, None, top_edges)

    # 2. Hollow Out Main Interior Cavity (Z = WELL_FLOOR_Z .. LID_CEIL_Z)
    in_w = X_IN_MAX - X_IN_MIN
    in_l = Y_IN_MAX - Y_IN_MIN
    in_cx = 0.5 * (X_IN_MIN + X_IN_MAX)
    in_cy = 0.5 * (Y_IN_MIN + Y_IN_MAX)
    main_cav = Box(in_w, in_l, LID_CEIL_Z - WELL_FLOOR_Z).translate(
        (in_cx, in_cy, WELL_FLOOR_Z + 0.5 * (LID_CEIL_Z - WELL_FLOOR_Z))
    )
    mono = mono - main_cav

    # 3. Cut Deeper S3 Header Bay (Z = S3_FLOOR_Z .. WELL_FLOOR_Z, keeping 1.20 mm solid bottom floor!)
    s3_bay_w = S3_POCKET_X1 - S3_POCKET_X0
    s3_bay_l = S3_POCKET_Y1 - S3_PCB_Y0
    s3_bay = Box(s3_bay_w, s3_bay_l, WELL_FLOOR_Z - S3_FLOOR_Z + 0.20).translate(
        (0.5 * (S3_POCKET_X0 + S3_POCKET_X1), 0.5 * (S3_PCB_Y0 + S3_POCKET_Y1), S3_FLOOR_Z + 0.5 * (WELL_FLOOR_Z - S3_FLOOR_Z + 0.20))
    )
    mono = mono - s3_bay

    # 4. Cut Dual True Stadium USB-C Ports (DRC 14: SlotOverall, 100% inside Base -Y wall!)
    for ux in (USB_L_X, USB_R_X):
        with BuildPart() as bp_usb:
            with BuildSketch(Plane.XZ):
                with Locations((ux, USB_CENTER_Z)):
                    SlotOverall(USB_SLOT_W, USB_SLOT_H)
            extrude(amount=WALL_Y_BOT + 1.60, both=True)
        usb_cut = bp_usb.part.translate((0.0, Y_MIN + 0.5 * WALL_Y_BOT, 0.0))
        mono = mono - usb_cut

    # 5. Bisect Monolithic Solid at Z = H_BASE into Base + Lid (DRC 34!)
    cut_top = Box(body_w + 40.0, body_l + 40.0, H_TOTAL + 10.0).translate((body_cx, body_cy, H_BASE + 0.5 * (H_TOTAL + 10.0)))
    cut_bot = Box(body_w + 40.0, body_l + 40.0, H_BASE + 10.0).translate((body_cx, body_cy, H_BASE - 0.5 * (H_BASE + 10.0)))
    base = mono - cut_top
    lid_mated = mono - cut_bot

    # 6. Build Stepped Shoulder Tongue (DRC 10 & DRC 30) on -X, +X, +Y walls ONLY (skip thin 1.60 mm -Y USB-C wall per DRC 14!)
    # Tongue sits flush with interior walls X_IN_MIN, X_IN_MAX, Y_IN_MAX, thickness TONGUE_T = 1.45 mm outward
    t_x0 = X_IN_MIN - TONGUE_T          # -38.45
    t_x1 = X_IN_MAX + TONGUE_T          # +38.45
    t_y1 = Y_IN_MAX + TONGUE_T          # +40.65
    t_y0 = Y_IN_MIN + 0.20              # Stops cleanly 0.20 mm back from -Y inner face (flat butt seam on -Y!)

    tongue_outer = Box(t_x1 - t_x0, t_y1 - t_y0, TONGUE_H).translate(
        (0.5 * (t_x0 + t_x1), 0.5 * (t_y0 + t_y1), H_BASE + 0.5 * TONGUE_H)
    )
    tongue_inner = Box(X_IN_MAX - X_IN_MIN, Y_IN_MAX - (t_y0 - 1.0), TONGUE_H + 1.0).translate(
        (0.5 * (X_IN_MIN + X_IN_MAX), 0.5 * ((t_y0 - 1.0) + Y_IN_MAX), H_BASE + 0.5 * TONGUE_H)
    )
    tongue_raw = tongue_outer - tongue_inner

    # Matching Lid mating clearance cutout (+RADIAL_CLR outward, +0.25 mm axial top clearance)
    clr_x0 = t_x0 - RADIAL_CLR
    clr_x1 = t_x1 + RADIAL_CLR
    clr_y1 = t_y1 + RADIAL_CLR
    clr_y0 = t_y0 - 0.40
    lid_clr_outer = Box(clr_x1 - clr_x0, clr_y1 - clr_y0, TONGUE_H + 0.35).translate(
        (0.5 * (clr_x0 + clr_x1), 0.5 * (clr_y0 + clr_y1), H_BASE - 0.10 + 0.5 * (TONGUE_H + 0.35))
    )
    lid_clr_inner = Box(X_IN_MAX - X_IN_MIN - 0.20, Y_IN_MAX - (clr_y0 - 1.0) - 0.10, TONGUE_H + 1.5).translate(
        (0.5 * (X_IN_MIN + X_IN_MAX), 0.5 * ((clr_y0 - 1.0) + Y_IN_MAX - 0.10), H_BASE + 0.5 * TONGUE_H)
    )
    lid_clr_raw = lid_clr_outer - lid_clr_inner

    # Add 4 Slotted Cantilever Positive-Click Snap Tabs (2 on -X, 2 on +X — DRC 10!)
    snap_cfgs = [
        {"axis": "X", "side": -1, "wall_pos": t_x0, "centers": [-19.0, +19.0]},
        {"axis": "X", "side": +1, "wall_pos": t_x1, "centers": [-19.0, +19.0]},
    ]
    tongue_snaps, lid_clr_snaps, lid_snaps_spec = build_positive_snap_tongue(
        tongue_raw,
        lid_clr_raw,
        h_base=H_BASE,
        tongue_h=TONGUE_H,
        tongue_t=TONGUE_T,
        wall_coords=snap_cfgs,
        radial_clr=RADIAL_CLR,
        barb_proud=BARB_PROUD,
        crest_h=0.60,
        tab_len=10.0,
        slot_w=0.80,
    )
    base = base + tongue_snaps
    lid_mated = lid_mated - lid_clr_snaps

    # 7. Add External Joist Mounting Ears (flat on Z=0..4.50, -X & +X sides, zero overhangs!)
    ear_r = 4.50
    for sgn, x_wall in ((-1.0, X_MIN), (+1.0, X_MAX)):
        # Rounded outer ear overlapping 2.0 mm into main wall for seamless solid union
        ear_w = EAR_OUT + 2.0
        ear_cx = x_wall + sgn * (0.5 * EAR_OUT - 1.0)
        with BuildPart() as bp_ear:
            with BuildSketch(Plane.XY):
                with Locations((ear_cx, 0.0)):
                    RectangleRounded(ear_w, EAR_Y_SPAN, ear_r)
            extrude(amount=EAR_Z_H)
        ear_sol = bp_ear.part
        # #8 wood screw bore
        hx = x_wall + sgn * EAR_HOLE_X_OFF
        hole = Cylinder(0.5 * EAR_SCREW_D, EAR_Z_H + 1.0, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((hx, 0.0, -0.5))
        base = base + (ear_sol - hole)

    # Apply DRC 29 anti-elephant-foot chamfer around the entire Z=0 outer perimeter of Base
    # (Skip internal hole circles on ears by filtering edges on outer wire of main Z=0 face)
    z0_main_face = max(
        [f for f in base.faces() if abs(f.center().Z) < 0.05 and f.normal_at().Z < -0.95],
        key=lambda f: f.area,
    )
    base = base.chamfer(ELEPHANT_CHAMFER, None, z0_main_face.outer_wire().edges())

    # 8. Add Interior Mechanical Features to Base (ALL >= 1.20 mm tall walls / stout low cradles per DRC 46!)
    # 8a. 4x Honbay RJ45 Pocket Retaining Walls (Z = 4.50 .. 10.50 mm, fused to -X inner wall!)
    #     - Left spacer ledge: X = -37.00 .. -36.20 (0.80 mm fused directly into -X outer wall -> 4.00 mm thick!)
    ledge_l = Box(0.80 + 0.20, Y_IN_MAX - Y_IN_MIN, JACK_WALL_TOP_Z - WELL_FLOOR_Z + 0.20).translate(
        (X_IN_MIN + 0.30, in_cy, WELL_FLOOR_Z - 0.10 + 0.5 * (JACK_WALL_TOP_Z - WELL_FLOOR_Z + 0.20))
    )
    base = base + ledge_l

    #     - Right (+X) jack retaining wall (X = -19.40 .. -18.00, 1.40 mm thick, spans J4 bottom to J1 top)
    j_span_y0 = JACK_SPECS[-1]["y"] - 0.5 * JACK_POCKET_Y_W - 1.50
    j_span_y1 = JACK_SPECS[0]["y"] + 0.5 * JACK_POCKET_Y_W + 1.50
    wall_rj_r = Box(1.40, j_span_y1 - j_span_y0, JACK_WALL_TOP_Z - WELL_FLOOR_Z + 0.20).translate(
        (JACK_POCKET_X1 + 0.70, 0.5 * (j_span_y0 + j_span_y1), WELL_FLOOR_Z - 0.10 + 0.5 * (JACK_WALL_TOP_Z - WELL_FLOOR_Z + 0.20))
    )
    base = base + wall_rj_r

    #     - Horizontal jack pocket dividers (5 dividers: top of J1, between J1-J2, J2-J3, J3-J4, bottom of J4)
    #       Spanning X = -37.00 .. -18.00 (fused solidly into BOTH -X wall and +X retaining wall!)
    div_y_bands = [
        (JACK_SPECS[0]["y"] + 0.5 * JACK_POCKET_Y_W, j_span_y1),
        (JACK_SPECS[1]["y"] + 0.5 * JACK_POCKET_Y_W, JACK_SPECS[0]["y"] - 0.5 * JACK_POCKET_Y_W),
        (JACK_SPECS[2]["y"] + 0.5 * JACK_POCKET_Y_W, JACK_SPECS[1]["y"] - 0.5 * JACK_POCKET_Y_W),
        (JACK_SPECS[3]["y"] + 0.5 * JACK_POCKET_Y_W, JACK_SPECS[2]["y"] - 0.5 * JACK_POCKET_Y_W),
        (j_span_y0, JACK_SPECS[3]["y"] - 0.5 * JACK_POCKET_Y_W),
    ]
    for dy0, dy1 in div_y_bands:
        div = Box((JACK_POCKET_X1 + 1.40) - X_IN_MIN + 0.40, dy1 - dy0, JACK_WALL_TOP_Z - WELL_FLOOR_Z + 0.20).translate(
            (0.5 * (X_IN_MIN - 0.20 + JACK_POCKET_X1 + 1.60), 0.5 * (dy0 + dy1), WELL_FLOOR_Z - 0.10 + 0.5 * (JACK_WALL_TOP_Z - WELL_FLOOR_Z + 0.20))
        )
        base = base + div

    # 8b. ESP32-S3-DevKitC-1 Support Piers, Lateral Pocket Wall & Anti-Pushout Backstops (DRC 24)
    #     - 4x 5x5 mm piers (Z = S3_FLOOR_Z .. S3_PCB_BOT_Z = 10.00 mm)
    for pr in S3_PIERS:
        px0, py0, px1, py1 = pr["rect"]
        # Overlap 0.20 mm into floor/wall for watertight union
        ex_py0 = py0 - 0.20 if abs(py0 - S3_PCB_Y0) < 0.05 else py0
        p_sol = Box(px1 - px0, py1 - ex_py0, S3_PCB_BOT_Z - S3_FLOOR_Z + 0.20).translate(
            (0.5 * (px0 + px1), 0.5 * (ex_py0 + py1), S3_FLOOR_Z - 0.10 + 0.5 * (S3_PCB_BOT_Z - S3_FLOOR_Z + 0.20))
        )
        base = base + p_sol

    #     - Left S3 pocket locating wall (X = +7.20 .. +8.60, 1.40 mm thick, stops at Z = 11.40 so silicone wires exit freely!)
    s3_wall_l = Box(1.40, (S3_POCKET_Y1 + 2.50) - (S3_PCB_Y0 - 0.20), 11.40 - S3_FLOOR_Z + 0.20).translate(
        (S3_POCKET_X0 - 0.70, 0.5 * (S3_PCB_Y0 - 0.20 + S3_POCKET_Y1 + 2.50), S3_FLOOR_Z - 0.10 + 0.5 * (11.40 - S3_FLOOR_Z + 0.20))
    )
    base = base + s3_wall_l

    #     - Dual bare-corner anti-pushout backstops behind S3 top edge (Y = +18.80 .. +21.30, clearing 17.61 mm antenna!)
    for bx0, bx1 in ((S3_POCKET_X0 - 1.40, +12.50), (+33.10, S3_POCKET_X1 + 0.20)):
        bs = Box(bx1 - bx0, 2.50, 13.00 - WELL_FLOOR_Z + 0.20).translate(
            (0.5 * (bx0 + bx1), S3_POCKET_Y1 + 1.25, WELL_FLOOR_Z - 0.10 + 0.5 * (13.00 - WELL_FLOOR_Z + 0.20))
        )
        base = base + bs

    # 8c. Stout Low Component Guide Cradles (DRC 46: 1.15 mm tall, 1.00 mm wide, open lead ends, open +Z!)
    #     Placed between every resistor row along the middle of resistor bodies (X = -12.60 .. -8.24 -> 4.36 mm long x 1.00 mm wide = 4.36 mm^2!)
    for ry in get_cradle_rail_ys():
        rib = Box(CRADLE_X1 - CRADLE_X0, CRADLE_W, CRADLE_H + 0.20).translate(
            (0.5 * (CRADLE_X0 + CRADLE_X1), ry, WELL_FLOOR_Z - 0.10 + 0.5 * (CRADLE_H + 0.20))
        )
        base = base + rib

    #     Low cap-bay retaining rail along X = -17.00 .. -16.00 (separates cap bay cleanly from jack wall)
    cap_rail = Box(1.10, 7.00, CRADLE_H + 0.20).translate(
        (-16.50, +33.80, WELL_FLOOR_Z - 0.10 + 0.5 * (CRADLE_H + 0.20))
    )
    base = base + cap_rail

    # 9. Cut 4x Open RJ45 Underside Solder Windows (DRC 40) + 8x Ø3.25 mm Peg Through-Bores
    for w in windows:
        win_cut = Box(w["x1"] - w["x0"], w["y1"] - w["y0"], WELL_FLOOR_Z + 1.00).translate(
            (0.5 * (w["x0"] + w["x1"]), 0.5 * (w["y0"] + w["y1"]), -0.50 + 0.5 * (WELL_FLOOR_Z + 1.00))
        )
        base = base - win_cut

    for j in JACK_SPECS:
        yj = j["y"]
        for sgn in (-1.0, +1.0):
            peg_cut = Cylinder(0.5 * PEG_BORE_D, WELL_FLOOR_Z + 1.00, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
                (X_PEG, yj + sgn * PEG_HALF_SPAN, -0.50)
            )
            base = base - peg_cut

    # 10. Cut Z=0 Solder Moats, Vertical Lead Bores & Trace Channels (DRC 1-7, 11, 17, 19, 36, 40, 44!)
    moat_only = [m for m in moat_specs if not m.get("no_moat")]
    bore_only = [m for m in moat_specs if m.get("no_moat")]
    base = cut_z0_solder_moat_and_bore(base, moat_only, WELL_FLOOR_Z, moat_d=MOAT_DIA, moat_depth=MOAT_DEPTH)
    for b in bore_only:
        px, py, bd = b["x"], b["y"], b["bore_d"]
        bore = Cylinder(0.5 * bd, WELL_FLOOR_Z + 0.40, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((px, py, -0.20))
        top_fun = Cone(0.5 * bd, 0.5 * (bd + 0.70), 0.55, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((px, py, WELL_FLOOR_Z - 0.53))
        bot_fun = Cone(0.5 * (bd + 0.70), 0.5 * bd, 0.55, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((px, py, -0.02))
        base = base - (bore + top_fun + bot_fun)

    base, wires, routes_3d = cut_z0_trace_network(base, traces, channel_w=CHANNEL_W, channel_d=CHANNEL_D, bend_r=1.20)

    # 11. (DRC 1, 2, 4, 5, 7, 11, 40, 44 already passed 100% in Step 0 pre-flight!)

    # 12. Cut Lid Roof Features (Flange-Clearing 4x RJ45 Openings, RGB LED Pinhole, Debossed Labels — DRC 8)
    for j in JACK_SPECS:
        jcut = Box(LID_CUT_X_W, LID_CUT_Y_W, ROOF_T + 2.00).translate(
            (JACK_CTR_X, j["y"], LID_CEIL_Z - 0.50 + 0.5 * (ROOF_T + 2.00))
        )
        lid_mated = lid_mated - jcut

    # RGB LED viewing pinhole (Ø3.20 mm straight through Lid roof)
    led_hole = Cylinder(1.60, ROOF_T + 2.00, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
        (RGB_LED_XY[0], RGB_LED_XY[1], LID_CEIL_Z - 0.50)
    )
    lid_mated = lid_mated - led_hole

    # Bold readable debossed labels on Lid top exterior roof (Z = H_TOTAL, depth 0.40 mm -> 1.40 mm solid backing, DRC 8)
    deboss_d = 0.40
    deboss_items = [
        ("4-MIC HUB v1.0", 5.6, (+10.5, +34.5), 0.0),
        ("J1", 5.2, (-14.2, JACK_SPECS[0]["y"]), 0.0),
        ("J2", 5.2, (-14.2, JACK_SPECS[1]["y"]), 0.0),
        ("J3", 5.2, (-14.2, JACK_SPECS[2]["y"]), 0.0),
        ("J4", 5.2, (-14.2, JACK_SPECS[3]["y"]), 0.0),
        ("USB", 5.0, (USB_L_X, -33.8), 0.0),
        ("COM", 5.0, (USB_R_X, -33.8), 0.0),
    ]
    for txt, sz, (tx, ty), rot in deboss_items:
        with BuildPart() as bp_txt:
            with BuildSketch(Plane.XY.offset(H_TOTAL - deboss_d)):
                with Locations(Location((tx, ty), rot)):
                    Text(txt, font_size=sz, font="Arial", font_style=FontStyle.BOLD, align=(Align.CENTER, Align.CENTER))
            extrude(amount=deboss_d + 0.30)
        lid_mated = lid_mated - bp_txt.part

    # 13. Mathematically Invert Lid into Printable Bed-Down State (Z = 0.00 mm, DRC 34!)
    lid_printable = lid_mated.rotate(Axis.Y, 180).translate((0.0, 0.0, H_TOTAL))

    # 14. Inline Method-1 Integrity Checks (Check 3 outer boundary intact + Check 3b zero interior floor grooves!)
    z0_faces = [f for f in base.faces() if abs(f.center().Z) < 0.08 and f.normal_at().Z < -0.95 and f.area > 50.0]
    assert len(z0_faces) >= 1, "FAIL [Inline Check 3]: Z=0 outer floor face missing!"
    outer_z0 = max(z0_faces, key=lambda f: f.area)
    b_bb = base.bounding_box()
    o_bb = outer_z0.bounding_box()
    assert abs(o_bb.min.X - b_bb.min.X) <= 1.5 and abs(o_bb.max.X - b_bb.max.X) <= 1.5, "FAIL [Inline Check 3]: Z=0 outer perimeter breached!"
    bad_grooves = []
    for f in base.faces():
        if f.geom_type == GeomType.PLANE and abs(f.normal_at().Z - 1.0) < 0.05:
            fz = f.center().Z
            if 1.35 <= fz <= WELL_FLOOR_Z - 0.15:
                fbb = f.bounding_box()
                span = max(fbb.max.X - fbb.min.X, fbb.max.Y - fbb.min.Y)
                if span > 4.00:
                    bad_grooves.append((round(f.center().X, 2), round(f.center().Y, 2), round(fz, 2), round(span, 2)))
    assert len(bad_grooves) == 0, f"FAIL [Inline Check 3b / DRC 36]: Interior floor grooves found: {bad_grooves}"
    print("[PASS] Inline Check 3 & 3b (DRC 36): Z=0 outer perimeter intact & 0 recessed interior floor grooves.")

    # 15. Export Component STEP Files ONLY into models/ (DRC 29 & STEP Purity)
    export_step(base, str(BASE_STEP))
    export_step(lid_printable, str(LID_STEP))
    print(f"Exported Base STEP: {BASE_STEP}")
    print(f"Exported Lid  STEP: {LID_STEP}")

    # 16. Build Gate 4 spec.json for verify_cad_kernel.py & render_internal_mechanics.py
    comps_2d = [
        {"label": "ESP32-S3-N16R8", "x": S3_PCB_X0, "y": S3_PCB_Y0, "w": 28.00, "h": 56.87},
        {"label": "J1_RJ45_Smith",  "x": JACK_POCKET_X0 + 0.2, "y": JACK_SPECS[0]["y"] - 7.08, "w": 16.41, "h": 14.17},
        {"label": "J2_RJ45_Rack",   "x": JACK_POCKET_X0 + 0.2, "y": JACK_SPECS[1]["y"] - 7.08, "w": 16.41, "h": 14.17},
        {"label": "J3_RJ45_Legs",   "x": JACK_POCKET_X0 + 0.2, "y": JACK_SPECS[2]["y"] - 7.08, "w": 16.41, "h": 14.17},
        {"label": "J4_RJ45_Fly",    "x": JACK_POCKET_X0 + 0.2, "y": JACK_SPECS[3]["y"] - 7.08, "w": 16.41, "h": 14.17},
        {"label": "C1_47uF_Cap",    "x": -6.70, "y": +33.00, "w": 8.00, "h": 5.50},
        {"label": "C2_0.1uF_104",   "x": -6.70, "y": +29.80, "w": 8.00, "h": 2.20},
    ]
    for key, kind, ry, label, val, s3_pin, net_l, net_r in ROWS:
        if kind == "res":
            comps_2d.append({"label": f"{key}_{val}", "x": -13.60, "y": round(ry - 1.15, 3), "w": 6.30, "h": 2.30})

    spec_data = {
        "project": f"Armory 4-Mic Hub ({REV})",
        "has_electronics": True,
        "has_usb_port": True,
        "uses_wire_combs": False,
        "well_floor_z": WELL_FLOOR_Z,
        "split_z": H_BASE,
        "mated_lid_translate_z": H_TOTAL,
        "lid_snaps": lid_snaps_spec,
        "z_budget": {
            "required_stack_mm": 20.40,  # 4.50 floor + 15.88 Honbay jack body
            "max_excess_mm": 1.60,       # 21.80 actual -> 1.40 mm excess <= 1.60 mm
        },
        "xy_budget": {
            "max_area_ratio": 3.60,
            "max_non_cable_margin_mm": 18.50,  # Accounts for +14.00 mm external joist ears
        },
        "chip_pockets": [
            {"name": "ESP32-S3-N16R8", "min": [S3_POCKET_X0, S3_PCB_Y0, S3_PCB_BOT_Z], "max": [S3_POCKET_X1, S3_POCKET_Y1, H_BASE]},
            {"name": "Cap_Bay_47uF",   "min": [-15.50, +29.50, WELL_FLOOR_Z + 1.50], "max": [+5.50, +38.50, H_BASE]},
        ],
        "pcb_supports": [
            {
                "name": "ESP32-S3-DevKitC-1",
                "bbox": [S3_PCB_X0, S3_PCB_Y0, S3_PCB_X1, S3_PCB_Y1],
                "well_floor_z": S3_FLOOR_Z,
                "pcb_bottom_z": S3_PCB_BOT_Z,
                "pcb_top_z": S3_PCB_TOP_Z,
                "min_airgap_mm": 8.50,
                "must_trap": True,
                "z_probes": [3.50, 7.00],
                "piers": S3_PIERS,
                "keepouts": S3_KEEPOUTS,
                "trap_probes": {
                    "lateral_wall_probes": [
                        [S3_POCKET_X0 - 0.70, -10.0, 10.60],
                        [X_IN_MAX + 1.50, -10.0, 10.60],
                        [+10.50, S3_POCKET_Y1 + 1.25, 11.20],
                        [+35.00, S3_POCKET_Y1 + 1.25, 11.20],
                    ]
                },
            }
        ],
        "wire_routes_3d": [{"net": k, "points": v} for k, v in routes_3d.items()],
        "components": comps_2d,
        "pins": [
            {"name": n, "x": xy[0], "y": xy[1], "net": net, "dia": dia}
            for n, xy, net, dia in all_pins
            if not net.startswith("__PEG")
        ],
        "open_solder_windows": windows,
        "section_z": WELL_FLOOR_Z + 0.50,
        "section_x": JACK_CTR_X,
        "section_y": -10.0,
    }
    SPEC_JSON.write_text(json.dumps(spec_data, indent=2), encoding="utf-8")
    print(f"Saved Gate 4 spec JSON: {SPEC_JSON}")

    # Print exact wire cut lengths for DRC 16 documentation
    print("\n=== Z=0 BARE 24 AWG WIRE CUT LENGTHS (exact + 10 mm trim margin) ===")
    for net, w in wires.items():
        print(f"  {net:10s}: path = {w.length:6.1f} mm  -> cut {math.ceil(w.length + 10.0):3d} mm")


# ---------------------------------------------------------------------------
# Gate 5 DRC 42 Real-Metal Populated Bench Diagram, 3.5x Macro & 2-Panel Blueprint
# (Run strictly via --render-svgs AFTER Gate 4 passes!)
# ---------------------------------------------------------------------------
def _band_colors_5(val: str) -> list[str]:
    """Return exact ALLECIN 1/4W +-1% 5-band metal film resistor colors."""
    table = {
        "10 Ω":   ["#78350f", "#09090b", "#09090b", "#eab308", "#78350f"],  # Brn-Blk-Blk-Gld-Brn
        "47 Ω":   ["#eab308", "#7e22ce", "#09090b", "#eab308", "#78350f"],  # Yel-Vio-Blk-Gld-Brn
        "10 kΩ":  ["#78350f", "#09090b", "#09090b", "#dc2626", "#78350f"],  # Brn-Blk-Blk-Red-Brn
        "100 kΩ": ["#78350f", "#09090b", "#09090b", "#f97316", "#78350f"],  # Brn-Blk-Blk-Org-Brn
    }
    return table[val]


def _svg_metal_defs() -> str:
    return """
  <defs>
    <linearGradient id="metal-lead" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#94a3b8"/>
      <stop offset="35%" stop-color="#f8fafc"/>
      <stop offset="70%" stop-color="#cbd5e1"/>
      <stop offset="100%" stop-color="#475569"/>
    </linearGradient>
    <linearGradient id="metal-lead-v" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="#64748b"/>
      <stop offset="40%" stop-color="#f8fafc"/>
      <stop offset="100%" stop-color="#475569"/>
    </linearGradient>
    <radialGradient id="solder-blob" cx="38%" cy="32%" r="65%">
      <stop offset="0%" stop-color="#ffffff"/>
      <stop offset="38%" stop-color="#e2e8f0"/>
      <stop offset="78%" stop-color="#94a3b8"/>
      <stop offset="100%" stop-color="#475569"/>
    </radialGradient>
    <linearGradient id="res-blue" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#60a5fa"/>
      <stop offset="45%" stop-color="#2563eb"/>
      <stop offset="100%" stop-color="#1e3a8a"/>
    </linearGradient>
    <linearGradient id="shield-steel" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#e2e8f0"/>
      <stop offset="50%" stop-color="#94a3b8"/>
      <stop offset="100%" stop-color="#64748b"/>
    </linearGradient>
    <linearGradient id="cap-can" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="#1e293b"/>
      <stop offset="40%" stop-color="#334155"/>
      <stop offset="100%" stop-color="#0f172a"/>
    </linearGradient>
    <radialGradient id="cer-yellow" cx="38%" cy="34%" r="65%">
      <stop offset="0%" stop-color="#fde047"/>
      <stop offset="65%" stop-color="#eab308"/>
      <stop offset="100%" stop-color="#a16207"/>
    </radialGradient>
  </defs>"""


def _svg_solder_joint(cx: float, cy: float, r: float = 3.2) -> str:
    return (
        f'<ellipse cx="{cx:.1f}" cy="{cy:.1f}" rx="{r*1.15:.1f}" ry="{r*0.92:.1f}" '
        f'fill="url(#solder-blob)" stroke="#475569" stroke-width="0.7" data-solder-fillet="1"/>'
    )


def _svg_resistor_h(x_l: float, x_r: float, cy: float, val: str, ref: str, scale: float) -> str:
    """Draw a realistic horizontal ALLECIN 1/4W blue 5-band resistor with real steel leads & wetted fillets."""
    body_w = 6.30 * scale
    body_h = 2.35 * scale
    xm = 0.5 * (x_l + x_r)
    bx0 = xm - 0.5 * body_w
    by0 = cy - 0.5 * body_h
    lead_h = max(1.6, 0.55 * scale)
    bands = _band_colors_5(val)
    band_xs = [bx0 + body_w * f for f in (0.14, 0.30, 0.46, 0.62, 0.80)]
    bw = max(1.8, 0.52 * scale)
    parts = [
        f'<rect x="{x_l:.1f}" y="{cy - 0.5*lead_h:.1f}" width="{x_r - x_l:.1f}" height="{lead_h:.1f}" '
        f'rx="{0.5*lead_h:.1f}" fill="url(#metal-lead)" stroke="#475569" stroke-width="0.4" data-metal-lead="1"/>',
        f'<rect x="{bx0:.1f}" y="{by0:.1f}" width="{body_w:.1f}" height="{body_h:.1f}" rx="{0.35*body_h:.1f}" '
        f'fill="url(#res-blue)" stroke="#1e3a8a" stroke-width="0.9"/>',
    ]
    for bxi, col in zip(band_xs, bands):
        parts.append(f'<rect x="{bxi:.1f}" y="{by0 + 0.5:.1f}" width="{bw:.1f}" height="{body_h - 1.0:.1f}" fill="{col}"/>')
    parts.append(_svg_solder_joint(x_l, cy, r=max(2.6, 0.72 * scale)))
    parts.append(_svg_solder_joint(x_r, cy, r=max(2.6, 0.72 * scale)))
    return "\n".join(parts)


def _svg_silicone_wire(pts: list[tuple[float, float]], jacket_color: str, stroke_w: float = 3.2) -> str:
    """Draw realistic insulated silicone wire stopping 4 px short at each end to expose bare tinned tips."""
    if len(pts) < 2:
        return ""
    def _shorten(p0, p1, trim):
        dx, dy = p1[0] - p0[0], p1[1] - p0[1]
        L = math.hypot(dx, dy)
        if L <= 2 * trim + 1.0:
            return p0
        return (p0[0] + dx * trim / L, p0[1] + dy * trim / L)

    trim = 5.0
    j_start = _shorten(pts[0], pts[1], trim)
    j_end = _shorten(pts[-1], pts[-2], trim)
    j_pts = [j_start] + pts[1:-1] + [j_end]
    d_full = "M " + " L ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    d_jack = "M " + " L ".join(f"{x:.1f},{y:.1f}" for x, y in j_pts)
    return (
        f'<path d="{d_full}" fill="none" stroke="#64748b" stroke-width="{stroke_w*0.58:.1f}" stroke-linecap="round" stroke-linejoin="round" data-metal-lead="1"/>\n'
        f'<path d="{d_full}" fill="none" stroke="#f8fafc" stroke-width="{stroke_w*0.28:.1f}" stroke-linecap="round" stroke-linejoin="round"/>\n'
        f'<path d="{d_jack}" fill="none" stroke="#0f172a" stroke-width="{stroke_w + 1.2:.1f}" stroke-linecap="round" stroke-linejoin="round" opacity="0.35"/>\n'
        f'<path d="{d_jack}" fill="none" stroke="{jacket_color}" stroke-width="{stroke_w:.1f}" stroke-linecap="round" stroke-linejoin="round"/>'
    )


def render_drc42_svgs_and_pngs():
    """Generate DRC 42 Populated Bench, 3.5x Discrete Macro, and 2-Panel BRep Blueprint SVGs + PNGs."""
    import cairosvg
    from build123d import import_step

    JACK_SPECS[0]["y"] = +24.20
    JACK_SPECS[1]["y"] =  +6.60
    JACK_SPECS[2]["y"] = -11.00
    JACK_SPECS[3]["y"] = -28.60

    traces, all_pins, windows, _ = build_z0_netlist()
    base_solid = import_step(str(BASE_STEP))

    # Extract true BRep Z=0.45 mm underside slice for Panel 2 of Blueprint!
    sec_z0 = section(base_solid, section_by=Plane.XY.offset(0.45))
    z0_segs = []
    if sec_z0:
        for edge in sec_z0.edges():
            if edge.geom_type == GeomType.LINE:
                pts = [edge.start_point(), edge.end_point()]
            else:
                pts = edge.positions([k / 16.0 for k in range(17)])
            for p0, p1 in zip(pts[:-1], pts[1:]):
                z0_segs.append(((p0.X, p0.Y), (p1.X, p1.Y)))

    # =========================================================================
    # VIEW #1: Real-Metal Populated Base & Lid Bench Diagram (right-handed +Y UP)
    # =========================================================================
    W1, H1 = 1520, 960
    sc = 6.8  # px/mm
    bx_off, by_off = 440.0, 440.0   # Base origin (0,0) in SVG px
    lx_off, ly_off = 1140.0, 440.0  # Lid origin (0,0) in SVG px

    def bxy(x, y): return (bx_off + x * sc, by_off - y * sc)
    def lxy(x, y): return (lx_off + x * sc, ly_off - y * sc)

    s1 = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W1} {H1}" width="{W1}" height="{H1}" style="background:#f8fafc;font-family:Segoe UI,Arial,sans-serif;">',
        _svg_metal_defs(),
        '<rect width="100%" height="100%" fill="#f8fafc"/>',
        '<text x="36" y="38" font-size="22" font-weight="800" fill="#0f172a">Armory 4-Mic Room Array Hub (Rev v1.0) — Populated Open-Bench Assembly (View #1)</text>',
        '<text x="36" y="62" font-size="13" fill="#475569">Right-Handed Bench Orientation (+Y UP = Antenna / Cap Bay · -Y DOWN = Dual USB-C) · 24 AWG Iron-Proof Silicone Leads + ALLECIN 5-Band 1/4W Resistors</text>',
        # Panel headers
        '<text x="440" y="96" text-anchor="middle" font-size="16" font-weight="700" fill="#0f172a">POPULATED BASE (Open Top Cavity, +Y UP)</text>',
        '<text x="1140" y="96" text-anchor="middle" font-size="16" font-weight="700" fill="#0f172a">TOP LID EXTERIOR (Flange-Clearing Cutouts + Deboss)</text>',
    ]

    # --- Base Outer Shell + Joist Ears
    for sgn, xw in ((-1, X_MIN), (+1, X_MAX)):
        ex0 = xw - EAR_OUT if sgn < 0 else xw
        p0 = bxy(ex0, +0.5 * EAR_Y_SPAN)
        s1.append(f'<rect x="{p0[0]:.1f}" y="{p0[1]:.1f}" width="{EAR_OUT*sc:.1f}" height="{EAR_Y_SPAN*sc:.1f}" rx="18" fill="#cbd5e1" stroke="#475569" stroke-width="1.8"/>')
        hc = bxy(xw + sgn * EAR_HOLE_X_OFF, 0.0)
        s1.append(f'<circle cx="{hc[0]:.1f}" cy="{hc[1]:.1f}" r="{0.5*EAR_SCREW_D*sc:.1f}" fill="#f8fafc" stroke="#334155" stroke-width="1.5"/>')

    bp0 = bxy(X_MIN, Y_MAX)
    s1.append(f'<rect x="{bp0[0]:.1f}" y="{bp0[1]:.1f}" width="{(X_MAX-X_MIN)*sc:.1f}" height="{(Y_MAX-Y_MIN)*sc:.1f}" rx="{CORNER_R*sc:.1f}" fill="#cbd5e1" stroke="#1e293b" stroke-width="2.2"/>')
    ip0 = bxy(X_IN_MIN, Y_IN_MAX)
    s1.append(f'<rect x="{ip0[0]:.1f}" y="{ip0[1]:.1f}" width="{(X_IN_MAX-X_IN_MIN)*sc:.1f}" height="{(Y_IN_MAX-Y_IN_MIN)*sc:.1f}" fill="#e2e8f0" stroke="#64748b" stroke-width="1.2"/>')

    # --- 4x Honbay Vertical 180-deg RJ45 Jacks (Left column)
    for j in JACK_SPECS:
        jx0, jy1 = bxy(JACK_POCKET_X0 + 0.2, j["y"] + 0.5 * JACK_BODY_Y)
        s1.append(f'<rect x="{jx0:.1f}" y="{jy1:.1f}" width="{JACK_BODY_X*sc:.1f}" height="{JACK_BODY_Y*sc:.1f}" rx="2" fill="#1e293b" stroke="#020617" stroke-width="1.5"/>')
        # Plug mouth cavity + gold pins + inward latch tab (+X side!)
        mx0, my1 = bxy(JACK_POCKET_X0 + 2.2, j["y"] + 5.8)
        s1.append(f'<rect x="{mx0:.1f}" y="{my1:.1f}" width="{11.6*sc:.1f}" height="{11.6*sc:.1f}" fill="#0f172a" stroke="#475569" stroke-width="1"/>')
        # Latch cutout on +X right side of mouth
        lx0, ly1 = bxy(JACK_POCKET_X0 + 13.4, j["y"] + 3.0)
        s1.append(f'<rect x="{lx0:.1f}" y="{ly1:.1f}" width="{2.2*sc:.1f}" height="{6.0*sc:.1f}" fill="#334155"/>')
        # 8 gold spring fingers on -X contact side
        for k in range(8):
            gy = j["y"] - 4.4 + k * 1.25
            gp0 = bxy(JACK_POCKET_X0 + 2.6, gy)
            s1.append(f'<line x1="{gp0[0]:.1f}" y1="{gp0[1]:.1f}" x2="{gp0[0]+22:.1f}" y2="{gp0[1]:.1f}" stroke="#f59e0b" stroke-width="1.4"/>')
        lc = bxy(JACK_CTR_X + 1.5, j["y"])
        s1.append(f'<text x="{lc[0]:.1f}" y="{lc[1]-3:.1f}" text-anchor="middle" font-size="13" font-weight="800" fill="#f8fafc">{j["id"]}</text>')
        s1.append(f'<text x="{lc[0]:.1f}" y="{lc[1]+12:.1f}" text-anchor="middle" font-size="11" fill="#94a3b8">{j["station"]}</text>')

    # Glue keep-out callout on -X side
    gk = bxy(X_MIN - 2.0, +24.20)
    s1.append(f'<text x="{gk[0]-12:.1f}" y="{gk[1]-58:.1f}" text-anchor="end" font-size="12" font-weight="700" fill="#dc2626">NO GLUE on -X</text>')
    s1.append(f'<text x="{gk[0]-12:.1f}" y="{gk[1]-42:.1f}" text-anchor="end" font-size="12" fill="#dc2626">open contact face</text>')

    # --- Generous Cap Bay: C1 (47 uF Electrolytic) + C2 (0.1 uF 104 Ceramic)
    c1p = bxy(*C1_POS)
    c1n = bxy(*C1_NEG)
    c1_cx = 0.5 * (c1p[0] + c1n[0])
    s1.append(f'<circle cx="{c1_cx:.1f}" cy="{c1p[1]:.1f}" r="{3.6*sc:.1f}" fill="url(#cap-can)" stroke="#475569" stroke-width="1.4"/>')
    s1.append(f'<path d="M {c1_cx+9:.1f} {c1p[1]-20:.1f} A {3.6*sc:.1f} {3.6*sc:.1f} 0 0 1 {c1_cx+9:.1f} {c1p[1]+20:.1f}" fill="none" stroke="#cbd5e1" stroke-width="5.5"/>')
    s1.append(f'<text x="{c1_cx-4:.1f}" y="{c1p[1]+4:.1f}" text-anchor="middle" font-size="11" font-weight="700" fill="#f8fafc">47µF</text>')
    s1.append(_svg_solder_joint(*c1p, 3.0))
    s1.append(_svg_solder_joint(*c1n, 3.0))
    s1.append(f'<text x="{c1_cx - 3.6*sc - 14:.1f}" y="{c1p[1]+4:.1f}" font-size="13" font-weight="800" fill="#16a34a">+</text>')
    s1.append(f'<text x="{c1_cx + 3.6*sc + 6:.1f}" y="{c1p[1]+4:.1f}" font-size="13" font-weight="800" fill="#dc2626">−</text>')

    # C2 (0.1 uF 104 ceramic lentil)
    c2p = bxy(*C2_POS)
    c2n = bxy(*C2_NEG)
    c2_cx = 0.5 * (c2p[0] + c2n[0])
    s1.append(f'<rect x="{c2p[0]:.1f}" y="{c2p[1]-1.3:.1f}" width="{c2n[0]-c2p[0]:.1f}" height="2.6" fill="url(#metal-lead)" data-metal-lead="1"/>')
    s1.append(f'<ellipse cx="{c2_cx:.1f}" cy="{c2p[1]:.1f}" rx="{2.6*sc:.1f}" ry="{1.35*sc:.1f}" fill="url(#cer-yellow)" stroke="#854d0e" stroke-width="1"/>')
    s1.append(f'<text x="{c2_cx:.1f}" y="{c2p[1]+4:.1f}" text-anchor="middle" font-size="11" font-weight="800" fill="#422006">104</text>')
    s1.append(_svg_solder_joint(*c2p, 2.8))
    s1.append(_svg_solder_joint(*c2n, 2.8))

    # --- 13x Realistic Blue 5-Band ALLECIN Resistors + 5 Stub-Up Posts
    for key, kind, ry, label, val, s3_pin, net_l, net_r in ROWS:
        pl = bxy(X_RES_L, ry)
        pr = bxy(X_GND_RIGHT if net_r == "GND" else X_RES_R, ry)
        if kind == "res":
            s1.append(_svg_resistor_h(pl[0], pr[0], pl[1], val, label, sc))
        else:
            # Stub-up bare copper post with wetted solder fillet
            s1.append(f'<circle cx="{pl[0]:.1f}" cy="{pl[1]:.1f}" r="4.8" fill="#fef3c7" stroke="#b45309" stroke-width="1.2"/>')
            s1.append(_svg_solder_joint(pl[0], pl[1], 3.3))

    # GND_POST stub-up
    gp = bxy(*GND_POST_XY)
    s1.append(f'<circle cx="{gp[0]:.1f}" cy="{gp[1]:.1f}" r="5.2" fill="#e2e8f0" stroke="#0f172a" stroke-width="1.4"/>')
    s1.append(_svg_solder_joint(gp[0], gp[1], 3.5))

    # --- ESP32-S3-DevKitC-1 (Right side, right-side up, antenna +Y, USB-C -Y!)
    sp0 = bxy(S3_PCB_X0, S3_PCB_Y1)
    s1.append(f'<rect x="{sp0[0]:.1f}" y="{sp0[1]:.1f}" width="{28.0*sc:.1f}" height="{56.87*sc:.1f}" rx="3" fill="#0f172a" stroke="#334155" stroke-width="1.6"/>')
    # Antenna protruding +6.14 mm at top
    ap0 = bxy(S3_CTR_X - 8.8, S3_ANT_Y1)
    s1.append(f'<rect x="{ap0[0]:.1f}" y="{ap0[1]:.1f}" width="{17.6*sc:.1f}" height="{6.14*sc:.1f}" fill="#1e293b" stroke="#475569" stroke-width="1.2"/>')
    # WROOM-1 metal shield
    sh0 = bxy(S3_CTR_X - 8.32, S3_PCB_Y1 - 0.8)
    s1.append(f'<rect x="{sh0[0]:.1f}" y="{sh0[1]:.1f}" width="{16.64*sc:.1f}" height="{19.26*sc:.1f}" rx="2" fill="url(#shield-steel)" stroke="#475569" stroke-width="1.2"/>')
    shc = bxy(S3_CTR_X, S3_PCB_Y1 - 10.2)
    s1.append(f'<text x="{shc[0]:.1f}" y="{shc[1]-4:.1f}" text-anchor="middle" font-size="12" font-weight="800" fill="#0f172a">ESP32-S3</text>')
    s1.append(f'<text x="{shc[0]:.1f}" y="{shc[1]+12:.1f}" text-anchor="middle" font-size="11" font-weight="700" fill="#1e293b">N16R8</text>')
    # BOOT & RST buttons
    for b_lbl, by_off_mm in (("RST", -23.5), ("BOOT", -29.0)):
        bc = bxy(S3_CTR_X + 3.8, S3_PCB_Y1 + by_off_mm)
        s1.append(f'<rect x="{bc[0]-11:.1f}" y="{bc[1]-9:.1f}" width="22" height="18" rx="2" fill="#94a3b8" stroke="#334155" stroke-width="1"/>')
        s1.append(f'<circle cx="{bc[0]:.1f}" cy="{bc[1]:.1f}" r="5.5" fill="#1e293b"/>')
        s1.append(f'<text x="{bc[0]+15:.1f}" y="{bc[1]+4:.1f}" font-size="10" font-weight="700" fill="#cbd5e1">{b_lbl}</text>')
    # WS2812 RGB LED
    rlc = bxy(*RGB_LED_XY)
    s1.append(f'<rect x="{rlc[0]-11:.1f}" y="{rlc[1]-11:.1f}" width="22" height="22" rx="2" fill="#f8fafc" stroke="#64748b" stroke-width="1.2"/>')
    s1.append(f'<circle cx="{rlc[0]:.1f}" cy="{rlc[1]:.1f}" r="6" fill="#38bdf8" stroke="#0284c7" stroke-width="1"/>')
    # Dual USB-C shells (left=USB, right=COM)
    for ulbl, ux in (("USB", USB_L_X), ("COM", USB_R_X)):
        uc0 = bxy(ux - 4.45, S3_PCB_Y0 + 7.2)
        s1.append(f'<rect x="{uc0[0]:.1f}" y="{uc0[1]:.1f}" width="{8.89*sc:.1f}" height="{8.2*sc:.1f}" rx="2" fill="url(#shield-steel)" stroke="#334155" stroke-width="1.3"/>')
        ucc = bxy(ux, S3_PCB_Y0 + 2.8)
        s1.append(f'<text x="{ucc[0]:.1f}" y="{ucc[1]:.1f}" text-anchor="middle" font-size="12" font-weight="800" fill="#0f172a">{ulbl}</text>')
    # 2x22 male header pin domes
    for idx in range(22):
        py = S3_PIN1_Y - idx * 2.54
        p_l = bxy(S3_J1_X, py)
        p_r = bxy(S3_J3_X, py)
        s1.append(f'<circle cx="{p_l[0]:.1f}" cy="{p_l[1]:.1f}" r="3.4" fill="#d4af37" stroke="#78350f" stroke-width="0.6"/>')
        s1.append(f'<circle cx="{p_r[0]:.1f}" cy="{p_r[1]:.1f}" r="3.4" fill="#d4af37" stroke="#78350f" stroke-width="0.6"/>')

    # --- Realistic Topside 24 AWG Silicone Leads (S3 Left Header J1 -> Resistors & Bus Stubs!)
    def s3_pin_pt(pin_1based: int) -> tuple[float, float]:
        return bxy(S3_J1_X, S3_PIN1_Y - (pin_1based - 1) * 2.54)

    wire_links = [
        # (start_pt, end_pt, mid_x_mm, color, badge_id)
        (s3_pin_pt(1),  bxy(X_RES_R, ROW_MAP["R_RC"][2]),  +3.8, "#dc2626", "W1"),   # 3V3 -> R_RC_R
        (s3_pin_pt(4),  bxy(X_RES_R, ROW_MAP["R1"][2]),    +3.2, "#f97316", "W2"),   # G4 -> R1 (J1 SCK)
        (s3_pin_pt(5),  bxy(X_RES_R, ROW_MAP["R2"][2]),    +2.0, "#16a34a", "W3"),   # G5 -> R2 (J1 WS)
        (s3_pin_pt(6),  bxy(X_RES_R, ROW_MAP["R3"][2]),    +3.4, "#f97316", "W4"),   # G6 -> R3 (J2 SCK)
        (s3_pin_pt(7),  bxy(X_RES_R, ROW_MAP["R4"][2]),    +2.2, "#16a34a", "W5"),   # G7 -> R4 (J2 WS)
        (s3_pin_pt(8),  bxy(X_RES_L, ROW_MAP["SD_J1"][2]), +0.6, "#2563eb", "W6"),   # G15 -> I2S0 SD_J1
        (bxy(X_RES_L, ROW_MAP["SD_J1"][2]), bxy(X_RES_L, ROW_MAP["R_PD0"][2]), -17.0, "#2563eb", "W6b"),  # SD_J1 -> R_PD0_L (SD_J2)
        (s3_pin_pt(9),  bxy(X_RES_R, ROW_MAP["R5"][2]),    +3.2, "#f97316", "W7"),   # G16 -> R5 (J3 SCK)
        (s3_pin_pt(10), bxy(X_RES_R, ROW_MAP["R6"][2]),    +2.0, "#16a34a", "W8"),   # G17 -> R6 (J3 WS)
        (s3_pin_pt(11), bxy(X_RES_R, ROW_MAP["R7"][2]),    +3.8, "#f97316", "W9"),   # G18 -> R7 (J4 SCK)
        (s3_pin_pt(12), bxy(X_RES_R, ROW_MAP["R8"][2]),    +2.6, "#16a34a", "W10"),  # G8 -> R8 (J4 WS)
        (s3_pin_pt(15), bxy(X_RES_L, ROW_MAP["SD_J3"][2]), +0.4, "#0284c7", "W11"),  # G9 -> I2S1 SD_J3
        (bxy(X_RES_L, ROW_MAP["SD_J3"][2]), bxy(X_RES_L, ROW_MAP["R_PD1"][2]), -17.0, "#0284c7", "W11b"), # SD_J3 -> R_PD1_L (SD_J4)
        (s3_pin_pt(22), gp,                                +4.2, "#1e293b", "W12"),  # GND -> GND_POST
    ]
    # Topside 3.3V bus daisy-chain (red silicone): R_RC_L -> V3V3_2 -> R_PU2_R -> V3V3_3 -> V3V3_4 -> R_PU4_R
    v3_pts = [
        bxy(X_RES_L, ROW_MAP["R_RC"][2]),
        bxy(-16.8, ROW_MAP["R_RC"][2] - 1.5),
        bxy(-16.8, ROW_MAP["V3V3_2"][2]),
        bxy(X_RES_L, ROW_MAP["V3V3_2"][2]),
    ]
    s1.append(_svg_silicone_wire(v3_pts, "#dc2626", 2.8))
    s1.append(_svg_silicone_wire([bxy(X_RES_L, ROW_MAP["V3V3_2"][2]), bxy(-16.8, ROW_MAP["V3V3_3"][2]), bxy(X_RES_L, ROW_MAP["V3V3_3"][2])], "#dc2626", 2.8))
    s1.append(_svg_silicone_wire([bxy(X_RES_L, ROW_MAP["V3V3_3"][2]), bxy(-16.8, ROW_MAP["V3V3_4"][2]), bxy(X_RES_L, ROW_MAP["V3V3_4"][2])], "#dc2626", 2.8))
    s1.append(_svg_silicone_wire([bxy(X_RES_L, ROW_MAP["V3V3_2"][2]), bxy(X_RES_R, ROW_MAP["R_PU2"][2])], "#ef4444", 2.4))
    s1.append(_svg_silicone_wire([bxy(X_RES_L, ROW_MAP["V3V3_4"][2]), bxy(X_RES_R, ROW_MAP["R_PU4"][2])], "#ef4444", 2.4))

    for p0, p1, mx_mm, col, _ in wire_links:
        mx = bx_off + mx_mm * sc
        s1.append(_svg_silicone_wire([p0, (mx, p0[1]), (mx, p1[1]), p1], col, 2.7))
        s1.append(_svg_solder_joint(*p0, 2.8))
        s1.append(_svg_solder_joint(*p1, 2.8))

    # --- Right Side: Top Lid Exterior (Exact Flange-Clearing Cutouts + Deboss + RGB Hole)
    lp0 = lxy(X_MIN, Y_MAX)
    s1.append(f'<rect x="{lp0[0]:.1f}" y="{lp0[1]:.1f}" width="{(X_MAX-X_MIN)*sc:.1f}" height="{(Y_MAX-Y_MIN)*sc:.1f}" rx="{CORNER_R*sc:.1f}" fill="#334155" stroke="#0f172a" stroke-width="2.2"/>')
    for j in JACK_SPECS:
        cp0 = lxy(JACK_CTR_X - 0.5 * LID_CUT_X_W, j["y"] + 0.5 * LID_CUT_Y_W)
        s1.append(f'<rect x="{cp0[0]:.1f}" y="{cp0[1]:.1f}" width="{LID_CUT_X_W*sc:.1f}" height="{LID_CUT_Y_W*sc:.1f}" rx="2" fill="#f8fafc" stroke="#94a3b8" stroke-width="1.6"/>')
        lbl_p = lxy(-14.2, j["y"])
        s1.append(f'<text x="{lbl_p[0]:.1f}" y="{lbl_p[1]+6:.1f}" text-anchor="middle" font-size="18" font-weight="800" fill="#cbd5e1">{j["id"]}</text>')
    # RGB LED hole on Lid
    lled = lxy(*RGB_LED_XY)
    s1.append(f'<circle cx="{lled[0]:.1f}" cy="{lled[1]:.1f}" r="{1.6*sc:.1f}" fill="#38bdf8" stroke="#f8fafc" stroke-width="1.6"/>')
    s1.append(f'<text x="{lled[0]+18:.1f}" y="{lled[1]+4:.1f}" font-size="12" font-weight="700" fill="#e2e8f0">RGB LED</text>')
    # Debossed title + USB/COM markers on Lid
    lt = lxy(+10.5, +34.5)
    s1.append(f'<text x="{lt[0]:.1f}" y="{lt[1]+6:.1f}" text-anchor="middle" font-size="19" font-weight="800" fill="#cbd5e1">4-MIC HUB v1.0</text>')
    for ul, ux in (("USB", USB_L_X), ("COM", USB_R_X)):
        up = lxy(ux, -33.8)
        s1.append(f'<text x="{up[0]:.1f}" y="{up[1]+6:.1f}" text-anchor="middle" font-size="17" font-weight="800" fill="#cbd5e1">{ul}</text>')

    # Bottom Legend & Solder Cheat Banner
    s1.append('<rect x="36" y="790" width="1448" height="145" rx="8" fill="#ffffff" stroke="#cbd5e1" stroke-width="1.5"/>')
    s1.append('<text x="56" y="818" font-size="14" font-weight="800" fill="#0f172a">SOLDER STATION LEGEND &amp; COLOR CODE (2-Hands-Only Rigid Post Landings — Zero Mid-Air Flying Splices)</text>')
    s1.append('<line x1="56" y1="836" x2="96" y2="836" stroke="#dc2626" stroke-width="4"/><text x="106" y="841" font-size="12.5" fill="#0f172a">Red 24 AWG Silicone: 3.3V Rail (S3 P1 → R_RC 10Ω → C1/C2 → J1–J4 P7 &amp; R_PU2/4)</text>')
    s1.append('<line x1="650" y1="836" x2="690" y2="836" stroke="#f97316" stroke-width="4"/><text x="700" y="841" font-size="12.5" fill="#0f172a">Orange 24 AWG Silicone: SCK Clocks (G4/G6/G16/G18 → R1/R3/R5/R7 47Ω)</text>')
    s1.append('<line x1="56" y1="862" x2="96" y2="862" stroke="#16a34a" stroke-width="4"/><text x="106" y="867" font-size="12.5" fill="#0f172a">Green 24 AWG Silicone: WS Clocks (G5/G7/G17/G8 → R2/R4/R6/R8 47Ω)</text>')
    s1.append('<line x1="650" y1="862" x2="690" y2="862" stroke="#2563eb" stroke-width="4"/><text x="700" y="867" font-size="12.5" fill="#0f172a">Blue 24 AWG Silicone: I2S0 SD (G15 → SD_J1+R_PD0) &amp; I2S1 SD (G9 → SD_J3+R_PD1)</text>')
    s1.append('<line x1="56" y1="888" x2="96" y2="888" stroke="#1e293b" stroke-width="4"/><text x="106" y="893" font-size="12.5" fill="#0f172a">Black 24 AWG Silicone: S3 Pin 22 GND → GND_POST (ties Z=0 unified bare 24 AWG GND spine)</text>')
    s1.append('<text x="56" y="919" font-size="12.5" font-weight="700" fill="#475569">ALLECIN 5-Band ±1% Blue Resistors: 10Ω (Brn-Blk-Blk-Gld-Brn) · 47Ω (Yel-Vio-Blk-Gld-Brn) · 10kΩ (Brn-Blk-Blk-Red-Brn) · 100kΩ (Brn-Blk-Blk-Org-Brn)</text>')
    s1.append("</svg>")

    pop_svg = ARTIFACT_DIR / "armory_4mic_hub_v1_0_populated_bench.svg"
    pop_png = ARTIFACT_DIR / "armory_4mic_hub_v1_0_populated_bench.png"
    pop_svg.write_text("\n".join(s1), encoding="utf-8")
    cairosvg.svg2png(url=str(pop_svg), write_to=str(pop_png), output_width=1520)
    print(f"Saved View #1: {pop_svg.name} + .png")

    # =========================================================================
    # VIEW #2: 3.5x Real-Metal Discrete Macro Close-Up (Cap Bay + J1/J2 + R_RC/R1-R4/R_PU2/R_PD0)
    # =========================================================================
    W2, H2 = 1360, 940
    sc2 = 18.2  # ~3.5x high-zoom macro cleanly framed below title banner
    # Frame region X = -39 .. +14 mm, Y = -2.8 .. +39.4 mm -> maps Y=+39.4 to y=100 px (44 px below subtitle!)
    def mxy(x, y): return (64.0 + (x - (-39.0)) * sc2, 875.0 - (y - (-2.8)) * sc2)

    s2 = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W2} {H2}" width="{W2}" height="{H2}" style="background:#f8fafc;font-family:Segoe UI,Arial,sans-serif;">',
        _svg_metal_defs(),
        '<rect width="100%" height="100%" fill="#f8fafc"/>',
        '<text x="32" y="34" font-size="20" font-weight="800" fill="#0f172a">3.5× Real-Metal Discrete Macro — Cap Bay, J1/J2 RJ45s &amp; 10.16 mm Resistor Cradles (View #2)</text>',
        '<text x="32" y="58" font-size="13" fill="#475569">Exact 3.60 mm row pitch (1.30 mm body gap, 1.50 mm moat wall) · 1.00×1.15 mm stout PETG cradle ribs · 10 Ω RC + 47 µF + 0.1 µF bay</text>',
    ]
    # Background cavity plate (strictly below y=80!)
    p_bg = mxy(-37.0, +39.2)
    s2.append(f'<rect x="{p_bg[0]:.1f}" y="{p_bg[1]:.1f}" width="{(14.0 - (-37.0))*sc2:.1f}" height="{(39.2 - (-2.8))*sc2:.1f}" fill="#e2e8f0" stroke="#64748b" stroke-width="1.5"/>')

    # Draw low PETG guide cradle ribs (DRC 46)
    for ry in get_cradle_rail_ys():
        if -2.0 <= ry <= +36.0:
            rp = mxy(CRADLE_X0, ry + 0.5 * CRADLE_W)
            s2.append(f'<rect x="{rp[0]:.1f}" y="{rp[1]:.1f}" width="{(CRADLE_X1-CRADLE_X0)*sc2:.1f}" height="{CRADLE_W*sc2:.1f}" rx="3" fill="#94a3b8" stroke="#475569" stroke-width="1"/>')

    # J1 & J2 jacks (macro detail)
    for j in JACK_SPECS[:2]:
        jp0 = mxy(JACK_POCKET_X0 + 0.2, j["y"] + 0.5 * JACK_BODY_Y)
        s2.append(f'<rect x="{jp0[0]:.1f}" y="{jp0[1]:.1f}" width="{JACK_BODY_X*sc2:.1f}" height="{JACK_BODY_Y*sc2:.1f}" rx="4" fill="#1e293b" stroke="#020617" stroke-width="2"/>')
        lc = mxy(JACK_CTR_X, j["y"])
        s2.append(f'<text x="{lc[0]:.1f}" y="{lc[1]-6:.1f}" text-anchor="middle" font-size="20" font-weight="800" fill="#f8fafc">{j["id"]} ({j["station"]})</text>')
        s2.append(f'<text x="{lc[0]:.1f}" y="{lc[1]+16:.1f}" text-anchor="middle" font-size="12.5" fill="#94a3b8">Top-exit mouth · Latch on +X right</text>')
        for sgn in (-1, +1):
            pc = mxy(X_PEG, j["y"] + sgn * PEG_HALF_SPAN)
            s2.append(f'<circle cx="{pc[0]:.1f}" cy="{pc[1]:.1f}" r="{0.5*PEG_BORE_D*sc2:.1f}" fill="none" stroke="#38bdf8" stroke-width="2" stroke-dasharray="5 3"/>')

    # C1 (47 uF) & C2 (0.1 uF 104) macro — clean polarity labels strictly outside cylinder!
    c1p, c1n = mxy(*C1_POS), mxy(*C1_NEG)
    c1cx = 0.5 * (c1p[0] + c1n[0])
    c1r = 3.5 * sc2
    s2.append(f'<circle cx="{c1cx:.1f}" cy="{c1p[1]:.1f}" r="{c1r:.1f}" fill="url(#cap-can)" stroke="#475569" stroke-width="2"/>')
    s2.append(f'<path d="M {c1cx+27:.1f} {c1p[1]-56:.1f} A {c1r:.1f} {c1r:.1f} 0 0 1 {c1cx+27:.1f} {c1p[1]+56:.1f}" fill="none" stroke="#cbd5e1" stroke-width="12"/>')
    s2.append(f'<text x="{c1cx-10:.1f}" y="{c1p[1]-4:.1f}" text-anchor="middle" font-size="14.5" font-weight="800" fill="#f8fafc">C1: 47 µF</text>')
    s2.append(f'<text x="{c1cx-10:.1f}" y="{c1p[1]+14:.1f}" text-anchor="middle" font-size="12" fill="#cbd5e1">Fits Ø5–10 mm</text>')
    s2.append(_svg_solder_joint(*c1p, 6.0))
    s2.append(_svg_solder_joint(*c1n, 6.0))
    s2.append(f'<text x="{c1cx - c1r - 12:.1f}" y="{c1p[1]+5:.1f}" text-anchor="end" font-size="15" font-weight="800" fill="#16a34a">+ 3.3V</text>')
    s2.append(f'<text x="{c1cx + c1r + 12:.1f}" y="{c1n[1]+5:.1f}" font-size="15" font-weight="800" fill="#dc2626">− GND</text>')

    c2p, c2n = mxy(*C2_POS), mxy(*C2_NEG)
    c2cx = 0.5 * (c2p[0] + c2n[0])
    s2.append(f'<rect x="{c2p[0]:.1f}" y="{c2p[1]-2.8:.1f}" width="{c2n[0]-c2p[0]:.1f}" height="5.6" fill="url(#metal-lead)" data-metal-lead="1"/>')
    s2.append(f'<ellipse cx="{c2cx:.1f}" cy="{c2p[1]:.1f}" rx="{2.5*sc2:.1f}" ry="{1.2*sc2:.1f}" fill="url(#cer-yellow)" stroke="#854d0e" stroke-width="1.6"/>')
    s2.append(f'<text x="{c2cx:.1f}" y="{c2p[1]+4.5:.1f}" text-anchor="middle" font-size="12.5" font-weight="800" fill="#422006">C2: 104 (0.1µF)</text>')
    s2.append(_svg_solder_joint(*c2p, 5.5))
    s2.append(_svg_solder_joint(*c2n, 5.5))

    # Show S3 left edge reference bar + active pin domes FIRST (so wires draw cleanly on top)
    s3_l = mxy(S3_PCB_X0, +18.47)
    s2.append(f'<rect x="{s3_l[0]:.1f}" y="{s3_l[1]:.1f}" width="{5.2*sc2:.1f}" height="{(18.47-(-2.8))*sc2:.1f}" fill="#0f172a" stroke="#334155" stroke-width="1.8"/>')
    for idx in range(9):
        py = S3_PIN1_Y - idx * 2.54
        if py < -2.2:
            continue
        pp = mxy(S3_J1_X, py)
        s2.append(f'<circle cx="{pp[0]:.1f}" cy="{pp[1]:.1f}" r="6.8" fill="#d4af37" stroke="#78350f" stroke-width="1.3"/>')
        s2.append(f'<text x="{pp[0]+12:.1f}" y="{pp[1]+4:.1f}" font-size="12" font-weight="700" fill="#f8fafc">P{idx+1} {S3_J1_LABELS[idx]}</text>')

    # Draw silicone leads BEFORE labels, with labels cleanly offset above each wire (zero wire/text collision!)
    for p_idx, rkey, col in ((1, "R_RC", "#dc2626"), (4, "R1", "#f97316"), (5, "R2", "#16a34a"), (6, "R3", "#f97316"), (7, "R4", "#16a34a")):
        p0 = mxy(S3_J1_X, S3_PIN1_Y - (p_idx - 1) * 2.54)
        p1 = mxy(X_RES_R, ROW_MAP[rkey][2])
        mx = mxy(+4.4, 0)[0] if p_idx % 2 == 0 else mxy(+6.2, 0)[0]
        s2.append(_svg_silicone_wire([p0, (mx, p0[1]), (mx, p1[1]), p1], col, 4.6))
        s2.append(_svg_solder_joint(*p0, 5.6))
        s2.append(_svg_solder_joint(*p1, 5.6))

    # Macro resistors & stubs in Y = -2.2 .. +29 mm (labels neatly tucked above/beside with clean white pill!)
    for key, kind, ry, label, val, s3_pin, net_l, net_r in ROWS:
        if ry < -2.2:
            continue
        pl = mxy(X_RES_L, ry)
        pr = mxy(X_GND_RIGHT if net_r == "GND" else X_RES_R, ry)
        if kind == "res":
            s2.append(_svg_resistor_h(pl[0], pr[0], pl[1], val, label, sc2 * 0.70))
            lx_lbl = pr[0] + 12
            ly_lbl = pl[1] - 11 if net_r != "GND" and key in ("R_RC", "R2", "R1", "R4", "R3") else pl[1] + 4
            s2.append(f'<text x="{lx_lbl:.1f}" y="{ly_lbl:.1f}" font-size="12" font-weight="700" fill="#0f172a">{label} ({val}) → {s3_pin}</text>')
        else:
            s2.append(f'<circle cx="{pl[0]:.1f}" cy="{pl[1]:.1f}" r="8.5" fill="#fef3c7" stroke="#b45309" stroke-width="2"/>')
            s2.append(_svg_solder_joint(pl[0], pl[1], 5.8))
            s2.append(f'<text x="{pl[0]+15:.1f}" y="{pl[1]+4:.1f}" font-size="12" font-weight="700" fill="#92400e">{label} stub-up ({val}) → {s3_pin}</text>')

    # Callout box on right margin (completely outside cavity border!)
    s2.append('<rect x="1062" y="96" width="272" height="245" rx="8" fill="#ffffff" stroke="#cbd5e1" stroke-width="1.5"/>')
    s2.append('<text x="1078" y="124" font-size="13.5" font-weight="800" fill="#0f172a">MACRO BUILD NOTES</text>')
    s2.append('<text x="1078" y="150" font-size="12" fill="#334155">1. Bend 11× resistors to 10.16 mm,</text>')
    s2.append('<text x="1078" y="168" font-size="12" fill="#334155">   and 2× 100kΩ to 15.30 mm (GND).</text>')
    s2.append('<text x="1078" y="194" font-size="12" fill="#334155">2. Seat bodies between 1.15 mm</text>')
    s2.append('<text x="1078" y="212" font-size="12" fill="#334155">   stout PETG cradle ribs.</text>')
    s2.append('<text x="1078" y="238" font-size="12" fill="#334155">3. Leave right leads stubbed 5 mm</text>')
    s2.append('<text x="1078" y="256" font-size="12" fill="#334155">   up for 1-to-1 silicone landings.</text>')
    s2.append('<text x="1078" y="284" font-size="12" font-weight="700" fill="#0284c7">4. Blue dashed = Ø3.25 mm Honbay</text>')
    s2.append('<text x="1078" y="302" font-size="12" font-weight="700" fill="#0284c7">   locator peg bores (11.43 C-C).</text>')
    s2.append("</svg>")

    mac_svg = ARTIFACT_DIR / "armory_4mic_hub_v1_0_discrete_macro.svg"
    mac_png = ARTIFACT_DIR / "armory_4mic_hub_v1_0_discrete_macro.png"
    mac_svg.write_text("\n".join(s2), encoding="utf-8")
    cairosvg.svg2png(url=str(mac_svg), write_to=str(mac_png), output_width=1360)
    print(f"Saved View #2: {mac_svg.name} + .png")

    # =========================================================================
    # VIEW #3: 2-Panel KiCad-Style Topside + Flipped Bottom (Z=0.45 mm Real BRep Slice!)
    # =========================================================================
    W3, H3 = 1560, 960
    sc3 = 6.8
    p1_ox, p1_oy = 420.0, 445.0
    p2_ox, p2_oy = 1140.0, 445.0  # Flipped left<->right (X -> -X, keeping +Y UP!)

    def txy(x, y): return (p1_ox + x * sc3, p1_oy - y * sc3)
    def fxy(x, y): return (p2_ox - x * sc3, p2_oy - y * sc3)  # Flipped horizontally!

    net_palette = {
        "GND": "#0f172a",
        "3V3_MIC": "#dc2626", "J2_3V3": "#dc2626", "J3_3V3": "#dc2626", "J4_3V3": "#dc2626",
        "J1_SCK": "#ea580c", "J2_SCK": "#ea580c", "J3_SCK": "#ea580c", "J4_SCK": "#ea580c",
        "J1_WS": "#16a34a",  "J2_WS": "#16a34a",  "J3_WS": "#16a34a",  "J4_WS": "#16a34a",
        "SD_J1": "#2563eb",  "SD_J2": "#2563eb",  "SD_J3": "#0284c7",  "SD_J4": "#0284c7",
        "J2_LR": "#9333ea",  "J4_LR": "#9333ea",
    }

    s3 = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W3} {H3}" width="{W3}" height="{H3}" style="background:#ffffff;font-family:Segoe UI,Arial,sans-serif;">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        '<text x="34" y="36" font-size="21" font-weight="800" fill="#0f172a">Armory 4-Mic Hub (v1.0) — 2-Panel Workbench Wiring Blueprint (DRC 42)</text>',
        '<text x="34" y="58" font-size="13" fill="#475569">Panel 1: Topside Placement &amp; Pin Map (+Y UP) · Panel 2: Flipped Bottom Z=0.45 mm Real BRep Slice (Flip Left↔Right Only, +Y Stays UP)</text>',
        '<text x="420" y="92" text-anchor="middle" font-size="15" font-weight="700" fill="#0f172a">PANEL 1: TOPSIDE COMPONENT &amp; GPIO MAP (▲ ANTENNA / CAP BAY)</text>',
        '<text x="1140" y="92" text-anchor="middle" font-size="15" font-weight="700" fill="#0f172a">PANEL 2: FLIPPED UNDERSIDE Z=0 BARE 24 AWG TRACES (BRep Slice)</text>',
    ]

    # Panel 1: Clean architectural outline + labeled blocks
    op1 = txy(X_MIN, Y_MAX)
    s3.append(f'<rect x="{op1[0]:.1f}" y="{op1[1]:.1f}" width="{(X_MAX-X_MIN)*sc3:.1f}" height="{(Y_MAX-Y_MIN)*sc3:.1f}" rx="{CORNER_R*sc3:.1f}" fill="#f8fafc" stroke="#0f172a" stroke-width="2"/>')
    for j in JACK_SPECS:
        jp = txy(JACK_POCKET_X0 + 0.2, j["y"] + 0.5 * JACK_BODY_Y)
        s3.append(f'<rect x="{jp[0]:.1f}" y="{jp[1]:.1f}" width="{JACK_BODY_X*sc3:.1f}" height="{JACK_BODY_Y*sc3:.1f}" fill="#e2e8f0" stroke="#334155" stroke-width="1.5"/>')
        jc = txy(JACK_CTR_X, j["y"])
        s3.append(f'<text x="{jc[0]:.1f}" y="{jc[1]-4:.1f}" text-anchor="middle" font-size="13" font-weight="800" fill="#0f172a">{j["id"]} · {j["station"]}</text>')
        s3.append(f'<text x="{jc[0]:.1f}" y="{jc[1]+13:.1f}" text-anchor="middle" font-size="11" fill="#475569">{j["i2s"]} (L/R={j["lr_mode"]})</text>')
    # S3 block + active pins labeled cleanly
    sp1 = txy(S3_PCB_X0, S3_PCB_Y1)
    s3.append(f'<rect x="{sp1[0]:.1f}" y="{sp1[1]:.1f}" width="{28.0*sc3:.1f}" height="{56.87*sc3:.1f}" fill="#dbeafe" stroke="#1d4ed8" stroke-width="1.8"/>')
    sc_txt = txy(S3_CTR_X + 3.0, +4.0)
    s3.append(f'<text x="{sc_txt[0]:.1f}" y="{sc_txt[1]:.1f}" text-anchor="middle" font-size="14" font-weight="800" fill="#1e3a8a">ESP32-S3-N16R8</text>')
    s3.append(f'<text x="{sc_txt[0]:.1f}" y="{sc_txt[1]+18:.1f}" text-anchor="middle" font-size="12" fill="#1e40af">Right-Side Up</text>')
    s3.append(f'<text x="{sc_txt[0]:.1f}" y="{sc_txt[1]+34:.1f}" text-anchor="middle" font-size="12" fill="#1e40af">USB (L) · COM (R)</text>')
    active_j1 = {1: "P1 3V3", 4: "P4 G4", 5: "P5 G5", 6: "P6 G6", 7: "P7 G7", 8: "P8 G15", 9: "P9 G16", 10: "P10 G17", 11: "P11 G18", 12: "P12 G8", 15: "P15 G9", 22: "P22 GND"}
    for pnum, plbl in active_j1.items():
        pt = txy(S3_J1_X, S3_PIN1_Y - (pnum - 1) * 2.54)
        s3.append(f'<circle cx="{pt[0]:.1f}" cy="{pt[1]:.1f}" r="3.8" fill="#1d4ed8"/>')
        s3.append(f'<text x="{pt[0]+8:.1f}" y="{pt[1]+4:.1f}" font-size="11.5" font-weight="700" fill="#0f172a">{plbl}</text>')
    # Middle discretes schematic callouts (wide clean badges — zero overflow!)
    for key, kind, ry, label, val, s3_pin, net_l, net_r in ROWS:
        pl, pr = txy(X_RES_L, ry), txy(X_GND_RIGHT if net_r == "GND" else X_RES_R, ry)
        if kind == "res":
            bw_box = max(76.0, pr[0] - pl[0] + 6.0)
            bx_box = pl[0] - 3.0
            s3.append(f'<rect x="{bx_box:.1f}" y="{pl[1]-7:.1f}" width="{bw_box:.1f}" height="14" rx="3" fill="#bfdbfe" stroke="#1d4ed8" stroke-width="1"/>')
            s3.append(f'<text x="{bx_box + 0.5*bw_box:.1f}" y="{pl[1]+3.5:.1f}" text-anchor="middle" font-size="9.5" font-weight="700" fill="#0f172a">{label} ({val})</text>')
        else:
            s3.append(f'<circle cx="{pl[0]:.1f}" cy="{pl[1]:.1f}" r="4.5" fill="#fde68a" stroke="#b45309" stroke-width="1.2"/>')
            s3.append(f'<text x="{pl[0]+10:.1f}" y="{pl[1]+4:.1f}" font-size="10.5" font-weight="700" fill="#92400e">{label}</text>')

    # Panel 2: Real ground-truth BRep Z=0.45 mm slice overlaid with color-coded bare 24 AWG traces!
    for (x0, y0), (x1, y1) in z0_segs:
        a, b = fxy(x0, y0), fxy(x1, y1)
        s3.append(f'<line x1="{a[0]:.1f}" y1="{a[1]:.1f}" x2="{b[0]:.1f}" y2="{b[1]:.1f}" stroke="#94a3b8" stroke-width="1.0"/>')

    # Highlight the 4 open RJ45 underside solder windows
    for idx, w in enumerate(windows):
        # Flipped X: x1 maps to smaller SVG X!
        p_tl = fxy(w["x1"], w["y1"])
        ww = (w["x1"] - w["x0"]) * sc3
        wh = (w["y1"] - w["y0"]) * sc3
        s3.append(f'<rect x="{p_tl[0]:.1f}" y="{p_tl[1]:.1f}" width="{ww:.1f}" height="{wh:.1f}" fill="#fef9c3" fill-opacity="0.55" stroke="#ca8a04" stroke-width="1.4" stroke-dasharray="4 2"/>')
        lbl_p = fxy(WIN_X0 - 2.0, JACK_SPECS[idx]["y"])
        s3.append(f'<text x="{lbl_p[0]+8:.1f}" y="{lbl_p[1]+4:.1f}" font-size="12" font-weight="800" fill="#854d0e">{JACK_SPECS[idx]["id"]}</text>')

    # Overlay color-coded Z=0 traces from exact OpenCASCADE Wires
    for net, pts in traces.items():
        col = net_palette.get(net, "#334155")
        d = "M " + " L ".join(f"{fxy(x,y)[0]:.1f},{fxy(x,y)[1]:.1f}" for x, y in pts)
        s3.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>')

    # Pin dots in Panel 2
    for pname, (px, py), pnet, pdia in all_pins:
        if pnet.startswith("__PEG"):
            continue
        fp = fxy(px, py)
        s3.append(f'<circle cx="{fp[0]:.1f}" cy="{fp[1]:.1f}" r="2.8" fill="#ffffff" stroke="{net_palette.get(pnet, "#334155")}" stroke-width="1.4"/>')

    # Solid-floor callout over flipped S3 side (+X in Base -> LEFT side of Panel 2!)
    s3_f = fxy(S3_CTR_X, 0.0)
    s3.append(f'<text x="{s3_f[0]:.1f}" y="{s3_f[1]-8:.1f}" text-anchor="middle" font-size="13" font-weight="800" fill="#475569">100% SOLID FLOOR</text>')
    s3.append(f'<text x="{s3_f[0]:.1f}" y="{s3_f[1]+10:.1f}" text-anchor="middle" font-size="12" fill="#64748b">(S3 Headers Enclosed)</text>')
    s3.append(f'<text x="{s3_f[0]:.1f}" y="{s3_f[1]+28:.1f}" text-anchor="middle" font-size="12" fill="#64748b">Zero Bottom Pins</text>')

    # Bottom Reference Banner
    s3.append('<rect x="34" y="810" width="1492" height="126" rx="8" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1.5"/>')
    s3.append('<text x="54" y="836" font-size="13.5" font-weight="800" fill="#0f172a">T568B DROP PINOUT (All 4 Jacks) &amp; SEALING NOTES</text>')
    s3.append('<text x="54" y="860" font-size="12.5" fill="#0f172a">Pin 1 (Org/W) = SCK · Pin 3 (Grn/W) = WS · Pin 5 (Blu/W) = SD (inline 47Ω at mic) · Pin 7 (Brn/W) = 3.3V · Pin 8 (Brn) = L/R (J1/J3→GND, J2/J4→10kΩ→3.3V) · Pins 2+4+6 = GND</text>')
    s3.append('<text x="54" y="884" font-size="12.5" fill="#0f172a">Z=0 Bus Wire: Jameco 24 AWG bare solid tinned copper (0.51 mm). Solder RJ45 windows quickly (&lt;1 s, 330 °C), verify zero bridges w/ multimeter, seal Z=0 underside with Kapton/vinyl tape.</text>')
    s3.append('<text x="54" y="908" font-size="12.5" font-weight="700" fill="#dc2626">VERIFY BEFORE SOLDERING: Run 5-sec continuity beep on one Honbay jack with a crimped T568B patch cord confirming Pin 1 = -Y inner row, Pin 8 = +Y outer row.</text>')
    s3.append("</svg>")

    bp_svg = ARTIFACT_DIR / "armory_4mic_hub_v1_0_wiring_blueprint.svg"
    bp_png = ARTIFACT_DIR / "armory_4mic_hub_v1_0_wiring_blueprint.png"
    bp_svg.write_text("\n".join(s3), encoding="utf-8")
    cairosvg.svg2png(url=str(bp_svg), write_to=str(bp_png), output_width=1560)
    print(f"Saved View #3: {bp_svg.name} + .png")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--render-svgs", action="store_true", help="Render Gate 5 DRC 42 SVGs + PNGs (run ONLY after Gate 4 passes)")
    args = ap.parse_args()
    if args.render_svgs:
        render_drc42_svgs_and_pngs()
    else:
        build_cad()
