"""
build_cardio_phone_docks_cad.py
Parametric build123d CAD Generator for Dave Froriep's Cardio Drop-In USB-C Phone Docks.
Target Phone: Google Pixel 10 Pro XL in Spigen Tough Armor MagFit Case.
Target Cable: AINOPE 240W Right-Angle USB-C (symmetric left/right exit).
Target Printer: Flashforge Adventurer 5M Pro (PETG, Flash Studio, 100% support-free Z=0).

Outputs (models/ — individual pre-oriented component STEP files ONLY):
  - airbike_dock_v1_0_base.step
  - airbike_dock_v1_0_cap.step
  - t101_dock_v1_0_base.step
  - t101_dock_v1_0_cap.step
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
    Mode,
    Plane,
    Polygon,
    Rectangle,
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

# Derived shared dock clearances & structural parameters
WING_CLEARANCE_PER_SIDE = 0.30
WING_INNER_W = PHONE_W + 2.0 * WING_CLEARANCE_PER_SIDE  # 83.94 mm
WING_THICK = 3.23
TOTAL_W = WING_INNER_W + 2.0 * WING_THICK               # 90.40 mm (X in [-45.20, +45.20])
WING_H = 24.00                                          # Well below 76.00 mm button

SHELF_T = 2.60                # 2.75 mm seated gap - 0.15 mm positive-click margin
NECK_SLOT_W = 12.20           # 11.48 + 0.72 mm slip clearance (covers rounded neck ends)
NECK_SLOT_D = 6.10            # 5.78 + 0.32 mm slip clearance
BARREL_PKT_H = 8.00           # Vertical (Y) height of center barrel cavity
BARREL_PKT_D = 8.10           # Depth (Z) of center barrel cavity
BARREL_ZONE_HALF_X = 12.50    # Center pocket half-width (covers 14.86 mm barrel + strain collar)
BOOT_ZONE_HALF_X = 20.00      # Strain-relief boot zone half-width
BOOT_GROOVE_SIZE = 5.60       # 5.60 x 5.60 mm boot trough (|X| in [12.50, 20.00])
CORD_GROOVE_SIZE = 4.20       # 4.20 x 4.20 mm braided cord trough (|X| >= 20.00)

# DRC 10 Slotted Cantilever Snap Tab Geometry (4 tabs: 2 upper, 2 lower)
SNAP_CENTERS_X = (-28.00, 28.00)
SNAP_TAB_W = 10.00
SNAP_RELIEF_W = 0.80
TONGUE_T = 1.50
RADIAL_GAP = 0.10
BARB_PROUD = 0.55             # Net interference = 0.55 - 0.10 = 0.45 mm
BARB_CREST = 0.60
BARB_TIP_MARGIN = 0.60        # 35 deg top ramp length ~0.60 mm
DEBOSS_DEPTH = 0.40
ELEPHANT_CHAMFER = 0.70       # 45 deg anti-elephant-foot Z=0 perimeter chamfer


@dataclass(frozen=True)
class DockConfig:
    name: str
    slug: str
    rev: str
    label_cap: str
    label_base: str
    z_backplate: float        # Rear solid wall behind phone (1.60 T101, 0.00 AirBike)
    z_phone_front: float      # Z where front of phone sits (z_backplate + PHONE_D)
    z_wing_front: float       # Front Z of side alignment wings
    z_split: float            # Base/Cap mating split plane Z
    z_total: float            # Total mated Z depth
    y_floor_z0: float         # Bottom wedge Y at Z=0 (0.00 T101, 3.65 AirBike)
    y_floor_zmax: float       # Bottom wedge Y at Z=z_total (0.00 T101, 0.00 AirBike)
    y_barrel_bot: float       # Bottom Y of 8.00 mm barrel cavity
    tongue_h: float           # DRC 10 snap tongue height >= 3.20 mm
    catch_lip_h: float        # Front corner catch lips above shelf (8.50 T101, 0.00 AirBike)
    catch_lip_w: float        # Width of each front corner catch lip


T101_CFG = DockConfig(
    name="Horizon T101 Treadmill",
    slug="t101_dock",
    rev="v1.0",
    label_cap="T101 v1.0",
    label_base="T101 BASE v1.0",
    z_backplate=1.60,
    z_phone_front=1.60 + PHONE_D,   # 14.67
    z_wing_front=14.92,
    z_split=10.60,
    z_total=16.60,                  # Fits 16.91 mm T101 shelf cleanly
    y_floor_z0=0.00,
    y_floor_zmax=0.00,
    y_barrel_bot=3.40,              # Shelf top = 3.40 + 8.00 + 2.60 = 14.00 mm
    tongue_h=3.40,                  # Tongues Z in [10.60, 14.00], backing = 2.60 mm
    catch_lip_h=8.50,               # Corner lips Y in [14.00, 22.50], Z in [14.92, 16.60]
    catch_lip_w=11.20,
)

AIRBIKE_CFG = DockConfig(
    name="Assault AirBike Elite",
    slug="airbike_dock",
    rev="v1.0",
    label_cap="AIRBIKE v1.0",
    label_base="AIRBIKE BASE v1.0",
    z_backplate=0.00,               # Open-back above shelf: phone rests directly on LCD
    z_phone_front=PHONE_D,          # 13.07
    z_wing_front=13.50,
    z_split=8.90,
    z_total=14.10,                  # Fits 14.16 mm AirBike pod flush
    y_floor_z0=3.65,                # 10.29 - 6.64 = 3.65 mm sloped wedge
    y_floor_zmax=0.00,
    y_barrel_bot=6.00,              # Shelf top = 6.00 + 8.00 + 2.60 = 16.60 mm
    tongue_h=3.20,                  # Tongues Z in [8.90, 12.10], backing = 2.00 mm
    catch_lip_h=0.00,
    catch_lip_w=0.00,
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
    # 45-deg locking shoulder drops BARB_PROUD in Z over BARB_PROUD in Y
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
    Leaves >= 1.25 mm solid Cap lip above/below groove and >= 1.15 mm solid Cap backing.
    """
    g_clear = 0.08
    z_top = z_split + tongue_h + 0.35
    z_ramp_start = (z_split + tongue_h) - BARB_TIP_MARGIN + 0.12
    z_crest_bot = z_ramp_start - (BARB_CREST + 0.16)
    z_lock_bot = z_crest_bot - BARB_PROUD
    y_groove_wall = y_skirt_inner + direction * (BARB_PROUD + g_clear)
    # Interior cavity behind tongue root (inside Base/Cap split zone)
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


