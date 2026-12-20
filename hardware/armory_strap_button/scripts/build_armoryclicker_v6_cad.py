"""
build_armoryclicker_v6_cad.py
CANONICAL PRODUCTION CAD GENERATOR — ArmoryClicker Rev v6.0 (Clean-Deck + Anchored Bus-Bar Edition).

Self-contained (zero runtime imports from legacy v3/v4/v5 scripts).
ArmoryClicker v6.0: 2-Part Front-Housing-First Architecture (48.80 x 38.60 x 14.10 mm, 66.90 mm Wings)
  What changed vs v5.3 (fixing EVERY real bench failure Dave hit on v5.2):
  1. ZERO components under XIAO ESP32-C6 except the 1034 coin motor under the SOUTH half!
     The north half directly under XIAO's BAT+/BAT- pads (Y=-4.50..+4.58) is a 4.04 mm EMPTY CANYON.
  2. Button paddle COMPLETELY ISOLATED off the XIAO footprint (PADDLE_Y0=+6.30..+15.80, 21.60 x 9.50 mm).
     No XIAO pressure or solder height can EVER push the button out of flush!
  3. ALL 4 XIAO ceiling piers + 2 solid +Y anti-pushout backstop walls built directly INSIDE P1
     (Z=7.64..12.35, open center gap X=30.2..40.2) -> zero USB-C pushout even when P1 is open!
  4. R1 (220k), R2 (220k), R3 (330R), D1 (SMA M7/ES1J) moved onto P1's wide-open former-MK2 ceiling
     (+Y Bay 1, >= 1.95 mm clear above LP502030 top) WITH 3 anchored bare-copper BUS-BAR channels
     (BAT+, GND, M-) + A0 junction post -> EVERY solder joint is a 1-on-1 joint on an anchored straight rail!
  5. Q1 (BOJACK 2N2222, bench-verified E-B-C, flat face UP, legs pointing -X) moved to P2 North Bay
     next to the SW1 stalk (8.35 mm vertical headroom, zero XIAO overlap, 1 wire per leg).
  6. Preserves all v5.2 skin ergonomics: 1.40 mm (80%) straight-strap bridge, R=18.3 mm ski-tip wings,
     0.55 mm continuous Z=0 skin bevel, R=2.40 mm wing tips, R=0.55 mm strap-top roll, R=2.00 mm rounded belly.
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
# 1. v6.0 ENVELOPE & SHARED CONSTANTS (mm)
# =============================================================================
ENC_L = 48.80
ENC_W = 38.60
Y_MIN = -0.5 * ENC_W            # -19.30 mm
Y_MAX = +0.5 * ENC_W            # +19.30 mm
CORNER_R = 6.50
LID_PEBBLE_CHAMFER = 1.65
LID_PEBBLE_FILLET_R = 2.60
OUTER_Z0_CHAMFER = 0.90

WALL_X_L = 4.30
WALL_X_R = 4.48
WALL_POS_Y = 3.30
WALL_USB = 2.70

CAV_X0 = WALL_X_L               # 4.30 mm
CAV_X1 = ENC_L - WALL_X_R       # 44.32 mm
CAV_Y0 = Y_MIN + WALL_USB       # -16.60 mm
CAV_Y1 = Y_MAX - WALL_POS_Y     # +16.00 mm

FLOOR_T = 1.00
POD_Z0 = 3.00                   # 1.40 mm straight-strap gap (80% of 1.75 mm Polar silicone strap)
BOT_FILLET_R = 2.00             # Full-radius rounded pod belly
FLOOR_Z = POD_Z0 + FLOOR_T      # 4.00 mm interior cavity floor
TONGUE_H = 3.20                 # Z = 8.50..11.70 mm
TONGUE_T = 1.45
ROOF_T = 1.75
H_SHELF = POD_Z0 + 5.50         # 8.50 mm
LID_CEIL_Z = POD_Z0 + 9.35      # 12.35 mm
H_TOTAL = LID_CEIL_Z + ROOF_T   # 14.10 mm total mated height

# Flush Polar Strap Wings (66.90 mm overall, ONLY outer crossbars flat on Z=0!)
WING_EXT = 9.05
BAR_OUTER_X = -WING_EXT         # -9.05 mm
BAR_W_X = 3.00
BAR_H = 1.60                    # 1.40 mm clear gap under POD_Z0=3.00
WING_Z0_CHAMFER = 0.55
SLOT_LEN_Y = 32.60
WING_BUTT_H = POD_Z0 + 4.70     # 7.70 mm

# Bay divider wall
DIV1_X0, DIV1_X1 = 24.90, 26.10

# Single-Mic MK1 (INMP441 Ø14.0 mm, chin-facing -Y 45-deg A2 corner snorkel)
MIC_CUP_ID = 14.40
MIC_WALL = 1.00
MIC_CX = 13.80
MIC_CY_MK1 = -7.90              # Cup outer edge ends at Y = +0.30 mm

# XIAO ESP32-C6 inside P1 Front Housing (components UP toward P1 roof, belly_down=False)
C6 = component_lib.load("xiao_esp32_c6")
C6_FRONT = dict(C6)
C6_FRONT["pier_height_mm"] = 3.46
XIAO_CLR = float(C6["pocket_clearance_xy_mm"])  # 0.22 mm
XIAO_L = float(C6["length"])                    # 20.955 mm
XIAO_W = float(C6["width"])                     # 17.78 mm
XIAO_CX = DIV1_X1 + XIAO_CLR + 0.5 * XIAO_W     # 35.21 mm
XIAO_CY = CAV_Y0 + XIAO_CLR + 0.5 * XIAO_L      # -5.9025 mm
XIAO_FR = component_lib.place(
    C6_FRONT, cx=XIAO_CX, cy=XIAO_CY, belly_down=False, rotation_deg=-90.0, well_floor_z=0.0
)
XIAO_BX0, XIAO_BY0, XIAO_BX1, XIAO_BY1 = XIAO_FR["bbox"]  # [26.32, -16.38, 44.10, +4.575]
XIAO_CEIL_Z = POD_Z0 + 10.10    # 13.10 mm
XIAO_PCB_TOP_Z = POD_Z0 + 6.64  # 9.64 mm
XIAO_PCB_BOT_Z = POD_Z0 + 5.04  # 8.04 mm

# 1034 Coin Haptic Motor in P2 Chest Backplate (ONLY component under XIAO!)
HAPTIC_CX = XIAO_CX             # 35.21 mm
HAPTIC_CY = -10.90              # Pocket Y=-16.20..-5.60
HAPTIC_POCKET_D = 10.60
HAPTIC_RECESS = 0.40            # Leaves 0.60 mm solid PETG chest floor

# Isolated Living-Hinge Button Paddle — COMPLETELY NORTH OF XIAO (Y=+6.30..+15.80, ZERO overlap!)
HINGE_X0 = 22.20
SLOT_GAP = 0.34
HINGE_THICK = 0.60              # 3 layers @ 0.20 mm
PADDLE_Y0 = 6.30
PADDLE_Y1 = 15.80
PADDLE_X1 = 43.80
PADDLE_CORNER_R = 2.60
BTN_CX = 33.40
BTN_CY = 0.5 * (PADDLE_Y0 + PADDLE_Y1)  # +11.05 mm

SW_BODY_W = 6.05
SW_CRADLE_CLR = 0.14
SW_HALF_C = 0.5 * (SW_BODY_W + 2.0 * SW_CRADLE_CLR)  # 3.165 mm
SW_CX = 38.60
SW_CY = BTN_CY                  # +11.05 mm
SW_STEM_TIP_Z = POD_Z0 + 4.24   # 7.24 mm
SW_PLUNGER_TOP_Z = POD_Z0 + 4.00  # 7.00 mm (0.24 mm free travel!)

# P2 North Bay Q1 (BOJACK 2N2222 E-B-C, laid flat, legs pointing -X toward DIV1 open notch!)
Q1_X0, Q1_X1 = 27.60, 32.60
Q1_Y0, Q1_Y1 = 8.45, 13.45
RAIL_W = 0.60
P2_RAIL_TOP_Z = FLOOR_Z + 1.50  # 5.50 mm

# P1 Ceiling Bus-Bar & Discrete Component Deck (+Y Bay 1, former MK2 zone)
# All features hang down from LID_CEIL_Z=12.35 to >= 10.95 (>= 1.95 mm clear above LP502030 top @ 9.00!)
P1_CRADLE_Z0 = LID_CEIL_Z - 1.40   # 10.95 mm
P1_SADDLE_Z0 = LID_CEIL_Z - 1.20   # 11.15 mm
BUS_SLOT_W = 0.64                  # Snaps 0.55 mm clipped 1/4W resistor lead / 22-24 AWG solid Cu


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


def _build_v6_dovetail_text_solids():
    """2-layer 42-deg support-free mechanical-lock inlay & pocket solids ("ARMORY / CLICK / V6.0")."""
    text_specs = [
        ("ARMORY", 3.9, 12.4, -3.7),
        ("CLICK", 3.9, 12.4, 0.0),
        ("V6.0", 3.9, 12.4, +3.7),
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
    print(f"v6.0 Text L2 (+0.26 mm) Bounds: X=[{bb_p26.min.X:.2f}, {bb_p26.max.X:.2f}], Y=[{bb_p26.min.Y:.2f}, {bb_p26.max.Y:.2f}]")
    assert 3.40 <= bb_p26.min.X and bb_p26.max.X <= 21.40, f"Text X exceeds flat [3.40, 21.40] roof!"
    assert -5.60 <= bb_p26.min.Y and bb_p26.max.Y <= 5.60, f"Text Y exceeds [-5.60, +5.60] safe zone!"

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


def _build_v6_base_outer(h_shelf, h_buttress=WING_BUTT_H):
    """Exact proven v5.2 skin-friendly wings + 80% straight-strap bridge + R=2.00 mm rounded belly."""
    pod_raw = _rounded_rect_prism(0.0, ENC_L, Y_MIN, Y_MAX, POD_Z0, h_shelf, CORNER_R)
    pod_bot_edges = [
        e for e in pod_raw.edges()
        if abs(e.bounding_box().min.Z - POD_Z0) < 0.03 and abs(e.bounding_box().max.Z - POD_Z0) < 0.03
    ]
    pod_raw = fillet(pod_bot_edges, radius=BOT_FILLET_R)

    lug_y0 = 0.5 * SLOT_LEN_Y         # 16.30 mm
    xe = CORNER_R + 1.0               # 7.50 mm
    bar_in_x = BAR_OUTER_X + BAR_W_X  # -6.05 mm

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
        amount=h_buttress + 2.0,
    )
    rail_outer_corner = [
        e for e in rail_prism.edges()
        if abs(e.bounding_box().min.X - (-WING_EXT)) < 0.05 and abs(e.bounding_box().max.X - (-WING_EXT)) < 0.05
        and abs(e.bounding_box().min.Y - Y_MAX) < 0.05 and abs(e.bounding_box().max.Y - Y_MAX) < 0.05
    ]
    if rail_outer_corner:
        rail_prism = fillet(rail_outer_corner, radius=2.40)

    z_arc0 = 0.00
    z_arc1 = POD_Z0 + BOT_FILLET_R
    dx_arc = CORNER_R - bar_in_x
    dz_arc = z_arc1 - z_arc0
    r_arc = (dx_arc ** 2 + dz_arc ** 2) / (2.0 * dz_arc)
    xm_arc = bar_in_x + 0.5 * dx_arc
    zm_arc = z_arc0 + r_arc - math.sqrt(r_arc ** 2 - (0.5 * dx_arc) ** 2)

    slope = (h_buttress - BAR_H) / (CORNER_R - (-WING_EXT))
    z_far = BAR_H - slope * 1.0
    with BuildLine(Plane.XZ) as bl_env:
        Line((-WING_EXT - 1.0, z_arc0), (bar_in_x, z_arc0))
        ThreePointArc((bar_in_x, z_arc0), (xm_arc, zm_arc), (CORNER_R, z_arc1))
        Line((CORNER_R, z_arc1), (xe + 1.0, z_arc1))
        Line((xe + 1.0, z_arc1), (xe + 1.0, h_buttress))
        Line((xe + 1.0, h_buttress), (CORNER_R, h_buttress))
        Line((CORNER_R, h_buttress), (-WING_EXT - 1.0, z_far))
        Line((-WING_EXT - 1.0, z_far), (-WING_EXT - 1.0, z_arc0))
    rail_solid = rail_prism & extrude(make_face(bl_env.line), amount=30.0, both=True)

    rail_top_edges = [
        e for e in rail_solid.edges()
        if (abs(e.bounding_box().min.Y - lug_y0) < 0.05 and abs(e.bounding_box().max.Y - lug_y0) < 0.05
            or abs(e.bounding_box().min.Y - Y_MAX) < 0.05 and abs(e.bounding_box().max.Y - Y_MAX) < 0.05)
        and e.bounding_box().min.Z > BAR_H + 0.02 and e.bounding_box().max.X < CORNER_R + 0.05
    ]
    if rail_top_edges:
        for r_try in (0.60, 0.45):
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

    rail_bot_arc = [
        e for e in wq.edges()
        if (abs(e.bounding_box().min.Y - lug_y0) < 0.05 and abs(e.bounding_box().max.Y - lug_y0) < 0.05
            or abs(e.bounding_box().min.Y - Y_MAX) < 0.05 and abs(e.bounding_box().max.Y - Y_MAX) < 0.05)
        and e.bounding_box().min.X >= bar_in_x - 0.15 and e.bounding_box().max.X <= CORNER_R + 0.05
        and e.bounding_box().max.Z > 1.00 and e.bounding_box().min.Z < z_arc1 - 0.05
    ]
    if rail_bot_arc:
        for r_try in (0.65, 0.50, 0.40):
            try:
                wq = fillet(rail_bot_arc, radius=r_try)
                break
            except Exception:
                continue

    qbox = Box(0.5 * ENC_L + WING_EXT + 1.0, Y_MAX + 1.0, h_shelf + 2.0, align=(Align.MIN, Align.MIN, Align.MIN)).translate(
        (-WING_EXT - 1.0, 0.0, -1.0)
    )
    q = (pod_raw + wq) & qbox
    half_l = q + q.mirror(Plane.XZ)
    full_base = half_l + half_l.mirror(Plane.YZ.offset(0.5 * ENC_L))
    assert len(full_base.solids()) == 1, f"Base fractured into {len(full_base.solids())} solids!"
    return full_base


def _add_v6_mk1_cup_proud_pads(lid_mated, lid_ceil_z, h_total, hull_clip, clr_outer):
    """Single-Mic MK1 (-Y chin-facing 45-deg A2 corner snorkel) Ø14.40 mm 360-deg cup, 0.85 mm proud-pad rim."""
    mic_cy = MIC_CY_MK1  # -7.90 mm (cup outer edge Y = +0.30 mm)
    r_in = 0.5 * MIC_CUP_ID
    r_out = r_in + MIC_WALL
    seal_z0 = lid_ceil_z - 0.75
    cup_z0 = seal_z0 - 0.85

    cup = (
        Cylinder(radius=r_out, height=(lid_ceil_z - cup_z0) + 0.20, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (MIC_CX, mic_cy, cup_z0)
        )
        - Cylinder(radius=r_in, height=(lid_ceil_z - cup_z0) + 0.40, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (MIC_CX, mic_cy, cup_z0 - 0.20)
        )
    )
    cup = cup & PosBox(CAV_X0 + 0.15, CAV_X1 - 0.15, CAV_Y0 + 0.15, CAV_Y1 - 0.10, cup_z0 - 0.5, lid_ceil_z + 0.5)

    seal_ring = (
        Cylinder(radius=3.00, height=(lid_ceil_z + 0.15) - seal_z0, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (MIC_CX, mic_cy, seal_z0)
        )
        - Cylinder(radius=1.50, height=(lid_ceil_z + 0.30) - seal_z0 + 0.15, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (MIC_CX, mic_cy, seal_z0 - 0.15)
        )
    )
    lid_mated = lid_mated + cup + seal_ring

    tx_end, ty_end = 1.90, -17.40
    duct_amt, rib_len = 19.00, 16.80
    dx, dy = tx_end - MIC_CX, ty_end - mic_cy
    angle_deg = math.degrees(math.atan2(dy, dx))

    port_plenum = Cylinder(
        radius=1.50, height=(lid_ceil_z + 1.05) - (seal_z0 - 0.30), align=(Align.CENTER, Align.CENTER, Align.MIN),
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
        make_face(Plane.YZ * Polyline(*gable_pts, close=True)), amount=duct_amt, dir=(1, 0, 0),
    ).rotate(Axis.Z, angle_deg).translate((MIC_CX, mic_cy, 0.0))

    rib = PosBox(0.0, rib_len, -2.30, +2.30, seal_z0, lid_ceil_z + 0.20).rotate(Axis.Z, angle_deg).translate((MIC_CX, mic_cy, 0.0))
    rib = rib & hull_clip
    lid_mated = lid_mated + rib
    if clr_outer is not None:
        lid_mated = lid_mated - clr_outer
    lid_mated = lid_mated - port_plenum - duct
    return lid_mated


def _add_v6_isolated_paddle_and_sw1(lid_mated, lid_ceil_z, h_total):
    """Isolated 21.60 x 9.50 mm living-hinge paddle STRICTLY NORTH of XIAO (Y=+6.30..+15.80, ZERO overlap!)."""
    pad_outer = _rounded_rect_prism(
        HINGE_X0 - 4.0, PADDLE_X1 + SLOT_GAP, PADDLE_Y0 - SLOT_GAP, PADDLE_Y1 + SLOT_GAP,
        lid_ceil_z - 0.25, h_total + 0.35, PADDLE_CORNER_R + SLOT_GAP,
    )
    pad_inner = _rounded_rect_prism(
        HINGE_X0 - 4.0, PADDLE_X1, PADDLE_Y0, PADDLE_Y1,
        lid_ceil_z - 0.35, h_total + 0.45, PADDLE_CORNER_R,
    )
    u_slot = (pad_outer - pad_inner).intersect(
        PosBox(
            HINGE_X0, PADDLE_X1 + SLOT_GAP + 1.0,
            PADDLE_Y0 - SLOT_GAP - 1.0, PADDLE_Y1 + SLOT_GAP + 1.0,
            lid_ceil_z - 0.30, h_total + 0.40,
        )
    )

    # Two 2.80 mm outer living-hinge straps (0.60 mm = 3 layers), 3.90 mm center slit
    strap_w = 2.80
    hinge_relief_bot = PosBox(
        HINGE_X0 - 0.20, HINGE_X0 + 3.40,
        PADDLE_Y0, PADDLE_Y0 + strap_w,
        lid_ceil_z - 0.10, h_total - HINGE_THICK,
    )
    hinge_relief_top = PosBox(
        HINGE_X0 - 0.20, HINGE_X0 + 3.40,
        PADDLE_Y1 - strap_w, PADDLE_Y1,
        lid_ceil_z - 0.10, h_total - HINGE_THICK,
    )
    slit_len = (PADDLE_Y1 - PADDLE_Y0) - 2.0 * strap_w + 0.34  # 4.24 mm
    hinge_split = extrude(
        Plane.XY.offset(lid_ceil_z - 0.25) * SlotOverall(slit_len, SLOT_GAP).rotate(Axis.Z, 90.0),
        amount=(h_total - lid_ceil_z) + 0.65,
    ).translate((HINGE_X0 + 0.5 * SLOT_GAP, BTN_CY, 0.0))

    # Tactile moat & 2 grip bars sized cleanly for 9.50 mm paddle height
    moat_out = _rounded_rect_prism(BTN_CX - 8.20, BTN_CX + 8.20, BTN_CY - 3.90, BTN_CY + 3.90, h_total - 0.45, h_total + 0.25, 1.80)
    moat_in = _rounded_rect_prism(BTN_CX - 7.10, BTN_CX + 7.10, BTN_CY - 2.90, BTN_CY + 2.90, h_total - 0.50, h_total + 0.35, 1.00)
    tactile_moat = moat_out - moat_in

    grip_cuts = None
    for dy in (-1.35, +1.35):
        g = extrude(Plane.XY.offset(h_total - 0.45) * SlotOverall(9.60, 1.10), amount=0.70).translate((BTN_CX, BTN_CY + dy, 0.0))
        grip_cuts = g if grip_cuts is None else (grip_cuts + g)

    lid_mated = lid_mated - u_slot - (hinge_relief_bot + hinge_relief_top) - hinge_split - tactile_moat - grip_cuts

    # Upside-down SW1 3-wall U-cradle glued under paddle @ (38.60, +11.05), -X open for wired legs
    wall_t = 0.90
    cradle_z0 = lid_ceil_z - 1.60  # 10.75 mm
    top_bar = PosBox(SW_CX - SW_HALF_C, SW_CX + SW_HALF_C + wall_t, SW_CY + SW_HALF_C, SW_CY + SW_HALF_C + wall_t, cradle_z0, lid_ceil_z + 0.20)
    bot_bar = PosBox(SW_CX - SW_HALF_C, SW_CX + SW_HALF_C + wall_t, SW_CY - SW_HALF_C - wall_t, SW_CY - SW_HALF_C, cradle_z0, lid_ceil_z + 0.20)
    right_wall = PosBox(SW_CX + SW_HALF_C, SW_CX + SW_HALF_C + wall_t, SW_CY - SW_HALF_C - wall_t, SW_CY + SW_HALF_C + wall_t, cradle_z0, lid_ceil_z + 0.20)

    out = lid_mated + top_bar + bot_bar + right_wall

    # Assertions proving ZERO XIAO overlap & crisp paddle
    assert out.is_inside((SW_CX, 0.0, H_TOTAL - 0.40)), "Fixed roof directly over XIAO center missing!"
    assert out.is_inside((SW_CX, +4.00, H_TOTAL - 0.40)), "Fixed roof over XIAO north edge missing!"
    assert out.is_inside((HINGE_X0 + 1.60, PADDLE_Y0 + 1.40, h_total - 0.30)), "Bottom hinge strap missing!"
    assert out.is_inside((HINGE_X0 + 1.60, PADDLE_Y1 - 1.40, h_total - 0.30)), "Top hinge strap missing!"
    assert not out.is_inside((HINGE_X0 + 1.60, PADDLE_Y0 + 1.40, h_total - 0.72)), "0.60 mm hinge relief too thick!"
    assert not out.is_inside((HINGE_X0 + 0.5 * SLOT_GAP, BTN_CY, h_total - 0.35)), "0.34 mm center slit blocked!"
    assert out.is_inside((SW_CX + SW_HALF_C + 0.45, SW_CY, cradle_z0 + 0.50)), "SW1 +X wall missing!"
    assert not out.is_inside((SW_CX - SW_HALF_C - 0.45, SW_CY, cradle_z0 + 0.50)), "SW1 -X exit must be open!"
    return out


def _make_bus_bar_rail(y_center, x_saddles, z_ceil, z0, slot_w=BUS_SLOT_W, finger_len=1.60, finger_t=0.65):
    """Build anchored snap-saddle pairs on P1 ceiling for a bare-copper straight bus bar (zero floating T/Y!)."""
    parts = []
    hw = 0.5 * slot_w
    for xc in x_saddles:
        x0, x1 = xc - 0.5 * finger_len, xc + 0.5 * finger_len
        parts.append(PosBox(x0, x1, y_center - hw - finger_t, y_center - hw, z0, z_ceil + 0.15))
        parts.append(PosBox(x0, x1, y_center + hw, y_center + hw + finger_t, z0, z_ceil + 0.15))
    return _union_shapes(parts)


def _make_side_rail_cradle(x0, x1, y0, y1, z0, z_top, sides=("N", "S"), wall_t=RAIL_W):
    """Open-ended low locating rails (N=+Y, S=-Y, W=-X, E=+X)."""
    parts = []
    if "W" in sides:
        parts.append(PosBox(x0 - wall_t, x0, y0, y1, z0, z_top))
    if "E" in sides:
        parts.append(PosBox(x1, x1 + wall_t, y0, y1, z0, z_top))
    if "S" in sides:
        sx0 = x0 - (wall_t if "W" in sides else 0.0)
        sx1 = x1 + (wall_t if "E" in sides else 0.0)
        parts.append(PosBox(sx0, sx1, y0 - wall_t, y0, z0, z_top))
    if "N" in sides:
        nx0 = x0 - (wall_t if "W" in sides else 0.0)
        nx1 = x1 + (wall_t if "E" in sides else 0.0)
        parts.append(PosBox(nx0, nx1, y1, y1 + wall_t, z0, z_top))
    return _union_shapes(parts)


def _build_smooth_slip_tongue_and_clr(h_shelf, radial_clr=0.12):
    y_tongue_start = CAV_Y0 + 3.00  # -13.60 mm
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
        CAV_X0 - TONGUE_T - radial_clr, CAV_X1 + TONGUE_T + radial_clr,
        y_tongue_start - 1.10, CAV_Y1 + TONGUE_T + radial_clr,
        h_shelf - 0.10, h_shelf + TONGUE_H + 0.15, 3.65 + radial_clr,
    ) - PosBox(-10.0, ENC_L + 10.0, Y_MIN - 5.0, y_tongue_start - 0.10, h_shelf - 0.50, h_shelf + TONGUE_H + 0.50)
    return tongue, clr_outer


# =============================================================================
# 3. MAIN v6.0 BUILD
# =============================================================================
def build_v6_production(artifact_dir=DEFAULT_ARTIFACT_DIR):
    # =========================================================================
    # PART 2: P2 WINGED CHEST BACKPLATE (Clean deck under XIAO + Q1 North Bay!)
    # =========================================================================
    base_outer = _build_v6_base_outer(h_shelf=H_SHELF, h_buttress=WING_BUTT_H)
    base_raw = base_outer - PosBox(CAV_X0, CAV_X1, CAV_Y0, CAV_Y1, FLOOR_Z, H_SHELF + 1.0)

    tongue, clr_outer = _build_smooth_slip_tongue_and_clr(H_SHELF, radial_clr=0.12)
    ang_mk1 = math.degrees(math.atan2(-17.40 - MIC_CY_MK1, 1.90 - MIC_CX))
    mk1_tongue_notch = (
        PosBox(8.00, 19.50, -3.40, +3.40, LID_CEIL_Z - 1.35, H_SHELF + TONGUE_H + 0.40)
        .rotate(Axis.Z, ang_mk1)
        .translate((MIC_CX, MIC_CY_MK1, 0.0))
    )
    base = base_raw + (tongue - mk1_tongue_notch)

    # Stepped DIV1 guide wall w/ low 1.00 mm LiPo lip across wide 9.4 mm book-hinge wire notch (Y=+5.60..+15.00)!
    div1_low_south = PosBox(DIV1_X0, DIV1_X1, CAV_Y0 - 0.1, -7.80, FLOOR_Z - 0.10, POD_Z0 + 4.80)
    div1_mid_tall = PosBox(DIV1_X0, DIV1_X1, -7.80, +5.60, FLOOR_Z - 0.10, POD_Z0 + 6.80)
    div1_mid_tall = div1_mid_tall - PosBox(DIV1_X0 - 0.10, DIV1_X1 + 0.10, -5.8, -2.6, POD_Z0 + 4.40, POD_Z0 + 7.00)
    div1_book_hinge_lip = PosBox(DIV1_X0, DIV1_X1, +5.60, +15.00, FLOOR_Z - 0.10, FLOOR_Z + 1.00)
    base = base + div1_low_south + div1_mid_tall + div1_book_hinge_lip

    # NOTE: xiao_shelf_l/r & xiao_backstop_l/r REMOVED from P2 in v6.0 — now built directly into P1!

    # 1034 Coin Haptic Motor Pocket (ONLY component under XIAO!) w/ 6.0 mm wide +Y lead runway
    haptic_pocket = Cylinder(
        radius=0.5 * HAPTIC_POCKET_D,
        height=HAPTIC_RECESS + 0.10,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).translate((HAPTIC_CX, HAPTIC_CY, FLOOR_Z - HAPTIC_RECESS))
    collar = (
        Cylinder(radius=0.5 * HAPTIC_POCKET_D + 0.80, height=1.70, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (HAPTIC_CX, HAPTIC_CY, FLOOR_Z - 0.10)
        )
        - Cylinder(radius=0.5 * HAPTIC_POCKET_D, height=1.90, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (HAPTIC_CX, HAPTIC_CY, FLOOR_Z - 0.20)
        )
        - PosBox(HAPTIC_CX - 3.00, HAPTIC_CX + 3.00, HAPTIC_CY + 2.50, HAPTIC_CY + 7.20, FLOOR_Z - 0.10, FLOOR_Z + 1.80)
    )
    base = (base + collar) - haptic_pocket

    # Fixed Ø4.0 mm SW1 Plunger Post @ (38.60, +11.05), rising to Z=7.00 (0.24 mm free travel!)
    plunger_post = Cylinder(
        radius=2.00,
        height=(SW_PLUNGER_TOP_Z - FLOOR_Z) + 0.10,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).translate((SW_CX, SW_CY, FLOOR_Z - 0.10))
    base = base + plunger_post

    # P2 North Bay: Q1 (BOJACK 2N2222 E-B-C, flat face UP, legs pointing -X toward DIV1 open notch!)
    q1_rails = _make_side_rail_cradle(Q1_X0, Q1_X1, Q1_Y0, Q1_Y1, FLOOR_Z - 0.10, P2_RAIL_TOP_Z, sides=("N", "S", "E"), wall_t=0.80)
    base = base + q1_rails

    # Clean-Deck assertions under XIAO north half (BAT+/BAT- blobs have 4.04 mm empty canyon!)
    for px in (29.0, 35.2, 41.0):
        for py in (-3.5, 0.0, +3.5):
            assert not base.is_inside((px, py, FLOOR_Z + 0.25)), f"Clean deck under XIAO blocked at ({px},{py})!"
            assert not base.is_inside((px, py, FLOOR_Z + 2.00)), f"Clean deck under XIAO blocked at ({px},{py})!"
    assert not base.is_inside((HAPTIC_CX, HAPTIC_CY, POD_Z0 + 0.75)), "Motor pocket not recessed!"
    assert base.is_inside((HAPTIC_CX, HAPTIC_CY, POD_Z0 + 0.30)), "Motor floor (<0.60 mm) breached!"
    assert not base.is_inside((35.21, -4.60, FLOOR_Z + 0.60)), "Motor +Y runway blocked!"
    assert not base.is_inside((Q1_X0 - 0.50, 10.95, FLOOR_Z + 0.60)), "Q1 -X leg exit blocked!"
    assert base.is_inside((Q1_X1 + 0.40, 10.95, FLOOR_Z + 0.60)), "Q1 +X stop rail missing!"
    assert base.is_inside((SW_CX, SW_CY, SW_PLUNGER_TOP_Z - 0.05)), "SW1 post missing!"
    assert not base.is_inside((SW_CX, SW_CY, SW_PLUNGER_TOP_Z + 0.05)), "SW1 post too tall!"
    assert base.is_inside((25.50, +10.00, FLOOR_Z + 0.50)), "Book-hinge LiPo lip missing!"
    assert not base.is_inside((25.50, +10.00, FLOOR_Z + 1.40)), "Book-hinge wire notch blocked!"

    # =========================================================================
    # PART 1: P1 FRONT HOUSING (Bus Bars + R1/R2/R3/D1 + 4 Piers + Backstops!)
    # =========================================================================
    hull_solid = _build_pebble_hull(H_TOTAL)
    hull = hull_solid - PosBox(CAV_X0, CAV_X1, CAV_Y0, CAV_Y1, FLOOR_Z, LID_CEIL_Z)
    lid_raw = hull - PosBox(-10.0, ENC_L + 10.0, -30.0, 30.0, -5.0, H_SHELF)
    lid_base = lid_raw - clr_outer
    clr_groove = clr_outer - PosBox(CAV_X0 + 0.05, CAV_X1 - 0.05, CAV_Y0 - 0.50, CAV_Y1 - 0.05, H_SHELF - 0.20, H_SHELF + TONGUE_H + 0.30)

    c6_pocket = _rounded_rect_prism(25.20, 44.32, -16.60, -8.20, LID_CEIL_Z - 0.15, XIAO_CEIL_Z, 1.80)
    inlay_mated, pocket_l1, pocket_l2 = _build_v6_dovetail_text_solids()
    lm = _add_v6_isolated_paddle_and_sw1(lid_base - pocket_l1 - pocket_l2 - c6_pocket, LID_CEIL_Z, H_TOTAL)

    # Single-Mic MK1 ONLY (-Y)
    lm = _add_v6_mk1_cup_proud_pads(lm, LID_CEIL_Z, H_TOTAL, hull_clip=hull_solid, clr_outer=clr_groove)

    # ALL 4 XIAO Ceiling Piers (front AND back corners) inside P1 so XIAO seats dead-flat!
    for pr in XIAO_FR["piers"]:
        px0, py0, px1, py1 = pr["rect"]
        lm = lm + PosBox(px0, px1, py0, py1, XIAO_PCB_TOP_Z, XIAO_CEIL_Z + 0.15)

    # 2 Solid +Y Anti-Pushout Backstop Walls directly inside P1 (Z=7.64..12.35, open X=30.2..40.2 wire gap!)
    backstop_z0 = XIAO_PCB_BOT_Z - 0.40  # 7.64 mm
    p1_backstop_l = PosBox(26.20, 30.20, 4.62, 5.42, backstop_z0, LID_CEIL_Z + 0.15)
    p1_backstop_r = PosBox(40.20, 44.20, 4.62, 5.42, backstop_z0, LID_CEIL_Z + 0.15)
    lm = lm + p1_backstop_l + p1_backstop_r

    # South-only XIAO -X retaining wall (Y <= -8.20 mm, w/ -12.2..-9.2 open-top wire slot)
    div1_upper = PosBox(DIV1_X0, DIV1_X1, CAV_Y0 + 0.05, -8.20, XIAO_PCB_BOT_Z, XIAO_CEIL_Z + 0.15)
    div1_upper = div1_upper - PosBox(DIV1_X0 - 0.10, DIV1_X1 + 0.10, -12.2, -9.2, XIAO_PCB_BOT_Z - 0.20, POD_Z0 + 8.80)
    lm = lm + div1_upper

    # =========================================================================
    # P1 FORMER-MK2 CEILING DECK: 3 Anchored Bus-Bar Rails + R1/R2/R3/D1 + A0!
    # =========================================================================
    # 1. BAT+ anchored bus-bar channel (Y=+14.60, X=6.00..21.50)
    bus_bat = _make_bus_bar_rail(y_center=14.60, x_saddles=(6.80, 14.00, 20.70), z_ceil=LID_CEIL_Z, z0=P1_SADDLE_Z0)
    # 2. GND anchored bus-bar channel (Y=+1.60, X=6.00..23.50) — 1.30 mm clear north of MK1 cup (+0.30)!
    bus_gnd = _make_bus_bar_rail(y_center=1.60, x_saddles=(6.80, 14.80, 22.70), z_ceil=LID_CEIL_Z, z0=P1_SADDLE_Z0)
    # 3. M- anchored bus-bar channel (Y=+5.20, X=17.60..21.60)
    bus_mneg = _make_bus_bar_rail(y_center=5.20, x_saddles=(18.40, 20.80), z_ceil=LID_CEIL_Z, z0=P1_SADDLE_Z0)
    # 4. A0 junction post (small U-pocket for R1 + R2 right legs + XIAO A0 wire)
    a0_post = _make_side_rail_cradle(15.60, 17.20, 8.80, 10.80, P1_SADDLE_Z0, LID_CEIL_Z + 0.15, sides=("S", "N", "E"), wall_t=0.55)
    # 5. Open-ended 1.40 mm discrete cradles for R1, R2, R3, D1 (all >= 1.95 mm above LP502030 @ Z=9.00!)
    r1_cradle = _make_side_rail_cradle(6.00, 15.00, 10.60, 13.00, P1_CRADLE_Z0, LID_CEIL_Z + 0.15, sides=("S", "N"), wall_t=0.55)
    r2_cradle = _make_side_rail_cradle(6.00, 15.00, 6.90, 9.30, P1_CRADLE_Z0, LID_CEIL_Z + 0.15, sides=("S", "N"), wall_t=0.55)
    r3_cradle = _make_side_rail_cradle(6.00, 15.00, 3.20, 5.60, P1_CRADLE_Z0, LID_CEIL_Z + 0.15, sides=("S", "N"), wall_t=0.55)
    d1_cradle = _make_side_rail_cradle(18.20, 21.40, 7.40, 13.00, P1_CRADLE_Z0, LID_CEIL_Z + 0.15, sides=("W", "E"), wall_t=0.60)

    lm = lm + bus_bat + bus_gnd + bus_mneg + a0_post + r1_cradle + r2_cradle + r3_cradle + d1_cradle

    # Verify Bus-Bar & Cradle clearances in P1
    assert not lm.is_inside((10.4, 14.60, P1_SADDLE_Z0 + 0.40)), "BAT+ solder bay blocked!"
    assert lm.is_inside((6.80, 14.60 + 0.65, P1_SADDLE_Z0 + 0.40)), "BAT+ saddle finger missing!"
    assert not lm.is_inside((10.4, 1.60, P1_SADDLE_Z0 + 0.40)), "GND solder bay blocked!"
    assert not lm.is_inside((19.60, 5.20, P1_SADDLE_Z0 + 0.40)), "M- solder bay blocked!"
    assert not lm.is_inside((10.50, 11.80, P1_CRADLE_Z0 + 0.40)), "R1 cradle interior blocked!"
    assert not lm.is_inside((10.50, 8.10, P1_CRADLE_Z0 + 0.40)), "R2 cradle interior blocked!"
    assert not lm.is_inside((10.50, 4.40, P1_CRADLE_Z0 + 0.40)), "R3 cradle interior blocked!"
    assert not lm.is_inside((19.80, 10.20, P1_CRADLE_Z0 + 0.40)), "D1 SMA cradle interior blocked!"
    assert lm.is_inside((28.20, 5.02, backstop_z0 + 0.50)), "P1 left +Y anti-pushout wall missing!"
    assert lm.is_inside((42.20, 5.02, backstop_z0 + 0.50)), "P1 right +Y anti-pushout wall missing!"
    assert not lm.is_inside((35.20, 5.02, backstop_z0 + 0.50)), "P1 center wire gap between backstops blocked!"
    # Verify >= 1.95 mm air gap over LP502030 top (Z=9.00)
    assert not lm.is_inside((14.0, 10.0, 10.80)), "P1 ceiling hardware hangs below Z=10.80 (too close to LiPo)!"

    # Front-face 0.40 mm translucent LED windows over CHG1 & D4
    chg_xy = _c6_front_keepout_xy("CHG1")
    usr_xy = _c6_front_keepout_xy("D4")
    for lx, ly in (chg_xy, usr_xy):
        lm = lm - Cylinder(radius=1.50, height=1.20, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (lx, ly, H_TOTAL - 0.40 - 1.00)
        )
        assert lm.is_inside((lx, ly, H_TOTAL - 0.20)), f"Front LED window breached at ({lx:.2f}, {ly:.2f})!"

    # 1-Piece Solid -Y USB-C Cutout: SlotOverall(11.00, 4.00) @ Z=POD_Z0+8.27
    usb_z = POD_Z0 + 8.27
    usb_x = XIAO_FR["usb_xy"][0]
    usb_slot = extrude(Plane.XZ * SlotOverall(11.00, 4.00), amount=WALL_USB + 2.40, dir=(0, -1, 0)).translate(
        (usb_x, CAV_Y0 + 0.80, usb_z)
    )
    lm = lm - usb_slot

    lid_print = lm.rotate(Axis.Y, 180.0).translate((ENC_L, 0.0, H_TOTAL))

    import verify_cad_kernel as _vck
    _vck.check_usb_port_contour(lid_print, None, "P1_Front_v60", has_usb_port=True)

    # P1_TEXT Flush Inlay + auto-centered sacrificial alignment frame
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
    print(f"v6.0 Text Inlay vs Lid Interference: {vol_inlay:.6f} mm^3 | P1 print height = {lbb.max.Z:.2f} mm")
    assert vol_inlay < 1e-4, f"Inlay collides with Lid: {vol_inlay:.6f} mm^3"

    inter = base.intersect(lm)
    vol = sum(s.volume for s in inter.solids()) if inter and hasattr(inter, "solids") and len(inter.solids()) > 0 else 0.0
    print(f"ArmoryClicker v6.0 Mated Interference: {vol:.6f} mm^3")
    assert vol < 0.15, f"Mated collision: {vol:.4f} mm^3"

    # Optional external haptic coupling dome (P3)
    dome = Cylinder(radius=5.20, height=0.90, align=(Align.CENTER, Align.CENTER, Align.MIN))
    dome_top_edge = [e for e in dome.edges() if abs(e.bounding_box().min.Z - 0.90) < 0.03]
    dome = chamfer(dome_top_edge, length=0.50)

    os.makedirs(MODELS_DIR, exist_ok=True)
    b_path = os.path.join(MODELS_DIR, "armoryclicker_v6_backplate.step")
    l_path = os.path.join(MODELS_DIR, "armoryclicker_v6_front.step")
    t_path = os.path.join(MODELS_DIR, "armoryclicker_v6_front_text_inlay.step")
    d_path = os.path.join(MODELS_DIR, "armoryclicker_v6_haptic_coupling_dome.step")
    export_step(base, b_path)
    export_step(lid_print, l_path)
    export_step(inlay_print, t_path)
    export_step(dome, d_path)
    print(f"Exported v6.0 production STEPs:\n  {b_path}\n  {l_path}\n  {t_path}\n  {d_path}")

    # Verify 3D wire routes (1-on-1 joints to anchored bus bars — ZERO floating T/Y splices!)
    pins = XIAO_FR["pins"]
    routes = [
        {"net": "MOTOR+",    "color": "#ef4444", "points": [[36.5, -5.0, POD_Z0 + 3.0], [36.5, +6.2, POD_Z0 + 3.0], [23.8, +6.2, POD_Z0 + 7.2], [18.0, +14.6, POD_Z0 + 7.4]]},
        {"net": "MOTOR-",    "color": "#1e293b", "points": [[33.8, -5.0, POD_Z0 + 3.0], [33.8, +5.8, POD_Z0 + 3.0], [23.6, +5.8, POD_Z0 + 7.2], [20.0, +5.2, POD_Z0 + 7.4]]},
        {"net": "Q1_C_M-",   "color": "#ec4899", "points": [[27.0, +9.4, FLOOR_Z + 1.5], [24.2, +9.4, FLOOR_Z + 1.5], [23.0, +5.2, POD_Z0 + 7.4], [19.6, +5.2, POD_Z0 + 7.4]]},
        {"net": "Q1_B_R3",   "color": "#f59e0b", "points": [[27.0, +10.95, FLOOR_Z + 1.5], [24.2, +10.95, FLOOR_Z + 1.5], [22.8, +4.4, POD_Z0 + 7.4], [15.4, +4.4, POD_Z0 + 7.4]]},
        {"net": "Q1_E_GND",  "color": "#111827", "points": [[27.0, +12.5, FLOOR_Z + 1.5], [24.2, +12.5, FLOOR_Z + 1.5], [24.2, +1.6, POD_Z0 + 7.4], [20.0, +1.6, POD_Z0 + 7.4]]},
        {"net": "BTN1_D1",   "color": "#2563eb", "points": [[pins["D1"][0], pins["D1"][1], POD_Z0 + 6.2], [38.0, +6.2, POD_Z0 + 6.2], [35.4, +9.5, POD_Z0 + 6.2]]},
        {"net": "GND_SW",    "color": "#475569", "points": [[pins["GND"][0], pins["GND"][1], POD_Z0 + 6.2], [33.0, +6.2, POD_Z0 + 6.2], [33.0, +12.5, POD_Z0 + 6.2], [35.4, +12.5, POD_Z0 + 6.2]]},
        {"net": "MIC_D2",    "color": "#8b5cf6", "points": [[pins["D2"][0], pins["D2"][1], POD_Z0 + 6.8], [35.2, -10.5, POD_Z0 + 6.8], [24.0, -10.5, POD_Z0 + 6.8], [19.8, -8.8, POD_Z0 + 6.8]]},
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

    scratch_dir = os.path.join(artifact_dir, "scratch")
    os.makedirs(scratch_dir, exist_ok=True)
    spec = {
        "project": "ArmoryClicker v6.0 Clean-Deck + Anchored Bus-Bar (48.8 x 38.6 x 14.1 mm)",
        "title": "ArmoryClicker v6.0 — Isolated Button + P1 Bus-Bar Deck + Clean XIAO Under-Bay",
        "architecture": "method2",
        "uses_wire_combs": False,
        "allow_base_build_plate_supports": True,
        "has_usb_port": False,
        "has_electronics": True,
        "has_z0_deboss": False,
        "well_floor_z": FLOOR_Z,
        "recessed_jack_pockets": [
            {"x0": -9.50, "y0": -19.50, "x1": -5.80, "y1": 19.50},
            {"x0": 54.60, "y0": -19.50, "x1": 58.30, "y1": 19.50},
            {"x0": 29.70, "y0": -16.40, "x1": 40.70, "y1": -5.40},
        ],
        "mated_lid_translate_z": H_TOTAL,
        "pier_slice_z": POD_Z0 + 2.00,
        "comb_slice_z": POD_Z0 + 5.30,
        "longitudinal_slice_x": round(HAPTIC_CX, 2),
        "transverse_slice_y": round(HAPTIC_CY, 2),
        "comb_zoom_box": [4.0, 46.0, -19.0, 19.0],
        "z_budget": {"required_stack_mm": 13.60, "max_excess_mm": 1.20},
        "xy_compactness_exempt": True,
        "components": [
            {"label": "LP502030 LiPo 250mAh", "x": 4.70, "y": -16.20, "w": 19.92, "h": 30.75},
            {"label": "XIAO ESP32-C6 (Front-Facing)", "x": round(XIAO_BX0, 3), "y": round(XIAO_BY0, 3), "w": round(XIAO_BX1 - XIAO_BX0, 3), "h": round(XIAO_BY1 - XIAO_BY0, 3)},
            {"label": "SW1 (Isolated Paddle)", "x": round(SW_CX - 3.025, 3), "y": round(SW_CY - 3.025, 3), "w": 6.05, "h": 6.05},
            {"label": "Q1 2N2222 (P2 North Bay)", "x": Q1_X0, "y": Q1_Y0, "w": Q1_X1 - Q1_X0, "h": Q1_Y1 - Q1_Y0},
        ],
        "pcb_supports": [],
        "lid_snaps": [],
        "chip_pockets": [
            {"name": "LP502030_LiPo_Bay", "min": [5.2, -16.0, POD_Z0 + 1.2], "max": [23.9, 14.3, POD_Z0 + 5.2]},
            {"name": "Coin_Haptic_1034_Pocket", "min": [31.2, -14.9, POD_Z0 + 0.65], "max": [39.2, -6.9, POD_Z0 + 3.8]},
            {"name": "Q1_2N2222_NorthBay", "min": [27.9, 8.7, FLOOR_Z + 0.2], "max": [32.3, 13.2, FLOOR_Z + 3.8]},
            {"name": "XIAO_Empty_North_Canyon", "min": [27.0, -4.0, FLOOR_Z + 0.2], "max": [43.5, 4.2, XIAO_PCB_BOT_Z - 0.2]},
        ],
        "wire_routes_3d": routes,
    }
    spec_path = os.path.join(scratch_dir, "armoryclicker_v6_prod_spec.json")
    with open(spec_path, "w", encoding="utf-8") as fp:
        json.dump(spec, fp, indent=2)
    print(f"Wrote v6.0 Gate-4 spec JSON: {spec_path}")
    print(f"Front LED Windows: CHG1={chg_xy}, D4={usr_xy}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build ArmoryClicker v6.0 Clean-Deck Bus-Bar CAD STEPs.")
    parser.add_argument("--artifact-dir", default=DEFAULT_ARTIFACT_DIR)
    args = parser.parse_args()
    build_v6_production(artifact_dir=args.artifact_dir)
