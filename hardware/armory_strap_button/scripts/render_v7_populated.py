"""
render_v7_populated.py
Generates realistic, true-to-scale hardware assembly artwork for ArmoryClicker v7.1
(NO cartoon lines — real metallic bare tinned-steel component legs with needle-nose bends,
stripped bare-copper wire tips emerging from insulation jackets, real wetted silver solder
fillets, D-shaped TO-92 BOJACK 2N2222 body, and folded-endcap vertical SMA D1 bridging
BAT+ rail straight onto Q1's continuous Collector leg!).

Outputs:
  1. <artifact_dir>/v71_populated_bench.svg & .png   (Full P2 Base + P1 Empty Lid + Cheat Sheet)
  2. <artifact_dir>/v71_discrete_macro.svg & .png    (4x Macro Close-Up of Q1 2N2222 + D1 + R1-R3 + Bus Bars)
  3. <artifact_dir>/armoryclicker_v7_wiring_guide.html (DRC 45 standalone interactive guide w/ Macro card!)
"""

import os
from playwright.sync_api import sync_playwright

ARTIFACT_DIR = r"C:\Users\davef\.gemini\antigravity\brain\2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb"
ENC_L = 63.00
ENC_W = 41.00


def solder_fillet(x, y, rx=5.2, ry=3.8, rot=0.0, label="", dx=0, dy=-10, anchor="middle", bg="#0f172a", fg="#fde68a"):
    """Draw a realistic shiny wetted solder fillet (elliptical puddle w/ specular glint) + optional badge."""
    tf = f' transform="rotate({rot:.1f} {x:.1f} {y:.1f})"' if abs(rot) > 0.1 else ""
    out = [
        f'<ellipse cx="{x:.1f}" cy="{y:.1f}" rx="{rx+1.2:.1f}" ry="{ry+1.1:.1f}" fill="#334155" opacity="0.88"{tf}/>',
        f'<ellipse cx="{x:.1f}" cy="{y:.1f}" rx="{rx:.1f}" ry="{ry:.1f}" fill="url(#solderGrad)"{tf}/>',
        f'<ellipse cx="{x-rx*0.28:.1f}" cy="{y-ry*0.28:.1f}" rx="{rx*0.36:.1f}" ry="{ry*0.28:.1f}" fill="#ffffff" opacity="0.88"{tf}/>',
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


def bare_steel_leg(d, width=3.2):
    """Realistic bare tinned-steel component lead (TO-92 / 1/4W resistor) with metallic specular core."""
    return (
        f'<path d="{d}" fill="none" stroke="#1e293b" stroke-width="{width+2.0:.1f}" stroke-linecap="round" stroke-linejoin="round" opacity="0.85"/>'
        f'<path d="{d}" fill="none" stroke="#94a3b8" stroke-width="{width:.1f}" stroke-linecap="round" stroke-linejoin="round"/>'
        f'<path d="{d}" fill="none" stroke="#f8fafc" stroke-width="{max(0.9, width*0.36):.1f}" stroke-linecap="round" stroke-linejoin="round" opacity="0.85"/>'
    )


def insulated_wire(d, jacket_color, tip_d=None, width=2.6, dash="", opacity=1.0):
    """Insulated FEP/silicone wire with realistic dark edge + specular sheen + optional exposed tinned bare tip!"""
    da = f' stroke-dasharray="{dash}"' if dash else ""
    op = f' opacity="{opacity:.2f}"' if opacity < 0.99 else ""
    out = [
        f'<path d="{d}" fill="none" stroke="#020617" stroke-width="{width+1.8:.1f}" stroke-linecap="round" stroke-linejoin="round" opacity="{0.82*opacity:.2f}"{da}/>',
        f'<path d="{d}" fill="none" stroke="{jacket_color}" stroke-width="{width:.1f}" stroke-linecap="round" stroke-linejoin="round"{da}{op}/>',
        f'<path d="{d}" fill="none" stroke="#ffffff" stroke-width="{max(0.5, width*0.20):.1f}" stroke-linecap="round" stroke-linejoin="round" opacity="{0.26*opacity:.2f}"{da}/>',
    ]
    if tip_d:
        out.append(bare_steel_leg(tip_d, width=max(1.8, width * 0.68)))
    return "\n".join(out)


def axial_resistor(cx, cy, body_w, body_h, body_fill, bands, label, font_sz=7.6):
    x0 = cx - body_w / 2
    y0 = cy - body_h / 2
    out = [
        # Metallic end-cap shoulders
        f'<rect x="{x0-2.5:.1f}" y="{y0+1.2:.1f}" width="{body_w+5.0:.1f}" height="{body_h-2.4:.1f}" rx="{(body_h-2.4)*0.45:.1f}" fill="#64748b" stroke="#1e293b" stroke-width="0.8"/>',
        f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{body_w:.1f}" height="{body_h:.1f}" rx="{body_h*0.42:.1f}" fill="{body_fill}" stroke="#334155" stroke-width="1.0"/>',
    ]
    n = len(bands)
    for i, col in enumerate(bands):
        bx = x0 + body_w * 0.14 + i * ((body_w * 0.72) / max(1, n - 1)) - body_w * 0.03
        out.append(f'<rect x="{bx:.1f}" y="{y0+0.6:.1f}" width="{max(3.6, body_w*0.06):.1f}" height="{body_h-1.2:.1f}" rx="0.8" fill="{col}"/>')
    out.append(f'<rect x="{x0+4:.1f}" y="{y0+1.8:.1f}" width="{body_w-8:.1f}" height="{body_h*0.24:.1f}" rx="2" fill="#ffffff" opacity="0.28"/>')
    out.append(f'<text x="{cx:.1f}" y="{cy+font_sz*0.36:.1f}" fill="#f8fafc" font-size="{font_sz:.1f}" font-weight="800" text-anchor="middle">{label}</text>')
    return "\n".join(out)


def draw_to92_flat(x0, x1, y0, y1, scale_lbl=1.0):
    """Realistic black epoxy TO-92 package laid FLAT FACE UP (rounded dome side visible at left, flat face up)."""
    w, h = x1 - x0, y1 - y0
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return "\n".join([
        # Subtle shadow on Base floor under curved dome
        f'<rect x="{x0-2:.1f}" y="{y0+2:.1f}" width="{w+2:.1f}" height="{h+2:.1f}" rx="{h*0.18:.1f}" fill="#020617" opacity="0.55"/>',
        # Rounded epoxy shoulder silhouette + flat upper molding face
        f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{h*0.14:.1f}" fill="#0f172a" stroke="#475569" stroke-width="1.4"/>',
        f'<rect x="{x0+w*0.08:.1f}" y="{y0+h*0.07:.1f}" width="{w*0.86:.1f}" height="{h*0.86:.1f}" rx="{h*0.08:.1f}" fill="url(#epoxyGrad)" stroke="#334155" stroke-width="0.9"/>',
        # Laser-etched BOJACK 2N2222 marking on flat top face
        f'<text x="{cx:.1f}" y="{cy-h*0.16:.1f}" fill="#cbd5e1" font-size="{7.2*scale_lbl:.1f}" font-weight="800" text-anchor="middle">2N2222</text>',
        f'<text x="{cx:.1f}" y="{cy+h*0.06:.1f}" fill="#94a3b8" font-size="{5.8*scale_lbl:.1f}" font-weight="700" text-anchor="middle">FLAT UP</text>',
        f'<text x="{cx:.1f}" y="{cy+h*0.28:.1f}" fill="#38bdf8" font-size="{5.6*scale_lbl:.1f}" font-weight="800" text-anchor="middle">C·B·E →</text>',
    ])


def draw_sma_vertical(x0, x1, y0, y1, scale_lbl=1.0):
    """Realistic SMA (DO-214AC) vertical SMD diode w/ shiny folded J-lead endcaps & silver cathode stripe at TOP."""
    w, h = x1 - x0, y1 - y0
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    cap_h = h * 0.14
    body_y0, body_y1 = y0 + cap_h * 0.5, y1 - cap_h * 0.5
    body_h = body_y1 - body_y0
    return "\n".join([
        # Folded-under shiny tinned metal J-lead endcaps (TOP = K, BOT = A)
        f'<rect x="{x0+w*0.18:.1f}" y="{y0:.1f}" width="{w*0.64:.1f}" height="{cap_h*1.3:.1f}" rx="2" fill="url(#solderGrad)" stroke="#475569" stroke-width="0.9"/>',
        f'<rect x="{x0+w*0.18:.1f}" y="{y1-cap_h*1.3:.1f}" width="{w*0.64:.1f}" height="{cap_h*1.3:.1f}" rx="2" fill="url(#solderGrad)" stroke="#475569" stroke-width="0.9"/>',
        # Molded black epoxy SMA body
        f'<rect x="{x0:.1f}" y="{body_y0:.1f}" width="{w:.1f}" height="{body_h:.1f}" rx="3" fill="url(#epoxyGrad)" stroke="#64748b" stroke-width="1.2"/>',
        # Crisp silver Cathode (K) band near TOP end
        f'<rect x="{x0+1.0:.1f}" y="{body_y0+body_h*0.09:.1f}" width="{w-2.0:.1f}" height="{body_h*0.19:.1f}" rx="1" fill="#e2e8f0"/>',
        f'<text x="{cx:.1f}" y="{body_y0+body_h*0.23:.1f}" fill="#0f172a" font-size="{6.2*scale_lbl:.1f}" font-weight="900" text-anchor="middle">K</text>',
        f'<text x="{cx:.1f}" y="{cy+body_h*0.14:.1f}" fill="#f8fafc" font-size="{6.8*scale_lbl:.1f}" font-weight="800" text-anchor="middle">D1</text>',
        f'<text x="{cx:.1f}" y="{body_y1-body_h*0.10:.1f}" fill="#f9a8d4" font-size="{5.8*scale_lbl:.1f}" font-weight="800" text-anchor="middle">A</text>',
    ])


def common_defs():
    return '''  <defs>
    <radialGradient id="solderGrad" cx="35%" cy="30%" r="68%">
      <stop offset="0%" stop-color="#ffffff"/>
      <stop offset="45%" stop-color="#cbd5e1"/>
      <stop offset="85%" stop-color="#94a3b8"/>
      <stop offset="100%" stop-color="#475569"/>
    </radialGradient>
    <linearGradient id="copperGrad" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#fed7aa"/>
      <stop offset="45%" stop-color="#d97706"/>
      <stop offset="100%" stop-color="#78350f"/>
    </linearGradient>
    <linearGradient id="epoxyGrad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#334155"/>
      <stop offset="45%" stop-color="#1e293b"/>
      <stop offset="100%" stop-color="#090d16"/>
    </linearGradient>
    <style>text { font-family: "Segoe UI", system-ui, -apple-system, sans-serif; }</style>
  </defs>'''


# =============================================================================
# 1. 4x HIGH-ZOOM REALISTIC DISCRETE BAY MACRO DIAGRAM (NO CARTOONS!)
# =============================================================================
def build_discrete_macro_svg():
    """4x magnified physical assembly diagram of Q1 (BOJACK 2N2222) + D1 (SMA) + R1-R3 + Bus Bars
    showing EXACT bare metal steel legs, needle-nose bend radii, stripped wire tips, and real wetted solder fillets."""
    w, h = 1140, 620
    # Map CAD X=[36.0..59.8] (23.8 mm), Y=[+6.6..+17.8] (11.2 mm) into x=[44..1096], y=[70..520]
    s = 42.5
    ox = 48 - 36.2 * s
    oy = 76 + 17.7 * s

    def mx(x):
        return ox + x * s

    def my(y):
        return oy - y * s

    def rcad(x0, x1, y0, y1, fill, stroke="#475569", sw=1.4, rx=3, dash="", op=1.0):
        sx0, sx1 = min(mx(x0), mx(x1)), max(mx(x0), mx(x1))
        sy0, sy1 = min(my(y0), my(y1)), max(my(y0), my(y1))
        da = f' stroke-dasharray="{dash}"' if dash else ""
        return f'<rect x="{sx0:.1f}" y="{sy0:.1f}" width="{sx1-sx0:.1f}" height="{sy1-sy0:.1f}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}" opacity="{op}"{da}/>'

    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">',
        common_defs(),
        f'<defs><clipPath id="macroClip"><rect x="{mx(36.2):.1f}" y="{my(17.5):.1f}" width="{(59.8-36.2)*s:.1f}" height="{(17.5-6.7)*s:.1f}" rx="8"/></clipPath></defs>',
        f'<rect width="{w}" height="{h}" fill="#020617"/>',
        f'<text x="{w/2:.1f}" y="28" fill="#f8fafc" font-size="18" font-weight="800" text-anchor="middle">'
        f'ArmoryClicker v7.1 — 4× MACRO REAL-METAL ASSEMBLY: Q1 (2N2222), D1 (SMA) &amp; R1–R3</text>',
        f'<text x="{w/2:.1f}" y="48" fill="#94a3b8" font-size="12" text-anchor="middle">'
        f'ZERO Fake Posts · ZERO Loose Scraps · Real 1.27 mm Steel Legs · Direct Endcap-on-Rail Soldering · 1-on-1 Wetted Fillets</text>',
        # Base PETG floor + cavity walls
        rcad(36.2, 59.8, 6.7, 17.5, "#0a1622", "#334155", 1.8, rx=8),
        # 1034 motor right edge peeking in on far left
        f'<circle cx="{mx(31.20):.1f}" cy="{my(11.20):.1f}" r="{5.3*s:.1f}" fill="#334155" stroke="#94a3b8" stroke-width="2" clip-path="url(#macroClip)"/>',
        # PETG plastic snap-saddles & component cradle rails (exact CAD coordinates!)
        *[rcad(xc - 0.70, xc + 0.70, 16.85 + 0.32, 16.85 + 0.77, "#115e59", "#2dd4bf", 1.2, rx=2) for xc in (39.60, 49.40, 56.20)],
        *[rcad(xc - 0.70, xc + 0.70, 16.85 - 0.77, 16.85 - 0.32, "#115e59", "#2dd4bf", 1.2, rx=2) for xc in (39.60, 49.40, 56.20)],
        *[rcad(xc - 0.70, xc + 0.70,  7.75 + 0.32,  7.75 + 0.77, "#115e59", "#2dd4bf", 1.2, rx=2) for xc in (39.60, 49.40, 56.20)],
        *[rcad(xc - 0.70, xc + 0.70,  7.75 - 0.77,  7.75 - 0.32, "#115e59", "#2dd4bf", 1.2, rx=2) for xc in (39.60, 49.40, 56.20)],
        # A0 vertical snap-clamp for R1's own continuous left steel leg (X=47.80, Y=13.2..14.5)
        rcad(47.80 - 0.77, 47.80 - 0.32, 13.20, 14.50, "#115e59", "#22d3ee", 1.3, rx=2),
        rcad(47.80 + 0.32, 47.80 + 0.77, 13.20, 14.50, "#115e59", "#22d3ee", 1.3, rx=2),
        # Q1 cradle walls (N, S, W — open E)
        rcad(37.35, 37.80, 8.15, 13.65, "#115e59", "#2dd4bf", 1.1, rx=2),
        rcad(37.35, 42.40, 13.20, 13.65, "#115e59", "#2dd4bf", 1.1, rx=2),
        rcad(37.35, 42.40, 8.15, 8.60, "#115e59", "#2dd4bf", 1.1, rx=2),
        # D1 vertical W/E locating rails
        rcad(43.80, 44.20, 12.60, 16.00, "#115e59", "#2dd4bf", 1.1, rx=2),
        rcad(46.90, 47.30, 12.60, 16.00, "#115e59", "#2dd4bf", 1.1, rx=2),
        # R1/R2/R3 locating rails
        rcad(49.20, 55.60, 15.95, 16.35, "#115e59", "#2dd4bf", 1.0, rx=2),
        rcad(49.20, 55.60, 13.55, 13.95, "#115e59", "#2dd4bf", 1.0, rx=2),
        rcad(49.20, 55.60, 11.05, 11.45, "#115e59", "#2dd4bf", 1.0, rx=2),
        rcad(47.80, 54.20,  8.55,  8.95, "#115e59", "#2dd4bf", 1.0, rx=2),

        # TWO LONG ANCHORED 24 AWG BARE SOLID COPPER BUS BARS (Ø0.51 mm -> ~12 px thick at 4x!)
        f'<line x1="{mx(37.8):.1f}" y1="{my(16.85):.1f}" x2="{mx(58.8):.1f}" y2="{my(16.85):.1f}" stroke="#451a03" stroke-width="15" stroke-linecap="round"/>',
        f'<line x1="{mx(37.8):.1f}" y1="{my(16.85):.1f}" x2="{mx(58.8):.1f}" y2="{my(16.85):.1f}" stroke="url(#copperGrad)" stroke-width="12" stroke-linecap="round"/>',
        f'<line x1="{mx(37.8):.1f}" y1="{my(16.85)-3:.1f}" x2="{mx(58.8):.1f}" y2="{my(16.85)-3:.1f}" stroke="#fef3c7" stroke-width="2.0" stroke-linecap="round" opacity="0.55"/>',
        f'<text x="{mx(51.8):.1f}" y="{my(17.32):.1f}" fill="#fca5a5" font-size="11.5" font-weight="800" text-anchor="middle">BAT+ 24 AWG BARE COPPER RAIL (21 mm)</text>',

        f'<line x1="{mx(37.8):.1f}" y1="{my(7.75):.1f}" x2="{mx(58.8):.1f}" y2="{my(7.75):.1f}" stroke="#451a03" stroke-width="15" stroke-linecap="round"/>',
        f'<line x1="{mx(37.8):.1f}" y1="{my(7.75):.1f}" x2="{mx(58.8):.1f}" y2="{my(7.75):.1f}" stroke="url(#copperGrad)" stroke-width="12" stroke-linecap="round"/>',
        f'<line x1="{mx(37.8):.1f}" y1="{my(7.75)-3:.1f}" x2="{mx(58.8):.1f}" y2="{my(7.75)-3:.1f}" stroke="#fef3c7" stroke-width="2.0" stroke-linecap="round" opacity="0.55"/>',
        f'<text x="{mx(51.8):.1f}" y="{my(7.15):.1f}" fill="#cbd5e1" font-size="11.5" font-weight="800" text-anchor="middle">GND 24 AWG BARE COPPER RAIL (21 mm)</text>',

        # =====================================================================
        # REAL BARE METALLIC STEEL LEGS (CRISP NEEDLE-NOSE BENDS, ZERO CARTOONS!)
        # =====================================================================
        # Q1-C (Collector, TOP leg @ Y=12.17): DEAD STRAIGHT bare steel leg from X=42.4 -> X=46.7 (runs DIRECTLY under D1-A endcap!)
        bare_steel_leg(f"M {mx(42.3):.1f} {my(12.17):.1f} L {mx(46.6):.1f} {my(12.17):.1f}", width=7.5),
        # Q1-B (Base, MID leg @ Y=10.90): exits straight -> 45-deg needle-nose step down to Y=9.95 -> overlaps R3-L flat!
        bare_steel_leg(f"M {mx(42.3):.1f} {my(10.90):.1f} L {mx(44.2):.1f} {my(10.90):.1f} L {mx(45.2):.1f} {my(9.95):.1f} L {mx(47.4):.1f} {my(9.95):.1f}", width=7.5),
        # Q1-E (Emitter, BOT leg @ Y=9.63): exits straight -> crisp 90-deg bend DOWN @ X=43.8 -> rests DIRECTLY ON TOP OF GND COPPER RAIL!
        bare_steel_leg(f"M {mx(42.3):.1f} {my(9.63):.1f} L {mx(43.5):.1f} {my(9.63):.1f} Q {mx(43.9):.1f} {my(9.63):.1f} {mx(43.9):.1f} {my(9.20):.1f} L {mx(43.9):.1f} {my(7.45):.1f}", width=7.5),

        # R1 (220k) bare steel legs: RIGHT bends 90° UP onto BAT+ rail @ X=57.5; LEFT bends 90° DOWN through A0 clamp @ X=47.80!
        bare_steel_leg(f"M {mx(55.5):.1f} {my(14.95):.1f} L {mx(57.1):.1f} {my(14.95):.1f} Q {mx(57.5):.1f} {my(14.95):.1f} {mx(57.5):.1f} {my(15.35):.1f} L {mx(57.5):.1f} {my(17.10):.1f}", width=7.0),
        bare_steel_leg(f"M {mx(49.3):.1f} {my(14.95):.1f} L {mx(48.2):.1f} {my(14.95):.1f} Q {mx(47.8):.1f} {my(14.95):.1f} {mx(47.8):.1f} {my(14.55):.1f} L {mx(47.8):.1f} {my(11.80):.1f}", width=7.0),
        # R2 (220k) bare steel legs: LEFT crosses straight onto R1's clamped A0 tail @ (47.8, 12.45); RIGHT bends 90° DOWN onto GND rail @ X=57.8!
        bare_steel_leg(f"M {mx(49.3):.1f} {my(12.45):.1f} L {mx(47.5):.1f} {my(12.45):.1f}", width=7.0),
        bare_steel_leg(f"M {mx(55.5):.1f} {my(12.45):.1f} L {mx(57.4):.1f} {my(12.45):.1f} Q {mx(57.8):.1f} {my(12.45):.1f} {mx(57.8):.1f} {my(12.05):.1f} L {mx(57.8):.1f} {my(7.45):.1f}", width=7.0),
        # R3 (330R) bare steel legs: LEFT overlaps Q1-B flat at (46.6, 9.95); RIGHT stops @ X=55.8 (2.0 mm LEFT of R2's GND leg!)
        bare_steel_leg(f"M {mx(47.9):.1f} {my(9.95):.1f} L {mx(46.0):.1f} {my(9.95):.1f}", width=7.0),
        bare_steel_leg(f"M {mx(54.1):.1f} {my(9.95):.1f} L {mx(56.2):.1f} {my(9.95):.1f}", width=7.0),

        # =====================================================================
        # INCOMING INSULATED WIRES (SHOWING JACKET STOPPING + STRIPPED TINNED TIP!)
        # =====================================================================
        # LiPo RED+ -> BAT+ rail @ X=38.4
        insulated_wire(f"M {mx(36.4):.1f} {my(16.6):.1f} L {mx(37.7):.1f} {my(16.85):.1f}", "#ef4444",
                       tip_d=f"M {mx(37.7):.1f} {my(16.85):.1f} L {mx(38.6):.1f} {my(16.85):.1f}", width=8.0),
        # 1034 Motor M+ (Red) -> BAT+ rail @ X=41.8
        insulated_wire(f"M {mx(36.6):.1f} {my(14.5):.1f} C {mx(38.5):.1f} {my(15.2):.1f}, {mx(40.2):.1f} {my(16.0):.1f}, {mx(41.4):.1f} {my(16.45):.1f}", "#ef4444",
                       tip_d=f"M {mx(41.4):.1f} {my(16.45):.1f} L {mx(42.0):.1f} {my(16.85):.1f}", width=7.5),
        # 1034 Motor M- (Black w/ pink trace ID) -> Q1-C open 1.8 mm bare steel span @ (43.3, 12.17)!
        insulated_wire(f"M {mx(36.6):.1f} {my(13.8):.1f} C {mx(39.0):.1f} {my(14.0):.1f}, {mx(42.8):.1f} {my(14.0):.1f}, {mx(43.2):.1f} {my(12.85):.1f}", "#ec4899",
                       tip_d=f"M {mx(43.2):.1f} {my(12.85):.1f} L {mx(43.3):.1f} {my(12.05):.1f}", width=7.5),
        # XIAO D0 (Cyan) -> R1's clamped A0 leg @ (47.8, 12.05) — separate spot below R2-L!
        insulated_wire(f"M {mx(47.2):.1f} {my(6.9):.1f} C {mx(47.2):.1f} {my(8.8):.1f}, {mx(47.5):.1f} {my(11.1):.1f}, {mx(47.7):.1f} {my(11.6):.1f}", "#22d3ee",
                       tip_d=f"M {mx(47.7):.1f} {my(11.6):.1f} L {mx(47.8):.1f} {my(12.0):.1f}", width=6.5),
        # XIAO D10 (Yellow) -> R3 right bare steel leg @ (55.8, 9.95)!
        insulated_wire(f"M {mx(56.0):.1f} {my(6.9):.1f} C {mx(56.0):.1f} {my(8.4):.1f}, {mx(55.8):.1f} {my(9.1):.1f}, {mx(55.8):.1f} {my(9.5):.1f}", "#facc15",
                       tip_d=f"M {mx(55.8):.1f} {my(9.5):.1f} L {mx(55.8):.1f} {my(10.05):.1f}", width=6.5),

        # =====================================================================
        # REAL PHYSICAL COMPONENT BODIES ON TOP OF LEGS/RAILS
        # =====================================================================
        draw_to92_flat(mx(37.80), mx(42.40), my(13.20), my(8.60), scale_lbl=2.6),
        draw_sma_vertical(mx(44.20), mx(46.90), my(16.95), my(11.95), scale_lbl=2.3),
        axial_resistor(mx(52.40), my(14.95), 255, 70, "#1e40af", ["#ef4444", "#ef4444", "#facc15", "#eab308"], "R1 220 kΩ", font_sz=13.5),
        axial_resistor(mx(52.40), my(12.45), 255, 70, "#1e40af", ["#ef4444", "#ef4444", "#facc15", "#eab308"], "R2 220 kΩ", font_sz=13.5),
        axial_resistor(mx(51.00), my( 9.95), 255, 70, "#1e40af", ["#f97316", "#f97316", "#78350f", "#eab308"], "R3 330 Ω", font_sz=13.5),

        # =====================================================================
        # REAL WETTED SOLDER FILLETS AT EVERY SINGLE PHYSICAL CONTACT POINT!
        # =====================================================================
        solder_fillet(mx(38.5), my(16.85), rx=13, ry=10, label="B1 LiPo+", dx=0, dy=-16, bg="#7f1d1d", fg="#fca5a5"),
        solder_fillet(mx(41.9), my(16.85), rx=13, ry=10, label="B2 Mot+", dx=0, dy=-16, bg="#7f1d1d", fg="#fca5a5"),
        solder_fillet(mx(45.55), my(16.85), rx=17, ry=10, label="B3 D1-K (Direct!)", dx=0, dy=-16, bg="#7f1d1d", fg="#fca5a5"),
        solder_fillet(mx(57.5), my(16.85), rx=13, ry=10, label="B4 R1-R", dx=0, dy=-16, bg="#7f1d1d", fg="#fca5a5"),

        solder_fillet(mx(43.3), my(12.17), rx=12, ry=9, label="M1: Mot- on Q1-C", dx=-6, dy=-30, anchor="end", bg="#701a75", fg="#f9a8d4"),
        solder_fillet(mx(45.55), my(12.17), rx=16, ry=9, label="M2: D1-A on Q1-C!", dx=0, dy=20, bg="#701a75", fg="#f9a8d4"),
        solder_fillet(mx(46.5), my(9.95), rx=15, ry=9, label="Lap: Q1-B + R3-L", dx=-12, dy=-16, anchor="end", bg="#713f12", fg="#fde047"),
        solder_fillet(mx(43.9), my(7.75), rx=13, ry=10, label="G3: Q1-E (90°)", dx=0, dy=22, bg="#1e293b", fg="#e2e8f0"),
        solder_fillet(mx(57.8), my(7.75), rx=13, ry=10, label="G5: R2-R (90°)", dx=-6, dy=22, anchor="end", bg="#1e293b", fg="#e2e8f0"),

        solder_fillet(mx(47.8), my(12.45), rx=11, ry=9, label="A0-1: R2-L", dx=2, dy=-15, anchor="start", bg="#083344", fg="#22d3ee"),
        solder_fillet(mx(47.8), my(11.90), rx=9, ry=8, label="A0-2: D0", dx=12, dy=16, anchor="start", bg="#083344", fg="#22d3ee"),
        solder_fillet(mx(55.8), my(9.95), rx=11, ry=9, label="H1: D10", dx=-6, dy=-16, anchor="end", bg="#713f12", fg="#fde047"),

        # Insulated FEP crossover clarity callouts (200°C jacket passes cleanly over bare rails)
        f'<rect x="{mx(44.4):.1f}" y="{my(8.62):.1f}" width="116" height="14" rx="3" fill="#082f49" stroke="#22d3ee" stroke-width="0.8" opacity="0.94"/>',
        f'<text x="{mx(44.4)+58:.1f}" y="{my(8.62)+10.2:.1f}" fill="#67e8f9" font-size="8.2" font-weight="700" text-anchor="middle">FEP jacket (insulated hop)</text>',
        f'<rect x="{mx(53.4):.1f}" y="{my(8.52):.1f}" width="92" height="14" rx="3" fill="#422006" stroke="#facc15" stroke-width="0.8" opacity="0.94"/>',
        f'<text x="{mx(53.4)+46:.1f}" y="{my(8.52)+10.2:.1f}" fill="#fde047" font-size="8.2" font-weight="700" text-anchor="middle">FEP insulated hop</text>',

        # Leg pitch callout cleanly inside Q1 right epoxy border (high contrast!)
        f'<text x="{mx(41.95):.1f}" y="{my(12.17)+4:.1f}" fill="#f9a8d4" font-size="11.5" font-weight="900" text-anchor="end">C</text>',
        f'<text x="{mx(41.95):.1f}" y="{my(10.90)+4:.1f}" fill="#fde047" font-size="11.5" font-weight="900" text-anchor="end">B</text>',
        f'<text x="{mx(41.95):.1f}" y="{my(9.63)+4:.1f}" fill="#e2e8f0" font-size="11.5" font-weight="900" text-anchor="end">E</text>',
        f'<text x="{mx(40.10):.1f}" y="{my(7.15):.1f}" fill="#7dd3fc" font-size="10.5" font-weight="700" text-anchor="middle">1.27 mm real pitch · clipped flush past joints</text>',

        # Bottom engineering caption bar
        f'<rect x="44" y="544" width="1052" height="62" rx="8" fill="#0f172a" stroke="#334155" stroke-width="1.3"/>',
        f'<text x="62" y="566" fill="#38bdf8" font-size="12" font-weight="800">HOW EVERY JOINT ACTUALLY PHYSICALLY CONNECTS (ZERO FLOATING 3-WAY T-SPLICES, ZERO LOOSE SCRAPS):</text>',
        f'<text x="62" y="585" fill="#e2e8f0" font-size="11">1) Q1 (2N2222) lays flat dome-down (FLAT UP, legs RIGHT): its own stiff C leg extends 4.2 mm straight right directly UNDER D1\'s bottom A endcap — Motor M- solders on the 1.8 mm open span left of D1.</text>',
        f'<text x="62" y="600" fill="#e2e8f0" font-size="11">2) D1 (SMA) stands vertically: TOP K endcap sits directly ON BAT+ copper rail, BOT A endcap sits directly ON Q1-C leg (zero wires on D1!). R1\'s own bent left leg snaps into the A0 clamp for R2-L + D0.</text>',
        '</svg>',
    ]
    return "\n".join(out)


