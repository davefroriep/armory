"""
build_c6_carrier_pcb.py
Canonical KiCad 10 PCB Generator — ArmoryClicker vX-C6 JLCPCB XIAO ESP32-C6 Carrier Board.

Generates:
  - hardware/armory_strap_button/jlcpcb_c6_carrier/armoryclicker_c6_carrier.kicad_pcb
  - hardware/armory_strap_button/jlcpcb_c6_carrier/armoryclicker_c6_carrier.kicad_pro
  - hardware/armory_strap_button/jlcpcb_c6_carrier/jlcpcb_output/bom_jlcpcb.csv
  - hardware/armory_strap_button/jlcpcb_c6_carrier/jlcpcb_output/cpl_jlcpcb.csv
"""

import csv
import json
import math
import os
import uuid

OUT_DIR = os.path.dirname(os.path.abspath(__file__))
JLC_DIR = os.path.join(OUT_DIR, "jlcpcb_output")
os.makedirs(JLC_DIR, exist_ok=True)


def uid():
    return str(uuid.uuid4())


NETS = [
    (0, ""),
    (1, "GND"),
    (2, "VBAT"),
    (3, "ADC_A0"),
    (4, "BTN_D1"),
    (5, "I2S_SCK"),
    (6, "I2S_WS"),
    (7, "I2S_SD"),
    (8, "MIC_VDD"),
    (9, "HAPTIC_D10"),
    (10, "HAPTIC_GATE"),
    (11, "MOTOR_MINUS"),
]
NET_ID = {name: nid for nid, name in NETS}

# Board Outline & Cutouts (mm, KiCad coords: +Y = chin/USB-C, -Y = button/north)
BX0, BX1 = 4.55, 45.27
BY0, BY1 = -17.95, 18.05
LIPO_X1 = 24.70
LIPO_YK1 = 12.40   # 5.65 mm chin strip
MOT_CX, MOT_CY, MOT_R = 31.20, -11.40, 5.30
NPTH_HOLES = [
    (38.00, -16.10, 1.80),  # H1: North edge
    (31.50, -1.20, 1.80),   # H2: Under XIAO body (P2 pin stops flush @ PCB top)
]


def rot_xy(dx, dy, deg):
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    return (dx * c + dy * s, -dx * s + dy * c)


def make_pad(num, ptype, shape, lx, ly, w, h, layers, net_name="", drill=0.0, pad_rot=0.0, rratio=0.15):
    net_s = f'(net {NET_ID[net_name]} "{net_name}")' if net_name else ""
    drill_s = f"(drill {drill:.3f})" if drill > 0 else ""
    rr_s = f"(roundrect_rratio {rratio:.2f})" if shape == "roundrect" else ""
    lay_s = " ".join(f'"{l}"' for l in layers)
    rot_s = f" {pad_rot:.1f}" if abs(pad_rot) > 1e-6 else ""
    return (
        f'\t\t(pad "{num}" {ptype} {shape}\n'
        f'\t\t\t(at {lx:.4f} {ly:.4f}{rot_s})\n'
        f'\t\t\t(size {w:.3f} {h:.3f})\n'
        f'\t\t\t{drill_s}\n'
        f'\t\t\t(layers {lay_s})\n'
        f'\t\t\t{rr_s}\n'
        f'\t\t\t{net_s}\n'
        f'\t\t\t(uuid "{uid()}")\n'
        f'\t\t)'
    )


def fp_block(ref, val, fp_name, x, y, rot_deg, pads_local, fab_lines=(), attr="smd", desc=""):
    lines = [
        f'\t(footprint "{fp_name}"',
        f'\t\t(layer "F.Cu")',
        f'\t\t(uuid "{uid()}")',
        f'\t\t(at {x:.4f} {y:.4f} {rot_deg:.1f})',
        f'\t\t(attr {attr})',
        f'\t\t(property "Reference" "{ref}" (at 0 0 0) (layer "F.Fab") (hide yes) (uuid "{uid()}") (effects (font (size 0.8 0.8) (thickness 0.12))))',
        f'\t\t(property "Value" "{val}" (at 0 0 0) (layer "F.Fab") (hide yes) (uuid "{uid()}") (effects (font (size 0.8 0.8) (thickness 0.12))))',
        f'\t\t(property "Description" "{desc}" (at 0 0 0) (layer "F.Fab") (hide yes) (uuid "{uid()}") (effects (font (size 0.8 0.8) (thickness 0.12))))',
    ]
    for x0, y0, x1, y1, lay, w in fab_lines:
        lines.append(
            f'\t\t(fp_line (start {x0:.3f} {y0:.3f}) (end {x1:.3f} {y1:.3f}) '
            f'(stroke (width {w:.3f}) (type solid)) (layer "{lay}") (uuid "{uid()}"))'
        )
    lines.extend(pads_local)
    lines.append("\t)")
    return "\n".join(lines)


def gr_line(x0, y0, x1, y1, layer="Edge.Cuts", width=0.10):
    return (
        f'\t(gr_line (start {x0:.4f} {y0:.4f}) (end {x1:.4f} {y1:.4f}) '
        f'(stroke (width {width:.3f}) (type solid)) (layer "{layer}") (uuid "{uid()}"))'
    )


