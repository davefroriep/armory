"""
Armory 4-Mic Room Array Hub (Rev v1.3) — Direct-Leg Hybrid 3DPCB Enclosure (PETG)
=================================================================================
Rev v1.3 Solder-Access Polish (vs v1.2):
  - Recessed all 4 Honbay RJ45 pocket floors 1.25 mm deeper (JACK_FLOOR_Z = 3.25 mm vs
    4.50 mm passive floor) so the Honbay rear pins sit flush at Z=0 alongside the bare
    24 AWG traces for effortless bottom soldering (2.30 mm solid PETG above Z=0 channels).
  - Widened each RJ45 open pin window +0.50 mm toward the 2 alignment pegs
    (WIN_X1 = -31.65 -> -31.15 mm; 5.60 mm total window width, 2.99 mm solid PETG bridge
    to the Ø3.25 mm peg bores) and shifted _left_fan_in() slightly right to keep 100%
    straight horizontal exits across the wider window (DRC 40 >= 1.20 mm).

Rev v1.2 Test-Fit Polish (vs v1.1):
  - Widened RJ45 Base pockets in Y to 15.80 mm (+1.25 mm vs v1.1) and Lid cutouts to 16.05 mm
    for caliper-verified 15.35 mm Honbay 180-deg jack body width (1.80 mm solid PETG dividers;
    J4 bottom pocket wall fused seamlessly into -Y wall).
  - Shifted dual stadium USB-C ports UP +0.50 mm (USB_CENTER_Z = 13.60 mm, slot 11.70..15.50 mm,
    1.00 mm solid lintel below H_BASE=16.50 mm) while keeping S3 piers at Z=10.00 mm so 8.50 mm
    headers retain their 0.30 mm air gap above the 1.20 mm solid floor.

Rev v1.1 Direct-Leg Architecture:
  - Eliminates 11 topside silicone wires & 11 solder joints by aligning all 9 series
    resistors (R_RC 10 Ohm + R1-R8 47 Ohm) at >= 5.08 mm pitch (5.08 / 7.62 mm!) dead-level
    horizontally (ΔY = 0.00 mm) with ESP32-S3 Left Header (J1) pins 1, 4, 6, 8, 10, 12,
    15, 17, 19 — so each resistor's unclipped right leg stair-steps over the insulated
    Z=11.40 mm PETG rest wall and solders straight onto its S3 pin with ZERO diagonal
    fanning and ~4.53 mm bare-leg air clearance!
  - Staggers R_PD0 & R_PD1 (100 kOhm I2S0/I2S1 SD pulldowns) in X (+0.60..+6.90 mm) directly
    from the ruler-straight Z=0 GND spine (X=-0.20) straight onto S3 Pin 5 (G5) and Pin 16 (G10).
  - Mounts R_PU2 & R_PU4 (10 kOhm L/R pull-ups) upright at exact 3.60 mm pitch directly bridging
    J2 P8 <-> V3V3_2 and J4 P8 <-> V3V3_4 (eliminates 2 more silicone jumpers!).
  - Only 7 short topside silicone hops remain across the entire Hub (3 red 3.3 V
    daisy-chain hops + 4 blue I2S0_SD / I2S1_SD hops; GND stubs straight onto P22).

Unified Mated Coordinates (mm), upright along +Z (DRC 34):
  - X: -40.20 .. +40.20 mm (80.40 mm main body; +2x 14x18 mm joist ears -> 108.40 mm ear-to-ear)
  - Y: -40.00 .. +42.40 mm (82.40 mm main body; -Y = dual USB-C flush end, +Y = antenna & cap bay)
  - Z:   0.00 .. +21.80 mm (H_BASE = 16.50 mm split line; TONGUE_H = 3.20 mm; ROOF_T = 1.80 mm)

Exported Printables (models/, Z_print = 0.00 mm, Supports OFF, Brim OFF):
  - armory_4mic_hub_v1_3_base.step (Z_print = 0.00 .. 19.70 mm, flat bottom down)
  - armory_4mic_hub_v1_3_lid.step  (Z_print = 0.00 ..  5.30 mm, roof down, rotated 180 deg about Y)
"""

from __future__ import annotations

import argparse
import html
import json
import math
import os
import random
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
    Plane,
    RectangleRounded,
    SlotOverall,
    Text,
    export_step,
    extrude,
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
from circuit_model import (  # noqa: E402
    BeepCheckRow,
    ChecklistItem,
    CircuitModel,
    ComponentDef,
    ConnectorDef,
    McuPinDef,
)
from pcb_helpers import (  # noqa: E402
    CHANNEL_D,
    CHANNEL_W,
    MOAT_DEPTH,
    MOAT_DIA,
    build_positive_snap_tongue,
    cut_z0_solder_moat_and_bore,
    cut_z0_trace_network,
    make_filleted_trace_wire,
)
from photoreal_bench import (  # noqa: E402
    catmull_rom_svg_path,
    composite_photoreal_png,
    photoreal_defs,
    svg_organic_bare_lead,
    svg_photoreal_resistor_h,
    svg_silicone_cable_organic,
    svg_solder_blob,
)
from silkscreen_svg import (  # noqa: E402
    svg_dashed_z0_trace,
    svg_direct_resistor,
    svg_halo_text,
    svg_metal_defs,
    svg_mini_resistor_swatch,
    svg_sch_cap_v,
    svg_sch_gnd,
    svg_sch_junction,
    svg_sch_resistor_h,
    svg_sch_resistor_v,
    svg_sch_vcc,
    svg_silicone_wire,
    svg_silk_pill,
    svg_solder_joint,
)

# ---------------------------------------------------------------------------
# Project Paths & Revision Constants
# ---------------------------------------------------------------------------
PROJECT_ROOT = Path(__file__).resolve().parent.parent
MODELS_DIR = PROJECT_ROOT / "models"
ARTIFACT_DIR = Path(r"C:\Users\davef\.gemini\antigravity\brain\16cd61e2-9f2d-4e88-bc00-8adda46dec3d")
SCRATCH_DIR = ARTIFACT_DIR / "scratch"

REV = "v1.4"
LID_REV = "v1.4"
BASE_STEP = MODELS_DIR / "armory_4mic_hub_v1_4_base.step"
LID_STEP = MODELS_DIR / "armory_4mic_hub_v1_4_lid.step"
SPEC_JSON = SCRATCH_DIR / "armory_4mic_hub_v1_4_spec.json"
CHECKLIST_JSON = SCRATCH_DIR / "armory_4mic_hub_v1_4_checklist.json"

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

# Z-Stackup (Bottom-Up, DRC 13 — Rev v1.4 Flush-RJ45 Profile: -2.00 mm total height!)
WELL_FLOOR_Z = 4.50                 # Passives / resistor floor (4.50 mm thermal shield for Z=0 moats)
JACK_FLOOR_Z = 3.25                 # Recessed RJ45 pockets (Honbay 3.25 mm pins flush at Z=0; top face at 19.65 mm!)
S3_FLOOR_Z = 0.96                   # Solid watertight bottom under S3 header troughs (exact 4x 0.24 mm layers)
S3_PCB_BOT_Z = 9.65                 # S3 underside (8.50 mm headers hang to Z=1.15 mm -> 0.19 mm air, 8.69 mm airgap)
S3_PCB_T = 1.50                     # Caliper-verified S3 PCB thickness
S3_PCB_TOP_Z = S3_PCB_BOT_Z + S3_PCB_T  # 11.15 mm
S3_REST_WALL_Z = S3_PCB_TOP_Z - 0.10    # 11.05 mm (insulated direct-leg rest flush w/ S3 top)
USB_CENTER_Z = S3_PCB_TOP_Z + 2.10  # 13.25 mm (verified +2.10 mm above PCB top; U-cradle 11.40..15.05 mm)
USB_SLOT_W = 9.80                   # 8.89 mm shell + 0.91 mm boot clearance
USB_SLOT_H = 3.70                   # Bottom stadium arc 11.40..13.25, open U-cradle to H_BASE=15.05 (closed by flat Lid)

H_BASE = 15.05                      # Base/Lid split line (flat Lid skirt closes top of USB-C U-cradles cleanly)
TONGUE_H = 3.05                     # DRC 10 positive snap tongue (15.05 .. 18.10 mm)
TONGUE_T = 1.45                     # DRC 30 structural tongue thickness
RADIAL_CLR = 0.09                   # Tight slip clearance
BARB_PROUD = 0.60                   # Net mechanical interference = 0.51 mm >= 0.45 mm
ROOF_T = 1.50                       # 0.30 mm deboss -> 1.20 mm solid 5-layer backing (DRC 8)
LID_CEIL_Z = 18.30                  # 0.20 mm clear above tongue; 3.85 mm clear above WROOM-1 shield; 13.80 mm Cap Bay
H_TOTAL = LID_CEIL_Z + ROOF_T       # 19.80 mm total assembled height (Honbay RJ45 at 19.65 mm -> 0.15 mm FLUSH!)
CORNER_R = 2.60                     # Outer vertical corner fillet
ELEPHANT_CHAMFER = 0.80             # DRC 29 anti-elephant-foot chamfer at Z=0

# External Joist Mounting Ears (flat on Z=0..4.50, centered along Y away from antenna & USB-C)
EAR_OUT = 14.00
EAR_Y_SPAN = 18.00
EAR_Z_H = 4.50
EAR_SCREW_D = 4.40
EAR_HOLE_X_OFF = 7.50

# ---------------------------------------------------------------------------
# Zone 1 (-X): 4x Honbay Vertical 180-deg RJ45 Jacks (Orientation B, 17.60 mm pitch)
# Contact window faces -X; Latch faces +X (inward thumb access); Pin 1 = -Y, Pin 8 = +Y
# ---------------------------------------------------------------------------
JACK_BODY_X = 16.41
JACK_BODY_Y = 15.35                 # Caliper-verified 2026-12-25 (across 2 pegs & 8 pins)
JACK_POCKET_X0 = -36.20
JACK_POCKET_X1 = -19.40
JACK_CTR_X = 0.5 * (JACK_POCKET_X0 + JACK_POCKET_X1)  # -27.80 mm
LID_CUT_CTR_X = JACK_CTR_X + 0.25   # -27.55 mm (+0.25 mm toward S3 per Dave's v1.3.1 photo alignment check!)
JACK_POCKET_Y_W = 15.80             # 15.35 + 0.45 mm PETG slip fit (1.80 mm solid dividers)
LID_CUT_X_W = 17.20
LID_CUT_Y_W = 16.05                 # 15.35 + 0.70 mm smooth Lid slip clearance (1.55 mm webs)
JACK_WALL_TOP_Z = 10.50

JACK_SPECS = [
    {"id": "J1", "station": "Smith", "y": +24.20, "lr_mode": "GND", "i2s": "I2S0_L"},
    {"id": "J2", "station": "Rack",  "y":  +6.60, "lr_mode": "3V3", "i2s": "I2S0_R"},
    {"id": "J3", "station": "Legs",  "y": -11.00, "lr_mode": "GND", "i2s": "I2S1_L"},
    {"id": "J4", "station": "Fly",   "y": -28.60, "lr_mode": "3V3", "i2s": "I2S1_R"},
]

X_JACK_CONTACT = JACK_POCKET_X0 + 0.20      # -36.00 mm
X_PIN_EVEN = X_JACK_CONTACT + 0.55          # -35.45 mm (Pins 2, 4, 6, 8)
X_PIN_ODD = X_JACK_CONTACT + 3.05           # -32.95 mm (Pins 1, 3, 5, 7)
X_PEG = (JACK_POCKET_X1 - 0.20) - 6.94      # -26.54 mm
PEG_HALF_SPAN = 11.43 / 2.0                 # 5.715 mm
PEG_BORE_D = 3.25

WIN_X0 = -36.75                             # 3.45 mm solid outer left wall
WIN_X1 = -31.15                             # +0.50 mm wider toward pegs (2.99 mm solid PETG before peg bore)
WIN_HALF_Y = 5.45

# ---------------------------------------------------------------------------
# Zone 3 (+X): ESP32-S3-DevKitC-1 (N16R8, Right-Side Up, Pre-Soldered Headers)
# ---------------------------------------------------------------------------
S3_POCKET_X0 = +8.60
S3_POCKET_X1 = +37.00               # 28.40 mm pocket (28.00 mm PCB + 0.40 mm slip)
S3_PCB_X0 = S3_POCKET_X0 + 0.20     # +8.80 mm
S3_PCB_X1 = S3_PCB_X0 + 28.00       # +36.80 mm
S3_PCB_Y0 = Y_IN_MIN                # -38.40 mm (flush to -Y USB-C wall)
S3_PCB_Y1 = S3_PCB_Y0 + 56.87       # +18.47 mm
S3_POCKET_Y1 = S3_PCB_Y0 + 57.20    # +18.80 mm
S3_ANT_Y1 = S3_PCB_Y1 + 6.14        # +24.61 mm (14.59 mm clear to +Y wall)
S3_CTR_X = 0.5 * (S3_PCB_X0 + S3_PCB_X1)  # +22.80 mm

USB_L_X = S3_PCB_X0 + 7.58          # +16.38 mm (Native USB)
USB_R_X = S3_PCB_X0 + 19.43         # +28.23 mm (COM / UART)
# Caliper-verified on printed v1.3 Base + 600 DPI scan: 23.0 mm from +X main wall, 20.0 mm from -Y USB wall
RGB_LED_XY = (X_MAX - 23.00, Y_MIN + 20.00)  # (+17.20, -20.00 mm)
LED_TOP_Z = S3_PCB_TOP_Z + 1.70              # 12.85 mm (13.20 mm @ 10.00 piers shifted -0.35 mm w/ S3 piers)
LED_STALK_GAP_Z = 0.80                       # Safe air gap above SMD 5050 LED top
LED_STALK_BOT_Z = LED_TOP_Z + LED_STALK_GAP_Z  # 13.65 mm (4.65 mm below Lid ceiling; 6.15 mm from Lid roof)
LED_STALK_ID = 3.30                          # Ø3.30 mm hollow open through-bore
LED_STALK_WALL = 1.40                        # 3 solid perimeter loops -> Ø6.10 mm OD
LED_STALK_OD = LED_STALK_ID + 2.0 * LED_STALK_WALL  # 6.10 mm
LED_DIFFUSER_T = 0.00                        # Open through-hole straight through outer roof (works in black or any color!)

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

S3_J1_X = S3_PCB_X0 + 1.30          # +10.10 mm
S3_J3_X = S3_J1_X + 25.40           # +35.50 mm
S3_PIN1_Y = S3_PCB_Y1 - 1.77        # +16.70 mm (2.54 mm exact pitch down to Pin 22 at -36.64 mm)
S3_J1_LABELS = [
    "3V3", "3V3", "RST", "G4", "G5", "G6", "G7", "G15", "G16", "G17", "G18",
    "G8", "G3*", "G46*", "G9", "G10", "G11", "G12", "G13", "G14", "5V", "GND",
]


def s3_j1_y(pin_1based: int) -> float:
    return round(S3_PIN1_Y - (pin_1based - 1) * 2.54, 4)


# ---------------------------------------------------------------------------
# Zone 2 (Middle, X = -18.00 .. +7.20 mm): Direct-to-S3 Resistors + Aux Stubs + Cap Bay
# ---------------------------------------------------------------------------
X_AUX = -15.80          # Left auxiliary column (SD stubs & upright 3.60 mm 10 kOhm L/R pull-ups)
X_DIRECT_L = -8.20      # Left Z=0 moats of all 9 direct-to-S3 resistors (body X = -7.30 .. -1.00)
X_GND_RIGHT = -0.20     # Ruler-straight right-side Z=0 GND bus (also R_PD0 & R_PD1 left leads!)

# 9 Direct-to-S3 horizontal series resistors (EVERY pair >= 5.08 mm apart! Right leg -> S3 J1 pin directly!)
DIRECT_RES = [
    # key, pin_1based, y, val, s3_lbl, z0_net, note
    ("R_RC", 1,  s3_j1_y(1),  "10 Ω", "P1 3V3",  "3V3_MIC", "3.3V RC filter"),
    ("R2",   4,  s3_j1_y(4),  "47 Ω", "P4 G4",   "J1_WS",   "J1 Smith WS"),
    ("R1",   6,  s3_j1_y(6),  "47 Ω", "P6 G6",   "J1_SCK",  "J1 Smith SCK"),
    ("R4",   8,  s3_j1_y(8),  "47 Ω", "P8 G15",  "J2_WS",   "J2 Rack WS"),
    ("R3",   10, s3_j1_y(10), "47 Ω", "P10 G17", "J2_SCK",  "J2 Rack SCK"),
    ("R6",   12, s3_j1_y(12), "47 Ω", "P12 G8",  "J3_WS",   "J3 Legs WS"),
    ("R5",   15, s3_j1_y(15), "47 Ω", "P15 G9",  "J3_SCK",  "J3 Legs SCK"),
    ("R8",   17, s3_j1_y(17), "47 Ω", "P17 G11", "J4_WS",   "J4 Fly WS"),
    ("R7",   19, s3_j1_y(19), "47 Ω", "P19 G13", "J4_SCK",  "J4 Fly SCK"),
]
DIRECT_MAP = {r[0]: r for r in DIRECT_RES}

# 2 Direct-to-S3 100 kOhm SD pulldowns (staggered in X: left leg in X_GND_RIGHT=-0.20, body +0.60..+6.90, right leg -> S3 pin!)
PD_RES = [
    # key, pin_1based, y, val, s3_lbl, sig_name
    ("R_PD0", 5,  s3_j1_y(5),  "100 kΩ", "P5 G5",   "I2S0_SD"),
    ("R_PD1", 16, s3_j1_y(16), "100 kΩ", "P16 G10", "I2S1_SD"),
]

# Left auxiliary column (X_AUX = -15.80): SD stub-ups + upright 3.60 mm 10 kOhm L/R pull-ups (R_PU2, R_PU4)
AUX_PINS = [
    # key, y, net, kind (stub|moat), label
    ("SD_J1",   +26.40, "SD_J1",  "stub", "SD_J1 (I2S0)"),
    ("R_PU2_T", +15.00, "J2_LR",  "moat", "R_PU2 10kΩ top (J2 P8)"),
    ("V3V3_2",  +11.40, "J2_3V3", "moat", "V3V3_2 / R_PU2 bot (3.3V)"),
    ("SD_J2",    +7.60, "SD_J2",  "stub", "SD_J2 (I2S0)"),
    ("V3V3_3",   -8.60, "J3_3V3", "stub", "V3V3_3 (3.3V)"),
    ("SD_J3",   -11.60, "SD_J3",  "stub", "SD_J3 (I2S1)"),
    ("R_PU4_T", -19.80, "J4_LR",  "moat", "R_PU4 10kΩ top (J4 P8)"),
    ("V3V3_4",  -23.40, "J4_3V3", "moat", "V3V3_4 / R_PU4 bot (3.3V)"),
    ("SD_J4",   -27.00, "SD_J4",  "stub", "SD_J4 (I2S1)"),
]
AUX_MAP = {a[0]: a for a in AUX_PINS}

# Cap Bay coordinates (generous open bay above R_RC, Y = +27.50 .. +39.20 mm)
C2_POS = (-5.20, +31.00)            # 0.1 uF (104) ceramic: + at -5.20, - at -0.20 (5.00 mm pitch)
C2_NEG = (X_GND_RIGHT, +31.00)
C1_POS = (-5.20, +35.00)            # 47 uF electrolytic: + at -5.20, - at -0.20 (fits up to Ø10x15 mm)
C1_NEG = (X_GND_RIGHT, +35.00)
GND_POST_XY = (X_GND_RIGHT, -34.00) # Bare GND stub-up (bends straight to S3 Pin 22 at -36.64!)

# DRC 46 stout low resistor guide cradle ribs (1.15 mm tall x 1.00 mm wide, between direct-leg resistor bodies)
CRADLE_H = 1.15
CRADLE_W = 1.00
CRADLE_X0, CRADLE_X1 = -6.40, -2.00


def get_cradle_rail_ys() -> list[float]:
    ys = sorted([r[2] for r in DIRECT_RES])
    rails = set()
    for i, y in enumerate(ys):
        if i == 0:
            rails.add(round(y - 2.30, 2))
        if i == len(ys) - 1:
            rails.add(round(y + 2.30, 2))
        if i + 1 < len(ys):
            if ys[i + 1] - y <= 5.50:
                rails.add(round(0.5 * (y + ys[i + 1]), 2))
            else:
                rails.add(round(y + 2.30, 2))
                rails.add(round(ys[i + 1] - 2.30, 2))
    return sorted(rails)


def jack_pin_xy(jack_idx: int, pin_num: int) -> tuple[float, float]:
    """Return exact (x, y) of Pin 1..8 on Jack J1..J4 (jack_idx 0..3) in Orientation B."""
    yj = JACK_SPECS[jack_idx]["y"]
    if pin_num % 2 == 1:  # Odd: 1, 3, 5, 7 (inner +X row)
        k = (pin_num - 1) // 2
        return (X_PIN_ODD, round(yj - 4.445 + k * 2.54, 4))
    else:  # Even: 2, 4, 6, 8 (outer -X row)
        k = (pin_num - 2) // 2
        return (X_PIN_EVEN, round(yj - 3.175 + k * 2.54, 4))


