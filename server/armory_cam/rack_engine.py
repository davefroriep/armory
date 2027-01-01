"""RackEngine (`RC` / `RA` / `RR`) versioned sidecar contracts & universal engine facade.

Locks the three clean, versioned sidecar contracts shared by Armory Fit and RackClip:
  - **RC (`clip.json`, `rackengine.clip.v1`)**: Clip segmentation, source/camera metadata,
    media geometry, trim/unrack/rerack windows, lift context, and detection summary.
  - **RA (`analytics.json`, `rackengine.analytics.v1`)**: Backward-compatible superset of
    Armory Fit's `ClipAnalytics` v1 (`detectedReps`, per-rep `startSec`/`turnSec`/`endSec`/
    `upSec`/`downSec`/`pauseSec`/`durSec`, `slowdownPct`, `unilateral`) plus optional
    normalized `barPath[]` (`{t, x, y, conf, source}`).
  - **RR (`load.json`, `rackengine.load.v1`)**: Optional read-only weight / plate / stack
    load-reading seam (uses `station_config` bar tare weights; does NOT modify active
    Weight Plate Detection WIP modules).

All isolated RackClip session outputs persist through the 3-method `StorageAdapter`
(`LocalDiskStore("S:/ArmoryCam/rackclip_sessions")` by default), keeping Step 3 Buddy
Phone-Cam Web Beta completely separate from Dave's personal `S:\\ArmoryCam\\clips\\`.
"""

from __future__ import annotations

from contextlib import contextmanager, nullcontext
import math
from pathlib import Path
import re
import time
from typing import Any, Iterator, Sequence
import uuid

import cv2
import numpy as np

try:
    from . import bar_tracker as bt
    from . import clip_analytics as ca
    from . import lift_detector as ld
    from . import pose_backends as pb
    from . import station_config as sc
    from .storage_adapter import (
        DEFAULT_RACKCLIP_SESSIONS_ROOT,
        LocalDiskStore,
        StorageAdapter,
        save_json_object,
    )
except ImportError:
    import bar_tracker as bt  # type: ignore[no-redef]
    import clip_analytics as ca  # type: ignore[no-redef]
    import lift_detector as ld  # type: ignore[no-redef]
    import pose_backends as pb  # type: ignore[no-redef]
    import station_config as sc  # type: ignore[no-redef]
    from storage_adapter import (  # type: ignore[no-redef]
        DEFAULT_RACKCLIP_SESSIONS_ROOT,
        LocalDiskStore,
        StorageAdapter,
        save_json_object,
    )

CLIP_SCHEMA_ID = "rackengine.clip.v1"
ANALYTICS_SCHEMA_ID = "rackengine.analytics.v1"
LOAD_SCHEMA_ID = "rackengine.load.v1"
SCHEMA_VERSION = 1

VALID_SOURCE_KINDS = ("dvr", "phone_stream", "upload", "legacy")
VALID_ANALYTICS_MODES = ("reps", "hold", "none")
VALID_BAR_PATH_SOURCES = ("marker", "flow", "wrist", "hip", "bar_det")
VALID_LOAD_STATUSES = ("ok", "shadow", "occluded", "unsupported", "pending")
VALID_EQUIPMENT = ("bb", "smith", "cable", "machine", "db", "bw", "other")

MAX_BAR_PATH_POINTS = 600


