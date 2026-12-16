"""
Armory Ceiling Mic Drop (Rev v3.0) -- 2-Part Seamless Coarse-Threaded Pendant (PETG)
===================================================================================
Unified Mated Coordinates (mm), upright pendant along +Z:
  - Z_mated = -2.40 .. +7.60  : P2 Bottom Screw-On 45-deg Acoustic Bezel & Cup (armory_mic_drop_v3_bezel.step)
  - Z_mated = +2.05 .. +31.00 : P1 One-Piece Hollow Body, Cone & Plumb Neck    (armory_mic_drop_v3_body.step)

Exported printables (models/) are pre-oriented flat at Z_print = 0.00 (Supports OFF):
  - P1 Body  : Z_print = Z_mated - 2.05 (0.00 .. 28.95 mm, flat bottom collar on plate)
  - P2 Bezel : Z_print = Z_mated + 2.40 (0.00 .. 10.00 mm, acoustic-face-down)
"""

from __future__ import annotations

import argparse
import html
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("PYVISTA_OFF_SCREEN", "true")

import cairosvg
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
from matplotlib.patches import Polygon as MplPoly
import numpy as np
import pyvista as pv
import trimesh
from build123d import (
    Box,
    Cone,
    Cylinder,
    GeomType,
    Helix,
    Location,
    Part,
    Plane,
    Polygon,
    export_step,
    export_stl,
    section,
    sweep,
)

# ---------------------------------------------------------------------------
# Watchdog imports
# ---------------------------------------------------------------------------
WATCHDOG_SCRIPTS = Path(r"C:\Users\davef\.gemini\config\skills\maker-qa-watchdog\scripts")
if str(WATCHDOG_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(WATCHDOG_SCRIPTS))

from verify_cad_kernel import (  # noqa: E402
    check_fdm_printability_and_overhangs,
    verify_spec_markdown_drc22,
)
from render_brep_3d import b3d_to_pv_mesh  # noqa: E402

# ---------------------------------------------------------------------------
# Master Parametric Dimensions (mm) -- 4-perimeter 1.70-1.75 mm PETG walls
# ---------------------------------------------------------------------------
BODY_OD = 23.40
BODY_R = BODY_OD / 2.0        # 11.70 mm

# P2 Bezel (Z_mated = -2.40 .. +7.60)
P2_Z_BOT = -2.40
P2_Z_SEAT = 0.00              # Flat INMP441 PCB seating datum
P2_Z_SHOULDER = 2.00          # Meets P1 flat collar (0.05 mm axial seam)
P2_Z_TOP = 7.60
P2_ELEPHANT_CHAMFER = 0.80

P2_PORT_BOT_R = 4.80          # Ø9.60 mm outer bevel opening
P2_PORT_THROAT_R = 2.70       # Ø5.40 mm throat into INMP441 gold acoustic ring
P2_BEVEL_TOP_Z = -0.30        # exact 45.0 deg bevel: dr=2.10 over dz=2.10

# 360-degree annular solder-fillet clearance groove on P2 (universal clone pitch)
SOLDER_GROOVE_R0 = 4.00       # leaves 1.30 mm sealing land (2.70..4.00) & >=0.50 mm around bevel
SOLDER_GROOVE_R1 = 6.35       # leaves 0.90 mm outer PCB rim seat (6.35..7.25)
SOLDER_GROOVE_Z0 = -1.10      # 1.10 mm solder-bead depth, 1.30 mm bottom backing

INMP_CUP_R = 7.25             # Ø14.50 mm cup for Ø14.00 mm PCB (+0.25 mm radial slip)

# P1 Body (Z_mated = +2.05 .. +31.00)
P1_Z_BOT = 2.05
P1_Z_CHAMBER_BOT = 8.40       # 41.4 deg flare from female thread ID into main chamber
P1_Z_CONE_START = 18.20
P1_Z_NECK_BOT = 27.40
P1_Z_TOP = 31.00              # 3.60 mm straight plumb cable neck

P1_CHAMBER_R = 9.95           # Ø19.90 mm hollow inline wiring chamber (wall = 1.75 mm)
NECK_OUT_R = 4.65             # Ø9.30 mm tip OD (wall = 1.75 mm)
NECK_IN_R = 2.90              # Ø5.80 mm plumb Cat5e bore (zip tie ~Ø9.8 mm locks below)
P1_THROAT_BOT_Z = 18.20
P1_THROAT_TOP_Z = 26.80       # 40.7 deg inner zip-tie locking cone (dr=7.05 over dz=8.60)