def build_z0_netlist():
    """
    Build 100% planar Z=0 trace network for v1.1 Direct-Leg layout:
      - All 4 jacks' odd pins exit straight horizontally through the 4-lane peg corridor
        (lanes at yj +- 0.87, yj +- 2.61 -> >= 1.12 mm peg walls & >= 1.02 mm trace walls!).
      - Auxiliary pins (SD_J1..4, V3V3_2..4, R_PU2/4) terminate at X_AUX = -15.80 mm.
      - All 8 SCK/WS clock traces glide cleanly through the open highway (X = -13.6..-9.8)
        to the 8 direct-to-S3 resistors at X_DIRECT_L = -8.20 mm (>= 5.08 mm pitch!).
      - Unified ruler-straight right-side GND bus at X_GND_RIGHT = -0.20 catches
        GND_POST, R_PD1, R_PD0, C2_NEG, and C1_NEG with zero jogs!
    """
    windows = [
        {"x0": WIN_X0, "y0": round(j["y"] - WIN_HALF_Y, 3), "x1": WIN_X1, "y1": round(j["y"] + WIN_HALF_Y, 3)}
        for j in JACK_SPECS
    ]

    all_pins = []
    moat_specs = []

    # 1. Register 32 RJ45 pins + 8 peg bore keep-outs
    for idx, j in enumerate(JACK_SPECS):
        jid, yj = j["id"], j["y"]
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

    # 2. Register 9 Direct-to-S3 resistor left leads (X_DIRECT_L = -8.20, Z=0 moats!)
    for key, pnum, ry, val, s3_lbl, z0_net, _ in DIRECT_RES:
        all_pins.append((f"{key}_L", (X_DIRECT_L, ry), z0_net, MOAT_DIA))
        moat_specs.append({"x": X_DIRECT_L, "y": ry, "bore_d": 1.40})

    # 3. Register 2 Direct-to-S3 100 kOhm pulldown left leads (on ruler-straight X_GND_RIGHT = -0.20!)
    for key, pnum, ry, val, s3_lbl, _ in PD_RES:
        all_pins.append((f"{key}_GND", (X_GND_RIGHT, ry), "GND", MOAT_DIA))
        moat_specs.append({"x": X_GND_RIGHT, "y": ry, "bore_d": 1.40})

    # 4. Register 9 Left Auxiliary column pins (X_AUX = -15.80)
    for key, ry, net, kind, _ in AUX_PINS:
        if kind == "moat":
            all_pins.append((key, (X_AUX, ry), net, MOAT_DIA))
            moat_specs.append({"x": X_AUX, "y": ry, "bore_d": 1.45})
        else:
            all_pins.append((key, (X_AUX, ry), net, 1.45))
            moat_specs.append({"x": X_AUX, "y": ry, "bore_d": 1.45, "no_moat": True})

    # 5. Cap Bay & GND_POST
    for pname, xy, net in (
        ("C2_POS", C2_POS, "3V3_MIC"),
        ("C2_NEG", C2_NEG, "GND"),
        ("C1_POS", C1_POS, "3V3_MIC"),
        ("C1_NEG", C1_NEG, "GND"),
        ("GND_POST", GND_POST_XY, "GND"),
    ):
        all_pins.append((pname, xy, net, MOAT_DIA))
        moat_specs.append({"x": xy[0], "y": xy[1], "bore_d": 1.45})

    # -----------------------------------------------------------------------
    # 6. Planar 1D Z=0 Trace Routing (ZERO crossings, >= 1.00 mm walls!)
    # -----------------------------------------------------------------------
    traces = {}

    def _left_fan_in(j_idx: int, pnum: int, lane_y: float) -> list[tuple[float, float]]:
        px, py = jack_pin_xy(j_idx, pnum)
        if pnum == 1:
            x_l0, x_l1 = -30.10, -28.80
        elif pnum == 3:
            x_l0, x_l1 = -30.80, -29.60
        else:
            x_l0, x_l1 = -30.80, -29.70
        pts = [(px, py), (x_l0, py)]
        if abs(lane_y - py) > 0.05:
            pts.append((x_l1, lane_y))
        return pts

    y1, y2, y3, y4 = [j["y"] for j in JACK_SPECS]
    y_mid_12 = round(0.5 * (y1 + y2), 3)  # +15.40
    y_mid_34 = round(0.5 * (y3 + y4), 3)  # -19.80

    # --- J1 (Smith, y=+24.20) ---
    # 3V3_MIC: J1 P7 -> Cap Bay (C1+ -> C2+) -> R_RC_L (-8.20, +16.70) -> cold anchor!
    # Wait: route J1 P7 UP slightly above SD_J1 (+24.84) to +28.50, right to C2_POS (-5.20, +31.0) -> C1_POS?
    # Better: 1D chain WITHOUT tee: J1 P7 -> R_RC_L (-8.20, +16.70)? No, if it drops to +16.70 then climbs back
    # to +31.0, it goes straight RIGHT across X=-10.20 (above J1_WS/J1_SCK!) up to C2_POS -> C1_POS!
    # Check Y order from J1:
    #   J1_P7 (lane +26.81) -> straight right to X=-10.00 -> right to (-8.20, +26.81) -> UP to C2_POS (-5.20, +31.0) -> C1_POS (+35.0)
    #   Wait: then how does R_RC_L (-8.20, +16.70) connect to 3V3_MIC without a tee?!
    #   EASY 1D ORDER: J1_P7 -> C1_POS (-5.20, +35.0) -> C2_POS (-5.20, +31.0) -> straight DOWN along X=-5.20 (between
    #   X_DIRECT_L=-8.20 and X_GND_RIGHT=-0.20 -> 3.00 mm & 5.00 mm clear!) -> R_RC_L (-8.20, +16.70) -> cold anchor (-11.90, +16.70)!
    #   HOLD ON! Check (-11.90, +16.70) vs J1_WS/J1_SCK!
    #   Put cold anchor tail going RIGHT (+X) to (-4.50, +16.70) -> Wait: descending from C2_POS (-5.20, +31.0) straight
    #   into R_RC_L (-8.20, +16.70) -> cold anchor extending DOWN-RIGHT or RIGHT to (-4.50, +16.70) stays COMPLETELY ABOVE J1_WS (+9.08)!
    #   Even cleaner: C1_POS (-5.20, +35.0) -> C2_POS (-5.20, +31.0) -> (-8.20, +27.5) -> R_RC_L (-8.20, +16.70) -> (-8.20, +13.00)!
    #   Check (-8.20, +13.00) vs R2_L (-8.20, +9.08): 3.92 mm -> 3.92 - 1.05 - 0.36 = 2.51 mm WALL!! ZERO CROSSING!!
    #   And J1_P7 enters C1_POS from the top-left: J1_P7 (+27.38) -> lane +26.81 -> X=-21.0 -> UP to (-16.0, +35.0) -> C1_POS (-5.20, +35.0)!
    #   CHECK THAT! Passes cleanly ABOVE SD_J1 (-15.80, +24.84) by > 10 mm!! 100% 1D DAISY-CHAIN!!
    traces["3V3_MIC"] = _left_fan_in(0, 7, round(y1 + 2.61, 3)) + [
        (-22.40, round(y1 + 2.61, 3)),
        (-18.60, C1_POS[1]),
        C1_POS,
        C2_POS,
        (X_DIRECT_L, +27.50),
        (X_DIRECT_L, DIRECT_MAP["R_RC"][2]),
        (X_DIRECT_L, round(DIRECT_MAP["R_RC"][2] - 3.70, 3)),  # Cold anchor (+13.00, 3.92 mm above R2!)
    ]

    # SD_J1 (J1 P5): clears J1_WS (+23.33) by >1.98 mm wall by rising to +26.40!
    traces["SD_J1"] = _left_fan_in(0, 5, round(y1 + 0.87, 3)) + [
        (-19.40, round(y1 + 0.87, 3)),
        (-17.40, AUX_MAP["SD_J1"][1]),
        (X_AUX, AUX_MAP["SD_J1"][1]),
    ]

    # J1_WS (J1 P3 -> R2 at +9.08) & J1_SCK (J1 P1 -> R1 at +4.00):
    # Travel east past X_AUX (-15.80) UP at Y = +23.3 / +21.6 (completely above J2's R_PU2 at +15.00!),
    # then drop smoothly down the clean vertical highway at X = -10.80 (J1_WS) and X = -12.80 (J1_SCK)
    # straight into R2_L (-8.20, +9.08) and R1_L (-8.20, +4.00)!
    # Check X=-12.80 vs X_AUX=-15.80 (moat R=1.05): 3.00 - 1.05 - 0.36 = 1.59 mm >= 1.00 mm WALL!!
    # Check X=-10.80 vs X=-12.80: 2.00 - 0.72 = 1.28 mm >= 1.00 mm WALL!!
    # Check X=-10.80 vs X_DIRECT_L=-8.20 (moat R=1.05): 2.60 - 1.05 - 0.36 = 1.19 mm >= 1.00 mm WALL!!
    traces["J1_WS"] = _left_fan_in(0, 3, round(y1 - 0.87, 3)) + [
        (-22.00, round(y1 - 0.87, 3)),
        (-10.80, round(y1 - 0.87, 3)),
        (-10.80, DIRECT_MAP["R2"][2]),
        (X_DIRECT_L, DIRECT_MAP["R2"][2]),
        (round(X_DIRECT_L + 3.70, 3), DIRECT_MAP["R2"][2]),
    ]
    traces["J1_SCK"] = _left_fan_in(0, 1, round(y1 - 2.61, 3)) + [
        (-23.80, round(y1 - 2.61, 3)),
        (-12.80, round(y1 - 2.61, 3)),
        (-12.80, DIRECT_MAP["R1"][2]),
        (X_DIRECT_L, DIRECT_MAP["R1"][2]),
        (round(X_DIRECT_L + 3.70, 3), DIRECT_MAP["R1"][2]),
    ]

    # --- J2 (Rack, y=+6.60) ---
    # J2_LR (J2 P8): owns J1-J2 inter-jack gap -> stops at R_PU2_T (-15.80, +15.00), cold anchor UP to +18.70!
    # Check (+18.70) vs J1_SCK (-13.00, +21.59): distance = hypot(2.80, 2.89) = 4.02 mm >> 1.72 mm!
    # Check (+18.70) vs SD_J1 (-15.80, +24.84): 6.14 mm!
    p_j2_8 = jack_pin_xy(1, 8)
    traces["J2_LR"] = [
        p_j2_8,
        (X_PIN_EVEN, y_mid_12),
        (-21.80, y_mid_12),
        (-19.20, AUX_MAP["R_PU2_T"][1]),
        (X_AUX, AUX_MAP["R_PU2_T"][1]),
        (X_AUX, round(AUX_MAP["R_PU2_T"][1] + 3.70, 3)),
    ]
    # J2_3V3 (J2 P7 -> V3V3_2 at -15.80, +11.40, moat w/ cold anchor left/angled? No, wait: X_AUX moat needs
    # >= 3.55 mm cold anchor! Extend LEFT? No, left has incoming trace! Extend UP/DOWN? +15.00 is 3.60 mm above,
    # +7.60 is 3.80 mm below -> neither has 3.55 mm + 1.00 mm clearance!
    # FIX: Make V3V3_2 & V3V3_4 clean Ø1.45 mm stub-up bores (like SD_J1/2/3/4 — upright 10 kOhm resistor bottom leg
    # shares the Ø1.55 mm bore? No, DRC 37 forbids 2 wires in a <=1.45 bore, OR simply put R_PU2_T cold anchor
    # going RIGHT? No, X=-12.80 has J1_SCK!
    # EVEN BETTER: put V3V3_2 at X_AUX (-15.80, +11.40) with its cold-anchor tail curving UP-LEFT to (-19.20, +12.80)?
    # Check distance from (-19.20, +12.80) to J2_LR (-19.20, +15.00): 2.20 mm -> 1.48 mm wall >= 1.00 mm!!
    # Check distance from (-19.20, +12.80) to J2_3V3 incoming (-21.0, +9.21): fine (same net!).
    # Wait: even simpler! In build_z0_netlist, V3V3_2 receives ONLY ONE bare Z=0 wire (J2_3V3), which bends straight UP
    # through its Ø1.45 mm bore to the topside where the upright R_PU2 bottom leg + red 3.3V silicone wire solder cleanly
    # on TOP of the board (zero Z=0 moat needed at V3V3_2 — it's a single-wire endpoint stub-up, 100% DRC 2 & DRC 37 clean!).
    # Check R_PU2_T (-15.80, +15.00): cold anchor extends UP to (-15.80, +18.70) -> 6.14 mm clear of SD_J1 (+24.84)
    # and 2.80 mm clear of J1_SCK (-12.80)!! Same for R_PU4_T (-15.80, -19.80) -> cold anchor UP to (-15.80, -16.10)
    # (4.50 mm clear of SD_J3 at -11.60)!!
    traces["J2_3V3"] = _left_fan_in(1, 7, round(y2 + 2.61, 3)) + [
        (-21.40, round(y2 + 2.61, 3)),
        (-19.20, AUX_MAP["V3V3_2"][1]),
        (X_AUX, AUX_MAP["V3V3_2"][1]),
    ]
    traces["SD_J2"] = _left_fan_in(1, 5, round(y2 + 0.87, 3)) + [
        (-19.80, round(y2 + 0.87, 3)),
        (X_AUX, AUX_MAP["SD_J2"][1]),
    ]
    # J2_WS (J2 P3 -> R4 at -1.08) & J2_SCK (J2 P1 -> R3 at -6.16):
    # Completely BELOW J1_SCK (+4.00) and SD_J2 (+7.60)! Stagger X turns cleanly!
    traces["J2_WS"] = _left_fan_in(1, 3, round(y2 - 0.87, 3)) + [
        (-21.80, round(y2 - 0.87, 3)),
        (-15.50, DIRECT_MAP["R4"][2]),
        (X_DIRECT_L, DIRECT_MAP["R4"][2]),
        (round(X_DIRECT_L + 3.70, 3), DIRECT_MAP["R4"][2]),
    ]
    traces["J2_SCK"] = _left_fan_in(1, 1, round(y2 - 2.61, 3)) + [
        (-23.80, round(y2 - 2.61, 3)),
        (-18.20, DIRECT_MAP["R3"][2]),
        (X_DIRECT_L, DIRECT_MAP["R3"][2]),
        (round(X_DIRECT_L + 3.70, 3), DIRECT_MAP["R3"][2]),
    ]

    # --- J3 (Legs, y=-11.00) ---
    # J3_3V3 (J3 P7 -> V3V3_3 at -15.80, -8.00) & SD_J3 (J3 P5 -> SD_J3 at -15.80, -11.60)
    traces["J3_3V3"] = _left_fan_in(2, 7, round(y3 + 2.61, 3)) + [
        (-20.40, round(y3 + 2.61, 3)),
        (X_AUX, AUX_MAP["V3V3_3"][1]),
    ]
    traces["SD_J3"] = _left_fan_in(2, 5, round(y3 + 0.87, 3)) + [
        (-21.20, round(y3 + 0.87, 3)),
        (X_AUX, AUX_MAP["SD_J3"][1]),
    ]
    # J3_WS (J3 P3, lane -11.87 -> R6 at -11.24): wait -11.87 -> -11.24 passes just 0.63 mm below SD_J3 (-15.80, -11.60)!
    # Keep J3_WS cleanly BELOW SD_J3 (-11.60) at Y=-14.20 past X=-15.80, then rise at X=-11.50 to R6 (-8.20, -11.24)!
    # Check (-15.80, -14.20) vs SD_J3 (-15.80, -11.60, dia=1.45): 2.60 - 0.725 - 0.36 = 1.515 mm WALL!!
    traces["J3_WS"] = _left_fan_in(2, 3, round(y3 - 0.87, 3)) + [
        (-21.80, round(y3 - 0.87, 3)),
        (-19.50, -14.20),
        (-12.20, -14.20),
        (-10.40, DIRECT_MAP["R6"][2]),
        (X_DIRECT_L, DIRECT_MAP["R6"][2]),
        (round(X_DIRECT_L + 3.70, 3), DIRECT_MAP["R6"][2]),
    ]
    # J3_SCK (J3 P1, lane -13.61 -> R5 at -18.86): drop below J3_WS cleanly!
    traces["J3_SCK"] = _left_fan_in(2, 1, round(y3 - 2.61, 3)) + [
        (-23.80, round(y3 - 2.61, 3)),
        (-19.80, -16.60),
        (-12.20, -16.60),
        (-10.60, DIRECT_MAP["R5"][2]),
        (X_DIRECT_L, DIRECT_MAP["R5"][2]),
        (round(X_DIRECT_L + 3.70, 3), DIRECT_MAP["R5"][2]),
    ]

    # --- J4 (Fly, y=-28.60) ---
    # J4_LR (J4 P8 -> R_PU4_T at -15.80, -19.80): wait J3_SCK passes at -16.60, so put R_PU4_T cold anchor
    # extending DOWN-RIGHT? No, V3V3_4 is at -23.40! Extend R_PU4_T cold anchor to (-12.10, -19.80)!
    # Check (-12.10, -19.80) vs R5_L (-8.20, -18.86, moat R=1.05): hypot(3.90, 0.94) = 4.01 -> 4.01 - 1.05 - 0.36 = 2.60 mm WALL!!
    # Check (-12.10, -19.80) vs J3_SCK (-12.20, -16.60): 3.20 mm -> 2.48 mm WALL!!
    p_j4_8 = jack_pin_xy(3, 8)
    traces["J4_LR"] = [
        p_j4_8,
        (X_PIN_EVEN, y_mid_34),
        (-21.80, y_mid_34),
        (X_AUX, AUX_MAP["R_PU4_T"][1]),
        (round(X_AUX + 3.70, 3), AUX_MAP["R_PU4_T"][1]),
    ]
    traces["J4_3V3"] = _left_fan_in(3, 7, round(y4 + 2.61, 3)) + [
        (-21.40, round(y4 + 2.61, 3)),
        (-19.20, AUX_MAP["V3V3_4"][1]),
        (X_AUX, AUX_MAP["V3V3_4"][1]),
    ]
    traces["SD_J4"] = _left_fan_in(3, 5, round(y4 + 0.87, 3)) + [
        (-19.80, round(y4 + 0.87, 3)),
        (X_AUX, AUX_MAP["SD_J4"][1]),
    ]
    # J4_WS (J4 P3, lane -29.47 -> R8 at -23.94) & J4_SCK (J4 P1, lane -31.21 -> R7 at -29.02):
    # Pass cleanly BELOW SD_J4 (-15.80, -27.00) at Y=-29.60 and Y=-31.80, then rise after X=-13.20!
    traces["J4_WS"] = _left_fan_in(3, 3, round(y4 - 0.87, 3)) + [
        (-21.60, round(y4 - 0.87, 3)),
        (-13.40, round(y4 - 0.87, 3)),
        (-11.20, DIRECT_MAP["R8"][2]),
        (X_DIRECT_L, DIRECT_MAP["R8"][2]),
        (round(X_DIRECT_L + 3.70, 3), DIRECT_MAP["R8"][2]),
    ]
    traces["J4_SCK"] = _left_fan_in(3, 1, round(y4 - 2.61, 3)) + [
        (-23.60, round(y4 - 2.61, 3)),
        (-13.00, round(y4 - 2.61, 3)),
        (-10.80, DIRECT_MAP["R7"][2]),
        (X_DIRECT_L, DIRECT_MAP["R7"][2]),
        (round(X_DIRECT_L + 3.70, 3), DIRECT_MAP["R7"][2]),
    ]

    # --- Unified 1D GND Bus (Ruler-straight right-side spine at X_GND_RIGHT = -0.20!) ---
    x_gnd_detour = -38.30
    y_gnd_bot = -37.60
    traces["GND"] = [
        jack_pin_xy(0, 8),
        jack_pin_xy(0, 6),
        jack_pin_xy(0, 4),
        jack_pin_xy(0, 2),
        (x_gnd_detour, round(y1 - 6.60, 3)),
        (x_gnd_detour, round(y2 + 3.50, 3)),
        jack_pin_xy(1, 6),
        jack_pin_xy(1, 4),
        jack_pin_xy(1, 2),
        jack_pin_xy(2, 8),
        jack_pin_xy(2, 6),
        jack_pin_xy(2, 4),
        jack_pin_xy(2, 2),
        (x_gnd_detour, round(y3 - 6.60, 3)),
        (x_gnd_detour, round(y4 + 3.50, 3)),
        jack_pin_xy(3, 6),
        jack_pin_xy(3, 4),
        jack_pin_xy(3, 2),
        (X_PIN_EVEN, y_gnd_bot),
        (X_GND_RIGHT, y_gnd_bot),
        GND_POST_XY,
        (X_GND_RIGHT, PD_RES[1][2]),  # R_PD1 (-21.40)
        (X_GND_RIGHT, PD_RES[0][2]),  # R_PD0 (+6.54)
        C2_NEG,
        C1_NEG,
        (C1_NEG[0], round(C1_NEG[1] + 3.70, 3)),
    ]

    # Note: make V3V3_2 & V3V3_4 single-wire Ø1.45 mm stub-up bores (no_moat=True) so upright R_PU2/4
    # bottom leg & red 3.3V hop solder cleanly on top (DRC 2 + DRC 37 1-wire endpoint compliant!)
    for idx, item in enumerate(all_pins):
        if item[0] in ("V3V3_2", "V3V3_4"):
            all_pins[idx] = (item[0], item[1], item[2], 1.45)
    for m in moat_specs:
        if (abs(m["x"] - X_AUX) < 0.05) and (abs(m["y"] - AUX_MAP["V3V3_2"][1]) < 0.05 or abs(m["y"] - AUX_MAP["V3V3_4"][1]) < 0.05):
            m["no_moat"] = True

    return traces, all_pins, windows, moat_specs


