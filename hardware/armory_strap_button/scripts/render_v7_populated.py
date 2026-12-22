"""
render_v7_populated.py
Generates realistic, true-to-scale hardware assembly artwork for ArmoryClicker v7.5.8
(NO cartoon lines — real metallic bare tinned-steel component legs with needle-nose bends,
stripped bare-copper wire tips emerging from insulation jackets, real wetted silver solder
fillets, D-shaped TO-92 BOJACK 2N2222 body, and folded-endcap vertical SMA D1 bridging
R1's wrapped BAT+ rail straight onto Q1's continuous Collector leg!).

Outputs:
  1. <artifact_dir>/v758_populated_bench.svg & .png   (Full P2 Base + P1 Empty Lid + Cheat Sheet)
  2. <artifact_dir>/v758_discrete_macro.svg & .png    (4x Macro Close-Up of Q1 2N2222 + D1 + R1-R3 + Bus Bars + SW1-G Barrier)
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
        f'<path data-metal-lead="1" d="{d}" fill="none" stroke="#94a3b8" stroke-width="{width:.1f}" stroke-linecap="round" stroke-linejoin="round"/>'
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
    showing EXACT v7.5.4 midsection body-cradle nubs, wide-open solder bays, solid SW1-G insulating
    barrier, steel leads, stripped tips, and real wetted solder fillets."""
    w, h = 1140, 650
    s = 30.5
    ox = (w - (59.8 - 36.2) * s) / 2 - 36.2 * s
    oy = 84 + 17.6 * s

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
        f'<defs><clipPath id="macroClip"><rect x="{mx(36.2):.1f}" y="{my(17.5):.1f}" width="{(59.8-36.2)*s:.1f}" height="{(17.5-2.6)*s:.1f}" rx="8"/></clipPath></defs>',
        f'<rect width="{w}" height="{h}" fill="#020617"/>',
        f'<text x="{w/2:.1f}" y="28" fill="#f8fafc" font-size="17.5" font-weight="800" text-anchor="middle">'
        f'ArmoryClicker v7.5.8 — 4× MACRO ASSEMBLY: MIDSECTION NUBS, OPEN SOLDER BAYS &amp; SW1-G BARRIER</text>',
        f'<text x="{w/2:.1f}" y="48" fill="#94a3b8" font-size="11.8" text-anchor="middle">'
        f'Short 1.15 mm Midsection Nubs Hold Every Part While Keeping All Joints 2.0–2.7 mm Open · BAT+ 1.00 mm Clear of Snap Tongue</text>',
        # Base PETG solid floor
        rcad(36.2, 59.8, 2.6, 17.5, "#0a1622", "#334155", 1.8, rx=8),
        # 1034 motor right edge peeking in on far left (pocket R=5.30 -> X<=36.50)
        f'<circle cx="{mx(31.20):.1f}" cy="{my(11.20):.1f}" r="{5.3*s:.1f}" fill="#334155" stroke="#94a3b8" stroke-width="2" clip-path="url(#macroClip)"/>',
        # Neighboring XIAO backstop (exact v7.5.4 Y=2.625..3.825) & SW1 cradle context (N wall Y=5.965..7.165, E wall X=54.365..55.865)
        rcad(36.20, 44.45, 2.625, 3.825, "#1e293b", "#64748b", 1.5, rx=2),
        f'<text x="{mx(40.3):.1f}" y="{my(3.225)+3.5:.1f}" fill="#94a3b8" font-size="8.5" font-weight="700" text-anchor="middle">XIAO BACKSTOP (GROUNDED)</text>',
        rcad(48.035, 55.865, 5.965, 7.165, "#1e293b", "#64748b", 1.5, rx=2),
        f'<text x="{mx(51.95):.1f}" y="{my(6.565)+3.5:.1f}" fill="#94a3b8" font-size="8.5" font-weight="700" text-anchor="middle">SW1 NORTH WALL</text>',
        # SW1 top-left corner + top-left GND leg (real 4.50 mm pitch -> Y=+5.05) + east leg-knee relief peeking into macro
        rcad(48.175, 54.225, 2.60, 5.825, "#1f2937", "#64748b", 1.2, rx=2),
        rcad(54.365, 55.865, 2.60, 5.965, "#1e293b", "#64748b", 1.2, rx=1),
        rcad(54.225, 54.965, 4.15, 5.95, "#0a1622", "#38bdf8", 1.0, rx=1, dash="3,2"),
        f'<text x="{mx(51.20):.1f}" y="{my(4.20):.1f}" fill="#94a3b8" font-size="10.0" font-weight="800" text-anchor="middle">SW1 BODY</text>',
        bare_steel_leg(f"M {mx(48.18):.1f} {my(5.05):.1f} L {mx(47.00):.1f} {my(5.05):.1f}", width=6.5),
        f'<text x="{mx(47.60):.1f}" y="{my(4.45):.1f}" fill="#e2e8f0" font-size="8.5" font-weight="800" text-anchor="middle">SW1-G</text>',

        # v7.5.4 STOUT 1.15 mm MIDSECTION BODY-CRADLE NUBS (exact CAD coords!)
        rcad(36.85, 37.80,  9.20, 13.75, "#173753", "#38bdf8", 1.5, rx=2),  # Q1-W
        rcad(38.80, 42.10, 14.15, 15.10, "#173753", "#38bdf8", 1.5, rx=2),  # Q1-N
        rcad(38.60, 40.80,  7.85,  8.80, "#173753", "#38bdf8", 1.5, rx=2),  # Q1-S
        rcad(44.70, 45.65, 13.70, 15.50, "#173753", "#38bdf8", 1.5, rx=2),  # D1-W
        rcad(48.95, 49.90, 13.70, 15.50, "#173753", "#38bdf8", 1.5, rx=2),  # D1-E
        rcad(52.80, 55.40, 16.95, 17.50, "#173753", "#38bdf8", 1.5, rx=2),  # BAT+ north keeper
        rcad(52.60, 55.60, 15.15, 16.05, "#173753", "#38bdf8", 1.5, rx=2),  # R1-N / BAT+ south
        rcad(52.60, 55.60, 11.60, 12.50, "#173753", "#38bdf8", 1.5, rx=2),  # R1/R2 divider
        rcad(52.60, 55.60,  8.05,  8.95, "#173753", "#38bdf8", 1.5, rx=2),  # R2-S / GND keeper
        rcad(39.20, 42.40,  6.475, 7.375, "#173753", "#38bdf8", 1.5, rx=2), # R3-N
        # Solid 1.00 x 1.50 mm PETG insulating barrier isolating R3-R from SW1 top-left GND leg!
        rcad(45.40, 46.40,  3.825, 6.20, "#4c1d95", "#c084fc", 1.8, rx=2),
        f'<text x="{mx(45.90):.1f}" y="{my(5.02):.1f}" fill="#f3e8ff" font-size="7.4" font-weight="900" text-anchor="middle" transform="rotate(-90 {mx(45.90):.1f} {my(5.02):.1f})">INSUL. WALL</text>',
        f'<text x="{mx(59.15):.1f}" y="{my(12.20):.1f}" fill="#38bdf8" font-size="8.4" font-weight="800" text-anchor="middle" transform="rotate(-90 {mx(59.15):.1f} {my(12.20):.1f})">1.15 mm MIDSECTION NUBS</text>',

        # =====================================================================
        # CONTINUOUS UNCLIPPED R1 (BAT+ @ Y=16.50) & R2 (GND @ Y=7.60) LEGS!
        # =====================================================================
        bare_steel_leg(
            f"M {mx(57.2):.1f} {my(13.825):.1f} L {mx(58.1):.1f} {my(13.825):.1f} "
            f"Q {mx(58.5):.1f} {my(13.825):.1f} {mx(58.5):.1f} {my(14.25):.1f} "
            f"L {mx(58.5):.1f} {my(16.10):.1f} Q {mx(58.5):.1f} {my(16.50):.1f} {mx(58.1):.1f} {my(16.50):.1f} "
            f"L {mx(40.6):.1f} {my(16.50):.1f}",
            width=8.5,
        ),
        f'<text x="{mx(54.1):.1f}" y="{my(17.80):.1f}" fill="#fca5a5" font-size="9.5" font-weight="800" text-anchor="middle">BAT+ RAIL (Y=16.50 · 1.0 mm CLEAR OF SNAP)</text>',

        bare_steel_leg(
            f"M {mx(57.2):.1f} {my(10.275):.1f} L {mx(58.1):.1f} {my(10.275):.1f} "
            f"Q {mx(58.5):.1f} {my(10.275):.1f} {mx(58.5):.1f} {my(9.85):.1f} "
            f"L {mx(58.5):.1f} {my(8.00):.1f} Q {mx(58.5):.1f} {my(7.60):.1f} {mx(58.1):.1f} {my(7.60):.1f} "
            f"L {mx(41.1):.1f} {my(7.60):.1f}",
            width=8.5,
        ),
        f'<rect x="{mx(51.1):.1f}" y="{my(7.60)-7.5:.1f}" width="{6.2*s:.1f}" height="15" rx="3" fill="#020617" stroke="#64748b" stroke-width="0.8" opacity="0.95"/>',
        f'<text x="{mx(54.2):.1f}" y="{my(7.60)+3.2:.1f}" fill="#e2e8f0" font-size="8.8" font-weight="800" text-anchor="middle">GND RAIL = R2 LEG (Y=7.60)</text>',

        # Q1 bare metallic steel legs (1.27 mm pitch @ Y=12.75, 11.48, 10.21)
        bare_steel_leg(f"M {mx(42.95):.1f} {my(12.75):.1f} L {mx(48.35):.1f} {my(12.75):.1f}", width=7.0),
        bare_steel_leg(f"M {mx(42.95):.1f} {my(11.48):.1f} L {mx(46.20):.1f} {my(11.48):.1f}", width=7.0),
        bare_steel_leg(f"M {mx(42.95):.1f} {my(10.21):.1f} L {mx(44.10):.1f} {my(10.21):.1f} Q {mx(44.50):.1f} {my(10.21):.1f} {mx(44.50):.1f} {my(9.80):.1f} L {mx(44.50):.1f} {my(7.45):.1f}", width=7.0),

        # R1 LEFT leg -> 90° DOWN in wide-open 2.70 mm A0 bay (X=50.35) onto R2 LEFT leg; R3 legs
        bare_steel_leg(f"M {mx(51.00):.1f} {my(13.825):.1f} L {mx(50.60):.1f} {my(13.825):.1f} Q {mx(50.35):.1f} {my(13.825):.1f} {mx(50.35):.1f} {my(13.45):.1f} L {mx(50.35):.1f} {my(9.95):.1f}", width=6.5),
        bare_steel_leg(f"M {mx(51.00):.1f} {my(10.275):.1f} L {mx(49.95):.1f} {my(10.275):.1f}", width=6.5),
        bare_steel_leg(f"M {mx(38.10):.1f} {my(5.15):.1f} L {mx(37.15):.1f} {my(5.15):.1f}", width=6.5),
        bare_steel_leg(f"M {mx(44.30):.1f} {my(5.15):.1f} L {mx(45.10):.1f} {my(5.15):.1f}", width=6.5),

        # Insulated hookup wires w/ exposed tinned tips
        insulated_wire(f"M {mx(36.4):.1f} {my(16.4):.1f} L {mx(40.4):.1f} {my(16.50):.1f}", "#ef4444",
                       tip_d=f"M {mx(40.4):.1f} {my(16.50):.1f} L {mx(41.2):.1f} {my(16.50):.1f}", width=7.5),
        insulated_wire(f"M {mx(36.5):.1f} {my(15.2):.1f} C {mx(39.0):.1f} {my(15.6):.1f}, {mx(42.0):.1f} {my(15.9):.1f}, {mx(43.4):.1f} {my(16.25):.1f}", "#ef4444",
                       tip_d=f"M {mx(43.4):.1f} {my(16.25):.1f} L {mx(44.0):.1f} {my(16.50):.1f}", width=7.0),
        insulated_wire(f"M {mx(36.5):.1f} {my(14.0):.1f} C {mx(39.5):.1f} {my(14.4):.1f}, {mx(43.5):.1f} {my(13.9):.1f}, {mx(44.0):.1f} {my(13.20):.1f}", "#ec4899",
                       tip_d=f"M {mx(44.0):.1f} {my(13.20):.1f} L {mx(44.1):.1f} {my(12.75):.1f}", width=7.0),
        insulated_wire(f"M {mx(48.8):.1f} {my(2.8):.1f} C {mx(49.2):.1f} {my(6.8):.1f}, {mx(49.9):.1f} {my(9.1):.1f}, {mx(50.2):.1f} {my(9.8):.1f}", "#22d3ee",
                       tip_d=f"M {mx(50.2):.1f} {my(9.8):.1f} L {mx(50.35):.1f} {my(10.275):.1f}", width=6.0),
        # SW1-G -> G4 grey jumper cleanly east of purple insulating wall
        insulated_wire(f"M {mx(47.00):.1f} {my(5.05):.1f} C {mx(47.00):.1f} {my(6.60):.1f}, {mx(47.80):.1f} {my(7.25):.1f}, {mx(48.10):.1f} {my(7.45):.1f}", "#cbd5e1",
                       tip_d=f"M {mx(48.10):.1f} {my(7.45):.1f} L {mx(48.20):.1f} {my(7.60):.1f}", width=6.0),
        # R3 left -> XIAO D10 yellow; R3 right (left of purple barrier!) -> Q1-B short 9 mm insulated yellow bridge hopping cleanly over GND rail!
        insulated_wire(f"M {mx(36.3):.1f} {my(4.6):.1f} L {mx(36.9):.1f} {my(5.10):.1f}", "#facc15",
                       tip_d=f"M {mx(36.9):.1f} {my(5.10):.1f} L {mx(37.4):.1f} {my(5.15):.1f}", width=6.0),
        insulated_wire(f"M {mx(44.95):.1f} {my(5.40):.1f} C {mx(45.50):.1f} {my(7.80):.1f}, {mx(46.60):.1f} {my(10.30):.1f}, {mx(46.10):.1f} {my(11.20):.1f}", "#facc15",
                       tip_d=f"M {mx(46.10):.1f} {my(11.20):.1f} L {mx(45.70):.1f} {my(11.48):.1f}", width=6.0),

        # Real physical component bodies seated inside generous v7.5.4 midsection cradles
        draw_to92_flat(mx(38.05), mx(42.95), my(13.93), my(9.03), scale_lbl=2.2),
        draw_sma_vertical(mx(45.95), mx(48.65), my(17.10), my(12.15), scale_lbl=2.0),
        axial_resistor(mx(54.10), my(13.825), 198, 60, "#1e40af", ["#ef4444", "#ef4444", "#facc15", "#eab308"], "R1 220 kΩ", font_sz=12.0),
        axial_resistor(mx(54.10), my(10.275), 198, 60, "#1e40af", ["#ef4444", "#ef4444", "#facc15", "#eab308"], "R2 220 kΩ", font_sz=12.0),
        axial_resistor(mx(41.20), my( 5.15),  192, 58, "#1e40af", ["#f97316", "#f97316", "#78350f", "#eab308"], "R3 330 Ω", font_sz=11.5),

        # Real wetted solder fillets
        solder_fillet(mx(41.2), my(16.50), rx=11, ry=8, label="B1 LiPo+", dx=-6, dy=-15, bg="#7f1d1d", fg="#fca5a5"),
        solder_fillet(mx(44.0), my(16.50), rx=11, ry=8, label="B2 Mot+", dx=0, dy=-15, bg="#7f1d1d", fg="#fca5a5"),
        solder_fillet(mx(47.30), my(16.50), rx=14, ry=8, label="B3 D1-K", dx=6, dy=-15, bg="#7f1d1d", fg="#fca5a5"),
        solder_fillet(mx(44.1), my(12.75), rx=10, ry=8, label="M1: Mot-", dx=-4, dy=-26, anchor="end", bg="#701a75", fg="#f9a8d4"),
        solder_fillet(mx(47.30), my(12.75), rx=14, ry=8, label="M2: D1-A", dx=0, dy=19, bg="#701a75", fg="#f9a8d4"),
        solder_fillet(mx(45.70), my(11.48), rx=11, ry=8, label="Q1-B ← R3", dx=-10, dy=-15, anchor="end", bg="#713f12", fg="#fde047"),
        solder_fillet(mx(44.50), my(7.60), rx=11, ry=8, label="G3: Q1-E", dx=-8, dy=-16, anchor="end", bg="#1e293b", fg="#e2e8f0"),
        solder_fillet(mx(48.20), my(7.60), rx=10, ry=8, label="G4: SW1/MK1", dx=10, dy=-15, anchor="start", bg="#1e293b", fg="#e2e8f0"),
        solder_fillet(mx(50.35), my(10.275), rx=10, ry=8, label="A0: R1/R2+D0", dx=10, dy=-16, anchor="start", bg="#083344", fg="#22d3ee"),
        solder_fillet(mx(37.40), my(5.15), rx=10, ry=8, label="H1: D10", dx=4, dy=-16, anchor="start", bg="#713f12", fg="#fde047"),
        solder_fillet(mx(44.95), my(5.15), rx=9, ry=7, label="R3-R hop", dx=-12, dy=20, anchor="end", bg="#713f12", fg="#fde047"),

        f'<text x="{mx(42.65):.1f}" y="{my(12.75)+3.5:.1f}" fill="#f9a8d4" font-size="10.5" font-weight="900" text-anchor="end">C</text>',
        f'<text x="{mx(42.65):.1f}" y="{my(11.48)+3.5:.1f}" fill="#fde047" font-size="10.5" font-weight="900" text-anchor="end">B</text>',
        f'<text x="{mx(42.65):.1f}" y="{my(10.21)+3.5:.1f}" fill="#e2e8f0" font-size="10.5" font-weight="900" text-anchor="end">E</text>',

        f'<rect x="44" y="574" width="1052" height="62" rx="8" fill="#0f172a" stroke="#334155" stroke-width="1.3"/>',
        f'<text x="62" y="596" fill="#38bdf8" font-size="11.8" font-weight="800">v7.5.8 MIDSECTION BODY NUBS + OPEN SOLDER BAYS (ZERO IRON BLOCKING · SOLID R3 / SW1-G INSULATING BARRIER):</text>',
        f'<text x="62" y="615" fill="#e2e8f0" font-size="11">1) Short 1.15 mm nubs center Q1 (5.35×5.35), D1 (3.30 mm, 3.75 mm span), and R1–R3 (2.65 mm) while leaving 2.0–2.7 mm open iron access at every joint (B1–B3, G1–G4, M1–M2, A0).</text>',
        f'<text x="62" y="630" fill="#e2e8f0" font-size="11">2) Purple 1.00 × 1.50 mm PETG barrier walls R3-R cleanly off from SW1 top-left GND leg (Y=5.05); R3-R hops over GND to Q1-B via a short 9 mm insulated yellow FEP wire.</text>',
        '</svg>',
    ]
    return "\n".join(out)


