"""
generate_installed_svgs.py
Generates two studio-grade, pure-vector BRep-derived installed-component SVGs
for ArmoryClicker v3.13 (-Y USB-C Clamshell Spine):
  1. armoryclicker_v313_base_installed.svg    (from armoryclicker_v313_base.step)
  2. armoryclicker_v313_d2_lid_installed.svg  (from armoryclicker_v313_lid_d2_down_out.step)

All enclosure silhouettes, pockets, snap tabs, 360-deg mic cups, plunger stalk,
and clamshell ribbon docks are sliced 1:1 from the exported OpenCASCADE STEPs.
"""

import html
import math
import os
import sys
import xml.etree.ElementTree as ET

import cairosvg
from build123d import Axis, Plane, import_step, section

WATCHDOG_SCRIPTS = r"C:\Users\davef\.gemini\config\skills\maker-qa-watchdog\scripts"
if WATCHDOG_SCRIPTS not in sys.path:
    sys.path.insert(0, WATCHDOG_SCRIPTS)
import component_lib

WORKSPACE = r"N:\Documents\Antigravity\Strength and Conditioning"
PROJECT_DIR = os.path.join(WORKSPACE, "hardware", "armory_strap_button")
MODELS_DIR = os.path.join(PROJECT_DIR, "models")
ARTIFACT_DIRS = (
    r"C:\Users\davef\.gemini\antigravity\brain\b68c5e17-a69b-4910-96ad-6b498629f262",
    r"C:\Users\davef\.gemini\antigravity\brain\073456a5-b87d-4645-b08e-5702af201feb",
)

W, H = 1800, 1180

NET_COLORS = {
    "BAT+":    "#dc2626",
    "BAT-":    "#111827",
    "BATT_ADC":"#0284c7",
    "BTN1_D1": "#2563eb",
    "GND_SW":  "#475569",
    "MIC_PWR": "#dc2626",
    "MIC_GND": "#111827",
    "MIC_SCK": "#7c3aed",
    "MIC_WS":  "#16a34a",
    "MIC_SD":  "#d97706",
}


def esc(s: str) -> str:
    return html.escape(str(s), quote=True)


def _wire_to_pts(wire, chord_mm: float = 0.14):
    """Discretize an OpenCASCADE wire smoothly along its edges in order."""
    pts = []
    edges = list(wire.edges())
    if not edges:
        return pts

    # Order edges contiguously as (edge, rev) tuples
    ordered = [(edges[0], False)]
    remaining = edges[1:]
    while remaining:
        last_e, last_rev = ordered[-1]
        last_end = last_e.position_at(0.0 if last_rev else 1.0)
        best_i, best_rev, best_d = 0, False, 1e9
        for idx, e in enumerate(remaining):
            d0 = (e.position_at(0.0) - last_end).length
            d1 = (e.position_at(1.0) - last_end).length
            if d0 < best_d:
                best_i, best_rev, best_d = idx, False, d0
            if d1 < best_d:
                best_i, best_rev, best_d = idx, True, d1
        if len(ordered) == 1 and best_d > 1e-2:
            # Check if flipping the first edge connects better
            alt_end = last_e.position_at(1.0 if last_rev else 0.0)
            alt_d = min(
                min((e.position_at(0.0) - alt_end).length, (e.position_at(1.0) - alt_end).length)
                for e in remaining
            )
            if alt_d < best_d:
                ordered[0] = (last_e, not last_rev)
                last_end = alt_end
                best_d = 1e9
                for idx, e in enumerate(remaining):
                    d0 = (e.position_at(0.0) - last_end).length
                    d1 = (e.position_at(1.0) - last_end).length
                    if d0 < best_d:
                        best_i, best_rev, best_d = idx, False, d0
                    if d1 < best_d:
                        best_i, best_rev, best_d = idx, True, d1
        nxt = remaining.pop(best_i)
        ordered.append((nxt, best_rev))

    for e, rev in ordered:
        length = max(e.length, 1e-4)
        n = max(2, min(96, int(math.ceil(length / chord_mm)) + 1))
        ts = [i / (n - 1) for i in range(n)]
        if rev:
            ts = list(reversed(ts))
        for t in ts[:-1]:
            v = e.position_at(t)
            pts.append((float(v.X), float(v.Y)))
    return pts


def slice_to_svg_path(solid, z_mm: float, xform, chord_mm: float = 0.14) -> str:
    """Extract an exact OpenCASCADE Plane.XY(z) section as an evenodd SVG path."""
    sec = section(solid, Plane.XY.offset(z_mm))
    cmds = []
    for face in sec.faces():
        wires = [face.outer_wire()] + list(face.inner_wires())
        for w in wires:
            pts = _wire_to_pts(w, chord_mm=chord_mm)
            if len(pts) < 3:
                continue
            p0x, p0y = xform(pts[0][0], pts[0][1])
            seg = [f"M {p0x:.2f} {p0y:.2f}"]
            for wx, wy in pts[1:]:
                px, py = xform(wx, wy)
                seg.append(f"L {px:.2f} {py:.2f}")
            seg.append("Z")
            cmds.append(" ".join(seg))
    return " ".join(cmds)


def rounded_path(pts, r=8.0) -> str:
    if len(pts) < 2:
        return ""
    if len(pts) == 2:
        return f"M {pts[0][0]:.2f} {pts[0][1]:.2f} L {pts[1][0]:.2f} {pts[1][1]:.2f}"
    parts = [f"M {pts[0][0]:.2f} {pts[0][1]:.2f}"]
    for i in range(1, len(pts) - 1):
        x0, y0 = pts[i - 1]
        x1, y1 = pts[i]
        x2, y2 = pts[i + 1]
        v1x, v1y = x1 - x0, y1 - y0
        v2x, v2y = x2 - x1, y2 - y1
        l1 = math.hypot(v1x, v1y)
        l2 = math.hypot(v2x, v2y)
        if l1 < 1e-3 or l2 < 1e-3:
            parts.append(f"L {x1:.2f} {y1:.2f}")
            continue
        rr = min(r, 0.45 * l1, 0.45 * l2)
        ax = x1 - (v1x / l1) * rr
        ay = y1 - (v1y / l1) * rr
        bx = x1 + (v2x / l2) * rr
        by = y1 + (v2y / l2) * rr
        parts.append(f"L {ax:.2f} {ay:.2f}")
        parts.append(f"Q {x1:.2f} {y1:.2f} {bx:.2f} {by:.2f}")
    parts.append(f"L {pts[-1][0]:.2f} {pts[-1][1]:.2f}")
    return " ".join(parts)


def wire_3d(pts_px, color: str, width: float = 5.4, r: float = 10.0, dash: str | None = None) -> str:
    """Render a realistic cylindrical Teflon wire: drop shadow + core + specular ridge."""
    d = rounded_path(pts_px, r=r)
    d_sh = rounded_path([(x + 1.4, y + 2.0) for x, y in pts_px], r=r)
    dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
    return "\n".join([
        f'<path d="{d_sh}" fill="none" stroke="#020617" stroke-opacity="0.26" stroke-width="{width + 1.8:.1f}" stroke-linecap="round" stroke-linejoin="round"{dash_attr} />',
        f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{width:.1f}" stroke-linecap="round" stroke-linejoin="round"{dash_attr} />',
        f'<path d="{d}" fill="none" stroke="#ffffff" stroke-opacity="0.34" stroke-width="{max(1.2, width * 0.30):.1f}" stroke-linecap="round" stroke-linejoin="round"{dash_attr} />',
    ])


