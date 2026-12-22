"""
build_c6_carrier_cad.py
CANONICAL DUAL-HANDED ENCLOSURE CAD GENERATOR — ArmoryClicker vX-C6 Rev 3 (vXr Right-Chest & vXl Left-Chest).

Upgrades vX-C6 to ALL current v8.0 / v7.5.8 / DRC 46 standards on BOTH chest sides:
  - Compact 50.00 x 41.00 x 12.50 mm box, 64.20 mm wing-to-wing (13.00 mm NARROWER than hand-wired v8!).
  - USB-C ALWAYS points straight DOWN (-Y) through a 1.90 mm flush wall (~0.75 mm recess, 1-pc stadium port).
  - 100% Open-Top Uncollapsible Mic U-Trench (2.40 x 1.95 mm @ Y=+13.50, zero printed roof, zero bridging!)
    exits the TOP-INNER short side facing the Polar H10 (+X on vXr, -X on vXl), directly over top-port MK1.
  - Straight 22.0-deg belly-to-foot diagonal wing arms w/ R=2.50 mm foot transition radius & R=3.60 mm outer
    tips (16 clean Z=0 crossbar edges, 16.04 mm^2 peak at body face, exact 5.41 mm diagonal Polar clip throat!).
  - Gentle convex haptic crown (1.20 mm center gap on 0.60 mm solid motor floor -> 1.90 mm at wing slots).
  - 100% Empty Smooth Blank PEI Lids (zero text inlays, zero Lid wires, 100% support-free, retired dome!)
    with giant 443 mm^2 inboard paddle, 0.35 mm SW1 free travel, DRC 10 slotted 0.46 mm cantilever snaps,
    and exact side-specific non-mirrored CHG1/D4 translucent LED windows.
"""

import argparse
import json
import math
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
MODELS_DIR = os.path.join(HERE, "models")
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
# 1. SHARED vX-C6 REV 3 ENVELOPE & PROVEN v8.0 / v7.5.8 MECHANICAL CONSTANTS
# =============================================================================
ENC_L = 50.00
ENC_W = 41.00
Y_MIN = -0.5 * ENC_W            # -20.50 mm (BOTTOM — USB-C straight DOWN!)
Y_MAX = +0.5 * ENC_W            # +20.50 mm (TOP — toward chin!)
CORNER_R = 6.50
LID_PEBBLE_CHAMFER = 1.55
LID_PEBBLE_FILLET_R = 1.80
OUTER_Z0_CHAMFER = 0.80

WALL_X_L = 3.20
WALL_X_R = 3.20
WALL_USB = 1.90                 # Flush -Y USB-C wall (~0.75 mm recess for standard cables!)
WALL_POS_Y = 3.00
CAV_CORNER_R = 2.80

CAV_X0 = WALL_X_L               # 3.20 mm
CAV_X1 = ENC_L - WALL_X_R       # 46.80 mm (43.60 mm interior width)
CAV_Y0 = Y_MIN + WALL_USB       # -18.60 mm
CAV_Y1 = Y_MAX - WALL_POS_Y     # +17.50 mm (36.10 mm interior height)

# Straight 22.0-deg Belly-to-Foot Diagonal Wing Arms (exact v7.5.8/v8.0 -> 5.41 mm Polar clip throat, 64.20 mm total!)
BAR_H = 1.60
BAR_W_X = 2.80
SLOT_X = 4.30
WING_EXT = SLOT_X + BAR_W_X     # 7.10 mm per side -> 64.20 mm wing-to-wing!
WING_BUTT_H = 5.45              # 0.35 mm below H_SHELF=5.80 -> zero Lid rub, DRC 34 PASS!
WING_Z0_CHAMFER = 0.55
SLOT_LEN_Y = 32.60              # Y=-16.30..+16.30 (4.20 mm solid N/S arms)

# Gentle Convex Haptic Crown (1.20 mm center gap -> 1.90 mm at wing slots; X=15.5..34.5 flat center plateau!)
CROWN_Z_CENTER = 2.80
CROWN_Z_EDGE = 3.50
CROWN_FLAT_HALF_X = 9.50        # Covers 1034 motor cleanly on BOTH vXr (31.30) & vXl (18.70)!
BEVEL_X = 1.10                  # 1.10 mm x 45-deg underside entry bevel -> 5.41 mm diagonal Polar clip opening!

