"""
build_armoryclicker_v8_cad.py
CANONICAL PRODUCTION CAD GENERATOR — ArmoryClicker Rev v8.0 (v8r Right-Chest & v8l Left-Chest).

Purpose-built dual-handed chassis (63.00 x 41.00 x 12.50 mm box, 77.20 mm wing-to-wing):
  - USB-C ALWAYS points straight DOWN (-Y) on both v8r and v8l (gravity sheds sweat cleanly).
  - 100% Open-Top Uncollapsible Mic U-Trench (2.40 x 1.50 mm @ Y=+9.10, Z=4.65..6.15 mm) ALWAYS exits
    the UPPER-INNER short side facing the Polar H10 sternum sensor (+X on v8r, -X on v8l) — completely
    clear of overhanging pecs, 6.00 mm clear of the upper wing arm, 1.3+ mm above the Polar strap,
    with zero printed roof and zero bridging.
  - Giant 534 mm^2 living-hinge paddle & stationary upright SW1 (6 mm stem, 60% lever sweet spot) sit
    on the INBOARD half beside the Polar H10, inside a 100% EMPTY smooth PEI Lid (zero Lid wires!).
  - Retains every proven v7.5.8 mechanical upgrade:
      * Straight 22.0-deg belly-to-foot diagonal wing arms w/ R=2.50 mm foot transition radius & R=3.60 mm
        outer corners (16 clean Z=0 crossbar edges, 16.04 mm^2 peak at body face, zero backside nub,
        zero hollow, zero S-curve) + exact 5.41 mm diagonal Polar clip opening.
      * Gentle convex haptic crown (1.20 mm center gap on 0.60 mm solid floor under 1034 motor -> 1.90 mm edges).
      * Grounded XIAO backstop (0 floating interior overhangs), thickened 1.50 mm SW1 outer cradle wall
        w/ twin 0.60 mm leg-knee reliefs, DRC 10 slotted 0.46 mm cantilever snaps (tab_cy=-1.50, 4.55 mm
        clear south of top mic trench), and short 1.15 mm midsection body-cradle nubs w/ wide-open solder bays.
  - Both v8r and v8l run the exact same unchanged FW Rev v3.6.2 firmware!
"""

import argparse
import json
import math
import os
import shutil
import sys

WORKSPACE = r"N:\Documents\Antigravity\Strength and Conditioning"
MODELS_DIR = os.path.join(WORKSPACE, "hardware", "armory_strap_button", "models")
BROWSE_EXPORT_DIR = r"N:\Documents\Antigravity\Armory Clicker"
DEFAULT_ARTIFACT_DIR = r"C:\Users\davef\.gemini\antigravity\brain\2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb"
WATCHDOG_SCRIPTS = r"C:\Users\davef\.gemini\config\skills\maker-qa-watchdog\scripts"
PCB_SCRIPTS = r"C:\Users\davef\.gemini\config\skills\3d-pcb\scripts"

for _p in (WATCHDOG_SCRIPTS, PCB_SCRIPTS):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import component_lib
from build123d import (
    Align,
    Axis,
    Box,
    BuildLine,
    Cylinder,
    Line,
    Plane,
    Rectangle,
    SlotOverall,
    ThreePointArc,
    chamfer,
    export_step,
    extrude,
    fillet,
    make_face,
)

# =============================================================================
# 1. SHARED v8.0 ENVELOPE & PROVEN v7.5.8 MECHANICAL CONSTANTS (mm)
# =============================================================================
ENC_L = 63.00
ENC_W = 41.00
Y_MIN = -0.5 * ENC_W            # -20.50 mm (BOTTOM — USB-C straight DOWN!)
Y_MAX = +0.5 * ENC_W            # +20.50 mm (TOP — toward chin!)
CORNER_R = 6.50
LID_PEBBLE_CHAMFER = 1.55
LID_PEBBLE_FILLET_R = 1.80
OUTER_Z0_CHAMFER = 0.80

WALL_X_L = 3.20
WALL_X_R = 3.20
WALL_USB = 1.90                 # -Y solid wall (~0.75 mm USB-C recess for standard cables!)
WALL_POS_Y = 3.00               # +Y top wall
CAV_CORNER_R = 2.80

CAV_X0 = WALL_X_L               # 3.20 mm
CAV_X1 = ENC_L - WALL_X_R       # 59.80 mm (56.60 mm interior width)
CAV_Y0 = Y_MIN + WALL_USB       # -18.60 mm
CAV_Y1 = Y_MAX - WALL_POS_Y     # +17.50 mm (36.10 mm interior height)

# v7.5.8 Straight Belly-to-Foot Diagonal Wing Arms (5.41 mm diagonal clip throat, 77.20 mm total width!)
BAR_H = 1.60
BAR_W_X = 2.80
SLOT_X = 4.30
WING_EXT = SLOT_X + BAR_W_X     # 7.10 mm per side -> 77.20 mm wing-to-wing
WING_BUTT_H = 5.45              # 0.35 mm below H_SHELF=5.80 -> zero Lid rub, DRC 34 PASS!
WING_Z0_CHAMFER = 0.55
SLOT_LEN_Y = 32.60              # Y=-16.30..+16.30 (4.20 mm solid N/S arms)

# Gentle Convex Haptic Crown (1.20 mm center gap under 1034 on 0.60 mm floor -> 1.90 mm at wing slots!)
CROWN_Z_CENTER = 2.80
CROWN_Z_EDGE = 3.50
CROWN_FLAT_HALF_X = 8.00        # X=23.50..39.50 flat center haptic plateau
BEVEL_X = 1.10                  # 1.10 mm x 45-deg underside entry bevel (X=0/63 -> Z=4.60, cleanly below mic port!)

FLOOR_T = 1.20
FLOOR_Z = CROWN_Z_CENTER + FLOOR_T  # 4.00 mm
H_SHELF = 5.80
TONGUE_H = 3.40                 # Z = 5.80..9.20 mm
TONGUE_T = 1.30
LID_CEIL_Z = 10.85
ROOF_T = 1.65
H_TOTAL = LID_CEIL_Z + ROOF_T   # 12.50 mm

# Snap tab vertical center shifted -2.50 mm south (Y=-5.50..+2.50, relief slots -6.35..+3.35) -> 4.55 mm clear south of top mic trench!
SNAP_TAB_CY = -1.50
SNAP_TAB_HALF_Y = 4.00
SNAP_SLOT_W = 0.85

# Component Z datums (identical for v8r & v8l)
C6 = component_lib.load("xiao_esp32_c6")
XIAO_L = float(C6["length"])    # 20.955 mm
XIAO_W = float(C6["width"])     # 17.78 mm
XIAO_CY = CAV_Y0 + 0.15 + 0.5 * XIAO_L          # -7.9725 mm (USB-C straight DOWN at -Y!)
XIAO_PCB_BOT_Z = FLOOR_Z + 1.00                 # 5.00 mm (+ 0.30 mm recessed under-trough = 1.30 mm!)
XIAO_PCB_TOP_Z = XIAO_PCB_BOT_Z + 1.60          # 6.60 mm
XIAO_RF_TOP_Z = XIAO_PCB_TOP_Z + 2.20           # 8.80 mm (2.05 mm clear under LID_CEIL_Z=10.85!)
XIAO_USB_CENTER_Z = XIAO_PCB_TOP_Z + 1.63       # 8.23 mm

HAPTIC_POCKET_D = 10.60
HAPTIC_RECESS = 0.60            # Exact 0.60 mm solid chest floor over Z=2.80 crown!
HAPTIC_CY = +11.20

MIC_CUP_ID = 14.40
MIC_WALL = 1.20
MIC_SHELF_Z = 6.15              # PCB top 7.75 mm -> +0.76 mm clear under hard-pressed paddle!
MIC_CY = +9.10                  # TOP-INNER (+Y upper half, outer cup tangent to CAV_Y1=+17.50, 6.00 mm clear of upper wing arm!)

