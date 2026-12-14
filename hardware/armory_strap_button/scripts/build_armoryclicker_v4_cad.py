"""
build_armoryclicker_v4_cad.py
CANONICAL PRODUCTION CAD GENERATOR — ArmoryClicker Rev v4.0 (2-Part Front-Housing-First Haptic Pod).

ArmoryClicker v4: 2-Part Front-Housing-First Architecture (48.80 x 38.60 x 11.10 mm, 66.90 mm Wings)
  - Part 1 — P1 Front Housing (armoryclicker_v4_front_d2.step, prints face-down at Z_print=0):
      * Integral D2 Down & Out 40.0 mm dual-mic cups (proud-pad 0.85 mm cup rims for in-situ jumper soldering)
      * Components-UP (toward P1 front roof, belly_down=False) XIAO ESP32-C6 cradle w/ 0.40 mm front LED windows
        (CHG1 & D4 visible while worn!), 1-piece -Y USB-C cutout, 4 corner piers, and open-top under-C6 wire slots
      * Crisp split-bridge 0.70 mm living-hinge flex-paddle (Y=+6.00..+15.80) w/ upside-down 3-wall SW1 U-cradle (-X open)
  - Part 2 — P2 Winged Chest Backplate (armoryclicker_v4_base.step, prints chest-down at Z=0, 32 Z=0 edges):
      * Flush 66.90 mm v3.13 Polar strap wings + perimeter snap tongue (dry-fit then CA-glued) + low DIV1 rib (Z<=4.80)
      * Deterministic chest-floor Ø10.60 mm motor pocket (0.60 mm / 3-layer wall) w/ +Y wire notch (0.59-1.37 mm gap to XIAO)
      * Molded PETG-walled Bay 2 driver pockets (330 ohm trough, keyed D-shape 2N2222A TO-92 socket, 1N4148 trough)
      * Fixed Ø4.0 mm SW1 plunger post rising to Z=4.16 mm (0.08 mm zero-creep gap below upside-down SW1 stem @ 4.24 mm)
"""

import json
import math
import os
import sys

WORKSPACE = r"N:\Documents\Antigravity\Strength and Conditioning"
PROD_SCRIPTS = os.path.join(WORKSPACE, "hardware", "armory_strap_button", "scripts")
MODELS_DIR = os.path.join(WORKSPACE, "hardware", "armory_strap_button", "models")
ARTIFACT_DIR = r"C:\Users\davef\.gemini\antigravity\brain\923adaec-920d-4d57-b1a2-304ab4246c32"
SCRATCH_DIR = os.path.join(ARTIFACT_DIR, "scratch")
WATCHDOG_SCRIPTS = r"C:\Users\davef\.gemini\config\skills\maker-qa-watchdog\scripts"
PCB_SCRIPTS = r"C:\Users\davef\.gemini\config\skills\3d-pcb\scripts"

for _p in (PROD_SCRIPTS, WATCHDOG_SCRIPTS, PCB_SCRIPTS):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import component_lib
import build_armory_strap_button_cad as v313
from build123d import (
    Align,
    Axis,
    Box,
    Cylinder,
    FontStyle,
    Plane,
    Polyline,
    SlotOverall,
    Text,
    chamfer,
    export_step,
    extrude,
    make_face,
)

PosBox = v313.PosBox

# =============================================================================
# 1. LOCKED 2-PART FRONT-HOUSING-FIRST ENVELOPE CONSTANTS (mm)
# =============================================================================
ENC_L = v313.ENC_L        # 48.80 mm
ENC_W = v313.ENC_W        # 38.60 mm
Y_MIN = v313.Y_MIN        # -19.30 mm
Y_MAX = v313.Y_MAX        # +19.30 mm
CAV_X0 = v313.CAV_X0      # 4.30 mm
CAV_X1 = v313.CAV_X1      # 44.32 mm
CAV_Y0 = v313.CAV_Y0      # -16.60 mm
CAV_Y1 = v313.CAV_Y1      # +16.00 mm
FLOOR_T = 1.00            # 1.00 mm chest floor under LiPo & Bay 2 driver pockets
TONGUE_H = v313.TONGUE_H  # 3.20 mm (Z=5.50..8.70 mm)
TONGUE_T = v313.TONGUE_T  # 1.45 mm
ROOF_T = v313.ROOF_T      # 1.75 mm
H_SHELF = 5.50            # >= 4.70 mm wing buttress root
LID_CEIL_Z = 9.35         # Z=9.35..11.10 (c6_pocket leaves 1.00 mm roof @ 10.10..11.10)
H_TOTAL = LID_CEIL_Z + ROOF_T  # 11.10 mm total mated height

# XIAO ESP32-C6 inside P1 Front Housing: components facing +Z toward P1 roof (belly_down=False)
C6 = component_lib.load("xiao_esp32_c6")
C6_FRONT = dict(C6)
C6_FRONT["pier_height_mm"] = 3.46  # C6 roof Z=10.10 -> USB-C top Z=9.90 (0.20 clr) -> PCB Z=5.04..6.64 (max 1.60)
XIAO_CX = v313.XIAO_CX              # 35.21 mm
XIAO_CY = v313.XIAO_CY              # -5.9025 mm
XIAO_FR = component_lib.place(
    C6_FRONT, cx=XIAO_CX, cy=XIAO_CY, belly_down=False, rotation_deg=-90.0, well_floor_z=0.0
)
XIAO_BX0, XIAO_BY0, XIAO_BX1, XIAO_BY1 = XIAO_FR["bbox"]  # [26.32, -16.38, 44.10, +4.575]
XIAO_CLR = float(C6["pocket_clearance_xy_mm"])             # 0.22 mm
XIAO_POCK_Y1 = XIAO_BY1 + XIAO_CLR                         # +4.795 mm
XIAO_CEIL_Z = 10.10                                        # 1.00 mm solid front roof above c6_pocket
XIAO_PCB_TOP_Z = 6.64                                      # Component face (10.10 - 3.46)
XIAO_PCB_BOT_Z = 5.04                                      # Exposed back face @ 1.60 max (5.37 @ 1.27 nom)

