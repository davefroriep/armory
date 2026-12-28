"""
build_vx_sandbox.py
SANDBOX EXPLORATION ONLY — does NOT overwrite production v3.13 STEP files.

Version X (vX): JLCPCB Single-Board Concept Enclosure (45.80 x 38.40 x 8.95 mm, 63.90 mm wings)
  - Nested L-shaped Single-Sided Economic SMT PCB (39.40 x 33.40 x 0.80 mm ENIG, F.Cu UP)
    framing the LP502030 LiPo (30.75 x 19.92 x 4.76 mm) so RF antenna & LiPo have zero Z-overlap
  - Shrunken envelope: 45.80 x 38.40 x 8.95 mm (15.74 cm^3 vs v3.13 20.15 cm^3 = -21.9% volume,
    -1.75 mm thinner chest profile!) while preserving 32.40 x 6.05 mm Polar H10 buckle slots
  - 2x bottom-port MSM261S4030H0R MEMS mics at exact 40.02 mm on-PCB baseline:
      MK1 @ (7.70, -13.30) -> 360-deg Base collar + short 45-deg mouth snorkel
      MK2 @ (37.60, +13.30) -> 360-deg Base collar + short +Y Down & Out port
  - 10x2.0 mm Coin Haptic Motor in 0.30 mm local floor pocket (0.60 mm chest wall, 0.40 mm airgap)
  - Mid-mount USB-C (Z=2.00..5.20 mm, bisected at H_SHELF=4.20 mm) + Flush +Z Pogo Charger Window
"""

import json
import math
import os
import sys

WORKSPACE = r"N:\Documents\Antigravity\Strength and Conditioning"
PROD_SCRIPTS = os.path.join(WORKSPACE, "hardware", "armory_strap_button", "scripts")
SANDBOX_DIR = os.path.join(WORKSPACE, "hardware", "armory_strap_button", "sandbox_v4")
ARTIFACT_DIR = r"C:\Users\davef\.gemini\antigravity\brain\923adaec-920d-4d57-b1a2-304ab4246c32"
SCRATCH_DIR = os.path.join(ARTIFACT_DIR, "scratch")
WATCHDOG_SCRIPTS = r"C:\Users\davef\.gemini\config\skills\maker-qa-watchdog\scripts"

for _p in (PROD_SCRIPTS, WATCHDOG_SCRIPTS):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import build_armory_strap_button_cad as v313
from build123d import (
    Align,
    Axis,
    Box,
    Cylinder,
    FontStyle,
    Plane,
    Polyline,
    Rectangle,
    SlotOverall,
    Text,
    chamfer,
    export_step,
    extrude,
    fillet,
    make_face,
)

# Shrunken Version X Single-Board Polar Soap-Bar Dimensions (mm)
ENC_L = 45.80                 # -3.00 mm vs v3.13/v4
ENC_W = 38.40                 # preserves 32.40 mm Polar H10 buckle slot
Y_MIN = -0.5 * ENC_W          # -19.20 mm
Y_MAX = +0.5 * ENC_W          # +19.20 mm
CORNER_R = 6.50

WALL_X = 3.10                 # >= 3.00 mm for DRC 10 slotted cantilever snaps
WALL_Y = 2.30
CAV_X0 = WALL_X               # 3.10 mm
CAV_X1 = ENC_L - WALL_X       # 42.70 mm (39.60 mm span)
CAV_Y0 = Y_MIN + WALL_Y       # -16.90 mm
CAV_Y1 = Y_MAX - WALL_Y       # +16.90 mm (33.80 mm span)

FLOOR_T = 0.90                # Solid Method 2 floor
H_SHELF = 4.20                # Split plane
TONGUE_H = 3.00               # DRC 10 (>= 3.00 mm)
TONGUE_T = 1.45
RADIAL_CLR = 0.10
BARB_PROUD = 0.55
LID_CEIL_Z = H_SHELF + TONGUE_H + 0.15  # 7.35 mm
ROOF_T = 1.60                 # >= 1.20 mm backing under 0.40 mm deboss
H_TOTAL = LID_CEIL_Z + ROOF_T           # 8.95 mm (-1.75 mm thinner vs v3.13/v4!)