# =============================================================================
# 2. FULL P2 BASE + P1 EMPTY LID POPULATED BENCH SHEET (UPDATED TO v7.1)
# =============================================================================
def build_base_panel(ox=30, oy=318, s=11.6):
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
        f'P2 BASE — POPULATED OPEN-BENCH VIEW (v7.1 ZERO-POST REAL METAL LEGS)</text>',
        f'<text x="{ox + 31.5*s:.1f}" y="44" fill="#94a3b8" font-size="11.2" text-anchor="middle">'
        f'Right-Handed (+Y UP) · Vertical D1 Directly Bridges BAT+ Rail to Q1-C Steel Leg · Zero Fake Posts</text>',
        rect_cad(0, ENC_L, -20.50, 20.50, "#0f2e3d", "#38bdf8", 2.4, rx=26),
        rect_cad(1.80, 4.80, -16.30, 16.30, "rgba(56,189,248,0.08)", "#38bdf8", 1.1, rx=3, dash="5,3"),
        rect_cad(58.20, 61.20, -16.30, 16.30, "rgba(56,189,248,0.08)", "#38bdf8", 1.1, rx=3, dash="5,3"),
        rect_cad(1.80, 61.20, -14.50, 18.90, "#133a4c", "#0284c7", 1.0, rx=14, op=0.70),
        rect_cad(3.20, 59.80, -17.70, 17.50, "#0a1622", "#334155", 1.4, rx=10),
        f'<text x="{bx(3.30):.1f}" y="{by(-19.0):.1f}" fill="#7dd3fc" font-size="7.4" font-weight="700" text-anchor="middle">TUCKED BAR</text>',
        f'<text x="{bx(59.70):.1f}" y="{by(-19.0):.1f}" fill="#7dd3fc" font-size="7.4" font-weight="700" text-anchor="middle">TUCKED BAR</text>',
        rect_cad(23.85, 24.85, -17.65, 12.00, "#115e59", "#5eead4", 1.0, rx=1),
        rect_cad(24.85, 31.20, 3.68, 4.88, "#115e59", "#5eead4", 1.2, rx=1),
        rect_cad(37.20, 43.45, 3.68, 4.88, "#115e59", "#5eead4", 1.2, rx=1),
        rect_cad(31.20, 37.20, 3.68, 4.88, "#0d3b38", "#2dd4bf", 1.0, rx=1, dash="3,2"),
        f'<rect x="{bx(31.0):.1f}" y="{by(4.78):.1f}" width="{6.4*s:.1f}" height="10.5" rx="2.5" fill="#042f2e" stroke="#2dd4bf" stroke-width="0.7"/>',
        f'<text x="{bx(34.20):.1f}" y="{by(4.28)+3.0:.1f}" fill="#5eead4" font-size="6.6" font-weight="800" text-anchor="middle">WALL + ARCH</text>',
        rect_cad(43.20, 43.95, -17.65, 4.88, "#115e59", "#2dd4bf", 0.8, rx=1, op=0.8),
        rect_cad(50.30, 53.30, -20.50, -9.60, "rgba(167,139,250,0.14)", "#a78bfa", 1.1, rx=2, dash="4,3"),
        f'<text x="{bx(51.80):.1f}" y="{by(-19.10)+2.5:.1f}" fill="#c4b5fd" font-size="7.5" font-weight="800" text-anchor="middle">MIC DUCT</text>',
        rect_cad(28.71, 39.71, -20.50, -17.70, "#020617", "#f59e0b", 1.8, rx=8),
        f'<text x="{bx(34.21):.1f}" y="{by(-19.10)+3.0:.1f}" fill="#fbbf24" font-size="8.6" font-weight="800" text-anchor="middle">USB-C (-Y)</text>',
    ]

    # 1. LiPo
    out.append(rect_cad(3.55, 23.55, -17.10, 13.65, "#475569", "#94a3b8", 1.6, rx=8))
    out.append(rect_cad(4.10, 23.00, -16.50, 12.60, "#64748b", "#cbd5e1", 0.8, rx=6))
    out.append(rect_cad(4.20, 22.90, 12.10, 13.55, "#b45309", "#fbbf24", 1.0, rx=2))
    out.append(f'<text x="{bx(13.55):.1f}" y="{by(-1.0):.1f}" fill="#f8fafc" font-size="11.5" font-weight="800" text-anchor="middle">LP502030</text>')
    out.append(f'<text x="{bx(13.55):.1f}" y="{by(-3.2):.1f}" fill="#e2e8f0" font-size="8.8" text-anchor="middle">250 mAh LiPo</text>')
    out.append(f'<text x="{bx(13.55):.1f}" y="{by(-5.2):.1f}" fill="#cbd5e1" font-size="7.8" text-anchor="middle">4.76 mm · ZERO OVERLAY</text>')
    out.append(f'<text x="{bx(13.55):.1f}" y="{by(12.82)+2.5:.1f}" fill="#fef3c7" font-size="7.0" font-weight="800" text-anchor="middle">KAPTON PCM</text>')

    # 2. XIAO ESP32-C6
    out.append(rect_cad(25.32, 43.10, -17.40, 3.56, "#0f2e24", "#34d399", 1.8, rx=6))
    out.append(rect_cad(29.74, 38.68, -17.60, -10.50, "#94a3b8", "#e2e8f0", 1.2, rx=4))
    out.append(f'<text x="{bx(34.21):.1f}" y="{by(-14.05)+3:.1f}" fill="#0f172a" font-size="7.5" font-weight="800" text-anchor="middle">USB-C</text>')
    out.append(rect_cad(29.20, 39.20, -9.20, -0.20, "#64748b", "#cbd5e1", 1.2, rx=3))
    out.append(f'<text x="{bx(34.21):.1f}" y="{by(-4.0):.1f}" fill="#f8fafc" font-size="8.4" font-weight="800" text-anchor="middle">ESP32-C6</text>')
    out.append(f'<text x="{bx(34.21):.1f}" y="{by(-6.0):.1f}" fill="#e2e8f0" font-size="7.0" text-anchor="middle">RF SHIELD (1.80mm clr)</text>')
    out.append(rect_cad(35.30, 36.70, 0.20, 1.80, "rgba(250,204,21,0.22)", "#facc15", 0.9, rx=2, dash="2,2"))
    out.append(rect_cad(32.80, 34.20, 0.20, 1.80, "rgba(203,213,225,0.22)", "#cbd5e1", 0.9, rx=2, dash="2,2"))
    out.append(f'<text x="{bx(36.30):.1f}" y="{by(2.65):.1f}" fill="#fca5a5" font-size="6.8" font-weight="800" text-anchor="start">B+(bot)</text>')
    out.append(f'<text x="{bx(32.50):.1f}" y="{by(2.65):.1f}" fill="#cbd5e1" font-size="6.8" font-weight="800" text-anchor="end">B-(bot)</text>')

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

    # 3. 1034 Motor
    hx, hy = bx(31.20), by(11.20)
    out.append(f'<circle cx="{hx:.1f}" cy="{hy:.1f}" r="{6.05*s:.1f}" fill="#115e59" stroke="#5eead4" stroke-width="1.3"/>')
    out.append(f'<circle cx="{hx:.1f}" cy="{hy:.1f}" r="{5.00*s:.1f}" fill="#cbd5e1" stroke="#64748b" stroke-width="1.6"/>')
    out.append(f'<circle cx="{hx:.1f}" cy="{hy:.1f}" r="{3.70*s:.1f}" fill="#94a3b8" stroke="#e2e8f0" stroke-width="0.9"/>')
    out.append(f'<text x="{hx:.1f}" y="{hy-3:.1f}" fill="#0f172a" font-size="9.5" font-weight="800" text-anchor="middle">1034 ERM</text>')
    out.append(f'<text x="{hx:.1f}" y="{hy+9:.1f}" fill="#1e293b" font-size="7.4" font-weight="700" text-anchor="middle">0.60mm FLOOR</text>')

    # 4. INMP441 Pads-Up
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
        inner_anc = "start" if anc == "end" else "end"
        offx = 8 if anc == "end" else -8
        out.append(f'<circle cx="{mx:.1f}" cy="{my:.1f}" r="4.8" fill="#eab308" stroke="#713f12" stroke-width="0.9"/>')
        out.append(f'<text x="{mx+offx:.1f}" y="{my+2.6:.1f}" fill="{col}" font-size="7.4" font-weight="800" text-anchor="{inner_anc}">{lbl}</text>')
    out.append(bare_steel_leg(f"M {mk_pads['LR'][0]} {mk_pads['LR'][1]} C {mkx+16} {mky-44}, {mkx-16} {mky-44}, {mk_pads['GND'][0]} {mk_pads['GND'][1]}", width=2.0))

    # 5. SW1 Upright Stationary (6 mm stem!)
    out.append(rect_cad(48.03, 55.17, -0.96, 6.96, "#115e59", "#5eead4", 1.1, rx=3))
    out.append(rect_cad(48.18, 54.22, -0.02, 6.02, "#1f2937", "#94a3b8", 1.4, rx=3))
    out.append(rect_cad(48.70, 53.70, 0.50, 5.50, "#334155", "#cbd5e1", 0.9, rx=2))
    out.append(f'<circle cx="{bx(51.20):.1f}" cy="{by(3.00):.1f}" r="14" fill="#0f172a" stroke="#38bdf8" stroke-width="1.6"/>')
    out.append(f'<text x="{bx(51.20):.1f}" y="{by(3.00)+2.8:.1f}" fill="#f8fafc" font-size="8.0" font-weight="800" text-anchor="middle">SW1</text>')
    sw_g_x, sw_g_y = bx(46.80), by(4.70)
    sw_d_x, sw_d_y = bx(46.80), by(1.30)
    out.append(bare_steel_leg(f"M {bx(48.18):.1f} {by(4.70):.1f} L {sw_g_x:.1f} {sw_g_y:.1f}", width=3.2))
    out.append(bare_steel_leg(f"M {bx(48.18):.1f} {by(1.30):.1f} L {sw_d_x:.1f} {sw_d_y:.1f}", width=3.2))
    out.append(f'<text x="{bx(48.35):.1f}" y="{sw_g_y+2.5:.1f}" fill="#e2e8f0" font-size="6.8" font-weight="800" text-anchor="start">G</text>')
    out.append(f'<text x="{bx(48.35):.1f}" y="{sw_d_y+2.5:.1f}" fill="#93c5fd" font-size="6.8" font-weight="800" text-anchor="start">D1</text>')

    # 6. 2 Anchored Straight Bare-Copper Bus Bars + A0 Leg Clamp
    for xc in (39.60, 49.40, 56.20):
        out.append(rect_cad(xc - 0.70, xc + 0.70, 16.85 + 0.32, 16.85 + 0.77, "#115e59", "#2dd4bf", 0.7, rx=1))
        out.append(rect_cad(xc - 0.70, xc + 0.70, 16.85 - 0.77, 16.85 - 0.32, "#115e59", "#2dd4bf", 0.7, rx=1))
        out.append(rect_cad(xc - 0.70, xc + 0.70,  7.75 + 0.32,  7.75 + 0.77, "#115e59", "#2dd4bf", 0.7, rx=1))
        out.append(rect_cad(xc - 0.70, xc + 0.70,  7.75 - 0.77,  7.75 - 0.32, "#115e59", "#2dd4bf", 0.7, rx=1))
    out.append(rect_cad(47.80 - 0.77, 47.80 - 0.32, 13.20, 14.50, "#115e59", "#22d3ee", 0.8, rx=1))
    out.append(rect_cad(47.80 + 0.32, 47.80 + 0.77, 13.20, 14.50, "#115e59", "#22d3ee", 0.8, rx=1))
    out.append(f'<line x1="{bx(38.00):.1f}" y1="{by(16.85):.1f}" x2="{bx(58.60):.1f}" y2="{by(16.85):.1f}" stroke="url(#copperGrad)" stroke-width="5.6" stroke-linecap="round"/>')
    out.append(f'<text x="{bx(51.80):.1f}" y="{by(17.50):.1f}" fill="#fca5a5" font-size="7.4" font-weight="800" text-anchor="middle">BAT+ BAR</text>')
    out.append(f'<line x1="{bx(38.00):.1f}" y1="{by(7.75):.1f}" x2="{bx(58.60):.1f}" y2="{by(7.75):.1f}" stroke="url(#copperGrad)" stroke-width="5.6" stroke-linecap="round"/>')
    out.append(f'<text x="{bx(55.40):.1f}" y="{by(6.25):.1f}" fill="#e2e8f0" font-size="7.4" font-weight="800" text-anchor="middle">GND BAR</text>')

    # 7. REAL BARE METALLIC STEEL LEGS (Q1, R1, R2, R3) + INSULATED WIRES
    # Q1 bare steel legs (real 1.27 mm pitch, crisp bends!)
    out.append(bare_steel_leg(f"M {bx(42.3)} {by(12.17)} L {bx(46.6)} {by(12.17)}", width=2.4))
    out.append(bare_steel_leg(f"M {bx(42.3)} {by(10.90)} L {bx(44.2)} {by(10.90)} L {bx(45.2)} {by(9.95)} L {bx(47.4)} {by(9.95)}", width=2.4))
    out.append(bare_steel_leg(f"M {bx(42.3)} {by(9.63)} L {bx(43.9)} {by(9.63)} L {bx(43.9)} {by(7.65)}", width=2.4))
    # R1/R2/R3 bare steel legs (zero crossing!)
    out.append(bare_steel_leg(f"M {bx(55.5)} {by(14.95)} L {bx(57.5)} {by(14.95)} L {bx(57.5)} {by(16.95)}", width=2.2))
    out.append(bare_steel_leg(f"M {bx(49.3)} {by(14.95)} L {bx(47.8)} {by(14.95)} L {bx(47.8)} {by(11.80)}", width=2.2))
    out.append(bare_steel_leg(f"M {bx(49.3)} {by(12.45)} L {bx(47.6)} {by(12.45)}", width=2.2))
    out.append(bare_steel_leg(f"M {bx(55.5)} {by(12.45)} L {bx(57.8)} {by(12.45)} L {bx(57.8)} {by(7.65)}", width=2.2))
    out.append(bare_steel_leg(f"M {bx(47.9)} {by(9.95)} L {bx(46.0)} {by(9.95)}", width=2.2))
    out.append(bare_steel_leg(f"M {bx(54.1)} {by(9.95)} L {bx(56.0)} {by(9.95)}", width=2.2))

    # Insulated hookup wires
    out.append(insulated_wire(f"M {bx(18.0)} {by(13.6)} C {bx(21.0)} {by(16.8)}, {bx(28.0)} {by(17.2)}, {bx(38.5)} {by(16.85)}", "#ef4444", width=2.5))
    out.append(insulated_wire(f"M {bx(15.5)} {by(13.6)} C {bx(20.0)} {by(16.0)}, {bx(24.0)} {by(15.8)}, {bx(24.6)} {by(5.4)} C {bx(25.0)} {by(5.2)}, {bx(35.8)} {by(5.4)}, {bx(38.5)} {by(7.75)}", "#94a3b8", width=2.3))
    out.append(insulated_wire(f"M {bx(36.0)} {by(1.0)} C {bx(36.0)} {by(4.5)}, {bx(36.8)} {by(5.8)}, {bx(37.4)} {by(15.2)} C {bx(37.6)} {by(16.6)}, {bx(40.6)} {by(16.85)}, {bx(40.6)} {by(16.85)}", "#f87171", width=2.0, dash="5,3", opacity=0.9))
    out.append(insulated_wire(f"M {bx(33.4)} {by(1.0)} C {bx(33.4)} {by(4.5)}, {bx(35.0)} {by(6.0)}, {bx(40.6)} {by(7.75)}", "#cbd5e1", width=2.0, dash="5,3", opacity=0.9))
    out.append(insulated_wire(f"M {bx(25.6)} {by(-11.94)} C {bx(24.4)} {by(-11.94)}, {bx(24.4)} {by(5.8)}, {bx(38.5)} {by(7.75)}", "#94a3b8", width=1.8, opacity=0.85))
    out.append(insulated_wire(f"M {bx(25.6)} {by(-6.86)} C {bx(24.6)} {by(-6.86)}, {bx(24.6)} {by(4.6)}, {bx(36.5)} {by(5.3)} C {bx(44.5)} {by(5.8)}, {bx(55.8)} {by(7.0)}, {bx(55.8)} {by(9.95)}", "#facc15", width=2.0))
    out.append(insulated_wire(f"M {bx(36.2)} {by(12.2)} C {bx(37.4)} {by(14.5)}, {bx(39.0)} {by(16.4)}, {bx(42.0)} {by(16.85)}", "#ef4444", width=2.3))
    out.append(insulated_wire(f"M {bx(36.2)} {by(10.8)} C {bx(37.4)} {by(13.8)}, {bx(42.6)} {by(14.2)}, {bx(43.3)} {by(12.17)}", "#ec4899", width=2.3))
    out.append(insulated_wire(f"M {bx(42.7)} {by(-14.47)} C {bx(44.2)} {by(-14.47)}, {bx(45.2)} {by(-1.0)}, {bx(46.4)} {by(7.0)} C {bx(47.0)} {by(9.5)}, {bx(47.6)} {by(11.4)}, {bx(47.8)} {by(11.95)}", "#22d3ee", width=1.9))
    out.append(insulated_wire(f"M {bx(42.7)} {by(-11.94)} C {bx(44.4)} {by(-11.94)}, {bx(44.8)} {by(1.30)}, {sw_d_x} {sw_d_y}", "#3b82f6", width=2.0))
    out.append(insulated_wire(f"M {sw_g_x} {sw_g_y} C {sw_g_x} {by(6.4)}, {bx(48.0)} {by(7.75)}, {bx(48.0)} {by(7.75)}", "#cbd5e1", width=2.0))
    out.append(insulated_wire(f"M {bx(42.7)} {by(-1.77)} C {bx(45.2)} {by(-1.77)}, {bx(45.5)} {by(-9.6)}, {mk_pads['VDD'][0]} {mk_pads['VDD'][1]}", "#ef4444", width=1.7))
    out.append(insulated_wire(f"M {bx(42.7)} {by(-4.32)} C {bx(45.0)} {by(-4.32)}, {bx(45.2)} {by(-11.8)}, {mk_pads['SD'][0]} {mk_pads['SD'][1]}", "#34d399", width=1.7))
    out.append(insulated_wire(f"M {bx(42.7)} {by(-6.86)} C {bx(44.6)} {by(-6.86)}, {bx(46.0)} {by(-16.2)}, {bx(54.5)} {by(-16.0)} C {bx(57.5)} {by(-15.5)}, {mk_pads['WS'][0]+12} {mk_pads['WS'][1]}, {mk_pads['WS'][0]} {mk_pads['WS'][1]}", "#fb923c", width=1.7))
    out.append(insulated_wire(f"M {bx(42.7)} {by(-9.39)} C {bx(44.5)} {by(-9.39)}, {bx(46.2)} {by(-15.2)}, {bx(53.5)} {by(-15.0)} C {bx(56.5)} {by(-14.6)}, {mk_pads['SCK'][0]+10} {mk_pads['SCK'][1]}, {mk_pads['SCK'][0]} {mk_pads['SCK'][1]}", "#a78bfa", width=1.7))
    out.append(insulated_wire(f"M {mk_pads['GND'][0]} {mk_pads['GND'][1]} C {bx(45.8)} {by(-3.0)}, {bx(45.4)} {by(5.8)}, {bx(45.8)} {by(7.75)}", "#94a3b8", width=1.9))

    # 8. REAL COMPONENT BODIES ON TOP
    out.append(draw_to92_flat(bx(37.80), bx(42.40), by(13.20), by(8.60), scale_lbl=0.95))
    out.append(draw_sma_vertical(bx(44.20), bx(46.90), by(16.95), by(11.95), scale_lbl=0.95))
    out.append(axial_resistor(bx(52.40), by(14.95), 72, 17, "#1e40af", ["#ef4444", "#ef4444", "#facc15", "#eab308"], "R1 220k"))
    out.append(axial_resistor(bx(52.40), by(12.45), 72, 17, "#1e40af", ["#ef4444", "#ef4444", "#facc15", "#eab308"], "R2 220k"))
    out.append(axial_resistor(bx(51.00), by( 9.95), 72, 17, "#1e40af", ["#f97316", "#f97316", "#78350f", "#eab308"], "R3 330Ω"))

    # 9. WETTED SOLDER FILLETS + CALLOUT BADGES (ZERO OVERLAPS!)
    fillets = [
        (bx(38.5), by(16.85), "B1", -10, -10, "end", "#7f1d1d", "#fca5a5"),
        (bx(41.9), by(16.85), "B2",  -2, -10, "middle", "#7f1d1d", "#fca5a5"),
        (bx(45.55), by(16.85), "B3",  4, -10, "start", "#7f1d1d", "#fca5a5"),
        (bx(57.5), by(16.85), "B4", -12, -10, "end", "#7f1d1d", "#fca5a5"),
        (bx(38.5), by(7.75),  "G1", -10,  16, "end", "#1e293b", "#e2e8f0"),
        (bx(40.6), by(7.75),  "G2",   0,  16, "middle", "#1e293b", "#e2e8f0"),
        (bx(43.9), by(7.75),  "G3",   0,  16, "middle", "#1e293b", "#e2e8f0"),
        (bx(48.0), by(7.75),  "G4",   0,  16, "middle", "#1e293b", "#e2e8f0"),
        (bx(57.8), by(7.75),  "G5",   0,  16, "middle", "#1e293b", "#e2e8f0"),
        (bx(43.3), by(12.17), "M1",  -6, -12, "end", "#701a75", "#f9a8d4"),
        (bx(45.55), by(12.17), "M2",  8,  14, "start", "#701a75", "#f9a8d4"),
        (bx(47.8), by(12.45), "A0",   0, -11, "middle", "#083344", "#22d3ee"),
        (bx(55.8), by( 9.95), "H1",  12,  -4, "start", "#713f12", "#fde047"),
        (sw_d_x,   sw_d_y,    "S1", -12,  14, "end", "#1e3a8a", "#93c5fd"),
    ]
    for jx, jy, jlbl, dx, dy, anc, bg, fg in fillets:
        out.append(solder_fillet(jx, jy, rx=4.6, ry=3.6, label=jlbl, dx=dx, dy=dy, anchor=anc, bg=bg, fg=fg))

    return "\n".join(out)


