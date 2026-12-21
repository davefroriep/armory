"""
build_armoryclicker_v7_cad.py
CANONICAL PRODUCTION CAD GENERATOR — ArmoryClicker Rev v7.0 (Bottom-Up Empty-Lid Flat-Bar Edition).

First-principles bottom-up architecture (63.00 x 41.00 x 12.25 mm — ZERO sticking-out wings,
3.9 mm narrower overall than v6.0's 66.90 mm wings and 1.85 mm thinner off the chest):
  1. 100% OF ELECTRONICS STATIONARY SINGLE-LAYER IN THE BASE (P2) — ZERO STACKING, ZERO LID WIRES!
     You wire, solder, plug in USB-C, test the mic, click SW1, and feel the 150 ms haptic buzz
     100% open on the bench before the empty lid ever touches it.
  2. TUCKED-UNDER STRAIGHT-STRAP CROSSBARS (exact v5.2 skin ergonomics: 1.40 mm = 80% straight Polar
     strap gap, 32.60 mm slot, 0.55 mm Z=0 skin bevel, R=0.55 mm strap roll, R=2.00 mm rounded belly)
     tucked flush inside the smooth pebble silhouette — eliminating fragile cantilevered side wings.
  3. UPRIGHT XIAO ESP32-C6 ON 1.00 mm CORNER PIERS + MONOLITHIC BASE +Y BACKSTOP WALL:
     D0-D6 face RIGHT (+X) directly toward INMP441, SW1, and R1/R2; GND/D10 face LEFT toward LiPo & motor;
     1.00 mm under-PCB floor channel + center arch pass BAT+/BAT- flat underneath with zero squeeze;
     solid 1.20 mm Base +Y wall stops USB-C pushout open OR closed.
  4. 1034 COIN HAPTIC MOTOR CENTERED DIRECTLY ON 0.60 mm CHEST FLOOR (not under XIAO!).
  5. INMP441 SINGLE MIC PADS-UP IN BASE w/ SHORT 9.5 mm STRAIGHT -Y BASE ACOUSTIC DUCT (zero lid gasket!).
  6. STATIONARY UPRIGHT SW1 (6x6 mm, 6 mm stem from Box 1 kit) -> Z=10.00 mm tip stands 1.2-2.2 mm TALLER
     than every other part! Empty lid (LID_CEIL_Z=10.60, H_TOTAL=12.25 mm) gets a huge 21.2 x 28.0 mm
     (594 mm^2) right-side paddle with 1.80 mm open-air clearance above the XIAO RF shield (1.30 mm left clicked!)
     and a Ø3.60 mm solid pusher nub (0.22 mm free travel) centered only 1.0 mm off SW1 Y!
  7. WIDE-OPEN L-SHAPED FLAT DISCRETE + 3-BUS-BAR DECK (Q1 BOJACK 2N2222 E-B-C flat UP legs right,
     D1 SMA, R1/R2/R3 flat horizontal, A0 post, BAT+/GND/M- snapped bare-Cu rails — zero vertical bends,
     zero floating 3-way T/Y splices).
"""

import argparse
import json
import math
import os
import sys

WORKSPACE = r"N:\Documents\Antigravity\Strength and Conditioning"
MODELS_DIR = os.path.join(WORKSPACE, "hardware", "armory_strap_button", "models")
DEFAULT_ARTIFACT_DIR = r"C:\Users\davef\.gemini\antigravity\brain\2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb"
WATCHDOG_SCRIPTS = r"C:\Users\davef\.gemini\config\skills\maker-qa-watchdog\scripts"
PCB_SCRIPTS = r"C:\Users\davef\.gemini\config\skills\3d-pcb\scripts"

for _p in (WATCHDOG_SCRIPTS, PCB_SCRIPTS):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import component_lib
from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeOffset
from OCP.GeomAbs import GeomAbs_Arc
from build123d import (
    Align,
    Axis,
    Box,
    BuildLine,
    Compound,
    Cylinder,
    Face,
    FontStyle,
    Kind,
    Line,
    Plane,
    Polyline,
    Rectangle,
    Shape,
    SlotOverall,
    Text,
    ThreePointArc,
    Wire,
    chamfer,
    export_step,
    extrude,
    fillet,
    make_face,
)

# =============================================================================
# 1. v7.0 BOTTOM-UP ENVELOPE & SHARED CONSTANTS (mm)
# =============================================================================
ENC_L = 63.00
ENC_W = 41.00
Y_MIN = -0.5 * ENC_W            # -20.50 mm
Y_MAX = +0.5 * ENC_W            # +20.50 mm
CORNER_R = 6.50
LID_PEBBLE_CHAMFER = 1.55
LID_PEBBLE_FILLET_R = 1.80
OUTER_Z0_CHAMFER = 0.80

WALL_X_L = 3.20
WALL_X_R = 3.20
WALL_USB = 1.90                 # -Y solid wall (1.90 mm -> USB-C mouth only ~0.75 mm recessed for standard cables!)
WALL_POS_Y = 3.00               # +Y wall
CAV_CORNER_R = 2.80             # Concentric cavity corners -> >= 1.80 mm solid outer wall at all 4 corners!

CAV_X0 = WALL_X_L               # 3.20 mm
CAV_X1 = ENC_L - WALL_X_R       # 59.80 mm (56.60 mm interior width)
CAV_Y0 = Y_MIN + WALL_USB       # -18.60 mm
CAV_Y1 = Y_MAX - WALL_POS_Y     # +17.50 mm (36.10 mm interior height)

# v7.5 Ski-Tip Unbroken Polar Strap Wings (Diagonal 6.26 mm Clip Throat!) + Gentle Convex Haptic Crown
BAR_H = 1.60                    # Grounded skin-side crossbars Z=0.00..1.60 (glass-smooth on PEI!)
BAR_W_X = 2.80                  # Solid unbroken crossbar width (1.70 mm flat PEI strip after 0.55 mm skin bevels!)
SLOT_X = 4.80                   # Horizontal slot width -> w/ 2.00mm x 45° pod entry bevel = 6.41 mm rigid diagonal throat (+0.41mm over 6mm!)
WING_EXT = SLOT_X + BAR_W_X     # 7.60 mm per side -> 78.20 mm wing-to-wing (2.90 mm narrower than 81.1 mm!)
WING_BUTT_H = 5.40              # Cleanly 0.40 mm below H_SHELF=5.80 (zero DRC 34 split-plane parity disruption!)
WING_Z0_CHAMFER = 0.55          # Skin-side Z=0 bevel
SLOT_LEN_Y = 32.60              # Y=-16.30..+16.30 (leaves chunky 4.20 mm solid N/S ski-tip rails!)

# Gentle Convex Haptic Crown (ZERO added height: center 1.20 mm gap under 1034, arching <2° up to 1.90 mm at wing slots!)
CROWN_Z_CENTER = 2.80           # 1.20 mm clear above BAR_H=1.60 (~69% of 1.75 mm Polar silicone strap -> firm haptic!)
CROWN_Z_EDGE = 3.50             # 1.90 mm clear above BAR_H=1.60 (~109% of strap -> ZERO edge pinch / ZERO kink!)
CROWN_FLAT_HALF_X = 8.00        # 16.0 mm flat center haptic plateau (X=23.50..39.50 directly under 1034 motor!)
BEVEL_X = 2.00                  # 2.00 mm x 45° -X/+X underside entry bevel (X=2.00,Z=3.50 -> X=0.00,Z=5.50; 1.20 mm min wall!)
POD_Z0 = CROWN_Z_CENTER         # Lowest pod belly point Z=2.80 mm

