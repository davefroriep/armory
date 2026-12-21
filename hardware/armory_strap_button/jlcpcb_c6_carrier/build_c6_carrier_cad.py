"""
build_c6_carrier_cad.py
CANONICAL ENCLOSURE CAD GENERATOR — ArmoryClicker vX-C6 Rev 2 (Tucked-Bar Compact Full-Size-Button Enclosure for JLCPCB Carrier PCB).

Dimensions: 50.00 x 42.00 x 12.20 mm (ZERO sticking-out wings — 18.1 mm NARROWER on chest than Rev 1's 68.10 mm!)
  - Empty removable P1 lid (ZERO wires, ZERO electronics glued in lid!) + positive-click side snap beads
  - FULL-SIZE 22.60 x 21.60 mm (488 mm^2) living-hinge chest paddle over SW1 @ (41.00, +11.40)
    with integrated Ø3.40 mm plunger nub (0.20 mm free travel to TS-1187A-B-A-B actuator, 1.85 mm clear over XIAO RF shield!)
  - 1-piece -Y chin USB-C stadium cutout aligned to Seeed XIAO ESP32-C6 @ (35.30, -7.50)
  - Short straight 6.0 mm -Y chin acoustic snorkel directly over top-port MK1 (MSM261S4030H0R @ 16.00, -14.95)
  - Flush Tucked-Under Polar Strap Crossbars (1.40 mm = 80% straight-strap gap, 32.60 mm slot,
    0.55 mm skin-side Z=0 bevel, R=0.55 mm strap-top roll, R=2.00 mm rounded belly) inside the 50.0 x 42.0 mm pebble.
  - 2x Ø1.60 mm PCB alignment pins matching NPTH H1/H2 + 0.40 mm solder-fillet relief pockets under PTH pads.
  - 3-line flush dovetail inlay: "ARMORY" / "CLICK" / "PCB2"
"""

import argparse
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
MODELS_DIR = os.path.join(HERE, "models")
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
    Align, Axis, Box, BuildLine, Compound, Cylinder, Face, FontStyle, Kind, Line,
    Plane, Polyline, Rectangle, Shape, SlotOverall, Text, ThreePointArc, Wire,
    chamfer, export_step, extrude, fillet, make_face,
)

# =============================================================================
# ENVELOPE & SHARED CONSTANTS (mm — matched 1:1 to build_c6_carrier_pcb.py!)
# =============================================================================
ENC_L = 50.00
ENC_W = 42.00
Y_MIN = -0.5 * ENC_W            # -21.00 mm
Y_MAX = +0.5 * ENC_W            # +21.00 mm
CORNER_R = 6.50
LID_PEBBLE_CHAMFER = 1.65
LID_PEBBLE_FILLET_R = 2.00
OUTER_Z0_CHAMFER = 0.90

WALL_X_L = 4.30
WALL_X_R = 4.48
WALL_USB = 2.70
WALL_POS_Y = 2.80
CAV_X0 = WALL_X_L               # 4.30 mm
CAV_X1 = ENC_L - WALL_X_R       # 45.52 mm
CAV_Y0 = Y_MIN + WALL_USB       # -18.30 mm
CAV_Y1 = Y_MAX - WALL_POS_Y     # +18.20 mm

POD_Z0 = 3.00                   # 1.40 mm straight-strap gap (80% of 1.75 mm Polar strap)
BOT_FILLET_R = 2.00
FLOOR_T = 1.00
FLOOR_Z = POD_Z0 + FLOOR_T      # 4.00 mm (PCB bottom seats flat here!)
PCB_T = 0.80
PCB_TOP_Z = FLOOR_Z + PCB_T     # 4.80 mm