def build_empty_lid_panel(ox=805, oy=318, s=11.6):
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
        rect_cad(0, ENC_L, -20.50, 20.50, "#0d4a46", "#2dd4bf", 2.4, rx=26),
        rect_cad(1.68, 61.32, -14.60, 19.02, "#0f5b55", "#14b8a6", 1.0, rx=14, op=0.65),
        rect_cad(3.20, 59.80, -17.70, 17.50, "#0a1622", "#334155", 1.4, rx=10),
        rect_cad(38.00, 59.20, -10.60, 16.00, "rgba(34,197,94,0.09)", "#22c55e", 1.8, rx=14, dash="7,4"),
        f'<text x="{lx(48.60):.1f}" y="{ly(16.70):.1f}" fill="#86efac" font-size="8.6" font-weight="800" text-anchor="middle">'
        f'564 mm² PADDLE (21.2 × 26.6 mm · 0.3 mm off SW1 Y!)</text>',
        rect_cad(38.00, 41.40, 11.60, 16.00, "rgba(56,189,248,0.22)", "#38bdf8", 1.0, rx=2),
        rect_cad(38.00, 41.40, -10.60, -6.20, "rgba(56,189,248,0.22)", "#38bdf8", 1.0, rx=2),
        f'<circle cx="{lx(51.20):.1f}" cy="{ly(3.00):.1f}" r="{1.80*s:.1f}" fill="#22c55e" stroke="#bbf7d0" stroke-width="2.0"/>',
        f'<text x="{lx(51.20):.1f}" y="{ly(3.00)-26:.1f}" fill="#bbf7d0" font-size="9.5" font-weight="800" text-anchor="middle">Ø3.6 mm SOLID NUB</text>',
        f'<text x="{lx(51.20):.1f}" y="{ly(3.00)+34:.1f}" fill="#86efac" font-size="8.4" font-weight="700" text-anchor="middle">0.22 mm free travel → SW1</text>',
        f'<circle cx="{lx(40.08):.1f}" cy="{ly(-13.00):.1f}" r="{1.10*s:.1f}" fill="rgba(250,204,21,0.25)" stroke="#facc15" stroke-width="1.3"/>',
        f'<text x="{lx(40.08):.1f}" y="{ly(-15.50):.1f}" fill="#fde047" font-size="7.6" font-weight="700" text-anchor="middle">CHG1 LED</text>',
        f'<circle cx="{lx(28.40):.1f}" cy="{ly(-13.00):.1f}" r="{1.10*s:.1f}" fill="rgba(56,189,248,0.25)" stroke="#38bdf8" stroke-width="1.3"/>',
        f'<text x="{lx(28.40):.1f}" y="{ly(-15.50):.1f}" fill="#7dd3fc" font-size="7.6" font-weight="700" text-anchor="middle">D4 LED</text>',
        rect_cad(28.71, 39.71, -20.50, -17.70, "#020617", "#f59e0b", 1.8, rx=8),
        f'<text x="{lx(34.21):.1f}" y="{ly(-19.10)+3.0:.1f}" fill="#fbbf24" font-size="8.6" font-weight="800" text-anchor="middle">1-PC USB-C</text>',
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
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">
{common_defs()}
  <rect width="{w}" height="{h}" fill="#020617"/>
  {build_base_panel()}
  {build_empty_lid_panel()}
  <rect x="30" y="576" width="1505" height="134" rx="10" fill="#0f172a" stroke="#334155" stroke-width="1.4"/>
  <text x="50" y="598" fill="#38bdf8" font-size="12.5" font-weight="800">v7.1 OPEN-BENCH SOLDER CHEAT SHEET (ZERO FAKE POSTS · DIRECT LEG-TO-RAIL &amp; ENDCAP-ON-RAIL JOINTS · 100% IN P2 BASE)</text>
  <text x="50" y="619" fill="#fca5a5" font-size="11" font-weight="700">BAT+ Copper Rail (Y=+16.85):</text>
  <text x="235" y="619" fill="#e2e8f0" font-size="11">B1 = LiPo RED+ &amp; XIAO BAT+ (under-arch)  |  B2 = 1034 Motor M+ (Red)  |  B3 = D1-K top silver endcap (direct on rail!)  |  B4 = R1 right steel leg (90° UP)</text>
  <text x="50" y="639" fill="#cbd5e1" font-size="11" font-weight="700">GND Copper Rail (Y=+7.75):</text>
  <text x="235" y="639" fill="#e2e8f0" font-size="11">G1 = LiPo BLK- &amp; XIAO GND  |  G2 = XIAO BAT- (under-arch)  |  G3 = Q1-E steel leg (90° DOWN)  |  G4 = SW1 top-left &amp; MK1 GND  |  G5 = R2 right steel leg (90° DOWN)</text>
  <text x="50" y="659" fill="#f9a8d4" font-size="11" font-weight="700">Q1-C Leg &amp; Haptic Drive:</text>
  <text x="235" y="659" fill="#e2e8f0" font-size="11">M1 = 1034 M- wire on Q1-C open 1.8 mm bare leg  |  M2 = D1-A bottom endcap resting DIRECTLY on Q1-C leg  |  Q1-B lap-soldered flat to R3-L  |  H1 = R3-R → XIAO D10</text>
  <text x="50" y="679" fill="#7dd3fc" font-size="11" font-weight="700">Sense / Button / Mic:</text>
  <text x="235" y="679" fill="#e2e8f0" font-size="11">A0 = R1 left steel leg bent 90° DOWN into clamp (R2-L + XIAO D0 cyan)  |  S1 = SW1 bot-left → XIAO D1  |  MK1 pads-UP: L/R→GND, VDD→D5, SD→D4, WS→D3, SCK→D2</text>
  <text x="50" y="698" fill="#86efac" font-size="10.8" font-weight="700">BENCH ORDER: Pre-solder flat 30 AWG BAT+/BAT- under XIAO → Snap 2 copper rails → Seat all parts in P2 → Bend &amp; solder bare metal legs → Smoke test + test OPEN → Snap empty Lid!</text>
