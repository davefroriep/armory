"""Native 25 fps equipment/bar-motion tracker for Landmark 1 A-tier precision clipping.

Tracks fixed-plane bar sleeves (Rack Barbell, Smith Machine) or cable weight stacks
directly inside station ROIs using optional neon sleeve marker auto-lock with a
zero-ML bare-steel Farneback vertical flow + active rest-frame symmetry fallback.
Enforces `> 2` full periodic rep cycles before snapping boundaries to `+/- 250 ms`
around exact first/last equipment movement.
"""

from __future__ import annotations

import math
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Iterator

import cv2
import numpy as np

try:
    from . import pose_backends as _pb
    from . import station_config as _sc
except ImportError:
    import pose_backends as _pb  # type: ignore[no-redef]
    import station_config as _sc  # type: ignore[no-redef]

# Normalized (x0, y0, x1, y1) ROIs loaded from S:\ArmoryCam\stations.json (with safe defaults)
STATION_ROIS: dict[str, tuple[float, float, float, float]] = _sc.get_station_rois()

# Secondary fallback ROIs when primary side/arm/pulley is occluded or foreshortened
STATION_FALLBACK_ROIS: dict[str, tuple[float, float, float, float]] = _sc.get_station_fallback_rois()


def _stations_disk_sig(stations_path: str | Path | None = None) -> tuple[str, int, int]:
    p = _sc.resolve_stations_path(stations_path)
    try:
        st = p.stat()
        return (str(p), int(st.st_mtime_ns), int(st.st_size))
    except OSError:
        return (str(p), -1, -1)


_STATIONS_MTIME_SIG: tuple[str, int, int] = _stations_disk_sig()
_STATIONS_SYNC_LOCK = threading.Lock()


def reload_station_rois(stations_path: str | Path | None = None) -> None:
    """Refresh `STATION_ROIS` and `STATION_FALLBACK_ROIS` in place from `stations.json`."""
    global _STATIONS_MTIME_SIG
    with _STATIONS_SYNC_LOCK:
        STATION_ROIS.clear()
        STATION_ROIS.update(_sc.get_station_rois(stations_path))
        STATION_FALLBACK_ROIS.clear()
        STATION_FALLBACK_ROIS.update(_sc.get_station_fallback_rois(stations_path))
        if stations_path is None:
            _STATIONS_MTIME_SIG = _stations_disk_sig()


def _sync_station_rois_if_changed() -> None:
    """Hot-reload `STATION_ROIS`/`STATION_FALLBACK_ROIS` when `stations.json` changes on disk."""
    global _STATIONS_MTIME_SIG
    sig = _stations_disk_sig()
    if sig != _STATIONS_MTIME_SIG:
        with _STATIONS_SYNC_LOCK:
            if sig != _STATIONS_MTIME_SIG:
                _STATIONS_MTIME_SIG = sig
                STATION_ROIS.clear()
                STATION_ROIS.update(_sc.get_station_rois())
                STATION_FALLBACK_ROIS.clear()
                STATION_FALLBACK_ROIS.update(_sc.get_station_fallback_rois())


def get_effective_station_rois(
    stations_path: str | Path | None = None,
) -> dict[str, tuple[float, float, float, float]]:
    """Return active station ROIs (explicit `stations_path` override or mtime-synced global dict)."""
    if stations_path is not None:
        return _sc.get_station_rois(stations_path)
    _sync_station_rois_if_changed()
    return STATION_ROIS


def get_effective_station_fallback_rois(
    stations_path: str | Path | None = None,
) -> dict[str, tuple[float, float, float, float]]:
    """Return active fallback station ROIs (explicit `stations_path` override or mtime-synced global dict)."""
    if stations_path is not None:
        return _sc.get_station_fallback_rois(stations_path)
    _sync_station_rois_if_changed()
    return STATION_FALLBACK_ROIS

POSE_MODEL_DIR = Path(r"S:\ArmoryCam\models\pose")
DEFAULT_POSE_VETO_MODEL = POSE_MODEL_DIR / "yolo11n-pose.pt"
_REPO_POSE_MODEL = Path(__file__).resolve().parents[2] / "yolo11n-pose.pt"
_POSE_VETO_CACHE: dict[str, Any] = {"loaded": False, "model": None, "device": "cpu", "path": ""}
_POSE_OVERRIDE_PATH: Path | str | None = None
_THREAD_POSE_VETO = threading.local()


def set_thread_pose_veto_model(model: Any | None, device: str | None = None) -> tuple[Any | None, str | None]:
    """Bind a thread-local pose veto backend override (isolates RackEngine from live DVR threads)."""
    prev = (getattr(_THREAD_POSE_VETO, "model", None), getattr(_THREAD_POSE_VETO, "device", None))
    _THREAD_POSE_VETO.model = model
    _THREAD_POSE_VETO.device = device
    return prev


def set_pose_veto_model_override(model_path: str | Path | None) -> None:
    """Set (or clear) the pose model/backend override used by `bar_tracker` and reset cache."""
    global _POSE_OVERRIDE_PATH
    if model_path is None:
        _POSE_OVERRIDE_PATH = None
    else:
        raw = str(model_path).strip()
        if _pb.is_onnx_backend_spec(raw):
            _POSE_OVERRIDE_PATH = _pb.normalize_backend_name(raw)
        else:
            cand = Path(raw)
            _POSE_OVERRIDE_PATH = (POSE_MODEL_DIR / cand.name) if (not cand.is_absolute() and cand.parent == Path(".")) else cand
    _POSE_VETO_CACHE["loaded"] = False
    _POSE_VETO_CACHE["model"] = None
    _POSE_VETO_CACHE["path"] = ""


def _resolve_pose_model_path() -> Path | str | None:
    env_raw = (
        _POSE_OVERRIDE_PATH
        if _POSE_OVERRIDE_PATH is not None
        else (os.environ.get("ARMORY_POSE_BACKEND") or os.environ.get("ARMORY_POSE_MODEL") or "").strip()
    )
    if env_raw:
        raw_s = str(env_raw).strip()
        if _pb.is_onnx_backend_spec(raw_s):
            return _pb.normalize_backend_name(raw_s)
        cand = Path(raw_s)
        if not cand.is_absolute() and cand.parent == Path("."):
            cand = POSE_MODEL_DIR / cand.name
        if cand.is_file():
            return cand
        return cand
    for cand in (DEFAULT_POSE_VETO_MODEL, _REPO_POSE_MODEL):
        if cand.is_file():
            return cand
    return None


def _get_pose_veto_model() -> tuple[Any | None, str]:
    """Lazy-load shared CUDA pose instance (YOLO or ONNX backend) for pull-up veto and DB wrist tracking."""
    tl_model = getattr(_THREAD_POSE_VETO, "model", None)
    if tl_model is not None:
        tl_dev = str(getattr(_THREAD_POSE_VETO, "device", None) or "cpu")
        return tl_model, tl_dev
    mpath = _resolve_pose_model_path()
    mpath_str = str(mpath) if mpath is not None else ""
    if _POSE_VETO_CACHE["loaded"] and _POSE_VETO_CACHE.get("path", "") == mpath_str:
        return _POSE_VETO_CACHE["model"], str(_POSE_VETO_CACHE["device"])
    _POSE_VETO_CACHE["loaded"] = True
    _POSE_VETO_CACHE["path"] = mpath_str
    try:
        if mpath is None:
            return None, "cpu"
        if isinstance(mpath, str) and _pb.is_onnx_backend_spec(mpath):
            backend = _pb.get_pose_backend(mpath)
            dev = "cuda:0" if "cuda" in backend.provider.lower() else "cpu"
            _POSE_VETO_CACHE["model"] = backend
            _POSE_VETO_CACHE["device"] = dev
            return backend, dev
        # Share the single cached YOLO/ONNX instance & device resolver with lift_detector to save ~700 MB VRAM.
        try:
            try:
                from . import lift_detector as _ld  # type: ignore
            except ImportError:
                import lift_detector as _ld  # type: ignore

            _POSE_VETO_CACHE["model"] = _ld.get_pose_model(mpath)
            _POSE_VETO_CACHE["device"] = _ld._resolve_pose_device()
            return _POSE_VETO_CACHE["model"], str(_POSE_VETO_CACHE["device"])
        except Exception:
            pass

        backend = _pb.get_pose_backend(mpath)
        dev = "cuda:0" if "cuda" in backend.provider.lower() else "cpu"
        _POSE_VETO_CACHE["model"] = backend
        _POSE_VETO_CACHE["device"] = dev
    except Exception:
        _POSE_VETO_CACHE["model"] = None
    return _POSE_VETO_CACHE["model"], str(_POSE_VETO_CACHE["device"])


