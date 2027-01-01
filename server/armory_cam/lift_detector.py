"""Pose-driven lifting set-block detector & unrack-to-rack boundary trimmer (V2).

Combines YOLO11n-Pose periodic rep-cycle detection, working-posture exit gating,
and lightweight pre-unrack <-> rack visual rest-frame symmetry to isolate crisp
`[unrack -> reps -> rack] +/- 1.0s` blocks from trimmed clips or full session tapes
without triggering on plate loading or post-set walking.
"""

from __future__ import annotations

import math
import os
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Sequence

import cv2
import numpy as np

try:
    from . import pose_backends as _pb
except ImportError:
    import pose_backends as _pb  # type: ignore[no-redef]

POSE_MODEL_DIR = Path(r"S:\ArmoryCam\models\pose")
DEFAULT_POSE_MODEL_PATH = POSE_MODEL_DIR / "yolo11n-pose.pt"
_RUNTIME_POSE_MODEL_OVERRIDE: Path | str | None = None

# COCO keypoint indices
KP_NOSE = 0
KP_L_SHOULDER = 5
KP_R_SHOULDER = 6
KP_L_ELBOW = 7
KP_R_ELBOW = 8
KP_L_WRIST = 9
KP_R_WRIST = 10
KP_L_HIP = 11
KP_R_HIP = 12
KP_L_KNEE = 13
KP_R_KNEE = 14
KP_L_ANKLE = 15
KP_R_ANKLE = 16


@dataclass
class PoseFrame:
    t: float
    present: bool
    cx: float = 0.0
    cy: float = 0.0
    bw: float = 0.0
    bh: float = 0.0
    torso_ang: float = 0.0
    sh_y: float = 0.0
    hip_y: float = 0.0
    wrist_y: float = 0.0
    wrist_to_sh_y: float = 1.0
    elbow_ang: float = 150.0
    knee_ang: float = 170.0
    ankle_x: float = 0.0
    ankle_y: float = 0.0
    torso_len: float = 0.2
    hip_ankle_dy: float = 0.25
    wrist_to_sh_x: float = 0.0
    wrist_spread: float = 0.0
    wrist_conf: float = 0.0
    torso_cx: float = 0.0
    wrist_x: float = 0.0
    hip_x: float = 0.0
    frame_w: int = 0
    frame_h: int = 0


_MODEL_LOCK = threading.Lock()
_MODEL_CACHE: dict[str, Any] = {}
_THREAD_POSE_STATE = threading.local()


def set_thread_pose_model(model: Any | None) -> Any | None:
    """Bind a thread-local pose backend override (isolates RackEngine from live DVR threads)."""
    prev = getattr(_THREAD_POSE_STATE, "model", None)
    _THREAD_POSE_STATE.model = model
    return prev


def get_thread_pose_model() -> Any | None:
    """Return active thread-local pose model override, or None if unset."""
    return getattr(_THREAD_POSE_STATE, "model", None)


def resolve_pose_model_path(model_path: str | Path | None = None) -> Path:
    """Resolve explicit path, runtime override, `ARMORY_POSE_MODEL` env var, or default."""
    raw = (
        model_path
        if model_path is not None
        else (_RUNTIME_POSE_MODEL_OVERRIDE or os.environ.get("ARMORY_POSE_BACKEND") or os.environ.get("ARMORY_POSE_MODEL"))
    )
    if raw:
        raw_s = str(raw).strip()
        if _pb.is_onnx_backend_spec(raw_s):
            return Path(_pb.normalize_backend_name(raw_s))
        cand = Path(raw_s)
        if not cand.is_absolute() and cand.parent == Path("."):
            return POSE_MODEL_DIR / cand.name
        return cand
    return DEFAULT_POSE_MODEL_PATH


def set_default_pose_model(model_path: str | Path | None) -> Path:
    """Set (or clear when None) a process-wide pose model/backend override."""
    global _RUNTIME_POSE_MODEL_OVERRIDE
    with _MODEL_LOCK:
        if model_path is None:
            _RUNTIME_POSE_MODEL_OVERRIDE = None
        else:
            raw_s = str(model_path).strip()
            _RUNTIME_POSE_MODEL_OVERRIDE = (
                _pb.normalize_backend_name(raw_s) if _pb.is_onnx_backend_spec(raw_s) else resolve_pose_model_path(raw_s)
            )
        return resolve_pose_model_path(None)


def clear_pose_model_cache() -> None:
    """Release cached Ultralytics/ONNX pose models and reclaim CUDA VRAM."""
    with _MODEL_LOCK:
        _MODEL_CACHE.clear()
    _pb.clear_pose_backend_cache()
    try:
        import gc
        import torch  # type: ignore

        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass


def _resolve_pose_device() -> str:
    """Select `cuda:0` when PyTorch CUDA has >=550 MB free VRAM, else `cpu`."""
    try:
        import torch  # type: ignore

        if not torch.cuda.is_available():
            return "cpu"
        try:
            free_b, _ = torch.cuda.mem_get_info(0)
            if free_b < 550 * 1024 * 1024:
                return "cpu"
        except Exception:
            pass
        return "cuda:0"
    except Exception:
        return "cpu"


def get_pose_model(model_path: str | Path | None = None) -> Any:
    """Lazy-load and cache the active pose backend (`yolo11n-pose.pt` default or ONNX stack)."""
    if model_path is None:
        tl_model = get_thread_pose_model()
        if tl_model is not None:
            return tl_model
    raw_spec = (
        model_path
        if model_path is not None
        else (_RUNTIME_POSE_MODEL_OVERRIDE or os.environ.get("ARMORY_POSE_BACKEND") or os.environ.get("ARMORY_POSE_MODEL"))
    )
    if raw_spec is not None and _pb.is_onnx_backend_spec(raw_spec):
        return _pb.get_pose_backend(raw_spec)

    # Ultralytics patches cv2.imread globally on import, causing IMREAD_GRAYSCALE to return (H, W, 1).
    _orig_imread = cv2.imread
    try:
        from ultralytics import YOLO  # type: ignore
    finally:
        cv2.imread = _orig_imread

    target = resolve_pose_model_path(model_path)
    key = str(target.resolve()) if target.exists() else str(target)
    with _MODEL_LOCK:
        cached = _MODEL_CACHE.get(key)
        if cached is not None:
            return cached
        if not target.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            model_name = target.name if target.name.endswith(".pt") else "yolo11n-pose.pt"
            tmp = YOLO(model_name)
            ckpt = Path(getattr(tmp, "ckpt_path", model_name))
            if ckpt.is_file() and ckpt.resolve() != target.resolve():
                import shutil

                shutil.copy2(ckpt, target)
            _MODEL_CACHE[key] = tmp
            return tmp
        m = YOLO(str(target))
        _MODEL_CACHE[key] = m
        return m


def _kp_pt(kp: np.ndarray, idx: int, min_conf: float = 0.20) -> tuple[float, float] | None:
    if kp[idx][2] >= min_conf:
        return (float(kp[idx][0]), float(kp[idx][1]))
    return None


def _mid_pt(kp: np.ndarray, i1: int, i2: int, min_conf: float = 0.20) -> tuple[float, float] | None:
    p1 = _kp_pt(kp, i1, min_conf)
    p2 = _kp_pt(kp, i2, min_conf)
    if p1 is not None and p2 is not None:
        return ((p1[0] + p2[0]) * 0.5, (p1[1] + p2[1]) * 0.5)
    return p1 or p2


def _joint_angle_deg(
    a: tuple[float, float] | None,
    b: tuple[float, float] | None,
    c: tuple[float, float] | None,
) -> float | None:
    if a is None or b is None or c is None:
        return None
    v1 = (a[0] - b[0], a[1] - b[1])
    v2 = (c[0] - b[0], c[1] - b[1])
    n1 = math.hypot(v1[0], v1[1])
    n2 = math.hypot(v2[0], v2[1])
    if n1 < 1e-3 or n2 < 1e-3:
        return None
    cos_a = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (n1 * n2)))
    return math.degrees(math.acos(cos_a))


