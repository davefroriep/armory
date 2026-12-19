"""Armory Show Studio — Audio Beat/Waveform Analyzer & Gemini 3.5 Flash Show Architect.

Provides three deterministic-guarded AI helpers powered directly by the paid
`GEMINI_API_KEY` (`gemini-pro-latest` / `gemini-flash-latest` — never deprecated `gemini-2.5-flash`):
  1. `ai_architect_show()`  — Prompt -> validated ShowSpec + 4 Veo prompts + beat-locked FX.
  2. `auto_fx_from_video()` — Compresses any Flow/Veo/YouTube MP4 to 360p @ 2 fps, pairs with
                              local scipy BPM/drop analysis, and writes hardware-safe fxCues.
  3. `ai_tweak_show_cues()` — 1-line plain-English tweak -> patched ShowSpec/fxCues JSON.

Also hosts `sanitize_fx_cues_for_hardware()` enforcing real `fx.local` ESP32-C6 and
TP-Link Matter switch limits (`wsMode 0..3`, `fog 0.2..15s`, `>=1.5s` Matter flash gap).
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import Any, Callable

import numpy as np

try:
    from .show_director import (
        FX_LOCAL_MAX_FOG_SEC,
        FX_LOCAL_MAX_WS_MODE,
        FX_LOCAL_MIN_FOG_SEC,
        _normalize_fx_cues,
        normalize_screen_routing,
        normalize_veo_prompts,
    )
except ImportError:
    from show_director import (  # type: ignore[no-redef]
        FX_LOCAL_MAX_FOG_SEC,
        FX_LOCAL_MAX_WS_MODE,
        FX_LOCAL_MIN_FOG_SEC,
        _normalize_fx_cues,
        normalize_screen_routing,
        normalize_veo_prompts,
    )

DEFAULT_PRO_MODEL = "gemini-pro-latest"
DEFAULT_FLASH_MODEL = "gemini-flash-latest"
DEFAULT_GEMINI_MODEL = DEFAULT_PRO_MODEL
AI_COPILOT_PROFILES: dict[str, dict[str, Any]] = {
    "pro_high": {
        "model": DEFAULT_PRO_MODEL,
        "thinking_budget": 4096,
        "label": "Pro Latest (High Thinking)",
    },
    "flash_fast": {
        "model": DEFAULT_FLASH_MODEL,
        "thinking_budget": 0,
        "label": "Flash Latest (Fast)",
    },
}
# Backward-compatible aliases for older clients.
AI_COPILOT_PROFILES["pro_creative"] = AI_COPILOT_PROFILES["pro_high"]
AI_COPILOT_PROFILES["flash_balanced"] = {
    "model": DEFAULT_FLASH_MODEL,
    "thinking_budget": 1024,
    "label": "Flash Latest (Balanced)",
}


def resolve_copilot_profile(
    profile: str = "", *, default: str = "pro_high", fast: bool | None = None
) -> tuple[str, int, str]:
    """Return `(model_name, thinking_budget, canonical_profile_key)`.

    `fast=True` -> Flash Latest (no thinking); `fast=False`/None with no explicit
    profile -> Pro Latest with High Thinking (default).
    """
    key = str(profile or "").strip().lower()
    if fast is True:
        key = "flash_fast"
    elif key not in AI_COPILOT_PROFILES:
        key = "pro_high"
    info = AI_COPILOT_PROFILES[key]
    return str(info["model"]), int(info["thinking_budget"]), key


MATTER_MIN_FLASH_GAP_SEC = 1.50
WAVEFORM_PEAK_BINS = 240
SECRETS_PATH_DEFAULT = Path(r"S:\ArmoryCam\tts_secrets.json")

HARDWARE_CONTRACT = """ARMORY GYM HARDWARE CONTRACT (STRICT):
1. Screens (left to right):
   - wallboard (.204, Left): Fire TV WebView over Wi-Fi (roles: main | companion | off).
   - spin (.220, Center): TCL Roku fed by Fire TV Cube -> Denon AVR HDMI Out 2 + surround speakers (roles: main | companion | off).
   - hisense (.230, Right): 43" Fire TV (HDMI 1 OptiPlex, HDMI 2 Denon Out 1, or native Fire TV) (roles: main | companion | off).
2. Overhead House Lights (TP-Link Matter switch .26, ~15-50ms LAN latency, mechanical relay):
   - NEVER rapid-strobe. Consecutive `lightFlash: true` flashes MUST be >= 1.50s apart.
   - Buildup flashes before the drop should use `lightFlash: false, screenFlash: true` so the room stays dark.
   - Flash `durationSec` must be 0.18..1.20s; use `endOn: false` when `keepLightsOff: true`.