# =============================================================================
# 2. FULL P2 BASE + P1 EMPTY LID POPULATED BENCH SHEET (UPDATED TO v7.1)
# =============================================================================
def build_base_panel(ox=108, oy=318, s=10.6):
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
        f'P2 BASE — POPULATED OPEN-BENCH VIEW (v7.5.8 +X SHORT-SIDE MIC &amp; 5.41 mm DIAGONAL ARMS)</text>',
        f'<text x="{ox + 31.5*s:.1f}" y="44" fill="#94a3b8" font-size="11.2" text-anchor="middle">'
        f'90° Spun +X Open Mic Trench · Straight Belly-to-Foot Arms (16.5 mm² Root, R=2.5 mm Foot) · R3/SW1-G Barrier</text>',
        # v7.5.7 Clipped-Corner Unbroken Polar Strap Wings (7.10 mm each side: 4.30 mm open slot + 2.80 mm solid bar!)
        rect_cad(-7.10, 0.80, -20.50, 20.50, "#0b2431", "#38bdf8", 1.8, rx=22),
        rect_cad(-4.30, 0.00, -16.30, 16.30, "#020617", "#38bdf8", 1.3, rx=4, dash="4,3"),
        rect_cad(ENC_L - 0.80, ENC_L + 7.10, -20.50, 20.50, "#0b2431", "#38bdf8", 1.8, rx=22),
        rect_cad(ENC_L, ENC_L + 4.30, -16.30, 16.30, "#020617", "#38bdf8", 1.3, rx=4, dash="4,3"),
        rect_cad(0, ENC_L, -20.50, 20.50, "#0f2e3d", "#38bdf8", 2.4, rx=26),
        rect_cad(1.90, 61.10, -14.50, 18.80, "#133a4c", "#0284c7", 1.0, rx=14, op=0.70),
        rect_cad(3.20, 59.80, -18.60, 17.50, "#0a1622", "#334155", 1.4, rx=10),
        f'<text x="{bx(-2.15):.1f}" y="{by(0.0):.1f}" fill="#7dd3fc" font-size="7.2" font-weight="800" text-anchor="middle" transform="rotate(-90 {bx(-2.15):.1f} {by(0.0):.1f})">5.41mm DIAG CLIP SLOT</text>',
        f'<text x="{bx(ENC_L + 2.15):.1f}" y="{by(0.0):.1f}" fill="#7dd3fc" font-size="7.2" font-weight="800" text-anchor="middle" transform="rotate(90 {bx(ENC_L + 2.15):.1f} {by(0.0):.1f})">5.41mm DIAG CLIP SLOT</text>',
        rect_cad(23.75, 25.00, -18.60, 12.00, "#115e59", "#5eead4", 1.1, rx=1),
        rect_cad(23.75, 31.20, 2.625, 3.825, "#115e59", "#5eead4", 1.2, rx=1),
        rect_cad(37.20, 44.45, 2.625, 3.825, "#115e59", "#5eead4", 1.2, rx=1),
        rect_cad(31.20, 37.20, 2.625, 3.825, "#0d3b38", "#2dd4bf", 1.0, rx=1, dash="3,2"),
        f'<rect x="{bx(31.0):.1f}" y="{by(3.75):.1f}" width="{6.4*s:.1f}" height="10.5" rx="2.5" fill="#042f2e" stroke="#2dd4bf" stroke-width="0.7"/>',
        f'<text x="{bx(34.20):.1f}" y="{by(3.225)+3.0:.1f}" fill="#5eead4" font-size="6.4" font-weight="800" text-anchor="middle">WALL + ARCH</text>',
        rect_cad(43.20, 44.45, -18.60, 3.825, "#115e59", "#2dd4bf", 0.9, rx=1, op=0.85),
        rect_cad(51.80, 63.00, -10.80, -8.40, "rgba(167,139,250,0.18)", "#a78bfa", 1.2, rx=2, dash="4,3"),
        f'<text x="{bx(61.40):.1f}" y="{by(-9.60):.1f}" fill="#c4b5fd" font-size="6.8" font-weight="800" text-anchor="middle" transform="rotate(90 {bx(61.40):.1f} {by(-9.60):.1f})">+X MIC</text>',
        rect_cad(28.71, 39.71, -20.50, -18.60, "#020617", "#f59e0b", 1.8, rx=8),
        f'<text x="{bx(34.21):.1f}" y="{by(-19.55)+3.0:.1f}" fill="#fbbf24" font-size="8.2" font-weight="800" text-anchor="middle">USB-C (-Y)</text>',
    ]

    # 1. LiPo
    out.append(rect_cad(3.55, 23.55, -17.10, 13.65, "#475569", "#94a3b8", 1.6, rx=8))
    out.append(rect_cad(4.10, 23.00, -16.50, 12.60, "#64748b", "#cbd5e1", 0.8, rx=6))
    out.append(rect_cad(4.20, 22.90, 12.10, 13.55, "#b45309", "#fbbf24", 1.0, rx=2))
    out.append(f'<text x="{bx(13.55):.1f}" y="{by(-1.0):.1f}" fill="#f8fafc" font-size="11.5" font-weight="800" text-anchor="middle">LP502030</text>')
    out.append(f'<text x="{bx(13.55):.1f}" y="{by(-3.2):.1f}" fill="#e2e8f0" font-size="8.8" text-anchor="middle">250 mAh LiPo</text>')
    out.append(f'<text x="{bx(13.55):.1f}" y="{by(-5.2):.1f}" fill="#cbd5e1" font-size="7.8" text-anchor="middle">4.76 mm · ZERO OVERLAY</text>')
    out.append(f'<text x="{bx(13.55):.1f}" y="{by(12.82)+2.5:.1f}" fill="#fef3c7" font-size="7.0" font-weight="800" text-anchor="middle">KAPTON PCM</text>')

    # 2. XIAO ESP32-C6 (exact CAD bbox X=25.32..43.10, Y=-18.45..+2.505!)
    out.append(rect_cad(25.32, 43.10, -18.45, 2.505, "#0f2e24", "#34d399", 1.8, rx=6))
    out.append(rect_cad(29.74, 38.68, -18.65, -11.55, "#94a3b8", "#e2e8f0", 1.2, rx=4))
    out.append(f'<text x="{bx(34.21):.1f}" y="{by(-15.10)+3:.1f}" fill="#0f172a" font-size="7.5" font-weight="800" text-anchor="middle">USB-C</text>')
    out.append(rect_cad(29.20, 39.20, -10.25, -1.25, "#64748b", "#cbd5e1", 1.2, rx=3))
    out.append(f'<text x="{bx(34.21):.1f}" y="{by(-5.05):.1f}" fill="#f8fafc" font-size="8.4" font-weight="800" text-anchor="middle">ESP32-C6</text>')
    out.append(f'<text x="{bx(34.21):.1f}" y="{by(-7.05):.1f}" fill="#e2e8f0" font-size="7.0" text-anchor="middle">RF SHIELD (2.05mm clr)</text>')
    out.append(rect_cad(35.30, 36.70, -0.85, 0.75, "rgba(250,204,21,0.22)", "#facc15", 0.9, rx=2, dash="2,2"))
    out.append(rect_cad(32.80, 34.20, -0.85, 0.75, "rgba(203,213,225,0.22)", "#cbd5e1", 0.9, rx=2, dash="2,2"))
    out.append(f'<text x="{bx(36.30):.1f}" y="{by(1.60):.1f}" fill="#fca5a5" font-size="6.8" font-weight="800" text-anchor="start">B+(bot)</text>')
    out.append(f'<text x="{bx(32.50):.1f}" y="{by(1.60):.1f}" fill="#cbd5e1" font-size="6.8" font-weight="800" text-anchor="end">B-(bot)</text>')

    right_pins = [
        ("D0", -15.53, "#22d3ee"), ("D1", -12.98, "#3b82f6"), ("D2", -10.45, "#a78bfa"),
        ("D3", -7.91, "#fb923c"), ("D4", -5.37, "#34d399"), ("D5", -2.83, "#ef4444"), ("D6", -0.28, "#64748b")
    ]
    left_pins = [
        ("5V", -15.53, "#64748b"), ("GND", -12.98, "#e2e8f0"), ("3V3", -10.45, "#64748b"),
        ("D10", -7.91, "#facc15"), ("D9", -5.37, "#64748b"), ("D8", -2.83, "#64748b"), ("D7", -0.28, "#64748b")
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

    # 4. INMP441 Pads-Up (Z=6.15 pad-clear shelf, clean W & SE wire exits)
    mkx, mky = bx(51.80), by(-9.60)
    out.append(f'<circle cx="{mkx:.1f}" cy="{mky:.1f}" r="{8.40*s:.1f}" fill="#115e59" stroke="#5eead4" stroke-width="1.3"/>')
    out.append(f'<circle cx="{mkx:.1f}" cy="{mky:.1f}" r="{7.00*s:.1f}" fill="#3b0764" stroke="#c084fc" stroke-width="1.7"/>')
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

    # 5. SW1 Upright Stationary (6 mm stem, 1.20 mm N/S + 1.50 mm E walls w/ twin 0.60 mm east knee reliefs, real 4.50 mm pitch legs!)
    out.append(rect_cad(48.035, 55.865, -1.565, 7.165, "#115e59", "#5eead4", 1.2, rx=3))
    out.append(rect_cad(48.175, 54.225, -0.225, 5.825, "#1f2937", "#94a3b8", 1.4, rx=3))
    out.append(rect_cad(54.225, 54.965, 4.15, 5.95, "#0a1622", "#5eead4", 0.7, rx=1))
    out.append(rect_cad(54.225, 54.965, -0.35, 1.45, "#0a1622", "#5eead4", 0.7, rx=1))
    out.append(rect_cad(48.70, 53.70, 0.30, 5.30, "#334155", "#cbd5e1", 0.9, rx=2))
    out.append(f'<circle cx="{bx(51.20):.1f}" cy="{by(2.80):.1f}" r="14" fill="#0f172a" stroke="#38bdf8" stroke-width="1.6"/>')
    out.append(f'<text x="{bx(51.20):.1f}" y="{by(2.80)+2.8:.1f}" fill="#f8fafc" font-size="8.0" font-weight="800" text-anchor="middle">SW1</text>')
    sw_g_x, sw_g_y = bx(47.00), by(5.05)
    sw_d_x, sw_d_y = bx(47.00), by(0.55)
    out.append(bare_steel_leg(f"M {bx(48.175):.1f} {by(5.05):.1f} L {sw_g_x:.1f} {sw_g_y:.1f}", width=3.0))
    out.append(bare_steel_leg(f"M {bx(48.175):.1f} {by(0.55):.1f} L {sw_d_x:.1f} {sw_d_y:.1f}", width=3.0))
    out.append(f'<text x="{bx(48.35):.1f}" y="{sw_g_y+2.5:.1f}" fill="#e2e8f0" font-size="6.8" font-weight="800" text-anchor="start">G</text>')
    out.append(f'<text x="{bx(48.35):.1f}" y="{sw_d_y+2.5:.1f}" fill="#93c5fd" font-size="6.8" font-weight="800" text-anchor="start">D1</text>')

    # 6. v7.5.4 STOUT 1.15 mm MIDSECTION BODY-CRADLE NUBS + PURPLE SW1-G INSULATING BARRIER!
    for _gx0, _gx1, _gy0, _gy1 in (
        (36.85, 37.80,  9.20, 13.75),
        (38.80, 42.10, 14.15, 15.10),
        (38.60, 40.80,  7.85,  8.80),
        (44.70, 45.65, 13.70, 15.50),
        (48.95, 49.90, 13.70, 15.50),
        (52.80, 55.40, 16.95, 17.50),
        (52.60, 55.60, 15.15, 16.05),
        (52.60, 55.60, 11.60, 12.50),
        (52.60, 55.60,  8.05,  8.95),
        (39.20, 42.40,  6.475, 7.375),
    ):
        out.append(rect_cad(_gx0, _gx1, _gy0, _gy1, "#173753", "#38bdf8", 1.0, rx=1.5, op=0.95))
    # Purple insulating barrier separating R3-R from SW1 top-left GND leg
    out.append(rect_cad(45.40, 46.40, 3.825, 6.20, "#4c1d95", "#c084fc", 1.2, rx=1.5, op=0.98))
    out.append(f'<text x="{bx(54.10):.1f}" y="{by(17.75):.1f}" fill="#fca5a5" font-size="7.2" font-weight="800" text-anchor="middle">BAT+ RAIL (Y=16.5)</text>')
    out.append(f'<text x="{bx(54.10):.1f}" y="{by(6.30):.1f}" fill="#e2e8f0" font-size="7.2" font-weight="800" text-anchor="middle">GND RAIL (Y=7.6)</text>')

    # 7. CONTINUOUS WRAPPED R1/R2 STEEL RAILS + Q1 & R3 REAL STEEL LEGS
    out.append(bare_steel_leg(f"M {bx(57.2)} {by(13.825)} L {bx(58.5)} {by(13.825)} L {bx(58.5)} {by(16.50)} L {bx(40.6)} {by(16.50)}", width=3.2))
    out.append(bare_steel_leg(f"M {bx(57.2)} {by(10.275)} L {bx(58.5)} {by(10.275)} L {bx(58.5)} {by(7.60)} L {bx(41.1)} {by(7.60)}", width=3.2))
    out.append(bare_steel_leg(f"M {bx(42.95)} {by(12.75)} L {bx(48.35)} {by(12.75)}", width=2.4))
    out.append(bare_steel_leg(f"M {bx(42.95)} {by(11.48)} L {bx(46.20)} {by(11.48)}", width=2.4))
    out.append(bare_steel_leg(f"M {bx(42.95)} {by(10.21)} L {bx(44.50)} {by(10.21)} L {bx(44.50)} {by(7.50)}", width=2.4))
    out.append(bare_steel_leg(f"M {bx(51.00)} {by(13.825)} L {bx(50.35)} {by(13.825)} L {bx(50.35)} {by(10.00)}", width=2.2))
    out.append(bare_steel_leg(f"M {bx(51.00)} {by(10.275)} L {bx(49.95)} {by(10.275)}", width=2.2))
    out.append(bare_steel_leg(f"M {bx(38.10)} {by(5.15)} L {bx(37.15)} {by(5.15)}", width=2.2))
    out.append(bare_steel_leg(f"M {bx(44.30)} {by(5.15)} L {bx(45.10)} {by(5.15)}", width=2.2))

    # Insulated hookup wires (exact v7.5.4 pin Y coordinates!)
    out.append(insulated_wire(f"M {bx(18.0)} {by(13.6)} C {bx(21.0)} {by(16.5)}, {bx(28.0)} {by(16.7)}, {bx(41.2)} {by(16.50)}", "#ef4444", width=2.5))
    out.append(insulated_wire(f"M {bx(15.5)} {by(13.6)} C {bx(20.0)} {by(15.8)}, {bx(24.0)} {by(15.4)}, {bx(24.6)} {by(5.4)} C {bx(25.0)} {by(5.0)}, {bx(36.0)} {by(5.2)}, {bx(41.5)} {by(7.60)}", "#94a3b8", width=2.3))
    out.append(insulated_wire(f"M {bx(36.0)} {by(0.0)} C {bx(36.0)} {by(3.8)}, {bx(36.4)} {by(5.8)}, {bx(36.7)} {by(14.8)} C {bx(37.0)} {by(16.2)}, {bx(41.2)} {by(16.50)}, {bx(41.2)} {by(16.50)}", "#f87171", width=2.0, dash="5,3", opacity=0.9))
    out.append(insulated_wire(f"M {bx(33.4)} {by(0.0)} C {bx(33.4)} {by(3.8)}, {bx(35.0)} {by(5.8)}, {bx(43.3)} {by(7.60)}", "#cbd5e1", width=2.0, dash="5,3", opacity=0.9))
    out.append(insulated_wire(f"M {bx(25.6)} {by(-12.98)} C {bx(24.4)} {by(-12.98)}, {bx(24.4)} {by(5.8)}, {bx(41.5)} {by(7.60)}", "#94a3b8", width=1.8, opacity=0.85))
    out.append(insulated_wire(f"M {bx(25.6)} {by(-7.91)} C {bx(24.6)} {by(-7.91)}, {bx(24.6)} {by(4.5)}, {bx(35.8)} {by(5.15)} L {bx(37.4)} {by(5.15)}", "#facc15", width=2.0))
    out.append(insulated_wire(f"M {bx(44.95)} {by(5.15)} C {bx(45.5)} {by(7.8)}, {bx(46.6)} {by(10.3)}, {bx(45.70)} {by(11.48)}", "#facc15", width=2.0))
    out.append(insulated_wire(f"M {bx(36.2)} {by(12.2)} C {bx(38.0)} {by(14.5)}, {bx(40.5)} {by(16.0)}, {bx(44.0)} {by(16.50)}", "#ef4444", width=2.3))
    out.append(insulated_wire(f"M {bx(36.2)} {by(10.8)} C {bx(38.0)} {by(13.8)}, {bx(43.5)} {by(13.8)}, {bx(44.1)} {by(12.75)}", "#ec4899", width=2.3))
    out.append(insulated_wire(f"M {bx(42.7)} {by(-15.53)} C {bx(44.2)} {by(-15.53)}, {bx(45.0)} {by(-2.0)}, {bx(47.4)} {by(5.0)} C {bx(48.8)} {by(8.0)}, {bx(49.8)} {by(9.5)}, {bx(50.35)} {by(10.275)}", "#22d3ee", width=1.9))
    out.append(insulated_wire(f"M {bx(42.7)} {by(-12.98)} C {bx(43.6)} {by(-12.98)}, {bx(43.8)} {by(0.55)}, {sw_d_x} {sw_d_y}", "#3b82f6", width=2.0))
    out.append(insulated_wire(f"M {sw_g_x} {sw_g_y} C {sw_g_x} {by(6.6)}, {bx(48.2)} {by(7.60)}, {bx(48.2)} {by(7.60)}", "#cbd5e1", width=2.0))
    out.append(insulated_wire(f"M {bx(42.7)} {by(-2.83)} C {bx(44.2)} {by(-2.83)}, {bx(45.0)} {by(-9.6)}, {mk_pads['VDD'][0]} {mk_pads['VDD'][1]}", "#ef4444", width=1.7))
    out.append(insulated_wire(f"M {bx(42.7)} {by(-5.37)} C {bx(44.2)} {by(-5.37)}, {bx(44.8)} {by(-11.8)}, {mk_pads['SD'][0]} {mk_pads['SD'][1]}", "#34d399", width=1.7))
    out.append(insulated_wire(f"M {bx(42.7)} {by(-7.91)} C {bx(44.2)} {by(-7.91)}, {bx(46.0)} {by(-16.5)}, {bx(54.8)} {by(-16.3)} C {bx(57.8)} {by(-15.6)}, {mk_pads['WS'][0]+12} {mk_pads['WS'][1]}, {mk_pads['WS'][0]} {mk_pads['WS'][1]}", "#fb923c", width=1.7))
    out.append(insulated_wire(f"M {bx(42.7)} {by(-10.45)} C {bx(44.2)} {by(-10.45)}, {bx(46.2)} {by(-15.5)}, {bx(53.8)} {by(-15.2)} C {bx(56.8)} {by(-14.6)}, {mk_pads['SCK'][0]+10} {mk_pads['SCK'][1]}, {mk_pads['SCK'][0]} {mk_pads['SCK'][1]}", "#a78bfa", width=1.7))
    out.append(insulated_wire(f"M {mk_pads['GND'][0]} {mk_pads['GND'][1]} C {bx(45.2)} {by(-3.0)}, {bx(46.6)} {by(5.8)}, {bx(48.2)} {by(7.60)}", "#94a3b8", width=1.9))

    # 8. REAL COMPONENT BODIES ON TOP
    out.append(draw_to92_flat(bx(38.05), bx(42.95), by(13.93), by(9.03), scale_lbl=0.95))
    out.append(draw_sma_vertical(bx(45.95), bx(48.65), by(17.10), by(12.15), scale_lbl=0.95))
    out.append(axial_resistor(bx(54.10), by(13.825), 66, 17, "#1e40af", ["#ef4444", "#ef4444", "#facc15", "#eab308"], "R1 220k"))
    out.append(axial_resistor(bx(54.10), by(10.275), 66, 17, "#1e40af", ["#ef4444", "#ef4444", "#facc15", "#eab308"], "R2 220k"))
    out.append(axial_resistor(bx(41.20), by( 5.15),  64, 17, "#1e40af", ["#f97316", "#f97316", "#78350f", "#eab308"], "R3 330Ω"))

    # 9. WETTED SOLDER FILLETS
    fillets = [
        (bx(41.2), by(16.50), "B1", -10, -10, "end", "#7f1d1d", "#fca5a5"),
        (bx(44.0), by(16.50), "B2",  -2, -10, "middle", "#7f1d1d", "#fca5a5"),
        (bx(47.30), by(16.50), "B3",  4, -10, "start", "#7f1d1d", "#fca5a5"),
        (bx(41.5), by(7.60),  "G1", -12,  14, "end", "#1e293b", "#e2e8f0"),
        (bx(43.3), by(7.60),  "G2",  -3,  26, "middle", "#1e293b", "#e2e8f0"),
        (bx(44.5), by(7.60),  "G3",   6,  14, "start", "#1e293b", "#e2e8f0"),
        (bx(48.2), by(7.60),  "G4",   4,  15, "start", "#1e293b", "#e2e8f0"),
        (bx(44.1), by(12.75), "M1",  -6, -12, "end", "#701a75", "#f9a8d4"),
        (bx(47.30), by(12.75), "M2", -2,  21, "middle", "#701a75", "#f9a8d4"),
        (bx(50.35), by(10.275), "A0", 5, -12, "start", "#083344", "#22d3ee"),
        (bx(37.4), by( 5.15), "H1", -12,  -4, "end", "#713f12", "#fde047"),
        (sw_d_x,   sw_d_y,    "S1", -12,  14, "end", "#1e3a8a", "#93c5fd"),
    ]
    for jx, jy, jlbl, dx, dy, anc, bg, fg in fillets:
        out.append(solder_fillet(jx, jy, rx=4.6, ry=3.6, label=jlbl, dx=dx, dy=dy, anchor=anc, bg=bg, fg=fg))

    return "\n".join(out)


def build_empty_lid_panel(ox=865, oy=318, s=10.6):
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
        rect_cad(3.20, 59.80, -18.60, 17.50, "#0a1622", "#334155", 1.4, rx=10),
        rect_cad(38.00, 59.20, -10.60, 16.00, "rgba(34,197,94,0.09)", "#22c55e", 1.8, rx=14, dash="7,4"),
        f'<text x="{lx(48.60):.1f}" y="{ly(16.70):.1f}" fill="#86efac" font-size="8.6" font-weight="800" text-anchor="middle">'
        f'564 mm² PADDLE (21.2 × 26.6 mm · 0.1 mm off SW1 Y!)</text>',
        rect_cad(38.00, 41.40, 11.60, 16.00, "rgba(56,189,248,0.22)", "#38bdf8", 1.0, rx=2),
        rect_cad(38.00, 41.40, -10.60, -6.20, "rgba(56,189,248,0.22)", "#38bdf8", 1.0, rx=2),
        f'<circle cx="{lx(51.20):.1f}" cy="{ly(2.80):.1f}" r="{1.80*s:.1f}" fill="#22c55e" stroke="#bbf7d0" stroke-width="2.0"/>',
        f'<text x="{lx(51.20):.1f}" y="{ly(2.80)-26:.1f}" fill="#bbf7d0" font-size="9.5" font-weight="800" text-anchor="middle">Ø3.6 mm SOLID NUB</text>',
        f'<text x="{lx(51.20):.1f}" y="{ly(2.80)+34:.1f}" fill="#86efac" font-size="8.4" font-weight="700" text-anchor="middle">0.36 mm free travel → SW1</text>',
        f'<circle cx="{lx(40.08):.1f}" cy="{ly(-14.05):.1f}" r="{1.10*s:.1f}" fill="rgba(250,204,21,0.25)" stroke="#facc15" stroke-width="1.3"/>',
        f'<text x="{lx(40.08):.1f}" y="{ly(-16.55):.1f}" fill="#fde047" font-size="7.6" font-weight="700" text-anchor="middle">CHG1 LED</text>',
        f'<circle cx="{lx(28.40):.1f}" cy="{ly(-14.05):.1f}" r="{1.10*s:.1f}" fill="rgba(56,189,248,0.25)" stroke="#38bdf8" stroke-width="1.3"/>',
        f'<text x="{lx(28.40):.1f}" y="{ly(-16.55):.1f}" fill="#7dd3fc" font-size="7.6" font-weight="700" text-anchor="middle">D4 LED</text>',
        rect_cad(28.41, 40.01, -20.50, -18.60, "#020617", "#f59e0b", 1.8, rx=8),
        f'<text x="{lx(34.21):.1f}" y="{ly(-19.55)+3.0:.1f}" fill="#fbbf24" font-size="8.4" font-weight="800" text-anchor="middle">1-PC FLUSH USB-C</text>',
        f'<rect x="{lx(32.0):.1f}" y="{ly(9.0):.1f}" width="{26.0*s:.1f}" height="{18.0*s:.1f}" rx="12" fill="#06201f" stroke="#14b8a6" stroke-width="1.4" stroke-dasharray="6,4"/>',
        f'<text x="{lx(19.0):.1f}" y="{ly(4.2):.1f}" fill="#5eead4" font-size="14" font-weight="800" text-anchor="middle">100% EMPTY LID</text>',
        f'<text x="{lx(19.0):.1f}" y="{ly(1.0):.1f}" fill="#cbd5e1" font-size="10.2" text-anchor="middle">• ZERO glued electronics or lid wires</text>',
        f'<text x="{lx(19.0):.1f}" y="{ly(-1.6):.1f}" fill="#cbd5e1" font-size="10.2" text-anchor="middle">• Slotted 0.46 mm cantilever snaps</text>',
        f'<text x="{lx(19.0):.1f}" y="{ly(-4.2):.1f}" fill="#cbd5e1" font-size="10.2" text-anchor="middle">• 2.05 mm clear over XIAO RF shield</text>',
        f'<text x="{lx(19.0):.1f}" y="{ly(-6.8):.1f}" fill="#cbd5e1" font-size="10.2" text-anchor="middle">• Relocated -X pry dimple (clear of snap!)</text>',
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
  <text x="50" y="598" fill="#38bdf8" font-size="12.5" font-weight="800">v7.5.8 PRINT-READY SOLDER CHEAT SHEET (+X SHORT-SIDE OPEN MIC · 5.41 mm DIAGONAL ARMS · MIDSECTION NUBS)</text>
  <text x="50" y="619" fill="#fca5a5" font-size="11" font-weight="700">BAT+ Rail (= R1 right leg):</text>
  <text x="235" y="619" fill="#e2e8f0" font-size="11">R1 right leg (~19.5 mm) wraps 90° UP &amp; LEFT to Y=16.50 (1.0 mm clear of snap tongue!) → B1 = LiPo+ &amp; XIAO BAT+  |  B2 = 1034 M+  |  B3 = D1-K</text>
  <text x="50" y="639" fill="#cbd5e1" font-size="11" font-weight="700">GND Rail (= R2 right leg):</text>
  <text x="235" y="639" fill="#e2e8f0" font-size="11">R2 right leg (~20.0 mm) wraps 90° DN &amp; LEFT to Y=7.60 → G1 = LiPo- &amp; XIAO GND  |  G2 = XIAO BAT-  |  G3 = Q1-E (90° DN)  |  G4 = SW1-G &amp; MK1 GND</text>
  <text x="50" y="659" fill="#f9a8d4" font-size="11" font-weight="700">Q1-C Leg &amp; Haptic Drive:</text>
  <text x="235" y="659" fill="#e2e8f0" font-size="11">M1 = 1034 M- on Q1-C  |  M2 = D1-A on Q1-C (3.75 mm SMA span!)  |  R3 sits left of purple insulating barrier: H1 → D10, R3-R → Q1-B via 9 mm yellow hop</text>
  <text x="50" y="679" fill="#7dd3fc" font-size="11" font-weight="700">Sense / Button / Mic:</text>
  <text x="235" y="679" fill="#e2e8f0" font-size="11">A0 = R1-L bent 90° DN in open 2.7 mm bay (X=50.35) onto R2-L + D0 cyan  |  S1 = SW1 bot-left (Y=0.55) → D1  |  MK1 pads-UP @ Z=6.15 capping +X short-side U-trench</text>
  <text x="50" y="698" fill="#86efac" font-size="10.8" font-weight="700">PRINT TIP: Restart Flash Studio → PETG - Anti-Stringing + PETG - Strength Supports 0.20mm (Base or 5-min peel swatch) · Reuse existing v7.5.1 Smooth Lid!</text>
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
  <text x="156" y="120" fill="#fde047" font-size="11.2" font-weight="700">B (Mid) ← 9mm yellow R3</text>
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
  <text x="328" y="238" fill="#94a3b8" font-size="10.5">ZERO loose posts: R1's left leg drops into A0 bay.</text>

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
  <text x="634" y="207" fill="#94a3b8" font-size="10.2">Clip the 2 EAST legs flush (twin 0.6 mm reliefs).</text>
  <text x="634" y="223" fill="#94a3b8" font-size="10.2">Bend 2 WEST legs flat (top→GND, bot→XIAO D1).</text>
  <text x="634" y="239" fill="#86efac" font-size="10.2">Confirm open→0Ω click across those 2 legs!</text>
</svg>'''

    return f'''<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>ArmoryClicker v7.5.8 — Print-Ready Open-Bench Build &amp; Wiring Guide</title>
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
        <div class="text-xs font-semibold uppercase tracking-wider text-sky-400">ArmoryClicker Rev v7.5.8 · +X Short-Side Mic · 5.41 mm Diagonal Arms · Midsection Nubs · Smooth Lid</div>
        <h1 class="text-xl sm:text-2xl font-extrabold mt-0.5">Open-Bench Build &amp; Wiring Manual</h1>
        <p class="text-xs sm:text-sm text-[var(--muted-foreground)] mt-1">
          63.0 × 41.0 mm box (77.2 mm wings) × 12.50 mm · <strong>+X short-side open-top mic trench</strong> · <strong>Straight belly-to-foot arms (16.5 mm² root, R=2.5 mm foot)</strong> · <strong>Reuses v7.5.1 Smooth Lid</strong>.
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
      <div class="svg-card p-2 bg-[#020617]" data-title="ArmoryClicker v7.5.8 — Populated P2 Base &amp; Empty P1 Lid">
        {pop_svg}
      </div>
      <div class="px-4 py-1.5 bg-[var(--background)]/60 border-t border-[var(--border)] text-xs text-[var(--muted-foreground)] flex flex-wrap justify-between gap-x-3 gap-y-0.5">
        <span>Tap diagram to zoom full-screen</span>
        <span>Straight belly-to-foot diagonal arms w/ R=2.5 mm foot radius (0 backside nubs, 0 hollow) · 5.41 mm clip throat</span>
      </div>
    </section>

    <!-- 2. 4x Macro Close-Up of Q1 (2N2222) + D1 (SMA) + R1-R3 -->
    <section class="bg-[var(--card)] border border-[var(--border)] rounded-xl overflow-hidden">
      <div class="px-4 py-2.5 border-b border-[var(--border)] flex items-center justify-between gap-2">
        <h2 class="text-sm sm:text-base font-bold">2. 4× Macro Close-Up — Real 2N2222 Steel Legs, Vertical D1 &amp; Wrapped R1/R2 Rails</h2>
        <span class="text-xs text-sky-400 font-semibold">Exact 1.27 mm Pitch &amp; Bend Geometry</span>
      </div>
      <div class="svg-card p-2 bg-[#020617]" data-title="4× Macro Real-Metal Assembly: Q1 (2N2222) + D1 (SMA) + Wrapped R1–R3">
        {macro_svg}
      </div>
      <div class="px-4 py-1.5 bg-[var(--background)]/60 border-t border-[var(--border)] text-xs text-[var(--muted-foreground)] flex flex-wrap justify-between gap-x-3 gap-y-0.5">
        <span>Tap to inspect every stripped wire tip, steel bend, and solder fillet</span>
        <span>Short midsection nubs leave every joint 100% open to the iron; purple wall isolates R3 from SW1-G</span>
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
          <span class="w-5 h-5 rounded bg-slate-400 shrink-0 border border-white/20"></span>
          <div><div class="font-bold">R1 / R2 UNCLIPPED LEGS</div><div class="text-[var(--muted-foreground)]">Bare steel 1/4W leads wrapped into BAT+ &amp; GND rail keepers</div></div>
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
      <div class="svg-card p-2 bg-[#0b1220]" data-svg-kind="schematic" data-title="Polarity &amp; Orientation Cards (Q1, D1, R1–R3, MK1, SW1)">
        {pol_svg}
      </div>
      <div class="px-4 py-1.5 bg-[var(--background)]/60 border-t border-[var(--border)] text-xs text-[var(--muted-foreground)] flex flex-wrap justify-between gap-x-3 gap-y-0.5">
        <span>Tap card to zoom full-screen</span>
        <span>SW1 uses the 6 mm stem from Box 1 kit (NOT 5 mm!)</span>
      </div>
    </section>

    <!-- 5. Interactive Open-Bench Checklist -->
    <section class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-4 space-y-3">
      <h2 class="text-sm sm:text-base font-bold">5. Step-by-Step Open-Bench Build Checklist (Zero Lid Folding!)</h2>
      <div class="space-y-2 text-xs sm:text-sm">
        <label class="flex items-start gap-2.5 p-2.5 rounded-lg border border-[var(--border)] cursor-pointer">
          <input type="checkbox" data-step="v754-1" class="mt-0.5 accent-emerald-500" />
          <span><strong>Phase 1 — Print &amp; Bench Prep (Off Print):</strong> Restart Flash Studio, open <code>N:\\Documents\\Antigravity\\Armory Clicker\\</code>, and slice Base <code>P2</code> (and optional 5-min <code>armoryclicker_support_peel_test.step</code> swatch first if you want to test support peel) with <strong><code>PETG - Anti-Stringing</code></strong> + <strong><code>PETG - Strength Supports 0.20mm</code></strong>. Reuse your already-printed <code>v7.5.1</code> smooth Lid (exact <code>0.000 mm³</code> mated clearance — zero Lid reprint needed!). Pre-solder flat <code>30 AWG</code> FEP leads (<code>30 mm</code> RED to <code>BAT+</code>, <code>28 mm</code> BLK to <code>BAT-</code>) onto XIAO underside pointing north. Bridge <code>L/R → GND</code> on <code>INMP441</code>. Clip the 2 east legs off a <strong><code>6 mm</code> stem</strong> switch (Box 1) and bend its 2 west legs flat.</span>
        </label>
        <label class="flex items-start gap-2.5 p-2.5 rounded-lg border border-[var(--border)] cursor-pointer">
          <input type="checkbox" data-step="v754-2" class="mt-0.5 accent-emerald-500" />
          <span><strong>Phase 2 — Drop Discretes Into 1.15 mm Midsection Nubs &amp; Wrap R1/R2 Rails:</strong> Drop <code>R1</code> (top lane) and <code>R2</code> (middle lane) between their short <code>3.00 mm</code> midsection nubs, and drop <code>R3 (330 Ω)</code> into its south cradle directly left of the purple <code>1.00 × 1.50 mm</code> insulating barrier. Wrap <code>R1</code>'s unclipped right leg <code>90°</code> UP &amp; LEFT through the centered <code>BAT+</code> keeper (<code>Y=16.50</code>, <code>1.00 mm</code> clear of the north Lid snap tongue!) and <code>R2</code>'s right leg <code>90°</code> DOWN &amp; LEFT through the <code>GND</code> keeper (<code>Y=7.60</code>). Seat <code>Q1</code> flat UP in its generous <code>5.35 × 5.35 mm</code> nub pocket and <code>D1</code> vertically between its twin <code>1.80 mm</code> midsection nubs (silver <code>K</code> stripe TOP on <code>BAT+</code>). Keep hot glue off bare metal leads until after soldering.</span>
        </label>
        <label class="flex items-start gap-2.5 p-2.5 rounded-lg border border-[var(--border)] cursor-pointer">
          <input type="checkbox" data-step="v754-3" class="mt-0.5 accent-emerald-500" />
          <span><strong>Phase 3 — Seat Modules Flat in P2 Base:</strong> Feed XIAO's <code>BAT+/BAT-</code> wires through the deepened <code>1.30 mm</code> center trough &amp; grounded backstop arch and seat XIAO onto its 4 wall-fused corner ledges. Peel &amp; press <code>1034</code> motor into its center <code>0.60 mm</code> recessed pocket (leads exiting wide-open East side), drop <code>INMP441</code> pads-UP onto its pad-clear <code>Z=6.15 mm</code> perimeter shelf (<code>GND</code> top-left; W &amp; South <code>-Y</code> slots carry wires out cleanly away from the <code>+X</code> open mic trench!), and seat <code>SW1</code> upright in its sturdy cradle (clipped east leg knees drop straight into the twin <code>0.60 mm</code> east wall reliefs!).</span>
        </label>
        <label class="flex items-start gap-2.5 p-2.5 rounded-lg border border-[var(--border)] cursor-pointer">
          <input type="checkbox" data-step="v754-4" class="mt-0.5 accent-emerald-500" />
          <span><strong>Phase 4 — Direct Leg-to-Rail &amp; Vertical D1 Soldering (See 4× Macro!):</strong> Solder <code>Q1-E → G3</code> on <code>R2</code>'s wrapped <code>GND</code> rail. Drop vertical <code>D1</code> (silver <code>K</code> stripe TOP) between its midsection nubs so both J-lead endcaps sit dead-center across the <code>3.75 mm</code> span between <code>R1</code>'s <code>BAT+</code> rail and <code>Q1-C</code>'s straight steel leg — solder <code>B3 (D1-K)</code> and <code>M2 (D1-A on Q1-C)</code> with <code>&gt;= 2.0 mm</code> open iron clearance. Solder <code>1034 M+ → B2</code> and <code>1034 M- → M1</code> on the bare span of <code>Q1-C</code> left of <code>D1</code>.</span>
        </label>
        <label class="flex items-start gap-2.5 p-2.5 rounded-lg border border-[var(--border)] cursor-pointer">
          <input type="checkbox" data-step="v754-5" class="mt-0.5 accent-emerald-500" />
          <span><strong>Phase 5 — Divider, R3 &amp; Short Signal Wires:</strong> Solder <code>R1-L</code> bent <code>90°</code> down in the wide-open <code>2.70 mm</code> bay (<code>X=50.35</code>) onto <code>R2-L</code> (<code>A0</code>) + <code>XIAO D0</code> cyan wire. Solder <code>XIAO D10</code> yellow directly to <code>R3</code> left leg (<code>H1</code>) and run a short <code>9 mm</code> insulated yellow FEP jumper from <code>R3</code> right leg (kept left of the solid purple barrier!) cleanly over <code>GND</code> to <code>Q1-B</code>. Run <code>D1 → S1</code> (<code>Y=0.55</code>), <code>SW1-G</code> (<code>Y=5.05</code>, right of the barrier) <code>→ G4</code>, <code>XIAO GND → G1</code>, <code>XIAO BAT- → G2</code>, <code>XIAO BAT+ → B1</code>, and 4 short <code>28 AWG</code> enamel mic leads (<code>D5/D4/D3/D2</code>) + <code>MK1 GND → G4</code>.</span>
        </label>
        <label class="flex items-start gap-2.5 p-2.5 rounded-lg border border-[var(--border)] cursor-pointer">
          <input type="checkbox" data-step="v754-6" class="mt-0.5 accent-emerald-500" />
          <span><strong>Phase 6 — Mandatory 3-Point Smoke Test (Before LiPo &amp; USB):</strong> (1) DMM Ohms <code>BAT+</code> to <code>GND</code> &gt; <code>100 kΩ</code>. (2) DMM Diode: Black on <code>BAT+</code> rail, Red on <code>Q1-C (M1)</code> reads <code>~0.55 V</code> (reverse = OL). (3) DMM Continuity across <code>XIAO D1</code> and <code>GND</code> = OL at rest, <code>&lt; 2 Ω</code> clicking <code>SW1</code>. Drop in <code>LP502030</code> and solder <code>LiPo+ → B1</code>, <code>LiPo- → G1</code>.</span>
        </label>
        <label class="flex items-start gap-2.5 p-2.5 rounded-lg border border-[var(--border)] cursor-pointer">
          <input type="checkbox" data-step="v754-7" class="mt-0.5 accent-emerald-500" />
          <span><strong>Phase 7 — Live Open-Bench Test &amp; Snap Existing Smooth Lid:</strong> With P1 Lid STILL OFF, plug in USB-C (confirm zero XIAO movement against solid grounded Base backstop), verify Wi-Fi / voice clip / <code>150 ms</code> haptic buzz live, then snap your existing smooth <code>P1</code> Lid straight down until both slotted <code>0.46 mm</code> cantilever side tabs click firmly home!</span>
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
    const KEY = "armoryclicker.v75.guide.v1";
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

    pop_svg_p = os.path.join(ARTIFACT_DIR, "v758_populated_bench.svg")
    pop_png_p = os.path.join(ARTIFACT_DIR, "v758_populated_bench.png")
    mac_svg_p = os.path.join(ARTIFACT_DIR, "v758_discrete_macro.svg")
    mac_png_p = os.path.join(ARTIFACT_DIR, "v758_discrete_macro.png")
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

        pg2 = b.new_page(viewport={"width": 1140, "height": 650}, device_scale_factor=2)
        pg2.set_content(f'<html><body style="margin:0;background:#020617">{macro_svg}</body></html>')
        pg2.screenshot(path=mac_png_p, full_page=True)
        b.close()

    print(f"Wrote v7.5.8 Populated Bench + 4x Macro + Guide:\n  {pop_png_p}\n  {mac_png_p}\n  {guide_p}")


if __name__ == "__main__":
    main()
