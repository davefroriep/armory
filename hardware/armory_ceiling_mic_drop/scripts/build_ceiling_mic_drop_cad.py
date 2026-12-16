"""Parametric CAD generator for the Armory Ceiling Mic Drop (Rev v1.0 — INMP441 + Cat5e Zip-Tie Drop).

Builds both printable components in Unified Mated Coordinates (DRC 34):
  - Part 1 (P1 Base, armory_mic_drop_base.step): Wiring deck, 6 aligned INMP441 through-bores w/ 45-deg funnels,
    40-deg conical center MEMS pocket, GND 3-wire splice trough, 47-ohm resistor cradle, and slotted cantilever snap tabs.
  - Part 2 (P2 Cap, armory_mic_drop_cap.step): Top Ø6.20 mm Cat5e entry bore, internal keyhole zip-tie stop collar,
    bold debossed "MIC" / "v1.0" labels, and mating snap grooves; rotated 180 deg around Axis.Y to rest roof-down at Z=0.

Also emits:
  - Gate 4 spec JSON into the artifact scratch directory (never inside models/).
  - DRC 42 2-Panel KiCad-style Workbench Wiring Blueprint (SVG + PNG) into the artifact directory.
"""

from __future__ import annotations

import argparse
import html
import json
import math
import os
import sys
from pathlib import Path

from build123d import (
    Align,
    Axis,
    Box,
    Cone,
    Cylinder,
    FontStyle,
    GeomType,
    Location,
    Mode,
    Plane,
    RectangleRounded,
    Solid,
    Text,
    chamfer,
    export_step,
    extrude,
    loft,
    section,
)

# ---------------------------------------------------------------------------
# Parametric Dimensions (mm) — Unified Mated Coordinate System (Z=0 = Acoustic Face)
# ---------------------------------------------------------------------------
REV_LABEL = "v1.0"

L_X = 28.00
W_Y = 26.00
HALF_X = 0.5 * L_X       # 14.00
HALF_Y = 0.5 * W_Y       # 13.00
R_OUT = 6.00             # Flat straight spans: X in [-8, +8] (16 mm), Y in [-7, +7] (14 mm)

WALL_T = 3.20
SKIRT_T = 1.65
RADIAL_CLR = 0.10
TONGUE_T = 1.45          # 1.65 + 0.10 + 1.45 = 3.20 mm
INNER_HALF_X = HALF_X - WALL_T   # 10.80
INNER_HALF_Y = HALF_Y - WALL_T   # 9.80
INNER_R = max(1.0, R_OUT - WALL_T)  # 2.80

T_FLOOR = 3.00           # Well floor Z = 3.00 mm (1.30 mm solid PETG above 1.70 mm MEMS pocket)
H_BASE = 9.40            # Split line at Z = 9.40 mm
TONGUE_H = 3.40          # Base tongue Z = 9.40..12.80 mm
ROOF_T = 2.00            # Cap solid roof Z = 15.80..17.80 mm
H_TOTAL = 17.80

# DRC 10 Slotted Cantilever Positive-Click Snap Tabs (centered at X=0 on -Y and +Y walls)
SNAP_TAB_W = 8.40
SNAP_SLOT_W = 0.80
SNAP_SLOT_Z0 = H_BASE + 0.25      # 9.65 mm
SNAP_BARB_PROUD = 0.55            # TONGUE outer face |Y|=11.25 -> barb peak |Y|=11.80 (0.45 mm net interference)
SNAP_SHLD_Z0 = H_BASE + 1.35      # 10.75 mm -> 1.35 mm solid Lid retaining lip (> 1.15 mm!)
SNAP_CREST_Z0 = SNAP_SHLD_Z0 + SNAP_BARB_PROUD  # 11.30 mm (45-deg locking shoulder)
SNAP_CREST_Z1 = SNAP_CREST_Z0 + 0.60            # 11.90 mm (0.60 mm flat crest)
SNAP_TOP_Z1 = SNAP_CREST_Z1 + 0.80              # 12.70 mm (~34.5-deg top lead-in ramp)

# INMP441 Breakout Footprint (Calibrated defaults; verify row pitch with calipers before printing)
INMP_PCB_DIA = 14.00
INMP_ROW_PITCH = 10.16   # X = +/-5.08 mm  [VERIFY WITH CALIPERS BEFORE PRINTING]
INMP_PIN_PITCH = 2.54    # Y = -2.54, 0.00, +2.54 mm
BORE_DIA = 1.35          # 24 AWG solid Cat5 conductor slip fit
FUNNEL_TOP_DIA = 2.20
FUNNEL_BOT_DIA = 1.75

# MEMS-can conical relief pocket at (0, 0, Z=0..1.70) — 43.3 deg from vertical (zero overhang)
MEMS_POCKET_BOT_R = 3.30  # Ø6.60 mm at Z=0
MEMS_POCKET_TOP_R = 1.70  # Ø3.40 mm at Z=1.70
MEMS_POCKET_H = 1.70

# P2 Cat5e entry & internal keyhole zip-tie collar
CABLE_BORE_DIA = 6.20    # Cat5e jacket Ø5.5-6.0 mm
COLLAR_Z0 = 11.60        # 4.20 mm tall down from Z=15.80 roof underside
COLLAR_INNER_R = 4.60    # Ø9.20 mm zip-tie band seat
COLLAR_OUTER_R = 6.20
RATCHET_X1 = 7.40        # +X ratchet head pocket X = 0..7.40, Y in [-2.30, +2.30]
RATCHET_HALF_Y = 2.30
COLLAR_WALL = 1.60

