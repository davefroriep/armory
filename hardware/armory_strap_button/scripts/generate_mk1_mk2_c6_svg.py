"""
generate_mk1_mk2_c6_svg.py
Generates a studio-grade pure-vector SVG wiring blueprint showing exact
pin-to-pin wiring from MK1 (INMP441 Left/Mouth) -> MK2 (INMP441 Right/Cancel)
-> Seeed Studio XIAO ESP32-C6 (Belly-Down / Back Solder View) for ArmoryClicker
v3.13 (D2 Down & Out, -Y USB-C Clamshell Spine), plus a 2x PNG preview.
"""

import html
import os
import cairosvg

ARTIFACT_DIRS = (
    r"C:\Users\davef\.gemini\antigravity\brain\b68c5e17-a69b-4910-96ad-6b498629f262",
    r"C:\Users\davef\.gemini\antigravity\brain\073456a5-b87d-4645-b08e-5702af201feb",
)
WORKSPACE_DIR = r"N:\Documents\Antigravity\Strength and Conditioning\hardware\armory_strap_button"
OUT_SVG_WS = os.path.join(WORKSPACE_DIR, "armoryclicker_mk1_mk2_c6_wiring.svg")

NETS = {
    "PWR": {"color": "#dc2626", "label": "MIC_PWR (Red)",    "pill": "MIC_PWR -> D5 (GPIO23 • 0 µA Sleep)"},
    "SD":  {"color": "#d97706", "label": "MIC_SD (Amber)",   "pill": "MIC_SD -> D4 (GPIO22)"},
    "WS":  {"color": "#16a34a", "label": "MIC_WS (Green)",   "pill": "MIC_WS -> D3 (GPIO21)"},
    "SCK": {"color": "#7c3aed", "label": "MIC_SCK (Violet)", "pill": "MIC_SCK -> D2 (GPIO2)"},
    "GND": {"color": "#111827", "label": "MIC_GND (Black)",  "pill": "MIC_GND -> GND"},
}


def esc(s: str) -> str:
    return html.escape(str(s), quote=True)


def rounded_ortho_path(pts, r=10.0) -> str:
    """Build an SVG path string with rounded corners along orthogonal waypoints."""
    if len(pts) < 2:
        return ""
    if len(pts) == 2:
        return f"M {pts[0][0]:.1f} {pts[0][1]:.1f} L {pts[1][0]:.1f} {pts[1][1]:.1f}"
    parts = [f"M {pts[0][0]:.1f} {pts[0][1]:.1f}"]
    for i in range(1, len(pts) - 1):
        x0, y0 = pts[i - 1]
        x1, y1 = pts[i]
        x2, y2 = pts[i + 1]
        v1x, v1y = x1 - x0, y1 - y0
        v2x, v2y = x2 - x1, y2 - y1
        l1 = (v1x * v1x + v1y * v1y) ** 0.5
        l2 = (v2x * v2x + v2y * v2y) ** 0.5
        if l1 < 1e-3 or l2 < 1e-3:
            parts.append(f"L {x1:.1f} {y1:.1f}")
            continue
        rr = min(r, 0.45 * l1, 0.45 * l2)
        ax = x1 - (v1x / l1) * rr
        ay = y1 - (v1y / l1) * rr
        bx = x1 + (v2x / l2) * rr
        by = y1 + (v2y / l2) * rr
        parts.append(f"L {ax:.1f} {ay:.1f}")
        parts.append(f"Q {x1:.1f} {y1:.1f} {bx:.1f} {by:.1f}")
    parts.append(f"L {pts[-1][0]:.1f} {pts[-1][1]:.1f}")
    return " ".join(parts)


def wire_svg(pts, color, width=3.4, r=10.0, halo=True, dash=None) -> str:
    d = rounded_ortho_path(pts, r=r)
    out = []
    if halo:
        out.append(
            f'<path d="{d}" fill="none" stroke="#ffffff" stroke-width="{width + 4.4:.1f}" '
            f'stroke-linecap="round" stroke-linejoin="round" />'
        )
    dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
    out.append(
        f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{width:.1f}" '
        f'stroke-linecap="round" stroke-linejoin="round"{dash_attr} />'
    )
    return "\n".join(out)


def pill(x, y, text, fg="#ffffff", bg="#0f172a", border=None, font_size=12, pad_x=10, h=24, bold=True) -> str:
    w = max(44, len(text) * (font_size * 0.58) + 2 * pad_x)
    x0 = x - 0.5 * w
    y0 = y - 0.5 * h
    st = f'stroke="{border}" stroke-width="1.5"' if border else 'stroke="none"'
    fw = '700' if bold else '600'
    return (
        f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{h/2:.1f}" '
        f'fill="{bg}" {st} />'
        f'<text x="{x:.1f}" y="{y + font_size * 0.35:.1f}" text-anchor="middle" '
        f'font-family="Segoe UI, Arial, sans-serif" font-size="{font_size}" font-weight="{fw}" fill="{fg}">{esc(text)}</text>'
    )


