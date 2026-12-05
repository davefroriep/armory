#!/usr/bin/env python3
"""Generate a KiCad Eeschema-grade full electrical schematic for ArmoryClicker v3.13 / v3.13F (D2 Dual-Mic).

Outputs:
  1. hardware/armory_strap_button/armoryclicker_v313_d2_schematic.svg
  2. hardware/armory_strap_button/armoryclicker_v313_d2_schematic.kicad_sch
  3. Optional artifact PNG + interactive pan/zoom HTML viewer when --artifact-dir is passed.
"""

from __future__ import annotations

import argparse
import html
import math
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
HW_DIR = WORKSPACE_ROOT / "hardware" / "armory_strap_button"
DEFAULT_SVG = HW_DIR / "armoryclicker_v313_d2_schematic.svg"
DEFAULT_KICAD = HW_DIR / "armoryclicker_v313_d2_schematic.kicad_sch"

# Deterministic UUIDs so re-running the script produces clean, reproducible diffs.
_NS = uuid.UUID("7f38c2a1-9e14-4d2b-8a6c-313d20000001")


def det_uuid(key: str) -> str:
    return str(uuid.uuid5(_NS, key))


# ---------------------------------------------------------------------------
# Color Palette (Authentic KiCad 8 Default Schematic Theme + Harness Accents)
# ---------------------------------------------------------------------------
C_BG = "#FFFFFF"
C_GRID = "#CBD5E1"
C_BORDER = "#475569"
C_COMP_STROKE = "#840000"
C_COMP_FILL = "#FFFFC2"
C_PIN_NUM = "#840000"
C_PIN_NAME = "#006464"
C_REF = "#006464"
C_VAL = "#006464"
C_WIRE = "#008400"
C_NOTE = "#000084"
C_LABEL = "#0F172A"
C_NC = "#000084"
C_WARN_BG = "#FEF2F2"
C_WARN_STROKE = "#DC2626"
C_WARN_TEXT = "#991B1B"
C_INFO_BG = "#F8FAFC"
C_INFO_STROKE = "#CBD5E1"


def esc(text: str) -> str:
    return html.escape(text, quote=True)


# ---------------------------------------------------------------------------
# SVG Drawing Helpers
# ---------------------------------------------------------------------------
class SvgBuilder:
    def __init__(self, width: int = 2200, height: int = 1555) -> None:
        self.w = width
        self.h = height
        self.parts: list[str] = []

    def add(self, s: str) -> None:
        self.parts.append(s)

    def rect(
        self,
        x: float,
        y: float,
        w: float,
        h: float,
        *,
        fill: str = "none",
        stroke: str = "none",
        sw: float = 1.5,
        rx: float = 0.0,
        dash: str | None = None,
    ) -> None:
        d = f' stroke-dasharray="{dash}"' if dash else ""
        r = f' rx="{rx:.1f}"' if rx > 0 else ""
        self.add(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}"{r} '
            f'fill="{fill}" stroke="{stroke}" stroke-width="{sw:.2f}"{d} />'
        )

    def line(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        *,
        stroke: str = C_WIRE,
        sw: float = 2.4,
        dash: str | None = None,
        cap: str = "round",
    ) -> None:
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(
            f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'stroke="{stroke}" stroke-width="{sw:.2f}" stroke-linecap="{cap}"{d} />'
        )

    def polyline(
        self,
        pts: list[tuple[float, float]],
        *,
        stroke: str = C_WIRE,
        sw: float = 2.4,
        fill: str = "none",
        dash: str | None = None,
    ) -> None:
        pstr = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(
            f'<polyline points="{pstr}" fill="{fill}" stroke="{stroke}" '
            f'stroke-width="{sw:.2f}" stroke-linecap="round" stroke-linejoin="round"{d} />'
        )

    def circle(
        self,
        cx: float,
        cy: float,
        r: float,
        *,
        fill: str = C_WIRE,
        stroke: str = "none",
        sw: float = 1.5,
    ) -> None:
        self.add(
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="{sw:.2f}" />'
        )

    def text(
        self,
        x: float,
        y: float,
        txt: str,
        *,
        size: float = 13.0,
        weight: str = "600",
        fill: str = C_LABEL,
        anchor: str = "start",
        family: str = "Consolas, 'Cascadia Mono', monospace",
        italic: bool = False,
    ) -> None:
        st = ' font-style="italic"' if italic else ""
        self.add(
            f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" '
            f'font-family="{family}" font-size="{size:.1f}" font-weight="{weight}" '
            f'fill="{fill}"{st}>{esc(txt)}</text>'
        )

    def junction(self, x: float, y: float, color: str = C_WIRE) -> None:
        self.circle(x, y, 4.8, fill=color, stroke="#FFFFFF", sw=1.1)

    def no_connect(self, x: float, y: float) -> None:
        s = 6.0
        self.line(x - s, y - s, x + s, y + s, stroke=C_NC, sw=2.0)
        self.line(x - s, y + s, x + s, y - s, stroke=C_NC, sw=2.0)

    def gnd_symbol(self, x: float, y: float, label: str = "GND") -> None:
        self.line(x, y, x, y + 14, stroke=C_WIRE, sw=2.4)
        self.polyline(
            [(x - 13, y + 14), (x + 13, y + 14), (x, y + 29), (x - 13, y + 14)],
            stroke=C_WIRE,
            sw=2.2,
            fill="none",
        )
        self.text(x, y + 43, label, size=11.5, weight="700", fill=C_WIRE, anchor="middle")

    def net_flag(
        self,
        x: float,
        y: float,
        name: str,
        jacket_color: str | None = None,
        *,
        anchor: str = "middle",
    ) -> None:
        pad_x = 8.0
        est_w = max(56.0, len(name) * 7.6 + pad_x * 2)
        h = 19.0
        if anchor == "middle":
            rx = x - est_w / 2.0
        elif anchor == "end":
            rx = x - est_w
        else:
            rx = x
        ry = y - h / 2.0
        bg = jacket_color if jacket_color else "#1E293B"
        self.rect(rx, ry, est_w, h, fill=bg, stroke="#FFFFFF", sw=1.4, rx=9.5)
        self.text(
            rx + est_w / 2.0,
            y + 4.0,
            name,
            size=10.8,
            weight="700",
            fill="#FFFFFF",
            anchor="middle",
        )

    def wire_spec_pill(
        self,
        x: float,
        y: float,
        label: str,
        jacket_color: str,
    ) -> None:
        est_w = max(90.0, len(label) * 7.1 + 18.0)
        h = 20.0
        self.rect(x - est_w / 2.0, y - h / 2.0, est_w, h, fill=jacket_color, stroke="#FFFFFF", sw=1.5, rx=10.0)
        self.text(x, y + 4.0, label, size=10.6, weight="700", fill="#FFFFFF", anchor="middle")

    def pin_left(
        self,
        bx: float,
        py: float,
        pin_num: str,
        pin_name: str,
        *,
        stub: float = 42.0,
        wire_color: str = C_WIRE,
        active_note: str | None = None,
    ) -> tuple[float, float]:
        tip_x = bx - stub
        self.line(tip_x, py, bx, py, stroke=C_COMP_STROKE, sw=2.3)
        self.text(bx - 8.0, py - 5.0, pin_num, size=11.0, weight="700", fill=C_PIN_NUM, anchor="end")
        self.text(bx + 10.0, py + 4.2, pin_name, size=12.5, weight="700", fill=C_PIN_NAME, anchor="start")
        if active_note:
            self.text(tip_x - 8.0, py - 6.0, active_note, size=10.0, weight="600", fill=C_NOTE, anchor="end")
        return (tip_x, py)

    def pin_right(
        self,
        bx_right: float,
        py: float,
        pin_num: str,
        pin_name: str,
        *,
        stub: float = 42.0,
    ) -> tuple[float, float]:
        tip_x = bx_right + stub
        self.line(bx_right, py, tip_x, py, stroke=C_COMP_STROKE, sw=2.3)
        self.text(bx_right + 8.0, py - 5.0, pin_num, size=11.0, weight="700", fill=C_PIN_NUM, anchor="start")
        self.text(bx_right - 10.0, py + 4.2, pin_name, size=12.5, weight="700", fill=C_PIN_NAME, anchor="end")
        return (tip_x, py)

    def pin_top(
        self,
        px: float,
        by: float,
        pin_num: str,
        pin_name: str,
        *,
        stub: float = 36.0,
    ) -> tuple[float, float]:
        tip_y = by - stub
        self.line(px, tip_y, px, by, stroke=C_COMP_STROKE, sw=2.3)
        self.text(px + 6.0, by - 10.0, pin_num, size=10.8, weight="700", fill=C_PIN_NUM, anchor="start")
        self.text(px, by + 17.0, pin_name, size=12.0, weight="700", fill=C_PIN_NAME, anchor="middle")
        return (px, tip_y)

    def resistor_vertical(
        self,
        cx: float,
        y_top: float,
        y_bot: float,
        ref: str,
        val: str,
        subnote: str = "",
    ) -> None:
        mid = (y_top + y_bot) / 2.0
        body_h = 56.0
        z_top = mid - body_h / 2.0
        z_bot = mid + body_h / 2.0
        self.line(cx, y_top, cx, z_top, stroke=C_COMP_STROKE, sw=2.2)
        self.line(cx, z_bot, cx, y_bot, stroke=C_COMP_STROKE, sw=2.2)
        # IEEE zigzag
        steps = 6
        step_h = body_h / steps
        pts = [(cx, z_top)]
        for i in range(steps):
            yy = z_top + (i + 0.5) * step_h
            xx = cx + (10.0 if i % 2 == 0 else -10.0)
            pts.append((xx, yy))
        pts.append((cx, z_bot))
        self.polyline(pts, stroke=C_COMP_STROKE, sw=2.3)
        self.text(cx + 16.0, mid - 9.0, ref, size=13.0, weight="800", fill=C_REF, anchor="start")
        self.text(cx + 16.0, mid + 7.0, val, size=12.0, weight="700", fill=C_VAL, anchor="start")
        if subnote:
            self.text(cx + 16.0, mid + 22.0, subnote, size=10.5, weight="600", fill="#475569", anchor="start")

    def render(self) -> str:
        header = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w} {self.h}" '
            f'width="{self.w}" height="{self.h}" style="background:{C_BG}">\n'
        )
        return header + "\n".join(self.parts) + "\n</svg>\n"


