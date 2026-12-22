"""
render_vx_guide.py
Generates realistic hardware assembly diagrams, PCB raster PNGs, and DRC 45 interactive
build & JLCPCB ordering guide for ArmoryClicker vX-C6 Rev 3 (vXr Right-Chest & vXl Left-Chest).

Outputs:
  1. <artifact_dir>/vxr_pcb_top.png, vxr_pcb_bot.png, vxl_pcb_top.png, vxl_pcb_bot.png
  2. <artifact_dir>/vx_populated_bench.svg & .png    (vXr & vXl populated PCB-in-Base side-by-side)
  3. <artifact_dir>/armoryclicker_vx_wiring_guide.html (DRC 45 standalone dual-handed build guide)
"""

import os
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
ARTIFACT_DIR = r"C:\Users\davef\.gemini\antigravity\brain\2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb"
ENC_L = 50.00
ENC_W = 41.00


def solder_fillet(x, y, rx=4.8, ry=3.6, label="", dx=0, dy=-10, anchor="middle", bg="#0f172a", fg="#fde68a"):
    out = [
        f'<ellipse cx="{x:.1f}" cy="{y:.1f}" rx="{rx+1.1:.1f}" ry="{ry+1.0:.1f}" fill="#334155" opacity="0.88"/>',
        f'<ellipse cx="{x:.1f}" cy="{y:.1f}" rx="{rx:.1f}" ry="{ry:.1f}" fill="url(#solderGrad)"/>',
        f'<ellipse cx="{x-rx*0.28:.1f}" cy="{y-ry*0.28:.1f}" rx="{rx*0.36:.1f}" ry="{ry*0.28:.1f}" fill="#ffffff" opacity="0.88"/>',
    ]
    if label:
        bw = max(18, len(label) * 5.6 + 7)
        bx = x + dx - (bw / 2 if anchor == "middle" else (bw if anchor == "end" else 0))
        by = y + dy - 9
        out.append(
            f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="12.2" rx="3" '
            f'fill="{bg}" stroke="{fg}" stroke-width="0.9" opacity="0.96"/>'
        )
        out.append(
            f'<text x="{bx+bw/2:.1f}" y="{by+9.0:.1f}" fill="{fg}" font-size="7.6" '
            f'font-weight="700" text-anchor="middle">{label}</text>'
        )
    return "\n".join(out)


def bare_steel_leg(d, width=2.8):
    return (
        f'<path d="{d}" fill="none" stroke="#1e293b" stroke-width="{width+1.8:.1f}" stroke-linecap="round" stroke-linejoin="round" opacity="0.85"/>'
        f'<path data-metal-lead="1" d="{d}" fill="none" stroke="#94a3b8" stroke-width="{width:.1f}" stroke-linecap="round" stroke-linejoin="round"/>'
        f'<path d="{d}" fill="none" stroke="#f8fafc" stroke-width="{max(0.8, width*0.35):.1f}" stroke-linecap="round" stroke-linejoin="round" opacity="0.85"/>'
    )


def insulated_wire(d, jacket_color, tip_d=None, width=2.8, opacity=1.0):
    out = [
        f'<path d="{d}" fill="none" stroke="#020617" stroke-width="{width+1.8:.1f}" stroke-linecap="round" stroke-linejoin="round" opacity="{0.82*opacity:.2f}"/>',
        f'<path d="{d}" fill="none" stroke="{jacket_color}" stroke-width="{width:.1f}" stroke-linecap="round" stroke-linejoin="round" opacity="{opacity:.2f}"/>',
        f'<path d="{d}" fill="none" stroke="#ffffff" stroke-width="{max(0.5, width*0.20):.1f}" stroke-linecap="round" stroke-linejoin="round" opacity="{0.26*opacity:.2f}"/>',
    ]
    if tip_d:
        out.append(bare_steel_leg(tip_d, width=max(1.8, width * 0.68)))
    return "\n".join(out)


def common_defs():
    return '''  <defs>
    <radialGradient id="solderGrad" cx="35%" cy="30%" r="68%">
      <stop offset="0%" stop-color="#ffffff"/>
      <stop offset="45%" stop-color="#cbd5e1"/>
      <stop offset="85%" stop-color="#94a3b8"/>
      <stop offset="100%" stop-color="#475569"/>
    </radialGradient>
    <style>text { font-family: "Segoe UI", system-ui, -apple-system, sans-serif; }</style>
  </defs>'''