def build_inmp441(cx, cy, unit_id, title_text, ch_badge_text, ch_badge_bg, ch_badge_fg, lr_target):
    """Render circular Ø14mm INMP441 PCB (solder/MEMS-can side UP, gold acoustic port DOWN), 90 deg CW."""
    r_cup = 104
    r_pcb = 88
    px_l = cx - 48
    px_r = cx + 48
    py_rows = [cy - 40, cy, cy + 40]

    elems = []
    elems.append(
        f'<circle cx="{cx}" cy="{cy}" r="{r_cup}" fill="#f0fdfa" stroke="#0d9488" stroke-width="2.2" stroke-dasharray="7 5" />'
    )
    elems.append(
        f'<text x="{cx}" y="{cy + r_cup + 15}" text-anchor="middle" '
        f'font-family="Segoe UI, Arial, sans-serif" font-size="11" font-weight="600" fill="#0f766e">'
        f'360° Lid Cup (Ø14.4 mm, 0.95 mm rim)</text>'
    )

    elems.append(
        f'<circle cx="{cx}" cy="{cy}" r="{r_pcb}" fill="#18181b" stroke="#ca8a04" stroke-width="2.4" />'
    )
    elems.append(
        f'<circle cx="{cx}" cy="{cy}" r="{r_pcb - 4}" fill="none" stroke="#3f3f46" stroke-width="1" />'
    )
    elems.append(
        f'<circle cx="{cx}" cy="{cy}" r="11" fill="none" stroke="#71717a" stroke-width="1.2" stroke-dasharray="3 3" opacity="0.65" />'
    )
    elems.append(
        f'<text x="{cx}" y="{cy + 67}" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" '
        f'font-size="10.5" font-weight="800" fill="#e2e8f0">{unit_id} (BACK UP)</text>'
    )

    left_pads = [
        ("GND", py_rows[0], "#cbd5e1"),
        ("VDD", py_rows[1], "#fca5a5"),
        ("SD",  py_rows[2], "#fcd34d"),
    ]
    right_pads = [
        ("L/R", py_rows[0], "#f8fafc"),
        ("WS",  py_rows[1], "#86efac"),
        ("SCK", py_rows[2], "#c4b5fd"),
    ]

    pad_coords = {}
    for pname, py, lcol in left_pads:
        pad_coords[pname] = (px_l, py)
        elems.append(f'<circle cx="{px_l}" cy="{py}" r="9.5" fill="#eab308" stroke="#713f12" stroke-width="1.6" />')
        elems.append(f'<circle cx="{px_l}" cy="{py}" r="3.4" fill="#ffffff" stroke="#713f12" stroke-width="1" />')
        elems.append(
            f'<text x="{px_l + 14}" y="{py + 4.5}" text-anchor="start" '
            f'font-family="Consolas, monospace" font-size="12.5" font-weight="700" fill="{lcol}">{pname}</text>'
        )

    for pname, py, lcol in right_pads:
        pad_coords[pname] = (px_r, py)
        elems.append(f'<circle cx="{px_r}" cy="{py}" r="9.5" fill="#eab308" stroke="#713f12" stroke-width="1.6" />')
        elems.append(f'<circle cx="{px_r}" cy="{py}" r="3.4" fill="#ffffff" stroke="#713f12" stroke-width="1" />')
        elems.append(
            f'<text x="{px_r - 14}" y="{py + 4.5}" text-anchor="end" '
            f'font-family="Consolas, monospace" font-size="12.5" font-weight="700" fill="{lcol}">{pname}</text>'
        )

    x_lr, y_lr = pad_coords["L/R"]
    if lr_target == "GND":
        x_gnd, y_gnd = pad_coords["GND"]
        jpts = [(x_lr, y_lr), (x_lr, y_lr - 22), (x_gnd, y_gnd - 22), (x_gnd, y_gnd)]
        elems.append(wire_svg(jpts, "#ffffff", width=5.4, r=7, halo=False))
        elems.append(wire_svg(jpts, "#0f172a", width=3.0, r=7, halo=False))
        elems.append(pill(cx, y_lr - 22, "L/R→GND", fg="#ffffff", bg="#0f172a", border="#e2e8f0", font_size=9.5, pad_x=6, h=17))
    else:
        x_vdd, y_vdd = pad_coords["VDD"]
        jpts = [
            (x_lr, y_lr),
            (x_lr, y_lr - 22),
            (x_vdd - 22, y_lr - 22),
            (x_vdd - 22, y_vdd),
            (x_vdd, y_vdd),
        ]
        elems.append(wire_svg(jpts, "#ffffff", width=5.4, r=7, halo=False))
        elems.append(wire_svg(jpts, "#dc2626", width=3.0, r=7, halo=False))
        elems.append(pill(cx + 8, y_lr - 22, "L/R→VDD", fg="#ffffff", bg="#dc2626", border="#fecaca", font_size=9.5, pad_x=6, h=17))

    elems.append(
        f'<rect x="{cx - 122}" y="{cy - r_cup - 48}" width="244" height="44" rx="8" fill="#f8fafc" />'
    )
    elems.append(
        f'<text x="{cx}" y="{cy - r_cup - 30}" text-anchor="middle" '
        f'font-family="Segoe UI, Arial, sans-serif" font-size="14" font-weight="800" fill="#0f172a">{esc(title_text)}</text>'
    )
    elems.append(pill(cx, cy - r_cup - 13, ch_badge_text, fg=ch_badge_fg, bg=ch_badge_bg, font_size=11, pad_x=10, h=20))

    return "\n".join(elems), pad_coords


