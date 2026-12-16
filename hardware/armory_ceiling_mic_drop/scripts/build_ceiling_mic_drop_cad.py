"""
Armory Ceiling Mic Drop (Rev v2.0) -- 3-Part Cylindrical Pendant Drop (PETG)
===========================================================================
Unified Mated Coordinates (mm), upright pendant along +Z:
  - Z_mated = -3.20 .. +5.60 : P3 Bottom Acoustic Bezel & Mic Cup (armory_mic_drop_v2_bezel.step)
  - Z_mated = +1.85 .. +16.20: P1 Internal Wiring Core & Strain Bridge (armory_mic_drop_v2_core.step)
  - Z_mated = +12.55 .. +25.00: P2 Conical Zip-Tie Top Cap (armory_mic_drop_v2_cone.step)

Exported printables (models/) are pre-oriented flat at Z_print = 0.00 (Supports OFF):
  - P1 Core  : Z_print = Z_mated -  1.85 (0.00 .. 14.35 mm, flat base on plate)
  - P2 Cone  : Z_print = Z_mated - 12.55 (0.00 .. 12.45 mm, base-down)
  - P3 Bezel : Z_print = Z_mated +  3.20 (0.00 ..  8.80 mm, acoustic-face-down)
"""

from __future__ import annotations

import argparse
import html
import math
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("PYVISTA_OFF_SCREEN", "true")

import cairosvg
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
from matplotlib.patches import Polygon as MplPoly
import numpy as np
import pyvista as pv
import trimesh
from build123d import (
    Align,
    Axis,
    Box,
    Cone,
    Cylinder,
    GeomType,
    Location,
    Mode,
    Part,
    Plane,
    export_step,
    export_stl,
    section,
)

# ---------------------------------------------------------------------------
# Watchdog imports
# ---------------------------------------------------------------------------
WATCHDOG_SCRIPTS = Path(r"C:\Users\davef\.gemini\config\skills\maker-qa-watchdog\scripts")
if str(WATCHDOG_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(WATCHDOG_SCRIPTS))

from verify_cad_kernel import (  # noqa: E402
    check_fdm_printability_and_overhangs,
    verify_spec_markdown_drc22,
)
from render_brep_3d import b3d_to_pv_mesh  # noqa: E402

# ---------------------------------------------------------------------------
# Master Parametric Geometry & Tolerances (mm)
# ---------------------------------------------------------------------------
BODY_OD = 26.00
BODY_R = BODY_OD / 2.0  # 13.00

# P3 Bezel & Mic Cup (Z_mated = -3.20 .. +5.60)
P3_Z_BOT = -3.20
P3_Z_SEAT = 0.00
P3_Z_CUP_TOP = 1.65       # INMP441 Ø14.50 mm PCB cup sits inside P3 (0.20 mm clear below P1 base)
P3_Z_TOP = 5.60
P3_PORT_BOT_R = 5.70      # Ø11.40 mm bottom entry opening
P3_PORT_THROAT_R = 3.00   # Ø6.00 mm straight throat into INMP441 gold ring
P3_BEVEL_TOP_Z = -0.50    # exact 45.0 deg bevel: dr=2.70 over dz=2.70
P3_ELEPHANT_CHAMFER = 0.80

# P1 Core (Z_mated = +1.85 .. +16.20, flat bottom at Z=1.85)
P1_Z_BOT = 1.85
P1_Z_WAIST_BOT = 5.65     # 0.05 mm axial seam gap above P3_Z_TOP
P1_Z_WAIST_TOP = 7.20     # 44.1 deg waist flare from R=11.50 -> 13.00
P1_Z_BELT_TOP = 12.50
P1_Z_TOP = 16.20

P1_LOW_SPIGOT_R = 11.50
P3_SKIRT_IN_R = 11.60     # 0.10 mm radial slip clearance (P3 wall = 1.40 mm)

P1_UP_SPIGOT_R = 10.80
P2_SKIRT_IN_R = 10.90     # 0.10 mm radial slip clearance
P1_CHAMBER_LOW_R = 9.40
P1_CHAMBER_HIGH_R = 9.55  # 1.25 mm thick upper snap tongue walls

# P2 Cone (Z_mated = +12.55 .. +25.00)
P2_Z_BOT = 12.55          # 0.05 mm axial seam gap above P1_Z_BELT_TOP
P2_Z_CONE_START = 15.30   # solid 13.00 mm collar guarantees >= 1.55 mm groove backing
P2_Z_TOP = 25.00
P2_TIP_OUT_R = 4.65       # Ø9.30 mm top tip OD
P2_TIP_IN_R = 3.10        # Ø6.20 mm Cat5e exit bore (zip tie ~Ø9.8 mm locks inside)
P2_THROAT_BOT_Z = 16.20
P2_THROAT_TOP_Z = 24.00   # 44.3 deg inner cone (dr=7.80 over dz=7.80 -> 45.0 deg)

# INMP441 Breakout Pocket & Pins [VERIFY WITH CALIPERS BEFORE PRINTING]
INMP_POCKET_R = 7.25      # Ø14.50 mm cup inside P3 (+0.25 mm radial slip around Ø14.00 PCB)
MEMS_CAVITY_BOT_R = 3.40  # accommodates 4.72 x 3.76 x 1.00 mm MEMS can at Z = 1.85
MEMS_CAVITY_TOP_R = 1.65  # 42.6 deg tapered dome roof to Z = 3.85 mm
MEMS_CAVITY_TOP_Z = 3.85
P1_FLOOR_TOP_Z = 4.05     # 2.20 mm solid pin-through floor (Z = 1.85 .. 4.05)

INMP_PIN_X = 5.08         # 10.16 mm row pitch [VERIFY WITH CALIPERS]
INMP_PIN_Y = 2.54         # 2.54 mm pin pitch
PIN_BORE_R = 0.675        # Ø1.35 mm through bore
PIN_FUNNEL_R = 1.025      # Ø2.05 mm top solder funnel (leaves 0.49 mm web between pins)
PIN_FUNNEL_Z = 3.30       # taper Z = 3.30 .. 4.05 (dz=0.75, dr=0.35 -> 25 deg)