def solder_dome(cx: float, cy: float, r: float = 5.2) -> str:
    return (
        f'<circle cx="{cx + 0.8:.2f}" cy="{cy + 1.0:.2f}" r="{r:.2f}" fill="#000000" fill-opacity="0.35" />'
        f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{r:.2f}" fill="url(#solderGrad)" stroke="#64748b" stroke-width="0.9" />'
        f'<ellipse cx="{cx - r * 0.28:.2f}" cy="{cy - r * 0.30:.2f}" rx="{r * 0.36:.2f}" ry="{r * 0.22:.2f}" fill="#ffffff" fill-opacity="0.78" />'
    )


def callout_badge(x: float, y: float, num: str, bg: str = "#0f172a") -> str:
    return (
        f'<circle cx="{x + 1.2:.1f}" cy="{y + 1.6:.1f}" r="12" fill="#000000" fill-opacity="0.18" />'
        f'<circle cx="{x:.1f}" cy="{y:.1f}" r="12" fill="{bg}" stroke="#ffffff" stroke-width="2.0" />'
        f'<text x="{x:.1f}" y="{y + 4.2:.1f}" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="12" font-weight="800" fill="#ffffff">{esc(num)}</text>'
    )


def leader_callout(pt_target, pt_elbow, pt_badge, num: str, bg: str = "#0f172a") -> str:
    pts = [pt_target, pt_elbow, pt_badge] if pt_elbow else [pt_target, pt_badge]
    d = "M " + " L ".join(f"{x:.1f} {y:.1f}" for x, y in pts)
    return "\n".join([
        f'<path d="{d}" fill="none" stroke="#ffffff" stroke-width="3.6" stroke-linecap="round" stroke-linejoin="round" stroke-opacity="0.85" />',
        f'<path d="{d}" fill="none" stroke="#334155" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" />',
        f'<circle cx="{pt_target[0]:.1f}" cy="{pt_target[1]:.1f}" r="3.4" fill="{bg}" stroke="#ffffff" stroke-width="1.3" />',
        callout_badge(pt_badge[0], pt_badge[1], num, bg=bg),
    ])


def shared_defs() -> str:
    return """<defs>
  <linearGradient id="bgGrad" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0%" stop-color="#f8fafc" />
    <stop offset="100%" stop-color="#f1f5f9" />
  </linearGradient>
  <!-- Satin Navy-Slate PETG (Base) -->
  <linearGradient id="navyOuter" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0%" stop-color="#355d89" />
    <stop offset="55%" stop-color="#244366" />
    <stop offset="100%" stop-color="#172d47" />
  </linearGradient>
  <linearGradient id="navyFloor" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0%" stop-color="#1b3452" />
    <stop offset="100%" stop-color="#142840" />
  </linearGradient>
  <linearGradient id="navyWall" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0%" stop-color="#4370a1" />
    <stop offset="60%" stop-color="#2c517a" />
    <stop offset="100%" stop-color="#1e3a5c" />
  </linearGradient>
  <linearGradient id="navyTongue" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0%" stop-color="#5d8ec2" />
    <stop offset="100%" stop-color="#3c6b9c" />
  </linearGradient>

  <!-- Satin Emerald-Teal PETG (D2 Lid) -->
  <linearGradient id="tealOuter" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0%" stop-color="#1d9486" />
    <stop offset="55%" stop-color="#127066" />
    <stop offset="100%" stop-color="#0b4f48" />
  </linearGradient>
  <linearGradient id="tealFloor" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0%" stop-color="#0f5c54" />
    <stop offset="100%" stop-color="#0a4640" />
  </linearGradient>
  <linearGradient id="tealWall" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0%" stop-color="#2fb3a3" />
    <stop offset="55%" stop-color="#19877a" />
    <stop offset="100%" stop-color="#106158" />
  </linearGradient>
  <linearGradient id="tealRim" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0%" stop-color="#4fd1c2" />
    <stop offset="100%" stop-color="#229688" />
  </linearGradient>

  <!-- LP502030 Metallic Aluminum Pouch -->
  <linearGradient id="lipoFoil" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0%" stop-color="#e5e9f0" />
    <stop offset="22%" stop-color="#cbd5e1" />
    <stop offset="48%" stop-color="#f8fafc" />
    <stop offset="76%" stop-color="#94a3b8" />
    <stop offset="100%" stop-color="#cbd5e1" />
  </linearGradient>
  <linearGradient id="lipoFlange" x1="0" y1="0" x2="1" y2="0">
    <stop offset="0%" stop-color="#94a3b8" />
    <stop offset="50%" stop-color="#e2e8f0" />
    <stop offset="100%" stop-color="#94a3b8" />
  </linearGradient>

  <!-- Translucent Amber Kapton Tape -->
  <linearGradient id="kaptonGrad" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0%" stop-color="#fbbf24" stop-opacity="0.62" />
    <stop offset="45%" stop-color="#d97706" stop-opacity="0.72" />
    <stop offset="100%" stop-color="#b45309" stop-opacity="0.65" />
  </linearGradient>

  <!-- Matte-Black ENIG PCB + Brushed Stainless Shield -->
  <linearGradient id="pcbBlack" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0%" stop-color="#232730" />
    <stop offset="50%" stop-color="#15181e" />
    <stop offset="100%" stop-color="#0d1014" />
  </linearGradient>
  <linearGradient id="steelBrush" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0%" stop-color="#f1f5f9" />
    <stop offset="30%" stop-color="#cbd5e1" />
    <stop offset="60%" stop-color="#e2e8f0" />
    <stop offset="100%" stop-color="#94a3b8" />
  </linearGradient>
  <linearGradient id="goldEnig" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0%" stop-color="#fde047" />
    <stop offset="50%" stop-color="#eab308" />
    <stop offset="100%" stop-color="#ca8a04" />
  </linearGradient>
  <radialGradient id="solderGrad" cx="35%" cy="32%" r="68%">
    <stop offset="0%" stop-color="#ffffff" />
    <stop offset="38%" stop-color="#e2e8f0" />
    <stop offset="78%" stop-color="#94a3b8" />
    <stop offset="100%" stop-color="#64748b" />
  </radialGradient>
  <radialGradient id="swButtonDome" cx="36%" cy="34%" r="66%">
    <stop offset="0%" stop-color="#475569" />
    <stop offset="45%" stop-color="#1e293b" />
    <stop offset="100%" stop-color="#090d14" />
  </radialGradient>
  <linearGradient id="resBody" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0%" stop-color="#fef3c7" />
    <stop offset="50%" stop-color="#d6c096" />
    <stop offset="100%" stop-color="#a38a5e" />
  </linearGradient>
</defs>"""


def legend_panel(parts, title: str, rows: list[tuple[str, str, str, str]], footer_title: str, footer_lines: list[str]):
    px, py, pw, ph = 1292, 112, 474, 960
    parts.append(f'<rect x="{px + 3}" y="{py + 4}" width="{pw}" height="{ph}" rx="14" fill="#0f172a" fill-opacity="0.06" />')
    parts.append(f'<rect x="{px}" y="{py}" width="{pw}" height="{ph}" rx="14" fill="#ffffff" stroke="#cbd5e1" stroke-width="1.6" />')
    parts.append(f'<rect x="{px}" y="{py}" width="{pw}" height="46" rx="14" fill="#0f172a" />')
    parts.append(f'<rect x="{px}" y="{py + 28}" width="{pw}" height="18" fill="#0f172a" />')
    parts.append(
        f'<text x="{px + 20}" y="{py + 29}" font-family="Segoe UI, Arial, sans-serif" font-size="14" font-weight="800" fill="#ffffff">{esc(title)}</text>'
    )

    cur_y = py + 72
    for num, head, sub, col in rows:
        parts.append(callout_badge(px + 28, cur_y + 4, num, bg=col))
        parts.append(
            f'<text x="{px + 50}" y="{cur_y + 1}" font-family="Segoe UI, Arial, sans-serif" font-size="12.5" font-weight="800" fill="#0f172a">{esc(head)}</text>'
        )
        parts.append(
            f'<text x="{px + 50}" y="{cur_y + 18}" font-family="Segoe UI, Arial, sans-serif" font-size="11.2" font-weight="500" fill="#475569">{esc(sub)}</text>'
        )
        cur_y += 56
        parts.append(f'<line x1="{px + 18}" y1="{cur_y - 14}" x2="{px + pw - 18}" y2="{cur_y - 14}" stroke="#f1f5f9" stroke-width="1.2" />')

    # Bottom technical verification box inside legend
    fy = py + ph - 200
    parts.append(f'<rect x="{px + 18}" y="{fy}" width="{pw - 36}" height="180" rx="10" fill="#0f172a" />')
    parts.append(
        f'<text x="{px + 34}" y="{fy + 28}" font-family="Segoe UI, Arial, sans-serif" font-size="12.2" font-weight="800" fill="#38bdf8">{esc(footer_title)}</text>'
    )
    for idx, line in enumerate(footer_lines):
        ly = fy + 52 + idx * 23
        parts.append(
            f'<text x="{px + 34}" y="{ly}" font-family="Consolas, monospace" font-size="11.2" font-weight="600" fill="#e2e8f0">{esc(line)}</text>'
        )


def build_base_installed_svg() -> str:
    base_step = os.path.join(MODELS_DIR, "armoryclicker_v313_base.step")
    base_solid = import_step(base_step)

    c6 = component_lib.load("xiao_esp32_c6")
    xiao_cx, xiao_cy = 35.21, -5.9025
    xiao = component_lib.place(c6, cx=xiao_cx, cy=xiao_cy, belly_down=True, rotation_deg=-90.0, well_floor_z=1.20)
    bx0, by0, bx1, by1 = xiao["bbox"]  # 26.32, -16.38, 44.10, +4.575
    pins = xiao["pins"]

    sw_cx, sw_cy = 35.21, 8.960

    # Coordinate transform: centered in macro viewport [36..1264, 112..1072]
    S = 15.8
    CX_MM, CY_MM = 24.40, 0.0
    OX, OY = 650.0, 588.0

    def pt(xm, ym):
        return (OX + (xm - CX_MM) * S, OY - (ym - CY_MM) * S)

    def rect_px(x0, y0, x1, y1):
        px0, py1 = pt(x0, y0)
        px1, py0 = pt(x1, y1)
        return (px0, py0, px1 - px0, py1 - py0)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" style="background:#f8fafc">',
        shared_defs(),
        f'<rect x="0" y="0" width="{W}" height="{H}" fill="url(#bgGrad)" />',
        f'<rect x="14" y="14" width="{W - 28}" height="{H - 28}" rx="16" fill="none" stroke="#cbd5e1" stroke-width="2" />',
    ]

    # Header
    parts.append(
        '<text x="36" y="48" font-family="Segoe UI, Arial, sans-serif" font-size="24" font-weight="800" fill="#0f172a">'
        'ARMORYCLICKER v3.13 — BASE CAVITY (D2 / SINGLE-MIC, FULLY INSTALLED)</text>'
    )
    parts.append(
        '<text x="36" y="73" font-family="Segoe UI, Arial, sans-serif" font-size="13.5" font-weight="500" fill="#475569">'
        'True 1:1 OpenCASCADE BRep Slice (armoryclicker_v313_base.step)  •  LP502030 LiPo + Belly-Down XIAO ESP32-C6 + 2×220 kΩ + SW1 + 9× 30 AWG FEP Leads</text>'
    )
    parts.append('<rect x="1410" y="24" width="354" height="54" rx="10" fill="#eff6ff" stroke="#3b82f6" stroke-width="1.6" />')
    parts.append('<text x="1587" y="47" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="12.5" font-weight="800" fill="#1e3a8a">CAVITY-UP BENCH ORIENTATION</text>')
    parts.append('<text x="1587" y="65" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="11.2" font-weight="600" fill="#1d4ed8">Matches View 2 (D2 Lid) 1:1 Along -Y Fold Spine</text>')
    parts.append('<line x1="30" y1="92" x2="1770" y2="92" stroke="#cbd5e1" stroke-width="1.5" />')

    # Main Viewport Card
    parts.append('<rect x="36" y="112" width="1232" height="960" rx="14" fill="#ffffff" stroke="#cbd5e1" stroke-width="1.6" />')
    # Subtle engineering grid inside viewport
    parts.append('<g opacity="0.45">')
    for gx in range(80, 1240, 40):
        parts.append(f'<line x1="{gx}" y1="126" x2="{gx}" y2="1058" stroke="#f1f5f9" stroke-width="1" />')
    for gy in range(140, 1060, 40):
        parts.append(f'<line x1="50" y1="{gy}" x2="1254" y2="{gy}" stroke="#f1f5f9" stroke-width="1" />')
    parts.append('</g>')

    # Orientation Edge Banners
    parts.append('<rect x="466" y="128" width="368" height="24" rx="12" fill="#f1f5f9" stroke="#cbd5e1" stroke-width="1.2" />')
    parts.append('<text x="650" y="144" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="11" font-weight="800" fill="#334155">▲ +Y TOP WALL (BATTERY CORRIDOR &amp; SW1)</text>')
    parts.append('<rect x="430" y="1028" width="440" height="26" rx="13" fill="#0284c7" />')
    parts.append('<text x="650" y="1045" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="11.5" font-weight="800" fill="#ffffff">▼ -Y USB-C WALL &amp; 180° CLAMSHELL FOLD SPINE ▼</text>')

    # 1) Ground-Truth Multi-Z BRep PETG Base Shell
    d_08 = slice_to_svg_path(base_solid, 0.80, pt)
    d_16 = slice_to_svg_path(base_solid, 1.60, pt)
    d_49 = slice_to_svg_path(base_solid, 4.90, pt)
    d_55 = slice_to_svg_path(base_solid, 5.55, pt)
    d_74 = slice_to_svg_path(base_solid, 7.40, pt)

    # Outer drop shadow
    parts.append(f'<g transform="translate(4, 6)" opacity="0.22"><path d="{d_08}" fill="#020617" fill-rule="evenodd" /></g>')
    # Solid bottom floor plate (Z=0.80)
    parts.append(f'<path d="{d_08}" fill="url(#navyFloor)" fill-rule="evenodd" stroke="#0f172a" stroke-width="1.4" />')
    # Z=1.60 floor features: LED wells, piers, SW1 cradle base
    parts.append(f'<path d="{d_16}" fill="url(#navyOuter)" fill-rule="evenodd" stroke="#1e3a5f" stroke-width="1.0" />')
    # Z=4.90 full cavity walls, DIV1, XIAO pocket
    parts.append(f'<path d="{d_49}" fill="url(#navyWall)" fill-rule="evenodd" stroke="#0f172a" stroke-width="1.2" />')
    # Z=5.55 top shelf, -Y dock plinth, DIV1 full-height corner posts
    parts.append(f'<path d="{d_55}" fill="#356091" fill-rule="evenodd" stroke="#1e293b" stroke-width="1.1" />')
    # Z=7.40 raised shoulder tongue & cantilever snap tabs
    parts.append(f'<path d="{d_74}" fill="url(#navyTongue)" fill-rule="evenodd" stroke="#0f172a" stroke-width="1.2" />')

    # Underside Floor Windows (translucent dashed x-ray indicators beneath XIAO bay)
    chg_x, chg_y = pt(bx0 + 3.02, by1 - 16.55)
    usr_x, usr_y = pt(bx0 + 14.70, by1 - 16.55)
    rst_x, rst_y = pt(bx0 + 2.305, by1 - 19.87)
    for lx, ly, col, lbl in ((chg_x, chg_y, "#ef4444", "CHG1"), (usr_x, usr_y, "#f59e0b", "D4")):
        parts.append(f'<circle cx="{lx:.1f}" cy="{ly:.1f}" r="{1.7 * S:.1f}" fill="{col}" fill-opacity="0.20" stroke="{col}" stroke-width="1.4" stroke-dasharray="3 2" />')
    parts.append(f'<circle cx="{rst_x:.1f}" cy="{rst_y:.1f}" r="{0.9 * S:.1f}" fill="#020617" stroke="#94a3b8" stroke-width="1.3" />')

    # 2) LP502030 250mAh LiPo Pouch (X=4.70..24.62, Y=-15.00..+15.75)
    lx, ly, lw, lh = rect_px(4.70, -15.00, 24.62, 15.75)
    # Shadow
    parts.append(f'<rect x="{lx + 3:.1f}" y="{ly + 4:.1f}" width="{lw:.1f}" height="{lh:.1f}" rx="8" fill="#020617" fill-opacity="0.34" />')
    # Heat-sealed side crimp edges
    parts.append(f'<rect x="{lx:.1f}" y="{ly + 4:.1f}" width="{lw:.1f}" height="{lh - 4:.1f}" rx="6" fill="url(#lipoFlange)" stroke="#64748b" stroke-width="1.4" />')
    # Main silver pouch cell body (inset 5px from crimp seams)
    parts.append(f'<rect x="{lx + 6:.1f}" y="{ly + 36:.1f}" width="{lw - 12:.1f}" height="{lh - 44:.1f}" rx="6" fill="url(#lipoFoil)" stroke="#94a3b8" stroke-width="1.2" />')
    # Specular sheen stripe
    parts.append(f'<rect x="{lx + 22:.1f}" y="{ly + 42:.1f}" width="26" height="{lh - 56:.1f}" rx="4" fill="#ffffff" fill-opacity="0.32" />')
    # Authentic pouch laser markings
    lcx, lcy = lx + 0.5 * lw, ly + 0.55 * lh
    parts.append(f'<text x="{lcx:.1f}" y="{lcy - 22:.1f}" text-anchor="middle" font-family="Consolas, monospace" font-size="14" font-weight="800" fill="#1e293b">LP502030</text>')
    parts.append(f'<text x="{lcx:.1f}" y="{lcy + 0:.1f}" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="12.5" font-weight="700" fill="#334155">3.7 V  250 mAh</text>')
    parts.append(f'<text x="{lcx:.1f}" y="{lcy + 20:.1f}" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="10.5" font-weight="600" fill="#475569">0.925 Wh  •  PCM</text>')

    # PCM Board + Protection IC + Translucent Amber Kapton Tape at +Y end
    pcm_x, pcm_y, pcm_w, pcm_h = lx + 8, ly + 4, lw - 16, 36
    parts.append(f'<rect x="{pcm_x:.1f}" y="{pcm_y:.1f}" width="{pcm_w:.1f}" height="{pcm_h:.1f}" rx="3" fill="#064e3b" stroke="#065f46" stroke-width="1" />')
    # Protection ICs underneath Kapton
    parts.append(f'<rect x="{pcm_x + 42:.1f}" y="{pcm_y + 10:.1f}" width="18" height="14" rx="2" fill="#18181b" />')
    parts.append(f'<rect x="{pcm_x + 96:.1f}" y="{pcm_y + 10:.1f}" width="22" height="14" rx="2" fill="#18181b" />')
    # Nickel battery tabs
    parts.append(f'<rect x="{pcm_x + 20:.1f}" y="{pcm_y + 24:.1f}" width="16" height="10" fill="#cbd5e1" />')
    parts.append(f'<rect x="{pcm_x + pcm_w - 36:.1f}" y="{pcm_y + 24:.1f}" width="16" height="10" fill="#cbd5e1" />')
    # Amber Kapton wrap
    parts.append(f'<rect x="{lx + 3:.1f}" y="{ly - 2:.1f}" width="{lw - 6:.1f}" height="46" rx="4" fill="url(#kaptonGrad)" stroke="#b45309" stroke-width="1.1" />')
    parts.append(f'<line x1="{lx + 8:.1f}" y1="{ly + 6:.1f}" x2="{lx + lw - 8:.1f}" y2="{ly + 6:.1f}" stroke="#fef3c7" stroke-opacity="0.45" stroke-width="2" />')
    parts.append(f'<text x="{pcm_x + pcm_w - 28:.1f}" y="{ly + 16:.1f}" font-family="Consolas, monospace" font-size="11" font-weight="800" fill="#7f1d1d">+</text>')
    parts.append(f'<text x="{pcm_x + pcm_w - 28:.1f}" y="{ly + 34:.1f}" font-family="Consolas, monospace" font-size="11" font-weight="800" fill="#0f172a">-</text>')

    # 3) Seeed Studio XIAO ESP32-C6 (Belly-Down / Back Solder-Side UP)
    xx, xy, xw, xh = rect_px(bx0, by0, bx1, by1)
    # USB-C Stainless Steel Shroud protruding at -Y bottom
    usb_cx_px, _ = pt(xiao_cx, by0)
    usb_w_px = 8.94 * S
    usb_h_px = 34.0
    parts.append(f'<rect x="{usb_cx_px - 0.5 * usb_w_px + 2:.1f}" y="{xy + xh - 10:.1f}" width="{usb_w_px:.1f}" height="{usb_h_px:.1f}" rx="8" fill="#020617" fill-opacity="0.35" />')
    parts.append(f'<rect x="{usb_cx_px - 0.5 * usb_w_px:.1f}" y="{xy + xh - 12:.1f}" width="{usb_w_px:.1f}" height="{usb_h_px:.1f}" rx="8" fill="url(#steelBrush)" stroke="#475569" stroke-width="1.6" />')
    parts.append(f'<rect x="{usb_cx_px - 0.5 * usb_w_px + 14:.1f}" y="{xy + xh + 6:.1f}" width="{usb_w_px - 28:.1f}" height="8" rx="3" fill="#64748b" fill-opacity="0.55" />')

    # PCB Drop Shadow & Matte-Black ENIG Body
    parts.append(f'<rect x="{xx + 3:.1f}" y="{xy + 4:.1f}" width="{xw:.1f}" height="{xh:.1f}" rx="8" fill="#020617" fill-opacity="0.38" />')
    parts.append(f'<rect x="{xx:.1f}" y="{xy:.1f}" width="{xw:.1f}" height="{xh:.1f}" rx="8" fill="url(#pcbBlack)" stroke="#334155" stroke-width="1.6" />')

    # Antenna Keepout Silkscreen (+Y top-right on belly-down C6)
    ax0, ay0, aw, ah = rect_px(34.63, 2.425, 42.03, 4.425)
    parts.append(f'<rect x="{ax0:.1f}" y="{ay0:.1f}" width="{aw:.1f}" height="{ah:.1f}" rx="3" fill="#27272a" stroke="#71717a" stroke-width="1" stroke-dasharray="3 2" />')
    parts.append(f'<text x="{ax0 + 0.5 * aw:.1f}" y="{ay0 + 0.5 * ah + 3.5:.1f}" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="8.5" font-weight="700" fill="#a1a1aa">CERAMIC ANT</text>')

    # Backside Silkscreen Branding
    cx_px, cy_px = pt(xiao_cx, xiao_cy + 1.0)
    parts.append(
        f'<text x="{cx_px:.1f}" y="{cy_px + 28:.1f}" text-anchor="middle" transform="rotate(-90 {cx_px:.1f} {cy_px + 28:.1f})" '
        f'font-family="Consolas, monospace" font-size="11.5" font-weight="700" fill="#64748b" letter-spacing="0.6">seeed XIAO ESP32-C6</text>'
    )

    # Backside LiPo BAT+ / BAT- Solder Pads
    bat_pos_px = pt(32.5, -2.5)
    bat_neg_px = pt(36.8, -2.5)
    for bpx, bpy, blbl, bcol in ((bat_pos_px[0], bat_pos_px[1], "BAT+", "#fca5a5"), (bat_neg_px[0], bat_neg_px[1], "BAT-", "#cbd5e1")):
        parts.append(f'<rect x="{bpx - 9:.1f}" y="{bpy - 7:.1f}" width="18" height="14" rx="2.5" fill="url(#goldEnig)" stroke="#713f12" stroke-width="1.1" />')
        parts.append(f'<text x="{bpx:.1f}" y="{bpy - 10:.1f}" text-anchor="middle" font-family="Consolas, monospace" font-size="9.5" font-weight="800" fill="{bcol}">{blbl}</text>')

    # 4 tiny debug/JTAG back test pads (authentic XIAO C6 back look)
    for tx_mm, ty_mm in ((31.5, -8.5), (33.5, -8.5), (35.5, -8.5), (37.5, -8.5)):
        tpx, tpy = pt(tx_mm, ty_mm)
        parts.append(f'<circle cx="{tpx:.1f}" cy="{tpy:.1f}" r="3.4" fill="url(#goldEnig)" stroke="#713f12" stroke-width="0.8" />')

    # 14 Castellated Half-Moon Gold Pads
    left_names = ("D6", "D5", "D4", "D3", "D2", "D1", "D0")
    right_names = ("D7", "D8", "D9", "D10", "3V3", "GND", "5V")
    active_pins = {"D5", "D4", "D3", "D2", "D1", "D0", "GND"}
    pin_px = {}
    for pname in left_names:
        px_v, py_v = pt(*pins[pname])
        pin_px[pname] = (px_v, py_v)
        parts.append(f'<rect x="{xx - 1.5:.1f}" y="{py_v - 9:.1f}" width="22" height="18" rx="3.5" fill="url(#goldEnig)" stroke="#713f12" stroke-width="1.1" />')
        parts.append(f'<circle cx="{px_v:.1f}" cy="{py_v:.1f}" r="3.6" fill="#0f172a" stroke="#713f12" stroke-width="0.8" />')
        tcol = "#ffffff" if pname in active_pins else "#94a3b8"
        parts.append(f'<text x="{xx + 25:.1f}" y="{py_v + 4:.1f}" text-anchor="start" font-family="Consolas, monospace" font-size="10.5" font-weight="800" fill="{tcol}">{pname}</text>')

    for pname in right_names:
        px_v, py_v = pt(*pins[pname])
        pin_px[pname] = (px_v, py_v)
        parts.append(f'<rect x="{xx + xw - 20.5:.1f}" y="{py_v - 9:.1f}" width="22" height="18" rx="3.5" fill="url(#goldEnig)" stroke="#713f12" stroke-width="1.1" />')
        parts.append(f'<circle cx="{px_v:.1f}" cy="{py_v:.1f}" r="3.6" fill="#0f172a" stroke="#713f12" stroke-width="0.8" />')
        tcol = "#ffffff" if pname in active_pins else "#94a3b8"
        parts.append(f'<text x="{xx + xw - 25:.1f}" y="{py_v + 4:.1f}" text-anchor="end" font-family="Consolas, monospace" font-size="10.5" font-weight="800" fill="{tcol}">{pname}</text>')

    # 4) 2 × 220 kΩ Voltage Divider Resistors (R1, R2): BAT+ -> R1 -> [midpoint -> D0] -> R2 -> GND
    r_mid = pt(35.2, -15.0)
    r1_c = pt(31.8, -15.0)
    r2_c = pt(38.6, -15.0)
    r1_left = (r1_c[0] - 14.0, r1_c[1])
    r1_right = (r1_c[0] + 14.0, r1_c[1])
    r2_left = (r2_c[0] - 14.0, r2_c[1])
    r2_right = (r2_c[0] + 14.0, r2_c[1])

    # BAT+ -> R1 (Red feed tucked cleanly down X=30.2 clear of JTAG pads & left pin text)
    parts.append(wire_3d([bat_pos_px, pt(30.2, -2.5), pt(30.2, -15.0), r1_left], NET_COLORS["BAT+"], width=2.4, r=4.0))
    # R1 <-> R2 metallic midpoint link
    parts.append(wire_3d([r1_right, r_mid, r2_left], "#94a3b8", width=2.4, r=2.0))
    # Midpoint -> D0 (BATT_ADC sky-blue tap routed below R1 at Y=-15.9 straight into bottom of D0 pad)
    parts.append(wire_3d([r_mid, pt(35.2, -15.9), pt(27.59, -15.9), pin_px["D0"]], NET_COLORS["BATT_ADC"], width=2.4, r=4.0))
    # R2 -> GND (Slate ground return into bottom of GND pad, clear of 5V pad at X=42.83? Route at X=41.5 -> GND)
    parts.append(wire_3d([r2_right, pt(41.3, -15.0), pt(41.3, -10.915), pin_px["GND"]], NET_COLORS["GND_SW"], width=2.4, r=4.0))
    # Midpoint junction dot
    parts.append(f'<circle cx="{r_mid[0]:.1f}" cy="{r_mid[1]:.1f}" r="3.4" fill="{NET_COLORS["BATT_ADC"]}" stroke="#ffffff" stroke-width="1.1" />')

    for rx_c, ry_c, rlbl in ((r1_c[0], r1_c[1], "R1"), (r2_c[0], r2_c[1], "R2")):
        # Metallic end caps + epoxy cylinder + 220kΩ bands (Red, Red, Yellow, Gold)
        parts.append(f'<rect x="{rx_c - 13:.1f}" y="{ry_c - 5.2:.1f}" width="26" height="10.4" rx="3.2" fill="url(#resBody)" stroke="#78350f" stroke-width="1.0" />')
        parts.append(f'<rect x="{rx_c - 14:.1f}" y="{ry_c - 5.6:.1f}" width="5" height="11.2" rx="1.5" fill="url(#steelBrush)" />')
        parts.append(f'<rect x="{rx_c + 9:.1f}" y="{ry_c - 5.6:.1f}" width="5" height="11.2" rx="1.5" fill="url(#steelBrush)" />')
        for bx_off, bcol in ((-6, "#dc2626"), (-2, "#dc2626"), (2, "#eab308"), (6, "#ca8a04")):
            parts.append(f'<rect x="{rx_c + bx_off:.1f}" y="{ry_c - 4.9:.1f}" width="2.4" height="9.8" fill="{bcol}" />')
        parts.append(f'<text x="{rx_c:.1f}" y="{ry_c - 7.5:.1f}" text-anchor="middle" font-family="Consolas, monospace" font-size="8.5" font-weight="800" fill="#e2e8f0">{rlbl}</text>')

    # 5) SW1 6.05 x 6.05 mm Tactile Push-Button Switch at (35.21, +8.96)
    swx, swy, sww, swh = rect_px(sw_cx - 3.025, sw_cy - 3.025, sw_cx + 3.025, sw_cy + 3.025)
    sw_c_px = pt(sw_cx, sw_cy)
    # 4 corner gull-wing legs
    sw_legs = [
        (swx - 8, swy + 8),
        (swx + sww - 4, swy + 8),
        (swx - 8, swy + swh - 16),
        (swx + sww - 4, swy + swh - 16),
    ]
    for lx_s, ly_s in sw_legs:
        parts.append(f'<rect x="{lx_s:.1f}" y="{ly_s:.1f}" width="12" height="8" rx="1.5" fill="url(#steelBrush)" stroke="#475569" stroke-width="1" />')
    # Molded housing + stamped stainless retainer plate + 4 heat-stake dots + central dome actuator
    parts.append(f'<rect x="{swx + 2:.1f}" y="{swy + 3:.1f}" width="{sww:.1f}" height="{swh:.1f}" rx="5" fill="#020617" fill-opacity="0.35" />')
    parts.append(f'<rect x="{swx:.1f}" y="{swy:.1f}" width="{sww:.1f}" height="{swh:.1f}" rx="5" fill="#18181b" stroke="#334155" stroke-width="1.4" />')
    parts.append(f'<rect x="{swx + 6:.1f}" y="{swy + 6:.1f}" width="{sww - 12:.1f}" height="{swh - 12:.1f}" rx="4" fill="url(#steelBrush)" stroke="#64748b" stroke-width="1.1" />')
    for hx_s, hy_s in ((swx + 12, swy + 12), (swx + sww - 12, swy + 12), (swx + 12, swy + swh - 12), (swx + sww - 12, swy + swh - 12)):
        parts.append(f'<circle cx="{hx_s:.1f}" cy="{hy_s:.1f}" r="3.2" fill="#18181b" />')
    parts.append(f'<circle cx="{sw_c_px[0]:.1f}" cy="{sw_c_px[1]:.1f}" r="{1.75 * S:.1f}" fill="url(#swButtonDome)" stroke="#0f172a" stroke-width="1.4" />')
    parts.append(f'<ellipse cx="{sw_c_px[0] - 6:.1f}" cy="{sw_c_px[1] - 7:.1f}" rx="8" ry="4.5" fill="#ffffff" fill-opacity="0.22" />')

    # 6) Shaded 3D 30 AWG FEP Wiring (All 9 Base + Spine Leads)
    # Battery leads via +Y corridor over DIV1
    bat_p_pts = [pt(22.5, 14.4), pt(25.5, 14.4), pt(28.5, 7.0), bat_pos_px]
    bat_n_pts = [pt(22.5, 13.0), pt(25.5, 13.0), pt(28.5, 5.2), bat_neg_px]
    parts.append(wire_3d(bat_p_pts, NET_COLORS["BAT+"], width=5.6, r=9))
    parts.append(wire_3d(bat_n_pts, NET_COLORS["BAT-"], width=5.6, r=9))

    # SW1 leads (Blue D1 via left drop-in slot X=30.2, Slate GND along right wall)
    sw_leg_bl = (swx - 2, swy + swh - 12)
    sw_leg_br = (swx + sww + 2, swy + swh - 12)
    parts.append(wire_3d([pin_px["D1"], pt(25.5, -10.9), pt(25.5, 1.8), pt(30.2, 4.8), pt(30.2, 7.2), sw_leg_bl], NET_COLORS["BTN1_D1"], width=5.0, r=8))
    parts.append(wire_3d([pin_px["GND"], pt(44.8, -10.9), pt(44.8, 5.6), sw_leg_br], NET_COLORS["GND_SW"], width=5.0, r=8))

    # 5-Wire Clamshell Mic Ribbon -> Base -Y Dock (X = 21.5..24.3) -> Exit -Y Spine
    dock_xs = [21.5, 22.2, 22.9, 23.6, 24.3]
    # MIC_PWR (D5)
    parts.append(wire_3d([pin_px["D5"], pt(25.5, -0.76), pt(25.5, -11.5), pt(dock_xs[0], -11.5), pt(dock_xs[0], -19.8)], NET_COLORS["MIC_PWR"], width=4.8, r=7))
    # MIC_GND (GND routed under USB-C)
    parts.append(wire_3d([pin_px["GND"], pt(43.8, -15.6), pt(35.2, -15.6), pt(26.5, -15.6), pt(dock_xs[1], -15.6), pt(dock_xs[1], -19.8)], NET_COLORS["MIC_GND"], width=4.8, r=7))
    # MIC_SCK (D2)
    parts.append(wire_3d([pin_px["D2"], pt(24.9, -8.38), pt(dock_xs[2], -8.38), pt(dock_xs[2], -19.8)], NET_COLORS["MIC_SCK"], width=4.8, r=7))
    # MIC_WS (D3)
    parts.append(wire_3d([pin_px["D3"], pt(25.2, -5.84), pt(dock_xs[3], -5.84), pt(dock_xs[3], -19.8)], NET_COLORS["MIC_WS"], width=4.8, r=7))
    # MIC_SD (D4)
    parts.append(wire_3d([pin_px["D4"], pt(25.4, -3.30), pt(dock_xs[4], -3.30), pt(dock_xs[4], -19.8)], NET_COLORS["MIC_SD"], width=4.8, r=7))

    # Translucent Amber Kapton Strain-Relief Strip across Base -Y Ribbon Dock
    kx, ky, kw, kh = rect_px(20.1, -16.6, 25.1, -15.0)
    parts.append(f'<rect x="{kx:.1f}" y="{ky:.1f}" width="{kw:.1f}" height="{kh:.1f}" rx="3" fill="url(#kaptonGrad)" stroke="#b45309" stroke-width="1.2" />')

    # Solder Domes on all active soldered terminals
    for pname in ("D5", "D4", "D3", "D2", "D1", "D0", "GND"):
        parts.append(solder_dome(*pin_px[pname], r=4.8))
    parts.append(solder_dome(*bat_pos_px, r=4.6))
    parts.append(solder_dome(*bat_neg_px, r=4.6))
    parts.append(solder_dome(*sw_leg_bl, r=4.4))
    parts.append(solder_dome(*sw_leg_br, r=4.4))

    # Clean Margin Numbered Callout Badges (zero text over hardware!)
    callouts = [
        (pt(-5.2, 10.5),  pt(-11.0, 14.0), (112, 232), "1", "#1e3a5f"),
        (pt(14.5, 13.5),  pt(14.5, 22.0),  (320, 210), "2", "#b45309"),
        (pt(12.2, -7.8),  pt(9.0, -22.5),  (256, 955), "3", "#475569"),
        (pt(35.2, -17.5), pt(35.2, -23.0), (820, 962), "4", "#0f172a"),
        (pt(20.6, -15.8), pt(18.0, -22.8), (532, 962), "5", "#0284c7"),
        (pt(35.2, 8.96),  pt(35.2, 22.5),  (820, 210), "6", "#2563eb"),
        (pt(30.2, 5.8),   pt(27.0, 22.5),  (688, 210), "7", "#0369a1"),
        (pt(38.6, -15.0), pt(48.0, -17.2), (1176, 860), "8", "#0284c7"),
        (pt(41.0, -12.0), pt(50.5, -12.0), (1176, 770), "9", "#dc2626"),
        (pt(53.0, 0.0),   pt(59.0, 0.0),   (1182, 588), "10", "#1e3a5f"),
    ]
    for t_pt, e_pt, b_pt, num, col in callouts:
        parts.append(leader_callout(t_pt, e_pt, b_pt, num, bg=col))

    # Scale bar bottom-left of viewport
    sb_x0, sb_y = 66, 1036
    sb_len = 10.0 * S
    parts.append(f'<line x1="{sb_x0}" y1="{sb_y}" x2="{sb_x0 + sb_len:.1f}" y2="{sb_y}" stroke="#0f172a" stroke-width="2.6" />')
    parts.append(f'<line x1="{sb_x0}" y1="{sb_y - 5}" x2="{sb_x0}" y2="{sb_y + 5}" stroke="#0f172a" stroke-width="2.2" />')
    parts.append(f'<line x1="{sb_x0 + sb_len:.1f}" y1="{sb_y - 5}" x2="{sb_x0 + sb_len:.1f}" y2="{sb_y + 5}" stroke="#0f172a" stroke-width="2.2" />')
    parts.append(f'<text x="{sb_x0 + 0.5 * sb_len:.1f}" y="{sb_y - 10}" text-anchor="middle" font-family="Consolas, monospace" font-size="11" font-weight="700" fill="#0f172a">10 mm (1:1 BRep)</text>')

    # Right Legend Card
    legend_rows = [
        ("1", "66.90 × 38.60 mm Flush Strap Wings", "10.2° straight taper + 32.60 mm Polar H10 buckle slot", "#1e3a5f"),
        ("2", "+Y Kapton PCM & Battery Corridor", "LP502030 +Y tabs exit clean corridor (BAT+ Red, BAT- Blk)", "#b45309"),
        ("3", "LP502030 3.7 V 250 mAh LiPo Cell", "31.40 mm Bay 1 beside -Y dock (~11 hr active / ~24 µA sleep)", "#475569"),
        ("4", "XIAO ESP32-C6 (Belly-Down) + USB-C", "3.30 mm airgap corner piers; flush -Y stadium USB-C wall", "#0f172a"),
        ("5", "-Y Clamshell Dock & Kapton Tie-Down", "5× 30 AWG FEP (D5, GND, D2, D3, D4) strain-relieved at Z=5.20", "#0284c7"),
        ("6", "SW1 6.05 × 6.05 mm Tactile Switch", "Shared-wall cradle at (35.21, +8.96); D1 wake + GND return", "#2563eb"),
        ("7", "Under-C6 Drop-In Wire Slot & Saddle", "2.40 mm open-top slot + DIV1 middle-2/3 wire saddle (Z=5.20)", "#0369a1"),
        ("8", "2 × 220 kΩ Voltage Divider (D0 / A0)", "BAT+ → R1 → D0 ← R2 ← GND tucked < Z=6.0 mm", "#0284c7"),
        ("9", "0.40 mm LED Windows & RST Pinhole", "Recessed floor CHG1/D4 diffusers + Ø1.80 mm K1 reset bore", "#dc2626"),
        ("10", "Slotted Cantilever Snap Tabs (-X/+X)", "10 mm wide, 0.80 mm relief slots, 0.45 mm net barb interference", "#1e3a5f"),
    ]
    legend_panel(
        parts,
        "BASE INSTALLED HARDWARE KEY",
        legend_rows,
        "BASE LEAD CUT LENGTHS (+5 mm TRIM)",
        [
            "BAT+ / BAT- : 33 mm (Red / Black FEP)",
            "BTN1_D1     : 40 mm (Blue FEP -> SW1)",
            "GND_SW      : 38 mm (Slate FEP -> SW1)",
            "MIC_PWR     : 40 mm (Red FEP -> D5/GPIO23)",
            "MIC_GND     : 42 mm (Black FEP -> GND)",
            "SCK/WS/SD   : 38 / 38 / 37 mm (D2/D3/D4)",
        ],
    )

    parts.append("</svg>\n")
    return "\n".join(parts)


