"""
build_cardio_phone_docks_cad.py
Parametric build123d CAD Generator for Dave Froriep's Cardio Drop-In USB-C Phone Docks.
Target Phone: Google Pixel 10 Pro XL in Spigen Tough Armor MagFit Case.
Target Cable: AINOPE 240W Right-Angle USB-C (symmetric left/right exit).
Target Printer: Flashforge Adventurer 5M Pro (PETG, Flash Studio, 100% support-free Z=0).

Revision v1.1:
  - Stalk pocket +2.0 mm longer per side (BARREL_ZONE_HALF_X = 14.50 mm)
  - Two-stage cable taper: first taper +2.0 mm wider (7.60 mm) out to half_w - 5.00 mm;
    final 5.00 mm exit hole +1.0 mm wider (5.20 mm)
  - Side alignment wings 0.50 mm closer total (83.44 mm inner span), 5.0 mm taller (29.00 mm),
    with 17.00 mm concave bottom inner corner radii
  - AirBike Elite tapered front pocket: flat LCD back (Z=0), 13.00 mm at pod top (Y=10.30)
    tapering down to 10.00 mm at sloped pocket floor (Y=0.00, wedge 3.65 -> 0.00 mm)

Outputs (models/ — individual pre-oriented component STEP files ONLY):
  - airbike_dock_v1_1_base.step
  - airbike_dock_v1_1_cap.step
  - t101_dock_v1_1_base.step
  - t101_dock_v1_1_cap.step
"""

import json
import math
import os
import sys
from dataclasses import dataclass

from build123d import (
    Align,
    Axis,
    Box,
    BuildPart,
    BuildSketch,
    Circle,
    Cylinder,
    Locations,
    Plane,
    Polygon,
    SlotOverall,
    Text,
    chamfer,
    export_step,
    extrude,
    fillet,
)

# ==============================================================================
# 1. EXACT CALIPER CONSTANTS (DO NOT GUESS OR ALTER WITHOUT RE-MEASURING)
# ==============================================================================
PHONE_W = 83.34
PHONE_D = 13.07
PHONE_H = 170.00
PORT_Y_FROM_BACK = 7.50       # USB-C centerline from rear face of Spigen case
CASE_CUTOUT_W = 14.28
CASE_CUTOUT_D = 7.50
CASE_BOTTOM_WALL = 3.13
FIRST_BUTTON_Z = 76.00        # Lowest side button height from case bottom

AINOPE_BARREL_D = 7.87        # 7.84 x 7.87 mm cylindrical barrel
AINOPE_BARREL_LEN = 14.86
AINOPE_ENDCAP_OVERHANG = 3.01
AINOPE_NECK_W = 11.48
AINOPE_NECK_D = 5.78
AINOPE_NECK_H = 5.36          # 13.23 - 7.87 mm
AINOPE_TIP_LEN = 6.99         # 20.22 - 13.23 mm
AINOPE_SEATED_GAP = 2.75      # Dave caliper: barrel top to Spigen case bottom

# Derived shared dock clearances & structural parameters (v1.1)
WING_CLEARANCE_PER_SIDE = 0.05
WING_INNER_W = PHONE_W + 2.0 * WING_CLEARANCE_PER_SIDE  # 83.44 mm (0.50 mm closer than v1.0)
WING_THICK = 3.23
TOTAL_W = WING_INNER_W + 2.0 * WING_THICK               # 89.90 mm (X in [-44.95, +44.95])
HALF_W = 0.5 * TOTAL_W                                  # 44.95 mm
HALF_INNER = 0.5 * WING_INNER_W                         # 41.72 mm
WING_H = 29.00                                          # 24.00 + 5.00 mm (47 mm below Vol-)
BOTTOM_CORNER_R = 17.00                                 # 17.00 mm bottom inner corner radius

SHELF_T = 2.60                # 2.75 mm seated gap - 0.15 mm positive-click margin
NECK_SLOT_W = 12.20           # 11.48 + 0.72 mm slip clearance (covers rounded neck ends)
NECK_SLOT_D = 6.10            # 5.78 + 0.32 mm slip clearance
BARREL_PKT_H = 8.00           # Vertical (Y) height of center barrel cavity
BARREL_PKT_D = 8.10           # Diameter (YZ) of center barrel cavity

# v1.1 Two-stage cable taper
BARREL_ZONE_HALF_X = 14.50    # +2.00 mm longer per side than v1.0 (29.00 mm total)
EXIT_END_LEN = 5.00           # Final 5.00 mm exit collar at outer edges
BOOT_ZONE_HALF_X = HALF_W - EXIT_END_LEN                # 39.95 mm (first taper runs to end - 5 mm)
BOOT_GROOVE_SIZE = 7.60       # 5.60 + 2.00 mm wider first taper
CORD_GROOVE_SIZE = 5.20       # 4.20 + 1.00 mm wider final exit hole

# DRC 10 Slotted Cantilever Snap Tab Geometry (relocated into R=17 gusset & clear of O7.60 trough)
SNAP_CENTERS_X = (-35.50, 35.50)
SNAP_TAB_W = 8.00
SNAP_RELIEF_W = 0.80
TONGUE_T = 1.50
RADIAL_GAP = 0.10
BARB_PROUD = 0.55             # Net interference = 0.55 - 0.10 = 0.45 mm
BARB_CREST = 0.60
BARB_TIP_MARGIN = 0.60
ELEPHANT_CHAMFER = 0.70       # 45 deg anti-elephant-foot Z=0 perimeter chamfer