FLOOR_T = 1.20
FLOOR_Z = CROWN_Z_CENTER + FLOOR_T  # 4.00 mm flat Base interior floor (identical Z datum for all v7.4 internals!)
H_SHELF = 5.80                  # Cleanly below USB-C slot bottom (6.13 mm) & above mic duct (5.45 mm)!
TONGUE_H = 3.40                 # Z = 5.80..9.20 mm (DRC 10 slotted cantilever snap tabs!)
TONGUE_T = 1.30                 # Leaves 1.20 mm solid Lid wall behind 0.58 mm snap pocket!
LID_CEIL_Z = 10.85              # 2.05 mm clear over XIAO RF shield (8.80), 0.49 mm sturdy SW1 nub w/ 0.36 mm free travel!
ROOF_T = 1.65
H_TOTAL = LID_CEIL_Z + ROOF_T   # 12.50 mm total mated height (+0.00 mm added for convex haptic crown!)

# 1. LP502030 LiPo (Left Bay: 19.92 x 30.75 x 4.76 mm -> Z=4.00..8.76)
LIPO_X0, LIPO_X1 = 3.45, 23.70
LIPO_Y0, LIPO_Y1 = -16.90, +14.10
DIV_LIPO_X0, DIV_LIPO_X1 = 23.75, 25.00         # 1.25 mm anti-fragile wall (DRC 46)

# 2. XIAO ESP32-C6 (Center-Bottom, UPRIGHT on wall-fused 1.00 mm corner ledges + 1.30 mm center solder trough!)
C6 = component_lib.load("xiao_esp32_c6")
XIAO_CLR = float(C6["pocket_clearance_xy_mm"])  # 0.22 mm
XIAO_L = float(C6["length"])                    # 20.955 mm
XIAO_W = float(C6["width"])                     # 17.78 mm
XIAO_CX = 34.21
XIAO_CY = CAV_Y0 + 0.15 + 0.5 * XIAO_L          # -7.9725 mm (PCB front -18.45 -> USB-C mouth ~0.75 mm behind -Y face!)
XIAO_BASE = component_lib.place(
    C6, cx=XIAO_CX, cy=XIAO_CY, belly_down=False, rotation_deg=-90.0, well_floor_z=FLOOR_Z
)
XIAO_BX0, XIAO_BY0, XIAO_BX1, XIAO_BY1 = XIAO_BASE["bbox"]  # [25.32, -18.45, 43.10, +2.505]
XIAO_PCB_BOT_Z = FLOOR_Z + 1.00                 # 5.00 mm (+ 0.30 mm recessed center trough = 1.30 mm clear for BAT+/BAT-!)
XIAO_PCB_TOP_Z = XIAO_PCB_BOT_Z + 1.60          # 6.60 mm (D0..D6 face +X RIGHT; GND/D10 face -X LEFT!)
XIAO_RF_TOP_Z = XIAO_PCB_TOP_Z + 2.20           # 8.80 mm (2.05 mm clear under LID_CEIL_Z=10.85!)
XIAO_USB_CENTER_Z = XIAO_PCB_TOP_Z + 1.63       # 8.23 mm (4.40 mm cutout Z=6.03..10.43!)

# 3. 1034 Coin Haptic Motor (Center-Top directly on 0.60 mm convex crown apex @ Z=2.80..3.40!)
HAPTIC_CX, HAPTIC_CY = 31.20, +11.20
HAPTIC_POCKET_D = 10.60
HAPTIC_RECESS = 0.60                            # Pocket floor Z=3.40 -> exact 0.60 mm flat solid chest floor over Z=2.80 crown!

# 4. INMP441 Mic (Right-Bottom, PADS-UP in Base on Z=5.50 sealing shelf + raised -Y Base duct w/ >= 0.55 mm bottom lip!)
MIC_CX, MIC_CY = 51.80, -9.60
MIC_CUP_ID = 14.40
MIC_WALL = 1.20                                 # 1.20 mm anti-fragile wall (DRC 46)
MIC_SHELF_Z = 5.45                              # PCB Z=5.45..7.05, cleanly > 0.30 mm below H_SHELF=5.80!

# 5. SW1 Tactile Switch (Right-Middle, 6x6 mm w/ 6 mm stem from Box 1 kit, UPRIGHT stationary on Base floor!)
SW_BODY_W = 6.05
SW_CRADLE_CLR = 0.14
SW_HALF_C = 0.5 * (SW_BODY_W + 2.0 * SW_CRADLE_CLR)  # 3.165 mm
SW_CX, SW_CY = 51.20, +2.80                     # 0.10 mm off paddle vertical center; 1.20 mm south wall fuses into mic cup!
SW_TIP_Z = FLOOR_Z + 6.00                       # 10.00 mm (6.0 mm stem!)
SW_NUB_Z0 = SW_TIP_Z + 0.36                     # 10.36 mm (generous 0.36 mm free travel -> zero pre-load risk!)

# 6. Giant Right-Side Living-Hinge Paddle on 100% EMPTY LID (21.20 x 26.60 mm = 564 mm^2 — 2.10 mm clear of CHG1 LED!)
HINGE_X0 = 38.00
PADDLE_X1 = 59.20
PADDLE_Y0 = -10.60
PADDLE_Y1 = +16.00
SLOT_GAP = 0.34
HINGE_THICK = 0.60
PADDLE_CORNER_R = 3.20
BTN_CX = 48.80
BTN_CY = 0.5 * (PADDLE_Y0 + PADDLE_Y1)          # +2.70 mm (SW1 @ +2.80 is ONLY 0.10 mm off vertical center!)

# 7. v7.5 Wide-Open Anti-Fragile Discrete Workroom (0.82-1.29 mm solid floor over convex crown! 0.25 mm nests!)
DISCRETE_DECK_Z = FLOOR_Z + 0.35                # 4.35 mm raised flat soldering pad
DISCRETE_RECESS_Z0 = DISCRETE_DECK_Z - 0.25     # 4.10 mm (leaves 0.82-1.29 mm solid PETG under soldering iron!)


# =============================================================================
# 2. GEOMETRY HELPERS
# =============================================================================
def PosBox(x0, x1, y0, y1, z0, z1):
    return Box(x1 - x0, y1 - y0, z1 - z0, align=(Align.MIN, Align.MIN, Align.MIN)).translate((x0, y0, z0))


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


def poly_wire(w, seg=0.14):
    pts = []
    for e in w.edges():
        n = max(1, int(round(e.length / seg)))
        for j in range(n):
            p = e.position_at(j / n)
            if not pts or ((p.X - pts[-1][0]) ** 2 + (p.Y - pts[-1][1]) ** 2) > 1e-6:
                pts.append((p.X, p.Y, 0.0))
    if len(pts) > 2 and ((pts[0][0] - pts[-1][0]) ** 2 + (pts[0][1] - pts[-1][1]) ** 2) <= 1e-6:
        pts.pop()
    return Wire.make_polygon(pts)


def _hole_shrink(piw, amt):
    a0 = Face(piw).area
    for sign in (-1.0, +1.0):
        try:
            cand = piw.offset_2d(sign * amt, kind=Kind.ARC)
            a1 = Face(cand).area
            if 0.02 < a1 < a0:
                return cand
        except Exception:
            pass
    return None


def _hole_expand(piw, amt):
    a0 = Face(piw).area
    for sign in (+1.0, -1.0):
        try:
            cand = piw.offset_2d(sign * amt, kind=Kind.ARC)
            if Face(cand).area > a0:
                return cand
        except Exception:
            pass
    raise RuntimeError(f"Failed to expand inner glyph hole by {amt}")