WING_EXT = 9.05               # 63.90 mm overall wing-to-wing (-3.00 mm vs v3.13/v4)
BAR_W_X = 3.00
SLOT_LEN_Y = 32.40            # Clears Polar H10 buckle

# PCB & Key Coordinate Anchors (Pod frame)
PCB_X0, PCB_X1 = 3.20, 42.60
PCB_Y0, PCB_Y1 = -16.80, +16.60
LIPO_X0, LIPO_X1 = 3.30, 34.05          # 30.75 mm
LIPO_Y0, LIPO_Y1 = -3.10, +16.82        # 19.92 mm

PCB_BOT_Z = 2.80              # 0.90 floor + 1.90 piers
PCB_T = 0.80
PCB_TOP_Z = PCB_BOT_Z + PCB_T           # 3.60 mm

MK1_XY = (7.70, -13.30)
MK2_XY = (37.60, +13.30)      # hypot(29.90, 26.60) = 40.02 mm exact on-PCB baseline!
HAPTIC_XY = (15.50, -10.00)   # 10x2.0 mm coin motor in 0.30 mm recess (Z=0.60..2.60 mm)
USB_CX = 16.50
SW1_XY = (37.80, -0.50)       # Compact 4.2x3.2x2.5 mm SMD switch -> Z=3.60..6.10 mm
POGO_XY = (39.40, +4.30)      # Flush 2-pin ENIG gold pads (2.54 mm Y pitch @ Y=5.20/7.74) in +Z Lid window


def PosBox(x0, x1, y0, y1, z0, z1):
    return Box(x1 - x0, y1 - y0, z1 - z0, align=(Align.MIN, Align.MIN, Align.MIN)).translate((x0, y0, z0))


def _rounded_rect_prism(x0, x1, y0, y1, z0, z1, r):
    cx, cy = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
    sk = Plane.XY.offset(z0) * Rectangle(x1 - x0, y1 - y0)
    sk = fillet(sk.vertices(), r)
    return extrude(sk, amount=z1 - z0).translate((cx, cy, 0.0))


def _build_vx_outer(h_shelf):
    """Quarter-symmetric Polar soap-bar Base w/ 32.40 x 6.05 mm flush strap wings."""
    pod_raw = _rounded_rect_prism(0.0, ENC_L, Y_MIN, Y_MAX, 0.0, h_shelf, CORNER_R)
    lug_y0 = 0.5 * SLOT_LEN_Y
    xe = CORNER_R + 1.0
    bar_in_x = -WING_EXT + BAR_W_X

    f_outer = Plane.XY * Rectangle(xe + WING_EXT, Y_MAX + 1.00)
    f_outer = fillet([v for v in f_outer.vertices() if v.X < 0.0 and v.Y > 0.0], 3.00)
    outer_prism = extrude(f_outer.translate((0.5 * (xe - WING_EXT), 0.5 * (Y_MAX - 1.00), 0.0)), amount=3.80 + 2.0)

    f_slot = Plane.XY * Rectangle(xe + 1.00 - bar_in_x, lug_y0 + 2.00)
    f_slot = fillet([v for v in f_slot.vertices() if v.X < 0.0 and v.Y > 0.0], 0.80)
    slot_cut = extrude(f_slot.translate((0.5 * (bar_in_x + xe + 1.00), 0.5 * (lug_y0 - 2.00), -0.50)), amount=3.80 + 3.0)
    wing_prism = outer_prism - slot_cut

    h_butt = 3.80
    bar_h = 1.90
    slope = (h_butt - bar_h) / (CORNER_R - (-WING_EXT))
    f_env = Plane.XZ * make_face(Polyline(
        (-WING_EXT - 1.0, -1.0),
        (xe + 1.0, -1.0),
        (xe + 1.0, h_butt),
        (CORNER_R, h_butt),
        (-WING_EXT - 1.0, bar_h - slope * 1.0),
        close=True,
    ))
    wing_solid = wing_prism & extrude(f_env, amount=30.0, both=True)
    qbox = Box(0.5 * ENC_L + WING_EXT + 1.0, Y_MAX + 1.0, h_shelf + 2.0, align=(Align.MIN, Align.MIN, Align.MIN)).translate(
        (-WING_EXT - 1.0, 0.0, -1.0)
    )
    q = (pod_raw + wing_solid) & qbox

    vert_j = [
        e for e, _ in v313._sharp_edges(q, min_deg=20.0, skip_planes=[("X", 0.5 * ENC_L), ("Y", 0.0), ("Z", 0.0), ("Z", h_shelf)])
        if abs(e.bounding_box().min.X - e.bounding_box().max.X) < 0.05
        and abs(e.bounding_box().min.Y - e.bounding_box().max.Y) < 0.05
    ]
    if vert_j:
        q = fillet(vert_j, radius=1.20)
    se_top = v313._sharp_edges(q, min_deg=8.0, skip_planes=[("X", 0.5 * ENC_L), ("Y", 0.0), ("Z", 0.0), ("Z", h_shelf)])
    if se_top:
        q = fillet([e for e, _ in se_top], radius=0.65)
    z0_all = [
        e for e in q.edges()
        if abs(e.bounding_box().min.Z) < 0.03 and abs(e.bounding_box().max.Z) < 0.03
        and not (abs(e.bounding_box().min.X - 0.5 * ENC_L) < 0.03 and abs(e.bounding_box().max.X - 0.5 * ENC_L) < 0.03)
        and not (abs(e.bounding_box().min.Y) < 0.03 and abs(e.bounding_box().max.Y) < 0.03)
    ]
    q = chamfer(z0_all, length=0.60)

    half_l = q + q.mirror(Plane.XZ)
    return half_l + half_l.mirror(Plane.YZ.offset(0.5 * ENC_L))