PIN_MAP = [
    ("SCK", +INMP_PIN_X, -INMP_PIN_Y, "P1 (Org/W)"),
    ("WS",  +INMP_PIN_X,  0.00,       "P3 (Grn/W)"),
    ("L/R", +INMP_PIN_X, +INMP_PIN_Y, "P8 (Brn)"),
    ("SD",  -INMP_PIN_X, -INMP_PIN_Y, "P4 (Blu) via 47R"),
    ("VDD", -INMP_PIN_X,  0.00,       "P7 (Brn/W)"),
    ("GND", -INMP_PIN_X, +INMP_PIN_Y, "P2+P5+P6 Splice"),
]

# Snap Geometry (DRC 10 compliant)
SNAP_W = 7.60             # tongue width X in [-3.80, +3.80]
SNAP_SLOT_W = 0.80        # relief slot width
SNAP_RECESS_W = 8.10      # mating groove width X in [-4.05, +4.05]
SNAP_BARB_H = 0.55        # radial protrusion

# Lower snaps (P3 -> P1, inward barb on P3 into P1 lower spigot)
LOW_SNAP_Z_SLOT_BOT = 1.85
LOW_SNAP_CREST_Z0 = 3.15
LOW_SNAP_CREST_Z1 = 3.70
LOW_SNAP_RAMP_DZ = 0.60   # 42.5 deg ramps (|Nz| = 0.675 < 0.75)

# Upper snaps (P1 -> P2, outward barb on P1 into P2 internal skirt)
UP_SNAP_Z_SLOT_BOT = 12.10
UP_SNAP_CREST_Z0 = 13.95
UP_SNAP_CREST_Z1 = 14.55
UP_SNAP_RAMP_DZ = 0.60    # 42.5 deg ramps (|Nz| = 0.675 < 0.75)

# Wiring Troughs inside P1 (Z = 4.05 .. 7.05)
TROUGH_FLOOR_Z = 4.05
TROUGH_TOP_Z = 7.05
TROUGH_X0 = -5.60
TROUGH_X1 = +2.60
TROUGH_Y_IN = 4.00
TROUGH_Y_OUT = 6.80


# ---------------------------------------------------------------------------
# Geometric Helpers (CSG-safe pure Build123d Shape booleans)
# ---------------------------------------------------------------------------
def _cyl_z(radius: float, z0: float, z1: float) -> Part:
    h = z1 - z0
    return Location((0.0, 0.0, 0.5 * (z0 + z1))) * Cylinder(radius=radius, height=h)


def _cone_z(r0: float, r1: float, z0: float, z1: float) -> Part:
    h = z1 - z0
    return Location((0.0, 0.0, 0.5 * (z0 + z1))) * Cone(
        bottom_radius=r0, top_radius=r1, height=h
    )


def _box_xyz(x0: float, x1: float, y0: float, y1: float, z0: float, z1: float) -> Part:
    return Location((0.5 * (x0 + x1), 0.5 * (y0 + y1), 0.5 * (z0 + z1))) * Box(
        x1 - x0, y1 - y0, z1 - z0
    )


def _snap_ridge_y(
    x_half: float,
    y_sign: int,
    r_base: float,
    dr: float,
    z_crest0: float,
    z_crest1: float,
    dz_ramp: float,
    extend_dir: int,
) -> Part:
    """
    Build a cylindrical arc ridge/groove prism along +/-Y.
    dr > 0 protrudes outward (+r from r_base); dr < 0 protrudes inward.
    extend_dir: +1 adds radial body inward toward cylinder center (positive barb),
                -1 ensures full clearance away from center (negative groove cutter).
    Actually simpler: build an annular frustum stack & intersect with X/Y sector box!
    """
    r_crest = r_base + dr
    z_bot = z_crest0 - dz_ramp
    z_top = z_crest1 + dz_ramp

    if dr > 0:
        # Outward barb anchored inside r_base (overlap by 0.60 mm so union is solid)
        r_anchor = r_base - 0.60
        outer = (
            _cone_z(r_base, r_crest, z_bot, z_crest0)
            + _cyl_z(r_crest, z_crest0, z_crest1)
            + _cone_z(r_crest, r_base, z_crest1, z_top)
        )
        ring = outer - _cyl_z(r_anchor, z_bot - 0.05, z_top + 0.05)
    else:
        # Inward barb anchored outside r_base (overlap by 0.60 mm)
        r_anchor = r_base + 0.60
        inner_cut = (
            _cone_z(r_base, r_crest, z_bot, z_crest0)
            + _cyl_z(r_crest, z_crest0, z_crest1)
            + _cone_z(r_crest, r_base, z_crest1, z_top)
        )
        ring = _cyl_z(r_anchor, z_bot, z_top) - (
            _cone_z(r_base, r_crest, z_bot, z_crest0)
            + _cyl_z(r_crest, z_crest0, z_crest1)
            + _cone_z(r_crest, r_base, z_crest1, z_top)
        )

    y0, y1 = (0.0, 20.0) if y_sign > 0 else (-20.0, 0.0)
    sector = _box_xyz(-x_half, +x_half, y0, y1, z_bot - 0.05, z_top + 0.05)
    return ring & sector


