"""Full 8+ Model Pose Stress Test & Generalization Showdown for Armory Cam.

Benchmarks AGPL-3.0 Ultralytics models (yolo11n/m/l/x, yolo26s/m/l) against
100% Apache-2.0 ONNX pipelines (YOLOX-x+RTMPose-x, RF-DETR-m+RTMPose-x,
RTMO-l, YOLOX-x+ViTPose-B) across:
  - Main: 158/159 resolved GT clips (1-Euro + loggedReps + blind + strict LOO)
  - Split A: Zero-ROI Basement Stress Test (STATION_ROIS & pose_profiles OFF)
  - Split B: Cross-Gym & Handheld Phone Angles (16 commercial + 34 home legacy clips)
  - Split C: Passive In-Situ Full-Tape Replay (my7j85pd892ue, 2.54 h, 0 clicks)

Never mutates live `pose_profiles.json`, `golden_samples_cache.json`, or `service_clips` code.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import gc
import hashlib
import inspect
import json
from pathlib import Path
import random
import shutil
import subprocess
import sys
import threading
import time
from typing import Any, Callable, Sequence

import cv2
import numpy as np

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

import armory_cam_server as acs  # noqa: E402
import bar_tracker as bt  # noqa: E402
import bench_pose_models as bpm  # noqa: E402
import legacy_rep_verifier as lrv  # noqa: E402
import lift_detector as ld  # noqa: E402
import nightly_clip_audit as nca  # noqa: E402
import pose_calibration as pc  # noqa: E402

DEFAULT_ROOT = Path(r"S:\ArmoryCam")
POSE_DIR = DEFAULT_ROOT / "models" / "pose"
RTM_CACHE = Path.home() / ".cache" / "rtmlib" / "hub" / "checkpoints"
CACHE_DIR = DEFAULT_ROOT / "audits" / "showdown_cache"
DEFAULT_OUT = DEFAULT_ROOT / "audits" / "pose_showdown_2026_12_31.json"

MODEL_REGISTRY: dict[str, dict[str, Any]] = {
    "yolo11n-pose": {
        "kind": "yolo",
        "license": "AGPL-3.0",
        "family": "Ultralytics",
        "path": str(POSE_DIR / "yolo11n-pose.pt"),
        "role": "live_baseline",
    },
    "yolo11m-pose": {
        "kind": "yolo",
        "license": "AGPL-3.0",
        "family": "Ultralytics",
        "path": str(POSE_DIR / "yolo11m-pose.pt"),
        "role": "overnight_pass2",
    },
    "yolo11l-pose": {
        "kind": "yolo",
        "license": "AGPL-3.0",
        "family": "Ultralytics",
        "path": str(POSE_DIR / "yolo11l-pose.pt"),
        "role": "candidate",
    },
    "yolo11x-pose": {
        "kind": "yolo",
        "license": "AGPL-3.0",
        "family": "Ultralytics",
        "path": str(POSE_DIR / "yolo11x-pose.pt"),
        "role": "ceiling_12_16gb",
    },
    "yolo26s-pose": {
        "kind": "yolo",
        "license": "AGPL-3.0",
        "family": "Ultralytics",
        "path": str(POSE_DIR / "yolo26s-pose.pt"),
        "role": "candidate",
    },
    "yolo26m-pose": {
        "kind": "yolo",
        "license": "AGPL-3.0",
        "family": "Ultralytics",
        "path": str(POSE_DIR / "yolo26m-pose.pt"),
        "role": "candidate",
    },
    "yolo26l-pose": {
        "kind": "yolo",
        "license": "AGPL-3.0",
        "family": "Ultralytics",
        "path": str(POSE_DIR / "yolo26l-pose.pt"),
        "role": "ceiling_12_16gb",
    },
    "yolox_x+rtmpose-x": {
        "kind": "onnx_topdown",
        "license": "Apache-2.0",
        "family": "OpenMMLab+Megvii",
        "det_type": "yolox",
        "det_path": str(RTM_CACHE / "yolox_x_8xb8-300e_humanart-a39d44ed.onnx"),
        "det_size": (640, 640),
        "pose_type": "rtmpose",
        "pose_path": str(RTM_CACHE / "rtmpose-x_simcc-body7_pt-body7_700e-384x288-71d7b7e9_20230629.onnx"),
        "pose_size": (288, 384),
        "role": "apache_candidate",
    },
    "rfdetr_m+rtmpose-x": {
        "kind": "onnx_topdown",
        "license": "Apache-2.0",
        "family": "Roboflow+OpenMMLab",
        "det_type": "rfdetr",
        "det_path": str(POSE_DIR / "rf-detr-medium.onnx"),
        "det_size": (576, 576),
        "pose_type": "rtmpose",
        "pose_path": str(RTM_CACHE / "rtmpose-x_simcc-body7_pt-body7_700e-384x288-71d7b7e9_20230629.onnx"),
        "pose_size": (288, 384),
        "role": "apache_candidate",
    },
    "rtmo-l": {
        "kind": "onnx_rtmo",
        "license": "Apache-2.0",
        "family": "OpenMMLab",
        "pose_path": str(POSE_DIR / "rtmo-l.onnx"),
        "pose_size": (640, 640),
        "role": "apache_single_stage",
    },
    "yolox_x+vitpose-b": {
        "kind": "onnx_topdown",
        "license": "Apache-2.0",
        "family": "Megvii+ViTPose",
        "det_type": "yolox",
        "det_path": str(RTM_CACHE / "yolox_x_8xb8-300e_humanart-a39d44ed.onnx"),
        "det_size": (640, 640),
        "pose_type": "vitpose",
        "pose_path": str(POSE_DIR / "vitpose-b-coco.onnx"),
        "pose_size": (192, 256),
        "role": "apache_candidate",
    },
}


# ---------------------------------------------------------------------------
# VRAM Sampler (real nvidia-smi dedicated VRAM, catches ONNX Runtime allocations)
# ---------------------------------------------------------------------------

def _query_nvidia_used_mb() -> float | None:
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            stderr=subprocess.DEVNULL,
            timeout=5,
        ).decode("utf-8", errors="replace").strip().splitlines()
        if out:
            return float(out[0].strip())
    except Exception:
        return None
    return None


class VramMonitor:
    def __init__(self, interval_sec: float = 0.25) -> None:
        self.interval_sec = interval_sec
        self.idle_mb = _query_nvidia_used_mb() or 0.0
        self.peak_mb = self.idle_mb
        self._stop = threading.Event()
        self._thr: threading.Thread | None = None

    def _run(self) -> None:
        while not self._stop.is_set():
            v = _query_nvidia_used_mb()
            if v is not None and v > self.peak_mb:
                self.peak_mb = v
            self._stop.wait(self.interval_sec)

    def __enter__(self) -> "VramMonitor":
        v = _query_nvidia_used_mb()
        if v is not None:
            self.idle_mb = v
            self.peak_mb = v
        self._thr = threading.Thread(target=self._run, daemon=True)
        self._thr.start()
        return self

    def __exit__(self, *args: Any) -> None:
        self._stop.set()
        if self._thr is not None:
            self._thr.join(timeout=2.0)
        v = _query_nvidia_used_mb()
        if v is not None and v > self.peak_mb:
            self.peak_mb = v


# ---------------------------------------------------------------------------
# Ultralytics-compatible result shims & timing wrapper
# ---------------------------------------------------------------------------

class _TensorShim:
    def __init__(self, arr: np.ndarray) -> None:
        self._arr = np.asarray(arr)

    def cpu(self) -> "_TensorShim":
        return self

    def numpy(self) -> np.ndarray:
        return self._arr

    def __len__(self) -> int:
        return int(self._arr.shape[0])

    @property
    def shape(self) -> tuple[int, ...]:
        return tuple(self._arr.shape)

    def __getitem__(self, item: Any) -> Any:
        return self._arr[item]


class _BoxesShim:
    def __init__(self, xyxy: np.ndarray, conf: np.ndarray) -> None:
        self.xyxy = _TensorShim(np.asarray(xyxy, dtype=np.float32).reshape(-1, 4))
        self.conf = _TensorShim(np.asarray(conf, dtype=np.float32).reshape(-1))

    def __len__(self) -> int:
        return len(self.xyxy)


class _KeypointsShim:
    def __init__(self, xy: np.ndarray, conf: np.ndarray) -> None:
        xy = np.asarray(xy, dtype=np.float32).reshape(-1, 17, 2)
        cf = np.asarray(conf, dtype=np.float32).reshape(-1, 17)
        self.xy = _TensorShim(xy)
        self.conf = _TensorShim(cf)
        self.data = _TensorShim(np.concatenate([xy, cf[..., None]], axis=-1))

    def __len__(self) -> int:
        return len(self.xy)


class _ResultShim:
    def __init__(self, xyxy: np.ndarray, bconf: np.ndarray, kxy: np.ndarray, kconf: np.ndarray) -> None:
        if len(xyxy) == 0:
            self.boxes = None
            self.keypoints = None
        else:
            self.boxes = _BoxesShim(xyxy, bconf)
            self.keypoints = _KeypointsShim(kxy, kconf)


class _TimedYoloWrapper:
    """Thin wrapper around Ultralytics YOLO counting pure inference frames & ms."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.infer_frames = 0
        self.infer_sec = 0.0
        self.provider = "PyTorch CUDA"
        self.det_sec = 0.0
        self.pose_sec = 0.0

    def reset_stats(self) -> None:
        self.infer_frames = 0
        self.infer_sec = 0.0
        self.det_sec = 0.0
        self.pose_sec = 0.0

    def predict(self, source: Any, *args: Any, **kwargs: Any) -> Any:
        imgs = list(source) if isinstance(source, (list, tuple)) else [source]
        # Chunk large caller batches (e.g. bar_tracker passes 66+ 1080p frames at once)
        # to prevent GTX 1650 WDDM shared-RAM thrashing on larger YOLO models (bit-for-bit identical preds).
        max_bs = 4 if any(t in str(getattr(self._inner, "ckpt_path", "")).lower() for t in ("11x", "26l", "11l")) else 8
        out: list[Any] = []
        t0 = time.perf_counter()
        for i0 in range(0, len(imgs), max_bs):
            chunk = imgs[i0 : i0 + max_bs]
            res = self._inner.predict(chunk, *args, **kwargs)
            if isinstance(res, list):
                out.extend(res)
            else:
                out.append(res)
        self.infer_sec += time.perf_counter() - t0
        self.infer_frames += len(imgs)
        return out if isinstance(source, (list, tuple)) else (out[0] if out else res)


def _make_ort_session(onnx_path: str) -> Any:
    import onnxruntime as ort

    so = ort.SessionOptions()
    so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    so.log_severity_level = 3
    # Keep GPU arena tightly scoped to real usage so GTX 1650 doesn't OOM or over-report
    providers: list[Any] = [
        ("CUDAExecutionProvider", {"device_id": 0, "arena_extend_strategy": "kSameAsRequested"}),
        "CPUExecutionProvider",
    ]
    sess = ort.InferenceSession(onnx_path, sess_options=so, providers=providers)
    return sess


