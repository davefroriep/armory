"""
Armory Cat5e 90-deg Ceiling Bend Mount (Rev v1.0) -- Single-Screw Drywall Mount (PETG)
======================================================================================
Installed & Print Orientation (mm), flat on build plate at Z = 0.00 (Supports: OFF):
  - Plywood ceiling datum : Y = 0.00 mm (plywood at Y > 0, gym floor at Y < 0)
  - Build plate back wall : Z = 0.00 mm (100% flat back wall)
  - Main radius triangle  : X = -3.00 .. +34.00, Y = -34.00 .. 0.00, Z = 0.00 .. 9.20
  - 1/2" drywall screw eye: X = -16.00 .. -3.00, Y = -12.70 .. 0.00, Z = 0.00 .. 13.00
    (#6 x 1" bugle-head drywall screw seats flush at Y = -12.70, biting 12.70 mm / 1/2" into plywood)

Output:
  - STEP (models/): armory_cat5_ceiling_mount_v1_0.step (ONLY individual Z=0 STEP in models/)
  - Gate 5 Proof PNG (artifact dir): armory_cat5_ceiling_mount_v1_0_3d.png
"""

from __future__ import annotations

import argparse
import math
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("PYVISTA_OFF_SCREEN", "true")

import numpy as np
import pyvista as pv
from build123d import (
    Axis,
    Box,
    Face,
    Location,
    Part,
    Plane,
    ShapeList,
    Solid,
    Vector,
    Wire,
    export_step,
    extrude,
    import_step,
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
from render_brep_3d import b3d_to_pv_mesh  # noqa: E402

# ---------------------------------------------------------------------------
# Master Parametric Dimensions (mm)
# ---------------------------------------------------------------------------
# 90-degree Cat5e bend (exceeds TIA-568 4x OD min bend radius for Ø5.2-5.5 mm Cat5e)
CX = 28.00
CY = -27.00
R_CENTER = 22.00
W_CH = 5.60
R_IN_CH = R_CENTER - W_CH / 2.0      # 19.20 mm
R_OUT_CH = R_CENTER + W_CH / 2.0     # 24.80 mm

WALL_INNER = 2.40
R_IN_WALL = R_IN_CH - WALL_INNER     # 16.80 mm (meets Y=-10.20, X=+11.20)
X_RIGHT = 34.00                      # 6.00 mm horizontal lead-in
Y_BOTTOM = -34.00                    # 7.00 mm vertical plumb exit
X_VERT_LEFT = 0.80                   # 2.40 mm left wall beside X=3.20 outer channel edge
X_VERT_RIGHT = 11.20                 # 2.40 mm right wall beside X=8.80 inner channel edge
X_BODY_LEFT = -3.00                  # Meets rear screw eye block

BACK_FLOOR_T = 3.00                  # Z = 0.00 .. 3.00 mm solid backing
CH_DEPTH = 6.20                      # Z = 3.00 .. 9.20 mm open Cat5e channel
BODY_Z_TOP = BACK_FLOOR_T + CH_DEPTH # 9.20 mm

# Snap retention nubs (3 opposing pairs, 45-deg top/bottom chamfers -> 0 severe overhangs)
NUB_PROUD = 0.30                     # 5.60 -> 5.00 mm momentary snap pinch for Ø5.2-5.5 mm jacket
NUB_SPAN = 2.60                      # Length along cable axis
NUB_Z0 = 7.10                        # Ramp in Z=7.10..7.40
NUB_Z1 = 7.40                        # Flat proud Z=7.40..8.80
NUB_Z2 = 8.80                        # Ramp out Z=8.80..9.10
NUB_Z3 = 9.10

# Rear 1/2" (12.70 mm) tall drywall screw eye
EYE_X0 = -16.00
EYE_X1 = -3.00                       # 13.00 mm wide
EYE_Y_HEIGHT = 12.70                 # 0.500" tall -> #6 x 1" screw bites exactly 1/2" into plywood
EYE_Z_TOP = 13.00                    # Flat on Z=0, 2.50 mm fillets on top Z=13 corners
EYE_TOP_FILLET = 2.50

X_SCREW = -9.50                      # 10.30 mm radial clearance to X=+0.80 vertical cable wall
Z_SCREW = 6.50                       # Centered vertically in screw eye
SHANK_R = 2.00                       # Ø4.00 mm clearance bore for #6 drywall screw
CS_R = 4.30                          # Ø8.60 mm countersink mouth for Ø8.0-8.3 mm bugle head
CS_DEPTH = CS_R - SHANK_R            # 2.30 mm exact 45-deg flare (Y = -10.40 .. -12.70)
CS_FLAT_CAP_Z = 11.40                # 1.60 mm solid top wall above truncated 45-deg teardrop peak (short <=3.0 mm bridge)

CHAMFER_Z0 = 0.60                    # Anti-elephant-foot 45-deg relief at Z = 0.00
ARC_SEGS = 40                        # Smooth faceted arc sampling -> watertight STEP import

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MODELS_DIR = PROJECT_ROOT / "models"
STEP_OUT = MODELS_DIR / "armory_cat5_ceiling_mount_v1_0.step"
DEFAULT_PROOF_PNG = Path(
    r"C:\Users\davef\.gemini\antigravity\brain\2efde03f-b256-405a-b002-cdc9586b11dc\armory_cat5_ceiling_mount_v1_0_3d.png"
)
DEFAULT_ALT_PROOF_PNG = Path(
    r"C:\Users\davef\.gemini\antigravity\brain\2efde03f-b256-405a-b002-cdc9586b11dc\armory_cat5_ceiling_mount_v1_0_alt_3d.png"
)


def _arc_pts(cx: float, cy: float, r: float, deg_start: float, deg_end: float, n: int) -> list[tuple[float, float]]:
    pts = []
    for i in range(n + 1):
        a = math.radians(deg_start + (deg_end - deg_start) * (i / n))
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def _make_xy_prism(pts: list[tuple[float, float]], z0: float, z1: float) -> Part:
    wire = Wire.make_polygon([(x, y, z0) for (x, y) in pts], close=True)
    face = Face(wire)
    return extrude(face, amount=z1 - z0)


def _teardrop_xz_pts(cx: float, cz: float, r: float, cap_z_abs: float | None = None, n_arc: int = 36) -> list[tuple[float, float]]:
    """
    Create a 45-deg support-free teardrop contour in (X, Z) with apex pointing +Z.
    If cap_z_abs is provided and lower than the full 45-deg apex, truncates cleanly to a short
    horizontal bridge so thin top walls stay >= 1.6 mm thick while remaining fully support-free.
    """
    # Bottom arc goes from +45 deg around through -90 deg (bottom) to +135 deg
    pts = []
    deg_start = 45.0
    deg_end = -225.0
    for i in range(n_arc + 1):
        a = math.radians(deg_start + (deg_end - deg_start) * (i / n_arc))
        pts.append((cx + r * math.cos(a), cz + r * math.sin(a)))

    full_apex_z = cz + r * math.sqrt(2.0)
    if cap_z_abs is not None and cap_z_abs < full_apex_z - 0.05:
        dz = cap_z_abs - full_apex_z  # negative
        # Along 45-deg lines meeting at (cx, full_apex_z), x offset from cx = |dz|
        half_flat = abs(dz)
        pts.append((cx - half_flat, cap_z_abs))
        pts.append((cx + half_flat, cap_z_abs))
    else:
        pts.append((cx, full_apex_z))
    return pts


def _build_main_body() -> Part:
    # Closed radius-triangle outline (counter-clockwise in XY)
    inner_arc = _arc_pts(CX, CY, R_IN_WALL, 180.0, 90.0, ARC_SEGS)
    outline = [
        (X_RIGHT, 0.00),
        (X_BODY_LEFT, 0.00),
        (X_BODY_LEFT, -EYE_Y_HEIGHT),
        (X_VERT_LEFT, -EYE_Y_HEIGHT - (X_VERT_LEFT - X_BODY_LEFT)),  # exact 45-deg gusset to (+0.80, -16.50)
        (X_VERT_LEFT, Y_BOTTOM),
        (X_VERT_RIGHT, Y_BOTTOM),
        *inner_arc,
        (X_RIGHT, CY + R_IN_WALL),  # (34.00, -10.20)
    ]
    body = _make_xy_prism(outline, 0.00, BODY_Z_TOP)

    # Open side-loading 90-deg Cat5e channel (Z = BACK_FLOOR_T .. BODY_Z_TOP + 1.0)
    outer_arc = _arc_pts(CX, CY, R_OUT_CH, 90.0, 180.0, ARC_SEGS)
    ch_in_arc = _arc_pts(CX, CY, R_IN_CH, 180.0, 90.0, ARC_SEGS)
    channel_pts = [
        (X_RIGHT + 1.0, CY + R_OUT_CH),  # (35.00, -2.20)
        (CX, CY + R_OUT_CH),             # (28.00, -2.20)
        *outer_arc[1:],                  # around to (3.20, -27.00)
        (CX - R_OUT_CH, Y_BOTTOM - 1.0), # (3.20, -35.00)
        (CX - R_IN_CH, Y_BOTTOM - 1.0),  # (8.80, -35.00)
        *ch_in_arc,                      # around to (28.00, -7.80)
        (X_RIGHT + 1.0, CY + R_IN_CH),   # (35.00, -7.80)
    ]
    channel_cut = _make_xy_prism(channel_pts, BACK_FLOOR_T, BODY_Z_TOP + 1.0)
    body = body - channel_cut

    # Gentle lead-in flare at horizontal entry (X=34) & vertical exit (Y=-34) -> zero sharp jacket snag
    body = body.chamfer(0.55, 0.55, body.edges().filter_by(Axis.Z).filter_by(
        lambda e: (abs(e.center().X - X_RIGHT) < 0.05 and (CY + R_IN_CH - 0.1) < e.center().Y < (CY + R_OUT_CH + 0.1))
        or (abs(e.center().Y - Y_BOTTOM) < 0.05 and (CX - R_OUT_CH - 0.1) < e.center().X < (CX - R_IN_CH + 0.1))
    ))
    return body


def _make_snap_nub_at_line(
    p_center: tuple[float, float],
    tangent: tuple[float, float],
    inward_normal: tuple[float, float],
) -> Part:
    """
    Build a 45-deg ramped retention nub attached flush to a channel wall, protruding
    NUB_PROUD into the channel over Z=NUB_Z1..NUB_Z2 with 45-deg top/bottom chamfers.
    """
    tx, ty = tangent
    nx, ny = inward_normal
    half_s = NUB_SPAN / 2.0
    # Slight 0.25 mm embed back into channel wall so boolean union is always manifold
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

    # 3 stacked lofted segments: 45-deg bottom ramp, flat land, 45-deg top ramp
    w0 = _wire_z(_rect(-half_s, half_s, 0.01), NUB_Z0)
    w1 = _wire_z(_rect(-half_s, half_s, NUB_PROUD), NUB_Z1)
    w2 = _wire_z(_rect(-half_s, half_s, NUB_PROUD), NUB_Z2)
    w3 = _wire_z(_rect(-half_s, half_s, 0.01), NUB_Z3)
    return Solid.make_loft([w0, w1], ruled=True) + Solid.make_loft([w1, w2], ruled=True) + Solid.make_loft([w2, w3], ruled=True)


def _build_snap_nubs() -> list[Part]:
    nubs: list[Part] = []
    # 1. Horizontal entry (X = 31.0, Y = -2.20 and -7.80)
    nubs.append(_make_snap_nub_at_line((31.00, CY + R_OUT_CH), (1.0, 0.0), (0.0, -1.0)))
    nubs.append(_make_snap_nub_at_line((31.00, CY + R_IN_CH), (1.0, 0.0), (0.0, 1.0)))

    # 2. 45-deg bend midpoint (angle = 135 deg)
    a = math.radians(135.0)
    ux, uy = math.cos(a), math.sin(a)     # radial outward from (CX, CY)
    tx, ty = -math.sin(a), math.cos(a)    # tangent
    nubs.append(_make_snap_nub_at_line((CX + R_OUT_CH * ux, CY + R_OUT_CH * uy), (tx, ty), (-ux, -uy)))
    nubs.append(_make_snap_nub_at_line((CX + R_IN_CH * ux, CY + R_IN_CH * uy), (tx, ty), (ux, uy)))

    # 3. Vertical exit (Y = -30.50, X = 3.20 and 8.80)
    nubs.append(_make_snap_nub_at_line((CX - R_OUT_CH, -30.50), (0.0, -1.0), (1.0, 0.0)))
    nubs.append(_make_snap_nub_at_line((CX - R_IN_CH, -30.50), (0.0, -1.0), (-1.0, 0.0)))
    return nubs


def _build_screw_eye() -> Part:
    # Flat-bottomed X-Z profile with 2.50 mm fillet on top-left corner (Z = 13.00)
    r = EYE_TOP_FILLET
    top_left = _arc_pts(EYE_X0 + r, EYE_Z_TOP - r, r, 90.0, 180.0, 16)
    xz_pts = [
        (EYE_X0, 0.00),
        (EYE_X1 + 0.20, 0.00),
        (EYE_X1 + 0.20, EYE_Z_TOP),
        *top_left,
    ]
    w_ply = Wire.make_polygon([(x, 0.00, z) for (x, z) in xz_pts], close=True)
    w_bot = Wire.make_polygon([(x, -EYE_Y_HEIGHT, z) for (x, z) in xz_pts], close=True)
    eye = Solid.make_loft([w_ply, w_bot], ruled=True)
    # Soften the upper inner lip where eye rises above body roof (Z = 9.20..13.00)
    top_inner_edges = eye.edges().filter_by(Axis.Y).filter_by(
        lambda e: e.center().X > EYE_X1 - 0.1 and e.center().Z > EYE_Z_TOP - 0.1
    )
    if len(top_inner_edges) > 0:
        eye = eye.fillet(EYE_TOP_FILLET, top_inner_edges)
    return eye


def _build_screw_bore_cutter() -> Part:
    # Horizontal support-free teardrop bore + 45-deg bugle-head countersink along Y
    y_ply = 1.00
    y_cs_start = -(EYE_Y_HEIGHT - CS_DEPTH)   # -10.40 mm
    y_mouth = -EYE_Y_HEIGHT                   # -12.70 mm
    y_out = -EYE_Y_HEIGHT - 1.00              # -13.70 mm

    shank_pts = _teardrop_xz_pts(X_SCREW, Z_SCREW, SHANK_R, cap_z_abs=None, n_arc=32)
    cs_pts = _teardrop_xz_pts(X_SCREW, Z_SCREW, CS_R, cap_z_abs=CS_FLAT_CAP_Z, n_arc=32)

    # Match vertex counts cleanly between shank & countersink for ruled loft
    if len(cs_pts) == len(shank_pts) + 1:
        shank_pts.append(shank_pts[-1])

    def _w(pts: list[tuple[float, float]], y: float) -> Wire:
        return Wire.make_polygon([(x, y, z) for (x, z) in pts], close=True)

    w_ply = _w(shank_pts, y_ply)
    w_cs0 = _w(shank_pts, y_cs_start)
    w_cs1 = _w(cs_pts, y_mouth)
    w_out = _w(cs_pts, y_out)
    return (
        Solid.make_loft([w_ply, w_cs0], ruled=True)
        + Solid.make_loft([w_cs0, w_cs1], ruled=True)
        + Solid.make_loft([w_cs1, w_out], ruled=True)
    )


def build_mount() -> Part:
    body = _build_main_body()
    eye = _build_screw_eye()
    part = body + eye

    # Union 6 snap retention nubs
    for nub in _build_snap_nubs():
        part = part + nub

    # Cut support-free teardrop screw bore + 45-deg bugle countersink
    part = part - _build_screw_bore_cutter()

    # Anti-elephant-foot chamfer around outer Z = 0.00 perimeter (DRC 29)
    z0_edges = part.edges().filter_by(lambda e: abs(e.bounding_box().min.Z) < 0.02 and abs(e.bounding_box().max.Z) < 0.02)
    try:
        part = part.chamfer(CHAMFER_Z0, CHAMFER_Z0, z0_edges)
    except Exception:
        # Chamfer only long straight outer edges if tiny faceted segments complain
        long_z0 = ShapeList([e for e in z0_edges if e.length > 0.8])
        if len(long_z0) > 0:
            part = part.chamfer(CHAMFER_Z0, CHAMFER_Z0, long_z0)

    # Ensure strictly seated at Z = 0.000
    part = part.moved(Location((0.0, 0.0, -part.bounding_box().min.Z)))
    return part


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

    # Point-containment checks
    def is_in(x: float, y: float, z: float) -> bool:
        return solid.is_inside(Vector(x, y, z))

    # 1. Screw bore must be open air along full Y = -12.5 .. -0.5
    for y in (-12.5, -11.0, -8.0, -4.0, -0.5):
        assert not is_in(X_SCREW, y, Z_SCREW), f"Screw bore blocked at Y={y}"

    # 2. Screw eye height must be exact 12.70 mm (0 .. -12.70)
    for y in (-0.3, -6.0, -12.4):
        assert is_in(-14.2, y, 6.5), f"Screw eye missing material at Y={y}"
    assert not is_in(-14.2, -13.0, 6.5), "Screw eye extends past Y=-12.70!"

    # 3. Cable channel open air at Z=6.0 along 90-deg centerline, backed by solid PETG at Z=1.5
    a45 = math.radians(135.0)
    ch_pts = [
        (31.0, CY + R_CENTER, 6.0),
        (CX + R_CENTER * math.cos(a45), CY + R_CENTER * math.sin(a45), 6.0),
        (CX - R_CENTER, -31.0, 6.0),
    ]
    for (cx, cy, cz) in ch_pts:
        assert not is_in(cx, cy, cz), f"Cable channel blocked at ({cx:.2f}, {cy:.2f}, {cz:.2f})"
        assert is_in(cx, cy, 1.5), f"Cable channel back floor missing at ({cx:.2f}, {cy:.2f}, 1.5)"

    # 4. DRC 29 overhang / FDM printability check
    check_fdm_printability_and_overhangs(loaded, part_name="armory_cat5_ceiling_mount_v1_0")
    print("  [PASS] DRC 29 overhang & bed adhesion check")

    # 5. models/ purity check (STEP files only)
    bad = [p.name for p in MODELS_DIR.iterdir() if p.is_file() and p.suffix.lower() != ".step"]
    assert not bad, f"Non-STEP files found in models/: {bad}"
    print(f"  [PASS] Gate 4 complete. models/ STEP count = {len(list(MODELS_DIR.glob('*.step')))}")


def render_proof_png(step_path: Path, png_path: Path, alt_png_path: Path | None = None) -> None:
    png_path.parent.mkdir(parents=True, exist_ok=True)
    loaded = import_step(str(step_path))
    solid = loaded.solids()[0]
    _res = b3d_to_pv_mesh(solid)
    mesh = _res[0] if isinstance(_res, tuple) else _res

    def _render_sheet(out_path: Path, views: list[tuple], show_ceil_cols: tuple[int, ...]) -> None:
        plotter = pv.Plotter(shape=(1, 3), window_size=(1800, 620), off_screen=True)
        plotter.set_background("#0f172a")
        for col, (title, cam_pos, focal, up) in enumerate(views):
            plotter.subplot(0, col)
            plotter.add_text(title, font_size=11, color="#e2e8f0", position="upper_edge")
            plotter.add_mesh(
                mesh,
                color="#38bdf8",
                smooth_shading=False,
                show_edges=True,
                edge_color="#0f172a",
                line_width=0.6,
                specular=0.25,
            )
            if col in show_ceil_cols:
                ceil_plane = pv.Plane(center=(9, 0.05, 6.5), direction=(0, -1, 0), i_size=62, j_size=22)
                plotter.add_mesh(ceil_plane, color="#94a3b8", opacity=0.18)
            plotter.camera_position = [cam_pos, focal, up]
            plotter.reset_camera_clipping_range()
        plotter.screenshot(str(out_path))
        plotter.close()
        print(f"[Gate 5] Saved 3-panel PyVista proof PNG -> {out_path}")

    views_primary = [
        ("1. Installed Isometric (90-deg + 1/2\" Eye)", (66, -92, 66), (8, -15, 6), (0, 1, 0)),
        ("2. Side-Loading Groove & Snap Nubs", (9, -17, 118), (9, -17, 4), (0, 1, 0)),
        ("3. Screw Eye & Bugle Countersink", (-14, -46, 20), (-8, -7, 6.5), (0, 0, 1)),
    ]
    _render_sheet(png_path, views_primary, show_ceil_cols=(0, 1))

    if alt_png_path is not None:
        alt_png_path.parent.mkdir(parents=True, exist_ok=True)
        views_alt = [
            ("1. Build-Plate Face (Z=0 Flat + Chamfer)", (9, -17, -112), (9, -17, 0), (0, 1, 0)),
            ("2. Ceiling Plywood Mating Face (Y=0)", (9, 98, 6.5), (9, 0, 6.5), (0, 0, 1)),
            ("3. Vertical Exit & Driver Clearance (-Y)", (6, -96, 12), (6, -15, 6.5), (0, 0, 1)),
        ]
        _render_sheet(alt_png_path, views_alt, show_ceil_cols=(2,))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-render", action="store_true")
    parser.add_argument("--render-only", action="store_true")
    parser.add_argument("--png", default=str(DEFAULT_PROOF_PNG))
    parser.add_argument("--alt-png", default=str(DEFAULT_ALT_PROOF_PNG))
    args = parser.parse_args()

    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    if not args.render_only:
        part = build_mount()
        export_step(part, str(STEP_OUT))
        print(f"Exported STEP -> {STEP_OUT}")

    verify_exported_step(STEP_OUT)
    if not args.no_render:
        render_proof_png(STEP_OUT, Path(args.png), Path(args.alt_png))


if __name__ == "__main__":
    main()
