"""Zero-color, phase-locked commercial rep counter v2 for Armory Fit & RackClip.

Replaces fragile single-ROI colored-clamp tracking and single-person pose
heuristics with two unified, physics-grounded engines:

1. **Dual-ROI Rigid-Body Equipment Tracker** (`extract_dual_roi_equipment_reps`):
   - Zero colored clamps, zero colored plates (`marker_mode="none"`).
   - Sequential 12 Hz Farneback optical flow on calibrated primary + opposite-end
     companion ROIs (`rack_barbell` L+R plates, `smith_bar` R+L rails/plates, or
     single stack ROI for `cable_stack` / `marcy_cable_stack`).
   - Rigid-body coherence (`v_dual = sign(v_A) * sqrt(|v_A * v_B|)` when both
     ends move vertically in lockstep, else `0`) eliminates single-side buddies,
     knees, and walk-ins by pure mechanics, while an automatic blind occlusion
     selector rescues spotter-blocked sets using the unoccluded side.
   - Zero-ringing Gaussian highpass drift removal (no Butterworth step overshoot,
     no 3.0s rolling-median pause sag).

2. **Multi-Person Track-Locked Biomechanical Pose-v3** (`extract_pose_v3_reps`):
   - Persistent multi-person track linker (`max_stale=2.8s`, `max_dist=0.22`)
     with station lifter-zone priors (disabled when `zero_roi=True`).
   - Scale-invariant (`rel * med_bh`) biomechanical channel router across
     Pull-Up, Decline Sit-Up, Chest Fly, Seated Cable Row, Rear Delt Fly,
     DB Shoulder Press, DB Lateral Raise, DB Curl (bilateral + hybrid +
     balanced anti-phase alternating), Cable Crunch, and Zero-ROI phone lifts.
   - Track-local channel extraction (handles long multi-minute DVR clips cleanly)
     and active-window lateral stability filtering.

Both engines share one strict phase-locked turnaround-peak rep counter
(`count_reps_phase_locked`) that cannot invert rep phase, cannot drop the final
half-rep, cannot split sets at mid-set breathers, and handles asymmetric Rep-1
cable-pin pulls without false rejection.
"""

from __future__ import annotations

import math
from pathlib import Path
import sys
from typing import Any, Sequence

import cv2
import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.signal import find_peaks, savgol_filter

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

try:
    from . import bar_tracker as bt
    from . import lift_detector as ld
    from . import pose_backends as pb
    from . import station_config as sc
except ImportError:
    import bar_tracker as bt  # type: ignore
    import lift_detector as ld  # type: ignore
    import pose_backends as pb  # type: ignore
    import station_config as sc  # type: ignore

# Companion opposite-end ROIs for Dual-ROI Rigid-Body Coherence (overridable in stations.json)
_DEFAULT_COMPANION_ROIS: dict[str, tuple[float, float, float, float]] = {
    "smith_bar": (0.02, 0.20, 0.28, 0.86),
    "rack_barbell": (0.50, 0.25, 0.72, 0.82),
}

_POSE_PREFERRED_EXERCISES = (
    "chest-fly",
    "chest fly",
    "pec-deck",
    "pec deck",
    "cable-crunch",
    "cable crunch",
    "sit-up",
    "sit up",
    "situp",
    "c-mwvgpumaysu",
)


def should_prefer_pose_v3(camera: str = "", ex_id: str = "", ex_name: str = "") -> bool:
    """True for hard-cam lifts where pose kinematics cleanly beat occluded equipment ROIs."""
    cam_low = (camera or "").strip().lower()
    ex_low = f"{ex_id} {ex_name}".strip().lower()
    if any(k in ex_low for k in _POSE_PREFERRED_EXERCISES):
        return True
    # Rack Cam cable_stack is directly behind the seated lifter on Seated Cable Row
    # (Smith Cam Seated Cable Row uses unoccluded marcy_cable_stack equipment flow instead!)
    if ("rack" in cam_low or not cam_low) and ("seated-cable-row" in ex_low or "seated cable row" in ex_low or ("cable" in ex_low and "row" in ex_low)):
        return True
    return False


def expected_start_polarity(ex_id: str = "", ex_name: str = "", station: str = "") -> str:
    """Verified physical start polarity (`'min'` = top-start in image Y, `'max'` = bottom-start)."""
    ex = f"{ex_id} {ex_name}".strip().lower()
    st = (station or "").strip().lower()
    if st == "chest_fly_cam":
        return "min"
    if "cable" in st:
        # Weight stack rests at bottom (large y = max), lifts UP on concentric (min), returns to max
        return "max"
    if any(k in ex for k in ("romanian", "rdl", "stiff")):
        return "min"
    # Standing calf raise: unrack tall on calf block (min) -> drop heels into stretch (max) -> press up (min)
    if "calf" in ex:
        return "min"
    if any(k in ex for k in ("deadlift", "row", "pull-up", "pull up", "pullup", "chin-up", "chin up", "curl")):
        return "max"
    return "min"


def integrate_zero_ringing(
    vel: np.ndarray,
    fps: float,
    *,
    smooth_sec: float = 0.12,
    baseline_sec: float = 4.0,
) -> np.ndarray:
    """Integrate directional velocity with strictly-positive Gaussian highpass (zero step ringing or pause sag)."""
    v = np.asarray(vel, dtype=np.float64)
    n = len(v)
    if n < 6:
        return np.cumsum(v)
    y = np.cumsum(v)
    sig_sm = max(1.0, float(fps) * smooth_sec)
    sig_base = max(4.0, float(fps) * baseline_sec)
    sm = gaussian_filter1d(y, sigma=sig_sm)
    base = gaussian_filter1d(sm, sigma=sig_base)
    return sm - base