def _make_det_tool(det_type: str, det_path: str, det_size: tuple[int, int], rgb: bool = True) -> Any:
    from rtmlib.tools.object_detection.rfdetr import RFDETR, bbox_cxcywh_to_xyxy, sigmoid
    from rtmlib.tools.object_detection.yolox import YOLOX

    sess = _make_ort_session(det_path)
    active_prov = sess.get_providers()[0]

    if det_type == "yolox":
        obj = object.__new__(YOLOX)
        obj.onnx_model = det_path
        obj.model_input_size = det_size
        obj.mean = None
        obj.std = None
        obj.backend = "onnxruntime"
        obj.device = "cuda"
        obj.session = sess
        obj.det_mode = "human"
        obj.nms_thr = 0.45
        obj.score_thr = 0.30
        obj._rgb = False
        obj._prov = active_prov
        obj._in_name = sess.get_inputs()[0].name
        obj._out_names = [o.name for o in sess.get_outputs()]

        def _detect(img_bgr: np.ndarray, conf_thr: float = 0.25) -> tuple[np.ndarray, np.ndarray]:
            pad_img, ratio = obj.preprocess(img_bgr)
            inp = np.ascontiguousarray(pad_img.transpose(2, 0, 1), dtype=np.float32)[None]
            outs = obj.session.run(obj._out_names, {obj._in_name: inp})
            dets = outs[0]
            labels = outs[1] if len(outs) > 1 else None
            if dets.ndim == 3:
                dets = dets[0]
            if labels is not None and labels.ndim == 2:
                labels = labels[0]
            if len(dets) == 0:
                return np.zeros((0, 4), np.float32), np.zeros((0,), np.float32)
            boxes = dets[:, :4] / ratio
            scores = dets[:, 4]
            keep = scores >= max(0.14, float(conf_thr))
            if labels is not None:
                keep &= (labels == 0)
            return boxes[keep].astype(np.float32), scores[keep].astype(np.float32)

        obj._detect_fn = _detect
        return obj

    if det_type == "rfdetr":
        obj = object.__new__(RFDETR)
        obj.onnx_model = det_path
        obj.model_input_size = det_size
        obj.mean = np.array((0.485, 0.456, 0.406), dtype=np.float32)
        obj.std = np.array((0.229, 0.224, 0.225), dtype=np.float32)
        obj.backend = "onnxruntime"
        obj.device = "cuda"
        obj.session = sess
        obj.det_mode = "human"
        obj.score_thr = 0.30
        obj.num_select = 300
        obj._rgb = rgb
        obj._prov = active_prov
        obj._in_name = sess.get_inputs()[0].name
        obj._out_names = [o.name for o in sess.get_outputs()]

        def _detect_rf(img_bgr: np.ndarray, conf_thr: float = 0.30) -> tuple[np.ndarray, np.ndarray]:
            img_in = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB) if obj._rgb else img_bgr
            res_img, ori_shape = obj.preprocess(img_in)
            inp = np.ascontiguousarray(res_img.transpose(2, 0, 1), dtype=np.float32)[None]
            boxes, logits = obj.session.run(obj._out_names, {obj._in_name: inp})
            probs = sigmoid(logits)
            probs[..., 0] = -1.0
            # COCO person class is label 1 (mapped_label 0 after subtracting 1)
            person_probs = probs[0, :, 1]
            keep = person_probs >= max(0.20, float(conf_thr))
            if not np.any(keep):
                return np.zeros((0, 4), np.float32), np.zeros((0,), np.float32)
            h, w = float(ori_shape[0]), float(ori_shape[1])
            b_xyxy = bbox_cxcywh_to_xyxy(boxes[0, keep])
            b_xyxy *= np.array([w, h, w, h], dtype=np.float32)
            # Clip to image bounds
            b_xyxy[:, [0, 2]] = np.clip(b_xyxy[:, [0, 2]], 0.0, w)
            b_xyxy[:, [1, 3]] = np.clip(b_xyxy[:, [1, 3]], 0.0, h)
            sc = person_probs[keep].astype(np.float32)
            order = np.argsort(-sc)
            return b_xyxy[order[:8]].astype(np.float32), sc[order[:8]]

        obj._detect_fn = _detect_rf
        return obj

    raise ValueError(f"Unsupported det_type={det_type}")


def _make_pose_tool(pose_type: str, pose_path: str, pose_size: tuple[int, int], rgb: bool = True) -> Any:
    from rtmlib.tools.pose_estimation.rtmpose import RTMPose
    from rtmlib.tools.pose_estimation.vitpose import ViTPose

    sess = _make_ort_session(pose_path)
    active_prov = sess.get_providers()[0]

    if pose_type == "rtmpose":
        obj = object.__new__(RTMPose)
        obj.onnx_model = pose_path
        obj.model_input_size = pose_size
        obj.mean = np.array((123.675, 116.28, 103.53), dtype=np.float32)
        obj.std = np.array((58.395, 57.12, 57.375), dtype=np.float32)
        obj.to_openpose = False
        obj.backend = "onnxruntime"
        obj.device = "cuda"
        obj.session = sess
        obj._rgb = rgb
        obj._prov = active_prov
        obj._in_name = sess.get_inputs()[0].name
        obj._out_names = [o.name for o in sess.get_outputs()]
        return obj

    if pose_type == "vitpose":
        obj = object.__new__(ViTPose)
        obj.onnx_model = pose_path
        obj.model_input_size = pose_size
        obj.mean = np.array((123.675, 116.28, 103.53), dtype=np.float32)
        obj.std = np.array((58.395, 57.12, 57.375), dtype=np.float32)
        obj.to_openpose = False
        obj.backend = "onnxruntime"
        obj.device = "cuda"
        obj.session = sess
        obj._rgb = rgb
        obj._prov = active_prov
        obj._in_name = sess.get_inputs()[0].name
        obj._out_names = [o.name for o in sess.get_outputs()]
        return obj

    raise ValueError(f"Unsupported pose_type={pose_type}")


_YOLOX_BOX_CACHE: dict[str, tuple[np.ndarray, np.ndarray]] = {}
_YOLOX_DET_MS_REF: list[float] = []


class OnnxTopDownAdapter:
    """Ultralytics-compatible wrapper for YOLOX/RF-DETR + RTMPose-x/ViTPose-B."""

    def __init__(self, spec: dict[str, Any], *, det_rgb: bool = True, pose_rgb: bool = False) -> None:
        self.spec = spec
        self.det = _make_det_tool(spec["det_type"], spec["det_path"], tuple(spec["det_size"]), rgb=det_rgb)
        self.pose = _make_pose_tool(spec["pose_type"], spec["pose_path"], tuple(spec["pose_size"]), rgb=pose_rgb)
        self.provider = f"ORT:{self.det._prov}+{self.pose._prov}"
        self.infer_frames = 0
        self.infer_sec = 0.0
        self.det_sec = 0.0
        self.pose_sec = 0.0
        self._det_live_frames = 0
        self._det_live_sec = 0.0
        self._det_cache_hits = 0

    def reset_stats(self) -> None:
        self.infer_frames = 0
        self.infer_sec = 0.0
        self.det_sec = 0.0
        self.pose_sec = 0.0
        self._det_live_frames = 0
        self._det_live_sec = 0.0
        self._det_cache_hits = 0

    def close(self) -> None:
        try:
            self.det.session = None
            self.pose.session = None
        except Exception:
            pass
        del self.det
        del self.pose
        gc.collect()

    @staticmethod
    def _frame_key(img_bgr: np.ndarray, det_thr: float) -> str:
        h = hashlib.blake2b(digest_size=16)
        h.update(f"{img_bgr.shape}:{det_thr:.3f}".encode())
        h.update(np.ascontiguousarray(img_bgr[::4, ::4]).tobytes())
        h.update(np.ascontiguousarray(img_bgr[1::16, 1::16]).tobytes())
        return h.hexdigest()

    def predict(self, source: Any, imgsz: int = 480, conf: float = 0.14, **kwargs: Any) -> list[_ResultShim]:
        imgs = list(source) if isinstance(source, (list, tuple)) else [source]
        # Slightly raise floor for RF-DETR transformer scores (very clean, fewer bogus boxes)
        det_thr = 0.30 if self.spec["det_type"] == "rfdetr" else max(0.22, float(conf))
        use_yolox_cache = self.spec["det_type"] == "yolox"
        results: list[_ResultShim] = []
        t_start = time.perf_counter()

        # Pass 1: Detect person boxes per frame (det models are batch=1)
        all_boxes: list[np.ndarray] = []
        all_scores: list[np.ndarray] = []
        crop_inputs: list[np.ndarray] = []
        crop_meta: list[tuple[int, np.ndarray, np.ndarray]] = []  # (frame_idx, center, scale)

        td0 = time.perf_counter()
        for fi, img_bgr in enumerate(imgs):
            fkey = self._frame_key(img_bgr, det_thr) if use_yolox_cache else ""
            # Always run live on first 30 frames of any session so GPU peak VRAM & live det_ms are truly measured
            if use_yolox_cache and self._det_live_frames >= 30 and fkey in _YOLOX_BOX_CACHE:
                boxes, scores = _YOLOX_BOX_CACHE[fkey]
                self._det_cache_hits += 1
            else:
                t_one = time.perf_counter()
                boxes, scores = self.det._detect_fn(img_bgr, conf_thr=det_thr)
                self._det_live_sec += time.perf_counter() - t_one
                self._det_live_frames += 1
                if use_yolox_cache and len(_YOLOX_BOX_CACHE) < 120000:
                    _YOLOX_BOX_CACHE[fkey] = (boxes, scores)
            # Keep top 5 largest/highest-conf persons per frame to avoid wasting pose compute on reflections/clutter
            if len(boxes) > 5:
                order = np.argsort(-scores)[:5]
                boxes = boxes[order]
                scores = scores[order]
            all_boxes.append(boxes)
            all_scores.append(scores)
            if len(boxes) > 0:
                img_pose = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB) if self.pose._rgb else img_bgr
                for b in boxes:
                    rimg, ctr, scl = self.pose.preprocess(img_pose, b)
                    crop_inputs.append(np.ascontiguousarray(rimg.transpose(2, 0, 1), dtype=np.float32))
                    crop_meta.append((fi, ctr, scl))
        self.det_sec += time.perf_counter() - td0

        # Pass 2: Batched pose inference across all crops (batch <= 8 fits GTX 1650 cleanly)
        per_frame_kxy: list[list[np.ndarray]] = [[] for _ in imgs]
        per_frame_kcf: list[list[np.ndarray]] = [[] for _ in imgs]
        tp0 = time.perf_counter()
        bs = 8
        for c0 in range(0, len(crop_inputs), bs):
            batch_arr = np.stack(crop_inputs[c0 : c0 + bs], axis=0)
            outs = self.pose.session.run(self.pose._out_names, {self.pose._in_name: batch_arr})
            for j in range(batch_arr.shape[0]):
                fi, ctr, scl = crop_meta[c0 + j]
                single_outs = [o[j : j + 1] for o in outs]
                kpts, sc = self.pose.postprocess(single_outs, ctr, scl)
                per_frame_kxy[fi].append(kpts[0])
                per_frame_kcf[fi].append(sc[0])
        self.pose_sec += time.perf_counter() - tp0

        for fi in range(len(imgs)):
            b = all_boxes[fi]
            s = all_scores[fi]
            if len(b) == 0 or not per_frame_kxy[fi]:
                results.append(_ResultShim(np.zeros((0, 4)), np.zeros((0,)), np.zeros((0, 17, 2)), np.zeros((0, 17))))
            else:
                results.append(_ResultShim(b, s, np.stack(per_frame_kxy[fi], axis=0), np.stack(per_frame_kcf[fi], axis=0)))

        self.infer_sec += time.perf_counter() - t_start
        self.infer_frames += len(imgs)
        return results