H_SHELF = 5.60                  # Cleanly below USB-C bottom (6.12 mm) -> 1-piece P1 USB-C cutout!
TONGUE_H = 3.40                 # Z = 5.60..9.00 mm
TONGUE_T = 1.40
LID_CEIL_Z = 10.45              # 0.82 mm clear over XIAO USB-C (9.63), 1.69 over LiPo (8.76), 3.45 over motor!
ROOF_T = 1.75
H_TOTAL = LID_CEIL_Z + ROOF_T   # 12.20 mm (1.90 mm THINNER than v5.2!)

# Flush Tucked-Under Polar Strap Crossbars (50.00 mm overall — 18.1 mm NARROWER than Rev 1!)
BAR_X0 = 1.80                   # Left crossbar X=1.80..4.80 (mirrored on right: 45.20..48.20)
BAR_W_X = 3.00
BAR_H = 1.60
WING_Z0_CHAMFER = 0.55
SLOT_LEN_Y = 32.60              # Y=-16.30..+16.30 (leaves 4.70 mm solid N/S bridge posts!)

# Matched PCB Coordinates (CAD coords: Y_cad = -Y_kicad!)
U1_CX, U1_CY = 35.30, -7.50
MOT_CX, MOT_CY = 31.20, +11.40
HAPTIC_POCKET_D = 10.60
HAPTIC_RECESS = 0.40            # 0.60 mm solid chest floor

SW_CX, SW_CY = 41.00, +11.40
SW_TOP_Z = PCB_TOP_Z + 1.50     # 6.30 mm (TS-1187A-B-A-B actuator tip)
SW_NUB_Z0 = SW_TOP_Z + 0.20     # 6.50 mm (0.20 mm free travel!)

MK1_CX, MK1_CY = 16.00, -14.95
MK1_TOP_Z = PCB_TOP_Z + 1.25    # 6.05 mm (MSM261S4030H0R top metal lid)

# NPTH Alignment Pins (match H1/H2 in build_c6_carrier_pcb.py!)
ALIGN_PINS = [
    (38.00, +16.10, 0.80),      # H1 (Ø1.60 pin in Ø1.80 hole)
    (31.50, +1.20,  0.80),      # H2 (under XIAO, stops at Z=4.75 flush inside PCB!)
]

# FULL-SIZE Living-Hinge Chest Paddle (22.60 x 21.60 mm = 488 mm^2 — 1.85 mm clear over XIAO RF shield!)
HINGE_X0 = 22.60
PADDLE_X1 = 45.20
PADDLE_Y0 = -4.50
PADDLE_Y1 = +17.10
SLOT_GAP = 0.34
HINGE_THICK = 0.60
PADDLE_CORNER_R = 3.20
BTN_CX = 33.90
BTN_CY = 0.5 * (PADDLE_Y0 + PADDLE_Y1)  # +6.30 mm

C6 = component_lib.load("xiao_esp32_c6")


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


