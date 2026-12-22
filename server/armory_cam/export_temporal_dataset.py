"""Export 5 Hz YOLO11n-Pose keypoint timelines for LiftTemporalNet training.

Reuses ``lift_detector.extract_pose_frames`` and ``_compute_kinematic_signals``
so training features match live production extraction verbatim. Never uploads
raw video — outputs a compact ``.npz`` bundle (a few MB) under
``S:\\ArmoryCam\\training\\`` ready for local GTX 1650 or Google Colab training.

Usage:
    python server/armory_cam/export_temporal_dataset.py
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

import cv2
import numpy as np

# Ensure sibling import of lift_detector works when invoked as a script.
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import lift_detector  # noqa: E402

DEFAULT_ROOT = Path(r"S:\ArmoryCam")
SAMPLE_HZ = 5.0
SAMPLE_DT = 1.0 / SAMPLE_HZ

FEATURE_NAMES: tuple[str, ...] = (
    # 16 PoseFrame fields
    "present",
    "cx",
    "cy",
    "bw",
    "bh",
    "torso_ang_n",
    "sh_y",
    "hip_y",
    "wrist_y",
    "wrist_to_sh_y",
    "elbow_ang_n",
    "knee_ang_n",
    "ankle_x",
    "ankle_y",
    "torso_len",
    "hip_ankle_dy",
    # 6 first-difference velocities
    "d_cx",
    "d_sh_y",
    "d_hip_y",
    "d_wrist_y",
    "d_elbow_ang_n",
    "d_knee_ang_n",
    # 6 kinematic signal fields
    "locomotion",
    "depth_vel",
    "work_exc",
    "lying",
    "iso",
    "score",
)
assert len(FEATURE_NAMES) == 28


def _safe_float(val: Any) -> float:
    try:
        f = float(val)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(f):
        return 0.0
    return f


def build_feature_matrix(
    pose_frames: list[lift_detector.PoseFrame],
    signals: list[dict[str, float]] | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Convert ``PoseFrame`` sequence into ``(features[T, 28], times[T])`` float32 arrays."""
    if not pose_frames:
        return np.zeros((0, 28), dtype=np.float32), np.zeros((0,), dtype=np.float32)
    sigs = signals if signals is not None else lift_detector._compute_kinematic_signals(pose_frames)
    n = len(pose_frames)
    feats = np.zeros((n, 28), dtype=np.float32)
    times = np.zeros((n,), dtype=np.float32)

    for i, pf in enumerate(pose_frames):
        s = sigs[i] if i < len(sigs) else {}
        times[i] = _safe_float(pf.t)
        if pf.present:
            feats[i, 0] = 1.0
            feats[i, 1] = _safe_float(pf.cx)
            feats[i, 2] = _safe_float(pf.cy)
            feats[i, 3] = _safe_float(pf.bw)
            feats[i, 4] = _safe_float(pf.bh)
            feats[i, 5] = _safe_float(pf.torso_ang) / 90.0
            feats[i, 6] = _safe_float(pf.sh_y)
            feats[i, 7] = _safe_float(pf.hip_y)
            feats[i, 8] = _safe_float(pf.wrist_y)
            feats[i, 9] = _safe_float(pf.wrist_to_sh_y)
            feats[i, 10] = _safe_float(pf.elbow_ang) / 180.0
            feats[i, 11] = _safe_float(pf.knee_ang) / 180.0
            feats[i, 12] = _safe_float(pf.ankle_x)
            feats[i, 13] = _safe_float(pf.ankle_y)
            feats[i, 14] = _safe_float(pf.torso_len)
            feats[i, 15] = _safe_float(pf.hip_ankle_dy)
        # First-difference velocities (zero at t=0 or if current/previous frame missing)
        if i > 0 and pf.present and pose_frames[i - 1].present:
            prev = pose_frames[i - 1]
            feats[i, 16] = _safe_float(pf.cx - prev.cx)
            feats[i, 17] = _safe_float(pf.sh_y - prev.sh_y)
            feats[i, 18] = _safe_float(pf.hip_y - prev.hip_y)
            feats[i, 19] = _safe_float(pf.wrist_y - prev.wrist_y)
            feats[i, 20] = _safe_float(pf.elbow_ang - prev.elbow_ang) / 90.0
            feats[i, 21] = _safe_float(pf.knee_ang - prev.knee_ang) / 90.0
        # 6 kinematic signals
        feats[i, 22] = _safe_float(s.get("locomotion", 0.0))
        feats[i, 23] = _safe_float(s.get("depth_vel", 0.0))
        feats[i, 24] = _safe_float(s.get("work_exc", 0.0))
        feats[i, 25] = _safe_float(s.get("lying", 0.0))
        feats[i, 26] = _safe_float(s.get("iso", 0.0))
        feats[i, 27] = _safe_float(s.get("score", 0.0))

    feats = np.nan_to_num(feats, nan=0.0, posinf=0.0, neginf=0.0).astype(np.float32)
    return feats, times