def build_vx_panel(side: str, ox: float, oy=314, s=11.0):
    is_left = (side == "l")

    def mx(xr):
        return (ENC_L - xr) if is_left else xr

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

    def rect_m(x0, x1, y0, y1, fill, stroke="#475569", sw=1.2, rx=2, dash="", op=1.0):
        return rect_cad(mx(x0), mx(x1), y0, y1, fill, stroke, sw, rx, dash, op)

    title = (
        "vXl Rev 3 — LEFT CHEST JLCPCB CARRIER (-X TOP MIC → POLAR H10)"
        if is_left
        else "vXr Rev 3 — RIGHT CHEST JLCPCB CARRIER (+X TOP MIC → POLAR H10)"
    )
    sub = (
        "50×41×12.5 mm (64.2 mm Wings) · USB-C DOWN (-Y) · Only 4 Hand-Soldered Wires!"
        if is_left
        else "50×41×12.5 mm (64.2 mm Wings) · USB-C DOWN (-Y) · Only 4 Hand-Soldered Wires!"
    )

    u1_cx = mx(35.70)
    mot_cx = mx(31.30)
    mk1_cx = mx(43.40)
    sw_cx = mx(41.40)

    out = [
        f'<text x="{ox + 25.0*s:.1f}" y="26" fill="#f8fafc" font-size="14.2" font-weight="800" text-anchor="middle">{title}</text>',
        f'<text x="{ox + 25.0*s:.1f}" y="44" fill="#94a3b8" font-size="10.4" text-anchor="middle">{sub}</text>',
        # Straight belly-to-foot Polar strap wings (64.20 mm wing-to-wing, 5.41 mm diagonal clip throat)
        rect_cad(-7.10, 0.80, -20.50, 20.50, "#0b2431", "#38bdf8", 1.8, rx=20),
        rect_cad(-4.30, 0.00, -16.30, 16.30, "#020617", "#38bdf8", 1.2, rx=4, dash="4,3"),
        rect_cad(ENC_L - 0.80, ENC_L + 7.10, -20.50, 20.50, "#0b2431", "#38bdf8", 1.8, rx=20),
        rect_cad(ENC_L, ENC_L + 4.30, -16.30, 16.30, "#020617", "#38bdf8", 1.2, rx=4, dash="4,3"),
        rect_cad(0, ENC_L, -20.50, 20.50, "#0f2e3d", "#38bdf8", 2.3, rx=24),
        rect_cad(1.90, 48.10, -14.50, 18.80, "#133a4c", "#0284c7", 1.0, rx=13, op=0.65),
        rect_cad(3.20, 46.80, -18.60, 17.50, "#0a1622", "#334155", 1.4, rx=10),
        # Top-Inner Open-Top Lid Mic U-Trench indicator @ Y=+13.50 (+X on vXr, -X on vXl)
        rect_m(42.10, 50.00, 12.30, 14.70, "rgba(167,139,250,0.22)", "#a78bfa", 1.3, rx=2, dash="4,3"),
        f'<text x="{bx(mx(48.35)):.1f}" y="{by(13.50):.1f}" fill="#c4b5fd" font-size="6.8" font-weight="800" text-anchor="middle" '
        f'transform="rotate({-90 if is_left else 90} {bx(mx(48.35)):.1f} {by(13.50):.1f})">{"-X MIC" if is_left else "+X MIC"}</text>',
        # Polar H10 side indicator
        f'<text x="{bx(-2.15 if is_left else ENC_L + 2.15):.1f}" y="{by(0.0):.1f}" fill="#c4b5fd" font-size="7.2" font-weight="900" text-anchor="middle" '
        f'transform="rotate({-90 if is_left else 90} {bx(-2.15 if is_left else ENC_L + 2.15):.1f} {by(0.0):.1f})">◀ TOWARD POLAR H10 ▶</text>',
        # USB-C DOWN (-Y)
        rect_cad(u1_cx - 5.50, u1_cx + 5.50, -20.50, -18.60, "#020617", "#f59e0b", 1.8, rx=7),
        f'<text x="{bx(u1_cx):.1f}" y="{by(-19.55)+3.0:.1f}" fill="#fbbf24" font-size="7.8" font-weight="800" text-anchor="middle">USB-C DOWN (-Y)</text>',
        # LiPo divider
        rect_m(23.55, 24.75, -18.60, 13.40, "#115e59", "#5eead4", 1.1, rx=1),
        # FR-4 Carrier PCB (green solder mask! Main 21.55x35.60 + top ear 5.45x3.50)
        rect_m(24.95, 46.50, -18.30, 17.30, "#064e3b", "#10b981", 1.8, rx=8),
        rect_m(19.50, 26.20, 13.80, 17.30, "#064e3b", "#10b981", 1.6, rx=6),
    ]

    # LiPo
    out.append(rect_m(3.45, 23.45, -17.10, 13.65, "#475569", "#94a3b8", 1.5, rx=8))
    out.append(rect_m(4.00, 22.90, -16.50, 12.60, "#64748b", "#cbd5e1", 0.8, rx=6))
    out.append(rect_m(4.10, 22.80, 12.10, 13.55, "#b45309", "#fbbf24", 1.0, rx=2))
    lx_mid = mx(13.45)
    out.append(f'<text x="{bx(lx_mid):.1f}" y="{by(-1.0):.1f}" fill="#f8fafc" font-size="11.2" font-weight="800" text-anchor="middle">LP502030</text>')
    out.append(f'<text x="{bx(lx_mid):.1f}" y="{by(-3.2):.1f}" fill="#e2e8f0" font-size="8.4" text-anchor="middle">250 mAh LiPo</text>')
    out.append(f'<text x="{bx(lx_mid):.1f}" y="{by(12.82)+2.5:.1f}" fill="#fef3c7" font-size="6.8" font-weight="800" text-anchor="middle">KAPTON PCM</text>')

    # 1034 Coin Haptic Motor in PCB cutout
    hx, hy = bx(mot_cx), by(11.00)
    out.append(f'<circle cx="{hx:.1f}" cy="{hy:.1f}" r="{5.35*s:.1f}" fill="#020617" stroke="#34d399" stroke-width="1.4"/>')
    out.append(f'<circle cx="{hx:.1f}" cy="{hy:.1f}" r="{5.00*s:.1f}" fill="#cbd5e1" stroke="#64748b" stroke-width="1.5"/>')
    out.append(f'<text x="{hx:.1f}" y="{hy-2:.1f}" fill="#0f172a" font-size="9.0" font-weight="800" text-anchor="middle">1034 ERM</text>')
    out.append(f'<text x="{hx:.1f}" y="{hy+9:.1f}" fill="#1e293b" font-size="6.8" font-weight="700" text-anchor="middle">0.60mm FLOOR</text>')

    # XIAO ESP32-C6 soldered flat onto PCB castellated pads (NON-MIRRORED on BOTH sides!)
    out.append(rect_cad(u1_cx - 8.89, u1_cx + 8.89, -18.43, 2.53, "#0f2e24", "#34d399", 1.7, rx=6))
    out.append(rect_cad(u1_cx - 4.47, u1_cx + 4.47, -18.60, -11.50, "#94a3b8", "#e2e8f0", 1.1, rx=4))
    out.append(f'<text x="{bx(u1_cx):.1f}" y="{by(-15.05)+3:.1f}" fill="#0f172a" font-size="7.4" font-weight="800" text-anchor="middle">USB-C</text>')
    out.append(rect_cad(u1_cx - 5.00, u1_cx + 5.00, -10.20, -1.20, "#64748b", "#cbd5e1", 1.1, rx=3))
    out.append(f'<text x="{bx(u1_cx):.1f}" y="{by(-5.10):.1f}" fill="#f8fafc" font-size="8.0" font-weight="800" text-anchor="middle">XIAO ESP32-C6</text>')
    out.append(f'<text x="{bx(u1_cx):.1f}" y="{by(-7.10):.1f}" fill="#a7f3d0" font-size="6.6" font-weight="700" text-anchor="middle">CASTELLATED + 2 PTH</text>')
    # Castellated edge solder fillets along XIAO
    for yp in (-15.55, -13.01, -10.47, -7.93, -5.39, -2.85, -0.31):
        out.append(f'<rect x="{bx(u1_cx + 7.20):.1f}" y="{by(yp)-5.5:.1f}" width="18" height="11" rx="2" fill="#eab308" stroke="#713f12" stroke-width="0.8"/>')
        out.append(f'<rect x="{bx(u1_cx - 8.80):.1f}" y="{by(yp)-5.5:.1f}" width="18" height="11" rx="2" fill="#eab308" stroke="#713f12" stroke-width="0.8"/>')
    # Underside BAT+/BAT- PTH indicator ovals
    out.append(rect_cad(u1_cx + 1.05, u1_cx + 2.50, -3.40, -1.40, "rgba(239,68,68,0.28)", "#fca5a5", 1.0, rx=4, dash="2,2"))
    out.append(rect_cad(u1_cx - 1.50, u1_cx - 0.05, -3.40, -1.40, "rgba(203,213,225,0.28)", "#e2e8f0", 1.0, rx=4, dash="2,2"))

    # JLCPCB Pre-Assembled SMT Parts (Zero hand soldering!)
    out.append(rect_m(41.90, 44.90, 11.50, 15.50, "#3b0764", "#c084fc", 1.5, rx=2))
    out.append(f'<circle cx="{bx(mk1_cx):.1f}" cy="{by(13.20):.1f}" r="4.2" fill="#020617" stroke="#e9d5ff" stroke-width="1.2"/>')
    out.append(f'<text x="{bx(mk1_cx):.1f}" y="{by(14.55):.1f}" fill="#e9d5ff" font-size="6.4" font-weight="800" text-anchor="middle">MK1</text>')
    out.append(rect_m(38.85, 43.95, 3.75, 8.85, "#1f2937", "#38bdf8", 1.5, rx=3))
    out.append(f'<circle cx="{bx(sw_cx):.1f}" cy="{by(6.30):.1f}" r="12" fill="#0f172a" stroke="#38bdf8" stroke-width="1.5"/>')
    out.append(f'<text x="{bx(sw_cx):.1f}" y="{by(6.30)+2.6:.1f}" fill="#f8fafc" font-size="7.4" font-weight="800" text-anchor="middle">SW1</text>')
    out.append(rect_m(29.00, 33.40, 3.15, 5.15, "#1e293b", "#f472b6", 1.2, rx=2))
    out.append(f'<text x="{bx(mx(31.20)):.1f}" y="{by(4.15)+2.5:.1f}" fill="#f9a8d4" font-size="6.6" font-weight="800" text-anchor="middle">D1</text>')
    out.append(rect_m(38.00, 40.40, 9.20, 11.40, "#1e293b", "#fde047", 1.1, rx=2))
    out.append(f'<text x="{bx(mx(39.20)):.1f}" y="{by(10.30)+2.4:.1f}" fill="#fde047" font-size="6.4" font-weight="800" text-anchor="middle">Q1</text>')
    for rx_c, ry_c, rlbl in ((40.20, 16.10, "R1"), (43.20, 16.10, "R2"), (42.80, 9.70 if not is_left else 9.35, "R3"), (42.80, 10.95 if not is_left else 10.55, "R4"), (39.20, 13.40, "C1")):
        out.append(rect_m(rx_c - 0.85, rx_c + 0.85, ry_c - 0.45, ry_c + 0.45, "#0f172a", "#94a3b8", 0.9, rx=1))

    # ONLY 4 HAND-SOLDERED WIRES ON THE ENTIRE POD! (w/ bare tinned tips + real wetted silver solder fillets!)
    jbp_x, jbp_y = bx(mx(21.10)), by(15.60)
    jbn_x, jbn_y = bx(mx(23.70)), by(15.60)
    jmp_x, jmp_y = bx(mx(26.80)), by(4.15)
    jmn_x, jmn_y = bx(mx(35.40)), by(4.15)

    out.append(insulated_wire(
        f"M {bx(mx(17.50)):.1f} {by(13.55):.1f} C {bx(mx(18.50)):.1f} {by(15.40):.1f}, {bx(mx(19.80)):.1f} {by(15.60):.1f}, {jbp_x:.1f} {jbp_y:.1f}",
        "#ef4444", tip_d=f"M {jbp_x - (4 if not is_left else -4):.1f} {jbp_y:.1f} L {jbp_x:.1f} {jbp_y:.1f}", width=3.0
    ))
    out.append(insulated_wire(
        f"M {bx(mx(20.50)):.1f} {by(13.55):.1f} C {bx(mx(21.50)):.1f} {by(14.50):.1f}, {bx(mx(22.80)):.1f} {by(14.80):.1f}, {jbn_x:.1f} {jbn_y:.1f}",
        "#94a3b8", tip_d=f"M {jbn_x:.1f} {jbn_y+4:.1f} L {jbn_x:.1f} {jbn_y:.1f}", width=3.0
    ))
    out.append(insulated_wire(
        f"M {bx(mx(28.00)):.1f} {by(7.00):.1f} C {bx(mx(27.20)):.1f} {by(5.80):.1f}, {bx(mx(26.80)):.1f} {by(5.20):.1f}, {jmp_x:.1f} {jmp_y:.1f}",
        "#ef4444", tip_d=f"M {jmp_x:.1f} {jmp_y-4:.1f} L {jmp_x:.1f} {jmp_y:.1f}", width=2.8
    ))
    out.append(insulated_wire(
        f"M {bx(mx(34.20)):.1f} {by(7.00):.1f} C {bx(mx(35.00)):.1f} {by(5.80):.1f}, {bx(mx(35.40)):.1f} {by(5.20):.1f}, {jmn_x:.1f} {jmn_y:.1f}",
        "#ec4899", tip_d=f"M {jmn_x:.1f} {jmn_y-4:.1f} L {jmn_x:.1f} {jmn_y:.1f}", width=2.8
    ))

    # Wetted solder fillets at the 4 hand-soldered PTH wire pads + XIAO BAT+/BAT- PTH fills
    out.append(solder_fillet(jbp_x, jbp_y, rx=5.2, ry=4.4, label="1: B+ (SQ)", dx=-12 if not is_left else 12, dy=-12, anchor="end" if not is_left else "start", bg="#7f1d1d", fg="#fca5a5"))
    out.append(solder_fillet(jbn_x, jbn_y, rx=5.2, ry=4.4, label="2: B- (CIR)", dx=12 if not is_left else -12, dy=-12, anchor="start" if not is_left else "end", bg="#1e293b", fg="#e2e8f0"))
    out.append(solder_fillet(jmp_x, jmp_y, rx=5.0, ry=4.2, label="3: M+", dx=-10 if not is_left else 10, dy=-12, anchor="end" if not is_left else "start", bg="#7f1d1d", fg="#fca5a5"))
    out.append(solder_fillet(jmn_x, jmn_y, rx=5.0, ry=4.2, label="4: M-", dx=10 if not is_left else -10, dy=-12, anchor="start" if not is_left else "end", bg="#701a75", fg="#f9a8d4"))
    out.append(solder_fillet(bx(u1_cx + 1.78), by(-2.40), rx=4.2, ry=3.6, label="PTH B+", dx=8, dy=15, anchor="start", bg="#7f1d1d", fg="#fca5a5"))
    out.append(solder_fillet(bx(u1_cx - 0.76), by(-2.40), rx=4.2, ry=3.6, label="PTH B-", dx=-8, dy=15, anchor="end", bg="#1e293b", fg="#e2e8f0"))

    return "\n".join(out)