# Pin coordinates looking from +Z down into P1 wiring bay (MEMS-can UP toward P1, gold port DOWN)
INMP_PINS = [
    ("GND", -0.5 * INMP_ROW_PITCH, +INMP_PIN_PITCH, "#111827", "Cat5 Blu/Org/Grn (P2+P5+P6)"),
    ("VDD", -0.5 * INMP_ROW_PITCH, 0.0,             "#dc2626", "Cat5 Brn/W (P7 3.3V)"),
    ("SD",  -0.5 * INMP_ROW_PITCH, -INMP_PIN_PITCH, "#2563eb", "47Ω <- Cat5 Blu (P4 SD)"),
    ("L/R", +0.5 * INMP_ROW_PITCH, +INMP_PIN_PITCH, "#92400e", "Cat5 Brn (P8 Hub L/R)"),
    ("WS",  +0.5 * INMP_ROW_PITCH, 0.0,             "#16a34a", "Cat5 Grn/W (P3 WS)"),
    ("SCK", +0.5 * INMP_ROW_PITCH, -INMP_PIN_PITCH, "#ea580c", "Cat5 Org/W (P1 SCK)"),
]


def _squircle_prism(lx: float, wy: float, r: float, z0: float, z1: float) -> Solid:
    sk = RectangleRounded(lx, wy, r)
    return extrude(sk, amount=(z1 - z0)).translate((0.0, 0.0, z0))


def _pos_box(x0: float, x1: float, y0: float, y1: float, z0: float, z1: float) -> Solid:
    return Box(x1 - x0, y1 - y0, z1 - z0, align=(Align.MIN, Align.MIN, Align.MIN)).translate((x0, y0, z0))


def _build_snap_barb(side_y: int) -> Solid:
    """Lofted DRC 10 cantilever snap barb on Base tongue outer wall."""
    sy = float(side_y)
    y_in = sy * (HALF_Y - SKIRT_T - RADIAL_CLR - 0.15)  # embed 0.15 mm cleanly into tongue
    y_face = sy * (HALF_Y - SKIRT_T - RADIAL_CLR)       # 11.25 mm
    y_peak = sy * (HALF_Y - SKIRT_T - RADIAL_CLR + SNAP_BARB_PROUD)  # 11.80 mm
    hw = 0.5 * SNAP_TAB_W

    def _rect_z(z: float, y_out: float):
        y0, y1 = (min(y_in, y_out), max(y_in, y_out))
        return Plane.XY.offset(z) * RectangleRounded(2.0 * hw, y1 - y0, 0.05).translate((0.0, 0.5 * (y0 + y1)))

    # 3 segments (45-deg lower shoulder, vertical crest, 34.5-deg top ramp) unioned seamlessly
    s1 = loft([_rect_z(SNAP_SHLD_Z0, y_face), _rect_z(SNAP_CREST_Z0, y_peak)], ruled=True)
    s2 = _pos_box(-hw, +hw, min(y_in, y_peak), max(y_in, y_peak), SNAP_CREST_Z0, SNAP_CREST_Z1)
    s3 = loft([_rect_z(SNAP_CREST_Z1, y_peak), _rect_z(SNAP_TOP_Z1, y_face)], ruled=True)
    return s1 + s2 + s3


def _build_lid_snap_groove(side_y: int) -> Solid:
    """Matching Lid skirt recess + 0.06 mm radial clearance & 1.30 mm locking lip below."""
    sy = float(side_y)
    y_in = sy * (HALF_Y - SKIRT_T - 0.25)   # breaks cleanly into inner skirt bore
    y_out = sy * (HALF_Y - SKIRT_T + SNAP_BARB_PROUD + 0.02)  # 11.87 mm (leaves 1.13 mm >= 1.10 mm backing)
    y_face = sy * (HALF_Y - SKIRT_T)        # 11.35 mm
    hw = 0.5 * SNAP_TAB_W + 0.18

    def _rect_z(z: float, y_lim: float):
        y0, y1 = (min(y_in, y_lim), max(y_in, y_lim))
        return Plane.XY.offset(z) * RectangleRounded(2.0 * hw, y1 - y0, 0.05).translate((0.0, 0.5 * (y0 + y1)))

    g1 = loft([_rect_z(SNAP_SHLD_Z0 - 0.06, y_face), _rect_z(SNAP_CREST_Z0 - 0.06, y_out)], ruled=True)
    g2 = _pos_box(-hw, +hw, min(y_in, y_out), max(y_in, y_out), SNAP_CREST_Z0 - 0.06, SNAP_CREST_Z1 + 0.06)
    g3 = loft([_rect_z(SNAP_CREST_Z1 + 0.06, y_out), _rect_z(SNAP_TOP_Z1 + 0.08, y_face)], ruled=True)
    return g1 + g2 + g3