def _prep_gray_frames(frames_t: Sequence[tuple[float, np.ndarray]]) -> list[np.ndarray]:
    """Downscale BGR frames to blurred `(180, 160)` uint8 grayscale for fast rest-frame diff."""
    out: list[np.ndarray] = []
    for _, fr in frames_t:
        g = cv2.cvtColor(cv2.resize(fr, (160, 180), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
        out.append(cv2.GaussianBlur(g, (5, 5), 0))
    return out


def _pick_primary_person(
    xyxy: np.ndarray,
    confs: np.ndarray,
    frame_w: int,
    frame_h: int,
    prev_cx: float | None,
    prev_bh: float | None,
    *,
    prefer_seated: bool = False,
    cal_profile: dict[str, Any] | None = None,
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
    has_seated = bool(
        prefer_seated
        and any(
            0.18 <= (((float(xyxy[i][0]) + float(xyxy[i][2])) * 0.5) / max(1, frame_w)) <= 0.85
            and (float(xyxy[i][3] - xyxy[i][1]) / max(1, frame_h)) <= 0.78
            and float(confs[i]) >= 0.20
            for i in range(n)
        )
    )
    has_prev_match = False
    if prev_cx is not None and prev_bh is not None:
        has_prev_match = any(
            abs((((float(xyxy[j][0]) + float(xyxy[j][2])) * 0.5) / max(1, frame_w)) - prev_cx) <= 0.16
            and abs(((float(xyxy[j][3]) - float(xyxy[j][1])) / max(1, frame_h)) - prev_bh) <= 0.18
            and float(confs[j]) >= 0.20
            for j in range(n)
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
        if has_seated and bh >= 0.84:
            score -= 0.90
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
            if has_prev_match and prev_bh is not None and bh > prev_bh * 1.22 and bh >= 0.84 and dist >= 0.08:
                score -= 0.65
        if cal_profile and cal_profile.get("active") and cal_profile.get("stationCx") is not None:
            cal_cx = float(cal_profile["stationCx"])
            cal_tol = max(0.10, float(cal_profile.get("stationCxTol") or 0.14))
            if abs(cx - cal_cx) <= cal_tol:
                score += 0.18
        if score > best_score:
            best_score = score
            best_i = i
    if best_i < 0:
        best_i = int(np.argmax([(xyxy[i][3] - xyxy[i][1]) * confs[i] for i in range(n)]))
    return best_i


def _one_euro_alpha(cutoff_hz: float, dt: float) -> float:
    """Compute discrete 1-Euro low-pass smoothing factor alpha in (0, 1]."""
    tau = 1.0 / (2.0 * math.pi * max(1e-3, float(cutoff_hz)))
    return 1.0 / (1.0 + tau / max(1e-4, float(dt)))


def _one_euro_forward(
    vals: np.ndarray,
    times: np.ndarray,
    min_cutoff: float,
    beta: float,
    d_cutoff: float,
) -> np.ndarray:
    n = len(vals)
    if n < 2:
        return vals.astype(np.float64, copy=True)
    out = np.empty(n, dtype=np.float64)
    x_prev = float(vals[0])
    dx_prev = 0.0
    out[0] = x_prev
    for i in range(1, n):
        dt = max(1e-3, float(times[i] - times[i - 1]))
        x_cur = float(vals[i])
        dx = (x_cur - x_prev) / dt
        a_d = _one_euro_alpha(d_cutoff, dt)
        dx_hat = a_d * dx + (1.0 - a_d) * dx_prev
        cutoff = max(1e-3, float(min_cutoff) + float(beta) * abs(dx_hat))
        a = _one_euro_alpha(cutoff, dt)
        x_hat = a * x_cur + (1.0 - a) * x_prev
        out[i] = x_hat
        x_prev = x_hat
        dx_prev = dx_hat
    return out


def one_euro_smooth_1d(
    vals: np.ndarray,
    times: np.ndarray,
    *,
    min_cutoff: float = 0.85,
    beta: float = 2.5,
    d_cutoff: float = 1.0,
    zero_phase: bool = True,
) -> np.ndarray:
    """Speed-adaptive 1-Euro filter (zero-phase forward-backward by default)."""
    arr = np.asarray(vals, dtype=np.float64)
    t_arr = np.asarray(times, dtype=np.float64)
    if len(arr) < 3 or len(arr) != len(t_arr):
        return arr.copy()
    fwd = _one_euro_forward(arr, t_arr, min_cutoff, beta, d_cutoff)
    if not zero_phase or len(arr) < 4:
        return fwd
    t_rev = float(t_arr[-1]) - t_arr[::-1]
    bwd = _one_euro_forward(arr[::-1], t_rev, min_cutoff, beta, d_cutoff)[::-1]
    return 0.5 * (fwd + bwd)


_SMOOTH_POSE_ATTRS: tuple[str, ...] = (
    "cx",
    "cy",
    "bw",
    "bh",
    "torso_ang",
    "sh_y",
    "hip_y",
    "wrist_y",
    "wrist_to_sh_y",
    "elbow_ang",
    "knee_ang",
    "ankle_x",
    "ankle_y",
    "torso_len",
    "hip_ankle_dy",
    "wrist_to_sh_x",
    "wrist_spread",
    "wrist_conf",
    "torso_cx",
    "wrist_x",
    "hip_x",
)


def smooth_pose_frames_one_euro(
    frames: list[PoseFrame],
    *,
    min_cutoff: float = 0.85,
    beta: float = 2.5,
    d_cutoff: float = 1.0,
) -> list[PoseFrame]:
    """Apply zero-phase 1-Euro smoothing strictly within contiguous `present=True` spans."""
    n = len(frames)
    if n < 4:
        return frames
    out = list(frames)
    i = 0
    while i < n:
        if not out[i].present:
            i += 1
            continue
        j = i
        while j + 1 < n and out[j + 1].present:
            j += 1
        span_len = j - i + 1
        if span_len >= 4:
            ts = np.array([out[k].t for k in range(i, j + 1)], dtype=np.float64)
            smoothed_cols = {
                attr: one_euro_smooth_1d(
                    np.array([getattr(out[k], attr) for k in range(i, j + 1)], dtype=np.float64),
                    ts,
                    min_cutoff=min_cutoff,
                    beta=beta,
                    d_cutoff=d_cutoff,
                    zero_phase=True,
                )
                for attr in _SMOOTH_POSE_ATTRS
            }
            for off, k in enumerate(range(i, j + 1)):
                pf = out[k]
                out[k] = PoseFrame(
                    t=pf.t,
                    present=True,
                    frame_w=pf.frame_w,
                    frame_h=pf.frame_h,
                    **{attr: float(smoothed_cols[attr][off]) for attr in _SMOOTH_POSE_ATTRS},
                )
        i = j + 1
    return out


def extract_pose_frames(
    frames_t: Sequence[tuple[float, np.ndarray]],
    *,
    imgsz: int = 480,
    batch_size: int = 16,
    model_path: str | Path | None = None,
    prefer_seated: bool = False,
    use_one_euro: bool = True,
    cal_profile: dict[str, Any] | None = None,
) -> list[PoseFrame]:
    """Run batched YOLO11n-Pose on `(t_sec, bgr_frame)` pairs and compute normalized kinematics."""
    if not frames_t:
        return []
    model = get_pose_model(model_path)
    dev = _resolve_pose_device()
    imgs = [f for _, f in frames_t]
    # GTX 1650 (Turing) FP16 produces NaN/0 detections; always force FP32 + VRAM-safe batch cap (8 std / 4 heavy).
    eff_bs = _pb.resolve_pose_batch_size(model, default_batch=max(1, min(int(batch_size), 8)))
    all_res = _pb.predict_pose_chunked(
        model,
        imgs,
        device=dev,
        imgsz=imgsz,
        conf=0.14,
        half=False,
        verbose=False,
        batch_size=eff_bs,
    )

    out: list[PoseFrame] = []
    prev_cx: float | None = None
    prev_bh: float | None = None
    miss_streak = 0

    for (t_s, frm), res in zip(frames_t, all_res):
        fh, fw = frm.shape[:2]
        boxes = res.boxes
        kps_obj = res.keypoints
        if boxes is None or len(boxes) == 0 or kps_obj is None:
            miss_streak += 1
            if miss_streak > 4:
                prev_cx = None
                prev_bh = None
            out.append(PoseFrame(t=float(t_s), present=False, frame_w=int(fw), frame_h=int(fh)))
            continue

        xyxy = boxes.xyxy.cpu().numpy()
        confs = boxes.conf.cpu().numpy()
        kp_data = kps_obj.data.cpu().numpy()
        idx = _pick_primary_person(
            xyxy,
            confs,
            fw,
            fh,
            prev_cx,
            prev_bh,
            prefer_seated=prefer_seated,
            cal_profile=cal_profile,
        )
        if idx < 0:
            miss_streak += 1
            out.append(PoseFrame(t=float(t_s), present=False, frame_w=int(fw), frame_h=int(fh)))
            continue

        x0, y0, x1, y1 = [float(v) for v in xyxy[idx]]
        kp = kp_data[idx]
        cx = ((x0 + x1) * 0.5) / max(1, fw)
        cy = ((y0 + y1) * 0.5) / max(1, fh)
        bw = max(1.0, x1 - x0) / max(1, fw)
        bh = max(1.0, y1 - y0) / max(1, fh)

        sh = _mid_pt(kp, KP_L_SHOULDER, KP_R_SHOULDER)
        hp = _mid_pt(kp, KP_L_HIP, KP_R_HIP)
        wr = _mid_pt(kp, KP_L_WRIST, KP_R_WRIST)
        ak = _mid_pt(kp, KP_L_ANKLE, KP_R_ANKLE)

        torso_ang = 0.0
        torso_len = max(0.12, bh * 0.35)
        if sh is not None and hp is not None:
            dx = (sh[0] - hp[0]) / max(1, fw)
            dy = (hp[1] - sh[1]) / max(1, fh)
            torso_ang = math.degrees(math.atan2(abs(dx), max(1e-3, abs(dy))))
            torso_len = max(0.08, math.hypot(dx, dy))

        sh_y = (sh[1] / max(1, fh)) if sh is not None else (y0 / max(1, fh) + 0.18 * bh)
        hip_y = (hp[1] / max(1, fh)) if hp is not None else cy

        if prefer_seated and bh >= 0.84 and hip_y >= 0.60 and torso_ang < 16.0:
            miss_streak += 1
            out.append(PoseFrame(t=float(t_s), present=False, frame_w=int(fw), frame_h=int(fh)))
            continue

        miss_streak = 0
        prev_cx = cx
        prev_bh = bh
        wrist_y = (wr[1] / max(1, fh)) if wr is not None else sh_y
        wrist_to_sh_y = (wrist_y - sh_y) / max(0.08, torso_len)
        lw_pt = _kp_pt(kp, KP_L_WRIST)
        rw_pt = _kp_pt(kp, KP_R_WRIST)
        vis_w_confs = [float(kp[idx][2]) for idx in (KP_L_WRIST, KP_R_WRIST) if kp[idx][2] >= 0.20]
        wrist_conf = float(sum(vis_w_confs) / len(vis_w_confs)) if vis_w_confs else 0.0
        if wr is not None and sh is not None:
            wrist_to_sh_x = ((wr[0] - sh[0]) / max(1, fw)) / max(0.08, torso_len)
        else:
            wrist_to_sh_x = 0.0
        if lw_pt is not None and rw_pt is not None:
            wrist_spread = abs(lw_pt[0] - rw_pt[0]) / max(1, fw)
        else:
            wrist_spread = 0.0
        if sh is not None and hp is not None:
            torso_cx = ((sh[0] + hp[0]) * 0.5) / max(1, fw)
        elif sh is not None:
            torso_cx = sh[0] / max(1, fw)
        elif hp is not None:
            torso_cx = hp[0] / max(1, fw)
        else:
            torso_cx = cx
        wrist_x = (wr[0] / max(1, fw)) if wr is not None else torso_cx
        hip_x = (hp[0] / max(1, fw)) if hp is not None else torso_cx
        ankle_x = (ak[0] / max(1, fw)) if ak is not None else cx
        ankle_y = (ak[1] / max(1, fh)) if ak is not None else (y1 / max(1, fh))
        hip_ankle_dy = max(0.0, ankle_y - hip_y)

        e_angs = [
            ang
            for ang in (
                _joint_angle_deg(
                    _kp_pt(kp, KP_L_SHOULDER), _kp_pt(kp, KP_L_ELBOW), _kp_pt(kp, KP_L_WRIST)
                ),
                _joint_angle_deg(
                    _kp_pt(kp, KP_R_SHOULDER), _kp_pt(kp, KP_R_ELBOW), _kp_pt(kp, KP_R_WRIST)
                ),
            )
            if ang is not None
        ]
        k_angs = [
            ang
            for ang in (
                _joint_angle_deg(
                    _kp_pt(kp, KP_L_HIP), _kp_pt(kp, KP_L_KNEE), _kp_pt(kp, KP_L_ANKLE)
                ),
                _joint_angle_deg(
                    _kp_pt(kp, KP_R_HIP), _kp_pt(kp, KP_R_KNEE), _kp_pt(kp, KP_R_ANKLE)
                ),
            )
            if ang is not None
        ]
        elbow_ang = float(sum(e_angs) / len(e_angs)) if e_angs else 150.0
        knee_ang = float(sum(k_angs) / len(k_angs)) if k_angs else 170.0

        out.append(
            PoseFrame(
                t=float(t_s),
                present=True,
                cx=cx,
                cy=cy,
                bw=bw,
                bh=bh,
                torso_ang=torso_ang,
                sh_y=sh_y,
                hip_y=hip_y,
                wrist_y=wrist_y,
                wrist_to_sh_y=wrist_to_sh_y,
                elbow_ang=elbow_ang,
                knee_ang=knee_ang,
                ankle_x=ankle_x,
                ankle_y=ankle_y,
                torso_len=torso_len,
                hip_ankle_dy=hip_ankle_dy,
                wrist_to_sh_x=wrist_to_sh_x,
                wrist_spread=wrist_spread,
                wrist_conf=wrist_conf,
                torso_cx=torso_cx,
                wrist_x=wrist_x,
                hip_x=hip_x,
                frame_w=int(fw),
                frame_h=int(fh),
            )
        )

    # Neighborhood outlier filter: scrub transient mirror-ghost / edge-bystander spikes
    n = len(out)
    scrub_idx: list[int] = []
    for i in range(n):
        if not out[i].present:
            continue
        nbrs = [
            out[j].cx
            for j in range(max(0, i - 6), min(n, i + 7))
            if j != i and out[j].present and abs(out[j].t - out[i].t) <= 2.0
        ]
        if len(nbrs) >= 3:
            med_cx = float(np.median(nbrs))
            if abs(out[i].cx - med_cx) > 0.18:
                scrub_idx.append(i)
    for idx in scrub_idx:
        out[idx] = PoseFrame(t=out[idx].t, present=False)

    # Bridge brief <= 1.8s detection dropouts
    i = 0
    while i < n:
        if out[i].present:
            i += 1
            continue
        j = i
        while j < n and not out[j].present:
            j += 1
        if i > 0 and j < n and (out[j].t - out[i - 1].t) <= 1.8 and abs(out[j].cx - out[i - 1].cx) < 0.22:
            a, b = out[i - 1], out[j]
            span = max(1e-3, b.t - a.t)
            for k in range(i, j):
                alpha = (out[k].t - a.t) / span
                out[k] = PoseFrame(
                    t=out[k].t,
                    present=True,
                    cx=a.cx + alpha * (b.cx - a.cx),
                    cy=a.cy + alpha * (b.cy - a.cy),
                    bw=a.bw + alpha * (b.bw - a.bw),
                    bh=a.bh + alpha * (b.bh - a.bh),
                    torso_ang=a.torso_ang + alpha * (b.torso_ang - a.torso_ang),
                    sh_y=a.sh_y + alpha * (b.sh_y - a.sh_y),
                    hip_y=a.hip_y + alpha * (b.hip_y - a.hip_y),
                    wrist_y=a.wrist_y + alpha * (b.wrist_y - a.wrist_y),
                    wrist_to_sh_y=a.wrist_to_sh_y + alpha * (b.wrist_to_sh_y - a.wrist_to_sh_y),
                    elbow_ang=a.elbow_ang + alpha * (b.elbow_ang - a.elbow_ang),
                    knee_ang=a.knee_ang + alpha * (b.knee_ang - a.knee_ang),
                    ankle_x=a.ankle_x + alpha * (b.ankle_x - a.ankle_x),
                    ankle_y=a.ankle_y + alpha * (b.ankle_y - a.ankle_y),
                    torso_len=a.torso_len + alpha * (b.torso_len - a.torso_len),
                    hip_ankle_dy=a.hip_ankle_dy + alpha * (b.hip_ankle_dy - a.hip_ankle_dy),
                    wrist_to_sh_x=a.wrist_to_sh_x + alpha * (b.wrist_to_sh_x - a.wrist_to_sh_x),
                    wrist_spread=a.wrist_spread + alpha * (b.wrist_spread - a.wrist_spread),
                    wrist_conf=a.wrist_conf + alpha * (b.wrist_conf - a.wrist_conf),
                    torso_cx=a.torso_cx + alpha * (b.torso_cx - a.torso_cx),
                )
        i = j
    if use_one_euro:
        out = smooth_pose_frames_one_euro(out)
    return out


def _window_range(vals: Sequence[float]) -> float:
    if len(vals) < 2:
        return 0.0
    return float(max(vals) - min(vals))


def _compute_kinematic_signals(frames: Sequence[PoseFrame]) -> list[dict[str, float]]:
    """Compute per-frame locomotion, rep excursion, supine bench, and iso-hold signals."""
    n = len(frames)
    sigs: list[dict[str, float]] = []
    for i, pf in enumerate(frames):
        if not pf.present:
            sigs.append({
                "t": pf.t, "present": 0.0, "locomotion": 0.0, "depth_vel": 0.0,
                "work_exc": 0.0, "lying": 0.0, "iso": 0.0, "score": 0.0,
                "cx": 0.0, "bh": 0.0, "ang": 0.0, "wrist_to_sh_y": 1.0,
            })
            continue

        win = [frames[j] for j in range(max(0, i - 8), min(n, i + 9)) if frames[j].present and abs(frames[j].t - pf.t) <= 1.65]
        swin = [frames[j] for j in range(max(0, i - 5), min(n, i + 6)) if frames[j].present and abs(frames[j].t - pf.t) <= 0.90]

        cx_span = _window_range([p.torso_cx if p.torso_cx > 0.0 else p.cx for p in swin])
        ak_span = _window_range([p.ankle_x for p in swin])
        dt_s = max(0.4, (swin[-1].t - swin[0].t)) if len(swin) >= 2 else 1.0
        # On wide close-up shots with strong torso_cx stability, avoid arm-swing bbox noise
        raw_cx_span = _window_range([p.cx for p in swin])
        locomotion = max(min(cx_span, raw_cx_span), ak_span * 0.85) / dt_s

        lwin = [frames[j] for j in range(max(0, i - 8), min(n, i + 9)) if frames[j].present and abs(frames[j].t - pf.t) <= 1.5]
        # Horizontal translation across frame measures true walking; avoid using `bh` delta since squats & hinges compress `bh` vertically.
        horiz_drift = (
            min(
                abs(lwin[-1].cx - lwin[0].cx),
                abs((lwin[-1].torso_cx if lwin[-1].torso_cx > 0.0 else lwin[-1].cx) - (lwin[0].torso_cx if lwin[0].torso_cx > 0.0 else lwin[0].cx)),
            )
            / max(0.5, lwin[-1].t - lwin[0].t)
        ) if len(lwin) >= 2 else 0.0
        depth_drift = (abs(lwin[-1].bh - lwin[0].bh) / max(0.5, lwin[-1].t - lwin[0].t)) if len(lwin) >= 2 else 0.0
        walk_vel = max(locomotion, horiz_drift * 1.1)

        exc_ang_n = _window_range([p.torso_ang for p in win]) / 26.0
        exc_sh_n = _window_range([p.sh_y for p in win]) / 0.065
        exc_hip_n = _window_range([p.hip_y for p in win]) / 0.060
        exc_wr_n = _window_range([p.wrist_y for p in win]) / 0.080
        exc_elb_n = _window_range([p.elbow_ang for p in win]) / 44.0
        exc_knee_n = _window_range([p.knee_ang for p in win]) / 40.0
        exc_bw_n = _window_range([p.bw for p in win]) / 0.16
        wrx_vals = [p.wrist_to_sh_x for p in win if p.wrist_conf >= 0.25]
        exc_wrx_n = (_window_range(wrx_vals) / 0.34) if len(wrx_vals) >= 3 else 0.0
        wsp_vals = [p.wrist_spread for p in win if p.wrist_conf >= 0.25 and p.wrist_spread > 0.01]
        exc_wsp_n = (_window_range(wsp_vals) / 0.14) if len(wsp_vals) >= 3 else 0.0

        walk_penalty = 1.0 if walk_vel < 0.075 else max(0.10, 1.0 - (walk_vel - 0.075) * 7.5)
        work_exc = walk_penalty * max(
            exc_ang_n,
            exc_sh_n,
            exc_hip_n,
            0.92 * exc_wr_n,
            0.90 * exc_elb_n,
            0.82 * exc_knee_n,
            0.85 * exc_bw_n,
            0.90 * exc_wrx_n,
            0.92 * exc_wsp_n,
        )

        sh_hip_dy = abs(pf.sh_y - pf.hip_y)
        lying = 1.0 if (pf.bh <= 0.42 and sh_hip_dy <= 0.085 and pf.hip_ankle_dy <= 0.26) else 0.0

        hwin = [frames[j] for j in range(max(0, i - 10), min(n, i + 11)) if frames[j].present and abs(frames[j].t - pf.t) <= 2.5]
        steady_pos = (
            len(hwin) >= 4
            and _window_range([p.cx for p in hwin]) < 0.050
            and _window_range([p.wrist_y for p in hwin]) < 0.065
            and _window_range([p.bh for p in hwin]) < 0.055
            and pf.bh <= 0.74
            and -0.25 <= pf.wrist_to_sh_y <= 0.74
        )
        iso = 1.0 if steady_pos else 0.0

        score = max(work_exc, 1.40 * lying)
        sigs.append({
            "t": pf.t,
            "present": 1.0,
            "locomotion": walk_vel,
            "depth_vel": depth_drift,
            "work_exc": work_exc,
            "lying": lying,
            "iso": iso,
            "score": score,
            "cx": pf.cx,
            "bh": pf.bh,
            "ang": pf.torso_ang,
            "wrist_to_sh_y": pf.wrist_to_sh_y,
        })
    return sigs


def _extract_spans(flags: Sequence[bool], frames: Sequence[PoseFrame], min_dur: float) -> list[tuple[int, int]]:
    n = len(flags)
    spans: list[tuple[int, int]] = []
    i = 0
    while i < n:
        if not flags[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and flags[j + 1]:
            j += 1
        if frames[j].t - frames[i].t >= min_dur:
            spans.append((i, j))
        i = j + 1
    return spans


_REP_CHANNELS: tuple[tuple[str, float], ...] = (
    ("sh_y", 0.048),
    ("hip_y", 0.042),
    ("torso_ang", 12.5),
    ("wrist_y", 0.056),
    ("elbow_ang", 30.0),
    ("knee_ang", 24.0),
    ("bw", 0.080),
    ("wrist_to_sh_x", 0.22),
    ("wrist_spread", 0.085),
)


def _binomial_smooth(vals: np.ndarray) -> np.ndarray:
    """Zero-lag 3-point binomial filter [0.25, 0.5, 0.25] preserving crisp extremum timing."""
    if len(vals) < 3:
        return vals.copy()
    out = vals.copy()
    out[1:-1] = 0.25 * vals[:-2] + 0.50 * vals[1:-1] + 0.25 * vals[2:]
    return out


def _zigzag_extrema(
    vals: np.ndarray,
    times: np.ndarray,
    min_prom: float,
    *,
    min_half_sec: float = 0.35,
    max_half_sec: float = 4.5,
) -> list[tuple[int, float, str]]:
    """Extract alternating local extrema (`max`/`min`) whose swing exceeds `min_prom`."""
    m = len(vals)
    if m < 4:
        return []

    extrema: list[tuple[int, float, str]] = []
    # 0 = seeking initial direction, +1 = looking for high, -1 = looking for low
    mode = 0
    hi_i = lo_i = 0
    hi_v = lo_v = float(vals[0])

    for i in range(1, m):
        v = float(vals[i])
        if mode == 0:
            if v > hi_v:
                hi_v, hi_i = v, i
            if v < lo_v:
                lo_v, lo_i = v, i
            if hi_v - float(vals[0]) >= min_prom * 0.85 and hi_i > 0:
                extrema.append((0 if float(vals[0]) <= lo_v + 1e-6 else lo_i, lo_v if hi_i > lo_i else float(vals[0]), "min"))
                mode = 1
            elif float(vals[0]) - lo_v >= min_prom * 0.85 and lo_i > 0:
                extrema.append((0 if float(vals[0]) >= hi_v - 1e-6 else hi_i, hi_v if lo_i > hi_i else float(vals[0]), "max"))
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

    # Close trailing extremum if significant
    if mode == 1 and extrema and (hi_v - extrema[-1][1]) >= min_prom * 0.85 and (times[hi_i] - times[extrema[-1][0]]) >= min_half_sec:
        extrema.append((hi_i, hi_v, "max"))
    elif mode == -1 and extrema and (extrema[-1][1] - lo_v) >= min_prom * 0.85 and (times[lo_i] - times[extrema[-1][0]]) >= min_half_sec:
        extrema.append((lo_i, lo_v, "min"))

    # Keep extrema chains whose pause between adjacent extrema doesn't exceed ~10s,
    # allowing 1 shallow/missed rep or breathing pause without amputating the second half of a set.
    if len(extrema) < 3:
        return extrema
    runs: list[list[tuple[int, float, str]]] = [[extrema[0]]]
    for ex in extrema[1:]:
        dt = float(times[ex[0]] - times[runs[-1][-1][0]])
        if dt <= max_half_sec * 2.2:
            runs[-1].append(ex)
        else:
            runs.append([ex])
    best_run = max(runs, key=lambda r: (len(r), times[r[-1][0]] - times[r[0][0]]))
    return best_run


def _target_rep_candidates(expected_reps: float | None, is_unilateral: bool = False) -> list[float]:
    if expected_reps is None:
        return []
    try:
        val = float(expected_reps)
    except Exception:
        return []
    if not math.isfinite(val) or val < 1.0:
        return []
    return [val, val * 2.0] if is_unilateral else [val]


def detect_unilateral_split_from_ext(
    ext_list: Sequence[tuple[int, float, str]],
    times: np.ndarray,
) -> dict[str, Any] | None:
    """Detect a mid-set unilateral L/R switch pause inside a combined rep extrema chain."""
    if len(ext_list) < 13 or len(times) == 0:
        return None
    dts = [float(times[int(ext_list[k][0])] - times[int(ext_list[k - 1][0])]) for k in range(1, len(ext_list))]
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
        dt_k = float(times[int(ext_list[k][0])] - times[int(ext_list[k - 1][0])])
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

    side1 = split_idx // 2
    side2 = (len(ext_list) - 1 - split_idx) // 2
    if side1 < 3 or side2 < 3:
        return None
    if abs(side1 - side2) > max(3, int(round(0.35 * max(side1, side2)))):
        return None

    per_side: int | float = side1 if side1 == side2 else round(0.5 * (side1 + side2), 1)
    return {
        "detected": True,
        "splitSec": round(float(times[int(ext_list[split_idx][0])]), 2),
        "pauseSec": round(best_dt, 2),
        "side1Reps": int(side1),
        "side2Reps": int(side2),
        "leg1Reps": int(side1),
        "leg2Reps": int(side2),
        "perSideReps": per_side,
        "perLegReps": per_side,
        "totalReps": int(side1 + side2),
        "imbalanceReps": int(abs(side1 - side2)),
    }


def compute_rep_confidence(
    *,
    rep_count: float,
    blind_reps: float | None,
    dts: Sequence[float],
    amps: Sequence[float],
    snr: float = 1.5,
    marker_used: bool = False,
    cal_active: bool = False,
) -> float:
    """Score rep-count reliability in [0.10, 0.99] from SNR, cadence/amplitude regularity & prior agreement."""
    score = 0.68 if marker_used else 0.55
    score += min(0.18, 0.08 * max(0.0, float(snr) - 0.8))
    if len(dts) >= 2:
        dt_arr = np.asarray([float(v) for v in dts if float(v) > 0.0], dtype=np.float64)
        if len(dt_arr) >= 2 and float(np.median(dt_arr)) > 1e-6:
            cv_dt = float(np.std(dt_arr) / max(1e-6, float(np.median(dt_arr))))
            score += 0.12 * max(0.0, 1.0 - cv_dt)
    if len(amps) >= 2:
        amp_arr = np.asarray([abs(float(v)) for v in amps if abs(float(v)) > 0.0], dtype=np.float64)
        if len(amp_arr) >= 2 and float(np.median(amp_arr)) > 1e-6:
            cv_amp = float(np.std(amp_arr) / max(1e-6, float(np.median(amp_arr))))
            score += 0.10 * max(0.0, 1.0 - cv_amp)
    if cal_active:
        score += 0.05
    if blind_reps is not None:
        diff = abs(float(rep_count) - float(blind_reps))
        if diff >= 1.5:
            score -= 0.18
        elif diff >= 0.75:
            score -= 0.08
    return round(max(0.10, min(0.99, score)), 3)


def _prune_edge_extrema_to_target(
    extrema: list[tuple[int, float, str]],
    times: np.ndarray,
    targets: Sequence[float],
) -> list[tuple[int, float, str]]:
    """Safely prune weak/anomalous edge half-cycles when rep count slightly exceeds `logged_reps`."""
    if not targets or len(extrema) < 6:
        return extrema
    out = list(extrema)
    rep_cnt = (len(out) - 1) * 0.5
    best_t = min(targets, key=lambda t: abs(rep_cnt - t))
    if not (0.5 <= (rep_cnt - best_t) <= 2.5):
        return out

    amps = [abs(out[k][1] - out[k - 1][1]) for k in range(1, len(out))]
    dts = [float(times[out[k][0]] - times[out[k - 1][0]]) for k in range(1, len(out))]
    med_amp = float(np.median(amps)) if amps else 0.0
    med_dt = float(np.median(dts)) if dts else 0.0
    if med_amp <= 1e-9 or med_dt <= 1e-6:
        return out

    while (len(out) - 1) * 0.5 > best_t and len(out) >= 6:
        a0 = abs(out[1][1] - out[0][1])
        dt0 = float(times[out[1][0]] - times[out[0][0]])
        weak_lead = (a0 < 0.72 * med_amp) or (dt0 > 1.75 * med_dt) or (dt0 < 0.45 * med_dt)

        a1 = abs(out[-1][1] - out[-2][1])
        dt1 = float(times[out[-1][0]] - times[out[-2][0]])
        weak_tail = (a1 < 0.72 * med_amp) or (dt1 > 1.75 * med_dt) or (dt1 < 0.45 * med_dt)

        if not weak_lead and not weak_tail:
            break
        if weak_lead and weak_tail:
            if (a0 / med_amp) <= (a1 / med_amp):
                out = out[1:]
            else:
                out = out[:-1]
        elif weak_lead:
            out = out[1:]
        else:
            out = out[:-1]
    return out


def score_cycles_against_template(
    vals: np.ndarray,
    extrema: Sequence[tuple[int, float, str]],
    template_wave: Sequence[float] | np.ndarray | None,
) -> float:
    """Compute median normalized cross-correlation of full cycles against a 32-pt template."""
    if len(extrema) < 3 or template_wave is None or len(template_wave) == 0:
        return 0.0
    tpl = np.asarray(template_wave, dtype=np.float64)
    t_norm = float(np.linalg.norm(tpl))
    if t_norm < 1e-6:
        return 0.0
    tpl = tpl / t_norm
    n_tpl = len(tpl)

    scores: list[float] = []
    for k in range(0, len(extrema) - 2, 2):
        i0 = int(extrema[k][0])
        i1 = int(extrema[k + 2][0])
        if i1 - i0 < 4 or i1 >= len(vals):
            continue
        seg = np.asarray(vals[i0 : i1 + 1], dtype=np.float64)
        x_old = np.linspace(0.0, 1.0, len(seg))
        x_new = np.linspace(0.0, 1.0, n_tpl)
        resamp = np.interp(x_new, x_old, seg)
        std = float(np.std(resamp))
        if std < 1e-6:
            continue
        z = (resamp - float(np.mean(resamp))) / std
        zn = float(np.linalg.norm(z))
        if zn < 1e-6:
            continue
        z = z / zn
        scores.append(max(float(np.dot(z, tpl)), float(np.dot(-z, tpl))))
    return float(np.median(scores)) if scores else 0.0


def _detect_rep_cycles(
    frames: Sequence[PoseFrame],
    s: int,
    e: int,
    *,
    posture: str = "dynamic",
    expected_reps: float | None = None,
    is_unilateral: bool = False,
    cal_profile: dict[str, Any] | None = None,
    zero_roi: bool = False,
    is_portrait: bool | None = None,
) -> dict[str, Any] | None:
    """Confirm stationary periodic rep oscillations inside `[s..e]` and isolate exact first/last rep indices."""
    seg = frames[s : e + 1]
    pres_local = [idx for idx, p in enumerate(seg) if p.present]
    if len(pres_local) < 6:
        return None
    eff_portrait = (
        any(p.frame_h > p.frame_w > 0 for p in seg)
        if is_portrait is None
        else bool(is_portrait)
    )
    free_cam = bool(zero_roi or eff_portrait)

    m = len(seg)
    times = np.array([p.t for p in seg], dtype=np.float64)
    # Build interpolated channels over present points
    p_times = np.array([seg[i].t for i in pres_local], dtype=np.float64)
    chan_arrays: dict[str, np.ndarray] = {}
    for attr, _ in _REP_CHANNELS:
        raw = np.array([getattr(seg[i], attr) for i in pres_local], dtype=np.float64)
        interp = np.interp(times, p_times, raw) if len(pres_local) < m else raw
        chan_arrays[attr] = _binomial_smooth(interp)

    cal_active = bool(cal_profile and cal_profile.get("active"))
    cal_proms = (cal_profile.get("channelMinProm") or {}) if cal_active else {}
    cal_dom = list(cal_profile.get("dominantChannels") or []) if cal_active else []
    cal_tpl = cal_profile.get("templateWave") if cal_active else None
    min_half = max(0.25, min(1.2, float(cal_profile.get("minHalfSec") or 0.35))) if cal_active else 0.35
    max_half = max(2.5, min(6.0, float(cal_profile.get("maxHalfSec") or 4.5))) if cal_active else 4.5
    targets = _target_rep_candidates(expected_reps, is_unilateral=is_unilateral)

    best: dict[str, Any] | None = None
    best_rank = -1.0

    pres_wrist_ok = sum(1 for i in pres_local if seg[i].wrist_conf >= 0.25) / max(1, len(pres_local))
    pres_spread_ok = sum(
        1 for i in pres_local if seg[i].wrist_conf >= 0.25 and seg[i].wrist_spread > 0.01
    ) / max(1, len(pres_local))

    for attr, def_prom in _REP_CHANNELS:
        # Ignore bw/sh_y noise on supine bench except wrist_y & elbow_ang
        if posture == "bench" and attr not in ("wrist_y", "elbow_ang"):
            continue
        # Gate horizontal wrist channels on >=60% confident wrist visibility
        if attr == "wrist_to_sh_x" and pres_wrist_ok < 0.60:
            continue
        if attr == "wrist_spread" and pres_spread_ok < 0.60:
            continue
        min_prom = float(cal_proms.get(attr, def_prom))
        min_prom = max(0.55 * def_prom, min(1.35 * def_prom, min_prom))
        vals = chan_arrays[attr]
        ext = _zigzag_extrema(vals, times, min_prom, min_half_sec=min_half, max_half_sec=max_half)
        if len(ext) < 3:
            continue

        # Trim trailing/leading fake extrema caused by standing up, releasing bar, or walking away
        trimmed = list(ext)
        if len(trimmed) >= 4:
            core_lo = trimmed[0][0]
            core_hi = trimmed[-2][0]
            core_pts = [seg[k] for k in range(core_lo, core_hi + 1) if seg[k].present]
            if len(core_pts) >= 4:
                med_cx = float(np.median([p.cx for p in core_pts]))
                p90_bh = float(np.percentile([p.bh for p in core_pts], 90))
                p10_hip = float(np.percentile([p.hip_y for p in core_pts], 10))
                p90_hip = float(np.percentile([p.hip_y for p in core_pts], 90))
                p10_sh = float(np.percentile([p.sh_y for p in core_pts], 10))
                med_kn = float(np.median([p.knee_ang for p in core_pts]))
                med_w2s = float(np.median([p.wrist_to_sh_y for p in core_pts]))
                p90_w2s = float(np.percentile([p.wrist_to_sh_y for p in core_pts], 90))
                is_seated_core = (p90_hip - p10_hip) <= 0.06 and med_kn < 145.0
                fe = seg[trimmed[-1][0]]
                if fe.present and (
                    abs(fe.cx - med_cx) > 0.11
                    or fe.bh > p90_bh + 0.09
                    or (is_seated_core and (fe.hip_y < p10_hip - 0.050 or fe.sh_y < p10_sh - 0.060 or fe.bh > p90_bh + 0.07))
                    or (posture == "bench" and (abs(fe.sh_y - fe.hip_y) > 0.11 or fe.bh > 0.44))
                    or (attr == "bw" and fe.wrist_to_sh_y > p90_w2s + 0.35)
                    or (med_w2s <= 0.30 and not is_seated_core and fe.wrist_to_sh_y > max(0.38, p90_w2s + 0.28))
                    or (med_w2s >= 0.70 and fe.wrist_to_sh_y < med_w2s - 0.30 and fe.elbow_ang < 115.0)
                ):
                    trimmed = trimmed[:-1]
                if len(trimmed) >= 4:
                    fs = seg[trimmed[0][0]]
                    if fs.present and (abs(fs.cx - med_cx) > 0.12 or fs.bh > p90_bh + 0.12):
                        trimmed = trimmed[1:]

        if len(trimmed) < 3:
            continue

        if len(trimmed) >= 7:
            dts_t = [float(times[trimmed[k][0]] - times[trimmed[k - 1][0]]) for k in range(1, len(trimmed))]
            if dts_t:
                tail_med_dt = float(np.median(dts_t[min(2, len(dts_t) - 1) :]))
                gap_thr = max(3.6, 2.8 * max(0.4, tail_med_dt))
                for k in range(1, min(4, len(trimmed) - 5)):
                    if dts_t[k - 1] > gap_thr and (len(trimmed) - k) >= 6:
                        trimmed = trimmed[k:]
                        break

        if targets:
            trimmed = _prune_edge_extrema_to_target(trimmed, times, targets)

        half_reps = len(trimmed) - 1
        rep_count = half_reps * 0.5
        amps = [abs(trimmed[k][1] - trimmed[k - 1][1]) for k in range(1, len(trimmed))]
        med_amp = float(np.median(amps))
        if rep_count < 1.5:
            continue

        # Check stationarity specifically over the rep window [first_ext .. last_ext]
        i0 = trimmed[0][0]
        i1 = trimmed[-1][0]
        rep_pts = [seg[k] for k in range(i0, i1 + 1) if seg[k].present]
        if len(rep_pts) < 5:
            continue
        cxs = [p.cx for p in rep_pts]
        bhs = [p.bh for p in rep_pts]
        hips = [p.hip_y for p in rep_pts]
        cx_std = float(np.std(cxs))
        cx_span = float(np.percentile(cxs, 90) - np.percentile(cxs, 10))
        med_bh = float(np.median(bhs))
        hip_span = float(np.percentile(hips, 90) - np.percentile(hips, 10))

        # Kill walking-around / plate-loading translation, far background silhouettes, and left-border bystanders
        med_cx = float(np.median(cxs))
        med_bw = float(np.median([p.bw for p in rep_pts]))
        med_kn = float(np.median([p.knee_ang for p in rep_pts]))
        med_w2s = float(np.median([p.wrist_to_sh_y for p in rep_pts]))
        if cx_std > 0.065 or cx_span > 0.15:
            continue
        if posture != "bench" and med_bh < (0.24 if free_cam else 0.33):
            continue
        if not free_cam and med_cx < 0.32 and med_bw < 0.45:
            continue
        # Reject single-stroke 1.5-rep blips (plate bending / reaching up / brief adjustments)
        if rep_count < 2.0:
            continue
        # Wrist-only jitter or foreground wrist-wrap fiddling needs corroboration
        if attr == "wrist_y":
            elb_rng = _window_range([p.elbow_ang for p in rep_pts])
            sh_rng = _window_range([p.sh_y for p in rep_pts])
            tang_rng = _window_range([p.torso_ang for p in rep_pts])
            if elb_rng < 26.0 and sh_rng < 0.042 and tang_rng < 14.0:
                continue
            if med_bh >= 0.64 and med_kn >= 158.0 and med_w2s >= 0.15 and hip_span < 0.042 and elb_rng < 55.0:
                continue
        # Kill foreground camera walks in 16:9 basement landscape DVR while preserving well-framed portrait/Zero-ROI phone lifts
        if not free_cam and med_bh > 0.78:
            is_stationary_arm = cx_std <= 0.055 and (
                (
                    hip_span <= 0.055
                    and attr in ("elbow_ang", "wrist_y", "wrist_to_sh_x", "wrist_spread", "bw")
                    and rep_count >= 2.5
                )
                or (
                    hip_span <= 0.090
                    and attr in ("wrist_spread", "wrist_to_sh_x")
                    and rep_count >= 3.5
                )
            )
            is_overhead_hang = cx_std <= 0.055 and med_w2s <= -0.15 and rep_count >= 2.5
            if not (is_stationary_arm or is_overhead_hang):
                continue

        # Score favors true multi-rep periodic cycles & high SNR over min_prom
        norm_amp = min(3.5, med_amp / min_prom)
        dur_r = float(times[i1] - times[i0])
        rank = rep_count * norm_amp + min(2.0, dur_r / 20.0)
        # Prefer primary body/limb channels slightly over noisy bbox width
        if attr == "bw":
            rank *= 0.85
        if targets:
            best_t = min(targets, key=lambda t: abs(rep_count - t))
            dist = abs(rep_count - best_t)
            sigma = max(1.25, 0.22 * best_t)
            prior_mult = 1.0 + 0.55 * math.exp(-0.5 * (dist / sigma) ** 2)
            if rep_count > max(targets) * 1.45:
                prior_mult *= 0.75
            rank *= prior_mult
        if cal_active:
            if attr in cal_dom:
                rank *= 1.22
            if cal_tpl and cal_dom and attr == cal_dom[0]:
                ncc = score_cycles_against_template(vals, trimmed, cal_tpl)
                rank *= 1.0 + 0.25 * max(0.0, ncc)

        if rank > best_rank:
            best_rank = rank
            best = {
                "channel": attr,
                "repCount": round(rep_count, 1),
                "firstRepIdx": s + i0,
                "lastRepIdx": s + i1,
                "normAmp": round(norm_amp, 2),
                "rank": round(rank, 2),
                "extremaLocal": trimmed,
            }

    return best


def _compute_equipment_rest_curve(
    frames_gray: Sequence[np.ndarray],
    frames_pose: Sequence[PoseFrame],
    first_rep_idx: int,
    last_rep_idx: int,
    station_cx: float,
) -> dict[str, Any]:
    """Measure pre-unrack <-> rack visual similarity on barbell sleeves / machine arms outside torso."""
    n = len(frames_gray)
    if n < 6 or n != len(frames_pose) or first_rep_idx >= last_rep_idx:
        return {"hasSignal": False}

    rep_pose = [frames_pose[k] for k in range(first_rep_idx, last_rep_idx + 1) if frames_pose[k].present]
    if len(rep_pose) < 4:
        return {"hasSignal": False}

    h, w = frames_gray[0].shape[:2]
    # Sample interior rep frames to find active equipment pixels outside central torso box
    step = max(1, (last_rep_idx - first_rep_idx) // 18)
    rep_imgs = [np.asarray(frames_gray[k], dtype=np.float32) for k in range(first_rep_idx, last_rep_idx + 1, step)]
    if len(rep_imgs) < 3:
        return {"hasSignal": False}
    stack = np.stack(rep_imgs, axis=0)
    t_std = np.std(stack, axis=0)

    # Mask out lifter torso/legs cylinder so bar sleeves, plates, cable & machine arms dominate
    x0_t = max(0, min(w - 1, int(round((station_cx - 0.14) * w))))
    x1_t = max(0, min(w, int(round((station_cx + 0.14) * w))))
    min_sh = min(p.sh_y for p in rep_pose)
    max_hip = max(p.hip_y for p in rep_pose)
    y0_t = max(0, min(h - 1, int(round((min_sh - 0.10) * h))))
    y1_t = max(0, min(h, int(round((max_hip + 0.12) * h))))

    torso_excl = np.ones((h, w), dtype=bool)
    torso_excl[y0_t:y1_t, x0_t:x1_t] = False

    masked_std = np.where(torso_excl, t_std, 0.0)
    thresh = float(np.percentile(masked_std[torso_excl], 78)) if np.any(torso_excl) else 0.0
    eq_mask = torso_excl & (masked_std >= max(2.0, thresh))
    if int(eq_mask.sum()) < max(60, int(0.025 * h * w)):
        # Tight close-up fallback (e.g. Fly Machine Cam) -> side bands outside central spine
        x0_s = max(0, min(w - 1, int(round((station_cx - 0.09) * w))))
        x1_s = max(0, min(w, int(round((station_cx + 0.09) * w))))
        eq_mask = np.ones((h, w), dtype=bool)
        eq_mask[:, x0_s:x1_s] = False

    if int(eq_mask.sum()) < 40:
        return {"hasSignal": False}

    # Find low-motion pre-unrack reference frame (`>= 2.0s` before Rep 1) or post-rack rest frame
    pre_cands = [
        k for k in range(max(0, first_rep_idx - 25), max(0, first_rep_idx - 3))
        if frames_pose[first_rep_idx].t - frames_pose[k].t >= 2.0
    ]
    post_cands = [
        k for k in range(min(n - 1, last_rep_idx + 4), min(n, last_rep_idx + 28))
        if frames_pose[k].t - frames_pose[last_rep_idx].t >= 2.0
    ]

    def _pick_quiet_ref(indices: list[int]) -> np.ndarray | None:
        if len(indices) < 2:
            return None
        scored: list[tuple[float, int]] = []
        for idx in indices:
            if idx <= 0:
                continue
            g0 = np.asarray(frames_gray[idx], dtype=np.float32)
            g1 = np.asarray(frames_gray[idx - 1], dtype=np.float32)
            scored.append((float(np.mean(np.abs(g0[eq_mask] - g1[eq_mask]))), idx))
        if not scored:
            return None
        scored.sort(key=lambda x: x[0])
        top = [np.asarray(frames_gray[idx], dtype=np.float32) for _, idx in scored[: min(3, len(scored))]]
        return np.median(np.stack(top, axis=0), axis=0)

    ref_img = _pick_quiet_ref(pre_cands)
    ref_source = "pre"
    if ref_img is None:
        ref_img = _pick_quiet_ref(post_cands)
        ref_source = "post"
    if ref_img is None:
        return {"hasSignal": False}

    ref_vec = ref_img[eq_mask]
    rest_dist = np.zeros(n, dtype=np.float64)
    eq_motion = np.zeros(n, dtype=np.float64)
    prev_vec: np.ndarray | None = None
    for k in range(n):
        vec = np.asarray(frames_gray[k], dtype=np.float32)[eq_mask]
        rest_dist[k] = float(np.mean(np.abs(vec - ref_vec)))
        if prev_vec is not None:
            eq_motion[k] = float(np.mean(np.abs(vec - prev_vec)))
        prev_vec = vec

    rep_slice = rest_dist[first_rep_idx : last_rep_idx + 1]
    rep_high = float(np.percentile(rep_slice, 75))
    ref_indices = pre_cands if ref_source == "pre" else post_cands
    rest_low = float(np.percentile([rest_dist[k] for k in ref_indices], 25))
    span = rep_high - rest_low
    if span < 1.8:
        return {"hasSignal": False}

    out_of_rest = np.clip((rest_dist - rest_low) / span, 0.0, 1.5)
    return {
        "hasSignal": True,
        "refSource": ref_source,
        "outOfRest": out_of_rest,
        "eqMotion": eq_motion,
        "span": round(span, 2),
    }


def _span_has_real_motion(
    frames_gray: Sequence[np.ndarray] | None,
    frames: Sequence[PoseFrame],
    s: int,
    e: int,
) -> bool:
    """Reject empty-room / static-background YOLO ghosts whose cropped pixels do not actually move."""
    if frames_gray is None or len(frames_gray) != len(frames) or not frames_gray:
        return True
    gh, gw = frames_gray[0].shape[:2]
    if gh < 8 or gw < 8:
        return True
    lo = max(1, int(s))
    hi = min(len(frames) - 1, int(e))
    diffs: list[float] = []
    for k in range(lo, hi + 1):
        pf = frames[k]
        prev = frames[k - 1]
        if not (pf.present and prev.present):
            continue
        x0 = max(0, min(gw - 2, int(round((pf.cx - 0.65 * pf.bw) * gw))))
        x1 = max(x0 + 2, min(gw, int(round((pf.cx + 0.65 * pf.bw) * gw))))
        y0 = max(0, min(gh - 2, int(round((pf.cy - 0.65 * pf.bh) * gh))))
        y1 = max(y0 + 2, min(gh, int(round((pf.cy + 0.65 * pf.bh) * gh))))
        g0 = np.asarray(frames_gray[k - 1][y0:y1, x0:x1], dtype=np.float32)
        g1 = np.asarray(frames_gray[k][y0:y1, x0:x1], dtype=np.float32)
        if g0.size == 0:
            continue
        diffs.append(float(np.mean(np.abs(g1 - g0))))
    if len(diffs) < 4:
        return True
    return bool(float(np.percentile(diffs, 90)) >= 2.2 or float(np.median(diffs)) >= 1.3)


def detect_lift_blocks_from_pose(
    frames: Sequence[PoseFrame],
    *,
    clip_dur_sec: float | None = None,
    pre_pad_sec: float = 1.0,
    post_pad_sec: float = 1.0,
    min_block_sec: float = 4.0,
    multi_block: bool = False,
    frames_gray: Sequence[np.ndarray] | None = None,
    expected_reps: float | None = None,
    is_unilateral: bool = False,
    cal_profile: dict[str, Any] | None = None,
    logged_hold_sec: float | None = None,
    zero_roi: bool = False,
) -> list[dict[str, Any]]:
    """Detect clean `[unrack -> reps -> rack] +/- 1.0s` block(s) from pose + optional grayscale frames."""
    if not frames:
        return []
    if cal_profile and cal_profile.get("active"):
        if abs(pre_pad_sec - 1.0) < 1e-6 and cal_profile.get("leadPadSec") is not None:
            pre_pad_sec = round(max(0.4, min(2.2, 0.5 * pre_pad_sec + 0.5 * float(cal_profile["leadPadSec"]))), 2)
        if abs(post_pad_sec - 1.0) < 1e-6 and cal_profile.get("tailPadSec") is not None:
            post_pad_sec = round(max(0.4, min(2.2, 0.5 * post_pad_sec + 0.5 * float(cal_profile["tailPadSec"]))), 2)
    t_min = frames[0].t
    t_max = clip_dur_sec if clip_dur_sec is not None else frames[-1].t
    sigs = _compute_kinematic_signals(frames)
    n = len(sigs)

    # 1. Collect candidate intervals (supine bench, stationary oscillating work, isometric hold)
    bench_flags = [bool(s["present"] > 0.5 and s["lying"] > 0.5) for s in sigs]
    bench_spans = _extract_spans(bench_flags, frames, min_dur=3.0)
    merged_bench: list[tuple[int, int]] = []
    for s, e in bench_spans:
        if not merged_bench:
            merged_bench.append((s, e))
            continue
        ps, pe = merged_bench[-1]
        cx_a = float(np.median([frames[k].cx for k in range(ps, pe + 1) if frames[k].present]))
        cx_b = float(np.median([frames[k].cx for k in range(s, e + 1) if frames[k].present]))
        if frames[s].t - frames[pe].t <= 4.0 and abs(cx_a - cx_b) < 0.14:
            merged_bench[-1] = (ps, max(pe, e))
        else:
            merged_bench.append((s, e))

    valid_bench: list[tuple[int, int, dict[str, Any]]] = []
    for s, e in merged_bench:
        dur_b = frames[e].t - frames[s].t
        pres_k = [k for k in range(s, e + 1) if frames[k].present]
        if dur_b < 5.5 or not pres_k:
            continue
        lying_frac = sum(1 for k in pres_k if sigs[k]["lying"] > 0.5) / len(pres_k)
        med_sh_hip = float(np.median([abs(frames[k].sh_y - frames[k].hip_y) for k in pres_k]))
        med_bh = float(np.median([frames[k].bh for k in pres_k]))
        med_bw = float(np.median([frames[k].bw for k in pres_k]))
        if lying_frac < 0.60 or med_sh_hip > 0.08 or med_bh < 0.21 or med_bh > 0.39 or med_bw < 0.28:
            continue
        cyc = _detect_rep_cycles(
            frames,
            s,
            e,
            posture="bench",
            expected_reps=expected_reps,
            is_unilateral=is_unilateral,
            cal_profile=cal_profile,
            zero_roi=zero_roi,
        )
        if cyc is not None and cyc["repCount"] >= 2.0 and _span_has_real_motion(
            frames_gray, frames, int(cyc["firstRepIdx"]), int(cyc["lastRepIdx"])
        ):
            valid_bench.append((s, e, cyc))

    # Strict isometric hold gate: active chest/elbow brace, steady center, never edge bystander
    iso_flags = [bool(s["present"] > 0.5 and s["iso"] > 0.5) for s in sigs]
    iso_raw = _extract_spans(iso_flags, frames, min_dur=14.0 if not multi_block else 18.0)
    iso_spans: list[tuple[int, int]] = []
    for s, e in iso_raw:
        dur_iso = frames[e].t - frames[s].t
        if dur_iso > (90.0 if not multi_block else 65.0):
            continue
        pres_k = [frames[k] for k in range(s, e + 1) if frames[k].present]
        if len(pres_k) < 8:
            continue
        med_cx = float(np.median([p.cx for p in pres_k]))
        cx_std = float(np.std([p.cx for p in pres_k]))
        med_bh = float(np.median([p.bh for p in pres_k]))
        wr_span = _window_range([p.wrist_y for p in pres_k])
        med_w2s = float(np.median([p.wrist_to_sh_y for p in pres_k]))
        med_elb = float(np.median([p.elbow_ang for p in pres_k]))
        if (
            0.32 <= med_cx <= 0.78
            and cx_std <= 0.025
            and 0.28 <= med_bh <= 0.72
            and wr_span <= 0.072
            and -0.25 <= med_w2s <= 0.72
            and med_elb <= 145.0
            and (med_bh >= 0.38 or _span_has_real_motion(frames_gray, frames, s, e))
        ):
            iso_spans.append((s, e))

    # Dynamic active stationary intervals (cut across walking breaks, merge brief/slow rep pauses at same station)
    core_flags = [
        bool(s["present"] > 0.5 and s["work_exc"] >= 0.85 and s["locomotion"] < 0.095)
        for s in sigs
    ]
    dyn_spans = _extract_spans(core_flags, frames, min_dur=2.5)
    merged_dyn: list[tuple[int, int]] = []
    for s, e in dyn_spans:
        if not merged_dyn:
            merged_dyn.append((s, e))
            continue
        ps, pe = merged_dyn[-1]
        gap = frames[s].t - frames[pe].t
        cx_a = float(np.median([frames[k].cx for k in range(ps, pe + 1) if frames[k].present]))
        cx_b = float(np.median([frames[k].cx for k in range(s, e + 1) if frames[k].present]))
        gap_pts = [frames[k].cx for k in range(pe, s + 1) if frames[k].present]
        gap_cx_span = (max(gap_pts) - min(gap_pts)) if len(gap_pts) >= 2 else 0.0
        max_gap_loc = max((sigs[k]["locomotion"] for k in range(pe, s + 1)), default=0.0)
        prev_dur = frames[pe].t - frames[ps].t
        same_station = abs(cx_a - cx_b) < 0.11 and gap_cx_span < 0.14
        tight_pause = (
            prev_dur >= 5.5
            and gap <= 12.0
            and abs(cx_a - cx_b) <= 0.085
            and gap_cx_span <= 0.11
            and max_gap_loc <= 0.065
        )
        max_norm_gap = 1.2 if prev_dur < 4.0 else (5.5 if multi_block else 4.8)
        if (gap <= max_norm_gap and same_station) or tight_pause:
            merged_dyn[-1] = (ps, max(pe, e))
        else:
            merged_dyn.append((s, e))

    # Split any wide span where station center jumps mid-window, then verify periodic rep cycles!
    validated_dyn: list[tuple[int, int, dict[str, Any]]] = []
    for s, e in merged_dyn:
        cyc = _detect_rep_cycles(
            frames,
            s,
            e,
            posture="dynamic",
            expected_reps=expected_reps,
            is_unilateral=is_unilateral,
            cal_profile=cal_profile,
            zero_roi=zero_roi,
        )
        if cyc is not None:
            r0, r1 = int(cyc["firstRepIdx"]), int(cyc["lastRepIdx"])
            dyn_pres = [frames[k].bh for k in range(r0, r1 + 1) if frames[k].present]
            dyn_bh = float(np.median(dyn_pres)) if dyn_pres else 0.5
            if dyn_bh < 0.26 and not _span_has_real_motion(frames_gray, frames, r0, r1):
                continue
            validated_dyn.append((s, e, cyc))

    def _overlap_frac(a: tuple[int, int], b: tuple[int, int]) -> float:
        t0 = max(frames[a[0]].t, frames[b[0]].t)
        t1 = min(frames[a[1]].t, frames[b[1]].t)
        if t1 <= t0:
            return 0.0
        dur_a = max(0.5, frames[a[1]].t - frames[a[0]].t)
        return (t1 - t0) / dur_a

    # Entry: (span_s, span_e, posture, cyc_info)
    candidates: list[tuple[int, int, str, dict[str, Any] | None]] = []
    if multi_block:
        for s, e, cyc in valid_bench:
            candidates.append((s, e, "bench", cyc))
        for s, e, cyc in validated_dyn:
            if not any(_overlap_frac((s, e), (bs, be)) > 0.35 for bs, be, _ in valid_bench):
                candidates.append((s, e, "dynamic", cyc))
        for s, e in iso_spans:
            if not any(_overlap_frac((s, e), (cs, ce)) > 0.35 for cs, ce, _, _ in candidates):
                candidates.append((s, e, "isometric", None))
    else:
        best_bench = (
            max(valid_bench, key=lambda item: (item[2]["rank"], frames[item[1]].t - frames[item[0]].t))
            if valid_bench
            else None
        )
        best_dyn = (
            max(validated_dyn, key=lambda item: (item[2]["rank"], frames[item[1]].t - frames[item[0]].t))
            if validated_dyn
            else None
        )
        best_dyn_dur = (
            (frames[best_dyn[2]["lastRepIdx"]].t - frames[best_dyn[2]["firstRepIdx"]].t)
            if best_dyn is not None
            else 0.0
        )
        best_iso_dur = max((frames[e].t - frames[s].t for s, e in iso_spans), default=0.0)
        choose_bench = False
        if best_bench is not None:
            if best_dyn is None:
                choose_bench = True
            else:
                bench_eff = float(best_bench[2]["rank"])
                dyn_eff = float(best_dyn[2]["rank"])
                cal_active = bool(cal_profile and cal_profile.get("active"))
                if cal_active:
                    if cal_profile.get("medBh") is not None and float(cal_profile["medBh"]) >= 0.40:
                        bench_eff *= 0.45
                    if cal_profile.get("stationCx") is not None:
                        bs_k = [k for k in range(best_bench[0], best_bench[1] + 1) if frames[k].present]
                        bench_cx = float(np.median([frames[k].cx for k in bs_k])) if bs_k else 0.5
                        cal_tol = max(0.10, float(cal_profile.get("stationCxTol") or 0.14))
                        if abs(bench_cx - float(cal_profile["stationCx"])) > cal_tol + 0.08:
                            bench_eff *= 0.45
                else:
                    bench_eff *= 1.15
                choose_bench = bench_eff >= dyn_eff

        if choose_bench and best_bench is not None:
            s, e, cyc = best_bench
            candidates.append((s, e, "bench", cyc))
        elif iso_spans and (not validated_dyn or best_iso_dur >= max(16.0, best_dyn_dur * 1.4)):
            def _iso_rank(sp: tuple[int, int]) -> tuple[int, float, float]:
                sp_s, sp_e = sp
                sp_pres = [frames[k].bh for k in range(sp_s, sp_e + 1) if frames[k].present]
                sp_bh = float(np.median(sp_pres)) if sp_pres else 0.0
                dur_sp = frames[sp_e].t - frames[sp_s].t
                return (1 if sp_bh >= 0.40 else 0, min(60.0, dur_sp), frames[sp_e].t)

            s, e = max(iso_spans, key=_iso_rank)
            candidates.append((s, e, "isometric", None))
        elif best_dyn is not None:
            s, e, cyc = best_dyn
            candidates.append((s, e, "dynamic", cyc))

    if not candidates:
        return []

    blocks: list[dict[str, Any]] = []
    for sp_s, sp_e, posture, cyc in candidates:
        if cyc is not None:
            cs = int(cyc["firstRepIdx"])
            ce = int(cyc["lastRepIdx"])
            dom_ch = str(cyc["channel"])
            rep_count = float(cyc["repCount"])
            cal_active = bool(cal_profile and cal_profile.get("active"))
            if expected_reps is not None:
                blind_cyc = _detect_rep_cycles(
                    frames,
                    sp_s,
                    sp_e,
                    posture=posture,
                    expected_reps=None,
                    is_unilateral=is_unilateral,
                    cal_profile=cal_profile,
                    zero_roi=zero_roi,
                )
                blind_reps = float(blind_cyc["repCount"]) if blind_cyc is not None else rep_count
            else:
                blind_cyc = cyc
                blind_reps = rep_count
            ext_local = cyc.get("extremaLocal") or []
            cyc_dts = [
                float(frames[sp_s + int(ext_local[k][0])].t - frames[sp_s + int(ext_local[k - 1][0])].t)
                for k in range(1, len(ext_local))
            ]
            cyc_amps = [abs(float(ext_local[k][1]) - float(ext_local[k - 1][1])) for k in range(1, len(ext_local))]
            rep_conf: float | None = compute_rep_confidence(
                rep_count=rep_count,
                blind_reps=blind_reps,
                dts=cyc_dts,
                amps=cyc_amps,
                snr=float(cyc.get("normAmp") or 1.5),
                marker_used=False,
                cal_active=cal_active,
            )
            b_ext_local = (blind_cyc.get("extremaLocal") if blind_cyc is not None else None) or ext_local
            b_dts = [
                float(frames[sp_s + int(b_ext_local[k][0])].t - frames[sp_s + int(b_ext_local[k - 1][0])].t)
                for k in range(1, len(b_ext_local))
            ]
            b_amps = [abs(float(b_ext_local[k][1]) - float(b_ext_local[k - 1][1])) for k in range(1, len(b_ext_local))]
            b_snr = float(blind_cyc.get("normAmp") if blind_cyc is not None else cyc.get("normAmp") or 1.5)
            blind_conf: float | None = compute_rep_confidence(
                rep_count=blind_reps,
                blind_reps=None,
                dts=b_dts,
                amps=b_amps,
                snr=b_snr,
                marker_used=False,
                cal_active=cal_active,
            )
            unilateral_split = (
                detect_unilateral_split_from_ext(
                    b_ext_local,
                    np.asarray([f.t for f in frames[sp_s : sp_e + 1]], dtype=np.float64),
                )
                if is_unilateral
                else None
            )
            det_method = f"pose_v2:{dom_ch}"
        else:
            cs, ce = sp_s, sp_e
            dom_ch = "isometric"
            rep_count = 0.0
            blind_reps = None
            rep_conf = None
            blind_conf = None
            unilateral_split = None
            det_method = "pose_v2:isometric"

        core_frames = [frames[k] for k in range(cs, ce + 1) if frames[k].present]
        if not core_frames:
            continue

        # 2. Build Working Posture Envelope from interior rep frames
        station_cx = float(np.median([p.cx for p in core_frames]))
        station_bh_med = float(np.median([p.bh for p in core_frames]))
        station_bh_p90 = float(np.percentile([p.bh for p in core_frames], 90))
        hip_min = float(np.percentile([p.hip_y for p in core_frames], 10))
        hip_max = float(np.percentile([p.hip_y for p in core_frames], 90))
        hip_span = hip_max - hip_min
        sh_min = float(np.percentile([p.sh_y for p in core_frames], 10))
        med_kn = float(np.median([p.knee_ang for p in core_frames]))
        w2s_med = float(np.median([p.wrist_to_sh_y for p in core_frames]))
        w2s_max = float(np.percentile([p.wrist_to_sh_y for p in core_frames], 90))

        is_seated = (
            posture == "dynamic"
            and (
                (hip_span <= 0.055 and med_kn < 145.0)
                or (dom_ch in ("elbow_ang", "wrist_y", "bw") and hip_span <= 0.048)
            )
        )
        med_tang = float(np.median([p.torso_ang for p in core_frames]))
        is_bent_iso_hinge = (posture == "dynamic") and (med_tang >= 38.0) and (hip_span <= 0.055)
        bar_high = (posture == "dynamic") and (not is_seated) and (not is_bent_iso_hinge) and (w2s_med <= 0.30)
        is_arm_station_lift = (posture == "dynamic") and (not bar_high) and (
            is_seated or (dom_ch in ("wrist_y", "elbow_ang") and hip_span <= 0.055)
        )

        def _is_posture_exit(k_idx: int) -> bool:
            fk = frames[k_idx]
            if not fk.present:
                return True
            if abs(fk.cx - station_cx) > 0.11:
                return True
            if posture == "bench":
                return abs(fk.sh_y - fk.hip_y) > 0.115 or fk.bh > 0.44
            if posture == "isometric":
                return fk.bh > station_bh_p90 + 0.07 or sigs[k_idx]["locomotion"] > 0.08
            if is_bent_iso_hinge:
                return fk.torso_ang < 28.0 or fk.bh > station_bh_p90 + 0.075
            if is_seated:
                if fk.hip_y < hip_min - 0.055 or fk.sh_y < sh_min - 0.065 or fk.bh > station_bh_p90 + 0.08:
                    return True
                if dom_ch == "bw" and fk.wrist_to_sh_y > w2s_max + 0.35:
                    return True
                return False
            if bar_high:
                return fk.wrist_to_sh_y > max(0.38, w2s_max + 0.25) or fk.bh > station_bh_p90 + 0.07
            # Standing barbell/Smith/DB (Deadlift, Smith RDL, DB Curl): catch releasing bar / walking forward
            if fk.bh > station_bh_p90 + 0.075:
                return True
            if w2s_med >= 0.70 and fk.wrist_to_sh_y < w2s_med - 0.32 and fk.elbow_ang < 115.0:
                return True
            return False

        # If lifter holds a bent-over rear-delt fly posture with active stationary work beyond dominant-channel stop,
        # extend `ce` forward to the end of that held bent posture (before sitting upright).
        if is_bent_iso_hinge:
            k_ext = ce + 1
            while k_ext < n and not _is_posture_exit(k_ext):
                if frames[k_ext].torso_ang >= 42.0 and sigs[k_ext]["locomotion"] < 0.09:
                    ce = k_ext
                    k_ext += 1
                else:
                    break

        # 3. Equipment / barbell rest-frame symmetry curve (optional grayscale)
        eq_info = (
            _compute_equipment_rest_curve(frames_gray, frames, cs, ce, station_cx)
            if frames_gray is not None
            else {"hasSignal": False}
        )
        has_eq = bool(eq_info.get("hasSignal"))
        eq_out = eq_info.get("outOfRest")

        # 4. Snap IN boundary (walk backward from first_rep_idx to unrack / grip)
        in_idx = cs
        if posture == "bench":
            k = cs - 1
            while k >= 0 and (frames[cs].t - frames[k].t) <= 3.5:
                fk = frames[k]
                if not fk.present or abs(fk.cx - station_cx) > 0.15:
                    break
                if abs(fk.sh_y - fk.hip_y) > 0.14 or fk.bh > 0.48:
                    break
                if has_eq and eq_out is not None and float(eq_out[k]) < 0.28 and (frames[cs].t - fk.t) >= 0.8:
                    in_idx = k
                    break
                in_idx = k
                k -= 1
        elif posture == "isometric":
            k = cs - 1
            while k >= 0 and (frames[cs].t - frames[k].t) <= 3.0:
                fk = frames[k]
                if fk.present and abs(fk.cx - station_cx) < 0.08 and sigs[k]["locomotion"] < 0.055 and fk.wrist_to_sh_y <= 0.72:
                    in_idx = k
                    k -= 1
                else:
                    break
        elif bar_high:
            # Squat / standing OHP unrack: walk back while hands/shoulders on bar, stop once equipment rests in hooks
            k = cs - 1
            while k >= 0 and (frames[cs].t - frames[k].t) <= 9.0:
                fk = frames[k]
                if not fk.present or abs(fk.cx - station_cx) > 0.13 or fk.bh > station_bh_p90 + 0.12:
                    break
                if fk.wrist_to_sh_y > 0.36:
                    break
                if has_eq and eq_out is not None and float(eq_out[k]) <= 0.25 and (frames[cs].t - fk.t) >= 1.5:
                    break
                in_idx = k
                k -= 1
        else:
            # Seated cable/machine, Deadlift, Smith RDL, DB Curl: tight <= 2.5s unrack/setup lookback
            k = cs - 1
            max_back = 0.6 if is_arm_station_lift else (2.5 if not is_seated else 2.0)
            while k >= 0 and (frames[cs].t - frames[k].t) <= max_back:
                if _is_posture_exit(k):
                    break
                if has_eq and eq_out is not None and float(eq_out[k]) <= 0.25 and (frames[cs].t - frames[k].t) >= 0.8:
                    break
                if sigs[k]["locomotion"] >= 0.085:
                    break
                in_idx = k
                k -= 1

        # 5. Snap OUT boundary (walk forward from last_rep_idx to rack/release, HARD STOP before walk-away/stand-up)
        out_idx = ce
        posture_exit_t: float | None = None
        hold_floor_t: float | None = None
        confirmed_early_exit = False
        if posture == "bench":
            k = ce + 1
            while k < n and (frames[k].t - frames[ce].t) <= 3.0:
                if _is_posture_exit(k):
                    posture_exit_t = frames[k].t
                    break
                out_idx = k
                fk = frames[k]
                if has_eq and eq_out is not None and float(eq_out[k]) <= 0.30 and (fk.t - frames[ce].t) >= 0.4:
                    break
                if fk.wrist_to_sh_y <= -0.32 and (fk.t - frames[ce].t) >= 0.6:
                    break
                k += 1
        elif posture == "isometric":
            if logged_hold_sec is not None and float(logged_hold_sec) >= 10.0:
                hold_floor_t = min(t_max, frames[cs].t + float(logged_hold_sec))
                scan_limit_t = hold_floor_t + 2.5
                exit_run_start_t: float | None = None
                k = ce + 1
                while k < n and frames[k].t <= scan_limit_t:
                    fk = frames[k]
                    is_occluder = (not fk.present) or (fk.bh >= max(0.84, station_bh_p90 + 0.16))
                    is_same_scale_exit = bool(
                        fk.present
                        and abs(fk.bh - station_bh_med) <= 0.14
                        and (abs(fk.cx - station_cx) > 0.14 or sigs[k]["locomotion"] > 0.09)
                        and (fk.wrist_to_sh_y > 0.76 or fk.elbow_ang > 148.0)
                    )
                    if fk.t < hold_floor_t:
                        if is_same_scale_exit:
                            if exit_run_start_t is None:
                                exit_run_start_t = fk.t
                            if (fk.t - exit_run_start_t) >= 2.0:
                                posture_exit_t = exit_run_start_t
                                confirmed_early_exit = True
                                break
                        else:
                            exit_run_start_t = None
                            if not is_occluder:
                                out_idx = k
                        k += 1
                        continue
                    if _is_posture_exit(k):
                        posture_exit_t = fk.t
                        break
                    out_idx = k
                    k += 1
            else:
                k = ce + 1
                while k < n and (frames[k].t - frames[ce].t) <= 2.5:
                    if _is_posture_exit(k):
                        posture_exit_t = frames[k].t
                        break
                    out_idx = k
                    k += 1
        elif is_seated:
            # Seated lifts end cleanly right as last rep returns (before rising off seat or dropping handles)
            k = ce + 1
            while k < n and (frames[k].t - frames[ce].t) <= 1.2:
                if _is_posture_exit(k):
                    posture_exit_t = frames[k].t
                    break
                out_idx = k
                if has_eq and eq_out is not None and float(eq_out[k]) <= 0.30:
                    break
                k += 1
        else:
            # Squat / Deadlift / Smith RDL / DB Curl: track bar return into hooks or floor <= 3.5s
            k = ce + 1
            while k < n and (frames[k].t - frames[ce].t) <= 3.5:
                if _is_posture_exit(k):
                    posture_exit_t = frames[k].t
                    break
                if sigs[k]["locomotion"] >= 0.11 and not bar_high:
                    posture_exit_t = frames[k].t
                    break
                out_idx = k
                if has_eq and eq_out is not None and float(eq_out[k]) <= 0.32 and (frames[k].t - frames[ce].t) >= 0.4:
                    break
                k += 1

        # If loop terminated without hitting exit yet, peek up to 2.0s ahead to enforce hard exit clamp
        if posture_exit_t is None:
            k_peek = out_idx + 1
            while k_peek < n and (frames[k_peek].t - frames[out_idx].t) <= 2.0:
                if _is_posture_exit(k_peek):
                    posture_exit_t = frames[k_peek].t
                    break
                k_peek += 1

        t_unrack = frames[in_idx].t
        t_rack = frames[out_idx].t
        eff_pre_pad = min(pre_pad_sec, 0.45) if is_arm_station_lift else pre_pad_sec
        start_s = max(t_min, round(t_unrack - eff_pre_pad, 2))
        end_s = min(t_max, round(t_rack + post_pad_sec, 2))
        if hold_floor_t is not None and not confirmed_early_exit and frames[out_idx].t < hold_floor_t:
            end_s = min(t_max, max(end_s, round(hold_floor_t + post_pad_sec, 2)))
            if posture_exit_t is not None and posture_exit_t <= hold_floor_t + post_pad_sec:
                posture_exit_t = None
        if posture_exit_t is not None:
            # Never show lifter already stood up / turned away / across the gym at OUT
            end_s = min(end_s, round(max(t_rack + 0.1, posture_exit_t - 0.15), 2))
        if end_s - start_s < min_block_sec:
            continue

        peak_score = max(sigs[k]["score"] for k in range(cs, ce + 1))
        blocks.append({
            "startSec": start_s,
            "endSec": end_s,
            "durationSec": round(end_s - start_s, 2),
            "unrackSec": round(t_unrack, 2),
            "rackSec": round(t_rack, 2),
            "coreStartSec": round(frames[cs].t, 2),
            "coreEndSec": round(frames[ce].t, 2),
            "posture": posture,
            "channel": dom_ch,
            "repCount": rep_count,
            "blindRepCount": (round(blind_reps, 1) if blind_reps is not None else None),
            "repConfidence": rep_conf,
            "blindConfidence": blind_conf,
            "detectorMethod": det_method,
            **({"unilateralSplit": unilateral_split} if unilateral_split is not None else {}),
            "eqSignal": has_eq,
            "peakScore": round(peak_score, 2),
            "stationCx": round(station_cx, 3),
        })

    return blocks


def detect_lift_bounds_in_video(
    video_path: str | Path,
    *,
    sample_hz: float = 2.5,
    imgsz: int = 480,
    pre_pad_sec: float = 1.0,
    post_pad_sec: float = 1.0,
    model_path: str | Path | None = None,
    expected_reps: float | None = None,
    is_unilateral: bool = False,
    cal_profile: dict[str, Any] | None = None,
    logged_hold_sec: float | None = None,
) -> dict[str, Any] | None:
    """Detect `[unrack -> reps -> rack] +/- 1.0s` trim bounds inside an MP4 clip."""
    p = Path(video_path)
    if not p.is_file():
        return None
    cap = cv2.VideoCapture(str(p))
    if not cap.isOpened():
        return None
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
        nfr = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        dur = (nfr / fps) if (fps > 0 and nfr > 0) else 0.0
        step = max(1, int(round(fps / max(0.5, sample_hz))))
        frames_t: list[tuple[float, np.ndarray]] = []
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
        if dur <= 0.0 and fi > 0:
            dur = fi / fps
    finally:
        cap.release()

    if not frames_t:
        return None
    pose_frames = extract_pose_frames(frames_t, imgsz=imgsz, model_path=model_path, cal_profile=cal_profile)
    grays = _prep_gray_frames(frames_t)
    blocks = detect_lift_blocks_from_pose(
        pose_frames,
        clip_dur_sec=dur,
        pre_pad_sec=pre_pad_sec,
        post_pad_sec=post_pad_sec,
        multi_block=False,
        frames_gray=grays,
        expected_reps=expected_reps,
        is_unilateral=is_unilateral,
        cal_profile=cal_profile,
        logged_hold_sec=logged_hold_sec,
    )
    if not blocks:
        return None
    best = max(blocks, key=lambda b: b["durationSec"])
    best["clipDurSec"] = round(dur, 2)
    return best


def detect_situp_pose_from_frames(
    frames: Sequence[PoseFrame],
    *,
    clip_dur_sec: float | None = None,
    pre_pad_sec: float = 0.4,
    post_pad_sec: float = 0.4,
    expected_reps: float | None = None,
    cal_profile: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Detect sit-up / torso-flexion rep cycles using `sh_y` + `torso_ang` corroboration and stable `hip_y`."""
    pres = [pf for pf in frames if pf.present]
    if len(pres) < 8:
        return None
    dur = float(clip_dur_sec) if clip_dur_sec is not None else float(frames[-1].t)
    times = np.array([pf.t for pf in frames], dtype=np.float64)
    p_times = np.array([pf.t for pf in pres], dtype=np.float64)

    sh_raw = np.array([pf.sh_y for pf in pres], dtype=np.float64)
    tang_raw = np.array([pf.torso_ang for pf in pres], dtype=np.float64)
    sh_sm = _binomial_smooth(np.interp(times, p_times, sh_raw) if len(pres) < len(frames) else sh_raw)
    tang_sm = _binomial_smooth(np.interp(times, p_times, tang_raw) if len(pres) < len(frames) else tang_raw)

    ext = _zigzag_extrema(sh_sm, times, 0.048, min_half_sec=0.35, max_half_sec=4.5)
    if len(ext) < 5:
        return None

    amps = [abs(ext[k][1] - ext[k - 1][1]) for k in range(1, len(ext))]
    med_amp = float(np.median(amps)) if amps else 0.0
    adapt_prom = max(0.048, 0.42 * med_amp)
    if adapt_prom > 0.052:
        ext2 = _zigzag_extrema(sh_sm, times, adapt_prom, min_half_sec=0.35, max_half_sec=4.5)
        if len(ext2) >= 5:
            ext = ext2
            amps = [abs(ext[k][1] - ext[k - 1][1]) for k in range(1, len(ext))]
            med_amp = float(np.median(amps)) if amps else 0.0

    # Check seated/anchored hip stability + true torso-angle oscillation over the candidate run (with outlier guard)
    i0, i1 = int(ext[0][0]), int(ext[-1][0])
    rep_pts = [frames[k] for k in range(i0, i1 + 1) if frames[k].present]
    if len(rep_pts) < 6:
        return None
    med_hip = float(np.median([p.hip_y for p in rep_pts]))
    med_cx = float(np.median([p.cx for p in rep_pts]))
    inliers = [p for p in rep_pts if abs(p.hip_y - med_hip) <= 0.14 and abs(p.cx - med_cx) <= 0.20]
    if len(inliers) < max(6, int(0.75 * len(rep_pts))):
        return None
    hip_vals = [p.hip_y for p in inliers]
    hip_span = float(np.percentile(hip_vals, 90) - np.percentile(hip_vals, 10))
    tang_vals = [p.torso_ang for p in inliers]
    tang_span = float(np.percentile(tang_vals, 90) - np.percentile(tang_vals, 10))
    cx_std = float(np.std([p.cx for p in inliers]))
    if hip_span > 0.095 or tang_span < 20.0 or cx_std > 0.085:
        return None

    upright_sh = float(np.median([sh_sm[ex[0]] for ex in ext if ex[2] == "min"]))
    reclined_sh = float(np.median([sh_sm[ex[0]] for ex in ext if ex[2] == "max"]))
    sh_span = max(0.04, reclined_sh - upright_sh)
    upright_tang = float(np.median([tang_sm[ex[0]] for ex in ext if ex[2] == "min"]))

    started_mid = bool(
        times[ext[0][0]] <= 0.65
        and ext[0][2] == "max"
        and (
            sh_sm[ext[0][0]] >= upright_sh + 0.35 * sh_span
            or tang_sm[ext[0][0]] >= upright_tang + 18.0
        )
    )
    ended_mid = bool(
        (dur - times[ext[-1][0]]) <= 0.65
        and ext[-1][2] == "max"
        and (
            sh_sm[ext[-1][0]] >= upright_sh + 0.35 * sh_span
            or tang_sm[ext[-1][0]] >= upright_tang + 18.0
        )
    )

    # Trim weak edge blips unless that edge is a genuine mid-rep boundary cut
    while len(ext) >= 6 and not started_mid and abs(ext[1][1] - ext[0][1]) < 0.45 * med_amp:
        ext = ext[1:]
    while len(ext) >= 6 and not ended_mid and abs(ext[-1][1] - ext[-2][1]) < 0.45 * med_amp:
        ext = ext[:-1]

    # Trim trailing forward-lean / bench-exit peak (cx jumps far forward off reclined posture)
    if not ended_mid and len(ext) >= 6 and len(ext) % 2 == 0 and ext[-1][2] == "max":
        rec_cxs = [frames[ex[0]].cx for ex in ext[:-1] if ex[2] == "max" and frames[ex[0]].present]
        last_pf = frames[ext[-1][0]]
        if rec_cxs and last_pf.present and abs(last_pf.cx - float(np.median(rec_cxs))) > 0.12:
            ext = ext[:-1]

    pre_target_ext = list(ext)
    targets = _target_rep_candidates(expected_reps, is_unilateral=False)
    if targets:
        ext = _prune_edge_extrema_to_target(ext, times, targets)

    if len(ext) < 5:
        return None
    half_count = (len(ext) - 1) + (1 if started_mid else 0) + (1 if ended_mid else 0)
    rep_count = int(half_count // 2)
    if rep_count < 2:
        return None
    if targets:
        blind_half = (len(pre_target_ext) - 1) + (1 if started_mid else 0) + (1 if ended_mid else 0)
        blind_reps = int(blind_half // 2)
    else:
        blind_reps = rep_count
    sit_dts = [float(times[ext[k][0]] - times[ext[k - 1][0]]) for k in range(1, len(ext))]
    sit_amps = [abs(float(ext[k][1]) - float(ext[k - 1][1])) for k in range(1, len(ext))]
    sit_snr = (med_amp / 0.048) if med_amp > 0.0 else 1.5
    sit_cal = bool(cal_profile and cal_profile.get("active"))
    sit_conf = compute_rep_confidence(
        rep_count=float(rep_count),
        blind_reps=float(blind_reps),
        dts=sit_dts,
        amps=sit_amps,
        snr=sit_snr,
        marker_used=False,
        cal_active=sit_cal,
    )
    b_sit_dts = [float(times[pre_target_ext[k][0]] - times[pre_target_ext[k - 1][0]]) for k in range(1, len(pre_target_ext))]
    b_sit_amps = [abs(float(pre_target_ext[k][1]) - float(pre_target_ext[k - 1][1])) for k in range(1, len(pre_target_ext))]
    sit_blind_conf = compute_rep_confidence(
        rep_count=float(blind_reps),
        blind_reps=None,
        dts=b_sit_dts,
        amps=b_sit_amps,
        snr=sit_snr,
        marker_used=False,
        cal_active=sit_cal,
    )

    t_first = float(times[ext[0][0]])
    if not started_mid and ext[0][2] == "min" and len(ext) >= 2 and (times[ext[1][0]] - times[ext[0][0]]) > 1.8:
        last_up = int(ext[0][0])
        for k in range(int(ext[0][0]), int(ext[1][0])):
            if sh_sm[k] <= upright_sh + 0.18 * sh_span and tang_sm[k] <= upright_tang + 10.0:
                last_up = k
        if last_up > int(ext[0][0]):
            t_first = float(times[last_up])
    t_last = float(times[ext[-1][0]])
    start_s = 0.0 if started_mid else max(0.0, round(t_first - pre_pad_sec, 2))
    end_s = round(dur, 2) if ended_mid else min(round(dur, 2), round(t_last + post_pad_sec, 2))
    if end_s <= start_s:
        return None

    return {
        "startSec": start_s,
        "endSec": end_s,
        "durationSec": round(end_s - start_s, 2),
        "clipDurSec": round(dur, 2),
        "coreStartSec": round(t_first, 2),
        "coreEndSec": round(t_last, 2),
        "posture": "situp",
        "channel": "sh_y",
        "repCount": rep_count,
        "blindRepCount": blind_reps,
        "repConfidence": sit_conf,
        "blindConfidence": sit_blind_conf,
        "detectorMethod": "pose_situp:sh_y",
        "startedMidRep": started_mid,
        "endedMidRep": ended_mid,
    }


def detect_situp_pose_bounds(
    video_path: str | Path,
    *,
    sample_hz: float = 5.0,
    imgsz: int = 480,
    pre_pad_sec: float = 0.4,
    post_pad_sec: float = 0.4,
    model_path: str | Path | None = None,
    expected_reps: float | None = None,
    cal_profile: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Detect sit-up / leg-machine crunch rep cycles and trim bounds inside an MP4 clip."""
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
        step = max(1, int(round(fps / max(1.0, sample_hz))))
        frames_t: list[tuple[float, np.ndarray]] = []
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
        if dur <= 0.0 and fi > 0:
            dur = fi / fps
    finally:
        cap.release()

    if len(frames_t) < 8:
        return None
    pose_frames = extract_pose_frames(
        frames_t,
        imgsz=imgsz,
        model_path=model_path,
        prefer_seated=True,
    )
    return detect_situp_pose_from_frames(
        pose_frames,
        clip_dur_sec=dur,
        pre_pad_sec=pre_pad_sec,
        post_pad_sec=post_pad_sec,
        expected_reps=expected_reps,
        cal_profile=cal_profile,
    )


def decode_tape_window_frames(
    segs: Sequence[Any],
    cam_cfg: Any,
    start_ms: int,
    end_ms: int,
    *,
    sample_hz: float = 2.0,
    use_defish: bool = False,
    transform_fn: Callable[..., np.ndarray] | None = None,
) -> list[tuple[int, np.ndarray]]:
    """Decode `(ts_ms, transformed_bgr)` frames across MPEG-TS segments at `sample_hz`."""
    want_segs = [s for s in segs if int(s.end_ms) >= start_ms and int(s.start_ms) <= end_ms]
    if not want_segs:
        return []
    step_ms = int(round(1000.0 / max(0.5, sample_hz)))
    frames_out: list[tuple[int, np.ndarray]] = []
    last_taken_ms = -10**15

    for seg in want_segs:
        cap = cv2.VideoCapture(str(seg.path))
        if not cap.isOpened():
            continue
        try:
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
            if fps <= 1.0 or fps > 120.0:
                fps = 25.0
            seg_dur_ms = max(500, int(seg.end_ms) - int(seg.start_ms))
            fi = 0
            while True:
                ok = cap.grab()
                if not ok:
                    break
                cur_ms = int(seg.start_ms) + int(round((fi / fps) * 1000.0))
                if cur_ms > end_ms or cur_ms > int(seg.end_ms) + 300:
                    break
                if cur_ms >= start_ms and (cur_ms - last_taken_ms) >= step_ms - 40:
                    ok2, fr = cap.retrieve()
                    if ok2 and fr is not None:
                        if transform_fn is not None and cam_cfg is not None:
                            fr = transform_fn(
                                fr,
                                cam_cfg.crop,
                                cam_cfg.rotate,
                                apply_crop=True,
                                tilt=cam_cfg.tilt,
                                defish=bool(use_defish and cam_cfg.defish),
                            )
                        frames_out.append((cur_ms, fr))
                        last_taken_ms = cur_ms
                fi += 1
                if fi > int(fps * (seg_dur_ms / 1000.0 + 2.0)):
                    break
        finally:
            cap.release()
    return frames_out


def _merge_motion_gap_coverage(
    service: Any,
    canon: str,
    session_id: str,
) -> tuple[list[Any], list[dict[str, Any]]]:
    """Merge workout tape segments/samples with same-day `motion_YYYY-MM-DD` fallback across tape restart gaps."""
    segs = list(service._list_camera_segments(canon, session_id))
    samples = list(service.session_samples(session_id))
    if not segs:
        return segs, samples

    min_ms = int(segs[0].start_ms)
    max_ms = max(int(s.end_ms) for s in segs)
    day_str = datetime.fromtimestamp(min_ms / 1000.0).strftime("%Y-%m-%d")
    motion_sid = f"motion_{day_str}"
    if motion_sid == session_id:
        return segs, samples

    m_segs = [
        s
        for s in service._list_camera_segments(canon, motion_sid)
        if int(s.end_ms) >= min_ms - 5000 and int(s.start_ms) <= max_ms + 5000
    ]
    if m_segs:
        existing_starts = [int(s.start_ms) for s in segs]
        for ms in m_segs:
            if not any(abs(int(ms.start_ms) - es) <= 1500 for es in existing_starts):
                segs.append(ms)
        segs.sort(key=lambda s: int(s.start_ms))

    m_samples = [
        s
        for s in service.session_samples(motion_sid)
        if int(s.get("endMs", 0)) >= min_ms - 5000 and int(s.get("startMs", 0)) <= max_ms + 5000
    ]
    if m_samples:
        cam_l = canon.strip().lower()
        existing_sample_ts = {
            (str(s.get("camera", "")).strip().lower(), int(s.get("startMs", 0)) // 1000)
            for s in samples
        }
        for s in m_samples:
            sc = str(s.get("camera", "")).strip().lower()
            if sc != cam_l:
                continue
            key = (sc, int(s.get("startMs", 0)) // 1000)
            if key not in existing_sample_ts:
                samples.append(s)
        samples.sort(key=lambda s: int(s.get("startMs", 0)))
    return segs, samples


def detect_set_blocks_on_tape(
    service: Any,
    session_id: str,
    camera_name: str,
    *,
    motion_threshold: float = 1.6,
    scan_hz: float = 2.0,
    imgsz: int = 320,
    pre_pad_sec: float = 1.0,
    post_pad_sec: float = 1.0,
    transform_fn: Callable[..., np.ndarray] | None = None,
    model_path: str | Path | None = None,
) -> dict[str, Any]:
    """Two-pass tape scanner: 2.0 Hz/320px periodic rep discovery -> 2.5 Hz/480px +/-1s boundary snap."""
    t0 = time.perf_counter()
    from armory_cam_server import apply_frame_transform, cluster_motion_bursts

    tfn = transform_fn or apply_frame_transform
    cam_cfg = service._find_camera(camera_name)
    canon = cam_cfg.name if cam_cfg else camera_name
    segs, samples = _merge_motion_gap_coverage(service, canon, session_id)
    if not segs or not samples:
        return {"ok": True, "camera": canon, "sessionId": session_id, "blocks": [], "elapsedSec": 0.0}

    candidates = cluster_motion_bursts(
        samples,
        threshold=motion_threshold,
        min_dur_ms=5000,
        merge_gap_ms=4500,
        pad_before_ms=3000,
        pad_after_ms=2500,
        camera=canon,
        resolve_overlap=False,
    )
    merged_cand: list[tuple[int, int]] = []
    for b in sorted(candidates, key=lambda x: int(x["startMs"])):
        s_ms, e_ms = int(b["startMs"]), int(b["endMs"])
        if not merged_cand or s_ms > merged_cand[-1][1] + 2500:
            merged_cand.append((s_ms, e_ms))
        else:
            merged_cand[-1] = (merged_cand[-1][0], max(merged_cand[-1][1], e_ms))

    # Pass 1: Coarse rep-cycle discovery across candidate motion windows (2.0 Hz / 320px)
    coarse_blocks: list[tuple[int, int, str, float]] = []
    total_pose_frames = 0
    for c_start_ms, c_end_ms in merged_cand:
        decoded = decode_tape_window_frames(
            segs,
            cam_cfg,
            c_start_ms,
            c_end_ms,
            sample_hz=scan_hz,
            use_defish=False,
            transform_fn=tfn,
        )
        if len(decoded) < 6:
            continue
        t_base_ms = decoded[0][0]
        frames_t = [((ms - t_base_ms) / 1000.0, fr) for ms, fr in decoded]
        total_pose_frames += len(frames_t)
        pose_frames = extract_pose_frames(frames_t, imgsz=imgsz, model_path=model_path)
        grays = _prep_gray_frames(frames_t)
        blocks = detect_lift_blocks_from_pose(
            pose_frames,
            clip_dur_sec=(decoded[-1][0] - t_base_ms) / 1000.0 + 0.5,
            pre_pad_sec=pre_pad_sec,
            post_pad_sec=post_pad_sec,
            min_block_sec=5.0,
            multi_block=True,
            frames_gray=grays,
        )
        for blk in blocks:
            b_start_ms = t_base_ms + int(round(blk["startSec"] * 1000.0))
            b_end_ms = t_base_ms + int(round(blk["endSec"] * 1000.0))
            coarse_blocks.append((b_start_ms, b_end_ms, str(blk["posture"]), float(blk["peakScore"])))

    # Merge coarse overlaps (including short breathing pauses <= 6s) before Pass 2 fine refinement
    coarse_blocks.sort(key=lambda x: x[0])
    merged_coarse: list[tuple[int, int, str, float]] = []
    for s_ms, e_ms, pos, sc in coarse_blocks:
        if not merged_coarse or s_ms > merged_coarse[-1][1] + 6000:
            merged_coarse.append((s_ms, e_ms, pos, sc))
        else:
            ps, pe, ppos, psc = merged_coarse[-1]
            merged_coarse[-1] = (ps, max(pe, e_ms), ppos, max(psc, sc))

    # Pass 2: 2.5 Hz / 480px fine confirmation + tight unrack-to-rack +/- 1.0s snapping
    all_blocks: list[dict[str, Any]] = []
    for c_s, c_e, _c_pos, _c_sc in merged_coarse:
        w0 = max(int(segs[0].start_ms), c_s - 10000)
        w1 = min(int(segs[-1].end_ms), c_e + 8000)
        decoded = decode_tape_window_frames(
            segs,
            cam_cfg,
            w0,
            w1,
            sample_hz=2.5,
            use_defish=False,
            transform_fn=tfn,
        )
        if len(decoded) < 8:
            continue
        t_base_ms = decoded[0][0]
        frames_t = [((ms - t_base_ms) / 1000.0, fr) for ms, fr in decoded]
        total_pose_frames += len(frames_t)
        pose_frames = extract_pose_frames(frames_t, imgsz=480, model_path=model_path)
        grays = _prep_gray_frames(frames_t)
        fine = detect_lift_blocks_from_pose(
            pose_frames,
            clip_dur_sec=(decoded[-1][0] - t_base_ms) / 1000.0 + 0.5,
            pre_pad_sec=pre_pad_sec,
            post_pad_sec=post_pad_sec,
            min_block_sec=7.0,
            multi_block=False,
            frames_gray=grays,
        )
        if not fine:
            continue
        best = fine[0]
        b_start_ms = t_base_ms + int(round(best["startSec"] * 1000.0))
        b_end_ms = t_base_ms + int(round(best["endSec"] * 1000.0))
        all_blocks.append({
            "camera": canon,
            "startMs": b_start_ms,
            "endMs": b_end_ms,
            "durationSec": max(1, int(round((b_end_ms - b_start_ms) / 1000.0))),
            "posture": best["posture"],
            "channel": best.get("channel", ""),
            "repCount": best.get("repCount", 0.0),
            "peakScore": best["peakScore"],
        })

    all_blocks.sort(key=lambda x: x["startMs"])
    dedup_blocks: list[dict[str, Any]] = []
    for blk in all_blocks:
        if not dedup_blocks or blk["startMs"] > dedup_blocks[-1]["endMs"] + 2000:
            dedup_blocks.append(blk)
        else:
            prev = dedup_blocks[-1]
            prev["endMs"] = max(prev["endMs"], blk["endMs"])
            prev["durationSec"] = max(1, int(round((prev["endMs"] - prev["startMs"]) / 1000.0)))
            prev["peakScore"] = max(prev["peakScore"], blk["peakScore"])

    return {
        "ok": True,
        "camera": canon,
        "sessionId": session_id,
        "candidateWindows": len(merged_cand),
        "poseFrames": total_pose_frames,
        "blocks": dedup_blocks,
        "elapsedSec": round(time.perf_counter() - t0, 2),
    }