def _inspect_smith_pose_and_tail(
    video_path: Path,
    ext_list: list[tuple[int, float, str]],
    times: np.ndarray,
    *,
    window_start_sec: float = 0.0,
    wrist_y_ceil: float = 0.22,
    min_overhead_frac: float = 0.45,
) -> tuple[bool, list[tuple[int, float, str]], float | None, float | None]:
    """Single-pass batched Smith pose verifier: pull-up veto, pre-set setup trim, and post-set tail trim."""
    model, dev = _get_pose_veto_model()
    if model is None or not ext_list:
        return False, ext_list, None, None
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return False, ext_list, None, None
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
        if fps <= 1.0 or fps > 120.0:
            fps = 25.0
        fh = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        fw = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        if fh < 64 or fw < 64:
            return False, ext_list, None, None
        n_fr = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        dur_abs = (n_fr / fps) if (n_fr > 0 and fps > 0) else (float(window_start_sec) + float(times[-1]) + 1.5)

        t_first = float(window_start_sec) + float(times[ext_list[0][0]])
        t_last = float(window_start_sec) + float(times[ext_list[-1][0]])

        tail_ts: list[float] = []
        tail_anchor_t = t_last
        if len(ext_list) >= 8:
            tail_anchor_idx = ext_list[-3][0] if (len(ext_list) % 2 == 1) else ext_list[-2][0]
            tail_anchor_t = float(window_start_sec) + float(times[tail_anchor_idx])
            if t_last > tail_anchor_t + 0.35:
                tail_ts = np.linspace(tail_anchor_t + 0.25, t_last - 0.05, 10).tolist()
            tail_ts.extend(t_last + d for d in (0.20, 0.45, 0.70, 0.95, 1.20) if (t_last + d) <= dur_abs)

        head_ts: list[float] = []
        if len(ext_list) >= 8:
            h_lo = max(float(window_start_sec), t_first - 0.8)
            h_hi = float(window_start_sec) + float(times[ext_list[2][0]]) + 0.8
            if h_hi > h_lo + 0.2:
                n_h = min(14, max(4, int(round((h_hi - h_lo) / 0.4)) + 1))
                head_ts = np.linspace(h_lo, h_hi, n_h).tolist()

        row_head_ts: list[float] = []
        if len(ext_list) >= 12 and (t_last - t_first) >= 12.0:
            rh_hi = min(t_first + 14.0, t_last - 6.0)
            if rh_hi > t_first + 2.5:
                n_rh = min(28, max(8, int(round((rh_hi - t_first) / 0.5)) + 1))
                row_head_ts = np.linspace(t_first, rh_hi, n_rh).tolist()

        if len(ext_list) >= 8:
            t_core_lo = max(t_first + 1.0, float(window_start_sec) + float(times[ext_list[2][0]]))
            t_core_hi = max(t_core_lo + 0.5, tail_anchor_t if tail_ts else (t_last - 1.0))
            core_ts = np.linspace(t_core_lo, t_core_hi, 10).tolist()
        else:
            s_lo = max(0.0, t_first + 1.0)
            s_hi = max(s_lo + 0.5, t_last - 1.0)
            core_ts = np.linspace(s_lo, s_hi, 12).tolist()

        def _t_to_fi(t_s: float) -> int:
            fi_val = max(0, int(round(float(t_s) * fps)))
            if n_fr > 0:
                fi_val = min(fi_val, n_fr - 1)
            return fi_val

        all_ts = head_ts + row_head_ts + core_ts + tail_ts
        req_fis = sorted({_t_to_fi(t_s) for t_s in all_ts})
        if not req_fis:
            return False, ext_list, None, None
        req_set = set(req_fis)
        max_fi = req_fis[-1]

        decoded_fis: list[int] = []
        decoded_frames: list[np.ndarray] = []
        fi = 0
        while fi <= max_fi:
            if not cap.grab():
                break
            if fi in req_set:
                ok, fr = cap.retrieve()
                if ok and fr is not None:
                    decoded_fis.append(fi)
                    decoded_frames.append(fr)
            fi += 1
        if not decoded_frames:
            return False, ext_list, None, None

        # Chunk decoded frames (batch=8, batch=4 for 11x/11l/26l) to prevent GTX 1650 WDDM shared-RAM spill
        results = _pb.predict_pose_chunked(
            model,
            decoded_frames,
            device=dev,
            half=False,
            verbose=False,
        )
        if not results:
            return False, ext_list, None, None

        pose_by_fi: dict[int, tuple[float | None, float | None, float | None, float | None]] = {}
        for idx_f, fr_idx in enumerate(decoded_fis):
            res = results[idx_f] if idx_f < len(results) else results[0]
            if res.keypoints is None or len(res.keypoints.xy) == 0:
                pose_by_fi[fr_idx] = (None, None, None, None)
                continue
            kxy = res.keypoints.xy.cpu().numpy()
            kcf = res.keypoints.conf.cpu().numpy() if res.keypoints.conf is not None else np.ones(kxy.shape[:2])
            boxes = res.boxes.xyxy.cpu().numpy() if res.boxes is not None else None
            best_i = -1
            best_area = -1.0
            best_cx = 0.5
            for idx in range(len(kxy)):
                cx = (
                    0.5 * float(boxes[idx][0] + boxes[idx][2]) / fw
                    if boxes is not None
                    else float(np.median(kxy[idx][:, 0])) / fw
                )
                area = (
                    float(boxes[idx][2] - boxes[idx][0]) * float(boxes[idx][3] - boxes[idx][1])
                    if boxes is not None
                    else 1.0
                )
                if 0.22 <= cx <= 0.90 and area > best_area:
                    best_area = area
                    best_i = idx
                    best_cx = cx
            if best_i < 0:
                pose_by_fi[fr_idx] = (None, None, None, None)
                continue
            bh_box = (
                float(boxes[best_i][3] - boxes[best_i][1]) / fh
                if (boxes is not None and fh > 0)
                else None
            )
            kp = kxy[best_i]
            cf = kcf[best_i]
            ys = [float(kp[j][1]) / fh for j in (9, 10) if float(cf[j]) > 0.25 and float(kp[j][1]) > 0.0]
            wy_mean = float(np.mean(ys)) if ys else None

            sh_ys = [float(kp[j][1]) / fh for j in (5, 6) if float(cf[j]) > 0.25 and float(kp[j][1]) > 1.0]
            sh_xs = [float(kp[j][0]) / fw for j in (5, 6) if float(cf[j]) > 0.25 and float(kp[j][0]) > 1.0]
            hp_ys = [float(kp[j][1]) / fh for j in (11, 12) if float(cf[j]) > 0.25 and float(kp[j][1]) > 1.0]
            w2s: float | None = None
            if ys and sh_ys and hp_ys:
                sh_y = float(np.mean(sh_ys))
                hp_y = float(np.mean(hp_ys))
                torso_len = abs(hp_y - sh_y)
                if torso_len >= 0.06:
                    w2s = (float(np.mean(ys)) - sh_y) / torso_len
            cx_sh = float(np.mean(sh_xs)) if sh_xs else best_cx
            pose_by_fi[fr_idx] = (wy_mean, w2s, cx_sh, bh_box)

        def _nearest_pose(t_s: float) -> tuple[float | None, float | None, float | None, float | None]:
            want_fi = _t_to_fi(t_s)
            if want_fi in pose_by_fi:
                return pose_by_fi[want_fi]
            if not decoded_fis:
                return None, None, None, None
            nearest = min(decoded_fis, key=lambda x: abs(x - want_fi))
            return pose_by_fi.get(nearest, (None, None, None, None))

        wy_vals: list[float] = []
        core_w2s: list[float] = []
        core_cxs: list[float] = []
        core_bhs: list[float] = []
        for t_s in core_ts:
            wy, w2s, cx_sh, bh_val = _nearest_pose(t_s)
            if wy is not None:
                wy_vals.append(wy)
            if w2s is not None:
                core_w2s.append(w2s)
            if cx_sh is not None:
                core_cxs.append(cx_sh)
            if bh_val is not None:
                core_bhs.append(bh_val)

        if len(wy_vals) >= 4:
            overhead_frac = sum(1 for y in wy_vals if y < wrist_y_ceil) / float(len(wy_vals))
            if overhead_frac >= min_overhead_frac:
                return True, ext_list, None, None

        out_ext = list(ext_list)
        head_settled_sec: float | None = None
        tail_exit_sec: float | None = None
        if len(core_w2s) < 3 or not core_cxs or len(out_ext) < 8:
            return False, out_ext, None, None

        med_w2s = float(np.median(core_w2s))
        med_cx = float(np.median(core_cxs))
        if med_w2s > 0.45:
            work_ts = core_ts[len(core_ts) // 2 :] if len(core_ts) >= 4 else core_ts
            work_bhs: list[float] = []
            for t_s in work_ts:
                _wy, _w2s, _cx, bh_val = _nearest_pose(t_s)
                if bh_val is not None:
                    work_bhs.append(bh_val)
            if len(work_bhs) >= 3 and float(np.median(work_bhs)) <= 0.49 and row_head_ts:
                med_work_bh = float(np.median(work_bhs))
                row_samples: list[tuple[float, float | None, float | None]] = []
                for t_s in row_head_ts:
                    _wy, _w2s, cx_sh, bh_val = _nearest_pose(t_s)
                    if bh_val is not None or cx_sh is not None:
                        row_samples.append((float(t_s), cx_sh, bh_val))
                row_setup_flags = [
                    bool(
                        (bh_v is not None and (bh_v > med_work_bh + 0.055 or bh_v < med_work_bh - 0.032))
                        or (cx_v is not None and abs(cx_v - med_cx) > 0.085)
                    )
                    for _t, cx_v, bh_v in row_samples
                ]
                if sum(1 for f in row_setup_flags if f) >= 2:
                    last_setup_i = max(i for i, f in enumerate(row_setup_flags) if f)
                    last_setup_t = row_samples[last_setup_i][0]
                    if (last_setup_t - t_first) >= 1.8:
                        cand_settled = max(0.0, last_setup_t - 0.8 - float(window_start_sec))
                        trimmed_ext = [ex for ex in out_ext if float(times[ex[0]]) >= cand_settled - 0.35]
                        if len(trimmed_ext) >= 6:
                            return False, trimmed_ext, cand_settled, None
            return False, out_ext, None, None

        core_w2s_span = float(np.percentile(core_w2s, 90) - np.percentile(core_w2s, 10)) if len(core_w2s) >= 3 else 0.0
        is_dynamic_press = (core_w2s_span >= 0.30) or (min(core_w2s) <= -0.35)

        # 1. Head walk-in / unrack setup trim
        if head_ts:
            head_samples: list[tuple[float, float | None, float]] = []
            for t_s in head_ts:
                _wy, w2s, cx_sh, _bh = _nearest_pose(t_s)
                if cx_sh is not None:
                    head_samples.append((float(t_s), w2s, cx_sh))

            def _is_head_setup(smp: tuple[float, float | None, float]) -> bool:
                _t, w2s, cx_sh = smp
                if abs(cx_sh - med_cx) > 0.075:
                    return True
                if not is_dynamic_press and w2s is not None and ((w2s - med_w2s) <= -0.22 or (w2s - med_w2s) >= 0.35):
                    return True
                return False

            setup_flags = [_is_head_setup(s) for s in head_samples]
            if sum(1 for f in setup_flags if f) >= 2:
                last_setup_i = max(i for i, f in enumerate(setup_flags) if f)
                if last_setup_i + 1 < len(head_samples):
                    cand_settled = max(0.0, head_samples[last_setup_i + 1][0] - float(window_start_sec))
                    head_trimmed_pair = False
                    while (
                        len(out_ext) >= 8
                        and float(times[out_ext[0][0]]) < cand_settled - 0.15
                        and float(times[out_ext[1][0]]) < cand_settled + 0.25
                    ):
                        out_ext = out_ext[2:]
                        head_trimmed_pair = True
                    if (
                        len(out_ext) >= 7
                        and len(out_ext) % 2 == 0
                        and float(times[out_ext[0][0]]) < cand_settled - 0.15
                    ):
                        out_ext = out_ext[1:]
                    if head_trimmed_pair or cand_settled >= 2.0:
                        head_settled_sec = cand_settled

        # 2. Tail bar-duck / hands-off exit trim (skip w2s swing guard on overhead dynamic presses)
        if tail_ts and len(out_ext) >= 8 and not is_dynamic_press:
            tail_samples: list[tuple[float, float | None, float]] = []
            for t_s in tail_ts:
                _wy, w2s, cx_sh, _bh = _nearest_pose(t_s)
                if cx_sh is not None:
                    tail_samples.append((float(t_s), w2s, cx_sh))

            def _is_tail_exit(smp: tuple[float, float | None, float]) -> bool:
                _t, w2s, _cx_sh = smp
                if w2s is not None and ((w2s - med_w2s) <= -0.22 or (w2s - med_w2s) >= 0.35):
                    return True
                return False

            exit_flags = [_is_tail_exit(s) for s in tail_samples]
            if sum(1 for f in exit_flags if f) >= 2:
                first_exit_i = next(i for i, f in enumerate(exit_flags) if f)
                tail_exit_sec = max(0.0, tail_samples[first_exit_i][0] - float(window_start_sec))
                in_cycle_exits = sum(
                    1 for smp, flg in zip(tail_samples, exit_flags)
                    if flg and smp[0] <= t_last - 0.05
                )
                if (
                    in_cycle_exits >= 2
                    and len(out_ext) >= 8
                    and float(times[out_ext[-1][0]]) >= tail_exit_sec - 0.20
                ):
                    if len(out_ext) % 2 == 1:
                        out_ext = out_ext[:-2]
                    else:
                        out_ext = out_ext[:-1]

        return False, out_ext, head_settled_sec, tail_exit_sec
    except Exception:
        return False, ext_list, None, None
    finally:
        cap.release()


def _is_overhead_pullup_veto(
    video_path: Path,
    t0_sec: float,
    t1_sec: float,
    *,
    wrist_y_ceil: float = 0.22,
    min_overhead_frac: float = 0.45,
) -> bool:
    """Return True if YOLO Pose shows hands gripping overhead above the Smith rail (e.g. Pull-Ups)."""
    dummy_times = np.array([max(0.0, t0_sec), max(0.5, t1_sec)], dtype=np.float64)
    dummy_ext = [(0, 0.0, "min"), (1, 1.0, "max")]
    vetoed, _, _, _ = _inspect_smith_pose_and_tail(
        video_path,
        dummy_ext,
        dummy_times,
        window_start_sec=0.0,
        wrist_y_ceil=wrist_y_ceil,
        min_overhead_frac=min_overhead_frac,
    )
    return vetoed


def _station_marker_mode(station: str) -> str:
    """Resolve color-marker mode per station so painted/taped weight plates never hijack tracking.

    - ``rack_barbell`` -> ``"orange_only"`` (locks onto vivid orange barbell collars only;
      ignores blue/cyan/red/green/pink/yellow plate tape/paint and overhead glare).
    - ``smith_bar`` -> ``"none"`` (pure Farneback motion; ignores painted plates and the
      racked barbell's reflection in the left Smith mirror).
    - Other stations (cable/fly) -> ``"all"`` (preserves neon pink/cyan/orange/lime tape).
    """
    st = (station or "").strip().lower()
    if st == "rack_barbell":
        return "orange_only"
    if st == "smith_bar":
        return "none"
    return "all"


def _detect_marker_candidates(
    bgr_roi: np.ndarray,
    *,
    mode: str = "all",
) -> list[tuple[float, float, int]]:
    """Detect matte neon / vivid orange sleeve/clamp/cable marker blobs `(cx, cy, area)` in ROI."""
    if mode == "none":
        return []
    roi_w = int(bgr_roi.shape[1]) if bgr_roi.ndim >= 2 else 80
    area_scale = (max(48, roi_w) / 160.0) ** 2
    min_area = max(5, int(round(8.0 * area_scale)))
    max_area = max(400, int(round(6000.0 * area_scale)))

    hsv = cv2.cvtColor(bgr_roi, cv2.COLOR_BGR2HSV)
    # High-saturation vivid orange clamps/markers (H>=7 keeps cherry-red plate rims separate; S>=155 rejects wall insulation)
    m_orange = cv2.inRange(hsv, (7, 155, 130), (22, 255, 255))
    if mode == "orange_only":
        mask = m_orange
    else:
        m_pink = cv2.inRange(hsv, (142, 120, 100), (176, 255, 255))
        m_cyan = cv2.inRange(hsv, (82, 130, 110), (106, 255, 255))
        m_lime = cv2.inRange(hsv, (36, 125, 115), (76, 255, 255))
        mask = cv2.bitwise_or(cv2.bitwise_or(m_pink, m_cyan), cv2.bitwise_or(m_orange, m_lime))
    kernel = np.ones((2, 2), np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)

    num_labels, _labels, stats, centroids = cv2.connectedComponentsWithStats(mask, connectivity=8)
    out: list[tuple[float, float, int]] = []
    for i in range(1, num_labels):
        area = int(stats[i, cv2.CC_STAT_AREA])
        if min_area <= area <= max_area:
            out.append((float(centroids[i][0]), float(centroids[i][1]), area))
    out.sort(key=lambda item: item[2], reverse=True)
    return out


def _detect_marker_centroid(bgr_roi: np.ndarray, *, mode: str = "all") -> tuple[float, float] | None:
    """Detect largest optional matte neon sleeve/cable marker blob in ROI."""
    cands = _detect_marker_candidates(bgr_roi, mode=mode)
    if not cands:
        return None
    return (cands[0][0], cands[0][1])


def _resolve_best_marker_track(
    cands_per_frame: list[list[tuple[float, float, int]]],
    n_frames: int,
    fps: float,
    axis: str,
) -> tuple[list[tuple[float, float] | None], bool]:
    """Link per-frame marker blobs into continuous tracks and pick the strongest moving clamp/marker."""
    if n_frames <= 0 or not cands_per_frame:
        return [None] * max(0, n_frames), False
    coord_idx = 0 if axis == "x" else 1
    tracks: list[dict[str, Any]] = []
    max_prim_jump = 45.0
    max_orth_jump = 18.0
    max_stale_frames = max(4, int(round(0.6 * fps)))

    for fi, cands in enumerate(cands_per_frame):
        used_cands: set[int] = set()
        # Extend active tracks by anisotropic nearest match (large travel along rep axis, tight orthogonal)
        for tr in tracks:
            if fi - tr["last_fi"] > max_stale_frames:
                continue
            lx, ly = tr["last_pt"]
            best_ci = -1
            best_d = 1e9
            for ci, (cx, cy, _area) in enumerate(cands):
                if ci in used_cands:
                    continue
                dx = abs(cx - lx)
                dy = abs(cy - ly)
                d_prim = dx if axis == "x" else dy
                d_orth = dy if axis == "x" else dx
                if d_prim <= max_prim_jump and d_orth <= max_orth_jump:
                    score_d = d_orth * 2.0 + d_prim
                    if score_d < best_d:
                        best_d = score_d
                        best_ci = ci
            if best_ci >= 0:
                cx, cy, area = cands[best_ci]
                used_cands.add(best_ci)
                tr["pts"][fi] = (cx, cy)
                tr["last_fi"] = fi
                tr["last_pt"] = (cx, cy)
                tr["areas"].append(area)
        for ci, (cx, cy, area) in enumerate(cands):
            if ci in used_cands:
                continue
            tracks.append({
                "pts": {fi: (cx, cy)},
                "last_fi": fi,
                "last_pt": (cx, cy),
                "areas": [area],
            })

    best_pts: list[tuple[float, float] | None] = [None] * n_frames
    best_score = -1.0
    min_hits = max(8, int(0.42 * n_frames))

    for tr in tracks:
        pts_map: dict[int, tuple[float, float]] = tr["pts"]
        if len(pts_map) < min_hits:
            continue
        vals = [pt[coord_idx] for pt in pts_map.values()]
        # Use 99.5-0.5 percentile on 3-pt median-smoothed track so a 3s 1-rep single inside a
        # 2-min scan (~2.5% of frames) isn't flattened to 0 by 95-5 percentile clipping while
        # 1-frame outlier blips and static orange background objects are still rejected.
        v_arr = np.asarray(vals, dtype=np.float64)
        if len(v_arr) >= 5:
            v_med3 = np.median(np.lib.stride_tricks.sliding_window_view(v_arr, 3), axis=1)
        else:
            v_med3 = v_arr
        span = float(np.percentile(v_med3, 99.5) - np.percentile(v_med3, 0.5))
        if span < 6.0:
            # Reject static orange/tan background objects
            continue
        cov = len(pts_map) / float(n_frames)
        med_area = float(np.median(tr["areas"]))
        score = span * cov * (1.0 + min(1.0, med_area / 30.0))
        if score > best_score:
            best_score = score
            arr: list[tuple[float, float] | None] = [None] * n_frames
            for fi, pt in pts_map.items():
                arr[fi] = pt
            best_pts = arr

    return best_pts, best_score > 0.0


def _rolling_median(vals: np.ndarray, half_win: int) -> np.ndarray:
    """Fast rolling median baseline for cumulative optical-flow drift removal."""
    n = len(vals)
    if n == 0 or half_win <= 0:
        return np.zeros_like(vals)
    if n > 2000:
        idx = np.arange(0, n, 5, dtype=np.int64)
        if idx[-1] != n - 1:
            idx = np.append(idx, n - 1)
        sampled = np.empty(len(idx), dtype=np.float64)
        for j, i in enumerate(idx):
            lo = max(0, int(i) - half_win)
            hi = min(n, int(i) + half_win + 1)
            sampled[j] = float(np.median(vals[lo:hi]))
        return np.interp(np.arange(n, dtype=np.float64), idx.astype(np.float64), sampled)
    out = np.empty_like(vals)
    for i in range(n):
        lo = max(0, i - half_win)
        hi = min(n, i + half_win + 1)
        out[i] = float(np.median(vals[lo:hi]))
    return out


def _boxcar_smooth(vals: np.ndarray, win: int = 5) -> np.ndarray:
    if len(vals) < win or win <= 1:
        return vals.copy()
    k = np.ones(win, dtype=np.float64) / float(win)
    pad_l = win // 2
    pad_r = win - 1 - pad_l
    padded = np.pad(vals, (pad_l, pad_r), mode="edge")
    return np.convolve(padded, k, mode="valid")


def _trim_low_rep_edge_blips(
    run: list[tuple[int, float, str]],
    y_smooth: np.ndarray,
) -> list[tuple[int, float, str]]:
    """Strip a weak trailing/leading unrack or rerack blip (`<45%` of main stroke) from 4–5 point chains."""
    out = list(run)
    while len(out) >= 4:
        amps = [abs(float(out[k][1]) - float(out[k - 1][1])) for k in range(1, len(out))]
        max_a = max(amps) if amps else 0.0
        if max_a <= 1e-6:
            break
        if amps[-1] < 0.45 * max_a:
            out = out[:-1]
            continue
        if amps[0] < 0.45 * max_a:
            out = out[1:]
            continue
        break
    return out


def _is_valid_low_rep_bar_run(
    run: list[tuple[int, float, str]],
    y_smooth: np.ndarray,
    times_arr: np.ndarray,
    *,
    min_reps: float,
    min_stroke_px: float,
    use_marker: bool,
    fps: float = 24.0,
) -> bool:
    """Physics gate for 1-rep singles (`len>=3`) and 2-rep doubles (`len>=5`) without needing `loggedReps`.

    Enforces full vertical stroke, down/up symmetry, realistic lifting tempo, and real raw
    displacement on `y_smooth` so J-cup moves, bumps, and rolling-median artifacts are rejected.
    """
    if len(run) < 3 or len(y_smooth) == 0 or len(times_arr) == 0:
        return False
    reps_f = (len(run) - 1) * 0.5
    if reps_f < max(1.0, float(min_reps)):
        return False
    if ((len(run) - 1) // 2) < max(1, int(math.floor(min_reps))):
        return False

    t0 = float(times_arr[int(run[0][0])])
    t1 = float(times_arr[int(run[-1][0])])
    span_t = t1 - t0
    min_span = 1.25 if reps_f < 1.75 else 2.5
    if span_t < min_span:
        return False

    dts = [float(times_arr[int(run[k][0])] - times_arr[int(run[k - 1][0])]) for k in range(1, len(run))]
    if any(dt < 0.30 or dt > 6.5 for dt in dts):
        return False

    det_amps = [abs(float(run[k][1]) - float(run[k - 1][1])) for k in range(1, len(run))]
    raw_amps = [abs(float(y_smooth[int(run[k][0])]) - float(y_smooth[int(run[k - 1][0])])) for k in range(1, len(run))]
    if not det_amps or not raw_amps:
        return False
    med_det = float(np.median(det_amps))
    med_raw = float(np.median(raw_amps))

    # At 10 fps fast smart-scan, Farneback slightly under-integrates rapid bar travel (~30%);
    # Pose-sync verification still gates every low-rep candidate so false positives stay zero.
    low_fps_flow = (not use_marker) and float(fps) <= 15.0
    if use_marker:
        req_det = max(min_stroke_px * 1.40, 16.0)
        req_raw = max(min_stroke_px * 1.15, 13.0)
    elif low_fps_flow:
        req_det = max(min_stroke_px * 1.02, 13.5)
        req_raw = max(min_stroke_px * 0.85, 11.0)
    else:
        req_det = max(min_stroke_px * 1.35, 18.5)
        req_raw = max(min_stroke_px * 1.10, 15.0)
    if med_det < req_det or med_raw < req_raw:
        return False

    # Check down/up amplitude symmetry across every complete closed cycle
    for k in range(0, len(run) - 2, 2):
        a1 = abs(float(run[k + 1][1]) - float(run[k][1]))
        a2 = abs(float(run[k + 2][1]) - float(run[k + 1][1]))
        if min(a1, a2) / max(a1, a2, 1e-6) < 0.52:
            return False
        r1 = abs(float(y_smooth[int(run[k + 1][0])]) - float(y_smooth[int(run[k][0])]))
        r2 = abs(float(y_smooth[int(run[k + 2][0])]) - float(y_smooth[int(run[k + 1][0])]))
        if min(r1, r2) / max(r1, r2, 1e-6) < 0.45:
            return False
    return True


def _verify_low_rep_bar_pose_sync(
    video_path: Path,
    ext_list: list[tuple[int, float, str]],
    times: np.ndarray,
    *,
    station: str,
    window_start_sec: float = 0.0,
    is_bench: bool = False,
) -> bool:
    """Couple low-rep (`1–2` rep) bar motion to the engaged lifter via batched YOLO11n-Pose.

    Confirms a stationary, centered lifter whose hips/shoulders/wrists move synchronously with
    the bar turnaround, rejecting plate loading, J-cup moves, and passersby completely blind.
    """
    if len(ext_list) < 3 or len(times) == 0:
        return False
    model, dev = _get_pose_veto_model()
    if model is None:
        return True

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return True
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
        if fps <= 1.0 or fps > 120.0:
            fps = 25.0
        fw = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        fh = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        if fw < 64 or fh < 64:
            return True

        rep_t0 = float(times[int(ext_list[0][0])])
        rep_t1 = float(times[int(ext_list[-1][0])])
        # Pick the strongest turnaround extremum inside the low-rep chain
        best_turn_k = 1
        best_turn_amp = -1.0
        for k in range(1, len(ext_list) - 1):
            a_l = abs(float(ext_list[k][1]) - float(ext_list[k - 1][1]))
            a_r = abs(float(ext_list[k + 1][1]) - float(ext_list[k][1]))
            if (a_l + a_r) > best_turn_amp:
                best_turn_amp = a_l + a_r
                best_turn_k = k
        turn_t = float(times[int(ext_list[best_turn_k][0])])
        turn_kind = str(ext_list[best_turn_k][2])  # "max" = lowest Y (bottom), "min" = highest Y (top)

        win_s_abs = max(0.0, float(window_start_sec) + rep_t0 - 0.9)
        win_e_abs = max(win_s_abs + 1.0, float(window_start_sec) + rep_t1 + 0.9)
        n_samp = max(10, min(20, int(round((win_e_abs - win_s_abs) * 4.5))))
        sample_ts_abs = np.linspace(win_s_abs, win_e_abs, n_samp)

        frames: list[np.ndarray] = []
        rel_ts: list[float] = []
        for ts_abs in sample_ts_abs:
            cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, int(round(float(ts_abs) * fps))))
            ok, fr = cap.read()
            if ok and fr is not None:
                frames.append(fr)
                rel_ts.append(float(ts_abs) - float(window_start_sec))
        if len(frames) < 6:
            return True

        try:
            preds = _pb.predict_pose_chunked(
                model,
                frames,
                device=dev,
                imgsz=320,
                half=False,
                verbose=False,
            )
        except Exception:
            return True

        cxs: list[float] = []
        hip_pts: list[tuple[float, float]] = []
        sh_pts: list[tuple[float, float]] = []
        wr_pts: list[tuple[float, float]] = []
        prev_cx: float | None = None
        prev_bh: float | None = None

        for j, res in enumerate(preds):
            if res.keypoints is None or len(res.keypoints.xy) == 0:
                continue
            kxy = res.keypoints.xy.cpu().numpy()
            kcf = res.keypoints.conf.cpu().numpy() if res.keypoints.conf is not None else np.ones(kxy.shape[:2])
            boxes = res.boxes.xyxy.cpu().numpy() if res.boxes is not None else None
            bconfs = (
                res.boxes.conf.cpu().numpy()
                if (res.boxes is not None and getattr(res.boxes, "conf", None) is not None)
                else np.ones(len(kxy), dtype=np.float64)
            )
            if boxes is not None and len(boxes) == len(kxy):
                best_i = _pick_primary_lifter(boxes, bconfs, fw, fh, prev_cx, prev_bh)
                if best_i < 0:
                    continue
                bx0, by0, bx1, by1 = [float(v) for v in boxes[best_i]]
                cx = ((bx0 + bx1) * 0.5) / float(fw)
                prev_cx = cx
                prev_bh = max(1.0, by1 - by0) / float(fh)
            else:
                best_i = 0
                xs_k = [float(kxy[0][idx][0]) for idx in (5, 6, 11, 12) if float(kcf[0][idx]) > 0.25]
                if not xs_k:
                    continue
                cx = float(np.mean(xs_k)) / float(fw)

            kp = kxy[best_i]
            cf = kcf[best_i]
            t_cur = rel_ts[j]
            if rep_t0 - 0.5 <= t_cur <= rep_t1 + 0.5:
                cxs.append(cx)

            def _avg_y(i_a: int, i_b: int) -> float | None:
                vs = [float(kp[idx][1]) / float(fh) for idx in (i_a, i_b) if float(cf[idx]) > 0.22 and float(kp[idx][1]) > 0.0]
                return float(np.mean(vs)) if vs else None

            hy = _avg_y(11, 12)
            sy = _avg_y(5, 6)
            wy = _avg_y(9, 10)
            if hy is not None:
                hip_pts.append((t_cur, hy))
            if sy is not None:
                sh_pts.append((t_cur, sy))
            if wy is not None:
                wr_pts.append((t_cur, wy))

        present_frac = max(len(hip_pts), len(sh_pts), len(wr_pts)) / float(max(1, len(frames)))
        if present_frac < 0.55 or len(cxs) < 4:
            return False

        # Reject walking past or shuttling back and forth loading plates
        if float(np.std(cxs)) > 0.085:
            return False
        med_cx = float(np.median(cxs))
        if station == "rack_barbell" and not (0.24 <= med_cx <= 0.76):
            return False

        # Check synchronized vertical body excursion & turnaround alignment with the bar
        chan_sets = [wr_pts, sh_pts, hip_pts] if is_bench else [sh_pts, hip_pts, wr_pts]
        min_ptp = 0.024 if is_bench else 0.030
        best_ptp = 0.0
        best_aligned = False
        for pts in chan_sets:
            if len(pts) < 5:
                continue
            ts_c = np.array([p[0] for p in pts], dtype=np.float64)
            ys_c = np.array([p[1] for p in pts], dtype=np.float64)
            ptp = float(np.ptp(ys_c))
            if ptp > best_ptp:
                best_ptp = ptp
            if ptp >= min_ptp:
                ext_idx = int(np.argmax(ys_c) if turn_kind == "max" else np.argmin(ys_c))
                if abs(float(ts_c[ext_idx]) - turn_t) <= 1.25:
                    best_aligned = True
        return bool(best_ptp >= min_ptp and best_aligned)
    except Exception:
        return True
    finally:
        cap.release()