def gr_arc(x0, y0, xm, ym, x1, y1, layer="Edge.Cuts", width=0.10):
    return (
        f'\t(gr_arc (start {x0:.4f} {y0:.4f}) (mid {xm:.4f} {ym:.4f}) (end {x1:.4f} {y1:.4f}) '
        f'(stroke (width {width:.3f}) (type solid)) (layer "{layer}") (uuid "{uid()}"))'
    )


def gr_circle(cx, cy, r, layer="Edge.Cuts", width=0.10):
    return (
        f'\t(gr_circle (center {cx:.4f} {cy:.4f}) (end {cx + r:.4f} {cy:.4f}) '
        f'(stroke (width {width:.3f}) (type solid)) (fill none) (layer "{layer}") (uuid "{uid()}"))'
    )


def gr_text(txt, x, y, size=0.80, layer="F.SilkS", rot=0.0):
    mir = "(justify mirror)" if layer.startswith("B.") else ""
    return (
        f'\t(gr_text "{txt}" (at {x:.4f} {y:.4f} {rot:.1f}) (layer "{layer}") (uuid "{uid()}") '
        f'(effects (font (size {size:.2f} {size:.2f}) (thickness {max(0.15, size*0.18):.2f})) {mir}))'
    )


def seg(x0, y0, x1, y1, width, layer, net_name):
    return (
        f'\t(segment (start {x0:.4f} {y0:.4f}) (end {x1:.4f} {y1:.4f}) '
        f'(width {width:.3f}) (layer "{layer}") (net {NET_ID[net_name]}) (uuid "{uid()}"))'
    )


def trace(pts, width, layer, net_name):
    return [seg(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], width, layer, net_name) for i in range(len(pts) - 1)]


def via(x, y, net_name, size=0.50, drill=0.25):
    return (
        f'\t(via (at {x:.4f} {y:.4f}) (size {size:.3f}) (drill {drill:.3f}) '
        f'(layers "F.Cu" "B.Cu") (net {NET_ID[net_name]}) (uuid "{uid()}"))'
    )


# =============================================================================
# PLACEMENTS (U1 shifted -0.50 to X=35.30 -> 0.54 mm edge clearance on right!)
# =============================================================================
U1_CX, U1_CY, U1_ROT = 35.30, 7.50, 180.0
U1_MOD_CX, U1_MOD_CY = 8.89, -10.5185
U1_MOD_PADS = [
    ("1",  0.835, -18.12, 2.75, 2.00, "ADC_A0",     False),
    ("2",  0.835, -15.58, 2.75, 2.00, "BTN_D1",     False),
    ("3",  0.835, -13.04, 2.75, 2.00, "I2S_SCK",    False),
    ("4",  0.835, -10.50, 2.75, 2.00, "I2S_WS",     False),
    ("5",  0.835,  -7.96, 2.75, 2.00, "I2S_SD",     False),
    ("6",  0.835,  -5.42, 2.75, 2.00, "MIC_VDD",    False),
    ("7",  0.835,  -2.88, 2.75, 2.00, "",           False),
    ("8", 17.000,  -2.88, 2.75, 2.00, "",           False),
    ("9", 17.000,  -5.42, 2.75, 2.00, "",           False),
    ("10", 17.000, -7.96, 2.75, 2.00, "",           False),
    ("11", 17.000,-10.50, 2.75, 2.00, "HAPTIC_D10", False),
    ("12", 17.000,-13.04, 2.75, 2.00, "",           False),
    ("13", 17.000,-15.58, 2.75, 2.00, "GND",        False),
    ("14", 17.000,-18.12, 2.75, 2.00, "",           False),
    ("23", 7.1086, -4.9683, 1.90, 2.50, "VBAT",     True),
    ("24", 9.6486, -4.9683, 1.90, 2.50, "GND",      True),
]


def u1_pad_abs(num):
    for p in U1_MOD_PADS:
        if p[0] == num:
            rx, ry = rot_xy(p[1] - U1_MOD_CX, p[2] - U1_MOD_CY, U1_ROT)
            return (U1_CX + rx, U1_CY + ry)
    raise KeyError(num)


MK1_X, MK1_Y, MK1_ROT = 16.00, 14.95, 90.0
MK1_LOCAL = [
    ("1", +0.95, +1.50, 1.20, 0.75, "GND"),
    ("2", +0.95, +0.50, 1.20, 0.75, ""),
    ("3", +0.95, -0.50, 1.20, 0.75, "I2S_WS"),
    ("4", +0.95, -1.50, 1.20, 0.75, "MIC_VDD"),
    ("5", -0.95, -1.50, 1.20, 0.75, "GND"),
    ("6", -0.95, -0.50, 1.20, 0.75, "I2S_SCK"),
    ("7", -0.95, +0.50, 1.20, 0.75, "I2S_SD"),
    ("8", -0.95, +1.50, 1.20, 0.75, "MIC_VDD"),
]


def abs_pad(cx, cy, rot, local_list, num):
    for p in local_list:
        if p[0] == num:
            rx, ry = rot_xy(p[1], p[2], rot)
            return (cx + rx, cy + ry)
    raise KeyError(num)


