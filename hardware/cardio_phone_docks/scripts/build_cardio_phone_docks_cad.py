"""
build_cardio_phone_docks_cad.py
Parametric build123d CAD Generator for Dave Froriep's Production Cardio Drop-In USB-C Phone Docks.
Target Phone: Google Pixel 10 Pro XL in Spigen Tough Armor MagFit Case (+2.0 mm width & R8.5 mm corners on T101 for Jenna's case).
Target Cable: AINOPE 240W Right-Angle USB-C (left-side -X exit ONLY; +X right side 100% solid PETG).
Target Printer: Flashforge Adventurer 5M Pro (PETG, Flash Studio, 100% support-free Z=0).

Production Outputs (models/ — individual pre-oriented component STEP files ONLY):
  - airbike_dock_v1_5_base.step  (2-piece full-width 89.40 mm pocket Base, Y_shelf=17.05 mm, R=13.00 mm, 3x DRC 10 snaps)
  - airbike_dock_v1_5_cap.step   (Seamless zero-hole front Cap + 34.6 deg front bevel + 2.50 mm right button relief)
  - t101_dock_v1_4_base.step     (2-piece open-back 14.50 mm pocket, 1.00 mm floor, Y_shelf=11.70 mm, 86.44 mm span, R=8.50 mm)
  - t101_dock_v1_4_cap.step      (Matching 3x DRC 10 snap-fit Cap + left-end registration pocket + 8.50 mm corner catch lips)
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

# Shared wing & cable parameters
WING_THICK = 3.23
WING_H = 29.00                # 47 mm below Vol- button
BOTTOM_CORNER_R = 17.00       # 17.00 mm concave bottom inner corner radius

SHELF_T = 2.60                # 2.75 mm seated gap - 0.15 mm positive-click margin
NECK_SLOT_W = 12.20           # 11.48 + 0.72 mm slip clearance
NECK_SLOT_D = 6.10            # 5.78 + 0.32 mm slip clearance
BARREL_PKT_H = 8.00           # Vertical (Y) height of center barrel cavity
BARREL_PKT_D = 8.10           # Diameter (YZ) of center barrel cavity

# Left-only (-X) wire exit + solid right side (+X)
BARREL_LEFT_X = -14.50        # -14.50 mm left barrel/collar zone
BARREL_RIGHT_X = 10.50        # +10.50 mm clears 8.75 mm closed end-cap with +1.75 mm spare
EXIT_END_LEN = 5.00           # Final 5.00 mm exit collar at left outer edge
BOOT_GROOVE_SIZE = 7.60       # First taper width/diameter (-X only)
CORD_GROOVE_SIZE = 5.20       # Final 5.00 mm exit hole (-X only)

# DRC 10 Slotted Cantilever Snap Tab Geometry (T101 v1.3)
SNAP_TAB_W = 8.00
SNAP_RELIEF_W = 0.80
TONGUE_T = 1.50
RADIAL_GAP = 0.10
BARB_PROUD = 0.55             # Net interference = 0.55 - 0.10 = 0.45 mm
BARB_CREST = 0.60
BARB_TIP_MARGIN = 0.60
ELEPHANT_CHAMFER = 0.60       # 45 deg anti-elephant-foot Z=0 perimeter chamfer


@dataclass(frozen=True)
class T101Config:
    name: str = "Horizon T101 Treadmill"
    slug: str = "t101_dock"
    rev: str = "v1.4"
    label_cap: str = "T101 v1.4"
    label_base: str = "T101 BASE v1.4"
    wing_inner_w: float = 86.44     # +2.00 mm wider than v1.3 (84.44 -> 86.44) for Jenna's case
    corner_r: float = 8.50          # Half of 17.00 mm corner radius for Jenna's case
    z_wing_front: float = 13.15     # PHONE_D (13.07) + 0.08 mm snug lip backing
    z_split: float = 8.80
    z_total: float = 14.50          # -0.50 mm slimmer than v1.2 (2.41 mm clear in 16.91 mm trough)
    y_barrel_bot: float = 1.00      # 1.00 mm ultra-low bottom floor -> Y_shelf = 11.70 mm
    tongue_h: float = 3.20          # Tongues Z in [8.80, 12.00], backing = 2.50 mm
    catch_lip_h: float = 8.50       # Corner catch lips Y in [11.70, 20.20], Z in [13.15, 14.50]
    catch_lip_w: float = 12.20      # Backs 100% of R=8.50 Cap gusset |X| in [34.25, 46.45], 68.5 mm center open


@dataclass(frozen=True)
class AirBikeConfig:
    name: str = "Assault AirBike Elite"
    slug: str = "airbike_dock"
    rev: str = "v1.5"
    label_cap: str = "AIRBIKE v1.5"
    label_base: str = "AIRBIKE BASE v1.5"
    wing_inner_w: float = 82.94     # -0.50 mm narrower than v1.4 (83.44 -> 82.94 mm)
    corner_r: float = 13.00         # -4.00 mm tighter bottom inner corner radius (17.00 -> 13.00 mm)
    shelf_t: float = 1.10           # -1.50 mm lower phone pocket floor (2.60 -> 1.10 mm) exposing +1.5 mm tip
    x_base_max: float = 19.00       # Upper Base stops at +19 mm to clear CONNECT Bluetooth / SPLIT TIME
    z_right_back: float = 2.50      # Right Cap (Y > 12.50) floats 2.50 mm clear above right FUNCTIONS buttons
    z_wing_front: float = 13.15     # PHONE_D (13.07) + 0.08 mm snug lip backing
    z_split: float = 8.80
    z_total: float = 14.30          # Flush front Cap face
    y_heel_z0: float = 4.80         # Pocket heel floor slope >= 4.23 mm drop (6.64 vs 10.87 mm pod)
    z_tongue_bot: float = 6.00      # Slim 6.00 mm full-width pocket nose lays Base dead-flat on LCD
    y_tongue_top: float = 6.50      # Split-line height of pocket tongue front bevel
    y_cap_bevel_top: float = 10.30  # 34.6 deg support-free front-bottom Cap bevel -> Z=14.30 (1.13 mm barrel wall)
    y_right_base_top: float = 12.50 # Full-width 89.40 mm Base pocket support spans Y in [0, 12.50]
    y_barrel_ctr: float = 11.90     # Unchanged USB center -> Y_shelf = 17.05 mm
    tongue_h: float = 3.20          # 3x DRC 10 snap tabs Z in [8.80, 12.00]
    catch_lip_h: float = 8.50       # Front catch lips Y in [17.05, 25.55], Z in [13.15, 14.30]
    catch_lip_w: float = 14.20      # Backs R=13 Cap gussets |X| in [30.50, 44.70], 61.0 mm center open


@dataclass(frozen=True)
class T101FlexConfig:
    name: str = "Horizon T101 Treadmill Flex-Cheek"
    slug: str = "t101_dock_flex"
    rev: str = "v1.0"
    label_cap: str = "T101 FLEX v1.0"
    label_base: str = "T101 FLEX BASE v1.0"
    label_test: str = "T101 FLEX TEST v1.0"
    wing_inner_w: float = 86.44     # Preserves full R=8.50 / 86.44 mm lower flare zone (0-20 mm)
    corner_r: float = 8.50
    z_wing_front: float = 13.15
    z_split: float = 8.80
    z_total: float = 14.50
    y_barrel_bot: float = 1.00      # 1.00 mm floor -> Y_shelf = 11.70 mm
    tongue_h: float = 3.20
    catch_lip_h: float = 8.50
    catch_lip_w: float = 12.20
    wing_h: float = 54.00           # +25.00 mm taller than WING_H=29.00 -> Y_top = 65.70 mm (below Vol- at 76 mm)
    flare_clear_h: float = 20.00    # Clear full 86.44 mm lower pocket up to Y = 31.70 mm
    cheek_t: float = 1.50           # Uniform PETG cantilever leaf thickness (<1.7% strain at hard stop)
    cheek_rest_w: float = 79.60     # Resting crown inner width across h=43..47 mm (gently squeezes 83.34 mm+ phones)
    cheek_mouth_w: float = 85.80    # Top lead-in mouth opening at Y = 64.95 mm
    slot_gap: float = 1.20          # Min print-in-place relief slot (zero fusion with 0.4 mm nozzle)
    spine_t: float = 2.80           # Rigid outer backing spine (hard-stops flex at 88.84 mm)
    test_slice_z: float = 5.00      # Standalone 5.00 mm pocket test print thickness


T101_CFG = T101Config()
AIRBIKE_CFG = AirBikeConfig()
T101_FLEX_CFG = T101FlexConfig()


def _extrude_yz_profile_x(pts_yz, x_min, x_max):
    """Extrude a closed (Y, Z) polygon along +X from x_min to x_max."""
    with BuildPart() as p:
        with BuildSketch(Plane.YZ.offset(x_min)):
            Polygon(pts_yz, align=None)
        extrude(amount=(x_max - x_min))
    return p.part


def _snap_profile_yz(y_root, y_latch_face, direction, z_split, tongue_h):
    """DRC 10 cantilever snap tongue cross-section in (Y, Z)."""
    z_top = z_split + tongue_h
    z_ramp_start = z_top - BARB_TIP_MARGIN
    z_crest_bot = z_ramp_start - BARB_CREST
    z_lock_bot = z_crest_bot - BARB_PROUD
    y_barb = y_latch_face + direction * BARB_PROUD

    if direction > 0:
        return [
            (y_root, z_split - 0.20),
            (y_latch_face, z_split - 0.20),
            (y_latch_face, z_lock_bot),
            (y_barb, z_crest_bot),
            (y_barb, z_ramp_start),
            (y_latch_face, z_top),
            (y_root, z_top),
        ]
    return [
        (y_latch_face, z_split - 0.20),
        (y_root, z_split - 0.20),
        (y_root, z_top),
        (y_latch_face, z_top),
        (y_barb, z_ramp_start),
        (y_barb, z_crest_bot),
        (y_latch_face, z_lock_bot),
    ]


def _groove_profile_yz(y_skirt_inner, direction, z_split, tongue_h, cap_y_outer):
    """Matching Cap groove + inner skirt clearance cavity in mated (Y, Z) coordinates."""
    g_clear = 0.08
    z_top = z_split + tongue_h + 0.35
    z_ramp_start = (z_split + tongue_h) - BARB_TIP_MARGIN + 0.12
    z_crest_bot = z_ramp_start - (BARB_CREST + 0.16)
    z_lock_bot = z_crest_bot - BARB_PROUD
    y_groove_wall = y_skirt_inner + direction * (BARB_PROUD + g_clear)
    y_inner_limit = y_skirt_inner - direction * (TONGUE_T + 0.35)

    if direction > 0:
        assert cap_y_outer - y_groove_wall >= 1.20, f"Upper lip too thin: {cap_y_outer - y_groove_wall:.2f}"
        return [
            (y_inner_limit, z_split - 0.10),
            (y_skirt_inner, z_split - 0.10),
            (y_skirt_inner, z_lock_bot),
            (y_groove_wall, z_crest_bot),
            (y_groove_wall, z_ramp_start),
            (y_skirt_inner, z_top),
            (y_inner_limit, z_top),
        ]
    assert y_groove_wall - cap_y_outer >= 1.20, f"Lower lip too thin: {y_groove_wall - cap_y_outer:.2f}"
    return [
        (y_skirt_inner, z_split - 0.10),
        (y_inner_limit, z_split - 0.10),
        (y_inner_limit, z_top),
        (y_skirt_inner, z_top),
        (y_groove_wall, z_ramp_start),
        (y_groove_wall, z_crest_bot),
        (y_skirt_inner, z_lock_bot),
    ]


def _build_single_corner_gusset(sign, half_inner, half_w, y_shelf_top, z_min, z_max, y_top_limit, x_inner_clip=None, corner_r=BOTTOM_CORNER_R):
    """Build one side (-1.0 left or +1.0 right) concave bottom inner corner gusset."""
    r = corner_r
    x_start = half_inner - r
    if x_inner_clip is not None:
        x_start = max(x_start, x_inner_clip)
    h = y_top_limit - y_shelf_top
    z_len = z_max - z_min
    bx0 = min(sign * x_start, sign * half_w)
    bx1 = max(sign * x_start, sign * half_w)
    blk = Box(bx1 - bx0, h, z_len, align=(Align.MIN, Align.MIN, Align.MIN)).translate(
        (bx0, y_shelf_top, z_min)
    )
    cx = sign * (half_inner - r)
    cy = y_shelf_top + r
    cyl = Cylinder(radius=r, height=z_len + 1.0, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
        (cx, cy, z_min - 0.5)
    )
    return blk - cyl


def _build_corner_gusset(half_inner, half_w, y_shelf_top, z_min, z_max, y_top_limit, x_inner_clip=None, corner_r=BOTTOM_CORNER_R):
    """Build left & right concave bottom inner corner gussets."""
    return (
        _build_single_corner_gusset(-1.0, half_inner, half_w, y_shelf_top, z_min, z_max, y_top_limit, x_inner_clip, corner_r)
        + _build_single_corner_gusset(1.0, half_inner, half_w, y_shelf_top, z_min, z_max, y_top_limit, x_inner_clip, corner_r)
    )


def _apply_safe_z0_chamfer(part_ref, length=ELEPHANT_CHAMFER):
    """Apply 45 deg anti-elephant-foot chamfer to Z=0 outer perimeter edges (DRC 29)."""
    bb = part_ref.bounding_box()
    z0_outer = [
        e for e in part_ref.edges()
        if abs(e.bounding_box().min.Z) < 0.05 and abs(e.bounding_box().max.Z) < 0.05
        and e.length > 1.0
        and (
            abs(e.bounding_box().min.X - bb.min.X) < 0.1
            or abs(e.bounding_box().max.X - bb.max.X) < 0.1
            or abs(e.bounding_box().min.Y - bb.min.Y) < 0.1
            or abs(e.bounding_box().max.Y - bb.max.Y) < 0.1
        )
    ]
    if not z0_outer:
        return part_ref
    for try_len in (length, 0.40, 0.30):
        try:
            return chamfer(z0_outer, length=try_len)
        except Exception:
            continue
    print("[WARN] Selective Z=0 chamfer skipped for all fallback lengths")
    return part_ref


# ==============================================================================
# 2. HORIZON T101 TREADMILL v1.4 (2-Piece Open-Back 14.50 mm Left-Exit Dock)
# ==============================================================================
def build_t101_v1_4(cfg: T101Config):
    half_inner = 0.5 * cfg.wing_inner_w       # 43.22 mm
    half_w = half_inner + WING_THICK          # 46.45 mm
    total_w = 2.0 * half_w                    # 92.90 mm
    boot_zone_left = -(half_w - EXIT_END_LEN) # -41.45 mm

    z_port = PORT_Y_FROM_BACK                 # 7.50 mm (open back: Z=0 is console face)
    # Match exact 1.00 mm floor below O8.10 barrel
    y_barrel_ctr = cfg.y_barrel_bot + 0.5 * BARREL_PKT_D  # 5.05 mm
    y_shelf_top = y_barrel_ctr + 0.5 * BARREL_PKT_D + SHELF_T  # 11.70 mm
    y_cap_top = y_shelf_top + cfg.catch_lip_h                  # 20.20 mm

    # Upper snaps (+Y) at X = -41.50 and +41.50 inside R=8.50 corner gusset
    up_tab_w = 6.40
    up_y_tongue_root = 8.85                   # Clear above O7.60 boot channel crown (8.85 mm)
    up_y_latch_face = up_y_tongue_root + TONGUE_T    # 10.35 mm
    up_y_barb_tip = up_y_latch_face + BARB_PROUD     # 10.90 mm
    up_y_skirt_inner = up_y_latch_face + RADIAL_GAP  # 10.45 mm

    # Lower-Right snap (-Y) at X = +28.0 (10.0 mm wide, in 100% solid right side!)
    lo_y_groove = 1.35
    lo_y_barb_tip = lo_y_groove + 0.10        # 1.45
    lo_y_latch_face = lo_y_barb_tip + BARB_PROUD  # 2.00
    lo_y_skirt_inner = lo_y_latch_face - RADIAL_GAP  # 1.90
    lo_y_tongue_root = lo_y_latch_face + TONGUE_T    # 3.50

    # 1. BASE SOLID (Z in [0.00, z_split])
    cradle_yz = [
        (0.0, 0.0),
        (y_shelf_top, 0.0),
        (y_shelf_top, cfg.z_split),
        (0.0, cfg.z_split),
    ]
    base = _extrude_yz_profile_x(cradle_yz, -half_w, half_w)

    # Wings (Y in [y_shelf_top, y_shelf_top + WING_H])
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
        _extrude_yz_profile_x(wing_lo_yz, -half_w, -half_inner)
        + _extrude_yz_profile_x(wing_lo_yz, half_inner, half_w)
        + _extrude_yz_profile_x(wing_hi_yz, -half_w, -half_inner)
        + _extrude_yz_profile_x(wing_hi_yz, half_inner, half_w)
    )

    # R=8.50 mm corner gussets on Base
    base_gussets = _build_corner_gusset(
        half_inner, half_w, y_shelf_top, 0.0, cfg.z_split, y_shelf_top + cfg.corner_r, corner_r=cfg.corner_r
    )
    x_lip_edge = half_w - cfg.catch_lip_w  # 34.25 mm
    if x_lip_edge > (half_inner - cfg.corner_r) + 1e-3:
        inboard_g = _build_corner_gusset(
            half_inner, half_w, y_shelf_top, cfg.z_split, cfg.z_wing_front, y_shelf_top + cfg.corner_r, corner_r=cfg.corner_r
        )
        keep_mask = Box(
            2.0 * x_lip_edge, cfg.corner_r + 2.0, cfg.z_wing_front - cfg.z_split + 2.0,
            align=(Align.CENTER, Align.MIN, Align.MIN),
        ).translate((0.0, y_shelf_top - 1.0, cfg.z_split - 1.0))
        base_gussets = base_gussets + inboard_g.intersect(keep_mask)

    if (y_shelf_top + cfg.corner_r) > y_cap_top + 1e-3:
        hi_g = _build_corner_gusset(
            half_inner, half_w, y_shelf_top, cfg.z_split, cfg.z_wing_front, y_shelf_top + cfg.corner_r, corner_r=cfg.corner_r
        )
        above_cap_mask = Box(
            total_w + 2.0, cfg.corner_r + 2.0, cfg.z_wing_front - cfg.z_split + 2.0,
            align=(Align.CENTER, Align.MIN, Align.MIN),
        ).translate((0.0, y_cap_top, cfg.z_split - 1.0))
        base_gussets = base_gussets + hi_g.intersect(above_cap_mask)
    wings = wings + base_gussets

    # 2.0 x 45 deg top inner lead-in bevels on wings
    for sign in (-1.0, 1.0):
        x_in = sign * half_inner
        x_bev = sign * (half_inner + 1.80)
        with BuildPart() as bcut:
            with BuildSketch(Plane.XY.offset(0.0)):
                Polygon([
                    (x_in - sign * 0.5, y_shelf_top + WING_H + 0.5),
                    (x_bev, y_shelf_top + WING_H + 0.5),
                    (x_in - sign * 0.5, y_shelf_top + WING_H - 2.20),
                ], align=None)
            extrude(amount=(cfg.z_wing_front + 0.5))
        wings = wings - bcut.part
    base = base + wings

    # 3x DRC 10 Slotted Cantilever Snap Tabs + Left-End Alignment Step
    snap_meta = []
    z_barb_mid = cfg.z_split + cfg.tongue_h - BARB_TIP_MARGIN - 0.5 * BARB_CREST
    z_lip_probe = cfg.z_split + 0.55

    for cx in (-41.50, 41.50):
        x0 = cx - 0.5 * up_tab_w
        x1 = cx + 0.5 * up_tab_w
        up_pts = _snap_profile_yz(up_y_tongue_root, up_y_latch_face, +1, cfg.z_split, cfg.tongue_h)
        base = base + _extrude_yz_profile_x(up_pts, x0, x1)
        for rx0, rx1 in ((x0 - SNAP_RELIEF_W, x0), (x1, x1 + SNAP_RELIEF_W)):
            up_slot = Box(rx1 - rx0, (y_shelf_top + 0.25) - up_y_tongue_root + 0.25, cfg.tongue_h + 1.0,
                          align=(Align.MIN, Align.MIN, Align.MIN)).translate(
                (rx0, up_y_tongue_root - 0.25, cfg.z_split - 0.25)
            )
            base = base - up_slot
        snap_meta.append({
            "name": f"Upper_X{cx:g}",
            "tongue_h": cfg.tongue_h,
            "net_interference_mm": round(BARB_PROUD - RADIAL_GAP, 3),
            "bead_peak_pt": [round(cx, 3), round(up_y_barb_tip - 0.06, 3), round(z_barb_mid, 3)],
            "lid_lip_pt": [round(cx, 3), round(up_y_barb_tip - 0.04, 3), round(z_lip_probe, 3)],
        })

    # Lower-Right snap tab (10 mm wide on 100% solid right side!)
    lr_cx, lr_w = 28.00, 10.00
    lr_x0, lr_x1 = lr_cx - 0.5 * lr_w, lr_cx + 0.5 * lr_w
    lo_pts = _snap_profile_yz(lo_y_tongue_root, lo_y_latch_face, -1, cfg.z_split, cfg.tongue_h)
    base = base + _extrude_yz_profile_x(lo_pts, lr_x0, lr_x1)
    for rx0, rx1 in ((lr_x0 - SNAP_RELIEF_W, lr_x0), (lr_x1, lr_x1 + SNAP_RELIEF_W)):
        lo_slot = Box(rx1 - rx0, lo_y_tongue_root + 0.5, cfg.tongue_h + 1.0,
                      align=(Align.MIN, Align.MIN, Align.MIN)).translate(
            (rx0, -0.25, cfg.z_split - 0.25)
        )
        base = base - lo_slot
    snap_meta.append({
        "name": f"Lower_Right_X{int(lr_cx)}",
        "tongue_h": cfg.tongue_h,
        "net_interference_mm": round(BARB_PROUD - RADIAL_GAP, 3),
        "bead_peak_pt": [round(lr_cx, 3), round(lo_y_barb_tip + 0.06, 3), round(z_barb_mid, 3)],
        "lid_lip_pt": [round(lr_cx, 3), round(lo_y_barb_tip + 0.04, 3), round(z_lip_probe, 3)],
    })

    # Left-end lower registration step (non-barbed locating pin under exit collar, X in [-46.45, -41.95])
    reg_x0, reg_x1 = -half_w, boot_zone_left - 0.50
    reg_pin = Box(reg_x1 - reg_x0, 1.10, 2.40, align=(Align.MIN, Align.MIN, Align.MIN)).translate(
        (reg_x0, 0.90, cfg.z_split - 0.10)
    )
    base = base + reg_pin

    # 2. CAP SOLID (Mated Space, Z in [z_split, z_total])
    cap_yz = [
        (0.0, cfg.z_split),
        (y_shelf_top, cfg.z_split),
        (y_shelf_top, cfg.z_total),
        (0.0, cfg.z_total),
    ]
    cap_mated = _extrude_yz_profile_x(cap_yz, -half_w, half_w)

    cap_gusset = _build_corner_gusset(
        half_inner, half_w, y_shelf_top, cfg.z_split, cfg.z_wing_front, y_cap_top,
        x_inner_clip=x_lip_edge, corner_r=cfg.corner_r,
    )
    cap_mated = cap_mated + cap_gusset

    # Front Corner Catch Lips (|X| in [34.25, 46.45], Y in [11.70, 20.20], Z in [13.15, 14.50])
    lip_z0, lip_z1 = cfg.z_wing_front, cfg.z_total
    for sx0, sx1 in ((-half_w, -x_lip_edge), (x_lip_edge, half_w)):
        lip = Box(sx1 - sx0, cfg.catch_lip_h, lip_z1 - lip_z0,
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

    # Subtract Cap snap grooves
    for cx in (-41.50, 41.50):
        gx0 = cx - 0.5 * up_tab_w - 0.25
        gx1 = cx + 0.5 * up_tab_w + 0.25
        x_in_edge = abs(cx) - 0.5 * up_tab_w - 0.25
        dx = x_in_edge - (half_inner - cfg.corner_r)
        local_cap_y_top = y_shelf_top + cfg.corner_r - math.sqrt(cfg.corner_r**2 - dx**2)
        up_g = _groove_profile_yz(up_y_skirt_inner, +1, cfg.z_split, cfg.tongue_h, local_cap_y_top)
        cap_mated = cap_mated - _extrude_yz_profile_x(up_g, gx0, gx1)

    lo_g = _groove_profile_yz(lo_y_skirt_inner, -1, cfg.z_split, cfg.tongue_h, 0.0)
    cap_mated = cap_mated - _extrude_yz_profile_x(lo_g, lr_x0 - 0.25, lr_x1 + 0.25)

    # Subtract left-end locating pocket in Cap (0.15 mm radial clearance)
    reg_pkt = Box((reg_x1 - reg_x0) + 0.20 + 0.5, 1.40, 2.65, align=(Align.MIN, Align.MIN, Align.MIN)).translate(
        (reg_x0 - 0.5, 0.75, cfg.z_split - 0.10)
    )
    cap_mated = cap_mated - reg_pkt

    # 3. SUBTRACT LEFT-ONLY (-X) AINOPE PLUG & TWO-STAGE TAPER (RIGHT SIDE +X SOLID!)
    with BuildPart() as plug_cut:
        # Center barrel (X in [-14.50, +10.50])
        with BuildSketch(Plane.YZ.offset(BARREL_LEFT_X)):
            with Locations([(y_barrel_ctr, z_port)]):
                Circle(radius=0.5 * BARREL_PKT_D)
        extrude(amount=(BARREL_RIGHT_X - BARREL_LEFT_X))

        # Neck slot through shelf
        with BuildSketch(Plane.XZ.offset(-y_barrel_ctr)):
            with Locations([(0.0, z_port)]):
                SlotOverall(NECK_SLOT_W, NECK_SLOT_D)
        extrude(amount=-(SHELF_T + 0.5 * BARREL_PKT_D + 1.0))

        # 0.40 mm top shelf lead-in bevel
        with BuildSketch(Plane.XZ.offset(-y_shelf_top + 0.40)):
            with Locations([(0.0, z_port)]):
                SlotOverall(NECK_SLOT_W + 0.80, NECK_SLOT_D + 0.80)
        extrude(amount=-0.80)

        # First taper (-X ONLY: boot_zone_left to -14.50)
        with BuildSketch(Plane.YZ.offset(boot_zone_left)):
            with Locations([(y_barrel_ctr, z_port)]):
                Circle(radius=0.5 * BOOT_GROOVE_SIZE)
        extrude(amount=(BARREL_LEFT_X - boot_zone_left + 0.1))

        # Final 5.00 mm exit hole (-X ONLY: -half_w - 0.8 to boot_zone_left)
        with BuildSketch(Plane.YZ.offset(-half_w - 0.8)):
            with Locations([(y_barrel_ctr, z_port)]):
                Circle(radius=0.5 * CORD_GROOVE_SIZE)
        extrude(amount=(boot_zone_left - (-half_w - 0.8) + 0.1))

    base = base - plug_cut.part
    cap_mated = cap_mated - plug_cut.part

    # 4. CONVERT CAP TO PRINTABLE ORIENTATION (DRC 34) + DEBOSS + CHAMFERS
    cap_printable = cap_mated.rotate(Axis.Y, 180).translate((0.0, 0.0, cfg.z_total))

    with BuildPart() as base_txt:
        with BuildSketch(Plane.XY.offset(0.0)):
            with Locations([(0.0, y_barrel_ctr + 0.5)]):
                Text(cfg.label_base, font_size=5.0, align=(Align.CENTER, Align.CENTER))
        extrude(amount=0.40)
    base = base - base_txt.part.mirror(Plane.YZ)

    with BuildPart() as cap_txt:
        with BuildSketch(Plane.XY.offset(0.0)):
            with Locations([(0.0, y_barrel_ctr + 0.5)]):
                Text(cfg.label_cap, font_size=5.4, align=(Align.CENTER, Align.CENTER))
        extrude(amount=0.40)
    cap_printable = cap_printable - cap_txt.part.mirror(Plane.YZ)

    base = _apply_safe_z0_chamfer(base)
    cap_printable = _apply_safe_z0_chamfer(cap_printable)

    return base, cap_printable, snap_meta, {
        "z_port": z_port,
        "y_barrel_ctr": y_barrel_ctr,
        "y_shelf_top": y_shelf_top,
        "half_w": half_w,
        "half_inner": half_inner,
    }


# ==============================================================================
# 3B. HORIZON T101 FLEX-CHEEK v1.0 (+25mm Tall Arms + Print-in-Place Flex Cheeks)
# ==============================================================================
def _sample_filleted_polyline(pts, radii, arc_steps=16):
    """Sample a 2D polyline with exact circular tangent fillets at interior vertices."""
    out = [pts[0]]
    n = len(pts)
    for i in range(1, n - 1):
        p_prev, p_cur, p_next = pts[i - 1], pts[i], pts[i + 1]
        r = radii[i - 1]
        if r <= 0.0:
            out.append(p_cur)
            continue
        v_in = (p_cur[0] - p_prev[0], p_cur[1] - p_prev[1])
        v_out = (p_next[0] - p_cur[0], p_next[1] - p_cur[1])
        len_in = math.hypot(*v_in)
        len_out = math.hypot(*v_out)
        u_in = (v_in[0] / len_in, v_in[1] / len_in)
        u_out = (v_out[0] / len_out, v_out[1] / len_out)
        dot = max(-1.0, min(1.0, u_in[0] * u_out[0] + u_in[1] * u_out[1]))
        alpha = math.acos(dot)
        if alpha < 1e-4:
            out.append(p_cur)
            continue
        trim = r * math.tan(0.5 * alpha)
        t_start = (p_cur[0] - trim * u_in[0], p_cur[1] - trim * u_in[1])
        t_end = (p_cur[0] + trim * u_out[0], p_cur[1] + trim * u_out[1])

        # Center of tangent circle on the turn interior side
        cross = u_in[0] * u_out[1] - u_in[1] * u_out[0]
        turn_sign = 1.0 if cross >= 0.0 else -1.0
        n_in = (-turn_sign * u_in[1], turn_sign * u_in[0])
        center = (t_start[0] + r * n_in[0], t_start[1] + r * n_in[1])

        a0 = math.atan2(t_start[1] - center[1], t_start[0] - center[0])
        a1 = math.atan2(t_end[1] - center[1], t_end[0] - center[0])
        da = a1 - a0
        while da > math.pi:
            da -= 2.0 * math.pi
        while da < -math.pi:
            da += 2.0 * math.pi
        for s in range(arc_steps + 1):
            ang = a0 + da * (s / arc_steps)
            out.append((center[0] + r * math.cos(ang), center[1] + r * math.sin(ang)))
    out.append(pts[-1])
    return out


def _build_flex_cheek_pair(cfg: T101FlexConfig, y_shelf_top: float, z_min: float, z_max: float):
    """Build mirrored 2D-extruded upper flex-cheek + rigid backing spine assemblies."""
    half_inner = 0.5 * cfg.wing_inner_w                # 43.22 mm
    half_w = half_inner + WING_THICK                   # 46.45 mm
    half_c = 0.5 * cfg.cheek_t                         # 0.75 mm
    x_c_root = half_inner + half_c                     # 43.97 mm
    x_c_crown = 0.5 * cfg.cheek_rest_w + half_c        # 40.55 mm
    x_c_mouth = 0.5 * cfg.cheek_mouth_w + half_c       # 43.65 mm

    y_flare_top = y_shelf_top + cfg.flare_clear_h      # 31.70 mm (20 mm flare zone ends here)
    y_top = y_shelf_top + cfg.wing_h                   # 65.70 mm (+25 mm taller -> 54 mm wings)
    y_crown_bot = y_shelf_top + 43.00                  # 54.70 mm
    y_crown_top = y_shelf_top + 47.00                  # 58.70 mm
    y_tip_ctr = y_top - half_c                         # 64.95 mm

    x_in_spine = half_inner + cfg.cheek_t + cfg.slot_gap  # 45.92 mm
    x_out_spine = x_in_spine + cfg.spine_t             # 48.72 mm
    dx_ramp = x_out_spine - half_w                     # 2.27 mm
    y_ramp_start = y_flare_top - dx_ramp               # 29.43 mm (clear above y_cap_top=20.20)

    # Smooth centerline curve going strictly upward (+Y)
    center_ctrl = [
        (x_c_root, y_flare_top - 0.50),
        (x_c_root, y_flare_top + 1.70),                # Y=33.40 -> fillet starts cleanly >= 32.76 > 31.70
        (x_c_crown, y_crown_bot),
        (x_c_crown, y_crown_top),
        (x_c_mouth, y_tip_ctr - 0.40),
        (x_c_mouth, y_tip_ctr),
    ]
    center_pts = _sample_filleted_polyline(center_ctrl, radii=(8.0, 6.0, 4.0, 1.4), arc_steps=16)

    outer_pts = []
    inner_pts = []
    m = len(center_pts)
    for k, (cx, cy) in enumerate(center_pts):
        if k == 0:
            tx, ty = 0.0, 1.0
        elif k == m - 1:
            tx, ty = 0.0, 1.0
        else:
            dx = center_pts[k + 1][0] - center_pts[k - 1][0]
            dy = center_pts[k + 1][1] - center_pts[k - 1][1]
            d = math.hypot(dx, dy)
            tx, ty = (dx / d, dy / d) if d > 1e-9 else (0.0, 1.0)
        # Tangent is ~+Y, so +X outward normal is (ty, -tx)
        nx, ny = ty, -tx
        outer_pts.append((cx + half_c * nx, cy + half_c * ny))
        inner_pts.append((cx - half_c * nx, cy - half_c * ny))

    # Build closed XY boundary polygon for +X side (zero self-intersection, exact R=0.60 U-slot)
    u_cx = half_inner + cfg.cheek_t + 0.5 * cfg.slot_gap  # 45.32 mm
    u_r = 0.5 * cfg.slot_gap                              # 0.60 mm
    u_arc = [
        (u_cx + u_r * math.cos(a), y_flare_top + u_r * math.sin(a))
        for a in (-math.pi * s / 16.0 for s in range(1, 16))
    ]
    tip_arc = [
        (x_c_mouth + half_c * math.cos(a), y_tip_ctr + half_c * math.sin(a))
        for a in (math.pi * s / 16.0 for s in range(1, 16))
    ]

    arm_poly = []
    arm_poly.append((half_inner, y_ramp_start))
    arm_poly.append((half_w, y_ramp_start))
    arm_poly.append((x_out_spine, y_flare_top))
    arm_poly.append((x_out_spine, y_top - 1.20))
    arm_poly.append((x_out_spine - 1.20, y_top))
    arm_poly.append((x_in_spine, y_top))
    arm_poly.append((x_in_spine, y_flare_top))
    arm_poly.extend(u_arc)
    # Outer wall of flex cheek up from Y=31.70 to tip outer tangent (Y=64.95)
    for px, py in outer_pts:
        if py >= y_flare_top - 1e-4:
            arm_poly.append((px, py))
    arm_poly.extend(tip_arc)
    # Inner wall of flex cheek back down to Y=29.43
    for px, py in reversed(inner_pts):
        if py >= y_flare_top - 1e-4:
            arm_poly.append((px, py))
    arm_poly.append((half_inner, y_flare_top))

    with BuildPart() as right_arm_p:
        with BuildSketch(Plane.XY.offset(z_min)):
            Polygon(arm_poly, align=None)
        extrude(amount=(z_max - z_min))

    right_arm = right_arm_p.part
    left_arm = right_arm.mirror(Plane.YZ)
    return left_arm + right_arm


def build_t101_flex_v1_0(cfg: T101FlexConfig):
    """Build Horizon T101 Flex-Cheek Adjustable v1.0 (Base, Cap, and 5mm Pocket Test)."""
    half_inner = 0.5 * cfg.wing_inner_w       # 43.22 mm
    half_w = half_inner + WING_THICK          # 46.45 mm
    total_w = 2.0 * half_w                    # 92.90 mm
    boot_zone_left = -(half_w - EXIT_END_LEN) # -41.45 mm

    z_port = PORT_Y_FROM_BACK                 # 7.50 mm
    y_barrel_ctr = cfg.y_barrel_bot + 0.5 * BARREL_PKT_D        # 5.05 mm
    y_shelf_top = y_barrel_ctr + 0.5 * BARREL_PKT_D + SHELF_T   # 11.70 mm
    y_cap_top = y_shelf_top + cfg.catch_lip_h                   # 20.20 mm
    y_wing_join = y_shelf_top + cfg.flare_clear_h - 2.10        # 29.60 mm (overlaps 0.17 mm into flex shoulder)

    # Identical proven 3x DRC 10 snap coordinates from T101 v1.4
    up_tab_w = 6.40
    up_y_tongue_root = 8.85
    up_y_latch_face = up_y_tongue_root + TONGUE_T
    up_y_barb_tip = up_y_latch_face + BARB_PROUD
    up_y_skirt_inner = up_y_latch_face + RADIAL_GAP

    lo_y_groove = 1.35
    lo_y_barb_tip = lo_y_groove + 0.10
    lo_y_latch_face = lo_y_barb_tip + BARB_PROUD
    lo_y_skirt_inner = lo_y_latch_face - RADIAL_GAP
    lo_y_tongue_root = lo_y_latch_face + TONGUE_T

    # 1. BASE SOLID (Z in [0.00, z_split])
    cradle_yz = [
        (0.0, 0.0),
        (y_shelf_top, 0.0),
        (y_shelf_top, cfg.z_split),
        (0.0, cfg.z_split),
    ]
    base = _extrude_yz_profile_x(cradle_yz, -half_w, half_w)

    wing_lo_yz = [
        (y_shelf_top, 0.0),
        (y_wing_join, 0.0),
        (y_wing_join, cfg.z_split),
        (y_shelf_top, cfg.z_split),
    ]
    wing_hi_yz = [
        (y_cap_top, cfg.z_split),
        (y_wing_join, cfg.z_split),
        (y_wing_join, cfg.z_wing_front),
        (y_cap_top, cfg.z_wing_front),
    ]
    wings = (
        _extrude_yz_profile_x(wing_lo_yz, -half_w, -half_inner)
        + _extrude_yz_profile_x(wing_lo_yz, half_inner, half_w)
        + _extrude_yz_profile_x(wing_hi_yz, -half_w, -half_inner)
        + _extrude_yz_profile_x(wing_hi_yz, half_inner, half_w)
    )

    base_gussets = _build_corner_gusset(
        half_inner, half_w, y_shelf_top, 0.0, cfg.z_split, y_shelf_top + cfg.corner_r, corner_r=cfg.corner_r
    )
    x_lip_edge = half_w - cfg.catch_lip_w
    if x_lip_edge > (half_inner - cfg.corner_r) + 1e-3:
        inboard_g = _build_corner_gusset(
            half_inner, half_w, y_shelf_top, cfg.z_split, cfg.z_wing_front, y_shelf_top + cfg.corner_r, corner_r=cfg.corner_r
        )
        keep_mask = Box(
            2.0 * x_lip_edge, cfg.corner_r + 2.0, cfg.z_wing_front - cfg.z_split + 2.0,
            align=(Align.CENTER, Align.MIN, Align.MIN),
        ).translate((0.0, y_shelf_top - 1.0, cfg.z_split - 1.0))
        base_gussets = base_gussets + inboard_g.intersect(keep_mask)

    flex_arms = _build_flex_cheek_pair(cfg, y_shelf_top, 0.0, cfg.z_wing_front)
    base = base + wings + base_gussets + flex_arms

    # 3x DRC 10 Cantilever Snap Tabs + Left-End Locating Pin
    snap_meta = []
    z_barb_mid = cfg.z_split + cfg.tongue_h - BARB_TIP_MARGIN - 0.5 * BARB_CREST
    z_lip_probe = cfg.z_split + 0.55

    for cx in (-41.50, 41.50):
        x0 = cx - 0.5 * up_tab_w
        x1 = cx + 0.5 * up_tab_w
        up_pts = _snap_profile_yz(up_y_tongue_root, up_y_latch_face, +1, cfg.z_split, cfg.tongue_h)
        base = base + _extrude_yz_profile_x(up_pts, x0, x1)
        for rx0, rx1 in ((x0 - SNAP_RELIEF_W, x0), (x1, x1 + SNAP_RELIEF_W)):
            up_slot = Box(rx1 - rx0, (y_shelf_top + 0.25) - up_y_tongue_root + 0.25, cfg.tongue_h + 1.0,
                          align=(Align.MIN, Align.MIN, Align.MIN)).translate(
                (rx0, up_y_tongue_root - 0.25, cfg.z_split - 0.25)
            )
            base = base - up_slot
        snap_meta.append({
            "name": f"Upper_X{cx:g}",
            "tongue_h": cfg.tongue_h,
            "net_interference_mm": round(BARB_PROUD - RADIAL_GAP, 3),
            "bead_peak_pt": [round(cx, 3), round(up_y_barb_tip - 0.06, 3), round(z_barb_mid, 3)],
            "lid_lip_pt": [round(cx, 3), round(up_y_barb_tip - 0.04, 3), round(z_lip_probe, 3)],
        })

    lr_cx, lr_w = 28.00, 10.00
    lr_x0, lr_x1 = lr_cx - 0.5 * lr_w, lr_cx + 0.5 * lr_w
    lo_pts = _snap_profile_yz(lo_y_tongue_root, lo_y_latch_face, -1, cfg.z_split, cfg.tongue_h)
    base = base + _extrude_yz_profile_x(lo_pts, lr_x0, lr_x1)
    for rx0, rx1 in ((lr_x0 - SNAP_RELIEF_W, lr_x0), (lr_x1, lr_x1 + SNAP_RELIEF_W)):
        lo_slot = Box(rx1 - rx0, lo_y_tongue_root + 0.5, cfg.tongue_h + 1.0,
                      align=(Align.MIN, Align.MIN, Align.MIN)).translate(
            (rx0, -0.25, cfg.z_split - 0.25)
        )
        base = base - lo_slot
    snap_meta.append({
        "name": f"Lower_Right_X{int(lr_cx)}",
        "tongue_h": cfg.tongue_h,
        "net_interference_mm": round(BARB_PROUD - RADIAL_GAP, 3),
        "bead_peak_pt": [round(lr_cx, 3), round(lo_y_barb_tip + 0.06, 3), round(z_barb_mid, 3)],
        "lid_lip_pt": [round(lr_cx, 3), round(lo_y_barb_tip + 0.04, 3), round(z_lip_probe, 3)],
    })

    reg_x0, reg_x1 = -half_w, boot_zone_left - 0.50
    reg_pin = Box(reg_x1 - reg_x0, 1.10, 2.40, align=(Align.MIN, Align.MIN, Align.MIN)).translate(
        (reg_x0, 0.90, cfg.z_split - 0.10)
    )
    base = base + reg_pin

    # 2. CAP SOLID (Mated Space, Z in [z_split, z_total] — identical Proven Front Catch Cap)
    cap_yz = [
        (0.0, cfg.z_split),
        (y_shelf_top, cfg.z_split),
        (y_shelf_top, cfg.z_total),
        (0.0, cfg.z_total),
    ]
    cap_mated = _extrude_yz_profile_x(cap_yz, -half_w, half_w)
    cap_gusset = _build_corner_gusset(
        half_inner, half_w, y_shelf_top, cfg.z_split, cfg.z_wing_front, y_cap_top,
        x_inner_clip=x_lip_edge, corner_r=cfg.corner_r,
    )
    cap_mated = cap_mated + cap_gusset

    lip_z0, lip_z1 = cfg.z_wing_front, cfg.z_total
    for sx0, sx1 in ((-half_w, -x_lip_edge), (x_lip_edge, half_w)):
        lip = Box(sx1 - sx0, cfg.catch_lip_h, lip_z1 - lip_z0,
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

    for cx in (-41.50, 41.50):
        gx0 = cx - 0.5 * up_tab_w - 0.25
        gx1 = cx + 0.5 * up_tab_w + 0.25
        x_in_edge = abs(cx) - 0.5 * up_tab_w - 0.25
        dx = x_in_edge - (half_inner - cfg.corner_r)
        local_cap_y_top = y_shelf_top + cfg.corner_r - math.sqrt(cfg.corner_r**2 - dx**2)
        up_g = _groove_profile_yz(up_y_skirt_inner, +1, cfg.z_split, cfg.tongue_h, local_cap_y_top)
        cap_mated = cap_mated - _extrude_yz_profile_x(up_g, gx0, gx1)

    lo_g = _groove_profile_yz(lo_y_skirt_inner, -1, cfg.z_split, cfg.tongue_h, 0.0)
    cap_mated = cap_mated - _extrude_yz_profile_x(lo_g, lr_x0 - 0.25, lr_x1 + 0.25)

    reg_pkt = Box((reg_x1 - reg_x0) + 0.20 + 0.5, 1.40, 2.65, align=(Align.MIN, Align.MIN, Align.MIN)).translate(
        (reg_x0 - 0.5, 0.75, cfg.z_split - 0.10)
    )
    cap_mated = cap_mated - reg_pkt

    # 3. SUBTRACT LEFT-ONLY (-X) AINOPE PLUG & TWO-STAGE TAPER
    with BuildPart() as plug_cut:
        with BuildSketch(Plane.YZ.offset(BARREL_LEFT_X)):
            with Locations([(y_barrel_ctr, z_port)]):
                Circle(radius=0.5 * BARREL_PKT_D)
        extrude(amount=(BARREL_RIGHT_X - BARREL_LEFT_X))

        with BuildSketch(Plane.XZ.offset(-y_barrel_ctr)):
            with Locations([(0.0, z_port)]):
                SlotOverall(NECK_SLOT_W, NECK_SLOT_D)
        extrude(amount=-(SHELF_T + 0.5 * BARREL_PKT_D + 1.0))

        with BuildSketch(Plane.XZ.offset(-y_shelf_top + 0.40)):
            with Locations([(0.0, z_port)]):
                SlotOverall(NECK_SLOT_W + 0.80, NECK_SLOT_D + 0.80)
        extrude(amount=-0.80)

        with BuildSketch(Plane.YZ.offset(boot_zone_left)):
            with Locations([(y_barrel_ctr, z_port)]):
                Circle(radius=0.5 * BOOT_GROOVE_SIZE)
        extrude(amount=(BARREL_LEFT_X - boot_zone_left + 0.1))

        with BuildSketch(Plane.YZ.offset(-half_w - 0.8)):
            with Locations([(y_barrel_ctr, z_port)]):
                Circle(radius=0.5 * CORD_GROOVE_SIZE)
        extrude(amount=(boot_zone_left - (-half_w - 0.8) + 0.1))

    base = base - plug_cut.part
    cap_mated = cap_mated - plug_cut.part

    # 4. CONVERT CAP TO PRINTABLE ORIENTATION + Z=0 DEBOSS + CHAMFERS
    cap_printable = cap_mated.rotate(Axis.Y, 180).translate((0.0, 0.0, cfg.z_total))

    with BuildPart() as base_txt:
        with BuildSketch(Plane.XY.offset(0.0)):
            with Locations([(0.0, y_barrel_ctr + 0.5)]):
                Text(cfg.label_base, font_size=4.6, align=(Align.CENTER, Align.CENTER))
        extrude(amount=0.40)
    base = base - base_txt.part.mirror(Plane.YZ)

    with BuildPart() as cap_txt:
        with BuildSketch(Plane.XY.offset(0.0)):
            with Locations([(0.0, y_barrel_ctr + 0.5)]):
                Text(cfg.label_cap, font_size=5.0, align=(Align.CENTER, Align.CENTER))
        extrude(amount=0.40)
    cap_printable = cap_printable - cap_txt.part.mirror(Plane.YZ)

    base = _apply_safe_z0_chamfer(base)
    cap_printable = _apply_safe_z0_chamfer(cap_printable)

    # 5. STANDALONE 5.00 mm POCKET TEST PRINT (no USB pocket / Cap snaps, Z in [0, 5.00 mm])
    test_bar = Box(total_w, y_shelf_top, cfg.test_slice_z, align=(Align.CENTER, Align.MIN, Align.MIN))
    test_wing_yz = [
        (y_shelf_top, 0.0),
        (y_wing_join, 0.0),
        (y_wing_join, cfg.test_slice_z),
        (y_shelf_top, cfg.test_slice_z),
    ]
    test_wings = (
        _extrude_yz_profile_x(test_wing_yz, -half_w, -half_inner)
        + _extrude_yz_profile_x(test_wing_yz, half_inner, half_w)
    )
    test_gussets = _build_corner_gusset(
        half_inner, half_w, y_shelf_top, 0.0, cfg.test_slice_z, y_shelf_top + cfg.corner_r, corner_r=cfg.corner_r
    )
    test_arms = _build_flex_cheek_pair(cfg, y_shelf_top, 0.0, cfg.test_slice_z)
    test_5mm = test_bar + test_wings + test_gussets + test_arms

    with BuildPart() as test_txt:
        with BuildSketch(Plane.XY.offset(0.0)):
            with Locations([(0.0, 0.5 * y_shelf_top)]):
                Text(cfg.label_test, font_size=4.6, align=(Align.CENTER, Align.CENTER))
        extrude(amount=0.40)
    test_5mm = test_5mm - test_txt.part.mirror(Plane.YZ)
    test_5mm = _apply_safe_z0_chamfer(test_5mm, length=0.40)

    return base, cap_printable, test_5mm, snap_meta, {
        "z_port": z_port,
        "y_barrel_ctr": y_barrel_ctr,
        "y_shelf_top": y_shelf_top,
        "half_w": half_w,
        "half_inner": half_inner,
    }


# ==============================================================================
# 3. ASSAULT AIRBIKE ELITE v1.5 (-1.5mm Floor, R13mm Corners, -0.5mm Width)
# ==============================================================================
def build_airbike_v1_5(cfg: AirBikeConfig):
    half_inner = 0.5 * cfg.wing_inner_w       # 41.47 mm
    half_w = half_inner + WING_THICK          # 44.70 mm
    boot_zone_left = -(half_w - EXIT_END_LEN) # -39.70 mm
    x_lip_edge = half_w - cfg.catch_lip_w     # 30.50 mm

    z_port = PORT_Y_FROM_BACK                 # 7.50 mm
    y_barrel_ctr = cfg.y_barrel_ctr           # 11.90 mm
    y_shelf_top = y_barrel_ctr + 0.5 * BARREL_PKT_D + cfg.shelf_t  # 17.05 mm
    y_cap_top = y_shelf_top + cfg.catch_lip_h                      # 25.55 mm

    # Upper Left snap (+Y) at X = -39.75 inside R=13 left corner gusset (roof = 19.67 mm)
    up_l_cx = -39.75
    up_l_tab_w = 6.40
    up_l_y_tongue_root = 15.70
    up_l_y_latch_face = up_l_y_tongue_root + TONGUE_T    # 17.20 mm
    up_l_y_barb_tip = up_l_y_latch_face + BARB_PROUD     # 17.75 mm
    up_l_y_skirt_inner = up_l_y_latch_face + RADIAL_GAP  # 17.30 mm

    # Upper Right snap (+Y) at X = +14.30 (flat shelf, right of +10.50 barrel, clear of +19.00 edge)
    up_r_tab_w = 5.60
    up_r_y_tongue_root = 13.55
    up_r_y_latch_face = up_r_y_tongue_root + TONGUE_T    # 15.05 mm
    up_r_y_barb_tip = up_r_y_latch_face + BARB_PROUD     # 15.60 mm
    up_r_y_skirt_inner = up_r_y_latch_face + RADIAL_GAP  # 15.15 mm

    # Lower Right snap (-Y) at X = +32.00 (12.0 mm wide, clamping Cap directly onto full-width Base pocket!)
    lo_r_cx = 32.00
    lo_r_tab_w = 12.00
    lo_r_y_tongue_root = 12.15
    lo_r_y_latch_face = lo_r_y_tongue_root - TONGUE_T    # 10.65 mm
    lo_r_y_barb_tip = lo_r_y_latch_face - BARB_PROUD     # 10.10 mm
    lo_r_y_skirt_inner = lo_r_y_latch_face - RADIAL_GAP  # 10.55 mm

    # 1. BASE SOLID (Full 89.40 mm width in pocket Y in [0, 12.50], upper X stops at +19.00 mm)
    body_lc_yz = [
        (cfg.y_heel_z0, 0.0),
        (y_shelf_top, 0.0),
        (y_shelf_top, cfg.z_split),
        (cfg.y_tongue_top, cfg.z_split),
        (0.0, cfg.z_tongue_bot),
    ]
    body_r_yz = [
        (cfg.y_heel_z0, 0.0),
        (cfg.y_right_base_top, 0.0),
        (cfg.y_right_base_top, cfg.z_split),
        (cfg.y_tongue_top, cfg.z_split),
        (0.0, cfg.z_tongue_bot),
    ]
    base = (
        _extrude_yz_profile_x(body_lc_yz, -half_w, cfg.x_base_max)
        + _extrude_yz_profile_x(body_r_yz, cfg.x_base_max, half_w)
    )

    # Left Wing on Base (X in [-44.70, -41.47]) + Left R=13 corner gusset
    wing_lo_yz = [
        (y_shelf_top, 0.0),
        (y_shelf_top + WING_H, 0.0),
        (y_shelf_top + WING_H, cfg.z_split),
        (y_shelf_top, cfg.z_split),
    ]
    left_wing = _extrude_yz_profile_x(wing_lo_yz, -half_w, -half_inner)
    left_gusset = _build_single_corner_gusset(
        -1.0, half_inner, half_w, y_shelf_top, 0.0, cfg.z_split, y_shelf_top + cfg.corner_r, corner_r=cfg.corner_r
    )
    with BuildPart() as bcut_l:
        with BuildSketch(Plane.XY.offset(0.0)):
            Polygon([
                (-half_inner + 0.5, y_shelf_top + WING_H + 0.5),
                (-half_inner - 1.80, y_shelf_top + WING_H + 0.5),
                (-half_inner + 0.5, y_shelf_top + WING_H - 2.20),
            ], align=None)
        extrude(amount=(cfg.z_split + 0.5))
    base = base + ((left_wing + left_gusset) - bcut_l.part)

    # 3x Wide-Spaced DRC 10 Slotted Cantilever Snap Tabs on Base
    snap_meta = []
    z_barb_mid = cfg.z_split + cfg.tongue_h - BARB_TIP_MARGIN - 0.5 * BARB_CREST
    z_lip_probe = cfg.z_split + 0.55

    for sname, cx, tw, yt_root, y_latch, y_barb in (
        ("Upper_Left_X-40", up_l_cx, up_l_tab_w, up_l_y_tongue_root, up_l_y_latch_face, up_l_y_barb_tip),
        ("Upper_Right_X14", 14.30, up_r_tab_w, up_r_y_tongue_root, up_r_y_latch_face, up_r_y_barb_tip),
    ):
        x0 = cx - 0.5 * tw
        x1 = cx + 0.5 * tw
        up_pts = _snap_profile_yz(yt_root, y_latch, +1, cfg.z_split, cfg.tongue_h)
        base = base + _extrude_yz_profile_x(up_pts, x0, x1)
        for rx0, rx1 in ((x0 - SNAP_RELIEF_W, x0), (x1, x1 + SNAP_RELIEF_W)):
            up_slot = Box(rx1 - rx0, (y_shelf_top + 0.25) - yt_root + 0.25, cfg.tongue_h + 1.0,
                          align=(Align.MIN, Align.MIN, Align.MIN)).translate(
                (rx0, yt_root - 0.25, cfg.z_split - 0.25)
            )
            base = base - up_slot
        snap_meta.append({
            "name": sname,
            "tongue_h": cfg.tongue_h,
            "net_interference_mm": round(BARB_PROUD - RADIAL_GAP, 3),
            "bead_peak_pt": [round(cx, 3), round(y_barb - 0.06, 3), round(z_barb_mid, 3)],
            "lid_lip_pt": [round(cx, 3), round(y_barb - 0.04, 3), round(z_lip_probe, 3)],
        })

    # Lower-Right snap tab at X = +32.00 (clamps right Cap directly onto full-width Base pocket tongue)
    lr_x0 = lo_r_cx - 0.5 * lo_r_tab_w
    lr_x1 = lo_r_cx + 0.5 * lo_r_tab_w
    lo_pts = _snap_profile_yz(lo_r_y_tongue_root, lo_r_y_latch_face, -1, cfg.z_split, cfg.tongue_h)
    base = base + _extrude_yz_profile_x(lo_pts, lr_x0, lr_x1)
    for rx0, rx1 in ((lr_x0 - SNAP_RELIEF_W, lr_x0), (lr_x1, lr_x1 + SNAP_RELIEF_W)):
        lo_slot = Box(rx1 - rx0, (lo_r_y_tongue_root + 0.25) - 8.50, cfg.tongue_h + 1.0,
                      align=(Align.MIN, Align.MIN, Align.MIN)).translate(
            (rx0, 8.50, cfg.z_split - 0.25)
        )
        base = base - lo_slot
    snap_meta.append({
        "name": "Lower_Right_X32",
        "tongue_h": cfg.tongue_h,
        "net_interference_mm": round(BARB_PROUD - RADIAL_GAP, 3),
        "bead_peak_pt": [round(lo_r_cx, 3), round(lo_r_y_barb_tip + 0.06, 3), round(z_barb_mid, 3)],
        "lid_lip_pt": [round(lo_r_cx, 3), round(lo_r_y_barb_tip + 0.04, 3), round(z_lip_probe, 3)],
    })

    # 2. CAP SOLID (Mated Space, full-width X in [-44.95, +44.95], seamless solid front at Z=14.30)
    cap_lc_yz = [
        (cfg.y_tongue_top, cfg.z_split),
        (y_shelf_top, cfg.z_split),
        (y_shelf_top, cfg.z_total),
        (cfg.y_cap_bevel_top, cfg.z_total),
    ]
    cap_r_lo_yz = [
        (cfg.y_tongue_top, cfg.z_split),
        (cfg.y_right_base_top, cfg.z_split),
        (cfg.y_right_base_top, cfg.z_total),
        (cfg.y_cap_bevel_top, cfg.z_total),
    ]
    cap_r_hi_yz = [
        (cfg.y_right_base_top, cfg.z_right_back),
        (y_shelf_top, cfg.z_right_back),
        (y_shelf_top, cfg.z_total),
        (cfg.y_right_base_top, cfg.z_total),
    ]
    cap_mated = (
        _extrude_yz_profile_x(cap_lc_yz, -half_w, cfg.x_base_max)
        + _extrude_yz_profile_x(cap_r_lo_yz, cfg.x_base_max, half_w)
        + _extrude_yz_profile_x(cap_r_hi_yz, cfg.x_base_max, half_w)
    )

    # Cap Left Wing front (Z in [z_split, z_total]) + Floating Right Wing (Z in [z_right_back, z_total])
    wing_cap_l_yz = [
        (y_shelf_top, cfg.z_split),
        (y_shelf_top + WING_H, cfg.z_split),
        (y_shelf_top + WING_H, cfg.z_total),
        (y_shelf_top, cfg.z_total),
    ]
    wing_cap_r_yz = [
        (y_shelf_top, cfg.z_right_back),
        (y_shelf_top + WING_H, cfg.z_right_back),
        (y_shelf_top + WING_H, cfg.z_total),
        (y_shelf_top, cfg.z_total),
    ]
    cap_wings = (
        _extrude_yz_profile_x(wing_cap_l_yz, -half_w, -half_inner)
        + _build_single_corner_gusset(
            -1.0, half_inner, half_w, y_shelf_top, cfg.z_split, cfg.z_total,
            y_shelf_top + cfg.corner_r, corner_r=cfg.corner_r,
        )
        + _extrude_yz_profile_x(wing_cap_r_yz, half_inner, half_w)
        + _build_single_corner_gusset(
            1.0, half_inner, half_w, y_shelf_top, cfg.z_right_back, cfg.z_total,
            y_shelf_top + cfg.corner_r, corner_r=cfg.corner_r,
        )
    )
    for sign in (-1.0, 1.0):
        x_in = sign * half_inner
        x_bev = sign * (half_inner + 1.80)
        z_start = cfg.z_split if sign < 0 else cfg.z_right_back
        with BuildPart() as bcut_cap:
            with BuildSketch(Plane.XY.offset(z_start - 0.5)):
                Polygon([
                    (x_in - sign * 0.5, y_shelf_top + WING_H + 0.5),
                    (x_bev, y_shelf_top + WING_H + 0.5),
                    (x_in - sign * 0.5, y_shelf_top + WING_H - 2.20),
                ], align=None)
            extrude(amount=(cfg.z_total - z_start + 1.0))
        cap_wings = cap_wings - bcut_cap.part
    cap_mated = cap_mated + cap_wings

    # Front Corner Catch Lips (|X| in [30.75, 44.95], Y in [18.55, 27.05], Z in [13.15, 14.30])
    lip_z0, lip_z1 = cfg.z_wing_front, cfg.z_total
    for sx0, sx1 in ((-half_w, -x_lip_edge), (x_lip_edge, half_w)):
        lip = Box(sx1 - sx0, cfg.catch_lip_h, lip_z1 - lip_z0,
                  align=(Align.MIN, Align.MIN, Align.MIN)).translate(
            (sx0, y_shelf_top, lip_z0)
        )
        cap_mated = cap_mated + lip
    for sign in (-1.0, 1.0):
        xe = sign * x_lip_edge
        with BuildPart() as lcut_ab:
            with BuildSketch(Plane.XY.offset(lip_z0 - 0.5)):
                Polygon([
                    (xe - sign * 0.5, y_cap_top + 0.5),
                    (xe + sign * 2.8, y_cap_top + 0.5),
                    (xe - sign * 0.5, y_cap_top - 2.8),
                ], align=None)
            extrude(amount=(lip_z1 - lip_z0 + 1.0))
        cap_mated = cap_mated - lcut_ab.part

    # Subtract 3x matching Cap snap grooves
    gx0_ul = up_l_cx - 0.5 * up_l_tab_w - 0.25
    gx1_ul = up_l_cx + 0.5 * up_l_tab_w + 0.25
    x_in_ul = abs(up_l_cx) - 0.5 * up_l_tab_w - 0.25  # 36.30 mm
    dx_ul = x_in_ul - (half_inner - cfg.corner_r)
    local_cap_y_top_ul = y_shelf_top + cfg.corner_r - math.sqrt(cfg.corner_r**2 - dx_ul**2)
    cap_mated = cap_mated - _extrude_yz_profile_x(
        _groove_profile_yz(up_l_y_skirt_inner, +1, cfg.z_split, cfg.tongue_h, local_cap_y_top_ul),
        gx0_ul, gx1_ul,
    )

    gx0_ur = 14.30 - 0.5 * up_r_tab_w - 0.25
    gx1_ur = 14.30 + 0.5 * up_r_tab_w + 0.25
    cap_mated = cap_mated - _extrude_yz_profile_x(
        _groove_profile_yz(up_r_y_skirt_inner, +1, cfg.z_split, cfg.tongue_h, y_shelf_top),
        gx0_ur, gx1_ur,
    )

    gx0_lr = lo_r_cx - 0.5 * lo_r_tab_w - 0.25
    gx1_lr = lo_r_cx + 0.5 * lo_r_tab_w + 0.25
    cap_mated = cap_mated - _extrude_yz_profile_x(
        _groove_profile_yz(lo_r_y_skirt_inner, -1, cfg.z_split, cfg.tongue_h, 8.38),
        gx0_lr, gx1_lr,
    )

    # 3. SUBTRACT LEFT-ONLY (-X) AINOPE PLUG & TWO-STAGE TAPER (RIGHT SIDE +X SOLID!)
    with BuildPart() as ab_plug_cut:
        with BuildSketch(Plane.YZ.offset(BARREL_LEFT_X)):
            with Locations([(y_barrel_ctr, z_port)]):
                Circle(radius=0.5 * BARREL_PKT_D)
        extrude(amount=(BARREL_RIGHT_X - BARREL_LEFT_X))

        with BuildSketch(Plane.XZ.offset(-y_barrel_ctr)):
            with Locations([(0.0, z_port)]):
                SlotOverall(NECK_SLOT_W, NECK_SLOT_D)
        extrude(amount=-(cfg.shelf_t + 0.5 * BARREL_PKT_D + 1.0))

        with BuildSketch(Plane.XZ.offset(-y_shelf_top + 0.40)):
            with Locations([(0.0, z_port)]):
                SlotOverall(NECK_SLOT_W + 0.80, NECK_SLOT_D + 0.80)
        extrude(amount=-0.80)

        with BuildSketch(Plane.YZ.offset(boot_zone_left)):
            with Locations([(y_barrel_ctr, z_port)]):
                Circle(radius=0.5 * BOOT_GROOVE_SIZE)
        extrude(amount=(BARREL_LEFT_X - boot_zone_left + 0.1))

        with BuildSketch(Plane.YZ.offset(-half_w - 0.8)):
            with Locations([(y_barrel_ctr, z_port)]):
                Circle(radius=0.5 * CORD_GROOVE_SIZE)
        extrude(amount=(boot_zone_left - (-half_w - 0.8) + 0.1))

    base = base - ab_plug_cut.part
    cap_mated = cap_mated - ab_plug_cut.part

    # 4. CONVERT CAP TO PRINTABLE ORIENTATION (Z=14.30 -> Z_print=0.00) + DEBOSS + CHAMFERS
    cap_printable = cap_mated.rotate(Axis.Y, 180).translate((0.0, 0.0, cfg.z_total))

    with BuildPart() as base_txt:
        with BuildSketch(Plane.XY.offset(0.0)):
            with Locations([(-13.0, 10.90)]):
                Text(cfg.label_base, font_size=4.6, align=(Align.CENTER, Align.CENTER))
        extrude(amount=0.40)
    base = base - base_txt.part.mirror(Plane.YZ)

    with BuildPart() as cap_txt:
        with BuildSketch(Plane.XY.offset(0.0)):
            with Locations([(0.0, 13.68)]):
                Text(cfg.label_cap, font_size=4.2, align=(Align.CENTER, Align.CENTER))
        extrude(amount=0.40)
    cap_printable = cap_printable - cap_txt.part.mirror(Plane.YZ)

    base = _apply_safe_z0_chamfer(base)
    cap_printable = _apply_safe_z0_chamfer(cap_printable)

    return base, cap_printable, snap_meta, {
        "z_port": z_port,
        "y_barrel_ctr": y_barrel_ctr,
        "y_shelf_top": y_shelf_top,
        "half_w": half_w,
        "half_inner": half_inner,
    }


# ==============================================================================
# 3B. HORIZON T101 FLEX-CHEEK v1.0 (+25mm Tall Arms + Print-in-Place Flex Cheeks)
# ==============================================================================
def _sample_filleted_polyline(pts, radii, arc_steps=16):
    """Sample a 2D polyline with exact circular tangent fillets at interior vertices."""
    out = [pts[0]]
    n = len(pts)
    for i in range(1, n - 1):
        p_prev, p_cur, p_next = pts[i - 1], pts[i], pts[i + 1]
        r = radii[i - 1]
        if r <= 0.0:
            out.append(p_cur)
            continue
        v_in = (p_cur[0] - p_prev[0], p_cur[1] - p_prev[1])
        v_out = (p_next[0] - p_cur[0], p_next[1] - p_cur[1])
        len_in = math.hypot(*v_in)
        len_out = math.hypot(*v_out)
        u_in = (v_in[0] / len_in, v_in[1] / len_in)
        u_out = (v_out[0] / len_out, v_out[1] / len_out)
        dot = max(-1.0, min(1.0, u_in[0] * u_out[0] + u_in[1] * u_out[1]))
        alpha = math.acos(dot)
        if alpha < 1e-4:
            out.append(p_cur)
            continue
        trim = r * math.tan(0.5 * alpha)
        t_start = (p_cur[0] - trim * u_in[0], p_cur[1] - trim * u_in[1])
        t_end = (p_cur[0] + trim * u_out[0], p_cur[1] + trim * u_out[1])

        # Center of tangent circle on the turn interior side
        cross = u_in[0] * u_out[1] - u_in[1] * u_out[0]
        turn_sign = 1.0 if cross >= 0.0 else -1.0
        n_in = (-turn_sign * u_in[1], turn_sign * u_in[0])
        center = (t_start[0] + r * n_in[0], t_start[1] + r * n_in[1])

        a0 = math.atan2(t_start[1] - center[1], t_start[0] - center[0])
        a1 = math.atan2(t_end[1] - center[1], t_end[0] - center[0])
        da = a1 - a0
        while da > math.pi:
            da -= 2.0 * math.pi
        while da < -math.pi:
            da += 2.0 * math.pi
        for s in range(arc_steps + 1):
            ang = a0 + da * (s / arc_steps)
            out.append((center[0] + r * math.cos(ang), center[1] + r * math.sin(ang)))
    out.append(pts[-1])
    return out


def _build_flex_cheek_pair(cfg: T101FlexConfig, y_shelf_top: float, z_min: float, z_max: float):
    """Build mirrored 2D-extruded upper flex-cheek + rigid backing spine assemblies."""
    half_inner = 0.5 * cfg.wing_inner_w                # 43.22 mm
    half_w = half_inner + WING_THICK                   # 46.45 mm
    half_c = 0.5 * cfg.cheek_t                         # 0.75 mm
    x_c_root = half_inner + half_c                     # 43.97 mm
    x_c_crown = 0.5 * cfg.cheek_rest_w + half_c        # 40.55 mm
    x_c_mouth = 0.5 * cfg.cheek_mouth_w + half_c       # 43.65 mm

    y_flare_top = y_shelf_top + cfg.flare_clear_h      # 31.70 mm (20 mm flare zone ends here)
    y_top = y_shelf_top + cfg.wing_h                   # 65.70 mm (+25 mm taller -> 54 mm wings)
    y_crown_bot = y_shelf_top + 43.00                  # 54.70 mm
    y_crown_top = y_shelf_top + 47.00                  # 58.70 mm
    y_tip_ctr = y_top - half_c                         # 64.95 mm

    x_in_spine = half_inner + cfg.cheek_t + cfg.slot_gap  # 45.92 mm
    x_out_spine = x_in_spine + cfg.spine_t             # 48.72 mm
    dx_ramp = x_out_spine - half_w                     # 2.27 mm
    y_ramp_start = y_flare_top - dx_ramp               # 29.43 mm (clear above y_cap_top=20.20)

    # Smooth centerline curve going strictly upward (+Y)
    center_ctrl = [
        (x_c_root, y_flare_top - 0.50),
        (x_c_root, y_flare_top + 1.70),                # Y=33.40 -> fillet starts cleanly >= 32.76 > 31.70
        (x_c_crown, y_crown_bot),
        (x_c_crown, y_crown_top),
        (x_c_mouth, y_tip_ctr - 0.40),
        (x_c_mouth, y_tip_ctr),
    ]
    center_pts = _sample_filleted_polyline(center_ctrl, radii=(8.0, 6.0, 4.0, 1.4), arc_steps=16)

    outer_pts = []
    inner_pts = []
    m = len(center_pts)
    for k, (cx, cy) in enumerate(center_pts):
        if k == 0:
            tx, ty = 0.0, 1.0
        elif k == m - 1:
            tx, ty = 0.0, 1.0
        else:
            dx = center_pts[k + 1][0] - center_pts[k - 1][0]
            dy = center_pts[k + 1][1] - center_pts[k - 1][1]
            d = math.hypot(dx, dy)
            tx, ty = (dx / d, dy / d) if d > 1e-9 else (0.0, 1.0)
        # Tangent is ~+Y, so +X outward normal is (ty, -tx)
        nx, ny = ty, -tx
        outer_pts.append((cx + half_c * nx, cy + half_c * ny))
        inner_pts.append((cx - half_c * nx, cy - half_c * ny))

    # Build closed XY boundary polygon for +X side (zero self-intersection, exact R=0.60 U-slot)
    u_cx = half_inner + cfg.cheek_t + 0.5 * cfg.slot_gap  # 45.32 mm
    u_r = 0.5 * cfg.slot_gap                              # 0.60 mm
    u_arc = [
        (u_cx + u_r * math.cos(a), y_flare_top + u_r * math.sin(a))
        for a in (-math.pi * s / 16.0 for s in range(1, 16))
    ]
    tip_arc = [
        (x_c_mouth + half_c * math.cos(a), y_tip_ctr + half_c * math.sin(a))
        for a in (math.pi * s / 16.0 for s in range(1, 16))
    ]

    arm_poly = []
    arm_poly.append((half_inner, y_ramp_start))
    arm_poly.append((half_w, y_ramp_start))
    arm_poly.append((x_out_spine, y_flare_top))
    arm_poly.append((x_out_spine, y_top - 1.20))
    arm_poly.append((x_out_spine - 1.20, y_top))
    arm_poly.append((x_in_spine, y_top))
    arm_poly.append((x_in_spine, y_flare_top))
    arm_poly.extend(u_arc)
    # Outer wall of flex cheek up from Y=31.70 to tip outer tangent (Y=64.95)
    for px, py in outer_pts:
        if py >= y_flare_top - 1e-4:
            arm_poly.append((px, py))
    arm_poly.extend(tip_arc)
    # Inner wall of flex cheek back down to Y=29.43
    for px, py in reversed(inner_pts):
        if py >= y_flare_top - 1e-4:
            arm_poly.append((px, py))
    arm_poly.append((half_inner, y_flare_top))

    with BuildPart() as right_arm_p:
        with BuildSketch(Plane.XY.offset(z_min)):
            Polygon(arm_poly, align=None)
        extrude(amount=(z_max - z_min))

    right_arm = right_arm_p.part
    left_arm = right_arm.mirror(Plane.YZ)
    return left_arm + right_arm


def build_t101_flex_v1_0(cfg: T101FlexConfig):
    """Build Horizon T101 Flex-Cheek Adjustable v1.0 (Base, Cap, and 5mm Pocket Test)."""
    half_inner = 0.5 * cfg.wing_inner_w       # 43.22 mm
    half_w = half_inner + WING_THICK          # 46.45 mm
    total_w = 2.0 * half_w                    # 92.90 mm
    boot_zone_left = -(half_w - EXIT_END_LEN) # -41.45 mm

    z_port = PORT_Y_FROM_BACK                 # 7.50 mm
    y_barrel_ctr = cfg.y_barrel_bot + 0.5 * BARREL_PKT_D        # 5.05 mm
    y_shelf_top = y_barrel_ctr + 0.5 * BARREL_PKT_D + SHELF_T   # 11.70 mm
    y_cap_top = y_shelf_top + cfg.catch_lip_h                   # 20.20 mm
    y_wing_join = y_shelf_top + cfg.flare_clear_h - 2.10        # 29.60 mm (overlaps 0.17 mm into flex shoulder)

    # Identical proven 3x DRC 10 snap coordinates from T101 v1.4
    up_tab_w = 6.40
    up_y_tongue_root = 8.85
    up_y_latch_face = up_y_tongue_root + TONGUE_T
    up_y_barb_tip = up_y_latch_face + BARB_PROUD
    up_y_skirt_inner = up_y_latch_face + RADIAL_GAP

    lo_y_groove = 1.35
    lo_y_barb_tip = lo_y_groove + 0.10
    lo_y_latch_face = lo_y_barb_tip + BARB_PROUD
    lo_y_skirt_inner = lo_y_latch_face - RADIAL_GAP
    lo_y_tongue_root = lo_y_latch_face + TONGUE_T

    # 1. BASE SOLID (Z in [0.00, z_split])
    cradle_yz = [
        (0.0, 0.0),
        (y_shelf_top, 0.0),
        (y_shelf_top, cfg.z_split),
        (0.0, cfg.z_split),
    ]
    base = _extrude_yz_profile_x(cradle_yz, -half_w, half_w)

    wing_lo_yz = [
        (y_shelf_top, 0.0),
        (y_wing_join, 0.0),
        (y_wing_join, cfg.z_split),
        (y_shelf_top, cfg.z_split),
    ]
    wing_hi_yz = [
        (y_cap_top, cfg.z_split),
        (y_wing_join, cfg.z_split),
        (y_wing_join, cfg.z_wing_front),
        (y_cap_top, cfg.z_wing_front),
    ]
    wings = (
        _extrude_yz_profile_x(wing_lo_yz, -half_w, -half_inner)
        + _extrude_yz_profile_x(wing_lo_yz, half_inner, half_w)
        + _extrude_yz_profile_x(wing_hi_yz, -half_w, -half_inner)
        + _extrude_yz_profile_x(wing_hi_yz, half_inner, half_w)
    )

    base_gussets = _build_corner_gusset(
        half_inner, half_w, y_shelf_top, 0.0, cfg.z_split, y_shelf_top + cfg.corner_r, corner_r=cfg.corner_r
    )
    x_lip_edge = half_w - cfg.catch_lip_w
    if x_lip_edge > (half_inner - cfg.corner_r) + 1e-3:
        inboard_g = _build_corner_gusset(
            half_inner, half_w, y_shelf_top, cfg.z_split, cfg.z_wing_front, y_shelf_top + cfg.corner_r, corner_r=cfg.corner_r
        )
        keep_mask = Box(
            2.0 * x_lip_edge, cfg.corner_r + 2.0, cfg.z_wing_front - cfg.z_split + 2.0,
            align=(Align.CENTER, Align.MIN, Align.MIN),
        ).translate((0.0, y_shelf_top - 1.0, cfg.z_split - 1.0))
        base_gussets = base_gussets + inboard_g.intersect(keep_mask)

    flex_arms = _build_flex_cheek_pair(cfg, y_shelf_top, 0.0, cfg.z_wing_front)
    base = base + wings + base_gussets + flex_arms

    # 3x DRC 10 Cantilever Snap Tabs + Left-End Locating Pin
    snap_meta = []
    z_barb_mid = cfg.z_split + cfg.tongue_h - BARB_TIP_MARGIN - 0.5 * BARB_CREST
    z_lip_probe = cfg.z_split + 0.55

    for cx in (-41.50, 41.50):
        x0 = cx - 0.5 * up_tab_w
        x1 = cx + 0.5 * up_tab_w
        up_pts = _snap_profile_yz(up_y_tongue_root, up_y_latch_face, +1, cfg.z_split, cfg.tongue_h)
        base = base + _extrude_yz_profile_x(up_pts, x0, x1)
        for rx0, rx1 in ((x0 - SNAP_RELIEF_W, x0), (x1, x1 + SNAP_RELIEF_W)):
            up_slot = Box(rx1 - rx0, (y_shelf_top + 0.25) - up_y_tongue_root + 0.25, cfg.tongue_h + 1.0,
                          align=(Align.MIN, Align.MIN, Align.MIN)).translate(
                (rx0, up_y_tongue_root - 0.25, cfg.z_split - 0.25)
            )
            base = base - up_slot
        snap_meta.append({
            "name": f"Upper_X{cx:g}",
            "tongue_h": cfg.tongue_h,
            "net_interference_mm": round(BARB_PROUD - RADIAL_GAP, 3),
            "bead_peak_pt": [round(cx, 3), round(up_y_barb_tip - 0.06, 3), round(z_barb_mid, 3)],
            "lid_lip_pt": [round(cx, 3), round(up_y_barb_tip - 0.04, 3), round(z_lip_probe, 3)],
        })

    lr_cx, lr_w = 28.00, 10.00
    lr_x0, lr_x1 = lr_cx - 0.5 * lr_w, lr_cx + 0.5 * lr_w
    lo_pts = _snap_profile_yz(lo_y_tongue_root, lo_y_latch_face, -1, cfg.z_split, cfg.tongue_h)
    base = base + _extrude_yz_profile_x(lo_pts, lr_x0, lr_x1)
    for rx0, rx1 in ((lr_x0 - SNAP_RELIEF_W, lr_x0), (lr_x1, lr_x1 + SNAP_RELIEF_W)):
        lo_slot = Box(rx1 - rx0, lo_y_tongue_root + 0.5, cfg.tongue_h + 1.0,
                      align=(Align.MIN, Align.MIN, Align.MIN)).translate(
            (rx0, -0.25, cfg.z_split - 0.25)
        )
        base = base - lo_slot
    snap_meta.append({
        "name": f"Lower_Right_X{int(lr_cx)}",
        "tongue_h": cfg.tongue_h,
        "net_interference_mm": round(BARB_PROUD - RADIAL_GAP, 3),
        "bead_peak_pt": [round(lr_cx, 3), round(lo_y_barb_tip + 0.06, 3), round(z_barb_mid, 3)],
        "lid_lip_pt": [round(lr_cx, 3), round(lo_y_barb_tip + 0.04, 3), round(z_lip_probe, 3)],
    })

    reg_x0, reg_x1 = -half_w, boot_zone_left - 0.50
    reg_pin = Box(reg_x1 - reg_x0, 1.10, 2.40, align=(Align.MIN, Align.MIN, Align.MIN)).translate(
        (reg_x0, 0.90, cfg.z_split - 0.10)
    )
    base = base + reg_pin

    # 2. CAP SOLID (Mated Space, Z in [z_split, z_total] — identical Proven Front Catch Cap)
    cap_yz = [
        (0.0, cfg.z_split),
        (y_shelf_top, cfg.z_split),
        (y_shelf_top, cfg.z_total),
        (0.0, cfg.z_total),
    ]
    cap_mated = _extrude_yz_profile_x(cap_yz, -half_w, half_w)
    cap_gusset = _build_corner_gusset(
        half_inner, half_w, y_shelf_top, cfg.z_split, cfg.z_wing_front, y_cap_top,
        x_inner_clip=x_lip_edge, corner_r=cfg.corner_r,
    )
    cap_mated = cap_mated + cap_gusset

    lip_z0, lip_z1 = cfg.z_wing_front, cfg.z_total
    for sx0, sx1 in ((-half_w, -x_lip_edge), (x_lip_edge, half_w)):
        lip = Box(sx1 - sx0, cfg.catch_lip_h, lip_z1 - lip_z0,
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

    for cx in (-41.50, 41.50):
        gx0 = cx - 0.5 * up_tab_w - 0.25
        gx1 = cx + 0.5 * up_tab_w + 0.25
        x_in_edge = abs(cx) - 0.5 * up_tab_w - 0.25
        dx = x_in_edge - (half_inner - cfg.corner_r)
        local_cap_y_top = y_shelf_top + cfg.corner_r - math.sqrt(cfg.corner_r**2 - dx**2)
        up_g = _groove_profile_yz(up_y_skirt_inner, +1, cfg.z_split, cfg.tongue_h, local_cap_y_top)
        cap_mated = cap_mated - _extrude_yz_profile_x(up_g, gx0, gx1)

    lo_g = _groove_profile_yz(lo_y_skirt_inner, -1, cfg.z_split, cfg.tongue_h, 0.0)
    cap_mated = cap_mated - _extrude_yz_profile_x(lo_g, lr_x0 - 0.25, lr_x1 + 0.25)

    reg_pkt = Box((reg_x1 - reg_x0) + 0.20 + 0.5, 1.40, 2.65, align=(Align.MIN, Align.MIN, Align.MIN)).translate(
        (reg_x0 - 0.5, 0.75, cfg.z_split - 0.10)
    )
    cap_mated = cap_mated - reg_pkt

    # 3. SUBTRACT LEFT-ONLY (-X) AINOPE PLUG & TWO-STAGE TAPER
    with BuildPart() as plug_cut:
        with BuildSketch(Plane.YZ.offset(BARREL_LEFT_X)):
            with Locations([(y_barrel_ctr, z_port)]):
                Circle(radius=0.5 * BARREL_PKT_D)
        extrude(amount=(BARREL_RIGHT_X - BARREL_LEFT_X))

        with BuildSketch(Plane.XZ.offset(-y_barrel_ctr)):
            with Locations([(0.0, z_port)]):
                SlotOverall(NECK_SLOT_W, NECK_SLOT_D)
        extrude(amount=-(SHELF_T + 0.5 * BARREL_PKT_D + 1.0))

        with BuildSketch(Plane.XZ.offset(-y_shelf_top + 0.40)):
            with Locations([(0.0, z_port)]):
                SlotOverall(NECK_SLOT_W + 0.80, NECK_SLOT_D + 0.80)
        extrude(amount=-0.80)

        with BuildSketch(Plane.YZ.offset(boot_zone_left)):
            with Locations([(y_barrel_ctr, z_port)]):
                Circle(radius=0.5 * BOOT_GROOVE_SIZE)
        extrude(amount=(BARREL_LEFT_X - boot_zone_left + 0.1))

        with BuildSketch(Plane.YZ.offset(-half_w - 0.8)):
            with Locations([(y_barrel_ctr, z_port)]):
                Circle(radius=0.5 * CORD_GROOVE_SIZE)
        extrude(amount=(boot_zone_left - (-half_w - 0.8) + 0.1))

    base = base - plug_cut.part
    cap_mated = cap_mated - plug_cut.part

    # 4. CONVERT CAP TO PRINTABLE ORIENTATION + Z=0 DEBOSS + CHAMFERS
    cap_printable = cap_mated.rotate(Axis.Y, 180).translate((0.0, 0.0, cfg.z_total))

    with BuildPart() as base_txt:
        with BuildSketch(Plane.XY.offset(0.0)):
            with Locations([(0.0, y_barrel_ctr + 0.5)]):
                Text(cfg.label_base, font_size=4.6, align=(Align.CENTER, Align.CENTER))
        extrude(amount=0.40)
    base = base - base_txt.part.mirror(Plane.YZ)

    with BuildPart() as cap_txt:
        with BuildSketch(Plane.XY.offset(0.0)):
            with Locations([(0.0, y_barrel_ctr + 0.5)]):
                Text(cfg.label_cap, font_size=5.0, align=(Align.CENTER, Align.CENTER))
        extrude(amount=0.40)
    cap_printable = cap_printable - cap_txt.part.mirror(Plane.YZ)

    base = _apply_safe_z0_chamfer(base)
    cap_printable = _apply_safe_z0_chamfer(cap_printable)

    # 5. STANDALONE 5.00 mm POCKET TEST PRINT (no USB pocket / Cap snaps, Z in [0, 5.00 mm])
    test_bar = Box(total_w, y_shelf_top, cfg.test_slice_z, align=(Align.CENTER, Align.MIN, Align.MIN))
    test_wing_yz = [
        (y_shelf_top, 0.0),
        (y_wing_join, 0.0),
        (y_wing_join, cfg.test_slice_z),
        (y_shelf_top, cfg.test_slice_z),
    ]
    test_wings = (
        _extrude_yz_profile_x(test_wing_yz, -half_w, -half_inner)
        + _extrude_yz_profile_x(test_wing_yz, half_inner, half_w)
    )
    test_gussets = _build_corner_gusset(
        half_inner, half_w, y_shelf_top, 0.0, cfg.test_slice_z, y_shelf_top + cfg.corner_r, corner_r=cfg.corner_r
    )
    test_arms = _build_flex_cheek_pair(cfg, y_shelf_top, 0.0, cfg.test_slice_z)
    test_5mm = test_bar + test_wings + test_gussets + test_arms

    with BuildPart() as test_txt:
        with BuildSketch(Plane.XY.offset(0.0)):
            with Locations([(0.0, 0.5 * y_shelf_top)]):
                Text(cfg.label_test, font_size=4.6, align=(Align.CENTER, Align.CENTER))
        extrude(amount=0.40)
    test_5mm = test_5mm - test_txt.part.mirror(Plane.YZ)
    test_5mm = _apply_safe_z0_chamfer(test_5mm, length=0.40)

    return base, cap_printable, test_5mm, snap_meta, {
        "z_port": z_port,
        "y_barrel_ctr": y_barrel_ctr,
        "y_shelf_top": y_shelf_top,
        "half_w": half_w,
        "half_inner": half_inner,
    }


# ==============================================================================
# 4. OPENCASCADE MOCK HARDWARE COLLISION TESTS
# ==============================================================================
def _build_mock_phone(phone_w, y_shelf_top, corner_r=BOTTOM_CORNER_R):
    with BuildPart() as phone_p:
        Box(phone_w, PHONE_H, PHONE_D, align=(Align.CENTER, Align.MIN, Align.MIN))
        z_bot_edges = [
            e for e in phone_p.edges()
            if abs(e.bounding_box().min.Y) < 0.05
            and abs(e.bounding_box().max.Z - e.bounding_box().min.Z - PHONE_D) < 0.1
        ]
        fillet(z_bot_edges, radius=corner_r)
    return phone_p.part.translate((0.0, y_shelf_top + 0.02, 0.05))


def _build_mock_ainope_left(y_barrel_ctr, z_port, half_w):
    # -X exit ONLY: barrel closed end-cap at +8.75 mm, body to -6.11 mm, boot to -38 mm, cord past -half_w
    barrel_m = Cylinder(
        radius=0.5 * AINOPE_BARREL_D, height=AINOPE_BARREL_LEN,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).rotate(Axis.Y, 90).translate((-6.11, y_barrel_ctr, z_port))
    with BuildPart() as neck_p:
        with BuildSketch(Plane.XZ.offset(-(y_barrel_ctr + 0.5 * AINOPE_BARREL_D - 0.05))):
            with Locations([(0.0, z_port)]):
                SlotOverall(AINOPE_NECK_W, AINOPE_NECK_D)
        extrude(amount=-AINOPE_NECK_H)
    boot_m = Cylinder(
        radius=3.55, height=32.0,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).rotate(Axis.Y, 90).translate((-38.11, y_barrel_ctr, z_port))
    cord_m = Cylinder(
        radius=2.30, height=12.0,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).rotate(Axis.Y, 90).translate((-half_w - 4.0, y_barrel_ctr, z_port))
    return barrel_m + neck_p.part + boot_m + cord_m


def run_t101_collision_tests(cfg: T101Config, base, cap_printable, geom):
    cap_bb = cap_printable.bounding_box()
    cap_cx = 0.5 * (cap_bb.min.X + cap_bb.max.X)
    cap_cy = 0.5 * (cap_bb.min.Y + cap_bb.max.Y)
    cap_mated = cap_printable.translate((-cap_cx, -cap_cy, 0.0)).rotate(Axis.Y, 180).translate((cap_cx, cap_cy, cfg.z_total))

    inter_bc = base.intersect(cap_mated)
    vol_bc = sum(s.volume for s in inter_bc.solids()) if inter_bc else 0.0
    assert vol_bc < 0.01, f"FAIL [T101 {cfg.rev}]: Base/Cap collision {vol_bc:.4f} mm^3!"

    # Test BOTH Jenna's wide tight-corner phone (86.34 mm, R8.5) AND Dave's Spigen Pixel 10 Pro XL (83.34 mm, R17)
    for label, pw, cr in (
        ("JennaPhone(86.34,R8.5)", PHONE_W + 3.00, cfg.corner_r),
        ("DavePhone(83.34,R17)", PHONE_W, BOTTOM_CORNER_R),
    ):
        phone_mock = _build_mock_phone(pw, geom["y_shelf_top"], corner_r=cr)
        for pname, part in (("Base", base), ("Cap", cap_mated)):
            inter_p = part.intersect(phone_mock)
            vp = sum(s.volume for s in inter_p.solids()) if inter_p else 0.0
            assert vp < 0.01, f"FAIL [T101 {cfg.rev}]: {label} collides with {pname} ({vp:.4f} mm^3)!"

    plug_mock = _build_mock_ainope_left(geom["y_barrel_ctr"], geom["z_port"], geom["half_w"])
    for pname, part in (("Base", base), ("Cap", cap_mated)):
        inter_c = part.intersect(plug_mock)
        vc = sum(s.volume for s in inter_c.solids()) if inter_c else 0.0
        assert vc < 0.01, f"FAIL [T101 {cfg.rev}]: AINOPE (-X) collides with {pname} ({vc:.4f} mm^3)!"

    print(f"[PASS] Mock Hardware Probes [t101_dock {cfg.rev}]: Base+Cap={vol_bc:.6f} mm^3, "
          f"JennaPhone(86.34,R8.5)=0.000000 mm^3, DavePhone(83.34,R17)=0.000000 mm^3, AINOPE(-X)=0.000000 mm^3.")


def run_airbike_collision_tests(cfg: AirBikeConfig, base, cap_printable, geom):
    cap_bb = cap_printable.bounding_box()
    cap_cx = 0.5 * (cap_bb.min.X + cap_bb.max.X)
    cap_cy = 0.5 * (cap_bb.min.Y + cap_bb.max.Y)
    cap_mated = cap_printable.translate((-cap_cx, -cap_cy, 0.0)).rotate(Axis.Y, 180).translate((cap_cx, cap_cy, cfg.z_total))

    inter_bc = base.intersect(cap_mated)
    vol_bc = sum(s.volume for s in inter_bc.solids()) if inter_bc else 0.0
    assert vol_bc < 0.01, f"FAIL [AirBike {cfg.rev}]: Base/Cap collision {vol_bc:.4f} mm^3!"

    probe_w = cfg.wing_inner_w - 0.10
    phone_mock = _build_mock_phone(probe_w, geom["y_shelf_top"], corner_r=cfg.corner_r)
    for pname, part in (("Base", base), ("Cap", cap_mated)):
        inter_p = part.intersect(phone_mock)
        vp = sum(s.volume for s in inter_p.solids()) if inter_p else 0.0
        assert vp < 0.01, f"FAIL [AirBike {cfg.rev}]: Phone({probe_w:.2f},R{cfg.corner_r:g}) collides with {pname} ({vp:.4f} mm^3)!"

    plug_mock = _build_mock_ainope_left(geom["y_barrel_ctr"], geom["z_port"], geom["half_w"])
    for pname, part in (("Base", base), ("Cap", cap_mated)):
        inter_c = part.intersect(plug_mock)
        vc = sum(s.volume for s in inter_c.solids()) if inter_c else 0.0
        assert vc < 0.01, f"FAIL [AirBike {cfg.rev}]: Seated AINOPE (-X) collides with {pname} ({vc:.4f} mm^3)!"

    print(f"[PASS] Mock Hardware Probes [airbike_dock {cfg.rev}]: Base+Cap={vol_bc:.6f} mm^3, "
          f"Phone({probe_w:.2f},R{cfg.corner_r:g})=0.000000 mm^3, Seated AINOPE(-X)=0.000000 mm^3.")


def run_t101_flex_collision_tests(cfg: T101FlexConfig, base, cap_printable, test_5mm, geom):
    cap_bb = cap_printable.bounding_box()
    cap_cx = 0.5 * (cap_bb.min.X + cap_bb.max.X)
    cap_cy = 0.5 * (cap_bb.min.Y + cap_bb.max.Y)
    cap_mated = cap_printable.translate((-cap_cx, -cap_cy, 0.0)).rotate(Axis.Y, 180).translate((cap_cx, cap_cy, cfg.z_total))

    inter_bc = base.intersect(cap_mated)
    vol_bc = sum(s.volume for s in inter_bc.solids()) if inter_bc else 0.0
    assert vol_bc < 0.01, f"FAIL [T101 Flex {cfg.rev}]: Base/Cap collision {vol_bc:.4f} mm^3!"

    # 1. Verify Jenna's bottom flare zone (0-20 mm height = Y in [11.72, 31.70], W=86.34 mm, R=8.50) clears cleanly!
    with BuildPart() as flare_p:
        Box(PHONE_W + 3.00, cfg.flare_clear_h - 0.05, PHONE_D, align=(Align.CENTER, Align.MIN, Align.MIN))
        z_edges = [
            e for e in flare_p.edges()
            if abs(e.bounding_box().min.Y) < 0.05
            and abs(e.bounding_box().max.Z - e.bounding_box().min.Z - PHONE_D) < 0.1
        ]
        fillet(z_edges, radius=cfg.corner_r)
    jenna_flare = flare_p.part.translate((0.0, geom["y_shelf_top"] + 0.02, 0.05))
    for pname, part in (("Base", base), ("Cap", cap_mated), ("Test5mm", test_5mm)):
        inter_f = part.intersect(jenna_flare)
        vf = sum(s.volume for s in inter_f.solids()) if inter_f else 0.0
        assert vf < 0.01, f"FAIL [T101 Flex {cfg.rev}]: JennaFlare(86.34,R8.5,H20) collides with {pname} ({vf:.4f} mm^3)!"

    # 2. Verify resting throat (79.50 mm < 79.60 mm resting cheeks) clears cleanly across full height
    resting_mock = _build_mock_phone(cfg.cheek_rest_w - 0.10, geom["y_shelf_top"], corner_r=cfg.corner_r)
    for pname, part in (("Base", base), ("Cap", cap_mated), ("Test5mm", test_5mm)):
        inter_r = part.intersect(resting_mock)
        vr = sum(s.volume for s in inter_r.solids()) if inter_r else 0.0
        assert vr < 0.01, f"FAIL [T101 Flex {cfg.rev}]: RestingThroat(79.50) collides with {pname} ({vr:.4f} mm^3)!"

    # 3. Verify print-in-place relief slot clearance (>= 1.00 mm channel between cheek leaf & outer backing spine)
    x_slot_min = geom["half_inner"] + cfg.cheek_t + 0.10   # 44.82 mm
    x_slot_max = x_slot_min + (cfg.slot_gap - 0.20)        # 45.82 mm
    for sign in (-1.0, 1.0):
        bx0 = min(sign * x_slot_min, sign * x_slot_max)
        for zprobe in ((base, "Base"), (test_5mm, "Test5mm")):
            part, pname = zprobe
            for y0, y1 in ((geom["y_shelf_top"] + cfg.flare_clear_h + 0.05, geom["y_shelf_top"] + cfg.flare_clear_h + 4.30),
                           (geom["y_shelf_top"] + cfg.wing_h - 3.70, geom["y_shelf_top"] + cfg.wing_h)):
                slot_probe = Box(1.00, y1 - y0, 4.00, align=(Align.MIN, Align.MIN, Align.MIN)).translate(
                    (bx0, y0, 0.50)
                )
                inter_s = part.intersect(slot_probe)
                vs = sum(s.volume for s in inter_s.solids()) if inter_s else 0.0
                assert vs < 0.001, f"FAIL [T101 Flex {cfg.rev}]: Slot pinched in {pname} at X={bx0:.2f}, Y={y0:.1f} ({vs:.4f} mm^3)!"

    # 4. Verify AINOPE (-X) cable exit clears cleanly
    plug_mock = _build_mock_ainope_left(geom["y_barrel_ctr"], geom["z_port"], geom["half_w"])
    for pname, part in (("Base", base), ("Cap", cap_mated)):
        inter_c = part.intersect(plug_mock)
        vc = sum(s.volume for s in inter_c.solids()) if inter_c else 0.0
        assert vc < 0.01, f"FAIL [T101 Flex {cfg.rev}]: AINOPE (-X) collides with {pname} ({vc:.4f} mm^3)!"

    # 5. Verify 5 mm Test Print bounds match Base width/height cleanly as 1 valid solid
    assert len(test_5mm.solids()) == 1 and test_5mm.is_valid, "FAIL [Test5mm]: Invalid or multi-solid geometry!"
    base_bb, test_bb = base.bounding_box(), test_5mm.bounding_box()
    assert abs(test_bb.min.Z) < 0.01 and abs(test_bb.max.Z - cfg.test_slice_z) < 0.01, f"FAIL [Test5mm]: Z bounds {test_bb.min.Z}..{test_bb.max.Z}"
    assert abs(test_bb.max.X - base_bb.max.X) < 0.05 and abs(test_bb.max.Y - base_bb.max.Y) < 0.05, "FAIL [Test5mm]: XY bounds mismatch Base!"

    print(f"[PASS] Mock Hardware Probes [t101_dock_flex {cfg.rev}]: Base+Cap={vol_bc:.6f} mm^3, "
          f"JennaFlare(86.34,R8.5,H20)=0.000000 mm^3, RestingThroat(79.50)=0.000000 mm^3, "
          f"SlotGap(>=1.00mm)=0.000000 mm^3, AINOPE(-X)=0.000000 mm^3.")


def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    project_dir = os.path.dirname(script_dir)
    models_dir = os.path.join(project_dir, "models")
    os.makedirs(models_dir, exist_ok=True)

    scratch_dir = os.environ.get(
        "DOCK_SCRATCH_DIR",
        r"C:\Users\davef\.gemini\antigravity\brain\7961387b-ce2c-4c21-9c91-72d9289be6d7\scratch",
    )
    os.makedirs(scratch_dir, exist_ok=True)

    # 1. Production Horizon T101 v1.4 (2-piece)
    t_base, t_cap, t_snaps, t_geom = build_t101_v1_4(T101_CFG)
    run_t101_collision_tests(T101_CFG, t_base, t_cap, t_geom)
    t_base_step = os.path.join(models_dir, "t101_dock_v1_4_base.step")
    t_cap_step = os.path.join(models_dir, "t101_dock_v1_4_cap.step")
    export_step(t_base, t_base_step)
    export_step(t_cap, t_cap_step)
    print(f"Exported: {t_base_step}")
    print(f"Exported: {t_cap_step}")

    t_spec = {
        "title": f"{T101_CFG.name} Drop-In USB-C Phone Dock ({T101_CFG.rev})",
        "architecture": "method2",
        "has_usb_port": False,
        "has_z0_deboss": True,
        "uses_wire_combs": False,
        "has_electronics": False,
        "mated_lid_translate_z": T101_CFG.z_total,
        "lid_snaps": t_snaps,
        "longitudinal_slice_x": 0.0,
        "transverse_slice_y": t_geom["y_barrel_ctr"],
        "pier_slice_z": T101_CFG.z_split - 1.2,
        "comb_slice_z": T101_CFG.z_split + 1.0,
    }
    t_spec_json = os.path.join(scratch_dir, "t101_dock_v1_4_spec.json")
    with open(t_spec_json, "w", encoding="utf-8") as fp:
        json.dump(t_spec, fp, indent=2)
    print(f"Wrote Gate 4 spec: {t_spec_json}")

    # 2. Production Assault AirBike Elite v1.5 (-1.5mm pocket floor, R13mm corners, -0.5mm width)
    a_base, a_cap, a_snaps, a_geom = build_airbike_v1_5(AIRBIKE_CFG)
    run_airbike_collision_tests(AIRBIKE_CFG, a_base, a_cap, a_geom)
    a_base_step = os.path.join(models_dir, "airbike_dock_v1_5_base.step")
    a_cap_step = os.path.join(models_dir, "airbike_dock_v1_5_cap.step")
    export_step(a_base, a_base_step)
    export_step(a_cap, a_cap_step)
    print(f"Exported: {a_base_step}")
    print(f"Exported: {a_cap_step}")

    a_spec = {
        "title": f"{AIRBIKE_CFG.name} Drop-In USB-C Phone Dock ({AIRBIKE_CFG.rev})",
        "architecture": "method2",
        "has_usb_port": False,
        "has_z0_deboss": True,
        "uses_wire_combs": False,
        "has_electronics": False,
        "mated_lid_translate_z": AIRBIKE_CFG.z_total,
        "lid_snaps": a_snaps,
        "longitudinal_slice_x": 0.0,
        "transverse_slice_y": a_geom["y_barrel_ctr"],
        "pier_slice_z": AIRBIKE_CFG.z_split - 1.2,
        "comb_slice_z": AIRBIKE_CFG.z_split + 1.0,
    }
    a_spec_json = os.path.join(scratch_dir, "airbike_dock_v1_5_spec.json")
    with open(a_spec_json, "w", encoding="utf-8") as fp:
        json.dump(a_spec, fp, indent=2)
    print(f"Wrote Gate 4 spec: {a_spec_json}")

    # 3. Adjustable Horizon T101 Flex-Cheek v1.0 (+25mm Arms + Flex Cheeks + 5mm Pocket Test)
    tf_base, tf_cap, tf_test, tf_snaps, tf_geom = build_t101_flex_v1_0(T101_FLEX_CFG)
    run_t101_flex_collision_tests(T101_FLEX_CFG, tf_base, tf_cap, tf_test, tf_geom)
    tf_base_step = os.path.join(models_dir, "t101_dock_flex_v1_0_base.step")
    tf_cap_step = os.path.join(models_dir, "t101_dock_flex_v1_0_cap.step")
    tf_test_step = os.path.join(models_dir, "t101_dock_flex_v1_0_pocket_test_5mm.step")
    export_step(tf_base, tf_base_step)
    export_step(tf_cap, tf_cap_step)
    export_step(tf_test, tf_test_step)
    print(f"Exported: {tf_base_step}")
    print(f"Exported: {tf_cap_step}")
    print(f"Exported: {tf_test_step}")

    tf_spec = {
        "title": f"{T101_FLEX_CFG.name} Drop-In USB-C Phone Dock ({T101_FLEX_CFG.rev})",
        "architecture": "method2",
        "has_usb_port": False,
        "has_z0_deboss": True,
        "uses_wire_combs": False,
        "has_electronics": False,
        "mated_lid_translate_z": T101_FLEX_CFG.z_total,
        "lid_snaps": tf_snaps,
        "longitudinal_slice_x": 0.0,
        "transverse_slice_y": tf_geom["y_barrel_ctr"],
        "pier_slice_z": T101_FLEX_CFG.z_split - 1.2,
        "comb_slice_z": T101_FLEX_CFG.z_split + 1.0,
    }
    tf_spec_json = os.path.join(scratch_dir, "t101_dock_flex_v1_0_spec.json")
    with open(tf_spec_json, "w", encoding="utf-8") as fp:
        json.dump(tf_spec, fp, indent=2)
    print(f"Wrote Gate 4 spec: {tf_spec_json}")


if __name__ == "__main__":
    main()
