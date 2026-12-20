"""
build_armoryclicker_v5_cad.py
CANONICAL PRODUCTION CAD GENERATOR — ArmoryClicker Rev v5.3 (No Paddle y_rib, 80% Straight-Strap Bridge & Eased Skin-Side Wings).

Self-contained (zero runtime imports from legacy v3.13 script).
ArmoryClicker v5.3: 2-Part Front-Housing-First Architecture (48.80 x 38.60 x 14.10 mm, 66.90 mm Wings)
  - Part 1 — P1 Front Housing (armoryclicker_v5_front.step, prints face-down at Z_print=0):
      * SINGLE-MIC MK1 ONLY @ (13.80, -7.90) chin-facing 45-deg A2 corner snorkel (0.85 mm proud-pad rim).
        MK2 removed (0/22 unique NLMS wins in D052; 0 wins in 78 live clips) -> halves Wi-Fi TX load,
        doubles ring buffer pre-roll (2.048 s), seals +Y tongue completely, and opens a 20x15x3.5 mm
        empty +Y Bay 1 wire-sweep void above the LiPo PCM.
      * Components-UP (belly_down=False) XIAO ESP32-C6 on south-only ceiling piers w/ 0.40 mm front LED
        windows (CHG1 & D4 visible while worn), 1-piece -Y USB-C cutout, and south DIV1 wire slot.
      * Full-size 22.80 x 21.60 mm living-hinge flex-paddle (Y=-7.00..+15.80) w/ tight 0.34 mm center slit,
        layer-quantized 0.60 mm (3-layer) living hinge on the two 4.00 mm outer straps, flat 1.75 mm paddle underside
        (y_rib removed in v5.3 for full XIAO RF shield can clearance), & upside-down SW1 3-wall U-cradle @ (38.60, +10.90).
      * Integrated 2-layer 42-deg mechanical-lock 3-line text pocket ("ARMORY" / "CLICK" / "V5.3" @ 3.9 mm).
  - Part 1B — P1_TEXT Flush Inlay (armoryclicker_v5_front_text_inlay.step, prints face-down at Z=0..0.40 mm):
      * Matching +0.18 mm flared dovetail inlay + 0.20 mm outer auto-centering ring (3.00 mm outside P1).
  - Part 2 — P2 Winged Chest Backplate (armoryclicker_v5_backplate.step, prints chest-down at Z=0 w/ supports):
      * Flush 66.90 mm Polar strap wings w/ 1.40 mm clear straight-strap gap (80% of 1.75 mm silicone strap),
        smooth R=18.3 mm ski-tip swept side rails (eliminates all 4 abrupt chest feet), continuous 0.55 mm x 45-deg
        skin-side bevel, R=2.40 mm wing tips, R=0.55 mm strap-top roll, R=0.60 mm rail-top rounding, and R=2.00 mm rounded haptic pod belly.
      * Solid unbroken +Y perimeter tongue (d2_notch & +1 corner_notch eliminated!).
      * Stepped DIV1 guide wall w/ wide 9.0 mm open Book-Hinge wire notch (Y=+5.60..+15.00, Z=2.60 mm).
      * Rear XIAO rest shelves (Z=5.04 mm) & +Y anti-pushout backstops (Z=7.20 mm).
      * Layer-quantized fixed Ø4.0 mm SW1 plunger post rising to Z=4.00 mm (0.20 mm free travel).
      * Open-Bench Bay 2 (low 1.50 mm locating rails, open floor-level lead ends):
          - 1034 Coin Haptic Motor Ø10.60 mm @ (35.21, -10.90), 0.60 mm floor, wide 6.0 mm +Y runway
          - Q1 BOJACK 2N2222 (TO-92) laid FLAT (0.40 mm recess -> floor Z=0.60, top Z=4.20), leads +X
          - D1 SMA (DO-214AC) Diode (ES1J/ES1D/M7) 5.60 x 3.20 mm open-ended cradle @ (34.4..40.0, -2.8..+0.4)
          - R3 330 ohm 1/4W 9.80 x 2.60 mm open-ended cradle @ (29.4..39.2, +2.1..+4.7)
          - R1 & R2 220k ohm 1/4W vertical 9.20 x 2.70 mm open-ended cradles in North Bay
  - Part 3 — P3 Optional Haptic Coupling Dome (armoryclicker_v5_haptic_coupling_dome.step, Ø10.40 x 0.90 mm).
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
    BuildSketch,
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
# 1. SELF-CONTAINED v5.0 ENVELOPE & SHARED CONSTANTS (mm)
# =============================================================================
ENC_L = 48.80
ENC_W = 38.60
Y_MIN = -0.5 * ENC_W            # -19.30 mm
Y_MAX = +0.5 * ENC_W            # +19.30 mm
CORNER_R = 6.50
LID_PEBBLE_CHAMFER = 1.65
LID_PEBBLE_FILLET_R = 2.60
OUTER_Z0_CHAMFER = 0.90
BASE_Z0_CHAMFER = 0.60
BASE_SHOULDER_FILLET_R = 0.35

WALL_X_L = 4.30
WALL_X_R = 4.48
WALL_POS_Y = 3.30
WALL_USB = 2.70

CAV_X0 = WALL_X_L               # 4.30 mm
CAV_X1 = ENC_L - WALL_X_R       # 44.32 mm
CAV_Y0 = Y_MIN + WALL_USB       # -16.60 mm
CAV_Y1 = Y_MAX - WALL_POS_Y     # +16.00 mm

FLOOR_T = 1.00                  # Flat 1.00 mm chest floor (no Bay 1 wedges needed!)
POD_Z0 = 3.00                   # Straight-strap bridge elevation above Z=0 (1.40 mm clear gap = 80% of 1.75 mm Polar silicone strap!)
BOT_FILLET_R = 2.00             # Full-radius rounded pod belly (zero chamfer, zero ramps — better haptic coupling!)
FLOOR_Z = POD_Z0 + FLOOR_T      # 4.00 mm interior cavity floor (0.60 mm motor/Q1 recess floor @ Z=3.60)
TONGUE_H = 3.20                 # Z = 8.50..11.70 mm
TONGUE_T = 1.45
ROOF_T = 1.75
H_SHELF = POD_Z0 + 5.50         # 8.50 mm
LID_CEIL_Z = POD_Z0 + 9.35      # 12.35 mm (c6_pocket leaves 1.00 mm roof @ 13.10..14.10)
H_TOTAL = LID_CEIL_Z + ROOF_T   # 14.10 mm total mated height (P1 printable stays 6.06 mm!)

# Flush Polar Strap Wings (66.90 mm overall, ONLY outer crossbars flat on Z=0!)
WING_EXT = 9.05
LUG_OUTER_TIP_R = 3.00
SLOT_CORNER_R = 0.80
WING_BUTT_H = POD_Z0 + 4.70     # 7.70 mm (< H_SHELF=8.50)
BAR_OUTER_X = -WING_EXT         # -9.05 mm
BAR_W_X = 3.00
BAR_H = 1.60                    # Crossbars Z=0.00..1.60 -> 1.40 mm straight gap (80% of 1.75 mm silicone strap!)
WING_Z0_CHAMFER = 0.55          # Generous 45-deg skin-side bevel on grounded crossbars (leaves 1.90 mm flat PEI strip)
SLOT_LEN_Y = 32.60
WING_ROOT_FILLET_R = 1.40
WING_TOP_FILLET_R = 0.65

# Bay divider wall (Bay 1: LP502030 + empty +Y book-hinge void | Bay 2: XIAO + haptic driver)
DIV1_X0, DIV1_X1 = 24.90, 26.10

# Single-Mic MK1 (INMP441 Ø14.0 mm, chin-facing -Y 45-deg A2 corner snorkel)
MIC_CUP_ID = 14.40
MIC_WALL = 1.00
MIC_CX = 13.80
MIC_CY_MK1 = -7.90              # MK2 (+7.90) REMOVED in v5.0!

# XIAO ESP32-C6 inside P1 Front Housing: components facing +Z toward P1 roof (belly_down=False)
C6 = component_lib.load("xiao_esp32_c6")
C6_FRONT = dict(C6)
C6_FRONT["pier_height_mm"] = 3.46  # C6 roof Z=10.10 -> USB-C top Z=9.90 (0.20 clr) -> PCB Z=5.04..6.64
XIAO_CLR = float(C6["pocket_clearance_xy_mm"])  # 0.22 mm
XIAO_L = float(C6["length"])                    # 20.955 mm
XIAO_W = float(C6["width"])                     # 17.78 mm
XIAO_CX = DIV1_X1 + XIAO_CLR + 0.5 * XIAO_W     # 35.21 mm
XIAO_CY = CAV_Y0 + XIAO_CLR + 0.5 * XIAO_L      # -5.9025 mm
XIAO_FR = component_lib.place(
    C6_FRONT, cx=XIAO_CX, cy=XIAO_CY, belly_down=False, rotation_deg=-90.0, well_floor_z=0.0
)
XIAO_BX0, XIAO_BY0, XIAO_BX1, XIAO_BY1 = XIAO_FR["bbox"]  # [26.32, -16.38, 44.10, +4.575]
XIAO_CEIL_Z = POD_Z0 + 10.10
XIAO_PCB_TOP_Z = POD_Z0 + 6.64
XIAO_PCB_BOT_Z = POD_Z0 + 5.04

# 1034 Coin Haptic Motor in P2 Chest Backplate Pocket
HAPTIC_CX = XIAO_CX             # 35.21 mm
HAPTIC_CY = -10.90              # Pocket Y=-16.20..-5.60
HAPTIC_DIA = 10.00
HAPTIC_H = 3.40
HAPTIC_POCKET_D = 10.60
HAPTIC_RECESS = 0.40            # Leaves 0.60 mm solid PETG (3 layers @ 0.20 mm) chest floor

# Full-Size Living-Hinge Flex-Paddle (22.80 x 21.60 mm) & Upside-Down SW1 U-Cradle
HINGE_X0 = 22.20
SLOT_GAP = 0.34
HINGE_THICK = 0.60              # Layer-quantized 3 layers @ 0.20 mm (was 0.70 mm)
PADDLE_Y0 = -7.00
PADDLE_Y1 = 15.80
PADDLE_X1 = 43.80
PADDLE_CORNER_R = 3.20
BTN_CX = 33.40
BTN_CY = +4.40

SW_BODY_W = 6.05
SW_CRADLE_CLR = 0.14
SW_HALF_C = 0.5 * (SW_BODY_W + 2.0 * SW_CRADLE_CLR)  # 3.165 mm
SW_CX = 38.60
SW_CY = 10.90
SW_STEM_TIP_Z = POD_Z0 + 4.24            # LID_CEIL_Z - 5.11
SW_PLUNGER_TOP_Z = POD_Z0 + 4.00         # Layer-quantized -> 0.24 mm free travel (zero stuck pre-load!)

# Open-Bench Bay 2 Discrete Cradle Coordinates (low 1.50 mm rails, open floor-level lead ends)
RAIL_W = 0.80
RAIL_TOP_Z = FLOOR_Z + 1.50              # 5.30 mm (low drop-in side rails)
Q1_RECESS = 0.40                         # Floor Z=3.40 (3 layers) -> TO-92 flat body top Z=7.00 (>=0.84 under XIAO)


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


def _sharp_edges(shape, min_deg=6.0, skip_planes=()):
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


def _build_v5_dovetail_text_solids():
    """2-layer 42-deg support-free mechanical-lock inlay & pocket solids ("ARMORY / CLICK / V5.3")."""
    text_specs = [
        ("ARMORY", 3.9, 12.4, -3.7),
        ("CLICK", 3.9, 12.4, 0.0),
        ("V5.3", 3.9, 12.4, +3.7),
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
    print(f"v5.3 Text L2 (+0.26 mm) Bounds: X=[{bb_p26.min.X:.2f}, {bb_p26.max.X:.2f}], Y=[{bb_p26.min.Y:.2f}, {bb_p26.max.Y:.2f}]")
    assert 3.40 <= bb_p26.min.X and bb_p26.max.X <= 21.40, f"Text X exceeds flat [3.40, 21.40] roof: [{bb_p26.min.X:.2f}, {bb_p26.max.X:.2f}]"
    assert -5.60 <= bb_p26.min.Y and bb_p26.max.Y <= 5.60, f"Text Y exceeds [-5.60, +5.60] safe zone: [{bb_p26.min.Y:.2f}, {bb_p26.max.Y:.2f}]"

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


def _build_v5_base_outer(h_shelf, h_buttress=WING_BUTT_H):
    """v5.2 80% Straight-Strap Bridge & Eased Skin-Side Wings:
    Only outer crossbars (X in [-9.05,-6.05] & [54.85,57.85]) touch Z=0 with continuous 0.55 mm x 45-deg bevel & R=0.55 mm strap-top roll;
    wing side rails sweep smoothly up along an R~18.3 mm ski-tip arc from (-6.05, 0.00) to (6.50, POD_Z0+2.00=5.00),
    eliminating all 4 abrupt chest-facing feet while preserving a full 1.40 mm straight strap channel & R=2.00 belly.
    """
    pod_raw = _rounded_rect_prism(0.0, ENC_L, Y_MIN, Y_MAX, POD_Z0, h_shelf, CORNER_R)
    # Full-radius rounded pod belly (NO bottom chamfer, NO underside ramps!)
    pod_bot_edges = [
        e for e in pod_raw.edges()
        if abs(e.bounding_box().min.Z - POD_Z0) < 0.03 and abs(e.bounding_box().max.Z - POD_Z0) < 0.03
    ]
    pod_raw = fillet(pod_bot_edges, radius=BOT_FILLET_R)

    lug_y0 = 0.5 * SLOT_LEN_Y       # 16.30 mm
    xe = CORNER_R + 1.0             # 7.50 mm
    bar_in_x = BAR_OUTER_X + BAR_W_X  # -6.05 mm

    # 1. Flat skin-side crossbar strictly across strap span Y=0..lug_y0+0.50 (no coincident outer R=2.40 corner w/ rail!)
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
                print(f"v5.2 crossbar strap-top rounded: R={r_try:.2f} mm ({len(bar_top_edges)} edges)")
                break
            except Exception:
                continue

    # 2. Ski-tip swept wing side rail (Y=lug_y0..Y_MAX), flat at Z=0 on crossbar foot X<=-6.05
    # and sweeping tangentially up along R~18.3 mm arc from (-6.05, 0.00) to (6.50, POD_Z0+2.00=5.00)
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

    z_arc0 = 0.00                                 # Tangent horizontal at Z=0 right after crossbar foot!
    z_arc1 = POD_Z0 + BOT_FILLET_R                # 5.00 mm (tangent to pod belly R=2.00 fillet!)
    dx_arc = CORNER_R - bar_in_x                  # 12.55 mm
    dz_arc = z_arc1 - z_arc0                      # 5.00 mm
    r_arc = (dx_arc ** 2 + dz_arc ** 2) / (2.0 * dz_arc)  # 18.250 mm
    xm_arc = bar_in_x + 0.5 * dx_arc              # +0.225 mm
    zm_arc = z_arc0 + r_arc - math.sqrt(r_arc ** 2 - (0.5 * dx_arc) ** 2)  # 1.111 mm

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
    f_env_rail = make_face(bl_env.line)
    rail_solid = rail_prism & extrude(f_env_rail, amount=30.0, both=True)

    # Round sloped top edges of rail_solid strictly along X < CORNER_R (exclude X=6.5..7.5 pod seam)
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
                print(f"v5.2 rail top edges rounded: R={r_try:.2f} mm ({len(rail_top_edges)} edges)")
                break
            except Exception:
                continue

    wq = bar_full_un = bar_flat + rail_solid

    # Continuous skin-side bevel (0.55 mm) across the entire Z=0 crossbar perimeter (both bar + rail tip!)
    z0_w = [
        e for e in wq.edges()
        if abs(e.bounding_box().min.Z) < 0.03 and abs(e.bounding_box().max.Z) < 0.03
        and not (abs(e.bounding_box().min.Y) < 0.03 and abs(e.bounding_box().max.Y) < 0.03)
    ]
    if z0_w:
        wq = chamfer(z0_w, length=WING_Z0_CHAMFER)
        print(f"v5.2 continuous Z=0 skin bevel applied: {WING_Z0_CHAMFER:.2f} mm ({len(z0_w)} edges)")

    # Round swept underside edges of rail_solid (skin-facing arc X in [-6.05..6.50] above Z=0.05!)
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
                print(f"v5.2 rail swept underside rounded: R={r_try:.2f} mm ({len(rail_bot_arc)} edges)")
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
    # Crossbar flat at Z=0..1.60 with 0.55 mm skin-side bevel
    assert full_base.is_inside((-7.55, 0.0, 0.80)), "-X skin-side crossbar missing!"
    assert not full_base.is_inside((-7.55, 0.0, 1.80)), "-X crossbar taller than 1.60 mm!"
    assert not full_base.is_inside((-6.25, 0.0, 1.80)), "-X crossbar inner edge taller than 1.60 mm (strap pinch!)!"
    assert not full_base.is_inside((ENC_L + 6.25, 0.0, 1.80)), "+X crossbar inner edge taller than 1.60 mm (strap pinch!)!"
    assert not full_base.is_inside((-6.15, 0.0, 0.15)), "-X crossbar Z=0 chamfer missing!"
    # True 1.40 mm straight-strap daylight channel (Z=1.60..3.00 = 80% of 1.75 mm silicone strap!)
    for px in (0.0, 24.40, 48.80):
        assert not full_base.is_inside((px, 0.0, 2.30)), f"Straight-strap gap blocked at X={px}, Z=2.30!"
        assert not full_base.is_inside((px, 0.0, 2.85)), f"Straight-strap gap blocked at X={px}, Z=2.85!"
    assert full_base.is_inside((24.40, 0.0, 3.30)), "Elevated pod belly missing at Z=3.30!"
    # Verify full-radius R=2.00 mm bottom rounding (corner open, inboard solid)
    assert not full_base.is_inside((0.30, 0.0, POD_Z0 + 0.30)), "Bottom R=2.00 mm rounding missing at -X belly corner!"
    assert full_base.is_inside((2.50, 0.0, POD_Z0 + 0.30)), "Bottom belly breached inboard of R=2.00 fillet!"
    # Verify ALL 4 abrupt chest-poking rail feet are GONE, swept rails solid & beefy!
    assert not full_base.is_inside((7.20, 17.80, 1.50)), "Abrupt +Y/-X foot still present at (7.20, 17.80, 1.50)!"
    assert not full_base.is_inside((7.20, 17.80, 2.95)), "Abrupt +Y/-X foot still present below pod belly at (7.20, 17.80, 2.95)!"
    assert not full_base.is_inside((7.20, 19.00, 3.40)), "Belly R=2.00 rounding violated at (7.20, 19.00, 3.40)!"
    assert not full_base.is_inside((ENC_L - 7.20, -17.80, 1.50)), "Abrupt -Y/+X foot still present at (41.60, -17.80, 1.50)!"
    assert not full_base.is_inside((0.0, 17.80, 0.90)), "Rail underside at X=0 did not sweep upward!"
    assert full_base.is_inside((0.0, 17.80, 3.00)), "-X swept wing side rail missing at Z=3.00!"
    assert full_base.is_inside((ENC_L, -17.80, 3.00)), "+X swept wing side rail missing at Z=3.00!"
    assert full_base.is_inside((-3.0, 17.80, 2.00)), "-X swept wing side rail too thin at (-3.0, 17.80, 2.00)!"
    # Verify ONLY the 2 outer crossbars touch Z=0!
    z0_faces = [f for f in full_base.faces() if f.center().Z < 0.05 and f.normal_at().Z < -0.95]
    bed_area = 0.0
    for f in z0_faces:
        fbb = f.bounding_box()
        assert fbb.max.X <= -6.0 or fbb.min.X >= ENC_L + 6.0, (
            f"Unexpected non-crossbar Z=0 face found at X=[{fbb.min.X:.2f}, {fbb.max.X:.2f}]!"
        )
        bed_area += f.area
    assert bed_area >= 100.0, f"Crossbar PEI bed contact area too low: {bed_area:.1f} mm^2"
    print(f"v5.2 Z=0 contact strictly 2 outer crossbars: {len(z0_faces)} faces, bed area = {bed_area:.1f} mm^2")
    return full_base


def _add_v5_mk1_cup_proud_pads(lid_mated, lid_ceil_z, h_total, hull_clip, clr_outer):
    """Single-Mic MK1 (-Y chin-facing 45-deg A2 corner snorkel) Ø14.40 mm 360-deg cup, 0.85 mm proud-pad rim."""
    mic_cy = MIC_CY_MK1  # -7.90 mm
    r_in = 0.5 * MIC_CUP_ID
    r_out = r_in + MIC_WALL
    seal_z0 = lid_ceil_z - 0.75   # 8.60 mm
    cup_z0 = seal_z0 - 0.85       # 7.75 mm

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
    roof_s_pts = (0.0, 4.0, 8.0, 11.5)

    dx, dy = tx_end - MIC_CX, ty_end - mic_cy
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
    rib = rib & hull_clip
    lid_mated = lid_mated + rib
    if clr_outer is not None:
        lid_mated = lid_mated - clr_outer
    lid_mated = lid_mated - port_plenum - duct

    for deg in range(0, 360, 30):
        rad = math.radians(deg)
        assert lid_mated.is_inside((MIC_CX + 7.60 * math.cos(rad), mic_cy + 7.60 * math.sin(rad), cup_z0 + 0.10)), (
            f"v5 MK1 360-deg cup rim broken at deg={deg}!"
        )
    assert not lid_mated.is_inside((MIC_CX + 7.60, mic_cy, cup_z0 - 0.10)), "Cup rim extends below cup_z0=7.75!"
    for ox, oy in ((0.0, 0.0), (1.0, 0.0), (-1.0, 0.0), (0.0, 1.0), (0.0, -1.0)):
        for z in (seal_z0 - 0.05, seal_z0 + 0.25, lid_ceil_z + 0.25):
            assert not lid_mated.is_inside((MIC_CX + ox, mic_cy + oy, z)), (
                f"MK1 port blocked at ({MIC_CX + ox:.2f}, {mic_cy + oy:.2f}, {z:.2f})!"
            )
    for si in range(0, int(round((dist + 1.5) / 0.5))):
        s = si * 0.5
        for z in (lid_ceil_z + 0.25, lid_ceil_z + 0.65):
            assert not lid_mated.is_inside((MIC_CX + ux * s, mic_cy + uy * s, z)), (
                f"MK1 tunnel blocked at s={s:.1f}, z={z:.2f}!"
            )
    for s in (2.5, 5.0, 8.0, 10.0):
        assert lid_mated.is_inside((MIC_CX + ux * s, mic_cy + uy * s, seal_z0 + 0.20)), (
            f"MK1 tunnel floor leak at s={s:.1f}!"
        )
    for s in roof_s_pts:
        assert lid_mated.is_inside((MIC_CX + ux * s, mic_cy + uy * s, h_total - 0.30)), (
            f"MK1 tunnel roof missing at s={s:.1f}!"
        )
    # Confirm +Y Bay 1 former MK2 zone is completely empty open headroom!
    for py in (5.0, 8.0, 12.0):
        assert not lid_mated.is_inside((MIC_CX, py, POD_Z0 + 8.20)), f"Former MK2 void blocked at Y={py}!"
    return lid_mated


def _add_v5_paddle_and_upsidedown_sw1(lid_mated, lid_ceil_z, h_total):
    """Full-size 22.80 x 21.60 mm split-bridge paddle + 0.60 mm (3-layer) hinge + 0.80 mm Y-rib + upside-down SW1."""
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
    # Layer-quantized 0.60 mm (3 layers @ 0.20 mm) living hinge strictly on the two 4.00 mm outer straps
    hinge_relief_bot = PosBox(
        HINGE_X0 - 0.20, HINGE_X0 + 3.40,
        PADDLE_Y0, PADDLE_Y0 + 4.00,
        lid_ceil_z - 0.10, h_total - HINGE_THICK,
    )
    hinge_relief_top = PosBox(
        HINGE_X0 - 0.20, HINGE_X0 + 3.40,
        PADDLE_Y1 - 4.00, PADDLE_Y1,
        lid_ceil_z - 0.10, h_total - HINGE_THICK,
    )
    hinge_split = extrude(
        Plane.XY.offset(lid_ceil_z - 0.25) * SlotOverall(14.80, SLOT_GAP).rotate(Axis.Z, 90.0),
        amount=(h_total - lid_ceil_z) + 0.65,
    ).translate((HINGE_X0 + 0.5 * SLOT_GAP, BTN_CY, 0.0))

    moat_out = _rounded_rect_prism(BTN_CX - 8.20, BTN_CX + 8.20, BTN_CY - 7.80, BTN_CY + 7.80, h_total - 0.45, h_total + 0.25, 2.40)
    moat_in = _rounded_rect_prism(BTN_CX - 7.00, BTN_CX + 7.00, BTN_CY - 6.60, BTN_CY + 6.60, h_total - 0.50, h_total + 0.35, 1.40)
    tactile_moat = moat_out - moat_in

    grip_cuts = None
    for dy in (-3.00, 0.00, +3.00):
        g = extrude(Plane.XY.offset(h_total - 0.45) * SlotOverall(10.00, 1.35), amount=0.70).translate((BTN_CX, BTN_CY + dy, 0.0))
        grip_cuts = g if grip_cuts is None else (grip_cuts + g)

    lid_mated = lid_mated - u_slot - (hinge_relief_bot + hinge_relief_top) - hinge_split - tactile_moat - grip_cuts

    # Upside-down SW1 3-wall U-cradle glued under paddle @ (38.60, +10.90), -X open for wired legs
    wall_t = 0.90
    cradle_z0 = lid_ceil_z - 1.60  # 7.75 mm
    top_bar = PosBox(SW_CX - SW_HALF_C, SW_CX + SW_HALF_C + wall_t, SW_CY + SW_HALF_C, SW_CY + SW_HALF_C + wall_t, cradle_z0, lid_ceil_z + 0.20)
    bot_bar = PosBox(SW_CX - SW_HALF_C, SW_CX + SW_HALF_C + wall_t, SW_CY - SW_HALF_C - wall_t, SW_CY - SW_HALF_C, cradle_z0, lid_ceil_z + 0.20)
    right_wall = PosBox(SW_CX + SW_HALF_C, SW_CX + SW_HALF_C + wall_t, SW_CY - SW_HALF_C - wall_t, SW_CY + SW_HALF_C + wall_t, cradle_z0, lid_ceil_z + 0.20)

    # y_rib removed in v5.3: keeps flat 1.75 mm paddle underside completely clear above XIAO ESP32-C6 metal RF shield can!
    out = lid_mated + top_bar + bot_bar + right_wall

    assert out.is_inside((HINGE_X0 + 1.60, PADDLE_Y0 + 2.00, h_total - 0.30)), "Bottom 4.00 mm hinge strap missing!"
    assert out.is_inside((HINGE_X0 + 1.60, PADDLE_Y1 - 2.00, h_total - 0.30)), "Top 4.00 mm hinge strap missing!"
    assert not out.is_inside((HINGE_X0 + 1.60, PADDLE_Y0 + 2.00, h_total - 0.72)), "0.60 mm hinge relief too thick!"
    assert not out.is_inside((HINGE_X0 + 0.5 * SLOT_GAP, BTN_CY, h_total - 0.35)), "0.34 mm center hinge slit blocked!"
    assert out.is_inside((HINGE_X0 + 1.60, BTN_CY, lid_ceil_z + 0.50)), "Center paddle edge behind slit not full 1.75 mm thick!"
    assert not out.is_inside((SW_CX, 0.0, POD_Z0 + 8.80)), "Removed y_rib must stay clear over XIAO shield can!"
    assert not out.is_inside((SW_CX, 0.0, POD_Z0 + 8.40)), "Paddle underside extends too low toward XIAO!"
    assert out.is_inside((SW_CX + SW_HALF_C + 0.45, SW_CY, POD_Z0 + 8.20)), "Upside-down SW1 +X cradle wall missing!"
    assert not out.is_inside((SW_CX - SW_HALF_C - 0.45, SW_CY, POD_Z0 + 8.20)), "SW1 -X cradle leg exit must be open!"
    assert not out.is_inside((SW_CX, SW_CY, POD_Z0 + 8.20)), "Upside-down SW1 interior pocket blocked!"
    assert out.is_inside((SW_CX, SW_CY, lid_ceil_z + 0.50)), "Paddle roof above SW1 breached!"
    return out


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


def _make_side_rail_cradle(x0, x1, y0, y1, z0, z_top, sides=("N", "S"), wall_t=RAIL_W):
    """Build low open-ended drop-in locating rails strictly on the requested sides (N=+Y, S=-Y, W=-X, E=+X)."""
    parts = []
    if "W" in sides:
        parts.append(PosBox(x0 - wall_t, x0, y0, y1, z0 - 0.10, z_top))
    if "E" in sides:
        parts.append(PosBox(x1, x1 + wall_t, y0, y1, z0 - 0.10, z_top))
    if "S" in sides:
        sx0 = x0 - (wall_t if "W" in sides else 0.0)
        sx1 = x1 + (wall_t if "E" in sides else 0.0)
        parts.append(PosBox(sx0, sx1, y0 - wall_t, y0, z0 - 0.10, z_top))
    if "N" in sides:
        nx0 = x0 - (wall_t if "W" in sides else 0.0)
        nx1 = x1 + (wall_t if "E" in sides else 0.0)
        parts.append(PosBox(nx0, nx1, y1, y1 + wall_t, z0 - 0.10, z_top))
    return _union_shapes(parts)


# =============================================================================
# 3. MAIN v5.0 BUILD
# =============================================================================
def build_v5_production(artifact_dir=DEFAULT_ARTIFACT_DIR):
    # =========================================================================
    # PART 2: WINGED CHEST BACKPLATE (armoryclicker_v5_backplate.step, Z=0)
    # =========================================================================
    base_outer = _build_v5_base_outer(h_shelf=H_SHELF, h_buttress=WING_BUTT_H)
    base_raw = base_outer - PosBox(CAV_X0, CAV_X1, CAV_Y0, CAV_Y1, FLOOR_Z, H_SHELF + 1.0)

    # Verify LP502030 sits 100% flat at Z=FLOOR_Z (3.80 mm) with full 1.00 mm flat floor over Z=2.80 belly!
    assert base_raw.is_inside((4.70, 0.0, POD_Z0 + 0.25)), "Floor under LP502030 -X edge (4.70) too thin!"
    assert base_raw.is_inside((4.70, 0.0, FLOOR_Z - 0.10)), "Floor under LP502030 -X edge (4.70) missing near Z=FLOOR_Z!"
    assert not base_raw.is_inside((4.70, 0.0, FLOOR_Z + 0.05)), "Unexpected protrusion above Z=FLOOR_Z under LiPo!"
    assert base_raw.is_inside((44.00, 0.0, POD_Z0 + 0.25)), "Floor under +X cavity edge too thin!"

    tongue, clr_outer = _build_smooth_slip_tongue_and_clr(H_SHELF, radial_clr=0.12)

    # SINGLE-MIC MK1 ONLY: cut -Y corner notch only; +Y tongue stays 100% SOLID & UNBROKEN!
    ang_mk1 = math.degrees(math.atan2(-17.40 - MIC_CY_MK1, 1.90 - MIC_CX))
    mk1_tongue_notch = (
        PosBox(8.00, 19.50, -3.40, +3.40, LID_CEIL_Z - 1.35, H_SHELF + TONGUE_H + 0.40)
        .rotate(Axis.Z, ang_mk1)
        .translate((MIC_CX, MIC_CY_MK1, 0.0))
    )
    tongue = tongue - mk1_tongue_notch
    base = base_raw + tongue
    assert base.is_inside((18.80, CAV_Y1 + 0.70, H_SHELF + 2.00)), "+Y tongue should be solid unbroken (no d2_notch)!"

    # Stepped DIV1 guide wall w/ wide 9.0 mm OPEN BOOK-HINGE WIRE NOTCH (Y=+5.60..+15.00, Z=POD_Z0+2.60)!
    div1_low_south = PosBox(DIV1_X0, DIV1_X1, CAV_Y0 - 0.1, -7.80, FLOOR_Z - 0.10, POD_Z0 + 4.80)
    div1_mid_tall = PosBox(DIV1_X0, DIV1_X1, -7.80, +5.60, FLOOR_Z - 0.10, POD_Z0 + 6.80)
    div1_mid_tall = div1_mid_tall - PosBox(DIV1_X0 - 0.10, DIV1_X1 + 0.10, -5.8, -2.6, POD_Z0 + 4.40, POD_Z0 + 7.00)
    div1_book_hinge_lip = PosBox(DIV1_X0, DIV1_X1, +5.60, +15.00, FLOOR_Z - 0.10, POD_Z0 + 2.60)
    base = base + div1_low_south + div1_mid_tall + div1_book_hinge_lip
    assert base.is_inside((25.50, +10.00, POD_Z0 + 2.00)), "Book-hinge LiPo retention lip missing!"
    assert not base.is_inside((25.50, +10.00, POD_Z0 + 3.10)), "Book-hinge wire notch blocked above lip!"

    # P2 Rear XIAO Support Shelves & +Y Anti-Pushout Backstops
    xiao_shelf_l = PosBox(26.10, 28.50, +4.00, +4.75, FLOOR_Z - 0.10, XIAO_PCB_BOT_Z)
    xiao_backstop_l = PosBox(26.10, 28.50, +4.78, +5.60, FLOOR_Z - 0.10, POD_Z0 + 7.20)
    xiao_shelf_r = PosBox(41.60, 44.32, +3.00, +4.75, FLOOR_Z - 0.10, XIAO_PCB_BOT_Z)
    xiao_backstop_r = PosBox(41.60, 44.32, +4.78, +5.60, FLOOR_Z - 0.10, POD_Z0 + 7.20)
    base = base + xiao_shelf_l + xiao_backstop_l + xiao_shelf_r + xiao_backstop_r

    # 1034 Coin Haptic Motor Pocket (0.60 mm chest floor @ Z=POD_Z0..POD_Z0+0.60) + collar w/ WIDE 6.0 mm +Y runway!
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

    # Layer-quantized Fixed Ø4.0 mm SW1 Plunger Post (FLOOR_Z..SW_PLUNGER_TOP_Z -> 0.24 mm free travel!)
    plunger_post = Cylinder(
        radius=2.00,
        height=(SW_PLUNGER_TOP_Z - FLOOR_Z) + 0.10,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).translate((SW_CX, SW_CY, FLOOR_Z - 0.10))
    base = base + plunger_post
    assert base.is_inside((SW_CX, SW_CY, SW_PLUNGER_TOP_Z - 0.05)), "Fixed SW1 plunger post missing!"
    assert not base.is_inside((SW_CX, SW_CY, SW_PLUNGER_TOP_Z + 0.05)), "Fixed SW1 plunger post too tall!"

    # =========================================================================
    # OPEN-BENCH BAY 2 DISCRETE CRADLES (low 1.50 mm side rails, open lead ends)
    # =========================================================================
    q1_recess = PosBox(26.80, 31.60, -3.80, +1.00, FLOOR_Z - Q1_RECESS, FLOOR_Z + 0.10)
    q1_rails = _make_side_rail_cradle(26.80, 31.60, -3.80, +1.00, FLOOR_Z, RAIL_TOP_Z, sides=("W", "S", "N"))
    d1_rails = _make_side_rail_cradle(34.40, 40.00, -2.80, +0.40, FLOOR_Z, RAIL_TOP_Z, sides=("S", "N"))
    r3_rails = _make_side_rail_cradle(29.40, 39.20, +2.10, +4.70, FLOOR_Z, RAIL_TOP_Z, sides=("S", "N"))
    r1_rails = _make_side_rail_cradle(28.80, 31.50, +6.40, +15.60, FLOOR_Z, RAIL_TOP_Z, sides=("W", "E"))
    r2_rails = _make_side_rail_cradle(32.30, 35.00, +6.40, +15.60, FLOOR_Z, RAIL_TOP_Z, sides=("W", "E"))

    base = (base + q1_rails + d1_rails + r3_rails + r1_rails + r2_rails) - q1_recess

    # Ground-truth BRep clearance assertions on Bay 2!
    assert base.is_inside((HAPTIC_CX, HAPTIC_CY, POD_Z0 + 0.30)), "Motor pocket floor (<0.60 mm) breached!"
    assert not base.is_inside((HAPTIC_CX, HAPTIC_CY, POD_Z0 + 0.75)), "Motor pocket not recessed!"
    assert not base.is_inside((35.21, -4.60, POD_Z0 + 1.50)), "Motor +Y runway BLOCKED!"
    assert not base.is_inside((33.00, -1.50, POD_Z0 + 1.50)), "Open junction plaza BLOCKED!"
    assert base.is_inside((29.20, -1.40, POD_Z0 + 0.30)), "Q1 recessed floor (<0.60 mm) breached!"
    assert not base.is_inside((29.20, -1.40, POD_Z0 + 0.75)), "Q1 flat pocket not recessed!"
    assert not base.is_inside((32.00, -1.40, POD_Z0 + 1.50)), "Q1 +X lead exit blocked!"
    assert not base.is_inside((37.20, -1.20, POD_Z0 + 1.50)), "D1 SMA interior blocked!"
    assert not base.is_inside((34.00, -1.20, POD_Z0 + 1.25)), "D1 -X floor-level pigtail exit blocked!"
    assert not base.is_inside((40.40, -1.20, POD_Z0 + 1.25)), "D1 +X floor-level pigtail exit blocked!"
    assert not base.is_inside((34.30, +3.40, POD_Z0 + 1.50)), "R3 330R interior blocked!"
    assert not base.is_inside((29.00, +3.40, POD_Z0 + 1.25)), "R3 -X floor-level lead exit blocked!"
    assert not base.is_inside((30.15, +11.00, POD_Z0 + 1.50)), "R1 220k interior blocked!"
    assert not base.is_inside((33.65, +11.00, POD_Z0 + 1.50)), "R2 220k interior blocked!"
    assert base.is_inside((31.90, +11.00, POD_Z0 + 1.80)), "R1/R2 center rail missing!"
    assert not base.is_inside((30.15, +6.00, POD_Z0 + 1.25)), "R1 -Y exit blocked!"
    assert not base.is_inside((27.00, +11.00, POD_Z0 + 1.50)), "Book-hinge north gutter X=26.1..28.0 blocked!"

    # =========================================================================
    # PART 1: FRONT HOUSING (armoryclicker_v5_front.step, prints face-down Z=0)
    # =========================================================================
    hull_solid = _build_pebble_hull(H_TOTAL)
    hull = hull_solid - PosBox(CAV_X0, CAV_X1, CAV_Y0, CAV_Y1, FLOOR_Z, LID_CEIL_Z)
    lid_raw = hull - PosBox(-10.0, ENC_L + 10.0, -30.0, 30.0, -5.0, H_SHELF)

    lid_base = lid_raw - clr_outer
    clr_groove = clr_outer - PosBox(CAV_X0 + 0.05, CAV_X1 - 0.05, CAV_Y0 - 0.50, CAV_Y1 - 0.05, H_SHELF - 0.20, H_SHELF + TONGUE_H + 0.30)

    c6_pocket = _rounded_rect_prism(25.20, 44.32, -16.60, -8.20, LID_CEIL_Z - 0.15, XIAO_CEIL_Z, 1.80)

    inlay_mated, pocket_l1, pocket_l2 = _build_v5_dovetail_text_solids()
    lm = _add_v5_paddle_and_upsidedown_sw1(lid_base - pocket_l1 - pocket_l2 - c6_pocket, LID_CEIL_Z, H_TOTAL)
    assert lm.is_inside((12.4, -3.7, H_TOTAL - 0.55)), "Roof backing missing under ARMORY!"
    assert lm.is_inside((12.4, 0.0, H_TOTAL - 0.55)), "Roof backing missing under CLICK!"
    assert lm.is_inside((12.4, +3.7, H_TOTAL - 0.55)), "Roof backing missing under V5.3!"

    # Single-Mic MK1 ONLY (-Y)
    lm = _add_v5_mk1_cup_proud_pads(lm, LID_CEIL_Z, H_TOTAL, hull_clip=hull_solid, clr_outer=clr_groove)

    # XIAO Front-Only Ceiling Piers
    for pr in XIAO_FR["piers"]:
        if "front" in pr["name"]:
            px0, py0, px1, py1 = pr["rect"]
            lm = lm + PosBox(px0, px1, py0, py1, XIAO_PCB_TOP_Z, XIAO_CEIL_Z + 0.15)

    # South-only XIAO -X retaining wall (Y <= -8.20 mm, w/ -12.2..-9.2 open-top wire slot)
    div1_upper = PosBox(DIV1_X0, DIV1_X1, CAV_Y0 + 0.05, -8.20, XIAO_PCB_BOT_Z, XIAO_CEIL_Z + 0.15)
    div1_upper = div1_upper - PosBox(DIV1_X0 - 0.10, DIV1_X1 + 0.10, -12.2, -9.2, XIAO_PCB_BOT_Z - 0.20, POD_Z0 + 8.80)
    lm = lm + div1_upper

    # Front-face 0.40 mm translucent LED windows over CHG1 & D4
    chg_xy = _c6_front_keepout_xy("CHG1")
    usr_xy = _c6_front_keepout_xy("D4")
    for lx, ly in (chg_xy, usr_xy):
        lm = lm - Cylinder(radius=1.50, height=1.20, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (lx, ly, H_TOTAL - 0.40 - 1.00)
        )
        assert lm.is_inside((lx, ly, H_TOTAL - 0.20)), f"Front LED window breached at ({lx:.2f}, {ly:.2f})!"

    # 1-Piece Solid -Y USB-C Cutout: pure SlotOverall(11.00, 4.00) @ Z=POD_Z0+8.27
    usb_z = POD_Z0 + 8.27
    usb_x = XIAO_FR["usb_xy"][0]
    usb_slot = extrude(Plane.XZ * SlotOverall(11.00, 4.00), amount=WALL_USB + 2.40, dir=(0, -1, 0)).translate(
        (usb_x, CAV_Y0 + 0.80, usb_z)
    )
    lm = lm - usb_slot

    lid_print = lm.rotate(Axis.Y, 180.0).translate((ENC_L, 0.0, H_TOTAL))

    import verify_cad_kernel as _vck
    _vck.check_usb_port_contour(lid_print, None, "P1_Front_v53", has_usb_port=True)
    for y_probe in (Y_MIN + 0.5, CAV_Y0 + 0.2):
        assert not lm.is_inside((usb_x, y_probe, usb_z)), f"P1 -Y USB-C aperture blocked at Y={y_probe:.2f}!"
    assert lm.is_inside((usb_x, Y_MIN + 1.0, POD_Z0 + 5.95)), "P1 -Y wall below USB-C too thin!"

    # P1_TEXT Flush Inlay + auto-centered sacrificial alignment frame
    inlay_letters_print = inlay_mated.rotate(Axis.Y, 180.0).translate((ENC_L, 0.0, H_TOTAL))
    lbb = lid_print.bounding_box()
    frame_gap, frame_w = 3.00, 0.80
    align_frame = (
        PosBox(lbb.min.X - frame_gap - frame_w, lbb.max.X + frame_gap + frame_w, lbb.min.Y - frame_gap - frame_w, lbb.max.Y + frame_gap + frame_w, 0.00, 0.20)
        - PosBox(lbb.min.X - frame_gap, lbb.max.X + frame_gap, lbb.min.Y - frame_gap, lbb.max.Y + frame_gap, -0.05, 0.25)
    )
    inlay_print = Compound(children=[inlay_letters_print, align_frame])

    ibb = inlay_print.bounding_box()
    inlay_cx, inlay_cy = 0.5 * (ibb.min.X + ibb.max.X), 0.5 * (ibb.min.Y + ibb.max.Y)
    lid_cx, lid_cy = 0.5 * (lbb.min.X + lbb.max.X), 0.5 * (lbb.min.Y + lbb.max.Y)
    assert abs(inlay_cx - lid_cx) < 0.001 and abs(inlay_cy - lid_cy) < 0.001, "Inlay vs Lid XY center mismatch!"
    assert abs(ibb.min.Z) < 0.001 and abs(ibb.max.Z - 0.40) < 0.001, f"Inlay Z bad: [{ibb.min.Z}, {ibb.max.Z}]"
    assert abs(lbb.min.Z) < 0.001 and abs(lbb.max.Z - 6.06) < 0.001, f"Lid Z bad: [{lbb.min.Z}, {lbb.max.Z}]"

    inter_inlay = inlay_print.intersect(lid_print)
    vol_inlay = sum(s.volume for s in inter_inlay.solids()) if inter_inlay and hasattr(inter_inlay, "solids") and len(inter_inlay.solids()) > 0 else 0.0
    print(f"v5.3 Text Inlay vs Lid Interference: {vol_inlay:.6f} mm^3 (Center: ({inlay_cx:.4f}, {inlay_cy:.4f}))")
    assert vol_inlay < 1e-4, f"Inlay collides with Lid: {vol_inlay:.6f} mm^3"

    inter = base.intersect(lm)
    vol = sum(s.volume for s in inter.solids()) if inter and hasattr(inter, "solids") and len(inter.solids()) > 0 else 0.0
    print(f"ArmoryClicker v5.3 Mated Interference: {vol:.6f} mm^3")
    assert vol < 0.15, f"Mated collision: {vol:.4f} mm^3"

    z0_edges = [e for e in base.edges() if abs(e.bounding_box().min.Z) < 0.03 and abs(e.bounding_box().max.Z) < 0.03]
    print(f"P2 Backplate Z=0 perimeter edge count: {len(z0_edges)}")

    # Optional external haptic coupling dome (P3)
    dome = Cylinder(radius=5.20, height=0.90, align=(Align.CENTER, Align.CENTER, Align.MIN))
    dome_top_edge = [e for e in dome.edges() if abs(e.bounding_box().min.Z - 0.90) < 0.03]
    dome = chamfer(dome_top_edge, length=0.50)

    # Export ONLY pre-oriented (Z=0) Production STEPs to models/
    os.makedirs(MODELS_DIR, exist_ok=True)
    b_path = os.path.join(MODELS_DIR, "armoryclicker_v5_backplate.step")
    l_path = os.path.join(MODELS_DIR, "armoryclicker_v5_front.step")
    t_path = os.path.join(MODELS_DIR, "armoryclicker_v5_front_text_inlay.step")
    d_path = os.path.join(MODELS_DIR, "armoryclicker_v5_haptic_coupling_dome.step")
    export_step(base, b_path)
    export_step(lid_print, l_path)
    export_step(inlay_print, t_path)
    export_step(dome, d_path)
    print(f"Exported v5.3 production STEPs:\n  {b_path}\n  {l_path}\n  {t_path}\n  {d_path}")

    # Verify 3D wire routes (all Z shifted by +POD_Z0!)
    pins = XIAO_FR["pins"]
    routes = [
        {"net": "BAT+_SEAM", "color": "#dc2626", "points": [[21.5, +14.2, POD_Z0 + 4.6], [25.5, +14.2, POD_Z0 + 4.6], [27.0, +14.2, POD_Z0 + 4.6], [30.15, +15.8, POD_Z0 + 3.8]]},
        {"net": "GND_SEAM",  "color": "#111827", "points": [[21.5, +12.6, POD_Z0 + 4.6], [25.5, +12.6, POD_Z0 + 4.6], [27.0, +12.6, POD_Z0 + 4.6], [27.0, +7.0, POD_Z0 + 4.6]]},
        {"net": "D10_SEAM",  "color": "#ec4899", "points": [[pins["D10"][0], pins["D10"][1], POD_Z0 + 4.6], [27.0, -5.83, POD_Z0 + 4.6], [27.0, +3.4, POD_Z0 + 4.6], [29.0, +3.4, POD_Z0 + 2.0]]},
        {"net": "D0_SEAM",   "color": "#06b6d4", "points": [[pins["D0"][0], pins["D0"][1], POD_Z0 + 4.6], [40.8, +6.2, POD_Z0 + 4.6], [33.65, +6.2, POD_Z0 + 3.8], [30.15, +6.2, POD_Z0 + 3.8]]},
        {"net": "MOTOR+",    "color": "#ef4444", "points": [[36.5, -5.8, POD_Z0 + 1.8], [36.5, -4.2, POD_Z0 + 1.8], [40.6, -4.2, POD_Z0 + 1.8], [40.6, -1.2, POD_Z0 + 1.8]]},
        {"net": "MOTOR-",    "color": "#1e293b", "points": [[33.8, -5.8, POD_Z0 + 1.8], [33.0, -3.5, POD_Z0 + 1.8], [33.0, -1.2, POD_Z0 + 1.8]]},
        {"net": "BTN1_D1",   "color": "#2563eb", "points": [[pins["D1"][0], pins["D1"][1], POD_Z0 + 7.8], [39.2, +5.2, POD_Z0 + 7.8], [39.2, +8.4, POD_Z0 + 7.8], [35.4, +8.4, POD_Z0 + 7.8]]},
        {"net": "GND_SW",    "color": "#475569", "points": [[pins["GND"][0], pins["GND"][1], POD_Z0 + 7.8], [29.1, +5.2, POD_Z0 + 7.8], [32.5, +12.5, POD_Z0 + 7.8], [35.4, +12.5, POD_Z0 + 7.8]]},
        {"net": "MIC_D2",    "color": "#8b5cf6", "points": [[pins["D2"][0], pins["D2"][1], POD_Z0 + 8.2], [35.2, -10.5, POD_Z0 + 8.2], [24.0, -10.5, POD_Z0 + 8.2], [19.8, -8.8, POD_Z0 + 7.4]]},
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
    scratch_dir = os.path.join(artifact_dir, "scratch")
    os.makedirs(scratch_dir, exist_ok=True)
    spec = {
        "project": "ArmoryClicker v5.3 Production (48.8 x 38.6 x 14.1 mm — No Paddle y_rib, 80% Straight-Strap Bridge & Eased Wings)",
        "title": "ArmoryClicker v5.3 — Flat 1.75 mm Paddle (No y_rib) + 1.40 mm 80% Strap Bridge + R=18.3 mm Ski-Tip Wings",
        "architecture": "method2",
        "uses_wire_combs": False,
        "allow_base_build_plate_supports": True,
        "has_usb_port": False,
        "has_electronics": True,
        "has_z0_deboss": False,
        "well_floor_z": FLOOR_Z,
        "recessed_jack_pockets": [
            {"x0": -9.50, "y0": -19.50, "x1": -5.80, "y1": 19.50},    # -X flat skin-side crossbar (Z=1.60)
            {"x0": 54.60, "y0": -19.50, "x1": 58.30, "y1": 19.50},    # +X flat skin-side crossbar (Z=1.60)
            {"x0": 29.70, "y0": -16.40, "x1": 40.70, "y1": -5.40},    # 1034 motor recess (Z=3.60)
            {"x0": 26.60, "y0": -4.00,  "x1": 31.80, "y1": 1.20},     # Q1 flat 2N2222 recess (Z=3.60)
        ],
        "mated_lid_translate_z": H_TOTAL,
        "pier_slice_z": POD_Z0 + 2.00,
        "comb_slice_z": POD_Z0 + 5.30,
        "longitudinal_slice_x": round(HAPTIC_CX, 2),
        "transverse_slice_y": round(HAPTIC_CY, 2),
        "comb_zoom_box": [20.0, 47.4, -19.0, 19.0],
        "z_budget": {"required_stack_mm": 13.60, "max_excess_mm": 1.20},
        "xy_compactness_exempt": True,
        "components": [
            {"label": "LP502030 LiPo 250mAh", "x": 4.70, "y": -16.20, "w": 19.92, "h": 30.75},
            {"label": "XIAO ESP32-C6 (Front-Facing)", "x": round(XIAO_BX0, 3), "y": round(XIAO_BY0, 3), "w": round(XIAO_BX1 - XIAO_BX0, 3), "h": round(XIAO_BY1 - XIAO_BY0, 3)},
            {"label": "SW1 6.05x6.05mm (Upside-Down)", "x": round(SW_CX - 3.025, 3), "y": round(SW_CY - 3.025, 3), "w": 6.05, "h": 6.05},
        ],
        "pcb_supports": [],
        "lid_snaps": [],
        "chip_pockets": [
            {"name": "LP502030_LiPo_Bay", "min": [5.2, -16.0, POD_Z0 + 1.2], "max": [23.9, 14.3, POD_Z0 + 5.2]},
            {"name": "Coin_Haptic_1034_Pocket", "min": [31.2, -14.9, POD_Z0 + 0.65], "max": [39.2, -6.9, POD_Z0 + 3.8]},
            {"name": "Q1_2N2222_Flat_Cradle", "min": [27.0, -3.6, POD_Z0 + 0.65], "max": [31.4, +0.8, POD_Z0 + 4.0]},
            {"name": "D1_SMA_Diode_Cradle", "min": [34.6, -2.6, POD_Z0 + 1.1], "max": [39.8, +0.2, POD_Z0 + 3.2]},
            {"name": "R3_330R_Cradle", "min": [29.6, +2.3, POD_Z0 + 1.1], "max": [39.0, +4.5, POD_Z0 + 3.2]},
            {"name": "R1_220k_Cradle", "min": [29.0, +6.6, POD_Z0 + 1.1], "max": [31.3, +15.4, POD_Z0 + 3.2]},
            {"name": "R2_220k_Cradle", "min": [32.5, +6.6, POD_Z0 + 1.1], "max": [34.8, +15.4, POD_Z0 + 3.2]},
        ],
        "wire_routes_3d": routes,
    }
    spec_path = os.path.join(scratch_dir, "armoryclicker_v5_prod_spec.json")
    with open(spec_path, "w", encoding="utf-8") as fp:
        json.dump(spec, fp, indent=2)
    print(f"Wrote v5.3 Gate-4 spec JSON: {spec_path}")
    print(f"Front LED Windows: CHG1={chg_xy}, D4={usr_xy}")
    print(f"XIAO Pins (P1 coords): { {k: (round(v[0],2), round(v[1],2)) for k, v in XIAO_FR['pins'].items()} }")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build ArmoryClicker v5.0 production CAD STEPs.")
    parser.add_argument("--artifact-dir", default=DEFAULT_ARTIFACT_DIR)
    args = parser.parse_args()
    build_v5_production(artifact_dir=args.artifact_dir)
