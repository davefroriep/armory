"""NVIDIA Parakeet TDT v2 (INT8, ONNX CPU) ASR wrapper for dual-brain room/clicker voice.

Measured across 40 real gym clips: ~368 ms per clip on i7-4790 CPU, +8 MiB GPU VRAM, 0/4 silence false alarms,
and 5/7 on un-ducked loud music clips (even before MK2 NLMS or Kim). Loaded lazily in background thread
so server boot never stalls and safely degrades if onnx_asr/model is absent.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

import numpy as np

log = logging.getLogger("armory.parakeet")

MODEL_ID = "nemo-parakeet-tdt-0.6b-v2"


class ParakeetAsr:
    def __init__(self, model_id: str = MODEL_ID) -> None:
        self.model_id = model_id
        self._mdl: Any | None = None
        self._lock = threading.Lock()
        self._load_lock = threading.Lock()
        self.error: str | None = None
        self.last_ms = 0.0

    @property
    def ready(self) -> bool:
        return self._mdl is not None

    def load(self) -> bool:
        if self._mdl is not None:
            return True
        with self._load_lock:
            if self._mdl is not None:
                return True
            try:
                import onnx_asr

                mdl = onnx_asr.load_model(
                    self.model_id,
                    quantization="int8",
                    providers=["CPUExecutionProvider"],
                )
                # Warm up ONNX CPU runtime at typical command length (3.0 s) so first real command hits ~370 ms
                _ = mdl.recognize(
                    1e-4 * np.random.randn(48_000).astype(np.float32),
                    sample_rate=16_000,
                )
                self._mdl = mdl
                self.error = None
                log.info("Parakeet TDT v2 (INT8 CPU) ready")
                return True
            except Exception as exc:  # noqa: BLE001
                self.error = f"{type(exc).__name__}: {exc}"
                self._mdl = None
                log.warning("Parakeet TDT v2 unavailable (falling back to Whisper-only): %s", self.error)
                return False

    def load_async(self) -> None:
        threading.Thread(target=self.load, name="armory-parakeet-load", daemon=True).start()

    def recognize(self, audio16: np.ndarray) -> str:
        """Transcribe 16 kHz mono float32 audio (applying 130 Hz HPF + P85 RMS leveling) -> plain string."""
        if self._mdl is None:
            return ""
        arr = np.asarray(audio16, dtype=np.float32).reshape(-1)
        if arr.size == 0:
            return ""
        try:
            from .room_voice import prepare_remote_mic_audio
        except ImportError:  # pragma: no cover
            from room_voice import prepare_remote_mic_audio  # type: ignore[no-redef]
        cond = prepare_remote_mic_audio(arr)
        t0 = time.perf_counter()
        with self._lock:
            out = str(self._mdl.recognize(cond, sample_rate=16_000) or "").strip()
        self.last_ms = (time.perf_counter() - t0) * 1000.0
        return out


_SINGLETON: ParakeetAsr | None = None
_SINGLETON_LOCK = threading.Lock()


def get_parakeet() -> ParakeetAsr:
    global _SINGLETON
    with _SINGLETON_LOCK:
        if _SINGLETON is None:
            _SINGLETON = ParakeetAsr()
        return _SINGLETON