def count_reps_phase_locked(
    sig: np.ndarray,
    times: np.ndarray,
    *,
    start_pol: str = "min",
    min_half_sec: float = 0.26,
    min_stroke: float = 6.0,
    edge_setup_ratio: float = 0.62,
    adapt_frac: float = 0.48,
    ref_percentile: float = 72.0,
    prune_huge_edge_spikes: bool = True,
) -> tuple[list[tuple[int, int, int]], dict[str, Any]]:
    """Strict turnaround-peak + enclosing-trough rep counter returning `(start_i, turn_i, end_i)` triplets.

    Guarantees:
    - Phase polarity is locked (`start_pol == 'min'` -> turnaround is MAX; `'max'` -> turnaround is MIN).
    - Robust 3rd-largest non-outlier prominence resists both stand-up spikes and noise ripples.
    - Asymmetric edge strokes (e.g., pulling 110 px off resting cable pins on Rep 1) are never rejected
      as long as `min(a_in, a_out)` meets the working-stroke floor.
    - Cluster-aware orphan pruning drops isolated 1-2 rep pre/post walk-in blips while keeping
      multi-rep unilateral L+R halves and mid-set breathers intact.
    """
    n = len(sig)
    if n < 10 or len(times) != n:
        return [], {"reason": "too_short"}
    dur = float(times[-1] - times[0])
    if dur <= 0.4:
        return [], {"reason": "too_short"}
    eff_fps = float(n - 1) / dur

    work = np.asarray(sig, dtype=np.float64) if start_pol == "min" else (-np.asarray(sig, dtype=np.float64))
    span = float(np.percentile(work, 99) - np.percentile(work, 1))
    if not math.isfinite(span) or span < min_stroke:
        return [], {"reason": "low_span", "span": round(span, 3) if math.isfinite(span) else 0.0}

    min_dist = max(2, int(round(eff_fps * (min_half_sec * 1.80))))
    p1_prom = max(1e-6, min_stroke * 0.60)
    peaks1, props1 = find_peaks(work, prominence=p1_prom, distance=min_dist)
    if len(peaks1) == 0:
        return [], {"reason": "no_peaks", "span": round(span, 3)}

    # Robust working-rep prominence: strip 1-2 extreme stand-up spikes (>2.2x 3rd peak), then take ref_percentile
    # (avoids 93rd-percentile over-thresholding on 20-30 rep sets while resisting low noise tails!)
    p_desc = np.sort(np.asarray(props1["prominences"], dtype=np.float64))[::-1]
    while len(p_desc) >= 4 and p_desc[0] > 2.2 * p_desc[2]:
        p_desc = p_desc[1:]
    ref_prom = float(np.percentile(p_desc, ref_percentile)) if len(p_desc) >= 3 else float(np.max(p_desc))
    adapt_prom = max(min_stroke * 0.85, adapt_frac * ref_prom)

    peaks, _ = find_peaks(work, prominence=adapt_prom, distance=min_dist)
    if len(peaks) == 0:
        return [], {"reason": "no_adapt_peaks", "ref_prom": round(ref_prom, 3)}

    def _best_trough(lo: int, hi: int, prefer_right: bool) -> int:
        lo = max(0, min(n - 1, lo))
        hi = max(lo, min(n - 1, hi))
        seg = work[lo : hi + 1]
        if len(seg) <= 1:
            return lo
        mn, mx = float(np.min(seg)), float(np.max(seg))
        near = np.where(seg <= mn + 0.08 * max(1e-6, mx - mn))[0]
        if len(near) == 0:
            return lo + int(np.argmin(seg))
        return lo + int(near[-1] if prefer_right else near[0])

    med_cycle = float(np.median(np.diff(times[peaks]))) if len(peaks) >= 2 else 2.5
    outer_win = max(2.2, min(5.8, 1.40 * med_cycle))

    bounds = [0] * (len(peaks) + 1)
    lo0 = int(np.searchsorted(times, max(float(times[0]), float(times[peaks[0]]) - outer_win)))
    bounds[0] = _best_trough(lo0, int(peaks[0]), prefer_right=True)
    for k in range(len(peaks) - 1):
        p_a, p_b = int(peaks[k]), int(peaks[k + 1])
        bounds[k + 1] = p_a + int(np.argmin(work[p_a : p_b + 1]))
    hi_last = min(
        n - 1,
        max(int(peaks[-1]), int(np.searchsorted(times, min(float(times[-1]), float(times[peaks[-1]]) + outer_win)))),
    )
    bounds[-1] = _best_trough(int(peaks[-1]), hi_last, prefer_right=False)

    raw_reps: list[tuple[int, int, int, float, float, float, float]] = []
    for k, pk in enumerate(peaks):
        i0, im, i1 = bounds[k], int(pk), bounds[k + 1]
        a_in = float(work[im] - work[i0])
        a_out = float(work[im] - work[i1])
        dt_in = float(times[im] - times[i0])
        dt_out = float(times[i1] - times[im])
        raw_reps.append((i0, im, i1, a_in, a_out, dt_in, dt_out))

    core = raw_reps[1:-1] if len(raw_reps) >= 4 else raw_reps
    med_amp = float(np.median([min(r[3], r[4]) for r in core]))

    # Keep every rep whose BOTH halves reach >= 45% of working stroke (never penalizing large pin-pull edges!)
    min_floor = max(min_stroke * 0.65, 0.45 * med_amp)
    kept = [r for r in raw_reps if min(r[3], r[4]) >= min_floor and r[5] >= 0.16 and r[6] >= 0.16]
    if not kept:
        return [], {"reason": "all_pruned", "med_amp": round(med_amp, 3)}

    # Cluster-aware orphan pruning: discard isolated 1-2 rep pre/post walk-in blips separated by >2.5x cadence,
    # while keeping substantial sibling clusters (>=4 reps, e.g. unilateral Bulgarian Split Squat Side B!)
    if len(kept) >= 4:
        pk_ts = [float(times[r[1]]) for r in kept]
        med_c = float(np.median(np.diff(pk_ts)))
        gap_thr = max(4.8, 2.5 * med_c)
        clusters: list[list[tuple[int, int, int, float, float, float, float]]] = [[kept[0]]]
        for j in range(1, len(kept)):
            if (pk_ts[j] - pk_ts[j - 1]) > gap_thr:
                clusters.append([kept[j]])
            else:
                clusters[-1].append(kept[j])
        if len(clusters) > 1:
            max_len = max(len(c) for c in clusters)
            kept_c = [r for c in clusters if len(c) == max_len or len(c) >= 4 for r in c]
            kept = kept_c if kept_c else max(clusters, key=len)

    # Edge asymmetric setup-ramp & stand-up spike pruning (e.g., pec-deck handle grab, post-set stand-up)
    if len(kept) >= 4:
        med_c2 = float(np.median([min(r[3], r[4]) for r in kept[1:-1]]))
        while len(kept) >= 4:
            _, _, _, a_in, a_out, _dt_in, _dt_out = kept[0]
            huge_spike = prune_huge_edge_spikes and (a_in > 2.4 * med_c2 and a_out > 1.8 * med_c2)
            if (a_in < edge_setup_ratio * med_c2 and a_out >= 0.82 * med_c2) or huge_spike:
                kept = kept[1:]
            else:
                break
        while len(kept) >= 4:
            _, _, _, a_in, a_out, _dt_in, dt_out = kept[-1]
            huge_spike = prune_huge_edge_spikes and (a_in > 2.4 * med_c2 and a_out > 1.8 * med_c2)
            if (a_out < 0.55 * med_c2 and a_in >= 0.82 * med_c2 and dt_out < 0.45) or huge_spike:
                kept = kept[:-1]
            else:
                break

    amps_final = [min(r[3], r[4]) for r in kept]
    dts_final = np.diff([float(times[r[1]]) for r in kept]) if len(kept) >= 2 else np.array([0.0])
    cv_amp = float(np.std(amps_final) / max(1e-6, float(np.mean(amps_final)))) if len(amps_final) >= 2 else 0.0
    cv_dt = float(np.std(dts_final) / max(1e-6, float(np.mean(dts_final)))) if len(dts_final) >= 2 else 0.0

    return [(r[0], r[1], r[2]) for r in kept], {
        "n_p1": len(peaks1),
        "n_p2": len(peaks),
        "ref_prom": round(ref_prom, 3),
        "med_amp": round(float(np.median(amps_final)), 3),
        "span": round(span, 3),
        "cv_amp": round(cv_amp, 3),
        "cv_dt": round(cv_dt, 3),
    }


def triplets_to_extrema(
    triplets: Sequence[tuple[int, int, int]],
    sig: np.ndarray,
    *,
    start_pol: str = "min",
) -> list[tuple[int, float, str]]:
    """Convert `(start_i, turn_i, end_i)` triplets into canonical alternating extrema for `clip_analytics`."""
    if not triplets:
        return []
    k0 = "min" if start_pol == "min" else "max"
    km = "max" if start_pol == "min" else "min"
    out: list[tuple[int, float, str]] = []
    for idx, (i0, im, i1) in enumerate(triplets):
        if idx == 0:
            out.append((int(i0), float(sig[i0]), k0))
        else:
            # Update shared boundary only if distinct; adjacent reps normally share end==next_start
            if out[-1][0] != int(i0):
                # Keep seamless alternating chain by bridging via the midpoint/shared trough
                out[-1] = (int(i0), float(sig[i0]), k0)
        out.append((int(im), float(sig[im]), km))
        out.append((int(i1), float(sig[i1]), k0))
    return out


# ---------------------------------------------------------------------------
# Engine 1: Zero-Color Dual-ROI Rigid-Body Equipment Tracker
# ---------------------------------------------------------------------------

def _calc_roi_flow_vel(
    prev_gray: np.ndarray,
    cur_gray: np.ndarray,
    roi_w: int,
    roi_h: int,
    *,
    axis: str = "y",
    mag_thresh: float = 0.32,
) -> float:
    flow = cv2.calcOpticalFlowFarneback(
        prev_gray,
        cur_gray,
        None,
        pyr_scale=0.5,
        levels=2,
        winsize=11,
        iterations=2,
        poly_n=5,
        poly_sigma=1.1,
        flags=0,
    )
    fx = flow[..., 0]
    fy = flow[..., 1]
    mag = np.hypot(fx, fy)
    active = mag >= mag_thresh
    min_px = max(8, int(0.008 * roi_w * roi_h))
    if int(active.sum()) < min_px:
        return 0.0
    use_x = axis == "x"
    ap = fx[active] if use_x else fy[active]
    ao = fy[active] if use_x else fx[active]
    mean_ap = float(np.mean(np.abs(ap)))
    mean_ao = float(np.mean(np.abs(ao)))
    dom = mean_ap / (mean_ap + mean_ao + 1e-6)
    v_med = float(np.clip(np.nan_to_num(np.median(ap), nan=0.0, posinf=25.0, neginf=-25.0), -25.0, 25.0))
    if dom < 0.44:
        v_med *= 0.15
    return v_med