3. fx.local ESP32-C6 Smart Fogger + LEDs:
   - Analog 24V perimeter RGB bar: `type: "rgb"`, `r,g,b` integers 0..255.
   - Addressable WS2812E fogger strip: `type: "ws"`, `wsMode` STRICTLY 0..3 ONLY (0=off, 1=solid, 2=comet, 3=strobe), `r,g,b` 0..255.
   - Fogger burst: `type: "fog"`, `durationSec` STRICTLY 0.2..15.0s (~0.55s servo travel pre-lead; trigger ~0.6s early if hitting a drop).
   - `rgb`/`ws` cues are mutually exclusive with `/api/scene`. Prefer explicit `rgb` + `ws` cues timed to bars.
4. Timing Anchor:
   - `target: "intro"` means `atSec` is relative to `0.00s` (0..dropSec).
   - `target: "video"` means `atSec` is relative to the beat drop (`dropSec + atSec`).
   - Always anchor lights/LEDs/fog to the exact measured BPM/bar timestamps provided.
5. Veo 3.1 / Flow Video Prompt Rules:
   - Always 16:9 dark obsidian-black concert dome/tunnel aesthetic with clean dark negative center space for title card.
   - Explicitly exclude: no text, no words, no people, no faces, no logos, no auditorium seats, no stage wedges, no monitors.