def build_d2_lid_installed_svg() -> str:
    lid_step = os.path.join(MODELS_DIR, "armoryclicker_v313_lid_d2_down_out.step")
    lid_print = import_step(lid_step)
    # Open-clamshell orientation: Base (-Y spine bottom) <-> Lid (-Y spine top), X identical [0..48.80]
    lid_open = lid_print.rotate(Axis.Z, 180.0).translate((48.80, 0.0, 0.0))

    S = 18.2
    CX_MM, CY_MM = 24.40, 0.0
    OX, OY = 650.0, 590.0

    def pt(xm, ym):
        return (OX + (xm - CX_MM) * S, OY - (ym - CY_MM) * S)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" style="background:#f8fafc">',
        shared_defs(),
        f'<rect x="0" y="0" width="{W}" height="{H}" fill="url(#bgGrad)" />',
        f'<rect x="14" y="14" width="{W - 28}" height="{H - 28}" rx="16" fill="none" stroke="#cbd5e1" stroke-width="2" />',
    ]

    # Header
    parts.append(
        '<text x="36" y="48" font-family="Segoe UI, Arial, sans-serif" font-size="24" font-weight="800" fill="#0f172a">'
        'ARMORYCLICKER v3.13 — D2 DOWN &amp; OUT LID (FULLY INSTALLED DUAL-MIC)</text>'
    )
    parts.append(
        '<text x="36" y="73" font-family="Segoe UI, Arial, sans-serif" font-size="13.5" font-weight="500" fill="#475569">'
        'True 1:1 OpenCASCADE BRep Slice (armoryclicker_v313_lid_d2_down_out.step)  •  360° Mic Cups + Dual INMP441 + 5× Septum Jumpers + -Y Spine Dock</text>'
    )
    parts.append('<rect x="1410" y="24" width="354" height="54" rx="10" fill="#f0fdfa" stroke="#0d9488" stroke-width="1.6" />')
    parts.append('<text x="1587" y="47" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="12.5" font-weight="800" fill="#115e59">OPEN-CLAMSHELL BENCH VIEW</text>')
    parts.append('<text x="1587" y="65" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="11.2" font-weight="600" fill="#0f766e">Mics Solder-Side UP (Port Down)  •  Fold 180° Over -Y Top</text>')
    parts.append('<line x1="30" y1="92" x2="1770" y2="92" stroke="#cbd5e1" stroke-width="1.5" />')

    # Main Viewport Card
    parts.append('<rect x="36" y="112" width="1232" height="960" rx="14" fill="#ffffff" stroke="#cbd5e1" stroke-width="1.6" />')
    parts.append('<g opacity="0.45">')
    for gx in range(80, 1240, 40):
        parts.append(f'<line x1="{gx}" y1="126" x2="{gx}" y2="1058" stroke="#f1f5f9" stroke-width="1" />')
    for gy in range(140, 1060, 40):
        parts.append(f'<line x1="50" y1="{gy}" x2="1254" y2="{gy}" stroke="#f1f5f9" stroke-width="1" />')
    parts.append('</g>')

    # Orientation Edge Banners
    parts.append('<rect x="430" y="128" width="440" height="26" rx="13" fill="#0284c7" />')
    parts.append('<text x="650" y="145" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="11.5" font-weight="800" fill="#ffffff">▲ -Y CLAMSHELL FOLD SPINE (FROM BASE -Y RIBBON DOCK) ▲</text>')
    parts.append('<rect x="448" y="1028" width="404" height="24" rx="12" fill="#f1f5f9" stroke="#cbd5e1" stroke-width="1.2" />')
    parts.append('<text x="650" y="1044" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="11" font-weight="800" fill="#334155">▼ +Y FAR WALL (D2 OUTBOARD CANCEL PORT &amp; TONGUE NOTCH) ▼</text>')

    # 1) Ground-Truth Multi-Z BRep PETG Lid Shell (open-clamshell)
    d_05 = slice_to_svg_path(lid_open, 0.50, pt)
    d_14 = slice_to_svg_path(lid_open, 1.40, pt)
    d_22 = slice_to_svg_path(lid_open, 2.20, pt)
    d_33 = slice_to_svg_path(lid_open, 3.30, pt)
    d_49 = slice_to_svg_path(lid_open, 4.90, pt)

    parts.append(f'<g transform="translate(4, 6)" opacity="0.22"><path d="{d_05}" fill="#020617" fill-rule="evenodd" /></g>')
    # Outer dome shell (Z_p = 0.50: includes U-slot opening & grip cuts visible as deep floor)
    parts.append(f'<path d="{d_05}" fill="url(#tealFloor)" fill-rule="evenodd" stroke="#064e3b" stroke-width="1.4" />')
    # Z_p = 1.40: roof floor + C6 clearance pocket + D2 tunnel ceiling
    parts.append(f'<path d="{d_14}" fill="url(#tealOuter)" fill-rule="evenodd" stroke="#0f5c54" stroke-width="1.0" />')
    # Z_p = 2.20: 360-deg cup base, 1.40 mm septum, seal rings, -Y Lid dock cheeks
    parts.append(f'<path d="{d_22}" fill="url(#tealWall)" fill-rule="evenodd" stroke="#064e3b" stroke-width="1.1" />')
    # Z_p = 3.30: tall 360-deg cup rims, SW1 plunger shaft, outer skirt w/ snap grooves
    parts.append(f'<path d="{d_33}" fill="#24a192" fill-rule="evenodd" stroke="#0f5c54" stroke-width="1.1" />')
    # Z_p = 4.90: top mating rim at split plane + -Y alignment notch
    parts.append(f'<path d="{d_49}" fill="url(#tealRim)" fill-rule="evenodd" stroke="#064e3b" stroke-width="1.3" />')

    # Subtle highlight on SW1 raised plunger stalk at (35.21, y_open = -8.960)
    pl_x, pl_y = pt(35.21, -8.960)
    parts.append(f'<circle cx="{pl_x + 2:.1f}" cy="{pl_y + 3:.1f}" r="{2.1 * S:.1f}" fill="#020617" fill-opacity="0.25" />')
    parts.append(f'<circle cx="{pl_x:.1f}" cy="{pl_y:.1f}" r="{2.1 * S:.1f}" fill="url(#tealRim)" stroke="#064e3b" stroke-width="1.4" />')
    parts.append(f'<circle cx="{pl_x - 4:.1f}" cy="{pl_y - 5:.1f}" r="{0.9 * S:.1f}" fill="#ffffff" fill-opacity="0.25" />')

    # 2) X-Ray Translucent Acoustic Duct Overlays inside Roof (MK1 45° Corner + MK2 D2 28.5° Outboard)
    mk1_c = (13.80, +7.90)
    mk2_c = (13.80, -7.90)
    mk1_exit = (1.90, +17.40)
    mk2_exit = (20.00, -19.30)

    for c_mm, e_mm, col_d, lbl in (
        (mk1_c, mk1_exit, "#38bdf8", "45° Mouth Snorkel"),
        (mk2_c, mk2_exit, "#fbbf24", "28.5° D2 Cancel Tunnel"),
    ):
        p_c, p_e = pt(*c_mm), pt(*e_mm)
        parts.append(
            f'<line x1="{p_c[0]:.1f}" y1="{p_c[1]:.1f}" x2="{p_e[0]:.1f}" y2="{p_e[1]:.1f}" '
            f'stroke="{col_d}" stroke-width="{3.2 * S:.1f}" stroke-opacity="0.24" stroke-linecap="round" />'
        )
        parts.append(
            f'<line x1="{p_c[0]:.1f}" y1="{p_c[1]:.1f}" x2="{p_e[0]:.1f}" y2="{p_e[1]:.1f}" '
            f'stroke="{col_d}" stroke-width="2.0" stroke-dasharray="6 4" stroke-linecap="round" />'
        )
        parts.append(f'<circle cx="{p_e[0]:.1f}" cy="{p_e[1]:.1f}" r="5.5" fill="{col_d}" stroke="#0f172a" stroke-width="1.5" />')

    # External 40.0 mm Acoustic Port Baseline Dimension Line on Left Margin
    p_ex1 = pt(*mk1_exit)
    p_ex2 = pt(*mk2_exit)
    dim_x = 128.0
    parts.append(f'<line x1="{p_ex1[0]:.1f}" y1="{p_ex1[1]:.1f}" x2="{dim_x - 8:.1f}" y2="{p_ex1[1]:.1f}" stroke="#64748b" stroke-width="1.1" stroke-dasharray="4 3" />')
    parts.append(f'<line x1="{p_ex2[0]:.1f}" y1="{p_ex2[1]:.1f}" x2="{dim_x - 8:.1f}" y2="{p_ex2[1]:.1f}" stroke="#64748b" stroke-width="1.1" stroke-dasharray="4 3" />')
    parts.append(f'<line x1="{dim_x}" y1="{p_ex1[1]:.1f}" x2="{dim_x}" y2="{p_ex2[1]:.1f}" stroke="#0f172a" stroke-width="1.8" />')
    parts.append(f'<circle cx="{dim_x}" cy="{p_ex1[1]:.1f}" r="3.5" fill="#0f172a" />')
    parts.append(f'<circle cx="{dim_x}" cy="{p_ex2[1]:.1f}" r="3.5" fill="#0f172a" />')
    mid_y = 0.5 * (p_ex1[1] + p_ex2[1])
    parts.append(f'<rect x="{dim_x - 54:.1f}" y="{mid_y - 22:.1f}" width="108" height="44" rx="8" fill="#0f172a" />')
    parts.append(f'<text x="{dim_x:.1f}" y="{mid_y - 3:.1f}" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="12" font-weight="800" fill="#38bdf8">40.0 mm</text>')
    parts.append(f'<text x="{dim_x:.1f}" y="{mid_y + 13:.1f}" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="10" font-weight="600" fill="#e2e8f0">Port Baseline</text>')

    # 3) Installed INMP441 Circular MEMS Mic Modules (Ø14.0 mm inside Ø14.40 mm 360° cups)
    def draw_installed_mic(cx_mm: float, cy_mm: float, uid: str, lr_mode: str):
        mcx, mcy = pt(cx_mm, cy_mm)
        r_pcb = 7.00 * S  # 127.4 px

        # Shadow + matte-black circular PCB + gold ENIG edge ring
        parts.append(f'<circle cx="{mcx + 2.5:.1f}" cy="{mcy + 3.5:.1f}" r="{r_pcb:.1f}" fill="#020617" fill-opacity="0.42" />')
        parts.append(f'<circle cx="{mcx:.1f}" cy="{mcy:.1f}" r="{r_pcb:.1f}" fill="url(#pcbBlack)" stroke="url(#goldEnig)" stroke-width="2.4" />')
        parts.append(f'<circle cx="{mcx:.1f}" cy="{mcy:.1f}" r="{r_pcb - 4.5:.1f}" fill="none" stroke="#3f3f46" stroke-width="1.0" />')

        # Faint dashed center circle showing underside gold acoustic port against seal ring
        parts.append(f'<circle cx="{mcx:.1f}" cy="{mcy:.1f}" r="{1.50 * S:.1f}" fill="none" stroke="#eab308" stroke-width="1.2" stroke-dasharray="3 2" stroke-opacity="0.55" />')

        # Realistic brushed metallic INMP441 MEMS shield can (3.20 x 4.40 mm centered, clear of pad silkscreen)
        can_w, can_h = 3.20 * S, 4.40 * S
        parts.append(f'<rect x="{mcx - 0.5 * can_w + 1.5:.1f}" y="{mcy - 0.5 * can_h + 2.0:.1f}" width="{can_w:.1f}" height="{can_h:.1f}" rx="4" fill="#000000" fill-opacity="0.40" />')
        parts.append(f'<rect x="{mcx - 0.5 * can_w:.1f}" y="{mcy - 0.5 * can_h:.1f}" width="{can_w:.1f}" height="{can_h:.1f}" rx="4" fill="url(#steelBrush)" stroke="#475569" stroke-width="1.4" />')
        parts.append(f'<text x="{mcx:.1f}" y="{mcy - 4:.1f}" text-anchor="middle" font-family="Consolas, monospace" font-size="10" font-weight="800" fill="#1e293b">INMP441</text>')
        parts.append(f'<text x="{mcx:.1f}" y="{mcy + 11:.1f}" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="8.8" font-weight="700" fill="#475569">{uid}</text>')

        # Miniature 0402 ceramic decoupling capacitor next to VDD/GND
        cap_x, cap_y = mcx - 20, mcy - 44
        parts.append(f'<rect x="{cap_x - 7:.1f}" y="{cap_y - 3.5:.1f}" width="14" height="7" rx="1.5" fill="#b45309" stroke="#78350f" stroke-width="0.8" />')
        parts.append(f'<rect x="{cap_x - 7:.1f}" y="{cap_y - 3.5:.1f}" width="3.5" height="7" fill="#cbd5e1" />')
        parts.append(f'<rect x="{cap_x + 3.5:.1f}" y="{cap_y - 3.5:.1f}" width="3.5" height="7" fill="#cbd5e1" />')

        # 6 Gold ENIG Pads (2.54 mm pitch, ±4.5 mm X offset -> generous gap around shield can)
        px_l = mcx - 4.5 * S
        px_r = mcx + 4.5 * S
        rows_y = [mcy - 2.54 * S, mcy, mcy + 2.54 * S]
        pad_map = {}

        for pname, py_v, tcol in (("GND", rows_y[0], "#cbd5e1"), ("VDD", rows_y[1], "#fca5a5"), ("SD", rows_y[2], "#fcd34d")):
            pad_map[pname] = (px_l, py_v)
            parts.append(f'<circle cx="{px_l:.1f}" cy="{py_v:.1f}" r="11.0" fill="url(#goldEnig)" stroke="#713f12" stroke-width="1.4" />')
            parts.append(f'<circle cx="{px_l:.1f}" cy="{py_v:.1f}" r="3.8" fill="#0f172a" />')
            parts.append(f'<text x="{px_l + 14:.1f}" y="{py_v + 3.8:.1f}" text-anchor="start" font-family="Consolas, monospace" font-size="10.2" font-weight="800" fill="{tcol}">{pname}</text>')

        for pname, py_v, tcol in (("L/R", rows_y[0], "#f8fafc"), ("WS", rows_y[1], "#86efac"), ("SCK", rows_y[2], "#c4b5fd")):
            pad_map[pname] = (px_r, py_v)
            parts.append(f'<circle cx="{px_r:.1f}" cy="{py_v:.1f}" r="11.0" fill="url(#goldEnig)" stroke="#713f12" stroke-width="1.4" />')
            parts.append(f'<circle cx="{px_r:.1f}" cy="{py_v:.1f}" r="3.8" fill="#0f172a" />')
            parts.append(f'<text x="{px_r - 14:.1f}" y="{py_v + 3.8:.1f}" text-anchor="end" font-family="Consolas, monospace" font-size="10.2" font-weight="800" fill="{tcol}">{pname}</text>')

        # L/R Channel Strap Jumper inside PCB perimeter
        p_lr = pad_map["L/R"]
        if lr_mode == "GND":
            p_g = pad_map["GND"]
            parts.append(wire_3d([p_lr, (p_lr[0], p_lr[1] - 30), (p_g[0], p_g[1] - 30), p_g], NET_COLORS["MIC_GND"], width=4.6, r=7))
        else:
            p_v = pad_map["VDD"]
            parts.append(wire_3d([p_lr, (p_lr[0], p_lr[1] - 30), (p_v[0] - 24, p_lr[1] - 30), (p_v[0] - 24, p_v[1]), p_v], NET_COLORS["MIC_PWR"], width=4.6, r=7))

        return pad_map

    mk1_p = draw_installed_mic(*mk1_c, "MK1 (L)", "GND")
    mk2_p = draw_installed_mic(*mk2_c, "MK2 (R)", "VDD")

    # 4) 5× 25 mm Septum Bridge Jumpers (MK1 <-> MK2 over 1.40 mm septum at Z = 6.75 mm)
    # Route cleanly along left & right over-rim gutters inside cavity (clear of pads)
    gnd_tx = mk1_p["GND"][0] - 80
    vdd_tx = mk1_p["VDD"][0] - 64
    sd_tx  = mk1_p["SD"][0]  - 48
    ws_tx  = mk1_p["WS"][0]  + 48
    sck_tx = mk1_p["SCK"][0] + 64

    parts.append(wire_3d([mk1_p["GND"], (gnd_tx, mk1_p["GND"][1]), (gnd_tx, mk2_p["GND"][1]), mk2_p["GND"]], NET_COLORS["MIC_GND"], width=4.8, r=8))
    parts.append(wire_3d([mk1_p["VDD"], (vdd_tx, mk1_p["VDD"][1]), (vdd_tx, mk2_p["VDD"][1]), mk2_p["VDD"]], NET_COLORS["MIC_PWR"], width=4.8, r=8))
    parts.append(wire_3d([mk1_p["SD"],  (sd_tx,  mk1_p["SD"][1]),  (sd_tx,  mk2_p["SD"][1]),  mk2_p["SD"]],  NET_COLORS["MIC_SD"],  width=4.8, r=8))
    parts.append(wire_3d([mk1_p["WS"],  (ws_tx,  mk1_p["WS"][1]),  (ws_tx,  mk2_p["WS"][1]),  mk2_p["WS"]],  NET_COLORS["MIC_WS"],  width=4.8, r=8))
    parts.append(wire_3d([mk1_p["SCK"], (sck_tx, mk1_p["SCK"][1]), (sck_tx, mk2_p["SCK"][1]), mk2_p["SCK"]], NET_COLORS["MIC_SCK"], width=4.8, r=8))

    # 5) 5× Clamshell Spine Ribbon Leads: MK1 trunks -> Lid -Y Dock (X=21.5..24.3, y_open=+15.8) -> Exit TOP
    dock_xs = [21.5, 22.2, 22.9, 23.6, 24.3]
    y_lane0 = 316.0
    lane_dy = 9.5
    bus_routes = [
        ("MIC_PWR", (vdd_tx, 0.5 * (mk1_p["VDD"][1] + mk2_p["VDD"][1])), dock_xs[0], y_lane0 + 0 * lane_dy),
        ("MIC_GND", (gnd_tx, 0.5 * (mk1_p["GND"][1] + mk2_p["GND"][1])), dock_xs[1], y_lane0 + 1 * lane_dy),
        ("MIC_SCK", (sck_tx, 0.5 * (mk1_p["SCK"][1] + mk2_p["SCK"][1])), dock_xs[2], y_lane0 + 2 * lane_dy),
        ("MIC_WS",  (ws_tx,  0.5 * (mk1_p["WS"][1]  + mk2_p["WS"][1])),  dock_xs[3], y_lane0 + 3 * lane_dy),
        ("MIC_SD",  (sd_tx,  0.5 * (mk1_p["SD"][1]  + mk2_p["SD"][1])),  dock_xs[4], y_lane0 + 4 * lane_dy),
    ]
    for net, tap_px, dx_mm, ly_px in bus_routes:
        dx_px, _ = pt(dx_mm, 16.0)
        _, top_exit_y = pt(dx_mm, 19.9)
        if tap_px[0] < dx_px:
            # Left trunk -> sweep cleanly above MK1 cup (or under dock) into dock X
            route_pts = [tap_px, (tap_px[0], ly_px), (dx_px, ly_px), (dx_px, top_exit_y)]
        else:
            # Right trunk -> clean corridor right of MK1 cup up to lane Y -> dock X
            route_pts = [tap_px, (tap_px[0], ly_px), (dx_px, ly_px), (dx_px, top_exit_y)]
        parts.append(wire_3d(route_pts, NET_COLORS[net], width=4.8, r=8))
        # Junction dot on trunk tap
        parts.append(f'<circle cx="{tap_px[0]:.1f}" cy="{tap_px[1]:.1f}" r="5.0" fill="{NET_COLORS[net]}" stroke="#ffffff" stroke-width="1.4" />')

    # Translucent Amber Kapton Strain-Relief Strip across Lid -Y Dock (X=20.8..25.2, y_open=+15.0..+16.4)
    kx0, ky1 = pt(20.9, 15.0)
    kx1, ky0 = pt(25.1, 16.5)
    parts.append(f'<rect x="{kx0:.1f}" y="{ky0:.1f}" width="{kx1 - kx0:.1f}" height="{ky1 - ky0:.1f}" rx="3" fill="url(#kaptonGrad)" stroke="#b45309" stroke-width="1.2" />')

    # Solder Domes on all 12 INMP441 pads
    for pad_dict in (mk1_p, mk2_p):
        for p_xy in pad_dict.values():
            parts.append(solder_dome(*p_xy, r=5.0))

    # Clean Margin Numbered Callout Badges
    callouts = [
        (pt(24.7, 15.8),  pt(27.5, 21.8),  (716, 194), "1", "#0284c7"),
        (pt(4.5, 15.3),   pt(2.0, 21.8),   (246, 194), "2", "#0284c7"),
        (pt(8.6, 11.4),   pt(1.5, 11.4),   (166, 382), "3", "#0f766e"),
        (pt(13.8, 0.0),   pt(23.0, 0.0),   (1124, 590), "4", "#0f766e"),
        (pt(8.6, -11.4),  pt(1.5, -11.4),  (166, 798), "5", "#b45309"),
        (pt(18.5, -16.8), pt(18.5, -22.2), (540, 982), "6", "#d97706"),
        (pt(35.2, 8.2),   pt(44.5, 12.0),  (1136, 370), "7", "#0f766e"),
        (pt(35.2, -8.96), pt(46.0, -9.0),  (1136, 754), "8", "#0f172a"),
        (pt(43.1, -4.0),  pt(50.5, -4.0),  (1136, 662), "9", "#475569"),
        (pt(46.5, 0.0),   pt(51.5, 0.0),   (1136, 514), "10", "#115e59"),
    ]
    for t_pt, e_pt, b_pt, num, col in callouts:
        parts.append(leader_callout(t_pt, e_pt, b_pt, num, bg=col))

    # Scale bar bottom-left of viewport
    sb_x0, sb_y = 66, 1036
    sb_len = 10.0 * S
    parts.append(f'<line x1="{sb_x0}" y1="{sb_y}" x2="{sb_x0 + sb_len:.1f}" y2="{sb_y}" stroke="#0f172a" stroke-width="2.6" />')
    parts.append(f'<line x1="{sb_x0}" y1="{sb_y - 5}" x2="{sb_x0}" y2="{sb_y + 5}" stroke="#0f172a" stroke-width="2.2" />')
    parts.append(f'<line x1="{sb_x0 + sb_len:.1f}" y1="{sb_y - 5}" x2="{sb_x0 + sb_len:.1f}" y2="{sb_y + 5}" stroke="#0f172a" stroke-width="2.2" />')
    parts.append(f'<text x="{sb_x0 + 0.5 * sb_len:.1f}" y="{sb_y - 10}" text-anchor="middle" font-family="Consolas, monospace" font-size="11" font-weight="700" fill="#0f172a">10 mm (1:1 BRep)</text>')

    # Right Legend Card
    legend_rows = [
        ("1", "-Y Clamshell Dock & Kapton Anchor", "3.80 mm U-channel @ Z_m=7.95..8.95 + 22.2..24.0 index notch", "#0284c7"),
        ("2", "MK1 45° Mouth Snorkel (3.43 mm²)", "Exits -X/-Y soap-bar corner aimed upward toward mouth", "#0284c7"),
        ("3", "MK1 INMP441 (L/R → GND, Left Ch)", "Ø14.0 mm PCB in 360° cup (0.95 mm rim); port DOWN on seal", "#0f766e"),
        ("4", "1.40 mm Figure-8 Acoustic Septum", "5× 25 mm 30 AWG FEP jumpers dressed cleanly @ Z = 6.75 mm", "#0f766e"),
        ("5", "MK2 INMP441 (L/R → VDD, Right Ch)", "D2 Cancel mic in symmetric 360° cup (15.80 mm center pitch)", "#b45309"),
        ("6", "MK2 28.5° Outboard Tunnel & +Y Notch", "Exits +Y wall @ (20.0, +19.3) -> 40.0 mm baseline; sealed floor", "#d97706"),
        ("7", "+0.75 mm XIAO C6 Ceiling Pocket", "Extra headroom above inverted C6; clear of -Y ribbon dock", "#0f766e"),
        ("8", "SW1 Flex-Paddle Plunger Stalk", "Ø4.20 mm stalk centered at (35.21, +8.96), 0.25 mm rest gap", "#0f172a"),
        ("9", "0.34 mm Flex-Paddle U-Slot & Hinge", "Rounded-far-corner paddle w/ 4 exterior tactile grip grooves", "#475569"),
        ("10", "Lid Perimeter Skirt & Snap Grooves", "Mates over Base -X/+X cantilever barbs (0.132 mm³ check)", "#115e59"),
    ]
    legend_panel(
        parts,
        "D2 LID INSTALLED HARDWARE KEY",
        legend_rows,
        "STEREO BUS & ACOUSTIC SUMMARY",
        [
            "MK1 (Mouth)  : L/R -> GND (Left I2S)",
            "MK2 (Cancel) : L/R -> VDD (Right I2S)",
            "Baseline     : 40.0 mm port-to-port",
            "360° Cups    : Ø14.40 mm, 0.95 mm rim",
            "Over-Rim Dress: Z = 6.75 mm (no pinch)",
            "Audio Verify : /api/mic/stereo-level",
        ],
    )

    parts.append("</svg>\n")
    return "\n".join(parts)


