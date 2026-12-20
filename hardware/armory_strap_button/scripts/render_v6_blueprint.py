"""
render_v6_blueprint.py
Generates ArmoryClicker v6.0 right-handed bench wiring blueprint (SVG + PNG)
and interactive checklist guide (armoryclicker_v6_wiring_guide.html, DRC 45).
"""

import os
from playwright.sync_api import sync_playwright

ARTIFACT_DIR = r"C:\Users\davef\.gemini\antigravity\brain\2a11fd21-5022-47e8-9ccf-3ab88dc8e9eb"
ENC_L, ENC_W = 48.80, 38.60


def build_p1_svg(width=540, height=440):
    """P1 Front Housing lying FACE-DOWN (open cavity UP): x_print = 48.80 - x_cad, y = y_cad (+Y UP)."""
    s = 9.2
    ox, oy = 46, 222  # origin in SVG (x_print=0, y=0)

    def px(x_cad):
        return ox + (ENC_L - x_cad) * s

    def py(y_cad):
        return oy - y_cad * s

    def rect_cad(x0, x1, y0, y1, fill, stroke="#475569", sw=1.2, rx=2, dash=""):
        sx0, sx1 = min(px(x0), px(x1)), max(px(x0), px(x1))
        sy0, sy1 = min(py(y0), py(y1)), max(py(y0), py(y1))
        da = f' stroke-dasharray="{dash}"' if dash else ""
        return f'<rect x="{sx0:.1f}" y="{sy0:.1f}" width="{sx1-sx0:.1f}" height="{sy1-sy0:.1f}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{da}/>'

    out = [
        f'<svg viewBox="0 0 {width} {height}" xmlns="http://www.w3.org/2000/svg" style="background:#0f172a;border-radius:10px;font-family:system-ui,Segoe UI,sans-serif">',
        f'<text x="{width/2}" y="22" fill="#f8fafc" font-size="14" font-weight="700" text-anchor="middle">P1 FRONT HOUSING — FACE DOWN ON BENCH (LOOKING INSIDE)</text>',
        f'<text x="{width/2}" y="38" fill="#94a3b8" font-size="11" text-anchor="middle">+Y Top (Bus Bars &amp; Paddle) · -Y Bottom (USB-C &amp; MK1) · Right-Handed Match</text>',
        # Outer body
        rect_cad(0, ENC_L, -19.3, 19.3, "#1e293b", "#38bdf8", 2.0, rx=18),
        # Inner cavity
        rect_cad(4.30, 44.32, -16.60, 16.00, "#0b1220", "#334155", 1.2, rx=8),
        # XIAO ESP32-C6 zone (bottom-left in print view)
        rect_cad(26.32, 44.10, -16.38, 4.58, "#172554", "#60a5fa", 1.6, rx=4),
        f'<text x="{(px(26.32)+px(44.10))/2:.1f}" y="{py(-6.0):.1f}" fill="#93c5fd" font-size="12" font-weight="700" text-anchor="middle">XIAO C6</text>',
        f'<text x="{(px(26.32)+px(44.10))/2:.1f}" y="{py(-8.0):.1f}" fill="#cbd5e1" font-size="9.5" text-anchor="middle">(4 piers, USB-C ↓)</text>',
        # USB-C slot
        rect_cad(29.71, 40.71, -19.30, -16.60, "#0f172a", "#f59e0b", 1.8, rx=4),
        f'<text x="{px(35.21):.1f}" y="{py(-17.95)+3:.1f}" fill="#fbbf24" font-size="9" font-weight="700" text-anchor="middle">USB-C</text>',
        # 2x +Y anti-pushout backstops
        rect_cad(26.20, 30.20, 4.62, 5.42, "#f97316", "#fed7aa", 1.0, rx=1),
        rect_cad(40.20, 44.20, 4.62, 5.42, "#f97316", "#fed7aa", 1.0, rx=1),
        f'<text x="{px(35.21):.1f}" y="{py(5.0)+3:.1f}" fill="#fdba74" font-size="8.5" font-weight="700" text-anchor="middle">BACKSTOPS (+Y WALL)</text>',
        # Isolated SW1 paddle outline (top-left)
        rect_cad(22.20, 43.80, 6.30, 15.80, "rgba(34,197,94,0.08)", "#22c55e", 1.2, rx=8, dash="5,3"),
        rect_cad(35.43, 41.77, 7.88, 14.22, "#14532d", "#4ade80", 1.4, rx=3),
        f'<text x="{px(38.60):.1f}" y="{py(11.05)+3:.1f}" fill="#bbf7d0" font-size="10" font-weight="700" text-anchor="middle">SW1</text>',
        f'<text x="{px(33.40):.1f}" y="{py(14.80):.1f}" fill="#86efac" font-size="8.5" text-anchor="middle">ISOLATED PADDLE (0 XIAO overlap)</text>',
        # MK1 cup (bottom-right)
        f'<circle cx="{px(13.80):.1f}" cy="{py(-7.90):.1f}" r="{7.20*s:.1f}" fill="#1e1b4b" stroke="#a78bfa" stroke-width="1.8"/>',
        f'<text x="{px(13.80):.1f}" y="{py(-7.40):.1f}" fill="#ddd6fe" font-size="11" font-weight="700" text-anchor="middle">MK1 INMP441</text>',
        f'<text x="{px(13.80):.1f}" y="{py(-9.40):.1f}" fill="#c4b5fd" font-size="9" text-anchor="middle">GND top-left · -Y snorkel</text>',
        # Snorkel arrow
        f'<line x1="{px(13.80):.1f}" y1="{py(-10.5):.1f}" x2="{px(2.50):.1f}" y2="{py(-17.40):.1f}" stroke="#a78bfa" stroke-width="2" stroke-dasharray="4,3"/>',
        # === ANCHORED BUS-BAR DECK (TOP-RIGHT) ===
        # BAT+ bus bar
        f'<line x1="{px(21.50):.1f}" y1="{py(14.60):.1f}" x2="{px(6.00):.1f}" y2="{py(14.60):.1f}" stroke="#ef4444" stroke-width="4.5" stroke-linecap="round"/>',
        f'<text x="{px(13.8):.1f}" y="{py(15.55):.1f}" fill="#fca5a5" font-size="9.5" font-weight="700" text-anchor="middle">BAT+ BUS BAR (straight Cu lead)</text>',
        # GND bus bar
        f'<line x1="{px(23.50):.1f}" y1="{py(1.60):.1f}" x2="{px(6.00):.1f}" y2="{py(1.60):.1f}" stroke="#94a3b8" stroke-width="4.5" stroke-linecap="round"/>',
        f'<text x="{px(14.5):.1f}" y="{py(0.55):.1f}" fill="#cbd5e1" font-size="9.5" font-weight="700" text-anchor="middle">GND BUS BAR (straight Cu lead)</text>',
        # M- bus bar
        f'<line x1="{px(21.60):.1f}" y1="{py(5.20):.1f}" x2="{px(17.60):.1f}" y2="{py(5.20):.1f}" stroke="#ec4899" stroke-width="4.5" stroke-linecap="round"/>',
        f'<text x="{px(19.60):.1f}" y="{py(4.05):.1f}" fill="#f9a8d4" font-size="9" font-weight="700" text-anchor="middle">M- BAR</text>',
        # R1, R2, R3 cradles
        rect_cad(6.00, 15.00, 10.60, 13.00, "#7c2d12", "#fb923c", 1.3, rx=4),
        f'<text x="{px(10.50):.1f}" y="{py(11.80)+3:.1f}" fill="#ffedd5" font-size="9.5" font-weight="700" text-anchor="middle">R1 220kΩ</text>',
        rect_cad(6.00, 15.00, 6.90, 9.30, "#7c2d12", "#fb923c", 1.3, rx=4),
        f'<text x="{px(10.50):.1f}" y="{py(8.10)+3:.1f}" fill="#ffedd5" font-size="9.5" font-weight="700" text-anchor="middle">R2 220kΩ</text>',
        rect_cad(6.00, 15.00, 3.20, 5.60, "#713f12", "#facc15", 1.3, rx=4),
        f'<text x="{px(10.50):.1f}" y="{py(4.40)+3:.1f}" fill="#fef9c3" font-size="9.5" font-weight="700" text-anchor="middle">R3 330Ω</text>',
        # A0 post
        rect_cad(15.60, 17.20, 8.80, 10.80, "#083344", "#22d3ee", 1.4, rx=3),
        f'<text x="{px(16.40):.1f}" y="{py(9.80)+3:.1f}" fill="#a5f3fc" font-size="8.5" font-weight="700" text-anchor="middle">A0</text>',
        # D1 SMA diode
        rect_cad(18.20, 21.40, 7.40, 13.00, "#4c1d95", "#c084fc", 1.5, rx=3),
        f'<line x1="{px(21.3):.1f}" y1="{py(12.2):.1f}" x2="{px(18.3):.1f}" y2="{py(12.2):.1f}" stroke="#f8fafc" stroke-width="2.5"/>',
        f'<text x="{px(19.80):.1f}" y="{py(10.20)+3:.1f}" fill="#f3e8ff" font-size="9" font-weight="700" text-anchor="middle">D1</text>',
        f'<text x="{px(19.80):.1f}" y="{py(8.40):.1f}" fill="#e9d5ff" font-size="7.5" text-anchor="middle">K↑ A↓</text>',
        # Legend footer
        f'<text x="{width/2}" y="{height-16}" fill="#94a3b8" font-size="10" text-anchor="middle">D1 Cathode (K, DMM Black = 0.55 V) → BAT+ (UP) · Anode (A) → M- (DOWN) · Zero 3-way T/Y splices!</text>',
        '</svg>',
    ]
    return "\n".join(out)


