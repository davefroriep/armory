"""
build_armory_strap_button_cad.py
Master Parametric CAD Generator for Polar-Pebble ArmoryClicker:
  - Rev v3.0.1 (Ultra-Slim No-Mic, 47.0 x 37.6 x 8.90 mm)
  - Rev v3.1   (+INMP441 Mic Shared Base, 47.0 x 37.6 x 10.70 mm, w/ Swappable Lid A Snorkel & Lid B Scoop)

Polar-Pebble Contour (100% Support-Free Z=0 Printing in PETG):
  - Sleek R=4.50 mm plan corners (matching Polar H10 curved silhouette)
  - Compound FDM Pebble edge: 1.25 mm x 45-deg bed chamfer -> tangent R=2.20 mm full-radius roll
    (every surface |n.Z| <= 0.707 -> zero bottom-layer curl, zero overhangs)
  - Rounded R=3.60 mm lozenge 32.00 mm strap wings w/ R=1.35 mm semicircular-crest outer C-bars
  - Caliper-verified internals: LP502030 (19.92x30.75x4.76), XIAO C6 (4.50mm, 1.27mm PCB, wall=6.00mm),
    SW1 (6.05x6.05x5.11mm in tight 6.33mm shared-wall cradle), 319.5 mm^2 finger-scoop paddle

Exported Z=0 Support-Free Component STEPs in models/ (5 parts):
  1. armoryclicker_v301_base.step
  2. armoryclicker_v301_lid.step
  3. armoryclicker_v31_base.step
  4. armoryclicker_v31_lid_a1_snorkel.step
  5. armoryclicker_v31_lid_a2_scoop.step
"""

import json
import math
import os
import sys

WATCHDOG_SCRIPTS = r"C:\Users\davef\.gemini\config\skills\maker-qa-watchdog\scripts"
PCB_SCRIPTS = r"C:\Users\davef\.gemini\config\skills\3d-pcb\scripts"
for _p in (WATCHDOG_SCRIPTS, PCB_SCRIPTS):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import component_lib
import pcb_helpers
from build123d import (
    Align,
    Axis,
    Box,
    Circle,
    Cylinder,
    FontStyle,
    Plane,
    Polygon,
    Polyline,
    Rectangle,
    SlotOverall,
    Sphere,
    Text,
    chamfer,
    export_step,
    extrude,
    fillet,
    loft,
    make_face,
)

WORKSPACE = r"N:\Documents\Antigravity\Strength and Conditioning"
PROJECT_DIR = os.path.join(WORKSPACE, "hardware", "armory_strap_button")
MODELS_DIR = os.path.join(PROJECT_DIR, "models")
SCRATCH_DIR = (
    r"C:\Users\davef\.gemini\antigravity\brain\56cb6b62-18d8-4348-a2a7-c3fc7b3057b1\scratch"
)

# =============================================================================
# 1. CALIPER-VERIFIED & POLAR-PEBBLE CONSTANTS (mm)
# =============================================================================
ENC_L = 47.00                 # X in [0.00, 47.00]
ENC_W = 37.60                 # Y in [-18.80, +18.80]
Y_MIN = -0.5 * ENC_W          # -18.80 mm
Y_MAX = +0.5 * ENC_W          # +18.80 mm
CORNER_R = 4.50               # Sleek Polar-H10-style plan corners
PEBBLE_CHAMFER = 1.15         # 45-deg top Lid lead-in chamfer (keeps all Lids 100% unchanged!)
BASE_CHEST_CHAMFER = 1.80     # Deep 45-deg chest-side boat-hull bevel on Base -> Z=2.63mm (< h_shelf=3.80)
WING_CHEST_CHAMFER = 0.75     # 45-deg chest-side bevel around wing C-bars (meets R=0.85mm crest at Z=0.75)
PEBBLE_FILLET_R = 2.00        # Tangent full-radius pebble roll off 45-deg shoulder (z_span=1.41mm < 1.50mm)

WALL_X_L = 3.40
WALL_X_R = 3.58
WALL_POS_Y = 3.40
WALL_USB = 1.60               # Flush XIAO USB-C wall on -Y (DRC 14)

CAV_X0 = WALL_X_L             # 3.40 mm
CAV_X1 = ENC_L - WALL_X_R     # 43.42 mm
CAV_Y0 = Y_MIN + WALL_USB     # -17.20 mm
CAV_Y1 = Y_MAX - WALL_POS_Y   # +15.40 mm (32.60 mm height for calipered 30.75 mm LP502030 LiPo)

FLOOR_T = 1.20                # Solid Method 2 continuous floor
TONGUE_H = 3.20               # DRC 30: structural shoulder tongue
TONGUE_T = 1.45
RADIAL_CLR = 0.10
BARB_PROUD = 0.55             # DRC 10: 0.45 mm net snap interference
ROOF_T = 1.75                 # >= 1.35 mm backing under 0.40 mm deboss

# Monolithic Ultra-Shallow 10.5-deg Glide Strap Wings (31 mm Polar Pro Strap -> 32 mm slot)
WING_EXT = 9.40               # 65.80 mm wing-to-wing (~Polar H10 65 mm)
WING_H = 1.60                 # Ultra-low 1.60 mm lozenge C-bar (cuts climb by 1.00 mm)
WING_ARM_H = 2.40             # Stout 2.40 mm side bridge arms along |Y| in [16.00, 18.80]
WING_ROOT_H = 3.40            # Flared 3.40 mm buttress crown (< h_shelf=3.80 -> zero Lid collision / DRC 34 clean)
WING_OUTER_BAR = 3.40         # Wide stout 3.40 x 1.60 mm rounded lozenge C-bar
SLOT_W_X = WING_EXT - WING_OUTER_BAR  # 6.00 mm open slot flush at X=0 / X=47
SLOT_LEN_Y = 32.00            # Y in [-16.00, +16.00]
SLOT_RAMP_Y = 31.60           # Y in [-15.80, +15.80] so ramp never undercuts |Y|>=16.00 bridge arms
SLOT_INNER_FLARE_R = 1.40     # Concave XY root fillet at (0, +/-16) & (47, +/-16) -> 4.20 mm wide root
BASE_RAMP_DX = 2.60           # 45-deg bed-legal ramp -> R=1.60 mm tangent roll to Z=3.26 mm
BASE_RAMP_DZ = 2.60
SLIT_THROAT_HALF_Y = 1.40
SLIT_OUTER_HALF_Y = 2.35
SLIT_INNER_HALF_Y = 1.85

# Bay 1 (-X): LP502030 (19.92 x 30.75 x 4.76 mm incl. PCM)
DIV1_X0, DIV1_X1 = 24.00, 25.20

# Bay 2 (+X): Floated XIAO ESP32-C6 + Shared-Wall SW1
C6 = component_lib.load("xiao_esp32_c6")
XIAO_CLR = float(C6["pocket_clearance_xy_mm"])   # 0.22 mm
XIAO_L = float(C6["length"])                     # 20.955 mm
XIAO_W = float(C6["width"])                      # 17.78 mm
XIAO_CX = DIV1_X1 + XIAO_CLR + 0.5 * XIAO_W      # 34.31 mm
XIAO_CY = CAV_Y0 + XIAO_CLR + 0.5 * XIAO_L       # -6.5025 mm
XIAO_PLACED = component_lib.place(
    C6, cx=XIAO_CX, cy=XIAO_CY, belly_down=True, rotation_deg=-90.0, well_floor_z=FLOOR_T
)
XIAO_BX0, XIAO_BY0, XIAO_BX1, XIAO_BY1 = XIAO_PLACED["bbox"]
XIAO_POCK_Y1 = XIAO_BY1 + XIAO_CLR               # +4.195 mm