def _prune_edge_and_phantom_extrema(
    ext: list[tuple[int, float, str]],
    y_smooth: np.ndarray,
    times: np.ndarray,
) -> list[tuple[int, float, str]]:
    """Trim phantom rolling-median edge strokes and weak unrack/rerack half-cycles."""
    out = list(ext)
    if len(out) < 6 or len(y_smooth) == 0:
        return out

    raw_amps = [abs(float(y_smooth[out[k][0]]) - float(y_smooth[out[k - 1][0]])) for k in range(1, len(out))]
    det_amps = [abs(float(out[k][1]) - float(out[k - 1][1])) for k in range(1, len(out))]
    med_raw = float(np.median(raw_amps)) if raw_amps else 0.0
    med_det = float(np.median(det_amps)) if det_amps else 0.0

    def _is_weak_edge(idx_a: int, v_a: float, idx_b: int, v_b: float) -> bool:
        d_raw = float(y_smooth[idx_b]) - float(y_smooth[idx_a])
        d_det = float(v_b) - float(v_a)
        if med_raw > 0.0:
            if abs(d_raw) < 0.35 * med_raw:
                return True
            if d_raw * d_det < 0.0 and abs(d_raw) < 0.65 * med_raw:
                return True
        if med_det > 0.0 and abs(d_det) < 0.50 * med_det:
            return True
        return False

    while len(out) >= 6 and _is_weak_edge(out[0][0], out[0][1], out[1][0], out[1][1]):
        out = out[1:]
    while len(out) >= 6 and _is_weak_edge(out[-2][0], out[-2][1], out[-1][0], out[-1][1]):
        out = out[:-1]
    return out


def detect_unilateral_split(
    ext_list: list[tuple[int, float, str]],
    times: np.ndarray,
) -> dict[str, Any] | None:
    """Detect a mid-set unilateral foot-switch pause inside a combined rep chain."""
    if len(ext_list) < 13 or len(times) == 0:
        return None
    dts = [float(times[ext_list[k][0]] - times[ext_list[k - 1][0]]) for k in range(1, len(ext_list))]
    if len(dts) < 6:
        return None
    med_dt = float(np.median(dts))
    pause_thr = max(2.6, 2.2 * med_dt)

    lo_k = max(4, int(math.floor(0.25 * len(ext_list))))
    hi_k = min(len(ext_list) - 4, int(math.ceil(0.75 * len(ext_list))))
    if hi_k < lo_k:
        return None

    best_k = -1
    best_dt = 0.0
    for k in range(lo_k, hi_k + 1):
        dt_k = float(times[ext_list[k][0]] - times[ext_list[k - 1][0]])
        if dt_k >= pause_thr and dt_k > best_dt:
            best_dt = dt_k
            best_k = k
    if best_k < 0:
        return None

    if ext_list[best_k][2] == "min":
        split_idx = best_k
    elif ext_list[best_k - 1][2] == "min":
        split_idx = best_k - 1
    else:
        split_idx = best_k

    leg1 = split_idx // 2
    leg2 = (len(ext_list) - 1 - split_idx) // 2
    if leg1 < 3 or leg2 < 3:
        return None
    if abs(leg1 - leg2) > max(3, int(round(0.35 * max(leg1, leg2)))):
        return None

    per_leg: int | float = leg1 if leg1 == leg2 else round(0.5 * (leg1 + leg2), 1)
    return {
        "detected": True,
        "splitSec": round(float(times[ext_list[split_idx][0]]), 2),
        "pauseSec": round(best_dt, 2),
        "side1Reps": int(leg1),
        "side2Reps": int(leg2),
        "leg1Reps": int(leg1),
        "leg2Reps": int(leg2),
        "perSideReps": per_leg,
        "perLegReps": per_leg,
        "totalReps": int(leg1 + leg2),
        "imbalanceReps": int(abs(leg1 - leg2)),
    }


def _zigzag_all_runs_1d(
    vals: np.ndarray,
    times: np.ndarray,
    min_prom: float,
    *,
    min_half_sec: float = 0.32,
    max_half_sec: float = 4.2,
) -> list[list[tuple[int, float, str]]]:
    """Extract all continuous alternating peak/trough runs whose swings exceed `min_prom`."""
    m = len(vals)
    if m < 6:
        return []
    extrema: list[tuple[int, float, str]] = []
    mode = 0
    hi_i = lo_i = 0
    hi_v = lo_v = float(vals[0])
    max_init_dt = float(max_half_sec) * 1.4

    def _local_start_anchor(peak_i: int, find_min: bool) -> tuple[int, float]:
        t_lim = float(times[peak_i]) - max_init_dt
        start_k = int(np.searchsorted(times, t_lim))
        start_k = max(0, min(peak_i, start_k))
        seg_v = vals[start_k : peak_i + 1]
        if len(seg_v) == 0:
            return peak_i, float(vals[peak_i])
        if find_min:
            target = float(np.min(seg_v))
            # Pick the rightmost point near the trough (closest to actual rep descent start)
            near = np.where(seg_v <= target + 0.12 * max(1.0, float(vals[peak_i]) - target))[0]
            rel = int(near[-1]) if len(near) else int(np.argmin(seg_v))
        else:
            target = float(np.max(seg_v))
            near = np.where(seg_v >= target - 0.12 * max(1.0, target - float(vals[peak_i])))[0]
            rel = int(near[-1]) if len(near) else int(np.argmax(seg_v))
        anc_i = start_k + rel
        return anc_i, float(vals[anc_i])

    for i in range(1, m):
        v = float(vals[i])
        if mode == 0:
            if v > hi_v:
                hi_v, hi_i = v, i
            if v < lo_v:
                lo_v, lo_i = v, i
            if hi_v - lo_v >= min_prom * 0.85 and hi_i > lo_i:
                anc_i, anc_v = _local_start_anchor(hi_i, find_min=True)
                if hi_v - anc_v >= min_prom * 0.85 and hi_i > anc_i:
                    extrema.append((anc_i, anc_v, "min"))
                    mode = 1
            elif hi_v - lo_v >= min_prom * 0.85 and lo_i > hi_i:
                anc_i, anc_v = _local_start_anchor(lo_i, find_min=False)
                if anc_v - lo_v >= min_prom * 0.85 and lo_i > anc_i:
                    extrema.append((anc_i, anc_v, "max"))
                    mode = -1
        elif mode == 1:
            if v >= hi_v:
                hi_v, hi_i = v, i
            elif hi_v - v >= min_prom:
                if not extrema or (times[hi_i] - times[extrema[-1][0]]) >= min_half_sec:
                    extrema.append((hi_i, hi_v, "max"))
                    lo_v, lo_i = v, i
                    mode = -1
                else:
                    # Too fast to be a real turnaround; preserve strict alternation without flipping mode
                    if extrema and extrema[-1][2] == "min" and v < extrema[-1][1]:
                        extrema[-1] = (i, v, "min")
                    hi_v, hi_i = v, i
        else:
            if v <= lo_v:
                lo_v, lo_i = v, i
            elif v - lo_v >= min_prom:
                if not extrema or (times[lo_i] - times[extrema[-1][0]]) >= min_half_sec:
                    extrema.append((lo_i, lo_v, "min"))
                    hi_v, hi_i = v, i
                    mode = 1
                else:
                    if extrema and extrema[-1][2] == "max" and v > extrema[-1][1]:
                        extrema[-1] = (i, v, "max")
                    lo_v, lo_i = v, i

    if mode == 1 and extrema and (hi_v - extrema[-1][1]) >= min_prom * 0.85 and (times[hi_i] - times[extrema[-1][0]]) >= min_half_sec:
        extrema.append((hi_i, hi_v, "max"))
    elif mode == -1 and extrema and (extrema[-1][1] - lo_v) >= min_prom * 0.85 and (times[lo_i] - times[extrema[-1][0]]) >= min_half_sec:
        extrema.append((lo_i, lo_v, "min"))

    if len(extrema) < 3:
        return [extrema] if extrema else []
    runs: list[list[tuple[int, float, str]]] = [[extrema[0]]]
    for ex in extrema[1:]:
        dt = float(times[ex[0]] - times[runs[-1][-1][0]])
        if dt <= max_half_sec * 1.4:
            runs[-1].append(ex)
        else:
            runs.append([ex])
    cleaned: list[list[tuple[int, float, str]]] = []
    for r in runs:
        # Trim weak edge swings (< 45% of median stroke amplitude) so setup/strap blips don't pull firstRep/lastRep
        if len(r) >= 6:
            amps = [abs(r[k][1] - r[k - 1][1]) for k in range(1, len(r))]
            med_amp = float(np.median(amps))
            while len(r) >= 6 and abs(r[1][1] - r[0][1]) < 0.45 * med_amp:
                r = r[1:]
            while len(r) >= 6 and abs(r[-1][1] - r[-2][1]) < 0.45 * med_amp:
                r = r[:-1]
        cleaned.append(r)
    return cleaned