def build_p2_svg(width=540, height=440):
    """P2 Chest Backplate lying CHEST-DOWN (open cavity UP): true right-handed (x = x_cad, y = y_cad, +Y UP)."""
    s = 7.4
    ox, oy = 90, 222  # handles wings X=-9.05..+57.85

    def px(x_cad):
        return ox + x_cad * s

    def py(y_cad):
        return oy - y_cad * s

    def rect_cad(x0, x1, y0, y1, fill, stroke="#475569", sw=1.2, rx=2, dash=""):
        sx0, sx1 = min(px(x0), px(x1)), max(px(x0), px(x1))
        sy0, sy1 = min(py(y0), py(y1)), max(py(y0), py(y1))
        da = f' stroke-dasharray="{dash}"' if dash else ""
        return f'<rect x="{sx0:.1f}" y="{sy0:.1f}" width="{sx1-sx0:.1f}" height="{sy1-sy0:.1f}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{da}/>'

    out = [
        f'<svg viewBox="0 0 {width} {height}" xmlns="http://www.w3.org/2000/svg" style="background:#0f172a;border-radius:10px;font-family:system-ui,Segoe UI,sans-serif">',
        f'<text x="{width/2}" y="22" fill="#f8fafc" font-size="14" font-weight="700" text-anchor="middle">P2 CHEST BACKPLATE — CHEST DOWN ON BENCH (CLEAN DECK!)</text>',
        f'<text x="{width/2}" y="38" fill="#94a3b8" font-size="11" text-anchor="middle">+Y Top (Q1 &amp; SW1 Post) · -Y Bottom (1034 Motor) · Wings 66.9 mm</text>',
        # Strap wings
        rect_cad(-9.05, 0.0, -19.3, 19.3, "#1e293b", "#475569", 1.4, rx=5),
        rect_cad(ENC_L, ENC_L + 9.05, -19.3, 19.3, "#1e293b", "#475569", 1.4, rx=5),
        # Pod outer & cavity
        rect_cad(0, ENC_L, -19.3, 19.3, "#1e293b", "#38bdf8", 2.0, rx=16),
        rect_cad(4.30, 44.32, -16.60, 16.00, "#0b1220", "#334155", 1.2, rx=7),
        # LP502030 LiPo Bay 1
        rect_cad(4.70, 24.62, -16.20, 14.55, "#1f2937", "#64748b", 1.4, rx=4),
        f'<text x="{px(14.66):.1f}" y="{py(0.0):.1f}" fill="#e2e8f0" font-size="11" font-weight="700" text-anchor="middle">LP502030</text>',
        f'<text x="{px(14.66):.1f}" y="{py(-2.4):.1f}" fill="#94a3b8" font-size="9.5" text-anchor="middle">250 mAh LiPo</text>',
        # DIV1 divider + open book-hinge notch
        rect_cad(24.90, 26.10, -16.60, 5.60, "#475569", "#94a3b8", 1.0, rx=1),
        rect_cad(24.90, 26.10, 5.60, 15.00, "#0f172a", "#22c55e", 1.4, rx=1, dash="4,2"),
        # EMPTY 4.04 mm canyon under XIAO north half
        rect_cad(26.50, 43.90, -4.50, 4.58, "rgba(34,197,94,0.09)", "#22c55e", 1.3, rx=4, dash="5,3"),
        f'<text x="{px(35.20):.1f}" y="{py(0.7):.1f}" fill="#86efac" font-size="9.5" font-weight="700" text-anchor="middle">EMPTY 4.0 mm CANYON</text>',
        f'<text x="{px(35.20):.1f}" y="{py(-1.6):.1f}" fill="#bbf7d0" font-size="8.5" text-anchor="middle">Clear room under XIAO BAT+/BAT-</text>',
        # 1034 Coin Haptic Motor
        f'<circle cx="{px(35.21):.1f}" cy="{py(-10.90):.1f}" r="{5.30*s:.1f}" fill="#3b0764" stroke="#d946ef" stroke-width="1.8"/>',
        f'<text x="{px(35.21):.1f}" y="{py(-10.3):.1f}" fill="#f5d0fe" font-size="10" font-weight="700" text-anchor="middle">1034</text>',
        f'<text x="{px(35.21):.1f}" y="{py(-12.5):.1f}" fill="#f0abfc" font-size="8.5" text-anchor="middle">150ms min</text>',
        # Q1 BOJACK 2N2222 (E-B-C flat face UP, legs pointing LEFT -X!)
        rect_cad(27.60, 32.60, 8.45, 13.45, "#0c4a6e", "#38bdf8", 1.6, rx=3),
        f'<text x="{px(30.10):.1f}" y="{py(11.3):.1f}" fill="#e0f2fe" font-size="9" font-weight="700" text-anchor="middle">Q1</text>',
        f'<text x="{px(30.10):.1f}" y="{py(9.6):.1f}" fill="#bae6fd" font-size="7.5" text-anchor="middle">FLAT UP</text>',
        # Q1 legs pointing LEFT (-X)
        f'<line x1="{px(27.60):.1f}" y1="{py(12.40):.1f}" x2="{px(24.00):.1f}" y2="{py(12.40):.1f}" stroke="#cbd5e1" stroke-width="2.4"/>',
        f'<text x="{px(23.20):.1f}" y="{py(12.40)+3:.1f}" fill="#e2e8f0" font-size="9" font-weight="700" text-anchor="end">E→GND</text>',
        f'<line x1="{px(27.60):.1f}" y1="{py(10.95):.1f}" x2="{px(24.00):.1f}" y2="{py(10.95):.1f}" stroke="#facc15" stroke-width="2.4"/>',
        f'<text x="{px(23.20):.1f}" y="{py(10.95)+3:.1f}" fill="#fde047" font-size="9" font-weight="700" text-anchor="end">B→R3</text>',
        f'<line x1="{px(27.60):.1f}" y1="{py(9.50):.1f}" x2="{px(24.00):.1f}" y2="{py(9.50):.1f}" stroke="#ec4899" stroke-width="2.4"/>',
        f'<text x="{px(23.20):.1f}" y="{py(9.50)+3:.1f}" fill="#f9a8d4" font-size="9" font-weight="700" text-anchor="end">C→M-</text>',
        # SW1 Plunger post
        f'<circle cx="{px(38.60):.1f}" cy="{py(11.05):.1f}" r="{2.00*s:.1f}" fill="#14532d" stroke="#4ade80" stroke-width="1.8"/>',
        f'<text x="{px(38.60):.1f}" y="{py(14.5):.1f}" fill="#86efac" font-size="8.5" font-weight="700" text-anchor="middle">SW1 POST</text>',
        f'<text x="{px(38.60):.1f}" y="{py(13.2):.1f}" fill="#bbf7d0" font-size="7.5" text-anchor="middle">0.24mm gap</text>',
        # Footer
        f'<text x="{width/2}" y="{height-16}" fill="#94a3b8" font-size="10" text-anchor="middle">BOJACK 2N2222 (legs down, facing flat): E-B-C → Rotate legs LEFT: Top=E, Mid=B, Bot=C · 1 wire per leg!</text>',
        '</svg>',
    ]
    return "\n".join(out)