# Tight 6.33 x 6.33 mm SW1 cradle sharing XIAO +Y wall
SW_BODY_W = 6.05
SW_CRADLE_CLR = 0.14
SW_HALF_C = 0.5 * (SW_BODY_W + 2.0 * SW_CRADLE_CLR)  # 3.165 mm
SW_CX = XIAO_CX                                  # 34.31 mm
SW_CY = XIAO_POCK_Y1 + 1.00 + SW_HALF_C          # +8.360 mm

# Oversized Rounded-Far-Corner Flex-Paddle + Bold Rounded-Square Option 2 Tactile Face
HINGE_X0 = 21.30
PADDLE_X1 = 42.20
PADDLE_Y0, PADDLE_Y1 = -0.80, +14.40
PADDLE_CORNER_R = 4.00
SLOT_GAP = 0.45               # Tight FDM PETG SOP clearance (zero bed weld, minimal sweat/shirt gap)
BTN_CX, BTN_CY = 33.20, +6.80

# INMP441 14 mm Round I2S Mic (v3.1 — cleanly separated 0.20 mm from HINGE_X0)
MIC_CUP_ID = 14.40
MIC_WALL = 1.00
MIC_CX, MIC_CY = 12.90, +7.10


def PosBox(x0, x1, y0, y1, z0, z1):
    return Box(x1 - x0, y1 - y0, z1 - z0, align=(Align.MIN, Align.MIN, Align.MIN)).translate((x0, y0, z0))


def _rounded_rect_prism(x0, x1, y0, y1, z0, z1, r):
    cx, cy = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
    sk = Plane.XY.offset(z0) * Rectangle(x1 - x0, y1 - y0)
    sk = fillet(sk.vertices(), r)
    return extrude(sk, amount=z1 - z0).translate((cx, cy, 0.0))


def _outer_rounded_rect_prism(x0, x1, y0, y1, z0, z1, r_outer, outer_side):
    """Rounded rectangle with fillets ONLY on the outer vertices so body-side roots stay 100% solid and pinch-free."""
    cx, cy = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
    sk = Plane.XY.offset(z0) * Rectangle(x1 - x0, y1 - y0)
    outer_verts = [v for v in sk.vertices() if (v.X < 0.0 if outer_side == "-X" else v.X > 0.0)]
    sk = fillet(outer_verts, r_outer)
    return extrude(sk, amount=z1 - z0).translate((cx, cy, 0.0))


def _build_pebble_hull(h_total):
    """Build sleek R=4.50 corner outer hull with deep 1.80mm chest-side boat-hull bevel & 1.15mm top pebble roll."""
    hull = _rounded_rect_prism(0.0, ENC_L, Y_MIN, Y_MAX, 0.0, h_total, CORNER_R)
    bot_edges = [e for e in hull.edges() if abs(e.bounding_box().min.Z) < 0.05 and abs(e.bounding_box().max.Z) < 0.05]
    top_edges = [e for e in hull.edges() if abs(e.bounding_box().min.Z - h_total) < 0.05 and abs(e.bounding_box().max.Z - h_total) < 0.05]
    hull = chamfer(bot_edges, length=BASE_CHEST_CHAMFER)
    hull = chamfer(top_edges, length=PEBBLE_CHAMFER)

    sh_bot = [
        e for e in hull.edges()
        if abs(e.bounding_box().min.Z - BASE_CHEST_CHAMFER) < 0.08
        and abs(e.bounding_box().max.Z - BASE_CHEST_CHAMFER) < 0.08
    ]
    sh_top = [
        e for e in hull.edges()
        if abs(e.bounding_box().min.Z - (h_total - PEBBLE_CHAMFER)) < 0.08
        and abs(e.bounding_box().max.Z - (h_total - PEBBLE_CHAMFER)) < 0.08
    ]
    hull = fillet(sh_bot + sh_top, radius=PEBBLE_FILLET_R)
    return hull


def _build_snap_tongue_with_custom_barb(tongue_solid, lid_clr_solid, h_shelf):
    """DRC 10 & DRC 30: 2 opposed 10 mm slotted cantilever snap tabs on -X and +X walls."""
    z_ctr = h_shelf + 0.56 * TONGUE_H
    crest_h = 0.60
    z_c0 = z_ctr - 0.5 * crest_h
    z_c1 = z_ctr + 0.5 * crest_h
    z_bot_ramp = z_c0 - BARB_PROUD
    z_top_ramp = min(h_shelf + TONGUE_H - 0.05, z_c1 + 1.35 * BARB_PROUD)
    slot_w = 0.80
    tab_len = 10.00
    slot_z0 = h_shelf + 0.35
    slot_z1 = h_shelf + TONGUE_H + 0.50
    groove_rad = BARB_PROUD + 0.08
    groove_z_pad = 0.14

    snaps_spec = []
    walls = [
        {"side": -1, "wall_pos": CAV_X0 - TONGUE_T, "centers": [0.0]},
        {"side": +1, "wall_pos": CAV_X1 + TONGUE_T, "centers": [0.0]},
    ]
    for cfg in walls:
        sgn = float(cfg["side"])
        wpos = float(cfg["wall_pos"])
        for cpos in cfg["centers"]:
            for end_sgn in (-1.0, 1.0):
                sc = cpos + end_sgn * (0.5 * tab_len + 0.5 * slot_w)
                sl = Box(TONGUE_T + 1.40, slot_w, slot_z1 - slot_z0).translate(
                    (wpos - sgn * (0.5 * TONGUE_T), sc, 0.5 * (slot_z0 + slot_z1))
                )
                tongue_solid = tongue_solid - sl

            b_pts = [
                (wpos - sgn * 0.25, z_bot_ramp),
                (wpos + sgn * BARB_PROUD, z_c0),
                (wpos + sgn * BARB_PROUD, z_c1),
                (wpos - sgn * 0.25, z_top_ramp),
            ]
            g_pts = [
                (wpos - sgn * 0.25, z_bot_ramp - groove_z_pad),
                (wpos + sgn * groove_rad, z_c0 - groove_z_pad),
                (wpos + sgn * groove_rad, z_c1 + groove_z_pad),
                (wpos - sgn * 0.25, z_top_ramp + groove_z_pad),
            ]
            f_b = make_face(Plane.XZ * Polyline(*b_pts, close=True))
            f_g = make_face(Plane.XZ * Polyline(*g_pts, close=True))
            barb = extrude(f_b, amount=0.5 * tab_len, both=True).translate((0.0, cpos, 0.0))
            groove = extrude(f_g, amount=0.5 * (tab_len + 0.60), both=True).translate((0.0, cpos, 0.0))
            tongue_solid = tongue_solid + barb
            lid_clr_solid = lid_clr_solid + groove

            peak_pt = [round(wpos + sgn * (BARB_PROUD - 0.12), 3), round(cpos, 3), round(z_ctr, 3)]
            lip_pt = [round(wpos + sgn * (RADIAL_CLR + 0.28), 3), round(cpos, 3), round(h_shelf + 0.50, 3)]
            snaps_spec.append({
                "wall": f"{'+' if sgn > 0 else '-'}X",
                "center": round(cpos, 3),
                "tongue_h": round(TONGUE_H, 3),
                "barb_proud_mm": round(BARB_PROUD, 3),
                "radial_clr_mm": round(RADIAL_CLR, 3),
                "net_interference_mm": round(BARB_PROUD - RADIAL_CLR, 3),
                "bead_peak_pt": peak_pt,
                "lid_lip_pt": lip_pt,
            })
    return tongue_solid, lid_clr_solid, snaps_spec