def _build_pcb_text_solids():
    text_specs = [
        ("ARMORY", 3.9, 12.8, -3.7),
        ("CLICK",  3.9, 12.8,  0.0),
        ("PCB2",   3.9, 12.8, +3.7),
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

    inlay_l1 = [extrude(f, amount=0.21).translate((0.0, 0.0, H_TOTAL - 0.21)) for f in orig_faces]
    inlay_l2 = [extrude(f, amount=0.20).translate((0.0, 0.0, H_TOTAL - 0.40)) for f in inlay_l2_faces]
    pocket_l1 = _union_shapes([extrude(f, amount=0.41).translate((0.0, 0.0, H_TOTAL - 0.21)) for f in orig_faces])
    pocket_l2 = _union_shapes([extrude(f, amount=0.20).translate((0.0, 0.0, H_TOTAL - 0.40)) for f in pocket_l2_faces])
    return _union_shapes(inlay_l1 + inlay_l2), pocket_l1, pocket_l2


def _build_base_outer():
    """Smooth 50.00 x 42.00 mm pebble base with FLUSH TUCKED-UNDER Polar strap crossbars (ZERO wings!)."""
    outer_clip = _rounded_rect_prism(0.0, ENC_L, Y_MIN, Y_MAX, -0.50, H_SHELF + 0.50, CORNER_R)

    pod_raw = _rounded_rect_prism(0.0, ENC_L, Y_MIN, Y_MAX, POD_Z0, H_SHELF, CORNER_R)
    pod_bot_edges = [
        e for e in pod_raw.edges()
        if abs(e.bounding_box().min.Z - POD_Z0) < 0.03 and abs(e.bounding_box().max.Z - POD_Z0) < 0.03
    ]
    pod_raw = fillet(pod_bot_edges, radius=BOT_FILLET_R)

    lug_y0 = 0.5 * SLOT_LEN_Y       # 16.30 mm (leaves 4.70 mm solid N/S bridge posts!)
    bar_x1 = BAR_X0 + BAR_W_X       # 4.80 mm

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

    post_x1 = bar_x1 + 3.60         # 8.40 mm
    with BuildLine(Plane.XZ) as bl_post:
        Line((BAR_X0 + WING_Z0_CHAMFER, 0.0), (bar_x1 - WING_Z0_CHAMFER, 0.0))
        Line((bar_x1 - WING_Z0_CHAMFER, 0.0), (bar_x1, WING_Z0_CHAMFER))
        Line((bar_x1, WING_Z0_CHAMFER), (post_x1, POD_Z0 + BOT_FILLET_R))
        Line((post_x1, POD_Z0 + BOT_FILLET_R), (post_x1, H_SHELF))
        Line((post_x1, H_SHELF), (0.0, H_SHELF))
        Line((0.0, H_SHELF), (0.0, POD_Z0))
        Line((0.0, POD_Z0), (BAR_X0, WING_Z0_CHAMFER))
        Line((BAR_X0, WING_Z0_CHAMFER), (BAR_X0 + WING_Z0_CHAMFER, 0.0))
    post_raw = extrude(make_face(bl_post.line), amount=(Y_MAX - lug_y0) + 1.0, dir=(0, -1, 0)).translate((0.0, Y_MAX + 0.5, 0.0))
    post_raw = post_raw & PosBox(-1.0, post_x1 + 1.0, lug_y0, Y_MAX + 1.0, -0.5, H_SHELF + 0.5)
    post_clipped = post_raw & outer_clip

    wq = bar_flat + post_clipped

    qbox = PosBox(-1.0, 0.5 * ENC_L, 0.0, Y_MAX + 1.0, -1.0, H_SHELF + 1.0)
    q = (pod_raw + wq) & qbox
    half_l = q + q.mirror(Plane.XZ)
    full_base = half_l + half_l.mirror(Plane.YZ.offset(0.5 * ENC_L))
    assert len(full_base.solids()) == 1
    return full_base


def _build_tongue_and_clr(radial_clr=0.12):
    y_tongue_start = CAV_Y0 + 3.00  # -15.30 mm
    tongue_outer = _rounded_rect_prism(
        CAV_X0 - TONGUE_T, CAV_X1 + TONGUE_T,
        y_tongue_start - 1.00, CAV_Y1 + TONGUE_T,
        H_SHELF - 0.10, H_SHELF + TONGUE_H, 3.65,
    )
    tongue_inner = PosBox(CAV_X0, CAV_X1, CAV_Y0 - 0.50, CAV_Y1, H_SHELF - 0.20, H_SHELF + TONGUE_H + 0.20)
    tongue = (tongue_outer - tongue_inner) - PosBox(
        -10.0, ENC_L + 10.0, Y_MIN - 5.0, y_tongue_start, H_SHELF - 0.50, H_SHELF + TONGUE_H + 0.50
    )

    # Positive-click retention beads on -X and +X tongues (computed directly from tx_l & tx_r since WALL_X_L != WALL_X_R!)
    bead_z0, bead_z1, bead_p = H_SHELF + 1.20, H_SHELF + 2.20, 0.24
    tx_l = CAV_X0 - TONGUE_T
    tx_r = CAV_X1 + TONGUE_T
    with BuildLine(Plane.XZ) as bl_l:
        Line((tx_l + 0.15, bead_z0 - 0.25), (tx_l, bead_z0))
        Line((tx_l, bead_z0), (tx_l - bead_p, bead_z0 + 0.25))
        Line((tx_l - bead_p, bead_z0 + 0.25), (tx_l - bead_p, bead_z1 - 0.25))
        Line((tx_l - bead_p, bead_z1 - 0.25), (tx_l, bead_z1))
        Line((tx_l, bead_z1), (tx_l + 0.15, bead_z1 + 0.25))
        Line((tx_l + 0.15, bead_z1 + 0.25), (tx_l + 0.15, bead_z0 - 0.25))
    bead_l = extrude(make_face(bl_l.line), amount=4.50, both=True).translate((0.0, +1.0, 0.0))
    with BuildLine(Plane.XZ) as bl_r:
        Line((tx_r - 0.15, bead_z0 - 0.25), (tx_r, bead_z0))
        Line((tx_r, bead_z0), (tx_r + bead_p, bead_z0 + 0.25))
        Line((tx_r + bead_p, bead_z0 + 0.25), (tx_r + bead_p, bead_z1 - 0.25))
        Line((tx_r + bead_p, bead_z1 - 0.25), (tx_r, bead_z1))
        Line((tx_r, bead_z1), (tx_r - 0.15, bead_z1 + 0.25))
        Line((tx_r - 0.15, bead_z1 + 0.25), (tx_r - 0.15, bead_z0 - 0.25))
    bead_r = extrude(make_face(bl_r.line), amount=4.50, both=True).translate((0.0, +1.0, 0.0))
    tongue = tongue + bead_l + bead_r

    clr_outer = _rounded_rect_prism(
        CAV_X0 - TONGUE_T - radial_clr, CAV_X1 + TONGUE_T + radial_clr,
        y_tongue_start - 1.10, CAV_Y1 + TONGUE_T + radial_clr,
        H_SHELF - 0.10, H_SHELF + TONGUE_H + 0.15, 3.65 + radial_clr,
    ) - PosBox(-10.0, ENC_L + 10.0, Y_MIN - 5.0, y_tongue_start - 0.10, H_SHELF - 0.50, H_SHELF + TONGUE_H + 0.50)

    poc_p = bead_p + radial_clr + 0.06
    with BuildLine(Plane.XZ) as bl_pl:
        Line((tx_l + 0.15, bead_z0 - 0.35), (tx_l - poc_p, bead_z0 + 0.15))
        Line((tx_l - poc_p, bead_z0 + 0.15), (tx_l - poc_p, bead_z1 - 0.15))
        Line((tx_l - poc_p, bead_z1 - 0.15), (tx_l + 0.15, bead_z1 + 0.35))
        Line((tx_l + 0.15, bead_z1 + 0.35), (tx_l + 0.15, bead_z0 - 0.35))
    poc_l = extrude(make_face(bl_pl.line), amount=4.70, both=True).translate((0.0, +1.0, 0.0))
    with BuildLine(Plane.XZ) as bl_pr:
        Line((tx_r - 0.15, bead_z0 - 0.35), (tx_r + poc_p, bead_z0 + 0.15))
        Line((tx_r + poc_p, bead_z0 + 0.15), (tx_r + poc_p, bead_z1 - 0.15))
        Line((tx_r + poc_p, bead_z1 - 0.15), (tx_r - 0.15, bead_z1 + 0.35))
        Line((tx_r - 0.15, bead_z1 + 0.35), (tx_r - 0.15, bead_z0 - 0.35))
    poc_r = extrude(make_face(bl_pr.line), amount=4.70, both=True).translate((0.0, +1.0, 0.0))
    clr_outer = clr_outer + poc_l + poc_r
    return tongue, clr_outer


def _c6_front_keepout_xy(ref_name):
    for k in C6["keepouts_top_face"]:
        if k["ref"] == ref_name:
            L, W = C6["length"], C6["width"]
            def xf(xl, yl):
                dx = xl - 0.5 * L
                dy = -(yl - 0.5 * W)
                return (U1_CX + dy, U1_CY - dx)
            p0, p1 = xf(k["x0"], k["y0"]), xf(k["x1"], k["y1"])
            return (0.5 * (p0[0] + p1[0]), 0.5 * (p0[1] + p1[1]))
    raise KeyError(ref_name)


def build_pcb_enclosure(artifact_dir=DEFAULT_ARTIFACT_DIR):
    # =========================================================================
    # PART 2: P2 CHEST BACKPLATE (holds PCB flat @ Z=4.00, motor @ 3.60!)
    # =========================================================================
    base_outer = _build_base_outer()
    base_raw = base_outer - PosBox(CAV_X0, CAV_X1, CAV_Y0, CAV_Y1, FLOOR_Z, H_SHELF + 1.0)
    tongue, clr_outer = _build_tongue_and_clr(radial_clr=0.12)
    base = base_raw + tongue

    # 1034 Coin Haptic Motor Pocket (0.60 mm floor) @ (31.20, +11.40)
    motor_pocket = Cylinder(radius=0.5 * HAPTIC_POCKET_D, height=HAPTIC_RECESS + 0.10, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
        (MOT_CX, MOT_CY, FLOOR_Z - HAPTIC_RECESS)
    )
    # Shallow 0.40 mm PTH solder-fillet relief pockets (0.60 mm solid chest floor underneath!)
    rel_u1_bat = PosBox(33.20, 38.40, -3.60, -0.30, FLOOR_Z - 0.40, FLOOR_Z + 0.10)
    rel_j_bat  = PosBox(5.00, 10.80, -16.80, -13.60, FLOOR_Z - 0.40, FLOOR_Z + 0.10)
    rel_j_mot  = PosBox(25.40, 36.80, +3.20, +5.90, FLOOR_Z - 0.40, FLOOR_Z + 0.10)
    base = base - motor_pocket - rel_u1_bat - rel_j_bat - rel_j_mot

    # 2x Ø1.60 mm PCB alignment pins (flush at Z=4.75 -> zero touch to XIAO!)
    for px, py, pr in ALIGN_PINS:
        base = base + Cylinder(radius=pr, height=0.85, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((px, py, FLOOR_Z - 0.10))

    # =========================================================================
    # PART 1: P1 EMPTY REMOVABLE LID (ZERO wires, ZERO glued electronics!)
    # =========================================================================
    hull_solid = _build_pebble_hull(H_TOTAL)
    hull = hull_solid - PosBox(CAV_X0, CAV_X1, CAV_Y0, CAV_Y1, FLOOR_Z, LID_CEIL_Z)
    lid_raw = hull - PosBox(-10.0, ENC_L + 10.0, -30.0, 30.0, -5.0, H_SHELF)
    lid_base = lid_raw - clr_outer

    inlay_mated, pocket_l1, pocket_l2 = _build_pcb_text_solids()
    lm = lid_base - pocket_l1 - pocket_l2

    # Full-Size Living-Hinge Chest Paddle (22.60 x 21.60 mm = 488 mm^2 — 1.85 mm clear over XIAO RF shield!)
    pad_outer = _rounded_rect_prism(
        HINGE_X0 - 4.0, PADDLE_X1 + SLOT_GAP, PADDLE_Y0 - SLOT_GAP, PADDLE_Y1 + SLOT_GAP,
        LID_CEIL_Z - 0.25, H_TOTAL + 0.35, PADDLE_CORNER_R + SLOT_GAP,
    )
    pad_inner = _rounded_rect_prism(
        HINGE_X0 - 4.0, PADDLE_X1, PADDLE_Y0, PADDLE_Y1,
        LID_CEIL_Z - 0.35, H_TOTAL + 0.45, PADDLE_CORNER_R,
    )
    u_slot = (pad_outer - pad_inner).intersect(
        PosBox(HINGE_X0, PADDLE_X1 + SLOT_GAP + 1.0, PADDLE_Y0 - SLOT_GAP - 1.0, PADDLE_Y1 + SLOT_GAP + 1.0, LID_CEIL_Z - 0.30, H_TOTAL + 0.40)
    )
    strap_w = 4.00
    hinge_relief_bot = PosBox(HINGE_X0 - 0.20, HINGE_X0 + 3.40, PADDLE_Y0, PADDLE_Y0 + strap_w, LID_CEIL_Z - 0.10, H_TOTAL - HINGE_THICK)
    hinge_relief_top = PosBox(HINGE_X0 - 0.20, HINGE_X0 + 3.40, PADDLE_Y1 - strap_w, PADDLE_Y1, LID_CEIL_Z - 0.10, H_TOTAL - HINGE_THICK)
    slit_len = (PADDLE_Y1 - PADDLE_Y0) - 2.0 * strap_w  # 13.60 mm
    hinge_split = extrude(
        Plane.XY.offset(LID_CEIL_Z - 0.25) * SlotOverall(slit_len, SLOT_GAP).rotate(Axis.Z, 90.0),
        amount=(H_TOTAL - LID_CEIL_Z) + 0.65,
    ).translate((HINGE_X0 + 0.5 * SLOT_GAP, BTN_CY, 0.0))

    moat_out = _rounded_rect_prism(BTN_CX - 8.20, BTN_CX + 8.20, BTN_CY - 7.80, BTN_CY + 7.80, H_TOTAL - 0.45, H_TOTAL + 0.25, 2.40)
    moat_in = _rounded_rect_prism(BTN_CX - 7.00, BTN_CX + 7.00, BTN_CY - 6.60, BTN_CY + 6.60, H_TOTAL - 0.50, H_TOTAL + 0.35, 1.40)
    grip_cuts = None
    for dy in (-3.00, 0.00, +3.00):
        g = extrude(Plane.XY.offset(H_TOTAL - 0.45) * SlotOverall(10.0, 1.35), amount=0.70).translate((BTN_CX, BTN_CY + dy, 0.0))
        grip_cuts = g if grip_cuts is None else (grip_cuts + g)

    lm = lm - u_slot - (hinge_relief_bot + hinge_relief_top) - hinge_split - (moat_out - moat_in) - grip_cuts

    # Integrated Ø3.40 mm downward plunger nub over SW1 (TS-1187A-B-A-B @ 41.00, +11.40 -> 0.20 mm free travel!)
    nub = Cylinder(radius=1.70, height=(LID_CEIL_Z - SW_NUB_Z0) + 0.20, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
        (SW_CX, SW_CY, SW_NUB_Z0)
    )
    lm = lm + nub

    # Short 6.0 mm straight -Y chin acoustic column over top-port MK1 (MSM261S4030H0R @ 16.00, -14.95)
    # Snorkel sits at Z=9.85 (9.15..10.55) — strictly above tongue (9.00) & below top pebble chamfer (10.55)!
    mic_skirt = PosBox(MK1_CX - 2.20, MK1_CX + 2.20, Y_MIN + 0.10, MK1_CY + 1.80, MK1_TOP_Z + 0.15, LID_CEIL_Z + 0.25)
    mic_plenum = Cylinder(radius=0.80, height=(LID_CEIL_Z + 0.20) - MK1_TOP_Z, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
        (MK1_CX, MK1_CY, MK1_TOP_Z - 0.10)
    )
    mic_snorkel = extrude(
        Plane.XZ * SlotOverall(1.80, 1.40),
        amount=abs(MK1_CY - Y_MIN) + 1.50,
        dir=(0, -1, 0),
    ).translate((MK1_CX, MK1_CY + 0.40, 9.85))
    lm = (lm + mic_skirt) - mic_plenum - mic_snorkel

    # 1-Piece -Y USB-C Cutout: SlotOverall(11.00, 3.80) @ Z=8.02 (0.52 mm P1 sill below, 1.88 mm roof above!)
    usb_z = 8.02
    usb_slot = extrude(Plane.XZ * SlotOverall(11.00, 3.80), amount=WALL_USB + 2.40, dir=(0, -1, 0)).translate(
        (U1_CX, CAV_Y0 + 0.80, usb_z)
    )
    lm = lm - usb_slot

    # Front-face 0.40 mm translucent LED windows over CHG1 & D4
    chg_xy = _c6_front_keepout_xy("CHG1")
    usr_xy = _c6_front_keepout_xy("D4")
    for lx, ly in (chg_xy, usr_xy):
        lm = lm - Cylinder(radius=1.50, height=1.20, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (lx, ly, H_TOTAL - 0.40 - 1.00)
        )

    # Thumbnail pry dimple on -X lid rim (strictly above H_SHELF so split-plane parity stays 100%!)
    lm = lm - PosBox(-0.50, 0.70, -3.50, +3.50, H_SHELF + 0.25, H_SHELF + 1.05)

    # Clear-zone assertions
    assert not lm.is_inside((SW_CX, SW_CY, SW_TOP_Z + 0.08)), "SW1 0.20 mm free travel blocked!"
    assert lm.is_inside((SW_CX, SW_CY, SW_NUB_Z0 + 0.30)), "SW1 plunger nub missing!"
    assert not lm.is_inside((MK1_CX, MK1_CY, MK1_TOP_Z + 0.50)), "MK1 acoustic plenum blocked!"
    assert not lm.is_inside((MK1_CX, Y_MIN + 0.50, 9.85)), "MK1 -Y chin snorkel blocked!"
    assert lm.is_inside((U1_CX, Y_MIN + 1.0, H_SHELF + 0.25)), "P1 sill below USB-C too thin!"

    lid_print = lm.rotate(Axis.Y, 180.0).translate((ENC_L, 0.0, H_TOTAL))

    import verify_cad_kernel as _vck
    _vck.check_usb_port_contour(lid_print, None, "P1_PCB_Front", has_usb_port=True)

    # Flush Inlay + sacrificial centering frame
    inlay_letters_print = inlay_mated.rotate(Axis.Y, 180.0).translate((ENC_L, 0.0, H_TOTAL))
    lbb = lid_print.bounding_box()
    frame_gap, frame_w = 3.00, 0.80
    align_frame = (
        PosBox(lbb.min.X - frame_gap - frame_w, lbb.max.X + frame_gap + frame_w, lbb.min.Y - frame_gap - frame_w, lbb.max.Y + frame_gap + frame_w, 0.00, 0.20)
        - PosBox(lbb.min.X - frame_gap, lbb.max.X + frame_gap, lbb.min.Y - frame_gap, lbb.max.Y + frame_gap, -0.05, 0.25)
    )
    inlay_print = Compound(children=[inlay_letters_print, align_frame])

    inter = base.intersect(lm)
    vol = sum(s.volume for s in inter.solids()) if inter and hasattr(inter, "solids") and len(inter.solids()) > 0 else 0.0
    print(f"ArmoryClicker vX-C6 PCB Enclosure Mated Interference: {vol:.6f} mm^3 | Total H={H_TOTAL:.2f} mm | P1 print H={lbb.max.Z:.2f} mm")
    assert vol < 0.15, f"Mated collision: {vol:.4f} mm^3"

    dome = Cylinder(radius=5.20, height=0.90, align=(Align.CENTER, Align.CENTER, Align.MIN))
    dome_top = [e for e in dome.edges() if abs(e.bounding_box().min.Z - 0.90) < 0.03]
    dome = chamfer(dome_top, length=0.50)

    os.makedirs(MODELS_DIR, exist_ok=True)
    b_path = os.path.join(MODELS_DIR, "armoryclicker_pcb_backplate.step")
    l_path = os.path.join(MODELS_DIR, "armoryclicker_pcb_front.step")
    t_path = os.path.join(MODELS_DIR, "armoryclicker_pcb_front_text_inlay.step")
    d_path = os.path.join(MODELS_DIR, "armoryclicker_pcb_haptic_coupling_dome.step")
    export_step(base, b_path)
    export_step(lid_print, l_path)
    export_step(inlay_print, t_path)
    export_step(dome, d_path)
    print(f"Exported vX-C6 PCB Enclosure STEPs:\n  {b_path}\n  {l_path}\n  {t_path}\n  {d_path}")

    scratch_dir = os.path.join(artifact_dir, "scratch")
    os.makedirs(scratch_dir, exist_ok=True)
    spec = {
        "project": "ArmoryClicker vX-C6 Rev 2 Tucked-Bar PCB Enclosure (50.0 x 42.0 x 12.2 mm)",
        "title": "ArmoryClicker vX-C6 Rev 2 — Wingless Tucked-Bar Enclosure for JLCPCB Carrier PCB",
        "architecture": "method2",
        "uses_wire_combs": False,
        "allow_base_build_plate_supports": True,
        "has_usb_port": False,
        "has_electronics": True,
        "has_z0_deboss": False,
        "well_floor_z": FLOOR_Z,
        "recessed_jack_pockets": [
            {"x0": 0.00,  "y0": -21.20, "x1": 8.60,  "y1": 21.20},
            {"x0": 41.40, "y0": -21.20, "x1": 50.00, "y1": 21.20},
            {"x0": 25.70, "y0": 5.90,   "x1": 36.70, "y1": 16.90},
            {"x0": 33.00, "y0": -3.80,  "x1": 38.60, "y1": -0.10},
            {"x0": 4.80,  "y0": -17.00, "x1": 11.00, "y1": -13.40},
            {"x0": 25.20, "y0": 3.00,   "x1": 37.00, "y1": 6.10},
        ],
        "mated_lid_translate_z": H_TOTAL,
        "pier_slice_z": POD_Z0 + 2.00,
        "comb_slice_z": FLOOR_Z + 1.00,
        "longitudinal_slice_x": round(SW_CX, 2),
        "transverse_slice_y": round(MOT_CY, 2),
        "comb_zoom_box": [4.0, 46.0, -20.0, 20.0],
        "z_budget": {"required_stack_mm": 11.40, "max_excess_mm": 1.20},
        "xy_compactness_exempt": True,
        "components": [
            {"label": "LP502030 LiPo 250mAh", "x": 4.70, "y": -12.50, "w": 19.92, "h": 30.75},
            {"label": "XIAO ESP32-C6 (on PCB)", "x": round(U1_CX - 8.89, 2), "y": round(U1_CY - 10.50, 2), "w": 17.78, "h": 21.00},
            {"label": "SW1 TS-1187A-B-A-B", "x": round(SW_CX - 2.55, 2), "y": round(SW_CY - 2.55, 2), "w": 5.10, "h": 5.10},
        ],
        "pcb_supports": [],
        "lid_snaps": [],
        "chip_pockets": [
            {"name": "LP502030_LiPo_Bay", "min": [5.2, -12.0, FLOOR_Z + 0.5], "max": [24.0, 17.5, FLOOR_Z + 4.8]},
            {"name": "Coin_Haptic_1034_Pocket", "min": [27.2, 7.4, POD_Z0 + 0.65], "max": [35.2, 15.4, POD_Z0 + 3.8]},
        ],
        "wire_routes_3d": [],
    }
    spec_path = os.path.join(scratch_dir, "armoryclicker_pcb_enc_spec.json")
    with open(spec_path, "w", encoding="utf-8") as fp:
        json.dump(spec, fp, indent=2)
    print(f"Wrote PCB enclosure Gate-4 spec JSON: {spec_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--artifact-dir", default=DEFAULT_ARTIFACT_DIR)
    args = parser.parse_args()
    build_pcb_enclosure(artifact_dir=args.artifact_dir)