def _zigzag_extrema_1d(
    vals: np.ndarray,
    times: np.ndarray,
    min_prom: float,
    *,
    min_half_sec: float = 0.32,
    max_half_sec: float = 4.2,
) -> list[tuple[int, float, str]]:
    """Extract longest alternating peak/trough chain whose swings exceed `min_prom`."""
    runs = _zigzag_all_runs_1d(vals, times, min_prom, min_half_sec=min_half_sec, max_half_sec=max_half_sec)
    if not runs:
        return []
    return max(runs, key=lambda r: (len(r), times[r[-1][0]] - times[r[0][0]]))


def _resolve_ffmpeg_bin() -> str | None:
    """Locate FFmpeg binary from env, portable tools dir, or PATH."""
    candidates: list[str] = []
    env_bin = os.environ.get("ARMORY_CAM_FFMPEG", "").strip()
    if env_bin:
        candidates.append(env_bin)
    candidates.extend([
        r"C:\Users\davef\Tools\ffmpeg\bin\ffmpeg.exe",
        str(Path.home() / "Tools" / "ffmpeg" / "bin" / "ffmpeg.exe"),
    ])
    for c in candidates:
        if c and Path(c).is_file():
            return c
    return shutil.which("ffmpeg")


def _read_exact(stream: Any, n_bytes: int) -> bytes | None:
    """Read exactly `n_bytes` from a binary pipe, or None on EOF before full frame."""
    chunks: list[bytes] = []
    rem = n_bytes
    while rem > 0:
        chunk = stream.read(rem)
        if not chunk:
            return None
        chunks.append(chunk)
        rem -= len(chunk)
    return b"".join(chunks)


def _iter_roi_frames_nvdec(
    video_path: Path,
    x0: int,
    y0: int,
    crop_w: int,
    crop_h: int,
    roi_w: int,
    roi_h: int,
    ffmpeg_bin: str,
    *,
    window_start_sec: float = 0.0,
    window_dur_sec: float | None = None,
) -> Iterator[np.ndarray]:
    """Stream cropped/scaled BGR ROI frames using FFmpeg NVDEC (`-hwaccel cuda`)."""
    cmd = [ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-hwaccel", "cuda"]
    fine_ss = 0.0
    if window_start_sec > 0.0:
        coarse_ss = max(0.0, window_start_sec - 4.0)
        fine_ss = max(0.0, window_start_sec - coarse_ss)
        if coarse_ss > 0.0:
            cmd.extend(["-ss", f"{coarse_ss:.3f}"])
    cmd.extend(["-i", str(video_path)])
    if fine_ss > 0.0:
        cmd.extend(["-ss", f"{fine_ss:.3f}"])
    if window_dur_sec is not None and window_dur_sec > 0.0:
        cmd.extend(["-t", f"{window_dur_sec:.3f}"])
    cmd.extend([
        "-fps_mode",
        "passthrough",
        "-vf",
        f"crop={crop_w}:{crop_h}:{x0}:{y0},scale={roi_w}:{roi_h}:flags=area",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "pipe:1",
    ])
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    frame_bytes = roi_w * roi_h * 3
    try:
        assert proc.stdout is not None
        while True:
            buf = _read_exact(proc.stdout, frame_bytes)
            if buf is None:
                break
            yield np.frombuffer(buf, dtype=np.uint8).reshape((roi_h, roi_w, 3)).copy()
    finally:
        if proc.stdout is not None:
            try:
                proc.stdout.close()
            except Exception:
                pass
        if proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass
        try:
            proc.wait(timeout=2.0)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass


def _iter_roi_frames_cpu(
    video_path: Path,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    roi_w: int,
    roi_h: int,
    *,
    window_start_sec: float = 0.0,
    window_dur_sec: float | None = None,
    fps: float = 25.0,
) -> Iterator[np.ndarray]:
    """Fallback OpenCV CPU decode yielding cropped/scaled BGR ROI frames."""
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return
    try:
        if window_start_sec > 0.0:
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(round(window_start_sec * fps)))
        max_fr = int(round(window_dur_sec * fps)) if (window_dur_sec is not None and window_dur_sec > 0.0) else None
        emitted = 0
        while True:
            if max_fr is not None and emitted >= max_fr:
                break
            ok, fr = cap.read()
            if not ok or fr is None:
                break
            crop_bgr = fr[y0:y1, x0:x1]
            yield cv2.resize(crop_bgr, (roi_w, roi_h), interpolation=cv2.INTER_AREA)
            emitted += 1
    finally:
        cap.release()