</svg>'''


def build_wiring_guide_html(pop_svg: str, macro_svg: str) -> str:
    pol_svg = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 265" width="920" height="265">
  <rect width="920" height="265" rx="12" fill="#0b1220" stroke="#334155" stroke-width="1.4"/>
  <rect x="14" y="14" width="286" height="237" rx="9" fill="#0f172a" stroke="#38bdf8" stroke-width="1.3"/>
  <text x="28" y="36" fill="#38bdf8" font-size="13" font-weight="800">A. Q1 — BOJACK 2N2222 (E-B-C)</text>
  <text x="28" y="53" fill="#94a3b8" font-size="11">FLAT FACE UP · 1.27 mm Bare Steel Legs RIGHT</text>
  <rect x="34" y="82" width="66" height="68" rx="6" fill="#020617" stroke="#38bdf8" stroke-width="1.8"/>
  <text x="67" y="112" fill="#f8fafc" font-size="12" font-weight="800" text-anchor="middle">2N2222</text>
  <text x="67" y="128" fill="#7dd3fc" font-size="10.5" font-weight="700" text-anchor="middle">FLAT UP</text>
  <path d="M 100 94 L 148 94" fill="none" stroke="#cbd5e1" stroke-width="4" stroke-linecap="round"/>
  <path d="M 100 116 L 148 116" fill="none" stroke="#cbd5e1" stroke-width="4" stroke-linecap="round"/>
  <path d="M 100 138 L 136 138 L 136 156" fill="none" stroke="#cbd5e1" stroke-width="4" stroke-linecap="round"/>
  <text x="156" y="98" fill="#f9a8d4" font-size="11.2" font-weight="700">C (Top) → Under D1-A!</text>
  <text x="156" y="120" fill="#fde047" font-size="11.2" font-weight="700">B (Mid) → Lap onto R3</text>
  <text x="156" y="142" fill="#e2e8f0" font-size="11.2" font-weight="700">E (Bot) → 90° to GND</text>
  <rect x="26" y="168" width="262" height="68" rx="7" fill="#172033" stroke="#f59e0b" stroke-width="1"/>
  <text x="36" y="187" fill="#fbbf24" font-size="11" font-weight="800">BENCH-VERIFIED ON YOUR 200-PACK:</text>
  <text x="36" y="204" fill="#e2e8f0" font-size="10.5">Looking at flat face (legs down) = E-B-C.</text>
  <text x="36" y="220" fill="#94a3b8" font-size="10.5">DMM Diode: Red on B → ~0.71V to E &amp; C.</text>

  <rect x="314" y="14" width="292" height="237" rx="9" fill="#0f172a" stroke="#f472b6" stroke-width="1.3"/>
  <text x="328" y="36" fill="#f9a8d4" font-size="13" font-weight="800">B. D1 (Vertical SMA) &amp; Resistors</text>
  <text x="328" y="53" fill="#94a3b8" font-size="11">Silver K stripe TOP → sits directly on BAT+ bar!</text>
  <rect x="368" y="70" width="44" height="72" rx="4" fill="#1e293b" stroke="#94a3b8" stroke-width="1.5"/>
  <rect x="370" y="74" width="40" height="16" rx="1" fill="#e2e8f0"/>
  <text x="390" y="86" fill="#0f172a" font-size="11" font-weight="900" text-anchor="middle">K</text>
  <text x="390" y="114" fill="#f8fafc" font-size="11" font-weight="800" text-anchor="middle">ES1J</text>
  <text x="390" y="135" fill="#f9a8d4" font-size="10.5" font-weight="800" text-anchor="middle">A</text>
  <text x="424" y="84" fill="#fca5a5" font-size="11" font-weight="800">← TOP K rests ON BAT+ rail</text>
  <text x="424" y="132" fill="#f9a8d4" font-size="11" font-weight="800">← BOT A rests ON Q1-C leg</text>
  <text x="424" y="108" fill="#fbbf24" font-size="10.2" font-weight="700">DMM: ~0.55V Black=K</text>
  <rect x="336" y="158" width="110" height="24" rx="10" fill="#1e40af" stroke="#60a5fa" stroke-width="1"/>
  <rect x="352" y="159" width="7" height="22" fill="#ef4444"/><rect x="374" y="159" width="7" height="22" fill="#ef4444"/>
  <rect x="396" y="159" width="7" height="22" fill="#facc15"/><rect x="424" y="159" width="6" height="22" fill="#eab308"/>
  <text x="456" y="174" fill="#e2e8f0" font-size="11" font-weight="700">R1/R2: 220 kΩ (Red-Red-Yel)</text>
  <rect x="336" y="194" width="110" height="24" rx="10" fill="#1e40af" stroke="#60a5fa" stroke-width="1"/>
  <rect x="352" y="195" width="7" height="22" fill="#f97316"/><rect x="374" y="195" width="7" height="22" fill="#f97316"/>
  <rect x="396" y="195" width="7" height="22" fill="#78350f"/><rect x="424" y="195" width="6" height="22" fill="#eab308"/>
  <text x="456" y="210" fill="#e2e8f0" font-size="11" font-weight="700">R3: 330 Ω (Org-Org-Brn)</text>
  <text x="328" y="238" fill="#94a3b8" font-size="10.5">ZERO loose posts: R1's own left leg clamps in A0.</text>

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
  <title>ArmoryClicker v7.1 — Open-Bench Build &amp; Wiring Guide</title>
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
        <div class="text-xs font-semibold uppercase tracking-wider text-sky-400">ArmoryClicker Rev v7.1 · Zero-Post Direct Leg-to-Rail Flat-Bar</div>
        <h1 class="text-xl sm:text-2xl font-extrabold mt-0.5">Open-Bench Build &amp; Wiring Manual</h1>
        <p class="text-xs sm:text-sm text-[var(--muted-foreground)] mt-1">
          63.0 × 41.0 × 12.25 mm · 100% electronics stationary in P2 Base · <strong>ZERO wires in P1 Lid</strong> · <strong>ZERO fake posts / loose scraps</strong>.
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

    <!-- 1. Full Populated Base & Empty Lid -->
    <section class="bg-[var(--card)] border border-[var(--border)] rounded-xl overflow-hidden">
      <div class="px-4 py-2.5 border-b border-[var(--border)] flex items-center justify-between gap-2">
        <h2 class="text-sm sm:text-base font-bold">1. Populated P2 Base &amp; Empty P1 Lid — Open-Bench Assembly Map</h2>
        <span class="text-xs text-emerald-400 font-semibold">Right-Handed · 1-on-1 Wetted Fillets</span>
      </div>
      <div class="svg-card p-2 bg-[#020617]" data-title="ArmoryClicker v7.1 — Populated P2 Base &amp; Empty P1 Lid">
        {pop_svg}
      </div>
      <div class="px-4 py-1.5 bg-[var(--background)]/60 border-t border-[var(--border)] text-xs text-[var(--muted-foreground)] flex justify-between">
        <span>Tap diagram to zoom full-screen</span>
        <span>Zero loose scraps: D1 bridges BAT+ bar directly onto Q1-C steel leg</span>
      </div>
    </section>

    <!-- 2. 4x Macro Close-Up of Q1 (2N2222) + D1 (SMA) + R1-R3 -->
    <section class="bg-[var(--card)] border border-[var(--border)] rounded-xl overflow-hidden">
      <div class="px-4 py-2.5 border-b border-[var(--border)] flex items-center justify-between gap-2">
        <h2 class="text-sm sm:text-base font-bold">2. 4× Macro Close-Up — Real 2N2222 Steel Legs, Vertical D1 &amp; Bus Bars</h2>
        <span class="text-xs text-sky-400 font-semibold">Exact 1.27 mm Pitch &amp; Bend Geometry</span>
      </div>
      <div class="svg-card p-2 bg-[#020617]" data-title="4× Macro Real-Metal Assembly: Q1 (2N2222) + D1 (SMA) + R1–R3">
        {macro_svg}
      </div>
      <div class="px-4 py-1.5 bg-[var(--background)]/60 border-t border-[var(--border)] text-xs text-[var(--muted-foreground)] flex justify-between">
        <span>Tap to inspect every stripped wire tip, steel bend, and solder fillet</span>
        <span>Every joint sits flat on metal before iron touches it</span>
      </div>
    </section>

    <!-- 3. Master Wire Color Legend & Power Budget -->
    <section class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-4 space-y-3">
      <h2 class="text-sm sm:text-base font-bold">3. Master Wire Color Legend &amp; Power Note</h2>
      <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2 text-xs">
        <div class="p-2.5 rounded-lg border border-[var(--border)] flex items-center gap-2.5">
          <span class="w-5 h-5 rounded bg-red-500 shrink-0 border border-white/20"></span>
          <div><div class="font-bold">RED / BLK (30 AWG FEP)</div><div class="text-[var(--muted-foreground)]">Power: BAT+ (3.7–4.2 V) &amp; GND</div></div>
        </div>
        <div class="p-2.5 rounded-lg border border-[var(--border)] flex items-center gap-2.5">
          <span class="w-5 h-5 rounded bg-amber-600 shrink-0 border border-white/20"></span>
          <div><div class="font-bold">BARE COPPER (24 AWG)</div><div class="text-[var(--muted-foreground)]">Only 2 straight snapped rails (BAT+, GND)</div></div>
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
        <strong>Power Budget:</strong> The <code>1034</code> coin motor (~75 mA @ 3.7 V, <code>&gt;= 150 ms</code> bursts) pulls off the <code>LP502030</code> <code>BAT+</code> bar via <code>Q1</code> (never off XIAO <code>3V3</code>). <code>INMP441</code> (~1.4 mA) is power-gated by <code>D5/GPIO23</code> so deep-sleep drain stays <code>~24 µA</code> (<code>&lt;0.3%/day</code>).
      </p>
    </section>

    <!-- 4. Polarity & Orientation SVG Cards -->
    <section class="bg-[var(--card)] border border-[var(--border)] rounded-xl overflow-hidden">
      <div class="px-4 py-2.5 border-b border-[var(--border)]">
        <h2 class="text-sm sm:text-base font-bold">4. Don't Wire It Backwards! — Polarity &amp; Orientation Cards</h2>
      </div>
      <div class="svg-card p-2 bg-[#0b1220]" data-title="Polarity &amp; Orientation Cards (Q1, D1, R1–R3, MK1, SW1)">
        {pol_svg}
      </div>
      <div class="px-4 py-1.5 bg-[var(--background)]/60 border-t border-[var(--border)] text-xs text-[var(--muted-foreground)] flex justify-between">
        <span>Tap card to zoom full-screen</span>
        <span>SW1 uses the 6 mm stem from Box 1 kit (NOT 5 mm!)</span>
      </div>
    </section>

    <!-- 5. Interactive Open-Bench Checklist -->
    <section class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-4 space-y-3">
      <h2 class="text-sm sm:text-base font-bold">5. Step-by-Step Open-Bench Build Checklist (Zero Lid Folding!)</h2>
      <div class="space-y-2 text-xs sm:text-sm">
        <label class="flex items-start gap-2.5 p-2.5 rounded-lg border border-[var(--border)] cursor-pointer">
          <input type="checkbox" data-step="v71-1" class="mt-0.5 accent-emerald-500" />
          <span><strong>Phase 1 — Bench Prep (Off Print):</strong> Pre-solder flat <code>30 AWG</code> FEP leads (<code>30 mm</code> RED to <code>BAT+</code>, <code>28 mm</code> BLK to <code>BAT-</code>) onto the XIAO underside pointing north. Bridge <code>L/R → GND</code> on <code>INMP441</code>. Clip the 2 right legs off a <strong><code>6 mm</code> stem</strong> switch (Box 1) and bend its 2 left legs flat. Pre-bend <code>Q1</code>'s bottom <code>E</code> leg <code>90°</code> down at <code>1.5 mm</code> (keep <code>C</code> dead straight, <code>4.2 mm</code> long; nudge <code>B</code> down slightly to meet <code>R3</code>).</span>
        </label>
        <label class="flex items-start gap-2.5 p-2.5 rounded-lg border border-[var(--border)] cursor-pointer">
          <input type="checkbox" data-step="v71-2" class="mt-0.5 accent-emerald-500" />
          <span><strong>Phase 2 — Snap 2 Bare-Copper Bus Rails into P2:</strong> Cut two <code>21 mm</code> lengths of <code>24 AWG</code> solid tinned copper (Jameco spool) and press them straight into the <code>BAT+</code> (<code>Y=+16.85</code>) and <code>GND</code> (<code>Y=+7.75</code>) snap-saddles. (No loose <code>M1</code> or <code>A0</code> scraps needed!)</span>
        </label>
        <label class="flex items-start gap-2.5 p-2.5 rounded-lg border border-[var(--border)] cursor-pointer">
          <input type="checkbox" data-step="v71-3" class="mt-0.5 accent-emerald-500" />
          <span><strong>Phase 3 — Seat Hardware Flat in P2 Base:</strong> Feed XIAO's <code>BAT+/BAT-</code> wires under the monolithic <code>+Y</code> backstop arch and tack XIAO on its 4 piers. Drop <code>1034</code> motor in center pocket (leads right), <code>INMP441</code> pads-UP in south-right cup (<code>GND</code> top-left), <code>SW1</code> upright in cradle, and <code>Q1</code> flat UP in its cradle (legs pointing right: <code>C</code> straight out, <code>E</code> resting directly on <code>GND</code> rail).</span>
        </label>
        <label class="flex items-start gap-2.5 p-2.5 rounded-lg border border-[var(--border)] cursor-pointer">
          <input type="checkbox" data-step="v71-4" class="mt-0.5 accent-emerald-500" />
          <span><strong>Phase 4 — Direct Leg-to-Rail &amp; Vertical D1 Soldering (See 4× Macro!):</strong> Solder <code>Q1-E → G3</code> on <code>GND</code> rail. Drop vertical <code>D1</code> (silver <code>K</code> stripe TOP) between its W/E rails so <code>K</code> rests on <code>BAT+</code> rail and <code>A</code> rests right on top of <code>Q1-C</code>'s straight steel leg — solder <code>B3 (D1-K)</code> and <code>M2 (D1-A on Q1-C)</code>. Solder <code>1034 M+ → B2</code> and <code>1034 M- → M1</code> (the open <code>1.8 mm</code> span of <code>Q1-C</code> left of <code>D1</code>).</span>
        </label>
        <label class="flex items-start gap-2.5 p-2.5 rounded-lg border border-[var(--border)] cursor-pointer">
          <input type="checkbox" data-step="v71-5" class="mt-0.5 accent-emerald-500" />
          <span><strong>Phase 5 — Flat Resistors (Zero Crossings!) &amp; Short Signal Wires:</strong> Drop <code>R1 (220 kΩ)</code> (bend right leg <code>90°</code> UP onto <code>BAT+</code> at <code>B4</code>; bend left leg <code>90°</code> DOWN into the <code>A0</code> snap-clamp), <code>R2 (220 kΩ)</code> (left leg onto <code>R1</code>'s clamped <code>A0</code> leg, right leg <code>90°</code> DOWN onto <code>GND</code> at <code>G5</code>), and <code>R3 (330 Ω)</code> (left leg lap-soldered flat to <code>Q1-B</code>, right leg to <code>XIAO D10</code> yellow at <code>H1</code>). Run <code>D0 → A0-2</code>, <code>D1 → S1</code>, <code>SW1-G → G4</code>, <code>XIAO GND → G1</code>, and 4 short <code>28 AWG</code> enamel mic leads (<code>D5/D4/D3/D2</code>) + <code>MK1 GND → G4</code>.</span>
        </label>
        <label class="flex items-start gap-2.5 p-2.5 rounded-lg border border-[var(--border)] cursor-pointer">
          <input type="checkbox" data-step="v71-6" class="mt-0.5 accent-emerald-500" />
          <span><strong>Phase 6 — Mandatory 3-Point Smoke Test (Before LiPo &amp; USB):</strong> (1) DMM Ohms <code>BAT+</code> to <code>GND</code> &gt; <code>100 kΩ</code>. (2) DMM Diode: Black on <code>BAT+</code> rail, Red on <code>Q1-C (M1)</code> reads <code>~0.55 V</code> (reverse = OL). (3) DMM Continuity across <code>XIAO D1</code> and <code>GND</code> = OL at rest, <code>&lt; 2 Ω</code> clicking <code>SW1</code>. Drop in <code>LP502030</code> and solder <code>LiPo+ → B1</code>, <code>LiPo- → G1</code>.</span>
        </label>
        <label class="flex items-start gap-2.5 p-2.5 rounded-lg border border-[var(--border)] cursor-pointer">
          <input type="checkbox" data-step="v71-7" class="mt-0.5 accent-emerald-500" />
          <span><strong>Phase 7 — Live Open-Bench Test &amp; Snap Empty Lid:</strong> With P1 Lid STILL OFF, plug in USB-C (confirm zero XIAO movement against solid Base backstop), verify Wi-Fi / voice clip / <code>150 ms</code> haptic buzz live, then snap empty <code>P1</code> Lid straight down until side beads click!</span>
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
    const KEY = "armoryclicker.v71.guide.v1";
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
    macro_svg = build_discrete_macro_svg()

    pop_svg_p = os.path.join(ARTIFACT_DIR, "v71_populated_bench.svg")
    pop_png_p = os.path.join(ARTIFACT_DIR, "v71_populated_bench.png")
    mac_svg_p = os.path.join(ARTIFACT_DIR, "v71_discrete_macro.svg")
    mac_png_p = os.path.join(ARTIFACT_DIR, "v71_discrete_macro.png")
    guide_p = os.path.join(ARTIFACT_DIR, "armoryclicker_v7_wiring_guide.html")

    with open(pop_svg_p, "w", encoding="utf-8") as f:
        f.write(pop_svg)
    with open(mac_svg_p, "w", encoding="utf-8") as f:
        f.write(macro_svg)
    with open(guide_p, "w", encoding="utf-8") as f:
        f.write(build_wiring_guide_html(pop_svg, macro_svg))

    with sync_playwright() as p:
        b = p.chromium.launch()
        pg1 = b.new_page(viewport={"width": 1565, "height": 725}, device_scale_factor=2)
        pg1.set_content(f'<html><body style="margin:0;background:#020617">{pop_svg}</body></html>')
        pg1.screenshot(path=pop_png_p, full_page=True)

        pg2 = b.new_page(viewport={"width": 1140, "height": 620}, device_scale_factor=2)
        pg2.set_content(f'<html><body style="margin:0;background:#020617">{macro_svg}</body></html>')
        pg2.screenshot(path=mac_png_p, full_page=True)
        b.close()

    print(f"Wrote v7.1 Populated Bench + 4x Macro + Guide:\n  {pop_png_p}\n  {mac_png_p}\n  {guide_p}")


if __name__ == "__main__":
    main()