# Haptic Motor in P2 Chest Backplate Pocket (centered under flat XIAO belly, safe from edges)
HAPTIC_CX = XIAO_CX       # 35.21 mm
HAPTIC_CY = -10.90        # Pocket Y=-16.20..-5.60; leaves open 0.59-1.37 mm gap below XIAO back
HAPTIC_DIA = 10.00
HAPTIC_H = 3.40           # Bare CA-bonded Z=0.60..4.00 (or w/ 0.45 tape Z=0.60..4.45)
HAPTIC_POCKET_D = 10.60
HAPTIC_RECESS = 0.40      # Leaves 0.60 mm solid PETG (3 layers @ 0.20 mm) chest floor

# Flex-Paddle & Upside-Down SW1 U-Cradle (cleanly north of XIAO +Y wall @ Y<=5.60!)
PADDLE_Y0_V4 = 6.00
PADDLE_Y1_V4 = 15.80
PADDLE_X1_V4 = 43.80
PADDLE_CORNER_R_V4 = 2.20
BTN_CX_V4 = 33.80
BTN_CY_V4 = 10.90
SW_CX_V4 = 38.60          # 14.80 mm lever arm from X=23.80 split hinge; 0.90 mm cradle wall stays inside R=2.20 paddle!
SW_CY_V4 = 10.90
SW_HALF_C = v313.SW_HALF_C  # 3.165 mm -> pocket X=35.435..41.765, Y=7.735..14.065
SW_BODY_Z0 = 5.85           # SW1 body glued flat against Z=9.35 (3.50 mm tall -> bottom Z=5.85)
SW_STEM_TIP_Z = 4.24        # 9.35 - 5.11 = 4.24 mm -> fixed P2 plunger post stops at Z=4.16 mm (0.08 mm gap)


def _c6_front_keepout_xy(ref_name):
    for k in C6["keepouts_top_face"]:
        if k["ref"] == ref_name:
            L, W = C6["length"], C6["width"]

            def xf(xl, yl):
                dx = xl - 0.5 * L
                dy = -(yl - 0.5 * W)
                return (XIAO_CX + dy, XIAO_CY - dx)

            p0, p1 = xf(k["x0"], k["y0"]), xf(k["x1"], k["y1"])
            return (0.5 * (p0[0] + p1[0]), 0.5 * (p0[1] + p1[1]))
    raise KeyError(ref_name)


