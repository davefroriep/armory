"""Pluggable COCO-17 pose backend adapter for Armory Fit & RackClip.

Unifies:
- **Ultralytics YOLO-Pose** (`yolo11n-pose.pt`, `yolo11x-pose.pt`, and any `.pt` pose model)
  with VRAM-safe batch chunking (`batch=8`, `batch=4` for `11x`/`11l`/`26l`) and GTX 1650
  FP32 enforcement (`half=False`).
- **Apache-2.0 ONNX Top-Down Stacks** (`rfdetr_m+rtmpose-x`, `yolox_x+rtmpose-x`, plus
  `yolox_x+vitpose-b` / `rfdetr_m+vitpose-b`) preserving D211-verified color channel orders:
    - RF-DETR-medium : RGB (`det_rgb=True`)
    - YOLOX-x        : BGR (`det_rgb=False`)
    - RTMPose-x      : BGR (`pose_rgb=False`)
    - ViTPose-B      : RGB (`pose_rgb=True`)
  and `CUDAExecutionProvider` with `arena_extend_strategy="kSameAsRequested"` (CPU fallback).

Every backend returns identical `PoseDetectionResult` objects exposing both direct NumPy
arrays (`boxes_xyxy`, `boxes_conf`, `keypoints_xy`, `keypoints_conf`, `keypoints_data`)
and Ultralytics-compatible `.boxes` / `.keypoints` shims so `lift_detector.py`,
`bar_tracker.py`, `clip_analytics.py`, and `rack_engine.py` share one code path.
"""

from __future__ import annotations

from collections import OrderedDict
import gc
import os
from pathlib import Path
import shutil
import site
import threading
import time
from typing import Any, Sequence

import cv2
import numpy as np

DEFAULT_CAM_ROOT = Path(os.environ.get("ARMORY_CAM_ROOT", r"S:\ArmoryCam"))
POSE_MODEL_DIR = DEFAULT_CAM_ROOT / "models" / "pose"
RTM_CACHE_DIR = Path.home() / ".cache" / "rtmlib" / "hub" / "checkpoints"
DEFAULT_LIVE_MODEL_NAME = "yolo11n-pose.pt"
DEFAULT_NIGHTLY_PASS2_MODEL_NAME = "yolo11x-pose.pt"

# Verified D211 channel orders (S:\ArmoryCam\audits\pose_showdown_2026_12_31.json)
VERIFIED_CHANNEL_RGB: dict[str, bool] = {
    "rfdetr": True,
    "yolox": False,
    "rtmpose": False,
    "vitpose": True,
}

# Verified D211 ONNX Runtime CUDA provider options (prevents 4 GB GTX 1650 arena blow-up)
ORT_CUDA_PROVIDER_OPTIONS: dict[str, Any] = {
    "device_id": 0,
    "arena_extend_strategy": "kSameAsRequested",
}

HEAVY_YOLO_TOKENS: tuple[str, ...] = ("11x", "11l", "26l", "26x")
STANDARD_POSE_BATCH_SIZE = 8
HEAVY_POSE_BATCH_SIZE = 4

_CUDA_DLL_LOCK = threading.Lock()
_CUDA_DLL_READY = False
_CUDA_DLL_HANDLES: list[Any] = []
_CUDA_DLL_REGISTERED: set[str] = set()

_YOLOX_X_FILENAME = "yolox_x_8xb8-300e_humanart-a39d44ed.onnx"
_RTMPOSE_X_FILENAME = "rtmpose-x_simcc-body7_pt-body7_700e-384x288-71d7b7e9_20230629.onnx"
_RFDETR_M_FILENAME = "rf-detr-medium.onnx"
_VITPOSE_B_FILENAME = "vitpose-b-coco.onnx"

COCO17_KEYPOINT_NAMES: tuple[str, ...] = (
    "nose",
    "left_eye",
    "right_eye",
    "left_ear",
    "right_ear",
    "left_shoulder",
    "right_shoulder",
    "left_elbow",
    "right_elbow",
    "left_wrist",
    "right_wrist",
    "left_hip",
    "right_hip",
    "left_knee",
    "right_knee",
    "left_ankle",
    "right_ankle",
)


def _locate_onnx_file(filename: str) -> Path:
    """Prefer `S:\\ArmoryCam\\models\\pose\\<file>`, falling back to rtmlib checkpoint cache."""
    for base in (POSE_MODEL_DIR, RTM_CACHE_DIR):
        cand = base / filename
        if cand.is_file():
            return cand
    return POSE_MODEL_DIR / filename


