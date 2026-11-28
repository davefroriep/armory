"""
build_armory_strap_button_cad.py
Master Parametric CAD Generator for ArmoryClicker (Rev v3.0 — Caliper-Verified Stepped Z, Shared-Wall SW1 & Oversized Scoop Paddle).

Architecture (Monolithic Compact Side-by-Side LP502030 250mAh + Floated XIAO C6 + Shared-Wall SW1 + Eased 32mm Strap Wings):
  - Compact main enclosure: 47.00 mm (L) x 37.60 mm (W) x 8.90 mm (H) (1.60 mm thinner than v2.2!)
  - Overall with monolithic zero-stub flush strap wings: 62.20 mm (L) x 37.60 mm (W)
    (2.8 mm shorter and 1.1 mm thinner than Polar H10!):
      * Zero inner stub (4.80 mm wide open slot starts flush against Base X=0 / X=47 outer walls)
      * 32.00 mm strap window (Y in [-16.00, +16.00]) sized to caliper-measured 31.00 mm Polar Pro Strap
      * Eased 2.00 x 2.00 mm (45-deg) underside Base ramps + 0.90 mm wing bottom chamfers
      * Low 2.60 mm x 2.80 mm outer slotted C-bars with 1.10 mm top-edge bevels + 0.55 mm flared slip-in slits
  - Exported Z=0 Support-Free Component STEPs in models/ (2 parts only):
      1. armoryclicker_base.step  (Monolithic Base + eased 32mm strap wings + stepped -Y USB wall + shared-wall SW1)
      2. armoryclicker_lid.step   (Oversized 319.5 mm^2 flex-paddle + broad finger-scoop recess + 0.59mm nub, ARMORY v3.0)
"""

import json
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
    Cylinder,
    FontStyle,
    Plane,
    Polygon,
    Polyline,
    Rectangle,
    SlotOverall,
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
SPEC_JSON = os.path.join(SCRATCH_DIR, "armoryclicker_spec_v3.json")

# =============================================================================
# 1. CALIPER-VERIFIED MECHANICAL & COMPONENT CONSTANTS (mm)
# =============================================================================
ENC_L = 47.00                 # X in [0.00, 47.00]
ENC_W = 37.60                 # Y in [-18.80, +18.80]
Y_MIN = -0.5 * ENC_W          # -18.80 mm
Y_MAX = +0.5 * ENC_W          # +18.80 mm
CORNER_R = 3.00

WALL_X_L = 3.40               # Left snap wall (leaves >= 1.40 mm solid wall behind 2.00 mm base ramp)
WALL_X_R = 3.58               # Right snap wall
WALL_POS_Y = 3.40             # Top registration tongue wall
WALL_USB = 1.60               # Flush XIAO USB-C wall on -Y (DRC 14)

CAV_X0 = WALL_X_L             # 3.40 mm
CAV_X1 = ENC_L - WALL_X_R     # 43.42 mm
CAV_Y0 = Y_MIN + WALL_USB     # -17.20 mm
CAV_Y1 = Y_MAX - WALL_POS_Y   # +15.40 mm (32.60 mm height for calipered 30.75 mm LP502030 LiPo)

# Bottom-Up Z-Stackup (DRC 13) — Stepped Shoulder Drops H_TOTAL 10.50 -> 8.90 mm (-1.60 mm!)
FLOOR_T = 1.20                # Solid Method 2 continuous floor (Z = 0.00..1.20)
H_SHELF = 3.80                # Dropped -X/+X/+Y split shoulder (clears 2.60 mm wings & 2.00 mm ramps)
H_USB_WALL = 5.60             # Stepped flat butt-seam on -Y USB wall ONLY (0.80 mm bridge over Z=1.20..4.80 USB)
TONGUE_H = 3.20               # DRC 30: tall structural shoulder tongue (Z = 3.80..7.00)
TONGUE_T = 1.45               # DRC 30: >= 1.40 mm tongue wall
RADIAL_CLR = 0.10             # Tight radial slip fit
BARB_PROUD = 0.55             # DRC 10: 0.45 mm net snap interference
LID_CEIL_Z = H_SHELF + TONGUE_H + 0.15  # 7.15 mm interior Lid ceiling (clears 5.96 mm LiPo & 6.31 mm SW1!)
ROOF_T = 1.75                 # Leaves 1.35 mm solid backing behind 0.40 mm deboss & >= 1.20 mm under scoop
H_TOTAL = LID_CEIL_Z + ROOF_T # 8.90 mm total pod thickness

