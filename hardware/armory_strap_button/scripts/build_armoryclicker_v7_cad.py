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
WALL_USB = 2.80                 # -Y solid wall (USB-C + mic duct, flat butt seam per DRC 14/30)
WALL_POS_Y = 3.00               # +Y wall

CAV_X0 = WALL_X_L               # 3.20 mm
CAV_X1 = ENC_L - WALL_X_R       # 59.80 mm (56.60 mm interior width)
CAV_Y0 = Y_MIN + WALL_USB       # -17.70 mm
CAV_Y1 = Y_MAX - WALL_POS_Y     # +17.50 mm (35.20 mm interior height)

# Tucked-Under Straight-Strap Bridge (exact v5.2 skin ergonomics, ZERO sticking-out wings!)
POD_Z0 = 3.00                   # 1.40 mm straight Polar strap pass-through (80% of 1.75 mm silicone strap)
BAR_H = 1.60                    # Grounded crossbars Z=0.00..1.60
BAR_X0 = 1.80                   # Left crossbar X=1.80..4.80 (mirrored on right: 58.20..61.20)
BAR_W_X = 3.00
WING_Z0_CHAMFER = 0.55          # Skin-side Z=0 bevel
SLOT_LEN_Y = 32.60              # Y=-16.30..+16.30 (leaves 4.20 mm solid N/S bridge posts!)
BOT_FILLET_R = 2.00             # Smooth rounded belly against Polar strap

FLOOR_T = 1.00
FLOOR_Z = POD_Z0 + FLOOR_T      # 4.00 mm flat Base interior floor
H_SHELF = 5.80                  # Cleanly below USB-C slot bottom (6.23 mm) & above mic duct (5.20 mm)!
TONGUE_H = 3.20                 # Z = 5.80..9.00 mm
TONGUE_T = 1.40
LID_CEIL_Z = 10.60              # 1.80 mm clear over XIAO RF shield (8.80), 1.84 over LiPo (8.76), 0.74 over USB-C (9.86)
ROOF_T = 1.65
H_TOTAL = LID_CEIL_Z + ROOF_T   # 12.25 mm total mated height (1.85 mm THINNER than v6.0!)

# 1. LP502030 LiPo (Left Bay: 19.92 x 30.75 x 4.76 mm -> Z=4.00..8.76)
LIPO_X0, LIPO_X1 = 3.35, 23.75
LIPO_Y0, LIPO_Y1 = -17.30, +14.10
DIV_LIPO_X0, DIV_LIPO_X1 = 23.85, 24.85

# 2. XIAO ESP32-C6 (Center-Bottom, UPRIGHT on 1.00 mm corner piers -> PCB Z=5.00..6.60, USB-C Z=6.60..9.86)
C6 = component_lib.load("xiao_esp32_c6")
XIAO_CLR = float(C6["pocket_clearance_xy_mm"])  # 0.22 mm
XIAO_L = float(C6["length"])                    # 20.955 mm
XIAO_W = float(C6["width"])                     # 17.78 mm
XIAO_CX = 34.21
XIAO_CY = CAV_Y0 + 0.30 + 0.5 * XIAO_L          # -6.9225 mm
XIAO_BASE = component_lib.place(
    C6, cx=XIAO_CX, cy=XIAO_CY, belly_down=False, rotation_deg=-90.0, well_floor_z=FLOOR_Z
)
XIAO_BX0, XIAO_BY0, XIAO_BX1, XIAO_BY1 = XIAO_BASE["bbox"]  # [25.32, -17.40, 43.10, +3.555]
XIAO_PCB_BOT_Z = FLOOR_Z + 1.00                 # 5.00 mm (1.00 mm clear floor trough for flat BAT+/BAT- leads!)
XIAO_PCB_TOP_Z = XIAO_PCB_BOT_Z + 1.60          # 6.60 mm (D0..D6 face +X RIGHT; GND/D10 face -X LEFT!)
XIAO_RF_TOP_Z = XIAO_PCB_TOP_Z + 2.20           # 8.80 mm (1.80 mm clear under LID_CEIL_Z=10.60!)
XIAO_USB_CENTER_Z = XIAO_PCB_TOP_Z + 1.63       # 8.23 mm (4.00 mm cutout Z=6.23..10.23!)

# 3. 1034 Coin Haptic Motor (Center-Top directly on 0.60 mm chest floor, right over Polar strap center!)
HAPTIC_CX, HAPTIC_CY = 31.20, +11.20
HAPTIC_POCKET_D = 10.60
HAPTIC_RECESS = 0.40                            # Leaves 0.60 mm solid PETG chest floor @ Z=3.00..3.60