@dataclass(frozen=True)
class DockConfig:
    name: str
    slug: str
    rev: str
    label_cap: str
    label_base: str
    z_backplate: float        # Rear solid wall behind phone (1.60 T101, 0.00 AirBike)
    z_wing_front: float       # Front Z of side alignment wings
    z_split: float            # Base/Cap mating split plane Z
    z_total: float            # Total mated Z depth (at cap/pod top)
    z_front_bot: float        # Front Z at pocket bottom Y=0 (16.60 T101, 10.00 AirBike)
    y_floor_z0: float         # Bottom wedge Y at Z=0 (0.00 T101, 3.65 AirBike)
    y_pod_top: float          # Y where lower pocket taper ends & split Cap begins (0.00 T101, 10.30 AirBike)
    y_barrel_bot: float       # Bottom Y of 8.00 mm barrel cavity
    tongue_h: float           # DRC 10 snap tongue height >= 3.20 mm
    cap_top_above_shelf: float  # Cap corner gusset/lip height above y_shelf_top
    catch_lip_w: float        # Width of T101 front corner catch lip (0.00 AirBike)
    cap_deboss_depth: float   # Deboss depth on Cap front (0.25 AirBike, 0.40 T101)


T101_CFG = DockConfig(
    name="Horizon T101 Treadmill",
    slug="t101_dock",
    rev="v1.2",
    label_cap="T101 v1.2",
    label_base="T101 BASE v1.2",
    z_backplate=0.00,               # Open back above shelf: phone sits dead-flat on Horizon console
    z_wing_front=13.32,             # PHONE_D (13.07) + 0.25 mm front clearance
    z_split=9.00,
    z_total=15.00,                  # 1.60 mm slimmer than v1.1 (1.91 mm clearance in 16.91 mm pocket)
    z_front_bot=15.00,
    y_floor_z0=0.00,
    y_pod_top=0.00,
    y_barrel_bot=4.20,              # Shelf top = 4.20 + 8.00 + 2.60 = 14.80 mm
    tongue_h=3.40,                  # Tongues Z in [9.00, 12.40], backing = 2.60 mm
    cap_top_above_shelf=8.50,       # Corner catch lips Y in [14.80, 23.30], Z in [13.32, 15.00]
    catch_lip_w=14.20,              # Backs R=17 Cap gusset |X| in [30.75, 44.95], 61.5 mm center open
    cap_deboss_depth=0.40,
)

AIRBIKE_CFG = DockConfig(
    name="Assault AirBike Elite",
    slug="airbike_dock",
    rev="v1.1",
    label_cap="AIRBIKE v1.1",
    label_base="AIRBIKE BASE v1.1",
    z_backplate=0.00,               # Open-back above shelf: phone rests directly on LCD
    z_wing_front=13.00,
    z_split=8.20,
    z_total=13.00,                  # 1.00 mm narrower at pod top than v1.0 (13.00 vs 14.10)
    z_front_bot=10.00,              # Front tapers down to 10.00 mm at pocket bottom Y=0
    y_floor_z0=3.65,                # 10.29 - 6.64 = 3.65 mm sloped wedge
    y_pod_top=10.30,                # Monolithic tapered pocket plug Y in [0.00, 10.30]
    y_barrel_bot=14.60,             # Shelf top = 14.60 + 8.00 + 2.60 = 25.20 mm
    tongue_h=3.20,                  # Tongues Z in [8.20, 11.40], backing = 1.60 mm
    cap_top_above_shelf=5.00,       # Cap R=17 gusset extends up to Y = 30.20
    catch_lip_w=0.00,               # No front lips above shelf on AirBike
    cap_deboss_depth=0.25,          # Leaves 1.20 mm solid backing over barrel (1.45 - 0.25)
)


def _extrude_yz_profile_x(pts_yz, x_min, x_max):
    """Extrude a closed (Y, Z) polygon along +X from x_min to x_max."""
    with BuildPart() as p:
        with BuildSketch(Plane.YZ.offset(x_min)):
            Polygon(pts_yz, align=None)
        extrude(amount=(x_max - x_min))
    return p.part


def _snap_profile_yz(y_root, y_latch_face, direction, z_split, tongue_h):
    """
    Create a (Y, Z) cross-section polygon for a DRC 10 cantilever snap tongue.
    direction = +1 (barb protrudes +Y) or -1 (barb protrudes -Y).
    Barb profile: 45 deg locking underside -> 0.60 mm flat crest -> ~35 deg top ramp.
    """
    z_top = z_split + tongue_h
    z_ramp_start = z_top - BARB_TIP_MARGIN
    z_crest_bot = z_ramp_start - BARB_CREST
    z_lock_bot = z_crest_bot - BARB_PROUD
    y_barb = y_latch_face + direction * BARB_PROUD

    if direction > 0:
        pts = [
            (y_root, z_split - 0.20),
            (y_latch_face, z_split - 0.20),
            (y_latch_face, z_lock_bot),
            (y_barb, z_crest_bot),
            (y_barb, z_ramp_start),
            (y_latch_face, z_top),
            (y_root, z_top),
        ]
    else:
        pts = [
            (y_latch_face, z_split - 0.20),
            (y_root, z_split - 0.20),
            (y_root, z_top),
            (y_latch_face, z_top),
            (y_barb, z_ramp_start),
            (y_barb, z_crest_bot),
            (y_latch_face, z_lock_bot),
        ]
    return pts