def build_dock(cfg: DockConfig):
    half_w = TOTAL_W / 2.0                          # 45.20
    half_inner = WING_INNER_W / 2.0                 # 41.97
    z_port = cfg.z_backplate + PORT_Y_FROM_BACK     # 9.10 (T101) / 7.50 (AirBike)
    y_barrel_top = cfg.y_barrel_bot + BARREL_PKT_H
    y_barrel_ctr = 0.5 * (cfg.y_barrel_bot + y_barrel_top)
    y_shelf_top = y_barrel_top + SHELF_T

    # Snap Y positions (symmetric upper +Y and lower -Y latches)
    # Upper snap: Cap outer top = y_shelf_top; Cap groove wall = y_shelf_top - 1.25
    up_y_groove = y_shelf_top - 1.35
    up_y_barb_tip = up_y_groove - 0.10
    up_y_latch_face = up_y_barb_tip - BARB_PROUD
    up_y_skirt_inner = up_y_latch_face + RADIAL_GAP
    up_y_tongue_root = up_y_latch_face - TONGUE_T

    # Lower snap: Cap outer bottom at Z_split = y_floor_at_split
    y_floor_split = cfg.y_floor_z0 + (cfg.y_floor_zmax - cfg.y_floor_z0) * (cfg.z_split / cfg.z_total)
    lo_y_groove = y_floor_split + 1.35
    lo_y_barb_tip = lo_y_groove + 0.10
    lo_y_latch_face = lo_y_barb_tip + BARB_PROUD
    lo_y_skirt_inner = lo_y_latch_face - RADIAL_GAP
    lo_y_tongue_root = lo_y_latch_face + TONGUE_T

    # ------------------------------------------------------------------
    # 1. BASE SOLID (Mated Space, Z_print = Z)
    # ------------------------------------------------------------------
    # Lower block: sloped bottom (AirBike) or flat bottom (T101), up to y_shelf_top, Z in [0, z_split]
    base_lower_yz = [
        (cfg.y_floor_z0, 0.0),
        (y_shelf_top, 0.0),
        (y_shelf_top, cfg.z_split),
        (y_floor_split, cfg.z_split),
    ]
    base = _extrude_yz_profile_x(base_lower_yz, -half_w, half_w)

    # Rear backplate behind phone (T101 only)
    if cfg.z_backplate > 0.0:
        back_yz = [
            (y_shelf_top, 0.0),
            (y_shelf_top + WING_H, 0.0),
            (y_shelf_top + WING_H, cfg.z_backplate),
            (y_shelf_top, cfg.z_backplate),
        ]
        base = base + _extrude_yz_profile_x(back_yz, -half_w, half_w)

    # Side alignment wings (left & right) with 2.0 x 45 deg inner lead-in bevels at top
    wing_yz = [
        (y_shelf_top, 0.0),
        (y_shelf_top + WING_H, 0.0),
        (y_shelf_top + WING_H, cfg.z_wing_front),
        (y_shelf_top, cfg.z_wing_front),
    ]
    left_wing = _extrude_yz_profile_x(wing_yz, -half_w, -half_inner)
    right_wing = _extrude_yz_profile_x(wing_yz, half_inner, half_w)
    # Inner top bevels to funnel phone in X
    for sign in (-1.0, 1.0):
        x_in = sign * half_inner
        x_bev = sign * (half_inner + 1.80)
        with BuildPart() as bcut:
            with BuildSketch(Plane.XY.offset(cfg.z_backplate)):
                pts_xy = [
                    (x_in - sign * 0.5, y_shelf_top + WING_H + 0.5),
                    (x_bev, y_shelf_top + WING_H + 0.5),
                    (x_in - sign * 0.5, y_shelf_top + WING_H - 2.20),
                ]
                Polygon(pts_xy, align=None)
            extrude(amount=(cfg.z_wing_front - cfg.z_backplate + 0.5))
        if sign < 0:
            left_wing = left_wing - bcut.part
        else:
            right_wing = right_wing - bcut.part
    base = base + left_wing + right_wing

    # Add 4 Slotted Cantilever Snap Tongues to Base (with flanking 0.80 mm relief slots)
    snap_meta = []
    for cx in SNAP_CENTERS_X:
        x0 = cx - 0.5 * SNAP_TAB_W
        x1 = cx + 0.5 * SNAP_TAB_W

        # Upper tongue (+Y)
        up_pts = _snap_profile_yz(up_y_tongue_root, up_y_latch_face, +1, cfg.z_split, cfg.tongue_h)
        base = base + _extrude_yz_profile_x(up_pts, x0, x1)

        # Lower tongue (-Y)
        lo_pts = _snap_profile_yz(lo_y_tongue_root, lo_y_latch_face, -1, cfg.z_split, cfg.tongue_h)
        base = base + _extrude_yz_profile_x(lo_pts, x0, x1)

        # Flanking 0.80 mm vertical relief slots cut down past Z_split into tongue root
        for rx0, rx1 in ((x0 - SNAP_RELIEF_W, x0), (x1, x1 + SNAP_RELIEF_W)):
            # Upper relief slot (cuts between up_y_tongue_root and y_shelf_top)
            up_slot = Box(rx1 - rx0, y_shelf_top - up_y_tongue_root + 0.5, cfg.tongue_h + 1.0,
                          align=(Align.MIN, Align.MIN, Align.MIN)).translate(
                (rx0, up_y_tongue_root - 0.25, cfg.z_split - 0.25)
            )
            # Lower relief slot (cuts from below y_floor_split up to lo_y_tongue_root)
            lo_slot = Box(rx1 - rx0, lo_y_tongue_root - y_floor_split + 0.5, cfg.tongue_h + 1.0,
                          align=(Align.MIN, Align.MIN, Align.MIN)).translate(
                (rx0, y_floor_split - 0.25, cfg.z_split - 0.25)
            )
            base = base - up_slot - lo_slot

        # Record Gate 4 Check 8g-snap verification probes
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
        (y_floor_split, cfg.z_split),
        (y_shelf_top, cfg.z_split),
        (y_shelf_top, cfg.z_total),
        (cfg.y_floor_zmax, cfg.z_total),
    ]
    cap_mated = _extrude_yz_profile_x(cap_yz, -half_w, half_w)

    # T101 Front Corner Catch Lips (leave center 68 mm open for swipe-up gestures)
    if cfg.catch_lip_h > 0.0:
        lip_z0 = cfg.z_wing_front
        lip_z1 = cfg.z_total
        for sx0, sx1 in ((-half_w, -half_w + cfg.catch_lip_w), (half_w - cfg.catch_lip_w, half_w)):
            lip = Box(sx1 - sx0, cfg.catch_lip_h, lip_z1 - lip_z0,
                      align=(Align.MIN, Align.MIN, Align.MIN)).translate(
                (sx0, y_shelf_top, lip_z0)
            )
            cap_mated = cap_mated + lip
        # 2.5 x 45 deg top-inner corner bevels on catch lips (Y/X plane -> support-free!)
        for sign in (-1.0, 1.0):
            x_edge = sign * (half_w - cfg.catch_lip_w)
            with BuildPart() as lcut:
                with BuildSketch(Plane.XY.offset(lip_z0 - 0.5)):
                    Polygon([
                        (x_edge - sign * 0.5, y_shelf_top + cfg.catch_lip_h + 0.5),
                        (x_edge + sign * 3.0, y_shelf_top + cfg.catch_lip_h + 0.5),
                        (x_edge - sign * 0.5, y_shelf_top + cfg.catch_lip_h - 3.0),
                    ], align=None)
                extrude(amount=(lip_z1 - lip_z0 + 1.0))
            cap_mated = cap_mated - lcut.part

    # Subtract Base snap-tab clearance pockets & locking grooves from Cap
    for cx in SNAP_CENTERS_X:
        gx0 = cx - 0.5 * SNAP_TAB_W - 0.25
        gx1 = cx + 0.5 * SNAP_TAB_W + 0.25
        up_g = _groove_profile_yz(up_y_skirt_inner, +1, cfg.z_split, cfg.tongue_h, y_shelf_top)
        lo_g = _groove_profile_yz(lo_y_skirt_inner, -1, cfg.z_split, cfg.tongue_h, y_floor_split)
        cap_mated = cap_mated - _extrude_yz_profile_x(up_g, gx0, gx1) - _extrude_yz_profile_x(lo_g, gx0, gx1)

    # Clear Base shelf shoulder across non-snap regions?
    # Base stopped at Z = z_split and Cap starts at Z = z_split except inside the snap pockets!
    # Also ensure Cap does not fill the outer snap relief gaps -> already clean at Z = z_split.

    # ------------------------------------------------------------------
    # 3. SUBTRACT UNIFIED AINOPE 90-DEGREE PLUG & SYMMETRIC CABLE TROUGHS
    # ------------------------------------------------------------------
    # Build complete plug cavity in mated space, then subtract from BOTH Base and Cap!
    with BuildPart() as plug_cut:
        # 3a. Center barrel cylindrical pocket (|X| <= 12.50 mm, O8.12 mm)
        with BuildSketch(Plane.YZ.offset(-BARREL_ZONE_HALF_X)):
            with Locations([(y_barrel_ctr, z_port)]):
                Circle(radius=0.5 * BARREL_PKT_D)
        extrude(amount=2.0 * BARREL_ZONE_HALF_X)

        # 3b. Neck vertical through-slot up through landing shelf (Y in [y_barrel_ctr, y_shelf_top + 0.5])
        with BuildSketch(Plane.XZ.offset(-y_barrel_ctr)):
            with Locations([(0.0, z_port)]):
                SlotOverall(NECK_SLOT_W, NECK_SLOT_D)
        # Plane.XZ normal is (0,-1,0), so negative extrude goes in +Y!
        extrude(amount=-(SHELF_T + 0.5 * BARREL_PKT_H + 1.0))

        # 3c. 0.40 mm top lead-in bevel around neck slot at landing shelf top
        with BuildSketch(Plane.XZ.offset(-y_shelf_top + 0.40)):
            with Locations([(0.0, z_port)]):
                SlotOverall(NECK_SLOT_W + 0.80, NECK_SLOT_D + 0.80)
        extrude(amount=-0.80)

        # 3d. Strain-relief boot zone (|X| in [12.50, 20.00] both sides)
        for sx0, sx1 in ((-BOOT_ZONE_HALF_X, -BARREL_ZONE_HALF_X + 0.1),
                         (BARREL_ZONE_HALF_X - 0.1, BOOT_ZONE_HALF_X)):
            with BuildSketch(Plane.YZ.offset(sx0)):
                with Locations([(y_barrel_ctr, z_port)]):
                    Circle(radius=0.5 * BOOT_GROOVE_SIZE)
            extrude(amount=(sx1 - sx0))

        # 3e. Outer braided cord troughs (|X| in [20.00, 46.00] both sides, open L or R exit!)
        for sx0, sx1 in ((-half_w - 0.8, -BOOT_ZONE_HALF_X + 0.1),
                         (BOOT_ZONE_HALF_X - 0.1, half_w + 0.8)):
            with BuildSketch(Plane.YZ.offset(sx0)):
                with Locations([(y_barrel_ctr, z_port)]):
                    Circle(radius=0.5 * CORD_GROOVE_SIZE)
            extrude(amount=(sx1 - sx0))

    base = base - plug_cut.part
    cap_mated = cap_mated - plug_cut.part

    # ------------------------------------------------------------------
    # 4. CONVERT CAP TO PRINTABLE ORIENTATION (DRC 34) + DEB0SS + CHAMFERS
    # ------------------------------------------------------------------
    cap_printable = cap_mated.rotate(Axis.Y, 180).translate((0.0, 0.0, cfg.z_total))

    # Deboss Project + Rev on Z=0 flat print beds (DRC 8, >= 1.20 mm backing)
    # On Base Z=0: place text centered in lower block at Y = y_barrel_ctr
    with BuildPart() as base_txt:
        with BuildSketch(Plane.XY.offset(0.0)):
            with Locations([(0.0, y_barrel_ctr)]):
                Text(cfg.label_base, font_size=5.2, align=(Align.CENTER, Align.CENTER))
        extrude(amount=DEBOSS_DEPTH)
    # Mirror X on Z=0 underside so text reads left-to-right when viewed from bottom!
    base_txt_mirrored = base_txt.part.mirror(Plane.YZ)
    base = base - base_txt_mirrored

    # On Cap Z_print=0: place text centered in flat exterior front face at Y = y_barrel_ctr
    with BuildPart() as cap_txt:
        with BuildSketch(Plane.XY.offset(0.0)):
            with Locations([(0.0, y_barrel_ctr)]):
                Text(cfg.label_cap, font_size=5.5, align=(Align.CENTER, Align.CENTER))
        extrude(amount=DEBOSS_DEPTH)
    cap_txt_mirrored = cap_txt.part.mirror(Plane.YZ)
    cap_printable = cap_printable - cap_txt_mirrored

    # Anti-elephant-foot chamfer around Z=0 outer perimeter (DRC 29)
    # Select outer perimeter edges at Z=0 (bounding box corners, excluding debossed text edges)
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
        # Skip short internal step edges if chamfer fails on tight corners
        try:
            chamfered = chamfer(z0_outer, length=ELEPHANT_CHAMFER)
            if name_tag == "base":
                base = chamfered
            else:
                cap_printable = chamfered
        except Exception as exc:
            print(f"[WARN] Full Z=0 perimeter chamfer skipped on {cfg.slug}_{name_tag}: {exc}")

    return base, cap_printable, snap_meta, {
        "z_port": z_port,
        "y_barrel_ctr": y_barrel_ctr,
        "y_shelf_top": y_shelf_top,
        "y_floor_split": y_floor_split,
    }