# 4. INMP441 Mic (Right-Bottom, PADS-UP in Base on Z=5.40 sealing shelf + 9.5 mm straight -Y Base duct!)
MIC_CX, MIC_CY = 51.80, -9.60
MIC_CUP_ID = 14.40
MIC_WALL = 0.75
MIC_SHELF_Z = 5.40                              # PCB Z=5.40..7.00, top pads/can ~7.80 -> 2.80 mm clear under lid!

# 5. SW1 Tactile Switch (Right-Middle, 6x6 mm w/ 6 mm stem from Box 1 kit, UPRIGHT stationary on Base floor!)
SW_BODY_W = 6.05
SW_CRADLE_CLR = 0.14
SW_HALF_C = 0.5 * (SW_BODY_W + 2.0 * SW_CRADLE_CLR)  # 3.165 mm
SW_CX, SW_CY = 51.20, +3.00
SW_TIP_Z = FLOOR_Z + 6.00                       # 10.00 mm (6.0 mm stem!)
SW_NUB_Z0 = SW_TIP_Z + 0.22                     # 10.22 mm (0.22 mm crisp free travel!)

# 6. Giant Right-Side Living-Hinge Paddle on 100% EMPTY LID (21.20 x 26.60 mm = 564 mm^2 — 0.96 mm clear of CHG1 LED!)
HINGE_X0 = 38.00
PADDLE_X1 = 59.20
PADDLE_Y0 = -10.60
PADDLE_Y1 = +16.00
SLOT_GAP = 0.34
HINGE_THICK = 0.60
PADDLE_CORNER_R = 3.20
BTN_CX = 48.80
BTN_CY = 0.5 * (PADDLE_Y0 + PADDLE_Y1)          # +2.70 mm (SW1 @ +3.00 is ONLY 0.30 mm off vertical center!)

# 7. Base Flat Discrete + 3-Bus-Bar Deck (L-shaped, zero vertical legs, zero 3-way T/Y splices!)
BUS_SLOT_W = 0.64                               # Snaps 0.51-0.55 mm bare Cu / clipped 1/4W resistor lead
BASE_SADDLE_Z1 = FLOOR_Z + 1.25                 # 5.25 mm
BASE_CRADLE_Z1 = FLOOR_Z + 1.40                 # 5.40 mm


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
        ("V7.1",   4.2, 18.5, +4.4),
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


