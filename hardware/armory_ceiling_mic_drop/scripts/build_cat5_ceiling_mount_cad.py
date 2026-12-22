"""
Armory Cat5e 90-deg Ceiling Bend Mount (Rev v1.0.1) -- Single-Screw Drywall Mount (PETG)
========================================================================================
Installed & Print Orientation (mm), flat on build plate at Z = 0.00 (Supports: OFF):
  - Plywood ceiling datum : Y = 0.00 mm (3/4" / 19.05 mm plywood at Y > 0, gym at Y < 0)
  - Build plate back wall : Z = 0.00 mm (100% flat back wall, 0.60 mm chamfer, debossed label)
  - Main radius triangle  : X = -3.00 .. +34.00, Y = -34.00 .. 0.00, Z = 0.00 .. 9.20
  - 1/2" drywall screw eye: X = -16.00 .. -3.00, Y = -12.70 .. 0.00, Z = 0.00 .. 13.00
    (#6 x 1" bugle-head drywall screw seats flush at Y = -12.70, biting 12.70 mm / 1/2" into plywood)

Rev v1.0.1 Upgrade (identical physical envelope & fit to v1.0):
  - Replaced 40-segment faceted polygons with TRUE analytical OpenCASCADE RadiusArc / CenterArc /
    fillet / Cone primitives (zero vertical facet stripes on bends or countersinks).
  - Added legible debossed `CAT5 v1.0.1` label on flat Z = 0.00 back wall (DRC 8).
  - Gate 5 uses canonical light-mode `render_brep_3d.py` (`--single`), a crisp 12x-zoomable
    vector SVG dimensioned blueprint, and a 2-panel light-mode installed ceiling context render
    (ZERO `show_edges=True` triangle wireframes!).
"""

from __future__ import annotations

import argparse
import math
import os
import sys
from pathlib import Path

os.environ.setdefault("PYVISTA_OFF_SCREEN", "true")

import cairosvg
import numpy as np
import pyvista as pv
from build123d import (
    Align,
    Axis,
    Box,
    BuildLine,
    BuildPart,
    BuildSketch,
    CenterArc,
    Cone,
    Cylinder,
    FontStyle,
    Line,
    Location,
    Mode,
    Part,
    Plane,
    RadiusArc,
    Solid,
    Text,
    Vector,
    Wire,
    export_step,
    extrude,
    fillet,
    import_step,
    make_face,
)

# ---------------------------------------------------------------------------
# Watchdog imports
# ---------------------------------------------------------------------------
WATCHDOG_SCRIPTS = Path(r"C:\Users\davef\.gemini\config\skills\maker-qa-watchdog\scripts")
if str(WATCHDOG_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(WATCHDOG_SCRIPTS))

from verify_cad_kernel import (  # noqa: E402
    check_fdm_printability_and_overhangs,
)
from render_brep_3d import (  # noqa: E402
    b3d_to_pv_mesh,
    render_single_part_verification,
)

# ---------------------------------------------------------------------------
# Master Parametric Dimensions (mm)
# ---------------------------------------------------------------------------
REV_LABEL = "CAT5 v1.0.1"

# 90-degree Cat5e bend (exceeds TIA-568 4x OD min bend radius for Ø5.2-5.5 mm Cat5e)
CX = 28.00
CY = -27.00
R_CENTER = 22.00
W_CH = 5.60
R_IN_CH = R_CENTER - W_CH / 2.0       # 19.20 mm
R_OUT_CH = R_CENTER + W_CH / 2.0      # 24.80 mm

WALL_INNER = 2.40
R_IN_WALL = R_IN_CH - WALL_INNER      # 16.80 mm
X_RIGHT = 34.00                       # 6.00 mm horizontal lead-in
Y_BOTTOM = -34.00                     # 7.00 mm vertical plumb exit
X_VERT_LEFT = 0.80                    # 2.40 mm left wall beside X=3.20 outer channel edge
X_VERT_RIGHT = 11.20                  # 2.40 mm right wall beside X=8.80 inner channel edge
X_BODY_LEFT = -3.00                   # Meets rear screw eye block

BACK_FLOOR_T = 3.00                   # Z = 0.00 .. 3.00 mm solid backing
CH_DEPTH = 6.20                       # Z = 3.00 .. 9.20 mm open Cat5e channel
BODY_Z_TOP = BACK_FLOOR_T + CH_DEPTH  # 9.20 mm

# Snap retention nubs (3 opposing pairs, 45-deg top/bottom chamfers -> 0 severe overhangs)
NUB_PROUD = 0.30                      # 5.60 -> 5.00 mm momentary snap pinch for Ø5.2-5.5 mm jacket
NUB_SPAN = 2.60
NUB_Z0 = 7.10
NUB_Z1 = 7.40
NUB_Z2 = 8.80
NUB_Z3 = 9.10

# Rear 1/2" (12.70 mm) tall drywall screw eye
EYE_X0 = -16.00
EYE_X1 = -3.00                        # 13.00 mm wide
EYE_Y_HEIGHT = 12.70                  # 0.500" tall -> #6 x 1" screw bites exactly 1/2" into plywood
EYE_Z_TOP = 13.00                     # Flat on Z=0, 2.50 mm true fillets on top Z=13 corners
EYE_TOP_FILLET = 2.50

X_SCREW = -9.50                       # 10.30 mm radial clearance to X=+0.80 vertical cable wall
Z_SCREW = 6.50                        # Centered vertically in screw eye
SHANK_R = 2.00                        # Ø4.00 mm clearance bore for #6 drywall screw
CS_R = 4.30                           # Ø8.60 mm countersink mouth for Ø8.0-8.3 mm bugle head
CS_DEPTH = CS_R - SHANK_R             # 2.30 mm exact 45-deg flare (Y = -10.40 .. -12.70)
CS_FLAT_CAP_Z = 11.40                 # 1.60 mm solid top wall above truncated 45-deg teardrop

CHAMFER_Z0 = 0.60                     # Anti-elephant-foot 45-deg relief at Z = 0.00
DEBOSS_DEPTH = 0.40                   # DRC 8 legible debossed label on flat Z = 0.00 face

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MODELS_DIR = PROJECT_ROOT / "models"
STEP_OUT = MODELS_DIR / "armory_cat5_ceiling_mount_v1_0_1.step"

ARTIFACT_DIR = Path(r"C:\Users\davef\.gemini\antigravity\brain\2efde03f-b256-405a-b002-cdc9586b11dc")
SVG_OUT = ARTIFACT_DIR / "armory_cat5_ceiling_mount_v1_0_1_blueprint.svg"
SVG_PREVIEW_PNG = ARTIFACT_DIR / "scratch" / "armory_cat5_ceiling_mount_v1_0_1_blueprint_preview.png"
BREP_PNG_OUT = ARTIFACT_DIR / "armory_cat5_ceiling_mount_v1_0_1_brep_3d.png"
CONTEXT_PNG_OUT = ARTIFACT_DIR / "armory_cat5_ceiling_mount_v1_0_1_context_3d.png"