C1_X, C1_Y, C1_ROT = 12.10, 14.95, 90.0
C1_LOCAL = [("1", -0.70, 0.0, 0.80, 0.90, "MIC_VDD"), ("2", +0.70, 0.0, 0.80, 0.90, "GND")]

SW1_X, SW1_Y, SW1_ROT = 41.00, -11.40, 0.0
SW1_LOCAL = [
    ("1", -3.00, -1.85, 1.00, 0.75, "BTN_D1"),
    ("2", +3.00, -1.85, 1.00, 0.75, "BTN_D1"),
    ("3", -3.00, +1.85, 1.00, 0.75, "GND"),
    ("4", +3.00, +1.85, 1.00, 0.75, "GND"),
]

Q1_X, Q1_Y, Q1_ROT = 39.20, -4.85, 0.0
Q1_LOCAL = [
    ("1", +1.00, +0.95, 1.00, 0.65, "HAPTIC_GATE"),
    ("2", +1.00, -0.95, 1.00, 0.65, "GND"),
    ("3", -1.00,  0.00, 1.00, 0.65, "MOTOR_MINUS"),
]

D1_X, D1_Y, D1_ROT = 31.20, -4.60, 0.0
D1_LOCAL = [
    ("1", -1.965, 0.0, 1.52, 1.68, "VBAT"),
    ("2", +1.965, 0.0, 1.52, 1.68, "MOTOR_MINUS"),
]

R3_X, R3_Y, R3_ROT = 43.00, -4.00, 0.0
R3_LOCAL = [("1", -0.753, 0.0, 0.806, 0.864, "HAPTIC_GATE"), ("2", +0.753, 0.0, 0.806, 0.864, "HAPTIC_D10")]

R4_X, R4_Y, R4_ROT = 43.00, -6.00, 0.0
R4_LOCAL = [("1", -0.753, 0.0, 0.806, 0.864, "HAPTIC_GATE"), ("2", +0.753, 0.0, 0.806, 0.864, "GND")]

R1_X, R1_Y, R1_ROT = 42.20, -16.10, 0.0
R1_LOCAL = [("1", -0.753, 0.0, 0.806, 0.864, "VBAT"), ("2", +0.753, 0.0, 0.806, 0.864, "ADC_A0")]

R2_X, R2_Y, R2_ROT = 42.20, -14.65, 0.0
R2_LOCAL = [("1", -0.753, 0.0, 0.806, 0.864, "GND"), ("2", +0.753, 0.0, 0.806, 0.864, "ADC_A0")]

WIRE_PADS = [
    ("J_BAT_P", "VBAT",         6.50, 15.20, 2.00, 2.60, 0.90),
    ("J_BAT_N", "GND",          9.30, 15.20, 2.00, 2.60, 0.90),
    ("J_MOT_P", "VBAT",        26.80, -4.60, 1.80, 1.80, 0.90),
    ("J_MOT_N", "MOTOR_MINUS", 35.50, -4.60, 1.80, 1.80, 0.90),
]