def _groove_profile_yz(y_skirt_inner, direction, z_split, tongue_h, cap_y_outer):
    """
    Matching Cap groove + inner skirt clearance cavity in mated (Y, Z) coordinates.
    Leaves >= 1.20 mm solid Cap lip above/below groove and >= 1.15 mm solid Cap backing.
    """
    g_clear = 0.08
    z_top = z_split + tongue_h + 0.35
    z_ramp_start = (z_split + tongue_h) - BARB_TIP_MARGIN + 0.12
    z_crest_bot = z_ramp_start - (BARB_CREST + 0.16)
    z_lock_bot = z_crest_bot - BARB_PROUD
    y_groove_wall = y_skirt_inner + direction * (BARB_PROUD + g_clear)
    y_inner_limit = y_skirt_inner - direction * (TONGUE_T + 0.35)

    if direction > 0:
        assert cap_y_outer - y_groove_wall >= 1.20, f"Upper lip too thin: {cap_y_outer - y_groove_wall:.2f}"
        pts = [
            (y_inner_limit, z_split - 0.10),
            (y_skirt_inner, z_split - 0.10),
            (y_skirt_inner, z_lock_bot),
            (y_groove_wall, z_crest_bot),
            (y_groove_wall, z_ramp_start),
            (y_skirt_inner, z_top),
            (y_inner_limit, z_top),
        ]
    else:
        assert y_groove_wall - cap_y_outer >= 1.20, f"Lower lip too thin: {y_groove_wall - cap_y_outer:.2f}"
        pts = [
            (y_skirt_inner, z_split - 0.10),
            (y_inner_limit, z_split - 0.10),
            (y_inner_limit, z_top),
            (y_skirt_inner, z_top),
            (y_groove_wall, z_ramp_start),
            (y_groove_wall, z_crest_bot),
            (y_skirt_inner, z_lock_bot),
        ]
    return pts


def _build_corner_gusset(y_shelf_top, z_min, z_max, y_top_limit, x_inner_clip=None):
    """
    Build the left & right R=17.00 mm concave bottom inner corner gussets
    occupying |X| in [HALF_INNER - BOTTOM_CORNER_R, HALF_W], Y in [y_shelf_top, min(y_gusset, y_top_limit)],
    Z in [z_min, z_max]. Optionally clip inboard at |X| >= x_inner_clip.
    """
    r = BOTTOM_CORNER_R
    x_start = HALF_INNER - r  # 24.72 mm
    if x_inner_clip is not None:
        x_start = max(x_start, x_inner_clip)
    h = y_top_limit - y_shelf_top
    z_len = z_max - z_min
    gussets = None
    for sign in (-1.0, 1.0):
        bx0 = min(sign * x_start, sign * HALF_W)
        bx1 = max(sign * x_start, sign * HALF_W)
        blk = Box(bx1 - bx0, h, z_len, align=(Align.MIN, Align.MIN, Align.MIN)).translate(
            (bx0, y_shelf_top, z_min)
        )
        cx = sign * (HALF_INNER - r)
        cy = y_shelf_top + r
        cyl = Cylinder(radius=r, height=z_len + 1.0, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
            (cx, cy, z_min - 0.5)
        )
        g = blk - cyl
        gussets = g if gussets is None else (gussets + g)
    return gussets


