"""
render_v6_populated.py
Generates a realistic, true-to-scale populated bench assembly diagram for ArmoryClicker v6.0
showing BOTH P1 (front lid, face-down, cavity UP) and P2 (backplate, chest-down, cavity UP)
with realistic component bodies, color bands, curved wire/lead bends, and numbered solder joints.

Outputs:
  - <artifact_dir>/v60_populated_bench.svg
  - <artifact_dir>/v60_populated_bench.png (2x high-res Playwright screenshot)
"""

import os
from playwright.sync_api import sync_playwright

ARTIFACT_DIR = r"C:\Users\davef\.gemini\antigravity\brain\2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb"
ENC_L = 48.80


def solder_dot(x, y, label="", dx=0, dy=-9, anchor="middle", bg="#0f172a", fg="#fde68a", r=4.2):
    out = [
        f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r+1.1:.1f}" fill="#475569" opacity="0.9"/>',
        f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}" fill="url(#solderGrad)"/>',
        f'<circle cx="{x-1.1:.1f}" cy="{y-1.1:.1f}" r="{r*0.33:.1f}" fill="#ffffff" opacity="0.85"/>',
    ]
    if label:
        bw = max(16, len(label) * 6.0 + 7)
        bx = x + dx - (bw / 2 if anchor == "middle" else (bw if anchor == "end" else 0))
        by = y + dy - 9
        out.append(
            f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="12.5" rx="3" '
            f'fill="{bg}" stroke="{fg}" stroke-width="0.9" opacity="0.95"/>'
        )
        out.append(
            f'<text x="{bx+bw/2:.1f}" y="{by+9.2:.1f}" fill="{fg}" font-size="8.0" '
            f'font-weight="700" text-anchor="middle">{label}</text>'
        )
    return "\n".join(out)


def wire_path(d, color, width=2.8, casing="#020617", dash=""):
    da = f' stroke-dasharray="{dash}"' if dash else ""
    return (
        f'<path d="{d}" fill="none" stroke="{casing}" stroke-width="{width+2.0:.1f}" '
        f'stroke-linecap="round" stroke-linejoin="round" opacity="0.85"{da}/>'
        f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{width:.1f}" '
        f'stroke-linecap="round" stroke-linejoin="round"{da}/>'
    )


def axial_resistor(cx, cy, length_px, body_w, body_h, body_fill, bands, label, lx_off=0, ly_off=0):
    """Draw a horizontal 1/4W axial resistor with realistic color bands."""
    x0 = cx - body_w / 2
    y0 = cy - body_h / 2
    out = [
        # rounded body + end caps
        f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{body_w:.1f}" height="{body_h:.1f}" rx="{body_h*0.42:.1f}" '
        f'fill="{body_fill}" stroke="#334155" stroke-width="1.0"/>',
    ]
    n = len(bands)
    for i, col in enumerate(bands):
        bx = x0 + 10 + i * ((body_w - 20) / max(1, n - 1)) - 2.2
        out.append(f'<rect x="{bx:.1f}" y="{y0+0.6:.1f}" width="4.2" height="{body_h-1.2:.1f}" rx="0.8" fill="{col}"/>')
    # specular sheen
    out.append(
        f'<rect x="{x0+4:.1f}" y="{y0+2.0:.1f}" width="{body_w-8:.1f}" height="{body_h*0.22:.1f}" '
        f'rx="2" fill="#ffffff" opacity="0.28"/>'
    )
    out.append(
        f'<text x="{cx+lx_off:.1f}" y="{cy+ly_off+3:.1f}" fill="#f1f5f9" font-size="8.0" '
        f'font-weight="800" text-anchor="middle">{label}</text>'
    )
    return "\n".join(out)