def _build_backend_registry() -> dict[str, dict[str, Any]]:
    return {
        "yolo11n-pose": {
            "name": "yolo11n-pose",
            "kind": "yolo",
            "license": "AGPL-3.0",
            "family": "Ultralytics",
            "path": str(POSE_MODEL_DIR / "yolo11n-pose.pt"),
            "max_batch": STANDARD_POSE_BATCH_SIZE,
            "role": "live_dvr",
        },
        "yolo11x-pose": {
            "name": "yolo11x-pose",
            "kind": "yolo",
            "license": "AGPL-3.0",
            "family": "Ultralytics",
            "path": str(POSE_MODEL_DIR / "yolo11x-pose.pt"),
            "max_batch": HEAVY_POSE_BATCH_SIZE,
            "role": "overnight_pass2",
        },
        "yolo11m-pose": {
            "name": "yolo11m-pose",
            "kind": "yolo",
            "license": "AGPL-3.0",
            "family": "Ultralytics",
            "path": str(POSE_MODEL_DIR / "yolo11m-pose.pt"),
            "max_batch": STANDARD_POSE_BATCH_SIZE,
            "role": "legacy_pass2",
        },
        "yolo11l-pose": {
            "name": "yolo11l-pose",
            "kind": "yolo",
            "license": "AGPL-3.0",
            "family": "Ultralytics",
            "path": str(POSE_MODEL_DIR / "yolo11l-pose.pt"),
            "max_batch": HEAVY_POSE_BATCH_SIZE,
            "role": "candidate",
        },
        "rfdetr_m+rtmpose-x": {
            "name": "rfdetr_m+rtmpose-x",
            "kind": "onnx_topdown",
            "license": "Apache-2.0",
            "family": "Roboflow+OpenMMLab",
            "det_type": "rfdetr",
            "det_file": _RFDETR_M_FILENAME,
            "det_size": (576, 576),
            "det_rgb": VERIFIED_CHANNEL_RGB["rfdetr"],
            "pose_type": "rtmpose",
            "pose_file": _RTMPOSE_X_FILENAME,
            "pose_size": (288, 384),
            "pose_rgb": VERIFIED_CHANNEL_RGB["rtmpose"],
            "max_batch": STANDARD_POSE_BATCH_SIZE,
            "role": "commercial_primary",
        },
        "yolox_x+rtmpose-x": {
            "name": "yolox_x+rtmpose-x",
            "kind": "onnx_topdown",
            "license": "Apache-2.0",
            "family": "Megvii+OpenMMLab",
            "det_type": "yolox",
            "det_file": _YOLOX_X_FILENAME,
            "det_size": (640, 640),
            "det_rgb": VERIFIED_CHANNEL_RGB["yolox"],
            "pose_type": "rtmpose",
            "pose_file": _RTMPOSE_X_FILENAME,
            "pose_size": (288, 384),
            "pose_rgb": VERIFIED_CHANNEL_RGB["rtmpose"],
            "max_batch": STANDARD_POSE_BATCH_SIZE,
            "role": "commercial_passive_tape",
        },
        "yolox_x+vitpose-b": {
            "name": "yolox_x+vitpose-b",
            "kind": "onnx_topdown",
            "license": "Apache-2.0",
            "family": "Megvii+ViTPose",
            "det_type": "yolox",
            "det_file": _YOLOX_X_FILENAME,
            "det_size": (640, 640),
            "det_rgb": VERIFIED_CHANNEL_RGB["yolox"],
            "pose_type": "vitpose",
            "pose_file": _VITPOSE_B_FILENAME,
            "pose_size": (192, 256),
            "pose_rgb": VERIFIED_CHANNEL_RGB["vitpose"],
            "max_batch": STANDARD_POSE_BATCH_SIZE,
            "role": "commercial_consensus_head",
        },
        "rfdetr_m+vitpose-b": {
            "name": "rfdetr_m+vitpose-b",
            "kind": "onnx_topdown",
            "license": "Apache-2.0",
            "family": "Roboflow+ViTPose",
            "det_type": "rfdetr",
            "det_file": _RFDETR_M_FILENAME,
            "det_size": (576, 576),
            "det_rgb": VERIFIED_CHANNEL_RGB["rfdetr"],
            "pose_type": "vitpose",
            "pose_file": _VITPOSE_B_FILENAME,
            "pose_size": (192, 256),
            "pose_rgb": VERIFIED_CHANNEL_RGB["vitpose"],
            "max_batch": STANDARD_POSE_BATCH_SIZE,
            "role": "commercial_consensus_head",
        },
    }


BACKEND_REGISTRY: dict[str, dict[str, Any]] = _build_backend_registry()

_ALIASES: dict[str, str] = {
    "yolo11n": "yolo11n-pose",
    "yolo11n-pose": "yolo11n-pose",
    "yolo11n-pose.pt": "yolo11n-pose",
    "yolo11x": "yolo11x-pose",
    "yolo11x-pose": "yolo11x-pose",
    "yolo11x-pose.pt": "yolo11x-pose",
    "yolo11m": "yolo11m-pose",
    "yolo11m-pose": "yolo11m-pose",
    "yolo11m-pose.pt": "yolo11m-pose",
    "yolo11l": "yolo11l-pose",
    "yolo11l-pose": "yolo11l-pose",
    "yolo11l-pose.pt": "yolo11l-pose",
    "rfdetr+rtmpose": "rfdetr_m+rtmpose-x",
    "rfdetr_m+rtmpose-x": "rfdetr_m+rtmpose-x",
    "yolox+rtmpose": "yolox_x+rtmpose-x",
    "yolox_x+rtmpose-x": "yolox_x+rtmpose-x",
    "yolox_x+vitpose-b": "yolox_x+vitpose-b",
    "rfdetr_m+vitpose-b": "rfdetr_m+vitpose-b",
}


def resolve_pose_batch_size(
    model_or_name: Any = None,
    *,
    default_batch: int = STANDARD_POSE_BATCH_SIZE,
) -> int:
    """Return VRAM-safe GPU batch size (`4` for `11x`/`11l`/`26l`, `8` standard).

    Prevents GTX 1650 (4 GB VRAM) WDDM shared-RAM thrashing on large frame batches
    such as `bar_tracker._inspect_smith_pose_and_tail` (up to ~66 full-HD frames).
    """
    req = max(1, int(default_batch))
    explicit = getattr(model_or_name, "max_batch", None)
    if isinstance(explicit, int) and explicit >= 1:
        return min(req, explicit)

    hints: list[str] = []
    if isinstance(model_or_name, (str, Path)):
        hints.append(str(model_or_name))
    elif model_or_name is not None:
        for attr in ("name", "backend_name", "model_name", "ckpt_path", "model_path"):
            v = getattr(model_or_name, attr, None)
            if v:
                hints.append(str(v))
        inner = getattr(model_or_name, "_model", None) or getattr(model_or_name, "_inner", None)
        if inner is not None:
            ck = getattr(inner, "ckpt_path", None)
            if ck:
                hints.append(str(ck))
    hay = " ".join(hints).lower()
    if any(tok in hay for tok in HEAVY_YOLO_TOKENS):
        return min(req, HEAVY_POSE_BATCH_SIZE)
    return min(req, STANDARD_POSE_BATCH_SIZE)