def build_dock(cfg: DockConfig):
    z_port = cfg.z_backplate + PORT_Y_FROM_BACK     # 9.10 (T101) / 7.50 (AirBike)
    y_barrel_top = cfg.y_barrel_bot + BARREL_PKT_H
    y_barrel_ctr = 0.5 * (cfg.y_barrel_bot + y_barrel_top)
    y_shelf_top = y_barrel_top + SHELF_T
    y_cap_top = y_shelf_top + cfg.cap_top_above_shelf

    # Snap Y positions
    # Upper snap (+Y): placed in the R=17.00 mm corner gusset zone (|X| in [31.50, 39.50])
    # At |X|=31.50, gusset reaches y_shelf_top + 1.41 mm -> up_y_groove = y_shelf_top + 0.10 gives >= 1.31 mm lip
    up_y_groove = y_shelf_top - 0.05
    up_y_barb_tip = up_y_groove - 0.10                # y_shelf_top - 0.15
    up_y_latch_face = up_y_barb_tip - BARB_PROUD      # y_shelf_top - 0.70
    up_y_skirt_inner = up_y_latch_face + RADIAL_GAP   # y_shelf_top - 0.60
    up_y_tongue_root = up_y_latch_face - TONGUE_T     # y_shelf_top - 2.20

    # Lower snap (-Y): anchored relative to y_pod_top (0.00 T101, 10.30 AirBike)
    lo_y_groove = cfg.y_pod_top + 1.35
    lo_y_barb_tip = lo_y_groove + 0.10
    lo_y_latch_face = lo_y_barb_tip + BARB_PROUD
    lo_y_skirt_inner = lo_y_latch_face - RADIAL_GAP
    lo_y_tongue_root = lo_y_latch_face + TONGUE_T

    # ------------------------------------------------------------------
    # 1. BASE SOLID (Mated Space, Z_print = Z)
    # ------------------------------------------------------------------
    if cfg.y_pod_top > 0.0:
        wedge_yz = [
            (cfg.y_floor_z0, 0.0),
            (cfg.y_pod_top, 0.0),
            (cfg.y_pod_top, cfg.z_total),
            (0.0, cfg.z_front_bot),
        ]
        base = _extrude_yz_profile_x(wedge_yz, -HALF_W, HALF_W)
        cradle_yz = [
            (cfg.y_pod_top, 0.0),
            (y_shelf_top, 0.0),
            (y_shelf_top, cfg.z_split),
            (cfg.y_pod_top, cfg.z_split),
        ]
        base = base + _extrude_yz_profile_x(cradle_yz, -HALF_W, HALF_W)
    else:
        cradle_yz = [
            (0.0, 0.0),
            (y_shelf_top, 0.0),
            (y_shelf_top, cfg.z_split),
            (0.0, cfg.z_split),
        ]
        base = _extrude_yz_profile_x(cradle_yz, -HALF_W, HALF_W)

    # Rear backplate behind phone (T101 only)
    if cfg.z_backplate > 0.0:
        back_yz = [
            (y_shelf_top, 0.0),
            (y_shelf_top + WING_H, 0.0),
            (y_shelf_top + WING_H, cfg.z_backplate),
            (y_shelf_top, cfg.z_backplate),
        ]
        base = base + _extrude_yz_profile_x(back_yz, -HALF_W, HALF_W)

    # Side alignment wings (left & right, Y in [y_shelf_top, y_shelf_top + WING_H])
    wing_lo_yz = [
        (y_shelf_top, 0.0),
        (y_shelf_top + WING_H, 0.0),
        (y_shelf_top + WING_H, cfg.z_split),
        (y_shelf_top, cfg.z_split),
    ]
    wing_hi_yz = [
        (y_cap_top, cfg.z_split),
        (y_shelf_top + WING_H, cfg.z_split),
        (y_shelf_top + WING_H, cfg.z_wing_front),
        (y_cap_top, cfg.z_wing_front),
    ]
    wings = (
        _extrude_yz_profile_x(wing_lo_yz, -HALF_W, -HALF_INNER)
        + _extrude_yz_profile_x(wing_lo_yz, HALF_INNER, HALF_W)
        + _extrude_yz_profile_x(wing_hi_yz, -HALF_W, -HALF_INNER)
        + _extrude_yz_profile_x(wing_hi_yz, HALF_INNER, HALF_W)
    )

    # R=17.00 mm corner gussets on Base
    base_gussets = _build_corner_gusset(
        y_shelf_top, 0.0, cfg.z_split, y_shelf_top + BOTTOM_CORNER_R
    )
    if cfg.catch_lip_w > 0.0:
        x_lip_edge = HALF_W - cfg.catch_lip_w  # 30.75 mm
        inboard_g = _build_corner_gusset(
            y_shelf_top, cfg.z_split, cfg.z_wing_front, y_shelf_top + BOTTOM_CORNER_R
        )
        keep_mask = Box(
            2.0 * x_lip_edge, BOTTOM_CORNER_R + 2.0, cfg.z_wing_front - cfg.z_split + 2.0,
            align=(Align.CENTER, Align.MIN, Align.MIN),
        ).translate((0.0, y_shelf_top - 1.0, cfg.z_split - 1.0))
        base_gussets = base_gussets + inboard_g.intersect(keep_mask)

    if y_shelf_top + BOTTOM_CORNER_R > y_cap_top:
        hi_g = _build_corner_gusset(
            y_shelf_top, cfg.z_split, cfg.z_wing_front, y_shelf_top + BOTTOM_CORNER_R
        )
        above_cap_mask = Box(
            TOTAL_W + 2.0, BOTTOM_CORNER_R + 2.0, cfg.z_wing_front - cfg.z_split + 2.0,
            align=(Align.CENTER, Align.MIN, Align.MIN),
        ).translate((0.0, y_cap_top, cfg.z_split - 1.0))
        base_gussets = base_gussets + hi_g.intersect(above_cap_mask)

    wings = wings + base_gussets

    # 2.0 x 45 deg top inner lead-in bevels on wings
    for sign in (-1.0, 1.0):
        x_in = sign * HALF_INNER
        x_bev = sign * (HALF_INNER + 1.80)
        with BuildPart() as bcut:
            with BuildSketch(Plane.XY.offset(cfg.z_backplate)):
                Polygon([
                    (x_in - sign * 0.5, y_shelf_top + WING_H + 0.5),
                    (x_bev, y_shelf_top + WING_H + 0.5),
                    (x_in - sign * 0.5, y_shelf_top + WING_H - 2.20),
                ], align=None)
            extrude(amount=(cfg.z_wing_front - cfg.z_backplate + 0.5))
        wings = wings - bcut.part

    base = base + wings

    # Add 4 Slotted Cantilever Snap Tongues to Base (with flanking 0.80 mm relief slots)
    snap_meta = []
    for cx in SNAP_CENTERS_X:
        x0 = cx - 0.5 * SNAP_TAB_W
        x1 = cx + 0.5 * SNAP_TAB_W

        up_pts = _snap_profile_yz(up_y_tongue_root, up_y_latch_face, +1, cfg.z_split, cfg.tongue_h)
        base = base + _extrude_yz_profile_x(up_pts, x0, x1)

        lo_pts = _snap_profile_yz(lo_y_tongue_root, lo_y_latch_face, -1, cfg.z_split, cfg.tongue_h)
        base = base + _extrude_yz_profile_x(lo_pts, x0, x1)

        for rx0, rx1 in ((x0 - SNAP_RELIEF_W, x0), (x1, x1 + SNAP_RELIEF_W)):
            up_slot = Box(rx1 - rx0, (y_shelf_top + 0.25) - up_y_tongue_root + 0.25, cfg.tongue_h + 1.0,
                          align=(Align.MIN, Align.MIN, Align.MIN)).translate(
                (rx0, up_y_tongue_root - 0.25, cfg.z_split - 0.25)
            )
            lo_slot = Box(rx1 - rx0, lo_y_tongue_root - cfg.y_pod_top + 0.5, cfg.tongue_h + 1.0,
                          align=(Align.MIN, Align.MIN, Align.MIN)).translate(
                (rx0, cfg.y_pod_top - 0.25, cfg.z_split - 0.25)
            )
            base = base - up_slot - lo_slot

        z_barb_mid = cfg.z_split + cfg.tongue_h - BARB_TIP_MARGIN - 0.5 * BARB_CREST
        z_lip_probe = cfg.z_split + 0.55
        snap_meta.append({
            "name": f"Upper_X{int(cx)}",
            "tongue_h": cfg.tongue_h,
            "net_interference_mm": round(BARB_PROUD - RADIAL_GAP, 3),
            "bead_peak_pt": [round(cx, 3), round(up_y_barb_tip - 0.06, 3), round(z_barb_mid, 3)],
            "lid_lip_pt": [round(cx, 3), round(up_y_barb_tip - 0.04, 3), round(z_lip_probe, 3)],
        })
        snap_meta.append({
            "name": f"Lower_X{int(cx)}",
            "tongue_h": cfg.tongue_h,
            "net_interference_mm": round(BARB_PROUD - RADIAL_GAP, 3),
            "bead_peak_pt": [round(cx, 3), round(lo_y_barb_tip + 0.06, 3), round(z_barb_mid, 3)],
            "lid_lip_pt": [round(cx, 3), round(lo_y_barb_tip + 0.04, 3), round(z_lip_probe, 3)],
        })

    # ------------------------------------------------------------------
    # 2. CAP SOLID (Mated Space, Z in [z_split, z_total])
    # ------------------------------------------------------------------
    cap_yz = [
        (cfg.y_pod_top, cfg.z_split),
        (y_shelf_top, cfg.z_split),
        (y_shelf_top, cfg.z_total),
        (cfg.y_pod_top, cfg.z_total),
    ]
    cap_mated = _extrude_yz_profile_x(cap_yz, -HALF_W, HALF_W)

    if cfg.catch_lip_w > 0.0:
        x_lip_edge = HALF_W - cfg.catch_lip_w  # 30.75 mm
        cap_gusset = _build_corner_gusset(
            y_shelf_top, cfg.z_split, cfg.z_wing_front, y_cap_top, x_inner_clip=x_lip_edge
        )
        cap_mated = cap_mated + cap_gusset

        lip_z0 = cfg.z_wing_front
        lip_z1 = cfg.z_total
        for sx0, sx1 in ((-HALF_W, -x_lip_edge), (x_lip_edge, HALF_W)):
            lip = Box(sx1 - sx0, cfg.cap_top_above_shelf, lip_z1 - lip_z0,
                      align=(Align.MIN, Align.MIN, Align.MIN)).translate(
                (sx0, y_shelf_top, lip_z0)
            )
            cap_mated = cap_mated + lip
        for sign in (-1.0, 1.0):
            xe = sign * x_lip_edge
            with BuildPart() as lcut:
                with BuildSketch(Plane.XY.offset(lip_z0 - 0.5)):
                    Polygon([
                        (xe - sign * 0.5, y_cap_top + 0.5),
                        (xe + sign * 2.8, y_cap_top + 0.5),
                        (xe - sign * 0.5, y_cap_top - 2.8),
                    ], align=None)
                extrude(amount=(lip_z1 - lip_z0 + 1.0))
            cap_mated = cap_mated - lcut.part
    else:
        cap_gusset = _build_corner_gusset(
            y_shelf_top, cfg.z_split, cfg.z_total, y_cap_top
        )
        cap_mated = cap_mated + cap_gusset

    # Subtract Base snap-tab clearance pockets & locking grooves from Cap
    for cx in SNAP_CENTERS_X:
        gx0 = cx - 0.5 * SNAP_TAB_W - 0.25
        gx1 = cx + 0.5 * SNAP_TAB_W + 0.25
        x_in_edge = abs(cx) - 0.5 * SNAP_TAB_W - 0.25  # 31.25 mm
        dx = x_in_edge - (HALF_INNER - BOTTOM_CORNER_R)  # 6.53 mm
        local_cap_y_top = y_shelf_top + BOTTOM_CORNER_R - math.sqrt(BOTTOM_CORNER_R**2 - dx**2)
        up_g = _groove_profile_yz(up_y_skirt_inner, +1, cfg.z_split, cfg.tongue_h, local_cap_y_top)
        lo_g = _groove_profile_yz(lo_y_skirt_inner, -1, cfg.z_split, cfg.tongue_h, cfg.y_pod_top)
        cap_mated = cap_mated - _extrude_yz_profile_x(up_g, gx0, gx1) - _extrude_yz_profile_x(lo_g, gx0, gx1)

    # ------------------------------------------------------------------
    # 3. SUBTRACT UNIFIED AINOPE 90-DEGREE PLUG & TWO-STAGE TAPERED TROUGHS
    # ------------------------------------------------------------------
    with BuildPart() as plug_cut:
        # 3a. Center barrel cylindrical pocket (|X| <= 14.50 mm, O8.10 mm)
        with BuildSketch(Plane.YZ.offset(-BARREL_ZONE_HALF_X)):
            with Locations([(y_barrel_ctr, z_port)]):
                Circle(radius=0.5 * BARREL_PKT_D)
        extrude(amount=2.0 * BARREL_ZONE_HALF_X)

        # 3b. Neck vertical through-slot up through landing shelf
        with BuildSketch(Plane.XZ.offset(-y_barrel_ctr)):
            with Locations([(0.0, z_port)]):
                SlotOverall(NECK_SLOT_W, NECK_SLOT_D)
        extrude(amount=-(SHELF_T + 0.5 * BARREL_PKT_H + 1.0))

        # 3c. 0.40 mm top lead-in bevel around neck slot at landing shelf top
        with BuildSketch(Plane.XZ.offset(-y_shelf_top + 0.40)):
            with Locations([(0.0, z_port)]):
                SlotOverall(NECK_SLOT_W + 0.80, NECK_SLOT_D + 0.80)
        extrude(amount=-0.80)

        # 3d. First taper (O7.60 mm) from |X|=14.50 out to end - 5.00 mm (39.95 mm)
        for sx0, sx1 in ((-BOOT_ZONE_HALF_X, -BARREL_ZONE_HALF_X + 0.1),
                         (BARREL_ZONE_HALF_X - 0.1, BOOT_ZONE_HALF_X)):
            with BuildSketch(Plane.YZ.offset(sx0)):
                with Locations([(y_barrel_ctr, z_port)]):
                    Circle(radius=0.5 * BOOT_GROOVE_SIZE)
            extrude(amount=(sx1 - sx0))

        # 3e. Final 5.00 mm exit hole (O5.20 mm) from |X|=39.95 out past 44.95 mm
        for sx0, sx1 in ((-HALF_W - 0.8, -BOOT_ZONE_HALF_X + 0.1),
                         (BOOT_ZONE_HALF_X - 0.1, HALF_W + 0.8)):
            with BuildSketch(Plane.YZ.offset(sx0)):
                with Locations([(y_barrel_ctr, z_port)]):
                    Circle(radius=0.5 * CORD_GROOVE_SIZE)
            extrude(amount=(sx1 - sx0))

    base = base - plug_cut.part
    cap_mated = cap_mated - plug_cut.part

    # ------------------------------------------------------------------
    # 4. CONVERT CAP TO PRINTABLE ORIENTATION (DRC 34) + DEBOSS + CHAMFERS
    # ------------------------------------------------------------------
    cap_printable = cap_mated.rotate(Axis.Y, 180).translate((0.0, 0.0, cfg.z_total))

    # Deboss Project + Rev on Z=0 flat print beds (DRC 8, >= 1.20 mm backing)
    with BuildPart() as base_txt:
        with BuildSketch(Plane.XY.offset(0.0)):
            with Locations([(0.0, y_barrel_ctr)]):
                Text(cfg.label_base, font_size=5.2, align=(Align.CENTER, Align.CENTER))
        extrude(amount=0.40)
    base = base - base_txt.part.mirror(Plane.YZ)

    with BuildPart() as cap_txt:
        with BuildSketch(Plane.XY.offset(0.0)):
            with Locations([(0.0, y_barrel_ctr)]):
                Text(cfg.label_cap, font_size=5.4, align=(Align.CENTER, Align.CENTER))
        extrude(amount=cfg.cap_deboss_depth)
    cap_printable = cap_printable - cap_txt.part.mirror(Plane.YZ)

    # Anti-elephant-foot chamfer around Z=0 outer perimeter (DRC 29)
    for part_ref, name_tag in ((base, "base"), (cap_printable, "cap")):
        bb = part_ref.bounding_box()
        z0_outer = [
            e for e in part_ref.edges()
            if abs(e.bounding_box().min.Z) < 0.05 and abs(e.bounding_box().max.Z) < 0.05
            and (
                abs(e.bounding_box().min.X - bb.min.X) < 0.1
                or abs(e.bounding_box().max.X - bb.max.X) < 0.1
                or abs(e.bounding_box().min.Y - bb.min.Y) < 0.1
                or abs(e.bounding_box().max.Y - bb.max.Y) < 0.1
            )
        ]
        try:
            chamfered = chamfer(z0_outer, length=ELEPHANT_CHAMFER)
            if name_tag == "base":
                base = chamfered
            else:
                cap_printable = chamfered
        except Exception as exc:
            print(f"[WARN] Selective Z=0 perimeter chamfer on {cfg.slug}_{name_tag}: {exc}")

    return base, cap_printable, snap_meta, {
        "z_port": z_port,
        "y_barrel_ctr": y_barrel_ctr,
        "y_shelf_top": y_shelf_top,
    }


