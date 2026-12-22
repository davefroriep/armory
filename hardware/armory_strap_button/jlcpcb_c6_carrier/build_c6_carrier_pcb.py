"""
build_c6_carrier_pcb.py
Canonical KiCad 10 Dual-Handed PCB Generator — ArmoryClicker vX-C6 Rev 3 (vXr Right-Chest & vXl Left-Chest).

Upgrades vX-C6 to ALL current v8.0 standards on BOTH chest sides:
  - USB-C ALWAYS points straight DOWN (+Y_kicad / -Y_cad) on both vXr and vXl.
  - Top-port I2S MEMS mic MK1 (MSM261S4030H0R, C2840615) sits in the TOP-INNER corner
    facing the Polar H10 sternum sensor (+X on vXr, -X on vXl) to feed a 100% open-top
    uncollapsible Lid acoustic U-trench (zero bridging!).
  - Compact rock-solid 21.55 x 35.60 mm main body w/ small reinforced 5.45 x 3.50 mm top
    LiPo wire-pad ear (eliminates legacy fragile L-shaped chin arm, places J_BAT_P/N 2 mm
    from LiPo Kapton PCM!).
  - Identical 9 JLCPCB SMT parts (7 Basic + 1 Extended MSM261S4030H0R) & unified FW Rev v3.6.2!

Generates for BOTH 'r' (vXr) and 'l' (vXl):
  - armoryclicker_vx{r,l}_carrier.kicad_pcb & .kicad_pro
  - jlcpcb_output_vx{r,l}/bom_jlcpcb.csv, cpl_jlcpcb.csv, gerbers.zip
"""

import csv
import json
import math
import os
import subprocess
import sys
import uuid
import zipfile

OUT_DIR = os.path.dirname(os.path.abspath(__file__))
KICAD_CLI = r"C:\Users\davef\AppData\Local\Programs\KiCad\10.0\bin\kicad-cli.exe"
ENC_L = 50.00
X_MID = 0.5 * ENC_L  # 25.00 mm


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

# Shared vXr outline bounds (KiCad coords: +Y = USB-C DOWN, -Y = TOP toward chin; Y_kicad = -Y_cad!)
MAIN_X0, MAIN_X1 = 24.95, 46.50
EAR_X0 = 19.50
BY0, BY1 = -17.30, +18.30
EAR_Y1 = -13.80
MOT_CX_R, MOT_CY, MOT_R = 31.30, -11.00, 5.30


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
    out = []
    for i in range(len(pts) - 1):
        if math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]) > 1e-4:
            out.append(seg(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], width, layer, net_name))
    return out


def via(x, y, net_name, size=0.46, drill=0.25):
    return (
        f'\t(via (at {x:.4f} {y:.4f}) (size {size:.3f}) (drill {drill:.3f}) '
        f'(layers "F.Cu" "B.Cu") (net {NET_ID[net_name]}) (uuid "{uid()}"))'
    )


# Local pad definitions (identical 9 SMT parts + XIAO C6 for both vXr & vXl)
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
C1_LOCAL = [("1", -0.70, 0.0, 0.80, 0.90, "MIC_VDD"), ("2", +0.70, 0.0, 0.80, 0.90, "GND")]
SW1_LOCAL = [
    ("1", -3.00, -1.85, 1.00, 0.75, "BTN_D1"),
    ("2", +3.00, -1.85, 1.00, 0.75, "BTN_D1"),
    ("3", -3.00, +1.85, 1.00, 0.75, "GND"),
    ("4", +3.00, +1.85, 1.00, 0.75, "GND"),
]
Q1_LOCAL = [
    ("1", +1.00, +0.95, 1.00, 0.65, "HAPTIC_GATE"),
    ("2", +1.00, -0.95, 1.00, 0.65, "GND"),
    ("3", -1.00,  0.00, 1.00, 0.65, "MOTOR_MINUS"),
]
D1_LOCAL = [("1", -1.965, 0.0, 1.52, 1.68, "VBAT"), ("2", +1.965, 0.0, 1.52, 1.68, "MOTOR_MINUS")]
R1_LOCAL = [("1", -0.753, 0.0, 0.806, 0.864, "VBAT"), ("2", +0.753, 0.0, 0.806, 0.864, "ADC_A0")]
R2_LOCAL = [("1", -0.753, 0.0, 0.806, 0.864, "ADC_A0"), ("2", +0.753, 0.0, 0.806, 0.864, "GND")]
R3_LOCAL = [("1", -0.753, 0.0, 0.806, 0.864, "HAPTIC_GATE"), ("2", +0.753, 0.0, 0.806, 0.864, "HAPTIC_D10")]
R4_LOCAL = [("1", -0.753, 0.0, 0.806, 0.864, "HAPTIC_GATE"), ("2", +0.753, 0.0, 0.806, 0.864, "GND")]


def abs_pad(cx, cy, rot, local_list, num):
    for p in local_list:
        if p[0] == num:
            rx, ry = rot_xy(p[1], p[2], rot)
            return (cx + rx, cy + ry)
    raise KeyError(num)


