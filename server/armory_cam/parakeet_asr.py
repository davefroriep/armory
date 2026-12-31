"""ONNX CPU ASR wrappers (Parakeet TDT v2 + Cohere Transcribe 2 Nano, INT8) for Dual-Brain voice.

Benchmarked across 294 real gym, room, natural-lookup, and acoustic-torture clips on i7-4790 CPU
with onnx-asr 0.14.0 (zero GPU VRAM):
- Parakeet TDT v2 INT8 (~294 ms median, ~783 MB RAM): Stage-1 fast Clicker PTT Dual-Brain partner.
- Cohere Transcribe 2 Nano INT8 (~553 ms median, ~775 MB RAM): Stage-1 PowerConf "Hey Jarvis" room &
  web-lookup partner + Clicker Stage-2 PowerConf room rescue (+11–22 pp under distant/noisy/muffled audio,
  10x lower room-command WER, 0/4 noise hallucinations).

Loaded lazily in background threads so server boot never stalls and safely degrades if absent.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

import numpy as np

log = logging.getLogger("armory.parakeet")

MODEL_ID = "nemo-parakeet-tdt-0.6b-v2"
COHERE_NANO_MODEL_ID = "istupakov/cohere-transcribe-2.0-nano-onnx"
# onnx-asr >= 0.14.0 raises AudioTooShortError below 100 ms (1,600 samples @ 16 kHz).
MIN_AUDIO_SAMPLES = 1_600


class ParakeetAsr:
    """Thread-safe lazy ONNX CPU ASR wrapper (defaults to NVIDIA Parakeet TDT v2 INT8)."""

    def __init__(
        self,
        model_id: str = MODEL_ID,
        *,
        quantization: str = "int8",
        recognize_kwargs: dict[str, Any] | None = None,
        display_name: str | None = None,
        thread_name: str = "armory-parakeet-load",
    ) -> None:
        self.model_id = model_id
        self.quantization = quantization
        self._rec_kwargs: dict[str, Any] = dict(recognize_kwargs or {})
        self.display_name = display_name or (
            "Parakeet TDT v2 (INT8 CPU)" if model_id == MODEL_ID else f"{model_id} ({quantization} CPU)"
        )
        self._thread_name = thread_name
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
                    quantization=self.quantization,
                    providers=["CPUExecutionProvider"],
                )
                # Warm up ONNX CPU runtime at typical command length (3.0 s) so first real command hits steady-state speed.
                _ = mdl.recognize(
                    1e-4 * np.random.randn(48_000).astype(np.float32),
                    sample_rate=16_000,
                    **self._rec_kwargs,
                )
                self._mdl = mdl
                self.error = None
                log.info("%s ready", self.display_name)
                return True
            except Exception as exc:  # noqa: BLE001
                self.error = f"{type(exc).__name__}: {exc}"
                self._mdl = None
                log.warning("%s unavailable (falling back): %s", self.display_name, self.error)
                return False

    def load_async(self) -> None:
        threading.Thread(target=self.load, name=self._thread_name, daemon=True).start()

    def recognize(self, audio16: np.ndarray) -> str:
        """Transcribe 16 kHz mono float32 audio (applying 130 Hz HPF + P85 RMS leveling) -> plain string."""
        if self._mdl is None:
            return ""
        arr = np.asarray(audio16, dtype=np.float32).reshape(-1)
        if arr.size < MIN_AUDIO_SAMPLES:
            return ""
        try:
            from .room_voice import prepare_remote_mic_audio
        except ImportError:  # pragma: no cover
            from room_voice import prepare_remote_mic_audio  # type: ignore[no-redef]
        cond = prepare_remote_mic_audio(arr)
        if cond.size < MIN_AUDIO_SAMPLES:
            return ""
        t0 = time.perf_counter()
        with self._lock:
            try:
                out = str(self._mdl.recognize(cond, sample_rate=16_000, **self._rec_kwargs) or "").strip()
            except ValueError as exc:
                # Defensive catch for onnx-asr >= 0.14.0 AudioTooShortError
                if type(exc).__name__ == "AudioTooShortError" or "below the minimum" in str(exc).lower():
                    out = ""
                else:
                    raise
        self.last_ms = (time.perf_counter() - t0) * 1000.0
        return out


class CohereNanoAsr(ParakeetAsr):
    """Cohere Transcribe 2 Nano (INT8, ONNX CPU, English-locked) for distant room mic & Hey Jarvis."""

    def __init__(self, model_id: str = COHERE_NANO_MODEL_ID) -> None:
        super().__init__(
            model_id=model_id,
            quantization="int8",
            recognize_kwargs={"language": "en"},
            display_name="Cohere Transcribe 2 Nano (INT8 CPU)",
            thread_name="armory-cohere-nano-load",
        )


_SINGLETON: ParakeetAsr | None = None
_SINGLETON_LOCK = threading.Lock()

_COHERE_SINGLETON: CohereNanoAsr | None = None
_COHERE_SINGLETON_LOCK = threading.Lock()


def get_parakeet() -> ParakeetAsr:
    global _SINGLETON
    with _SINGLETON_LOCK:
        if _SINGLETON is None:
            _SINGLETON = ParakeetAsr()
        return _SINGLETON


def get_cohere_nano() -> CohereNanoAsr:
    global _COHERE_SINGLETON
    with _COHERE_SINGLETON_LOCK:
        if _COHERE_SINGLETON is None:
            _COHERE_SINGLETON = CohereNanoAsr()
        return _COHERE_SINGLETON