def build_xiao_c6(cx, cy):
    """Render Seeed XIAO ESP32-C6 Back / Belly-Down view (Antenna TOP, USB-C BOTTOM)."""
    w, h = 330, 360
    x0, y0 = cx - 0.5 * w, cy - 0.5 * h
    px_l = x0 + 14
    px_r = x0 + w - 14
    py_rows = [y0 + 42 + i * 46 for i in range(7)]

    elems = []
    elems.append(
        f'<text x="{cx}" y="{y0 - 30}" text-anchor="middle" '
        f'font-family="Segoe UI, Arial, sans-serif" font-size="15.5" font-weight="800" fill="#0f172a">'
        f'Seeed Studio XIAO ESP32-C6 (Belly-Down / Back View)</text>'
    )
    elems.append(
        pill(cx, y0 - 11, "Antenna TOP (+Y)  •  USB-C BOTTOM (-Y)  •  3.30 mm Pier Airgap",
             fg="#1e3a8a", bg="#eff6ff", border="#93c5fd", font_size=11, pad_x=10, h=20)
    )

    elems.append(
        f'<rect x="{cx - 72}" y="{y0 + h - 18}" width="144" height="44" rx="8" '
        f'fill="#cbd5e1" stroke="#475569" stroke-width="2" />'
    )
    elems.append(
        f'<text x="{cx}" y="{y0 + h + 15}" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" '
        f'font-size="11.5" font-weight="800" fill="#1e293b">USB-C PORT (-Y Wall)</text>'
    )

    elems.append(
        f'<rect x="{x0}" y="{y0}" width="{w}" height="{h}" rx="12" fill="#18181b" stroke="#334155" stroke-width="2.2" />'
    )

    elems.append(
        f'<rect x="{cx - 88}" y="{y0 + 10}" width="176" height="20" rx="4" fill="#27272a" stroke="#52525b" stroke-width="1" stroke-dasharray="4 3" />'
    )
    elems.append(
        f'<text x="{cx}" y="{y0 + 24}" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" '
        f'font-size="10" font-weight="600" fill="#a1a1aa">ONBOARD CERAMIC ANTENNA (+Y)</text>'
    )

    elems.append(
        f'<text x="{cx}" y="{cy + 52}" text-anchor="middle" transform="rotate(-90 {cx} {cy + 52})" '
        f'font-family="Consolas, monospace" font-size="13" font-weight="700" fill="#52525b" letter-spacing="0.8">'
        f'seeed studio • XIAO ESP32-C6</text>'
    )

    bat_pos = (cx - 24, y0 + 70)
    bat_neg = (cx + 24, y0 + 70)
    for bx, by, blbl, bcol, sub in [
        (bat_pos[0], bat_pos[1], "BAT+", "#fca5a5", "LiPo+"),
        (bat_neg[0], bat_neg[1], "BAT-", "#cbd5e1", "LiPo-"),
    ]:
        elems.append(f'<rect x="{bx - 12}" y="{by - 10}" width="24" height="20" rx="4" fill="#eab308" stroke="#713f12" stroke-width="1.5" />')
        elems.append(f'<text x="{bx}" y="{by + 24}" text-anchor="middle" font-family="Consolas, monospace" font-size="11" font-weight="700" fill="{bcol}">{blbl}</text>')
        elems.append(f'<text x="{bx}" y="{by + 36}" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="9.5" fill="#94a3b8">{sub}</text>')

    left_spec = [
        ("D6", "TX",            False, "#94a3b8", "Unused"),
        ("D5", "GPIO23",        True,  NETS["PWR"]["color"], "← MIC_PWR (Switched VDD)"),
        ("D4", "GPIO22",        True,  NETS["SD"]["color"],  "← MIC_SD"),
        ("D3", "GPIO21",        True,  NETS["WS"]["color"],  "← MIC_WS"),
        ("D2", "GPIO2",         True,  NETS["SCK"]["color"], "← MIC_SCK"),
        ("D1", "GPIO1 / LP",    False, "#2563eb", "← SW1 Button + Wake"),
        ("D0", "GPIO0 / A0",    False, "#0284c7", "← 2×220kΩ Divider"),
    ]

    right_spec = [
        ("D7",  "RX",       False, "#94a3b8", "Unused"),
        ("D8",  "GPIO19",   False, "#94a3b8", "Unused"),
        ("D9",  "GPIO20",   False, "#94a3b8", "Unused"),
        ("D10", "GPIO18",   False, "#94a3b8", "Unused"),
        ("3V3", "+3.3V",    False, "#b45309", "Always-On 3.3V (Use D5)"),
        ("GND", "COMMON",   True,  NETS["GND"]["color"], "↔ MIC_GND + SW1 + R2"),
        ("5V",  "VBUS",     False, "#b91c1c", "5V VBUS — DO NOT USE"),
    ]

    pin_coords = {}
    for i, (pname, gpio, active, col, ext_lbl) in enumerate(left_spec):
        py = py_rows[i]
        pin_coords[pname] = (px_l, py)
        ring_col = col if active else "#713f12"
        ring_w = "2.6" if active else "1.4"
        elems.append(f'<rect x="{x0 - 2}" y="{py - 11}" width="24" height="22" rx="4" fill="#eab308" stroke="{ring_col}" stroke-width="{ring_w}" />')
        elems.append(f'<circle cx="{px_l}" cy="{py}" r="4.0" fill="#ffffff" stroke="#713f12" stroke-width="1" />')
        lbl_col = "#ffffff" if active else "#cbd5e1"
        elems.append(
            f'<text x="{x0 + 28}" y="{py + 4.5}" text-anchor="start" '
            f'font-family="Consolas, monospace" font-size="13" font-weight="700" fill="{lbl_col}">{pname}</text>'
        )
        elems.append(
            f'<text x="{x0 + 54}" y="{py + 4}" text-anchor="start" '
            f'font-family="Segoe UI, Arial, sans-serif" font-size="10.5" fill="#94a3b8">({gpio})</text>'
        )
        if not active:
            elems.append(
                f'<text x="{x0 - 12}" y="{py + 4}" text-anchor="end" '
                f'font-family="Segoe UI, Arial, sans-serif" font-size="11.5" font-weight="600" fill="{col}">{esc(ext_lbl)}</text>'
            )

    for i, (pname, gpio, active, col, ext_lbl) in enumerate(right_spec):
        py = py_rows[i]
        pin_coords[pname] = (px_r, py)
        ring_col = col if active else "#713f12"
        ring_w = "2.6" if active else "1.4"
        elems.append(f'<rect x="{x0 + w - 22}" y="{py - 11}" width="24" height="22" rx="4" fill="#eab308" stroke="{ring_col}" stroke-width="{ring_w}" />')
        elems.append(f'<circle cx="{px_r}" cy="{py}" r="4.0" fill="#ffffff" stroke="#713f12" stroke-width="1" />')
        lbl_col = "#ffffff" if active else "#cbd5e1"
        elems.append(
            f'<text x="{x0 + w - 28}" y="{py + 4.5}" text-anchor="end" '
            f'font-family="Consolas, monospace" font-size="13" font-weight="700" fill="{lbl_col}">{pname}</text>'
        )
        elems.append(
            f'<text x="{x0 + w - 58}" y="{py + 4}" text-anchor="end" '
            f'font-family="Segoe UI, Arial, sans-serif" font-size="10.5" fill="#94a3b8">({gpio})</text>'
        )
        if pname == "5V":
            elems.append(pill(x0 + w + 88, py, ext_lbl, fg="#991b1b", bg="#fee2e2", border="#ef4444", font_size=10.5, pad_x=7, h=20))
        elif pname == "3V3":
            elems.append(
                f'<text x="{x0 + w + 12}" y="{py + 4}" text-anchor="start" '
                f'font-family="Segoe UI, Arial, sans-serif" font-size="11" font-weight="700" fill="{col}">{esc(ext_lbl)}</text>'
            )
        elif pname == "GND":
            elems.append(
                f'<text x="{x0 + w + 12}" y="{py + 18}" text-anchor="start" '
                f'font-family="Segoe UI, Arial, sans-serif" font-size="11.5" font-weight="700" fill="{col}">{esc(ext_lbl)}</text>'
            )
        else:
            elems.append(
                f'<text x="{x0 + w + 12}" y="{py + 4}" text-anchor="start" '
                f'font-family="Segoe UI, Arial, sans-serif" font-size="11.5" font-weight="600" fill="{col}">{esc(ext_lbl)}</text>'
            )

    return "\n".join(elems), pin_coords