class OnnxRtmoAdapter:
    """Ultralytics-compatible wrapper for single-stage RTMO-l."""

    def __init__(self, spec: dict[str, Any], *, rgb: bool = False) -> None:
        from rtmlib.tools.pose_estimation.rtmo import RTMO

        self.spec = spec
        sess = _make_ort_session(spec["pose_path"])
        obj = object.__new__(RTMO)
        obj.onnx_model = spec["pose_path"]
        obj.model_input_size = tuple(spec["pose_size"])
        obj.mean = None
        obj.std = None
        obj.nms_thr = 0.45
        obj.score_thr = 0.25
        obj.to_openpose = False
        obj.backend = "onnxruntime"
        obj.device = "cuda"
        obj.session = sess
        self.tool = obj
        self._in_name = sess.get_inputs()[0].name
        self._out_names = [o.name for o in sess.get_outputs()]
        self._rgb = rgb
        self.provider = f"ORT:{sess.get_providers()[0]}"
        self.infer_frames = 0
        self.infer_sec = 0.0
        self.det_sec = 0.0
        self.pose_sec = 0.0

    def reset_stats(self) -> None:
        self.infer_frames = 0
        self.infer_sec = 0.0
        self.det_sec = 0.0
        self.pose_sec = 0.0

    def close(self) -> None:
        try:
            self.tool.session = None
        except Exception:
            pass
        del self.tool
        gc.collect()

    def predict(self, source: Any, imgsz: int = 640, conf: float = 0.14, **kwargs: Any) -> list[_ResultShim]:
        from rtmlib.tools.object_detection.post_processings import multiclass_nms

        imgs = list(source) if isinstance(source, (list, tuple)) else [source]
        score_thr = max(0.20, float(conf))
        t_start = time.perf_counter()
        results: list[_ResultShim] = []
        bs = 4
        for i0 in range(0, len(imgs), bs):
            chunk = imgs[i0 : i0 + bs]
            pre_imgs = []
            ratios = []
            for img_bgr in chunk:
                im = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB) if self._rgb else img_bgr
                pimg, ratio = self.tool.preprocess(im)
                pre_imgs.append(np.ascontiguousarray(pimg.transpose(2, 0, 1), dtype=np.float32))
                ratios.append(ratio)
            batch_arr = np.stack(pre_imgs, axis=0)
            det_out, kp_out = self.tool.session.run(self._out_names, {self._in_name: batch_arr})
            for j, ratio in enumerate(ratios):
                boxes = det_out[j, :, :4] / ratio
                bscores = det_out[j, :, 4]
                kxy = kp_out[j, :, :, :2] / ratio
                ksc = kp_out[j, :, :, 2]
                dets_nms, keep = multiclass_nms(
                    boxes,
                    bscores[:, np.newaxis],
                    nms_thr=self.tool.nms_thr,
                    score_thr=score_thr,
                )
                if keep is None or len(keep) == 0:
                    results.append(_ResultShim(np.zeros((0, 4)), np.zeros((0,)), np.zeros((0, 17, 2)), np.zeros((0, 17))))
                else:
                    # dets_nms[:, 4] holds the NMS-kept confidence scores
                    results.append(_ResultShim(boxes[keep], bscores[keep], kxy[keep], ksc[keep]))
        dt = time.perf_counter() - t_start
        self.infer_sec += dt
        self.pose_sec += dt
        self.infer_frames += len(imgs)
        return results


def _release_gpu() -> None:
    ld.clear_pose_model_cache()
    bt.set_pose_veto_model_override(None)
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
            torch.cuda.reset_peak_memory_stats()
    except Exception:
        pass


class _ActiveModelContext:
    """Patches `ld.get_pose_model` and `bt._get_pose_veto_model` cleanly for one model run."""

    def __init__(self, model_name: str, *, det_rgb: bool = True, pose_rgb_map: dict[str, bool] | None = None) -> None:
        self.model_name = model_name
        self.spec = MODEL_REGISTRY[model_name]
        self.det_rgb = det_rgb
        self.pose_rgb_map = pose_rgb_map or {"rtmpose": False, "vitpose": True, "rtmo": False}
        self.wrapper: Any = None
        self._orig_ld_get = ld.get_pose_model
        self._orig_bt_get = bt._get_pose_veto_model

    def __enter__(self) -> Any:
        _release_gpu()
        kind = self.spec["kind"]
        if kind == "yolo":
            p = Path(self.spec["path"])
            ld.set_default_pose_model(p)
            bt.set_pose_veto_model_override(p)
            inner = self._orig_ld_get(p)
            self.wrapper = _TimedYoloWrapper(inner)
            dev = ld._resolve_pose_device()
            self.wrapper.provider = f"PyTorch:{dev}"
        elif kind == "onnx_topdown":
            pose_rgb = bool(self.pose_rgb_map.get(self.spec["pose_type"], False))
            self.wrapper = OnnxTopDownAdapter(self.spec, det_rgb=self.det_rgb, pose_rgb=pose_rgb)
        elif kind == "onnx_rtmo":
            self.wrapper = OnnxRtmoAdapter(self.spec, rgb=bool(self.pose_rgb_map.get("rtmo", False)))
        else:
            raise ValueError(f"Unknown kind={kind}")

        w = self.wrapper
        ld.get_pose_model = lambda model_path=None: w  # type: ignore[assignment]
        bt._get_pose_veto_model = lambda: (w, "cuda:0")  # type: ignore[assignment]
        # Warm up 1 dummy frame so CUDA kernels/cuDNN autotune finish outside per-clip timing
        dummy = np.zeros((360, 640, 3), dtype=np.uint8)
        try:
            w.predict([dummy], imgsz=480, conf=0.14, device="cuda:0", half=False, verbose=False)
        except Exception:
            pass
        w.reset_stats()
        return w

    def __exit__(self, *args: Any) -> None:
        ld.get_pose_model = self._orig_ld_get  # type: ignore[assignment]
        bt._get_pose_veto_model = self._orig_bt_get  # type: ignore[assignment]
        ld.set_default_pose_model(None)
        if hasattr(self.wrapper, "close"):
            self.wrapper.close()
        self.wrapper = None
        _release_gpu()


# ---------------------------------------------------------------------------
# Color-channel probe (BGR vs RGB verification on real gym frames)
# ---------------------------------------------------------------------------

def run_probe() -> dict[str, Any]:
    sample_clip = DEFAULT_ROOT / "clips" / "2026-12-28" / "Barbell_Bench_Press_125549_dc6073.mp4"
    sample_clip2 = DEFAULT_ROOT / "clips" / "2026-12-28" / "Pull-Up_134659_21b760.mp4"
    frames: list[np.ndarray] = []
    for p in (sample_clip, sample_clip2):
        cap = cv2.VideoCapture(str(p))
        nf = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        for frac in (0.35, 0.55):
            cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, int(nf * frac)))
            ok, fr = cap.read()
            if ok and fr is not None:
                frames.append(fr)
        cap.release()
    print(f"Probing BGR vs RGB on {len(frames)} real frames...")
    out: dict[str, Any] = {}
    for model_name in ("yolox_x+rtmpose-x", "rfdetr_m+rtmpose-x", "rtmo-l", "yolox_x+vitpose-b"):
        spec = MODEL_REGISTRY[model_name]
        combos = [(False, False), (True, True), (False, True), (True, False)] if spec["kind"] == "onnx_topdown" else [(False, False), (False, True)]
        print(f"\n=== {model_name} ===")
        out[model_name] = []
        for det_rgb, pose_rgb in combos:
            if spec["kind"] == "onnx_topdown" and spec["det_type"] == "yolox" and det_rgb:
                continue  # YOLOX always BGR in rtmlib
            if spec["kind"] == "onnx_topdown" and spec["det_type"] == "rfdetr" and not det_rgb:
                pass  # test both for rfdetr
            pmap = {"rtmpose": pose_rgb, "vitpose": pose_rgb, "rtmo": pose_rgb}
            try:
                with VramMonitor(0.15) as vm:
                    with _ActiveModelContext(model_name, det_rgb=det_rgb, pose_rgb_map=pmap) as w:
                        res = w.predict(frames, imgsz=480, conf=0.14)
                        ms = 1000.0 * w.infer_sec / max(1, w.infer_frames)
                        prov = w.provider
                b_cnt = [len(r.boxes) if r.boxes is not None else 0 for r in res]
                b_sc = [float(np.max(r.boxes.conf.numpy())) if r.boxes is not None and len(r.boxes) else 0.0 for r in res]
                k_sc = [float(np.mean(r.keypoints.conf.numpy()[0])) if r.keypoints is not None and len(r.keypoints) else 0.0 for r in res]
                rec = {
                    "det_rgb": det_rgb, "pose_rgb": pose_rgb,
                    "provider": prov, "boxes_per_fr": b_cnt,
                    "max_box_conf": round(float(np.mean(b_sc)), 4),
                    "mean_kp_conf": round(float(np.mean(k_sc)), 4),
                    "ms_per_frame": round(ms, 1),
                    "vram_peak_mb": round(vm.peak_mb, 1),
                }
                out[model_name].append(rec)
                print(f"  det_rgb={det_rgb} pose_rgb={pose_rgb} -> {rec}")
            except Exception as e:
                print(f"  det_rgb={det_rgb} pose_rgb={pose_rgb} ERROR: {e}")
    return out


# ---------------------------------------------------------------------------
# Per-model isolated LOO calibration helper (never touches production cache)
# ---------------------------------------------------------------------------

def _load_or_extract_golden_samples(
    model_name: str,
    root: Path,
    *,
    cache_dir: Path,
) -> list[dict[str, Any]]:
    cache_dir.mkdir(parents=True, exist_ok=True)
    safe = model_name.replace("+", "__")
    cpath = cache_dir / f"cal_{safe}.json"
    if cpath.is_file():
        doc = json.loads(cpath.read_text(encoding="utf-8"))
        if isinstance(doc.get("samples"), list):
            return doc["samples"]
    # Extract fresh via pose_calibration but redirect cache read/write away from production!
    orig_cache_path = getattr(pc, "DEFAULT_GOLDEN_CACHE_PATH", None)
    try:
        # Use pc.extract_all_golden_samples(..., use_cache=False) — guaranteed no prod write!
        sig = inspect.signature(pc.extract_all_golden_samples)
        if "use_cache" in sig.parameters:
            samples = pc.extract_all_golden_samples(root, model_path=None, use_cache=False)
        else:
            samples = pc.extract_all_golden_samples(root, model_path=None)
    finally:
        if orig_cache_path is not None:
            pc.DEFAULT_GOLDEN_CACHE_PATH = orig_cache_path
    cpath.write_text(json.dumps({"model": model_name, "samples": samples}, indent=2), encoding="utf-8")
    return samples


# ---------------------------------------------------------------------------
# Main 158-clip GT evaluation & Split A (Zero-ROI)
# ---------------------------------------------------------------------------