"""

_FX_CUE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "id": {"type": "string"},
        "target": {"type": "string", "enum": ["intro", "video"]},
        "atSec": {"type": "number"},
        "type": {"type": "string", "enum": ["flash", "lights_off", "lights_on", "fog", "rgb", "ws"]},
        "count": {"type": "integer"},
        "durationSec": {"type": "number"},
        "offSec": {"type": "number"},
        "endOn": {"type": "boolean"},
        "lightFlash": {"type": "boolean"},
        "screenFlash": {"type": "boolean"},
        "zone": {"type": "string", "enum": ["all", "rack", "smith", "alternate"]},
        "r": {"type": "integer", "minimum": 0, "maximum": 255},
        "g": {"type": "integer", "minimum": 0, "maximum": 255},
        "b": {"type": "integer", "minimum": 0, "maximum": 255},
        "wsMode": {"type": "integer", "minimum": 0, "maximum": 3},
    },
    "required": ["id", "target", "atSec", "type"],
}

_ARCHITECT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "name": {"type": "string"},
        "summary": {"type": "string"},
        "triggers": {"type": "array", "items": {"type": "string"}},
        "announcerText": {"type": "string"},
        "voiceStyle": {"type": "string"},
        "companionEyebrow": {"type": "string"},
        "companionHeadline": {"type": "string"},
        "companionFooter": {"type": "string"},
        "companionPalette": {"type": "string", "enum": ["sphere_gold", "pink_vip", "prism"]},
        "djDropSec": {"type": "number"},
        "videoHoldSec": {"type": "number"},
        "keepLightsOff": {"type": "boolean"},
        "triggerFog": {"type": "boolean"},
        "fogBurstSec": {"type": "number"},
        "screenRouting": {
            "type": "object",
            "properties": {
                "wallboard": {"type": "string", "enum": ["main", "companion", "off"]},
                "spin": {"type": "string", "enum": ["main", "companion", "off"]},
                "hisense": {"type": "string", "enum": ["main", "companion", "off"]},
            },
        },
        "veoPrompts": {
            "type": "object",
            "properties": {
                "act1": {"type": "string"},
                "act2": {"type": "string"},
                "act3": {"type": "string"},
                "companion": {"type": "string"},
            },
            "required": ["act1", "act2", "act3", "companion"],
        },
        "fxCues": {"type": "array", "items": _FX_CUE_SCHEMA},
    },
    "required": [
        "name",
        "summary",
        "announcerText",
        "companionHeadline",
        "veoPrompts",
        "fxCues",
    ],
}

_AUTO_FX_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "fxCues": {"type": "array", "items": _FX_CUE_SCHEMA},
    },
    "required": ["summary", "fxCues"],
}

_TWEAK_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "fxCues": {"type": "array", "items": _FX_CUE_SCHEMA},
        "keepLightsOff": {"type": "boolean", "nullable": True},
        "fogBurstSec": {"type": "number", "nullable": True},
        "denonVol": {"type": "integer", "nullable": True},
        "screenRouting": {
            "type": "object",
            "nullable": True,
            "properties": {
                "wallboard": {"type": "string", "enum": ["main", "companion", "off"]},
                "spin": {"type": "string", "enum": ["main", "companion", "off"]},
                "hisense": {"type": "string", "enum": ["main", "companion", "off"]},
            },
        },
    },
    "required": ["summary", "fxCues"],
}


def resolve_ffmpeg_bin(explicit: str = "") -> str:
    if explicit and Path(explicit).is_file():
        return explicit
    hit = shutil.which("ffmpeg")
    if hit:
        return hit
    for cand in (
        Path(r"C:\Users\davef\Tools\ffmpeg\bin\ffmpeg.exe"),
        Path(r"C:\ffmpeg\bin\ffmpeg.exe"),
    ):
        if cand.is_file():
            return str(cand)
    return ""


def _resolve_gemini_api_key(secrets_path: Path | None = None) -> str:
    env_k = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
    if env_k:
        return env_k
    p = secrets_path or SECRETS_PATH_DEFAULT
    if p.is_file():
        try:
            raw = json.loads(p.read_text(encoding="utf-8-sig"))
            for field in ("geminiKey", "exerciseAnalyzerGeminiKey"):
                val = str(raw.get(field) or "").strip()
                if val:
                    return val
        except Exception:
            pass
    return ""


def _no_window_kwargs() -> dict[str, Any]:
    if os.name == "nt":
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        return {"startupinfo": si, "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
    return {}


def sanitize_fx_cues_for_hardware(
    raw_cues: Any,
    *,
    drop_sec: float = 13.67,
    total_sec: float = 37.0,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Enforce live `fx.local` ESP32-C6 and Matter switch relay limits on AI/user FX cues."""
    warnings: list[str] = []
    if not isinstance(raw_cues, list):
        return [], warnings

    # Detect out-of-bounds values before normalization so warnings explain what was clamped
    for item in raw_cues:
        if not isinstance(item, dict):
            continue
        ftype = str(item.get("type") or "").strip().lower()
        cid = str(item.get("id") or ftype or "cue")
        if ftype == "ws" and "wsMode" in item:
            try:
                wm = int(round(float(item.get("wsMode") or 0)))
                if wm < 0 or wm > FX_LOCAL_MAX_WS_MODE:
                    warnings.append(f"Clamped {cid} wsMode {wm} -> {max(0, min(FX_LOCAL_MAX_WS_MODE, wm))} (fx.local supports 0..3)")
            except (TypeError, ValueError):
                pass
        if ftype == "fog" and "durationSec" in item:
            try:
                fd = float(item.get("durationSec") or 0.0)
                if fd > FX_LOCAL_MAX_FOG_SEC:
                    warnings.append(f"Clamped {cid} fog {fd:.1f}s -> {FX_LOCAL_MAX_FOG_SEC:.1f}s (servo cap)")
                elif fd < FX_LOCAL_MIN_FOG_SEC:
                    warnings.append(f"Clamped {cid} fog {fd:.2f}s -> {FX_LOCAL_MIN_FOG_SEC:.2f}s (min pulse)")
            except (TypeError, ValueError):
                pass

    norm = _normalize_fx_cues(raw_cues)
    max_abs = max(4.0, float(total_sec or 37.0) + 0.5)
    drop = max(0.0, float(drop_sec or 0.0))

    enriched: list[tuple[float, dict[str, Any]]] = []
    for c in norm:
        t_abs = float(c["atSec"]) if c["target"] == "intro" else (drop + float(c["atSec"]))
        if t_abs > max_abs:
            warnings.append(f"Dropped {c['id']} at {t_abs:.2f}s (past show end {total_sec:.1f}s)")
            continue
        if c["type"] == "flash" and c.get("lightFlash", True):
            old_d = float(c.get("durationSec") or 0.24)
            new_d = round(max(0.18, min(1.20, old_d)), 2)
            if new_d != round(old_d, 2):
                warnings.append(f"Clamped {c['id']} light flash {old_d:.2f}s -> {new_d:.2f}s (Matter relay)")
            c["durationSec"] = new_d
        enriched.append((t_abs, c))

    enriched.sort(key=lambda pair: (pair[0], pair[1].get("id", "")))

    last_light_flash_t: float | None = None
    out: list[dict[str, Any]] = []
    for t_abs, c in enriched:
        if c["type"] == "flash" and c.get("lightFlash", True):
            if last_light_flash_t is not None and (t_abs - last_light_flash_t) < MATTER_MIN_FLASH_GAP_SEC:
                c["lightFlash"] = False
                c["screenFlash"] = True
                warnings.append(
                    f"Downgraded {c['id']} at {t_abs:.2f}s to screen-only "
                    f"(<{MATTER_MIN_FLASH_GAP_SEC:.2f}s after prior Matter light flash)"
                )
            else:
                last_light_flash_t = t_abs
        out.append(c)
    return out, warnings


