"""Per-clip rep kinematics analyzer & sidecar `.analytics.json` store for Armory Cam.

Computes frame-accurate per-rep phase timings (`startSec`, `turnSec`, `endSec`,
active concentric `upSec`, active eccentric `downSec`, inter-rep `pauseSec`,
`durSec`), first-to-last rep slowdown (`slowdownPct`), and unilateral L/R splits
from saved MP4 clips without fake uncalibrated m/s or form scores.

Sidecars live right beside each clip MP4 (`<clip_stem>.analytics.json`) in
`S:\\ArmoryCam\\clips\\YYYY-MM-DD\\` and mirror to Google Drive alongside the MP4.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
import math
import os
from pathlib import Path
import re
import shutil
import sys
import threading
import time
from typing import Any, Sequence

_POSE_EXEC_LOCK = threading.RLock()

import cv2
import numpy as np

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

try:
    from . import bar_tracker as bt
    from . import lift_detector as ld
    from . import pose_calibration as pc
    from . import rep_counter as rc
    from . import station_config as sc
except ImportError:
    import bar_tracker as bt  # type: ignore
    import lift_detector as ld  # type: ignore
    import pose_calibration as pc  # type: ignore
    import rep_counter as rc  # type: ignore
    import station_config as sc  # type: ignore

ANALYTICS_SCHEMA_VERSION = 1
ANALYTICS_SUFFIX = ".analytics.json"
DEFAULT_CLIPS_ROOT = Path(r"S:\ArmoryCam\clips")
DEFAULT_DRIVE_CLIPS_DIR = Path(r"J:\My Drive\Backups\ArmoryFit Backup\Clips")
DEFAULT_PROFILES_PATH = Path(r"S:\ArmoryCam\calibration\pose_profiles.json")

_UNILATERAL_KEYS = (
    "bulgarian",
    "split-squat",
    "split squat",
    "single-arm",
    "single arm",
    "single-leg",
    "single leg",
    "one-arm",
    "one arm",
    "lunge",
)
_HOLD_KEYS = ("isometric", "hold", "plank", "dead-hang", "dead hang")
_TOP_START_KEYS = (
    "squat",
    "bench",
    "incline-press",
    "incline press",
    "incline-dumbbell-press",
    "incline dumbbell press",
    "overhead-press",
    "overhead press",
    "shoulder-press",
    "shoulder press",
    "landmine-press",
    "landmine press",
    "push-press",
    "push press",
    "dip",
    "romanian",
    "rdl",
    "stiff-leg",
    "pushdown",
    "triceps-extension",
    "triceps extension",
    "skull-crusher",
    "skull crusher",
    "jm-press",
    "jm press",
    "lunge",
    "calf",
    "leg-press",
    "leg press",
)
_SITUP_KEYS = ("sit up", "sit-up", "situp", "crunch")
_FIXED_GRAVITY_STATIONS = {
    "rack_barbell",
    "smith_bar",
    "cable_stack",
    "marcy_cable_stack",
    "marcy_cable_stack_leg",
}


def analytics_path_for(mp4_path: Path) -> Path:
    """Return `<clip_stem>.analytics.json` right beside `<clip_stem>.mp4`."""
    return mp4_path.with_name(f"{mp4_path.stem}{ANALYTICS_SUFFIX}")


def is_unilateral_exercise(ex_id: str = "", ex_name: str = "") -> bool:
    hay = f"{ex_id} {ex_name}".lower()
    return any(k in hay for k in _UNILATERAL_KEYS)


def is_hold_exercise(ex_id: str = "", ex_name: str = "", ex_type: str = "") -> bool:
    if (ex_type or "").strip().lower() == "time":
        return True
    hay = f"{ex_id} {ex_name}".lower()
    return any(k in hay for k in _HOLD_KEYS)


def is_top_start_exercise(ex_id: str = "", ex_name: str = "") -> bool:
    """True for exercises that start with an eccentric lowering phase (squat, bench, OHP, RDL)."""
    hay = f"{ex_id} {ex_name}".lower()
    if "deadlift" in hay and not any(k in hay for k in ("romanian", "rdl", "stiff")):
        return False
    return any(k in hay for k in _TOP_START_KEYS)


def is_sidecar_suspect(
    doc: dict[str, Any] | None,
    *,
    logged_reps: float | None = None,
    ex_id: str = "",
    ex_name: str = "",
) -> bool:
    """Detect stale/corrupted sidecars (impossible barbell/Smith micro-tempo or blind count mismatch)."""
    if not isinstance(doc, dict) or str(doc.get("mode") or "") != "reps":
        return False
    eff_ex_id = (ex_id or str(doc.get("exId") or "")).strip()
    eff_ex_name = (ex_name or "").strip()
    hay = f"{eff_ex_id} {eff_ex_name}".lower()
    method = str(doc.get("method") or "")

    # Guard 1: physically impossible <0.35s half-rep tempo on compound barbell/Smith bar tracker
    if method in ("bar_tracker:rack_barbell", "bar_tracker:smith_bar") and "calf" not in hay:
        for key in ("avgUpSec", "avgDownSec"):
            val = doc.get(key)
            if val is not None:
                try:
                    fv = float(val)
                    if math.isfinite(fv) and 0.0 < fv < 0.35:
                        return True
                except (TypeError, ValueError):
                    pass

    # Guard 2: previously blind (`loggedReps: None`) sidecar contradicted by ground-truth logged reps
    if logged_reps is not None and math.isfinite(logged_reps) and logged_reps >= 1.0:
        if doc.get("loggedReps") is None:
            is_unilat = is_unilateral_exercise(eff_ex_id, eff_ex_name)
            targets = ld._target_rep_candidates(logged_reps, is_unilateral=is_unilat) or [logged_reps]
            det = int(doc.get("detectedReps") or 0)
            if logged_reps <= 1.5 and det >= 3:
                return True
            if min(abs(det - t) for t in targets) >= 2.0:
                return True
    return False


def map_station_for_clip(
    camera: str = "",
    ex_id: str = "",
    ex_name: str = "",
    *,
    stations_path: str | Path | None = None,
) -> str | None:
    """Map fixed Armory camera + exercise to `bar_tracker` station ROI (None for phone/free cams)."""
    return sc.resolve_station_for_camera(
        camera=camera,
        ex_id=ex_id,
        ex_name=ex_name,
        mode="analytics",
        path=stations_path,
    )


def _probe_video_fps_dur(video_path: Path) -> tuple[float, float]:
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return 24.0, 0.0
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 24.0)
        if fps <= 1.0 or fps > 120.0:
            fps = 24.0
        nfr = float(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0)
        dur = (nfr / fps) if (nfr > 0 and fps > 0) else 0.0
        return fps, dur
    finally:
        cap.release()


def _measure_half_active(
    y: np.ndarray,
    times: np.ndarray,
    i0: int,
    i1: int,
    *,
    vel_frac: float = 0.12,
) -> tuple[float, float, float]:
    """Isolate the active moving window `(active_start_sec, active_end_sec, active_dur_sec)` inside `[i0..i1]`.

    Walks outward from peak directional velocity until speed drops below `vel_frac * v_peak`,
    stripping stationary floor resets (deadlifts) and top breathing pauses (squats) cleanly.
    """
    n = len(times)
    i0 = max(0, min(n - 1, int(i0)))
    i1 = max(i0, min(n - 1, int(i1)))
    t0 = float(times[i0])
    t1 = float(times[i1])
    span = max(0.0, t1 - t0)
    if i1 <= i0 + 1 or span <= 0.18:
        return t0, t1, round(span, 2)

    seg_y = np.asarray(y[i0 : i1 + 1], dtype=np.float64)
    seg_t = np.asarray(times[i0 : i1 + 1], dtype=np.float64)
    dy_total = float(seg_y[-1] - seg_y[0])
    if abs(dy_total) < 1e-6 or len(seg_t) < 3:
        return t0, t1, round(span, 2)

    # Guard against duplicate timestamps
    dt_steps = np.diff(seg_t)
    if np.any(dt_steps <= 1e-6):
        seg_t = np.linspace(t0, t1, len(seg_t))

    v = np.gradient(seg_y, seg_t)
    direction = 1.0 if dy_total > 0.0 else -1.0
    spd = np.maximum(0.0, direction * v)
    v_peak = float(np.max(spd))
    if v_peak <= 1e-6:
        return t0, t1, round(span, 2)

    p_idx = int(np.argmax(spd))
    thresh = vel_frac * v_peak
    hi_thresh = 0.18 * v_peak

    a_lo = p_idx
    while a_lo > 0:
        if spd[a_lo - 1] >= thresh:
            a_lo -= 1
        elif a_lo >= 2 and spd[a_lo - 2] >= hi_thresh:
            a_lo -= 1
        else:
            break

    a_hi = p_idx
    last_local = len(spd) - 1
    while a_hi < last_local:
        if spd[a_hi + 1] >= thresh:
            a_hi += 1
        elif a_hi + 2 <= last_local and spd[a_hi + 2] >= hi_thresh:
            a_hi += 1
        else:
            break

    act_s = float(seg_t[a_lo])
    act_e = float(seg_t[a_hi])
    act_d = max(0.20, min(span, act_e - act_s))
    return act_s, act_e, round(act_d, 2)


def _complete_head_extremum(
    ext: list[tuple[int, float, str]],
    y: np.ndarray,
    times: np.ndarray,
    logged_reps: float | None,
) -> list[tuple[int, float, str]]:
    """If an even-length extrema list starts on Rep 1's turnaround (e.g. walkout pause pruned top), restore head."""
    if len(ext) < 4 or len(ext) % 2 != 0:
        return ext
    first_i, first_v, first_k = ext[0]
    if first_i < 2 or float(times[first_i] - times[0]) < 0.35:
        return ext
    n_closed = (len(ext) - 1) // 2
    n_if_closed = len(ext) // 2
    want_close = True
    if logged_reps is not None and logged_reps >= 1:
        err_now = min(abs(n_closed - logged_reps), abs(n_closed - 2.0 * logged_reps))
        err_new = min(abs(n_if_closed - logged_reps), abs(n_if_closed - 2.0 * logged_reps))
        want_close = err_new <= err_now
    if not want_close:
        return ext
    opp_k = "max" if first_k == "min" else "min"
    # Look within up to 6.5s before first_i for the opposite rest/top anchor
    min_t = max(float(times[0]), float(times[first_i]) - 6.5)
    lo_i = int(np.searchsorted(times, min_t))
    head_slice = y[lo_i:first_i]
    if len(head_slice) < 2:
        return ext
    rel_best = int(np.argmax(head_slice) if opp_k == "max" else np.argmin(head_slice))
    start_i = lo_i + rel_best
    if float(times[first_i] - times[start_i]) < 0.25:
        return ext
    start_v = float(y[start_i])
    amps_all = [abs(float(ext[k][1]) - float(ext[k - 1][1])) for k in range(1, len(ext))]
    med_amp = float(np.median(amps_all)) if amps_all else abs(float(ext[1][1]) - first_v)
    if med_amp > 1e-6 and abs(float(ext[1][1]) - first_v) < 0.50 * med_amp:
        return ext
    if abs(first_v - start_v) < 0.40 * max(1e-6, med_amp):
        return ext
    return [(start_i, start_v, opp_k), *ext]