def main():
    p1_svg = build_p1_svg()
    p2_svg = build_p2_svg()

    combined_svg = f'''<svg viewBox="0 0 1120 470" xmlns="http://www.w3.org/2000/svg" style="background:#020617;font-family:system-ui,Segoe UI,sans-serif">
  <text x="560" y="24" fill="#f8fafc" font-size="16" font-weight="700" text-anchor="middle">ArmoryClicker v6.0 — Clean-Deck + Anchored Bus-Bar Wiring Blueprint (True Right-Handed Bench View)</text>
  <g transform="translate(15,30)">{p1_svg.replace('<svg viewBox="0 0 540 440" xmlns="http://www.w3.org/2000/svg" style="background:#0f172a;border-radius:10px;font-family:system-ui,Segoe UI,sans-serif">', '<g>').replace('</svg>', '</g>')}</g>
  <g transform="translate(565,30)">{p2_svg.replace('<svg viewBox="0 0 540 440" xmlns="http://www.w3.org/2000/svg" style="background:#0f172a;border-radius:10px;font-family:system-ui,Segoe UI,sans-serif">', '<g>').replace('</svg>', '</g>')}</g>
</svg>'''

    svg_path = os.path.join(ARTIFACT_DIR, "v60_wiring_blueprint.svg")
    png_path = os.path.join(ARTIFACT_DIR, "v60_wiring_blueprint.png")
    with open(svg_path, "w", encoding="utf-8") as fp:
        fp.write(combined_svg)

    html = f'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>ArmoryClicker v6.0 — Wiring &amp; Build Guide</title>
