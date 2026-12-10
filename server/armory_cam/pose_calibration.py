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

import cv2
import numpy as np

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

import lift_detector as ld  # noqa: E402

DEFAULT_CHANNEL_PROM: dict[str, float] = {k: v for k, v in ld._REP_CHANNELS}
_BAD_VERDICTS = {"bogus", "wrong_exercise", "non_lift"}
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
    for attr, _ in ld._REP_CHANNELS:
        raw = np.array([getattr(pf, attr) for pf in pres], dtype=np.float64)
        interp = np.interp(times, p_times, raw) if len(pres) < len(pose_frames) else raw
        sm = ld._binomial_smooth(interp)
        chan_arrays[attr] = sm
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

    t_first = float(times[int(ext[0][0])])
    t_last = float(times[int(ext[-1][0])])
    lead_off = max(0.0, t_first - s_sec) if trim_start_sec is not None else 1.0
    tail_off = max(0.0, e_sec - t_last) if trim_end_sec is not None else 1.0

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
        "templateWave": tpl_wave,
    }


def _resolve_clip_lookup_maps(root: Path) -> tuple[dict[str, str], dict[str, str], dict[str, Path]]:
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
    return cam_by_fn, cam_by_key, rev_clips


def extract_all_golden_samples(
    root: Path,
    *,
    model_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Extract per-clip golden samples from `ground_truth_index.json` + `manual_trims.jsonl`."""
    root = Path(root)
    audits_dir = root / "audits"
    clips_dir = root / "clips"
    cal_dir = root / "calibration"
    cam_by_fn, cam_by_key, rev_clips = _resolve_clip_lookup_maps(root)

    sources: list[dict[str, Any]] = []
    seen_files: set[str] = set()

    gt_path = audits_dir / "ground_truth_index.json"
    if gt_path.is_file():
        try:
            gt_raw = json.loads(gt_path.read_text(encoding="utf-8"))
        except Exception:
            gt_raw = {}
        for gt_key, item in gt_raw.items():
            if not isinstance(item, dict):
                continue
            verdicts = {str(v).strip().lower() for v in (item.get("verdicts") or [])}
            if verdicts & _BAD_VERDICTS:
                continue
            fn = str(item.get("fileName") or "").strip()
            dt = str(item.get("date") or "").strip()
            vpath: Path | None = None
            if fn and dt and (clips_dir / dt / fn).is_file():
                vpath = clips_dir / dt / fn
            elif fn and fn in rev_clips:
                vpath = rev_clips[fn]
            if vpath is None or not vpath.is_file():
                continue

            ex_id = str(item.get("exId") or "").strip()
            ex_name = str(item.get("exName") or "").strip()
            cam = cam_by_fn.get(fn) or cam_by_key.get(gt_key) or ""
            if not cam:
                low_ex = f"{ex_id} {ex_name}".lower()
                if any(k in low_ex for k in ("sit up", "sit-up", "situp", "crunch")):
                    cam = "Leg Machine Cam"
                elif any(k in low_ex for k in ("smith", "bulgarian", "calf")):
                    cam = "Smith Cam"
                else:
                    cam = "Rack Cam"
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
            sources.append({
                "key": f"trim|{fn}",
                "date": dt,
                "exId": str(row.get("exId") or ""),
                "exName": str(row.get("exName") or ""),
                "camera": str(row.get("camera") or cam_by_fn.get(fn) or ""),
                "videoPath": vpath,
                "trimStartSec": None,  # already trimmed on disk
                "trimEndSec": None,
                "gtReps": row.get("loggedReps"),
            })

    samples: list[dict[str, Any]] = []
    for src in sources:
        ex_hay = f"{src['exId']} {src['exName']} {src['camera']}".lower()
        pref_seated = any(k in ex_hay for k in ("seated", "leg machine", "sit up", "sit-up", "crunch"))
        feat = extract_golden_sample(
            src["videoPath"],
            trim_start_sec=src["trimStartSec"],
            trim_end_sec=src["trimEndSec"],
            gt_reps=src["gtReps"],
            model_path=model_path,
            prefer_seated=pref_seated,
        )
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
            return hit
    return None


def record_manual_trim(
    root: Path,
    *,
    file_name: str,
    clip_path: Path | None = None,
    ex_id: str = "",
    ex_name: str = "",
    camera: str = "",
    logged_reps: float | int | None = None,
) -> None:
    """Append a manual clip trim record to `calibration/manual_trims.jsonl`."""
    if not file_name:
        return
    cal_dir = Path(root) / "calibration"
    cal_dir.mkdir(parents=True, exist_ok=True)
    row = {
        "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "fileName": file_name,
        "date": clip_path.parent.name if clip_path is not None else "",
        "path": str(clip_path) if clip_path is not None else "",
        "exId": ex_id,
        "exName": ex_name,
        "camera": camera,
        "loggedReps": logged_reps,
    }
    with (cal_dir / "manual_trims.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row) + "\n")