def _complete_tail_extremum(
    ext: list[tuple[int, float, str]],
    y: np.ndarray,
    times: np.ndarray,
    logged_reps: float | None,
) -> list[tuple[int, float, str]]:
    """If an even-length extrema list ends right on the final turnaround before clip end, close the final rep."""
    if len(ext) < 4 or len(ext) % 2 != 0:
        return ext
    last_i, last_v, last_k = ext[-1]
    tail_dt = float(times[-1] - times[last_i])
    if tail_dt < 0.35:
        return ext
    n_closed = (len(ext) - 1) // 2
    n_if_closed = len(ext) // 2
    want_close = True
    if logged_reps is not None and logged_reps >= 2:
        # Only close if doing so moves closer to (or matches) logged reps / 2x logged reps
        err_now = min(abs(n_closed - logged_reps), abs(n_closed - 2.0 * logged_reps))
        err_new = min(abs(n_if_closed - logged_reps), abs(n_if_closed - 2.0 * logged_reps))
        want_close = err_new <= err_now
    if not want_close:
        return ext
    # Pick the furthest extremum in the opposite direction inside [last_i+1 .. end]
    opp_k = "max" if last_k == "min" else "min"
    tail_slice = y[last_i + 1 :]
    if len(tail_slice) == 0:
        return ext
    rel_best = int(np.argmax(tail_slice) if opp_k == "max" else np.argmin(tail_slice))
    end_i = last_i + 1 + rel_best
    if float(times[end_i] - times[last_i]) < 0.25:
        end_i = len(times) - 1
    end_v = float(y[end_i])
    amps_all = [abs(float(ext[k][1]) - float(ext[k - 1][1])) for k in range(1, len(ext))]
    med_amp = float(np.median(amps_all)) if amps_all else abs(last_v - float(ext[-2][1]))
    prev_amp = abs(last_v - float(ext[-2][1]))
    if med_amp > 1e-6 and prev_amp < 0.50 * med_amp:
        return ext
    if abs(end_v - last_v) < 0.25 * max(1e-6, prev_amp):
        return ext
    return [*ext, (end_i, end_v, opp_k)]