def _add_rounded_strap_wings(base):
    """Option 1 Ultra-Shallow ~10.5-deg Glide Strap Wings w/ Monolithic 3D Flared Buttress Roots (no pinch point!)."""
    # A. Outer-only-rounded wing blanks (R=3.60 mm ONLY on outer wing tips; inner body-side edges stay straight & deep into hull)
    left_wing = _outer_rounded_rect_prism(-WING_EXT, 4.50, Y_MIN, Y_MAX, 0.0, WING_H, 3.60, "-X")
    right_wing = _outer_rounded_rect_prism(ENC_L - 4.50, ENC_L + WING_EXT, Y_MIN, Y_MAX, 0.0, WING_H, 3.60, "+X")
    wings_solid = None
    for wg, x_inner_face in ((left_wing, 4.50), (right_wing, ENC_L - 4.50)):
        wg_bot = [
            e for e in wg.edges()
            if abs(e.bounding_box().min.Z) < 0.05
            and abs(e.bounding_box().max.Z) < 0.05
            and not (abs(e.bounding_box().min.X - x_inner_face) < 0.05 and abs(e.bounding_box().max.X - x_inner_face) < 0.05)
        ]
        wgc = chamfer(wg_bot, length=WING_CHEST_CHAMFER)
        wings_solid = wgc if wings_solid is None else (wings_solid + wgc)

    # B. Raised side bridge arms (2.40 mm) + 3D vertical root buttresses flaring smoothly up to 3.40 mm into pod corners
    arm_xz_l = [
        (-SLOT_W_X, 0.0),
        (-SLOT_W_X, WING_H),
        (-SLOT_W_X + 0.80, WING_ARM_H),
        (-2.20, WING_ARM_H),
        (-0.20, WING_ROOT_H),
        (+4.50, WING_ROOT_H),
        (+4.50, 0.0),
    ]
    arm_xz_r = [(ENC_L - x, z) for (x, z) in reversed(arm_xz_l)]
    for arm_pts in (arm_xz_l, arm_xz_r):
        for y0_a, y1_a in ((Y_MIN, -0.5 * SLOT_LEN_Y), (+0.5 * SLOT_LEN_Y, Y_MAX)):
            arm = extrude(
                make_face(Plane.XZ * Polyline(*arm_pts, close=True)),
                amount=y1_a - y0_a,
                dir=(0, 1, 0),
            ).translate((0.0, y0_a, 0.0))
            wings_solid = wings_solid + arm

    # C. Seamless outer |Y|=18.80 bottom chamfer transition (0.45 -> 1.15 mm) & eased 0.55 mm top outer bevel
    for side in (-1, +1):
        x_out = -5.80 if side < 0 else (ENC_L + 5.80)
        x_mid0 = -6.00 if side < 0 else (ENC_L + 6.00)
        x_mid1 = -5.20 if side < 0 else (ENC_L + 5.20)
        x_mid2 = -2.20 if side < 0 else (ENC_L + 2.20)
        x_mid3 = -0.20 if side < 0 else (ENC_L + 0.20)
        x_in = +4.50 if side < 0 else (ENC_L - 4.50)
        x_in_bot = +4.52 if side < 0 else (ENC_L - 4.52)

        for ysgn in (-1.0, +1.0):
            y_edge = Y_MAX if ysgn > 0 else Y_MIN

            def _bot_face(xp, c):
                pts = (
                    [(y_edge - c - 0.35, -0.35), (y_edge + 0.35, -0.35), (y_edge + 0.35, c + 0.35)]
                    if ysgn > 0
                    else [(y_edge + c + 0.35, -0.35), (y_edge - 0.35, -0.35), (y_edge - 0.35, c + 0.35)]
                )
                return make_face(Plane.YZ.offset(xp) * Polyline(*pts, close=True))

            wings_solid = wings_solid - loft([_bot_face(x_out, WING_CHEST_CHAMFER), _bot_face(x_in_bot, BASE_CHEST_CHAMFER)])

            def _top_face(xp, zt, b):
                pts = (
                    [(y_edge - b - 0.35, zt + 0.35), (y_edge + 0.35, zt + 0.35), (y_edge + 0.35, zt - b - 0.35)]
                    if ysgn > 0
                    else [(y_edge + b + 0.35, zt + 0.35), (y_edge - 0.35, zt + 0.35), (y_edge - 0.35, zt - b - 0.35)]
                )
                return make_face(Plane.YZ.offset(xp) * Polyline(*pts, close=True))

            top_stations = [
                (x_mid0, WING_H, 0.05),
                (x_mid1, WING_ARM_H, 0.55),
                (x_mid2, WING_ARM_H, 0.55),
                (x_mid3, WING_ROOT_H, 0.55),
                (x_in, WING_ROOT_H, 0.55),
            ]
            for idx_s in range(len(top_stations) - 1):
                xa, za, ba = top_stations[idx_s]
                xb, zb, bb = top_stations[idx_s + 1]
                wings_solid = wings_solid - loft([_top_face(xa, za, ba), _top_face(xb, zb, bb)])

    # D. Interior cavity guard: ensure zero wing root solid enters the LiPo or XIAO compartment
    wings_solid = wings_solid - PosBox(CAV_X0, CAV_X1, CAV_Y0, CAV_Y1, FLOOR_T, 20.0)

    # E. Slot cutouts with R=1.40 mm concave inner root flares (keeps 31 mm strap clear while widening body attachment)
    left_bar_x1 = -SLOT_W_X                # -6.00 mm
    right_bar_x0 = ENC_L + SLOT_W_X       # +53.00 mm
    for sx0, sx1, r_left, r_right in (
        (left_bar_x1, 0.0, 0.80, SLOT_INNER_FLARE_R),
        (ENC_L, right_bar_x0, SLOT_INNER_FLARE_R, 0.80),
    ):
        cx_s = 0.5 * (sx0 + sx1)
        sk_s = Plane.XY.offset(-0.50) * Rectangle(sx1 - sx0, SLOT_LEN_Y)
        sk_s = fillet([v for v in sk_s.vertices() if v.X < 0.0], r_left)
        sk_s = fillet([v for v in sk_s.vertices() if v.X > 0.0], r_right)
        slot_cut = extrude(sk_s, amount=WING_ROOT_H + 1.00).translate((cx_s, 0.0, 0.0))
        wings_solid = wings_solid - slot_cut

    base = base + wings_solid

    # E2. Inner slot Z=0 chest-side bevels (zero 90-deg edges touching bare chest skin)
    cbar_y_span = SLOT_LEN_Y - 0.04
    for x_edge, xsgn in ((left_bar_x1, +1.0), (right_bar_x0, -1.0)):
        c_pts = (
            [(x_edge - WING_CHEST_CHAMFER - 0.15, -0.15), (x_edge + 0.05, -0.15), (x_edge + 0.05, WING_CHEST_CHAMFER + 0.05)]
            if xsgn > 0
            else [(x_edge + WING_CHEST_CHAMFER + 0.15, -0.15), (x_edge - 0.05, -0.15), (x_edge - 0.05, WING_CHEST_CHAMFER + 0.05)]
        )
        base = base - extrude(
            make_face(Plane.XZ.offset(-0.5 * cbar_y_span) * Polyline(*c_pts, close=True)),
            amount=cbar_y_span,
            dir=(0, -1, 0),
        )

    arm_bev = 0.55
    for x_a0, x_a1 in ((left_bar_x1, -1.20), (ENC_L + 1.20, right_bar_x0)):
        for ysgn in (-1.0, +1.0):
            y_in = ysgn * 0.5 * SLOT_LEN_Y
            arm_bev_pts = (
                [(y_in - 0.05, -0.15), (y_in + arm_bev + 0.15, -0.15), (y_in - 0.05, arm_bev + 0.05)]
                if ysgn > 0
                else [(y_in + 0.05, -0.15), (y_in - arm_bev - 0.15, -0.15), (y_in + 0.05, arm_bev + 0.05)]
            )
            base = base - extrude(
                make_face(Plane.YZ.offset(x_a0) * Polyline(*arm_bev_pts, close=True)),
                amount=x_a1 - x_a0,
                dir=(1, 0, 0),
            )

    # Smooth 45-deg -> R=1.60 mm tangent-rolled Base underside strap ramps across SLOT_RAMP_Y (never cuts |Y|>=16 bridge arms)
    r_roll = 1.60
    z_roll_top = (BASE_RAMP_DX - r_roll) + r_roll * math.sqrt(2.0)  # 3.2627 mm
    n_roll = 10
    l_roll_pts = [
        (r_roll + r_roll * math.cos(math.pi + 0.25 * math.pi * k / n_roll),
         z_roll_top + r_roll * math.sin(math.pi + 0.25 * math.pi * k / n_roll))
        for k in range(n_roll + 1)
    ]
    ramp_l_pts = [(-0.02, -0.25), (BASE_RAMP_DX + 0.25, -0.25), (BASE_RAMP_DX, 0.0)] + list(reversed(l_roll_pts)) + [(-0.02, z_roll_top)]
    ramp_r_pts = [(ENC_L - x, z) for (x, z) in reversed(ramp_l_pts)]
    for rp in (ramp_l_pts, ramp_r_pts):
        ramp_cut = extrude(
            make_face(Plane.XZ.offset(-0.5 * SLOT_RAMP_Y) * Polyline(*rp, close=True)),
            amount=SLOT_RAMP_Y,
            dir=(0, -1, 0),
        )
        base = base - ramp_cut

    # Pillow-oval lozenge crest on 3.40 x 1.60 mm C-bars (r_arc = 0.85 mm meets 0.75 mm chest bevel cleanly at Z=0.75 mm)
    r_arc = 0.85
    z_arc_base = WING_H - r_arc  # 0.75 mm
    n_arc = 10
    for bar_x0, bar_x1 in ((-WING_EXT, left_bar_x1), (right_bar_x0, ENC_L + WING_EXT)):
        x_in_c = bar_x1 - r_arc
        x_out_c = bar_x0 + r_arc
        out_arc = [
            (x_out_c - r_arc * math.cos(0.5 * math.pi * k / n_arc), z_arc_base + r_arc * math.sin(0.5 * math.pi * k / n_arc))
            for k in range(n_arc + 1)
        ]
        out_spandrel = [(bar_x0 - 0.20, z_arc_base), (bar_x0 - 0.20, WING_H + 0.20), (x_out_c + 0.02, WING_H + 0.20)] + list(reversed(out_arc))
        in_arc = [
            (x_in_c + r_arc * math.cos(0.5 * math.pi * k / n_arc), z_arc_base + r_arc * math.sin(0.5 * math.pi * k / n_arc))
            for k in range(n_arc + 1)
        ]
        in_spandrel = [(bar_x1 + 0.20, z_arc_base)] + in_arc + [(x_in_c - 0.02, WING_H + 0.20), (bar_x1 + 0.20, WING_H + 0.20)]
        for sp in (out_spandrel, in_spandrel):
            sp_cut = extrude(
                make_face(Plane.XZ.offset(-0.5 * SLOT_LEN_Y) * Polyline(*sp, close=True)),
                amount=SLOT_LEN_Y,
                dir=(0, -1, 0),
            )
            base = base - sp_cut

    # Wider double-flared hourglass slip-in slits + 0.45 mm top-entry bevel
    l_pts = [
        (-WING_EXT - 0.40, -SLIT_OUTER_HALF_Y),
        (-WING_EXT + 0.90, -SLIT_OUTER_HALF_Y),
        (-WING_EXT + 1.80, -SLIT_THROAT_HALF_Y),
        (left_bar_x1 - 0.40, -SLIT_THROAT_HALF_Y),
        (left_bar_x1 + 0.30, -SLIT_INNER_HALF_Y),
        (left_bar_x1 + 0.30, +SLIT_INNER_HALF_Y),
        (left_bar_x1 - 0.40, +SLIT_THROAT_HALF_Y),
        (-WING_EXT + 1.80, +SLIT_THROAT_HALF_Y),
        (-WING_EXT + 0.90, +SLIT_OUTER_HALF_Y),
        (-WING_EXT - 0.40, +SLIT_OUTER_HALF_Y),
    ]
    x_out_r = ENC_L + WING_EXT
    r_pts = [
        (x_out_r + 0.40, -SLIT_OUTER_HALF_Y),
        (x_out_r - 0.90, -SLIT_OUTER_HALF_Y),
        (x_out_r - 1.80, -SLIT_THROAT_HALF_Y),
        (right_bar_x0 + 0.40, -SLIT_THROAT_HALF_Y),
        (right_bar_x0 - 0.30, -SLIT_INNER_HALF_Y),
        (right_bar_x0 - 0.30, +SLIT_INNER_HALF_Y),
        (right_bar_x0 + 0.40, +SLIT_THROAT_HALF_Y),
        (x_out_r - 1.80, +SLIT_THROAT_HALF_Y),
        (x_out_r - 0.90, +SLIT_OUTER_HALF_Y),
        (x_out_r + 0.40, +SLIT_OUTER_HALF_Y),
    ]
    for s_pts in (l_pts, list(reversed(r_pts))):
        base = base - extrude(Plane.XY.offset(-0.50) * Polygon(*s_pts, align=None), amount=WING_H + 1.00, dir=(0, 0, 1))

    slit_bev_h = 0.45
    slit_top_profile = [
        (-SLIT_THROAT_HALF_Y, WING_H - slit_bev_h),
        (-SLIT_THROAT_HALF_Y - slit_bev_h, WING_H + 0.25),
        (+SLIT_THROAT_HALF_Y + slit_bev_h, WING_H + 0.25),
        (+SLIT_THROAT_HALF_Y, WING_H - slit_bev_h),
    ]
    slit_bot_h = 0.50
    slit_bot_profile = [
        (-SLIT_THROAT_HALF_Y - slit_bot_h - 0.15, -0.15),
        (+SLIT_THROAT_HALF_Y + slit_bot_h + 0.15, -0.15),
        (+SLIT_THROAT_HALF_Y, slit_bot_h),
        (-SLIT_THROAT_HALF_Y, slit_bot_h),
    ]
    for bx_s in (-WING_EXT - 0.30, right_bar_x0 - 0.30):
        base = base - extrude(
            make_face(Plane.YZ.offset(bx_s) * Polyline(*slit_top_profile, close=True)),
            amount=WING_OUTER_BAR + 0.60,
            dir=(1, 0, 0),
        )
        base = base - extrude(
            make_face(Plane.YZ.offset(bx_s) * Polyline(*slit_bot_profile, close=True)),
            amount=WING_OUTER_BAR + 0.60,
            dir=(1, 0, 0),
        )

    assert not base.is_inside((-WING_EXT + 1.70, 0.0, 0.80)), "Left (-X) wing slip-in slit must be open air!"
    assert not base.is_inside((ENC_L + WING_EXT - 1.70, 0.0, 0.80)), "Right (+X) wing slip-in slit must be open air!"

    # G. Structural wing-to-body junction & cavity/strap clearance assertions
    for xr, xin in ((0.0, -0.25), (ENC_L, ENC_L + 0.25)):
        for sy in (-1.0, +1.0):
            assert base.is_inside((xr, sy * 16.80, 0.20)), f"Pinched wing bed root at x={xr}, y={sy * 16.80}!"
            assert base.is_inside((xr, sy * 17.20, 1.80)), f"Pinched wing mid root at x={xr}, y={sy * 17.20}!"
            assert base.is_inside((xr, sy * 17.20, 3.10)), f"Missing upper buttress flare at x={xr}, y={sy * 17.20}!"
            assert base.is_inside((xin, sy * 15.80, 0.80)), f"Missing concave XY root flare at x={xin}, y={sy * 15.80}!"
    for sx in (-3.00, ENC_L + 3.00):
        for sy in (-15.50, +15.50):
            assert not base.is_inside((sx, sy, 1.00)), f"31 mm strap clearance blocked at x={sx}, y={sy}!"
    for cx in (CAV_X0 + 0.50, CAV_X1 - 0.50):
        for cy in (CAV_Y0 + 0.50, CAV_Y1 - 0.50):
            assert not base.is_inside((cx, cy, FLOOR_T + 0.50)), f"Wing buttress intruded cavity at ({cx}, {cy})!"
    return base