def build_variant(side: str):
    assert side in ("r", "l")
    is_left = (side == "l")
    tag = f"vx{side}"
    label_side = "LEFT CHEST" if is_left else "RIGHT CHEST"
    jlc_dir = os.path.join(OUT_DIR, f"jlcpcb_output_{tag}")
    os.makedirs(jlc_dir, exist_ok=True)

    def mx(xr):
        return (ENC_L - xr) if is_left else xr

    u1_cx, u1_cy, u1_rot = mx(35.70), +7.95, 180.0
    mot_cx, mot_cy = mx(MOT_CX_R), MOT_CY
    mk1_x, mk1_y, mk1_rot = mx(43.40), -13.50, (180.0 if is_left else 0.0)
    c1_x, c1_y, c1_rot = mx(39.20), -13.40, 90.0
    sw1_x, sw1_y, sw1_rot = mx(41.40), -6.30, 0.0
    q1_x, q1_y, q1_rot = mx(39.20), -10.30, (180.0 if is_left else 0.0)
    d1_x, d1_y, d1_rot = mx(31.20), -4.15, (180.0 if is_left else 0.0)
    r1_x, r1_y, r1_rot = mx(40.20), -16.10, (180.0 if is_left else 0.0)
    r2_x, r2_y, r2_rot = mx(43.20), -16.10, (180.0 if is_left else 0.0)
    r3_x, r3_y, r3_rot = mx(42.80), (-9.35 if is_left else -9.70), (180.0 if is_left else 0.0)
    r4_x, r4_y, r4_rot = mx(42.80), (-10.55 if is_left else -10.95), (180.0 if is_left else 0.0)

    # Square pad = BAT+ (J_BAT_P), Circular pad = GND (J_BAT_N); 1.70x1.70 gives >=0.40 mm VBAT ear clearance!
    wire_pads = [
        ("J_BAT_P", "VBAT",        mx(21.10), -15.60, 1.70, 1.70, 0.85, "roundrect"),
        ("J_BAT_N", "GND",         mx(23.70), -15.60, 1.70, 1.70, 0.85, "circle"),
        ("J_MOT_P", "VBAT",        mx(26.80),  -4.15, 1.80, 1.80, 0.90, "roundrect"),
        ("J_MOT_N", "MOTOR_MINUS", mx(35.40),  -4.15, 1.80, 1.80, 0.90, "circle"),
    ]
    # H1 clears Y=-16.90 VBAT trace by 0.80 mm & 1034 cutout by 1.12 mm; H2 sits in open zone under U1!
    npth_holes = [
        (mx(37.40), -15.05, 1.80),
        (mx(31.20),  +0.20, 1.80),
    ]

    def u1_pad_abs(num):
        for p in U1_MOD_PADS:
            if p[0] == num:
                rx, ry = rot_xy(p[1] - U1_MOD_CX, p[2] - U1_MOD_CY, u1_rot)
                return (u1_cx + rx, u1_cy + ry)
        raise KeyError(num)

    out = []
    out.append('(kicad_pcb\n\t(version 20241229)\n\t(generator "build_c6_carrier_pcb.py")\n\t(generator_version "10.0")')
    out.append('\t(general\n\t\t(thickness 0.8)\n\t\t(legacy_teardrops no)\n\t)')
    out.append('\t(paper "A4")')
    out.append(f'\t(title_block\n\t\t(title "ArmoryClicker {tag.upper()} Carrier PCB ({label_side})")\n\t\t(date "2026-12-22")\n\t\t(rev "v3.0")\n\t\t(company "Froriep / Armory Fit")\n\t)')
    out.append('\t(layers\n\t\t(0 "F.Cu" signal)\n\t\t(31 "B.Cu" signal)\n\t\t(32 "B.Adhes" user "B.Adhesive")\n\t\t(33 "F.Adhes" user "F.Adhesive")\n\t\t(34 "B.Paste" user)\n\t\t(35 "F.Paste" user)\n\t\t(36 "B.SilkS" user "B.Silkscreen")\n\t\t(37 "F.SilkS" user "F.Silkscreen")\n\t\t(38 "B.Mask" user)\n\t\t(39 "F.Mask" user)\n\t\t(44 "Edge.Cuts" user)\n\t\t(46 "B.CrtYd" user "B.Courtyard")\n\t\t(47 "F.CrtYd" user "F.Courtyard")\n\t\t(48 "B.Fab" user)\n\t\t(49 "F.Fab" user)\n\t)')
    out.append('\t(setup\n\t\t(pad_to_mask_clearance 0.05)\n\t\t(allow_soldermask_bridges_in_footprints no)\n\t\t(pcbplotparams (layerselection 0x00010fc_ffffffff) (plot_on_all_layers_selection 0x0000000_00000000))\n\t)')
    for nid, name in NETS:
        out.append(f'\t(net {nid} "{name}")')

    # Clean Edge.Cuts perimeter (mirrored seamlessly across X=25.00 for vXl!)
    r_main, r_ear, r_in = 1.50, 1.15, 1.00
    dm = r_main * (1.0 - math.sqrt(0.5))
    de = r_ear * (1.0 - math.sqrt(0.5))
    di = r_in * (1.0 - math.sqrt(0.5))

    def add_line(x0, y0, x1, y1):
        out.append(gr_line(mx(x0), y0, mx(x1), y1))

    def add_arc(x0, y0, xm, ym, x1, y1):
        out.append(gr_arc(mx(x0), y0, mx(xm), ym, mx(x1), y1))

    add_line(EAR_X0 + r_ear, BY0, MAIN_X1 - r_main, BY0)
    add_arc(MAIN_X1 - r_main, BY0, MAIN_X1 - dm, BY0 + dm, MAIN_X1, BY0 + r_main)
    add_line(MAIN_X1, BY0 + r_main, MAIN_X1, BY1 - r_main)
    add_arc(MAIN_X1, BY1 - r_main, MAIN_X1 - dm, BY1 - dm, MAIN_X1 - r_main, BY1)
    add_line(MAIN_X1 - r_main, BY1, MAIN_X0 + r_main, BY1)
    add_arc(MAIN_X0 + r_main, BY1, MAIN_X0 + dm, BY1 - dm, MAIN_X0, BY1 - r_main)
    add_line(MAIN_X0, BY1 - r_main, MAIN_X0, EAR_Y1 + r_in)
    add_arc(MAIN_X0, EAR_Y1 + r_in, MAIN_X0 - di, EAR_Y1 + di, MAIN_X0 - r_in, EAR_Y1)
    add_line(MAIN_X0 - r_in, EAR_Y1, EAR_X0 + r_ear, EAR_Y1)
    add_arc(EAR_X0 + r_ear, EAR_Y1, EAR_X0 + de, EAR_Y1 - de, EAR_X0, EAR_Y1 - r_ear)
    add_line(EAR_X0, EAR_Y1 - r_ear, EAR_X0, BY0 + r_ear)
    add_arc(EAR_X0, BY0 + r_ear, EAR_X0 + de, BY0 + de, EAR_X0 + r_ear, BY0)
    out.append(gr_circle(mot_cx, mot_cy, MOT_R))

    # Footprints
    u1_pads = []
    for num, ux, uy, w, h, net, is_pth in U1_MOD_PADS:
        lx, ly = ux - U1_MOD_CX, uy - U1_MOD_CY
        if is_pth:
            u1_pads.append(make_pad(num, "thru_hole", "oval", lx, ly, w, h, ["*.Cu", "*.Mask"], net, drill=1.10, pad_rot=u1_rot, rratio=0.25))
        else:
            u1_pads.append(make_pad(num, "smd", "roundrect", lx, ly, w, h, ["F.Cu", "F.Mask"], net, pad_rot=u1_rot, rratio=0.20))
    u1_fab = [(-8.89, -10.52, +8.89, -10.52, "F.Fab", 0.12), (-8.89, +10.52, +8.89, +10.52, "F.Fab", 0.12),
              (-8.89, -10.52, -8.89, +10.52, "F.Fab", 0.12), (+8.89, -10.52, +8.89, +10.52, "F.Fab", 0.12)]
    out.append(fp_block("U1", "XIAO-ESP32-C6", "XIAO-ESP32-C6-SMD", u1_cx, u1_cy, u1_rot, u1_pads, u1_fab, attr="smd exclude_from_pos_files exclude_from_bom", desc="Seeed XIAO ESP32-C6"))

    mk_pads = [make_pad(n, "smd", "rect", x, y, w, h, ["F.Cu", "F.Mask", "F.Paste"], net, pad_rot=mk1_rot) for n, x, y, w, h, net in MK1_LOCAL]
    mk_fab = [(-1.50, -2.00, +1.50, -2.00, "F.Fab", 0.10), (-1.50, +2.00, +1.50, +2.00, "F.Fab", 0.10),
              (-1.50, -2.00, -1.50, +2.00, "F.Fab", 0.10), (+1.50, -2.00, +1.50, +2.00, "F.Fab", 0.10)]
    out.append(fp_block("MK1", "MSM261S4030H0R", "MSM261S4030H0R", mk1_x, mk1_y, mk1_rot, mk_pads, mk_fab, desc="C2840615"))

    c1_pads = [make_pad(n, "smd", "rect", x, y, w, h, ["F.Cu", "F.Mask", "F.Paste"], net, pad_rot=c1_rot) for n, x, y, w, h, net in C1_LOCAL]
    out.append(fp_block("C1", "100nF", "C_0603", c1_x, c1_y, c1_rot, c1_pads, desc="C14663"))

    sw_pads = [make_pad(n, "smd", "rect", x, y, w, h, ["F.Cu", "F.Mask", "F.Paste"], net, pad_rot=sw1_rot) for n, x, y, w, h, net in SW1_LOCAL]
    sw_fab = [(-2.55, -2.55, +2.55, -2.55, "F.Fab", 0.10), (-2.55, +2.55, +2.55, +2.55, "F.Fab", 0.10),
              (-2.55, -2.55, -2.55, +2.55, "F.Fab", 0.10), (+2.55, -2.55, +2.55, +2.55, "F.Fab", 0.10)]
    out.append(fp_block("SW1", "TS-1187A-B-A-B", "SW-SMD_4P-L5.1-W5.1", sw1_x, sw1_y, sw1_rot, sw_pads, sw_fab, desc="C318884"))

    q1_pads = [make_pad(n, "smd", "rect", x, y, w, h, ["F.Cu", "F.Mask", "F.Paste"], net, pad_rot=q1_rot) for n, x, y, w, h, net in Q1_LOCAL]
    out.append(fp_block("Q1", "AO3400A", "SOT-23-3", q1_x, q1_y, q1_rot, q1_pads, desc="C20917"))

    d1_pads = [make_pad(n, "smd", "rect", x, y, w, h, ["F.Cu", "F.Mask", "F.Paste"], net, pad_rot=d1_rot) for n, x, y, w, h, net in D1_LOCAL]
    d1_silk = [(-3.00, -1.00, -3.00, +1.00, "F.SilkS", 0.20)]
    out.append(fp_block("D1", "SS14", "SMA", d1_x, d1_y, d1_rot, d1_pads, d1_silk, desc="C2480"))

    for ref, val, x, y, rot, loc, desc in [
        ("R1", "220k", r1_x, r1_y, r1_rot, R1_LOCAL, "C22961"),
        ("R2", "220k", r2_x, r2_y, r2_rot, R2_LOCAL, "C22961"),
        ("R3", "330R", r3_x, r3_y, r3_rot, R3_LOCAL, "C23138"),
        ("R4", "100k", r4_x, r4_y, r4_rot, R4_LOCAL, "C25803"),
    ]:
        pads = [make_pad(n, "smd", "rect", px, py, w, h, ["F.Cu", "F.Mask", "F.Paste"], net, pad_rot=rot) for n, px, py, w, h, net in loc]
        out.append(fp_block(ref, val, "R_0603", x, y, rot, pads, desc=desc))

    for ref, net, x, y, w, h, dr, shp in wire_pads:
        pad = [make_pad("1", "thru_hole", shp, 0, 0, w, h, ["*.Cu", "*.Mask"], net, drill=dr, rratio=0.20)]
        out.append(fp_block(ref, net, "WirePad", x, y, 0.0, pad, attr="through_hole exclude_from_pos_files exclude_from_bom"))

    for idx, (hx, hy, hd) in enumerate(npth_holes, 1):
        pad = [make_pad("1", "np_thru_hole", "circle", 0, 0, hd, hd, ["*.Cu", "*.Mask"], "", drill=hd)]
        out.append(fp_block(f"H{idx}", "NPTH", "NPTH_1.8mm", hx, hy, 0.0, pad, attr="exclude_from_pos_files exclude_from_bom"))

    # Crisp >=0.80 mm Silkscreen strictly clear of pads & board edges!
    out.append(gr_text(f"ARMORY {tag.upper()} R3", u1_cx, +13.50, 0.85, layer="B.SilkS"))
    out.append(gr_text("USB DOWN", u1_cx, +15.20, 0.80, layer="B.SilkS"))
    out.append(gr_text("SQ=B+  CIR=B-", u1_cx, +11.60, 0.80, layer="B.SilkS"))
    out.append(gr_text("M+", mx(26.80), -2.50, 0.80, layer="F.SilkS"))
    out.append(gr_text("M-", mx(35.40), -2.50, 0.80, layer="F.SilkS"))
    out.append(gr_text("SW1", sw1_x, -6.30, 0.80, layer="F.SilkS"))
    out.append(gr_text("MK1", mk1_x, -13.50, 0.80, layer="B.SilkS"))

    # =========================================================================
    # ABSOLUTE PAD COORDS
    # =========================================================================
    d0 = u1_pad_abs("1")
    d1 = u1_pad_abs("2")
    d2 = u1_pad_abs("3")
    d3 = u1_pad_abs("4")
    d4 = u1_pad_abs("5")
    d5 = u1_pad_abs("6")
    d10 = u1_pad_abs("11")
    gnd_u = u1_pad_abs("13")
    vbat_p = u1_pad_abs("23")
    gnd_p = u1_pad_abs("24")

    m_gnd1 = abs_pad(mk1_x, mk1_y, mk1_rot, MK1_LOCAL, "1")
    m_ws   = abs_pad(mk1_x, mk1_y, mk1_rot, MK1_LOCAL, "3")
    m_en   = abs_pad(mk1_x, mk1_y, mk1_rot, MK1_LOCAL, "4")
    m_lr   = abs_pad(mk1_x, mk1_y, mk1_rot, MK1_LOCAL, "5")
    m_sck  = abs_pad(mk1_x, mk1_y, mk1_rot, MK1_LOCAL, "6")
    m_sd   = abs_pad(mk1_x, mk1_y, mk1_rot, MK1_LOCAL, "7")
    m_vdd  = abs_pad(mk1_x, mk1_y, mk1_rot, MK1_LOCAL, "8")

    c1_vdd = abs_pad(c1_x, c1_y, c1_rot, C1_LOCAL, "1")  # Y = -12.70
    c1_gnd = abs_pad(c1_x, c1_y, c1_rot, C1_LOCAL, "2")  # Y = -14.10

    sw_b1 = abs_pad(sw1_x, sw1_y, sw1_rot, SW1_LOCAL, "1")
    sw_b2 = abs_pad(sw1_x, sw1_y, sw1_rot, SW1_LOCAL, "2")
    sw_g1 = abs_pad(sw1_x, sw1_y, sw1_rot, SW1_LOCAL, "3")
    sw_g2 = abs_pad(sw1_x, sw1_y, sw1_rot, SW1_LOCAL, "4")

    q_g = abs_pad(q1_x, q1_y, q1_rot, Q1_LOCAL, "1")
    q_s = abs_pad(q1_x, q1_y, q1_rot, Q1_LOCAL, "2")
    q_d = abs_pad(q1_x, q1_y, q1_rot, Q1_LOCAL, "3")

    d1_k = abs_pad(d1_x, d1_y, d1_rot, D1_LOCAL, "1")
    d1_a = abs_pad(d1_x, d1_y, d1_rot, D1_LOCAL, "2")

    r1_v = abs_pad(r1_x, r1_y, r1_rot, R1_LOCAL, "1")
    r1_a = abs_pad(r1_x, r1_y, r1_rot, R1_LOCAL, "2")
    r2_a = abs_pad(r2_x, r2_y, r2_rot, R2_LOCAL, "1")
    r2_g = abs_pad(r2_x, r2_y, r2_rot, R2_LOCAL, "2")

    r3_g = abs_pad(r3_x, r3_y, r3_rot, R3_LOCAL, "1")
    r3_d = abs_pad(r3_x, r3_y, r3_rot, R3_LOCAL, "2")
    r4_g = abs_pad(r4_x, r4_y, r4_rot, R4_LOCAL, "1")
    r4_0 = abs_pad(r4_x, r4_y, r4_rot, R4_LOCAL, "2")

    jb_p = (mx(21.10), -15.60)
    jb_n = (mx(23.70), -15.60)
    jm_p = (mx(26.80), -4.15)
    jm_n = (mx(35.40), -4.15)

    # =========================================================================
    # 1. COMMON MIRRORED UPPER-DECK ROUTING (100% ZERO CROSSINGS!)
    # =========================================================================
    # VBAT (100% on F.Cu — NEVER touches B.Cu GND spine!):
    #   J_BAT_P -> top edge Y=-16.90 (0.80 mm clear north of H1!) -> R1_1
    #   J_BAT_P -> ear bottom Y=-14.20 (0.41 mm clear south of J_BAT_N!) -> X=mx(25.45) -> J_MOT_P -> D1_K -> down F.Cu to U1_23!
    out.extend(trace([jb_p, (mx(21.10), -16.90), (r1_v[0], -16.90), r1_v], 0.26, "F.Cu", "VBAT"))
    out.extend(trace([jb_p, (mx(21.10), -14.20), (mx(25.45), -14.20), (mx(25.45), -4.15), jm_p, d1_k], 0.28, "F.Cu", "VBAT"))
    out.extend(trace([d1_k, (d1_k[0], -1.80), (vbat_p[0], -1.80), vbat_p], 0.28, "F.Cu", "VBAT"))

    # MOTOR_MINUS (F.Cu): D1_A -> J_MOT_N -> X=mx(37.10) (0.50 mm east of motor, 0.80 mm west of SW1_3!) -> Q1_D!
    out.extend(trace([d1_a, jm_n, (mx(37.10), -4.15), (mx(37.10), -10.30), q_d], 0.30, "F.Cu", "MOTOR_MINUS"))

    # HAPTIC_GATE (F.Cu): Q1_G -> R3_1 -> R4_1
    out.extend(trace([q_g, (mx(41.15), q_g[1]), (mx(41.15), r3_g[1]), r3_g], 0.20, "F.Cu", "HAPTIC_GATE"))
    out.extend(trace([(mx(41.15), r3_g[1]), (mx(41.15), r4_g[1]), r4_g], 0.20, "F.Cu", "HAPTIC_GATE"))

    # ADC_A0 upper (F.Cu): R1_2 <-> R2_1 with via centered cleanly at (mx(41.70), -16.10) (1.10 mm clear north of MK1!)
    out.extend(trace([r1_a, r2_a], 0.20, "F.Cu", "ADC_A0"))
    v_adc_top = (mx(41.70), -16.10)
    out.append(via(v_adc_top[0], v_adc_top[1], "ADC_A0"))

    # GND upper deck:
    #   - B.Cu backbone from J_BAT_N down X=mx(25.45) -> Y=-2.00 -> gnd_p (clears H2 @ mx(31.20),+0.20 by 1.30 mm!)
    out.extend(trace([jb_n, (mx(25.45), -15.60), (mx(25.45), -2.00), (gnd_p[0], -2.00), gnd_p], 0.28, "B.Cu", "GND"))
    #   - F.Cu outer-edge GND bus along X=mx(45.85): R2_2 -> R4_2 -> sw_g_out -> sw_g_in -> v_gnd_sw @ (mx(38.40), -3.35) -> B.Cu Y=-2.00!
    sw_g_in, sw_g_out = (sw_g2, sw_g1) if is_left else (sw_g1, sw_g2)
    out.extend(trace([r2_g, (mx(45.85), r2_g[1]), (mx(45.85), sw_g_out[1]), sw_g_out, sw_g_in], 0.24, "F.Cu", "GND"))
    out.extend(trace([r4_0, (mx(45.85), r4_0[1])], 0.22, "F.Cu", "GND"))
    v_gnd_sw = (mx(38.40), -3.35)
    out.extend(trace([sw_g_in, v_gnd_sw], 0.24, "F.Cu", "GND"))
    out.append(via(v_gnd_sw[0], v_gnd_sw[1], "GND", size=0.48, drill=0.25))
    out.extend(trace([v_gnd_sw, (mx(38.40), -2.00), (gnd_p[0], -2.00)], 0.26, "B.Cu", "GND"))

    # BTN_D1 upper (F.Cu): SW1_1 <-> SW1_2, via placed directly on BTN B.Cu lane!
    out.extend(trace([sw_b1, sw_b2], 0.22, "F.Cu", "BTN_D1"))
    v_btn_top = (9.00, -7.45) if is_left else (39.85, -7.45)
    out.extend(trace([sw_b1, (v_btn_top[0], sw_b1[1]), v_btn_top], 0.20, "F.Cu", "BTN_D1"))
    out.append(via(v_btn_top[0], v_btn_top[1], "BTN_D1"))

    # =========================================================================
    # 2. SIDE-SPECIFIC MK1/Q1 LOCAL CONNECTIONS + LOWER-DECK U1 ROUTING
    # =========================================================================
    if not is_left:
        # ---------- vXr (RIGHT CHEST) ----------
        # GND: m_gnd1 (44.35,-12.00) -> right to X=45.85 GND bus!
        out.extend(trace([m_gnd1, (45.85, m_gnd1[1])], 0.22, "F.Cu", "GND"))
        # GND: m_lr (42.45,-15.00) -> left to C1_GND (39.20,-14.10) -> via (38.30,-14.10) -> B.Cu X=38.40 down to v_gnd_sw!
        # Wait: H1 is at (37.40, -15.05, R=0.90 -> right edge 38.30)! Drop v_gnd_c1 at (38.40, -13.65)? No, C1_GND is at (39.20,-14.10)!
        # Route from C1_GND (39.20,-14.10) -> (38.55,-14.10) -> wait: dist from (38.55,-14.10) to H1 (37.40,-15.05) = sqrt(1.15^2+0.95^2)=1.49 mm -> 1.49-0.90-0.23=0.36 mm CLEAR!
        v_gnd_c1 = (38.55, -14.10)
        out.extend(trace([m_lr, (39.20, -15.00), c1_gnd, v_gnd_c1], 0.20, "F.Cu", "GND"))
        out.append(via(v_gnd_c1[0], v_gnd_c1[1], "GND"))
        # Q1_S (40.20,-11.25) -> left to v_gnd_q1 (38.55,-11.35) -> joins B.Cu X=38.40 -> v_gnd_sw (38.40,-3.35) (0.75 mm west of ADC_A0 @ 39.30!)
        v_gnd_q1 = (38.55, -11.25)
        out.extend(trace([q_s, v_gnd_q1], 0.20, "F.Cu", "GND"))
        out.append(via(v_gnd_q1[0], v_gnd_q1[1], "GND"))
        out.extend(trace([v_gnd_c1, v_gnd_q1, (38.40, -11.20), v_gnd_sw], 0.22, "B.Cu", "GND"))

        # MIC_VDD (F.Cu): C1_VDD (39.20,-12.70) -> DOWN first to Y=-12.00 (1.00 mm clear of I2S_SD @ -13.00!) -> m_vdd -> center -> m_en!
        out.extend(trace([c1_vdd, (39.20, -12.00), m_vdd, (43.40, -12.00), (43.40, -15.00), m_en], 0.18, "F.Cu", "MIC_VDD"))
        v_vdd_top = (41.60, -12.00)
        out.append(via(v_vdd_top[0], v_vdd_top[1], "MIC_VDD"))

        # I2S_SD (F.Cu -> B.Cu): m_sd (42.45,-13.00) -> left to v_sd_top (41.00,-13.00)
        v_sd_top = (41.00, -13.00)
        out.extend(trace([m_sd, v_sd_top], 0.18, "F.Cu", "I2S_SD"))
        out.append(via(v_sd_top[0], v_sd_top[1], "I2S_SD"))

        # I2S_SCK (F.Cu -> B.Cu): m_sck (42.45,-14.00) -> left to v_sck_top (40.40,-14.00)
        v_sck_top = (40.40, -14.00)
        out.extend(trace([m_sck, v_sck_top], 0.18, "F.Cu", "I2S_SCK"))
        out.append(via(v_sck_top[0], v_sck_top[1], "I2S_SCK"))

        # I2S_WS (F.Cu -> B.Cu): m_ws (44.35,-14.00) -> right to v_ws_top (45.25,-14.00) -> straight down B.Cu X=45.65 to d3!
        v_ws_top = (45.25, -14.00)
        v_d3 = (45.65, d3[1])
        out.extend(trace([m_ws, v_ws_top], 0.18, "F.Cu", "I2S_WS"))
        out.append(via(v_ws_top[0], v_ws_top[1], "I2S_WS"))
        out.extend(trace([v_ws_top, (45.65, -14.00), v_d3], 0.18, "B.Cu", "I2S_WS"))
        out.append(via(v_d3[0], v_d3[1], "I2S_WS"))
        out.extend(trace([v_d3, d3], 0.18, "F.Cu", "I2S_WS"))

        # HAPTIC_D10 (100% B.Cu below R3_2 -> ZERO F.Cu crossings!):
        #   R3_2 (43.55,-9.70) -> via (44.65,-9.70) -> B.Cu down X=44.65 to Y=+17.45 -> left to X=29.55 -> up to via (29.55,+7.93) -> F.Cu d10!
        v_d10_t = (44.65, -9.70)
        v_d10_b = (29.55, d10[1])
        out.extend(trace([r3_d, v_d10_t], 0.18, "F.Cu", "HAPTIC_D10"))
        out.append(via(v_d10_t[0], v_d10_t[1], "HAPTIC_D10"))
        out.extend(trace([v_d10_t, (44.65, +17.45), (29.55, +17.45), v_d10_b], 0.18, "B.Cu", "HAPTIC_D10"))
        out.append(via(v_d10_b[0], v_d10_b[1], "HAPTIC_D10"))
        out.extend(trace([v_d10_b, d10], 0.18, "F.Cu", "HAPTIC_D10"))

        # GND to U1_13 (gnd_u = 27.59, +13.01): left to via (25.45,+13.01) -> B.Cu UP X=25.45 to Y=-2.00!
        v_gnd_u = (25.45, gnd_u[1])
        out.extend(trace([gnd_u, v_gnd_u], 0.26, "F.Cu", "GND"))
        out.append(via(v_gnd_u[0], v_gnd_u[1], "GND"))
        out.extend(trace([v_gnd_u, (25.45, -2.00)], 0.28, "B.Cu", "GND"))

        # 5 strictly nested B.Cu lanes at X = 39.30, 39.85, 40.40, 41.00, 41.60 (clears U1_23 @ 38.43 by 0.87 mm & GND @ 38.40 by 0.90 mm!):
        v_d0 = (41.60, d0[1])
        out.extend(trace([v_adc_top, (39.30, -16.10), (39.30, d0[1]), v_d0], 0.18, "B.Cu", "ADC_A0"))
        out.append(via(v_d0[0], v_d0[1], "ADC_A0"))
        out.extend(trace([v_d0, d0], 0.18, "F.Cu", "ADC_A0"))

        v_d1 = (41.60, d1[1])
        out.extend(trace([v_btn_top, (39.85, d1[1]), v_d1], 0.18, "B.Cu", "BTN_D1"))
        out.append(via(v_d1[0], v_d1[1], "BTN_D1"))
        out.extend(trace([v_d1, d1], 0.18, "F.Cu", "BTN_D1"))

        v_d2 = (41.60, d2[1])
        out.extend(trace([v_sck_top, (40.40, d2[1]), v_d2], 0.18, "B.Cu", "I2S_SCK"))
        out.append(via(v_d2[0], v_d2[1], "I2S_SCK"))
        out.extend(trace([v_d2, d2], 0.18, "F.Cu", "I2S_SCK"))

        v_d4 = (41.60, d4[1])
        out.extend(trace([v_sd_top, (41.00, d4[1]), v_d4], 0.18, "B.Cu", "I2S_SD"))
        out.append(via(v_d4[0], v_d4[1], "I2S_SD"))
        out.extend(trace([v_d4, d4], 0.18, "F.Cu", "I2S_SD"))

        v_d5 = (41.60, d5[1])
        out.extend(trace([v_vdd_top, v_d5], 0.18, "B.Cu", "MIC_VDD"))
        out.append(via(v_d5[0], v_d5[1], "MIC_VDD"))
        out.extend(trace([v_d5, d5], 0.18, "F.Cu", "MIC_VDD"))

    else:
        # ---------- vXl (LEFT CHEST) ----------
        # GND: m_gnd1 (5.65,-15.00) -> left to X=4.15 GND bus!
        out.extend(trace([m_gnd1, (4.15, m_gnd1[1])], 0.22, "F.Cu", "GND"))
        # GND: m_lr (7.55,-12.00) -> down to Y=-11.35 -> left to R4_2 (6.45,-10.55)! (0.25+ mm clear of m_en & R4_1!)
        out.extend(trace([m_lr, (7.55, -11.35), (6.45, -11.35), r4_0], 0.18, "F.Cu", "GND"))
        # GND: C1_GND (10.80,-14.10) & Q1_S (9.80,-9.35) -> B.Cu X=11.60 down to v_gnd_sw (11.60,-3.35)!
        # (Wait: X=11.60 clears MOTOR_MINUS @ 12.90 by 1.30 mm, clears H1 @ 12.60,-15.05 by 1.00+ mm, clears VDD lane @ 10.95 by 0.65 mm!)
        v_gnd_c1 = (11.60, -14.10)
        out.extend(trace([c1_gnd, v_gnd_c1], 0.20, "F.Cu", "GND"))
        out.append(via(v_gnd_c1[0], v_gnd_c1[1], "GND"))
        v_gnd_q1 = (11.60, -9.35)
        out.extend(trace([q_s, v_gnd_q1], 0.20, "F.Cu", "GND"))
        out.append(via(v_gnd_q1[0], v_gnd_q1[1], "GND"))
        out.extend(trace([v_gnd_c1, v_gnd_q1, v_gnd_sw], 0.22, "B.Cu", "GND"))
        # GND: sw_g_out (5.60,-4.45) -> via (4.75,-3.55) -> B.Cu X=4.75 down past D10 (+7.93) to Y=+9.50 -> X=4.15 -> via (4.15,gnd_u) -> F.Cu gnd_u!
        v_gnd_sw2 = (4.75, -3.55)
        v_gnd_ul = (4.15, gnd_u[1])
        out.extend(trace([sw_g_out, (4.75, sw_g_out[1]), v_gnd_sw2], 0.22, "F.Cu", "GND"))
        out.append(via(v_gnd_sw2[0], v_gnd_sw2[1], "GND"))
        out.append(via(v_gnd_ul[0], v_gnd_ul[1], "GND"))
        out.extend(trace([v_gnd_sw2, (4.75, +9.50), (4.15, +9.50), v_gnd_ul], 0.22, "B.Cu", "GND"))
        out.extend(trace([v_gnd_ul, gnd_u], 0.22, "F.Cu", "GND"))

        # HAPTIC_D10 (B.Cu X=4.15 -> clean outer-left straight shot to d10 @ 6.19,+7.93!)
        v_d10_t = (4.75, r3_y)
        v_d10_b = (4.15, d10[1])
        out.extend(trace([r3_d, v_d10_t], 0.18, "F.Cu", "HAPTIC_D10"))
        out.append(via(v_d10_t[0], v_d10_t[1], "HAPTIC_D10"))
        out.extend(trace([v_d10_t, (4.15, r3_y), v_d10_b], 0.18, "B.Cu", "HAPTIC_D10"))
        out.append(via(v_d10_b[0], v_d10_b[1], "HAPTIC_D10"))
        out.extend(trace([v_d10_b, d10], 0.18, "F.Cu", "HAPTIC_D10"))

        # MIC_VDD (F.Cu center spine straight to m_en @ Y=-12.00 -> 0.53 mm clear of m_ws @ -13.00!):
        out.extend(trace([m_vdd, (6.60, -15.00), (6.60, -12.00), m_en], 0.18, "F.Cu", "MIC_VDD"))
        v_vdd_mk = (8.95, -15.00)
        v_vdd_c1 = (10.95, -12.70)
        out.extend(trace([m_vdd, v_vdd_mk], 0.18, "F.Cu", "MIC_VDD"))
        out.append(via(v_vdd_mk[0], v_vdd_mk[1], "MIC_VDD"))
        out.extend(trace([c1_vdd, v_vdd_c1], 0.18, "F.Cu", "MIC_VDD"))
        out.append(via(v_vdd_c1[0], v_vdd_c1[1], "MIC_VDD"))
        out.extend(trace([v_vdd_mk, (10.95, -15.00), v_vdd_c1], 0.18, "B.Cu", "MIC_VDD"))

        # I2S_SD (F.Cu -> B.Cu X=10.30)
        v_sd_l = (9.70, -14.00)
        out.extend(trace([m_sd, v_sd_l], 0.18, "F.Cu", "I2S_SD"))
        out.append(via(v_sd_l[0], v_sd_l[1], "I2S_SD"))

        # I2S_SCK (F.Cu -> B.Cu X=9.65)
        v_sck_l = (9.65, -13.00)
        out.extend(trace([m_sck, v_sck_l], 0.18, "F.Cu", "I2S_SCK"))
        out.append(via(v_sck_l[0], v_sck_l[1], "I2S_SCK"))

        # I2S_WS (B.Cu X=5.35 -> bottom Y=+16.95 -> right edge X=24.25 -> d3!)
        v_ws_l = (4.85, -13.00)
        v_d3 = (24.25, d3[1])
        out.extend(trace([m_ws, v_ws_l], 0.18, "F.Cu", "I2S_WS"))
        out.append(via(v_ws_l[0], v_ws_l[1], "I2S_WS"))
        out.extend(trace([v_ws_l, (5.35, -12.50), (5.35, +16.95), (24.25, +16.95), v_d3], 0.18, "B.Cu", "I2S_WS"))
        out.append(via(v_d3[0], v_d3[1], "I2S_WS"))
        out.extend(trace([v_d3, d3], 0.18, "F.Cu", "I2S_WS"))

        # 5 strictly nested B.Cu lanes at X = 8.15, 9.00, 9.65, 10.30, 10.95 (clears v_vdd_mk @ 8.95 by 0.80 mm & GND @ 11.60 by 0.65 mm!):
        v_d0 = (20.20, d0[1])
        out.extend(trace([v_adc_top, (8.15, -16.10), (8.15, d0[1]), v_d0], 0.18, "B.Cu", "ADC_A0"))
        out.append(via(v_d0[0], v_d0[1], "ADC_A0"))
        out.extend(trace([v_d0, d0], 0.18, "F.Cu", "ADC_A0"))

        v_d1 = (20.20, d1[1])
        out.extend(trace([v_btn_top, (9.00, d1[1]), v_d1], 0.18, "B.Cu", "BTN_D1"))
        out.append(via(v_d1[0], v_d1[1], "BTN_D1"))
        out.extend(trace([v_d1, d1], 0.18, "F.Cu", "BTN_D1"))

        v_d2 = (20.20, d2[1])
        out.extend(trace([v_sck_l, (9.65, d2[1]), v_d2], 0.18, "B.Cu", "I2S_SCK"))
        out.append(via(v_d2[0], v_d2[1], "I2S_SCK"))
        out.extend(trace([v_d2, d2], 0.18, "F.Cu", "I2S_SCK"))

        v_d4 = (20.20, d4[1])
        out.extend(trace([v_sd_l, (10.30, -14.00), (10.30, d4[1]), v_d4], 0.18, "B.Cu", "I2S_SD"))
        out.append(via(v_d4[0], v_d4[1], "I2S_SD"))
        out.extend(trace([v_d4, d4], 0.18, "F.Cu", "I2S_SD"))

        v_d5 = (20.20, d5[1])
        out.extend(trace([v_vdd_c1, (10.95, +4.25), (20.20, +4.25), v_d5], 0.18, "B.Cu", "MIC_VDD"))
        out.append(via(v_d5[0], v_d5[1], "MIC_VDD"))
        out.extend(trace([v_d5, d5], 0.18, "F.Cu", "MIC_VDD"))

    out.append(")")

    pcb_path = os.path.join(OUT_DIR, f"armoryclicker_{tag}_carrier.kicad_pcb")
    pro_path = os.path.join(OUT_DIR, f"armoryclicker_{tag}_carrier.kicad_pro")
    with open(pcb_path, "w", encoding="utf-8") as fp:
        fp.write("\n".join(out))

    pro = {
        "meta": {"filename": os.path.basename(pro_path), "version": 1},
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
    with open(pro_path, "w", encoding="utf-8") as fp:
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
    with open(os.path.join(jlc_dir, "bom_jlcpcb.csv"), "w", newline="", encoding="utf-8") as fp:
        w = csv.writer(fp)
        w.writerow(["Comment", "Designator", "Footprint", "LCSC Part #"])
        w.writerows(bom_rows)

    bx_min = min(mx(EAR_X0), mx(MAIN_X1))
    cpl_parts = [
        ("Q1",  q1_x,  q1_y,  "Top", q1_rot),
        ("D1",  d1_x,  d1_y,  "Top", d1_rot),
        ("R1",  r1_x,  r1_y,  "Top", r1_rot),
        ("R2",  r2_x,  r2_y,  "Top", r2_rot),
        ("R3",  r3_x,  r3_y,  "Top", r3_rot),
        ("R4",  r4_x,  r4_y,  "Top", r4_rot),
        ("C1",  c1_x,  c1_y,  "Top", c1_rot),
        ("SW1", sw1_x, sw1_y, "Top", sw1_rot),
        ("MK1", mk1_x, mk1_y, "Top", mk1_rot),
    ]
    with open(os.path.join(jlc_dir, "cpl_jlcpcb.csv"), "w", newline="", encoding="utf-8") as fp:
        w = csv.writer(fp)
        w.writerow(["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
        for des, px, py, lay, rot in cpl_parts:
            w.writerow([des, f"{px - bx_min:.4f}mm", f"{BY1 - py:.4f}mm", lay, f"{rot:.1f}"])

    print(f"Wrote KiCad 10 PCB & JLCPCB BOM/CPL for {tag}: {pcb_path}")
    return pcb_path, jlc_dir


def run_drc_and_export(pcb_path: str, jlc_dir: str, tag: str):
    drc_json = os.path.join(OUT_DIR, f"drc_report_{tag}.json")
    cmd = [KICAD_CLI, "pcb", "drc", "--severity-all", "--exit-code-violations", "--format", "json", "-o", drc_json, pcb_path]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    with open(drc_json, "r", encoding="utf-8") as fp:
        rep = json.load(fp)
    v_cnt = len(rep.get("violations", []))
    u_cnt = len(rep.get("unconnected_items", []))
    print(f"  [{tag.upper()}] KiCad 10 DRC: rc={proc.returncode} | violations={v_cnt} | unconnected={u_cnt}")
    if v_cnt or u_cnt:
        for v in rep.get("violations", [])[:15]:
            its = [f"{it.get('description','')} @ ({it['pos']['x']:.2f},{it['pos']['y']:.2f})" for it in v.get("items", [])]
            print("    VIOL:", v.get("type"), v.get("description"), "::", " | ".join(its))
        for u in rep.get("unconnected_items", [])[:12]:
            print("    UNCONN:", u.get("description"))
        return False

    # Export Gerbers + Drill + Zip + Top/Bot SVGs!
    gerb_dir = os.path.join(jlc_dir, "gerbers")
    os.makedirs(gerb_dir, exist_ok=True)
    subprocess.run([
        KICAD_CLI, "pcb", "export", "gerbers",
        "-l", "F.Cu,B.Cu,F.Paste,B.Paste,F.SilkS,B.SilkS,F.Mask,B.Mask,Edge.Cuts",
        "--subtract-soldermask", "--use-drill-file-origin",
        "-o", gerb_dir, pcb_path,
    ], check=True)
    subprocess.run([
        KICAD_CLI, "pcb", "export", "drill",
        "--format", "excellon", "--drill-origin", "plot", "--excellon-units", "mm",
        "-o", gerb_dir + os.sep, pcb_path,
    ], check=True)
    zip_path = os.path.join(jlc_dir, "gerbers.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for fn in sorted(os.listdir(gerb_dir)):
            zf.write(os.path.join(gerb_dir, fn), fn)

    subprocess.run([
        KICAD_CLI, "pcb", "export", "svg",
        "-l", "F.Cu,B.Cu,F.SilkS,Edge.Cuts,F.Fab", "--page-size-mode", "2", "--exclude-drawing-sheet",
        "-o", os.path.join(OUT_DIR, f"{tag}_pcb_top.svg"), pcb_path,
    ], check=True)
    subprocess.run([
        KICAD_CLI, "pcb", "export", "svg",
        "-l", "B.Cu,B.SilkS,Edge.Cuts", "--page-size-mode", "2", "--mirror", "--exclude-drawing-sheet",
        "-o", os.path.join(OUT_DIR, f"{tag}_pcb_bot.svg"), pcb_path,
    ], check=True)
    print(f"  [{tag.upper()}] Exported Gerbers ({os.path.basename(zip_path)}) + Top/Bot SVGs cleanly!")
    return True


def main():
    ok = True
    for side in ("r", "l"):
        pcb_path, jlc_dir = build_variant(side)
        if not run_drc_and_export(pcb_path, jlc_dir, f"vx{side}"):
            ok = False
    if not ok:
        sys.exit(1)
    print("ALL vXr & vXl PCBs PASSED KiCad 10 DRC WITH 0 VIOLATIONS & 0 UNCONNECTED ITEMS!")


if __name__ == "__main__":
    main()