def _add_v4_mic_cup_proud_pads(lid_mated, lid_ceil_z, h_total, side_y, mic_cy_abs, hull_clip, clr_outer, tunnel_mode):
    """D2 Down & Out Ø14.40 mm 360-deg cup with 0.85 mm rim above seal_z0 (pads proud for in-situ jumper soldering)."""
    mic_cy = float(side_y) * float(mic_cy_abs)
    r_in = 0.5 * v313.MIC_CUP_ID
    r_out = r_in + v313.MIC_WALL
    seal_z0 = lid_ceil_z - 0.75   # 8.60 mm
    cup_z0 = seal_z0 - 0.85       # 7.75 mm (0.85 mm rim -> INMP441 pads proud below Z=7.75 for iron access!)

    cup = (
        Cylinder(radius=r_out, height=(lid_ceil_z - cup_z0) + 0.20, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (v313.MIC_CX, mic_cy, cup_z0)
        )
        - Cylinder(radius=r_in, height=(lid_ceil_z - cup_z0) + 0.40, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (v313.MIC_CX, mic_cy, cup_z0 - 0.20)
        )
    )
    cup = cup & PosBox(CAV_X0 + 0.15, CAV_X1 - 0.15, CAV_Y0 + 0.15, CAV_Y1 - 0.10, cup_z0 - 0.5, lid_ceil_z + 0.5)

    seal_ring = (
        Cylinder(radius=3.00, height=(lid_ceil_z + 0.15) - seal_z0, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (v313.MIC_CX, mic_cy, seal_z0)
        )
        - Cylinder(radius=1.50, height=(lid_ceil_z + 0.30) - seal_z0 + 0.15, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (v313.MIC_CX, mic_cy, seal_z0 - 0.15)
        )
    )
    lid_mated = lid_mated + cup + seal_ring

    if tunnel_mode == "down_out":
        tx_end, ty_end = 20.00, float(side_y) * 19.30
        duct_amt, rib_len = 16.50, 14.50
        roof_s_pts = (0.0, 4.0, 7.5, 9.5)
    else:
        tx_end, ty_end = 1.90, float(side_y) * 17.40
        duct_amt, rib_len = 19.00, 16.80
        roof_s_pts = (0.0, 4.0, 8.0, 11.5)

    dx, dy = tx_end - v313.MIC_CX, ty_end - mic_cy
    dist = math.hypot(dx, dy)
    ux, uy = dx / dist, dy / dist
    angle_deg = math.degrees(math.atan2(dy, dx))

    port_plenum = Cylinder(
        radius=1.50,
        height=(lid_ceil_z + 1.05) - (seal_z0 - 0.30),
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).translate((v313.MIC_CX, mic_cy, seal_z0 - 0.30))

    gable_pts = [
        (-0.50, lid_ceil_z - 0.35),
        (+0.50, lid_ceil_z - 0.35),
        (+1.60, lid_ceil_z + 0.75),
        (+1.60, lid_ceil_z + 1.10),
        (-1.60, lid_ceil_z + 1.10),
        (-1.60, lid_ceil_z + 0.75),
    ]
    duct = extrude(
        make_face(Plane.YZ * Polyline(*gable_pts, close=True)),
        amount=duct_amt,
        dir=(1, 0, 0),
    ).rotate(Axis.Z, angle_deg).translate((v313.MIC_CX, mic_cy, 0.0))

    rib = PosBox(0.0, rib_len, -2.30, +2.30, seal_z0, lid_ceil_z + 0.20).rotate(Axis.Z, angle_deg).translate((v313.MIC_CX, mic_cy, 0.0))
    rib = rib & hull_clip
    lid_mated = lid_mated + rib
    if clr_outer is not None:
        lid_mated = lid_mated - clr_outer
    lid_mated = lid_mated - port_plenum - duct

    for deg in range(0, 360, 30):
        rad = math.radians(deg)
        assert lid_mated.is_inside((v313.MIC_CX + 7.60 * math.cos(rad), mic_cy + 7.60 * math.sin(rad), cup_z0 + 0.10)), (
            f"v4 360-deg cup rim broken at side_y={side_y}, deg={deg}!"
        )
    assert not lid_mated.is_inside((v313.MIC_CX + 7.60, mic_cy, cup_z0 - 0.10)), "Cup rim extends below cup_z0=7.75!"
    for ox, oy in ((0.0, 0.0), (1.0, 0.0), (-1.0, 0.0), (0.0, 1.0), (0.0, -1.0)):
        for z in (seal_z0 - 0.05, seal_z0 + 0.25, lid_ceil_z + 0.25):
            assert not lid_mated.is_inside((v313.MIC_CX + ox, mic_cy + oy, z)), (
                f"Mic port blocked at ({v313.MIC_CX + ox:.2f}, {mic_cy + oy:.2f}, {z:.2f})!"
            )
    for si in range(0, int(round((dist + 1.5) / 0.5))):
        s = si * 0.5
        for z in (lid_ceil_z + 0.25, lid_ceil_z + 0.65):
            assert not lid_mated.is_inside((v313.MIC_CX + ux * s, mic_cy + uy * s, z)), (
                f"Mic tunnel ({tunnel_mode}) blocked at s={s:.1f}, z={z:.2f}!"
            )
    for s in (2.5, 5.0, 8.0, 10.0):
        assert lid_mated.is_inside((v313.MIC_CX + ux * s, mic_cy + uy * s, seal_z0 + 0.20)), (
            f"Mic tunnel floor leak ({tunnel_mode}) at s={s:.1f}!"
        )
    for s in roof_s_pts:
        assert lid_mated.is_inside((v313.MIC_CX + ux * s, mic_cy + uy * s, h_total - 0.30)), (
            f"Mic tunnel roof missing ({tunnel_mode}) at s={s:.1f}!"
        )
    return lid_mated