def _extrema_to_kinematic_reps(
    ext: Sequence[tuple[int, float, str]],
    y: np.ndarray,
    times: np.ndarray,
    *,
    ex_id: str,
    ex_name: str,
    gravity_vertical_y: bool,
    time_offset_sec: float = 0.0,
    clip_dur_sec: float | None = None,
) -> list[dict[str, Any]]:
    """Build per-rep dicts with active concentric (`upSec`), eccentric (`downSec`), and reset `pauseSec`."""
    if not ext or len(ext) < 3 or len(times) == 0:
        return []
    top_start = is_top_start_exercise(ex_id, ex_name)
    max_t = float(clip_dur_sec) if (clip_dur_sec is not None and clip_dur_sec > 0) else float(times[-1] + time_offset_sec)
    reps: list[dict[str, Any]] = []
    for k in range(0, len(ext) - 2, 2):
        i0, v0, k0 = int(ext[k][0]), float(ext[k][1]), str(ext[k][2])
        im, vm, km = int(ext[k + 1][0]), float(ext[k + 1][1]), str(ext[k + 1][2])
        i1, v1, _k1 = int(ext[k + 2][0]), float(ext[k + 2][1]), str(ext[k + 2][2])
        t0 = float(times[i0]) + time_offset_sec
        tm = float(times[im]) + time_offset_sec
        t1 = float(times[i1]) + time_offset_sec
        if t1 <= t0 + 0.25:
            continue

        a1_s, a1_e, a1_d = _measure_half_active(y, times, i0, im)
        a2_s, a2_e, a2_d = _measure_half_active(y, times, im, i1)
        a1_s += time_offset_sec
        a1_e += time_offset_sec
        a2_s += time_offset_sec
        a2_e += time_offset_sec

        # Determine which half is concentric (upSec) vs eccentric (downSec)
        if gravity_vertical_y:
            # In image Y (down=+), max->min is physically lifting weight UP against gravity
            half1_is_concentric = (k0 == "max" and km == "min") or (vm < v0)
        else:
            half1_is_concentric = not top_start

        if half1_is_concentric:
            up_sec = a1_d
            down_sec = a2_d
        else:
            down_sec = a1_d
            up_sec = a2_d

        # Active rep start is where movement actually begins (strips multi-sec pre-rep walkout/reset)
        rep_start = max(0.0, min(max_t, a1_s))
        rep_turn = max(rep_start, min(max_t, tm))
        rep_end = max(rep_turn, min(max_t, a2_e))
        # Turnaround dwell (e.g. pause at chest/hole/lockout) + inter-rep gap (populated after loop)
        turn_dwell = max(0.0, a2_s - a1_e)
        cycle_dur = max(0.25, t1 - t0)
        raw_pause = max(0.0, cycle_dur - (up_sec + down_sec))
        # On Rep 1, pre-rep walkout/setup before a1_s is setup, not an inter-rep reset pause
        pause_sec = turn_dwell if len(reps) == 0 else raw_pause

        amp1 = abs(vm - v0)
        amp2 = abs(v1 - vm)
        amp = round(0.5 * (amp1 + amp2), 3)
        amp_sym = round(min(amp1, amp2) / max(amp1, amp2, 1e-6), 3)
        half_ratio = round((tm - t0) / max(0.05, t1 - t0), 3)

        reps.append({
            "n": len(reps) + 1,
            "startSec": round(rep_start, 2),
            "turnSec": round(rep_turn, 2),
            "endSec": round(rep_end, 2),
            "durSec": round(cycle_dur, 2),
            "upSec": round(up_sec, 2),
            "downSec": round(down_sec, 2),
            "pauseSec": round(pause_sec, 2),
            "amp": amp,
            "ampSym": amp_sym,
            "halfRatio": half_ratio,
        })
    return reps