# Coarse 3.00 mm-Pitch Helical Thread (41.1 deg flanks, |Nz| = 0.657 < 0.75)
THREAD_PITCH = 3.00
THREAD_DZ_FLANK = 0.86

# Male Thread on P2
R_M_ANCHOR = 8.75
R_M_MIN = 8.95                # 1.70 mm wall thickness over R=7.25 cup bore
R_M_MAX = 9.70                # dr = 0.75 mm
MALE_CREST_W = 0.30
MALE_CLIP_Z0 = 2.35
MALE_CLIP_Z1 = 7.35

# Female Thread Cutter on P1
R_F_ANCHOR = 9.00
R_F_MIN = 9.20                # 0.25 mm radial clearance over R_M_MIN
R_F_MAX = 9.95                # 0.25 mm radial clearance over R_M_MAX; 1.75 mm backing wall
FEMALE_ROOT_W = 0.74          # ~0.30 mm perpendicular flank clearance
FEMALE_CLIP_Z0 = 2.20
FEMALE_CLIP_Z1 = 7.50


# ---------------------------------------------------------------------------
# CSG Helpers
# ---------------------------------------------------------------------------
def _cyl_z(radius: float, z0: float, z1: float) -> Part:
    return Location((0.0, 0.0, 0.5 * (z0 + z1))) * Cylinder(radius=radius, height=z1 - z0)


def _cone_z(r0: float, r1: float, z0: float, z1: float) -> Part:
    return Location((0.0, 0.0, 0.5 * (z0 + z1))) * Cone(
        bottom_radius=r0, top_radius=r1, height=z1 - z0
    )


def _build_helix_thread(
    r_anchor: float,
    r_min: float,
    r_max: float,
    crest_w: float,
    z_clip0: float,
    z_clip1: float,
) -> Part:
    """Sweep trapezoid profile along exact phase-locked Helix & clip with 42 deg lead-in/out cones."""
    z_start = -1.00
    height = 11.00
    slope = THREAD_DZ_FLANK / (r_max - r_min)
    half_crest = crest_w / 2.0
    half_min = half_crest + THREAD_DZ_FLANK
    half_anc = half_crest + slope * (r_max - r_anchor)

    pts = [
        (r_anchor, z_start - half_anc),
        (r_min, z_start - half_min),
        (r_max, z_start - half_crest),
        (r_max, z_start + half_crest),
        (r_min, z_start + half_min),
        (r_anchor, z_start + half_anc),
    ]
    path = Helix(pitch=THREAD_PITCH, height=height, radius=r_anchor, center=(0.0, 0.0, z_start))
    prof = Plane.XZ * Polygon(pts)
    raw = sweep(prof, path=path, is_frenet=True)

    # Double-cone chamfered envelope so thread ends fade cleanly at ~42 deg (zero blunt stubs / DRC 29 overhangs)
    dz_lead = 0.90
    envelope = (
        _cone_z(r_min - 0.05, r_max + 0.05, z_clip0, z_clip0 + dz_lead)
        + _cyl_z(r_max + 0.05, z_clip0 + dz_lead, z_clip1 - dz_lead)
        + _cone_z(r_max + 0.05, r_min - 0.05, z_clip1 - dz_lead, z_clip1)
    )
    return raw & envelope