def features_to_pose_frames(features: np.ndarray, times: np.ndarray) -> list[lift_detector.PoseFrame]:
    """Reconstruct ``PoseFrame`` list from packed 28-dim features (for baseline evaluation)."""
    out: list[lift_detector.PoseFrame] = []
    for i in range(len(times)):
        f = features[i]
        present = bool(f[0] > 0.5)
        if not present:
            out.append(lift_detector.PoseFrame(t=float(times[i]), present=False))
        else:
            out.append(
                lift_detector.PoseFrame(
                    t=float(times[i]),
                    present=True,
                    cx=float(f[1]),
                    cy=float(f[2]),
                    bw=float(f[3]),
                    bh=float(f[4]),
                    torso_ang=float(f[5]) * 90.0,
                    sh_y=float(f[6]),
                    hip_y=float(f[7]),
                    wrist_y=float(f[8]),
                    wrist_to_sh_y=float(f[9]),
                    elbow_ang=float(f[10]) * 180.0,
                    knee_ang=float(f[11]) * 180.0,
                    ankle_x=float(f[12]),
                    ankle_y=float(f[13]),
                    torso_len=float(f[14]),
                    hip_ankle_dy=float(f[15]),
                )
            )
    return out


def sample_video_frames(video_path: Path, target_hz: float = SAMPLE_HZ) -> tuple[list[tuple[float, np.ndarray]], float]:
    """Decode video frames sequentially sampled near ``target_hz`` (no slow random seeks)."""
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"Could not open video: {video_path}")
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 24.0)
        if fps <= 1.0 or fps > 120.0:
            fps = 24.0
        nf = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        step_sec = 1.0 / max(0.5, target_hz)
        next_t = 0.0
        frames_t: list[tuple[float, np.ndarray]] = []
        fi = 0
        while True:
            ok, frame = cap.read()
            if not ok or frame is None:
                break
            t_s = fi / fps
            if t_s + 1e-6 >= next_t:
                frames_t.append((float(t_s), frame))
                next_t += step_sec
            fi += 1
        dur = (fi / fps) if fi > 0 else ((nf / fps) if nf > 0 else 0.0)
        return frames_t, float(dur)
    finally:
        cap.release()


def extract_or_load_clip_features(
    video_path: Path,
    cache_dir: Path,
    *,
    imgsz: int = 480,
    batch_size: int = 16,
    target_hz: float = SAMPLE_HZ,
) -> tuple[np.ndarray, np.ndarray, float, bool]:
    """Return ``(features[T,28], times[T], duration_sec, cache_hit)``."""
    st = video_path.stat()
    key = hashlib.sha1(f"{video_path.name}|{st.st_size}|{imgsz}|{target_hz:.2f}".encode("utf-8")).hexdigest()[:12]
    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", video_path.stem)[:64]
    cache_path = cache_dir / f"{safe_stem}_{key}.npz"
    if cache_path.exists():
        d = np.load(cache_path)
        return (
            d["features"].astype(np.float32),
            d["times"].astype(np.float32),
            float(d["duration_sec"]),
            True,
        )

    frames_t, dur = sample_video_frames(video_path, target_hz=target_hz)
    if not frames_t:
        raise RuntimeError(f"No frames decoded from {video_path}")
    pose_frames = lift_detector.extract_pose_frames(
        frames_t,
        imgsz=imgsz,
        batch_size=batch_size,
        use_one_euro=True,
    )
    sigs = lift_detector._compute_kinematic_signals(pose_frames)
    feats, times = build_feature_matrix(pose_frames, sigs)
    cache_dir.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        cache_path,
        features=feats,
        times=times,
        duration_sec=np.float32(dur),
    )
    return feats, times, dur, False


def _probe_video_duration(video_path: Path) -> float:
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return 0.0
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 24.0)
        if fps <= 1.0 or fps > 120.0:
            fps = 24.0
        nf = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        return float(nf / fps) if nf > 0 else 0.0
    finally:
        cap.release()


UNILATERAL_KEYWORDS: tuple[str, ...] = (
    "bulgarian",
    "split-squat",
    "split squat",
    "single-arm",
    "single arm",
    "single-leg",
    "single leg",
    "one-arm",
    "one arm",
    "unilateral",
    "lunge",
)


def is_unilateral_exercise(ex_id: str, ex_name: str) -> bool:
    """Return True if the exercise logs per-side reps (requiring 2x physical cycles)."""
    blob = f"{ex_id} {ex_name}".lower()
    return any(kw in blob for kw in UNILATERAL_KEYWORDS)


def _gt_row_priority(row: dict[str, Any]) -> tuple[int, str]:
    """Priority rank for duplicate filename entries in ``ground_truth_index.json``.

    Strict order: human review (3) > manual_trim (2) > auto_verified (1).
    Tie-break by ``updatedAt`` string descending.
    """
    source = str(row.get("source") or "").lower()
    auto_status = str(row.get("autoStatus") or "").upper()
    if source == "auto_verified":
        rank = 1
    elif source == "manual_trim" or auto_status == "MANUAL_TRIM":
        rank = 2
    else:
        rank = 3
    return (rank, str(row.get("updatedAt") or ""))