# ---------------------------------------------------------------------------
# Analytical BRep Geometry Builders (ZERO Faceted Polygon Stripes!)
# ---------------------------------------------------------------------------
def _build_main_body() -> Part:
    # Radius-triangle outer body with exact analytical RadiusArc
    with BuildPart() as bp_body:
        with BuildSketch(Plane.XY):
            with BuildLine():
                p1 = (X_RIGHT, 0.00)
                p2 = (X_BODY_LEFT, 0.00)
                p3 = (X_BODY_LEFT, -EYE_Y_HEIGHT)
                p4 = (X_VERT_LEFT, -EYE_Y_HEIGHT - (X_VERT_LEFT - X_BODY_LEFT))  # (0.80, -16.50)
                p5 = (X_VERT_LEFT, Y_BOTTOM)
                p6 = (X_VERT_RIGHT, Y_BOTTOM)
                p7 = (X_VERT_RIGHT, CY)                    # (11.20, -27.00)
                p8 = (CX, CY + R_IN_WALL)                  # (28.00, -10.20)
                p9 = (X_RIGHT, CY + R_IN_WALL)             # (34.00, -10.20)
                Line(p1, p2)
                Line(p2, p3)
                Line(p3, p4)
                Line(p4, p5)
                Line(p5, p6)
                Line(p6, p7)
                RadiusArc(p7, p8, radius=R_IN_WALL, short_sagitta=True)
                Line(p8, p9)
                Line(p9, p1)
            make_face()
        extrude(amount=BODY_Z_TOP)
    body = bp_body.part

    # Open side-loading 90-deg Cat5e channel with exact analytical RadiusArcs
    with BuildPart() as bp_ch:
        with BuildSketch(Plane.XY.offset(BACK_FLOOR_T)):
            with BuildLine():
                c1 = (X_RIGHT + 1.0, CY + R_OUT_CH)        # (35.00, -2.20)
                c2 = (CX, CY + R_OUT_CH)                   # (28.00, -2.20)
                c3 = (CX - R_OUT_CH, CY)                   # (3.20, -27.00)
                c4 = (CX - R_OUT_CH, Y_BOTTOM - 1.0)       # (3.20, -35.00)
                c5 = (CX - R_IN_CH, Y_BOTTOM - 1.0)        # (8.80, -35.00)
                c6 = (CX - R_IN_CH, CY)                    # (8.80, -27.00)
                c7 = (CX, CY + R_IN_CH)                    # (28.00, -7.80)
                c8 = (X_RIGHT + 1.0, CY + R_IN_CH)         # (35.00, -7.80)
                Line(c1, c2)
                RadiusArc(c2, c3, radius=-R_OUT_CH, short_sagitta=True)
                Line(c3, c4)
                Line(c4, c5)
                Line(c5, c6)
                RadiusArc(c6, c7, radius=R_IN_CH, short_sagitta=True)
                Line(c7, c8)
                Line(c8, c1)
            make_face()
        extrude(amount=CH_DEPTH + 1.5)

    body = body - bp_ch.part

    # Gentle lead-in flare chamfers on the 4 channel-mouth vertical edges
    mouth_edges = body.edges().filter_by(Axis.Z).filter_by(
        lambda e: (
            abs(e.center().X - X_RIGHT) < 0.05
            and (CY + R_IN_CH - 0.1) < e.center().Y < (CY + R_OUT_CH + 0.1)
        )
        or (
            abs(e.center().Y - Y_BOTTOM) < 0.05
            and (CX - R_OUT_CH - 0.1) < e.center().X < (CX - R_IN_CH + 0.1)
        )
    )
    if len(mouth_edges) > 0:
        body = body.chamfer(0.55, 0.55, mouth_edges)
    return body


def _make_snap_nub_at_line(
    p_center: tuple[float, float],
    tangent: tuple[float, float],
    inward_normal: tuple[float, float],
) -> Part:
    """45-deg beveled retention nub embedded 0.25 mm into channel wall."""
    tx, ty = tangent
    nx, ny = inward_normal
    half_s = NUB_SPAN / 2.0
    embed = -0.25

    def _rect(s0: float, s1: float, d_out: float) -> list[tuple[float, float]]:
        return [
            (p_center[0] + tx * s0 + nx * embed, p_center[1] + ty * s0 + ny * embed),
            (p_center[0] + tx * s1 + nx * embed, p_center[1] + ty * s1 + ny * embed),
            (p_center[0] + tx * s1 + nx * d_out, p_center[1] + ty * s1 + ny * d_out),
            (p_center[0] + tx * s0 + nx * d_out, p_center[1] + ty * s0 + ny * d_out),
        ]

    def _wire_z(pts2d: list[tuple[float, float]], z: float) -> Wire:
        return Wire.make_polygon([(x, y, z) for (x, y) in pts2d], close=True)

    w0 = _wire_z(_rect(-half_s, half_s, 0.01), NUB_Z0)
    w1 = _wire_z(_rect(-half_s, half_s, NUB_PROUD), NUB_Z1)
    w2 = _wire_z(_rect(-half_s, half_s, NUB_PROUD), NUB_Z2)
    w3 = _wire_z(_rect(-half_s, half_s, 0.01), NUB_Z3)
    return (
        Solid.make_loft([w0, w1], ruled=True)
        + Solid.make_loft([w1, w2], ruled=True)
        + Solid.make_loft([w2, w3], ruled=True)
    )


def _build_snap_nubs() -> list[Part]:
    nubs: list[Part] = []
    # Horizontal entry (X = 31.0)
    nubs.append(_make_snap_nub_at_line((31.00, CY + R_OUT_CH), (1.0, 0.0), (0.0, -1.0)))
    nubs.append(_make_snap_nub_at_line((31.00, CY + R_IN_CH), (1.0, 0.0), (0.0, 1.0)))
    # 45-deg bend midpoint (135 deg)
    a = math.radians(135.0)
    ux, uy = math.cos(a), math.sin(a)
    tx, ty = -math.sin(a), math.cos(a)
    nubs.append(_make_snap_nub_at_line((CX + R_OUT_CH * ux, CY + R_OUT_CH * uy), (tx, ty), (-ux, -uy)))
    nubs.append(_make_snap_nub_at_line((CX + R_IN_CH * ux, CY + R_IN_CH * uy), (tx, ty), (ux, uy)))
    # Vertical exit (Y = -30.50)
    nubs.append(_make_snap_nub_at_line((CX - R_OUT_CH, -30.50), (0.0, -1.0), (1.0, 0.0)))
    nubs.append(_make_snap_nub_at_line((CX - R_IN_CH, -30.50), (0.0, -1.0), (-1.0, 0.0)))
    return nubs


def _build_screw_eye() -> Part:
    # Exact analytical box overlapping +0.20 mm into X = -3.00 with true 2.50 mm top fillets
    w = (EYE_X1 + 0.20) - EYE_X0
    cx = 0.5 * (EYE_X0 + (EYE_X1 + 0.20))
    cy = -0.5 * EYE_Y_HEIGHT
    cz = 0.5 * EYE_Z_TOP
    eye = Location((cx, cy, cz)) * Box(w, EYE_Y_HEIGHT, EYE_Z_TOP)
    top_y_edges = eye.edges().filter_by(Axis.Y).filter_by(lambda e: e.center().Z > EYE_Z_TOP - 0.1)
    eye = fillet(top_y_edges, radius=EYE_TOP_FILLET)
    return eye