def _add_base_internals(base, div_top_z):
    """Add flush +Y battery wire corridor (DIV1 stops at Y=11.40), XIAO C6 w/ dual drop-in wire slots, USB-C, and SW1."""
    # DIV1 stops cleanly at Y=+11.40 -> full 4.00 mm flush +Y corridor open to floor against perimeter wall
    div1 = PosBox(DIV1_X0, DIV1_X1, CAV_Y0 - 0.1, +11.40, FLOOR_T - 0.10, div_top_z)
    base = base + div1
    assert not base.is_inside((0.5 * (DIV1_X0 + DIV1_X1), +13.50, 2.50)), "Flush +Y battery wire corridor must be open!"

    xiao_wall_top_z = 6.00
    xiao_pocket, _, xiao_spec = pcb_helpers.build_floated_module_pocket(
        XIAO_PLACED,
        well_floor_z=FLOOR_T,
        wall_top_z=xiao_wall_top_z,
        wall_t=1.00,
        open_usb_side="-Y",
        usb_opening_w=10.20,
    )
    clip_box = PosBox(DIV1_X0, CAV_X1, CAV_Y0 + 0.02, XIAO_POCK_Y1 + 1.20, FLOOR_T - 0.2, xiao_wall_top_z + 0.2)
    base = base + xiao_pocket.intersect(clip_box)

    for bx_post0, bx_post1 in ((XIAO_BX0, XIAO_BX0 + 2.20), (XIAO_BX1 - 2.20, XIAO_BX1)):
        base = base + PosBox(bx_post0, bx_post1, XIAO_POCK_Y1, XIAO_POCK_Y1 + 1.60, FLOOR_T - 0.1, xiao_wall_top_z)

    usb_x = XIAO_PLACED["usb_xy"][0]
    usb_sk = Plane.XZ * SlotOverall(10.00, 3.60)
    usb_cut = extrude(usb_sk, amount=WALL_USB + 2.40).translate((usb_x, CAV_Y0 + 0.80, FLOOR_T + 1.80))
    base = base - usb_cut

    rib_t = 1.00
    bar_h = 3.20
    top_bar = PosBox(SW_CX - SW_HALF_C, SW_CX + SW_HALF_C, SW_CY + SW_HALF_C, SW_CY + SW_HALF_C + rib_t, FLOOR_T - 0.10, FLOOR_T + bar_h)
    left_ctr = PosBox(SW_CX - SW_HALF_C - rib_t, SW_CX - SW_HALF_C, SW_CY - 1.50, SW_CY + 1.50, FLOOR_T - 0.10, FLOOR_T + bar_h)
    right_ctr = PosBox(SW_CX + SW_HALF_C, SW_CX + SW_HALF_C + rib_t, SW_CY - 1.50, SW_CY + 1.50, FLOOR_T - 0.10, FLOOR_T + bar_h)
    base = base + top_bar + left_ctr + right_ctr

    # Dual 2.40 mm open-top drop-in wire slots through XIAO north (+Y) wall (flanking SW1 south wall -> under-C6 airgap!)
    for sx0, sx1 in ((28.10, 30.50), (38.12, 40.52)):
        base = base - PosBox(sx0, sx1, XIAO_POCK_Y1 - 0.20, XIAO_POCK_Y1 + 1.20, FLOOR_T - 0.05, 6.20)
    assert not base.is_inside((29.30, XIAO_POCK_Y1 + 0.50, 2.50)), "Left under-C6 drop-in wire slot must be open!"
    assert not base.is_inside((39.32, XIAO_POCK_Y1 + 0.50, 2.50)), "Right under-C6 drop-in wire slot must be open!"

    assert base.is_inside((SW_CX, XIAO_POCK_Y1 + 0.50, FLOOR_T + 1.20)), "Shared C6/SW1 wall missing!"
    assert base.is_inside((SW_CX - SW_HALF_C - 0.50, SW_CY, FLOOR_T + 1.20)), "SW1 -X 3mm center bar missing!"
    assert base.is_inside((SW_CX + SW_HALF_C + 0.50, SW_CY, FLOOR_T + 1.20)), "SW1 +X 3mm center bar missing!"
    for lx_s in (-1.0, 1.0):
        for ly_s in (-1.0, 1.0):
            assert not base.is_inside((SW_CX + lx_s * (SW_HALF_C + 0.50), SW_CY + ly_s * 2.25, FLOOR_T + 1.20)), "SW1 corner leg zone must be open!"

    return base, xiao_spec