# ---------------------------------------------------------------------------
# Build All 3 Parts in Unified Mated Coordinates
# ---------------------------------------------------------------------------
def build_parts_mated() -> tuple[Part, Part, Part]:
    # --- P3: Bottom Acoustic Bezel & Lower Snap Ring (-3.20 .. +4.50) ---
    p3_body = (
        _cone_z(BODY_R - P3_ELEPHANT_CHAMFER, BODY_R, P3_Z_BOT, P3_Z_BOT + P3_ELEPHANT_CHAMFER)
        + _cyl_z(BODY_R, P3_Z_BOT + P3_ELEPHANT_CHAMFER, P3_Z_TOP - 0.25)
        + _cone_z(BODY_R, BODY_R - 0.25, P3_Z_TOP - 0.25, P3_Z_TOP)
    )

    # 45 deg acoustic bevel + straight throat + INMP441 cup (0..1.65) + upper skirt bore
    p3_inner = (
        _cone_z(P3_PORT_BOT_R, P3_PORT_THROAT_R, P3_Z_BOT - 0.05, P3_BEVEL_TOP_Z)
        + _cyl_z(P3_PORT_THROAT_R, P3_BEVEL_TOP_Z, P3_Z_SEAT + 0.02)
        + _cyl_z(INMP_POCKET_R, P3_Z_SEAT, P3_Z_CUP_TOP)
        + _cyl_z(P3_SKIRT_IN_R, P3_Z_CUP_TOP, P3_Z_TOP + 0.05)
    )
    p3 = p3_body - p3_inner

    # Hand-solder fillet clearance troughs on P3 clamping shelf (Z = -1.10 .. 0.00)
    for x_sign in (-1, 1):
        cx0 = 4.10 if x_sign > 0 else -6.20
        cx1 = 6.20 if x_sign > 0 else -4.10
        p3 = p3 - _box_xyz(cx0, cx1, -3.80, +3.80, -1.10, P3_Z_SEAT + 0.02)

    # Relief slots + inward barbs on P3 (+/-Y)
    for y_sign in (-1, 1):
        y0, y1 = (9.50, 14.00) if y_sign > 0 else (-14.00, -9.50)
        for sx0, sx1 in (
            (-SNAP_W / 2.0 - SNAP_SLOT_W, -SNAP_W / 2.0),
            (SNAP_W / 2.0, SNAP_W / 2.0 + SNAP_SLOT_W),
        ):
            p3 = p3 - _box_xyz(sx0, sx1, y0, y1, LOW_SNAP_Z_SLOT_BOT, P3_Z_TOP + 0.10)
        p3 = p3 + _snap_ridge_y(
            x_half=SNAP_W / 2.0,
            y_sign=y_sign,
            r_base=P3_SKIRT_IN_R,
            dr=-SNAP_BARB_H,
            z_crest0=LOW_SNAP_CREST_Z0,
            z_crest1=LOW_SNAP_CREST_Z1,
            dz_ramp=LOW_SNAP_RAMP_DZ,
            extend_dir=1,
        )

    # --- P1: Internal Wiring Core & Strain Bridge (0.00 .. +15.00) ---
    p1_outer = (
        _cyl_z(P1_LOW_SPIGOT_R, P1_Z_BOT, P1_Z_WAIST_BOT)
        + _cone_z(P1_LOW_SPIGOT_R, BODY_R, P1_Z_WAIST_BOT, P1_Z_WAIST_TOP)
        + _cyl_z(BODY_R, P1_Z_WAIST_TOP, P1_Z_BELT_TOP)
        + _cyl_z(P1_UP_SPIGOT_R, P1_Z_BELT_TOP, P1_Z_TOP)
    )

    # MEMS tapered dome (Z=1.85..3.85) + upper wiring chamber (no stepped circular overhang!)
    p1_cavities = (
        _cone_z(MEMS_CAVITY_BOT_R, MEMS_CAVITY_TOP_R, P1_Z_BOT - 0.05, MEMS_CAVITY_TOP_Z)
        + _cyl_z(P1_CHAMBER_LOW_R, P1_FLOOR_TOP_Z, UP_SNAP_Z_SLOT_BOT - 0.30)
        + _cone_z(
            P1_CHAMBER_LOW_R,
            P1_CHAMBER_HIGH_R,
            UP_SNAP_Z_SLOT_BOT - 0.30,
            UP_SNAP_Z_SLOT_BOT,
        )
        + _cyl_z(P1_CHAMBER_HIGH_R, UP_SNAP_Z_SLOT_BOT, P1_Z_TOP + 0.05)
    )

    # 6 Tapered Pin Bores + Upper Solder Funnels (DRC 19)
    for _name, px, py, _net in PIN_MAP:
        bore = _cyl_z(PIN_BORE_R, P1_Z_BOT - 0.05, PIN_FUNNEL_Z) + _cone_z(
            PIN_BORE_R, PIN_FUNNEL_R, PIN_FUNNEL_Z, P1_FLOOR_TOP_Z + 0.05
        )
        p1_cavities = p1_cavities + Location((px, py, 0.0)) * bore

    p1 = p1_outer - p1_cavities

    # Add Raised Rib Walls Forming Left-Anchored 47R (-Y) & GND (+Y) Cradles
    # Ribs only occupy the X/Y perimeter walls around the open trough channels
    for y_sign in (-1, 1):
        # Inner wall separating trough from VDD/WS center aisle (Z = 4.20 .. 7.20)
        wy0 = (TROUGH_Y_IN - 1.15) if y_sign > 0 else -(TROUGH_Y_IN)
        wy1 = TROUGH_Y_IN if y_sign > 0 else -(TROUGH_Y_IN - 1.15)
        # Leave open slot near SD/GND at X = -5.60..-4.30 so wire drops cleanly to pin!
        p1 = p1 + _box_xyz(-3.80, TROUGH_X1 + 1.10, wy0, wy1, TROUGH_FLOOR_Z - 0.10, TROUGH_TOP_Z)
        # Right-end divider rib at X = TROUGH_X1 .. TROUGH_X1+1.10 separating from SCK/L/R
        ey0 = (TROUGH_Y_IN - 1.15) if y_sign > 0 else -TROUGH_Y_OUT
        ey1 = TROUGH_Y_OUT if y_sign > 0 else -(TROUGH_Y_IN - 1.15)
        p1 = p1 + _box_xyz(TROUGH_X1, TROUGH_X1 + 1.10, ey0, ey1, TROUGH_FLOOR_Z - 0.10, TROUGH_TOP_Z)
    # Trim any rib overhang outside cylindrical chamber cleanly
    p1 = p1 & (
        _cyl_z(BODY_R + 0.50, P1_Z_BOT - 0.05, P1_Z_TOP + 0.05)
    )

    # Lower snap recess grooves (on P1 lower spigot for P3 barbs) & upper snap tabs (on P1 upper spigot)
    for y_sign in (-1, 1):
        # Negative inward groove on P1 lower spigot (matching P3 R_in=11.05 -> groove bottom R=10.95)
        p1 = p1 - _snap_ridge_y(
            x_half=SNAP_RECESS_W / 2.0,
            y_sign=y_sign,
            r_base=P1_LOW_SPIGOT_R + 0.05,
            dr=-(SNAP_BARB_H + 0.10),
            z_crest0=LOW_SNAP_CREST_Z0 - 0.05,
            z_crest1=LOW_SNAP_CREST_Z1 + 0.05,
            dz_ramp=LOW_SNAP_RAMP_DZ,
            extend_dir=-1,
        )

        # Upper snap relief slots (Z = 11.00 .. 15.00) + outward barbs on P1 upper spigot
        y0, y1 = (8.50, 12.00) if y_sign > 0 else (-12.00, -8.50)
        for sx0, sx1 in (
            (-SNAP_W / 2.0 - SNAP_SLOT_W, -SNAP_W / 2.0),
            (SNAP_W / 2.0, SNAP_W / 2.0 + SNAP_SLOT_W),
        ):
            p1 = p1 - _box_xyz(sx0, sx1, y0, y1, UP_SNAP_Z_SLOT_BOT, P1_Z_TOP + 0.10)

        p1 = p1 + _snap_ridge_y(
            x_half=SNAP_W / 2.0,
            y_sign=y_sign,
            r_base=P1_UP_SPIGOT_R,
            dr=+SNAP_BARB_H,
            z_crest0=UP_SNAP_CREST_Z0,
            z_crest1=UP_SNAP_CREST_Z1,
            dz_ramp=UP_SNAP_RAMP_DZ,
            extend_dir=1,
        )

    # --- P2: Smooth Conical Zip-Tie Top Cap (+11.45 .. +24.00) ---
    p2_outer = (
        _cone_z(BODY_R - 0.80, BODY_R, P2_Z_BOT, P2_Z_BOT + 0.80)
        + _cyl_z(BODY_R, P2_Z_BOT + 0.80, P2_Z_CONE_START)
        + _cone_z(BODY_R, P2_TIP_OUT_R, P2_Z_CONE_START, P2_Z_TOP)
    )
    p2_inner = (
        _cyl_z(P2_SKIRT_IN_R, P2_Z_BOT - 0.05, P2_THROAT_BOT_Z)
        + _cone_z(P2_SKIRT_IN_R, P2_TIP_IN_R, P2_THROAT_BOT_Z, P2_THROAT_TOP_Z)
        + _cyl_z(P2_TIP_IN_R, P2_THROAT_TOP_Z, P2_Z_TOP - 0.35)
        + _cone_z(P2_TIP_IN_R, P2_TIP_IN_R + 0.40, P2_Z_TOP - 0.35, P2_Z_TOP + 0.05)
    )
    p2 = p2_outer - p2_inner

    # Internal snap grooves inside P2 skirt (matching P1 outward barbs R=11.35 -> groove R=11.45)
    for y_sign in (-1, 1):
        # Cut outward into P2 skirt wall from R=10.90 to R=11.45
        p2 = p2 - _snap_ridge_y(
            x_half=SNAP_RECESS_W / 2.0,
            y_sign=y_sign,
            r_base=P2_SKIRT_IN_R - 0.05,
            dr=+(SNAP_BARB_H + 0.05),
            z_crest0=UP_SNAP_CREST_Z0 - 0.05,
            z_crest1=UP_SNAP_CREST_Z1 + 0.05,
            dz_ramp=UP_SNAP_RAMP_DZ,
            extend_dir=-1,
        )

    return p1, p2, p3