def _extract_bar_tracker_reps(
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
    """Run zero-color Dual-ROI Rigid-Body equipment rep tracker (`rep_counter.py`), falling back to legacy bar_tracker only if empty."""
    reps_v2, meth_v2, conf_v2 = rc.extract_dual_roi_equipment_reps(
        video_path,
        station,
        ex_id=ex_id,
        ex_name=ex_name,
        logged_reps=logged_reps,
        is_unilat=is_unilat,
        clip_dur=clip_dur,
        stations_path=stations_path,
        out_artifacts=out_artifacts,
    )
    if reps_v2:
        return reps_v2, meth_v2, conf_v2

    grav_y = station in _FIXED_GRAVITY_STATIONS
    fb_rois = bt.get_effective_station_fallback_rois(stations_path)

    def _run_win(w_start: float = 0.0, w_dur: float | None = None, min_r: float = 2.0) -> list[dict[str, Any]]:
        trk = bt.extract_equipment_track(
            video_path,
            station,
            min_reps=min_r,
            use_nvdec=True,
            window_start_sec=w_start,
            window_dur_sec=w_dur,
            stations_path=stations_path,
        )
        if (trk is None or not trk.get("extrema")) and station in fb_rois:
            trk = bt.extract_equipment_track(
                video_path,
                station,
                roi_norm=fb_rois[station],
                min_reps=min_r,
                use_nvdec=True,
                window_start_sec=w_start,
                window_dur_sec=w_dur,
                stations_path=stations_path,
            )
        if not trk or not trk.get("extrema"):
            return []
        if out_artifacts is not None and w_start == 0.0 and w_dur is None:
            out_artifacts["bar_track"] = trk
        ext = list(trk["extrema"])
        times = np.asarray(trk["times"], dtype=np.float64)
        raw_y = trk.get("yDetrend")
        if raw_y is None:
            raw_y = trk.get("y_smooth") if trk.get("y_smooth") is not None else trk.get("y_detrend")
        if raw_y is None:
            return []
        y_sig = np.asarray(raw_y, dtype=np.float64)
        ext = _complete_head_extremum(ext, y_sig, times, logged_reps)
        ext = _complete_tail_extremum(ext, y_sig, times, logged_reps)
        if not is_unilat and w_start == 0.0 and w_dur is None:
            targets = ld._target_rep_candidates(logged_reps, is_unilateral=False)
            if targets:
                ext = ld._prune_edge_extrema_to_target(ext, times, targets)
        return _extrema_to_kinematic_reps(
            ext,
            y_sig,
            times,
            ex_id=ex_id,
            ex_name=ex_name,
            gravity_vertical_y=grav_y,
            time_offset_sec=w_start,
            clip_dur_sec=clip_dur,
        )

    want_low_rep = (logged_reps is not None and logged_reps < 2.5)
    reps = _run_win(0.0, None, min_r=(1.0 if want_low_rep else 2.0))
    if not reps and not want_low_rep and station in ("rack_barbell", "smith_bar"):
        # Blind single/double bar kinematics fallback when `logged_reps` is absent
        reps = _run_win(0.0, None, min_r=1.0)
    if not reps:
        return [], "", 0.0

    # Reject high-frequency micro-oscillation tracker noise on compound barbell/Smith lifts
    if station in ("rack_barbell", "smith_bar") and "calf" not in f"{ex_id} {ex_name}".lower() and len(reps) >= 4:
        med_up = float(np.median([float(r.get("upSec") or 0.0) for r in reps]))
        med_dn = float(np.median([float(r.get("downSec") or 0.0) for r in reps]))
        if (med_up > 0.0 and med_up < 0.32) or (med_dn > 0.0 and med_dn < 0.32):
            return [], "", 0.0

    # Unilateral 2-side recovery (e.g., Bulgarian Split Squat 10L + 10R where 1 pass locked onto side 2)
    if is_unilat and clip_dur >= 24.0:
        want_total = (2.0 * logged_reps) if (logged_reps and logged_reps >= 4) else (len(reps) * 2.0)
        if len(reps) < want_total * 0.72:
            first_s = float(reps[0]["startSec"])
            last_e = float(reps[-1]["endSec"])
            extra: list[dict[str, Any]] = []
            if first_s >= 11.0:
                extra = _run_win(0.0, max(6.0, first_s - 0.8), min_r=2.0)
            elif (clip_dur - last_e) >= 11.0:
                extra = _run_win(last_e + 0.8, clip_dur - (last_e + 0.8), min_r=2.0)
            if extra:
                merged = sorted(reps + extra, key=lambda r: float(r["startSec"]))
                # Deduplicate any overlapping reps
                clean: list[dict[str, Any]] = []
                for r in merged:
                    if clean and float(r["startSec"]) < float(clean[-1]["endSec"]) - 0.3:
                        continue
                    r_copy = dict(r)
                    r_copy["n"] = len(clean) + 1
                    clean.append(r_copy)
                reps = clean

    conf = 0.90
    if logged_reps and logged_reps >= 2:
        targets = ld._target_rep_candidates(logged_reps, is_unilateral=is_unilat)
        if targets:
            best_err = min(abs(len(reps) - t) for t in targets)
            conf = round(max(0.45, min(0.99, 0.96 - 0.12 * best_err)), 3)
    return reps, f"bar_tracker:{station}", conf


def _read_pose_frames(
    video_path: Path,
    sample_hz: float,
    cal_profile: dict[str, Any] | None = None,
) -> tuple[list[Any], np.ndarray]:
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return [], np.array([], dtype=np.float64)
    frames_t: list[tuple[float, np.ndarray]] = []
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 24.0)
        if fps <= 1.0 or fps > 120.0:
            fps = 24.0
        step = max(1, int(round(fps / max(1.0, sample_hz))))
        fi = 0
        while True:
            ok = cap.grab()
            if not ok:
                break
            if fi % step == 0:
                ok2, fr = cap.retrieve()
                if ok2 and fr is not None:
                    frames_t.append((fi / fps, fr))
            fi += 1
    finally:
        cap.release()
    if not frames_t:
        return [], np.array([], dtype=np.float64)
    pf = ld.extract_pose_frames(frames_t, imgsz=480, cal_profile=cal_profile)
    times = np.array([f.t for f in pf], dtype=np.float64)
    return pf, times


def _pose_channel_array(pf: Sequence[Any], channel: str) -> np.ndarray:
    """Reconstruct smoothed 1D trajectory for a pose_v2 channel."""
    pres_idx = [i for i, f in enumerate(pf) if getattr(f, "present", False)]
    n = len(pf)
    if len(pres_idx) < 4:
        return np.zeros(n, dtype=np.float64)
    ch = (channel or "hip_y").strip()
    raw_pres = np.array([float(getattr(pf[i], ch, getattr(pf[i], "hip_y", 0.0))) for i in pres_idx], dtype=np.float64)
    full = np.interp(np.arange(n, dtype=np.float64), np.array(pres_idx, dtype=np.float64), raw_pres)
    return ld._binomial_smooth(full)