def build_p1_panel(ox=32, oy=318, s=12.6):
    """P1 Front Housing lying FACE-DOWN (open cavity UP): x_print = 48.80 - x_cad, y = y_cad (+Y UP)."""

    def px(x_cad):
        return ox + (ENC_L - x_cad) * s

    def py(y_cad):
        return oy - y_cad * s

    def rect_cad(x0, x1, y0, y1, fill, stroke="#475569", sw=1.2, rx=2, dash="", op=1.0):
        sx0, sx1 = min(px(x0), px(x1)), max(px(x0), px(x1))
        sy0, sy1 = min(py(y0), py(y1)), max(py(y0), py(y1))
        da = f' stroke-dasharray="{dash}"' if dash else ""
        return (
            f'<rect x="{sx0:.1f}" y="{sy0:.1f}" width="{sx1-sx0:.1f}" height="{sy1-sy0:.1f}" '
            f'rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}" opacity="{op}"{da}/>'
        )

    out = [
        # Title
        f'<text x="{ox + 24.4*s:.1f}" y="26" fill="#f8fafc" font-size="16" font-weight="800" text-anchor="middle">'
        f'P1 FRONT LID — POPULATED BENCH VIEW (FACE DOWN, LOOKING INSIDE)</text>',
        f'<text x="{ox + 24.4*s:.1f}" y="44" fill="#94a3b8" font-size="11.5" text-anchor="middle">'
        f'Right-Handed Match · 100% of Discrete Parts Flat in P1 · Every Joint Numbered · Zero 3-Way T/Y Splices</text>',
        # Outer shell + cavity + perimeter groove
        rect_cad(0, ENC_L, -19.3, 19.3, "#0d4a46", "#2dd4bf", 2.4, rx=28),
        rect_cad(2.85, 45.95, -17.50, 17.57, "#0f5b55", "#14b8a6", 1.1, rx=16, op=0.65),
        rect_cad(4.30, 44.32, -16.60, 16.00, "#0a1622", "#334155", 1.4, rx=10),
        # Full-size paddle dashed outline (22.8 x 21.6 mm)
        rect_cad(22.20, 43.80, -7.00, 15.80, "rgba(34,197,94,0.06)", "#22c55e", 1.4, rx=14, dash="7,4"),
        f'<text x="{px(33.0):.1f}" y="{py(16.25):.1f}" fill="#86efac" font-size="8.4" font-weight="700" text-anchor="middle">'
        f'FULL PADDLE 22.8×21.6 mm (0.91 mm RF-can gap)</text>',
        # South DIV1 plastic wall with open slot (-12.2..-9.2)
        rect_cad(24.90, 26.10, -16.55, -12.20, "#115e59", "#5eead4", 1.0, rx=1),
        rect_cad(24.90, 26.10, -9.20, -8.20, "#115e59", "#5eead4", 1.0, rx=1),
        f'<text x="{px(25.50):.1f}" y="{py(-10.70)+2.5:.1f}" fill="#5eead4" font-size="7.5" font-weight="700" text-anchor="middle" '
        f'transform="rotate(-90 {px(25.50):.1f} {py(-10.70):.1f})">SLOT</text>',
        # USB-C stadium cutout
        rect_cad(29.71, 40.71, -19.25, -16.60, "#020617", "#f59e0b", 2.0, rx=12),
        f'<text x="{px(35.21):.1f}" y="{py(-17.92)+3.5:.1f}" fill="#fbbf24" font-size="9.5" font-weight="800" text-anchor="middle">USB-C PORT</text>',
        # Plastic bus-bar snap-saddle pairs (teal nubs matching CAD!)
        *[rect_cad(xc - 0.70, xc + 0.70, 15.00 + 0.32, 15.00 + 0.87, "#115e59", "#2dd4bf", 0.7, rx=1) for xc in (6.40, 13.40, 20.40)],
        *[rect_cad(xc - 0.70, xc + 0.70, 15.00 - 0.87, 15.00 - 0.32, "#115e59", "#2dd4bf", 0.7, rx=1) for xc in (6.40, 13.40, 20.40)],
        *[rect_cad(xc - 0.70, xc + 0.70, 1.60 + 0.32, 1.60 + 0.87, "#115e59", "#2dd4bf", 0.7, rx=1) for xc in (6.40, 13.40, 20.40)],
        *[rect_cad(xc - 0.70, xc + 0.70, 1.60 - 0.87, 1.60 - 0.32, "#115e59", "#2dd4bf", 0.7, rx=1) for xc in (6.40, 13.40, 20.40)],
        *[rect_cad(xc - 0.50, xc + 0.50, 4.20 + 0.32, 4.20 + 0.82, "#115e59", "#2dd4bf", 0.7, rx=1) for xc in (15.80, 17.00)],
        *[rect_cad(xc - 0.50, xc + 0.50, 4.20 - 0.82, 4.20 - 0.32, "#115e59", "#2dd4bf", 0.7, rx=1) for xc in (15.80, 17.00)],
        # Discrete cradle rails (R1, R2, R3, D1, Q1 detent, A0 post)
        rect_cad(5.20, 14.20, 10.80, 13.20, "#0f1f2d", "#334155", 1.0, rx=3),
        rect_cad(5.20, 14.20, 7.00, 9.40, "#0f1f2d", "#334155", 1.0, rx=3),
        rect_cad(5.20, 14.20, 3.20, 5.60, "#0f1f2d", "#334155", 1.0, rx=3),
        rect_cad(15.60, 21.20, 11.40, 13.90, "#0f1f2d", "#334155", 1.0, rx=3),
        rect_cad(16.00, 20.80, 5.80, 10.60, "#061522", "#38bdf8", 1.4, rx=3),  # Q1 0.80 mm detent
        rect_cad(14.50, 15.50, 9.40, 10.80, "#083344", "#22d3ee", 1.2, rx=2),   # A0 post
        f'<text x="{px(15.00):.1f}" y="{py(10.10)-10:.1f}" fill="#22d3ee" font-size="7.5" font-weight="800" text-anchor="middle">A0</text>',
        # =====================================================================
        # 1. XIAO ESP32-C6 (BACK SIDE FACING UP, USB-C DOWN)
        # =====================================================================
        rect_cad(26.32, 44.10, -16.38, 4.58, "#0f2e24", "#34d399", 1.8, rx=8),
    ]

    # XIAO 14 Gold Castellated Edge Pads (LEFT = D0..D6, RIGHT = 5V..D7)
    left_pins = [("D0", -13.46, "#22d3ee"), ("D1", -10.91, "#3b82f6"), ("D2", -8.38, "#a78bfa"),
                 ("D3", -5.83, "#fb923c"), ("D4", -3.29, "#34d399"), ("D5", -0.76, "#ef4444"), ("D6", 1.78, "#94a3b8")]
    right_pins = [("5V", -13.46, "#94a3b8"), ("GND", -10.91, "#e2e8f0"), ("3V3", -8.38, "#94a3b8"),
                  ("D10", -5.83, "#facc15"), ("D9", -3.29, "#94a3b8"), ("D8", -0.76, "#94a3b8"), ("D7", 1.78, "#94a3b8")]
    for nm, yv, col in left_pins:
        out.append(f'<rect x="{px(43.80):.1f}" y="{py(yv)-7.5:.1f}" width="22" height="15" rx="3" fill="#eab308" stroke="#713f12" stroke-width="0.9"/>')
        out.append(f'<text x="{px(43.80)+26:.1f}" y="{py(yv)+3:.1f}" fill="{col}" font-size="8.2" font-weight="800" text-anchor="start">{nm}</text>')
    for nm, yv, col in right_pins:
        out.append(f'<rect x="{px(26.62)-22:.1f}" y="{py(yv)-7.5:.1f}" width="22" height="15" rx="3" fill="#eab308" stroke="#713f12" stroke-width="0.9"/>')
        out.append(f'<text x="{px(26.62)-26:.1f}" y="{py(yv)+3:.1f}" fill="{col}" font-size="8.2" font-weight="800" text-anchor="end">{nm}</text>')

    # XIAO underside BAT+ (LEFT) & BAT- (RIGHT) gold pads facing UP!
    bat_p_x, bat_p_y = px(36.99), py(1.95)
    bat_n_x, bat_n_y = px(34.45), py(1.95)
    out.append(f'<rect x="{bat_p_x-7:.1f}" y="{bat_p_y-14:.1f}" width="14" height="28" rx="3" fill="#facc15" stroke="#713f12" stroke-width="1.0"/>')
    out.append(f'<text x="{bat_p_x:.1f}" y="{bat_p_y+23:.1f}" fill="#fca5a5" font-size="7.6" font-weight="800" text-anchor="middle">BAT+</text>')
    out.append(f'<rect x="{bat_n_x-7:.1f}" y="{bat_n_y-14:.1f}" width="14" height="28" rx="3" fill="#facc15" stroke="#713f12" stroke-width="1.0"/>')
    out.append(f'<text x="{bat_n_x:.1f}" y="{bat_n_y+23:.1f}" fill="#cbd5e1" font-size="7.6" font-weight="800" text-anchor="middle">BAT-</text>')

    # =====================================================================
    # 2. SW1 (6x6 mm UPSIDE-DOWN TACTILE SWITCH, RIGHT LEGS ACTIVE!)
    # =====================================================================
    out.append(rect_cad(35.58, 41.63, 7.88, 13.93, "#1f2937", "#94a3b8", 1.5, rx=4))
    out.append(rect_cad(36.10, 41.10, 8.40, 13.40, "#334155", "#cbd5e1", 0.9, rx=3))
    out.append(f'<circle cx="{px(38.60):.1f}" cy="{py(10.90):.1f}" r="14" fill="#0f172a" stroke="#64748b" stroke-width="1.2"/>')
    out.append(f'<text x="{px(38.60):.1f}" y="{py(10.90)+3:.1f}" fill="#e2e8f0" font-size="9.5" font-weight="800" text-anchor="middle">SW1</text>')
    # Clipped stubs on LEFT
    for sy in (12.6, 9.2):
        out.append(f'<rect x="{px(41.63)-9:.1f}" y="{py(sy)-2.5:.1f}" width="9" height="5" fill="#94a3b8"/>')
    # Active bent legs on RIGHT (+X_print)
    sw_d1_x, sw_d1_y = px(34.30), py(12.60)
    sw_g_x, sw_g_y = px(34.30), py(9.20)
    out.append(f'<line x1="{px(35.58):.1f}" y1="{py(12.60):.1f}" x2="{sw_d1_x:.1f}" y2="{sw_d1_y:.1f}" stroke="#cbd5e1" stroke-width="3.6" stroke-linecap="round"/>')
    out.append(f'<line x1="{px(35.58):.1f}" y1="{py(9.20):.1f}" x2="{sw_g_x:.1f}" y2="{sw_g_y:.1f}" stroke="#cbd5e1" stroke-width="3.6" stroke-linecap="round"/>')
    out.append(f'<text x="{sw_d1_x+6:.1f}" y="{sw_d1_y+3:.1f}" fill="#93c5fd" font-size="7.4" font-weight="800">D1</text>')
    out.append(f'<text x="{sw_g_x+6:.1f}" y="{sw_g_y+3:.1f}" fill="#e2e8f0" font-size="7.4" font-weight="800">GND</text>')

    # =====================================================================
    # 3. MK1 (INMP441, Ø14 mm, MATCHED TO DAVE'S BENCH PHOTO: GND TOP-LEFT!)
    # =====================================================================
    mkx, mky = px(13.80), py(-7.90)
    out.append(f'<circle cx="{mkx:.1f}" cy="{mky:.1f}" r="{7.20*s:.1f}" fill="#115e59" stroke="#5eead4" stroke-width="1.6"/>')
    out.append(f'<circle cx="{mkx:.1f}" cy="{mky:.1f}" r="{6.90*s:.1f}" fill="#3b0764" stroke="#c084fc" stroke-width="1.8"/>')
    # Port hole snorkel path indicator
    out.append(f'<line x1="{mkx:.1f}" y1="{mky:.1f}" x2="{px(2.4):.1f}" y2="{py(-17.4):.1f}" stroke="#a78bfa" stroke-width="3.2" stroke-dasharray="6,4" opacity="0.55"/>')
    # Metallic MEMS cap center
    out.append(f'<circle cx="{mkx:.1f}" cy="{mky:.1f}" r="18" fill="#475569" stroke="#94a3b8" stroke-width="1.3"/>')
    out.append(f'<text x="{mkx:.1f}" y="{mky+3:.1f}" fill="#f1f5f9" font-size="8.0" font-weight="800" text-anchor="middle">MK1</text>')
    # 6 Gold Pads (GND top-left, VDD mid-left, SD bot-left; L/R top-right, WS mid-right, SCK bot-right)
    mk_pads = {
        "GND": (mkx - 52, mky - 28, "#e2e8f0", "end"),
        "VDD": (mkx - 56, mky + 0,  "#ef4444", "end"),
        "SD":  (mkx - 52, mky + 28, "#34d399", "end"),
        "LR":  (mkx + 52, mky - 28, "#cbd5e1", "start"),
        "WS":  (mkx + 56, mky + 0,  "#fb923c", "start"),
        "SCK": (mkx + 52, mky + 28, "#a78bfa", "start"),
    }
    for nm, (mx, my, col, anc) in mk_pads.items():
        lbl = "L/R" if nm == "LR" else nm
        offx = -9 if anc == "end" else 9
        out.append(f'<circle cx="{mx:.1f}" cy="{my:.1f}" r="5.5" fill="#eab308" stroke="#713f12" stroke-width="1.0"/>')
        out.append(f'<text x="{mx+offx:.1f}" y="{my+3:.1f}" fill="{col}" font-size="7.8" font-weight="800" text-anchor="{anc}">{lbl}</text>')
    # Bare jumper L/R -> GND across top of MK1
    out.append(wire_path(f"M {mk_pads['LR'][0]} {mk_pads['LR'][1]} C {mkx+20} {mky-48}, {mkx-20} {mky-48}, {mk_pads['GND'][0]} {mk_pads['GND'][1]}", "#cbd5e1", 2.0))

    # =====================================================================
    # 4. 3 ANCHORED BARE-COPPER BUS BARS (BAT+, GND, M-)
    # =====================================================================
    out.append(f'<line x1="{px(21.40):.1f}" y1="{py(15.00):.1f}" x2="{px(5.40):.1f}" y2="{py(15.00):.1f}" stroke="url(#copperGrad)" stroke-width="6.5" stroke-linecap="round"/>')
    out.append(f'<text x="{px(22.0):.1f}" y="{py(15.00)+3:.1f}" fill="#fca5a5" font-size="8.0" font-weight="800" text-anchor="end">BAT+</text>')
    out.append(f'<line x1="{px(21.40):.1f}" y1="{py(1.60):.1f}" x2="{px(5.40):.1f}" y2="{py(1.60):.1f}" stroke="url(#copperGrad)" stroke-width="6.5" stroke-linecap="round"/>')
    out.append(f'<text x="{px(22.0):.1f}" y="{py(1.60)+3:.1f}" fill="#e2e8f0" font-size="8.0" font-weight="800" text-anchor="end">GND</text>')
    out.append(f'<line x1="{px(17.70):.1f}" y1="{py(4.20):.1f}" x2="{px(15.10):.1f}" y2="{py(4.20):.1f}" stroke="url(#copperGrad)" stroke-width="6.5" stroke-linecap="round"/>')
    out.append(f'<text x="{px(18.10):.1f}" y="{py(4.20)+3:.1f}" fill="#f9a8d4" font-size="7.4" font-weight="800" text-anchor="end">M-</text>')

    # =====================================================================
    # 5. REALISTIC WIRE BENDS (ENAMEL 28 AWG & FEP 30 AWG)
    # =====================================================================
    # 28 AWG Enamel I2S + VDD wires through DIV1 slot (-12.2..-9.2)
    out.append(wire_path(f"M {px(42.83)+12} {py(-0.76)} C {px(36.0)} {py(-0.76)}, {px(30.0)} {py(-9.4)}, {px(25.5)} {py(-9.6)} C {px(21.0)} {py(-9.8)}, {mkx-68} {mky-10}, {mk_pads['VDD'][0]} {mk_pads['VDD'][1]}", "#ef4444", 1.7))
    out.append(wire_path(f"M {px(42.83)+12} {py(-3.29)} C {px(36.0)} {py(-3.29)}, {px(30.0)} {py(-10.1)}, {px(25.5)} {py(-10.2)} C {px(21.0)} {py(-10.3)}, {mkx-62} {mky+18}, {mk_pads['SD'][0]} {mk_pads['SD'][1]}", "#34d399", 1.7))
    out.append(wire_path(f"M {px(42.83)+12} {py(-5.83)} C {px(35.0)} {py(-5.83)}, {px(30.0)} {py(-10.9)}, {px(25.5)} {py(-10.9)} C {px(20.0)} {py(-10.9)}, {mkx+18} {mky+54}, {mk_pads['WS'][0]} {mk_pads['WS'][1]}", "#fb923c", 1.7))
    out.append(wire_path(f"M {px(42.83)+12} {py(-8.38)} C {px(34.0)} {py(-8.38)}, {px(29.0)} {py(-11.6)}, {px(25.5)} {py(-11.6)} C {px(19.0)} {py(-11.6)}, {mkx+18} {mky+62}, {mk_pads['SCK'][0]} {mk_pads['SCK'][1]}", "#a78bfa", 1.7))

    # MK1 GND -> G4 on GND bar
    g4_x, g4_y = px(15.20), py(1.60)
    out.append(wire_path(f"M {mk_pads['GND'][0]} {mk_pads['GND'][1]} C {mk_pads['GND'][0]-10} {py(-3.2)}, {g4_x} {py(-1.2)}, {g4_x} {g4_y}", "#94a3b8", 2.4))

    # XIAO D0 -> A0 post (around south-center? Runs neatly up X_print=23.8 to A0 post)
    a0_x, a0_y = px(15.00), py(10.10)
    out.append(wire_path(f"M {px(42.83)+12} {py(-13.46)} C {px(40.0)} {py(-13.46)}, {px(24.0)} {py(-13.0)}, {px(23.5)} {py(-5.0)} C {px(23.2)} {py(2.0)}, {px(22.2)} {py(10.1)}, {a0_x} {a0_y}", "#22d3ee", 2.2, dash="5,2"))

    # XIAO D1 -> SW1 upper leg
    out.append(wire_path(f"M {px(42.83)+12} {py(-10.91)} C {px(38.0)} {py(-10.91)}, {px(35.0)} {py(6.0)}, {sw_d1_x} {sw_d1_y}", "#3b82f6", 2.2))

    # SW1 lower leg -> G3 on GND bar
    g3_x, g3_y = px(18.00), py(1.60)
    out.append(wire_path(f"M {sw_g_x} {sw_g_y} C {px(28.5)} {py(9.2)}, {px(25.2)} {py(5.0)}, {g3_x} {g3_y}", "#94a3b8", 2.2))

    # XIAO BAT+ -> B2 on BAT+ bar
    b2_x, b2_y = px(18.20), py(15.00)
    out.append(wire_path(f"M {bat_p_x} {bat_p_y} C {bat_p_x+12} {py(8.0)}, {px(24.5)} {py(13.2)}, {b2_x} {b2_y}", "#ef4444", 2.6))

    # XIAO BAT- -> G1 on GND bar
    g1_x, g1_y = px(20.90), py(1.60)
    out.append(wire_path(f"M {bat_n_x} {bat_n_y} C {bat_n_x+8} {py(3.5)}, {g1_x-12} {py(3.5)}, {g1_x} {g1_y}", "#64748b", 2.5))

    # XIAO D10 -> R3 right leg
    r3_r_x, r3_r_y = px(5.20), py(4.40)
    out.append(wire_path(f"M {px(26.62)-12} {py(-5.83)} C {px(23.5)} {py(-5.83)}, {px(23.0)} {py(-1.2)}, {px(10.0)} {py(-1.0)} C {px(4.2)} {py(-0.8)}, {r3_r_x+14} {r3_r_y}, {r3_r_x} {r3_r_y}", "#facc15", 2.3))

    # =====================================================================
    # 6. REALISTIC DISCRETE BODIES & BENT COPPER LEADS (Q1, D1, R1, R2, R3)
    # =====================================================================
    # Q1 (BOJACK 2N2222 TO-92, flat face UP in 0.80 mm detent, legs pointing DOWN -Y: E, B, C!)
    q1_cx, q1_cy = px(18.40), py(8.20)
    q1_ex, q1_bx, q1_cx_leg = px(20.00), px(18.40), px(16.80)
    g2_x, g2_y = px(20.00), py(1.60)
    m1_x, m1_y = px(16.80), py(4.20)
    r3_l_x, r3_l_y = px(14.20), py(4.40)
    # Realistic curved bare metal legs
    out.append(f'<path d="M {q1_ex:.1f} {py(6.4):.1f} L {g2_x:.1f} {g2_y:.1f}" fill="none" stroke="url(#leadGrad)" stroke-width="3.0" stroke-linecap="round"/>')
    out.append(f'<path d="M {q1_bx:.1f} {py(6.4):.1f} C {q1_bx:.1f} {py(5.1):.1f}, {px(17.8):.1f} {py(4.9):.1f}, {px(15.6):.1f} {py(5.0):.1f} C {px(14.7):.1f} {py(5.0):.1f}, {r3_l_x-4:.1f} {r3_l_y:.1f}, {r3_l_x:.1f} {r3_l_y:.1f}" fill="none" stroke="url(#leadGrad)" stroke-width="3.0" stroke-linecap="round"/>')
    out.append(f'<path d="M {q1_cx_leg:.1f} {py(6.4):.1f} L {m1_x:.1f} {m1_y:.1f}" fill="none" stroke="url(#leadGrad)" stroke-width="3.0" stroke-linecap="round"/>')
    # D-shaped black epoxy body (flat face UP facing viewer!)
    out.append(f'<rect x="{q1_cx-24:.1f}" y="{q1_cy-22:.1f}" width="48" height="44" rx="5" fill="#111827" stroke="#64748b" stroke-width="1.3"/>')
    out.append(f'<text x="{q1_cx:.1f}" y="{q1_cy-4:.1f}" fill="#f8fafc" font-size="8.0" font-weight="800" text-anchor="middle">2N2222</text>')
    out.append(f'<text x="{q1_cx:.1f}" y="{q1_cy+8:.1f}" fill="#38bdf8" font-size="6.8" font-weight="700" text-anchor="middle">FLAT UP</text>')
    out.append(f'<text x="{q1_ex-6:.1f}" y="{py(5.1):.1f}" fill="#e2e8f0" font-size="7.5" font-weight="800" text-anchor="end">E</text>')
    out.append(f'<text x="{q1_bx:.1f}" y="{py(5.3):.1f}" fill="#fde047" font-size="7.5" font-weight="800" text-anchor="middle">B</text>')
    out.append(f'<text x="{q1_cx_leg+6:.1f}" y="{py(5.1):.1f}" fill="#f9a8d4" font-size="7.5" font-weight="800" text-anchor="start">C</text>')

    # D1 (SMA DO-214AC black body w/ silver Cathode K band on LEFT!)
    d1_cx, d1_cy = px(18.40), py(12.65)
    b1_x, b1_y = px(20.60), py(15.00)
    m2_x, m2_y = px(15.50), py(4.20)
    # Bent pigtail leads: K -> B1 (BAT+ bar); A -> hop over A0 w/ tubing -> M2 (M- bar)
    out.append(f'<path d="M {d1_cx-26:.1f} {d1_cy:.1f} C {b1_x-3:.1f} {d1_cy:.1f}, {b1_x:.1f} {py(13.8):.1f}, {b1_x:.1f} {b1_y:.1f}" fill="none" stroke="url(#leadGrad)" stroke-width="3.0" stroke-linecap="round"/>')
    out.append(wire_path(f"M {d1_cx+26:.1f} {d1_cy:.1f} C {px(15.1):.1f} {d1_cy:.1f}, {px(15.1):.1f} {py(10.1):.1f}, {px(15.2):.1f} {py(7.0):.1f} C {px(15.2):.1f} {py(5.6):.1f}, {m2_x:.1f} {py(5.0):.1f}, {m2_x:.1f} {m2_y:.1f}", "#c084fc", 2.2, dash="4,2"))
    # Body
    out.append(f'<rect x="{d1_cx-25:.1f}" y="{d1_cy-14:.1f}" width="50" height="28" rx="4" fill="#18181b" stroke="#a78bfa" stroke-width="1.3"/>')
    out.append(f'<rect x="{d1_cx-19:.1f}" y="{d1_cy-13.5:.1f}" width="6.5" height="27" fill="#e2e8f0"/>')  # Cathode band!
    out.append(f'<text x="{d1_cx+5:.1f}" y="{d1_cy+3:.1f}" fill="#f3e8ff" font-size="8.0" font-weight="800" text-anchor="middle">D1 M7</text>')
    out.append(f'<text x="{d1_cx-28:.1f}" y="{d1_cy-16:.1f}" fill="#e2e8f0" font-size="7.2" font-weight="800" text-anchor="end">K</text>')
    out.append(f'<text x="{d1_cx+28:.1f}" y="{d1_cy-16:.1f}" fill="#c084fc" font-size="7.2" font-weight="800" text-anchor="start">A (sleeve!)</text>')

    # R1 (220 kΩ) + realistic bent leads (Right -> B5 on BAT+ bar; Left -> A0 post)
    r1_cx, r1_cy = px(9.70), py(12.00)
    b5_x, b5_y = px(5.80), py(15.00)
    out.append(f'<path d="M {r1_cx+36:.1f} {r1_cy:.1f} C {b5_x:.1f} {r1_cy:.1f}, {b5_x:.1f} {py(13.2):.1f}, {b5_x:.1f} {b5_y:.1f}" fill="none" stroke="url(#leadGrad)" stroke-width="2.9" stroke-linecap="round"/>')
    out.append(f'<path d="M {r1_cx-36:.1f} {r1_cy:.1f} C {a0_x:.1f} {r1_cy:.1f}, {a0_x:.1f} {py(11.1):.1f}, {a0_x:.1f} {a0_y:.1f}" fill="none" stroke="url(#leadGrad)" stroke-width="2.9" stroke-linecap="round"/>')
    out.append(axial_resistor(r1_cx, r1_cy, 110, 74, 22, "#60a5fa", ["#dc2626", "#dc2626", "#111827", "#f97316", "#78350f"], "R1 220k", ly_off=-19))

    # R2 (220 kΩ) + realistic bent leads (Left -> A0 post; Right -> G6 on GND bar)
    r2_cx, r2_cy = px(9.70), py(8.20)
    g6_x, g6_y = px(5.80), py(1.60)
    out.append(f'<path d="M {r2_cx-36:.1f} {r2_cy:.1f} C {a0_x:.1f} {r2_cy:.1f}, {a0_x:.1f} {py(9.1):.1f}, {a0_x:.1f} {a0_y:.1f}" fill="none" stroke="url(#leadGrad)" stroke-width="2.9" stroke-linecap="round"/>')
    out.append(f'<path d="M {r2_cx+36:.1f} {r2_cy:.1f} C {g6_x:.1f} {r2_cy:.1f}, {g6_x:.1f} {py(5.0):.1f}, {g6_x:.1f} {g6_y:.1f}" fill="none" stroke="url(#leadGrad)" stroke-width="2.9" stroke-linecap="round"/>')
    out.append(axial_resistor(r2_cx, r2_cy, 110, 74, 22, "#60a5fa", ["#dc2626", "#dc2626", "#111827", "#f97316", "#78350f"], "R2 220k", ly_off=-19))

    # R3 (330 Ω)
    r3_cx, r3_cy = px(9.70), py(4.40)
    out.append(f'<path d="M {r3_cx-36:.1f} {r3_cy:.1f} L {r3_l_x:.1f} {r3_l_y:.1f}" fill="none" stroke="url(#leadGrad)" stroke-width="2.9" stroke-linecap="round"/>')
    out.append(f'<path d="M {r3_cx+36:.1f} {r3_cy:.1f} L {r3_r_x:.1f} {r3_r_y:.1f}" fill="none" stroke="url(#leadGrad)" stroke-width="2.9" stroke-linecap="round"/>')
    out.append(axial_resistor(r3_cx, r3_cy, 110, 74, 22, "#fde68a", ["#f97316", "#f97316", "#111827", "#111827", "#78350f"], "R3 330Ω", ly_off=-19))

    # XIAO center label pill placed ON TOP of wires for crystal readability!
    out.append(f'<rect x="{px(39.4):.1f}" y="{py(-4.5):.1f}" width="114" height="44" rx="6" fill="#061e17" stroke="#34d399" stroke-width="0.9" opacity="0.92"/>')
    out.append(f'<text x="{px(34.9):.1f}" y="{py(-5.9):.1f}" fill="#d1fae5" font-size="10.5" font-weight="800" text-anchor="middle">XIAO ESP32-C6</text>')
    out.append(f'<text x="{px(34.9):.1f}" y="{py(-7.4):.1f}" fill="#6ee7b7" font-size="7.2" text-anchor="middle">BACK UP · GLUE SOUTH PIERS</text>')
    out.append(f'<text x="{px(34.9):.1f}" y="{py(-8.6):.1f}" fill="#86efac" font-size="6.8" text-anchor="middle">(USB-C pointing ↓)</text>')

    # =====================================================================
    # 7. ALL NUMBERED SOLDER JOINTS (1-ON-1 ON BUS BARS, CLEARLY STAGGERED!)
    # =====================================================================
    b3_x, b3_y = px(15.30), py(15.00)
    b4_x, b4_y = px(11.30), py(15.00)
    g5_x, g5_y = px(11.30), py(1.60)
    m3_x, m3_y = px(16.15), py(4.20)

    out.append(solder_dot(b1_x, b1_y, "B1", dy=-15, fg="#fca5a5"))
    out.append(solder_dot(b2_x, b2_y, "B2", dy=-15, fg="#fca5a5"))
    out.append(solder_dot(b3_x, b3_y, "B3", dy=-15, fg="#f87171"))
    out.append(solder_dot(b4_x, b4_y, "B4", dy=-15, fg="#f87171"))
    out.append(solder_dot(b5_x, b5_y, "B5", dy=-15, fg="#fca5a5"))

    out.append(solder_dot(g1_x, g1_y, "G1", dx=-8, dy=+21, fg="#e2e8f0"))
    out.append(solder_dot(g2_x, g2_y, "G2", dx=+4, dy=+21, fg="#e2e8f0"))
    out.append(solder_dot(g3_x, g3_y, "G3", dx=+4, dy=+21, fg="#e2e8f0"))
    out.append(solder_dot(g4_x, g4_y, "G4", dx=0,  dy=+21, fg="#e2e8f0"))
    out.append(solder_dot(g5_x, g5_y, "G5", dx=0,  dy=+21, fg="#94a3b8"))
    out.append(solder_dot(g6_x, g6_y, "G6", dx=+6, dy=+21, fg="#e2e8f0"))

    out.append(solder_dot(m1_x, m1_y, "M1", dx=+14, dy=-12, fg="#f9a8d4"))
    out.append(solder_dot(m2_x, m2_y, "M2", dx=-14, dy=+20, fg="#f9a8d4"))
    out.append(solder_dot(m3_x, m3_y, "M3", dx=+18, dy=+20, fg="#d946ef"))

    out.append(solder_dot(a0_x, a0_y, "A0", dx=-17, dy=+4, anchor="end", fg="#22d3ee"))
    out.append(solder_dot(r3_l_x, r3_l_y, "B", dx=+14, dy=+20, fg="#fde047"))
    out.append(solder_dot(r3_r_x, r3_r_y, "D10", dx=+14, dy=-12, anchor="start", fg="#fde047"))
    out.append(solder_dot(sw_d1_x, sw_d1_y, "", r=3.8))
    out.append(solder_dot(sw_g_x, sw_g_y, "", r=3.8))
    out.append(solder_dot(bat_p_x, bat_p_y, "", r=4.0))
    out.append(solder_dot(bat_n_x, bat_n_y, "", r=4.0))

    return "\n".join(out)