def analyze_audio_beats_and_waveform(
    media_path: Path,
    *,
    ffmpeg_bin: str = "",
    hint_drop_sec: float = 0.0,
    num_peaks: int = WAVEFORM_PEAK_BINS,
) -> dict[str, Any]:
    """Extract normalized waveform peaks, BPM, beat/bar grid, and drop timestamp using numpy/scipy."""
    ff = resolve_ffmpeg_bin(ffmpeg_bin)
    if not ff:
        return {"ok": False, "error": "FFmpeg not found"}
    if not media_path.is_file():
        return {"ok": False, "error": f"Media file missing: {media_path}"}

    proc = subprocess.run(
        [ff, "-v", "error", "-i", str(media_path), "-vn", "-ac", "1", "-ar", "22050", "-f", "wav", "pipe:1"],
        capture_output=True,
        timeout=45,
        **_no_window_kwargs(),
    )
    if proc.returncode != 0 or not proc.stdout:
        return {"ok": False, "error": "Failed to decode audio stream"}

    with wave.open(io.BytesIO(proc.stdout), "rb") as wf:
        sr = wf.getframerate()
        raw = wf.readframes(wf.getnframes())
    if not raw or sr <= 0:
        return {"ok": False, "error": "Empty audio stream"}

    x = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    dur = float(len(x) / sr)
    if dur < 0.5:
        return {"ok": False, "error": "Audio too short"}

    # Normalized waveform peaks for compact canvas UI
    n_bins = max(32, min(600, int(num_peaks)))
    edges = np.linspace(0, len(x), n_bins + 1, dtype=np.int64)
    peaks_raw = np.zeros(n_bins, dtype=np.float32)
    for i in range(n_bins):
        seg = x[edges[i]:edges[i + 1]]
        if seg.size:
            peaks_raw[i] = float(np.sqrt(np.mean(seg * seg)))
    max_pk = float(np.max(peaks_raw)) if peaks_raw.size else 1.0
    if max_pk > 1e-6:
        peaks_norm = np.clip(peaks_raw / max_pk, 0.0, 1.0)
    else:
        peaks_norm = peaks_raw
    peaks = [round(float(v), 3) for v in peaks_norm]

    # 10 ms RMS envelope & onset strength for beat/drop estimation
    hop = max(1, int(sr * 0.01))
    n_frames = len(x) // hop
    if n_frames < 50:
        return {
            "ok": True,
            "durationSec": round(dur, 2),
            "bpm": 120.0,
            "beatPeriodSec": 0.5,
            "barSec": 2.0,
            "dropSec": round(max(0.0, min(dur, float(hint_drop_sec or 0.0))), 2),
            "bars": [],
            "peaks": peaks,
            "sourceName": media_path.name,
        }

    rms = np.sqrt(np.mean(x[: n_frames * hop].reshape(n_frames, hop) ** 2, axis=1))
    try:
        from scipy.ndimage import uniform_filter1d  # type: ignore[import-untyped]
        rms_smooth = uniform_filter1d(rms, size=30)
    except Exception:
        kernel = np.ones(30, dtype=np.float32) / 30.0
        rms_smooth = np.convolve(rms, kernel, mode="same")

    # Drop detection: biggest upward jump across 0.40s window unless hint_drop_sec > 0.5
    if hint_drop_sec and 0.5 < float(hint_drop_sec) < dur - 0.5:
        drop_sec = round(float(hint_drop_sec), 2)
    else:
        lo_i = int(2.0 / 0.01)
        hi_i = min(n_frames - 40, int(min(22.0, dur * 0.55) / 0.01))
        if hi_i > lo_i + 10:
            win = 35
            jump = rms_smooth[lo_i:hi_i] - rms_smooth[np.maximum(0, np.arange(lo_i, hi_i) - win)]
            best_i = lo_i + int(np.argmax(jump))
            # Snap slightly to the local onset peak within +-0.20s
            s0, s1 = max(lo_i, best_i - 20), min(hi_i, best_i + 20)
            onset_local = np.maximum(0.0, np.diff(rms[s0:s1], prepend=rms[s0]))
            drop_sec = round((s0 + int(np.argmax(onset_local))) * 0.01, 2)
        else:
            drop_sec = round(min(dur * 0.35, 8.0), 2)

    # BPM autocorrelation on onset flux in post-drop region (or full track if short)
    env_s = int(drop_sec / 0.01) if (dur - drop_sec) >= 6.0 else 0
    env_e = min(n_frames, int(max(drop_sec + 24.0, dur - 1.5) / 0.01))
    seg_rms = rms[env_s:env_e]
    bpm = 120.0
    if seg_rms.size >= 120:
        env = np.maximum(0.0, np.diff(seg_rms, prepend=seg_rms[0]))
        env_z = env - float(np.mean(env))
        try:
            from scipy.signal import correlate  # type: ignore[import-untyped]
            ac = correlate(env_z, env_z, mode="full")[env_z.size - 1:]
        except Exception:
            ac = np.correlate(env_z, env_z, mode="full")[env_z.size - 1:]
        # Search 85..160 BPM => lag 0.375..0.706s (37..71 frames)
        lo_lag = max(37, 1)
        hi_lag = min(71, ac.size - 1)
        if hi_lag > lo_lag:
            best_lag = lo_lag + int(np.argmax(ac[lo_lag : hi_lag + 1]))
            bpm_raw = 60.0 / (best_lag * 0.01)
            bpm = round(bpm_raw, 1)

    beat_sec = round(60.0 / max(60.0, bpm), 4)
    bar_sec = round(beat_sec * 4.0, 4)

    bars: list[float] = []
    t_cur = drop_sec
    while t_cur < dur - 0.35 and len(bars) < 40:
        bars.append(round(t_cur, 2))
        t_cur += bar_sec

    return {
        "ok": True,
        "durationSec": round(dur, 2),
        "bpm": bpm,
        "beatPeriodSec": beat_sec,
        "barSec": bar_sec,
        "dropSec": drop_sec,
        "bars": bars,
        "peaks": peaks,
        "sourceName": media_path.name,
    }