def generate_svg():
    parts = []
    parts.append(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1800 1120" width="1800" height="1120" '
        'style="background:#ffffff">'
    )

    parts.append('<rect x="0" y="0" width="1800" height="1120" fill="#ffffff" />')
    parts.append('<rect x="14" y="14" width="1772" height="1092" rx="14" fill="none" stroke="#e2e8f0" stroke-width="2" />')

    # Header
    parts.append(
        '<text x="34" y="48" font-family="Segoe UI, Arial, sans-serif" font-size="21.5" font-weight="800" fill="#0f172a">'
        'ARMORYCLICKER v3.13 (D2 DOWN &amp; OUT) — DUAL-MIC WIRING (MK1 → MK2 → C6)</text>'
    )
    parts.append(
        '<text x="34" y="72" font-family="Segoe UI, Arial, sans-serif" font-size="13.5" font-weight="500" fill="#475569">'
        'Shared 5-Wire Stereo I2S Bus (16 kHz / 16-bit)  •  Firmware Rev v3.4.6 (D5 / GPIO23 Switched Mic Power = 0 µA Sleep Leak)  •  '
        '360° Lid Cups (0.95 mm rim) + Z = 6.75 mm Routing</text>'
    )
    parts.append(
        '<rect x="1156" y="24" width="608" height="54" rx="10" fill="#fffbeb" stroke="#f59e0b" stroke-width="1.8" />'
    )
    parts.append(
        '<text x="1460" y="46" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" '
        'font-size="13" font-weight="800" fill="#92400e">'
        'ORIENTATION LOCK: ALL 3 BOARDS SHOWN SOLDER-SIDE UP</text>'
    )
    parts.append(
        '<text x="1460" y="65" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" '
        'font-size="11.8" font-weight="600" fill="#78350f">'
        'INMP441 Gold Port faces DOWN into Lid Seal Ring  •  XIAO ESP32-C6 Belly-Down on Corner Piers</text>'
    )
    parts.append('<line x1="28" y1="90" x2="1772" y2="90" stroke="#e2e8f0" stroke-width="1.5" />')

    # Zone Containers
    parts.append('<rect x="30" y="102" width="510" height="712" rx="12" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1.5" />')
    parts.append(
        '<text x="48" y="124" font-family="Segoe UI, Arial, sans-serif" font-size="12.5" font-weight="800" fill="#334155">'
        'LID CAVITY (360° POCKETED MICS • 25 mm JUMPER BUS OVER SEPTUM)</text>'
    )

    parts.append('<rect x="980" y="102" width="788" height="712" rx="12" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1.5" />')
    parts.append(
        '<text x="998" y="124" font-family="Segoe UI, Arial, sans-serif" font-size="12.5" font-weight="800" fill="#334155">'
        'BASE CAVITY (XIAO ESP32-C6 BACK SIDE + SWITCH + LIPO + DIVIDER)</text>'
    )

    # Render MK1, MK2, XIAO
    mk1_svg, mk1_p = build_inmp441(
        295, 290, "MK1",
        "MK1 — MOUTH MIC (-Y Cup)",
        "L/R → GND  (LEFT CH)", "#0f172a", "#ffffff", "GND"
    )
    mk2_svg, mk2_p = build_inmp441(
        295, 676, "MK2",
        "MK2 — CANCEL MIC (+Y D2 Cup)",
        "L/R → VDD  (RIGHT CH)", "#dc2626", "#ffffff", "VDD"
    )
    xiao_svg, xiao_p = build_xiao_c6(1345, 480)

    parts.append(mk1_svg)
    parts.append(mk2_svg)
    parts.append(xiao_svg)

    x_gnd, x_vdd, x_sd = 74, 108, 142
    x_ws, x_sck = 448, 482

    y_3v3 = 414
    y_sd  = 440
    y_ws  = 466
    y_sck = 492
    y_gnd = 518

    parts.append(wire_svg([mk1_p["GND"], (x_gnd, mk1_p["GND"][1]), (x_gnd, mk2_p["GND"][1]), mk2_p["GND"]], NETS["GND"]["color"], width=3.4))
    parts.append(wire_svg([mk1_p["VDD"], (x_vdd, mk1_p["VDD"][1]), (x_vdd, mk2_p["VDD"][1]), mk2_p["VDD"]], NETS["PWR"]["color"], width=3.4))
    parts.append(wire_svg([mk1_p["SD"],  (x_sd,  mk1_p["SD"][1]),  (x_sd,  mk2_p["SD"][1]),  mk2_p["SD"]],  NETS["SD"]["color"],  width=3.4))
    parts.append(wire_svg([mk1_p["WS"],  (x_ws,  mk1_p["WS"][1]),  (x_ws,  mk2_p["WS"][1]),  mk2_p["WS"]],  NETS["WS"]["color"],  width=3.4))
    parts.append(wire_svg([mk1_p["SCK"], (x_sck, mk1_p["SCK"][1]), (x_sck, mk2_p["SCK"][1]), mk2_p["SCK"]], NETS["SCK"]["color"], width=3.4))

    parts.append(
        '<rect x="562" y="374" width="396" height="170" rx="12" fill="#f8fafc" stroke="#0284c7" stroke-width="2" stroke-dasharray="8 5" />'
    )
    parts.append(
        pill(760, 374, "CLAMSHELL RIBBON SPINE DOCK (5× 30 AWG FEP)", fg="#ffffff", bg="#0284c7", font_size=11.5, pad_x=12, h=22)
    )
    parts.append(
        '<text x="760" y="564" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" '
        'font-size="11.5" font-weight="700" fill="#0369a1">'
        'v3.13 (-Y USB-C Clamshell Spine): 37–42 mm Lead Lengths</text>'
    )

    pts_pwr = [(x_vdd, y_3v3), (1032, y_3v3), (1032, xiao_p["D5"][1]), xiao_p["D5"]]
    parts.append(wire_svg(pts_pwr, NETS["PWR"]["color"], width=3.6))

    pts_sd = [(x_sd, y_sd), (1048, y_sd), (1048, xiao_p["D4"][1]), xiao_p["D4"]]
    parts.append(wire_svg(pts_sd, NETS["SD"]["color"], width=3.6))

    pts_ws = [(x_ws, y_ws), (1064, y_ws), (1064, xiao_p["D3"][1]), xiao_p["D3"]]
    parts.append(wire_svg(pts_ws, NETS["WS"]["color"], width=3.6))

    pts_sck = [(x_sck, y_sck), (1048, y_sck), (1048, xiao_p["D2"][1]), xiao_p["D2"]]
    parts.append(wire_svg(pts_sck, NETS["SCK"]["color"], width=3.6))

    pts_gnd = [
        (x_gnd, y_gnd),
        (995, y_gnd),
        (995, 740),
        (1724, 740),
        (1724, xiao_p["GND"][1]),
        xiao_p["GND"],
    ]
    parts.append(wire_svg(pts_gnd, NETS["GND"]["color"], width=3.6))

    for y_lane, key in [(y_3v3, "PWR"), (y_sd, "SD"), (y_ws, "WS"), (y_sck, "SCK"), (y_gnd, "GND")]:
        parts.append(
            pill(760, y_lane, NETS[key]["pill"], fg="#ffffff", bg=NETS[key]["color"], border="#ffffff", font_size=11.5, pad_x=10, h=20)
        )

    junctions = [
        (x_vdd, y_3v3, NETS["PWR"]["color"]),
        (x_sd,  y_sd,  NETS["SD"]["color"]),
        (x_ws,  y_ws,  NETS["WS"]["color"]),
        (x_sck, y_sck, NETS["SCK"]["color"]),
        (x_gnd, y_gnd, NETS["GND"]["color"]),
        (mk1_p["GND"][0], mk1_p["GND"][1], NETS["GND"]["color"]),
        (mk1_p["VDD"][0], mk1_p["VDD"][1], NETS["PWR"]["color"]),
        (mk1_p["SD"][0],  mk1_p["SD"][1],  NETS["SD"]["color"]),
        (mk1_p["L/R"][0], mk1_p["L/R"][1], NETS["GND"]["color"]),
        (mk1_p["WS"][0],  mk1_p["WS"][1],  NETS["WS"]["color"]),
        (mk1_p["SCK"][0], mk1_p["SCK"][1], NETS["SCK"]["color"]),
        (mk2_p["GND"][0], mk2_p["GND"][1], NETS["GND"]["color"]),
        (mk2_p["VDD"][0], mk2_p["VDD"][1], NETS["PWR"]["color"]),
        (mk2_p["SD"][0],  mk2_p["SD"][1],  NETS["SD"]["color"]),
        (mk2_p["L/R"][0], mk2_p["L/R"][1], NETS["PWR"]["color"]),
        (mk2_p["WS"][0],  mk2_p["WS"][1],  NETS["WS"]["color"]),
        (mk2_p["SCK"][0], mk2_p["SCK"][1], NETS["SCK"]["color"]),
        (xiao_p["D5"][0],  xiao_p["D5"][1],  NETS["PWR"]["color"]),
        (xiao_p["D4"][0],  xiao_p["D4"][1],  NETS["SD"]["color"]),
        (xiao_p["D3"][0],  xiao_p["D3"][1],  NETS["WS"]["color"]),
        (xiao_p["D2"][0],  xiao_p["D2"][1],  NETS["SCK"]["color"]),
        (xiao_p["GND"][0], xiao_p["GND"][1], NETS["GND"]["color"]),
    ]
    for jx, jy, jcol in junctions:
        parts.append(f'<circle cx="{jx:.1f}" cy="{jy:.1f}" r="5.5" fill="{jcol}" stroke="#ffffff" stroke-width="1.6" />')

    # Card 1: Pin-to-Pin Netlist & Cut Table (X = 30..816)
    parts.append('<rect x="30" y="828" width="786" height="264" rx="12" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1.5" />')
    parts.append(
        '<text x="48" y="854" font-family="Segoe UI, Arial, sans-serif" font-size="13.5" font-weight="800" fill="#0f172a">'
        '1. COMPLETE PIN-TO-PIN NETLIST &amp; 30 AWG FEP CUT LENGTHS (+5 mm Trim Included)</text>'
    )
    cols_x = [48, 165, 315, 455, 595, 702]
    headers = ["Net", "MK1 (Left/Mouth)", "MK2 (Right/Cancel)", "XIAO C6 Pin", "Color", "Cut Length"]
    parts.append('<rect x="44" y="866" width="758" height="24" rx="4" fill="#e2e8f0" />')
    for hx, htxt in zip(cols_x, headers):
        parts.append(
            f'<text x="{hx}" y="883" font-family="Segoe UI, Arial, sans-serif" font-size="11.5" font-weight="700" fill="#1e293b">{htxt}</text>'
        )

    rows = [
        ("MIC_PWR", "VDD",       "VDD + L/R", "D5 (GPIO23)", "Red",    "40 mm",     NETS["PWR"]["color"]),
        ("MIC_GND", "GND + L/R", "GND",       "GND",         "Black",  "42 mm",     NETS["GND"]["color"]),
        ("MIC_SCK", "SCK",       "SCK",       "D2 (GPIO2)",  "Violet", "38 mm",     NETS["SCK"]["color"]),
        ("MIC_WS",  "WS",        "WS",        "D3 (GPIO21)", "Green",  "38 mm",     NETS["WS"]["color"]),
        ("MIC_SD",  "SD",        "SD",        "D4 (GPIO22)", "Amber",  "37 mm",     NETS["SD"]["color"]),
        ("MK1↔MK2", "All 5 Pads","All 5 Pads","Bridge Only", "Match",  "25 mm × 5", "#0284c7"),
    ]
    for r_i, (r_net, r_mk1, r_mk2, r_c6, r_col, r_len, sw_c) in enumerate(rows):
        ry = 910 + r_i * 30
        if r_i % 2 == 1:
            parts.append(f'<rect x="44" y="{ry - 17}" width="758" height="26" rx="4" fill="#f1f5f9" />')
        parts.append(f'<circle cx="{cols_x[0] + 5}" cy="{ry - 4}" r="5" fill="{sw_c}" />')
        parts.append(f'<text x="{cols_x[0] + 16}" y="{ry}" font-family="Consolas, monospace" font-size="12" font-weight="700" fill="#0f172a">{r_net}</text>')
        for cx_val, txt in zip(cols_x[1:], [r_mk1, r_mk2, r_c6, r_col, r_len]):
            parts.append(f'<text x="{cx_val}" y="{ry}" font-family="Segoe UI, Arial, sans-serif" font-size="12" font-weight="600" fill="#334155">{esc(txt)}</text>')

    # Card 2: Bench Assembly & Opposite-Face Check
    parts.append('<rect x="834" y="828" width="488" height="264" rx="12" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1.5" />')
    parts.append(
        '<text x="852" y="854" font-family="Segoe UI, Arial, sans-serif" font-size="13.5" font-weight="800" fill="#0f172a">'
        '2. SOLDERING &amp; ORIENTATION CHECKLIST</text>'
    )
    notes = [
        ("1. Flip Check (Port Face):", "Gold acoustic ring faces DOWN into Lid seal ring.", "Port side prints [SCK WS L/R] opposite [SD VDD GND].", "#0f172a"),
        ("2. L/R Straps First:", "Never leave L/R floating! Strap MK1 L/R→GND (Left Ch)", "and MK2 L/R→VDD (Right Ch) before daisy-chaining.", "#dc2626"),
        ("3. Over-Rim v3.13 Dress:", "Press both mics into the 360° cups, then dress 25 mm", "jumpers cleanly over the 1.40 mm septum (Z = 6.75 mm).", "#0f766e"),
        ("4. Strain-Relief Dock:", "Kapton or tiny hot-glue dot in Base & Lid docks so", "folding flexes PTFE wire instead of tearing solder pads.", "#0284c7"),
        ("5. Switched Power (D5):", "Wire VDD to D5 (GPIO23, 40 mA) for ~24 µA sleep.", "Always-on 3V3 leaks 0.8 mA/mic; 5V destroys mics.", "#b91c1c"),
    ]
    for i, (nh, nb1, nb2, nc) in enumerate(notes):
        ny = 879 + i * 42
        parts.append(f'<text x="852" y="{ny}" font-family="Segoe UI, Arial, sans-serif" font-size="11.5" font-weight="800" fill="{nc}">{esc(nh)} <tspan font-weight="600" fill="#334155">{esc(nb1)}</tspan></text>')
        parts.append(f'<text x="866" y="{ny + 15}" font-family="Segoe UI, Arial, sans-serif" font-size="11.2" font-weight="600" fill="#334155">{esc(nb2)}</text>')

    # Card 3: Base Wiring + Firmware Live Test
    parts.append('<rect x="1340" y="828" width="428" height="264" rx="12" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1.5" />')
    parts.append(
        '<text x="1358" y="854" font-family="Segoe UI, Arial, sans-serif" font-size="13.5" font-weight="800" fill="#0f172a">'
        '3. NON-MIC BASE LEADS &amp; STEREO TEST</text>'
    )
    base_items = [
        ("BAT+ / BAT-", "LP502030 250 mAh LiPo Red/Blk (33 mm)", "#dc2626"),
        ("D1 + GND",    "SW1 tactile legs diagonally opposite (40 / 38 mm)", "#2563eb"),
        ("D0 (A0)",     "Midpoint of 220 kΩ (BAT+) + 220 kΩ (GND)", "#0284c7"),
    ]
    for i, (bi_k, bi_v, bi_c) in enumerate(base_items):
        by = 885 + i * 31
        parts.append(f'<circle cx="1364" cy="{by - 4}" r="4.5" fill="{bi_c}" />')
        parts.append(f'<text x="1376" y="{by}" font-family="Consolas, monospace" font-size="11.8" font-weight="700" fill="#0f172a">{esc(bi_k)}:</text>')
        parts.append(f'<text x="1456" y="{by}" font-family="Segoe UI, Arial, sans-serif" font-size="11.2" font-weight="600" fill="#334155">{esc(bi_v)}</text>')

    parts.append('<rect x="1356" y="974" width="396" height="102" rx="8" fill="#0f172a" />')
    parts.append(
        '<text x="1372" y="997" font-family="Segoe UI, Arial, sans-serif" font-size="12" font-weight="800" fill="#38bdf8">'
        'LIVE STEREO &amp; SLEEP VERIFY (FW Rev v3.4.6)</text>'
    )
    parts.append(
        '<text x="1372" y="1019" font-family="Consolas, monospace" font-size="11.3" fill="#e2e8f0">'
        'GET http://192.168.1.34/api/mic/stereo-level</text>'
    )
    parts.append(
        '<text x="1372" y="1039" font-family="Consolas, monospace" font-size="11.3" fill="#86efac">'
        'POST /api/sleep -&gt; ~24 µA (~0.23%/day w/ D5)</text>'
    )
    parts.append(
        '<text x="1372" y="1059" font-family="Consolas, monospace" font-size="11.3" fill="#fcd34d">'
        'WAV Test: /api/mic/record?sec=3&amp;ch=2 (L=MK1, R=MK2)</text>'
    )

    parts.append("</svg>\n")
    svg_text = "\n".join(parts)

    out_svgs = [OUT_SVG_WS] + [os.path.join(d, "armoryclicker_v313_mk1_mk2_c6_wiring.svg") for d in ARTIFACT_DIRS]
    for out_p in out_svgs:
        os.makedirs(os.path.dirname(out_p), exist_ok=True)
        with open(out_p, "w", encoding="utf-8") as fp:
            fp.write(svg_text)
        print(f"Wrote SVG ({os.path.getsize(out_p):,} bytes): {out_p}")

    for d in ARTIFACT_DIRS:
        png_p = os.path.join(d, "armoryclicker_v313_mk1_mk2_c6_wiring.png")
        cairosvg.svg2png(bytestring=svg_text.encode("utf-8"), write_to=png_p, scale=2.0)
        print(f"Rendered 2x PNG ({os.path.getsize(png_p):,} bytes): {png_p}")


if __name__ == "__main__":
    generate_svg()