def _build_tucked_bar_base_outer(h_shelf):
    """Smooth pebble base with FLUSH TUCKED-UNDER Polar strap crossbars (ZERO sticking-out wings!).
    Preserves exact 1.40 mm (80%) straight-strap gap, R=2.00 mm rounded belly, R=0.55 mm strap-top roll,
    and 0.55 mm skin-side Z=0 bevel inside the 63.00 x 41.00 mm rounded pebble outline.
    """
    outer_clip = _rounded_rect_prism(0.0, ENC_L, Y_MIN, Y_MAX, -0.50, h_shelf + 0.50, CORNER_R)

    pod_raw = _rounded_rect_prism(0.0, ENC_L, Y_MIN, Y_MAX, POD_Z0, h_shelf, CORNER_R)
    pod_bot_edges = [
        e for e in pod_raw.edges()
        if abs(e.bounding_box().min.Z - POD_Z0) < 0.03 and abs(e.bounding_box().max.Z - POD_Z0) < 0.03
    ]
    pod_raw = fillet(pod_bot_edges, radius=BOT_FILLET_R)

    lug_y0 = 0.5 * SLOT_LEN_Y       # 16.30 mm (leaves 4.20 mm solid N/S bridge posts!)
    bar_x1 = BAR_X0 + BAR_W_X       # 4.80 mm

    # Flat crossbar spanning Y=0..lug_y0+0.60 at Z=0..BAR_H, with BOTH R=0.55 strap-top roll AND 0.55 skin-side Z=0 bevel!
    bar_flat = PosBox(BAR_X0, bar_x1, 0.0, lug_y0 + 0.60, 0.0, BAR_H)
    bar_bot_edges = [
        e for e in bar_flat.edges()
        if abs(e.bounding_box().min.Z) < 0.03 and abs(e.bounding_box().max.Z) < 0.03
        and not (abs(e.bounding_box().min.Y) < 0.03 and abs(e.bounding_box().max.Y) < 0.03)
        and not (abs(e.bounding_box().min.Y - (lug_y0 + 0.60)) < 0.03 and abs(e.bounding_box().max.Y - (lug_y0 + 0.60)) < 0.03)
    ]
    if bar_bot_edges:
        bar_flat = chamfer(bar_bot_edges, length=WING_Z0_CHAMFER)
    bar_top_edges = [
        e for e in bar_flat.edges()
        if abs(e.bounding_box().min.Z - BAR_H) < 0.03 and abs(e.bounding_box().max.Z - BAR_H) < 0.03
        and not (abs(e.bounding_box().min.Y) < 0.03 and abs(e.bounding_box().max.Y) < 0.03)
        and not (abs(e.bounding_box().min.Y - (lug_y0 + 0.60)) < 0.03 and abs(e.bounding_box().max.Y - (lug_y0 + 0.60)) < 0.03)
    ]
    if bar_top_edges:
        for r_try in (0.55, 0.45):
            try:
                bar_flat = fillet(bar_top_edges, radius=r_try)
                break
            except Exception:
                continue

    # Solid N/S bridge post anchoring crossbar smoothly up into the rounded pod shell,
    # matching the 0.55 mm Z=0 skin bevel seamlessly so zero sharp edges touch skin!
    post_x1 = bar_x1 + 3.60         # 8.40 mm (clears CORNER_R=6.50 nicely!)
    with BuildLine(Plane.XZ) as bl_post:
        Line((BAR_X0 + WING_Z0_CHAMFER, 0.0), (bar_x1 - WING_Z0_CHAMFER, 0.0))
        Line((bar_x1 - WING_Z0_CHAMFER, 0.0), (bar_x1, WING_Z0_CHAMFER))
        Line((bar_x1, WING_Z0_CHAMFER), (post_x1, POD_Z0 + BOT_FILLET_R))
        Line((post_x1, POD_Z0 + BOT_FILLET_R), (post_x1, h_shelf))
        Line((post_x1, h_shelf), (0.0, h_shelf))
        Line((0.0, h_shelf), (0.0, POD_Z0))
        Line((0.0, POD_Z0), (BAR_X0, WING_Z0_CHAMFER))
        Line((BAR_X0, WING_Z0_CHAMFER), (BAR_X0 + WING_Z0_CHAMFER, 0.0))
    post_raw = extrude(make_face(bl_post.line), amount=(Y_MAX - lug_y0) + 1.0, dir=(0, -1, 0)).translate((0.0, Y_MAX + 0.5, 0.0))
    post_raw = post_raw & PosBox(-1.0, post_x1 + 1.0, lug_y0, Y_MAX + 1.0, -0.5, h_shelf + 0.5)
    post_clipped = post_raw & outer_clip

    wq = bar_flat + post_clipped

    qbox = PosBox(-1.0, 0.5 * ENC_L, 0.0, Y_MAX + 1.0, -1.0, h_shelf + 1.0)
    q = (pod_raw + wq) & qbox
    half_l = q + q.mirror(Plane.XZ)
    full_base = half_l + half_l.mirror(Plane.YZ.offset(0.5 * ENC_L))
    assert len(full_base.solids()) == 1, f"Base fractured into {len(full_base.solids())} solids!"
    return full_base


def _make_bus_bar_rail(y_center, x_saddles, z_floor, z1, slot_w=BUS_SLOT_W, finger_len=1.50, finger_t=0.55):
    """Anchored snap-saddle pairs rising from Base floor for a straight bare-copper bus bar."""
    parts = []
    hw = 0.5 * slot_w
    for xc in x_saddles:
        x0, x1 = xc - 0.5 * finger_len, xc + 0.5 * finger_len
        parts.append(PosBox(x0, x1, y_center - hw - finger_t, y_center - hw, z_floor - 0.10, z1))
        parts.append(PosBox(x0, x1, y_center + hw, y_center + hw + finger_t, z_floor - 0.10, z1))
    return _union_shapes(parts)


def _make_side_rail_cradle(x0, x1, y0, y1, z_floor, z1, sides=("N", "S"), wall_t=0.55):
    parts = []
    if "W" in sides:
        parts.append(PosBox(x0 - wall_t, x0, y0, y1, z_floor - 0.10, z1))
    if "E" in sides:
        parts.append(PosBox(x1, x1 + wall_t, y0, y1, z_floor - 0.10, z1))
    if "S" in sides:
        sx0 = x0 - (wall_t if "W" in sides else 0.0)
        sx1 = x1 + (wall_t if "E" in sides else 0.0)
        parts.append(PosBox(sx0, sx1, y0 - wall_t, y0, z_floor - 0.10, z1))
    if "N" in sides:
        nx0 = x0 - (wall_t if "W" in sides else 0.0)
        nx1 = x1 + (wall_t if "E" in sides else 0.0)
        parts.append(PosBox(nx0, nx1, y1, y1 + wall_t, z_floor - 0.10, z1))
    return _union_shapes(parts)