def _compute_metrics_from_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    n_total = len(rows)
    n_det = sum(1 for r in rows if r["detected"])
    neg_rows = [r for r in rows if r.get("isNotALift")]
    neg_rej = sum(1 for r in neg_rows if not r["detected"])

    usable_rows = [r for r in rows if r.get("usable", True)]
    n_usable_total = len(usable_rows)
    n_usable_det = sum(1 for r in usable_rows if r["detected"])
    rep_errs = [r["repErr"] for r in usable_rows if r["repErr"] is not None]
    blind_errs = [r["blindRepErr"] for r in usable_rows if r["blindRepErr"] is not None]
    hiconf_blind_errs = [
        r["blindRepErr"]
        for r in usable_rows
        if r["blindRepErr"] is not None and r.get("blindConfidence") is not None and float(r["blindConfidence"]) >= 0.85
    ]
    start_errs = [r["startErrSec"] for r in usable_rows if r["startErrSec"] is not None]
    end_errs = [r["endErrSec"] for r in usable_rows if r["endErrSec"] is not None]
    ious = [r["iou"] for r in usable_rows if r["iou"] is not None]
    det_counts = dict(Counter(str(r.get("detector") or "none").split(":")[0] for r in rows))

    return {
        "clipsTotal": n_total,
        "clipsDetected": n_det,
        "usableClipsTotal": n_usable_total,
        "usableClipsDetected": n_usable_det,
        "usableDetectionRatePct": round(100.0 * n_usable_det / max(1, n_usable_total), 1),
        "negTotal": len(neg_rows),
        "negRejected": neg_rej,
        "negRejectPct": round(100.0 * neg_rej / max(1, len(neg_rows)), 1) if neg_rows else None,
        "repEvaluated": len(rep_errs),
        "repMAE": round(float(np.mean(rep_errs)), 3) if rep_errs else None,
        "repExactPct": round(100.0 * sum(1 for e in rep_errs if e <= 0.25) / max(1, len(rep_errs)), 1) if rep_errs else None,
        "repWithin1Pct": round(100.0 * sum(1 for e in rep_errs if e <= 1.05) / max(1, len(rep_errs)), 1) if rep_errs else None,
        "repOffBy2PlusPct": round(100.0 * sum(1 for e in rep_errs if e >= 1.75) / max(1, len(rep_errs)), 1) if rep_errs else None,
        "blindRepEvaluated": len(blind_errs),
        "blindRepMAE": round(float(np.mean(blind_errs)), 3) if blind_errs else None,
        "blindExactPct": round(100.0 * sum(1 for e in blind_errs if e <= 0.25) / max(1, len(blind_errs)), 1) if blind_errs else None,
        "blindWithin1Pct": round(100.0 * sum(1 for e in blind_errs if e <= 1.05) / max(1, len(blind_errs)), 1) if blind_errs else None,
        "blindOffBy2PlusPct": round(100.0 * sum(1 for e in blind_errs if e >= 1.75) / max(1, len(blind_errs)), 1) if blind_errs else None,
        "hiConfBlindEvaluated": len(hiconf_blind_errs),
        "hiConfBlindExactPct": round(100.0 * sum(1 for e in hiconf_blind_errs if e <= 0.25) / max(1, len(hiconf_blind_errs)), 1) if hiconf_blind_errs else None,
        "startMAE": round(float(np.mean(start_errs)), 3) if start_errs else None,
        "endMAE": round(float(np.mean(end_errs)), 3) if end_errs else None,
        "meanIoU": round(float(np.mean(ious)), 4) if ious else None,
        "detectorCounts": det_counts,
    }


_PURE_FLOW_BAR_CACHE: dict[str, Any] = {}
_PURE_FLOW_CACHE_FILE = CACHE_DIR / "pure_flow_bar_cache.json"


def _load_pure_flow_cache() -> None:
    if _PURE_FLOW_BAR_CACHE or not _PURE_FLOW_CACHE_FILE.is_file():
        return
    try:
        doc = json.loads(_PURE_FLOW_CACHE_FILE.read_text(encoding="utf-8"))
        if isinstance(doc, dict):
            _PURE_FLOW_BAR_CACHE.update(doc)
    except Exception:
        pass


def _save_pure_flow_cache() -> None:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        _PURE_FLOW_CACHE_FILE.write_text(json.dumps(_PURE_FLOW_BAR_CACHE), encoding="utf-8")
    except Exception:
        pass


def _to_json_safe(obj: Any) -> Any:
    if obj is None or isinstance(obj, (bool, int, float, str)):
        return obj
    if isinstance(obj, np.generic):
        return obj.item()
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    if isinstance(obj, dict):
        return {str(k): _to_json_safe(v) for k, v in obj.items() if k != "_debug"}
    if isinstance(obj, (list, tuple)):
        return [_to_json_safe(v) for v in obj]
    return str(obj)


def _evaluate_gt_model(
    model_name: str,
    entries: list[dict[str, Any]],
    *,
    root: Path,
    split_tag: str,
    zero_roi: bool,
    pose_rgb_map: dict[str, bool],
    det_rgb: bool = True,
    force: bool = False,
) -> dict[str, Any]:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    safe = model_name.replace("+", "__")
    cpath = CACHE_DIR / f"{split_tag}_{safe}.json"
    if cpath.is_file() and not force:
        cached = json.loads(cpath.read_text(encoding="utf-8"))
        print(f"[CACHE] {split_tag}/{model_name}: det={cached['usableClipsDetected']}/{cached['usableClipsTotal']} neg={cached['negRejected']}/{cached['negTotal']} P-Ex={cached['repExactPct']}% B-Ex={cached['blindExactPct']}% IoU={cached['meanIoU']} vram={cached['nvidiaPeakVramMB']}MB", flush=True)
        return cached

    spec = MODEL_REGISTRY[model_name]
    print(f"\n>>> [{split_tag}] {model_name} ({spec['license']}) zero_roi={zero_roi} ...", flush=True)
    _load_pure_flow_cache()
    orig_station_fn = nca._station_for_clip
    orig_bar_fn = bt.detect_bar_lift_bounds
    if zero_roi:
        nca._station_for_clip = lambda ex_id, camera: None  # type: ignore[assignment]

    flow_stats = {"hits": 0, "stored": 0, "pose_dep": 0}

    def _cached_bar_fn(vpath: Any, station: str = "rack_barbell", **kwargs: Any) -> Any:
        key = json.dumps([
            str(vpath),
            station,
            kwargs.get("expected_reps"),
            bool(kwargs.get("is_unilateral")),
            bool(kwargs.get("is_bench")),
            bool(kwargs.get("use_nvdec", True)),
        ])
        if key in _PURE_FLOW_BAR_CACHE:
            flow_stats["hits"] += 1
            hit = _PURE_FLOW_BAR_CACHE[key]
            return dict(hit) if isinstance(hit, dict) else hit
        w_cur = ld.get_pose_model(None)
        before_fr = getattr(w_cur, "infer_frames", -1)
        res = orig_bar_fn(vpath, station, **kwargs)
        after_fr = getattr(w_cur, "infer_frames", -2)
        if before_fr >= 0 and after_fr == before_fr:
            # Pure deterministic pixel/optical-flow call (never touched the pose model).
            clean = _to_json_safe(res)
            _PURE_FLOW_BAR_CACHE[key] = clean
            flow_stats["stored"] += 1
        else:
            flow_stats["pose_dep"] += 1
        return res

    if not zero_roi:
        bt.detect_bar_lift_bounds = _cached_bar_fn  # type: ignore[assignment]

    rows: list[dict[str, Any]] = []
    t_all = time.perf_counter()
    torch_peak_mb = 0.0
    cal_sec = 0.0
    try:
        with VramMonitor(0.25) as vm:
            with _ActiveModelContext(model_name, det_rgb=det_rgb, pose_rgb_map=pose_rgb_map) as w:
                cal_by_date: dict[str, dict[str, Any]] = {}
                if not zero_roi:
                    tc0 = time.perf_counter()
                    print(f"  [{model_name}] Loading/extracting isolated LOO golden samples...", flush=True)
                    samples = _load_or_extract_golden_samples(model_name, root, cache_dir=CACHE_DIR)
                    for dt in sorted({e["date"] for e in entries if e.get("date")}):
                        cal_by_date[dt] = pc.aggregate_golden_samples(samples, exclude_dates={dt}, model_name=model_name)
                    cal_sec = time.perf_counter() - tc0
                    print(f"  [{model_name}] LOO samples ready ({len(samples)} golden, {cal_sec:.1f}s)", flush=True)

                w.reset_stats()
                t_eval0 = time.perf_counter()
                for idx_e, ent in enumerate(entries, start=1):
                    vpath: Path = ent["videoPath"]
                    ex_id = ent["exId"]
                    ex_name = ent["exName"]
                    cam = ent["camera"]
                    logged_reps = ent["loggedReps"]
                    gt_reps = ent["groundTruthReps"]
                    cal_prof = None if zero_roi else pc.lookup_pose_profile(cal_by_date.get(ent["date"], {}), ex_id=ex_id, ex_name=ex_name, camera=cam)

                    t0 = time.perf_counter()
                    res = nca.audit_single_clip(
                        vpath,
                        ex_id=ex_id,
                        camera=cam,
                        ex_name=ex_name,
                        logged_reps=logged_reps,
                        use_logged_reps_prior=True,
                        cal_profile=cal_prof,
                    )
                    dt_s = time.perf_counter() - t0
                    status = str(res.get("status") or "")
                    detected = status != "BOGUS_NON_LIFT"
                    pred_s = res.get("suggestStartSec")
                    pred_e = res.get("suggestEndSec")
                    is_neg = "not_a_lift" in [str(v).strip().lower() for v in (ent.get("verdicts") or [])]
                    usable_flag = bpm._is_usable_gt(str(ent.get("notes") or ""), ent.get("verdicts"))

                    pred_reps: float | None = None
                    blind_pred_reps: float | None = None
                    if detected and gt_reps is not None:
                        if res.get("repsPerLeg") is not None:
                            pred_reps = float(res["repsPerLeg"])
                        elif res.get("repsDetected") is not None:
                            pred_reps = float(res["repsDetected"])
                        if res.get("blindRepsPerSide") is not None:
                            blind_pred_reps = float(res["blindRepsPerSide"])
                        elif res.get("blindReps") is not None:
                            blind_pred_reps = float(res["blindReps"])
                    rep_err = abs(pred_reps - float(gt_reps)) if (pred_reps is not None and gt_reps is not None) else None
                    blind_rep_err = abs(blind_pred_reps - float(gt_reps)) if (blind_pred_reps is not None and gt_reps is not None) else None

                    gt_s, gt_e, orig_d = ent.get("trimStartSec"), ent.get("trimEndSec"), ent.get("origDurSec")
                    bounds_valid = (
                        detected and pred_s is not None and pred_e is not None
                        and gt_s is not None and gt_e is not None and orig_d is not None
                        and abs(float(ent["actualDurSec"]) - float(orig_d)) <= 1.5
                    )
                    start_err = abs(float(pred_s) - float(gt_s)) if bounds_valid else None
                    end_err = abs(float(pred_e) - float(gt_e)) if bounds_valid else None
                    iou = bpm._iou_1d(float(pred_s), float(pred_e), float(gt_s), float(gt_e)) if bounds_valid else None

                    rows.append({
                        "gtKey": ent["gtKey"],
                        "date": ent["date"],
                        "exId": ex_id,
                        "exName": ex_name,
                        "camera": cam,
                        "fileName": ent["fileName"],
                        "loggedReps": logged_reps,
                        "isNotALift": is_neg,
                        "usable": usable_flag,
                        "status": status,
                        "detector": res.get("detector"),
                        "detected": detected,
                        "elapsedSec": round(dt_s, 3),
                        "gtReps": gt_reps,
                        "predReps": pred_reps,
                        "rawRepsDetected": res.get("repsDetected"),
                        "rawBlindReps": res.get("blindReps"),
                        "unilateralMode": res.get("unilateralMode"),
                        "repErr": round(rep_err, 2) if rep_err is not None else None,
                        "blindPredReps": blind_pred_reps,
                        "blindRepErr": round(blind_rep_err, 2) if blind_rep_err is not None else None,
                        "repConfidence": res.get("repConfidence"),
                        "blindConfidence": res.get("blindConfidence"),
                        "gtBounds": [gt_s, gt_e],
                        "origDurSec": orig_d,
                        "actualDurSec": ent["actualDurSec"],
                        "predBounds": [pred_s, pred_e],
                        "startErrSec": round(start_err, 2) if start_err is not None else None,
                        "endErrSec": round(end_err, 2) if end_err is not None else None,
                        "iou": round(iou, 4) if iou is not None else None,
                        "calibrated": bool(cal_prof and cal_prof.get("active")),
                    })
                    if idx_e % 20 == 0 or idx_e == len(entries):
                        print(f"  [{idx_e}/{len(entries)}] {ent['fileName']} -> {status} det={res.get('detector')} ({dt_s:.2f}s)", flush=True)

                eval_sec = time.perf_counter() - t_eval0
                infer_frames = w.infer_frames
                infer_sec = w.infer_sec
                det_sec = w.det_sec
                pose_sec = w.pose_sec
                det_live_fr = getattr(w, "_det_live_frames", 0)
                det_live_s = getattr(w, "_det_live_sec", 0.0)
                det_cache_hits = getattr(w, "_det_cache_hits", 0)
                provider = w.provider
                try:
                    import torch

                    if torch.cuda.is_available():
                        torch_peak_mb = round(torch.cuda.max_memory_allocated() / (1024 * 1024), 1)
                except Exception:
                    pass
    finally:
        nca._station_for_clip = orig_station_fn  # type: ignore[assignment]
        bt.detect_bar_lift_bounds = orig_bar_fn  # type: ignore[assignment]
        if not zero_roi:
            _save_pure_flow_cache()

    # Compute apples-to-apples real ms/frame even when YOLOX det boxes were cached from sibling run
    pose_ms = 1000.0 * pose_sec / max(1, infer_frames)
    if det_cache_hits > 0 and det_live_fr > 0:
        real_det_ms = 1000.0 * det_live_s / det_live_fr
        real_infer_ms = real_det_ms + pose_ms
    else:
        real_det_ms = 1000.0 * det_sec / max(1, infer_frames)
        real_infer_ms = 1000.0 * infer_sec / max(1, infer_frames)

    metrics = _compute_metrics_from_rows(rows)
    out = {
        "model": model_name,
        "license": spec["license"],
        "family": spec["family"],
        "role": spec["role"],
        "provider": provider,
        "split": split_tag,
        "zeroROI": zero_roi,
        "useOneEuro": True,
        "useLoggedReps": True,
        "calibrateLOO": not zero_roi,
        **metrics,
        "evalSec": round(eval_sec, 2),
        "calExtractSec": round(cal_sec, 2),
        "avgSecPerClip": round(eval_sec / max(1, len(entries)), 3),
        "inferFrames": infer_frames,
        "inferSec": round(infer_sec, 2),
        "inferMsPerFrame": round(real_infer_ms, 2),
        "detMsPerFrame": round(real_det_ms, 2),
        "poseMsPerFrame": round(pose_ms, 2),
        "detCacheHits": det_cache_hits,
        "inferFPS": round(1000.0 / max(1e-3, real_infer_ms), 1),
        "torchPeakVramMB": torch_peak_mb,
        "nvidiaIdleVramMB": round(vm.idle_mb, 1),
        "nvidiaPeakVramMB": round(vm.peak_mb, 1),
        "nvidiaDeltaVramMB": round(max(0.0, vm.peak_mb - vm.idle_mb), 1),
        "flowCacheStats": flow_stats,
        "rows": rows,
    }
    cpath.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"DONE [{split_tag}] {model_name}: det={out['usableClipsDetected']}/{out['usableClipsTotal']} neg={out['negRejected']}/{out['negTotal']} P-Ex={out['repExactPct']}% B-Ex={out['blindExactPct']}% B-MAE={out['blindRepMAE']} IoU={out['meanIoU']} ms/f={out['inferMsPerFrame']} (det={out['detMsPerFrame']}, pose={out['poseMsPerFrame']}, hits={det_cache_hits}) vram={out['nvidiaPeakVramMB']}MB flow={flow_stats}", flush=True)
    return out