def build_p2_panel(ox=770, oy=318, s=9.2):
    """P2 Chest Backplate lying CHEST-DOWN (open cavity UP): ONLY LiPo + 1034 + SW1 post + backstops!"""

    def px(x_cad):
        return ox + x_cad * s

    def py(y_cad):
        return oy - y_cad * s

    def rect_cad(x0, x1, y0, y1, fill, stroke="#475569", sw=1.2, rx=2, dash="", op=1.0):
        sx0, sx1 = min(px(x0), px(x1)), max(px(x0), px(x1))
        sy0, sy1 = min(py(y0), py(y1)), max(py(y0), py(y1))
        da = f' stroke-dasharray="{dash}"' if dash else ""
        return (
            f'<rect x="{sx0:.1f}" y="{sy0:.1f}" width="{sx1-sx0:.1f}" height="{sy1-sy0:.1f}" '
            f'rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}" opacity="{op}"{da}/>'
        )

    out = [
        f'<text x="{ox + 24.4*s:.1f}" y="26" fill="#f8fafc" font-size="16" font-weight="800" text-anchor="middle">'
        f'P2 CHEST BACKPLATE — POPULATED (ONLY 4 SEAM WIRES!)</text>',
        f'<text x="{ox + 24.4*s:.1f}" y="44" fill="#94a3b8" font-size="11.5" text-anchor="middle">'
        f'Chest-Down · 66.9 mm Wings · Zero Discrete Parts · 3.64 mm Empty Canyon Under XIAO BAT+/BAT-</text>',
        # Wings
        rect_cad(-9.05, 0.0, -19.3, 19.3, "#1e3a5f", "#60a5fa", 1.5, rx=6),
        rect_cad(-6.05, -2.50, -16.3, 16.3, "#020617", "#334155", 1.0, rx=3),
        rect_cad(ENC_L, ENC_L + 9.05, -19.3, 19.3, "#1e3a5f", "#60a5fa", 1.5, rx=6),
        rect_cad(ENC_L + 2.50, ENC_L + 6.05, -16.3, 16.3, "#020617", "#334155", 1.0, rx=3),
        # Pod shell & cavity
        rect_cad(0, ENC_L, -19.3, 19.3, "#172554", "#38bdf8", 2.2, rx=22),
        rect_cad(4.30, 44.32, -16.60, 16.00, "#0b1426", "#334155", 1.3, rx=10),
        # DIV1 divider wall + open book-hinge notch
        rect_cad(24.90, 26.10, -16.55, 5.60, "#334155", "#94a3b8", 1.0, rx=1),
        rect_cad(24.90, 26.10, 5.60, 15.00, "#0f172a", "#22c55e", 1.5, rx=2, dash="5,3"),
        f'<text x="{px(25.50):.1f}" y="{py(10.3):.1f}" fill="#86efac" font-size="7.5" font-weight="800" text-anchor="middle" '
        f'transform="rotate(-90 {px(25.50):.1f} {py(10.3):.1f})">OPEN NOTCH</text>',
        # XIAO rear shelves & +Y backstops
        rect_cad(26.10, 28.50, 4.78, 5.60, "#f97316", "#fed7aa", 1.1, rx=1),
        rect_cad(41.60, 44.32, 4.78, 5.60, "#f97316", "#fed7aa", 1.1, rx=1),
        f'<text x="{px(35.20):.1f}" y="{py(6.6):.1f}" fill="#fdba74" font-size="8.0" font-weight="800" text-anchor="middle">XIAO +Y BACKSTOPS</text>',
        # 3.64 mm empty canyon highlight (pill drawn AFTER wires!)
        rect_cad(26.60, 43.80, -4.40, 3.90, "rgba(34,197,94,0.09)", "#22c55e", 1.3, rx=6, dash="6,3"),
        # LP502030 LiPo pouch (realistic silver foil + yellow Kapton PCM top strip!)
        rect_cad(4.70, 24.62, -16.20, 14.55, "url(#lipoGrad)", "#94a3b8", 1.4, rx=5),
        rect_cad(4.85, 24.47, 11.40, 14.40, "#d97706", "#fbbf24", 1.0, rx=2, op=0.92),
        f'<text x="{px(14.66):.1f}" y="{py(12.90)+2.5:.1f}" fill="#fef3c7" font-size="7.5" font-weight="800" text-anchor="middle">PCM PROTECTION</text>',
        f'<text x="{px(14.66):.1f}" y="{py(-0.5):.1f}" fill="#1e293b" font-size="11.5" font-weight="800" text-anchor="middle">LP502030</text>',
        f'<text x="{px(14.66):.1f}" y="{py(-3.2):.1f}" fill="#334155" font-size="9.0" font-weight="700" text-anchor="middle">3.7V 250 mAh LiPo</text>',
        # 1034 Coin Haptic Motor (brushed metal + grommet!)
        f'<circle cx="{px(35.21):.1f}" cy="{py(-10.90):.1f}" r="{5.60*s:.1f}" fill="#1e293b" stroke="#64748b" stroke-width="1.4"/>',
        f'<circle cx="{px(35.21):.1f}" cy="{py(-10.90):.1f}" r="{5.00*s:.1f}" fill="url(#motorGrad)" stroke="#cbd5e1" stroke-width="1.2"/>',
        f'<rect x="{px(33.4):.1f}" y="{py(-5.1):.1f}" width="{3.6*s:.1f}" height="{1.4*s:.1f}" rx="3" fill="#0f172a" stroke="#475569"/>',
        f'<text x="{px(35.21):.1f}" y="{py(-10.2):.1f}" fill="#0f172a" font-size="10.5" font-weight="800" text-anchor="middle">1034 ERM</text>',
        f'<text x="{px(35.21):.1f}" y="{py(-12.3):.1f}" fill="#334155" font-size="8.0" font-weight="700" text-anchor="middle">150 ms min</text>',
        # SW1 fixed plunger post
        f'<circle cx="{px(38.60):.1f}" cy="{py(10.90):.1f}" r="{2.00*s:.1f}" fill="#14532d" stroke="#4ade80" stroke-width="2.0"/>',
        f'<text x="{px(38.60):.1f}" y="{py(14.0):.1f}" fill="#86efac" font-size="8.5" font-weight="800" text-anchor="middle">SW1 POST</text>',
        f'<text x="{px(38.60):.1f}" y="{py(12.7):.1f}" fill="#bbf7d0" font-size="7.5" text-anchor="middle">0.24 mm gap</text>',
        # 4 Flexible Seam Leads leaving P2 to P1 bus bars (smooth realistic curves!)
        # LiPo+ (Red) -> B4
        wire_path(f"M {px(10.8)} {py(14.40)} C {px(10.8)} {py(16.0)}, {px(17.0)} {py(16.0)}, {px(24.0)} {py(14.6)}", "#ef4444", 3.0),
        solder_dot(px(24.0), py(14.6), "→ B4 (BAT+)", dx=0, dy=-12, fg="#fca5a5"),
        # LiPo- (Black/Slate) -> G5
        wire_path(f"M {px(14.8)} {py(14.40)} C {px(14.8)} {py(15.2)}, {px(19.0)} {py(13.8)}, {px(24.0)} {py(12.0)}", "#64748b", 3.0),
        solder_dot(px(24.0), py(12.0), "→ G5 (GND)", dx=0, dy=+18, fg="#e2e8f0"),
        # Motor+ (Red) -> B3
        wire_path(f"M {px(36.3)} {py(-5.7)} C {px(36.8)} {py(0.0)}, {px(33.5)} {py(8.8)}, {px(27.8)} {py(9.5)}", "#ef4444", 2.7),
        solder_dot(px(27.8), py(9.5), "→ B3 (BAT+)", dx=+8, dy=-13, anchor="start", fg="#fca5a5"),
        # Motor- (Purple/Blue) -> M3
        wire_path(f"M {px(34.1)} {py(-5.7)} C {px(33.6)} {py(0.0)}, {px(31.8)} {py(7.0)}, {px(27.8)} {py(7.1)}", "#d946ef", 2.7),
        solder_dot(px(27.8), py(7.1), "→ M3 (M-)", dx=+10, dy=+18, anchor="start", fg="#f9a8d4"),
        # Canyon label pill on top of motor wires so it stays crisp!
        f'<rect x="{px(27.5):.1f}" y="{py(1.9):.1f}" width="142" height="32" rx="5" fill="#062216" stroke="#22c55e" stroke-width="0.9" opacity="0.92"/>',
        f'<text x="{px(35.20):.1f}" y="{py(0.5):.1f}" fill="#86efac" font-size="8.5" font-weight="800" text-anchor="middle">EMPTY 3.64 mm CANYON</text>',
        f'<text x="{px(35.20):.1f}" y="{py(-1.1):.1f}" fill="#bbf7d0" font-size="7.3" text-anchor="middle">Absorbs XIAO BAT+/BAT- &amp; slack</text>',
        # Helpful orientation compass note
        f'<rect x="{ox+4:.1f}" y="{oy+195:.1f}" width="445" height="62" rx="8" fill="#0f172a" stroke="#334155" stroke-width="1.2"/>',
        f'<text x="{ox+18:.1f}" y="{oy+216:.1f}" fill="#38bdf8" font-size="10" font-weight="800">OPEN-BOOK JOIN — ONLY 4 WIRES CROSS FROM P2 → P1</text>',
        f'<text x="{ox+18:.1f}" y="{oy+232:.1f}" fill="#e2e8f0" font-size="8.8">• B3 = Motor+ (Red)  ·  B4 = LiPo+ (Red)  →  BAT+ Bus Bar</text>',
        f'<text x="{ox+18:.1f}" y="{oy+247:.1f}" fill="#e2e8f0" font-size="8.8">• G5 = LiPo- (Black) → GND Bar   ·   M3 = Motor- (Blue/Blk) → M- Bar</text>',
    ]
    return "\n".join(out)