def build_board():
    out = []
    out.append('(kicad_pcb\n\t(version 20241229)\n\t(generator "build_c6_carrier_pcb.py")\n\t(generator_version "10.0")')
    out.append('\t(general\n\t\t(thickness 0.8)\n\t\t(legacy_teardrops no)\n\t)')
    out.append('\t(paper "A4")')
    out.append('\t(title_block\n\t\t(title "ArmoryClicker vX-C6 Carrier PCB")\n\t\t(date "2026-12-20")\n\t\t(rev "v1.0")\n\t\t(company "Froriep / Armory Fit")\n\t)')
    out.append('\t(layers\n\t\t(0 "F.Cu" signal)\n\t\t(31 "B.Cu" signal)\n\t\t(32 "B.Adhes" user "B.Adhesive")\n\t\t(33 "F.Adhes" user "F.Adhesive")\n\t\t(34 "B.Paste" user)\n\t\t(35 "F.Paste" user)\n\t\t(36 "B.SilkS" user "B.Silkscreen")\n\t\t(37 "F.SilkS" user "F.Silkscreen")\n\t\t(38 "B.Mask" user)\n\t\t(39 "F.Mask" user)\n\t\t(44 "Edge.Cuts" user)\n\t\t(46 "B.CrtYd" user "B.Courtyard")\n\t\t(47 "F.CrtYd" user "F.Courtyard")\n\t\t(48 "B.Fab" user)\n\t\t(49 "F.Fab" user)\n\t)')
    out.append('\t(setup\n\t\t(pad_to_mask_clearance 0.05)\n\t\t(allow_soldermask_bridges_in_footprints no)\n\t\t(pcbplotparams (layerselection 0x00010fc_ffffffff) (plot_on_all_layers_selection 0x0000000_00000000))\n\t)')

    for nid, name in NETS:
        out.append(f'\t(net {nid} "{name}")')

    r = 1.80
    d = r * (1.0 - math.sqrt(0.5))
    out.append(gr_line(LIPO_X1, BY0, BX1 - r, BY0))
    out.append(gr_arc(BX1 - r, BY0, BX1 - d, BY0 + d, BX1, BY0 + r))
    out.append(gr_line(BX1, BY0 + r, BX1, BY1 - r))
    out.append(gr_arc(BX1, BY1 - r, BX1 - d, BY1 - d, BX1 - r, BY1))
    out.append(gr_line(BX1 - r, BY1, BX0 + r, BY1))
    out.append(gr_arc(BX0 + r, BY1, BX0 + d, BY1 - d, BX0, BY1 - r))
    out.append(gr_line(BX0, BY1 - r, BX0, LIPO_YK1 + r))
    out.append(gr_arc(BX0, LIPO_YK1 + r, BX0 + d, LIPO_YK1 + d, BX0 + r, LIPO_YK1))
    out.append(gr_line(BX0 + r, LIPO_YK1, LIPO_X1 - r, LIPO_YK1))
    out.append(gr_arc(LIPO_X1 - r, LIPO_YK1, LIPO_X1 - d, LIPO_YK1 - d, LIPO_X1, LIPO_YK1 - r))
    out.append(gr_line(LIPO_X1, LIPO_YK1 - r, LIPO_X1, BY0))
    out.append(gr_circle(MOT_CX, MOT_CY, MOT_R))

    u1_pads = []
    for num, mx, my, w, h, net, is_pth in U1_MOD_PADS:
        lx, ly = mx - U1_MOD_CX, my - U1_MOD_CY
        if is_pth:
            u1_pads.append(make_pad(num, "thru_hole", "oval", lx, ly, w, h, ["*.Cu", "*.Mask"], net, drill=1.10, pad_rot=U1_ROT, rratio=0.25))
        else:
            u1_pads.append(make_pad(num, "smd", "roundrect", lx, ly, w, h, ["F.Cu", "F.Mask"], net, pad_rot=U1_ROT, rratio=0.20))
    u1_fab = [
        (-8.89, -10.52, +8.89, -10.52, "F.Fab", 0.12),
        (-8.89, +10.52, +8.89, +10.52, "F.Fab", 0.12),
        (-8.89, -10.52, -8.89, +10.52, "F.Fab", 0.12),
        (+8.89, -10.52, +8.89, +10.52, "F.Fab", 0.12),
    ]
    out.append(fp_block("U1", "XIAO-ESP32-C6", "XIAO-ESP32-C6-SMD", U1_CX, U1_CY, U1_ROT, u1_pads, u1_fab, attr="smd exclude_from_pos_files exclude_from_bom", desc="Seeed XIAO ESP32-C6"))

    mk_pads = [make_pad(n, "smd", "rect", x, y, w, h, ["F.Cu", "F.Mask", "F.Paste"], net, pad_rot=MK1_ROT) for n, x, y, w, h, net in MK1_LOCAL]
    mk_fab = [(-1.50, -2.00, +1.50, -2.00, "F.Fab", 0.10), (-1.50, +2.00, +1.50, +2.00, "F.Fab", 0.10),
              (-1.50, -2.00, -1.50, +2.00, "F.Fab", 0.10), (+1.50, -2.00, +1.50, +2.00, "F.Fab", 0.10)]
    out.append(fp_block("MK1", "MSM261S4030H0R", "MSM261S4030H0R", MK1_X, MK1_Y, MK1_ROT, mk_pads, mk_fab, desc="C2840615"))

    c1_pads = [make_pad(n, "smd", "rect", x, y, w, h, ["F.Cu", "F.Mask", "F.Paste"], net, pad_rot=C1_ROT) for n, x, y, w, h, net in C1_LOCAL]
    out.append(fp_block("C1", "100nF", "C_0603", C1_X, C1_Y, C1_ROT, c1_pads, desc="C14663"))

    sw_pads = [make_pad(n, "smd", "rect", x, y, w, h, ["F.Cu", "F.Mask", "F.Paste"], net, pad_rot=SW1_ROT) for n, x, y, w, h, net in SW1_LOCAL]
    sw_fab = [(-2.55, -2.55, +2.55, -2.55, "F.Fab", 0.10), (-2.55, +2.55, +2.55, +2.55, "F.Fab", 0.10),
              (-2.55, -2.55, -2.55, +2.55, "F.Fab", 0.10), (+2.55, -2.55, +2.55, +2.55, "F.Fab", 0.10)]
    out.append(fp_block("SW1", "TS-1187A-B-A-B", "SW-SMD_4P-L5.1-W5.1", SW1_X, SW1_Y, SW1_ROT, sw_pads, sw_fab, desc="C318884"))

    q1_pads = [make_pad(n, "smd", "rect", x, y, w, h, ["F.Cu", "F.Mask", "F.Paste"], net, pad_rot=Q1_ROT) for n, x, y, w, h, net in Q1_LOCAL]
    out.append(fp_block("Q1", "AO3400A", "SOT-23-3", Q1_X, Q1_Y, Q1_ROT, q1_pads, desc="C20917"))

    d1_pads = [make_pad(n, "smd", "rect", x, y, w, h, ["F.Cu", "F.Mask", "F.Paste"], net, pad_rot=D1_ROT) for n, x, y, w, h, net in D1_LOCAL]
    d1_silk = [(-3.00, -1.00, -3.00, +1.00, "F.SilkS", 0.20)]
    out.append(fp_block("D1", "SS14", "SMA", D1_X, D1_Y, D1_ROT, d1_pads, d1_silk, desc="C2480"))

    for ref, val, x, y, rot, loc, desc in [
        ("R1", "220k", R1_X, R1_Y, R1_ROT, R1_LOCAL, "C22961"),
        ("R2", "220k", R2_X, R2_Y, R2_ROT, R2_LOCAL, "C22961"),
        ("R3", "330R", R3_X, R3_Y, R3_ROT, R3_LOCAL, "C23138"),
        ("R4", "100k", R4_X, R4_Y, R4_ROT, R4_LOCAL, "C25803"),
    ]:
        pads = [make_pad(n, "smd", "rect", px, py, w, h, ["F.Cu", "F.Mask", "F.Paste"], net, pad_rot=rot) for n, px, py, w, h, net in loc]
        out.append(fp_block(ref, val, "R_0603", x, y, rot, pads, desc=desc))

    for ref, net, x, y, w, h, dr in WIRE_PADS:
        pad = [make_pad("1", "thru_hole", "roundrect", 0, 0, w, h, ["*.Cu", "*.Mask"], net, drill=dr, rratio=0.20)]
        out.append(fp_block(ref, net, "WirePad", x, y, 0.0, pad, attr="through_hole exclude_from_pos_files exclude_from_bom"))

    for idx, (hx, hy, hd) in enumerate(NPTH_HOLES, 1):
        pad = [make_pad("1", "np_thru_hole", "circle", 0, 0, hd, hd, ["*.Cu", "*.Mask"], "", drill=hd)]
        out.append(fp_block(f"H{idx}", "NPTH", "NPTH_1.8mm", hx, hy, 0.0, pad, attr="exclude_from_pos_files exclude_from_bom"))

    # Clean silkscreen
    out.append(gr_text("B+", 6.50, 17.30, 0.80, layer="B.SilkS"))
    out.append(gr_text("B-", 9.30, 17.30, 0.80, layer="B.SilkS"))
    out.append(gr_text("ARMORY vX-C6", 20.50, 15.60, 0.80, layer="B.SilkS"))
    out.append(gr_text("USB ->", 35.30, 14.50, 0.80, layer="B.SilkS"))
    out.append(gr_text("BAT+", 37.08, -0.40, 0.80, layer="B.SilkS"))
    out.append(gr_text("BAT-", 33.40, 3.80, 0.80, layer="B.SilkS"))
    out.append(gr_text("M+", 26.80, -2.90, 0.80, layer="F.SilkS"))
    out.append(gr_text("M-", 35.50, -2.90, 0.80, layer="F.SilkS"))
    out.append(gr_text("MK1", 19.60, 14.95, 0.80, layer="F.SilkS"))
    out.append(gr_text("SW1", 41.00, -11.40, 0.80, layer="F.SilkS"))
    out.append(gr_text("Q1", 39.20, -2.90, 0.80, layer="F.SilkS"))
    out.append(gr_text("D1", 31.20, -2.90, 0.80, layer="F.SilkS"))

    # =========================================================================
    # EXPLICIT ZERO-CROSSING 2-LAYER ROUTING
    # =========================================================================
    d0 = u1_pad_abs("1")      # (43.355, +15.1015) ADC_A0
    d1 = u1_pad_abs("2")      # (43.355, +12.5615) BTN_D1
    d2 = u1_pad_abs("3")      # (43.355, +10.0215) I2S_SCK
    d3 = u1_pad_abs("4")      # (43.355,  +7.4815) I2S_WS
    d4 = u1_pad_abs("5")      # (43.355,  +4.9415) I2S_SD
    d5 = u1_pad_abs("6")      # (43.355,  +2.4015) MIC_VDD
    d10 = u1_pad_abs("11")    # (27.190,  +7.4815) HAPTIC_D10
    gnd_u = u1_pad_abs("13")  # (27.190, +12.5615) GND
    vbat_p = u1_pad_abs("23") # (37.0814, +1.9498) VBAT (PTH)
    gnd_p = u1_pad_abs("24")  # (34.5414, +1.9498) GND  (PTH)

    m_gnd1 = abs_pad(MK1_X, MK1_Y, MK1_ROT, MK1_LOCAL, "1")  # (17.50, 14.00)
    m_ws   = abs_pad(MK1_X, MK1_Y, MK1_ROT, MK1_LOCAL, "3")  # (15.50, 14.00)
    m_en   = abs_pad(MK1_X, MK1_Y, MK1_ROT, MK1_LOCAL, "4")  # (14.50, 14.00)
    m_lr   = abs_pad(MK1_X, MK1_Y, MK1_ROT, MK1_LOCAL, "5")  # (14.50, 15.90)
    m_sck  = abs_pad(MK1_X, MK1_Y, MK1_ROT, MK1_LOCAL, "6")  # (15.50, 15.90)
    m_sd   = abs_pad(MK1_X, MK1_Y, MK1_ROT, MK1_LOCAL, "7")  # (16.50, 15.90)
    m_vdd  = abs_pad(MK1_X, MK1_Y, MK1_ROT, MK1_LOCAL, "8")  # (17.50, 15.90)

    c1_vdd = abs_pad(C1_X, C1_Y, C1_ROT, C1_LOCAL, "1")      # (12.10, 15.65)
    c1_gnd = abs_pad(C1_X, C1_Y, C1_ROT, C1_LOCAL, "2")      # (12.10, 14.25)

    sw_b1 = abs_pad(SW1_X, SW1_Y, SW1_ROT, SW1_LOCAL, "1")   # (38.00, -13.25)
    sw_b2 = abs_pad(SW1_X, SW1_Y, SW1_ROT, SW1_LOCAL, "2")   # (44.00, -13.25)
    sw_g1 = abs_pad(SW1_X, SW1_Y, SW1_ROT, SW1_LOCAL, "3")   # (38.00,  -9.55)
    sw_g2 = abs_pad(SW1_X, SW1_Y, SW1_ROT, SW1_LOCAL, "4")   # (44.00,  -9.55)

    q_g = abs_pad(Q1_X, Q1_Y, Q1_ROT, Q1_LOCAL, "1")         # (40.20, -3.90)
    q_s = abs_pad(Q1_X, Q1_Y, Q1_ROT, Q1_LOCAL, "2")         # (40.20, -5.80)
    q_d = abs_pad(Q1_X, Q1_Y, Q1_ROT, Q1_LOCAL, "3")         # (38.20, -4.85)

    d1_k = abs_pad(D1_X, D1_Y, D1_ROT, D1_LOCAL, "1")        # (29.235, -4.60)
    d1_a = abs_pad(D1_X, D1_Y, D1_ROT, D1_LOCAL, "2")        # (33.165, -4.60)

    r1_v = abs_pad(R1_X, R1_Y, R1_ROT, R1_LOCAL, "1")        # (41.447, -16.10)
    r1_a = abs_pad(R1_X, R1_Y, R1_ROT, R1_LOCAL, "2")        # (42.953, -16.10)
    r2_g = abs_pad(R2_X, R2_Y, R2_ROT, R2_LOCAL, "1")        # (41.447, -14.65)
    r2_a = abs_pad(R2_X, R2_Y, R2_ROT, R2_LOCAL, "2")        # (42.953, -14.65)

    r3_g = abs_pad(R3_X, R3_Y, R3_ROT, R3_LOCAL, "1")        # (42.247, -4.00)
    r3_d = abs_pad(R3_X, R3_Y, R3_ROT, R3_LOCAL, "2")        # (43.753, -4.00)
    r4_g = abs_pad(R4_X, R4_Y, R4_ROT, R4_LOCAL, "1")        # (42.247, -6.00)
    r4_0 = abs_pad(R4_X, R4_Y, R4_ROT, R4_LOCAL, "2")        # (43.753, -6.00)

    # --- 1. VBAT ---
    # Chin B.Cu Y=17.55 runs east to X=41.20 (outside I2S risers 38.8..40.6), UP B.Cu to Y=1.10 -> left to U1_23!
    out.extend(trace([(6.50, 15.20), (6.50, 17.55), (41.20, 17.55), (41.20, 1.10), (37.0814, 1.10), vbat_p], 0.30, "B.Cu", "VBAT"))
    # U1_23 (37.08, 1.95) -> NORTH of U1_24 & H2 (Y=-2.65!) on F.Cu to X=29.24 -> D1_K -> J_MOT_P -> west around motor to R1_1
    out.extend(trace([vbat_p, (37.0814, -2.65), (29.235, -2.65), d1_k, (26.80, -4.60)], 0.30, "F.Cu", "VBAT"))
    out.extend(trace([(26.80, -4.60), (25.30, -4.60), (25.30, -17.40), (41.447, -17.40), r1_v], 0.30, "F.Cu", "VBAT"))

    # --- 2. GND ---
    # Chin B.Cu spine Y=13.75 -> X=34.54 -> UP B.Cu to U1_24 (34.54, 1.95)!
    out.extend(trace([(9.30, 15.20), (9.30, 13.75), (34.5414, 13.75), gnd_p], 0.32, "B.Cu", "GND"))
    out.append(via(25.30, 12.5615, "GND", size=0.50, drill=0.25))
    out.extend(trace([(25.30, 13.75), (25.30, 12.5615)], 0.28, "B.Cu", "GND"))
    out.extend(trace([(25.30, 12.5615), gnd_u], 0.30, "F.Cu", "GND"))
    # Chin F.Cu GND: J_BAT_N -> C1_2 -> MK1_5 (via Y=17.40 south) & MK1_1 (via Y=13.75 B.Cu)
    out.extend(trace([(9.30, 15.20), (10.80, 15.20), (10.80, 14.25), c1_gnd], 0.25, "F.Cu", "GND"))
    out.extend(trace([(10.80, 15.20), (10.80, 17.35), (14.50, 17.35), m_lr], 0.22, "F.Cu", "GND"))
    out.append(via(18.60, 13.75, "GND", size=0.50, drill=0.25))
    out.extend(trace([m_gnd1, (18.60, 14.00), (18.60, 13.75)], 0.22, "F.Cu", "GND"))
    # Upper GND: U1_24 -> UP B.Cu X=34.54 to Y=-2.60 -> right to X=38.80 -> UP to Y=-7.20 (via to F.Cu)
    out.extend(trace([gnd_p, (34.5414, -2.60), (38.80, -2.60), (38.80, -7.20)], 0.30, "B.Cu", "GND"))
    out.append(via(38.80, -7.20, "GND", size=0.55, drill=0.25))
    out.extend(trace([(38.80, -7.20), (40.20, -7.20), q_s], 0.28, "F.Cu", "GND"))
    out.extend(trace([(40.20, -7.20), (43.753, -7.20), r4_0], 0.28, "F.Cu", "GND"))
    out.extend(trace([(43.753, -7.20), (44.00, -7.20), sw_g2, sw_g1], 0.28, "F.Cu", "GND"))
    out.extend(trace([sw_g1, (37.00, -9.55), (37.00, -14.65), r2_g], 0.22, "F.Cu", "GND"))

    # --- 3. MOTOR_MINUS (F.Cu) ---
    out.extend(trace([q_d, (35.50, -4.85), (35.50, -4.60), d1_a], 0.38, "F.Cu", "MOTOR_MINUS"))

    # --- 4. HAPTIC_GATE (F.Cu) ---
    out.extend(trace([q_g, (41.30, -3.90), (41.30, -4.00), r3_g], 0.22, "F.Cu", "HAPTIC_GATE"))
    out.extend(trace([(41.30, -4.00), (41.30, -6.00), r4_g], 0.22, "F.Cu", "HAPTIC_GATE"))

    # --- 5. HAPTIC_D10 (west B.Cu around U1_23/24 & GND -> via @ 38.00,-3.20 -> F.Cu to R3_2, zero crossings!) ---
    out.append(via(25.45, 7.4815, "HAPTIC_D10", size=0.50, drill=0.25))
    out.extend(trace([d10, (25.45, 7.4815)], 0.22, "F.Cu", "HAPTIC_D10"))
    out.extend(trace([(25.45, 7.4815), (25.45, -3.20), (38.00, -3.20)], 0.22, "B.Cu", "HAPTIC_D10"))
    out.append(via(38.00, -3.20, "HAPTIC_D10", size=0.50, drill=0.25))
    out.extend(trace([(38.00, -3.20), (43.753, -3.20), r3_d], 0.22, "F.Cu", "HAPTIC_D10"))

    # --- 6. ADC_A0 (east edge B.Cu X=44.45 -> 0.82 mm from Edge.Cuts!) ---
    out.extend(trace([r1_a, r2_a, (44.45, -14.65)], 0.20, "F.Cu", "ADC_A0"))
    out.append(via(44.45, -14.65, "ADC_A0", size=0.50, drill=0.25))
    out.extend(trace([(44.45, -14.65), (44.45, 16.50), (43.355, 16.50)], 0.20, "B.Cu", "ADC_A0"))
    out.append(via(43.355, 16.50, "ADC_A0", size=0.50, drill=0.25))
    out.extend(trace([(43.355, 16.50), d0], 0.20, "F.Cu", "ADC_A0"))

    # --- 7. BTN_D1 (B.Cu X=41.80, via @ 43.55 clears ADC_A0 X=44.45!) ---
    out.extend(trace([sw_b1, sw_b2], 0.20, "F.Cu", "BTN_D1"))
    out.append(via(43.55, -11.40, "BTN_D1", size=0.50, drill=0.25))
    out.extend(trace([sw_b2, (44.00, -11.40), (43.55, -11.40)], 0.20, "F.Cu", "BTN_D1"))
    out.extend(trace([(43.55, -11.40), (41.80, -11.40), (41.80, 12.5615)], 0.20, "B.Cu", "BTN_D1"))
    out.append(via(41.80, 12.5615, "BTN_D1", size=0.50, drill=0.25))
    out.extend(trace([(41.80, 12.5615), d1], 0.20, "F.Cu", "BTN_D1"))

    # --- 8. 4 Strictly Nested Zero-Crossing I2S / MIC_VDD Lanes ---
    out.extend(trace([c1_vdd, (13.30, 15.65), (13.30, 14.95), (17.50, 14.95), m_vdd], 0.22, "F.Cu", "MIC_VDD"))
    out.extend(trace([m_en, (14.50, 14.95)], 0.20, "F.Cu", "MIC_VDD"))
    out.extend(trace([m_vdd, (18.60, 15.90), (18.60, 15.25)], 0.20, "F.Cu", "MIC_VDD"))
    out.append(via(18.60, 15.25, "MIC_VDD", size=0.50, drill=0.25))
    out.append(via(38.80, 2.4015, "MIC_VDD", size=0.50, drill=0.25))
    out.extend(trace([(18.60, 15.25), (38.80, 15.25), (38.80, 2.4015)], 0.20, "B.Cu", "MIC_VDD"))
    out.extend(trace([(38.80, 2.4015), d5], 0.20, "F.Cu", "MIC_VDD"))

    # I2S_SD (via @ pad center 16.50, 15.90, drill 0.25 / size 0.50, B.Cu Y=15.80 -> 0.25 mm clear of I2S_WS via!)
    out.append(via(16.50, 15.90, "I2S_SD", size=0.50, drill=0.25))
    out.append(via(39.40, 4.9415, "I2S_SD", size=0.50, drill=0.25))
    out.extend(trace([(16.50, 15.90), (16.50, 15.80), (39.40, 15.80), (39.40, 4.9415)], 0.20, "B.Cu", "I2S_SD"))
    out.extend(trace([(39.40, 4.9415), d4], 0.20, "F.Cu", "I2S_SD"))

    # I2S_WS (runs on F.Cu above GND to X=20.80, drops via @ 20.80, 16.40!)
    out.extend(trace([m_ws, (15.50, 13.00), (20.80, 13.00), (20.80, 16.40)], 0.20, "F.Cu", "I2S_WS"))
    out.append(via(20.80, 16.40, "I2S_WS", size=0.50, drill=0.25))
    out.append(via(40.00, 7.4815, "I2S_WS", size=0.50, drill=0.25))
    out.extend(trace([(20.80, 16.40), (40.00, 16.40), (40.00, 7.4815)], 0.20, "B.Cu", "I2S_WS"))
    out.extend(trace([(40.00, 7.4815), d3], 0.20, "F.Cu", "I2S_WS"))

    # I2S_SCK (Y=16.95 -> X=40.60 -> D2 @ 10.0215)
    out.append(via(15.50, 16.95, "I2S_SCK", size=0.50, drill=0.25))
    out.extend(trace([m_sck, (15.50, 16.95)], 0.20, "F.Cu", "I2S_SCK"))
    out.append(via(40.60, 10.0215, "I2S_SCK", size=0.50, drill=0.25))
    out.extend(trace([(15.50, 16.95), (40.60, 16.95), (40.60, 10.0215)], 0.20, "B.Cu", "I2S_SCK"))
    out.extend(trace([(40.60, 10.0215), d2], 0.20, "F.Cu", "I2S_SCK"))

    out.append(")")

    pcb_path = os.path.join(OUT_DIR, "armoryclicker_c6_carrier.kicad_pcb")
    with open(pcb_path, "w", encoding="utf-8") as fp:
        fp.write("\n".join(out))
    print(f"Wrote KiCad 10 PCB: {pcb_path}")

    pro = {
        "meta": {"filename": "armoryclicker_c6_carrier.kicad_pro", "version": 1},
        "board": {
            "design_settings": {
                "rules": {
                    "min_clearance": 0.15,
                    "min_track_width": 0.15,
                    "min_via_diameter": 0.45,
                    "min_via_annular_width": 0.10,
                    "min_through_hole_diameter": 0.25,
                    "min_copper_edge_clearance": 0.25,
                    "min_hole_to_hole": 0.25,
                    "min_hole_clearance": 0.20,
                    "solder_mask_to_copper_clearance": 0.0,
                }
            }
        },
    }
    with open(os.path.join(OUT_DIR, "armoryclicker_c6_carrier.kicad_pro"), "w", encoding="utf-8") as fp:
        json.dump(pro, fp, indent=2)

    bom_rows = [
        ("AO3400A",        "Q1",     "SOT-23-3",            "C20917"),
        ("SS14",           "D1",     "SMA",                 "C2480"),
        ("220k 1%",        "R1, R2", "R_0603",              "C22961"),
        ("330R 1%",        "R3",     "R_0603",              "C23138"),
        ("100k 1%",        "R4",     "R_0603",              "C25803"),
        ("100nF X7R",      "C1",     "C_0603",              "C14663"),
        ("TS-1187A-B-A-B", "SW1",    "SW-SMD_4P-L5.1-W5.1", "C318884"),
        ("MSM261S4030H0R", "MK1",    "MEMS_LGA-8_4x3mm",    "C2840615"),
    ]
    with open(os.path.join(JLC_DIR, "bom_jlcpcb.csv"), "w", newline="", encoding="utf-8") as fp:
        w = csv.writer(fp)
        w.writerow(["Comment", "Designator", "Footprint", "LCSC Part #"])
        w.writerows(bom_rows)

    cpl_parts = [
        ("Q1",  Q1_X,  Q1_Y,  "Top", Q1_ROT),
        ("D1",  D1_X,  D1_Y,  "Top", D1_ROT),
        ("R1",  R1_X,  R1_Y,  "Top", R1_ROT),
        ("R2",  R2_X,  R2_Y,  "Top", R2_ROT),
        ("R3",  R3_X,  R3_Y,  "Top", R3_ROT),
        ("R4",  R4_X,  R4_Y,  "Top", R4_ROT),
        ("C1",  C1_X,  C1_Y,  "Top", C1_ROT),
        ("SW1", SW1_X, SW1_Y, "Top", SW1_ROT),
        ("MK1", MK1_X, MK1_Y, "Top", MK1_ROT),
    ]
    with open(os.path.join(JLC_DIR, "cpl_jlcpcb.csv"), "w", newline="", encoding="utf-8") as fp:
        w = csv.writer(fp)
        w.writerow(["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
        for des, px, py, lay, rot in cpl_parts:
            w.writerow([des, f"{px - BX0:.4f}mm", f"{BY1 - py:.4f}mm", lay, f"{rot:.1f}"])
    print(f"Wrote JLCPCB BOM & CPL to {JLC_DIR}")


if __name__ == "__main__":
    build_board()