# ---------------------------------------------------------------------------
# Build Both Parts in Unified Mated Coordinates
# ---------------------------------------------------------------------------
def build_parts_mated() -> tuple[Part, Part]:
    # --- P2: Bottom Screw-On 45-deg Acoustic Bezel & Cup (-2.40 .. +7.60) ---
    p2_outer = (
        _cone_z(BODY_R - P2_ELEPHANT_CHAMFER, BODY_R, P2_Z_BOT, P2_Z_BOT + P2_ELEPHANT_CHAMFER)
        + _cyl_z(BODY_R, P2_Z_BOT + P2_ELEPHANT_CHAMFER, P2_Z_SHOULDER)
        + _cyl_z(R_M_MIN, P2_Z_SHOULDER, P2_Z_TOP)
    )
    p2_male_thread = _build_helix_thread(
        r_anchor=R_M_ANCHOR,
        r_min=R_M_MIN,
        r_max=R_M_MAX,
        crest_w=MALE_CREST_W,
        z_clip0=MALE_CLIP_Z0,
        z_clip1=MALE_CLIP_Z1,
    )
    p2_outer = p2_outer + p2_male_thread

    # Acoustic 45 deg bevel + straight throat + INMP441 cup + 360-deg annular solder groove
    p2_solder_groove = _cyl_z(SOLDER_GROOVE_R1, SOLDER_GROOVE_Z0, P2_Z_SEAT + 0.02) - _cyl_z(
        SOLDER_GROOVE_R0, SOLDER_GROOVE_Z0 - 0.05, P2_Z_SEAT + 0.05
    )
    p2_inner = (
        _cone_z(P2_PORT_BOT_R, P2_PORT_THROAT_R, P2_Z_BOT - 0.05, P2_BEVEL_TOP_Z)
        + _cyl_z(P2_PORT_THROAT_R, P2_BEVEL_TOP_Z, P2_Z_SEAT + 0.02)
        + _cyl_z(INMP_CUP_R, P2_Z_SEAT, P2_Z_TOP + 0.05)
        + p2_solder_groove
    )
    p2 = p2_outer - p2_inner

    # --- P1: Hollow Body + Conical Zip-Tie Top + Plumb Neck (+2.05 .. +31.00) ---
    p1_outer = (
        _cone_z(BODY_R - 0.40, BODY_R, P1_Z_BOT, P1_Z_BOT + 0.40)
        + _cyl_z(BODY_R, P1_Z_BOT + 0.40, P1_Z_CONE_START)
        + _cone_z(BODY_R, NECK_OUT_R, P1_Z_CONE_START, P1_Z_NECK_BOT)
        + _cyl_z(NECK_OUT_R, P1_Z_NECK_BOT, P1_Z_TOP)
    )

    p1_thread_flare_top = 7.65 + (P1_CHAMBER_R - R_F_MIN) * (0.86 / 0.75)  # 41.1 deg internal flare
    p1_inner_core = (
        _cyl_z(R_F_MIN, P1_Z_BOT - 0.05, 7.65)
        + _cone_z(R_F_MIN, P1_CHAMBER_R, 7.65, p1_thread_flare_top)
        + _cyl_z(P1_CHAMBER_R, p1_thread_flare_top, P1_THROAT_BOT_Z)
        + _cone_z(P1_CHAMBER_R, NECK_IN_R, P1_THROAT_BOT_Z, P1_THROAT_TOP_Z)
        + _cyl_z(NECK_IN_R, P1_THROAT_TOP_Z, P1_Z_TOP - 0.35)
        + _cone_z(NECK_IN_R, NECK_IN_R + 0.40, P1_Z_TOP - 0.35, P1_Z_TOP + 0.05)
    )
    p1_female_groove = _build_helix_thread(
        r_anchor=R_F_ANCHOR,
        r_min=R_F_MIN,
        r_max=R_F_MAX,
        crest_w=FEMALE_ROOT_W,
        z_clip0=FEMALE_CLIP_Z0,
        z_clip1=FEMALE_CLIP_Z1,
    )
    p1 = p1_outer - (p1_inner_core + p1_female_groove)
    return p1, p2


def orient_for_print(p1: Part, p2: Part) -> tuple[Part, Part]:
    """Shift each component individually so its flat base rests cleanly at Z = 0.00 (Supports OFF)."""
    p1_print = p1.translate((0.0, 0.0, -p1.bounding_box().min.Z))
    p2_print = p2.translate((0.0, 0.0, -p2.bounding_box().min.Z))
    return p1_print, p2_print


# ---------------------------------------------------------------------------
# Gate 4 Automated BRep + Trimesh + Thread Interference Verification
# ---------------------------------------------------------------------------
def _probe_solid_cleared(part: Part, probe: Part, label: str) -> None:
    inter = part & probe
    vol = float(inter.volume) if inter is not None else 0.0
    if vol > 1e-3:
        raise AssertionError(f"Probe '{label}' intersected solid! vol={vol:.4f} mm^3")


