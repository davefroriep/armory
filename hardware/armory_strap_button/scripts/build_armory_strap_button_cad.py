"""
build_armory_strap_button_cad.py
Master Parametric CAD Generator for Polar Soap-Bar ArmoryClicker (v3.13 & v3.13F):
  - 66.90 mm Flush Pillowed Strap Wings (zero protruding lug nubs, 1.85 mm crossbar, 1.90 mm entry ramp)
  - Full 360-deg Unbroken INMP441 Mic Retaining Pockets (+0.25 mm taller walls: cup_z0 = 7.25 mm)
  - Family A (v3.13): -Y USB-C Wall Clamshell Book-Spine Ribbon Docks + Single & Dual-Mic Lids (D1/D2/D3)
  - Family B (v3.13F): Alternate +Y Under-C6 Switch-Window Clamshell Docks (wires out SW1 window) + Single & D1/D2/D3 Lids

Exported Z=0 Support-Free Component STEPs in models/ (10 parts):
  1. armoryclicker_v313_base.step
  2. armoryclicker_v313_lid_single.step
  3. armoryclicker_v313_lid_d1_down_ctr.step
  4. armoryclicker_v313_lid_d2_down_out.step
  5. armoryclicker_v313_lid_d3_front.step
  6. armoryclicker_v313f_base.step
  7. armoryclicker_v313f_lid_single.step
  8. armoryclicker_v313f_lid_d1_down_ctr.step
  9. armoryclicker_v313f_lid_d2_down_out.step
 10. armoryclicker_v313f_lid_d3_front.step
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
    BuildLine,
    BuildSketch,
    Circle,
    Cylinder,
    FontStyle,
    Line,
    Plane,
    Polygon,
    Polyline,
    ThreePointArc,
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
ARTIFACT_DIR = (
    r"C:\Users\davef\.gemini\antigravity\brain\073456a5-b87d-4645-b08e-5702af201feb"
)
SCRATCH_DIR = os.path.join(ARTIFACT_DIR, "scratch")

# =============================================================================
# 1. CALIPER-VERIFIED & TRUE POLAR SOAP-BAR CONSTANTS (mm)
# =============================================================================
ENC_L = 48.80                 # X in [0.00, 48.80]
ENC_W = 38.60                 # Y in [-19.30, +19.30]
Y_MIN = -0.5 * ENC_W          # -19.30 mm
Y_MAX = +0.5 * ENC_W          # +19.30 mm
CORNER_R = 6.50               # True Polar-capsule plan corners
BASE_CHEST_CHAMFER = 2.30     # Used by _build_pebble_hull for Lid solid reference
PEBBLE_FILLET_R = 2.00
LID_PEBBLE_CHAMFER = 1.65     # Deep 45-deg top soap-bar lead-in chamfer on Lid
LID_PEBBLE_FILLET_R = 2.60    # Deep full-radius soap-bar dome roll on Lid (dz=2.73mm)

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

# Unified Flush Pillowed Strap Architecture & Deep Entry Ramp (v3.12)
WING_EXT = 9.05               # 66.90 mm overall wing-to-wing (zero protruding lug nubs)
LUG_OUTER_TIP_R = 3.00        # Generous R=3.00 pillowed soap-bar outer corner at (-9.05, +/-19.30)
SLOT_CORNER_R = 0.80          # Clean R=0.80 inner strap-slot corner at (-6.05, +/-16.30)
LUG_ROOT_H = 4.70             # Full beefy rail root at pod tangent (X=6.50, 4.70 < 5.60 split shelf)
LUG_TIP_H = 1.90              # Single unbroken 10.2-deg straight ramp to 1.90 mm outer tip (zero S-curve)
WING_BUTT_H = LUG_ROOT_H      # Alias for pod-junction height

BAR_OUTER_X = -WING_EXT       # -9.05 mm: flush with wing outer edge (zero nubs!)
BAR_W_X = 3.00                # Clean 3.00 mm wide unbroken crossbar (2.44 mm @ inner corner, 2.17 mm @ center)
BAR_H = 1.90                  # Outer tip crossbar height (2.44 mm at inner slot edge X=-6.05)
WING_OUTER_BAR = BAR_W_X      # Alias for bar checks
SLOT_W_X = -BAR_OUTER_X - BAR_W_X  # 6.05 mm open strap slot flush at X=0 / X=48.80
SLOT_LEN_Y = 32.60            # Y in [-16.30, +16.30] (clears Polar H10 plastic buckle clip!)

OUTER_Z0_CHAMFER = 0.90       # 45-deg support-free Z=0 bevel on Lid reference
BASE_Z0_CHAMFER = 0.60        # Uniform 45-deg support-free Z=0 bevel on Base outer + slot edges
WING_ROOT_FILLET_R = 1.40     # Stage A1: vertical lug-to-pod inner root fillet (> WING_TOP_FILLET_R)
WING_TOP_FILLET_R = 0.75      # Stage A2: continuous top rail & crossbar fillet (100% STEP-roundtrip watertight!)
BASE_SHOULDER_FILLET_R = 0.35 # Stage C: all 45-deg Z=0 chamfer shoulder edges

POD_ENTRY_CHAMFER = 1.90      # Stage D: >2.5x deeper 45-deg under-case pod strap-entry bevel
POD_ENTRY_ROLL_R = 1.20       # Tangent shoulder roll easing the chest strap under the case
POD_ENTRY_Y_FLAT = 9.50       # Full-depth 1.90 mm strap-entry ramp span |Y| <= 9.50
POD_ENTRY_Y_END = 13.60       # Cosine-eased blend terminating inside existing 0.60 mm chamfer before corner curve steepens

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
SLOT_GAP = 0.34               # Tightened 25% vs 0.45 mm for minimal U-slot gap
BTN_CX, BTN_CY = 34.10, +7.40

# v3.3 A2 Expanded Y-Paddle (+46% Y: 22.20 mm), Underside Y-Stiffener Rib & Split 2-Bridge Hinge
V33_PADDLE_Y0, V33_PADDLE_Y1 = -7.20, +15.00
V33_BTN_CY = +3.90

# INMP441 14 mm Round I2S Mic (v3.12 — untouched tight Ø14.40 mm cup)
MIC_CUP_ID = 14.40
MIC_WALL = 1.00
MIC_CX, MIC_CY = 13.80, +7.30
MIC_CY_DUAL = 7.90            # Dual-Mic Y centers (+/-7.90 -> 15.80 mm c2c -> 1.40 mm solid septum)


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
    """Build true Polar-capsule R=6.50mm hull w/ 0.90mm bottom chamfer & 1.65mm/R=2.60mm top soap-bar roll (for Lid)."""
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


def _sharp_edges(shape, min_deg=6.0, skip_planes=()):
    """Edges whose two faces meet at > min_deg (tangent seams excluded), skipping edges lying on skip_planes."""
    faces = shape.faces()
    out = []
    for e in shape.edges():
        bb = e.bounding_box()
        skip = False
        for axis, val in skip_planes:
            if axis == "X" and abs(bb.min.X - val) < 0.02 and abs(bb.max.X - val) < 0.02:
                skip = True
            elif axis == "Y" and abs(bb.min.Y - val) < 0.02 and abs(bb.max.Y - val) < 0.02:
                skip = True
            elif axis == "Z" and abs(bb.min.Z - val) < 0.02 and abs(bb.max.Z - val) < 0.02:
                skip = True
        if skip:
            continue
        adj = [f for f in faces if any(e.is_same(x) for x in f.edges())]
        if len(adj) != 2:
            continue
        p = e.position_at(0.5)
        n1, n2 = adj[0].normal_at(p), adj[1].normal_at(p)
        ang = math.degrees(math.acos(max(-1.0, min(1.0, n1.dot(n2)))))
        if ang > min_deg:
            out.append((e, ang))
    return out


def _x_pod_wall(y):
    """Exact X coordinate of the -X outer pod wall along +Y (>= 0)."""
    y_flat = Y_MAX - CORNER_R  # 12.80 mm
    if y <= y_flat:
        return 0.0
    dy = min(y - y_flat, CORNER_R - 0.01)
    return CORNER_R - math.sqrt(CORNER_R * CORNER_R - dy * dy)


def _rolled_ramp_face(y_pos, d, r_roll):
    """Cross-section in XZ at Y=y_pos: 45-deg strap-entry ramp + tangent r_roll arc exiting 0.03 mm clear of pod wall."""
    x0 = _x_pod_wall(max(0.0, y_pos))
    s2 = math.sqrt(2.0)
    x_tan = x0 - 0.03
    cx = x_tan + r_roll
    z_top = d + r_roll * (s2 - 1.0) + 0.03
    xt = cx - r_roll / s2
    zt = z_top - r_roll / s2
    ang_mid = math.radians(202.5)
    xm = cx + r_roll * math.cos(ang_mid)
    zm = z_top + r_roll * math.sin(ang_mid)
    with BuildSketch(Plane.XZ.offset(-y_pos)) as sk:
        with BuildLine():
            Line((-1.5, -1.0), (x0 + d + 1.0, -1.0))
            Line((x0 + d + 1.0, -1.0), (x0 + d, 0.0))
            Line((x0 + d, 0.0), (xt, zt))
            ThreePointArc((xt, zt), (xm, zm), (x_tan, z_top))
            Line((x_tan, z_top), (-1.5, z_top))
            Line((-1.5, z_top), (-1.5, -1.0))
        make_face()
    return sk.sketch.faces()[0]


def _build_unified_smooth_base_outer(h_shelf, h_buttress=LUG_ROOT_H):
    """Build quarter-symmetric nub-free pillowed strap-loop Base exterior (v3.12): pod + seamless flush U-loop
    tapering cleanly from 4.70 mm pod root down to 1.85 mm flush crossbar (R=3.00 outer / R=0.80 slot corner),
    continuous R=0.65 top roll, 0.60 mm Z=0 chamfer + R=0.35 roll, and 1.90 mm x 45-deg + R=1.20 pod strap-entry ramp."""
    pod_raw = _rounded_rect_prism(0.0, ENC_L, Y_MIN, Y_MAX, 0.0, h_shelf, CORNER_R)

    lug_y0 = 0.5 * SLOT_LEN_Y  # 16.30 mm
    xe = CORNER_R + 1.0        # 7.50 mm
    bar_in_x = BAR_OUTER_X + BAR_W_X  # -6.05 mm

    # Unified flush strap U-loop in XY: outer [-9.05, +7.50] x [-1.00, +19.30] w/ R=3.00 outer corner,
    # minus inner strap slot [-6.05, +8.50] x [-2.00, +16.30] w/ R=0.80 slot corner
    wing_w = xe + WING_EXT
    wing_h = Y_MAX + 1.00
    f_outer = Plane.XY * Rectangle(wing_w, wing_h)
    f_outer = fillet([v for v in f_outer.vertices() if v.X < 0.0 and v.Y > 0.0], LUG_OUTER_TIP_R)
    outer_prism = extrude(f_outer.translate((0.5 * (xe - WING_EXT), 0.5 * (Y_MAX - 1.00), 0.0)), amount=h_buttress + 2.0)

    slot_x0, slot_x1 = bar_in_x, xe + 1.00
    slot_y0, slot_y1 = -2.00, lug_y0
    f_slot = Plane.XY * Rectangle(slot_x1 - slot_x0, slot_y1 - slot_y0)
    f_slot = fillet([v for v in f_slot.vertices() if v.X < 0.0 and v.Y > 0.0], SLOT_CORNER_R)
    slot_cut = extrude(f_slot.translate((0.5 * (slot_x0 + slot_x1), 0.5 * (slot_y0 + slot_y1), -0.50)), amount=h_buttress + 3.0)
    wing_prism = outer_prism - slot_cut

    # Height envelope in XZ: ONE single unbroken straight angle (10.2 deg) from pod tangent (CORNER_R, 4.70) to outer tip (-WING_EXT, 1.90) — zero S-curve, zero nubs
    slope = (h_buttress - BAR_H) / (CORNER_R - (-WING_EXT))
    z_far = BAR_H - slope * 1.0
    f_env = Plane.XZ * make_face(Polyline(
        (-WING_EXT - 1.0, -1.0),
        (xe + 1.0, -1.0),
        (xe + 1.0, h_buttress),
        (CORNER_R, h_buttress),
        (-WING_EXT - 1.0, z_far),
        close=True,
    ))
    wing_solid = wing_prism & extrude(f_env, amount=30.0, both=True)

    qbox = Box(0.5 * ENC_L + WING_EXT + 1.0, Y_MAX + 1.0, h_shelf + 2.0, align=(Align.MIN, Align.MIN, Align.MIN)).translate(
        (-WING_EXT - 1.0, 0.0, -1.0)
    )
    q = (pod_raw + wing_solid) & qbox

    # Stage A1: Vertical rail-to-pod inner root fillet (R = 1.40)
    vert_j = [
        e for e, _ in _sharp_edges(q, min_deg=20.0, skip_planes=[("X", 0.5 * ENC_L), ("Y", 0.0), ("Z", 0.0), ("Z", h_shelf)])
        if abs(e.bounding_box().min.X - e.bounding_box().max.X) < 0.05
        and abs(e.bounding_box().min.Y - e.bounding_box().max.Y) < 0.05
    ]
    if vert_j:
        q = fillet(vert_j, radius=WING_ROOT_FILLET_R)

    # Stage A2: Continuous top rail, outer corner & flush crossbar fillet (R = 0.65)
    se_top = _sharp_edges(q, min_deg=8.0, skip_planes=[("X", 0.5 * ENC_L), ("Y", 0.0), ("Z", 0.0), ("Z", h_shelf)])
    if se_top:
        q = fillet([e for e, _ in se_top], radius=WING_TOP_FILLET_R)

    # Stage B: Uniform 0.60 mm x 45-deg support-free Z=0 chamfers
    z0_all = [
        e for e in q.edges()
        if abs(e.bounding_box().min.Z) < 0.03 and abs(e.bounding_box().max.Z) < 0.03
        and not (abs(e.bounding_box().min.X - 0.5 * ENC_L) < 0.03 and abs(e.bounding_box().max.X - 0.5 * ENC_L) < 0.03)
        and not (abs(e.bounding_box().min.Y) < 0.03 and abs(e.bounding_box().max.Y) < 0.03)
    ]
    q = chamfer(z0_all, length=BASE_Z0_CHAMFER)

    # Stage C: Roll all Z=0 chamfer shoulder edges (R = 0.35)
    sh_edges = [
        e for e, _ in _sharp_edges(q, min_deg=15.0, skip_planes=[("X", 0.5 * ENC_L), ("Y", 0.0), ("Z", 0.0), ("Z", h_shelf)])
        if e.bounding_box().max.Z < 2.00
    ]
    if sh_edges:
        q = fillet(sh_edges, radius=BASE_SHOULDER_FILLET_R)
    rem_bc = _sharp_edges(q, min_deg=15.0, skip_planes=[("X", 0.5 * ENC_L), ("Y", 0.0), ("Z", 0.0), ("Z", h_shelf)])
    assert len(rem_bc) == 0, f"Unexpected sharp exterior edges before pod strap ramp: {len(rem_bc)}"

    # Stage D: Deep 1.90 mm x 45-deg + R=1.20 rolled under-case pod strap-entry ramp (cosine blend into 0.60 mm bevel)
    y_sec = [POD_ENTRY_Y_FLAT + (POD_ENTRY_Y_END - POD_ENTRY_Y_FLAT) * i / 10.0 for i in range(11)]
    faces_taper = []
    for yv in y_sec:
        t = (yv - POD_ENTRY_Y_FLAT) / (POD_ENTRY_Y_END - POD_ENTRY_Y_FLAT)
        s = 0.5 * (1.0 + math.cos(math.pi * t))
        dv = 0.54 + (POD_ENTRY_CHAMFER - 0.54) * s
        rv = 0.31 + (POD_ENTRY_ROLL_R - 0.31) * s
        faces_taper.append(_rolled_ramp_face(yv, dv, rv))
    ramp_flat = extrude(_rolled_ramp_face(-0.5, POD_ENTRY_CHAMFER, POD_ENTRY_ROLL_R), amount=POD_ENTRY_Y_FLAT + 0.5, dir=(0, 1, 0))
    ramp_taper = loft(faces_taper, ruled=False)
    q = q - (ramp_flat + ramp_taper)

    rem_d = _sharp_edges(q, min_deg=22.0, skip_planes=[("X", 0.5 * ENC_L), ("Y", 0.0), ("Z", 0.0), ("Z", h_shelf)])
    assert len(rem_d) == 0, f"Unexpected sharp exterior edges after deep strap-entry ramp: {len(rem_d)}"

    half_l = q + q.mirror(Plane.XZ)
    full_base = half_l + half_l.mirror(Plane.YZ.offset(0.5 * ENC_L))

    bar_cx = -BAR_OUTER_X - 0.5 * BAR_W_X  # 7.55 mm
    assert full_base.is_inside((-bar_cx, 0.0, 0.90)), "Left (-X) crossbar missing!"
    assert full_base.is_inside((ENC_L + bar_cx, 0.0, 0.90)), "Right (+X) crossbar missing!"
    assert full_base.is_inside((-bar_cx, 0.0, 1.95)), "Left (-X) crossbar center thinner than expected (~2.17 mm)!"
    assert full_base.is_inside((ENC_L + bar_cx, 0.0, 1.95)), "Right (+X) crossbar center thinner than expected (~2.17 mm)!"
    assert not full_base.is_inside((-bar_cx, 0.0, 2.35)), "Left (-X) crossbar exceeds straight-ramp 2.17 mm center height!"
    assert not full_base.is_inside((ENC_L + bar_cx, 0.0, 2.35)), "Right (+X) crossbar exceeds straight-ramp 2.17 mm center height!"
    assert full_base.is_inside((-6.05, +17.80, 2.25)), "Inner -X/+Y crossbar corner too thin (< 2.25 mm)!"
    assert full_base.is_inside((-6.05, -17.80, 2.25)), "Inner -X/-Y crossbar corner too thin (< 2.25 mm)!"
    assert full_base.is_inside((ENC_L + 6.05, +17.80, 2.25)), "Inner +X/+Y crossbar corner too thin (< 2.25 mm)!"
    assert full_base.is_inside((ENC_L + 6.05, -17.80, 2.25)), "Inner +X/-Y crossbar corner too thin (< 2.25 mm)!"
    assert not full_base.is_inside((-9.15, 18.0, 1.00)), "Protruding -X lug nub should be gone!"
    assert not full_base.is_inside((ENC_L + 9.15, 18.0, 1.00)), "Protruding +X lug nub should be gone!"
    for sx, min_z in ((0.0, 2.50), (-3.50, 2.00), (-bar_cx, 1.50)):
        for sy in (-17.80, +17.80):
            assert full_base.is_inside((sx, sy, min_z)), f"Side rail thin or dropped prematurely at ({sx}, {sy}, {min_z})!"
            assert full_base.is_inside((ENC_L - sx, sy, min_z)), f"Right side rail thin at ({ENC_L - sx}, {sy}, {min_z})!"
    for sx in (-3.00, ENC_L + 3.00):
        for sy in (-15.90, +15.90):
            assert not full_base.is_inside((sx, sy, 1.00)), f"32.60 mm buckle/strap slot blocked at x={sx}, y={sy}!"
    for sx, sy in ((-1.50, -15.50), (-1.50, +15.50), (ENC_L + 1.50, -15.50), (ENC_L + 1.50, +15.50)):
        assert not full_base.is_inside((sx, sy, 1.00)), f"Inner slot clearance blocked at ({sx}, {sy})!"
    assert not full_base.is_inside((+1.40, 0.0, 0.25)), "-X 1.90 mm pod strap-entry bevel missing!"
    assert not full_base.is_inside((ENC_L - 1.40, 0.0, 0.25)), "+X 1.90 mm pod strap-entry bevel missing!"
    assert full_base.is_inside((+2.60, 0.0, 0.25)), "-X pod wall/floor thinned too far past bevel!"
    assert full_base.is_inside((ENC_L - 2.60, 0.0, 0.25)), "+X pod wall/floor thinned too far past bevel!"
    return full_base


def _add_base_internals(base, div_top_z, h_shelf=5.60, dock_side="-Y"):
    """Add flush +Y battery wire corridor, Clamshell Ribbon Dock ('-Y' Bay 1 USB-C spine OR '+Y' Under-C6 SW1-window spine), XIAO C6, USB-C, and SW1."""
    # DIV1 stops cleanly at Y=+12.00 -> full 4.00 mm flush +Y corridor open to floor against perimeter wall
    div1 = PosBox(DIV1_X0, DIV1_X1, CAV_Y0 - 0.1, +12.00, FLOOR_T - 0.10, div_top_z)
    base = base + div1
    assert not base.is_inside((0.5 * (DIV1_X0 + DIV1_X1), +14.00, 2.50)), "Flush +Y battery wire corridor must be open!"

    if dock_side == "+Y":
        # Alternate +Y Under-C6 Switch-Window Ribbon Dock (X=25.20..30.80, Y=+14.50..+16.00 -> aligned to left SW1 wire slot!)
        dock_plinth = PosBox(25.20, 30.80, +14.50, CAV_Y1 + 0.10, FLOOR_T - 0.10, 5.20)
        dock_left_cheek = PosBox(25.20, 26.20, +14.50, CAV_Y1 + 0.10, 5.10, div_top_z)
        dock_right_cheek = PosBox(29.80, 30.80, +14.50, CAV_Y1 + 0.10, 5.10, div_top_z)
        base = base + dock_plinth + dock_left_cheek + dock_right_cheek
        assert base.is_inside((28.00, +15.20, 5.00)), "Base +Y SW1-window ribbon dock bed missing!"
        assert not base.is_inside((28.00, +15.20, 5.70)), "Base +Y SW1-window ribbon dock U-channel blocked!"
        assert not base.is_inside((14.50, -15.80, 2.50)), "Full 32.60 mm LiPo bay must be open on v3.12F!"
        assert base.is_inside((28.00, Y_MAX - 0.50, h_shelf - 0.20)), "Base +Y exterior skin breached!"
    else:
        # Standard -Y Clamshell Book-Spine Ribbon Dock (Bay 1 -Y corner, leaves Y=-15.40..+16.00 = 31.40 mm clear for 30.75 mm LiPo)
        dock_plinth = PosBox(20.20, 25.00, CAV_Y0 - 0.10, -15.40, FLOOR_T - 0.10, 5.20)
        dock_left_cheek = PosBox(20.20, 21.20, CAV_Y0 - 0.10, -15.40, 5.10, div_top_z)
        base = base + dock_plinth + dock_left_cheek
        # Internal -Y fold-alignment index notch (strictly internal edge at Y=CAV_Y0; never pierces outer -Y skin)
        base_fold_notch = PosBox(22.20, 24.00, CAV_Y0 - 0.55, CAV_Y0 + 0.10, h_shelf - 0.55, h_shelf + 0.20)
        base = base - base_fold_notch
        assert base.is_inside((23.00, -16.00, 5.00)), "Base -Y Clamshell Ribbon Dock bed missing!"
        assert not base.is_inside((23.00, -16.00, 5.70)), "Base -Y Clamshell Ribbon Dock U-channel blocked!"
        assert not base.is_inside((14.50, -15.20, 2.50)), "31.40 mm LiPo bay obstructed at -Y!"
        assert base.is_inside((23.10, Y_MIN + 0.50, h_shelf - 0.20)), "Base -Y exterior skin breached by fold notch!"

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

    # v3.11: 1.00 mm drop strictly across middle 2/3 of the XIAO C6 pocket span (-16.60..+4.795 mm)
    # so DIV1 returns to full height (6.20 mm) at Y=+1.23 mm — 3.57 mm BEFORE the north end of the C6 pocket!
    c6_span = XIAO_POCK_Y1 - CAV_Y0
    div_drop_y0 = CAV_Y0 + c6_span / 6.0        # -13.034 mm (3.57 mm full-height south C6 corner post)
    div_drop_y1 = XIAO_POCK_Y1 - c6_span / 6.0  # +1.229 mm (returns to full 6.20 mm height while still beside C6!)
    div_drop_z = div_top_z - 1.00
    base = base - PosBox(DIV1_X0 - 0.05, DIV1_X1 + 0.05, div_drop_y0, div_drop_y1, div_drop_z, div_top_z + 0.50)
    assert base.is_inside((25.50, -14.80, div_top_z - 0.30)), "DIV1 south full-height C6 corner post missing!"
    assert base.is_inside((25.50, +3.00, div_top_z - 0.30)), "DIV1 north full-height C6 corner post missing beside C6!"
    assert base.is_inside((25.50, +9.60, div_top_z - 0.30)), "DIV1 north wall past C6 missing!"
    assert not base.is_inside((25.50, XIAO_CY, div_top_z - 0.50)), "DIV1 middle-2/3 C6 wire saddle drop not cut!"
    assert base.is_inside((25.50, XIAO_CY, div_drop_z - 0.25)), "DIV1 middle-2/3 lower wall missing!"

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


def _add_paddle_and_nub(lid_mated, lid_ceil_z, h_total, paddle_y1=PADDLE_Y1, btn_cy=BTN_CY):
    """Add rounded-far-corner flex-paddle (R=4.00), Option 2 rounded-square tactile moat + 3 grip grooves, and 0.25mm nub."""
    pad_outer = _rounded_rect_prism(
        HINGE_X0 - 4.0, PADDLE_X1 + SLOT_GAP, PADDLE_Y0 - SLOT_GAP, paddle_y1 + SLOT_GAP,
        lid_ceil_z - 0.25, h_total + 0.35, PADDLE_CORNER_R + SLOT_GAP,
    )
    pad_inner = _rounded_rect_prism(
        HINGE_X0 - 4.0, PADDLE_X1, PADDLE_Y0, paddle_y1,
        lid_ceil_z - 0.35, h_total + 0.45, PADDLE_CORNER_R,
    )
    u_slot = (pad_outer - pad_inner).intersect(
        PosBox(HINGE_X0, PADDLE_X1 + SLOT_GAP + 1.0, PADDLE_Y0 - SLOT_GAP - 1.0, paddle_y1 + SLOT_GAP + 1.0, lid_ceil_z - 0.30, h_total + 0.40)
    )
    hinge_relief = PosBox(HINGE_X0 - 0.20, HINGE_X0 + 3.40, PADDLE_Y0, paddle_y1, lid_ceil_z - 0.10, lid_ceil_z + 0.65)

    # Option 2 Bold Rounded-Square Tactile Perimeter (16.40 x 12.60 mm, R=3.60, 1.20 mm moat x 0.50 mm deep -> W_eff <= 1.25)
    moat_out = _rounded_rect_prism(BTN_CX - 8.20, BTN_CX + 8.20, btn_cy - 6.30, btn_cy + 6.30, h_total - 0.50, h_total + 0.25, 3.60)
    moat_in = _rounded_rect_prism(BTN_CX - 7.00, BTN_CX + 7.00, btn_cy - 5.10, btn_cy + 5.10, h_total - 0.55, h_total + 0.35, 2.40)
    tactile_moat = moat_out - moat_in

    # 3 Bold Horizontal Finger-Grip Grooves inside the rounded-square island (1.40 mm wide -> 1.20 mm ribs)
    grip_cuts = None
    for dy in (-2.60, 0.0, +2.60):
        g = extrude(Plane.XY.offset(h_total - 0.50) * SlotOverall(9.20, 1.40), amount=0.75).translate((BTN_CX, btn_cy + dy, 0.0))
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
    cup = cup & PosBox(CAV_X0 + 0.15, CAV_X1 - 0.15, CAV_Y0 + 0.15, CAV_Y1 - 0.15, cup_z0 - 0.5, lid_ceil_z + 0.5)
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


def _add_lid_clamshell_dock(lid_mated, lid_ceil_z, h_shelf):
    """Add -Y Clamshell Book-Spine Ribbon Dock (3.80 mm U-channel at Z=7.95..8.95, 1.75 mm above Base dock) + internal fold-alignment notch."""
    dock_left = PosBox(20.20, 21.20, -16.40, -15.10, 7.95, lid_ceil_z + 0.20)
    dock_right = PosBox(25.00, 26.00, -16.40, -15.10, 7.95, lid_ceil_z + 0.20)
    lid_fold_notch = PosBox(22.20, 24.00, CAV_Y0 - 0.55, CAV_Y0 + 0.10, h_shelf - 0.20, h_shelf + 0.55)
    lid_mated = (lid_mated + dock_left + dock_right) - lid_fold_notch
    assert lid_mated.is_inside((20.70, -15.75, 8.40)), "Lid -Y ribbon dock left cheek missing!"
    assert lid_mated.is_inside((25.50, -15.75, 8.40)), "Lid -Y ribbon dock right cheek missing!"
    assert not lid_mated.is_inside((23.10, -15.75, 8.40)), "Lid -Y ribbon dock U-channel blocked!"
    assert lid_mated.is_inside((23.10, Y_MIN + 0.50, h_shelf + 0.20)), "Lid -Y exterior skin breached by fold notch!"
    return lid_mated


def _add_lid_clamshell_dock_pos_y(lid_mated, lid_ceil_z, h_shelf):
    """Add alternate +Y Under-C6 SW1-Window Ribbon Dock (3.60 mm U-channel at Z=7.95..8.95, 1.75 mm above Base dock)."""
    dock_left = PosBox(25.20, 26.20, +14.60, CAV_Y1 - 0.10, 7.95, lid_ceil_z + 0.20)
    dock_right = PosBox(29.80, 30.80, +14.60, CAV_Y1 - 0.10, 7.95, lid_ceil_z + 0.20)
    lid_mated = lid_mated + dock_left + dock_right
    assert lid_mated.is_inside((25.70, +15.25, 8.40)), "Lid +Y ribbon dock left cheek missing!"
    assert lid_mated.is_inside((30.30, +15.25, 8.40)), "Lid +Y ribbon dock right cheek missing!"
    assert not lid_mated.is_inside((28.00, +15.25, 8.40)), "Lid +Y ribbon dock U-channel blocked!"
    assert lid_mated.is_inside((28.00, Y_MAX - 0.50, h_shelf + 0.20)), "Lid +Y exterior skin breached!"
    return lid_mated


def _add_mic_cup_v312(
    lid_mated, lid_ceil_z, h_total, side_y=-1, mic_cy_abs=7.30,
    hull_clip=None, clr_outer=None, dual=False, tunnel_mode="corner", dock_side="-Y",
):
    """v3.13 INMP441 full 360-deg Ø14.40 mm cup (+0.25 mm taller wall: cup_z0 = 7.25 mm), seal ring, & tunnel ('corner' | 'down_out' | 'front')."""
    mic_cy = float(side_y) * float(mic_cy_abs)
    r_in = 0.5 * MIC_CUP_ID
    r_out = r_in + MIC_WALL
    cup_z0 = lid_ceil_z - 1.70  # 7.25 mm (0.95 mm rim above seal_z0 = 8.20 mm; 1.29 mm clear above 5.96 mm LiPo)
    cup = (
        Cylinder(radius=r_out, height=(lid_ceil_z - cup_z0) + 0.20, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((MIC_CX, mic_cy, cup_z0))
        - Cylinder(radius=r_in, height=(lid_ceil_z - cup_z0) + 0.40, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((MIC_CX, mic_cy, cup_z0 - 0.20))
    )
    cup = cup & PosBox(CAV_X0 + 0.15, CAV_X1 - 0.15, CAV_Y0 + 0.15, CAV_Y1 - 0.10, cup_z0 - 0.5, lid_ceil_z + 0.5)

    seal_z0 = lid_ceil_z - 0.75  # 8.20 mm untouched acoustic seal ring
    seal_ring = (
        Cylinder(radius=3.00, height=(lid_ceil_z + 0.15) - seal_z0, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((MIC_CX, mic_cy, seal_z0))
        - Cylinder(radius=1.50, height=(lid_ceil_z + 0.30) - seal_z0 + 0.15, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((MIC_CX, mic_cy, seal_z0 - 0.15))
    )
    lid_mated = lid_mated + cup + seal_ring

    def _assert_360_mic_cup(solid):
        for deg in range(0, 360, 30):
            rad = math.radians(deg)
            assert solid.is_inside((MIC_CX + 7.60 * math.cos(rad), mic_cy + 7.60 * math.sin(rad), cup_z0 + 0.10)), (
                f"v3.13 360-deg cup rim broken at side_y={side_y}, mode={tunnel_mode}, deg={deg}!"
            )
        assert not solid.is_inside((MIC_CX + 7.60, mic_cy, cup_z0 - 0.10)), (
            f"v3.13 cup extends below cup_z0={cup_z0:.2f} (LiPo headroom)!"
        )
        disc = Cylinder(
            radius=7.15,
            height=(seal_z0 - 0.02) - cup_z0,
            align=(Align.CENTER, Align.CENTER, Align.MIN),
        ).translate((MIC_CX, mic_cy, cup_z0))
        inter = solid.intersect(disc)
        vol = sum(s.volume for s in inter.solids()) if inter and hasattr(inter, "solids") and len(inter.solids()) > 0 else 0.0
        assert vol == 0.0, f"v3.13 Ø14.30 mm disc collision inside pocket (side_y={side_y}, mode={tunnel_mode}): {vol:.6f} mm^3"

    if tunnel_mode == "front":
        # D3 Front-Facing Ambient: direct vertical Ø2.80 mm bore + 45-deg exterior countersink (0 overhangs!)
        bore = Cylinder(
            radius=1.40,
            height=(h_total + 0.40) - (seal_z0 - 0.20),
            align=(Align.CENTER, Align.CENTER, Align.MIN),
        ).translate((MIC_CX, mic_cy, seal_z0 - 0.20))
        csink = loft([
            Plane.XY.offset(h_total + 0.02) * Circle(2.10),
            Plane.XY.offset(h_total - 0.70) * Circle(1.40),
        ]).translate((MIC_CX, mic_cy, 0.0))
        lid_mated = lid_mated - bore - csink
        for z in (seal_z0 - 0.10, lid_ceil_z + 0.05, h_total - 0.20):
            assert not lid_mated.is_inside((MIC_CX, mic_cy, z)), (
                f"v3.13D3 front bore blocked at ({MIC_CX:.2f}, {mic_cy:.2f}, {z:.2f})!"
            )
        assert not lid_mated.is_inside((MIC_CX + 1.75, mic_cy, h_total - 0.10)), "v3.13D3 front countersink missing!"
        assert lid_mated.is_inside((MIC_CX + 2.20, mic_cy, seal_z0 + 0.30)), "v3.13D3 seal ring damaged!"
        _assert_360_mic_cup(lid_mated)
        return lid_mated

    if tunnel_mode == "down_out":
        # D2 Down & Outboard: aims ~28.5 deg outboard from straight down (+Y) -> 40.0 mm baseline vs MK1
        tx_end, ty_end = 20.00, float(side_y) * 19.30
        duct_amt = 16.50
        rib_len = 14.50
        roof_s_pts = (0.0, 4.0, 7.5, 9.5)
    else:
        # D1 / Single Corner: classic 45-deg corner snorkel -> 34.8 mm baseline vs MK1
        tx_end, ty_end = 1.90, float(side_y) * 17.40
        duct_amt = 19.00
        rib_len = 16.80
        roof_s_pts = (0.0, 4.0, 8.0, 11.5)

    dx = tx_end - MIC_CX
    dy = ty_end - mic_cy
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
        amount=duct_amt,
        dir=(1, 0, 0),
    ).rotate(Axis.Z, angle_deg).translate((MIC_CX, mic_cy, 0.0))

    rib = PosBox(0.0, rib_len, -2.30, +2.30, seal_z0, lid_ceil_z + 0.20).rotate(Axis.Z, angle_deg).translate((MIC_CX, mic_cy, 0.0))
    if hull_clip is not None:
        rib = rib & hull_clip
    else:
        rib = rib & PosBox(CAV_X0 + 0.15, CAV_X1 - 0.15, CAV_Y0 + 0.15, CAV_Y1 - 0.15, seal_z0 - 0.10, lid_ceil_z + 0.25)
    lid_mated = lid_mated + rib
    if clr_outer is not None:
        lid_mated = lid_mated - clr_outer
    lid_mated = lid_mated - port_plenum - duct

    for ox, oy in ((0.0, 0.0), (1.0, 0.0), (-1.0, 0.0), (0.0, 1.0), (0.0, -1.0)):
        for z in (seal_z0 - 0.05, seal_z0 + 0.25, lid_ceil_z + 0.25):
            assert not lid_mated.is_inside((MIC_CX + ox, mic_cy + oy, z)), (
                f"v3.12 mic (side_y={side_y}, mode={tunnel_mode}) port blocked at ({MIC_CX + ox:.2f}, {mic_cy + oy:.2f}, {z:.2f})!"
            )
    s_steps = int(round((dist + 1.5) / 0.5))
    for si in range(0, s_steps):
        s = si * 0.5
        for z in (lid_ceil_z + 0.25, lid_ceil_z + 0.65):
            assert not lid_mated.is_inside((MIC_CX + ux * s, mic_cy + uy * s, z)), (
                f"v3.12 tunnel (side_y={side_y}, mode={tunnel_mode}) blocked at s={s:.1f}, z={z:.2f}!"
            )
    for s in (2.5, 5.0, 8.0, 10.0):
        assert lid_mated.is_inside((MIC_CX + ux * s, mic_cy + uy * s, seal_z0 + 0.20)), (
            f"v3.12 tunnel floor leak (side_y={side_y}, mode={tunnel_mode}) at s={s:.1f}!"
        )
    for s in roof_s_pts:
        assert lid_mated.is_inside((MIC_CX + ux * s, mic_cy + uy * s, h_total - 0.30)), (
            f"v3.13 roof missing (side_y={side_y}, mode={tunnel_mode}) at s={s:.1f}!"
        )
    _assert_360_mic_cup(lid_mated)
    return lid_mated


def build_v301_pebble():
    """Ultra-Slim Polar Soap-Bar v3.0.1 (48.8 x 38.6 x 8.90 mm, No-Mic)."""
    h_shelf, h_usb_wall = 3.80, 5.60
    lid_ceil_z = h_shelf + TONGUE_H + 0.15  # 7.15
    h_total = lid_ceil_z + ROOF_T           # 8.90

    base_outer = _build_unified_smooth_base_outer(h_shelf=h_shelf, h_buttress=3.45)
    base_raw = base_outer - PosBox(CAV_X0, CAV_X1, CAV_Y0, CAV_Y1, FLOOR_T, h_shelf + 1.0)

    hull = _build_pebble_hull(h_total) - PosBox(CAV_X0, CAV_X1, CAV_Y0, CAV_Y1, FLOOR_T, lid_ceil_z)
    deb1 = extrude(Plane.XY.offset(h_total - 0.40) * Text("ARMORY", font_size=5.6, font_style=FontStyle.BOLD, align=(Align.CENTER, Align.CENTER)), amount=0.60).translate((24.4, -6.0, 0.0))
    deb2 = extrude(Plane.XY.offset(h_total - 0.40) * Text("v3.2", font_size=5.0, font_style=FontStyle.BOLD, align=(Align.CENTER, Align.CENTER)), amount=0.60).translate((24.4, -12.4, 0.0))
    hull = hull - deb1 - deb2

    split_lower = PosBox(-10.0, ENC_L + 10.0, CAV_Y0, 30.0, -5.0, h_shelf) + PosBox(-10.0, ENC_L + 10.0, -30.0, CAV_Y0, -5.0, h_usb_wall)
    lid_raw = hull - split_lower

    tongue, clr_outer, snaps_spec = _build_tongue_and_clr(h_shelf)
    base = base_raw + tongue
    base, xiao_spec = _add_base_internals(base, div_top_z=5.80)

    lid_mated = _add_paddle_and_nub(lid_raw - clr_outer, lid_ceil_z, h_total)
    lid_print = lid_mated.rotate(Axis.Y, 180.0).translate((ENC_L, 0.0, h_total))
    return base, lid_mated, lid_print, snaps_spec, xiao_spec, h_total


def build_v31_pebble():
    """Polar Soap-Bar v3.12 (+Mic Flush Strap-Wing Base + -Y Clamshell Single & Dual-Mic Lids)."""
    h_shelf = 5.60
    lid_ceil_z = h_shelf + TONGUE_H + 0.15  # 8.95
    h_total = lid_ceil_z + ROOF_T           # 10.70

    base_outer = _build_unified_smooth_base_outer(h_shelf=h_shelf, h_buttress=WING_BUTT_H)
    base_raw = base_outer - PosBox(CAV_X0, CAV_X1, CAV_Y0, CAV_Y1, FLOOR_T, h_shelf + 1.0)

    hull_solid = _build_pebble_hull(h_total)
    hull = hull_solid - PosBox(CAV_X0, CAV_X1, CAV_Y0, CAV_Y1, FLOOR_T, lid_ceil_z)
    lid_raw = hull - PosBox(-10.0, ENC_L + 10.0, -30.0, 30.0, -5.0, h_shelf)

    tongue, clr_outer, snaps_spec = _build_tongue_and_clr(h_shelf)
    # Simulated Saturday 1-notch Base (A1 +Y corner notch ONLY) for drop-in validation
    ang_sat = math.degrees(math.atan2(17.40 - abs(MIC_CY), 1.90 - MIC_CX))
    notch_sat = (
        PosBox(8.00, 19.50, -2.80, +2.80, lid_ceil_z - 1.35, h_shelf + TONGUE_H + 0.40)
        .rotate(Axis.Z, ang_sat)
        .translate((MIC_CX, abs(MIC_CY), 0.0))
    )
    base_sat, _ = _add_base_internals(base_raw + (tongue - notch_sat), div_top_z=6.20, h_shelf=h_shelf)

    # Symmetric 45-deg -X/+Y (A1) & -X/-Y (A2) corner tongue notches (>6.5 mm clear of -X snap tab)
    for sy, mcy_abs in ((+1, MIC_CY_DUAL), (-1, abs(MIC_CY))):
        ang_sy = math.degrees(math.atan2(sy * 17.40 - sy * mcy_abs, 1.90 - MIC_CX))
        corner_notch = (
            PosBox(8.00, 19.50, -3.40, +3.40, lid_ceil_z - 1.35, h_shelf + TONGUE_H + 0.40)
            .rotate(Axis.Z, ang_sy)
            .translate((MIC_CX, sy * mcy_abs, 0.0))
        )
        tongue = tongue - corner_notch

    # D2 +Y tongue registration notch for Down-and-Outboard MK2 tunnel (~X=15.20..22.40; +Y has zero snap tabs)
    d2_notch = PosBox(15.20, 22.40, CAV_Y1 - 0.10, CAV_Y1 + TONGUE_T + 0.30, lid_ceil_z - 1.35, h_shelf + TONGUE_H + 0.40)
    tongue_std = tongue - d2_notch

    # v3.12F (+Y Under-C6 SW1-window spine): open 6.0 mm flat wire fold saddle across +Y tongue (X=25.00..31.00 -> Z=6.20 flush w/ Base dock cheeks)
    pos_y_fold_saddle = PosBox(25.00, 31.00, CAV_Y1 - 0.10, CAV_Y1 + TONGUE_T + 0.30, 6.20, h_shelf + TONGUE_H + 0.40)
    tongue_flip = tongue_std - pos_y_fold_saddle

    for cx in (CAV_X0 + 0.50, CAV_X1 - 0.50):
        for cy in (CAV_Y0 + 0.50, CAV_Y1 - 0.50):
            assert not (base_raw + tongue_std).is_inside((cx, cy, FLOOR_T + 0.50)), f"Cavity obstructed at ({cx}, {cy})!"

    base_std, xiao_spec = _add_base_internals(base_raw + tongue_std, div_top_z=6.20, h_shelf=h_shelf, dock_side="-Y")
    base_flip, xiao_spec_f = _add_base_internals(base_raw + tongue_flip, div_top_z=6.20, h_shelf=h_shelf, dock_side="+Y")

    lid_base = lid_raw - clr_outer
    clr_groove = clr_outer - PosBox(CAV_X0 + 0.05, CAV_X1 - 0.05, CAV_Y0 - 0.50, CAV_Y1 - 0.05, h_shelf - 0.20, h_shelf + TONGUE_H + 0.30)
    # Keep D2 (+Y) tunnel floor sealed across d2_notch while clearing all solid tongue walls (0.000 mm^3 collision)
    clr_groove_d2 = clr_groove - d2_notch
    # Full-XIAO +0.75 mm ceiling pocket kept clear of -Y dock (Y >= -14.80)
    c6_pocket = _rounded_rect_prism(22.40, 42.60, -14.80, -1.60, lid_ceil_z - 0.15, lid_ceil_z + 0.75, 2.00)

    def _finish_single_lid(rev_tag="v3.13", dock_side="-Y"):
        tx, y_armory, y_rev, s1, s2 = 12.2, +5.2, +10.8, 4.2, 3.8
        d1 = (
            extrude(Plane.XY.offset(h_total - 0.40) * Text("ARMORY", font_size=s1, font_style=FontStyle.BOLD, align=(Align.CENTER, Align.CENTER)), amount=0.60)
            .rotate(Axis.Z, 180.0)
            .translate((tx, y_armory, 0.0))
        )
        d2 = (
            extrude(Plane.XY.offset(h_total - 0.40) * Text(rev_tag, font_size=s2, font_style=FontStyle.BOLD, align=(Align.CENTER, Align.CENTER)), amount=0.60)
            .rotate(Axis.Z, 180.0)
            .translate((tx, y_rev, 0.0))
        )
        p_y1, b_cy = (+14.00, +6.40) if dock_side == "+Y" else (PADDLE_Y1, BTN_CY)
        lm = _add_paddle_and_nub(lid_base - d1 - d2 - c6_pocket, lid_ceil_z, h_total, paddle_y1=p_y1, btn_cy=b_cy)
        if dock_side == "+Y":
            lm = _add_lid_clamshell_dock_pos_y(lm, lid_ceil_z, h_shelf)
        else:
            lm = _add_lid_clamshell_dock(lm, lid_ceil_z, h_shelf)
        lm = _add_mic_cup_v312(
            lm, lid_ceil_z, h_total, side_y=-1, mic_cy_abs=abs(MIC_CY),
            hull_clip=hull_solid, clr_outer=clr_groove, dual=False, tunnel_mode="corner", dock_side=dock_side,
        )
        for px in (24.5, 32.0, 40.5):
            for py in (-14.0, -8.0, -2.6):
                assert not lm.is_inside((px, py, lid_ceil_z + 0.70)), f"{rev_tag} C6 pocket shallow at ({px},{py})!"
                for pz in (lid_ceil_z + 0.80, h_total - 0.10):
                    assert lm.is_inside((px, py, pz)), f"{rev_tag} C6 pocket roof thin at ({px},{py},{pz})!"
        for ty in (y_armory, y_rev):
            for pz in (lid_ceil_z + 0.20, h_total - 0.55):
                assert lm.is_inside((tx, ty, pz)), f"{rev_tag} roof backing < 1.20 mm under text at ({tx},{ty},{pz})!"
        assert lm.is_inside((SW_CX, SW_CY, 6.60)), f"{rev_tag} plunger stalk tip missing!"
        assert not lm.is_inside((SW_CX, SW_CY, 6.52)), f"{rev_tag} plunger stalk extends below Z=6.56!"
        lp = lm.rotate(Axis.Y, 180.0).translate((ENC_L, 0.0, h_total))
        return lm, lp

    def _finish_dual_lid(rev_tag="v3.13D1", mk2_tunnel_mode="corner", dock_side="-Y"):
        # Center roof band strictly between the two diagonal tunnels (|Y| <= 4.2, X=12.2) -> 1.35 mm solid backing
        tx, y_armory, y_rev, s1, s2 = 12.2, -2.1, +2.2, 3.6, 3.0
        d1 = (
            extrude(Plane.XY.offset(h_total - 0.40) * Text("ARMORY", font_size=s1, font_style=FontStyle.BOLD, align=(Align.CENTER, Align.CENTER)), amount=0.60)
            .rotate(Axis.Z, 180.0)
            .translate((tx, y_armory, 0.0))
        )
        d2 = (
            extrude(Plane.XY.offset(h_total - 0.40) * Text(rev_tag, font_size=s2, font_style=FontStyle.BOLD, align=(Align.CENTER, Align.CENTER)), amount=0.60)
            .rotate(Axis.Z, 180.0)
            .translate((tx, y_rev, 0.0))
        )
        p_y1, b_cy = (+14.00, +6.40) if dock_side == "+Y" else (PADDLE_Y1, BTN_CY)
        lm = _add_paddle_and_nub(lid_base - d1 - d2 - c6_pocket, lid_ceil_z, h_total, paddle_y1=p_y1, btn_cy=b_cy)
        if dock_side == "+Y":
            lm = _add_lid_clamshell_dock_pos_y(lm, lid_ceil_z, h_shelf)
        else:
            lm = _add_lid_clamshell_dock(lm, lid_ceil_z, h_shelf)
        lm = _add_mic_cup_v312(
            lm, lid_ceil_z, h_total, side_y=-1, mic_cy_abs=MIC_CY_DUAL,
            hull_clip=hull_solid, clr_outer=clr_groove, dual=True, tunnel_mode="corner", dock_side=dock_side,
        )
        clr_mk2 = clr_groove_d2 if mk2_tunnel_mode == "down_out" else clr_groove
        lm = _add_mic_cup_v312(
            lm, lid_ceil_z, h_total, side_y=+1, mic_cy_abs=MIC_CY_DUAL,
            hull_clip=hull_solid, clr_outer=clr_mk2, dual=True, tunnel_mode=mk2_tunnel_mode, dock_side=dock_side,
        )
        assert lm.is_inside((12.50, 0.0, 7.35)), f"{rev_tag} 1.40 mm center septum (-X) missing!"
        assert lm.is_inside((15.80, 0.0, 7.35)), f"{rev_tag} 1.40 mm center septum (+X) missing!"
        for ty in (y_armory, y_rev):
            for pz in (lid_ceil_z + 0.15, h_total - 0.55):
                assert lm.is_inside((tx, ty, pz)), f"{rev_tag} roof backing < 1.20 mm under text at ({tx},{ty},{pz})!"
        assert lm.is_inside((SW_CX, SW_CY, 6.60)), f"{rev_tag} plunger stalk tip missing!"
        assert not lm.is_inside((PADDLE_X1 + 0.5 * SLOT_GAP, +7.4, 9.50)), f"{rev_tag} +X U-slot bridged!"
        assert lm.is_inside((HINGE_X0 - 0.40, +7.4, 9.50)), f"{rev_tag} paddle hinge wall breached!"
        lp = lm.rotate(Axis.Y, 180.0).translate((ENC_L, 0.0, h_total))
        return lm, lp

    lids = {
        "v313_single": _finish_single_lid("v3.13", "-Y"),
        "v313_d1": _finish_dual_lid("v3.13D1", "corner", "-Y"),
        "v313_d2": _finish_dual_lid("v3.13D2", "down_out", "-Y"),
        "v313_d3": _finish_dual_lid("v3.13D3", "front", "-Y"),
        "v313f_single": _finish_single_lid("v3.13F", "+Y"),
        "v313f_d1": _finish_dual_lid("v3.13F1", "corner", "+Y"),
        "v313f_d2": _finish_dual_lid("v3.13F2", "down_out", "+Y"),
        "v313f_d3": _finish_dual_lid("v3.13F3", "front", "+Y"),
    }
    return base_std, base_flip, lids, snaps_spec, xiao_spec, xiao_spec_f, h_total


def _wire_routes_3d(z_wire, with_mic=False, dual_mic=False, dock_side="-Y"):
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
        mcy = -MIC_CY_DUAL if dual_mic else -abs(MIC_CY)
        for idx, (net, col, dock_x_neg, dock_x_pos, xpin) in enumerate([
            ("MIC_PWR_D5", "#ef4444", 21.6, 26.6, XIAO_PLACED["pins"]["D5"]),
            ("MIC_GND", "#1f2937", 22.3, 27.3, XIAO_PLACED["pins"]["GND"]),
            ("MIC_SCK_D2", "#8b5cf6", 23.0, 28.0, XIAO_PLACED["pins"]["D2"]),
            ("MIC_WS_D3", "#10b981", 23.7, 28.7, XIAO_PLACED["pins"]["D3"]),
            ("MIC_SD_D4", "#f59e0b", 24.4, 29.4, XIAO_PLACED["pins"]["D4"]),
        ]):
            if dock_side == "+Y":
                # Under-C6 -> left SW1 drop-in slot (X=30.2, Y=5.3) -> +Y dock (X=26.6..29.4, Y=15.2) -> over 360-deg rim (Z=6.75) -> Lid
                target_y = +MIC_CY_DUAL if dual_mic else mcy
                pts = [
                    [xpin[0], xpin[1], 3.00],
                    [30.2, 2.5, 3.00],
                    [30.2, 6.2, 5.40],
                    [dock_x_pos, 15.2, 5.75],
                    [dock_x_pos, 15.2, 8.35],
                    [23.5, target_y, 6.75],
                    [MIC_CX + 3.2, target_y, 6.75],
                ]
            else:
                pts = [
                    [xpin[0], xpin[1], z_wire],
                    [26.6, -11.5 + idx * 0.6, z_wire],
                    [dock_x_neg, -11.5 + idx * 0.6, z_wire],
                    [dock_x_neg, -16.0, 5.75],
                    [dock_x_neg, -16.0, 8.35],
                    [dock_x_neg, -14.8, 6.75],
                    [MIC_CX + 3.2, mcy - 1.5 + idx * 0.7, 6.75],
                ]
            routes.append({"net": net, "color": col, "points": pts})
            if dual_mic:
                x_slot = 14.8 + idx * 0.45
                routes.append({
                    "net": f"{net}_MK2",
                    "color": col,
                    "points": [
                        [x_slot, mcy + 2.0, 6.75],
                        [x_slot, 0.0, 6.75],
                        [x_slot, +MIC_CY_DUAL - 2.0, 6.75],
                    ],
                })
    return routes


def _write_spec_json(path, title, h_total, comb_z, req_z, z_wire, snaps_spec, xiao_spec, with_mic=False, dual_mic=False, dock_side="-Y"):
    xs = dict(xiao_spec)
    xs["name"] = "Seeed_XIAO_ESP32_C6"
    xs["pcb_top_z"] = round(FLOOR_T + float(C6["pier_height_mm"]) + 1.27, 4)
    xs.pop("aligned_vias", None)
    if "trap_probes" in xs and "lateral_wall_probes" in xs["trap_probes"]:
        lwp = [list(pt) for pt in xs["trap_probes"]["lateral_wall_probes"]]
        for pt in lwp:
            if pt[0] < XIAO_BX0:
                pt[2] = 4.95  # DIV1 middle 2/3 drops to Z=5.20 mm; verify lateral XIAO trap below saddle
        lwp.append([25.6, -14.8, 5.6])  # Verify full-height south C6 pocket corner post
        lwp.append([25.6, +3.0, 5.6])   # Verify full-height north C6 pocket corner post (before +4.795 mm end)
        xs["trap_probes"] = dict(xs["trap_probes"], lateral_wall_probes=lwp)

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
            {"name": "D5",  "x": XIAO_PLACED["pins"]["D5"][0],  "y": XIAO_PLACED["pins"]["D5"][1],  "net": "MIC_PWR_D5"},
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
        "comb_zoom_box": [20.0, 47.4, -19.0, 19.0],
        "z_budget": {"required_stack_mm": req_z, "max_excess_mm": 1.60},
        "xy_compactness_exempt": True,
        "components": components,
        "pcb_supports": [xs],
        "lid_snaps": snaps_spec,
        "chip_pockets": [
            {"name": "LP502030_LiPo_Bay", "min": [5.2, -14.8, 2.0], "max": [23.9, 14.8, 5.2]},
            {"name": "XIAO_C6_Airgap",    "min": [27.9, -15.0, 5.2], "max": [42.4, 3.6, 6.8]},
        ],
        "wire_routes_3d": _wire_routes_3d(z_wire, with_mic=with_mic, dual_mic=dual_mic, dock_side=dock_side),
        "pins": pins,
    }
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fp:
        json.dump(spec, fp, indent=2)


def main():
    os.makedirs(MODELS_DIR, exist_ok=True)

    b_std, b_flip, lids, sn312, xs312, xs312_f, h312 = build_v31_pebble()

    checks = [
        ("v3.13 Base + Single-Mic Lid", b_std, lids["v313_single"][0]),
        ("v3.13 Base + D1 Down-Ctr Lid", b_std, lids["v313_d1"][0]),
        ("v3.13 Base + D2 Down-Out Lid", b_std, lids["v313_d2"][0]),
        ("v3.13 Base + D3 Front Lid", b_std, lids["v313_d3"][0]),
        ("v3.13F Base + Single-Mic Lid", b_flip, lids["v313f_single"][0]),
        ("v3.13F Base + D1 Down-Ctr Lid", b_flip, lids["v313f_d1"][0]),
        ("v3.13F Base + D2 Down-Out Lid", b_flip, lids["v313f_d2"][0]),
        ("v3.13F Base + D3 Front Lid", b_flip, lids["v313f_d3"][0]),
    ]
    for lbl, b, lm in checks:
        inter = b.intersect(lm)
        vol = sum(s.volume for s in inter.solids()) if inter and hasattr(inter, "solids") and len(inter.solids()) > 0 else 0.0
        print(f"Mated check [{lbl}]: {vol:.6f} mm^3")
        assert vol < 0.15, f"Mated collision in {lbl}: {vol:.4f} mm^3"

    stale_files = (
        "armoryclicker_v311_base.step",
        "armoryclicker_v311_lid.step",
        "armoryclicker_v312_lid_dual.step",
        "armoryclicker_v312_base.step",
        "armoryclicker_v312_lid_single.step",
        "armoryclicker_v312_lid_d1_down_ctr.step",
        "armoryclicker_v312_lid_d2_down_out.step",
        "armoryclicker_v312_lid_d3_front.step",
        "armoryclicker_v312f_base.step",
        "armoryclicker_v312f_lid_single.step",
        "armoryclicker_v312f_lid_d1_down_ctr.step",
        "armoryclicker_v312f_lid_d2_down_out.step",
        "armoryclicker_v312f_lid_d3_front.step",
    )
    for stale in stale_files:
        sp = os.path.join(MODELS_DIR, stale)
        if os.path.exists(sp):
            os.remove(sp)
            print(f"  - removed stale {stale}")

    exports = [
        ("armoryclicker_v313_base.step", b_std),
        ("armoryclicker_v313_lid_single.step", lids["v313_single"][1]),
        ("armoryclicker_v313_lid_d1_down_ctr.step", lids["v313_d1"][1]),
        ("armoryclicker_v313_lid_d2_down_out.step", lids["v313_d2"][1]),
        ("armoryclicker_v313_lid_d3_front.step", lids["v313_d3"][1]),
        ("armoryclicker_v313f_base.step", b_flip),
        ("armoryclicker_v313f_lid_single.step", lids["v313f_single"][1]),
        ("armoryclicker_v313f_lid_d1_down_ctr.step", lids["v313f_d1"][1]),
        ("armoryclicker_v313f_lid_d2_down_out.step", lids["v313f_d2"][1]),
        ("armoryclicker_v313f_lid_d3_front.step", lids["v313f_d3"][1]),
    ]
    for fn, part in exports:
        p = os.path.join(MODELS_DIR, fn)
        export_step(part, p)
        print(f"  - {fn} ({os.path.getsize(p):,} bytes)")

    _write_spec_json(os.path.join(SCRATCH_DIR, "armoryclicker_spec_v313_single.json"), "ArmoryClicker v3.13 -Y Clamshell Single-Mic (66.9 x 38.6 x 10.7 mm)", h312, 4.90, 9.50, 6.45, sn312, xs312, with_mic=True, dual_mic=False, dock_side="-Y")
    _write_spec_json(os.path.join(SCRATCH_DIR, "armoryclicker_spec_v313_dual.json"), "ArmoryClicker v3.13 -Y Clamshell Dual-Mic (66.9 x 38.6 x 10.7 mm)", h312, 4.90, 9.50, 6.45, sn312, xs312, with_mic=True, dual_mic=True, dock_side="-Y")
    _write_spec_json(os.path.join(SCRATCH_DIR, "armoryclicker_spec_v313f_single.json"), "ArmoryClicker v3.13F +Y Under-C6 Clamshell Single-Mic (66.9 x 38.6 x 10.7 mm)", h312, 4.90, 9.50, 6.45, sn312, xs312_f, with_mic=True, dual_mic=False, dock_side="+Y")
    _write_spec_json(os.path.join(SCRATCH_DIR, "armoryclicker_spec_v313f_dual.json"), "ArmoryClicker v3.13F +Y Under-C6 Clamshell Dual-Mic (66.9 x 38.6 x 10.7 mm)", h312, 4.90, 9.50, 6.45, sn312, xs312_f, with_mic=True, dual_mic=True, dock_side="+Y")


if __name__ == "__main__":
    main()
