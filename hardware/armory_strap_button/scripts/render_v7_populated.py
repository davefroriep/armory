"""
render_v7_populated.py
Generates:
  1. <artifact_dir>/v70_populated_bench.svg & .png (DRC 42/43 mandatory Populated Base + Empty Lid view)
     - Left Panel: P2 BASE (chest-down, cavity UP — 100% of electronics stationary, single-layer,
       realistic bodies/color bands/polarity, curved wire & lead bends, numbered 1-on-1 solder joints!)
     - Right Panel: P1 EMPTY REMOVABLE LID (face-down, cavity UP — ZERO electronics, ZERO wires!)
     - Bottom: Solder Station Cheat Table (every numbered joint 1-on-1).
  2. <artifact_dir>/armoryclicker_v7_wiring_guide.html (DRC 45 standalone interactive mobile-responsive manual)
"""

import os
from playwright.sync_api import sync_playwright

ARTIFACT_DIR = r"C:\Users\davef\.gemini\antigravity\brain\2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb"
ENC_L = 63.00
ENC_W = 41.00


def solder_dot(x, y, label="", dx=0, dy=-9, anchor="middle", bg="#0f172a", fg="#fde68a", r=4.0):
    out = [
        f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r+1.0:.1f}" fill="#475569" opacity="0.9"/>',
        f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}" fill="url(#solderGrad)"/>',
        f'<circle cx="{x-1.0:.1f}" cy="{y-1.0:.1f}" r="{r*0.33:.1f}" fill="#ffffff" opacity="0.85"/>',
    ]
    if label:
        bw = max(16, len(label) * 5.8 + 7)
        bx = x + dx - (bw / 2 if anchor == "middle" else (bw if anchor == "end" else 0))
        by = y + dy - 9
        out.append(
            f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="12.2" rx="3" '
            f'fill="{bg}" stroke="{fg}" stroke-width="0.9" opacity="0.96"/>'
        )
        out.append(
            f'<text x="{bx+bw/2:.1f}" y="{by+9.0:.1f}" fill="{fg}" font-size="7.8" '
            f'font-weight="700" text-anchor="middle">{label}</text>'
        )
    return "\n".join(out)


def wire_path(d, color, width=2.6, casing="#020617", dash="", opacity=1.0):
    da = f' stroke-dasharray="{dash}"' if dash else ""
    op = f' opacity="{opacity:.2f}"' if opacity < 0.99 else ""
    return (
        f'<path d="{d}" fill="none" stroke="{casing}" stroke-width="{width+1.8:.1f}" '
        f'stroke-linecap="round" stroke-linejoin="round" opacity="{0.80*opacity:.2f}"{da}/>'
        f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{width:.1f}" '
        f'stroke-linecap="round" stroke-linejoin="round"{da}{op}/>'
    )


def axial_resistor(cx, cy, body_w, body_h, body_fill, bands, label, ly_off=0):
    x0 = cx - body_w / 2
    y0 = cy - body_h / 2
    out = [
        f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{body_w:.1f}" height="{body_h:.1f}" rx="{body_h*0.42:.1f}" '
        f'fill="{body_fill}" stroke="#334155" stroke-width="1.0"/>',
    ]
    n = len(bands)
    for i, col in enumerate(bands):
        bx = x0 + 9 + i * ((body_w - 18) / max(1, n - 1)) - 2.0
        out.append(f'<rect x="{bx:.1f}" y="{y0+0.6:.1f}" width="3.8" height="{body_h-1.2:.1f}" rx="0.7" fill="{col}"/>')
    out.append(
        f'<rect x="{x0+4:.1f}" y="{y0+1.8:.1f}" width="{body_w-8:.1f}" height="{body_h*0.22:.1f}" '
        f'rx="2" fill="#ffffff" opacity="0.28"/>'
    )
    out.append(
        f'<text x="{cx:.1f}" y="{cy+ly_off+3:.1f}" fill="#f8fafc" font-size="7.6" '
        f'font-weight="800" text-anchor="middle">{label}</text>'
    )
    return "\n".join(out)