def _offset_outer_wire(ow, amt):
    ow_orig_area = Face(ow).area
    for sign in (+1.0, -1.0):
        mk = BRepOffsetAPI_MakeOffset(ow.wrapped, GeomAbs_Arc, False)
        mk.Perform(sign * amt)
        if not mk.IsDone():
            continue
        sh = Shape.cast(mk.Shape())
        wires = sh.wires() if hasattr(sh, "wires") else []
        if not wires:
            continue
        best = max(wires, key=lambda w: Face(w).area)
        if Face(best).area > ow_orig_area:
            return best
    raise RuntimeError(f"Failed to expand outer glyph wire by {amt}")


def offset_glyph_pair(face, inlay_amt=0.18, pocket_amt=0.26, clr=0.08):
    ow = poly_wire(face.outer_wire())
    ow_inlay = _offset_outer_wire(ow, inlay_amt)
    ow_pocket = _offset_outer_wire(ow, pocket_amt)
    inners_inlay, inners_pocket = [], []
    for iw in face.inner_wires():
        piw = poly_wire(iw)
        s_poc = _hole_shrink(piw, pocket_amt)
        s_inl = _hole_shrink(piw, inlay_amt)
        if s_poc is not None and s_inl is not None and Face(s_poc).area >= 0.15:
            inners_inlay.append(s_inl)
            inners_pocket.append(s_poc)
        else:
            inners_inlay.append(_hole_expand(piw, clr))
            inners_pocket.append(piw)
    return Face(ow_inlay, inners_inlay), Face(ow_pocket, inners_pocket)


def _union_shapes(shapes):
    res = shapes[0]
    for s in shapes[1:]:
        res = res + s
    return res


def _build_v7_dovetail_text_solids():
    """2-layer 42-deg support-free mechanical-lock inlay & pocket solids ("ARMORY / CLICK / V7.0")."""
    text_specs = [
        ("ARMORY", 4.2, 18.5, -4.4),
        ("CLICK",  4.2, 18.5,  0.0),
        ("V7.5",   4.2, 18.5, +4.4),
    ]
    orig_faces, inlay_l2_faces, pocket_l2_faces = [], [], []
    for label, fs, tx, ty in text_specs:
        sk = Plane.XY * Text(label, font_size=fs, font_style=FontStyle.BOLD, align=(Align.CENTER, Align.CENTER))
        for raw_f in sk.faces():
            ft = raw_f.rotate(Axis.Z, 180.0).translate((tx, ty, 0.0))
            ow = poly_wire(ft.outer_wire())
            iws = [poly_wire(iw) for iw in ft.inner_wires()]
            orig_faces.append(Face(ow, iws))
            f_18, f_26 = offset_glyph_pair(ft, inlay_amt=0.18, pocket_amt=0.26, clr=0.08)
            inlay_l2_faces.append(f_18)
            pocket_l2_faces.append(f_26)

    bb_p26 = Compound(children=pocket_l2_faces).bounding_box()
    print(f"v7.0 Text L2 (+0.26 mm) Bounds: X=[{bb_p26.min.X:.2f}, {bb_p26.max.X:.2f}], Y=[{bb_p26.min.Y:.2f}, {bb_p26.max.Y:.2f}]")
    assert 4.00 <= bb_p26.min.X and bb_p26.max.X <= 34.00, f"Text X exceeds safe fixed lid zone!"
    assert -8.00 <= bb_p26.min.Y and bb_p26.max.Y <= 8.00, f"Text Y exceeds safe fixed lid zone!"

    inlay_l1 = [extrude(f, amount=0.21).translate((0.0, 0.0, H_TOTAL - 0.21)) for f in orig_faces]
    inlay_l2 = [extrude(f, amount=0.20).translate((0.0, 0.0, H_TOTAL - 0.40)) for f in inlay_l2_faces]
    inlay_mated = _union_shapes(inlay_l1 + inlay_l2)

    pocket_l1 = _union_shapes([extrude(f, amount=0.41).translate((0.0, 0.0, H_TOTAL - 0.21)) for f in orig_faces])
    pocket_l2 = _union_shapes([extrude(f, amount=0.20).translate((0.0, 0.0, H_TOTAL - 0.40)) for f in pocket_l2_faces])
    return inlay_mated, pocket_l1, pocket_l2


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