def orient_for_print(p1: Part, p2: Part, p3: Part) -> tuple[Part, Part, Part]:
    """Shift each component individually so its flat base rests on Z = 0.00 (Supports OFF)."""
    p1_print = p1.translate((0.0, 0.0, -p1.bounding_box().min.Z))
    p2_print = p2.translate((0.0, 0.0, -p2.bounding_box().min.Z))
    p3_print = p3.translate((0.0, 0.0, -p3.bounding_box().min.Z))
    return p1_print, p2_print, p3_print


# ---------------------------------------------------------------------------
# Gate 4 Automated BRep + Trimesh + Probe Verification
# ---------------------------------------------------------------------------
def _probe_solid_cleared(part: Part, probe: Part, label: str) -> None:
    inter = part & probe
    vol = float(inter.volume) if inter is not None else 0.0
    if vol > 1e-3:
        raise AssertionError(f"Probe '{label}' intersected solid! vol={vol:.4f} mm^3")


def verify_v2_brep(
    p1: Part,
    p2: Part,
    p3: Part,
    p1_print: Part,
    p2_print: Part,
    p3_print: Part,
    spec_md_path: Path,
) -> None:
    print("\n=== GATE 4: BRep Kernel, Overhang, Snap & Netlist Verification ===")

    # 1. Spec Sheet DRC 22 check
    verify_spec_markdown_drc22(str(spec_md_path), has_electronics=True)

    # 2. Printable Z=0 + DRC 29 overhang checks via watchdog helper
    for name, part in [("P1_Core", p1_print), ("P2_Cone", p2_print), ("P3_Bezel", p3_print)]:
        bb = part.bounding_box()
        assert abs(bb.min.Z) < 1e-4, f"{name} min.Z={bb.min.Z:.4f} != 0"
        check_fdm_printability_and_overhangs(part, name, allow_bridged_ports=True)
        print(f"  [PASS] {name}: Z_print={bb.min.Z:.3f}..{bb.max.Z:.3f} mm, OD={bb.max.X - bb.min.X:.2f} mm")

    # 3. Trimesh watertightness on temp STLs (never leave STLs in models/)
    with tempfile.TemporaryDirectory() as tmpdir:
        for name, part in [("P1_Core", p1_print), ("P2_Cone", p2_print), ("P3_Bezel", p3_print)]:
            tmp_stl = Path(tmpdir) / f"{name}.stl"
            export_stl(part, str(tmp_stl))
            mesh = trimesh.load(str(tmp_stl), force="mesh")
            assert mesh.is_watertight, f"{name} mesh is NOT watertight!"
            print(f"  [PASS] {name} STL watertight: vol={mesh.volume:.1f} mm^3")

    # 4. Pairwise Mated Interference (0.000000 mm^3)
    for label, a, b in [("P1∩P2", p1, p2), ("P1∩P3", p1, p3), ("P2∩P3", p2, p3)]:
        ov = a & b
        vol = float(ov.volume) if ov is not None else 0.0
        assert vol < 0.05, f"Mated interference {label}: {vol:.4f} mm^3"
        print(f"  [PASS] Mated interference {label}: {vol:.6f} mm^3")

    # 5. DRC 10 Snap Probes on all 4 snap tabs + reliefs + mating interference
    low_interf = (P1_LOW_SPIGOT_R) - (P3_SKIRT_IN_R - SNAP_BARB_H)
    up_interf = (P1_UP_SPIGOT_R + SNAP_BARB_H) - P2_SKIRT_IN_R
    assert low_interf >= 0.40, f"Lower snap interference {low_interf:.2f} < 0.40 mm"
    assert up_interf >= 0.40, f"Upper snap interference {up_interf:.2f} < 0.40 mm"
    assert (BODY_R - (P2_SKIRT_IN_R + SNAP_BARB_H)) >= 1.15, "P2 groove backing < 1.15 mm"
    print(f"  [PASS] DRC 10 Snaps: lower interf={low_interf:.2f} mm, upper interf={up_interf:.2f} mm")

    for y_sign in (-1, 1):
        # Probe P3 relief slots & P1 upper relief slots open
        y_mid_low = y_sign * 12.2
        y_mid_up = y_sign * 10.2
        for sx in (-4.20, +4.20):
            _probe_solid_cleared(
                p3,
                Location((sx, y_mid_low, 3.70)) * Box(0.50, 1.50, 3.20),
                f"P3 slot X={sx}, Y={y_mid_low}",
            )
            _probe_solid_cleared(
                p1,
                Location((sx, y_mid_up, 14.10)) * Box(0.50, 1.50, 3.20),
                f"P1 slot X={sx}, Y={y_mid_up}",
            )

    # 6. Open Pin Bores, Acoustic Port, Solder Fillet Troughs & Cone Cable Throat
    for name, px, py, _net in PIN_MAP:
        _probe_solid_cleared(
            p1,
            Location((px, py, 2.95)) * Cylinder(radius=0.52, height=2.00),
            f"Pin bore {name}",
        )
    _probe_solid_cleared(
        p3,
        Location((0.0, 0.0, -1.60)) * Cylinder(radius=2.85, height=3.10),
        "P3 45-deg acoustic port",
    )
    _probe_solid_cleared(
        p2,
        Location((0.0, 0.0, 19.00)) * Cylinder(radius=2.90, height=11.80),
        "P2 Cat5e zip-tie cone bore",
    )
    for x_sign in (-1, 1):
        _probe_solid_cleared(
            p3,
            Location((x_sign * 5.08, 0.0, -0.45)) * Box(1.80, 6.80, 0.80),
            f"P3 solder trough X={x_sign * 5.08}",
        )

    # Dummy physical component collision probes (INMP441 PCB + 47R resistor + routed wires)
    dummy_inmp = _cyl_z(7.00, 0.05, 1.65)
    for lbl, part in [("P1", p1), ("P2", p2), ("P3", p3)]:
        _probe_solid_cleared(part, dummy_inmp, f"INMP441 vs {lbl}")

    dummy_47r = Location((-1.20, -5.40, 5.50)) * Location((0, 0, 0), (0, 90, 0)) * Cylinder(
        radius=1.25, height=6.50
    )
    _probe_solid_cleared(p1, dummy_47r, "47R resistor cradle vs P1")

    for name, px, py, _net in PIN_MAP:
        wire_drop = Location((px, py, 5.80)) * Cylinder(radius=0.475, height=3.00)
        _probe_solid_cleared(p1, wire_drop, f"Wire drop {name} vs P1")

    print("  [PASS] All open bores, solder troughs, INMP441 pocket & 47R cradle probes cleared!")