# Monolithic Eased-Transition Flat Wings (Z = 0.00..2.60 mm, Zero Inner Stub, 32 mm Polar Pro Slot)
WING_EXT = 7.60               # Wing overhang past Base ends -> 62.20 mm overall wing-to-wing
WING_H = 2.60                 # Low-profile 2.60 mm outer C-bar height
WING_OUTER_BAR = 2.80         # 2.80 x 2.60 mm slotted C-bar cross-section
SLOT_W_X = WING_EXT - WING_OUTER_BAR  # 4.80 mm wide open slot (starts flush at X=0 / X=47)
SLOT_LEN_Y = 32.00            # Y in [-16.00, +16.00] (fits calipered 31.00 mm Polar Pro strap + 1.00 mm glide)
BASE_RAMP_DX = 2.00           # Eased 45-deg Base underside bevel X width (6.80 mm effective lead-in)
BASE_RAMP_DZ = 2.00           # Eased 45-deg Base underside bevel Z rise (0 overhangs)
BAR_TOP_BEVEL = 1.10          # Increased 45-deg top inner & outer bevels on each C-bar
SLIT_THROAT_HALF_Y = 1.40     # 2.80 mm smooth neck throat
SLIT_OUTER_HALF_Y = 2.35      # 4.70 mm flared entry mouth
SLIT_INNER_HALF_Y = 1.85      # 3.70 mm soft inner flare

# Bay 1 (-X): Calipered LP502030 (19.92 x 30.75 x 4.76 mm incl. PCM)
DIV1_X0, DIV1_X1 = 24.00, 25.20  # 1.20 mm internal armor divider (20.60 x 32.60 mm easy-fit Bay 1)

# Bay 2 (+X): Lower = Floated Seeed XIAO ESP32-C6 (DRC 24 & 37) | Upper = Shared-Wall SW1
C6 = component_lib.load("xiao_esp32_c6")
XIAO_CLR = float(C6["pocket_clearance_xy_mm"])   # 0.22 mm
XIAO_L = float(C6["length"])                     # 20.955 mm (along Y after -90 rot)
XIAO_W = float(C6["width"])                      # 17.78 mm (along X after -90 rot)
XIAO_CX = DIV1_X1 + XIAO_CLR + 0.5 * XIAO_W      # 34.31 mm
XIAO_CY = CAV_Y0 + XIAO_CLR + 0.5 * XIAO_L       # -6.5025 mm
XIAO_PLACED = component_lib.place(
    C6, cx=XIAO_CX, cy=XIAO_CY, belly_down=True, rotation_deg=-90.0, well_floor_z=FLOOR_T
)
XIAO_BX0, XIAO_BY0, XIAO_BX1, XIAO_BY1 = XIAO_PLACED["bbox"]
XIAO_POCK_Y1 = XIAO_BY1 + XIAO_CLR               # +4.195 mm

# Upper Bay 2: Snug 6.05 x 6.05 x 5.11 mm Tactile Switch (SW1) sharing C6's +Y 1.00 mm wall
SW_BODY_W = 6.05
SW_CRADLE_CLR = 0.14                             # 6.33 x 6.33 mm snug pocket (replaces wiggly 6.70 mm)
SW_HALF_C = 0.5 * (SW_BODY_W + 2.0 * SW_CRADLE_CLR)  # 3.165 mm
SW_CX = XIAO_CX                                  # 34.31 mm
SW_CY = XIAO_POCK_Y1 + 1.00 + SW_HALF_C          # 5.195 + 3.165 = +8.360 mm

# Oversized Blind-Findable Flex-Paddle & Broad Finger-Scoop Recess
HINGE_X0 = 20.50
PADDLE_X1 = 41.80                                # 21.30 mm long
PADDLE_Y0, PADDLE_Y1 = -0.50, +14.50             # 15.00 mm tall (319.5 mm^2 = +82% vs v2.2!)
SLOT_GAP = 1.00
SCOOP_CX = SW_CX                                 # 34.31 mm
SCOOP_CY = SW_CY - 0.50                          # +7.860 mm (bias slightly inward toward paddle center)