def predict_pose_chunked(
    model: Any,
    frames: Sequence[np.ndarray] | np.ndarray,
    *,
    device: str | None = None,
    imgsz: int | None = None,
    conf: float | None = None,
    half: bool = False,
    verbose: bool = False,
    batch_size: int | None = None,
    model_hint: str | Path | None = None,
) -> list[Any]:
    """Run `.predict()` in VRAM-safe chunks (`<=8` standard, `<=4` for `11x`/`11l`/`26l`).

    Works transparently with `PoseBackend` adapters, raw Ultralytics `YOLO` instances,
    and unit-test mock objects. Automatically retries on CPU if CUDA raises an error.
    """
    is_single = isinstance(frames, np.ndarray)
    img_list: list[np.ndarray] = [frames] if is_single else list(frames)
    if not img_list:
        return []

    eff_hint = model_hint if model_hint is not None else model
    cap_bs = resolve_pose_batch_size(
        eff_hint,
        default_batch=(batch_size if batch_size is not None else STANDARD_POSE_BATCH_SIZE),
    )
    if batch_size is not None:
        cap_bs = max(1, min(int(batch_size), cap_bs))

    base_kw: dict[str, Any] = {"verbose": verbose}
    if device is not None:
        base_kw["device"] = device
    if imgsz is not None:
        base_kw["imgsz"] = int(imgsz)
    if conf is not None:
        base_kw["conf"] = float(conf)
    if half is not None:
        base_kw["half"] = bool(half)

    out: list[Any] = []
    active_dev = device
    for i0 in range(0, len(img_list), cap_bs):
        chunk = img_list[i0 : i0 + cap_bs]
        call_kw = dict(base_kw)
        if active_dev is not None:
            call_kw["device"] = active_dev
        try:
            res = model.predict(chunk, **call_kw)
        except Exception:
            if active_dev is not None and active_dev != "cpu":
                active_dev = "cpu"
                cpu_kw = {k: v for k, v in call_kw.items() if k != "half"}
                cpu_kw["device"] = "cpu"
                res = model.predict(chunk, **cpu_kw)
            else:
                raise
        if res is None:
            continue
        if isinstance(res, (list, tuple)):
            out.extend(res)
        else:
            out.append(res)
    return out


# ---------------------------------------------------------------------------
# Identical COCO-17 result container (direct NumPy + Ultralytics-compatible shims)
# ---------------------------------------------------------------------------

class _TensorShim:
    """Lightweight array wrapper matching `torch.Tensor.cpu().numpy()` & indexed slicing."""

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
        val = self._arr[item]
        return _TensorShim(val) if isinstance(val, np.ndarray) else val

    def __array__(self, dtype: Any = None) -> np.ndarray:
        return np.asarray(self._arr, dtype=dtype) if dtype is not None else self._arr


class _BoxesShim:
    def __init__(self, xyxy: np.ndarray, conf: np.ndarray) -> None:
        self.xyxy = _TensorShim(np.asarray(xyxy, dtype=np.float32).reshape(-1, 4))
        self.conf = _TensorShim(np.asarray(conf, dtype=np.float32).reshape(-1))

    def __len__(self) -> int:
        return len(self.xyxy)


class _KeypointsShim:
    def __init__(self, xy: np.ndarray, conf: np.ndarray) -> None:
        xy_arr = np.asarray(xy, dtype=np.float32).reshape(-1, 17, 2)
        cf_arr = np.asarray(conf, dtype=np.float32).reshape(-1, 17)
        self.xy = _TensorShim(xy_arr)
        self.conf = _TensorShim(cf_arr)
        self.data = _TensorShim(np.concatenate([xy_arr, cf_arr[..., None]], axis=-1))

    def __len__(self) -> int:
        return len(self.xy)


class PoseDetectionResult:
    """Unified COCO-17 pose detection result for a single frame across YOLO & ONNX backends."""

    __slots__ = (
        "boxes_xyxy",
        "boxes_conf",
        "keypoints_xy",
        "keypoints_conf",
        "keypoints_data",
        "boxes",
        "keypoints",
    )

    def __init__(
        self,
        boxes_xyxy: np.ndarray,
        boxes_conf: np.ndarray,
        keypoints_xy: np.ndarray,
        keypoints_conf: np.ndarray,
    ) -> None:
        b_xyxy = np.asarray(boxes_xyxy, dtype=np.float32).reshape(-1, 4)
        b_conf = np.asarray(boxes_conf, dtype=np.float32).reshape(-1)
        k_xy = np.asarray(keypoints_xy, dtype=np.float32).reshape(-1, 17, 2)
        k_conf = np.asarray(keypoints_conf, dtype=np.float32).reshape(-1, 17)
        n = min(len(b_xyxy), len(b_conf), len(k_xy), len(k_conf))
        self.boxes_xyxy = b_xyxy[:n]
        self.boxes_conf = b_conf[:n]
        self.keypoints_xy = k_xy[:n]
        self.keypoints_conf = k_conf[:n]
        self.keypoints_data = np.concatenate([self.keypoints_xy, self.keypoints_conf[..., None]], axis=-1)
        if n == 0:
            self.boxes: _BoxesShim | None = None
            self.keypoints: _KeypointsShim | None = None
        else:
            self.boxes = _BoxesShim(self.boxes_xyxy, self.boxes_conf)
            self.keypoints = _KeypointsShim(self.keypoints_xy, self.keypoints_conf)

    @classmethod
    def empty(cls) -> "PoseDetectionResult":
        return cls(
            np.zeros((0, 4), dtype=np.float32),
            np.zeros((0,), dtype=np.float32),
            np.zeros((0, 17, 2), dtype=np.float32),
            np.zeros((0, 17), dtype=np.float32),
        )

    @classmethod
    def from_ultralytics(cls, res: Any) -> "PoseDetectionResult":
        """Convert one Ultralytics `Results` object into canonical `PoseDetectionResult`."""
        boxes = getattr(res, "boxes", None)
        kps = getattr(res, "keypoints", None)
        if boxes is None or kps is None or len(boxes) == 0 or len(kps) == 0:
            return cls.empty()
        b_xyxy = boxes.xyxy.cpu().numpy()
        b_conf = boxes.conf.cpu().numpy() if getattr(boxes, "conf", None) is not None else np.ones(len(b_xyxy), dtype=np.float32)
        k_xy = kps.xy.cpu().numpy()
        if getattr(kps, "conf", None) is not None:
            k_conf = kps.conf.cpu().numpy()
        elif getattr(kps, "data", None) is not None:
            k_data = kps.data.cpu().numpy()
            k_conf = k_data[..., 2] if k_data.shape[-1] >= 3 else np.ones(k_xy.shape[:2], dtype=np.float32)
        else:
            k_conf = np.ones(k_xy.shape[:2], dtype=np.float32)
        return cls(b_xyxy, b_conf, k_xy, k_conf)

    def __len__(self) -> int:
        return int(len(self.boxes_xyxy))