def verify_v3_brep(
    p1: Part,
    p2: Part,
    p1_print: Part,
    p2_print: Part,
    spec_md_path: Path,
) -> None:
    print("\n=== GATE 4: BRep Kernel, Overhang, Thread & Cavity Verification ===")

    # 1. Spec Sheet DRC 22 check
    verify_spec_markdown_drc22(str(spec_md_path), has_electronics=True)

    # 2. Printable Z=0 + DRC 29 overhang checks via watchdog helper
    for name, part in [("P1_Body", p1_print), ("P2_Bezel", p2_print)]:
        bb = part.bounding_box()
        assert abs(bb.min.Z) < 1e-4, f"{name} min.Z={bb.min.Z:.4f} != 0"
        check_fdm_printability_and_overhangs(part, name, allow_bridged_ports=True)
        print(f"  [PASS] {name}: Z_print={bb.min.Z:.3f}..{bb.max.Z:.3f} mm, OD={bb.max.X - bb.min.X:.2f} mm")

    # 3. Trimesh watertightness on temp STLs
    with tempfile.TemporaryDirectory() as tmpdir:
        for name, part in [("P1_Body", p1_print), ("P2_Bezel", p2_print)]:
            tmp_stl = Path(tmpdir) / f"{name}.stl"
            export_stl(part, str(tmp_stl))
            mesh = trimesh.load(str(tmp_stl), force="mesh")
            assert mesh.is_watertight, f"{name} mesh is NOT watertight!"
            print(f"  [PASS] {name} STL watertight: vol={mesh.volume:.1f} mm^3")

    # 4. Exact Mated Threaded Interference P1 ∩ P2 == 0.000000 mm^3
    ov = p1 & p2
    vol = float(ov.volume) if ov is not None else 0.0
    assert vol < 0.05, f"Mated thread/collar interference P1∩P2: {vol:.4f} mm^3"
    print(f"  [PASS] Mated interference P1∩P2 (threads engaged): {vol:.6f} mm^3")

    # 5. Open Bores, 360 Solder Groove, INMP441 Cup & Hollow Inline Chamber Probes
    _probe_solid_cleared(
        p2,
        Location((0.0, 0.0, -1.20)) * Cylinder(radius=2.55, height=2.30),
        "P2 45-deg acoustic port",
    )
    _probe_solid_cleared(
        p2,
        _cyl_z(6.15, -0.80, -0.10) - _cyl_z(4.20, -0.85, -0.05),
        "P2 360-deg annular solder-fillet groove",
    )
    dummy_inmp = _cyl_z(7.00, 0.05, 1.75)
    _probe_solid_cleared(p2, dummy_inmp, "INMP441 Ø14x1.7mm vs P2 cup")
    _probe_solid_cleared(p1, dummy_inmp, "INMP441 Ø14x1.7mm vs P1")

    _probe_solid_cleared(
        p1,
        _cyl_z(8.80, 9.00, 18.00),
        "P1 Ø17.6x9.0 mm empty hollow inline-wiring chamber",
    )
    _probe_solid_cleared(
        p1,
        _cyl_z(2.75, 25.00, 31.10),
        "P1 Ø5.80x3.6 mm straight plumb Cat5e bore",
    )
    print("  [PASS] Acoustic port, 360° solder groove, INMP441 cup, empty inline chamber & plumb neck cleared!")


# ---------------------------------------------------------------------------
# Gate 5 Visual Generation (Artifact Directory ONLY)
# ---------------------------------------------------------------------------
def _plot_section_faces(ax, part: Part, plane: Plane, proj: str, color: str, label: str) -> None:
    sec = section(part, section_by=plane)
    if not sec:
        return
    ax_a, ax_b = ("Y", "Z") if proj == "YZ" else (("X", "Z") if proj == "XZ" else ("X", "Y"))
    faces = sec.faces() if hasattr(sec, "faces") else []
    first = True
    for face in faces:
        try:
            verts, tris = face.tessellate(tolerance=0.03)
        except Exception:
            continue
        if not verts or not tris:
            continue
        xs = [getattr(v, ax_a) for v in verts]
        ys = [getattr(v, ax_b) for v in verts]
        for tri in tris:
            pts = [(xs[tri[0]], ys[tri[0]]), (xs[tri[1]], ys[tri[1]]), (xs[tri[2]], ys[tri[2]])]
            ax.add_patch(
                MplPoly(
                    pts,
                    closed=True,
                    facecolor=color,
                    edgecolor="none",
                    alpha=0.76,
                    label=label if first else None,
                    zorder=2,
                )
            )
            first = False

    segs = []
    for edge in sec.edges():
        if edge.geom_type == GeomType.LINE:
            pts = [edge.start_point(), edge.end_point()]
        else:
            pts = edge.positions(np.linspace(0.0, 1.0, 28))
        for i in range(len(pts) - 1):
            p0, p1_pt = pts[i], pts[i + 1]
            segs.append([(getattr(p0, ax_a), getattr(p0, ax_b)), (getattr(p1_pt, ax_a), getattr(p1_pt, ax_b))])
    if segs:
        ax.add_collection(LineCollection(segs, colors="#0f172a", linewidths=1.05, zorder=4))