# ---------------------------------------------------------------------------
# Gate 5 Visual Generation (Artifact Directory ONLY)
# ---------------------------------------------------------------------------
def _plot_section_faces(ax, part: Part, plane: Plane, proj: str, color: str, label: str) -> None:
    sec = section(part, section_by=plane)
    if not sec:
        return
    ax_a, ax_b = ("Y", "Z") if proj == "YZ" else (("X", "Z") if proj == "XZ" else ("X", "Y"))
    faces = sec.faces() if hasattr(sec, "faces") else []
    first = True
    for face in faces:
        try:
            verts, tris = face.tessellate(tolerance=0.04)
        except Exception:
            continue
        if not verts or not tris:
            continue
        xs = [getattr(v, ax_a) for v in verts]
        ys = [getattr(v, ax_b) for v in verts]
        for tri in tris:
            pts = [(xs[tri[0]], ys[tri[0]]), (xs[tri[1]], ys[tri[1]]), (xs[tri[2]], ys[tri[2]])]
            ax.add_patch(
                MplPoly(
                    pts,
                    closed=True,
                    facecolor=color,
                    edgecolor="none",
                    alpha=0.72,
                    label=label if first else None,
                    zorder=2,
                )
            )
            first = False

    segs = []
    for edge in sec.edges():
        if edge.geom_type == GeomType.LINE:
            pts = [edge.start_point(), edge.end_point()]
        else:
            pts = edge.positions(np.linspace(0.0, 1.0, 24))
        for i in range(len(pts) - 1):
            p0, p1 = pts[i], pts[i + 1]
            segs.append([(getattr(p0, ax_a), getattr(p0, ax_b)), (getattr(p1, ax_a), getattr(p1, ax_b))])
    if segs:
        ax.add_collection(LineCollection(segs, colors="#0f172a", linewidths=1.1, zorder=4))