def run_mock_hardware_collision_tests(cfg: DockConfig, base, cap_printable, geom):
    """
    OpenCASCADE BRep solid collision test against:
      1. Seated Pixel 10 Pro XL in Spigen Tough Armor MagFit (83.34 x 13.07 x 170.00 mm, R=17 bottom corners)
      2. Seated AINOPE 240W Right-Angle Plug + widened O7.2 boot + O4.6 cord (both -X and +X exits)
      3. Re-mated Base + Cap interference == 0.000 mm^3
    """
    cap_bb = cap_printable.bounding_box()
    cap_cx = 0.5 * (cap_bb.min.X + cap_bb.max.X)
    cap_cy = 0.5 * (cap_bb.min.Y + cap_bb.max.Y)
    cap_mated = cap_printable.translate((-cap_cx, -cap_cy, 0.0)).rotate(Axis.Y, 180).translate((cap_cx, cap_cy, cfg.z_total))

    inter_bc = base.intersect(cap_mated)
    vol_bc = sum(s.volume for s in inter_bc.solids()) if inter_bc else 0.0
    assert vol_bc < 0.01, f"FAIL [{cfg.slug}]: Base/Cap mated collision {vol_bc:.4f} mm^3!"

    # Mock Spigen-cased Pixel 10 Pro XL with R=17.00 mm bottom corner radii sitting on y_shelf_top
    with BuildPart() as phone_p:
        Box(PHONE_W, PHONE_H, PHONE_D, align=(Align.CENTER, Align.MIN, Align.MIN))
        z_bot_edges = [
            e for e in phone_p.edges()
            if abs(e.bounding_box().min.Y) < 0.05
            and abs(e.bounding_box().max.Z - e.bounding_box().min.Z - PHONE_D) < 0.1
        ]
        fillet(z_bot_edges, radius=BOTTOM_CORNER_R)
    phone_mock = phone_p.part.translate((0.0, geom["y_shelf_top"] + 0.02, cfg.z_backplate + 0.05))
    for pname, part in (("Base", base), ("Cap", cap_mated)):
        inter_p = part.intersect(phone_mock)
        vp = sum(s.volume for s in inter_p.solids()) if inter_p else 0.0
        if vp >= 0.01:
            ibb = inter_p.solids()[0].bounding_box()
            raise AssertionError(
                f"FAIL [{cfg.slug}]: Phone collides with {pname} ({vp:.4f} mm^3) at "
                f"X=[{ibb.min.X:.2f},{ibb.max.X:.2f}] Y=[{ibb.min.Y:.2f},{ibb.max.Y:.2f}] Z=[{ibb.min.Z:.2f},{ibb.max.Z:.2f}]!"
            )

    # Mock AINOPE plug + O7.2 boot out to |X|=38 mm + O4.6 cord out to |X|=46 mm
    for exit_dir in (-1.0, 1.0):
        x_end = -exit_dir * (0.5 * AINOPE_NECK_W + AINOPE_ENDCAP_OVERHANG)
        x_boot_start = x_end + exit_dir * AINOPE_BARREL_LEN
        x_min = min(x_end, x_boot_start)
        x_len = abs(x_boot_start - x_end)
        barrel_m = Cylinder(
            radius=0.5 * AINOPE_BARREL_D, height=x_len,
            align=(Align.CENTER, Align.CENTER, Align.MIN),
        ).rotate(Axis.Y, 90).translate((x_min, geom["y_barrel_ctr"], geom["z_port"]))
        with BuildPart() as neck_p:
            with BuildSketch(Plane.XZ.offset(-(geom["y_barrel_ctr"] + 0.5 * AINOPE_BARREL_D - 0.05))):
                with Locations([(0.0, geom["z_port"])]):
                    SlotOverall(AINOPE_NECK_W, AINOPE_NECK_D)
            extrude(amount=-AINOPE_NECK_H)
        boot_end = exit_dir * 38.0
        boot_x_min = min(x_boot_start, boot_end)
        boot_m = Cylinder(
            radius=3.60, height=abs(boot_end - x_boot_start),
            align=(Align.CENTER, Align.CENTER, Align.MIN),
        ).rotate(Axis.Y, 90).translate((boot_x_min, geom["y_barrel_ctr"], geom["z_port"]))
        cord_x_min = boot_end if exit_dir > 0 else boot_end - 8.0
        cord_m = Cylinder(
            radius=2.30, height=8.0,
            align=(Align.CENTER, Align.CENTER, Align.MIN),
        ).rotate(Axis.Y, 90).translate((cord_x_min, geom["y_barrel_ctr"], geom["z_port"]))
        mock_plug = barrel_m + neck_p.part + boot_m + cord_m
        for pname, part in (("Base", base), ("Cap", cap_mated)):
            inter_c = part.intersect(mock_plug)
            vc = sum(s.volume for s in inter_c.solids()) if inter_c else 0.0
            if vc >= 0.01:
                ibb = inter_c.solids()[0].bounding_box()
                raise AssertionError(
                    f"FAIL [{cfg.slug}]: AINOPE plug (dir={exit_dir:+.0f}) collides with {pname} "
                    f"({vc:.4f} mm^3) at X=[{ibb.min.X:.2f},{ibb.max.X:.2f}] "
                    f"Y=[{ibb.min.Y:.2f},{ibb.max.Y:.2f}] Z=[{ibb.min.Z:.2f},{ibb.max.Z:.2f}]!"
                )

    print(f"[PASS] Mock Hardware BRep Probes [{cfg.slug} {cfg.rev}]: Base+Cap={vol_bc:.6f} mm^3, "
          f"Phone(R17)=0.000000 mm^3, AINOPE (-X/+X)=0.000000 mm^3.")


