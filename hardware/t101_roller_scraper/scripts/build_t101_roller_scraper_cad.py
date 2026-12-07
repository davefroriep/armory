"""
build_t101_roller_scraper_cad.py
Parametric build123d CAD Generator & Gate 4 BRep Verifier for Dave Froriep's
Horizon T101 Treadmill Front (Ø46.0 mm) & Rear (Ø42.0 mm) Roller Scrapers (v1.1).

Design Highlights:
  - Compact 1" (26.00 mm) blade length for effortless reach inside tight roller/frame gaps.
  - 100% support-free Z=0 flat-bed orientation (DRC 29, 0 severe overhangs).
  - 90-deg roller-matched concave C-blade (R_in = 23.00 mm Front / 21.00 mm Rear)
    with 35-deg dual longitudinal chisel flanks + 45-deg leading axial chisel edge
    (0.80 mm non-marring 2-perimeter PETG scraping nose).
  - Ultra-low-profile (+10.0 mm radial) universal dual-orientation stick spine:
      * Twin 7.0 mm flat rails + central 120-deg V-groove (fits flat paint sticks or round dowels)
      * 1x centered transverse (X) 45-deg peaked zip-tie tunnel (stick parallel to roller)
      * 1x central vertical (Z) zip-tie channel (stick perpendicular/tangent to roller)
  - Individual pre-oriented component STEP files exported ONLY to models/.
"""

import math
import os
import sys
from dataclasses import dataclass

from build123d import (
    Align,
    Axis,
    Box,
    BuildLine,
    BuildPart,
    BuildSketch,
    Cylinder,
    Locations,
    Mode,
    Plane,
    Polygon,
    ThreePointArc,
    Line,
    Text,
    chamfer,
    export_step,
    extrude,
    import_step,
    make_face,
    revolve,
)

# Import Gate 4 BRep printability & overhang verifier directly from maker-qa-watchdog
WATCHDOG_SCRIPTS = r"C:\Users\davef\.gemini\config\skills\maker-qa-watchdog\scripts"
if WATCHDOG_SCRIPTS not in sys.path:
    sys.path.insert(0, WATCHDOG_SCRIPTS)
from verify_cad_kernel import check_fdm_printability_and_overhangs  # noqa: E402


@dataclass(frozen=True)
class ScraperConfig:
    name: str
    slug: str
    roller_od: float
    r_in: float
    label_right: str
    label_left: str
    rev: str = "v1.1"
    blade_h: float = 26.00
    blade_t: float = 4.20
    nose_t: float = 0.80
    arc_half_deg: float = 45.0
    full_t_half_deg: float = 33.0
    spine_w: float = 20.00
    spine_radial_h: float = 10.00   # Total radial thickness from R_in to back face
    vgroove_half_w: float = 3.00
    vgroove_depth: float = 1.20
    tie_y_inner_off: float = 4.20   # Radial offset from R_in to tunnel inner wall
    tie_y_depth: float = 2.60       # Radial slot depth (R_in+4.20 to R_in+6.80)
    tie_z_slot_w: float = 6.50      # Central Z-channel width in X
    tie_x_h: float = 6.50           # Transverse X-tunnel straight side height
    tie_x_z0: float = 5.20          # Single centered transverse X-tunnel bottom Z
    spine_ramp_z0: float = 18.00
    spine_ramp_z1: float = 25.50
    y_ramp_top_off: float = 2.50    # R_in + 2.50 -> exact 45-deg ramp over Z=[18.0, 25.5]
    label_z: float = 9.40
    elephant_chamfer: float = 0.80


FRONT_CFG = ScraperConfig(
    name="Horizon T101 Front Roller Scraper (Ø46.0 mm)",
    slug="t101_roller_scraper_front_46mm_v1_1",
    roller_od=46.00,
    r_in=23.00,
    label_right="46mm",
    label_left="v1.1",
)

REAR_CFG = ScraperConfig(
    name="Horizon T101 Rear Roller Scraper (Ø42.0 mm)",
    slug="t101_roller_scraper_rear_42mm_v1_1",
    roller_od=42.00,
    r_in=21.00,
    label_right="42mm",
    label_left="v1.1",
)


def _polar(r: float, deg_from_pos_y: float) -> tuple[float, float]:
    """Convert angle measured from +Y axis (CCW positive toward -X) to (X, Y)."""
    alpha = math.radians(90.0 + deg_from_pos_y)
    return (r * math.cos(alpha), r * math.sin(alpha))