def render_internal_mechanics(p1: Part, p2: Part, p3: Part, out_png: Path) -> None:
    fig, axes = plt.subplots(1, 3, figsize=(15.5, 5.4), dpi=220)
    fig.patch.set_facecolor("#ffffff")

    configs = [
        (axes[0], Plane.YZ, "YZ", "Sagittal Cut X = 0.0 mm (Snaps, 45° Bevel & Cone)", "Y (mm)", "Z (mm)", (-15, 15), (-5, 25.5)),
        (axes[1], Plane.XZ, "XZ", "Coronal Cut Y = 0.0 mm (Pin Bores & Solder Troughs)", "X (mm)", "Z (mm)", (-15, 15), (-5, 25.5)),
        (axes[2], Plane(origin=(0, 0, 5.40), z_dir=(0, 0, 1)), "XY", "Horizontal Cut Z = 5.40 mm (47Ω & GND Troughs)", "X (mm)", "Y (mm)", (-15, 15), (-15, 15)),
    ]

    for ax, pl, proj, title, xl, yl, xlim, ylim in configs:
        ax.set_facecolor("#f8fafc")
        ax.grid(True, color="#e2e8f0", linewidth=0.6)
        ax.set_aspect("equal")
        _plot_section_faces(ax, p3, pl, proj, "#fb923c", "P3 Bezel")
        _plot_section_faces(ax, p1, pl, proj, "#38bdf8", "P1 Core")
        _plot_section_faces(ax, p2, pl, proj, "#34d399", "P2 Cone")
        if proj in ("YZ", "XZ"):
            # Overlay INMP441 outline (Ø14.0 x 1.60 mm at Z=0.05..1.65)
            ax.add_patch(
                MplPoly(
                    [(-7.0, 0.05), (7.0, 0.05), (7.0, 1.65), (-7.0, 1.65)],
                    closed=True,
                    facecolor="#1e293b",
                    edgecolor="#fbbf24",
                    linewidth=1.1,
                    alpha=0.85,
                    label="INMP441 PCB",
                )
            )
        ax.set_xlim(xlim[0] - 1.0, xlim[1] + 2.5 if proj in ("YZ", "XZ") else xlim[1] + 1.5)
        ax.set_ylim(*ylim)
        ax.set_title(title, fontsize=10, fontweight="bold", color="#0f172a")
        ax.set_xlabel(xl, fontsize=9)
        ax.set_ylabel(yl, fontsize=9)
        ax.legend(loc="upper right", fontsize=7.5, framealpha=0.95)

    fig.suptitle(
        "Armory Ceiling Mic Drop v2.0 — True OpenCASCADE BRep Internal Cross-Sections",
        fontsize=12.5,
        fontweight="bold",
        color="#0f172a",
    )
    plt.tight_layout()
    fig.savefig(out_png, dpi=220)
    plt.close(fig)


def render_verification_3d(p1: Part, p2: Part, p3: Part, out_png: Path) -> None:
    p1_expl = p1.translate((0.0, 0.0, 0.0))
    p2_expl = p2.translate((0.0, 0.0, 15.0))
    p3_expl = p3.translate((0.0, 0.0, -14.0))

    pl = pv.Plotter(shape=(2, 2), off_screen=True, window_size=(1600, 1200))
    pl.set_background("#f8fafc")

    def _add(part: Part, color: str, opacity: float = 1.0):
        mesh, edges = b3d_to_pv_mesh(part, tol=0.02)
        pl.add_mesh(mesh, color=color, opacity=opacity, smooth_shading=False, specular=0.18)
        pl.add_mesh(edges, color="#0f172a", line_width=1.2)

    # Panel 1: Assembled Pendant Iso
    pl.subplot(0, 0)
    _add(p1, "#38bdf8")
    _add(p2, "#34d399")
    _add(p3, "#fb923c")
    pl.add_text("1. Assembled Ø26.0x28.2 mm Pendant", font_size=11, color="#0f172a")
    pl.view_isometric()

    # Panel 2: Bottom Acoustic 45-deg Bezel View
    pl.subplot(0, 1)
    _add(p1, "#38bdf8")
    _add(p3, "#fb923c")
    pl.add_text("2. Bottom 45° Acoustic Bezel (Looking Up)", font_size=11, color="#0f172a")
    pl.camera_position = [(26, -24, -36), (0, 0, 2), (0, 0, -1)]

    # Panel 3: Exploded 3-Part Assembly
    pl.subplot(1, 0)
    _add(p2_expl, "#34d399")
    _add(p1_expl, "#38bdf8")
    _add(p3_expl, "#fb923c")
    pl.add_text("3. Exploded: P2 Cone / P1 Core / P3 Bezel", font_size=11, color="#0f172a")
    pl.view_isometric()

    # Panel 4: Top-Down P1 Internal Floor & Troughs
    pl.subplot(1, 1)
    _add(p1, "#38bdf8")
    pl.add_text("4. P1 Wiring Floor: 47Ω & GND Cradles", font_size=11, color="#0f172a")
    pl.camera_position = [(0.1, -6.0, 34.0), (0, 0, 5.0), (0, 1, 0)]

    pl.screenshot(str(out_png))
    pl.close()