def build_legend(y=612):
    rows = [
        ("BAT+ BAR", "B1: D1-K  ·  B2: XIAO BAT+  ·  B3: Motor+  ·  B4: LiPo+  ·  B5: R1 right", "#fca5a5"),
        ("GND BAR",  "G1: XIAO BAT-  ·  G2: Q1-E  ·  G3: SW1 GND  ·  G4: MK1 GND/L/R  ·  G5: LiPo-  ·  G6: R2 right", "#e2e8f0"),
        ("M- BAR",   "M1: Q1-C (straight down 1.6 mm)  ·  M2: D1-A (sleeve over A0!)  ·  M3: Motor-", "#f9a8d4"),
        ("POINT-TO-POINT", "A0: R1L + R2L + XIAO D0   ·   B: Q1-B + R3L   ·   D10: XIAO D10 + R3R   ·   I2S: D2/D3/D4/D5 → MK1 (28 AWG enamel)", "#93c5fd"),
    ]
    out = [f'<rect x="28" y="{y}" width="1290" height="106" rx="10" fill="#0f172a" stroke="#1e293b" stroke-width="1.4"/>']
    for i, (k, desc, col) in enumerate(rows):
        ry = y + 24 + i * 23
        out.append(f'<text x="44" y="{ry}" fill="{col}" font-size="10.5" font-weight="800">{k}</text>')
        out.append(f'<text x="176" y="{ry}" fill="#e2e8f0" font-size="10.5">{desc}</text>')
    return "\n".join(out)