def load_ground_truth_by_file(root: Path) -> dict[str, dict[str, Any]]:
    """Load ``ground_truth_index.json`` without letting ``auto_verified`` overwrite human reviews."""
    gt_path = root / "audits" / "ground_truth_index.json"
    if not gt_path.exists():
        return {}
    raw = json.loads(gt_path.read_text(encoding="utf-8"))
    out: dict[str, dict[str, Any]] = {}
    if isinstance(raw, dict):
        for val in raw.values():
            if not isinstance(val, dict) or not val.get("fileName"):
                continue
            fn = str(val["fileName"])
            prev = out.get(fn)
            if prev is None or _gt_row_priority(val) > _gt_row_priority(prev):
                out[fn] = val
    return out


def _parse_gt_reps(row: dict[str, Any]) -> float:
    for k in ("groundTruthReps", "loggedReps"):
        val = row.get(k)
        if val is not None:
            try:
                f = float(val)
                if math.isfinite(f) and f > 0:
                    return f
            except (TypeError, ValueError):
                pass
    return -1.0


def classify_labeled_clip(
    fn: str,
    gt_row: dict[str, Any] | None,
    mt_row: dict[str, Any] | None,
    dur: float,
) -> tuple[str | None, float, float, float, str]:
    """Return ``(tier, trim_start, trim_end, sample_weight, reason)``.

    ``tier=None`` means excluded from training labels.
    """
    if dur < 1.0:
        return None, 0.0, 0.0, 0.0, "too_short"

    if gt_row is None and mt_row is None:
        return None, 0.0, 0.0, 0.0, "unlabeled"

    auto_status = str((gt_row or {}).get("autoStatus") or "").upper()
    source = str((gt_row or {}).get("source") or "").lower()
    verdicts_raw = [str(v) for v in ((gt_row or {}).get("verdicts") or [])]
    verdicts_low = {v.lower() for v in verdicts_raw}
    notes_low = str((gt_row or {}).get("notes") or "").lower()

    is_confirmed_neg = (
        "not_a_lift" in verdicts_low
        or "bad video" in notes_low
        or "non lift" in notes_low
    )
    if is_confirmed_neg:
        return "confirmed_negative", 0.0, 0.0, 2.0, "confirmed_negative"

    # Ambiguous BOGUS_NON_LIFT entries (e.g. Pull-Up rows marked clean/end_cut_off)
    if auto_status == "BOGUS_NON_LIFT":
        return None, 0.0, 0.0, 0.0, "ambiguous_bogus_non_lift"

    # Guard against stale GT bounds saved before a clip was re-trimmed on disk
    ts = (gt_row or {}).get("trimStartSec")
    te = (gt_row or {}).get("trimEndSec")
    orig_dur = (gt_row or {}).get("origDurSec")
    if ts is not None and te is not None and orig_dur is not None:
        try:
            orig_f = float(orig_dur)
            if math.isfinite(orig_f) and abs(orig_f - dur) > 1.0:
                return None, 0.0, 0.0, 0.0, "stale_orig_dur_mismatch"
        except (TypeError, ValueError):
            pass

    has_valid_bounds = False
    ts_f = 0.0
    te_f = dur
    if ts is not None and te is not None:
        try:
            cand_s = float(ts)
            cand_e = float(te)
            if 0.0 <= cand_s < cand_e <= dur + 0.5 and (cand_e - cand_s) >= 2.0:
                ts_f = max(0.0, min(cand_s, dur))
                te_f = max(ts_f + 1.0, min(cand_e, dur))
                has_valid_bounds = True
        except (TypeError, ValueError):
            has_valid_bounds = False

    # 1. Manual trims (weighted highest)
    if mt_row is not None or source == "manual_trim" or auto_status == "MANUAL_TRIM":
        if has_valid_bounds:
            return "manual_trim", ts_f, te_f, 2.5, "manual_trim_with_bounds"
        return "manual_trim", 0.0, dur, 2.5, "manual_trim_full_clip"

    # 2. Human-reviewed clips with valid non-cut-off trim bounds
    if has_valid_bounds:
        if "start_cut_off" in verdicts_low or "end_cut_off" in verdicts_low:
            return None, 0.0, 0.0, 0.0, "excluded_cut_off_verdict"
        return "human_reviewed", ts_f, te_f, 1.5, "human_reviewed_bounds"

    # 3. Auto-verified clean OK clips
    if source == "auto_verified" and auto_status == "OK" and "CLEAN" in verdicts_raw:
        return "auto_verified_ok", 0.0, dur, 1.0, "auto_verified_clean_ok"

    # 4. Exclude unverified TRIM_LOOSE / CUT_SHORT / other
    if auto_status in ("TRIM_LOOSE", "CUT_SHORT"):
        return None, 0.0, 0.0, 0.0, f"unverified_{auto_status.lower()}"
    return None, 0.0, 0.0, 0.0, f"excluded_{auto_status.lower() or 'unknown'}"