def build_roller_scraper(cfg: ScraperConfig):
    """Build single watertight BRep solid resting flat at Z = 0.00 mm."""
    r_in = cfg.r_in
    r_out = r_in + cfg.blade_t
    r_nose = r_in + cfg.nose_t
    y_back = r_in + cfg.spine_radial_h

    # 1. Roller-matched concave C-blade extruded along Z in [0, blade_h]
    p_in_r = _polar(r_in, -cfg.arc_half_deg)
    p_in_mid = (0.0, r_in)
    p_in_l = _polar(r_in, +cfg.arc_half_deg)

    p_nose_r = _polar(r_nose, -cfg.arc_half_deg)
    p_nose_l = _polar(r_nose, +cfg.arc_half_deg)

    p_out_r = _polar(r_out, -cfg.full_t_half_deg)
    p_out_mid = (0.0, r_out)
    p_out_l = _polar(r_out, +cfg.full_t_half_deg)

    with BuildPart() as blade_bp:
        with BuildSketch(Plane.XY):
            with BuildLine():
                Line(p_in_r, p_nose_r)
                Line(p_nose_r, p_out_r)
                ThreePointArc(p_out_r, p_out_mid, p_out_l)
                Line(p_out_l, p_nose_l)
                Line(p_nose_l, p_in_l)
                ThreePointArc(p_in_l, p_in_mid, p_in_r)
            make_face()
        extrude(amount=cfg.blade_h)

        # 45-deg leading axial chisel bevel on blade top (Z in [56.60, 60.00])
        # Shaves outer face from r_out at Z=56.60 down to r_nose at Z=60.00
        z_bevel_bot = cfg.blade_h - (r_out - r_nose)
        with BuildSketch(Plane.XZ):
            Polygon(
                (r_nose, cfg.blade_h + 0.05),
                (r_out + 2.0, cfg.blade_h + 0.05),
                (r_out + 2.0, z_bevel_bot - 2.0),
                (r_out, z_bevel_bot),
                align=None,
            )
        revolve(axis=Axis.Z, revolution_arc=360.0, mode=Mode.SUBTRACT)

    blade = blade_bp.part

    # 2. Low-profile universal dual-orientation stick spine (+Y back)
    # Embedded into curved blade down to Y = r_in + 0.80 so X = ±10 flanks fuse cleanly
    y_spine_embed = r_in + 0.80
    y_ramp_top = r_in + cfg.y_ramp_top_off
    half_sw = 0.5 * cfg.spine_w

    with BuildPart() as spine_bp:
        # Side profile in YZ plane extruded symmetrically in X across [-half_sw, +half_sw]
        with BuildSketch(Plane.YZ):
            Polygon(
                (y_spine_embed, 0.0),
                (y_back, 0.0),
                (y_back, cfg.spine_ramp_z0),
                (y_ramp_top, cfg.spine_ramp_z1),
                (y_spine_embed, cfg.spine_ramp_z1),
                align=None,
            )
        extrude(amount=half_sw, both=True)

        # Shallow 120-deg centering V-groove along Z on +Y back face
        with BuildSketch(Plane.XY):
            Polygon(
                (-cfg.vgroove_half_w, y_back + 0.10),
                (0.0, y_back - cfg.vgroove_depth),
                (+cfg.vgroove_half_w, y_back + 0.10),
                align=None,
            )
        extrude(amount=cfg.blade_h + 1.0, mode=Mode.SUBTRACT)

        # Subtract 1x centered transverse (X) zip-tie tunnel with 45-deg peaked roof
        y_t0 = r_in + cfg.tie_y_inner_off
        y_t1 = y_t0 + cfg.tie_y_depth
        y_tmid = 0.5 * (y_t0 + y_t1)
        roof_rise = 0.5 * cfg.tie_y_depth  # 1.30 mm -> exact 45-deg roof overhang
        z0 = cfg.tie_x_z0
        z1 = z0 + cfg.tie_x_h
        z_peak = z1 + roof_rise
        with BuildSketch(Plane.YZ):
            Polygon(
                (y_t0, z0),
                (y_t1, z0),
                (y_t1, z1),
                (y_tmid, z_peak),
                (y_t0, z1),
                align=None,
            )
        extrude(amount=cfg.spine_w + 4.0, both=True, mode=Mode.SUBTRACT)

        # Subtract 1x central vertical (Z) zip-tie channel
        with BuildPart(mode=Mode.SUBTRACT):
            with Locations((0.0, y_tmid, 0.5 * cfg.blade_h)):
                Box(cfg.tie_z_slot_w, cfg.tie_y_depth, cfg.blade_h + 4.0)

        # Deboss legible ID labels (DRC 8) on twin flat +Y rails (solid 2.80mm backing behind text)
        # Outward normal = +Y; local X = +Z (reads bottom-to-top), local Y = +X
        z_label_center = cfg.label_z
        rail_x = 0.5 * (half_sw + cfg.vgroove_half_w)  # 6.50 mm centered on 7.0 mm rail
        txt_plane = Plane(origin=(0.0, y_back, 0.0), x_dir=(0.0, 0.0, 1.0), z_dir=(0.0, 1.0, 0.0))

        with BuildSketch(txt_plane):
            with Locations((z_label_center, +rail_x)):
                Text(cfg.label_right, font_size=4.6, align=(Align.CENTER, Align.CENTER))
            with Locations((z_label_center, -rail_x)):
                Text(cfg.label_left, font_size=4.6, align=(Align.CENTER, Align.CENTER))
        extrude(amount=-0.40, mode=Mode.SUBTRACT)

    # Fuse blade + spine and subtract central roller bore cylinder cleanly
    part = blade + spine_bp.part

    # Guarantee 0.000 mm^3 intrusion inside roller radius R_in
    roller_clear = Cylinder(
        radius=r_in,
        height=cfg.blade_h + 4.0,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).translate((0.0, 0.0, -2.0))
    part = part - roller_clear

    # 3. Anti-elephant-foot Z=0 outer perimeter chamfer (DRC 29) via clean 45-deg boolean cutters
    # (Avoids OCCT chamfer() fragility on acute 35-deg blade tips & V-groove vertices)
    with BuildPart() as ef_cut:
        # Outer C-blade arc chamfer (0.80 x 45 deg around r_out at Z=0)
        with BuildSketch(Plane.XZ):
            Polygon(
                (r_out - cfg.elephant_chamfer, -0.05),
                (r_out + 2.0, -0.05),
                (r_out + 2.0, cfg.elephant_chamfer + 2.0),
                (r_out, cfg.elephant_chamfer),
                (r_out - cfg.elephant_chamfer, 0.0),
                align=None,
            )
        revolve(axis=Axis.Z, revolution_arc=360.0)

        # Spine rear (+Y = y_back) chamfer
        with BuildSketch(Plane.YZ):
            Polygon(
                (y_back - cfg.elephant_chamfer, -0.05),
                (y_back + 2.0, -0.05),
                (y_back + 2.0, cfg.elephant_chamfer + 2.0),
                (y_back, cfg.elephant_chamfer),
                (y_back - cfg.elephant_chamfer, 0.0),
                align=None,
            )
        extrude(amount=half_sw + 2.0, both=True)

    part = part - ef_cut.part

    # Spine left & right side (X = ±half_sw) chamfers, strictly behind blade flanks
    y_side_start = math.sqrt(max(1.0, r_out * r_out - half_sw * half_sw)) - 0.2
    y_side_len = (y_back + 2.0) - y_side_start
    for sx in (-1.0, +1.0):
        with BuildPart() as side_ef:
            with BuildSketch(Plane.XZ):
                Polygon(
                    (sx * (half_sw - cfg.elephant_chamfer), -0.05),
                    (sx * (half_sw + 2.0), -0.05),
                    (sx * (half_sw + 2.0), cfg.elephant_chamfer + 2.0),
                    (sx * half_sw, cfg.elephant_chamfer),
                    (sx * (half_sw - cfg.elephant_chamfer), 0.0),
                    align=None,
                )
            extrude(amount=y_back + 2.0, both=True)
        side_mask = Box(
            half_sw + 6.0,
            y_side_len,
            cfg.elephant_chamfer + 4.0,
            align=(Align.CENTER, Align.MIN, Align.MIN),
        ).translate((sx * 0.5 * (half_sw + 6.0), y_side_start, -1.0))
        part = part - (side_ef.part & side_mask)

    return part