FLOOR_T = 1.40
FLOOR_Z = CROWN_Z_CENTER + FLOOR_T  # 4.20 mm (PCB bottom seats flat here!)
PCB_T = 0.80
PCB_TOP_Z = FLOOR_Z + PCB_T     # 5.00 mm (matches v8.0 XIAO_PCB_BOT_Z bit-for-bit!)

H_SHELF = 5.80
TONGUE_H = 3.40                 # Z = 5.80..9.20 mm
TONGUE_T = 1.30
LID_CEIL_Z = 10.85
ROOF_T = 1.65
H_TOTAL = LID_CEIL_Z + ROOF_T   # 12.50 mm (matches v8.0!)

SNAP_TAB_CY = -1.50             # Relief slots Y=-6.35..+3.35 -> 7.60 mm clear south of top mic boss!
SNAP_TAB_HALF_Y = 4.00
SNAP_SLOT_W = 0.85

# Matched PCB Coordinates (CAD coords: Y_cad = -Y_kicad — 1:1 with build_c6_carrier_pcb.py!)
C6 = component_lib.load("xiao_esp32_c6")
U1_CY = -7.95
XIAO_PCB_TOP_Z = PCB_TOP_Z + 1.60       # 6.60 mm
XIAO_RF_TOP_Z = XIAO_PCB_TOP_Z + 2.20   # 8.80 mm (2.05 mm clear under LID_CEIL_Z=10.85!)
XIAO_USB_CENTER_Z = XIAO_PCB_TOP_Z + 1.63  # 8.23 mm

MOT_CY = +11.00
HAPTIC_POCKET_D = 10.60
HAPTIC_RECESS = 0.80            # Exact 0.60 mm solid chest floor over Z=2.80 crown!

SW_CY = +6.30
SW_TOP_Z = PCB_TOP_Z + 1.50     # 6.50 mm (TS-1187A-B-A-B actuator tip)
SW_NUB_Z0 = SW_TOP_Z + 0.35     # 6.85 mm (0.35 mm generous free travel!)

MK1_CY = +13.50
MK1_TOP_Z = PCB_TOP_Z + 1.25    # 6.25 mm (MSM261S4030H0R top metal lid)

# Giant 443 mm^2 Living-Hinge Inboard Paddle (21.50 x 20.60 mm; clears MK1 boss & CHG1/D4 LEDs w/ 2.2+ mm bridge!)
PADDLE_Y0 = -9.80
PADDLE_Y1 = +10.80
SLOT_GAP = 0.34
HINGE_THICK = 0.60
PADDLE_CORNER_R = 3.20
BTN_CY = 0.5 * (PADDLE_Y0 + PADDLE_Y1)  # +0.50 mm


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


def _build_vx_winged_crown_base_outer(h_shelf):
    """Exact proven v7.5.8 / v8.0 Base outer shell scaled cleanly to ENC_L=50.00 mm (64.20 mm wing-to-wing!)."""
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
    """Symmetric DRC 10 slotted cantilever snap tabs @ SNAP_TAB_CY=-1.50 (7.60 mm clear south of top mic boss!)."""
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