def get_or_build_show_waveform(
    director: Any,
    show_id: str,
    *,
    force: bool = False,
) -> dict[str, Any]:
    """Return cached BPM/drop/peaks JSON for a show (preferring show.mp4, falling back to preview.wav)."""
    spec = director.get_show(show_id)
    if spec is None:
        return {"ok": False, "error": f"Unknown show: {show_id}"}
    sid = spec.id
    candidates = [director.show_mp4_path(sid), director.preview_wav_path(sid)]
    media_p = next((p for p in candidates if p.is_file() and p.stat().st_size > 1000), None)
    if media_p is None:
        return {"ok": False, "error": f"No rendered media yet for {sid}"}

    st = media_p.stat()
    cache_key = hashlib.sha1(f"{media_p.name}|{st.st_mtime_ns}|{st.st_size}|{spec.dj_drop_sec:.2f}".encode("utf-8")).hexdigest()[:16]
    cache_p = director.rendered_dir / f"{sid}_waveform.json"
    if not force and cache_p.is_file():
        try:
            cached = json.loads(cache_p.read_text(encoding="utf-8"))
            if cached.get("cacheKey") == cache_key and cached.get("ok"):
                return {**cached, "cached": True}
        except Exception:
            pass

    hint = float(spec.dj_drop_sec or 0.0) if (spec.three_screen_video and spec.dj_drop_sec) else 0.0
    if not hint:
        meta = director._read_show_meta(sid)
        hint = float(meta.get("introDurationSec") or 0.0)

    res = analyze_audio_beats_and_waveform(
        media_p,
        ffmpeg_bin=str(getattr(director, "ffmpeg_bin", "") or ""),
        hint_drop_sec=hint,
    )
    if not res.get("ok"):
        return res
    res["showId"] = sid
    res["cacheKey"] = cache_key
    res["cached"] = False
    try:
        tmp = cache_p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(res), encoding="utf-8")
        tmp.replace(cache_p)
    except Exception:
        pass
    return res


def _compress_video_for_gemini(src: Path, dst: Path, dur_sec: float, ffmpeg_bin: str = "") -> tuple[bytes, float]:
    ff = resolve_ffmpeg_bin(ffmpeg_bin)
    if not ff:
        raise RuntimeError("FFmpeg not found")
    target_fps = 2.0 if dur_sec <= 90.0 else 0.5
    cmd = [
        ff, "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(src),
        "-vf", f"fps={target_fps},scale=-2:360",
        "-c:v", "libx264", "-preset", "fast", "-crf", "30",
        "-pix_fmt", "yuv420p", "-an", "-movflags", "+faststart",
        str(dst),
    ]
    subprocess.run(cmd, check=True, timeout=90, **_no_window_kwargs())
    return dst.read_bytes(), target_fps


def _default_gemini_json_call(
    *,
    prompt: str,
    system_instruction: str,
    response_schema: dict[str, Any],
    model: str = DEFAULT_GEMINI_MODEL,
    thinking_budget: int = 0,
    video_bytes: bytes | None = None,
    video_fps: float = 2.0,
    temperature: float = 0.25,
) -> dict[str, Any]:
    api_key = _resolve_gemini_api_key()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY not configured (env or S:\\ArmoryCam\\tts_secrets.json)")
    from google import genai  # type: ignore[import-untyped]
    from google.genai import types  # type: ignore[import-untyped]

    client = genai.Client(api_key=api_key)
    contents: list[Any] = []
    if video_bytes:
        if hasattr(types, "VideoMetadata"):
            try:
                part = types.Part(
                    inline_data=types.Blob(data=video_bytes, mime_type="video/mp4"),
                    video_metadata=types.VideoMetadata(fps=video_fps),
                )
            except Exception:
                part = types.Part.from_bytes(data=video_bytes, mime_type="video/mp4")
        else:
            part = types.Part.from_bytes(data=video_bytes, mime_type="video/mp4")
        contents.append(part)
    contents.append(prompt)

    cfg_kwargs: dict[str, Any] = {
        "system_instruction": system_instruction,
        "temperature": temperature,
        "response_mime_type": "application/json",
        "response_schema": response_schema,
    }
    if hasattr(types, "ThinkingConfig"):
        cfg_kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=max(0, int(thinking_budget)))
    cfg = types.GenerateContentConfig(**cfg_kwargs)
    resp = client.models.generate_content(model=model, contents=contents, config=cfg)
    raw = (resp.text or "").strip()
    if not raw:
        raise RuntimeError("Gemini returned empty response")
    return json.loads(raw)