def _build_screw_bore_cutter() -> Part:
    """
    Pure analytical horizontal teardrop bore + 45-deg bugle-head countersink along Y:
      - Shank (Y = -10.40 .. +1.00): true CenterArc + 45-deg tangents meeting at apex Z=9.33
      - Bugle countersink (Y = -12.70 .. -10.40): true Cone(R=4.30 -> 2.00) + truncated
        45-deg teardrop roof wedge (capped at Z = 11.40 so top wall >= 1.60 mm!)
      - Mouth exit stub (Y = -13.70 .. -12.70): straight R=4.30 + matching cap prism
    """
    y_ply = 1.00
    y_cs0 = -(EYE_Y_HEIGHT - CS_DEPTH)     # -10.40 mm
    y_mouth = -EYE_Y_HEIGHT                # -12.70 mm
    y_out = -EYE_Y_HEIGHT - 1.00           # -13.70 mm

    # Plane XZ with explicit orientation: local X = world X, local Y = world Z, extrude normal = -Y
    xz_shank = Plane(origin=(0.0, y_ply, 0.0), x_dir=(1, 0, 0), z_dir=(0, -1, 0))
    with BuildPart() as bp_shank:
        with BuildSketch(xz_shank):
            with BuildLine():
                d = SHANK_R / math.sqrt(2.0)
                apex_z = Z_SCREW + SHANK_R * math.sqrt(2.0)
                p_r = (X_SCREW + d, Z_SCREW + d)
                p_l = (X_SCREW - d, Z_SCREW + d)
                CenterArc((X_SCREW, Z_SCREW), SHANK_R, start_angle=135.0, arc_size=270.0)
                Line(p_r, (X_SCREW, apex_z))
                Line((X_SCREW, apex_z), p_l)
            make_face()
        extrude(amount=y_ply - y_cs0)      # +1.00 down to -10.40 (11.40 mm)

    # Analytical Cone for exact 45-deg bugle-head countersink (-Y axis from y_mouth to y_cs0)
    # In Location rotation (-90 around X): local +Z points along world +Y
    cs_cone = Location((X_SCREW, 0.5 * (y_mouth + y_cs0), Z_SCREW), (-90.0, 0.0, 0.0)) * Cone(
        bottom_radius=CS_R,
        top_radius=SHANK_R,
        height=CS_DEPTH,
        align=(Align.CENTER, Align.CENTER, Align.CENTER),
    )
    mouth_cyl = Location((X_SCREW, 0.5 * (y_out + y_mouth), Z_SCREW), (-90.0, 0.0, 0.0)) * Cylinder(
        radius=CS_R,
        height=y_mouth - y_out,
        align=(Align.CENTER, Align.CENTER, Align.CENTER),
    )

    # Analytical truncated-teardrop 45-deg roof wedge above the Cone/Cylinder (capped at CS_FLAT_CAP_Z)
    def _roof_wire(r_val: float, y_pos: float) -> Wire:
        d_val = r_val / math.sqrt(2.0)
        full_apex = Z_SCREW + r_val * math.sqrt(2.0)
        if CS_FLAT_CAP_Z < full_apex - 0.02:
            hf = full_apex - CS_FLAT_CAP_Z
            pts = [
                (X_SCREW - d_val, y_pos, Z_SCREW + d_val),
                (X_SCREW + d_val, y_pos, Z_SCREW + d_val),
                (X_SCREW + hf, y_pos, CS_FLAT_CAP_Z),
                (X_SCREW - hf, y_pos, CS_FLAT_CAP_Z),
            ]
        else:
            pts = [
                (X_SCREW - d_val, y_pos, Z_SCREW + d_val),
                (X_SCREW + d_val, y_pos, Z_SCREW + d_val),
                (X_SCREW, y_pos, full_apex),
                (X_SCREW, y_pos, full_apex),
            ]
        return Wire.make_polygon(pts, close=True)

    w0 = _roof_wire(SHANK_R, y_cs0)
    w1 = _roof_wire(CS_R, y_mouth)
    w2 = _roof_wire(CS_R, y_out)
    roof_loft = Solid.make_loft([w0, w1], ruled=True) + Solid.make_loft([w1, w2], ruled=True)

    # Add tiny cylindrical overlap into shank bore for clean boolean union
    overlap_cyl = Location((X_SCREW, y_cs0 + 0.15, Z_SCREW), (-90.0, 0.0, 0.0)) * Cylinder(
        radius=SHANK_R, height=0.30, align=(Align.CENTER, Align.CENTER, Align.CENTER)
    )
    return bp_shank.part + overlap_cyl + cs_cone + mouth_cyl + roof_loft


def _apply_debossed_label(part: Part) -> Part:
    """Deboss crisp CAT5 v1.0.1 label on the flat Z = 0.00 back wall (DRC 8), upright & L-to-R from -Z."""
    # From Z=-inf looking +Z with +Y up: screen RIGHT = -X, screen UP = +Y.
    # Plane(x_dir=(-1,0,0), z_dir=(0,0,-1)) gives y_dir = z x x = (0,+1,0) -> upright & left-to-right!
    label_plane = Plane(origin=(16.50, -5.20, DEBOSS_DEPTH), x_dir=(-1, 0, 0), z_dir=(0, 0, -1))
    with BuildPart() as bp_txt:
        with BuildSketch(label_plane):
            Text(
                REV_LABEL,
                font_size=4.2,
                font="Arial",
                font_style=FontStyle.BOLD,
                align=(Align.CENTER, Align.CENTER),
            )
        extrude(amount=DEBOSS_DEPTH + 0.05)
    return part - bp_txt.part


def build_mount() -> Part:
    body = _build_main_body()
    eye = _build_screw_eye()
    part = body + eye

    for nub in _build_snap_nubs():
        part = part + nub

    part = part - _build_screw_bore_cutter()

    # Anti-elephant-foot chamfer on outer Z = 0.00 perimeter edges (DRC 29)
    z0_edges = part.edges().filter_by(
        lambda e: abs(e.bounding_box().min.Z) < 0.02 and abs(e.bounding_box().max.Z) < 0.02 and e.length > 0.5
    )
    part = part.chamfer(CHAMFER_Z0, CHAMFER_Z0, z0_edges)

    # Deboss project + revision label after Z=0 chamfer so edges never collide
    part = _apply_debossed_label(part)

    # Seat strictly at Z = 0.000
    part = part.moved(Location((0.0, 0.0, -part.bounding_box().min.Z)))
    return part