SW_BODY_W = 6.05
SW_CRADLE_CLR = 0.14
SW_HALF_C = 0.5 * (SW_BODY_W + 2.0 * SW_CRADLE_CLR)  # 3.165 mm
SW_CY = -3.65                   # Directly below MK1 (cradle north wall fuses into MK1 south rim @ Y=+0.70!)
SW_TIP_Z = FLOOR_Z + 6.00       # 10.00 mm (6 mm stem!)
SW_NUB_Z0 = SW_TIP_Z + 0.36     # 10.36 mm (0.36 mm free travel!)

# 526 mm^2 Living-Hinge Paddle on 100% Empty Smooth Lid (clears CHG1/D4 LEDs @ Y=-14.05 w/ 1.41 mm solid bridge!)
PADDLE_Y0 = -11.20
PADDLE_Y1 = +13.60
SLOT_GAP = 0.34
HINGE_THICK = 0.60
PADDLE_CORNER_R = 3.20
BTN_CY = 0.5 * (PADDLE_Y0 + PADDLE_Y1)          # +0.40 mm

GUIDE_Z1 = FLOOR_Z + 1.15       # 5.15 mm short stout midsection body-cradle nubs


# =============================================================================
# 2. GEOMETRY HELPERS
# =============================================================================
def PosBox(x0, x1, y0, y1, z0, z1):
    xa, xb = (x0, x1) if x0 <= x1 else (x1, x0)
    ya, yb = (y0, y1) if y0 <= y1 else (y1, y0)
    za, zb = (z0, z1) if z0 <= z1 else (z1, z0)
    return Box(xb - xa, yb - ya, zb - za, align=(Align.MIN, Align.MIN, Align.MIN)).translate((xa, ya, za))


def _rounded_rect_prism(x0, x1, y0, y1, z0, z1, r):
    cx, cy = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
    sk = Plane.XY.offset(z0) * Rectangle(x1 - x0, y1 - y0)
    sk = fillet(sk.vertices(), r)
    return extrude(sk, amount=z1 - z0).translate((cx, cy, 0.0))


def _build_pebble_hull(h_total):
    hull = _rounded_rect_prism(0.0, ENC_L, Y_MIN, Y_MAX, 0.0, h_total, CORNER_R)
    bot_edges = [e for e in hull.edges() if abs(e.bounding_box().min.Z) < 0.05 and abs(e.bounding_box().max.Z) < 0.05]
    hull = chamfer(bot_edges, length=OUTER_Z0_CHAMFER)
    top_edges = [e for e in hull.edges() if abs(e.bounding_box().min.Z - h_total) < 0.05 and abs(e.bounding_box().max.Z - h_total) < 0.05]
    hull = chamfer(top_edges, length=LID_PEBBLE_CHAMFER)
    sh_top = [
        e for e in hull.edges()
        if abs(e.bounding_box().min.Z - (h_total - LID_PEBBLE_CHAMFER)) < 0.08
        and abs(e.bounding_box().max.Z - (h_total - LID_PEBBLE_CHAMFER)) < 0.08
    ]
    return fillet(sh_top, radius=LID_PEBBLE_FILLET_R)


def _union_shapes(shapes):
    res = shapes[0]
    for s in shapes[1:]:
        res = res + s
    return res


def _c6_front_keepout_xy(ref_name, xiao_cx, xiao_cy):
    for k in C6["keepouts_top_face"]:
        if k["ref"] == ref_name:
            L, W = C6["length"], C6["width"]

            def xf(xl, yl):
                dx = xl - 0.5 * L
                dy = -(yl - 0.5 * W)
                return (xiao_cx + dy, xiao_cy - dx)

            p0, p1 = xf(k["x0"], k["y0"]), xf(k["x1"], k["y1"])
            return (0.5 * (p0[0] + p1[0]), 0.5 * (p0[1] + p1[1]))
    raise KeyError(ref_name)


def _build_v8_winged_crown_base_outer(h_shelf):
    """Exact proven v7.5.8 Base outer shell: gentle convex haptic crown (1.20 -> 1.90 mm)
    + straight 22.0-deg belly-to-foot diagonal wing arms w/ R=2.50 mm foot radius & R=3.60 mm outer corners
    (16 clean Z=0 crossbar edges, 16.04 mm^2 peak at body face, exact 5.41 mm diagonal Polar clip throat!).
    100% symmetric left/right and top/bottom."""
    x_mid = 0.5 * ENC_L
    x_flat_l = x_mid - CROWN_FLAT_HALF_X
    x_flat_r = x_mid + CROWN_FLAT_HALF_X
    dx_c = x_flat_l - BEVEL_X
    dz_c = CROWN_Z_EDGE - CROWN_Z_CENTER
    r_crown = (dx_c ** 2 + dz_c ** 2) / (2.0 * dz_c)
    xm_l = BEVEL_X + 0.5 * dx_c
    zm_l = CROWN_Z_CENTER + r_crown - math.sqrt(r_crown ** 2 - (0.5 * dx_c) ** 2)
    xm_r = ENC_L - xm_l

    with BuildLine(Plane.XZ) as bl_crown:
        Line((0.0, h_shelf), (ENC_L, h_shelf))
        Line((ENC_L, h_shelf), (ENC_L, CROWN_Z_EDGE + BEVEL_X))
        Line((ENC_L, CROWN_Z_EDGE + BEVEL_X), (ENC_L - BEVEL_X, CROWN_Z_EDGE))
        ThreePointArc((ENC_L - BEVEL_X, CROWN_Z_EDGE), (xm_r, zm_l), (x_flat_r, CROWN_Z_CENTER))
        Line((x_flat_r, CROWN_Z_CENTER), (x_flat_l, CROWN_Z_CENTER))
        ThreePointArc((x_flat_l, CROWN_Z_CENTER), (xm_l, zm_l), (BEVEL_X, CROWN_Z_EDGE))
        Line((BEVEL_X, CROWN_Z_EDGE), (0.0, CROWN_Z_EDGE + BEVEL_X))
        Line((0.0, CROWN_Z_EDGE + BEVEL_X), (0.0, h_shelf))
    crown_prism = extrude(make_face(bl_crown.line), amount=Y_MAX + 2.0, both=True)

    y_bevel = 0.55
    with BuildLine(Plane.YZ) as bl_yenv:
        Line((Y_MIN, h_shelf + 0.5), (Y_MAX, h_shelf + 0.5))
        Line((Y_MAX, h_shelf + 0.5), (Y_MAX, CROWN_Z_CENTER + y_bevel + 0.70))
        Line((Y_MAX, CROWN_Z_CENTER + y_bevel + 0.70), (Y_MAX - y_bevel - 0.70, CROWN_Z_CENTER - 0.10))
        Line((Y_MAX - y_bevel - 0.70, CROWN_Z_CENTER - 0.10), (Y_MIN + y_bevel + 0.70, CROWN_Z_CENTER - 0.10))
        Line((Y_MIN + y_bevel + 0.70, CROWN_Z_CENTER - 0.10), (Y_MIN, CROWN_Z_CENTER + y_bevel + 0.70))
        Line((Y_MIN, CROWN_Z_CENTER + y_bevel + 0.70), (Y_MIN, h_shelf + 0.5))
    y_env_prism = extrude(make_face(bl_yenv.line), amount=ENC_L + 4.0, dir=(1, 0, 0)).translate((-2.0, 0.0, 0.0))

    pod_clip = _rounded_rect_prism(0.0, ENC_L, Y_MIN, Y_MAX, CROWN_Z_CENTER - 0.20, h_shelf, CORNER_R)
    pod_raw = pod_clip & crown_prism & y_env_prism

    lug_y0 = 0.5 * SLOT_LEN_Y       # 16.30 mm
    xe = CORNER_R + 1.0             # 7.50 mm
    bar_in_x = -SLOT_X              # -4.30 mm

    bar_flat = PosBox(-WING_EXT, bar_in_x, 0.0, lug_y0 + 0.50, 0.0, BAR_H)
    bar_top_edges = [
        e for e in bar_flat.edges()
        if abs(e.bounding_box().min.Z - BAR_H) < 0.03 and abs(e.bounding_box().max.Z - BAR_H) < 0.03
        and not (abs(e.bounding_box().min.Y) < 0.03 and abs(e.bounding_box().max.Y) < 0.03)
        and not (abs(e.bounding_box().min.Y - (lug_y0 + 0.50)) < 0.03 and abs(e.bounding_box().max.Y - (lug_y0 + 0.50)) < 0.03)
    ]
    if bar_top_edges:
        for r_try in (0.55, 0.45):
            try:
                bar_flat = fillet(bar_top_edges, radius=r_try)
                break
            except Exception:
                continue

    rail_prism = extrude(
        Plane.XY * Rectangle(xe + WING_EXT, Y_MAX - lug_y0).translate((0.5 * (xe - WING_EXT), 0.5 * (Y_MAX + lug_y0), 0.0)),
        amount=WING_BUTT_H + 2.0,
    )
    rail_outer_corner = [
        e for e in rail_prism.edges()
        if abs(e.bounding_box().min.X - (-WING_EXT)) < 0.05 and abs(e.bounding_box().max.X - (-WING_EXT)) < 0.05
        and abs(e.bounding_box().min.Y - Y_MAX) < 0.05 and abs(e.bounding_box().max.Y - Y_MAX) < 0.05
    ]
    if rail_outer_corner:
        rail_prism = fillet(rail_outer_corner, radius=3.60)

    x_foot_end = -3.80
    x_belly_join = 4.50
    z_belly_join = 3.35
    x_top_knee = 0.00
    slope = (WING_BUTT_H - BAR_H) / (x_top_knee - (-WING_EXT))
    z_far = BAR_H - slope * 1.0
    with BuildLine(Plane.XZ) as bl_env:
        Line((-WING_EXT - 1.0, 0.00), (x_foot_end, 0.00))
        Line((x_foot_end, 0.00), (x_belly_join, z_belly_join))
        Line((x_belly_join, z_belly_join), (xe + 1.0, z_belly_join))
        Line((xe + 1.0, z_belly_join), (xe + 1.0, WING_BUTT_H))
        Line((xe + 1.0, WING_BUTT_H), (x_top_knee, WING_BUTT_H))
        Line((x_top_knee, WING_BUTT_H), (-WING_EXT - 1.0, z_far))
        Line((-WING_EXT - 1.0, z_far), (-WING_EXT - 1.0, 0.00))
    rail_solid = rail_prism & extrude(make_face(bl_env.line), amount=30.0, both=True)

    knee_edges = [
        e for e in rail_solid.edges()
        if abs(e.bounding_box().min.X - x_foot_end) < 0.05 and abs(e.bounding_box().max.X - x_foot_end) < 0.05
        and abs(e.bounding_box().min.Z) < 0.05 and abs(e.bounding_box().max.Z) < 0.05
    ]
    if knee_edges:
        for r_k in (2.50, 2.00, 1.50):
            try:
                rail_solid = fillet(knee_edges, radius=r_k)
                break
            except Exception:
                continue

    rail_top_edges = [
        e for e in rail_solid.edges()
        if (abs(e.bounding_box().min.Y - lug_y0) < 0.05 and abs(e.bounding_box().max.Y - lug_y0) < 0.05
            or abs(e.bounding_box().min.Y - Y_MAX) < 0.05 and abs(e.bounding_box().max.Y - Y_MAX) < 0.05)
        and e.bounding_box().min.Z > BAR_H + 0.02 and e.bounding_box().max.X < CORNER_R + 0.05
        and not (abs(e.bounding_box().min.Z - WING_BUTT_H) < 0.05 and abs(e.bounding_box().max.Z - WING_BUTT_H) < 0.05)
    ]
    if rail_top_edges:
        for r_try in (0.55, 0.45):
            try:
                rail_solid = fillet(rail_top_edges, radius=r_try)
                break
            except Exception:
                continue

    wq = bar_flat + rail_solid
    z0_w = [
        e for e in wq.edges()
        if abs(e.bounding_box().min.Z) < 0.03 and abs(e.bounding_box().max.Z) < 0.03
        and not (abs(e.bounding_box().min.Y) < 0.03 and abs(e.bounding_box().max.Y) < 0.03)
        and e.bounding_box().max.X < bar_in_x + 0.05
    ]
    if z0_w:
        wq = chamfer(z0_w, length=WING_Z0_CHAMFER)

    qbox = PosBox(-WING_EXT - 1.0, x_mid, 0.0, Y_MAX + 1.0, -1.0, h_shelf + 1.0)
    q = (pod_raw + wq) & qbox
    half_l = q + q.mirror(Plane.XZ)
    full_base = half_l + half_l.mirror(Plane.YZ.offset(x_mid))
    assert len(full_base.solids()) == 1, f"Base fractured into {len(full_base.solids())} solids!"
    return full_base