def _format_audio_context(audio_analysis: dict[str, Any] | None, *, drop_sec: float, total_sec: float) -> str:
    if not audio_analysis or not audio_analysis.get("ok"):
        return f"Audio timing: dropSec={drop_sec:.2f}s, totalDurationSec={total_sec:.2f}s (no waveform analyzed)."
    bars = audio_analysis.get("bars") or []
    bars_preview = ", ".join(f"{b:.2f}" for b in bars[:18])
    return (
        f"Measured audio timing:\n"
        f"- durationSec: {audio_analysis.get('durationSec', total_sec):.2f}\n"
        f"- bpm: {audio_analysis.get('bpm', 120.0):.1f}\n"
        f"- beatPeriodSec: {audio_analysis.get('beatPeriodSec', 0.5):.3f}\n"
        f"- barSec (4 beats): {audio_analysis.get('barSec', 2.0):.3f}\n"
        f"- dropSec: {audio_analysis.get('dropSec', drop_sec):.2f}\n"
        f"- 4-beat bar timestamps (abs sec): [{bars_preview}]\n"
    )


def ai_architect_show(
    *,
    guest_name: str,
    vibe: str,
    song_hint: str = "",
    director_brief: str = "",
    duration_sec: float = 37.0,
    drop_sec: float = 13.67,
    audio_analysis: dict[str, Any] | None = None,
    call_fn: Callable[..., dict[str, Any]] | None = None,
    profile: str = "",
    fast: bool | None = None,
    model: str = "",
) -> dict[str, Any]:
    """Generate a complete hardware-validated Armory ShowSpec + 4 coordinated Veo prompts + FX cues."""
    guest = str(guest_name or "").strip()
    vibe_s = str(vibe or "").strip()
    brief_s = str(director_brief or "").strip()
    if not guest:
        return {"ok": False, "error": "Guest name is required"}
    if not vibe_s:
        vibe_s = "High-energy Las Vegas Sphere arena walk-in"

    prof_model, think_budget, prof_key = resolve_copilot_profile(profile, fast=fast)
    eff_model = str(model or prof_model).strip() or prof_model

    eff_drop = float((audio_analysis or {}).get("dropSec") or drop_sec or 13.67)
    eff_dur = float((audio_analysis or {}).get("durationSec") or duration_sec or 37.0)
    audio_ctx = _format_audio_context(audio_analysis, drop_sec=eff_drop, total_sec=eff_dur)
    brief_block = (
        f"\nUNIFIED MULTI-SCREEN DIRECTOR BRIEF (honor BOTH main and side/companion roles cohesively):\n{brief_s}\n"
        if brief_s
        else ""
    )

    prompt = (
        f"Design a custom Armory gym walk-in show.\n"
        f"Guest Name: {guest}\n"
        f"Theme / Vibe: {vibe_s}\n"
        f"Song / Artist Hint: {song_hint or 'User will attach music'}\n"
        f"{brief_block}"
        f"{audio_ctx}\n"
        "Deliver:\n"
        "- A punchy show `name` (e.g. '<Guest> Walk-In · <Theme>')\n"
        "- 3-5 natural voice `triggers` (lowercase, e.g. 'alex walk in')\n"
        "- Energetic studio `announcerText` with inline cues like [dramatic], [excited], [shouting], [pause:250ms] that fits before the drop\n"
        "- `companionEyebrow`, `companionHeadline` (ALL CAPS short name), `companionFooter`, `companionPalette`\n"
        "- `screenRouting` (recommend default `main`/`companion` split matching the director brief)\n"
        "- 4 distinct, COORDINATED 16:9 `veoPrompts` (`act1`, `act2`, `act3` for Main show + `companion` for side/supporting monitors) "
        "with matching color palette, bold camera motion, dark center negative space, and NO text/people/seats/stage wedges\n"
        "- Complete beat-locked `fxCues` across intro + post-drop video with `screenFlash: true` on drop/bar hits so ALL 3 screens flash in sync\n"
        "- Short 1-2 sentence `summary` explaining the visual, multi-screen & lighting arc."
    )
    fn = call_fn or _default_gemini_json_call
    try:
        data = fn(
            prompt=prompt,
            system_instruction=HARDWARE_CONTRACT + "\nReturn strictly JSON matching the requested schema.",
            response_schema=_ARCHITECT_SCHEMA,
            model=eff_model,
            thinking_budget=think_budget,
            temperature=0.35,
        )
    except Exception as exc:
        return {"ok": False, "error": f"AI Show Architect failed: {exc}"}

    raw_drop = float(data.get("djDropSec") or eff_drop)
    raw_dur = float(data.get("videoHoldSec") or eff_dur)
    eff_drop = max(2.0, min(24.0, raw_drop))
    eff_dur = max(eff_drop + 4.0, min(120.0, raw_dur))
    cues, warnings = sanitize_fx_cues_for_hardware(
        data.get("fxCues") or [],
        drop_sec=eff_drop,
        total_sec=eff_dur,
    )
    slug = re.sub(r"[^a-z0-9]+", "_", guest.lower()).strip("_")[:24] or "guest"
    plan = {
        "id": f"{slug}_walkin",
        "name": str(data.get("name") or f"{guest} Walk-In · {vibe_s[:28]}").strip(),
        "kind": "debut_video",
        "threeScreenVideo": True,
        "enabled": True,
        "denonVol": 70,
        "cubeMode": "takeover",
        "triggers": [str(t).strip().lower() for t in (data.get("triggers") or [f"{slug} walk in"]) if str(t).strip()][:8],
        "announcerText": str(data.get("announcerText") or "").strip(),
        "announcerVoice": "gemini:Fenrir",
        "voiceStyle": str(data.get("voiceStyle") or "Stadium headliner concert announcer.").strip(),
        "companionEyebrow": str(data.get("companionEyebrow") or "HEADLINING TONIGHT").strip(),
        "companionHeadline": str(data.get("companionHeadline") or guest.upper()).strip()[:22],
        "companionFooter": str(data.get("companionFooter") or "LIVE AT THE ARMORY").strip(),
        "companionPalette": str(data.get("companionPalette") or "sphere_gold").strip(),
        "djSeamlessIntro": True,
        "djDropSec": round(eff_drop, 2),
        "videoHoldSec": round(eff_dur, 1),
        "lightsOut": True,
        "keepLightsOff": bool(data.get("keepLightsOff", True)),
        "triggerFog": bool(data.get("triggerFog", True)),
        "fogBurstSec": round(max(0.2, min(FX_LOCAL_MAX_FOG_SEC, float(data.get("fogBurstSec") or 3.0))), 1),
        "screenRouting": normalize_screen_routing(data.get("screenRouting")),
        "veoPrompts": normalize_veo_prompts(data.get("veoPrompts")),
        "fxCues": cues,
    }
    return {
        "ok": True,
        "model": eff_model,
        "profile": prof_key,
        "thinkingBudget": think_budget,
        "summary": str(data.get("summary") or f"Created {plan['name']} with {len(cues)} FX cues."),
        "warnings": warnings,
        "plan": plan,
    }