def _build_tongue_and_clr(h_shelf):
    """Concentric R=2.55/2.65mm +Y tongue & R=4.50 front-corner trimmed -X/+X tongues (zero front corner slivers!)."""
    y_tongue_start = CAV_Y0 + 1.60  # -15.60 mm (safely past R=4.50 front corner tangent)
    tongue_outer = _rounded_rect_prism(
        CAV_X0 - TONGUE_T, CAV_X1 + TONGUE_T,
        y_tongue_start - 1.00, CAV_Y1 + TONGUE_T,
        h_shelf - 0.10, h_shelf + TONGUE_H, 2.55,
    )
    tongue_inner = PosBox(CAV_X0, CAV_X1, CAV_Y0 - 0.50, CAV_Y1, h_shelf - 0.20, h_shelf + TONGUE_H + 0.20)
    tongue = (tongue_outer - tongue_inner) - PosBox(
        -10.0, ENC_L + 10.0, Y_MIN - 5.0, y_tongue_start, h_shelf - 0.50, h_shelf + TONGUE_H + 0.50
    )

    clr_outer = _rounded_rect_prism(
        CAV_X0 - TONGUE_T - RADIAL_CLR, CAV_X1 + TONGUE_T + RADIAL_CLR,
        y_tongue_start - 1.10, CAV_Y1 + TONGUE_T + RADIAL_CLR,
        h_shelf - 0.10, h_shelf + TONGUE_H + 0.15, 2.65,
    ) - PosBox(-10.0, ENC_L + 10.0, Y_MIN - 5.0, y_tongue_start - 0.10, h_shelf - 0.50, h_shelf + TONGUE_H + 0.50)

    return _build_snap_tongue_with_custom_barb(tongue, clr_outer, h_shelf)