def _inter_vol(a, b) -> float:
    inter = a.intersect(b)
    return sum(s.volume for s in inter.solids()) if inter else 0.0


def verify_scraper(step_path: str, cfg: ScraperConfig):
    """Run full Gate 4 OpenCASCADE BRep & mock hardware clearance assertions on disk STEP."""
    part = import_step(step_path)
    solids = part.solids()
    assert len(solids) == 1, f"FAIL [{cfg.slug}]: Expected 1 solid, got {len(solids)}"
    assert part.is_valid, f"FAIL [{cfg.slug}]: Invalid BRep solid!"

    # DRC 29 Printability & Overhang Check
    check_fdm_printability_and_overhangs(part, cfg.slug)

    # 1. Zero intrusion into roller cylinder (R_in - 0.01 mm)
    mock_roller = Cylinder(
        radius=cfg.r_in - 0.01,
        height=cfg.blade_h + 10.0,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).translate((0.0, 0.0, -5.0))
    vr = _inter_vol(part, mock_roller)
    assert vr < 1e-4, f"FAIL [{cfg.slug}]: Intrudes into roller ({vr:.4f} mm^3)!"

    # 2. Full 90-deg arc conformity check (R_in + 0.05 mm probes across [-42, +42] deg at Z=5,13,21)
    probe_shell = Cylinder(
        radius=cfg.r_in + 0.15,
        height=cfg.blade_h - 4.0,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    ).translate((0.0, 0.0, 2.0))
    contact_vol = _inter_vol(part, probe_shell)
    assert contact_vol > 10.0, f"FAIL [{cfg.slug}]: Insufficient arc contact ({contact_vol:.2f} mm^3)!"
    for deg in (-42.0, -20.0, 0.0, 20.0, 42.0):
        px, py = _polar(cfg.r_in + 0.05, deg)
        for pz in (5.0, 13.0, 21.0):
            assert part.is_inside((px, py, pz)), (
                f"FAIL [{cfg.slug}]: Inner arc missing material at theta={deg} deg, Z={pz} mm!"
            )

    # 3. Zip-tie tunnel pass-through collision checks (transverse X tunnel + central Z channel)
    y_tmid = cfg.r_in + cfg.tie_y_inner_off + 0.5 * cfg.tie_y_depth
    zip_x = Box(cfg.spine_w + 10.0, 1.80, 5.00).translate((0.0, y_tmid, cfg.tie_x_z0 + 0.5 * cfg.tie_x_h))
    vx = _inter_vol(part, zip_x)
    assert vx < 1e-4, f"FAIL [{cfg.slug}]: Transverse zip-tie collides at Z={cfg.tie_x_z0} ({vx:.4f} mm^3)!"

    zip_z = Box(5.00, 1.80, cfg.blade_h + 10.0).translate((0.0, y_tmid, 0.5 * cfg.blade_h))
    vz = _inter_vol(part, zip_z)
    assert vz < 1e-4, f"FAIL [{cfg.slug}]: Vertical Z zip-tie collides ({vz:.4f} mm^3)!"

    # 4. Flat stick clearance check on +Y back face
    y_back = cfg.r_in + cfg.spine_radial_h
    stick = Box(38.0, 6.0, 180.0).translate((0.0, y_back + 3.01, 60.0))
    vs = _inter_vol(part, stick)
    assert vs < 1e-4, f"FAIL [{cfg.slug}]: Flat stick collides with spine ({vs:.4f} mm^3)!"

    bb = part.bounding_box()
    print(
        f"[PASS] Gate 4 BRep [{cfg.slug}]: valid=True, solids=1, "
        f"bbox=({bb.max.X - bb.min.X:.2f} x {bb.max.Y - bb.min.Y:.2f} x {bb.max.Z - bb.min.Z:.2f} mm), "
        f"vol={part.volume:.1f} mm^3, roller_intrusion=0.0000 mm^3, zip_ties=0.0000 mm^3."
    )


def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    project_dir = os.path.dirname(script_dir)
    models_dir = os.path.join(project_dir, "models")
    os.makedirs(models_dir, exist_ok=True)

    for cfg in (FRONT_CFG, REAR_CFG):
        part = build_roller_scraper(cfg)
        step_path = os.path.join(models_dir, f"{cfg.slug}.step")
        export_step(part, step_path)
        print(f"Exported: {step_path}")
        verify_scraper(step_path, cfg)


if __name__ == "__main__":
    main()