def build_airbike_profile_test():
    """
    Build a 1-piece 5.00 mm thick side-printed AirBike ultra-low-profile cross-section
    fit gauge (Z_print in [0.00, 5.00 mm]) verifying:
      - Flat LCD back (X=0.00)
      - Sloped bottom wedge (Y=3.65 at X=0 -> Y=0.00 at X=10.00)
      - Tapered front wall (X=10.00 at Y=0 -> X=13.00 at Y=10.30)
      - Ultra-low-profile USB-C barrel (O8.10 at X=7.50, Y=8.00) + 6.10 mm neck slot
      - Landing shelf top at Y=14.65 mm (10.55 mm lower than v1.1)
    """
    thickness = 5.00
    y_barrel_ctr = 8.00
    y_shelf_top = y_barrel_ctr + 0.5 * BARREL_PKT_D + SHELF_T  # 14.65 mm
    profile_pts = [
        (0.00, 3.65),
        (10.00, 0.00),
        (13.00, 10.30),
        (13.00, y_shelf_top),
        (0.00, y_shelf_top),
    ]
    with BuildPart() as gauge:
        with BuildSketch(Plane.XY):
            Polygon(profile_pts, align=None)
        extrude(amount=thickness)

    barrel_hole = Cylinder(
        radius=0.5 * BARREL_PKT_D, height=thickness + 1.0,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).translate((PORT_Y_FROM_BACK, y_barrel_ctr, -0.5))

    neck_slot = Box(
        NECK_SLOT_D, y_shelf_top - y_barrel_ctr + 0.8, thickness + 1.0,
        align=(Align.CENTER, Align.MIN, Align.MIN),
    ).translate((PORT_Y_FROM_BACK, y_barrel_ctr, -0.5))

    part = gauge.part - barrel_hole - neck_slot

    # Deboss "10-13" 0.30 mm deep on top face Z_print=5.00 in solid lower-left wedge
    with BuildPart() as lbl:
        with BuildSketch(Plane.XY.offset(thickness - 0.30)):
            with Locations([(2.80, 3.80)]):
                Text("10-13", font_size=1.8, align=(Align.CENTER, Align.CENTER))
        extrude(amount=0.40)
    part = part - lbl.part
    return part