def _add_paddle_and_nub(lid_mated, lid_ceil_z, h_total):
    """Add rounded-far-corner flex-paddle (R=4.00), Option 2 rounded-square tactile moat + 3 grip grooves, and 0.25mm nub."""
    pad_outer = _rounded_rect_prism(
        HINGE_X0 - 4.0, PADDLE_X1 + SLOT_GAP, PADDLE_Y0 - SLOT_GAP, PADDLE_Y1 + SLOT_GAP,
        lid_ceil_z - 0.25, h_total + 0.35, PADDLE_CORNER_R + SLOT_GAP,
    )
    pad_inner = _rounded_rect_prism(
        HINGE_X0 - 4.0, PADDLE_X1, PADDLE_Y0, PADDLE_Y1,
        lid_ceil_z - 0.35, h_total + 0.45, PADDLE_CORNER_R,
    )
    u_slot = (pad_outer - pad_inner).intersect(
        PosBox(HINGE_X0, PADDLE_X1 + SLOT_GAP + 1.0, PADDLE_Y0 - SLOT_GAP - 1.0, PADDLE_Y1 + SLOT_GAP + 1.0, lid_ceil_z - 0.30, h_total + 0.40)
    )
    hinge_relief = PosBox(HINGE_X0 - 0.20, HINGE_X0 + 3.40, PADDLE_Y0, PADDLE_Y1, lid_ceil_z - 0.10, lid_ceil_z + 0.65)

    # Option 2 Bold Rounded-Square Tactile Perimeter (16.40 x 12.60 mm, R=3.60, 1.20 mm moat x 0.50 mm deep -> W_eff <= 1.25)
    moat_out = _rounded_rect_prism(BTN_CX - 8.20, BTN_CX + 8.20, BTN_CY - 6.30, BTN_CY + 6.30, h_total - 0.50, h_total + 0.25, 3.60)
    moat_in = _rounded_rect_prism(BTN_CX - 7.00, BTN_CX + 7.00, BTN_CY - 5.10, BTN_CY + 5.10, h_total - 0.55, h_total + 0.35, 2.40)
    tactile_moat = moat_out - moat_in

    # 3 Bold Horizontal Finger-Grip Grooves inside the rounded-square island (1.40 mm wide -> 1.20 mm ribs)
    grip_cuts = None
    for dy in (-2.60, 0.0, +2.60):
        g = extrude(Plane.XY.offset(h_total - 0.50) * SlotOverall(9.20, 1.40), amount=0.75).translate((BTN_CX, BTN_CY + dy, 0.0))
        grip_cuts = g if grip_cuts is None else (grip_cuts + g)

    lid_mated = lid_mated - u_slot - hinge_relief - tactile_moat - grip_cuts

    plunger_bot_z = 6.56  # 0.25 mm clean rest gap above 6.31 mm SW1 stem
    nub = Cylinder(radius=2.10, height=(lid_ceil_z - plunger_bot_z) + 0.20, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
        (SW_CX, SW_CY, plunger_bot_z)
    )
    return lid_mated + nub


def build_button_cap():
    """Universal optional glue-on raised concave thumb overlay cap (16.40 x 12.60 x 1.45 mm, R=3.60 mm, prints flat Z=0)."""
    cap = _rounded_rect_prism(-8.20, +8.20, -6.30, +6.30, 0.0, 1.45, 3.60)
    top_e = [e for e in cap.edges() if abs(e.bounding_box().min.Z - 1.45) < 0.05 and abs(e.bounding_box().max.Z - 1.45) < 0.05]
    cap = fillet(top_e, radius=0.65)
    sk_top = Plane.XY.offset(1.48) * fillet(Rectangle(12.20, 8.60).vertices(), 2.20)
    sk_bot = Plane.XY.offset(0.90) * fillet(Rectangle(8.40, 5.00).vertices(), 1.50)
    dish = loft([sk_top, sk_bot])
    return cap - dish


def build_halo_frame():
    """Universal glue-on protective 'Halo Picture Frame' matched to 0.45mm U-slot (25.75 x 20.20 x 1.90 mm, prints flat Z=0)."""
    h_frame = 1.90
    w_out, h_out = 25.75, 20.20
    w_in, h_in = 21.55, 16.50
    dx_in, dy_in = 0.00, +0.10

    def _asym_prism(w, h, r_left, r_right, z0, height):
        sk = Plane.XY.offset(z0) * Rectangle(w, h)
        sk = fillet([v for v in sk.vertices() if v.X < 0.0], r_left)
        sk = fillet([v for v in sk.vertices() if v.X > 0.0], r_right)
        return extrude(sk, amount=height)

    outer = _asym_prism(w_out, h_out, 3.20, 6.20, 0.0, h_frame)
    inner = _asym_prism(w_in, h_in, 1.40, 4.55, -0.25, h_frame + 0.50).translate((dx_in, dy_in, 0.0))
    frame = outer - inner
    top_e = [
        e for e in frame.edges()
        if abs(e.bounding_box().min.Z - h_frame) < 0.05 and abs(e.bounding_box().max.Z - h_frame) < 0.05
    ]
    frame = fillet(top_e, radius=0.60)
    assert len(frame.solids()) == 1 and frame.is_valid, "Halo frame must be a single valid solid!"
    assert not frame.is_inside((0.0, 0.0, 0.95)), "Halo frame window must be hollow!"
    return frame