# ---------------------------------------------------------------------------
# Backend base & concrete implementations
# ---------------------------------------------------------------------------

def _resolve_torch_device(preferred: str | None = None) -> str:
    if preferred:
        return str(preferred)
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


class PoseBackend:
    """Common interface for all COCO-17 pose backends."""

    name: str = "base"
    kind: str = "base"
    license: str = "unknown"
    provider: str = "unknown"
    max_batch: int = STANDARD_POSE_BATCH_SIZE

    def __init__(self) -> None:
        self.infer_frames: int = 0
        self.infer_sec: float = 0.0
        self.det_sec: float = 0.0
        self.pose_sec: float = 0.0

    def reset_stats(self) -> None:
        self.infer_frames = 0
        self.infer_sec = 0.0
        self.det_sec = 0.0
        self.pose_sec = 0.0

    def infer_batch(
        self,
        frames_bgr: Sequence[np.ndarray],
        *,
        imgsz: int | None = 480,
        conf: float | None = 0.14,
        device: str | None = None,
    ) -> list[PoseDetectionResult]:
        raise NotImplementedError

    def predict(
        self,
        source: Any,
        *,
        imgsz: int | None = None,
        conf: float | None = None,
        device: str | None = None,
        half: bool = False,
        verbose: bool = False,
        batch_size: int | None = None,
        **kwargs: Any,
    ) -> list[PoseDetectionResult]:
        is_single = isinstance(source, np.ndarray)
        imgs = [source] if is_single else list(source)
        return self.infer_batch(imgs, imgsz=imgsz, conf=conf, device=device)

    def close(self) -> None:
        return None

    def info(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "kind": self.kind,
            "license": self.license,
            "provider": self.provider,
            "maxBatch": self.max_batch,
        }


class YoloPoseBackend(PoseBackend):
    """Ultralytics YOLO-Pose backend (`yolo11n-pose.pt`, `yolo11x-pose.pt`, etc.)."""

    kind = "yolo"
    license = "AGPL-3.0"

    def __init__(self, model_path: str | Path, *, device: str | None = None) -> None:
        super().__init__()
        self.model_path = Path(model_path)
        self.name = self.model_path.stem
        self.max_batch = resolve_pose_batch_size(self.model_path)
        self._device = _resolve_torch_device(device)
        self.provider = f"PyTorch:{self._device}"
        self._lock = threading.Lock()
        self._model = self._load_ultralytics(self.model_path)

    @property
    def ckpt_path(self) -> str:
        return str(self.model_path)

    @staticmethod
    def _load_ultralytics(target: Path) -> Any:
        # Ultralytics patches cv2.imread globally on import, breaking IMREAD_GRAYSCALE shape.
        _orig_imread = cv2.imread
        try:
            from ultralytics import YOLO  # type: ignore
        finally:
            cv2.imread = _orig_imread

        if not target.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            model_name = target.name if target.name.endswith(".pt") else DEFAULT_LIVE_MODEL_NAME
            tmp = YOLO(model_name)
            ckpt = Path(getattr(tmp, "ckpt_path", model_name))
            if ckpt.is_file() and ckpt.resolve() != target.resolve():
                shutil.copy2(ckpt, target)
            return tmp
        return YOLO(str(target))

    def _run_predict(
        self,
        imgs: list[np.ndarray],
        *,
        imgsz: int | None = None,
        conf: float | None = None,
        device: str | None = None,
        verbose: bool = False,
        batch_size: int | None = None,
    ) -> list[PoseDetectionResult]:
        if not imgs:
            return []
        bs = self.max_batch if batch_size is None else max(1, min(int(batch_size), self.max_batch))
        dev = device or self._device
        out: list[PoseDetectionResult] = []
        t0 = time.perf_counter()
        with self._lock:
            if self._model is None:
                self._model = self._load_ultralytics(self.model_path)
            for i0 in range(0, len(imgs), bs):
                chunk = imgs[i0 : i0 + bs]
                # GTX 1650 (Turing) produces NaN/0 detections with half=True; keep FP32
                kw: dict[str, Any] = {"device": dev, "half": False, "verbose": verbose}
                if imgsz is not None:
                    kw["imgsz"] = int(imgsz)
                if conf is not None:
                    kw["conf"] = float(conf)
                try:
                    raw_res = self._model.predict(chunk, **kw)
                except Exception:
                    if dev != "cpu":
                        dev = "cpu"
                        cpu_kw = {k: v for k, v in kw.items() if k != "half"}
                        cpu_kw["device"] = "cpu"
                        raw_res = self._model.predict(chunk, **cpu_kw)
                    else:
                        raise
                for r in raw_res:
                    out.append(PoseDetectionResult.from_ultralytics(r))
        self.infer_sec += time.perf_counter() - t0
        self.infer_frames += len(imgs)
        return out

    def infer_batch(
        self,
        frames_bgr: Sequence[np.ndarray],
        *,
        imgsz: int | None = None,
        conf: float | None = None,
        device: str | None = None,
    ) -> list[PoseDetectionResult]:
        return self._run_predict(
            list(frames_bgr),
            imgsz=imgsz,
            conf=conf,
            device=device,
            verbose=False,
        )

    def predict(
        self,
        source: Any,
        *,
        imgsz: int | None = None,
        conf: float | None = None,
        device: str | None = None,
        half: bool = False,
        verbose: bool = False,
        batch_size: int | None = None,
        **kwargs: Any,
    ) -> list[PoseDetectionResult]:
        is_single = isinstance(source, np.ndarray)
        imgs = [source] if is_single else list(source)
        return self._run_predict(
            imgs,
            imgsz=imgsz,
            conf=conf,
            device=device,
            verbose=verbose,
            batch_size=batch_size,
        )

    def close(self) -> None:
        with self._lock:
            self._model = None
        gc.collect()
        try:
            import torch  # type: ignore

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass


def _ensure_ort_cuda_dlls() -> list[str]:
    """Register CUDA 12 / cuDNN 9 DLL directories so cold-start ONNX Runtime binds CUDA without importing torch."""
    global _CUDA_DLL_READY
    with _CUDA_DLL_LOCK:
        if _CUDA_DLL_READY:
            return sorted(_CUDA_DLL_REGISTERED)
        roots: list[str] = []
        try:
            u = site.getusersitepackages()
            if u:
                roots.append(str(u))
        except Exception:
            pass
        try:
            roots.extend(str(p) for p in site.getsitepackages())
        except Exception:
            pass

        cand_dirs: list[Path] = []
        for root in dict.fromkeys(roots):
            rp = Path(root)
            nv = rp / "nvidia"
            if nv.is_dir():
                for bin_dir in sorted(nv.glob("*/bin")):
                    if bin_dir.is_dir():
                        cand_dirs.append(bin_dir)
            torch_lib = rp / "torch" / "lib"
            if torch_lib.is_dir():
                cand_dirs.append(torch_lib)

        path_parts = os.environ.get("PATH", "").split(os.pathsep) if os.environ.get("PATH") else []
        for d in cand_dirs:
            s_dir = str(d)
            if s_dir not in _CUDA_DLL_REGISTERED:
                _CUDA_DLL_REGISTERED.add(s_dir)
                if hasattr(os, "add_dll_directory"):
                    try:
                        _CUDA_DLL_HANDLES.append(os.add_dll_directory(s_dir))
                    except OSError:
                        pass
            if s_dir not in path_parts:
                path_parts.insert(0, s_dir)
        if path_parts:
            os.environ["PATH"] = os.pathsep.join(path_parts)

        try:
            import onnxruntime as ort  # type: ignore

            preload = getattr(ort, "preload_dlls", None)
            if callable(preload):
                try:
                    preload(cuda=True, cudnn=True)
                except TypeError:
                    preload()
        except Exception:
            pass

        _CUDA_DLL_READY = True
        return sorted(_CUDA_DLL_REGISTERED)


def build_ort_providers(device: str | None = None) -> list[Any]:
    """Return verified ONNX Runtime provider list (`CUDAExecutionProvider` w/ `kSameAsRequested` + CPU)."""
    if device is not None and str(device).strip().lower() == "cpu":
        return ["CPUExecutionProvider"]
    return [
        ("CUDAExecutionProvider", dict(ORT_CUDA_PROVIDER_OPTIONS)),
        "CPUExecutionProvider",
    ]


def _make_ort_session(onnx_path: str | Path, *, device: str | None = None) -> Any:
    if device is None or str(device).strip().lower() != "cpu":
        _ensure_ort_cuda_dlls()
    import onnxruntime as ort  # type: ignore

    p = Path(onnx_path)
    if not p.is_file():
        raise FileNotFoundError(f"ONNX model not found: {p}")
    so = ort.SessionOptions()
    so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    so.log_severity_level = 3
    providers = build_ort_providers(device=device)
    return ort.InferenceSession(str(p), sess_options=so, providers=providers)


def _make_det_tool(
    det_type: str,
    det_path: Path,
    det_size: tuple[int, int],
    *,
    det_rgb: bool,
    device: str | None = None,
) -> Any:
    from rtmlib.tools.object_detection.rfdetr import RFDETR, bbox_cxcywh_to_xyxy, sigmoid  # type: ignore
    from rtmlib.tools.object_detection.yolox import YOLOX  # type: ignore

    sess = _make_ort_session(det_path, device=device)
    active_prov = sess.get_providers()[0]

    if det_type == "yolox":
        obj = object.__new__(YOLOX)
        obj.onnx_model = str(det_path)
        obj.model_input_size = det_size
        obj.mean = None
        obj.std = None
        obj.backend = "onnxruntime"
        obj.device = "cpu" if active_prov == "CPUExecutionProvider" else "cuda"
        obj.session = sess
        obj.det_mode = "human"
        obj.nms_thr = 0.45
        obj.score_thr = 0.30
        obj._rgb = bool(det_rgb)
        obj._prov = active_prov
        obj._in_name = sess.get_inputs()[0].name
        obj._out_names = [o.name for o in sess.get_outputs()]

        def _detect_yolox(img_bgr: np.ndarray, conf_thr: float = 0.25) -> tuple[np.ndarray, np.ndarray]:
            img_in = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB) if obj._rgb else img_bgr
            pad_img, ratio = obj.preprocess(img_in)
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

        obj._detect_fn = _detect_yolox
        return obj

    if det_type == "rfdetr":
        obj = object.__new__(RFDETR)
        obj.onnx_model = str(det_path)
        obj.model_input_size = det_size
        obj.mean = np.array((0.485, 0.456, 0.406), dtype=np.float32)
        obj.std = np.array((0.229, 0.224, 0.225), dtype=np.float32)
        obj.backend = "onnxruntime"
        obj.device = "cpu" if active_prov == "CPUExecutionProvider" else "cuda"
        obj.session = sess
        obj.det_mode = "human"
        obj.score_thr = 0.30
        obj.num_select = 300
        obj._rgb = bool(det_rgb)
        obj._prov = active_prov
        obj._in_name = sess.get_inputs()[0].name
        obj._out_names = [o.name for o in sess.get_outputs()]

        def _detect_rfdetr(img_bgr: np.ndarray, conf_thr: float = 0.30) -> tuple[np.ndarray, np.ndarray]:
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
            b_xyxy[:, [0, 2]] = np.clip(b_xyxy[:, [0, 2]], 0.0, w)
            b_xyxy[:, [1, 3]] = np.clip(b_xyxy[:, [1, 3]], 0.0, h)
            sc = person_probs[keep].astype(np.float32)
            order = np.argsort(-sc)
            return b_xyxy[order[:8]].astype(np.float32), sc[order[:8]]

        obj._detect_fn = _detect_rfdetr
        return obj

    raise ValueError(f"Unsupported det_type={det_type}")