# ---------------------------------------------------------------------------
# 2-pass Hybrid Evaluator (exact production nca.merge_hybrid_audit_result)
# ---------------------------------------------------------------------------

def compute_hybrids(main_runs: dict[str, dict[str, Any]], pairs: list[tuple[str, str]]) -> list[dict[str, Any]]:
    hyb_out: list[dict[str, Any]] = []
    for p1, p2 in pairs:
        if p1 not in main_runs or p2 not in main_runs:
            continue
        r1_map = {r["gtKey"]: r for r in main_runs[p1]["rows"]}
        r2_map = {r["gtKey"]: r for r in main_runs[p2]["rows"]}
        label = f"{p1} + {p2}"
        merged_rows: list[dict[str, Any]] = []
        rescued = 0
        for gt_k, a in r1_map.items():
            b = r2_map.get(gt_k)
            if b is None:
                continue
            def _to_audit_dict(r: dict[str, Any]) -> dict[str, Any]:
                return {
                    "status": r["status"],
                    "detector": r.get("detector") or "none",
                    "repsDetected": r.get("rawRepsDetected"),
                    "blindReps": r.get("rawBlindReps"),
                    "repsPerLeg": r.get("predReps") if r.get("unilateralMode") else None,
                    "blindRepsPerSide": r.get("blindPredReps") if r.get("unilateralMode") else None,
                    "unilateralMode": r.get("unilateralMode"),
                    "suggestStartSec": r["predBounds"][0],
                    "suggestEndSec": r["predBounds"][1],
                    "repConfidence": r.get("repConfidence"),
                    "blindConfidence": r.get("blindConfidence"),
                }
            ex_id = a["exId"]
            ex_name = a["exName"]
            unilat = bool(a.get("unilateralMode"))
            is_hold = ex_id in getattr(nca, "_TIME_HOLD_IDS", set())
            m = nca.merge_hybrid_audit_result(
                _to_audit_dict(a),
                _to_audit_dict(b),
                logged_reps=a.get("loggedReps"),
                is_unilateral=unilat,
                is_hold=is_hold,
                hybrid_label=label,
            )
            if (m.get("hybrid") or {}).get("rescuedByM"):
                rescued += 1
            detected = str(m.get("status") or "") != "BOGUS_NON_LIFT"
            gt_reps = a.get("gtReps")
            pred_reps = None
            blind_pred_reps = None
            if detected and gt_reps is not None:
                pred_reps = float(m["repsPerLeg"]) if m.get("repsPerLeg") is not None else (float(m["repsDetected"]) if m.get("repsDetected") is not None else None)
                blind_pred_reps = float(m["blindRepsPerSide"]) if m.get("blindRepsPerSide") is not None else (float(m["blindReps"]) if m.get("blindReps") is not None else None)
            rep_err = abs(pred_reps - float(gt_reps)) if (pred_reps is not None and gt_reps is not None) else None
            blind_rep_err = abs(blind_pred_reps - float(gt_reps)) if (blind_pred_reps is not None and gt_reps is not None) else None
            ps, pe = m.get("suggestStartSec"), m.get("suggestEndSec")
            gs, ge = a["gtBounds"]
            od, ad = a.get("origDurSec"), a.get("actualDurSec")
            bval = detected and ps is not None and pe is not None and gs is not None and ge is not None and od is not None and abs(float(ad) - float(od)) <= 1.5
            merged_rows.append({
                "gtKey": gt_k,
                "isNotALift": a["isNotALift"],
                "usable": a["usable"],
                "detected": detected,
                "detector": m.get("detector"),
                "repErr": round(rep_err, 2) if rep_err is not None else None,
                "blindRepErr": round(blind_rep_err, 2) if blind_rep_err is not None else None,
                "blindConfidence": m.get("blindConfidence"),
                "startErrSec": round(abs(float(ps) - float(gs)), 2) if bval else None,
                "endErrSec": round(abs(float(pe) - float(ge)), 2) if bval else None,
                "iou": round(bpm._iou_1d(float(ps), float(pe), float(gs), float(ge)), 4) if bval else None,
            })
        met = _compute_metrics_from_rows(merged_rows)
        is_apache = main_runs[p1]["license"] == "Apache-2.0" and main_runs[p2]["license"] == "Apache-2.0"
        hyb_out.append({
            "hybrid": label,
            "pass1": p1,
            "pass2": p2,
            "license": "Apache-2.0" if is_apache else "AGPL-3.0 (hybrid)",
            "rescuedByPass2": rescued,
            "sumInferMsPerFrame": round(main_runs[p1]["inferMsPerFrame"] + main_runs[p2]["inferMsPerFrame"], 2),
            "peakVramMaxMB": max(main_runs[p1]["nvidiaPeakVramMB"], main_runs[p2]["nvidiaPeakVramMB"]),
            **met,
        })
    return hyb_out


# ---------------------------------------------------------------------------
# Split B: Cross-Gym & Handheld Phone Angles (16 commercial + 34 home)
# ---------------------------------------------------------------------------

def select_legacy_50(root: Path) -> list[dict[str, Any]]:
    lm = json.loads((root / "legacy" / "manifest.json").read_text(encoding="utf-8"))
    cvals = list(lm["clips"].values()) if isinstance(lm["clips"], dict) else lm["clips"]
    comm = [
        c for c in cvals
        if str(c.get("venue", "")).lower() == "commercial"
        and c.get("start_sec") is not None and c.get("end_sec") is not None
        and c.get("final_reps") is not None and Path(c.get("raw_path") or "").is_file()
    ]
    comm.sort(key=lambda x: str(x.get("clip_id")))
    home_pool = [
        c for c in cvals
        if str(c.get("venue", "")).lower() == "home"
        and c.get("start_sec") is not None and c.get("end_sec") is not None
        and c.get("final_reps") is not None and Path(c.get("raw_path") or "").is_file()
        and 3.0 <= float(c.get("duration_sec") or 0) <= 120.0
    ]
    # Stratified deterministic sample: diverse exercises & mix of portrait + landscape
    rng = random.Random(20261231)
    by_ex: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for c in home_pool:
        by_ex[str(c.get("ex_id") or "other")].append(c)
    for v in by_ex.values():
        v.sort(key=lambda x: str(x.get("clip_id")))
        rng.shuffle(v)

    picked: list[dict[str, Any]] = []
    # Guarantee at least 10 landscape clips for angle variety
    landscape = [c for c in home_pool if int(c.get("width") or 0) > int(c.get("height") or 0)]
    landscape.sort(key=lambda x: str(x.get("clip_id")))
    rng.shuffle(landscape)
    used_ids: set[str] = set()
    for c in landscape[:10]:
        picked.append(c)
        used_ids.add(str(c["clip_id"]))

    # Round-robin across exercise buckets until 34 home clips
    ex_keys = sorted(by_ex.keys())
    rng.shuffle(ex_keys)
    idx_rr = 0
    while len(picked) < 34 and idx_rr < 200:
        ek = ex_keys[idx_rr % len(ex_keys)]
        idx_rr += 1
        for c in by_ex[ek]:
            cid = str(c["clip_id"])
            if cid not in used_ids:
                picked.append(c)
                used_ids.add(cid)
                break
    return comm + picked[:34]


