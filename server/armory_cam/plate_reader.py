"""Fixed-cam weight & stack reader with read-only mismatch alert support.

Stations:
- ``cable_stack`` (Rack Cam right-side stack — LIVE alerting enabled):
  Measures resting-stack height above the bright silver floor base bar so camera bumps
  of +-10 px cancel out cleanly. Rejects occluded frames (legs, shirts, STEELBODY bench)
  instead of guessing.
- ``rack_barbell`` / ``smith_bar`` (shadow mode — ``notify=False`` until color-coded):
  Five independent unpainted benchmarks (pixel matching, unwarped 1D arc, DINOv2-Small,
  ConvNeXt-Tiny, blind gemini-pro-latest on razor-sharp bar-aligned close-ups) topped out
  at 35-68% exact day-held-out (and 0-22% on matte-black Smith 5 vs 10 lb plates).
  Never fires false-alarm notifications on unpainted barbell/Smith clips yet.
"""

from __future__ import annotations

import math
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any

import cv2
import numpy as np

# Rack Cam cable stack calibration (904x980 crop, x=784..896, y=380..772).
# Anchor points measured from left stack corner above the bright silver floor base bar:
#   40 lb -> 118.0 px  (8.0 px/plate near top)
#   50 lb -> 110.0 px
#   80 lb ->  86.0 px  (8.0 px/plate)
#  130 lb ->  55.0 px  (6.2 px/plate)
#  140 lb ->  49.0 px  (6.0 px/plate near bottom — perspective taper!)
CABLE_CAL_POINTS: tuple[tuple[float, float], ...] = (
    (120.0, 40.0),
    (111.0, 50.0),
    (85.0, 80.0),
    (67.0, 120.0),
    (61.0, 130.0),
    (55.0, 140.0),
)
CABLE_MIN_LB = 10.0
CABLE_MAX_LB = 200.0
CABLE_STACK_MIN_CONF = 0.92
MISMATCH_MIN_DELTA_LB = 10.0

_CABLE_EX_KEYS = (
    "lat pulldown",
    "lat-pulldown",
    "seated cable row",
    "seated-cable-row",
    "cable triceps pushdown",
    "cable-triceps-pushdown",
    "triceps pushdown",
    "triceps isometric hold",
    "triceps-isometric-hold",
    "cable crunch",
    "cable-crunch",
    "cable curl",
    "cable-curl",
    "cable lateral",
    "cable-lateral",
    "straight bar pushdown",
    "straight-bar-pushdown",
    "overhead cable triceps",
    "face pull",
    "face-pull",
)
_BARBELL_EX_KEYS = (
    "barbell bench",
    "barbell-bench",
    "paused bench",
    "paused-bench",
    "incline barbell",
    "close grip bench",
    "close-grip-bench",
    "low bar squat",
    "low-bar-squat",
    "barbell back squat",
    "barbell-back-squat",
    "paused squat",
    "front squat",
    "deadlift",
    "barbell row",
    "pendlay row",
    "overhead press",
)
_SMITH_EX_KEYS = (
    "smith machine",
    "smith-machine",
    "standing calf raise",
    "standing-calf-raise",
)

# Static never-read green 2.5 lb plate polygons (reference pixels for 904x980 Rack, 870x1124 Smith).
RACK_GREEN_EXCLUDE_RECTS: tuple[tuple[int, int, int, int], ...] = (
    (22, 596, 82, 654),    # left wall peg 2.5 lb plate
    (502, 564, 532, 604),  # right wall peg 2.5 lb plate behind right upright
)
SMITH_GREEN_EXCLUDE_RECTS: tuple[tuple[int, int, int, int], ...] = (
    (88, 382, 118, 410),   # left mirror reflection of wall green 2.5 lb plate
)


def _resolve_ffmpeg_bin() -> str | None:
    env_bin = os.environ.get("ARMORY_CAM_FFMPEG", "").strip()
    if env_bin and Path(env_bin).is_file():
        return env_bin
    for cand in (
        r"C:\Users\davef\Tools\ffmpeg\bin\ffmpeg.exe",
        str(Path.home() / "Tools" / "ffmpeg" / "bin" / "ffmpeg.exe"),
    ):
        if Path(cand).is_file():
            return cand
    return shutil.which("ffmpeg")