def main():
    svg = f'''<svg viewBox="0 0 1346 734" xmlns="http://www.w3.org/2000/svg" style="background:#020617;font-family:system-ui,-apple-system,Segoe UI,sans-serif">
  <defs>
    <radialGradient id="solderGrad" cx="35%" cy="30%" r="70%">
      <stop offset="0%" stop-color="#f8fafc"/>
      <stop offset="55%" stop-color="#cbd5e1"/>
      <stop offset="100%" stop-color="#64748b"/>
    </radialGradient>
    <linearGradient id="copperGrad" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#fdba74"/>
      <stop offset="50%" stop-color="#d97706"/>
      <stop offset="100%" stop-color="#92400e"/>
    </linearGradient>
    <linearGradient id="leadGrad" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#f1f5f9"/>
      <stop offset="50%" stop-color="#94a3b8"/>
      <stop offset="100%" stop-color="#475569"/>
    </linearGradient>
    <linearGradient id="lipoGrad" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#e2e8f0"/>
      <stop offset="50%" stop-color="#cbd5e1"/>
      <stop offset="100%" stop-color="#94a3b8"/>
    </linearGradient>
    <radialGradient id="motorGrad" cx="35%" cy="35%" r="70%">
      <stop offset="0%" stop-color="#f1f5f9"/>
      <stop offset="70%" stop-color="#94a3b8"/>
      <stop offset="100%" stop-color="#64748b"/>
    </radialGradient>
  </defs>
  {build_p1_panel()}
  {build_p2_panel()}
  {build_legend()}
</svg>'''

    svg_path = os.path.join(ARTIFACT_DIR, "v60_populated_bench.svg")
    png_path = os.path.join(ARTIFACT_DIR, "v60_populated_bench.png")
    with open(svg_path, "w", encoding="utf-8") as fp:
        fp.write(svg)

    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page(viewport={"width": 1346, "height": 734}, device_scale_factor=2)
        page.set_content(f"<html><body style='margin:0;background:#020617'>{svg}</body></html>")
        page.locator("svg").screenshot(path=png_path)
        b.close()
    print("Wrote:", svg_path)
    print("Wrote:", png_path)


if __name__ == "__main__":
    main()