def build_parts() -> tuple[Solid, Solid, Solid]:
    """Build P1 Base, P2 Cap (mated), and P2 Cap (printable roof-down at Z=0)."""
    # ------------------------------------------------------------------
    # PART 1: P1 Base (Z = 0.00..9.40 mm + Tongue Z = 9.40..12.80 mm)
    # ------------------------------------------------------------------
    base = _squircle_prism(L_X, W_Y, R_OUT, 0.0, H_BASE)

    # Anti-elephant-foot chamfer at Z=0 outer perimeter (DRC 29)
    z0_outer_edges = [
        e for e in base.edges()
        if abs(e.bounding_box().min.Z) < 0.05 and abs(e.bounding_box().max.Z) < 0.05
    ]
    base = chamfer(z0_outer_edges, length=0.80)

    # Interior cavity (Z = 3.00..9.45 mm)
    cavity = _squircle_prism(2.0 * INNER_HALF_X, 2.0 * INNER_HALF_Y, INNER_R, T_FLOOR, H_BASE + 0.10)
    base = base - cavity

    # Tall stepped perimeter tongue (Z = 9.40..12.80 mm)
    t_out_x = 2.0 * (HALF_X - SKIRT_T - RADIAL_CLR)  # 24.50
    t_out_y = 2.0 * (HALF_Y - SKIRT_T - RADIAL_CLR)  # 22.50
    t_out_r = max(1.0, R_OUT - SKIRT_T - RADIAL_CLR)
    tongue_outer = _squircle_prism(t_out_x, t_out_y, t_out_r, H_BASE - 0.10, H_BASE + TONGUE_H)
    tongue_inner = _squircle_prism(2.0 * INNER_HALF_X, 2.0 * INNER_HALF_Y, INNER_R, H_BASE - 0.20, H_BASE + TONGUE_H + 0.10)
    tongue = tongue_outer - tongue_inner
    base = base + tongue

    # DRC 10 Slotted cantilever snap barbs + 0.80 mm flanking relief slots on -Y & +Y
    hw = 0.5 * SNAP_TAB_W
    for sy in (-1, +1):
        base = base + _build_snap_barb(sy)
        y_lo = sy * (INNER_HALF_Y - 0.20)
        y_hi = sy * (HALF_Y - SKIRT_T + 0.30)
        ym0, ym1 = min(y_lo, y_hi), max(y_lo, y_hi)
        for sx in (-1, +1):
            x_sl0 = sx * hw if sx > 0 else -(hw + SNAP_SLOT_W)
            x_sl1 = (hw + SNAP_SLOT_W) if sx > 0 else -hw
            base = base - _pos_box(x_sl0, x_sl1, ym0, ym1, SNAP_SLOT_Z0, H_BASE + TONGUE_H + 0.20)

    # Central 43.3-deg conical MEMS relief pocket at (0, 0, Z=0..1.70) — zero overhang
    mems_cone = Cone(
        bottom_radius=MEMS_POCKET_BOT_R,
        top_radius=MEMS_POCKET_TOP_R,
        height=MEMS_POCKET_H + 0.10,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).translate((0.0, 0.0, -0.05))
    # Subtle Z=0 lip chamfer? Keep MEMS_POCKET_BOT_R sharp at Z=0 so bed area stays crisp
    base = base - mems_cone

    # 6 Aligned INMP441 through-bores + dual conical funnels (DRC 19)
    for _nm, px, py, _col, _desc in INMP_PINS:
        bore = Cylinder(
            radius=0.5 * BORE_DIA,
            height=T_FLOOR + 0.20,
            align=(Align.CENTER, Align.CENTER, Align.MIN),
        ).translate((px, py, -0.10))
        top_funnel = Cone(
            bottom_radius=0.5 * BORE_DIA,
            top_radius=0.5 * FUNNEL_TOP_DIA,
            height=0.45,
            align=(Align.CENTER, Align.CENTER, Align.MIN),
        ).translate((px, py, T_FLOOR - 0.42))
        bot_funnel = Cone(
            bottom_radius=0.5 * FUNNEL_BOT_DIA,
            top_radius=0.5 * BORE_DIA,
            height=0.22,
            align=(Align.CENTER, Align.CENTER, Align.MIN),
        ).translate((px, py, -0.01))
        base = base - bore - top_funnel - bot_funnel

    # GND 3-wire splice trough on -X/+Y side (DRC 17): X in [-10.80, -7.40], Y in [+1.60, +8.00]
    gnd_rib = _pos_box(-7.40, -6.40, +0.60, +8.00, T_FLOOR - 0.10, 6.40)
    gnd_end = _pos_box(-10.85, -6.40, +0.60, +1.60, T_FLOOR - 0.10, 6.40)
    # 2.00 mm open-top wire exit slot aligned with GND bore Y=+2.54
    gnd_notch = _pos_box(-7.50, -6.30, +1.54, +3.54, T_FLOOR + 0.01, 6.50)
    base = base + ((gnd_rib + gnd_end) - gnd_notch)

    # 47-ohm axial resistor cradle on -Y side: X in [-6.80, -0.60], Y in [-9.80, -6.80]
    res_rib = _pos_box(-7.80, +0.40, -6.80, -5.80, T_FLOOR - 0.10, 6.00)
    res_w0 = _pos_box(-7.80, -6.80, -9.85, -5.80, T_FLOOR - 0.10, 6.00)
    res_w1 = _pos_box(-0.60, +0.40, -9.85, -5.80, T_FLOOR - 0.10, 6.00)
    res_slot0 = _pos_box(-7.90, -6.70, -9.00, -7.60, T_FLOOR + 0.01, 6.10)
    res_slot1 = _pos_box(-0.70, +0.50, -9.00, -7.60, T_FLOOR + 0.01, 6.10)
    base = base + ((res_rib + res_w0 + res_w1) - res_slot0 - res_slot1)

    # Clip internal ribs cleanly to inner cavity profile so rounded corners never protrude
    base = base & _squircle_prism(L_X, W_Y, R_OUT, 0.0, H_BASE + TONGUE_H)

    # ------------------------------------------------------------------
    # PART 2: P2 Cap in Unified Mated Coordinates (Z = 9.40..17.80 mm)
    # ------------------------------------------------------------------
    cap_mated = _squircle_prism(L_X, W_Y, R_OUT, H_BASE, H_TOTAL)

    # Anti-elephant-foot chamfer at top exterior face (becomes Z=0 on build plate!)
    top_outer_edges = [
        e for e in cap_mated.edges()
        if abs(e.bounding_box().min.Z - H_TOTAL) < 0.05 and abs(e.bounding_box().max.Z - H_TOTAL) < 0.05
    ]
    cap_mated = chamfer(top_outer_edges, length=0.80)

    # Subtract skirt inner bore (Z = 9.40..15.80 mm)
    skirt_bore = _squircle_prism(
        2.0 * (HALF_X - SKIRT_T),
        2.0 * (HALF_Y - SKIRT_T),
        max(1.0, R_OUT - SKIRT_T),
        H_BASE - 0.10,
        H_TOTAL - ROOF_T,
    )
    cap_mated = cap_mated - skirt_bore

    # Subtract mating DRC 10 snap grooves on -Y & +Y inner skirts
    for sy in (-1, +1):
        cap_mated = cap_mated - _build_lid_snap_groove(sy)

    # Internal keyhole zip-tie stop collar (Z_mated = 11.60..15.80 mm -> prints +Z roof-down with 0 overhangs)
    collar_outer = (
        Cylinder(radius=COLLAR_OUTER_R, height=(H_TOTAL - ROOF_T + 0.15) - COLLAR_Z0, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((0.0, 0.0, COLLAR_Z0))
        + _pos_box(0.0, RATCHET_X1 + COLLAR_WALL, -(RATCHET_HALF_Y + COLLAR_WALL), +(RATCHET_HALF_Y + COLLAR_WALL), COLLAR_Z0, H_TOTAL - ROOF_T + 0.15)
    )
    collar_inner = (
        Cylinder(radius=COLLAR_INNER_R, height=(H_TOTAL - ROOF_T + 0.30) - COLLAR_Z0, align=(Align.CENTER, Align.CENTER, Align.MIN)).translate((0.0, 0.0, COLLAR_Z0 - 0.10))
        + _pos_box(0.0, RATCHET_X1, -RATCHET_HALF_Y, +RATCHET_HALF_Y, COLLAR_Z0 - 0.10, H_TOTAL - ROOF_T + 0.25)
    )
    cap_mated = cap_mated + (collar_outer - collar_inner)

    # Central Ø6.20 mm Cat5e pass-through bore + top 0.60 mm exterior chamfer
    cat5_bore = Cylinder(
        radius=0.5 * CABLE_BORE_DIA,
        height=ROOF_T + 0.40,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).translate((0.0, 0.0, H_TOTAL - ROOF_T - 0.20))
    cat5_top_chamfer = Cone(
        bottom_radius=0.5 * CABLE_BORE_DIA,
        top_radius=0.5 * CABLE_BORE_DIA + 0.60,
        height=0.65,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).translate((0.0, 0.0, H_TOTAL - 0.60))
    cap_mated = cap_mated - cat5_bore - cat5_top_chamfer

    # Bold debossed labels on top exterior face (Z = 17.40..17.80 -> 1.60 mm >= 1.20 mm roof backing)
    for label_txt, ly in (("MIC", +7.50), (REV_LABEL, -7.50)):
        txt_sk = Plane.XY.offset(H_TOTAL - 0.40) * Text(label_txt, font_size=4.80, font="Arial", font_style=FontStyle.BOLD).translate((0.0, ly))
        txt_cut = extrude(txt_sk, amount=0.50)
        cap_mated = cap_mated - txt_cut

    # Printable Cap orientation: rotate 180 deg around Axis.Y and seat roof-down at Z=0
    cap_printable = cap_mated.rotate(Axis.Y, 180)
    cap_bb = cap_printable.bounding_box()
    cap_printable = cap_printable.translate((0.0, 0.0, -cap_bb.min.Z))

    return base, cap_mated, cap_printable


def write_gate4_spec_json(spec_path: Path) -> None:
    """Write Gate 4 verify_cad_kernel.py spec JSON outside models/."""
    gnd_bore = (-0.5 * INMP_ROW_PITCH, +INMP_PIN_PITCH)
    sd_bore = (-0.5 * INMP_ROW_PITCH, -INMP_PIN_PITCH)
    wire_routes = []
    for nm, px, py, _col, _desc in INMP_PINS:
        # Probe open bore from above deck down through Z=0.05 (must stay 100% open air)
        wire_routes.append({
            "net": nm,
            "points": [[px, py, 5.50], [px, py, 2.80], [px, py, 0.10]],
        })
    # Extra route probes: GND trough -> exit notch -> GND bore; Resistor cradle -> SD bore
    wire_routes.append({
        "net": "GND_SPLICE_EXIT",
        "points": [[-9.10, +5.00, 4.50], [-9.10, +2.54, 4.50], [-6.90, +2.54, 4.50], [gnd_bore[0], gnd_bore[1], 4.50]],
    })
    wire_routes.append({
        "net": "RES_47R_TO_SD",
        "points": [[-3.70, -8.30, 4.50], [-7.30, -8.30, 4.50], [-8.80, -8.30, 4.50], [-8.80, -4.50, 4.50], [sd_bore[0], sd_bore[1], 4.50]],
    })

    spec = {
        "project": "Armory Ceiling Mic Drop",
        "revision": REV_LABEL,
        "has_usb_port": False,
        "has_z0_deboss": False,
        "xy_compactness_exempt": True,
        "well_floor_z": T_FLOOR,
        "split_z": H_BASE,
        "mated_lid_translate_z": H_TOTAL,
        "z_budget": {
            "required_stack_mm": 16.00,
            "max_excess_mm": 2.00,
        },
        "components": [
            {"label": "47R 1/4W Resistor (Topside)", "x": -6.8, "y": -9.8, "w": 6.2, "h": 3.0},
            {"label": "GND 3-Wire Splice Bus (Topside)", "x": -10.8, "y": +1.6, "w": 3.4, "h": 6.4},
        ],
        "chip_pockets": [
            {"name": "GND_Splice_Trough", "min": [-10.60, +1.80, T_FLOOR + 0.20], "max": [-7.60, +7.80, 6.20]},
            {"name": "Resistor_47R_Cradle", "min": [-6.60, -9.60, T_FLOOR + 0.20], "max": [-0.80, -7.00, 5.80]},
        ],
        "wire_routes_3d": wire_routes,
        "lid_snaps": [
            {
                "name": "South (-Y) Snap Tab",
                "tongue_h": TONGUE_H,
                "net_interference_mm": SNAP_BARB_PROUD - RADIAL_CLR,
                "bead_peak_pt": [0.0, -(HALF_Y - SKIRT_T - RADIAL_CLR + SNAP_BARB_PROUD - 0.08), 0.5 * (SNAP_CREST_Z0 + SNAP_CREST_Z1)],
                "lid_lip_pt": [0.0, -(HALF_Y - 0.5 * SKIRT_T), 0.5 * (H_BASE + SNAP_SHLD_Z0)],
            },
            {
                "name": "North (+Y) Snap Tab",
                "tongue_h": TONGUE_H,
                "net_interference_mm": SNAP_BARB_PROUD - RADIAL_CLR,
                "bead_peak_pt": [0.0, +(HALF_Y - SKIRT_T - RADIAL_CLR + SNAP_BARB_PROUD - 0.08), 0.5 * (SNAP_CREST_Z0 + SNAP_CREST_Z1)],
                "lid_lip_pt": [0.0, +(HALF_Y - 0.5 * SKIRT_T), 0.5 * (H_BASE + SNAP_SHLD_Z0)],
            },
        ],
    }
    spec_path.parent.mkdir(parents=True, exist_ok=True)
    spec_path.write_text(json.dumps(spec, indent=2), encoding="utf-8")


def _extract_section_loops(solid: Solid, z_plane: float) -> list[list[tuple[float, float]]]:
    """Slice BRep solid at z_plane and return polylines of face outer wires for DRC 42 SVG."""
    sec = section(solid, section_by=Plane.XY.offset(z_plane))
    loops: list[list[tuple[float, float]]] = []
    if not sec:
        return loops
    for f in sec.faces():
        for w in [f.outer_wire(), *f.inner_wires()]:
            pts: list[tuple[float, float]] = []
            for e in w.edges():
                n_sub = 2 if e.geom_type == GeomType.LINE else 14
                ep = e.positions([i / float(n_sub) for i in range(n_sub + 1)])
                for p in ep:
                    if not pts or math.hypot(p.X - pts[-1][0], p.Y - pts[-1][1]) > 0.02:
                        pts.append((p.X, p.Y))
            if len(pts) >= 3:
                loops.append(pts)
    return loops


def generate_wiring_blueprint(base: Solid, cap_mated: Solid, out_svg: Path, out_png: Path) -> None:
    """Generate DRC 42 2-Panel KiCad-style Workbench Wiring Blueprint (SVG + PNG)."""
    import cairosvg

    w_svg, h_svg = 1600, 960
    scale = 15.0
    p1_cx, p1_cy = 404.0, 465.0
    p2_cx, p2_cy = 1196.0, 465.0

    def pt1(x: float, y: float) -> tuple[float, float]:
        # Panel 1: Topside view (+X right, +Y up -> SVG y down)
        return (p1_cx + x * scale, p1_cy - y * scale)

    def pt2(x: float, y: float) -> tuple[float, float]:
        # Panel 2: Flipped Left<->Right (flip around Y axis so +Y stays UP on bench flip!)
        return (p2_cx - x * scale, p2_cy - y * scale)

    def poly_path(pts: list[tuple[float, float]], mapper) -> str:
        mapped = [mapper(x, y) for x, y in pts]
        d = [f"M {mapped[0][0]:.1f} {mapped[0][1]:.1f}"]
        for mx, my in mapped[1:]:
            d.append(f"L {mx:.1f} {my:.1f}")
        d.append("Z")
        return " ".join(d)

    # Real BRep section loops for Panel 1 (Z=4.20 ribs) and Panel 2 (Z=0.10 underside)
    base_loops_top = _extract_section_loops(base, 4.20)
    base_loops_bot = _extract_section_loops(base, 0.10)
    cap_loops_collar = _extract_section_loops(cap_mated, 13.50)

    elems: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w_svg}" height="{h_svg}" viewBox="0 0 {w_svg} {h_svg}">',
        '<rect width="100%" height="100%" fill="#f8fafc" />',
        # Header banner
        '<rect x="24" y="20" width="1552" height="72" rx="12" fill="#0f172a" />',
        f'<text x="50" y="53" font-family="Segoe UI, Arial, sans-serif" font-size="24" font-weight="800" fill="#ffffff">'
        f'Armory Ceiling Mic Drop ({REV_LABEL}) — Workbench Wiring &amp; Drop-On-Pins Blueprint (DRC 42)</text>',
        '<text x="50" y="77" font-family="Segoe UI, Arial, sans-serif" font-size="14" fill="#cbd5e1">'
        '28.0 × 26.0 × 17.8 mm PETG · T568B Cat5e Pigtail Entry · 3-Wire GND Bus Trough + 47Ω SD Filter · Direct Drop-On-Pins INMP441</text>',
        # Panel frames
        '<rect x="24" y="108" width="760" height="670" rx="12" fill="#ffffff" stroke="#cbd5e1" stroke-width="2" />',
        '<rect x="816" y="108" width="760" height="670" rx="12" fill="#ffffff" stroke="#cbd5e1" stroke-width="2" />',
        '<text x="404" y="140" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="18" font-weight="700" fill="#0f172a">'
        'PANEL 1 — Topside Wiring Bay (Open P1 Cavity, Z = 4.2 mm Slice)</text>',
        '<text x="404" y="162" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="13" fill="#475569">'
        'Feed pre-stripped Cat5e strands down funneled bores; twist 3× GND in trough; seat 47Ω in cradle</text>',
        '<text x="1196" y="140" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="18" font-weight="700" fill="#0f172a">'
        'PANEL 2 — Flipped Underside (Z = 0.0 mm Acoustic Face, Left↔Right Flip)</text>',
        '<text x="1196" y="162" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="13" fill="#475569">'
        'Flip P1 left-to-right on bench: 6 copper tails stick UP like header pins — drop INMP441 (gold port UP) &amp; solder</text>',
    ]

    # Orientation markers on both panels (kept cleanly above/below pin callout band)
    for cx_m, cy_m, is_p1 in ((p1_cx, p1_cy, True), (p2_cx, p2_cy, False)):
        top_lbl = "▲ +Y (NORTH SNAP TAB)"
        bot_lbl = "▼ -Y (SOUTH SNAP TAB / 47Ω SIDE)"
        left_lbl = "◄ -X (GND TROUGH)" if is_p1 else "◄ +X (SCK/WS/L-R)"
        right_lbl = "+X (SCK/WS/L-R) ►" if is_p1 else "-X (GND TROUGH) ►"
        elems.append(f'<text x="{cx_m}" y="{cy_m - 252}" text-anchor="middle" font-family="Consolas, monospace" font-size="12" font-weight="700" fill="#0369a1">{top_lbl}</text>')
        elems.append(f'<text x="{cx_m}" y="{cy_m + 245}" text-anchor="middle" font-family="Consolas, monospace" font-size="12" font-weight="700" fill="#0369a1">{bot_lbl}</text>')
        elems.append(f'<text x="{cx_m - 350}" y="{cy_m - 222}" text-anchor="start" font-family="Consolas, monospace" font-size="11.5" font-weight="700" fill="#64748b">{left_lbl}</text>')
        elems.append(f'<text x="{cx_m + 350}" y="{cy_m - 222}" text-anchor="end" font-family="Consolas, monospace" font-size="11.5" font-weight="700" fill="#64748b">{right_lbl}</text>')

    # Panel 1: Draw BRep outer wall + ribs
    for lp in base_loops_top:
        elems.append(f'<path d="{poly_path(lp, pt1)}" fill="#e2e8f0" fill-opacity="0.35" stroke="#334155" stroke-width="2" />')

    # Overlay P2 keyhole zip-tie collar footprint (dashed teal) centered in Panel 1
    for lp in cap_loops_collar:
        elems.append(f'<path d="{poly_path(lp, pt1)}" fill="none" stroke="#0d9488" stroke-width="1.8" stroke-dasharray="6 4" />')

    # Cat5e entry target circle at (0, 0) in Panel 1
    cx0, cy0 = pt1(0.0, 0.0)
    elems.append(f'<circle cx="{cx0:.1f}" cy="{cy0:.1f}" r="{0.5 * CABLE_BORE_DIA * scale:.1f}" fill="#f0fdfa" stroke="#0d9488" stroke-width="2" stroke-dasharray="4 3" />')
    elems.append(f'<text x="{cx0:.1f}" y="{cy0 - 5:.1f}" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="10.5" font-weight="700" fill="#0f766e">Cat5e Ø6.2</text>')
    elems.append(f'<text x="{cx0:.1f}" y="{cy0 + 10:.1f}" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="10" fill="#0f766e">+ Zip-Tie Collar</text>')

    # GND Trough highlight & 3 incoming wires
    gx0, gy0 = pt1(-10.80, +8.00)
    gw, gh = 3.40 * scale, 6.40 * scale
    elems.append(f'<rect x="{gx0:.1f}" y="{gy0:.1f}" width="{gw:.1f}" height="{gh:.1f}" rx="4" fill="#cbd5e1" fill-opacity="0.45" stroke="#0f172a" stroke-width="1.6" />')
    elems.append(f'<text x="{gx0 + gw/2:.1f}" y="{gy0 + 22:.1f}" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="10.5" font-weight="800" fill="#0f172a">GND</text>')
    elems.append(f'<text x="{gx0 + gw/2:.1f}" y="{gy0 + 36:.1f}" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="9.5" font-weight="700" fill="#334155">3-Wire</text>')
    elems.append(f'<text x="{gx0 + gw/2:.1f}" y="{gy0 + 49:.1f}" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="9.5" font-weight="700" fill="#334155">Trough</text>')

    # Resistor 47R artwork in cradle X=[-6.80..-0.60], Y=[-9.80..-6.80]
    rx0, ry0 = pt1(-6.80, -6.80)
    rx1, ry1 = pt1(-0.60, -9.80)
    rmx, rmy = 0.5 * (rx0 + rx1), 0.5 * (ry0 + ry1)
    elems.append(f'<line x1="{rx0 - 20:.1f}" y1="{rmy:.1f}" x2="{rx1 + 20:.1f}" y2="{rmy:.1f}" stroke="#475569" stroke-width="3.5" stroke-linecap="round" />')
    elems.append(f'<rect x="{rmx - 36:.1f}" y="{rmy - 12:.1f}" width="72" height="24" rx="8" fill="#fef3c7" stroke="#b45309" stroke-width="2" />')
    # 47-ohm color bands: Yellow-Violet-Black-Gold
    for bx, bcol in ((-22, "#eab308"), (-10, "#7c3aed"), (2, "#111827"), (18, "#ca8a04")):
        elems.append(f'<rect x="{rmx + bx:.1f}" y="{rmy - 11:.1f}" width="5" height="22" fill="{bcol}" />')
    elems.append(f'<text x="{rmx:.1f}" y="{rmy - 18:.1f}" text-anchor="middle" font-family="Consolas, monospace" font-size="11.5" font-weight="800" fill="#92400e">R1 47Ω (SD)</text>')

    # Route lines inside Panel 1
    # 3x GND wires -> trough -> GND bore
    gnd_px, gnd_py = pt1(-0.5 * INMP_ROW_PITCH, +INMP_PIN_PITCH)
    for dy_off, col_g in ((-16, "#16a34a"), (0, "#2563eb"), (+16, "#ea580c")):
        elems.append(f'<path d="M {cx0 - 14:.1f} {cy0 - 18:.1f} L {gx0 + 26:.1f} {gy0 + 24 + dy_off:.1f}" fill="none" stroke="{col_g}" stroke-width="2.4" stroke-dasharray="5 3" />')
    elems.append(f'<path d="M {gx0 + gw - 6:.1f} {gnd_py:.1f} L {gnd_px:.1f} {gnd_py:.1f}" fill="none" stroke="#111827" stroke-width="4.0" stroke-linecap="round" />')

    # P4 Blu -> R1 right lead -> R1 left lead -> SD bore
    sd_px, sd_py = pt1(-0.5 * INMP_ROW_PITCH, -INMP_PIN_PITCH)
    elems.append(f'<path d="M {cx0:.1f} {cy0 + 18:.1f} L {rx1 + 18:.1f} {rmy:.1f}" fill="none" stroke="#2563eb" stroke-width="3.0" />')
    elems.append(f'<path d="M {rx0 - 18:.1f} {rmy:.1f} L {sd_px - 42:.1f} {rmy:.1f} L {sd_px - 42:.1f} {sd_py:.1f} L {sd_px:.1f} {sd_py:.1f}" fill="none" stroke="#2563eb" stroke-width="3.2" stroke-linejoin="round" />')

    # Direct wires from Cat5 center to VDD, L/R, WS, SCK
    for nm, px, py, col, _desc in INMP_PINS:
        tx, ty = pt1(px, py)
        if nm not in ("GND", "SD"):
            elems.append(f'<path d="M {cx0:.1f} {cy0:.1f} L {tx:.1f} {ty:.1f}" fill="none" stroke="{col}" stroke-width="2.8" opacity="0.85" />')
        # Funnel + bore circle
        elems.append(f'<circle cx="{tx:.1f}" cy="{ty:.1f}" r="{0.5 * FUNNEL_TOP_DIA * scale:.1f}" fill="#fef9c3" stroke="#ca8a04" stroke-width="1.6" />')
        elems.append(f'<circle cx="{tx:.1f}" cy="{ty:.1f}" r="{0.5 * BORE_DIA * scale:.1f}" fill="#ffffff" stroke="{col}" stroke-width="2.4" />')

    # Margin callouts in Panel 1 (clear of ±14.0 wall & strictly inside Panel 1 frame)
    p1_callouts = [
        ("GND", -15.2, +5.2, "end"),
        ("VDD", -15.2, 0.0, "end"),
        ("SD",  -15.2, -5.2, "end"),
        ("L/R", +15.2, +5.2, "start"),
        ("WS",  +15.2, 0.0, "start"),
        ("SCK", +15.2, -5.2, "start"),
    ]
    pin_lookup = {nm: (px, py, col, desc) for nm, px, py, col, desc in INMP_PINS}
    for nm, lx, ly, anchor in p1_callouts:
        px, py, col, desc = pin_lookup[nm]
        sx, sy = pt1(px, py)
        ex, ey = pt1(lx, ly)
        elems.append(f'<line x1="{sx:.1f}" y1="{sy:.1f}" x2="{ex:.1f}" y2="{ey:.1f}" stroke="{col}" stroke-width="1.4" stroke-dasharray="3 2" />')
        dx_txt = -6 if anchor == "end" else 6
        elems.append(f'<text x="{ex + dx_txt:.1f}" y="{ey - 2:.1f}" text-anchor="{anchor}" font-family="Consolas, monospace" font-size="12.5" font-weight="800" fill="{col}">{html.escape(nm)}</text>')
        elems.append(f'<text x="{ex + dx_txt:.1f}" y="{ey + 12:.1f}" text-anchor="{anchor}" font-family="Segoe UI, Arial, sans-serif" font-size="10.5" fill="#475569">{html.escape(desc)}</text>')

    # Panel 2: Flipped Underside (Z = 0.0 mm face) + INMP441 gold-port PCB artwork
    for lp in base_loops_bot:
        elems.append(f'<path d="{poly_path(lp, pt2)}" fill="#e2e8f0" fill-opacity="0.45" stroke="#334155" stroke-width="2" />')

    # Draw INMP441 Ø14 mm PCB sitting over Z=0 face (gold acoustic port facing viewer UP!)
    u2x, u2y = pt2(0.0, 0.0)
    elems.append(f'<circle cx="{u2x:.1f}" cy="{u2y:.1f}" r="{0.5 * INMP_PCB_DIA * scale:.1f}" fill="#4c1d95" fill-opacity="0.88" stroke="#eab308" stroke-width="2.6" />')
    # Gold acoustic port ring at center
    elems.append(f'<circle cx="{u2x:.1f}" cy="{u2y:.1f}" r="{1.5 * scale:.1f}" fill="#fde047" stroke="#a16207" stroke-width="2" />')
    elems.append(f'<circle cx="{u2x:.1f}" cy="{u2y:.1f}" r="{0.5 * scale:.1f}" fill="#0f172a" />')
    elems.append(f'<text x="{u2x:.1f}" y="{u2y + 42:.1f}" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="10.5" font-weight="700" fill="#fef08a">GOLD PORT UP</text>')

    for nm, px, py, col, _desc in INMP_PINS:
        tx, ty = pt2(px, py)
        elems.append(f'<circle cx="{tx:.1f}" cy="{ty:.1f}" r="11" fill="#eab308" stroke="#713f12" stroke-width="1.8" />')
        elems.append(f'<circle cx="{tx:.1f}" cy="{ty:.1f}" r="4.5" fill="#d97706" stroke="#111827" stroke-width="1.2" />')

    # Panel 2 pin callouts (note Left<->Right flip: -X is on the right, +X is on the left!)
    p2_callouts = [
        ("L/R", +15.2, +5.2, "end"),
        ("WS",  +15.2, 0.0, "end"),
        ("SCK", +15.2, -5.2, "end"),
        ("GND", -15.2, +5.2, "start"),
        ("VDD", -15.2, 0.0, "start"),
        ("SD",  -15.2, -5.2, "start"),
    ]
    for nm, lx, ly, anchor in p2_callouts:
        px, py, col, _desc = pin_lookup[nm]
        sx, sy = pt2(px, py)
        ex, ey = pt2(lx, ly)
        elems.append(f'<line x1="{sx:.1f}" y1="{sy:.1f}" x2="{ex:.1f}" y2="{ey:.1f}" stroke="{col}" stroke-width="1.6" />')
        dx_txt = -6 if anchor == "end" else 6
        elems.append(f'<text x="{ex + dx_txt:.1f}" y="{ey + 4:.1f}" text-anchor="{anchor}" font-family="Consolas, monospace" font-size="13" font-weight="800" fill="{col}">{html.escape(nm)} (solder &amp; snip)</text>')

    # Bottom Reference Banner (zero-overlap zone)
    elems.extend([
        '<rect x="24" y="794" width="1552" height="146" rx="12" fill="#0f172a" />',
        '<text x="48" y="824" font-family="Segoe UI, Arial, sans-serif" font-size="16" font-weight="800" fill="#38bdf8">'
        'T568B Cat5e Pigtail &amp; Pre-Strip Guide (32 mm Jacket Strip, +5 mm Snip Margin)</text>',
        '<text x="48" y="852" font-family="Consolas, monospace" font-size="13.5" fill="#f8fafc">'
        'P1 Org/W → SCK (+5.08, -2.54)   |   P3 Grn/W → WS (+5.08, 0.00)    |   P4 Blu → 47Ω Resistor → SD (-5.08, -2.54)</text>',
        '<text x="48" y="878" font-family="Consolas, monospace" font-size="13.5" fill="#f8fafc">'
        'P7 Brn/W → VDD (-5.08, 0.00)    |   P8 Brn → L/R (+5.08, +2.54)    |   P2 Org + P5 Blu/W + P6 Grn → GND Trough → GND (-5.08, +2.54)</text>',
        '<text x="48" y="914" font-family="Segoe UI, Arial, sans-serif" font-size="13" font-weight="700" fill="#fbbf24">'
        'PRINT / CALIPER CHECK: Verify INMP441 pad row spacing = 10.16 mm (±5.08 mm) before printing. '
        'P1 prints Z=0 flat (MEMS pocket down); P2 prints roof-down Z=0; Supports OFF (PETG - Anti-Stringing + PETG - Strength 0.20mm).</text>',
        '</svg>',
    ])

    svg_text = "\n".join(elems)
    out_svg.parent.mkdir(parents=True, exist_ok=True)
    out_svg.write_text(svg_text, encoding="utf-8")
    cairosvg.svg2png(bytestring=svg_text.encode("utf-8"), write_to=str(out_png), scale=1.5)