def _build_tongue_and_clr(h_shelf, radial_clr=0.12):
    """Symmetric DRC 10 slotted cantilever snap tabs @ SNAP_TAB_CY=-1.50 (4.55 mm clear south of Y=+9.10 top mic trench!)."""
    y_tongue_start = -14.50
    tongue_outer = _rounded_rect_prism(
        CAV_X0 - TONGUE_T, CAV_X1 + TONGUE_T,
        y_tongue_start - 1.00, CAV_Y1 + TONGUE_T,
        h_shelf - 0.10, h_shelf + TONGUE_H, 3.65,
    )
    tongue_inner = _rounded_rect_prism(
        CAV_X0, CAV_X1, CAV_Y0 - 0.50, CAV_Y1,
        h_shelf - 0.20, h_shelf + TONGUE_H + 0.20, CAV_CORNER_R,
    )
    tongue = (tongue_outer - tongue_inner) - PosBox(
        -10.0, ENC_L + 10.0, Y_MIN - 5.0, y_tongue_start, h_shelf - 0.50, h_shelf + TONGUE_H + 0.50
    )

    tab_cy, tab_half_y, slot_w = SNAP_TAB_CY, SNAP_TAB_HALF_Y, SNAP_SLOT_W
    bead_p = 0.58
    z_lip_top = h_shelf + 1.25
    z_crest0 = z_lip_top + bead_p
    z_crest1 = z_crest0 + 0.52
    z_top_end = z_crest1 + bead_p

    tx_l = CAV_X0 - TONGUE_T
    with BuildLine(Plane.XZ) as bl_l:
        Line((tx_l + 0.15, z_lip_top), (tx_l, z_lip_top))
        Line((tx_l, z_lip_top), (tx_l - bead_p, z_crest0))
        Line((tx_l - bead_p, z_crest0), (tx_l - bead_p, z_crest1))
        Line((tx_l - bead_p, z_crest1), (tx_l, z_top_end))
        Line((tx_l, z_top_end), (tx_l + 0.15, z_top_end))
        Line((tx_l + 0.15, z_top_end), (tx_l + 0.15, z_lip_top))
    bead_l = extrude(make_face(bl_l.line), amount=tab_half_y, both=True).translate((0.0, tab_cy, 0.0))
    bead_r = bead_l.mirror(Plane.YZ.offset(0.5 * ENC_L))

    relief_l = (
        PosBox(tx_l - 0.50, CAV_X0 + 0.20, tab_cy - tab_half_y - slot_w, tab_cy - tab_half_y, h_shelf + 0.35, h_shelf + TONGUE_H + 0.30)
        + PosBox(tx_l - 0.50, CAV_X0 + 0.20, tab_cy + tab_half_y, tab_cy + tab_half_y + slot_w, h_shelf + 0.35, h_shelf + TONGUE_H + 0.30)
    )
    relief_r = relief_l.mirror(Plane.YZ.offset(0.5 * ENC_L))
    tongue = (tongue + bead_l + bead_r) - relief_l - relief_r

    clr_outer = _rounded_rect_prism(
        CAV_X0 - TONGUE_T - radial_clr, CAV_X1 + TONGUE_T + radial_clr,
        y_tongue_start - 1.10, CAV_Y1 + TONGUE_T + radial_clr,
        h_shelf - 0.10, h_shelf + TONGUE_H + 0.15, 3.65 + radial_clr,
    ) - PosBox(-10.0, ENC_L + 10.0, Y_MIN - 5.0, y_tongue_start - 0.10, h_shelf - 0.50, h_shelf + TONGUE_H + 0.50)

    poc_p = bead_p + radial_clr
    poc_clr_z = 0.12
    with BuildLine(Plane.XZ) as bl_pl:
        Line((tx_l + 0.15, z_lip_top - poc_clr_z), (tx_l - radial_clr, z_lip_top - poc_clr_z))
        Line((tx_l - radial_clr, z_lip_top - poc_clr_z), (tx_l - poc_p, z_crest0 - poc_clr_z))
        Line((tx_l - poc_p, z_crest0 - poc_clr_z), (tx_l - poc_p, z_crest1 + poc_clr_z))
        Line((tx_l - poc_p, z_crest1 + poc_clr_z), (tx_l - radial_clr, z_top_end + poc_clr_z))
        Line((tx_l - radial_clr, z_top_end + poc_clr_z), (tx_l + 0.15, z_top_end + poc_clr_z))
        Line((tx_l + 0.15, z_top_end + poc_clr_z), (tx_l + 0.15, z_lip_top - poc_clr_z))
    poc_l = extrude(make_face(bl_pl.line), amount=tab_half_y + 0.25, both=True).translate((0.0, tab_cy, 0.0))
    poc_r = poc_l.mirror(Plane.YZ.offset(0.5 * ENC_L))
    clr_outer = clr_outer + poc_l + poc_r

    snap_meta = [
        {
            "name": "Left_-X_Cantilever_Snap",
            "tongue_h": TONGUE_H,
            "net_interference_mm": round(bead_p - radial_clr, 3),
            "bead_peak_pt": [round(tx_l - bead_p + 0.08, 3), tab_cy, round(0.5 * (z_crest0 + z_crest1), 3)],
            "lid_lip_pt": [round(tx_l - radial_clr - 0.10, 3), tab_cy, round(h_shelf + 0.60, 3)],
        },
        {
            "name": "Right_+X_Cantilever_Snap",
            "tongue_h": TONGUE_H,
            "net_interference_mm": round(bead_p - radial_clr, 3),
            "bead_peak_pt": [round(ENC_L - (tx_l - bead_p + 0.08), 3), tab_cy, round(0.5 * (z_crest0 + z_crest1), 3)],
            "lid_lip_pt": [round(ENC_L - (tx_l - radial_clr - 0.10), 3), tab_cy, round(h_shelf + 0.60, 3)],
        },
    ]
    return tongue, clr_outer, snap_meta


