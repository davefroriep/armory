"""
render_v8_populated.py
Generates realistic, true-to-scale hardware assembly artwork for ArmoryClicker Rev v8.0
(v8r Right-Chest & v8l Left-Chest — BOTH with USB-C straight DOWN @ -Y and Top-Inner Open Mic
Trench facing the Polar H10 sternum sensor!).

NO cartoon lines — real metallic bare tinned-steel component legs with needle-nose bends,
stripped bare-copper wire tips emerging from insulation jackets, real wetted silver solder
fillets, D-shaped TO-92 BOJACK 2N2222 body (non-mirrored E-B-C flat-up legs-down on BOTH sides!),
and folded-endcap vertical SMA D1 sitting directly on R1's wrapped BAT+ rail.

Outputs:
  1. <artifact_dir>/v8_populated_bench.svg & .png    (v8r Right-Chest Base + v8l Left-Chest Base side-by-side)
  2. <artifact_dir>/v8_discrete_macro.svg & .png     (4x Macro Close-Up of Bay A Q1/R3 + Bay B D1/R1/R2 & Wrapped Rails)
  3. <artifact_dir>/armoryclicker_v8_wiring_guide.html (DRC 45 standalone interactive dual-handed manual)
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
        f'<rect x="{x0-2.5:.1f}" y="{y0+1.2:.1f}" width="{body_w+5.0:.1f}" height="{body_h-2.4:.1f}" rx="{(body_h-2.4)*0.45:.1f}" fill="#64748b" stroke="#1e293b" stroke-width="0.8"/>',
        f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{body_w:.1f}" height="{body_h:.1f}" rx="{body_h*0.42:.1f}" fill="{body_fill}" stroke="#334155" stroke-width="1.0"/>',
    ]
    n = len(bands)
    for i, col in enumerate(bands):
        bx = x0 + body_w * 0.14 + i * ((body_w * 0.72) / max(1, n - 1)) - body_w * 0.03
        out.append(f'<rect x="{bx:.1f}" y="{y0+0.6:.1f}" width="{max(3.6, body_w*0.06):.1f}" height="{body_h-1.2:.1f}" rx="0.8" fill="{col}"/>')
    out.append(f'<rect x="{x0+4:.1f}" y="{y0+1.8:.1f}" width="{body_w-8:.1f}" height="{body_h*0.24:.1f}" rx="2" fill="#ffffff" opacity="0.28"/>')
    out.append(f'<text x="{cx:.1f}" y="{cy+font_sz*0.36:.1f}" fill="#f8fafc" stroke="#0f172a" stroke-width="2.6" paint-order="stroke" font-size="{font_sz:.1f}" font-weight="800" text-anchor="middle">{label}</text>')
    return "\n".join(out)


def draw_to92_flat_down(x0, x1, y0, y1, scale_lbl=1.0):
    """Realistic BOJACK 2N2222 TO-92 laid FLAT FACE UP with legs pointing DOWN (-Y) -> E (Left), B (Mid), C (Right)!"""
    w, h = x1 - x0, y1 - y0
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return "\n".join([
        f'<rect x="{x0-2:.1f}" y="{y0+2:.1f}" width="{w+2:.1f}" height="{h+2:.1f}" rx="{h*0.18:.1f}" fill="#020617" opacity="0.55"/>',
        f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{h*0.14:.1f}" fill="#0f172a" stroke="#475569" stroke-width="1.4"/>',
        f'<rect x="{x0+w*0.08:.1f}" y="{y0+h*0.07:.1f}" width="{w*0.84:.1f}" height="{h*0.86:.1f}" rx="{h*0.08:.1f}" fill="url(#epoxyGrad)" stroke="#334155" stroke-width="0.9"/>',
        f'<text x="{cx:.1f}" y="{cy-h*0.16:.1f}" fill="#cbd5e1" font-size="{7.2*scale_lbl:.1f}" font-weight="800" text-anchor="middle">2N2222</text>',
        f'<text x="{cx:.1f}" y="{cy+h*0.06:.1f}" fill="#94a3b8" font-size="{5.6*scale_lbl:.1f}" font-weight="700" text-anchor="middle">FLAT UP</text>',
        f'<text x="{cx:.1f}" y="{cy+h*0.30:.1f}" fill="#38bdf8" font-size="{5.8*scale_lbl:.1f}" font-weight="800" text-anchor="middle">E · B · C ↓</text>',
    ])


def draw_sma_vertical_k_bot(x0, x1, y0, y1, scale_lbl=1.0):
    """Realistic SMA (DO-214AC) vertical diode w/ folded J-lead endcaps & silver Cathode (K) stripe at BOTTOM (on BAT+ rail)!"""
    w, h = x1 - x0, y1 - y0
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    cap_h = h * 0.14
    body_y0, body_y1 = y0 + cap_h * 0.5, y1 - cap_h * 0.5
    body_h = body_y1 - body_y0
    return "\n".join([
        f'<rect x="{x0+w*0.18:.1f}" y="{y0:.1f}" width="{w*0.64:.1f}" height="{cap_h*1.3:.1f}" rx="2" fill="url(#solderGrad)" stroke="#475569" stroke-width="0.9"/>',
        f'<rect x="{x0+w*0.18:.1f}" y="{y1-cap_h*1.3:.1f}" width="{w*0.64:.1f}" height="{cap_h*1.3:.1f}" rx="2" fill="url(#solderGrad)" stroke="#475569" stroke-width="0.9"/>',
        f'<rect x="{x0:.1f}" y="{body_y0:.1f}" width="{w:.1f}" height="{body_h:.1f}" rx="3" fill="url(#epoxyGrad)" stroke="#64748b" stroke-width="1.2"/>',
        # Silver Cathode (K) band near BOTTOM end (sits directly on BAT+ rail!)
        f'<rect x="{x0+1.0:.1f}" y="{body_y1-body_h*0.28:.1f}" width="{w-2.0:.1f}" height="{body_h*0.19:.1f}" rx="1" fill="#e2e8f0"/>',
        f'<text x="{cx:.1f}" y="{body_y0+body_h*0.21:.1f}" fill="#f9a8d4" font-size="{5.8*scale_lbl:.1f}" font-weight="800" text-anchor="middle">A</text>',
        f'<text x="{cx:.1f}" y="{cy+body_h*0.02:.1f}" fill="#f8fafc" font-size="{6.8*scale_lbl:.1f}" font-weight="800" text-anchor="middle">D1</text>',
        f'<text x="{cx:.1f}" y="{body_y1-body_h*0.14:.1f}" fill="#0f172a" font-size="{6.2*scale_lbl:.1f}" font-weight="900" text-anchor="middle">K</text>',
    ])


def common_defs():
    return '''  <defs>
    <radialGradient id="solderGrad" cx="35%" cy="30%" r="68%">
      <stop offset="0%" stop-color="#ffffff"/>
      <stop offset="45%" stop-color="#cbd5e1"/>
      <stop offset="85%" stop-color="#94a3b8"/>
      <stop offset="100%" stop-color="#475569"/>
    </radialGradient>
    <linearGradient id="epoxyGrad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#334155"/>
      <stop offset="45%" stop-color="#1e293b"/>
      <stop offset="100%" stop-color="#090d16"/>
    </linearGradient>
    <style>text { font-family: "Segoe UI", system-ui, -apple-system, sans-serif; }</style>
  </defs>'''


# =============================================================================
# 1. 4x DUAL-BAY REAL-METAL MACRO DIAGRAM (BAY A: Q1+R3 | BAY B: D1+R1+R2)
# =============================================================================
def build_discrete_macro_svg():
    """4x magnified split-panel real-metal view of v8r Bay A (top-center Q1/R3 next to 1034)
    and Bay B (bottom-right D1/R1/R2 + wrapped BAT+ & GND rails). Note: v8l mirrors both bays
    horizontally while keeping Q1 FLAT-UP legs-DOWN (E-B-C) and D1 K-BOTTOM identical!"""
    w, h = 1180, 620
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">',
        common_defs(),
        f'<rect width="{w}" height="{h}" fill="#020617"/>',
        f'<text x="{w/2:.1f}" y="28" fill="#f8fafc" font-size="17" font-weight="800" text-anchor="middle">'
        f'ArmoryClicker v8.0 — 4× REAL-METAL MACRO: BAY A (HAPTIC DRIVER) &amp; BAY B (DIVIDER &amp; RAILS)</text>',
        f'<text x="{w/2:.1f}" y="47" fill="#94a3b8" font-size="11.5" text-anchor="middle">'
        f'Shown for v8r (Right Chest) · v8l Mirrors Bay Positions While Keeping Q1 (E-B-C ↓) &amp; D1 (K Bottom) Identical!</text>',
    ]

    # ---------- LEFT PANEL: BAY A (X=34.2..44.2, Y=+2.6..+17.5 -> 10.0 x 14.9 mm @ s=28.2) ----------
    s_a = 28.2
    ox_a = 84 - 34.2 * s_a
    oy_a = 94 + 17.5 * s_a

    def ax(x):
        return ox_a + x * s_a

    def ay(y):
        return oy_a - y * s_a

    def ra(x0, x1, y0, y1, fill, stroke="#475569", sw=1.4, rx=3, dash="", op=1.0):
        sx0, sx1 = min(ax(x0), ax(x1)), max(ax(x0), ax(x1))
        sy0, sy1 = min(ay(y0), ay(y1)), max(ay(y0), ay(y1))
        da = f' stroke-dasharray="{dash}"' if dash else ""
        return f'<rect x="{sx0:.1f}" y="{sy0:.1f}" width="{sx1-sx0:.1f}" height="{sy1-sy0:.1f}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}" opacity="{op}"{da}/>'

    out.extend([
        f'<defs><clipPath id="clipA"><rect x="{ax(34.2):.1f}" y="{ay(17.5):.1f}" width="{10.0*s_a:.1f}" height="{14.9*s_a:.1f}" rx="8"/></clipPath></defs>',
        f'<rect x="34" y="60" width="388" height="476" rx="10" fill="#07111e" stroke="#38bdf8" stroke-width="1.3"/>',
        f'<text x="228" y="80" fill="#38bdf8" font-size="13" font-weight="800" text-anchor="middle">BAY A — TOP-CENTER HAPTIC DRIVER (Q1 + R3)</text>',
        ra(34.2, 44.2, 2.6, 17.5, "#0a1622", "#334155", 1.5, rx=8),
        # Context: 1034 motor edge (left) & MK1 cup edge (right) & grounded XIAO backstop (bottom)
        f'<circle cx="{ax(30.15):.1f}" cy="{ay(11.20):.1f}" r="{5.3*s_a:.1f}" fill="#334155" stroke="#94a3b8" stroke-width="2" clip-path="url(#clipA)"/>',
        f'<circle cx="{ax(51.40):.1f}" cy="{ay(9.10):.1f}" r="{8.4*s_a:.1f}" fill="#115e59" stroke="#5eead4" stroke-width="2" clip-path="url(#clipA)"/>',
        ra(34.2, 44.2, 2.625, 3.825, "#1e293b", "#64748b", 1.5, rx=2),
        f'<text x="{ax(39.2):.1f}" y="{ay(3.225)+3.5:.1f}" fill="#94a3b8" font-size="8.8" font-weight="800" text-anchor="middle">GROUNDED XIAO BACKSTOP</text>',
        # Bay A 1.15 mm midsection nubs (exact CAD!)
        ra(35.55, 36.45, 12.60, 15.95, "#173753", "#38bdf8", 1.5, rx=2),
        ra(41.80, 42.75, 12.60, 15.95, "#173753", "#38bdf8", 1.5, rx=2),
        ra(37.60, 40.65, 16.95, 17.50, "#173753", "#38bdf8", 1.5, rx=2),
        ra(37.60, 40.80,  6.50,  7.40, "#173753", "#38bdf8", 1.5, rx=2),
        # Q1 real bare steel legs pointing DOWN (-Y) into open 4.20 mm bay! E=37.85, B=39.12, C=40.39
        bare_steel_leg(f"M {ax(37.85):.1f} {ay(11.80):.1f} L {ax(37.85):.1f} {ay(8.80):.1f} Q {ax(37.85):.1f} {ay(8.30):.1f} {ax(37.20):.1f} {ay(8.30):.1f} L {ax(35.80):.1f} {ay(8.30):.1f}", width=6.5),
        bare_steel_leg(f"M {ax(39.12):.1f} {ay(11.80):.1f} L {ax(39.12):.1f} {ay(8.90):.1f}", width=6.5),
        bare_steel_leg(f"M {ax(40.39):.1f} {ay(11.80):.1f} L {ax(40.39):.1f} {ay(8.00):.1f}", width=6.5),
        # R3 real bare steel legs
        bare_steel_leg(f"M {ax(36.0):.1f} {ay(5.18):.1f} L {ax(34.7):.1f} {ay(5.18):.1f}", width=6.2),
        bare_steel_leg(f"M {ax(42.2):.1f} {ay(5.18):.1f} L {ax(43.2):.1f} {ay(5.18):.1f}", width=6.2),
        # Insulated wires w/ bare tinned tips in Bay A
        insulated_wire(f"M {ax(34.8):.1f} {ay(11.2):.1f} C {ax(37.0):.1f} {ay(10.8):.1f}, {ax(39.2):.1f} {ay(10.8):.1f}, {ax(39.9):.1f} {ay(10.6):.1f}", "#ec4899",
                       tip_d=f"M {ax(39.9):.1f} {ay(10.6):.1f} L {ax(40.39):.1f} {ay(10.5):.1f}", width=6.5),
        insulated_wire(f"M {ax(43.2):.1f} {ay(5.18):.1f} C {ax(43.4):.1f} {ay(7.8):.1f}, {ax(41.2):.1f} {ay(8.9):.1f}, {ax(39.6):.1f} {ay(9.1):.1f}", "#facc15",
                       tip_d=f"M {ax(39.6):.1f} {ay(9.1):.1f} L {ax(39.12):.1f} {ay(9.1):.1f}", width=5.8),
        insulated_wire(f"M {ax(34.4):.1f} {ay(4.5):.1f} L {ax(34.9):.1f} {ay(5.12):.1f}", "#facc15",
                       tip_d=f"M {ax(34.9):.1f} {ay(5.12):.1f} L {ax(35.3):.1f} {ay(5.18):.1f}", width=5.8),
        insulated_wire(f"M {ax(40.8):.1f} {ay(8.4):.1f} C {ax(42.4):.1f} {ay(8.2):.1f}, {ax(43.4):.1f} {ay(6.2):.1f}, {ax(43.6):.1f} {ay(3.0):.1f}", "#ec4899",
                       tip_d=f"M {ax(40.39):.1f} {ay(8.4):.1f} L {ax(40.8):.1f} {ay(8.4):.1f}", width=5.8),
        insulated_wire(f"M {ax(36.0):.1f} {ay(8.3):.1f} C {ax(35.0):.1f} {ay(8.0):.1f}, {ax(34.6):.1f} {ay(6.8):.1f}, {ax(34.6):.1f} {ay(3.0):.1f}", "#cbd5e1",
                       tip_d=f"M {ax(36.5):.1f} {ay(8.3):.1f} L {ax(36.0):.1f} {ay(8.3):.1f}", width=5.8),
        # Bodies
        draw_to92_flat_down(ax(36.65), ax(41.60), ay(16.75), ay(11.80), scale_lbl=2.1),
        axial_resistor(ax(39.10), ay(5.18), 186, 56, "#1e40af", ["#f97316", "#f97316", "#78350f", "#eab308"], "R3 330 Ω", font_sz=11.5),
        # Wetted solder fillets in Bay A
        solder_fillet(ax(40.39), ay(10.50), rx=10, ry=8, label="M1: 1034 M-", dx=12, dy=-12, anchor="start", bg="#701a75", fg="#f9a8d4"),
        solder_fillet(ax(40.39), ay(8.40), rx=10, ry=8, label="M2→D1-A", dx=12, dy=15, anchor="start", bg="#701a75", fg="#f9a8d4"),
        solder_fillet(ax(39.12), ay(9.10), rx=9, ry=7, label="Q1-B←R3", dx=-10, dy=-16, anchor="end", bg="#713f12", fg="#fde047"),
        solder_fillet(ax(36.50), ay(8.30), rx=9, ry=7, label="Q1-E→GND", dx=-2, dy=-16, anchor="middle", bg="#1e293b", fg="#e2e8f0"),
        solder_fillet(ax(35.10), ay(5.18), rx=9, ry=7, label="H1: D10", dx=6, dy=-16, anchor="start", bg="#713f12", fg="#fde047"),
        solder_fillet(ax(43.00), ay(5.18), rx=8, ry=7, label="R3-R", dx=-8, dy=-16, anchor="end", bg="#713f12", fg="#fde047"),
    ])

    # ---------- RIGHT PANEL: BAY B (X=43.8..59.8, Y=-18.6..-7.4 -> 16.0 x 11.2 mm @ s=37.5) ----------
    s_b = 37.5
    ox_b = 486 - 43.8 * s_b
    oy_b = 94 + (-7.4) * s_b

    def bx(x):
        return ox_b + x * s_b

    def by(y):
        return oy_b - y * s_b

    def rb(x0, x1, y0, y1, fill, stroke="#475569", sw=1.4, rx=3, dash="", op=1.0):
        sx0, sx1 = min(bx(x0), bx(x1)), max(bx(x0), bx(x1))
        sy0, sy1 = min(by(y0), by(y1)), max(by(y0), by(y1))
        da = f' stroke-dasharray="{dash}"' if dash else ""
        return f'<rect x="{sx0:.1f}" y="{sy0:.1f}" width="{sx1-sx0:.1f}" height="{sy1-sy0:.1f}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}" opacity="{op}"{da}/>'

    out.extend([
        f'<rect x="440" y="60" width="706" height="476" rx="10" fill="#07111e" stroke="#22c55e" stroke-width="1.3"/>',
        f'<text x="793" y="80" fill="#4ade80" font-size="13" font-weight="800" text-anchor="middle">BAY B — BOTTOM-INBOARD DIVIDER, D1 &amp; WRAPPED RAILS</text>',
        rb(43.8, 59.8, -18.6, -7.4, "#0a1622", "#334155", 1.5, rx=8),
        # Context: SW1 south wall peeking in at top (X=48.035..55.865, Y=-7.915..-6.815 -> clipped to -7.4)
        rb(48.035, 55.865, -7.915, -7.40, "#1e293b", "#64748b", 1.5, rx=2),
        f'<text x="{bx(51.95):.1f}" y="{by(-7.62)+3:.1f}" fill="#94a3b8" font-size="8.5" font-weight="800" text-anchor="middle">SW1 SOUTH WALL (OPEN AIR WEST &amp; EAST!)</text>',
        # Bay B 1.15 mm midsection nubs (exact v8.0 CAD!)
        rb(44.50, 45.45, -16.80, -14.80, "#173753", "#38bdf8", 1.5, rx=2),
        rb(48.75, 49.70, -16.80, -14.80, "#173753", "#38bdf8", 1.5, rx=2),
        rb(52.60, 55.60, -18.60, -18.00, "#173753", "#38bdf8", 1.5, rx=2),
        rb(52.60, 55.60, -17.15, -16.25, "#173753", "#38bdf8", 1.5, rx=2),
        rb(52.60, 55.60, -13.70, -12.80, "#173753", "#38bdf8", 1.5, rx=2),
        rb(52.60, 55.60, -10.25,  -9.35, "#173753", "#38bdf8", 1.5, rx=2),
        # Wrapped R1 BAT+ rail (Y=-17.55) & Wrapped R2 GND rail (Y=-8.85)
        bare_steel_leg(
            f"M {bx(57.2):.1f} {by(-14.98):.1f} L {bx(58.2):.1f} {by(-14.98):.1f} "
            f"Q {bx(58.6):.1f} {by(-14.98):.1f} {bx(58.6):.1f} {by(-15.40):.1f} "
            f"L {bx(58.6):.1f} {by(-17.15):.1f} Q {bx(58.6):.1f} {by(-17.55):.1f} {bx(58.2):.1f} {by(-17.55):.1f} "
            f"L {bx(44.5):.1f} {by(-17.55):.1f}",
            width=9.5,
        ),
        bare_steel_leg(
            f"M {bx(57.2):.1f} {by(-11.53):.1f} L {bx(58.2):.1f} {by(-11.53):.1f} "
            f"Q {bx(58.6):.1f} {by(-11.53):.1f} {bx(58.6):.1f} {by(-11.10):.1f} "
            f"L {bx(58.6):.1f} {by(-9.25):.1f} Q {bx(58.6):.1f} {by(-8.85):.1f} {bx(58.2):.1f} {by(-8.85):.1f} "
            f"L {bx(44.5):.1f} {by(-8.85):.1f}",
            width=9.5,
        ),
        # R1 left leg bent 90° UP onto R2 left leg in open 2.70 mm A0 bay (X=50.35)!
        bare_steel_leg(
            f"M {bx(51.00):.1f} {by(-14.98):.1f} L {bx(50.65):.1f} {by(-14.98):.1f} "
            f"Q {bx(50.35):.1f} {by(-14.98):.1f} {bx(50.35):.1f} {by(-14.55):.1f} "
            f"L {bx(50.35):.1f} {by(-11.20):.1f}",
            width=7.0,
        ),
        bare_steel_leg(f"M {bx(51.00):.1f} {by(-11.53):.1f} L {bx(49.90):.1f} {by(-11.53):.1f}", width=7.0),
        # Hookup wires entering Bay B
        insulated_wire(f"M {bx(44.0):.1f} {by(-17.55):.1f} L {bx(44.8):.1f} {by(-17.55):.1f}", "#ef4444",
                       tip_d=f"M {bx(44.8):.1f} {by(-17.55):.1f} L {bx(45.3):.1f} {by(-17.55):.1f}", width=7.5),
        insulated_wire(f"M {bx(47.10):.1f} {by(-7.6):.1f} C {bx(47.10):.1f} {by(-10.5):.1f}, {bx(47.10):.1f} {by(-12.2):.1f}, {bx(47.10):.1f} {by(-13.1):.1f}", "#ec4899",
                       tip_d=f"M {bx(47.10):.1f} {by(-13.1):.1f} L {bx(47.10):.1f} {by(-13.55):.1f}", width=6.8),
        insulated_wire(f"M {bx(44.0):.1f} {by(-11.53):.1f} C {bx(46.0):.1f} {by(-11.53):.1f}, {bx(48.8):.1f} {by(-11.53):.1f}, {bx(49.8):.1f} {by(-11.53):.1f}", "#22d3ee",
                       tip_d=f"M {bx(49.8):.1f} {by(-11.53):.1f} L {bx(50.35):.1f} {by(-11.53):.1f}", width=6.5),
        insulated_wire(f"M {bx(50.8):.1f} {by(-16.0):.1f} L {bx(50.8):.1f} {by(-17.1):.1f}", "#ef4444",
                       tip_d=f"M {bx(50.8):.1f} {by(-17.1):.1f} L {bx(50.8):.1f} {by(-17.55):.1f}", width=6.5),
        insulated_wire(f"M {bx(44.0):.1f} {by(-8.85):.1f} L {bx(44.9):.1f} {by(-8.85):.1f}", "#cbd5e1",
                       tip_d=f"M {bx(44.9):.1f} {by(-8.85):.1f} L {bx(45.4):.1f} {by(-8.85):.1f}", width=7.0),
        insulated_wire(f"M {bx(47.6):.1f} {by(-7.6):.1f} L {bx(47.6):.1f} {by(-8.4):.1f}", "#cbd5e1",
                       tip_d=f"M {bx(47.6):.1f} {by(-8.4):.1f} L {bx(47.6):.1f} {by(-8.85):.1f}", width=6.5),
        # Bodies
        draw_sma_vertical_k_bot(bx(45.75), bx(48.45), by(-13.05), by(-18.10), scale_lbl=2.1),
        axial_resistor(bx(54.10), by(-14.98), 252, 74, "#1e40af", ["#ef4444", "#ef4444", "#facc15", "#eab308"], "R1 220 kΩ", font_sz=13.0),
        axial_resistor(bx(54.10), by(-11.53), 252, 74, "#1e40af", ["#ef4444", "#ef4444", "#facc15", "#eab308"], "R2 220 kΩ", font_sz=13.0),
        # Wetted solder fillets in Bay B
        solder_fillet(bx(45.10), by(-17.55), rx=10, ry=8, label="B1 LiPo+/B+", dx=0, dy=-17, anchor="middle", bg="#7f1d1d", fg="#fca5a5"),
        solder_fillet(bx(47.10), by(-17.55), rx=14, ry=8, label="B3 D1-K", dx=2, dy=19, anchor="middle", bg="#7f1d1d", fg="#fca5a5"),
        solder_fillet(bx(50.80), by(-17.55), rx=11, ry=8, label="B2 1034 M+", dx=6, dy=19, anchor="start", bg="#7f1d1d", fg="#fca5a5"),
        solder_fillet(bx(47.10), by(-13.55), rx=13, ry=8, label="M2: D1-A", dx=-6, dy=-15, anchor="end", bg="#701a75", fg="#f9a8d4"),
        solder_fillet(bx(50.35), by(-11.53), rx=11, ry=8, label="A0: R1/R2+D0", dx=10, dy=-15, anchor="start", bg="#083344", fg="#22d3ee"),
        solder_fillet(bx(45.40), by(-8.85), rx=11, ry=8, label="G1: LiPo-/GND", dx=0, dy=-16, anchor="middle", bg="#1e293b", fg="#e2e8f0"),
        solder_fillet(bx(47.60), by(-8.85), rx=10, ry=8, label="G2: B-/SW1-G", dx=4, dy=19, anchor="start", bg="#1e293b", fg="#e2e8f0"),
        solder_fillet(bx(56.80), by(-8.85), rx=10, ry=8, label="G3: Q1-E/MK1", dx=-4, dy=19, anchor="end", bg="#1e293b", fg="#e2e8f0"),
        f'<text x="{bx(55.4):.1f}" y="{by(-18.28):.1f}" fill="#fca5a5" font-size="9.2" font-weight="800" text-anchor="middle">BAT+ RAIL = R1 LEG</text>',
        f'<text x="{bx(52.4):.1f}" y="{by(-9.05)+3:.1f}" fill="#e2e8f0" font-size="9.2" font-weight="800" text-anchor="middle">GND RAIL = R2 LEG</text>',
        # Footer
        f'<rect x="34" y="548" width="1112" height="58" rx="8" fill="#0f172a" stroke="#334155" stroke-width="1.3"/>',
        f'<text x="52" y="570" fill="#38bdf8" font-size="11.5" font-weight="800">v8.0 DUAL-BAY ASSEMBLY INVARIANTS (IDENTICAL ORIENTATION ON BOTH v8r &amp; v8l!):</text>',
        f'<text x="52" y="588" fill="#e2e8f0" font-size="10.8">1) Q1 (BOJACK 2N2222) ALWAYS lays FLAT UP, LEGS DOWN (-Y) = E (Left) · B (Mid) · C (Right) on BOTH v8r and v8l!   2) D1 ALWAYS sits SILVER K STRIPE DOWN directly on R1\'s wrapped BAT+ rail.</text>',
        '</svg>',
    ])
    return "\n".join(out)


# =============================================================================
# 2. SIDE-BY-SIDE v8r (RIGHT CHEST) & v8l (LEFT CHEST) POPULATED OPEN-BENCH MAP
# =============================================================================
def build_v8_base_panel(side: str, ox: float, oy=318, s=10.2):
    is_left = (side == "l")

    def mx(x_r):
        return (ENC_L - x_r) if is_left else x_r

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
        "v8l — LEFT CHEST BASE (TOP-INNER -X MIC → POLAR H10)"
        if is_left
        else "v8r — RIGHT CHEST BASE (TOP-INNER +X MIC → POLAR H10)"
    )
    sub = (
        "USB-C STRAIGHT DOWN (-Y) · D0–D5 Glide Under XIAO (1.30 mm Trough) · Empty Smooth Lid"
        if is_left
        else "USB-C STRAIGHT DOWN (-Y) · Direct D0–D5 East Routing · Empty Smooth Lid"
    )
    xiao_cx = 28.79 if is_left else 34.21
    xiao_x0, xiao_x1 = xiao_cx - 8.89, xiao_cx + 8.89
    haptic_cx = mx(30.15)
    mic_cx = mx(51.40)
    sw_cx = mx(51.20)
    sw_cy = -3.65

    out = [
        f'<text x="{ox + 31.5*s:.1f}" y="26" fill="#f8fafc" font-size="14.5" font-weight="800" text-anchor="middle">{title}</text>',
        f'<text x="{ox + 31.5*s:.1f}" y="44" fill="#94a3b8" font-size="10.4" text-anchor="middle">{sub}</text>',
        # Polar strap wings (77.20 mm wing-to-wing, 5.41 mm diagonal clip throat)
        rect_cad(-7.10, 0.80, -20.50, 20.50, "#0b2431", "#38bdf8", 1.8, rx=20),
        rect_cad(-4.30, 0.00, -16.30, 16.30, "#020617", "#38bdf8", 1.2, rx=4, dash="4,3"),
        rect_cad(ENC_L - 0.80, ENC_L + 7.10, -20.50, 20.50, "#0b2431", "#38bdf8", 1.8, rx=20),
        rect_cad(ENC_L, ENC_L + 4.30, -16.30, 16.30, "#020617", "#38bdf8", 1.2, rx=4, dash="4,3"),
        rect_cad(0, ENC_L, -20.50, 20.50, "#0f2e3d", "#38bdf8", 2.3, rx=24),
        rect_cad(1.90, 61.10, -14.50, 18.80, "#133a4c", "#0284c7", 1.0, rx=13, op=0.70),
        rect_cad(3.20, 59.80, -18.60, 17.50, "#0a1622", "#334155", 1.4, rx=10),
        # LiPo divider & grounded XIAO backstop w/ arch
        rect_m(23.75, 25.00, -18.60, 12.00, "#115e59", "#5eead4", 1.1, rx=1),
        rect_m(23.75, 31.20, 2.625, 3.825, "#115e59", "#5eead4", 1.1, rx=1),
        rect_m(37.20, 44.45, 2.625, 3.825, "#115e59", "#5eead4", 1.1, rx=1),
        rect_m(31.20, 37.20, 2.625, 3.825, "#0d3b38", "#2dd4bf", 1.0, rx=1, dash="3,2"),
        # Top-Inner Open-Top Mic U-Trench @ Y=+9.10 (+X on v8r, -X on v8l!)
        rect_m(51.40, 63.00, 7.90, 10.30, "rgba(167,139,250,0.22)", "#a78bfa", 1.3, rx=2, dash="4,3"),
        f'<text x="{bx(mx(61.40)):.1f}" y="{by(9.10):.1f}" fill="#c4b5fd" font-size="6.8" font-weight="800" text-anchor="middle" '
        f'transform="rotate({-90 if is_left else 90} {bx(mx(61.40)):.1f} {by(9.10):.1f})">{"-X MIC" if is_left else "+X MIC"}</text>',
        # USB-C straight DOWN (-Y)
        rect_cad(xiao_cx - 5.50, xiao_cx + 5.50, -20.50, -18.60, "#020617", "#f59e0b", 1.8, rx=7),
        f'<text x="{bx(xiao_cx):.1f}" y="{by(-19.55)+3.0:.1f}" fill="#fbbf24" font-size="7.8" font-weight="800" text-anchor="middle">USB-C DOWN (-Y)</text>',
        # Polar H10 side indicator arrow
        f'<text x="{bx(-2.15 if is_left else ENC_L + 2.15):.1f}" y="{by(0.0):.1f}" fill="#c4b5fd" font-size="7.2" font-weight="900" text-anchor="middle" '
        f'transform="rotate({-90 if is_left else 90} {bx(-2.15 if is_left else ENC_L + 2.15):.1f} {by(0.0):.1f})">◀ TOWARD POLAR H10 ▶</text>',
    ]

    # 1. LiPo (Outboard bay)
    out.append(rect_m(3.55, 23.55, -17.10, 13.65, "#475569", "#94a3b8", 1.5, rx=8))
    out.append(rect_m(4.10, 23.00, -16.50, 12.60, "#64748b", "#cbd5e1", 0.8, rx=6))
    out.append(rect_m(4.20, 22.90, 12.10, 13.55, "#b45309", "#fbbf24", 1.0, rx=2))
    lx_mid = mx(13.55)
    out.append(f'<text x="{bx(lx_mid):.1f}" y="{by(-1.0):.1f}" fill="#f8fafc" font-size="11" font-weight="800" text-anchor="middle">LP502030</text>')
    out.append(f'<text x="{bx(lx_mid):.1f}" y="{by(-3.2):.1f}" fill="#e2e8f0" font-size="8.4" text-anchor="middle">250 mAh LiPo</text>')
    out.append(f'<text x="{bx(lx_mid):.1f}" y="{by(12.82)+2.5:.1f}" fill="#fef3c7" font-size="6.8" font-weight="800" text-anchor="middle">KAPTON PCM</text>')

    # 2. XIAO ESP32-C6 (NON-MIRRORED on BOTH sides! USB-C straight DOWN, D0-D6 ALWAYS right, 5V/GND/D10 ALWAYS left!)
    out.append(rect_cad(xiao_x0, xiao_x1, -18.45, 2.505, "#0f2e24", "#34d399", 1.7, rx=6))
    out.append(rect_cad(xiao_cx - 4.47, xiao_cx + 4.47, -18.65, -11.55, "#94a3b8", "#e2e8f0", 1.1, rx=4))
    out.append(f'<text x="{bx(xiao_cx):.1f}" y="{by(-15.10)+3:.1f}" fill="#0f172a" font-size="7.2" font-weight="800" text-anchor="middle">USB-C</text>')
    out.append(rect_cad(xiao_cx - 5.00, xiao_cx + 5.00, -10.25, -1.25, "#64748b", "#cbd5e1", 1.1, rx=3))
    out.append(f'<text x="{bx(xiao_cx):.1f}" y="{by(-5.05):.1f}" fill="#f8fafc" font-size="8.0" font-weight="800" text-anchor="middle">ESP32-C6</text>')
    out.append(f'<text x="{bx(xiao_cx):.1f}" y="{by(-7.05):.1f}" fill="#e2e8f0" font-size="6.5" text-anchor="middle">{"NON-MIRRORED!" if is_left else "2.05mm RF clr"}</text>')

    right_pins = [
        ("D0", -15.53, "#22d3ee"), ("D1", -12.98, "#3b82f6"), ("D2", -10.45, "#a78bfa"),
        ("D3", -7.91, "#fb923c"), ("D4", -5.37, "#34d399"), ("D5", -2.83, "#ef4444"), ("D6", -0.28, "#64748b")
    ]
    left_pins = [
        ("5V", -15.53, "#64748b"), ("GND", -12.98, "#e2e8f0"), ("3V3", -10.45, "#64748b"),
        ("D10", -7.91, "#facc15"), ("D9", -5.37, "#64748b"), ("D8", -2.83, "#64748b"), ("D7", -0.28, "#64748b")
    ]
    for nm, yv, col in right_pins:
        out.append(f'<rect x="{bx(xiao_x1 - 1.85):.1f}" y="{by(yv)-6:.1f}" width="17" height="12" rx="2" fill="#eab308" stroke="#713f12" stroke-width="0.9"/>')
        out.append(f'<text x="{bx(xiao_x1 - 2.15):.1f}" y="{by(yv)+2.6:.1f}" fill="{col}" font-size="7.1" font-weight="800" text-anchor="end">{nm}</text>')
    for nm, yv, col in left_pins:
        out.append(f'<rect x="{bx(xiao_x0 + 0.20):.1f}" y="{by(yv)-6:.1f}" width="17" height="12" rx="2" fill="#eab308" stroke="#713f12" stroke-width="0.9"/>')
        out.append(f'<text x="{bx(xiao_x0 + 2.15):.1f}" y="{by(yv)+2.6:.1f}" fill="{col}" font-size="7.1" font-weight="800" text-anchor="start">{nm}</text>')

    # 3. 1034 Coin Haptic Motor
    hx, hy = bx(haptic_cx), by(11.20)
    out.append(f'<circle cx="{hx:.1f}" cy="{hy:.1f}" r="{6.05*s:.1f}" fill="#115e59" stroke="#5eead4" stroke-width="1.2"/>')
    out.append(f'<circle cx="{hx:.1f}" cy="{hy:.1f}" r="{5.00*s:.1f}" fill="#cbd5e1" stroke="#64748b" stroke-width="1.5"/>')
    out.append(f'<text x="{hx:.1f}" y="{hy-2:.1f}" fill="#0f172a" font-size="9.0" font-weight="800" text-anchor="middle">1034 ERM</text>')
    out.append(f'<text x="{hx:.1f}" y="{hy+9:.1f}" fill="#1e293b" font-size="7.0" font-weight="700" text-anchor="middle">0.60mm FLOOR</text>')

    # 4. INMP441 Mic at TOP-INNER (Y=+9.10!)
    mkx, mky = bx(mic_cx), by(9.10)
    out.append(f'<circle cx="{mkx:.1f}" cy="{mky:.1f}" r="{8.40*s:.1f}" fill="#115e59" stroke="#5eead4" stroke-width="1.2"/>')
    out.append(f'<circle cx="{mkx:.1f}" cy="{mky:.1f}" r="{7.00*s:.1f}" fill="#3b0764" stroke="#c084fc" stroke-width="1.6"/>')
    out.append(f'<circle cx="{mkx:.1f}" cy="{mky:.1f}" r="14" fill="#475569" stroke="#94a3b8" stroke-width="1.1"/>')
    out.append(f'<text x="{mkx:.1f}" y="{mky+2.6:.1f}" fill="#f1f5f9" font-size="7.4" font-weight="800" text-anchor="middle">MK1</text>')
    # Rotate MK1 pads on v8l 180°? No, keep GND/VDD/SD facing center bay on both (just rotate PCB 180° on v8l -> port stays centered!)
    sgn = -1.0 if is_left else 1.0
    mk_pads = {
        "GND": (mkx - 42 * sgn, mky - 23, "#e2e8f0"),
        "VDD": (mkx - 46 * sgn, mky + 0,  "#ef4444"),
        "SD":  (mkx - 42 * sgn, mky + 23, "#34d399"),
        "LR":  (mkx + 42 * sgn, mky - 23, "#cbd5e1"),
        "WS":  (mkx + 46 * sgn, mky + 0,  "#fb923c"),
        "SCK": (mkx + 42 * sgn, mky + 23, "#a78bfa"),
    }
    for nm, (px, py, col) in mk_pads.items():
        out.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="4.3" fill="#eab308" stroke="#713f12" stroke-width="0.9"/>')
    out.append(bare_steel_leg(f"M {mk_pads['LR'][0]:.1f} {mk_pads['LR'][1]:.1f} C {mkx+14*sgn:.1f} {mky-40:.1f}, {mkx-14*sgn:.1f} {mky-40:.1f}, {mk_pads['GND'][0]:.1f} {mk_pads['GND'][1]:.1f}", width=1.9))

    # 5. SW1 Upright Stationary @ (mx(51.20), -3.65)
    out.append(rect_m(48.035, 55.865, -7.915, 0.715, "#115e59", "#5eead4", 1.1, rx=3))
    out.append(rect_m(48.175, 54.225, -6.675, -0.625, "#1f2937", "#94a3b8", 1.3, rx=3))
    out.append(f'<circle cx="{bx(sw_cx):.1f}" cy="{by(sw_cy):.1f}" r="13" fill="#0f172a" stroke="#38bdf8" stroke-width="1.5"/>')
    out.append(f'<text x="{bx(sw_cx):.1f}" y="{by(sw_cy)+2.6:.1f}" fill="#f8fafc" font-size="7.6" font-weight="800" text-anchor="middle">SW1</text>')
    sw_leg_x = mx(47.00)
    sw_body_in_x = mx(48.175)
    out.append(bare_steel_leg(f"M {bx(sw_body_in_x):.1f} {by(-1.40):.1f} L {bx(sw_leg_x):.1f} {by(-1.40):.1f}", width=2.8))
    out.append(bare_steel_leg(f"M {bx(sw_body_in_x):.1f} {by(-5.90):.1f} L {bx(sw_leg_x):.1f} {by(-5.90):.1f}", width=2.8))

    # 6. Midsection Body-Cradle Nubs (Bay A + Bay B)
    for gx0, gx1, gy0, gy1 in (
        (35.55, 36.45, 12.60, 15.95),
        (41.80, 42.75, 12.60, 15.95),
        (37.60, 40.65, 16.95, 17.50),
        (37.60, 40.80,  6.50,  7.40),
        (44.50, 45.45, -16.80, -14.80),
        (48.75, 49.70, -16.80, -14.80),
        (52.60, 55.60, -18.60, -18.00),
        (52.60, 55.60, -17.15, -16.25),
        (52.60, 55.60, -13.70, -12.80),
        (52.60, 55.60, -10.25,  -9.35),
    ):
        out.append(rect_m(gx0, gx1, gy0, gy1, "#173753", "#38bdf8", 0.9, rx=1.4, op=0.95))

    # 7. Wrapped R1 (BAT+ @ -17.55) & R2 (GND @ -8.85) Steel Rails + Q1 Legs (NON-MIRRORED E-B-C!)
    out.append(bare_steel_leg(f"M {bx(mx(57.2)):.1f} {by(-14.98):.1f} L {bx(mx(58.5)):.1f} {by(-14.98):.1f} L {bx(mx(58.5)):.1f} {by(-17.55):.1f} L {bx(mx(44.5)):.1f} {by(-17.55):.1f}", width=3.0))
    out.append(bare_steel_leg(f"M {bx(mx(57.2)):.1f} {by(-11.53):.1f} L {bx(mx(58.5)):.1f} {by(-11.53):.1f} L {bx(mx(58.5)):.1f} {by(-8.85):.1f} L {bx(mx(44.5)):.1f} {by(-8.85):.1f}", width=3.0))
    out.append(bare_steel_leg(f"M {bx(mx(51.0)):.1f} {by(-14.98):.1f} L {bx(mx(50.35)):.1f} {by(-14.98):.1f} L {bx(mx(50.35)):.1f} {by(-11.30):.1f}", width=2.1))
    out.append(bare_steel_leg(f"M {bx(mx(51.0)):.1f} {by(-11.53):.1f} L {bx(mx(49.95)):.1f} {by(-11.53):.1f}", width=2.1))

    q1_cx = mx(39.12)
    q1_e, q1_b, q1_c = q1_cx - 1.27, q1_cx, q1_cx + 1.27  # NON-MIRRORED E-B-C on BOTH sides!
    out.append(bare_steel_leg(f"M {bx(q1_e):.1f} {by(11.80):.1f} L {bx(q1_e):.1f} {by(8.50):.1f}", width=2.2))
    out.append(bare_steel_leg(f"M {bx(q1_b):.1f} {by(11.80):.1f} L {bx(q1_b):.1f} {by(8.90):.1f}", width=2.2))
    out.append(bare_steel_leg(f"M {bx(q1_c):.1f} {by(11.80):.1f} L {bx(q1_c):.1f} {by(8.20):.1f}", width=2.2))

    # 8. Key Insulated Wires (clearly showing direct East on v8r vs Under-XIAO dashed tunnel on v8l!)
    # BAT+ red from LiPo + 1034 down to Bay B B1/B2
    out.append(insulated_wire(f"M {bx(mx(18.0)):.1f} {by(13.6):.1f} C {bx(mx(22.0)):.1f} {by(16.6):.1f}, {bx(mx(43.8)):.1f} {by(16.4):.1f}, {bx(mx(45.1)):.1f} {by(-17.55):.1f}", "#ef4444", width=2.2, opacity=0.88))
    out.append(insulated_wire(f"M {bx(mx(35.1)):.1f} {by(12.2):.1f} C {bx(mx(43.4)):.1f} {by(11.0):.1f}, {bx(mx(46.0)):.1f} {by(-2.0):.1f}, {bx(mx(50.8)):.1f} {by(-17.55):.1f}", "#ef4444", width=2.0, opacity=0.88))
    # Motor- pink: 1034 -> Q1-C -> D1-A
    out.append(insulated_wire(f"M {bx(mx(35.1)):.1f} {by(10.6):.1f} L {bx(q1_c):.1f} {by(10.5):.1f}", "#ec4899", width=2.2))
    out.append(insulated_wire(f"M {bx(q1_c):.1f} {by(8.4):.1f} C {bx(mx(44.2)):.1f} {by(6.0):.1f}, {bx(mx(46.2)):.1f} {by(-6.0):.1f}, {bx(mx(47.1)):.1f} {by(-13.55):.1f}", "#ec4899", width=2.1))
    # D10 -> R3 -> Q1-B yellow
    out.append(insulated_wire(f"M {bx(xiao_x0 + 0.5):.1f} {by(-7.91):.1f} C {bx(xiao_x0 - 1.0):.1f} {by(-7.91):.1f}, {bx(xiao_x0 - 0.8):.1f} {by(5.18):.1f}, {bx(mx(35.4)):.1f} {by(5.18):.1f}", "#facc15", width=1.9))
    out.append(insulated_wire(f"M {bx(mx(42.8)):.1f} {by(5.18):.1f} C {bx(mx(43.0)):.1f} {by(7.8):.1f}, {bx(q1_b):.1f} {by(8.8):.1f}, {bx(q1_b):.1f} {by(9.1):.1f}", "#facc15", width=1.9))
    # GND grey from LiPo/Q1-E/SW1-G/MK1 -> Bay B GND rail
    out.append(insulated_wire(f"M {bx(sw_leg_x):.1f} {by(-1.40):.1f} C {bx(mx(46.5)):.1f} {by(-4.5):.1f}, {bx(mx(47.6)):.1f} {by(-7.0):.1f}, {bx(mx(47.6)):.1f} {by(-8.85):.1f}", "#cbd5e1", width=1.9))
    out.append(insulated_wire(f"M {bx(q1_e):.1f} {by(8.5):.1f} C {bx(mx(44.0)):.1f} {by(3.0):.1f}, {bx(mx(46.0)):.1f} {by(-6.0):.1f}, {bx(mx(45.4)):.1f} {by(-8.85):.1f}", "#94a3b8", width=1.9, opacity=0.88))

    if not is_left:
        # v8r direct East D0-D5!
        out.append(insulated_wire(f"M {bx(xiao_x1 - 0.4):.1f} {by(-15.53):.1f} C {bx(44.2):.1f} {by(-15.53):.1f}, {bx(48.8):.1f} {by(-11.53):.1f}, {bx(50.35):.1f} {by(-11.53):.1f}", "#22d3ee", width=1.9))
        out.append(insulated_wire(f"M {bx(xiao_x1 - 0.4):.1f} {by(-12.98):.1f} C {bx(44.2):.1f} {by(-12.98):.1f}, {bx(45.2):.1f} {by(-5.90):.1f}, {bx(sw_leg_x):.1f} {by(-5.90):.1f}", "#3b82f6", width=2.0))
        out.append(insulated_wire(f"M {bx(xiao_x1 - 0.4):.1f} {by(-2.83):.1f} C {bx(44.5):.1f} {by(-2.83):.1f}, {bx(45.0):.1f} {by(9.10):.1f}, {mk_pads['VDD'][0]:.1f} {mk_pads['VDD'][1]:.1f}", "#ef4444", width=1.6))
        out.append(insulated_wire(f"M {bx(xiao_x1 - 0.4):.1f} {by(-5.37):.1f} C {bx(44.6):.1f} {by(-5.37):.1f}, {bx(45.2):.1f} {by(6.80):.1f}, {mk_pads['SD'][0]:.1f} {mk_pads['SD'][1]:.1f}", "#34d399", width=1.6))
        out.append(insulated_wire(f"M {bx(xiao_x1 - 0.4):.1f} {by(-7.91):.1f} C {bx(44.8):.1f} {by(-7.91):.1f}, {bx(45.4):.1f} {by(3.0):.1f}, {mk_pads['WS'][0]:.1f} {mk_pads['WS'][1]:.1f}", "#fb923c", width=1.6, opacity=0.85))
        out.append(insulated_wire(f"M {bx(xiao_x1 - 0.4):.1f} {by(-10.45):.1f} C {bx(45.0):.1f} {by(-10.45):.1f}, {bx(45.6):.1f} {by(2.0):.1f}, {mk_pads['SCK'][0]:.1f} {mk_pads['SCK'][1]:.1f}", "#a78bfa", width=1.6, opacity=0.85))
    else:
        # v8l: D0-D5 pass flat UNDER XIAO (dashed lines through 1.30 mm under-XIAO trough!) straight to Bay B / SW1 / MK1!
        out.append(insulated_wire(f"M {bx(xiao_x1 - 0.4):.1f} {by(-15.53):.1f} L {bx(19.2):.1f} {by(-15.53):.1f} C {bx(16.0):.1f} {by(-15.53):.1f}, {bx(14.5):.1f} {by(-11.53):.1f}, {bx(mx(50.35)):.1f} {by(-11.53):.1f}", "#22d3ee", width=1.8, dash="5,3", opacity=0.72))
        out.append(insulated_wire(f"M {bx(xiao_x1 - 0.4):.1f} {by(-12.98):.1f} L {bx(19.0):.1f} {by(-12.98):.1f} C {bx(17.2):.1f} {by(-12.98):.1f}, {bx(17.0):.1f} {by(-5.90):.1f}, {bx(sw_leg_x):.1f} {by(-5.90):.1f}", "#3b82f6", width=1.9, dash="5,3", opacity=0.72))
        out.append(insulated_wire(f"M {bx(xiao_x1 - 0.4):.1f} {by(-2.83):.1f} L {bx(18.6):.1f} {by(-2.83):.1f} C {bx(17.8):.1f} {by(2.0):.1f}, {bx(17.8):.1f} {by(9.10):.1f}, {mk_pads['VDD'][0]:.1f} {mk_pads['VDD'][1]:.1f}", "#ef4444", width=1.5, dash="5,3", opacity=0.72))
        out.append(insulated_wire(f"M {bx(xiao_x1 - 0.4):.1f} {by(-5.37):.1f} L {bx(18.6):.1f} {by(-5.37):.1f} C {bx(17.6):.1f} {by(1.0):.1f}, {bx(17.6):.1f} {by(6.80):.1f}, {mk_pads['SD'][0]:.1f} {mk_pads['SD'][1]:.1f}", "#34d399", width=1.5, dash="5,3", opacity=0.72))
        out.append(insulated_wire(f"M {bx(xiao_x1 - 0.4):.1f} {by(-7.91):.1f} L {bx(18.6):.1f} {by(-7.91):.1f} C {bx(17.4):.1f} {by(0.5):.1f}, {bx(17.2):.1f} {by(3.0):.1f}, {mk_pads['WS'][0]:.1f} {mk_pads['WS'][1]:.1f}", "#fb923c", width=1.5, dash="5,3", opacity=0.68))
        out.append(insulated_wire(f"M {bx(xiao_x1 - 0.4):.1f} {by(-10.45):.1f} L {bx(18.6):.1f} {by(-10.45):.1f} C {bx(17.2):.1f} {by(0.0):.1f}, {bx(17.0):.1f} {by(2.0):.1f}, {mk_pads['SCK'][0]:.1f} {mk_pads['SCK'][1]:.1f}", "#a78bfa", width=1.5, dash="5,3", opacity=0.68))
        # Re-stroke pin labels crisp over dashed under-XIAO wires
        for nm, yv, col in right_pins:
            out.append(f'<text x="{bx(xiao_x1 - 2.15):.1f}" y="{by(yv)+2.6:.1f}" fill="{col}" stroke="#0f2e24" stroke-width="2.4" paint-order="stroke" font-size="7.1" font-weight="800" text-anchor="end">{nm}</text>')
        for nm, yv, col in left_pins:
            out.append(f'<text x="{bx(xiao_x0 + 2.15):.1f}" y="{by(yv)+2.6:.1f}" fill="{col}" stroke="#0f2e24" stroke-width="2.4" paint-order="stroke" font-size="7.1" font-weight="800" text-anchor="start">{nm}</text>')
        # XIAO GND straight left into G1!
        out.append(insulated_wire(f"M {bx(xiao_x0 + 0.5):.1f} {by(-12.98):.1f} C {bx(18.8):.1f} {by(-12.98):.1f}, {bx(18.4):.1f} {by(-8.85):.1f}, {bx(mx(45.4)):.1f} {by(-8.85):.1f}", "#e2e8f0", width=1.9))

    # 9. Physical Discrete Bodies
    q1_x0, q1_x1 = min(bx(mx(36.65)), bx(mx(41.60))), max(bx(mx(36.65)), bx(mx(41.60)))
    d1_x0, d1_x1 = min(bx(mx(45.75)), bx(mx(48.45))), max(bx(mx(45.75)), bx(mx(48.45)))
    out.append(draw_to92_flat_down(q1_x0, q1_x1, by(16.75), by(11.80), scale_lbl=0.92))
    out.append(draw_sma_vertical_k_bot(d1_x0, d1_x1, by(-13.05), by(-18.10), scale_lbl=0.92))
    out.append(axial_resistor(bx(mx(39.10)), by(5.18), 60, 16, "#1e40af", ["#f97316", "#f97316", "#78350f", "#eab308"], "R3 330Ω"))
    out.append(axial_resistor(bx(mx(54.10)), by(-14.98), 62, 16, "#1e40af", ["#ef4444", "#ef4444", "#facc15", "#eab308"], "R1 220k"))
    out.append(axial_resistor(bx(mx(54.10)), by(-11.53), 62, 16, "#1e40af", ["#ef4444", "#ef4444", "#facc15", "#eab308"], "R2 220k"))

    # 10. Wetted Solder Fillets
    for jx, jy, jlbl, dx, dy, anc, bg, fg in (
        (bx(mx(45.10)), by(-17.55), "B1", 0, 15, "middle", "#7f1d1d", "#fca5a5"),
        (bx(mx(47.10)), by(-17.55), "B3", 0, -11, "middle", "#7f1d1d", "#fca5a5"),
        (bx(mx(50.80)), by(-17.55), "B2", 0, 15, "middle", "#7f1d1d", "#fca5a5"),
        (bx(mx(45.40)), by(-8.85),  "G1", 0, -11, "middle", "#1e293b", "#e2e8f0"),
        (bx(mx(47.60)), by(-8.85),  "G2", 0, 15, "middle", "#1e293b", "#e2e8f0"),
        (bx(mx(50.35)), by(-11.53), "A0", 0, -11, "middle", "#083344", "#22d3ee"),
        (bx(q1_c),      by(10.50),  "M1", 10 if not is_left else -10, -8, "start" if not is_left else "end", "#701a75", "#f9a8d4"),
        (bx(mx(47.10)), by(-13.55), "M2", 0, -11, "middle", "#701a75", "#f9a8d4"),
        (bx(sw_leg_x),  by(-5.90),  "S1", -10 if not is_left else 10, 10, "end" if not is_left else "start", "#1e3a8a", "#93c5fd"),
    ):
        out.append(solder_fillet(jx, jy, rx=4.3, ry=3.4, label=jlbl, dx=dx, dy=dy, anchor=anc, bg=bg, fg=fg))

    return "\n".join(out)


def build_populated_svg():
    w, h = 1580, 720
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">
{common_defs()}
  <rect width="{w}" height="{h}" fill="#020617"/>
  {build_v8_base_panel("r", ox=96, oy=314, s=10.2)}
  {build_v8_base_panel("l", ox=844, oy=314, s=10.2)}
  <rect x="28" y="568" width="1524" height="138" rx="10" fill="#0f172a" stroke="#334155" stroke-width="1.4"/>
  <text x="48" y="591" fill="#38bdf8" font-size="12.5" font-weight="800">v8r (RIGHT CHEST) &amp; v8l (LEFT CHEST) — DUAL-HANDED BUILD CHEAT SHEET (UNIFIED FW Rev v3.6.2!)</text>
  <text x="48" y="612" fill="#c4b5fd" font-size="11" font-weight="700">Which One Goes Where:</text>
  <text x="235" y="612" fill="#e2e8f0" font-size="11">Both pods wear USB-C STRAIGHT DOWN (-Y) with the open-top mic trench on the TOP-INNER short side facing your Polar H10 sternum sensor (+X on v8r, -X on v8l)!</text>
  <text x="48" y="632" fill="#fca5a5" font-size="11" font-weight="700">Bay B Rails (R1 / R2):</text>
  <text x="235" y="632" fill="#e2e8f0" font-size="11">R1 outer leg wraps 90° DN into BAT+ keeper (Y=-17.55: B1=LiPo+/B+, B2=1034 M+, B3=D1-K) · R2 outer leg wraps 90° UP into GND keeper (Y=-8.85: G1–G3)</text>
  <text x="48" y="652" fill="#fde047" font-size="11" font-weight="700">v8l Non-Mirrored Note:</text>
  <text x="235" y="652" fill="#e2e8f0" font-size="11">XIAO ESP32-C6 &amp; Q1 (2N2222) are NEVER mirrored! On v8l, solder D0–D5 flat to XIAO bottom castellated pads — all 6 wires glide cleanly under XIAO via the 1.30 mm trough!</text>
  <text x="48" y="672" fill="#86efac" font-size="11" font-weight="700">100% Empty Smooth Lids:</text>
  <text x="235" y="672" fill="#e2e8f0" font-size="11">v8r_lid &amp; v8l_lid are pure plastic (zero lid wires!) with exact non-mirrored CHG1/D4 LED windows &amp; 526 mm² inboard paddles. DO NOT swap v8r/v8l lids!</text>
  <text x="48" y="692" fill="#7dd3fc" font-size="10.8" font-weight="700">FLASH STUDIO PRESETS: PETG - Anti-Stringing + PETG - Strength Supports 0.20mm (Base) · PETG - Strength 0.20mm (Smooth Lid, support-free) · N:\\Documents\\Antigravity\\Armory Clicker\\</text>
</svg>'''


def build_wiring_guide_html(pop_svg: str, macro_svg: str) -> str:
    pol_svg = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 265" width="920" height="265">
  <rect width="920" height="265" rx="12" fill="#0b1220" stroke="#334155" stroke-width="1.4"/>
  <rect x="14" y="14" width="286" height="237" rx="9" fill="#0f172a" stroke="#38bdf8" stroke-width="1.3"/>
  <text x="28" y="36" fill="#38bdf8" font-size="13" font-weight="800">A. Q1 — BOJACK 2N2222 (E-B-C)</text>
  <text x="28" y="53" fill="#94a3b8" font-size="11">FLAT UP · LEGS DOWN (-Y) on BOTH v8r &amp; v8l!</text>
  <rect x="82" y="68" width="148" height="58" rx="6" fill="#020617" stroke="#38bdf8" stroke-width="1.8"/>
  <text x="156" y="94" fill="#f8fafc" font-size="12" font-weight="800" text-anchor="middle">2N2222</text>
  <text x="156" y="112" fill="#7dd3fc" font-size="10.5" font-weight="700" text-anchor="middle">FLAT FACE UP</text>
  <path d="M 102 126 L 102 158" fill="none" stroke="#e2e8f0" stroke-width="4" stroke-linecap="round"/>
  <path d="M 156 126 L 156 158" fill="none" stroke="#fde047" stroke-width="4" stroke-linecap="round"/>
  <path d="M 210 126 L 210 158" fill="none" stroke="#f9a8d4" stroke-width="4" stroke-linecap="round"/>
  <text x="94" y="174" fill="#e2e8f0" font-size="10.2" font-weight="800" text-anchor="middle">E→GND</text>
  <text x="156" y="174" fill="#fde047" font-size="10.2" font-weight="800" text-anchor="middle">B←R3</text>
  <text x="220" y="174" fill="#f9a8d4" font-size="10.2" font-weight="800" text-anchor="middle">C→M-/D1</text>
  <rect x="26" y="186" width="262" height="54" rx="7" fill="#172033" stroke="#f59e0b" stroke-width="1"/>
  <text x="36" y="205" fill="#fbbf24" font-size="10.8" font-weight="800">BENCH-VERIFIED ON YOUR 200-PACK:</text>
  <text x="36" y="223" fill="#e2e8f0" font-size="10.2">Flat face facing you, legs down = E-B-C (L→R).</text>

  <rect x="314" y="14" width="292" height="237" rx="9" fill="#0f172a" stroke="#f472b6" stroke-width="1.3"/>
  <text x="328" y="36" fill="#f9a8d4" font-size="13" font-weight="800">B. D1 (SMA) &amp; Resistors (BOTH Sides)</text>
  <text x="328" y="53" fill="#94a3b8" font-size="11">Silver K stripe BOTTOM → sits ON BAT+ bar!</text>
  <rect x="368" y="70" width="44" height="72" rx="4" fill="#1e293b" stroke="#94a3b8" stroke-width="1.5"/>
  <rect x="370" y="122" width="40" height="16" rx="1" fill="#e2e8f0"/>
  <text x="390" y="88" fill="#f9a8d4" font-size="10.8" font-weight="800" text-anchor="middle">A</text>
  <text x="390" y="110" fill="#f8fafc" font-size="11" font-weight="800" text-anchor="middle">ES1J</text>
  <text x="390" y="134" fill="#0f172a" font-size="11" font-weight="900" text-anchor="middle">K</text>
  <text x="424" y="84" fill="#f9a8d4" font-size="11" font-weight="800">← TOP A: pink wire → Q1-C</text>
  <text x="424" y="132" fill="#fca5a5" font-size="11" font-weight="800">← BOT K sits ON BAT+ rail</text>
  <text x="424" y="108" fill="#fbbf24" font-size="10.2" font-weight="700">DMM: ~0.55V Black=K</text>
  <rect x="336" y="158" width="110" height="24" rx="10" fill="#1e40af" stroke="#60a5fa" stroke-width="1"/>
  <rect x="352" y="159" width="7" height="22" fill="#ef4444"/><rect x="374" y="159" width="7" height="22" fill="#ef4444"/>
  <rect x="396" y="159" width="7" height="22" fill="#facc15"/><rect x="424" y="159" width="6" height="22" fill="#eab308"/>
  <text x="456" y="174" fill="#e2e8f0" font-size="11" font-weight="700">R1/R2: 220 kΩ (Red-Red-Yel)</text>
  <rect x="336" y="194" width="110" height="24" rx="10" fill="#1e40af" stroke="#60a5fa" stroke-width="1"/>
  <rect x="352" y="195" width="7" height="22" fill="#f97316"/><rect x="374" y="195" width="7" height="22" fill="#f97316"/>
  <rect x="396" y="195" width="7" height="22" fill="#78350f"/><rect x="424" y="195" width="6" height="22" fill="#eab308"/>
  <text x="456" y="210" fill="#e2e8f0" font-size="11" font-weight="700">R3: 330 Ω (Org-Org-Brn)</text>
  <text x="328" y="238" fill="#94a3b8" font-size="10.5">Outer legs wrap to BAT+/GND; inner legs meet at A0.</text>

  <rect x="620" y="14" width="286" height="237" rx="9" fill="#0f172a" stroke="#c084fc" stroke-width="1.3"/>
  <text x="634" y="36" fill="#c084fc" font-size="13" font-weight="800">C. MK1 (Pads-Up) &amp; SW1 (6 mm)</text>
  <text x="634" y="53" fill="#94a3b8" font-size="11">MK1 caps top-inner U-trench; SW1 outer legs clipped</text>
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
  <text x="840" y="131" fill="#cbd5e1" font-size="9.6" text-anchor="middle">v8r: clip 2 EAST</text>
  <text x="840" y="147" fill="#cbd5e1" font-size="9.6" text-anchor="middle">v8l: clip 2 WEST</text>
  <text x="634" y="190" fill="#e2e8f0" font-size="10.8" font-weight="700">SW1 Pin Rule (6×6 Tactile):</text>
  <text x="634" y="207" fill="#94a3b8" font-size="10.2">Clip the 2 OUTER legs flush (drop into twin 0.6 mm reliefs).</text>
  <text x="634" y="223" fill="#94a3b8" font-size="10.2">Bend 2 INNER legs flat (top→GND, bot→XIAO D1).</text>
  <text x="634" y="239" fill="#86efac" font-size="10.2">Confirm OL at rest → 0 Ω on click across those 2 legs!</text>
</svg>'''

    return f'''<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>ArmoryClicker v8.0 (v8r &amp; v8l) — Dual-Handed Open-Bench Build &amp; Wiring Guide</title>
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
        <div class="text-xs font-semibold uppercase tracking-wider text-sky-400">ArmoryClicker Rev v8.0 · v8r (Right Chest) &amp; v8l (Left Chest) · FW Rev v3.6.2</div>
        <h1 class="text-xl sm:text-2xl font-extrabold mt-0.5">Dual-Handed Open-Bench Build &amp; Wiring Manual</h1>
        <p class="text-xs sm:text-sm text-[var(--muted-foreground)] mt-1">
          63.0 × 41.0 mm box (77.2 mm wings) × 12.50 mm · <strong>USB-C straight DOWN (-Y)</strong> · <strong>Top-Inner Open-Top Mic Trench facing Polar H10</strong> (+X on <code>v8r</code>, -X on <code>v8l</code>) · <strong>100% Empty Smooth Lids</strong>.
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

    <!-- 1. Side-by-Side Populated v8r & v8l Open-Bench Map -->
    <section class="bg-[var(--card)] border border-[var(--border)] rounded-xl overflow-hidden">
      <div class="px-4 py-2.5 border-b border-[var(--border)] flex items-center justify-between gap-2">
        <h2 class="text-sm sm:text-base font-bold">1. Populated v8r (Right Chest) &amp; v8l (Left Chest) Bases — Open-Bench Assembly Map</h2>
        <span class="text-xs text-emerald-400 font-semibold">Both USB-C DOWN · Unified Firmware</span>
      </div>
      <div class="svg-card p-2 bg-[#020617]" data-title="ArmoryClicker v8r &amp; v8l — Populated Side-by-Side Open-Bench Assembly Map">
        {pop_svg}
      </div>
      <div class="px-4 py-1.5 bg-[var(--background)]/60 border-t border-[var(--border)] text-xs text-[var(--muted-foreground)] flex flex-wrap justify-between gap-x-3 gap-y-0.5">
        <span>Tap diagram to zoom full-screen</span>
        <span>v8r = Right chest (+X mic toward Polar) · v8l = Left chest (-X mic toward Polar, D0–D5 pass flat under XIAO!)</span>
      </div>
    </section>

    <!-- 2. 4x Dual-Bay Real-Metal Macro -->
    <section class="bg-[var(--card)] border border-[var(--border)] rounded-xl overflow-hidden">
      <div class="px-4 py-2.5 border-b border-[var(--border)] flex items-center justify-between gap-2">
        <h2 class="text-sm sm:text-base font-bold">2. 4× Macro Close-Up — Bay A (Q1 + R3) &amp; Bay B (D1 + R1/R2 Wrapped Rails)</h2>
        <span class="text-xs text-sky-400 font-semibold">Real Steel Bends &amp; Wetted Fillets</span>
      </div>
      <div class="svg-card p-2 bg-[#020617]" data-title="4× Macro Real-Metal Assembly: Bay A (Q1+R3) &amp; Bay B (D1+R1/R2)">
        {macro_svg}
      </div>
      <div class="px-4 py-1.5 bg-[var(--background)]/60 border-t border-[var(--border)] text-xs text-[var(--muted-foreground)] flex flex-wrap justify-between gap-x-3 gap-y-0.5">
        <span>Tap to inspect every stripped wire tip, steel bend, and solder fillet</span>
        <span>Short 1.15 mm midsection nubs hold parts for gluing while keeping every joint open to the iron</span>
      </div>
    </section>

    <!-- 3. Master Wire Color Legend & Power Budget -->
    <section class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-4 space-y-3">
      <h2 class="text-sm sm:text-base font-bold">3. Master Wire Color Legend &amp; Power Budget</h2>
      <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2 text-xs">
        <div class="p-2.5 rounded-lg border border-[var(--border)] flex items-center gap-2.5">
          <span class="w-5 h-5 rounded bg-red-500 shrink-0 border border-white/20"></span>
          <div><div class="font-bold">RED / BLK (30 AWG FEP)</div><div class="text-[var(--muted-foreground)]">Power: BAT+ (3.7–4.2 V) &amp; GND</div></div>
        </div>
        <div class="p-2.5 rounded-lg border border-[var(--border)] flex items-center gap-2.5">
          <span class="w-5 h-5 rounded bg-slate-400 shrink-0 border border-white/20"></span>
          <div><div class="font-bold">R1 / R2 UNCLIPPED LEGS</div><div class="text-[var(--muted-foreground)]">Bare steel leads wrapped into BAT+ &amp; GND rail keepers</div></div>
        </div>
        <div class="p-2.5 rounded-lg border border-[var(--border)] flex items-center gap-2.5">
          <span class="w-5 h-5 rounded bg-teal-500 shrink-0 border border-white/20"></span>
          <div><div class="font-bold">SIGNAL (30 AWG FEP)</div><div class="text-[var(--muted-foreground)]">D0 cyan · D1 blue · D10 yellow · M- pink</div></div>
        </div>
        <div class="p-2.5 rounded-lg border border-[var(--border)] flex items-center gap-2.5">
          <span class="w-5 h-5 rounded bg-purple-500 shrink-0 border border-white/20"></span>
          <div><div class="font-bold">28 AWG ENAMEL (I2S MIC)</div><div class="text-[var(--muted-foreground)]">D2 SCK · D3 WS · D4 SD · D5 VDD</div></div>
        </div>
      </div>
      <p class="text-xs text-[var(--muted-foreground)]">
        <strong>Power &amp; Firmware Note:</strong> Both <code>v8r</code> and <code>v8l</code> flash the exact same <code>FW Rev v3.6.2</code> binary. <code>1034</code> motor (~75 mA @ 3.7 V, <code>&gt;= 150 ms</code>) draws off <code>BAT+</code> via <code>Q1</code>; <code>INMP441</code> (~1.4 mA) is power-gated by <code>D5/GPIO23</code> for <code>~24 µA</code> deep sleep.
      </p>
    </section>

    <!-- 4. Polarity & Orientation SVG Cards -->
    <section class="bg-[var(--card)] border border-[var(--border)] rounded-xl overflow-hidden">
      <div class="px-4 py-2.5 border-b border-[var(--border)]">
        <h2 class="text-sm sm:text-base font-bold">4. Don't Wire It Backwards! — Polarity &amp; Left/Right Orientation Cards</h2>
      </div>
      <div class="svg-card p-2 bg-[#0b1220]" data-svg-kind="schematic" data-title="Polarity &amp; Orientation Cards (Q1, D1, R1–R3, MK1, SW1)">
        {pol_svg}
      </div>
      <div class="px-4 py-1.5 bg-[var(--background)]/60 border-t border-[var(--border)] text-xs text-[var(--muted-foreground)] flex flex-wrap justify-between gap-x-3 gap-y-0.5">
        <span>Tap card to zoom full-screen</span>
        <span>SW1 uses the 6 mm stem (Box 1) · Always clip the 2 OUTER legs (EAST on v8r, WEST on v8l)</span>
      </div>
    </section>

    <!-- 5. Interactive Open-Bench Checklist -->
    <section class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-4 space-y-3">
      <h2 class="text-sm sm:text-base font-bold">5. Step-by-Step Open-Bench Build Checklist (Zero Lid Wires!)</h2>
      <div class="space-y-2 text-xs sm:text-sm">
        <label class="flex items-start gap-2.5 p-2.5 rounded-lg border border-[var(--border)] cursor-pointer">
          <input type="checkbox" data-step="v8-1" class="mt-0.5 accent-emerald-500" />
          <span><strong>Phase 1 — Print Matching Pair (`v8r` or `v8l`) &amp; Bench Prep:</strong> Open <code>N:\\Documents\\Antigravity\\Armory Clicker\\</code> in Flash Studio. Slice Base (<code>armoryclicker_v8r_base.step</code> or <code>v8l_base.step</code>) with <strong><code>PETG - Anti-Stringing</code></strong> + <strong><code>PETG - Strength Supports 0.20mm</code></strong>, and its matching Smooth Lid (<code>v8r_lid.step</code> or <code>v8l_lid.step</code> — NOT interchangeable because LED windows &amp; paddles are side-specific!) with <strong><code>PETG - Strength 0.20mm</code></strong> (100% support-free). Pre-solder flat <code>30 AWG</code> leads onto XIAO underside <code>BAT+</code> / <code>BAT-</code> pointing north. <strong>If building <code>v8l</code>:</strong> also pre-solder <code>D0–D5</code> leads flat onto XIAO's <strong>bottom castellated pads</strong> pointing LEFT so all 6 glide effortlessly through the <code>1.30 mm</code> under-XIAO trough! Bridge <code>L/R → GND</code> on <code>INMP441</code>. Clip the 2 outer legs off a <strong><code>6 mm</code> stem</strong> switch (EAST on <code>v8r</code>, WEST on <code>v8l</code>) and bend the 2 inner legs flat.</span>
        </label>
        <label class="flex items-start gap-2.5 p-2.5 rounded-lg border border-[var(--border)] cursor-pointer">
          <input type="checkbox" data-step="v8-2" class="mt-0.5 accent-emerald-500" />
          <span><strong>Phase 2 — Seat Bay B Discretes &amp; Wrap R1/R2 Steel Rails:</strong> Drop <code>R1 (220 kΩ)</code> into the bottom lane and <code>R2 (220 kΩ)</code> into the upper lane of Bay B between their <code>0.90 mm</code> midsection nubs. Wrap <code>R1</code>'s unclipped outer leg <code>90°</code> DOWN &amp; inward through the <code>BAT+</code> keeper (<code>Y=-17.55</code>) and <code>R2</code>'s outer leg <code>90°</code> UP &amp; inward through the <code>GND</code> keeper (<code>Y=-8.85</code>). Bend <code>R1</code>'s inner leg <code>90°</code> UP onto <code>R2</code>'s inner leg in the open <code>2.70 mm</code> <code>A0</code> bay. Drop vertical <code>D1</code> between its twin nubs with the <strong>silver <code>K</code> stripe AT THE BOTTOM</strong> resting squarely on <code>R1</code>'s <code>BAT+</code> rail.</span>
        </label>
        <label class="flex items-start gap-2.5 p-2.5 rounded-lg border border-[var(--border)] cursor-pointer">
          <input type="checkbox" data-step="v8-3" class="mt-0.5 accent-emerald-500" />
          <span><strong>Phase 3 — Seat Bay A Haptic Driver (`Q1` + `R3`):</strong> Drop <code>Q1</code> (BOJACK <code>2N2222</code>) <strong>FLAT FACE UP, LEGS POINTING DOWN (<code>-Y</code>)</strong> between its top-center Bay A nubs (on BOTH <code>v8r</code> and <code>v8l</code>: Left = <code>E</code>, Middle = <code>B</code>, Right = <code>C</code>!). Drop <code>R3 (330 Ω)</code> horizontally right along the grounded XIAO backstop below its <code>R3-N</code> midsection nub. Keep hot glue off bare metal leads until after soldering.</span>
        </label>
        <label class="flex items-start gap-2.5 p-2.5 rounded-lg border border-[var(--border)] cursor-pointer">
          <input type="checkbox" data-step="v8-4" class="mt-0.5 accent-emerald-500" />
          <span><strong>Phase 4 — Seat Modules Flat in Base:</strong> Feed XIAO's <code>BAT+/BAT-</code> wires through the backstop arch (and on <code>v8l</code>, lay the pre-soldered <code>D0–D5</code> leads flat into the <code>1.30 mm</code> under-XIAO channel) and seat XIAO onto its 4 corner ledges. Peel &amp; press the <code>1034</code> motor into its <code>0.60 mm</code> center floor pocket (leads exiting toward Bay A). Drop <code>INMP441</code> pads-UP onto its <code>Z=6.15 mm</code> perimeter shelf (<code>GND/VDD/SD</code> facing center bay, capping the open-top mic U-trench flat!). Seat <code>SW1</code> upright in its cradle (clipped outer knees drop into twin <code>0.60 mm</code> outer wall reliefs).</span>
        </label>
        <label class="flex items-start gap-2.5 p-2.5 rounded-lg border border-[var(--border)] cursor-pointer">
          <input type="checkbox" data-step="v8-5" class="mt-0.5 accent-emerald-500" />
          <span><strong>Phase 5 — Solder 1-on-1 Fillets (Bay A + Bay B + Signals):</strong> Solder <code>D1-K → B3</code> on <code>BAT+</code>, <code>1034 M- → Q1-C (M1)</code>, and run a <code>24 mm</code> pink wire from <code>Q1-C (M2) → D1-A</code> (top endcap). Solder <code>XIAO D10 → R3</code> (<code>H1</code>) and a short <code>6 mm</code> yellow jumper from <code>R3</code>'s other leg to <code>Q1-B</code>. Run <code>1034 M+ → B2</code>, <code>XIAO BAT+ → B1</code>, <code>XIAO D0 → A0</code>, <code>XIAO D1 → SW1</code> bottom-inner leg (<code>S1</code>), <code>SW1</code> top-inner leg + <code>XIAO BAT- → G2</code>, <code>XIAO GND → G1</code>, <code>Q1-E + MK1 GND → G3</code>, and 4 short <code>28 AWG</code> enamel mic leads (<code>D5/D4/D3/D2 → VDD/SD/WS/SCK</code>).</span>
        </label>
        <label class="flex items-start gap-2.5 p-2.5 rounded-lg border border-[var(--border)] cursor-pointer">
          <input type="checkbox" data-step="v8-6" class="mt-0.5 accent-emerald-500" />
          <span><strong>Phase 6 — Mandatory 3-Point Smoke Test (Before LiPo &amp; USB):</strong> (1) DMM Ohms <code>BAT+</code> to <code>GND</code> &gt; <code>100 kΩ</code>. (2) DMM Diode: Black on <code>BAT+</code> rail, Red on <code>Q1-C (M1)</code> reads <code>~0.55 V</code> (reverse = OL). (3) DMM Continuity across <code>XIAO D1</code> and <code>GND</code> = OL at rest, <code>&lt; 2 Ω</code> clicking <code>SW1</code>. Drop in <code>LP502030</code> and solder <code>LiPo+ → B1</code>, <code>LiPo- → G1</code>.</span>
        </label>
        <label class="flex items-start gap-2.5 p-2.5 rounded-lg border border-[var(--border)] cursor-pointer">
          <input type="checkbox" data-step="v8-7" class="mt-0.5 accent-emerald-500" />
          <span><strong>Phase 7 — Live Open-Bench Test &amp; Snap Matching Empty Lid:</strong> With Lid STILL OFF, plug in USB-C (pointing straight down; zero XIAO pushback against grounded backstop), test button click / voice clip / <code>150 ms</code> haptic buzz live, then snap the matching <code>v8r</code> or <code>v8l</code> Smooth Lid straight down until both slotted <code>0.46 mm</code> cantilever tabs click home!</span>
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
    const KEY = "armoryclicker.v80.guide.v1";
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


def rasterize_svgs(svg_items):
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for svg_str, png_path, w, h in svg_items:
            page = browser.new_page(viewport={"width": w, "height": h}, device_scale_factor=2)
            page.set_content(f'<html><body style="margin:0;background:#020617">{svg_str}</body></html>')
            page.screenshot(path=png_path, full_page=True)
            page.close()
        browser.close()


def main():
    os.makedirs(ARTIFACT_DIR, exist_ok=True)
    pop_svg = build_populated_svg()
    macro_svg = build_discrete_macro_svg()

    pop_svg_path = os.path.join(ARTIFACT_DIR, "v8_populated_bench.svg")
    pop_png_path = os.path.join(ARTIFACT_DIR, "v8_populated_bench.png")
    macro_svg_path = os.path.join(ARTIFACT_DIR, "v8_discrete_macro.svg")
    macro_png_path = os.path.join(ARTIFACT_DIR, "v8_discrete_macro.png")
    guide_path = os.path.join(ARTIFACT_DIR, "armoryclicker_v8_wiring_guide.html")

    with open(pop_svg_path, "w", encoding="utf-8") as fp:
        fp.write(pop_svg)
    with open(macro_svg_path, "w", encoding="utf-8") as fp:
        fp.write(macro_svg)
    with open(guide_path, "w", encoding="utf-8") as fp:
        fp.write(build_wiring_guide_html(pop_svg, macro_svg))

    rasterize_svgs([
        (pop_svg, pop_png_path, 1580, 720),
        (macro_svg, macro_png_path, 1180, 620),
    ])
    print("Generated:", pop_png_path, macro_png_path, guide_path)


if __name__ == "__main__":
    main()