def main() -> None:
    parser = argparse.ArgumentParser(description="Build Armory Ceiling Mic Drop v1.0 CAD + Gate 4 spec + DRC 42 blueprint.")
    parser.add_argument("--artifact-dir", default="", help="Conversation artifact directory for spec.json & DRC 42 blueprint.")
    args = parser.parse_args()

    proj_dir = Path(__file__).resolve().parent.parent
    models_dir = proj_dir / "models"
    models_dir.mkdir(parents=True, exist_ok=True)

    base, cap_mated, cap_print = build_parts()
    base_step = models_dir / "armory_mic_drop_base.step"
    cap_step = models_dir / "armory_mic_drop_cap.step"
    export_step(base, str(base_step))
    export_step(cap_print, str(cap_step))
    print(f"Exported Base STEP: {base_step} (vol={base.volume:.2f} mm^3)")
    print(f"Exported Cap  STEP: {cap_step} (vol={cap_print.volume:.2f} mm^3)")

    if args.artifact_dir:
        art_dir = Path(args.artifact_dir)
        spec_json = art_dir / "scratch" / "armory_mic_drop_spec.json"
        write_gate4_spec_json(spec_json)
        print(f"Wrote Gate 4 spec: {spec_json}")

        bp_svg = art_dir / "armory_mic_drop_v1_wiring_blueprint.svg"
        bp_png = art_dir / "armory_mic_drop_v1_wiring_blueprint.png"
        generate_wiring_blueprint(base, cap_mated, bp_svg, bp_png)
        print(f"Wrote DRC 42 blueprint: {bp_svg} & {bp_png}")


if __name__ == "__main__":
    main()