def render_wiring_blueprint(out_svg: Path, out_png: Path) -> None:
    esc = html.escape
    # Two-panel SVG: Left = Top-Down P1 Core Wiring Plan, Right = X=0 Axial Cutaway
    svg_lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1400 780" width="1400" height="780" style="background:#0b1120;font-family:Segoe UI,Arial,sans-serif;">',
        '<rect x="16" y="16" width="1368" height="748" rx="14" fill="#0f172a" stroke="#334155" stroke-width="2"/>',
        '<text x="42" y="54" fill="#f8fafc" font-size="22" font-weight="700">ARMORY CEILING MIC DROP v2.0 — T568B CAT5e &amp; 3-PART PENDANT BLUEPRINT</text>',
        '<text x="42" y="78" fill="#94a3b8" font-size="13">3-Part PETG Cylindrical Pendant (Ø26.0 × 28.2 mm) | Bottom INMP441 Cup + 45° Bezel Ring + Conical Zip-Tie Top</text>',
        # Left Panel Frame
        '<rect x="36" y="98" width="650" height="638" rx="10" fill="#111827" stroke="#1e293b" stroke-width="1.5"/>',
        '<text x="58" y="126" fill="#38bdf8" font-size="15" font-weight="700">PANEL A: TOP-DOWN P1 CORE WIRING PLAN (Looking at Z = +4.05 mm)</text>',
        # Center of Left Panel = (360, 410), Scale = 20 px/mm
    ]

    lx, ly, ls = 360.0, 410.0, 20.0
    # Outer cylinder + chamber circles
    svg_lines += [
        f'<circle cx="{lx}" cy="{ly}" r="{13.0 * ls}" fill="#1e293b" stroke="#64748b" stroke-width="2"/>',
        f'<circle cx="{lx}" cy="{ly}" r="{10.8 * ls}" fill="none" stroke="#475569" stroke-dasharray="5,4" stroke-width="1.5"/>',
        f'<circle cx="{lx}" cy="{ly}" r="{9.4 * ls}" fill="#0f172a" stroke="#38bdf8" stroke-width="2"/>',
        f'<circle cx="{lx}" cy="{ly}" r="{7.0 * ls}" fill="none" stroke="#fbbf24" stroke-dasharray="6,4" stroke-width="1.5"/>',
        f'<text x="{lx}" y="{ly - 7.0*ls - 6}" text-anchor="middle" fill="#fbbf24" font-size="11">INMP441 Ø14.0 mm Underneath</text>',
        # 47R Cradle (-Y in CAD -> bottom of circle in SVG)
        f'<rect x="{lx + (-5.6*ls)}" y="{ly - (-4.0*ls)}" width="{8.2*ls}" height="{2.8*ls}" rx="6" fill="#1e1b4b" stroke="#818cf8" stroke-width="2"/>',
        # Resistor body graphic inside cradle
        f'<rect x="{lx - 3.9*ls}" y="{ly + 4.45*ls}" width="{4.8*ls}" height="{0.95*ls}" rx="4" fill="#d97706" stroke="#fde68a" stroke-width="1.5"/>',
        f'<text x="{lx - 1.5*ls}" y="{ly + 5.10*ls}" text-anchor="middle" fill="#0f172a" font-size="10" font-weight="700">47Ω</text>',
        f'<text x="{lx - 1.5*ls}" y="{ly + 6.45*ls}" text-anchor="middle" fill="#c7d2fe" font-size="11.5" font-weight="700">47Ω Axial Resistor Cradle (-Y)</text>',
        # GND Splice Trough (+Y in CAD -> UP in SVG)
        f'<rect x="{lx + (-5.6*ls)}" y="{ly - (6.8*ls)}" width="{8.2*ls}" height="{2.8*ls}" rx="6" fill="#064e3b" stroke="#34d399" stroke-width="2"/>',
        f'<text x="{lx - 1.5*ls}" y="{ly - 5.2*ls}" text-anchor="middle" fill="#a7f3d0" font-size="12" font-weight="700">3-Wire GND Splice Trough (+Y)</text>',
        f'<text x="{lx - 1.5*ls}" y="{ly - 4.35*ls}" text-anchor="middle" fill="#6ee7b7" font-size="10.5">P2 (Org) + P5 (Blu/W) + P6 (Grn)</text>',
    ]

    wire_colors = {
        "SCK": "#fb923c",
        "WS": "#4ade80",
        "L/R": "#a16207",
        "SD": "#3b82f6",
        "VDD": "#d6d3d1",
        "GND": "#22c55e",
    }
    for name, px, py, net in PIN_MAP:
        cx = lx + px * ls
        cy = ly - py * ls
        col = wire_colors[name]
        svg_lines.append(
            f'<circle cx="{cx}" cy="{cy}" r="{1.025*ls}" fill="#1e293b" stroke="{col}" stroke-width="2.5"/>'
        )
        svg_lines.append(f'<circle cx="{cx}" cy="{cy}" r="{0.45*ls}" fill="{col}"/>')
        tx = cx + (30 if px > 0 else -30)
        anc = "start" if px > 0 else "end"
        svg_lines.append(
            f'<text x="{tx}" y="{cy - 3}" text-anchor="{anc}" fill="#f8fafc" font-size="12" font-weight="700">{esc(name)}</text>'
        )
        svg_lines.append(
            f'<text x="{tx}" y="{cy + 12}" text-anchor="{anc}" fill="{col}" font-size="10.5">{esc(net)}</text>'
        )

    # Right Panel: Axial Cross Section Diagram (X = 0)
    rx, ry, rs = 975.0, 585.0, 15.8
    svg_lines += [
        '<rect x="706" y="98" width="658" height="638" rx="10" fill="#111827" stroke="#1e293b" stroke-width="1.5"/>',
        '<text x="728" y="126" fill="#34d399" font-size="15" font-weight="700">PANEL B: AXIAL STACKUP &amp; BEVEL SECTION (Y vs Z)</text>',
        # Centerline
        f'<line x1="{rx}" y1="{ry - 27.2*rs}" x2="{rx}" y2="{ry + 5.0*rs}" stroke="#475569" stroke-dasharray="8,5" stroke-width="1.5"/>',
        # P3 Bezel + Mic Cup Left & Right outline
        f'<polygon points="{rx-12.2*rs},{ry-(-3.2)*rs} {rx-5.7*rs},{ry-(-3.2)*rs} {rx-3.0*rs},{ry-(-0.5)*rs} {rx-3.0*rs},{ry} {rx-7.25*rs},{ry} {rx-7.25*rs},{ry-1.65*rs} {rx-11.6*rs},{ry-1.65*rs} {rx-11.6*rs},{ry-5.6*rs} {rx-13.0*rs},{ry-5.6*rs} {rx-13.0*rs},{ry-(-2.4)*rs}" fill="#fb923c" fill-opacity="0.35" stroke="#fb923c" stroke-width="2"/>',
        f'<polygon points="{rx+12.2*rs},{ry-(-3.2)*rs} {rx+5.7*rs},{ry-(-3.2)*rs} {rx+3.0*rs},{ry-(-0.5)*rs} {rx+3.0*rs},{ry} {rx+7.25*rs},{ry} {rx+7.25*rs},{ry-1.65*rs} {rx+11.6*rs},{ry-1.65*rs} {rx+11.6*rs},{ry-5.6*rs} {rx+13.0*rs},{ry-5.6*rs} {rx+13.0*rs},{ry-(-2.4)*rs}" fill="#fb923c" fill-opacity="0.35" stroke="#fb923c" stroke-width="2"/>',
        # P1 Core silhouette
        f'<polygon points="{rx-11.5*rs},{ry-1.85*rs} {rx-3.4*rs},{ry-1.85*rs} {rx-1.65*rs},{ry-3.85*rs} {rx-9.4*rs},{ry-4.05*rs} {rx-9.55*rs},{ry-16.2*rs} {rx-10.8*rs},{ry-16.2*rs} {rx-10.8*rs},{ry-12.5*rs} {rx-13.0*rs},{ry-12.5*rs} {rx-13.0*rs},{ry-7.2*rs} {rx-11.5*rs},{ry-5.65*rs}" fill="#38bdf8" fill-opacity="0.32" stroke="#38bdf8" stroke-width="2"/>',
        f'<polygon points="{rx+11.5*rs},{ry-1.85*rs} {rx+3.4*rs},{ry-1.85*rs} {rx+1.65*rs},{ry-3.85*rs} {rx+9.4*rs},{ry-4.05*rs} {rx+9.55*rs},{ry-16.2*rs} {rx+10.8*rs},{ry-16.2*rs} {rx+10.8*rs},{ry-12.5*rs} {rx+13.0*rs},{ry-12.5*rs} {rx+13.0*rs},{ry-7.2*rs} {rx+11.5*rs},{ry-5.65*rs}" fill="#38bdf8" fill-opacity="0.32" stroke="#38bdf8" stroke-width="2"/>',
        # P2 Cone silhouette
        f'<polygon points="{rx-13.0*rs},{ry-13.35*rs} {rx-12.2*rs},{ry-12.55*rs} {rx-10.9*rs},{ry-12.55*rs} {rx-10.9*rs},{ry-16.2*rs} {rx-3.1*rs},{ry-24.0*rs} {rx-3.1*rs},{ry-25.0*rs} {rx-4.65*rs},{ry-25.0*rs} {rx-13.0*rs},{ry-15.3*rs}" fill="#34d399" fill-opacity="0.32" stroke="#34d399" stroke-width="2"/>',
        f'<polygon points="{rx+13.0*rs},{ry-13.35*rs} {rx+12.2*rs},{ry-12.55*rs} {rx+10.9*rs},{ry-12.55*rs} {rx+10.9*rs},{ry-16.2*rs} {rx+3.1*rs},{ry-24.0*rs} {rx+3.1*rs},{ry-25.0*rs} {rx+4.65*rs},{ry-25.0*rs} {rx+13.0*rs},{ry-15.3*rs}" fill="#34d399" fill-opacity="0.32" stroke="#34d399" stroke-width="2"/>',
        # INMP441 PCB + Cat5e Cable + Zip tie stop callouts (kept cleanly below Panel B title)
        f'<rect x="{rx-7.0*rs}" y="{ry-1.65*rs}" width="{14.0*rs}" height="{1.6*rs}" fill="#1e293b" stroke="#fbbf24" stroke-width="2"/>',
        f'<rect x="{rx-2.6*rs}" y="{ry-27.2*rs}" width="{5.2*rs}" height="{8.7*rs}" fill="#64748b" fill-opacity="0.7" stroke="#e2e8f0" stroke-width="1.5"/>',
        f'<rect x="{rx-4.6*rs}" y="{ry-21.0*rs}" width="{9.2*rs}" height="{2.4*rs}" rx="3" fill="#facc15" stroke="#ca8a04" stroke-width="1.5"/>',
        # Callout labels neatly inside frame
        f'<text x="{rx}" y="{ry-19.4*rs}" text-anchor="middle" fill="#0f172a" font-size="10.5" font-weight="700">Zip-Tie Stop</text>',
        f'<text x="{rx + 5.4*rs + 10}" y="{ry - 23.8*rs}" fill="#34d399" font-size="12" font-weight="700">P2 Cone (Ø6.20 Bore)</text>',
        f'<text x="{rx + 13.0*rs + 10}" y="{ry - 9.5*rs}" fill="#38bdf8" font-size="12" font-weight="700">P1 Core</text>',
        f'<text x="{rx + 13.0*rs + 10}" y="{ry - 8.2*rs}" fill="#94a3b8" font-size="10.5">(Wiring + Snaps)</text>',
        f'<text x="{rx + 13.0*rs + 10}" y="{ry - 1.8*rs}" fill="#fb923c" font-size="12" font-weight="700">P3 Bezel</text>',
        f'<text x="{rx + 13.0*rs + 10}" y="{ry - 0.5*rs}" fill="#94a3b8" font-size="10.5">(Snap Ring)</text>',
        f'<text x="{rx}" y="{ry + 3.2*rs + 22}" text-anchor="middle" fill="#fb923c" font-size="12" font-weight="700">45° Acoustic Bevel (Ø11.40 → Ø6.00 mm)</text>',
        '</svg>',
    ]

    svg_text = "\n".join(svg_lines)
    out_svg.write_text(svg_text, encoding="utf-8")
    cairosvg.svg2png(bytestring=svg_text.encode("utf-8"), write_to=str(out_png), scale=1.5)