def save_outputs(svg_text: str, base_name: str):
    ET.fromstring(svg_text)  # Validate strict XML well-formedness
    ws_svg = os.path.join(PROJECT_DIR, f"{base_name}.svg")
    with open(ws_svg, "w", encoding="utf-8") as f:
        f.write(svg_text)
    print(f"Wrote SVG ({os.path.getsize(ws_svg):,} bytes): {ws_svg}")

    for adir in ARTIFACT_DIRS:
        os.makedirs(adir, exist_ok=True)
        a_svg = os.path.join(adir, f"{base_name}.svg")
        a_png = os.path.join(adir, f"{base_name}.png")
        with open(a_svg, "w", encoding="utf-8") as f:
            f.write(svg_text)
        cairosvg.svg2png(bytestring=svg_text.encode("utf-8"), write_to=a_png, scale=2.0)
        print(f"  -> {a_svg} ({os.path.getsize(a_svg):,} B) + 2x PNG ({os.path.getsize(a_png):,} B)")


def main():
    base_svg = build_base_installed_svg()
    save_outputs(base_svg, "armoryclicker_v313_base_installed")

    lid_svg = build_d2_lid_installed_svg()
    save_outputs(lid_svg, "armoryclicker_v313_d2_lid_installed")


if __name__ == "__main__":
    main()
