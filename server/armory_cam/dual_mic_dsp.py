"""Dual-Mic Stereo Acoustic Analysis & Adaptive NLMS Noise Cancellation DSP.

Designed for ArmoryClicker Dual-Mic A/B experiments (`L = MK1` mouth-facing primary,
`R = MK2` room/cancellation reference at `16 kHz / 16-bit` stereo WAV).
Uses pure NumPy + stdlib `wave` so it runs cleanly with zero SciPy dependency.
"""

from __future__ import annotations

import math
import statistics
import wave
from pathlib import Path
from typing import Any

import numpy as np


def load_stereo_wav(path: str | Path) -> tuple[int, np.ndarray, np.ndarray]:
    """Load a stereo 16-bit PCM WAV file into `(sample_rate, left_f32, right_f32)` in `[-1, 1]`."""
    p = Path(path)
    with wave.open(str(p), "rb") as wf:
        n_ch = wf.getnchannels()
        samp_w = wf.getsampwidth()
        sr = wf.getframerate()
        n_frames = wf.getnframes()
        raw = wf.readframes(n_frames)
    if samp_w != 2:
        raise ValueError(f"Expected 16-bit PCM WAV, got {samp_w * 8}-bit ({p.name})")
    pcm = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if n_ch == 1:
        return sr, pcm, np.zeros_like(pcm)
    if n_ch != 2:
        raise ValueError(f"Expected mono or stereo WAV, got {n_ch} channels ({p.name})")
    usable = (len(pcm) // 2) * 2
    stereo = pcm[:usable].reshape(-1, 2)
    return sr, stereo[:, 0].copy(), stereo[:, 1].copy()


def save_mono_wav(path: str | Path, sr: int, samples_f32: np.ndarray) -> Path:
    """Write normalized `[-1, 1]` float32 mono samples to 16-bit PCM WAV."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    clipped = np.clip(np.asarray(samples_f32, dtype=np.float32), -1.0, 0.9999695)
    pcm16 = np.round(clipped * 32767.0).astype("<i2")
    with wave.open(str(p), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sr))
        wf.writeframes(pcm16.tobytes())
    return p


def _rms_dbfs(x: np.ndarray) -> float:
    if len(x) == 0:
        return -90.0
    rms = float(np.sqrt(np.mean(np.square(x, dtype=np.float64)) + 1e-12))
    return round(max(-90.0, 20.0 * math.log10(max(rms, 1e-5))), 2)


def nlms_cancel(
    primary: np.ndarray,
    reference: np.ndarray,
    *,
    sr: int = 16000,
    taps: int = 64,
    mu: float = 0.25,
    eps: float = 1e-4,
    delay_comp: int = 8,
) -> tuple[np.ndarray, dict[str, float]]:
    """Block-exact Normalized LMS adaptive canceller with near-field voice step-size gate.

    `delay_comp` shifts `reference` forward by `delay_comp` samples (~0.5 ms @ 16 kHz) so
    causal taps can model both positive and slight negative acoustic arrival lags between
    `MK1` and `MK2`.
    """
    n = min(len(primary), len(reference))
    if n < max(taps, 64):
        return primary[:n].astype(np.float32, copy=True), {
            "nlmsTotalDeltaDb": 0.0,
            "nlmsNoiseFloorGainDb": 0.0,
            "voicePreservedDb": 0.0,
        }

    pri = np.asarray(primary[:n], dtype=np.float64)
    ref_raw = np.asarray(reference[:n], dtype=np.float64)
    if float(np.sqrt(np.mean(ref_raw * ref_raw))) < 1e-5:
        return pri.astype(np.float32), {
            "nlmsTotalDeltaDb": 0.0,
            "nlmsNoiseFloorGainDb": 0.0,
            "voicePreservedDb": 0.0,
        }

    # Build aligned causal+lookahead buffer so ref_buf[t + pad_pre - k] handles up to +/-delay_comp lags
    pad_pre = max(0, taps - 1 - delay_comp)
    pad_post = max(0, delay_comp)
    ref_pad = np.concatenate([np.zeros(pad_pre), ref_raw, np.zeros(pad_post)])
    # Extract reversed tap windows aligned so col 0 is ref[t + delay_comp] and col taps-1 is ref[t + delay_comp - taps + 1]
    windows = np.lib.stride_tricks.sliding_window_view(ref_pad, taps)[:n, ::-1]

    w = np.zeros(taps, dtype=np.float64)
    cleaned = np.empty(n, dtype=np.float64)
    blk = 16  # 1 ms blocks @ 16 kHz for crisp fast convergence + <100 ms runtime
    ema_l = 1e-7
    ema_r = 1e-7
    alpha = 0.06  # ~16 ms smoothed VAD/near-field gate

    for t0 in range(0, n, blk):
        t1 = min(n, t0 + blk)
        m = t1 - t0
        xb = windows[t0:t1]
        pb = pri[t0:t1]
        rb = ref_raw[t0:t1]
        yb = xb @ w
        eb = pb - yb
        cleaned[t0:t1] = eb

        ema_l = (1.0 - alpha) * ema_l + alpha * float(np.mean(pb * pb))
        ema_r = (1.0 - alpha) * ema_r + alpha * float(np.mean(rb * rb))
        delta_db = 10.0 * math.log10((ema_l + 1e-10) / (ema_r + 1e-10))
        mu_eff = (mu * 0.08) if delta_db > 2.5 else mu

        pwr = float(np.mean(np.sum(xb * xb, axis=1))) + eps
        w += (mu_eff / (pwr * float(m))) * (xb.T @ eb)
        # Soft norm guard to keep weights bounded under un-correlated transients
        wn = float(np.linalg.norm(w))
        if wn > 4.0:
            w *= 4.0 / wn

    # Frame-level noise-floor & voice-peak preservation metrics (20 ms frames)
    win = max(64, int(0.02 * sr))
    nf = n // win
    if nf >= 3:
        fp = pri[: nf * win].reshape(nf, win)
        fc = cleaned[: nf * win].reshape(nf, win)
        fr = ref_raw[: nf * win].reshape(nf, win)
        ep = np.sqrt(np.mean(fp * fp, axis=1) + 1e-12)
        ec = np.sqrt(np.mean(fc * fc, axis=1) + 1e-12)
        er = np.sqrt(np.mean(fr * fr, axis=1) + 1e-12)
        ratio = ep / (er + 1e-6)
        order = np.argsort(ratio)
        quiet_idx = order[: max(1, (2 * nf) // 5)]  # Lowest L/R frames = background noise floor
        loud_idx = order[-max(1, nf // 5) :]        # Highest L/R frames = close-talk voice peaks
        noise_gain_db = 20.0 * math.log10((float(np.mean(ep[quiet_idx])) + 1e-9) / (float(np.mean(ec[quiet_idx])) + 1e-9))
        voice_delta_db = 20.0 * math.log10((float(np.mean(ec[loud_idx])) + 1e-9) / (float(np.mean(ep[loud_idx])) + 1e-9))
    else:
        noise_gain_db = 20.0 * math.log10((float(np.sqrt(np.mean(pri * pri))) + 1e-9) / (float(np.sqrt(np.mean(cleaned * cleaned))) + 1e-9))
        voice_delta_db = 0.0

    total_delta_db = 20.0 * math.log10((float(np.sqrt(np.mean(pri * pri))) + 1e-9) / (float(np.sqrt(np.mean(cleaned * cleaned))) + 1e-9))
    return cleaned.astype(np.float32), {
        "nlmsTotalDeltaDb": round(total_delta_db, 2),
        "nlmsNoiseFloorGainDb": round(noise_gain_db, 2),
        "voicePreservedDb": round(voice_delta_db, 2),
    }


def _welch_spectral_metrics(left: np.ndarray, right: np.ndarray, sr: int) -> dict[str, float]:
    n = min(len(left), len(right))
    nfft = 512
    hop = 256
    if n < nfft:
        return {
            "speechBandDeltaDb": 0.0,
            "hfShadow2to6kDb": 0.0,
            "speechCoherence": 0.0,
            "lowNoiseCoherence": 0.0,
        }
    count = 1 + (n - nfft) // hop
    hann = np.hanning(nfft).astype(np.float64)
    idx = np.arange(nfft)[None, :] + (np.arange(count) * hop)[:, None]
    fl = left[idx].astype(np.float64) * hann
    fr = right[idx].astype(np.float64) * hann
    lf = np.fft.rfft(fl, axis=1)
    rf = np.fft.rfft(fr, axis=1)
    pxx = np.mean(np.abs(lf) ** 2, axis=0)
    pyy = np.mean(np.abs(rf) ** 2, axis=0)
    pxy = np.mean(lf * np.conj(rf), axis=0)
    msc = np.abs(pxy) ** 2 / (pxx * pyy + 1e-14)
    freqs = np.fft.rfftfreq(nfft, d=1.0 / float(sr))

    def _band_delta(f0: float, f1: float) -> float:
        mask = (freqs >= f0) & (freqs <= f1)
        if not np.any(mask):
            return 0.0
        pl = float(np.sum(pxx[mask])) + 1e-14
        pr = float(np.sum(pyy[mask])) + 1e-14
        return round(10.0 * math.log10(pl / pr), 2)

    def _band_coh(f0: float, f1: float) -> float:
        mask = (freqs >= f0) & (freqs <= f1)
        if not np.any(mask):
            return 0.0
        return round(float(np.mean(msc[mask])), 3)

    return {
        "speechBandDeltaDb": _band_delta(300.0, 3400.0),
        "hfShadow2to6kDb": _band_delta(2000.0, 6000.0),
        "speechCoherence": _band_coh(300.0, 3400.0),
        "lowNoiseCoherence": _band_coh(100.0, 600.0),
    }


def analyze_stereo_clip(
    wav_path: str | Path,
    *,
    condition: str = "music_voice",
    lid: str = "",
    write_cleaned_wav: bool = False,
) -> dict[str, Any]:
    """Analyze a captured dual-mic stereo WAV clip and optionally write `<stem>_nlms.wav`."""
    p = Path(wav_path)
    sr, left, right = load_stereo_wav(p)
    duration = round(len(left) / float(sr), 2) if sr > 0 else 0.0

    l_rms = _rms_dbfs(left)
    r_rms = _rms_dbfs(right)
    delta_lr = round(l_rms - r_rms, 2)
    right_active = bool(r_rms > -75.0)

    spec = _welch_spectral_metrics(left, right, sr)
    cleaned, nlms_stats = nlms_cancel(left, right, sr=sr)
    if condition == "music_only":
        nlms_gain = nlms_stats["nlmsTotalDeltaDb"]
    else:
        nlms_gain = nlms_stats["nlmsNoiseFloorGainDb"]

    cleaned_path: Path | None = None
    if write_cleaned_wav:
        cleaned_path = p.with_name(f"{p.stem}_nlms.wav")
        save_mono_wav(cleaned_path, sr, cleaned)

    return {
        "file": p.name,
        "cleanedFile": cleaned_path.name if cleaned_path is not None else None,
        "lid": str(lid or "").strip().lower(),
        "condition": str(condition or "music_voice").strip().lower(),
        "sampleRate": int(sr),
        "durationSec": duration,
        "leftRmsDbfs": l_rms,
        "rightRmsDbfs": r_rms,
        "deltaLRDb": delta_lr,
        "rightActive": right_active,
        "speechBandDeltaDb": spec["speechBandDeltaDb"],
        "hfShadow2to6kDb": spec["hfShadow2to6kDb"],
        "speechCoherence": spec["speechCoherence"],
        "lowNoiseCoherence": spec["lowNoiseCoherence"],
        "nlmsNoiseGainDb": round(float(nlms_gain), 2),
        "nlmsTotalDeltaDb": nlms_stats["nlmsTotalDeltaDb"],
        "voicePreservedDb": nlms_stats["voicePreservedDb"],
    }


def summarize_ab_clips(clips: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Aggregate per-lid A/B acoustic averages across captured clips."""
    by_lid: dict[str, list[dict[str, Any]]] = {}
    for c in clips:
        key = str(c.get("lid") or "unknown").strip().lower() or "unknown"
        by_lid.setdefault(key, []).append(c)

    out: dict[str, dict[str, Any]] = {}
    for key, items in sorted(by_lid.items()):
        out[key] = {
            "count": len(items),
            "avgDeltaLRDb": round(statistics.mean(float(x.get("deltaLRDb", 0.0)) for x in items), 2),
            "avgHfShadow2to6kDb": round(statistics.mean(float(x.get("hfShadow2to6kDb", 0.0)) for x in items), 2),
            "avgLowNoiseCoherence": round(statistics.mean(float(x.get("lowNoiseCoherence", 0.0)) for x in items), 3),
            "avgNlmsNoiseGainDb": round(statistics.mean(float(x.get("nlmsNoiseGainDb", 0.0)) for x in items), 2),
        }
    return out