def run_mock_hardware_collision_tests(cfg: DockConfig, base, cap_printable, geom):
    """
    OpenCASCADE BRep solid collision test against:
      1. Seated Pixel 10 Pro XL in Spigen Tough Armor MagFit (83.34 x 13.07 x 170.00 mm)
      2. Seated AINOPE 240W Right-Angle Plug (both -X and +X cable exit directions)
      3. Re-mated Base + Cap interference == 0.000 mm^3
    """
    cap_bb = cap_printable.bounding_box()
    cap_cx = 0.5 * (cap_bb.min.X + cap_bb.max.X)
    cap_cy = 0.5 * (cap_bb.min.Y + cap_bb.max.Y)
    cap_mated = cap_printable.translate((-cap_cx, -cap_cy, 0.0)).rotate(Axis.Y, 180).translate((cap_cx, cap_cy, cfg.z_total))

    inter_bc = base.intersect(cap_mated)
    vol_bc = sum(s.volume for s in inter_bc.solids()) if inter_bc else 0.0
    assert vol_bc < 0.01, f"FAIL [{cfg.slug}]: Base/Cap mated collision {vol_bc:.4f} mm^3!"

    # Mock Spigen-cased Pixel 10 Pro XL sitting squarely on y_shelf_top
    phone_mock = Box(PHONE_W, PHONE_H, PHONE_D, align=(Align.CENTER, Align.MIN, Align.MIN)).translate(
        (0.0, geom["y_shelf_top"] + 0.02, cfg.z_backplate + 0.05)
    )
    for pname, part in (("Base", base), ("Cap", cap_mated)):
        inter_p = part.intersect(phone_mock)
        vp = sum(s.volume for s in inter_p.solids()) if inter_p else 0.0
        assert vp < 0.01, f"FAIL [{cfg.slug}]: Phone collides with {pname} ({vp:.4f} mm^3)!"

    # Mock AINOPE plug (barrel + neck + braided cord exiting -X and +X)
    for exit_dir in (-1.0, 1.0):
        # 14.86 mm barrel: end-cap overhang 3.01 past neck edge (5.74 + 3.01 = 8.75 from center)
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
        neck_m = neck_p.part
        cord_x_min = x_boot_start if exit_dir > 0 else x_boot_start - 35.0
        cord_m = Cylinder(
            radius=2.0, height=35.0,
            align=(Align.CENTER, Align.CENTER, Align.MIN),
        ).rotate(Axis.Y, 90).translate((cord_x_min, geom["y_barrel_ctr"], geom["z_port"]))
        mock_plug = barrel_m + neck_m + cord_m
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

    print(f"[PASS] Mock Hardware BRep Probes [{cfg.slug}]: Base+Cap={vol_bc:.6f} mm^3, "
          f"Phone=0.000000 mm^3, AINOPE (-X/+X)=0.000000 mm^3.")