def render_internal_mechanics(p1: Part, p2: Part, out_png: Path) -> None:
    fig, axes = plt.subplots(1, 3, figsize=(15.8, 5.8), dpi=220)
    fig.patch.set_facecolor("#ffffff")

    configs = [
        (axes[0], Plane.YZ, "YZ", "Sagittal Cut X = 0.0 mm (Threads, Bevel & Neck)", "Y (mm)", "Z (mm)", (-15.0, 17.5), (-4.0, 32.5)),
        (axes[1], Plane.XZ, "XZ", "Coronal Cut Y = 0.0 mm (360° Groove & Zip-Tie Cone)", "X (mm)", "Z (mm)", (-15.0, 17.5), (-4.0, 32.5)),
        (axes[2], Plane(origin=(0, 0, 4.80), z_dir=(0, 0, 1)), "XY", "Horizontal Cut Z = 4.80 mm (Engaged Helix Threads)", "X (mm)", "Y (mm)", (-15.0, 15.0), (-15.0, 15.0)),
    ]

    for ax, pl, proj, title, xl, yl, xlim, ylim in configs:
        ax.set_facecolor("#f8fafc")
        ax.grid(True, color="#e2e8f0", linewidth=0.6)
        ax.set_aspect("equal")
        _plot_section_faces(ax, p2, pl, proj, "#fb923c", "P2 Bezel")
        _plot_section_faces(ax, p1, pl, proj, "#38bdf8", "P1 Body")
        if proj in ("YZ", "XZ"):
            ax.add_patch(
                MplPoly(
                    [(-7.0, 0.02), (7.0, 0.02), (7.0, 1.65), (-7.0, 1.65)],
                    closed=True,
                    facecolor="#1e293b",
                    edgecolor="#fbbf24",
                    linewidth=1.1,
                    alpha=0.88,
                    label="INMP441 PCB",
                    zorder=3,
                )
            )
        ax.set_xlim(*xlim)
        ax.set_ylim(*ylim)
        ax.set_title(title, fontsize=10, fontweight="bold", color="#0f172a")
        ax.set_xlabel(xl, fontsize=9)
        ax.set_ylabel(yl, fontsize=9)
        ax.legend(loc="upper right", fontsize=7.5, framealpha=0.95)

    fig.suptitle(
        "Armory Ceiling Mic Drop v3.0 — True OpenCASCADE BRep Internal Cross-Sections",
        fontsize=12.5,
        fontweight="bold",
        color="#0f172a",
    )
    plt.tight_layout()
    fig.savefig(out_png, dpi=220)
    plt.close(fig)


def render_verification_3d(p1: Part, p2: Part, out_png: Path) -> None:
    p1_expl = p1.translate((0.0, 0.0, 7.0))
    p2_expl = p2.translate((0.0, 0.0, -7.0))

    pl = pv.Plotter(shape=(2, 2), off_screen=True, window_size=(1600, 1200))
    pl.set_background("#f8fafc")

    def _add(part: Part, color: str):
        mesh, edges = b3d_to_pv_mesh(part, tol=0.02)
        pl.add_mesh(mesh, color=color, smooth_shading=False, specular=0.18)
        pl.add_mesh(edges, color="#0f172a", line_width=1.1)

    # Panel 1: Seamless Assembled Pendant Iso
    pl.subplot(0, 0)
    _add(p1, "#38bdf8")
    _add(p2, "#fb923c")
    pl.add_text("1. Seamless Ø23.4x33.4 mm Pendant", font_size=11, color="#0f172a")
    pl.view_isometric()

    # Panel 2: Bottom 45-deg Acoustic Bezel (Looking Up)
    pl.subplot(0, 1)
    _add(p1, "#38bdf8")
    _add(p2, "#fb923c")
    pl.add_text("2. Bottom 45° Acoustic Bezel (Looking Up)", font_size=11, color="#0f172a")
    pl.camera_position = [(22, -20, -34), (0, 0, 4), (0, 0, -1)]

    # Panel 3: Exploded 2-Part Coarse-Threaded Assembly
    pl.subplot(1, 0)
    _add(p1_expl, "#38bdf8")
    _add(p2_expl, "#fb923c")
    pl.add_text("3. Exploded: P1 Threaded Body / P2 Bezel", font_size=11, color="#0f172a")
    pl.view_isometric()

    # Panel 4: Top-Down P2 Cup & 360-deg Solder Groove
    pl.subplot(1, 1)
    _add(p2, "#fb923c")
    pl.add_text("4. P2 Cup: 360° Solder Groove & Sealing Lip", font_size=11, color="#0f172a")
    pl.camera_position = [(0.1, -9.0, 28.0), (0, 0, 1.0), (0, 1, 0)]

    pl.screenshot(str(out_png))
    pl.close()