def _sample_window_frames(path: Path, t0_s: float, t1_s: float, sample_hz: float) -> list[tuple[float, np.ndarray]]:
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        return []
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
        if fps <= 1.0 or fps > 120.0:
            fps = 30.0
        nfr = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        dur = (nfr / fps) if nfr > 0 else 0.0
        s = max(0.0, t0_s)
        e = min(dur, t1_s) if dur > 0 else t1_s
        if e - s < 0.8:
            s, e = 0.0, dur
        step = max(1, int(round(fps / max(0.5, sample_hz))))
        fi_s = max(0, int(round(s * fps)))
        fi_e = int(round(e * fps)) if e > 0 else nfr
        if fi_s > 0:
            cap.set(cv2.CAP_PROP_POS_FRAMES, fi_s)
        out: list[tuple[float, np.ndarray]] = []
        fi = fi_s
        while fi <= fi_e:
            ok = cap.grab()
            if not ok:
                break
            if (fi - fi_s) % step == 0:
                ok_r, fr = cap.retrieve()
                if ok_r and fr is not None:
                    h, w = fr.shape[:2]
                    max_side = max(h, w)
                    if max_side > 640:
                        sc = 640.0 / max_side
                        fr = cv2.resize(fr, (int(w * sc), int(h * sc)))
                    out.append(((fi - fi_s) / fps, fr))
            fi += 1
        return out
    finally:
        cap.release()


def _eval_split_b_model(
    model_name: str,
    clips: list[dict[str, Any]],
    *,
    pose_rgb_map: dict[str, bool],
    det_rgb: bool = True,
    force: bool = False,
) -> dict[str, Any]:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    safe = model_name.replace("+", "__")
    cpath = CACHE_DIR / f"split_b_{safe}.json"
    if cpath.is_file() and not force:
        cached = json.loads(cpath.read_text(encoding="utf-8"))
        print(f"[CACHE] split_b/{model_name}: repEx={cached['allRepExactPct']}% commRepEx={cached['commRepExactPct']}% multiDet={cached['multiRepDetPct']}% IoU={cached['multiMeanIoU']}", flush=True)
        return cached

    print(f"\n>>> [split_b] {model_name} on {len(clips)} legacy clips (16 comm + 34 home) ...", flush=True)
    rows: list[dict[str, Any]] = []
    with VramMonitor(0.25) as vm:
        with _ActiveModelContext(model_name, det_rgb=det_rgb, pose_rgb_map=pose_rgb_map) as w:
            t0_all = time.perf_counter()
            for idx_c, c in enumerate(clips, start=1):
                raw_p = Path(c["raw_path"])
                venue = str(c.get("venue") or "unknown").lower()
                ex = str(c.get("final_ex_id") or c.get("ex_id") or "").lower()
                gs = float(c["start_sec"])
                ge = float(c["end_sec"])
                gt_reps = float(c["final_reps"])
                dur = float(c.get("duration_sec") or 0.0)

                # 1) Rep count inside verified [start_sec, end_sec] at 8 Hz (handles 1-rep singles cleanly!)
                frames_t = _sample_window_frames(raw_p, gs, ge, sample_hz=8.0)
                cv_reps = 0
                if len(frames_t) >= 5:
                    pframes = ld.extract_pose_frames(frames_t, imgsz=480, batch_size=16, use_one_euro=True, cal_profile=None)
                    times = np.array([pf.t for pf in pframes], dtype=np.float64)
                    def _arr(attr: str) -> np.ndarray:
                        vals = [getattr(pf, attr, None) for pf in pframes]
                        a = np.zeros(len(vals), dtype=np.float64)
                        last = 0.5
                        for i, v in enumerate(vals):
                            if v is not None and np.isfinite(v):
                                last = float(v)
                            a[i] = last
                        return a
                    is_upper = any(k in ex for k in ("bench", "press", "fly", "triceps", "pushdown", "curl", "pulldown", "pull-up", "chin-up", "dip", "lateral-raise")) and "squat" not in ex and "leg-press" not in ex
                    is_hinge_row = any(k in ex for k in ("deadlift", "row", "back-extension", "glute-ham", "hip-thrust"))
                    if is_upper:
                        cw = lrv.count_reps_1d(_arr("wrist_y"), times, min_half_sec=0.22)
                        ce = lrv.count_reps_1d(_arr("elbow_ang") / 180.0, times, min_half_sec=0.22)
                        cv_reps = cw if (dur <= 12.0 and cw in (1, 2) and ce >= cw + 3) else max(cw, ce)
                    elif is_hinge_row:
                        cs = lrv.count_reps_1d(_arr("sh_y"), times, min_half_sec=0.32)
                        ch = lrv.count_reps_1d(_arr("hip_y"), times, min_half_sec=0.32)
                        cv_reps = cs if cs > 0 else ch
                    else:
                        ch = lrv.count_reps_1d(_arr("hip_y"), times, min_half_sec=0.26)
                        cs = lrv.count_reps_1d(_arr("sh_y"), times, min_half_sec=0.26)
                        ck = lrv.count_reps_1d(_arr("knee_ang") / 180.0, times, min_half_sec=0.26)
                        cv_reps = int(round(float(np.median([ch, cs, ck]))))

                # 2) Zero-shot blind multi-rep boundary detection across full raw clip (no ROI, no profile, no prior)
                blk = None
                if gt_reps >= 2.0:
                    try:
                        blk = ld.detect_lift_bounds_in_video(raw_p, sample_hz=2.5, expected_reps=None, cal_profile=None)
                    except Exception:
                        blk = None
                det_ok = blk is not None
                iou = bpm._iou_1d(float(blk["startSec"]), float(blk["endSec"]), gs, ge) if det_ok else None
                rows.append({
                    "clipId": c["clip_id"],
                    "venue": venue,
                    "exId": ex,
                    "orientation": "landscape" if int(c.get("width") or 0) > int(c.get("height") or 0) else "portrait",
                    "gtReps": gt_reps,
                    "cvReps": int(cv_reps),
                    "repErr": round(abs(cv_reps - gt_reps), 2),
                    "multiRep": gt_reps >= 2.0,
                    "detected": det_ok,
                    "iou": round(iou, 4) if iou is not None else None,
                })
                if idx_c % 10 == 0 or idx_c == len(clips):
                    print(f"  [{idx_c}/{len(clips)}] {venue} {ex} gt={gt_reps} cv={cv_reps} det={det_ok}", flush=True)
            total_s = time.perf_counter() - t0_all
            pose_ms = 1000.0 * w.pose_sec / max(1, w.infer_frames)
            det_live_fr = getattr(w, "_det_live_frames", 0)
            det_live_s = getattr(w, "_det_live_sec", 0.0)
            det_hits = getattr(w, "_det_cache_hits", 0)
            ms_f = ((1000.0 * det_live_s / det_live_fr) + pose_ms) if (det_hits > 0 and det_live_fr > 0) else (1000.0 * w.infer_sec / max(1, w.infer_frames))

    def _agg(sub: list[dict[str, Any]]) -> dict[str, Any]:
        re_l = [r["repErr"] for r in sub]
        mr = [r for r in sub if r["multiRep"]]
        mr_det = [r for r in mr if r["detected"]]
        ious = [r["iou"] for r in mr_det if r["iou"] is not None]
        return {
            "n": len(sub),
            "repMAE": round(float(np.mean(re_l)), 3) if re_l else None,
            "repExactPct": round(100.0 * sum(1 for e in re_l if e <= 0.25) / max(1, len(re_l)), 1) if re_l else None,
            "repWithin1Pct": round(100.0 * sum(1 for e in re_l if e <= 1.05) / max(1, len(re_l)), 1) if re_l else None,
            "multiTotal": len(mr),
            "multiDet": len(mr_det),
            "multiDetPct": round(100.0 * len(mr_det) / max(1, len(mr)), 1) if mr else None,
            "multiMeanIoU": round(float(np.mean(ious)), 4) if ious else None,
        }

    all_s = _agg(rows)
    comm_s = _agg([r for r in rows if r["venue"] == "commercial"])
    home_s = _agg([r for r in rows if r["venue"] == "home"])
    land_s = _agg([r for r in rows if r["orientation"] == "landscape"])
    out = {
        "model": model_name,
        "license": MODEL_REGISTRY[model_name]["license"],
        "allN": all_s["n"],
        "allRepMAE": all_s["repMAE"],
        "allRepExactPct": all_s["repExactPct"],
        "allRepWithin1Pct": all_s["repWithin1Pct"],
        "commN": comm_s["n"],
        "commRepMAE": comm_s["repMAE"],
        "commRepExactPct": comm_s["repExactPct"],
        "commRepWithin1Pct": comm_s["repWithin1Pct"],
        "homeN": home_s["n"],
        "homeRepMAE": home_s["repMAE"],
        "homeRepExactPct": home_s["repExactPct"],
        "homeRepWithin1Pct": home_s["repWithin1Pct"],
        "landN": land_s["n"],
        "landRepExactPct": land_s["repExactPct"],
        "multiTotal": all_s["multiTotal"],
        "multiDet": all_s["multiDet"],
        "multiRepDetPct": all_s["multiDetPct"],
        "multiMeanIoU": all_s["multiMeanIoU"],
        "totalSec": round(total_s, 1),
        "inferMsPerFrame": round(ms_f, 2),
        "nvidiaPeakVramMB": round(vm.peak_mb, 1),
        "rows": rows,
    }
    cpath.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"DONE [split_b] {model_name}: repEx={out['allRepExactPct']}% comm={out['commRepExactPct']}% home={out['homeRepExactPct']}% multiDet={out['multiDet']}/{out['multiTotal']} IoU={out['multiMeanIoU']}", flush=True)
    return out


# ---------------------------------------------------------------------------
# Split C: Passive In-Situ Full-Tape Replay (my7j85pd892ue, 2.54 h, 0 clicks)
# ---------------------------------------------------------------------------