# ---------------------------------------------------------------------------
# Main Entrypoint
# ---------------------------------------------------------------------------
def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--artifact-dir", type=str, default=None)
    args = parser.parse_args()

    project_root = Path(__file__).resolve().parent.parent
    models_dir = project_root / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    spec_md_path = project_root / "armory_ceiling_mic_drop_spec.md"

    p1, p2, p3 = build_parts_mated()
    p1_print, p2_print, p3_print = orient_for_print(p1, p2, p3)

    verify_v2_brep(p1, p2, p3, p1_print, p2_print, p3_print, spec_md_path)

    # Export ONLY the 3 printable v2.0 STEPs flat at Z=0 into models/
    export_step(p1_print, str(models_dir / "armory_mic_drop_v2_core.step"))
    export_step(p2_print, str(models_dir / "armory_mic_drop_v2_cone.step"))
    export_step(p3_print, str(models_dir / "armory_mic_drop_v2_bezel.step"))
    print(f"\nExported 3 v2.0 Z=0 STEP files to: {models_dir}")

    if args.artifact_dir:
        art = Path(args.artifact_dir)
        art.mkdir(parents=True, exist_ok=True)
        svg_path = art / "armory_mic_drop_v2_wiring_blueprint.svg"
        bp_png = art / "armory_mic_drop_v2_wiring_blueprint.png"
        ver_png = art / "armory_mic_drop_v2_verification.png"
        mech_png = art / "armory_mic_drop_v2_internal_mechanics.png"

        render_wiring_blueprint(svg_path, bp_png)
        render_verification_3d(p1, p2, p3, ver_png)
        render_internal_mechanics(p1, p2, p3, mech_png)
        print(f"Rendered Gate 5 visuals into: {art}")


if __name__ == "__main__":
    main()