def render_wiring_blueprint(out_svg: Path, out_png: Path) -> None:
    esc = html.escape
    svg_lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1400 780" width="1400" height="780" style="background:#0b1120;font-family:Segoe UI,Arial,sans-serif;">',
        '<rect x="16" y="16" width="1368" height="748" rx="14" fill="#0f172a" stroke="#334155" stroke-width="2"/>',
        '<text x="42" y="54" fill="#f8fafc" font-size="22" font-weight="700">ARMORY CEILING MIC DROP v3.0 — INLINE T568B &amp; 2-PART THREADED PENDANT</text>',
        '<text x="42" y="78" fill="#94a3b8" font-size="13">Seamless Ø23.4 × 33.4 mm PETG Pendant | Open-Air Inline Wiring + 360° Solder Groove + Coarse 3.0 mm Threads + Ø5.80 Plumb Neck</text>',
        # Left Panel: Open-Air Inline Wiring & P2 Cup Plan
        '<rect x="36" y="98" width="650" height="638" rx="10" fill="#111827" stroke="#1e293b" stroke-width="1.5"/>',
        '<text x="58" y="126" fill="#38bdf8" font-size="15" font-weight="700">PANEL A: OPEN-AIR INLINE T568B WIRING &amp; 360° SOLDER GROOVE</text>',
    ]

    # Top of Panel A: Clean Horizontal Inline Schematic
    wires = [
        ("P1 Org/W", "#fb923c", 180, "Direct", "SCK"),
        ("P3 Grn/W", "#4ade80", 222, "Direct", "WS"),
        ("P8 Brn", "#a16207", 264, "Direct", "L/R"),
        ("P7 Brn/W", "#d6d3d1", 306, "Direct", "VDD"),
        ("P4 Blu", "#3b82f6", 356, "47R_INLINE", "SD"),
        ("P2+P5+P6", "#22c55e", 412, "GND_SPLICE", "GND"),
    ]
    for w_label, w_col, wy, mode, pad_name in wires:
        svg_lines.append(
            f'<text x="64" y="{wy + 4}" fill="{w_col}" font-size="12" font-weight="700">{esc(w_label)}</text>'
        )
        svg_lines.append(f'<line x1="158" y1="{wy}" x2="510" y2="{wy}" stroke="{w_col}" stroke-width="2.5"/>')
        if mode == "47R_INLINE":
            svg_lines.append(
                f'<rect x="275" y="{wy - 12}" width="88" height="24" rx="5" fill="#d97706" stroke="#fde68a" stroke-width="1.8"/>'
            )
            svg_lines.append(
                f'<text x="319" y="{wy + 4}" text-anchor="middle" fill="#0f172a" font-size="11" font-weight="700">47Ω 1/4W</text>'
            )
        elif mode == "GND_SPLICE":
            svg_lines.append(
                f'<rect x="255" y="{wy - 12}" width="132" height="24" rx="5" fill="#064e3b" stroke="#34d399" stroke-width="1.8"/>'
            )
            svg_lines.append(
                f'<text x="321" y="{wy + 4}" text-anchor="middle" fill="#a7f3d0" font-size="10.5" font-weight="700">Inline 3-Wire Splice</text>'
            )
        svg_lines.append(f'<circle cx="515" cy="{wy}" r="8" fill="#1e293b" stroke="#fbbf24" stroke-width="2"/>')
        svg_lines.append(
            f'<text x="532" y="{wy + 4}" fill="#f8fafc" font-size="12.5" font-weight="700">{esc(pad_name)}</text>'
        )
    svg_lines.append(
        '<text x="360" y="454" text-anchor="middle" fill="#94a3b8" font-size="11">All splices heat-shrunk &amp; tucked inside empty Ø19.9 mm hollow barrel</text>'
    )

    # Bottom of Panel A: Top-Down P2 Cup Plan showing 360° Solder Groove
    cx, cy, s = 360.0, 590.0, 9.5
    svg_lines += [
        f'<circle cx="{cx}" cy="{cy}" r="{11.7*s}" fill="#1e293b" stroke="#64748b" stroke-width="2"/>',
        f'<circle cx="{cx}" cy="{cy}" r="{8.95*s}" fill="#0f172a" stroke="#fb923c" stroke-width="2"/>',
        f'<circle cx="{cx}" cy="{cy}" r="{7.25*s}" fill="#1e293b" stroke="#fbbf24" stroke-dasharray="5,4" stroke-width="1.5"/>',
        f'<circle cx="{cx}" cy="{cy}" r="{6.35*s}" fill="#7c2d12" fill-opacity="0.7" stroke="#fb923c" stroke-width="1.5"/>',
        f'<circle cx="{cx}" cy="{cy}" r="{4.00*s}" fill="#1e293b" stroke="#38bdf8" stroke-width="1.5"/>',
        f'<circle cx="{cx}" cy="{cy}" r="{2.70*s}" fill="#020617" stroke="#f8fafc" stroke-width="1.5"/>',
        f'<text x="{cx + 12.2*s}" y="{cy - 18}" fill="#fb923c" font-size="11.5" font-weight="700">360° Solder Groove</text>',
        f'<text x="{cx + 12.2*s}" y="{cy - 3}" fill="#94a3b8" font-size="10.5">(R=4.00..6.35 mm, all clones fit)</text>',
        f'<text x="{cx + 12.2*s}" y="{cy + 20}" fill="#38bdf8" font-size="11.5" font-weight="700">Sealing Lip &amp; Ø5.4 Bore</text>',
    ]

    # Right Panel: X=0 2-Part Threaded Axial Section
    rx, ry, rs = 975.0, 620.0, 14.2
    svg_lines += [
        '<rect x="706" y="98" width="658" height="638" rx="10" fill="#111827" stroke="#1e293b" stroke-width="1.5"/>',
        '<text x="728" y="126" fill="#34d399" font-size="15" font-weight="700">PANEL B: 2-PART THREADED PENDANT AXIAL SECTION</text>',
        f'<line x1="{rx}" y1="{ry - 32.5*rs}" x2="{rx}" y2="{ry + 4.5*rs}" stroke="#475569" stroke-dasharray="8,5" stroke-width="1.5"/>',
        # P2 Bezel simplified section
        f'<polygon points="{rx-10.9*rs},{ry-(-2.4)*rs} {rx-4.8*rs},{ry-(-2.4)*rs} {rx-2.7*rs},{ry-(-0.3)*rs} {rx-2.7*rs},{ry} {rx-4.0*rs},{ry} {rx-4.0*rs},{ry-(-1.1)*rs} {rx-6.35*rs},{ry-(-1.1)*rs} {rx-6.35*rs},{ry} {rx-7.25*rs},{ry} {rx-7.25*rs},{ry-7.6*rs} {rx-9.5*rs},{ry-7.6*rs} {rx-9.5*rs},{ry-2.0*rs} {rx-11.7*rs},{ry-2.0*rs} {rx-11.7*rs},{ry-(-1.6)*rs}" fill="#fb923c" fill-opacity="0.35" stroke="#fb923c" stroke-width="2"/>',
        f'<polygon points="{rx+10.9*rs},{ry-(-2.4)*rs} {rx+4.8*rs},{ry-(-2.4)*rs} {rx+2.7*rs},{ry-(-0.3)*rs} {rx+2.7*rs},{ry} {rx+4.0*rs},{ry} {rx+4.0*rs},{ry-(-1.1)*rs} {rx+6.35*rs},{ry-(-1.1)*rs} {rx+6.35*rs},{ry} {rx+7.25*rs},{ry} {rx+7.25*rs},{ry-7.6*rs} {rx+9.5*rs},{ry-7.6*rs} {rx+9.5*rs},{ry-2.0*rs} {rx+11.7*rs},{ry-2.0*rs} {rx+11.7*rs},{ry-(-1.6)*rs}" fill="#fb923c" fill-opacity="0.35" stroke="#fb923c" stroke-width="2"/>',
        # P1 Hollow Body + Cone + 3.6 mm Plumb Neck section
        f'<polygon points="{rx-11.3*rs},{ry-2.05*rs} {rx-9.2*rs},{ry-2.05*rs} {rx-9.2*rs},{ry-7.65*rs} {rx-9.95*rs},{ry-8.4*rs} {rx-9.95*rs},{ry-18.2*rs} {rx-2.9*rs},{ry-26.8*rs} {rx-2.9*rs},{ry-31.0*rs} {rx-4.65*rs},{ry-31.0*rs} {rx-4.65*rs},{ry-27.4*rs} {rx-11.7*rs},{ry-18.2*rs} {rx-11.7*rs},{ry-2.45*rs}" fill="#38bdf8" fill-opacity="0.32" stroke="#38bdf8" stroke-width="2"/>',
        f'<polygon points="{rx+11.3*rs},{ry-2.05*rs} {rx+9.2*rs},{ry-2.05*rs} {rx+9.2*rs},{ry-7.65*rs} {rx+9.95*rs},{ry-8.4*rs} {rx+9.95*rs},{ry-18.2*rs} {rx+2.9*rs},{ry-26.8*rs} {rx+2.9*rs},{ry-31.0*rs} {rx+4.65*rs},{ry-31.0*rs} {rx+4.65*rs},{ry-27.4*rs} {rx+11.7*rs},{ry-18.2*rs} {rx+11.7*rs},{ry-2.45*rs}" fill="#38bdf8" fill-opacity="0.32" stroke="#38bdf8" stroke-width="2"/>',
        # INMP441 PCB + Polyfill + Cat5e + Zip Tie Stop
        f'<rect x="{rx-7.0*rs}" y="{ry-1.65*rs}" width="{14.0*rs}" height="{1.62*rs}" fill="#1e293b" stroke="#fbbf24" stroke-width="2"/>',
        f'<rect x="{rx-2.55*rs}" y="{ry-33.5*rs}" width="{5.1*rs}" height="{9.8*rs}" fill="#64748b" fill-opacity="0.7" stroke="#e2e8f0" stroke-width="1.5"/>',
        f'<rect x="{rx-4.4*rs}" y="{ry-26.0*rs}" width="{8.8*rs}" height="{2.3*rs}" rx="3" fill="#facc15" stroke="#ca8a04" stroke-width="1.5"/>',
        f'<text x="{rx}" y="{ry-24.5*rs}" text-anchor="middle" fill="#0f172a" font-size="10" font-weight="700">Zip-Tie Stop</text>',
        f'<text x="{rx}" y="{ry-13.5*rs}" text-anchor="middle" fill="#94a3b8" font-size="11">Empty Ø19.9 mm Barrel</text>',
        f'<text x="{rx}" y="{ry-12.1*rs}" text-anchor="middle" fill="#64748b" font-size="10">(Inline 47Ω + GND + Polyfill)</text>',
        # Callouts right side
        f'<text x="{rx + 5.2*rs + 8}" y="{ry - 29.2*rs}" fill="#34d399" font-size="11.5" font-weight="700">Ø5.80 × 3.6 mm Plumb Neck</text>',
        f'<text x="{rx + 11.7*rs + 10}" y="{ry - 14.5*rs}" fill="#38bdf8" font-size="12" font-weight="700">P1 Body (1.75 mm Wall)</text>',
        f'<text x="{rx + 11.7*rs + 10}" y="{ry - 5.2*rs}" fill="#fbbf24" font-size="11.5" font-weight="700">3.0 mm Pitch Threads</text>',
        f'<text x="{rx + 11.7*rs + 10}" y="{ry - 0.5*rs}" fill="#fb923c" font-size="12" font-weight="700">P2 Bezel (Seamless)</text>',
        f'<text x="{rx}" y="{ry + 2.4*rs + 22}" text-anchor="middle" fill="#fb923c" font-size="12" font-weight="700">45° Acoustic Bevel (Ø9.60 → Ø5.40 mm) + 0.25 mm Seal Lip</text>',
        '</svg>',
    ]

    svg_text = "\n".join(svg_lines)
    out_svg.write_text(svg_text, encoding="utf-8")
    cairosvg.svg2png(bytestring=svg_text.encode("utf-8"), write_to=str(out_png), scale=1.5)