# ---------------------------------------------------------------------------
# Gate 4 Kernel Verification
# ---------------------------------------------------------------------------
def verify_exported_step(step_path: Path) -> None:
    print(f"[Gate 4] Re-importing exported STEP: {step_path}")
    loaded = import_step(str(step_path))
    solids = loaded.solids()
    assert len(solids) == 1, f"Expected 1 solid, got {len(solids)}"
    solid = solids[0]
    assert solid.is_valid, "BRep solid.is_valid returned False!"

    bb = solid.bounding_box()
    print(
        f"  bbox X=[{bb.min.X:.2f}, {bb.max.X:.2f}] ({bb.size.X:.2f}) "
        f"Y=[{bb.min.Y:.2f}, {bb.max.Y:.2f}] ({bb.size.Y:.2f}) "
        f"Z=[{bb.min.Z:.2f}, {bb.max.Z:.2f}] ({bb.size.Z:.2f})  vol={solid.volume:.1f} mm^3"
    )
    assert abs(bb.min.Z) < 0.01, f"min.Z={bb.min.Z:.3f} != 0"
    assert abs(bb.max.Z - EYE_Z_TOP) < 0.05, f"max.Z={bb.max.Z:.3f} != {EYE_Z_TOP}"
    assert abs(bb.max.Y) < 0.01, f"max.Y={bb.max.Y:.3f} != 0"
    assert abs(bb.min.Y - Y_BOTTOM) < 0.1, f"min.Y={bb.min.Y:.3f} != {Y_BOTTOM}"
    assert abs(bb.min.X - EYE_X0) < 0.1, f"min.X={bb.min.X:.3f} != {EYE_X0}"
    assert abs(bb.max.X - X_RIGHT) < 0.1, f"max.X={bb.max.X:.3f} != {X_RIGHT}"

    def is_in(x: float, y: float, z: float) -> bool:
        return solid.is_inside(Vector(x, y, z))

    for y in (-12.5, -11.0, -8.0, -4.0, -0.5):
        assert not is_in(X_SCREW, y, Z_SCREW), f"Screw bore blocked at Y={y}"
    for y in (-0.3, -6.0, -12.4):
        assert is_in(-14.2, y, 6.5), f"Screw eye missing material at Y={y}"
    assert not is_in(-14.2, -13.0, 6.5), "Screw eye extends past Y=-12.70!"

    a45 = math.radians(135.0)
    for (cx, cy, cz) in (
        (31.0, CY + R_CENTER, 6.0),
        (CX + R_CENTER * math.cos(a45), CY + R_CENTER * math.sin(a45), 6.0),
        (CX - R_CENTER, -31.0, 6.0),
    ):
        assert not is_in(cx, cy, cz), f"Cable channel blocked at ({cx:.2f}, {cy:.2f}, {cz:.2f})"
        assert is_in(cx, cy, 1.5), f"Cable channel back floor missing at ({cx:.2f}, {cy:.2f}, 1.5)"

    check_fdm_printability_and_overhangs(loaded, part_name="armory_cat5_ceiling_mount_v1_0_1")
    bad = [p.name for p in MODELS_DIR.iterdir() if p.is_file() and p.suffix.lower() != ".step"]
    assert not bad, f"Non-STEP files found in models/: {bad}"
    print(f"  [PASS] Gate 4 complete. models/ STEP count = {len(list(MODELS_DIR.glob('*.step')))}")