def _build_vx_pebble_hull(h_total):
    hull = _rounded_rect_prism(0.0, ENC_L, Y_MIN, Y_MAX, 0.0, h_total, CORNER_R)
    bot_edges = [e for e in hull.edges() if abs(e.bounding_box().min.Z) < 0.05 and abs(e.bounding_box().max.Z) < 0.05]
    hull = chamfer(bot_edges, length=0.90)
    top_edges = [e for e in hull.edges() if abs(e.bounding_box().min.Z - h_total) < 0.05 and abs(e.bounding_box().max.Z - h_total) < 0.05]
    hull = chamfer(top_edges, length=1.40)
    sh_top = [
        e for e in hull.edges()
        if abs(e.bounding_box().min.Z - (h_total - 1.40)) < 0.08
        and abs(e.bounding_box().max.Z - (h_total - 1.40)) < 0.08
    ]
    return fillet(sh_top, radius=2.20)


def _build_vx_snaps(h_shelf):
    y_t0 = CAV_Y0 + 3.00
    tongue_outer = _rounded_rect_prism(
        CAV_X0 - TONGUE_T, CAV_X1 + TONGUE_T,
        y_t0 - 1.00, CAV_Y1 + TONGUE_T,
        h_shelf - 0.10, h_shelf + TONGUE_H, 3.65,
    )
    tongue_inner = PosBox(CAV_X0, CAV_X1, CAV_Y0 - 0.50, CAV_Y1, h_shelf - 0.20, h_shelf + TONGUE_H + 0.20)
    tongue = (tongue_outer - tongue_inner) - PosBox(-10.0, ENC_L + 10.0, Y_MIN - 5.0, y_t0, h_shelf - 0.50, h_shelf + TONGUE_H + 0.50)

    clr_outer = _rounded_rect_prism(
        CAV_X0 - TONGUE_T - RADIAL_CLR, CAV_X1 + TONGUE_T + RADIAL_CLR,
        y_t0 - 1.10, CAV_Y1 + TONGUE_T + RADIAL_CLR,
        h_shelf - 0.10, h_shelf + TONGUE_H + 0.15, 3.75,
    ) - PosBox(-10.0, ENC_L + 10.0, Y_MIN - 5.0, y_t0 - 0.10, h_shelf - 0.50, h_shelf + TONGUE_H + 0.50)

    z_ctr = h_shelf + 0.56 * TONGUE_H
    crest_h = 0.60
    z_c0, z_c1 = z_ctr - 0.5 * crest_h, z_ctr + 0.5 * crest_h
    z_bot_ramp = z_c0 - BARB_PROUD
    z_top_ramp = min(h_shelf + TONGUE_H - 0.05, z_c1 + 1.35 * BARB_PROUD)
    slot_w, tab_len = 0.80, 10.00
    slot_z0, slot_z1 = h_shelf + 0.35, h_shelf + TONGUE_H + 0.50
    groove_rad, groove_z_pad = BARB_PROUD + 0.08, 0.14

    snaps_spec = []
    for sgn, wpos in ((-1.0, CAV_X0 - TONGUE_T), (+1.0, CAV_X1 + TONGUE_T)):
        for end_sgn in (-1.0, 1.0):
            sc = end_sgn * (0.5 * tab_len + 0.5 * slot_w)
            tongue = tongue - Box(TONGUE_T + 1.40, slot_w, slot_z1 - slot_z0).translate(
                (wpos - sgn * (0.5 * TONGUE_T), sc, 0.5 * (slot_z0 + slot_z1))
            )
        b_pts = [(wpos - sgn * 0.25, z_bot_ramp), (wpos + sgn * BARB_PROUD, z_c0), (wpos + sgn * BARB_PROUD, z_c1), (wpos - sgn * 0.25, z_top_ramp)]
        g_pts = [(wpos - sgn * 0.25, z_bot_ramp - groove_z_pad), (wpos + sgn * groove_rad, z_c0 - groove_z_pad), (wpos + sgn * groove_rad, z_c1 + groove_z_pad), (wpos - sgn * 0.25, z_top_ramp + groove_z_pad)]
        tongue = tongue + extrude(make_face(Plane.XZ * Polyline(*b_pts, close=True)), amount=0.5 * tab_len, both=True)
        clr_outer = clr_outer + extrude(make_face(Plane.XZ * Polyline(*g_pts, close=True)), amount=0.5 * (tab_len + 0.60), both=True)
        snaps_spec.append({
            "wall": f"{'+' if sgn > 0 else '-'}X",
            "center": 0.0,
            "tongue_h": round(TONGUE_H, 3),
            "barb_proud_mm": round(BARB_PROUD, 3),
            "radial_clr_mm": round(RADIAL_CLR, 3),
            "net_interference_mm": round(BARB_PROUD - RADIAL_CLR, 3),
            "bead_peak_pt": [round(wpos + sgn * (BARB_PROUD - 0.12), 3), 0.0, round(z_ctr, 3)],
            "lid_lip_pt": [round(wpos + sgn * (RADIAL_CLR + 0.28), 3), 0.0, round(h_shelf + 0.50, 3)],
        })
    return tongue, clr_outer, snaps_spec