def build_svg() -> str:
    svg = SvgBuilder(2200, 1555)
    svg.rect(0, 0, 2200, 1555, fill=C_BG)

    # 1. KiCad A3 Sheet Outer/Inner Frame & Zone Markers (1..6 across, A..D down)
    svg.rect(18, 18, 2164, 1519, fill="none", stroke=C_BORDER, sw=2.0)
    svg.rect(42, 42, 2116, 1471, fill="none", stroke=C_BORDER, sw=1.4)

    cols = 6
    col_w = 2116.0 / cols
    for i in range(cols):
        cx = 42.0 + (i + 0.5) * col_w
        svg.text(cx, 35.0, str(i + 1), size=12.0, weight="700", fill=C_BORDER, anchor="middle")
        svg.text(cx, 1529.0, str(i + 1), size=12.0, weight="700", fill=C_BORDER, anchor="middle")
        if i > 0:
            lx = 42.0 + i * col_w
            svg.line(lx, 18, lx, 42, stroke=C_BORDER, sw=1.2)
            svg.line(lx, 1513, lx, 1537, stroke=C_BORDER, sw=1.2)

    rows = ["A", "B", "C", "D"]
    row_h = 1471.0 / len(rows)
    for i, rlab in enumerate(rows):
        ry = 42.0 + (i + 0.5) * row_h + 4.0
        svg.text(30.0, ry, rlab, size=12.0, weight="700", fill=C_BORDER, anchor="middle")
        svg.text(2170.0, ry, rlab, size=12.0, weight="700", fill=C_BORDER, anchor="middle")
        if i > 0:
            ly = 42.0 + i * row_h
            svg.line(18, ly, 42, ly, stroke=C_BORDER, sw=1.2)
            svg.line(2158, ly, 2182, ly, stroke=C_BORDER, sw=1.2)

    # Subtle KiCad dot grid inside schematic canvas
    svg.add('<g opacity="0.45">')
    for gx in range(80, 2140, 40):
        for gy in range(80, 1050, 40):
            svg.add(f'<circle cx="{gx}" cy="{gy}" r="1.0" fill="{C_GRID}" />')
    svg.add("</g>")

    # Sheet Header Banner (top left inside border)
    svg.text(
        64,
        74,
        "ARMORYCLICKER v3.13 / v3.13F (D2 DOWN & OUT DUAL-MIC) — FULL ELECTRICAL SCHEMATIC",
        size=18.5,
        weight="800",
        fill="#0F172A",
        family="Segoe UI, Arial, sans-serif",
    )
    svg.text(
        64,
        96,
        "Verified against pins_config.h & main.cpp (FW Rev v3.4.5)  •  Seeed XIAO ESP32-C6 + Dual INMP441 Stereo I2S + LP502030 LiPo + SW1 Wake",
        size=12.5,
        weight="600",
        fill="#475569",
        family="Segoe UI, Arial, sans-serif",
    )

    # Cavity Partition: BASE CAVITY vs CLAMSHELL SPINE vs LID CAVITY
    svg.rect(56, 110, 1188, 942, fill="#FAFBFD", stroke="#E2E8F0", sw=1.2, rx=8.0)
    svg.text(72, 132, "BASE CAVITY  (XIAO ESP32-C6 • LP502030 LiPo • 2×220kΩ Divider • SW1 Tactile)", size=12.0, weight="800", fill="#334155", family="Segoe UI, Arial, sans-serif")

    svg.rect(1332, 110, 810, 942, fill="#FAFBFD", stroke="#E2E8F0", sw=1.2, rx=8.0)
    svg.text(1348, 132, "LID CAVITY — D2 DOWN & OUT (40.0 mm Baseline • 360° Cups • Z = 6.75 mm Rim Dress)", size=12.0, weight="800", fill="#334155", family="Segoe UI, Arial, sans-serif")

    # Clamshell Spine Dashed Separator
    svg.rect(1252, 742, 72, 232, fill="#EFF6FF", stroke="#0284C7", sw=1.8, rx=8.0, dash="6 4")
    svg.text(1288, 728, "SPINE", size=11.0, weight="800", fill="#0369A1", anchor="middle", family="Segoe UI, Arial, sans-serif")
    svg.text(1288, 992, "-Y: 37–42 mm", size=10.0, weight="700", fill="#0369A1", anchor="middle")
    svg.text(1288, 1007, "+Y: 46–52 mm", size=10.0, weight="700", fill="#0369A1", anchor="middle")
    svg.line(1288, 110, 1288, 712, stroke="#94A3B8", sw=1.4, dash="7 6")
    svg.line(1288, 1016, 1288, 1052, stroke="#94A3B8", sw=1.4, dash="7 6")

    # -----------------------------------------------------------------------
    # COMPONENT 1: U1 — Seeed Studio XIAO ESP32-C6 (Center of Base Cavity)
    # -----------------------------------------------------------------------
    u1_x, u1_y, u1_w, u1_h = 742.0, 304.0, 286.0, 412.0
    u1_rx = u1_x + u1_w
    u1_by = u1_y + u1_h
    svg.rect(u1_x, u1_y, u1_w, u1_h, fill=C_COMP_FILL, stroke=C_COMP_STROKE, sw=2.6, rx=4.0)
    svg.text(u1_x, u1_y - 12, "U1", size=16.0, weight="800", fill=C_REF, anchor="start")
    svg.text(u1_rx, u1_y - 12, "XIAO_ESP32-C6", size=14.0, weight="700", fill=C_VAL, anchor="end")

    # Internal MCU Sub-Block Annotation inside U1
    svg.rect(u1_x + 26, u1_y + 42, u1_w - 52, 72, fill="#FEFCE8", stroke="#CA8A04", sw=1.1, rx=4.0, dash="4 3")
    svg.text(u1_x + u1_w / 2, u1_y + 60, "On-Board Subsystems:", size=10.5, weight="800", fill="#854D0E", anchor="middle", family="Segoe UI, Arial, sans-serif")
    svg.text(u1_x + u1_w / 2, u1_y + 76, "USB-C: 100 mA LiPo Chg + JTAG", size=10.0, weight="600", fill="#713F12", anchor="middle")
    svg.text(u1_x + u1_w / 2, u1_y + 91, "LED: GPIO15 (Active-LOW)", size=10.0, weight="600", fill="#713F12", anchor="middle")
    svg.text(u1_x + u1_w / 2, u1_y + 106, "RF Sw: GPIO3=L, GPIO14=L (Ceramic)", size=10.0, weight="600", fill="#713F12", anchor="middle")

    # U1 Top Underside Battery Pads (placed < 918 so BAT- wire clears "XIAO_ESP32-C6" label)
    p_bat_p = svg.pin_top(808.0, u1_y, "15", "BAT+", stub=36.0)
    p_bat_m = svg.pin_top(886.0, u1_y, "16", "BAT-", stub=36.0)

    # U1 Left Pins (1..7)
    left_y0 = 444.0
    pin_dy = 43.0
    p_d0 = svg.pin_left(u1_x, left_y0 + 0 * pin_dy, "1", "D0/A0/GPIO0")
    p_d1 = svg.pin_left(u1_x, left_y0 + 1 * pin_dy, "2", "D1/LP/GPIO1")
    p_d2 = svg.pin_left(u1_x, left_y0 + 2 * pin_dy, "3", "D2/GPIO2")
    p_d3 = svg.pin_left(u1_x, left_y0 + 3 * pin_dy, "4", "D3/GPIO21")
    p_d4 = svg.pin_left(u1_x, left_y0 + 4 * pin_dy, "5", "D4/GPIO22")
    p_d5 = svg.pin_left(u1_x, left_y0 + 5 * pin_dy, "6", "D5/GPIO23")
    p_d6 = svg.pin_left(u1_x, left_y0 + 6 * pin_dy, "7", "D6/TX/GPIO16")

    # U1 Right Pins (14..8)
    p_5v  = svg.pin_right(u1_rx, left_y0 + 0 * pin_dy, "14", "5V (VBUS)")
    p_gnd = svg.pin_right(u1_rx, left_y0 + 1 * pin_dy, "13", "GND")
    p_3v3 = svg.pin_right(u1_rx, left_y0 + 2 * pin_dy, "12", "3V3 (ALWAYS-ON)")
    p_d10 = svg.pin_right(u1_rx, left_y0 + 3 * pin_dy, "11", "D10/GPIO18")
    p_d9  = svg.pin_right(u1_rx, left_y0 + 4 * pin_dy, "10", "D9/GPIO20")
    p_d8  = svg.pin_right(u1_rx, left_y0 + 5 * pin_dy, "9",  "D8/GPIO19")
    p_d7  = svg.pin_right(u1_rx, left_y0 + 6 * pin_dy, "8",  "D7/RX/GPIO17")

    # U1 Right NC markers & compact warnings (fit cleanly left of x=1222 GND drop)
    for pt in (p_d6, p_d10, p_d9, p_d8, p_d7):
        svg.no_connect(pt[0], pt[1])
    svg.no_connect(p_5v[0], p_5v[1])
    svg.text(p_5v[0] + 12, p_5v[1] - 2, "NC (USB 5V)", size=10.0, weight="700", fill=C_WARN_TEXT)
    svg.text(p_5v[0] + 12, p_5v[1] + 11, "NEVER TO MICS", size=9.6, weight="700", fill=C_WARN_TEXT)
    svg.no_connect(p_3v3[0], p_3v3[1])
    svg.text(p_3v3[0] + 12, p_3v3[1] - 2, "NC (Use D5!)", size=10.0, weight="700", fill="#B45309")
    svg.text(p_3v3[0] + 12, p_3v3[1] + 11, "3V3 leaks 1.6mA", size=9.6, weight="700", fill="#B45309")

    # -----------------------------------------------------------------------
    # COMPONENT 2: BT1 — LP502030 3.7V 250mAh LiPo w/ PCM (Top-Left)
    # -----------------------------------------------------------------------
    bt_x, bt_y, bt_w, bt_h = 88.0, 214.0, 146.0, 178.0
    bx_mid = bt_x + bt_w / 2
    svg.rect(bt_x, bt_y, bt_w, bt_h, fill=C_COMP_FILL, stroke=C_COMP_STROKE, sw=2.0, rx=6.0, dash="6 3")
    svg.text(bx_mid - 14, bt_y - 10, "BT1", size=15.0, weight="800", fill=C_REF, anchor="end")
    svg.text(bx_mid + 14, bt_y - 10, "LP502030 250mAh", size=12.5, weight="700", fill=C_VAL, anchor="start")
    svg.text(bx_mid, bt_y + 20, "3.7V LiPo + PCM", size=11.0, weight="700", fill="#713F12", anchor="middle")
    svg.text(bx_mid, bt_y + 36, "(4.20V CV / 3.0V UV)", size=9.8, weight="600", fill="#713F12", anchor="middle")

    # IEEE Battery Cell Symbol inside BT1
    svg.line(bx_mid, bt_y + 52, bx_mid, bt_y + 74, stroke=C_COMP_STROKE, sw=2.2)
    svg.line(bx_mid - 26, bt_y + 74, bx_mid + 26, bt_y + 74, stroke=C_COMP_STROKE, sw=2.8)  # + long plate
    svg.line(bx_mid - 13, bt_y + 88, bx_mid + 13, bt_y + 88, stroke=C_COMP_STROKE, sw=4.2)  # - short thick
    svg.line(bx_mid - 26, bt_y + 102, bx_mid + 26, bt_y + 102, stroke=C_COMP_STROKE, sw=2.8)
    svg.line(bx_mid - 13, bt_y + 116, bx_mid + 13, bt_y + 116, stroke=C_COMP_STROKE, sw=4.2)
    svg.line(bx_mid, bt_y + 116, bx_mid, bt_y + 144, stroke=C_COMP_STROKE, sw=2.2)
    svg.text(bx_mid + 30, bt_y + 74, "+", size=15.0, weight="800", fill=C_PIN_NUM)
    svg.text(bx_mid + 30, bt_y + 120, "-", size=15.0, weight="800", fill=C_PIN_NUM)

    # BT1 Top (+) and Bottom (-) leads
    svg.line(bx_mid, bt_y + 52, bx_mid, bt_y, stroke=C_COMP_STROKE, sw=2.2)
    svg.line(bx_mid, bt_y + 144, bx_mid, bt_y + bt_h, stroke=C_COMP_STROKE, sw=2.2)

    # BT1- to GND
    svg.gnd_symbol(bx_mid, bt_y + bt_h + 18, "GND (BAT-)")
    svg.line(bx_mid, bt_y + bt_h, bx_mid, bt_y + bt_h + 18, stroke=C_WIRE, sw=2.4)
    svg.text(bx_mid - 10, bt_y + bt_h + 15, "33mm Blk", size=10.0, weight="700", fill="#334155", anchor="end")

    # -----------------------------------------------------------------------
    # COMPONENT 3: R1 & R2 — 220 kΩ Voltage Divider (Optional)
    # -----------------------------------------------------------------------
    div_x = 304.0
    div_mid_y = p_d0[1]  # 444.0
    r1_top_y = 280.0
    r2_bot_y = 602.0
    svg.resistor_vertical(div_x, r1_top_y, div_mid_y, "R1", "220 kΩ 1%", "(Optional)")
    svg.resistor_vertical(div_x, div_mid_y, r2_bot_y, "R2", "220 kΩ 1%", "I≈8.4µA")
    svg.line(div_x, r2_bot_y, div_x, r2_bot_y + 18, stroke=C_WIRE, sw=2.4)
    svg.gnd_symbol(div_x, r2_bot_y + 18, "GND")

    # VBAT rail from BT1+ up to y=174, right to div_x (junction -> R1), right to U1.BAT+ (830, 268)
    vbat_y = 174.0
    svg.polyline([(bx_mid, bt_y), (bx_mid, vbat_y), (p_bat_p[0], vbat_y), (p_bat_p[0], p_bat_p[1])], stroke="#DC2626", sw=2.6)
    svg.line(div_x, vbat_y, div_x, r1_top_y, stroke="#DC2626", sw=2.4)
    svg.junction(div_x, vbat_y, "#DC2626")
    svg.wire_spec_pill(540.0, vbat_y, "VBAT (30AWG Red • 33mm)", "#DC2626")

    # U1.BAT- -> clean right & up to GND triangle clear of U1 header
    svg.line(p_bat_m[0], p_bat_m[1], p_bat_m[0], 216.0, stroke=C_WIRE, sw=2.4)
    svg.line(p_bat_m[0], 216.0, 1085.0, 216.0, stroke=C_WIRE, sw=2.4)
    svg.text(898.0, 206.0, "BAT- (33mm Blk)", size=10.2, weight="700", fill="#334155", anchor="start")
    svg.gnd_symbol(1085.0, 216.0, "GND")

    # BATT_ADC horizontal wire from divider midpoint (div_x, 444) -> U1.D0 (700, 444)
    svg.line(div_x, div_mid_y, p_d0[0], p_d0[1], stroke="#0284C7", sw=2.5)
    svg.junction(div_x, div_mid_y, "#0284C7")
    svg.wire_spec_pill(516.0, div_mid_y, "BATT_ADC (0.5×VBAT • Cal 1.026)", "#0284C7")

    # -----------------------------------------------------------------------
    # COMPONENT 4: SW1 — 4-Pin Tactile Switch (6.05 x 6.05 x 5.11 mm)
    # -----------------------------------------------------------------------
    sw_x, sw_y, sw_w, sw_h = 414.0, 482.0, 126.0, 130.0
    svg.rect(sw_x, sw_y, sw_w, sw_h, fill=C_COMP_FILL, stroke=C_COMP_STROKE, sw=2.0, rx=5.0)
    svg.text(sw_x, sw_y - 10, "SW1", size=14.5, weight="800", fill=C_REF)
    svg.text(sw_x + sw_w, sw_y - 10, "6×6mm Tact", size=11.0, weight="700", fill=C_VAL, anchor="end")

    # Internal 4-pin bridge schematic inside SW1: pins 1,2 top rail shorted; pins 3,4 bottom rail shorted; NO push contact between
    s_x1, s_x2 = sw_x + 26, sw_x + sw_w - 26
    s_y_top = sw_y + 34
    s_y_bot = sw_y + sw_h - 34
    svg.line(s_x1, s_y_top, s_x2, s_y_top, stroke=C_COMP_STROKE, sw=2.2)
    svg.line(s_x1, s_y_bot, s_x2, s_y_bot, stroke=C_COMP_STROKE, sw=2.2)
    svg.circle(s_x1, s_y_top, 3.5, fill=C_COMP_STROKE)
    svg.circle(s_x2, s_y_top, 3.5, fill=C_COMP_STROKE)
    svg.circle(s_x1, s_y_bot, 3.5, fill=C_COMP_STROKE)
    svg.circle(s_x2, s_y_bot, 3.5, fill=C_COMP_STROKE)
    svg.text(s_x1 - 11, s_y_top + 4, "1", size=10.5, weight="700", fill=C_PIN_NUM, anchor="end")
    svg.text(s_x2 + 11, s_y_top + 4, "2", size=10.5, weight="700", fill=C_PIN_NUM, anchor="start")
    svg.text(s_x1 - 11, s_y_bot + 4, "3", size=10.5, weight="700", fill=C_PIN_NUM, anchor="end")
    svg.text(s_x2 + 11, s_y_bot + 4, "4", size=10.5, weight="700", fill=C_PIN_NUM, anchor="start")

    # Pushbutton plunger in center of SW1
    smid = sw_x + sw_w / 2
    svg.line(smid, s_y_top, smid, s_y_top + 13, stroke=C_COMP_STROKE, sw=2.0)
    svg.line(smid, s_y_bot, smid, s_y_bot - 13, stroke=C_COMP_STROKE, sw=2.0)
    svg.line(smid - 17, s_y_top + 23, smid + 17, s_y_top + 23, stroke=C_COMP_STROKE, sw=2.4)
    svg.line(smid, s_y_top + 23, smid, s_y_top + 36, stroke=C_COMP_STROKE, sw=2.0)
    svg.line(smid - 8, s_y_top + 36, smid + 8, s_y_top + 36, stroke=C_COMP_STROKE, sw=2.0)

    # SW1 pin 2 -> U1.D1 (700, 487)
    svg.polyline([(s_x2, s_y_top), (sw_x + sw_w, s_y_top), (sw_x + sw_w + 16, s_y_top), (sw_x + sw_w + 16, p_d1[1]), (p_d1[0], p_d1[1])], stroke="#2563EB", sw=2.5)
    svg.wire_spec_pill(626.0, p_d1[1], "BTN1_N (Blue • 40mm)", "#2563EB")

    # SW1 pin 3/4 -> GND
    svg.line(smid, s_y_bot, smid, sw_y + sw_h + 22, stroke=C_WIRE, sw=2.4)
    svg.text(smid - 10, sw_y + sw_h + 17, "GND_SW (38mm)", size=10.0, weight="700", fill="#334155", anchor="end")
    svg.gnd_symbol(smid, sw_y + sw_h + 22, "GND")

    # Gesture & Wake Callout Box under BT1 (left side)
    svg.rect(76, 690, 444, 152, fill=C_INFO_BG, stroke=C_INFO_STROKE, sw=1.4, rx=8.0)
    svg.text(92, 714, "SW1 GESTURE & DEEP-SLEEP WAKE ENGINE", size=12.0, weight="800", fill="#0F172A", family="Segoe UI, Arial, sans-serif")
    notes_sw = [
        "• D1/GPIO1: INPUT_PULLUP + LP-GPIO EXT1 wake (LOW)",
        "• 1× Tap: Check Set   |   2× Tap: Record Clip",
        "• 3× Tap: Undo Set    |   Hold ≥300 ms: Voice PTT",
        "• Pre-warm: I2S starts @180 ms hold (0 ms dead-time)",
        "• Rescue: Hold SW1 ≥1.5 s on Reset -> Wi-Fi OTA",
        "• A0 Divider: Auto-detected via 250 µs pulldown probe",
    ]
    for idx, ln in enumerate(notes_sw):
        svg.text(92, 736 + idx * 19, ln, size=10.8, weight="600", fill="#334155", family="Segoe UI, Arial, sans-serif")

    # -----------------------------------------------------------------------
    # 5-WIRE I2S + SWITCHED POWER HARNESS (U1 -> SPINE -> LID VERTICAL BUS)
    # -----------------------------------------------------------------------
    # Bus Y coordinates (bottom of Base Cavity, clear of U1 and SW1):
    y_pwr = 758.0   # D5 -> MIC_VDD_SW (Red)
    y_sd  = 798.0   # D4 -> I2S_SD     (Amber)
    y_ws  = 838.0   # D3 -> I2S_WS     (Green)
    y_sck = 878.0   # D2 -> I2S_SCK    (Violet)
    y_gnd = 918.0   # GND -> MIC_GND   (Black)

    # Vertical drops from U1 left pins (x = 682, 654, 626, 598) -> NO crossings!
    x_d5_drop = 682.0
    x_d4_drop = 654.0
    x_d3_drop = 626.0
    x_d2_drop = 598.0

    # Lid vertical bus trunk X coordinates (36 px pitch):
    x_bus_gnd = 1368.0
    x_bus_sck = 1404.0
    x_bus_ws  = 1440.0
    x_bus_sd  = 1476.0
    x_bus_pwr = 1512.0

    # Draw the 4 U1-left -> Spine -> Lid Bus trunks
    svg.polyline([(p_d5[0], p_d5[1]), (x_d5_drop, p_d5[1]), (x_d5_drop, y_pwr), (x_bus_pwr, y_pwr)], stroke="#DC2626", sw=2.6)
    svg.polyline([(p_d4[0], p_d4[1]), (x_d4_drop, p_d4[1]), (x_d4_drop, y_sd),  (x_bus_sd,  y_sd)],  stroke="#D97706", sw=2.6)
    svg.polyline([(p_d3[0], p_d3[1]), (x_d3_drop, p_d3[1]), (x_d3_drop, y_ws),  (x_bus_ws,  y_ws)],  stroke="#16A34A", sw=2.6)
    svg.polyline([(p_d2[0], p_d2[1]), (x_d2_drop, p_d2[1]), (x_d2_drop, y_sck), (x_bus_sck, y_sck)], stroke="#7C3AED", sw=2.6)

    # U1.GND (right pin p_gnd) -> right to x=1216 -> down to y_gnd -> right to x_bus_gnd, plus GND symbol
    x_gnd_drop = 1216.0
    svg.polyline([(p_gnd[0], p_gnd[1]), (x_gnd_drop, p_gnd[1]), (x_gnd_drop, y_gnd), (x_bus_gnd, y_gnd)], stroke="#111827", sw=2.6)
    svg.gnd_symbol(x_gnd_drop, y_gnd, "GND")
    svg.junction(x_gnd_drop, y_gnd, "#111827")

    # Wire color/net badges along horizontal runs under U1 (around x=940) and in Spine
    svg.wire_spec_pill(930.0, y_pwr, "MIC_VDD_SW (D5/GPIO23 • 40mA • 0µA Sleep)", "#DC2626")
    svg.wire_spec_pill(930.0, y_sd,  "I2S_SD (D4/GPIO22 • Amber • 37/46mm)", "#D97706")
    svg.wire_spec_pill(930.0, y_ws,  "I2S_WS (D3/GPIO21 • Green • 38/48mm)", "#16A34A")
    svg.wire_spec_pill(930.0, y_sck, "I2S_SCK (D2/GPIO2 • Violet • 38/48mm)", "#7C3AED")
    svg.wire_spec_pill(930.0, y_gnd, "MIC_GND (GND • Black • 42/52mm)", "#111827")

    # Spine terminal dots inside SPINE dock box (x=1288)
    for yy, col in [(y_pwr, "#DC2626"), (y_sd, "#D97706"), (y_ws, "#16A34A"), (y_sck, "#7C3AED"), (y_gnd, "#111827")]:
        svg.circle(1288.0, yy, 5.2, fill=col, stroke="#FFFFFF", sw=1.5)

    # -----------------------------------------------------------------------
    # COMPONENT 5 & 6: MK1 (Left/Mouth) & MK2 (Right/Cancel D2) INMP441 Mics
    # -----------------------------------------------------------------------
    def draw_inmp441(
        mx: float,
        my: float,
        ref: str,
        subtitle: str,
        lr_mode: str,  # "GND" or "VDD"
    ) -> dict[str, tuple[float, float]]:
        mw, mh = 220.0, 212.0
        mrx = mx + mw
        svg.rect(mx, my, mw, mh, fill=C_COMP_FILL, stroke=C_COMP_STROKE, sw=2.4, rx=4.0)
        svg.text(mx, my - 10, ref, size=15.5, weight="800", fill=C_REF)
        svg.text(mrx, my - 10, "INMP441 (I2S MEMS)", size=12.0, weight="700", fill=C_VAL, anchor="end")

        # Subtitle badge inside box
        svg.text(mx + mw / 2, my + 20, subtitle, size=10.5, weight="800", fill="#713F12", anchor="middle", family="Segoe UI, Arial, sans-serif")
        svg.text(mx + mw / 2, my + 35, "0.1µF internal bypass • Port Down", size=9.5, weight="600", fill="#854D0E", anchor="middle")

        py0 = my + 60.0
        pdy = 34.0
        pins = {
            "VDD": svg.pin_left(mx, py0 + 0 * pdy, "5", "VDD", stub=34.0),
            "SD":  svg.pin_left(mx, py0 + 1 * pdy, "4", "SD",  stub=34.0),
            "WS":  svg.pin_left(mx, py0 + 2 * pdy, "2", "WS",  stub=34.0),
            "SCK": svg.pin_left(mx, py0 + 3 * pdy, "1", "SCK", stub=34.0),
            "GND": svg.pin_left(mx, py0 + 4 * pdy, "6", "GND", stub=34.0),
            "LR":  svg.pin_right(mrx, py0 + 2 * pdy, "3", "L/R", stub=34.0),
        }

        if lr_mode == "GND":
            # Wire L/R directly down to GND symbol + bold badge
            lrx, lry = pins["LR"]
            svg.line(lrx, lry, lrx + 46, lry, stroke="#111827", sw=2.6)
            svg.line(lrx + 46, lry, lrx + 46, lry + 28, stroke="#111827", sw=2.6)
            svg.gnd_symbol(lrx + 46, lry + 28, "GND")
            svg.net_flag(lrx + 150, lry, "L/R → GND (LEFT CH)", "#111827", anchor="middle")
        else:
            # Wire L/R up around MK2 top/right and tie to MIC_VDD_SW net (same net as VDD)
            lrx, lry = pins["LR"]
            svg.polyline([(lrx, lry), (lrx + 44, lry), (lrx + 44, lry - 62)], stroke="#DC2626", sw=2.6)
            svg.circle(lrx + 44, lry - 62, 4.5, fill="#DC2626", stroke="#FFFFFF", sw=1.2)
            svg.net_flag(lrx + 44, lry - 80, "MIC_VDD_SW", "#DC2626", anchor="middle")
            svg.net_flag(lrx + 156, lry, "L/R → VDD (RIGHT CH)", "#DC2626", anchor="middle")

        return pins

    mk_x = 1584.0
    mk1_y = 166.0
    mk2_y = 486.0

    mk1_pins = draw_inmp441(mk_x, mk1_y, "MK1", "Mouth Snorkel (-Y, 45°)", "GND")
    mk2_pins = draw_inmp441(mk_x, mk2_y, "MK2", "D2 Down & Out (+Y, 28.5°)", "VDD")

    # Septum Jumper Callout Band between MK1 and MK2
    svg.line(1536, 434, 2110, 434, stroke="#0284C7", sw=1.5, dash="6 4")
    svg.rect(1552, 422, 412, 24, fill="#EFF6FF", stroke="#0284C7", sw=1.3, rx=12.0)
    svg.text(1758, 438, "1.40 mm Septum: 5× 25 mm 30AWG FEP Jumpers (Z = 6.75 mm)", size=10.8, weight="700", fill="#0369A1", anchor="middle")

    # Connect Vertical Lid Bus Trunks up to MK1 pins & tap into MK2 pins
    bus_map = [
        ("VDD", x_bus_pwr, y_pwr, "#DC2626"),
        ("SD",  x_bus_sd,  y_sd,  "#D97706"),
        ("WS",  x_bus_ws,  y_ws,  "#16A34A"),
        ("SCK", x_bus_sck, y_sck, "#7C3AED"),
        ("GND", x_bus_gnd, y_gnd, "#111827"),
    ]
    for pname, bx, by, col in bus_map:
        p1 = mk1_pins[pname]
        p2 = mk2_pins[pname]
        # Vertical trunk from bottom horizontal bus up to MK1 pin height
        svg.polyline([(bx, by), (bx, p1[1]), (p1[0], p1[1])], stroke=col, sw=2.5)
        # Horizontal tap to MK2 pin with junction dot
        svg.line(bx, p2[1], p2[0], p2[1], stroke=col, sw=2.5)
        svg.junction(bx, p2[1], col)

    # D2 Acoustic & Stereo Bus Notes Box (Bottom-Right of Lid Cavity)
    svg.rect(1552, 744, 574, 290, fill=C_INFO_BG, stroke=C_INFO_STROKE, sw=1.4, rx=8.0)
    svg.text(1570, 770, "D2 DUAL-MIC STEREO I2S & ACOUSTIC NOTES", size=12.5, weight="800", fill="#0F172A", family="Segoe UI, Arial, sans-serif")
    lid_notes = [
        ("• Shared Tri-State SD Bus:", "MK1 drives SD on WS=LOW (Left); MK2 drives SD on WS=HIGH (Right)."),
        ("• Sample Format:", "16 kHz, 32-bit Philips I2S slots (24-bit [31:8] preserved), 16-bit WAV out."),
        ("• D2 Geometry:", "MK1 (-Y 45° snorkel) <-> MK2 (+Y ~28.5° outboard tunnel) = 40.0 mm baseline."),
        ("• 360° Cups & Dress:", "Ø14.40 mm friction cups (0.95 mm rim); dress 30 AWG over rim @ Z=6.75 mm."),
        ("• Switched D5 Power:", "5 ms settle on wake; deep sleep drives D5 LOW 5 ms then floats high-Z (0 µA)."),
        ("• Orientation Lock:", "Gold acoustic port faces DOWN into seal ring; solder pads face UP."),
        ("• Swap Check:", "Test GET /api/mic/stereo-level -> tap -Y snorkel; if R spikes, flip slot in FW."),
    ]
    for idx, (head, body) in enumerate(lid_notes):
        yy = 796 + idx * 34
        svg.text(1570, yy, head, size=10.8, weight="800", fill="#0F172A", family="Segoe UI, Arial, sans-serif")
        svg.text(1582, yy + 15, body, size=10.4, weight="600", fill="#334155", family="Segoe UI, Arial, sans-serif")

    # -----------------------------------------------------------------------
    # BOTTOM BAND: NETLIST TABLE + POWER BUDGET + TITLE BLOCK (y = 1074..1498)
    # -----------------------------------------------------------------------
    svg.line(42, 1068, 2158, 1068, stroke=C_BORDER, sw=2.0)

    # 1) Complete Netlist & Cut-Length Table (Left: x=60..990)
    svg.rect(60, 1082, 930, 416, fill="#FAFBFD", stroke="#CBD5E1", sw=1.5, rx=6.0)
    svg.text(78, 1108, "1. COMPLETE NETLIST & 30 AWG FEP CUT LENGTHS (+5 mm Trim)", size=13.0, weight="800", fill="#0F172A", family="Segoe UI, Arial, sans-serif")
    svg.rect(74, 1120, 902, 26, fill="#E2E8F0", rx=4.0)
    hdrs = [(84, "Net"), (204, "From (U1 / BT1)"), (402, "To (MK1 / MK2 / SW1)"), (640, "Color"), (758, "-Y / +Y Cut")]
    for hx, ht in hdrs:
        svg.text(hx, 1138, ht, size=11.2, weight="800", fill="#1E293B", family="Segoe UI, Arial, sans-serif")

    net_rows = [
        ("VBAT",       "BT1 (+ Red PCM)",   "U1 (BAT+) + R1 (Top)",       "Red",    "33 mm",         "#DC2626"),
        ("BAT-",       "BT1 (- Blk PCM)",   "U1 (BAT-) / GND",            "Black",  "33 mm",         "#111827"),
        ("BATT_ADC",   "R1/R2 Midpoint",    "U1 (D0 / GPIO0)",            "Any",    "Tucked <6mm",   "#0284C7"),
        ("BTN1_N",     "U1 (D1 / GPIO1)",   "SW1 (Pin 1–2)",              "Blue",   "40 mm",         "#2563EB"),
        ("GND_SW",     "U1 (GND)",          "SW1 (Pin 3–4)",              "Slate",  "38 mm",         "#475569"),
        ("MIC_VDD_SW", "U1 (D5 / GPIO23)",  "MK1 (VDD) + MK2 (VDD+L/R)",  "Red",    "40 / 50 mm",    "#DC2626"),
        ("MIC_GND",    "U1 (GND)",          "MK1 (GND+L/R) + MK2 (GND)",  "Black",  "42 / 52 mm",    "#111827"),
        ("I2S_SCK",    "U1 (D2 / GPIO2)",   "MK1 (SCK) + MK2 (SCK)",      "Violet", "38 / 48 mm",    "#7C3AED"),
        ("I2S_WS",     "U1 (D3 / GPIO21)",  "MK1 (WS)  + MK2 (WS)",       "Green",  "38 / 48 mm",    "#16A34A"),
        ("I2S_SD",     "U1 (D4 / GPIO22)",  "MK1 (SD)  + MK2 (SD)",       "Amber",  "37 / 46 mm",    "#D97706"),
        ("MK1↔MK2",    "MK1 (All 5 Pads)",  "MK2 (All 5 Pads)",           "Match",  "25 mm × 5",     "#0284C7"),
    ]
    for i, (nname, frm, to, col, cut, dot) in enumerate(net_rows):
        ry = 1166 + i * 29.5
        if i % 2 == 1:
            svg.rect(74, ry - 18, 902, 26, fill="#F1F5F9", rx=3.0)
        svg.circle(89, ry - 4, 4.5, fill=dot)
        svg.text(100, ry, nname, size=11.5, weight="700", fill="#0F172A")
        svg.text(204, ry, frm, size=11.0, weight="600", fill="#334155", family="Segoe UI, Arial, sans-serif")
        svg.text(402, ry, to, size=11.0, weight="600", fill="#334155", family="Segoe UI, Arial, sans-serif")
        svg.text(640, ry, col, size=11.0, weight="600", fill="#334155", family="Segoe UI, Arial, sans-serif")
        svg.text(758, ry, cut, size=11.2, weight="700", fill="#0F172A")

    # 2) Power Budget, Sleep & Physical Pin-Order Box (Center: x=1010..1535)
    svg.rect(1010, 1082, 525, 416, fill="#FAFBFD", stroke="#CBD5E1", sw=1.5, rx=6.0)
    svg.text(1028, 1108, "2. POWER BUDGET, SLEEP & BENCH CHECKLIST", size=13.0, weight="800", fill="#0F172A", family="Segoe UI, Arial, sans-serif")

    pwr_lines = [
        ("Active Idle (WIFI_PS_MIN_MODEM):", "~22 mA avg (~11 hrs on 250 mAh LiPo)"),
        ("Voice Boost (WIFI_PS_NONE):", "~2–5 s burst (~0.05 mAh / cmd), auto-restores"),
        ("Deep Sleep w/ D5 Power Gate:", "~24 µA total (<0.3%/day) — VDDSDIO stays AUTO"),
        ("Why NOT 3V3 Pin:", "Always-on 3V3 leaks 0.80 mA/mic (~1.6 mA = ~15%/day)"),
        ("ESP-NOW PTT / Hot Modes:", "Ch 11 peer-to-peer (4:1 IMA-ADPCM); 5s PTT sleep"),
    ]
    for i, (k, v) in enumerate(pwr_lines):
        yy = 1136 + i * 38
        svg.text(1028, yy, k, size=11.0, weight="800", fill="#0F172A", family="Segoe UI, Arial, sans-serif")
        svg.text(1040, yy + 16, v, size=10.6, weight="600", fill="#334155", family="Segoe UI, Arial, sans-serif")

    # Physical Pin-Order Quick Key inside Center Box
    svg.rect(1028, 1326, 490, 154, fill="#0F172A", rx=6.0)
    svg.text(1044, 1350, "PHYSICAL SOLDER-SIDE PIN ORDER (BELLY-DOWN C6 / BACK-UP MICS)", size=10.8, weight="800", fill="#38BDF8", family="Segoe UI, Arial, sans-serif")
    svg.text(1044, 1374, "XIAO C6 (Antenna UP, USB-C DOWN):", size=10.8, weight="700", fill="#F8FAFC")
    svg.text(1056, 1392, "Left  Top->Bot: D6  D5  D4  D3  D2  D1  D0", size=10.6, weight="600", fill="#93C5FD")
    svg.text(1056, 1409, "Right Top->Bot: D7  D8  D9  D10 3V3 GND 5V", size=10.6, weight="600", fill="#93C5FD")
    svg.text(1044, 1434, "INMP441 (Port DOWN, Pads UP):", size=10.8, weight="700", fill="#F8FAFC")
    svg.text(1056, 1452, "Left: GND / VDD / SD    |    Right: L/R / WS / SCK", size=10.6, weight="600", fill="#FDE68A")
    svg.text(1044, 1471, "Test: http://192.168.1.34/api/mic/stereo-level", size=10.5, weight="700", fill="#86EFAC")

    # 3) KiCad ANSI/ISO Title Block (Bottom-Right: x=1555..2140)
    tb_x, tb_y, tb_w, tb_h = 1555.0, 1082.0, 585.0, 416.0
    svg.rect(tb_x, tb_y, tb_w, tb_h, fill="#FFFFFF", stroke=C_BORDER, sw=2.0)
    svg.line(tb_x, tb_y + 62, tb_x + tb_w, tb_y + 62, stroke=C_BORDER, sw=1.4)
    svg.line(tb_x, tb_y + 132, tb_x + tb_w, tb_y + 132, stroke=C_BORDER, sw=1.4)
    svg.line(tb_x, tb_y + 206, tb_x + tb_w, tb_y + 206, stroke=C_BORDER, sw=1.4)
    svg.line(tb_x, tb_y + 280, tb_x + tb_w, tb_y + 280, stroke=C_BORDER, sw=1.4)
    svg.line(tb_x, tb_y + 348, tb_x + tb_w, tb_y + 348, stroke=C_BORDER, sw=1.4)
    svg.line(tb_x + 292, tb_y + 206, tb_x + 292, tb_y + 348, stroke=C_BORDER, sw=1.4)
    svg.line(tb_x + 410, tb_y + 348, tb_x + 410, tb_y + tb_h, stroke=C_BORDER, sw=1.4)

    svg.text(tb_x + 14, tb_y + 22, "PROJECT / SYSTEM", size=10.0, weight="700", fill="#64748B", family="Segoe UI, Arial, sans-serif")
    svg.text(tb_x + 14, tb_y + 48, "Armory Fit — ArmoryClicker Chest-Strap Pod", size=16.5, weight="800", fill="#0F172A", family="Segoe UI, Arial, sans-serif")

    svg.text(tb_x + 14, tb_y + 84, "TITLE", size=10.0, weight="700", fill="#64748B", family="Segoe UI, Arial, sans-serif")
    svg.text(tb_x + 14, tb_y + 112, "D2 Down & Out Dual-Mic Full Electrical Schematic", size=15.5, weight="800", fill="#0F172A", family="Segoe UI, Arial, sans-serif")

    svg.text(tb_x + 14, tb_y + 154, "MECHANICAL / CAD VARIANTS", size=10.0, weight="700", fill="#64748B", family="Segoe UI, Arial, sans-serif")
    svg.text(tb_x + 14, tb_y + 182, "v3.13 (-Y USB Spine) & v3.13F (+Y SW1-Window Spine) • D2 Lid", size=13.0, weight="700", fill="#1E293B", family="Segoe UI, Arial, sans-serif")

    svg.text(tb_x + 14, tb_y + 228, "FIRMWARE", size=10.0, weight="700", fill="#64748B", family="Segoe UI, Arial, sans-serif")
    svg.text(tb_x + 14, tb_y + 258, "Rev v3.4.5 (Wi-Fi + ESP-NOW)", size=13.5, weight="800", fill="#0F172A")
    svg.text(tb_x + 306, tb_y + 228, "HARDWARE REV", size=10.0, weight="700", fill="#64748B", family="Segoe UI, Arial, sans-serif")
    svg.text(tb_x + 306, tb_y + 258, "HW v3.13-D2", size=13.5, weight="800", fill="#0F172A")

    svg.text(tb_x + 14, tb_y + 302, "AUTHOR / OWNER", size=10.0, weight="700", fill="#64748B", family="Segoe UI, Arial, sans-serif")
    svg.text(tb_x + 14, tb_y + 330, "Dave Froriep (Armory Gym)", size=13.0, weight="700", fill="#1E293B", family="Segoe UI, Arial, sans-serif")
    svg.text(tb_x + 306, tb_y + 302, "SOURCE PINOUT", size=10.0, weight="700", fill="#64748B", family="Segoe UI, Arial, sans-serif")
    svg.text(tb_x + 306, tb_y + 330, "PlatformIO/include/pins_config.h", size=11.5, weight="700", fill="#1E293B")

    svg.text(tb_x + 14, tb_y + 370, "DATE", size=10.0, weight="700", fill="#64748B", family="Segoe UI, Arial, sans-serif")
    svg.text(tb_x + 14, tb_y + 398, "2026-12-05", size=14.0, weight="800", fill="#0F172A")
    svg.text(tb_x + 424, tb_y + 370, "SHEET", size=10.0, weight="700", fill="#64748B", family="Segoe UI, Arial, sans-serif")
    svg.text(tb_x + 424, tb_y + 398, "A3  |  1 / 1", size=14.0, weight="800", fill="#0F172A")

    return svg.render()