def _add_mic_cup(lid_mated, lid_ceil_z, h_total, mode, side_y=+1):
    """Add INMP441 Ø14.40 mm cup, 0.35 mm seal ring, wire slot & either 45-deg corner tunnel or 45-deg countersunk flat hole."""
    mic_cy = float(side_y) * abs(MIC_CY)
    r_in = 0.5 * MIC_CUP_ID
    r_out = r_in + MIC_WALL
    cup_z0 = lid_ceil_z - 2.40  # 6.55 mm (0.59 mm clear above 5.96 mm LiPo)
    cup = (
        Cylinder(radius=r_out, height=(lid_ceil_z - cup_z0) + 0.20, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((MIC_CX, mic_cy, cup_z0))
        - Cylinder(radius=r_in, height=(lid_ceil_z - cup_z0) + 0.40, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((MIC_CX, mic_cy, cup_z0 - 0.20))
    )
    cup = cup.intersect(PosBox(CAV_X0 + 0.15, CAV_X1 - 0.15, CAV_Y0 + 0.15, CAV_Y1 - 0.15, cup_z0 - 0.5, lid_ceil_z + 0.5))
    cup = cup - PosBox(MIC_CX + r_in - 0.50, MIC_CX + r_out + 0.50, mic_cy - 3.00, mic_cy + 3.00, cup_z0 - 0.20, lid_ceil_z - 0.80)

    seal_z0 = lid_ceil_z - 0.35
    seal_ring = (
        Cylinder(radius=3.00, height=0.50, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((MIC_CX, mic_cy, seal_z0))
        - Cylinder(radius=1.50, height=0.80, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((MIC_CX, mic_cy, seal_z0 - 0.15))
    )
    lid_mated = lid_mated + cup + seal_ring

    if mode == "corner":
        dx = 1.32 - MIC_CX
        dy = float(side_y) * 17.48 - mic_cy
        angle_deg = math.degrees(math.atan2(dy, dx))
        port_plenum = Cylinder(radius=1.50, height=1.20, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((MIC_CX, mic_cy, seal_z0 - 0.10))
        gable_pts = [
            (-1.40, lid_ceil_z - 0.35),
            (+1.40, lid_ceil_z - 0.35),
            (+1.40, lid_ceil_z),
            (+0.50, lid_ceil_z + 0.90),
            (-0.50, lid_ceil_z + 0.90),
            (-1.40, lid_ceil_z),
        ]
        duct = extrude(
            make_face(Plane.YZ * Polyline(*gable_pts, close=True)),
            amount=18.50,
            dir=(1, 0, 0),
        ).rotate(Axis.Z, angle_deg).translate((MIC_CX, mic_cy, 0.0))

        rib = PosBox(0.0, 15.00, -2.40, +2.40, lid_ceil_z - 1.00, lid_ceil_z + 0.15).rotate(Axis.Z, angle_deg).translate((MIC_CX, mic_cy, 0.0))
        rib = rib.intersect(PosBox(CAV_X0 + 0.15, CAV_X1 - 0.15, CAV_Y0 + 0.15, CAV_Y1 - 0.15, lid_ceil_z - 1.20, lid_ceil_z + 0.25))
        lid_mated = (lid_mated + rib) - port_plenum - duct
    else:
        bore = Cylinder(radius=1.40, height=h_total - seal_z0 + 0.40, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((MIC_CX, mic_cy, seal_z0 - 0.10))
        csink = loft([
            Plane.XY.offset(h_total + 0.02) * Circle(2.10),
            Plane.XY.offset(h_total - 0.70) * Circle(1.40),
        ]).translate((MIC_CX, mic_cy, 0.0))
        lid_mated = lid_mated - bore - csink

    return lid_mated


def build_v301_pebble():
    """Ultra-Slim Polar-Pebble v3.0.1 (47.0 x 37.6 x 8.90 mm, No-Mic)."""
    h_shelf, h_usb_wall = 3.80, 5.60
    lid_ceil_z = h_shelf + TONGUE_H + 0.15  # 7.15
    h_total = lid_ceil_z + ROOF_T           # 8.90

    hull = _build_pebble_hull(h_total)
    hull = hull - PosBox(CAV_X0, CAV_X1, CAV_Y0, CAV_Y1, FLOOR_T, lid_ceil_z)

    deb1 = extrude(Plane.XY.offset(h_total - 0.40) * Text("ARMORY", font_size=5.6, font_style=FontStyle.BOLD, align=(Align.CENTER, Align.CENTER)), amount=0.60).translate((23.5, -6.2, 0.0))
    deb2 = extrude(Plane.XY.offset(h_total - 0.40) * Text("v3.0.1", font_size=5.0, font_style=FontStyle.BOLD, align=(Align.CENTER, Align.CENTER)), amount=0.60).translate((23.5, -12.6, 0.0))
    hull = hull - deb1 - deb2

    split_upper = PosBox(-10.0, ENC_L + 10.0, CAV_Y0, 30.0, h_shelf, h_total + 5.0) + PosBox(-10.0, ENC_L + 10.0, -30.0, CAV_Y0, h_usb_wall, h_total + 5.0)
    split_lower = PosBox(-10.0, ENC_L + 10.0, CAV_Y0, 30.0, -5.0, h_shelf) + PosBox(-10.0, ENC_L + 10.0, -30.0, CAV_Y0, -5.0, h_usb_wall)
    base_raw = hull - split_upper
    lid_raw = hull - split_lower

    tongue, clr_outer, snaps_spec = _build_tongue_and_clr(h_shelf)
    base = _add_rounded_strap_wings(base_raw + tongue)
    base, xiao_spec = _add_base_internals(base, div_top_z=5.80)

    lid_mated = _add_paddle_and_nub(lid_raw - clr_outer, lid_ceil_z, h_total)
    lid_print = lid_mated.rotate(Axis.Y, 180.0).translate((ENC_L, 0.0, h_total))
    return base, lid_mated, lid_print, snaps_spec, xiao_spec, h_total


def build_v31_pebble():
    """Polar-Pebble v3.1 (+Mic Shared Base + 4 Swappable Lids: Same/Opp x 45-deg Corner Tunnel / Flat Countersink)."""
    h_shelf = 5.60
    lid_ceil_z = h_shelf + TONGUE_H + 0.15  # 8.95
    h_total = lid_ceil_z + ROOF_T           # 10.70

    hull = _build_pebble_hull(h_total)
    hull = hull - PosBox(CAV_X0, CAV_X1, CAV_Y0, CAV_Y1, FLOOR_T, lid_ceil_z)

    base_raw = hull - PosBox(-10.0, ENC_L + 10.0, -30.0, 30.0, h_shelf, h_total + 5.0)
    lid_raw = hull - PosBox(-10.0, ENC_L + 10.0, -30.0, 30.0, -5.0, h_shelf)

    tongue, clr_outer, snaps_spec = _build_tongue_and_clr(h_shelf)
    # 45-deg -X/+Y corner tongue notch for Lid A1 corner tunnel (compatible with all 4 Lids)
    ang_pos = math.degrees(math.atan2(17.48 - abs(MIC_CY), 1.32 - MIC_CX))
    corner_notch = (
        PosBox(8.00, 19.50, -2.40, +2.40, lid_ceil_z - 1.35, h_shelf + TONGUE_H + 0.40)
        .rotate(Axis.Z, ang_pos)
        .translate((MIC_CX, +abs(MIC_CY), 0.0))
    )
    tongue = tongue - corner_notch

    base = _add_rounded_strap_wings(base_raw + tongue)
    base, xiao_spec = _add_base_internals(base, div_top_z=6.20)

    lid_base = lid_raw - clr_outer

    def _finish_v31_lid(rev_tag, mode, side_y):
        if side_y > 0:
            tx, y1, y2, s1, s2 = 14.5, -6.4, -12.8, 5.4, 5.0
        else:
            tx, y1, y2, s1, s2 = 10.6, +10.8, +5.2, 4.2, 4.0
        d1 = extrude(Plane.XY.offset(h_total - 0.40) * Text("ARMORY", font_size=s1, font_style=FontStyle.BOLD, align=(Align.CENTER, Align.CENTER)), amount=0.60).translate((tx, y1, 0.0))
        d2 = extrude(Plane.XY.offset(h_total - 0.40) * Text(rev_tag, font_size=s2, font_style=FontStyle.BOLD, align=(Align.CENTER, Align.CENTER)), amount=0.60).translate((tx, y2, 0.0))
        lm = _add_paddle_and_nub(lid_base - d1 - d2, lid_ceil_z, h_total)
        lm = _add_mic_cup(lm, lid_ceil_z, h_total, mode, side_y=side_y)
        lp = lm.rotate(Axis.Y, 180.0).translate((ENC_L, 0.0, h_total))
        return lm, lp

    lid_a1_m, lid_a1_p = _finish_v31_lid("v3.1 A1", "corner", +1)
    lid_a2_m, lid_a2_p = _finish_v31_lid("v3.1 A2", "corner", -1)
    lid_b1_m, lid_b1_p = _finish_v31_lid("v3.1 B1", "flat", +1)
    lid_b2_m, lid_b2_p = _finish_v31_lid("v3.1 B2", "flat", -1)
    lids = {
        "a1": (lid_a1_m, lid_a1_p),
        "a2": (lid_a2_m, lid_a2_p),
        "b1": (lid_b1_m, lid_b1_p),
        "b2": (lid_b2_m, lid_b2_p),
    }
    return base, lids, snaps_spec, xiao_spec, h_total


def _wire_routes_3d(z_wire, with_mic=False, mic_side_y=1):
    p_d1 = XIAO_PLACED["pins"]["D1"]
    p_gnd = XIAO_PLACED["pins"]["GND"]
    p_bat_pos = [XIAO_CX - 3.5, XIAO_CY + 3.0]
    p_bat_neg = [XIAO_CX - 3.5, XIAO_CY + 1.0]
    routes = [
        {"net": "BAT+", "color": "#dc2626", "points": [[21.0, +13.8, z_wire], [24.6, +13.8, z_wire], [27.0, +6.5, z_wire], [p_bat_pos[0], p_bat_pos[1], z_wire]]},
        {"net": "BAT-", "color": "#111827", "points": [[21.0, +12.4, z_wire], [24.6, +12.4, z_wire], [27.0, +4.5, z_wire], [p_bat_neg[0], p_bat_neg[1], z_wire]]},
        {"net": "BTN1_D1", "color": "#2563eb", "points": [[p_d1[0], p_d1[1], z_wire], [29.4, +6.1, z_wire], [SW_CX - 4.4, +6.1, 2.50]]},
        {"net": "GND_SW", "color": "#475569", "points": [[p_gnd[0], p_gnd[1], z_wire], [39.2, +6.1, z_wire], [SW_CX + 4.4, +6.1, 2.50]]},
    ]
    if with_mic:
        mcy = float(mic_side_y) * abs(MIC_CY)
        for net, col, py_off, xpin in [
            ("MIC_3V3", "#ef4444", -1.5, XIAO_PLACED["pins"]["3V3"]),
            ("MIC_SCK_D2", "#8b5cf6", -0.5, XIAO_PLACED["pins"]["D2"]),
            ("MIC_WS_D3", "#10b981", +0.5, XIAO_PLACED["pins"]["D3"]),
            ("MIC_SD_D4", "#f59e0b", +1.5, XIAO_PLACED["pins"]["D4"]),
        ]:
            pts = (
                [[20.6, mcy + py_off, z_wire], [24.6, +12.6 + 0.4 * py_off, z_wire], [27.6, +1.5 + py_off, z_wire], [xpin[0], xpin[1], z_wire]]
                if mic_side_y > 0
                else [[20.6, mcy + py_off, z_wire], [22.8, +2.0 + 0.4 * py_off, z_wire], [24.6, +12.6 + 0.4 * py_off, z_wire], [27.6, +1.5 + py_off, z_wire], [xpin[0], xpin[1], z_wire]]
            )
            routes.append({"net": net, "color": col, "points": pts})
    return routes


def _write_spec_json(path, title, h_total, comb_z, req_z, z_wire, snaps_spec, xiao_spec, with_mic=False, mic_side_y=1):
    xs = dict(xiao_spec)
    xs["name"] = "Seeed_XIAO_ESP32_C6"
    xs["pcb_top_z"] = round(FLOOR_T + float(C6["pier_height_mm"]) + 1.27, 4)
    xs.pop("aligned_vias", None)

    components = [
        {"label": "LP502030 LiPo 250mAh", "x": 3.80,                    "y": -15.60,              "w": 19.92, "h": 30.75},
        {"label": "Seeed XIAO ESP32-C6",  "x": round(XIAO_BX0, 3),      "y": round(XIAO_BY0, 3), "w": round(XIAO_BX1 - XIAO_BX0, 3), "h": round(XIAO_BY1 - XIAO_BY0, 3)},
        {"label": "SW1 6.05x6.05mm",      "x": round(SW_CX - 3.025, 3), "y": round(SW_CY - 3.025, 3), "w": 6.05, "h": 6.05},
    ]
    pins = [
        {"name": "D1",  "x": XIAO_PLACED["pins"]["D1"][0],  "y": XIAO_PLACED["pins"]["D1"][1],  "net": "BTN1_D1"},
        {"name": "GND", "x": XIAO_PLACED["pins"]["GND"][0], "y": XIAO_PLACED["pins"]["GND"][1], "net": "GND_SW"},
        {"name": "SW1", "x": round(SW_CX, 3),               "y": round(SW_CY, 3),               "net": "BTN1_D1"},
    ]
    if with_mic:
        pins.extend([
            {"name": "D2",  "x": XIAO_PLACED["pins"]["D2"][0],  "y": XIAO_PLACED["pins"]["D2"][1],  "net": "MIC_SCK_D2"},
            {"name": "D3",  "x": XIAO_PLACED["pins"]["D3"][0],  "y": XIAO_PLACED["pins"]["D3"][1],  "net": "MIC_WS_D3"},
            {"name": "D4",  "x": XIAO_PLACED["pins"]["D4"][0],  "y": XIAO_PLACED["pins"]["D4"][1],  "net": "MIC_SD_D4"},
            {"name": "3V3", "x": XIAO_PLACED["pins"]["3V3"][0], "y": XIAO_PLACED["pins"]["3V3"][1], "net": "MIC_3V3"},
        ])

    spec = {
        "project": title,
        "title": f"{title} — BRep Internals",
        "architecture": "method2",
        "uses_wire_combs": False,
        "has_usb_port": True,
        "has_electronics": True,
        "has_z0_deboss": False,
        "well_floor_z": FLOOR_T,
        "mated_lid_translate_z": h_total,
        "pier_slice_z": 2.20,
        "comb_slice_z": comb_z,
        "longitudinal_slice_x": round(SW_CX, 2),
        "transverse_slice_y": 0.0,
        "comb_zoom_box": [22.0, 46.5, -18.5, 18.5],
        "z_budget": {"required_stack_mm": req_z, "max_excess_mm": 1.60},
        "xy_compactness_exempt": True,
        "components": components,
        "pcb_supports": [xs],
        "lid_snaps": snaps_spec,
        "chip_pockets": [
            {"name": "LP502030_LiPo_Bay", "min": [4.5, -15.0, 2.0], "max": [23.0, 14.2, 5.2]},
            {"name": "XIAO_C6_Airgap",    "min": [27.0, -15.5, 5.2], "max": [41.5, 3.0, 6.8]},
        ],
        "wire_routes_3d": _wire_routes_3d(z_wire, with_mic=with_mic, mic_side_y=mic_side_y),
        "pins": pins,
    }
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fp:
        json.dump(spec, fp, indent=2)


def main():
    os.makedirs(MODELS_DIR, exist_ok=True)

    b301, lm301, lp301, sn301, xs301, h301 = build_v301_pebble()
    b31, v31_lids, sn31, xs31, h31 = build_v31_pebble()
    btn_cap = build_button_cap()
    halo_frame = build_halo_frame()

    for lbl, b, lm in [
        ("v3.0.1 Slim Pebble", b301, lm301),
        ("v3.1 A1 Same-Side 45-deg Corner", b31, v31_lids["a1"][0]),
        ("v3.1 A2 Opp-Side 45-deg Corner", b31, v31_lids["a2"][0]),
        ("v3.1 B1 Same-Side Flat Countersink", b31, v31_lids["b1"][0]),
        ("v3.1 B2 Opp-Side Flat Countersink", b31, v31_lids["b2"][0]),
    ]:
        inter = b.intersect(lm)
        vol = sum(s.volume for s in inter.solids()) if inter and hasattr(inter, "solids") and len(inter.solids()) > 0 else 0.0
        print(f"Mated check [{lbl}]: {vol:.6f} mm^3")
        assert vol < 0.15, f"Mated collision in {lbl}: {vol:.4f} mm^3"

    exports = [
        ("armoryclicker_v301_base.step", b301),
        ("armoryclicker_v301_lid.step", lp301),
        ("armoryclicker_v31_base.step", b31),
        ("armoryclicker_v31_lid_a1_corner_same.step", v31_lids["a1"][1]),
        ("armoryclicker_v31_lid_a2_corner_opp.step", v31_lids["a2"][1]),
        ("armoryclicker_v31_lid_b1_flat_same.step", v31_lids["b1"][1]),
        ("armoryclicker_v31_lid_b2_flat_opp.step", v31_lids["b2"][1]),
        ("armoryclicker_button_cap.step", btn_cap),
        ("armoryclicker_halo_frame.step", halo_frame),
    ]
    for fn, part in exports:
        p = os.path.join(MODELS_DIR, fn)
        export_step(part, p)
        print(f"  - {fn} ({os.path.getsize(p):,} bytes)")

    _write_spec_json(os.path.join(SCRATCH_DIR, "armoryclicker_spec_v301.json"), "ArmoryClicker v3.0.1 Pebble (65.8 x 37.6 x 8.9 mm)", h301, 3.50, 7.55, 6.45, sn301, xs301, with_mic=False)
    _write_spec_json(os.path.join(SCRATCH_DIR, "armoryclicker_spec_v31_a1.json"), "ArmoryClicker v3.1 Same-Side +Mic (10.7 mm)", h31, 4.90, 9.50, 6.45, sn31, xs31, with_mic=True, mic_side_y=1)
    _write_spec_json(os.path.join(SCRATCH_DIR, "armoryclicker_spec_v31_a2.json"), "ArmoryClicker v3.1 Opp-Side +Mic (10.7 mm)", h31, 4.90, 9.50, 6.45, sn31, xs31, with_mic=True, mic_side_y=-1)


if __name__ == "__main__":
    main()