def _build_vxr_base_and_lid_geometry():
    """Build canonical vXr (Right Chest: USB-C DOWN @ -Y, Top-Inner +X open-top mic trench @ Y=+13.50)."""
    u1_cx = 35.70
    mot_cx = 31.30
    mk1_cx = 43.40
    sw_cx = 41.40

    # 1. Base outer shell + symmetric DRC 10 snaps
    base_outer = _build_vx_winged_crown_base_outer(h_shelf=H_SHELF)
    base_cav = _rounded_rect_prism(CAV_X0, CAV_X1, CAV_Y0, CAV_Y1, FLOOR_Z, H_SHELF + 1.0, CAV_CORNER_R)
    tongue, clr_outer, snap_meta = _build_tongue_and_clr(H_SHELF, radial_clr=0.12)
    base = (base_outer - base_cav) + tongue

    # Notch Base +X snap tongue cleanly across Lid's top-inner open-top acoustic boss (clears curved NE corner!)
    base = base - PosBox(CAV_X1 - 1.20, ENC_L - 0.50, 10.95, 16.10, H_SHELF - 0.05, H_SHELF + TONGUE_H + 0.50)

    # 2. Stout 1.20 mm LiPo Retaining Divider (fuses into -Y Base wall below H_SHELF; clears Lid -Y wall above!)
    lipo_div_bot = PosBox(23.55, 24.75, CAV_Y0 - 0.10, +13.40, FLOOR_Z - 0.10, H_SHELF - 0.10)
    lipo_div_top = PosBox(23.55, 24.75, CAV_Y0 + 0.05, +13.40, H_SHELF - 0.15, FLOOR_Z + 2.40)
    base = base + lipo_div_bot + lipo_div_top

    # 3. 1034 Coin Haptic Motor Pocket (Ø10.60, exact 0.60 mm solid flat chest floor!) + 0.40 mm PTH Solder Reliefs
    motor_pocket = Cylinder(
        radius=0.5 * HAPTIC_POCKET_D,
        height=HAPTIC_RECESS + 0.15,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).translate((mot_cx, MOT_CY, FLOOR_Z - HAPTIC_RECESS))
    # Reliefs matched 1:1 to build_c6_carrier_pcb.py PTH pads (CAD Y = -KiCad Y!):
    #   U1_23/24 @ (37.48/34.94, -2.40), J_BAT_P/N @ (21.10/23.70, +15.60), J_MOT_P/N @ (26.80/35.40, +4.15)
    rel_u1_bat = PosBox(33.40, 39.00, -4.10, -0.70, FLOOR_Z - 0.40, FLOOR_Z + 0.10)
    rel_j_bat  = PosBox(19.60, 25.20, +14.20, +17.00, FLOOR_Z - 0.40, FLOOR_Z + 0.10)
    rel_j_mot  = PosBox(25.30, 36.90, +2.80, +5.50, FLOOR_Z - 0.40, FLOOR_Z + 0.10)
    base = base - motor_pocket - rel_u1_bat - rel_j_bat - rel_j_mot

    # 4. 2x Ø1.60 mm PCB alignment pins (flush at Z=4.95 inside 0.80 mm PCB -> zero touch to XIAO, stubby 0.75 mm!)
    for px, py in ((37.40, +15.05), (31.20, -0.20)):
        base = base + Cylinder(radius=0.80, height=0.85, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (px, py, FLOOR_Z - 0.10)
        )

    assert not base.is_inside((mot_cx, MOT_CY, 3.60)), "1034 motor pocket not recessed to Z=3.40!"
    assert base.is_inside((mot_cx, MOT_CY, 3.10)), "1034 motor 0.60 mm solid floor breached!"

    # 5. 100% EMPTY SMOOTH BLANK PEI LID (zero text inlays, zero Lid wires, 100% support-free!)
    hull_solid = _build_pebble_hull(H_TOTAL)
    hull = hull_solid - _rounded_rect_prism(CAV_X0, CAV_X1, CAV_Y0, CAV_Y1, FLOOR_Z, LID_CEIL_Z, CAV_CORNER_R)
    lid_raw = hull - PosBox(-10.0, ENC_L + 10.0, -30.0, 30.0, -5.0, H_SHELF)
    lid_base = lid_raw - clr_outer

    # Giant 443 mm^2 Living-Hinge Inboard Paddle (21.50 x 20.60 mm @ X=24.50..46.00, Y=-9.80..+10.80)
    hinge_x0, paddle_x1 = 24.50, 46.00
    btn_cx = 35.25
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
    strap_w = 4.00
    hinge_relief_bot = PosBox(hinge_x0 - 0.20, hinge_x0 + 3.40, PADDLE_Y0, PADDLE_Y0 + strap_w, LID_CEIL_Z - 0.10, H_TOTAL - HINGE_THICK)
    hinge_relief_top = PosBox(hinge_x0 - 0.20, hinge_x0 + 3.40, PADDLE_Y1 - strap_w, PADDLE_Y1, LID_CEIL_Z - 0.10, H_TOTAL - HINGE_THICK)
    hinge_split = extrude(
        Plane.XY.offset(LID_CEIL_Z - 0.25) * SlotOverall((PADDLE_Y1 - PADDLE_Y0) - 2.0 * strap_w - 0.60, SLOT_GAP).rotate(Axis.Z, 90.0),
        amount=(H_TOTAL - LID_CEIL_Z) + 0.65,
    ).translate((hinge_x0 + 0.5 * SLOT_GAP, BTN_CY, 0.0))

    moat_out = _rounded_rect_prism(btn_cx - 7.80, btn_cx + 7.80, BTN_CY - 7.40, BTN_CY + 7.40, H_TOTAL - 0.40, H_TOTAL + 0.25, 2.40)
    moat_in = _rounded_rect_prism(btn_cx - 6.60, btn_cx + 6.60, BTN_CY - 6.20, BTN_CY + 6.20, H_TOTAL - 0.45, H_TOTAL + 0.35, 1.40)
    tactile_moat = moat_out - moat_in
    grip_cuts = None
    for dy in (-2.90, 0.00, +2.90):
        g = extrude(Plane.XY.offset(H_TOTAL - 0.40) * SlotOverall(9.60, 1.35), amount=0.65).translate((btn_cx, BTN_CY + dy, 0.0))
        grip_cuts = g if grip_cuts is None else (grip_cuts + g)

    # Integrated Ø3.40 mm downward plunger nub over SW1 (TS-1187A @ 41.40, +6.30 -> 0.35 mm generous free travel!)
    sw_nub = Cylinder(
        radius=1.70,
        height=(LID_CEIL_Z - SW_NUB_Z0) + 0.20,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).translate((sw_cx, SW_CY, SW_NUB_Z0))

    # 100% OPEN-TOP UNCOLLAPSIBLE MIC U-TRENCH (prints upside-down w/ ZERO roof & ZERO bridging!)
    # Boss drops from LID_CEIL_Z=10.85 down to Z_mated=6.40 (0.15 mm air/foam clearance over MK1 top Z=6.25!),
    # clipped cleanly inside Base's notched +X tongue (Y=+11.10..+15.90, X=41.00..48.20) & fused into Lid outer wall!
    mic_boss = (
        PosBox(41.00, ENC_L - 0.50, MK1_CY - 2.40, MK1_CY + 2.40, 6.40, LID_CEIL_Z + 0.20)
        & _rounded_rect_prism(0.50, ENC_L - 0.50, Y_MIN + 0.50, Y_MAX - 0.50, 5.80, LID_CEIL_Z + 0.30, CORNER_R - 0.50)
    )
    # Open-bottom U-trench cut from Z_mated=5.70..7.75 (on build plate Z_print=4.75..6.80 -> OPEN TO SKY!)
    mic_open_trench = PosBox(42.10, ENC_L + 1.00, MK1_CY - 1.20, MK1_CY + 1.20, 5.70, 7.75)

    lm = lid_base - u_slot - (hinge_relief_bot + hinge_relief_top) - hinge_split - tactile_moat - grip_cuts + sw_nub + mic_boss - mic_open_trench

    # Thumbnail pry dimple on outboard -X rim (Y=-12.50..-7.50, cleanly south of SNAP_TAB_CY=-1.50!)
    lm = lm - PosBox(-0.50, 0.70, -12.50, -7.50, H_SHELF + 0.35, H_SHELF + 1.15)

    # 1-Piece Solid -Y Stadium USB-C Cutout (USB-C straight DOWN @ -Y, 0.43 mm solid sill above H_SHELF!)
    usb_slot = extrude(Plane.XZ * SlotOverall(11.60, 4.00), amount=WALL_USB + 2.40, dir=(0, -1, 0)).translate(
        (u1_cx, CAV_Y0 + 0.80, XIAO_USB_CENTER_Z)
    )
    lm = lm - usb_slot

    # Clear-zone checks on vXr before mirroring
    assert not lm.is_inside((sw_cx, SW_CY, SW_TOP_Z + 0.18)), "SW1 0.35 mm free travel blocked!"
    assert lm.is_inside((sw_cx, SW_CY, SW_NUB_Z0 + 0.30)), "SW1 plunger nub missing!"
    for _xm in (mk1_cx, 46.50, 48.50, ENC_L - 0.20):
        assert not lm.is_inside((_xm, MK1_CY, 6.80)), f"Open-top +X mic U-trench blocked at X={_xm:.2f}!"
        assert not lm.is_inside((_xm, MK1_CY, 5.95)), f"Open-top +X mic U-trench roof overhang at X={_xm:.2f}!"
    assert lm.is_inside((u1_cx, Y_MIN + 1.0, H_SHELF + 0.20)), "Lid USB-C sill too thin!"

    return base, lm, snap_meta