def build_cad():
    """Generate Unified Mated Base + Lid (Rev v1.3, DRC 34), verify DRC, and export STEP files."""
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    SCRATCH_DIR.mkdir(parents=True, exist_ok=True)

    traces, all_pins, windows, moat_specs = build_z0_netlist()

    # 0. Fast 2-sec Pre-Flight 3DPCB DRC Engine BEFORE slow BRep booleans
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

    # 1. Monolithic Unified Outer Shell (DRC 34)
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

    # Lid top perimeter anti-elephant-foot chamfer (DRC 29)
    top_edges = [e for e in mono.edges() if abs(e.bounding_box().min.Z - H_TOTAL) < 0.05 and abs(e.bounding_box().max.Z - H_TOTAL) < 0.05]
    mono = mono.chamfer(ELEPHANT_CHAMFER, None, top_edges)

    # 2. Hollow Interior Cavity (Z = WELL_FLOOR_Z .. LID_CEIL_Z)
    in_w = X_IN_MAX - X_IN_MIN
    in_l = Y_IN_MAX - Y_IN_MIN
    in_cx = 0.5 * (X_IN_MIN + X_IN_MAX)
    in_cy = 0.5 * (Y_IN_MIN + Y_IN_MAX)
    main_cav = Box(in_w, in_l, LID_CEIL_Z - WELL_FLOOR_Z).translate(
        (in_cx, in_cy, WELL_FLOOR_Z + 0.5 * (LID_CEIL_Z - WELL_FLOOR_Z))
    )
    mono = mono - main_cav

    # 3. Deeper S3 Header Bay (Z = S3_FLOOR_Z .. WELL_FLOOR_Z, solid 1.20 mm bottom!)
    s3_bay = Box(S3_POCKET_X1 - S3_POCKET_X0, S3_POCKET_Y1 - S3_PCB_Y0, WELL_FLOOR_Z - S3_FLOOR_Z + 0.20).translate(
        (0.5 * (S3_POCKET_X0 + S3_POCKET_X1), 0.5 * (S3_PCB_Y0 + S3_POCKET_Y1), S3_FLOOR_Z + 0.5 * (WELL_FLOOR_Z - S3_FLOOR_Z + 0.20))
    )
    mono = mono - s3_bay

    # 4. Bisect at Z = H_BASE into Base + Lid (DRC 34)
    cut_top = Box(body_w + 40.0, body_l + 40.0, H_TOTAL + 10.0).translate((body_cx, body_cy, H_BASE + 0.5 * (H_TOTAL + 10.0)))
    cut_bot = Box(body_w + 40.0, body_l + 40.0, H_BASE + 10.0).translate((body_cx, body_cy, H_BASE - 0.5 * (H_BASE + 10.0)))
    base = mono - cut_top
    lid_mated = mono - cut_bot

    # 5. Dual True Stadium Open-Top U-Cradle USB-C Ports (DRC 14 & DRC 21, 100% in Base; flat Lid closes top cleanly!)
    for ux in (USB_L_X, USB_R_X):
        with BuildPart() as bp_usb:
            with BuildSketch(Plane.XZ):
                with Locations((ux, USB_CENTER_Z)):
                    SlotOverall(USB_SLOT_W, USB_SLOT_H)
            extrude(amount=WALL_Y_BOT + 1.60, both=True)
        u_open = Box(USB_SLOT_W, (WALL_Y_BOT + 1.60) * 2.0, 3.00).translate((ux, 0.0, USB_CENTER_Z + 1.50))
        base = base - (bp_usb.part + u_open).translate((0.0, Y_MIN + 0.5 * WALL_Y_BOT, 0.0))

    # 6. Stepped Shoulder Tongue + 4x Slotted Cantilever Positive-Click Snaps (DRC 10 & 30)
    t_x0 = X_IN_MIN - TONGUE_T
    t_x1 = X_IN_MAX + TONGUE_T
    t_y1 = Y_IN_MAX + TONGUE_T
    t_y0 = Y_IN_MIN + 0.20

    tongue_outer = Box(t_x1 - t_x0, t_y1 - t_y0, TONGUE_H).translate(
        (0.5 * (t_x0 + t_x1), 0.5 * (t_y0 + t_y1), H_BASE + 0.5 * TONGUE_H)
    )
    tongue_inner = Box(X_IN_MAX - X_IN_MIN, Y_IN_MAX - (t_y0 - 1.0), TONGUE_H + 1.0).translate(
        (0.5 * (X_IN_MIN + X_IN_MAX), 0.5 * ((t_y0 - 1.0) + Y_IN_MAX), H_BASE + 0.5 * TONGUE_H)
    )
    tongue_raw = tongue_outer - tongue_inner

    clr_x0 = t_x0 - RADIAL_CLR
    clr_x1 = t_x1 + RADIAL_CLR
    clr_y1 = t_y1 + RADIAL_CLR
    clr_y0 = t_y0 - 0.40
    lid_clr_outer = Box(clr_x1 - clr_x0, clr_y1 - clr_y0, TONGUE_H + 0.25).translate(
        (0.5 * (clr_x0 + clr_x1), 0.5 * (clr_y0 + clr_y1), H_BASE - 0.10 + 0.5 * (TONGUE_H + 0.25))
    )
    lid_clr_inner = Box(X_IN_MAX - X_IN_MIN - 0.20, Y_IN_MAX - (clr_y0 - 1.0) - 0.10, TONGUE_H + 1.5).translate(
        (0.5 * (X_IN_MIN + X_IN_MAX), 0.5 * ((clr_y0 - 1.0) + Y_IN_MAX - 0.10), H_BASE + 0.5 * TONGUE_H)
    )
    lid_clr_raw = lid_clr_outer - lid_clr_inner

    snap_cfgs = [
        {"axis": "X", "side": -1, "wall_pos": t_x0, "centers": [-19.0, +19.0]},
        {"axis": "X", "side": +1, "wall_pos": t_x1, "centers": [-19.0, +19.0]},
    ]
    tongue_snaps, lid_clr_snaps, lid_snaps_spec = build_positive_snap_tongue(
        tongue_raw, lid_clr_raw,
        h_base=H_BASE, tongue_h=TONGUE_H, tongue_t=TONGUE_T,
        wall_coords=snap_cfgs, radial_clr=RADIAL_CLR, barb_proud=BARB_PROUD,
        crest_h=0.60, tab_len=10.0, slot_w=0.80,
    )
    base = base + tongue_snaps
    lid_mated = lid_mated - lid_clr_snaps

    # 7. External Joist Mounting Ears (flat on Z=0..4.50) + Base Z=0 Anti-Elephant-Foot Chamfer
    for sgn, x_wall in ((-1.0, X_MIN), (+1.0, X_MAX)):
        ear_w = EAR_OUT + 2.0
        ear_cx = x_wall + sgn * (0.5 * EAR_OUT - 1.0)
        with BuildPart() as bp_ear:
            with BuildSketch(Plane.XY):
                with Locations((ear_cx, 0.0)):
                    RectangleRounded(ear_w, EAR_Y_SPAN, 4.50)
            extrude(amount=EAR_Z_H)
        hx = x_wall + sgn * EAR_HOLE_X_OFF
        hole = Cylinder(0.5 * EAR_SCREW_D, EAR_Z_H + 1.0, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((hx, 0.0, -0.5))
        base = base + (bp_ear.part - hole)

    z0_main_face = max(
        [f for f in base.faces() if abs(f.center().Z) < 0.05 and f.normal_at().Z < -0.95],
        key=lambda f: f.area,
    )
    base = base.chamfer(ELEPHANT_CHAMFER, None, z0_main_face.outer_wire().edges())

    # 8. Interior Mechanical Features (DRC 24 & DRC 46)
    # 8a. 4x Honbay RJ45 Pocket Retaining Walls
    ledge_l = Box(1.00, Y_IN_MAX - Y_IN_MIN, JACK_WALL_TOP_Z - WELL_FLOOR_Z + 0.20).translate(
        (X_IN_MIN + 0.30, in_cy, WELL_FLOOR_Z - 0.10 + 0.5 * (JACK_WALL_TOP_Z - WELL_FLOOR_Z + 0.20))
    )
    base = base + ledge_l

    j_span_y0 = Y_IN_MIN - 0.20  # Fuse J4 bottom wall seamlessly into -Y wall (1.90 mm solid, zero sliver)
    j_span_y1 = JACK_SPECS[0]["y"] + 0.5 * JACK_POCKET_Y_W + 1.50
    wall_rj_r = Box(1.40, j_span_y1 - j_span_y0, JACK_WALL_TOP_Z - WELL_FLOOR_Z + 0.20).translate(
        (JACK_POCKET_X1 + 0.70, 0.5 * (j_span_y0 + j_span_y1), WELL_FLOOR_Z - 0.10 + 0.5 * (JACK_WALL_TOP_Z - WELL_FLOOR_Z + 0.20))
    )
    base = base + wall_rj_r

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

    # 8b. ESP32-S3 Piers, Insulated Direct-Leg Rest Wall (Z=11.40 mm) & Anti-Pushout Backstops (DRC 24)
    for pr in S3_PIERS:
        px0, py0, px1, py1 = pr["rect"]
        ex_py0 = py0 - 0.20 if abs(py0 - S3_PCB_Y0) < 0.05 else py0
        p_sol = Box(px1 - px0, py1 - ex_py0, S3_PCB_BOT_Z - S3_FLOOR_Z + 0.20).translate(
            (0.5 * (px0 + px1), 0.5 * (ex_py0 + py1), S3_FLOOR_Z - 0.10 + 0.5 * (S3_PCB_BOT_Z - S3_FLOOR_Z + 0.20))
        )
        base = base + p_sol

    # Left S3 pocket locating wall (X=+7.20..+8.60, top at S3_REST_WALL_Z -> insulated leg rest flush w/ S3 top!)
    s3_wall_l = Box(1.40, (S3_POCKET_Y1 + 2.50) - (S3_PCB_Y0 - 0.20), S3_REST_WALL_Z - S3_FLOOR_Z + 0.20).translate(
        (S3_POCKET_X0 - 0.70, 0.5 * (S3_PCB_Y0 - 0.20 + S3_POCKET_Y1 + 2.50), S3_FLOOR_Z - 0.10 + 0.5 * (S3_REST_WALL_Z - S3_FLOOR_Z + 0.20))
    )
    base = base + s3_wall_l

    for bx0, bx1 in ((S3_POCKET_X0 - 1.40, +12.50), (+33.10, S3_POCKET_X1 + 0.20)):
        bs = Box(bx1 - bx0, 2.50, (S3_PCB_TOP_Z + 1.50) - WELL_FLOOR_Z + 0.20).translate(
            (0.5 * (bx0 + bx1), S3_POCKET_Y1 + 1.25, WELL_FLOOR_Z - 0.10 + 0.5 * ((S3_PCB_TOP_Z + 1.50) - WELL_FLOOR_Z + 0.20))
        )
        base = base + bs

    # 8c. Stout Low Guide Cradle Ribs for Direct-Leg Resistors (DRC 46: 1.15 mm tall x 1.00 mm wide!)
    for ry in get_cradle_rail_ys():
        rib = Box(CRADLE_X1 - CRADLE_X0, CRADLE_W, CRADLE_H + 0.20).translate(
            (0.5 * (CRADLE_X0 + CRADLE_X1), ry, WELL_FLOOR_Z - 0.10 + 0.5 * (CRADLE_H + 0.20))
        )
        base = base + rib

    # Low cap-bay retaining rail separating top cap bay from left wall
    cap_rail = Box(1.10, 7.00, CRADLE_H + 0.20).translate(
        (-16.50, +33.80, WELL_FLOOR_Z - 0.10 + 0.5 * (CRADLE_H + 0.20))
    )
    base = base + cap_rail

    # 9. Recess 4x Honbay RJ45 Pocket Floors (-1.25 mm -> JACK_FLOOR_Z = 3.25 mm so pins sit flush at Z=0!),
    #    Cut 4x Wider Open RJ45 Underside Solder Windows (DRC 40) + 8x Ø3.25 mm Peg Through-Bores
    recessed_pockets = []
    for j in JACK_SPECS:
        py0 = round(j["y"] - 0.5 * JACK_POCKET_Y_W, 3)
        py1 = round(j["y"] + 0.5 * JACK_POCKET_Y_W, 3)
        recessed_pockets.append({"x0": JACK_POCKET_X0 - 0.5, "y0": py0 - 0.5, "x1": JACK_POCKET_X1 + 0.5, "y1": py1 + 0.5})
        rec_cut = Box(JACK_POCKET_X1 - JACK_POCKET_X0, py1 - py0, (WELL_FLOOR_Z - JACK_FLOOR_Z) + 0.60).translate(
            (JACK_CTR_X, j["y"], JACK_FLOOR_Z + 0.5 * ((WELL_FLOOR_Z - JACK_FLOOR_Z) + 0.60))
        )
        base = base - rec_cut

    for w in windows:
        win_cut = Box(w["x1"] - w["x0"], w["y1"] - w["y0"], JACK_FLOOR_Z + 0.70).translate(
            (0.5 * (w["x0"] + w["x1"]), 0.5 * (w["y0"] + w["y1"]), -0.50 + 0.5 * (JACK_FLOOR_Z + 0.70))
        )
        base = base - win_cut

    for j in JACK_SPECS:
        for sgn in (-1.0, +1.0):
            peg_cut = Cylinder(0.5 * PEG_BORE_D, JACK_FLOOR_Z + 1.20, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
                (X_PEG, j["y"] + sgn * PEG_HALF_SPAN, -0.50)
            )
            base = base - peg_cut

    # 10. Cut Z=0 Moats, Vertical Bores & Trace Channels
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

    # 11. Lid Roof Cutouts (Flange-Clearing RJ45 Openings +0.25 mm toward S3, Open Through-Hole LED Stalk, Bold Debossed v1.4 Labels — DRC 8)
    for j in JACK_SPECS:
        jcut = Box(LID_CUT_X_W, LID_CUT_Y_W, ROOF_T + 2.00).translate(
            (LID_CUT_CTR_X, j["y"], LID_CEIL_Z - 0.50 + 0.5 * (ROOF_T + 2.00))
        )
        lid_mated = lid_mated - jcut

    # Hollow LED light-pipe chimney (Ø3.30 mm open through-bore straight through outer roof, Ø6.10 mm OD, 45° root flare)
    stalk_outer = Cylinder(
        0.5 * LED_STALK_OD,
        (LID_CEIL_Z + 0.50) - LED_STALK_BOT_Z,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).translate((RGB_LED_XY[0], RGB_LED_XY[1], LED_STALK_BOT_Z))
    stalk_flare = Cone(
        0.5 * LED_STALK_OD,
        0.5 * LED_STALK_OD + 0.60,
        0.60,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).translate((RGB_LED_XY[0], RGB_LED_XY[1], LID_CEIL_Z - 0.60))
    lid_mated = lid_mated + stalk_outer + stalk_flare

    bore_top_z = (H_TOTAL + 0.50) if LED_DIFFUSER_T <= 0.0 else (H_TOTAL - LED_DIFFUSER_T)
    led_bore = Cylinder(
        0.5 * LED_STALK_ID,
        bore_top_z - (LED_STALK_BOT_Z - 0.40),
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).translate((RGB_LED_XY[0], RGB_LED_XY[1], LED_STALK_BOT_Z - 0.40))
    lid_mated = lid_mated - led_bore

    deboss_d = 0.30
    deboss_items = [
        (f"4-MIC HUB {LID_REV}", 5.4, (+10.5, +34.5), 0.0),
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

    # 12. Mathematically Invert Lid into Printable Bed-Down State (Z=0, DRC 34)
    lid_printable = lid_mated.rotate(Axis.Y, 180).translate((0.0, 0.0, H_TOTAL))

    # 13. Inline Method-1 Integrity Check (Check 3 perimeter + Check 3b zero interior grooves)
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
                fx, fy = f.center().X, f.center().Y
                in_recess = any(
                    rp["x0"] <= fx <= rp["x1"] and rp["y0"] <= fy <= rp["y1"]
                    for rp in recessed_pockets
                )
                if in_recess and abs(fz - JACK_FLOOR_Z) < 0.10:
                    continue
                fbb = f.bounding_box()
                span = max(fbb.max.X - fbb.min.X, fbb.max.Y - fbb.min.Y)
                if span > 4.00:
                    bad_grooves.append((round(fx, 2), round(fy, 2), round(fz, 2), round(span, 2)))
    assert len(bad_grooves) == 0, f"FAIL [Inline Check 3b / DRC 36]: Interior floor grooves found: {bad_grooves}"
    print("[PASS] Inline Check 3 & 3b (DRC 36): Z=0 outer perimeter intact & 0 recessed interior floor grooves.")

    # 14. Export Component STEP Files ONLY into models/
    export_step(base, str(BASE_STEP))
    export_step(lid_printable, str(LID_STEP))
    print(f"Exported Base STEP: {BASE_STEP}")
    print(f"Exported Lid  STEP: {LID_STEP}")

    # 15. Build Gate 4 spec.json
    comps_2d = [
        {"label": "ESP32-S3-N16R8", "x": S3_PCB_X0, "y": S3_PCB_Y0, "w": 28.00, "h": 56.87},
        {"label": "J1_RJ45_Smith",  "x": JACK_POCKET_X0 + 0.2, "y": round(JACK_SPECS[0]["y"] - 0.5 * JACK_BODY_Y, 3), "w": JACK_BODY_X, "h": JACK_BODY_Y},
        {"label": "J2_RJ45_Rack",   "x": JACK_POCKET_X0 + 0.2, "y": round(JACK_SPECS[1]["y"] - 0.5 * JACK_BODY_Y, 3), "w": JACK_BODY_X, "h": JACK_BODY_Y},
        {"label": "J3_RJ45_Legs",   "x": JACK_POCKET_X0 + 0.2, "y": round(JACK_SPECS[2]["y"] - 0.5 * JACK_BODY_Y, 3), "w": JACK_BODY_X, "h": JACK_BODY_Y},
        {"label": "J4_RJ45_Fly",    "x": JACK_POCKET_X0 + 0.2, "y": round(JACK_SPECS[3]["y"] - 0.5 * JACK_BODY_Y, 3), "w": JACK_BODY_X, "h": JACK_BODY_Y},
        {"label": "C1_47uF_Cap",    "x": -6.70, "y": +33.00, "w": 8.00, "h": 5.50},
        {"label": "C2_0.1uF_104",   "x": -6.70, "y": +29.80, "w": 8.00, "h": 2.20},
        {"label": "R_PU2_10kOhm",   "x": -17.00, "y": +11.40, "w": 2.40, "h": 3.60},
        {"label": "R_PU4_10kOhm",   "x": -17.00, "y": -23.40, "w": 2.40, "h": 3.60},
    ]
    for key, pnum, ry, val, s3_lbl, _, _ in DIRECT_RES:
        comps_2d.append({"label": f"{key}_{val}", "x": -7.30, "y": round(ry - 1.15, 3), "w": 6.30, "h": 2.30})
    for key, pnum, ry, val, s3_lbl, _ in PD_RES:
        comps_2d.append({"label": f"{key}_{val}", "x": +0.60, "y": round(ry - 1.15, 3), "w": 6.30, "h": 2.30})

    spec_data = {
        "project": f"Armory 4-Mic Hub ({REV})",
        "has_electronics": True,
        "has_usb_port": True,
        "uses_wire_combs": False,
        "well_floor_z": WELL_FLOOR_Z,
        "split_z": H_BASE,
        "mated_lid_translate_z": H_TOTAL,
        "lid_snaps": lid_snaps_spec,
        "z_budget": {"required_stack_mm": 18.80, "max_excess_mm": 1.60},
        "xy_budget": {"max_area_ratio": 3.60, "max_non_cable_margin_mm": 18.50},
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
                        [S3_POCKET_X0 - 0.70, -10.0, S3_PCB_BOT_Z + 0.60],
                        [X_IN_MAX + 1.50, -10.0, S3_PCB_BOT_Z + 0.60],
                        [+10.50, S3_POCKET_Y1 + 1.25, S3_PCB_BOT_Z + 1.20],
                        [+35.00, S3_POCKET_Y1 + 1.25, S3_PCB_BOT_Z + 1.20],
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
        "recessed_jack_pockets": recessed_pockets,
        "section_z": WELL_FLOOR_Z + 0.50,
        "longitudinal_slice_x": JACK_CTR_X,
        "transverse_slice_y": round(-RGB_LED_XY[1], 3),
    }
    SPEC_JSON.write_text(json.dumps(spec_data, indent=2), encoding="utf-8")
    print(f"Saved Gate 4 spec JSON: {SPEC_JSON}")

    print(f"\n=== {REV} Z=0 BARE 24 AWG WIRE CUT LENGTHS (exact + 10 mm trim margin) ===")
    for net, w in wires.items():
        print(f"  {net:10s}: path = {w.length:6.1f} mm  -> cut {math.ceil(w.length + 10.0):3d} mm")


# ---------------------------------------------------------------------------
# Gate 5 DRC 42 Silkscreen Bench Map, Full X-Ray Overlay, Logical Schematic,
# 3.5x Macro & 2-Panel Flipped Z=0 BRep Blueprint (Shared silkscreen_svg.py)
# ---------------------------------------------------------------------------
def _canonical_net(raw_net: str) -> str:
    if raw_net in ("3V3_MIC", "J2_3V3", "J3_3V3", "J4_3V3"):
        return "3V3_MIC"
    if raw_net in ("SD_J1", "SD_J2"):
        return "I2S0_SD"
    if raw_net in ("SD_J3", "SD_J4"):
        return "I2S1_SD"
    return raw_net


def build_circuit_model() -> CircuitModel:
    """
    Single-Source-of-Truth electrical circuit model for Armory 4-Mic Hub (Rev v1.4).
    Feeds & validates CAD Z=0 traces, Bench Map key, X-Ray Beep Table, Logical Schematic,
    and the Inspector's collapsible Bench Checklist drawer (zero drift!).
    """
    connectors: list[ConnectorDef] = []
    for ji, j in enumerate(JACK_SPECS):
        jid = j["id"]
        sd_net = "I2S0_SD" if ji < 2 else "I2S1_SD"
        lr_net = "GND" if j["lr_mode"] == "GND" else f"{jid}_LR"
        connectors.append(
            ConnectorDef(
                ref=jid,
                label=f'{jid} · {j["station"]}',
                kind="rj45_t568b",
                pins={
                    1: ("SCK", f"{jid}_SCK"),
                    2: ("GND", "GND"),
                    3: ("WS",  f"{jid}_WS"),
                    4: ("GND", "GND"),
                    5: ("SD",  sd_net),
                    6: ("GND", "GND"),
                    7: ("VDD", "3V3_MIC"),
                    8: ("L/R", lr_net),
                },
                meta={"station": j["station"], "i2s": j["i2s"], "lr_mode": j["lr_mode"]},
            )
        )

    components: list[ComponentDef] = []
    mcu_pins: list[McuPinDef] = []
    for key, pnum, _ry, val, s3_lbl, z0_net, note in DIRECT_RES:
        cnet = _canonical_net(z0_net)
        gpio_lbl = s3_lbl.split()[1]
        mcu_net = "3V3_RAW" if key == "R_RC" else f"{cnet}_MCU"
        components.append(ComponentDef(key, "resistor", val, cnet, mcu_net, role=note, mount="direct"))
        mcu_pins.append(McuPinDef("J1", pnum, gpio_lbl, mcu_net, role=note))

    for key, pnum, _ry, val, s3_lbl, sig_name in PD_RES:
        gpio_lbl = s3_lbl.split()[1]
        components.append(
            ComponentDef(key, "resistor", val, "GND", sig_name, role=f"{sig_name} pulldown", optional=True, mount="direct")
        )
        mcu_pins.append(McuPinDef("J1", pnum, gpio_lbl, sig_name, role=f"{sig_name} RX Data"))

    mcu_pins.append(McuPinDef("J1", 22, "GND", "GND", role="Unified GND Return"))
    components.append(ComponentDef("R_PU2", "resistor", "10 kΩ", "J2_LR", "3V3_MIC", role="Upright at J2 & J4", mount="upright"))
    components.append(ComponentDef("R_PU4", "resistor", "10 kΩ", "J4_LR", "3V3_MIC", role="Upright at J2 & J4", mount="upright"))
    components.append(ComponentDef("C1", "cap_elec", "47 µF", "3V3_MIC", "GND", role="3.3V bulk filter", mount="cap_bay"))
    components.append(ComponentDef("C2", "cap_cer", "0.1 µF", "3V3_MIC", "GND", role="3.3V HF bypass (104)", mount="cap_bay"))

    # Derive clock beep checks directly from DIRECT_RES so pin changes propagate automatically!
    dir_by_net = {r[5]: r for r in DIRECT_RES}
    beep_checks: list[BeepCheckRow] = [
        BeepCheckRow("S3 P1 (3V3)",  "S3 P22 (GND)", "> 10 kΩ",  "ZERO power short!",      net="3V3_MIC", severity="critical"),
        BeepCheckRow("S3 P1 (3V3)",  "J1–J4 Pin 7",  "~10 Ω",    "R_RC + 3× Red hops",     net="3V3_MIC", severity="power"),
        BeepCheckRow("S3 P22 (GND)", "J1–J4 P2/4/6", "0 Ω beep", "Unified Z=0 GND bus",    net="GND",     severity="normal"),
        BeepCheckRow("S3 P22 (GND)", "J1 P8 & J3 P8","0 Ω beep", "Left-channel L/R=GND",   net="GND",     severity="normal"),
        BeepCheckRow("J2/J4 Pin 8",  "J2/J4 Pin 7",  "~10 kΩ",   "R_PU2 / R_PU4 pull-ups", net="J2_LR",   severity="pullup"),
    ]
    for j in JACK_SPECS:
        jid = j["id"]
        r_sck = dir_by_net[f"{jid}_SCK"]
        r_ws = dir_by_net[f"{jid}_WS"]
        g_sck = r_sck[4].split()[1]
        g_ws = r_ws[4].split()[1]
        beep_checks.append(
            BeepCheckRow(
                f"{jid} P1 / P3",
                f"S3 {g_sck} / {g_ws}",
                "~47 Ω",
                f"{r_sck[0]} (SCK) & {r_ws[0]} (WS)",
                net=f"{jid}_SCK",
                severity="clock",
            )
        )
    beep_checks.extend([
        BeepCheckRow("J1 & J2 Pin 5", f"S3 {PD_RES[0][4]}", "0 Ω beep", "I2S0_SD (100kΩ→GND)", net="I2S0_SD", severity="data"),
        BeepCheckRow("J3 & J4 Pin 5", f"S3 {PD_RES[1][4]}", "0 Ω beep", "I2S1_SD (100kΩ→GND)", net="I2S1_SD", severity="data"),
    ])

    assembly_steps = [
        ChecklistItem("step_1", "1. Dry Fit & Glue (Zero Wires)", "Beep 1 Honbay jack w/ crimped T568B cable: confirm Pin 1 = -Y inner, Pin 8 = +Y outer.", "X-Ray", "J1_SCK"),
        ChecklistItem("step_2", "1. Dry Fit & Glue (Zero Wires)", "Seat & hot-glue J1–J4 solid along +X latch wall & dividers (ZERO glue on -X open contact face!).", "Bench Map", ""),
        ChecklistItem("step_3", "2. Drop Discretes & Caps", "Drop R_RC (10 Ω), R1–R8 (47 Ω), R_PD0/1 (100 kΩ opt.), upright R_PU2/4 (10 kΩ), C1 (stripe→GND), C2 (104). Keep S3 right legs unclipped!", "Bench Map", "3V3_MIC"),
        ChecklistItem("step_4", "3. Underside Z=0 Bare 24 AWG", "Flip Base left↔right (keep antenna UP), press 19 bare 24 AWG traces into Z=0 grooves, stub SD1–4, 3V3_2–4 & GND_POST up.", "Flipped Z=0", "GND"),
        ChecklistItem("step_5", "3. Underside Z=0 Bare 24 AWG", "Solder RJ45 windows & moats (< 1 s, 330 °C), verify zero solder bridges, seal underside with Kapton/vinyl tape.", "Flipped Z=0", ""),
        ChecklistItem("step_6", "4. Seat S3 & Topside Landings", "Drop ESP32-S3 right-side up onto piers (USB-C flush at -Y), hot-glue top bare corners only.", "Bench Map", ""),
        ChecklistItem("step_7", "4. Seat S3 & Topside Landings", "Land 11 bare resistor right legs straight onto S3 J1 pins + bend bare GND_POST stub onto P22 GND.", "Macro", "GND"),
        ChecklistItem("step_8", "4. Seat S3 & Topside Landings", "Solder 3× Red 3.3V hops (R_RC→3V3_2→3V3_3→3V3_4) & 4× Blue SD hops (SD1→SD2→G5, SD3→SD4→G10).", "X-Ray", "I2S0_SD"),
        ChecklistItem("step_9", "5. Final Close & Mount", "Pass all Pre-Power Multimeter checks below before plugging USB! Snap Lid shut (open LED stalk over RGB) & mount to joist.", "Internal Mechanics", ""),
    ]

    return CircuitModel(
        project="Armory 4-Mic Hub",
        rev=REV,
        mcu_profile="ESP32-S3-N16R8",
        power_rails=["3V3_RAW", "3V3_MIC"],
        gnd_net="GND",
        connectors=connectors,
        components=components,
        mcu_pins=mcu_pins,
        extra_beep_checks=beep_checks,
        assembly_steps=assembly_steps,
    )


def render_drc42_svgs_and_pngs():
    """Generate Rev v1.4 Gate 5 SVGs + PNGs + single-source Checklist JSON (Bench Map, X-Ray, Schematic, Macro, 2-Panel BRep)."""
    import cairosvg
    from build123d import import_step

    traces, all_pins, windows, _ = build_z0_netlist()
    cm = build_circuit_model()
    cm.validate_circuit(cad_trace_nets=set(traces.keys()), canonicalize_fn=_canonical_net)
    cm.save_checklist_json(CHECKLIST_JSON)
    print(f"[PASS] Single-Source CircuitModel verified (0 GPIO hazards, 0 shorts, 100% CAD parity) -> {CHECKLIST_JSON.name}")
    base_solid = import_step(str(BASE_STEP))
    sec_z0 = section(base_solid, section_by=Plane.XY.offset(0.45))
    z0_segs = []
    if sec_z0:
        for edge in sec_z0.edges():
            pts = [edge.start_point(), edge.end_point()] if edge.geom_type == GeomType.LINE else edge.positions([k / 16.0 for k in range(17)])
            for p0, p1 in zip(pts[:-1], pts[1:]):
                z0_segs.append(((p0.X, p0.Y), (p1.X, p1.Y)))

    rev_slug = REV.replace(".", "_")
    net_palette = {
        "GND": "#1e293b",
        "3V3_MIC": "#dc2626", "J2_3V3": "#dc2626", "J3_3V3": "#dc2626", "J4_3V3": "#dc2626",
        "J1_SCK": "#ea580c", "J2_SCK": "#ea580c", "J3_SCK": "#ea580c", "J4_SCK": "#ea580c",
        "J1_WS": "#16a34a",  "J2_WS": "#16a34a",  "J3_WS": "#16a34a",  "J4_WS": "#16a34a",
        "SD_J1": "#2563eb",  "SD_J2": "#2563eb",  "I2S0_SD": "#2563eb",
        "SD_J3": "#0284c7",  "SD_J4": "#0284c7",  "I2S1_SD": "#0284c7",
        "J2_LR": "#9333ea",  "J4_LR": "#9333ea",
    }

    # =========================================================================
    # VIEW #1: Full Silkscreen Populated Base & Workbench Population Cheat Sheet
    # =========================================================================
    W1, H1 = 1600, 980
    sc = 8.6
    bx_off, by_off = 495.0, 515.0

    def bxy(x, y): return (bx_off + x * sc, by_off - y * sc)

    s1 = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W1} {H1}" width="{W1}" height="{H1}" style="background:#f8fafc;font-family:Segoe UI,Arial,sans-serif;">',
        svg_metal_defs(),
        '<rect width="100%" height="100%" fill="#f8fafc"/>',
        f'<text x="28" y="34" font-size="22" font-weight="800" fill="#0f172a">Armory 4-Mic Room Array Hub (Rev {REV}) — Silkscreen Populated Bench Map (View #1)</text>',
        '<text x="28" y="57" font-size="13" fill="#475569">Full Topside PCB Silkscreen · Every RefDes, Value, Polarity, Stub Hole &amp; ESP32-S3 Pin Labeled · Click any wire or resistor to highlight its net</text>',
        '<text x="495" y="106" text-anchor="middle" font-size="15.5" font-weight="800" fill="#0f172a">POPULATED BASE — TOPSIDE SILKSCREEN VIEW (+Y UP · ANTENNA &amp; CAP BAY AT TOP)</text>',
    ]

    # External Joist Mounting Ears
    for sgn, xw in ((-1, X_MIN), (+1, X_MAX)):
        ex0 = xw - EAR_OUT if sgn < 0 else xw
        p0 = bxy(ex0, +0.5 * EAR_Y_SPAN)
        s1.append(f'<rect x="{p0[0]:.1f}" y="{p0[1]:.1f}" width="{EAR_OUT*sc:.1f}" height="{EAR_Y_SPAN*sc:.1f}" rx="20" fill="#cbd5e1" stroke="#475569" stroke-width="1.8"/>')
        hc = bxy(xw + sgn * EAR_HOLE_X_OFF, 0.0)
        s1.append(f'<circle cx="{hc[0]:.1f}" cy="{hc[1]:.1f}" r="{0.5*EAR_SCREW_D*sc:.1f}" fill="#f8fafc" stroke="#334155" stroke-width="1.6"/>')
        s1.append(svg_halo_text(hc[0], hc[1] + 35, "#8 screw", "#475569", "#cbd5e1", 9.5, "middle", "700", 2.0))

    # Main Base Body & Cavity
    bp0 = bxy(X_MIN, Y_MAX)
    s1.append(f'<rect x="{bp0[0]:.1f}" y="{bp0[1]:.1f}" width="{(X_MAX-X_MIN)*sc:.1f}" height="{(Y_MAX-Y_MIN)*sc:.1f}" rx="{CORNER_R*sc:.1f}" fill="#cbd5e1" stroke="#1e293b" stroke-width="2.4"/>')
    ip0 = bxy(X_IN_MIN, Y_IN_MAX)
    s1.append(f'<rect x="{ip0[0]:.1f}" y="{ip0[1]:.1f}" width="{(X_IN_MAX-X_IN_MIN)*sc:.1f}" height="{(Y_IN_MAX-Y_IN_MIN)*sc:.1f}" fill="#e2e8f0" stroke="#64748b" stroke-width="1.2"/>')

    # Subtle GND Z=0 spine ghost line (X_GND_RIGHT = -0.20)
    g_top = bxy(X_GND_RIGHT, +35.0)
    g_bot = bxy(X_GND_RIGHT, -34.0)
    s1.append(f'<line x1="{g_top[0]:.1f}" y1="{g_top[1]:.1f}" x2="{g_bot[0]:.1f}" y2="{g_bot[1]:.1f}" stroke="#64748b" stroke-width="1.4" stroke-dasharray="4 4" opacity="0.58" data-net="GND"/>')

    # 4x Honbay RJ45 Jacks with orientation & L/R silkscreen
    for j in JACK_SPECS:
        jx0, jy1 = bxy(JACK_POCKET_X0 + 0.2, j["y"] + 0.5 * JACK_BODY_Y)
        s1.append(f'<rect x="{jx0:.1f}" y="{jy1:.1f}" width="{JACK_BODY_X*sc:.1f}" height="{JACK_BODY_Y*sc:.1f}" rx="3" fill="#1e293b" stroke="#020617" stroke-width="1.6"/>')
        mx0, my1 = bxy(JACK_POCKET_X0 + 2.2, j["y"] + 5.8)
        s1.append(f'<rect x="{mx0:.1f}" y="{my1:.1f}" width="{11.6*sc:.1f}" height="{11.6*sc:.1f}" fill="#0f172a" stroke="#475569" stroke-width="1"/>')
        lx0, ly1 = bxy(JACK_POCKET_X0 + 13.4, j["y"] + 3.0)
        s1.append(f'<rect x="{lx0:.1f}" y="{ly1:.1f}" width="{2.2*sc:.1f}" height="{6.0*sc:.1f}" fill="#334155"/>')
        for k in range(8):
            gp0 = bxy(JACK_POCKET_X0 + 2.5, j["y"] - 4.4 + k * 1.25)
            s1.append(f'<line x1="{gp0[0]:.1f}" y1="{gp0[1]:.1f}" x2="{gp0[0]+22:.1f}" y2="{gp0[1]:.1f}" stroke="#f59e0b" stroke-width="1.4" opacity="0.85"/>')
        lc = bxy(JACK_CTR_X + 1.4, j["y"])
        lr_col = "#38bdf8" if j["lr_mode"] == "GND" else "#c084fc"
        s1.append(f'<text x="{lc[0]:.1f}" y="{lc[1]-14:.1f}" text-anchor="middle" font-size="16" font-weight="800" fill="#f8fafc">{j["id"]} · {j["station"]}</text>')
        s1.append(f'<text x="{lc[0]:.1f}" y="{lc[1]+4:.1f}" text-anchor="middle" font-size="11" font-weight="700" fill="{lr_col}">{j["i2s"]} (L/R={j["lr_mode"]})</text>')
        s1.append(f'<text x="{lc[0]:.1f}" y="{lc[1]+21:.1f}" text-anchor="middle" font-size="9.5" font-weight="600" fill="#94a3b8">◄ open · latch ►</text>')

    # NO GLUE warning cleanly in left margin above ear
    s1.append('<rect x="20" y="218" width="118" height="46" rx="5" fill="#fef2f2" stroke="#dc2626" stroke-width="1.3"/>')
    s1.append('<text x="79" y="238" text-anchor="middle" font-size="11.5" font-weight="800" fill="#dc2626">NO GLUE on -X</text>')
    s1.append('<text x="79" y="254" text-anchor="middle" font-size="10.5" font-weight="600" fill="#991b1b">open contact faces</text>')
    s1.append('<line x1="138" y1="241" x2="178" y2="270" stroke="#dc2626" stroke-width="1.4" stroke-dasharray="3 2"/>')

    # Cap Bay: C1 (47 uF) + C2 (0.1 uF 104) with unmistakable silkscreen polarity
    c1p, c1n = bxy(*C1_POS), bxy(*C1_NEG)
    c1_cx = 0.5 * (c1p[0] + c1n[0])
    c1_r = 3.5 * sc
    s1.append(f'<circle cx="{c1_cx:.1f}" cy="{c1p[1]:.1f}" r="{c1_r:.1f}" fill="url(#cap-can)" stroke="#475569" stroke-width="1.6"/>')
    s1.append(f'<path d="M {c1_cx+11:.1f} {c1p[1]-25:.1f} A {c1_r:.1f} {c1_r:.1f} 0 0 1 {c1_cx+11:.1f} {c1p[1]+25:.1f}" fill="none" stroke="#e2e8f0" stroke-width="6.5"/>')
    s1.append(f'<text x="{c1_cx-4:.1f}" y="{c1p[1]-3:.1f}" text-anchor="middle" font-size="11.5" font-weight="800" fill="#f8fafc">C1</text>')
    s1.append(f'<text x="{c1_cx-4:.1f}" y="{c1p[1]+10:.1f}" text-anchor="middle" font-size="10.5" font-weight="700" fill="#cbd5e1">47µF</text>')
    s1.append(svg_solder_joint(*c1p, 3.6, net="3V3_MIC"))
    s1.append(svg_solder_joint(*c1n, 3.6, net="GND"))
    s1.append(svg_silk_pill(c1_cx - c1_r - 8, c1p[1], "+ 3.3V", "#15803d", "#dcfce7", "#16a34a", 10.5, 6.0, 17.0, "end", net="3V3_MIC"))
    s1.append(svg_silk_pill(c1_cx + c1_r + 8, c1p[1], "− GND (stripe)", "#b91c1c", "#fee2e2", "#dc2626", 10.5, 6.0, 17.0, "start", net="GND"))

    c2p, c2n = bxy(*C2_POS), bxy(*C2_NEG)
    c2_cx = 0.5 * (c2p[0] + c2n[0])
    s1.append(f'<rect x="{c2p[0]:.1f}" y="{c2p[1]-1.5:.1f}" width="{c2n[0]-c2p[0]:.1f}" height="3.0" fill="url(#metal-lead)" data-metal-lead="1"/>')
    s1.append(f'<ellipse cx="{c2_cx:.1f}" cy="{c2p[1]:.1f}" rx="{2.5*sc:.1f}" ry="{1.25*sc:.1f}" fill="url(#cer-yellow)" stroke="#854d0e" stroke-width="1.2"/>')
    s1.append(f'<text x="{c2_cx:.1f}" y="{c2p[1]+3.8:.1f}" text-anchor="middle" font-size="11" font-weight="800" fill="#422006">104</text>')
    s1.append(svg_solder_joint(*c2p, 3.2, net="3V3_MIC"))
    s1.append(svg_solder_joint(*c2n, 3.2, net="GND"))
    s1.append(svg_silk_pill(c2_cx + 2.5 * sc + 12, c2p[1], "C2 · 0.1µF (104)", "#854d0e", "#fef9c3", "#ca8a04", 10.0, 5.5, 16.0, "start"))

    # ESP32-S3-DevKitC-1 PCB + Full Left-Header Silkscreen
    sp0 = bxy(S3_PCB_X0, S3_PCB_Y1)
    s1.append(f'<rect x="{sp0[0]:.1f}" y="{sp0[1]:.1f}" width="{28.0*sc:.1f}" height="{56.87*sc:.1f}" rx="3" fill="#0f172a" stroke="#334155" stroke-width="1.8"/>')
    ap0 = bxy(S3_CTR_X - 8.8, S3_ANT_Y1)
    s1.append(f'<rect x="{ap0[0]:.1f}" y="{ap0[1]:.1f}" width="{17.6*sc:.1f}" height="{6.14*sc:.1f}" fill="#1e293b" stroke="#475569" stroke-width="1.2"/>')
    s1.append(f'<text x="{bxy(S3_CTR_X, S3_PCB_Y1 + 3.1)[0]:.1f}" y="{bxy(S3_CTR_X, S3_PCB_Y1 + 3.1)[1]+4:.1f}" text-anchor="middle" font-size="10" font-weight="700" fill="#94a3b8">PCB ANTENNA</text>')

    sh0 = bxy(S3_CTR_X - 8.32, S3_PCB_Y1 - 0.8)
    s1.append(f'<rect x="{sh0[0]:.1f}" y="{sh0[1]:.1f}" width="{16.64*sc:.1f}" height="{19.26*sc:.1f}" rx="2" fill="url(#shield-steel)" stroke="#475569" stroke-width="1.2"/>')
    shc = bxy(S3_CTR_X + 1.4, S3_PCB_Y1 - 10.2)
    s1.append(f'<text x="{shc[0]:.1f}" y="{shc[1]-4:.1f}" text-anchor="middle" font-size="13.5" font-weight="800" fill="#0f172a">ESP32-S3</text>')
    s1.append(f'<text x="{shc[0]:.1f}" y="{shc[1]+13:.1f}" text-anchor="middle" font-size="11.5" font-weight="700" fill="#1e293b">WROOM-1 N16R8</text>')

    for b_lbl, by_off_mm in (("RST", -23.5), ("BOOT", -29.0)):
        bc = bxy(S3_CTR_X + 4.8, S3_PCB_Y1 + by_off_mm)
        s1.append(f'<rect x="{bc[0]-11:.1f}" y="{bc[1]-9:.1f}" width="22" height="18" rx="2" fill="#94a3b8" stroke="#334155" stroke-width="1"/>')
        s1.append(f'<circle cx="{bc[0]:.1f}" cy="{bc[1]:.1f}" r="5.5" fill="#1e293b"/>')
        s1.append(f'<text x="{bc[0]+15:.1f}" y="{bc[1]+4:.1f}" font-size="10.5" font-weight="700" fill="#cbd5e1">{b_lbl}</text>')
    rlc = bxy(*RGB_LED_XY)
    s1.append(f'<rect x="{rlc[0]-10:.1f}" y="{rlc[1]-10:.1f}" width="20" height="20" rx="2" fill="#f8fafc" stroke="#64748b" stroke-width="1.2"/>')
    s1.append(f'<circle cx="{rlc[0]:.1f}" cy="{rlc[1]:.1f}" r="5.5" fill="#38bdf8" stroke="#0284c7" stroke-width="1"/>')
    s1.append(f'<text x="{rlc[0]+14:.1f}" y="{rlc[1]+4:.1f}" font-size="9.5" font-weight="700" fill="#7dd3fc">RGB</text>')
    for ulbl, ux in (("USB", USB_L_X), ("COM", USB_R_X)):
        uc0 = bxy(ux - 4.45, S3_PCB_Y0 + 7.2)
        s1.append(f'<rect x="{uc0[0]:.1f}" y="{uc0[1]:.1f}" width="{8.89*sc:.1f}" height="{8.2*sc:.1f}" rx="2" fill="url(#shield-steel)" stroke="#334155" stroke-width="1.3"/>')
        ucc = bxy(ux, S3_PCB_Y0 + 2.8)
        s1.append(f'<text x="{ucc[0]:.1f}" y="{ucc[1]+1:.1f}" text-anchor="middle" font-size="13" font-weight="800" fill="#0f172a">{ulbl}</text>')

    active_j1 = {
        1:  ("P1 3V3",  "#fbbf24", "3V3_MIC"),
        4:  ("P4 G4",   "#f8fafc", "J1_WS"),
        5:  ("P5 G5",   "#38bdf8", "I2S0_SD"),
        6:  ("P6 G6",   "#f8fafc", "J1_SCK"),
        8:  ("P8 G15",  "#f8fafc", "J2_WS"),
        10: ("P10 G17", "#f8fafc", "J2_SCK"),
        12: ("P12 G8",  "#f8fafc", "J3_WS"),
        15: ("P15 G9",  "#f8fafc", "J3_SCK"),
        16: ("P16 G10", "#38bdf8", "I2S1_SD"),
        17: ("P17 G11", "#f8fafc", "J4_WS"),
        19: ("P19 G13", "#f8fafc", "J4_SCK"),
        22: ("P22 GND", "#e2e8f0", "GND"),
    }
    for idx in range(22):
        pnum = idx + 1
        py = S3_PIN1_Y - idx * 2.54
        pp_l = bxy(S3_J1_X, py)
        pp_r = bxy(S3_J3_X, py)
        if pnum in active_j1:
            lbl, col, pnet = active_j1[pnum]
            s1.append(f'<g data-silkscreen="1" data-net="{pnet}">')
            s1.append(f'<circle cx="{pp_l[0]:.1f}" cy="{pp_l[1]:.1f}" r="4.6" fill="#fef08a" stroke="{col}" stroke-width="1.4"/>')
            if pnum <= 8 or pnum == 22:
                s1.append(
                    f'<rect x="{pp_l[0]+6.5:.1f}" y="{pp_l[1]-7.0:.1f}" width="{len(lbl)*6.1+6:.1f}" height="14.0" rx="2.5" fill="#0f172a" fill-opacity="0.94"/>'
                    f'<text x="{pp_l[0]+9.5:.1f}" y="{pp_l[1]+3.5:.1f}" font-family="Consolas,Segoe UI,monospace" font-size="10.0" font-weight="800" fill="{col}">{lbl}</text>'
                )
            else:
                s1.append(
                    f'<text x="{pp_l[0]+8.5:.1f}" y="{pp_l[1]+3.5:.1f}" font-family="Consolas,Segoe UI,monospace" font-size="10.5" font-weight="800" fill="{col}">{lbl}</text>'
                )
            s1.append("</g>")
        else:
            s1.append(f'<circle cx="{pp_l[0]:.1f}" cy="{pp_l[1]:.1f}" r="3.1" fill="#92400e" stroke="#451a03" stroke-width="0.6" opacity="0.7"/>')
            s1.append(
                f'<text x="{pp_l[0]+7.5:.1f}" y="{pp_l[1]+3.0:.1f}" font-family="Consolas,Segoe UI,monospace" font-size="8.5" font-weight="600" fill="#64748b">{pnum}</text>'
            )
        s1.append(f'<circle cx="{pp_r[0]:.1f}" cy="{pp_r[1]:.1f}" r="3.1" fill="#d4af37" stroke="#78350f" stroke-width="0.6" opacity="0.75"/>')

    # Insulated S3 rest wall strip (X = +7.20 .. +8.60)
    rw0 = bxy(S3_POCKET_X0 - 1.40, S3_POCKET_Y1)
    s1.append(f'<rect x="{rw0[0]:.1f}" y="{rw0[1]:.1f}" width="{1.40*sc:.1f}" height="{(S3_POCKET_Y1-S3_PCB_Y0)*sc:.1f}" fill="#94a3b8" stroke="#475569" stroke-width="0.8"/>')

    # 7 Topside Silicone Hops (tagged with canonical data-net!)
    p_rrc = bxy(X_DIRECT_L, DIRECT_MAP["R_RC"][2])
    p_v2  = bxy(X_AUX, AUX_MAP["V3V3_2"][1])
    p_v3  = bxy(X_AUX, AUX_MAP["V3V3_3"][1])
    p_v4  = bxy(X_AUX, AUX_MAP["V3V3_4"][1])
    s1.append(svg_silicone_wire([p_rrc, (bxy(-12.2, 0)[0], p_rrc[1]), (bxy(-12.2, 0)[0], p_v2[1]), p_v2], "#dc2626", 3.0, net="3V3_MIC"))
    s1.append(svg_silicone_wire([p_v2, (bxy(-13.8, 0)[0], p_v2[1]+10), (bxy(-13.8, 0)[0], p_v3[1]-10), p_v3], "#dc2626", 3.0, net="3V3_MIC"))
    s1.append(svg_silicone_wire([p_v3, (bxy(-13.8, 0)[0], p_v3[1]+10), (bxy(-13.8, 0)[0], p_v4[1]-10), p_v4], "#dc2626", 3.0, net="3V3_MIC"))

    p_sd1 = bxy(X_AUX, AUX_MAP["SD_J1"][1])
    p_sd2 = bxy(X_AUX, AUX_MAP["SD_J2"][1])
    p_g5  = bxy(S3_J1_X, s3_j1_y(5))
    s1.append(svg_silicone_wire([p_sd1, (bxy(-12.6, 0)[0], p_sd1[1]), (bxy(-12.6, 0)[0], p_sd2[1]), p_sd2], "#2563eb", 2.9, net="I2S0_SD"))
    s1.append(svg_silicone_wire([p_sd2, (bxy(-10.8, 0)[0], p_sd2[1]), (bxy(-10.8, 0)[0], p_g5[1]), p_g5], "#2563eb", 2.9, net="I2S0_SD"))

    p_sd3 = bxy(X_AUX, AUX_MAP["SD_J3"][1])
    p_sd4 = bxy(X_AUX, AUX_MAP["SD_J4"][1])
    p_g10 = bxy(S3_J1_X, s3_j1_y(16))
    s1.append(svg_silicone_wire([p_sd3, (bxy(-12.6, 0)[0], p_sd3[1]), (bxy(-12.6, 0)[0], p_sd4[1]), p_sd4], "#0284c7", 2.9, net="I2S1_SD"))
    s1.append(svg_silicone_wire([p_sd4, (bxy(-10.8, 0)[0], p_sd4[1]), (bxy(-10.8, 0)[0], p_g10[1]), p_g10], "#0284c7", 2.9, net="I2S1_SD"))

    # 9 Direct-to-S3 Series Resistors (R_RC, R1..R8) + Color-Coded Silkscreen Badges
    for key, pnum, ry, val, s3_lbl, z0_net, _ in DIRECT_RES:
        cnet = _canonical_net(z0_net)
        pl = bxy(X_DIRECT_L, ry)
        pb = bxy(-4.15, ry)
        ps = bxy(S3_J1_X, ry)
        s1.append(svg_direct_resistor(pl[0], pb[0], ps[0], pl[1], val, sc * 0.88, net=cnet))
        val_short = val.replace(" ", "")
        if key == "R_RC":
            s1.append(svg_silk_pill(pb[0], pl[1] - 18.5, f"{key} · {val_short}", "#92400e", "#fef3c7", "#d97706", 10.0, 5.0, 15.0, net=cnet))
        else:
            s1.append(svg_silk_pill(pb[0], pl[1] - 18.0, f"{key} · {val_short}", "#1e3a8a", "#ffffff", "#2563eb", 9.8, 4.5, 14.2, net=cnet))

    # 2 Direct-to-S3 100 kOhm Pulldowns (R_PD0, R_PD1)
    for key, pnum, ry, val, s3_lbl, sig_name in PD_RES:
        pl = bxy(X_GND_RIGHT, ry)
        pb = bxy(+3.75, ry)
        ps = bxy(S3_J1_X, ry)
        s1.append(svg_direct_resistor(pl[0], pb[0], ps[0], pl[1], val, sc * 0.84, net=sig_name))
        s1.append(svg_halo_text(pb[0], pl[1] - 11.2, f"{key} 100kΩ", "#0f766e", "#f8fafc", 9.4, "middle", "800", 3.4, net=sig_name))

    # Bare GND stub-up (GND_POST -> S3 Pin 22 GND)
    gp = bxy(*GND_POST_XY)
    p22 = bxy(S3_J1_X, s3_j1_y(22))
    s1.append('<g data-layer="top" data-net="GND">')
    s1.append(f'<path d="M {gp[0]:.1f},{gp[1]:.1f} L {gp[0]+22:.1f},{p22[1]:.1f} L {p22[0]:.1f},{p22[1]:.1f}" fill="none" stroke="#475569" stroke-width="3.4" stroke-linecap="round" stroke-linejoin="round" data-metal-lead="1"/>')
    s1.append(f'<path d="M {gp[0]:.1f},{gp[1]:.1f} L {gp[0]+22:.1f},{p22[1]:.1f} L {p22[0]:.1f},{p22[1]:.1f}" fill="none" stroke="#f8fafc" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/>')
    s1.append(svg_solder_joint(*gp, 3.6, net="GND"))
    s1.append(svg_solder_joint(*p22, 3.6, net="GND"))
    s1.append("</g>")
    s1.append(svg_silk_pill(gp[0] - 8, gp[1] + 2, "GND STUB → P22", "#0f172a", "#f1f5f9", "#334155", 9.8, 5.5, 15.5, "end", net="GND"))

    # Left Aux Column: 2 Upright 10 kOhm L/R pull-ups (R_PU2, R_PU4) + 7 stub-up pads
    for r_name, r_top, r_bot, lr_net in (("R_PU2 10kΩ", "R_PU2_T", "V3V3_2", "J2_LR"), ("R_PU4 10kΩ", "R_PU4_T", "V3V3_4", "J4_LR")):
        pt = bxy(X_AUX, AUX_MAP[r_top][1])
        pb = bxy(X_AUX, AUX_MAP[r_bot][1])
        mid_y = 0.5 * (pt[1] + pb[1])
        s1.append(f'<g data-layer="top" data-net="{lr_net}">')
        s1.append(f'<line x1="{pt[0]:.1f}" y1="{pt[1]:.1f}" x2="{pb[0]:.1f}" y2="{pb[1]:.1f}" stroke="url(#metal-lead)" stroke-width="2.8" data-metal-lead="1"/>')
        s1.append(f'<circle cx="{pt[0]:.1f}" cy="{mid_y:.1f}" r="{1.35*sc:.1f}" fill="url(#res-blue)" stroke="#1e3a8a" stroke-width="1.3"/>')
        s1.append(svg_solder_joint(*pt, 3.2, net=lr_net))
        s1.append(svg_solder_joint(*pb, 3.2, net="3V3_MIC"))
        s1.append("</g>")
        s1.append(svg_silk_pill(pt[0] + 15.0, mid_y - 3.0, r_name, "#6b21a8", "#f3e8ff", "#9333ea", 9.4, 4.2, 14.0, "start", net=lr_net))

    aux_silk = {
        "SD_J1":  ("SD1",   "#1d4ed8", 11.0,  3.5, "I2S0_SD"),
        "V3V3_2": ("3V3_2", "#b91c1c", 11.0,  5.5, "3V3_MIC"),
        "SD_J2":  ("SD2",   "#1d4ed8", 11.0,  3.5, "I2S0_SD"),
        "V3V3_3": ("3V3_3", "#b91c1c", 11.0,  3.5, "3V3_MIC"),
        "SD_J3":  ("SD3",   "#0369a1", 11.0,  3.5, "I2S1_SD"),
        "V3V3_4": ("3V3_4", "#b91c1c", 11.0,  5.5, "3V3_MIC"),
        "SD_J4":  ("SD4",   "#0369a1", 11.0,  3.5, "I2S1_SD"),
    }
    for key, ry, net, kind, _ in AUX_PINS:
        if key in aux_silk:
            ap = bxy(X_AUX, ry)
            lbl, col, dx, dy, cnet = aux_silk[key]
            s1.append(f'<circle cx="{ap[0]:.1f}" cy="{ap[1]:.1f}" r="4.8" fill="#fef3c7" stroke="#b45309" stroke-width="1.2" data-net="{cnet}"/>')
            s1.append(svg_solder_joint(*ap, 3.1, net=cnet))
            s1.append(svg_halo_text(ap[0] + dx, ap[1] + dy, lbl, col, "#e2e8f0", 9.6, "start", "800", 3.2, net=cnet))

    for pt, cnet in (
        (p_rrc, "3V3_MIC"), (p_v2, "3V3_MIC"), (p_v3, "3V3_MIC"), (p_v4, "3V3_MIC"),
        (p_sd1, "I2S0_SD"), (p_sd2, "I2S0_SD"), (p_g5, "I2S0_SD"),
        (p_sd3, "I2S1_SD"), (p_sd4, "I2S1_SD"), (p_g10, "I2S1_SD"),
    ):
        s1.append(svg_solder_joint(*pt, 3.2, net=cnet))

    # Bottom note under Base
    s1.append('<rect x="148" y="882" width="694" height="74" rx="7" fill="#ffffff" stroke="#cbd5e1" stroke-width="1.4"/>')
    s1.append('<text x="164" y="904" font-size="12" font-weight="800" fill="#0f172a">POPULATION ORDER (100% ZERO-GUESSWORK)</text>')
    s1.append('<text x="164" y="924" font-size="11.2" fill="#334155">1. Glue J1–J4 (no glue on -X face) · 2. Drop R_RC, R1–R8, R_PD0/1, upright R_PU2/4, C1/C2 (keep right legs long!)</text>')
    s1.append('<text x="164" y="944" font-size="11.2" fill="#334155">3. Flip → press &amp; solder Z=0 wire (View #5) + tape · 4. Drop S3 → solder 11 bare legs + GND stub + 7 silicone hops</text>')

    # RIGHT SIDE: BENCH POPULATION CHEAT SHEET (Cards 1-4)
    RX0, RW = 992, 582

    s1.append(f'<rect x="{RX0}" y="88" width="{RW}" height="248" rx="8" fill="#ffffff" stroke="#cbd5e1" stroke-width="1.5"/>')
    s1.append(f'<text x="{RX0+16}" y="114" font-size="14" font-weight="800" fill="#0f172a">1. COMPONENT &amp; 5-BAND RESISTOR KEY (ALLECIN ±1% Blue)</text>')
    val_style = {
        "10 Ω":   ("1× R_RC (10 Ω)",      "P1 (3V3) RC filter", "#fef3c7", "#d97706"),
        "47 Ω":   ("8× R1–R8 (47 Ω)",     "J1–J4 SCK / WS legs","#eff6ff", "#2563eb"),
        "10 kΩ":  ("2× R_PU2/4 (10 kΩ)",  "Upright at J2 & J4", "#f3e8ff", "#9333ea"),
        "100 kΩ": ("2× R_PD0/1 (100 kΩ)", "GND → P5 & P16",     "#ccfbf1", "#0f766e"),
    }
    res_groups = cm.derive_resistor_summary()
    for i, grp in enumerate(res_groups):
        val = grp["value"]
        qty_ref, role_txt, bg, bdr = val_style.get(
            val, (f'{len(grp["refs"])}× {",".join(grp["refs"][:3])} ({val})', ", ".join(grp["roles"][:2]), "#f8fafc", "#64748b")
        )
        bands_txt = grp["bands_text"]
        ry = 144 + i * 36
        s1.append(f'<rect x="{RX0+14}" y="{ry-14}" width="{RW-28}" height="30" rx="5" fill="{bg}" stroke="{bdr}" stroke-width="0.9"/>')
        s1.append(svg_mini_resistor_swatch(RX0 + 22, ry + 1, val, 42.0, 13.0))
        s1.append(f'<text x="{RX0+86}" y="{ry+5}" font-size="11.8" font-weight="800" fill="#0f172a">{html.escape(qty_ref)}</text>')
        s1.append(f'<text x="{RX0+246}" y="{ry+5}" font-family="Consolas,monospace" font-size="10.8" font-weight="700" fill="#334155">{html.escape(bands_txt)}</text>')
        s1.append(f'<text x="{RX0+434}" y="{ry+5}" font-size="10.8" font-weight="600" fill="#475569">{html.escape(role_txt)}</text>')
    s1.append(f'<text x="{RX0+18}" y="295" font-size="11.5" font-weight="700" fill="#0f172a">• C1 (47 µF Electrolytic): <tspan fill="#15803d">Long leg (+) LEFT → 3.3V</tspan> · <tspan fill="#b91c1c">White stripe (−) RIGHT → GND</tspan></text>')
    s1.append(f'<text x="{RX0+18}" y="317" font-size="11.5" font-weight="700" fill="#0f172a">• C2 (0.1 µF Ceramic): Yellow disc stamped <tspan fill="#a16207">104</tspan> (either way, spans 3.3V ↔ GND)</text>')

    s1.append(f'<rect x="{RX0}" y="350" width="{RW}" height="248" rx="8" fill="#ffffff" stroke="#cbd5e1" stroke-width="1.5"/>')
    s1.append(f'<text x="{RX0+16}" y="376" font-size="14" font-weight="800" fill="#0f172a">2. ESP32-S3 LEFT HEADER (J1) LANDING LIST (Top → Bottom)</text>')
    pin_rows = [
        ("P1",  "3V3", "R_RC (10Ω)",          "3.3V rail",     "#fef3c7"),
        ("P4",  "G4",  "R2 (47Ω)",            "J1 Smith WS",   "#f8fafc"),
        ("P5",  "G5",  "R_PD0 + Blue SD2",    "I2S0_SD (J1+2)","#e0f2fe"),
        ("P6",  "G6",  "R1 (47Ω)",            "J1 Smith SCK",  "#f8fafc"),
        ("P8",  "G15", "R4 (47Ω)",            "J2 Rack WS",    "#f8fafc"),
        ("P10", "G17", "R3 (47Ω)",            "J2 Rack SCK",   "#f8fafc"),
        ("P12", "G8",  "R6 (47Ω)",            "J3 Legs WS",    "#f8fafc"),
        ("P15", "G9",  "R5 (47Ω)",            "J3 Legs SCK",   "#f8fafc"),
        ("P16", "G10", "R_PD1 + Blue SD4",    "I2S1_SD (J3+4)","#e0f2fe"),
        ("P17", "G11", "R8 (47Ω)",            "J4 Fly WS",     "#f8fafc"),
        ("P19", "G13", "R7 (47Ω)",            "J4 Fly SCK",    "#f8fafc"),
        ("P22", "GND", "Bare GND_POST stub",  "Unified GND",   "#f1f5f9"),
    ]
    for idx, (pstr, gpio, comp, sig, bg) in enumerate(pin_rows):
        col_i = idx // 6
        row_i = idx % 6
        cx0 = RX0 + 14 + col_i * 281
        cy0 = 390 + row_i * 32
        s1.append(f'<rect x="{cx0}" y="{cy0}" width="273" height="27" rx="4" fill="{bg}" stroke="#e2e8f0" stroke-width="0.9"/>')
        s1.append(f'<text x="{cx0+8}" y="{cy0+17.5}" font-family="Consolas,monospace" font-size="11.5" font-weight="800" fill="#0f172a">{pstr:<3} {gpio:<3}</text>')
        s1.append(f'<text x="{cx0+76}" y="{cy0+17.5}" font-size="10.8" font-weight="700" fill="#1e3a8a">{comp}</text>')
        s1.append(f'<text x="{cx0+266}" y="{cy0+17.5}" text-anchor="end" font-size="9.8" fill="#64748b">{sig}</text>')

    s1.append(f'<rect x="{RX0}" y="612" width="{RW}" height="148" rx="8" fill="#ffffff" stroke="#cbd5e1" stroke-width="1.5"/>')
    s1.append(f'<text x="{RX0+16}" y="638" font-size="14" font-weight="800" fill="#0f172a">3. ONLY 7 TOPSIDE 24 AWG SILICONE HOPS</text>')
    s1.append(f'<line x1="{RX0+18}" y1="660" x2="{RX0+52}" y2="660" stroke="#dc2626" stroke-width="4.5" stroke-linecap="round"/>')
    s1.append(f'<text x="{RX0+62}" y="664" font-size="11.8" font-weight="700" fill="#991b1b">3× Red (3.3V): <tspan font-weight="600" fill="#334155">R_RC_L→3V3_2 (20mm) · 3V3_2→3V3_3 (28mm) · 3V3_3→3V3_4 (24mm)</tspan></text>')
    s1.append(f'<line x1="{RX0+18}" y1="690" x2="{RX0+52}" y2="690" stroke="#2563eb" stroke-width="4.5" stroke-linecap="round"/>')
    s1.append(f'<text x="{RX0+62}" y="694" font-size="11.8" font-weight="700" fill="#1d4ed8">2× Blue (I2S0_SD): <tspan font-weight="600" fill="#334155">SD1 → SD2 (26mm) · SD2 → S3 P5 G5 (36mm, shares pad w/ R_PD0)</tspan></text>')
    s1.append(f'<line x1="{RX0+18}" y1="720" x2="{RX0+52}" y2="720" stroke="#0284c7" stroke-width="4.5" stroke-linecap="round"/>')
    s1.append(f'<text x="{RX0+62}" y="724" font-size="11.8" font-weight="700" fill="#0369a1">2× Blue (I2S1_SD): <tspan font-weight="600" fill="#334155">SD3 → SD4 (24mm) · SD4 → S3 P16 G10 (36mm, shares pad w/ R_PD1)</tspan></text>')
    s1.append(f'<text x="{RX0+18}" y="748" font-size="10.8" font-weight="600" fill="#64748b">Tip: Strip 4 mm on each end; optional 8 mm stripped silicone sleeves slide onto bare 47Ω right legs.</text>')

    s1.append(f'<rect x="{RX0}" y="774" width="{RW}" height="182" rx="8" fill="#ffffff" stroke="#cbd5e1" stroke-width="1.5"/>')
    s1.append(f'<text x="{RX0+16}" y="799" font-size="13.5" font-weight="800" fill="#0f172a">4. TOP LID ORIENTATION &amp; PRE-POWER CHECKS</text>')
    sc_l = 1.65
    lx_off, ly_off = RX0 + 88.0, 882.0
    def lxy(x, y): return (lx_off + x * sc_l, ly_off - y * sc_l)
    lp0 = lxy(X_MIN, Y_MAX)
    s1.append(f'<rect x="{lp0[0]:.1f}" y="{lp0[1]:.1f}" width="{(X_MAX-X_MIN)*sc_l:.1f}" height="{(Y_MAX-Y_MIN)*sc_l:.1f}" rx="{CORNER_R*sc_l:.1f}" fill="#334155" stroke="#0f172a" stroke-width="1.6"/>')
    for j in JACK_SPECS:
        cp0 = lxy(LID_CUT_CTR_X - 0.5 * LID_CUT_X_W, j["y"] + 0.5 * LID_CUT_Y_W)
        s1.append(f'<rect x="{cp0[0]:.1f}" y="{cp0[1]:.1f}" width="{LID_CUT_X_W*sc_l:.1f}" height="{LID_CUT_Y_W*sc_l:.1f}" rx="1.5" fill="#f8fafc" stroke="#94a3b8" stroke-width="1"/>')
        lbl_p = lxy(-13.5, j["y"])
        s1.append(f'<text x="{lbl_p[0]:.1f}" y="{lbl_p[1]+3:.1f}" text-anchor="middle" font-size="8.5" font-weight="800" fill="#e2e8f0">{j["id"]}</text>')
    lled = lxy(*RGB_LED_XY)
    s1.append(f'<circle cx="{lled[0]:.1f}" cy="{lled[1]:.1f}" r="3.4" fill="#38bdf8" stroke="#f8fafc" stroke-width="1"/>')
    lt = lxy(+11.0, +33.0)
    s1.append(f'<text x="{lt[0]:.1f}" y="{lt[1]+3:.1f}" text-anchor="middle" font-size="7.5" font-weight="800" fill="#cbd5e1">4-MIC {LID_REV}</text>')
    for ul, ux in (("USB", USB_L_X), ("COM", USB_R_X)):
        up = lxy(ux, -33.0)
        s1.append(f'<text x="{up[0]:.1f}" y="{up[1]+3:.1f}" text-anchor="middle" font-size="8.0" font-weight="800" fill="#cbd5e1">{ul}</text>')

    chk_x = RX0 + 174
    s1.append(f'<text x="{chk_x}" y="828" font-size="11.5" font-weight="700" fill="#0f172a">• Multimeter 3.3V ↔ GND before USB: <tspan fill="#15803d">expect &gt;10 kΩ (zero short)</tspan></text>')
    s1.append(f'<text x="{chk_x}" y="852" font-size="11.5" font-weight="700" fill="#0f172a">• J1–J4 Pin 1 beep: <tspan font-weight="600" fill="#334155">Pin 1 (Org/W) = -Y inner, Pin 8 (Brn) = +Y outer</tspan></text>')
    s1.append(f'<text x="{chk_x}" y="876" font-size="11.5" font-weight="700" fill="#0f172a">• Underside Z=0 soldering: <tspan font-weight="600" fill="#334155">330 °C, &lt;1 s dwell; seal w/ Kapton tape</tspan></text>')
    s1.append(f'<text x="{chk_x}" y="900" font-size="11.5" font-weight="700" fill="#0f172a">• USB ports at bottom (-Y): <tspan font-weight="600" fill="#334155">Native USB (left) = audio · COM (right) = logs</tspan></text>')
    s1.append(f'<text x="{chk_x}" y="924" font-size="11.5" font-weight="700" fill="#0f172a">• View #2 (X-Ray) + View #3 (Schematic): <tspan font-weight="600" fill="#2563eb">full Top+Bottom &amp; logical views</tspan></text>')
    s1.append(f'<text x="{chk_x}" y="945" font-size="10.8" font-weight="600" fill="#475569">→ Switch to View #5 when flipping the Base upside-down to press Z=0 wire</text>')
    s1.append("</svg>")

    pop_svg = ARTIFACT_DIR / f"armory_4mic_hub_{rev_slug}_populated_bench.svg"
    pop_png = ARTIFACT_DIR / f"armory_4mic_hub_{rev_slug}_populated_bench.png"
    pop_svg.write_text("\n".join(s1), encoding="utf-8")
    cairosvg.svg2png(url=str(pop_svg), write_to=str(pop_png), output_width=1600)
    print(f"Saved View #1: {pop_svg.name} + .png")

    # =========================================================================
    # VIEW #2 (NEW): Full X-Ray Wiring Layout (Top Solid + Bottom Z=0 Dashed, +Y UP)
    # =========================================================================
    sx = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W1} {H1}" width="{W1}" height="{H1}" style="background:#ffffff;font-family:Segoe UI,Arial,sans-serif;">',
        svg_metal_defs(),
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        f'<text x="28" y="34" font-size="22" font-weight="800" fill="#0f172a">Armory 4-Mic Room Array Hub (Rev {REV}) — Full X-Ray Wiring Layout (Top Solid + Bottom Z=0 Dashed)</text>',
        '<text x="28" y="57" font-size="13" fill="#475569">Aligned Top-Down X-Ray (+Y UP, NOT Flipped) · Use Layers toggle above to isolate Top / Bottom · Click any wire, dashed trace, or pin to highlight its full net</text>',
        '<text x="495" y="102" text-anchor="middle" font-size="15" font-weight="800" fill="#0f172a">X-RAY THROUGH-BOARD VIEW — SOLID = TOPSIDE · DASHED = UNDERSIDE Z=0 BARE 24 AWG TRACES</text>',
    ]

    # Subtle board shell & translucent interior so dashed Z=0 traces read razor-clear
    for sgn, xw in ((-1, X_MIN), (+1, X_MAX)):
        ex0 = xw - EAR_OUT if sgn < 0 else xw
        p0 = bxy(ex0, +0.5 * EAR_Y_SPAN)
        sx.append(f'<rect x="{p0[0]:.1f}" y="{p0[1]:.1f}" width="{EAR_OUT*sc:.1f}" height="{EAR_Y_SPAN*sc:.1f}" rx="20" fill="#f1f5f9" stroke="#94a3b8" stroke-width="1.4"/>')
        hc = bxy(xw + sgn * EAR_HOLE_X_OFF, 0.0)
        sx.append(f'<circle cx="{hc[0]:.1f}" cy="{hc[1]:.1f}" r="{0.5*EAR_SCREW_D*sc:.1f}" fill="#ffffff" stroke="#64748b" stroke-width="1.2"/>')

    sx.append(f'<rect x="{bp0[0]:.1f}" y="{bp0[1]:.1f}" width="{(X_MAX-X_MIN)*sc:.1f}" height="{(Y_MAX-Y_MIN)*sc:.1f}" rx="{CORNER_R*sc:.1f}" fill="#e2e8f0" stroke="#1e293b" stroke-width="2.2"/>')
    sx.append(f'<rect x="{ip0[0]:.1f}" y="{ip0[1]:.1f}" width="{(X_IN_MAX-X_IN_MIN)*sc:.1f}" height="{(Y_IN_MAX-Y_IN_MIN)*sc:.1f}" fill="#f8fafc" stroke="#94a3b8" stroke-width="1.1"/>')

    # Translucent RJ45 ghost footprints + underside solder windows + peg holes
    for j_idx, j in enumerate(JACK_SPECS):
        jx0, jy1 = bxy(JACK_POCKET_X0 + 0.2, j["y"] + 0.5 * JACK_BODY_Y)
        sx.append(f'<rect x="{jx0:.1f}" y="{jy1:.1f}" width="{JACK_BODY_X*sc:.1f}" height="{JACK_BODY_Y*sc:.1f}" rx="3" fill="#1e293b" fill-opacity="0.10" stroke="#334155" stroke-width="1.5"/>')
        w = windows[j_idx]
        wp = bxy(w["x0"], w["y1"])
        sx.append(f'<rect x="{wp[0]:.1f}" y="{wp[1]:.1f}" width="{(w["x1"]-w["x0"])*sc:.1f}" height="{(w["y1"]-w["y0"])*sc:.1f}" fill="#fef9c3" fill-opacity="0.58" stroke="#ca8a04" stroke-width="1.2" stroke-dasharray="3 2"/>')
        for sgn in (-1.0, +1.0):
            pg = bxy(X_PEG, j["y"] + sgn * PEG_HALF_SPAN)
            sx.append(f'<circle cx="{pg[0]:.1f}" cy="{pg[1]:.1f}" r="{0.5*PEG_BORE_D*sc:.1f}" fill="#ffffff" fill-opacity="0.7" stroke="#94a3b8" stroke-width="1.1" stroke-dasharray="3 2"/>')
        # Place J1..J4 ghost label cleanly in the empty top-right corner of each RJ45 footprint (zero traces, zero pegs!)
        lc = bxy(JACK_POCKET_X1 - 2.6, j["y"] + 5.7)
        sx.append(svg_silk_pill(lc[0], lc[1], f'{j["id"]} {j["station"]}', "#0f172a", "#ffffff", "#64748b", 8.6, 4.0, 13.0, "end"))

    # BOTTOM LAYER (data-layer="bottom"): ALL 19 Z=0 bare-wire traces as crisp color-coded DASHED lines!
    for net, pts in traces.items():
        cnet = _canonical_net(net)
        col = net_palette.get(net, "#334155")
        screen_pts = [bxy(x, y) for x, y in pts]
        sx.append(svg_dashed_z0_trace(screen_pts, col, stroke_w=2.8, dash="7.5 4.5", net=cnet, opacity=0.95))

    # Bottom Z=0 pin pads & moats (un-flipped +Y UP)
    for pname, (px, py), pnet, pdia in all_pins:
        if pnet.startswith("__PEG"):
            continue
        cnet = _canonical_net(pnet)
        col = net_palette.get(pnet, "#334155")
        pp = bxy(px, py)
        rad = 3.2 if pdia <= 1.2 else 4.2
        sx.append(f'<circle cx="{pp[0]:.1f}" cy="{pp[1]:.1f}" r="{rad:.1f}" fill="#ffffff" stroke="{col}" stroke-width="1.8" data-layer="bottom" data-net="{cnet}"/>')

    # Label J1 Pins 1..8 cleanly on left of J1 window so Dave sees exact T568B physical pin order
    for pnum in range(1, 9):
        px, py = jack_pin_xy(0, pnum)
        pp = bxy(px, py)
        if pnum % 2 == 0:  # outer left (-X) pins 2,4,6,8 -> label to LEFT of window
            sx.append(svg_halo_text(pp[0] - 11.0, pp[1] + 3.0, f"P{pnum}", "#334155", "#f8fafc", 8.2, "end", "800", 2.4))
        else:  # inner right (+X) pins 1,3,5,7 -> tiny pill just above-right
            sx.append(svg_halo_text(pp[0] + 6.0, pp[1] - 4.0, f"P{pnum}", "#854d0e", "#fef9c3", 7.8, "start", "800", 2.2))

    # TOP LAYER (data-layer="top"): ESP32-S3, Direct-Leg Resistors, Upright Pull-Ups, Caps & 7 Solid Silicone Hops!
    sx.append('<g data-layer="top">')
    sx.append(f'<rect x="{sp0[0]:.1f}" y="{sp0[1]:.1f}" width="{28.0*sc:.1f}" height="{56.87*sc:.1f}" rx="3" fill="#0f172a" fill-opacity="0.90" stroke="#334155" stroke-width="1.8"/>')
    sx.append(f'<rect x="{ap0[0]:.1f}" y="{ap0[1]:.1f}" width="{17.6*sc:.1f}" height="{6.14*sc:.1f}" fill="#1e293b" stroke="#475569" stroke-width="1.1"/>')
    sx.append(f'<text x="{bxy(S3_CTR_X, S3_PCB_Y1 + 3.1)[0]:.1f}" y="{bxy(S3_CTR_X, S3_PCB_Y1 + 3.1)[1]+3.5:.1f}" text-anchor="middle" font-size="9.5" font-weight="700" fill="#94a3b8">PCB ANTENNA</text>')
    sx.append(f'<rect x="{sh0[0]:.1f}" y="{sh0[1]:.1f}" width="{16.64*sc:.1f}" height="{19.26*sc:.1f}" rx="2" fill="url(#shield-steel)" fill-opacity="0.88" stroke="#475569" stroke-width="1.1"/>')
    sx.append(f'<text x="{shc[0]:.1f}" y="{shc[1]-4:.1f}" text-anchor="middle" font-size="13" font-weight="800" fill="#0f172a">ESP32-S3</text>')
    sx.append(f'<text x="{shc[0]:.1f}" y="{shc[1]+12:.1f}" text-anchor="middle" font-size="11" font-weight="700" fill="#1e293b">WROOM-1 N16R8</text>')
    for ulbl, ux in (("USB", USB_L_X), ("COM", USB_R_X)):
        uc0 = bxy(ux - 4.45, S3_PCB_Y0 + 7.2)
        sx.append(f'<rect x="{uc0[0]:.1f}" y="{uc0[1]:.1f}" width="{8.89*sc:.1f}" height="{8.2*sc:.1f}" rx="2" fill="url(#shield-steel)" stroke="#334155" stroke-width="1.2"/>')
        ucc = bxy(ux, S3_PCB_Y0 + 2.8)
        sx.append(f'<text x="{ucc[0]:.1f}" y="{ucc[1]+1:.1f}" text-anchor="middle" font-size="12.5" font-weight="800" fill="#0f172a">{ulbl}</text>')

    for idx in range(22):
        pnum = idx + 1
        py = S3_PIN1_Y - idx * 2.54
        pp_l = bxy(S3_J1_X, py)
        pp_r = bxy(S3_J3_X, py)
        if pnum in active_j1:
            lbl, col, pnet = active_j1[pnum]
            sx.append(f'<g data-silkscreen="1" data-net="{pnet}">')
            sx.append(f'<circle cx="{pp_l[0]:.1f}" cy="{pp_l[1]:.1f}" r="4.6" fill="#fef08a" stroke="{col}" stroke-width="1.4"/>')
            if pnum <= 8 or pnum == 22:
                sx.append(
                    f'<rect x="{pp_l[0]+6.5:.1f}" y="{pp_l[1]-7.0:.1f}" width="{len(lbl)*6.1+6:.1f}" height="14.0" rx="2.5" fill="#0f172a" fill-opacity="0.94"/>'
                    f'<text x="{pp_l[0]+9.5:.1f}" y="{pp_l[1]+3.5:.1f}" font-family="Consolas,Segoe UI,monospace" font-size="10.0" font-weight="800" fill="{col}">{lbl}</text>'
                )
            else:
                sx.append(f'<text x="{pp_l[0]+8.5:.1f}" y="{pp_l[1]+3.5:.1f}" font-family="Consolas,Segoe UI,monospace" font-size="10.5" font-weight="800" fill="{col}">{lbl}</text>')
            sx.append("</g>")
        else:
            sx.append(f'<circle cx="{pp_l[0]:.1f}" cy="{pp_l[1]:.1f}" r="2.8" fill="#64748b" opacity="0.55"/>')
        sx.append(f'<circle cx="{pp_r[0]:.1f}" cy="{pp_r[1]:.1f}" r="2.8" fill="#d4af37" opacity="0.55"/>')

    # Translucent Cap outlines on top so dashed 3V3/GND bus stays visible underneath!
    sx.append(f'<circle cx="{c1_cx:.1f}" cy="{c1p[1]:.1f}" r="{c1_r:.1f}" fill="#1e293b" fill-opacity="0.22" stroke="#1e293b" stroke-width="1.8"/>')
    sx.append(svg_halo_text(c1_cx, c1p[1] + 3.5, "C1 47µF", "#0f172a", "#ffffff", 10.0, "middle", "800", 3.0))
    sx.append(svg_silk_pill(c1_cx - c1_r - 8, c1p[1], "+ 3.3V", "#15803d", "#dcfce7", "#16a34a", 9.8, 5.0, 15.5, "end", net="3V3_MIC"))
    sx.append(svg_silk_pill(c1_cx + c1_r + 8, c1p[1], "− GND", "#b91c1c", "#fee2e2", "#dc2626", 9.8, 5.0, 15.5, "start", net="GND"))
    sx.append(f'<ellipse cx="{c2_cx:.1f}" cy="{c2p[1]:.1f}" rx="{2.4*sc:.1f}" ry="{1.15*sc:.1f}" fill="#fef08a" fill-opacity="0.80" stroke="#a16207" stroke-width="1.3"/>')
    sx.append(f'<text x="{c2_cx:.1f}" y="{c2p[1]+3.5:.1f}" text-anchor="middle" font-size="9.5" font-weight="800" fill="#713f12">C2 104</text>')

    # 7 SOLID Topside Silicone Hops
    sx.append(svg_silicone_wire([p_rrc, (bxy(-12.2, 0)[0], p_rrc[1]), (bxy(-12.2, 0)[0], p_v2[1]), p_v2], "#dc2626", 3.2, net="3V3_MIC"))
    sx.append(svg_silicone_wire([p_v2, (bxy(-13.8, 0)[0], p_v2[1]+10), (bxy(-13.8, 0)[0], p_v3[1]-10), p_v3], "#dc2626", 3.2, net="3V3_MIC"))
    sx.append(svg_silicone_wire([p_v3, (bxy(-13.8, 0)[0], p_v3[1]+10), (bxy(-13.8, 0)[0], p_v4[1]-10), p_v4], "#dc2626", 3.2, net="3V3_MIC"))
    sx.append(svg_silicone_wire([p_sd1, (bxy(-12.6, 0)[0], p_sd1[1]), (bxy(-12.6, 0)[0], p_sd2[1]), p_sd2], "#2563eb", 3.1, net="I2S0_SD"))
    sx.append(svg_silicone_wire([p_sd2, (bxy(-10.8, 0)[0], p_sd2[1]), (bxy(-10.8, 0)[0], p_g5[1]), p_g5], "#2563eb", 3.1, net="I2S0_SD"))
    sx.append(svg_silicone_wire([p_sd3, (bxy(-12.6, 0)[0], p_sd3[1]), (bxy(-12.6, 0)[0], p_sd4[1]), p_sd4], "#0284c7", 3.1, net="I2S1_SD"))
    sx.append(svg_silicone_wire([p_sd4, (bxy(-10.8, 0)[0], p_sd4[1]), (bxy(-10.8, 0)[0], p_g10[1]), p_g10], "#0284c7", 3.1, net="I2S1_SD"))

    # 9 Direct-to-S3 Resistors + 2 Pulldowns + Bare GND Stub + 2 Upright Pull-Ups
    for key, pnum, ry, val, s3_lbl, z0_net, _ in DIRECT_RES:
        cnet = _canonical_net(z0_net)
        pl, pb, ps = bxy(X_DIRECT_L, ry), bxy(-4.15, ry), bxy(S3_J1_X, ry)
        sx.append(svg_direct_resistor(pl[0], pb[0], ps[0], pl[1], val, sc * 0.84, net=cnet))
        col_lbl = "#92400e" if key == "R_RC" else net_palette.get(z0_net, "#1e3a8a")
        sx.append(svg_halo_text(pb[0], pl[1] - 12.5, f"{key} {val.replace(' ', '')}", col_lbl, "#ffffff", 9.4, "middle", "800", 3.2, net=cnet))

    for key, pnum, ry, val, s3_lbl, sig_name in PD_RES:
        pl, pb, ps = bxy(X_GND_RIGHT, ry), bxy(+3.75, ry), bxy(S3_J1_X, ry)
        sx.append(svg_direct_resistor(pl[0], pb[0], ps[0], pl[1], val, sc * 0.80, net=sig_name))
        sx.append(svg_halo_text(pb[0], pl[1] - 11.2, f"{key} 100k", "#0f766e", "#ffffff", 9.0, "middle", "800", 3.2, net=sig_name))

    sx.append('<g data-net="GND">')
    sx.append(f'<path d="M {gp[0]:.1f},{gp[1]:.1f} L {gp[0]+22:.1f},{p22[1]:.1f} L {p22[0]:.1f},{p22[1]:.1f}" fill="none" stroke="#1e293b" stroke-width="3.6" stroke-linecap="round" stroke-linejoin="round" data-metal-lead="1"/>')
    sx.append(f'<path d="M {gp[0]:.1f},{gp[1]:.1f} L {gp[0]+22:.1f},{p22[1]:.1f} L {p22[0]:.1f},{p22[1]:.1f}" fill="none" stroke="#f8fafc" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"/>')
    sx.append(svg_solder_joint(*gp, 3.6, net="GND"))
    sx.append(svg_solder_joint(*p22, 3.6, net="GND"))
    sx.append("</g>")
    sx.append(svg_silk_pill(gp[0] - 8, gp[1] + 2, "GND → P22", "#0f172a", "#f1f5f9", "#334155", 9.4, 5.0, 14.5, "end", net="GND"))

    for r_name, r_top, r_bot, lr_net in (("R_PU2", "R_PU2_T", "V3V3_2", "J2_LR"), ("R_PU4", "R_PU4_T", "V3V3_4", "J4_LR")):
        pt, pb = bxy(X_AUX, AUX_MAP[r_top][1]), bxy(X_AUX, AUX_MAP[r_bot][1])
        mid_y = 0.5 * (pt[1] + pb[1])
        sx.append(f'<g data-net="{lr_net}">')
        sx.append(f'<line x1="{pt[0]:.1f}" y1="{pt[1]:.1f}" x2="{pb[0]:.1f}" y2="{pb[1]:.1f}" stroke="url(#metal-lead)" stroke-width="2.6" data-metal-lead="1"/>')
        sx.append(f'<circle cx="{pt[0]:.1f}" cy="{mid_y:.1f}" r="{1.25*sc:.1f}" fill="url(#res-blue)" stroke="#1e3a8a" stroke-width="1.2"/>')
        sx.append(svg_solder_joint(*pt, 3.0, net=lr_net))
        sx.append(svg_solder_joint(*pb, 3.0, net="3V3_MIC"))
        sx.append("</g>")
        sx.append(svg_silk_pill(pt[0] + 13.5, mid_y - 3.0, f"{r_name} 10k", "#6b21a8", "#f3e8ff", "#9333ea", 8.8, 4.0, 13.2, "start", net=lr_net))
    sx.append("</g>")  # end data-layer="top"

    # Right Side Cards on View #2 (Layer Legend + Multimeter Beep Check Table + Flip Reminder)
    sx.append(f'<rect x="{RX0}" y="88" width="{RW}" height="248" rx="8" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1.5"/>')
    sx.append(f'<text x="{RX0+16}" y="114" font-size="14" font-weight="800" fill="#0f172a">1. X-RAY LAYER &amp; NET COLOR KEY (CLICK ANY NET TO TRACE)</text>')
    sx.append(f'<line x1="{RX0+20}" y1="142" x2="{RX0+82}" y2="142" stroke="#1e3a8a" stroke-width="4.2" stroke-linecap="round"/>')
    sx.append(f'<text x="{RX0+94}" y="146" font-size="12" font-weight="800" fill="#0f172a">SOLID = Topside Layer <tspan font-weight="600" fill="#475569">(11 bare resistor legs + 7 silicone hops + GND stub)</tspan></text>')
    sx.append(f'<line x1="{RX0+20}" y1="170" x2="{RX0+82}" y2="170" stroke="#ea580c" stroke-width="3.6" stroke-dasharray="8 5" stroke-linecap="round"/>')
    sx.append(f'<text x="{RX0+94}" y="174" font-size="12" font-weight="800" fill="#0f172a">DASHED = Bottom Z=0 Layer <tspan font-weight="600" fill="#475569">(19 bare 24 AWG grooves seen through board)</tspan></text>')

    net_legend = [
        ("#1e293b", "GND",     "Unified GND Spine (J1–4 P2/4/6 + J1/3 P8 → P22)"),
        ("#dc2626", "3V3_MIC", "Filtered 3.3 V Rail (P1 → R_RC → C1/C2 → J1–4 P7)"),
        ("#ea580c", "SCK",     "4× Dedicated I2S0 Master BCLK (R1/3/5/7 47 Ω)"),
        ("#16a34a", "WS",      "4× Dedicated I2S0 Master LRCLK (R2/4/6/8 47 Ω)"),
        ("#2563eb", "I2S0_SD", "J1+J2 Pin 5 → SD1/SD2 hops → S3 P5 (G5) + R_PD0"),
        ("#0284c7", "I2S1_SD", "J3+J4 Pin 5 → SD3/SD4 hops → S3 P16 (G10) + R_PD1"),
        ("#9333ea", "L/R",     "J2/J4 Pin 8 → Upright R_PU2/R_PU4 (10 kΩ) → 3.3 V"),
    ]
    for i, (col, nlbl, ndesc) in enumerate(net_legend):
        ly = 200 + i * 19
        sx.append(f'<line x1="{RX0+20}" y1="{ly-4}" x2="{RX0+50}" y2="{ly-4}" stroke="{col}" stroke-width="3.2" stroke-dasharray="6 3"/>')
        sx.append(f'<text x="{RX0+60}" y="{ly}" font-family="Consolas,monospace" font-size="10.8" font-weight="800" fill="{col}">{nlbl:<8}</text>')
        sx.append(f'<text x="{RX0+128}" y="{ly}" font-size="10.6" font-weight="600" fill="#334155">{ndesc}</text>')

    # Card 2: Multimeter Continuity Beep Verification Table
    sx.append(f'<rect x="{RX0}" y="350" width="{RW}" height="432" rx="8" fill="#ffffff" stroke="#cbd5e1" stroke-width="1.5"/>')
    sx.append(f'<text x="{RX0+16}" y="376" font-size="14" font-weight="800" fill="#0f172a">2. PRE-POWER MULTIMETER BEEP &amp; OHM CHECKLIST</text>')
    sx.append(f'<rect x="{RX0+14}" y="388" width="{RW-28}" height="24" rx="4" fill="#0f172a"/>')
    sx.append(f'<text x="{RX0+24}" y="404" font-size="10.8" font-weight="800" fill="#f8fafc">PROBE A</text>')
    sx.append(f'<text x="{RX0+175}" y="404" font-size="10.8" font-weight="800" fill="#f8fafc">PROBE B</text>')
    sx.append(f'<text x="{RX0+340}" y="404" font-size="10.8" font-weight="800" fill="#f8fafc">EXPECT</text>')
    sx.append(f'<text x="{RX0+420}" y="404" font-size="10.8" font-weight="800" fill="#f8fafc">VERIFIES</text>')

    sev_palette = {
        "critical": ("#fef2f2", "#b91c1c"),
        "power":    ("#fffbeb", "#92400e"),
        "normal":   ("#f8fafc", "#0f172a"),
        "pullup":   ("#faf5ff", "#7e22ce"),
        "clock":    ("#f0fdf4", "#15803d"),
        "data":     ("#eff6ff", "#1d4ed8"),
    }
    for i, brow in enumerate(cm.derive_beep_checks()):
        bg, col = sev_palette.get(brow.severity, ("#f8fafc", "#0f172a"))
        if brow.net == "I2S1_SD":
            bg, col = "#f0f9ff", "#0369a1"
        ry = 418 + i * 32
        net_attr = f' data-net="{html.escape(brow.net)}"' if brow.net else ""
        sx.append(f'<g{net_attr}>')
        sx.append(f'<rect x="{RX0+14}" y="{ry}" width="{RW-28}" height="28" rx="4" fill="{bg}" stroke="#e2e8f0" stroke-width="0.8"/>')
        sx.append(f'<text x="{RX0+24}" y="{ry+18}" font-family="Consolas,monospace" font-size="10.6" font-weight="700" fill="#0f172a">{html.escape(brow.probe_a)}</text>')
        sx.append(f'<text x="{RX0+175}" y="{ry+18}" font-family="Consolas,monospace" font-size="10.6" font-weight="700" fill="#0f172a">{html.escape(brow.probe_b)}</text>')
        sx.append(f'<text x="{RX0+340}" y="{ry+18}" font-family="Consolas,monospace" font-size="10.8" font-weight="800" fill="{col}">{html.escape(brow.expect)}</text>')
        sx.append(f'<text x="{RX0+420}" y="{ry+18}" font-size="10.4" font-weight="600" fill="#334155">{html.escape(brow.verifies)}</text>')
        sx.append("</g>")

    # Card 3: Orientation & Cross-Probe Note
    sx.append(f'<rect x="{RX0}" y="796" width="{RW}" height="160" rx="8" fill="#eff6ff" stroke="#93c5fd" stroke-width="1.5"/>')
    sx.append(f'<text x="{RX0+16}" y="822" font-size="13.5" font-weight="800" fill="#1e3a8a">3. HOW TO USE THIS X-RAY VIEW ON THE BENCH</text>')
    sx.append(f'<text x="{RX0+16}" y="848" font-size="11.5" fill="#1e293b">• <tspan font-weight="800">Trace End-to-End:</tspan> Click any trace/wire here, then switch to <tspan font-weight="700">View #3 (Schematic)</tspan></text>')
    sx.append(f'<text x="{RX0+26}" y="866" font-size="11.5" fill="#1e293b">to see the exact same net stay highlighted across both views (KiCad cross-probe).</text>')
    sx.append(f'<text x="{RX0+16}" y="892" font-size="11.5" fill="#1e293b">• <tspan font-weight="800">Isolate Layers:</tspan> Click <tspan font-weight="700">Top Only</tspan> or <tspan font-weight="700">Bottom Z=0</tspan> in the bar above to declutter.</text>')
    sx.append(f'<text x="{RX0+16}" y="918" font-size="11.5" fill="#1e293b">• <tspan font-weight="800">Physical Flip Reminder:</tspan> This view looks DOWN through the Base (NOT flipped).</text>')
    sx.append(f'<text x="{RX0+26}" y="936" font-size="11.5" fill="#1e293b">When flipping upside-down to lay bare 24 AWG wire, use <tspan font-weight="700">View #5 (Flipped Z=0)</tspan>.</text>')
    sx.append("</svg>")

    xray_svg = ARTIFACT_DIR / f"armory_4mic_hub_{rev_slug}_xray_wiring.svg"
    xray_png = ARTIFACT_DIR / f"armory_4mic_hub_{rev_slug}_xray_wiring.png"
    xray_svg.write_text("\n".join(sx), encoding="utf-8")
    cairosvg.svg2png(url=str(xray_svg), write_to=str(xray_png), output_width=1600)
    print(f"Saved View #2 (X-Ray): {xray_svg.name} + .png")

    # =========================================================================
    # VIEW #3 (NEW): Logical Electrical Schematic (KiCad-Style, 1600 x 980)
    # Pins inside each RJ45 symbol are grouped logically (SCK, WS, SD, VDD, L/R,
    # GND P2/P4/P6) with exact T568B stripe colors & pin numbers -> ZERO messy crossings!
    # =========================================================================
    t568b_logical = [
        (1, "Org/W", "SCK", "#ea580c", True),
        (3, "Grn/W", "WS",  "#16a34a", True),
        (5, "Blu/W", "SD",  "#2563eb", True),
        (7, "Brn/W", "VDD", "#78350f", True),
        (8, "Brn",   "L/R", "#78350f", False),
        (2, "Org",   "GND", "#ea580c", False),
        (4, "Blu",   "GND", "#2563eb", False),
        (6, "Grn",   "GND", "#16a34a", False),
    ]

    def _t568b_swatch(x0: float, cy: float, col: str, striped: bool) -> str:
        y0 = cy - 3.5
        if striped:
            return (
                f'<rect x="{x0:.1f}" y="{y0:.1f}" width="18" height="7" rx="1.2" fill="#ffffff" stroke="#64748b" stroke-width="0.7"/>'
                f'<rect x="{x0+2.5:.1f}" y="{y0+0.6:.1f}" width="4.5" height="5.8" fill="{col}"/>'
                f'<rect x="{x0+11.0:.1f}" y="{y0+0.6:.1f}" width="4.5" height="5.8" fill="{col}"/>'
            )
        return f'<rect x="{x0:.1f}" y="{y0:.1f}" width="18" height="7" rx="1.2" fill="{col}" stroke="#475569" stroke-width="0.7"/>'

    MCU_X0, MCU_X1 = 940.0, 1226.0
    sch = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W1} {H1}" width="{W1}" height="{H1}" data-schematic="1" style="background:#fcfcfd;font-family:Segoe UI,Arial,sans-serif;">',
        '<rect width="100%" height="100%" fill="#fcfcfd"/>',
        '<rect x="14" y="14" width="1572" height="952" rx="4" fill="none" stroke="#94a3b8" stroke-width="1.6"/>',
        '<rect x="14" y="14" width="1572" height="54" fill="#0f172a"/>',
        f'<text x="32" y="39" font-size="20" font-weight="800" fill="#f8fafc">Armory 4-Mic Room Array Hub (Rev {REV}) — Logical Electrical Schematic</text>',
        '<text x="32" y="57" font-size="12" fill="#cbd5e1">4× T568B RJ45 Ceiling Drops (Pins Grouped Logically w/ Pin # &amp; Stripe) · 0-Sample Shared I2S0/I2S1 Clock Lock · Click any net to trace across views</text>',
        '<text x="1566" y="39" text-anchor="end" font-family="Consolas,monospace" font-size="13" font-weight="700" fill="#38bdf8">SHEET 1 OF 1</text>',
        f'<text x="1566" y="57" text-anchor="end" font-family="Consolas,monospace" font-size="11.5" fill="#94a3b8">REV {REV} · ESP32-S3-N16R8</text>',
    ]

    # Power Filter Strip (Y = 82 .. 204, X = 434 .. 916, rail at y_pwr = 140 — 100% wire-free perimeter!)
    y_pwr = 140.0
    sch.append('<rect x="434" y="82" width="482" height="122" rx="6" fill="#fffbeb" stroke="#fcd34d" stroke-width="1.2" stroke-dasharray="5 3"/>')
    sch.append('<text x="448" y="100" font-size="11" font-weight="800" fill="#92400e">FILTERED MIC 3.3 V SUPPLY RAIL (RC DECOUPLING BAY)</text>')
    sch.append('<g data-net="3V3_MIC">')
    sch.append(f'<line x1="476" y1="{y_pwr:.1f}" x2="736" y2="{y_pwr:.1f}" stroke="#dc2626" stroke-width="2.4"/>')
    sch.append(svg_sch_vcc(476, y_pwr, "+3.3V_MIC"))
    sch.append(svg_sch_junction(538, y_pwr, "#dc2626", "3V3_MIC"))
    sch.append(svg_sch_junction(646, y_pwr, "#dc2626", "3V3_MIC"))
    sch.append(svg_sch_resistor_h(736, MCU_X0, y_pwr, "R_RC", "10 Ω (opt 0Ω)", "#dc2626", net="3V3_MIC"))
    sch.append('</g>')
    sch.append(svg_sch_cap_v(538, y_pwr, 182.0, "C1", "47 µF ≥10V", polarized=True, label_side="right"))
    sch.append(svg_sch_cap_v(646, y_pwr, 182.0, "C2", "0.1 µF (104)", polarized=False, label_side="right"))
    sch.append(svg_sch_gnd(538, 182.0))
    sch.append(svg_sch_gnd(646, 182.0))

    # MCU Symbol Box (X = 940 .. 1226, Y = 82 .. 876)
    sch.append(f'<rect x="{MCU_X0:.1f}" y="82" width="{MCU_X1-MCU_X0:.1f}" height="794" rx="6" fill="#fefce8" stroke="#991b1b" stroke-width="2.2"/>')
    sch.append(f'<rect x="{MCU_X0:.1f}" y="82" width="{MCU_X1-MCU_X0:.1f}" height="34" rx="4" fill="#991b1b"/>')
    sch.append(f'<text x="{0.5*(MCU_X0+MCU_X1):.1f}" y="104" text-anchor="middle" font-size="13.5" font-weight="800" fill="#ffffff">U1: ESP32-S3-DevKitC-1 (N16R8)</text>')
    sch.append(f'<text x="{0.5*(MCU_X0+MCU_X1):.1f}" y="176" text-anchor="middle" font-size="10.2" font-weight="700" fill="#7f1d1d">Left Header J1 Only · 0 Strapping Conflicts</text>')
    sch.append(f'<text x="{0.5*(MCU_X0+MCU_X1):.1f}" y="191" text-anchor="middle" font-size="9.8" fill="#78350f">16 MB Flash · 8 MB Octal PSRAM (G35–37 free)</text>')

    def _mcu_pin_l(py: float, pstr: str, sig: str, role: str, col: str, net: str) -> str:
        return (
            f'<g data-silkscreen="1" data-net="{net}">'
            f'<circle cx="{MCU_X0:.1f}" cy="{py:.1f}" r="4.0" fill="#fef08a" stroke="{col}" stroke-width="1.8"/>'
            f'<text x="{MCU_X0+9:.1f}" y="{py+4:.1f}" font-family="Consolas,monospace" font-size="11.0" font-weight="800" fill="#0f172a">{pstr:<3} {sig:<4}</text>'
            f'<text x="{MCU_X0+78:.1f}" y="{py+3.5:.1f}" text-anchor="start" font-size="10.0" font-weight="700" fill="{col}">{role}</text>'
            f'</g>'
        )

    sch.append(_mcu_pin_l(y_pwr, "P1", "3V3", "3.3 V Out", "#dc2626", "3V3_MIC"))

    # --- 4x RJ45 Jack Blocks on Left (derived straight from DIRECT_RES & CircuitModel — zero hardcoded GPIO drift!) ---
    jack_y0s = [88.0, 282.0, 476.0, 670.0]
    JX0, JX1 = 36.0, 252.0
    dir_by_net = {r[5]: r for r in DIRECT_RES}
    jack_wiring = []
    for ji, j in enumerate(JACK_SPECS):
        jid = j["id"]
        r_sck = dir_by_net[f"{jid}_SCK"]
        r_ws = dir_by_net[f"{jid}_WS"]
        sck_p, sck_g = r_sck[4].split()
        ws_p, ws_g = r_ws[4].split()
        sd_net, sd_col = ("I2S0_SD", "#2563eb") if ji < 2 else ("I2S1_SD", "#0284c7")
        jack_wiring.append((r_sck[0], sck_p, sck_g, r_ws[0], ws_p, ws_g, sd_net, sd_col))

    sd_ys = []
    for ji, j in enumerate(JACK_SPECS):
        y0 = jack_y0s[ji]
        jid = j["id"]
        sck_ref, sck_p, sck_g, ws_ref, ws_p, ws_g, sd_net, sd_col = jack_wiring[ji]
        sck_net, ws_net = f"{jid}_SCK", f"{jid}_WS"
        lr_net = "GND" if j["lr_mode"] == "GND" else f"{jid}_LR"

        sch.append(f'<rect x="{JX0:.1f}" y="{y0:.1f}" width="{JX1-JX0:.1f}" height="170" rx="5" fill="#ffffff" stroke="#1e293b" stroke-width="1.8"/>')
        sch.append(f'<rect x="{JX0:.1f}" y="{y0:.1f}" width="{JX1-JX0:.1f}" height="24" rx="4" fill="#1e293b"/>')
        sch.append(f'<text x="{JX0+10:.1f}" y="{y0+16:.1f}" font-size="11.8" font-weight="800" fill="#f8fafc">{jid} · {j["station"]}</text>')
        lr_tag_col = "#38bdf8" if j["lr_mode"] == "GND" else "#c084fc"
        sch.append(f'<text x="{JX1-10:.1f}" y="{y0+16:.1f}" text-anchor="end" font-size="10.2" font-weight="700" fill="{lr_tag_col}">{j["i2s"]} ({j["lr_mode"]})</text>')

        pin_y = {}
        for k, (pnum, wire_col_txt, sig_txt, sw_col, striped) in enumerate(t568b_logical):
            py = y0 + 35.0 + k * 17.5
            pin_y[pnum] = py
            pnet = {
                1: sck_net, 2: "GND", 3: ws_net, 4: "GND",
                5: sd_net, 6: "GND", 7: "3V3_MIC", 8: lr_net,
            }[pnum]
            sch.append(f'<g data-net="{pnet}">')
            sch.append(_t568b_swatch(JX0 + 8, py, sw_col, striped))
            sch.append(f'<text x="{JX0+32:.1f}" y="{py+3.5:.1f}" font-family="Consolas,monospace" font-size="10.2" font-weight="700" fill="#334155">P{pnum} {wire_col_txt:<5}</text>')
            sch.append(f'<text x="{JX1-10:.1f}" y="{py+3.5:.1f}" text-anchor="end" font-family="Consolas,monospace" font-size="10.4" font-weight="800" fill="#0f172a">{sig_txt}</text>')
            sch.append(f'<circle cx="{JX1:.1f}" cy="{py:.1f}" r="3.2" fill="#ffffff" stroke="#1e293b" stroke-width="1.5"/>')
            sch.append('</g>')

        # Local GND bar cleanly at BOTTOM of jack (P2, P4, P6 + P8 on J1/J3) — ZERO crossings with any signal wire!
        xg = 278.0
        g_pins = [8, 2, 4, 6] if j["lr_mode"] == "GND" else [2, 4, 6]
        sch.append('<g data-net="GND">')
        sch.append(f'<line x1="{xg:.1f}" y1="{pin_y[g_pins[0]]:.1f}" x2="{xg:.1f}" y2="{pin_y[6]+6:.1f}" stroke="#1e293b" stroke-width="1.9"/>')
        for idx_g, gp_n in enumerate(g_pins):
            sch.append(f'<line x1="{JX1:.1f}" y1="{pin_y[gp_n]:.1f}" x2="{xg:.1f}" y2="{pin_y[gp_n]:.1f}" stroke="#1e293b" stroke-width="1.9"/>')
            if idx_g > 0:
                sch.append(svg_sch_junction(xg, pin_y[gp_n], "#1e293b", "GND"))
        sch.append(svg_sch_gnd(xg, pin_y[6] + 6.0))
        sch.append('</g>')

        # Pin 7 (VDD) -> clean horizontal +3.3V_MIC power port badge (zero collision with P5 SD above!)
        sch.append('<g data-net="3V3_MIC">')
        sch.append(f'<line x1="{JX1:.1f}" y1="{pin_y[7]:.1f}" x2="296" y2="{pin_y[7]:.1f}" stroke="#dc2626" stroke-width="2.1"/>')
        sch.append(svg_silk_pill(296, pin_y[7], "+3.3V_MIC", "#dc2626", "#fef2f2", "#dc2626", 8.8, 4.5, 13.5, "start", net="3V3_MIC"))
        sch.append('</g>')

        # Pin 8 (L/R) on J2 & J4 -> dropped slightly below P7 into horizontal R_PU2 / R_PU4 (10 kOhm) -> +3.3V_MIC badge
        if j["lr_mode"] == "3V3":
            pu_ref = "R_PU2" if ji == 1 else "R_PU4"
            y_pu = pin_y[8] + 10.0
            sch.append(f'<g data-net="{lr_net}">')
            sch.append(f'<path d="M {JX1:.1f},{pin_y[8]:.1f} L 304,{pin_y[8]:.1f} L 304,{y_pu:.1f} L 320,{y_pu:.1f}" fill="none" stroke="#9333ea" stroke-width="2.0"/>')
            sch.append(svg_sch_resistor_h(320, 412, y_pu, pu_ref, "10 kΩ", "#9333ea", net=lr_net))
            sch.append('</g>')
            sch.append(svg_silk_pill(412, y_pu, "+3.3V_MIC", "#dc2626", "#fef2f2", "#dc2626", 8.8, 4.5, 13.5, "start", net="3V3_MIC"))

        # Pin 1 (SCK) & Pin 3 (WS) -> STAGGERED 47 Ohm series resistors (SCK at X=515..615, WS at X=645..745 -> ZERO label collision!)
        if ji == 0:
            y_sck_mcu = 224.0
            y_ws_mcu  = 252.0
        else:
            y_sck_mcu = pin_y[1]
            y_ws_mcu  = pin_y[3]

        # Compact inline IEC schematic resistor (RefDes + Value cleanly inside 64x14 px box -> zero vertical collisions!)
        def _sch_res_inline(x0: float, x1: float, cy: float, ref: str, val: str, col: str, bg: str, net_s: str) -> str:
            mid = 0.5 * (x0 + x1)
            bw, bh = 64.0, 14.0
            bx0, bx1 = mid - 0.5 * bw, mid + 0.5 * bw
            return (
                f'<g data-silkscreen="1" data-net="{net_s}">'
                f'<line x1="{x0:.1f}" y1="{cy:.1f}" x2="{bx0:.1f}" y2="{cy:.1f}" stroke="{col}" stroke-width="2.1"/>'
                f'<line x1="{bx1:.1f}" y1="{cy:.1f}" x2="{x1:.1f}" y2="{cy:.1f}" stroke="{col}" stroke-width="2.1"/>'
                f'<rect x="{bx0:.1f}" y="{cy - 0.5*bh:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="2.5" fill="{bg}" stroke="{col}" stroke-width="1.6"/>'
                f'<text x="{mid:.1f}" y="{cy + 3.4:.1f}" text-anchor="middle" font-family="Consolas,monospace" font-size="9.5" font-weight="800" fill="#0f172a">{ref} · {val}</text>'
                f'</g>'
            )

        # SCK wire + inline 47 Ohm resistor (X = 505..615) + MCU pin
        sch.append(f'<g data-net="{sck_net}">')
        if abs(y_sck_mcu - pin_y[1]) > 1.0:
            sch.append(f'<path d="M {JX1:.1f},{pin_y[1]:.1f} L 372,{pin_y[1]:.1f} L 372,{y_sck_mcu:.1f} L 505,{y_sck_mcu:.1f}" fill="none" stroke="#ea580c" stroke-width="2.1"/>')
        else:
            sch.append(f'<line x1="{JX1:.1f}" y1="{pin_y[1]:.1f}" x2="505" y2="{y_sck_mcu:.1f}" stroke="#ea580c" stroke-width="2.1"/>')
        sch.append(_sch_res_inline(505, 615, y_sck_mcu, sck_ref, "47Ω", "#ea580c", "#fff7ed", sck_net))
        sch.append(f'<line x1="615" y1="{y_sck_mcu:.1f}" x2="{MCU_X0:.1f}" y2="{y_sck_mcu:.1f}" stroke="#ea580c" stroke-width="2.1"/>')
        sch.append(f'<text x="845" y="{y_sck_mcu - 4.5:.1f}" text-anchor="middle" font-family="Consolas,monospace" font-size="9.4" font-weight="700" fill="#c2410c">{sck_net}</text>')
        sch.append('</g>')
        sch.append(_mcu_pin_l(y_sck_mcu, sck_p, sck_g, f"{jid} Master BCLK", "#c2410c", sck_net))

        # WS wire + inline 47 Ohm resistor (staggered right at X = 640..750!) + MCU pin
        sch.append(f'<g data-net="{ws_net}">')
        if abs(y_ws_mcu - pin_y[3]) > 1.0:
            sch.append(f'<path d="M {JX1:.1f},{pin_y[3]:.1f} L 352,{pin_y[3]:.1f} L 352,{y_ws_mcu:.1f} L 640,{y_ws_mcu:.1f}" fill="none" stroke="#16a34a" stroke-width="2.1"/>')
        else:
            sch.append(f'<line x1="{JX1:.1f}" y1="{pin_y[3]:.1f}" x2="640" y2="{y_ws_mcu:.1f}" stroke="#16a34a" stroke-width="2.1"/>')
        sch.append(_sch_res_inline(640, 750, y_ws_mcu, ws_ref, "47Ω", "#16a34a", "#f0fdf4", ws_net))
        sch.append(f'<line x1="750" y1="{y_ws_mcu:.1f}" x2="{MCU_X0:.1f}" y2="{y_ws_mcu:.1f}" stroke="#16a34a" stroke-width="2.1"/>')
        sch.append(f'<text x="845" y="{y_ws_mcu - 4.5:.1f}" text-anchor="middle" font-family="Consolas,monospace" font-size="9.4" font-weight="700" fill="#15803d">{ws_net}</text>')
        sch.append('</g>')
        sch.append(_mcu_pin_l(y_ws_mcu, ws_p, ws_g, f"{jid} Master LRCLK", "#15803d", ws_net))

        sd_ys.append(pin_y[5])

    # --- Shared I2S0_SD Bus (J1+J2 P5 -> R_PD0 opt 100k -> S3 P5 G5) & I2S1_SD Bus (J3+J4 P5 -> R_PD1 opt 100k -> S3 P16 G10) ---
    for bus_net, col, y_a, y_b, y_mcu, pd_ref, mcu_p, mcu_g, role in (
        ("I2S0_SD", "#2563eb", sd_ys[0], sd_ys[1], sd_ys[1], "R_PD0", "P5",  "G5",  "I2S0 RX Data (J1+J2)"),
        ("I2S1_SD", "#0284c7", sd_ys[2], sd_ys[3], sd_ys[3], "R_PD1", "P16", "G10", "I2S1 RX Data (J3+J4)"),
    ):
        x_bus = 408.0
        x_pd = 772.0
        sch.append(f'<g data-net="{bus_net}">')
        sch.append(f'<line x1="{JX1:.1f}" y1="{y_a:.1f}" x2="{x_bus:.1f}" y2="{y_a:.1f}" stroke="{col}" stroke-width="2.2"/>')
        sch.append(f'<line x1="{JX1:.1f}" y1="{y_b:.1f}" x2="{x_bus:.1f}" y2="{y_b:.1f}" stroke="{col}" stroke-width="2.2"/>')
        sch.append(f'<line x1="{x_bus:.1f}" y1="{y_a:.1f}" x2="{x_bus:.1f}" y2="{y_b:.1f}" stroke="{col}" stroke-width="2.2"/>')
        sch.append(svg_sch_junction(x_bus, y_mcu, col, bus_net))
        sch.append(f'<line x1="{x_bus:.1f}" y1="{y_mcu:.1f}" x2="{MCU_X0:.1f}" y2="{y_mcu:.1f}" stroke="{col}" stroke-width="2.4"/>')
        lbl_bus = f"{bus_net} (J1+J2 shared)" if bus_net == "I2S0_SD" else f"{bus_net} (J3+J4 shared)"
        sch.append(f'<text x="588" y="{y_mcu + 14.5:.1f}" text-anchor="middle" font-family="Consolas,monospace" font-size="10.2" font-weight="800" fill="{col}">{lbl_bus}</text>')
        sch.append(svg_sch_junction(x_pd, y_mcu, col, bus_net))
        sch.append(svg_sch_resistor_v(x_pd, y_mcu, y_mcu + 58.0, pd_ref, "100 kΩ (opt)", "#0f766e", label_side="right", optional=True, net=bus_net))
        sch.append('</g>')
        sch.append(svg_sch_gnd(x_pd, y_mcu + 58.0))
        sch.append(_mcu_pin_l(y_mcu, mcu_p, mcu_g, role, col, bus_net))

    # MCU P22 GND pin at bottom of MCU symbol
    y_gnd_mcu = 842.0
    sch.append('<g data-net="GND">')
    sch.append(f'<line x1="876" y1="{y_gnd_mcu:.1f}" x2="{MCU_X0:.1f}" y2="{y_gnd_mcu:.1f}" stroke="#1e293b" stroke-width="2.4"/>')
    sch.append(svg_sch_gnd(876, y_gnd_mcu))
    sch.append('</g>')
    sch.append(_mcu_pin_l(y_gnd_mcu, "P22", "GND", "Unified GND Return", "#1e293b", "GND"))

    # --- Right Column Peripherals & Remote INMP441 Drop Circuit (X = 1272 .. 1568) ---
    PX0, PW = 1272.0, 296.0

    # Native USB + COM USB + RGB LED connections exiting right side of U1
    for py_r, pin_r, box_t, box_sub1, box_sub2, bdr, bg in (
        (140.0, "G19/20", "NATIVE USB-C (Left Port)", "→ OptiPlex :8766 (USB-CDC)", "4ch × 16kHz framed PCM · ≤15 ft", "#2563eb", "#eff6ff"),
        (238.0, "G43/44", "COM USB-C (Right Port)",   "→ UART0 Serial Console",     "Debug logs + rescue flashing",    "#475569", "#f8fafc"),
        (336.0, "GPIO48", "ONBOARD RGB STATUS LED",   "→ Lid Ø3.30 mm Open Stalk",  "Direct visual sightline to floor", "#0284c7", "#f0f9ff"),
    ):
        sch.append(f'<line x1="{MCU_X1:.1f}" y1="{py_r:.1f}" x2="{PX0:.1f}" y2="{py_r:.1f}" stroke="{bdr}" stroke-width="2.2"/>')
        sch.append(f'<circle cx="{MCU_X1:.1f}" cy="{py_r:.1f}" r="3.6" fill="#fef08a" stroke="{bdr}" stroke-width="1.6"/>')
        sch.append(f'<text x="{MCU_X1-8:.1f}" y="{py_r+3.5:.1f}" text-anchor="end" font-family="Consolas,monospace" font-size="10.0" font-weight="800" fill="#0f172a">{pin_r}</text>')
        sch.append(f'<rect x="{PX0:.1f}" y="{py_r-30:.1f}" width="{PW:.1f}" height="68" rx="6" fill="{bg}" stroke="{bdr}" stroke-width="1.6"/>')
        sch.append(f'<text x="{PX0+12:.1f}" y="{py_r-9:.1f}" font-size="11.8" font-weight="800" fill="#0f172a">{box_t}</text>')
        sch.append(f'<text x="{PX0+12:.1f}" y="{py_r+9:.1f}" font-size="10.8" font-weight="700" fill="{bdr}">{box_sub1}</text>')
        sch.append(f'<text x="{PX0+12:.1f}" y="{py_r+26:.1f}" font-size="10.2" fill="#475569">{box_sub2}</text>')

    # Remote Ceiling Drop INMP441 Equivalent Circuit Box (Y = 420 .. 696)
    sch.append(f'<rect x="{PX0:.1f}" y="418" width="{PW:.1f}" height="278" rx="6" fill="#ffffff" stroke="#0f172a" stroke-width="1.6"/>')
    sch.append(f'<rect x="{PX0:.1f}" y="418" width="{PW:.1f}" height="28" rx="4" fill="#334155"/>')
    sch.append(f'<text x="{PX0+0.5*PW:.1f}" y="436" text-anchor="middle" font-size="11.5" font-weight="800" fill="#f8fafc">FAR END: EACH INMP441 DROP (10–12 ft Cat6)</text>')
    # Mini INMP441 symbol inside box
    mx0, my0 = PX0 + 162.0, 468.0
    sch.append(f'<rect x="{mx0:.1f}" y="{my0:.1f}" width="118" height="168" rx="5" fill="#f0fdf4" stroke="#15803d" stroke-width="1.6"/>')
    sch.append(f'<text x="{mx0+59:.1f}" y="{my0+20:.1f}" text-anchor="middle" font-size="11.5" font-weight="800" fill="#14532d">INMP441</text>')
    sch.append(f'<text x="{mx0+59:.1f}" y="{my0+34:.1f}" text-anchor="middle" font-size="9.2" fill="#166534">MEMS I2S Mic</text>')
    drop_rows = [
        ("P7 Brn/W", "VDD", "#dc2626", False),
        ("P1 Org/W", "SCK", "#ea580c", False),
        ("P3 Grn/W", "WS",  "#16a34a", False),
        ("P5 Blu/W", "SD",  "#2563eb", True),
        ("P8 Brn",   "L/R", "#9333ea", False),
        ("P2/4/6",   "GND", "#1e293b", False),
    ]
    for di, (d_pin, d_sig, d_col, has_r47) in enumerate(drop_rows):
        dy = my0 + 52.0 + di * 20.5
        sch.append(f'<text x="{PX0+12:.1f}" y="{dy+3.5:.1f}" font-family="Consolas,monospace" font-size="9.8" font-weight="700" fill="{d_col}">{d_pin}</text>')
        if has_r47:
            sch.append(f'<line x1="{PX0+74:.1f}" y1="{dy:.1f}" x2="{PX0+96:.1f}" y2="{dy:.1f}" stroke="{d_col}" stroke-width="1.8"/>')
            sch.append(f'<rect x="{PX0+96:.1f}" y="{dy-5.5:.1f}" width="40" height="11" rx="2" fill="#eff6ff" stroke="{d_col}" stroke-width="1.4"/>')
            sch.append(f'<text x="{PX0+116:.1f}" y="{dy+3.2:.1f}" text-anchor="middle" font-size="8.6" font-weight="800" fill="#1e3a8a">47 Ω</text>')
            sch.append(f'<line x1="{PX0+136:.1f}" y1="{dy:.1f}" x2="{mx0:.1f}" y2="{dy:.1f}" stroke="{d_col}" stroke-width="1.8"/>')
        else:
            sch.append(f'<line x1="{PX0+74:.1f}" y1="{dy:.1f}" x2="{mx0:.1f}" y2="{dy:.1f}" stroke="{d_col}" stroke-width="1.8"/>')
        sch.append(f'<text x="{mx0+8:.1f}" y="{dy+3.5:.1f}" font-family="Consolas,monospace" font-size="10.0" font-weight="800" fill="#0f172a">{d_sig}</text>')
    sch.append(f'<text x="{PX0+12:.1f}" y="660" font-size="10.2" font-weight="700" fill="#1e3a8a">• Inline 47 Ω on SD sits AT the ceiling mic</text>')
    sch.append(f'<text x="{PX0+12:.1f}" y="677" font-size="10.0" fill="#475569">  (damps long Cat6 reflections back to S3)</text>')

    # Engineering Notes Card at Bottom Right (Y = 710 .. 876)
    sch.append(f'<rect x="{PX0:.1f}" y="710" width="{PW:.1f}" height="166" rx="6" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1.4"/>')
    sch.append(f'<text x="{PX0+12:.1f}" y="732" font-size="11.8" font-weight="800" fill="#0f172a">CIRCUIT &amp; FIRMWARE DESIGN NOTES</text>')
    sch.append(f'<text x="{PX0+12:.1f}" y="754" font-size="10.4" fill="#334155">1. <tspan font-weight="700">0-Sample Clock Lock:</tspan> S3 routes I2S0</text>')
    sch.append(f'<text x="{PX0+24:.1f}" y="770" font-size="10.4" fill="#334155">BCLK/WS via GPIO matrix to all 4 ports;</text>')
    sch.append(f'<text x="{PX0+24:.1f}" y="786" font-size="10.4" fill="#334155">I2S1 runs RX slave off I2S0 clock.</text>')
    sch.append(f'<text x="{PX0+12:.1f}" y="808" font-size="10.4" fill="#334155">2. <tspan font-weight="700">R_PD0/1 (100 kΩ):</tspan> Dashed = optional</text>')
    sch.append(f'<text x="{PX0+24:.1f}" y="824" font-size="10.4" fill="#334155">if firmware enables internal pulldown.</text>')
    sch.append(f'<text x="{PX0+12:.1f}" y="846" font-size="10.4" fill="#334155">3. <tspan font-weight="700">R_PU2/4 (10 kΩ):</tspan> Short-safe Right ch</text>')
    sch.append(f'<text x="{PX0+24:.1f}" y="862" font-size="10.4" fill="#334155">select on J2 (Rack) &amp; J4 (Fly) Pin 8.</text>')

    # Bottom Title Strip Banner (Y = 892 .. 952)
    sch.append('<rect x="36" y="892" width="1532" height="58" rx="5" fill="#f1f5f9" stroke="#cbd5e1" stroke-width="1.2"/>')
    sch.append('<text x="52" y="916" font-size="12" font-weight="800" fill="#0f172a">SIGNAL INTEGRITY &amp; POWER BUDGET SUMMARY</text>')
    sch.append('<text x="52" y="936" font-size="11.2" fill="#334155">Total Mic Current: 4 × 1.4 mA ≈ 5.6 mA (ΔV across R_RC 10 Ω = 56 mV → 3.24 V at mics, cutoff fc ≈ 340 Hz w/ 47 µF) · 8× 47 Ω source termination matches ~100 Ω Cat6 impedance · 3× GND pairs per cable</text>')
    sch.append("</svg>")

    sch_svg = ARTIFACT_DIR / f"armory_4mic_hub_{rev_slug}_schematic.svg"
    sch_png = ARTIFACT_DIR / f"armory_4mic_hub_{rev_slug}_schematic.png"
    sch_svg.write_text("\n".join(sch), encoding="utf-8")
    cairosvg.svg2png(url=str(sch_svg), write_to=str(sch_png), output_width=1600)
    print(f"Saved View #3 (Schematic): {sch_svg.name} + .png")

    # =========================================================================
    # VIEW #4: 3.5x Real-Metal Direct-Leg Discrete Macro (v1.4)
    # =========================================================================
    W2, H2 = 1360, 940
    sc2 = 18.2
    def mxy(x, y): return (64.0 + (x - (-39.0)) * sc2, 875.0 - (y - (-2.8)) * sc2)

    s2 = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W2} {H2}" width="{W2}" height="{H2}" style="background:#f8fafc;font-family:Segoe UI,Arial,sans-serif;">',
        svg_metal_defs(),
        '<rect width="100%" height="100%" fill="#f8fafc"/>',
        '<text x="32" y="34" font-size="20" font-weight="800" fill="#0f172a">3.5× Real-Metal Direct-Leg Macro — Straight-Shot S3 Pins, Staggered R_PD0 &amp; Upright R_PU2 (View #4)</text>',
        '<text x="32" y="58" font-size="13" fill="#475569">Zero diagonal fanning · ≥5.08 mm pitch on all 47Ω/10Ω legs · Insulated Z=11.05 mm PETG rest wall supports bare legs at S3 PCB height</text>',
    ]
    p_bg = mxy(-37.0, +39.2)
    s2.append(f'<rect x="{p_bg[0]:.1f}" y="{p_bg[1]:.1f}" width="{(14.0 - (-37.0))*sc2:.1f}" height="{(39.2 - (-2.8))*sc2:.1f}" fill="#e2e8f0" stroke="#64748b" stroke-width="1.5"/>')

    for ry in get_cradle_rail_ys():
        if -2.0 <= ry <= +36.0:
            rp = mxy(CRADLE_X0, ry + 0.5 * CRADLE_W)
            s2.append(f'<rect x="{rp[0]:.1f}" y="{rp[1]:.1f}" width="{(CRADLE_X1-CRADLE_X0)*sc2:.1f}" height="{CRADLE_W*sc2:.1f}" rx="3" fill="#94a3b8" stroke="#475569" stroke-width="1"/>')

    mw = mxy(S3_POCKET_X0 - 1.40, +18.80)
    s2.append(f'<rect x="{mw[0]:.1f}" y="{mw[1]:.1f}" width="{1.40*sc2:.1f}" height="{(18.80-(-2.8))*sc2:.1f}" fill="#cbd5e1" stroke="#475569" stroke-width="1.2"/>')

    for j in JACK_SPECS[:2]:
        jp0 = mxy(JACK_POCKET_X0 + 0.2, j["y"] + 0.5 * JACK_BODY_Y)
        s2.append(f'<rect x="{jp0[0]:.1f}" y="{jp0[1]:.1f}" width="{JACK_BODY_X*sc2:.1f}" height="{JACK_BODY_Y*sc2:.1f}" rx="4" fill="#1e293b" stroke="#020617" stroke-width="2"/>')
        lc = mxy(JACK_CTR_X, j["y"])
        s2.append(f'<text x="{lc[0]:.1f}" y="{lc[1]-6:.1f}" text-anchor="middle" font-size="20" font-weight="800" fill="#f8fafc">{j["id"]} ({j["station"]})</text>')
        s2.append(f'<text x="{lc[0]:.1f}" y="{lc[1]+16:.1f}" text-anchor="middle" font-size="12.5" fill="#94a3b8">Top-exit mouth · Latch on +X right</text>')
        for sgn in (-1, +1):
            pc = mxy(X_PEG, j["y"] + sgn * PEG_HALF_SPAN)
            s2.append(f'<circle cx="{pc[0]:.1f}" cy="{pc[1]:.1f}" r="{0.5*PEG_BORE_D*sc2:.1f}" fill="none" stroke="#38bdf8" stroke-width="2" stroke-dasharray="5 3"/>')

    c1p, c1n = mxy(*C1_POS), mxy(*C1_NEG)
    c1cx, c1r = 0.5 * (c1p[0] + c1n[0]), 3.5 * sc2
    s2.append(f'<circle cx="{c1cx:.1f}" cy="{c1p[1]:.1f}" r="{c1r:.1f}" fill="url(#cap-can)" stroke="#475569" stroke-width="2"/>')
    s2.append(f'<path d="M {c1cx+27:.1f} {c1p[1]-56:.1f} A {c1r:.1f} {c1r:.1f} 0 0 1 {c1cx+27:.1f} {c1p[1]+56:.1f}" fill="none" stroke="#cbd5e1" stroke-width="12"/>')
    s2.append(f'<text x="{c1cx-10:.1f}" y="{c1p[1]-4:.1f}" text-anchor="middle" font-size="14.5" font-weight="800" fill="#f8fafc">C1: 47 µF</text>')
    s2.append(f'<text x="{c1cx-10:.1f}" y="{c1p[1]+14:.1f}" text-anchor="middle" font-size="12" fill="#cbd5e1">Fits Ø5–10 mm</text>')
    s2.append(svg_solder_joint(*c1p, 6.0, net="3V3_MIC"))
    s2.append(svg_solder_joint(*c1n, 6.0, net="GND"))
    s2.append(f'<text x="{c1cx - c1r - 12:.1f}" y="{c1p[1]+5:.1f}" text-anchor="end" font-size="15" font-weight="800" fill="#16a34a">+ 3.3V</text>')
    s2.append(f'<text x="{c1cx + c1r + 12:.1f}" y="{c1n[1]+5:.1f}" font-size="15" font-weight="800" fill="#dc2626">− GND</text>')

    c2p, c2n = mxy(*C2_POS), mxy(*C2_NEG)
    c2cx = 0.5 * (c2p[0] + c2n[0])
    s2.append(f'<rect x="{c2p[0]:.1f}" y="{c2p[1]-2.8:.1f}" width="{c2n[0]-c2p[0]:.1f}" height="5.6" fill="url(#metal-lead)" data-metal-lead="1"/>')
    s2.append(f'<ellipse cx="{c2cx:.1f}" cy="{c2p[1]:.1f}" rx="{2.5*sc2:.1f}" ry="{1.2*sc2:.1f}" fill="url(#cer-yellow)" stroke="#854d0e" stroke-width="1.6"/>')
    s2.append(f'<text x="{c2cx:.1f}" y="{c2p[1]+4.0:.1f}" text-anchor="middle" font-size="11" font-weight="800" fill="#422006">104 (0.1µF)</text>')
    s2.append(svg_solder_joint(*c2p, 5.5, net="3V3_MIC"))
    s2.append(svg_solder_joint(*c2n, 5.5, net="GND"))

    s3_l = mxy(S3_PCB_X0, +18.47)
    s2.append(f'<rect x="{s3_l[0]:.1f}" y="{s3_l[1]:.1f}" width="{5.2*sc2:.1f}" height="{(18.47-(-2.8))*sc2:.1f}" fill="#0f172a" stroke="#334155" stroke-width="1.8"/>')
    for idx in range(9):
        py = S3_PIN1_Y - idx * 2.54
        if py < -2.2:
            continue
        pp = mxy(S3_J1_X, py)
        s2.append(f'<circle cx="{pp[0]:.1f}" cy="{pp[1]:.1f}" r="6.8" fill="#d4af37" stroke="#78350f" stroke-width="1.3"/>')
        s2.append(f'<text x="{pp[0]+12:.1f}" y="{pp[1]+4:.1f}" font-size="12" font-weight="700" fill="#f8fafc">P{idx+1} {S3_J1_LABELS[idx]}</text>')

    for key, pnum, ry, val, s3_lbl, z0_net, note in DIRECT_RES:
        if ry < -2.2:
            continue
        cnet = _canonical_net(z0_net)
        pl, pb, ps = mxy(X_DIRECT_L, ry), mxy(-4.15, ry), mxy(S3_J1_X, ry)
        s2.append(svg_direct_resistor(pl[0], pb[0], ps[0], pl[1], val, sc2 * 0.72, net=cnet))
        s2.append(f'<text x="{mxy(-0.5, 0)[0]:.1f}" y="{pl[1]-11:.1f}" font-size="11.5" font-weight="700" fill="#0f172a">{key} ({val}) → {s3_lbl}</text>')

    ry_pd0 = PD_RES[0][2]
    pl0, pb0, ps0 = mxy(X_GND_RIGHT, ry_pd0), mxy(+3.75, ry_pd0), mxy(S3_J1_X, ry_pd0)
    s2.append(svg_direct_resistor(pl0[0], pb0[0], ps0[0], pl0[1], "100 kΩ", sc2 * 0.72, net="I2S0_SD"))
    s2.append(svg_halo_text(pb0[0] - 8.0, pl0[1] - 18.0, "R_PD0 (100kΩ) → G5", "#0f766e", "#e2e8f0", 11.0, "middle", "800", 3.0, net="I2S0_SD"))

    pt2, pb2 = mxy(X_AUX, AUX_MAP["R_PU2_T"][1]), mxy(X_AUX, AUX_MAP["V3V3_2"][1])
    s2.append(f'<line x1="{pt2[0]:.1f}" y1="{pt2[1]:.1f}" x2="{pb2[0]:.1f}" y2="{pb2[1]:.1f}" stroke="url(#metal-lead)" stroke-width="5" data-metal-lead="1"/>')
    s2.append(f'<circle cx="{pt2[0]:.1f}" cy="{0.5*(pt2[1]+pb2[1]):.1f}" r="18" fill="url(#res-blue)" stroke="#1e3a8a" stroke-width="1.8" data-net="J2_LR"/>')
    s2.append(svg_solder_joint(*pt2, 6.0, net="J2_LR"))
    s2.append(svg_solder_joint(*pb2, 6.0, net="3V3_MIC"))
    s2.append(f'<text x="{pt2[0]+22:.1f}" y="{pt2[1]+4:.1f}" font-size="11.5" font-weight="700" fill="#1e3a8a">R_PU2 upright (10kΩ)</text>')
    s2.append(f'<text x="{pb2[0]+22:.1f}" y="{pb2[1]+4:.1f}" font-size="11.5" font-weight="700" fill="#dc2626">V3V3_2 (3.3V)</text>')

    for k_sd in ("SD_J1", "SD_J2"):
        p_sd = mxy(X_AUX, AUX_MAP[k_sd][1])
        s2.append(f'<circle cx="{p_sd[0]:.1f}" cy="{p_sd[1]:.1f}" r="8.5" fill="#fef3c7" stroke="#b45309" stroke-width="2" data-net="I2S0_SD"/>')
        s2.append(svg_solder_joint(*p_sd, 5.8, net="I2S0_SD"))
        s2.append(f'<text x="{p_sd[0]+14:.1f}" y="{p_sd[1]+4:.1f}" font-size="11.5" font-weight="700" fill="#92400e">{k_sd} (I2S0_SD)</text>')

    s2.append('<rect x="1062" y="96" width="272" height="275" rx="8" fill="#ffffff" stroke="#cbd5e1" stroke-width="1.5"/>')
    s2.append(f'<text x="1078" y="124" font-size="13.5" font-weight="800" fill="#0f172a">{REV} DIRECT-LEG NOTES</text>')
    s2.append('<text x="1078" y="150" font-size="12" fill="#334155">1. Drop each 47Ω/10Ω left leg</text>')
    s2.append('<text x="1078" y="168" font-size="12" fill="#334155">   into Z=0 moat (X=-8.20), seat</text>')
    s2.append('<text x="1078" y="186" font-size="12" fill="#334155">   body between cradle ribs.</text>')
    s2.append('<text x="1078" y="212" font-size="12" fill="#334155">2. Stair-step unclipped right</text>')
    s2.append('<text x="1078" y="230" font-size="12" fill="#334155">   leg over the Z=11.05 rest</text>')
    s2.append('<text x="1078" y="248" font-size="12" fill="#334155">   wall straight onto S3 pin.</text>')
    s2.append('<text x="1078" y="274" font-size="12" fill="#334155">3. Optional: slip 8 mm stripped</text>')
    s2.append('<text x="1078" y="292" font-size="12" fill="#334155">   silicone sleeve on bare legs.</text>')
    s2.append('<text x="1078" y="320" font-size="12" font-weight="700" fill="#0f766e">4. R_PD0/1 stagger right on</text>')
    s2.append('<text x="1078" y="338" font-size="12" font-weight="700" fill="#0f766e">   GND bus (X=-0.20) → G5/G10.</text>')
    s2.append("</svg>")

    mac_svg = ARTIFACT_DIR / f"armory_4mic_hub_{rev_slug}_discrete_macro.svg"
    mac_png = ARTIFACT_DIR / f"armory_4mic_hub_{rev_slug}_discrete_macro.png"
    mac_svg.write_text("\n".join(s2), encoding="utf-8")
    cairosvg.svg2png(url=str(mac_svg), write_to=str(mac_png), output_width=1360)
    print(f"Saved View #4 (Macro): {mac_svg.name} + .png")

    # =========================================================================
    # VIEW #5: 2-Panel KiCad-Style Topside + Labeled Flipped Bottom Z=0.45 mm Slice
    # =========================================================================
    W3, H3 = 1560, 960
    sc3 = 6.8
    p1_ox, p1_oy = 420.0, 445.0
    p2_ox, p2_oy = 1140.0, 445.0
    def txy(x, y): return (p1_ox + x * sc3, p1_oy - y * sc3)
    def fxy(x, y): return (p2_ox - x * sc3, p2_oy - y * sc3)

    s3 = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W3} {H3}" width="{W3}" height="{H3}" style="background:#ffffff;font-family:Segoe UI,Arial,sans-serif;">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        f'<text x="34" y="36" font-size="21" font-weight="800" fill="#0f172a">Armory 4-Mic Hub ({REV} Direct-Leg) — 2-Panel Top + Flipped Z=0 BRep Slice (View #5)</text>',
        '<text x="34" y="58" font-size="13" fill="#475569">Panel 1: Topside Direct-Leg Map (+Y UP) · Panel 2: Flipped Bottom Z=0.45 mm Real BRep Slice (Flip Left↔Right Only, +Y Stays UP)</text>',
        '<text x="420" y="92" text-anchor="middle" font-size="15" font-weight="700" fill="#0f172a">PANEL 1: TOPSIDE DIRECT-LEG &amp; GPIO MAP (▲ ANTENNA / CAP BAY)</text>',
        '<text x="1140" y="92" text-anchor="middle" font-size="15" font-weight="700" fill="#0f172a">PANEL 2: FLIPPED UNDERSIDE Z=0 BARE 24 AWG TRACES (LABELED BRep SLICE)</text>',
    ]

    op1 = txy(X_MIN, Y_MAX)
    s3.append(f'<rect x="{op1[0]:.1f}" y="{op1[1]:.1f}" width="{(X_MAX-X_MIN)*sc3:.1f}" height="{(Y_MAX-Y_MIN)*sc3:.1f}" rx="{CORNER_R*sc3:.1f}" fill="#f8fafc" stroke="#0f172a" stroke-width="2"/>')
    for j in JACK_SPECS:
        jp = txy(JACK_POCKET_X0 + 0.2, j["y"] + 0.5 * JACK_BODY_Y)
        s3.append(f'<rect x="{jp[0]:.1f}" y="{jp[1]:.1f}" width="{JACK_BODY_X*sc3:.1f}" height="{JACK_BODY_Y*sc3:.1f}" fill="#e2e8f0" stroke="#334155" stroke-width="1.5"/>')
        jc = txy(JACK_CTR_X, j["y"])
        s3.append(f'<text x="{jc[0]:.1f}" y="{jc[1]-4:.1f}" text-anchor="middle" font-size="13" font-weight="800" fill="#0f172a">{j["id"]} · {j["station"]}</text>')
        s3.append(f'<text x="{jc[0]:.1f}" y="{jc[1]+13:.1f}" text-anchor="middle" font-size="11" fill="#475569">{j["i2s"]} (L/R={j["lr_mode"]})</text>')

    sp1 = txy(S3_PCB_X0, S3_PCB_Y1)
    s3.append(f'<rect x="{sp1[0]:.1f}" y="{sp1[1]:.1f}" width="{28.0*sc3:.1f}" height="{56.87*sc3:.1f}" fill="#dbeafe" stroke="#1d4ed8" stroke-width="1.8"/>')
    sc_txt = txy(S3_CTR_X + 5.5, -3.5)
    s3.append(f'<text x="{sc_txt[0]:.1f}" y="{sc_txt[1]:.1f}" text-anchor="middle" font-size="14" font-weight="800" fill="#1e3a8a">ESP32-S3-N16R8</text>')
    s3.append(f'<text x="{sc_txt[0]:.1f}" y="{sc_txt[1]+18:.1f}" text-anchor="middle" font-size="12" fill="#1e40af">Right-Side Up</text>')
    s3.append(f'<text x="{sc_txt[0]:.1f}" y="{sc_txt[1]+34:.1f}" text-anchor="middle" font-size="12" fill="#1e40af">USB (L) · COM (R)</text>')

    for key, pnum, ry, val, s3_lbl, z0_net, _ in DIRECT_RES:
        cnet = _canonical_net(z0_net)
        pl, ps = txy(X_DIRECT_L, ry), txy(S3_J1_X, ry)
        s3.append(f'<g data-net="{cnet}">')
        s3.append(f'<line x1="{pl[0]:.1f}" y1="{pl[1]:.1f}" x2="{ps[0]:.1f}" y2="{ps[1]:.1f}" stroke="#475569" stroke-width="2.2"/>')
        s3.append(f'<rect x="{pl[0]+4:.1f}" y="{pl[1]-7:.1f}" width="64" height="14" rx="3" fill="#bfdbfe" stroke="#1d4ed8" stroke-width="1"/>')
        s3.append(f'<text x="{pl[0]+36:.1f}" y="{pl[1]+3.5:.1f}" text-anchor="middle" font-size="9.5" font-weight="700" fill="#0f172a">{key} {val}</text>')
        s3.append(f'<circle cx="{ps[0]:.1f}" cy="{ps[1]:.1f}" r="3.8" fill="#1d4ed8"/>')
        s3.append(f'<text x="{ps[0]+7:.1f}" y="{ps[1]+4:.1f}" font-size="11" font-weight="700" fill="#0f172a">{s3_lbl}</text>')
        s3.append('</g>')
    for key, pnum, ry, val, s3_lbl, sig_name in PD_RES:
        pl, ps = txy(X_GND_RIGHT, ry), txy(S3_J1_X, ry)
        s3.append(f'<g data-net="{sig_name}">')
        s3.append(f'<line x1="{pl[0]:.1f}" y1="{pl[1]:.1f}" x2="{ps[0]:.1f}" y2="{ps[1]:.1f}" stroke="#0284c7" stroke-width="2.2"/>')
        s3.append(f'<circle cx="{ps[0]:.1f}" cy="{ps[1]:.1f}" r="3.8" fill="#0284c7"/>')
        s3.append(f'<text x="{ps[0]+7:.1f}" y="{ps[1]+4:.1f}" font-size="11" font-weight="700" fill="#0369a1">{s3_lbl} ({key})</text>')
        s3.append('</g>')
    p22_1 = txy(S3_J1_X, s3_j1_y(22))
    s3.append(f'<g data-net="GND"><circle cx="{p22_1[0]:.1f}" cy="{p22_1[1]:.1f}" r="3.8" fill="#0f172a"/><text x="{p22_1[0]+7:.1f}" y="{p22_1[1]+4:.1f}" font-size="11" font-weight="700" fill="#0f172a">P22 GND</text></g>')

    for key, ry, net, kind, _ in AUX_PINS:
        ap = txy(X_AUX, ry)
        s3.append(f'<g data-net="{_canonical_net(net)}"><circle cx="{ap[0]:.1f}" cy="{ap[1]:.1f}" r="4.0" fill="#fde68a" stroke="#b45309" stroke-width="1.2"/><text x="{ap[0]+7:.1f}" y="{ap[1]+3.5:.1f}" font-size="9.5" font-weight="700" fill="#92400e">{key}</text></g>')

    for (x0, y0), (x1, y1) in z0_segs:
        a, b = fxy(x0, y0), fxy(x1, y1)
        s3.append(f'<line x1="{a[0]:.1f}" y1="{a[1]:.1f}" x2="{b[0]:.1f}" y2="{b[1]:.1f}" stroke="#94a3b8" stroke-width="1.0"/>')
    for idx, w in enumerate(windows):
        p_tl = fxy(w["x1"], w["y1"])
        s3.append(f'<rect x="{p_tl[0]:.1f}" y="{p_tl[1]:.1f}" width="{(w["x1"]-w["x0"])*sc3:.1f}" height="{(w["y1"]-w["y0"])*sc3:.1f}" fill="#fef9c3" fill-opacity="0.55" stroke="#ca8a04" stroke-width="1.4" stroke-dasharray="4 2"/>')
        lbl_p = fxy(WIN_X0 - 2.0, JACK_SPECS[idx]["y"])
        s3.append(f'<text x="{lbl_p[0]+8:.1f}" y="{lbl_p[1]+4:.1f}" font-size="12" font-weight="800" fill="#854d0e">{JACK_SPECS[idx]["id"]}</text>')
    for pnum, dx_p, dy_p, anch in ((8, +6.5, +3.0, "start"), (7, -6.0, -5.5, "end"), (1, -6.0, +10.5, "end"), (2, +6.5, +3.0, "start")):
        px, py = jack_pin_xy(0, pnum)
        fp = fxy(px, py)
        s3.append(svg_halo_text(fp[0] + dx_p, fp[1] + dy_p, f"P{pnum}", "#854d0e", "#ffffff", 8.2, anch, "800", 2.6))

    for net, pts in traces.items():
        col = net_palette.get(net, "#334155")
        cnet = _canonical_net(net)
        d = "M " + " L ".join(f"{fxy(x,y)[0]:.1f},{fxy(x,y)[1]:.1f}" for x, y in pts)
        s3.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" data-net="{cnet}"/>')
    for pname, (px, py), pnet, pdia in all_pins:
        if pnet.startswith("__PEG"):
            continue
        fp = fxy(px, py)
        s3.append(f'<circle cx="{fp[0]:.1f}" cy="{fp[1]:.1f}" r="2.8" fill="#ffffff" stroke="{net_palette.get(pnet, "#334155")}" stroke-width="1.4" data-net="{_canonical_net(pnet)}"/>')

    for lbl, (lx, ly), col, dx_off, dy_off, anch, cnet in (
        ("C1− (GND)", C1_NEG, "#0f172a", -8.0, +3.2, "end", "GND"),
        ("C2− (GND)", C2_NEG, "#0f172a", -8.0, +3.2, "end", "GND"),
        ("C1+ (3.3V)", C1_POS, "#dc2626", +4.0, -7.5, "start", "3V3_MIC"),
        ("R_PD0 (GND)", (X_GND_RIGHT, PD_RES[0][2]), "#0f172a", -8.0, +3.2, "end", "GND"),
        ("R_PD1 (GND)", (X_GND_RIGHT, PD_RES[1][2]), "#0f172a", -8.0, +3.2, "end", "GND"),
        ("GND_POST (stub ↑)", GND_POST_XY, "#0f172a", -8.0, +3.2, "end", "GND"),
    ):
        fp = fxy(lx, ly)
        s3.append(svg_halo_text(fp[0] + dx_off, fp[1] + dy_off, lbl, col, "#ffffff", 8.8, anch, "800", 2.8, net=cnet))

    for key, pnum, ry, val, s3_lbl, z0_net, _ in DIRECT_RES:
        fp = fxy(X_DIRECT_L, ry)
        col = net_palette.get(z0_net, "#334155")
        s3.append(svg_halo_text(fp[0] - 6.5, fp[1] + 3.0, key, col, "#ffffff", 8.6, "end", "800", 2.8, net=_canonical_net(z0_net)))

    for key, ry, net, kind, _ in AUX_PINS:
        fp = fxy(X_AUX, ry)
        short = key.replace("R_PU2_T", "PU2").replace("R_PU4_T", "PU4").replace("V3V3_", "3V").replace("SD_J", "SD")
        col = net_palette.get(net, "#334155")
        s3.append(svg_halo_text(fp[0] - 6.5, fp[1] + 3.0, short, col, "#ffffff", 8.2, "end", "800", 2.6, net=_canonical_net(net)))

    s3_f = fxy(S3_CTR_X + 2.0, -4.0)
    s3.append(f'<text x="{s3_f[0]:.1f}" y="{s3_f[1]-8:.1f}" text-anchor="middle" font-size="13" font-weight="800" fill="#475569">100% SOLID FLOOR</text>')
    s3.append(f'<text x="{s3_f[0]:.1f}" y="{s3_f[1]+10:.1f}" text-anchor="middle" font-size="11.5" fill="#64748b">(S3 Headers Enclosed)</text>')
    s3.append(f'<text x="{s3_f[0]:.1f}" y="{s3_f[1]+26:.1f}" text-anchor="middle" font-size="11.5" fill="#64748b">Color Key: Blk=GND · Red=3.3V</text>')
    s3.append(f'<text x="{s3_f[0]:.1f}" y="{s3_f[1]+42:.1f}" text-anchor="middle" font-size="11.5" fill="#64748b">Org=SCK · Grn=WS · Blu=SD · Prp=L/R</text>')

    s3.append('<rect x="34" y="810" width="1492" height="126" rx="8" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1.5"/>')
    s3.append(f'<text x="54" y="836" font-size="13.5" font-weight="800" fill="#0f172a">T568B DROP PINOUT (All 4 Jacks) &amp; REV {REV} GPIO MAP</text>')
    s3.append('<text x="54" y="860" font-size="12.5" fill="#0f172a">J1 (Smith): WS=G4, SCK=G6, SD=G5 (I2S0 L) · J2 (Rack): WS=G15, SCK=G17, SD=G5 (I2S0 R) · J3 (Legs): WS=G8, SCK=G9, SD=G10 (I2S1 L) · J4 (Fly): WS=G11, SCK=G13, SD=G10 (I2S1 R)</text>')
    s3.append('<text x="54" y="884" font-size="12.5" fill="#0f172a">Z=0 Bus Wire: Jameco 24 AWG bare solid tinned copper (0.51 mm). Solder RJ45 windows quickly (&lt;1 s, 330 °C), verify zero shorts, seal underside with Kapton/vinyl tape.</text>')
    s3.append('<text x="54" y="908" font-size="12.5" font-weight="700" fill="#dc2626">VERIFY BEFORE SOLDERING: Run 5-sec continuity beep on one Honbay jack confirming Pin 1 = -Y inner row, Pin 8 = +Y outer row.</text>')
    s3.append("</svg>")

    bp_svg = ARTIFACT_DIR / f"armory_4mic_hub_{rev_slug}_wiring_blueprint.svg"
    bp_png = ARTIFACT_DIR / f"armory_4mic_hub_{rev_slug}_wiring_blueprint.png"
    bp_svg.write_text("\n".join(s3), encoding="utf-8")
    cairosvg.svg2png(url=str(bp_svg), write_to=str(bp_png), output_width=1560)
    print(f"Saved View #5 (2-Panel BRep): {bp_svg.name} + .png")

    # =========================================================================
    # VIEWS #6 & #7: HD True-to-Life Hand-Soldered Topside & Flipped Underside Z=0
    # (100% Local Deterministic Python via photoreal_bench.py — Zero AI Hallucination)
    # =========================================================================
    _render_photoreal_views(rev_slug, traces, windows)


