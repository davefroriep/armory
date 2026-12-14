"""Kim_Vocal_2 (MDX-Net, ONNX) vocal stripper for loud-music rescue.

Measured on Dave's real gym clips (GTX 1650, batch=1): ~480 ms per <=4.5 s clip, +18 dB music suppression.
Never run at batch>1 (5.5 GB RAM blow-up on 4 GB VRAM).  Loaded lazily in a background thread so boot is unaffected.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path

import numpy as np

log = logging.getLogger("armory.vocal_ai")

MODEL_PATH = Path(os.environ.get("ARMORY_KIM_MODEL", r"S:\ArmoryCam\models\Kim_Vocal_2.onnx"))
_N_FFT, _HOP, _DIM_F, _DIM_T = 6144, 1024, 3072, 256
_CHUNK_44K = (_DIM_T - 1) * _HOP
_CHUNK_16K = int(_CHUNK_44K * 160 / 441) - 800  # ~5.5 s, safely inside one model window


class VocalStripper:
    def __init__(self, model_path: Path | None = None) -> None:
        self.model_path = Path(model_path or MODEL_PATH)
        self._sess = None
        self._win = None
        self._lock = threading.Lock()       # serialises GPU use (batch=1 only)
        self._load_lock = threading.Lock()
        self.error: str | None = None
        self.provider = ""
        self.last_ms = 0.0

    @property
    def ready(self) -> bool:
        return self._sess is not None

    def load(self) -> bool:
        if self._sess is not None:
            return True
        with self._load_lock:
            if self._sess is not None:
                return True
            if not self.model_path.is_file():
                self.error = f"missing model {self.model_path}"
                return False
            try:
                try:
                    from .room_voice import _register_cuda_dll_dirs
                except ImportError:  # pragma: no cover
                    from room_voice import _register_cuda_dll_dirs  # type: ignore
                _register_cuda_dll_dirs()
                import onnxruntime as ort
                import torch

                providers: list = [
                    ("CUDAExecutionProvider", {
                        "gpu_mem_limit": 1_200_000_000,
                        "arena_extend_strategy": "kSameAsRequested",
                    }),
                    "CPUExecutionProvider",
                ]
                so = ort.SessionOptions()
                so.log_severity_level = 3
                sess = ort.InferenceSession(str(self.model_path), sess_options=so, providers=providers)
                self._win = torch.hann_window(_N_FFT, periodic=True)
                self.provider = sess.get_providers()[0]
                self._sess = sess
                self.error = None
                # warm-up (first CUDA call compiles kernels)
                self.strip(np.zeros(16000, dtype=np.float32) + 1e-4 * np.random.randn(16000).astype(np.float32))
                log.info("Kim_Vocal_2 ready (%s), warm-up %.0f ms", self.provider, self.last_ms)
                return True
            except Exception as exc:  # noqa: BLE001
                self.error = f"{type(exc).__name__}: {exc}"
                self._sess = None
                log.warning("Kim_Vocal_2 unavailable: %s", self.error)
                return False

    def load_async(self) -> None:
        threading.Thread(target=self.load, name="armory-kim-load", daemon=True).start()

    def _strip_chunk(self, x16: np.ndarray) -> np.ndarray:
        import torch
        from scipy.signal import resample_poly

        n_orig = len(x16)
        l44 = resample_poly(x16.astype(np.float64), 441, 160).astype(np.float32)
        lp = np.pad(l44, (0, max(0, _CHUNK_44K - len(l44))))
        mix_t = torch.from_numpy(np.stack([lp, lp], axis=0))
        stft = torch.stft(mix_t, n_fft=_N_FFT, hop_length=_HOP, window=self._win, center=True, return_complex=True)
        t_actual = stft.shape[-1]
        stft_in = torch.nn.functional.pad(stft, (0, _DIM_T - t_actual)) if t_actual < _DIM_T else stft[:, :, :_DIM_T]
        spec = stft_in[:, :_DIM_F, :]
        inp = torch.cat([spec.real, spec.imag], dim=0).unsqueeze(0).numpy().astype(np.float32)
        out = self._sess.run(None, {"input": inp})[0][0]
        ot = torch.from_numpy(out)
        c_out = torch.complex(ot[:2], ot[2:])
        c_full = torch.nn.functional.pad(c_out, (0, 0, 0, 1))[:, :, :t_actual]
        wav44 = torch.istft(c_full, n_fft=_N_FFT, hop_length=_HOP, window=self._win, center=True, length=len(lp))[0].numpy()
        voc16 = resample_poly(wav44.astype(np.float64), 160, 441).astype(np.float32)[:n_orig]
        return np.clip(voc16, -1.0, 1.0).astype(np.float32)

    def strip(self, x16: np.ndarray) -> np.ndarray:
        """16 kHz mono float32 -> vocal-only 16 kHz mono float32 (same length)."""
        if self._sess is None and not self.load():
            raise RuntimeError(self.error or "Kim_Vocal_2 not loaded")
        x = np.asarray(x16, dtype=np.float32).reshape(-1)
        if x.size == 0:
            return x
        t0 = time.perf_counter()
        with self._lock:
            if len(x) <= _CHUNK_16K:
                out = self._strip_chunk(x)
            else:
                parts = [self._strip_chunk(x[i : i + _CHUNK_16K]) for i in range(0, len(x), _CHUNK_16K)]
                out = np.concatenate(parts)[: len(x)]
        self.last_ms = (time.perf_counter() - t0) * 1000.0
        return out


_SINGLETON: VocalStripper | None = None
_SINGLETON_LOCK = threading.Lock()


def get_stripper() -> VocalStripper:
    global _SINGLETON
    with _SINGLETON_LOCK:
        if _SINGLETON is None:
            _SINGLETON = VocalStripper()
        return _SINGLETON