def build_vx_sandbox():
    base_outer = _build_vx_outer(H_SHELF)
    base_raw = base_outer - PosBox(CAV_X0, CAV_X1, CAV_Y0, CAV_Y1, FLOOR_T, H_SHELF + 1.0)
    hull_solid = _build_vx_pebble_hull(H_TOTAL)
    hull = hull_solid - PosBox(CAV_X0, CAV_X1, CAV_Y0, CAV_Y1, FLOOR_T, LID_CEIL_Z)
    lid_raw = hull - PosBox(-10.0, ENC_L + 10.0, -30.0, 30.0, -5.0, H_SHELF)

    tongue, clr_outer, snaps_spec = _build_vx_snaps(H_SHELF)
    base = base_raw + tongue

    # 1. Local 0.30 mm Haptic Floor Pocket (leaves 0.60 mm PETG chest wall -> Z=0.60..2.60 mm)
    base = base - Cylinder(radius=5.25, height=0.40, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate(
        (HAPTIC_XY[0], HAPTIC_XY[1], FLOOR_T - 0.30)
    )

    # 2. L-PCB Corner Support Piers (Z=0.90..2.80 mm) + LiPo Retaining Rib
    pier_pts = [
        (3.2, 5.2, -16.8, -14.8),
        (3.2, 5.2, -5.4, -3.4),
        (40.6, 42.6, -16.8, -14.8),
        (40.6, 42.6, 14.6, 16.6),
        (34.3, 36.3, 14.6, 16.6),
    ]
    for px0, px1, py0, py1 in pier_pts:
        base = base + PosBox(px0, px1, py0, py1, FLOOR_T - 0.1, PCB_BOT_Z)
    # Thin LiPo-bay alignment wall (Z=0.90..2.80 along Y=-3.25)
    base = base + PosBox(3.20, 34.15, -3.40, -3.10, FLOOR_T - 0.1, PCB_BOT_Z)

    # 3. Bottom-Port Dual-Mic 360-deg Acoustic Seal Collars + Short Edge Ports (40.02 mm PCB baseline!)
    for m_xy, ang_deg in ((MK1_XY, -135.0), (MK2_XY, +90.0)):
        collar = (
            Cylinder(radius=2.10, height=PCB_BOT_Z - FLOOR_T + 0.10, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((m_xy[0], m_xy[1], FLOOR_T - 0.05))
            - Cylinder(radius=0.80, height=PCB_BOT_Z - FLOOR_T + 0.30, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((m_xy[0], m_xy[1], FLOOR_T - 0.10))
        )
        duct = PosBox(0.0, 9.0, -0.90, +0.90, 1.30, PCB_BOT_Z + 0.20).rotate(Axis.Z, ang_deg).translate((m_xy[0], m_xy[1], 0.0))
        base = (base + collar) - duct

    # 4. Mid-Mount USB-C Split-Line Arched Stadium Cutout (Z=1.80..5.75, center Z=3.60 mm)
    usb_slot_lo = extrude(Plane.XZ * SlotOverall(10.00, 3.60), amount=WALL_Y + 2.00, dir=(0, -1, 0)).translate((USB_CX, CAV_Y0 + 0.80, 3.60))
    vx_arch_pts = [(-5.00, 3.60), (-5.00, 4.55), (-3.20, 5.40), (0.0, 5.80), (3.20, 5.40), (5.00, 4.55), (5.00, 3.60)]
    usb_arch_hi = extrude(make_face(Plane.XZ * Polyline(*vx_arch_pts, close=True)), amount=WALL_Y + 2.00, dir=(0, -1, 0)).translate((USB_CX, CAV_Y0 + 0.80, 0.0))
    usb_cut = usb_slot_lo + usb_arch_hi
    base = base - usb_cut

    # 5. Build Shrunken Lid (8.95 mm tall) w/ Flex-Paddle, Flush Pogo Window, LED Windows & USB Arch
    lid_base = lid_raw - clr_outer

    # Flex-paddle over SW1 (37.80, -0.50)
    hinge_x0, pad_x1, pad_y0, pad_y1 = 28.0, 41.8, -5.0, +4.0
    pad_out = _rounded_rect_prism(hinge_x0 - 3.0, pad_x1 + 0.34, pad_y0 - 0.34, pad_y1 + 0.34, LID_CEIL_Z - 0.25, H_TOTAL + 0.35, 2.80)
    pad_in = _rounded_rect_prism(hinge_x0 - 3.0, pad_x1, pad_y0, pad_y1, LID_CEIL_Z - 0.35, H_TOTAL + 0.45, 2.46)
    u_slot = (pad_out - pad_in).intersect(PosBox(hinge_x0, pad_x1 + 1.0, pad_y0 - 1.0, pad_y1 + 1.0, LID_CEIL_Z - 0.30, H_TOTAL + 0.40))
    hinge_rel = PosBox(hinge_x0 - 0.2, hinge_x0 + 2.6, pad_y0, pad_y1, LID_CEIL_Z - 0.1, LID_CEIL_Z + 0.70)
    nub = Cylinder(radius=1.80, height=LID_CEIL_Z - 6.30 + 0.20, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((SW1_XY[0], SW1_XY[1], 6.30))

    # Flush Front Magnetic Pogo Charger Aperture (+Z Lid window over F.Cu gold pads + N52 magnet pockets)
    pogo_win = extrude(Plane.XY.offset(LID_CEIL_Z - 0.30) * SlotOverall(9.60, 4.40), amount=ROOF_T + 0.60).translate((POGO_XY[0], POGO_XY[1] + 2.20, 0.0))

    # Translucent 0.40 mm CHG & ALIVE LED windows
    led_cuts = None
    for lx, ly in ((10.20, -14.80), (35.00, +10.20)):
        c = Cylinder(radius=1.30, height=ROOF_T - 0.20, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((lx, ly, LID_CEIL_Z - 0.10))
        led_cuts = c if led_cuts is None else (led_cuts + c)

    d1 = extrude(Plane.XY.offset(H_TOTAL - 0.40) * Text("ARMORY", font_size=3.6, font_style=FontStyle.BOLD, align=(Align.CENTER, Align.CENTER)), amount=0.60).rotate(Axis.Z, 180.0).translate((16.0, +4.0, 0.0))
    d2 = extrude(Plane.XY.offset(H_TOTAL - 0.40) * Text("vX", font_size=3.4, font_style=FontStyle.BOLD, align=(Align.CENTER, Align.CENTER)), amount=0.60).rotate(Axis.Z, 180.0).translate((16.0, +9.0, 0.0))

    lm = (lid_base - u_slot - hinge_rel - pogo_win - led_cuts - usb_cut - d1 - d2) + nub
    lid_print = lm.rotate(Axis.Y, 180.0).translate((ENC_L, 0.0, H_TOTAL))

    inter = base.intersect(lm)
    vol = sum(s.volume for s in inter.solids()) if inter and hasattr(inter, "solids") and len(inter.solids()) > 0 else 0.0
    print(f"Version X Sandbox Mated Interference: {vol:.6f} mm^3")
    assert vol < 0.15, f"Version X collision: {vol:.4f} mm^3"

    os.makedirs(SANDBOX_DIR, exist_ok=True)
    b_path = os.path.join(SANDBOX_DIR, "armoryclicker_vx_base.step")
    l_path = os.path.join(SANDBOX_DIR, "armoryclicker_vx_lid.step")
    export_step(base, b_path)
    export_step(lid_print, l_path)
    print(f"Exported Version X sandbox STEPs:\n  {b_path}\n  {l_path}")

    os.makedirs(SCRATCH_DIR, exist_ok=True)
    vx_spec = {
        "project": "ArmoryClicker vX (Version X) JLCPCB Single-Board Concept (45.8 x 38.4 x 8.95 mm)",
        "title": "ArmoryClicker vX — Shrunken JLCPCB Single-Board Pod",
        "architecture": "method2",
        "uses_wire_combs": False,
        "has_usb_port": True,
        "has_electronics": True,
        "has_z0_deboss": False,
        "well_floor_z": FLOOR_T,
        "mated_lid_translate_z": H_TOTAL,
        "pier_slice_z": 1.80,
        "comb_slice_z": 3.50,
        "longitudinal_slice_x": round(SW1_XY[0], 2),
        "transverse_slice_y": round(HAPTIC_XY[1], 2),
        "z_budget": {"required_stack_mm": 7.35, "max_excess_mm": 1.80},
        "xy_compactness_exempt": True,
        "lid_snaps": snaps_spec,
        "chip_pockets": [
            {"name": "LP502030_LiPo_Bay", "min": [LIPO_X0 + 0.5, LIPO_Y0 + 0.5, 1.5], "max": [LIPO_X1 - 0.5, LIPO_Y1 - 0.5, 4.0]},
        ],
    }
    vx_spec_path = os.path.join(SCRATCH_DIR, "armoryclicker_vx_spec.json")
    with open(vx_spec_path, "w", encoding="utf-8") as fp:
        json.dump(vx_spec, fp, indent=2)
    print(f"Wrote Version X Gate-4 spec JSON: {vx_spec_path}")


if __name__ == "__main__":
    build_vx_sandbox()