# ---------------------------------------------------------------------------
# Main Entrypoint
# ---------------------------------------------------------------------------
def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--artifact-dir", type=str, default=None)
    args = parser.parse_args()

    project_root = Path(__file__).resolve().parent.parent
    models_dir = project_root / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    spec_md_path = project_root / "armory_ceiling_mic_drop_spec.md"

    p1, p2 = build_parts_mated()
    p1_print, p2_print = orient_for_print(p1, p2)

    verify_v3_brep(p1, p2, p1_print, p2_print, spec_md_path)

    # Export ONLY the 2 printable v3.0 STEPs flat at Z=0 into models/
    export_step(p1_print, str(models_dir / "armory_mic_drop_v3_body.step"))
    export_step(p2_print, str(models_dir / "armory_mic_drop_v3_bezel.step"))
    print(f"\nExported 2 v3.0 Z=0 STEP files to: {models_dir}")

    if args.artifact_dir:
        art = Path(args.artifact_dir)
        art.mkdir(parents=True, exist_ok=True)
        svg_path = art / "armory_mic_drop_v3_wiring_blueprint.svg"
        bp_png = art / "armory_mic_drop_v3_wiring_blueprint.png"
        ver_png = art / "armory_mic_drop_v3_verification.png"
        mech_png = art / "armory_mic_drop_v3_internal_mechanics.png"

        render_wiring_blueprint(svg_path, bp_png)
        render_verification_3d(p1, p2, ver_png)
        render_internal_mechanics(p1, p2, mech_png)
        print(f"Rendered Gate 5 visuals into: {art}")


if __name__ == "__main__":
    main()