def auto_fx_from_video(
    mp4_path: Path,
    *,
    audio_analysis: dict[str, Any] | None = None,
    spec_dict: dict[str, Any] | None = None,
    ffmpeg_bin: str = "",
    call_fn: Callable[..., dict[str, Any]] | None = None,
    profile: str = "",
    fast: bool | None = None,
    model: str = "",
) -> dict[str, Any]:
    """Watch a show/Flow MP4 (compressed to 360p @ 2 fps) and generate beat-locked hardware FX."""
    if not mp4_path.is_file():
        return {"ok": False, "error": f"Video file not found: {mp4_path}"}
    prof_model, think_budget, prof_key = resolve_copilot_profile(profile, fast=fast)
    eff_model = str(model or prof_model).strip() or prof_model
    spec = spec_dict or {}
    drop_sec = float((audio_analysis or {}).get("dropSec") or spec.get("djDropSec") or spec.get("introDurationSec") or 13.67)
    total_sec = float((audio_analysis or {}).get("durationSec") or spec.get("videoHoldSec") or 37.0)
    audio_ctx = _format_audio_context(audio_analysis, drop_sec=drop_sec, total_sec=total_sec)

    tmp_dir = Path(tempfile.mkdtemp(prefix="armory_autofx_"))
    try:
        low_mp4 = tmp_dir / "compact_360p.mp4"
        mp4_bytes, used_fps = _compress_video_for_gemini(mp4_path, low_mp4, total_sec, ffmpeg_bin=ffmpeg_bin)
        prompt = (
            f"Watch this full Armory gym entrance video ({total_sec:.1f}s, sampled at {used_fps:g} fps) "
            f"for show '{spec.get('name') or mp4_path.stem}'.\n"
            f"{audio_ctx}\n"
            "Choreograph live room FX (`fxCues`) that react directly to what you SEE on screen "
            "(color shifts, dark tunnels, flashes, explosions, fog/beams, finales) AND stay tightly locked "
            "to the measured beat/drop/bar grid:\n"
            "- Keep Act 1/2 buildup moody with dark overhead lights (`lightFlash: false` for any buildup flash).\n"
            "- Match 24V perimeter `rgb` colors to the dominant visual mood of each section.\n"
            "- Add `ws` cues (`wsMode` 0..3 only!) for the fogger strip.\n"
            "- Fire a `fog` burst at or ~0.6s before the drop (`durationSec` 0.2..15.0s).\n"
            "- Put Matter overhead house-light flashes (`lightFlash: true, endOn: false`) on the drop and key 2-bar or 4-bar hits (>=1.5s apart).\n"
            "Return concise `summary` (1-2 sentences) and complete `fxCues`."
        )
        fn = call_fn or _default_gemini_json_call
        data = fn(
            prompt=prompt,
            system_instruction=HARDWARE_CONTRACT + "\nReturn strictly JSON matching the requested schema.",
            response_schema=_AUTO_FX_SCHEMA,
            model=eff_model,
            thinking_budget=think_budget,
            video_bytes=mp4_bytes,
            video_fps=used_fps,
            temperature=0.2,
        )
    except Exception as exc:
        return {"ok": False, "error": f"Auto-FX failed: {exc}"}
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    cues, warnings = sanitize_fx_cues_for_hardware(
        data.get("fxCues") or [],
        drop_sec=drop_sec,
        total_sec=total_sec,
    )
    return {
        "ok": True,
        "model": eff_model,
        "profile": prof_key,
        "thinkingBudget": think_budget,
        "videoKb": round(len(mp4_bytes) / 1024.0, 1),
        "sampledFps": used_fps,
        "summary": str(data.get("summary") or f"Generated {len(cues)} video-synced FX cues."),
        "warnings": warnings,
        "fxCues": cues,
    }