def _sample_ts_window_frames(
    seg_paths: list[Path],
    cam_cfg: dict[str, Any],
    *,
    target_hz: float = SAMPLE_HZ,
) -> tuple[list[tuple[float, np.ndarray]], float]:
    """Decode consecutive MPEG-TS segments at `target_hz` with exact production v360 defish+crop."""
    import armory_cam_server as acs  # noqa: E402

    crop = tuple(cam_cfg.get("crop") or (0.0, 0.0, 1.0, 1.0))
    rotate = int(cam_cfg.get("rotate") or 0)
    tilt = float(cam_cfg.get("tilt") or 0.0)
    defish = bool(cam_cfg.get("defish", False))

    step_sec = 1.0 / max(0.5, target_hz)
    next_t = 0.0
    t_offset = 0.0
    frames_t: list[tuple[float, np.ndarray]] = []

    for sp in seg_paths:
        cap = cv2.VideoCapture(str(sp))
        if not cap.isOpened():
            continue
        try:
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 24.0)
            if fps <= 1.0 or fps > 120.0:
                fps = 24.0
            fi = 0
            while True:
                ok, frame = cap.read()
                if not ok or frame is None:
                    break
                t_s = t_offset + (fi / fps)
                if t_s + 1e-6 >= next_t:
                    xf = acs.apply_frame_transform(
                        frame,
                        crop=crop,
                        rotate=rotate,
                        apply_crop=True,
                        tilt=tilt,
                        defish=defish,
                    )
                    frames_t.append((float(t_s), xf))
                    next_t += step_sec
                fi += 1
            t_offset += fi / fps
        finally:
            cap.release()
    return frames_t, float(t_offset)