def build_base_panel(ox=30, oy=318, s=11.6):
    """P2 BASE lying CHEST-DOWN (open cavity UP): right-handed x_svg = ox + x_cad*s, y_svg = oy - y_cad*s (+Y UP)."""

    def bx(x_cad):
        return ox + x_cad * s

    def by(y_cad):
        return oy - y_cad * s

    def rect_cad(x0, x1, y0, y1, fill, stroke="#475569", sw=1.2, rx=2, dash="", op=1.0):
        sx0, sx1 = min(bx(x0), bx(x1)), max(bx(x0), bx(x1))
        sy0, sy1 = min(by(y0), by(y1)), max(by(y0), by(y1))
        da = f' stroke-dasharray="{dash}"' if dash else ""
        return (
            f'<rect x="{sx0:.1f}" y="{sy0:.1f}" width="{sx1-sx0:.1f}" height="{sy1-sy0:.1f}" '
            f'rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}" opacity="{op}"{da}/>'
        )

    out = [
        f'<text x="{ox + 31.5*s:.1f}" y="26" fill="#f8fafc" font-size="16" font-weight="800" text-anchor="middle">'
        f'P2 BASE — POPULATED OPEN-BENCH VIEW (100% OF ELECTRONICS, ZERO STACKING)</text>',
        f'<text x="{ox + 31.5*s:.1f}" y="44" fill="#94a3b8" font-size="11.2" text-anchor="middle">'
        f'Right-Handed Bench View (+Y UP) · Build &amp; Test 100% Open Before Snapping Empty Lid · Every Joint 1-on-1</text>',
        # Outer pebble shell (63.0 x 41.0 mm), tucked crossbars dashed underneath, stepped tongue, interior cavity
        rect_cad(0, ENC_L, -20.50, 20.50, "#0f2e3d", "#38bdf8", 2.4, rx=26),
        rect_cad(1.80, 4.80, -16.30, 16.30, "rgba(56,189,248,0.08)", "#38bdf8", 1.1, rx=3, dash="5,3"),
        rect_cad(58.20, 61.20, -16.30, 16.30, "rgba(56,189,248,0.08)", "#38bdf8", 1.1, rx=3, dash="5,3"),
        rect_cad(1.80, 61.20, -14.50, 18.90, "#133a4c", "#0284c7", 1.0, rx=14, op=0.70),
        rect_cad(3.20, 59.80, -17.70, 17.50, "#0a1622", "#334155", 1.4, rx=10),
        # Subtle crossbars note
        f'<text x="{bx(3.30):.1f}" y="{by(-19.0):.1f}" fill="#7dd3fc" font-size="7.4" font-weight="700" text-anchor="middle">TUCKED BAR</text>',
        f'<text x="{bx(59.70):.1f}" y="{by(-19.0):.1f}" fill="#7dd3fc" font-size="7.4" font-weight="700" text-anchor="middle">TUCKED BAR</text>',
        # Plastic divider wall between LiPo and XIAO
        rect_cad(23.85, 24.85, -17.65, 12.00, "#115e59", "#5eead4", 1.0, rx=1),
        # Monolithic +Y XIAO backstop wall (Z=4.00..8.80, w/ center BAT+/BAT- floor arch X=31.2..37.2!)
        rect_cad(24.85, 31.20, 3.68, 4.88, "#115e59", "#5eead4", 1.2, rx=1),
        rect_cad(37.20, 43.45, 3.68, 4.88, "#115e59", "#5eead4", 1.2, rx=1),
        rect_cad(31.20, 37.20, 3.68, 4.88, "#0d3b38", "#2dd4bf", 1.0, rx=1, dash="3,2"),
        f'<rect x="{bx(31.0):.1f}" y="{by(4.78):.1f}" width="{6.4*s:.1f}" height="10.5" rx="2.5" fill="#042f2e" stroke="#2dd4bf" stroke-width="0.7"/>',
        f'<text x="{bx(34.20):.1f}" y="{by(4.28)+3.0:.1f}" fill="#5eead4" font-size="6.6" font-weight="800" text-anchor="middle">WALL + ARCH</text>',
        # Right XIAO low rail
        rect_cad(43.20, 43.95, -17.65, 4.88, "#115e59", "#2dd4bf", 0.8, rx=1, op=0.8),
        # Straight -Y mic acoustic duct dashed underneath
        rect_cad(50.30, 53.30, -20.50, -9.60, "rgba(167,139,250,0.14)", "#a78bfa", 1.1, rx=2, dash="4,3"),
        f'<text x="{bx(51.80):.1f}" y="{by(-19.10)+2.5:.1f}" fill="#c4b5fd" font-size="7.5" font-weight="800" text-anchor="middle">MIC DUCT</text>',
        # USB-C port indicator at -Y
        rect_cad(28.71, 39.71, -20.50, -17.70, "#020617", "#f59e0b", 1.8, rx=8),
        f'<text x="{bx(34.21):.1f}" y="{by(-19.10)+3.0:.1f}" fill="#fbbf24" font-size="8.6" font-weight="800" text-anchor="middle">USB-C (-Y)</text>',
    ]

    # =====================================================================
    # 1. LP502030 LiPo (Left Bay, flat on Z=4.00 floor)
    # =====================================================================
    out.append(rect_cad(3.55, 23.55, -17.10, 13.65, "#475569", "#94a3b8", 1.6, rx=8))
    out.append(rect_cad(4.10, 23.00, -16.50, 12.60, "#64748b", "#cbd5e1", 0.8, rx=6))
    # Kapton yellow PCM strip at north end
    out.append(rect_cad(4.20, 22.90, 12.10, 13.55, "#b45309", "#fbbf24", 1.0, rx=2))
    out.append(f'<text x="{bx(13.55):.1f}" y="{by(-1.0):.1f}" fill="#f8fafc" font-size="11.5" font-weight="800" text-anchor="middle">LP502030</text>')
    out.append(f'<text x="{bx(13.55):.1f}" y="{by(-3.2):.1f}" fill="#e2e8f0" font-size="8.8" text-anchor="middle">250 mAh LiPo</text>')
    out.append(f'<text x="{bx(13.55):.1f}" y="{by(-5.2):.1f}" fill="#cbd5e1" font-size="7.8" text-anchor="middle">4.76 mm · ZERO OVERLAY</text>')
    out.append(f'<text x="{bx(13.55):.1f}" y="{by(12.82)+2.5:.1f}" fill="#fef3c7" font-size="7.0" font-weight="800" text-anchor="middle">KAPTON PCM</text>')

    # =====================================================================
    # 2. XIAO ESP32-C6 (Center-Bottom, UPRIGHT on 1.00 mm corner piers!)
    # =====================================================================
    out.append(rect_cad(25.32, 43.10, -17.40, 3.56, "#0f2e24", "#34d399", 1.8, rx=6))
    # USB-C steel shell on top of south end
    out.append(rect_cad(29.74, 38.68, -17.60, -10.50, "#94a3b8", "#e2e8f0", 1.2, rx=4))
    out.append(f'<text x="{bx(34.21):.1f}" y="{by(-14.05)+3:.1f}" fill="#0f172a" font-size="7.5" font-weight="800" text-anchor="middle">USB-C</text>')
    # Brushed metal RF Shield Can in middle
    out.append(rect_cad(29.20, 39.20, -9.20, -0.20, "#64748b", "#cbd5e1", 1.2, rx=3))
    out.append(f'<text x="{bx(34.21):.1f}" y="{by(-4.0):.1f}" fill="#f8fafc" font-size="8.4" font-weight="800" text-anchor="middle">ESP32-C6</text>')
    out.append(f'<text x="{bx(34.21):.1f}" y="{by(-6.0):.1f}" fill="#e2e8f0" font-size="7.0" text-anchor="middle">RF SHIELD (1.80mm clr)</text>')
    # Underside BAT+ / BAT- ghost indicators (pre-soldered underneath!)
    out.append(rect_cad(35.30, 36.70, 0.20, 1.80, "rgba(250,204,21,0.22)", "#facc15", 0.9, rx=2, dash="2,2"))
    out.append(rect_cad(32.80, 34.20, 0.20, 1.80, "rgba(203,213,225,0.22)", "#cbd5e1", 0.9, rx=2, dash="2,2"))
    out.append(f'<text x="{bx(36.30):.1f}" y="{by(2.65):.1f}" fill="#fca5a5" font-size="6.8" font-weight="800" text-anchor="start">B+(bot)</text>')
    out.append(f'<text x="{bx(32.50):.1f}" y="{by(2.65):.1f}" fill="#cbd5e1" font-size="6.8" font-weight="800" text-anchor="end">B-(bot)</text>')

    # XIAO 14 Gold Castellated Pads (RIGHT = D0..D6, LEFT = 5V..D7!)
    right_pins = [
        ("D0", -14.47, "#22d3ee"), ("D1", -11.94, "#3b82f6"), ("D2", -9.39, "#a78bfa"),
        ("D3", -6.86, "#fb923c"), ("D4", -4.32, "#34d399"), ("D5", -1.77, "#ef4444"), ("D6", 0.77, "#64748b")
    ]
    left_pins = [
        ("5V", -14.47, "#64748b"), ("GND", -11.94, "#e2e8f0"), ("3V3", -9.39, "#64748b"),
        ("D10", -6.86, "#facc15"), ("D9", -4.32, "#64748b"), ("D8", -1.77, "#64748b"), ("D7", 0.77, "#64748b")
    ]
    for nm, yv, col in right_pins:
        out.append(f'<rect x="{bx(41.20):.1f}" y="{by(yv)-6.5:.1f}" width="18" height="13" rx="2.5" fill="#eab308" stroke="#713f12" stroke-width="0.9"/>')
        out.append(f'<text x="{bx(41.20)-4:.1f}" y="{by(yv)+2.8:.1f}" fill="{col}" font-size="7.6" font-weight="800" text-anchor="end">{nm}</text>')
    for nm, yv, col in left_pins:
        out.append(f'<rect x="{bx(25.60):.1f}" y="{by(yv)-6.5:.1f}" width="18" height="13" rx="2.5" fill="#eab308" stroke="#713f12" stroke-width="0.9"/>')
        out.append(f'<text x="{bx(25.60)+21:.1f}" y="{by(yv)+2.8:.1f}" fill="{col}" font-size="7.6" font-weight="800" text-anchor="start">{nm}</text>')

    # =====================================================================
    # 3. 1034 COIN HAPTIC MOTOR (Center-Top, directly on 0.60 mm chest floor!)
    # =====================================================================
    hx, hy = bx(31.20), by(11.20)
    out.append(f'<circle cx="{hx:.1f}" cy="{hy:.1f}" r="{6.05*s:.1f}" fill="#115e59" stroke="#5eead4" stroke-width="1.3"/>')
    out.append(f'<circle cx="{hx:.1f}" cy="{hy:.1f}" r="{5.00*s:.1f}" fill="#cbd5e1" stroke="#64748b" stroke-width="1.6"/>')
    out.append(f'<circle cx="{hx:.1f}" cy="{hy:.1f}" r="{3.70*s:.1f}" fill="#94a3b8" stroke="#e2e8f0" stroke-width="0.9"/>')
    out.append(f'<text x="{hx:.1f}" y="{hy-3:.1f}" fill="#0f172a" font-size="9.5" font-weight="800" text-anchor="middle">1034 ERM</text>')
    out.append(f'<text x="{hx:.1f}" y="{hy+9:.1f}" fill="#1e293b" font-size="7.4" font-weight="700" text-anchor="middle">0.60mm FLOOR</text>')

    # =====================================================================
    # 4. INMP441 MIC (Right-Bottom, PADS-UP! GND Top-Left matching Dave's photo)
    # =====================================================================
    mkx, mky = bx(51.80), by(-9.60)
    out.append(f'<circle cx="{mkx:.1f}" cy="{mky:.1f}" r="{7.60*s:.1f}" fill="#115e59" stroke="#5eead4" stroke-width="1.4"/>')
    out.append(f'<circle cx="{mkx:.1f}" cy="{mky:.1f}" r="{6.90*s:.1f}" fill="#3b0764" stroke="#c084fc" stroke-width="1.7"/>')
    out.append(f'<circle cx="{mkx:.1f}" cy="{mky:.1f}" r="16" fill="#475569" stroke="#94a3b8" stroke-width="1.2"/>')
    out.append(f'<text x="{mkx:.1f}" y="{mky+2.8:.1f}" fill="#f1f5f9" font-size="7.8" font-weight="800" text-anchor="middle">MK1</text>')
    mk_pads = {
        "GND": (mkx - 46, mky - 25, "#e2e8f0", "end"),
        "VDD": (mkx - 50, mky + 0,  "#ef4444", "end"),
        "SD":  (mkx - 46, mky + 25, "#34d399", "end"),
        "LR":  (mkx + 46, mky - 25, "#cbd5e1", "start"),
        "WS":  (mkx + 50, mky + 0,  "#fb923c", "start"),
        "SCK": (mkx + 46, mky + 25, "#a78bfa", "start"),
    }
    for nm, (mx, my, col, anc) in mk_pads.items():
        lbl = "L/R" if nm == "LR" else nm
        # Place pad labels cleanly INSIDE the purple MK1 disc so incoming wires never touch text!
        inner_anc = "start" if anc == "end" else "end"
        offx = 8 if anc == "end" else -8
        out.append(f'<circle cx="{mx:.1f}" cy="{my:.1f}" r="4.8" fill="#eab308" stroke="#713f12" stroke-width="0.9"/>')
        out.append(f'<text x="{mx+offx:.1f}" y="{my+2.6:.1f}" fill="{col}" font-size="7.4" font-weight="800" text-anchor="{inner_anc}">{lbl}</text>')
    # Short bare jumper L/R -> GND across top of MK1
    out.append(wire_path(f"M {mk_pads['LR'][0]} {mk_pads['LR'][1]} C {mkx+16} {mky-44}, {mkx-16} {mky-44}, {mk_pads['GND'][0]} {mk_pads['GND'][1]}", "#cbd5e1", 1.8))

    # =====================================================================
    # 5. SW1 (6x6 mm UPRIGHT STATIONARY, 6 mm stem from Box 1 kit!)
    # =====================================================================
    out.append(rect_cad(48.03, 55.17, -0.96, 6.96, "#115e59", "#5eead4", 1.1, rx=3))
    out.append(rect_cad(48.18, 54.22, -0.02, 6.02, "#1f2937", "#94a3b8", 1.4, rx=3))
    out.append(rect_cad(48.70, 53.70, 0.50, 5.50, "#334155", "#cbd5e1", 0.9, rx=2))
    out.append(f'<circle cx="{bx(51.20):.1f}" cy="{by(3.00):.1f}" r="14" fill="#0f172a" stroke="#38bdf8" stroke-width="1.6"/>')
    out.append(f'<text x="{bx(51.20):.1f}" y="{by(3.00)+2.8:.1f}" fill="#f8fafc" font-size="8.0" font-weight="800" text-anchor="middle">SW1</text>')
    # Active bent legs on LEFT (-X) facing XIAO & GND bus
    sw_g_x, sw_g_y = bx(46.80), by(4.70)
    sw_d_x, sw_d_y = bx(46.80), by(1.30)
    out.append(f'<line x1="{bx(48.18):.1f}" y1="{by(4.70):.1f}" x2="{sw_g_x:.1f}" y2="{sw_g_y:.1f}" stroke="#cbd5e1" stroke-width="3.2" stroke-linecap="round"/>')
    out.append(f'<line x1="{bx(48.18):.1f}" y1="{by(1.30):.1f}" x2="{sw_d_x:.1f}" y2="{sw_d_y:.1f}" stroke="#cbd5e1" stroke-width="3.2" stroke-linecap="round"/>')
    out.append(f'<text x="{bx(48.35):.1f}" y="{sw_g_y+2.5:.1f}" fill="#e2e8f0" font-size="6.8" font-weight="800" text-anchor="start">G</text>')
    out.append(f'<text x="{bx(48.35):.1f}" y="{sw_d_y+2.5:.1f}" fill="#93c5fd" font-size="6.8" font-weight="800" text-anchor="start">D1</text>')

    # =====================================================================
    # 6. FLAT DISCRETE + 3-BUS-BAR DECK (Snap-Saddles + Bare Copper Rails)
    # =====================================================================
    for xc in (39.60, 48.00, 56.40):
        out.append(rect_cad(xc - 0.70, xc + 0.70, 16.65 + 0.32, 16.65 + 0.82, "#115e59", "#2dd4bf", 0.7, rx=1))
        out.append(rect_cad(xc - 0.70, xc + 0.70, 16.65 - 0.82, 16.65 - 0.32, "#115e59", "#2dd4bf", 0.7, rx=1))
        out.append(rect_cad(xc - 0.70, xc + 0.70, 7.90 + 0.32, 7.90 + 0.82, "#115e59", "#2dd4bf", 0.7, rx=1))
        out.append(rect_cad(xc - 0.70, xc + 0.70, 7.90 - 0.82, 7.90 - 0.32, "#115e59", "#2dd4bf", 0.7, rx=1))
    # M- & A0 junction posts
    out.append(rect_cad(44.10, 45.30, 12.10, 13.70, "#4a044e", "#f472b6", 1.1, rx=2))
    out.append(rect_cad(56.60, 57.80, 12.80, 14.40, "#083344", "#22d3ee", 1.1, rx=2))
    # Bare copper BAT+ & GND straight bus bars (labels cleanly in open space, zero wire/circle overlap!)
    out.append(f'<line x1="{bx(38.20):.1f}" y1="{by(16.65):.1f}" x2="{bx(58.40):.1f}" y2="{by(16.65):.1f}" stroke="url(#copperGrad)" stroke-width="5.6" stroke-linecap="round"/>')
    out.append(f'<text x="{bx(59.20):.1f}" y="{by(17.20):.1f}" fill="#fca5a5" font-size="7.6" font-weight="800" text-anchor="end">BAT+</text>')
    out.append(f'<line x1="{bx(38.20):.1f}" y1="{by(7.90):.1f}" x2="{bx(58.40):.1f}" y2="{by(7.90):.1f}" stroke="url(#copperGrad)" stroke-width="5.6" stroke-linecap="round"/>')
    out.append(f'<text x="{bx(55.40):.1f}" y="{by(6.35):.1f}" fill="#e2e8f0" font-size="7.6" font-weight="800" text-anchor="middle">GND BAR</text>')

    # =====================================================================
    # 7. REALISTIC CURVED WIRE & LEAD ROUTES (ZERO 3-WAY SPLICES!)
    # =====================================================================
    # LiPo RED -> B1 (BAT+ bar @ X=38.6) & LiPo BLK -> G1 (GND bar @ X=38.6)
    out.append(wire_path(f"M {bx(18.0)} {by(13.6)} C {bx(21.0)} {by(16.6)}, {bx(28.0)} {by(17.1)}, {bx(38.6)} {by(16.65)}", "#ef4444", 2.6))
    out.append(wire_path(f"M {bx(15.5)} {by(13.6)} C {bx(20.0)} {by(16.0)}, {bx(24.0)} {by(15.8)}, {bx(24.6)} {by(5.4)} C {bx(25.0)} {by(5.2)}, {bx(36.0)} {by(5.4)}, {bx(38.6)} {by(7.90)}", "#94a3b8", 2.4))
    # XIAO underside BAT+ & BAT- (dashed under XIAO -> through arch X=31.2..37.2 -> BAT+/GND bars!)
    out.append(wire_path(f"M {bx(36.0)} {by(1.0)} C {bx(36.0)} {by(4.5)}, {bx(36.8)} {by(5.8)}, {bx(37.5)} {by(15.2)} C {bx(37.8)} {by(16.4)}, {bx(41.4)} {by(16.65)}, {bx(41.4)} {by(16.65)}", "#f87171", 2.0, dash="5,3", opacity=0.9))
    out.append(wire_path(f"M {bx(33.4)} {by(1.0)} C {bx(33.4)} {by(4.5)}, {bx(35.0)} {by(6.0)}, {bx(40.6)} {by(7.90)}", "#cbd5e1", 2.0, dash="5,3", opacity=0.9))
    # XIAO GND (left pad) -> LiPo- / GND bar
    out.append(wire_path(f"M {bx(25.6)} {by(-11.94)} C {bx(24.4)} {by(-11.94)}, {bx(24.4)} {by(5.8)}, {bx(38.6)} {by(7.90)}", "#94a3b8", 1.9, opacity=0.85))
    # XIAO D10 (left pad) -> R3 right leg (routed neatly along +Y backstop shelf)
    out.append(wire_path(f"M {bx(25.6)} {by(-6.86)} C {bx(24.6)} {by(-6.86)}, {bx(24.6)} {by(4.6)}, {bx(36.5)} {by(5.3)} C {bx(44.5)} {by(5.8)}, {bx(56.5)} {by(7.2)}, {bx(56.6)} {by(9.85)}", "#facc15", 2.1))
    # 1034 Motor M+ -> B2 (BAT+ bar @ X=43.8) & M- -> M1 post @ (44.7, 12.9)
    out.append(wire_path(f"M {bx(36.2)} {by(12.2)} C {bx(37.8)} {by(12.6)}, {bx(38.0)} {by(16.65)}, {bx(43.8)} {by(16.65)}", "#ef4444", 2.4))
    out.append(wire_path(f"M {bx(36.2)} {by(10.2)} C {bx(37.4)} {by(10.2)}, {bx(37.8)} {by(13.2)}, {bx(44.7)} {by(12.9)}", "#ec4899", 2.4))
    # XIAO D0 -> A0 post @ (57.2, 13.6) (routed cleanly up right gap beside SW1!)
    out.append(wire_path(f"M {bx(42.7)} {by(-14.47)} C {bx(44.2)} {by(-14.47)}, {bx(44.2)} {by(-1.0)}, {bx(45.2)} {by(0.0)} C {bx(56.8)} {by(0.0)}, {bx(58.5)} {by(6.0)}, {bx(57.2)} {by(13.6)}", "#22d3ee", 2.0))
    # XIAO D1 -> SW1 bottom-left leg
    out.append(wire_path(f"M {bx(42.7)} {by(-11.94)} C {bx(44.4)} {by(-11.94)}, {bx(44.8)} {by(1.30)}, {sw_d_x} {sw_d_y}", "#3b82f6", 2.1))
    # SW1 top-left leg -> G3 on GND bar @ X=46.8
    out.append(wire_path(f"M {sw_g_x} {sw_g_y} C {sw_g_x} {by(6.4)}, {bx(46.8)} {by(7.90)}, {bx(46.8)} {by(7.90)}", "#cbd5e1", 2.2))
    # XIAO D5/D4/D3/D2 -> INMP441 (super short direct 28 AWG enamel runs!)
    out.append(wire_path(f"M {bx(42.7)} {by(-1.77)} C {bx(45.2)} {by(-1.77)}, {bx(45.5)} {by(-9.6)}, {mk_pads['VDD'][0]} {mk_pads['VDD'][1]}", "#ef4444", 1.8))
    out.append(wire_path(f"M {bx(42.7)} {by(-4.32)} C {bx(45.0)} {by(-4.32)}, {bx(45.2)} {by(-11.8)}, {mk_pads['SD'][0]} {mk_pads['SD'][1]}", "#34d399", 1.8))
    out.append(wire_path(f"M {bx(42.7)} {by(-6.86)} C {bx(44.6)} {by(-6.86)}, {bx(46.0)} {by(-16.2)}, {bx(54.5)} {by(-16.0)} C {bx(57.5)} {by(-15.5)}, {mk_pads['WS'][0]+12} {mk_pads['WS'][1]}, {mk_pads['WS'][0]} {mk_pads['WS'][1]}", "#fb923c", 1.8))
    out.append(wire_path(f"M {bx(42.7)} {by(-9.39)} C {bx(44.5)} {by(-9.39)}, {bx(46.2)} {by(-15.2)}, {bx(53.5)} {by(-15.0)} C {bx(56.5)} {by(-14.6)}, {mk_pads['SCK'][0]+10} {mk_pads['SCK'][1]}, {mk_pads['SCK'][0]} {mk_pads['SCK'][1]}", "#a78bfa", 1.8))
    # MK1 GND -> G5 on GND bar @ X=57.8 (up right outer margin!)
    out.append(wire_path(f"M {mk_pads['GND'][0]} {mk_pads['GND'][1]} C {bx(46.2)} {by(-3.0)}, {bx(45.6)} {by(6.0)}, {bx(44.0)} {by(7.90)}", "#94a3b8", 2.0))

    # =====================================================================
    # 8. DISCRETE COMPONENT BODIES (Q1, D1, R1, R2, R3 + BENT METALLIC LEADS)
    # =====================================================================
    # Q1 BOJACK 2N2222 (FLAT UP, legs RIGHT +X: Top C=12.4, Mid B=11.1, Bot E=9.8)
    out.append(rect_cad(38.40, 43.20, 8.80, 13.40, "#0f172a", "#38bdf8", 1.5, rx=3))
    out.append(f'<text x="{bx(40.80):.1f}" y="{by(11.6):.1f}" fill="#f8fafc" font-size="8.0" font-weight="800" text-anchor="middle">Q1</text>')
    out.append(f'<text x="{bx(40.80):.1f}" y="{by(10.0):.1f}" fill="#7dd3fc" font-size="6.4" font-weight="700" text-anchor="middle">FLAT UP</text>')
    # Q1 metallic legs curving straight to M-, R3-L, GND bar
    out.append(wire_path(f"M {bx(43.2)} {by(12.4)} C {bx(43.8)} {by(12.4)}, {bx(44.2)} {by(12.9)}, {bx(44.7)} {by(12.9)}", "#f472b6", 2.2))
    out.append(wire_path(f"M {bx(43.2)} {by(11.1)} C {bx(45.2)} {by(11.1)}, {bx(45.8)} {by(9.85)}, {bx(47.2)} {by(9.85)}", "#facc15", 2.2))
    out.append(wire_path(f"M {bx(43.2)} {by(9.8)} C {bx(44.0)} {by(9.8)}, {bx(44.0)} {by(8.6)}, {bx(44.0)} {by(7.90)}", "#cbd5e1", 2.2))

    # D1 SMA M7/ES1J (horizontal above Q1, Left K stripe -> BAT+ bar, Right A -> M- post!)
    out.append(rect_cad(38.40, 43.60, 14.00, 15.90, "#1e293b", "#94a3b8", 1.3, rx=2))
    out.append(rect_cad(38.60, 39.40, 14.05, 15.85, "#e2e8f0", "#f8fafc", 0.5, rx=1))  # Cathode band!
    out.append(f'<text x="{bx(41.40):.1f}" y="{by(14.95)+2.5:.1f}" fill="#f8fafc" font-size="7.2" font-weight="800" text-anchor="middle">D1 K</text>')
    out.append(wire_path(f"M {bx(38.4)} {by(14.95)} C {bx(38.2)} {by(15.8)}, {bx(38.6)} {by(16.65)}, {bx(41.4)} {by(16.65)}", "#fca5a5", 2.0))
    out.append(wire_path(f"M {bx(43.6)} {by(14.95)} C {bx(44.5)} {by(14.95)}, {bx(44.7)} {by(13.8)}, {bx(44.7)} {by(12.9)}", "#f472b6", 2.0))

    # R1 (220k Red-Red-Yellow-Gold), R2 (220k), R3 (330R Orange-Orange-Brown-Gold)
    # R1 leads: Left -> BAT+ bar (X=46.8), Right -> A0 post (57.2, 13.6)
    out.append(wire_path(f"M {bx(47.2)} {by(14.85)} C {bx(46.6)} {by(14.85)}, {bx(46.8)} {by(16.65)}, {bx(46.8)} {by(16.65)}", "#cbd5e1", 2.1))
    out.append(wire_path(f"M {bx(55.4)} {by(14.85)} C {bx(56.6)} {by(14.85)}, {bx(57.2)} {by(14.2)}, {bx(57.2)} {by(13.6)}", "#cbd5e1", 2.1))
    # R2 leads: Right -> A0 post (57.2, 13.6), Left -> GND bar (X=46.8? No, drop right-side or left-side X=46.4 -> X=51.0 on GND!)
    out.append(wire_path(f"M {bx(55.4)} {by(12.35)} C {bx(56.6)} {by(12.35)}, {bx(57.2)} {by(13.0)}, {bx(57.2)} {by(13.6)}", "#cbd5e1", 2.1))
    out.append(wire_path(f"M {bx(47.2)} {by(12.35)} C {bx(46.4)} {by(12.35)}, {bx(46.4)} {by(8.6)}, {bx(51.4)} {by(7.90)}", "#cbd5e1", 2.1))
    # R3 leads: Left -> Q1-B (already drawn), Right -> D10 wire (X=56.6, Y=9.85)
    out.append(wire_path(f"M {bx(55.4)} {by(9.85)} L {bx(56.6)} {by(9.85)}", "#cbd5e1", 2.1))

    out.append(axial_resistor(bx(51.30), by(14.85), 82, 17, "#1e40af", ["#ef4444", "#ef4444", "#facc15", "#eab308"], "R1 220k"))
    out.append(axial_resistor(bx(51.30), by(12.35), 82, 17, "#1e40af", ["#ef4444", "#ef4444", "#facc15", "#eab308"], "R2 220k"))
    out.append(axial_resistor(bx(51.30), by(9.85),  82, 17, "#1e40af", ["#f97316", "#f97316", "#78350f", "#eab308"], "R3 330Ω"))

    # =====================================================================
    # 9. NUMBERED 1-ON-1 SOLDER JOINT BADGES (ZERO OVERLAPS!)
    # =====================================================================
    joints = [
        (bx(38.6), by(16.65), "B1", -12, -10, "end", "#7f1d1d", "#fca5a5"),
        (bx(41.4), by(16.65), "B2",   0, -10, "middle", "#7f1d1d", "#fca5a5"),
        (bx(43.8), by(16.65), "B3",   8, -10, "start", "#7f1d1d", "#fca5a5"),
        (bx(46.8), by(16.65), "B4",  12, -10, "start", "#7f1d1d", "#fca5a5"),
        (bx(38.6), by(7.90),  "G1", -10,  16, "end", "#1e293b", "#e2e8f0"),
        (bx(40.6), by(7.90),  "G2",   0,  16, "middle", "#1e293b", "#e2e8f0"),
        (bx(44.0), by(7.90),  "G3",   0,  16, "middle", "#1e293b", "#e2e8f0"),
        (bx(46.8), by(7.90),  "G4",   0,  16, "middle", "#1e293b", "#e2e8f0"),
        (bx(51.4), by(7.90),  "G5",   0,  16, "middle", "#1e293b", "#e2e8f0"),
        (bx(44.7), by(12.90), "M1",   0,  -9, "middle", "#701a75", "#f9a8d4"),
        (bx(57.2), by(13.60), "A0",  12,   3, "start", "#083344", "#22d3ee"),
        (bx(56.6), by(9.85),  "H1",  12,   3, "start", "#713f12", "#fde047"),
        (sw_d_x,   sw_d_y,    "S1", -12,  14, "end", "#1e3a8a", "#93c5fd"),
    ]
    for jx, jy, jlbl, dx, dy, anc, bg, fg in joints:
        out.append(solder_dot(jx, jy, jlbl, dx=dx, dy=dy, anchor=anc, bg=bg, fg=fg))

    return "\n".join(out)