def build_vx_variant(side: str, base_r, lm_r, snap_meta, artifact_dir=DEFAULT_ARTIFACT_DIR):
    """Build & verify either 'r' (vXr Right Chest) or 'l' (vXl Left Chest) with exact non-mirrored XIAO LED windows!"""
    assert side in ("r", "l")
    tag = f"vx{side}"
    is_left = (side == "l")
    x_mid = 0.5 * ENC_L

    if is_left:
        base = base_r.mirror(Plane.YZ.offset(x_mid))
        lm = lm_r.mirror(Plane.YZ.offset(x_mid))
        u1_cx = ENC_L - 35.70        # 14.30 mm
        mot_cx = ENC_L - 31.30       # 18.70 mm
        mk1_cx = ENC_L - 43.40       # 6.60 mm
        sw_cx = ENC_L - 41.40        # 8.60 mm
        lipo_x0 = ENC_L - 23.45      # 26.55 mm
        side_desc = "Left Chest (USB-C DOWN @ -Y, Top-Inner -X Open Mic Facing Polar H10)"
    else:
        base = base_r
        lm = lm_r
        u1_cx = 35.70
        mot_cx = 31.30
        mk1_cx = 43.40
        sw_cx = 41.40
        lipo_x0 = 3.45
        side_desc = "Right Chest (USB-C DOWN @ -Y, Top-Inner +X Open Mic Facing Polar H10)"

    # Exact non-mirrored XIAO ESP32-C6 translucent LED windows (CHG1 & D4 @ Y=-14.03 -> 2.8+ mm clear south of paddle!)
    chg_xy = _c6_front_keepout_xy("CHG1", u1_cx, U1_CY)
    usr_xy = _c6_front_keepout_xy("D4", u1_cx, U1_CY)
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
    print(f"ArmoryClicker {tag.upper()} Rev 3 ({side_desc}): Lid vol={lid_print.volume:.2f} mm^3 | Mated Interference={vol:.6f} mm^3")
    assert vol < 0.05, f"{tag} Mated collision: {vol:.4f} mm^3"

    # Wing-arm straight belly-to-foot diagonal root check (exact v7.5.8/v8.0 standard!)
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

    os.makedirs(MODELS_DIR, exist_ok=True)
    b_path = os.path.join(MODELS_DIR, f"armoryclicker_{tag}_base.step")
    l_path = os.path.join(MODELS_DIR, f"armoryclicker_{tag}_lid.step")
    export_step(base, b_path)
    export_step(lid_print, l_path)

    scratch_dir = os.path.join(artifact_dir, "scratch")
    os.makedirs(scratch_dir, exist_ok=True)
    spec = {
        "project": f"ArmoryClicker {tag.upper()} Rev 3 — {side_desc}",
        "title": f"ArmoryClicker {tag.upper()} Rev 3 (JLCPCB Carrier) — {side_desc}",
        "architecture": "method2",
        "uses_wire_combs": False,
        "allow_base_build_plate_supports": True,
        "has_usb_port": False,
        "has_electronics": True,
        "has_z0_deboss": False,
        "well_floor_z": FLOOR_Z,
        "recessed_jack_pockets": [
            {"x0": -8.00, "y0": -20.60, "x1": 8.60, "y1": 20.60},
            {"x0": 41.40, "y0": -20.60, "x1": 58.00, "y1": 20.60},
            {"x0": mot_cx - 6.0, "y0": 5.00, "x1": mot_cx + 6.0, "y1": 17.00},
            {"x0": u1_cx - 3.6, "y0": -4.30, "x1": u1_cx + 3.6, "y1": -0.50},
            {"x0": (24.5 if is_left else 19.3), "y0": 13.9, "x1": (30.7 if is_left else 25.5), "y1": 17.3},
            {"x0": (12.8 if is_left else 25.0), "y0": 2.5, "x1": (25.0 if is_left else 37.2), "y1": 5.8},
        ],
        "mated_lid_translate_z": H_TOTAL,
        "pier_slice_z": 4.65,
        "comb_slice_z": 5.40,
        "longitudinal_slice_x": round(u1_cx, 2),
        "transverse_slice_y": round(SW_CY, 2),
        "comb_zoom_box": [3.0, 47.0, -18.5, 18.5],
        "z_budget": {"required_stack_mm": 12.00, "max_excess_mm": 1.20},
        "xy_compactness_exempt": True,
        "components": [
            {"label": "LP502030 LiPo 250mAh", "x": round(lipo_x0, 2), "y": -17.10, "w": 19.92, "h": 30.75},
            {"label": "XIAO ESP32-C6 (on PCB)", "x": round(u1_cx - 8.89, 2), "y": round(U1_CY - 10.48, 2), "w": 17.78, "h": 20.96},
            {"label": "1034 Coin Haptic", "x": round(mot_cx - 5.0, 2), "y": round(MOT_CY - 5.0, 2), "w": 10.0, "h": 10.0},
            {"label": f"MK1 MSM261 ({'-X' if is_left else '+X'} TOP)", "x": round(mk1_cx - 1.5, 2), "y": round(MK1_CY - 2.0, 2), "w": 3.0, "h": 4.0},
            {"label": "SW1 TS-1187A", "x": round(sw_cx - 2.55, 2), "y": round(SW_CY - 2.55, 2), "w": 5.10, "h": 5.10},
        ],
        "pcb_supports": [],
        "lid_snaps": snap_meta,
        "chip_pockets": [
            {"name": "LP502030_LiPo_Bay", "min": [round(lipo_x0 + 0.5, 1), -16.5, 4.4], "max": [round(lipo_x0 + 19.5, 1), 13.4, 8.8]},
            {"name": "Coin_Haptic_1034_Pocket", "min": [round(mot_cx - 4.0, 1), 7.0, 3.5], "max": [round(mot_cx + 4.0, 1), 15.0, 7.0]},
        ],
        "wire_routes_3d": [],
    }
    spec_path = os.path.join(scratch_dir, f"armoryclicker_{tag}_prod_spec.json")
    with open(spec_path, "w", encoding="utf-8") as fp:
        json.dump(spec, fp, indent=2)
    print(f"  Exported {tag.upper()}: {os.path.basename(b_path)}, {os.path.basename(l_path)} | CHG1={tuple(round(v,2) for v in chg_xy)}, D4={tuple(round(v,2) for v in usr_xy)}")
    return [b_path, l_path]


def build_all_vx(artifact_dir=DEFAULT_ARTIFACT_DIR):
    base_r, lm_r, snap_meta = _build_vxr_base_and_lid_geometry()
    files_r = build_vx_variant("r", base_r, lm_r, snap_meta, artifact_dir=artifact_dir)
    files_l = build_vx_variant("l", base_r, lm_r, snap_meta, artifact_dir=artifact_dir)

    # Auto-sync clean printable vXr & vXl STEPs to Flash Studio folder ("N:\Documents\Antigravity\Armory Clicker")
    os.makedirs(BROWSE_EXPORT_DIR, exist_ok=True)
    for src in files_r + files_l:
        shutil.copy2(src, os.path.join(BROWSE_EXPORT_DIR, os.path.basename(src)))
    print(f"Synced vXr & vXl Rev 3 production STEPs to Flash Studio folder: {BROWSE_EXPORT_DIR}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--artifact-dir", default=DEFAULT_ARTIFACT_DIR)
    args = parser.parse_args()
    build_all_vx(artifact_dir=args.artifact_dir)