def PosBox(x0, x1, y0, y1, z0, z1):
    return Box(x1 - x0, y1 - y0, z1 - z0, align=(Align.MIN, Align.MIN, Align.MIN)).translate((x0, y0, z0))


def _rounded_rect_prism(x0, x1, y0, y1, z0, z1, r):
    cx, cy = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
    sk = Plane.XY.offset(z0) * Rectangle(x1 - x0, y1 - y0)
    sk = fillet(sk.vertices(), r)
    return extrude(sk, amount=z1 - z0).translate((cx, cy, 0.0))


def _build_snap_tongue_with_custom_barb(tongue_solid, lid_clr_solid):
    """DRC 10 & DRC 30: 2 opposed 10 mm slotted cantilever snap tabs on -X and +X walls."""
    z_ctr = H_SHELF + 0.56 * TONGUE_H  # 5.592 mm -> leaves >= 1.15 mm solid Lid retaining lip
    crest_h = 0.60
    z_c0 = z_ctr - 0.5 * crest_h
    z_c1 = z_ctr + 0.5 * crest_h
    z_bot_ramp = z_c0 - BARB_PROUD
    z_top_ramp = min(H_SHELF + TONGUE_H - 0.05, z_c1 + 1.35 * BARB_PROUD)
    slot_w = 0.80
    tab_len = 10.00
    slot_z0 = H_SHELF + 0.35
    slot_z1 = H_SHELF + TONGUE_H + 0.50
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
            lip_pt = [round(wpos + sgn * (RADIAL_CLR + 0.28), 3), round(cpos, 3), round(H_SHELF + 0.50, 3)]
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