def ai_tweak_show_cues(
    *,
    instruction: str,
    spec_dict: dict[str, Any],
    audio_analysis: dict[str, Any] | None = None,
    call_fn: Callable[..., dict[str, Any]] | None = None,
    profile: str = "",
    fast: bool | None = None,
    model: str = "",
) -> dict[str, Any]:
    """Apply a 1-line plain-English creative tweak to a show's FX cues & settings."""
    inst = str(instruction or "").strip()
    if not inst:
        return {"ok": False, "error": "Enter a tweak instruction first (e.g., 'move flashes to every 4 bars')"}
    prof_model, think_budget, prof_key = resolve_copilot_profile(profile, fast=fast)
    eff_model = str(model or prof_model).strip() or prof_model

    drop_sec = float((audio_analysis or {}).get("dropSec") or spec_dict.get("djDropSec") or spec_dict.get("introDurationSec") or 13.67)
    total_sec = float((audio_analysis or {}).get("durationSec") or spec_dict.get("videoHoldSec") or 37.0)
    audio_ctx = _format_audio_context(audio_analysis, drop_sec=drop_sec, total_sec=total_sec)
    current_state = {
        "name": spec_dict.get("name"),
        "djDropSec": drop_sec,
        "videoHoldSec": total_sec,
        "keepLightsOff": bool(spec_dict.get("keepLightsOff", False)),
        "fogBurstSec": float(spec_dict.get("fogBurstSec") or 0.0),
        "denonVol": int(spec_dict.get("denonVol") or 70),
        "screenRouting": normalize_screen_routing(spec_dict.get("screenRouting"), show_id=str(spec_dict.get("id") or "")),
        "fxCues": spec_dict.get("fxCues") or [],
    }
    prompt = (
        f"Current show state:\n{json.dumps(current_state, indent=2)}\n\n"
        f"{audio_ctx}\n"
        f"USER TWEAK INSTRUCTION: {inst}\n\n"
        "Return the FULL updated `fxCues` array (preserving untouched cues verbatim), "
        "plus optional updated `keepLightsOff`, `fogBurstSec`, `denonVol`, or `screenRouting` "
        "(leave optional fields null if unchanged), and a brief 1-sentence `summary`."
    )
    fn = call_fn or _default_gemini_json_call
    try:
        data = fn(
            prompt=prompt,
            system_instruction=HARDWARE_CONTRACT + "\nReturn strictly JSON matching the requested schema.",
            response_schema=_TWEAK_SCHEMA,
            model=eff_model,
            thinking_budget=think_budget,
            temperature=0.15,
        )
    except Exception as exc:
        return {"ok": False, "error": f"AI Tweak failed: {exc}"}

    cues, warnings = sanitize_fx_cues_for_hardware(
        data.get("fxCues") if data.get("fxCues") is not None else (spec_dict.get("fxCues") or []),
        drop_sec=drop_sec,
        total_sec=total_sec,
    )
    patch: dict[str, Any] = {"fxCues": cues}
    if data.get("keepLightsOff") is not None:
        patch["keepLightsOff"] = bool(data["keepLightsOff"])
    if data.get("fogBurstSec") is not None:
        patch["fogBurstSec"] = round(max(0.0, min(FX_LOCAL_MAX_FOG_SEC, float(data["fogBurstSec"]))), 1)
    if data.get("denonVol") is not None:
        patch["denonVol"] = max(30, min(75, int(data["denonVol"])))
    if isinstance(data.get("screenRouting"), dict):
        patch["screenRouting"] = normalize_screen_routing(
            data["screenRouting"], show_id=str(spec_dict.get("id") or "")
        )
    return {
        "ok": True,
        "model": eff_model,
        "profile": prof_key,
        "thinkingBudget": think_budget,
        "summary": str(data.get("summary") or "Applied tweak to show FX cues."),
        "warnings": warnings,
        "patch": patch,
    }