def build_populated_svg():
    w, h = 1480, 720
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">
{common_defs()}
  <rect width="{w}" height="{h}" fill="#020617"/>
  {build_vx_panel("r", ox=104, oy=314, s=11.0)}
  {build_vx_panel("l", ox=826, oy=314, s=11.0)}
  <rect x="28" y="568" width="1424" height="138" rx="10" fill="#0f172a" stroke="#334155" stroke-width="1.4"/>
  <text x="48" y="591" fill="#10b981" font-size="12.5" font-weight="800">ARMORYCLICKER vX-C6 REV 3 (vXr &amp; vXl) — 10-MINUTE BENCH BUILD (ONLY 4 WIRES + XIAO!)</text>
  <text x="48" y="612" fill="#c4b5fd" font-size="11" font-weight="700">13 mm Narrower Than v8:</text>
  <text x="235" y="612" fill="#e2e8f0" font-size="11">50.0 × 41.0 × 12.50 mm box (64.2 mm wing-to-wing) · USB-C straight DOWN (-Y) · Top-inner open-top Lid mic U-trench facing Polar H10 (+X on vXr, -X on vXl)!</text>
  <text x="48" y="632" fill="#fca5a5" font-size="11" font-weight="700">Only 4 Hand Wires:</text>
  <text x="235" y="632" fill="#e2e8f0" font-size="11">1) LiPo+ → Square J_BAT_P · 2) LiPo- → Round J_BAT_N · 3) 1034 M+ → Square J_MOT_P · 4) 1034 M- → Round J_MOT_N. Zero discretes, zero mic wires, zero lid wires!</text>
  <text x="48" y="652" fill="#fde047" font-size="11" font-weight="700">XIAO Soldering:</text>
  <text x="235" y="652" fill="#e2e8f0" font-size="11">Solder XIAO ESP32-C6 flat onto F.Cu castellated pads (USB-C DOWN on BOTH vXr &amp; vXl), then flow solder from the PCB bottom into the 2 oval Ø1.10 mm BAT+/BAT- PTH holes!</text>
  <text x="48" y="672" fill="#86efac" font-size="11" font-weight="700">Matching Smooth Lids:</text>
  <text x="235" y="672" fill="#e2e8f0" font-size="11">vXr_lid &amp; vXl_lid are 100% support-free pure plastic w/ 443 mm² inboard paddles, 0.35 mm SW1 free travel, open-top mic U-trench &amp; exact side-specific CHG1/D4 LED windows.</text>
  <text x="48" y="692" fill="#7dd3fc" font-size="10.8" font-weight="700">FLASH STUDIO PRESETS: PETG - Anti-Stringing + PETG - Strength Supports 0.20mm (Base) · PETG - Strength 0.20mm (Smooth Lid) · N:\\Documents\\Antigravity\\Armory Clicker\\</text>