# ---------------------------------------------------------------------------
# Gate 5 Visual 1: Crisp 12x-Zoomable Vector SVG Dimensioned Engineering Blueprint
# ---------------------------------------------------------------------------
def build_vector_blueprint_svg(svg_path: Path, preview_png_path: Path | None = None) -> None:
    svg_path.parent.mkdir(parents=True, exist_ok=True)

    # Coordinate scale for Side Elevation (X x Y)
    s1 = 10.0
    ox1, oy1 = 290.0, 248.0  # world (0, 0) -> (ox1, oy1), plenty of headroom for header & plywood

    def sx1(wx: float) -> float:
        return ox1 + wx * s1

    def sy1(wy: float) -> float:
        return oy1 - wy * s1  # +Y plywood goes UP, -Y gym goes DOWN

    # Coordinate scale for End / Section View (X x Z) looking along +Y (from -Y)
    s2 = 10.0
    ox2, oy2 = 1065.0, 465.0  # world (X=0, Z=0) -> (ox2, oy2)

    def sx2(wx: float) -> float:
        return ox2 + wx * s2

    def sy2(wz: float) -> float:
        return oy2 - wz * s2  # +Z goes UP

    r_in_w_px = R_IN_WALL * s1
    r_out_c_px = R_OUT_CH * s1
    r_in_c_px = R_IN_CH * s1
    r_ctr_px = R_CENTER * s1

    # Outer radius-triangle SVG path
    outer_path = (
        f"M {sx1(X_RIGHT):.1f},{sy1(0):.1f} "
        f"L {sx1(X_BODY_LEFT):.1f},{sy1(0):.1f} "
        f"L {sx1(X_BODY_LEFT):.1f},{sy1(-EYE_Y_HEIGHT):.1f} "
        f"L {sx1(X_VERT_LEFT):.1f},{sy1(-16.50):.1f} "
        f"L {sx1(X_VERT_LEFT):.1f},{sy1(Y_BOTTOM):.1f} "
        f"L {sx1(X_VERT_RIGHT):.1f},{sy1(Y_BOTTOM):.1f} "
        f"L {sx1(X_VERT_RIGHT):.1f},{sy1(CY):.1f} "
        f"A {r_in_w_px:.1f},{r_in_w_px:.1f} 0 0 1 {sx1(CX):.1f},{sy1(CY + R_IN_WALL):.1f} "
        f"L {sx1(X_RIGHT):.1f},{sy1(CY + R_IN_WALL):.1f} Z"
    )

    # Open side-loading channel SVG path
    ch_path = (
        f"M {sx1(X_RIGHT):.1f},{sy1(CY + R_OUT_CH):.1f} "
        f"L {sx1(CX):.1f},{sy1(CY + R_OUT_CH):.1f} "
        f"A {r_out_c_px:.1f},{r_out_c_px:.1f} 0 0 0 {sx1(CX - R_OUT_CH):.1f},{sy1(CY):.1f} "
        f"L {sx1(CX - R_OUT_CH):.1f},{sy1(Y_BOTTOM):.1f} "
        f"L {sx1(CX - R_IN_CH):.1f},{sy1(Y_BOTTOM):.1f} "
        f"L {sx1(CX - R_IN_CH):.1f},{sy1(CY):.1f} "
        f"A {r_in_c_px:.1f},{r_in_c_px:.1f} 0 0 1 {sx1(CX):.1f},{sy1(CY + R_IN_CH):.1f} "
        f"L {sx1(X_RIGHT):.1f},{sy1(CY + R_IN_CH):.1f} Z"
    )

    # Cat5e centerline arc path
    ctr_path = (
        f"M {sx1(X_RIGHT + 4.5):.1f},{sy1(CY + R_CENTER):.1f} "
        f"L {sx1(CX):.1f},{sy1(CY + R_CENTER):.1f} "
        f"A {r_ctr_px:.1f},{r_ctr_px:.1f} 0 0 0 {sx1(CX - R_CENTER):.1f},{sy1(CY):.1f} "
        f"L {sx1(CX - R_CENTER):.1f},{sy1(Y_BOTTOM - 5.5):.1f}"
    )

    # Teardrop bore profile in End View (X x Z)
    def td_pts(cx_w: float, cz_w: float, r_w: float, cap_z: float | None = None) -> str:
        pts = []
        for i in range(37):
            ang = math.radians(45.0 - 270.0 * (i / 36.0))
            pts.append(f"{sx2(cx_w + r_w * math.cos(ang)):.1f},{sy2(cz_w + r_w * math.sin(ang)):.1f}")
        apex = cz_w + r_w * math.sqrt(2.0)
        if cap_z is not None and cap_z < apex - 0.05:
            hf = apex - cap_z
            pts.append(f"{sx2(cx_w - hf):.1f},{sy2(cap_z):.1f}")
            pts.append(f"{sx2(cx_w + hf):.1f},{sy2(cap_z):.1f}")
        else:
            pts.append(f"{sx2(cx_w):.1f},{sy2(apex):.1f}")
        return " ".join(pts)

    # Snap nub midpoint marker coordinates
    a45 = math.radians(135.0)
    mx45, my45 = CX + R_CENTER * math.cos(a45), CY + R_CENTER * math.sin(a45)

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1440 840" width="1440" height="840" style="background:#ffffff;font-family:Segoe UI,Arial,sans-serif">
  <defs>
    <pattern id="wood" width="16" height="16" patternUnits="userSpaceOnUse" patternTransform="rotate(25)">
      <rect width="16" height="16" fill="#fef3c7"/>
      <line x1="0" y1="0" x2="0" y2="16" stroke="#d97706" stroke-width="1.2" opacity="0.45"/>
      <line x1="8" y1="0" x2="8" y2="16" stroke="#b45309" stroke-width="0.7" opacity="0.35"/>
    </pattern>
    <marker id="arr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M 0 1 L 10 5 L 0 9 z" fill="#0369a1"/>
    </marker>
    <marker id="arrG" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M 0 1 L 10 5 L 0 9 z" fill="#0f766e"/>
    </marker>
  </defs>

  <!-- Outer sheet border -->
  <rect x="18" y="18" width="1404" height="804" rx="8" fill="#ffffff" stroke="#cbd5e1" stroke-width="2"/>

  <!-- Header -->
  <text x="48" y="56" font-size="24" font-weight="700" fill="#0f172a">Armory Cat5e 90° Ceiling Bend Mount — Engineering Blueprint</text>
  <text x="48" y="80" font-size="14" fill="#475569">Rev v1.0.1 • Smooth Analytical BRep • 100% Support-Free Z=0 Print • Single #6 × 1" Bugle-Head Drywall Screw</text>
  <line x1="40" y1="96" x2="1400" y2="96" stroke="#e2e8f0" stroke-width="1.5"/>

  <!-- ==================== PANEL 1: SIDE ELEVATION (X x Y) ==================== -->
  <text x="48" y="128" font-size="16" font-weight="700" fill="#0f172a">1. SIDE ELEVATION — INSTALLED AGAINST 3/4" CEILING PLYWOOD (X × Y)</text>

  <!-- 3/4" plywood ceiling slab (shown cropped neatly below Panel 1 heading) -->
  <rect x="{sx1(-22):.1f}" y="{sy1(9.5):.1f}" width="{(62 * s1):.1f}" height="{9.5 * s1:.1f}" fill="url(#wood)" stroke="#b45309" stroke-width="1.8"/>
  <text x="{sx1(39.0):.1f}" y="{sy1(4.2):.1f}" text-anchor="end" font-size="12" font-weight="700" fill="#92400e">3/4" (19.05 mm) Ceiling Plywood (Y &gt; 0, cropped)</text>
  <line x1="{sx1(-22):.1f}" y1="{sy1(0):.1f}" x2="{sx1(40):.1f}" y2="{sy1(0):.1f}" stroke="#92400e" stroke-width="2.2"/>

  <!-- Main mount body -->
  <path d="{outer_path}" fill="#dbeafe" stroke="#1e3a8a" stroke-width="2.2" stroke-linejoin="round"/>
  <!-- Screw eye block -->
  <rect x="{sx1(EYE_X0):.1f}" y="{sy1(0):.1f}" width="{(EYE_X1 - EYE_X0) * s1:.1f}" height="{EYE_Y_HEIGHT * s1:.1f}" fill="#bfdbfe" stroke="#1e3a8a" stroke-width="2.2"/>
  <!-- Open side-loading groove -->
  <path d="{ch_path}" fill="#ffffff" stroke="#1e3a8a" stroke-width="1.8" stroke-linejoin="round"/>
  <!-- Cat5e centerline -->
  <path d="{ctr_path}" fill="none" stroke="#2563eb" stroke-width="4.2" stroke-dasharray="10 6" stroke-linecap="round"/>

  <!-- 3 Snap retention nub callout dots -->
  <g fill="#f59e0b" stroke="#78350f" stroke-width="1.2">
    <rect x="{sx1(29.7):.1f}" y="{sy1(CY + R_OUT_CH):.1f}" width="{2.6 * s1:.1f}" height="4"/>
    <rect x="{sx1(29.7):.1f}" y="{sy1(CY + R_IN_CH) - 4:.1f}" width="{2.6 * s1:.1f}" height="4"/>
    <circle cx="{sx1(mx45):.1f}" cy="{sy1(my45):.1f}" r="4" fill="none" stroke="#f59e0b" stroke-width="2"/>
    <rect x="{sx1(CX - R_OUT_CH):.1f}" y="{sy1(-29.2):.1f}" width="4" height="{2.6 * s1:.1f}"/>
    <rect x="{sx1(CX - R_IN_CH) - 4:.1f}" y="{sy1(-29.2):.1f}" width="4" height="{2.6 * s1:.1f}"/>
  </g>

  <!-- Hidden drywall screw bore & #6 x 1" screw biting 1/2" into plywood -->
  <rect x="{sx1(X_SCREW - SHANK_R):.1f}" y="{sy1(12.70 - 4.0):.1f}" width="{SHANK_R * 2 * s1:.1f}" height="{(12.70 + EYE_Y_HEIGHT - 4.0) * s1:.1f}" fill="#64748b" fill-opacity="0.28" stroke="#334155" stroke-width="1.4" stroke-dasharray="5 3"/>
  <!-- Bugle head flush at Y = -12.70 -->
  <polygon points="{sx1(X_SCREW - 4.2):.1f},{sy1(-12.70):.1f} {sx1(X_SCREW + 4.2):.1f},{sy1(-12.70):.1f} {sx1(X_SCREW + 2.0):.1f},{sy1(-10.40):.1f} {sx1(X_SCREW - 2.0):.1f},{sy1(-10.40):.1f}" fill="#475569" stroke="#0f172a" stroke-width="1.4"/>
  <!-- Screw axis -->
  <line x1="{sx1(X_SCREW):.1f}" y1="{sy1(12.70 - 2.5):.1f}" x2="{sx1(X_SCREW):.1f}" y2="{sy1(-22.5):.1f}" stroke="#0f766e" stroke-width="1.3" stroke-dasharray="7 4"/>

  <!-- Dimension lines: Panel 1 -->
  <!-- Overall width 50.00 mm -->
  <line x1="{sx1(EYE_X0):.1f}" y1="{sy1(-39.5):.1f}" x2="{sx1(X_RIGHT):.1f}" y2="{sy1(-39.5):.1f}" stroke="#0369a1" stroke-width="1.5" marker-start="url(#arr)" marker-end="url(#arr)"/>
  <line x1="{sx1(EYE_X0):.1f}" y1="{sy1(-12.7):.1f}" x2="{sx1(EYE_X0):.1f}" y2="{sy1(-40.5):.1f}" stroke="#94a3b8" stroke-width="1" stroke-dasharray="3 3"/>
  <line x1="{sx1(X_RIGHT):.1f}" y1="{sy1(-10.2):.1f}" x2="{sx1(X_RIGHT):.1f}" y2="{sy1(-40.5):.1f}" stroke="#94a3b8" stroke-width="1" stroke-dasharray="3 3"/>
  <rect x="{sx1(5.0):.1f}" y="{sy1(-38.0):.1f}" width="110" height="22" rx="4" fill="#ffffff"/>
  <text x="{sx1(10.2):.1f}" y="{sy1(-39.9):.1f}" text-anchor="middle" font-size="13" font-weight="700" fill="#0369a1">50.00 mm</text>

  <!-- Overall height 34.00 mm -->
  <line x1="{sx1(40.2):.1f}" y1="{sy1(0):.1f}" x2="{sx1(40.2):.1f}" y2="{sy1(Y_BOTTOM):.1f}" stroke="#0369a1" stroke-width="1.5" marker-start="url(#arr)" marker-end="url(#arr)"/>
  <line x1="{sx1(X_RIGHT):.1f}" y1="{sy1(0):.1f}" x2="{sx1(41.2):.1f}" y2="{sy1(0):.1f}" stroke="#94a3b8" stroke-width="1" stroke-dasharray="3 3"/>
  <line x1="{sx1(X_VERT_RIGHT):.1f}" y1="{sy1(Y_BOTTOM):.1f}" x2="{sx1(41.2):.1f}" y2="{sy1(Y_BOTTOM):.1f}" stroke="#94a3b8" stroke-width="1" stroke-dasharray="3 3"/>
  <text x="{sx1(41.4):.1f}" y="{sy1(-17.0):.1f}" font-size="13" font-weight="700" fill="#0369a1">34.00 mm</text>

  <!-- Screw eye height 12.70 mm (1/2") -->
  <line x1="{sx1(-20.0):.1f}" y1="{sy1(0):.1f}" x2="{sx1(-20.0):.1f}" y2="{sy1(-12.70):.1f}" stroke="#0f766e" stroke-width="1.5" marker-start="url(#arrG)" marker-end="url(#arrG)"/>
  <text x="{sx1(-20.8):.1f}" y="{sy1(-5.4):.1f}" text-anchor="end" font-size="13" font-weight="700" fill="#0f766e">12.70 mm</text>
  <text x="{sx1(-20.8):.1f}" y="{sy1(-7.7):.1f}" text-anchor="end" font-size="12" fill="#0f766e">(1/2" eye)</text>

  <!-- Driver clearance 10.30 mm -->
  <line x1="{sx1(X_SCREW):.1f}" y1="{sy1(-21.2):.1f}" x2="{sx1(X_VERT_LEFT):.1f}" y2="{sy1(-21.2):.1f}" stroke="#0f766e" stroke-width="1.5" marker-start="url(#arrG)" marker-end="url(#arrG)"/>
  <text x="{sx1(-4.3):.1f}" y="{sy1(-23.2):.1f}" text-anchor="middle" font-size="12" font-weight="700" fill="#0f766e">10.30 mm clear</text>
  <text x="{sx1(-4.3):.1f}" y="{sy1(-25.2):.1f}" text-anchor="middle" font-size="11" fill="#475569">(#2 bit clearance)</text>

  <!-- Bend radius callout -->
  <line x1="{sx1(CX):.1f}" y1="{sy1(CY):.1f}" x2="{sx1(mx45):.1f}" y2="{sy1(my45):.1f}" stroke="#2563eb" stroke-width="1.5" marker-end="url(#arr)"/>
  <text x="{sx1(24.0):.1f}" y="{sy1(-19.5):.1f}" font-size="13" font-weight="700" fill="#2563eb">R = 22.0 mm</text>
  <text x="{sx1(24.0):.1f}" y="{sy1(-21.7):.1f}" font-size="11" fill="#475569">(Cat5e centerline)</text>
  <text x="{sx1(24.0):.1f}" y="{sy1(-23.6):.1f}" font-size="11" fill="#475569">Groove: 5.60 mm</text>
  <text x="{sx1(24.0):.1f}" y="{sy1(-25.4):.1f}" font-size="11" fill="#b45309">Snap pinch: 5.00 mm</text>

  <!-- Screw note -->
  <text x="{sx1(X_SCREW):.1f}" y="{sy1(-31.8):.1f}" text-anchor="middle" font-size="12" font-weight="700" fill="#0f172a">#6 × 1" Drywall Screw</text>
  <text x="{sx1(X_SCREW):.1f}" y="{sy1(-33.8):.1f}" text-anchor="middle" font-size="11" fill="#475569">Bites 1/2" (12.7 mm) into plywood</text>
  <text x="{sx1(X_SCREW):.1f}" y="{sy1(-35.6):.1f}" text-anchor="middle" font-size="11" fill="#059669">Leaves 1/4" wood above tip</text>

  <!-- Divider -->
  <line x1="805" y1="120" x2="805" y2="670" stroke="#e2e8f0" stroke-width="1.5"/>

  <!-- ==================== PANEL 2: END / CROSS-SECTION VIEW (X x Z) ==================== -->
  <text x="840" y="128" font-size="16" font-weight="700" fill="#0f172a">2. END / CROSS-SECTION VIEW (X × Z — LOOKING UP +Y)</text>

  <!-- Build plate datum -->
  <line x1="{sx2(-21):.1f}" y1="{sy2(0):.1f}" x2="{sx2(28):.1f}" y2="{sy2(0):.1f}" stroke="#0f172a" stroke-width="2.2"/>
  <text x="{sx2(27.5):.1f}" y="{sy2(-1.6):.1f}" text-anchor="end" font-size="12" font-weight="700" fill="#334155">Build Plate Datum (Z = 0.00 mm, Supports OFF)</text>

  <!-- Rear screw eye profile (Z=0..13, 2.5mm top fillets, 0.6mm Z=0 chamfer) -->
  <path d="M {sx2(EYE_X0 + 0.6):.1f},{sy2(0):.1f} L {sx2(EYE_X1 - 0.6):.1f},{sy2(0):.1f} L {sx2(EYE_X1):.1f},{sy2(0.6):.1f} L {sx2(EYE_X1):.1f},{sy2(EYE_Z_TOP - 2.5):.1f} A {2.5 * s2:.1f},{2.5 * s2:.1f} 0 0 0 {sx2(EYE_X1 - 2.5):.1f},{sy2(EYE_Z_TOP):.1f} L {sx2(EYE_X0 + 2.5):.1f},{sy2(EYE_Z_TOP):.1f} A {2.5 * s2:.1f},{2.5 * s2:.1f} 0 0 0 {sx2(EYE_X0):.1f},{sy2(EYE_Z_TOP - 2.5):.1f} L {sx2(EYE_X0):.1f},{sy2(0.6):.1f} Z" fill="#bfdbfe" stroke="#1e3a8a" stroke-width="2.2"/>

  <!-- Main vertical exit channel profile (X=0.8..11.2, Z=0..9.2, open groove X=3.2..8.8 Z=3.0..9.2) -->
  <path d="M {sx2(X_VERT_LEFT + 0.6):.1f},{sy2(0):.1f} L {sx2(X_VERT_RIGHT - 0.6):.1f},{sy2(0):.1f} L {sx2(X_VERT_RIGHT):.1f},{sy2(0.6):.1f} L {sx2(X_VERT_RIGHT):.1f},{sy2(BODY_Z_TOP):.1f} L {sx2(CX - R_IN_CH):.1f},{sy2(BODY_Z_TOP):.1f} L {sx2(CX - R_IN_CH):.1f},{sy2(BACK_FLOOR_T):.1f} L {sx2(CX - R_OUT_CH):.1f},{sy2(BACK_FLOOR_T):.1f} L {sx2(CX - R_OUT_CH):.1f},{sy2(BODY_Z_TOP):.1f} L {sx2(X_VERT_LEFT):.1f},{sy2(BODY_Z_TOP):.1f} L {sx2(X_VERT_LEFT):.1f},{sy2(0.6):.1f} Z" fill="#dbeafe" stroke="#1e3a8a" stroke-width="2.2"/>

  <!-- Blue Cat5e cross-section seated inside channel -->
  <circle cx="{sx2(CX - R_CENTER):.1f}" cy="{sy2(BACK_FLOOR_T + 2.7):.1f}" r="{2.7 * s2:.1f}" fill="#3b82f6" fill-opacity="0.35" stroke="#1d4ed8" stroke-width="2"/>
  <text x="{sx2(CX - R_CENTER):.1f}" y="{sy2(BACK_FLOOR_T + 2.3):.1f}" text-anchor="middle" font-size="11" font-weight="700" fill="#1e3a8a">Cat5e</text>

  <!-- Snap nub silhouettes -->
  <rect x="{sx2(CX - R_OUT_CH):.1f}" y="{sy2(NUB_Z2):.1f}" width="{NUB_PROUD * s2:.1f}" height="{(NUB_Z2 - NUB_Z1) * s2:.1f}" fill="#f59e0b"/>
  <rect x="{sx2(CX - R_IN_CH - NUB_PROUD):.1f}" y="{sy2(NUB_Z2):.1f}" width="{NUB_PROUD * s2:.1f}" height="{(NUB_Z2 - NUB_Z1) * s2:.1f}" fill="#f59e0b"/>

  <!-- Bugle-head countersink truncated teardrop (Ø8.60 mm) + shank bore (Ø4.00 mm) -->
  <polygon points="{td_pts(X_SCREW, Z_SCREW, CS_R, CS_FLAT_CAP_Z)}" fill="#e2e8f0" stroke="#0f172a" stroke-width="1.8"/>
  <polygon points="{td_pts(X_SCREW, Z_SCREW, SHANK_R, None)}" fill="#ffffff" stroke="#0f766e" stroke-width="1.8"/>

  <!-- Dimension lines: Panel 2 -->
  <!-- Screw eye Z = 13.00 mm -->
  <line x1="{sx2(-19.5):.1f}" y1="{sy2(0):.1f}" x2="{sx2(-19.5):.1f}" y2="{sy2(EYE_Z_TOP):.1f}" stroke="#0369a1" stroke-width="1.5" marker-start="url(#arr)" marker-end="url(#arr)"/>
  <text x="{sx2(-20.4):.1f}" y="{sy2(6.5):.1f}" text-anchor="end" font-size="13" font-weight="700" fill="#0369a1">13.00 mm</text>

  <!-- Screw eye width 13.00 mm -->
  <line x1="{sx2(EYE_X0):.1f}" y1="{sy2(16.2):.1f}" x2="{sx2(EYE_X1):.1f}" y2="{sy2(16.2):.1f}" stroke="#0369a1" stroke-width="1.5" marker-start="url(#arr)" marker-end="url(#arr)"/>
  <text x="{sx2(X_SCREW):.1f}" y="{sy2(17.1):.1f}" text-anchor="middle" font-size="13" font-weight="700" fill="#0369a1">13.00 mm</text>

  <!-- Body Z = 9.20 mm -->
  <line x1="{sx2(14.5):.1f}" y1="{sy2(0):.1f}" x2="{sx2(14.5):.1f}" y2="{sy2(BODY_Z_TOP):.1f}" stroke="#0369a1" stroke-width="1.5" marker-start="url(#arr)" marker-end="url(#arr)"/>
  <text x="{sx2(15.3):.1f}" y="{sy2(4.6):.1f}" font-size="13" font-weight="700" fill="#0369a1">9.20 mm</text>
  <text x="{sx2(15.3):.1f}" y="{sy2(2.7):.1f}" font-size="11" fill="#475569">3.00 mm floor</text>
  <text x="{sx2(15.3):.1f}" y="{sy2(1.0):.1f}" font-size="11" fill="#475569">6.20 mm groove</text>

  <!-- Groove width 5.60 mm -->
  <line x1="{sx2(CX - R_OUT_CH):.1f}" y1="{sy2(11.6):.1f}" x2="{sx2(CX - R_IN_CH):.1f}" y2="{sy2(11.6):.1f}" stroke="#0369a1" stroke-width="1.5" marker-start="url(#arr)" marker-end="url(#arr)"/>
  <text x="{sx2(CX - R_CENTER):.1f}" y="{sy2(12.5):.1f}" text-anchor="middle" font-size="12" font-weight="700" fill="#0369a1">5.60 mm</text>

  <!-- Teardrop bore annotations (cleanly staggered left/right, zero overlap) -->
  <text x="{sx2(X_SCREW - 1.0):.1f}" y="{sy2(-4.4):.1f}" text-anchor="middle" font-size="12" font-weight="700" fill="#0f766e">Ø4.00 mm Teardrop Bore</text>
  <text x="{sx2(X_SCREW - 1.0):.1f}" y="{sy2(-6.3):.1f}" text-anchor="middle" font-size="11" fill="#334155">Ø8.60 mm 45° Countersink</text>
  <text x="{sx2(X_SCREW - 1.0):.1f}" y="{sy2(-8.1):.1f}" text-anchor="middle" font-size="11" fill="#475569">(1.60 mm solid cap at peak)</text>

  <!-- Chamfer note -->
  <text x="{sx2(12.0):.1f}" y="{sy2(-4.4):.1f}" text-anchor="middle" font-size="12" font-weight="700" fill="#334155">0.60 mm × 45° Z=0 Chamfer</text>
  <text x="{sx2(12.0):.1f}" y="{sy2(-6.3):.1f}" text-anchor="middle" font-size="11" fill="#475569">Debossed: {REV_LABEL} on Z=0 face</text>

  <!-- Bottom Title / Spec Banner -->
  <rect x="40" y="692" width="1360" height="108" rx="8" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1.5"/>
  <text x="64" y="724" font-size="14" font-weight="700" fill="#0f172a">PRINT &amp; INSTALL SUMMARY (FLASH STUDIO — ZERO SUPPORTS)</text>
  <text x="64" y="750" font-size="13" fill="#334155">• Preset: <tspan font-weight="700">PETG - Anti-Stringing</tspan> (Filament) + <tspan font-weight="700">PETG - Strength 0.20mm</tspan> (Process) — Supports: OFF, Brim: OFF</text>
  <text x="64" y="772" font-size="13" fill="#334155">• Orientation: Rests flat on Z=0 back wall (749 mm² bed adhesion) — drop straight into Flash Studio, print 4× for 4 mic drops.</text>
  <text x="980" y="724" font-size="14" font-weight="700" fill="#0f172a">FILE / REVISION</text>
  <text x="980" y="750" font-size="13" font-family="Consolas,monospace" fill="#0369a1">armory_cat5_ceiling_mount_v1_0_1.step</text>
  <text x="980" y="772" font-size="13" fill="#475569">Fastener: #6 × 1" Bugle-Head Drywall Screw</text>
</svg>
"""
    svg_path.write_text(svg, encoding="utf-8")
    print(f"[Gate 5] Saved Vector SVG Blueprint -> {svg_path}")
    if preview_png_path is not None:
        preview_png_path.parent.mkdir(parents=True, exist_ok=True)
        cairosvg.svg2png(url=str(svg_path), write_to=str(preview_png_path), output_width=1440)
        print(f"[Gate 5] Saved SVG preview PNG -> {preview_png_path}")


# ---------------------------------------------------------------------------
# Gate 5 Visual 3: Light-Mode Installed Ceiling Context & Exploded 3D Render
# ---------------------------------------------------------------------------
def _build_cat5_cable_solid() -> Part:
    """Smooth Ø5.40 mm Cat5e cable centered inside the R=22.00 mm channel."""
    z_c = BACK_FLOOR_T + 2.75
    r_cab = 2.70
    with BuildPart() as bp_cab:
        with BuildLine() as path:
            Line((X_RIGHT + 18.0, CY + R_CENTER, z_c), (CX, CY + R_CENTER, z_c))
            RadiusArc((CX, CY + R_CENTER, z_c), (CX - R_CENTER, CY, z_c), radius=-R_CENTER, short_sagitta=True)
            Line((CX - R_CENTER, CY, z_c), (CX - R_CENTER, Y_BOTTOM - 22.0, z_c))
        # Circular profile perpendicular to start tangent (-X)
        with BuildSketch(Plane(origin=(X_RIGHT + 18.0, CY + R_CENTER, z_c), z_dir=(-1, 0, 0))):
            from build123d import Circle
            Circle(r_cab)
        from build123d import sweep
        sweep(path=path.line)
    return bp_cab.part


def _build_drywall_screw_solid() -> Part:
    """Realistic #6 x 1" (25.40 mm) bugle-head drywall screw seated flush at Y = -12.70."""
    # Head at Y = -12.70 (Ø8.20 mm), bugle flare to Y = -10.40 (Ø3.60 mm), shank to Y = +10.00, tip to Y = +12.70
    head = Location((X_SCREW, -11.55, Z_SCREW), (-90.0, 0.0, 0.0)) * Cone(
        bottom_radius=4.10, top_radius=1.75, height=2.30, align=(Align.CENTER, Align.CENTER, Align.CENTER)
    )
    shank = Location((X_SCREW, -0.45, Z_SCREW), (-90.0, 0.0, 0.0)) * Cylinder(
        radius=1.75, height=19.90, align=(Align.CENTER, Align.CENTER, Align.CENTER)
    )
    tip = Location((X_SCREW, 11.10, Z_SCREW), (-90.0, 0.0, 0.0)) * Cone(
        bottom_radius=1.75, top_radius=0.08, height=3.20, align=(Align.CENTER, Align.CENTER, Align.CENTER)
    )
    return head + shank + tip


def render_context_png(step_path: Path, out_png: Path) -> None:
    out_png.parent.mkdir(parents=True, exist_ok=True)
    mount = import_step(str(step_path))
    cable = _build_cat5_cable_solid()
    screw = _build_drywall_screw_solid()
    plywood = Location((12.0, 9.525, 6.5), (0.0, 0.0, 0.0)) * Box(78.0, 19.05, 34.0)

    m_mount, e_mount = b3d_to_pv_mesh(mount, tol=0.02)
    m_cable, e_cable = b3d_to_pv_mesh(cable, tol=0.04)
    m_screw, e_screw = b3d_to_pv_mesh(screw, tol=0.03)
    m_ply, e_ply = b3d_to_pv_mesh(plywood, tol=0.08)

    m_cab_exp, e_cab_exp = b3d_to_pv_mesh(cable.translate((16.0, 0.0, 18.0)), tol=0.04)
    m_scr_exp, e_scr_exp = b3d_to_pv_mesh(screw.translate((0.0, -24.0, 0.0)), tol=0.03)

    pv.OFF_SCREEN = True
    plotter = pv.Plotter(shape=(1, 2), off_screen=True, window_size=[2400, 1150])

    # Panel 1: Installed Ceiling Context
    plotter.subplot(0, 0)
    plotter.background_color = "#ffffff"
    plotter.enable_parallel_projection()
    plotter.add_mesh(m_ply, color="#d6b482", opacity=0.32, smooth_shading=True)
    plotter.add_mesh(e_ply, color="#92400e", line_width=1.0, opacity=0.55)
    plotter.add_mesh(m_mount, color="#4672a8", smooth_shading=True, specular=0.28, specular_power=22)
    plotter.add_mesh(e_mount, color="#1a202c", line_width=1.4)
    plotter.add_mesh(m_cable, color="#2563eb", smooth_shading=True, specular=0.35, specular_power=28)
    plotter.add_mesh(e_cable, color="#1e3a8a", line_width=0.9)
    plotter.add_mesh(m_screw, color="#475569", smooth_shading=True, specular=0.55, specular_power=45)
    plotter.add_mesh(e_screw, color="#0f172a", line_width=1.0)
    plotter.view_vector([0.85, -0.75, 0.90], viewup=[0, 1, 0])
    plotter.add_text(
        "1. Installed on 3/4\" Ceiling Plywood\n"
        "[#6 × 1\" Screw Bites 1/2\" (12.7 mm) Into Wood • 1/4\" Wood Above Tip]",
        font_size=12, color="#1a202c", font="arial",
    )

    # Panel 2: Exploded Snap-In & Fastener Path
    plotter.subplot(0, 1)
    plotter.background_color = "#ffffff"
    plotter.enable_parallel_projection()
    plotter.add_mesh(m_ply, color="#d6b482", opacity=0.20, smooth_shading=True)
    plotter.add_mesh(e_ply, color="#92400e", line_width=0.8, opacity=0.40)
    plotter.add_mesh(m_mount, color="#4672a8", smooth_shading=True, specular=0.28, specular_power=22)
    plotter.add_mesh(e_mount, color="#1a202c", line_width=1.4)
    plotter.add_mesh(m_cab_exp, color="#2563eb", smooth_shading=True, specular=0.35, specular_power=28)
    plotter.add_mesh(e_cab_exp, color="#1e3a8a", line_width=0.9)
    plotter.add_mesh(m_scr_exp, color="#475569", smooth_shading=True, specular=0.55, specular_power=45)
    plotter.add_mesh(e_scr_exp, color="#0f172a", line_width=1.0)
    # Dashed alignment lines showing screw axis & snap direction
    screw_axis = pv.Line((X_SCREW, -37.0, Z_SCREW), (X_SCREW, 12.7, Z_SCREW))
    plotter.add_mesh(screw_axis, color="#0f766e", line_width=2.0)
    plotter.view_vector([0.85, -0.75, 0.90], viewup=[0, 1, 0])
    plotter.add_text(
        "2. Exploded Assembly — Snap-In & Screw Drop-In Path\n"
        "[Cable Clips Sideways Into 5.6 mm Groove • Screw Drives Straight Up]",
        font_size=12, color="#1a202c", font="arial",
    )

    plotter.screenshot(str(out_png))
    plotter.close()
    print(f"[Gate 5] Saved Light-Mode Installed Context PNG -> {out_png}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-render", action="store_true")
    parser.add_argument("--render-only", action="store_true")
    args = parser.parse_args()

    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    if not args.render_only:
        part = build_mount()
        export_step(part, str(STEP_OUT))
        print(f"Exported STEP -> {STEP_OUT}")

    verify_exported_step(STEP_OUT)

    if not args.no_render:
        build_vector_blueprint_svg(SVG_OUT, SVG_PREVIEW_PNG)
        render_single_part_verification(
            str(STEP_OUT),
            str(BREP_PNG_OUT),
            title="Armory Cat5e 90° Ceiling Mount v1.0.1",
        )
        render_context_png(STEP_OUT, CONTEXT_PNG_OUT)


if __name__ == "__main__":
    main()