# ---------------------------------------------------------------------------
# Native KiCad 8 (.kicad_sch) S-Expression Generator (A3: 420 x 297 mm)
# ---------------------------------------------------------------------------
def build_kicad_sch() -> str:
    """Emit a valid KiCad 8 .kicad_sch file with embedded lib_symbols, wires, junctions, labels, and NCs."""

    def uid(k: str) -> str:
        return det_uuid("kicad:" + k)

    def sym_pin(num: str, name: str, x: float, y: float, angle: int, length: float = 5.08, ptype: str = "bidirectional") -> str:
        return (
            f'        (pin {ptype} line (at {x:.2f} {y:.2f} {angle}) (length {length:.2f})\n'
            f'          (name "{name}" (effects (font (size 1.27 1.27))))\n'
            f'          (number "{num}" (effects (font (size 1.27 1.27))))\n'
            f'        )'
        )

    # U1 (XIAO ESP32-C6) symbol centered at (0,0), body x=-15.24..+15.24, y=-20.32..+20.32
    u1_pins_def = "\n".join([
        sym_pin("1",  "D0/A0/GPIO0",     -20.32, -12.70, 0),
        sym_pin("2",  "D1/LP/GPIO1",     -20.32,  -7.62, 0),
        sym_pin("3",  "D2/GPIO2",        -20.32,  -2.54, 0),
        sym_pin("4",  "D3/GPIO21",       -20.32,   2.54, 0),
        sym_pin("5",  "D4/GPIO22",       -20.32,   7.62, 0),
        sym_pin("6",  "D5/GPIO23",       -20.32,  12.70, 0),
        sym_pin("7",  "D6/TX/GPIO16",    -20.32,  17.78, 0),
        sym_pin("14", "5V",               20.32, -12.70, 180, ptype="power_in"),
        sym_pin("13", "GND",              20.32,  -7.62, 180, ptype="power_in"),
        sym_pin("12", "3V3",              20.32,  -2.54, 180, ptype="power_out"),
        sym_pin("11", "D10/GPIO18",       20.32,   2.54, 180),
        sym_pin("10", "D9/GPIO20",        20.32,   7.62, 180),
        sym_pin("9",  "D8/GPIO19",        20.32,  12.70, 180),
        sym_pin("8",  "D7/RX/GPIO17",     20.32,  17.78, 180),
        sym_pin("15", "BAT+",             -5.08, -25.40, 270, ptype="power_in"),
        sym_pin("16", "BAT-",              5.08, -25.40, 270, ptype="power_in"),
    ])

    inmp_pins_def = "\n".join([
        sym_pin("5", "VDD", -12.70, -10.16, 0, ptype="power_in"),
        sym_pin("4", "SD",  -12.70,  -5.08, 0, ptype="output"),
        sym_pin("2", "WS",  -12.70,   0.00, 0, ptype="input"),
        sym_pin("1", "SCK", -12.70,   5.08, 0, ptype="input"),
        sym_pin("6", "GND", -12.70,  10.16, 0, ptype="power_in"),
        sym_pin("3", "L/R",  12.70,   0.00, 180, ptype="input"),
    ])

    sw_pins_def = "\n".join([
        sym_pin("1", "1", -7.62, -2.54, 0, length=2.54, ptype="passive"),
        sym_pin("2", "2",  7.62, -2.54, 180, length=2.54, ptype="passive"),
        sym_pin("3", "3", -7.62,  2.54, 0, length=2.54, ptype="passive"),
        sym_pin("4", "4",  7.62,  2.54, 180, length=2.54, ptype="passive"),
    ])

    r_pins_def = "\n".join([
        sym_pin("1", "~", 0.0, -5.08, 270, length=2.54, ptype="passive"),
        sym_pin("2", "~", 0.0,  5.08,  90, length=2.54, ptype="passive"),
    ])

    bat_pins_def = "\n".join([
        sym_pin("1", "+", 0.0, -5.08, 270, length=2.54, ptype="power_out"),
        sym_pin("2", "-", 0.0,  5.08,  90, length=2.54, ptype="power_out"),
    ])

    gnd_pins_def = sym_pin("1", "GND", 0.0, 0.0, 270, length=0.0, ptype="power_in")

    lib_symbols = f"""  (lib_symbols
    (symbol "Armory:XIAO_ESP32C6" (in_bom yes) (on_board yes)
      (property "Reference" "U" (at -15.24 -22.86 0) (effects (font (size 1.27 1.27)) (justify left)))
      (property "Value" "XIAO_ESP32-C6" (at 15.24 -22.86 0) (effects (font (size 1.27 1.27)) (justify right)))
      (property "Footprint" "" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))
      (property "Datasheet" "" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))
      (symbol "XIAO_ESP32C6_0_1"
        (rectangle (start -15.24 -20.32) (end 15.24 20.32) (stroke (width 0.254) (type default)) (fill (type background)))
      )
      (symbol "XIAO_ESP32C6_1_1"
{u1_pins_def}
      )
    )
    (symbol "Armory:INMP441" (in_bom yes) (on_board yes)
      (property "Reference" "MK" (at -7.62 -15.24 0) (effects (font (size 1.27 1.27)) (justify left)))
      (property "Value" "INMP441" (at 7.62 -15.24 0) (effects (font (size 1.27 1.27)) (justify right)))
      (property "Footprint" "" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))
      (property "Datasheet" "" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))
      (symbol "INMP441_0_1"
        (rectangle (start -7.62 -12.70) (end 7.62 12.70) (stroke (width 0.254) (type default)) (fill (type background)))
      )
      (symbol "INMP441_1_1"
{inmp_pins_def}
      )
    )
    (symbol "Switch:SW_Push_Dual" (in_bom yes) (on_board yes)
      (property "Reference" "SW" (at -5.08 -6.35 0) (effects (font (size 1.27 1.27)) (justify left)))
      (property "Value" "SW_Push_4Pin" (at 5.08 -6.35 0) (effects (font (size 1.27 1.27)) (justify right)))
      (property "Footprint" "" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))
      (property "Datasheet" "" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))
      (symbol "SW_Push_Dual_0_1"
        (rectangle (start -5.08 -5.08) (end 5.08 5.08) (stroke (width 0.254) (type default)) (fill (type background)))
        (polyline (pts (xy -5.08 -2.54) (xy 5.08 -2.54)) (stroke (width 0.20) (type default)))
        (polyline (pts (xy -5.08 2.54) (xy 5.08 2.54)) (stroke (width 0.20) (type default)))
      )
      (symbol "SW_Push_Dual_1_1"
{sw_pins_def}
      )
    )
    (symbol "Device:R" (pin_numbers hide) (pin_names (offset 0)) (in_bom yes) (on_board yes)
      (property "Reference" "R" (at 2.03 -1.27 0) (effects (font (size 1.27 1.27)) (justify left)))
      (property "Value" "R" (at 2.03 1.27 0) (effects (font (size 1.27 1.27)) (justify left)))
      (property "Footprint" "" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))
      (property "Datasheet" "" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))
      (symbol "R_0_1"
        (rectangle (start -1.016 -2.54) (end 1.016 2.54) (stroke (width 0.254) (type default)) (fill (type none)))
      )
      (symbol "R_1_1"
{r_pins_def}
      )
    )
    (symbol "Device:Battery_Cell" (pin_numbers hide) (pin_names (offset 0)) (in_bom yes) (on_board yes)
      (property "Reference" "BT" (at 2.54 -2.54 0) (effects (font (size 1.27 1.27)) (justify left)))
      (property "Value" "LP502030_250mAh" (at 2.54 1.27 0) (effects (font (size 1.27 1.27)) (justify left)))
      (property "Footprint" "" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))
      (property "Datasheet" "" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))
      (symbol "Battery_Cell_0_1"
        (polyline (pts (xy -2.54 -1.27) (xy 2.54 -1.27)) (stroke (width 0.254) (type default)))
        (polyline (pts (xy -1.27 1.27) (xy 1.27 1.27)) (stroke (width 0.508) (type default)))
      )
      (symbol "Battery_Cell_1_1"
{bat_pins_def}
      )
    )
    (symbol "power:GND" (power) (pin_names (offset 0)) (in_bom yes) (on_board yes)
      (property "Reference" "#PWR" (at 0 6.35 0) (effects (font (size 1.27 1.27)) hide))
      (property "Value" "GND" (at 0 3.81 0) (effects (font (size 1.27 1.27))))
      (property "Footprint" "" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))
      (property "Datasheet" "" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))
      (symbol "GND_0_1"
        (polyline (pts (xy 0 0) (xy 0 1.27) (xy 1.27 1.27) (xy 0 2.54) (xy -1.27 1.27) (xy 0 1.27)) (stroke (width 0) (type default)) (fill (type none)))
      )
      (symbol "GND_1_1"
{gnd_pins_def}
      )
    )
  )"""

    # Component placement in mm (on A3 420x297, 1.27 mm grid)
    u1_cx, u1_cy = 180.34, 114.30
    bt_cx, bt_cy = 48.26, 71.12
    r1_cx, r1_cy = 81.28, 86.36
    r2_cx, r2_cy = 81.28, 116.84
    sw_cx, sw_cy = 114.30, 109.22
    mk1_cx, mk1_cy = 327.66, 68.58
    mk2_cx, mk2_cy = 327.66, 129.54

    def place_sym(lib_id: str, ref: str, val: str, x: float, y: float, pin_nums: list[str], *, ref_off=(0, -3), val_off=(0, 3)) -> str:
        p_block = "\n".join(f'    (pin "{pn}" (uuid "{uid(f"{ref}_p{pn}")}"))' for pn in pin_nums)
        return (
            f'  (symbol (lib_id "{lib_id}") (at {x:.2f} {y:.2f} 0) (unit 1)\n'
            f'    (exclude_from_sim no) (in_bom yes) (on_board yes) (dnp no)\n'
            f'    (uuid "{uid(ref)}")\n'
            f'    (property "Reference" "{ref}" (at {x + ref_off[0]:.2f} {y + ref_off[1]:.2f} 0) (effects (font (size 1.27 1.27))))\n'
            f'    (property "Value" "{val}" (at {x + val_off[0]:.2f} {y + val_off[1]:.2f} 0) (effects (font (size 1.27 1.27))))\n'
            f'    (property "Footprint" "" (at {x:.2f} {y:.2f} 0) (effects (font (size 1.27 1.27)) hide))\n'
            f'    (property "Datasheet" "" (at {x:.2f} {y:.2f} 0) (effects (font (size 1.27 1.27)) hide))\n'
            f'{p_block}\n'
            f'    (instances (project "ArmoryClicker" (path "/" (reference "{ref}") (unit 1))))\n'
            f'  )'
        )

    def wire(x1: float, y1: float, x2: float, y2: float, key: str) -> str:
        return (
            f'  (wire (pts (xy {x1:.2f} {y1:.2f}) (xy {x2:.2f} {y2:.2f}))\n'
            f'    (stroke (width 0) (type default))\n'
            f'    (uuid "{uid("w_" + key)}")\n'
            f'  )'
        )

    def junc(x: float, y: float, key: str) -> str:
        return f'  (junction (at {x:.2f} {y:.2f}) (diameter 0) (color 0 0 0 0) (uuid "{uid("j_" + key)}"))'

    def nc(x: float, y: float, key: str) -> str:
        return f'  (no_connect (at {x:.2f} {y:.2f}) (uuid "{uid("nc_" + key)}"))'

    def label(txt: str, x: float, y: float, key: str) -> str:
        return (
            f'  (label "{txt}" (at {x:.2f} {y:.2f} 0)\n'
            f'    (effects (font (size 1.27 1.27)) (justify left bottom))\n'
            f'    (uuid "{uid("lbl_" + key)}")\n'
            f'  )'
        )

    def note_txt(txt: str, x: float, y: float, key: str) -> str:
        return (
            f'  (text "{txt}" (exclude_from_sim no)\n'
            f'    (at {x:.2f} {y:.2f} 0)\n'
            f'    (effects (font (size 1.27 1.27)) (justify left))\n'
            f'    (uuid "{uid("txt_" + key)}")\n'
            f'  )'
        )

    items: list[str] = []
    # Symbols
    items.append(place_sym("Armory:XIAO_ESP32C6", "U1", "XIAO_ESP32-C6", u1_cx, u1_cy, [str(i) for i in range(1, 17)], ref_off=(-15.24, -22.86), val_off=(15.24, -22.86)))
    items.append(place_sym("Device:Battery_Cell", "BT1", "LP502030_3V7_250mAh", bt_cx, bt_cy, ["1", "2"], ref_off=(3.81, -2.54), val_off=(3.81, 1.27)))
    items.append(place_sym("Device:R", "R1", "220k_1pct", r1_cx, r1_cy, ["1", "2"], ref_off=(2.54, -1.27), val_off=(2.54, 1.27)))
    items.append(place_sym("Device:R", "R2", "220k_1pct", r2_cx, r2_cy, ["1", "2"], ref_off=(2.54, -1.27), val_off=(2.54, 1.27)))
    items.append(place_sym("Switch:SW_Push_Dual", "SW1", "Tactile_6x6mm", sw_cx, sw_cy, ["1", "2", "3", "4"], ref_off=(-5.08, -6.35), val_off=(5.08, -6.35)))
    items.append(place_sym("Armory:INMP441", "MK1", "INMP441_Mouth_L", mk1_cx, mk1_cy, ["1", "2", "3", "4", "5", "6"], ref_off=(-7.62, -15.24), val_off=(7.62, -15.24)))
    items.append(place_sym("Armory:INMP441", "MK2", "INMP441_D2_Cancel_R", mk2_cx, mk2_cy, ["1", "2", "3", "4", "5", "6"], ref_off=(-7.62, -15.24), val_off=(7.62, -15.24)))

    # GND Power Symbols
    gnd_pts = [
        ("#PWR01", bt_cx, bt_cy + 10.16),
        ("#PWR02", r2_cx, r2_cy + 10.16),
        ("#PWR03", sw_cx + 7.62, sw_cy + 7.62),
        ("#PWR04", u1_cx + 5.08, u1_cy - 30.48),
        ("#PWR05", 223.52, 185.42),
        ("#PWR06", mk1_cx + 17.78, mk1_cy + 5.08),
    ]
    for pwr_ref, gx, gy in gnd_pts:
        items.append(place_sym("power:GND", pwr_ref, "GND", gx, gy, ["1"], ref_off=(0, 6.35), val_off=(0, 3.81)))

    # Wiring: VBAT (BT1+ -> R1.1 -> U1.BAT+)
    vbat_y = 53.34
    items.append(wire(bt_cx, bt_cy - 5.08, bt_cx, vbat_y, "bt_up"))
    items.append(wire(bt_cx, vbat_y, r1_cx, vbat_y, "vbat_1"))
    items.append(wire(r1_cx, vbat_y, u1_cx - 5.08, vbat_y, "vbat_2"))
    items.append(wire(r1_cx, vbat_y, r1_cx, r1_cy - 5.08, "r1_top"))
    items.append(wire(u1_cx - 5.08, vbat_y, u1_cx - 5.08, u1_cy - 25.40, "u1_batp"))
    items.append(junc(r1_cx, vbat_y, "vbat_r1"))
    items.append(label("VBAT", 120.00, vbat_y, "VBAT"))

    # BT1- & U1.BAT- & R2.2 -> GND
    items.append(wire(bt_cx, bt_cy + 5.08, bt_cx, bt_cy + 10.16, "bt_gnd"))
    items.append(wire(u1_cx + 5.08, u1_cy - 25.40, u1_cx + 5.08, u1_cy - 30.48, "u1_batm"))
    items.append(wire(r2_cx, r2_cy + 5.08, r2_cx, r2_cy + 10.16, "r2_gnd"))

    # Divider midpoint (R1.2 -> R2.1 -> U1.D0)
    u1_d0_y = u1_cy - 12.70  # 101.60
    items.append(wire(r1_cx, r1_cy + 5.08, r2_cx, r2_cy - 5.08, "div_link"))
    items.append(wire(r1_cx, u1_d0_y, u1_cx - 20.32, u1_d0_y, "batt_adc"))
    items.append(junc(r1_cx, u1_d0_y, "div_mid"))
    items.append(label("BATT_ADC", 132.08, u1_d0_y, "BATT_ADC"))

    # SW1 (Pin 2 -> U1.D1, Pin 4 -> GND)
    u1_d1_y = u1_cy - 7.62   # 106.68
    items.append(wire(sw_cx + 7.62, sw_cy - 2.54, u1_cx - 20.32, u1_d1_y, "btn1_n"))
    items.append(wire(sw_cx + 7.62, sw_cy + 2.54, sw_cx + 7.62, sw_cy + 7.62, "sw_gnd"))
    items.append(label("BTN1_N", 134.62, u1_d1_y, "BTN1_N"))

    # U1 No-Connects
    for idx, ny in enumerate([-12.70, -2.54, 2.54, 7.62, 12.70, 17.78]):
        items.append(nc(u1_cx + 20.32, u1_cy + ny, f"r{idx}"))
    items.append(nc(u1_cx - 20.32, u1_cy + 17.78, "d6"))

    # 5-Wire Spine Bus (U1 -> Lid Bus)
    y_pwr, y_sd, y_ws, y_sck, y_gnd = 152.40, 162.56, 172.72, 182.88, 193.04
    x_bus_gnd, x_bus_sck, x_bus_ws, x_bus_sd, x_bus_pwr = 274.32, 281.94, 289.56, 297.18, 304.80

    bus_specs = [
        ("MIC_VDD_SW", u1_cy + 12.70, 154.94, y_pwr, x_bus_pwr, mk1_cy - 10.16, mk2_cy - 10.16),
        ("I2S_SD",     u1_cy + 7.62,  149.86, y_sd,  x_bus_sd,  mk1_cy - 5.08,  mk2_cy - 5.08),
        ("I2S_WS",     u1_cy + 2.54,  144.78, y_ws,  x_bus_ws,  mk1_cy + 0.00,  mk2_cy + 0.00),
        ("I2S_SCK",    u1_cy - 2.54,  139.70, y_sck, x_bus_sck, mk1_cy + 5.08,  mk2_cy + 5.08),
    ]
    for net, uy, dx, by, bx, m1y, m2y in bus_specs:
        items.append(wire(u1_cx - 20.32, uy, dx, uy, f"{net}_1"))
        items.append(wire(dx, uy, dx, by, f"{net}_2"))
        items.append(wire(dx, by, bx, by, f"{net}_3"))
        items.append(wire(bx, by, bx, m1y, f"{net}_4"))
        items.append(wire(bx, m1y, mk1_cx - 12.70, m1y, f"{net}_m1"))
        items.append(wire(bx, m2y, mk2_cx - 12.70, m2y, f"{net}_m2"))
        items.append(junc(bx, m2y, f"{net}_j"))
        items.append(label(net, 185.42, by, net))

    # U1.GND -> MIC_GND bus
    u1_gnd_y = u1_cy - 7.62
    gx_drop = 223.52
    items.append(wire(u1_cx + 20.32, u1_gnd_y, gx_drop, u1_gnd_y, "gnd_1"))
    items.append(wire(gx_drop, u1_gnd_y, gx_drop, y_gnd, "gnd_2"))
    items.append(wire(gx_drop, y_gnd, x_bus_gnd, y_gnd, "gnd_3"))
    items.append(wire(x_bus_gnd, y_gnd, x_bus_gnd, mk1_cy + 10.16, "gnd_4"))
    items.append(wire(x_bus_gnd, mk1_cy + 10.16, mk1_cx - 12.70, mk1_cy + 10.16, "gnd_m1"))
    items.append(wire(x_bus_gnd, mk2_cy + 10.16, mk2_cx - 12.70, mk2_cy + 10.16, "gnd_m2"))
    items.append(junc(gx_drop, y_gnd, "gnd_j0"))
    items.append(junc(x_bus_gnd, mk2_cy + 10.16, "gnd_j2"))
    items.append(label("MIC_GND", 236.22, y_gnd, "MIC_GND"))

    # MK1 L/R -> GND, MK2 L/R -> MIC_VDD_SW
    items.append(wire(mk1_cx + 12.70, mk1_cy, mk1_cx + 17.78, mk1_cy, "mk1_lr1"))
    items.append(wire(mk1_cx + 17.78, mk1_cy, mk1_cx + 17.78, mk1_cy + 5.08, "mk1_lr2"))
    items.append(wire(mk2_cx + 12.70, mk2_cy, mk2_cx + 17.78, mk2_cy, "mk2_lr1"))
    items.append(label("MIC_VDD_SW", mk2_cx + 17.78, mk2_cy, "mk2_lr_vdd"))

    # Schematic Text Notes
    items.append(note_txt("30 AWG FEP Cuts: v3.13 (-Y USB spine) 37-42 mm | v3.13F (+Y SW1 spine) 46-52 mm | MK1<->MK2 septum 25 mm x5", 35.56, 218.44, "cuts"))
    items.append(note_txt("FW Rev v3.4.5: D5 (GPIO23) powers MK1/MK2 (~24 uA deep sleep vs ~1.6 mA leak on 3V3). VDDSDIO stays AUTO.", 35.56, 226.06, "sleep"))
    items.append(note_txt("D2 Down & Out Lid: MK1 (-Y 45 deg mouth snorkel, L/R->GND) <-> MK2 (+Y 28.5 deg cancel tunnel, L/R->VDD) = 40.0 mm baseline", 35.56, 233.68, "d2"))

    body = "\n".join(items)
    return (
        f'(kicad_sch\n'
        f'  (version 20231120)\n'
        f'  (generator "eeschema")\n'
        f'  (generator_version "8.0")\n'
        f'  (uuid "{uid("root")}")\n'
        f'  (paper "A3")\n'
        f'  (title_block\n'
        f'    (title "ArmoryClicker v3.13 / v3.13F (D2 Dual-Mic) Full Electrical Schematic")\n'
        f'    (date "2026-12-05")\n'
        f'    (rev "HW v3.13-D2 / FW v3.4.5")\n'
        f'    (company "Dave Froriep - Armory Fit")\n'
        f'    (comment 1 "Seeed XIAO ESP32-C6 + Dual INMP441 Stereo I2S + LP502030 LiPo + SW1")\n'
        f'    (comment 2 "D5 (GPIO23) Switched Mic Power | 30 AWG Stranded FEP Clamshell Ribbon")\n'
        f'  )\n'
        f'{lib_symbols}\n'
        f'{body}\n'
        f'  (sheet_instances\n'
        f'    (path "/" (page "1"))\n'
        f'  )\n'
        f')\n'
    )