def _sanitize_id(raw: str | None, prefix: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", str(raw or "").strip()).strip("_")
    return cleaned or f"{prefix}_{uuid.uuid4().hex[:10]}"


def _parse_optional_finite_float(
    raw: Any,
    field_name: str,
    *,
    allow_zero: bool = True,
) -> float | None:
    """Parse optional numeric input strictly, rejecting bool/NaN/Inf/negative garbage."""
    if raw is None:
        return None
    if isinstance(raw, bool):
        raise ValueError(f"{field_name} must be a finite number")
    if isinstance(raw, str) and not raw.strip():
        return None
    try:
        fv = float(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must be a finite number") from exc
    if not math.isfinite(fv):
        raise ValueError(f"{field_name} must be a finite number")
    if fv < 0.0:
        raise ValueError(f"{field_name} must be >= 0")
    if fv == 0.0 and not allow_zero:
        return None
    return fv


def _probe_video_geometry(video_path: Path) -> dict[str, Any]:
    out = {"fps": 24.0, "width": 0, "height": 0, "durationSec": 0.0, "bytes": 0}
    if not video_path.is_file():
        return out
    try:
        out["bytes"] = int(video_path.stat().st_size)
    except OSError:
        pass
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return out
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 24.0)
        if fps <= 1.0 or fps > 120.0:
            fps = 24.0
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        nf = float(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0)
        dur = (nf / fps) if (nf > 0 and fps > 0) else 0.0
        out["fps"] = round(fps, 3)
        out["width"] = w
        out["height"] = h
        out["durationSec"] = round(dur, 2)
    finally:
        cap.release()
    return out


# ---------------------------------------------------------------------------
# Normalized `barPath[]` helper (optional field on `RA` `analytics.json`)
# ---------------------------------------------------------------------------

def build_bar_path_samples(
    times: Sequence[float] | np.ndarray,
    xs_norm: Sequence[float] | np.ndarray,
    ys_norm: Sequence[float] | np.ndarray,
    *,
    confs: Sequence[float] | np.ndarray | None = None,
    source: str = "marker",
    max_hz: float = 12.0,
    max_points: int = MAX_BAR_PATH_POINTS,
) -> list[dict[str, Any]]:
    """Build compact, normalized `[0..1]` `barPath[]` samples capped at `<= max_points`."""
    t_arr = np.asarray(times, dtype=np.float64)
    x_arr = np.asarray(xs_norm, dtype=np.float64)
    y_arr = np.asarray(ys_norm, dtype=np.float64)
    n = min(len(t_arr), len(x_arr), len(y_arr))
    if n == 0:
        return []
    c_arr = np.asarray(confs, dtype=np.float64) if confs is not None else None
    src = source if source in VALID_BAR_PATH_SOURCES else "flow"

    min_dt = (1.0 / max(1.0, float(max_hz))) if max_hz > 0 else 0.0
    selected: list[int] = []
    last_t = -1e9
    for i in range(n):
        tv = float(t_arr[i])
        xv = float(x_arr[i])
        yv = float(y_arr[i])
        if not (math.isfinite(tv) and math.isfinite(xv) and math.isfinite(yv)):
            continue
        if tv - last_t >= min_dt - 1e-6 or i == n - 1:
            selected.append(i)
            last_t = tv

    if len(selected) > max_points:
        idxs = np.linspace(0, len(selected) - 1, max_points).round().astype(int)
        selected = [selected[int(k)] for k in idxs]

    out: list[dict[str, Any]] = []
    for i in selected:
        conf_v = float(c_arr[i]) if (c_arr is not None and i < len(c_arr) and math.isfinite(float(c_arr[i]))) else 1.0
        out.append({
            "t": round(max(0.0, float(t_arr[i])), 3),
            "x": round(max(0.0, min(1.0, float(x_arr[i]))), 4),
            "y": round(max(0.0, min(1.0, float(y_arr[i]))), 4),
            "conf": round(max(0.0, min(1.0, conf_v)), 3),
            "source": src,
        })
    return out


def extract_bar_path_from_track(trk: dict[str, Any] | None) -> list[dict[str, Any]] | None:
    """Convert a `bar_tracker.extract_equipment_track` dict into normalized `barPath[]` points."""
    if not isinstance(trk, dict):
        return None
    times = trk.get("times")
    roi = trk.get("roiNorm")
    if times is None or roi is None or len(roi) != 4:
        return None
    x0, y0, x1, y1 = (float(roi[0]), float(roi[1]), float(roi[2]), float(roi[3]))
    rw = max(1e-6, x1 - x0)
    rh = max(1e-6, y1 - y0)

    mx = trk.get("markerX")
    my = trk.get("markerY")
    roi_w = float(trk.get("roiW") or 0.0)
    roi_h = float(trk.get("roiH") or 0.0)
    if trk.get("markerUsed") and mx is not None and my is not None and roi_w > 0 and roi_h > 0:
        xs = x0 + (np.asarray(mx, dtype=np.float64) / roi_w) * rw
        ys = y0 + (np.asarray(my, dtype=np.float64) / roi_h) * rh
        pts = build_bar_path_samples(times, xs, ys, source="marker")
        return pts or None

    y_sig = trk.get("yDetrend")
    if y_sig is not None and roi_h > 0 and roi_w > 0:
        arr = np.asarray(y_sig, dtype=np.float64)
        axis = str(trk.get("axis") or "y").strip().lower()
        if axis == "x":
            xs = (x0 + 0.5 * rw) + (arr / roi_w) * rw
            ys = np.full(len(arr), y0 + 0.5 * rh, dtype=np.float64)
        else:
            ys = (y0 + 0.5 * rh) + (arr / roi_h) * rh
            xs = np.full(len(arr), x0 + 0.5 * rw, dtype=np.float64)
        pts = build_bar_path_samples(times, xs, ys, confs=np.full(len(arr), 0.75), source="flow")
        return pts or None
    return None


_HIP_BAR_PATH_KEYS: tuple[str, ...] = (
    "squat",
    "lunge",
    "split-squat",
    "split squat",
    "bulgarian",
    "deadlift",
    "romanian",
    "rdl",
    "stiff-leg",
    "stiff leg",
    "hinge",
    "good morning",
    "good-morning",
    "hip thrust",
    "hip-thrust",
    "glute bridge",
    "glute-bridge",
    "glute-ham",
    "glute ham",
    "step-up",
    "step up",
    "stepup",
    "calf raise",
    "calf-raise",
    "leg press",
    "leg-press",
    "hack squat",
    "hack-squat",
    "back extension",
    "back-extension",
    "hyperextension",
    "leg extension",
    "leg-extension",
    "leg curl",
    "leg-curl",
)

_WRIST_BAR_PATH_KEYS: tuple[str, ...] = (
    "bench",
    "press",
    "push-up",
    "pushup",
    "push up",
    "dip",
    "row",
    "pull-up",
    "pullup",
    "pull up",
    "chin-up",
    "chinup",
    "chin up",
    "pulldown",
    "pull-down",
    "pull down",
    "curl",
    "pushdown",
    "push-down",
    "push down",
    "tricep",
    "bicep",
    "fly",
    "flye",
    "lateral raise",
    "lateral-raise",
    "front raise",
    "front-raise",
    "rear delt",
    "rear-delt",
    "face pull",
    "face-pull",
    "upright",
    "shrug",
    "skull",
    "extension",
    "clean",
    "snatch",
    "jerk",
    "swing",
)


def select_pose_bar_path_channel(
    pose_frames: Sequence[Any],
    *,
    ex_id: str = "",
    ex_name: str = "",
    equipment: str = "",
    detected_method: str = "",
) -> str:
    """Choose `'hip'` vs `'wrist'` for Zero-ROI / pose bar-path tracking.

    Uses tagged/detected exercise name first (lower-body/squat/hinge/lunge -> `'hip'`,
    pressing/pulling/rows/curls -> `'wrist'`), falling back to hip-vs-wrist vertical
    oscillation dominance on the pose sequence when untagged.
    """
    hay = f"{ex_id} {ex_name}".lower().strip()
    if hay:
        # Check lower-body/hip movements BEFORE upper-body so e.g. 'leg press' / 'back extension' / 'leg curl' map to hip
        if any(k in hay for k in _HIP_BAR_PATH_KEYS):
            return "hip"
        if any(k in hay for k in _WRIST_BAR_PATH_KEYS):
            return "wrist"

    pres = [pf for pf in pose_frames if getattr(pf, "present", False)]
    if len(pres) < 3:
        return "wrist"

    w_pres = [pf for pf in pres if float(getattr(pf, "wrist_conf", 0.0) or 0.0) >= 0.20 and float(getattr(pf, "wrist_y", 0.0) or 0.0) > 0.0]
    if len(w_pres) < 3:
        return "hip"

    def _span90(vals: Sequence[float]) -> float:
        if len(vals) < 3:
            return 0.0
        arr = np.asarray(vals, dtype=np.float64)
        return float(np.percentile(arr, 95) - np.percentile(arr, 5))

    hip_span = _span90([float(getattr(pf, "hip_y", 0.0) or 0.0) for pf in pres])
    sh_span = _span90([float(getattr(pf, "sh_y", 0.0) or 0.0) for pf in pres])
    wrist_span = _span90([float(getattr(pf, "wrist_y", 0.0) or 0.0) for pf in w_pres])
    wrist_rel_sh_span = _span90([
        float(getattr(pf, "wrist_y", 0.0) or 0.0) - float(getattr(pf, "sh_y", 0.0) or 0.0)
        for pf in w_pres
    ])
    knee_span = _span90([float(getattr(pf, "knee_ang", 170.0) or 170.0) for pf in pres])
    elbow_span = _span90([float(getattr(pf, "elbow_ang", 150.0) or 150.0) for pf in pres])
    torso_span = _span90([float(getattr(pf, "torso_ang", 0.0) or 0.0) for pf in pres])
    med_w2s = float(np.median([float(getattr(pf, "wrist_to_sh_y", 0.5) or 0.5) for pf in w_pres]))

    # Overhead hanging / pressing (pull-ups, OHP) -> wrist
    if med_w2s <= -0.15 and elbow_span >= 40.0 and knee_span < 35.0:
        return "wrist"
    # Squat / lunge pattern: significant hip drop + knee flexion with hands moving primarily with torso
    if hip_span >= 0.075 and knee_span >= 28.0 and wrist_rel_sh_span <= max(0.08, 0.75 * max(hip_span, sh_span)):
        return "hip"
    # Hinge / RDL / deadlift pattern: strong torso incline + shoulder travel with relatively straight arms
    if hip_span >= 0.04 and torso_span >= 25.0 and sh_span >= 0.10 and elbow_span < 35.0 and wrist_rel_sh_span < 0.65 * sh_span:
        return "hip"
    # Direct hip vertical dominance over independent wrist travel
    if hip_span >= 0.07 and hip_span >= wrist_rel_sh_span * 1.15 and hip_span >= wrist_span * 0.65:
        return "hip"
    if detected_method == "pose_v2:hip_y" and hip_span >= 0.06 and wrist_rel_sh_span <= hip_span * 1.15:
        return "hip"
    return "wrist"


def extract_bar_path_from_pose(
    pose_frames: Sequence[Any],
    *,
    channel: str = "wrist",
) -> list[dict[str, Any]] | None:
    """Build normalized `barPath[]` from `lift_detector.PoseFrame` sequence (Zero-ROI / phone cams)."""
    ts: list[float] = []
    xs: list[float] = []
    ys: list[float] = []
    confs: list[float] = []
    use_wrist = channel == "wrist"
    for pf in pose_frames:
        if not getattr(pf, "present", False):
            continue
        if use_wrist:
            wc = float(getattr(pf, "wrist_conf", 0.0) or 0.0)
            if wc < 0.20:
                continue
            wx_direct = float(getattr(pf, "wrist_x", 0.0) or 0.0)
            if wx_direct > 0.0:
                cx = wx_direct
            else:
                # `wrist_to_sh_x` is normalized by `max(0.08, torso_len)` — unscale back to [0..1] screen width
                t_len = max(0.08, float(getattr(pf, "torso_len", 0.2) or 0.2))
                base_cx = float(getattr(pf, "torso_cx", 0.0) or getattr(pf, "cx", 0.5))
                cx = base_cx + float(getattr(pf, "wrist_to_sh_x", 0.0) or 0.0) * t_len
            wy = float(getattr(pf, "wrist_y", 0.0) or 0.0)
            if wy <= 0.0:
                continue
            ts.append(float(pf.t))
            xs.append(cx)
            ys.append(wy)
            confs.append(wc)
        else:
            hy = float(getattr(pf, "hip_y", 0.0) or 0.0)
            if hy <= 0.0:
                continue
            hx = float(getattr(pf, "hip_x", 0.0) or 0.0)
            if hx <= 0.0:
                hx = float(getattr(pf, "torso_cx", 0.0) or getattr(pf, "cx", 0.5) or 0.5)
            ts.append(float(pf.t))
            xs.append(hx)
            ys.append(hy)
            confs.append(0.85)
    if len(ts) < 3:
        return None
    pts = build_bar_path_samples(ts, xs, ys, confs=confs, source=("wrist" if use_wrist else "hip"))
    return pts or None


# ---------------------------------------------------------------------------
# Sidecar Builders (`RC`: clip.json, `RA`: analytics.json, `RR`: load.json)
# ---------------------------------------------------------------------------

def build_clip_sidecar(
    *,
    clip_id: str,
    session_id: str,
    file_name: str,
    storage_key: str = "",
    url: str = "",
    source_kind: str = "dvr",
    camera: str = "",
    station: str | None = None,
    zero_roi: bool = False,
    pose_backend: str = "yolo11n-pose",
    mime: str = "video/mp4",
    bytes_size: int = 0,
    fps: float = 24.0,
    width: int = 0,
    height: int = 0,
    duration_sec: float = 0.0,
    has_audio: bool = True,
    start_ms: int | None = None,
    end_ms: int | None = None,
    trim_start_sec: float = 0.0,
    trim_end_sec: float | None = None,
    unrack_sec: float | None = None,
    rerack_sec: float | None = None,
    ex_id: str = "",
    ex_name: str = "",
    set_id: str | None = None,
    logged_reps: int | float | None = None,
    logged_weight_lb: float | None = None,
    equipment: str = "other",
    detector: str = "none",
    confidence: float = 0.0,
    rep_count: float = 0.0,
    low_rep_verified: bool = False,
    failed_attempt: bool = False,
    is_hold: bool = False,
    is_unilateral: bool = False,
    analytics_key: str | None = None,
    load_key: str | None = None,
    created_at_ms: int | None = None,
) -> dict[str, Any]:
    """Assemble canonical `RC` (`clip.json`, `rackengine.clip.v1`) document."""
    now_ms = int(created_at_ms if created_at_ms is not None else time.time() * 1000)
    eff_dur = round(max(0.0, float(duration_sec)), 2)
    eff_trim_s = round(max(0.0, float(trim_start_sec)), 2)
    eff_trim_e = round(max(eff_trim_s, float(trim_end_sec if trim_end_sec is not None else eff_dur)), 2)
    eff_kind = source_kind if source_kind in VALID_SOURCE_KINDS else "upload"
    eff_eq = equipment if equipment in VALID_EQUIPMENT else "other"

    return {
        "schema": CLIP_SCHEMA_ID,
        "v": SCHEMA_VERSION,
        "module": "RC",
        "clipId": str(clip_id),
        "sessionId": str(session_id),
        "createdAtMs": now_ms,
        "source": {
            "kind": eff_kind,
            "camera": str(camera or ""),
            "station": station,
            "zeroRoi": bool(zero_roi),
            "poseBackend": str(pose_backend or "yolo11n-pose"),
        },
        "media": {
            "fileName": str(file_name),
            "storageKey": str(storage_key or ""),
            "url": str(url or ""),
            "mime": str(mime or "video/mp4"),
            "bytes": max(0, int(bytes_size)),
            "fps": round(max(0.0, float(fps)), 3),
            "width": max(0, int(width)),
            "height": max(0, int(height)),
            "durationSec": eff_dur,
            "hasAudio": bool(has_audio),
        },
        "window": {
            "startMs": int(start_ms) if start_ms is not None else None,
            "endMs": int(end_ms) if end_ms is not None else None,
            "trimStartSec": eff_trim_s,
            "trimEndSec": eff_trim_e,
            "unrackSec": round(float(unrack_sec), 2) if unrack_sec is not None else None,
            "rerackSec": round(float(rerack_sec), 2) if rerack_sec is not None else None,
        },
        "lift": {
            "exId": str(ex_id or ""),
            "exName": str(ex_name or ""),
            "setId": str(set_id) if set_id else None,
            "loggedReps": int(round(float(logged_reps))) if (logged_reps is not None and float(logged_reps) > 0) else None,
            "loggedWeightLb": round(float(logged_weight_lb), 2) if (logged_weight_lb is not None and float(logged_weight_lb) >= 0) else None,
            "equipment": eff_eq,
        },
        "detection": {
            "detector": str(detector or "none"),
            "confidence": round(max(0.0, min(1.0, float(confidence))), 3),
            "repCount": round(max(0.0, float(rep_count)), 2),
            "lowRepVerified": bool(low_rep_verified),
            "failedAttempt": bool(failed_attempt),
            "isHold": bool(is_hold),
            "isUnilateral": bool(is_unilateral),
        },
        "sidecars": {
            "analyticsKey": analytics_key,
            "loadKey": load_key,
        },
    }


def build_analytics_sidecar(
    base_analytics: dict[str, Any],
    *,
    clip_id: str | None = None,
    pose_backend: str | None = None,
    bar_path: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Wrap/upgrade a `clip_analytics` v1 payload into locked `RA` (`analytics.json`, `rackengine.analytics.v1`)."""
    doc = dict(base_analytics)
    doc["schema"] = ANALYTICS_SCHEMA_ID
    doc["v"] = int(doc.get("v") or SCHEMA_VERSION)
    doc["module"] = "RA"
    if clip_id is not None:
        doc["clipId"] = str(clip_id)
    if pose_backend is not None:
        doc["poseBackend"] = str(pose_backend)
    if bar_path:
        doc["barPath"] = list(bar_path)
    return doc


def build_load_sidecar(
    *,
    clip_id: str,
    status: str = "pending",
    station: str | None = None,
    equipment: str = "other",
    unit: str = "lb",
    bar_tare_lb: float | None = None,
    plates_per_side_lb: Sequence[float] | None = None,
    total_lb: float | None = None,
    raw_lb: float | None = None,
    confidence: float = 0.0,
    method: str = "none",
    read_only: bool = True,
    logged_weight_lb: float | None = None,
    notes: Sequence[str] = (),
    stations_path: str | Path | None = None,
    analyzed_at_ms: int | None = None,
) -> dict[str, Any]:
    """Assemble canonical `RR` (`load.json`, `rackengine.load.v1`) optional weight-reader seam."""
    eff_status = status if status in VALID_LOAD_STATUSES else "pending"
    eff_eq = equipment if equipment in VALID_EQUIPMENT else "other"
    if bar_tare_lb is None:
        tare_key = station or eff_eq
        eff_tare = sc.get_bar_tare_lb(tare_key, default=0.0, path=stations_path)
    else:
        eff_tare = max(0.0, float(bar_tare_lb))

    plates = [round(float(p), 2) for p in (plates_per_side_lb or []) if float(p) > 0]
    eff_total = round(float(total_lb), 2) if total_lb is not None else None
    if eff_total is None and plates and eff_eq in ("bb", "smith"):
        eff_total = round(eff_tare + 2.0 * sum(plates), 2)

    delta_lb: float | None = None
    mismatch = False
    if eff_total is not None and logged_weight_lb is not None and float(logged_weight_lb) > 0:
        delta_lb = round(eff_total - float(logged_weight_lb), 2)
        mismatch = abs(delta_lb) >= 1.0 and float(confidence) >= 0.92 and eff_status == "ok"

    return {
        "schema": LOAD_SCHEMA_ID,
        "v": SCHEMA_VERSION,
        "module": "RR",
        "clipId": str(clip_id),
        "analyzedAtMs": int(analyzed_at_ms if analyzed_at_ms is not None else time.time() * 1000),
        "status": eff_status,
        "readOnly": bool(read_only),
        "station": station,
        "equipment": eff_eq,
        "unit": str(unit or "lb"),
        "barTareLb": round(eff_tare, 2),
        "platesPerSideLb": plates,
        "totalLb": eff_total,
        "rawLb": round(float(raw_lb), 2) if raw_lb is not None else None,
        "confidence": round(max(0.0, min(1.0, float(confidence))), 3),
        "method": str(method or "none"),
        "loggedWeightLb": round(float(logged_weight_lb), 2) if logged_weight_lb is not None else None,
        "mismatchDeltaLb": delta_lb,
        "mismatchFlag": bool(mismatch),
        "notes": [str(n) for n in notes if str(n).strip()],
    }


def from_plate_reader_result(
    clip_id: str,
    reader_result: dict[str, Any] | None,
    *,
    logged_weight_lb: float | None = None,
    stations_path: str | Path | None = None,
) -> dict[str, Any] | None:
    """Adapt an existing `plate_reader` dict into a `rackengine.load.v1` sidecar without modifying `plate_reader.py`."""
    if not isinstance(reader_result, dict):
        return None
    station = reader_result.get("station")
    st_low = str(station or "").lower()
    eq = "cable" if "cable" in st_low else ("machine" if "marcy" in st_low else ("smith" if "smith" in st_low else ("bb" if "barbell" in st_low else "other")))
    ok = bool(reader_result.get("ok"))
    shadow = bool(reader_result.get("shadow")) or (reader_result.get("notify") is False and ok)
    status = "shadow" if shadow else ("ok" if ok else ("occluded" if "occlud" in str(reader_result.get("reason", "")).lower() else "unsupported"))
    notes = [str(reader_result["reason"])] if reader_result.get("reason") else []
    return build_load_sidecar(
        clip_id=clip_id,
        status=status,
        station=str(station) if station else None,
        equipment=eq,
        total_lb=reader_result.get("weightLb") if reader_result.get("weightLb") is not None else reader_result.get("weight_lb"),
        raw_lb=reader_result.get("rawLb") if reader_result.get("rawLb") is not None else reader_result.get("raw_lb"),
        confidence=float(reader_result.get("confidence") or 0.0),
        method=str(reader_result.get("method") or (f"{st_low}_ruler" if st_low else "plate_reader")),
        read_only=True,
        logged_weight_lb=logged_weight_lb,
        notes=notes,
        stations_path=stations_path,
    )


# ---------------------------------------------------------------------------
# Strict Sidecar Validators (`(ok, errors)`)
# ---------------------------------------------------------------------------

def _is_finite_number(raw: Any) -> bool:
    """Return True strictly for finite int/float values (explicitly rejecting bool/NaN/Inf)."""
    return not isinstance(raw, bool) and isinstance(raw, (int, float)) and math.isfinite(float(raw))


def _is_non_negative_int(raw: Any) -> bool:
    """Return True strictly for non-negative int values (explicitly rejecting bool)."""
    return not isinstance(raw, bool) and isinstance(raw, int) and raw >= 0


def validate_clip_sidecar(doc: Any) -> tuple[bool, list[str]]:
    errs: list[str] = []
    if not isinstance(doc, dict):
        return False, ["clip.json must be a JSON object"]
    if doc.get("schema") != CLIP_SCHEMA_ID:
        errs.append(f"schema must be {CLIP_SCHEMA_ID!r}")
    if isinstance(doc.get("v"), bool) or doc.get("v") != SCHEMA_VERSION:
        errs.append(f"v must be {SCHEMA_VERSION}")
    if doc.get("module") != "RC":
        errs.append("module must be 'RC'")
    if not str(doc.get("clipId") or "").strip():
        errs.append("clipId is required")
    if not str(doc.get("sessionId") or "").strip():
        errs.append("sessionId is required")
    created_ms = doc.get("createdAtMs")
    if created_ms is not None and (not _is_finite_number(created_ms) or float(created_ms) < 0.0):
        errs.append("createdAtMs must be a finite number >= 0")
    src = doc.get("source")
    if not isinstance(src, dict) or src.get("kind") not in VALID_SOURCE_KINDS:
        errs.append(f"source.kind must be one of {VALID_SOURCE_KINDS}")
    media = doc.get("media")
    if not isinstance(media, dict) or not str(media.get("fileName") or "").strip():
        errs.append("media.fileName is required")
    else:
        for int_k in ("bytes", "width", "height"):
            iv = media.get(int_k)
            if iv is not None and not _is_non_negative_int(iv):
                errs.append(f"media.{int_k} must be an integer >= 0")
        for num_k in ("fps", "durationSec"):
            nv = media.get(num_k)
            if nv is not None and (not _is_finite_number(nv) or float(nv) < 0.0):
                errs.append(f"media.{num_k} must be a finite number >= 0")
    win = doc.get("window")
    if not isinstance(win, dict):
        errs.append("window object is required")
    else:
        for ms_k in ("startMs", "endMs"):
            mv = win.get(ms_k)
            if mv is not None and not _is_finite_number(mv):
                errs.append(f"window.{ms_k} must be a finite number")
        ts = win.get("trimStartSec")
        te = win.get("trimEndSec")
        if not _is_finite_number(ts) or not _is_finite_number(te):
            errs.append("window.trimStartSec and window.trimEndSec must be finite numbers")
        elif float(ts) < 0.0 or float(te) < float(ts):
            errs.append("window.trimEndSec must be >= window.trimStartSec >= 0")
        for opt_k in ("unrackSec", "rerackSec"):
            ov = win.get(opt_k)
            if ov is not None and (not _is_finite_number(ov) or float(ov) < 0.0):
                errs.append(f"window.{opt_k} must be a finite number >= 0")
        ur = win.get("unrackSec")
        rr = win.get("rerackSec")
        if _is_finite_number(ur) and _is_finite_number(rr) and float(rr) < float(ur):
            errs.append("window.rerackSec must be >= window.unrackSec")
    lift = doc.get("lift")
    if lift is not None:
        if not isinstance(lift, dict):
            errs.append("lift must be an object when provided")
        else:
            eq = lift.get("equipment")
            if eq is not None and eq not in VALID_EQUIPMENT:
                errs.append(f"lift.equipment must be one of {VALID_EQUIPMENT}")
            for lk in ("loggedReps", "loggedWeightLb"):
                lv = lift.get(lk)
                if lv is not None and (not _is_finite_number(lv) or float(lv) < 0.0):
                    errs.append(f"lift.{lk} must be a finite number >= 0")
    det = doc.get("detection")
    if not isinstance(det, dict):
        errs.append("detection object is required")
    else:
        d_conf = det.get("confidence")
        if d_conf is not None and (not _is_finite_number(d_conf) or not (0.0 <= float(d_conf) <= 1.0)):
            errs.append("detection.confidence must be a finite number in [0, 1]")
        d_reps = det.get("repCount")
        if d_reps is not None and (not _is_finite_number(d_reps) or float(d_reps) < 0.0):
            errs.append("detection.repCount must be a finite number >= 0")
    return len(errs) == 0, errs


def validate_analytics_sidecar(doc: Any) -> tuple[bool, list[str]]:
    errs: list[str] = []
    if not isinstance(doc, dict):
        return False, ["analytics.json must be a JSON object"]
    if doc.get("schema") not in (None, ANALYTICS_SCHEMA_ID):
        errs.append(f"schema must be {ANALYTICS_SCHEMA_ID!r} (or omitted for legacy v1)")
    if isinstance(doc.get("v"), bool) or not isinstance(doc.get("v"), int) or int(doc["v"]) < 1:
        errs.append("v must be an integer >= 1")
    if doc.get("mode") not in VALID_ANALYTICS_MODES:
        errs.append(f"mode must be one of {VALID_ANALYTICS_MODES}")
    if isinstance(doc.get("detectedReps"), bool) or not isinstance(doc.get("detectedReps"), int) or int(doc["detectedReps"]) < 0:
        errs.append("detectedReps must be an integer >= 0")
    conf = doc.get("confidence")
    if conf is not None and (not _is_finite_number(conf) or not (0.0 <= float(conf) <= 1.0)):
        errs.append("confidence must be a finite number in [0, 1]")
    for nonneg_k in (
        "clipDurSec",
        "loggedReps",
        "firstRepStartSec",
        "lastRepEndSec",
        "workDurSec",
        "avgCycleSec",
        "avgUpSec",
        "avgDownSec",
        "avgPauseSec",
        "fastestUpSec",
        "lastUpSec",
    ):
        nv = doc.get(nonneg_k)
        if nv is not None and (not _is_finite_number(nv) or float(nv) < 0.0):
            errs.append(f"{nonneg_k} must be a finite number >= 0")
    spct = doc.get("slowdownPct")
    if spct is not None and not _is_finite_number(spct):
        errs.append("slowdownPct must be a finite number")
    an_ms = doc.get("analyzedAtMs")
    if an_ms is not None and (not _is_finite_number(an_ms) or float(an_ms) < 0.0):
        errs.append("analyzedAtMs must be a finite number >= 0")
    reps = doc.get("reps")
    if not isinstance(reps, list):
        errs.append("reps must be a list")
    else:
        for idx, r in enumerate(reps):
            if not isinstance(r, dict):
                errs.append(f"reps[{idx}] must be an object")
                continue
            for k in ("n", "startSec", "turnSec", "endSec", "durSec", "upSec", "downSec", "pauseSec"):
                v = r.get(k)
                if not _is_finite_number(v):
                    errs.append(f"reps[{idx}].{k} must be a finite number")
                elif k != "n" and float(v) < 0.0:
                    errs.append(f"reps[{idx}].{k} must be >= 0")
            rs = r.get("startSec")
            re_ = r.get("endSec")
            if _is_finite_number(rs) and _is_finite_number(re_) and float(re_) < float(rs):
                errs.append(f"reps[{idx}].endSec must be >= reps[{idx}].startSec")
    bp = doc.get("barPath")
    if bp is not None:
        if not isinstance(bp, list):
            errs.append("barPath must be a list when provided")
        else:
            for idx, pt in enumerate(bp):
                if not isinstance(pt, dict):
                    errs.append(f"barPath[{idx}] must be an object")
                    continue
                for k in ("t", "x", "y", "conf"):
                    v = pt.get(k)
                    if not _is_finite_number(v):
                        errs.append(f"barPath[{idx}].{k} must be a finite number")
                tv = pt.get("t")
                if _is_finite_number(tv) and float(tv) < 0.0:
                    errs.append(f"barPath[{idx}].t must be >= 0")
                xv = pt.get("x")
                if _is_finite_number(xv) and not (0.0 <= float(xv) <= 1.0):
                    errs.append(f"barPath[{idx}].x must be in [0, 1]")
                yv = pt.get("y")
                if _is_finite_number(yv) and not (0.0 <= float(yv) <= 1.0):
                    errs.append(f"barPath[{idx}].y must be in [0, 1]")
                cv = pt.get("conf")
                if _is_finite_number(cv) and not (0.0 <= float(cv) <= 1.0):
                    errs.append(f"barPath[{idx}].conf must be in [0, 1]")
                if pt.get("source") not in VALID_BAR_PATH_SOURCES:
                    errs.append(f"barPath[{idx}].source invalid: {pt.get('source')!r}")
    return len(errs) == 0, errs


def validate_load_sidecar(doc: Any) -> tuple[bool, list[str]]:
    errs: list[str] = []
    if not isinstance(doc, dict):
        return False, ["load.json must be a JSON object"]
    if doc.get("schema") != LOAD_SCHEMA_ID:
        errs.append(f"schema must be {LOAD_SCHEMA_ID!r}")
    if isinstance(doc.get("v"), bool) or doc.get("v") != SCHEMA_VERSION:
        errs.append(f"v must be {SCHEMA_VERSION}")
    if doc.get("module") != "RR":
        errs.append("module must be 'RR'")
    if not str(doc.get("clipId") or "").strip():
        errs.append("clipId is required")
    an_ms = doc.get("analyzedAtMs")
    if an_ms is not None and (not _is_finite_number(an_ms) or float(an_ms) < 0.0):
        errs.append("analyzedAtMs must be a finite number >= 0")
    if doc.get("status") not in VALID_LOAD_STATUSES:
        errs.append(f"status must be one of {VALID_LOAD_STATUSES}")
    if doc.get("equipment") not in VALID_EQUIPMENT:
        errs.append(f"equipment must be one of {VALID_EQUIPMENT}")
    tare = doc.get("barTareLb")
    if not _is_finite_number(tare) or float(tare) < 0.0:
        errs.append("barTareLb must be a finite number >= 0")
    plates = doc.get("platesPerSideLb")
    if not isinstance(plates, list):
        errs.append("platesPerSideLb must be a list")
    else:
        for idx, pv in enumerate(plates):
            if not _is_finite_number(pv) or float(pv) <= 0.0:
                errs.append(f"platesPerSideLb[{idx}] must be a finite number > 0")
    for opt_k in ("totalLb", "rawLb", "loggedWeightLb"):
        ov = doc.get(opt_k)
        if ov is not None and (not _is_finite_number(ov) or float(ov) < 0.0):
            errs.append(f"{opt_k} must be a finite number >= 0")
    delta_v = doc.get("mismatchDeltaLb")
    if delta_v is not None and not _is_finite_number(delta_v):
        errs.append("mismatchDeltaLb must be a finite number")
    conf = doc.get("confidence")
    if conf is not None and (not _is_finite_number(conf) or not (0.0 <= float(conf) <= 1.0)):
        errs.append("confidence must be a finite number in [0, 1]")
    return len(errs) == 0, errs


def get_schema_descriptors() -> dict[str, Any]:
    """Return machine-readable contract metadata for `/api/clips/rackengine/schemas`."""
    return {
        "engine": "RackEngine",
        "version": SCHEMA_VERSION,
        "modules": {
            "RC": {"name": "RackClip", "file": "clip.json", "schema": CLIP_SCHEMA_ID},
            "RA": {"name": "RackAnalytics", "file": "analytics.json", "schema": ANALYTICS_SCHEMA_ID},
            "RR": {"name": "RackReader", "file": "load.json", "schema": LOAD_SCHEMA_ID, "optional": True},
        },
        "enums": {
            "sourceKind": list(VALID_SOURCE_KINDS),
            "analyticsMode": list(VALID_ANALYTICS_MODES),
            "barPathSource": list(VALID_BAR_PATH_SOURCES),
            "loadStatus": list(VALID_LOAD_STATUSES),
            "equipment": list(VALID_EQUIPMENT),
        },
        "storageAdapter": {
            "methods": ["save_file", "get_url", "delete_file"],
            "defaultRoot": str(DEFAULT_RACKCLIP_SESSIONS_ROOT),
            "keyLayout": "sessions/<sessionId>/<clipId>/{clip.mp4,clip.json,analytics.json,load.json}",
        },
    }


# ---------------------------------------------------------------------------
# RackEngine Facade (isolated pose backend + station config + StorageAdapter)
# ---------------------------------------------------------------------------

class RackEngine:
    """Universal auto-clip & kinematics facade decoupled from Dave's personal `clips/` store."""

    def __init__(
        self,
        *,
        storage: StorageAdapter | None = None,
        pose_backend: str | Path | None = None,
        stations_path: str | Path | None = None,
    ) -> None:
        self.storage: StorageAdapter = storage if storage is not None else LocalDiskStore()
        self.pose_backend_spec = pb.normalize_backend_name(pose_backend)
        self.stations_path = Path(stations_path) if stations_path is not None else None

    @contextmanager
    def _activate_pose_backend(self, backend_spec: str | Path | None = None) -> Iterator[pb.PoseBackend]:
        """Thread-locally bind `lift_detector` & `bar_tracker` to `backend_spec` without hijacking live DVR threads."""
        spec_name = pb.normalize_backend_name(backend_spec or self.pose_backend_spec)
        with ca._POSE_EXEC_LOCK:
            backend = pb.get_pose_backend(spec_name)
            dev = "cuda:0" if "cuda" in backend.provider.lower() else "cpu"
            prev_ld = ld.set_thread_pose_model(backend)
            prev_bt_model, prev_bt_dev = bt.set_thread_pose_veto_model(backend, dev)
            try:
                yield backend
            finally:
                ld.set_thread_pose_model(prev_ld)
                bt.set_thread_pose_veto_model(prev_bt_model, prev_bt_dev)

    def analyze_clip(
        self,
        video_path: str | Path,
        *,
        clip_id: str | None = None,
        session_id: str = "standalone",
        source_kind: str = "upload",
        camera: str = "",
        ex_id: str = "",
        ex_name: str = "",
        ex_type: str = "",
        equipment: str = "other",
        set_id: str | None = None,
        logged_reps: float | int | str | None = None,
        logged_weight_lb: float | int | str | None = None,
        zero_roi: bool = False,
        pose_backend: str | Path | None = None,
        include_bar_path: bool = True,
        include_load_seam: bool = False,
        persist: bool = False,
        copy_video_to_store: bool = False,
        storage_key: str = "",
        media_url: str = "",
        out_artifacts: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Analyze one clip through `RackEngine` (`RC` + `RA` + optional `RR`) with zero mutation to `clips/`."""
        p = Path(video_path)
        if not p.is_file():
            raise FileNotFoundError(f"Clip video not found: {p}")

        eff_logged_reps = _parse_optional_finite_float(logged_reps, "loggedReps", allow_zero=False)
        eff_logged_weight = _parse_optional_finite_float(logged_weight_lb, "loggedWeightLb", allow_zero=True)

        eff_clip_id = _sanitize_id(clip_id or p.stem, "rc")
        eff_sess_id = _sanitize_id(session_id, "sess")
        eff_backend = pb.normalize_backend_name(pose_backend or self.pose_backend_spec)
        geom = _probe_video_geometry(p)
        eff_cam = "" if zero_roi else str(camera or "")
        station = None if zero_roi else sc.resolve_station_for_camera(
            eff_cam,
            ex_id=ex_id,
            ex_name=ex_name,
            equip=equipment,
            mode="analytics",
            path=self.stations_path,
        )

        bar_path: list[dict[str, Any]] | None = None
        cal_profile: dict[str, Any] | None = None
        if not zero_roi:
            profs = ca._load_profiles_map()
            cal_profile = ca._lookup_cal_profile(profs, ex_id, ex_name, eff_cam)

        artifacts: dict[str, Any] = {}
        is_known_hold = ca.is_hold_exercise(ex_id, ex_name, ex_type)
        backend_ctx = nullcontext() if is_known_hold else self._activate_pose_backend(eff_backend)
        with backend_ctx:
            raw_analytics = ca.analyze_clip_file(
                p,
                ex_id=ex_id,
                ex_name=ex_name,
                camera=eff_cam,
                ex_type=ex_type,
                logged_reps=eff_logged_reps,
                cal_profile=cal_profile,
                stations_path=self.stations_path,
                zero_roi=zero_roi,
                out_artifacts=(artifacts if ((include_bar_path or out_artifacts is not None) and not is_known_hold) else None),
            )
            if raw_analytics is None:
                raw_analytics = ca.summarize_reps_payload(
                    [],
                    clip_path=p,
                    clip_dur_sec=geom["durationSec"],
                    ex_id=ex_id,
                    ex_name=ex_name,
                    camera=eff_cam,
                    method="none",
                    confidence=0.0,
                    logged_reps=eff_logged_reps,
                )

            if include_bar_path and raw_analytics.get("mode") != "hold":
                meth = str(raw_analytics.get("method") or "")
                if meth.startswith("bar_tracker:") and artifacts.get("bar_track") is not None:
                    bar_path = extract_bar_path_from_track(artifacts["bar_track"])
                if bar_path is None and artifacts.get("pose_frames"):
                    pf = artifacts["pose_frames"]
                    pref_ch = select_pose_bar_path_channel(
                        pf,
                        ex_id=ex_id,
                        ex_name=ex_name,
                        equipment=equipment,
                        detected_method=meth,
                    )
                    alt_ch = "wrist" if pref_ch == "hip" else "hip"
                    bar_path = extract_bar_path_from_pose(pf, channel=pref_ch) or extract_bar_path_from_pose(pf, channel=alt_ch)
                if bar_path is None and station and meth.startswith("bar_tracker:"):
                    try:
                        trk = bt.extract_equipment_track(
                            p,
                            station,
                            min_reps=1.0 if int(raw_analytics.get("detectedReps") or 0) <= 2 else 2.0,
                            use_nvdec=True,
                            stations_path=self.stations_path,
                        )
                        bar_path = extract_bar_path_from_track(trk)
                    except Exception:
                        bar_path = None
                if bar_path is None and geom["durationSec"] > 0.4 and not artifacts.get("pose_frames"):
                    try:
                        pf, _times = ca._read_pose_frames(p, sample_hz=6.0, cal_profile=cal_profile)
                        artifacts["pose_frames"] = pf
                        pref_ch = select_pose_bar_path_channel(
                            pf,
                            ex_id=ex_id,
                            ex_name=ex_name,
                            equipment=equipment,
                            detected_method=meth,
                        )
                        alt_ch = "wrist" if pref_ch == "hip" else "hip"
                        bar_path = extract_bar_path_from_pose(pf, channel=pref_ch) or extract_bar_path_from_pose(pf, channel=alt_ch)
                    except Exception:
                        bar_path = None
        if out_artifacts is not None:
            out_artifacts.update(artifacts)

        analytics_doc = build_analytics_sidecar(
            raw_analytics,
            clip_id=eff_clip_id,
            pose_backend=eff_backend,
            bar_path=bar_path,
        )

        load_doc: dict[str, Any] | None = None
        if include_load_seam:
            load_doc = build_load_sidecar(
                clip_id=eff_clip_id,
                status="pending",
                station=station,
                equipment=equipment,
                logged_weight_lb=eff_logged_weight,
                stations_path=self.stations_path,
            )

        eff_storage_key = str(storage_key or "").strip()
        eff_media_url = str(media_url or "").strip()
        if eff_storage_key and not eff_media_url:
            eff_media_url = self.storage.get_url(eff_storage_key)

        clip_doc = build_clip_sidecar(
            clip_id=eff_clip_id,
            session_id=eff_sess_id,
            file_name=p.name,
            storage_key=eff_storage_key,
            url=eff_media_url,
            source_kind=source_kind,
            camera=eff_cam,
            station=station,
            zero_roi=zero_roi,
            pose_backend=eff_backend,
            bytes_size=geom["bytes"],
            fps=geom["fps"],
            width=geom["width"],
            height=geom["height"],
            duration_sec=geom["durationSec"],
            unrack_sec=analytics_doc.get("firstRepStartSec"),
            rerack_sec=analytics_doc.get("lastRepEndSec"),
            ex_id=str(analytics_doc.get("exId") or ex_id),
            ex_name=ex_name,
            set_id=set_id,
            logged_reps=eff_logged_reps,
            logged_weight_lb=eff_logged_weight,
            equipment=equipment,
            detector=str(analytics_doc.get("method") or "none"),
            confidence=float(analytics_doc.get("confidence") or 0.0),
            rep_count=float(analytics_doc.get("detectedReps") or 0.0),
            low_rep_verified=(1 <= int(analytics_doc.get("detectedReps") or 0) <= 2),
            is_hold=(analytics_doc.get("mode") == "hold"),
            is_unilateral=bool(analytics_doc.get("unilateral")),
        )

        urls: dict[str, str] = {}
        if persist:
            urls = self.save_sidecars(
                eff_sess_id,
                eff_clip_id,
                clip_doc=clip_doc,
                analytics_doc=analytics_doc,
                load_doc=load_doc,
                video_path=(p if copy_video_to_store else None),
            )

        return {
            "clip": clip_doc,
            "analytics": analytics_doc,
            "load": load_doc,
            "urls": urls,
        }

    def save_sidecars(
        self,
        session_id: str,
        clip_id: str,
        *,
        clip_doc: dict[str, Any],
        analytics_doc: dict[str, Any] | None = None,
        load_doc: dict[str, Any] | None = None,
        video_path: str | Path | None = None,
    ) -> dict[str, str]:
        """Persist `clip.mp4` (optional) + `clip.json` / `analytics.json` / `load.json` via `StorageAdapter`."""
        sid = _sanitize_id(session_id, "sess")
        cid = _sanitize_id(clip_id, "rc")
        prefix = f"sessions/{sid}/{cid}"
        urls: dict[str, str] = {}

        if video_path is not None:
            src_p = Path(video_path)
            target_key = f"{prefix}/clip.mp4"
            same_file = False
            if isinstance(self.storage, LocalDiskStore):
                try:
                    dest_p = self.storage.resolve_local_path(target_key)
                    same_file = dest_p.is_file() and dest_p.resolve() == src_p.resolve()
                except Exception:
                    same_file = False
            vkey = target_key if same_file else self.storage.save_file(target_key, src_p, content_type="video/mp4")
            vurl = self.storage.get_url(vkey)
            clip_doc.setdefault("media", {})["storageKey"] = vkey
            clip_doc["media"]["url"] = vurl
            urls["video"] = vurl
        else:
            existing_url = str((clip_doc.get("media") or {}).get("url") or "").strip()
            if existing_url:
                urls["video"] = existing_url

        if analytics_doc is not None:
            ok_a, errs_a = validate_analytics_sidecar(analytics_doc)
            if not ok_a:
                raise ValueError(f"Invalid analytics.json: {'; '.join(errs_a)}")
            akey = save_json_object(self.storage, f"{prefix}/analytics.json", analytics_doc)
            clip_doc.setdefault("sidecars", {})["analyticsKey"] = akey
            urls["analytics"] = self.storage.get_url(akey)

        if load_doc is not None:
            ok_l, errs_l = validate_load_sidecar(load_doc)
            if not ok_l:
                raise ValueError(f"Invalid load.json: {'; '.join(errs_l)}")
            lkey = save_json_object(self.storage, f"{prefix}/load.json", load_doc)
            clip_doc.setdefault("sidecars", {})["loadKey"] = lkey
            urls["load"] = self.storage.get_url(lkey)

        ok_c, errs_c = validate_clip_sidecar(clip_doc)
        if not ok_c:
            raise ValueError(f"Invalid clip.json: {'; '.join(errs_c)}")
        ckey = save_json_object(self.storage, f"{prefix}/clip.json", clip_doc)
        urls["clip"] = self.storage.get_url(ckey)
        return urls

    def delete_clip_artifacts(self, session_id: str, clip_id: str) -> dict[str, bool]:
        """Delete all persisted artifacts for `(session_id, clip_id)` through `StorageAdapter`."""
        sid = _sanitize_id(session_id, "sess")
        cid = _sanitize_id(clip_id, "rc")
        prefix = f"sessions/{sid}/{cid}"
        return {
            name: self.storage.delete_file(f"{prefix}/{name}")
            for name in ("clip.mp4", "clip.json", "analytics.json", "load.json")
        }