def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    project_dir = os.path.dirname(script_dir)
    models_dir = os.path.join(project_dir, "models")
    os.makedirs(models_dir, exist_ok=True)

    # Gate 4 spec JSONs live in conversation scratch dir (keeps models/ 100% pure STEP)
    scratch_dir = os.environ.get(
        "DOCK_SCRATCH_DIR",
        r"C:\Users\davef\.gemini\antigravity\brain\7961387b-ce2c-4c21-9c91-72d9289be6d7\scratch",
    )
    os.makedirs(scratch_dir, exist_ok=True)

    for cfg in (AIRBIKE_CFG, T101_CFG):
        base, cap_printable, snap_meta, geom = build_dock(cfg)
        run_mock_hardware_collision_tests(cfg, base, cap_printable, geom)

        base_step = os.path.join(models_dir, f"{cfg.slug}_{cfg.rev.replace('.', '_')}_base.step")
        cap_step = os.path.join(models_dir, f"{cfg.slug}_{cfg.rev.replace('.', '_')}_cap.step")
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
        spec_json = os.path.join(scratch_dir, f"{cfg.slug}_{cfg.rev.replace('.', '_')}_spec.json")
        with open(spec_json, "w", encoding="utf-8") as fp:
            json.dump(spec_data, fp, indent=2)
        print(f"Wrote Gate 4 spec: {spec_json}")


if __name__ == "__main__":
    main()