def build_empty_lid_panel(ox=805, oy=318, s=11.6):
    """P1 100% EMPTY REMOVABLE LID lying FACE-DOWN (open cavity UP): x_print = 63.0 - x_cad, y = y_cad (+Y UP)."""

    def lx(x_cad):
        return ox + (ENC_L - x_cad) * s

    def ly(y_cad):
        return oy - y_cad * s

    def rect_cad(x0, x1, y0, y1, fill, stroke="#475569", sw=1.2, rx=2, dash="", op=1.0):
        sx0, sx1 = min(lx(x0), lx(x1)), max(lx(x0), lx(x1))
        sy0, sy1 = min(ly(y0), ly(y1)), max(ly(y0), ly(y1))
        da = f' stroke-dasharray="{dash}"' if dash else ""
        return (
            f'<rect x="{sx0:.1f}" y="{sy0:.1f}" width="{sx1-sx0:.1f}" height="{sy1-sy0:.1f}" '
            f'rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}" opacity="{op}"{da}/>'
        )

    out = [
        f'<text x="{ox + 31.5*s:.1f}" y="26" fill="#f8fafc" font-size="16" font-weight="800" text-anchor="middle">'
        f'P1 EMPTY LID — FACE-DOWN VIEW (ZERO ELECTRONICS, ZERO WIRES!)</text>',
        f'<text x="{ox + 31.5*s:.1f}" y="44" fill="#94a3b8" font-size="11.2" text-anchor="middle">'
        f'100% Pure Plastic · Snaps Onto Tested Base · Giant 564 mm² Paddle w/ Ø3.6 mm Solid SW1 Nub</text>',
        # Outer shell + tongue groove + open interior
        rect_cad(0, ENC_L, -20.50, 20.50, "#0d4a46", "#2dd4bf", 2.4, rx=26),
        rect_cad(1.68, 61.32, -14.60, 19.02, "#0f5b55", "#14b8a6", 1.0, rx=14, op=0.65),
        rect_cad(3.20, 59.80, -17.70, 17.50, "#0a1622", "#334155", 1.4, rx=10),
        # Giant 21.2 x 26.6 mm (564 mm^2) living-hinge paddle outline (on LEFT in face-down mirror!)
        rect_cad(38.00, 59.20, -10.60, 16.00, "rgba(34,197,94,0.09)", "#22c55e", 1.8, rx=14, dash="7,4"),
        f'<text x="{lx(48.60):.1f}" y="{ly(16.70):.1f}" fill="#86efac" font-size="8.6" font-weight="800" text-anchor="middle">'
        f'564 mm² PADDLE (21.2 × 26.6 mm · 0.3 mm off SW1 Y!)</text>',
        # 0.60 mm split living hinge indicator along X_cad=38.00
        rect_cad(38.00, 41.40, 11.60, 16.00, "rgba(56,189,248,0.22)", "#38bdf8", 1.0, rx=2),
        rect_cad(38.00, 41.40, -10.60, -6.20, "rgba(56,189,248,0.22)", "#38bdf8", 1.0, rx=2),
        # Solid Ø3.60 mm pusher nub directly over SW1 @ (51.20, +3.00)
        f'<circle cx="{lx(51.20):.1f}" cy="{ly(3.00):.1f}" r="{1.80*s:.1f}" fill="#22c55e" stroke="#bbf7d0" stroke-width="2.0"/>',
        f'<text x="{lx(51.20):.1f}" y="{ly(3.00)-26:.1f}" fill="#bbf7d0" font-size="9.5" font-weight="800" text-anchor="middle">Ø3.6 mm SOLID NUB</text>',
        f'<text x="{lx(51.20):.1f}" y="{ly(3.00)+34:.1f}" fill="#86efac" font-size="8.4" font-weight="700" text-anchor="middle">0.22 mm free travel → SW1</text>',
        # Two 0.40 mm translucent LED windows over CHG1 & D4 (Ø2.20 mm, 0.96 mm solid bridge to paddle slot!)
        f'<circle cx="{lx(40.08):.1f}" cy="{ly(-13.00):.1f}" r="{1.10*s:.1f}" fill="rgba(250,204,21,0.25)" stroke="#facc15" stroke-width="1.3"/>',
        f'<text x="{lx(40.08):.1f}" y="{ly(-15.50):.1f}" fill="#fde047" font-size="7.6" font-weight="700" text-anchor="middle">CHG1 LED</text>',
        f'<circle cx="{lx(28.40):.1f}" cy="{ly(-13.00):.1f}" r="{1.10*s:.1f}" fill="rgba(56,189,248,0.25)" stroke="#38bdf8" stroke-width="1.3"/>',
        f'<text x="{lx(28.40):.1f}" y="{ly(-15.50):.1f}" fill="#7dd3fc" font-size="7.6" font-weight="700" text-anchor="middle">D4 LED</text>',
        # 1-piece solid stadium -Y USB-C cutout
        rect_cad(28.71, 39.71, -20.50, -17.70, "#020617", "#f59e0b", 1.8, rx=8),
        f'<text x="{lx(34.21):.1f}" y="{ly(-19.10)+3.0:.1f}" fill="#fbbf24" font-size="8.6" font-weight="800" text-anchor="middle">1-PC USB-C</text>',
        # Big reassuring callout in completely empty fixed left half
        f'<rect x="{lx(32.0):.1f}" y="{ly(9.0):.1f}" width="{26.0*s:.1f}" height="{18.0*s:.1f}" rx="12" fill="#06201f" stroke="#14b8a6" stroke-width="1.4" stroke-dasharray="6,4"/>',
        f'<text x="{lx(19.0):.1f}" y="{ly(4.2):.1f}" fill="#5eead4" font-size="14" font-weight="800" text-anchor="middle">100% EMPTY LID</text>',
        f'<text x="{lx(19.0):.1f}" y="{ly(1.0):.1f}" fill="#cbd5e1" font-size="10.2" text-anchor="middle">• ZERO glued electronics</text>',
        f'<text x="{lx(19.0):.1f}" y="{ly(-1.6):.1f}" fill="#cbd5e1" font-size="10.2" text-anchor="middle">• ZERO seam/clamshell wires</text>',
        f'<text x="{lx(19.0):.1f}" y="{ly(-4.2):.1f}" fill="#cbd5e1" font-size="10.2" text-anchor="middle">• 1.80 mm clear over XIAO RF shield</text>',
        f'<text x="{lx(19.0):.1f}" y="{ly(-6.8):.1f}" fill="#cbd5e1" font-size="10.2" text-anchor="middle">• Pop off &amp; swap anytime (-X pry dimple)</text>',
    ]
    return "\n".join(out)