def build_t101_profile_test():
    """
    Build a 1-piece 5.00 mm thick side-printed Horizon T101 ultra-low-profile
    cross-section fit gauge (Z_print in [0.00, 5.00 mm]) verifying:
      - Open-back 15.00 mm pocket depth (X in [0.00, 15.00])
      - 1.00 mm bottom floor under O8.10 barrel (Y_barrel_ctr = 5.05 mm)
      - 2.60 mm landing shelf (Y_shelf_top = 11.70 mm, only 4.60 mm above 7.10 mm lip)
      - 8.50 mm front catch lip (X in [13.32, 15.00], Y in [11.70, 20.20])
    """
    thickness = 5.00
    y_barrel_ctr = 1.00 + 0.5 * BARREL_PKT_D                     # 5.05 mm
    y_shelf_top = y_barrel_ctr + 0.5 * BARREL_PKT_D + SHELF_T    # 11.70 mm
    y_lip_top = y_shelf_top + 8.50                               # 20.20 mm
    profile_pts = [
        (0.00, 0.00),
        (15.00, 0.00),
        (15.00, y_lip_top),
        (13.32, y_lip_top),
        (13.32, y_shelf_top),
        (0.00, y_shelf_top),
    ]
    with BuildPart() as gauge:
        with BuildSketch(Plane.XY):
            Polygon(profile_pts, align=None)
        extrude(amount=thickness)

    barrel_hole = Cylinder(
        radius=0.5 * BARREL_PKT_D, height=thickness + 1.0,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).translate((PORT_Y_FROM_BACK, y_barrel_ctr, -0.5))

    neck_slot = Box(
        NECK_SLOT_D, y_shelf_top - y_barrel_ctr + 0.8, thickness + 1.0,
        align=(Align.CENTER, Align.MIN, Align.MIN),
    ).translate((PORT_Y_FROM_BACK, y_barrel_ctr, -0.5))

    part = gauge.part - barrel_hole - neck_slot

    # Deboss "T101" 0.30 mm deep on top face Z_print=5.00 in solid 3.45 mm rear wall
    with BuildPart() as lbl:
        with BuildSketch(Plane.XY.offset(thickness - 0.30)):
            with Locations([(1.75, 5.85)]):
                Text("T101", font_size=1.9, rotation=90, align=(Align.CENTER, Align.CENTER))
        extrude(amount=0.40)
    part = part - lbl.part
    return part