def classify_station_for_weight(ex_id: str = "", ex_name: str = "", camera: str = "") -> str | None:
    """Map `(exercise, camera)` to `'cable_stack' | 'rack_barbell' | 'smith_bar' | None`."""
    hay = f"{ex_id} {ex_name}".lower()
    cam = (camera or "").strip().lower()
    if cam == "rack cam":
        if any(k in hay for k in _CABLE_EX_KEYS):
            return "cable_stack"
        if "romanian" not in hay and "smith" not in hay and any(k in hay for k in _BARBELL_EX_KEYS):
            return "rack_barbell"
    elif cam == "smith cam":
        if any(k in hay for k in _SMITH_EX_KEYS):
            return "smith_bar"
    return None


def cable_stack_h_to_lb(stack_h_px: float) -> float:
    """Convert base-referenced resting-stack height (px above silver base) to nearest 10 lb."""
    h = float(stack_h_px)
    pts = sorted(CABLE_CAL_POINTS, key=lambda p: p[0])  # ascending H -> descending lb
    if h <= pts[0][0]:
        # Extrapolate downward (6.0 px per 10 lb near bottom)
        raw = pts[0][1] + (pts[0][0] - h) * (10.0 / 6.0)
    elif h >= pts[-1][0]:
        # Extrapolate upward (8.0 px per 10 lb near top)
        raw = pts[-1][1] - (h - pts[-1][0]) * (10.0 / 8.0)
    else:
        raw = pts[0][1]
        for (h0, w0), (h1, w1) in zip(pts[:-1], pts[1:]):
            if h0 <= h <= h1:
                t = (h - h0) / max(1e-6, h1 - h0)
                raw = w0 + t * (w1 - w0)
                break
    snapped = round(raw / 10.0) * 10.0
    return float(max(CABLE_MIN_LB, min(CABLE_MAX_LB, snapped)))


def _decode_crop_frames(
    video_path: Path,
    crop_box: tuple[int, int, int, int],
    *,
    fps_sample: float = 1.5,
    max_frames: int = 45,
) -> list[np.ndarray]:
    """Decode cropped BGR frames using FFmpeg NVDEC (CPU fallback)."""
    ffmpeg_bin = _resolve_ffmpeg_bin()
    if not ffmpeg_bin or not video_path.is_file():
        return []
    x1, y1, x2, y2 = crop_box
    cw, ch = x2 - x1, y2 - y1
    vf = f"fps={fps_sample},crop={cw}:{ch}:{x1}:{y1}"
    fb = cw * ch * 3
    for hw in (["-hwaccel", "cuda"], []):
        cmd = [
            ffmpeg_bin,
            "-hide_banner",
            "-loglevel",
            "error",
            *hw,
            "-i",
            str(video_path),
            "-vf",
            vf,
            "-frames:v",
            str(max_frames),
            "-f",
            "rawvideo",
            "-pix_fmt",
            "bgr24",
            "pipe:1",
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=20, check=False)
            if proc.returncode == 0 and len(proc.stdout) >= fb:
                n = len(proc.stdout) // fb
                arr = np.frombuffer(proc.stdout[: n * fb], dtype=np.uint8)
                return [arr[i * fb : (i + 1) * fb].reshape((ch, cw, 3)).copy() for i in range(n)]
        except Exception:
            pass
    return []


def _probe_video_wh(video_path: Path) -> tuple[int, int] | None:
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return None
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    cap.release()
    if w <= 0 or h <= 0:
        return None
    return (w, h)