</svg>'''


def build_wiring_guide_html(pop_svg: str) -> str:
    order_svg = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 240" width="920" height="240">
  <rect width="920" height="240" rx="12" fill="#0b1220" stroke="#334155" stroke-width="1.4"/>
  <rect x="14" y="14" width="286" height="212" rx="9" fill="#0f172a" stroke="#10b981" stroke-width="1.3"/>
  <text x="28" y="36" fill="#34d399" font-size="13" font-weight="800">A. JLCPCB Order Specs (vXr / vXl)</text>
  <text x="28" y="58" fill="#e2e8f0" font-size="11" font-weight="700">• Layers / Thick: 2-Layer · 0.80 mm FR-4</text>
  <text x="28" y="78" fill="#e2e8f0" font-size="11" font-weight="700">• Assembly: Top Side (F.Cu) Economic</text>
  <text x="28" y="98" fill="#cbd5e1" font-size="10.8">• Parts: 8 Basic ($0 fee) + 1 Extended</text>
  <text x="28" y="116" fill="#c4b5fd" font-size="10.5">  (MK1 MSM261S4030H0R, C2840615)</text>
  <text x="28" y="138" fill="#fbbf24" font-size="10.8" font-weight="700">• Upload 3 files from jlcpcb_output_vx{r,l}:</text>
  <text x="28" y="156" fill="#94a3b8" font-size="10.4">  1) gerbers.zip  2) bom_jlcpcb.csv</text>
  <text x="28" y="173" fill="#94a3b8" font-size="10.4">  3) cpl_jlcpcb.csv (confirm MK1/SW1/Q1!)</text>
  <text x="28" y="200" fill="#86efac" font-size="10.5" font-weight="700">0 KiCad 10 DRC violations on BOTH revs!</text>

  <rect x="314" y="14" width="292" height="212" rx="9" fill="#0f172a" stroke="#38bdf8" stroke-width="1.3"/>
  <text x="328" y="36" fill="#38bdf8" font-size="13" font-weight="800">B. XIAO Underside BAT+/BAT- PTH</text>
  <text x="328" y="56" fill="#94a3b8" font-size="10.8">Solder XIAO flat first, then flip PCB over:</text>
  <rect x="348" y="72" width="224" height="72" rx="6" fill="#064e3b" stroke="#10b981" stroke-width="1.4"/>
  <rect x="412" y="88" width="24" height="36" rx="10" fill="#eab308" stroke="#fef08a" stroke-width="1.2"/>
  <ellipse cx="424" cy="106" rx="6" ry="10" fill="#020617"/>
  <rect x="474" y="88" width="24" height="36" rx="10" fill="#eab308" stroke="#fef08a" stroke-width="1.2"/>
  <ellipse cx="486" cy="106" rx="6" ry="10" fill="#020617"/>
  <text x="424" y="138" fill="#e2e8f0" font-size="9.5" font-weight="800" text-anchor="middle">BAT- (24)</text>
  <text x="486" y="138" fill="#fca5a5" font-size="9.5" font-weight="800" text-anchor="middle">BAT+ (23)</text>
  <text x="328" y="166" fill="#e2e8f0" font-size="10.6">Feed solder + flux into the two Ø1.10 mm</text>
  <text x="328" y="182" fill="#e2e8f0" font-size="10.6">oval PTH holes from the PCB underside so it</text>
  <text x="328" y="198" fill="#86efac" font-size="10.6" font-weight="700">wets straight onto XIAO's hidden BAT pads!</text>

  <rect x="620" y="14" width="286" height="212" rx="9" fill="#0f172a" stroke="#f472b6" stroke-width="1.3"/>
  <text x="634" y="36" fill="#f9a8d4" font-size="13" font-weight="800">C. Pad Shape Polarity &amp; Smoke Test</text>
  <rect x="644" y="56" width="24" height="24" rx="4" fill="#eab308" stroke="#fca5a5" stroke-width="1.4"/>
  <circle cx="656" cy="68" r="5" fill="#020617"/>
  <text x="680" y="72" fill="#fca5a5" font-size="11.2" font-weight="800">SQUARE PAD = POSITIVE (B+ / M+)</text>
  <circle cx="656" cy="106" r="12" fill="#eab308" stroke="#e2e8f0" stroke-width="1.4"/>
  <circle cx="656" cy="106" r="5" fill="#020617"/>
  <text x="680" y="110" fill="#e2e8f0" font-size="11.2" font-weight="800">ROUND PAD = NEGATIVE (B- / M-)</text>
  <text x="634" y="142" fill="#fbbf24" font-size="11" font-weight="800">BEFORE SOLDERING LiPo:</text>
  <text x="634" y="160" fill="#e2e8f0" font-size="10.5">1) DMM Ohms B+ to B- &gt; 100 kΩ</text>
  <text x="634" y="177" fill="#e2e8f0" font-size="10.5">2) DMM Diode: Black=M+, Red=M- ≈ 0.25V</text>
  <text x="634" y="194" fill="#e2e8f0" font-size="10.5">   (SS14 Schottky flyback drop; rev = OL)</text>
  <text x="634" y="211" fill="#86efac" font-size="10.5" font-weight="700">3) Click SW1: D1 → GND = OL → &lt; 2 Ω</text>
</svg>'''

    return f'''<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>ArmoryClicker vX-C6 Rev 3 (vXr &amp; vXl) — JLCPCB Carrier Build &amp; Assembly Manual</title>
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
        <div class="text-xs font-semibold uppercase tracking-wider text-emerald-400">ArmoryClicker vX-C6 Rev 3 · vXr (Right Chest) &amp; vXl (Left Chest) · FW Rev v3.6.2</div>
        <h1 class="text-xl sm:text-2xl font-extrabold mt-0.5">JLCPCB Carrier Build &amp; Assembly Manual</h1>
        <p class="text-xs sm:text-sm text-[var(--muted-foreground)] mt-1">
          50.0 × 41.0 mm box (64.2 mm wings, <strong>13 mm narrower than v8</strong>) × 12.50 mm · <strong>USB-C straight DOWN (-Y)</strong> · <strong>Top-Inner Open-Top Mic Trench facing Polar H10</strong> · <strong>Only 4 wires to solder!</strong>
        </p>
      </div>
      <div class="flex items-center gap-2 no-print">
        <span id="prog-text" class="text-xs font-bold px-2.5 py-1 rounded-full bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">0 / 6</span>
        <button id="reset-btn" type="button" class="text-xs px-2.5 py-1 rounded-lg border border-[var(--border)] hover:opacity-80 cursor-pointer">Reset</button>
      </div>
      <div class="w-full h-2 rounded-full bg-[var(--border)] overflow-hidden no-print">
        <div id="prog-bar" class="h-full bg-emerald-500 transition-all" style="width:0%"></div>
      </div>
    </header>

    <!-- 1. Side-by-Side Populated vXr & vXl Base + PCB Map -->
    <section class="bg-[var(--card)] border border-[var(--border)] rounded-xl overflow-hidden">
      <div class="px-4 py-2.5 border-b border-[var(--border)] flex items-center justify-between gap-2">
        <h2 class="text-sm sm:text-base font-bold">1. Populated vXr (Right Chest) &amp; vXl (Left Chest) Carrier PCBs in Base</h2>
        <span class="text-xs text-emerald-400 font-semibold">Only 4 Hand-Soldered Wires · Zero Lid Wires</span>
      </div>
      <div class="svg-card p-2 bg-[#020617]" data-title="ArmoryClicker vXr &amp; vXl Rev 3 — Populated JLCPCB Carrier Assembly Map">
        {pop_svg}
      </div>
      <div class="px-4 py-1.5 bg-[var(--background)]/60 border-t border-[var(--border)] text-xs text-[var(--muted-foreground)] flex flex-wrap justify-between gap-x-3 gap-y-0.5">
        <span>Tap diagram to zoom full-screen</span>
        <span>vXr = Right chest (+X top mic → Polar) · vXl = Left chest (-X top mic → Polar; B.Cu routes D0–D5 automatically!)</span>
      </div>
    </section>

    <!-- 2. JLCPCB Ordering, Underside PTH & Polarity Cards -->
    <section class="bg-[var(--card)] border border-[var(--border)] rounded-xl overflow-hidden">
      <div class="px-4 py-2.5 border-b border-[var(--border)]">
        <h2 class="text-sm sm:text-base font-bold">2. JLCPCB Upload Specs, XIAO Underside PTH &amp; Pad Polarity</h2>
      </div>
      <div class="svg-card p-2 bg-[#0b1220]" data-svg-kind="schematic" data-title="JLCPCB Order Specs, XIAO Underside PTH &amp; Polarity Card">
        {order_svg}
      </div>
      <div class="px-4 py-1.5 bg-[var(--background)]/60 border-t border-[var(--border)] text-xs text-[var(--muted-foreground)] flex flex-wrap justify-between gap-x-3 gap-y-0.5">
        <span>Tap card to zoom full-screen</span>
        <span>Square PTH pads are ALWAYS Positive (+); Round PTH pads are ALWAYS Negative (-)</span>
      </div>
    </section>

    <!-- 3. Step-by-Step Assembly Checklist -->
    <section class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-4 space-y-3">
      <h2 class="text-sm sm:text-base font-bold">3. Step-by-Step Build Checklist (6 Fast Phases)</h2>
      <div class="space-y-2 text-xs sm:text-sm">
        <label class="flex items-start gap-2.5 p-2.5 rounded-lg border border-[var(--border)] cursor-pointer">
          <input type="checkbox" data-step="vx-1" class="mt-0.5 accent-emerald-500" />
          <span><strong>Phase 1 — Order JLCPCB Board(s) (`vXr` and/or `vXl`):</strong> Upload <code>gerbers.zip</code>, <code>bom_jlcpcb.csv</code>, and <code>cpl_jlcpcb.csv</code> from <code>jlcpcb_output_vxr/</code> (Right Chest) and/or <code>jlcpcb_output_vxl/</code> (Left Chest). Select <strong>2-layer, <code>0.80 mm</code> thickness, Top-side Economic SMT</strong>. In JLCPCB's 3D placement preview, visually verify <code>MK1</code>, <code>SW1</code>, <code>Q1</code>, and <code>D1</code> cathode bar orientation before checkout.</span>
        </label>
        <label class="flex items-start gap-2.5 p-2.5 rounded-lg border border-[var(--border)] cursor-pointer">
          <input type="checkbox" data-step="vx-2" class="mt-0.5 accent-emerald-500" />
          <span><strong>Phase 2 — Print Matching Enclosure (`vXr` or `vXl`):</strong> Open <code>N:\\Documents\\Antigravity\\Armory Clicker\\</code> in Flash Studio. Slice Base (<code>armoryclicker_vxr_base.step</code> or <code>vxl_base.step</code>) with <strong><code>PETG - Anti-Stringing</code></strong> + <strong><code>PETG - Strength Supports 0.20mm</code></strong>, and its matching Smooth Lid (<code>vxr_lid.step</code> or <code>vxl_lid.step</code> — side-specific LED windows &amp; mic U-trench!) with <strong><code>PETG - Strength 0.20mm</code></strong> (100% support-free).</span>
        </label>
        <label class="flex items-start gap-2.5 p-2.5 rounded-lg border border-[var(--border)] cursor-pointer">
          <input type="checkbox" data-step="vx-3" class="mt-0.5 accent-emerald-500" />
          <span><strong>Phase 3 — Solder XIAO ESP32-C6 Flat onto Carrier PCB:</strong> Align XIAO <strong>USB-C straight DOWN</strong> over <code>U1</code>'s 14 castellated pads, tack two opposite corners, then solder all 14 pads flat. Flip the PCB over, apply a dab of flux into the two <code>Ø1.10 mm</code> oval <code>BAT+</code> / <code>BAT-</code> PTH holes, and feed solder until it wets cleanly onto XIAO's underside battery pads (keep fillets <code>&lt; 0.35 mm</code> high so they nest cleanly into the Base's <code>0.40 mm</code> relief pockets).</span>
        </label>
        <label class="flex items-start gap-2.5 p-2.5 rounded-lg border border-[var(--border)] cursor-pointer">
          <input type="checkbox" data-step="vx-4" class="mt-0.5 accent-emerald-500" />
          <span><strong>Phase 4 — Seat PCB &amp; Solder 1034 Motor (2 Wires):</strong> Drop the populated PCB straight down onto the two <code>Ø1.60 mm</code> Base alignment pins (<code>H1/H2</code>) and verify it sits flat at <code>Z = 4.20 mm</code>. Peel &amp; press the <code>1034</code> coin motor directly onto the exposed <code>0.60 mm</code> center chest floor inside the PCB's circular cutout. Solder <code>1034 M+</code> (red) to square <code>J_MOT_P</code> and <code>1034 M-</code> (blue/black) to round <code>J_MOT_N</code>.</span>
        </label>
        <label class="flex items-start gap-2.5 p-2.5 rounded-lg border border-[var(--border)] cursor-pointer">
          <input type="checkbox" data-step="vx-5" class="mt-0.5 accent-emerald-500" />
          <span><strong>Phase 5 — Mandatory 3-Point Smoke Test &amp; Solder LiPo (2 Wires):</strong> Before soldering the battery, check (1) DMM Ohms <code>J_BAT_P</code> to <code>J_BAT_N</code> &gt; <code>100 kΩ</code>, (2) DMM Diode Black on <code>J_MOT_P</code> / Red on <code>J_MOT_N</code> ≈ <code>0.25 V</code> (reverse = OL), (3) DMM Continuity <code>D1</code> to <code>GND</code> = OL → <code>&lt; 2 Ω</code> clicking <code>SW1</code>. Drop <code>LP502030</code> into its outboard bay (Kapton PCM up) and solder <code>LiPo+</code> to square <code>J_BAT_P</code> and <code>LiPo-</code> to round <code>J_BAT_N</code>.</span>
        </label>
        <label class="flex items-start gap-2.5 p-2.5 rounded-lg border border-[var(--border)] cursor-pointer">
          <input type="checkbox" data-step="vx-6" class="mt-0.5 accent-emerald-500" />
          <span><strong>Phase 6 — Live Test &amp; Snap Matching Empty Smooth Lid:</strong> Plug in USB-C (pointing straight down), flash or verify <code>FW Rev v3.6.2</code> (button click, I2S voice clip, <code>150 ms</code> haptic buzz, battery ADC readout), then snap the matching <code>vXr</code> or <code>vXl</code> Smooth Lid straight down until both slotted <code>0.46 mm</code> cantilever side snaps click firmly home!</span>
        </label>
      </div>
    </section>
  </main>

  <div id="lightbox" class="hidden fixed inset-0 z-50 bg-black/90 flex flex-col p-3">
    <div class="flex items-center justify-between text-white text-xs pb-2">
      <span id="lb-title" class="font-bold"></span>
      <button id="lb-close" type="button" class="px-3 py-1 rounded bg-slate-800 border border-slate-600 cursor-pointer">Close (Esc)</button>
    </div>
    <div id="lb-body" class="flex-1 overflow-auto flex items-center justify-center bg-[#020617] rounded-lg p-2"></div>
  </div>

  <script>
    const KEY = "armoryclicker.vx3.guide.v1";
    const cbs = Array.from(document.querySelectorAll('input[type="checkbox"][data-step]'));
    const progText = document.getElementById("prog-text");
    const progBar = document.getElementById("prog-bar");
    function loadState() {{ try {{ return JSON.parse(localStorage.getItem(KEY) || "{{}}"); }} catch {{ return {{}}; }} }}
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
    document.getElementById("reset-btn").addEventListener("click", () => {{
      localStorage.removeItem(KEY);
      cbs.forEach(cb => cb.checked = false);
      updateProg();
    }});
    updateProg();

    const lb = document.getElementById("lightbox");
    const lbTitle = document.getElementById("lb-title");
    const lbBody = document.getElementById("lb-body");
    document.querySelectorAll(".svg-card").forEach(card => {{
      card.addEventListener("click", () => {{
        lbTitle.textContent = card.dataset.title || "Diagram";
        lbBody.innerHTML = card.innerHTML;
        const svg = lbBody.querySelector("svg");
        if (svg) {{ svg.style.maxWidth = "100%"; svg.style.maxHeight = "100%"; svg.style.height = "auto"; }}
        lb.classList.remove("hidden");
      }});
    }});
    function closeLb() {{ lb.classList.add("hidden"); lbBody.innerHTML = ""; }}
    document.getElementById("lb-close").addEventListener("click", closeLb);
    lb.addEventListener("click", e => {{ if (e.target === lb) closeLb(); }});
    document.addEventListener("keydown", e => {{ if (e.key === "Escape") closeLb(); }});
  </script>
</body>
</html>'''


