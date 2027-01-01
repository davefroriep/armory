"""Golden Clip self-calibrating pose profiles for Armory Cam.

Learns per-(exercise, camera) pose channel amplitudes, station geometry, rep tempo,
lead/tail padding, and 32-point L2-normalized single-rep template waveforms from
verified ground-truth clips (`audits/ground_truth_index.json`) and manual trims
(`calibration/manual_trims.jsonl`).
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime
import json
import os
from pathlib import Path
import re
import sys
from typing import Any, Sequence
import uuid

import cv2
import numpy as np

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

import lift_detector as ld  # noqa: E402
import station_config as sc  # noqa: E402

DEFAULT_CHANNEL_PROM: dict[str, float] = {k: v for k, v in ld._REP_CHANNELS}
_BAD_VERDICTS = {
    "bogus",
    "wrong_exercise",
    "non_lift",
    "not_a_lift",
    "wrong_camera",
    "bad_video",
    "false_positive",
    "occluded",
}
_DATE_DIR_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TEMPLATE_LEN = 32


def normalize_slug(raw: str) -> str:
    """Normalize an exercise ID/name or camera name into a stable lowercase slug."""
    s = re.sub(r"[^a-z0-9]+", "-", str(raw or "").strip().lower()).strip("-")
    return s or "unknown"


def profile_key(ex_slug: str, cam_slug: str = "*") -> str:
    return f"{normalize_slug(ex_slug)}|{cam_slug if cam_slug == '*' else normalize_slug(cam_slug)}"


def _resample_zscore(vals: np.ndarray, n_pts: int = _TEMPLATE_LEN) -> list[float] | None:
    if len(vals) < 4:
        return None
    x_old = np.linspace(0.0, 1.0, len(vals))
    x_new = np.linspace(0.0, 1.0, n_pts)
    resamp = np.interp(x_new, x_old, vals)
    std = float(np.std(resamp))
    if std < 1e-6:
        return None
    z = (resamp - float(np.mean(resamp))) / std
    norm = float(np.linalg.norm(z))
    if norm < 1e-6:
        return None
    return [round(float(v), 4) for v in (z / norm)]


def score_cycles_against_template(
    vals: np.ndarray,
    extrema: list[tuple[int, float, str]],
    template_wave: Sequence[float],
) -> float:
    """Compute median normalized cross-correlation of full cycles against a 32-pt template."""
    return ld.score_cycles_against_template(vals, extrema, template_wave)


def extract_golden_sample(
    video_path: str | Path,
    *,
    trim_start_sec: float | None = None,
    trim_end_sec: float | None = None,
    gt_reps: float | int | None = None,
    model_path: str | Path | None = None,
    sample_hz: float = 3.0,
    prefer_seated: bool = False,
    orig_start_extend_sec: float | None = None,
    orig_end_extend_sec: float | None = None,
) -> dict[str, Any] | None:
    """Extract normalized pose/tempo/waveform signature from one verified clip."""
    p = Path(video_path)
    if not p.is_file():
        return None
    cap = cv2.VideoCapture(str(p))
    if not cap.isOpened():
        return None
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
        if fps <= 1.0 or fps > 120.0:
            fps = 25.0
        nfr = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        dur = (nfr / fps) if (fps > 0 and nfr > 0) else 0.0
        s_sec = max(0.0, float(trim_start_sec)) if trim_start_sec is not None else 0.0
        e_sec = min(dur, float(trim_end_sec)) if (trim_end_sec is not None and dur > 0) else dur
        if e_sec - s_sec < 2.5:
            s_sec, e_sec = 0.0, dur
        step = max(1, int(round(fps / max(0.5, sample_hz))))
        start_fi = max(0, int(round(s_sec * fps)))
        end_fi = int(round(e_sec * fps)) if e_sec > 0 else nfr
        if start_fi > 0:
            cap.set(cv2.CAP_PROP_POS_FRAMES, start_fi)
        frames_t: list[tuple[float, np.ndarray]] = []
        fi = start_fi
        while fi <= end_fi:
            ok = cap.grab()
            if not ok:
                break
            if (fi - start_fi) % step == 0:
                ok2, fr = cap.retrieve()
                if ok2 and fr is not None:
                    frames_t.append((fi / fps, fr))
            fi += 1
    finally:
        cap.release()

    if len(frames_t) < 6:
        return None
    pose_frames = ld.extract_pose_frames(
        frames_t,
        imgsz=480,
        model_path=model_path,
        prefer_seated=prefer_seated,
    )
    pres = [pf for pf in pose_frames if pf.present]
    if len(pres) < 6:
        return None

    times = np.array([pf.t for pf in pose_frames], dtype=np.float64)
    p_times = np.array([pf.t for pf in pres], dtype=np.float64)
    channel_amps: dict[str, float] = {}
    chan_arrays: dict[str, np.ndarray] = {}
    pres_wrist_ok = sum(1 for pf in pres if pf.wrist_conf >= 0.25) / max(1, len(pres))
    pres_spread_ok = sum(
        1 for pf in pres if pf.wrist_conf >= 0.25 and pf.wrist_spread > 0.01
    ) / max(1, len(pres))
    for attr, _ in ld._REP_CHANNELS:
        raw = np.array([getattr(pf, attr) for pf in pres], dtype=np.float64)
        interp = np.interp(times, p_times, raw) if len(pres) < len(pose_frames) else raw
        sm = ld._binomial_smooth(interp)
        chan_arrays[attr] = sm
        if attr == "wrist_to_sh_x" and pres_wrist_ok < 0.60:
            channel_amps[attr] = 0.0
        elif attr == "wrist_spread" and pres_spread_ok < 0.60:
            channel_amps[attr] = 0.0
        else:
            channel_amps[attr] = round(float(np.percentile(sm, 90) - np.percentile(sm, 10)), 4)

    # Identify strongest periodic channel inside the verified working window
    cyc = ld._detect_rep_cycles(
        pose_frames,
        0,
        len(pose_frames) - 1,
        posture="dynamic",
        expected_reps=float(gt_reps) if (gt_reps is not None and float(gt_reps) >= 2.0) else None,
    )
    if cyc is None:
        # Fallback to supine bench posture in case of flat bench press
        cyc = ld._detect_rep_cycles(
            pose_frames,
            0,
            len(pose_frames) - 1,
            posture="bench",
            expected_reps=float(gt_reps) if (gt_reps is not None and float(gt_reps) >= 2.0) else None,
        )
    if cyc is None:
        return None

    dom_ch = str(cyc["channel"])
    ext = list(cyc.get("extremaLocal") or [])
    if len(ext) < 3:
        return None
    vals = chan_arrays[dom_ch]
    amps = [abs(ext[k][1] - ext[k - 1][1]) for k in range(1, len(ext))]
    med_amp = float(np.median(amps)) if amps else 0.0
    half_dts = [float(times[ext[k][0]] - times[ext[k - 1][0]]) for k in range(1, len(ext))]
    rep_period = 2.0 * float(np.median(half_dts)) if half_dts else 2.5

    # Build mean 32-pt cycle template from interior full cycles
    cycle_waves: list[np.ndarray] = []
    for k in range(0, len(ext) - 2, 2):
        i0, i1 = int(ext[k][0]), int(ext[k + 2][0])
        if i1 - i0 < 4:
            continue
        w = _resample_zscore(vals[i0 : i1 + 1], _TEMPLATE_LEN)
        if w is not None:
            cycle_waves.append(np.asarray(w, dtype=np.float64))
    tpl_wave: list[float] | None = None
    if cycle_waves:
        mean_w = np.mean(np.stack(cycle_waves, axis=0), axis=0)
        nrm = float(np.linalg.norm(mean_w))
        if nrm > 1e-6:
            tpl_wave = [round(float(v), 4) for v in (mean_w / nrm)]

    # A negative trim start (or an end past the clip) means Dave extended the trim using the
    # +/-15 s raw-tape context because the saved clip had already lost the unrack / finish.
    # Keep the raw values so that shortfall teaches a larger lead/tail pad.
    raw_start = float(trim_start_sec) if trim_start_sec is not None else None
    raw_end = float(trim_end_sec) if trim_end_sec is not None else None
    t_first = float(times[int(ext[0][0])])
    t_last = float(times[int(ext[-1][0])])
    lead_off = max(0.0, t_first - raw_start) if raw_start is not None else 1.0
    tail_off = max(0.0, raw_end - t_last) if raw_end is not None else 1.0
    start_ext = max(
        max(0.0, -raw_start) if raw_start is not None else 0.0,
        max(0.0, float(orig_start_extend_sec or 0.0)),
    )
    end_ext = max(
        max(0.0, raw_end - dur) if (raw_end is not None and dur > 0.0) else 0.0,
        max(0.0, float(orig_end_extend_sec or 0.0)),
    )

    return {
        "channel": dom_ch,
        "medAmp": round(med_amp, 4),
        "channelAmps": channel_amps,
        "stationCx": round(float(np.median([p.cx for p in pres])), 4),
        "medBh": round(float(np.median([p.bh for p in pres])), 4),
        "medHipY": round(float(np.median([p.hip_y for p in pres])), 4),
        "medTorsoAng": round(float(np.median([p.torso_ang for p in pres])), 2),
        "medW2s": round(float(np.median([p.wrist_to_sh_y for p in pres])), 4),
        "repPeriodSec": round(rep_period, 3),
        "leadOffsetSec": round(min(4.0, lead_off), 3),
        "tailOffsetSec": round(min(4.0, tail_off), 3),
        "startExtendSec": round(min(15.0, start_ext), 3),
        "endExtendSec": round(min(15.0, end_ext), 3),
        "templateWave": tpl_wave,
    }


def _resolve_clip_lookup_maps(root: Path) -> tuple[dict[str, str], dict[str, str], dict[str, Path], dict[str, Path]]:
    clips_dir = root / "clips"
    audits_dir = root / "audits"
    cam_by_fn: dict[str, str] = {}
    idx_path = clips_dir / "index.jsonl"
    if idx_path.is_file():
        for line in idx_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                fn = str(row.get("fileName") or "").strip()
                cam = str(row.get("camera") or "").strip()
                if fn and cam:
                    cam_by_fn[fn] = cam
            except Exception:
                continue

    cam_by_key: dict[str, str] = {}
    for af in audits_dir.glob("*_clip_audit.json"):
        try:
            doc = json.loads(af.read_text(encoding="utf-8"))
        except Exception:
            continue
        slug = af.name.split("_clip_audit.json")[0]
        for s in doc.get("sets") or []:
            sk = s.get("setKey")
            cam = str(s.get("camera") or "").strip()
            if sk and cam:
                cam_by_key[f"{slug}|{sk}"] = cam

    rev_clips = {p.name: p for p in (audits_dir / "review_clips").rglob("*.mp4")} if (audits_dir / "review_clips").is_dir() else {}
    clips_by_fn = {p.name: p for p in clips_dir.rglob("*.mp4")} if clips_dir.is_dir() else {}
    return cam_by_fn, cam_by_key, rev_clips, clips_by_fn


def _probe_video_duration_sec(vpath: Path) -> float | None:
    if not vpath.is_file():
        return None
    cap = cv2.VideoCapture(str(vpath))
    if not cap.isOpened():
        return None
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        nf = float(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0)
        if fps > 1.0 and nf > 0.0:
            return round(nf / fps, 2)
    finally:
        cap.release()
    return None


_HUMAN_GT_SOURCES = {"manual_trim", "human_audit", "backfill_approved", "ground_truth"}


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:6]}.tmp")
    try:
        tmp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        for attempt in range(5):
            try:
                os.replace(tmp_path, path)
                break
            except PermissionError:
                if attempt >= 4:
                    raise
                import time
                time.sleep(0.05)
    finally:
        tmp_path.unlink(missing_ok=True)


def _load_index_row_by_file(root: Path) -> dict[str, dict[str, Any]]:
    idx_path = Path(root) / "clips" / "index.jsonl"
    out: dict[str, dict[str, Any]] = {}
    if not idx_path.is_file():
        return out
    for line in idx_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except Exception:
            continue
        if isinstance(row, dict):
            fn = str(row.get("fileName") or "").strip()
            if fn:
                out[fn] = row
    return out


def promote_manual_trim_to_ground_truth(
    root: Path,
    *,
    file_name: str,
    clip_path: Path | None = None,
    date_str: str = "",
    ex_id: str = "",
    ex_name: str = "",
    camera: str = "",
    logged_reps: float | int | None = None,
    trim_start_sec: float = 0.0,
    trim_end_sec: float | None = None,
    orig_dur_sec: float | None = None,
    idx_by_fn: dict[str, dict[str, Any]] | None = None,
    ground_truth_reps: float | int | None = None,
    source: str = "manual_trim",
    verdicts: Sequence[str] | None = None,
) -> bool:
    """Promote a confirmed manual trim or approved backfill into `audits/ground_truth_index.json`."""
    fn = str(file_name or "").strip()
    if not fn:
        return False
    clean_source = str(source or "manual_trim").strip() or "manual_trim"
    root = Path(root)
    audits_dir = root / "audits"
    idx_path = audits_dir / "ground_truth_index.json"
    idx_map: dict[str, Any] = {}
    if idx_path.is_file():
        try:
            loaded = json.loads(idx_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                idx_map = loaded
        except Exception:
            idx_map = {}

    for _k, existing in idx_map.items():
        if not isinstance(existing, dict):
            continue
        if str(existing.get("fileName") or "").strip() != fn:
            continue
        ex_src = str(existing.get("source") or existing.get("slug") or "").strip()
        if ex_src not in ("auto_verified", clean_source):
            return False

    dt = str(date_str or (clip_path.parent.name if clip_path is not None else "") or "").strip()
    vpath: Path | None = clip_path if (clip_path is not None and clip_path.is_file()) else None
    if vpath is None and dt and (root / "clips" / dt / fn).is_file():
        vpath = root / "clips" / dt / fn

    idx_map_fn = idx_by_fn if idx_by_fn is not None else _load_index_row_by_file(root)
    idx_row = idx_map_fn.get(fn, {})
    eff_ex_name = str(ex_name or idx_row.get("exName") or "").strip()
    eff_ex_id = str(ex_id or idx_row.get("exId") or "").strip() or (
        normalize_slug(eff_ex_name) if eff_ex_name else ""
    )
    eff_cam = str(camera or idx_row.get("camera") or "").strip()
    eff_logged = logged_reps if logged_reps is not None else idx_row.get("loggedReps")

    probed_dur = _probe_video_duration_sec(vpath) if vpath is not None else None
    eff_end = float(trim_end_sec) if trim_end_sec is not None else (
        probed_dur if probed_dur is not None else float(idx_row.get("durationSec") or 0.0)
    )
    eff_orig = float(orig_dur_sec) if orig_dur_sec is not None else (
        probed_dur if probed_dur is not None else eff_end
    )
    if eff_end <= 0.0:
        return False

    gt_key = f"{clean_source}|{fn}"
    prev = idx_map.get(gt_key) if isinstance(idx_map.get(gt_key), dict) else {}
    eff_gt_reps = ground_truth_reps if ground_truth_reps is not None else prev.get("groundTruthReps")
    eff_verdicts = [str(v).strip() for v in verdicts if str(v).strip()] if verdicts else [
        "backfill_approved" if clean_source == "backfill_approved" else "manual_trim_confirmed"
    ]
    entry = {
        "slug": clean_source,
        "date": dt or str(prev.get("date") or ""),
        "setKey": f"{clean_source}:{fn}",
        "exId": eff_ex_id,
        "exName": eff_ex_name,
        "camera": eff_cam,
        "fileName": fn,
        "autoStatus": "BACKFILL_APPROVED" if clean_source == "backfill_approved" else "MANUAL_TRIM",
        "loggedReps": eff_logged,
        "trimStartSec": round(float(trim_start_sec), 2),
        "trimEndSec": round(float(eff_end), 2),
        "origDurSec": round(float(eff_orig), 2),
        "groundTruthReps": eff_gt_reps,
        "verdicts": eff_verdicts,
        "source": clean_source,
        "updatedAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    compare_fields = (
        "date", "exId", "exName", "camera", "loggedReps", "groundTruthReps",
        "trimStartSec", "trimEndSec", "origDurSec", "source",
    )
    if prev and all(prev.get(f) == entry.get(f) for f in compare_fields):
        return False

    # Drop any superseded auto_verified entry for the same clip
    for k_old in [
        k for k, v in idx_map.items()
        if isinstance(v, dict) and str(v.get("fileName") or "").strip() == fn and str(v.get("source") or "") == "auto_verified"
    ]:
        idx_map.pop(k_old, None)

    idx_map[gt_key] = entry
    _atomic_write_json(idx_path, idx_map)
    return True


def remove_auto_ground_truth_for_file(
    root: Path,
    file_name: str,
    *,
    sources: tuple[str, ...] = ("auto_verified", "backfill_approved"),
) -> int:
    """Remove non-manual ground-truth entries for `file_name` (used when criticized/undone)."""
    fn = str(file_name or "").strip()
    if not fn:
        return 0
    idx_path = Path(root) / "audits" / "ground_truth_index.json"
    if not idx_path.is_file():
        return 0
    try:
        idx_map = json.loads(idx_path.read_text(encoding="utf-8"))
    except Exception:
        return 0
    if not isinstance(idx_map, dict):
        return 0
    drop_keys = [
        k for k, v in idx_map.items()
        if isinstance(v, dict)
        and str(v.get("fileName") or "").strip() == fn
        and str(v.get("source") or v.get("slug") or "").strip() in sources
    ]
    if not drop_keys:
        return 0
    for k in drop_keys:
        idx_map.pop(k, None)
    _atomic_write_json(idx_path, idx_map)
    return len(drop_keys)


def harvest_verified_audit_clips(
    root: Path,
    report: dict[str, Any],
    *,
    max_auto_per_bucket: int = 8,
) -> int:
    """Promote high-confidence clean audit clips (`OK` + exact logged rep match) into GT archives."""
    if not isinstance(report, dict) or report.get("skipped"):
        return 0
    root = Path(root)
    clips_dir = root / "clips"
    idx_path = root / "audits" / "ground_truth_index.json"
    idx_map: dict[str, Any] = {}
    if idx_path.is_file():
        try:
            loaded = json.loads(idx_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                idx_map = loaded
        except Exception:
            idx_map = {}

    _, _, rev_clips, clips_by_fn = _resolve_clip_lookup_maps(root)
    date_str = str(report.get("date") or "").strip()

    # Track files already holding sacred human ground-truth entries
    protected_files: set[str] = set()
    existing_auto_keys: dict[str, str] = {}
    for k, item in idx_map.items():
        if not isinstance(item, dict):
            continue
        fn_e = str(item.get("fileName") or "").strip()
        if not fn_e:
            continue
        src_e = str(item.get("source") or item.get("slug") or "").strip()
        if src_e in _HUMAN_GT_SOURCES or not src_e:
            protected_files.add(fn_e)
        elif src_e == "auto_verified":
            existing_auto_keys[fn_e] = k

    added = 0
    dirty = False
    for row in report.get("sets") or []:
        if not isinstance(row, dict):
            continue
        if str(row.get("status") or "").strip() != "OK":
            continue
        fn = str(row.get("fileName") or "").strip()
        if not fn or fn in protected_files or fn in existing_auto_keys:
            continue
        cam = str(row.get("camera") or "").strip()
        if not cam or cam.lower() == "smith wide":
            continue
        ex_name = str(row.get("exName") or "").strip()
        ex_id = str(row.get("exId") or "").strip() or (normalize_slug(ex_name) if ex_name else "")
        if not ex_id:
            continue
        raw_lr = row.get("loggedReps")
        raw_dr = row.get("repsDetected")
        try:
            lr = float(raw_lr) if raw_lr is not None else None
            dr = float(raw_dr) if raw_dr is not None else None
        except (TypeError, ValueError):
            continue
        if lr is None or dr is None or lr < 2.0 or abs(dr - lr) > 0.5:
            continue
        lead_d = float(row.get("leadDeadSec") or 0.0)
        tail_d = float(row.get("tailDeadSec") or 0.0)
        if lead_d > 2.5 or tail_d > 2.5:
            continue

        dt_row = date_str
        vpath: Path | None = None
        if dt_row and (clips_dir / dt_row / fn).is_file():
            vpath = clips_dir / dt_row / fn
        elif fn in clips_by_fn and clips_by_fn[fn].is_file():
            vpath = clips_by_fn[fn]
        elif fn in rev_clips and rev_clips[fn].is_file():
            vpath = rev_clips[fn]
        if vpath is None or not vpath.is_file():
            continue
        if not dt_row and _DATE_DIR_RE.fullmatch(vpath.parent.name):
            dt_row = vpath.parent.name

        clip_dur = float(row.get("clipDurSec") or (_probe_video_duration_sec(vpath) or 0.0))
        if clip_dur <= 1.0:
            continue

        gt_key = f"auto_verified|{fn}"
        idx_map[gt_key] = {
            "slug": "auto_verified",
            "date": dt_row,
            "setKey": str(row.get("setKey") or f"auto_verified:{fn}"),
            "exId": ex_id,
            "exName": ex_name,
            "camera": cam,
            "fileName": fn,
            "autoStatus": "OK",
            "loggedReps": int(round(lr)) if abs(lr - round(lr)) < 1e-6 else lr,
            "repsDetected": dr,
            "clipDurSec": round(clip_dur, 2),
            "groundTruthReps": int(round(lr)),
            "verdicts": ["CLEAN"],
            "source": "auto_verified",
            "updatedAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        existing_auto_keys[fn] = gt_key
        added += 1
        dirty = True

    if max_auto_per_bucket > 0:
        buckets: dict[tuple[str, str], list[tuple[str, str, str]]] = defaultdict(list)
        for k, item in idx_map.items():
            if not isinstance(item, dict):
                continue
            if str(item.get("source") or item.get("slug") or "") != "auto_verified":
                continue
            es = normalize_slug(str(item.get("exId") or item.get("exName") or ""))
            cs = normalize_slug(str(item.get("camera") or ""))
            buckets[(es, cs)].append((str(item.get("date") or ""), str(item.get("updatedAt") or ""), k))
        for _bkey, items in buckets.items():
            if len(items) > max_auto_per_bucket:
                items.sort()
                for _d, _u, old_k in items[: len(items) - max_auto_per_bucket]:
                    idx_map.pop(old_k, None)
                    dirty = True

    if dirty:
        _atomic_write_json(idx_path, idx_map)
    return added


def sync_manual_trims_to_ground_truth(root: Path) -> int:
    """Backfill/sync all valid entries in `calibration/manual_trims.jsonl` into `ground_truth_index.json`."""
    root = Path(root)
    trims_path = root / "calibration" / "manual_trims.jsonl"
    if not trims_path.is_file():
        return 0
    idx_by_fn = _load_index_row_by_file(root)
    latest_by_fn: dict[str, dict[str, Any]] = {}
    for line in trims_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except Exception:
            continue
        if isinstance(row, dict):
            fn = str(row.get("fileName") or "").strip()
            if fn:
                latest_by_fn[fn] = row

    promoted = 0
    for fn, row in latest_by_fn.items():
        dt = str(row.get("date") or "").strip()
        raw_p = Path(str(row.get("path") or "")) if row.get("path") else None
        vpath = raw_p if (raw_p is not None and raw_p.is_file()) else (root / "clips" / dt / fn if dt else None)
        if promote_manual_trim_to_ground_truth(
            root,
            file_name=fn,
            clip_path=vpath,
            date_str=dt,
            ex_id=str(row.get("exId") or ""),
            ex_name=str(row.get("exName") or ""),
            camera=str(row.get("camera") or ""),
            logged_reps=row.get("loggedReps"),
            trim_start_sec=float(row.get("trimStartSec") or 0.0),
            trim_end_sec=(float(row["trimEndSec"]) if row.get("trimEndSec") is not None else None),
            orig_dur_sec=(float(row["origDurSec"]) if row.get("origDurSec") is not None else None),
            idx_by_fn=idx_by_fn,
        ):
            promoted += 1
    return promoted


def extract_all_golden_samples(
    root: Path,
    *,
    model_path: str | Path | None = None,
    use_cache: bool = True,
) -> list[dict[str, Any]]:
    """Extract per-clip golden samples from `ground_truth_index.json` + `manual_trims.jsonl`."""
    root = Path(root)
    audits_dir = root / "audits"
    clips_dir = root / "clips"
    cal_dir = root / "calibration"
    cam_by_fn, cam_by_key, rev_clips, clips_by_fn = _resolve_clip_lookup_maps(root)
    idx_by_fn = _load_index_row_by_file(root)

    sources: list[dict[str, Any]] = []
    seen_files: set[str] = set()

    gt_path = audits_dir / "ground_truth_index.json"
    if gt_path.is_file():
        try:
            gt_raw = json.loads(gt_path.read_text(encoding="utf-8"))
        except Exception:
            gt_raw = {}
        ordered_gt = sorted(
            (
                (gt_key, item)
                for gt_key, item in gt_raw.items()
                if isinstance(item, dict)
            ),
            key=lambda kv: (1 if str(kv[1].get("slug") or "").strip() == "manual_trim" else 0, kv[0]),
        )
        for gt_key, item in ordered_gt:
            fn = str(item.get("fileName") or "").strip()
            if fn and fn in seen_files:
                continue
            verdicts = {str(v).strip().lower() for v in (item.get("verdicts") or [])}
            if verdicts & _BAD_VERDICTS:
                if fn:
                    seen_files.add(fn)
                continue
            dt = str(item.get("date") or "").strip()
            vpath: Path | None = None
            if fn and dt and (clips_dir / dt / fn).is_file():
                vpath = clips_dir / dt / fn
            elif fn and fn in clips_by_fn:
                vpath = clips_by_fn[fn]
            elif fn and fn in rev_clips:
                vpath = rev_clips[fn]
            if vpath is None or not vpath.is_file():
                continue
            if _DATE_DIR_RE.fullmatch(vpath.parent.name):
                dt = vpath.parent.name

            ex_id = str(item.get("exId") or "").strip()
            ex_name = str(item.get("exName") or "").strip()
            cam = str(item.get("camera") or cam_by_fn.get(fn) or cam_by_key.get(gt_key) or "").strip()
            if not cam:
                low_ex = f"{ex_id} {ex_name}".lower()
                if any(k in low_ex for k in ("sit up", "sit-up", "situp", "crunch")):
                    cam = sc.get_camera_name("leg")
                elif any(k in low_ex for k in ("smith", "bulgarian", "calf")):
                    cam = sc.get_camera_name("smith")
                else:
                    cam = sc.get_camera_name("rack")
            if fn:
                seen_files.add(fn)
            sources.append({
                "key": gt_key,
                "date": dt,
                "exId": ex_id,
                "exName": ex_name,
                "camera": cam,
                "videoPath": vpath,
                "trimStartSec": item.get("trimStartSec"),
                "trimEndSec": item.get("trimEndSec"),
                "origStartExtendSec": item.get("origStartExtendSec"),
                "origEndExtendSec": item.get("origEndExtendSec"),
                "gtReps": item.get("groundTruthReps") or item.get("loggedReps"),
            })

    trims_path = cal_dir / "manual_trims.jsonl"
    if trims_path.is_file():
        for line in trims_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except Exception:
                continue
            fn = str(row.get("fileName") or "").strip()
            if not fn or fn in seen_files:
                continue
            dt = str(row.get("date") or "").strip()
            vpath = Path(str(row.get("path") or ""))
            if not vpath.is_file() and dt:
                vpath = clips_dir / dt / fn
            if not vpath.is_file():
                continue
            seen_files.add(fn)
            row_idx = idx_by_fn.get(fn, {})
            sources.append({
                "key": f"trim|{fn}",
                "date": dt,
                "exId": str(row.get("exId") or row_idx.get("exId") or ""),
                "exName": str(row.get("exName") or row_idx.get("exName") or ""),
                "camera": str(row.get("camera") or cam_by_fn.get(fn) or ""),
                "videoPath": vpath,
                "trimStartSec": None,  # already trimmed on disk
                "trimEndSec": None,
                "gtReps": row.get("loggedReps") if row.get("loggedReps") is not None else row_idx.get("loggedReps"),
            })

    mname = ld.resolve_pose_model_path(model_path).name
    cache_path = cal_dir / "golden_samples_cache.json"
    cache_entries: dict[str, Any] = {}
    if use_cache and cache_path.is_file():
        try:
            loaded_cache = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(loaded_cache, dict) and isinstance(loaded_cache.get("entries"), dict):
                cache_entries = dict(loaded_cache["entries"])
        except Exception:
            cache_entries = {}
    new_cache_entries: dict[str, Any] = {}
    cache_dirty = False

    samples: list[dict[str, Any]] = []
    for src in sources:
        ex_hay = f"{src['exId']} {src['exName']} {src['camera']}".lower()
        pref_seated = any(k in ex_hay for k in ("seated", "leg machine", "sit up", "sit-up", "crunch"))
        vpath: Path = src["videoPath"]
        cache_key = ""
        if use_cache and vpath.is_file():
            try:
                st = vpath.stat()
                cache_key = (
                    f"{vpath.name}|{st.st_mtime_ns}|{st.st_size}|{mname}|"
                    f"{src['trimStartSec']}|{src['trimEndSec']}|{src['gtReps']}|{int(pref_seated)}|ch{len(ld._REP_CHANNELS)}"
                )
            except OSError:
                cache_key = ""

        feat: dict[str, Any] | None = None
        if use_cache and cache_key and cache_key in cache_entries and isinstance(cache_entries[cache_key], dict):
            cached_val = cache_entries[cache_key]
            if cached_val.get("_skip"):
                new_cache_entries[cache_key] = {"_skip": True}
                continue
            feat = dict(cached_val)
            if "startExtendSec" not in feat or "endExtendSec" not in feat:
                ts_raw = src.get("trimStartSec")
                te_raw = src.get("trimEndSec")
                try:
                    start_ext = max(0.0, -float(ts_raw)) if ts_raw is not None else 0.0
                except (TypeError, ValueError):
                    start_ext = 0.0
                end_ext = 0.0
                if te_raw is not None:
                    try:
                        te_f = float(te_raw)
                        cap_h = cv2.VideoCapture(str(vpath))
                        if cap_h.isOpened():
                            try:
                                fps_h = float(cap_h.get(cv2.CAP_PROP_FPS) or 25.0)
                                if fps_h <= 1.0 or fps_h > 120.0:
                                    fps_h = 25.0
                                nfr_h = int(cap_h.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
                                dur_h = (nfr_h / fps_h) if (fps_h > 0 and nfr_h > 0) else 0.0
                            finally:
                                cap_h.release()
                            if dur_h > 0.0:
                                end_ext = max(0.0, te_f - dur_h)
                    except (TypeError, ValueError):
                        end_ext = 0.0
                feat["startExtendSec"] = round(min(15.0, start_ext), 3)
                feat["endExtendSec"] = round(min(15.0, end_ext), 3)
                cache_dirty = True
            try:
                orig_se = float(src.get("origStartExtendSec") or 0.0)
            except (TypeError, ValueError):
                orig_se = 0.0
            try:
                orig_ee = float(src.get("origEndExtendSec") or 0.0)
            except (TypeError, ValueError):
                orig_ee = 0.0
            if orig_se > float(feat.get("startExtendSec") or 0.0):
                feat["startExtendSec"] = round(min(15.0, orig_se), 3)
                cache_dirty = True
            if orig_ee > float(feat.get("endExtendSec") or 0.0):
                feat["endExtendSec"] = round(min(15.0, orig_ee), 3)
                cache_dirty = True
            new_cache_entries[cache_key] = feat
        else:
            feat = extract_golden_sample(
                vpath,
                trim_start_sec=src["trimStartSec"],
                trim_end_sec=src["trimEndSec"],
                gt_reps=src["gtReps"],
                model_path=model_path,
                prefer_seated=pref_seated,
                orig_start_extend_sec=src.get("origStartExtendSec"),
                orig_end_extend_sec=src.get("origEndExtendSec"),
            )
            if use_cache and cache_key:
                new_cache_entries[cache_key] = feat if feat is not None else {"_skip": True}
                cache_dirty = True
        if feat is None:
            continue
        ex_slug = normalize_slug(src["exId"] or src["exName"])
        ex_name_slug = normalize_slug(src["exName"]) if src["exName"] else ex_slug
        cam_slug = normalize_slug(src["camera"])
        samples.append({
            "key": src["key"],
            "date": src["date"],
            "exId": src["exId"],
            "exName": src["exName"],
            "exSlug": ex_slug,
            "exNameSlug": ex_name_slug,
            "camera": src["camera"],
            "camSlug": cam_slug,
            **feat,
        })
    if use_cache and (cache_dirty or set(new_cache_entries.keys()) != set(cache_entries.keys())) and new_cache_entries:
        try:
            _atomic_write_json(cache_path, {"version": 1, "model": mname, "entries": new_cache_entries})
        except Exception:
            pass
    return samples


def _aggregate_group(group: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(group)
    ch_counts = Counter(str(g["channel"]) for g in group if g.get("channel"))
    dom_channels = [ch for ch, _ in ch_counts.most_common(2)]
    primary_ch = dom_channels[0] if dom_channels else "sh_y"

    # Per-channel calibrated prominence from median 10-90 excursion
    ch_prom: dict[str, float] = {}
    for attr, def_prom in DEFAULT_CHANNEL_PROM.items():
        amps = [
            float(g["channelAmps"][attr])
            for g in group
            if isinstance(g.get("channelAmps"), dict) and attr in g["channelAmps"]
        ]
        # Prefer actual extrema amplitude for the primary channel when available
        if attr == primary_ch:
            ext_amps = [float(g["medAmp"]) for g in group if g.get("channel") == attr and float(g.get("medAmp") or 0) > 0]
            if ext_amps:
                med_a = float(np.median(ext_amps))
                ch_prom[attr] = round(max(0.55 * def_prom, min(1.35 * def_prom, 0.44 * med_a)), 4)
                continue
        if amps:
            med_ex = float(np.median(amps))
            ch_prom[attr] = round(max(0.55 * def_prom, min(1.35 * def_prom, 0.36 * med_ex)), 4)

    cxs = [float(g["stationCx"]) for g in group]
    bhs = [float(g["medBh"]) for g in group]
    periods = [float(g["repPeriodSec"]) for g in group if float(g.get("repPeriodSec") or 0) > 0]
    leads = [float(g["leadOffsetSec"]) for g in group if g.get("leadOffsetSec") is not None]
    tails = [float(g["tailOffsetSec"]) for g in group if g.get("tailOffsetSec") is not None]

    med_per = float(np.median(periods)) if periods else 2.6
    min_half = round(max(0.26, min(1.10, med_per * 0.20)), 3)
    max_half = round(max(2.6, min(6.0, med_per * 1.45)), 3)

    # Average template waves for the primary channel
    waves = [
        np.asarray(g["templateWave"], dtype=np.float64)
        for g in group
        if g.get("channel") == primary_ch and isinstance(g.get("templateWave"), list) and len(g["templateWave"]) == _TEMPLATE_LEN
    ]
    tpl_out: list[float] | None = None
    if waves:
        mean_w = np.mean(np.stack(waves, axis=0), axis=0)
        nrm = float(np.linalg.norm(mean_w))
        if nrm > 1e-6:
            tpl_out = [round(float(v), 4) for v in (mean_w / nrm)]

    ordered = sorted(group, key=lambda g: (str(g.get("date") or ""), str(g.get("key") or "")))
    recent = ordered[-3:]
    ext_leads = [float(g.get("startExtendSec") or 0.0) for g in recent if float(g.get("startExtendSec") or 0.0) > 0.25]
    ext_tails = [float(g.get("endExtendSec") or 0.0) for g in recent if float(g.get("endExtendSec") or 0.0) > 0.25]
    station_extra_lead = round(min(3.0, float(np.median(ext_leads))), 3) if ext_leads else 0.0
    station_extra_tail = round(min(3.0, float(np.median(ext_tails))), 3) if ext_tails else 0.0

    return {
        "sampleCount": n,
        "active": n >= 2,
        "dominantChannels": dom_channels,
        "channelMinProm": ch_prom,
        "stationCx": round(float(np.median(cxs)), 4),
        "stationCxTol": round(max(0.10, float(np.std(cxs)) * 2.5 + 0.06), 4),
        "medBh": round(float(np.median(bhs)), 4),
        "repPeriodSec": round(med_per, 3),
        "minHalfSec": min_half,
        "maxHalfSec": max_half,
        "leadPadSec": round(max(0.35, min(2.5, float(np.median(leads)) if leads else 1.0)), 3),
        "tailPadSec": round(max(0.35, min(2.5, float(np.median(tails)) if tails else 1.0)), 3),
        "stationExtraLeadSec": station_extra_lead,
        "stationExtraTailSec": station_extra_tail,
        "templateWave": tpl_out,
    }


def aggregate_golden_samples(
    samples: Sequence[dict[str, Any]],
    *,
    exclude_keys: set[str] | None = None,
    exclude_dates: set[str] | None = None,
    model_name: str = "",
) -> dict[str, Any]:
    """Aggregate extracted clip samples into `(ex_slug|cam_slug)` and `(ex_slug|*)` profiles."""
    ex_k = exclude_keys or set()
    ex_d = exclude_dates or set()
    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    kept = 0
    for s in samples:
        if s.get("key") in ex_k or s.get("date") in ex_d:
            continue
        kept += 1
        slugs = {str(s["exSlug"])}
        if s.get("exNameSlug") and s["exNameSlug"] != s["exSlug"]:
            slugs.add(str(s["exNameSlug"]))
        cam_slug = str(s.get("camSlug") or "")
        for es in slugs:
            if cam_slug:
                buckets[f"{es}|{cam_slug}"].append(s)
            buckets[f"{es}|*"].append(s)

    profiles: dict[str, Any] = {}
    for k, grp in sorted(buckets.items()):
        profiles[k] = _aggregate_group(grp)

    return {
        "version": 1,
        "updatedAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "poseModel": model_name or ld.resolve_pose_model_path().name,
        "goldenClips": kept,
        "profiles": profiles,
    }


def save_pose_profiles(root: Path, doc: dict[str, Any]) -> Path:
    cal_dir = Path(root) / "calibration"
    cal_dir.mkdir(parents=True, exist_ok=True)
    out_path = cal_dir / "pose_profiles.json"
    tmp_path = cal_dir / ".pose_profiles.tmp"
    tmp_path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    os.replace(tmp_path, out_path)
    return out_path


def load_pose_profiles(root: Path) -> dict[str, Any]:
    path = Path(root) / "calibration" / "pose_profiles.json"
    if not path.is_file():
        return {"version": 1, "goldenClips": 0, "profiles": {}}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else {"version": 1, "goldenClips": 0, "profiles": {}}
    except Exception:
        return {"version": 1, "goldenClips": 0, "profiles": {}}


def build_pose_profiles(
    root: Path,
    *,
    model_path: str | Path | None = None,
    exclude_keys: set[str] | None = None,
    exclude_dates: set[str] | None = None,
    save: bool = True,
) -> dict[str, Any]:
    """Extract all verified samples and aggregate (and optionally persist) `pose_profiles.json`."""
    samples = extract_all_golden_samples(Path(root), model_path=model_path)
    mname = ld.resolve_pose_model_path(model_path).name
    doc = aggregate_golden_samples(
        samples,
        exclude_keys=exclude_keys,
        exclude_dates=exclude_dates,
        model_name=mname,
    )
    if save:
        save_pose_profiles(Path(root), doc)
    return doc


def lookup_pose_profile(
    profiles_doc: dict[str, Any] | None,
    *,
    ex_id: str = "",
    ex_name: str = "",
    camera: str = "",
) -> dict[str, Any] | None:
    """Resolve active calibrated profile, preferring `(ex, cam)` then `(ex, *)`."""
    if not isinstance(profiles_doc, dict):
        return None
    profs = profiles_doc.get("profiles") if isinstance(profiles_doc.get("profiles"), dict) else profiles_doc
    if not isinstance(profs, dict) or not profs:
        return None

    ex_cands: list[str] = []
    if ex_id and ex_id.strip():
        ex_cands.append(normalize_slug(ex_id))
    if ex_name and ex_name.strip():
        ns = normalize_slug(ex_name)
        if ns not in ex_cands:
            ex_cands.append(ns)
    cam_slug = normalize_slug(camera) if (camera and camera.strip()) else ""

    for es in ex_cands:
        if cam_slug:
            hit = profs.get(f"{es}|{cam_slug}")
            if isinstance(hit, dict) and hit.get("active"):
                return hit
    for es in ex_cands:
        hit = profs.get(f"{es}|*")
        if isinstance(hit, dict) and hit.get("active"):
            if cam_slug:
                # Never leak another camera's horizontal X position or framing height onto a new angle.
                out = dict(hit)
                out["stationCx"] = None
                out["stationCxTol"] = None
                out["medBh"] = None
                out["wildcardCameraFallback"] = True
                return out
            return hit
    return None


def lookup_station_pad_adjust(
    profiles_doc: dict[str, Any] | None,
    *,
    ex_id: str = "",
    ex_name: str = "",
    camera: str = "",
) -> tuple[float, float]:
    """Return learned extra (lead_sec, tail_sec) for station auto-clips from extended trims.

    Unlike `lookup_pose_profile`, this does NOT require `active=True` so even a single
    saved extended trim (`+/-15s` tape context) immediately teaches extra padding.
    """
    if not isinstance(profiles_doc, dict):
        return (0.0, 0.0)
    profs = profiles_doc.get("profiles") if isinstance(profiles_doc.get("profiles"), dict) else profiles_doc
    if not isinstance(profs, dict) or not profs:
        return (0.0, 0.0)

    ex_cands: list[str] = []
    if ex_id and ex_id.strip():
        ex_cands.append(normalize_slug(ex_id))
    if ex_name and ex_name.strip():
        ns = normalize_slug(ex_name)
        if ns not in ex_cands:
            ex_cands.append(ns)
    cam_slug = normalize_slug(camera) if (camera and camera.strip()) else ""

    hit: dict[str, Any] | None = None
    for es in ex_cands:
        if cam_slug:
            cand = profs.get(f"{es}|{cam_slug}")
            if isinstance(cand, dict):
                hit = cand
                break
    if hit is None:
        for es in ex_cands:
            cand = profs.get(f"{es}|*")
            if isinstance(cand, dict):
                hit = cand
                break
    if hit is None:
        return (0.0, 0.0)
    try:
        ex_lead = float(hit.get("stationExtraLeadSec") or 0.0)
    except (TypeError, ValueError):
        ex_lead = 0.0
    try:
        ex_tail = float(hit.get("stationExtraTailSec") or 0.0)
    except (TypeError, ValueError):
        ex_tail = 0.0
    return (max(0.0, min(3.0, ex_lead)), max(0.0, min(3.0, ex_tail)))


def record_manual_trim(
    root: Path,
    *,
    file_name: str,
    clip_path: Path | None = None,
    ex_id: str = "",
    ex_name: str = "",
    camera: str = "",
    logged_reps: float | int | None = None,
    trim_start_sec: float = 0.0,
    trim_end_sec: float | None = None,
    orig_dur_sec: float | None = None,
    promote_gt: bool = True,
) -> None:
    """Append a manual clip trim record to `calibration/manual_trims.jsonl` and auto-promote to GT."""
    if not file_name:
        return
    root = Path(root)
    cal_dir = root / "calibration"
    cal_dir.mkdir(parents=True, exist_ok=True)
    dt = clip_path.parent.name if clip_path is not None else ""
    eff_ex_id = ex_id.strip() or (normalize_slug(ex_name) if ex_name.strip() else "")
    row = {
        "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "fileName": file_name,
        "date": dt,
        "path": str(clip_path) if clip_path is not None else "",
        "exId": eff_ex_id,
        "exName": ex_name,
        "camera": camera,
        "loggedReps": logged_reps,
        **({"trimStartSec": round(float(trim_start_sec), 2)} if trim_end_sec is not None else {}),
        **({"trimEndSec": round(float(trim_end_sec), 2)} if trim_end_sec is not None else {}),
        **({"origDurSec": round(float(orig_dur_sec), 2)} if orig_dur_sec is not None else {}),
    }
    with (cal_dir / "manual_trims.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row) + "\n")
    if promote_gt:
        promote_manual_trim_to_ground_truth(
            root,
            file_name=file_name,
            clip_path=clip_path,
            date_str=dt,
            ex_id=eff_ex_id,
            ex_name=ex_name,
            camera=camera,
            logged_reps=logged_reps,
            trim_start_sec=trim_start_sec,
            trim_end_sec=trim_end_sec,
            orig_dur_sec=orig_dur_sec,
        )