def build_populated_svg():
    w, h = 1565, 725
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">
  <defs>
    <radialGradient id="solderGrad" cx="35%" cy="35%" r="65%">
      <stop offset="0%" stop-color="#f8fafc"/>
      <stop offset="55%" stop-color="#cbd5e1"/>
      <stop offset="100%" stop-color="#64748b"/>
    </radialGradient>
    <linearGradient id="copperGrad" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#fed7aa"/>
      <stop offset="45%" stop-color="#d97706"/>
      <stop offset="100%" stop-color="#78350f"/>
    </linearGradient>
    <style>text {{ font-family: "Segoe UI", system-ui, -apple-system, sans-serif; }}</style>
  </defs>
  <rect width="{w}" height="{h}" fill="#020617"/>
  {build_base_panel()}
  {build_empty_lid_panel()}
  <!-- Bottom Solder Station Cheat Table -->
  <rect x="30" y="576" width="1505" height="134" rx="10" fill="#0f172a" stroke="#334155" stroke-width="1.4"/>
  <text x="50" y="598" fill="#38bdf8" font-size="12.5" font-weight="800">v7.0 OPEN-BENCH SOLDER STATION CHEAT SHEET (100% INSIDE P2 BASE · EVERY JOINT 1-ON-1 · ZERO FLOATING 3-WAY SPLICES)</text>
  <text x="50" y="619" fill="#fca5a5" font-size="11" font-weight="700">BAT+ Copper Bar (Y=+16.65):</text>
  <text x="230" y="619" fill="#e2e8f0" font-size="11">B1 = LiPo RED+  |  B2 = XIAO BAT+ (under-arch) + D1-K (silver band)  |  B3 = 1034 Motor M+ (Red)  |  B4 = R1 (220kΩ) left leg</text>
  <text x="50" y="639" fill="#cbd5e1" font-size="11" font-weight="700">GND Copper Bar (Y=+7.90):</text>
  <text x="230" y="639" fill="#e2e8f0" font-size="11">G1 = LiPo BLK- &amp; XIAO GND  |  G2 = XIAO BAT- (under-arch)  |  G3 = Q1-E (bot leg) &amp; MK1 GND  |  G4 = SW1 top-left leg  |  G5 = R2 left leg</text>
  <text x="50" y="659" fill="#f9a8d4" font-size="11" font-weight="700">Motor / Haptic Drive:</text>
  <text x="230" y="659" fill="#e2e8f0" font-size="11">M1 post = 1034 M- + D1-A (no band) + Q1-C (top leg)  |  Q1-B (mid leg) → R3 (330Ω) left leg  |  H1 = R3 right leg → XIAO D10 (yellow)</text>
  <text x="50" y="679" fill="#7dd3fc" font-size="11" font-weight="700">Sense / Button / Mic:</text>
  <text x="230" y="679" fill="#e2e8f0" font-size="11">A0 post = R1 right + R2 right → XIAO D0 (cyan)  |  S1 = SW1 bot-left → XIAO D1 (blue)  |  MK1 pads-UP: L/R→GND, VDD→D5, SD→D4, WS→D3, SCK→D2</text>
  <text x="50" y="698" fill="#86efac" font-size="10.8" font-weight="700">BENCH ORDER: Pre-solder 30 AWG BAT+/BAT- under XIAO → Seat all parts in P2 → Solder rails &amp; wires → Smoke test + USB-C + click + 150 ms buzz OPEN → Snap empty P1 Lid!</text>