def _extract_dual_flow_signals(
    video_path: Path,
    roi_a: tuple[float, float, float, float],
    roi_b: tuple[float, float, float, float] | None,
    *,
    axis: str = "y",
    target_hz: float = 12.0,
    target_w: int = 72,
) -> dict[str, Any] | None:
    """Single sequential decode pass at ~12 Hz extracting zero-color Farneback velocity for 1 or 2 ROIs."""
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return None
    try:
        fps_nat = float(cap.get(cv2.CAP_PROP_FPS) or 24.0)
        if fps_nat <= 1.0 or fps_nat > 120.0:
            fps_nat = 24.0
        fw = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        fh = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        nf_est = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if fw < 32 or fh < 32:
            return None
        dur_est = (nf_est / fps_nat) if nf_est > 0 else 0.0

        ga = bt._compute_roi_geometry(fw, fh, roi_a, target_w=target_w)
        gb = bt._compute_roi_geometry(fw, fh, roi_b, target_w=target_w) if roi_b is not None else None
        step = max(1, int(round(fps_nat / max(4.0, target_hz))))
        mag_thr = 0.32 * (float(target_w) / 72.0)

        prev_a: np.ndarray | None = None
        prev_b: np.ndarray | None = None
        times: list[float] = []
        va: list[float] = []
        vb: list[float] = []
        fi = 0
        while True:
            if not cap.grab():
                break
            if fi % step == 0:
                ok, fr = cap.retrieve()
                if not ok or fr is None:
                    break
                xa0, ya0, xa1, ya1, _, _, rwa, rha = ga
                cur_a = cv2.GaussianBlur(
                    cv2.cvtColor(cv2.resize(fr[ya0:ya1, xa0:xa1], (rwa, rha), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY),
                    (3, 3),
                    0,
                )
                cur_b = None
                if gb is not None:
                    xb0, yb0, xb1, yb1, _, _, rwb, rhb = gb
                    cur_b = cv2.GaussianBlur(
                        cv2.cvtColor(cv2.resize(fr[yb0:yb1, xb0:xb1], (rwb, rhb), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY),
                        (3, 3),
                        0,
                    )
                times.append(fi / fps_nat)
                if prev_a is None:
                    va.append(0.0)
                    if gb is not None:
                        vb.append(0.0)
                else:
                    va.append(_calc_roi_flow_vel(prev_a, cur_a, rwa, rha, axis=axis, mag_thresh=mag_thr))
                    if gb is not None and prev_b is not None and cur_b is not None:
                        vb.append(_calc_roi_flow_vel(prev_b, cur_b, gb[6], gb[7], axis=axis, mag_thresh=mag_thr))
                prev_a = cur_a
                prev_b = cur_b
            fi += 1
    finally:
        cap.release()

    n = len(times)
    if n < 12:
        return None
    times_arr = np.asarray(times, dtype=np.float64)
    if dur_est > 1.0 and abs(float(times_arr[-1]) - dur_est) > max(1.5, 0.08 * dur_est):
        times_arr = np.linspace(0.0, float(dur_est), n, dtype=np.float64)
    eff_fps = float(n - 1) / max(0.5, float(times_arr[-1] - times_arr[0]))

    va_arr = np.asarray(va, dtype=np.float64)
    vb_arr = np.asarray(vb, dtype=np.float64) if (gb is not None and len(vb) == n) else None
    v_dual = None
    if vb_arr is not None:
        same_sign = (va_arr * vb_arr) > 0.0
        v_dual = np.where(same_sign, np.sign(va_arr) * np.sqrt(np.abs(va_arr * vb_arr)), 0.0)

    return {
        "times": times_arr,
        "eff_fps": eff_fps,
        "roi_a": roi_a,
        "roi_b": roi_b,
        "roi_w_a": ga[6],
        "roi_h_a": ga[7],
        "roi_w_b": gb[6] if gb is not None else 0,
        "roi_h_b": gb[7] if gb is not None else 0,
        "va": va_arr,
        "vb": vb_arr,
        "v_dual": v_dual,
    }


def extract_dual_roi_equipment_reps(
    video_path: Path,
    station: str,
    *,
    ex_id: str,
    ex_name: str,
    logged_reps: float | None,
    is_unilat: bool,
    clip_dur: float,
    stations_path: str | Path | None = None,
    out_artifacts: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], str, float]:
    """Zero-color Dual-ROI Rigid-Body equipment rep kinematics extractor."""
    import clip_analytics as ca

    rois_map = sc.get_station_rois(stations_path)
    fb_map = sc.get_station_fallback_rois(stations_path)
    roi_a = rois_map.get(station) or rois_map.get("rack_barbell") or sc.DEFAULT_STATION_ROIS["rack_barbell"]

    # Companion opposite-end ROI ONLY for rigid 2-sided bars (Smith bar, Power rack barbell)
    roi_b: tuple[float, float, float, float] | None = None
    if station in ("smith_bar", "rack_barbell"):
        roi_b = fb_map.get(station) or _DEFAULT_COMPANION_ROIS.get(station)

    axis = bt._station_axis(station, roi_a, None)
    pol = expected_start_polarity(ex_id, ex_name, station)
    grav_y = station in ca._FIXED_GRAVITY_STATIONS

    raw = _extract_dual_flow_signals(Path(video_path), roi_a, roi_b, axis=axis, target_hz=12.0, target_w=72)
    if raw is None:
        return [], "", 0.0

    times = raw["times"]
    eff_fps = float(raw["eff_fps"])
    min_st = 9.0 if "cable" in station else (5.5 if station == "smith_bar" else 6.0)
    is_calf = "calf" in f"{ex_id} {ex_name}".lower()
    min_half = 0.22 if is_calf else 0.26

    # Build candidate signals: rigid_dual (primary clutter-free), sideB, sideA
    cands: list[dict[str, Any]] = []
    cand_defs: list[tuple[str, np.ndarray | None, tuple[float, float, float, float], int, int, float]] = []
    if raw["v_dual"] is not None:
        cand_defs.append(("dual", raw["v_dual"], roi_a, raw["roi_w_a"], raw["roi_h_a"], 1.15))
    if raw["vb"] is not None and roi_b is not None:
        # On Smith Cam, Left plate (sideB) is foreground with zero knees/buddies
        w_b = 1.08 if station == "smith_bar" else 1.00
        cand_defs.append(("sideB", raw["vb"], roi_b, raw["roi_w_b"], raw["roi_h_b"], w_b))
    cand_defs.append(("sideA", raw["va"], roi_a, raw["roi_w_a"], raw["roi_h_a"], 1.00))

    for label, vel_arr, use_roi, rw, rh, prior_w in cand_defs:
        if vel_arr is None:
            continue
        sig = integrate_zero_ringing(vel_arr, eff_fps, smooth_sec=0.12, baseline_sec=4.0)
        trips, info = count_reps_phase_locked(
            sig,
            times,
            start_pol=pol,
            min_half_sec=min_half,
            min_stroke=min_st,
            edge_setup_ratio=0.55,
            adapt_frac=0.45,
            ref_percentile=65.0,
            prune_huge_edge_spikes=False,
        )
        if not trips:
            continue
        ext = triplets_to_extrema(trips, sig, start_pol=pol)
        reps = ca._extrema_to_kinematic_reps(
            ext,
            sig,
            times,
            ex_id=ex_id,
            ex_name=ex_name,
            gravity_vertical_y=grav_y,
            clip_dur_sec=clip_dur,
        )
        if not reps:
            continue
        # Reject physically impossible micro-jitter on compound barbell/Smith lifts
        if station in ("rack_barbell", "smith_bar") and not is_calf and len(reps) >= 4:
            med_up = float(np.median([float(r.get("upSec") or 0.0) for r in reps]))
            med_dn = float(np.median([float(r.get("downSec") or 0.0) for r in reps]))
            if (0.0 < med_up < 0.28) or (0.0 < med_dn < 0.28):
                continue

        span_t = float(reps[-1]["endSec"]) - float(reps[0]["startSec"])
        cv_amp = float(info.get("cv_amp") or 0.5)
        cv_dt = float(info.get("cv_dt") or 0.5)
        med_amp = float(info.get("med_amp") or 0.0)
        # Quality score rewards low amplitude & cadence variance, strong stroke, and prior rigid-body coherence
        cons = 1.0 / (1.0 + 1.8 * cv_amp + 0.9 * cv_dt)
        snr = min(3.5, med_amp / max(1.0, min_st))
        q = prior_w * cons * (0.6 + 0.4 * snr / 3.5) * (1.0 if len(reps) >= 3 else 0.70)
        cands.append({
            "label": label,
            "reps": reps,
            "sig": sig,
            "roi": use_roi,
            "rw": rw,
            "rh": rh,
            "span_t": span_t,
            "cv_amp": cv_amp,
            "cv_dt": cv_dt,
            "med_amp": med_amp,
            "quality": q,
        })

    if not cands:
        return [], "", 0.0

    # Blind selection: start with rigid_dual if available, else highest quality
    by_lbl = {c["label"]: c for c in cands}
    chosen = by_lbl.get("dual") or max(cands, key=lambda c: c["quality"])

    # Blind Occlusion / Clutter Rescue:
    # 1) Spotter blocking one side (e.g. d67a7a Bench: 7 vs 5, +42% span): require >=2 more reps & >=30% longer
    #    active span with clean cv_amp <= 0.18 so single unrack wiggles (+1 rep) never override rigid_dual!
    if chosen["label"] == "dual":
        for side_k in ("sideB", "sideA"):
            scand = by_lbl.get(side_k)
            if scand is None:
                continue
            if (
                scand["span_t"] >= chosen["span_t"] * 1.30
                and len(scand["reps"]) >= len(chosen["reps"]) + 2
                and scand["cv_amp"] <= 0.18
                and scand["med_amp"] >= min_st * 1.35
            ):
                chosen = scand
                break
        # 2) Smith Cam: if foreground Left plate (`sideB`) differs from `dual` by 1 rep and has strictly tighter
        #    amplitude & cadence consistency (`cv_amp + cv_dt` lower by >=0.04, e.g. 40904d calf raise unrack),
        #    prefer the cleaner foreground rail!
        if chosen["label"] == "dual" and station == "smith_bar" and "sideB" in by_lbl:
            sb = by_lbl["sideB"]
            if (
                abs(len(sb["reps"]) - len(chosen["reps"])) == 1
                and (sb["cv_amp"] + sb["cv_dt"]) <= (chosen["cv_amp"] + chosen["cv_dt"]) - 0.04
                and sb["med_amp"] >= min_st * 1.25
            ):
                chosen = sb

    # Gentle logged-reps tie-breaker STRICTLY among real observed high-quality candidates (never fabricating peaks!)
    targets = ld._target_rep_candidates(logged_reps, is_unilateral=is_unilat) if (logged_reps is not None and logged_reps >= 2) else []
    if targets and len(cands) > 1:
        def _t_err(c: dict[str, Any]) -> float:
            return float(min(abs(len(c["reps"]) - t) for t in targets))

        cur_err = _t_err(chosen)
        if cur_err >= 1.0:
            clean_alts = [
                c for c in cands
                if c["cv_amp"] <= 0.28 and c["med_amp"] >= min_st * 1.10 and _t_err(c) < cur_err
            ]
            if clean_alts:
                chosen = min(clean_alts, key=lambda c: (_t_err(c), -c["quality"]))

    if out_artifacts is not None:
        out_artifacts["bar_track"] = {
            "station": station,
            "roiNorm": chosen["roi"],
            "roiW": chosen["rw"],
            "roiH": chosen["rh"],
            "axis": axis,
            "times": times,
            "yDetrend": chosen["sig"],
            "markerUsed": False,
        }

    conf = round(max(0.55, min(0.98, 0.94 - 0.35 * chosen["cv_amp"] - 0.15 * chosen["cv_dt"])), 3)
    if targets:
        best_err = min(abs(len(chosen["reps"]) - t) for t in targets)
        conf = round(max(0.45, min(0.99, 0.96 - 0.10 * best_err)), 3)

    return chosen["reps"], f"bar_tracker:{station}", conf


# ---------------------------------------------------------------------------
# Engine 2: Multi-Person Track-Locked Biomechanical Pose-v3
# ---------------------------------------------------------------------------

def _angle_deg(a: np.ndarray, b: np.ndarray, c: np.ndarray) -> float:
    ba = a - b
    bc = c - b
    na = float(np.linalg.norm(ba))
    nc = float(np.linalg.norm(bc))
    if na < 1e-4 or nc < 1e-4:
        return 0.0
    cosv = max(-1.0, min(1.0, float(np.dot(ba, bc) / (na * nc))))
    return math.degrees(math.acos(cosv))


def _resolve_pose_v3_backend_spec(zero_roi: bool = False) -> str:
    """Resolve pose backend (`yolo11m-pose` on hard cams, honoring `ARMORY_POSE_BACKEND` if explicitly set)."""
    env_spec = __import__("os").environ.get("ARMORY_POSE_BACKEND", "").strip()
    if env_spec:
        return env_spec
    if zero_roi:
        return pb.normalize_backend_name(None)
    # Prefer yolo11m-pose for high keypoint accuracy on GTX 1650; fall back to yolo11n-pose if weights absent
    spec_m = pb.resolve_backend_spec("yolo11m-pose")
    if Path(str(spec_m.get("path") or "")).is_file():
        return "yolo11m-pose"
    return "yolo11n-pose"


def _extract_multi_person_tracks(
    video_path: Path,
    *,
    sample_fps: float = 6.0,
    imgsz: int = 480,
    zero_roi: bool = False,
    out_pose_frames: list[Any] | None = None,
) -> tuple[list[dict[str, Any]], np.ndarray, int, int]:
    """Decode sampled frames, run batched CUDA pose backend, and link persistent multi-person tracks."""
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return [], np.array([], dtype=np.float64), 0, 0
    frames: list[np.ndarray] = []
    times: list[float] = []
    fw = fh = 0
    try:
        fps_nat = float(cap.get(cv2.CAP_PROP_FPS) or 24.0)
        if fps_nat <= 1.0 or fps_nat > 120.0:
            fps_nat = 24.0
        fw = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        fh = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        step = max(1, int(round(fps_nat / max(2.0, sample_fps))))
        fi = 0
        while True:
            if not cap.grab():
                break
            if fi % step == 0:
                ok, fr = cap.retrieve()
                if ok and fr is not None:
                    frames.append(fr)
                    times.append(fi / fps_nat)
            fi += 1
    finally:
        cap.release()

    if len(frames) < 8 or fw < 32 or fh < 32:
        return [], np.array([], dtype=np.float64), fw, fh

    tl_model = ld.get_thread_pose_model() if zero_roi else None
    if tl_model is not None:
        model = tl_model
        dev = "cuda:0" if "cuda" in str(getattr(model, "provider", "")).lower() else pb._resolve_torch_device(None)
    else:
        spec = _resolve_pose_v3_backend_spec(zero_roi=zero_roi)
        dev = pb._resolve_torch_device(None)
        model = pb.get_pose_backend(spec, device=dev)
    preds = pb.predict_pose_chunked(model, frames, device=dev, imgsz=imgsz, half=False, verbose=False)

    times_arr = np.asarray(times, dtype=np.float64)
    eff_fps = float(len(times_arr) - 1) / max(0.5, float(times_arr[-1] - times_arr[0]))
    max_stale = max(8, int(round(eff_fps * 2.8)))
    tracks: list[dict[str, Any]] = []

    for fi, res in enumerate(preds):
        if res.keypoints is None or len(res.keypoints.xy) == 0:
            continue
        kxy = res.keypoints.xy.cpu().numpy()
        kcf = res.keypoints.conf.cpu().numpy() if res.keypoints.conf is not None else np.ones(kxy.shape[:2], dtype=np.float32)
        bx_all = res.boxes.xyxy.cpu().numpy() if res.boxes is not None else None
        bc_all = res.boxes.conf.cpu().numpy() if (res.boxes is not None and getattr(res.boxes, "conf", None) is not None) else np.ones(len(kxy), dtype=np.float32)

        dets: list[dict[str, Any]] = []
        for idx in range(len(kxy)):
            if float(bc_all[idx]) < 0.26:
                continue
            kp = kxy[idx]
            cf = kcf[idx]
            if bx_all is not None and idx < len(bx_all):
                x0, y0, x1, y1 = [float(v) for v in bx_all[idx]]
                cx = 0.5 * (x0 + x1) / fw
                cy = 0.5 * (y0 + y1) / fh
                bw = max(1.0, x1 - x0) / fw
                bh = max(1.0, y1 - y0) / fh
            else:
                vis = cf > 0.25
                if not np.any(vis):
                    continue
                xs = kp[vis, 0] / fw
                ys = kp[vis, 1] / fh
                cx, cy = float(np.mean(xs)), float(np.mean(ys))
                bw, bh = float(np.ptp(xs)), float(np.ptp(ys))
            kp_n = np.stack([kp[:, 0] / float(fw), kp[:, 1] / float(fh)], axis=-1).astype(np.float32)
            dets.append({"cx": cx, "cy": cy, "bw": bw, "bh": bh, "kp": kp_n, "cf": cf.astype(np.float32)})

        used: set[int] = set()
        active = [tr for tr in tracks if fi - tr["last_fi"] <= max_stale]
        active.sort(key=lambda tr: len(tr["frames"]), reverse=True)
        for tr in active:
            lcx, lcy, lbh = tr["last_cx"], tr["last_cy"], tr["last_bh"]
            best_di = -1
            best_d = 0.22
            for di, det in enumerate(dets):
                if di in used:
                    continue
                dist = math.hypot(det["cx"] - lcx, det["cy"] - lcy) + 0.25 * abs(det["bh"] - lbh)
                if dist < best_d:
                    best_d = dist
                    best_di = di
            if best_di >= 0:
                used.add(best_di)
                det = dets[best_di]
                tr["frames"][fi] = det
                tr["last_fi"] = fi
                tr["last_cx"] = det["cx"]
                tr["last_cy"] = det["cy"]
                tr["last_bh"] = det["bh"]
        for di, det in enumerate(dets):
            if di not in used:
                tracks.append({
                    "frames": {fi: det},
                    "last_fi": fi,
                    "last_cx": det["cx"],
                    "last_cy": det["cy"],
                    "last_bh": det["bh"],
                })

    return tracks, times_arr, fw, fh


def _track_to_pose_frames(track: dict[str, Any], times: np.ndarray, fw: int, fh: int) -> list[Any]:
    """Build `lift_detector.PoseFrame`-compatible sequence from the winning track for `barPath` export."""
    out: list[Any] = []
    frames_map: dict[int, dict[str, Any]] = track["frames"]
    for fi in range(len(times)):
        t = float(times[fi])
        det = frames_map.get(fi)
        if det is None:
            out.append(ld.PoseFrame(t=t, present=False, frame_w=fw, frame_h=fh))
            continue
        kp = det["kp"]
        cf = det["cf"]

        def _mid(i: int, j: int) -> tuple[float, float, float]:
            ok_i = float(cf[i]) > 0.20 and float(kp[i, 0]) > 0.001
            ok_j = float(cf[j]) > 0.20 and float(kp[j, 0]) > 0.001
            if ok_i and ok_j:
                return float(0.5 * (kp[i, 0] + kp[j, 0])), float(0.5 * (kp[i, 1] + kp[j, 1])), float(0.5 * (cf[i] + cf[j]))
            if ok_i:
                return float(kp[i, 0]), float(kp[i, 1]), float(cf[i])
            if ok_j:
                return float(kp[j, 0]), float(kp[j, 1]), float(cf[j])
            return 0.0, 0.0, 0.0

        sx, sy, _sc = _mid(5, 6)
        hx, hy, hc = _mid(11, 12)
        wx, wy, wc = _mid(9, 10)

        def _ok_j(j: int) -> bool:
            return float(cf[j]) >= 0.25 and float(kp[j, 0]) > 0.001 and float(kp[j, 1]) > 0.001

        k_angs = [_angle_deg(kp[a], kp[b], kp[c]) for a, b, c in ((11, 13, 15), (12, 14, 16)) if _ok_j(a) and _ok_j(b) and _ok_j(c)]
        e_angs = [_angle_deg(kp[a], kp[b], kp[c]) for a, b, c in ((5, 7, 9), (6, 8, 10)) if _ok_j(a) and _ok_j(b) and _ok_j(c)]
        knee_a = float(np.mean(k_angs)) if k_angs else 170.0
        elbow_a = float(np.mean(e_angs)) if e_angs else 150.0
        torso_a = math.degrees(math.atan2(abs(sx - hx), max(1e-4, hy - sy))) if (sy > 0.0 and hy > 0.0) else 0.0
        w2s_y = float(wy - sy) if (wc >= 0.20 and sy > 0.0 and wy > 0.0) else 0.5

        out.append(
            ld.PoseFrame(
                t=t,
                present=True,
                cx=float(det["cx"]),
                cy=float(det["cy"]),
                bw=float(det["bw"]),
                bh=float(det["bh"]),
                hip_x=hx,
                hip_y=hy,
                sh_y=sy,
                wrist_x=wx,
                wrist_y=wy,
                wrist_conf=wc,
                knee_ang=knee_a,
                elbow_ang=elbow_a,
                torso_ang=torso_a,
                wrist_to_sh_y=w2s_y,
                frame_w=fw,
                frame_h=fh,
            )
        )
    return out


def _interp_smooth(vals: np.ndarray, valid: np.ndarray, fps: float, win_sec: float = 0.38) -> np.ndarray | None:
    if int(valid.sum()) < max(8, int(0.32 * len(vals))):
        return None
    idx = np.arange(len(vals), dtype=np.float64)
    arr = np.interp(idx, idx[valid], vals[valid])
    if len(arr) >= 5:
        med = arr.copy()
        med[1:-1] = np.median(np.stack([arr[:-2], arr[1:-1], arr[2:]], axis=0), axis=0)
    else:
        med = arr
    sg = max(5, int(round(fps * win_sec)) | 1)
    if sg >= len(med):
        sg = (len(med) - 1) | 1
    return savgol_filter(med, sg, 2) if sg >= 5 else med


def _track_facing_sign(track: dict[str, Any]) -> float:
    """Detect lifter horizontal facing direction (`+1` facing right, `-1` facing left) from wrists vs shoulders."""
    diffs: list[float] = []
    for det in track["frames"].values():
        kp = det["kp"]
        cf = det["cf"]
        sh_xs = [float(kp[j, 0]) for j in (5, 6) if float(cf[j]) >= 0.25 and float(kp[j, 0]) > 0.001]
        wr_xs = [float(kp[j, 0]) for j in (9, 10) if float(cf[j]) >= 0.25 and float(kp[j, 0]) > 0.001]
        if sh_xs and wr_xs:
            diffs.append(float(np.mean(wr_xs)) - float(np.mean(sh_xs)))
    if not diffs:
        return -1.0
    return 1.0 if float(np.median(diffs)) > 0.0 else -1.0


def _track_near_side(track: dict[str, Any], *, joints: tuple[int, ...] = (7, 9)) -> str:
    """Pick the higher-confidence camera-facing arm (`'l'` vs `'r'`), invariant to camera mounting side."""
    r_joints = tuple(j + 1 for j in joints)
    l_vals: list[float] = []
    r_vals: list[float] = []
    for det in track["frames"].values():
        cf = det["cf"]
        l_vals.append(float(sum(float(cf[j]) for j in joints)))
        r_vals.append(float(sum(float(cf[j]) for j in r_joints)))
    if not l_vals:
        return "l"
    return "l" if float(np.mean(l_vals)) >= float(np.mean(r_vals)) else "r"


def build_track_channels(track: dict[str, Any], n: int, fps: float) -> dict[str, tuple[np.ndarray, float]]:
    """Build smoothed biomechanical 1D channels strictly over one track's local span."""
    names = (
        "sh_y", "sh_x", "hip_y", "torso_ang", "nose_y",
        "wrist_y", "l_wrist_y", "r_wrist_y", "wrist_x",
        "l_elbow_y", "r_elbow_y",
        "l_pull_wrist_x", "r_pull_wrist_x",
        "l_pull_elbow_x", "r_pull_elbow_x",
        "l_pull_elbow_to_sh_x", "r_pull_elbow_to_sh_x",
        "elbow_x", "elbow_to_sh_x",
        "l_elbow_ang", "r_elbow_ang", "elbow_ang",
        "wrist_spread", "elbow_spread", "wrist_to_hip_x", "wrist_to_sh_y",
        "wrist_to_sh_x", "l_wrist_to_sh_y", "r_wrist_to_sh_y",
    )
    raw = {k: np.zeros(n, dtype=np.float64) for k in names}
    val = {k: np.zeros(n, dtype=bool) for k in names}
    facing_sign = _track_facing_sign(track)

    for fi, det in track["frames"].items():
        if fi < 0 or fi >= n:
            continue
        kp = det["kp"]
        cf = det["cf"]

        def _ok(j: int, thr: float = 0.25) -> bool:
            return float(cf[j]) >= thr and float(kp[j, 0]) > 0.001 and float(kp[j, 1]) > 0.001

        if _ok(0):
            raw["nose_y"][fi] = float(kp[0, 1])
            val["nose_y"][fi] = True

        sh_pts = [kp[j] for j in (5, 6) if _ok(j)]
        hp_pts = [kp[j] for j in (11, 12) if _ok(j)]
        ep_pts = [kp[j] for j in (7, 8) if _ok(j)]
        sh = np.mean(sh_pts, axis=0) if sh_pts else None
        hp = np.mean(hp_pts, axis=0) if hp_pts else None

        if sh is not None:
            raw["sh_x"][fi] = float(sh[0])
            raw["sh_y"][fi] = float(sh[1])
            val["sh_x"][fi] = val["sh_y"][fi] = True
        if hp is not None:
            raw["hip_y"][fi] = float(hp[1])
            val["hip_y"][fi] = True
        if sh is not None and hp is not None:
            dx = float(sh[0] - hp[0])
            dy = float(hp[1] - sh[1])
            raw["torso_ang"][fi] = math.degrees(math.atan2(abs(dx), max(1e-4, dy)))
            val["torso_ang"][fi] = True
        if _ok(7):
            raw["l_elbow_y"][fi] = float(kp[7, 1])
            val["l_elbow_y"][fi] = True
            raw["l_pull_elbow_x"][fi] = -facing_sign * float(kp[7, 0])
            val["l_pull_elbow_x"][fi] = True
            if _ok(5):
                raw["l_pull_elbow_to_sh_x"][fi] = -facing_sign * float(kp[7, 0] - kp[5, 0])
                val["l_pull_elbow_to_sh_x"][fi] = True
        if _ok(8):
            raw["r_elbow_y"][fi] = float(kp[8, 1])
            val["r_elbow_y"][fi] = True
            raw["r_pull_elbow_x"][fi] = -facing_sign * float(kp[8, 0])
            val["r_pull_elbow_x"][fi] = True
            if _ok(6):
                raw["r_pull_elbow_to_sh_x"][fi] = -facing_sign * float(kp[8, 0] - kp[6, 0])
                val["r_pull_elbow_to_sh_x"][fi] = True
        if ep_pts:
            ex_m = float(np.mean([p[0] for p in ep_pts]))
            raw["elbow_x"][fi] = ex_m
            val["elbow_x"][fi] = True
            if sh is not None:
                raw["elbow_to_sh_x"][fi] = ex_m - float(sh[0])
                val["elbow_to_sh_x"][fi] = True

        lw_ok, rw_ok = _ok(9), _ok(10)
        if lw_ok:
            raw["l_wrist_y"][fi] = float(kp[9, 1])
            val["l_wrist_y"][fi] = True
            raw["l_pull_wrist_x"][fi] = -facing_sign * float(kp[9, 0])
            val["l_pull_wrist_x"][fi] = True
            if sh is not None:
                raw["l_wrist_to_sh_y"][fi] = float(kp[9, 1] - sh[1])
                val["l_wrist_to_sh_y"][fi] = True
        if rw_ok:
            raw["r_wrist_y"][fi] = float(kp[10, 1])
            val["r_wrist_y"][fi] = True
            raw["r_pull_wrist_x"][fi] = -facing_sign * float(kp[10, 0])
            val["r_pull_wrist_x"][fi] = True
            if sh is not None:
                raw["r_wrist_to_sh_y"][fi] = float(kp[10, 1] - sh[1])
                val["r_wrist_to_sh_y"][fi] = True
        if lw_ok or rw_ok:
            wy = 0.5 * (kp[9, 1] + kp[10, 1]) if (lw_ok and rw_ok) else (kp[9, 1] if lw_ok else kp[10, 1])
            wx = 0.5 * (kp[9, 0] + kp[10, 0]) if (lw_ok and rw_ok) else (kp[9, 0] if lw_ok else kp[10, 0])
            raw["wrist_y"][fi] = float(wy)
            raw["wrist_x"][fi] = float(wx)
            val["wrist_y"][fi] = val["wrist_x"][fi] = True
            if sh is not None:
                raw["wrist_to_sh_y"][fi] = float(wy - sh[1])
                raw["wrist_to_sh_x"][fi] = abs(float(wx - sh[0]))
                val["wrist_to_sh_y"][fi] = val["wrist_to_sh_x"][fi] = True
            if hp is not None:
                raw["wrist_to_hip_x"][fi] = abs(float(wx - hp[0]))
                val["wrist_to_hip_x"][fi] = True
        if lw_ok and rw_ok:
            raw["wrist_spread"][fi] = float(np.linalg.norm(kp[9] - kp[10]))
            val["wrist_spread"][fi] = True
        if _ok(7) and _ok(8):
            raw["elbow_spread"][fi] = float(np.linalg.norm(kp[7] - kp[8]))
            val["elbow_spread"][fi] = True

        le_ok = _ok(5) and _ok(7) and _ok(9)
        re_ok = _ok(6) and _ok(8) and _ok(10)
        if le_ok:
            raw["l_elbow_ang"][fi] = _angle_deg(kp[5], kp[7], kp[9])
            val["l_elbow_ang"][fi] = True
        if re_ok:
            raw["r_elbow_ang"][fi] = _angle_deg(kp[6], kp[8], kp[10])
            val["r_elbow_ang"][fi] = True
        if le_ok or re_ok:
            raw["elbow_ang"][fi] = (
                0.5 * (raw["l_elbow_ang"][fi] + raw["r_elbow_ang"][fi])
                if (le_ok and re_ok)
                else (raw["l_elbow_ang"][fi] if le_ok else raw["r_elbow_ang"][fi])
            )
            val["elbow_ang"][fi] = True

    out: dict[str, tuple[np.ndarray, float]] = {}
    for k in names:
        sm = _interp_smooth(raw[k], val[k], fps, win_sec=0.38)
        if sm is not None:
            out[k] = (sm, float(val[k].mean()))
    return out


def biomechanical_channel_spec(ex_id: str = "", ex_name: str = "") -> tuple[str, list[tuple[Any, ...]]]:
    """Return `(mode, ordered_channel_specs)` with scale-invariant stroke thresholds."""
    ex = f"{ex_id} {ex_name}".strip().lower()
    if "curl" in ex:
        return "curl", [
            ("wrist_to_sh_y", "l_wrist_to_sh_y", "r_wrist_to_sh_y", "max", 0.065, False),
            ("wrist_y", "l_wrist_y", "r_wrist_y", "max", 0.065, False),
            ("elbow_ang", "l_elbow_ang", "r_elbow_ang", "max", 24.0, True),
        ]
    if "chest-fly" in ex or "chest fly" in ex or "pec-deck" in ex or "pec deck" in ex:
        return "ordered", [
            ("wrist_spread", "max", 0.14, False),
            ("elbow_spread", "max", 0.09, False),
        ]
    if "seated-cable-row" in ex or "seated cable row" in ex or ("cable" in ex and "row" in ex):
        return "side_best", [
            ("l_pull_wrist_x", "r_pull_wrist_x", "min", 0.055, False, (7, 9)),
            ("l_pull_elbow_x", "r_pull_elbow_x", "min", 0.055, False, (7, 9)),
            ("l_pull_elbow_to_sh_x", "r_pull_elbow_to_sh_x", "min", 0.055, False, (7, 9)),
        ]
    if any(k in ex for k in ("pull-up", "pull up", "pullup", "chin-up", "chin up", "chinup")):
        return "ordered", [
            ("sh_y", "max", 0.070, False),
            ("hip_y", "max", 0.070, False),
            ("nose_y", "max", 0.070, False),
        ]
    if any(k in ex for k in ("shoulder-press", "shoulder press", "overhead-press", "overhead press")):
        return "ordered", [
            ("wrist_to_sh_y", "max", 0.085, False),
            ("wrist_y", "max", 0.085, False),
            ("elbow_ang", "min", 26.0, True),
        ]
    if "lateral-raise" in ex or "lateral raise" in ex:
        return "ordered", [
            ("wrist_y", "max", 0.070, False),
            ("wrist_spread", "min", 0.11, False),
        ]
    if "rear-delt" in ex or "rear delt" in ex or "reverse-pec" in ex or "reverse pec" in ex:
        return "side_best", [
            ("l_elbow_y", "r_elbow_y", "max", 0.050, False, (7,)),
            ("l_wrist_y", "r_wrist_y", "max", 0.075, False, (9,)),
            ("wrist_spread", "", "min", 0.10, False, (9,)),
        ]
    if "c-mwvgpumaysu" in ex or "sit-up" in ex or "sit up" in ex or "situp" in ex:
        return "ordered", [
            ("torso_ang", "min", 15.0, True),
            ("sh_x", "max", 0.075, False),
            ("sh_y", "min", 0.065, False),
        ]
    if "crunch" in ex:
        return "ordered", [
            ("torso_ang", "min", 12.0, True),
            ("sh_y", "min", 0.065, False),
            ("nose_y", "min", 0.065, False),
        ]
    if any(k in ex for k in ("bench", "incline-press", "incline press", "dip", "push-up", "push up")):
        return "ordered", [
            ("wrist_y", "min", 0.065, False),
            ("sh_y", "min", 0.055, False),
            ("elbow_ang", "min", 24.0, True),
        ]
    if any(k in ex for k in ("deadlift", "row")) and not any(k in ex for k in ("romanian", "rdl", "stiff")):
        return "ordered", [
            ("hip_y", "max", 0.065, False),
            ("sh_y", "max", 0.065, False),
            ("wrist_y", "max", 0.070, False),
        ]
    # Generic lower-body / squat / lunge / untagged Zero-ROI
    return "ordered", [
        ("hip_y", "min", 0.065, False),
        ("sh_y", "min", 0.065, False),
        ("wrist_y", "min", 0.070, False),
    ]


def filter_stationary_posture_reps(
    trips: Sequence[tuple[int, int, int]],
    sig: np.ndarray,
    sub_times: np.ndarray,
    sub_frames: dict[int, dict[str, Any]],
    *,
    start_pol: str,
    ex_id: str = "",
    ex_name: str = "",
) -> list[tuple[int, int, int]]:
    """Prune non-rep setup, rest-breather, and dismount peaks where body posture leaves the working anchor.

    Applies purely biomechanical anchor consistency to stationary arm-isolation lifts and decline sit-up
    dismounts (never touches full-body squats, deadlifts, or pull-ups where torso height IS the signal).
    """
    kept = list(trips)
    if len(kept) < 4:
        return kept
    ex = f"{ex_id} {ex_name}".strip().lower()
    is_row = "seated-cable-row" in ex or "seated cable row" in ex or ("cable" in ex and "row" in ex)
    is_rear_delt = "rear-delt" in ex or "rear delt" in ex or "reverse-pec" in ex or "reverse pec" in ex
    is_arm_iso = is_row or is_rear_delt or any(
        k in ex for k in ("curl", "lateral-raise", "lateral raise", "shoulder-press", "shoulder press", "chest-fly", "chest fly", "pec-deck", "pec deck")
    )
    is_situp = "c-mwvgpumaysu" in ex or "sit-up" in ex or "sit up" in ex or "situp" in ex
    if not is_arm_iso and not is_situp:
        return kept

    work = np.asarray(sig, dtype=np.float64) if start_pol == "min" else (-np.asarray(sig, dtype=np.float64))
    sl = kept[2:-2] if len(kept) >= 7 else kept[1:-1]
    core_ims = [im for _, im, _ in sl]
    core_amps = [min(float(work[im] - work[i0]), float(work[im] - work[i1])) for i0, im, i1 in sl]
    med_amp = float(np.median(core_amps))
    if not math.isfinite(med_amp) or med_amp <= 1e-6:
        return kept
    core_pk = float(np.median([float(work[im]) for im in core_ims]))

    def _sh_y(det: dict[str, Any]) -> float | None:
        kp, cf = det["kp"], det["cf"]
        ys = [float(kp[j, 1]) for j in (5, 6) if float(cf[j]) >= 0.25 and float(kp[j, 1]) > 0.001]
        return float(np.mean(ys)) if ys else None

    c_cx = [float(sub_frames[im]["cx"]) for im in core_ims if im in sub_frames]
    c_cy = [float(sub_frames[im]["cy"]) for im in core_ims if im in sub_frames]
    c_bh = [float(sub_frames[im]["bh"]) for im in core_ims if im in sub_frames]
    c_sy = [v for im in core_ims if im in sub_frames for v in (_sh_y(sub_frames[im]),) if v is not None]
    if not c_cx or not c_cy or not c_bh:
        return kept
    m_cx, m_cy, m_bh = float(np.median(c_cx)), float(np.median(c_cy)), float(np.median(c_bh))
    m_sy = float(np.median(c_sy)) if c_sy else None

    m_wy: float | None = None
    wr_i = 9
    if is_row:
        side = _track_near_side({"frames": sub_frames}, joints=(9,))
        wr_i = 9 if side == "l" else 10
        c_wy = [
            float(sub_frames[im]["kp"][wr_i, 1])
            for im in core_ims
            if im in sub_frames and float(sub_frames[im]["cf"][wr_i]) >= 0.25 and float(sub_frames[im]["kp"][wr_i, 1]) > 0.001
        ]
        if c_wy:
            m_wy = float(np.median(c_wy))

    # 1. Remove peaks (interior or edge) where lifter stood up, sat tall on a rest pause, or bent to floor for DBs
    if is_arm_iso:
        cleaned: list[tuple[int, int, int]] = []
        for i0, im, i1 in kept:
            det = sub_frames.get(im)
            if det is None:
                cleaned.append((i0, im, i1))
                continue
            d_cy = abs(float(det["cy"]) - m_cy)
            d_bh = abs(float(det["bh"]) - m_bh)
            sy = _sh_y(det)
            d_sy = abs(sy - m_sy) if (sy is not None and m_sy is not None) else 0.0
            d_wy = (
                abs(float(det["kp"][wr_i, 1]) - m_wy)
                if (m_wy is not None and float(det["cf"][wr_i]) >= 0.25 and float(det["kp"][wr_i, 1]) > 0.001)
                else 0.0
            )
            out_posture = (
                (d_cy > 0.075 and d_sy > 0.075)
                or d_sy > 0.14
                or (is_rear_delt and d_bh > 0.09 and d_sy > 0.055)
                or (is_row and (d_bh > 0.055 or d_wy > 0.045))
            )
            if out_posture:
                continue
            cleaned.append((i0, im, i1))
        if len(cleaned) >= 3:
            kept = cleaned

    # 2. Edge peak consistency (first & last peaks only): catch walk-aways, post-rack empty sit-ups, & bench dismounts
    if len(kept) >= 4:
        cad = float(np.median(np.diff([float(sub_times[im]) for _, im, _ in kept])))
        for side in ("first", "last"):
            while len(kept) >= 4:
                i0, im, i1 = kept[0] if side == "first" else kept[-1]
                adj_im = kept[1][1] if side == "first" else kept[-2][1]
                gap_r = abs(float(sub_times[adj_im] - sub_times[im])) / max(0.3, cad)
                a_in = float(work[im] - work[i0]) / med_amp
                a_out = float(work[im] - work[i1]) / med_amp
                d_pk = float(work[im] - core_pk) / med_amp
                cxs_r = [float(sub_frames[k]["cx"]) for k in range(i0, i1 + 1) if k in sub_frames]
                cx_dev = max((abs(x - m_cx) for x in cxs_r), default=0.0)
                det = sub_frames.get(im)
                d_cx = abs(float(det["cx"]) - m_cx) if det is not None else 0.0

                drop = False
                if is_arm_iso and (cx_dev > 0.22 or d_pk < -0.28):
                    drop = True
                elif is_situp and min(a_in, a_out) < 0.62 and (gap_r > 1.55 or d_cx > 0.10):
                    drop = True

                if drop:
                    kept = kept[1:] if side == "first" else kept[:-1]
                else:
                    break
    return kept


def count_pose_v3_from_tracks(
    tracks: Sequence[dict[str, Any]],
    times: np.ndarray,
    fw: int,
    fh: int,
    *,
    ex_id: str,
    ex_name: str,
    camera: str,
    logged_reps: float | None,
    is_unilat: bool,
    clip_dur: float,
    zero_roi: bool = False,
    out_artifacts: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], str, float]:
    """Run Pose-v3.1 biomechanical rep counting on pre-extracted multi-person tracks (<5 ms CPU)."""
    import clip_analytics as ca

    n = len(times)
    if not tracks or n < 8:
        return [], "", 0.0
    eff_fps = float(n - 1) / max(0.5, float(times[-1] - times[0]))
    untagged_zero = zero_roi and not (ex_id or "").strip() and not (ex_name or "").strip()
    if untagged_zero:
        mode = "untagged_auto"
        specs: list[tuple[Any, ...]] = [
            ("hip_y", "min", 0.065, False),
            ("sh_y", "min", 0.065, False),
            ("sh_y", "max", 0.065, False),
            ("wrist_to_sh_y", "max", 0.070, False),
            ("wrist_y", "max", 0.070, False),
            ("wrist_y", "min", 0.070, False),
            ("torso_ang", "min", 15.0, True),
        ]
    else:
        mode, specs = biomechanical_channel_spec(ex_id, ex_name)
    cam_low = (camera or "").strip().lower()
    ex_low = f"{ex_id} {ex_name}".strip().lower()
    is_fly = "chest-fly" in ex_low or "chest fly" in ex_low or "pec-deck" in ex_low or "pec deck" in ex_low
    edge_ratio = 0.72 if is_fly else 0.62
    min_frames = max(8, min(n, int(round(eff_fps * (2.0 if clip_dur < 12.0 else 3.0)))))

    fg_cands: list[tuple[int, dict[str, Any], float, float, float, bool, int]] = []
    mr_cands: list[tuple[int, dict[str, Any], float, float, float, bool, int]] = []

    for ti, tr in enumerate(tracks):
        if len(tr["frames"]) < min_frames:
            continue
        cxs = [f["cx"] for f in tr["frames"].values()]
        cys = [f["cy"] for f in tr["frames"].values()]
        bhs = [f["bh"] for f in tr["frames"].values()]
        med_cx, med_cy, med_bh = float(np.median(cxs)), float(np.median(cys)), float(np.median(bhs))
        is_mirror = False

        # Station lifter-zone priors (ONLY on calibrated hard-cam installs, never on Zero-ROI phone clips!)
        if not zero_roi:
            if "leg machine" in cam_low and (med_cx < 0.36 or med_cy < 0.36):
                continue
            if "smith" in cam_low:
                # Reject cropped knees/thighs in bottom-right corner when lifter is seated over at Rack Cam
                if med_cy > 0.70 and med_bh < 0.44:
                    continue
                if med_cx < 0.24 and med_bh < 0.55:
                    is_mirror = True
            if "fly" in cam_low and (med_cx < 0.15 or med_cx > 0.85):
                continue

        upper_ok = sum(1 for f in tr["frames"].values() if (float(f["cf"][5]) > 0.25 or float(f["cf"][6]) > 0.25))
        if upper_ok < min_frames * 0.55:
            continue
        (mr_cands if is_mirror else fg_cands).append((ti, tr, med_cx, med_cy, med_bh, is_mirror, upper_ok))

    targets = ld._target_rep_candidates(logged_reps, is_unilateral=is_unilat) if (logged_reps is not None and logged_reps >= 2) else []

    def _run_pool(pool: Sequence[tuple[int, dict[str, Any], float, float, float, bool, int]]) -> dict[str, Any] | None:
        all_hits: list[dict[str, Any]] = []
        for ti, tr, med_cx, med_cy, med_bh, is_mirror, upper_ok in pool:
            fis = sorted(tr["frames"].keys())
            fi0, fi1 = fis[0], fis[-1]
            sub_times = times[fi0 : fi1 + 1]
            sub_tr = {"frames": {k - fi0: v for k, v in tr["frames"].items()}}
            chans = build_track_channels(sub_tr, len(sub_times), eff_fps)
            sub_frames = sub_tr["frames"]

            if mode == "curl":
                for p_idx, (bi_ch, l_ch, r_ch, pol, rel_st, is_ang) in enumerate(specs):
                    min_st = float(rel_st) if is_ang else max(0.018, float(rel_st) * med_bh)
                    hyb_sig = None
                    if l_ch in chans and r_ch in chans and not is_ang:
                        hyb_sig = np.minimum(chans[l_ch][0], chans[r_ch][0])
                    reps_hyb, info_hyb = count_reps_phase_locked(hyb_sig, sub_times, start_pol=pol, min_stroke=min_st) if hyb_sig is not None else ([], {})
                    reps_bi, info_bi = count_reps_phase_locked(chans[bi_ch][0], sub_times, start_pol=pol, min_stroke=min_st) if bi_ch in chans else ([], {})
                    reps_l, info_l = count_reps_phase_locked(chans[l_ch][0], sub_times, start_pol=pol, min_stroke=min_st) if l_ch in chans else ([], {})
                    reps_r, info_r = count_reps_phase_locked(chans[r_ch][0], sub_times, start_pol=pol, min_stroke=min_st) if r_ch in chans else ([], {})
                    if not reps_hyb and not reps_bi and not reps_l and not reps_r:
                        continue

                    # Check balanced anti-phase alternating vs strong bilateral vs hybrid
                    is_alt = False
                    corr_lr = 0.0
                    if l_ch in chans and r_ch in chans and len(reps_l) >= 3 and len(reps_r) >= 3:
                        ratio_lr = min(len(reps_l), len(reps_r)) / max(len(reps_l), len(reps_r))
                        a0_c = min(reps_l[0][0], reps_r[0][0])
                        a1_c = max(reps_l[-1][2], reps_r[-1][2])
                        if a1_c > a0_c + 6:
                            c = float(np.corrcoef(chans[l_ch][0][a0_c:a1_c], chans[r_ch][0][a0_c:a1_c])[0, 1])
                            if math.isfinite(c):
                                corr_lr = c
                                is_alt = ratio_lr >= 0.65 and c < 0.15

                    if is_alt and hyb_sig is not None and len(reps_hyb) >= max(len(reps_l), len(reps_r)):
                        use_trips, use_sig, use_info, ch_tag = reps_hyb, hyb_sig, info_hyb, f"alt_{bi_ch}"
                    elif corr_lr >= 0.75 and reps_bi and len(reps_bi) >= min(len(reps_l), len(reps_r)) - 1:
                        use_trips, use_sig, use_info, ch_tag = reps_bi, chans[bi_ch][0], info_bi, f"bi_{bi_ch}"
                    elif hyb_sig is not None and len(reps_hyb) >= max(len(reps_bi), len(reps_l), len(reps_r)):
                        use_trips, use_sig, use_info, ch_tag = reps_hyb, hyb_sig, info_hyb, f"hyb_{bi_ch}"
                    elif reps_bi and len(reps_bi) >= max(len(reps_l), len(reps_r)) - 1:
                        use_trips, use_sig, use_info, ch_tag = reps_bi, chans[bi_ch][0], info_bi, f"bi_{bi_ch}"
                    elif len(reps_l) >= len(reps_r) and reps_l:
                        use_trips, use_sig, use_info, ch_tag = reps_l, chans[l_ch][0], info_l, f"l_{bi_ch}"
                    else:
                        use_trips, use_sig, use_info, ch_tag = reps_r, chans[r_ch][0], info_r, f"r_{bi_ch}"

                    use_trips = filter_stationary_posture_reps(
                        use_trips, use_sig, sub_times, sub_frames, start_pol=pol, ex_id=ex_id, ex_name=ex_name
                    )
                    if not use_trips:
                        continue
                    a0, a1 = use_trips[0][0], use_trips[-1][2]
                    act_cxs = [sub_frames[k]["cx"] for k in range(a0, a1 + 1) if k in sub_frames]
                    if len(act_cxs) >= 6 and float(np.std(act_cxs)) > 0.12:
                        continue
                    ext = triplets_to_extrema(use_trips, use_sig, start_pol=pol)
                    kin_reps = ca._extrema_to_kinematic_reps(
                        ext,
                        use_sig,
                        sub_times,
                        ex_id=ex_id,
                        ex_name=ex_name,
                        gravity_vertical_y=(not is_ang),
                        clip_dur_sec=clip_dur,
                    )
                    if not kin_reps:
                        continue
                    snr = float(use_info.get("med_amp") or 0.0) / max(1e-6, min_st)
                    prio = 1.0 - 0.15 * p_idx
                    cnt_w = 1.0 if len(kin_reps) >= 3 else 0.30
                    score = prio * cnt_w * math.log1p(upper_ok) * min(3.5, snr)
                    all_hits.append({
                        "score": score,
                        "reps": kin_reps,
                        "method": f"pose_v3:{ch_tag}",
                        "track": tr,
                        "cv_amp": float(use_info.get("cv_amp") or 0.25),
                        "p_idx": p_idx,
                    })
                    if p_idx == 0 and len(kin_reps) >= 4:
                        break
            elif mode == "side_best":
                for p_idx, (l_ch, r_ch, pol, rel_st, is_ang, side_joints) in enumerate(specs):
                    if r_ch:
                        pref = _track_near_side(sub_tr, joints=side_joints)
                        ch_order = [l_ch, r_ch] if pref == "l" else [r_ch, l_ch]
                    else:
                        ch_order = [l_ch]
                    chosen_ch = None
                    for cname in ch_order:
                        if cname in chans and chans[cname][1] >= 0.45:
                            chosen_ch = cname
                            break
                    if chosen_ch is None:
                        continue
                    sig, vfrac = chans[chosen_ch]
                    min_st = float(rel_st) if is_ang else max(0.018, float(rel_st) * med_bh)
                    trips, info = count_reps_phase_locked(
                        sig,
                        sub_times,
                        start_pol=pol,
                        min_stroke=min_st,
                        edge_setup_ratio=edge_ratio,
                        adapt_frac=0.48,
                    )
                    trips = filter_stationary_posture_reps(
                        trips, sig, sub_times, sub_frames, start_pol=pol, ex_id=ex_id, ex_name=ex_name
                    )
                    if not trips:
                        continue
                    a0, a1 = trips[0][0], trips[-1][2]
                    act_cxs = [sub_frames[k]["cx"] for k in range(a0, a1 + 1) if k in sub_frames]
                    if len(act_cxs) >= 6 and float(np.std(act_cxs)) > 0.14:
                        continue
                    dur_set = float(sub_times[a1] - sub_times[a0])
                    if len(trips) >= 3 and (dur_set / len(trips)) < 0.72:
                        continue
                    ext = triplets_to_extrema(trips, sig, start_pol=pol)
                    grav_y = chosen_ch.endswith("_y")
                    kin_reps = ca._extrema_to_kinematic_reps(
                        ext,
                        sig,
                        sub_times,
                        ex_id=ex_id,
                        ex_name=ex_name,
                        gravity_vertical_y=grav_y,
                        clip_dur_sec=clip_dur,
                    )
                    if not kin_reps:
                        continue
                    if len(kin_reps) >= 3:
                        dts = np.diff([float(r["turnSec"]) for r in kin_reps])
                        reg = 1.0 / (1.0 + float(np.std(dts) / max(0.2, float(np.mean(dts)))))
                        cnt_w = 1.0
                    else:
                        reg = 0.35
                        cnt_w = 0.30
                    snr = float(info.get("med_amp") or 0.0) / max(1e-6, min_st)
                    prio = 1.0 - 0.20 * p_idx
                    score = prio * cnt_w * vfrac * (0.5 + 0.5 * reg) * min(3.5, snr) * math.log1p(len(sub_frames))
                    all_hits.append({
                        "score": score,
                        "reps": kin_reps,
                        "method": f"pose_v3:{chosen_ch}",
                        "track": tr,
                        "cv_amp": float(info.get("cv_amp") or 0.25),
                        "p_idx": p_idx,
                    })
                    if p_idx == 0 and len(kin_reps) >= 3 and reg >= 0.65 and snr >= 1.2 and not targets:
                        break
            else:
                for p_idx, (ch_name, pol, rel_st, is_ang) in enumerate(specs):
                    if ch_name not in chans:
                        continue
                    sig, vfrac = chans[ch_name]
                    if vfrac < 0.45:
                        continue
                    min_st = float(rel_st) if is_ang else max(0.018, float(rel_st) * med_bh)
                    trips, info = count_reps_phase_locked(
                        sig,
                        sub_times,
                        start_pol=pol,
                        min_stroke=min_st,
                        edge_setup_ratio=edge_ratio,
                        adapt_frac=0.48,
                    )
                    trips = filter_stationary_posture_reps(
                        trips, sig, sub_times, sub_frames, start_pol=pol, ex_id=ex_id, ex_name=ex_name
                    )
                    if not trips:
                        continue
                    a0, a1 = trips[0][0], trips[-1][2]
                    act_cxs = [sub_frames[k]["cx"] for k in range(a0, a1 + 1) if k in sub_frames]
                    if len(act_cxs) >= 6 and float(np.std(act_cxs)) > 0.14:
                        continue
                    dur_set = float(sub_times[a1] - sub_times[a0])
                    if len(trips) >= 3 and (dur_set / len(trips)) < 0.72:
                        continue

                    ext = triplets_to_extrema(trips, sig, start_pol=pol)
                    grav_y = ch_name in ("hip_y", "sh_y", "wrist_y", "nose_y", "wrist_to_sh_y")
                    kin_reps = ca._extrema_to_kinematic_reps(
                        ext,
                        sig,
                        sub_times,
                        ex_id=ex_id,
                        ex_name=ex_name,
                        gravity_vertical_y=grav_y,
                        clip_dur_sec=clip_dur,
                    )
                    if not kin_reps:
                        continue

                    if len(kin_reps) >= 3:
                        dts = np.diff([float(r["turnSec"]) for r in kin_reps])
                        reg = 1.0 / (1.0 + float(np.std(dts) / max(0.2, float(np.mean(dts)))))
                        cnt_w = 1.0
                    else:
                        reg = 0.35
                        cnt_w = 0.30
                    snr = float(info.get("med_amp") or 0.0) / max(1e-6, min_st)
                    prio = 1.0 if mode == "untagged_auto" else (1.0 - 0.20 * p_idx)
                    score = prio * cnt_w * vfrac * (0.5 + 0.5 * reg) * min(3.5, snr) * math.log1p(len(sub_frames))
                    all_hits.append({
                        "score": score,
                        "reps": kin_reps,
                        "method": f"pose_v3:{ch_name}",
                        "track": tr,
                        "cv_amp": float(info.get("cv_amp") or 0.25),
                        "p_idx": p_idx,
                    })
                    if mode != "untagged_auto" and p_idx == 0 and len(kin_reps) >= 3 and reg >= 0.65 and snr >= 1.3 and not targets:
                        break

        if not all_hits:
            return None
        best = max(all_hits, key=lambda h: h["score"])
        # Gentle logged-reps tie-breaker STRICTLY among real observed tracks/channels (never fabricating!)
        if targets and len(all_hits) > 1:
            def _err(h: dict[str, Any]) -> float:
                return float(min(abs(len(h["reps"]) - t) for t in targets))

            cur_e = _err(best)
            if cur_e >= 2.0:
                alts = [h for h in all_hits if h["score"] >= best["score"] * 0.65 and _err(h) < cur_e]
                if alts:
                    best = min(alts, key=lambda h: (_err(h), -h["score"]))
        return best

    res_fg = _run_pool(fg_cands)
    chosen = res_fg if (res_fg is not None and len(res_fg["reps"]) >= 3) else None
    if chosen is None and mr_cands:
        res_mr = _run_pool(mr_cands)
        if res_mr is not None and (res_fg is None or len(res_mr["reps"]) > len(res_fg["reps"])):
            chosen = res_mr
    if chosen is None:
        chosen = res_fg
    if chosen is None:
        # Preserve pose_frames from longest track even if 0 reps detected (for single-rep fallback / barPath)
        if out_artifacts is not None and tracks:
            longest = max(tracks, key=lambda t: len(t["frames"]))
            out_artifacts["pose_frames"] = _track_to_pose_frames(longest, times, fw, fh)
        return [], "", 0.0

    if out_artifacts is not None:
        out_artifacts["pose_frames"] = _track_to_pose_frames(chosen["track"], times, fw, fh)

    conf = round(max(0.50, min(0.96, 0.90 - 0.30 * chosen["cv_amp"])), 3)
    if targets:
        best_err = min(abs(len(chosen["reps"]) - t) for t in targets)
        conf = round(max(0.45, min(0.98, 0.95 - 0.10 * best_err)), 3)
    return chosen["reps"], chosen["method"], conf


def extract_pose_v3_reps(
    video_path: Path,
    *,
    ex_id: str,
    ex_name: str,
    camera: str,
    logged_reps: float | None,
    is_unilat: bool,
    clip_dur: float,
    cal_profile: dict[str, Any] | None = None,
    zero_roi: bool = False,
    out_artifacts: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], str, float]:
    """Multi-person track-locked biomechanical Pose-v3.1 rep kinematics extractor (hard cams + Zero-ROI PhoneClip)."""
    tracks, times, fw, fh = _extract_multi_person_tracks(
        Path(video_path),
        sample_fps=6.0,
        imgsz=480,
        zero_roi=zero_roi,
    )
    if out_artifacts is not None and tracks:
        out_artifacts["pose_v3_tracks"] = (tracks, times, fw, fh)
    return count_pose_v3_from_tracks(
        tracks,
        times,
        fw,
        fh,
        ex_id=ex_id,
        ex_name=ex_name,
        camera=camera,
        logged_reps=logged_reps,
        is_unilat=is_unilat,
        clip_dur=clip_dur,
        zero_roi=zero_roi,
        out_artifacts=out_artifacts,
    )