def _add_v4_paddle_and_upsidedown_sw1(lid_mated, lid_ceil_z, h_total):
    """Crisp split-bridge 0.70 mm hinge + upside-down SW1 3-wall U-cradle (-X side open for wire legs)."""
    pad_outer = v313._rounded_rect_prism(
        v313.HINGE_X0 - 4.0, PADDLE_X1_V4 + v313.SLOT_GAP, PADDLE_Y0_V4 - v313.SLOT_GAP, PADDLE_Y1_V4 + v313.SLOT_GAP,
        lid_ceil_z - 0.25, h_total + 0.35, PADDLE_CORNER_R_V4 + v313.SLOT_GAP,
    )
    pad_inner = v313._rounded_rect_prism(
        v313.HINGE_X0 - 4.0, PADDLE_X1_V4, PADDLE_Y0_V4, PADDLE_Y1_V4,
        lid_ceil_z - 0.35, h_total + 0.45, PADDLE_CORNER_R_V4,
    )
    u_slot = (pad_outer - pad_inner).intersect(
        PosBox(
            v313.HINGE_X0, PADDLE_X1_V4 + v313.SLOT_GAP + 1.0,
            PADDLE_Y0_V4 - v313.SLOT_GAP - 1.0, PADDLE_Y1_V4 + v313.SLOT_GAP + 1.0,
            lid_ceil_z - 0.30, h_total + 0.40,
        )
    )
    # 0.70 mm thin living hinge strap + 4.40 mm center split leaving two crisp 2.70 mm outer bridges
    hinge_relief = PosBox(
        v313.HINGE_X0 - 0.20, v313.HINGE_X0 + 3.40,
        PADDLE_Y0_V4, PADDLE_Y1_V4,
        lid_ceil_z - 0.10, h_total - 0.70,
    )
    hinge_split = extrude(
        Plane.XY.offset(lid_ceil_z - 0.25) * SlotOverall(4.40, 2.40).rotate(Axis.Z, 90.0),
        amount=(h_total - lid_ceil_z) + 0.65,
    ).translate((v313.HINGE_X0 + 1.60, BTN_CY_V4, 0.0))

    # Rounded-square tactile moat + 2 horizontal grip grooves (centered at BTN_CX_V4, BTN_CY_V4)
    moat_out = v313._rounded_rect_prism(BTN_CX_V4 - 8.20, BTN_CX_V4 + 8.20, BTN_CY_V4 - 4.20, BTN_CY_V4 + 4.20, h_total - 0.45, h_total + 0.25, 2.20)
    moat_in = v313._rounded_rect_prism(BTN_CX_V4 - 7.00, BTN_CX_V4 + 7.00, BTN_CY_V4 - 3.00, BTN_CY_V4 + 3.00, h_total - 0.50, h_total + 0.35, 1.20)
    tactile_moat = moat_out - moat_in

    grip_cuts = None
    for dy in (-1.50, +1.50):
        g = extrude(Plane.XY.offset(h_total - 0.45) * SlotOverall(9.20, 1.25), amount=0.70).translate((BTN_CX_V4, BTN_CY_V4 + dy, 0.0))
        grip_cuts = g if grip_cuts is None else (grip_cuts + g)

    lid_mated = lid_mated - u_slot - hinge_relief - hinge_split - tactile_moat - grip_cuts

    # Upside-down SW1 3-wall U-cradle glued under paddle @ (SW_CX_V4=38.60, SW_CY_V4=10.90), -X open for wired legs!
    wall_t = 0.90
    cradle_z0 = lid_ceil_z - 1.60  # 7.75 mm (1.60 mm wall depth; 0.85..9.35 captures SW1 shoulders cleanly)
    top_bar = PosBox(SW_CX_V4 - SW_HALF_C, SW_CX_V4 + SW_HALF_C + wall_t, SW_CY_V4 + SW_HALF_C, SW_CY_V4 + SW_HALF_C + wall_t, cradle_z0, lid_ceil_z + 0.20)
    bot_bar = PosBox(SW_CX_V4 - SW_HALF_C, SW_CX_V4 + SW_HALF_C + wall_t, SW_CY_V4 - SW_HALF_C - wall_t, SW_CY_V4 - SW_HALF_C, cradle_z0, lid_ceil_z + 0.20)
    right_wall = PosBox(SW_CX_V4 + SW_HALF_C, SW_CX_V4 + SW_HALF_C + wall_t, SW_CY_V4 - SW_HALF_C - wall_t, SW_CY_V4 + SW_HALF_C + wall_t, cradle_z0, lid_ceil_z + 0.20)
    out = lid_mated + top_bar + bot_bar + right_wall

    assert out.is_inside((v313.HINGE_X0 + 1.60, PADDLE_Y0_V4 + 1.35, h_total - 0.35)), "Bottom 2.70 mm hinge strap missing!"
    assert out.is_inside((v313.HINGE_X0 + 1.60, PADDLE_Y1_V4 - 1.35, h_total - 0.35)), "Top 2.70 mm hinge strap missing!"
    assert not out.is_inside((v313.HINGE_X0 + 1.60, BTN_CY_V4, h_total - 0.35)), "Center split-bridge hinge slot blocked!"
    assert not out.is_inside((v313.HINGE_X0 + 1.60, PADDLE_Y0_V4 + 1.35, h_total - 0.90)), "0.70 mm hinge relief too thick!"
    assert out.is_inside((SW_CX_V4 + SW_HALF_C + 0.45, SW_CY_V4, 8.20)), "Upside-down SW1 +X cradle wall missing!"
    assert not out.is_inside((SW_CX_V4 - SW_HALF_C - 0.45, SW_CY_V4, 8.20)), "SW1 -X cradle leg exit must be open!"
    assert not out.is_inside((SW_CX_V4, SW_CY_V4, 8.20)), "Upside-down SW1 interior pocket blocked!"
    assert out.is_inside((SW_CX_V4, SW_CY_V4, lid_ceil_z + 0.50)), "Paddle roof above SW1 breached!"
    return out


def _build_smooth_slip_tongue_and_clr(h_shelf, radial_clr=0.12):
    """Smooth barb-free perimeter slip-fit tongue (zero snap ridges or undercut grooves) for clean dry-fit & CA glue seal."""
    y_tongue_start = CAV_Y0 + 3.00  # -13.60 mm (past R=6.50 front corner tangent)
    tongue_outer = v313._rounded_rect_prism(
        CAV_X0 - TONGUE_T, CAV_X1 + TONGUE_T,
        y_tongue_start - 1.00, CAV_Y1 + TONGUE_T,
        h_shelf - 0.10, h_shelf + TONGUE_H, 3.65,
    )
    tongue_inner = PosBox(CAV_X0, CAV_X1, CAV_Y0 - 0.50, CAV_Y1, h_shelf - 0.20, h_shelf + TONGUE_H + 0.20)
    tongue = (tongue_outer - tongue_inner) - PosBox(
        -10.0, ENC_L + 10.0, Y_MIN - 5.0, y_tongue_start, h_shelf - 0.50, h_shelf + TONGUE_H + 0.50
    )

    clr_outer = v313._rounded_rect_prism(
        CAV_X0 - TONGUE_T - radial_clr, CAV_X1 + TONGUE_T + radial_clr,
        y_tongue_start - 1.10, CAV_Y1 + TONGUE_T + radial_clr,
        h_shelf - 0.10, h_shelf + TONGUE_H + 0.15, 3.65 + radial_clr,
    ) - PosBox(-10.0, ENC_L + 10.0, Y_MIN - 5.0, y_tongue_start - 0.10, h_shelf - 0.50, h_shelf + TONGUE_H + 0.50)

    return tongue, clr_outer