def mine_tape_negatives(
    root: Path,
    out_dir: Path,
    *,
    imgsz: int = 480,
    batch_size: int = 16,
    max_rest_person_per_day_cam: int = 16,
    max_rest_empty_per_day_cam: int = 5,
    max_interset_per_sess_cam: int = 10,
    win_segs: int = 9,
    min_gap_sec: float = 60.0,
) -> list[dict[str, Any]]:
    """Mine pixel-matched negative windows from rest-day motion_* tapes and inter-set gym gaps.

    Applies exact production v360 defish+crop from `config.json` (zero aspect-ratio shift)
    and double-vets inter-set windows with `lift_detector` so zero unlogged sets sneak in.
    """
    tapes_root = root / "tapes"
    if not tapes_root.is_dir():
        return []

    cfg_path = root / "config.json"
    cam_by_slug: dict[str, dict[str, Any]] = {}
    if cfg_path.is_file():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            for c in cfg.get("cameras") or []:
                slug = str(c.get("slug") or "")
                if slug in ("rack_cam", "smith_cam"):
                    cam_by_slug[slug] = c
        except Exception:
            pass
    if not cam_by_slug:
        return []

    # Collect all known workout dates & clip/set exclusion windows
    workout_dates: set[str] = set()
    excl_spans: list[tuple[int, int]] = []  # (startMs, endMs)
    idx_path = root / "clips" / "index.jsonl"
    if idx_path.is_file():
        for ln in idx_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            if not ln.strip():
                continue
            try:
                r = json.loads(ln)
            except json.JSONDecodeError:
                continue
            cs = int(r.get("startMs") or 0)
            ce = int(r.get("endMs") or 0)
            if cs > 0:
                from datetime import datetime
                workout_dates.add(datetime.fromtimestamp(cs / 1000.0).strftime("%Y-%m-%d"))
                ce_eff = ce if ce > cs else (cs + 60_000)
                excl_spans.append((cs - 45_000, ce_eff + 45_000))

    bak_path = Path(r"J:\My Drive\Backups\ArmoryFit Backup\armory-fit-latest.json")
    if bak_path.is_file():
        try:
            from datetime import datetime
            bak = json.loads(bak_path.read_text(encoding="utf-8"))
            for sess in bak.get("sessions") or []:
                if not isinstance(sess, dict):
                    continue
                sm = int(sess.get("startMs") or 0)
                if sm > 0:
                    workout_dates.add(datetime.fromtimestamp(sm / 1000.0).strftime("%Y-%m-%d"))
                for ex in sess.get("exs") or []:
                    for st in (ex.get("sets") or []) if isinstance(ex, dict) else []:
                        da = int((st or {}).get("doneAt") or 0)
                        if da > 0:
                            excl_spans.append((da - 90_000, da + 25_000))
        except Exception:
            pass

    def _overlaps_excl(s_ms: int, e_ms: int) -> bool:
        for es, ee in excl_spans:
            if s_ms <= ee and e_ms >= es:
                return True
        return False

    cache_dir = out_dir / "kp_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    manifest_p = out_dir / "mined_negatives.jsonl"
    existing_by_id: dict[str, dict[str, Any]] = {}
    if manifest_p.is_file():
        for ln in manifest_p.read_text(encoding="utf-8", errors="ignore").splitlines():
            if not ln.strip():
                continue
            try:
                row = json.loads(ln)
                cid = str(row.get("clip_id") or "")
                cp = cache_dir / str(row.get("cache_file") or "")
                if cid and cp.is_file():
                    existing_by_id[cid] = row
            except Exception:
                pass

    candidates: list[dict[str, Any]] = []
    min_gap_ms = int(min_gap_sec * 1000)

    for tdir in sorted(tapes_root.iterdir()):
        if not tdir.is_dir():
            continue
        mjl = tdir / "motion.jsonl"
        if not mjl.is_file():
            continue
        is_motion_dir = tdir.name.startswith("motion_")
        if is_motion_dir:
            day_str = tdir.name[len("motion_"):]
            if not re.match(r"^\d{4}-\d{2}-\d{2}$", day_str) or day_str in workout_dates:
                continue  # only confirmed rest-day motion_* dirs!
        else:
            day_str = ""

        rows_by_slug: dict[str, list[dict[str, Any]]] = {"rack_cam": [], "smith_cam": []}
        for ln in mjl.read_text(encoding="utf-8", errors="ignore").splitlines():
            if not ln.strip():
                continue
            try:
                r = json.loads(ln)
            except json.JSONDecodeError:
                continue
            sl = str(r.get("slug") or "")
            if sl in rows_by_slug and r.get("file"):
                rows_by_slug[sl].append(r)

        for sl, rows in rows_by_slug.items():
            if not rows or sl not in cam_by_slug:
                continue
            rows.sort(key=lambda x: int(x.get("startMs") or 0))
            if not day_str:
                from datetime import datetime
                sm0 = int(rows[0].get("startMs") or 0)
                if sm0 <= 0:
                    continue
                day_str = datetime.fromtimestamp(sm0 / 1000.0).strftime("%Y-%m-%d")

            # Build contiguous non-overlapping candidate windows of `win_segs` segments
            win_pool: list[dict[str, Any]] = []
            i = 0
            n = len(rows)
            while i + win_segs <= n:
                chunk = rows[i : i + win_segs]
                # Check temporal contiguity (max 5s gap between adjacent 2s segments)
                contiguous = True
                for k in range(len(chunk) - 1):
                    gap = int(chunk[k + 1].get("startMs") or 0) - int(chunk[k].get("endMs") or 0)
                    if gap > 5000 or gap < -3000:
                        contiguous = False
                        i += k + 1
                        break
                if not contiguous:
                    continue
                s_ms = int(chunk[0].get("startMs") or 0)
                e_ms = int(chunk[-1].get("endMs") or s_ms + win_segs * 2000)
                seg_paths = [tdir / sl / str(c["file"]) for c in chunk]
                if not all(sp.is_file() for sp in seg_paths):
                    i += win_segs
                    continue
                energies = [float(c.get("energy") or 0.0) for c in chunk]
                mean_e = sum(energies) / max(1, len(energies))
                person_cnt = sum(1 for c in chunk if int(c.get("person") or 0) > 0)
                if not is_motion_dir:
                    if _overlaps_excl(s_ms, e_ms) or mean_e < 1.0:
                        i += 2
                        continue
                win_pool.append({
                    "tdir": tdir.name,
                    "day": day_str,
                    "slug": sl,
                    "camera": str(cam_by_slug[sl].get("name") or sl),
                    "start_ms": s_ms,
                    "end_ms": e_ms,
                    "mean_e": mean_e,
                    "person_cnt": person_cnt,
                    "seg_paths": seg_paths,
                    "kind": (
                        "rest_person" if (is_motion_dir and person_cnt >= 2)
                        else ("rest_empty" if is_motion_dir else "interset_idle")
                    ),
                })
                i += win_segs

            def _pick_spaced(pool: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
                picked: list[dict[str, Any]] = []
                for cand in pool:
                    if len(picked) >= limit:
                        break
                    if any(abs(cand["start_ms"] - p["start_ms"]) < min_gap_ms for p in picked):
                        continue
                    picked.append(cand)
                return picked

            if is_motion_dir:
                p_wins = sorted([w for w in win_pool if w["kind"] == "rest_person"], key=lambda x: (-x["person_cnt"], -x["mean_e"]))
                e_wins = sorted([w for w in win_pool if w["kind"] == "rest_empty" and w["mean_e"] >= 0.05], key=lambda x: -x["mean_e"])
                candidates.extend(_pick_spaced(p_wins, max_rest_person_per_day_cam))
                candidates.extend(_pick_spaced(e_wins, max_rest_empty_per_day_cam))
            else:
                i_wins = sorted(win_pool, key=lambda x: -x["mean_e"])
                candidates.extend(_pick_spaced(i_wins, max_interset_per_sess_cam))

    print(f"[mine] Selected {len(candidates)} candidate negative windows ({dict(Counter(c['kind'] for c in candidates))})", flush=True)

    kept_rows: list[dict[str, Any]] = []
    vetted_out = 0
    reused = 0
    t0 = time.time()

    for idx, cand in enumerate(candidates, 1):
        cid = f"mined:{cand['day']}:{cand['slug']}:{cand['start_ms']}"
        if cid in existing_by_id:
            kept_rows.append(existing_by_id[cid])
            reused += 1
            continue

        frames_t, dur = _sample_ts_window_frames(cand["seg_paths"], cam_by_slug[cand["slug"]], target_hz=SAMPLE_HZ)
        if len(frames_t) < 15 or dur < 5.0:
            continue
        pfs = lift_detector.extract_pose_frames(
            frames_t,
            imgsz=imgsz,
            batch_size=batch_size,
            use_one_euro=True,
        )
        # Double-vet inter-set windows so an unlogged warmup set can NEVER enter the negative pool
        if cand["kind"] == "interset_idle":
            blocks = lift_detector.detect_lift_blocks_from_pose(pfs, clip_dur_sec=dur, multi_block=True)
            max_reps = max((float(b.get("repCount") or 0.0) for b in blocks), default=0.0)
            if max_reps >= 2.0:
                vetted_out += 1
                continue

        sigs = lift_detector._compute_kinematic_signals(pfs)
        feats, times = build_feature_matrix(pfs, sigs)
        hkey = hashlib.sha1(cid.encode("utf-8")).hexdigest()[:12]
        cache_file = f"mined_{cand['day']}_{cand['slug']}_{hkey}.npz"
        np.savez_compressed(
            cache_dir / cache_file,
            features=feats,
            times=times,
            duration_sec=np.float32(dur),
        )
        kept_rows.append({
            "clip_id": cid,
            "date": cand["day"],
            "camera": cand["camera"],
            "slug": cand["slug"],
            "kind": cand["kind"],
            "tdir": cand["tdir"],
            "start_ms": cand["start_ms"],
            "duration_sec": round(dur, 2),
            "present_frac": round(float(np.mean(feats[:, 0])), 4),
            "cache_file": cache_file,
        })
        if idx % 15 == 0 or idx == len(candidates):
            print(
                f"[mine] {idx}/{len(candidates)} | kept={len(kept_rows)} reused={reused} "
                f"vetted_out={vetted_out} elapsed={time.time()-t0:.1f}s",
                flush=True,
            )

    manifest_p.write_text("\n".join(json.dumps(r) for r in kept_rows) + ("\n" if kept_rows else ""), encoding="utf-8")
    print(
        f"[mine] DONE: {len(kept_rows)} mined negatives ({dict(Counter(r['kind'] for r in kept_rows))}) "
        f"| vetted_out={vetted_out} | elapsed={time.time()-t0:.1f}s",
        flush=True,
    )
    return kept_rows


def main() -> int:
    parser = argparse.ArgumentParser(description="Export 5 Hz YOLO11n-Pose temporal training dataset")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--imgsz", type=int, default=480)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--out-dir", type=Path, default=None)
    parser.add_argument("--mine-negatives", action="store_true", help="Mine pixel-matched hard negatives from S:\\ArmoryCam\\tapes")
    parser.add_argument("--no-mined-negatives", action="store_true", help="Skip loading mined_negatives.jsonl even if present")
    args = parser.parse_args()

    out_dir = args.out_dir or (args.root / "training")
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_dir = out_dir / "kp_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)

    if args.mine_negatives:
        mine_tape_negatives(args.root, out_dir, imgsz=args.imgsz, batch_size=args.batch_size)

    # Index local mp4 files
    mp4_by_name: dict[str, Path] = {}
    for p in (args.root / "clips").rglob("*.mp4"):
        if ".trash" in p.parts:
            continue
        mp4_by_name[p.name] = p

    # Index metadata from index.jsonl
    meta_by_file: dict[str, dict[str, Any]] = {}
    idx_path = args.root / "clips" / "index.jsonl"
    if idx_path.exists():
        for ln in idx_path.read_text(encoding="utf-8").splitlines():
            if not ln.strip():
                continue
            row = json.loads(ln)
            fn = str(row.get("fileName") or "").strip()
            if fn:
                meta_by_file[fn] = row

    # Load ground truth index with priority merge (human review > manual_trim > auto_verified)
    gt_by_file = load_ground_truth_by_file(args.root)

    # Load manual trims
    mt_by_file: dict[str, dict[str, Any]] = {}
    mt_path = args.root / "calibration" / "manual_trims.jsonl"
    if mt_path.exists():
        for ln in mt_path.read_text(encoding="utf-8").splitlines():
            if not ln.strip():
                continue
            row = json.loads(ln)
            fn = str(row.get("fileName") or "").strip()
            if fn:
                mt_by_file[fn] = row

    candidate_files = sorted(set(gt_by_file.keys()) | set(mt_by_file.keys()))
    included: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []

    for fn in candidate_files:
        mp4 = mp4_by_name.get(fn)
        if mp4 is None:
            excluded.append({"file_name": fn, "reason": "missing_local_mp4"})
            continue
        dur = _probe_video_duration(mp4)
        gt_row = gt_by_file.get(fn)
        mt_row = mt_by_file.get(fn)
        tier, ts_f, te_f, weight, reason = classify_labeled_clip(fn, gt_row, mt_row, dur)
        if tier is None:
            excluded.append({"file_name": fn, "reason": reason, "auto_status": (gt_row or {}).get("autoStatus")})
            continue
        meta = meta_by_file.get(fn, {})
        date_s = str((gt_row or {}).get("date") or (mt_row or {}).get("date") or mp4.parent.name)
        ex_id = str((gt_row or {}).get("exId") or (mt_row or {}).get("exId") or meta.get("exId") or "")
        ex_name = str((gt_row or {}).get("exName") or (mt_row or {}).get("exName") or meta.get("exName") or fn)
        camera = str(meta.get("camera") or (mt_row or {}).get("camera") or "unknown")
        gt_reps = _parse_gt_reps(gt_row or meta)
        is_unilat = is_unilateral_exercise(ex_id, ex_name)
        phys_reps = (2.0 * gt_reps) if (is_unilat and gt_reps > 0.0) else gt_reps
        included.append(
            {
                "file_name": fn,
                "mp4_path": mp4,
                "date": date_s,
                "ex_id": ex_id,
                "ex_name": ex_name,
                "camera": camera,
                "tier": tier,
                "trim_start": float(ts_f),
                "trim_end": float(te_f),
                "duration_est": float(dur),
                "weight": float(weight),
                "gt_reps": float(gt_reps),
                "is_unilateral": bool(is_unilat),
                "physical_reps": float(phys_reps),
                "reason": reason,
            }
        )

    print(
        f"[export] candidates={len(candidate_files)} included={len(included)} excluded={len(excluded)} "
        f"tiers={dict(Counter(x['tier'] for x in included))}"
    )
    if not included:
        print("[export] ERROR: no eligible clips found")
        return 1

    t0 = time.time()
    all_feats: list[np.ndarray] = []
    all_times: list[np.ndarray] = []
    all_labels: list[np.ndarray] = []
    offsets: list[int] = [0]
    cache_hits = 0

    clip_ids: list[str] = []
    group_keys: list[str] = []
    ex_ids: list[str] = []
    ex_names: list[str] = []
    cameras: list[str] = []
    tiers: list[str] = []
    trim_starts: list[float] = []
    trim_ends: list[float] = []
    durations: list[float] = []
    weights: list[float] = []
    gt_reps_list: list[float] = []
    is_unilateral_list: list[bool] = []
    physical_reps_list: list[float] = []
    has_margin_list: list[bool] = []
    present_fracs: list[float] = []

    for idx, item in enumerate(included, 1):
        feats, times, dur, hit = extract_or_load_clip_features(
            item["mp4_path"],
            cache_dir,
            imgsz=args.imgsz,
            batch_size=args.batch_size,
            target_hz=SAMPLE_HZ,
        )
        if hit:
            cache_hits += 1
        if len(times) == 0:
            excluded.append({"file_name": item["file_name"], "reason": "empty_features"})
            continue

        ts_f = float(item["trim_start"])
        te_f = float(item["trim_end"])
        if item["tier"] == "confirmed_negative":
            labels = np.zeros((len(times),), dtype=np.float32)
            has_margin = False
        else:
            te_f = min(te_f, dur)
            ts_f = max(0.0, min(ts_f, max(0.0, te_f - 0.5)))
            labels = ((times >= ts_f) & (times <= te_f)).astype(np.float32)
            has_margin = bool(ts_f >= 1.0 or (dur - te_f) >= 1.0)

        all_feats.append(feats)
        all_times.append(times)
        all_labels.append(labels)
        offsets.append(offsets[-1] + len(times))

        clip_ids.append(f"{item['date']}:{item['file_name']}")
        group_keys.append(item["date"])
        ex_ids.append(item["ex_id"])
        ex_names.append(item["ex_name"])
        cameras.append(item["camera"])
        tiers.append(item["tier"])
        trim_starts.append(ts_f)
        trim_ends.append(te_f)
        durations.append(float(dur))
        weights.append(float(item["weight"]))
        gt_reps_list.append(float(item["gt_reps"]))
        is_unilateral_list.append(bool(item["is_unilateral"]))
        physical_reps_list.append(float(item["physical_reps"]))
        has_margin_list.append(has_margin)
        present_fracs.append(float(np.mean(feats[:, 0])))

        if idx % 15 == 0 or idx == len(included):
            elapsed = time.time() - t0
            print(
                f"[export] {idx}/{len(included)} clips | frames={offsets[-1]} "
                f"cache_hits={cache_hits} elapsed={elapsed:.1f}s"
            )

    # Append cached mined hard negatives (pixel-matched v360 defish+crop, zero date leakage)
    mined_manifest = out_dir / "mined_negatives.jsonl"
    if (not args.no_mined_negatives) and mined_manifest.is_file():
        mined_loaded = 0
        for ln in mined_manifest.read_text(encoding="utf-8", errors="ignore").splitlines():
            if not ln.strip():
                continue
            try:
                mr = json.loads(ln)
            except json.JSONDecodeError:
                continue
            cpath = cache_dir / str(mr.get("cache_file") or "")
            if not cpath.is_file():
                continue
            d = np.load(cpath)
            feats = d["features"].astype(np.float32)
            times = d["times"].astype(np.float32)
            dur = float(d["duration_sec"])
            if len(times) < 5:
                continue
            labels = np.zeros((len(times),), dtype=np.float32)
            all_feats.append(feats)
            all_times.append(times)
            all_labels.append(labels)
            offsets.append(offsets[-1] + len(times))

            clip_ids.append(str(mr.get("clip_id") or cpath.stem))
            group_keys.append(str(mr.get("date") or "unknown"))
            ex_ids.append("")
            ex_names.append(f"Mined Negative ({mr.get('kind', 'tape')})")
            cameras.append(str(mr.get("camera") or "unknown"))
            tiers.append("mined_negative")
            trim_starts.append(0.0)
            trim_ends.append(0.0)
            durations.append(float(dur))
            weights.append(1.5)
            gt_reps_list.append(-1.0)
            is_unilateral_list.append(False)
            physical_reps_list.append(-1.0)
            has_margin_list.append(False)
            present_fracs.append(float(np.mean(feats[:, 0])))
            mined_loaded += 1
        print(f"[export] Appended {mined_loaded} mined hard-negative windows from {mined_manifest.name}")

    packed_feats = np.concatenate(all_feats, axis=0).astype(np.float32)
    packed_times = np.concatenate(all_times, axis=0).astype(np.float32)
    packed_labels = np.concatenate(all_labels, axis=0).astype(np.float32)

    assert not np.isnan(packed_feats).any(), "NaN found in exported features!"
    assert not np.isinf(packed_feats).any(), "Inf found in exported features!"

    out_npz = out_dir / "lift_temporal_dataset.npz"
    np.savez_compressed(
        out_npz,
        features=packed_feats,
        times=packed_times,
        labels=packed_labels,
        offsets=np.asarray(offsets, dtype=np.int32),
        feature_names=np.asarray(FEATURE_NAMES, dtype=str),
        sample_hz=np.float32(SAMPLE_HZ),
        sample_dt=np.float32(SAMPLE_DT),
        clip_ids=np.asarray(clip_ids, dtype=str),
        group_keys=np.asarray(group_keys, dtype=str),
        ex_ids=np.asarray(ex_ids, dtype=str),
        ex_names=np.asarray(ex_names, dtype=str),
        cameras=np.asarray(cameras, dtype=str),
        tiers=np.asarray(tiers, dtype=str),
        trim_start=np.asarray(trim_starts, dtype=np.float32),
        trim_end=np.asarray(trim_ends, dtype=np.float32),
        duration=np.asarray(durations, dtype=np.float32),
        weights=np.asarray(weights, dtype=np.float32),
        gt_reps=np.asarray(gt_reps_list, dtype=np.float32),
        is_unilateral=np.asarray(is_unilateral_list, dtype=bool),
        physical_reps=np.asarray(physical_reps_list, dtype=np.float32),
        has_margin=np.asarray(has_margin_list, dtype=bool),
    )

    elapsed = time.time() - t0
    size_mb = out_npz.stat().st_size / (1024.0 * 1024.0)
    tier_counts = dict(Counter(tiers))
    excl_counts = dict(Counter(x["reason"] for x in excluded))

    manifest = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "dataset_path": str(out_npz),
        "dataset_size_mb": round(size_mb, 3),
        "sample_hz": SAMPLE_HZ,
        "feature_dim": len(FEATURE_NAMES),
        "feature_names": list(FEATURE_NAMES),
        "num_clips": len(clip_ids),
        "num_frames": int(packed_feats.shape[0]),
        "num_positive_frames": int(np.sum(packed_labels > 0.5)),
        "num_negative_frames": int(np.sum(packed_labels <= 0.5)),
        "num_clips_with_margin": int(sum(has_margin_list)),
        "num_clips_with_gt_reps": int(sum(1 for r in gt_reps_list if r > 0)),
        "num_unilateral_clips": int(sum(is_unilateral_list)),
        "unique_dates": sorted(set(group_keys)),
        "mean_present_frac": round(float(np.mean(present_fracs)), 4),
        "tier_counts": tier_counts,
        "excluded_count": len(excluded),
        "excluded_by_reason": excl_counts,
        "excluded_clips": excluded,
        "cache_hits": cache_hits,
        "extract_elapsed_sec": round(elapsed, 2),
    }
    manifest_path = out_dir / "lift_temporal_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    print(
        f"[export] DONE: {out_npz} ({size_mb:.2f} MB) | clips={len(clip_ids)} frames={packed_feats.shape[0]} "
        f"pos_frac={manifest['num_positive_frames']/max(1, manifest['num_frames']):.3f} "
        f"margin_clips={manifest['num_clips_with_margin']} elapsed={elapsed:.1f}s"
    )
    print(f"[export] tiers={tier_counts} excluded={excl_counts}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