def _extract_pose_reps(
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
    """Run unified Pose-v3.1 multi-person biomechanical kinematics (hard cams + Zero-ROI PhoneClip), falling back to pose_v2."""
    if not (logged_reps is not None and 0.5 <= logged_reps <= 1.5):
        try:
            reps_v3, meth_v3, conf_v3 = rc.extract_pose_v3_reps(
                video_path,
                ex_id=ex_id,
                ex_name=ex_name,
                camera=camera,
                logged_reps=logged_reps,
                is_unilat=is_unilat,
                clip_dur=clip_dur,
                cal_profile=cal_profile,
                zero_roi=zero_roi,
                out_artifacts=out_artifacts,
            )
            if reps_v3:
                return reps_v3, meth_v3, conf_v3
        except Exception as exc:
            __import__("logging").getLogger("armory_cam.clip_analytics").warning(
                "Pose-v3 extraction failed for %s: %s", Path(video_path).name, exc
            )

    ex_low = f"{ex_id} {ex_name}".lower()
    is_situp = "leg machine" in (camera or "").lower() or any(w in ex_low for w in _SITUP_KEYS)
    sample_hz = 6.0 if (logged_reps is not None and logged_reps <= 2) else 5.0
    pf, times = _read_pose_frames(video_path, sample_hz=sample_hz, cal_profile=cal_profile)
    if out_artifacts is not None:
        out_artifacts["pose_frames"] = pf
    if len(pf) < 6:
        return [], "", 0.0

    # 1. Sit-up / crunch specialization
    if is_situp:
        sh_sm = _pose_channel_array(pf, "sh_y")
        ext = ld._zigzag_extrema(sh_sm, times, 0.045, min_half_sec=0.35, max_half_sec=3.2)
        amps = [abs(ext[k][1] - ext[k - 1][1]) for k in range(1, len(ext))]
        if amps:
            ap = max(0.045, 0.42 * float(np.median(amps)))
            ext2 = ld._zigzag_extrema(sh_sm, times, ap, min_half_sec=0.35, max_half_sec=3.2)
            if len(ext2) >= 5:
                ext = ext2
        ext = _complete_tail_extremum(ext, sh_sm, times, logged_reps)
        targets = ld._target_rep_candidates(logged_reps, is_unilateral=False)
        if targets:
            ext = ld._prune_edge_extrema_to_target(ext, times, targets)
        reps = _extrema_to_kinematic_reps(
            ext,
            sh_sm,
            times,
            ex_id=ex_id,
            ex_name=ex_name,
            gravity_vertical_y=False,
            clip_dur_sec=clip_dur,
        )
        if len(reps) >= 2:
            return reps, "pose_situp:sh_y", 0.85

    # 2. Single-rep PR pulse (`loggedReps == 1`, e.g. 455x1 Deadlift / 375x1 Squat)
    if logged_reps is not None and 0.5 <= logged_reps <= 1.5:
        best_rep = _detect_single_rep_pose(pf, times, ex_id=ex_id, ex_name=ex_name, clip_dur=clip_dur)
        if best_rep is not None:
            return [best_rep], "pose_v2:single", 0.80
        # Never fall through into multi-rep oscillation when ground truth is a 1RM single
        return [], "", 0.0

    # 3. General pose_v2 multi-rep cycles
    cyc = ld._detect_rep_cycles(
        pf,
        0,
        len(pf) - 1,
        expected_reps=logged_reps,
        is_unilateral=is_unilat,
        cal_profile=cal_profile,
        zero_roi=zero_roi,
    )
    if cyc and cyc.get("extremaLocal"):
        ch = str(cyc.get("channel") or "hip_y")
        sig = _pose_channel_array(pf, ch)
        ext = list(cyc["extremaLocal"])
        ext = _complete_tail_extremum(ext, sig, times, logged_reps)
        grav_y = ch in ("hip_y", "sh_y", "wrist_y")
        reps = _extrema_to_kinematic_reps(
            ext,
            sig,
            times,
            ex_id=ex_id,
            ex_name=ex_name,
            gravity_vertical_y=grav_y,
            clip_dur_sec=clip_dur,
        )
        if reps:
            conf = float(cyc.get("confidence") or 0.75)
            return reps, f"pose_v2:{ch}", round(max(0.4, min(0.96, conf)), 3)

    # 4. Fallback single-rep pulse if cycle detector returned empty on short clip
    if clip_dur <= 22.0:
        best_rep = _detect_single_rep_pose(pf, times, ex_id=ex_id, ex_name=ex_name, clip_dur=clip_dur)
        if best_rep is not None:
            return [best_rep], "pose_v2:single_fallback", 0.65

    return [], "", 0.0


def _detect_single_rep_pose(
    pf: Sequence[Any],
    times: np.ndarray,
    *,
    ex_id: str,
    ex_name: str,
    clip_dur: float,
) -> dict[str, Any] | None:
    """Locate one clean rep pulse `(startSec -> turnSec -> endSec)` for 1RM singles."""
    if len(pf) < 8:
        return None
    top_start = is_top_start_exercise(ex_id, ex_name)
    cand_channels = ("hip_y", "sh_y", "wrist_y")
    best_ch = "hip_y"
    best_range = 0.0
    best_sig: np.ndarray | None = None
    for ch in cand_channels:
        arr = _pose_channel_array(pf, ch)
        rng = float(np.ptp(arr))
        if rng > best_range:
            best_range = rng
            best_ch = ch
            best_sig = arr
    if best_sig is None or best_range < 0.04:
        return None

    # Top-start (squat/bench): turnaround is maximum Y (bottom); Bottom-start (deadlift): turnaround is minimum Y (lockout)
    margin = max(1, int(0.08 * len(best_sig)))
    inner = best_sig[margin : len(best_sig) - margin] if len(best_sig) > 2 * margin + 2 else best_sig
    off = margin if len(best_sig) > 2 * margin + 2 else 0
    im = off + int(np.argmax(inner) if top_start else np.argmin(inner))

    left_seg = best_sig[: im + 1]
    right_seg = best_sig[im:]
    if len(left_seg) < 2 or len(right_seg) < 2:
        return None
    i0 = int(np.argmin(left_seg) if top_start else np.argmax(left_seg))
    i1 = im + int(np.argmin(right_seg) if top_start else np.argmax(right_seg))
    if i1 <= im or im <= i0:
        return None
    if float(times[i1] - times[i0]) < 0.6:
        return None

    k0 = "min" if top_start else "max"
    km = "max" if top_start else "min"
    ext = [(i0, float(best_sig[i0]), k0), (im, float(best_sig[im]), km), (i1, float(best_sig[i1]), k0)]
    reps = _extrema_to_kinematic_reps(
        ext,
        best_sig,
        times,
        ex_id=ex_id,
        ex_name=ex_name,
        gravity_vertical_y=(best_ch in ("hip_y", "sh_y", "wrist_y")),
        clip_dur_sec=clip_dur,
    )
    return reps[0] if reps else None


def _summarize_unilateral(reps: Sequence[dict[str, Any]], logged_reps: float | None) -> dict[str, Any] | None:
    """Split unilateral reps into Side A and Side B across the largest inter-rep gap near the middle."""
    n = len(reps)
    if n < 6:
        return None
    lo = max(2, n // 3)
    hi = min(n - 2, (2 * n) // 3)
    split_i = n // 2
    best_gap = -1.0
    for j in range(lo, hi + 1):
        gap = max(0.0, float(reps[j]["startSec"]) - float(reps[j - 1]["endSec"]))
        dur_j = float(reps[j].get("durSec") or 0.0)
        score = gap + 0.35 * max(0.0, dur_j - 2.0)
        if score > best_gap:
            best_gap = score
            split_i = j
    if logged_reps and abs(n - 2 * int(round(logged_reps))) <= 1 and best_gap < 0.8:
        split_i = int(round(logged_reps))

    side_a = reps[:split_i]
    side_b = reps[split_i:]
    if len(side_a) < 2 or len(side_b) < 2:
        return None

    def _side_stats(arr: Sequence[dict[str, Any]]) -> dict[str, Any]:
        ups = [float(r["upSec"]) for r in arr if float(r.get("upSec") or 0) > 0]
        durs = [float(r["durSec"]) for r in arr if float(r.get("durSec") or 0) > 0]
        return {
            "reps": len(arr),
            "avgUpSec": round(sum(ups) / len(ups), 2) if ups else None,
            "avgCycleSec": round(sum(durs) / len(durs), 2) if durs else None,
            "slowdownPct": _compute_slowdown_pct(ups),
        }

    return {
        "splitIndex": split_i,
        "sideA": _side_stats(side_a),
        "sideB": _side_stats(side_b),
    }


def _compute_slowdown_pct(up_secs: Sequence[float]) -> int | None:
    """Compute concentric slowdown % from fastest grooved rep to final rep."""
    vals = [float(v) for v in up_secs if v is not None and float(v) >= 0.20]
    if len(vals) < 2:
        return None
    med = float(np.median(vals))
    # Use Reps 1..N-1 as the speed baseline, dropping obvious Rep-1 unrack/setup outliers on either side
    prior = list(vals[:-1])
    if len(vals) >= 4:
        if prior[0] > med * 1.40 or prior[0] < med * 0.60:
            prior = prior[1:]
    filtered = [v for v in prior if v >= max(0.25, med * 0.50)] or prior
    fastest = max(0.25, min(filtered))
    last = vals[-1]
    pct = int(round(((last - fastest) / fastest) * 100.0))
    return max(-50, min(250, pct))


def summarize_reps_payload(
    reps: Sequence[dict[str, Any]],
    *,
    clip_path: Path,
    clip_dur_sec: float,
    ex_id: str,
    ex_name: str,
    camera: str,
    method: str,
    confidence: float,
    logged_reps: float | None,
    is_hold: bool = False,
    is_unilat: bool = False,
    bar_path: Sequence[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Assemble the canonical `ClipAnalytics` v1 JSON dictionary."""
    st = clip_path.stat()
    now_ms = int(time.time() * 1000)
    clean_reps = [dict(r) for r in reps]
    for idx, r in enumerate(clean_reps, start=1):
        r["n"] = idx

    base: dict[str, Any] = {
        "v": ANALYTICS_SCHEMA_VERSION,
        "clipFile": clip_path.name,
        "clipMtimeNs": int(st.st_mtime_ns),
        "clipSize": int(st.st_size),
        "clipDurSec": round(float(clip_dur_sec), 2),
        "exId": ex_id,
        "camera": camera,
        "method": method,
        "mode": "hold" if is_hold else ("reps" if clean_reps else "none"),
        "loggedReps": int(round(logged_reps)) if (logged_reps is not None and logged_reps > 0) else None,
        "detectedReps": 0 if is_hold else len(clean_reps),
        "confidence": round(float(confidence), 3),
        "firstRepStartSec": None,
        "lastRepEndSec": None,
        "workDurSec": round(float(clip_dur_sec), 2) if is_hold else None,
        "avgCycleSec": None,
        "avgUpSec": None,
        "avgDownSec": None,
        "avgPauseSec": None,
        "fastestUpSec": None,
        "lastUpSec": None,
        "slowdownPct": None,
        "unilateral": None,
        "reps": [] if is_hold else clean_reps,
        "analyzedAtMs": now_ms,
    }

    if not is_hold and clean_reps:
        first_s = float(clean_reps[0]["startSec"])
        last_e = float(clean_reps[-1]["endSec"])
        ups = [float(r["upSec"]) for r in clean_reps if float(r.get("upSec") or 0) > 0]
        downs = [float(r["downSec"]) for r in clean_reps if float(r.get("downSec") or 0) > 0]
        pauses = [float(r["pauseSec"]) for r in clean_reps if r.get("pauseSec") is not None]
        durs = [float(r["durSec"]) for r in clean_reps if float(r.get("durSec") or 0) > 0]
        base["firstRepStartSec"] = round(first_s, 2)
        base["lastRepEndSec"] = round(last_e, 2)
        base["workDurSec"] = round(max(0.2, last_e - first_s), 2)
        base["avgCycleSec"] = round(sum(durs) / len(durs), 2) if durs else None
        base["avgUpSec"] = round(sum(ups) / len(ups), 2) if ups else None
        base["avgDownSec"] = round(sum(downs) / len(downs), 2) if downs else None
        base["avgPauseSec"] = round(sum(pauses) / len(pauses), 2) if pauses else None
        if ups:
            med_u = float(np.median(ups))
            pool = ups[:-1] if len(ups) >= 2 else list(ups)
            if len(ups) >= 4 and (pool[0] > med_u * 1.40 or pool[0] < med_u * 0.60):
                pool = pool[1:]
            pool = [v for v in pool if v >= max(0.25, med_u * 0.50)] or pool
            base["fastestUpSec"] = round(min(pool), 2) if pool else round(min(ups), 2)
            base["lastUpSec"] = round(ups[-1], 2)
            base["slowdownPct"] = _compute_slowdown_pct(ups)
        if is_unilat:
            base["unilateral"] = _summarize_unilateral(clean_reps, logged_reps)
    if bar_path:
        base["barPath"] = [dict(pt) for pt in bar_path]
    return base


def compact_for_phone(doc: dict[str, Any], *, include_bar_path: bool = False) -> dict[str, Any]:
    """Strip disk-only cache keys (`clipMtimeNs`, `clipSize`) for compact Phone IndexedDB sync."""
    if not isinstance(doc, dict):
        return {}
    out: dict[str, Any] = {
        "v": int(doc.get("v") or ANALYTICS_SCHEMA_VERSION),
        "method": str(doc.get("method") or ""),
        "mode": str(doc.get("mode") or "none"),
        "detectedReps": int(doc.get("detectedReps") or 0),
        "confidence": doc.get("confidence"),
        "firstRepStartSec": doc.get("firstRepStartSec"),
        "lastRepEndSec": doc.get("lastRepEndSec"),
        "workDurSec": doc.get("workDurSec"),
        "avgCycleSec": doc.get("avgCycleSec"),
        "avgUpSec": doc.get("avgUpSec"),
        "avgDownSec": doc.get("avgDownSec"),
        "avgPauseSec": doc.get("avgPauseSec"),
        "fastestUpSec": doc.get("fastestUpSec"),
        "lastUpSec": doc.get("lastUpSec"),
        "slowdownPct": doc.get("slowdownPct"),
        "analyzedAtMs": int(doc.get("analyzedAtMs") or 0),
        "reps": [
            {
                "n": int(r.get("n") or idx),
                "startSec": r.get("startSec"),
                "turnSec": r.get("turnSec"),
                "endSec": r.get("endSec"),
                "durSec": r.get("durSec"),
                "upSec": r.get("upSec"),
                "downSec": r.get("downSec"),
                "pauseSec": r.get("pauseSec"),
            }
            for idx, r in enumerate(doc.get("reps") or [], start=1)
            if isinstance(r, dict)
        ],
    }
    if doc.get("unilateral"):
        out["unilateral"] = doc["unilateral"]
    if include_bar_path and isinstance(doc.get("barPath"), list) and doc["barPath"]:
        out["barPath"] = doc["barPath"]
    return out


def load_clip_analytics(mp4_path: Path, *, verify_fresh: bool = True) -> dict[str, Any] | None:
    """Load `<clip_stem>.analytics.json` if present and matching the MP4's mtime & size."""
    sidecar = analytics_path_for(mp4_path)
    if not sidecar.is_file():
        return None
    try:
        doc = json.loads(sidecar.read_text(encoding="utf-8"))
        if not isinstance(doc, dict) or int(doc.get("v") or 0) < ANALYTICS_SCHEMA_VERSION:
            return None
        if verify_fresh and mp4_path.is_file():
            st = mp4_path.stat()
            if int(doc.get("clipMtimeNs") or 0) != int(st.st_mtime_ns) or int(doc.get("clipSize") or 0) != int(st.st_size):
                return None
        return doc
    except Exception:
        return None


def save_clip_analytics(
    mp4_path: Path,
    doc: dict[str, Any],
    *,
    drive_backup_dir: str | Path | None = None,
) -> Path:
    """Atomically write `<clip_stem>.analytics.json` next to MP4 and optionally mirror to Drive."""
    sidecar = analytics_path_for(mp4_path)
    payload = json.dumps(doc, separators=(",", ":"))
    try:
        from .file_locks import atomic_write_text
    except ImportError:
        from file_locks import atomic_write_text  # type: ignore[no-redef]
    atomic_write_text(sidecar, payload)
    if drive_backup_dir:
        try:
            dest_root = Path(drive_backup_dir)
            anchor = Path(dest_root.anchor) if dest_root.anchor else dest_root
            if not dest_root.anchor or anchor.exists():
                day_str = mp4_path.parent.name
                dest_dir = dest_root / day_str
                dest_dir.mkdir(parents=True, exist_ok=True)
                dest = dest_dir / sidecar.name
                shutil.copy2(sidecar, dest)
        except Exception as exc:
            __import__("logging").getLogger("armory_cam.clip_analytics").warning(
                "Pose-v3 extraction failed for %s: %s", Path(video_path).name, exc
            )
    return sidecar


def delete_clip_analytics(mp4_path: Path, *, drive_backup_dir: str | Path | None = None) -> None:
    """Remove `<clip_stem>.analytics.json` locally and in Google Drive mirror."""
    sidecar = analytics_path_for(mp4_path)
    try:
        sidecar.unlink(missing_ok=True)
    except OSError:
        pass
    if drive_backup_dir:
        try:
            dest = Path(drive_backup_dir) / mp4_path.parent.name / sidecar.name
            dest.unlink(missing_ok=True)
        except OSError:
            pass


def analyze_clip_file(
    mp4_path: Path,
    *,
    ex_id: str = "",
    ex_name: str = "",
    camera: str = "",
    ex_type: str = "",
    logged_reps: float | None = None,
    cal_profile: dict[str, Any] | None = None,
    stations_path: str | Path | None = None,
    zero_roi: bool = False,
    out_artifacts: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Run unified per-rep kinematics extraction on one saved MP4 clip."""
    p = Path(mp4_path)
    if not p.is_file():
        return None

    _fps, dur = _probe_video_fps_dur(p)
    if dur <= 0.4:
        return None

    eff_ex_id = (ex_id or "").strip() or pc.normalize_slug(ex_name or p.stem.split("_")[0])
    eff_ex_name = (ex_name or "").strip() or eff_ex_id.replace("-", " ").title()
    eff_cam = (camera or "").strip()
    is_hold = is_hold_exercise(eff_ex_id, eff_ex_name, ex_type)
    is_unilat = is_unilateral_exercise(eff_ex_id, eff_ex_name)

    if is_hold:
        return summarize_reps_payload(
            [],
            clip_path=p,
            clip_dur_sec=dur,
            ex_id=eff_ex_id,
            ex_name=eff_ex_name,
            camera=eff_cam,
            method="hold_timer",
            confidence=1.0,
            logged_reps=logged_reps,
            is_hold=True,
            is_unilat=False,
        )

    station = map_station_for_clip(eff_cam, eff_ex_id, eff_ex_name, stations_path=stations_path)
    prefer_pose = (
        zero_roi
        or station == "leg_machine"
        or rc.should_prefer_pose_v3(eff_cam, eff_ex_id, eff_ex_name)
    )
    reps_bar: list[dict[str, Any]] = []
    meth_bar = ""
    conf_bar = 0.0

    # Primary: fixed-station zero-color Dual-ROI rigid-body equipment tracker
    if station and not prefer_pose and not (logged_reps is not None and logged_reps <= 1.5):
        try:
            reps_bar, meth_bar, conf_bar = _extract_bar_tracker_reps(
                p,
                station,
                ex_id=eff_ex_id,
                ex_name=eff_ex_name,
                logged_reps=logged_reps,
                is_unilat=is_unilat,
                clip_dur=dur,
                stations_path=stations_path,
                out_artifacts=out_artifacts,
            )
        except Exception:
            reps_bar, meth_bar, conf_bar = [], "", 0.0

    def _rep_error(n_det: int) -> float:
        if logged_reps is None or logged_reps < 1:
            return 0.0 if n_det >= 2 else 99.0
        targets = ld._target_rep_candidates(logged_reps, is_unilateral=is_unilat) or [logged_reps]
        return float(min(abs(n_det - t) for t in targets))

    need_pose = not reps_bar
    if reps_bar and logged_reps is not None and logged_reps >= 3:
        # Cross-check with pose_v2 when optical flow misses >= 2 reps (e.g. partial bench plate occlusion)
        if _rep_error(len(reps_bar)) >= 2.0:
            need_pose = True

    reps_pose: list[dict[str, Any]] = []
    meth_pose = ""
    conf_pose = 0.0
    if need_pose:
        try:
            with _POSE_EXEC_LOCK:
                reps_pose, meth_pose, conf_pose = _extract_pose_reps(
                    p,
                    ex_id=eff_ex_id,
                    ex_name=eff_ex_name,
                    camera=eff_cam,
                    logged_reps=logged_reps,
                    is_unilat=is_unilat,
                    clip_dur=dur,
                    cal_profile=cal_profile,
                    zero_roi=zero_roi,
                    out_artifacts=out_artifacts,
                )
        except Exception:
            reps_pose, meth_pose, conf_pose = [], "", 0.0

    chosen_reps, chosen_meth, chosen_conf = reps_bar, meth_bar, conf_bar
    if reps_pose:
        if not reps_bar:
            chosen_reps, chosen_meth, chosen_conf = reps_pose, meth_pose, conf_pose
        else:
            err_b = _rep_error(len(reps_bar))
            err_p = _rep_error(len(reps_pose))
            if err_p < err_b - 0.5:
                chosen_reps, chosen_meth, chosen_conf = reps_pose, meth_pose, conf_pose

    return summarize_reps_payload(
        chosen_reps,
        clip_path=p,
        clip_dur_sec=dur,
        ex_id=eff_ex_id,
        ex_name=eff_ex_name,
        camera=eff_cam,
        method=chosen_meth or "none",
        confidence=chosen_conf,
        logged_reps=logged_reps,
        is_hold=False,
        is_unilat=is_unilat,
    )


def _load_profiles_map(path: Path = DEFAULT_PROFILES_PATH) -> dict[str, Any]:
    try:
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            return data.get("profiles") or data if isinstance(data, dict) else {}
    except Exception:
        pass
    return {}


def _lookup_cal_profile(profiles: dict[str, Any], ex_id: str, ex_name: str, camera: str) -> dict[str, Any] | None:
    if not profiles:
        return None
    slug = pc.normalize_slug(ex_id or ex_name)
    cam_slug = pc.normalize_slug(camera) if camera else "*"
    return profiles.get(f"{slug}|{cam_slug}") or profiles.get(f"{slug}|*")


def backfill_clips_directory(
    clips_root: Path = DEFAULT_CLIPS_ROOT,
    *,
    drive_backup_dir: Path | None = DEFAULT_DRIVE_CLIPS_DIR,
    force: bool = False,
    limit: int | None = None,
    day_filter: str | None = None,
    progress_every: int = 25,
    workers: int = 1,
) -> dict[str, Any]:
    """Batch-generate `<clip>.analytics.json` sidecars for all saved MP4 clips on disk."""
    index_path = clips_root / "index.jsonl"
    row_by_file: dict[str, dict[str, Any]] = {}
    if index_path.is_file():
        for line in index_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue
            fn = str(obj.get("fileName") or "").strip()
            if fn:
                row_by_file[fn] = obj

    mp4s: list[Path] = []
    if clips_root.is_dir():
        for day_dir in sorted(clips_root.iterdir()):
            if not day_dir.is_dir() or day_dir.name.startswith("."):
                continue
            if day_filter and day_dir.name != day_filter:
                continue
            for p in sorted(day_dir.glob("*.mp4")):
                if p.name.startswith("."):
                    continue
                mp4s.append(p)
    if limit is not None and limit > 0:
        mp4s = mp4s[:limit]

    profiles = _load_profiles_map()
    t0 = time.perf_counter()
    total = len(mp4s)
    done = 0
    skipped = 0
    with_reps = 0
    holds = 0
    empty = 0
    errors = 0
    method_counts: dict[str, int] = {}

    def _process_one(mp4: Path) -> tuple[str, str, int, str]:
        if not force:
            existing = load_clip_analytics(mp4, verify_fresh=True)
            if existing is not None:
                m = str(existing.get("method") or "none")
                cat = "hold" if existing.get("mode") == "hold" else ("reps" if existing.get("detectedReps", 0) > 0 else "empty")
                return ("skip", m, int(existing.get("detectedReps") or 0), cat)

        row = row_by_file.get(mp4.name) or {}
        ex_id = str(row.get("exId") or "")
        ex_name = str(row.get("exName") or "")
        camera = str(row.get("camera") or "")
        ex_type = str(row.get("exType") or "")
        raw_lr = row.get("loggedReps")
        logged_reps: float | None = None
        if raw_lr is not None and raw_lr != "":
            try:
                lv = float(raw_lr)
                if math.isfinite(lv) and lv > 0:
                    logged_reps = lv
            except (TypeError, ValueError):
                pass
        if not ex_name:
            m_fn = re.match(r"^(.+?)_\d{6}_", mp4.name)
            if m_fn:
                ex_name = m_fn.group(1).replace("_", " ").strip()
        cal_prof = _lookup_cal_profile(profiles, ex_id, ex_name, camera)

        try:
            doc = analyze_clip_file(
                mp4,
                ex_id=ex_id,
                ex_name=ex_name,
                camera=camera,
                ex_type=ex_type,
                logged_reps=logged_reps,
                cal_profile=cal_prof,
            )
            if doc is None:
                return ("err", "none", 0, "err")
            save_clip_analytics(mp4, doc, drive_backup_dir=drive_backup_dir)
            m = str(doc.get("method") or "none")
            cat = "hold" if doc.get("mode") == "hold" else ("reps" if doc.get("detectedReps", 0) > 0 else "empty")
            return ("done", m, int(doc.get("detectedReps") or 0), cat)
        except Exception as exc:
            print(f"[ERR] {mp4.parent.name}/{mp4.name}: {exc}", flush=True)
            return ("err", "none", 0, "err")

    eff_workers = max(1, min(4, int(workers)))
    if eff_workers == 1:
        stream = (_process_one(mp4) for mp4 in mp4s)
        pool_ctx = None
    else:
        pool_ctx = ThreadPoolExecutor(max_workers=eff_workers)
        stream = pool_ctx.map(_process_one, mp4s)

    try:
        for idx, (status, m, _nreps, cat) in enumerate(stream, start=1):
            if status == "skip":
                skipped += 1
            elif status == "done":
                done += 1
            else:
                errors += 1
            if status != "err":
                method_counts[m] = method_counts.get(m, 0) + 1
                if cat == "hold":
                    holds += 1
                elif cat == "reps":
                    with_reps += 1
                else:
                    empty += 1

            if progress_every > 0 and (idx % progress_every == 0 or idx == total):
                elapsed = time.perf_counter() - t0
                rate = idx / max(0.1, elapsed)
                rem = (total - idx) / max(0.05, rate)
                print(
                    f"[{idx}/{total} ({100.0 * idx / max(1, total):.0f}%)] "
                    f"new={done} skip={skipped} reps={with_reps} holds={holds} empty={empty} err={errors} "
                    f"elapsed={elapsed:.1f}s eta={rem:.0f}s",
                    flush=True,
                )
    finally:
        if pool_ctx is not None:
            pool_ctx.shutdown(wait=True)

    return {
        "total": total,
        "analyzed": done,
        "skipped": skipped,
        "withReps": with_reps,
        "holds": holds,
        "empty": empty,
        "errors": errors,
        "elapsedSec": round(time.perf_counter() - t0, 1),
        "methods": method_counts,
    }


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Armory Cam Per-Clip Rep Kinematics & Sidecar Backfill")
    ap.add_argument("--clips-root", type=Path, default=DEFAULT_CLIPS_ROOT)
    ap.add_argument("--drive-dir", type=Path, default=DEFAULT_DRIVE_CLIPS_DIR)
    ap.add_argument("--no-drive", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--day", type=str, default=None)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--progress-every", type=int, default=20)
    args = ap.parse_args(argv)
    summary = backfill_clips_directory(
        clips_root=args.clips_root,
        drive_backup_dir=None if args.no_drive else args.drive_dir,
        force=args.force,
        limit=args.limit,
        day_filter=args.day,
        progress_every=args.progress_every,
        workers=args.workers,
    )
    print(json.dumps(summary, indent=2), flush=True)
    return 0 if summary["errors"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