def _make_pose_tool(
    pose_type: str,
    pose_path: Path,
    pose_size: tuple[int, int],
    *,
    pose_rgb: bool,
    device: str | None = None,
) -> Any:
    from rtmlib.tools.pose_estimation.rtmpose import RTMPose  # type: ignore
    from rtmlib.tools.pose_estimation.vitpose import ViTPose  # type: ignore

    sess = _make_ort_session(pose_path, device=device)
    active_prov = sess.get_providers()[0]

    if pose_type == "rtmpose":
        obj = object.__new__(RTMPose)
        obj.onnx_model = str(pose_path)
        obj.model_input_size = pose_size
        obj.mean = np.array((123.675, 116.28, 103.53), dtype=np.float32)
        obj.std = np.array((58.395, 57.12, 57.375), dtype=np.float32)
        obj.to_openpose = False
        obj.backend = "onnxruntime"
        obj.device = "cpu" if active_prov == "CPUExecutionProvider" else "cuda"
        obj.session = sess
        obj._rgb = bool(pose_rgb)
        obj._prov = active_prov
        obj._in_name = sess.get_inputs()[0].name
        obj._out_names = [o.name for o in sess.get_outputs()]
        return obj

    if pose_type == "vitpose":
        obj = object.__new__(ViTPose)
        obj.onnx_model = str(pose_path)
        obj.model_input_size = pose_size
        obj.mean = np.array((123.675, 116.28, 103.53), dtype=np.float32)
        obj.std = np.array((58.395, 57.12, 57.375), dtype=np.float32)
        obj.to_openpose = False
        obj.backend = "onnxruntime"
        obj.device = "cpu" if active_prov == "CPUExecutionProvider" else "cuda"
        obj.session = sess
        obj._rgb = bool(pose_rgb)
        obj._prov = active_prov
        obj._in_name = sess.get_inputs()[0].name
        obj._out_names = [o.name for o in sess.get_outputs()]
        return obj

    raise ValueError(f"Unsupported pose_type={pose_type}")


class OnnxTopDownPoseBackend(PoseBackend):
    """Apache-2.0 Top-Down ONNX Pose backend (`rfdetr_m+rtmpose-x`, `yolox_x+rtmpose-x`, `...+vitpose-b`)."""

    kind = "onnx_topdown"
    license = "Apache-2.0"

    def __init__(
        self,
        spec: dict[str, Any],
        *,
        device: str | None = None,
        max_persons_per_frame: int = 5,
    ) -> None:
        super().__init__()
        self.spec = dict(spec)
        self.name = str(spec["name"])
        self.det_type = str(spec["det_type"])
        self.pose_type = str(spec["pose_type"])
        self.det_rgb = bool(spec.get("det_rgb", VERIFIED_CHANNEL_RGB.get(self.det_type, False)))
        self.pose_rgb = bool(spec.get("pose_rgb", VERIFIED_CHANNEL_RGB.get(self.pose_type, False)))
        self.max_batch = int(spec.get("max_batch", STANDARD_POSE_BATCH_SIZE))
        self.max_persons_per_frame = max(1, int(max_persons_per_frame))

        det_path = Path(spec["det_path"]) if spec.get("det_path") else _locate_onnx_file(str(spec["det_file"]))
        pose_path = Path(spec["pose_path"]) if spec.get("pose_path") else _locate_onnx_file(str(spec["pose_file"]))
        self.det_path = det_path
        self.pose_path = pose_path

        self._device_pref = device
        self._lock = threading.Lock()
        self._init_sessions(device=device)

    def _init_sessions(self, *, device: str | None = None) -> None:
        self.det = _make_det_tool(
            self.det_type,
            self.det_path,
            tuple(self.spec["det_size"]),
            det_rgb=self.det_rgb,
            device=device,
        )
        self.pose = _make_pose_tool(
            self.pose_type,
            self.pose_path,
            tuple(self.spec["pose_size"]),
            pose_rgb=self.pose_rgb,
            device=device,
        )
        self.provider = f"ORT:{self.det._prov}+{self.pose._prov}"

    def _run_topdown_locked(
        self,
        imgs: list[np.ndarray],
        *,
        det_thr: float,
        bs: int,
    ) -> list[PoseDetectionResult]:
        all_boxes: list[np.ndarray] = []
        all_scores: list[np.ndarray] = []
        crop_inputs: list[np.ndarray] = []
        crop_meta: list[tuple[int, np.ndarray, np.ndarray]] = []

        td0 = time.perf_counter()
        for fi, img_bgr in enumerate(imgs):
            boxes, scores = self.det._detect_fn(img_bgr, conf_thr=det_thr)
            if len(boxes) > self.max_persons_per_frame:
                order = np.argsort(-scores)[: self.max_persons_per_frame]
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

        per_frame_kxy: list[list[np.ndarray]] = [[] for _ in imgs]
        per_frame_kcf: list[list[np.ndarray]] = [[] for _ in imgs]
        tp0 = time.perf_counter()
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

        results: list[PoseDetectionResult] = []
        for fi in range(len(imgs)):
            b = all_boxes[fi]
            s = all_scores[fi]
            if len(b) == 0 or not per_frame_kxy[fi]:
                results.append(PoseDetectionResult.empty())
            else:
                results.append(
                    PoseDetectionResult(
                        b,
                        s,
                        np.stack(per_frame_kxy[fi], axis=0),
                        np.stack(per_frame_kcf[fi], axis=0),
                    )
                )
        return results

    def infer_batch(
        self,
        frames_bgr: Sequence[np.ndarray],
        *,
        imgsz: int | None = 480,
        conf: float | None = 0.14,
        device: str | None = None,
        batch_size: int | None = None,
    ) -> list[PoseDetectionResult]:
        imgs = list(frames_bgr)
        if not imgs:
            return []
        eff_conf = 0.14 if conf is None else float(conf)
        det_thr = 0.30 if self.det_type == "rfdetr" else max(0.22, eff_conf)
        bs = self.max_batch if batch_size is None else max(1, min(int(batch_size), self.max_batch))
        t_start = time.perf_counter()

        with self._lock:
            if self.det is None or self.pose is None:
                self._init_sessions(device=device or self._device_pref)
            elif device is not None and str(device).strip().lower() == "cpu" and "CUDA" in self.provider:
                self._init_sessions(device="cpu")
            try:
                results = self._run_topdown_locked(imgs, det_thr=det_thr, bs=bs)
            except Exception:
                if "CUDA" in self.provider:
                    self._init_sessions(device="cpu")
                    results = self._run_topdown_locked(imgs, det_thr=det_thr, bs=bs)
                else:
                    raise

        self.infer_sec += time.perf_counter() - t_start
        self.infer_frames += len(imgs)
        return results

    def predict(
        self,
        source: Any,
        *,
        imgsz: int | None = None,
        conf: float | None = None,
        device: str | None = None,
        half: bool = False,
        verbose: bool = False,
        batch_size: int | None = None,
        **kwargs: Any,
    ) -> list[PoseDetectionResult]:
        is_single = isinstance(source, np.ndarray)
        imgs = [source] if is_single else list(source)
        return self.infer_batch(imgs, imgsz=imgsz, conf=conf, device=device, batch_size=batch_size)

    def close(self) -> None:
        with self._lock:
            try:
                if getattr(self, "det", None) is not None:
                    self.det.session = None
                if getattr(self, "pose", None) is not None:
                    self.pose.session = None
            except Exception:
                pass
            self.det = None
            self.pose = None
        gc.collect()

    def info(self) -> dict[str, Any]:
        return {
            **super().info(),
            "detType": self.det_type,
            "detRgb": self.det_rgb,
            "poseType": self.pose_type,
            "poseRgb": self.pose_rgb,
            "cudaArenaStrategy": ORT_CUDA_PROVIDER_OPTIONS["arena_extend_strategy"],
        }