def read_cable_stack_from_frames(frames: list[np.ndarray]) -> dict[str, Any]:
    """Measure Rack Cam cable stack resting height relative to the silver floor base bar.

    Expects BGR frames cropped to `(784, 380, 896, 772)` (112x392) from a 904x980 Rack Cam clip.
    """
    if len(frames) < 4:
        return {"status": "bad_decode", "station": "cable_stack", "framesUsed": len(frames)}

    valid_aligned: list[np.ndarray] = []
    valid_bgr: list[np.ndarray] = []
    base_ys: list[int] = []
    for f in frames:
        if f.shape[0] < 385 or f.shape[1] < 72:
            continue
        g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY).astype(np.float32)
        hsv = cv2.cvtColor(f, cv2.COLOR_BGR2HSV)
        # Silver floor base strip on left corner (x=26..42, y=342..382 -> global y=722..762)
        strip = np.median(g[340:382, 26:42], axis=1)
        if float(np.max(strip)) < 88.0:
            continue
        by = 340 + int(np.argmax(strip))
        if by < 30 or by > 380:
            continue
        # Bottom iron plates immediately above base must be dark & textured (rejects STEELBODY bench / floor)
        above = float(np.median(g[max(0, by - 26) : by - 5, 26:58]))
        mid_std = float(np.std(g[max(0, by - 160) : by - 20, 26:58]))
        if above >= 65.0 or mid_std <= 6.0:
            continue
        # Reject skin / colored shirt / bright fabric covering left edge corner (x=22..44, y=by-145..by-12)
        left_hsv = hsv[max(0, by - 145) : max(1, by - 12), 22:44]
        skin_frac = float(np.mean((left_hsv[..., 1] > 55) & (left_hsv[..., 2] > 80)))
        if skin_frac > 0.14:
            continue
        # Reject grey/white pants or torso blocking the left corner across tall vertical band
        left_g = g[max(0, by - 145) : max(1, by - 12), 20:34]
        # Clean stack frame has dark plates at the bottom left corner; pants/shirt push left-lower p50 high
        lower_left_g = g[max(0, by - 65) : max(1, by - 8), 20:34]
        if float(np.percentile(left_g, 50)) > 110.0 or float(np.percentile(lower_left_g, 60)) > 92.0:
            continue
        # Align vertically so silver floor base bar always lands at row 360
        dy = 360 - by
        out_g = np.zeros_like(g)
        out_b = np.zeros_like(f)
        s1, s2 = max(0, -dy), min(g.shape[0], g.shape[0] - dy)
        d1, d2 = max(0, dy), min(g.shape[0], g.shape[0] + dy)
        out_g[d1:d2] = g[s1:s2]
        out_b[d1:d2] = f[s1:s2]
        valid_aligned.append(out_g)
        valid_bgr.append(out_b)
        base_ys.append(by)

    if len(valid_aligned) < 4:
        return {"status": "occluded", "station": "cable_stack", "framesUsed": len(valid_aligned)}

    base_med = float(np.median(base_ys))
    keep_g = [g for g, by in zip(valid_aligned, base_ys) if abs(by - base_med) <= 3.0]
    if len(keep_g) < 4:
        return {"status": "occluded", "station": "cable_stack", "framesUsed": len(keep_g)}

    arr = np.stack(keep_g, axis=0)
    # Left front edge of stack (x=26..42) avoids the dark mural tree painted behind right side
    left_strip = np.median(arr[:, :, 26:42], axis=2)
    p90_l = np.percentile(left_strip, 90, axis=0)
    p10_l = np.percentile(left_strip, 10, axis=0)
    rng_l = p90_l - p10_l

    # If the bottom resting plates themselves swung wildly (> 26), a person walked in front of the stack
    if float(np.median(rng_l[336:356])) > 26.0:
        return {"status": "occluded", "station": "cable_stack", "framesUsed": len(keep_g)}

    # Walk UP from silver floor base (row 354) to full-stack top (row 205) for open mural gap
    # Threshold 80 catches the dimmer lower half of small lifted gaps (Iso Hold / partial ROM) cleanly.
    open_sig = (p90_l > 80.0) & (rng_l > 22.0)
    rest_top: int | None = None
    run = 0
    for y in range(354, 200, -1):
        if open_sig[y]:
            run += 1
            if run >= 3:
                rest_top = y + 3
                break
        else:
            run = 0

    if rest_top is None:
        return {"status": "no_gap", "station": "cable_stack", "framesUsed": len(keep_g)}

    stack_h = 360.0 - float(rest_top)
    if stack_h > 142.0 or stack_h < 18.0:
        return {
            "status": "no_motion" if stack_h > 142.0 else "occluded",
            "station": "cable_stack",
            "stackH": round(stack_h, 1),
            "framesUsed": len(keep_g),
        }

    # Check open-gap cleanliness (high fraction of frames showing gap, clean dark block right underneath)
    gap_brightness = float(np.max(p90_l[max(0, rest_top - 16) : rest_top]))
    under_med = float(np.median(p10_l[rest_top + 2 : min(355, rest_top + 18)]))
    if under_med >= 68.0 or gap_brightness < 92.0:
        return {
            "status": "occluded",
            "station": "cable_stack",
            "stackH": round(stack_h, 1),
            "framesUsed": len(keep_g),
        }

    detected_lb = cable_stack_h_to_lb(stack_h)
    # Also compute exact raw interpolated weight for margin-based confidence scoring
    pts = sorted(CABLE_CAL_POINTS, key=lambda p: p[0])
    if stack_h <= pts[0][0]:
        raw_lb = pts[0][1] + (pts[0][0] - stack_h) * (10.0 / 6.0)
    elif stack_h >= pts[-1][0]:
        raw_lb = pts[-1][1] - (stack_h - pts[-1][0]) * (10.0 / 8.0)
    else:
        raw_lb = detected_lb
        for (h0, w0), (h1, w1) in zip(pts[:-1], pts[1:]):
            if h0 <= stack_h <= h1:
                raw_lb = w0 + ((stack_h - h0) / max(1e-6, h1 - h0)) * (w1 - w0)
                break
    # Confidence: 0.96 when cleanly centered on a 10 lb plate & well-supported by clean frames
    dist_from_snap = abs(raw_lb - detected_lb)
    conf = 0.96 if dist_from_snap <= 3.0 else (0.88 if dist_from_snap <= 4.2 else 0.72)
    if len(keep_g) < 6:
        conf = min(conf, 0.78)
    # Low stacks where back/hips may cross slightly (stack_h < 42 -> >150 lb) carry higher caution
    if stack_h < 42.0:
        conf = min(conf, 0.75)

    return {
        "status": "ok",
        "station": "cable_stack",
        "detectedLb": int(round(detected_lb)),
        "rawLb": round(float(raw_lb), 1),
        "confidence": round(conf, 2),
        "stackH": round(stack_h, 1),
        "baseY": round(base_med + 380.0, 1),
        "framesUsed": len(keep_g),
    }


