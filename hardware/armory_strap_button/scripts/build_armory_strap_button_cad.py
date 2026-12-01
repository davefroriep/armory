"""
build_armory_strap_button_cad.py
Master Parametric CAD Generator for Polar Soap-Bar ArmoryClicker (v3.2):
  - Rev v3.0.1 (Ultra-Slim No-Mic, 48.8 x 38.6 x 8.90 mm, 67.6 mm Wing-to-Wing)
  - Rev v3.1   (+INMP441 Mic Shared Base, 48.8 x 38.6 x 10.70 mm, w/ 4 Swappable Lids A1/A2/B1/B2)

True Polar Soap-Bar Contour (100% Support-Free Z=0 Printing in PETG):
  - Polar-capsule CORNER_R = 6.50 mm plan corners
  - Compound FDM Soap-Bar edge:
      * Base chest side: 2.30 mm x 45-deg boat-hull bevel -> tangent R=2.00 mm roll (Z=0..3.13 mm)
      * Lid dome: 1.65 mm x 45-deg lead-in -> tangent R=2.60 mm full-radius soap-bar roll (dz=2.73 mm)
  - Indestructible Closed Un-Slotted Wings (32.60 mm slot clears Polar plastic buckle clip):
      * 1.50 x 3.20 mm seamless pillow-oval outer strap bar (ZERO slip-in slit)
      * Full-height tapered triangle side bridge buttresses (3.45 mm v3.0.1 / 5.20 mm v3.1 -> 1.50 mm tip)
  - Caliper-verified internals + 0.40 mm (2-layer) translucent PETG floor light windows under XIAO CHG1 & D4 LEDs

Exported Z=0 Support-Free Component STEPs in models/ (9 parts):
  1. armoryclicker_v301_base.step
  2. armoryclicker_v301_lid.step
  3. armoryclicker_v31_base.step
  4. armoryclicker_v31_lid_a1_corner_same.step
  5. armoryclicker_v31_lid_a2_corner_opp.step
  6. armoryclicker_v31_lid_b1_flat_same.step
  7. armoryclicker_v31_lid_b2_flat_opp.step
  8. armoryclicker_button_cap.step
  9. armoryclicker_halo_frame.step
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
# 1. CALIPER-VERIFIED & TRUE POLAR SOAP-BAR CONSTANTS (mm)
# =============================================================================
ENC_L = 48.80                 # X in [0.00, 48.80]
ENC_W = 38.60                 # Y in [-19.30, +19.30]
Y_MIN = -0.5 * ENC_W          # -19.30 mm
Y_MAX = +0.5 * ENC_W          # +19.30 mm
CORNER_R = 6.50               # True Polar-capsule plan corners
BASE_CHEST_CHAMFER = 2.30     # Deep 45-deg chest-side boat-hull bevel on Base -> Z=3.13mm (< h_shelf=3.80)
PEBBLE_FILLET_R = 2.00        # Base shoulder tangent roll (z_span=1.414mm < 1.50mm -> DRC 14 clean)
LID_PEBBLE_CHAMFER = 1.65     # Deep 45-deg top soap-bar lead-in chamfer on Lid
LID_PEBBLE_FILLET_R = 2.60    # Deep full-radius soap-bar dome roll on Lid (dz=2.73mm)
WING_OUTER_R = 5.00           # v3.7: soft outer wing corner radius (was 3.80)
WING_TOP_ROUND = 0.60         # v3.7: bullnose round on the top outer wing rim
WING_CHEST_CHAMFER = 0.70     # 45-deg chest-side bevel around closed outer oval bar (meets r_arc=0.80 at Z=0.70)

WALL_X_L = 4.30
WALL_X_R = 4.48
WALL_POS_Y = 3.30
WALL_USB = 2.70               # Flush XIAO USB-C wall on -Y (>= 1.60 mm even after 2.30 mm soap-bar bevel)

CAV_X0 = WALL_X_L             # 4.30 mm
CAV_X1 = ENC_L - WALL_X_R     # 44.32 mm (40.02 mm cavity width)
CAV_Y0 = Y_MIN + WALL_USB     # -16.60 mm
CAV_Y1 = Y_MAX - WALL_POS_Y   # +16.00 mm (32.60 mm height for calipered 30.75 mm LP502030 LiPo)

FLOOR_T = 1.20                # Solid Method 2 continuous floor
TONGUE_H = 3.20               # DRC 30: structural shoulder tongue
TONGUE_T = 1.45
RADIAL_CLR = 0.10
BARB_PROUD = 0.55             # DRC 10: 0.45 mm net snap interference
ROOF_T = 1.75                 # >= 1.35 mm backing under 0.40 mm deboss

# Indestructible Closed Un-Slotted Strap Loops (31 mm Polar Pro Strap + Plastic Buckle -> 32.60 mm slot)
WING_EXT = 9.40               # 67.60 mm wing-to-wing (~Polar H10)
WING_H = 1.50                 # Ultra-low 1.50 x 3.20 mm seamless pillow-oval outer strap bar
WING_OUTER_BAR = 3.20         # Solid unbroken loop bar (zero slip-in slit)
SLOT_W_X = WING_EXT - WING_OUTER_BAR  # 6.20 mm open slot flush at X=0 / X=48.80
SLOT_LEN_Y = 32.60            # Y in [-16.30, +16.30] (clears Polar H10 plastic buckle clip!)
SLOT_RAMP_Y = 32.60           # Y in [-16.30, +16.30] == slot width (no 0.2 mm ledge hooks at slot ends)
SLOT_INNER_FLARE_R = 0.0      # v3.6: NO body-side flare (it left sliver hooks next to the ramp cut)
BASE_RAMP_DX = 2.60           # 45-deg bed-legal ramp -> R=1.60 mm tangent roll to Z=3.26 mm
BASE_RAMP_DZ = 2.60

# Bay 1 (-X): LP502030 (19.92 x 30.75 x 4.76 mm incl. PCM)
DIV1_X0, DIV1_X1 = 24.90, 26.10

# Bay 2 (+X): Floated XIAO ESP32-C6 + Shared-Wall SW1
C6 = component_lib.load("xiao_esp32_c6")
XIAO_CLR = float(C6["pocket_clearance_xy_mm"])   # 0.22 mm
XIAO_L = float(C6["length"])                     # 20.955 mm
XIAO_W = float(C6["width"])                      # 17.78 mm
XIAO_CX = DIV1_X1 + XIAO_CLR + 0.5 * XIAO_W      # 35.21 mm
XIAO_CY = CAV_Y0 + XIAO_CLR + 0.5 * XIAO_L       # -5.9025 mm
XIAO_PLACED = component_lib.place(
    C6, cx=XIAO_CX, cy=XIAO_CY, belly_down=True, rotation_deg=-90.0, well_floor_z=FLOOR_T
)
XIAO_BX0, XIAO_BY0, XIAO_BX1, XIAO_BY1 = XIAO_PLACED["bbox"]
XIAO_POCK_Y1 = XIAO_BY1 + XIAO_CLR               # +4.795 mm

# Tight 6.33 x 6.33 mm SW1 cradle sharing XIAO +Y wall
SW_BODY_W = 6.05
SW_CRADLE_CLR = 0.14
SW_HALF_C = 0.5 * (SW_BODY_W + 2.0 * SW_CRADLE_CLR)  # 3.165 mm
SW_CX = XIAO_CX                                  # 35.21 mm
SW_CY = XIAO_POCK_Y1 + 1.00 + SW_HALF_C          # +8.960 mm

# Oversized Rounded-Far-Corner Flex-Paddle + Bold Rounded-Square Option 2 Tactile Face
HINGE_X0 = 22.20
PADDLE_X1 = 43.10
PADDLE_Y0, PADDLE_Y1 = -0.20, +15.00
PADDLE_CORNER_R = 4.00
SLOT_GAP = 0.45               # Tight FDM PETG SOP clearance (zero bed weld, minimal sweat/shirt gap)
BTN_CX, BTN_CY = 34.10, +7.40

# v3.3 A2 Expanded Y-Paddle (+46% Y: 22.20 mm), Underside Y-Stiffener Rib & Split 2-Bridge Hinge
V33_PADDLE_Y0, V33_PADDLE_Y1 = -7.20, +15.00
V33_BTN_CY = +3.90

# INMP441 14 mm Round I2S Mic (v3.1 — cleanly separated 0.20 mm from HINGE_X0)
MIC_CUP_ID = 14.40
MIC_WALL = 1.00
MIC_CX, MIC_CY = 13.80, +7.30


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
    """Build true Polar-capsule R=6.50mm hull w/ 2.30mm boat-hull chest bevel & 1.65mm/R=2.60mm top soap-bar roll."""
    hull = _rounded_rect_prism(0.0, ENC_L, Y_MIN, Y_MAX, 0.0, h_total, CORNER_R)
    bot_edges = [e for e in hull.edges() if abs(e.bounding_box().min.Z) < 0.05 and abs(e.bounding_box().max.Z) < 0.05]
    hull = chamfer(bot_edges, length=BASE_CHEST_CHAMFER)

    top_edges = [e for e in hull.edges() if abs(e.bounding_box().min.Z - h_total) < 0.05 and abs(e.bounding_box().max.Z - h_total) < 0.05]
    hull = chamfer(top_edges, length=LID_PEBBLE_CHAMFER)

    sh_bot = [
        e for e in hull.edges()
        if abs(e.bounding_box().min.Z - BASE_CHEST_CHAMFER) < 0.08
        and abs(e.bounding_box().max.Z - BASE_CHEST_CHAMFER) < 0.08
    ]
    hull = fillet(sh_bot, radius=PEBBLE_FILLET_R)

    sh_top = [
        e for e in hull.edges()
        if abs(e.bounding_box().min.Z - (h_total - LID_PEBBLE_CHAMFER)) < 0.08
        and abs(e.bounding_box().max.Z - (h_total - LID_PEBBLE_CHAMFER)) < 0.08
    ]
    hull = fillet(sh_top, radius=LID_PEBBLE_FILLET_R)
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


def _add_rounded_strap_wings(base, h_buttress):
    """Indestructible Closed Un-Slotted Strap Loops w/ Full-Height Tapered Triangle Side Bridge Buttresses."""
    # A. Outer-only-rounded wing blanks (R=3.80 mm ONLY on outer wing tips; inner body-side edges stay deep into R=6.50 hull)
    left_wing = _outer_rounded_rect_prism(-WING_EXT, CORNER_R, Y_MIN, Y_MAX, 0.0, WING_H, WING_OUTER_R, "-X")
    right_wing = _outer_rounded_rect_prism(ENC_L - CORNER_R, ENC_L + WING_EXT, Y_MIN, Y_MAX, 0.0, WING_H, WING_OUTER_R, "+X")
    wings_solid = None
    for wg, x_inner_face in ((left_wing, CORNER_R), (right_wing, ENC_L - CORNER_R)):
        wg_bot = [
            e for e in wg.edges()
            if abs(e.bounding_box().min.Z) < 0.05
            and abs(e.bounding_box().max.Z) < 0.05
            and not (abs(e.bounding_box().min.X - x_inner_face) < 0.05 and abs(e.bounding_box().max.X - x_inner_face) < 0.05)
        ]
        wgc = chamfer(wg_bot, length=WING_CHEST_CHAMFER)
        wg_top = [
            e for e in wgc.edges()
            if abs(e.bounding_box().min.Z - WING_H) < 0.05
            and abs(e.bounding_box().max.Z - WING_H) < 0.05
            and not (abs(e.bounding_box().min.X - x_inner_face) < 0.05 and abs(e.bounding_box().max.X - x_inner_face) < 0.05)
        ]
        wgc = fillet(wg_top, radius=WING_TOP_ROUND)
        wings_solid = wgc if wings_solid is None else (wings_solid + wgc)

    # B. Full-height tapered triangle side bridge arms along |Y| in [16.30, 19.30] (h_buttress at pod wall -> 1.50 mm tip)
    arm_xz_l = [
        (-WING_EXT + 2.20, 0.0),
        (-WING_EXT + 2.20, WING_H),
        (0.0, h_buttress),
        (+CORNER_R, h_buttress),
        (+CORNER_R, 0.0),
    ]
    arm_xz_r = [(ENC_L - x, z) for (x, z) in reversed(arm_xz_l)]
    fp_l = _outer_rounded_rect_prism(-WING_EXT, CORNER_R, Y_MIN, Y_MAX, -1.0, h_buttress + 1.0, WING_OUTER_R, "-X")
    fp_r = _outer_rounded_rect_prism(ENC_L - CORNER_R, ENC_L + WING_EXT, Y_MIN, Y_MAX, -1.0, h_buttress + 1.0, WING_OUTER_R, "+X")
    for arm_pts, fp in ((arm_xz_l, fp_l), (arm_xz_r, fp_r)):
        for y0_a, y1_a in ((Y_MIN, -0.5 * SLOT_LEN_Y), (+0.5 * SLOT_LEN_Y, Y_MAX)):
            arm = extrude(
                make_face(Plane.XZ * Polyline(*arm_pts, close=True)),
                amount=y1_a - y0_a,
                dir=(0, 1, 0),
            ).translate((0.0, y0_a, 0.0))
            # Clip to the R=3.80 rounded wing footprint: no square arm-tip spur sticking past the rounded outer corner
            wings_solid = wings_solid + arm.intersect(fp)

    # C. Seamless outer |Y|=19.30 bottom chamfer transition (0.70 -> 2.30 mm) & eased top triangle bevel
    for side in (-1, +1):
        x_out = -WING_EXT if side < 0 else (ENC_L + WING_EXT)
        x_tip = (-WING_EXT + 2.20) if side < 0 else (ENC_L + WING_EXT - 2.20)
        x_wall = 0.0 if side < 0 else ENC_L
        x_in = +CORNER_R if side < 0 else (ENC_L - CORNER_R)
        x_in_bot = (+CORNER_R + 0.02) if side < 0 else (ENC_L - CORNER_R - 0.02)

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
                (x_tip, WING_H, WING_TOP_ROUND),
                (x_wall, h_buttress, 1.00),
                (x_in, h_buttress, 1.00),
            ]
            for idx_s in range(len(top_stations) - 1):
                xa, za, ba = top_stations[idx_s]
                xb, zb, bb = top_stations[idx_s + 1]
                wings_solid = wings_solid - loft([_top_face(xa, za, ba), _top_face(xb, zb, bb)])

    # D. Interior cavity guard: ensure zero wing root solid enters the LiPo or XIAO compartment
    wings_solid = wings_solid - PosBox(CAV_X0, CAV_X1, CAV_Y0, CAV_Y1, FLOOR_T, 20.0)

    # E. Closed 32.60 mm slot cutouts with R=1.40 mm concave inner root flares (plastic buckle threads cleanly!)
    left_bar_x1 = -SLOT_W_X                # -6.20 mm
    right_bar_x0 = ENC_L + SLOT_W_X       # +55.00 mm
    for sx0, sx1, r_left, r_right in (
        (left_bar_x1, 0.0, 0.80, SLOT_INNER_FLARE_R),
        (ENC_L, right_bar_x0, SLOT_INNER_FLARE_R, 0.80),
    ):
        cx_s = 0.5 * (sx0 + sx1)
        sk_s = Plane.XY.offset(-0.50) * Rectangle(sx1 - sx0, SLOT_LEN_Y)
        if r_left > 0.0:
            sk_s = fillet([v for v in sk_s.vertices() if v.X < 0.0], r_left)
        if r_right > 0.0:
            sk_s = fillet([v for v in sk_s.vertices() if v.X > 0.0], r_right)
        slot_cut = extrude(sk_s, amount=h_buttress + 1.00).translate((cx_s, 0.0, 0.0))
        wings_solid = wings_solid - slot_cut

    base = base + wings_solid

    # E2. Smooth chest-side chamfer around the ENTIRE slot loop: loft of two concentric offset rounded rects
    # (corner radii grow with the offset -> one continuous 45-deg bevel, zero cusps/hooks at slot corners).
    d_ch = WING_CHEST_CHAMFER
    for sx0, sx1, r_a, r_b in (
        (left_bar_x1, 0.0, 0.80, SLOT_INNER_FLARE_R),
        (ENC_L, right_bar_x0, SLOT_INNER_FLARE_R, 0.80),
    ):
        def _slot_sec(z, off):
            w, h = (sx1 - sx0) + 2.0 * off, SLOT_LEN_Y + 2.0 * off
            sk = Plane.XY.offset(z) * Rectangle(w, h)
            if r_a > 0.0:
                sk = fillet([v for v in sk.vertices() if v.X < 0.0], r_a + off)
            if r_b > 0.0:
                sk = fillet([v for v in sk.vertices() if v.X > 0.0], r_b + off)
            return sk.translate((0.5 * (sx0 + sx1), 0.0, 0.0))
        cutter = loft([_slot_sec(-0.30, d_ch + 0.30), _slot_sec(d_ch, 0.0)], ruled=True)
        base = base - cutter

    # Arm-edge bevel continuing from the slot end, tapering to nothing where the Base ramp meets the flat pod bottom
    for x_a0, x_a1 in ((-1.0, BASE_RAMP_DX), (ENC_L + 1.0, ENC_L - BASE_RAMP_DX)):
        for ysgn in (-1.0, +1.0):
            y_in = ysgn * 0.5 * SLOT_LEN_Y

            def _arm_tri(xp, c):
                pts = (
                    [(y_in - 0.30, -0.30), (y_in + c + 0.30, -0.30), (y_in, c)]
                    if ysgn > 0
                    else [(y_in + 0.30, -0.30), (y_in - c - 0.30, -0.30), (y_in, c)]
                )
                return make_face(Plane.YZ.offset(xp) * Polyline(*pts, close=True))

            base = base - loft([_arm_tri(x_a0, d_ch), _arm_tri(x_a1, 0.05)], ruled=True)

    # Smooth 45-deg -> R=1.60 mm tangent-rolled Base underside strap ramps across SLOT_RAMP_Y (never cuts |Y|>=16.3 bridge arms)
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

    # Pure rounded-oval outer strap bar crest (1.50 x 3.20 mm: r_arc = 0.80 mm meets 0.70 mm chest bevel cleanly at Z=0.70 mm)
    r_arc = 0.80
    z_arc_base = WING_H - r_arc  # 0.70 mm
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

    assert base.is_inside((-WING_EXT + 1.60, 0.0, 0.75)), "Left (-X) wing strap bar must be closed and unbroken!"
    assert base.is_inside((ENC_L + WING_EXT - 1.60, 0.0, 0.75)), "Right (+X) wing strap bar must be closed and unbroken!"

    # G. Structural wing-to-body junction & cavity/strap clearance assertions
    for xr, xin in ((0.0, -0.25), (ENC_L, ENC_L + 0.25)):
        for sy in (-1.0, +1.0):
            assert base.is_inside((xr, sy * 17.50, 0.20)), f"Pinched wing bed root at x={xr}, y={sy * 17.50}!"
            assert base.is_inside((xr, sy * 17.50, 1.80)), f"Pinched wing mid root at x={xr}, y={sy * 17.50}!"
            assert base.is_inside((xr, sy * 17.50, h_buttress - 0.35)), f"Missing upper buttress flare at x={xr}, y={sy * 17.50}!"
            assert base.is_inside((xin, sy * 16.70, 0.80)), f"Missing slot-end arm root at x={xin}, y={sy * 16.70}!"
    for sx in (-3.00, ENC_L + 3.00):
        for sy in (-15.90, +15.90):
            assert not base.is_inside((sx, sy, 1.00)), f"32.60 mm buckle/strap slot blocked at x={sx}, y={sy}!"
    for cx in (CAV_X0 + 0.50, CAV_X1 - 0.50):
        for cy in (CAV_Y0 + 0.50, CAV_Y1 - 0.50):
            assert not base.is_inside((cx, cy, FLOOR_T + 0.50)), f"Wing buttress intruded cavity at ({cx}, {cy})!"
    return base


def _add_base_internals(base, div_top_z):
    """Add flush +Y battery wire corridor (DIV1 stops at Y=12.00), XIAO C6 w/ 0.40mm LED windows & dual drop-in wire slots, USB-C, and SW1."""
    # DIV1 stops cleanly at Y=+12.00 -> full 4.00 mm flush +Y corridor open to floor against perimeter wall
    div1 = PosBox(DIV1_X0, DIV1_X1, CAV_Y0 - 0.1, +12.00, FLOOR_T - 0.10, div_top_z)
    base = base + div1
    assert not base.is_inside((0.5 * (DIV1_X0 + DIV1_X1), +14.00, 2.50)), "Flush +Y battery wire corridor must be open!"

    # Thin 0.40 mm (2-layer) translucent PETG light windows recessed INSIDE Base floor beneath XIAO CHG1 (red) & D4 (yellow) LEDs
    chg_x, chg_y = XIAO_BX0 + 3.02, XIAO_BY1 - 16.55
    usr_x, usr_y = XIAO_BX0 + 14.70, XIAO_BY1 - 16.55
    for lx, ly in ((chg_x, chg_y), (usr_x, usr_y)):
        base = base - Cylinder(radius=1.70, height=(FLOOR_T - 0.40) + 0.10, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (lx, ly, 0.40)
        )
        assert base.is_inside((lx, ly, 0.20)), f"Chest-side Z=0 LED window floor broken at ({lx:.2f}, {ly:.2f})!"
        assert not base.is_inside((lx, ly, 0.80)), f"Recessed LED floor window missing at ({lx:.2f}, {ly:.2f})!"

    # Flush Ø1.80 mm RESET (K1) paperclip pinhole w/ 0.35 mm x 45-deg chest-side countersink through Base floor
    rst_x, rst_y = XIAO_BX0 + 2.305, XIAO_BY1 - 19.87
    rst_bore = Cylinder(radius=0.90, height=FLOOR_T + 0.20, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
        (rst_x, rst_y, -0.10)
    )
    rst_csink = loft([
        Plane.XY.offset(-0.02) * Circle(1.25),
        Plane.XY.offset(0.35) * Circle(0.90),
    ]).translate((rst_x, rst_y, 0.0))
    base = base - rst_bore - rst_csink
    assert not base.is_inside((rst_x, rst_y, 0.20)), "RST pinhole Z=0 entry must be open!"
    assert not base.is_inside((rst_x, rst_y, 0.90)), "RST pinhole interior exit must be open!"
    assert base.is_inside((rst_x, rst_y + 1.35, 0.20)), "Solid wall between RST pinhole and CHG1 LED window broken!"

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
    for sx0, sx1 in ((29.00, 31.40), (39.02, 41.42)):
        base = base - PosBox(sx0, sx1, XIAO_POCK_Y1 - 0.20, XIAO_POCK_Y1 + 1.20, FLOOR_T - 0.05, 6.20)
    assert not base.is_inside((30.20, XIAO_POCK_Y1 + 0.50, 2.50)), "Left under-C6 drop-in wire slot must be open!"
    assert not base.is_inside((40.22, XIAO_POCK_Y1 + 0.50, 2.50)), "Right under-C6 drop-in wire slot must be open!"

    assert base.is_inside((SW_CX, XIAO_POCK_Y1 + 0.50, FLOOR_T + 1.20)), "Shared C6/SW1 wall missing!"
    assert base.is_inside((SW_CX - SW_HALF_C - 0.50, SW_CY, FLOOR_T + 1.20)), "SW1 -X 3mm center bar missing!"
    assert base.is_inside((SW_CX + SW_HALF_C + 0.50, SW_CY, FLOOR_T + 1.20)), "SW1 +X 3mm center bar missing!"
    for lx_s in (-1.0, 1.0):
        for ly_s in (-1.0, 1.0):
            assert not base.is_inside((SW_CX + lx_s * (SW_HALF_C + 0.50), SW_CY + ly_s * 2.25, FLOOR_T + 1.20)), "SW1 corner leg zone must be open!"

    return base, xiao_spec


def _build_tongue_and_clr(h_shelf):
    """Concentric R=3.65/3.75mm +Y tongue & R=6.50 front-corner trimmed -X/+X tongues (thick uniform Lid corner skirt!)."""
    y_tongue_start = CAV_Y0 + 3.00  # -13.60 mm (safely past R=6.50 front corner tangent)
    tongue_outer = _rounded_rect_prism(
        CAV_X0 - TONGUE_T, CAV_X1 + TONGUE_T,
        y_tongue_start - 1.00, CAV_Y1 + TONGUE_T,
        h_shelf - 0.10, h_shelf + TONGUE_H, 3.65,
    )
    tongue_inner = PosBox(CAV_X0, CAV_X1, CAV_Y0 - 0.50, CAV_Y1, h_shelf - 0.20, h_shelf + TONGUE_H + 0.20)
    tongue = (tongue_outer - tongue_inner) - PosBox(
        -10.0, ENC_L + 10.0, Y_MIN - 5.0, y_tongue_start, h_shelf - 0.50, h_shelf + TONGUE_H + 0.50
    )

    clr_outer = _rounded_rect_prism(
        CAV_X0 - TONGUE_T - RADIAL_CLR, CAV_X1 + TONGUE_T + RADIAL_CLR,
        y_tongue_start - 1.10, CAV_Y1 + TONGUE_T + RADIAL_CLR,
        h_shelf - 0.10, h_shelf + TONGUE_H + 0.15, 3.75,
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


def _add_paddle_and_nub_v33(lid_mated, lid_ceil_z, h_total):
    """v3.3 A2: +46% Y flex-paddle (22.20 mm), split 2-bridge living hinge, 4 grip grooves & underside Y-stiffener rib."""
    pad_outer = _rounded_rect_prism(
        HINGE_X0 - 4.0, PADDLE_X1 + SLOT_GAP, V33_PADDLE_Y0 - SLOT_GAP, V33_PADDLE_Y1 + SLOT_GAP,
        lid_ceil_z - 0.25, h_total + 0.35, PADDLE_CORNER_R + SLOT_GAP,
    )
    pad_inner = _rounded_rect_prism(
        HINGE_X0 - 4.0, PADDLE_X1, V33_PADDLE_Y0, V33_PADDLE_Y1,
        lid_ceil_z - 0.35, h_total + 0.45, PADDLE_CORNER_R,
    )
    u_slot = (pad_outer - pad_inner).intersect(
        PosBox(HINGE_X0, PADDLE_X1 + SLOT_GAP + 1.0, V33_PADDLE_Y0 - SLOT_GAP - 1.0, V33_PADDLE_Y1 + SLOT_GAP + 1.0, lid_ceil_z - 0.30, h_total + 0.40)
    )
    hinge_relief = PosBox(HINGE_X0 - 0.20, HINGE_X0 + 3.40, V33_PADDLE_Y0, V33_PADDLE_Y1, lid_ceil_z - 0.10, lid_ceil_z + 0.65)
    hinge_split = extrude(
        Plane.XY.offset(lid_ceil_z - 0.25) * SlotOverall(3.40, 1.00),
        amount=(h_total - lid_ceil_z) + 0.65,
    ).translate((HINGE_X0 + 1.60, V33_BTN_CY, 0.0))

    # Expanded Option 2 Tactile Perimeter (16.40 x 18.40 mm, R=3.60, 1.20 mm moat x 0.50 mm deep -> W_eff <= 1.25)
    moat_out = _rounded_rect_prism(BTN_CX - 8.20, BTN_CX + 8.20, V33_BTN_CY - 9.20, V33_BTN_CY + 9.20, h_total - 0.50, h_total + 0.25, 3.60)
    moat_in = _rounded_rect_prism(BTN_CX - 7.00, BTN_CX + 7.00, V33_BTN_CY - 8.00, V33_BTN_CY + 8.00, h_total - 0.55, h_total + 0.35, 2.40)
    tactile_moat = moat_out - moat_in

    # 4 Bold Horizontal Finger-Grip Grooves spanning expanded paddle (1.40 mm wide -> 1.20 mm ribs)
    grip_cuts = None
    for dy in (-3.90, -1.30, +1.30, +3.90):
        g = extrude(Plane.XY.offset(h_total - 0.50) * SlotOverall(9.20, 1.40), amount=0.75).translate((BTN_CX, V33_BTN_CY + dy, 0.0))
        grip_cuts = g if grip_cuts is None else (grip_cuts + g)

    # Under-paddle resistor pocket clear of grip grooves (Y in [-6.70, -1.20], X in [36.70, 40.90], +0.45 mm headroom)
    res_pocket = _rounded_rect_prism(36.70, 40.90, -6.70, -1.20, lid_ceil_z - 0.15, lid_ceil_z + 0.45, 0.80)

    lid_mated = lid_mated - u_slot - hinge_relief - hinge_split - tactile_moat - grip_cuts - res_pocket

    plunger_bot_z = 6.56  # 0.25 mm clean rest gap above 6.31 mm SW1 stem
    nub = Cylinder(radius=2.10, height=(lid_ceil_z - plunger_bot_z) + 0.20, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
        (SW_CX, SW_CY, plunger_bot_z)
    )
    # Underside Y-stiffener rib along X=SW_CX (between pin rails, 1.60 mm above XIAO PCB top) -> crisp lower-third click
    y_rib = PosBox(SW_CX - 1.20, SW_CX + 1.20, -5.40, SW_CY, 7.70, lid_ceil_z + 0.15)
    return lid_mated + nub + y_rib


def _add_paddle_and_nub_v34(lid_mated, lid_ceil_z, h_total):
    """v3.4 A2: Rigid 3.25 mm full-paddle underside box-slab, 0.80 mm un-split hinge & +0.20 mm taller plunger stalk (6.36 mm)."""
    pad_outer = _rounded_rect_prism(
        HINGE_X0 - 4.0, PADDLE_X1 + SLOT_GAP, V33_PADDLE_Y0 - SLOT_GAP, V33_PADDLE_Y1 + SLOT_GAP,
        lid_ceil_z - 0.25, h_total + 0.35, PADDLE_CORNER_R + SLOT_GAP,
    )
    pad_inner = _rounded_rect_prism(
        HINGE_X0 - 4.0, PADDLE_X1, V33_PADDLE_Y0, V33_PADDLE_Y1,
        lid_ceil_z - 0.35, h_total + 0.45, PADDLE_CORNER_R,
    )
    u_slot = (pad_outer - pad_inner).intersect(
        PosBox(HINGE_X0, PADDLE_X1 + SLOT_GAP + 1.0, V33_PADDLE_Y0 - SLOT_GAP - 1.0, V33_PADDLE_Y1 + SLOT_GAP + 1.0, lid_ceil_z - 0.30, h_total + 0.40)
    )
    # Un-split 0.80 mm (4-layer) living hinge (Z=9.90..10.70) cuts hinge spring resistance >2x while restoring torsional rigidity
    hinge_relief = PosBox(HINGE_X0 - 0.20, HINGE_X0 + 3.20, V33_PADDLE_Y0, V33_PADDLE_Y1, lid_ceil_z - 0.10, lid_ceil_z + 0.95)

    # Expanded Option 2 Tactile Perimeter (16.40 x 18.40 mm, R=3.60, 1.20 mm moat x 0.40 mm deep)
    moat_out = _rounded_rect_prism(BTN_CX - 8.20, BTN_CX + 8.20, V33_BTN_CY - 9.20, V33_BTN_CY + 9.20, h_total - 0.40, h_total + 0.25, 3.60)
    moat_in = _rounded_rect_prism(BTN_CX - 7.00, BTN_CX + 7.00, V33_BTN_CY - 8.00, V33_BTN_CY + 8.00, h_total - 0.45, h_total + 0.35, 2.40)
    tactile_moat = moat_out - moat_in

    # 4 Bold Horizontal Finger-Grip Grooves (0.40 mm deep -> 2.85 mm solid slab backing)
    grip_cuts = None
    for dy in (-3.90, -1.30, +1.30, +3.90):
        g = extrude(Plane.XY.offset(h_total - 0.40) * SlotOverall(9.20, 1.40), amount=0.65).translate((BTN_CX, V33_BTN_CY + dy, 0.0))
        grip_cuts = g if grip_cuts is None else (grip_cuts + g)

    lid_mated = lid_mated - u_slot - hinge_relief - tactile_moat - grip_cuts

    # Full-paddle rigid box-slab (3.25 mm total thickness, concentric 0.50 mm inside U-slot) w/ -X D3/D4 wire step (Z=8.15)
    slab = _rounded_rect_prism(25.80, 42.60, -6.70, +14.50, 7.45, lid_ceil_z + 0.15, 3.50)
    wire_relief = PosBox(25.60, 29.40, -6.90, +3.80, 7.35, 8.15)
    slab = slab - wire_relief

    plunger_bot_z = 6.36  # +0.20 mm taller stalk -> 0.05 mm nominal kiss-gap above 6.31 mm SW1 stem (zero pre-travel)
    nub = Cylinder(radius=2.10, height=(lid_ceil_z - plunger_bot_z) + 0.20, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
        (SW_CX, SW_CY, plunger_bot_z)
    )
    return lid_mated + slab + nub


def _add_paddle_and_nub_v35f(lid_mated, lid_ceil_z, h_total):
    """v3.5F A2: Fat-button alternate — 100% flat skinny underside over -X wire zone (X<34.01), thick 3.00 mm outer half (X>=34.01), 0.85 mm un-split hinge & normal 6.56 mm stalk."""
    pad_outer = _rounded_rect_prism(
        HINGE_X0 - 4.0, PADDLE_X1 + SLOT_GAP, V33_PADDLE_Y0 - SLOT_GAP, V33_PADDLE_Y1 + SLOT_GAP,
        lid_ceil_z - 0.25, h_total + 0.35, PADDLE_CORNER_R + SLOT_GAP,
    )
    pad_inner = _rounded_rect_prism(
        HINGE_X0 - 4.0, PADDLE_X1, V33_PADDLE_Y0, V33_PADDLE_Y1,
        lid_ceil_z - 0.35, h_total + 0.45, PADDLE_CORNER_R,
    )
    u_slot = (pad_outer - pad_inner).intersect(
        PosBox(HINGE_X0, PADDLE_X1 + SLOT_GAP + 1.0, V33_PADDLE_Y0 - SLOT_GAP - 1.0, V33_PADDLE_Y1 + SLOT_GAP + 1.0, lid_ceil_z - 0.30, h_total + 0.40)
    )
    hinge_relief = PosBox(HINGE_X0 - 0.20, HINGE_X0 + 3.20, V33_PADDLE_Y0, V33_PADDLE_Y1, lid_ceil_z - 0.10, lid_ceil_z + 0.90)

    # Expanded Option 2 Tactile Perimeter (16.40 x 18.40 mm, R=3.60, 1.20 mm moat x 0.40 mm deep)
    moat_out = _rounded_rect_prism(BTN_CX - 8.20, BTN_CX + 8.20, V33_BTN_CY - 9.20, V33_BTN_CY + 9.20, h_total - 0.40, h_total + 0.25, 3.60)
    moat_in = _rounded_rect_prism(BTN_CX - 7.00, BTN_CX + 7.00, V33_BTN_CY - 8.00, V33_BTN_CY + 8.00, h_total - 0.45, h_total + 0.35, 2.40)
    tactile_moat = moat_out - moat_in

    grip_cuts = None
    for dy in (-3.90, -1.30, +1.30, +3.90):
        g = extrude(Plane.XY.offset(h_total - 0.40) * SlotOverall(9.20, 1.40), amount=0.65).translate((BTN_CX, V33_BTN_CY + dy, 0.0))
        grip_cuts = g if grip_cuts is None else (grip_cuts + g)

    lid_mated = lid_mated - u_slot - hinge_relief - tactile_moat - grip_cuts

    # Keep X < SW_CX - 1.20 (34.01 mm) 100% flat (Z=8.95) for fat silicone wires; stiffen outer half (34.01..42.60) to 3.00 mm
    outer_slab = _rounded_rect_prism(32.00, 42.60, -6.70, +14.50, 7.70, lid_ceil_z + 0.15, 3.50).intersect(
        PosBox(SW_CX - 1.20, 42.70, -6.80, +14.60, 7.65, lid_ceil_z + 0.20)
    )
    plunger_bot_z = 6.56  # Normal v3.2 0.25 mm rest gap above 6.31 mm SW1 stem
    nub = Cylinder(radius=2.10, height=(lid_ceil_z - plunger_bot_z) + 0.20, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
        (SW_CX, SW_CY, plunger_bot_z)
    )
    return lid_mated + outer_slab + nub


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


def _add_mic_cup(lid_mated, lid_ceil_z, h_total, mode, side_y=+1, hull_clip=None):
    """Add INMP441 Ø14.40 mm cup, seal ring, wire slot & either 45-deg corner tunnel or 45-deg countersunk flat hole."""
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

    seal_z0 = (lid_ceil_z - 0.75) if mode == "corner" else (lid_ceil_z - 0.35)
    seal_ring = (
        Cylinder(radius=3.00, height=(lid_ceil_z + 0.15) - seal_z0, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((MIC_CX, mic_cy, seal_z0))
        - Cylinder(radius=1.50, height=(lid_ceil_z + 0.30) - seal_z0 + 0.15, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((MIC_CX, mic_cy, seal_z0 - 0.15))
    )
    lid_mated = lid_mated + cup + seal_ring

    if mode == "corner":
        dx = 1.90 - MIC_CX
        dy = float(side_y) * 17.40 - mic_cy
        dist = math.hypot(dx, dy)
        ux, uy = dx / dist, dy / dist
        angle_deg = math.degrees(math.atan2(dy, dx))
        port_plenum = Cylinder(
            radius=1.50,
            height=(lid_ceil_z + 1.05) - (seal_z0 - 0.30),
            align=(Align.CENTER, Align.CENTER, Align.MIN),
        ).translate((MIC_CX, mic_cy, seal_z0 - 0.30))
        # Oriented right-side-up for Z=0 upside-down Lid printing (Z_p = h_total - Z_m):
        # Wide 3.20 mm flat floor prints first at Z_p=0.65 (Z_m=10.05), then exact 45-deg arch converges to 1.00 mm crest at Z_p=2.10 (Z_m=8.60) -> W_eff < 0.95 mm, zero supports/bridging!
        gable_pts = [
            (-0.50, lid_ceil_z - 0.35),  # Z_m = 8.60 (Z_p = 2.10, 1.00 mm crest, 0.40 mm solid floor above seal_z0=8.20)
            (+0.50, lid_ceil_z - 0.35),  # Z_m = 8.60
            (+1.60, lid_ceil_z + 0.75),  # Z_m = 9.70 (exact 45-deg self-supporting arch: dy=1.10, dz=1.10)
            (+1.60, lid_ceil_z + 1.10),  # Z_m = 10.05 (0.35 mm vertical side wall; 0.65 mm solid roof above)
            (-1.60, lid_ceil_z + 1.10),  # Z_m = 10.05 (Z_p = 0.65, upward-facing print floor = zero overhang)
            (-1.60, lid_ceil_z + 0.75),  # Z_m = 9.70
        ]
        duct = extrude(
            make_face(Plane.YZ * Polyline(*gable_pts, close=True)),
            amount=19.00,
            dir=(1, 0, 0),
        ).rotate(Axis.Z, angle_deg).translate((MIC_CX, mic_cy, 0.0))

        rib = PosBox(0.0, 16.80, -2.30, +2.30, seal_z0, lid_ceil_z + 0.20).rotate(Axis.Z, angle_deg).translate((MIC_CX, mic_cy, 0.0))
        if hull_clip is not None:
            rib = rib.intersect(hull_clip)
        else:
            rib = rib.intersect(PosBox(CAV_X0 + 0.15, CAV_X1 - 0.15, CAV_Y0 + 0.15, CAV_Y1 - 0.15, seal_z0 - 0.10, lid_ceil_z + 0.25))
        lid_mated = (lid_mated + rib) - port_plenum - duct

        # BRep assertions guaranteeing unobstructed 360-deg mic port, flush ceiling, and continuous open corner tunnel
        for ox, oy in ((0.0, 0.0), (1.0, 0.0), (-1.0, 0.0), (0.0, 1.0), (0.0, -1.0)):
            for z in (seal_z0 - 0.05, seal_z0 + 0.25, lid_ceil_z + 0.25):
                assert not lid_mated.is_inside((MIC_CX + ox, mic_cy + oy, z)), (
                    f"Corner lid (side_y={side_y}) mic port blocked at ({MIC_CX + ox:.2f}, {mic_cy + oy:.2f}, {z:.2f})!"
                )
        for s in (0.0, 2.0, 4.0, 6.0):
            assert not lid_mated.is_inside((MIC_CX + ux * s, mic_cy + uy * s, seal_z0 - 0.15)), (
                f"Corner lid (side_y={side_y}) rib protrudes below seal_z0 at s={s:.1f}!"
            )
        for si in range(0, 34):
            s = si * 0.5
            for z in (lid_ceil_z + 0.25, lid_ceil_z + 0.65):
                assert not lid_mated.is_inside((MIC_CX + ux * s, mic_cy + uy * s, z)), (
                    f"Corner lid (side_y={side_y}) tunnel blocked at s={s:.1f}, z={z:.2f}!"
                )
        for s in (2.5, 5.0, 8.0, 11.0, 13.0):
            assert lid_mated.is_inside((MIC_CX + ux * s, mic_cy + uy * s, seal_z0 + 0.20)), (
                f"Corner lid (side_y={side_y}) tunnel floor leak at s={s:.1f}!"
            )
        for s in (0.0, 4.0, 8.0, 11.5):
            assert lid_mated.is_inside((MIC_CX + ux * s, mic_cy + uy * s, h_total - 0.30)), (
                f"Corner lid (side_y={side_y}) roof missing at s={s:.1f}!"
            )
    else:
        bore = Cylinder(radius=1.40, height=h_total - seal_z0 + 0.40, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((MIC_CX, mic_cy, seal_z0 - 0.10))
        csink = loft([
            Plane.XY.offset(h_total + 0.02) * Circle(2.10),
            Plane.XY.offset(h_total - 0.70) * Circle(1.40),
        ]).translate((MIC_CX, mic_cy, 0.0))
        lid_mated = lid_mated - bore - csink

    return lid_mated


def _add_mic_cup_v33(lid_mated, lid_ceil_z, h_total, hull_clip=None, clr_outer=None):
    """v3.3 A2 (-Y mic): Shortened 1.45 mm cup skirt (cup_z0=7.50), open +X/+Y wire exit, clr_outer rib relief & full 3.43 mm^2 45-deg tunnel."""
    side_y = -1
    mic_cy = -abs(MIC_CY)
    r_in = 0.5 * MIC_CUP_ID
    r_out = r_in + MIC_WALL
    cup_z0 = lid_ceil_z - 1.45  # 7.50 mm (+0.95 mm shorter -> 1.54 mm clear above 5.96 mm LiPo)
    cup = (
        Cylinder(radius=r_out, height=(lid_ceil_z - cup_z0) + 0.20, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((MIC_CX, mic_cy, cup_z0))
        - Cylinder(radius=r_in, height=(lid_ceil_z - cup_z0) + 0.40, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((MIC_CX, mic_cy, cup_z0 - 0.20))
    )
    cup = cup.intersect(PosBox(CAV_X0 + 0.15, CAV_X1 - 0.15, CAV_Y0 + 0.15, CAV_Y1 - 0.15, cup_z0 - 0.5, lid_ceil_z + 0.5))
    # Open the +X/+Y quadrant facing DIV1 & the +Y corridor so mic leads exit with zero wall pinch
    cup = cup - PosBox(MIC_CX + 1.50, MIC_CX + r_out + 1.00, mic_cy - 1.50, mic_cy + r_out + 1.00, cup_z0 - 0.30, lid_ceil_z - 0.10)

    seal_z0 = lid_ceil_z - 0.75  # 8.20 mm untouched acoustic seal ring
    seal_ring = (
        Cylinder(radius=3.00, height=(lid_ceil_z + 0.15) - seal_z0, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((MIC_CX, mic_cy, seal_z0))
        - Cylinder(radius=1.50, height=(lid_ceil_z + 0.30) - seal_z0 + 0.15, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((MIC_CX, mic_cy, seal_z0 - 0.15))
    )
    lid_mated = lid_mated + cup + seal_ring

    dx = 1.90 - MIC_CX
    dy = float(side_y) * 17.40 - mic_cy
    dist = math.hypot(dx, dy)
    ux, uy = dx / dist, dy / dist
    angle_deg = math.degrees(math.atan2(dy, dx))
    port_plenum = Cylinder(
        radius=1.50,
        height=(lid_ceil_z + 1.05) - (seal_z0 - 0.30),
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).translate((MIC_CX, mic_cy, seal_z0 - 0.30))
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
        amount=19.00,
        dir=(1, 0, 0),
    ).rotate(Axis.Z, angle_deg).translate((MIC_CX, mic_cy, 0.0))

    rib = PosBox(0.0, 16.80, -2.30, +2.30, seal_z0, lid_ceil_z + 0.20).rotate(Axis.Z, angle_deg).translate((MIC_CX, mic_cy, 0.0))
    if hull_clip is not None:
        rib = rib.intersect(hull_clip)
    else:
        rib = rib.intersect(PosBox(CAV_X0 + 0.15, CAV_X1 - 0.15, CAV_Y0 + 0.15, CAV_Y1 - 0.15, seal_z0 - 0.10, lid_ceil_z + 0.25))
    lid_mated = lid_mated + rib
    if clr_outer is not None:
        lid_mated = lid_mated - clr_outer  # Drop-in clearance for BOTH Saturday 1-notch & Sunday 2-notch Bases
    lid_mated = lid_mated - port_plenum - duct

    for ox, oy in ((0.0, 0.0), (1.0, 0.0), (-1.0, 0.0), (0.0, 1.0), (0.0, -1.0)):
        for z in (seal_z0 - 0.05, seal_z0 + 0.25, lid_ceil_z + 0.25):
            assert not lid_mated.is_inside((MIC_CX + ox, mic_cy + oy, z)), (
                f"v3.3 A2 mic port blocked at ({MIC_CX + ox:.2f}, {mic_cy + oy:.2f}, {z:.2f})!"
            )
    for si in range(0, 34):
        s = si * 0.5
        for z in (lid_ceil_z + 0.25, lid_ceil_z + 0.65):
            assert not lid_mated.is_inside((MIC_CX + ux * s, mic_cy + uy * s, z)), (
                f"v3.3 A2 tunnel blocked at s={s:.1f}, z={z:.2f}!"
            )
    for s in (2.5, 5.0, 8.0, 10.0):
        assert lid_mated.is_inside((MIC_CX + ux * s, mic_cy + uy * s, seal_z0 + 0.20)), (
            f"v3.3 A2 tunnel floor leak at s={s:.1f}!"
        )
    for s in (0.0, 4.0, 8.0, 11.5):
        assert lid_mated.is_inside((MIC_CX + ux * s, mic_cy + uy * s, h_total - 0.30)), (
            f"v3.3 A2 roof missing at s={s:.1f}!"
        )
    return lid_mated


def build_v301_pebble():
    """Ultra-Slim Polar Soap-Bar v3.0.1 (48.8 x 38.6 x 8.90 mm, No-Mic)."""
    h_shelf, h_usb_wall = 3.80, 5.60
    lid_ceil_z = h_shelf + TONGUE_H + 0.15  # 7.15
    h_total = lid_ceil_z + ROOF_T           # 8.90

    hull = _build_pebble_hull(h_total)
    hull = hull - PosBox(CAV_X0, CAV_X1, CAV_Y0, CAV_Y1, FLOOR_T, lid_ceil_z)

    deb1 = extrude(Plane.XY.offset(h_total - 0.40) * Text("ARMORY", font_size=5.6, font_style=FontStyle.BOLD, align=(Align.CENTER, Align.CENTER)), amount=0.60).translate((24.4, -6.0, 0.0))
    deb2 = extrude(Plane.XY.offset(h_total - 0.40) * Text("v3.2", font_size=5.0, font_style=FontStyle.BOLD, align=(Align.CENTER, Align.CENTER)), amount=0.60).translate((24.4, -12.4, 0.0))
    hull = hull - deb1 - deb2

    split_upper = PosBox(-10.0, ENC_L + 10.0, CAV_Y0, 30.0, h_shelf, h_total + 5.0) + PosBox(-10.0, ENC_L + 10.0, -30.0, CAV_Y0, h_usb_wall, h_total + 5.0)
    split_lower = PosBox(-10.0, ENC_L + 10.0, CAV_Y0, 30.0, -5.0, h_shelf) + PosBox(-10.0, ENC_L + 10.0, -30.0, CAV_Y0, -5.0, h_usb_wall)
    base_raw = hull - split_upper
    lid_raw = hull - split_lower

    tongue, clr_outer, snaps_spec = _build_tongue_and_clr(h_shelf)
    base = _add_rounded_strap_wings(base_raw + tongue, h_buttress=3.45)
    base, xiao_spec = _add_base_internals(base, div_top_z=5.80)

    lid_mated = _add_paddle_and_nub(lid_raw - clr_outer, lid_ceil_z, h_total)
    lid_print = lid_mated.rotate(Axis.Y, 180.0).translate((ENC_L, 0.0, h_total))
    return base, lid_mated, lid_print, snaps_spec, xiao_spec, h_total


def build_v31_pebble():
    """Polar Soap-Bar v3.1 (+Mic Shared Base + 4 Swappable Lids: Same/Opp x 45-deg Corner Tunnel / Flat Countersink)."""
    h_shelf = 5.60
    lid_ceil_z = h_shelf + TONGUE_H + 0.15  # 8.95
    h_total = lid_ceil_z + ROOF_T           # 10.70

    hull_solid = _build_pebble_hull(h_total)
    hull = hull_solid - PosBox(CAV_X0, CAV_X1, CAV_Y0, CAV_Y1, FLOOR_T, lid_ceil_z)

    base_raw = hull - PosBox(-10.0, ENC_L + 10.0, -30.0, 30.0, h_shelf, h_total + 5.0)
    lid_raw = hull - PosBox(-10.0, ENC_L + 10.0, -30.0, 30.0, -5.0, h_shelf)

    tongue, clr_outer, snaps_spec = _build_tongue_and_clr(h_shelf)
    # Simulated Saturday 1-notch Base (A1 +Y corner notch ONLY) for drop-in fit validation of v3.3 A2
    ang_sat = math.degrees(math.atan2(17.40 - abs(MIC_CY), 1.90 - MIC_CX))
    notch_sat = (
        PosBox(8.00, 19.50, -2.80, +2.80, lid_ceil_z - 1.35, h_shelf + TONGUE_H + 0.40)
        .rotate(Axis.Z, ang_sat)
        .translate((MIC_CX, abs(MIC_CY), 0.0))
    )
    base_sat, _ = _add_base_internals(
        _add_rounded_strap_wings(base_raw + (tongue - notch_sat), h_buttress=5.20), div_top_z=6.20
    )

    # Symmetric 45-deg -X/+Y (A1) & -X/-Y (A2) corner tongue notches (compatible with all 4 Lids, >6.5 mm clear of -X snap tab)
    for sy in (+1, -1):
        ang_sy = math.degrees(math.atan2(sy * 17.40 - sy * abs(MIC_CY), 1.90 - MIC_CX))
        corner_notch = (
            PosBox(8.00, 19.50, -2.80, +2.80, lid_ceil_z - 1.35, h_shelf + TONGUE_H + 0.40)
            .rotate(Axis.Z, ang_sy)
            .translate((MIC_CX, sy * abs(MIC_CY), 0.0))
        )
        tongue = tongue - corner_notch

    base = _add_rounded_strap_wings(base_raw + tongue, h_buttress=5.20)
    base, xiao_spec = _add_base_internals(base, div_top_z=6.20)

    lid_base = lid_raw - clr_outer

    def _finish_v31_lid(rev_tag, mode, side_y):
        if side_y > 0:
            tx, y1, y2, s1, s2 = 15.4, -6.2, -12.6, 5.4, 5.0
        else:
            tx, y1, y2, s1, s2 = 12.2, +10.8, +5.2, 4.2, 4.0
        d1 = extrude(Plane.XY.offset(h_total - 0.40) * Text("ARMORY", font_size=s1, font_style=FontStyle.BOLD, align=(Align.CENTER, Align.CENTER)), amount=0.60).translate((tx, y1, 0.0))
        d2 = extrude(Plane.XY.offset(h_total - 0.40) * Text(rev_tag, font_size=s2, font_style=FontStyle.BOLD, align=(Align.CENTER, Align.CENTER)), amount=0.60).translate((tx, y2, 0.0))
        lm = _add_paddle_and_nub(lid_base - d1 - d2, lid_ceil_z, h_total)
        lm = _add_mic_cup(lm, lid_ceil_z, h_total, mode, side_y=side_y, hull_clip=hull_solid)
        lp = lm.rotate(Axis.Y, 180.0).translate((ENC_L, 0.0, h_total))
        return lm, lp

    def _finish_v33_a2_lid():
        tx, y1, y2, s1, s2 = 12.2, +10.8, +5.2, 4.2, 4.0
        d1 = extrude(Plane.XY.offset(h_total - 0.40) * Text("ARMORY", font_size=s1, font_style=FontStyle.BOLD, align=(Align.CENTER, Align.CENTER)), amount=0.60).translate((tx, y1, 0.0))
        d2 = extrude(Plane.XY.offset(h_total - 0.40) * Text("v3.3 A2", font_size=s2, font_style=FontStyle.BOLD, align=(Align.CENTER, Align.CENTER)), amount=0.60).translate((tx, y2, 0.0))
        # +0.75 mm C6 + 1/4W blue resistors + DIV1 crossover ceiling pocket (8.95 -> 9.70 mm, 1.00 mm = 5 layers PETG solid roof)
        c6_pocket = _rounded_rect_prism(22.00, 42.60, -15.00, -8.40, lid_ceil_z - 0.15, lid_ceil_z + 0.75, 2.00)
        lm = _add_paddle_and_nub_v33(lid_base - d1 - d2 - c6_pocket, lid_ceil_z, h_total)
        # Perimeter-only tongue groove (never hollowing interior cavity under tunnel floor)
        clr_groove = clr_outer - PosBox(CAV_X0 + 0.05, CAV_X1 - 0.05, CAV_Y0 - 0.50, CAV_Y1 - 0.05, h_shelf - 0.20, h_shelf + TONGUE_H + 0.30)
        lm = _add_mic_cup_v33(lm, lid_ceil_z, h_total, hull_clip=hull_solid, clr_outer=clr_groove)
        for px in (24.0, 32.0, 40.5):
            for py in (-14.0, -9.4):
                assert not lm.is_inside((px, py, lid_ceil_z + 0.70)), f"v3.3 C6 pocket shallow at ({px},{py})!"
                for pz in (lid_ceil_z + 0.80, h_total - 0.10):
                    assert lm.is_inside((px, py, pz)), f"v3.3 C6 pocket roof thin at ({px},{py},{pz})!"
        for px in (37.5, 40.0):
            for py in (-5.8, -2.0):
                assert not lm.is_inside((px, py, lid_ceil_z + 0.40)), f"v3.3 resistor pocket shallow at ({px},{py})!"
                assert lm.is_inside((px, py, h_total - 0.55)), f"v3.3 resistor pocket roof thin at ({px},{py})!"
        lp = lm.rotate(Axis.Y, 180.0).translate((ENC_L, 0.0, h_total))
        return lm, lp

    def _finish_v34_a2_lid():
        tx, y1, y2, s1, s2 = 12.2, +10.8, +5.2, 4.2, 4.0
        d1 = extrude(Plane.XY.offset(h_total - 0.40) * Text("ARMORY", font_size=s1, font_style=FontStyle.BOLD, align=(Align.CENTER, Align.CENTER)), amount=0.60).translate((tx, y1, 0.0))
        d2 = extrude(Plane.XY.offset(h_total - 0.40) * Text("v3.4 A2", font_size=s2, font_style=FontStyle.BOLD, align=(Align.CENTER, Align.CENTER)), amount=0.60).translate((tx, y2, 0.0))
        c6_pocket = _rounded_rect_prism(22.00, 42.60, -15.00, -8.40, lid_ceil_z - 0.15, lid_ceil_z + 0.75, 2.00)
        lm = _add_paddle_and_nub_v34(lid_base - d1 - d2 - c6_pocket, lid_ceil_z, h_total)
        clr_groove = clr_outer - PosBox(CAV_X0 + 0.05, CAV_X1 - 0.05, CAV_Y0 - 0.50, CAV_Y1 - 0.05, h_shelf - 0.20, h_shelf + TONGUE_H + 0.30)
        lm = _add_mic_cup_v33(lm, lid_ceil_z, h_total, hull_clip=hull_solid, clr_outer=clr_groove)
        for px in (24.0, 32.0, 40.5):
            for py in (-14.0, -9.4):
                assert not lm.is_inside((px, py, lid_ceil_z + 0.70)), f"v3.4 C6 pocket shallow at ({px},{py})!"
                for pz in (lid_ceil_z + 0.80, h_total - 0.10):
                    assert lm.is_inside((px, py, pz)), f"v3.4 C6 pocket roof thin at ({px},{py},{pz})!"
        assert lm.is_inside((SW_CX, SW_CY, 6.40)), "v3.4 plunger stalk tip missing at Z=6.40!"
        assert not lm.is_inside((SW_CX, SW_CY, 6.32)), "v3.4 plunger stalk extends too low below Z=6.36!"
        for sx, sy in ((31.0, -5.5), (41.0, -5.5), (41.0, +13.0), (27.5, +13.0)):
            assert lm.is_inside((sx, sy, 7.60)), f"v3.4 rigid slab missing at ({sx},{sy})!"
        assert not lm.is_inside((27.5, -2.0, 7.80)), "v3.4 -X D3/D4 wire step blocked at Z=7.80!"
        assert lm.is_inside((27.5, -2.0, 8.30)), "v3.4 -X D3/D4 wire step slab thin at Z=8.30!"
        assert not lm.is_inside((23.8, +3.9, 9.80)), "v3.4 0.80 mm living hinge not relieved at Z=9.80!"
        assert lm.is_inside((23.8, +3.9, 10.10)), "v3.4 0.80 mm living hinge perforated at Z=10.10!"
        assert not lm.is_inside((43.30, +3.9, 9.50)), "v3.4 +X U-slot bridged!"
        assert not lm.is_inside((35.21, -7.40, 9.50)), "v3.4 -Y U-slot bridged!"
        lp = lm.rotate(Axis.Y, 180.0).translate((ENC_L, 0.0, h_total))
        return lm, lp

    def _finish_v35_a2_lid():
        tx, y1, y2, s1, s2 = 12.2, +10.8, +5.2, 4.2, 4.0
        d1 = extrude(Plane.XY.offset(h_total - 0.40) * Text("ARMORY", font_size=s1, font_style=FontStyle.BOLD, align=(Align.CENTER, Align.CENTER)), amount=0.60).translate((tx, y1, 0.0))
        d2 = extrude(Plane.XY.offset(h_total - 0.40) * Text("v3.5 A2", font_size=s2, font_style=FontStyle.BOLD, align=(Align.CENTER, Align.CENTER)), amount=0.60).translate((tx, y2, 0.0))
        # Normal 15.20 mm paddle stops at Y=-0.20 (U-slot at -0.65 mm), unlocking a full-XIAO +0.75 mm ceiling pocket
        c6_pocket = _rounded_rect_prism(22.40, 42.60, -15.00, -1.60, lid_ceil_z - 0.15, lid_ceil_z + 0.75, 2.00)
        lm = _add_paddle_and_nub(lid_base - d1 - d2 - c6_pocket, lid_ceil_z, h_total)
        clr_groove = clr_outer - PosBox(CAV_X0 + 0.05, CAV_X1 - 0.05, CAV_Y0 - 0.50, CAV_Y1 - 0.05, h_shelf - 0.20, h_shelf + TONGUE_H + 0.30)
        lm = _add_mic_cup_v33(lm, lid_ceil_z, h_total, hull_clip=hull_solid, clr_outer=clr_groove)
        for px in (24.5, 32.0, 40.5):
            for py in (-14.0, -8.0, -2.6):
                assert not lm.is_inside((px, py, lid_ceil_z + 0.70)), f"v3.5 C6 pocket shallow at ({px},{py})!"
                for pz in (lid_ceil_z + 0.80, h_total - 0.10):
                    assert lm.is_inside((px, py, pz)), f"v3.5 C6 pocket roof thin at ({px},{py},{pz})!"
        assert lm.is_inside((SW_CX, SW_CY, 6.60)), "v3.5 normal plunger stalk tip missing at Z=6.60!"
        assert not lm.is_inside((SW_CX, SW_CY, 6.52)), "v3.5 normal plunger stalk extends below Z=6.56!"
        assert not lm.is_inside((43.30, +7.4, 9.50)), "v3.5 +X U-slot bridged!"
        assert not lm.is_inside((35.21, -0.42, 9.50)), "v3.5 -Y U-slot bridged!"
        lp = lm.rotate(Axis.Y, 180.0).translate((ENC_L, 0.0, h_total))
        return lm, lp

    def _finish_v35f_a2_lid():
        tx, y1, y2, s1, s2 = 12.2, +10.8, +5.2, 4.2, 3.8
        d1 = extrude(Plane.XY.offset(h_total - 0.40) * Text("ARMORY", font_size=s1, font_style=FontStyle.BOLD, align=(Align.CENTER, Align.CENTER)), amount=0.60).translate((tx, y1, 0.0))
        d2 = extrude(Plane.XY.offset(h_total - 0.40) * Text("v3.5F A2", font_size=s2, font_style=FontStyle.BOLD, align=(Align.CENTER, Align.CENTER)), amount=0.60).translate((tx, y2, 0.0))
        c6_pocket = _rounded_rect_prism(22.40, 42.60, -15.00, -8.40, lid_ceil_z - 0.15, lid_ceil_z + 0.75, 2.00)
        lm = _add_paddle_and_nub_v35f(lid_base - d1 - d2 - c6_pocket, lid_ceil_z, h_total)
        clr_groove = clr_outer - PosBox(CAV_X0 + 0.05, CAV_X1 - 0.05, CAV_Y0 - 0.50, CAV_Y1 - 0.05, h_shelf - 0.20, h_shelf + TONGUE_H + 0.30)
        lm = _add_mic_cup_v33(lm, lid_ceil_z, h_total, hull_clip=hull_solid, clr_outer=clr_groove)
        for px in (24.5, 32.0, 40.5):
            for py in (-14.0, -9.4):
                assert not lm.is_inside((px, py, lid_ceil_z + 0.70)), f"v3.5F C6 pocket shallow at ({px},{py})!"
                for pz in (lid_ceil_z + 0.80, h_total - 0.10):
                    assert lm.is_inside((px, py, pz)), f"v3.5F C6 pocket roof thin at ({px},{py},{pz})!"
        for wx, wy in ((27.5, -3.0), (31.0, -3.0), (31.0, +4.0), (31.0, +11.0)):
            assert not lm.is_inside((wx, wy, 8.50)), f"v3.5F skinny wire zone obstructed at ({wx},{wy})!"
        for sx, sy in ((35.5, -5.5), (41.0, -5.5), (41.0, +13.0), (35.5, +13.0)):
            assert lm.is_inside((sx, sy, 7.90)), f"v3.5F thick outer-half slab missing at ({sx},{sy})!"
        assert lm.is_inside((SW_CX, SW_CY, 6.60)), "v3.5F normal plunger stalk tip missing at Z=6.60!"
        assert not lm.is_inside((SW_CX, SW_CY, 6.52)), "v3.5F normal plunger stalk extends below Z=6.56!"
        assert not lm.is_inside((23.8, +3.9, 9.75)), "v3.5F 0.85 mm living hinge not relieved at Z=9.75!"
        assert lm.is_inside((23.8, +3.9, 10.10)), "v3.5F 0.85 mm living hinge perforated at Z=10.10!"
        assert not lm.is_inside((43.30, +3.9, 9.50)), "v3.5F +X U-slot bridged!"
        assert not lm.is_inside((35.21, -7.40, 9.50)), "v3.5F -Y U-slot bridged!"
        lp = lm.rotate(Axis.Y, 180.0).translate((ENC_L, 0.0, h_total))
        return lm, lp

    lid_a1_m, lid_a1_p = _finish_v31_lid("v3.2 A1", "corner", +1)
    lid_a2_m, lid_a2_p = _finish_v31_lid("v3.2 A2", "corner", -1)
    lid_b1_m, lid_b1_p = _finish_v31_lid("v3.2 B1", "flat", +1)
    lid_b2_m, lid_b2_p = _finish_v31_lid("v3.2 B2", "flat", -1)
    lid_v33_a2_m, lid_v33_a2_p = _finish_v33_a2_lid()
    lid_v34_a2_m, lid_v34_a2_p = _finish_v34_a2_lid()
    lid_v35_a2_m, lid_v35_a2_p = _finish_v35_a2_lid()
    lid_v35f_a2_m, lid_v35f_a2_p = _finish_v35f_a2_lid()
    lids = {
        "a1": (lid_a1_m, lid_a1_p),
        "a2": (lid_a2_m, lid_a2_p),
        "b1": (lid_b1_m, lid_b1_p),
        "b2": (lid_b2_m, lid_b2_p),
        "v33_a2": (lid_v33_a2_m, lid_v33_a2_p),
        "v34_a2": (lid_v34_a2_m, lid_v34_a2_p),
        "v35_a2": (lid_v35_a2_m, lid_v35_a2_p),
        "v35f_a2": (lid_v35f_a2_m, lid_v35f_a2_p),
    }
    return base, lids, snaps_spec, xiao_spec, h_total, base_sat


def _wire_routes_3d(z_wire, with_mic=False, mic_side_y=1):
    p_d1 = XIAO_PLACED["pins"]["D1"]
    p_gnd = XIAO_PLACED["pins"]["GND"]
    p_bat_pos = [XIAO_CX - 3.5, XIAO_CY + 3.0]
    p_bat_neg = [XIAO_CX - 3.5, XIAO_CY + 1.0]
    routes = [
        {"net": "BAT+", "color": "#dc2626", "points": [[21.9, +14.4, z_wire], [25.5, +14.4, z_wire], [27.9, +7.1, z_wire], [p_bat_pos[0], p_bat_pos[1], z_wire]]},
        {"net": "BAT-", "color": "#111827", "points": [[21.9, +13.0, z_wire], [25.5, +13.0, z_wire], [27.9, +5.1, z_wire], [p_bat_neg[0], p_bat_neg[1], z_wire]]},
        {"net": "BTN1_D1", "color": "#2563eb", "points": [[p_d1[0], p_d1[1], z_wire], [30.3, +6.7, z_wire], [SW_CX - 4.4, +6.7, 2.50]]},
        {"net": "GND_SW", "color": "#475569", "points": [[p_gnd[0], p_gnd[1], z_wire], [40.1, +6.7, z_wire], [SW_CX + 4.4, +6.7, 2.50]]},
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
                [[21.5, mcy + py_off, z_wire], [25.5, +13.2 + 0.4 * py_off, z_wire], [28.5, +2.1 + py_off, z_wire], [xpin[0], xpin[1], z_wire]]
                if mic_side_y > 0
                else [[21.5, mcy + py_off, z_wire], [23.7, +2.6 + 0.4 * py_off, z_wire], [25.5, +13.2 + 0.4 * py_off, z_wire], [28.5, +2.1 + py_off, z_wire], [xpin[0], xpin[1], z_wire]]
            )
            routes.append({"net": net, "color": col, "points": pts})
    return routes


def _write_spec_json(path, title, h_total, comb_z, req_z, z_wire, snaps_spec, xiao_spec, with_mic=False, mic_side_y=1):
    xs = dict(xiao_spec)
    xs["name"] = "Seeed_XIAO_ESP32_C6"
    xs["pcb_top_z"] = round(FLOOR_T + float(C6["pier_height_mm"]) + 1.27, 4)
    xs.pop("aligned_vias", None)

    components = [
        {"label": "LP502030 LiPo 250mAh", "x": 4.70,                    "y": -15.00,              "w": 19.92, "h": 30.75},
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
        "comb_zoom_box": [22.9, 47.4, -19.0, 19.0],
        "z_budget": {"required_stack_mm": req_z, "max_excess_mm": 1.60},
        "xy_compactness_exempt": True,
        "components": components,
        "pcb_supports": [xs],
        "lid_snaps": snaps_spec,
        "chip_pockets": [
            {"name": "LP502030_LiPo_Bay", "min": [5.2, -14.8, 2.0], "max": [23.9, 14.8, 5.2]},
            {"name": "XIAO_C6_Airgap",    "min": [27.9, -15.0, 5.2], "max": [42.4, 3.6, 6.8]},
        ],
        "wire_routes_3d": _wire_routes_3d(z_wire, with_mic=with_mic, mic_side_y=mic_side_y),
        "pins": pins,
    }
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fp:
        json.dump(spec, fp, indent=2)


def main():
    os.makedirs(MODELS_DIR, exist_ok=True)

    b31, v31_lids, sn31, xs31, h31, b31_sat = build_v31_pebble()

    for lbl, b, lm in [
        ("v3.5 A2 Opp-Side + Sunday 2-Notch Base", b31, v31_lids["v35_a2"][0]),
        ("v3.5 A2 Opp-Side + Saturday 1-Notch Base", b31_sat, v31_lids["v35_a2"][0]),
        ("v3.5F A2 Fat-Button + Sunday 2-Notch Base", b31, v31_lids["v35f_a2"][0]),
        ("v3.5F A2 Fat-Button + Saturday 1-Notch Base", b31_sat, v31_lids["v35f_a2"][0]),
    ]:
        inter = b.intersect(lm)
        vol = sum(s.volume for s in inter.solids()) if inter and hasattr(inter, "solids") and len(inter.solids()) > 0 else 0.0
        print(f"Mated check [{lbl}]: {vol:.6f} mm^3")
        assert vol < 0.15, f"Mated collision in {lbl}: {vol:.4f} mm^3"

    exports = [
        ("armoryclicker_v37_base.step", b31),
        ("armoryclicker_v35_lid_a2_corner_opp.step", v31_lids["v35_a2"][1]),
        ("armoryclicker_v35f_lid_a2_fatbtn.step", v31_lids["v35f_a2"][1]),
    ]
    for fn, part in exports:
        p = os.path.join(MODELS_DIR, fn)
        export_step(part, p)
        print(f"  - {fn} ({os.path.getsize(p):,} bytes)")

    _write_spec_json(os.path.join(SCRATCH_DIR, "armoryclicker_spec_v35_a2.json"), "ArmoryClicker v3.5 A2 Opp-Side +Mic (67.6 x 38.6 x 10.7 mm)", h31, 4.90, 9.50, 6.45, sn31, xs31, with_mic=True, mic_side_y=-1)
    _write_spec_json(os.path.join(SCRATCH_DIR, "armoryclicker_spec_v35f_a2.json"), "ArmoryClicker v3.5F A2 Fat-Button Alternate (67.6 x 38.6 x 10.7 mm)", h31, 4.90, 9.50, 6.45, sn31, xs31, with_mic=True, mic_side_y=-1)


if __name__ == "__main__":
    main()