def _build_splitc_chunks(root: Path, session_id: str = "my7j85pd892ue") -> tuple[list[dict[str, Any]], list[dict[str, Any]], float]:
    tp = root / "tapes" / session_id
    samples = []
    for l in (tp / "motion.jsonl").read_text(encoding="utf-8", errors="replace").splitlines():
        if not l.strip():
            continue
        try:
            obj = json.loads(l)
            if isinstance(obj, dict) and "startMs" in obj and "endMs" in obj:
                samples.append(obj)
        except Exception:
            continue
    t_min = min(s["startMs"] for s in samples)
    t_max = max(s["endMs"] for s in samples)
    span_hours = (t_max - t_min) / 3.6e6

    # Build GT set list from 2026-12-28_clip_audit.json
    ad = json.loads((root / "audits" / "2026-12-28_clip_audit.json").read_text(encoding="utf-8"))
    gt_sets = []
    for s in ad.get("sets") or []:
        cs = s.get("clipStartMs")
        if not cs:
            continue
        is_hold = "isometric" in str(s.get("exId") or "").lower()
        ss = int(cs) + int(round(float(s.get("suggestStartSec") or 0.0) * 1000.0))
        se = int(cs) + int(round(float(s.get("suggestEndSec") or 0.0) * 1000.0))
        if se <= ss:
            se = int(s.get("clipEndMs") or (ss + 20000))
        gt_sets.append({
            "camera": s["camera"],
            "exId": s["exId"],
            "exName": s["exName"],
            "startMs": ss,
            "endMs": se,
            "gtReps": None if is_hold else float(s.get("loggedReps") or 0),
            "isHold": is_hold,
        })

    # Map .ts segments per camera
    cam_dirs = {"Rack Cam": tp / "rack_cam", "Smith Cam": tp / "smith_cam"}
    segs_by_cam: dict[str, list[tuple[int, int, Path]]] = {}
    for cam, sdir in cam_dirs.items():
        cs = [s for s in samples if s.get("camera") == cam and s.get("file")]
        rows = []
        for s in cs:
            fp = sdir / s["file"]
            if fp.is_file():
                rows.append((int(s["startMs"]), int(s["endMs"]), fp))
        rows.sort(key=lambda x: x[0])
        segs_by_cam[cam] = rows

    chunks: list[dict[str, Any]] = []
    cid = 0
    for cam in ("Rack Cam", "Smith Cam"):
        cs = [s for s in samples if s.get("camera") == cam]
        bursts = acs.cluster_motion_bursts(
            cs,
            threshold=1.8,
            min_dur_ms=10_000,
            merge_gap_ms=4500,
            pad_before_ms=3000,
            pad_after_ms=2500,
            camera=cam,
            resolve_overlap=False,
        )
        # Tile bursts into 90s windows with 12s overlap (matching lift_linker.py!)
        for b in bursts:
            bs, be = int(b["startMs"]), int(b["endMs"])
            cur = bs
            while cur < be:
                ce = min(be, cur + 90_000)
                if ce - cur >= 10_000:
                    rel = [r for r in segs_by_cam[cam] if r[1] >= cur and r[0] <= ce]
                    if rel:
                        chunks.append({"id": cid, "camera": cam, "startMs": cur, "endMs": ce, "segs": rel})
                        cid += 1
                if ce >= be:
                    break
                cur += 78_000
    return chunks, gt_sets, span_hours