def build_base_and_lid():
    """Construct compact 47 x 37.6 x 8.9 mm ArmoryClicker Base (w/ 32mm eased wings) & Oversized-Scoop Lid."""
    # 1. Monolithic outer hull (0..H_TOTAL) + generous 1.20 mm x 45-deg chamfers on top & bottom perimeters
    hull = _rounded_rect_prism(0.0, ENC_L, Y_MIN, Y_MAX, 0.0, H_TOTAL, CORNER_R)
    bot_edges = [e for e in hull.edges() if abs(e.bounding_box().min.Z) < 0.05 and abs(e.bounding_box().max.Z) < 0.05]
    top_edges = [e for e in hull.edges() if abs(e.bounding_box().min.Z - H_TOTAL) < 0.05 and abs(e.bounding_box().max.Z - H_TOTAL) < 0.05]
    hull = chamfer(bot_edges + top_edges, length=1.20)

    # 2. Hollow interior cavity above 1.20 mm solid continuous floor (Z = FLOOR_T..LID_CEIL_Z)
    hull = hull - PosBox(CAV_X0, CAV_X1, CAV_Y0, CAV_Y1, FLOOR_T, LID_CEIL_Z)

    # 3. Deboss ARMORY / v3.0 on flat lower roof (Y < -1.50) -> 1.35 mm solid backing (>= 1.20 mm DRC 8)
    t_brand = Text("ARMORY", font_size=5.8, font_style=FontStyle.BOLD, align=(Align.CENTER, Align.CENTER))
    t_rev = Text("v3.0", font_size=5.0, font_style=FontStyle.BOLD, align=(Align.CENTER, Align.CENTER))
    deb1 = extrude(Plane.XY.offset(H_TOTAL - 0.40) * t_brand, amount=0.60).translate((23.5, -6.4, 0.0))
    deb2 = extrude(Plane.XY.offset(H_TOTAL - 0.40) * t_rev, amount=0.60).translate((23.5, -13.0, 0.0))
    hull = hull - deb1 - deb2

    # 4. Split monolithic solid along stepped parting plane:
    #    H_SHELF (3.80 mm) on -X/+X/+Y, stepped up to H_USB_WALL (5.60 mm) on -Y USB wall ONLY
    split_upper = (
        PosBox(-10.0, ENC_L + 10.0, CAV_Y0, 30.0, H_SHELF, H_TOTAL + 5.0)
        + PosBox(-10.0, ENC_L + 10.0, -30.0, CAV_Y0, H_USB_WALL, H_TOTAL + 5.0)
    )
    split_lower = (
        PosBox(-10.0, ENC_L + 10.0, CAV_Y0, 30.0, -5.0, H_SHELF)
        + PosBox(-10.0, ENC_L + 10.0, -30.0, CAV_Y0, -5.0, H_USB_WALL)
    )
    base_raw = hull - split_upper
    lid_raw = hull - split_lower

    # 5. Stepped shoulder tongue on -X, +X, +Y ONLY (trimmed clean at Y = CAV_Y0 + 0.10 for zero -Y interference)
    tongue_outer = _rounded_rect_prism(
        CAV_X0 - TONGUE_T, CAV_X1 + TONGUE_T,
        CAV_Y0, CAV_Y1 + TONGUE_T,
        H_SHELF - 0.10, H_SHELF + TONGUE_H, 1.40,
    )
    tongue_inner = PosBox(CAV_X0, CAV_X1, CAV_Y0 - 0.50, CAV_Y1, H_SHELF - 0.20, H_SHELF + TONGUE_H + 0.20)
    tongue = (tongue_outer - tongue_inner) - PosBox(
        -10.0, ENC_L + 10.0, Y_MIN - 5.0, CAV_Y0 + 0.10, H_SHELF - 0.50, H_SHELF + TONGUE_H + 0.50
    )

    clr_outer = _rounded_rect_prism(
        CAV_X0 - TONGUE_T - RADIAL_CLR, CAV_X1 + TONGUE_T + RADIAL_CLR,
        CAV_Y0 - 0.10, CAV_Y1 + TONGUE_T + RADIAL_CLR,
        H_SHELF - 0.10, H_SHELF + TONGUE_H + 0.15, 1.40,
    ) - PosBox(-10.0, ENC_L + 10.0, Y_MIN - 5.0, CAV_Y0, H_SHELF - 0.50, H_SHELF + TONGUE_H + 0.50)

    tongue, clr_outer, snaps_spec = _build_snap_tongue_with_custom_barb(tongue, clr_outer)
    base = base_raw + tongue
    lid_mated = lid_raw - clr_outer

    # 6. Monolithic Zero-Stub Eased-Transition Flat Wings (32.00 mm Polar Pro strap slot + increased chamfers)
    left_wing = _rounded_rect_prism(-WING_EXT, 1.60, Y_MIN, Y_MAX, 0.0, WING_H, 2.40)
    right_wing = _rounded_rect_prism(ENC_L - 1.60, ENC_L + WING_EXT, Y_MIN, Y_MAX, 0.0, WING_H, 2.40)
    for wg in (left_wing, right_wing):
        wg_bot = [e for e in wg.edges() if abs(e.bounding_box().min.Z) < 0.05 and abs(e.bounding_box().max.Z) < 0.05]
        base = base + chamfer(wg_bot, length=0.90)

    # Cut wide 4.80 mm zero-stub slots flush against Base outer walls (32.00 mm tall for 31.00 mm Polar strap)
    left_bar_x1 = -SLOT_W_X                # -4.80 mm
    right_bar_x0 = ENC_L + SLOT_W_X       # +51.80 mm
    for sx0, sx1 in ((left_bar_x1, 0.0), (ENC_L, right_bar_x0)):
        slot_cut = _rounded_rect_prism(sx0, sx1, -0.5 * SLOT_LEN_Y, 0.5 * SLOT_LEN_Y, -0.50, WING_H + 0.50, 0.60)
        base = base - slot_cut

    # Cut eased 2.00 x 2.00 mm (45-deg) Base underside ramps across the 32.00 mm strap span
    ramp_l_pts = [(-0.20, -0.20), (BASE_RAMP_DX, -0.20), (-0.20, BASE_RAMP_DZ)]
    ramp_r_pts = [(ENC_L + 0.20, -0.20), (ENC_L + 0.20, BASE_RAMP_DZ), (ENC_L - BASE_RAMP_DX, -0.20)]
    for rp in (ramp_l_pts, ramp_r_pts):
        ramp_cut = extrude(
            make_face(Plane.XZ.offset(-0.5 * SLOT_LEN_Y) * Polyline(*rp, close=True)),
            amount=SLOT_LEN_Y,
            dir=(0, -1, 0),
        )
        base = base - ramp_cut

    # Bevel top inner & outer edges (1.10 x 1.10 mm) of both 2.60 mm outer C-bars so strap glides smoothly OVER
    for bar_x0, bar_x1 in ((-WING_EXT, left_bar_x1), (right_bar_x0, ENC_L + WING_EXT)):
        b_in = [(bar_x1 + 0.20, WING_H + 0.20), (bar_x1 - BAR_TOP_BEVEL, WING_H + 0.20), (bar_x1 + 0.20, WING_H - BAR_TOP_BEVEL)]
        b_out = [(bar_x0 - 0.20, WING_H + 0.20), (bar_x0 - 0.20, WING_H - BAR_TOP_BEVEL), (bar_x0 + BAR_TOP_BEVEL, WING_H + 0.20)]
        for bp in (b_in, b_out):
            bev_cut = extrude(
                make_face(Plane.XZ.offset(-0.5 * SLOT_LEN_Y) * Polyline(*bp, close=True)),
                amount=SLOT_LEN_Y,
                dir=(0, -1, 0),
            )
            base = base - bev_cut

    # Centered wider double-flared hourglass slip-in slits + 0.55 mm top-entry 45-deg flare bevel
    l_pts = [
        (-WING_EXT - 0.40, -SLIT_OUTER_HALF_Y),
        (-WING_EXT + 0.70, -SLIT_OUTER_HALF_Y),
        (-WING_EXT + 1.50, -SLIT_THROAT_HALF_Y),
        (left_bar_x1 - 0.40, -SLIT_THROAT_HALF_Y),
        (left_bar_x1 + 0.30, -SLIT_INNER_HALF_Y),
        (left_bar_x1 + 0.30, +SLIT_INNER_HALF_Y),
        (left_bar_x1 - 0.40, +SLIT_THROAT_HALF_Y),
        (-WING_EXT + 1.50, +SLIT_THROAT_HALF_Y),
        (-WING_EXT + 0.70, +SLIT_OUTER_HALF_Y),
        (-WING_EXT - 0.40, +SLIT_OUTER_HALF_Y),
    ]
    x_out_r = ENC_L + WING_EXT
    r_pts = [
        (x_out_r + 0.40, -SLIT_OUTER_HALF_Y),
        (x_out_r - 0.70, -SLIT_OUTER_HALF_Y),
        (x_out_r - 1.50, -SLIT_THROAT_HALF_Y),
        (right_bar_x0 + 0.40, -SLIT_THROAT_HALF_Y),
        (right_bar_x0 - 0.30, -SLIT_INNER_HALF_Y),
        (right_bar_x0 - 0.30, +SLIT_INNER_HALF_Y),
        (right_bar_x0 + 0.40, +SLIT_THROAT_HALF_Y),
        (x_out_r - 1.50, +SLIT_THROAT_HALF_Y),
        (x_out_r - 0.70, +SLIT_OUTER_HALF_Y),
        (x_out_r + 0.40, +SLIT_OUTER_HALF_Y),
    ]
    for s_pts in (l_pts, list(reversed(r_pts))):
        slit_cut = extrude(Plane.XY.offset(-0.50) * Polygon(*s_pts, align=None), amount=WING_H + 1.00, dir=(0, 0, 1))
        base = base - slit_cut

    # 0.55 mm x 45-deg top-edge bevel across both slip-in slit throats for smooth snag-free strap entry
    slit_bev_h = 0.55
    slit_top_profile = [
        (-SLIT_THROAT_HALF_Y, WING_H - slit_bev_h),
        (-SLIT_THROAT_HALF_Y - slit_bev_h, WING_H + 0.25),
        (+SLIT_THROAT_HALF_Y + slit_bev_h, WING_H + 0.25),
        (+SLIT_THROAT_HALF_Y, WING_H - slit_bev_h),
    ]
    for bx_s in (-WING_EXT - 0.30, right_bar_x0 - 0.30):
        slit_bev = extrude(
            make_face(Plane.YZ.offset(bx_s) * Polyline(*slit_top_profile, close=True)),
            amount=WING_OUTER_BAR + 0.60,
            dir=(1, 0, 0),
        )
        base = base - slit_bev

    assert not base.is_inside((-WING_EXT + 1.40, 0.0, 1.30)), "Left (-X) wing slip-in slit must be open air!"
    assert not base.is_inside((ENC_L + WING_EXT - 1.40, 0.0, 1.30)), "Right (+X) wing slip-in slit must be open air!"

    # 7. Bay 1 & Bay 2 Internal Partition (Z=5.80 clear of 7.15 ceiling)
    div_top_z = 5.80
    div1 = PosBox(DIV1_X0, DIV1_X1, CAV_Y0 - 0.1, CAV_Y1 + 0.1, FLOOR_T - 0.10, div_top_z)
    div1 = div1 - PosBox(DIV1_X0 - 0.2, DIV1_X1 + 0.2, +5.50, +12.00, 3.30, div_top_z + 0.5)
    base = base + div1

    # 8. Floated XIAO ESP32-C6 Pocket (dropped wall_top_z=6.00 -> +0.23mm above real 1.27mm PCB) + Anti-Pushout Backstops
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

    # Corner anti-pushout backstops sit strictly outside SW1's X span ([31.145, 37.475])
    for bx_post0, bx_post1 in ((XIAO_BX0, XIAO_BX0 + 2.20), (XIAO_BX1 - 2.20, XIAO_BX1)):
        base = base + PosBox(bx_post0, bx_post1, XIAO_POCK_Y1, XIAO_POCK_Y1 + 1.60, FLOOR_T - 0.1, xiao_wall_top_z)

    # 9. Cut True Stadium USB-C Port flush through -Y stepped wall (Z = 1.20..4.80 mm)
    usb_x = XIAO_PLACED["usb_xy"][0]
    usb_sk = Plane.XZ * SlotOverall(10.00, 3.60)
    usb_cut = extrude(usb_sk, amount=WALL_USB + 2.40).translate((usb_x, CAV_Y0 + 0.80, FLOOR_T + 1.80))
    base = base - usb_cut

    # 10. Snug 6.33 x 6.33 mm Tactile Switch Cradle (SW1) Sharing C6's +Y 1.00 mm Wall:
    #     - Bottom (-Y) cradle wall IS the XIAO +Y pocket wall (Y = 4.195..5.195)
    #     - Solid +Y (top) 1.00 mm wall + 3.00 mm centered -X & +X edge supports
    #     - All 4 corner switch legs (Y = SW_CY +/- 2.25 mm) sit in 100% open air!
    rib_t = 1.00
    bar_h = 3.20  # Top Z = 4.40 mm (cleanly holds 3.86 mm switch housing body)
    top_bar = PosBox(
        SW_CX - SW_HALF_C, SW_CX + SW_HALF_C,
        SW_CY + SW_HALF_C, SW_CY + SW_HALF_C + rib_t,
        FLOOR_T - 0.10, FLOOR_T + bar_h,
    )
    left_ctr = PosBox(
        SW_CX - SW_HALF_C - rib_t, SW_CX - SW_HALF_C,
        SW_CY - 1.50, SW_CY + 1.50,
        FLOOR_T - 0.10, FLOOR_T + bar_h,
    )
    right_ctr = PosBox(
        SW_CX + SW_HALF_C, SW_CX + SW_HALF_C + rib_t,
        SW_CY - 1.50, SW_CY + 1.50,
        FLOOR_T - 0.10, FLOOR_T + bar_h,
    )
    base = base + top_bar + left_ctr + right_ctr
    assert base.is_inside((SW_CX, XIAO_POCK_Y1 + 0.50, FLOOR_T + 1.20)), "Shared C6/SW1 wall missing!"
    assert base.is_inside((SW_CX - SW_HALF_C - 0.50, SW_CY, FLOOR_T + 1.20)), "SW1 -X 3mm center bar missing!"
    assert base.is_inside((SW_CX + SW_HALF_C + 0.50, SW_CY, FLOOR_T + 1.20)), "SW1 +X 3mm center bar missing!"
    for lx_s in (-1.0, 1.0):
        for ly_s in (-1.0, 1.0):
            assert not base.is_inside((SW_CX + lx_s * (SW_HALF_C + 0.50), SW_CY + ly_s * 2.25, FLOOR_T + 1.20)), "SW1 corner leg zone must be open!"

    # 11. Oversized Blind-Findable Flex-Paddle (319.5 mm^2) + Broad Finger-Scoop Recess + Short 0.59 mm Nub
    u_top = PosBox(HINGE_X0, PADDLE_X1 + SLOT_GAP, PADDLE_Y1, PADDLE_Y1 + SLOT_GAP, LID_CEIL_Z - 0.2, H_TOTAL + 0.3)
    u_bot = PosBox(HINGE_X0, PADDLE_X1 + SLOT_GAP, PADDLE_Y0 - SLOT_GAP, PADDLE_Y0, LID_CEIL_Z - 0.2, H_TOTAL + 0.3)
    u_tip = PosBox(PADDLE_X1, PADDLE_X1 + SLOT_GAP, PADDLE_Y0 - SLOT_GAP, PADDLE_Y1 + SLOT_GAP, LID_CEIL_Z - 0.2, H_TOTAL + 0.3)
    hinge_relief = PosBox(HINGE_X0 - 0.20, HINGE_X0 + 3.60, PADDLE_Y0, PADDLE_Y1, LID_CEIL_Z - 0.10, LID_CEIL_Z + 0.65)

    # Broad Finger-Scoop Recess: Tapered Stadium Dish + Outer Tactile Stadium Frame Groove (leaves >= 1.20 mm roof)
    scoop_dish = loft([
        Plane.XY.offset(H_TOTAL + 0.05) * SlotOverall(9.40, 5.40),
        Plane.XY.offset(H_TOTAL - 0.55) * SlotOverall(8.20, 4.20),
    ]).translate((SCOOP_CX, SCOOP_CY, 0.0))
    frame_sk = SlotOverall(13.80, 10.20) - SlotOverall(11.40, 7.80)
    scoop_frame = extrude(Plane.XY.offset(H_TOTAL - 0.45) * frame_sk, amount=0.60).translate((SCOOP_CX, SCOOP_CY, 0.0))

    lid_mated = lid_mated - u_top - u_bot - u_tip - hinge_relief - scoop_dish - scoop_frame

    # Short 0.59 mm plunger nub centered directly over SW1 stem (Z=6.31 mm -> 0.25 mm clean rest gap!)
    plunger_bot_z = 6.56
    plunger_h = LID_CEIL_Z - plunger_bot_z
    nub = Cylinder(radius=2.10, height=plunger_h + 0.20, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((SW_CX, SW_CY, plunger_bot_z))
    lid_mated = lid_mated + nub
    lid_print = lid_mated.rotate(Axis.Y, 180.0).translate((ENC_L, 0.0, H_TOTAL))

    return base, lid_mated, lid_print, snaps_spec, xiao_spec


def _wire_routes_3d():
    """Exact 4-wire 30 AWG silicone routes (zero plastic collision per Check 8d)."""
    z_pcb_top = FLOOR_T + float(C6["pier_height_mm"]) + 1.27
    z_wire = 6.45  # Clears XIAO walls (6.00) & DIV1 (5.80) safely below LID_CEIL_Z (7.15)
    p_d1 = XIAO_PLACED["pins"]["D1"]
    p_gnd = XIAO_PLACED["pins"]["GND"]
    p_bat_pos = [XIAO_CX - 3.5, XIAO_CY + 3.0]
    p_bat_neg = [XIAO_CX - 3.5, XIAO_CY + 1.0]
    return [
        {
            "net": "BAT+",
            "color": "#dc2626",
            "points": [[21.0, +10.5, z_wire], [24.6, +10.5, z_wire], [27.0, +6.5, z_wire], [p_bat_pos[0], p_bat_pos[1], z_wire]],
        },
        {
            "net": "BAT-",
            "color": "#111827",
            "points": [[21.0, +8.5, z_wire], [24.6, +8.5, z_wire], [27.0, +4.5, z_wire], [p_bat_neg[0], p_bat_neg[1], z_wire]],
        },
        {
            "net": "BTN1_D1",
            "color": "#2563eb",
            "points": [[p_d1[0], p_d1[1], z_wire], [29.4, +6.1, z_wire], [SW_CX - 4.4, +6.1, 2.50]],
        },
        {
            "net": "GND_SW",
            "color": "#475569",
            "points": [[p_gnd[0], p_gnd[1], z_wire], [39.2, +6.1, z_wire], [SW_CX + 4.4, +6.1, 2.50]],
        },
    ]


def _write_spec_json(path, snaps_spec, xiao_spec):
    xiao_spec["name"] = "Seeed_XIAO_ESP32_C6"
    xiao_spec["pcb_top_z"] = round(FLOOR_T + float(C6["pier_height_mm"]) + 1.27, 4)
    xiao_spec.pop("aligned_vias", None)

    components = [
        {"label": "LP502030 LiPo 250mAh", "x": 3.80,                      "y": -15.60,              "w": 19.92, "h": 30.75},
        {"label": "Seeed XIAO ESP32-C6",  "x": round(XIAO_BX0, 3),        "y": round(XIAO_BY0, 3), "w": round(XIAO_BX1 - XIAO_BX0, 3), "h": round(XIAO_BY1 - XIAO_BY0, 3)},
        {"label": "SW1 6.05x6.05mm",      "x": round(SW_CX - 3.025, 3),   "y": round(SW_CY - 3.025, 3), "w": 6.05, "h": 6.05},
    ]
    pins = [
        {"name": "D1",  "x": XIAO_PLACED["pins"]["D1"][0],  "y": XIAO_PLACED["pins"]["D1"][1],  "net": "BTN1_D1"},
        {"name": "GND", "x": XIAO_PLACED["pins"]["GND"][0], "y": XIAO_PLACED["pins"]["GND"][1], "net": "GND_SW"},
        {"name": "SW1", "x": round(SW_CX, 3),               "y": round(SW_CY, 3),               "net": "BTN1_D1"},
    ]
    spec = {
        "project": "ArmoryClicker v3.0 (Caliper-Verified Stepped Z & Shared-Wall SW1)",
        "title": "ArmoryClicker v3.0 (62.2 x 37.6 x 8.9 mm) — BRep Internals",
        "architecture": "method2",
        "uses_wire_combs": False,
        "has_usb_port": True,
        "has_electronics": True,
        "has_z0_deboss": False,
        "well_floor_z": FLOOR_T,
        "mated_lid_translate_z": H_TOTAL,
        "pier_slice_z": 2.20,
        "comb_slice_z": 3.50,
        "longitudinal_slice_x": round(SW_CX, 2),
        "transverse_slice_y": 0.0,
        "comb_zoom_box": [22.0, 46.5, -18.5, 18.5],
        "z_budget": {
            "required_stack_mm": 7.55,
            "max_excess_mm": 1.60,
        },
        "xy_compactness_exempt": True,
        "components": components,
        "pcb_supports": [xiao_spec],
        "lid_snaps": snaps_spec,
        "chip_pockets": [
            {"name": "LP502030_LiPo_Bay", "min": [4.5, -15.0, 2.0], "max": [23.0, 14.2, 5.2]},
            {"name": "XIAO_C6_Airgap",    "min": [27.0, -15.5, 5.2], "max": [41.5, 3.0, 6.8]},
        ],
        "wire_routes_3d": _wire_routes_3d(),
        "pins": pins,
    }
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fp:
        json.dump(spec, fp, indent=2)


def main():
    os.makedirs(MODELS_DIR, exist_ok=True)
    base, lid_mated, lid_print, snaps_spec, xiao_spec = build_base_and_lid()

    z0_edges = [e for e in base.edges() if abs(e.bounding_box().min.Z) < 0.08 and abs(e.bounding_box().max.Z) < 0.08]
    print(f"Base Z=0 edges count = {len(z0_edges)}")

    inter = base.intersect(lid_mated)
    vol = sum(s.volume for s in inter.solids()) if inter and hasattr(inter, "solids") and len(inter.solids()) > 0 else 0.0
    print(f"Mated check [Base vs Lid]: {vol:.6f} mm^3")
    assert vol < 0.15, f"Mated collision in Base vs Lid: {vol:.4f} mm^3"

    p_base = os.path.join(MODELS_DIR, "armoryclicker_base.step")
    p_lid = os.path.join(MODELS_DIR, "armoryclicker_lid.step")

    export_step(base, p_base)
    export_step(lid_print, p_lid)

    _write_spec_json(SPEC_JSON, snaps_spec, dict(xiao_spec))

    print("Exported 2 Z=0 support-free ArmoryClicker v3.0 STEP files to models/:")
    for p in (p_base, p_lid):
        print(f"  - {os.path.basename(p)} ({os.path.getsize(p):,} bytes)")
    print(f"XIAO placed bbox={XIAO_PLACED['bbox']} usb_xy={XIAO_PLACED['usb_xy']} SW1=({SW_CX}, {SW_CY})")


if __name__ == "__main__":
    main()