# ---------------------------------------------------------------------------
# Spec resolution, factory & process cache
# ---------------------------------------------------------------------------

_BACKEND_LOCK = threading.RLock()
_BACKEND_CACHE: OrderedDict[str, PoseBackend] = OrderedDict()
_DEFAULT_LOW_VRAM_CACHE_MAX = 2
_DEFAULT_HIGH_VRAM_CACHE_MAX = 4


def _resolve_max_cached_backends() -> int:
    """Return VRAM-safe LRU backend cap (`2` on <=6 GB GPUs like GTX 1650, `4` on >=10 GB GPUs)."""
    env_raw = os.environ.get("ARMORY_POSE_CACHE_MAX", "").strip()
    if env_raw:
        try:
            return max(1, int(env_raw))
        except ValueError:
            pass
    try:
        import torch  # type: ignore

        if torch.cuda.is_available():
            total_b = int(torch.cuda.get_device_properties(0).total_memory)
            if total_b >= 10 * 1024 * 1024 * 1024:
                return _DEFAULT_HIGH_VRAM_CACHE_MAX
    except Exception:
        pass
    return _DEFAULT_LOW_VRAM_CACHE_MAX


def _is_heavy_backend(entry: dict[str, Any] | PoseBackend) -> bool:
    if isinstance(entry, PoseBackend):
        return entry.kind == "onnx_topdown" or entry.name != "yolo11n-pose"
    return entry.get("kind") == "onnx_topdown" or str(entry.get("name") or "") != "yolo11n-pose"


def _evict_cache_locked(max_keep: int, *, incoming_heavy: bool = False) -> None:
    """Evict LRU cached backends down to `max_keep` (keeping <=1 heavy/ONNX resident on <=6 GB GPUs)."""
    evicted: list[PoseBackend] = []
    # On <=6 GB GPUs (max_keep <= 1 before adding incoming heavy), never hold 2 heavy/ONNX models simultaneously
    if incoming_heavy and _resolve_max_cached_backends() <= _DEFAULT_LOW_VRAM_CACHE_MAX:
        for k in list(_BACKEND_CACHE.keys()):
            b = _BACKEND_CACHE[k]
            if _is_heavy_backend(b):
                evicted.append(_BACKEND_CACHE.pop(k))
    while len(_BACKEND_CACHE) > max(0, max_keep):
        victim_key: str | None = None
        for k, b in _BACKEND_CACHE.items():
            if b.name != "yolo11n-pose":
                victim_key = k
                break
        if victim_key is None:
            victim_key = next(iter(_BACKEND_CACHE))
        evicted.append(_BACKEND_CACHE.pop(victim_key))

    for b in evicted:
        try:
            b.close()
        except Exception:
            pass
    if evicted:
        gc.collect()
        try:
            import torch  # type: ignore

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass


def normalize_backend_name(spec: str | Path | None = None) -> str:
    """Resolve backend name from explicit arg, `ARMORY_POSE_BACKEND`, `ARMORY_POSE_MODEL`, or live default."""
    if spec is None or not str(spec).strip():
        raw = (os.environ.get("ARMORY_POSE_BACKEND") or os.environ.get("ARMORY_POSE_MODEL") or DEFAULT_LIVE_MODEL_NAME).strip()
    else:
        raw = str(spec).strip()
    low = raw.lower()
    if low in _ALIASES:
        return _ALIASES[low]
    # Also check basename alias (e.g. `S:\ArmoryCam\models\pose\yolo11x-pose.pt`)
    base_low = Path(raw).name.lower()
    if base_low in _ALIASES and not Path(raw).is_absolute():
        return _ALIASES[base_low]
    return raw