def _run_flow_pass(
    frame_iter: Iterator[np.ndarray],
    fps: float,
    roi_w: int,
    roi_h: int,
    *,
    store_grays: bool = True,
    mag_thresh: float = 0.30,
    axis: str = "y",
    skip_flow_when_marker_locked: bool = False,
    marker_mode: str = "all",
) -> tuple[list[np.ndarray], list[float], list[float], list[tuple[float, float] | None]]:
    """Run Farneback primary-axis flow (vertical `'y'` or horizontal `'x'`) and high-res marker tracking."""
    grays: list[np.ndarray] = []
    times: list[float] = []
    v_list: list[float] = []
    raw_cands: list[list[tuple[float, float, int]]] = []

    prev_gray: np.ndarray | None = None
    min_px = max(8, int(0.008 * roi_w * roi_h))
    use_x = axis == "x"

    for fi, hi_bgr in enumerate(frame_iter):
        hi_h, hi_w = hi_bgr.shape[:2]
        cands = _detect_marker_candidates(hi_bgr, mode=marker_mode)
        if hi_w != roi_w or hi_h != roi_h:
            sx = float(roi_w) / float(max(1, hi_w))
            sy = float(roi_h) / float(max(1, hi_h))
            cands = [(cx * sx, cy * sy, area) for cx, cy, area in cands]
            small_bgr = cv2.resize(hi_bgr, (roi_w, roi_h), interpolation=cv2.INTER_AREA)
        else:
            small_bgr = hi_bgr
        raw_cands.append(cands)

        small_gray = cv2.GaussianBlur(cv2.cvtColor(small_bgr, cv2.COLOR_BGR2GRAY), (3, 3), 0)
        if store_grays:
            grays.append(small_gray)
        times.append(fi / fps)

        if prev_gray is None:
            v_list.append(0.0)
        else:
            flow = cv2.calcOpticalFlowFarneback(
                prev_gray,
                small_gray,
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
            n_act = int(active.sum())
            if n_act >= min_px:
                ap = fx[active] if use_x else fy[active]
                ao = fy[active] if use_x else fx[active]
                mean_ap = float(np.mean(np.abs(ap)))
                mean_ao = float(np.mean(np.abs(ao)))
                dom = mean_ap / (mean_ap + mean_ao + 1e-6)
                v_med = float(np.clip(np.nan_to_num(np.median(ap), nan=0.0, posinf=25.0, neginf=-25.0), -25.0, 25.0))
                if dom < 0.44:
                    v_med *= 0.15
                v_list.append(v_med)
            else:
                v_list.append(0.0)
        prev_gray = small_gray

    marker_pts, _locked = _resolve_best_marker_track(raw_cands, len(times), fps, axis)
    return grays, times, v_list, marker_pts


def _compute_roi_geometry(
    fw: int,
    fh: int,
    roi: tuple[float, float, float, float],
    target_w: int = 80,
) -> tuple[int, int, int, int, int, int, int, int]:
    x0 = max(0, min(fw - 8, int(round(roi[0] * fw))))
    y0 = max(0, min(fh - 8, int(round(roi[1] * fh))))
    x1 = max(x0 + 8, min(fw, int(round(roi[2] * fw))))
    y1 = max(y0 + 8, min(fh, int(round(roi[3] * fh))))
    crop_w = x1 - x0
    crop_h = y1 - y0
    scale = float(target_w) / max(1, crop_w)
    roi_w = max(36, int(round(crop_w * scale)))
    roi_h = max(48, int(round(crop_h * scale)))
    return x0, y0, x1, y1, crop_w, crop_h, roi_w, roi_h


def _probe_video_meta(p: Path) -> tuple[float, int, int, float] | None:
    cap = cv2.VideoCapture(str(p))
    if not cap.isOpened():
        return None
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
        if fps <= 1.0 or fps > 120.0:
            fps = 25.0
        fw = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        fh = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        nf = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if fw < 16 or fh < 16:
            ok, first_fr = cap.read()
            if not ok or first_fr is None:
                return None
            fh, fw = first_fr.shape[:2]
        dur_est = (nf / fps) if nf > 0 else 0.0
        return fps, fw, fh, dur_est
    finally:
        cap.release()


def _stream_roi_pass(
    p: Path,
    fps: float,
    fw: int,
    fh: int,
    roi: tuple[float, float, float, float],
    *,
    target_w: int = 80,
    use_nvdec: bool = True,
    window_start_sec: float = 0.0,
    window_dur_sec: float | None = None,
    store_grays: bool = True,
    min_frames: int = 20,
    axis: str = "y",
    skip_flow_when_marker_locked: bool = False,
    marker_mode: str = "all",
) -> tuple[str, int, int, list[np.ndarray], list[float], list[float], list[tuple[float, float] | None]]:
    x0, y0, x1, y1, crop_w, crop_h, roi_w, roi_h = _compute_roi_geometry(fw, fh, roi, target_w=target_w)
    # Decode at >=160px width (never smaller than target_w) so thin orange bar clamps survive
    decode_w = max(target_w, min(max(target_w, crop_w), 160))
    _dx0, _dy0, _dx1, _dy1, _dcw, _dch, dec_w, dec_h = _compute_roi_geometry(fw, fh, roi, target_w=decode_w)
    mag_thr = 0.30 * (float(roi_w) / 80.0)
    decoder = "cpu"
    grays: list[np.ndarray] = []
    times: list[float] = []
    vy_list: list[float] = []
    marker_pts: list[tuple[float, float] | None] = []

    ff_bin = _resolve_ffmpeg_bin() if (use_nvdec and fw >= 16 and fh >= 16) else None
    if ff_bin:
        grays, times, vy_list, marker_pts = _run_flow_pass(
            _iter_roi_frames_nvdec(
                p,
                x0,
                y0,
                crop_w,
                crop_h,
                dec_w,
                dec_h,
                ff_bin,
                window_start_sec=window_start_sec,
                window_dur_sec=window_dur_sec,
            ),
            fps,
            roi_w,
            roi_h,
            store_grays=store_grays,
            mag_thresh=mag_thr,
            axis=axis,
            skip_flow_when_marker_locked=skip_flow_when_marker_locked,
            marker_mode=marker_mode,
        )
        if len(times) >= min_frames:
            decoder = "nvdec"
        else:
            grays, times, vy_list, marker_pts = [], [], [], []

    if not times:
        decoder = "cpu"
        grays, times, vy_list, marker_pts = _run_flow_pass(
            _iter_roi_frames_cpu(
                p,
                x0,
                y0,
                x1,
                y1,
                dec_w,
                dec_h,
                window_start_sec=window_start_sec,
                window_dur_sec=window_dur_sec,
                fps=fps,
            ),
            fps,
            roi_w,
            roi_h,
            store_grays=store_grays,
            mag_thresh=mag_thr,
            axis=axis,
            skip_flow_when_marker_locked=skip_flow_when_marker_locked,
            marker_mode=marker_mode,
        )
    return decoder, roi_w, roi_h, grays, times, vy_list, marker_pts


def _station_axis(station: str, roi: tuple[float, float, float, float], axis: str | None) -> str:
    """Resolve primary motion axis (`'x'` for upper horizontal Fly swing arms, `'y'` elsewhere)."""
    if axis in ("x", "y"):
        return axis
    return "x" if ((station or "").strip().lower() == "chest_fly_cam" and float(roi[1]) < 0.40) else "y"


def extract_equipment_track(
    video_path: str | Path,
    station: str = "rack_barbell",
    *,
    roi_norm: tuple[float, float, float, float] | None = None,
    min_reps: float = 2.5,
    use_nvdec: bool = True,
    window_start_sec: float = 0.0,
    window_dur_sec: float | None = None,
    axis: str | None = None,
    stations_path: str | Path | None = None,
) -> dict[str, Any] | None:
    """Scan frames sequentially at native fps to extract vertical/horizontal equipment trajectory & rest/motion signals."""
    t_start = time.perf_counter()
    p = Path(video_path)
    if not p.is_file():
        return None
    meta = _probe_video_meta(p)
    if meta is None:
        return None
    fps, fw, fh, dur_est = meta
    rois_map = get_effective_station_rois(stations_path)
    roi = roi_norm or rois_map.get(station) or rois_map.get("rack_barbell") or _sc.DEFAULT_STATION_ROIS["rack_barbell"]
    eff_axis = _station_axis(station, roi, axis)
    eff_marker_mode = _station_marker_mode(station)
    min_frames = max(20, int(round(fps * 3.0)))

    decoder, roi_w, roi_h, grays, times, vy_list, marker_pts = _stream_roi_pass(
        p,
        fps,
        fw,
        fh,
        roi,
        target_w=80,
        use_nvdec=use_nvdec,
        window_start_sec=window_start_sec,
        window_dur_sec=window_dur_sec,
        store_grays=True,
        min_frames=min_frames,
        axis=eff_axis,
        marker_mode=eff_marker_mode,
    )

    n = len(grays)
    if n < min_frames:
        return None
    if (
        window_dur_sec is None
        and window_start_sec == 0.0
        and dur_est > 1.0
        and n > 0
        and abs((n / fps) - dur_est) > max(1.5, 0.08 * dur_est)
    ):
        fps = float(n) / float(dur_est)
        times_arr = np.arange(n, dtype=np.float64) / fps
        dur = float(dur_est)
    else:
        dur = float(times[-1] + (1.0 / fps))
        times_arr = np.asarray(times, dtype=np.float64)

    # Require >= 70% marker visibility AND no >1.5s dropout gap so partial clamp shadows never amputate late reps
    valid_idx = [i for i, pt in enumerate(marker_pts) if pt is not None]
    max_gap_fr = 0
    if len(valid_idx) >= 2:
        max_gap_fr = max(valid_idx[k] - valid_idx[k - 1] for k in range(1, len(valid_idx)))
    has_marker_track = (
        len(valid_idx) >= max(8, int(0.70 * n))
        and max_gap_fr <= max(10, int(round(1.5 * fps)))
    )

    smooth_win = max(3, int(round(0.2 * fps)) | 1)

    def _run_track_ext(use_marker: bool) -> tuple[list[tuple[int, float, str]], float, np.ndarray, np.ndarray, np.ndarray | None, np.ndarray | None]:
        if use_marker:
            pres_i = np.array([i for i, pt in enumerate(marker_pts) if pt is not None], dtype=np.float64)
            mx_arr = np.interp(np.arange(n, dtype=np.float64), pres_i, np.array([marker_pts[int(i)][0] for i in pres_i]))
            my_arr = np.interp(np.arange(n, dtype=np.float64), pres_i, np.array([marker_pts[int(i)][1] for i in pres_i]))
            primary_c = mx_arr if eff_axis == "x" else my_arr
            y_raw = primary_c - np.median(primary_c)
            y_smooth = _boxcar_smooth(y_raw, win=smooth_win)
            y_det = y_smooth - _rolling_median(y_smooth, max(5, int(round(fps * 4.0))))
            min_proms = (10.0, 7.0, 4.5)
            min_stroke_px = 6.5
        else:
            mx_arr = None
            my_arr = None
            y_cum = np.cumsum(np.asarray(vy_list, dtype=np.float64))
            y_smooth = _boxcar_smooth(y_cum, win=smooth_win)
            y_det = y_smooth - _rolling_median(y_smooth, max(5, int(round(fps * 3.0))))
            min_proms = (10.0, 7.0)
            min_stroke_px = (
                18.0
                if "cable" in station
                else (10.5 if station == "smith_bar" else (6.5 if station == "chest_fly_cam" else 13.5))
            )

        best_ext: list[tuple[int, float, str]] = []
        best_cov = -1.0
        best_stroke = 0.0
        best_det = y_det
        for prom in min_proms:
            cand = _zigzag_extrema_1d(y_det, times_arr, min_prom=prom)
            if len(cand) < 6 or ((len(cand) - 1) // 2) < int(math.floor(min_reps)):
                continue
            amps = [abs(cand[k][1] - cand[k - 1][1]) for k in range(1, len(cand))]
            cand_stroke = float(np.median(amps)) if amps else 0.0
            if cand_stroke < min_stroke_px:
                continue
            adapt_prom = max(prom, 0.48 * cand_stroke)
            if adapt_prom > prom + 0.5:
                cand_adapt = _zigzag_extrema_1d(y_det, times_arr, min_prom=adapt_prom)
                if len(cand_adapt) >= 6:
                    a_amps = [abs(cand_adapt[k][1] - cand_adapt[k - 1][1]) for k in range(1, len(cand_adapt))]
                    a_stroke = float(np.median(a_amps)) if a_amps else 0.0
                    if a_stroke >= min_stroke_px:
                        cand = cand_adapt
                        cand_stroke = a_stroke
            cand = _prune_edge_and_phantom_extrema(cand, y_smooth, times_arr)
            if len(cand) < 6 or ((len(cand) - 1) // 2) < int(math.floor(min_reps)):
                continue
            span_t = float(times_arr[cand[-1][0]] - times_arr[cand[0][0]])
            cov = span_t + 0.25 * float(len(cand) - 1)
            if cov > best_cov + 0.5:
                best_cov = cov
                best_ext = cand
                best_stroke = cand_stroke

        # Low-rep fallback (`1` rep single or `2` rep double) when `min_reps < 2.5` and 3+ rep path returned empty
        if not best_ext and min_reps < 2.5 and station in ("rack_barbell", "smith_bar"):
            y_det_slow = y_smooth - _rolling_median(y_smooth, max(5, int(round(fps * 4.5))))
            for det_sig in (y_det, y_det_slow):
                for prom in (16.0, 12.0, 9.0):
                    for cand in _zigzag_all_runs_1d(det_sig, times_arr, min_prom=prom, max_half_sec=5.5):
                        cand = _trim_low_rep_edge_blips(cand, y_smooth)
                        if not _is_valid_low_rep_bar_run(
                            cand,
                            y_smooth,
                            times_arr,
                            min_reps=min_reps,
                            min_stroke_px=min_stroke_px,
                            use_marker=use_marker,
                            fps=fps,
                        ):
                            continue
                        amps = [abs(cand[k][1] - cand[k - 1][1]) for k in range(1, len(cand))]
                        cand_stroke = float(np.median(amps)) if amps else 0.0
                        span_t = float(times_arr[cand[-1][0]] - times_arr[cand[0][0]])
                        cov = cand_stroke + 2.0 * float(len(cand) - 1) + 0.5 * span_t
                        if cov > best_cov + 0.5:
                            best_cov = cov
                            best_ext = cand
                            best_stroke = cand_stroke
                            best_det = det_sig
        return best_ext, best_stroke, best_det, y_smooth, mx_arr, my_arr

    marker_used = has_marker_track
    ext, stroke_px, y_detrend, y_smooth_sel, mx, my = _run_track_ext(marker_used)
    if marker_used and not ext:
        # Fall back to bare-steel Farneback flow if marker was partially occluded
        marker_used = False
        ext, stroke_px, y_detrend, y_smooth_sel, mx, my = _run_track_ext(False)

    rep_count = float((len(ext) - 1) // 2)
    min_ext_len = 3 if (min_reps < 2.5 and station in ("rack_barbell", "smith_bar")) else 6
    if (len(ext) - 1) * 0.5 < min_reps or len(ext) < min_ext_len or stroke_px <= 0.0:
        return None

    first_rep_idx = int(ext[0][0])
    last_rep_idx = int(ext[-1][0])

    # Auto-lock onto active equipment pixels inside [first_rep_idx .. last_rep_idx]
    step = max(1, (last_rep_idx - first_rep_idx) // 45)
    rep_stack = np.stack([grays[k].astype(np.float32) for k in range(first_rep_idx, last_rep_idx + 1, step)], axis=0)
    std_map = np.std(rep_stack, axis=0)
    active_mask = std_map >= max(3.5, float(np.percentile(std_map, 78)))
    if int(active_mask.sum()) < max(40, int(0.04 * roi_w * roi_h)):
        active_mask = np.ones((roi_h, roi_w), dtype=bool)

    if marker_used:
        # Sub-pixel displacement velocity (scaled to visually match gray units) & rest displacement
        disp = np.zeros(n, dtype=np.float64)
        for k in range(1, n):
            dx = mx[k] - mx[k - 1]
            dy = my[k] - my[k - 1]
            d2 = (mx[k] - mx[k - 2]) * 0.5 if k >= 2 else dx
            dy2 = (my[k] - my[k - 2]) * 0.5 if k >= 2 else dy
            disp[k] = max(float(np.hypot(dx, dy)), float(np.hypot(d2, dy2)))
        motion_sig = disp
        # Find quiet pre-unrack (or post-rack) rest position
        pre_lo = 0
        pre_hi = max(5, first_rep_idx - int(round(1.5 * fps)))
        post_lo = min(n - 5, last_rep_idx + int(round(1.5 * fps)))
        post_hi = n
        cands = list(range(pre_lo, pre_hi)) if (pre_hi - pre_lo) >= 6 else list(range(post_lo, post_hi))
        quiet_cands = sorted(cands, key=lambda idx: motion_sig[idx])[: min(8, len(cands))]
        ref_x = float(np.median([mx[i] for i in quiet_cands]))
        ref_y = float(np.median([my[i] for i in quiet_cands]))
        rest_dist = np.hypot(mx - ref_x, my - ref_y)
        ref_source = "pre" if (pre_hi - pre_lo) >= 6 else "post"
        ref_indices = list(range(pre_lo, pre_hi)) if ref_source == "pre" else list(range(post_lo, post_hi))
    else:
        motion_sig = np.zeros(n, dtype=np.float64)
        vecs = [grays[k][active_mask].astype(np.float32) for k in range(n)]
        for k in range(1, n):
            d1 = float(np.mean(np.abs(vecs[k] - vecs[k - 1])))
            d2 = float(np.mean(np.abs(vecs[k] - vecs[k - 2]))) * 0.65 if k >= 2 else 0.0
            motion_sig[k] = max(d1, d2)

        pre_hi = max(0, first_rep_idx - int(round(1.5 * fps)))
        post_lo = min(n, last_rep_idx + int(round(1.5 * fps)))
        pre_ok = pre_hi >= max(6, int(round(1.2 * fps)))
        ref_source = "pre" if pre_ok else "post"
        ref_indices = list(range(0, pre_hi)) if pre_ok else list(range(post_lo, n))
        if len(ref_indices) < 4:
            ref_indices = list(range(0, min(n, 8)))
        scored = sorted((motion_sig[idx], idx) for idx in ref_indices if idx > 0)
        top_idx = [idx for _, idx in scored[: min(5, len(scored))]] or ref_indices[:3]
        ref_vec = np.median(np.stack([vecs[idx] for idx in top_idx], axis=0), axis=0)
        rest_dist = np.array([float(np.mean(np.abs(v - ref_vec))) for v in vecs], dtype=np.float64)

    return {
        "videoPath": str(p),
        "station": station,
        "roiNorm": roi,
        "fps": fps,
        "nFrames": n,
        "durSec": dur,
        "times": times_arr,
        "yDetrend": y_detrend,
        "extrema": ext,
        "firstRepIdx": first_rep_idx,
        "lastRepIdx": last_rep_idx,
        "repCount": round(rep_count, 1),
        "strokePx": round(stroke_px, 2),
        "motionSig": motion_sig,
        "restDist": rest_dist,
        "refIndices": ref_indices,
        "refSource": ref_source,
        "markerUsed": marker_used,
        "axis": eff_axis,
        "roiW": int(roi_w),
        "roiH": int(roi_h),
        "markerX": mx,
        "markerY": my,
        "decoder": decoder,
        "extractSec": round(time.perf_counter() - t_start, 3),
    }


def detect_bar_lift_bounds(
    video_path: str | Path,
    station: str = "rack_barbell",
    *,
    roi_norm: tuple[float, float, float, float] | None = None,
    pre_pad_sec: float = 0.25,
    post_pad_sec: float = 0.25,
    min_reps: float = 2.5,
    use_nvdec: bool = True,
    window_start_sec: float = 0.0,
    window_dur_sec: float | None = None,
    use_pose_veto: bool = True,
    axis: str | None = None,
    expected_reps: float | None = None,
    is_unilateral: bool = False,
    is_bench: bool = False,
) -> dict[str, Any] | None:
    """Detect `[first bar movement - 250ms .. last bar movement + 250ms]` for `>2` rep A-tier lifts."""
    trk = extract_equipment_track(
        video_path,
        station,
        roi_norm=roi_norm,
        min_reps=min_reps,
        use_nvdec=use_nvdec,
        window_start_sec=window_start_sec,
        window_dur_sec=window_dur_sec,
        axis=axis,
    )
    fb_rois = get_effective_station_fallback_rois()
    if trk is None and roi_norm is None and station in fb_rois:
        trk = extract_equipment_track(
            video_path,
            station,
            roi_norm=fb_rois[station],
            min_reps=min_reps,
            use_nvdec=use_nvdec,
            window_start_sec=window_start_sec,
            window_dur_sec=window_dur_sec,
            axis=axis,
        )
    if trk is None:
        return None

    fps = float(trk["fps"])
    n = int(trk["nFrames"])
    dur = float(trk["durSec"])
    times = trk["times"]
    motion_sig = trk["motionSig"]
    rest_dist = trk["restDist"]
    first_rep_idx = int(trk["firstRepIdx"])
    last_rep_idx = int(trk["lastRepIdx"])
    marker_used = bool(trk["markerUsed"])

    # Noise floor estimation + proportional floor against H.264 room-mirror flicker
    if marker_used:
        m_thr = 0.55
        r_thr = 3.2
        has_rest_sig = float(np.percentile(rest_dist[first_rep_idx : last_rep_idx + 1], 75)) >= 4.0
    else:
        low_slice = np.sort(motion_sig)[: max(6, int(0.25 * n))]
        noise_med = float(np.median(low_slice))
        noise_mad = float(np.median(np.abs(low_slice - noise_med)))
        rep_mot_p85 = float(np.percentile(motion_sig[first_rep_idx : last_rep_idx + 1], 85))
        m_thr = max(noise_med + max(0.75, 4.5 * noise_mad), noise_med * 1.85 + 0.65, 0.09 * rep_mot_p85)

        ref_idx = trk["refIndices"]
        rest_low = float(np.percentile(rest_dist[ref_idx], 25)) if ref_idx else float(np.percentile(rest_dist, 10))
        rep_high = float(np.percentile(rest_dist[first_rep_idx : last_rep_idx + 1], 75))
        has_rest_sig = (rep_high - rest_low) >= 2.0
        r_thr = rest_low + 0.28 * (rep_high - rest_low)

    quiet_run = max(7, int(round(0.32 * fps)))
    if station == "rack_barbell":
        max_lookback_sec = 5.5 if is_bench else 7.5
        max_lookahead_sec = 6.0
    elif station == "smith_bar":
        max_lookback_sec = 7.5
        max_lookahead_sec = 4.5
    else:
        max_lookback_sec = 3.5
        max_lookahead_sec = 3.5

    def _is_at_rest(k: int) -> bool:
        if has_rest_sig and rest_dist[k] > r_thr:
            return False
        eff_m_thr = m_thr * (1.75 if (has_rest_sig and rest_dist[k] <= r_thr * 0.65) else 1.0)
        return motion_sig[k] <= eff_m_thr

    # Split extrema chain on settled rest gap (>=2.2s on rack lifts, >=1.8s mid-set for lifted Smith bars vs 0.85s at rest height;
    # for 1–2 rep chains allow a 4.5s brace/setup pause before Rep 1 so heavy single unracks aren't chopped in half).
    gap_sec = (
        4.5
        if (min_reps < 2.5 and len(trk["extrema"]) <= 5 and station in ("rack_barbell", "smith_bar"))
        else (2.2 if station == "rack_barbell" else (1.25 if "cable" in station else 0.85))
    )
    rest_gap_run = max(12, int(round(gap_sec * fps)))
    smith_lifted_gap_run = max(rest_gap_run, int(round(1.8 * fps)))
    raw_ext = list(trk["extrema"])
    segs: list[list[tuple[int, float, str]]] = [[raw_ext[0]]]
    for ex in raw_ext[1:]:
        p_prev = int(segs[-1][-1][0])
        p_cur = int(ex[0])
        req_run = rest_gap_run
        if station == "smith_bar" and has_rest_sig and float(np.median(rest_dist[p_prev : p_cur + 1])) > 1.15 * r_thr:
            req_run = smith_lifted_gap_run
        streak_g = 0
        has_gap = False
        for k in range(p_prev, p_cur + 1):
            if _is_at_rest(k):
                streak_g += 1
                if streak_g >= req_run:
                    has_gap = True
                    break
            else:
                streak_g = 0
        if has_gap:
            segs.append([ex])
        else:
            segs[-1].append(ex)
    try:
        import lift_detector as _ld  # type: ignore

        targets = _ld._target_rep_candidates(expected_reps, is_unilateral=is_unilateral)
    except Exception:
        targets = []

    min_ext_req = 3 if (min_reps < 2.5 and station in ("rack_barbell", "smith_bar")) else 6

    def _seg_score(seg: list[tuple[int, float, str]]) -> tuple[float, int, float]:
        dur_s = float(times[seg[-1][0]] - times[seg[0][0]])
        reps_s = (len(seg) - 1) * 0.5
        if targets and len(seg) >= min_ext_req and reps_s >= min_reps:
            best_t = min(targets, key=lambda t: abs(reps_s - t))
            dist = abs(reps_s - best_t)
            sigma = max(1.25, 0.22 * best_t)
            prox = math.exp(-0.5 * (dist / sigma) ** 2)
            return (round(prox * 10.0 + min(4.0, len(seg) * 0.15), 4), len(seg), dur_s)
        return (0.0, len(seg), dur_s)

    ext_list = max(segs, key=_seg_score)
    if len(ext_list) < min_ext_req or (len(ext_list) - 1) * 0.5 < min_reps:
        return None

    move_last_rep_idx = int(ext_list[-1][0])
    head_settled_sec: float | None = None
    tail_exit_sec: float | None = None
    if use_pose_veto and station == "smith_bar":
        vetoed, ext_list, head_settled_sec, tail_exit_sec = _inspect_smith_pose_and_tail(
            Path(video_path),
            ext_list,
            times,
            window_start_sec=float(window_start_sec),
        )
        if vetoed or len(ext_list) < min_ext_req:
            return None

    if use_pose_veto and station in ("rack_barbell", "smith_bar") and ((len(ext_list) - 1) // 2) < 3:
        if not _verify_low_rep_bar_pose_sync(
            Path(video_path),
            ext_list,
            times,
            station=station,
            window_start_sec=float(window_start_sec),
            is_bench=is_bench,
        ):
            return None

    pre_prune_ext = list(ext_list)
    if targets and len(ext_list) >= 6:
        try:
            import lift_detector as _ld  # type: ignore

            pruned = _ld._prune_edge_extrema_to_target(ext_list, times, targets)
            if len(pruned) >= 6 and (len(pruned) - 1) * 0.5 >= min_reps:
                ext_list = pruned
        except Exception:
            pass

    first_rep_idx = int(ext_list[0][0])
    last_rep_idx = int(ext_list[-1][0])
    tail_scan_idx = max(last_rep_idx, move_last_rep_idx)

    # Advance last_rep_idx across active equipment pulses if flow missed trailing floor-touch reps (e.g. Deadlift)
    still_run = max(28, int(round(1.35 * fps)))
    if station == "rack_barbell":
        rack_still_run = max(still_run, rest_gap_run)
        pulse_scan_max = min(n - 1, int(round(last_rep_idx + 14.0 * fps)))
        rep_mot_med = float(np.median(motion_sig[first_rep_idx : last_rep_idx + 1]))
        pulse_thr = max(m_thr * 1.8, rep_mot_med * 0.55)
        m_still_cnt = 0
        r_still_cnt = 0
        for k in range(last_rep_idx + 1, pulse_scan_max + 1):
            if _is_at_rest(k):
                r_still_cnt += 1
                if r_still_cnt >= rest_gap_run:
                    break
            else:
                r_still_cnt = 0
            if motion_sig[k] <= m_thr * 1.1:
                m_still_cnt += 1
                if m_still_cnt >= rack_still_run:
                    break
            else:
                m_still_cnt = 0
                if motion_sig[k] >= pulse_thr:
                    last_rep_idx = k
        tail_scan_idx = max(tail_scan_idx, last_rep_idx)

    # 1. Snap first bar movement (strictly require bar back at rest height `rest_dist <= r_thr` so walkout pauses aren't skipped)
    first_move_idx = first_rep_idx
    min_k = max(0, int(round(first_rep_idx - max_lookback_sec * fps)))
    if head_settled_sec is not None:
        cap_idx = int(ext_list[1][0]) if len(ext_list) > 1 else first_rep_idx
        min_first_idx = min(cap_idx, int(np.searchsorted(times, head_settled_sec)))
        min_k = max(min_k, min(first_rep_idx, min_first_idx))
    else:
        min_first_idx = 0
    streak = 0
    found_pre_rest = False
    for k in range(first_rep_idx, min_k - 1, -1):
        if _is_at_rest(k):
            streak += 1
            if streak >= quiet_run:
                first_move_idx = min(first_rep_idx, k + quiet_run)
                found_pre_rest = True
                break
        else:
            streak = 0

    if not found_pre_rest:
        if station == "rack_barbell" and has_rest_sig and not marker_used:
            rest_hit = None
            for k in range(first_rep_idx, min_k - 1, -1):
                if rest_dist[k] <= r_thr:
                    rest_hit = k
                    break
            if rest_hit is not None:
                first_move_idx = rest_hit
            else:
                r_slice = rest_dist[min_k : first_rep_idx + 1]
                if len(r_slice):
                    if is_bench:
                        q_thr = float(np.min(r_slice)) + 0.15 * max(1.0, float(np.ptp(r_slice)))
                        quiet_offsets = [idx for idx, val in enumerate(r_slice) if float(val) <= q_thr]
                        first_move_idx = min_k + (quiet_offsets[-1] if quiet_offsets else int(np.argmin(r_slice)))
                    else:
                        first_move_idx = min_k + int(np.argmin(r_slice))
        else:
            search_slice = motion_sig[min_k : first_rep_idx + 1]
            if len(search_slice):
                low_rel = int(np.argmin(search_slice))
                first_move_idx = min_k + low_rel

    if head_settled_sec is not None:
        first_move_idx = max(first_move_idx, min_first_idx)

    while first_move_idx < first_rep_idx and motion_sig[first_move_idx] <= m_thr * 0.9:
        first_move_idx += 1

    # 2. Snap last bar movement (walk forward from tail_scan_idx so post-rep rerack stays inside clip)
    last_move_idx = tail_scan_idx
    max_k = min(n - 1, int(round(tail_scan_idx + max_lookahead_sec * fps)))
    streak = 0
    m_streak = 0
    found_post_rest = False
    for k in range(tail_scan_idx, max_k + 1):
        if _is_at_rest(k):
            streak += 1
            if streak >= quiet_run:
                last_move_idx = max(tail_scan_idx, k - quiet_run)
                found_post_rest = True
                break
        else:
            streak = 0
        if motion_sig[k] <= m_thr * 1.1:
            m_streak += 1
            if m_streak >= still_run:
                last_move_idx = max(tail_scan_idx, k - still_run)
                found_post_rest = True
                break
        else:
            m_streak = 0

    if not found_post_rest:
        streak_m = 0
        for k in range(tail_scan_idx, max_k + 1):
            if motion_sig[k] <= m_thr * 1.25:
                streak_m += 1
                if streak_m >= quiet_run:
                    last_move_idx = max(tail_scan_idx, k - quiet_run)
                    found_post_rest = True
                    break
            else:
                streak_m = 0
        if not found_post_rest:
            last_move_idx = min(n - 1, tail_scan_idx + int(round(1.5 * fps)))

    if not found_post_rest and tail_exit_sec is not None:
        max_last_idx = min(n - 1, max(last_rep_idx, int(np.searchsorted(times, tail_exit_sec + 0.25))))
        last_move_idx = min(last_move_idx, max_last_idx)

    while last_move_idx > tail_scan_idx and motion_sig[last_move_idx] <= m_thr * 0.9:
        last_move_idx -= 1

    first_move_s = float(times[first_move_idx])
    last_move_s = float(times[last_move_idx])
    start_s = max(0.0, round(first_move_s - pre_pad_sec, 3))
    end_s = min(dur, round(last_move_s + post_pad_sec, 3))

    # If a pre-rep setup pause split off the initial rest anchor (e.g. Deadlift pull from floor),
    # prepend `first_move_idx` when a real half-stroke happened between `first_move_idx` and `first_rep_idx`.
    y_det_arr = trk["yDetrend"]

    def _restore_edge_anchors(seq: list[tuple[int, float, str]]) -> list[tuple[int, float, str]]:
        out_seq = list(seq)
        if not out_seq:
            return out_seq
        f_idx = int(out_seq[0][0])
        if (
            len(out_seq) % 2 == 0
            and (f_idx - first_move_idx) >= max(6, int(round(0.35 * fps)))
            and abs(float(y_det_arr[f_idx]) - float(y_det_arr[first_move_idx])) >= 0.45 * float(trk["strokePx"])
        ):
            first_kind = "max" if out_seq[0][2] == "min" else "min"
            out_seq = [(first_move_idx, float(y_det_arr[first_move_idx]), first_kind)] + out_seq
        l_idx = int(out_seq[-1][0])
        if (
            len(out_seq) % 2 == 0
            and (last_move_idx - l_idx) >= max(6, int(round(0.35 * fps)))
            and abs(float(y_det_arr[last_move_idx]) - float(y_det_arr[l_idx])) >= 0.45 * float(trk["strokePx"])
        ):
            last_kind = "max" if out_seq[-1][2] == "min" else "min"
            out_seq = out_seq + [(last_move_idx, float(y_det_arr[last_move_idx]), last_kind)]
        return out_seq

    ext_list = _restore_edge_anchors(ext_list)
    full_reps = int((len(ext_list) - 1) // 2)
    if targets and pre_prune_ext != ext_list:
        blind_ext = _restore_edge_anchors(pre_prune_ext)
        blind_full_reps = int((len(blind_ext) - 1) // 2)
    else:
        blind_ext = ext_list
        blind_full_reps = full_reps
    bar_dts = [float(times[ext_list[k][0]] - times[ext_list[k - 1][0]]) for k in range(1, len(ext_list))]
    bar_amps = [abs(float(ext_list[k][1]) - float(ext_list[k - 1][1])) for k in range(1, len(ext_list))]
    b_bar_dts = [float(times[blind_ext[k][0]] - times[blind_ext[k - 1][0]]) for k in range(1, len(blind_ext))]
    b_bar_amps = [abs(float(blind_ext[k][1]) - float(blind_ext[k - 1][1])) for k in range(1, len(blind_ext))]
    bar_snr = float(trk["strokePx"]) / (6.5 if marker_used else 13.5)
    try:
        import lift_detector as _ld  # type: ignore

        bar_conf = _ld.compute_rep_confidence(
            rep_count=float(full_reps),
            blind_reps=float(blind_full_reps),
            dts=bar_dts,
            amps=bar_amps,
            snr=bar_snr,
            marker_used=marker_used,
            cal_active=False,
        )
        blind_conf = _ld.compute_rep_confidence(
            rep_count=float(blind_full_reps),
            blind_reps=None,
            dts=b_bar_dts,
            amps=b_bar_amps,
            snr=bar_snr,
            marker_used=marker_used,
            cal_active=False,
        )
    except Exception:
        bar_conf = 0.75
        blind_conf = 0.75
    det_method = f"bar_marker:{station}" if marker_used else f"flow:{station}"
    unilateral_split = detect_unilateral_split(blind_ext, times)

    return {
        "startSec": start_s,
        "endSec": end_s,
        "durationSec": round(end_s - start_s, 3),
        "clipDurSec": round(dur, 3),
        "firstMoveSec": round(first_move_s, 3),
        "lastMoveSec": round(last_move_s, 3),
        "repStartSec": round(float(times[first_rep_idx]), 3),
        "repEndSec": round(float(times[last_rep_idx]), 3),
        "repCount": full_reps,
        "blindRepCount": float(blind_full_reps),
        "repConfidence": bar_conf,
        "blindConfidence": blind_conf,
        "detectorMethod": det_method,
        "unilateralSplit": unilateral_split,
        "strokePx": trk["strokePx"],
        "hasRestSig": has_rest_sig,
        "foundPreRest": found_pre_rest,
        "foundPostRest": found_post_rest,
        "markerUsed": marker_used,
        "decoder": trk.get("decoder", "cpu"),
        "motionThresh": round(m_thr, 3),
        "restThresh": round(r_thr, 3),
        "station": station,
        "roiNorm": trk["roiNorm"],
        "fps": round(fps, 2),
        "elapsedSec": trk["extractSec"],
        "_debug": trk,
    }


def _scan_stage_a_candidates(
    p: Path,
    station: str,
    roi: tuple[float, float, float, float],
    fps: float,
    fw: int,
    fh: int,
    *,
    min_reps: float,
    use_nvdec: bool,
    stage_a_width: int,
    window_start_sec: float = 0.0,
    window_dur_sec: float | None = None,
    axis: str | None = None,
    dur_est: float = 0.0,
) -> dict[str, Any] | None:
    min_frames = max(12, int(round(fps * 4.0)))
    eff_axis = _station_axis(station, roi, axis)
    eff_marker_mode = _station_marker_mode(station)
    eff_target_w = max(64, int(stage_a_width))
    decoder, roi_w, _roi_h, _grays, times, vy_list, marker_pts = _stream_roi_pass(
        p,
        fps,
        fw,
        fh,
        roi,
        target_w=eff_target_w,
        use_nvdec=use_nvdec,
        window_start_sec=window_start_sec,
        window_dur_sec=window_dur_sec,
        store_grays=False,
        min_frames=min_frames,
        axis=eff_axis,
        skip_flow_when_marker_locked=False,
        marker_mode=eff_marker_mode,
    )
    n = len(times)
    if n < min_frames:
        return None
    valid_m = [pt for pt in marker_pts if pt is not None]
    marker_used = len(valid_m) >= max(8, int(0.42 * n))

    if (
        window_dur_sec is None
        and window_start_sec == 0.0
        and dur_est > 1.0
        and n > 0
        and abs((n / fps) - dur_est) > max(1.5, 0.08 * dur_est)
    ):
        fps = float(n) / float(dur_est)
        times_arr = np.arange(n, dtype=np.float64) / fps
        dur = float(dur_est)
    else:
        dur = float(times[-1] + (1.0 / fps))
        times_arr = np.asarray(times, dtype=np.float64)
    scale_to_80 = 80.0 / float(max(1, roi_w))
    smooth_win = max(3, int(round(0.2 * fps)) | 1)
    fps_norm = float(fps) / 25.0

    def _eval_stage_a_signal(use_marker: bool) -> tuple[np.ndarray, list[tuple[float, float, float, float, float]]]:
        if use_marker:
            pres_i = np.array([i for i, pt in enumerate(marker_pts) if pt is not None], dtype=np.float64)
            coord_idx = 0 if eff_axis == "x" else 1
            my = np.interp(np.arange(n, dtype=np.float64), pres_i, np.array([marker_pts[int(i)][coord_idx] * scale_to_80 for i in pres_i]))
            y_raw = my - np.median(my)
            y_smooth = _boxcar_smooth(y_raw, win=smooth_win)
            y_detrend = y_smooth - _rolling_median(y_smooth, max(5, int(round(fps * 4.0))))
            min_proms = (10.0, 7.0, 4.5)
            min_stroke_px = 6.5
        else:
            y_cum = np.cumsum(np.asarray(vy_list, dtype=np.float64) * scale_to_80)
            y_smooth = _boxcar_smooth(y_cum, win=smooth_win)
            y_detrend = y_smooth - _rolling_median(y_smooth, max(5, int(round(fps * 3.0))))
            min_proms = (10.0, 7.0)
            min_stroke_px = (
                18.0
                if "cable" in station
                else (10.5 if station == "smith_bar" else (6.5 if station == "chest_fly_cam" else 13.5))
            )

        vel_raw = (np.abs(np.gradient(y_smooth)) if use_marker else (np.abs(np.asarray(vy_list, dtype=np.float64)) * scale_to_80)) * fps_norm
        vel_smooth = _boxcar_smooth(vel_raw, win=max(3, int(round(0.4 * fps)) | 1))
        flat_run_frames = max(12, int(round(2.2 * fps)))
        is_flat = vel_smooth <= 0.40

        def _split_run_on_flat_gaps(run: list[tuple[int, float, str]]) -> list[list[tuple[int, float, str]]]:
            if len(run) < 2:
                return [run]
            out_runs: list[list[tuple[int, float, str]]] = [[run[0]]]
            for ex in run[1:]:
                k0 = int(out_runs[-1][-1][0])
                k1 = int(ex[0])
                streak = 0
                split_here = False
                for k in range(k0, k1 + 1):
                    if is_flat[k]:
                        streak += 1
                        if streak >= flat_run_frames:
                            split_here = True
                            break
                    else:
                        streak = 0
                if split_here:
                    out_runs.append([ex])
                else:
                    out_runs[-1].append(ex)
            return out_runs

        cands_out: list[tuple[float, float, float, float, float]] = []
        for prom in min_proms:
            for base_run in _zigzag_all_runs_1d(y_detrend, times_arr, min_prom=prom):
                amps_b = [abs(base_run[k][1] - base_run[k - 1][1]) for k in range(1, len(base_run))]
                med_b = float(np.median(amps_b)) if amps_b else 0.0
                adapt_p = max(prom, 0.48 * med_b)
                runs_to_check = (
                    _zigzag_all_runs_1d(y_detrend, times_arr, min_prom=adapt_p)
                    if adapt_p > prom + 0.5
                    else [base_run]
                )
                for arun in runs_to_check:
                    for run in _split_run_on_flat_gaps(arun):
                        run = _prune_edge_and_phantom_extrema(run, y_smooth, times_arr)
                        if len(run) < 6:
                            continue
                        reps = float((len(run) - 1) // 2)
                        if (len(run) - 1) * 0.5 < min_reps:
                            continue
                        t0 = float(times_arr[run[0][0]])
                        t1 = float(times_arr[run[-1][0]])
                        span_t = t1 - t0
                        if span_t < 3.5:
                            continue
                        amps = [abs(run[k][1] - run[k - 1][1]) for k in range(1, len(run))]
                        med_stroke = float(np.median(amps)) if amps else 0.0
                        if med_stroke < min_stroke_px:
                            continue
                        score = span_t + 0.25 * float(len(run) - 1)
                        cands_out.append((t0, t1, reps, med_stroke, score))

        if min_reps < 2.5 and station in ("rack_barbell", "smith_bar"):
            y_det_slow = y_smooth - _rolling_median(y_smooth, max(5, int(round(fps * 4.5))))
            for det_sig in (y_detrend, y_det_slow):
                for prom in (16.0, 12.0, 9.0):
                    for arun in _zigzag_all_runs_1d(det_sig, times_arr, min_prom=prom, max_half_sec=5.5):
                        # Only split long multi-set chains on flat gaps; keep 1–2 rep chains intact across a 2–4s unrack brace
                        sub_runs = [arun] if len(arun) <= 5 else _split_run_on_flat_gaps(arun)
                        for run in sub_runs:
                            run = _trim_low_rep_edge_blips(run, y_smooth)
                            if len(run) >= 6:
                                continue
                            if not _is_valid_low_rep_bar_run(
                                run,
                                y_smooth,
                                times_arr,
                                min_reps=min_reps,
                                min_stroke_px=min_stroke_px,
                                use_marker=use_marker,
                                fps=fps,
                            ):
                                continue
                            t0 = float(times_arr[run[0][0]])
                            t1 = float(times_arr[run[-1][0]])
                            reps = float((len(run) - 1) // 2)
                            amps = [abs(run[k][1] - run[k - 1][1]) for k in range(1, len(run))]
                            med_stroke = float(np.median(amps)) if amps else 0.0
                            score = (t1 - t0) + 0.25 * float(len(run) - 1)
                            cands_out.append((t0, t1, reps, med_stroke, score))
        return y_detrend, cands_out

    y_detrend, raw_cands = _eval_stage_a_signal(marker_used)
    if marker_used and not raw_cands:
        flow_detrend, flow_cands = _eval_stage_a_signal(False)
        if flow_cands:
            y_detrend, raw_cands = flow_detrend, flow_cands
            marker_used = False

    merged: list[list[Any]] = []
    for t0, t1, reps, stroke, score in sorted(raw_cands, key=lambda c: c[0]):
        if merged and t0 <= float(merged[-1][1]) + 3.0:
            merged[-1][0] = min(float(merged[-1][0]), t0)
            merged[-1][1] = max(float(merged[-1][1]), t1)
            if score > float(merged[-1][4]):
                merged[-1][2], merged[-1][3], merged[-1][4] = reps, stroke, score
        else:
            merged.append([t0, t1, reps, stroke, score])

    return {
        "decoder": decoder,
        "durSec": dur,
        "times": times_arr,
        "yDetrend": y_detrend,
        "markerUsed": marker_used,
        "candidates": [
            {
                "repStartSec": round(float(c[0]), 3),
                "repEndSec": round(float(c[1]), 3),
                "repCount": round(float(c[2]), 1),
                "strokePx": round(float(c[3]), 2),
            }
            for c in merged
        ],
    }


def detect_bar_lifts_multi(
    video_path: str | Path,
    station: str = "rack_barbell",
    *,
    roi_norm: tuple[float, float, float, float] | None = None,
    pre_pad_sec: float = 0.25,
    post_pad_sec: float = 0.25,
    min_reps: float = 2.5,
    use_nvdec: bool = True,
    stage_a_width: int = 56,
    window_start_sec: float = 0.0,
    window_dur_sec: float | None = None,
    axis: str | None = None,
    expected_reps: float | None = None,
    is_unilateral: bool = False,
    is_bench: bool = False,
) -> dict[str, Any]:
    """Two-stage streaming multi-set extractor for Landmark 2 (O(1)-RAM scan + local Landmark 1 trim)."""
    t_start = time.perf_counter()
    p = Path(video_path)
    rois_map = get_effective_station_rois()
    fb_rois = get_effective_station_fallback_rois()
    default_roi = rois_map.get(station) or rois_map.get("rack_barbell") or _sc.DEFAULT_STATION_ROIS["rack_barbell"]
    empty = {
        "videoPath": str(p),
        "station": station,
        "roiNorm": roi_norm or default_roi,
        "durSec": 0.0,
        "fps": 25.0,
        "decoder": "cpu",
        "stageACandidates": [],
        "lifts": [],
        "elapsedSec": 0.0,
        "_debug": {},
    }
    if not p.is_file():
        return empty
    meta = _probe_video_meta(p)
    if meta is None:
        return empty
    fps, fw, fh, dur_est = meta

    used_roi = roi_norm or default_roi
    stage_a = _scan_stage_a_candidates(
        p,
        station,
        used_roi,
        fps,
        fw,
        fh,
        min_reps=min_reps,
        use_nvdec=use_nvdec,
        stage_a_width=stage_a_width,
        window_start_sec=window_start_sec,
        window_dur_sec=window_dur_sec,
        axis=axis,
        dur_est=dur_est,
    )
    if stage_a is not None and not stage_a["candidates"] and roi_norm is None and station in fb_rois:
        fb_roi = fb_rois[station]
        fb_stage_a = _scan_stage_a_candidates(
            p,
            station,
            fb_roi,
            fps,
            fw,
            fh,
            min_reps=min_reps,
            use_nvdec=use_nvdec,
            stage_a_width=stage_a_width,
            window_start_sec=window_start_sec,
            window_dur_sec=window_dur_sec,
            axis=axis,
            dur_est=dur_est,
        )
        if fb_stage_a is not None and fb_stage_a["candidates"]:
            stage_a = fb_stage_a
            used_roi = fb_roi

    if stage_a is None:
        empty["fps"] = round(fps, 2)
        empty["durSec"] = round(dur_est, 3)
        empty["elapsedSec"] = round(time.perf_counter() - t_start, 3)
        return empty

    dur = float(stage_a["durSec"])
    cands = stage_a["candidates"]
    raw_lifts: list[dict[str, Any]] = []

    for ci, c in enumerate(cands):
        prev_end = float(cands[ci - 1]["repEndSec"]) if ci > 0 else 0.0
        next_start = float(cands[ci + 1]["repStartSec"]) if (ci + 1) < len(cands) else dur
        mid_prev = 0.5 * (prev_end + float(c["repStartSec"])) if ci > 0 else 0.0
        mid_next = 0.5 * (float(c["repEndSec"]) + next_start) if (ci + 1) < len(cands) else dur
        w_start = max(0.0, mid_prev, float(c["repStartSec"]) - 20.0)
        w_end = min(dur, mid_next, float(c["repEndSec"]) + 20.0)
        w_dur = w_end - w_start
        if w_dur < 5.0:
            continue
        res = detect_bar_lift_bounds(
            p,
            station,
            roi_norm=used_roi,
            pre_pad_sec=pre_pad_sec,
            post_pad_sec=post_pad_sec,
            min_reps=min_reps,
            use_nvdec=use_nvdec,
            window_start_sec=window_start_sec + w_start,
            window_dur_sec=w_dur,
            axis=axis,
            expected_reps=expected_reps,
            is_unilateral=is_unilateral,
            is_bench=is_bench,
        )
        if res is None:
            continue
        res.pop("_debug", None)
        for k in ("startSec", "endSec", "firstMoveSec", "lastMoveSec", "repStartSec", "repEndSec"):
            val = float(res[k]) + w_start
            res[k] = round(min(dur, max(0.0, val)), 3)
        res["clipDurSec"] = round(dur, 3)
        res["durationSec"] = round(max(0.0, float(res["endSec"]) - float(res["startSec"])), 3)
        res["windowStartSec"] = round(w_start, 3)
        raw_lifts.append(res)

    deduped: list[dict[str, Any]] = []
    for item in sorted(raw_lifts, key=lambda x: float(x["startSec"])):
        if deduped:
            prev = deduped[-1]
            ov = min(float(prev["endSec"]), float(item["endSec"])) - max(float(prev["startSec"]), float(item["startSec"]))
            if ov > 2.0:
                prev_score = float(prev["repCount"]) * float(prev["strokePx"])
                cur_score = float(item["repCount"]) * float(item["strokePx"])
                if cur_score > prev_score:
                    deduped[-1] = item
                continue
        deduped.append(item)

    return {
        "videoPath": str(p),
        "station": station,
        "roiNorm": used_roi,
        "durSec": round(dur, 3),
        "fps": round(fps, 2),
        "decoder": stage_a["decoder"],
        "stageACandidates": cands,
        "lifts": deduped,
        "elapsedSec": round(time.perf_counter() - t_start, 3),
        "_debug": {
            "times": stage_a["times"],
            "yDetrend": stage_a["yDetrend"],
            "markerUsed": stage_a["markerUsed"],
        },
    }


def _detect_cradle_marker_fraction(bgr_roi: np.ndarray) -> float:
    """Return fraction of pixels matching matte neon pink/cyan/orange/lime tape in DB stand ROI."""
    hsv = cv2.cvtColor(bgr_roi, cv2.COLOR_BGR2HSV)
    m_pink = cv2.inRange(hsv, (142, 110, 95), (176, 255, 255))
    m_cyan = cv2.inRange(hsv, (82, 120, 100), (106, 255, 255))
    m_orange = cv2.inRange(hsv, (6, 150, 125), (22, 255, 255))
    m_lime = cv2.inRange(hsv, (36, 120, 100), (78, 255, 255))
    mask = cv2.bitwise_or(cv2.bitwise_or(m_pink, m_cyan), cv2.bitwise_or(m_orange, m_lime))
    kernel = np.ones((3, 3), np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    return float((mask > 0).mean())


def _detect_white_grip_fraction(bgr_roi: np.ndarray) -> float:
    """Return fraction of bright low-saturation white pixels (PowerBlock hand grip inside stand ROI)."""
    hsv = cv2.cvtColor(bgr_roi, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (0, 0, 175), (180, 55, 255))
    kernel = np.ones((3, 3), np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    return float((mask > 0).mean())


def detect_db_rack_unracks(
    video_path: str | Path,
    roi_norm: tuple[float, float, float, float] | None = None,
    *,
    station: str = "db_rack",
    fps_sample: float = 1.5,
    window_start_sec: float = 0.0,
    window_dur_sec: float | None = None,
    min_dur_sec: float = 6.0,
    merge_gap_sec: float = 3.0,
    use_nvdec: bool = True,
) -> list[dict[str, Any]]:
    """Detect dumbbell/PowerBlock unracks via neon-handle drop, neon-cradle reveal, white-grip drop, or structural diff."""
    p = Path(video_path)
    if not p.is_file():
        return []
    meta = _probe_video_meta(p)
    if meta is None:
        return []
    fps, fw, fh, _ = meta
    rois_map = get_effective_station_rois()
    roi = roi_norm or rois_map.get(station) or rois_map.get("db_rack") or _sc.DEFAULT_STATION_ROIS["db_rack"]
    x0, y0, x1, y1, crop_w, crop_h, roi_w, roi_h = _compute_roi_geometry(fw, fh, roi, target_w=120)
    stride = max(1, int(round(fps / max(0.5, float(fps_sample)))))

    ff_bin = _resolve_ffmpeg_bin() if (use_nvdec and fw >= 16 and fh >= 16) else None
    raw_iter = (
        _iter_roi_frames_nvdec(
            p, x0, y0, crop_w, crop_h, roi_w, roi_h, ff_bin,
            window_start_sec=window_start_sec, window_dur_sec=window_dur_sec,
        )
        if ff_bin
        else _iter_roi_frames_cpu(
            p, x0, y0, x1, y1, roi_w, roi_h,
            window_start_sec=window_start_sec, window_dur_sec=window_dur_sec, fps=fps,
        )
    )

    samples_gray: list[np.ndarray] = []
    times: list[float] = []
    neon_fracs: list[float] = []
    white_fracs: list[float] = []

    for fi, bgr in enumerate(raw_iter):
        if fi % stride != 0:
            continue
        g = cv2.GaussianBlur(cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY), (3, 3), 0)
        samples_gray.append(g.astype(np.float32))
        times.append(fi / fps)
        neon_fracs.append(_detect_cradle_marker_fraction(bgr))
        white_fracs.append(_detect_white_grip_fraction(bgr))

    n = len(samples_gray)
    if n < 4:
        return []

    mot = np.zeros(n, dtype=np.float64)
    for k in range(1, n):
        mot[k] = float(np.mean(np.abs(samples_gray[k] - samples_gray[k - 1])))

    # Quiet baseline from the lowest-motion initial/edge frames (occupied DB stand before unrack)
    edge_n = max(3, min(n, max(3, int(round(0.25 * n)))))
    edge_idx = sorted(set(list(range(edge_n)) + list(range(max(0, n - edge_n), n))))
    quiet_order = sorted(edge_idx, key=lambda idx: mot[idx])
    ref_idx = quiet_order[: max(2, min(6, len(quiet_order)))]
    base_gray = np.median(np.stack([samples_gray[idx] for idx in ref_idx], axis=0), axis=0)
    base_neon = float(np.median([neon_fracs[idx] for idx in ref_idx]))
    max_neon = max(neon_fracs)
    min_neon = min(neon_fracs)
    base_white = float(np.median([white_fracs[idx] for idx in ref_idx]))
    min_white = min(white_fracs)

    # 1. Neon-on-handle disappearance (tape on PowerBlock top rails/handle gone when lifted)
    use_neon_drop = base_neon >= 0.025 and min_neon <= base_neon * 0.45 and (base_neon - min_neon) >= 0.015
    # 2. Neon cradle-bed reveal (matte tape under dumbbells revealed when lifted)
    use_neon_reveal = (not use_neon_drop) and (max_neon >= max(base_neon + 0.035, 0.045))
    # 3. Bare PowerBlock white hand grip disappearance (white grip missing while outer plates stay)
    use_white_drop = (
        not use_neon_drop
        and not use_neon_reveal
        and base_white >= 0.018
        and min_white <= base_white * 0.55
        and (base_white - min_white) >= 0.010
    )

    neon_reveal_thr = max(base_neon + 0.025, 0.035)
    neon_drop_thr = base_neon * 0.55
    white_drop_thr = base_white * 0.65

    # Edge-gradient diff ignores lighting flicker on empty dark cradles
    base_gx = cv2.Sobel(base_gray, cv2.CV_32F, 1, 0, ksize=3)
    base_gy = cv2.Sobel(base_gray, cv2.CV_32F, 0, 1, ksize=3)
    struct_diffs = np.zeros(n, dtype=np.float64)
    for k in range(n):
        gx = cv2.Sobel(samples_gray[k], cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(samples_gray[k], cv2.CV_32F, 0, 1, ksize=3)
        g_diff = float(np.mean(np.abs(gx - base_gx) + np.abs(gy - base_gy))) * 0.5
        l_diff = float(np.mean(np.abs(samples_gray[k] - base_gray)))
        struct_diffs[k] = 0.65 * g_diff + 0.35 * l_diff

    ref_s = float(np.median([struct_diffs[idx] for idx in ref_idx]))
    s_hi = float(np.percentile(struct_diffs, 90))
    struct_thr = max(ref_s + 5.5, ref_s + 0.35 * max(0.0, s_hi - ref_s))

    active: list[bool] = []
    if use_neon_drop:
        method = "neon_handle_gone"
        marker_used = True
        for k in range(n):
            active.append(neon_fracs[k] <= neon_drop_thr)
    elif use_neon_reveal:
        method = "neon_cradle_reveal"
        marker_used = True
        for k in range(n):
            active.append(neon_fracs[k] >= neon_reveal_thr)
    elif use_white_drop:
        method = "white_grip_gone"
        marker_used = False
        # Treat sudden bright white-shirt occlusion spikes as foreground activity, not "racked"
        occ_spike_thr = max(0.25, base_white * 2.5)
        for k in range(n):
            active.append(white_fracs[k] <= white_drop_thr or white_fracs[k] > occ_spike_thr)
    else:
        method = "struct_diff"
        marker_used = False
        for k in range(n):
            active.append(struct_diffs[k] >= struct_thr and s_hi >= ref_s + 5.0)

    # Convert active indices into merged time spans
    dt_step = float(times[1] - times[0]) if n >= 2 else (1.0 / max(0.5, float(fps_sample)))
    spans: list[list[float]] = []
    for k, on in enumerate(active):
        if not on:
            continue
        t_k = float(times[k])
        t_end_k = min(float(times[-1]) + dt_step, t_k + dt_step)
        if spans and (t_k - spans[-1][1]) <= merge_gap_sec:
            spans[-1][1] = t_end_k
        else:
            spans.append([t_k, t_end_k])

    out: list[dict[str, Any]] = []
    for s0, s1 in spans:
        if (s1 - s0) < min_dur_sec:
            continue
        out.append({
            "startSec": round(s0, 3),
            "endSec": round(s1, 3),
            "durationSec": round(s1 - s0, 3),
            "station": station,
            "markerUsed": marker_used,
            "method": method,
            "source": "db_rack",
        })
    return out


def _pick_primary_lifter(
    xyxy: np.ndarray,
    confs: np.ndarray,
    frame_w: int,
    frame_h: int,
    prev_cx: float | None,
    prev_bh: float | None,
) -> int:
    """Select the foreground lifter while suppressing mirror ghosts and edge bystanders."""
    n = len(xyxy)
    if n == 0:
        return -1
    max_h = max(float(xyxy[i][3] - xyxy[i][1]) / max(1, frame_h) for i in range(n))
    has_centered = any(
        0.22 <= (((float(xyxy[i][0]) + float(xyxy[i][2])) * 0.5) / max(1, frame_w)) <= 0.80
        and float(confs[i]) >= 0.25
        for i in range(n)
    )
    best_i = -1
    best_score = -1e9
    for i in range(n):
        x0, y0, x1, y1 = [float(v) for v in xyxy[i]]
        conf = float(confs[i])
        bw = max(1.0, x1 - x0) / max(1, frame_w)
        bh = max(1.0, y1 - y0) / max(1, frame_h)
        cx = ((x0 + x1) * 0.5) / max(1, frame_w)
        if max_h >= 0.30 and bh < max_h * 0.55 and bh < 0.28:
            continue
        score = bh * (0.65 + 0.35 * conf) + 0.15 * bw
        if max_h >= 0.30 and cx < 0.30 and bh < max_h * 0.78:
            score -= 0.45
        if (cx < 0.14 or cx > 0.88) and (has_centered or (prev_cx is not None and 0.25 <= prev_cx <= 0.78)):
            score -= 0.55
        if prev_cx is not None:
            dist = abs(cx - prev_cx)
            if dist <= 0.18:
                score += 0.28 * (1.0 - dist / 0.18)
            elif dist >= 0.28 and prev_bh is not None and bh < prev_bh * 0.68:
                score -= 0.40
        if score > best_score:
            best_score = score
            best_i = i
    if best_i < 0:
        best_i = int(np.argmax([(xyxy[i][3] - xyxy[i][1]) * confs[i] for i in range(n)]))
    return best_i


def detect_pose_rep_sets(
    video_path: str | Path,
    *,
    window_start_sec: float = 0.0,
    window_dur_sec: float | None = None,
    sample_fps: float = 5.0,
    min_reps: float = 2.5,
    imgsz: int = 320,
    expected_reps: float | None = None,
    is_unilateral: bool = False,
    is_bench: bool = False,
) -> list[dict[str, Any]]:
    """Split dumbbell/bodyweight blocks into individual sets using CUDA YOLO11n-Pose wrist cycles."""
    p = Path(video_path)
    if not p.is_file():
        return []
    model, dev = _get_pose_veto_model()
    if model is None:
        return []
    meta = _probe_video_meta(p)
    if meta is None:
        return []
    fps, fw, fh, dur_est = meta
    if fh < 64:
        return []

    cap = cv2.VideoCapture(str(p))
    if not cap.isOpened():
        return []
    frames: list[np.ndarray] = []
    times: list[float] = []
    try:
        stride = max(1, int(round(fps / max(2.0, float(sample_fps)))))
        if window_start_sec > 0.0:
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(round(window_start_sec * fps)))
        max_fr = int(round(window_dur_sec * fps)) if (window_dur_sec is not None and window_dur_sec > 0.0) else None
        idx = 0
        while True:
            if max_fr is not None and idx >= max_fr:
                break
            ok, fr = cap.read()
            if not ok or fr is None:
                break
            if idx % stride == 0:
                frames.append(fr)
                times.append(idx / fps)
            idx += 1
    finally:
        cap.release()

    n = len(frames)
    if n < max(12, int(round(sample_fps * 3.0))):
        return []

    eff_fps = float(n) / max(0.5, float(times[-1] + (1.0 / max(1.0, sample_fps))))
    ly_series = np.full(n, np.nan, dtype=np.float64)
    ry_series = np.full(n, np.nan, dtype=np.float64)
    le_series = np.full(n, np.nan, dtype=np.float64)
    re_series = np.full(n, np.nan, dtype=np.float64)
    my_series = np.full(n, np.nan, dtype=np.float64)
    scale_series = np.full(n, float(fh), dtype=np.float64)

    batch_size = _pb.resolve_pose_batch_size(model, default_batch=8)
    # GTX 1650 (Turing) FP16 produces NaN / 0 detections in Ultralytics YOLO11n-Pose; FP32 CUDA runs in ~2-3s/clip with 89-100% keypoint lock
    use_half = False
    prev_cx: float | None = None
    prev_bh: float | None = None
    for b0 in range(0, n, batch_size):
        chunk = frames[b0 : b0 + batch_size]
        preds = _pb.predict_pose_chunked(
            model,
            chunk,
            device=dev,
            imgsz=imgsz,
            half=use_half,
            verbose=False,
            batch_size=batch_size,
        )
        for j, res in enumerate(preds):
            fi = b0 + j
            if res.keypoints is None or len(res.keypoints.xy) == 0:
                continue
            kxy = res.keypoints.xy.cpu().numpy()
            kcf = res.keypoints.conf.cpu().numpy() if res.keypoints.conf is not None else np.ones(kxy.shape[:2])
            boxes = res.boxes.xyxy.cpu().numpy() if res.boxes is not None else None
            bconfs = (
                res.boxes.conf.cpu().numpy()
                if (res.boxes is not None and getattr(res.boxes, "conf", None) is not None)
                else np.ones(len(kxy), dtype=np.float64)
            )
            if boxes is not None and len(boxes) == len(kxy):
                best_i = _pick_primary_lifter(boxes, bconfs, max(1, fw), max(1, fh), prev_cx, prev_bh)
                if best_i >= 0:
                    bx0, by0, bx1, by1 = [float(v) for v in boxes[best_i]]
                    prev_cx = ((bx0 + bx1) * 0.5) / max(1, fw)
                    prev_bh = max(1.0, by1 - by0) / max(1, fh)
                else:
                    best_i = 0
            else:
                best_i = 0
            kp = kxy[best_i]
            cf = kcf[best_i]
            lw = float(kp[9][1]) if float(cf[9]) > 0.25 and float(kp[9][1]) > 0.0 else np.nan
            rw = float(kp[10][1]) if float(cf[10]) > 0.25 and float(kp[10][1]) > 0.0 else np.nan
            le = float(kp[7][1]) if float(cf[7]) > 0.25 and float(kp[7][1]) > 0.0 else np.nan
            re = float(kp[8][1]) if float(cf[8]) > 0.25 and float(kp[8][1]) > 0.0 else np.nan
            ly_series[fi] = lw
            ry_series[fi] = rw
            le_series[fi] = le
            re_series[fi] = re
            w_vals = [v for v in (lw, rw) if np.isfinite(v)]
            if not w_vals:
                w_vals = [v for v in (le, re) if np.isfinite(v)]
            if w_vals:
                my_series[fi] = float(np.mean(w_vals))
            if boxes is not None:
                scale_series[fi] = max(60.0, float(boxes[best_i][3] - boxes[best_i][1]))

    times_arr = np.asarray(times, dtype=np.float64)
    min_valid = max(10, int(round(0.45 * n)))
    flat_frames = max(6, int(round(2.5 * eff_fps)))
    try:
        import lift_detector as _ld  # type: ignore

        targets = _ld._target_rep_candidates(expected_reps, is_unilateral=is_unilateral)
        _one_euro = _ld.one_euro_smooth_1d
    except Exception:
        targets = []
        _one_euro = None

    def _extract_channel_cands(series: np.ndarray) -> list[tuple[float, float, float, float]]:
        valid_idx = np.where(np.isfinite(series))[0]
        if len(valid_idx) < min_valid:
            return []
        interp_y = np.interp(np.arange(n, dtype=np.float64), valid_idx.astype(np.float64), series[valid_idx])
        person_h = max(80.0, float(np.median(scale_series[valid_idx])))
        norm_y = (interp_y - np.median(interp_y)) * (220.0 / person_h)
        y_smooth = _one_euro(norm_y, times_arr, min_cutoff=0.9, beta=0.35, zero_phase=True) if _one_euro is not None else _boxcar_smooth(norm_y, win=3)
        y_detrend = y_smooth - _rolling_median(y_smooth, max(3, int(round(eff_fps * 3.5))))
        vel = np.abs(np.gradient(y_smooth, times_arr)) if n >= 3 else np.zeros(n, dtype=np.float64)
        vel_s = _boxcar_smooth(vel, win=max(3, int(round(0.6 * eff_fps)) | 1))
        is_flat = vel_s <= 6.0

        def _split_gaps(run: list[tuple[int, float, str]]) -> list[list[tuple[int, float, str]]]:
            if len(run) < 2:
                return [run]
            out_r: list[list[tuple[int, float, str]]] = [[run[0]]]
            for ex in run[1:]:
                k0, k1 = int(out_r[-1][-1][0]), int(ex[0])
                streak = 0
                split = False
                for k in range(k0, k1 + 1):
                    if is_flat[k]:
                        streak += 1
                        if streak >= flat_frames:
                            split = True
                            break
                    else:
                        streak = 0
                if split:
                    out_r.append([ex])
                else:
                    out_r[-1].append(ex)
            return out_r

        ch_cands: list[tuple[float, float, float, float]] = []
        for prom in (16.0, 11.0):
            for base_run in _zigzag_all_runs_1d(y_detrend, times_arr, min_prom=prom, min_half_sec=0.28, max_half_sec=4.2):
                for sub in _split_gaps(base_run):
                    if len(sub) < 6:
                        continue
                    reps = (len(sub) - 1) * 0.5
                    if reps < min_reps:
                        continue
                    amps = [abs(sub[k][1] - sub[k - 1][1]) for k in range(1, len(sub))]
                    med_amp = float(np.median(amps)) if amps else 0.0
                    if med_amp < 12.0:
                        continue
                    s_sec = max(0.0, float(times_arr[sub[0][0]]) - 1.2)
                    e_sec = min(float(times_arr[-1]) + 0.5, float(times_arr[sub[-1][0]]) + 1.2)
                    if (e_sec - s_sec) < 4.5:
                        continue
                    ch_cands.append((s_sec, e_sec, reps, med_amp))
        return ch_cands

    l_chan = ly_series if np.isfinite(ly_series).sum() >= min_valid else le_series
    r_chan = ry_series if np.isfinite(ry_series).sum() >= min_valid else re_series
    cands: list[tuple[float, float, float, float]] = []
    for chan in (my_series, l_chan, r_chan):
        cands.extend(_extract_channel_cands(chan))

    def _cand_rank(reps_val: float, amp_val: float) -> tuple[float, float]:
        if targets:
            dist = min(abs(reps_val - t) for t in targets)
            return (-round(dist, 3), round(amp_val, 3))
        return (round(reps_val, 3), round(amp_val, 3))

    merged: list[dict[str, Any]] = []
    for s_sec, e_sec, reps, med_amp in sorted(cands, key=lambda c: c[0]):
        if merged and s_sec <= float(merged[-1]["endSec"]) + 2.5:
            prev = merged[-1]
            u_s = min(s_sec, float(prev["startSec"]))
            u_e = max(e_sec, float(prev["endSec"]))
            better = _cand_rank(reps, med_amp) > _cand_rank(float(prev["repCount"]), float(prev["strokePx"]))
            merged[-1] = {
                "startSec": round(u_s, 3),
                "endSec": round(u_e, 3),
                "durationSec": round(u_e - u_s, 3),
                "repCount": round(reps if better else float(prev["repCount"]), 1),
                "strokePx": round(med_amp if better else float(prev["strokePx"]), 2),
                "source": "db_pose",
            }
        else:
            merged.append({
                "startSec": round(s_sec, 3),
                "endSec": round(e_sec, 3),
                "durationSec": round(e_sec - s_sec, 3),
                "repCount": round(reps, 1),
                "strokePx": round(med_amp, 2),
                "source": "db_pose",
            })
    return merged


def detect_station_sets_for_video(
    video_path: str | Path,
    station: str,
    *,
    roi_norm: tuple[float, float, float, float] | None = None,
    window_start_sec: float = 0.0,
    window_dur_sec: float | None = None,
    min_reps: float = 2.5,
    use_nvdec: bool = True,
    pre_pad_sec: float = 0.25,
    post_pad_sec: float = 0.25,
    expected_reps: float | None = None,
    is_unilateral: bool = False,
    is_bench: bool = False,
) -> list[dict[str, Any]]:
    """Unified Smart Set Detector dispatching to bar/stack flow or YOLO-Pose primary + DB-stand marker/fallback."""
    p = Path(video_path)
    if not p.is_file():
        return []
    st = (station or "").strip().lower()
    if st in ("db_rack", "db_floor"):
        pose_sets = detect_pose_rep_sets(
            p,
            window_start_sec=window_start_sec,
            window_dur_sec=window_dur_sec,
            min_reps=min_reps,
            expected_reps=expected_reps,
            is_unilateral=is_unilateral,
        )
        results: list[dict[str, Any]] = []
        if pose_sets:
            for ps in pose_sets:
                results.append({
                    "startSec": float(ps["startSec"]),
                    "endSec": float(ps["endSec"]),
                    "durationSec": float(ps["durationSec"]),
                    "repCount": ps["repCount"],
                    "blindRepCount": ps["repCount"],
                    "repConfidence": 0.65,
                    "blindConfidence": 0.65,
                    "detectorMethod": "pose_db:wrist",
                    "source": "db_pose",
                    "station": st,
                    "markerUsed": False,
                })
            return results
        rois_map = get_effective_station_rois()
        unracks = detect_db_rack_unracks(
            p,
            roi_norm=roi_norm or rois_map.get(st),
            station=st,
            window_start_sec=window_start_sec,
            window_dur_sec=window_dur_sec,
            use_nvdec=use_nvdec,
        )
        for u in unracks:
            if float(u["durationSec"]) >= 10.0:
                results.append({
                    "startSec": float(u["startSec"]),
                    "endSec": float(u["endSec"]),
                    "durationSec": float(u["durationSec"]),
                    "repCount": None,
                    "source": "db_pose" if u.get("markerUsed") else "db_rack",
                    "station": st,
                    "markerUsed": bool(u.get("markerUsed")),
                })
        return results

    if st not in get_effective_station_rois() and roi_norm is None:
        return []

    bar_res = detect_bar_lifts_multi(
        p,
        station=st,
        roi_norm=roi_norm,
        pre_pad_sec=pre_pad_sec,
        post_pad_sec=post_pad_sec,
        min_reps=min_reps,
        use_nvdec=use_nvdec,
        window_start_sec=window_start_sec,
        window_dur_sec=window_dur_sec,
        expected_reps=expected_reps,
        is_unilateral=is_unilateral,
        is_bench=is_bench,
    )
    out: list[dict[str, Any]] = []
    for item in bar_res.get("lifts", []):
        out.append({
            "startSec": float(item["startSec"]),
            "endSec": float(item["endSec"]),
            "durationSec": float(item["durationSec"]),
            "repCount": float(item["repCount"]),
            "blindRepCount": item.get("blindRepCount"),
            "repConfidence": item.get("repConfidence"),
            "blindConfidence": item.get("blindConfidence"),
            "detectorMethod": item.get("detectorMethod"),
            "unilateralSplit": item.get("unilateralSplit"),
            "strokePx": item.get("strokePx"),
            "source": "equipment",
            "station": st,
            "markerUsed": bool(item.get("markerUsed")),
        })
    return out