</svg>'''
    return svg


def build_wiring_guide_html(pop_svg: str) -> str:
    # Compact Polarity SVG Cards (Q1 BOJACK 2N2222 E-B-C, D1 SMA, INMP441 Pads-Up, SW1 6mm stem)
    pol_svg = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 265" width="920" height="265">
  <rect width="920" height="265" rx="12" fill="#0b1220" stroke="#334155" stroke-width="1.4"/>
  <!-- Card A: Q1 BOJACK 2N2222 -->
  <rect x="14" y="14" width="286" height="237" rx="9" fill="#0f172a" stroke="#38bdf8" stroke-width="1.3"/>
  <text x="28" y="36" fill="#38bdf8" font-size="13" font-weight="800">A. Q1 — BOJACK 2N2222 (E-B-C)</text>
  <text x="28" y="53" fill="#94a3b8" font-size="11">FLAT FACE UP · Legs pointing RIGHT (+X)</text>
  <rect x="34" y="82" width="66" height="68" rx="6" fill="#020617" stroke="#38bdf8" stroke-width="1.8"/>
  <text x="67" y="112" fill="#f8fafc" font-size="12" font-weight="800" text-anchor="middle">2N2222</text>
  <text x="67" y="128" fill="#7dd3fc" font-size="10.5" font-weight="700" text-anchor="middle">FLAT UP</text>
  <path d="M 100 94 C 122 94, 130 94, 148 94" fill="none" stroke="#f472b6" stroke-width="4" stroke-linecap="round"/>
  <path d="M 100 116 C 122 116, 130 116, 148 116" fill="none" stroke="#facc15" stroke-width="4" stroke-linecap="round"/>
  <path d="M 100 138 C 122 138, 130 138, 148 138" fill="none" stroke="#cbd5e1" stroke-width="4" stroke-linecap="round"/>
  <text x="156" y="98" fill="#f9a8d4" font-size="11.5" font-weight="700">C (Top) → M1 post</text>
  <text x="156" y="120" fill="#fde047" font-size="11.5" font-weight="700">B (Mid) → R3 (330Ω)</text>
  <text x="156" y="142" fill="#e2e8f0" font-size="11.5" font-weight="700">E (Bot) → GND Bar</text>
  <rect x="26" y="168" width="262" height="68" rx="7" fill="#172033" stroke="#f59e0b" stroke-width="1"/>
  <text x="36" y="187" fill="#fbbf24" font-size="11" font-weight="800">BENCH-VERIFIED ON YOUR 200-PACK:</text>
  <text x="36" y="204" fill="#e2e8f0" font-size="10.5">Looking at flat face (legs down) = E-B-C.</text>
  <text x="36" y="220" fill="#94a3b8" font-size="10.5">DMM Diode: Red on B → ~0.71V to E &amp; C.</text>

  <!-- Card B: D1 SMA Diode + Resistors -->
  <rect x="314" y="14" width="292" height="237" rx="9" fill="#0f172a" stroke="#f472b6" stroke-width="1.3"/>
  <text x="328" y="36" fill="#f9a8d4" font-size="13" font-weight="800">B. D1 (SMA) &amp; 1/4W Resistors</text>
  <text x="328" y="53" fill="#94a3b8" font-size="11">Cathode stripe LEFT → BAT+ (Never backwards!)</text>
  <rect x="368" y="72" width="136" height="44" rx="5" fill="#1e293b" stroke="#94a3b8" stroke-width="1.5"/>
  <rect x="373" y="74" width="22" height="40" rx="2" fill="#e2e8f0"/>
  <text x="384" y="99" fill="#0f172a" font-size="12" font-weight="800" text-anchor="middle">K</text>
  <text x="450" y="99" fill="#f8fafc" font-size="12" font-weight="800" text-anchor="middle">ES1J / M7</text>
  <text x="360" y="98" fill="#fca5a5" font-size="11" font-weight="800" text-anchor="end">BAT+</text>
  <text x="512" y="98" fill="#f9a8d4" font-size="11" font-weight="800" text-anchor="start">M1 (A)</text>
  <text x="328" y="133" fill="#fbbf24" font-size="10.5" font-weight="700">DMM: ~0.55V when BLACK probe touches K (BAT+)</text>
  <!-- 4-band resistors -->
  <rect x="336" y="152" width="110" height="24" rx="10" fill="#1e40af" stroke="#60a5fa" stroke-width="1"/>
  <rect x="352" y="153" width="7" height="22" fill="#ef4444"/><rect x="374" y="153" width="7" height="22" fill="#ef4444"/>
  <rect x="396" y="153" width="7" height="22" fill="#facc15"/><rect x="424" y="153" width="6" height="22" fill="#eab308"/>
  <text x="456" y="168" fill="#e2e8f0" font-size="11" font-weight="700">R1/R2: 220 kΩ (Red-Red-Yel)</text>
  <rect x="336" y="190" width="110" height="24" rx="10" fill="#1e40af" stroke="#60a5fa" stroke-width="1"/>
  <rect x="352" y="191" width="7" height="22" fill="#f97316"/><rect x="374" y="191" width="7" height="22" fill="#f97316"/>
  <rect x="396" y="191" width="7" height="22" fill="#78350f"/><rect x="424" y="191" width="6" height="22" fill="#eab308"/>
  <text x="456" y="206" fill="#e2e8f0" font-size="11" font-weight="700">R3: 330 Ω (Org-Org-Brn)</text>
  <text x="328" y="236" fill="#94a3b8" font-size="10.5">Lay ALL resistors flat in P2 cradles — zero vertical legs.</text>

  <!-- Card C: INMP441 Pads-Up + SW1 6mm -->
  <rect x="620" y="14" width="286" height="237" rx="9" fill="#0f172a" stroke="#c084fc" stroke-width="1.3"/>
  <text x="634" y="36" fill="#c084fc" font-size="13" font-weight="800">C. MK1 (Pads-Up) &amp; SW1 (6 mm)</text>
  <text x="634" y="53" fill="#94a3b8" font-size="11">MK1 port DOWN into P2 seal ring; pads UP!</text>
  <circle cx="705" cy="116" r="46" fill="#3b0764" stroke="#c084fc" stroke-width="1.8"/>
  <circle cx="705" cy="116" r="11" fill="#475569" stroke="#94a3b8"/>
  <circle cx="672" cy="94" r="4.5" fill="#eab308"/><text x="664" y="98" fill="#e2e8f0" font-size="9.5" font-weight="700" text-anchor="end">GND</text>
  <circle cx="668" cy="116" r="4.5" fill="#eab308"/><text x="660" y="120" fill="#fca5a5" font-size="9.5" font-weight="700" text-anchor="end">VDD</text>
  <circle cx="672" cy="138" r="4.5" fill="#eab308"/><text x="664" y="142" fill="#86efac" font-size="9.5" font-weight="700" text-anchor="end">SD</text>
  <circle cx="738" cy="94" r="4.5" fill="#eab308"/><text x="746" y="98" fill="#cbd5e1" font-size="9.5" font-weight="700">L/R</text>
  <circle cx="742" cy="116" r="4.5" fill="#eab308"/><text x="750" y="120" fill="#fdba74" font-size="9.5" font-weight="700">WS</text>
  <circle cx="738" cy="138" r="4.5" fill="#eab308"/><text x="746" y="142" fill="#c4b5fd" font-size="9.5" font-weight="700">SCK</text>
  <path d="M 738 94 C 722 76, 688 76, 672 94" fill="none" stroke="#e2e8f0" stroke-width="2.2"/>
  <rect x="786" y="78" width="108" height="82" rx="7" fill="#172033" stroke="#22c55e" stroke-width="1.2"/>
  <text x="840" y="98" fill="#86efac" font-size="11" font-weight="800" text-anchor="middle">SW1 = 6 mm</text>
  <text x="840" y="115" fill="#e2e8f0" font-size="10.2" text-anchor="middle">Box 1 Kit</text>
  <text x="840" y="131" fill="#cbd5e1" font-size="10" text-anchor="middle">Stands UPRIGHT</text>
  <text x="840" y="147" fill="#94a3b8" font-size="9.8" text-anchor="middle">Clip 2 right legs</text>
  <text x="634" y="190" fill="#e2e8f0" font-size="10.8" font-weight="700">SW1 Pin Rule (6×6 Tactile):</text>
  <text x="634" y="207" fill="#94a3b8" font-size="10.2">Clip the 2 EAST legs flush. Bend the 2 WEST</text>
  <text x="634" y="223" fill="#94a3b8" font-size="10.2">legs flat LEFT (top→GND bar, bot→XIAO D1).</text>
  <text x="634" y="239" fill="#86efac" font-size="10.2">Confirm open→0Ω click across those 2 legs!</text>
</svg>'''

    return f'''<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>ArmoryClicker v7.0 — Open-Bench Build &amp; Wiring Guide</title>
  <script src="https://www.gstatic.com/antigravity/web/dev/tailwindcss.min.js"></script>
  <style>
    .svg-card {{ cursor: zoom-in; }}
    .svg-card svg {{ width: 100%; height: auto; display: block; }}
    @media print {{
      #lightbox, #reset-btn, .no-print {{ display: none !important; }}
      body {{ background: #fff !important; color: #000 !important; }}
    }}
  </style>
</head>
<body class="bg-[var(--background)] text-[var(--foreground)] antialiased">
  <main class="max-w-5xl mx-auto px-3 sm:px-5 py-5 space-y-5">
    <header class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-4 flex flex-wrap items-center justify-between gap-3">
      <div>
        <div class="text-xs font-semibold uppercase tracking-wider text-sky-400">ArmoryClicker Rev v7.0 · Bottom-Up Empty-Lid Flat-Bar</div>
        <h1 class="text-xl sm:text-2xl font-extrabold mt-0.5">Open-Bench Build &amp; Wiring Manual</h1>
        <p class="text-xs sm:text-sm text-[var(--muted-foreground)] mt-1">
          63.0 × 41.0 × 12.25 mm · 100% electronics stationary in P2 Base · <strong>ZERO wires in P1 Lid</strong> · Test everything open before snapping lid.
        </p>
      </div>
      <div class="flex items-center gap-2 no-print">
        <span id="prog-text" class="text-xs font-bold px-2.5 py-1 rounded-full bg-sky-500/15 text-sky-300 border border-sky-500/30">0 / 7</span>
        <button id="reset-btn" type="button" class="text-xs px-2.5 py-1 rounded-lg border border-[var(--border)] hover:opacity-80 cursor-pointer">Reset</button>
      </div>
      <div class="w-full h-2 rounded-full bg-[var(--border)] overflow-hidden no-print">
        <div id="prog-bar" class="h-full bg-emerald-500 transition-all" style="width:0%"></div>
      </div>
    </header>

    <!-- Primary Mandatory DRC 45 Populated Bench Card -->
    <section class="bg-[var(--card)] border border-[var(--border)] rounded-xl overflow-hidden">
      <div class="px-4 py-2.5 border-b border-[var(--border)] flex items-center justify-between gap-2">
        <h2 class="text-sm sm:text-base font-bold">1. Populated P2 Base &amp; Empty P1 Lid — Open-Bench Assembly Map</h2>
        <span class="text-xs text-emerald-400 font-semibold">Right-Handed · 1-on-1 Solder Map</span>
      </div>
      <div class="svg-card p-2 bg-[#020617]" data-title="ArmoryClicker v7.0 — Populated P2 Base &amp; Empty P1 Lid">
        {pop_svg}
      </div>
      <div class="px-4 py-1.5 bg-[var(--background)]/60 border-t border-[var(--border)] text-xs text-[var(--muted-foreground)] flex justify-between">
        <span>Tap diagram to zoom full-screen</span>
        <span>All 13 solder joints numbered (B1–B4, G1–G5, M1, A0, H1, S1)</span>
      </div>
    </section>

    <!-- Master Wire Color Legend & Power Budget -->
    <section class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-4 space-y-3">
      <h2 class="text-sm sm:text-base font-bold">2. Master Wire Color Legend &amp; Power Note</h2>
      <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2 text-xs">
        <div class="p-2.5 rounded-lg border border-[var(--border)] flex items-center gap-2.5">
          <span class="w-5 h-5 rounded bg-red-500 shrink-0 border border-white/20"></span>
          <div><div class="font-bold">RED / BLK (30 AWG FEP)</div><div class="text-[var(--muted-foreground)]">Power: BAT+ (3.7–4.2 V) &amp; GND</div></div>
        </div>
        <div class="p-2.5 rounded-lg border border-[var(--border)] flex items-center gap-2.5">
          <span class="w-5 h-5 rounded bg-amber-600 shrink-0 border border-white/20"></span>
          <div><div class="font-bold">BARE COPPER (24 AWG)</div><div class="text-[var(--muted-foreground)]">2 straight snapped bus bars (BAT+, GND)</div></div>
        </div>
        <div class="p-2.5 rounded-lg border border-[var(--border)] flex items-center gap-2.5">
          <span class="w-5 h-5 rounded bg-teal-500 shrink-0 border border-white/20"></span>
          <div><div class="font-bold">LOCAL SIGNAL (30 AWG FEP)</div><div class="text-[var(--muted-foreground)]">D0 cyan · D1 blue · D10 yellow</div></div>
        </div>
        <div class="p-2.5 rounded-lg border border-[var(--border)] flex items-center gap-2.5">
          <span class="w-5 h-5 rounded bg-purple-500 shrink-0 border border-white/20"></span>
          <div><div class="font-bold">28 AWG ENAMEL (I2S MIC)</div><div class="text-[var(--muted-foreground)]">D2 SCK · D3 WS · D4 SD · D5 VDD</div></div>
        </div>
      </div>
      <p class="text-xs text-[var(--muted-foreground)]">
        <strong>Power Budget:</strong> The <code>1034</code> coin motor (~75 mA @ 3.7 V, <code>&gt;= 150 ms</code> bursts) draws directly off the <code>LP502030</code> <code>BAT+</code> bus via <code>Q1</code> (never off XIAO <code>3V3</code>). <code>INMP441</code> (~1.4 mA) is power-gated by <code>D5/GPIO23</code> so deep-sleep drain stays <code>~24 µA</code> (<code>&lt;0.3%/day</code>).
      </p>
    </section>

    <!-- Polarity & Orientation SVG Cards -->
    <section class="bg-[var(--card)] border border-[var(--border)] rounded-xl overflow-hidden">
      <div class="px-4 py-2.5 border-b border-[var(--border)]">
        <h2 class="text-sm sm:text-base font-bold">3. Don't Wire It Backwards! — Polarity &amp; Orientation Cards</h2>
      </div>
      <div class="svg-card p-2 bg-[#0b1220]" data-title="Polarity &amp; Orientation Cards (Q1, D1, R1–R3, MK1, SW1)">
        {pol_svg}
      </div>
      <div class="px-4 py-1.5 bg-[var(--background)]/60 border-t border-[var(--border)] text-xs text-[var(--muted-foreground)] flex justify-between">
        <span>Tap card to zoom full-screen</span>
        <span>SW1 uses the 6 mm stem from Box 1 kit (NOT 5 mm!)</span>
      </div>
    </section>

    <!-- Interactive Open-Bench Checklist -->
    <section class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-4 space-y-3">
      <h2 class="text-sm sm:text-base font-bold">4. Step-by-Step Open-Bench Build Checklist (Zero Lid Folding!)</h2>
      <div class="space-y-2 text-xs sm:text-sm">
        <label class="flex items-start gap-2.5 p-2.5 rounded-lg border border-[var(--border)] cursor-pointer">
          <input type="checkbox" data-step="v7-1" class="mt-0.5 accent-emerald-500" />
          <span><strong>Phase 1 — Bench Prep (Off Print):</strong> Pre-solder two flat <code>30 AWG</code> FEP leads (<code>30 mm</code> RED to <code>BAT+</code>, <code>28 mm</code> BLK to <code>BAT-</code>) onto the <em>underside</em> of the XIAO C6 and flatten them flush north toward the antenna end. Pre-tin the 6 <code>INMP441</code> pads and bridge <code>L/R → GND</code> on the bench. Clip the 2 right legs off a <strong><code>6 mm</code> stem</strong> <code>6×6</code> switch (Box 1 kit) and bend its 2 left legs straight out flat.</span>
        </label>
        <label class="flex items-start gap-2.5 p-2.5 rounded-lg border border-[var(--border)] cursor-pointer">
          <input type="checkbox" data-step="v7-2" class="mt-0.5 accent-emerald-500" />
          <span><strong>Phase 2 — Snap Straight Copper Bus Bars into P2:</strong> Cut two <code>21 mm</code> lengths of bare solid <code>24 AWG</code> copper (Jameco spool) and press them straight into the <code>BAT+</code> (<code>Y=+16.65</code>) and <code>GND</code> (<code>Y=+7.90</code>) snap-saddles. Drop two short <code>3 mm</code> solder-post stubs into the <code>M1</code> and <code>A0</code> posts.</span>
        </label>
        <label class="flex items-start gap-2.5 p-2.5 rounded-lg border border-[var(--border)] cursor-pointer">
          <input type="checkbox" data-step="v7-3" class="mt-0.5 accent-emerald-500" />
          <span><strong>Phase 3 — Seat Hardware Flat in P2 Base:</strong> Feed XIAO's pre-soldered <code>BAT+/BAT-</code> wires north under the monolithic <code>+Y</code> backstop arch and tack XIAO onto its 4 corner piers. Press <code>1034</code> motor into its center floor pocket (leads right), press <code>INMP441</code> <strong>pads-UP</strong> onto its south-right sealing ring (<code>GND</code> top-left), press <code>SW1</code> upright into its cradle (2 active legs left), and drop <code>Q1</code> (flat UP, legs right), <code>D1</code> (silver band left), and <code>R1/R2/R3</code> flat into their cradles.</span>
        </label>
        <label class="flex items-start gap-2.5 p-2.5 rounded-lg border border-[var(--border)] cursor-pointer">
          <input type="checkbox" data-step="v7-4" class="mt-0.5 accent-emerald-500" />
          <span><strong>Phase 4 — Solder Discrete Bay (All 1-on-1):</strong> Bend legs flat onto their adjacent rails: <code>D1-K → B2</code>, <code>R1-L → B4</code>, <code>Q1-E → G3</code>, <code>R2-L → G5</code>, <code>R1-R + R2-R → A0</code>, <code>Q1-C + D1-A + Motor- → M1</code>, <code>Motor+ → B3</code>, <code>Q1-B → R3-L</code>.</span>
        </label>
        <label class="flex items-start gap-2.5 p-2.5 rounded-lg border border-[var(--border)] cursor-pointer">
          <input type="checkbox" data-step="v7-5" class="mt-0.5 accent-emerald-500" />
          <span><strong>Phase 5 — Short Signal &amp; Mic Wires:</strong> Solder <code>SW1</code> top leg → <code>G4</code> and bottom leg (<code>S1</code>) → <code>XIAO D1</code>. Run <code>A0 → XIAO D0</code>, <code>H1 (R3-R) → XIAO D10</code>, and <code>XIAO GND → G1</code>. Run four short <code>28 AWG</code> enamel leads straight left from <code>MK1</code> to XIAO (<code>VDD→D5</code>, <code>SD→D4</code>, <code>WS→D3</code>, <code>SCK→D2</code>) plus <code>MK1 GND → G3</code>.</span>
        </label>
        <label class="flex items-start gap-2.5 p-2.5 rounded-lg border border-[var(--border)] cursor-pointer">
          <input type="checkbox" data-step="v7-6" class="mt-0.5 accent-emerald-500" />
          <span><strong>Phase 6 — Mandatory 3-Point Smoke Test (Before LiPo &amp; USB):</strong> (1) DMM Ohms <code>BAT+</code> to <code>GND</code> &gt; <code>100 kΩ</code> (never short!). (2) DMM Diode mode: Black on <code>B2 (BAT+)</code>, Red on <code>M1</code> reads <code>~0.55 V</code> (reverse = OL). (3) DMM Continuity across <code>XIAO D1</code> and <code>GND</code> = OL at rest, <code>&lt; 2 Ω</code> when clicking <code>SW1</code>. Then drop in <code>LP502030</code> and solder <code>LiPo+ → B1</code>, <code>LiPo- → G1</code>.</span>
        </label>
        <label class="flex items-start gap-2.5 p-2.5 rounded-lg border border-[var(--border)] cursor-pointer">
          <input type="checkbox" data-step="v7-7" class="mt-0.5 accent-emerald-500" />
          <span><strong>Phase 7 — Live Open-Bench Functional Test &amp; Snap Empty Lid:</strong> With P1 Lid STILL OFF, plug in USB-C (confirm XIAO doesn't budge against the solid Base backstop!), verify Wi-Fi / voice clip / <code>150 ms</code> haptic buzz on the web test page, then snap the 100% empty <code>P1</code> Lid straight down until the side beads click. Verify crisp paddle click with zero XIAO contact!</span>
        </label>
      </div>
    </section>
  </main>

  <!-- Vector Tap-to-Zoom Lightbox -->
  <div id="lightbox" class="hidden fixed inset-0 z-50 bg-black/90 flex flex-col p-3">
    <div class="flex items-center justify-between text-white text-xs pb-2">
      <span id="lb-title" class="font-bold"></span>
      <button id="lb-close" type="button" class="px-3 py-1 rounded bg-slate-800 border border-slate-600 cursor-pointer">Close (Esc)</button>
    </div>
    <div id="lb-body" class="flex-1 overflow-auto flex items-center justify-center bg-[#020617] rounded-lg p-2"></div>
  </div>

  <script>
    const KEY = "armoryclicker.v7.guide.v1";
    const cbs = Array.from(document.querySelectorAll('input[type="checkbox"][data-step]'));
    const progText = document.getElementById("prog-text");
    const progBar = document.getElementById("prog-bar");
    function loadState() {{
      try {{ return JSON.parse(localStorage.getItem(KEY) || "{{}}"); }} catch {{ return {{}}; }}
    }}
    function updateProg() {{
      const done = cbs.filter(c => c.checked).length;
      progText.textContent = done + " / " + cbs.length;
      progBar.style.width = Math.round((done / Math.max(1, cbs.length)) * 100) + "%";
    }}
    const saved = loadState();
    cbs.forEach(cb => {{
      cb.checked = !!saved[cb.dataset.step];
      cb.addEventListener("change", () => {{
        const st = loadState();
        st[cb.dataset.step] = cb.checked;
        localStorage.setItem(KEY, JSON.stringify(st));
        updateProg();
      }});
    }});
    updateProg();
    document.getElementById("reset-btn").addEventListener("click", () => {{
      localStorage.removeItem(KEY);
      cbs.forEach(cb => cb.checked = false);
      updateProg();
    }});
    const lb = document.getElementById("lightbox");
    const lbBody = document.getElementById("lb-body");
    const lbTitle = document.getElementById("lb-title");
    function closeLb() {{ lb.classList.add("hidden"); lbBody.innerHTML = ""; }}
    document.querySelectorAll(".svg-card").forEach(card => {{
      card.addEventListener("click", () => {{
        const svg = card.querySelector("svg");
        if (!svg) return;
        lbTitle.textContent = card.dataset.title || "Diagram";
        lbBody.innerHTML = svg.outerHTML;
        const cloned = lbBody.querySelector("svg");
        if (cloned) {{ cloned.style.width = "100%"; cloned.style.maxHeight = "88vh"; cloned.style.height = "auto"; }}
        lb.classList.remove("hidden");
      }});
    }});
    document.getElementById("lb-close").addEventListener("click", closeLb);
    lb.addEventListener("click", e => {{ if (e.target === lb) closeLb(); }});
    document.addEventListener("keydown", e => {{ if (e.key === "Escape") closeLb(); }});
  </script>
</body>
</html>'''


def main():
    os.makedirs(ARTIFACT_DIR, exist_ok=True)
    pop_svg = build_populated_svg()
    svg_path = os.path.join(ARTIFACT_DIR, "v70_populated_bench.svg")
    png_path = os.path.join(ARTIFACT_DIR, "v70_populated_bench.png")
    guide_path = os.path.join(ARTIFACT_DIR, "armoryclicker_v7_wiring_guide.html")

    with open(svg_path, "w", encoding="utf-8") as f:
        f.write(pop_svg)
    with open(guide_path, "w", encoding="utf-8") as f:
        f.write(build_wiring_guide_html(pop_svg))

    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 1565, "height": 725}, device_scale_factor=2)
        pg.set_content(f'<html><body style="margin:0;background:#020617">{pop_svg}</body></html>')
        pg.screenshot(path=png_path, full_page=True)
        b.close()

    print(f"Wrote v7.0 Populated Bench SVG/PNG:\n  {svg_path}\n  {png_path}\n  {guide_path}")


if __name__ == "__main__":
    main()