<style>
  :root {{ color-scheme: dark; }}
  body {{ margin:0; padding:16px; background:#020617; color:#e2e8f0; font-family:system-ui,-apple-system,Segoe UI,sans-serif; max-width:1160px; margin-inline:auto; }}
  h1 {{ font-size:1.35rem; margin:0 0 6px; color:#f8fafc; }}
  h2 {{ font-size:1.05rem; margin:18px 0 8px; color:#38bdf8; }}
  .sub {{ color:#94a3b8; font-size:0.9rem; margin:0 0 14px; }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(300px,1fr)); gap:12px; }}
  .svg-card {{ background:#0f172a; border:1px solid #1e293b; border-radius:12px; padding:10px; cursor:zoom-in; overflow:hidden; }}
  .svg-card svg {{ width:100%; height:auto; display:block; }}
  .step {{ display:flex; align-items:flex-start; gap:10px; padding:10px 12px; margin:6px 0; background:#0f172a; border:1px solid #1e293b; border-radius:10px; font-size:0.92rem; line-height:1.4; }}
  .step input {{ width:18px; height:18px; margin-top:2px; accent-color:#22c55e; flex:none; }}
  .note {{ background:#172554; border:1px solid #1d4ed8; border-radius:10px; padding:10px 12px; font-size:0.88rem; margin:12px 0; }}
  button {{ background:#1e293b; color:#e2e8f0; border:1px solid #334155; padding:6px 12px; border-radius:8px; cursor:pointer; font-size:0.85rem; }}
  button:hover {{ background:#334155; }}
  #lightbox {{ display:none; position:fixed; inset:0; background:rgba(2,6,23,0.92); z-index:99; align-items:center; justify-content:center; padding:16px; }}
  #lightbox.open {{ display:flex; }}
  #lightbox svg {{ max-width:96vw; max-height:92vh; width:auto; height:auto; }}
</style>
</head>
<body>
  <h1>ArmoryClicker v6.0 — Clean-Deck + Anchored Bus-Bar Build Guide</h1>
  <p class="sub">Zero floating 3-way T/Y splices · Button isolated completely off XIAO · 4.04 mm empty canyon under BAT+/BAT- · 150 ms minimum haptic spin-up</p>
  <div class="note"><strong>Bench rule for BOJACK 2N2222 (200-pack):</strong> Facing flat plastic face with legs DOWN = <strong>E - B - C</strong>. Rotate flat face UP with legs pointing LEFT (-X) in P2 North Bay → <strong>Top = E (GND) · Mid = B (R3) · Bot = C (M-)</strong>.</div>

  <div class="grid">
    <div class="svg-card" data-zoom="1">{p1_svg}</div>
    <div class="svg-card" data-zoom="1">{p2_svg}</div>
  </div>

  <div style="display:flex;justify-content:space-between;align-items:center;margin-top:16px">
    <h2 style="margin:0">Step-by-Step Checklist</h2>
    <button id="reset-btn" type="button">Reset Progress</button>
  </div>

  <label class="step"><input type="checkbox" data-step="v6-1"/><span><strong>1. Verify D1 (SMA M7/ES1J) Cathode:</strong> Put DMM in Diode mode. Touch probes until reading ~0.55 V — <strong>BLACK probe = Cathode (K)</strong>. Mark K with a Sharpie stripe and pre-tack two 15 mm clipped resistor leads onto K and A.</span></label>
  <label class="step"><input type="checkbox" data-step="v6-2"/><span><strong>2. Press 3 Straight Copper Bus Bars into P1 Ceiling:</strong> Clip three straight solid resistor-lead offcuts (<code>BAT+</code> 16 mm, <code>GND</code> 18 mm, <code>M-</code> 5 mm) and snap them into the 3 grooved saddle rails above MK1.</span></label>
  <label class="step"><input type="checkbox" data-step="v6-3"/><span><strong>3. Drop R1, R2, R3, D1 into P1 Cradles:</strong> Seat <code>R1</code> (220 kΩ), <code>R2</code> (220 kΩ), <code>R3</code> (330 Ω), and <code>D1</code> (K UP → <code>BAT+</code>, A DOWN → <code>M-</code>). Solder each leg 1-on-1 directly to its anchored bus bar; twist R1+R2 left legs into the <code>A0</code> post.</span></label>
  <label class="step"><input type="checkbox" data-step="v6-4"/><span><strong>4. Install MK1, XIAO C6 &amp; SW1 inside P1:</strong> Seat MK1 (GND top-left, port down), wire D2/D3/D4/D5 (28 AWG enamel) + GND. Seat XIAO flat against all 4 ceiling piers &amp; the two +Y anti-pushout walls — test USB-C insertion right now (it cannot push back!). Glue upside-down SW1 in its isolated paddle cradle and wire D1 + GND.</span></label>
  <label class="step"><input type="checkbox" data-step="v6-5"/><span><strong>5. Populate P2 (Only 2 Parts!):</strong> Stick the <code>1034</code> coin motor into the bottom-right Ø10.6 mm pocket (north half under XIAO stays 100% empty!). Drop <code>Q1</code> (BOJACK 2N2222, flat UP, legs LEFT) into the North Bay cradle next to the SW1 post.</span></label>
  <label class="step"><input type="checkbox" data-step="v6-6"/><span><strong>6. Open-Book Final Join (1-on-1 Joints Only):</strong> Lay P1 and P2 open side-by-side. Connect <code>LiPo+</code>, <code>XIAO BAT+</code>, and <code>Motor+</code> each separately onto <code>BAT+</code> bar; <code>LiPo-</code>, <code>XIAO GND</code>, and <code>Q1-E</code> onto <code>GND</code> bar; <code>Motor-</code> and <code>Q1-C</code> onto <code>M-</code> bar; <code>Q1-B</code> → <code>R3</code> right leg; <code>XIAO D10</code> → <code>R3</code> left leg; <code>XIAO A0</code> → <code>A0</code> post.</span></label>
  <label class="step"><input type="checkbox" data-step="v6-7"/><span><strong>7. Bench Test Before Closing:</strong> Plug USB-C into P1 → verify click works crisply with zero preload, test <strong>150 ms</strong> Single/Double/Triple buzz on <code>http://192.168.1.34/</code>, verify <code>A0</code> voltage (~4.1–4.2 V) and mic level, then close P2 onto P1 (4.04 mm canyon absorbs slack cleanly).</span></label>

  <div id="lightbox"></div>
<script>
const KEY = "armory_v6_guide_steps";
const state = JSON.parse(localStorage.getItem(KEY) || "{{}}");
document.querySelectorAll('input[data-step]').forEach(cb => {{
  const id = cb.dataset.step;
  cb.checked = !!state[id];
  cb.addEventListener('change', () => {{ state[id] = cb.checked; localStorage.setItem(KEY, JSON.stringify(state)); }});
}});
document.getElementById('reset-btn').addEventListener('click', () => {{
  localStorage.removeItem(KEY);
  document.querySelectorAll('input[data-step]').forEach(cb => cb.checked = false);
}});
const lb = document.getElementById('lightbox');
document.querySelectorAll('.svg-card').forEach(card => {{
  card.addEventListener('click', () => {{ lb.innerHTML = card.innerHTML; lb.classList.add('open'); }});
}});
lb.addEventListener('click', () => lb.classList.remove('open'));
document.addEventListener('keydown', e => {{ if (e.key === 'Escape') lb.classList.remove('open'); }});
</script>
</body>
</html>'''

    guide_path = os.path.join(ARTIFACT_DIR, "armoryclicker_v6_wiring_guide.html")
    with open(guide_path, "w", encoding="utf-8") as fp:
        fp.write(html)

    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page(viewport={"width": 1160, "height": 520}, device_scale_factor=2)
        page.set_content(f"<html><body style='margin:0;background:#020617'>{combined_svg}</body></html>")
        page.locator("svg").screenshot(path=png_path)
        b.close()

    print("Wrote:", svg_path)
    print("Wrote:", png_path)
    print("Wrote:", guide_path)


if __name__ == "__main__":
    main()