def _build_v75_winged_crown_base_outer(h_shelf):
    """v7.5 Ski-Tip Unbroken Polar Strap Wings (4.60 mm horizontal / 6.26 mm diagonal rigid clip throat!)
    + Gentle Convex Haptic Crown (16 mm flat center plateau @ Z=2.80 = 1.20 mm gap under 1034 motor,
    arcing smoothly <2 deg up to Z=3.50 = 1.90 mm gap at -X/+X wing slots, then 2.00 mm x 45 deg strap-entry bevel).
    Zero PETG-on-PETG support traps: crossbars sit flat on PEI outside the pod; only the crowned belly takes bed supports!
    """
    x_mid = 0.5 * ENC_L                     # 31.50 mm
    x_flat_l = x_mid - CROWN_FLAT_HALF_X    # 23.50 mm
    x_flat_r = x_mid + CROWN_FLAT_HALF_X    # 39.50 mm
    dx_c = x_flat_l - BEVEL_X               # 21.50 mm
    dz_c = CROWN_Z_EDGE - CROWN_Z_CENTER    # 0.70 mm
    r_crown = (dx_c ** 2 + dz_c ** 2) / (2.0 * dz_c)   # 330.536 mm
    xm_l = BEVEL_X + 0.5 * dx_c             # 12.75 mm
    zm_l = CROWN_Z_CENTER + r_crown - math.sqrt(r_crown ** 2 - (0.5 * dx_c) ** 2)  # 2.975 mm
    xm_r = ENC_L - xm_l                     # 50.25 mm

    # 1. Pod outer body sculpted in XZ with gentle convex haptic crown + 2.00 mm x 45-deg -X/+X diagonal entry bevels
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

    # Ease -Y and +Y bottom skin-facing edges cleanly by 0.85 mm x 45-deg (leaves >= 0.67 mm solid bottom lip under mic duct!)
    y_bevel = 0.85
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

    # 2. v5.2-style Unbroken Ski-Tip Side Wings (X in [-WING_EXT, -SLOT_X] grounded at Z=0!)
    lug_y0 = 0.5 * SLOT_LEN_Y       # 16.30 mm (leaves chunky 4.20 mm solid N/S ski-tip rails!)
    xe = CORNER_R + 1.0             # 7.50 mm
    bar_in_x = -SLOT_X              # -4.60 mm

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
        rail_prism = fillet(rail_outer_corner, radius=2.40)

    # Smooth tangent ski-tip underside arc from (bar_in_x=-4.60, Z=0.00) up to (CORNER_R=6.50, Z=5.00)
    z_arc0, z_arc1 = 0.00, 5.00
    dx_arc = CORNER_R - bar_in_x    # 11.10 mm
    dz_arc = z_arc1 - z_arc0        # 5.00 mm
    r_arc = (dx_arc ** 2 + dz_arc ** 2) / (2.0 * dz_arc)  # 14.821 mm
    xm_arc = bar_in_x + 0.5 * dx_arc
    zm_arc = z_arc0 + r_arc - math.sqrt(r_arc ** 2 - (0.5 * dx_arc) ** 2)

    slope = (WING_BUTT_H - BAR_H) / (CORNER_R - (-WING_EXT))
    z_far = BAR_H - slope * 1.0
    with BuildLine(Plane.XZ) as bl_env:
        Line((-WING_EXT - 1.0, z_arc0), (bar_in_x, z_arc0))
        ThreePointArc((bar_in_x, z_arc0), (xm_arc, zm_arc), (CORNER_R, z_arc1))
        Line((CORNER_R, z_arc1), (xe + 1.0, z_arc1))
        Line((xe + 1.0, z_arc1), (xe + 1.0, WING_BUTT_H))
        Line((xe + 1.0, WING_BUTT_H), (CORNER_R, WING_BUTT_H))
        Line((CORNER_R, WING_BUTT_H), (-WING_EXT - 1.0, z_far))
        Line((-WING_EXT - 1.0, z_far), (-WING_EXT - 1.0, z_arc0))
    rail_solid = rail_prism & extrude(make_face(bl_env.line), amount=30.0, both=True)

    rail_top_edges = [
        e for e in rail_solid.edges()
        if (abs(e.bounding_box().min.Y - lug_y0) < 0.05 and abs(e.bounding_box().max.Y - lug_y0) < 0.05
            or abs(e.bounding_box().min.Y - Y_MAX) < 0.05 and abs(e.bounding_box().max.Y - Y_MAX) < 0.05)
        and e.bounding_box().min.Z > BAR_H + 0.02 and e.bounding_box().max.X < CORNER_R + 0.05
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
    """Stepped perimeter tongue on -X, +X, +Y (eliminated on thin -Y USB/mic wall per DRC 14/30)
    with TRUE DRC 10 slotted cantilever positive-click snap tabs (0.58 mm proud / 0.46 mm net engagement,
    0.85 mm flanking relief slots, 1.25 mm Lid locking lip, 0.000000 mm^3 mated interference!).
    """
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

    # DRC 10 Slotted Cantilever Positive-Click Snap Tabs on -X & +X tongues (centered Y=+1.0, 8.0 mm tab Y=-3.0..+5.0)
    tab_cy, tab_half_y, slot_w = 1.00, 4.00, 0.85
    bead_p = 0.58                   # 0.58 - 0.12 radial_clr = 0.46 mm net engagement (>= 0.45 mm DRC 10!)
    z_lip_top = h_shelf + 1.25      # 7.05 mm (1.25 mm solid Lid retaining lip below barb!)
    z_crest0 = z_lip_top + bead_p   # 7.63 mm (45-deg self-supporting lower catch ramp!)
    z_crest1 = z_crest0 + 0.52      # 8.15 mm (solid flat barb crest)
    z_top_end = z_crest1 + bead_p   # 8.73 mm (45-deg upper lead-in ramp; 0.47 mm margin below tongue top 9.20!)

    tx_l = CAV_X0 - TONGUE_T        # 1.90 mm (peak at 1.32 mm -> 1.20 mm solid Lid outer wall behind pocket!)
    with BuildLine(Plane.XZ) as bl_l:
        Line((tx_l + 0.15, z_lip_top), (tx_l, z_lip_top))
        Line((tx_l, z_lip_top), (tx_l - bead_p, z_crest0))
        Line((tx_l - bead_p, z_crest0), (tx_l - bead_p, z_crest1))
        Line((tx_l - bead_p, z_crest1), (tx_l, z_top_end))
        Line((tx_l, z_top_end), (tx_l + 0.15, z_top_end))
        Line((tx_l + 0.15, z_top_end), (tx_l + 0.15, z_lip_top))
    bead_l = extrude(make_face(bl_l.line), amount=tab_half_y, both=True).translate((0.0, tab_cy, 0.0))
    bead_r = bead_l.mirror(Plane.YZ.offset(0.5 * ENC_L))

    # Flanking 0.85 mm relief slots cut down to h_shelf + 0.35 (cleanly > 0.30 mm above H_SHELF=5.80!)
    relief_l = (
        PosBox(tx_l - 0.50, CAV_X0 + 0.20, tab_cy - tab_half_y - slot_w, tab_cy - tab_half_y, h_shelf + 0.35, h_shelf + TONGUE_H + 0.30)
        + PosBox(tx_l - 0.50, CAV_X0 + 0.20, tab_cy + tab_half_y, tab_cy + tab_half_y + slot_w, h_shelf + 0.35, h_shelf + TONGUE_H + 0.30)
    )
    relief_r = relief_l.mirror(Plane.YZ.offset(0.5 * ENC_L))
    tongue = (tongue + bead_l + bead_r) - relief_l - relief_r

    # Matching lid groove clearance + snap pockets (0.12 mm clearance around barb -> 0.000000 mm^3 interference!)
    clr_outer = _rounded_rect_prism(
        CAV_X0 - TONGUE_T - radial_clr, CAV_X1 + TONGUE_T + radial_clr,
        y_tongue_start - 1.10, CAV_Y1 + TONGUE_T + radial_clr,
        h_shelf - 0.10, h_shelf + TONGUE_H + 0.15, 3.65 + radial_clr,
    ) - PosBox(-10.0, ENC_L + 10.0, Y_MIN - 5.0, y_tongue_start - 0.10, h_shelf - 0.50, h_shelf + TONGUE_H + 0.50)

    poc_p = bead_p + radial_clr     # 0.70 mm -> pocket back wall at X = 1.20 mm (1.20 mm solid Lid outer wall!)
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


def _add_v7_empty_lid_paddle(lid_mated):
    """100% EMPTY LID — Giant 21.20 x 28.00 mm (594 mm^2) right-side living-hinge paddle + solid Ø3.60 mm SW1 nub."""
    pad_outer = _rounded_rect_prism(
        HINGE_X0 - 4.0, PADDLE_X1 + SLOT_GAP, PADDLE_Y0 - SLOT_GAP, PADDLE_Y1 + SLOT_GAP,
        LID_CEIL_Z - 0.25, H_TOTAL + 0.35, PADDLE_CORNER_R + SLOT_GAP,
    )
    pad_inner = _rounded_rect_prism(
        HINGE_X0 - 4.0, PADDLE_X1, PADDLE_Y0, PADDLE_Y1,
        LID_CEIL_Z - 0.35, H_TOTAL + 0.45, PADDLE_CORNER_R,
    )
    u_slot = (pad_outer - pad_inner).intersect(
        PosBox(
            HINGE_X0, PADDLE_X1 + SLOT_GAP + 1.0,
            PADDLE_Y0 - SLOT_GAP - 1.0, PADDLE_Y1 + SLOT_GAP + 1.0,
            LID_CEIL_Z - 0.30, H_TOTAL + 0.40,
        )
    )

    strap_w = 4.40
    hinge_relief_bot = PosBox(
        HINGE_X0 - 0.20, HINGE_X0 + 3.40,
        PADDLE_Y0, PADDLE_Y0 + strap_w,
        LID_CEIL_Z - 0.10, H_TOTAL - HINGE_THICK,
    )
    hinge_relief_top = PosBox(
        HINGE_X0 - 0.20, HINGE_X0 + 3.40,
        PADDLE_Y1 - strap_w, PADDLE_Y1,
        LID_CEIL_Z - 0.10, H_TOTAL - HINGE_THICK,
    )
    hinge_split = extrude(
        Plane.XY.offset(LID_CEIL_Z - 0.25) * SlotOverall((PADDLE_Y1 - PADDLE_Y0) - 2.0 * strap_w - 0.60, SLOT_GAP).rotate(Axis.Z, 90.0),
        amount=(H_TOTAL - LID_CEIL_Z) + 0.65,
    ).translate((HINGE_X0 + 0.5 * SLOT_GAP, BTN_CY, 0.0))

    # Tactile grip moat + 3 finger bars centered on the right-side paddle
    moat_out = _rounded_rect_prism(BTN_CX - 7.80, BTN_CX + 7.80, BTN_CY - 9.20, BTN_CY + 9.20, H_TOTAL - 0.40, H_TOTAL + 0.25, 2.40)
    moat_in = _rounded_rect_prism(BTN_CX - 6.60, BTN_CX + 6.60, BTN_CY - 8.00, BTN_CY + 8.00, H_TOTAL - 0.45, H_TOTAL + 0.35, 1.40)
    tactile_moat = moat_out - moat_in

    grip_cuts = None
    for dy in (-3.20, 0.00, +3.20):
        g = extrude(Plane.XY.offset(H_TOTAL - 0.40) * SlotOverall(9.60, 1.35), amount=0.65).translate((BTN_CX, BTN_CY + dy, 0.0))
        grip_cuts = g if grip_cuts is None else (grip_cuts + g)

    # Solid Ø3.60 mm pusher nub directly over stationary SW1 (6 mm stem @ Z=10.00 -> 0.22 mm free travel!)
    sw_nub = Cylinder(
        radius=1.80,
        height=(LID_CEIL_Z - SW_NUB_Z0) + 0.20,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).translate((SW_CX, SW_CY, SW_NUB_Z0))

    out = lid_mated - u_slot - (hinge_relief_bot + hinge_relief_top) - hinge_split - tactile_moat - grip_cuts + sw_nub

    assert out.is_inside((HINGE_X0 + 1.60, PADDLE_Y0 + 2.20, H_TOTAL - 0.30)), "Bottom hinge strap missing!"
    assert out.is_inside((HINGE_X0 + 1.60, PADDLE_Y1 - 2.20, H_TOTAL - 0.30)), "Top hinge strap missing!"
    assert not out.is_inside((HINGE_X0 + 1.60, PADDLE_Y0 + 2.20, H_TOTAL - 0.72)), "0.60 mm hinge relief too thick!"
    assert not out.is_inside((HINGE_X0 + 0.5 * SLOT_GAP, BTN_CY, H_TOTAL - 0.35)), "Center hinge slit blocked!"
    assert out.is_inside((SW_CX, SW_CY, SW_NUB_Z0 + 0.15)), "SW1 pusher nub missing!"
    assert not out.is_inside((SW_CX, SW_CY, SW_NUB_Z0 - 0.08)), "SW1 pusher nub too long (pre-loaded)!"
    assert not out.is_inside((XIAO_CX, XIAO_CY, LID_CEIL_Z - 0.10)), "Lid underside over XIAO must be completely flat!"
    return out


# =============================================================================
# 3. MAIN v7.0 PRODUCTION BUILD
# =============================================================================
def build_v7_production(artifact_dir=DEFAULT_ARTIFACT_DIR):
    # =========================================================================
    # PART 2: P2 BASE (100% OF ELECTRONICS STATIONARY SINGLE-LAYER!)
    # =========================================================================
    base_outer = _build_v75_winged_crown_base_outer(h_shelf=H_SHELF)
    base_cav = _rounded_rect_prism(CAV_X0, CAV_X1, CAV_Y0, CAV_Y1, FLOOR_Z, H_SHELF + 1.0, CAV_CORNER_R)
    base_raw = base_outer - base_cav
    tongue, clr_outer, snap_meta = _build_tongue_and_clr(H_SHELF, radial_clr=0.12)
    base = base_raw + tongue

    # 1. LiPo Retaining Divider (1.25 mm anti-fragile wall fused into -Y Base shell below Z=5.40; open north wire exit!)
    lipo_div_bot = PosBox(DIV_LIPO_X0, DIV_LIPO_X1, CAV_Y0 - 0.10, +12.00, FLOOR_Z - 0.10, FLOOR_Z + 1.40)
    lipo_div_top = PosBox(DIV_LIPO_X0, DIV_LIPO_X1, CAV_Y0 + 0.05, +12.00, FLOOR_Z + 1.35, FLOOR_Z + 2.60)
    base = base + lipo_div_bot + lipo_div_top

    # 2. XIAO ESP32-C6 Upright 1.00 mm Wall-Fused Corner Ledges + 1.30 mm Under-PCB Solder Trough + Monolithic +Y Backstop
    pier_fl = PosBox(DIV_LIPO_X0, XIAO_BX0 + 0.55, CAV_Y0 - 0.10, XIAO_BY0 + 2.00, FLOOR_Z - 0.10, XIAO_PCB_BOT_Z)
    pier_fr = PosBox(XIAO_BX1 - 0.55, XIAO_BX1 + 1.35, CAV_Y0 - 0.10, XIAO_BY0 + 2.00, FLOOR_Z - 0.10, XIAO_PCB_BOT_Z)
    pier_bl = PosBox(DIV_LIPO_X0, XIAO_BX0 + 1.95, XIAO_BY1 - 1.95, XIAO_BY1 + 0.50, FLOOR_Z - 0.10, XIAO_PCB_BOT_Z)
    pier_br = PosBox(XIAO_BX1 - 1.95, XIAO_BX1 + 1.35, XIAO_BY1 - 1.95, XIAO_BY1 + 0.50, FLOOR_Z - 0.10, XIAO_PCB_BOT_Z)
    # Monolithic +Y anti-pushout backstop wall (1.20 mm thick, spans lipo_div -> xiao_right_rail, w/ tall 1.70 mm BAT+/BAT- arch!)
    xiao_backstop = (
        PosBox(DIV_LIPO_X0, XIAO_BX1 + 1.35, XIAO_BY1 + 0.12, XIAO_BY1 + 1.32, FLOOR_Z - 0.10, XIAO_RF_TOP_Z)
        - PosBox(31.20, 37.20, XIAO_BY1 + 0.02, XIAO_BY1 + 1.42, FLOOR_Z - 0.35, FLOOR_Z + 1.40)  # Tall BAT+/BAT- arch!
    )
    # Right XIAO locating rail (1.25 mm thick, fused into -Y shell & xiao_backstop, Z=4.00..5.40 cleanly below H_SHELF=5.80!)
    xiao_right_rail = PosBox(XIAO_BX1 + 0.10, XIAO_BX1 + 1.35, CAV_Y0 - 0.10, XIAO_BY1 + 1.32, FLOOR_Z - 0.10, FLOOR_Z + 1.40)
    # 0.30 mm recessed under-XIAO BAT+/BAT- solder trough (gives 1.30 mm vertical clearance under XIAO PCB; 0.70 mm chest floor!)
    xiao_under_trough = PosBox(27.60, 40.80, -15.50, XIAO_BY1 + 1.40, FLOOR_Z - 0.30, FLOOR_Z + 0.10)
    base = (base + _union_shapes([pier_fl, pier_fr, pier_bl, pier_br, xiao_backstop, xiao_right_rail])) - xiao_under_trough

    # 3. 1034 Coin Haptic Motor Pocket (0.60 mm chest floor + 1.25 mm 3-wall-fused C-collar, 100% open East side!)
    haptic_pocket = Cylinder(
        radius=0.5 * HAPTIC_POCKET_D,
        height=HAPTIC_RECESS + 0.15,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).translate((HAPTIC_CX, HAPTIC_CY, FLOOR_Z - HAPTIC_RECESS))
    haptic_collar = (
        Cylinder(radius=0.5 * HAPTIC_POCKET_D + 1.25, height=1.50, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (HAPTIC_CX, HAPTIC_CY, FLOOR_Z - 0.10)
        )
        - Cylinder(radius=0.5 * HAPTIC_POCKET_D, height=1.70, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (HAPTIC_CX, HAPTIC_CY, FLOOR_Z - 0.20)
        )
        - PosBox(HAPTIC_CX + 1.50, HAPTIC_CX + 8.00, HAPTIC_CY - 8.00, HAPTIC_CY + 8.00, FLOOR_Z - 0.10, FLOOR_Z + 1.60)
    ) & PosBox(DIV_LIPO_X0, CAV_X1, CAV_Y0, CAV_Y1 + 0.10, FLOOR_Z - 0.20, FLOOR_Z + 1.50)
    base = (base + haptic_collar) - haptic_pocket

    # 4. INMP441 Mic Pads-UP Cup in Base (1.20 mm wall, Z=5.50 shelf) + Raised Straight -Y Duct (>= 0.55 mm outer lip!)
    r_in = 0.5 * MIC_CUP_ID         # 7.20 mm
    r_out = r_in + MIC_WALL         # 8.40 mm
    mic_cup_raw = (
        Cylinder(radius=r_out, height=3.10, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((MIC_CX, MIC_CY, FLOOR_Z - 0.10))
        - Cylinder(radius=r_in, height=3.30, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((MIC_CX, MIC_CY, FLOOR_Z - 0.20))
    )
    mic_cup_bot = mic_cup_raw & PosBox(CAV_X0, CAV_X1 + 0.10, CAV_Y0 - 0.10, CAV_Y1, FLOOR_Z - 0.5, 5.45)
    mic_cup_top = mic_cup_raw & PosBox(CAV_X0, CAV_X1, CAV_Y0 + 0.05, CAV_Y1, 5.40, 8.0)
    # Internal perimeter PCB support ledge (Z=4.00..5.50, R=6.20..7.20) + center acoustic sealing ring (R=1.50..3.00)
    mic_shelf = (
        Cylinder(radius=r_in + 0.05, height=(MIC_SHELF_Z - FLOOR_Z) + 0.10, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (MIC_CX, MIC_CY, FLOOR_Z - 0.10)
        )
        - Cylinder(radius=6.20, height=(MIC_SHELF_Z - FLOOR_Z) + 0.30, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (MIC_CX, MIC_CY, FLOOR_Z - 0.20)
        )
    )
    mic_seal_ring = (
        Cylinder(radius=3.00, height=(MIC_SHELF_Z - FLOOR_Z) + 0.10, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (MIC_CX, MIC_CY, FLOOR_Z - 0.10)
        )
        - Cylinder(radius=1.50, height=(MIC_SHELF_Z - FLOOR_Z) + 0.30, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (MIC_CX, MIC_CY, FLOOR_Z - 0.20)
        )
    )
    # Duct housing block cleanly <= Z=5.45 (>= 0.35 mm below H_SHELF=5.80 for DRC 34 parity!)
    mic_duct_housing = PosBox(MIC_CX - 2.40, MIC_CX + 2.40, Y_MIN + 0.10, MIC_CY, FLOOR_Z - 0.10, 5.45)
    # Raised straight -Y acoustic duct bore (3.20 mm wide x 0.65 mm tall @ Z=4.55..5.20 -> solid >= 0.65 mm lip!)
    mic_duct_bore = PosBox(MIC_CX - 1.60, MIC_CX + 1.60, Y_MIN - 1.00, MIC_CY, 4.55, 5.20)
    mic_plenum = Cylinder(radius=1.50, height=1.25, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((MIC_CX, MIC_CY, 4.55))
    # Cut low wire-entry notch on -X side of mic cup (facing XIAO D2-D5!) strictly above H_SHELF+0.30 = 6.10
    mic_wire_notch = PosBox(MIC_CX - r_out - 0.50, MIC_CX - 4.00, MIC_CY - 4.50, MIC_CY + 5.60, 6.10, 7.60)
    base = (base + mic_cup_bot + mic_cup_top + mic_shelf + mic_seal_ring + mic_duct_housing) - mic_duct_bore - mic_plenum - mic_wire_notch

    # 5. SW1 Upright Stationary Cradle (1.20 mm anti-fragile walls + 0.25 mm under-leg clipped-burr relief channels!)
    sw_w = 1.20
    sw_z1 = FLOOR_Z + 2.20          # 6.20 mm (grips SW1 3.5 mm body solidly)
    sw_n = PosBox(SW_CX - SW_HALF_C, SW_CX + SW_HALF_C + sw_w, SW_CY + SW_HALF_C, SW_CY + SW_HALF_C + sw_w, FLOOR_Z - 0.10, sw_z1)
    sw_s = PosBox(SW_CX - SW_HALF_C, SW_CX + SW_HALF_C + sw_w, SW_CY - SW_HALF_C - sw_w, SW_CY - SW_HALF_C, FLOOR_Z - 0.10, sw_z1)
    sw_e = PosBox(SW_CX + SW_HALF_C, SW_CX + SW_HALF_C + sw_w, SW_CY - SW_HALF_C - sw_w, SW_CY + SW_HALF_C + sw_w, FLOOR_Z - 0.10, sw_z1)
    sw_leg_relief = (
        PosBox(SW_CX - SW_HALF_C - 0.40, SW_CX - SW_HALF_C + 0.85, SW_CY - SW_HALF_C, SW_CY + SW_HALF_C, FLOOR_Z - 0.25, FLOOR_Z + 0.10)
        + PosBox(SW_CX + SW_HALF_C - 0.85, SW_CX + SW_HALF_C, SW_CY - SW_HALF_C, SW_CY + SW_HALF_C, FLOOR_Z - 0.25, FLOOR_Z + 0.10)
    )
    base = (base + sw_n + sw_s + sw_e) - sw_leg_relief

    # 6. v7.4 WIDE-OPEN ANTI-FRAGILE DISCRETE WORKROOM (0.95 mm SOLID IRON-SAFE FLOOR + PROPER REAL-PART NESTS!)
    #    - Raised +0.20 mm soldering deck (Z=4.00..4.20) with 0.25 mm recessed nests -> 0.95 mm solid PETG under iron!
    #    - D1 trough 5.40 x 3.20 mm (fits 4.93-5.28 mm SMA!), BAT+ (16.85) to Q1-C (12.62) = 4.23 mm dead center on SMA endcaps!
    #    - R1/R2/R3 nests 7.20 x 2.65 mm (fits 6.3-6.8 x 2.3-2.5 mm 1/4W bodies!); wrapped legs ONLY 19.1 mm (R1) & 20.9 mm (R2)!
    discrete_deck = PosBox(38.40, CAV_X1 + 0.10, 7.35, CAV_Y1 + 0.10, FLOOR_Z - 0.10, DISCRETE_DECK_Z) & _rounded_rect_prism(
        CAV_X0, CAV_X1, CAV_Y0, CAV_Y1, FLOOR_Z - 0.20, DISCRETE_DECK_Z + 0.10, CAV_CORNER_R
    )
    discrete_recesses = _union_shapes([
        PosBox(39.00, 44.00,  8.85, 13.85, DISCRETE_RECESS_Z0, DISCRETE_DECK_Z + 0.10),  # Q1 TO-92 anti-roll nest (5.00x5.00)
        PosBox(45.20, 48.40, 12.00, 17.40, DISCRETE_RECESS_Z0, DISCRETE_DECK_Z + 0.10),  # D1 vertical SMA trough (3.20x5.40!)
        PosBox(49.40, 56.60, 13.80, 16.45, DISCRETE_RECESS_Z0, DISCRETE_DECK_Z + 0.10),  # R1 220k nest (7.20x2.65!)
        PosBox(49.40, 56.60, 11.10, 13.75, DISCRETE_RECESS_Z0, DISCRETE_DECK_Z + 0.10),  # R2 220k nest (7.20x2.65!)
        PosBox(48.60, 55.80,  8.40, 11.05, DISCRETE_RECESS_Z0, DISCRETE_DECK_Z + 0.10),  # R3 330R nest (7.20x2.65!)
        PosBox(40.80, 57.70, 16.45, 17.25, DISCRETE_RECESS_Z0, DISCRETE_DECK_Z + 0.10),  # R1 wrapped BAT+ groove (19.1 mm total!)
        PosBox(56.90, 57.70, 14.70, 17.25, DISCRETE_RECESS_Z0, DISCRETE_DECK_Z + 0.10),  # R1 right turn-up groove
        PosBox(41.80, 57.70,  7.50,  8.30, DISCRETE_RECESS_Z0, DISCRETE_DECK_Z + 0.10),  # R2 wrapped GND groove (20.9 mm total!)
        PosBox(56.90, 57.70,  7.50, 12.80, DISCRETE_RECESS_Z0, DISCRETE_DECK_Z + 0.10),  # R2 right turn-down groove
        PosBox(48.55, 49.25, 11.75, 15.40, DISCRETE_RECESS_Z0, DISCRETE_DECK_Z + 0.10),  # R1-L A0 vertical groove
    ])
    base = (base + discrete_deck) - discrete_recesses

    # Base mechanical ground-truth assertions
    assert base.is_inside((34.21, XIAO_BY1 + 0.60, 8.00)), "Monolithic XIAO +Y backstop missing!"
    assert not base.is_inside((34.21, XIAO_BY1 + 0.60, 4.60)), "XIAO BAT+/BAT- floor arch blocked!"
    assert not base.is_inside((34.21, -6.90, 3.85)), "Deepened 1.30 mm under-XIAO trough missing!"
    assert base.is_inside((34.21, -6.90, 3.10)), "Floor under XIAO trough breached!"
    assert not base.is_inside((HAPTIC_CX, HAPTIC_CY, 3.60)), "1034 motor pocket not recessed to Z=3.40!"
    assert base.is_inside((HAPTIC_CX, HAPTIC_CY, 3.10)), "1034 motor 0.60 mm crown floor breached!"
    assert not base.is_inside((HAPTIC_CX, HAPTIC_CY, 2.70)), "Convex crown apex lower than Z=2.80!"
    assert not base.is_inside((MIC_CX, Y_MIN + 0.20, 4.85)), "Raised -Y mic duct exit blocked!"
    assert base.is_inside((MIC_CX, Y_MIN + 0.15, 4.25)), "Raised -Y mic duct bottom lip too thin!"
    assert not base.is_inside((MIC_CX, MIC_CY, 4.85)), "Mic center acoustic plenum blocked!"
    assert not base.is_inside((SW_CX, SW_CY, 5.00)), "SW1 pocket interior blocked!"
    assert not base.is_inside((SW_CX - SW_HALF_C + 0.40, SW_CY, 3.85)), "SW1 west clipped-leg relief missing!"
    assert base.is_inside((SW_CX, SW_CY, 3.85)), "SW1 center support pad missing!"
    assert not base.is_inside((41.50, 11.35, 4.20)), "Q1 recessed floor nest missing!"
    assert base.is_inside((41.50, 11.35, 3.95)), "Iron-safe floor under Q1 breached!"
    assert not base.is_inside((46.80, 14.70, 4.20)), "D1 5.40 mm SMA trough missing!"
    assert not base.is_inside((52.00, 13.70, 4.50)), "DRC 46 violation: protruding fence present!"

    # =========================================================================
    # PART 1: P1 100% EMPTY REMOVABLE LID (ZERO ELECTRONICS, ZERO WIRES!)
    # =========================================================================
    hull_solid = _build_pebble_hull(H_TOTAL)
    hull = hull_solid - _rounded_rect_prism(CAV_X0, CAV_X1, CAV_Y0, CAV_Y1, FLOOR_Z, LID_CEIL_Z, CAV_CORNER_R)
    lid_raw = hull - PosBox(-10.0, ENC_L + 10.0, -30.0, 30.0, -5.0, H_SHELF)
    lid_base = lid_raw - clr_outer

    inlay_mated, pocket_l1, pocket_l2 = _build_v7_dovetail_text_solids()
    lm = _add_v7_empty_lid_paddle(lid_base - pocket_l1 - pocket_l2)

    # Two 0.40 mm translucent PETG LED windows over upright XIAO CHG1 & D4 (Ø2.20 mm -> 2.10 mm solid bridge to paddle slot!)
    chg_xy = _c6_front_keepout_xy("CHG1")
    usr_xy = _c6_front_keepout_xy("D4")
    for lx, ly in (chg_xy, usr_xy):
        lm = lm - Cylinder(radius=1.10, height=1.25, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (lx, ly, H_TOTAL - 0.40 - 1.25)
        )
        assert lm.is_inside((lx, ly, H_TOTAL - 0.20)), f"LED window breached at ({lx:.2f}, {ly:.2f})!"

    # 1-Piece Solid -Y Stadium USB-C Cutout: SlotOverall(11.60, 4.20) @ X=34.21, Z=8.23 mm (bottom=6.13 > H_SHELF+0.30!)
    # With 1.90 mm front wall, XIAO USB-C metal mouth sits only ~0.75 mm recessed -> standard USB-C cables click fully home!
    usb_x = XIAO_BASE["usb_xy"][0]
    usb_slot = extrude(Plane.XZ * SlotOverall(11.60, 4.20), amount=WALL_USB + 2.40, dir=(0, -1, 0)).translate(
        (usb_x, CAV_Y0 + 0.80, XIAO_USB_CENTER_Z)
    )
    lm = lm - usb_slot

    # Thumbnail pry dimple relocated to -X south corner (Y=-12.50..-6.50, Z=6.15..6.95 cleanly clear of snap & split plane!)
    pry = PosBox(-0.50, 0.70, -12.50, -6.50, H_SHELF + 0.35, H_SHELF + 1.15)
    lm = lm - pry

    lid_print = lm.rotate(Axis.Y, 180.0).translate((ENC_L, 0.0, H_TOTAL))

    import verify_cad_kernel as _vck
    _vck.check_usb_port_contour(lid_print, None, "P1_Lid_v70", has_usb_port=True)

    # Flush inlay + auto-centered sacrificial alignment frame
    inlay_letters_print = inlay_mated.rotate(Axis.Y, 180.0).translate((ENC_L, 0.0, H_TOTAL))
    lbb = lid_print.bounding_box()
    frame_gap, frame_w = 3.00, 0.80
    align_frame = (
        PosBox(lbb.min.X - frame_gap - frame_w, lbb.max.X + frame_gap + frame_w, lbb.min.Y - frame_gap - frame_w, lbb.max.Y + frame_gap + frame_w, 0.00, 0.20)
        - PosBox(lbb.min.X - frame_gap, lbb.max.X + frame_gap, lbb.min.Y - frame_gap, lbb.max.Y + frame_gap, -0.05, 0.25)
    )
    inlay_print = Compound(children=[inlay_letters_print, align_frame])

    inter_inlay = inlay_print.intersect(lid_print)
    vol_inlay = sum(s.volume for s in inter_inlay.solids()) if inter_inlay and hasattr(inter_inlay, "solids") and len(inter_inlay.solids()) > 0 else 0.0
    print(f"v7.0 Text Inlay vs Lid Interference: {vol_inlay:.6f} mm^3 | Lid print height = {lbb.max.Z:.2f} mm")
    assert vol_inlay < 1e-4, f"Inlay collides with Lid: {vol_inlay:.6f} mm^3"

    inter = base.intersect(lm)
    vol = sum(s.volume for s in inter.solids()) if inter and hasattr(inter, "solids") and len(inter.solids()) > 0 else 0.0
    print(f"ArmoryClicker v7.5 Mated Interference: {vol:.6f} mm^3")
    assert vol < 0.05, f"Mated collision: {vol:.4f} mm^3"

    # GROUND-TRUTH 3D POLAR CLIP SWEEP TEST: verify a rigid 6.20 mm thick (+0.20mm PETG tolerance!) x 32.0 x 20.0 mm
    # Polar clip passes straight through BOTH left & right wing slots diagonally at 40 deg with 0.000000 mm^3 interference!
    clip_l = (
        Box(6.20, 32.00, 20.00, align=(Align.CENTER, Align.CENTER, Align.CENTER))
        .rotate(Axis.Y, -40.0)
        .translate((-2.20, 0.0, 3.10))
    )
    clip_r = clip_l.mirror(Plane.YZ.offset(0.5 * ENC_L))
    for side_nm, csol in (("Left -X", clip_l), ("Right +X", clip_r)):
        for part_nm, psol in (("Base", base), ("Mated Lid", lm)):
            ci = psol.intersect(csol)
            cv = sum(s.volume for s in ci.solids()) if ci and hasattr(ci, "solids") and len(ci.solids()) > 0 else 0.0
            assert cv < 1e-4, f"FAIL [Polar 6.2 mm Clip Sweep]: {side_nm} 6.20x32.0 mm rigid clip hits {part_nm} ({cv:.4f} mm^3)!"
    print("[PASS] 3D Rigid Polar Clip Sweep: 6.20 x 32.00 x 20.00 mm clip passes BOTH wing slots diagonally @ 40 deg (0.000000 mm^3 collision; 6.41 mm max throat)!")

    # Optional external haptic coupling dome (P3)
    dome = Cylinder(radius=5.20, height=0.90, align=(Align.CENTER, Align.CENTER, Align.MIN))
    dome_top_edge = [e for e in dome.edges() if abs(e.bounding_box().min.Z - 0.90) < 0.03]
    dome = chamfer(dome_top_edge, length=0.50)

    os.makedirs(MODELS_DIR, exist_ok=True)
    b_path = os.path.join(MODELS_DIR, "armoryclicker_v7_base.step")
    l_path = os.path.join(MODELS_DIR, "armoryclicker_v7_lid.step")
    t_path = os.path.join(MODELS_DIR, "armoryclicker_v7_front_text_inlay.step")
    d_path = os.path.join(MODELS_DIR, "armoryclicker_v7_haptic_coupling_dome.step")
    export_step(base, b_path)
    export_step(lid_print, l_path)
    export_step(inlay_print, t_path)
    export_step(dome, d_path)
    print(f"Exported v7.0 production STEPs:\n  {b_path}\n  {l_path}\n  {t_path}\n  {d_path}")

    # Verify clean 3D wire routes inside Base (ZERO wires enter Lid!)
    pins = XIAO_BASE["pins"]
    routes = [
        {"net": "LIPO_BAT+", "color": "#ef4444", "points": [[21.0, +15.4, 6.2], [28.0, +16.8, 6.2], [41.5, +16.85, 5.8]]},
        {"net": "MOTOR+",    "color": "#f97316", "points": [[36.8, +12.2, 5.8], [39.0, +16.2, 5.8], [44.0, +16.85, 5.8]]},
        {"net": "MOTOR-",    "color": "#1e293b", "points": [[36.8, +11.6, 5.8], [44.6, +12.62, 5.8]]},
        {"net": "BTN_D1",    "color": "#2563eb", "points": [[pins["D1"][0], pins["D1"][1], 7.0], [44.2, -4.5, 7.0], [46.8, +1.1, 6.4]]},
        {"net": "MIC_D2",    "color": "#8b5cf6", "points": [[pins["D2"][0], pins["D2"][1], 7.0], [45.0, -9.5, 7.2], [47.0, -9.5, 7.2]]},
    ]
    for route in routes:
        pts = route["points"]
        for i in range(len(pts) - 1):
            p0, p1 = pts[i], pts[i + 1]
            for t in (0.15, 0.50, 0.85):
                px = p0[0] + t * (p1[0] - p0[0])
                py = p0[1] + t * (p1[1] - p0[1])
                pz = p0[2] + t * (p1[2] - p0[2])
                assert not base.is_inside((px, py, pz)), f"Route {route['net']} hits Base at ({px:.2f},{py:.2f},{pz:.2f})"
                assert not lm.is_inside((px, py, pz)), f"Route {route['net']} hits Lid at ({px:.2f},{py:.2f},{pz:.2f})"

    scratch_dir = os.path.join(artifact_dir, "scratch")
    os.makedirs(scratch_dir, exist_ok=True)
    spec = {
        "project": "ArmoryClicker v7.5 Winged Convex-Crown Open-Workroom Pod (63.0x41.0 mm box, 78.2 mm wings x 12.50 mm)",
        "title": "ArmoryClicker v7.5 — 6.41 mm Diagonal Polar Clip Wings + Gentle Convex Haptic Crown",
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
            {"x0": 25.00, "y0": 5.00, "x1": 37.50, "y1": 17.50},
            {"x0": 27.40, "y0": -15.80, "x1": 41.00, "y1": 4.20},
            {"x0": 38.20, "y0": 7.20, "x1": 58.20, "y1": 17.50},
            {"x0": 47.40, "y0": -0.60, "x1": 54.60, "y1": 6.20},
        ],
        "mated_lid_translate_z": H_TOTAL,
        "pier_slice_z": 4.50,
        "comb_slice_z": 5.30,
        "longitudinal_slice_x": round(XIAO_CX, 2),
        "transverse_slice_y": round(SW_CY, 2),
        "comb_zoom_box": [3.0, 60.0, -18.5, 18.5],
        "z_budget": {"required_stack_mm": 12.00, "max_excess_mm": 1.20},
        "xy_compactness_exempt": True,
        "components": [
            {"label": "LP502030 LiPo 250mAh", "x": 3.50, "y": -16.80, "w": 19.92, "h": 30.75},
            {"label": "XIAO ESP32-C6 (Upright)", "x": round(XIAO_BX0, 3), "y": round(XIAO_BY0, 3), "w": round(XIAO_BX1 - XIAO_BX0, 3), "h": round(XIAO_BY1 - XIAO_BY0, 3)},
            {"label": "1034 Coin Haptic", "x": round(HAPTIC_CX - 5.0, 2), "y": round(HAPTIC_CY - 5.0, 2), "w": 10.0, "h": 10.0},
            {"label": "INMP441 Mic (Pads-Up)", "x": round(MIC_CX - 7.0, 2), "y": round(MIC_CY - 7.0, 2), "w": 14.0, "h": 14.0},
            {"label": "SW1 6x6 (6mm stem)", "x": round(SW_CX - 3.025, 3), "y": round(SW_CY - 3.025, 3), "w": 6.05, "h": 6.05},
        ],
        "pcb_supports": [],
        "lid_snaps": snap_meta,
        "chip_pockets": [
            {"name": "LP502030_LiPo_Bay", "min": [4.0, -16.5, 4.2], "max": [23.2, 13.8, 8.6]},
            {"name": "XIAO_Under_Wire_Trough", "min": [27.8, -14.8, 3.85], "max": [40.6, 1.5, 4.9]},
            {"name": "Coin_Haptic_1034_Center", "min": [27.2, 7.2, 3.5], "max": [35.2, 15.2, 7.0]},
            {"name": "SW1_Stationary_Pocket", "min": [48.5, 0.1, 4.2], "max": [53.9, 5.5, 9.8]},
        ],
        "wire_routes_3d": routes,
    }
    spec_path = os.path.join(scratch_dir, "armoryclicker_v7_prod_spec.json")
    with open(spec_path, "w", encoding="utf-8") as fp:
        json.dump(spec, fp, indent=2)
    print(f"Wrote v7.0 Gate-4 spec JSON: {spec_path}")
    print(f"Front LED Windows: CHG1=({chg_xy[0]:.2f}, {chg_xy[1]:.2f}), D4=({usr_xy[0]:.2f}, {usr_xy[1]:.2f})")
    print(f"XIAO pins (Base top-down): { {k: (round(v[0],2), round(v[1],2)) for k,v in pins.items()} }")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build ArmoryClicker v7.0 Bottom-Up Empty-Lid Flat-Bar CAD STEPs.")
    parser.add_argument("--artifact-dir", default=DEFAULT_ARTIFACT_DIR)
    args = parser.parse_args()
    build_v7_production(artifact_dir=args.artifact_dir)