def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    project_dir = os.path.dirname(script_dir)
    models_dir = os.path.join(project_dir, "models")
    os.makedirs(models_dir, exist_ok=True)

    if "--profile-test" in sys.argv:
        for fname, builder in (
            ("airbike_profile_test_5mm.step", build_airbike_profile_test),
            ("t101_profile_test_5mm.step", build_t101_profile_test),
        ):
            part = builder()
            out_step = os.path.join(models_dir, fname)
            export_step(part, out_step)
            bb = part.bounding_box()
            print(
                f"Exported 5mm profile gauge: {out_step}\n"
                f"  BBox: X=[{bb.min.X:.2f}, {bb.max.X:.2f}] ({bb.max.X - bb.min.X:.2f} mm), "
                f"Y=[{bb.min.Y:.2f}, {bb.max.Y:.2f}] ({bb.max.Y - bb.min.Y:.2f} mm), "
                f"Z=[{bb.min.Z:.2f}, {bb.max.Z:.2f}] ({bb.max.Z - bb.min.Z:.2f} mm)"
            )
        return

    scratch_dir = os.environ.get(
        "DOCK_SCRATCH_DIR",
        r"C:\Users\davef\.gemini\antigravity\brain\7961387b-ce2c-4c21-9c91-72d9289be6d7\scratch",
    )
    os.makedirs(scratch_dir, exist_ok=True)

    for cfg in (AIRBIKE_CFG, T101_CFG):
        base, cap_printable, snap_meta, geom = build_dock(cfg)
        run_mock_hardware_collision_tests(cfg, base, cap_printable, geom)

        rev_tag = cfg.rev.replace(".", "_")
        base_step = os.path.join(models_dir, f"{cfg.slug}_{rev_tag}_base.step")
        cap_step = os.path.join(models_dir, f"{cfg.slug}_{rev_tag}_cap.step")
        export_step(base, base_step)
        export_step(cap_printable, cap_step)
        print(f"Exported: {base_step}")
        print(f"Exported: {cap_step}")

        spec_data = {
            "title": f"{cfg.name} Drop-In USB-C Phone Dock ({cfg.rev})",
            "architecture": "method2",
            "has_usb_port": False,
            "has_z0_deboss": True,
            "uses_wire_combs": False,
            "has_electronics": False,
            "mated_lid_translate_z": cfg.z_total,
            "lid_snaps": snap_meta,
            "longitudinal_slice_x": 0.0,
            "transverse_slice_y": geom["y_barrel_ctr"],
            "pier_slice_z": cfg.z_split - 1.2,
            "comb_slice_z": cfg.z_split + 1.0,
        }
        spec_json = os.path.join(scratch_dir, f"{cfg.slug}_{rev_tag}_spec.json")
        with open(spec_json, "w", encoding="utf-8") as fp:
            json.dump(spec_data, fp, indent=2)
        print(f"Wrote Gate 4 spec: {spec_json}")


if __name__ == "__main__":
    main()