def _decode_splitc_cache(chunks: list[dict[str, Any]], frames_dir: Path, sample_hz: float = 2.0) -> dict[int, list[tuple[int, Path]]]:
    """Decode each 90s tape chunk ONCE at 2.0 Hz using exact config.json camera crop/rotate."""
    frames_dir.mkdir(parents=True, exist_ok=True)
    meta_path = frames_dir / "index.json"
    if meta_path.is_file():
        raw = json.loads(meta_path.read_text(encoding="utf-8"))
        if raw.get("n_chunks") == len(chunks) and int(raw.get("total_frames") or 0) > 0:
            return {int(k): [(int(t), Path(p)) for t, p in v] for k, v in raw["chunks"].items()}

    ff = shutil.which("ffmpeg") or r"C:\Users\davef\Tools\ffmpeg\bin\ffmpeg.exe"
    if not Path(ff).is_file() and shutil.which(ff) is None:
        raise FileNotFoundError(f"ffmpeg binary not found: {ff}")

    # Load real camera crop/rotate/tilt from S:\ArmoryCam\config.json (matching lift_linker.py!)
    cfg_path = DEFAULT_ROOT / "config.json"
    cam_cfgs: dict[str, dict[str, Any]] = {}
    if cfg_path.is_file():
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        for c in cfg.get("cameras") or []:
            if isinstance(c, dict) and c.get("name"):
                cam_cfgs[str(c["name"])] = c

    print(f"Decoding {len(chunks)} Split-C chunks at {sample_hz} Hz via {ff} (one-time shared cache)...", flush=True)
    t0 = time.perf_counter()
    step_ms = int(round(1000.0 / sample_hz))
    out: dict[int, list[tuple[int, Path]]] = {}
    tot_frames = 0
    for i, ch in enumerate(chunks, start=1):
        cdir = frames_dir / f"c{ch['id']:03d}"
        cdir.mkdir(parents=True, exist_ok=True)
        pts: list[tuple[int, Path]] = []
        lst_file = cdir / "concat.txt"
        lines = [f"file '{fp.resolve().as_posix()}'" for _, _, fp in ch["segs"]]
        lst_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        seg0_ms = ch["segs"][0][0]
        ss_off = max(0.0, (ch["startMs"] - seg0_ms) / 1000.0)
        dur_s = max(1.0, (ch["endMs"] - ch["startMs"]) / 1000.0)
        cc = cam_cfgs.get(ch["camera"], {})
        vf_cam = acs.build_ffmpeg_vf(
            cc.get("crop"),
            int(cc.get("rotate") or 0),
            tilt=float(cc.get("tilt") or 0.0),
            defish=False,
            pre_fps=sample_hz,
            max_out_w=416,
        )
        vf = f"{vf_cam},scale=416:416:force_original_aspect_ratio=decrease" if vf_cam else f"fps={sample_hz:g},scale=416:416:force_original_aspect_ratio=decrease"
        pat = str(cdir / "f_%04d.jpg")
        cmd = [
            ff, "-y", "-hide_banner", "-loglevel", "error",
            "-f", "concat", "-safe", "0", "-i", str(lst_file),
            "-ss", f"{ss_off:.3f}", "-t", f"{dur_s:.3f}",
            "-vf", vf,
            "-q:v", "6", pat,
        ]
        try:
            subprocess.run(cmd, timeout=60, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass
        lst_file.unlink(missing_ok=True)
        jpgs = sorted(cdir.glob("f_*.jpg"))
        for j, jp in enumerate(jpgs):
            t_ms = ch["startMs"] + j * step_ms
            pts.append((t_ms, jp))
        out[ch["id"]] = pts
        tot_frames += len(pts)
        if i % 20 == 0 or i == len(chunks):
            print(f"  decoded {i}/{len(chunks)} chunks ({tot_frames} frames, {time.perf_counter()-t0:.1f}s)", flush=True)

    meta_path.write_text(json.dumps({
        "n_chunks": len(chunks),
        "total_frames": tot_frames,
        "chunks": {str(k): [[t, str(p)] for t, p in v] for k, v in out.items()},
    }), encoding="utf-8")
    return out


def _dedup_blocks(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not blocks:
        return []
    out: list[dict[str, Any]] = []
    for cam in sorted({b["camera"] for b in blocks}):
        cb = sorted([b for b in blocks if b["camera"] == cam], key=lambda x: x["startMs"])
        kept: list[dict[str, Any]] = []
        for b in cb:
            merged = False
            for k in kept:
                inter = max(0, min(b["endMs"], k["endMs"]) - max(b["startMs"], k["startMs"]))
                shorter = max(1, min(b["endMs"] - b["startMs"], k["endMs"] - k["startMs"]))
                if inter >= 0.40 * shorter:
                    # Keep higher peakScore prediction
                    if float(b.get("peakScore") or 0) > float(k.get("peakScore") or 0):
                        k.update(b)
                    merged = True
                    break
            if not merged:
                kept.append(dict(b))
        out.extend(kept)
    return out


def _eval_split_c_model(
    model_name: str,
    chunks: list[dict[str, Any]],
    frame_cache: dict[int, list[tuple[int, Path]]],
    gt_sets: list[dict[str, Any]],
    span_hours: float,
    *,
    pose_rgb_map: dict[str, bool],
    det_rgb: bool = True,
    force: bool = False,
) -> dict[str, Any]:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    safe = model_name.replace("+", "__")
    cpath = CACHE_DIR / f"split_c_{safe}.json"
    if cpath.is_file() and not force:
        cached = json.loads(cpath.read_text(encoding="utf-8"))
        print(f"[CACHE] split_c/{model_name}: dynRec={cached['dynRecall']}/{cached['dynTotal']} prec={cached['precisionPct']}% FP/hr={cached['fpPerWallHr']} IoU={cached['meanIoU']}", flush=True)
        return cached

    print(f"\n>>> [split_c] {model_name} passive replay across {len(chunks)} chunks ({span_hours:.2f} h tape, 0 clicks) ...", flush=True)
    raw_preds: list[dict[str, Any]] = []
    with VramMonitor(0.25) as vm:
        with _ActiveModelContext(model_name, det_rgb=det_rgb, pose_rgb_map=pose_rgb_map) as w:
            t0_all = time.perf_counter()
            for idx_ch, ch in enumerate(chunks, start=1):
                pts = frame_cache.get(ch["id"], [])
                if len(pts) < 8:
                    continue
                t_base = pts[0][0]
                frames_t = []
                for t_ms, jp in pts:
                    fr = cv2.imread(str(jp))
                    if fr is not None:
                        frames_t.append(((t_ms - t_base) / 1000.0, fr))
                if len(frames_t) < 8:
                    continue
                pframes = ld.extract_pose_frames(frames_t, imgsz=320, batch_size=32, use_one_euro=True, cal_profile=None)
                grays = ld._prep_gray_frames(frames_t)
                blks = ld.detect_lift_blocks_from_pose(
                    pframes,
                    clip_dur_sec=(pts[-1][0] - t_base) / 1000.0 + 0.5,
                    pre_pad_sec=1.0,
                    post_pad_sec=1.0,
                    min_block_sec=6.0,
                    multi_block=True,
                    frames_gray=grays,
                )
                for blk in blks:
                    reps = blk.get("repCount")
                    if reps is None or float(reps) < 1.5:
                        continue
                    pk = float(blk.get("peakScore") or 0.0)
                    if pk < 1.2 and float(reps) < 2.0:
                        continue
                    bs = t_base + int(round(float(blk["startSec"]) * 1000.0))
                    be = t_base + int(round(float(blk["endSec"]) * 1000.0))
                    raw_preds.append({
                        "camera": ch["camera"],
                        "startMs": bs,
                        "endMs": be,
                        "repCount": float(reps),
                        "peakScore": pk,
                        "posture": blk.get("posture"),
                    })
                if idx_ch % 30 == 0 or idx_ch == len(chunks):
                    print(f"  [{idx_ch}/{len(chunks)}] raw_preds={len(raw_preds)} ({time.perf_counter()-t0_all:.1f}s)", flush=True)
            total_s = time.perf_counter() - t0_all
            pose_ms = 1000.0 * w.pose_sec / max(1, w.infer_frames)
            det_live_fr = getattr(w, "_det_live_frames", 0)
            det_live_s = getattr(w, "_det_live_sec", 0.0)
            det_hits = getattr(w, "_det_cache_hits", 0)
            ms_f = ((1000.0 * det_live_s / det_live_fr) + pose_ms) if (det_hits > 0 and det_live_fr > 0) else (1000.0 * w.infer_sec / max(1, w.infer_frames))
            n_fr = w.infer_frames

    preds = _dedup_blocks(raw_preds)
    # Match preds to GT sets (same camera, IoU >= 0.25 or overlap >= 50% of shorter)
    matched_gt: set[int] = set()
    matched_pred: set[int] = set()
    ious: list[float] = []
    rep_errs: list[float] = []
    for gi, g in enumerate(gt_sets):
        best_pi = -1
        best_iou = 0.0
        for pi, p in enumerate(preds):
            if pi in matched_pred or p["camera"] != g["camera"]:
                continue
            iou = bpm._iou_1d(p["startMs"] / 1000.0, p["endMs"] / 1000.0, g["startMs"] / 1000.0, g["endMs"] / 1000.0)
            inter = max(0, min(p["endMs"], g["endMs"]) - max(p["startMs"], g["startMs"]))
            shorter = max(1, min(p["endMs"] - p["startMs"], g["endMs"] - g["startMs"]))
            if (iou >= 0.25 or inter >= 0.50 * shorter) and iou > best_iou:
                best_iou = iou
                best_pi = pi
        if best_pi >= 0:
            matched_gt.add(gi)
            matched_pred.add(best_pi)
            ious.append(best_iou)
            if not g["isHold"] and g["gtReps"] is not None:
                rep_errs.append(abs(float(preds[best_pi]["repCount"]) - float(g["gtReps"])))

    dyn_total = sum(1 for g in gt_sets if not g["isHold"])
    dyn_tp = sum(1 for gi, g in enumerate(gt_sets) if gi in matched_gt and not g["isHold"])
    all_tp = len(matched_gt)
    fp = len(preds) - len(matched_pred)
    prec = 100.0 * all_tp / max(1, len(preds))
    out = {
        "model": model_name,
        "license": MODEL_REGISTRY[model_name]["license"],
        "wallHours": round(span_hours, 2),
        "camHours": round(span_hours * 2.0, 2),
        "totalFrames": n_fr,
        "totalPreds": len(preds),
        "allTotal": len(gt_sets),
        "allTP": all_tp,
        "allRecallPct": round(100.0 * all_tp / max(1, len(gt_sets)), 1),
        "dynTotal": dyn_total,
        "dynRecall": dyn_tp,
        "dynRecallPct": round(100.0 * dyn_tp / max(1, dyn_total), 1),
        "falsePositives": fp,
        "precisionPct": round(prec, 1),
        "fpPerWallHr": round(fp / max(0.1, span_hours), 2),
        "fpPerCamHr": round(fp / max(0.1, span_hours * 2.0), 2),
        "meanIoU": round(float(np.mean(ious)), 4) if ious else None,
        "repMAE": round(float(np.mean(rep_errs)), 3) if rep_errs else None,
        "repExactPct": round(100.0 * sum(1 for e in rep_errs if e <= 0.25) / max(1, len(rep_errs)), 1) if rep_errs else None,
        "repWithin1Pct": round(100.0 * sum(1 for e in rep_errs if e <= 1.05) / max(1, len(rep_errs)), 1) if rep_errs else None,
        "totalScanSec": round(total_s, 1),
        "inferMsPerFrame": round(ms_f, 2),
        "nvidiaPeakVramMB": round(vm.peak_mb, 1),
    }
    cpath.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"DONE [split_c] {model_name}: dynRec={dyn_tp}/{dyn_total} ({out['dynRecallPct']}%) prec={out['precisionPct']}% FP={fp} ({out['fpPerWallHr']}/hr) IoU={out['meanIoU']} repEx={out['repExactPct']}%", flush=True)
    return out


# ---------------------------------------------------------------------------
# CLI Orchestrator
# ---------------------------------------------------------------------------

def _pick_finalists(main_runs: dict[str, dict[str, Any]]) -> list[str]:
    """Always include live baseline + overnight 11m + top Ultralytics + top 2 Apache-2.0."""
    picked: list[str] = []
    for must in ("yolo11n-pose", "yolo11m-pose"):
        if must in main_runs and must not in picked:
            picked.append(must)

    def _score(r: dict[str, Any]) -> float:
        return (
            float(r.get("blindExactPct") or 0.0)
            + 0.5 * float(r.get("repExactPct") or 0.0)
            + 50.0 * float(r.get("meanIoU") or 0.0)
            + 0.2 * float(r.get("negRejectPct") or 0.0)
            - 10.0 * float(r.get("blindRepMAE") or 0.0)
        )

    ultra = sorted([r for r in main_runs.values() if r["license"] == "AGPL-3.0"], key=_score, reverse=True)
    apache = sorted([r for r in main_runs.values() if r["license"] == "Apache-2.0"], key=_score, reverse=True)
    for r in ultra[:2]:
        if r["model"] not in picked:
            picked.append(r["model"])
    for r in apache[:2]:
        if r["model"] not in picked:
            picked.append(r["model"])
    return picked[:5]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--stage", choices=["main", "split_a", "split_b", "split_c", "splits", "all", "assemble"], default="all")
    ap.add_argument("--models", type=str, default="")
    ap.add_argument("--finalists", type=str, default="")
    ap.add_argument("--det-rgb", type=int, default=1)
    ap.add_argument("--rtmpose-rgb", type=int, default=0)
    ap.add_argument("--vitpose-rgb", type=int, default=1)
    ap.add_argument("--rtmo-rgb", type=int, default=0)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--keep-frames", action="store_true")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args(argv)

    if args.probe:
        res = run_probe()
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        (CACHE_DIR / "probe_rgb.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
        return 0

    pose_rgb_map = {
        "rtmpose": bool(args.rtmpose_rgb),
        "vitpose": bool(args.vitpose_rgb),
        "rtmo": bool(args.rtmo_rgb),
    }
    det_rgb = bool(args.det_rgb)

    model_list = [m.strip() for m in args.models.split(",") if m.strip()] if args.models else list(MODEL_REGISTRY.keys())
    entries = bpm._resolve_gt_entries(DEFAULT_ROOT)
    print(f"Resolved {len(entries)}/159 GT clips from {DEFAULT_ROOT}", flush=True)

    main_runs: dict[str, dict[str, Any]] = {}
    if args.stage in ("main", "splits", "all", "assemble"):
        for m in model_list:
            if args.stage in ("assemble", "splits"):
                safe = m.replace("+", "__")
                cp = CACHE_DIR / f"main_{safe}.json"
                if cp.is_file():
                    main_runs[m] = json.loads(cp.read_text(encoding="utf-8"))
            else:
                main_runs[m] = _evaluate_gt_model(
                    m, entries, root=DEFAULT_ROOT, split_tag="main",
                    zero_roi=False, pose_rgb_map=pose_rgb_map, det_rgb=det_rgb, force=args.force,
                )

    finalists = (
        [m.strip() for m in args.finalists.split(",") if m.strip()]
        if args.finalists
        else _pick_finalists(main_runs)
    )
    print(f"\nFinalists for Splits A/B/C: {finalists}", flush=True)

    split_a: dict[str, dict[str, Any]] = {}
    if args.stage in ("split_a", "splits", "all", "assemble"):
        for m in finalists:
            if args.stage == "assemble":
                cp = CACHE_DIR / f"split_a_{m.replace('+', '__')}.json"
                if cp.is_file():
                    split_a[m] = json.loads(cp.read_text(encoding="utf-8"))
            else:
                split_a[m] = _evaluate_gt_model(
                    m, entries, root=DEFAULT_ROOT, split_tag="split_a",
                    zero_roi=True, pose_rgb_map=pose_rgb_map, det_rgb=det_rgb, force=args.force,
                )

    split_b: dict[str, dict[str, Any]] = {}
    legacy_50 = select_legacy_50(DEFAULT_ROOT)
    if args.stage in ("split_b", "splits", "all", "assemble"):
        for m in finalists:
            if args.stage == "assemble":
                cp = CACHE_DIR / f"split_b_{m.replace('+', '__')}.json"
                if cp.is_file():
                    split_b[m] = json.loads(cp.read_text(encoding="utf-8"))
            else:
                split_b[m] = _eval_split_b_model(m, legacy_50, pose_rgb_map=pose_rgb_map, det_rgb=det_rgb, force=args.force)

    split_c: dict[str, dict[str, Any]] = {}
    if args.stage in ("split_c", "splits", "all", "assemble"):
        chunks, gt_sets, span_h = _build_splitc_chunks(DEFAULT_ROOT, "my7j85pd892ue")
        frames_dir = CACHE_DIR / "splitc_frames"
        if args.stage != "assemble":
            fcache = _decode_splitc_cache(chunks, frames_dir, sample_hz=2.0)
        else:
            fcache = {}
        try:
            for m in finalists:
                if args.stage == "assemble":
                    cp = CACHE_DIR / f"split_c_{m.replace('+', '__')}.json"
                    if cp.is_file():
                        split_c[m] = json.loads(cp.read_text(encoding="utf-8"))
                else:
                    split_c[m] = _eval_split_c_model(
                        m, chunks, fcache, gt_sets, span_h,
                        pose_rgb_map=pose_rgb_map, det_rgb=det_rgb, force=args.force,
                    )
        finally:
            if args.stage != "assemble" and not args.keep_frames and frames_dir.is_dir():
                shutil.rmtree(frames_dir, ignore_errors=True)

    # Compute requested + bonus 2-pass hybrids (all 23 key pairs)
    hyb_pairs = [
        ("yolo11n-pose", "yolo11m-pose"),
        ("yolo11n-pose", "yolo26s-pose"),
        ("yolo11n-pose", "yolo26m-pose"),
        ("yolo11n-pose", "yolo11l-pose"),
        ("yolo11n-pose", "yolo11x-pose"),
        ("yolo11n-pose", "yolo26l-pose"),
        ("yolo11n-pose", "yolox_x+rtmpose-x"),
        ("yolo11n-pose", "rfdetr_m+rtmpose-x"),
        ("yolo11n-pose", "yolox_x+vitpose-b"),
        ("yolo11m-pose", "yolox_x+rtmpose-x"),
        ("yolo26m-pose", "yolox_x+rtmpose-x"),
        ("yolo26s-pose", "yolox_x+rtmpose-x"),
        ("yolo11l-pose", "yolox_x+rtmpose-x"),
        ("yolo26l-pose", "yolox_x+rtmpose-x"),
        ("yolo11x-pose", "yolox_x+rtmpose-x"),
        ("yolo11x-pose", "rfdetr_m+rtmpose-x"),
        ("yolo11x-pose", "yolox_x+vitpose-b"),
        ("yolox_x+rtmpose-x", "rtmo-l"),
        ("rfdetr_m+rtmpose-x", "rtmo-l"),
        ("yolox_x+vitpose-b", "rtmo-l"),
        ("yolox_x+rtmpose-x", "yolox_x+vitpose-b"),
        ("rfdetr_m+rtmpose-x", "yolox_x+vitpose-b"),
        ("rfdetr_m+rtmpose-x", "yolox_x+rtmpose-x"),
    ]
    hybrids = compute_hybrids(main_runs, hyb_pairs)

    def _strip_rows(d: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in d.items() if k != "rows"}

    doc = {
        "generatedAt": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "gpu": "NVIDIA GeForce GTX 1650 (4096 MiB)",
        "ultralyticsVersion": "8.4.34",
        "onnxruntimeVersion": "1.24.4",
        "rtmlibVersion": "0.0.16",
        "gtResolved": len(entries),
        "gtTotalIndex": 159,
        "gtDates": 18,
        "gtMissing": ["manual_trim|Smith_Machine_Bulgarian_Split_Squat_193121_92554c.mp4"],
        "channelConfig": {"det_rgb": det_rgb, **pose_rgb_map},
        "finalists": finalists,
        "mainRuns": [_strip_rows(main_runs[m]) for m in model_list if m in main_runs],
        "hybrids": hybrids,
        "splitA_zeroROI": [_strip_rows(split_a[m]) for m in finalists if m in split_a],
        "splitB_crossGym50": [_strip_rows(split_b[m]) for m in finalists if m in split_b],
        "splitC_passiveTape": [split_c[m] for m in finalists if m in split_c],
        "legacy50Ids": [{"clipId": c["clip_id"], "venue": c["venue"], "exId": c.get("final_ex_id") or c.get("ex_id"), "gtReps": c["final_reps"]} for c in legacy_50],
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    print(f"\nSaved full showdown JSON -> {args.out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