def _build_v8r_base_and_lid_geometry():
    """Build canonical v8r (Right Chest: USB-C down @ -Y, TOP-INNER +X mic trench @ Y=+9.10, +X inboard paddle)."""
    xiao_cx = 34.21
    xiao_base = component_lib.place(C6, cx=xiao_cx, cy=XIAO_CY, belly_down=False, rotation_deg=-90.0, well_floor_z=FLOOR_Z)
    xiao_bx0, xiao_by0, xiao_bx1, xiao_by1 = xiao_base["bbox"]  # [25.32, -18.45, 43.10, +2.505]

    div_lipo_x0, div_lipo_x1 = 23.75, 25.00
    haptic_cx, haptic_cy = 30.15, HAPTIC_CY         # 100% on X=23.5..39.5 flat crown plateau; >=1.10 mm solid lipo_div wall!
    mic_cx, mic_cy = 51.40, MIC_CY                  # Top-Right (+X, +Y), outer rim tangent to CAV_X1=59.80 & CAV_Y1=+17.50!
    sw_cx, sw_cy = 51.20, SW_CY                     # Mid-Right, fused cleanly into MK1 south rim!

    # 1. Outer Base shell + symmetric DRC 10 snaps
    base_outer = _build_v8_winged_crown_base_outer(h_shelf=H_SHELF)
    base_cav = _rounded_rect_prism(CAV_X0, CAV_X1, CAV_Y0, CAV_Y1, FLOOR_Z, H_SHELF + 1.0, CAV_CORNER_R)
    tongue, clr_outer, snap_meta = _build_tongue_and_clr(H_SHELF, radial_clr=0.12)
    base = (base_outer - base_cav) + tongue

    # 2. LiPo Retaining Divider (1.25 mm wall fused into -Y shell; open north wire exit!)
    lipo_div_bot = PosBox(div_lipo_x0, div_lipo_x1, CAV_Y0 - 0.10, +12.00, FLOOR_Z - 0.10, FLOOR_Z + 1.40)
    lipo_div_top = PosBox(div_lipo_x0, div_lipo_x1, CAV_Y0 + 0.05, +12.00, FLOOR_Z + 1.35, FLOOR_Z + 2.60)
    base = base + lipo_div_bot + lipo_div_top

    # 3. XIAO ESP32-C6 Upright Ledges + Grounded Backstop (0 floating cantilevers!) + 1.30 mm Under-Trough
    pier_fl = PosBox(div_lipo_x0, xiao_bx0 + 0.55, CAV_Y0 - 0.10, xiao_by0 + 2.00, FLOOR_Z - 0.10, XIAO_PCB_BOT_Z)
    pier_fr = PosBox(xiao_bx1 - 0.55, xiao_bx1 + 1.35, CAV_Y0 - 0.10, xiao_by0 + 2.00, FLOOR_Z - 0.10, XIAO_PCB_BOT_Z)
    pier_bl = PosBox(div_lipo_x0, xiao_bx0 + 1.95, xiao_by1 - 1.95, xiao_by1 + 0.50, FLOOR_Z - 0.10, XIAO_PCB_BOT_Z)
    pier_br = PosBox(xiao_bx1 - 1.95, xiao_bx1 + 1.35, xiao_by1 - 1.95, xiao_by1 + 0.50, FLOOR_Z - 0.10, XIAO_PCB_BOT_Z)
    xiao_backstop = (
        PosBox(div_lipo_x0, xiao_bx1 + 1.35, xiao_by1 + 0.12, xiao_by1 + 1.32, FLOOR_Z - 0.10, XIAO_RF_TOP_Z)
        - PosBox(31.20, 37.20, xiao_by1 + 0.02, xiao_by1 + 1.42, FLOOR_Z - 0.35, FLOOR_Z + 1.40)
    )
    # Side rails lock XIAO laterally at all 4 corners while leaving Y=-15.60..+0.55 wide open at Z=4.00..5.00
    # so D0-D5 bottom-pad wires glide straight under XIAO on v8l (and cross-board jumpers on v8r)!
    xiao_right_rail = (
        PosBox(xiao_bx1 + 0.10, xiao_bx1 + 1.35, CAV_Y0 - 0.10, -15.60, FLOOR_Z - 0.10, FLOOR_Z + 1.40)
        + PosBox(xiao_bx1 + 0.10, xiao_bx1 + 1.35, +0.55, xiao_by1 + 1.32, FLOOR_Z - 0.10, FLOOR_Z + 1.40)
    )
    xiao_under_trough = (
        PosBox(26.60, xiao_bx1 + 0.25, -15.60, +0.40, FLOOR_Z - 0.30, FLOOR_Z + 0.10)
        + PosBox(27.60, 40.80, -15.50, xiao_by1 + 0.12, FLOOR_Z - 0.30, FLOOR_Z + 0.10)
        + PosBox(31.20, 37.20, xiao_by1 + 0.02, xiao_by1 + 1.42, FLOOR_Z - 0.30, FLOOR_Z + 0.10)
    )
    base = (base + _union_shapes([pier_fl, pier_fr, pier_bl, pier_br, xiao_backstop, xiao_right_rail])) - xiao_under_trough

    # 4. 1034 Coin Haptic Motor Pocket (0.60 mm chest floor + 1.25 mm 3-wall-fused C-collar, open East side!)
    haptic_pocket = Cylinder(
        radius=0.5 * HAPTIC_POCKET_D,
        height=HAPTIC_RECESS + 0.15,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).translate((haptic_cx, haptic_cy, FLOOR_Z - HAPTIC_RECESS))
    haptic_collar = (
        Cylinder(radius=0.5 * HAPTIC_POCKET_D + 1.25, height=1.50, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (haptic_cx, haptic_cy, FLOOR_Z - 0.10)
        )
        - Cylinder(radius=0.5 * HAPTIC_POCKET_D, height=1.70, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (haptic_cx, haptic_cy, FLOOR_Z - 0.20)
        )
        - PosBox(haptic_cx + 1.50, haptic_cx + 8.00, haptic_cy - 8.00, haptic_cy + 8.00, FLOOR_Z - 0.10, FLOOR_Z + 1.60)
    ) & PosBox(div_lipo_x0, CAV_X1, CAV_Y0, CAV_Y1 + 0.10, FLOOR_Z - 0.20, FLOOR_Z + 1.50)
    base = (base + haptic_collar) - haptic_pocket

    # 5. INMP441 Mic Cup at TOP-INNER (51.40, +9.10) + 100% OPEN-TOP +X 2.40x1.50 mm U-TRENCH (ZERO ROOF!)
    r_in = 0.5 * MIC_CUP_ID         # 7.20 mm
    r_out = r_in + MIC_WALL         # 8.40 mm
    mic_cup_raw = (
        Cylinder(radius=r_out, height=4.05, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((mic_cx, mic_cy, FLOOR_Z - 0.10))
        - Cylinder(radius=r_in, height=4.25, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((mic_cx, mic_cy, FLOOR_Z - 0.20))
    )
    # Fuse cleanly into +X and +Y tongues above H_SHELF=5.80 (zero 0.05 mm hairline gaps, 0.000 mm^3 Lid collision!)
    mic_cup_bot = mic_cup_raw & PosBox(CAV_X0, CAV_X1 + 0.10, CAV_Y0, CAV_Y1 + 0.10, FLOOR_Z - 0.5, 5.45)
    mic_cup_top = mic_cup_raw & PosBox(CAV_X0, CAV_X1 + 0.10, CAV_Y0 + 0.10, CAV_Y1 + 0.10, 5.40, 7.95)
    mic_shelf = (
        Cylinder(radius=r_in + 0.05, height=(MIC_SHELF_Z - FLOOR_Z) + 0.10, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (mic_cx, mic_cy, FLOOR_Z - 0.10)
        )
        - Cylinder(radius=6.60, height=(MIC_SHELF_Z - FLOOR_Z) + 0.30, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (mic_cx, mic_cy, FLOOR_Z - 0.20)
        )
    )
    mic_seal_ring = (
        Cylinder(radius=3.00, height=(MIC_SHELF_Z - FLOOR_Z) + 0.10, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (mic_cx, mic_cy, FLOOR_Z - 0.10)
        )
        - Cylinder(radius=1.50, height=(MIC_SHELF_Z - FLOOR_Z) + 0.30, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (mic_cx, mic_cy, FLOOR_Z - 0.20)
        )
    )
    mic_duct_bot = PosBox(mic_cx, CAV_X1 + 0.15, mic_cy - 2.40, mic_cy + 2.40, FLOOR_Z - 0.10, H_SHELF)
    mic_duct_top = PosBox(mic_cx, CAV_X1 + 0.10, mic_cy - 2.40, mic_cy + 2.40, H_SHELF - 0.05, MIC_SHELF_Z)
    mic_open_trench = PosBox(mic_cx, ENC_L + 1.00, mic_cy - 1.20, mic_cy + 1.20, 4.65, 9.50)
    mic_plenum = Cylinder(radius=1.50, height=(8.20 - 4.65), align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((mic_cx, mic_cy, 4.65))
    # Wide-open West + SW wire exit facing XIAO D2-D5 (merges cleanly into 1 continuous rim opening -> zero thin slivers!)
    mic_wire_notch_w = PosBox(mic_cx - r_out - 0.50, mic_cx - 4.80, mic_cy - 5.50, mic_cy + 3.00, 6.25, 8.20)
    base = (base + mic_cup_bot + mic_cup_top + mic_shelf + mic_seal_ring + mic_duct_bot + mic_duct_top) - mic_open_trench - mic_plenum - mic_wire_notch_w

    # 6. SW1 Upright Stationary Cradle @ (51.20, -3.65), fused monolithically into MK1 south rim!
    sw_wn = 1.20
    sw_ws = 1.10                    # Extra +0.10 mm open iron room above Bay B GND rail @ Y=-8.90!
    sw_ew = 1.50
    sw_z1 = FLOOR_Z + 2.20
    sw_n = PosBox(sw_cx - SW_HALF_C, sw_cx + SW_HALF_C + sw_ew, sw_cy + SW_HALF_C, sw_cy + SW_HALF_C + sw_wn, FLOOR_Z - 0.10, sw_z1)
    sw_s = PosBox(sw_cx - SW_HALF_C, sw_cx + SW_HALF_C + sw_ew, sw_cy - SW_HALF_C - sw_ws, sw_cy - SW_HALF_C, FLOOR_Z - 0.10, sw_z1)
    sw_e = PosBox(sw_cx + SW_HALF_C, sw_cx + SW_HALF_C + sw_ew, sw_cy - SW_HALF_C - sw_ws, sw_cy + SW_HALF_C + sw_wn, FLOOR_Z - 0.10, sw_z1)
    sw_leg_relief = (
        PosBox(sw_cx - SW_HALF_C - 0.40, sw_cx - SW_HALF_C + 0.85, sw_cy - SW_HALF_C, sw_cy + SW_HALF_C, FLOOR_Z - 0.25, FLOOR_Z + 0.10)
        + PosBox(sw_cx + SW_HALF_C - 0.85, sw_cx + SW_HALF_C + 0.60, sw_cy + 2.25 - 0.90, sw_cy + 2.25 + 0.90, FLOOR_Z - 0.25, FLOOR_Z + 1.45)
        + PosBox(sw_cx + SW_HALF_C - 0.85, sw_cx + SW_HALF_C + 0.60, sw_cy - 2.25 - 0.90, sw_cy - 2.25 + 0.90, FLOOR_Z - 0.25, FLOOR_Z + 1.45)
    )
    base = (base + sw_n + sw_s + sw_e) - sw_leg_relief

    # 7. v8.0 TWO-BAY OPEN-WORKROOM MIDSECTION BODY-CRADLE NUBS (Z=4.00..5.15 mm — >=2.0-3.0 mm iron room everywhere!)
    #    - Bay A (Top-Center Haptic Driver right next to 1034 motor @ X=35.5..43.0, Y=+3.85..+17.50):
    #        * Q1 (2N2222 TO-92, generous 5.35x5.35 @ X=36.45..41.80, Y=+11.60..+16.95, FLAT UP, legs pointing DOWN!)
    #        * R3 (330R, generous 2.65 mm lane @ X=35.80..42.40, Y=+3.85..+6.50, right along grounded XIAO backstop!)
    #    - Bay B (Bottom-Inboard Power & Divider right next to XIAO D0 @ X=44.5..59.8, Y=-18.60..-7.92):
    #        * D1 (Vertical SMA DO-214AC, generous 3.30 mm lane @ X=45.45..48.75, span BAT+@-17.45 -> D1-A@-13.55!)
    #        * R1 (220k @ Y=-16.20..-13.60) & R2 (220k @ Y=-12.80..-10.20), centered BAT+@-17.45 & GND@-8.90 keepers!
    guide_ribs = _union_shapes([
        # Bay A: Q1 (5.35x5.35 @ X=36.45..41.80, Y=11.60..16.95) & R3 (Y=3.85..6.50)
        PosBox(35.55, 36.45, 12.60, 15.95, FLOOR_Z - 0.10, GUIDE_Z1),   # Q1-W nub (clear of 1034 pocket @ X<=35.45!)
        PosBox(41.80, 42.75, 12.60, 15.95, FLOOR_Z - 0.10, GUIDE_Z1),   # Q1-E nub (clear of MK1 cup!)
        PosBox(37.60, 40.65, 16.95, 17.55, FLOOR_Z - 0.10, GUIDE_Z1),   # Q1-N top stop fused into +Y wall
        PosBox(37.60, 40.80,  6.50,  7.40, FLOOR_Z - 0.10, GUIDE_Z1),   # R3-N midsection nub (leaves Q1 legs @ Y=8..11.6 wide open!)
        # Bay B: D1 (3.30 mm lane @ X=45.45..48.75) + R1 (Y=-16.25..-13.70) + R2 (Y=-12.80..-10.25) + BAT+ (-17.55) / GND (-8.85) keepers!
        PosBox(44.35, 45.45, -16.80, -14.80, FLOOR_Z - 0.10, GUIDE_Z1), # D1-W midsection nub (fused monolithically into xiao_right_rail, 0 hairline slit!)
        PosBox(48.75, 49.70, -16.80, -14.80, FLOOR_Z - 0.10, GUIDE_Z1), # D1-E midsection nub (leaves 2.70 mm wide-open A0 bay!)
        PosBox(52.60, 55.60, -18.65, -18.00, FLOOR_Z - 0.10, GUIDE_Z1), # BAT+ south keeper stub (fused into -Y wall; B1-B3 wide open!)
        PosBox(52.60, 55.60, -17.15, -16.25, FLOOR_Z - 0.10, GUIDE_Z1), # R1-S / BAT+ north midsection nub (0.90 mm thick, DRC 46 PASS!)
        PosBox(52.60, 55.60, -13.70, -12.80, FLOOR_Z - 0.10, GUIDE_Z1), # R1/R2 midsection divider nub (0.90 mm thick, DRC 46 PASS!)
        PosBox(52.60, 55.60, -10.25,  -9.35, FLOOR_Z - 0.10, GUIDE_Z1), # R2-N / GND south keeper nub (0.90 mm thick, GND @ -8.85!)
    ]) & _rounded_rect_prism(CAV_X0, CAV_X1, CAV_Y0, CAV_Y1, FLOOR_Z - 0.20, FLOOR_Z + 1.60, CAV_CORNER_R)
    base = base + guide_ribs

    # Base assertions (exact v8r geometry)
    assert base.is_inside((34.21, xiao_by1 + 0.60, 8.00)), "Monolithic XIAO +Y backstop missing!"
    assert not base.is_inside((34.21, xiao_by1 + 0.60, 4.60)), "XIAO BAT+/BAT- floor arch blocked!"
    for _xp in (29.40, 39.00):
        assert base.is_inside((_xp, xiao_by1 + 0.60, 3.85)) and base.is_inside((_xp, xiao_by1 + 0.60, 4.20)), f"xiao_backstop pillar floating at X={_xp}!"
    assert not base.is_inside((haptic_cx, haptic_cy, 3.60)), "1034 motor pocket not recessed to Z=3.40!"
    assert base.is_inside((haptic_cx, haptic_cy, 3.10)), "1034 motor 0.60 mm crown floor breached!"
    for _xm in (mic_cx, 56.00, 60.50, 62.20, ENC_L - 0.20):
        assert not base.is_inside((_xm, mic_cy, 4.75)), f"Mic +X U-trench lower bore blocked at X={_xm:.2f}!"
        assert not base.is_inside((_xm, mic_cy, 5.75)), f"Mic +X U-trench not open-top at X={_xm:.2f}!"
        assert not base.is_inside((_xm, mic_cy, 7.20)), f"Mic +X U-trench overhang detected at X={_xm:.2f}!"
    for _ys in (mic_cy - 1.80, mic_cy + 1.80):
        assert base.is_inside((CAV_X1, _ys, 4.90)) and base.is_inside((CAV_X1, _ys, 5.50)), f"East +X mic duct leak crack at Y={_ys}!"
        assert base.is_inside((56.00, _ys, 5.20)) and base.is_inside((56.00, _ys, 6.08)), f"Mic +X sealing wall missing at Y={_ys}!"
    assert base.is_inside((61.50, mic_cy, 4.30)), "Mic +X U-trench floor breached!"
    assert not base.is_inside((mic_cx, mic_cy, 6.05)), "Mic center acoustic plenum blocked at shelf!"
    for _nm, _box in (
        ("Q1 max-spec TO-92 (5.20x5.20)", PosBox(36.53, 41.73, 11.68, 16.88, FLOOR_Z + 0.05, FLOOR_Z + 4.60)),
        ("R3 max 1/4W (6.5x2.5)",         PosBox(35.85, 42.35,  3.93,  6.43, FLOOR_Z + 0.05, FLOOR_Z + 2.55)),
        ("D1 max-spec SMA (2.92x5.28)",   PosBox(45.64, 48.56, -18.25, -12.97, FLOOR_Z + 0.05, FLOOR_Z + 2.40)),
        ("SW1 +0.50mm east leg knees",    PosBox(54.22, 54.72, -1.80, -1.00, FLOOR_Z + 0.05, FLOOR_Z + 1.20) + PosBox(54.22, 54.72, -6.30, -5.50, FLOOR_Z + 0.05, FLOOR_Z + 1.20)),
        ("R1 max 1/4W (6.6x2.5)",         PosBox(50.80, 57.40, -16.22, -13.72, FLOOR_Z + 0.05, FLOOR_Z + 2.55)),
        ("R2 max 1/4W (6.6x2.5)",         PosBox(50.80, 57.40, -12.77, -10.27, FLOOR_Z + 0.05, FLOOR_Z + 2.55)),
    ):
        _ci = base.intersect(_box)
        _cv = sum(s.volume for s in _ci.solids()) if _ci and hasattr(_ci, "solids") and len(_ci.solids()) > 0 else 0.0
        assert _cv < 1e-4, f"FAIL [v8r Max-Spec Fit]: {_nm} collides with Base ({_cv:.4f} mm^3)!"

    # 8. 100% EMPTY SMOOTH LID for v8r (paddle on +X inboard half, USB-C straight DOWN at -Y!)
    hull_solid = _build_pebble_hull(H_TOTAL)
    hull = hull_solid - _rounded_rect_prism(CAV_X0, CAV_X1, CAV_Y0, CAV_Y1, FLOOR_Z, LID_CEIL_Z, CAV_CORNER_R)
    lid_raw = hull - PosBox(-10.0, ENC_L + 10.0, -30.0, 30.0, -5.0, H_SHELF)
    lid_base = lid_raw - clr_outer

    hinge_x0, paddle_x1 = 38.00, 59.20
    btn_cx = 48.80
    pad_outer = _rounded_rect_prism(
        hinge_x0 - 4.0, paddle_x1 + SLOT_GAP, PADDLE_Y0 - SLOT_GAP, PADDLE_Y1 + SLOT_GAP,
        LID_CEIL_Z - 0.25, H_TOTAL + 0.35, PADDLE_CORNER_R + SLOT_GAP,
    )
    pad_inner = _rounded_rect_prism(
        hinge_x0 - 4.0, paddle_x1, PADDLE_Y0, PADDLE_Y1,
        LID_CEIL_Z - 0.35, H_TOTAL + 0.45, PADDLE_CORNER_R,
    )
    u_slot = (pad_outer - pad_inner).intersect(
        PosBox(hinge_x0, paddle_x1 + SLOT_GAP + 1.0, PADDLE_Y0 - SLOT_GAP - 1.0, PADDLE_Y1 + SLOT_GAP + 1.0, LID_CEIL_Z - 0.30, H_TOTAL + 0.40)
    )
    strap_w = 4.40
    hinge_relief_bot = PosBox(hinge_x0 - 0.20, hinge_x0 + 3.40, PADDLE_Y0, PADDLE_Y0 + strap_w, LID_CEIL_Z - 0.10, H_TOTAL - HINGE_THICK)
    hinge_relief_top = PosBox(hinge_x0 - 0.20, hinge_x0 + 3.40, PADDLE_Y1 - strap_w, PADDLE_Y1, LID_CEIL_Z - 0.10, H_TOTAL - HINGE_THICK)
    hinge_split = extrude(
        Plane.XY.offset(LID_CEIL_Z - 0.25) * SlotOverall((PADDLE_Y1 - PADDLE_Y0) - 2.0 * strap_w - 0.60, SLOT_GAP).rotate(Axis.Z, 90.0),
        amount=(H_TOTAL - LID_CEIL_Z) + 0.65,
    ).translate((hinge_x0 + 0.5 * SLOT_GAP, BTN_CY, 0.0))

    moat_out = _rounded_rect_prism(btn_cx - 7.80, btn_cx + 7.80, BTN_CY - 8.80, BTN_CY + 8.80, H_TOTAL - 0.40, H_TOTAL + 0.25, 2.40)
    moat_in = _rounded_rect_prism(btn_cx - 6.60, btn_cx + 6.60, BTN_CY - 7.60, BTN_CY + 7.60, H_TOTAL - 0.45, H_TOTAL + 0.35, 1.40)
    tactile_moat = moat_out - moat_in
    grip_cuts = None
    for dy in (-3.20, 0.00, +3.20):
        g = extrude(Plane.XY.offset(H_TOTAL - 0.40) * SlotOverall(9.60, 1.35), amount=0.65).translate((btn_cx, BTN_CY + dy, 0.0))
        grip_cuts = g if grip_cuts is None else (grip_cuts + g)

    sw_nub = Cylinder(
        radius=1.80,
        height=(LID_CEIL_Z - SW_NUB_Z0) + 0.20,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).translate((sw_cx, sw_cy, SW_NUB_Z0))
    lm = lid_base - u_slot - (hinge_relief_bot + hinge_relief_top) - hinge_split - tactile_moat - grip_cuts + sw_nub

    # Thumbnail pry dimple on -X south corner (Y=-12.50..-7.50, cleanly south of SNAP_TAB_CY=-1.50 relief slot @ -6.35!)
    pry = PosBox(-0.50, 0.70, -12.50, -7.50, H_SHELF + 0.35, H_SHELF + 1.15)
    lm = lm - pry

    # 1-Piece Solid -Y Stadium USB-C Cutout (USB-C straight DOWN!)
    usb_x = xiao_base["usb_xy"][0]
    usb_slot = extrude(Plane.XZ * SlotOverall(11.60, 4.20), amount=WALL_USB + 2.40, dir=(0, -1, 0)).translate(
        (usb_x, CAV_Y0 + 0.80, XIAO_USB_CENTER_Z)
    )
    lm = lm - usb_slot

    # Return pre-LED mated lid so v8r and v8l each cut their exact non-mirrored XIAO LED windows!
    return base, lm, snap_meta


def build_v8_variant(side: str, base_r, lm_r, snap_meta, artifact_dir=DEFAULT_ARTIFACT_DIR):
    """Build & verify either 'r' (Right Chest) or 'l' (Left Chest) with exact non-mirrored XIAO LED positions!"""
    assert side in ("r", "l")
    tag = f"v8{side}"
    is_left = (side == "l")
    x_mid = 0.5 * ENC_L

    if is_left:
        base = base_r.mirror(Plane.YZ.offset(x_mid))
        lm = lm_r.mirror(Plane.YZ.offset(x_mid))
        xiao_cx = ENC_L - 34.21      # 28.79 mm
        haptic_cx = ENC_L - 30.15    # 32.85 mm
        mic_cx = ENC_L - 51.40       # 11.60 mm
        sw_cx = ENC_L - 51.20        # 11.80 mm
        lipo_x0 = ENC_L - 23.50      # 39.50 mm
        side_desc = "Left Chest (USB-C DOWN @ -Y, Top-Inner -X Open Mic Facing Polar H10)"
    else:
        base = base_r
        lm = lm_r
        xiao_cx = 34.21
        haptic_cx = 30.15
        mic_cx = 51.40
        sw_cx = 51.20
        lipo_x0 = 3.50
        side_desc = "Right Chest (USB-C DOWN @ -Y, Top-Inner +X Open Mic Facing Polar H10)"

    # Exact non-mirrored XIAO ESP32-C6 placement (USB-C always points DOWN at -Y!)
    xiao_base = component_lib.place(C6, cx=xiao_cx, cy=XIAO_CY, belly_down=False, rotation_deg=-90.0, well_floor_z=FLOOR_Z)
    xiao_bx0, xiao_by0, xiao_bx1, xiao_by1 = xiao_base["bbox"]

    # Cut exact CHG1 & D4 0.40 mm translucent PETG LED windows for the real (non-mirrored) XIAO LEDs!
    chg_xy = _c6_front_keepout_xy("CHG1", xiao_cx, XIAO_CY)
    usr_xy = _c6_front_keepout_xy("D4", xiao_cx, XIAO_CY)
    for lx, ly in (chg_xy, usr_xy):
        lm = lm - Cylinder(radius=1.10, height=1.25, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (lx, ly, H_TOTAL - 0.40 - 1.25)
        )
        assert lm.is_inside((lx, ly, H_TOTAL - 0.20)), f"{tag}: LED window breached at ({lx:.2f}, {ly:.2f})!"

    lid_print = lm.rotate(Axis.Y, 180.0).translate((ENC_L, 0.0, H_TOTAL))

    import verify_cad_kernel as _vck
    _vck.check_usb_port_contour(lid_print, None, f"P1_Lid_{tag}", has_usb_port=True)

    inter = base.intersect(lm)
    vol = sum(s.volume for s in inter.solids()) if inter and hasattr(inter, "solids") and len(inter.solids()) > 0 else 0.0
    print(f"ArmoryClicker {tag} ({side_desc}): Lid vol={lid_print.volume:.2f} mm^3 | Mated Interference={vol:.6f} mm^3")
    assert vol < 0.05, f"{tag} Mated collision: {vol:.4f} mm^3"

    # Wing-arm straight belly-to-foot diagonal root check (same exact check as v7.5.8!)
    for x_chk in (-4.3, -3.0, -2.0, -1.0, 0.0, 0.5, 1.0, 1.5, 2.0, 4.5):
        sl = base & Box(0.05, 4.50, 10.0, align=(Align.CENTER, Align.MIN, Align.MIN)).translate((x_chk, 16.25, -0.5))
        area = sl.volume / 0.05
        sbb = sl.bounding_box()
        dz = sbb.max.Z - sbb.min.Z
        assert area >= 11.8, f"FAIL [{tag} Wing Arm]: thin at X={x_chk:+.1f} ({area:.2f} mm^2)!"
        if -1.0 <= x_chk <= 1.0:
            assert dz >= 3.55 and area >= 14.5, f"FAIL [{tag} Wing Root]: X={x_chk:+.1f} hollow (dz={dz:.2f}, area={area:.2f})!"
        if x_chk >= 4.5:
            assert sbb.min.Z >= 3.15, f"FAIL [{tag} Backside Nub]: X={x_chk:+.1f} minZ={sbb.min.Z:.2f}!"

    # 3D Rigid 5.20 x 32.0 x 20.0 mm Polar Clip Sweep @ 35 deg (5.41 mm max throat!)
    clip_l = Box(5.20, 32.00, 20.00, align=(Align.CENTER, Align.CENTER, Align.CENTER)).rotate(Axis.Y, -35.0).translate((-2.10, 0.0, 2.80))
    clip_r = clip_l.mirror(Plane.YZ.offset(x_mid))
    for side_nm, csol in (("Left -X", clip_l), ("Right +X", clip_r)):
        for part_nm, psol in (("Base", base), ("Mated Lid", lm)):
            ci = psol.intersect(csol)
            cv = sum(s.volume for s in ci.solids()) if ci and hasattr(ci, "solids") and len(ci.solids()) > 0 else 0.0
            assert cv < 1e-4, f"FAIL [{tag} Polar Clip Sweep]: {side_nm} hits {part_nm} ({cv:.4f} mm^3)!"

    # Verify clean 3D wire routes inside Base
    pins = xiao_base["pins"]
    if not is_left:
        routes = [
            {"net": "LIPO_BAT+", "color": "#ef4444", "points": [[21.0, +15.0, 6.2], [28.0, +16.0, 6.2], [35.0, +14.5, 6.2]]},
            {"net": "MOTOR-",    "color": "#1e293b", "points": [[35.2, +11.0, 6.0], [40.3, +10.2, 6.0]]},
            {"net": "ADC_D0",    "color": "#06b6d4", "points": [[pins["D0"][0], pins["D0"][1], 7.0], [44.2, -15.5, 7.0], [50.2, -12.0, 6.2]]},
            {"net": "BTN_D1",    "color": "#2563eb", "points": [[pins["D1"][0], pins["D1"][1], 7.0], [45.0, -11.0, 7.0], [47.2, -5.9, 6.2]]},
            {"net": "MIC_D2",    "color": "#8b5cf6", "points": [[pins["D2"][0], pins["D2"][1], 7.4], [44.8, +2.0, 7.8], [46.5, +9.1, 7.8]]},
        ]
    else:
        # v8l: D0-D5 pass cleanly through the deepened 1.30 mm under-XIAO channel (Z=4.40) to left-side SW1/MK1/R1-R2!
        routes = [
            {"net": "LIPO_BAT+", "color": "#ef4444", "points": [[42.0, +15.0, 6.2], [35.0, +16.0, 6.2], [28.0, +14.5, 6.2]]},
            {"net": "MOTOR-",    "color": "#1e293b", "points": [[27.8, +11.0, 6.0], [22.7, +10.2, 6.0]]},
            {"net": "ADC_D0",    "color": "#06b6d4", "points": [[33.0, -12.0, 4.4], [24.0, -12.0, 4.4], [12.8, -12.0, 6.2]]},
            {"net": "BTN_D1",    "color": "#2563eb", "points": [[33.0, -8.5, 4.4], [21.0, -6.5, 4.4], [15.8, -5.9, 6.2]]},
            {"net": "MIC_D2",    "color": "#8b5cf6", "points": [[33.0, -3.0, 4.4], [18.2, +2.0, 7.8], [16.5, +9.1, 7.8]]},
        ]
    for route in routes:
        pts = route["points"]
        for i in range(len(pts) - 1):
            p0, p1 = pts[i], pts[i + 1]
            for t in (0.15, 0.50, 0.85):
                px = p0[0] + t * (p1[0] - p0[0])
                py = p0[1] + t * (p1[1] - p0[1])
                pz = p0[2] + t * (p1[2] - p0[2])
                assert not base.is_inside((px, py, pz)), f"{tag} Route {route['net']} hits Base at ({px:.2f},{py:.2f},{pz:.2f})"
                assert not lm.is_inside((px, py, pz)), f"{tag} Route {route['net']} hits Lid at ({px:.2f},{py:.2f},{pz:.2f})"

    os.makedirs(MODELS_DIR, exist_ok=True)
    b_path = os.path.join(MODELS_DIR, f"armoryclicker_{tag}_base.step")
    l_path = os.path.join(MODELS_DIR, f"armoryclicker_{tag}_lid.step")
    export_step(base, b_path)
    export_step(lid_print, l_path)

    scratch_dir = os.path.join(artifact_dir, "scratch")
    os.makedirs(scratch_dir, exist_ok=True)
    spec = {
        "project": f"ArmoryClicker {tag} — {side_desc}",
        "title": f"ArmoryClicker {tag} — {side_desc}",
        "architecture": "method2",
        "uses_wire_combs": False,
        "allow_base_build_plate_supports": True,
        "has_usb_port": False,
        "has_electronics": True,
        "has_z0_deboss": False,
        "well_floor_z": FLOOR_Z,
        "recessed_jack_pockets": [
            {"x0": -8.00, "y0": -20.60, "x1": 8.60, "y1": 20.60},
            {"x0": 54.40, "y0": -20.60, "x1": 71.00, "y1": 20.60},
            {"x0": haptic_cx - 6.0, "y0": 5.00, "x1": haptic_cx + 6.0, "y1": 17.50},
            {"x0": xiao_cx - 9.2, "y0": -15.80, "x1": xiao_cx + 9.2, "y1": 4.20},
            {"x0": sw_cx - 3.6, "y0": SW_CY - 3.6, "x1": sw_cx + 3.6, "y1": SW_CY + 3.6},
        ],
        "mated_lid_translate_z": H_TOTAL,
        "pier_slice_z": 4.50,
        "comb_slice_z": 5.30,
        "longitudinal_slice_x": round(xiao_cx, 2),
        "transverse_slice_y": round(SW_CY, 2),
        "comb_zoom_box": [3.0, 60.0, -18.5, 18.5],
        "z_budget": {"required_stack_mm": 12.00, "max_excess_mm": 1.20},
        "xy_compactness_exempt": True,
        "components": [
            {"label": "LP502030 LiPo 250mAh", "x": round(lipo_x0, 2), "y": -16.80, "w": 19.92, "h": 30.75},
            {"label": "XIAO ESP32-C6 (USB-C DOWN)", "x": round(xiao_bx0, 3), "y": round(xiao_by0, 3), "w": round(xiao_bx1 - xiao_bx0, 3), "h": round(xiao_by1 - xiao_by0, 3)},
            {"label": "1034 Coin Haptic", "x": round(haptic_cx - 5.0, 2), "y": round(HAPTIC_CY - 5.0, 2), "w": 10.0, "h": 10.0},
            {"label": f"INMP441 Mic ({'-X' if is_left else '+X'} TOP)", "x": round(mic_cx - 7.0, 2), "y": round(MIC_CY - 7.0, 2), "w": 14.0, "h": 14.0},
            {"label": "SW1 6x6 (6mm stem)", "x": round(sw_cx - 3.025, 3), "y": round(SW_CY - 3.025, 3), "w": 6.05, "h": 6.05},
        ],
        "pcb_supports": [],
        "lid_snaps": snap_meta,
        "chip_pockets": [
            {"name": "LP502030_LiPo_Bay", "min": [round(lipo_x0 + 0.5, 1), -16.5, 4.2], "max": [round(lipo_x0 + 19.5, 1), 13.8, 8.6]},
            {"name": "XIAO_Under_Wire_Trough", "min": [round(xiao_cx - 6.4, 1), -14.8, 3.85], "max": [round(xiao_cx + 6.4, 1), 1.5, 4.9]},
            {"name": "Coin_Haptic_1034_Center", "min": [round(haptic_cx - 4.0, 1), 7.2, 3.5], "max": [round(haptic_cx + 4.0, 1), 15.2, 7.0]},
            {"name": "SW1_Stationary_Pocket", "min": [round(sw_cx - 2.7, 1), round(SW_CY - 2.7, 1), 4.2], "max": [round(sw_cx + 2.7, 1), round(SW_CY + 2.7, 1), 9.8]},
        ],
        "wire_routes_3d": routes,
    }
    spec_path = os.path.join(scratch_dir, f"armoryclicker_{tag}_prod_spec.json")
    with open(spec_path, "w", encoding="utf-8") as fp:
        json.dump(spec, fp, indent=2)
    print(f"  Exported {tag}: {os.path.basename(b_path)}, {os.path.basename(l_path)} | CHG1={tuple(round(v,2) for v in chg_xy)}, D4={tuple(round(v,2) for v in usr_xy)}")
    return [b_path, l_path]


def build_all_v8(artifact_dir=DEFAULT_ARTIFACT_DIR):
    base_r, lm_r, snap_meta = _build_v8r_base_and_lid_geometry()
    files_r = build_v8_variant("r", base_r, lm_r, snap_meta, artifact_dir=artifact_dir)
    files_l = build_v8_variant("l", base_r, lm_r, snap_meta, artifact_dir=artifact_dir)

    # Also keep optional 5-min support peel test swatch synced alongside v8r & v8l STEPs
    swatch_legs = PosBox(-13.0, -10.2, -13.0, 13.0, 0.0, 4.80) + PosBox(10.2, 13.0, -13.0, 13.0, 0.0, 4.80)
    swatch_deck = PosBox(-13.0, 13.0, -13.0, 13.0, 2.80, 3.40)
    swatch_rim = PosBox(-13.0, 13.0, -13.0, 13.0, 3.40, 4.80) - PosBox(-10.2, 10.2, -10.2, 10.2, 3.30, 4.90)
    peel_swatch = swatch_legs + swatch_deck + swatch_rim
    s_path = os.path.join(MODELS_DIR, "armoryclicker_support_peel_test.step")
    export_step(peel_swatch, s_path)

    # Auto-sync clean printable STEPs to Flash Studio quick-browse folder ("N:\Documents\Antigravity\Armory Clicker")
    # Keep v8l, v8r, v7 (existing v7.5.8), and peel swatch cleanly organized!
    os.makedirs(BROWSE_EXPORT_DIR, exist_ok=True)
    exported = files_r + files_l + [s_path]
    for src in exported:
        shutil.copy2(src, os.path.join(BROWSE_EXPORT_DIR, os.path.basename(src)))
    print(f"Synced v8r & v8l production STEPs to Flash Studio folder: {BROWSE_EXPORT_DIR}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--artifact-dir", default=DEFAULT_ARTIFACT_DIR)
    args = ap.parse_args()
    build_all_v8(artifact_dir=args.artifact_dir)