def read_cable_stack_weight(video_path: str | Path) -> dict[str, Any]:
    p = Path(video_path)
    wh = _probe_video_wh(p)
    if wh != (904, 980):
        return {"status": "unsupported_res", "station": "cable_stack", "wh": list(wh) if wh else None}
    frames = _decode_crop_frames(p, (784, 380, 896, 772), fps_sample=1.5, max_frames=45)
    return read_cable_stack_from_frames(frames)


def should_notify_weight_mismatch(
    weight_check: dict[str, Any] | None,
    logged_lb: float | None,
    *,
    enable_barbell_alerts: bool = False,
    min_delta_lb: float = MISMATCH_MIN_DELTA_LB,
    min_conf: float = CABLE_STACK_MIN_CONF,
) -> tuple[bool, float | None]:
    """Return `(should_send, delta_lb)` enforcing strict read-only no-spam gating."""
    if not isinstance(weight_check, dict) or weight_check.get("status") != "ok":
        return (False, None)
    if logged_lb is None or not math.isfinite(float(logged_lb)) or float(logged_lb) <= 0:
        return (False, None)
    station = str(weight_check.get("station") or "")
    if station != "cable_stack" and not enable_barbell_alerts:
        return (False, None)
    det = weight_check.get("detectedLb")
    conf = float(weight_check.get("confidence") or 0.0)
    if not isinstance(det, (int, float)) or conf < min_conf:
        return (False, None)
    delta = float(det) - float(logged_lb)
    if abs(delta) < min_delta_lb:
        return (False, round(delta, 1))
    return (True, round(delta, 1))


def evaluate_clip_weight(
    video_path: str | Path,
    *,
    ex_id: str = "",
    ex_name: str = "",
    camera: str = "",
    logged_lb: float | None = None,
    enable_barbell_alerts: bool = False,
) -> dict[str, Any] | None:
    """Run weight check for one saved clip and return sidecar `weightCheck` dict."""
    station = classify_station_for_weight(ex_id=ex_id, ex_name=ex_name, camera=camera)
    if station is None:
        return None
    if station == "cable_stack":
        res = read_cable_stack_weight(video_path)
    else:
        # Unpainted barbell/Smith stays shadow-only until color tape/paint + bar_tracker prep land.
        return {
            "status": "shadow_needs_color",
            "station": station,
            "camera": camera,
            "loggedLb": round(float(logged_lb), 1) if logged_lb else None,
            "shouldNotify": False,
        }

    should_notify, delta = should_notify_weight_mismatch(
        res,
        logged_lb,
        enable_barbell_alerts=enable_barbell_alerts,
    )
    return {
        **res,
        "camera": camera,
        "loggedLb": round(float(logged_lb), 1) if logged_lb else None,
        "deltaLb": delta,
        "shouldNotify": should_notify,
    }