def is_registered_backend(spec: str | Path | None) -> bool:
    """True only when `spec` resolves to a known registered backend in `BACKEND_REGISTRY` (HTTP API whitelist)."""
    if spec is None or not str(spec).strip():
        return False
    raw = str(spec).strip()
    if any(sep in raw for sep in ("/", "\\", "..", "\x00")):
        return False
    norm = _ALIASES.get(raw.lower(), raw)
    return norm in BACKEND_REGISTRY


def is_onnx_backend_spec(spec: str | Path | None) -> bool:
    """True when `spec` refers to a registered Apache-2.0 ONNX backend."""
    if spec is None or not str(spec).strip():
        return False
    norm = normalize_backend_name(spec)
    entry = BACKEND_REGISTRY.get(norm)
    return bool(entry and entry.get("kind") == "onnx_topdown")


def resolve_backend_spec(spec: str | Path | None = None) -> dict[str, Any]:
    """Return full normalized backend descriptor dict for a model name or `.pt` file path."""
    raw = str(spec).strip() if (spec is not None and str(spec).strip()) else ""
    if not raw:
        raw = (os.environ.get("ARMORY_POSE_BACKEND") or os.environ.get("ARMORY_POSE_MODEL") or DEFAULT_LIVE_MODEL_NAME).strip()
    low = raw.lower()
    norm = _ALIASES.get(low, raw)
    if norm in BACKEND_REGISTRY:
        entry = dict(BACKEND_REGISTRY[norm])
        if entry["kind"] == "onnx_topdown":
            entry["det_path"] = str(_locate_onnx_file(entry["det_file"]))
            entry["pose_path"] = str(_locate_onnx_file(entry["pose_file"]))
        return entry

    # Arbitrary `.pt` file path (absolute or relative to POSE_MODEL_DIR)
    p = Path(raw)
    if not p.is_absolute() and p.parent == Path("."):
        p = POSE_MODEL_DIR / p.name
    return {
        "name": p.stem,
        "kind": "yolo",
        "license": "AGPL-3.0",
        "family": "Ultralytics",
        "path": str(p),
        "max_batch": resolve_pose_batch_size(p),
        "role": "custom_yolo",
    }


def get_pose_backend(
    spec: str | Path | None = None,
    *,
    device: str | None = None,
    use_cache: bool = True,
) -> PoseBackend:
    """Instantiate (or return LRU-cached) `PoseBackend` for Ultralytics YOLO or Apache-2.0 ONNX."""
    resolved = resolve_backend_spec(spec)
    cache_key = f"{resolved['kind']}|{resolved.get('path') or resolved['name']}|{device or 'auto'}"
    if not use_cache:
        if resolved["kind"] == "yolo":
            return YoloPoseBackend(resolved["path"], device=device)
        if resolved["kind"] == "onnx_topdown":
            return OnnxTopDownPoseBackend(resolved, device=device)
        raise ValueError(f"Unsupported pose backend kind={resolved.get('kind')}")

    with _BACKEND_LOCK:
        cached = _BACKEND_CACHE.get(cache_key)
        if cached is not None:
            _BACKEND_CACHE.move_to_end(cache_key)
            return cached

        # Evict BEFORE loading the new backend so two heavy models never overlap in 4 GB VRAM
        max_cap = _resolve_max_cached_backends()
        inc_heavy = _is_heavy_backend(resolved)
        if len(_BACKEND_CACHE) >= max_cap or (inc_heavy and max_cap <= _DEFAULT_LOW_VRAM_CACHE_MAX):
            _evict_cache_locked(max_cap - 1, incoming_heavy=inc_heavy)

        if resolved["kind"] == "yolo":
            backend: PoseBackend = YoloPoseBackend(resolved["path"], device=device)
        elif resolved["kind"] == "onnx_topdown":
            backend = OnnxTopDownPoseBackend(resolved, device=device)
        else:
            raise ValueError(f"Unsupported pose backend kind={resolved.get('kind')}")

        _BACKEND_CACHE[cache_key] = backend
        _BACKEND_CACHE.move_to_end(cache_key)
        return backend


def clear_pose_backend_cache() -> None:
    """Close and release all cached pose backends and reclaim CUDA VRAM."""
    with _BACKEND_LOCK:
        items = list(_BACKEND_CACHE.values())
        _BACKEND_CACHE.clear()
    for b in items:
        try:
            b.close()
        except Exception:
            pass
    gc.collect()
    try:
        import torch  # type: ignore

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass


def list_available_backends() -> list[dict[str, Any]]:
    """Report registered pose backends, licenses, verified channel config, and on-disk readiness."""
    rows: list[dict[str, Any]] = []
    for name, entry in BACKEND_REGISTRY.items():
        if entry["kind"] == "yolo":
            p = Path(entry["path"])
            ready = p.is_file()
            rows.append({
                "name": name,
                "kind": entry["kind"],
                "license": entry["license"],
                "family": entry["family"],
                "role": entry["role"],
                "maxBatch": entry["max_batch"],
                "ready": ready,
                "weightsPath": str(p),
            })
        else:
            dp = _locate_onnx_file(entry["det_file"])
            pp = _locate_onnx_file(entry["pose_file"])
            rows.append({
                "name": name,
                "kind": entry["kind"],
                "license": entry["license"],
                "family": entry["family"],
                "role": entry["role"],
                "maxBatch": entry["max_batch"],
                "ready": dp.is_file() and pp.is_file(),
                "detType": entry["det_type"],
                "detRgb": bool(entry["det_rgb"]),
                "poseType": entry["pose_type"],
                "poseRgb": bool(entry["pose_rgb"]),
                "cudaArenaStrategy": ORT_CUDA_PROVIDER_OPTIONS["arena_extend_strategy"],
                "detPath": str(dp),
                "posePath": str(pp),
            })
    return rows