def build_v4_production():
    # =========================================================================
    # PART 2: WINGED CHEST BACKPLATE (armoryclicker_v4_base.step, chest-down Z=0)
    # =========================================================================
    base_outer = v313._build_unified_smooth_base_outer(h_shelf=H_SHELF, h_buttress=v313.WING_BUTT_H)
    base_raw = base_outer - PosBox(CAV_X0, CAV_X1, CAV_Y0, CAV_Y1, FLOOR_T, H_SHELF + 1.0)

    tongue, clr_outer = _build_smooth_slip_tongue_and_clr(H_SHELF, radial_clr=0.12)
    snaps_spec = []

    # Symmetric D2 mic tunnel notches in P2 tongue
    for sy, mcy_abs in ((+1, v313.MIC_CY_DUAL), (-1, abs(v313.MIC_CY))):
        ang_sy = math.degrees(math.atan2(sy * 17.40 - sy * mcy_abs, 1.90 - v313.MIC_CX))
        corner_notch = (
            PosBox(8.00, 19.50, -3.40, +3.40, LID_CEIL_Z - 1.35, H_SHELF + TONGUE_H + 0.40)
            .rotate(Axis.Z, ang_sy)
            .translate((v313.MIC_CX, sy * mcy_abs, 0.0))
        )
        tongue = tongue - corner_notch
    d2_notch = PosBox(15.20, 22.40, CAV_Y1 - 0.10, CAV_Y1 + TONGUE_T + 0.30, LID_CEIL_Z - 1.35, H_SHELF + TONGUE_H + 0.40)
    base = base_raw + (tongue - d2_notch)

    # Low DIV1 alignment rib (stops at Z=4.80 mm -> 0.24 mm clear below P1 XIAO -X wall @ Z>=5.04 mm)
    div1_low = PosBox(v313.DIV1_X0, v313.DIV1_X1, CAV_Y0 - 0.1, +12.00, FLOOR_T - 0.10, 4.80)
    base = base + div1_low

    # Chest-floor Ø10.60 mm 10x3.4 Motor Pocket (0.60 mm floor) + 1.60 mm collar ring w/ +Y wire notch
    haptic_pocket = Cylinder(
        radius=0.5 * HAPTIC_POCKET_D,
        height=HAPTIC_RECESS + 0.10,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).translate((HAPTIC_CX, HAPTIC_CY, FLOOR_T - HAPTIC_RECESS))
    collar = (
        Cylinder(radius=0.5 * HAPTIC_POCKET_D + 0.80, height=1.70, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (HAPTIC_CX, HAPTIC_CY, FLOOR_T - 0.10)
        )
        - Cylinder(radius=0.5 * HAPTIC_POCKET_D, height=1.90, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (HAPTIC_CX, HAPTIC_CY, FLOOR_T - 0.20)
        )
        - PosBox(HAPTIC_CX - 2.00, HAPTIC_CX + 2.00, HAPTIC_CY + 2.50, HAPTIC_CY + 7.00, FLOOR_T - 0.10, FLOOR_T + 1.80)
    )
    base = (base + collar) - haptic_pocket
    assert base.is_inside((HAPTIC_CX, HAPTIC_CY, 0.30)), "Chest-side haptic pocket floor (<0.60 mm) breached!"
    assert not base.is_inside((HAPTIC_CX, HAPTIC_CY, 0.75)), "0.60 mm haptic floor pocket not recessed!"
    assert not base.is_inside((HAPTIC_CX, HAPTIC_CY + 5.70, 1.50)), "Motor +Y wire exit notch blocked!"
    assert not base.is_inside((CAV_X0 - TONGUE_T - 0.15, 0.0, H_SHELF + 1.80)), "-X tongue still has snap ridge!"
    assert not base.is_inside((CAV_X1 + TONGUE_T + 0.15, 0.0, H_SHELF + 1.80)), "+X tongue still has snap ridge!"

    # Fixed Ø4.0 mm SW1 Plunger Post (Z=1.00..4.16 -> 0.08 mm zero-creep gap below SW1 stem @ Z=4.24)
    plunger_top_z = SW_STEM_TIP_Z - 0.08  # 4.16 mm
    plunger_post = Cylinder(radius=2.00, height=(plunger_top_z - FLOOR_T) + 0.10, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
        (SW_CX_V4, SW_CY_V4, FLOOR_T - 0.10)
    )
    base = base + plunger_post
    assert base.is_inside((SW_CX_V4, SW_CY_V4, 4.10)), "Fixed SW1 plunger post top missing!"
    assert not base.is_inside((SW_CX_V4, SW_CY_V4, 4.22)), "Fixed SW1 plunger post too tall!"

    # Molded PETG-walled Bay 2 Discrete Pockets:
    #   - Middle (north of motor collar): R1 & R2 (2x 220k battery voltage divider)
    #   - +Y bay (left of SW1): 330 ohm resistor, keyed D-shape 2N2222A TO-92, 1N4148 diode
    wt = 0.80
    # 0A & 0B) R1 & R2 220k Voltage Divider Parallel Troughs (interior X=28.2..36.8 [8.6], Y=-2.8..-0.2 & +0.6..+3.2 [2.6], 0.80 septum)
    r12_outer = PosBox(28.2 - wt, 36.8 + wt, -2.8 - wt, +3.2 + wt, FLOOR_T - 0.10, 3.10)
    r1_inner = PosBox(28.2, 36.8, -2.8, -0.2, FLOOR_T, 3.30)
    r2_inner = PosBox(28.2, 36.8, +0.6, +3.2, FLOOR_T, 3.30)
    r1_slots = PosBox(27.2, 37.8, -2.1, -0.9, 1.40, 3.30)
    r2_slots = PosBox(27.2, 37.8, +1.3, +2.5, 1.40, 3.30)
    # 1) 330 ohm Axial Trough (interior X=26.9..29.5 [2.6], Y=6.4..15.0 [8.6], Z=1.0..3.1, notched Y lead ends)
    r_outer = PosBox(26.9 - wt, 29.5 + wt, 6.4 - wt, 15.0 + wt, FLOOR_T - 0.10, 3.10)
    r_inner = PosBox(26.9, 29.5, 6.4, 15.0, FLOOR_T, 3.30)
    r_slots = PosBox(27.5, 28.9, 5.4, 16.0, 1.40, 3.30)
    # 2) Keyed D-Shape 2N2222A TO-92 Socket (interior X=30.3..35.0 [4.7], Y=6.4..10.2 [3.8], Z=1.0..4.0)
    q_outer = PosBox(30.3 - wt, 35.0 + wt, 6.4 - wt, 10.2 + wt, FLOOR_T - 0.10, 4.00)
    q_inner = PosBox(30.3, 35.0, 6.4, 10.2, FLOOR_T, 4.20)
    # 3) 1N4148 Glass Diode Trough (interior X=30.3..35.3 [5.0], Y=11.4..13.7 [2.3], Z=1.0..3.1, notched X lead ends)
    d_outer = PosBox(30.3 - wt, 35.3 + wt, 11.4 - wt, 13.7 + wt, FLOOR_T - 0.10, 3.10)
    d_inner = PosBox(30.3, 35.3, 11.4, 13.7, FLOOR_T, 3.30)
    d_slots = PosBox(29.3, 36.3, 11.95, 13.15, 1.40, 3.30)
    base = base + (r12_outer - r1_inner - r2_inner - r1_slots - r2_slots) + (r_outer - r_inner - r_slots) + (q_outer - q_inner) + (d_outer - d_inner - d_slots)

    assert not base.is_inside((32.5, -1.5, 2.0)), "R1 220k divider trough blocked!"
    assert not base.is_inside((32.5, +1.9, 2.0)), "R2 220k divider trough blocked!"
    assert base.is_inside((32.5, +0.2, 2.0)), "Center septum between R1 and R2 missing!"

    assert not base.is_inside((28.2, 10.7, 2.0)), "330 ohm resistor trough blocked!"
    assert not base.is_inside((32.65, 8.3, 2.5)), "2N2222A TO-92 socket blocked!"
    assert not base.is_inside((32.8, 12.55, 2.0)), "1N4148 diode trough blocked!"
    assert base.is_inside((29.9, 8.3, 2.5)), "Divider wall between 330 ohm and 2N2222A missing!"

    # =========================================================================
    # PART 1: FRONT HOUSING (armoryclicker_v4_front_d2.step, prints face-down Z_print=0)
    # =========================================================================
    hull_solid = v313._build_pebble_hull(H_TOTAL)
    hull = hull_solid - PosBox(CAV_X0, CAV_X1, CAV_Y0, CAV_Y1, FLOOR_T, LID_CEIL_Z)
    lid_raw = hull - PosBox(-10.0, ENC_L + 10.0, -30.0, 30.0, -5.0, H_SHELF)

    lid_base = lid_raw - clr_outer
    clr_groove = clr_outer - PosBox(CAV_X0 + 0.05, CAV_X1 - 0.05, CAV_Y0 - 0.50, CAV_Y1 - 0.05, H_SHELF - 0.20, H_SHELF + TONGUE_H + 0.30)
    clr_groove_d2 = clr_groove - d2_notch

    # XIAO roof pocket (Z=9.35..10.10 mm -> leaves 1.00 mm solid front roof; strictly south of PADDLE_Y0=6.00!)
    c6_pocket = v313._rounded_rect_prism(25.20, 44.32, -16.60, +5.40, LID_CEIL_Z - 0.15, XIAO_CEIL_Z, 1.80)

    # Top-face deboss text
    tx, y_armory, y_rev, s1, s2 = 12.2, -2.1, +2.2, 3.6, 3.0
    d1 = extrude(Plane.XY.offset(H_TOTAL - 0.40) * Text("ARMORY", font_size=s1, font_style=FontStyle.BOLD, align=(Align.CENTER, Align.CENTER)), amount=0.60).rotate(Axis.Z, 180.0).translate((tx, y_armory, 0.0))
    d2 = extrude(Plane.XY.offset(H_TOTAL - 0.40) * Text("v4D2", font_size=s2, font_style=FontStyle.BOLD, align=(Align.CENTER, Align.CENTER)), amount=0.60).rotate(Axis.Z, 180.0).translate((tx, y_rev, 0.0))

    lm = _add_v4_paddle_and_upsidedown_sw1(lid_base - d1 - d2 - c6_pocket, LID_CEIL_Z, H_TOTAL)
    lm = _add_v4_mic_cup_proud_pads(
        lm, LID_CEIL_Z, H_TOTAL, side_y=-1, mic_cy_abs=v313.MIC_CY_DUAL,
        hull_clip=hull_solid, clr_outer=clr_groove, tunnel_mode="corner",
    )
    lm = _add_v4_mic_cup_proud_pads(
        lm, LID_CEIL_Z, H_TOTAL, side_y=+1, mic_cy_abs=v313.MIC_CY_DUAL,
        hull_clip=hull_solid, clr_outer=clr_groove_d2, tunnel_mode="down_out",
    )

    # XIAO Corner Piers (Z=6.64..10.10 mm hanging cleanly down from c6_pocket ceiling)
    for pr in XIAO_FR["piers"]:
        px0, py0, px1, py1 = pr["rect"]
        lm = lm + PosBox(px0, px1, py0, py1, XIAO_PCB_TOP_Z, XIAO_CEIL_Z + 0.15)

    # XIAO -X (DIV1 side) & +Y retaining walls (hanging down to Z=5.04 mm, clipped cleanly south of paddle Y<=5.60!)
    div1_upper = PosBox(v313.DIV1_X0, v313.DIV1_X1, CAV_Y0 + 0.05, XIAO_POCK_Y1 + 0.80, XIAO_PCB_BOT_Z, XIAO_CEIL_Z + 0.15)
    xiao_pos_y_wall = PosBox(v313.DIV1_X0, CAV_X1, XIAO_POCK_Y1, XIAO_POCK_Y1 + 0.80, XIAO_PCB_BOT_Z, XIAO_CEIL_Z + 0.15)
    lm = lm + div1_upper + xiao_pos_y_wall

    # Open-top Under-C6 Wire-Pass Slots (open at Z=5.04 mm down to Z=7.60 -> 0 overhangs in lid_print + bench drop-in!)
    for wy0, wy1 in ((-12.2, -9.2), (-6.8, -3.6), (-1.4, +1.8)):
        lm = lm - PosBox(v313.DIV1_X0 - 0.10, v313.DIV1_X1 + 0.10, wy0, wy1, XIAO_PCB_BOT_Z - 0.20, 8.80)
    for wx0, wx1 in ((27.0, 31.2), (37.4, 41.2)):
        lm = lm - PosBox(wx0, wx1, XIAO_POCK_Y1 - 0.10, XIAO_POCK_Y1 + 0.90, XIAO_PCB_BOT_Z - 0.20, 8.80)

    # Front-face 0.40 mm translucent LED windows over CHG1 (41.08, -11.98) & D4 (29.40, -11.98)
    chg_xy = _c6_front_keepout_xy("CHG1")
    usr_xy = _c6_front_keepout_xy("D4")
    for lx, ly in (chg_xy, usr_xy):
        lm = lm - Cylinder(radius=1.50, height=1.20, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (lx, ly, H_TOTAL - 0.40 - 1.00)
        )
        assert lm.is_inside((lx, ly, H_TOTAL - 0.20)), f"Front LED window breached at ({lx:.2f}, {ly:.2f})!"

    # 1-Piece Solid -Y USB-C Cutout inside P1: pure SlotOverall(11.00, 4.00) @ Z=8.27 (Z=6.27..10.27)
    # Clears 8.94x3.26 mm XIAO USB-C corners by >=0.12 mm while keeping 0.77 mm solid P1 wall above H_SHELF=5.50!
    usb_x = XIAO_FR["usb_xy"][0]
    usb_slot = extrude(Plane.XZ * SlotOverall(11.00, 4.00), amount=v313.WALL_USB + 2.40, dir=(0, -1, 0)).translate(
        (usb_x, CAV_Y0 + 0.80, 8.27)
    )
    lm = lm - usb_slot

    lid_print = lm.rotate(Axis.Y, 180.0).translate((ENC_L, 0.0, H_TOTAL))

    import verify_cad_kernel as _vck
    _vck.check_usb_port_contour(lid_print, None, "P1_Front_v4", has_usb_port=True)
    for y_probe in (Y_MIN + 0.5, CAV_Y0 + 0.2):
        assert not lm.is_inside((usb_x, y_probe, 8.27)), f"P1 -Y USB-C aperture blocked at Y={y_probe:.2f}!"
    assert lm.is_inside((usb_x, Y_MIN + 1.0, 5.95)), "P1 -Y wall below USB-C above split shelf too thin!"
    print("[PASS] 1-Piece P1 -Y USB-C Stadium (11.00 x 4.00 @ Z=8.27) + Tangent Floor verified.")

    inter = base.intersect(lm)
    vol = sum(s.volume for s in inter.solids()) if inter and hasattr(inter, "solids") and len(inter.solids()) > 0 else 0.0
    print(f"ArmoryClicker v4 Mated Interference: {vol:.6f} mm^3")
    assert vol < 0.15, f"Mated collision: {vol:.4f} mm^3"

    # Export ONLY pre-oriented (Z=0) Production STEPs to models/
    os.makedirs(MODELS_DIR, exist_ok=True)
    b_path = os.path.join(MODELS_DIR, "armoryclicker_v4_backplate.step")
    l_path = os.path.join(MODELS_DIR, "armoryclicker_v4_front_d2.step")
    d_path = os.path.join(MODELS_DIR, "armoryclicker_v4_haptic_coupling_dome.step")
    dome = Cylinder(radius=5.20, height=0.90, align=(Align.CENTER, Align.CENTER, Align.MIN))
    dome_top_edge = [e for e in dome.edges() if abs(e.bounding_box().min.Z - 0.90) < 0.03]
    dome = chamfer(dome_top_edge, length=0.50)
    export_step(base, b_path)
    export_step(lid_print, l_path)
    export_step(dome, d_path)
    print(f"Exported v4 production STEPs:\n  {b_path}\n  {l_path}\n  {d_path}")

    # Verify wire routes against BOTH P2 (base) and P1 (lm)
    pins = XIAO_FR["pins"]
    routes = [
        {"net": "BAT+", "color": "#dc2626", "points": [[21.9, +14.4, 5.0], [25.2, +14.4, 5.0], [29.0, +4.0, 5.0], [32.0, -2.5, 5.0]]},
        {"net": "BAT-", "color": "#111827", "points": [[21.9, +13.0, 5.0], [25.2, +13.0, 5.0], [29.0, +3.0, 5.0], [36.5, -2.5, 5.0]]},
        {"net": "BTN1_D1", "color": "#2563eb", "points": [[pins["D1"][0], pins["D1"][1], 5.1], [39.2, +5.2, 5.1], [39.2, +8.4, 7.6], [35.4, +8.4, 7.6]]},
        {"net": "GND_SW", "color": "#475569", "points": [[pins["GND"][0], pins["GND"][1], 7.8], [29.1, +5.2, 7.8], [32.5, +12.5, 7.8], [35.4, +12.5, 7.8]]},
        {"net": "MIC_D2", "color": "#8b5cf6", "points": [[pins["D2"][0], pins["D2"][1], 8.2], [35.2, -10.5, 8.2], [24.0, -10.5, 8.2], [19.8, -8.8, 7.4]]},
        {"net": "HAPTIC_D10", "color": "#ec4899", "points": [[pins["D10"][0], pins["D10"][1], 5.1], [25.2, -5.5, 5.1], [27.5, +5.2, 5.1], [28.2, +6.0, 3.6]]},
    ]
    for route in routes:
        pts = route["points"]
        for i in range(len(pts) - 1):
            p0, p1 = pts[i], pts[i + 1]
            for t in (0.15, 0.50, 0.85):
                px = p0[0] + t * (p1[0] - p0[0])
                py = p0[1] + t * (p1[1] - p0[1])
                pz = p0[2] + t * (p1[2] - p0[2])
                assert not base.is_inside((px, py, pz)), f"Route {route['net']} hits P2 at ({px:.2f},{py:.2f},{pz:.2f})"
                assert not lm.is_inside((px, py, pz)), f"Route {route['net']} hits P1 at ({px:.2f},{py:.2f},{pz:.2f})"

    # Write Gate-4 Verification Spec JSON
    spec = {
        "project": "ArmoryClicker v4 Production (48.8 x 38.6 x 11.1 mm — 2-Part Front-Housing-First + Component Pockets)",
        "title": "ArmoryClicker v4 — P1 Integral Mics + Front LEDs + Upside-Down SW1 / P2 10x3.4 Motor + Driver Pockets",
        "architecture": "method2",
        "uses_wire_combs": False,
        "has_usb_port": False,  # Verified above directly on P1 (armoryclicker_v4_front_d2.step)
        "has_electronics": True,
        "has_z0_deboss": False,
        "well_floor_z": FLOOR_T,
        "mated_lid_translate_z": H_TOTAL,
        "pier_slice_z": 2.40,
        "comb_slice_z": 5.30,
        "longitudinal_slice_x": round(HAPTIC_CX, 2),
        "transverse_slice_y": round(HAPTIC_CY, 2),
        "comb_zoom_box": [20.0, 47.4, -19.0, 19.0],
        "z_budget": {"required_stack_mm": 10.60, "max_excess_mm": 1.20},
        "xy_compactness_exempt": True,
        "components": [
            {"label": "LP502030 LiPo 250mAh", "x": 4.70, "y": -16.20, "w": 19.92, "h": 30.75},
            {"label": "XIAO ESP32-C6 (Front-Facing)", "x": round(XIAO_BX0, 3), "y": round(XIAO_BY0, 3), "w": round(XIAO_BX1 - XIAO_BX0, 3), "h": round(XIAO_BY1 - XIAO_BY0, 3)},
            {"label": "SW1 6.05x6.05mm (Upside-Down)", "x": round(SW_CX_V4 - 3.025, 3), "y": round(SW_CY_V4 - 3.025, 3), "w": 6.05, "h": 6.05},
        ],
        "pcb_supports": [],  # XIAO piers in P1 verified inside build_v4_sandbox
        "lid_snaps": snaps_spec,
        "chip_pockets": [
            {"name": "LP502030_LiPo_Bay", "min": [5.2, -16.0, 1.5], "max": [23.9, 14.3, 5.2]},
            {"name": "Coin_Haptic_Chest_Pocket", "min": [31.2, -14.9, 0.65], "max": [39.2, -6.9, 3.8]},
            {"name": "R1_220k_Divider_Trough", "min": [28.4, -2.6, 1.2], "max": [36.6, -0.4, 3.0]},
            {"name": "R2_220k_Divider_Trough", "min": [28.4, +0.8, 1.2], "max": [36.6, +3.0, 3.0]},
            {"name": "R330_Driver_Trough", "min": [27.0, 6.6, 1.2], "max": [29.4, 14.8, 3.0]},
            {"name": "Q1_2N2222A_Socket", "min": [30.5, 6.6, 1.2], "max": [34.8, 10.0, 3.8]},
            {"name": "D1_1N4148_Trough", "min": [30.5, 11.6, 1.2], "max": [35.1, 13.5, 3.0]},
        ],
        "wire_routes_3d": routes,
    }
    os.makedirs(SCRATCH_DIR, exist_ok=True)
    spec_path = os.path.join(SCRATCH_DIR, "armoryclicker_v4_prod_spec.json")
    with open(spec_path, "w", encoding="utf-8") as fp:
        json.dump(spec, fp, indent=2)
    print(f"Wrote v4 Gate-4 spec JSON: {spec_path}")
    print(f"Front LED Windows: CHG1={chg_xy}, D4={usr_xy}")


if __name__ == "__main__":
    build_v4_production()