def main():
    os.makedirs(ARTIFACT_DIR, exist_ok=True)
    pop_svg = build_populated_svg()
    pop_svg_path = os.path.join(ARTIFACT_DIR, "vx_populated_bench.svg")
    pop_png_path = os.path.join(ARTIFACT_DIR, "vx_populated_bench.png")
    guide_path = os.path.join(ARTIFACT_DIR, "armoryclicker_vx_wiring_guide.html")

    with open(pop_svg_path, "w", encoding="utf-8") as fp:
        fp.write(pop_svg)
    with open(guide_path, "w", encoding="utf-8") as fp:
        fp.write(build_wiring_guide_html(pop_svg))

    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 1480, "height": 720}, device_scale_factor=2)
        pg.set_content(f'<html><body style="margin:0;background:#020617">{pop_svg}</body></html>')
        pg.screenshot(path=pop_png_path, full_page=True)
        pg.close()

        # Rasterize all 4 KiCad 10 PCB SVGs (vXr Top/Bot & vXl Top/Bot) into artifact dir!
        for fn in ("vxr_pcb_top", "vxr_pcb_bot", "vxl_pcb_top", "vxl_pcb_bot"):
            svg_in = os.path.join(HERE, f"{fn}.svg")
            png_out = os.path.join(ARTIFACT_DIR, f"{fn}.png")
            if os.path.isfile(svg_in):
                svg_txt = open(svg_in, "r", encoding="utf-8").read()
                pg2 = b.new_page(viewport={"width": 900, "height": 1100}, device_scale_factor=2)
                pg2.set_content(
                    f'<html><body style="margin:16px;background:#f8fafc;display:flex;justify-content:center;align-items:center">'
                    f'<div style="width:820px">{svg_txt}</div></body></html>'
                )
                pg2.evaluate("const s = document.querySelector('svg'); if (s) { s.style.width='100%'; s.style.height='auto'; }")
                pg2.screenshot(path=png_out, full_page=True)
                pg2.close()
        b.close()

    print("Generated vX-C6 Rev 3 guide & PCB PNGs:", pop_png_path, guide_path)


if __name__ == "__main__":
    main()