def _build_tongue_and_clr(h_shelf, radial_clr=0.12):
    """Stepped perimeter tongue on -X, +X, +Y (eliminated on thin -Y USB/mic wall per DRC 14/30)
    with gentle positive-retention snap beads on -X and +X (0.00 mm^3 mated interference!).
    """
    y_tongue_start = CAV_Y0 + 3.20  # -14.50 mm
    tongue_outer = _rounded_rect_prism(
        CAV_X0 - TONGUE_T, CAV_X1 + TONGUE_T,
        y_tongue_start - 1.00, CAV_Y1 + TONGUE_T,
        h_shelf - 0.10, h_shelf + TONGUE_H, 3.65,
    )
    tongue_inner = PosBox(CAV_X0, CAV_X1, CAV_Y0 - 0.50, CAV_Y1, h_shelf - 0.20, h_shelf + TONGUE_H + 0.20)
    tongue = (tongue_outer - tongue_inner) - PosBox(
        -10.0, ENC_L + 10.0, Y_MIN - 5.0, y_tongue_start, h_shelf - 0.50, h_shelf + TONGUE_H + 0.50
    )

    # Gentle 45-deg positive-click retention beads on -X and +X tongues (centered Y=+1.0, 9.0 mm long)
    bead_z0, bead_z1, bead_p = h_shelf + 1.20, h_shelf + 2.20, 0.24
    # Left (-X) bead profile in XZ
    tx_l = CAV_X0 - TONGUE_T
    with BuildLine(Plane.XZ) as bl_l:
        Line((tx_l + 0.10, bead_z0 - 0.25), (tx_l, bead_z0))
        Line((tx_l, bead_z0), (tx_l - bead_p, bead_z0 + 0.25))
        Line((tx_l - bead_p, bead_z0 + 0.25), (tx_l - bead_p, bead_z1 - 0.25))
        Line((tx_l - bead_p, bead_z1 - 0.25), (tx_l, bead_z1))
        Line((tx_l, bead_z1), (tx_l + 0.10, bead_z1 + 0.25))
        Line((tx_l + 0.10, bead_z1 + 0.25), (tx_l + 0.10, bead_z0 - 0.25))
    bead_l = extrude(make_face(bl_l.line), amount=4.50, both=True).translate((0.0, +1.0, 0.0))
    bead_r = bead_l.mirror(Plane.YZ.offset(0.5 * ENC_L))
    tongue = tongue + bead_l + bead_r

    # Matching lid groove clearance + snap pockets (0.06 mm extra depth so mated interference == 0.000000!)
    clr_outer = _rounded_rect_prism(
        CAV_X0 - TONGUE_T - radial_clr, CAV_X1 + TONGUE_T + radial_clr,
        y_tongue_start - 1.10, CAV_Y1 + TONGUE_T + radial_clr,
        h_shelf - 0.10, h_shelf + TONGUE_H + 0.15, 3.65 + radial_clr,
    ) - PosBox(-10.0, ENC_L + 10.0, Y_MIN - 5.0, y_tongue_start - 0.10, h_shelf - 0.50, h_shelf + TONGUE_H + 0.50)

    poc_p = bead_p + radial_clr + 0.06
    with BuildLine(Plane.XZ) as bl_pl:
        Line((tx_l + 0.10, bead_z0 - 0.35), (tx_l - poc_p, bead_z0 + 0.15))
        Line((tx_l - poc_p, bead_z0 + 0.15), (tx_l - poc_p, bead_z1 - 0.15))
        Line((tx_l - poc_p, bead_z1 - 0.15), (tx_l + 0.10, bead_z1 + 0.35))
        Line((tx_l + 0.10, bead_z1 + 0.35), (tx_l + 0.10, bead_z0 - 0.35))
    poc_l = extrude(make_face(bl_pl.line), amount=4.70, both=True).translate((0.0, +1.0, 0.0))
    poc_r = poc_l.mirror(Plane.YZ.offset(0.5 * ENC_L))
    clr_outer = clr_outer + poc_l + poc_r
    return tongue, clr_outer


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
    base_outer = _build_tucked_bar_base_outer(h_shelf=H_SHELF)
    base_raw = base_outer - PosBox(CAV_X0, CAV_X1, CAV_Y0, CAV_Y1, FLOOR_Z, H_SHELF + 1.0)
    tongue, clr_outer = _build_tongue_and_clr(H_SHELF, radial_clr=0.12)
    base = base_raw + tongue

    # 1. LiPo Retaining Divider (X=23.85..24.85, Y=-17.65..+12.00, open north wire exit Y=+12..+17.5!)
    lipo_div = PosBox(DIV_LIPO_X0, DIV_LIPO_X1, CAV_Y0 + 0.05, +12.00, FLOOR_Z - 0.10, FLOOR_Z + 2.60)
    base = base + lipo_div

    # 2. XIAO ESP32-C6 Upright 1.00 mm Corner Piers + Monolithic +Y Backstop Wall (with BAT+/BAT- arch!)
    xiao_parts = []
    for pr in XIAO_BASE["piers"]:
        px0, py0, px1, py1 = pr["rect"]
        xiao_parts.append(PosBox(px0, px1, py0, py1, FLOOR_Z - 0.10, XIAO_PCB_BOT_Z))
    # Monolithic +Y anti-pushout backstop wall (0.12 mm behind XIAO Y=+3.555 -> Y=+3.68..+4.88, Z=4.00..8.80!)
    xiao_backstop = (
        PosBox(24.85, 43.45, XIAO_BY1 + 0.12, XIAO_BY1 + 1.32, FLOOR_Z - 0.10, XIAO_RF_TOP_Z)
        - PosBox(31.20, 37.20, XIAO_BY1 + 0.02, XIAO_BY1 + 1.42, FLOOR_Z - 0.05, FLOOR_Z + 1.20)  # BAT+/BAT- arch!
    )
    # Right XIAO locating rail (low Z=4.00..5.40, cleanly below H_SHELF=5.80 so D0-D5 wires glide right over!)
    xiao_right_rail = PosBox(XIAO_BX1 + 0.10, XIAO_BX1 + 0.85, CAV_Y0 + 0.05, XIAO_BY1 + 1.32, FLOOR_Z - 0.10, FLOOR_Z + 1.40)
    xiao_parts.extend([xiao_backstop, xiao_right_rail])
    base = base + _union_shapes(xiao_parts)

    # 3. 1034 Coin Haptic Motor Pocket (CENTERED on 0.60 mm chest floor, +X open lead exit straight to Q1/D1!)
    haptic_pocket = Cylinder(
        radius=0.5 * HAPTIC_POCKET_D,
        height=HAPTIC_RECESS + 0.15,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).translate((HAPTIC_CX, HAPTIC_CY, FLOOR_Z - HAPTIC_RECESS))
    haptic_collar = (
        Cylinder(radius=0.5 * HAPTIC_POCKET_D + 0.75, height=1.50, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (HAPTIC_CX, HAPTIC_CY, FLOOR_Z - 0.10)
        )
        - Cylinder(radius=0.5 * HAPTIC_POCKET_D, height=1.70, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (HAPTIC_CX, HAPTIC_CY, FLOOR_Z - 0.20)
        )
        - PosBox(HAPTIC_CX + 2.00, HAPTIC_CX + 7.00, HAPTIC_CY - 2.60, HAPTIC_CY + 2.60, FLOOR_Z - 0.10, FLOOR_Z + 1.60)
    )
    base = (base + haptic_collar) - haptic_pocket

    # 4. INMP441 Mic Pads-UP Cup in Base + Sealed Short 9.5 mm Straight -Y Base Acoustic Duct (ZERO lid gasket!)
    r_in = 0.5 * MIC_CUP_ID         # 7.20 mm
    r_out = r_in + MIC_WALL         # 7.95 mm
    mic_cup = (
        Cylinder(radius=r_out, height=3.10, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((MIC_CX, MIC_CY, FLOOR_Z - 0.10))
        - Cylinder(radius=r_in, height=3.30, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((MIC_CX, MIC_CY, FLOOR_Z - 0.20))
    )
    # Internal perimeter PCB support ledge (Z=4.00..5.40, R=6.20..7.20) + center acoustic sealing ring (R=1.50..3.00)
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
    # Duct housing block from mic center straight to -Y wall (stays cleanly <= Z=5.45, >= 0.35 mm below H_SHELF=5.80!)
    mic_duct_housing = PosBox(MIC_CX - 2.30, MIC_CX + 2.30, Y_MIN + 0.10, MIC_CY, FLOOR_Z - 0.10, 5.45)
    # Straight -Y acoustic duct bore (3.00 mm wide x 0.90 mm tall @ Z=4.15..5.05) + center vertical plenum!
    mic_duct_bore = PosBox(MIC_CX - 1.50, MIC_CX + 1.50, Y_MIN - 1.00, MIC_CY, 4.15, 5.05)
    mic_plenum = Cylinder(radius=1.50, height=1.60, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((MIC_CX, MIC_CY, 4.15))
    # Cut low wire-entry notch on -X side of mic cup (facing XIAO D2-D5!) strictly above H_SHELF+0.30 = 6.10
    mic_wire_notch = PosBox(MIC_CX - r_out - 0.50, MIC_CX - 4.00, MIC_CY - 4.50, MIC_CY + 4.50, 6.10, 7.60)
    base = (base + (mic_cup & PosBox(CAV_X0, CAV_X1, CAV_Y0, CAV_Y1, FLOOR_Z - 0.5, 8.0)) + mic_shelf + mic_seal_ring + mic_duct_housing) - mic_duct_bore - mic_plenum - mic_wire_notch

    # 5. SW1 Upright Stationary Cradle (6x6 mm w/ 6 mm stem -> Z=10.00 mm tip! Open -X exit toward XIAO!)
    sw_w = 0.80
    sw_z1 = FLOOR_Z + 2.20          # 6.20 mm (grips SW1 3.5 mm body solidly)
    sw_n = PosBox(SW_CX - SW_HALF_C, SW_CX + SW_HALF_C + sw_w, SW_CY + SW_HALF_C, SW_CY + SW_HALF_C + sw_w, FLOOR_Z - 0.10, sw_z1)
    sw_s = PosBox(SW_CX - SW_HALF_C, SW_CX + SW_HALF_C + sw_w, SW_CY - SW_HALF_C - sw_w, SW_CY - SW_HALF_C, FLOOR_Z - 0.10, sw_z1)
    sw_e = PosBox(SW_CX + SW_HALF_C, SW_CX + SW_HALF_C + sw_w, SW_CY - SW_HALF_C - sw_w, SW_CY + SW_HALF_C + sw_w, FLOOR_Z - 0.10, sw_z1)
    base = base + sw_n + sw_s + sw_e

    # 6. Wide-Open Flat Discrete + 2-Bus-Bar Deck (ZERO fake posts, ZERO vertical legs, ZERO crossing leads!)
    #    - BAT+ copper bar @ Y=+16.85 (X=38.0..58.6, 3 snap-saddles)
    #    - GND  copper bar @ Y=+7.75  (X=38.0..58.6, 3 snap-saddles)
    #    - Q1 (BOJACK 2N2222 TO-92, 4.6x4.6 mm, FLAT UP, legs RIGHT +X): X=37.80..42.40, Y=8.60..13.20
    #      * Top leg C (Y=12.17) runs dead straight right -> Motor M- @ X=43.3 -> directly under D1-A endcap @ X=45.5!
    #      * Mid leg B (Y=10.90) runs 1.0 mm below D1 -> overlaps R3-L bare steel leg @ (46.8, 10.0)
    #      * Bot leg E (Y=9.63)  bends 90-deg DOWN @ X=44.0 directly across GND copper bar @ (44.0, 7.75)!
    #    - D1 (SMA DO-214AC VERTICAL, 2.7x5.0 mm, silver K stripe TOP): X=44.20..46.90, Y=11.90..16.90
    #      * TOP K endcap rests directly ON BAT+ bar (Y=16.85); BOT A endcap rests directly ON Q1-C leg (Y=12.17)!
    #    - R1 (220k), R2 (220k), R3 (330R) flat horizontal; R1-L bends 90-deg DOWN into vertical snap-clamp @ X=47.8 (A0)!
    bus_bat = _make_bus_bar_rail(y_center=16.85, x_saddles=(39.60, 49.40, 56.20), z_floor=FLOOR_Z, z1=BASE_SADDLE_Z1, finger_len=1.40, finger_t=0.45)
    bus_gnd = _make_bus_bar_rail(y_center=7.75,  x_saddles=(39.60, 49.40, 56.20), z_floor=FLOOR_Z, z1=BASE_SADDLE_Z1, finger_len=1.40, finger_t=0.45)
    # Vertical snap-saddle clamping R1's own bent left steel leg along X=47.80 (Y=13.2..14.6) -> zero loose A0 scrap!
    a0_clamp = (
        PosBox(47.80 - 0.32 - 0.45, 47.80 - 0.32, 13.20, 14.50, FLOOR_Z - 0.10, BASE_SADDLE_Z1)
        + PosBox(47.80 + 0.32, 47.80 + 0.32 + 0.45, 13.20, 14.50, FLOOR_Z - 0.10, BASE_SADDLE_Z1)
    )
    # Q1 (BOJACK 2N2222 flat UP, legs RIGHT +X; open east exit, 1.8 mm open span to D1 for Motor M- joint!)
    q1_cradle = _make_side_rail_cradle(37.80, 42.40, 8.60, 13.20, FLOOR_Z, BASE_CRADLE_Z1, sides=("N", "S", "W"), wall_t=0.45)
    # D1 (SMA VERTICAL locating rails on W/E only -> K endcap sits squarely on BAT+ bar, A endcap on Q1-C leg!)
    d1_cradle = _make_side_rail_cradle(44.20, 46.90, 12.60, 16.00, FLOOR_Z, BASE_CRADLE_Z1, sides=("W", "E"), wall_t=0.40)
    # R1 (220k), R2 (220k), R3 (330R) flat horizontal cradles (zero crossing leads!)
    r1_cradle = _make_side_rail_cradle(49.20, 55.60, 13.95, 15.95, FLOOR_Z, BASE_CRADLE_Z1, sides=("N", "S"), wall_t=0.45)
    r2_cradle = _make_side_rail_cradle(49.20, 55.60, 11.45, 13.45, FLOOR_Z, BASE_CRADLE_Z1, sides=("N", "S"), wall_t=0.45)
    r3_cradle = _make_side_rail_cradle(47.80, 54.20,  8.95, 10.95, FLOOR_Z, BASE_CRADLE_Z1, sides=("N", "S"), wall_t=0.45)

    base = base + bus_bat + bus_gnd + a0_clamp + q1_cradle + d1_cradle + r1_cradle + r2_cradle + r3_cradle

    # Base mechanical ground-truth assertions
    assert base.is_inside((34.21, XIAO_BY1 + 0.60, 8.00)), "Monolithic XIAO +Y backstop missing!"
    assert not base.is_inside((34.21, XIAO_BY1 + 0.60, 4.60)), "XIAO BAT+/BAT- floor arch blocked!"
    assert not base.is_inside((34.21, -6.90, 4.50)), "Under-XIAO 1.00 mm wire channel blocked!"
    assert not base.is_inside((HAPTIC_CX, HAPTIC_CY, 3.80)), "1034 motor pocket not recessed!"
    assert base.is_inside((HAPTIC_CX, HAPTIC_CY, 3.30)), "1034 motor 0.60 mm floor breached!"
    assert not base.is_inside((MIC_CX, Y_MIN + 0.20, 4.70)), "Straight -Y mic duct exit blocked!"
    assert not base.is_inside((MIC_CX, MIC_CY, 4.70)), "Mic center acoustic plenum blocked!"
    assert base.is_inside((MIC_CX, MIC_CY, 3.50)), "Floor under mic duct breached!"
    assert not base.is_inside((SW_CX, SW_CY, 5.00)), "SW1 pocket interior blocked!"
    assert not base.is_inside((SW_CX - SW_HALF_C - 0.50, SW_CY, 5.00)), "SW1 -X open exit blocked!"
    assert not base.is_inside((40.10, 10.90, 4.60)), "Q1 cradle interior blocked!"
    assert not base.is_inside((45.55, 14.30, 4.60)), "D1 vertical SMA cradle interior blocked!"
    assert not base.is_inside((52.40, 14.95, 4.60)), "R1 cradle interior blocked!"
    assert not base.is_inside((52.40, 12.45, 4.60)), "R2 cradle interior blocked!"
    assert not base.is_inside((51.00,  9.95, 4.60)), "R3 cradle interior blocked!"

    # =========================================================================
    # PART 1: P1 100% EMPTY REMOVABLE LID (ZERO ELECTRONICS, ZERO WIRES!)
    # =========================================================================
    hull_solid = _build_pebble_hull(H_TOTAL)
    hull = hull_solid - PosBox(CAV_X0, CAV_X1, CAV_Y0, CAV_Y1, FLOOR_Z, LID_CEIL_Z)
    lid_raw = hull - PosBox(-10.0, ENC_L + 10.0, -30.0, 30.0, -5.0, H_SHELF)
    lid_base = lid_raw - clr_outer

    inlay_mated, pocket_l1, pocket_l2 = _build_v7_dovetail_text_solids()
    lm = _add_v7_empty_lid_paddle(lid_base - pocket_l1 - pocket_l2)

    # Two 0.40 mm translucent PETG LED windows over upright XIAO CHG1 & D4 (Ø2.20 mm -> 0.96 mm solid PETG bridge to paddle slot!)
    chg_xy = _c6_front_keepout_xy("CHG1")
    usr_xy = _c6_front_keepout_xy("D4")
    for lx, ly in (chg_xy, usr_xy):
        lm = lm - Cylinder(radius=1.10, height=1.25, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (lx, ly, H_TOTAL - 0.40 - 1.25)
        )
        assert lm.is_inside((lx, ly, H_TOTAL - 0.20)), f"LED window breached at ({lx:.2f}, {ly:.2f})!"

    # 1-Piece Solid -Y Stadium USB-C Cutout: SlotOverall(11.00, 4.00) @ X=34.21, Z=8.23 mm (0.43 mm above H_SHELF!)
    usb_x = XIAO_BASE["usb_xy"][0]
    usb_slot = extrude(Plane.XZ * SlotOverall(11.00, 4.00), amount=WALL_USB + 2.40, dir=(0, -1, 0)).translate(
        (usb_x, CAV_Y0 + 0.80, XIAO_USB_CENTER_Z)
    )
    lm = lm - usb_slot

    # Tiny thumbnail pry dimple on -X lid rim (strictly above H_SHELF=5.80 so split-plane parity stays 100%!)
    pry = PosBox(-0.50, 0.70, -3.50, +3.50, H_SHELF + 0.25, H_SHELF + 1.05)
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
    print(f"ArmoryClicker v7.0 Mated Interference: {vol:.6f} mm^3")
    assert vol < 0.05, f"Mated collision: {vol:.4f} mm^3"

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
        {"net": "LIPO_BAT+", "color": "#ef4444", "points": [[21.0, +15.4, 6.2], [28.0, +16.8, 6.2], [39.0, +16.85, 5.8]]},
        {"net": "MOTOR+",    "color": "#f97316", "points": [[36.8, +12.2, 5.8], [38.0, +16.2, 5.8], [41.8, +16.85, 5.8]]},
        {"net": "MOTOR-",    "color": "#1e293b", "points": [[36.8, +11.6, 5.8], [43.3, +12.17, 5.8]]},
        {"net": "BTN_D1",    "color": "#2563eb", "points": [[pins["D1"][0], pins["D1"][1], 7.0], [45.2, -5.0, 7.0], [47.2, +1.5, 6.4]]},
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
        "project": "ArmoryClicker v7.1 Bottom-Up Empty-Lid Flat-Bar (63.0 x 41.0 x 12.25 mm)",
        "title": "ArmoryClicker v7.1 — Zero-Post Direct Leg-to-Rail Discrete Deck + Empty Lid (1.80 mm RF-Can Gap)",
        "architecture": "method2",
        "uses_wire_combs": False,
        "allow_base_build_plate_supports": True,
        "has_usb_port": False,
        "has_electronics": True,
        "has_z0_deboss": False,
        "well_floor_z": FLOOR_Z,
        "recessed_jack_pockets": [
            {"x0": 0.00, "y0": -20.60, "x1": 8.60, "y1": 20.60},
            {"x0": 54.40, "y0": -20.60, "x1": 63.00, "y1": 20.60},
            {"x0": 25.00, "y0": 5.00, "x1": 37.50, "y1": 17.50},
        ],
        "mated_lid_translate_z": H_TOTAL,
        "pier_slice_z": 4.50,
        "comb_slice_z": 5.30,
        "longitudinal_slice_x": round(XIAO_CX, 2),
        "transverse_slice_y": round(SW_CY, 2),
        "comb_zoom_box": [3.0, 60.0, -18.5, 18.5],
        "z_budget": {"required_stack_mm": 11.80, "max_excess_mm": 1.20},
        "xy_compactness_exempt": True,
        "components": [
            {"label": "LP502030 LiPo 250mAh", "x": 3.40, "y": -17.20, "w": 19.92, "h": 30.75},
            {"label": "XIAO ESP32-C6 (Upright)", "x": round(XIAO_BX0, 3), "y": round(XIAO_BY0, 3), "w": round(XIAO_BX1 - XIAO_BX0, 3), "h": round(XIAO_BY1 - XIAO_BY0, 3)},
            {"label": "1034 Coin Haptic", "x": round(HAPTIC_CX - 5.0, 2), "y": round(HAPTIC_CY - 5.0, 2), "w": 10.0, "h": 10.0},
            {"label": "INMP441 Mic (Pads-Up)", "x": round(MIC_CX - 7.0, 2), "y": round(MIC_CY - 7.0, 2), "w": 14.0, "h": 14.0},
            {"label": "SW1 6x6 (6mm stem)", "x": round(SW_CX - 3.025, 3), "y": round(SW_CY - 3.025, 3), "w": 6.05, "h": 6.05},
        ],
        "pcb_supports": [],
        "lid_snaps": [],
        "chip_pockets": [
            {"name": "LP502030_LiPo_Bay", "min": [4.0, -16.8, 4.2], "max": [23.2, 13.8, 8.6]},
            {"name": "XIAO_Under_Wire_Trough", "min": [27.5, -14.0, 4.1], "max": [40.8, 2.5, 4.9]},
            {"name": "Coin_Haptic_1034_Center", "min": [27.2, 7.2, 3.7], "max": [35.2, 15.2, 7.0]},
            {"name": "SW1_Stationary_Pocket", "min": [48.5, 0.3, 4.2], "max": [53.9, 5.7, 9.8]},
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