def _render_photoreal_views(rev_slug: str, traces: dict, windows: list) -> None:
    """Render electrically exact 2200x1920 HD Topside & Flipped Underside Z=0 hand-soldered PNGs."""
    _, _, _, moat_specs = build_z0_netlist()
    WP, HP = 2200, 1920
    SCP = 18.2
    OXP, OYP = WP * 0.50, HP * 0.515

    def ptxy(x: float, y: float) -> tuple[float, float]:
        return (OXP + x * SCP, OYP - y * SCP)

    def pfxy(x: float, y: float) -> tuple[float, float]:
        return (OXP - x * SCP, OYP - y * SCP)

    # --- VIEW #6: TOPSIDE HAND-SOLDERED OPEN BASE ---
    rng = random.Random(20261227)
    st = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WP} {HP}" width="{WP}" height="{HP}">', photoreal_defs("black")]
    st.append('<g filter="url(#sh-case)">')
    for sgn, xw in ((-1, X_MIN), (+1, X_MAX)):
        ex0 = xw - EAR_OUT if sgn < 0 else xw
        p0 = ptxy(ex0, +0.5 * EAR_Y_SPAN)
        st.append(f'<rect x="{p0[0]:.1f}" y="{p0[1]:.1f}" width="{EAR_OUT*SCP:.1f}" height="{EAR_Y_SPAN*SCP:.1f}" rx="{4.5*SCP:.1f}" fill="url(#petg-infill)" stroke="#334155" stroke-width="2.6"/>')
        hc = ptxy(xw + sgn * EAR_HOLE_X_OFF, 0.0)
        st.append(f'<circle cx="{hc[0]:.1f}" cy="{hc[1]:.1f}" r="{0.5*EAR_SCREW_D*SCP + 3:.1f}" fill="#0f1217" stroke="#3b4454" stroke-width="2.2"/>')
        st.append(f'<circle cx="{hc[0]:.1f}" cy="{hc[1]:.1f}" r="{0.5*EAR_SCREW_D*SCP:.1f}" fill="#2b5f7d" stroke="#020617" stroke-width="2.0"/>')
    bp0 = ptxy(X_MIN, Y_MAX)
    st.append(f'<rect x="{bp0[0]:.1f}" y="{bp0[1]:.1f}" width="{(X_MAX-X_MIN)*SCP:.1f}" height="{(Y_MAX-Y_MIN)*SCP:.1f}" rx="{CORNER_R*SCP:.1f}" fill="url(#petg-rim-grad)" stroke="#3f4959" stroke-width="3.0"/>')
    st.append('</g>')

    tx0, ty1 = ptxy(X_IN_MIN - TONGUE_T, Y_IN_MAX + TONGUE_T)
    tw = ((X_IN_MAX + TONGUE_T) - (X_IN_MIN - TONGUE_T)) * SCP
    th = ((Y_IN_MAX + TONGUE_T) - (Y_IN_MIN + 0.2)) * SCP
    st.append(f'<rect x="{tx0:.1f}" y="{ty1:.1f}" width="{tw:.1f}" height="{th:.1f}" rx="8" fill="none" stroke="#475569" stroke-width="4.5" opacity="0.55"/>')
    ip0 = ptxy(X_IN_MIN, Y_IN_MAX)
    st.append(f'<rect x="{ip0[0]:.1f}" y="{ip0[1]:.1f}" width="{(X_IN_MAX-X_IN_MIN)*SCP:.1f}" height="{(Y_IN_MAX-Y_IN_MIN)*SCP:.1f}" fill="url(#petg-infill)" stroke="#090b0f" stroke-width="3.5"/>')
    st.append(f'<rect x="{ip0[0]+4:.1f}" y="{ip0[1]+4:.1f}" width="{(X_IN_MAX-X_IN_MIN)*SCP-8:.1f}" height="24" fill="#000000" opacity="0.32"/>')
    st.append(f'<rect x="{ip0[0]+4:.1f}" y="{ip0[1]+4:.1f}" width="22" height="{(Y_IN_MAX-Y_IN_MIN)*SCP-8:.1f}" fill="#000000" opacity="0.28"/>')
    for ux in (USB_L_X, USB_R_X):
        un0 = ptxy(ux - 0.5 * USB_SLOT_W, Y_IN_MIN + 0.2)
        st.append(f'<rect x="{un0[0]:.1f}" y="{un0[1]:.1f}" width="{USB_SLOT_W*SCP:.1f}" height="{(WALL_Y_BOT + 0.5)*SCP:.1f}" fill="#2b5f7d" stroke="#0f1217" stroke-width="1.6"/>')

    rw_p0 = ptxy(JACK_POCKET_X1, JACK_SPECS[0]["y"] + 0.5 * JACK_POCKET_Y_W + 1.5)
    rw_h = ((JACK_SPECS[0]["y"] + 0.5 * JACK_POCKET_Y_W + 1.5) - (Y_IN_MIN - 0.2)) * SCP
    st.append(f'<rect x="{rw_p0[0]:.1f}" y="{rw_p0[1]:.1f}" width="{1.4*SCP:.1f}" height="{rw_h:.1f}" fill="url(#petg-wall)" stroke="#334155" stroke-width="1.6"/>')
    for ry in get_cradle_rail_ys():
        rp = ptxy(CRADLE_X0, ry + 0.5 * CRADLE_W)
        st.append(f'<rect x="{rp[0]:.1f}" y="{rp[1]:.1f}" width="{(CRADLE_X1-CRADLE_X0)*SCP:.1f}" height="{CRADLE_W*SCP:.1f}" rx="3" fill="#272e3a" stroke="#3b4557" stroke-width="1.2"/>')
    crp = ptxy(-17.05, +37.3)
    st.append(f'<rect x="{crp[0]:.1f}" y="{crp[1]:.1f}" width="{1.10*SCP:.1f}" height="{7.0*SCP:.1f}" rx="3" fill="#272e3a" stroke="#3b4557" stroke-width="1.2"/>')
    s3w = ptxy(S3_POCKET_X0 - 1.40, S3_POCKET_Y1 + 2.50)
    st.append(f'<rect x="{s3w[0]:.1f}" y="{s3w[1]:.1f}" width="{1.40*SCP:.1f}" height="{(S3_POCKET_Y1+2.50-S3_PCB_Y0)*SCP:.1f}" fill="url(#petg-wall)" stroke="#475569" stroke-width="1.8" filter="url(#sh-leg)"/>')
    for bx0, bx1 in ((S3_POCKET_X0 - 1.40, +12.50), (+33.10, S3_POCKET_X1)):
        bsp = ptxy(bx0, S3_POCKET_Y1 + 2.50)
        st.append(f'<rect x="{bsp[0]:.1f}" y="{bsp[1]:.1f}" width="{(bx1-bx0)*SCP:.1f}" height="{2.50*SCP:.1f}" fill="url(#petg-wall)" stroke="#475569" stroke-width="1.5"/>')

    for j in JACK_SPECS:
        jx0, jy1 = ptxy(JACK_POCKET_X0 + 0.2, j["y"] + 0.5 * JACK_BODY_Y)
        jw, jh = JACK_BODY_X * SCP, JACK_BODY_Y * SCP
        st.append('<g filter="url(#sh-comp)">')
        st.append(f'<rect x="{jx0:.1f}" y="{jy1:.1f}" width="{jw:.1f}" height="{jh:.1f}" rx="5" fill="url(#rj45-nylon)" stroke="#334155" stroke-width="2.0"/>')
        st.append(f'<rect x="{jx0+5:.1f}" y="{jy1+5:.1f}" width="{jw-10:.1f}" height="{jh-10:.1f}" rx="3" fill="none" stroke="#3f4857" stroke-width="1.4"/>')
        mx0, my1 = ptxy(JACK_POCKET_X0 + 2.2, j["y"] + 5.85)
        st.append(f'<rect x="{mx0:.1f}" y="{my1:.1f}" width="{11.7*SCP:.1f}" height="{11.7*SCP:.1f}" rx="2" fill="#05070a" stroke="#252c36" stroke-width="1.6"/>')
        lx0, ly1 = ptxy(JACK_POCKET_X0 + 13.7, j["y"] + 3.1)
        st.append(f'<rect x="{lx0:.1f}" y="{ly1:.1f}" width="{2.2*SCP:.1f}" height="{6.2*SCP:.1f}" fill="#05070a"/>')
        lx2, ly2 = ptxy(JACK_POCKET_X0 + 14.9, j["y"] + 1.8)
        st.append(f'<rect x="{lx2:.1f}" y="{ly2:.1f}" width="{1.2*SCP:.1f}" height="{3.6*SCP:.1f}" fill="#05070a"/>')
        for k in range(8):
            gp0 = ptxy(JACK_POCKET_X0 + 2.5, j["y"] - 4.445 + k * 1.27)
            st.append(f'<rect x="{gp0[0]:.1f}" y="{gp0[1]-3.0:.1f}" width="{5.8*SCP:.1f}" height="5.6" rx="2.0" fill="url(#copper-gold)" opacity="0.92"/>')
            st.append(f'<rect x="{gp0[0]+14:.1f}" y="{gp0[1]-1.8:.1f}" width="{3.5*SCP:.1f}" height="1.8" rx="1.0" fill="#fef9c3" opacity="0.72"/>')
        st.append('</g>')
        gx, gy = ptxy(JACK_POCKET_X1 + 0.3, j["y"] + rng.uniform(-2.0, 2.0))
        st.append(f'<ellipse cx="{gx:.1f}" cy="{gy:.1f}" rx="12" ry="44" fill="url(#hot-glue)" transform="rotate({rng.uniform(-4,4):.1f} {gx:.1f} {gy:.1f})"/>')
        gx2, gy2 = ptxy(JACK_CTR_X + 3.0, j["y"] + 0.5 * JACK_BODY_Y + 0.4)
        st.append(f'<ellipse cx="{gx2:.1f}" cy="{gy2:.1f}" rx="34" ry="8" fill="url(#hot-glue)"/>')

    for _, ry, _, _, _ in AUX_PINS:
        hp = ptxy(X_AUX, ry)
        st.append(f'<circle cx="{hp[0]:.1f}" cy="{hp[1]:.1f}" r="15.5" fill="#090b0f" stroke="#334155" stroke-width="1.5"/>')
    for _, _, ry, _, _, _, _ in DIRECT_RES:
        hp = ptxy(X_DIRECT_L, ry)
        st.append(f'<circle cx="{hp[0]:.1f}" cy="{hp[1]:.1f}" r="14.5" fill="#090b0f" stroke="#334155" stroke-width="1.5"/>')
    for _, _, ry, _, _, _ in PD_RES:
        hp = ptxy(X_GND_RIGHT, ry)
        st.append(f'<circle cx="{hp[0]:.1f}" cy="{hp[1]:.1f}" r="14.5" fill="#090b0f" stroke="#334155" stroke-width="1.5"/>')
    for xy_h in (C1_POS, C1_NEG, C2_POS, C2_NEG, GND_POST_XY):
        hp = ptxy(*xy_h)
        st.append(f'<circle cx="{hp[0]:.1f}" cy="{hp[1]:.1f}" r="14.5" fill="#090b0f" stroke="#334155" stroke-width="1.5"/>')

    c1p, c1n = ptxy(*C1_POS), ptxy(*C1_NEG)
    c1_cx, c1_cy, c1_r = 0.5 * (c1p[0] + c1n[0]) + 2.0, c1p[1] - 1.5, 3.5 * SCP
    st.append('<g filter="url(#sh-comp)">')
    st.append(f'<circle cx="{c1_cx:.1f}" cy="{c1_cy:.1f}" r="{c1_r:.1f}" fill="url(#elec-cap-top)" stroke="#334155" stroke-width="2.0"/>')
    st.append(f'<path d="M {c1_cx + c1_r*0.74:.1f} {c1_cy - c1_r*0.64:.1f} A {c1_r:.1f} {c1_r:.1f} 0 0 1 {c1_cx + c1_r*0.74:.1f} {c1_cy + c1_r*0.64:.1f}" fill="none" stroke="#e2e8f0" stroke-width="13"/>')
    st.append(f'<circle cx="{c1_cx:.1f}" cy="{c1_cy:.1f}" r="{c1_r*0.74:.1f}" fill="url(#elec-vent)" stroke="#475569" stroke-width="1.5"/>')
    st.append(f'<line x1="{c1_cx-24:.1f}" y1="{c1_cy:.1f}" x2="{c1_cx+24:.1f}" y2="{c1_cy:.1f}" stroke="#64748b" stroke-width="2.0"/>')
    st.append(f'<line x1="{c1_cx:.1f}" y1="{c1_cy-24:.1f}" x2="{c1_cx:.1f}" y2="{c1_cy+24:.1f}" stroke="#64748b" stroke-width="2.0"/>')
    st.append(f'<text x="{c1_cx-2:.1f}" y="{c1_cy-10:.1f}" text-anchor="middle" font-family="Arial" font-size="14" font-weight="800" fill="#1e293b" opacity="0.65">47µF</text>')
    st.append(f'<text x="{c1_cx-2:.1f}" y="{c1_cy+18:.1f}" text-anchor="middle" font-family="Arial" font-size="12" font-weight="700" fill="#1e293b" opacity="0.58">25V</text>')
    st.append('</g>')

    c2p, c2n = ptxy(*C2_POS), ptxy(*C2_NEG)
    c2_cx = 0.5 * (c2p[0] + c2n[0])
    st.append(svg_organic_bare_lead([c2p, (c2_cx - 22, c2p[1] - 2), (c2_cx + 22, c2n[1] + 2), c2n], width=6.2))
    st.append(f'<g filter="url(#sh-comp)" transform="rotate(-3 {c2_cx:.1f} {c2p[1]:.1f})">')
    st.append(f'<ellipse cx="{c2_cx:.1f}" cy="{c2p[1]:.1f}" rx="{2.55*SCP:.1f}" ry="{1.25*SCP:.1f}" fill="url(#cer-104)" stroke="#78350f" stroke-width="1.5"/>')
    st.append(f'<ellipse cx="{c2_cx-12:.1f}" cy="{c2p[1]-7:.1f}" rx="18" ry="5" fill="#fef9c3" opacity="0.48"/>')
    st.append(f'<text x="{c2_cx:.1f}" y="{c2p[1]+6:.1f}" text-anchor="middle" font-family="Consolas,monospace" font-size="18" font-weight="800" fill="#451a03" opacity="0.78">104</text>')
    st.append('</g>')

    sp0 = ptxy(S3_PCB_X0, S3_PCB_Y1)
    st.append('<g filter="url(#sh-comp)">')
    st.append(f'<rect x="{sp0[0]:.1f}" y="{sp0[1]:.1f}" width="{28.00*SCP:.1f}" height="{56.87*SCP:.1f}" rx="6" fill="#12161d" stroke="#2d3646" stroke-width="2.2"/>')
    ap0 = ptxy(S3_CTR_X - 9.0, S3_ANT_Y1)
    st.append(f'<rect x="{ap0[0]:.1f}" y="{ap0[1]:.1f}" width="{18.0*SCP:.1f}" height="{6.14*SCP:.1f}" rx="3" fill="#19202a" stroke="#334155" stroke-width="1.5"/>')
    ax, ay = ptxy(S3_CTR_X - 7.4, S3_PCB_Y1 + 1.1)
    ant_pts = [(ax, ay), (ax, ay - 75), (ax + 48, ay - 75), (ax + 48, ay - 18), (ax + 102, ay - 18), (ax + 102, ay - 75), (ax + 160, ay - 75), (ax + 160, ay - 18), (ax + 215, ay - 18), (ax + 215, ay - 75), (ax + 265, ay - 75)]
    st.append('<path d="M ' + " L ".join(f"{x:.1f},{y:.1f}" for x, y in ant_pts) + '" fill="none" stroke="#d4af37" stroke-width="7.5" stroke-linecap="square" opacity="0.88"/>')
    sh0 = ptxy(S3_CTR_X - 8.32, S3_PCB_Y1 - 0.8)
    st.append(f'<rect x="{sh0[0]:.1f}" y="{sh0[1]:.1f}" width="{16.64*SCP:.1f}" height="{19.26*SCP:.1f}" rx="5" fill="url(#wroom-metal)" stroke="#475569" stroke-width="2.2"/>')
    shc = ptxy(S3_CTR_X, S3_PCB_Y1 - 10.4)
    st.append(f'<text x="{shc[0]:.1f}" y="{shc[1]-36:.1f}" text-anchor="middle" font-family="Segoe UI,Arial" font-size="22" font-weight="800" fill="#334155" opacity="0.82">ESP32-S3</text>')
    st.append(f'<text x="{shc[0]:.1f}" y="{shc[1]-8:.1f}" text-anchor="middle" font-family="Consolas,monospace" font-size="16" font-weight="700" fill="#475569" opacity="0.78">WROOM-1-N16R8</text>')
    st.append(f'<text x="{shc[0]:.1f}" y="{shc[1]+20:.1f}" text-anchor="middle" font-family="Consolas,monospace" font-size="13" fill="#64748b" opacity="0.72">2.4GHz Wi-Fi / BLE 5</text>')
    for b_lbl, by_mm in (("RST", -23.5), ("BOOT", -29.0)):
        bc = ptxy(S3_CTR_X + 4.8, S3_PCB_Y1 + by_mm)
        st.append(f'<rect x="{bc[0]-22:.1f}" y="{bc[1]-18:.1f}" width="44" height="36" rx="4" fill="#cbd5e1" stroke="#475569" stroke-width="1.6"/>')
        st.append(f'<circle cx="{bc[0]:.1f}" cy="{bc[1]:.1f}" r="11" fill="#1e293b" stroke="#0f172a" stroke-width="1.5"/>')
        st.append(f'<text x="{bc[0]+30:.1f}" y="{bc[1]+5:.1f}" font-family="Consolas,monospace" font-size="14" font-weight="700" fill="#cbd5e1" opacity="0.82">{b_lbl}</text>')
    rlc = ptxy(*RGB_LED_XY)
    st.append(f'<rect x="{rlc[0]-20:.1f}" y="{rlc[1]-20:.1f}" width="40" height="40" rx="3" fill="#f8fafc" stroke="#94a3b8" stroke-width="1.6"/>')
    st.append(f'<circle cx="{rlc[0]:.1f}" cy="{rlc[1]:.1f}" r="13.5" fill="url(#rgb-led-lens)" stroke="#cbd5e1" stroke-width="1.2"/>')
    for ulbl, ux in (("USB", USB_L_X), ("COM", USB_R_X)):
        uc0 = ptxy(ux - 4.45, S3_PCB_Y0 + 7.4)
        st.append(f'<rect x="{uc0[0]:.1f}" y="{uc0[1]:.1f}" width="{8.90*SCP:.1f}" height="{8.6*SCP:.1f}" rx="4" fill="url(#usb-metal)" stroke="#334155" stroke-width="2.0"/>')
        ucc = ptxy(ux, S3_PCB_Y0 + 10.6)
        st.append(f'<text x="{ucc[0]:.1f}" y="{ucc[1]:.1f}" text-anchor="middle" font-family="Consolas,monospace" font-size="16" font-weight="800" fill="#e2e8f0" opacity="0.82">{ulbl}</text>')
    active_j1_set = {1, 4, 5, 6, 8, 10, 12, 15, 16, 17, 19, 22}
    for idx in range(22):
        pnum = idx + 1
        py = S3_PIN1_Y - idx * 2.54
        pl, pr = ptxy(S3_J1_X, py), ptxy(S3_J3_X, py)
        st.append(f'<text x="{pl[0]+22:.1f}" y="{pl[1]+5:.1f}" font-family="Consolas,monospace" font-size="12.5" font-weight="700" fill="#e2e8f0" opacity="0.72">{S3_J1_LABELS[idx].replace("*", "")}</text>')
        st.append(f'<circle cx="{pr[0]:.1f}" cy="{pr[1]:.1f}" r="12.5" fill="url(#gold-pin)" stroke="#78350f" stroke-width="1.2"/><rect x="{pr[0]-4.2:.1f}" y="{pr[1]-4.2:.1f}" width="8.4" height="8.4" fill="#fef08a" stroke="#854d0e" stroke-width="0.8"/>')
        st.append(f'<circle cx="{pl[0]:.1f}" cy="{pl[1]:.1f}" r="12.8" fill="url(#gold-pin)" stroke="#78350f" stroke-width="1.2"/>')
        if pnum not in active_j1_set:
            st.append(f'<rect x="{pl[0]-4.2:.1f}" y="{pl[1]-4.2:.1f}" width="8.4" height="8.4" fill="#fef08a" stroke="#854d0e" stroke-width="0.8"/>')
    for gx_mm, gy_mm in ((S3_PCB_X0 + 1.5, S3_PCB_Y1 + 0.6), (S3_PCB_X1 - 1.5, S3_PCB_Y1 + 0.6)):
        gpc = ptxy(gx_mm, gy_mm)
        st.append(f'<ellipse cx="{gpc[0]:.1f}" cy="{gpc[1]:.1f}" rx="26" ry="15" fill="url(#hot-glue)"/>')
    st.append('</g>')

    rest_wall_x = ptxy(S3_POCKET_X0 - 0.70, 0)[0]
    for _, _, ry, val, _, _, _ in DIRECT_RES:
        pl, pb, ps = ptxy(X_DIRECT_L, ry), ptxy(-4.15, ry), ptxy(S3_J1_X, ry)
        st.append(svg_photoreal_resistor_h(pl[0], pb[0], ps[0], pl[1], val, SCP, rng, rest_wall_x))
        st.append(svg_solder_blob(ps[0], ps[1], 16.5, 14.5, rot=rng.uniform(-12, 12)))
    for _, _, ry, val, _, _ in PD_RES:
        pl, pb, ps = ptxy(X_GND_RIGHT, ry), ptxy(+3.75, ry), ptxy(S3_J1_X, ry)
        st.append(svg_photoreal_resistor_h(pl[0], pb[0], ps[0], pl[1], val, SCP, rng, rest_wall_x))

    gp, p22 = ptxy(*GND_POST_XY), ptxy(S3_J1_X, s3_j1_y(22))
    st.append(svg_organic_bare_lead([gp, (gp[0] + 45, gp[1] + 24), (gp[0] + 108, p22[1] + 6), (p22[0] - 28, p22[1] - 3), p22], width=8.6))
    st.append(svg_solder_blob(p22[0], p22[1], 18.0, 15.5, rot=8.0))
    for k_stub in ("SD_J1", "V3V3_2", "SD_J2", "V3V3_3", "SD_J3", "V3V3_4", "SD_J4"):
        spx = ptxy(X_AUX, AUX_MAP[k_stub][1])
        st.append(svg_organic_bare_lead([spx, (spx[0] + rng.uniform(-3, 4), spx[1] + rng.uniform(-4, 4))], width=8.4))
    for r_top, r_bot in (("R_PU2_T", "V3V3_2"), ("R_PU4_T", "V3V3_4")):
        pt, pb = ptxy(X_AUX, AUX_MAP[r_top][1]), ptxy(X_AUX, AUX_MAP[r_bot][1])
        mx, my = pt[0] - 8.0, 0.5 * (pt[1] + pb[1])
        # Authentic slightly-tilted upright 10 kOhm hairpin resistor (visible blue barrel + 5-band stripes + shiny top hairpin arch!)
        st.append(f'<g filter="url(#sh-comp)" transform="rotate(-14 {mx:.1f} {my:.1f})">')
        st.append(f'<rect x="{mx-19:.1f}" y="{my-30:.1f}" width="38" height="58" rx="16" fill="url(#res-body-blue)" stroke="#0f172a" stroke-width="1.6"/>')
        # 5-band 10 kOhm stripes (Brn-Blk-Blk-Red-Brn) clearly visible on tilted upright barrel!
        for b_off, b_col in ((-18, "#78350f"), (-9, "#09090b"), (0, "#09090b"), (9, "#dc2626"), (18, "#78350f")):
            st.append(f'<rect x="{mx-17.5:.1f}" y="{my + b_off:.1f}" width="35" height="5.5" rx="1" fill="{b_col}" opacity="0.92"/>')
        st.append(f'<rect x="{mx-11:.1f}" y="{my-24:.1f}" width="7" height="46" rx="3.5" fill="#ffffff" opacity="0.34"/>')
        st.append('</g>')
        # Shiny bare steel hairpin top arch emerging from top of upright body and diving cleanly into purple R_PU2_T / R_PU4_T bore + bottom leg onto V3V3 stub!
        st.append(svg_organic_bare_lead([pt, (mx - 3, my - 26), (mx + 6, my + 24), pb], width=7.2))
        st.append(svg_solder_blob(pb[0], pb[1], 14.5, 13.5, rot=rng.uniform(-15, 15)))

    p_rrc, p_v2, p_v3, p_v4 = ptxy(X_DIRECT_L, DIRECT_MAP["R_RC"][2]), ptxy(X_AUX, AUX_MAP["V3V3_2"][1]), ptxy(X_AUX, AUX_MAP["V3V3_3"][1]), ptxy(X_AUX, AUX_MAP["V3V3_4"][1])
    st.append(svg_silicone_cable_organic([p_rrc, (p_rrc[0] - 58, p_rrc[1] + 8), (p_v2[0] + 46, p_v2[1] - 24), p_v2, (p_v2[0] + 44, p_v2[1] + 95), (p_v3[0] + 48, p_v3[1] - 110), p_v3, (p_v3[0] + 42, p_v3[1] + 95), (p_v4[0] + 38, p_v4[1] - 72), p_v4], "#dc2626", "#7f1d1d", "#fca5a5", 17.5, [p_rrc, p_v2, p_v3, p_v4]))
    p_sd1, p_sd2, p_g5 = ptxy(X_AUX, AUX_MAP["SD_J1"][1]), ptxy(X_AUX, AUX_MAP["SD_J2"][1]), ptxy(S3_J1_X, s3_j1_y(5))
    st.append(svg_silicone_cable_organic([p_sd1, (p_sd1[0] + 62, p_sd1[1] + 22), (p_sd1[0] + 74, p_sd1[1] + 150), (p_sd2[0] + 54, p_sd2[1] - 48), p_sd2, (p_sd2[0] + 88, p_sd2[1] + 28), ptxy(-6.0, +4.8), ptxy(+2.0, +5.8), p_g5], "#2563eb", "#1e3a8a", "#93c5fd", 17.0, [p_sd1, p_sd2, p_g5]))
    p_sd3, p_sd4, p_g10 = ptxy(X_AUX, AUX_MAP["SD_J3"][1]), ptxy(X_AUX, AUX_MAP["SD_J4"][1]), ptxy(S3_J1_X, s3_j1_y(16))
    st.append(svg_silicone_cable_organic([p_sd3, (p_sd3[0] + 56, p_sd3[1] + 38), (p_sd4[0] + 66, p_sd4[1] - 96), p_sd4, (p_sd4[0] + 92, p_sd4[1] - 12), ptxy(-5.8, -22.2), ptxy(+2.4, -21.0), p_g10], "#0284c7", "#0c4a6e", "#7dd3fc", 17.0, [p_sd3, p_sd4, p_g10]))
    for pts_j, rxs, rys in ((p_rrc, 16.5, 14.5), (p_v2, 17.5, 16.0), (p_v3, 16.0, 14.5), (p_v4, 17.0, 15.5), (p_sd1, 15.5, 14.0), (p_sd2, 17.0, 15.5), (p_g5, 19.5, 17.0), (p_sd3, 15.5, 14.0), (p_sd4, 17.0, 15.5), (p_g10, 19.5, 17.0)):
        st.append(svg_solder_blob(pts_j[0], pts_j[1], rxs, rys, rot=rng.uniform(-18, 18)))
    st.append(f'<rect x="34" y="{HP-66}" width="{WP-68}" height="46" rx="8" fill="#0f172a" fill-opacity="0.80"/>')
    st.append(f'<text x="{WP*0.5:.1f}" y="{HP-37}" text-anchor="middle" font-family="Segoe UI,Arial,sans-serif" font-size="21" font-weight="700" fill="#f1f5f9">Armory 4-Mic Hub (Rev {REV}) — True-to-Life Hand-Soldered Topside (Black PETG · 100% Electrically Exact · 1 Red + 2 Blue Continuous Silicone Wires)</text></svg>')

    top_png = ARTIFACT_DIR / f"armory_4mic_hub_{rev_slug}_photoreal_top.png"
    composite_photoreal_png("\n".join(st), top_png, width=WP, height=HP, bg_seed=42, grain_seed=101)
    print(f"Saved View #6 (HD Hand-Soldered Top): {top_png.name}")

    # --- VIEW #7: FLIPPED UNDERSIDE Z=0 HAND-SOLDERED (BEFORE KAPTON TAPE) ---
    rng_b = random.Random(20261228)
    sb = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WP} {HP}" width="{WP}" height="{HP}">', photoreal_defs("black")]
    sb.append('<g filter="url(#sh-case)">')
    for sgn, xw in ((-1, X_MIN), (+1, X_MAX)):
        ex_max = -(xw - EAR_OUT if sgn < 0 else xw)
        ex_min = ex_max - EAR_OUT
        p0 = (OXP + ex_min * SCP, OYP - (0.5 * EAR_Y_SPAN) * SCP)
        sb.append(f'<rect x="{p0[0]:.1f}" y="{p0[1]:.1f}" width="{EAR_OUT*SCP:.1f}" height="{EAR_Y_SPAN*SCP:.1f}" rx="{4.5*SCP:.1f}" fill="url(#pei-black)" stroke="#334155" stroke-width="2.6"/>')
        hc = pfxy(xw + sgn * EAR_HOLE_X_OFF, 0.0)
        sb.append(f'<circle cx="{hc[0]:.1f}" cy="{hc[1]:.1f}" r="{0.5*EAR_SCREW_D*SCP:.1f}" fill="#2b5f7d" stroke="#020617" stroke-width="2.2"/>')
    bp_b = pfxy(X_MAX, Y_MAX)
    sb.append(f'<rect x="{bp_b[0]:.1f}" y="{bp_b[1]:.1f}" width="{(X_MAX-X_MIN)*SCP:.1f}" height="{(Y_MAX-Y_MIN)*SCP:.1f}" rx="{CORNER_R*SCP:.1f}" fill="url(#pei-black)" stroke="#3b4554" stroke-width="3.2"/>')
    sb.append('</g>')
    sb.append(f'<rect x="{bp_b[0]+12:.1f}" y="{bp_b[1]+12:.1f}" width="{(X_MAX-X_MIN)*SCP-24:.1f}" height="{(Y_MAX-Y_MIN)*SCP-24:.1f}" rx="{(CORNER_R-0.6)*SCP:.1f}" fill="none" stroke="#334155" stroke-width="1.6" opacity="0.65"/>')
    for w in windows:
        p_tl = pfxy(w["x1"], w["y1"])
        ww, wh = (w["x1"] - w["x0"]) * SCP, (w["y1"] - w["y0"]) * SCP
        sb.append(f'<rect x="{p_tl[0]:.1f}" y="{p_tl[1]:.1f}" width="{ww:.1f}" height="{wh:.1f}" rx="4" fill="#090c11" stroke="#334155" stroke-width="2.2"/>')
        sb.append(f'<rect x="{p_tl[0]+5:.1f}" y="{p_tl[1]+5:.1f}" width="{ww-10:.1f}" height="{wh-10:.1f}" rx="2" fill="#12161d" stroke="#020617" stroke-width="1.5"/>')
    for j in JACK_SPECS:
        for sgn in (-1.0, +1.0):
            pg = pfxy(X_PEG, j["y"] + sgn * PEG_HALF_SPAN)
            sb.append(f'<circle cx="{pg[0]:.1f}" cy="{pg[1]:.1f}" r="{0.5*PEG_BORE_D*SCP:.1f}" fill="#05070a" stroke="#334155" stroke-width="1.8"/>')
            sb.append(f'<circle cx="{pg[0]:.1f}" cy="{pg[1]:.1f}" r="{0.5*2.75*SCP:.1f}" fill="#262d38" stroke="#0f172a" stroke-width="1.4"/>')
    for pts in traces.values():
        spts = [pfxy(x, y) for x, y in pts]
        d = "M " + " L ".join(f"{x:.1f},{y:.1f}" for x, y in spts)
        sb.append(f'<path d="{d}" fill="none" stroke="#334155" stroke-width="{CHANNEL_W*SCP + 3.2:.1f}" stroke-linecap="round" stroke-linejoin="round" opacity="0.72"/>')
        sb.append(f'<path d="{d}" fill="none" stroke="#06080c" stroke-width="{CHANNEL_W*SCP:.1f}" stroke-linecap="round" stroke-linejoin="round"/>')
    for m in moat_specs:
        mp = pfxy(m["x"], m["y"])
        if not m.get("no_moat"):
            sb.append(f'<circle cx="{mp[0]:.1f}" cy="{mp[1]:.1f}" r="{0.5*MOAT_DIA*SCP:.1f}" fill="#05070a" stroke="#334155" stroke-width="1.8"/>')
        sb.append(f'<circle cx="{mp[0]:.1f}" cy="{mp[1]:.1f}" r="{0.5*m["bore_d"]*SCP:.1f}" fill="#020408"/>')
    for pts in traces.values():
        wpts = []
        for k, (x, y) in enumerate(pts):
            sx_p, sy_p = pfxy(x, y)
            if 0 < k < len(pts) - 1:
                sx_p += rng_b.uniform(-1.2, 1.2)
                sy_p += rng_b.uniform(-1.2, 1.2)
            wpts.append((sx_p, sy_p))
        sb.append(svg_organic_bare_lead(wpts, width=9.4, tension=0.22, shadow=False))
    for idx in range(4):
        for pnum in range(1, 9):
            fp = pfxy(*jack_pin_xy(idx, pnum))
            sb.append(svg_solder_blob(fp[0], fp[1], 13.8, 12.2, rot=rng_b.uniform(-15, 15), flux=True))
            sb.append(f'<circle cx="{fp[0]:.1f}" cy="{fp[1]:.1f}" r="3.4" fill="#e2e8f0" stroke="#64748b" stroke-width="0.8"/>')
    for m in moat_specs:
        if m.get("no_moat"):
            continue
        mp = pfxy(m["x"], m["y"])
        sb.append(svg_solder_blob(mp[0], mp[1], 16.5, 15.0, rot=rng_b.uniform(-20, 20), flux=True))
        sb.append(f'<circle cx="{mp[0]:.1f}" cy="{mp[1]:.1f}" r="4.2" fill="#f8fafc" stroke="#475569" stroke-width="1.0"/>')
    sb.append(f'<rect x="34" y="{HP-66}" width="{WP-68}" height="46" rx="8" fill="#0f172a" fill-opacity="0.80"/>')
    sb.append(f'<text x="{WP*0.5:.1f}" y="{HP-37}" text-anchor="middle" font-family="Segoe UI,Arial,sans-serif" font-size="21" font-weight="700" fill="#f1f5f9">Armory 4-Mic Hub (Rev {REV}) — True-to-Life Flipped Underside Z=0 (19 Bare 24 AWG Copper Traces · Ready for Kapton Tape)</text></svg>')

    bot_png = ARTIFACT_DIR / f"armory_4mic_hub_{rev_slug}_photoreal_bottom.png"
    composite_photoreal_png("\n".join(sb), bot_png, width=WP, height=HP, bg_seed=99, grain_seed=202)
    print(f"Saved View #7 (HD Hand-Soldered Bottom): {bot_png.name}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--render-svgs", action="store_true", help="Render Gate 5 DRC 42 SVGs + PNGs (run ONLY after Gate 4 passes)")
    args = ap.parse_args()
    if args.render_svgs:
        render_drc42_svgs_and_pngs()
    else:
        build_cad()