def build_html_viewer(svg_text: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>ArmoryClicker v3.13 / v3.13F (D2) — KiCad Schematic Inspector</title>
<style>
  * {{ box-sizing: border-box; }}
  html, body {{ margin: 0; height: 100%; background: #0f172a; color: #e2e8f0; font-family: Segoe UI, system-ui, sans-serif; overflow: hidden; }}
  header {{
    height: 46px; display: flex; align-items: center; justify-content: space-between;
    padding: 0 14px; background: #1e293b; border-bottom: 1px solid #334155; font-size: 13px;
  }}
  .btns {{ display: flex; gap: 8px; align-items: center; }}
  button {{
    background: #334155; color: #f8fafc; border: 1px solid #475569; border-radius: 6px;
    padding: 5px 10px; font-size: 12px; font-weight: 600; cursor: pointer;
  }}
  button:hover {{ background: #475569; }}
  #stage {{ position: relative; width: 100%; height: calc(100% - 46px); overflow: hidden; cursor: grab; background: #1e293b; }}
  #stage:active {{ cursor: grabbing; }}
  #wrap {{ position: absolute; left: 0; top: 0; transform-origin: 0 0; box-shadow: 0 14px 40px rgba(0,0,0,0.45); }}
  #wrap svg {{ display: block; width: 2200px; height: 1555px; }}
</style>
</head>
<body>
<header>
  <div><strong>ArmoryClicker v3.13 / v3.13F (D2 Dual-Mic)</strong> &mdash; Full KiCad-Grade Schematic (FW Rev v3.4.5)</div>
  <div class="btns">
    <span id="zoomLbl">100%</span>
    <button onclick="zoomBy(1.25)">Zoom +</button>
    <button onclick="zoomBy(0.8)">Zoom &minus;</button>
    <button onclick="fitView()">Fit</button>
    <button onclick="setZoom(1.0)">1:1</button>
  </div>
</header>
<div id="stage">
  <div id="wrap">{svg_text}</div>
</div>
<script>
const stage = document.getElementById('stage');
const wrap = document.getElementById('wrap');
const zoomLbl = document.getElementById('zoomLbl');
let scale = 0.6, tx = 20, ty = 20, dragging = false, sx = 0, sy = 0;

function apply() {{
  wrap.style.transform = `translate(${{tx}}px, ${{ty}}px) scale(${{scale}})`;
  zoomLbl.textContent = Math.round(scale * 100) + '%';
}}
function fitView() {{
  const r = stage.getBoundingClientRect();
  scale = Math.min((r.width - 24) / 2200, (r.height - 24) / 1555);
  tx = (r.width - 2200 * scale) / 2;
  ty = (r.height - 1555 * scale) / 2;
  apply();
}}
function setZoom(s) {{
  const r = stage.getBoundingClientRect();
  const cx = r.width / 2, cy = r.height / 2;
  const wx = (cx - tx) / scale, wy = (cy - ty) / scale;
  scale = Math.max(0.25, Math.min(8.0, s));
  tx = cx - wx * scale;
  ty = cy - wy * scale;
  apply();
}}
function zoomBy(f) {{ setZoom(scale * f); }}

stage.addEventListener('wheel', (e) => {{
  e.preventDefault();
  const r = stage.getBoundingClientRect();
  const mx = e.clientX - r.left, my = e.clientY - r.top;
  const wx = (mx - tx) / scale, wy = (my - ty) / scale;
  const f = e.deltaY < 0 ? 1.15 : 0.87;
  scale = Math.max(0.25, Math.min(8.0, scale * f));
  tx = mx - wx * scale;
  ty = my - wy * scale;
  apply();
}}, {{ passive: false }});

stage.addEventListener('mousedown', (e) => {{
  dragging = true; sx = e.clientX - tx; sy = e.clientY - ty;
}});
window.addEventListener('mousemove', (e) => {{
  if (!dragging) return;
  tx = e.clientX - sx; ty = e.clientY - sy; apply();
}});
window.addEventListener('mouseup', () => {{ dragging = false; }});
window.addEventListener('resize', fitView);
fitView();
</script>
</body>
</html>
"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate ArmoryClicker v3.13 D2 KiCad schematic + SVG/PNG/HTML.")
    parser.add_argument("--svg", type=Path, default=DEFAULT_SVG)
    parser.add_argument("--kicad", type=Path, default=DEFAULT_KICAD)
    parser.add_argument("--artifact-dir", type=Path, default=None)
    args = parser.parse_args()

    svg_text = build_svg()
    ET.fromstring(svg_text)  # Validate well-formed XML

    args.svg.parent.mkdir(parents=True, exist_ok=True)
    args.svg.write_text(svg_text, encoding="utf-8")

    kicad_text = build_kicad_sch()
    bal = 0
    for ch in kicad_text:
        if ch == "(":
            bal += 1
        elif ch == ")":
            bal -= 1
            if bal < 0:
                raise RuntimeError("Unbalanced closing parenthesis in .kicad_sch")
    if bal != 0:
        raise RuntimeError(f"Unbalanced parentheses in .kicad_sch: {bal}")
    args.kicad.parent.mkdir(parents=True, exist_ok=True)
    args.kicad.write_text(kicad_text, encoding="utf-8")

    print(f"SVG written:   {args.svg} ({len(svg_text)} bytes)")
    print(f"KiCad written: {args.kicad} ({len(kicad_text)} bytes)")

    if args.artifact_dir:
        args.artifact_dir.mkdir(parents=True, exist_ok=True)
        html_path = args.artifact_dir / "armoryclicker_v313_d2_schematic.html"
        png_path = args.artifact_dir / "armoryclicker_v313_d2_schematic.png"
        html_path.write_text(build_html_viewer(svg_text), encoding="utf-8")

        import cairosvg
        cairosvg.svg2png(bytestring=svg_text.encode("utf-8"), write_to=str(png_path), output_width=3300)
        print(f"HTML written:  {html_path}")
        print(f"PNG written:   {png_path}")


if __name__ == "__main__":
    main()
