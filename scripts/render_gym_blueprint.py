"""Deterministic 1:1 coordinate-driven floor plan renderer for The Armory.

Reads `docs/armory_layout_blueprint.json` and writes `docs/armory_layout_blueprint.png`.
All coordinates are in feet on a 1:1 aspect ratio architectural grid.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Circle, FancyBboxPatch, Polygon, Rectangle, Wedge
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SPEC_PATH = ROOT / "docs" / "armory_layout_blueprint.json"
OUT_PATH = ROOT / "docs" / "armory_layout_blueprint.png"

ZONE_STYLES = {
    "strength": {"face": "#17324d", "edge": "#38bdf8", "badge": "#0284c7"},
    "cardio":   {"face": "#16382b", "edge": "#34d399", "badge": "#059669"},
    "av":       {"face": "#2e2047", "edge": "#c084fc", "badge": "#9333ea"},
    "utility":  {"face": "#2d261f", "edge": "#fb923c", "badge": "#ea580c"},
}


def render_blueprint(spec_path: Path = SPEC_PATH, out_path: Path = OUT_PATH) -> Path:
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    room = spec["room"]
    L = float(room["totalLengthFt"])
    M = float(room["mainGymLengthFt"])
    W = float(room["widthFt"])

    fig = plt.figure(figsize=(16.5, 10.6), dpi=180, facecolor="#091322")
    gs = fig.add_gridspec(2, 1, height_ratios=[3.6, 1.35], hspace=0.14)
    ax = fig.add_subplot(gs[0])
    ax_leg = fig.add_subplot(gs[1])

    ax.set_facecolor("#0b182c")
    ax.set_aspect("equal", adjustable="box")
    ax.set_xlim(-1.4, L + 1.4)
    ax.set_ylim(-2.1, W + 1.8)

    # 1 ft minor & 4 ft major architectural grid
    for gx in np.arange(0, L + 0.01, 1.0):
        is_maj = abs(gx % 4.0) < 1e-6 or abs(gx - M) < 1e-6 or abs(gx - L) < 1e-6
        ax.plot([gx, gx], [0, W], color="#1b3559" if is_maj else "#11243e", lw=0.9 if is_maj else 0.45, zorder=0)
    for gy in np.arange(0, W + 0.01, 1.0):
        is_maj = abs(gy % 4.0) < 1e-6 or abs(gy - W) < 1e-6
        ax.plot([0, L], [gy, gy], color="#1b3559" if is_maj else "#11243e", lw=0.9 if is_maj else 0.45, zorder=0)

    # Shaded utility bay (24.0' .. 28.5')
    ax.add_patch(Rectangle((M, 0), L - M, W, facecolor="#1a1718", edgecolor="none", alpha=0.65, zorder=1))

    # Room outer walls
    ax.add_patch(Rectangle((0, 0), L, W, fill=False, edgecolor="#7dd3fc", lw=2.4, zorder=4))

    # Wall labels outside walls
    ax.text(M / 2, -1.65, "SOUTH WALL  [Rack / 32\" Wallboard / Chest Fly / AirBike]  (0' -> 24')",
            ha="center", va="center", color="#93c5fd", fontsize=9.2, fontweight="bold")
    ax.text(M / 2, W + 1.25, "NORTH WALL  [Mirror / Smith Machine / Denon+OptiPlex / Walk Desk & Treadmill]  (0' -> 24')",
            ha="center", va="center", color="#93c5fd", fontsize=9.2, fontweight="bold")
    ax.text(M + (L - M) / 2, W + 0.55, f"UTILITY BAY\n({L - M:.1f}' deep)",
            ha="center", va="center", color="#fdba74", fontsize=8.0, fontweight="bold")
    ax.text(-0.95, W / 2, "WEST WALL\n(13.0')", rotation=90, ha="center", va="center",
            color="#93c5fd", fontsize=8.8, fontweight="bold")

    # Dimension callout arrows
    def dim_arrow(x0: float, y0: float, x1: float, y1: float, label: str, color: str = "#bae6fd") -> None:
        ax.annotate("", xy=(x1, y1), xytext=(x0, y0),
                    arrowprops=dict(arrowstyle="<->", color=color, lw=1.1), zorder=6)
        mx, my = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        ax.text(mx, my, f" {label} ", ha="center", va="center", color=color, fontsize=8.3,
                fontweight="bold", bbox=dict(boxstyle="round,pad=0.16", fc="#091322", ec=color, lw=0.6), zorder=7)

    dim_arrow(0, -0.85, M, -0.85, "24.0' Main Gym (Wall to Main TV)")
    dim_arrow(M, -0.85, L, -0.85, "4.5' Util")
    dim_arrow(0, W + 0.58, L, W + 0.58, "28.5' Total Interior Length", color="#e0f2fe")
    dim_arrow(L + 0.72, 0, L + 0.72, W, "13.0'")

    # Architectural features (mirrors, curtain, door, column)
    for feat in spec.get("features", []):
        ft = feat["type"]
        if ft == "mirror":
            ax.add_patch(Rectangle((feat["x"], feat["y"]), feat["w"], feat["h"],
                                   facecolor="#bae6fd", edgecolor="#e0f2fe", lw=1.0, zorder=5))
        elif ft == "flag":
            ax.add_patch(Rectangle((feat["x"], feat["y"]), feat["w"], feat["h"],
                                   facecolor="#facc15", edgecolor="#fef08a", lw=0.9, zorder=5))
        elif ft == "door":
            ax.add_patch(Rectangle((feat["x"], feat["y"] - 0.08), feat["w"], 0.22,
                                   facecolor="#0b182c", edgecolor="#f472b6", lw=1.3, zorder=6))
            ax.add_patch(Wedge((feat["x"], feat["y"]), feat["w"], 0, 90,
                               fill=False, edgecolor="#f472b6", ls="--", lw=0.9, zorder=5))
            ax.text(feat["x"] + feat["w"] / 2, feat["y"] + 0.75, "DOOR [EST]",
                    ha="center", va="center", color="#f9a8d4", fontsize=7.0, fontweight="bold", zorder=6)
        elif ft == "partition":
            ax.plot([feat["x"], feat["x"]], [0.2, W - 0.2], color="#fb923c", ls="--", lw=1.4, zorder=4)
            ax.text(feat["x"] + 0.16, 4.9, "TV / Curtain Line (24')", rotation=90,
                    ha="left", va="center", color="#fdba74", fontsize=7.4, zorder=6)
        elif ft == "column":
            ax.add_patch(Circle((feat["x"], feat["y"]), feat["r"],
                                facecolor="#94a3b8", edgecolor="#f8fafc", lw=1.1, zorder=8))
            ax.text(feat["x"] - 0.35, feat["y"] - 0.55, "Lally Col\n[EST]",
                    ha="center", va="top", color="#cbd5e1", fontsize=6.6, zorder=8)

    # Camera FOV cones (drawn beneath station badges)
    for cam in spec.get("cameras", []):
        cx, cy = float(cam["x"]), float(cam["y"])
        aim = float(cam["aimDeg"])
        is_prop = bool(cam.get("proposed"))
        for crop in cam.get("crops", []):
            center_deg = aim + float(crop["yawRel"])
            half = float(crop["hfov"]) / 2.0
            r_ft = float(crop["rangeFt"])
            col = crop["color"]
            wedge = Wedge(
                (cx, cy), r_ft, center_deg - half, center_deg + half,
                facecolor=col, edgecolor=col,
                alpha=0.14 if is_prop else 0.09,
                ls="--" if is_prop else ":",
                lw=1.3 if is_prop else 0.9,
                zorder=2,
            )
            ax.add_patch(wedge)

    # Stations
    for st in spec.get("stations", []):
        num = int(st["num"])
        zone = st["zone"]
        sty = ZONE_STYLES.get(zone, ZONE_STYLES["strength"])
        x, y, w, h = float(st["x"]), float(st["y"]), float(st["w"]), float(st["h"])
        box = FancyBboxPatch(
            (x, y), w, h,
            boxstyle="round,pad=0.04,rounding_size=0.12",
            facecolor=sty["face"], edgecolor=sty["edge"], lw=1.35, alpha=0.92, zorder=5,
        )
        ax.add_patch(box)
        cx, cy = x + w / 2.0, y + h / 2.0
        # Compact badge with number + short name
        short = st.get("short") or st["name"].replace(" [EST]", "").split("(")[0].strip()
        badge_r = 0.36 if min(w, h) >= 1.0 else 0.27
        ax.add_patch(Circle((cx, cy + (0.28 if h >= 1.8 else 0.0)), badge_r,
                            facecolor=sty["badge"], edgecolor="#f8fafc", lw=0.8, zorder=7))
        ax.text(cx, cy + (0.28 if h >= 1.8 else 0.0), str(num),
                ha="center", va="center", color="#ffffff", fontsize=7.5 if badge_r > 0.3 else 6.4,
                fontweight="bold", zorder=8)
        if h >= 1.8 and w >= 1.7:
            ax.text(cx, cy - 0.36, short, ha="center", va="center",
                    color="#e2e8f0", fontsize=6.6, fontweight="bold", zorder=8)

    # Overhead mic
    for ov in spec.get("overheadDevices", []):
        ox, oy = float(ov["x"]), float(ov["y"])
        ax.plot(ox, oy, marker="*", markersize=11, color="#fde047", markeredgecolor="#0f172a", zorder=9)
        ax.text(ox, oy + 0.42, "S330 Mic\n(Ceiling) [EST]", ha="center", va="bottom",
                color="#fef08a", fontsize=6.8, fontweight="bold",
                bbox=dict(boxstyle="round,pad=0.12", fc="#091322", ec="#fde047", lw=0.5, alpha=0.85), zorder=9)

    # Camera markers & labels
    for cam in spec.get("cameras", []):
        cx, cy = float(cam["x"]), float(cam["y"])
        col = cam["color"]
        is_prop = bool(cam.get("proposed"))
        ax.plot(cx, cy, marker="^" if not is_prop else "D", markersize=10,
                color=col, markeredgecolor="#ffffff", markeredgewidth=1.0, zorder=10)
        off = cam.get("labelOffset") or [0.0, -0.58 if cy > W * 0.7 else 0.58]
        ax.text(cx + float(off[0]), cy + float(off[1]), cam["name"], ha="center", va="center",
                color="#ffffff", fontsize=7.3, fontweight="bold",
                bbox=dict(boxstyle="round,pad=0.18", fc="#0f172a", ec=col, lw=1.0), zorder=10)

    # Fly Machine extreme edge callout
    ax.annotate("Fly Cam edge:\n-45.3 deg / 423x588 px",
                xy=(15.5, 4.1), xytext=(10.9, 5.15),
                color="#fdba74", fontsize=7.2, fontweight="bold",
                arrowprops=dict(arrowstyle="->", color="#f97316", lw=1.2),
                bbox=dict(boxstyle="round,pad=0.18", fc="#1c1108", ec="#f97316", lw=0.8), zorder=10)

    ax.set_xticks(np.arange(0, L + 1, 2))
    ax.set_yticks(np.arange(0, W + 1, 2))
    ax.tick_params(colors="#64748b", labelsize=7.5)
    for sp in ax.spines.values():
        sp.set_visible(False)

    ax.set_title(
        "The Armory — Draft 1:1 Coordinate Blueprint (Tweak docs/armory_layout_blueprint.json)",
        color="#f8fafc", fontsize=13.0, fontweight="bold", pad=12,
    )

    # Legend / Station Key panel
    ax_leg.set_facecolor("#0d1b30")
    ax_leg.axis("off")
    seen_nums: dict[int, tuple[str, str]] = {}
    for st in spec.get("stations", []):
        n = int(st["num"])
        if n not in seen_nums:
            seen_nums[n] = (st["name"], st["zone"])
    ordered = sorted(seen_nums.items())
    cols = 4
    per_col = math.ceil(len(ordered) / cols)
    for idx, (n, (nm, zn)) in enumerate(ordered):
        col_i = idx // per_col
        row_i = idx % per_col
        lx = 0.015 + col_i * 0.248
        ly = 0.86 - row_i * 0.145
        sty = ZONE_STYLES.get(zn, ZONE_STYLES["strength"])
        ax_leg.add_patch(FancyBboxPatch((lx, ly - 0.045), 0.018, 0.095,
                                        boxstyle="round,pad=0.002", facecolor=sty["badge"],
                                        edgecolor="#f8fafc", lw=0.6, transform=ax_leg.transAxes))
        ax_leg.text(lx + 0.009, ly + 0.003, str(n), ha="center", va="center",
                    color="#ffffff", fontsize=7.5, fontweight="bold", transform=ax_leg.transAxes)
        ax_leg.text(lx + 0.024, ly + 0.003, nm, ha="left", va="center",
                    color="#e2e8f0", fontsize=8.0, transform=ax_leg.transAxes)

    # Color / FOV Legend footer
    ax_leg.text(
        0.5, 0.04,
        "Zones: [Blue] Strength   [Green] Cardio   [Purple] A/V & Wallboard   [Orange] Utility Bay (4.5')   |   "
        "Cones: Rack/Smith Active Crops, Orange = Fly -45.3 deg edge, Red Dashed = Proposed 3rd Cam",
        ha="center", va="center", color="#94a3b8", fontsize=8.0, transform=ax_leg.transAxes,
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=180, bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close(fig)
    return out_path


if __name__ == "__main__":
    p = render_blueprint()
    print(f"Rendered {p}")
