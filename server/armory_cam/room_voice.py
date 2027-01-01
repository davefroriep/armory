"""OptiPlex Room Voice Engine — PowerConf S330 far-field mic capture, Silero VAD, faster-whisper ASR, and TTS readback.

Designed to live inside `ArmoryCamDVR` (`armory_cam_server.py`) and relay spoken commands to
Armory Fit (`POST /api/voice` / `GET /api/voice/events`) while automatically opening the
PowerConf S330 microphone ONLY during active Strength workouts (or explicit dashboard test /
"always" mode) via WASAPI Shared Mode when local so Windows 11 Voice Typing (`Win + H`)
stays unblocked.
"""

from __future__ import annotations

import asyncio
from collections import Counter, OrderedDict, deque
import concurrent.futures
from collections import deque
import ctypes
from dataclasses import dataclass
import hashlib
import io
import json
import logging
import math
import os
from pathlib import Path
import queue
import re
import site
import subprocess
import sys
import threading
import time
from typing import Any, Callable, Sequence
import urllib.parse
import urllib.request
import wave

import numpy as np
from scipy.signal import butter, lfilter, resample_poly, sosfilt, sosfiltfilt
import sounddevice as sd

try:
    from .aec_linein import LineInAecProcessor
except ImportError:
    from aec_linein import LineInAecProcessor  # type: ignore[no-redef]

try:
    from .dual_mic_dsp import nlms_cancel
except ImportError:
    from dual_mic_dsp import nlms_cancel  # type: ignore[no-redef]

try:
    from .voice_lookup import ALL_LOOKUP_PREWARM_PHRASES as _LOOKUP_PREWARM_PHRASES
except ImportError:
    from voice_lookup import ALL_LOOKUP_PREWARM_PHRASES as _LOOKUP_PREWARM_PHRASES  # type: ignore[no-redef]

try:
    from .voice_arbiter import (
        Cand as _ArbCand,
        decide as _arb_decide,
        is_repetition as _arb_is_repetition,
        looks_like_command as _arb_looks_like_command,
        normalize_for_app as _arb_normalize_for_app,
        normalize_spoken_numbers as _arb_normalize_spoken_numbers,
        number_key as _arb_number_key,
    )
    from .vocal_ai import get_stripper as _get_vocal_stripper
    from .parakeet_asr import (
        get_cohere_nano as _get_cohere_nano,
        get_parakeet as _get_parakeet,
    )
except ImportError:
    from voice_arbiter import (  # type: ignore[no-redef]
        Cand as _ArbCand,
        decide as _arb_decide,
        is_repetition as _arb_is_repetition,
        looks_like_command as _arb_looks_like_command,
        normalize_for_app as _arb_normalize_for_app,
        normalize_spoken_numbers as _arb_normalize_spoken_numbers,
        number_key as _arb_number_key,
    )
    from vocal_ai import get_stripper as _get_vocal_stripper  # type: ignore[no-redef]
    from parakeet_asr import (  # type: ignore[no-redef]
        get_cohere_nano as _get_cohere_nano,
        get_parakeet as _get_parakeet,
    )

SAMPLE_RATE_16K = 16_000
VAD_FRAME_SAMPLES = 512  # 32 ms @ 16 kHz (native Silero VAD window)
VAD_CONTEXT_SAMPLES = 64
VAD_IDLE_RESET_FRAMES = 94  # ~3.0 s of idle non-speech -> reset Silero LSTM to prevent music drift
PRE_ROLL_FRAMES = 18     # ~576 ms pre-roll so far-field "Ar-" onset of "Armory" is never clipped
ARM_WINDOW_MS = 7_000
MAX_RECENT_TRANSCRIPTS = 12
IDLE_TV_WAKE_THRESHOLD: float = 0.55
AEC_TV_HANGOVER_SEC: float = 6.0
BORDERLINE_OWW_VERIFY_THRESHOLD: float = 0.60
OWW_MIN_TRIGGER_PEAK_LINEAR: float = 0.025  # ~ -32.0 dBFS peak floor to reject quiet-room OWW spikes
OWW_MIN_TRIGGER_RMS_LINEAR: float = 0.0045  # ~ -46.9 dBFS RMS floor
STALE_CONTEXT_TIMEOUT_SEC: float = 300.0    # Auto-clear orphaned context_active after 5 min with no SSE/wallboard
HOST_API_PREFERENCE = (
    "Windows WASAPI",
    "MME",
    "Windows DirectSound",
    "Windows WDM-KS",
)
DEFAULT_TTS_VOICE = "kokoro:am_michael"
KOKORO_BLENDS: dict[str, dict[str, float]] = {
    "onyx_fenrir_epic": {"am_onyx": 0.55, "am_fenrir": 0.45},
    "onyx_george_hbo": {"am_onyx": 0.55, "bm_george": 0.45},
}
ATLAS_VOICE_CATALOG: tuple[dict[str, str], ...] = (
    # Local GPU Instant (~70-110 ms, $0, 100% offline)
    {
        "id": "kokoro:am_onyx",
        "slug": "kokoro_am_onyx",
        "name": "Onyx",
        "tier": "local",
        "engine": "Kokoro GPU",
        "latency": "~80 ms · Offline · Free",
        "vibe": "Deep commanding baritone — grounded, heavy Atlas presence.",
    },
    {
        "id": "kokoro:am_fenrir",
        "slug": "kokoro_am_fenrir",
        "name": "Fenrir",
        "tier": "local",
        "engine": "Kokoro GPU",
        "latency": "~80 ms · Offline · Free",
        "vibe": "Bold, resonant, slightly punchier power-announcer cadence.",
    },
    {
        "id": "kokoro:onyx_fenrir_epic",
        "slug": "kokoro_onyx_fenrir_epic",
        "name": "Onyx + Fenrir Blend",
        "tier": "local",
        "engine": "Kokoro GPU Blend",
        "latency": "~85 ms · Offline · Free",
        "vibe": "55/45 custom blend — deep Onyx rumble + Fenrir punch.",
    },
    {
        "id": "kokoro:onyx_george_hbo",
        "slug": "kokoro_onyx_george_hbo",
        "name": "Onyx + George Blend",
        "tier": "local",
        "engine": "Kokoro GPU Blend",
        "latency": "~85 ms · Offline · Free",
        "vibe": "55/45 deep baritone with subtle British Jarvis polish.",
    },
    {
        "id": "kokoro:bm_george",
        "slug": "kokoro_bm_george",
        "name": "George (UK)",
        "tier": "local",
        "engine": "Kokoro GPU",
        "latency": "~80 ms · Offline · Free",
        "vibe": "Crisp British AI commander (closest local Jarvis feel).",
    },
    {
        "id": "kokoro:am_adam",
        "slug": "kokoro_am_adam",
        "name": "Adam (Local)",
        "tier": "local",
        "engine": "Kokoro GPU",
        "latency": "~80 ms · Offline · Free",
        "vibe": "Clean, assertive American male voice.",
    },
    {
        "id": "kokoro:am_michael",
        "slug": "kokoro_am_michael",
        "name": "Michael (Current)",
        "tier": "local",
        "engine": "Kokoro GPU",
        "latency": "~80 ms · Offline · Free",
        "vibe": "Your current baseline voice for A/B comparison.",
    },
    # ElevenLabs Flash v2.5 Studio HD (~300-450 ms fresh, 0 ms cached locally)
    {
        "id": "elevenlabs:pNInz6obpgDQGcFmaJgB",
        "slug": "el_adam",
        "name": "Adam Studio",
        "tier": "elevenlabs",
        "engine": "ElevenLabs Flash v2.5",
        "latency": "~350 ms · 0 ms cached",
        "vibe": "Dominant, firm, ultra-clean studio strength coach.",
    },
    {
        "id": "elevenlabs:nPczCjzI2devNBz1zQrb",
        "slug": "el_brian",
        "name": "Brian Studio",
        "tier": "elevenlabs",
        "engine": "ElevenLabs Flash v2.5",
        "latency": "~350 ms · 0 ms cached",
        "vibe": "Deep, resonant broadcast voice — effortless authority.",
    },
    {
        "id": "elevenlabs:SOYHLrjzK2X1ezoPC6cr",
        "slug": "el_harry",
        "name": "Harry Studio",
        "tier": "elevenlabs",
        "engine": "ElevenLabs Flash v2.5",
        "latency": "~350 ms · 0 ms cached",
        "vibe": "Fierce, intense warrior energy — true Atlas vibe.",
    },
    {
        "id": "elevenlabs:pqHfZKP75CvOlQylNhV4",
        "slug": "el_bill",
        "name": "Bill Studio",
        "tier": "elevenlabs",
        "engine": "ElevenLabs Flash v2.5",
        "latency": "~350 ms · 0 ms cached",
        "vibe": "Mature, gravelly, wise authoritative baritone.",
    },
    {
        "id": "elevenlabs:IKne3meq5aSn9XLyUdCD",
        "slug": "el_charlie",
        "name": "Charlie Studio",
        "tier": "elevenlabs",
        "engine": "ElevenLabs Flash v2.5",
        "latency": "~350 ms · 0 ms cached",
        "vibe": "Deep, confident, natural conversational partner.",
    },
    {
        "id": "elevenlabs:JBFqnCBsd6RMkjVDRZzb",
        "slug": "el_george",
        "name": "George Studio (UK)",
        "tier": "elevenlabs",
        "engine": "ElevenLabs Flash v2.5",
        "latency": "~350 ms · 0 ms cached",
        "vibe": "Warm, rich Hollywood-grade British AI.",
    },
)
TTS_VOICES = (
    "kokoro:am_michael",
    "kokoro:am_onyx",
    "kokoro:am_fenrir",
    "kokoro:onyx_fenrir_epic",
    "kokoro:onyx_george_hbo",
    "kokoro:bm_george",
    "kokoro:am_adam",
    "kokoro:am_echo",
    "kokoro:am_eric",
    "elevenlabs:pNInz6obpgDQGcFmaJgB",
    "elevenlabs:nPczCjzI2devNBz1zQrb",
    "elevenlabs:SOYHLrjzK2X1ezoPC6cr",
    "elevenlabs:pqHfZKP75CvOlQylNhV4",
    "elevenlabs:IKne3meq5aSn9XLyUdCD",
    "elevenlabs:JBFqnCBsd6RMkjVDRZzb",
    "elevenlabs:onwK4e9ZLuTAKqWW03F9",
    "en-US-AndrewMultilingualNeural",
    "en-US-AvaMultilingualNeural",
)
_ELEVENLABS_VOICE_RE = re.compile(r"^elevenlabs:[A-Za-z0-9_-]{6,64}$")
_ELEVENLABS_LIVE_MODEL = "eleven_flash_v2_5"
_ELEVENLABS_TIMEOUT_SEC = 5.0
_LEGACY_TTS_VOICE_MAP = {
    "en-US-AndrewNeural": "en-US-AndrewMultilingualNeural",
    "en-US-AvaNeural": "en-US-AvaMultilingualNeural",
    "sapi": DEFAULT_TTS_VOICE,
}
_KOKORO_NEGATIVE_TTL_SEC = 60.0
_EDGE_TTS_TIMEOUT_SEC = 3.5
PREWARM_TTS_PHRASES: tuple[str, ...] = (
    "Armory room mic ready",
    "Armory mic on",
    "Didn't catch that",
    "Need weight and reps",
    "Start a workout first",
    "Open a workout first",
    "Open active workout",
    "Didn't find that exercise",
    "Could not log set",
    "No rest running",
    "Not running",
    "Not paused",
    "Nothing to undo",
    "Undid last set",
    "Undid last",
    "No empty sets",
    "All sets logged",
    "Workout complete",
    "Rest skipped",
    "Rest started",
    "Added 30 seconds",
    "Minus 30 seconds",
    "Set added",
    "Next exercise",
    "Previous exercise",
    "Clip saved",
    "Clipping last set",
    "No other views",
    "No video playing",
    "Buddy mode on",
    "Buddy mode off",
    "Workout paused",
    "Workout resumed",
    "Running quick diagnostics",
    *_LOOKUP_PREWARM_PHRASES,
)

HALLUCINATION_EXACT = frozenset({
    "",
    "you",
    "thank you",
    "thank you.",
    "thanks",
    "thanks for watching",
    "thank you for watching",
    "thank you very much",
    "thanks so much",
    "bye",
    "bye.",
    "bye-bye",
    "goodbye",
    "see you next time",
    "subscribe",
    "please subscribe",
    "the end",
    "silence",
    "music",
    "applause",
    "hmm",
    "uh",
    "um",
    "blank audio",
    "blankaudio",
    "youre welcome",
    "you're welcome",
})


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(v)))


def _no_window_kwargs() -> dict[str, Any]:
    if hasattr(subprocess, "CREATE_NO_WINDOW"):
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    return {}


def is_hallucination(text: str) -> bool:
    """Reject known Whisper silence/noise hallucinations, repetition loops, and punctuation-only strings."""
    cleaned = re.sub(r"[^a-z0-9\s]", "", text.lower()).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned:
        return True
    if cleaned in HALLUCINATION_EXACT:
        return True
    words = cleaned.split()
    if len(words) >= 3 and len(set(words)) == 1 and words[0] in {"you", "the", "a", "uh", "um", "bye"}:
        return True
    if len(words) >= 6:
        top_count = Counter(words).most_common(1)[0][1]
        if top_count * 5 >= len(words) * 3:
            return True
    return False


def is_prompt_echo(text: str, prompt: str) -> bool:
    """Detect when Whisper regurgitates a long run of the `initial_prompt` vocabulary list."""
    t_toks = re.findall(r"[a-z0-9]+", str(text or "").lower())
    if len(t_toks) < 8:
        return False
    p_toks = set(re.findall(r"[a-z0-9]+", str(prompt or "").lower()))
    if not p_toks:
        return False
    matched = sum(1 for tok in t_toks if tok in p_toks)
    return (matched / float(len(t_toks))) >= 0.70


def normalize_wake_text(text: str) -> str:
    """Lightweight normalization aligned with `src/lifts/voiceParser.ts` wake matching."""
    s = text.lower()
    s = re.sub(r"[—–\-/,]+", " ", s)
    s = re.sub(r"['’]", "", s)
    return re.sub(r"\s+", " ", s).strip()


def wake_phrase_slug(phrase: str) -> str:
    """Normalize a wake phrase (e.g. 'hey armory') into its file/folder slug ('hey_armory')."""
    return re.sub(r"[^a-z0-9]+", "_", str(phrase or "").strip().lower()).strip("_") or "hey_armory"


def encode_pcm16_wav_bytes(pcm: np.ndarray, sr: int = SAMPLE_RATE_16K) -> bytes:
    """Encode 1D mono or 2D `(N, 2)` stereo float32 audio into 16 kHz 16-bit PCM WAV bytes."""
    raw = np.asarray(pcm, dtype=np.float32)
    if raw.ndim == 2 and raw.shape[1] == 2:
        n_ch = 2
        arr = raw
    else:
        n_ch = 1
        arr = raw.reshape(-1)
    pcm16 = np.clip(np.round(arr * 32767.0), -32768, 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(n_ch)
        wf.setsampwidth(2)
        wf.setframerate(int(sr))
        wf.writeframes(pcm16.tobytes())
    return buf.getvalue()


def resolve_oww_model_name(wake_word: str) -> str:
    """Map configured wake phrase ('hey armory', 'hey apollo', 'apollo', or 'hey jarvis') to its ONNX model stem."""
    w = re.sub(r"\s+", " ", (wake_word or "hey jarvis").strip().lower())
    if "armory" in w or "armoury" in w:
        return "hey_armory_v0.1"
    if "hey apollo" in w:
        return "hey_apollo_v0.1"
    if "apollo" in w:
        return "apollo_v0.1"
    return "hey_jarvis_v0.1"


def oww_model_key_to_wake_word(key: str, fallback: str = "hey jarvis") -> str:
    """Map an openWakeWord model key back to its canonical spoken wake phrase."""
    k = str(key or "").strip().lower()
    if "hey_apollo" in k:
        return "hey apollo"
    if "apollo" in k:
        return "apollo"
    if "armory" in k or "armoury" in k:
        return "hey armory"
    if "jarvis" in k:
        return "hey jarvis"
    return fallback


def _wake_regex(wake_word: str) -> re.Pattern[str]:
    wake_raw = (wake_word or "armory").strip().lower() or "armory"
    if "armory" in wake_raw or "armoury" in wake_raw:
        alts = [
            "hey armory",
            "hey armoury",
            "ok armory",
            "okay armory",
            "armory",
            "armoury",
            "armorys",
            "armourys",
            "armory fit",
            "armoryfit",
            "amory",
            "emory",
            "army",
            "arm re",
            "arm ree",
            "armery",
            "armary",
            "ormory",
            "armorie",
            "armor",
            "armored",
        ]
    elif "apollo" in wake_raw:
        alts = [
            "hey apollo",
            "ok apollo",
            "okay apollo",
            "apollo",
            "apolo",
        ]
    elif "jarvis" in wake_raw:
        alts = [
            "hey jarvis",
            "ok jarvis",
            "okay jarvis",
            "hey jarvas",
            "hey jarvus",
            "hey jarves",
            "jarvis",
            "jarvas",
            "jarvus",
            "jarves",
            "jarvish",
        ]
    else:
        alts = [wake_raw]
    joined = "|".join(re.escape(a) for a in alts)
    return re.compile(rf"\b(?:hey\s+|ok\s+|okay\s+)?(?:{joined})\b", re.IGNORECASE)


def format_wake_display(wake_word: str) -> str:
    clean = re.sub(r"\s+", " ", (wake_word or "armory").strip())
    if not clean:
        return "Armory"
    return " ".join(w[0].upper() + w[1:] for w in clean.split(" "))


_WAKE_REPEAT_LEAD_RE = re.compile(
    r"^(?:hey|hi|ok|okay|yo|oh|uh|um|eh|a|the|and|meet|eat|beat|heat|mate|may|pay|say|way|my|they|we|me|he)\s+",
    re.IGNORECASE,
)
_WAKE_REPEAT_CMD_VERBS = frozenset({
    "open", "close", "shut", "turn", "play", "pause", "stop", "start", "resume",
    "record", "clip", "replay", "log", "set", "add", "skip", "next", "prev",
    "previous", "undo", "go", "show", "hide", "mute", "unmute", "volume", "switch",
    "delete", "clear", "cancel", "finish", "welcome", "check", "done",
})


def strip_wake_word(text: str, wake_word: str = "armory") -> str:
    """Strip any leading (including repeated) wake word + punctuation, returning the clean command tail."""
    raw = re.sub(r"\s+", " ", str(text or "")).strip()
    if not raw:
        return ""
    pat = _wake_regex(wake_word)
    # Strip repeated leading occurrences of the wake word (including ASR-garbled repeats like "hey jarvis, meet jarvis, ...")
    cur = raw
    stripped_any = False
    for _ in range(4):
        m = pat.match(cur)
        if m:
            cur = cur[m.end():].lstrip(" ,.!?:;—–-")
            stripped_any = True
            continue
        lead = _WAKE_REPEAT_LEAD_RE.match(cur)
        if lead:
            rest = cur[lead.end():]
            m2 = pat.match(rest)
            if m2 and (stripped_any or len(rest[m2.end():].lstrip(" ,.!?:;—–-")) > 0):
                cur = rest[m2.end():].lstrip(" ,.!?:;—–-")
                stripped_any = True
                continue
        if stripped_any:
            m_any = re.match(r"^([a-z']{1,7})\s+", cur, re.IGNORECASE)
            if m_any and m_any.group(1).lower() not in _WAKE_REPEAT_CMD_VERBS:
                rest = cur[m_any.end():]
                m2 = pat.match(rest)
                if m2:
                    cur = rest[m2.end():].lstrip(" ,.!?:;—–-")
                    continue
        break
    return cur.strip()


def matches_wake_word(text: str, wake_word: str = "armory") -> bool:
    """Return True if `text` contains the configured wake word (or common ASR variants)."""
    norm = normalize_wake_text(text)
    if not norm:
        return False
    return bool(_wake_regex(wake_word).search(norm))


def matches_any_wake_word(text: str, wake_words: Iterable[str]) -> bool:
    """Return True if `text` matches any configured wake word."""
    return any(matches_wake_word(text, w) for w in wake_words if str(w or "").strip())


def strip_any_wake_word(text: str, wake_words: Iterable[str]) -> str:
    """Strip any leading (including repeated) wake word in `wake_words` (iteratively up to 4 passes)."""
    cur = re.sub(r"\s+", " ", str(text or "")).strip()
    if not cur:
        return ""
    wakes = [str(w).strip() for w in wake_words if str(w or "").strip()]
    for _ in range(4):
        matched = False
        for w in wakes:
            nxt = strip_wake_word(cur, w)
            if nxt != cur:
                cur = nxt
                matched = True
                break
        if not matched:
            break
    return cur


def has_command_tail(text: str, wake_word: str = "armory") -> bool:
    """Return True if user spoke a command after the wake word in the same utterance."""
    norm = normalize_wake_text(text)
    if not norm:
        return False
    last_end = -1
    for m in _wake_regex(wake_word).finditer(norm):
        last_end = m.end()
    if last_end < 0:
        return False
    return bool(norm[last_end:].strip(" .,!?:;"))


_CANCEL_CMD_RE = re.compile(
    r"^(?:cancel(?:\s+(?:that|it|listening))?|never\s*mind(?:\s+(?:that|it))?|nvm|forget\s+it|disregard|abort(?:\s+listening)?)$",
    re.IGNORECASE,
)

_BARE_CANCEL_ACTION_RE = re.compile(
    r"^(?:cancel(?:\s+(?:that|it))?)$",
    re.IGNORECASE,
)


def is_cancel_command(text: str, wake_word: str = "armory") -> bool:
    """Return True when `text` is an explicit cancel/nevermind command to drop listening silently."""
    tail = strip_wake_word(text, wake_word)
    norm = re.sub(r"[^a-z0-9\s]", " ", tail.lower())
    norm = re.sub(r"\s+", " ", norm).strip()
    norm = re.sub(r"^(?:please|uh|um|ok|okay|wait|actually)\s+", "", norm).strip()
    return bool(norm and _CANCEL_CMD_RE.match(norm))


def is_bare_cancel_action(text: str, wake_word: str = "armory") -> bool:
    """Return True when `text` is bare 'cancel' / 'cancel that' / 'cancel it' (for closing active replay)."""
    tail = strip_wake_word(text, wake_word)
    norm = re.sub(r"[^a-z0-9\s]", " ", tail.lower())
    norm = re.sub(r"\s+", " ", norm).strip()
    norm = re.sub(r"^(?:please|uh|um|ok|okay|wait|actually)\s+", "", norm).strip()
    return bool(norm and _BARE_CANCEL_ACTION_RE.match(norm))


_GENERIC_APP_BIAS = frozenset({
    "armory", "check", "done", "log", "undo", "uncheck", "clear", "cancel", "nevermind",
    "back", "go back", "next exercise", "previous exercise", "go to exercise",
    "add set", "add set to last exercise", "delete empty sets",
    "skip rest", "add 30 seconds", "start hold", "bodyweight", "reps",
    "pause workout", "resume workout", "finish workout", "rpe",
    "camera", "record set", "record rack", "record smith", "rack camera", "smith camera",
    "clip that", "save clip", "clip rack", "clip smith",
    "replay", "replay slow", "play set", "switch views", "close video",
    "guest record", "guest rack", "guest smith",
    "buddy mode", "buddy mode on", "buddy mode off", "solo mode",
})


def _prioritize_bias_phrases(
    phrases: Sequence[str],
    seen_lower: set[str],
    limit: int,
    *,
    include_generic: bool = True,
) -> list[str]:
    """Place active workout exercises & custom terms BEFORE generic static commands so they are never truncated."""
    specific: list[str] = []
    generic: list[str] = []
    seen = set(seen_lower)
    for raw in phrases:
        clean = re.sub(r"\s+", " ", str(raw or "")).strip()
        low = clean.lower()
        if not clean or low in seen:
            continue
        seen.add(low)
        if low in _GENERIC_APP_BIAS:
            if include_generic:
                generic.append(clean)
        else:
            specific.append(clean)
    return (specific + generic)[:limit]


WHISPER_MAX_LENGTH: int = 448
WHISPER_MAX_NEW_TOKENS: int = 96
WHISPER_SINGLE_PART_MAX_TOKENS: int = 216  # < 448 // 2 - 1 (223) so faster-whisper never slices off lead_sentences
WHISPER_SOT_OVERHEAD_TOKENS: int = 10      # sot_prev + sot_sequence + optional no_timestamps + safety cushion


def _estimate_whisper_tokens(text: str, hf_tokenizer: Any | None = None) -> int:
    clean = str(text or "").strip()
    if not clean:
        return 0
    if hf_tokenizer is not None:
        try:
            enc = hf_tokenizer.encode(" " + clean, add_special_tokens=False)
            ids = getattr(enc, "ids", enc)
            return len(ids)
        except Exception:
            pass
    return max(len(clean.split()) * 2, len(clean) // 3)


def _trim_comma_tail_to_budget(text: str, max_tokens: int, hf_tokenizer: Any | None = None) -> str:
    clean = str(text or "").strip()
    if not clean or max_tokens <= 0:
        return ""
    if _estimate_whisper_tokens(clean, hf_tokenizer) <= max_tokens:
        return clean
    parts = [p.strip() for p in clean.split(",") if p.strip()]
    if len(parts) > 1:
        kept: list[str] = []
        for p in parts:
            cand = ", ".join([*kept, p])
            if _estimate_whisper_tokens(cand, hf_tokenizer) <= max_tokens:
                kept.append(p)
            else:
                break
        if kept:
            out = ", ".join(kept)
            if clean.endswith(".") and not out.endswith("."):
                if _estimate_whisper_tokens(out + ".", hf_tokenizer) <= max_tokens:
                    out += "."
            return out
    words = clean.split()
    lo, hi = 0, len(words)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if _estimate_whisper_tokens(" ".join(words[:mid]), hf_tokenizer) <= max_tokens:
            lo = mid
        else:
            hi = mid - 1
    return " ".join(words[:lo]).strip()


def fit_whisper_prompt_budget(
    prompt: str | None,
    hotwords: str | None,
    *,
    max_new_tokens: int = WHISPER_MAX_NEW_TOKENS,
    max_length: int = WHISPER_MAX_LENGTH,
    hf_tokenizer: Any | None = None,
) -> tuple[str | None, str | None]:
    """Enforce Whisper `initial_prompt` + `hotwords` + `max_new_tokens <= max_length` (448)
    while keeping each part < 223 tokens so faster-whisper never chops off `lead_sentences`."""
    total_budget = max(0, int(max_length) - int(max_new_tokens) - WHISPER_SOT_OVERHEAD_TOKENS)
    single_cap = min(WHISPER_SINGLE_PART_MAX_TOKENS, max(0, int(max_length) // 2 - 4))

    p_out = _trim_comma_tail_to_budget(prompt, min(single_cap, total_budget), hf_tokenizer) if prompt else prompt
    p_toks = _estimate_whisper_tokens(p_out or "", hf_tokenizer) if p_out else 0

    hw_budget = max(0, min(single_cap, total_budget - p_toks))
    if hotwords and hw_budget > 0:
        hw_out: str | None = _trim_comma_tail_to_budget(hotwords, hw_budget, hf_tokenizer) or None
    else:
        hw_out = None if hotwords else hotwords
    hw_toks = _estimate_whisper_tokens(hw_out or "", hf_tokenizer) if hw_out else 0

    if prompt and hotwords and hw_toks < 80 and total_budget >= 180:
        p_cap = min(single_cap, total_budget - 110)
        p_out = _trim_comma_tail_to_budget(prompt, p_cap, hf_tokenizer)
        p_toks = _estimate_whisper_tokens(p_out or "", hf_tokenizer)
        hw_out = _trim_comma_tail_to_budget(hotwords, min(single_cap, max(0, total_budget - p_toks)), hf_tokenizer) or None

    return (p_out or None) if prompt is not None else None, (hw_out or None) if hotwords is not None else None


def build_whisper_prompt(
    wake_word: str,
    bias_phrases: Sequence[str] = (),
    *,
    workout_active: bool = True,
    replay_active: bool = False,
) -> tuple[str, str]:
    """Build concise Whisper `initial_prompt` + `hotwords` tailored to active workout vs idle room mode.

    Kept compact so `initial_prompt` stays well under faster-whisper's 223-token tail slice (preserving
    `lead_sentences`) and `initial_prompt + hotwords + max_new_tokens` stays well under Whisper's 448 ceiling.
    Walk-in guest names (especially "Jared", which collides phonetically with "Jarvis") are intentionally
    omitted from Whisper prompts so "Hey Jarvis" is never hijacked into "Hey, Jared is..."; Whisper and
    Parakeet recognize normal names naturally and ShowDirector matches all phonetic variants.
    """
    wake = (wake_word or "armory").strip() or "armory"
    wake_cap = format_wake_display(wake)
    room_shared = [
        "open the gym",
        "open gym",
        "close the gym",
        "close gym",
        "shut down",
        "play music",
        "pause music",
        "next song",
        "volume up",
        "volume down",
        "mute",
        "unmute",
        "movie mode",
        "TV mode",
        "treadmill mode",
        "music mode",
        "night mode",
        "normal mode",
        "I just hit a PR",
        "new PR",
        "I PR'd",
        "we have guests",
        "welcome to the Armory",
        "stop show",
        "rack lights",
        "smith lights",
        "tread fan",
        "treadmill fan",
        "launch remote",
        "look up",
        "google",
        "search",
        "deep search",
        "think harder",
        "dig deeper",
        "research",
    ]
    room_idle_only = [
        "SmartSpin TV",
        "Fire TV Cube",
        "Hisense home",
        "back to Cube",
        "exit AirPlay",
        "wallboard",
        "previous song",
        "set volume to 50",
        "run diagnostics",
    ]
    replay_hotwords = ["cancel playback", "stop playback", "close video"] if replay_active else []
    if not workout_active:
        lead_sentences = (
            f"{wake_cap}, open the gym. "
            f"{wake_cap}, close the gym. "
            f"{wake_cap}, music mode. "
            f"{wake_cap}, look up tomorrow's weather. "
        )
        all_terms = [*room_shared, *room_idle_only, *replay_hotwords]
        prompt = lead_sentences + ", ".join(all_terms) + "."
        hotwords = ", ".join([
            wake_cap,
            "open the gym", "open gym", "close the gym", "close gym", "shut down",
            "music mode", "movie mode", "treadmill mode", "night mode",
            "play music", "pause music", "next song", "volume up", "volume down", "mute",
            "Denon", "Hisense", "back to Cube", "AirPlay",
            "launch remote", "lights", "tread fan", "PR", "stop show",
            "look up", "google", "deep search", "think harder", "dig deeper",
            *replay_hotwords,
        ])
        return prompt, hotwords

    # Always lead `initial_prompt` with natural punctuated wake+command pairs so Whisper biases
    # strongly toward the wake word over music rather than substituting similar-sounding words.
    lead_sentences = (
        f"{wake_cap}, record this. "
        f"{wake_cap}, done. "
        f"{wake_cap}, check. "
        f"{wake_cap}, start the hold. "
    )
    workout_core = [
        "start hold",
        "rpe",
        "next exercise",
        "go to exercise",
        "add set",
        "skip rest",
        "record rack",
        "clip that",
        "replay slow",
        "switch views",
        "buddy mode",
        "undo",
        "uncheck",
        "clear",
        "cancel",
        "nevermind",
    ]
    core = workout_core + room_shared
    seen = {x.lower() for x in core}
    seen.add(wake.lower())
    extras = _prioritize_bias_phrases(bias_phrases, seen, 10)
    all_terms = core + extras
    prompt = lead_sentences + ", ".join(all_terms) + "."
    hotwords = ", ".join([
        wake_cap, "record this", "done", "check", "start hold", "skip rest", "next exercise",
        "add set", "undo", "uncheck", "clear", "cancel", "rack", "smith",
        "replay", *replay_hotwords, "switch views", "play music", "next song",
        "volume up", "volume down", "mute", "Denon", "Hisense", "back to Cube", "AirPlay",
        "music mode", "movie mode", "treadmill mode", "night mode", "launch remote",
        "lights", "tread fan", "PR", "open the gym", "close the gym", "shut down", "stop show",
        "look up", "google", "deep search", "think harder",
        *extras[:6],
    ])
    return prompt, hotwords


def build_remote_mic_prompt(wake_word: str, bias_phrases: Sequence[str] = ()) -> tuple[str, str]:
    """Focused lifting-command prompt for chest-strap Clicker triggers (zero TV/guest clutter)."""
    seen = {
        "225 for 10", "185 for 8", "135 for 12", "35s for 12", "for 10",
        "last set was 160 for 10", "2b set 1 12 reps",
        "rpe 8.5", "add 30 seconds", "skip rest", "check", "done", "next exercise",
        "add set", "undo", "record this", "clip that", "replay slow",
    }
    filtered_bias = [
        p for p in bias_phrases
        if not any(bad in str(p or "").lower() for bad in ("smartspin", "fire tv", "matt", "ryder", "jenna", "avenleigh", "brynn", "jared", "mark", "welcome to"))
    ]
    clean_extras = _prioritize_bias_phrases(filtered_bias, seen, 20, include_generic=False)

    base_sentences = (
        "225 for 10. 185 for 8. 135 for 12. 35s for 12. For 10. "
        "Last set was 160 for 10. 2B set 1 12 reps. "
        "RPE 8.5. Add 30 seconds. Skip rest. Check. Done. "
        "Next exercise. Add set. Undo. Record this. Clip that. Replay slow."
    )
    prompt = f"{base_sentences} {', '.join(clean_extras)}." if clean_extras else base_sentences
    hotwords = ", ".join([
        "225", "225 for 10", "for 10", "for 8", "185", "135", "160", "205", "275", "315",
        "last set was", "set 1", "set 2", "set 3",
        "rpe", "add 30 seconds", "skip rest", "check", "done",
        "next exercise", "add set", "undo", "record this", "clip that", "replay slow",
        *clean_extras[:10],
    ])
    return prompt, hotwords


@dataclass
class RoomVoiceConfig:
    enabled: bool = True
    device_match: str = "PowerConf S330"
    speaker_match: str = "PowerConf S330"
    listen_mode: str = "workout"  # "workout" | "always"
    model_size: str = "small.en"  # empirically 18/18 (100%) over gym music on GTX 1650 CUDA
    beam_size: int = 1
    wake_word: str = "armory"
    extra_wake_words: tuple[str, ...] = ()
    wake_engine: str = "whisper"  # "whisper" | "openwakeword"
    wake_threshold: float = 0.38
    rescue_threshold: float = 0.10  # Two-Tier Silent Rescue Gate: 0.10..wake_threshold checks Whisper w/o ducking (0=off)
    ref_veto_enabled: bool = True
    ref_veto_threshold: float = 0.15
    ref_veto_window_ms: int = 700
    ref_veto_remote_threshold: float = 0.45
    ref_song_bank_enabled: bool = True
    ref_song_bank_threshold: float = 0.93
    preduck_asr_enabled: bool = True
    preduck_asr_ceiling: float = 0.62
    preduck_asr_min_ref_db: float = -55.0
    aec_enabled: bool = True
    aec_device_match: str = "Line In"
    aec_res_over_sub: float = 1.00
    aec_res_g_min: float = 0.20
    aec_vad_threshold: float = 0.42
    speaker_readback: bool = True
    room_command_readback: bool = True
    tts_voice: str = DEFAULT_TTS_VOICE
    set_commit_mode: str = "voice"  # "voice" | "chime"
    vad_threshold: float = 0.48
    min_speech_ms: int = 280
    end_silence_ms: int = 580
    max_utterance_sec: float = 4.8
    rms_gate: float = 0.0025

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": bool(self.enabled),
            "deviceMatch": self.device_match,
            "speakerMatch": self.speaker_match,
            "listenMode": self.listen_mode,
            "modelSize": self.model_size,
            "beamSize": int(self.beam_size),
            "wakeWord": self.wake_word,
            "extraWakeWords": list(self.extra_wake_words),
            "wakeEngine": self.wake_engine,
            "wakeThreshold": round(float(self.wake_threshold), 2),
            "rescueThreshold": round(float(self.rescue_threshold), 2),
            "refVetoEnabled": bool(self.ref_veto_enabled),
            "refVetoThreshold": round(float(self.ref_veto_threshold), 2),
            "refVetoWindowMs": int(self.ref_veto_window_ms),
            "refVetoRemoteThreshold": round(float(self.ref_veto_remote_threshold), 2),
            "refSongBankEnabled": bool(self.ref_song_bank_enabled),
            "refSongBankThreshold": round(float(self.ref_song_bank_threshold), 2),
            "preduckAsrEnabled": bool(self.preduck_asr_enabled),
            "preduckAsrCeiling": round(float(self.preduck_asr_ceiling), 2),
            "preduckAsrMinRefDb": round(float(self.preduck_asr_min_ref_db), 1),
            "aecEnabled": bool(self.aec_enabled),
            "aecDeviceMatch": self.aec_device_match,
            "aecResOverSub": round(float(self.aec_res_over_sub), 2),
            "aecResGMin": round(float(self.aec_res_g_min), 2),
            "aecVadThreshold": round(float(self.aec_vad_threshold), 2),
            "speakerReadback": bool(self.speaker_readback),
            "roomCommandReadback": bool(self.room_command_readback),
            "ttsVoice": self.tts_voice,
            "setCommitMode": self.set_commit_mode,
            "vadThreshold": round(float(self.vad_threshold), 2),
            "minSpeechMs": int(self.min_speech_ms),
            "endSilenceMs": int(self.end_silence_ms),
            "maxUtteranceSec": round(float(self.max_utterance_sec), 1),
            "rmsGate": round(float(self.rms_gate), 4),
        }

    @classmethod
    def from_dict(cls, raw: Any) -> RoomVoiceConfig:
        if not isinstance(raw, dict):
            return cls()
        mode_raw = str(raw.get("listenMode", "workout")).strip().lower()
        listen_mode = "always" if mode_raw == "always" else "workout"
        model_raw = str(raw.get("modelSize", "small.en")).strip()
        model_size = model_raw if model_raw in ("tiny.en", "base.en", "small.en", "medium.en", "distil-large-v3") else "small.en"
        try:
            beam_size = max(1, min(5, int(raw.get("beamSize", 1) or 1)))
        except (TypeError, ValueError):
            beam_size = 1
        wake = str(raw.get("wakeWord") or "armory").strip().lower() or "armory"
        raw_extra = raw.get("extraWakeWords", ())
        extra_list: list[str] = []
        if isinstance(raw_extra, (list, tuple)):
            for item in raw_extra:
                ew = re.sub(r"\s+", " ", str(item or "").strip().lower())
                if ew and ew != wake and ew not in extra_list:
                    extra_list.append(ew)
        extra_wakes = tuple(extra_list)
        eng_raw = str(raw.get("wakeEngine", "whisper") or "whisper").strip().lower()
        wake_engine = "openwakeword" if eng_raw in ("openwakeword", "oww") else "whisper"
        tts_raw = str(raw.get("ttsVoice") or DEFAULT_TTS_VOICE).strip()
        tts_raw = _LEGACY_TTS_VOICE_MAP.get(tts_raw, tts_raw)
        if tts_raw in TTS_VOICES or _ELEVENLABS_VOICE_RE.match(tts_raw):
            tts_voice = tts_raw
        else:
            tts_voice = DEFAULT_TTS_VOICE
        commit_raw = str(raw.get("setCommitMode", "voice")).strip().lower()
        set_commit_mode = "chime" if commit_raw == "chime" else "voice"
        return cls(
            enabled=bool(raw.get("enabled", True)),
            device_match=str(raw.get("deviceMatch", "PowerConf S330") or "").strip(),
            speaker_match=str(raw.get("speakerMatch", "PowerConf S330") or "").strip(),
            listen_mode=listen_mode,
            model_size=model_size,
            beam_size=beam_size,
            wake_word=wake,
            extra_wake_words=extra_wakes,
            wake_engine=wake_engine,
            wake_threshold=_clamp(float(raw.get("wakeThreshold", 0.38) if raw.get("wakeThreshold") is not None else 0.38), 0.15, 0.90),
            rescue_threshold=_clamp(float(raw.get("rescueThreshold", 0.10) if raw.get("rescueThreshold") is not None else 0.10), 0.0, 0.40),
            ref_veto_enabled=bool(raw.get("refVetoEnabled", True)),
            ref_veto_threshold=_clamp(float(raw.get("refVetoThreshold", 0.15) if raw.get("refVetoThreshold") is not None else 0.15), 0.05, 0.90),
            ref_veto_window_ms=max(200, min(2000, int(raw.get("refVetoWindowMs", 700) if raw.get("refVetoWindowMs") is not None else 700))),
            ref_veto_remote_threshold=_clamp(float(raw.get("refVetoRemoteThreshold", 0.45) if raw.get("refVetoRemoteThreshold") is not None else 0.45), 0.15, 0.95),
            ref_song_bank_enabled=bool(raw.get("refSongBankEnabled", True)),
            ref_song_bank_threshold=_clamp(float(raw.get("refSongBankThreshold", 0.93) if raw.get("refSongBankThreshold") is not None else 0.93), 0.80, 0.99),
            preduck_asr_enabled=bool(raw.get("preduckAsrEnabled", True)),
            preduck_asr_ceiling=_clamp(float(raw.get("preduckAsrCeiling", 0.62) if raw.get("preduckAsrCeiling") is not None else 0.62), 0.45, 0.90),
            preduck_asr_min_ref_db=_clamp(float(raw.get("preduckAsrMinRefDb", -55.0) if raw.get("preduckAsrMinRefDb") is not None else -55.0), -65.0, -20.0),
            aec_enabled=bool(raw.get("aecEnabled", True)),
            aec_device_match=str(raw.get("aecDeviceMatch", "Line In") or "").strip(),
            aec_res_over_sub=_clamp(float(raw.get("aecResOverSub", 1.00) if raw.get("aecResOverSub") is not None else 1.00), 0.60, 2.00),
            aec_res_g_min=_clamp(float(raw.get("aecResGMin", 0.20) if raw.get("aecResGMin") is not None else 0.20), 0.04, 0.50),
            aec_vad_threshold=_clamp(float(raw.get("aecVadThreshold", 0.42) if raw.get("aecVadThreshold") is not None else 0.42), 0.20, 0.85),
            speaker_readback=bool(raw.get("speakerReadback", True)),
            room_command_readback=bool(raw.get("roomCommandReadback", True)),
            tts_voice=tts_voice,
            set_commit_mode=set_commit_mode,
            vad_threshold=_clamp(float(raw.get("vadThreshold", 0.48) or 0.48), 0.15, 0.90),
            min_speech_ms=max(160, min(1200, int(raw.get("minSpeechMs", 280) or 280))),
            end_silence_ms=max(250, min(2000, int(raw.get("endSilenceMs", 580) or 580))),
            max_utterance_sec=_clamp(float(raw.get("maxUtteranceSec", 4.8) or 4.8), 2.5, 15.0),
            rms_gate=_clamp(float(raw.get("rmsGate", 0.0025) or 0.0025), 0.0005, 0.05),
        )


_SET_COMMIT_SPEECH_RE = re.compile(r"(?:,\s*(?:check|got it)|^set checked)$")


def is_set_commit_ack(text: str = "", kind: str | None = None, speech: str = "") -> bool:
    """Return True when an ack corresponds to a logged strength set (uses fast studio chime)."""
    clean_text = str(text or "").strip()
    if clean_text.startswith("✓"):
        return True
    clean_kind = str(kind or "").strip().lower()
    clean_speech = str(speech or "").strip().lower()
    return clean_kind == "ok" and bool(_SET_COMMIT_SPEECH_RE.search(clean_speech))


def is_record_arm_ack(text: str = "", speech: str = "") -> bool:
    """Return True when an ack corresponds to arming camera recording (plays subtle ducked chime instead of speech)."""
    for raw in (speech, text):
        clean = re.sub(r"[^a-z0-9\s]", " ", str(raw or "").lower())
        clean = re.sub(r"\s+", " ", clean).strip()
        if not clean:
            continue
        if re.fullmatch(r"(?:guest\s+)?recording(?:\s+(?:rack|smith|fly|fly machine|leg|leg machine))?", clean):
            return True
    return False


def _load_wav_mono_pcm(
    candidates: Sequence[Path],
    *,
    max_dur_sec: float = 0.42,
    fallback_freqs: tuple[float, float] = (880.0, 1318.5),
    target_peak: float = 0.80,
) -> tuple[np.ndarray, int]:
    """Load and normalize the first available studio WAV chime, with clean exponential sine fallback."""
    for wav_p in candidates:
        if not wav_p.is_file():
            continue
        try:
            with wave.open(str(wav_p), "rb") as wf:
                sr = int(wf.getframerate() or 44_100)
                ch = max(1, int(wf.getnchannels() or 1))
                sw = int(wf.getsampwidth() or 2)
                raw = wf.readframes(wf.getnframes())
            if not raw:
                continue
            if sw == 1:
                arr = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
            elif sw == 2:
                arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
            elif sw == 4:
                arr = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
            else:
                continue
            if ch > 1:
                trim_len = (arr.size // ch) * ch
                arr = arr[:trim_len].reshape(-1, ch).mean(axis=1)
            arr = arr.astype(np.float32, copy=False)
            raw_peak = float(np.max(np.abs(arr))) if arr.size else 0.0
            if raw_peak > 1e-4:
                nz_all = np.flatnonzero(np.abs(arr) > max(1e-4, raw_peak * 0.015))
                if nz_all.size:
                    lead_trim = max(0, int(nz_all[0]) - int(round(sr * 0.003)))
                    if lead_trim > 0:
                        arr = arr[lead_trim:].copy()
            max_samples = int(round(sr * max_dur_sec))
            if arr.size > int(round(sr * (max_dur_sec - 0.04))):
                nz = np.flatnonzero(np.abs(arr) > max(1e-4, raw_peak * 0.015))
                tail_end = int(nz[-1]) + int(round(sr * 0.03)) if nz.size else int(round(sr * 0.28))
                keep = min(arr.size, max(min(tail_end, max_samples), int(round(sr * 0.14))))
                if keep < arr.size:
                    arr = arr[:keep].copy()
                    fade_n = min(int(round(sr * 0.010)), arr.size)
                    if fade_n > 1:
                        arr[-fade_n:] *= np.linspace(1.0, 0.0, fade_n, dtype=np.float32)
            cur_peak = float(np.max(np.abs(arr))) if arr.size else 0.0
            if cur_peak > 1e-4 and target_peak > 0:
                arr = (arr * (float(target_peak) / cur_peak)).astype(np.float32, copy=False)
            if arr.size > 0:
                return arr, sr
        except Exception:
            continue

    sr = 48_000
    n = int(round(sr * 0.18))
    t = np.linspace(0.0, 0.18, n, endpoint=False, dtype=np.float32)
    env = np.exp(-16.0 * t).astype(np.float32)
    fade_in = min(int(round(sr * 0.004)), n)
    if fade_in > 1:
        env[:fade_in] *= np.linspace(0.0, 1.0, fade_in, dtype=np.float32)
    tone = (0.65 * np.sin(2.0 * np.pi * fallback_freqs[0] * t) + 0.35 * np.sin(2.0 * np.pi * fallback_freqs[1] * t)) * env
    return tone.astype(np.float32), sr


def _load_commit_chime_pcm(root_dir: Path | None = None) -> tuple[np.ndarray, int]:
    """Load the studio set-commit chime WAV (custom override or Windows 11 studio chime)."""
    candidates: list[Path] = []
    if root_dir is not None:
        candidates.append(Path(root_dir) / "sfx" / "commit_chime.wav")
    candidates.append(Path(r"C:\Windows\Media\Windows Default.wav"))
    return _load_wav_mono_pcm(candidates, max_dur_sec=0.42, fallback_freqs=(880.0, 1318.5))


def _load_record_chime_pcm(root_dir: Path | None = None) -> tuple[np.ndarray, int]:
    """Load a crisp, subtle studio click/boop WAV for camera record arming."""
    candidates: list[Path] = []
    if root_dir is not None:
        candidates.append(Path(root_dir) / "sfx" / "record_chime.wav")
    candidates.extend([
        Path(r"C:\Windows\Media\Windows Hardware Insert.wav"),
        Path(r"C:\Windows\Media\Windows Pop-up Blocked.wav"),
        Path(r"C:\Windows\Media\Windows Default.wav"),
    ])
    return _load_wav_mono_pcm(candidates, max_dur_sec=0.45, fallback_freqs=(1046.5, 1567.98), target_peak=0.80)


def _load_error_chime_pcm(root_dir: Path | None = None) -> tuple[np.ndarray, int]:
    """Load a subtle descending two-note 'bum bum' chime when an app/session isn't active."""
    candidates: list[Path] = []
    if root_dir is not None:
        candidates.append(Path(root_dir) / "sfx" / "error_chime.wav")
    candidates.extend([
        Path(r"C:\Windows\Media\Windows Hardware Remove.wav"),
        Path(r"C:\Windows\Media\Windows Hardware Fail.wav"),
    ])
    return _load_wav_mono_pcm(candidates, max_dur_sec=0.52, fallback_freqs=(392.0, 293.66), target_peak=0.38)


_CUDA_DLL_HANDLES: list[Any] = []
_CUDA_DLL_REGISTERED: set[str] = set()


def _register_cuda_dll_dirs() -> list[str]:
    """Register user/system pip NVIDIA CUDA 12 bin directories for ctranslate2 on Windows."""
    added: list[str] = []
    roots: list[str] = []
    try:
        user_site = site.getusersitepackages()
        if user_site:
            roots.append(str(user_site))
    except Exception:
        pass
    try:
        roots.extend(str(p) for p in site.getsitepackages())
    except Exception:
        pass
    path_parts = os.environ.get("PATH", "").split(os.pathsep) if os.environ.get("PATH") else []
    for root in roots:
        nv = Path(root) / "nvidia"
        if not nv.is_dir():
            continue
        for bin_dir in sorted(nv.glob("*/bin")):
            if not bin_dir.is_dir():
                continue
            s_dir = str(bin_dir)
            if s_dir not in _CUDA_DLL_REGISTERED:
                _CUDA_DLL_REGISTERED.add(s_dir)
                if hasattr(os, "add_dll_directory"):
                    try:
                        _CUDA_DLL_HANDLES.append(os.add_dll_directory(s_dir))
                    except OSError:
                        pass
            if s_dir not in path_parts:
                path_parts.insert(0, s_dir)
            added.append(s_dir)
    if path_parts:
        os.environ["PATH"] = os.pathsep.join(path_parts)
    return added


_WHISPER_GPU_LOCK = threading.RLock()


def _instantiate_whisper_local_first(whisper_cls: Any, model_size: str, **kwargs: Any) -> Any:
    """Load cached faster-whisper weights locally first to avoid HuggingFace WAN boot stalls."""
    try:
        return whisper_cls(model_size, local_files_only=True, **kwargs)
    except Exception as local_exc:
        logging.getLogger("armory-voice").info(
            "Local faster-whisper cache miss for %s (%s), falling back to Hub download: %s",
            model_size,
            kwargs.get("device", ""),
            local_exc,
        )
        return whisper_cls(model_size, **kwargs)


def _load_whisper_model(model_size: str) -> tuple[Any, str]:
    """Load `faster-whisper` on CUDA (verified via warmup) when available, else CPU `int8`."""
    _register_cuda_dll_dirs()
    from faster_whisper import WhisperModel

    has_cuda = False
    try:
        import ctranslate2

        has_cuda = int(ctranslate2.get_cuda_device_count()) > 0
    except Exception:
        has_cuda = False

    if has_cuda:
        warmup_pcm = (1e-4 * np.random.randn(int(1.5 * SAMPLE_RATE_16K))).astype(np.float32)
        wu_prompt, wu_hw = build_whisper_prompt("hey jarvis", workout_active=True)
        for ct in ("int8_float16", "float16"):
            try:
                model = _instantiate_whisper_local_first(WhisperModel, model_size, device="cuda", compute_type=ct)
                with _WHISPER_GPU_LOCK:
                    segs, _ = model.transcribe(
                        warmup_pcm,
                        language="en",
                        beam_size=1,
                        best_of=1,
                        temperature=0.0,
                        condition_on_previous_text=False,
                        vad_filter=False,
                        max_new_tokens=8,
                        initial_prompt=wu_prompt,
                        hotwords=wu_hw,
                    )
                    _ = list(segs)
                return model, f"cuda/{ct}"
            except Exception as exc:
                logging.getLogger("armory-voice").warning(
                    "CUDA faster-whisper %s (%s) unavailable, trying fallback: %s",
                    model_size,
                    ct,
                    exc,
                )

    model = _instantiate_whisper_local_first(WhisperModel, model_size, device="cpu", compute_type="int8", cpu_threads=4)
    return model, "cpu/int8"


_PORTAUDIO_LOCK = threading.RLock()
_AUDIO_DEVICES_CACHE: dict[str, list[dict[str, Any]]] | None = None
_AUDIO_DEVICES_TS: float = 0.0
AUDIO_DEVICES_CACHE_TTL_SEC = 15.0


def list_audio_devices(force_refresh: bool = False) -> dict[str, list[dict[str, Any]]]:
    """Return sanitized audio input and output devices grouped with host API names (cached & locked)."""
    global _AUDIO_DEVICES_CACHE, _AUDIO_DEVICES_TS
    with _PORTAUDIO_LOCK:
        now = time.monotonic()
        if (
            not force_refresh
            and _AUDIO_DEVICES_CACHE is not None
            and (now - _AUDIO_DEVICES_TS) < AUDIO_DEVICES_CACHE_TTL_SEC
        ):
            return {
                "inputs": [dict(d) for d in _AUDIO_DEVICES_CACHE["inputs"]],
                "outputs": [dict(d) for d in _AUDIO_DEVICES_CACHE["outputs"]],
            }
        inputs: list[dict[str, Any]] = []
        outputs: list[dict[str, Any]] = []
        try:
            devs = sd.query_devices()
            host_cache: dict[int, str] = {}
            for idx, d in enumerate(devs):
                ha_idx = int(d.get("hostapi", -1))
                if ha_idx not in host_cache:
                    try:
                        host_cache[ha_idx] = str(sd.query_hostapis(ha_idx).get("name", ""))
                    except Exception:
                        host_cache[ha_idx] = ""
                host_name = host_cache[ha_idx]
                item_base = {
                    "index": idx,
                    "name": str(d.get("name", "")),
                    "hostApi": host_name,
                    "sampleRate": int(round(float(d.get("default_samplerate") or 48000))),
                }
                if int(d.get("max_input_channels") or 0) > 0:
                    inputs.append({**item_base, "channels": int(d["max_input_channels"])})
                if int(d.get("max_output_channels") or 0) > 0:
                    outputs.append({**item_base, "channels": int(d["max_output_channels"])})
        except Exception:
            pass
        _AUDIO_DEVICES_CACHE = {"inputs": inputs, "outputs": outputs}
        _AUDIO_DEVICES_TS = time.monotonic()
        return {
            "inputs": [dict(d) for d in inputs],
            "outputs": [dict(d) for d in outputs],
        }


WAVE_MAPPER_ID = 0xFFFFFFFF
_WHDR_DONE = 0x00000001
_WAVE_FORMAT_PCM = 1
_CALLBACK_NULL = 0x00000000


class _WAVEOUTCAPSW(ctypes.Structure):
    _fields_ = [
        ("wMid", ctypes.c_uint16),
        ("wPid", ctypes.c_uint16),
        ("vDriverVersion", ctypes.c_uint32),
        ("szPname", ctypes.c_wchar * 32),
        ("dwFormats", ctypes.c_uint32),
        ("wChannels", ctypes.c_uint16),
        ("wReserved1", ctypes.c_uint16),
        ("dwSupport", ctypes.c_uint32),
    ]


class _WAVEFORMATEX(ctypes.Structure):
    _fields_ = [
        ("wFormatTag", ctypes.c_uint16),
        ("nChannels", ctypes.c_uint16),
        ("nSamplesPerSec", ctypes.c_uint32),
        ("nAvgBytesPerSec", ctypes.c_uint32),
        ("nBlockAlign", ctypes.c_uint16),
        ("wBitsPerSample", ctypes.c_uint16),
        ("cbSize", ctypes.c_uint16),
    ]


class _WAVEHDR(ctypes.Structure):
    _fields_ = [
        ("lpData", ctypes.c_void_p),
        ("dwBufferLength", ctypes.c_uint32),
        ("dwBytesRecorded", ctypes.c_uint32),
        ("dwUser", ctypes.c_size_t),
        ("dwFlags", ctypes.c_uint32),
        ("dwLoops", ctypes.c_uint32),
        ("lpNext", ctypes.c_void_p),
        ("reserved", ctypes.c_size_t),
    ]


def _enum_winmm_output_devices() -> list[tuple[int, str]]:
    if sys.platform != "win32":
        return []
    try:
        winmm = ctypes.WinDLL("winmm")
        winmm.waveOutGetNumDevs.restype = ctypes.c_uint
        winmm.waveOutGetDevCapsW.argtypes = [ctypes.c_size_t, ctypes.c_void_p, ctypes.c_uint]
        winmm.waveOutGetDevCapsW.restype = ctypes.c_uint
        count = int(winmm.waveOutGetNumDevs())
        out: list[tuple[int, str]] = []
        for idx in range(count):
            caps = _WAVEOUTCAPSW()
            if winmm.waveOutGetDevCapsW(idx, ctypes.byref(caps), ctypes.sizeof(caps)) == 0:
                out.append((idx, str(caps.szPname or "")))
        return out
    except Exception:
        return []


def _find_winmm_device_id(
    match_substr: str,
    wave_devices: Sequence[tuple[int, str]] | None = None,
) -> int | None:
    """Resolve Windows waveOut device ID safely handling 31-character szPname truncation."""
    devs = list(wave_devices) if wave_devices is not None else _enum_winmm_output_devices()
    q = re.sub(r"\s+", " ", (match_substr or "").strip().lower())
    if not q:
        return WAVE_MAPPER_ID if devs else None

    for dev_id, name in devs:
        if q in name.lower():
            return dev_id

    # Handle 31-char WAVEOUTCAPSW truncation (e.g. 'Speakers (2- Anker PowerConf S3')
    tokens = [t for t in re.split(r"[\s\-_]+", q) if t]
    for dev_id, name in devs:
        n_low = name.lower()
        truncated = len(name) >= 30
        if truncated and tokens:
            tail_words = [w for w in re.split(r"[\s\-_]+", n_low) if w]
            last_w = tail_words[-1] if tail_words else ""
            if all(
                (tok in n_low) or (len(last_w) >= 2 and tok.startswith(last_w))
                for tok in tokens
            ):
                return dev_id

    for kw in ("powerconf", "anker"):
        if kw in q or "s330" in q:
            for dev_id, name in devs:
                if kw in name.lower():
                    return dev_id
    return None


class _WinMmSpeakerPlayer:
    """Lock-free-of-PortAudio Windows `winmm.dll` waveOut speaker player with instant cancel."""

    def __init__(self) -> None:
        self._play_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._cancel_ev = threading.Event()
        self._active_handle: ctypes.c_void_p | None = None
        self._winmm: Any = None

    def _get_winmm(self) -> Any:
        if self._winmm is not None:
            return self._winmm
        if sys.platform != "win32":
            return None
        w = ctypes.WinDLL("winmm")
        w.waveOutOpen.argtypes = [
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.c_uint,
            ctypes.c_void_p,
            ctypes.c_size_t,
            ctypes.c_size_t,
            ctypes.c_uint32,
        ]
        w.waveOutOpen.restype = ctypes.c_uint
        w.waveOutPrepareHeader.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint]
        w.waveOutPrepareHeader.restype = ctypes.c_uint
        w.waveOutWrite.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint]
        w.waveOutWrite.restype = ctypes.c_uint
        w.waveOutReset.argtypes = [ctypes.c_void_p]
        w.waveOutReset.restype = ctypes.c_uint
        w.waveOutUnprepareHeader.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint]
        w.waveOutUnprepareHeader.restype = ctypes.c_uint
        w.waveOutClose.argtypes = [ctypes.c_void_p]
        w.waveOutClose.restype = ctypes.c_uint
        self._winmm = w
        return w

    def stop(self) -> None:
        self._cancel_ev.set()
        with self._state_lock:
            h = self._active_handle
        if h is not None and self._winmm is not None:
            try:
                self._winmm.waveOutReset(h)
            except Exception:
                pass

    def play(
        self,
        pcm_f32: np.ndarray,
        sample_rate: int,
        channels: int,
        match_substr: str,
    ) -> bool:
        winmm = self._get_winmm()
        if winmm is None:
            return False
        dev_id = _find_winmm_device_id(match_substr)
        if dev_id is None:
            return False

        arr = np.ascontiguousarray(pcm_f32, dtype=np.float32)
        if arr.size == 0:
            return False
        if arr.ndim == 1 and channels > 1:
            arr = np.repeat(arr[:, None], channels, axis=1)
        elif arr.ndim == 2 and arr.shape[1] != channels:
            mono = arr.mean(axis=1)
            arr = np.repeat(mono[:, None], channels, axis=1) if channels > 1 else mono
        pcm16 = np.clip(np.round(arr * 32767.0), -32768, 32767).astype("<i2")
        raw_bytes = pcm16.tobytes()
        n_frames = arr.shape[0]
        dur_sec = float(n_frames) / float(max(1, sample_rate))

        # Cancel any prior playback cleanly before taking the serialized playback lock
        self.stop()
        with self._play_lock:
            self._cancel_ev.clear()
            wfx = _WAVEFORMATEX(
                wFormatTag=_WAVE_FORMAT_PCM,
                nChannels=max(1, int(channels)),
                nSamplesPerSec=max(8000, int(sample_rate)),
                nAvgBytesPerSec=max(8000, int(sample_rate)) * max(1, int(channels)) * 2,
                nBlockAlign=max(1, int(channels)) * 2,
                wBitsPerSample=16,
                cbSize=0,
            )
            h_wave = ctypes.c_void_p()
            rc_open = winmm.waveOutOpen(
                ctypes.byref(h_wave),
                ctypes.c_uint(int(dev_id)),
                ctypes.byref(wfx),
                0,
                0,
                _CALLBACK_NULL,
            )
            if rc_open != 0 or not h_wave.value:
                return False

            buf = ctypes.create_string_buffer(raw_bytes, len(raw_bytes))
            hdr = _WAVEHDR(
                lpData=ctypes.addressof(buf),
                dwBufferLength=len(raw_bytes),
                dwBytesRecorded=0,
                dwUser=0,
                dwFlags=0,
                dwLoops=0,
                lpNext=None,
                reserved=0,
            )
            prepared = False
            try:
                if winmm.waveOutPrepareHeader(h_wave, ctypes.byref(hdr), ctypes.sizeof(hdr)) != 0:
                    return False
                prepared = True
                with self._state_lock:
                    self._active_handle = h_wave
                if winmm.waveOutWrite(h_wave, ctypes.byref(hdr), ctypes.sizeof(hdr)) != 0:
                    return False
                deadline = time.monotonic() + dur_sec + 1.5
                while not (hdr.dwFlags & _WHDR_DONE):
                    if self._cancel_ev.is_set() or time.monotonic() >= deadline:
                        break
                    self._cancel_ev.wait(0.015)
                if not (hdr.dwFlags & _WHDR_DONE):
                    winmm.waveOutReset(h_wave)
                return True
            finally:
                with self._state_lock:
                    if self._active_handle == h_wave:
                        self._active_handle = None
                if prepared:
                    try:
                        winmm.waveOutUnprepareHeader(h_wave, ctypes.byref(hdr), ctypes.sizeof(hdr))
                    except Exception:
                        pass
                try:
                    winmm.waveOutClose(h_wave)
                except Exception:
                    pass


def resolve_audio_device(
    kind: str,
    match_substr: str,
    devices_snapshot: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any] | None:
    """Pick the best matching audio endpoint following `HOST_API_PREFERENCE`."""
    snap = devices_snapshot if devices_snapshot is not None else list_audio_devices()
    pool = snap["inputs"] if kind == "in" else snap["outputs"]
    if not pool:
        return None

    def _pick_for_query(needle: str) -> dict[str, Any] | None:
        q = needle.strip().lower()
        matches = [d for d in pool if q in d["name"].lower()] if q else list(pool)
        if not matches:
            return None
        for host in HOST_API_PREFERENCE:
            for d in matches:
                if d["hostApi"] == host:
                    return d
        return matches[0]

    raw_q = (match_substr or "").strip()
    if raw_q:
        hit = _pick_for_query(raw_q)
        if hit:
            return hit
        for fallback_q in ("powerconf", "anker"):
            if fallback_q not in raw_q.lower():
                hit = _pick_for_query(fallback_q)
                if hit:
                    return hit
        return None

    # Empty match_substr -> use default device if available, else preferred PowerConf/first
    try:
        def_pair = sd.default.device
        def_idx = int(def_pair[0] if kind == "in" else def_pair[1])
        for d in pool:
            if d["index"] == def_idx:
                return d
    except Exception:
        pass
    return _pick_for_query("powerconf") or _pick_for_query("")


def _kaiser_lowpass_fir(cutoff_norm: float, num_taps: int = 31, beta: float = 5.0) -> np.ndarray:
    """Build a pure-NumPy normalized Kaiser-windowed sinc lowpass FIR (zero SciPy / torch import risk)."""
    n = np.arange(num_taps, dtype=np.float64) - (num_taps - 1) / 2.0
    h = np.sinc(float(cutoff_norm) * n) * np.kaiser(num_taps, beta)
    s = float(h.sum())
    if s != 0.0:
        h /= s
    return h.astype(np.float32)


_FIR_DECIM_CACHE: dict[tuple[float, int], np.ndarray] = {}
_FIR_DECIM_3 = _kaiser_lowpass_fir(0.30, num_taps=31, beta=5.0)


def resample_to_mono_16k(pcm: np.ndarray, src_sr: int) -> np.ndarray:
    """Downmix multichannel float32 audio and resample cleanly to 16 kHz mono (pure NumPy, CFFI-safe)."""
    arr = np.asarray(pcm, dtype=np.float32)
    if arr.ndim > 1:
        arr = arr.mean(axis=1)
    arr = np.ascontiguousarray(arr, dtype=np.float32)
    sr_i = int(src_sr)
    if arr.size == 0 or sr_i <= 0 or sr_i == SAMPLE_RATE_16K:
        return arr
    if sr_i == 48_000:
        return np.convolve(arr, _FIR_DECIM_3, mode="same")[::3].astype(np.float32, copy=False)
    if sr_i > SAMPLE_RATE_16K and sr_i % SAMPLE_RATE_16K == 0:
        factor = sr_i // SAMPLE_RATE_16K
        taps = max(31, factor * 10 + 1)
        cutoff = min(0.45, 0.90 / float(factor))
        ker = _FIR_DECIM_CACHE.get((cutoff, taps))
        if ker is None:
            ker = _kaiser_lowpass_fir(cutoff, num_taps=taps, beta=5.0)
            _FIR_DECIM_CACHE[(cutoff, taps)] = ker
        return np.convolve(arr, ker, mode="same")[::factor].astype(np.float32, copy=False)
    if sr_i > SAMPLE_RATE_16K:
        cutoff = min(0.45, 14_400.0 / float(sr_i))
        ker = _FIR_DECIM_CACHE.get((cutoff, 31))
        if ker is None:
            ker = _kaiser_lowpass_fir(cutoff, num_taps=31, beta=5.0)
            _FIR_DECIM_CACHE[(cutoff, 31)] = ker
        filt = np.convolve(arr, ker, mode="same")
    else:
        filt = arr
    n_out = max(1, int(round(arr.size * float(SAMPLE_RATE_16K) / float(sr_i))))
    xp = np.arange(arr.size, dtype=np.float64)
    x = np.arange(n_out, dtype=np.float64) * (float(sr_i) / float(SAMPLE_RATE_16K))
    return np.interp(x, xp, filt.astype(np.float64, copy=False)).astype(np.float32)


class StreamingMono16kResampler:
    """Phase-continuous, pure-NumPy, CFFI-safe streaming resampler to 16 kHz mono.

    Maintains overlap-save FIR history and a double-precision fractional phase
    accumulator across audio callbacks, eliminating both 32 ms block-boundary
    transients and the +141.7 ppm systematic rate error of per-block 44.1 kHz
    rounding under Windows WDM-KS fallback.
    """

    def __init__(self, src_sr: int) -> None:
        self.src_sr = max(1, int(src_sr))
        self._step = float(self.src_sr) / float(SAMPLE_RATE_16K)
        self._is_passthrough = self.src_sr == SAMPLE_RATE_16K
        self._int_factor = (
            self.src_sr // SAMPLE_RATE_16K
            if (self.src_sr > SAMPLE_RATE_16K and self.src_sr % SAMPLE_RATE_16K == 0)
            else 0
        )
        if self._is_passthrough:
            self._ker: np.ndarray | None = None
        elif self.src_sr == 48_000:
            self._ker = _FIR_DECIM_3
        elif self._int_factor > 1:
            taps = max(31, self._int_factor * 10 + 1)
            cutoff = min(0.45, 0.90 / float(self._int_factor))
            ker = _FIR_DECIM_CACHE.get((cutoff, taps))
            if ker is None:
                ker = _kaiser_lowpass_fir(cutoff, num_taps=taps, beta=5.0)
                _FIR_DECIM_CACHE[(cutoff, taps)] = ker
            self._ker = ker
        elif self.src_sr > SAMPLE_RATE_16K:
            cutoff = min(0.45, 14_400.0 / float(self.src_sr))
            ker = _FIR_DECIM_CACHE.get((cutoff, 31))
            if ker is None:
                ker = _kaiser_lowpass_fir(cutoff, num_taps=31, beta=5.0)
                _FIR_DECIM_CACHE[(cutoff, 31)] = ker
            self._ker = ker
        else:
            self._ker = None
        self.reset()

    def reset(self) -> None:
        if self._ker is not None:
            self._fir_tail = np.zeros(int(self._ker.size) - 1, dtype=np.float32)
        else:
            self._fir_tail = np.zeros(0, dtype=np.float32)
        # 3-sample carry tail supports 4-point Catmull-Rom cubic interpolation across block edges:
        # y = [tail[-3], tail[-2], tail[-1], filt[0], ..., filt[N-1]]
        # Valid cubic index range is pos in [1.0, N + 1.0) so i0-1 >= 0 and i0+2 <= N + 2.
        self._interp_tail = np.zeros(3, dtype=np.float32)
        self._pos: float = 3.0 if self._int_factor == 0 else 0.0
        self._primed: bool = False

    def process(self, pcm: np.ndarray) -> np.ndarray:
        arr = np.asarray(pcm, dtype=np.float32)
        if arr.ndim > 1:
            arr = arr.mean(axis=1)
        arr = np.ascontiguousarray(arr, dtype=np.float32)
        n = int(arr.size)
        if n == 0 or self._is_passthrough:
            return arr

        if self._ker is not None:
            buf = np.concatenate([self._fir_tail, arr])
            filt = np.convolve(buf, self._ker, mode="valid").astype(np.float32, copy=False)
            self._fir_tail = buf[-(int(self._ker.size) - 1) :].copy()
        else:
            filt = arr

        if self._int_factor > 1:
            start = int(round(self._pos))
            if start >= n:
                self._pos = float(start - n)
                return np.zeros(0, dtype=np.float32)
            out = filt[start :: self._int_factor].astype(np.float32, copy=True)
            next_idx = start + int(out.size) * self._int_factor
            self._pos = float(next_idx - n)
            return out

        if not self._primed:
            self._interp_tail[:] = filt[0]
            self._primed = True
            self._pos = 1.0

        y = np.concatenate([self._interp_tail, filt])
        limit = float(n + 1)
        if self._pos < limit:
            n_out = max(0, int(math.ceil((limit - self._pos) / self._step)))
            while n_out > 0 and (self._pos + (n_out - 1) * self._step) >= limit:
                n_out -= 1
            while (self._pos + n_out * self._step) < limit:
                n_out += 1
        else:
            n_out = 0

        if n_out > 0:
            positions = self._pos + np.arange(n_out, dtype=np.float64) * self._step
            i0 = positions.astype(np.int64)
            t = (positions - i0).astype(np.float32)
            t2 = t * t
            t3 = t2 * t
            p0 = y[i0 - 1]
            p1 = y[i0]
            p2 = y[i0 + 1]
            p3 = y[i0 + 2]
            out = (
                0.5
                * (
                    (2.0 * p1)
                    + (-p0 + p2) * t
                    + (2.0 * p0 - 5.0 * p1 + 4.0 * p2 - p3) * t2
                    + (-p0 + 3.0 * p1 - 3.0 * p2 + p3) * t3
                )
            ).astype(np.float32)
            self._pos = float(self._pos + n_out * self._step - float(n))
        else:
            out = np.zeros(0, dtype=np.float32)
            self._pos = float(self._pos - float(n))

        self._interp_tail = y[-3:].copy()
        return out


def resample_from_to(pcm: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    """Resample 1D float32 audio between arbitrary rates."""
    arr = np.asarray(pcm, dtype=np.float32).reshape(-1)
    if arr.size == 0 or src_sr == dst_sr:
        return arr
    g = math.gcd(int(dst_sr), int(src_sr))
    return resample_poly(arr, int(dst_sr) // g, int(src_sr) // g).astype(np.float32)


def prepare_asr_audio(audio16: np.ndarray) -> np.ndarray:
    """Zero-phase 130 Hz 4th-order HPF + quiet far-field peak leveling for PowerConf S330."""
    arr = np.asarray(audio16, dtype=np.float32).reshape(-1)
    if arr.size == 0:
        return arr
    if arr.size >= 32:
        hp = sosfiltfilt(_REMOTE_HPF130_SOS, arr).astype(np.float32)
    else:
        hp = sosfilt(_REMOTE_HPF130_SOS, arr).astype(np.float32)
    peak = float(np.max(np.abs(hp)))
    if peak >= 0.008:
        gain = min(10.0, 0.75 / peak)
        hp = np.clip(hp * gain, -0.98, 0.98).astype(np.float32)
    return np.ascontiguousarray(hp, dtype=np.float32)


_REMOTE_HPF130_SOS = butter(4, 130.0, btype="highpass", fs=SAMPLE_RATE_16K, output="sos")


def prepare_remote_mic_audio(audio16: np.ndarray) -> np.ndarray:
    """Zero-phase 130 Hz 4th-order HPF + P85 active-RMS leveling + soft tanh ceiling for chest-strap mic."""
    arr = np.asarray(audio16, dtype=np.float32).reshape(-1)
    if arr.size == 0:
        return arr
    if arr.size >= 32:
        hp = sosfiltfilt(_REMOTE_HPF130_SOS, arr).astype(np.float32)
    else:
        hp = sosfilt(_REMOTE_HPF130_SOS, arr).astype(np.float32)

    win = int(0.16 * SAMPLE_RATE_16K)
    if hp.size >= win:
        frames = [
            float(np.sqrt(np.mean(hp[i : i + win] ** 2) + 1e-12))
            for i in range(0, hp.size - win + 1, max(1, win // 2))
        ]
        act_rms = float(np.percentile(frames, 85))
    else:
        act_rms = float(np.sqrt(np.mean(hp * hp) + 1e-12))
    if act_rms < 0.002:
        return np.ascontiguousarray(hp, dtype=np.float32)
    gain = min(12.0, 0.14 / max(act_rms, 1e-4))
    leveled = np.tanh(hp * gain * 1.15) * 0.90
    return np.ascontiguousarray(leveled.astype(np.float32), dtype=np.float32)


class SileroStreamingVad:
    """Stateful streaming wrapper over `faster-whisper`'s bundled `silero_vad_v6.onnx`."""

    def __init__(self, session: Any | None = None) -> None:
        self._session = session
        self._load_attempted = session is not None
        self._h = np.zeros((1, 1, 128), dtype=np.float32)
        self._c = np.zeros((1, 1, 128), dtype=np.float32)
        self._ctx = np.zeros(VAD_CONTEXT_SAMPLES, dtype=np.float32)

    def _ensure_session(self) -> Any | None:
        if self._session is not None or self._load_attempted:
            return self._session
        self._load_attempted = True
        try:
            from faster_whisper import vad
            self._session = vad.get_vad_model().session
        except Exception:
            self._session = None
        return self._session

    def reset(self) -> None:
        self._h.fill(0.0)
        self._c.fill(0.0)
        self._ctx.fill(0.0)

    def score_frame(self, frame_512: np.ndarray, rms_gate: float = 0.004) -> float:
        """Score a 512-sample 16 kHz mono frame, returning speech probability in [0, 1]."""
        sess = self._ensure_session()
        if sess is None:
            rms = float(np.sqrt(np.mean(frame_512 * frame_512))) if frame_512.size else 0.0
            return 0.9 if rms >= max(rms_gate * 1.6, 0.01) else 0.0
        inp = np.concatenate([self._ctx, frame_512])[None, :].astype(np.float32)
        out, h_next, c_next = sess.run(None, {"input": inp, "h": self._h, "c": self._c})
        self._h = h_next
        self._c = c_next
        self._ctx = frame_512[-VAD_CONTEXT_SAMPLES:].copy()
        return float(np.asarray(out).reshape(-1)[0])


class UtteranceDetector:
    """Chunks 16 kHz mono audio into bounded utterances using pre-roll + VAD + silence hang."""

    def __init__(
        self,
        vad: SileroStreamingVad | None = None,
        vad_threshold: float = 0.48,
        min_speech_ms: int = 280,
        end_silence_ms: int = 580,
        max_utterance_sec: float = 4.8,
        rms_gate: float = 0.0025,
        idle_reset_frames: int = VAD_IDLE_RESET_FRAMES,
    ) -> None:
        self.vad = vad or SileroStreamingVad()
        self.vad_threshold = vad_threshold
        self.min_speech_frames = max(2, int(round(min_speech_ms / 32.0)))
        self.end_silence_frames = max(3, int(round(end_silence_ms / 32.0)))
        self.max_frames = max(20, int(round((max_utterance_sec * 1000.0) / 32.0)))
        self.rms_gate = rms_gate
        self.idle_reset_frames = max(0, int(idle_reset_frames))

        self._buf16 = np.zeros(0, dtype=np.float32)
        self._vad_buf16 = np.zeros(0, dtype=np.float32)
        self._pre_roll: deque[np.ndarray] = deque(maxlen=PRE_ROLL_FRAMES)
        self._in_speech = False
        self._onset_streak = 0
        self._silence_streak = 0
        self._speech_frames = 0
        self._idle_frames = 0
        self._active_max_frames = 0
        self._active_end_silence_frames = 0
        self._active_initial_silence_frames = 0
        self._next_max_frames = 0
        self._next_end_silence_frames = 0
        self._armed_wait_speech = False
        self._armed_post_speech_frames = 0
        self._armed_saw_gap = False
        self._armed_post_speech_after_gap = 0
        self._collected: list[np.ndarray] = []
        self.latest_rms = 0.0
        self.latest_vad = 0.0

    def is_user_speaking(self) -> bool:
        """Return True if speech onset or an active utterance is currently in progress."""
        return bool(self._in_speech or self._onset_streak > 0)

    def configure(self, cfg: RoomVoiceConfig) -> None:
        self.vad_threshold = cfg.vad_threshold
        self.min_speech_frames = max(2, int(round(cfg.min_speech_ms / 32.0)))
        self.end_silence_frames = max(3, int(round(cfg.end_silence_ms / 32.0)))
        self.max_frames = max(20, int(round((cfg.max_utterance_sec * 1000.0) / 32.0)))
        self.rms_gate = cfg.rms_gate

    def reset(self) -> None:
        self._buf16 = np.zeros(0, dtype=np.float32)
        self._vad_buf16 = np.zeros(0, dtype=np.float32)
        self._pre_roll.clear()
        self._in_speech = False
        self._onset_streak = 0
        self._silence_streak = 0
        self._speech_frames = 0
        self._idle_frames = 0
        self._active_max_frames = 0
        self._active_end_silence_frames = 0
        self._active_initial_silence_frames = 0
        self._armed_wait_speech = False
        self._armed_post_speech_frames = 0
        self._armed_saw_gap = False
        self._armed_post_speech_after_gap = 0
        self._collected.clear()
        self.vad.reset()

    def configure_next_window(self, *, max_sec: float = 0.0, end_silence_ms: int = 0) -> None:
        """Override max duration / end-silence for the very next utterance (e.g., long lookup follow-up)."""
        self._next_max_frames = (
            max(25, int(round((float(max_sec) * 1000.0) / 32.0))) if float(max_sec) > 0.0 else 0
        )
        self._next_end_silence_frames = (
            max(4, int(round(float(end_silence_ms) / 32.0))) if int(end_silence_ms) > 0 else 0
        )

    def clear_next_window(self) -> None:
        self._next_max_frames = 0
        self._next_end_silence_frames = 0

    def begin_armed_utterance(
        self,
        preroll_16k: np.ndarray,
        *,
        preroll_sec: float = 1.2,
        max_post_sec: float = 2.6,
        end_silence_ms: int = 390,
        initial_silence_ms: int = 1350,
    ) -> None:
        """Start an active utterance seeded with unbroken pre-wake audio so short 1-word commands never clip."""
        self.clear_next_window()
        self.reset()
        arr = np.asarray(preroll_16k, dtype=np.float32).reshape(-1)
        max_pre_samples = int(round(max(0.2, float(preroll_sec)) * SAMPLE_RATE_16K))
        if arr.size > max_pre_samples:
            arr = arr[-max_pre_samples:]
        n_frames = arr.size // VAD_FRAME_SAMPLES
        for i in range(n_frames):
            f512 = arr[i * VAD_FRAME_SAMPLES : (i + 1) * VAD_FRAME_SAMPLES]
            self._collected.append(f512.copy())
        self._in_speech = True
        self._speech_frames = max(self.min_speech_frames, 8)
        self._silence_streak = 0
        self._onset_streak = 0
        self._idle_frames = 0
        post_frames = max(25, int(round((float(max_post_sec) * 1000.0) / 32.0)))
        self._active_max_frames = len(self._collected) + post_frames
        self._active_end_silence_frames = min(self.end_silence_frames, max(4, int(round(float(end_silence_ms) / 32.0))))
        self._active_initial_silence_frames = max(
            self._active_end_silence_frames,
            int(round(float(initial_silence_ms) / 32.0)),
        )
        self._armed_wait_speech = True
        self._armed_post_speech_frames = 0
        self._armed_saw_gap = False
        self._armed_post_speech_after_gap = 0

    def push_samples(
        self,
        samples_16k: np.ndarray,
        muted: bool = False,
        vad_samples_16k: np.ndarray | None = None,
    ) -> list[np.ndarray]:
        """Ingest 16 kHz mono float32 samples; returns zero or more completed utterance arrays.

        When ``vad_samples_16k`` is supplied (e.g. RES-suppressed audio during loud gym music),
        Silero VAD gates speech onset/offset on ``vad_samples_16k`` while the returned utterance
        preserves the un-warbled ``samples_16k`` (Stage-1 linear PBFDAF) for Whisper ASR.
        """
        if muted:
            self.reset()
            self.latest_rms = 0.0
            self.latest_vad = 0.0
            return []

        if samples_16k.size == 0:
            return []
        raw_arr = samples_16k.astype(np.float32, copy=False)
        self._buf16 = np.concatenate([self._buf16, raw_arr])
        if vad_samples_16k is not None and vad_samples_16k.size == raw_arr.size:
            self._vad_buf16 = np.concatenate([self._vad_buf16, vad_samples_16k.astype(np.float32, copy=False)])
        else:
            self._vad_buf16 = np.concatenate([self._vad_buf16, raw_arr])
        if self._vad_buf16.size != self._buf16.size:
            self._vad_buf16 = self._buf16.copy()
        completed: list[np.ndarray] = []

        while self._buf16.size >= VAD_FRAME_SAMPLES:
            frame = self._buf16[:VAD_FRAME_SAMPLES]
            self._buf16 = self._buf16[VAD_FRAME_SAMPLES:]
            vad_frame = self._vad_buf16[:VAD_FRAME_SAMPLES]
            self._vad_buf16 = self._vad_buf16[VAD_FRAME_SAMPLES:]

            rms = float(np.sqrt(np.mean(vad_frame * vad_frame)))
            self.latest_rms = float(np.sqrt(np.mean(frame * frame)))
            if rms < self.rms_gate * 0.25 and not self._in_speech:
                prob = 0.0
            else:
                prob = self.vad.score_frame(vad_frame, rms_gate=self.rms_gate)
            self.latest_vad = prob

            is_speech = (prob >= self.vad_threshold) and (rms >= self.rms_gate * 0.5)

            if not self._in_speech:
                self._pre_roll.append(frame.copy())
                if is_speech:
                    self._idle_frames = 0
                    self._onset_streak += 1
                    if self._onset_streak >= 2:
                        self._in_speech = True
                        self._collected = list(self._pre_roll)
                        self._speech_frames = self._onset_streak
                        self._silence_streak = 0
                        self._onset_streak = 0
                        if self._next_max_frames > 0:
                            self._active_max_frames = self._next_max_frames
                        if self._next_end_silence_frames > 0:
                            self._active_end_silence_frames = self._next_end_silence_frames
                else:
                    self._onset_streak = 0
                    if self.idle_reset_frames > 0:
                        self._idle_frames += 1
                        if self._idle_frames >= self.idle_reset_frames:
                            # Periodically reset Silero LSTM hidden state while idle so continuous
                            # background gym music cannot drift/saturate speech probability downward.
                            self.vad.reset()
                            self._idle_frames = 0
            else:
                self._idle_frames = 0
                self._collected.append(frame.copy())
                if is_speech:
                    self._speech_frames += 1
                    self._silence_streak = 0
                    if self._armed_wait_speech:
                        self._armed_post_speech_frames += 1
                        if self._armed_saw_gap:
                            self._armed_post_speech_after_gap += 1
                        if self._armed_post_speech_frames >= 4 or (
                            self._armed_saw_gap and self._armed_post_speech_after_gap >= 3
                        ):
                            self._armed_wait_speech = False
                else:
                    self._silence_streak += 1
                    if self._armed_wait_speech and self._silence_streak >= 3:
                        self._armed_saw_gap = True

                eff_max_frames = self._active_max_frames if self._active_max_frames > 0 else self.max_frames
                if self._armed_wait_speech and self._active_initial_silence_frames > 0:
                    eff_end_sil = self._active_initial_silence_frames
                else:
                    eff_end_sil = (
                        self._active_end_silence_frames
                        if self._active_end_silence_frames > 0
                        else self.end_silence_frames
                    )
                if self._silence_streak >= eff_end_sil or len(self._collected) >= eff_max_frames:
                    clean_silence_end = self._silence_streak >= eff_end_sil
                    if self._speech_frames >= self.min_speech_frames:
                        completed.append(np.concatenate(self._collected).astype(np.float32))
                    if clean_silence_end:
                        self._collected.clear()
                        self._pre_roll.clear()
                        self.vad.reset()
                    else:
                        tail = self._collected[-PRE_ROLL_FRAMES:]
                        self._collected.clear()
                        self._pre_roll.clear()
                        for f in tail:
                            self._pre_roll.append(f)
                    self._in_speech = False
                    self._onset_streak = 0
                    self._silence_streak = 0
                    self._speech_frames = 0
                    self._idle_frames = 0
                    self._active_max_frames = 0
                    self._active_end_silence_frames = 0
                    self._active_initial_silence_frames = 0
                    self._next_max_frames = 0
                    self._next_end_silence_frames = 0
                    self._armed_wait_speech = False
                    self._armed_post_speech_frames = 0
                    self._armed_saw_gap = False
                    self._armed_post_speech_after_gap = 0

        return completed


def prepare_speaker_pcm(
    mono_pcm: np.ndarray,
    src_sr: int,
    dst_sr: int,
    dst_ch: int,
    lead_ms: int = 420,
    tail_ms: int = 300,
    target_peak: float = 0.84,
) -> np.ndarray:
    """Resample, normalize, edge-fade, and pad audio with USB-amp wakeup lead-in + trailing tail."""
    arr = resample_from_to(mono_pcm, src_sr, dst_sr).astype(np.float32)
    if arr.size == 0:
        return np.zeros((0, max(1, dst_ch)), dtype=np.float32) if dst_ch > 1 else np.zeros(0, dtype=np.float32)

    peak = float(np.max(np.abs(arr)))
    if peak > 0.05 and target_peak > 0.0:
        gain = min(4.0, float(target_peak) / peak)
        arr = arr * gain

    fade_n = min(arr.size // 4, max(0, int(round(dst_sr * 0.008))))
    if fade_n > 1:
        arr = arr.copy()
        ramp = np.linspace(0.0, 1.0, fade_n, dtype=np.float32)
        arr[:fade_n] *= ramp
        arr[-fade_n:] *= ramp[::-1]

    arr = np.clip(arr, -0.95, 0.95).astype(np.float32)
    lead_n = max(0, int(round(dst_sr * (lead_ms / 1000.0))))
    tail_n = max(0, int(round(dst_sr * (tail_ms / 1000.0))))
    parts: list[np.ndarray] = []
    if lead_n > 0:
        rng = np.random.default_rng(0)
        parts.append((rng.standard_normal(lead_n) * 1.2e-4).astype(np.float32))
    parts.append(arr)
    if tail_n > 0:
        parts.append(np.zeros(tail_n, dtype=np.float32))
    padded = np.concatenate(parts).astype(np.float32)
    if dst_ch > 1:
        return np.repeat(padded[:, None], dst_ch, axis=1)
    return padded


_SHARED_KOKORO_LOCK = threading.Lock()
_SHARED_KOKORO_CACHE: dict[str, tuple[Any, str]] = {}
_SHARED_KOKORO_FAIL_UNTIL: dict[str, tuple[float, str]] = {}
_EDGE_FALLBACK_VOICE = "en-US-AndrewMultilingualNeural"


def get_shared_kokoro(models_dir: Path | None) -> tuple[Any, str]:
    """Load or return the process-wide shared Kokoro ONNX session (GPU/CPU) with 60s negative cache."""
    if models_dir is None:
        raise FileNotFoundError("Kokoro models_dir not configured")
    kokoro_dir = (Path(models_dir) / "kokoro") if (Path(models_dir) / "kokoro").is_dir() else Path(models_dir)
    model_p = (kokoro_dir / "kokoro-v1.0.onnx").resolve()
    voices_p = (kokoro_dir / "voices-v1.0.bin").resolve()
    cache_key = f"{model_p}|{voices_p}"
    now = time.monotonic()
    with _SHARED_KOKORO_LOCK:
        cached = _SHARED_KOKORO_CACHE.get(cache_key)
        if cached is not None:
            return cached
        fail_entry = _SHARED_KOKORO_FAIL_UNTIL.get(cache_key)
        if fail_entry is not None and now < fail_entry[0]:
            raise RuntimeError(f"Kokoro temporarily disabled after failure: {fail_entry[1]}")
        try:
            if not model_p.is_file() or not voices_p.is_file():
                raise FileNotFoundError(f"Kokoro model files not found under {kokoro_dir}")
            _register_cuda_dll_dirs()
            import onnxruntime as ort
            from kokoro_onnx import Kokoro

            so = ort.SessionOptions()
            so.log_severity_level = 3
            sess = ort.InferenceSession(
                str(model_p),
                sess_options=so,
                providers=[
                    (
                        "CUDAExecutionProvider",
                        {
                            "cudnn_conv_algo_search": "HEURISTIC",
                            "arena_extend_strategy": "kSameAsRequested",
                            "gpu_mem_limit": 1024 * 1024 * 1024,
                        },
                    ),
                    "CPUExecutionProvider",
                ],
            )
            active = list(sess.get_providers())
            dev = "cuda" if "CUDAExecutionProvider" in active else "cpu"
            kokoro = Kokoro.from_session(sess, str(voices_p))
            kokoro.create("50 for 10, check", voice="am_michael", speed=1.10, lang="en-us")
            _SHARED_KOKORO_CACHE[cache_key] = (kokoro, dev)
            _SHARED_KOKORO_FAIL_UNTIL.pop(cache_key, None)
            return kokoro, dev
        except Exception as exc:
            _SHARED_KOKORO_FAIL_UNTIL[cache_key] = (time.monotonic() + _KOKORO_NEGATIVE_TTL_SEC, str(exc))
            raise


_ONES_WORDS = (
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
    "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen",
)
_TENS_WORDS = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")


def _int_to_words(n: int) -> str:
    if n < 20:
        return _ONES_WORDS[n]
    if n < 100:
        tens, rem = divmod(n, 10)
        return _TENS_WORDS[tens] if rem == 0 else f"{_TENS_WORDS[tens]}-{_ONES_WORDS[rem]}"
    if n < 1000:
        hundreds, rem = divmod(n, 100)
        head = f"{_ONES_WORDS[hundreds]} hundred"
        return head if rem == 0 else f"{head} {_int_to_words(rem)}"
    return str(n)


def _gym_int_to_words(n: int) -> str:
    """Spell 100..999 in crisp gym speech ('one fifty', 'two twenty-five', 'two oh five', 'three hundred')."""
    if n < 100 or n >= 1000:
        return _int_to_words(n)
    hundreds, rem = divmod(n, 100)
    if rem == 0:
        return f"{_ONES_WORDS[hundreds]} hundred"
    if rem < 10:
        return f"{_ONES_WORDS[hundreds]} oh {_ONES_WORDS[rem]}"
    return f"{_ONES_WORDS[hundreds]} {_int_to_words(rem)}"


_TTS_GYM_NUM_RE = re.compile(
    r"(?<![.\d:])\b([1-9]\d{2})\b(?!\s*(?:\.\d|\s*(?:s|sec|secs|seconds|m|min|mins|minutes|bpm|%|percent)\b))",
    re.IGNORECASE,
)


def format_tts_gym_numbers(text: str) -> str:
    """Expand standalone 3-digit weights (100..999) into natural gym speech so Flash TTS never slurs 'hundred'."""
    clean = str(text or "").strip()
    if not clean:
        return clean

    def _sub(m: re.Match[str]) -> str:
        val = int(m.group(1))
        spoken = _gym_int_to_words(val)
        if m.start() == 0 and spoken:
            return spoken[0].upper() + spoken[1:]
        return spoken

    return _TTS_GYM_NUM_RE.sub(_sub, clean)


def _spell_leading_int_for_tts(text: str) -> str:
    """Spell out a leading 0..999 integer (e.g. '45 seconds, got it' -> 'Forty-five seconds, got it')."""
    clean = str(text or "").strip()
    m = re.match(r"^(\d{1,3})\b(.*)$", clean)
    if not m:
        return clean
    val = int(m.group(1))
    words = _int_to_words(val)
    if not words:
        return clean
    words_cap = words[0].upper() + words[1:]
    return f"{words_cap}{m.group(2)}"


def _has_abrupt_audio_onset(pcm: np.ndarray, sr: int, threshold: float = 0.04) -> bool:
    """Detect mid-waveform start clipping (e.g. ElevenLabs dropping the first syllable)."""
    arr = np.asarray(pcm, dtype=np.float32).reshape(-1)
    if arr.size <= 48:
        return False
    n = min(arr.size, max(16, int(round(max(8000, sr) * 0.002))))
    return float(np.max(np.abs(arr[:n]))) > float(threshold)


_ELEVENLABS_BARITONE_VOICE_IDS = frozenset({
    "nPczCjzI2devNBz1zQrb",  # Brian Studio
    "pNInz6obpgDQGcFmaJgB",  # Adam Studio
    "SOYHLrjzK2X1ezoPC6cr",  # Harry Studio
    "pqHfZKP75CvOlQylNhV4",  # Bill Studio
    "IKne3meq5aSn9XLyUdCD",  # Charlie Studio
    "JBFqnCBsd6RMkjVDRZzb",  # George Studio
    "onwK4e9ZLuTAKqWW03F9",  # Daniel Studio
})


def _estimate_voice_pitch_hz(pcm: np.ndarray, sr: int) -> tuple[float, float]:
    """Return `(median_f0_hz, p90_f0_hz)` across voiced 40 ms frames (`(0.0, 0.0)` if unvoiced)."""
    arr = np.asarray(pcm, dtype=np.float32).reshape(-1)
    eff_sr = int(sr or 24_000)
    win = int(round(eff_sr * 0.04))
    hop = max(1, int(round(eff_sr * 0.01)))
    if arr.size < win or eff_sr < 8000:
        return 0.0, 0.0
    min_lag = max(1, int(round(eff_sr / 260.0)))
    max_lag = min(win - 1, int(round(eff_sr / 65.0)))
    if max_lag <= min_lag:
        return 0.0, 0.0
    f0s: list[float] = []
    for i in range(0, arr.size - win + 1, hop):
        seg = arr[i : i + win]
        if float(np.sqrt(np.mean(seg * seg))) < 0.03:
            continue
        centered = seg - float(np.mean(seg))
        ac = np.correlate(centered, centered, mode="full")[win - 1 :]
        if ac[0] <= 1e-9:
            continue
        sl = ac[min_lag:max_lag] / ac[0]
        if sl.size == 0:
            continue
        idx = int(np.argmax(sl))
        if float(sl[idx]) > 0.55:
            f0s.append(float(eff_sr) / float(min_lag + idx))
    if not f0s:
        return 0.0, 0.0
    return float(np.median(f0s)), float(np.percentile(f0s, 90))


def _is_high_pitched_take(
    pcm: np.ndarray,
    sr: int,
    max_med_hz: float = 132.0,
    max_p90_hz: float = 160.0,
) -> bool:
    """Detect hyper/eager high-pitched TTS rolls on baritone voices before caching."""
    med_hz, p90_hz = _estimate_voice_pitch_hz(pcm, sr)
    return med_hz > 0.0 and (med_hz > float(max_med_hz) or p90_hz > float(max_p90_hz))


class _NeuralTtsSynthesizer:
    """Kokoro GPU + ElevenLabs Flash v2.5 + Microsoft Neural `edge-tts` synthesizer with persistent WAV cache."""

    def __init__(
        self,
        cache_dir: Path | None = None,
        max_cache: int = 96,
        models_dir: Path | None = None,
        secrets_path: Path | None = None,
    ) -> None:
        self.cache_dir = cache_dir
        if self.cache_dir is not None:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.models_dir = Path(models_dir) if models_dir is not None else None
        self.secrets_path = Path(secrets_path) if secrets_path is not None else None
        self._lock = threading.Lock()
        self._kokoro_lock = threading.Lock()
        self._kokoro: Any = None
        self._kokoro_device: str = ""
        self._kokoro_error: str | None = None
        self._kokoro_fail_until: float = 0.0
        self._cache: OrderedDict[str, tuple[np.ndarray, int]] = OrderedDict()
        self._max_cache = max_cache

    @property
    def kokoro_device(self) -> str:
        return self._kokoro_device

    @staticmethod
    def is_kokoro_voice(voice: str) -> bool:
        return str(voice or "").strip().lower().startswith("kokoro:")

    @staticmethod
    def is_elevenlabs_voice(voice: str) -> bool:
        return bool(_ELEVENLABS_VOICE_RE.match(str(voice or "").strip()))

    @staticmethod
    def kokoro_speaker_name(voice: str) -> str:
        raw = str(voice or "").strip()
        if ":" in raw:
            raw = raw.split(":", 1)[1].strip()
        return raw or "am_michael"

    @staticmethod
    def elevenlabs_voice_id(voice: str) -> str:
        raw = str(voice or "").strip()
        if ":" in raw:
            raw = raw.split(":", 1)[1].strip()
        return raw

    def _load_elevenlabs_key(self) -> str:
        env_key = str(os.environ.get("ELEVENLABS_API_KEY") or "").strip()
        candidates: list[Path] = []
        if self.secrets_path is not None:
            candidates.append(self.secrets_path)
        candidates.append(Path(r"S:\ArmoryCam\tts_secrets.json"))
        for p in candidates:
            if p.is_file():
                try:
                    raw = json.loads(p.read_text(encoding="utf-8"))
                    k = str((raw or {}).get("elevenlabsKey") or "").strip()
                    if k:
                        return k
                except Exception:
                    pass
        return env_key

    def close(self) -> None:
        with self._kokoro_lock:
            self._kokoro = None
            self._kokoro_device = ""

    @classmethod
    def _cache_key(cls, text: str, voice: str, speed: float = 1.0) -> str:
        clean = re.sub(r"\s+", " ", text or "").strip().lower()
        sp = round(float(speed or 1.0), 2)
        if cls.is_elevenlabs_voice(voice):
            ver = "v5|" if abs(sp - 1.0) >= 0.01 else "v4|"
        else:
            ver = ""
        if abs(sp - 1.0) >= 0.01:
            return hashlib.sha1(f"{ver}{voice}|@{sp:.2f}|{clean}".encode("utf-8")).hexdigest()
        return hashlib.sha1(f"{ver}{voice}|{clean}".encode("utf-8")).hexdigest()

    def get_cached(self, text: str, voice: str, speed: float = 1.0) -> tuple[np.ndarray, int] | None:
        clean = re.sub(r"[\r\n]+", " ", str(text or "")).strip()
        if not clean:
            return None
        key = self._cache_key(clean, voice, speed=speed)
        with self._lock:
            mem = self._cache.get(key)
            if mem is not None:
                self._cache.move_to_end(key)
                return mem
        if self.cache_dir is not None:
            wav_p = self.cache_dir / f"{key}.wav"
            if wav_p.is_file():
                try:
                    with wave.open(str(wav_p), "rb") as wf:
                        sr = wf.getframerate()
                        pcm = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
                    with self._lock:
                        self._cache[key] = (pcm, sr)
                        while len(self._cache) > self._max_cache:
                            self._cache.popitem(last=False)
                    return pcm, sr
                except Exception:
                    pass
        return None

    def _put_cached(self, text: str, voice: str, pcm: np.ndarray, sr: int, speed: float = 1.0) -> None:
        key = self._cache_key(text, voice, speed=speed)
        with self._lock:
            self._cache[key] = (pcm, sr)
            while len(self._cache) > self._max_cache:
                self._cache.popitem(last=False)
        if self.cache_dir is not None:
            try:
                wav_p = self.cache_dir / f"{key}.wav"
                tmp_p = self.cache_dir / f"{key}.wav.tmp"
                int16_pcm = np.clip(np.round(pcm * 32767.0), -32768, 32767).astype(np.int16)
                with wave.open(str(tmp_p), "wb") as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)
                    wf.setframerate(int(sr))
                    wf.writeframes(int16_pcm.tobytes())
                tmp_p.replace(wav_p)
            except Exception:
                pass

    def _ensure_kokoro(self) -> Any:
        with self._kokoro_lock:
            if self._kokoro is not None:
                return self._kokoro
            now = time.monotonic()
            if now < self._kokoro_fail_until:
                raise RuntimeError(self._kokoro_error or "Kokoro temporarily unavailable")
            try:
                kokoro, dev = get_shared_kokoro(self.models_dir)
                self._kokoro = kokoro
                self._kokoro_device = dev
                self._kokoro_error = None
                self._kokoro_fail_until = 0.0
                return kokoro
            except Exception as exc:
                self._kokoro_error = str(exc)
                self._kokoro_fail_until = time.monotonic() + _KOKORO_NEGATIVE_TTL_SEC
                raise

    def _synth_kokoro_pcm(
        self,
        text: str,
        voice: str,
        speed: float = 1.0,
        *,
        raw_numbers: bool = False,
    ) -> tuple[np.ndarray, int]:
        kokoro = self._ensure_kokoro()
        speaker = self.kokoro_speaker_name(voice)
        eff_speed = max(0.7, min(1.5, float(speed or 1.0)))
        voice_arg: Any = speaker
        if speaker in KOKORO_BLENDS:
            style_vec = None
            for base_v, w in KOKORO_BLENDS[speaker].items():
                vec = kokoro.get_voice_style(base_v) * float(w)
                style_vec = vec if style_vec is None else (style_vec + vec)
            if style_vec is not None:
                voice_arg = style_vec
        spoken_text = text if raw_numbers else format_tts_gym_numbers(text)
        pcm, sr = kokoro.create(spoken_text, voice=voice_arg, speed=eff_speed, lang="en-us")
        arr = np.asarray(pcm, dtype=np.float32).reshape(-1)
        if arr.size == 0:
            raise RuntimeError("Empty kokoro-onnx audio")
        return arr, int(sr)

    def _synth_elevenlabs_pcm(
        self,
        text: str,
        voice: str,
        speed: float = 1.0,
        *,
        raw_numbers: bool = False,
        single_take: bool = False,
    ) -> tuple[np.ndarray, int]:
        import av

        el_key = self._load_elevenlabs_key()
        if not el_key:
            raise RuntimeError("ElevenLabs API key not configured")
        el_vid = self.elevenlabs_voice_id(voice)
        url = (
            f"https://api.elevenlabs.io/v1/text-to-speech/{urllib.parse.quote(el_vid, safe='')}"
            "?output_format=mp3_44100_128"
        )
        eff_speed = max(0.75, min(1.10, float(speed or 1.0)))

        def _request_pcm(
            req_text: str,
            prev_text: str,
            stability: float = 0.86,
            model_id: str = _ELEVENLABS_LIVE_MODEL,
        ) -> np.ndarray:
            payload = json.dumps({
                "text": req_text,
                "model_id": model_id,
                "previous_text": prev_text,
                "voice_settings": {
                    "stability": round(float(stability), 2),
                    "similarity_boost": 0.85,
                    "style": 0.0,
                    "use_speaker_boost": True,
                    "speed": round(eff_speed, 2),
                },
            }).encode("utf-8")
            req = urllib.request.Request(
                url,
                data=payload,
                headers={
                    "xi-api-key": el_key,
                    "Content-Type": "application/json",
                    "Accept": "audio/mpeg",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=_ELEVENLABS_TIMEOUT_SEC) as resp:
                mp3_bytes = resp.read()
            if not mp3_bytes:
                raise RuntimeError("Empty ElevenLabs audio")
            resampler = av.AudioResampler(format="flt", layout="mono", rate=24_000)
            parts: list[np.ndarray] = []
            with av.open(io.BytesIO(mp3_bytes), format="mp3") as container:
                for frame in container.decode(audio=0):
                    for rf in resampler.resample(frame):
                        parts.append(rf.to_ndarray().reshape(-1))
                for rf in resampler.resample(None):
                    parts.append(rf.to_ndarray().reshape(-1))
            if not parts:
                raise RuntimeError("Decoded 0 ElevenLabs audio frames")
            return np.concatenate(parts).astype(np.float32)

        tts_text = (text if raw_numbers else format_tts_gym_numbers(text)).strip()
        if tts_text and tts_text[-1] not in ".!?":
            tts_text += "."
        is_baritone = el_vid in _ELEVENLABS_BARITONE_VOICE_IDS

        def _take_penalty(pcm: np.ndarray) -> float:
            pen = 0.0
            if _has_abrupt_audio_onset(pcm, 24_000):
                n_head = min(48, pcm.size)
                head_pk = float(np.max(np.abs(pcm[:n_head]))) if n_head > 0 else 1.0
                pen += 1000.0 + head_pk * 100.0
            if is_baritone:
                med_hz, p90_hz = _estimate_voice_pitch_hz(pcm, 24_000)
                if med_hz > 0.0:
                    pen += max(0.0, med_hz - 120.0) * 3.0 + max(0.0, p90_hz - 150.0) * 1.5
            return pen

        def _needs_retry(pcm: np.ndarray) -> bool:
            return _has_abrupt_audio_onset(pcm, 24_000) or (
                is_baritone and _is_high_pitched_take(pcm, 24_000)
            )

        lead_ctx = "Here is what I found." if single_take else "Logged. Ready for the next set."
        best_arr = _request_pcm(tts_text, lead_ctx, stability=(0.82 if single_take else 0.86))
        if single_take:
            return best_arr, 24_000
        best_pen = _take_penalty(best_arr)

        if _needs_retry(best_arr):
            spelled = _spell_leading_int_for_tts(tts_text)
            req_retry = spelled if (_has_abrupt_audio_onset(best_arr, 24_000) and spelled != tts_text) else tts_text
            for stab, prev, mdl in (
                (0.94, "Understood. Set logged.", _ELEVENLABS_LIVE_MODEL),
                (0.90, "Copy. Moving on.", "eleven_multilingual_v2"),
            ):
                retry_arr = _request_pcm(req_retry, prev, stability=stab, model_id=mdl)
                retry_pen = _take_penalty(retry_arr)
                if retry_pen < best_pen:
                    best_arr = retry_arr
                    best_pen = retry_pen
                if not _needs_retry(best_arr):
                    break
        return best_arr, 24_000

    @staticmethod
    def _synth_edge_pcm(text: str, voice: str, attempts: int = 2, speed: float = 1.0) -> tuple[np.ndarray, int]:
        import av
        import edge_tts

        sp = float(speed or 1.0)
        rate_str = f"{int(round((sp - 1.0) * 100.0)):+d}%" if abs(sp - 1.0) >= 0.01 else "+0%"

        async def _fetch() -> bytes:
            comm = edge_tts.Communicate(text, voice=voice, rate=rate_str)
            chunks: list[bytes] = []
            async for chunk in comm.stream():
                if chunk.get("type") == "audio":
                    chunks.append(chunk["data"])
            return b"".join(chunks)

        mp3_bytes = b""
        last_exc: Exception | None = None
        for attempt in range(1, max(1, attempts) + 1):
            try:
                mp3_bytes = asyncio.run(asyncio.wait_for(_fetch(), timeout=_EDGE_TTS_TIMEOUT_SEC))
                if not mp3_bytes:
                    raise RuntimeError("Empty edge-tts audio")
                break
            except Exception as exc:
                last_exc = exc
                mp3_bytes = b""
                if attempt < max(1, attempts):
                    time.sleep(0.15 * attempt)
        if not mp3_bytes:
            raise RuntimeError(f"Empty edge-tts audio: {last_exc}")

        resampler = av.AudioResampler(format="flt", layout="mono", rate=24_000)
        parts: list[np.ndarray] = []
        with av.open(io.BytesIO(mp3_bytes), format="mp3") as container:
            for frame in container.decode(audio=0):
                for rf in resampler.resample(frame):
                    parts.append(rf.to_ndarray().reshape(-1))
            for rf in resampler.resample(None):
                parts.append(rf.to_ndarray().reshape(-1))
        if not parts:
            raise RuntimeError("Decoded 0 audio frames")
        return np.concatenate(parts).astype(np.float32), 24_000

    def synthesize(
        self,
        text: str,
        voice: str = DEFAULT_TTS_VOICE,
        speed: float = 1.0,
        *,
        raw_numbers: bool = False,
        cache: bool = True,
        single_take: bool = False,
        allow_fallback: bool = True,
    ) -> tuple[np.ndarray, int] | None:
        clean = re.sub(r"[\r\n]+", " ", str(text or "")).strip()
        if not clean:
            return None
        eff_voice = _LEGACY_TTS_VOICE_MAP.get(voice, voice)
        if (
            eff_voice not in TTS_VOICES
            and not self.is_kokoro_voice(eff_voice)
            and not self.is_elevenlabs_voice(eff_voice)
        ):
            eff_voice = DEFAULT_TTS_VOICE
        if cache:
            cached = self.get_cached(clean, eff_voice, speed=speed)
            if cached is not None:
                return cached
        if self.is_elevenlabs_voice(eff_voice):
            try:
                pcm, sr = self._synth_elevenlabs_pcm(
                    clean,
                    eff_voice,
                    speed=speed,
                    raw_numbers=raw_numbers,
                    single_take=single_take,
                )
                if cache:
                    self._put_cached(clean, eff_voice, pcm, sr, speed=speed)
                return pcm, sr
            except Exception:
                if not allow_fallback:
                    return None
                try:
                    pcm, sr = self._synth_kokoro_pcm(clean, "kokoro:am_onyx", speed=speed, raw_numbers=raw_numbers)
                    if cache:
                        self._put_cached(clean, "kokoro:am_onyx", pcm, sr, speed=speed)
                    return pcm, sr
                except Exception:
                    return None
        if self.is_kokoro_voice(eff_voice):
            try:
                pcm, sr = self._synth_kokoro_pcm(clean, eff_voice, speed=speed, raw_numbers=raw_numbers)
                if cache:
                    self._put_cached(clean, eff_voice, pcm, sr, speed=speed)
                return pcm, sr
            except Exception:
                try:
                    pcm, sr = self._synth_edge_pcm(clean, _EDGE_FALLBACK_VOICE, speed=speed)
                    if cache:
                        self._put_cached(clean, _EDGE_FALLBACK_VOICE, pcm, sr, speed=speed)
                    return pcm, sr
                except Exception:
                    return None
        try:
            pcm, sr = self._synth_edge_pcm(clean, eff_voice, speed=speed)
            if cache:
                self._put_cached(clean, eff_voice, pcm, sr, speed=speed)
            return pcm, sr
        except Exception:
            try:
                pcm, sr = self._synth_kokoro_pcm(clean, DEFAULT_TTS_VOICE, speed=speed, raw_numbers=raw_numbers)
                if cache:
                    self._put_cached(clean, DEFAULT_TTS_VOICE, pcm, sr, speed=speed)
                return pcm, sr
            except Exception:
                return None


def _classify_ab_trial(trial: dict[str, Any]) -> str:
    r = trial.get("room")
    p = trial.get("phone")
    rm = bool(r and r.get("matched"))
    pm = bool(p and p.get("matched"))
    if rm and pm:
        return "both_match" if r.get("intentKey") == p.get("intentKey") else "disagree"
    if rm:
        return "room_only"
    if pm:
        return "phone_only"
    return "both_missed"


class VoiceAbTracker:
    """Pairs simultaneous Room Mic + Pixel Phone Mic samples and persists A/B metrics & shootout runs."""

    PAIR_WINDOW_MS = 4_500
    MAX_TRIALS = 300
    MAX_RUNS = 40

    def __init__(self, root_dir: Path | None = None) -> None:
        self.root_dir = root_dir
        self.trials_path = (root_dir / "voice_ab.jsonl") if root_dir is not None else None
        self.runs_path = (root_dir / "voice_ab_runs.json") if root_dir is not None else None
        self.lock = threading.RLock()
        self.trials: list[dict[str, Any]] = []
        self.runs: list[dict[str, Any]] = []
        self._seq = 0
        self._load()

    def _load(self) -> None:
        if self.trials_path and self.trials_path.is_file():
            loaded: list[dict[str, Any]] = []
            try:
                for line in self.trials_path.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        loaded.append(json.loads(line))
                    except Exception:
                        pass
            except Exception:
                pass
            self.trials = loaded[-self.MAX_TRIALS :]
            self._seq = len(self.trials)
        if self.runs_path and self.runs_path.is_file():
            try:
                raw_runs = json.loads(self.runs_path.read_text(encoding="utf-8"))
                if isinstance(raw_runs, list):
                    self.runs = raw_runs[: self.MAX_RUNS]
            except Exception:
                pass

    def _save_trials_locked(self) -> None:
        if not self.trials_path:
            return
        self.trials_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.trials_path.with_suffix(".jsonl.tmp")
        body = "\n".join(json.dumps(t, separators=(",", ":")) for t in self.trials[-self.MAX_TRIALS :])
        tmp.write_text((body + "\n") if body else "", encoding="utf-8")
        tmp.replace(self.trials_path)

    def _save_runs_locked(self) -> None:
        if not self.runs_path:
            return
        self.runs_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.runs_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.runs[: self.MAX_RUNS], indent=2), encoding="utf-8")
        tmp.replace(self.runs_path)

    def record_sample(
        self,
        raw_sample: dict[str, Any],
        raw_room_recent: Sequence[dict[str, Any]] = (),
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        src = str(raw_sample.get("source") or "mic").strip().lower()
        slot = "room" if src == "room" else "phone"
        ts_ms = int(raw_sample.get("tsMs") or int(time.time() * 1000))
        station = str(raw_sample.get("station") or "").strip()
        side_obj = {
            "transcript": str(raw_sample.get("transcript") or "").strip(),
            "matched": bool(raw_sample.get("matched", False)),
            "intentKey": str(raw_sample.get("intentKey") or "none"),
            "intentLabel": str(raw_sample.get("intentLabel") or ""),
            "hasWake": bool(raw_sample.get("hasWake", False)),
            "latencyMs": raw_sample.get("latencyMs"),
            "executed": bool(raw_sample.get("executed", False)),
            "tsMs": ts_ms,
        }

        with self.lock:
            matched_trial: dict[str, Any] | None = None
            best_diff = self.PAIR_WINDOW_MS + 1
            for t in reversed(self.trials[-24:]):
                if t.get(slot) is not None:
                    continue
                other_slot = "phone" if slot == "room" else "room"
                other = t.get(other_slot)
                ref_ts = int((other or {}).get("tsMs") or t["tsMs"])
                diff = abs(ts_ms - ref_ts)
                if diff <= self.PAIR_WINDOW_MS and diff < best_diff:
                    best_diff = diff
                    matched_trial = t

            if matched_trial is not None:
                matched_trial[slot] = side_obj
                if not matched_trial.get("station") and station:
                    matched_trial["station"] = station
                matched_trial["outcome"] = _classify_ab_trial(matched_trial)
                trial = matched_trial
            else:
                self._seq += 1
                trial = {
                    "id": f"ab_{self._seq}_{ts_ms}",
                    "tsMs": ts_ms,
                    "station": station,
                    "room": side_obj if slot == "room" else None,
                    "phone": side_obj if slot == "phone" else None,
                    "outcome": "both_missed",
                    "resolvedWinner": None,
                }
                if slot == "phone":
                    used_room_ts = {
                        int((t.get("room") or {}).get("tsMs") or -1)
                        for t in self.trials[-24:]
                        if t.get("room")
                    }
                    for raw_r in raw_room_recent:
                        r_ts = int(raw_r.get("tsMs") or 0)
                        if not raw_r.get("emitted") and abs(ts_ms - r_ts) <= self.PAIR_WINDOW_MS and r_ts not in used_room_ts:
                            trial["room"] = {
                                "transcript": str(raw_r.get("transcript") or "").strip(),
                                "matched": False,
                                "intentKey": "none",
                                "intentLabel": "Missed wake",
                                "hasWake": bool(raw_r.get("wakeMatched", False)),
                                "latencyMs": raw_r.get("latencyMs"),
                                "executed": False,
                                "tsMs": r_ts,
                            }
                            break
                trial["outcome"] = _classify_ab_trial(trial)
                self.trials.append(trial)
                if len(self.trials) > self.MAX_TRIALS:
                    self.trials = self.trials[-self.MAX_TRIALS :]

            self._save_trials_locked()
            return dict(trial), self.summary_dict()

    def resolve_trial(self, trial_id: str, winner: str | None) -> dict[str, Any] | None:
        clean_w = winner if winner in ("room", "phone") else None
        with self.lock:
            for t in reversed(self.trials):
                if t.get("id") == trial_id:
                    t["resolvedWinner"] = clean_w
                    self._save_trials_locked()
                    return self.summary_dict()
            return None

    def save_run(self, raw_run: dict[str, Any]) -> dict[str, Any]:
        ts_ms = int(raw_run.get("tsMs") or int(time.time() * 1000))
        label = str(raw_run.get("label") or "Shootout Run").strip() or "Shootout Run"
        items = raw_run.get("items") if isinstance(raw_run.get("items"), list) else []
        count = max(1, int(raw_run.get("phrasesCount") or len(items) or 10))
        room_pct = round(float(raw_run.get("roomIntentPct") or 0.0), 1)
        phone_pct = round(float(raw_run.get("phoneIntentPct") or 0.0), 1)
        room_word = round(float(raw_run.get("roomWordPct") or 0.0), 1)
        phone_word = round(float(raw_run.get("phoneWordPct") or 0.0), 1)
        run = {
            "id": str(raw_run.get("id") or f"run_{ts_ms}"),
            "tsMs": ts_ms,
            "label": label,
            "phrasesCount": count,
            "roomIntentPct": room_pct,
            "phoneIntentPct": phone_pct,
            "deltaPts": round(room_pct - phone_pct, 1),
            "roomWordPct": room_word,
            "phoneWordPct": phone_word,
            "items": items[:25],
        }
        with self.lock:
            self.runs.insert(0, run)
            self.runs = self.runs[: self.MAX_RUNS]
            self._save_runs_locked()
            return run

    def reset(self, clear_runs: bool = False) -> dict[str, Any]:
        with self.lock:
            self.trials.clear()
            self._save_trials_locked()
            if clear_runs:
                self.runs.clear()
                self._save_runs_locked()
            return self.summary_dict()

    def summary_dict(self) -> dict[str, Any]:
        with self.lock:
            total = len(self.trials)
            both_match = 0
            room_only = 0
            phone_only = 0
            disagree = 0
            both_missed = 0
            disagree_room = 0
            disagree_phone = 0
            stations: dict[str, list[dict[str, Any]]] = {}

            for t in self.trials:
                out = t.get("outcome") or _classify_ab_trial(t)
                if out == "both_match":
                    both_match += 1
                elif out == "room_only":
                    room_only += 1
                elif out == "phone_only":
                    phone_only += 1
                elif out == "disagree":
                    disagree += 1
                    w = t.get("resolvedWinner")
                    if w == "room":
                        disagree_room += 1
                    elif w == "phone":
                        disagree_phone += 1
                else:
                    both_missed += 1

                st_name = str(t.get("station") or "General").strip() or "General"
                stations.setdefault(st_name, []).append(t)

            room_wins = both_match + room_only + disagree_room
            phone_wins = both_match + phone_only + disagree_phone
            room_pct = round((room_wins / total) * 100.0, 1) if total > 0 else 0.0
            phone_pct = round((phone_wins / total) * 100.0, 1) if total > 0 else 0.0
            delta_pts = round(room_pct - phone_pct, 1)
            rel_gain = round(((room_pct - phone_pct) / phone_pct) * 100.0, 1) if phone_pct > 0 else None
            both_parsed = both_match + disagree
            agree_pct = round((both_match / both_parsed) * 100.0, 1) if both_parsed > 0 else None

            by_station: list[dict[str, Any]] = []
            for st_name, st_trials in stations.items():
                n_st = len(st_trials)
                rw = sum(
                    1
                    for x in st_trials
                    if x.get("outcome") in ("both_match", "room_only")
                    or (x.get("outcome") == "disagree" and x.get("resolvedWinner") == "room")
                )
                pw = sum(
                    1
                    for x in st_trials
                    if x.get("outcome") in ("both_match", "phone_only")
                    or (x.get("outcome") == "disagree" and x.get("resolvedWinner") == "phone")
                )
                r_p = round((rw / n_st) * 100.0, 1) if n_st else 0.0
                p_p = round((pw / n_st) * 100.0, 1) if n_st else 0.0
                by_station.append({
                    "station": st_name,
                    "trials": n_st,
                    "roomCatchPct": r_p,
                    "phoneCatchPct": p_p,
                    "deltaPts": round(r_p - p_p, 1),
                })

            return {
                "totalTrials": total,
                "bothMatch": both_match,
                "roomOnly": room_only,
                "phoneOnly": phone_only,
                "disagree": disagree,
                "bothMissed": both_missed,
                "roomWins": room_wins,
                "phoneWins": phone_wins,
                "roomCatchPct": room_pct,
                "phoneCatchPct": phone_pct,
                "deltaPts": delta_pts,
                "relativeGainPct": rel_gain,
                "agreementPct": agree_pct,
                "byStation": by_station,
            }

    def snapshot_dict(self) -> dict[str, Any]:
        with self.lock:
            return {
                "summary": self.summary_dict(),
                "recentTrials": list(reversed(self.trials[-25:])),
                "runs": list(self.runs),
            }


OWW_FRAME_SAMPLES = 1280  # 80 ms @ 16 kHz (native openWakeWord frame size)


class OpenWakeWordSpotter:
    """Streaming ONNX wake-word spotter (`hey_jarvis_v0.1.onnx`) running at <2% CPU with 0 GPU."""

    def __init__(
        self,
        models_dir: Path | None = None,
        *,
        model_name: str = "hey_jarvis_v0.1",
        extra_model_names: Iterable[str] = (),
        threshold: float = 0.38,
        cooldown_sec: float = 1.4,
        oww_model: Any | None = None,
    ) -> None:
        self.models_dir = Path(models_dir) if models_dir is not None else None
        self.model_name = model_name
        self.extra_model_names = tuple(
            str(m).strip() for m in (extra_model_names or ()) if str(m).strip() and str(m).strip() != model_name
        )
        self.threshold = float(threshold)
        self.cooldown_sec = float(cooldown_sec)
        self._model = oww_model
        self._model_key = model_name
        self._model_keys: list[str] = [model_name]
        self.latest_scores: dict[str, float] = {}
        self.last_triggered_key: str = ""
        self._buf16 = np.zeros(0, dtype=np.float32)
        self._last_trigger_mono = 0.0
        self.latest_score = 0.0
        self.load_error: str | None = None

    @property
    def ready(self) -> bool:
        return self._model is not None

    def load(self) -> bool:
        if self._model is not None:
            return True
        candidates: list[Path] = []
        if self.models_dir is not None:
            candidates.append(self.models_dir / "openwakeword")
            candidates.append(self.models_dir)
        candidates.append(Path(r"S:\ArmoryCam\models\openwakeword"))
        oww_dir = next((d for d in candidates if (d / f"{self.model_name}.onnx").is_file()), None)
        if oww_dir is None:
            self.load_error = f"openWakeWord ONNX model {self.model_name}.onnx not found"
            return False
        melspec_p = oww_dir / "melspectrogram.onnx"
        embed_p = oww_dir / "embedding_model.onnx"
        wake_p = oww_dir / f"{self.model_name}.onnx"
        if not (melspec_p.is_file() and embed_p.is_file() and wake_p.is_file()):
            self.load_error = f"openWakeWord ONNX assets incomplete in {oww_dir}"
            return False
        wake_paths: list[str] = [str(wake_p)]
        for extra in self.extra_model_names:
            ep = oww_dir / f"{extra}.onnx"
            if ep.is_file() and str(ep) not in wake_paths:
                wake_paths.append(str(ep))
        try:
            from openwakeword.model import Model as OwwModel

            mdl = OwwModel(
                wakeword_models=wake_paths,
                inference_framework="onnx",
                melspec_model_path=str(melspec_p),
                embedding_model_path=str(embed_p),
            )
            keys = list(getattr(mdl, "models", {}).keys())
            self._model_keys = keys if keys else [self.model_name]
            self._model_key = self._model_keys[0]
            self._model = mdl
            self.load_error = None
            return True
        except Exception as exc:
            self.load_error = str(exc)
            return False

    def reset(self) -> None:
        self._buf16 = np.zeros(0, dtype=np.float32)
        self.latest_score = 0.0
        self.latest_scores = {}
        if self._model is not None:
            try:
                self._model.reset()
            except Exception:
                pass

    def last_triggered_wake(self, default: str = "hey jarvis") -> str:
        return oww_model_key_to_wake_word(self.last_triggered_key or self._model_key, fallback=default)

    def push_samples(
        self,
        samples_16k: np.ndarray,
        now_mono: float | None = None,
        *,
        threshold_override: float | None = None,
    ) -> tuple[bool, float]:
        """Ingest 16 kHz float32 audio; returns `(triggered, peak_score)`."""
        if self._model is None or samples_16k.size == 0:
            return False, 0.0
        now_m = time.monotonic() if now_mono is None else float(now_mono)
        eff_thr = float(self.threshold) if threshold_override is None else float(threshold_override)
        self._buf16 = np.concatenate([self._buf16, samples_16k.astype(np.float32, copy=False)])
        triggered = False
        peak = 0.0
        keys = self._model_keys or [self._model_key]
        while self._buf16.size >= OWW_FRAME_SAMPLES:
            chunk = self._buf16[:OWW_FRAME_SAMPLES]
            self._buf16 = self._buf16[OWW_FRAME_SAMPLES:]
            pcm_i16 = np.round(np.clip(chunk, -1.0, 1.0) * 32767.0).astype("<i2")
            try:
                preds = self._model.predict(pcm_i16)
            except Exception:
                continue
            best_k = keys[0]
            score = 0.0
            if isinstance(preds, dict) and preds:
                for k in keys:
                    if k in preds:
                        s_val = float(preds.get(k, 0.0))
                        self.latest_scores[k] = s_val
                        if s_val > score:
                            score = s_val
                            best_k = k
                if not self.latest_scores:
                    best_k, s_val = max(preds.items(), key=lambda kv: float(kv[1]))
                    score = float(s_val)
            self.latest_score = score
            if score > peak:
                peak = score
            if not triggered and score >= eff_thr and (now_m - self._last_trigger_mono) >= self.cooldown_sec:
                triggered = True
                self.last_triggered_key = best_k
                self._last_trigger_mono = now_m
                try:
                    self._model.reset()
                except Exception:
                    pass
                self._buf16 = np.zeros(0, dtype=np.float32)
                break
        return triggered, peak

    def latest_embedding_1536(self) -> np.ndarray | None:
        """Return the latest normalized 16x96 (1536-dim) OWW feature embedding, or None if unavailable."""
        if self._model is None:
            return None
        pp = getattr(self._model, "preprocessor", None)
        if pp is None or not hasattr(pp, "get_features"):
            return None
        try:
            feat = np.asarray(pp.get_features(16), dtype=np.float32).reshape(-1)
            if feat.size != 1536:
                return None
            norm = float(np.linalg.norm(feat))
            if norm < 1e-6 or not math.isfinite(norm):
                return None
            return (feat / norm).astype(np.float32, copy=False)
        except Exception:
            return None


def looks_like_workout_app_command(
    text: str,
    wake_word: str = "hey armory",
    *,
    replay_active: bool = True,
) -> bool:
    """Return True only for workout-logging / phone-session commands that actually require the Armory Fit app."""
    tail = strip_wake_word(text, wake_word).strip().lower()
    if not tail:
        return False
    # Video/replay dismissal only belongs to the workout app when a workout or replay is actually active;
    # when idle, a mishear like "close video" for "close gym" must never speak "Start a workout first".
    if replay_active and re.search(
        r"\b(?:close\s+video|(?:cancel|stop|end|exit|dismiss|kill)\s+(?:the\s+|this\s+|that\s+)?(?:play\s*back|replay|video|clip))\b",
        tail,
    ):
        return True
    if re.search(r"\bguest\s+(?:record|recording|rack|smith)\b", tail):
        return True
    # Never alert "App not connected" on room/gym open/close/stop/chatter commands
    if re.search(r"\b(?:open|close|shut\s*down|power\s*(?:on|off|down)|guests?|welcome|lights?|fans?)\b", tail):
        return False
    # Numbers/weights/reps (e.g. "225 for 8", "for 10", "50s for 12", "rpe 8.5", "+5", "two twenty five for ten")
    norm_tail = _arb_normalize_spoken_numbers(tail)
    if re.search(r"\b\d+(?:\.\d+)?\b", tail) or re.search(r"\b\d+(?:\.\d+)?\b", norm_tail):
        return True
    # Explicit workout/set/camera session keywords
    return bool(
        re.search(
            r"\b(?:check|done|log|logged|set|reps?|weight|pounds?|lbs?|rpe|skip|rest|next|previous|back|"
            r"clear|uncheck|"
            r"add\s+(?:set|\d+|thirty|30)|delete(?:\s+(?:last|set|empty))?|start\s+hold|hold|bodyweight|"
            r"camera|rack|smith|record|recording|clip|replay|play\s+set|slow|switch\s+(?:views?|cameras?)|"
            r"buddy(?:\s+mode)?|solo(?:\s+mode)?|exercise|warmup|warm\s*up|working\s*set|drop\s*set|"
            r"amrap|timer|pause(?:\s+workout)?|resume(?:\s+workout)?|finish(?:\s+workout)?|"
            r"(?:start|begin|pause|resume|finish|end|complete)\s+(?:my\s+|the\s+)?workout|undo)\b",
            tail,
        )
    )


def _vad_cut_remote_pcm(
    frame_iter,
    *,
    sr: int = SAMPLE_RATE_16K,
    max_sec: float = 4.5,
    silence_stop_sec: float = 0.40,
    min_speech_sec: float = 0.32,
    no_speech_timeout_sec: float = 2.8,
    ignore_initial_sec: float = 0.25,
    ptt_mode: bool = False,
    vad: SileroStreamingVad | None = None,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Consume streaming 16 kHz PCM via causal 130 Hz HPF + Silero (or P20 RMS fallback) and crop trailing noise."""
    use_silero = vad is not None and vad._ensure_session() is not None
    if use_silero and vad is not None:
        vad.reset()
    sos = butter(4, 130.0, btype="highpass", fs=float(sr), output="sos") if sr > 300 else None
    zi = np.zeros((sos.shape[0], 2), dtype=np.float64) if sos is not None else None

    chunks: list[np.ndarray] = []
    pre_dbs: list[float] = []
    vad_buf = np.zeros(0, dtype=np.float32)
    raw_samples_total = 0
    vad_samples_processed = 0
    last_speech_sample = 0
    floor_db = -45.0
    peak_db = -90.0
    speech_detected = False
    consec_speech = 0
    elapsed_sec = 0.0
    speech_sec = 0.0
    sil_sec = 0.0
    stop_reason = "eof"
    done = False

    def _step_analysis(blk: np.ndarray, is_sp: bool, blk_db: float, blk_end_sample: int) -> bool:
        nonlocal floor_db, peak_db, speech_detected, consec_speech, elapsed_sec, speech_sec, sil_sec, stop_reason, last_speech_sample
        dur = float(len(blk)) / float(max(1, sr))
        elapsed_sec += dur
        if blk_db > peak_db:
            peak_db = blk_db

        if not speech_detected:
            pre_dbs.append(blk_db)
            if len(pre_dbs) > 40:
                del pre_dbs[:-40]
            floor_db = max(-65.0, min(-26.0, float(np.percentile(pre_dbs, 20))))
            if elapsed_sec <= ignore_initial_sec:
                consec_speech = 0
            elif is_sp:
                consec_speech += 1
                if consec_speech >= 3:
                    speech_detected = True
                    speech_sec += dur * consec_speech
                    last_speech_sample = blk_end_sample
            else:
                consec_speech = 0

            if not ptt_mode and not speech_detected and elapsed_sec >= no_speech_timeout_sec:
                stop_reason = "no_speech_timeout"
                return True
        else:
            if is_sp:
                speech_sec += dur
                sil_sec = 0.0
                last_speech_sample = blk_end_sample
            else:
                sil_sec += dur
                if not ptt_mode and speech_sec >= min_speech_sec and sil_sec >= silence_stop_sec:
                    stop_reason = "vad_silence"
                    return True

        if elapsed_sec >= max_sec:
            stop_reason = "max_sec"
            return True
        return False

    for raw_frame in frame_iter:
        if raw_frame is None or len(raw_frame) == 0:
            continue
        arr = np.asarray(raw_frame)
        if np.issubdtype(arr.dtype, np.integer):
            f32 = (arr.astype(np.float32) / 32768.0).clip(-1.0, 1.0)
        else:
            f32 = arr.astype(np.float32).clip(-1.0, 1.0)
        chunks.append(f32)
        raw_samples_total += len(f32)

        if sos is not None and zi is not None:
            hp_vals, zi = sosfilt(sos, f32.astype(np.float64), zi=zi)
            hp = hp_vals.astype(np.float32)
        else:
            hp = f32

        if use_silero and vad is not None:
            vad_buf = np.concatenate([vad_buf, hp])
            while len(vad_buf) >= VAD_FRAME_SAMPLES:
                blk = vad_buf[:VAD_FRAME_SAMPLES]
                vad_buf = vad_buf[VAD_FRAME_SAMPLES:]
                vad_samples_processed += VAD_FRAME_SAMPLES
                blk_rms = float(np.sqrt(np.mean(blk * blk) + 1e-12))
                blk_db = 20.0 * math.log10(max(blk_rms, 1e-5))
                prob = vad.score_frame(blk)
                music_gate = (blk_db >= floor_db + 3.5) if floor_db > -42.0 else True
                is_sp = (prob >= 0.42) and (blk_rms >= 0.0025) and music_gate
                if _step_analysis(blk, is_sp, blk_db, vad_samples_processed):
                    done = True
                    break
        else:
            blk_rms = float(np.sqrt(np.mean(hp * hp) + 1e-12))
            blk_db = 20.0 * math.log10(max(blk_rms, 1e-5))
            if not speech_detected:
                onset_thresh = max(floor_db + 7.0, -38.0)
                is_sp = blk_db > onset_thresh
            else:
                sil_thresh = max(floor_db + 4.5, -40.0)
                is_sp = blk_db >= sil_thresh
            if _step_analysis(hp, is_sp, blk_db, raw_samples_total):
                done = True

        if done:
            break

    audio = np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)
    if ptt_mode and stop_reason == "eof":
        stop_reason = "ptt_release"
    if speech_detected and last_speech_sample > 0 and stop_reason in ("vad_silence", "max_sec"):
        tail_keep = max(int(round(min_speech_sec * sr)), last_speech_sample + int(round(0.22 * sr)))
        if tail_keep < len(audio):
            audio = audio[:tail_keep]
    return audio, {
        "speech_detected": bool(speech_detected),
        "duration_sec": round(float(len(audio)) / float(max(1, sr)), 3),
        "speech_sec": round(speech_sec, 3),
        "floor_db": round(floor_db, 1),
        "peak_db": round(peak_db, 1),
        "stop_reason": stop_reason,
        "vad_engine": "silero_hpf130" if use_silero else "p20_hpf130",
    }


class _UtterancePriorityQueue:
    """Thread-safe 2-tier utterance queue: real wakes (`not from_rescue`) jump ahead of & purge `tier2_rescue` backlog."""

    def __init__(self, maxsize: int = 6) -> None:
        self.maxsize = max(1, int(maxsize))
        self._hi: deque[Any] = deque()
        self._lo: deque[Any] = deque()
        self._cond = threading.Condition()

    @staticmethod
    def _is_rescue(item: Any) -> bool:
        return bool(isinstance(item, tuple) and len(item) >= 3 and item[2])

    def put_nowait(self, item: Any) -> None:
        is_rescue = self._is_rescue(item)
        with self._cond:
            if not is_rescue:
                self._lo.clear()
                if len(self._hi) >= self.maxsize:
                    self._hi.popleft()
                self._hi.append(item)
            else:
                if len(self._hi) + len(self._lo) >= self.maxsize:
                    if self._lo:
                        self._lo.popleft()
                    else:
                        return
                self._lo.append(item)
            self._cond.notify()

    def get(self, block: bool = True, timeout: float | None = None) -> Any:
        deadline = (time.monotonic() + float(timeout)) if (block and timeout is not None) else None
        with self._cond:
            while not self._hi and not self._lo:
                if not block:
                    raise queue.Empty
                if deadline is not None:
                    rem = deadline - time.monotonic()
                    if rem <= 0.0:
                        raise queue.Empty
                    self._cond.wait(timeout=rem)
                else:
                    self._cond.wait()
            if self._hi:
                return self._hi.popleft()
            return self._lo.popleft()

    def get_nowait(self) -> Any:
        return self.get(block=False)

    def purge_rescue(self) -> int:
        with self._cond:
            n = len(self._lo)
            self._lo.clear()
            return n

    def qsize(self) -> int:
        with self._cond:
            return len(self._hi) + len(self._lo)

    def empty(self) -> bool:
        return self.qsize() == 0


_ARMORY_CMD_WORDS = (
    "check", "recheck", "done", "next", "undo", "cancel", "skip",
    "record", "clip", "replay", "start", "stop", "pause", "resume",
    "sleep", "volume", "louder", "quieter", "mute", "unmute", "lights", "fan", "fans", "tread", "treadmill",
    "gym", "close", "open", "same", "repeat", "rest", "timer", "hype",
    "ready", "finish", "log",
)


def _looks_like_valid_armory_command(text: str) -> bool:
    """Return True if transcript looks like a real Armory command rather than a bare number/music fragment."""
    return _arb_looks_like_command(text)


class RoomVoiceService:
    """Manages PowerConf S330 audio capture, Whisper ASR, SSE broadcast, and speaker feedback."""

    def __init__(
        self,
        config: RoomVoiceConfig | None = None,
        on_fallback_transcript: Callable[[str], None] | None = None,
        asr_transcribe_fn: Callable[[np.ndarray, str, str], str] | None = None,
        speak_fn: Callable[[str], bool] | None = None,
        allow_hardware_audio: bool = True,
        root_dir: Path | None = None,
        house_audio_router: Callable[..., dict[str, Any] | None] | None = None,
        local_command_handler: Callable[[str], dict[str, Any] | None] | None = None,
        local_command_matcher: Callable[[str], str | None] | None = None,
        on_pcm_chunk: Callable[[np.ndarray, int, float], None] | None = None,
        on_aec_ref_chunk: Callable[[np.ndarray, int, float], None] | None = None,
        wake_duck_callbacks: dict[str, Callable[..., Any]] | None = None,
        wake_spotter: Any | None = None,
        ref_wake_spotter: Any | None = None,
        show_active_fn: Callable[[], bool] | None = None,
        aec_processor: Any | None = None,
        night_mode_active_fn: Callable[[], bool] | None = None,
        replay_active_fn: Callable[[], bool] | None = None,
    ) -> None:
        self.cfg = config or RoomVoiceConfig()
        self.root_dir = root_dir
        self._root_dir = root_dir
        self.on_fallback_transcript = on_fallback_transcript
        self._asr_transcribe_fn = asr_transcribe_fn
        self._speak_fn = speak_fn
        self._chime_fn: Callable[[str], bool] | None = None
        self._commit_chime_cache: tuple[np.ndarray, int] | None = None
        self._record_chime_cache: tuple[np.ndarray, int] | None = None
        self._error_chime_cache: tuple[np.ndarray, int] | None = None
        self._last_commit_chime_mono: float = 0.0
        self._last_record_chime_mono: float = 0.0
        self._last_error_chime_mono: float = 0.0
        self._last_ready_chime_mono: float = 0.0
        self._last_manual_wake_mono: float = 0.0
        self._last_emitted_cmd_mono: float = 0.0
        self._pending_ack_ev_id: int = 0
        self._pending_ack_timer: threading.Timer | None = None
        self._last_no_ack_alert_mono: float = 0.0
        self._last_idle_no_workout_warn_mono: float = 0.0
        self._ack_timeout_sec: float = 4.5
        self._pending_remote_cmds: dict[str, dict[str, Any]] = {}
        self._allow_hardware_audio = allow_hardware_audio
        self._house_audio_router = house_audio_router
        self._local_command_handler = local_command_handler
        self._local_command_matcher = local_command_matcher
        self._on_pcm_chunk = on_pcm_chunk
        self._on_aec_ref_chunk = on_aec_ref_chunk
        self._wake_duck_cbs: dict[str, Callable[..., Any]] = dict(wake_duck_callbacks or {})
        self._show_active_fn = show_active_fn
        self._night_mode_active_fn = night_mode_active_fn
        self._replay_active_fn = replay_active_fn

        self.log = logging.getLogger("armory-voice")
        self.lock = threading.RLock()
        self._audio_lock = threading.Lock()
        self._cond = threading.Condition(self.lock)

        self._started = False
        self._stop_event = threading.Event()
        self._worker_threads: list[threading.Thread] = []
        self._utt_queue: _UtterancePriorityQueue = _UtterancePriorityQueue(maxsize=6)
        self._speaker_queue: queue.Queue[tuple[str, Any]] = queue.Queue(maxsize=16)

        self._model: Any = None
        self._model_size_loaded: str = ""
        self._model_device: str = ""
        self._model_loading = False
        self._model_error: str | None = None
        self._fast_model: Any = None
        self._fast_model_loading = False

        models_dir = (root_dir / "models") if root_dir is not None else None
        self._models_dir = models_dir
        self._custom_wake_spotter = wake_spotter is not None
        self._custom_ref_wake_spotter = ref_wake_spotter is not None
        extra_models = tuple(resolve_oww_model_name(w) for w in self.cfg.extra_wake_words)
        self._oww_spotter: Any = (
            wake_spotter
            if wake_spotter is not None
            else OpenWakeWordSpotter(
                models_dir=models_dir,
                model_name=resolve_oww_model_name(self.cfg.wake_word),
                extra_model_names=extra_models,
                threshold=self.cfg.wake_threshold,
            )
        )
        self._ref_oww_spotter: Any = (
            ref_wake_spotter
            if ref_wake_spotter is not None
            else (
                OpenWakeWordSpotter(
                    models_dir=models_dir,
                    model_name=resolve_oww_model_name(self.cfg.wake_word),
                    extra_model_names=extra_models,
                    threshold=self.cfg.ref_veto_threshold,
                    cooldown_sec=0.0,
                )
                if not self._custom_wake_spotter
                else None
            )
        )
        self._last_oww_wake_word: str = self.cfg.wake_word
        self._oww_loading = False
        self._oww_preroll: deque[np.ndarray] = deque(maxlen=48)
        self._oww_awaiting_cmd = False
        self._oww_in_flight_until_ms: int = 0
        self._armed_by_manual_wake = False
        self._ref_veto_lock = threading.Lock()
        self._ref_oww_was_active: bool = False
        self._ref_oww_last_score: float = 0.0
        self._ref_oww_veto_until_mono: float = 0.0
        self._ref_oww_veto_peak: float = 0.0
        self._ref_oww_veto_strong_until_mono: float = 0.0
        self._ref_oww_last_tier2_spike_mono: float = 0.0
        self._ref_oww_last_tier2_peak: float = 0.0
        self._ref_veto_buckets_thr: tuple[float, ...] = (0.10, 0.15, 0.20, 0.35, 0.50)
        self._ref_veto_bucket_last_mono: dict[str, float] = {f"{t:.2f}": 0.0 for t in self._ref_veto_buckets_thr}
        self._ref_veto_tot: dict[str, Any] = self._new_ref_veto_counts()
        self._ref_veto_rollup: dict[str, Any] = self._new_ref_veto_counts()
        self._ref_veto_rollup_last_flush_mono: float = 0.0
        self._song_bank_active_meta: list[dict[str, Any]] = []
        self._song_bank_active_embs: list[np.ndarray] = []
        self._song_bank_pending_meta: list[dict[str, Any]] = []
        self._song_bank_pending_embs: list[np.ndarray] = []
        self._song_bank_mat: np.ndarray = np.zeros((0, 1536), dtype=np.float32)
        self._song_bank_ids: list[str] = []
        self._song_bank_active_idx_map: list[int] = []
        self._ref_emb_ring: deque[tuple[float, np.ndarray, float, float]] = deque(maxlen=45)
        self._ref_song_bank_veto_until_mono: float = 0.0
        self._ref_song_bank_last_sim: float = 0.0
        self._ref_song_bank_last_id: str = ""
        self._pending_wake_ref_snap: dict[str, Any] | None = None
        self._load_ref_song_bank()
        self._rescue_active = False
        self._rescue_chunks: list[np.ndarray] = []
        self._rescue_post_samples = 0
        self._rescue_peak_score = 0.0
        self._rescue_last_mono = 0.0
        self._aec_last_active_mono: float = 0.0
        self._pending_oww_score: float | None = None
        self._pending_oww_aec_active: bool = False
        self._pending_oww_line_in_db: float | None = None
        self._oww_followup_after_lone_wake: bool = False
        self._awaiting_lookup_query_until_ms: int = 0
        self._awaiting_lookup_prefix: str = "look up"
        self._idle_local_grace_until_ms: int = 0
        self._wake_duck_held = False
        self._release_wake_duck_on_play_done = False
        self._speaker_playing = False
        self._wake_duck_release_timer: threading.Timer | None = None
        self._didnt_catch_streak: int = 0
        self._remote_mic_gen: int = 0
        self._remote_silero_vad = SileroStreamingVad()
        # PowerConf (S330) post-AEC rolling ring: 3rd-opinion mic for clicker PTT + shadow log
        self._pc_ring: deque[tuple[float, np.ndarray]] = deque()
        self._pc_ring_samples = 0
        self._pc_ring_lock = threading.Lock()
        self._preduck_lock = threading.Lock()
        self._whisper_gpu_lock = _WHISPER_GPU_LOCK
        self._preduck_asr_fn: Callable[[np.ndarray, str], str] | None = None
        self._vocal = _get_vocal_stripper()
        self._parakeet = _get_parakeet()
        self._cohere_nano = _get_cohere_nano()
        self._arb_pool = concurrent.futures.ThreadPoolExecutor(max_workers=3, thread_name_prefix="armory-arb")
        self._ingest_lock = threading.Lock()
        self._hot_mic_last_mono: float = 0.0
        self._hot_mic_prev_active: bool = False
        self._hot_hpf_sos = butter(2, 110.0, btype="highpass", fs=float(SAMPLE_RATE_16K), output="sos")
        self._hot_hpf_zi = np.zeros((self._hot_hpf_sos.shape[0], 2), dtype=np.float64)

        self._stream: sd.InputStream | None = None
        self._aec_stream: sd.InputStream | None = None
        self._aec: LineInAecProcessor = (
            aec_processor
            if aec_processor is not None
            else LineInAecProcessor(
                enabled=self.cfg.aec_enabled,
                res_over_sub=self.cfg.aec_res_over_sub,
                res_g_min=self.cfg.aec_res_g_min,
            )
        )
        self._stream_sr: int = 48_000
        self._stream_dev_index: int = -1
        self._stream_dev_name: str = ""
        self._stream_host_api: str = ""
        self._stream_opened_mono: float = 0.0
        self._last_mic_cb_mono: float = 0.0
        self._wasapi_probe_misses: int = 0
        self._host_api_diag_logged: bool = False
        self._aec_opened_mono: float = 0.0
        self._aec_last_reopen_mono: float = 0.0
        self._aec_consec_stalls: int = 0
        self._aec_stall_window_mono: float = 0.0
        self._aec_degraded_mono: bool = False
        self._aec_degraded_since_mono: float = 0.0
        self._aec_mono_recovery_attempts: int = 0
        self._local_cmd_pool: concurrent.futures.ThreadPoolExecutor | None = None
        self._wake_duck_pool: concurrent.futures.ThreadPoolExecutor | None = None
        self._detector = UtteranceDetector(
            vad_threshold=self.cfg.vad_threshold,
            min_speech_ms=self.cfg.min_speech_ms,
            end_silence_ms=self.cfg.end_silence_ms,
            max_utterance_sec=self.cfg.max_utterance_sec,
            rms_gate=self.cfg.rms_gate,
        )
        self._aec_vad_detector = UtteranceDetector(
            vad_threshold=self.cfg.aec_vad_threshold,
            min_speech_ms=160,
            end_silence_ms=420,
            max_utterance_sec=4.5,
            rms_gate=0.0025,
        )
        self._last_emitted_norm: str = ""
        self._last_emitted_mono: float = 0.0
        self._event_log_lock = threading.Lock()
        self._event_log_path: Path | None = (root_dir / "logs" / "voice_events.jsonl") if root_dir is not None else None
        cache_dir = (root_dir / "tts_cache") if root_dir is not None else None
        secrets_path = (root_dir / "tts_secrets.json") if root_dir is not None else None
        self._tts = _NeuralTtsSynthesizer(cache_dir=cache_dir, models_dir=models_dir, secrets_path=secrets_path)
        self._winmm_player = _WinMmSpeakerPlayer() if sys.platform == "win32" else None
        self.ab = VoiceAbTracker(root_dir=root_dir)

        self.listening = False
        self.last_error: str | None = None
        self.sse_clients = 0
        self.context_active = False
        self.wallboard_active = False
        self.context_readback = True
        self.context_wake_word = self.cfg.wake_word
        self.bias_phrases: list[str] = []
        self._active_set_weight: float | None = None
        self._active_set_reps: int | None = None
        self._active_set_exercise: str = ""
        self.test_listen_until_mono = 0.0
        self.last_client_seen_mono = 0.0
        self.armed_until_ms = 0
        self._mute_until_mono = 0.0
        self._remote_mic_mute_until_mono = 0.0
        self._last_spoken_text: str = ""
        self._last_spoken_mono: float = 0.0
        self._last_local_meta: dict[str, Any] = {}

        self._enroll_active: bool = False
        self._enroll_phrase: str = ""
        self._enroll_slug: str = ""
        self._enroll_dir: Path | None = None
        self._enroll_target_reps: int = 20
        self._enroll_session_count: int = 0
        self._enroll_last_event: str = ""
        self._enroll_last_file: str = ""
        self._enroll_started_ms: int = 0
        self._enroll_last_capture_mono: float = 0.0
        self._enroll_seq: int = 0
        self._enroll_detector = UtteranceDetector(
            vad_threshold=0.38,
            min_speech_ms=160,
            end_silence_ms=420,
            max_utterance_sec=2.6,
            rms_gate=0.0025,
        )

        self._meter_lock = threading.Lock()
        self._meter_cond = threading.Condition(self._meter_lock)
        self._meter_clients: int = 0
        self._meter_seq: int = 0
        self._meter_last_push_mono: float = 0.0
        self._meter_hann = np.hanning(VAD_FRAME_SAMPLES).astype(np.float32)
        edges_hz = np.geomspace(60.0, 7800.0, 25)
        bin_hz = SAMPLE_RATE_16K / float(VAD_FRAME_SAMPLES)
        self._meter_band_slices: list[tuple[int, int]] = []
        for i in range(24):
            b0 = min(256, max(1, int(round(edges_hz[i] / bin_hz))))
            b1 = min(257, max(b0 + 1, int(round(edges_hz[i + 1] / bin_hz))))
            self._meter_band_slices.append((b0, b1))
        self._meter_snap: dict[str, Any] = {
            "db": -72.0,
            "pk": -72.0,
            "rms": 0.0,
            "vad": 0.0,
            "ws": 0.0,
            "aec": False,
            "erle": 0.0,
            "listening": False,
            "enrolling": False,
            "b": [0] * 24,
        }

        self.seq = 0
        self.event_seq = int(time.time() * 1000)
        self._events: deque[dict[str, Any]] = deque(maxlen=40)
        self.recent_transcripts: deque[dict[str, Any]] = deque(maxlen=MAX_RECENT_TRANSCRIPTS)

    # ---------- lifecycle ----------

    def start(self) -> None:
        with self.lock:
            if self._started:
                return
            self._started = True
            self._stop_event.clear()
            self._wasapi_probe_misses = 0
            self._host_api_diag_logged = False
            if self._local_cmd_pool is None:
                self._local_cmd_pool = concurrent.futures.ThreadPoolExecutor(
                    max_workers=4,
                    thread_name_prefix="armory-voice-cmd",
                )
            if self._wake_duck_pool is None:
                self._wake_duck_pool = concurrent.futures.ThreadPoolExecutor(
                    max_workers=1,
                    thread_name_prefix="armory-voice-wake",
                )
            if self.cfg.enabled:
                self._ensure_model_loading_locked()
            if self._allow_hardware_audio and self.cfg.enabled:
                self._vocal.load_async()        # Kim_Vocal_2 loud-music rescue (background, ~3 s)
                self._parakeet.load_async()     # NVIDIA Parakeet TDT v2 INT8 (CPU, Clicker S1, ~294 ms)
                self._cohere_nano.load_async()  # Cohere Transcribe 2 Nano INT8 (CPU, Hey Jarvis + PC rescue, ~553 ms)
                if self._asr_transcribe_fn is None and self.cfg.model_size != "base.en" and not self._fast_model_loading and self._fast_model is None:
                    self._fast_model_loading = True
                    threading.Thread(target=self._load_fast_model_worker, name="armory-voice-load-fast", daemon=True).start()
            t_cap = threading.Thread(target=self._capture_supervisor_loop, name="armory-voice-cap", daemon=True)
            t_asr = threading.Thread(target=self._asr_worker_loop, name="armory-voice-asr", daemon=True)
            t_spk = threading.Thread(target=self._speaker_worker_loop, name="armory-voice-spk", daemon=True)
            t_cap.start()
            t_asr.start()
            t_spk.start()
            self._worker_threads = [t_cap, t_asr, t_spk]
            if self._allow_hardware_audio and self.cfg.speaker_readback:
                t_pre = threading.Thread(target=self._prewarm_tts_worker, name="armory-voice-ttswarm", daemon=True)
                t_pre.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._flush_ref_veto_rollup(force=True)
        self._cancel_wake_duck_release_timer()
        self._release_wake_duck_sync()
        with self.lock:
            self._cancel_pending_ack_timer_locked()
            for waiter in list(self._pending_remote_cmds.values()):
                ev = waiter.get("event")
                if ev is not None:
                    ev.set()
            self._pending_remote_cmds.clear()
            self._idle_local_grace_until_ms = 0
            self._started = False
            self._cond.notify_all()
        try:
            self._speaker_queue.put_nowait(("stop", None))
        except queue.Full:
            pass
        self.stop_s330_playback()
        self._close_stream()
        self._tts.close()
        for t in self._worker_threads:
            t.join(timeout=1.5)
        self._worker_threads.clear()
        pool = self._local_cmd_pool
        self._local_cmd_pool = None
        if pool is not None:
            pool.shutdown(wait=False, cancel_futures=True)
        wake_pool = self._wake_duck_pool
        self._wake_duck_pool = None
        if wake_pool is not None:
            wake_pool.shutdown(wait=False, cancel_futures=True)

    def stop_s330_playback(self) -> None:
        """Cancel any active PowerConf S330 speaker playback cleanly."""
        if self._winmm_player is not None:
            self._winmm_player.stop()

    def _using_oww_spotter(self) -> bool:
        return bool(
            self.cfg.wake_engine == "openwakeword"
            and self._oww_spotter is not None
            and getattr(self._oww_spotter, "ready", False)
        )

    def _is_night_mode_active(self) -> bool:
        fn = getattr(self, "_night_mode_active_fn", None)
        if callable(fn):
            try:
                return bool(fn())
            except Exception:
                return False
        return False

    def _is_tv_audio_active(self, now_mono: float | None = None, aec_active: bool | None = None) -> bool:
        """Return True while Line-In AEC is active, within `AEC_TV_HANGOVER_SEC` after pause, or in Denon Night Mode."""
        if self._is_night_mode_active():
            return True
        if aec_active is True or bool(getattr(self._aec, "_active", False)):
            return True
        last_mono = float(getattr(self, "_aec_last_active_mono", 0.0) or 0.0)
        if last_mono <= 0.0:
            return False
        cur = time.monotonic() if now_mono is None else float(now_mono)
        return (cur - last_mono) <= AEC_TV_HANGOVER_SEC

    def _effective_oww_threshold(self, *, aec_active: bool = False, now_mono: float | None = None) -> float:
        """Raise idle OWW threshold during TV/music playback while keeping quiet-room and workout thresholds intact."""
        base_thr = float(self.cfg.wake_threshold)
        ctx_active = bool(self.context_active or self.wallboard_active)
        if not ctx_active and self._is_tv_audio_active(now_mono=now_mono, aec_active=aec_active):
            return max(base_thr, IDLE_TV_WAKE_THRESHOLD)
        return base_thr

    def _cancel_wake_duck_release_timer(self) -> None:
        with self.lock:
            t = self._wake_duck_release_timer
            self._wake_duck_release_timer = None
        if t is not None:
            try:
                t.cancel()
            except Exception:
                pass

    def _schedule_wake_duck_release(self, delay_sec: float = 2.2) -> None:
        self._cancel_wake_duck_release_timer()
        with self.lock:
            if not self._wake_duck_held:
                return
            t = threading.Timer(max(0.2, float(delay_sec)), self._release_wake_duck_sync)
            t.daemon = True
            self._wake_duck_release_timer = t
            t.start()

    def _release_wake_duck_sync(self) -> None:
        self._cancel_wake_duck_release_timer()
        with self.lock:
            was_held = self._wake_duck_held
            self._wake_duck_held = False
            self._release_wake_duck_on_play_done = False
            end_fn = self._wake_duck_cbs.get("end")
        if was_held and callable(end_fn):
            try:
                end_fn()
            except Exception as exc:
                self.log.debug("Wake duck release error: %s", exc)

    def _release_wake_duck_async(self) -> None:
        with self.lock:
            if not self._wake_duck_held:
                return
        pool = self._local_cmd_pool
        if pool is not None and not self._stop_event.is_set():
            try:
                pool.submit(self._release_wake_duck_sync)
                return
            except Exception:
                pass
        threading.Thread(target=self._release_wake_duck_sync, name="armory-wake-unduck", daemon=True).start()

    def _extend_wake_duck(self, hold_sec: float = 6.0, *, hold_listen_level: bool | None = None) -> None:
        with self.lock:
            if not self._wake_duck_held:
                return
            ext_fn = self._wake_duck_cbs.get("extend")
        if callable(ext_fn):
            try:
                if hold_listen_level is not None:
                    try:
                        ext_fn(hold_sec, hold_listen_level=hold_listen_level)
                        return
                    except TypeError:
                        pass
                ext_fn(hold_sec)
            except Exception:
                pass

    def reacquire_wake_duck(self, hold_sec: float = 28.0) -> bool:
        """Ensure Denon wake-duck is active before speaking a delayed reply (e.g. Deep Search)."""
        self._cancel_wake_duck_release_timer()
        with self.lock:
            if self._wake_duck_held:
                self._release_wake_duck_on_play_done = False
                already = True
            else:
                already = False
            begin_fn = self._wake_duck_cbs.get("begin")
        if already:
            self._extend_wake_duck(hold_sec, hold_listen_level=False)
            return True
        if not callable(begin_fn):
            return False
        ducked = False
        try:
            try:
                res = begin_fn(max_hold_sec=float(hold_sec))
            except TypeError:
                res = begin_fn()
            if isinstance(res, dict):
                ducked = bool(res.get("ducked"))
            else:
                ducked = bool(res)
        except Exception as exc:
            self.log.debug("Wake duck reacquire error: %s", exc)
        if ducked:
            with self.lock:
                self._wake_duck_held = True
                self._release_wake_duck_on_play_done = False
            self._extend_wake_duck(hold_sec, hold_listen_level=False)
        return ducked

    def _is_show_active(self) -> bool:
        fn = self._show_active_fn
        if callable(fn):
            try:
                return bool(fn())
            except Exception:
                return False
        return False

    def _is_replay_active(self) -> bool:
        fn = getattr(self, "_replay_active_fn", None)
        if callable(fn):
            try:
                return bool(fn())
            except Exception:
                return False
        return False

    def _on_oww_wake_detected(self, score: float, threshold: float | None = None, triggered_wake: str | None = None) -> None:
        """Triggered off audio-callback thread the instant openWakeWord spots wake phrase."""
        # Never duck Denon, chime, or arm the phone pill while a live Show Director show is playing
        # (prevents shows saying "Welcome to The Armory" from self-triggering and ducking their own music!).
        if self._is_show_active():
            self.log.debug("Wake word suppressed during active show (score=%.3f)", score)
            return

        aec_st = self._aec.status_dict() if self._aec is not None else {}
        line_in_db = float(aec_st.get("lineInDb", -99.0) or -99.0)
        with self.lock:
            wake = re.sub(r"\s+", " ", str(triggered_wake or "").strip().lower()) or self._effective_wake_word_locked()

        if (
            self.cfg.preduck_asr_enabled
            and line_in_db > float(self.cfg.preduck_asr_min_ref_db)
            and float(score) < float(self.cfg.preduck_asr_ceiling)
        ):
            passed, pre_txt, pre_ms = self._verify_preduck_wake_asr(wake)
            if passed is False:
                self._bump_ref_veto_stat("preduckRejected", 1)
                self.log.info(
                    "Wake word borderline over music rejected by pre-duck ASR (%s score=%.3f, lineIn=%.1f dB, %.0f ms, heard=%r) -> skipping duck",
                    wake,
                    score,
                    line_in_db,
                    pre_ms,
                    pre_txt,
                )
                self._log_voice_event(
                    "wake_tier1",
                    {
                        "wakeWord": wake,
                        "score": round(float(score), 3),
                        "threshold": round(float(threshold if threshold is not None else self.cfg.wake_threshold), 3),
                        "ducked": False,
                        "vetoed": True,
                        "reason": "preduck_asr_reject",
                        "preduckText": str(pre_txt or ""),
                        "preduckMs": round(float(pre_ms), 1),
                        "dropDb": 0.0,
                        "fromDb": None,
                        "toDb": None,
                    },
                )
                return
            if passed is True:
                self._bump_ref_veto_stat("preduckAllowed", 1)
                self.log.info(
                    "Wake word borderline over music confirmed by pre-duck ASR (%s score=%.3f, %.0f ms, heard=%r) -> ducking",
                    wake,
                    score,
                    pre_ms,
                    pre_txt,
                )
            elif line_in_db > -45.0 and float(score) < 0.50:
                self.log.info(
                    "Wake word borderline over loud music (%s score=%.3f, lineIn=%.1f dB) -> verifying silently without duck",
                    wake,
                    score,
                    line_in_db,
                )
                self._log_voice_event(
                    "wake_tier1",
                    {
                        "wakeWord": wake,
                        "score": round(float(score), 3),
                        "threshold": round(float(threshold if threshold is not None else self.cfg.wake_threshold), 3),
                        "ducked": False,
                        "dropDb": 0.0,
                        "fromDb": None,
                        "toDb": None,
                        "reason": "borderline_music_silent_verify",
                    },
                )
                return
        elif line_in_db > -45.0 and float(score) < 0.50:
            self.log.info(
                "Wake word borderline over loud music (%s score=%.3f, lineIn=%.1f dB) -> verifying silently without duck",
                wake,
                score,
                line_in_db,
            )
            self._log_voice_event(
                "wake_tier1",
                {
                    "wakeWord": wake,
                    "score": round(float(score), 3),
                    "threshold": round(float(threshold if threshold is not None else self.cfg.wake_threshold), 3),
                    "ducked": False,
                    "dropDb": 0.0,
                    "fromDb": None,
                    "toDb": None,
                    "reason": "borderline_music_silent_verify",
                },
            )
            return

        # Immediately flash the Pixel & Wallboard pill TEAL (armed) via SSE before Denon HTTP completes!
        now_ms = int(time.time() * 1000)
        with self.lock:
            if self.sse_clients > 0:
                arm_text = format_wake_display(wake)
                self.event_seq += 1
                ev_id = self.event_seq
                evt = {
                    "type": "transcript",
                    "id": ev_id,
                    "tsMs": now_ms,
                    "transcript": arm_text,
                    "candidates": [arm_text],
                    "wakeWord": wake,
                }
                self._events.append(evt)
                self.seq += 1
                self._cond.notify_all()

        self._cancel_wake_duck_release_timer()
        ducked = False
        duck_info: dict[str, Any] = {}
        begin_fn = self._wake_duck_cbs.get("begin")
        if callable(begin_fn):
            try:
                res = begin_fn()
                if isinstance(res, dict):
                    duck_info = res
                    ducked = bool(res.get("ducked"))
            except Exception as exc:
                self.log.debug("Wake duck begin error: %s", exc)
        with self.lock:
            self._wake_duck_held = ducked
            self._release_wake_duck_on_play_done = False
            self._bump_status_locked()
        if ducked:
            self.log.info(
                "Wake word detected (%s score=%.3f) -> Denon duck %.1f dB (%.1f -> %.1f dB)",
                wake,
                score,
                float(duck_info.get("dropDb") or 0.0),
                float(duck_info.get("fromDb") or 0.0),
                float(duck_info.get("toDb") or 0.0),
            )
        else:
            self.log.info(
                "Wake word detected (%s score=%.3f) -> Denon not ducked (%s); ready chime",
                wake,
                score,
                duck_info.get("reason", "off"),
            )
            if self.cfg.speaker_readback and self.context_readback:
                self.play_ready_chime()
        self._log_voice_event(
            "wake_tier1",
            {
                "wakeWord": wake,
                "score": round(float(score), 3),
                "threshold": round(float(threshold if threshold is not None else self.cfg.wake_threshold), 3),
                "ducked": bool(ducked),
                "dropDb": round(float(duck_info.get("dropDb") or 0.0), 1),
                "fromDb": duck_info.get("fromDb"),
                "toDb": duck_info.get("toDb"),
                "reason": str(duck_info.get("reason") or ""),
            },
        )

    def _log_voice_event(self, kind: str, payload: dict[str, Any]) -> None:
        """Append one structured telemetry JSON line to `logs/voice_events.jsonl` for overnight audits."""
        path = self._event_log_path
        if path is None:
            return
        try:
            aec_st = self._aec.status_dict() if self._aec is not None else {}
            row = {
                **payload,
                "tsMs": int(time.time() * 1000),
                "kind": str(kind),
                "aecActive": bool(aec_st.get("active", False)),
                "erleDb": float(aec_st.get("erleDb", 0.0) or 0.0),
                "lineInDb": float(aec_st.get("lineInDb", -99.0) or -99.0),
            }
            line = json.dumps(row, separators=(",", ":")) + "\n"
            with self._event_log_lock:
                path.parent.mkdir(parents=True, exist_ok=True)
                if path.is_file() and path.stat().st_size > 10 * 1024 * 1024:
                    bak = path.with_suffix(".jsonl.1")
                    try:
                        bak.unlink(missing_ok=True)
                        path.replace(bak)
                    except OSError:
                        pass
                with path.open("a", encoding="utf-8") as fh:
                    fh.write(line)
        except Exception:
            pass

    def update_config(self, raw: dict[str, Any]) -> RoomVoiceConfig:
        with self.lock:
            merged = {**self.cfg.to_dict(), **(raw or {})}
            next_cfg = RoomVoiceConfig.from_dict(merged)
            dev_changed = next_cfg.device_match != self.cfg.device_match
            aec_changed = (
                next_cfg.aec_enabled != self.cfg.aec_enabled
                or next_cfg.aec_device_match != self.cfg.aec_device_match
            )
            model_changed = next_cfg.model_size != self.cfg.model_size
            tts_changed = next_cfg.tts_voice != self.cfg.tts_voice
            wake_changed = (
                next_cfg.wake_word != self.cfg.wake_word
                or next_cfg.extra_wake_words != self.cfg.extra_wake_words
                or next_cfg.wake_engine != self.cfg.wake_engine
            )
            self.cfg = next_cfg
            self._aec.enabled = bool(next_cfg.aec_enabled)
            if hasattr(self._aec, "_res_over_sub"):
                self._aec._res_over_sub = float(next_cfg.aec_res_over_sub)
            if hasattr(self._aec, "_res_g_min"):
                self._aec._res_g_min = float(next_cfg.aec_res_g_min)
            self._aec_vad_detector.vad_threshold = float(next_cfg.aec_vad_threshold)
            self.context_wake_word = next_cfg.wake_word
            self._detector.configure(next_cfg)
            extra_models = tuple(resolve_oww_model_name(w) for w in next_cfg.extra_wake_words)
            if wake_changed and not self._custom_wake_spotter:
                self._oww_spotter = OpenWakeWordSpotter(
                    models_dir=self._models_dir,
                    model_name=resolve_oww_model_name(next_cfg.wake_word),
                    extra_model_names=extra_models,
                    threshold=next_cfg.wake_threshold,
                )
                self._oww_loading = False
            elif self._oww_spotter is not None and hasattr(self._oww_spotter, "threshold"):
                self._oww_spotter.threshold = next_cfg.wake_threshold
            if wake_changed and not self._custom_ref_wake_spotter and not self._custom_wake_spotter:
                self._ref_oww_spotter = OpenWakeWordSpotter(
                    models_dir=self._models_dir,
                    model_name=resolve_oww_model_name(next_cfg.wake_word),
                    extra_model_names=extra_models,
                    threshold=next_cfg.ref_veto_threshold,
                    cooldown_sec=0.0,
                )
                self._oww_loading = False
            elif self._ref_oww_spotter is not None and hasattr(self._ref_oww_spotter, "threshold"):
                self._ref_oww_spotter.threshold = next_cfg.ref_veto_threshold
            if dev_changed:
                self._wasapi_probe_misses = 0
                self._host_api_diag_logged = False
                with self._ref_veto_lock:
                    self._rebuild_song_bank_matrix_locked()
            if model_changed:
                self._model = None
                self._model_size_loaded = ""
                self._model_device = ""
            if self._started and next_cfg.enabled:
                self._ensure_model_loading_locked()
            if (
                tts_changed
                and self._started
                and self._allow_hardware_audio
                and next_cfg.speaker_readback
            ):
                threading.Thread(target=self._prewarm_tts_worker, name="armory-voice-ttswarm", daemon=True).start()
            self._bump_status_locked()
        if dev_changed or aec_changed or not next_cfg.enabled:
            self._close_stream()
        return next_cfg

    def _ensure_model_loading_locked(self) -> None:
        need_main_oww = (
            self._oww_spotter is not None
            and not getattr(self._oww_spotter, "ready", False)
        )
        need_ref_oww = (
            self.cfg.ref_veto_enabled
            and self._ref_oww_spotter is not None
            and not getattr(self._ref_oww_spotter, "ready", False)
        )
        if self.cfg.wake_engine == "openwakeword" and (need_main_oww or need_ref_oww) and not self._oww_loading:
            self._oww_loading = True
            threading.Thread(target=self._load_oww_worker, name="armory-voice-load-oww", daemon=True).start()
        if self._asr_transcribe_fn is not None:
            return
        want_size = self.cfg.model_size
        if (self._model is not None and self._model_size_loaded == want_size) or self._model_loading:
            return
        self._model_loading = True
        self._model_error = None
        threading.Thread(
            target=self._load_model_worker,
            args=(want_size,),
            name=f"armory-voice-load-{want_size}",
            daemon=True,
        ).start()

    def _load_oww_worker(self) -> None:
        try:
            t0 = time.perf_counter()
            ok = bool(self._oww_spotter.load()) if self._oww_spotter is not None else False
            ref_ok = False
            if self.cfg.ref_veto_enabled and self._ref_oww_spotter is not None:
                try:
                    ref_ok = bool(self._ref_oww_spotter.load())
                except Exception as ref_exc:
                    ref_ok = False
                    self.log.warning("Line-In ref openWakeWord load error (failing open): %s", ref_exc)
            dt = (time.perf_counter() - t0) * 1000.0
            with self.lock:
                self._oww_loading = False
                self._bump_status_locked()
            if ok:
                self.log.info(
                    "Loaded openWakeWord ONNX (%s, thr=%.2f, refVeto=%s) in %.0fms",
                    getattr(self._oww_spotter, "model_name", "hey_jarvis"),
                    float(getattr(self._oww_spotter, "threshold", 0.38)),
                    ("ready" if ref_ok else "off"),
                    dt,
                )
            else:
                self.log.warning("openWakeWord unavailable (falling back to Whisper wake): %s", getattr(self._oww_spotter, "load_error", "unknown"))
        except Exception as exc:
            with self.lock:
                self._oww_loading = False
            self.log.warning("openWakeWord load error: %s", exc)

    def _load_model_worker(self, model_size: str) -> None:
        try:
            t0 = time.perf_counter()
            model, asr_dev = _load_whisper_model(model_size)
            dt = time.perf_counter() - t0
            with self.lock:
                if self.cfg.model_size == model_size:
                    self._model = model
                    self._model_size_loaded = model_size
                    self._model_device = asr_dev
                    self._model_loading = False
                    self._model_error = None
                    self._bump_status_locked()
            self.log.info("Loaded faster-whisper %s (%s) in %.2fs", model_size, asr_dev, dt)
        except Exception as exc:
            with self.lock:
                self._model_loading = False
                self._model_error = str(exc)
                self._bump_status_locked()
            self.log.warning("Failed loading faster-whisper %s: %s", model_size, exc)

    def _load_fast_model_worker(self) -> None:
        try:
            t0 = time.perf_counter()
            mdl, dev = _load_whisper_model("base.en")
            with self.lock:
                self._fast_model = mdl
                self._fast_model_loading = False
            self.log.info("Loaded fast Dual-Brain companion base.en (%s) in %.2fs", dev, time.perf_counter() - t0)
        except Exception as exc:  # noqa: BLE001
            with self.lock:
                self._fast_model_loading = False
            self.log.debug("Fast base.en unavailable (using %s solo): %s", self.cfg.model_size, exc)

    # ---------- context & control ----------

    def should_capture_now(self, now_mono: float | None = None) -> bool:
        now = time.monotonic() if now_mono is None else now_mono
        with self.lock:
            if self._enroll_active:
                return True
            if not self.cfg.enabled:
                return False
            if self.cfg.listen_mode == "always":
                return True
            if now < self.test_listen_until_mono:
                return True
            if self.sse_clients > 0 or self.context_active or self.wallboard_active:
                return True
            if self.last_client_seen_mono > 0 and (now - self.last_client_seen_mono) < 12.0:
                return True
            return False

    def set_context(
        self,
        *,
        active: bool | None = None,
        wake_word: str | None = None,
        bias_phrases: Sequence[str] | None = None,
        readback: bool | None = None,
        active_set: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self.lock:
            if active is not None:
                self.context_active = bool(active)
                if active:
                    self.last_client_seen_mono = time.monotonic()
            if wake_word is not None and str(wake_word).strip():
                clean_client_wake = str(wake_word).strip().lower()
                if self.cfg.wake_engine != "openwakeword":
                    self.context_wake_word = clean_client_wake
            if bias_phrases is not None:
                self.bias_phrases = [str(x).strip() for x in bias_phrases if str(x).strip()][:80]
            if isinstance(active_set, dict):
                raw_w = active_set.get("weight")
                raw_r = active_set.get("reps")
                raw_ex = str(active_set.get("exercise") or "").strip()
                try:
                    self._active_set_weight = float(raw_w) if raw_w is not None and float(raw_w) > 0 else None
                except (TypeError, ValueError):
                    self._active_set_weight = None
                try:
                    self._active_set_reps = int(raw_r) if raw_r is not None and int(raw_r) > 0 else None
                except (TypeError, ValueError):
                    self._active_set_reps = None
                self._active_set_exercise = raw_ex
                if raw_ex and raw_ex.lower() not in {x.lower() for x in self.bias_phrases}:
                    self.bias_phrases = [raw_ex, *self.bias_phrases][:80]
            elif active is False:
                self._active_set_weight = None
                self._active_set_reps = None
                self._active_set_exercise = ""
            if readback is not None:
                self.context_readback = bool(readback)
            self._bump_status_locked()
            res_st = self.status_dict()
        if active is not None:
            self._log_voice_event(
                "context",
                {"active": bool(self.context_active), "wallboardActive": bool(self.wallboard_active)},
            )
        return res_st

    def set_wallboard_active(self, active: bool) -> None:
        with self.lock:
            if self.wallboard_active == bool(active):
                return
            self.wallboard_active = bool(active)
            if active:
                self.last_client_seen_mono = time.monotonic()
            self._bump_status_locked()

    def _expire_stale_context_if_needed(self, now_mono: float | None = None) -> bool:
        """Auto-clear orphaned context_active if no SSE client or wallboard has been seen for STALE_CONTEXT_TIMEOUT_SEC."""
        now_m = time.monotonic() if now_mono is None else float(now_mono)
        expired = False
        wb_active = False
        with self.lock:
            if (
                self.context_active
                and self.sse_clients <= 0
                and not self.wallboard_active
                and self.last_client_seen_mono > 0.0
                and (now_m - self.last_client_seen_mono) >= STALE_CONTEXT_TIMEOUT_SEC
            ):
                self.context_active = False
                wb_active = bool(self.wallboard_active)
                self._bump_status_locked()
                expired = True
        if expired:
            self._log_voice_event(
                "context",
                {"active": False, "wallboardActive": wb_active, "reason": "stale_client_timeout"},
            )
            self.log.info("Cleared stale voice context_active after %.0fs idle disconnect", STALE_CONTEXT_TIMEOUT_SEC)
        return expired

    def start_test_listen(self, seconds: float = 60.0) -> dict[str, Any]:
        with self.lock:
            sec = max(0.0, min(600.0, float(seconds)))
            self.test_listen_until_mono = time.monotonic() + sec if sec > 0 else 0.0
            if sec > 0 and self._started:
                self._ensure_model_loading_locked()
            self._bump_status_locked()
            return self.status_dict()

    def trigger_manual_wake(
        self, *, source: str = "armoryclicker", arm_window_ms: int = 7_500, chime: bool = True
    ) -> dict[str, Any]:
        """Arm the S330 mic & duck Denon immediately on hardware trigger (zero wake word required)."""
        now_ms = int(time.time() * 1000)
        win_ms = max(3_000, int(arm_window_ms))
        with self.lock:
            self._rescue_active = False
            self._rescue_chunks.clear()
            self._rescue_post_samples = 0
            self._didnt_catch_streak = 0
            self._mute_until_mono = 0.0
            self._remote_mic_mute_until_mono = 0.0
            self._detector.reset()
            self._aec_vad_detector.reset()
            self.armed_until_ms = now_ms + win_ms
            self._oww_awaiting_cmd = True
            self._armed_by_manual_wake = True
            self._last_manual_wake_mono = time.monotonic()
            self._pending_wake_ref_snap = None
            if self._started:
                self._ensure_model_loading_locked()
            self._bump_status_locked()
            armed_until = self.armed_until_ms
            if self.sse_clients > 0:
                wake = self._effective_wake_word_locked()
                arm_text = format_wake_display(wake)
                self.event_seq += 1
                self._events.append({
                    "type": "transcript",
                    "id": self.event_seq,
                    "tsMs": now_ms,
                    "transcript": arm_text,
                    "candidates": [arm_text],
                    "wakeWord": wake,
                    "silentArm": True,
                })
                self.seq += 1
                self._cond.notify_all()

        self._cancel_wake_duck_release_timer()
        ducked = False
        duck_info: dict[str, Any] = {}
        begin_fn = self._wake_duck_cbs.get("begin")
        if callable(begin_fn):
            try:
                res = begin_fn()
                if isinstance(res, dict):
                    duck_info = res
                    ducked = bool(res.get("ducked"))
            except Exception as exc:
                self.log.debug("Manual wake duck begin error: %s", exc)
        with self.lock:
            if ducked:
                self._wake_duck_held = True
                self._release_wake_duck_on_play_done = False
            self._bump_status_locked()
        if ducked:
            self.log.info(
                "Manual wake (%s) -> Denon duck %.1f dB (%.1f -> %.1f dB)",
                str(source or "armoryclicker"),
                float(duck_info.get("dropDb") or 0.0),
                float(duck_info.get("fromDb") or 0.0),
                float(duck_info.get("toDb") or 0.0),
            )
        if chime:
            self.play_ready_chime()
        self._log_voice_event(
            "manual_wake",
            {
                "source": str(source or "armoryclicker"),
                "armWindowMs": win_ms,
                "ducked": bool(ducked),
                "dropDb": round(float(duck_info.get("dropDb") or 0.0), 1),
                "fromDb": duck_info.get("fromDb"),
                "toDb": duck_info.get("toDb"),
                "reason": str(duck_info.get("reason") or ""),
            },
        )
        return {"ok": True, "armedUntilMs": armed_until, "ducked": bool(ducked), "source": source}

    def _save_remote_mic_debug_clip(
        self,
        audio16: np.ndarray,
        meta: dict[str, Any],
        *,
        stereo_audio16: np.ndarray | None = None,
        pc_audio: np.ndarray | None = None,
    ) -> None:
        """Persist up to 80 recent raw ArmoryClicker WAV+JSON clips (mono or shadow-stereo) for offline inspection."""
        if self._root_dir is None or audio16.size == 0:
            return
        try:
            clip_dir = Path(self._root_dir) / "clicker_clips"
            clip_dir.mkdir(parents=True, exist_ok=True)
            ts_ms = int(meta.get("tsMs") or (time.time() * 1000))
            reason_slug = re.sub(r"[^a-z0-9_]+", "_", str(meta.get("stop_reason") or "clip").lower()).strip("_") or "clip"
            stem = f"{ts_ms}_{reason_slug}"
            wav_path = clip_dir / f"{stem}.wav"
            json_path = clip_dir / f"{stem}.json"
            use_stereo = (
                stereo_audio16 is not None
                and isinstance(stereo_audio16, np.ndarray)
                and stereo_audio16.ndim == 2
                and stereo_audio16.shape[1] == 2
                and stereo_audio16.shape[0] > 0
            )
            wav_bytes = encode_pcm16_wav_bytes(
                stereo_audio16 if use_stereo else audio16,
                sr=SAMPLE_RATE_16K,
            )
            wav_path.write_bytes(wav_bytes)
            payload = {
                "tsMs": ts_ms,
                "source": str(meta.get("source") or "armoryclicker"),
                "channels": 2 if use_stereo else 1,
                "duration_sec": meta.get("duration_sec"),
                "speech_sec": meta.get("speech_sec"),
                "floor_db": meta.get("floor_db"),
                "peak_db": meta.get("peak_db"),
                "stop_reason": meta.get("stop_reason"),
                "transcript": str(meta.get("transcript") or ""),
                "latency_ms": meta.get("latency_ms"),
                "mk2_nlms_rescued": bool(meta.get("mk2_nlms_rescued")),
                "mk1_raw_text": meta.get("mk1_raw_text"),
                "nlms_noise_gain_db": meta.get("nlms_noise_gain_db"),
                "arb_stage": meta.get("arb_stage"),
                "arb_reason": meta.get("arb_reason"),
                "arb_trace": meta.get("arb_trace"),
            }
            payload = {k: v for k, v in payload.items() if v is not None and v is not False}
            json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            if pc_audio is not None and getattr(pc_audio, "size", 0) > 1600:
                (clip_dir / f"{stem}_pc.wav").write_bytes(encode_pcm16_wav_bytes(pc_audio, sr=SAMPLE_RATE_16K))

            wavs = sorted((p for p in clip_dir.glob("*.wav") if not p.name.endswith("_pc.wav")), key=lambda p: p.name)
            while len(wavs) > 80:
                old = wavs.pop(0)
                old.unlink(missing_ok=True)
                old.with_suffix(".json").unlink(missing_ok=True)
                (old.parent / f"{old.stem}_pc.wav").unlink(missing_ok=True)
        except Exception as exc:
            self.log.debug("Failed saving clicker debug clip: %s", exc)

    @staticmethod
    def _new_ref_veto_counts() -> dict[str, Any]:
        return {
            "activeSec": 0.0,
            "blockedSec": 0.0,
            "episodes": 0,
            "buckets": {"0.10": 0, "0.15": 0, "0.20": 0, "0.35": 0, "0.50": 0},
            "vetoedWakes": 0,
            "allowedWakes": 0,
            "tier2RescuesDuringVeto": 0,
            "tier2TvDrops": 0,
            "songBankVetoed": 0,
            "songBankLearned": 0,
            "songBankPendingAdded": 0,
            "preduckRejected": 0,
            "preduckAllowed": 0,
        }

    def _active_mic_profile(self) -> str:
        return re.sub(r"\s+", " ", str(self.cfg.device_match or "default").strip()) or "default"

    def _rebuild_song_bank_matrix_locked(self) -> None:
        prof_l = self._active_mic_profile().lower()
        rows: list[np.ndarray] = []
        ids: list[str] = []
        idx_map: list[int] = []
        for idx, (meta, emb) in enumerate(zip(self._song_bank_active_meta, self._song_bank_active_embs)):
            m_prof = re.sub(r"\s+", " ", str(meta.get("micProfile") or "default").strip()).lower()
            if m_prof != prof_l:
                continue
            arr = np.asarray(emb, dtype=np.float32).reshape(-1)
            if arr.size != 1536:
                continue
            rows.append(arr)
            ids.append(str(meta.get("id") or f"sb_{idx}"))
            idx_map.append(idx)
        self._song_bank_mat = np.stack(rows, axis=0).astype(np.float32) if rows else np.zeros((0, 1536), dtype=np.float32)
        self._song_bank_ids = ids
        self._song_bank_active_idx_map = idx_map

    def _load_ref_song_bank(self) -> None:
        if self._root_dir is None:
            return
        meta_p = Path(self._root_dir) / "ref_song_bank_meta.json"
        npz_p = Path(self._root_dir) / "ref_song_bank.npz"
        if not (meta_p.is_file() and npz_p.is_file()):
            return
        try:
            meta_obj = json.loads(meta_p.read_text(encoding="utf-8"))
            act_meta = list(meta_obj.get("active") or [])
            pend_meta = list(meta_obj.get("pending") or [])
            with np.load(npz_p, allow_pickle=False) as data:
                act_arr = np.asarray(data["active_embs"], dtype=np.float32) if "active_embs" in data else np.zeros((0, 1536), dtype=np.float32)
                pend_arr = np.asarray(data["pending_embs"], dtype=np.float32) if "pending_embs" in data else np.zeros((0, 1536), dtype=np.float32)
            with self._ref_veto_lock:
                self._song_bank_active_meta = act_meta[: len(act_arr)]
                self._song_bank_active_embs = [act_arr[i].copy() for i in range(len(self._song_bank_active_meta))]
                self._song_bank_pending_meta = pend_meta[: len(pend_arr)]
                self._song_bank_pending_embs = [pend_arr[i].copy() for i in range(len(self._song_bank_pending_meta))]
                self._rebuild_song_bank_matrix_locked()
        except Exception as exc:
            self.log.warning("Failed loading Line-In song bank (%s): %s", meta_p, exc)

    def _save_ref_song_bank_locked(self) -> None:
        if self._root_dir is None:
            return
        root = Path(self._root_dir)
        root.mkdir(parents=True, exist_ok=True)
        meta_p = root / "ref_song_bank_meta.json"
        npz_p = root / "ref_song_bank.npz"
        tmp_meta = root / "ref_song_bank_meta.json.tmp"
        tmp_npz = root / "ref_song_bank.npz.tmp"
        act_mat = (
            np.stack(self._song_bank_active_embs, axis=0).astype(np.float32)
            if self._song_bank_active_embs
            else np.zeros((0, 1536), dtype=np.float32)
        )
        pend_mat = (
            np.stack(self._song_bank_pending_embs, axis=0).astype(np.float32)
            if self._song_bank_pending_embs
            else np.zeros((0, 1536), dtype=np.float32)
        )
        meta_payload = {"active": self._song_bank_active_meta, "pending": self._song_bank_pending_meta}
        try:
            with open(tmp_npz, "wb") as fh:
                np.savez(fh, active_embs=act_mat, pending_embs=pend_mat)
            os.replace(tmp_npz, npz_p)
            tmp_meta.write_text(json.dumps(meta_payload, indent=2), encoding="utf-8")
            os.replace(tmp_meta, meta_p)
        except Exception as exc:
            self.log.debug("Failed saving Line-In song bank: %s", exc)

    def purge_ref_song_bank(self, *, all_profiles: bool = False) -> dict[str, Any]:
        """Clear saved Line-In repeat-song fingerprints for current micProfile (or all profiles)."""
        prof = self._active_mic_profile()
        prof_l = prof.lower()
        with self._ref_veto_lock:
            before_act = len(self._song_bank_active_meta)
            before_pend = len(self._song_bank_pending_meta)
            if all_profiles:
                self._song_bank_active_meta.clear()
                self._song_bank_active_embs.clear()
                self._song_bank_pending_meta.clear()
                self._song_bank_pending_embs.clear()
            else:
                keep_act = [
                    (m, e)
                    for m, e in zip(self._song_bank_active_meta, self._song_bank_active_embs)
                    if re.sub(r"\s+", " ", str(m.get("micProfile") or "default").strip()).lower() != prof_l
                ]
                keep_pend = [
                    (m, e)
                    for m, e in zip(self._song_bank_pending_meta, self._song_bank_pending_embs)
                    if re.sub(r"\s+", " ", str(m.get("micProfile") or "default").strip()).lower() != prof_l
                ]
                self._song_bank_active_meta = [m for m, _ in keep_act]
                self._song_bank_active_embs = [e for _, e in keep_act]
                self._song_bank_pending_meta = [m for m, _ in keep_pend]
                self._song_bank_pending_embs = [e for _, e in keep_pend]
            self._rebuild_song_bank_matrix_locked()
            self._save_ref_song_bank_locked()
            after_act = len(self._song_bank_active_meta)
            after_pend = len(self._song_bank_pending_meta)
        return {
            "ok": True,
            "allProfiles": bool(all_profiles),
            "micProfile": prof,
            "removedActive": before_act - after_act,
            "removedPending": before_pend - after_pend,
            "remainingActive": after_act,
            "remainingPending": after_pend,
        }

    def _maybe_learn_false_duck_song(
        self,
        snap: dict[str, Any] | None,
        *,
        transcript: str = "",
        reason: str = "",
    ) -> str:
        """Strict 2-strike auto-learn on verified music false ducks using clean Line-In audio only."""
        if not self.cfg.ref_song_bank_enabled or not isinstance(snap, dict):
            return "disabled_or_none"
        emb_raw = snap.get("emb")
        if emb_raw is None:
            return "no_emb"
        emb = np.asarray(emb_raw, dtype=np.float32).reshape(-1)
        if emb.size != 1536:
            return "bad_emb"
        norm = float(np.linalg.norm(emb))
        if norm < 1e-6 or not math.isfinite(norm):
            return "zero_emb"
        emb = (emb / norm).astype(np.float32, copy=False)

        line_in_db = float(snap.get("lineInDb") if snap.get("lineInDb") is not None else -99.0)
        if line_in_db <= -48.0:
            return "quiet_linein"
        with self.lock:
            if (time.monotonic() - float(self._last_manual_wake_mono or 0.0)) < 5.0:
                return "near_manual_wake"
            wake = self._effective_wake_word_locked()
            all_wakes = (wake, *self.cfg.extra_wake_words)

        tr_clean = str(transcript or "").strip()
        if tr_clean:
            if matches_any_wake_word(tr_clean, all_wakes):
                return "human_wake_detected"
            tr_l = tr_clean.lower()
            core_tokens = [tok for w in all_wakes for tok in re.findall(r"[a-z]+", w.lower()) if tok != "hey"]
            if "jarvis" in tr_l or any(tok in tr_l for tok in core_tokens):
                return "human_wake_token"

        mic_score = float(snap.get("micScore") or 0.0)
        ref_oww_score = float(snap.get("refOwwScore") or 0.0)
        mic_prof = re.sub(r"\s+", " ", str(snap.get("micProfile") or self._active_mic_profile()).strip()) or "default"
        prof_l = mic_prof.lower()
        now_ms = int(snap.get("tsMs") or (time.time() * 1000))
        sim_thr = float(self.cfg.ref_song_bank_threshold)

        with self._ref_veto_lock:
            # 1) Already represented in active bank for this micProfile?
            best_act_i = -1
            best_act_sim = -1.0
            for idx, (m, e) in enumerate(zip(self._song_bank_active_meta, self._song_bank_active_embs)):
                if re.sub(r"\s+", " ", str(m.get("micProfile") or "default").strip()).lower() != prof_l:
                    continue
                s = float(np.dot(e, emb))
                if s > best_act_sim:
                    best_act_sim = s
                    best_act_i = idx
            if best_act_i >= 0 and best_act_sim >= sim_thr:
                m = self._song_bank_active_meta[best_act_i]
                m["strikes"] = int(m.get("strikes") or 1) + 1
                m["lastHitMs"] = now_ms
                self._save_ref_song_bank_locked()
                entry_id = str(m.get("id") or "")
                status = "dedup_active"
            else:
                # 2) Strict 2-strike: every false duck enters pending on strike 1 -> promotes to active on strike 2
                best_pend_i = -1
                best_pend_sim = -1.0
                for idx, (m, e) in enumerate(zip(self._song_bank_pending_meta, self._song_bank_pending_embs)):
                    if re.sub(r"\s+", " ", str(m.get("micProfile") or "default").strip()).lower() != prof_l:
                        continue
                    s = float(np.dot(e, emb))
                    if s > best_pend_sim:
                        best_pend_sim = s
                        best_pend_i = idx
                if best_pend_i >= 0 and best_pend_sim >= 0.92:
                    pm = self._song_bank_pending_meta.pop(best_pend_i)
                    self._song_bank_pending_embs.pop(best_pend_i)
                    entry_id = str(pm.get("id") or f"sb_{now_ms}")
                    pm["strikes"] = int(pm.get("strikes") or 1) + 1
                    pm["promotedAtMs"] = now_ms
                    pm["micScore"] = round(mic_score, 3)
                    pm["lineInDb"] = round(line_in_db, 1)
                    pm["reason"] = f"2strike:{reason or 'false_duck'}"
                    self._song_bank_active_meta.append(pm)
                    self._song_bank_active_embs.append(emb.copy())
                    self._rebuild_song_bank_matrix_locked()
                    self._save_ref_song_bank_locked()
                    self._ref_veto_tot["songBankLearned"] += 1
                    self._ref_veto_rollup["songBankLearned"] += 1
                    status = "promoted_2strike"
                else:
                    entry_id = f"sb_{now_ms}"
                    pm = {
                        "id": entry_id,
                        "tsMs": now_ms,
                        "micProfile": mic_prof,
                        "micScore": round(mic_score, 3),
                        "refOwwScore": round(ref_oww_score, 3),
                        "lineInDb": round(line_in_db, 1),
                        "strikes": 1,
                        "hits": 0,
                        "lastHitMs": 0,
                        "reason": str(reason or "pending_2strike"),
                    }
                    self._song_bank_pending_meta.append(pm)
                    self._song_bank_pending_embs.append(emb.copy())
                    self._save_ref_song_bank_locked()
                    self._ref_veto_tot["songBankPendingAdded"] += 1
                    self._ref_veto_rollup["songBankPendingAdded"] += 1
                    status = "pending_1strike"

        self._log_voice_event(
            "ref_song_bank_learn",
            {
                "status": status,
                "id": entry_id,
                "micProfile": mic_prof,
                "micScore": round(mic_score, 3),
                "refOwwScore": round(ref_oww_score, 3),
                "lineInDb": round(line_in_db, 1),
                "learnReason": str(reason or ""),
            },
        )
        return status

    def _bump_ref_veto_stat(self, key: str, delta: int | float = 1) -> None:
        with self._ref_veto_lock:
            self._ref_veto_tot[key] = self._ref_veto_tot.get(key, 0) + delta
            self._ref_veto_rollup[key] = self._ref_veto_rollup.get(key, 0) + delta

    def _reset_ref_oww_spotter(self) -> None:
        if self._ref_oww_spotter is not None and hasattr(self._ref_oww_spotter, "reset"):
            try:
                self._ref_oww_spotter.reset()
            except Exception:
                pass
        with self._ref_veto_lock:
            self._ref_oww_was_active = False
            self._ref_oww_last_score = 0.0

    def _flush_ref_veto_rollup(self, *, force: bool = False, now_mono: float | None = None) -> None:
        cur_m = time.monotonic() if now_mono is None else float(now_mono)
        with self._ref_veto_lock:
            if not force and self._ref_veto_rollup_last_flush_mono > 0.0 and (cur_m - self._ref_veto_rollup_last_flush_mono) < 60.0:
                return
            snap = {
                "activeSec": round(float(self._ref_veto_rollup["activeSec"]), 2),
                "blockedSec": round(float(self._ref_veto_rollup["blockedSec"]), 2),
                "episodes": int(self._ref_veto_rollup["episodes"]),
                "buckets": dict(self._ref_veto_rollup["buckets"]),
                "vetoedWakes": int(self._ref_veto_rollup["vetoedWakes"]),
                "allowedWakes": int(self._ref_veto_rollup["allowedWakes"]),
                "tier2RescuesDuringVeto": int(self._ref_veto_rollup["tier2RescuesDuringVeto"]),
                "tier2TvDrops": int(self._ref_veto_rollup["tier2TvDrops"]),
                "songBankVetoed": int(self._ref_veto_rollup.get("songBankVetoed", 0)),
                "songBankLearned": int(self._ref_veto_rollup.get("songBankLearned", 0)),
                "songBankPendingAdded": int(self._ref_veto_rollup.get("songBankPendingAdded", 0)),
                "preduckRejected": int(self._ref_veto_rollup.get("preduckRejected", 0)),
                "preduckAllowed": int(self._ref_veto_rollup.get("preduckAllowed", 0)),
            }
            has_data = (
                snap["activeSec"] > 0.0
                or snap["episodes"] > 0
                or snap["vetoedWakes"] > 0
                or snap["allowedWakes"] > 0
                or snap["tier2RescuesDuringVeto"] > 0
                or snap["tier2TvDrops"] > 0
                or snap["songBankVetoed"] > 0
                or snap["songBankLearned"] > 0
                or snap["songBankPendingAdded"] > 0
                or snap["preduckRejected"] > 0
                or snap["preduckAllowed"] > 0
                or any(int(v) > 0 for v in snap["buckets"].values())
            )
            self._ref_veto_rollup_last_flush_mono = cur_m
            if not has_data:
                return
            self._ref_veto_rollup = self._new_ref_veto_counts()
        self._log_voice_event("ref_veto_rollup", snap)

    def _save_veto_proof_clip(
        self,
        mic_16k: np.ndarray,
        ref_16k: np.ndarray,
        meta: dict[str, Any],
    ) -> None:
        """Persist up to 30 recent 2s stereo proof clips (L=mic, R=Line-In ref) on Line-In OWW vetoes."""
        if self._root_dir is None:
            return
        try:
            m = np.asarray(mic_16k, dtype=np.float32).reshape(-1)
            r = np.asarray(ref_16k, dtype=np.float32).reshape(-1)
            n = max(int(m.size), int(r.size))
            if n <= 0:
                return
            if m.size < n:
                m = np.concatenate([np.zeros(n - m.size, dtype=np.float32), m])
            elif m.size > n:
                m = m[-n:]
            if r.size < n:
                r = np.concatenate([np.zeros(n - r.size, dtype=np.float32), r])
            elif r.size > n:
                r = r[-n:]
            stereo = np.column_stack([m, r]).astype(np.float32, copy=False)
            clip_dir = Path(self._root_dir) / "veto_clips"
            clip_dir.mkdir(parents=True, exist_ok=True)
            ts_ms = int(meta.get("tsMs") or (time.time() * 1000))
            stem = f"veto_{ts_ms}"
            wav_path = clip_dir / f"{stem}.wav"
            if wav_path.exists():
                stem = f"veto_{ts_ms}_{int(time.perf_counter_ns() % 10000)}"
                wav_path = clip_dir / f"{stem}.wav"
            json_path = clip_dir / f"{stem}.json"
            wav_path.write_bytes(encode_pcm16_wav_bytes(stereo, sr=SAMPLE_RATE_16K))
            payload = {**meta, "tsMs": ts_ms, "channels": 2, "durationSec": round(n / float(SAMPLE_RATE_16K), 2)}
            json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

            wavs = sorted(clip_dir.glob("veto_*.wav"), key=lambda p: p.name)
            while len(wavs) > 30:
                old = wavs.pop(0)
                old.unlink(missing_ok=True)
                old.with_suffix(".json").unlink(missing_ok=True)
        except Exception as exc:
            self.log.debug("Failed saving veto proof clip: %s", exc)

    def _submit_veto_proof_clip(self, mic_16k: np.ndarray, ref_16k: np.ndarray, meta: dict[str, Any]) -> None:
        pool = self._wake_duck_pool
        if pool is not None and not self._stop_event.is_set():
            try:
                pool.submit(self._save_veto_proof_clip, mic_16k, ref_16k, meta)
                return
            except Exception:
                pass
        threading.Thread(
            target=self._save_veto_proof_clip,
            args=(mic_16k, ref_16k, meta),
            name="armory-veto-clip",
            daemon=True,
        ).start()

    def _ref_veto_status_dict(self, now_mono: float | None = None) -> dict[str, Any]:
        cur_m = time.monotonic() if now_mono is None else float(now_mono)
        prof = self._active_mic_profile()
        prof_l = prof.lower()
        with self._ref_veto_lock:
            pend_cnt = sum(
                1
                for m in self._song_bank_pending_meta
                if re.sub(r"\s+", " ", str(m.get("micProfile") or "default").strip()).lower() == prof_l
            )
            return {
                "enabled": bool(self.cfg.ref_veto_enabled),
                "ready": bool(self._ref_oww_spotter is not None and getattr(self._ref_oww_spotter, "ready", False)),
                "threshold": round(float(self.cfg.ref_veto_threshold), 2),
                "windowMs": int(self.cfg.ref_veto_window_ms),
                "remoteThreshold": round(float(self.cfg.ref_veto_remote_threshold), 2),
                "lastScore": round(float(self._ref_oww_last_score), 3),
                "vetoActive": bool(self.cfg.ref_veto_enabled and cur_m <= self._ref_oww_veto_until_mono),
                "vetoedWakes": int(self._ref_veto_tot.get("vetoedWakes", 0)),
                "allowedWakes": int(self._ref_veto_tot.get("allowedWakes", 0)),
                "tier2RescuesDuringVeto": int(self._ref_veto_tot.get("tier2RescuesDuringVeto", 0)),
                "tier2TvDrops": int(self._ref_veto_tot.get("tier2TvDrops", 0)),
                "micProfile": prof,
                "songBankEnabled": bool(self.cfg.ref_song_bank_enabled),
                "songBankThreshold": round(float(self.cfg.ref_song_bank_threshold), 2),
                "songBankActive": int(self._song_bank_mat.shape[0]),
                "songBankPending": pend_cnt,
                "songBankVetoed": int(self._ref_veto_tot.get("songBankVetoed", 0)),
                "songBankLearned": int(self._ref_veto_tot.get("songBankLearned", 0)),
                "preduckRejected": int(self._ref_veto_tot.get("preduckRejected", 0)),
                "preduckAllowed": int(self._ref_veto_tot.get("preduckAllowed", 0)),
            }

    def _evaluate_ref_oww(
        self,
        *,
        pcm_len: int,
        aec_active: bool,
        bypass_aec: bool,
        remote_mic: bool,
        cur_mono: float,
    ) -> None:
        if (
            not self.cfg.ref_veto_enabled
            or self.cfg.wake_engine != "openwakeword"
            or self._ref_oww_spotter is None
            or not getattr(self._ref_oww_spotter, "ready", False)
            or self._aec is None
        ):
            return

        ref_16k = np.zeros(0, dtype=np.float32)
        ref_ok = False
        if aec_active and not bypass_aec:
            stale = bool(self._aec.is_ref_stale(now_mono=cur_mono)) if hasattr(self._aec, "is_ref_stale") else False
            if not stale and hasattr(self._aec, "last_aligned_ref_16k"):
                ref_16k = self._aec.last_aligned_ref_16k()
                ref_ok = ref_16k.size > 0
        elif remote_mic and getattr(self._aec, "enabled", False) and hasattr(self._aec, "read_recent_unshifted_ref_16k"):
            ref_16k, ref_db_chk, ok_u = self._aec.read_recent_unshifted_ref_16k(pcm_len)
            ref_ok = bool(ok_u and ref_db_chk > -60.0 and ref_16k.size > 0)

        if not ref_ok or ref_16k.size == 0:
            if self._ref_oww_was_active:
                self._reset_ref_oww_spotter()
            self._flush_ref_veto_rollup(now_mono=cur_mono)
            return

        rms = float(np.sqrt(np.mean(ref_16k * ref_16k)))
        ref_db = 20.0 * math.log10(max(1e-9, rms))
        if ref_db <= -60.0:
            if self._ref_oww_was_active:
                self._reset_ref_oww_spotter()
            self._flush_ref_veto_rollup(now_mono=cur_mono)
            return

        if isinstance(self._ref_oww_spotter, OpenWakeWordSpotter):
            _, raw_score = self._ref_oww_spotter.push_samples(
                ref_16k,
                now_mono=cur_mono,
                threshold_override=0.99,
            )
        else:
            _, raw_score = self._ref_oww_spotter.push_samples(ref_16k, now_mono=cur_mono)

        emb: np.ndarray | None = None
        if hasattr(self._ref_oww_spotter, "latest_embedding_1536"):
            try:
                emb = self._ref_oww_spotter.latest_embedding_1536()
            except Exception:
                emb = None

        ref_sc = float(raw_score)
        frame_sec = float(ref_16k.size) / float(SAMPLE_RATE_16K)
        window_sec = max(0.20, float(self.cfg.ref_veto_window_ms) / 1000.0)
        veto_thr = float(self.cfg.ref_veto_threshold)
        remote_thr = float(self.cfg.ref_veto_remote_threshold)
        sb_thr = float(self.cfg.ref_song_bank_threshold)

        with self._ref_veto_lock:
            self._ref_oww_was_active = True
            self._ref_oww_last_score = ref_sc
            self._ref_veto_tot["activeSec"] += frame_sec
            self._ref_veto_rollup["activeSec"] += frame_sec
            if emb is not None:
                self._ref_emb_ring.append((cur_mono, emb, ref_sc, float(ref_db)))

            for b_thr in self._ref_veto_buckets_thr:
                if ref_sc >= b_thr:
                    b_key = f"{b_thr:.2f}"
                    last_b = self._ref_veto_bucket_last_mono.get(b_key, 0.0)
                    if last_b <= 0.0 or (cur_mono - last_b) > window_sec:
                        self._ref_veto_tot["buckets"][b_key] += 1
                        self._ref_veto_rollup["buckets"][b_key] += 1
                    self._ref_veto_bucket_last_mono[b_key] = cur_mono

            if ref_sc >= veto_thr:
                if self._ref_oww_veto_until_mono <= 0.0 or cur_mono > self._ref_oww_veto_until_mono:
                    self._ref_oww_veto_peak = ref_sc
                    self._ref_veto_tot["episodes"] += 1
                    self._ref_veto_rollup["episodes"] += 1
                else:
                    self._ref_oww_veto_peak = max(self._ref_oww_veto_peak, ref_sc)
                self._ref_oww_veto_until_mono = max(self._ref_oww_veto_until_mono, cur_mono + window_sec)
                if self._ref_oww_last_tier2_spike_mono <= 0.0 or (cur_mono - self._ref_oww_last_tier2_spike_mono) > 3.5:
                    self._ref_oww_last_tier2_peak = ref_sc
                else:
                    self._ref_oww_last_tier2_peak = max(self._ref_oww_last_tier2_peak, ref_sc)
                self._ref_oww_last_tier2_spike_mono = cur_mono

            if self.cfg.ref_song_bank_enabled and emb is not None and self._song_bank_mat.shape[0] > 0:
                sims = self._song_bank_mat @ emb
                best_i = int(np.argmax(sims))
                best_sim = float(sims[best_i])
                if best_sim >= sb_thr:
                    if self._ref_oww_veto_until_mono <= 0.0 or cur_mono > self._ref_oww_veto_until_mono:
                        self._ref_veto_tot["episodes"] += 1
                        self._ref_veto_rollup["episodes"] += 1
                        self._ref_oww_veto_peak = max(self._ref_oww_veto_peak, ref_sc)
                    self._ref_oww_veto_until_mono = max(self._ref_oww_veto_until_mono, cur_mono + window_sec)
                    self._ref_song_bank_veto_until_mono = max(
                        self._ref_song_bank_veto_until_mono, cur_mono + window_sec
                    )
                    self._ref_song_bank_last_sim = best_sim
                    self._ref_song_bank_last_id = self._song_bank_ids[best_i]
                    self._ref_oww_last_tier2_spike_mono = cur_mono

            if ref_sc >= remote_thr:
                self._ref_oww_veto_strong_until_mono = max(self._ref_oww_veto_strong_until_mono, cur_mono + window_sec)

            if self._ref_oww_veto_until_mono > 0.0 and cur_mono <= self._ref_oww_veto_until_mono:
                self._ref_veto_tot["blockedSec"] += frame_sec
                self._ref_veto_rollup["blockedSec"] += frame_sec

        self._flush_ref_veto_rollup(now_mono=cur_mono)

    # ------------------------------------------------------------------
    # Best-of-every-mic arbitration (ArmoryClicker MK1/MK2 + PowerConf + Kim vocal AI)
    # ------------------------------------------------------------------
    def _pc_ring_push(self, frame: np.ndarray, now_mono: float | None) -> None:
        if frame is None or frame.size == 0:
            return
        t = time.monotonic() if now_mono is None else float(now_mono)
        with self._pc_ring_lock:
            self._pc_ring.append((t, np.asarray(frame, dtype=np.float32).copy()))
            self._pc_ring_samples += int(frame.size)
            max_samples = 10 * SAMPLE_RATE_16K
            while self._pc_ring_samples > max_samples and self._pc_ring:
                _, old = self._pc_ring.popleft()
                self._pc_ring_samples -= int(old.size)

    def _pc_ring_slice(self, t0: float, t1: float) -> np.ndarray:
        with self._pc_ring_lock:
            parts = [f for (t, f) in self._pc_ring if t0 <= t <= t1]
        return np.concatenate(parts).astype(np.float32) if parts else np.zeros(0, dtype=np.float32)

    def _pc_ring_recent(self, sec: float = 2.2) -> np.ndarray:
        """Return the most recent `sec` seconds of post-AEC room audio regardless of clock domain."""
        want = max(1, int(round(float(sec) * SAMPLE_RATE_16K)))
        with self._pc_ring_lock:
            chunks = [f for (_, f) in self._pc_ring]
        if not chunks:
            return np.zeros(0, dtype=np.float32)
        out: list[np.ndarray] = []
        got = 0
        for ch in reversed(chunks):
            out.append(ch)
            got += int(ch.size)
            if got >= want:
                break
        cat = np.concatenate(list(reversed(out))).astype(np.float32, copy=False)
        return cat[-want:].copy() if cat.size > want else cat

    def _verify_preduck_wake_asr(self, wake: str) -> tuple[bool | None, str, float]:
        """Confirm a borderline OWW wake over active music using GPU base.en before ducking Denon."""
        with self.lock:
            fn = self._preduck_asr_fn
            mdl = self._fast_model if self._asr_transcribe_fn is None else None
        if fn is None and mdl is None:
            return None, "", 0.0
        wav = self._pc_ring_recent(2.2)
        if wav.size < int(0.5 * SAMPLE_RATE_16K):
            return None, "", 0.0
        prompt = f"{format_wake_display(wake)}."
        t0 = time.perf_counter()
        try:
            with self._preduck_lock:
                if fn is not None:
                    txt = str(fn(wav, prompt) or "").strip()
                else:
                    with self._whisper_gpu_lock:
                        segs, _ = mdl.transcribe(
                            wav,
                            language="en",
                            beam_size=1,
                            initial_prompt=prompt,
                            vad_filter=False,
                            condition_on_previous_text=False,
                        )
                        txt = " ".join(s.text.strip() for s in segs).strip()
        except Exception as exc:
            self.log.debug("Pre-duck ASR error: %s", exc)
            return None, "", (time.perf_counter() - t0) * 1000.0
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        norm = re.sub(r"[^a-z\s]", " ", txt.lower()).strip()
        if not norm:
            return False, txt, elapsed_ms
        if matches_wake_word(norm, wake):
            return True, txt, elapsed_ms
        core_tokens = [tok for tok in re.findall(r"[a-z]+", wake.lower()) if tok != "hey" and len(tok) >= 4]
        if "jarvis" in wake.lower():
            if re.search(r"\b(jarv\w*|garv\w*|charv\w*|hey\s+jar\w*)\b", norm):
                return True, txt, elapsed_ms
        elif any(re.search(rf"\b{re.escape(tok[:4])}\w*\b", norm) for tok in core_tokens):
            return True, txt, elapsed_ms
        return False, txt, elapsed_ms

    def _arbitrate_remote(
        self,
        mk1: np.ndarray,
        stereo: np.ndarray | None,
        stats: dict[str, Any],
        *,
        pc_audio: np.ndarray | None = None,
    ) -> dict[str, Any]:
        """Dual-Brain staged ladder: Stage 1 runs base.en(GPU) + Parakeet(CPU) in parallel (~368 ms)."""
        t_all = time.perf_counter()
        floor_db = float(stats.get("floor_db") or -90.0)
        loud = floor_db >= -34.0
        vocal = self._vocal
        parakeet = self._parakeet
        cohere_nano = self._cohere_nano
        with self.lock:
            fast_mdl = self._fast_model if self._asr_transcribe_fn is None else None
            active_w = self._active_set_weight
            active_r = self._active_set_reps
            raw_bias = list(self.bias_phrases)
            if self._active_set_exercise:
                raw_bias.append(self._active_set_exercise)
        extra_vocab = frozenset(
            tok
            for phrase in raw_bias
            for tok in re.findall(r"[a-z0-9]+", str(phrase or "").lower())
            if tok
        )
        mk2 = stereo[:, 1].copy() if stereo is not None and stereo.ndim == 2 and stereo.shape[1] == 2 else None
        pool = self._arb_pool
        trace: list[dict[str, Any]] = []
        halluc = lambda t: is_hallucination(t) or _arb_is_repetition(t)  # noqa: E731

        def _nlms() -> np.ndarray:
            return nlms_cancel(mk1, mk2, sr=SAMPLE_RATE_16K)[0]

        def dec_whisper(src: str, audio: np.ndarray, *, model_override: Any | None = None) -> Any:
            t0 = time.perf_counter()
            try:
                txt, lp = self._transcribe_conf(audio, from_rescue=False, remote_mic=True, model_override=model_override)
            except Exception as exc:  # noqa: BLE001
                self.log.debug("arbiter decode %s failed: %s", src, exc)
                txt, lp = "", None
            ms = int(round((time.perf_counter() - t0) * 1000.0))
            c = _ArbCand(src, txt, lp, ms, extra_vocab=extra_vocab)
            trace.append({"src": src, "text": txt, "lp": None if lp is None else round(lp, 2), "ms": ms, "valid": c.valid})
            return c

        def dec_parakeet(audio: np.ndarray, src: str = "parakeet", *, engine: Any | None = None) -> Any:
            t0 = time.perf_counter()
            eng = engine if engine is not None else parakeet
            try:
                txt = eng.recognize(audio)
            except Exception as exc:  # noqa: BLE001
                self.log.debug("arbiter CPU ASR (%s) failed: %s", src, exc)
                txt = ""
            ms = int(round((time.perf_counter() - t0) * 1000.0))
            c = _ArbCand(src, txt, None, ms, extra_vocab=extra_vocab)
            trace.append({"src": src, "text": txt, "lp": None, "ms": ms, "valid": c.valid})
            return c

        # Stage 1: run Parakeet (CPU) + Whisper (base.en GPU if loaded, else small.en GPU) IN PARALLEL!
        f_para = pool.submit(dec_parakeet, mk1) if parakeet.ready else None

        use_fast = fast_mdl is not None
        first_src = "base" if use_fast else "mk1"
        c_first = dec_whisper(first_src, mk1, model_override=(fast_mdl if use_fast else None))
        cands = [c_first]
        small_ran = not use_fast

        if f_para is not None:
            try:
                cands.append(f_para.result(timeout=3.5))
            except Exception as exc:  # noqa: BLE001
                self.log.debug("arbiter Stage-1 Parakeet wait failed: %s", exc)

        d = _arb_decide(cands, is_halluc=halluc, active_weight=active_w, active_reps=active_r)
        stage = 1
        kim1_audio: np.ndarray | None = None

        if not d.confident:
            stage = 2
            # If loud & Kim ready, start Kim(MK1) on GPU only if Stage-2 small.en still needs it or in parallel after small
            if not small_ran and not loud:
                cands.append(dec_whisper("small", mk1))
                small_ran = True
                d = _arb_decide(cands, is_halluc=halluc, active_weight=active_w, active_reps=active_r)

        if not d.confident:
            stage = 2
            f_kim1 = pool.submit(vocal.strip, mk1) if vocal.ready else None
            if not small_ran:
                cands.append(dec_whisper("small", mk1))
                small_ran = True
                d = _arb_decide(cands, is_halluc=halluc, active_weight=active_w, active_reps=active_r)
            if not d.confident and f_kim1 is not None:
                try:
                    kim1_audio = f_kim1.result(timeout=5.0)
                    cands.append(dec_whisper("kim", kim1_audio))
                except Exception as exc:  # noqa: BLE001
                    self.log.debug("arbiter Kim(MK1) error: %s", exc)
            d = _arb_decide(cands, is_halluc=halluc, active_weight=active_w, active_reps=active_r)

        if not d.confident and pc_audio is not None and pc_audio.size >= int(0.5 * SAMPLE_RATE_16K):
            if float(np.sqrt(np.mean(pc_audio.astype(np.float64) ** 2) + 1e-12)) > 1e-3:
                pc_cpu_asr = cohere_nano if cohere_nano.ready else parakeet
                f_pc_para = pool.submit(dec_parakeet, pc_audio, "pc_parakeet", engine=pc_cpu_asr) if pc_cpu_asr.ready else None
                cands.append(dec_whisper("pc", pc_audio))
                if f_pc_para is not None:
                    try:
                        cands.append(f_pc_para.result(timeout=3.5))
                    except Exception as exc:  # noqa: BLE001
                        self.log.debug("arbiter PowerConf CPU ASR wait failed: %s", exc)
                d = _arb_decide(cands, is_halluc=halluc, active_weight=active_w, active_reps=active_r)

        if not d.confident:
            stage = 3
            if vocal.ready and mk2 is not None:
                try:
                    if kim1_audio is None:
                        kim1_audio = vocal.strip(mk1)
                    kim2_audio = vocal.strip(mk2)
                    both = nlms_cancel(kim1_audio, kim2_audio, sr=SAMPLE_RATE_16K)[0]
                    cands.append(dec_whisper("kimboth", both))
                except Exception as exc:  # noqa: BLE001
                    self.log.debug("arbiter Kim both error: %s", exc)
            d = _arb_decide(cands, final=True, is_halluc=halluc, active_weight=active_w, active_reps=active_r)

        final_text = _arb_normalize_for_app(d.text) if (d.confident and d.text) else ""
        return {
            "text": final_text,
            "src": d.cand.src if (d.cand and d.confident) else None,
            "confident": bool(d.confident),
            "reason": d.reason,
            "stage": stage,
            "mk1_text": cands[0].text,
            "trace": trace,
            "ms": int(round((time.perf_counter() - t_all) * 1000.0)),
        }

    def trigger_remote_mic_wake(
        self,
        *,
        mic_url: str,
        source: str = "armoryclicker",
        max_sec: float = 4.5,
        silence_stop_sec: float = 0.40,
        lead_delay_ms: int = 0,
        ptt_mode: bool = False,
    ) -> dict[str, Any]:
        """Duck audio, wait briefly for hand clear, pull INMP441 WAV stream w/ VAD early-stop & transcribe."""
        t_trig_mono = time.monotonic()
        now_ms = int(time.time() * 1000)
        win_ms = max(2_000, int(round(max_sec * 1000.0)))
        clean_src = str(source or "armoryclicker").strip() or "armoryclicker"
        with self.lock:
            self._remote_mic_gen += 1
            gen = self._remote_mic_gen
            self._rescue_active = False
            self._rescue_chunks.clear()
            self._rescue_post_samples = 0
            self._didnt_catch_streak = 0
            self._remote_mic_mute_until_mono = time.monotonic() + max_sec + 1.5
            self._detector.reset()
            self._aec_vad_detector.reset()
            self.armed_until_ms = now_ms + win_ms
            self._oww_awaiting_cmd = True
            self._armed_by_manual_wake = True
            self._last_manual_wake_mono = time.monotonic()
            self._pending_wake_ref_snap = None
            if self._started:
                self._ensure_model_loading_locked()
            self._bump_status_locked()
            armed_until = self.armed_until_ms
            if self.sse_clients > 0:
                wake = self._effective_wake_word_locked()
                arm_text = format_wake_display(wake)
                self.event_seq += 1
                self._events.append({
                    "type": "transcript",
                    "id": self.event_seq,
                    "tsMs": now_ms,
                    "transcript": arm_text,
                    "candidates": [arm_text],
                    "wakeWord": wake,
                    "silentArm": True,
                })
                self.seq += 1
                self._cond.notify_all()

        # Duck + ready chime run off the HTTP request thread so the clicker's blocking POST returns
        # immediately and its single-threaded web server can serve the mic stream right away
        # (previously the user's first words after the chime were lost while the duck/chime finished).
        side_done = threading.Event()

        def _arm_side_effects() -> None:
            ducked = False
            duck_info: dict[str, Any] = {}
            stale_end_fn: Callable[[], Any] | None = None
            try:
                with self.lock:
                    if self._remote_mic_gen != gen or int(time.time() * 1000) >= self.armed_until_ms:
                        return
                self._cancel_wake_duck_release_timer()
                begin_fn = self._wake_duck_cbs.get("begin")
                if callable(begin_fn):
                    try:
                        res = begin_fn()
                        if isinstance(res, dict):
                            duck_info = res
                            ducked = bool(res.get("ducked"))
                    except Exception as exc:
                        self.log.debug("Remote mic duck begin error: %s", exc)
                with self.lock:
                    still_active = (self._remote_mic_gen == gen and int(time.time() * 1000) < self.armed_until_ms)
                    if ducked and still_active:
                        self._wake_duck_held = True
                        self._release_wake_duck_on_play_done = False
                    elif ducked and not still_active:
                        stale_end_fn = self._wake_duck_cbs.get("end")
                    self._bump_status_locked()
                if callable(stale_end_fn):
                    try:
                        stale_end_fn()
                    except Exception:
                        pass
                    ducked = False
                else:
                    self.play_ready_chime()
                self._log_voice_event(
                    "remote_mic_wake",
                    {
                        "source": clean_src,
                        "micUrl": mic_url,
                        "maxSec": max_sec,
                        "silenceStopSec": silence_stop_sec,
                        "leadDelayMs": lead_delay_ms,
                        "pttMode": bool(ptt_mode),
                        "ducked": bool(ducked),
                        "dropDb": round(float(duck_info.get("dropDb") or 0.0), 1),
                    },
                )
            finally:
                side_done.set()

        threading.Thread(target=_arm_side_effects, name="armory-remote-wake-fx", daemon=True).start()

        def _worker() -> None:
            if lead_delay_ms > 0:
                time.sleep(lead_delay_ms / 1000.0)
            with self.lock:
                if self._remote_mic_gen != gen:
                    return

            audio16 = np.zeros(0, dtype=np.float32)
            shadow_right_chunks: list[np.ndarray] = []
            n_ch_stream = 1
            stats: dict[str, Any] = {}
            http_ok = False
            last_exc: Exception | None = None
            for attempt in range(3):
                with self.lock:
                    if self._remote_mic_gen != gen:
                        return
                shadow_right_chunks.clear()
                n_ch_stream = 1
                resp = None
                try:
                    resp = urllib.request.urlopen(mic_url, timeout=2.2)
                    raw_sock = getattr(getattr(resp, "fp", None), "raw", None)
                    sock = getattr(raw_sock, "_sock", None)
                    if sock is not None:
                        sock.settimeout(1.2)
                    hdr = resp.read(44)
                    if len(hdr) == 44 and hdr[:4] == b"RIFF" and hdr[8:12] == b"WAVE":
                        n_ch_stream = int.from_bytes(hdr[22:24], "little") or 1
                        sr = int.from_bytes(hdr[24:28], "little") or SAMPLE_RATE_16K

                        def _iter_frames():
                            carry = b""
                            frame_bytes = 4 if n_ch_stream == 2 else 2
                            while True:
                                with self.lock:
                                    if self._remote_mic_gen != gen:
                                        return
                                raw = resp.read(2048)
                                if not raw:
                                    return
                                buf = carry + raw
                                n_aligned = (len(buf) // frame_bytes) * frame_bytes
                                carry = buf[n_aligned:]
                                if n_aligned > 0:
                                    if n_ch_stream == 2:
                                        pairs = np.frombuffer(buf[:n_aligned], dtype="<i2").reshape(-1, 2)
                                        shadow_right_chunks.append(pairs[:, 1].copy())
                                        yield pairs[:, 0].copy()
                                    else:
                                        yield np.frombuffer(buf[:n_aligned], dtype="<i2")

                        audio16, stats = _vad_cut_remote_pcm(
                            _iter_frames(),
                            sr=sr,
                            max_sec=max_sec,
                            silence_stop_sec=silence_stop_sec,
                            ptt_mode=ptt_mode,
                            vad=self._remote_silero_vad,
                        )
                        http_ok = True
                        break
                    last_exc = ValueError(f"Invalid WAV header ({len(hdr)}B)")
                except Exception as exc:
                    last_exc = exc
                finally:
                    if resp is not None:
                        try:
                            resp.close()
                        except Exception:
                            pass
                if attempt < 2:
                    time.sleep(0.15 * (attempt + 1))
            if not http_ok and last_exc is not None:
                self.log.warning("Remote mic pull failed (%s -> %s); falling back to S330", mic_url, last_exc)

            side_done.wait(2.0)
            if not http_ok or len(audio16) < int(0.25 * SAMPLE_RATE_16K):
                pc_fb = self._pc_ring_slice(t_trig_mono - 0.15, time.monotonic() + 0.05)
                if pc_fb.size >= int(0.45 * SAMPLE_RATE_16K):
                    pc_fb_rms = float(np.sqrt(np.mean(pc_fb.astype(np.float64) ** 2) + 1e-12))
                    if pc_fb_rms >= 0.003:
                        try:
                            arb_fb = self._arbitrate_remote(
                                pc_fb,
                                None,
                                {
                                    "floor_db": -35.0,
                                    "speech_detected": True,
                                    "stop_reason": "http_fail_pc_rescue",
                                    "duration_sec": round(float(pc_fb.size) / float(SAMPLE_RATE_16K), 3),
                                },
                            )
                            fb_text = str(arb_fb.get("text") or "")
                        except Exception as exc:
                            self.log.warning("Remote mic HTTP-fail PC rescue error: %s", exc)
                            fb_text = ""
                        if fb_text and not is_hallucination(fb_text):
                            with self.lock:
                                wake = self._effective_wake_word_locked()
                            full_fb = fb_text if matches_wake_word(fb_text, wake) else f"{format_wake_display(wake)}, {fb_text}"
                            dt_fb_ms = int(round((time.monotonic() - t_trig_mono) * 1000.0))
                            self._log_voice_event(
                                "remote_mic_pc_fallback_rescue",
                                {"source": clean_src, "transcript": full_fb, "latencyMs": dt_fb_ms},
                            )
                            self._emit_transcript(full_fb, latency_ms=dt_fb_ms, from_oww=True, source="armoryclicker_mic")
                            time.sleep(0.25)
                            with self.lock:
                                if self._remote_mic_gen == gen:
                                    self._remote_mic_mute_until_mono = 0.0
                            return
                with self.lock:
                    if self._remote_mic_gen != gen:
                        return
                    self._remote_mic_mute_until_mono = 0.0
                self.trigger_manual_wake(
                    source=f"{clean_src}_fallback",
                    arm_window_ms=int(round(max_sec * 1000.0)),
                    chime=True,
                )
                return

            stereo_audio16: np.ndarray | None = None
            if n_ch_stream == 2 and shadow_right_chunks and len(audio16) > 0:
                r_all = (np.concatenate(shadow_right_chunks).astype(np.float32) / 32768.0).clip(-1.0, 1.0)
                n_pair = min(len(audio16), len(r_all))
                if n_pair > 0:
                    stereo_audio16 = np.column_stack([audio16[:n_pair], r_all[:n_pair]])

            t_pc1 = time.monotonic()
            pc_audio = self._pc_ring_slice(t_trig_mono - 0.15, max(t_trig_mono + 0.05, t_pc1 + 0.05))
            pc_has_speech = (
                pc_audio is not None
                and pc_audio.size >= int(0.5 * SAMPLE_RATE_16K)
                and float(np.sqrt(np.mean(pc_audio.astype(np.float64) ** 2) + 1e-12)) >= 0.004
            )
            floor_db_v = float(stats.get("floor_db") or -90.0)
            loud_room = floor_db_v >= -34.0
            arb: dict[str, Any] | None = None
            mk2_rescued = False
            mk1_raw_text: str | None = None
            nlms_noise_gain_db: float | None = None

            if not stats.get("speech_detected") and not (loud_room and (stereo_audio16 is not None or self._vocal.ready)) and not pc_has_speech:
                with self.lock:
                    if self._remote_mic_gen == gen:
                        self.armed_until_ms = 0
                        self._oww_awaiting_cmd = False
                        self._armed_by_manual_wake = False
                        self._remote_mic_mute_until_mono = 0.0
                self._save_remote_mic_debug_clip(
                    audio16,
                    {"tsMs": int(time.time() * 1000), "source": clean_src, **stats, "transcript": "", "latency_ms": 0},
                    stereo_audio16=stereo_audio16,
                    pc_audio=pc_audio,
                )
                self._log_voice_event("remote_mic_empty", {"source": clean_src, **stats})
                self._release_wake_duck_async()
                return

            t0 = time.perf_counter()
            try:
                if not stats.get("speech_detected") and pc_has_speech and not loud_room:
                    arb = self._arbitrate_remote(
                        pc_audio,
                        None,
                        {**stats, "speech_detected": True, "stop_reason": "mk1_empty_pc_rescue"},
                    )
                else:
                    arb = self._arbitrate_remote(audio16, stereo_audio16, stats, pc_audio=pc_audio)
                text = str(arb.get("text") or "")
            except Exception as exc:
                self.log.warning("Remote mic arbitration error: %s", exc)
                text = ""
            dt_ms = int(round((time.perf_counter() - t0) * 1000.0))
            if arb:
                mk2_rescued = bool(text) and arb.get("src") not in (None, "mk1")
                if mk2_rescued:
                    mk1_raw_text = str(arb.get("mk1_text") or "")
                    self.log.info(
                        "Remote mic best-of-mics: %r -> %r via %s (stage %s, %s)",
                        mk1_raw_text, text, arb.get("src"), arb.get("stage"), arb.get("reason"),
                    )
            arb_meta = {
                "arb_stage": (arb or {}).get("stage"),
                "arb_reason": (arb or {}).get("reason"),
                "arb_trace": (arb or {}).get("trace"),
            }

            if not text or is_hallucination(text):
                with self.lock:
                    if self._remote_mic_gen == gen:
                        self.armed_until_ms = 0
                        self._oww_awaiting_cmd = False
                        self._armed_by_manual_wake = False
                        self._remote_mic_mute_until_mono = 0.0
                self._save_remote_mic_debug_clip(
                    audio16,
                    {"tsMs": int(time.time() * 1000), "source": clean_src, **stats, "transcript": text, "latency_ms": dt_ms, **arb_meta},
                    stereo_audio16=stereo_audio16,
                    pc_audio=pc_audio,
                )
                self._log_voice_event("remote_mic_no_text", {"source": clean_src, "text": text, "latencyMs": dt_ms, **stats})
                if bool(stats.get("speech_detected")) and self.cfg.speaker_readback:
                    self.play_error_chime()
                self._release_wake_duck_async()
                return

            with self.lock:
                wake = self._effective_wake_word_locked()
            full_text = text if matches_wake_word(text, wake) else f"{format_wake_display(wake)}, {text}"
            self._save_remote_mic_debug_clip(
                audio16,
                {
                    "tsMs": int(time.time() * 1000),
                    "source": clean_src,
                    **stats,
                    "transcript": full_text,
                    "latency_ms": dt_ms,
                    "mk2_nlms_rescued": mk2_rescued,
                    "mk1_raw_text": mk1_raw_text,
                    "nlms_noise_gain_db": nlms_noise_gain_db,
                    **arb_meta,
                },
                stereo_audio16=stereo_audio16,
                pc_audio=pc_audio,
            )
            self.log.info(
                "Remote mic (%s, %s, %.2fs, %dms) -> %r",
                clean_src,
                stats.get("stop_reason"),
                float(stats.get("duration_sec") or 0.0),
                dt_ms,
                full_text,
            )
            self._emit_transcript(full_text, latency_ms=dt_ms, from_oww=True, source="armoryclicker_mic")
            time.sleep(0.25)
            with self.lock:
                if self._remote_mic_gen == gen:
                    self._remote_mic_mute_until_mono = 0.0

        threading.Thread(target=_worker, name=f"armory-remote-mic-{gen}", daemon=True).start()
        return {"ok": True, "mode": "remote_mic", "armedUntilMs": armed_until, "ducked": False, "duckAsync": True, "source": clean_src}

    def trigger_remote_mic_stream(
        self,
        *,
        frame_iter: Any,
        source: str = "armoryclicker_espnow",
        max_sec: float = 4.5,
        silence_stop_sec: float = 0.40,
        sr: int = SAMPLE_RATE_16K,
        ptt_mode: bool = False,
        on_stop: Callable[[], None] | None = None,
    ) -> dict[str, Any]:
        """Async duck + ready chime + streaming Silero VAD + Whisper ASR over an incoming PCM frame iterator."""
        now_ms = int(time.time() * 1000)
        win_ms = max(2_000, int(round(max_sec * 1000.0)))
        clean_src = str(source or "armoryclicker_espnow").strip() or "armoryclicker_espnow"
        with self.lock:
            self._remote_mic_gen += 1
            gen = self._remote_mic_gen
            self._rescue_active = False
            self._rescue_chunks.clear()
            self._rescue_post_samples = 0
            self._didnt_catch_streak = 0
            self._remote_mic_mute_until_mono = time.monotonic() + max_sec + 1.5
            self._detector.reset()
            self._aec_vad_detector.reset()
            self.armed_until_ms = now_ms + win_ms
            self._oww_awaiting_cmd = True
            self._armed_by_manual_wake = True
            self._last_manual_wake_mono = time.monotonic()
            self._pending_wake_ref_snap = None
            if self._started:
                self._ensure_model_loading_locked()
            self._bump_status_locked()
            armed_until = self.armed_until_ms
            if self.sse_clients > 0:
                wake = self._effective_wake_word_locked()
                arm_text = format_wake_display(wake)
                self.event_seq += 1
                self._events.append({
                    "type": "transcript",
                    "id": self.event_seq,
                    "tsMs": now_ms,
                    "transcript": arm_text,
                    "candidates": [arm_text],
                    "wakeWord": wake,
                    "silentArm": True,
                })
                self.seq += 1
                self._cond.notify_all()

        side_done = threading.Event()

        def _arm_side_effects() -> None:
            ducked = False
            duck_info: dict[str, Any] = {}
            stale_end_fn: Callable[[], Any] | None = None
            try:
                with self.lock:
                    if self._remote_mic_gen != gen or int(time.time() * 1000) >= self.armed_until_ms:
                        return
                self._cancel_wake_duck_release_timer()
                begin_fn = self._wake_duck_cbs.get("begin")
                if callable(begin_fn):
                    try:
                        res = begin_fn()
                        if isinstance(res, dict):
                            duck_info = res
                            ducked = bool(res.get("ducked"))
                    except Exception as exc:
                        self.log.debug("Remote stream duck begin error: %s", exc)
                with self.lock:
                    still_active = (self._remote_mic_gen == gen and int(time.time() * 1000) < self.armed_until_ms)
                    if ducked and still_active:
                        self._wake_duck_held = True
                        self._release_wake_duck_on_play_done = False
                    elif ducked and not still_active:
                        stale_end_fn = self._wake_duck_cbs.get("end")
                    self._bump_status_locked()
                if callable(stale_end_fn):
                    try:
                        stale_end_fn()
                    except Exception:
                        pass
                    ducked = False
                else:
                    self.play_ready_chime()
                self._log_voice_event(
                    "remote_mic_wake",
                    {
                        "source": clean_src,
                        "transport": "espnow",
                        "maxSec": max_sec,
                        "silenceStopSec": silence_stop_sec,
                        "pttMode": bool(ptt_mode),
                        "ducked": bool(ducked),
                        "dropDb": round(float(duck_info.get("dropDb") or 0.0), 1),
                    },
                )
            finally:
                side_done.set()

        threading.Thread(target=_arm_side_effects, name="armory-espnow-wake-fx", daemon=True).start()

        def _worker() -> None:
            audio16 = np.zeros(0, dtype=np.float32)
            stats: dict[str, Any] = {}
            try:
                def _guarded_frames():
                    for blk in frame_iter:
                        with self.lock:
                            if self._remote_mic_gen != gen:
                                return
                        yield blk

                audio16, stats = _vad_cut_remote_pcm(
                    _guarded_frames(),
                    sr=sr,
                    max_sec=max_sec,
                    silence_stop_sec=silence_stop_sec,
                    ptt_mode=ptt_mode,
                    vad=self._remote_silero_vad,
                )
            except Exception as exc:
                self.log.warning("ESP-NOW remote stream error (%s): %s", clean_src, exc)
            finally:
                if callable(on_stop):
                    try:
                        on_stop()
                    except Exception:
                        pass

            side_done.wait(2.0)
            t_end_mono = time.monotonic()
            dur_s = float(stats.get("duration_sec") or (len(audio16) / SAMPLE_RATE_16K))
            pc_audio = self._pc_ring_slice(t_end_mono - max(0.8, dur_s) - 0.2, t_end_mono + 0.05)
            pc_has_speech = (
                pc_audio is not None
                and pc_audio.size >= int(0.5 * SAMPLE_RATE_16K)
                and float(np.sqrt(np.mean(pc_audio.astype(np.float64) ** 2) + 1e-12)) >= 0.004
            )
            floor_db_v = float(stats.get("floor_db") or -90.0)
            loud_room = floor_db_v >= -34.0
            if len(audio16) < int(0.25 * SAMPLE_RATE_16K) or (
                not stats.get("speech_detected")
                and not (loud_room and self._vocal.ready)
                and not pc_has_speech
            ):
                with self.lock:
                    if self._remote_mic_gen == gen:
                        self.armed_until_ms = 0
                        self._oww_awaiting_cmd = False
                        self._armed_by_manual_wake = False
                        self._remote_mic_mute_until_mono = 0.0
                if len(audio16) > 0:
                    self._save_remote_mic_debug_clip(
                        audio16,
                        {"tsMs": int(time.time() * 1000), "source": clean_src, **stats, "transcript": "", "latency_ms": 0},
                        pc_audio=pc_audio,
                    )
                self._log_voice_event("remote_mic_empty", {"source": clean_src, **stats})
                self._release_wake_duck_async()
                return

            t0 = time.perf_counter()
            arb: dict[str, Any] | None = None
            try:
                if not stats.get("speech_detected") and pc_has_speech and not loud_room:
                    arb = self._arbitrate_remote(
                        pc_audio,
                        None,
                        {**stats, "speech_detected": True, "stop_reason": "espnow_mk1_empty_pc_rescue"},
                    )
                else:
                    arb = self._arbitrate_remote(audio16, None, stats, pc_audio=pc_audio)  # MK1-only pod: Kim + PowerConf assist
                text = str(arb.get("text") or "")
            except Exception as exc:
                self.log.warning("ESP-NOW remote ASR error: %s", exc)
                text = ""
            dt_ms = int(round((time.perf_counter() - t0) * 1000.0))
            arb_meta = {
                "arb_stage": (arb or {}).get("stage"),
                "arb_reason": (arb or {}).get("reason"),
                "arb_trace": (arb or {}).get("trace"),
            }

            if not text or is_hallucination(text):
                with self.lock:
                    if self._remote_mic_gen == gen:
                        self.armed_until_ms = 0
                        self._oww_awaiting_cmd = False
                        self._armed_by_manual_wake = False
                        self._remote_mic_mute_until_mono = 0.0
                self._save_remote_mic_debug_clip(
                    audio16,
                    {"tsMs": int(time.time() * 1000), "source": clean_src, **stats, "transcript": text, "latency_ms": dt_ms, **arb_meta},
                    pc_audio=pc_audio,
                )
                self._log_voice_event("remote_mic_no_text", {"source": clean_src, "text": text, "latencyMs": dt_ms, **stats})
                if bool(stats.get("speech_detected")) and self.cfg.speaker_readback:
                    self.play_error_chime()
                self._release_wake_duck_async()
                return

            with self.lock:
                wake = self._effective_wake_word_locked()
            full_text = text if matches_wake_word(text, wake) else f"{format_wake_display(wake)}, {text}"
            self._save_remote_mic_debug_clip(
                audio16,
                {"tsMs": int(time.time() * 1000), "source": clean_src, **stats, "transcript": full_text, "latency_ms": dt_ms, **arb_meta},
                pc_audio=pc_audio,
            )
            self.log.info(
                "ESP-NOW remote mic (%s, %s, %.2fs, %dms) -> %r",
                clean_src,
                stats.get("stop_reason"),
                float(stats.get("duration_sec") or 0.0),
                dt_ms,
                full_text,
            )
            self._emit_transcript(full_text, latency_ms=dt_ms, from_oww=True, source="armoryclicker_mic")
            time.sleep(0.25)
            with self.lock:
                if self._remote_mic_gen == gen:
                    self._remote_mic_mute_until_mono = 0.0

        threading.Thread(target=_worker, name=f"armory-espnow-mic-{gen}", daemon=True).start()
        return {"ok": True, "mode": "espnow_mic", "armedUntilMs": armed_until, "duckAsync": True, "source": clean_src}

    @staticmethod
    def _enroll_prompt_for_rep(rep_idx: int, phrase: str) -> str:
        disp = format_wake_display(phrase)
        if rep_idx < 4:
            cue = "Normal voice · center of gym"
        elif rep_idx < 8:
            cue = "Standing by Power Rack · normal pace"
        elif rep_idx < 12:
            cue = "Standing by Smith Machine · slightly farther"
        elif rep_idx < 16:
            cue = "Projected / louder (like music is playing)"
        else:
            cue = "Quick / slightly breathless mid-set delivery"
        return f"Say \"{disp}\" only — {cue} (rep {rep_idx + 1})"

    def start_wake_enrollment(self, phrase: str, target_reps: int = 20) -> dict[str, Any]:
        clean = re.sub(r"\s+", " ", str(phrase or "").strip().lower())
        if not clean:
            raise ValueError("Wake phrase is required")
        slug = wake_phrase_slug(clean)
        base_root = self._root_dir if self._root_dir is not None else Path(r"S:\ArmoryCam")
        enroll_dir = base_root / "oww_training" / slug / "user_positives"
        enroll_dir.mkdir(parents=True, exist_ok=True)
        reps = max(1, min(60, int(target_reps or 20)))
        with self.lock:
            self._enroll_active = True
            self._enroll_phrase = clean
            self._enroll_slug = slug
            self._enroll_dir = enroll_dir
            self._enroll_target_reps = reps
            self._enroll_session_count = 0
            self._enroll_seq = 0
            self._enroll_last_file = ""
            self._enroll_started_ms = int(time.time() * 1000)
            self._enroll_last_capture_mono = 0.0
            self._enroll_last_event = f"Mic armed — say \"{format_wake_display(clean)}\" after each chime"
            self.armed_until_ms = 0
            self._oww_awaiting_cmd = False
            self._armed_by_manual_wake = False
            self._rescue_active = False
            self._rescue_chunks.clear()
            self._rescue_post_samples = 0
            self._enroll_detector.reset()
            self._bump_status_locked()
            return self.wake_enrollment_status()

    def stop_wake_enrollment(self) -> dict[str, Any]:
        with self.lock:
            was_active = self._enroll_active
            self._enroll_active = False
            self._enroll_detector.reset()
            if self._oww_spotter is not None and hasattr(self._oww_spotter, "reset"):
                try:
                    self._oww_spotter.reset()
                except Exception:
                    pass
            self._reset_ref_oww_spotter()
            if was_active and not self._enroll_last_event.startswith("Completed"):
                self._enroll_last_event = f"Stopped ({self._enroll_session_count}/{self._enroll_target_reps} captured this session)"
            self._bump_status_locked()
            return self.wake_enrollment_status()

    def wake_enrollment_status(self) -> dict[str, Any]:
        with self.lock:
            phrase = self._enroll_phrase or self.cfg.wake_word
            cnt = int(self._enroll_session_count)
            tgt = int(self._enroll_target_reps)
            prompt = (
                self._enroll_prompt_for_rep(min(cnt, max(0, tgt - 1)), phrase)
                if self._enroll_active
                else (self._enroll_last_event or f"Ready to record {tgt} reps of \"{format_wake_display(phrase)}\"")
            )
            return {
                "active": bool(self._enroll_active),
                "phrase": phrase,
                "slug": self._enroll_slug or wake_phrase_slug(phrase),
                "sessionCaptured": cnt,
                "targetReps": tgt,
                "prompt": prompt,
                "lastEvent": self._enroll_last_event,
                "lastFile": self._enroll_last_file,
                "startedMs": self._enroll_started_ms,
                "rms": round(float(self._detector.latest_rms), 5),
                "vad": round(float(self._detector.latest_vad), 3),
                "listening": bool(self.listening),
                "micError": self.last_error,
            }

    def _handle_enrolled_utterance(self, utt: np.ndarray) -> None:
        arr = np.asarray(utt, dtype=np.float32).reshape(-1)
        if arr.size == 0:
            return
        peak = float(np.max(np.abs(arr)))
        if peak < 0.015:
            with self.lock:
                self._enroll_last_event = "Too quiet — speak closer or louder toward S330"
            return
        pad = int(0.080 * SAMPLE_RATE_16K)
        nz = np.flatnonzero(np.abs(arr) >= peak * 0.025)
        if nz.size == 0:
            return
        s = max(0, int(nz[0]) - pad)
        e = min(arr.size, int(nz[-1]) + pad)
        trimmed = arr[s:e].copy()
        dur = float(trimmed.size) / float(SAMPLE_RATE_16K)
        if dur < 0.25:
            with self.lock:
                self._enroll_last_event = f"Too short ({dur:.2f}s) — say full wake phrase"
            return
        if dur > 2.45:
            with self.lock:
                self._enroll_last_event = f"Too long ({dur:.2f}s) — say ONLY the wake phrase"
            return

        completed_target = False
        with self.lock:
            if not self._enroll_active or self._enroll_dir is None:
                return
            enroll_dir = self._enroll_dir
            self._enroll_seq += 1
            seq = self._enroll_seq
            ts = int(time.time() * 1000)
            fname = f"dave_{ts}_{seq:02d}.wav"
            out_path = enroll_dir / fname
            tmp_path = enroll_dir / f".{fname}.tmp"

        wav_bytes = encode_pcm16_wav_bytes(trimmed, SAMPLE_RATE_16K)
        enroll_dir.mkdir(parents=True, exist_ok=True)
        tmp_path.write_bytes(wav_bytes)
        tmp_path.replace(out_path)

        with self.lock:
            self._enroll_session_count += 1
            n = self._enroll_session_count
            tgt = self._enroll_target_reps
            self._enroll_last_file = fname
            self._enroll_last_capture_mono = time.monotonic()
            self._mute_until_mono = max(self._mute_until_mono, time.monotonic() + 0.55)
            self._enroll_detector.reset()
            if n >= tgt:
                self._enroll_active = False
                completed_target = True
                self._enroll_last_event = f"Completed {n}/{tgt} reps! Ready to Train & Deploy."
            else:
                self._enroll_last_event = f"Saved rep {n}/{tgt} ({dur:.2f}s)"
            self._bump_status_locked()

        if completed_target:
            self.play_commit_chime()
        else:
            self.play_ready_chime()

    def reload_oww_model(self, phrase: str | None = None) -> dict[str, Any]:
        with self.lock:
            target = re.sub(r"\s+", " ", str(phrase or self.cfg.wake_word).strip().lower()) or self.cfg.wake_word
            if self._custom_wake_spotter and self._custom_ref_wake_spotter:
                return self.status_dict()
            extra_models = tuple(resolve_oww_model_name(w) for w in self.cfg.extra_wake_words)
            if not self._custom_wake_spotter:
                self._oww_spotter = OpenWakeWordSpotter(
                    models_dir=self._models_dir,
                    model_name=resolve_oww_model_name(target),
                    extra_model_names=extra_models,
                    threshold=self.cfg.wake_threshold,
                )
            if not self._custom_ref_wake_spotter and not self._custom_wake_spotter:
                self._ref_oww_spotter = OpenWakeWordSpotter(
                    models_dir=self._models_dir,
                    model_name=resolve_oww_model_name(target),
                    extra_model_names=extra_models,
                    threshold=self.cfg.ref_veto_threshold,
                    cooldown_sec=0.0,
                )
            self._oww_loading = False
            if self._started and self.cfg.enabled and self.cfg.wake_engine == "openwakeword":
                self._ensure_model_loading_locked()
            self._bump_status_locked()
            return self.status_dict()

    def _update_meter_from_frame(
        self,
        pcm16: np.ndarray,
        *,
        vad_val: float = 0.0,
        aec_active: bool = False,
        now_mono: float | None = None,
    ) -> None:
        if self._meter_clients <= 0 or pcm16.size == 0:
            return
        t = time.monotonic() if now_mono is None else float(now_mono)
        if (t - self._meter_last_push_mono) < 0.030:
            return
        arr = np.asarray(pcm16, dtype=np.float32).reshape(-1)
        rms = float(np.sqrt(np.mean(arr * arr)))
        peak = float(np.max(np.abs(arr)))
        db = round(max(-72.0, 20.0 * math.log10(max(rms, 1e-6))), 1)
        pk = round(max(-72.0, 20.0 * math.log10(max(peak, 1e-6))), 1)
        if arr.size >= VAD_FRAME_SAMPLES:
            win = arr[-VAD_FRAME_SAMPLES:] * self._meter_hann
        else:
            padded = np.zeros(VAD_FRAME_SAMPLES, dtype=np.float32)
            padded[-arr.size :] = arr
            win = padded * self._meter_hann
        mag = np.abs(np.fft.rfft(win)) / 256.0
        bands: list[int] = []
        for b0, b1 in self._meter_band_slices:
            seg = mag[b0:b1]
            b_rms = float(np.sqrt(np.mean(seg * seg))) if seg.size else 0.0
            b_db = 20.0 * math.log10(max(b_rms, 1e-6))
            bands.append(int(max(0, min(100, round(((b_db + 72.0) / 60.0) * 100.0)))))
        erle = float(getattr(self._aec, "last_erle_db", 0.0) or 0.0) if aec_active else 0.0
        snap = {
            "db": db,
            "pk": pk,
            "rms": round(rms, 5),
            "vad": round(float(vad_val), 3),
            "ws": round(float(getattr(self._oww_spotter, "latest_score", 0.0) or 0.0), 3),
            "aec": bool(aec_active),
            "erle": round(erle, 1),
            "listening": bool(self.listening),
            "enrolling": bool(self._enroll_active),
            "b": bands,
        }
        with self._meter_lock:
            self._meter_last_push_mono = t
            self._meter_snap = snap
            self._meter_seq += 1
            self._meter_cond.notify_all()

    def subscribe_meter_sse(self):
        """Stream ~30 Hz 24-band FFT spectrum + dBFS VU snapshots for the Console live analyzer."""
        with self._meter_lock:
            self._meter_clients += 1
            last_seq = -1
        try:
            while not self._stop_event.is_set():
                with self._meter_lock:
                    if self._meter_seq == last_seq:
                        self._meter_cond.wait(timeout=0.25)
                    if self._stop_event.is_set():
                        break
                    if self._meter_seq != last_seq:
                        last_seq = self._meter_seq
                        payload = dict(self._meter_snap)
                    else:
                        payload = {
                            "db": -72.0,
                            "pk": -72.0,
                            "rms": 0.0,
                            "vad": 0.0,
                            "ws": 0.0,
                            "aec": False,
                            "erle": 0.0,
                            "listening": bool(self.listening),
                            "enrolling": bool(self._enroll_active),
                            "b": [0] * 24,
                        }
                yield f"data: {json.dumps(payload, separators=(',', ':'))}\n\n".encode("utf-8")
        finally:
            with self._meter_lock:
                self._meter_clients = max(0, self._meter_clients - 1)

    def _bump_status_locked(self) -> None:
        self.seq += 1
        self._cond.notify_all()

    def _effective_wake_word_locked(self) -> str:
        if self.cfg.wake_engine == "openwakeword":
            return (self.cfg.wake_word or "hey jarvis").strip().lower() or "hey jarvis"
        return (self.context_wake_word or self.cfg.wake_word or "armory").strip().lower() or "armory"

    def is_ready(self) -> bool:
        with self.lock:
            return self._asr_transcribe_fn is not None or self._model is not None

    def status_dict(self, include_devices: bool = False) -> dict[str, Any]:
        self._expire_stale_context_if_needed()
        devs_snap = list_audio_devices() if include_devices else None
        in_dev = resolve_audio_device("in", self.cfg.device_match, devs_snap) if devs_snap is not None else None
        out_dev = resolve_audio_device("out", self.cfg.speaker_match, devs_snap) if devs_snap is not None else None
        now_ms = int(time.time() * 1000)
        now_mono = time.monotonic()
        with self.lock:
            ready = self._asr_transcribe_fn is not None or self._model is not None
            dev_label = self._stream_dev_name or (in_dev["name"] if in_dev else self.cfg.device_match)
            test_rem = max(0, int(round(self.test_listen_until_mono - now_mono)))
            out: dict[str, Any] = {
                "enabled": bool(self.cfg.enabled),
                "ready": bool(ready),
                "loading": bool(self._model_loading),
                "listening": bool(self.listening),
                "armed": now_ms < self.armed_until_ms,
                "wantCapture": self.should_capture_now(now_mono),
                "listenMode": self.cfg.listen_mode,
                "modelSize": self.cfg.model_size,
                "asrDevice": self._model_device,
                "parakeetReady": bool(self._parakeet.ready),
                "cohereNanoReady": bool(self._cohere_nano.ready),
                "wakeWord": self._effective_wake_word_locked(),
                "extraWakeWords": list(self.cfg.extra_wake_words),
                "wakeEngine": self.cfg.wake_engine,
                "owwReady": bool(self._oww_spotter is not None and getattr(self._oww_spotter, "ready", False)),
                "owwModels": list(getattr(self._oww_spotter, "_model_keys", [])),
                "wakeScore": round(float(getattr(self._oww_spotter, "latest_score", 0.0) or 0.0), 3),
                "effectiveWakeThreshold": round(self._effective_oww_threshold(), 2),
                "idleTvGuardActive": bool(not (self.context_active or self.wallboard_active) and self._is_tv_audio_active()),
                "nightModeActive": self._is_night_mode_active(),
                "wakeDuckHeld": bool(self._wake_duck_held),
                "hotMicActive": bool(self._hot_mic_last_mono > 0.0 and (now_mono - self._hot_mic_last_mono) < 1.5),
                "device": dev_label,
                "hostApi": self._stream_host_api or (in_dev["hostApi"] if in_dev else ""),
                "speaker": out_dev["name"] if out_dev else self.cfg.speaker_match,
                "speakerReadback": bool(self.cfg.speaker_readback),
                "roomCommandReadback": bool(self.cfg.room_command_readback),
                "ttsVoice": self.cfg.tts_voice,
                "ttsDevice": getattr(self._tts, "kokoro_device", ""),
                "setCommitMode": self.cfg.set_commit_mode,
                "sseClients": self.sse_clients,
                "contextActive": self.context_active,
                "wallboardActive": self.wallboard_active,
                "testRemainingSec": test_rem,
                "rms": round(float(self._detector.latest_rms), 5),
                "vad": round(float(self._detector.latest_vad), 3),
                "aec": self._aec.status_dict(),
                "refVeto": self._ref_veto_status_dict(now_mono),
                "error": self._model_error or self.last_error,
                "config": self.cfg.to_dict(),
                "recent": list(self.recent_transcripts),
                "abSummary": self.ab.summary_dict(),
                "enrollmentActive": bool(self._enroll_active),
            }
            if devs_snap is not None:
                out["devices"] = devs_snap
            return out

    # ---------- SSE broadcast & ack ----------

    def _emit_transcript(
        self,
        transcript: str,
        latency_ms: int,
        force_emit: bool = False,
        *,
        from_oww: bool = False,
        from_rescue: bool = False,
        rescue_score: float = 0.0,
        source: str = "mic",
        oww_score: float | None = None,
        aec_active_at_wake: bool | None = None,
        oww_followup: bool = False,
        asr_stage: str = "",
        alt_transcript: str = "",
    ) -> dict[str, Any]:
        clean = re.sub(r"\s+", " ", transcript or "").strip()
        alt_clean = re.sub(r"\s+", " ", alt_transcript or "").strip()
        now_ms = int(time.time() * 1000)
        src_clean = str(source or "mic").strip().lower() or "mic"
        borderline_dropped = False
        lone_wake_entry: dict[str, Any] | None = None
        awaiting_lookup_active = False
        awaiting_lookup_prefix = "look up"
        with self.lock:
            wake = self._effective_wake_word_locked()
            all_wakes = (wake, *self.cfg.extra_wake_words)
            triggered_wake = self._last_oww_wake_word if from_oww else ""
            was_armed = now_ms < self.armed_until_ms
            was_manual_wake = bool(self._armed_by_manual_wake and (was_armed or self._oww_awaiting_cmd))
            log_source = src_clean if src_clean != "mic" else ("manual_wake" if was_manual_wake else "mic")
            has_wake = matches_any_wake_word(clean, all_wakes)
            if now_ms < self._awaiting_lookup_query_until_ms:
                awaiting_lookup_active = True
                awaiting_lookup_prefix = self._awaiting_lookup_prefix or "look up"
            promoted_followup = False
            promoted_idle_local = False
            if from_rescue:
                # Two-Tier Silent Rescue Gate: STRICT confirmation required — must match wake word
                # AND contain a concise, non-hallucinated gym command tail (or be an armed lone-wake follow-up,
                # or a local room command inside the 3s silent continuation window after high-confidence idle OWW).
                # Explicit web lookups ("Hey Jarvis, look up/google/search ...") are allowed longer query tails.
                cmd_tail = strip_any_wake_word(clean, all_wakes) if has_wake else ""
                tail_words = re.findall(r"[a-z0-9]+", cmd_tail.lower())
                is_lookup_rescue = False
                if self._local_command_matcher is not None:
                    try:
                        lk = str(self._local_command_matcher(clean) or "")
                        is_lookup_rescue = lk.startswith("lookup:")
                    except Exception:
                        is_lookup_rescue = False
                max_rescue_words = 28 if (is_lookup_rescue or awaiting_lookup_active) else 9
                if not has_wake and (self._oww_followup_after_lone_wake or awaiting_lookup_active) and (
                    was_armed or awaiting_lookup_active
                ):
                    cand_words = re.findall(r"[a-z0-9]+", clean.lower())
                    if cand_words and len(cand_words) <= max_rescue_words and not is_hallucination(clean):
                        cmd_tail = clean
                        tail_words = cand_words
                        promoted_followup = True
                elif (
                    not has_wake
                    and now_ms < self._idle_local_grace_until_ms
                    and not (self.context_active or self.wallboard_active)
                    and self._local_command_handler is not None
                ):
                    cand_words = re.findall(r"[a-z0-9]+", clean.lower())
                    if cand_words and len(cand_words) <= max_rescue_words and not is_hallucination(clean):
                        cmd_tail = clean
                        tail_words = cand_words
                        promoted_idle_local = True
                if (
                    (not has_wake and not promoted_followup and not promoted_idle_local)
                    or not cmd_tail
                    or not tail_words
                    or len(tail_words) > max_rescue_words
                    or is_hallucination(cmd_tail)
                ):
                    self._log_voice_event(
                        "utterance",
                        {
                            "tier": "tier2_rescue",
                            "source": log_source,
                            "utteranceTsMs": now_ms,
                            "emitted": False,
                            "rescueDropped": True,
                            "transcript": clean,
                            "latencyMs": int(latency_ms),
                            "rescueScore": round(float(rescue_score), 3),
                        },
                    )
                    return {
                        "id": 0,
                        "tsMs": now_ms,
                        "transcript": clean,
                        "wakeMatched": False,
                        "emitted": False,
                        "rescueDropped": True,
                        "latencyMs": int(latency_ms),
                        "ackText": "",
                    }
                if not promoted_idle_local:
                    self.armed_until_ms = 0
                    self._oww_awaiting_cmd = False
                    self._oww_followup_after_lone_wake = False
                    self._awaiting_lookup_query_until_ms = 0
                    self._armed_by_manual_wake = False
                    self._detector.clear_next_window()
                if (
                    awaiting_lookup_active
                    and not is_cancel_command(cmd_tail, wake)
                    and not re.match(
                        r"^(?:please\s+)?(?:(?:do\s+a\s+)?deep\s+(?:search|lookup|google)|research|think\s+(?:hard|harder|deeper)|dig\s+deeper|look\s*up|search|web\s+search|google|ask\s+(?:google|gemini))\b",
                        cmd_tail,
                        re.IGNORECASE,
                    )
                ):
                    cmd_tail = f"{awaiting_lookup_prefix} {cmd_tail}".strip()
                display_clean = f"{format_wake_display(wake)}, {cmd_tail}"
                sse_clean = display_clean
                sse_wake = wake
                has_wake = True
                emitted = True
                self.log.info(
                    "Two-Tier Silent Rescue caught (score=%.3f, %dms): %s",
                    float(rescue_score),
                    int(latency_ms),
                    display_clean,
                )
            elif from_oww:
                self._oww_in_flight_until_ms = 0
                if (
                    not force_emit
                    and src_clean == "mic"
                    and not was_manual_wake
                    and not oww_followup
                    and oww_score is not None
                    and float(oww_score) < BORDERLINE_OWW_VERIFY_THRESHOLD
                    and not has_wake
                ):
                    self.armed_until_ms = 0
                    self._oww_awaiting_cmd = False
                    self._armed_by_manual_wake = False
                    self._oww_followup_after_lone_wake = False
                    borderline_dropped = True
                    emitted = False
                    display_clean = clean
                    sse_clean = clean
                    sse_wake = wake
                else:
                    cmd_tail = strip_any_wake_word(clean, all_wakes)
                    if not cmd_tail:
                        self._oww_followup_after_lone_wake = True
                        self._awaiting_lookup_query_until_ms = 0
                        self.armed_until_ms = now_ms + max(ARM_WINDOW_MS, 10_500)
                        self._oww_awaiting_cmd = True
                        self._oww_in_flight_until_ms = 0
                        self._detector.configure_next_window(max_sec=10.0, end_silence_ms=700)
                        self._bump_status_locked()
                        emitted = False
                        display_clean = clean
                        sse_clean = clean
                        sse_wake = wake
                        # User said lone "Hey Jarvis" and paused; keep armed + Denon ducked waiting for the command!
                        lone_wake_entry = {
                            "id": 0,
                            "tsMs": now_ms,
                            "transcript": clean,
                            "wakeMatched": True,
                            "emitted": False,
                            "awaitingCommand": True,
                            "latencyMs": int(latency_ms),
                            "ackText": "",
                        }
                    else:
                        self.armed_until_ms = 0
                        self._oww_awaiting_cmd = False
                        self._armed_by_manual_wake = False
                        self._oww_followup_after_lone_wake = False
                        self._awaiting_lookup_query_until_ms = 0
                        self._detector.clear_next_window()
                        if (
                            awaiting_lookup_active
                            and not is_cancel_command(cmd_tail, wake)
                            and not re.match(
                                r"^(?:please\s+)?(?:(?:do\s+a\s+)?deep\s+(?:search|lookup|google)|research|think\s+(?:hard|harder|deeper)|dig\s+deeper|look\s*up|search|web\s+search|google|ask\s+(?:google|gemini))\b",
                                cmd_tail,
                                re.IGNORECASE,
                            )
                        ):
                            cmd_tail = f"{awaiting_lookup_prefix} {cmd_tail}".strip()
                            if alt_clean:
                                alt_tail = strip_any_wake_word(alt_clean, all_wakes) or alt_clean
                                if not re.match(
                                    r"^(?:please\s+)?(?:(?:do\s+a\s+)?deep\s+(?:search|lookup|google)|research|think\s+(?:hard|harder|deeper)|dig\s+deeper|look\s*up|search|web\s+search|google|ask\s+(?:google|gemini))\b",
                                    alt_tail,
                                    re.IGNORECASE,
                                ):
                                    alt_clean = f"{format_wake_display(wake)}, {awaiting_lookup_prefix} {alt_tail}".strip()
                        display_clean = f"{format_wake_display(wake)}, {cmd_tail}"
                        sse_clean = display_clean
                        sse_wake = wake
                        has_wake = True
                        emitted = True
            else:
                if has_wake:
                    tail_norm = strip_any_wake_word(clean, all_wakes)
                    display_clean = f"{format_wake_display(wake)}, {tail_norm}" if tail_norm else clean
                else:
                    display_clean = clean
                sse_clean = display_clean
                sse_wake = wake
                emitted = bool(clean) and (force_emit or has_wake or was_armed)
            if emitted and not force_emit and (from_oww or from_rescue):
                norm_cmd = re.sub(r"[^a-z0-9]+", " ", strip_any_wake_word(display_clean, all_wakes).lower()).strip()
                now_mono_dedup = time.monotonic()
                if (
                    norm_cmd
                    and norm_cmd == self._last_emitted_norm
                    and (now_mono_dedup - self._last_emitted_mono) < 3.0
                ):
                    self._log_voice_event(
                        "utterance",
                        {
                            "tier": ("tier2_rescue" if from_rescue else "tier1_oww"),
                            "source": log_source,
                            "utteranceTsMs": now_ms,
                            "emitted": False,
                            "dedupDropped": True,
                            "transcript": display_clean,
                            "latencyMs": int(latency_ms),
                            "rescueScore": round(float(rescue_score), 3) if from_rescue else 0.0,
                        },
                    )
                    return {
                        "id": 0,
                        "tsMs": now_ms,
                        "transcript": display_clean,
                        "wakeMatched": True,
                        "emitted": False,
                        "dedupDropped": True,
                        "latencyMs": int(latency_ms),
                        "ackText": "",
                    }
                if norm_cmd:
                    self._last_emitted_norm = norm_cmd
                    self._last_emitted_mono = now_mono_dedup
            local_handler = self._local_command_handler if (emitted and lone_wake_entry is None) else None

        if emitted:
            with self._ref_veto_lock:
                self._pending_wake_ref_snap = None

        if lone_wake_entry is not None:
            with self._ref_veto_lock:
                self._pending_wake_ref_snap = None
            self._extend_wake_duck(11.5, hold_listen_level=True)
            return lone_wake_entry

        if borderline_dropped:
            with self._ref_veto_lock:
                learn_snap = self._pending_wake_ref_snap
                self._pending_wake_ref_snap = None
            if not was_manual_wake and src_clean == "mic":
                self._maybe_learn_false_duck_song(learn_snap, transcript=clean, reason="borderline_no_wake")
            self._release_wake_duck_async()
            self._log_voice_event(
                "utterance",
                {
                    "tier": "tier1_oww",
                    "source": log_source,
                    "utteranceTsMs": now_ms,
                    "emitted": False,
                    "borderlineDropped": True,
                    "reason": "borderline_no_wake",
                    "transcript": clean,
                    "owwScore": round(float(oww_score), 3) if oww_score is not None else 0.0,
                    "latencyMs": int(latency_ms),
                },
            )
            return {
                "id": 0,
                "tsMs": now_ms,
                "transcript": clean,
                "wakeMatched": False,
                "emitted": False,
                "borderlineDropped": True,
                "latencyMs": int(latency_ms),
                "ackText": "",
            }

        show_running = self._is_show_active()
        replay_running = self._is_replay_active()
        skip_silent_cancel_for_replay = replay_running and is_bare_cancel_action(display_clean, wake)
        if emitted and not show_running and not skip_silent_cancel_for_replay and is_cancel_command(display_clean, wake):
            with self.lock:
                self.armed_until_ms = 0
                self._oww_awaiting_cmd = False
                self._oww_in_flight_until_ms = 0
                self._armed_by_manual_wake = False
                self._oww_followup_after_lone_wake = False
                self._awaiting_lookup_query_until_ms = 0
                self._idle_local_grace_until_ms = 0
                self._didnt_catch_streak = 0
                self._detector.clear_next_window()
                self._detector.reset()
                self._aec_vad_detector.reset()
                if self._oww_spotter is not None:
                    self._oww_spotter.reset()
                self._reset_ref_oww_spotter()
                self.event_seq += 1
                ev_id = self.event_seq
                entry = {
                    "id": ev_id,
                    "tsMs": now_ms,
                    "transcript": display_clean,
                    "wakeMatched": has_wake,
                    "emitted": False,
                    "localHandled": True,
                    "cancelled": True,
                    "latencyMs": int(latency_ms),
                    "ackText": "",
                }
                self.recent_transcripts.appendleft(entry)
                if self.sse_clients > 0:
                    self._events.append({
                        "type": "disarm",
                        "id": ev_id,
                        "tsMs": now_ms,
                    })
                    self.seq += 1
                    self._cond.notify_all()
                self._bump_status_locked()
            self._cancel_wake_duck_release_timer()
            self._release_wake_duck_async()
            self._log_voice_event(
                "utterance",
                {
                    "tier": ("tier2_rescue" if from_rescue else ("tier1_oww" if from_oww else "whisper")),
                    "source": log_source,
                    "utteranceTsMs": now_ms,
                    "emitted": False,
                    "localHandled": True,
                    "cancelled": True,
                    "transcript": display_clean,
                    "ackText": "",
                    "latencyMs": int(latency_ms),
                    "rescueScore": round(float(rescue_score), 3) if from_rescue else 0.0,
                },
            )
            return entry

        def _is_close_gym_cmd(text_in: str, res_in: dict[str, Any] | None = None) -> bool:
            if isinstance(res_in, dict) and res_in.get("handled"):
                tgt = str(res_in.get("target") or "").strip().lower()
                act = str(res_in.get("action") or "").strip().lower()
                if tgt == "close_gym" or (tgt == "gym" and act == "off"):
                    return True
            if not text_in:
                return False
            matcher = self._local_command_matcher
            if matcher is not None:
                try:
                    k = str(matcher(text_in) or "").strip().lower()
                    if "close_gym" in k or k.endswith(":gym:off"):
                        return True
                except Exception:
                    pass
                return False
            tail_low = re.sub(r"[^a-z0-9\s]", " ", strip_any_wake_word(text_in, all_wakes).lower())
            tail_low = re.sub(r"\s+", " ", tail_low).strip()
            return bool(re.match(r"^(?:close|shut\s*down|turn\s+off)\s+(?:the\s+)?gym$|^gym\s+off$", tail_low))

        def _cancel_or_end_wake_duck_for_shutdown(*, after_standby: bool = False) -> None:
            self._cancel_wake_duck_release_timer()
            with self.lock:
                was_held = self._wake_duck_held
                self._wake_duck_held = False
                self._release_wake_duck_on_play_done = False
                cancel_fn = self._wake_duck_cbs.get("cancel")
                end_fn = self._wake_duck_cbs.get("end")
            if not was_held:
                return
            if callable(cancel_fn):
                try:
                    cancel_fn()
                except Exception:
                    pass
            elif not after_standby and callable(end_fn):
                try:
                    end_fn()
                except Exception:
                    pass

        local_res: dict[str, Any] | None = None
        if local_handler is not None:
            if not show_running and _is_close_gym_cmd(display_clean):
                # End/cancel wake duck immediately BEFORE close_gym sends PWSTANDBY so Denon never restores volume afterward.
                _cancel_or_end_wake_duck_for_shutdown(after_standby=False)
            with self.lock:
                self._last_local_meta = {
                    "source": log_source,
                    "latencyMs": int(latency_ms),
                    "tsMs": now_ms,
                    **({"altTranscript": alt_clean} if alt_clean else {}),
                }
            try:
                if show_running:
                    # While a show is active, allow explicit stop commands or preempting with another show.
                    cand = local_handler(display_clean)
                    if isinstance(cand, dict) and cand.get("handled") and (
                        cand.get("action") == "stop"
                        or (cand.get("target") == "show" and cand.get("action") == "fire")
                    ):
                        local_res = cand
                else:
                    local_res = local_handler(display_clean)
            except Exception as exc:
                self.log.debug("Local voice command handler error: %s", exc)
                local_res = None

        if show_running and not (isinstance(local_res, dict) and local_res.get("handled")):
            self._release_wake_duck_async()
            self._log_voice_event(
                "utterance",
                {
                    "tier": ("tier2_rescue" if from_rescue else ("tier1_oww" if from_oww else "whisper")),
                    "source": log_source,
                    "utteranceTsMs": now_ms,
                    "emitted": False,
                    "suppressedDuringShow": True,
                    "transcript": display_clean,
                    "latencyMs": int(latency_ms),
                },
            )
            return {
                "id": 0,
                "tsMs": now_ms,
                "transcript": display_clean,
                "wakeMatched": False,
                "emitted": False,
                "suppressedDuringShow": True,
                "latencyMs": int(latency_ms),
                "ackText": "",
            }

        if promoted_idle_local and not (isinstance(local_res, dict) and local_res.get("handled")):
            self._log_voice_event(
                "utterance",
                {
                    "tier": "tier2_rescue",
                    "source": log_source,
                    "utteranceTsMs": now_ms,
                    "emitted": False,
                    "rescueDropped": True,
                    "reason": "idle_local_grace_non_local",
                    "transcript": clean,
                    "latencyMs": int(latency_ms),
                    "rescueScore": round(float(rescue_score), 3),
                },
            )
            return {
                "id": 0,
                "tsMs": now_ms,
                "transcript": clean,
                "wakeMatched": False,
                "emitted": False,
                "rescueDropped": True,
                "latencyMs": int(latency_ms),
                "ackText": "",
            }

        if isinstance(local_res, dict) and local_res.get("handled"):
            cue_kind = str(local_res.get("cue") or "").strip().lower()
            speech_txt = str(local_res.get("speech") or "").strip()
            ack_txt = str(local_res.get("ackText") or speech_txt or "Done").strip()
            also_sse = bool(local_res.get("alsoEmitSse"))
            always_rb = bool(local_res.get("alwaysReadback"))
            allow_repeat = bool(local_res.get("allowRepeat"))
            await_lookup = bool(local_res.get("awaitLookupQuery"))
            voice_override = str(local_res.get("voice") or "").strip() or None
            raw_nums_beat1 = bool(local_res.get("rawNumbers"))
            no_cache_beat1 = bool(local_res.get("noCache"))
            follow_up_fn = local_res.get("followUpFn") if callable(local_res.get("followUpFn")) else None
            with self.lock:
                if await_lookup:
                    self.armed_until_ms = now_ms + 14_000
                    self._oww_awaiting_cmd = True
                    self._oww_in_flight_until_ms = 0
                    self._armed_by_manual_wake = False
                    self._oww_followup_after_lone_wake = True
                    self._awaiting_lookup_query_until_ms = now_ms + 14_000
                    self._awaiting_lookup_prefix = str(local_res.get("prefix") or "look up").strip() or "look up"
                    self._detector.configure_next_window(max_sec=12.0, end_silence_ms=900)
                else:
                    self.armed_until_ms = 0
                    self._oww_awaiting_cmd = False
                    self._oww_in_flight_until_ms = 0
                    self._armed_by_manual_wake = False
                    self._oww_followup_after_lone_wake = False
                    self._awaiting_lookup_query_until_ms = 0
                    self._detector.clear_next_window()
                self._idle_local_grace_until_ms = 0
                self._didnt_catch_streak = 0
                self.event_seq += 1
                ev_id = self.event_seq
                entry = {
                    "id": ev_id,
                    "tsMs": now_ms,
                    "transcript": display_clean,
                    "wakeMatched": has_wake,
                    "emitted": True,
                    "localHandled": True,
                    "latencyMs": int(latency_ms),
                    "ackText": ack_txt,
                }
                self.recent_transcripts.appendleft(entry)
                if also_sse:
                    evt = {
                        "type": "transcript",
                        "id": ev_id,
                        "tsMs": now_ms,
                        "transcript": sse_clean,
                        "candidates": [sse_clean],
                        "wakeWord": sse_wake,
                    }
                    self._events.append(evt)
                    self.seq += 1
                    self._cond.notify_all()
                do_readback = bool(
                    self.cfg.speaker_readback
                    and self.context_readback
                    and (always_rb or self.cfg.room_command_readback)
                )
            is_close_gym_res = _is_close_gym_cmd("", local_res)
            if await_lookup:
                self._extend_wake_duck(14.5, hold_listen_level=True)
                if self.cfg.speaker_readback and self.context_readback:
                    self.play_ready_chime()
            elif is_close_gym_res:
                # Never restore Denon volume after close_gym has issued PWSTANDBY.
                _cancel_or_end_wake_duck_for_shutdown(after_standby=True)
                if do_readback and speech_txt:
                    self.speak_confirmation(
                        speech_txt,
                        allow_repeat=allow_repeat,
                        voice=voice_override,
                        raw_numbers=raw_nums_beat1,
                        cache=not no_cache_beat1,
                    )
            elif do_readback and cue_kind == "record_chime":
                with self.lock:
                    if self._wake_duck_held:
                        self._release_wake_duck_on_play_done = True
                self._extend_wake_duck(5.0, hold_listen_level=False)
                if not self.play_record_chime():
                    self._release_wake_duck_async()
            elif do_readback and (speech_txt or local_res.get("beat1WavPath")) and follow_up_fn is not None:
                release_during_wait = bool(local_res.get("releaseDuckWhileWaiting"))
                with self.lock:
                    self._release_wake_duck_on_play_done = bool(release_during_wait)
                self._extend_wake_duck(10.0 if release_during_wait else 22.0, hold_listen_level=False)
                beat1_wav = local_res.get("beat1WavPath")
                beat1_ok = False
                if beat1_wav and self._started:
                    beat1_ok = self.enqueue_tts_wav_file(Path(str(beat1_wav)))
                if not beat1_ok and speech_txt:
                    beat1_ok = self.speak_confirmation(
                        speech_txt,
                        no_coalesce=True,
                        allow_repeat=True,
                        voice=voice_override,
                        raw_numbers=raw_nums_beat1,
                        cache=not no_cache_beat1,
                    )

                def _run_follow_up() -> None:
                    report_txt = ""
                    fu_voice = voice_override
                    fu_raw_nums = raw_nums_beat1
                    fu_no_cache = no_cache_beat1
                    fu_ack = ""
                    handled_audio = False
                    res_fu: Any = None
                    try:
                        res_fu = follow_up_fn()
                        if isinstance(res_fu, dict):
                            handled_audio = bool(res_fu.get("handledAudio"))
                            report_txt = str(res_fu.get("speech") or "").strip()
                            if str(res_fu.get("voice") or "").strip():
                                fu_voice = str(res_fu.get("voice") or "").strip()
                            if "rawNumbers" in res_fu:
                                fu_raw_nums = bool(res_fu.get("rawNumbers"))
                            if "noCache" in res_fu:
                                fu_no_cache = bool(res_fu.get("noCache"))
                            fu_ack = str(res_fu.get("ackText") or "").strip()
                        else:
                            report_txt = str(res_fu or "").strip()
                    except Exception as exc:
                        self.log.warning("Voice follow-up handler failed: %s", exc)
                    if fu_ack:
                        with self.lock:
                            entry["ackText"] = fu_ack
                            self._bump_status_locked()
                    if handled_audio:
                        with self.lock:
                            if self._wake_duck_held:
                                self._release_wake_duck_on_play_done = True
                            still_busy = bool(self._speaker_playing or not self._speaker_queue.empty())
                        if not still_busy:
                            self._schedule_wake_duck_release(delay_sec=0.4)
                        return
                    if report_txt:
                        duck_sec = max(8.0, min(32.0, 3.0 + 0.068 * len(report_txt)))
                        if release_during_wait:
                            self.reacquire_wake_duck(duck_sec)
                        else:
                            self._extend_wake_duck(duck_sec, hold_listen_level=False)
                        split_sents = bool(isinstance(res_fu, dict) and res_fu.get("splitSentences"))
                        chunks = [report_txt]
                        if split_sents and self._started and len(report_txt) >= 120:
                            raw_sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", report_txt) if s.strip()]
                            if len(raw_sents) >= 2:
                                merged: list[str] = []
                                for s_part in raw_sents:
                                    if merged and len(merged[-1]) < 35:
                                        merged[-1] = f"{merged[-1]} {s_part}"
                                    else:
                                        merged.append(s_part)
                                if len(merged) >= 2:
                                    chunks = merged
                        queued_any = False
                        for ch_txt in chunks:
                            if self.speak_confirmation(
                                ch_txt,
                                no_coalesce=True,
                                allow_repeat=True,
                                voice=fu_voice,
                                raw_numbers=fu_raw_nums,
                                cache=not fu_no_cache,
                            ):
                                queued_any = True
                        if queued_any:
                            with self.lock:
                                if self._wake_duck_held:
                                    self._release_wake_duck_on_play_done = True
                        else:
                            self._release_wake_duck_async()
                    else:
                        self._release_wake_duck_async()

                if not beat1_ok:
                    _run_follow_up()
                elif self._started:
                    threading.Thread(target=_run_follow_up, name="armory-voice-followup", daemon=True).start()
                else:
                    _run_follow_up()
            elif do_readback and speech_txt:
                with self.lock:
                    if self._wake_duck_held:
                        self._release_wake_duck_on_play_done = True
                duck_sec = max(6.0, min(14.0, 2.5 + 0.065 * len(speech_txt)))
                self._extend_wake_duck(duck_sec, hold_listen_level=False)
                if not self.speak_confirmation(
                    speech_txt,
                    allow_repeat=allow_repeat,
                    voice=voice_override,
                    raw_numbers=raw_nums_beat1,
                    cache=not no_cache_beat1,
                ):
                    self._release_wake_duck_async()
            else:
                self._release_wake_duck_async()
            self._log_voice_event(
                "utterance",
                {
                    "tier": ("tier2_rescue" if from_rescue else ("tier1_oww" if from_oww else "whisper")),
                    "source": log_source,
                    "utteranceTsMs": now_ms,
                    "emitted": True,
                    "localHandled": True,
                    **({"triggeredWake": triggered_wake} if triggered_wake else {}),
                    **({"idleLocalGrace": True} if promoted_idle_local else {}),
                    **({"asrStage": asr_stage} if asr_stage else {}),
                    "transcript": display_clean,
                    "ackText": ack_txt,
                    "latencyMs": int(latency_ms),
                    "rescueScore": round(float(rescue_score), 3) if from_rescue else 0.0,
                },
            )
            return entry

        with self.lock:
            is_app_cmd = looks_like_workout_app_command(
                display_clean,
                wake,
                replay_active=bool(self.context_active or self.wallboard_active or replay_running),
            )
        if from_rescue and not is_app_cmd:
            if promoted_followup:
                self._release_wake_duck_async()
            self._log_voice_event(
                "utterance",
                {
                    "tier": "tier2_rescue",
                    "source": log_source,
                    "utteranceTsMs": now_ms,
                    "emitted": False,
                    "rescueDropped": True,
                    "reason": "non_command",
                    "transcript": display_clean,
                    "latencyMs": int(latency_ms),
                    "rescueScore": round(float(rescue_score), 3),
                },
            )
            return {
                "id": 0,
                "tsMs": now_ms,
                "transcript": display_clean,
                "wakeMatched": False,
                "emitted": False,
                "rescueDropped": True,
                "latencyMs": int(latency_ms),
                "ackText": "",
            }

        with self.lock:
            ctx_active = bool(self.context_active or self.wallboard_active)
            tv_active = (
                bool(aec_active_at_wake)
                if aec_active_at_wake is not None
                else self._is_tv_audio_active()
            )
            is_mic_origin = (src_clean == "mic" and not force_emit and not was_manual_wake)
            drop_idle_reason = ""
            if emitted and is_mic_origin and not ctx_active:
                if tv_active:
                    if (
                        is_app_cmd
                        and from_oww
                        and oww_score is not None
                        and float(oww_score) >= 0.72
                    ):
                        drop_idle_reason = "idle_no_workout"
                    else:
                        drop_idle_reason = "idle_tv_non_local"
                elif not is_app_cmd and self._local_command_handler is not None:
                    drop_idle_reason = "idle_non_command"

            if drop_idle_reason:
                self.armed_until_ms = 0
                self._oww_awaiting_cmd = False
                self._armed_by_manual_wake = False
                self._oww_followup_after_lone_wake = False
                if (
                    drop_idle_reason == "idle_tv_non_local"
                    and from_oww
                    and not oww_followup
                    and oww_score is not None
                    and float(oww_score) >= 0.72
                    and self._local_command_handler is not None
                ):
                    self._idle_local_grace_until_ms = now_ms + 3000
            else:
                if emitted and not from_oww:
                    if has_wake and not any(has_command_tail(clean, w) for w in all_wakes):
                        self.armed_until_ms = now_ms + ARM_WINDOW_MS
                    elif has_wake or was_armed:
                        self.armed_until_ms = 0
                        self._armed_by_manual_wake = False

                self.event_seq += 1
                ev_id = self.event_seq
                entry = {
                    "id": ev_id,
                    "tsMs": now_ms,
                    "transcript": display_clean,
                    "wakeMatched": has_wake,
                    "emitted": emitted,
                    "latencyMs": int(latency_ms),
                    "ackText": "",
                }
                self.recent_transcripts.appendleft(entry)

                if emitted:
                    if any(has_command_tail(clean, w) for w in all_wakes) or was_armed or src_clean in ("armoryclicker", "armoryclicker_mic", "armoryclicker_espnow", "clicker", "bt_button"):
                        self._last_emitted_cmd_mono = time.monotonic()
                    evt = {
                        "type": "transcript",
                        "id": ev_id,
                        "tsMs": now_ms,
                        "transcript": sse_clean,
                        "candidates": [sse_clean],
                        "wakeWord": sse_wake,
                    }
                    self._events.append(evt)
                    self.seq += 1
                    self._cond.notify_all()
                    sse_count = self.sse_clients
                    do_alert = bool(self.cfg.speaker_readback and not force_emit)
                else:
                    sse_count = self.sse_clients
                    do_alert = False

        if drop_idle_reason:
            speak_no_workout = False
            if drop_idle_reason == "idle_no_workout":
                with self.lock:
                    now_mono = time.monotonic()
                    if (
                        self.cfg.speaker_readback
                        and (
                            self._last_idle_no_workout_warn_mono <= 0.0
                            or (now_mono - self._last_idle_no_workout_warn_mono) >= 15.0
                        )
                    ):
                        self._last_idle_no_workout_warn_mono = now_mono
                        speak_no_workout = True
                        if self._wake_duck_held:
                            self._release_wake_duck_on_play_done = True
            if speak_no_workout:
                self._extend_wake_duck(5.0)
                if not self.speak_confirmation("Start a workout first"):
                    self._release_wake_duck_async()
            else:
                self._release_wake_duck_async()
            ev_payload: dict[str, Any] = {
                "tier": ("tier2_rescue" if from_rescue else ("tier1_oww" if from_oww else "whisper")),
                "source": log_source,
                "utteranceTsMs": now_ms,
                "emitted": False,
                "idleDropped": True,
                "reason": drop_idle_reason,
                "transcript": display_clean,
                "latencyMs": int(latency_ms),
                "rescueScore": round(float(rescue_score), 3) if from_rescue else 0.0,
            }
            if oww_score is not None:
                ev_payload["owwScore"] = round(float(oww_score), 3)
            if asr_stage:
                ev_payload["asrStage"] = asr_stage
            self._log_voice_event("utterance", ev_payload)
            return {
                "id": 0,
                "tsMs": now_ms,
                "transcript": display_clean,
                "wakeMatched": bool(has_wake),
                "emitted": False,
                "idleDropped": True,
                "latencyMs": int(latency_ms),
                "ackText": "",
            }

        if emitted:
            if sse_count > 0:
                if not ctx_active and do_alert and is_app_cmd:
                    alert_txt = "Can't find session"
                    with self.lock:
                        entry["ackText"] = alert_txt
                        if self._wake_duck_held:
                            self._release_wake_duck_on_play_done = True
                    self._extend_wake_duck(2.5)
                    if not self.play_error_chime():
                        self._schedule_wake_duck_release(0.5)
                    elif not self._started:
                        self._release_wake_duck_sync()
                else:
                    if ctx_active and is_app_cmd and do_alert and not force_emit:
                        self._schedule_ack_watchdog(ev_id, display_clean, entry)
                    self._schedule_wake_duck_release(2.2 if ctx_active else 0.5)
            else:
                delivered = False
                if self.on_fallback_transcript is not None:
                    try:
                        delivered = bool(self.on_fallback_transcript(sse_clean))
                    except Exception:
                        delivered = False
                if not delivered and do_alert and is_app_cmd:
                    alert_txt = "App not connected"
                    with self.lock:
                        entry["ackText"] = alert_txt
                        if self._wake_duck_held:
                            self._release_wake_duck_on_play_done = True
                    self._extend_wake_duck(2.5)
                    if not self.play_error_chime():
                        self._schedule_wake_duck_release(0.5)
                    elif not self._started:
                        self._release_wake_duck_sync()
                else:
                    self._schedule_wake_duck_release(0.5)
        self._log_voice_event(
            "utterance",
            {
                "tier": ("tier2_rescue" if from_rescue else ("tier1_oww" if from_oww else "whisper")),
                "source": log_source,
                "utteranceTsMs": now_ms,
                "emitted": bool(emitted),
                "localHandled": False,
                "wakeMatched": bool(has_wake),
                **({"triggeredWake": triggered_wake} if triggered_wake else {}),
                **({"asrStage": asr_stage} if asr_stage else {}),
                "transcript": display_clean,
                "ackText": str(entry.get("ackText") or ""),
                "latencyMs": int(latency_ms),
                "rescueScore": round(float(rescue_score), 3) if from_rescue else 0.0,
            },
        )
        return entry

    def _cancel_pending_ack_timer_locked(self) -> None:
        if self._pending_ack_timer is not None:
            try:
                self._pending_ack_timer.cancel()
            except Exception:
                pass
            self._pending_ack_timer = None
        self._pending_ack_ev_id = 0

    def _schedule_ack_watchdog(self, ev_id: int, display_clean: str, entry: dict[str, Any]) -> None:
        timeout_sec = max(0.05, float(getattr(self, "_ack_timeout_sec", 3.2)))
        with self.lock:
            self._cancel_pending_ack_timer_locked()
            self._pending_ack_ev_id = ev_id

            def _on_timeout() -> None:
                speak_warn = False
                with self.lock:
                    if self._stop_event.is_set() or self._pending_ack_ev_id != ev_id or entry.get("ackText"):
                        return
                    self._pending_ack_ev_id = 0
                    self._pending_ack_timer = None
                    entry["ackText"] = "Phone didn't respond"
                    now_mono = time.monotonic()
                    if (
                        self.cfg.speaker_readback
                        and (self._last_no_ack_alert_mono <= 0.0 or (now_mono - self._last_no_ack_alert_mono) >= 10.0)
                    ):
                        self._last_no_ack_alert_mono = now_mono
                        speak_warn = True
                        if self._wake_duck_held:
                            self._release_wake_duck_on_play_done = True
                self._log_voice_event(
                    "ack_timeout",
                    {"evId": ev_id, "transcript": display_clean},
                )
                if speak_warn:
                    self._extend_wake_duck(5.0)
                    if not self.speak_confirmation("Phone didn't respond"):
                        self._schedule_wake_duck_release(0.5)
                    elif not self._started:
                        self._release_wake_duck_sync()

            t = threading.Timer(timeout_sec, _on_timeout)
            t.daemon = True
            self._pending_ack_timer = t
            t.start()

    def inject_transcript(self, transcript: str) -> dict[str, Any]:
        """Inject a transcript directly into the SSE stream (for testing / dashboard probe)."""
        return self._emit_transcript(transcript, latency_ms=0, force_emit=True, source="inject")

    def notify_pending_attach(self, count: int = 1) -> None:
        """Push a lightweight SSE wakeup so connected phones immediately pull pending-attach clips."""
        try:
            clean_count = max(1, int(count))
        except (TypeError, ValueError):
            clean_count = 1
        with self.lock:
            self.event_seq += 1
            ev_id = self.event_seq
            self._events.append({
                "type": "pending_attach",
                "id": ev_id,
                "tsMs": int(time.time() * 1000),
                "count": clean_count,
            })
            self.seq += 1
            self._cond.notify_all()

    def enqueue_remote_cmd(
        self,
        action: str,
        payload: dict[str, Any] | None = None,
        *,
        timeout_sec: float = 3.0,
    ) -> dict[str, Any]:
        """Dispatch an interactive Workout Remote command to the connected phone and wait for its ack."""
        clean_act = str(action or "").strip()
        if not clean_act:
            return {"ok": False, "connected": False, "error": "Missing remote command action"}
        clean_payload = dict(payload) if isinstance(payload, dict) else {}
        waiter_ev = threading.Event()
        waiter: dict[str, Any] = {"event": waiter_ev, "result": None}
        with self.lock:
            if self.sse_clients <= 0:
                return {
                    "ok": False,
                    "connected": False,
                    "error": "Phone not connected — open Armory Fit on your Pixel",
                }
            self.event_seq += 1
            ev_id = self.event_seq
            now_ms = int(time.time() * 1000)
            cmd_id = f"rc_{now_ms}_{ev_id}"
            self._pending_remote_cmds[cmd_id] = waiter
            self._events.append({
                "type": "remote_cmd",
                "id": ev_id,
                "tsMs": now_ms,
                "cmdId": cmd_id,
                "action": clean_act,
                "payload": clean_payload,
            })
            self.seq += 1
            self._cond.notify_all()

        acked = waiter_ev.wait(timeout=max(0.2, float(timeout_sec)))
        with self.lock:
            done_waiter = self._pending_remote_cmds.pop(cmd_id, waiter)
            res = done_waiter.get("result")
        if acked and isinstance(res, dict):
            return {"connected": True, "acked": True, "cmdId": cmd_id, **res}
        return {
            "ok": False,
            "connected": True,
            "acked": False,
            "timeout": True,
            "cmdId": cmd_id,
            "error": "Phone did not respond — wake Armory Fit on Pixel",
        }

    def resolve_remote_ack(self, cmd_id: str, result: dict[str, Any] | None = None) -> bool:
        """Complete a pending Workout Remote command waiter with the phone's execution result."""
        clean_id = str(cmd_id or "").strip()
        if not clean_id:
            return False
        clean_res = dict(result) if isinstance(result, dict) else {"ok": True}
        with self.lock:
            waiter = self._pending_remote_cmds.get(clean_id)
            if waiter is None:
                return False
            waiter["result"] = clean_res
            ev = waiter.get("event")
            if ev is not None:
                ev.set()
            return True

    def handle_ack(
        self,
        *,
        armed: bool | None = None,
        speech: str | None = None,
        text: str | None = None,
        kind: str | None = None,
        set_commit_mode: str | None = None,
    ) -> dict[str, Any]:
        now_ms = int(time.time() * 1000)
        clean_speech = str(speech or "").strip()
        is_warn_miss = (
            str(kind or "").strip().lower() == "warn"
            and (
                "didn't catch" in clean_speech.lower()
                or "didn't catch" in str(text or "").lower()
                or "didn’t catch" in str(text or "").lower()
            )
        )
        keep_ducked_for_retry = False
        need_begin_duck = False
        with self.lock:
            if armed is not True:
                self._cancel_pending_ack_timer_locked()
            if is_warn_miss and self._didnt_catch_streak < 2:
                self._didnt_catch_streak += 1
                keep_ducked_for_retry = True
                self.armed_until_ms = max(self.armed_until_ms, now_ms + 9_000)
                self._oww_awaiting_cmd = True
                self._release_wake_duck_on_play_done = False
                need_begin_duck = not self._wake_duck_held
                self._detector.reset()
                self._aec_vad_detector.reset()
                self._bump_status_locked()
            else:
                if not is_warn_miss:
                    self._didnt_catch_streak = 0
                if armed is True:
                    self.armed_until_ms = max(self.armed_until_ms, now_ms + ARM_WINDOW_MS)
                elif armed is False:
                    self.armed_until_ms = 0
            if text and self.recent_transcripts:
                cur_wake = self._effective_wake_word_locked()
                for item in self.recent_transcripts:
                    if item.get("emitted") and not item.get("ackText"):
                        if armed is True and has_command_tail(str(item.get("transcript") or ""), cur_wake):
                            continue
                        item["ackText"] = str(text)
                        break
            do_readback = bool(self.cfg.speaker_readback and self.context_readback)
            override_mode = str(set_commit_mode or "").strip().lower()
            commit_mode = override_mode if override_mode in ("chime", "voice") else self.cfg.set_commit_mode
            now_mono = time.monotonic()
            allow_arm_chime = bool(
                armed is True
                and not self._armed_by_manual_wake
                and not (self._using_oww_spotter() and self._wake_duck_held)
                and not (self._last_manual_wake_mono > 0 and (now_mono - self._last_manual_wake_mono) < 30.0)
                and not (self._last_emitted_cmd_mono > 0 and (now_mono - self._last_emitted_cmd_mono) < 15.0)
                and self.armed_until_ms > now_ms
            )

        if keep_ducked_for_retry:
            self._cancel_wake_duck_release_timer()
            if need_begin_duck:
                begin_fn = self._wake_duck_cbs.get("begin")
                if callable(begin_fn):
                    try:
                        res = begin_fn()
                        if isinstance(res, dict) and res.get("ducked"):
                            with self.lock:
                                self._wake_duck_held = True
                                self._release_wake_duck_on_play_done = False
                                self._bump_status_locked()
                            self._extend_wake_duck(10.0, hold_listen_level=True)
                    except Exception as exc:
                        self.log.debug("Retry wake duck begin error: %s", exc)
            else:
                self._extend_wake_duck(10.0, hold_listen_level=True)

        spoke = False
        chime_played = False
        will_play = False
        rec_arm_cue = is_record_arm_ack(text=text or "", speech=clean_speech)
        if do_readback:
            if rec_arm_cue:
                will_play = True
            elif is_set_commit_ack(text=text or "", kind=kind, speech=clean_speech):
                will_play = (commit_mode == "chime") or bool(clean_speech)
            elif clean_speech:
                will_play = True
        if will_play:
            self._cancel_wake_duck_release_timer()
            with self.lock:
                if keep_ducked_for_retry:
                    self._release_wake_duck_on_play_done = False
                elif self._wake_duck_held:
                    self._release_wake_duck_on_play_done = True
            self._extend_wake_duck(
                10.0 if keep_ducked_for_retry else 6.0,
                hold_listen_level=bool(keep_ducked_for_retry),
            )

        if do_readback:
            if rec_arm_cue:
                chime_played = self.play_record_chime()
                spoke = bool(chime_played)
            elif is_set_commit_ack(text=text or "", kind=kind, speech=clean_speech):
                if commit_mode == "chime":
                    chime_played = self.play_commit_chime()
                    spoke = bool(chime_played)
                elif clean_speech:
                    spoke = self.speak_confirmation(clean_speech, speed=1.10)
            elif clean_speech:
                spoke = self.speak_confirmation(clean_speech)
            elif allow_arm_chime:
                # Clicker/BT manual wakes already chimed in trigger_*; stale/late SSE arm acks must not double-chime.
                self.play_ready_chime()

        if not keep_ducked_for_retry:
            if not spoke and armed is not True:
                self._release_wake_duck_async()
            elif spoke and not self._started:
                # Synchronous playback already completed when worker thread isn't running
                self._release_wake_duck_sync()
        self._log_voice_event(
            "ack",
            {
                "armed": armed,
                "ackKind": str(kind or ""),
                "text": str(text or ""),
                "speech": clean_speech,
                "spoke": bool(spoke),
                "chime": bool(chime_played),
                "keptDuckForRetry": bool(keep_ducked_for_retry),
            },
        )
        return {"ok": True, "spoke": spoke, "chime": bool(chime_played), "keptDuckForRetry": bool(keep_ducked_for_retry)}

    def subscribe_sse(
        self,
        after_id: int | None = None,
        max_replay_age_ms: int = 12_000,
        client_wake: str | None = None,
    ):
        """Generator yielding SSE `data:` frames (`status` + `transcript`) and keepalive pings.

        Never replays buffered transcripts older than `max_replay_age_ms` (default 12s) on reconnect
        so unlocking a sleeping phone minutes later never fires a stale 'record this' or set log.
        """
        _ = client_wake
        with self.lock:
            self.sse_clients += 1
            self.last_client_seen_mono = time.monotonic()
            last_seq = self.seq
            req_after = int(after_id or 0)
            if req_after <= 0 or req_after > self.event_seq:
                last_ev_id = self.event_seq
            else:
                cutoff_ms = int(time.time() * 1000) - max(0, int(max_replay_age_ms))
                last_ev_id = req_after
                for ev in self._events:
                    ev_id = int(ev.get("id") or 0)
                    ev_ts = int(ev.get("tsMs") or 0)
                    if ev_id > last_ev_id and ev_ts > 0 and ev_ts < cutoff_ms:
                        last_ev_id = ev_id
            self._bump_status_locked()
        try:
            init_payload = json.dumps({"type": "status", **self.status_dict()}, separators=(",", ":"))
            yield f"data: {init_payload}\n\n".encode("utf-8")
            # Immediately flush any genuinely fresh (<12s) missed events from a brief Wi-Fi blip
            fresh_replay: list[str] = []
            with self.lock:
                cutoff_ms = int(time.time() * 1000) - max(0, int(max_replay_age_ms))
                for ev in list(self._events):
                    ev_id = int(ev.get("id") or 0)
                    ev_ts = int(ev.get("tsMs") or 0)
                    if ev_id > last_ev_id and (ev_ts == 0 or ev_ts >= cutoff_ms):
                        last_ev_id = ev_id
                        if ev.get("type") == "remote_cmd":
                            continue
                        fresh_replay.append(json.dumps(ev, separators=(",", ":")))
            for frame in fresh_replay:
                yield f"data: {frame}\n\n".encode("utf-8")
            prev_listening = self.listening
            prev_ready = self.is_ready()
            prev_commit_mode = self.cfg.set_commit_mode
            with self.lock:
                prev_wake_word = self._effective_wake_word_locked()
                prev_wake_engine = self.cfg.wake_engine

            while not self._stop_event.is_set():
                to_send: list[str] = []
                with self.lock:
                    if self.seq == last_seq:
                        self._cond.wait(timeout=15.0)
                    if self._stop_event.is_set():
                        break
                    if self.seq != last_seq:
                        last_seq = self.seq
                        for ev in list(self._events):
                            if int(ev["id"]) > last_ev_id:
                                last_ev_id = int(ev["id"])
                                to_send.append(json.dumps(ev, separators=(",", ":")))
                        cur_listening = self.listening
                        cur_ready = self._asr_transcribe_fn is not None or self._model is not None
                        cur_commit_mode = self.cfg.set_commit_mode
                        cur_wake_word = self._effective_wake_word_locked()
                        cur_wake_engine = self.cfg.wake_engine
                        if (
                            cur_listening != prev_listening
                            or cur_ready != prev_ready
                            or cur_commit_mode != prev_commit_mode
                            or cur_wake_word != prev_wake_word
                            or cur_wake_engine != prev_wake_engine
                        ):
                            prev_listening = cur_listening
                            prev_ready = cur_ready
                            prev_commit_mode = cur_commit_mode
                            prev_wake_word = cur_wake_word
                            prev_wake_engine = cur_wake_engine
                            to_send.append(json.dumps({"type": "status", **self.status_dict()}, separators=(",", ":")))

                if to_send:
                    for frame in to_send:
                        yield f"data: {frame}\n\n".encode("utf-8")
                else:
                    yield b": ping\n\n"
        finally:
            with self.lock:
                self.sse_clients = max(0, self.sse_clients - 1)
                self.last_client_seen_mono = time.monotonic()
                self._bump_status_locked()

    # ---------- speaker output ----------

    def _resolve_speaker(self) -> dict[str, Any] | None:
        with self._audio_lock:
            out_dev = resolve_audio_device("out", self.cfg.speaker_match)
            if out_dev is None and self._stream is None:
                with _PORTAUDIO_LOCK:
                    try:
                        sd._terminate()
                        sd._initialize()
                    except Exception:
                        pass
                    snap = list_audio_devices(force_refresh=True)
                out_dev = resolve_audio_device("out", self.cfg.speaker_match, snap)
            return out_dev

    def synthesize_tts_pcm(self, text: str, voice: str | None = None) -> tuple[np.ndarray, int] | None:
        """Synthesize speech into `(mono_float32_pcm, sample_rate)` using configured neural voice."""
        clean = re.sub(r"[\r\n]+", " ", str(text or "")).strip()
        if not clean:
            return None
        return self._tts.synthesize(clean, voice=voice or self.cfg.tts_voice)

    def _play_pcm_blocking(
        self,
        mono_pcm: np.ndarray,
        src_sr: int,
        lead_ms: int = 420,
        tail_ms: int = 300,
        target_peak: float = 0.84,
        kind: str = "tts",
        allow_router: bool = True,
        mute_mic: bool = True,
    ) -> bool:
        if mono_pcm.size == 0:
            return False
        duck_ctx_factory = None
        if allow_router and self._house_audio_router is not None:
            est_dur = float(mono_pcm.size) / float(max(1, src_sr))
            if mute_mic:
                self._mute_until_mono = max(self._mute_until_mono, time.monotonic() + est_dur + 0.70)
            try:
                route_res = self._house_audio_router(mono_pcm, src_sr, kind=kind)
            except Exception as exc:
                self.log.debug("House audio router error: %s", exc)
                route_res = None
            if isinstance(route_res, dict):
                if route_res.get("handled"):
                    # Blocking HTTP play finished; hold mic closed briefly for room reverb tail only.
                    if mute_mic:
                        self._mute_until_mono = max(self._mute_until_mono, time.monotonic() + 0.55)
                    return True
                duck_ctx_factory = route_res.get("duckContext")
        if not self._allow_hardware_audio:
            return False
        out_dev = self._resolve_speaker()
        use_winmm = self._winmm_player is not None and _find_winmm_device_id(self.cfg.speaker_match) is not None
        if out_dev is None and not use_winmm:
            return False
        dst_sr = int(out_dev["sampleRate"] or 48_000) if out_dev is not None else 48_000
        dst_ch = max(1, int(out_dev["channels"] or 2)) if out_dev is not None else 2
        if use_winmm:
            dst_sr = 48_000 if dst_sr < 16_000 else dst_sr
            dst_ch = max(1, min(2, dst_ch))
        try:
            payload = prepare_speaker_pcm(
                mono_pcm,
                src_sr=src_sr,
                dst_sr=dst_sr,
                dst_ch=dst_ch,
                lead_ms=lead_ms,
                tail_ms=tail_ms,
                target_peak=target_peak,
            )
            if payload.size == 0:
                return False
            dur_sec = float(payload.shape[0]) / float(dst_sr)
            if mute_mic:
                self._mute_until_mono = max(self._mute_until_mono, time.monotonic() + dur_sec + 0.35)

            def _do_hw_play() -> bool:
                if use_winmm and self._winmm_player is not None:
                    if self._winmm_player.play(payload, dst_sr, dst_ch, self.cfg.speaker_match):
                        return True
                if out_dev is None:
                    return False
                with _PORTAUDIO_LOCK:
                    sd.play(payload, samplerate=dst_sr, device=out_dev["index"], blocking=True)
                return True

            if callable(duck_ctx_factory):
                with duck_ctx_factory():
                    return _do_hw_play()
            return _do_hw_play()
        except Exception as exc:
            self.log.debug("Speaker playback failed on %s: %s", (out_dev or {}).get("name", self.cfg.speaker_match), exc)
            return False

    def _call_tts_synthesize(
        self,
        text: str,
        voice: str,
        speed: float = 1.0,
        *,
        raw_numbers: bool = False,
        cache: bool = True,
    ) -> tuple[np.ndarray, int] | None:
        kwargs: dict[str, Any] = {}
        if abs(float(speed or 1.0) - 1.0) >= 0.01:
            kwargs["speed"] = float(speed)
        if raw_numbers:
            kwargs["raw_numbers"] = True
        if not cache:
            kwargs["cache"] = False
        if kwargs:
            try:
                return self._tts.synthesize(text, voice=voice, **kwargs)
            except TypeError:
                pass
        return self._tts.synthesize(text, voice=voice)

    def _speaker_worker_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                kind, data = self._speaker_queue.get(timeout=0.4)
            except queue.Empty:
                continue
            if self._stop_event.is_set() or kind == "stop":
                break
            with self.lock:
                self._speaker_playing = True
            try:
                if kind == "pcm":
                    pcm, sr, lead_ms, tail_ms, target_peak = data
                    self._play_pcm_blocking(
                        pcm, sr, lead_ms=lead_ms, tail_ms=tail_ms, target_peak=target_peak, kind="chime"
                    )
                elif kind == "tts_pcm":
                    pcm, sr, lead_ms, tail_ms, target_peak = data
                    self._play_pcm_blocking(
                        pcm, sr, lead_ms=lead_ms, tail_ms=tail_ms, target_peak=target_peak, kind="tts"
                    )
                elif kind == "rec_chime":
                    pcm, sr, lead_ms, tail_ms, target_peak = data
                    self._play_pcm_blocking(
                        pcm, sr, lead_ms=lead_ms, tail_ms=tail_ms, target_peak=target_peak, kind="rec_chime"
                    )
                elif kind == "err_chime":
                    pcm, sr, lead_ms, tail_ms, target_peak = data
                    self._play_pcm_blocking(
                        pcm, sr, lead_ms=lead_ms, tail_ms=tail_ms, target_peak=target_peak, kind="err_chime"
                    )
                elif kind == "ready_chime":
                    # Never interrupt or mute if user is already speaking their command tail ("Armory ... record this").
                    if self._detector.is_user_speaking():
                        continue
                    pcm, sr, lead_ms, tail_ms, target_peak = data
                    self._play_pcm_blocking(
                        pcm,
                        sr,
                        lead_ms=lead_ms,
                        tail_ms=tail_ms,
                        target_peak=target_peak,
                        kind="ready_chime",
                        mute_mic=False,
                    )
                elif kind in ("tts", "tts_chain"):
                    stop_now = False
                    if kind == "tts":
                        while not self._stop_event.is_set():
                            try:
                                nxt_kind, nxt_data = self._speaker_queue.get_nowait()
                            except queue.Empty:
                                break
                            if nxt_kind == "stop":
                                stop_now = True
                                break
                            if nxt_kind == "tts":
                                data = nxt_data
                    if stop_now or self._stop_event.is_set():
                        break
                    raw_numbers = False
                    use_cache = True
                    if len(data) >= 5:
                        text, voice, speed, raw_numbers, use_cache = (
                            data[0],
                            data[1],
                            float(data[2]),
                            bool(data[3]),
                            bool(data[4]),
                        )
                    elif len(data) >= 3:
                        text, voice, speed = data[0], data[1], float(data[2])
                    else:
                        text, voice = data[0], data[1]
                        speed = 1.0
                    if raw_numbers or not use_cache:
                        rendered = self._call_tts_synthesize(
                            text,
                            voice=voice,
                            speed=speed,
                            raw_numbers=raw_numbers,
                            cache=use_cache,
                        )
                    else:
                        rendered = self._call_tts_synthesize(text, voice=voice, speed=speed)
                    if rendered:
                        pcm, sr = rendered
                        self._play_pcm_blocking(pcm, sr, lead_ms=160, tail_ms=120, target_peak=0.84, kind="tts")
                    else:
                        with self.lock:
                            cached_chime = self._commit_chime_cache
                        if cached_chime is None:
                            cached_chime = _load_commit_chime_pcm(self._root_dir)
                            with self.lock:
                                self._commit_chime_cache = cached_chime
                        cpcm, csr = cached_chime
                        self._play_pcm_blocking(cpcm, csr, lead_ms=140, tail_ms=80, target_peak=0.72, kind="chime")
            except Exception as exc:
                self.log.debug("Speaker worker error: %s", exc)
            finally:
                with self.lock:
                    self._speaker_playing = False
                    should_rel = bool(
                        kind in ("pcm", "tts_pcm", "rec_chime", "err_chime", "tts", "tts_chain")
                        and self._speaker_queue.empty()
                        and self._release_wake_duck_on_play_done
                    )
                if should_rel:
                    self._release_wake_duck_sync()

    def enqueue_tts_pcm(self, mono_pcm: np.ndarray, sr: int = 24_000) -> bool:
        """Queue pre-synthesized or live-streamed speech PCM (`kind='tts'`) to House Audio / S330."""
        arr = np.asarray(mono_pcm, dtype=np.float32).reshape(-1)
        if arr.size == 0 or sr <= 0:
            return False
        if not self._allow_hardware_audio and self._house_audio_router is None:
            return False
        if self._resolve_speaker() is None and self._house_audio_router is None:
            return False
        dur_sec = float(arr.size) / float(sr)
        self._extend_wake_duck(max(8.0, min(32.0, dur_sec + 5.0)), hold_listen_level=False)
        self._mute_until_mono = max(self._mute_until_mono, time.monotonic() + dur_sec + 1.0)
        if self._started:
            try:
                self._speaker_queue.put_nowait(("tts_pcm", (arr, int(sr), 120, 80, 0.84)))
                return True
            except queue.Full:
                return False
        return self._play_pcm_blocking(arr, int(sr), lead_ms=120, tail_ms=80, target_peak=0.84, kind="tts")

    def enqueue_tts_sentence_sync(
        self,
        text: str,
        *,
        voice: str | None = None,
        raw_numbers: bool = True,
        single_take: bool = True,
        cache: bool = False,
        allow_fallback: bool = False,
    ) -> bool:
        """Synthesize one streamed sentence immediately and queue its PCM (`kind='tts'`) for playback."""
        clean = re.sub(r"[\r\n]+", " ", str(text or "")).strip()
        if not clean:
            return False
        eff_voice = str(voice or self.cfg.tts_voice or DEFAULT_TTS_VOICE).strip() or DEFAULT_TTS_VOICE
        rendered = self._tts.synthesize(
            clean,
            voice=eff_voice,
            raw_numbers=raw_numbers,
            cache=cache,
            single_take=single_take,
            allow_fallback=allow_fallback,
        )
        if not rendered:
            return False
        pcm, sr = rendered
        return self.enqueue_tts_pcm(pcm, sr=sr)

    def enqueue_tts_wav_file(self, wav_path: Path) -> bool:
        """Load a pre-cached mono 16-bit WAV clip and queue it as speech (`kind='tts'`)."""
        try:
            p = Path(wav_path)
            if not p.is_file():
                return False
            with wave.open(str(p), "rb") as wf:
                sr = int(wf.getframerate())
                ch = int(wf.getnchannels())
                raw = wf.readframes(wf.getnframes())
            pcm = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
            if ch > 1 and pcm.size >= ch:
                pcm = pcm.reshape(-1, ch).mean(axis=1)
            return self.enqueue_tts_pcm(pcm, sr=sr)
        except Exception as exc:
            self.log.debug("enqueue_tts_wav_file(%s) failed: %s", wav_path, exc)
            return False

    def _prewarm_tts_worker(self) -> None:
        voice = self.cfg.tts_voice
        if getattr(self._tts, "is_kokoro_voice", lambda _v: False)(voice):
            try:
                self._tts._ensure_kokoro()
                with self.lock:
                    self._bump_status_locked()
            except Exception as exc:
                self.log.warning("Kokoro GPU warmup failed (falling back if needed): %s", exc)
        for phrase in PREWARM_TTS_PHRASES:
            if self._stop_event.is_set():
                return
            if self._tts.get_cached(phrase, voice) is not None:
                continue
            try:
                self._tts.synthesize(phrase, voice=voice)
            except Exception:
                pass
            if self._stop_event.wait(0.10):
                return

    def play_ready_chime(self) -> bool:
        """Play a brief 120 ms two-tone ready chime without muting capture (skipped if user is already speaking)."""
        if not self._allow_hardware_audio and self._house_audio_router is None:
            return False
        if self._detector.is_user_speaking():
            return False
        now_chime = time.monotonic()
        with self.lock:
            # Dedupe: remote-mic fallback / double clicker presses must never stutter the chime.
            if (now_chime - self._last_ready_chime_mono) < 0.9:
                return True
            self._last_ready_chime_mono = now_chime
        sr = 48_000
        n1 = int(sr * 0.055)
        n2 = int(sr * 0.065)
        t1 = np.linspace(0.0, 0.055, n1, endpoint=False, dtype=np.float32)
        t2 = np.linspace(0.0, 0.065, n2, endpoint=False, dtype=np.float32)
        env1 = np.hanning(n1 * 2)[:n1] if n1 > 4 else np.ones(n1, dtype=np.float32)
        env2 = np.hanning(n2 * 2)[n2:] if n2 > 4 else np.ones(n2, dtype=np.float32)
        tone = np.concatenate([
            np.sin(2.0 * np.pi * 880.0 * t1) * env1,
            np.sin(2.0 * np.pi * 1174.66 * t2) * env2,
        ]).astype(np.float32)
        if self._started:
            try:
                # Pure 120 ms sine chime is non-speech for Silero VAD; never mute capture so a
                # user speaking "Armory ... (beep) record this" is never swallowed.
                self._speaker_queue.put_nowait(("ready_chime", (tone, sr, 100, 60, 0.28)))
                return True
            except queue.Full:
                return False
        return self._play_pcm_blocking(
            tone, sr, lead_ms=100, tail_ms=60, target_peak=0.28, kind="ready_chime", mute_mic=False
        )

    def play_record_chime(self) -> bool:
        """Play a brief, subtle studio click/chime over ducked music when arming camera recording."""
        now_mono = time.monotonic()
        with self.lock:
            if (now_mono - self._last_record_chime_mono) < 1.5:
                return True
            self._last_record_chime_mono = now_mono
        if self._chime_fn is not None:
            return bool(self._chime_fn("record"))
        if not self._allow_hardware_audio and self._house_audio_router is None:
            return False
        if self._resolve_speaker() is None and self._house_audio_router is None:
            return False
        with self.lock:
            cached = self._record_chime_cache
        if cached is None:
            cached = _load_record_chime_pcm(self._root_dir)
            with self.lock:
                self._record_chime_cache = cached
        pcm, sr = cached
        if self._started:
            try:
                self._mute_until_mono = max(self._mute_until_mono, time.monotonic() + 0.45)
                self._speaker_queue.put_nowait(("rec_chime", (pcm, sr, 140, 60, 0.72)))
                return True
            except queue.Full:
                return False
        return self._play_pcm_blocking(pcm, sr, lead_ms=140, tail_ms=60, target_peak=0.72, kind="rec_chime")

    def play_commit_chime(self) -> bool:
        """Play a crisp studio commit chime on PowerConf S330 / House Audio (~0.2-0.4s)."""
        now_mono = time.monotonic()
        with self.lock:
            if (now_mono - self._last_commit_chime_mono) < 1.2:
                return True
            self._last_commit_chime_mono = now_mono
        if self._chime_fn is not None:
            return bool(self._chime_fn("commit"))
        if not self._allow_hardware_audio and self._house_audio_router is None:
            return False
        if self._resolve_speaker() is None and self._house_audio_router is None:
            return False
        with self.lock:
            cached = self._commit_chime_cache
        if cached is None:
            cached = _load_commit_chime_pcm(self._root_dir)
            with self.lock:
                self._commit_chime_cache = cached
        pcm, sr = cached
        if self._started:
            try:
                self._mute_until_mono = max(self._mute_until_mono, time.monotonic() + 0.65)
                self._speaker_queue.put_nowait(("pcm", (pcm, sr, 140, 80, 0.72)))
                return True
            except queue.Full:
                return False
        return self._play_pcm_blocking(pcm, sr, lead_ms=140, tail_ms=80, target_peak=0.72, kind="chime")

    def play_error_chime(self) -> bool:
        """Play a subtle descending two-note 'bum bum' chime when no app/workout session is connected."""
        now_mono = time.monotonic()
        with self.lock:
            if (now_mono - self._last_error_chime_mono) < 0.9:
                return True
            self._last_error_chime_mono = now_mono
        if self._chime_fn is not None:
            return bool(self._chime_fn("error"))
        if not self._allow_hardware_audio and self._house_audio_router is None:
            return False
        if self._resolve_speaker() is None and self._house_audio_router is None:
            return False
        with self.lock:
            cached = self._error_chime_cache
        if cached is None:
            cached = _load_error_chime_pcm(self._root_dir)
            with self.lock:
                self._error_chime_cache = cached
        pcm, sr = cached
        if self._started:
            try:
                self._mute_until_mono = max(self._mute_until_mono, time.monotonic() + 0.55)
                self._speaker_queue.put_nowait(("err_chime", (pcm, sr, 120, 80, 0.38)))
                return True
            except queue.Full:
                return False
        return self._play_pcm_blocking(pcm, sr, lead_ms=120, tail_ms=80, target_peak=0.38, kind="err_chime")

    def last_local_meta(self) -> dict[str, Any]:
        with self.lock:
            return dict(self._last_local_meta)

    def speak_confirmation(
        self,
        text: str,
        *,
        speed: float = 1.0,
        no_coalesce: bool = False,
        allow_repeat: bool = False,
        voice: str | None = None,
        raw_numbers: bool = False,
        cache: bool = True,
    ) -> bool:
        """Synthesize natural neural confirmation speech and queue padded playback to House Audio / S330."""
        clean = re.sub(r"[\r\n]+", " ", str(text or "")).strip()
        if not clean:
            return False
        now_mono = time.monotonic()
        norm = clean.lower()
        with self.lock:
            if not allow_repeat and norm == self._last_spoken_text and (now_mono - self._last_spoken_mono) < 4.5:
                return True
            self._last_spoken_text = norm
            self._last_spoken_mono = now_mono
        if self._speak_fn is not None:
            return bool(self._speak_fn(clean))
        if not self._allow_hardware_audio and self._house_audio_router is None:
            return False
        if self._resolve_speaker() is None and self._house_audio_router is None:
            return False
        eff_voice = str(voice or self.cfg.tts_voice or DEFAULT_TTS_VOICE).strip() or DEFAULT_TTS_VOICE
        eff_speed = float(speed or 1.0)
        if self._started:
            try:
                est_dur = min(28.0, max(0.9, 0.70 + 0.060 * len(clean)))
                self._mute_until_mono = max(self._mute_until_mono, time.monotonic() + est_dur)
                if raw_numbers or not cache:
                    item: tuple[Any, ...] = (clean, eff_voice, eff_speed, bool(raw_numbers), bool(cache))
                elif abs(eff_speed - 1.0) >= 0.01:
                    item = (clean, eff_voice, eff_speed)
                else:
                    item = (clean, eff_voice)
                q_kind = "tts_chain" if no_coalesce else "tts"
                self._speaker_queue.put_nowait((q_kind, item))
                return True
            except queue.Full:
                return False
        if raw_numbers or not cache:
            rendered = self._call_tts_synthesize(
                clean,
                voice=eff_voice,
                speed=eff_speed,
                raw_numbers=raw_numbers,
                cache=cache,
            )
        else:
            rendered = self._call_tts_synthesize(clean, voice=eff_voice, speed=eff_speed)
        if not rendered:
            return False
        pcm, sr = rendered
        return self._play_pcm_blocking(pcm, sr, lead_ms=160, tail_ms=120, target_peak=0.84, kind="tts")

    # ---------- capture & ASR loops ----------

    def feed_hot_mic_pcm(
        self,
        pcm_int16: np.ndarray,
        meta: dict[str, Any] | None = None,
        *,
        now_ms: int | None = None,
        now_mono: float | None = None,
    ) -> None:
        """Feed continuous 16 kHz ESP-NOW Always-Hot chest mic PCM into OWW + Silero VAD + Whisper ASR."""
        if self._stop_event.is_set() or not self.cfg.enabled:
            return
        arr = np.asarray(pcm_int16)
        if arr.size == 0:
            return
        if np.issubdtype(arr.dtype, np.integer):
            f32 = (arr.astype(np.float32) / 32768.0).clip(-1.0, 1.0)
        else:
            f32 = arr.astype(np.float32).clip(-1.0, 1.0)
        cur_mono = time.monotonic() if now_mono is None else float(now_mono)
        cur_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)

        with self._ingest_lock:
            if (cur_mono - self._hot_mic_last_mono) > 0.75:
                self._hot_hpf_zi = np.zeros((self._hot_hpf_sos.shape[0], 2), dtype=np.float64)
                self._detector.reset()
                self._aec_vad_detector.reset()
                self._oww_preroll.clear()
                self._rescue_active = False
                self._rescue_chunks.clear()
                self._rescue_post_samples = 0
            hp_vals, self._hot_hpf_zi = sosfilt(self._hot_hpf_sos, f32.astype(np.float64), zi=self._hot_hpf_zi)
            hp_f32 = hp_vals.astype(np.float32)
            self._hot_mic_last_mono = cur_mono
            self._hot_mic_prev_active = True
            muted = cur_mono < max(self._mute_until_mono, self._remote_mic_mute_until_mono)
            self._ingest_pcm16_frame(
                hp_f32,
                muted=muted,
                bypass_aec=True,
                remote_mic=True,
                now_ms=cur_ms,
                now_mono=cur_mono,
            )

    def _enqueue_utterance(self, item: tuple[Any, ...]) -> None:
        self._utt_queue.put_nowait(item)

    def _ingest_pcm16_frame(
        self,
        pcm16: np.ndarray,
        *,
        muted: bool = False,
        bypass_aec: bool = False,
        remote_mic: bool = False,
        now_ms: int | None = None,
        now_mono: float | None = None,
    ) -> None:
        """Route 16 kHz mono float32 capture frames through Line-In AEC + openWakeWord (Tier-1) + AEC-VAD (Tier-2)."""
        if pcm16.size == 0:
            return
        if not bypass_aec and self._aec is not None and self._aec.enabled:
            lin_16k, vad_clean_16k, aec_active = self._aec.process_mic_frame(pcm16)
        else:
            lin_16k, vad_clean_16k, aec_active = pcm16, pcm16, False
        if not remote_mic and not bypass_aec:
            self._pc_ring_push(lin_16k, now_mono)
        vad_in = np.clip(vad_clean_16k * 3.0, -0.98, 0.98).astype(np.float32) if aec_active else None
        cur_mono = time.monotonic() if now_mono is None else float(now_mono)
        cur_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
        self._evaluate_ref_oww(
            pcm_len=int(pcm16.size),
            aec_active=aec_active,
            bypass_aec=bypass_aec,
            remote_mic=remote_mic,
            cur_mono=cur_mono,
        )

        try:
            self._ingest_pcm16_inner(
                lin_16k,
                vad_in=vad_in,
                aec_active=aec_active,
                muted=muted,
                remote_mic=remote_mic,
                now_ms=cur_ms,
                cur_mono=cur_mono,
            )
        finally:
            eff_vad = (
                float(self._enroll_detector.latest_vad)
                if self._enroll_active
                else (
                    float(self._aec_vad_detector.latest_vad)
                    if self._using_oww_spotter() and not (cur_ms < self.armed_until_ms)
                    else float(self._detector.latest_vad)
                )
            )
            self._update_meter_from_frame(lin_16k, vad_val=eff_vad, aec_active=aec_active, now_mono=cur_mono)

    def _ingest_pcm16_inner(
        self,
        lin_16k: np.ndarray,
        *,
        vad_in: np.ndarray | None,
        aec_active: bool,
        muted: bool,
        remote_mic: bool = False,
        now_ms: int | None,
        cur_mono: float,
    ) -> None:
        if self._enroll_active:
            self._detector.latest_rms = float(np.sqrt(np.mean(lin_16k * lin_16k)))
            utterances = self._enroll_detector.push_samples(lin_16k, muted=muted, vad_samples_16k=vad_in)
            self._detector.latest_vad = float(self._enroll_detector.latest_vad)
            for utt in utterances:
                pool = self._local_cmd_pool
                if pool is not None and not self._stop_event.is_set():
                    try:
                        pool.submit(self._handle_enrolled_utterance, utt)
                        continue
                    except Exception:
                        pass
                threading.Thread(
                    target=self._handle_enrolled_utterance,
                    args=(utt,),
                    name="armory-wake-enroll",
                    daemon=True,
                ).start()
            return

        cur_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
        if not self._using_oww_spotter():
            utterances = self._detector.push_samples(lin_16k, muted=muted, vad_samples_16k=vad_in)
            for utt in utterances:
                if remote_mic:
                    self._enqueue_utterance((utt, False, False, 0.0, {"remoteMic": True}))
                elif cur_ms < self.armed_until_ms:
                    self._enqueue_utterance(
                        (
                            utt,
                            True,
                            False,
                            0.0,
                            {
                                "aecActive": bool(self._is_tv_audio_active(now_mono=cur_mono, aec_active=aec_active)),
                                "remoteMic": False,
                            },
                        )
                    )
                    self.armed_until_ms = 0
                    self._oww_in_flight_until_ms = cur_ms + 3_500
                    break
                else:
                    self._enqueue_utterance((utt, False))
            return

        self._detector.latest_rms = float(np.sqrt(np.mean(lin_16k * lin_16k)))
        if aec_active:
            self._aec_last_active_mono = cur_mono

        if cur_ms < self.armed_until_ms or (
            self._oww_awaiting_cmd
            and self.armed_until_ms > 0
            and cur_ms < self.armed_until_ms + 12_000
            and self._detector.is_user_speaking()
        ):
            if muted:
                return
            utterances = self._detector.push_samples(lin_16k, muted=False, vad_samples_16k=vad_in)
            if utterances:
                oww_meta = {
                    "owwScore": self._pending_oww_score,
                    "aecActive": bool(
                        self._pending_oww_aec_active
                        or self._is_tv_audio_active(now_mono=cur_mono, aec_active=aec_active)
                    ),
                    "lineInDb": self._pending_oww_line_in_db,
                    "followup": bool(self._oww_followup_after_lone_wake),
                    "remoteMic": bool(remote_mic),
                }
                self._pending_oww_score = None
                self._pending_oww_aec_active = False
                self._pending_oww_line_in_db = None
                self._oww_followup_after_lone_wake = False
                self._enqueue_utterance((utterances[0], True, False, 0.0, oww_meta))
                # Consume armed window on first follow-up utterance so background group chatter
                # over the remaining seconds never fires as 3-4 fake wake commands.
                # Keep _oww_in_flight_until_ms set so WASAPI probe & duck auto-release wait for Whisper.
                self.armed_until_ms = 0
                self._oww_in_flight_until_ms = cur_ms + 3_500
            return

        # Idle in openWakeWord mode: NEVER mute openWakeWord during confirmation/error replies so
        # immediate user retries ("Hey Jarvis, done") are never locked out!
        self._detector.latest_vad = 0.0
        self._oww_preroll.append(lin_16k.copy())
        eff_oww_thr = self._effective_oww_threshold(aec_active=aec_active, now_mono=cur_mono)
        if isinstance(self._oww_spotter, OpenWakeWordSpotter):
            triggered, score = self._oww_spotter.push_samples(
                lin_16k, now_mono=cur_mono, threshold_override=eff_oww_thr
            )
            matched_wake = self._oww_spotter.last_triggered_wake(self.cfg.wake_word) if triggered else self.cfg.wake_word
            if triggered:
                recent_chunks = list(self._oww_preroll)[-30:]
                recent = (
                    np.concatenate(recent_chunks).astype(np.float32, copy=False)
                    if recent_chunks
                    else lin_16k
                )
                if recent.size > 0:
                    win_peak = float(np.max(np.abs(recent)))
                    win_rms = float(np.sqrt(np.mean(recent * recent)))
                    if win_peak < OWW_MIN_TRIGGER_PEAK_LINEAR and win_rms < OWW_MIN_TRIGGER_RMS_LINEAR:
                        triggered = False
                        self.log.debug(
                            "Suppressed quiet-room OWW spike (score=%.3f, peak=%.1f dBFS, rms=%.1f dBFS)",
                            float(score),
                            20.0 * math.log10(max(1e-9, win_peak)),
                            20.0 * math.log10(max(1e-9, win_rms)),
                        )
        else:
            triggered, score = self._oww_spotter.push_samples(lin_16k, now_mono=cur_mono)
            matched_wake = self.cfg.wake_word
            if triggered and float(score) < eff_oww_thr:
                triggered = False
        if triggered:
            with self._ref_veto_lock:
                veto_active = bool(self.cfg.ref_veto_enabled) and (
                    (cur_mono <= self._ref_oww_veto_strong_until_mono)
                    if remote_mic
                    else (cur_mono <= self._ref_oww_veto_until_mono)
                )
                veto_peak = float(self._ref_oww_veto_peak or self._ref_oww_last_score)
                sb_active = (
                    bool(self.cfg.ref_song_bank_enabled)
                    and not remote_mic
                    and cur_mono <= self._ref_song_bank_veto_until_mono
                )
                sb_sim = float(self._ref_song_bank_last_sim)
                sb_id = str(self._ref_song_bank_last_id)
                eff_ref_thr = float(
                    self.cfg.ref_veto_remote_threshold if remote_mic else self.cfg.ref_veto_threshold
                )
                sb_only = bool(sb_active and veto_peak < eff_ref_thr)
            if veto_active:
                triggered = False
                self._bump_ref_veto_stat("vetoedWakes", 1)
                if sb_active:
                    self._bump_ref_veto_stat("songBankVetoed", 1)
                    with self._ref_veto_lock:
                        for idx, m_id in enumerate(self._song_bank_ids):
                            if m_id == sb_id:
                                real_idx = self._song_bank_active_idx_map[idx]
                                m_obj = self._song_bank_active_meta[real_idx]
                                m_obj["hits"] = int(m_obj.get("hits") or 0) + 1
                                m_obj["lastHitMs"] = cur_ms
                                self._save_ref_song_bank_locked()
                                break
                veto_reason = "linein_song_bank_veto" if sb_only else "linein_ref_oww_veto"
                self.log.info(
                    "Vetoed Tier-1 wake via %s (%s mic=%.3f, ref=%.3f, sb=%.2f, remote=%s) -> keeping Tier-2 VAD open",
                    veto_reason,
                    matched_wake,
                    float(score),
                    veto_peak,
                    sb_sim if sb_active else 0.0,
                    bool(remote_mic),
                )
                self._log_voice_event(
                    "wake_tier1",
                    {
                        "wakeWord": matched_wake,
                        "score": round(float(score), 3),
                        "threshold": round(float(eff_oww_thr), 3),
                        "ducked": False,
                        "vetoed": True,
                        "reason": veto_reason,
                        "refOwwScore": round(veto_peak, 3),
                        "refVetoThreshold": round(eff_ref_thr, 3),
                        **({"songBankSim": round(sb_sim, 3), "songBankId": sb_id} if sb_active else {}),
                        "remoteMic": bool(remote_mic),
                        "dropDb": 0.0,
                        "fromDb": None,
                        "toDb": None,
                    },
                )
                pre_chunks = list(self._oww_preroll)
                mic_2s = (
                    np.concatenate(pre_chunks).astype(np.float32, copy=False)[-32_000:]
                    if pre_chunks
                    else lin_16k[-32_000:].copy()
                )
                ref_2s = np.zeros(0, dtype=np.float32)
                if self._aec is not None and hasattr(self._aec, "read_recent_ref_16k"):
                    try:
                        ref_2s, _ = self._aec.read_recent_ref_16k(2.0)
                    except Exception:
                        ref_2s = np.zeros(0, dtype=np.float32)
                self._submit_veto_proof_clip(
                    mic_2s,
                    ref_2s,
                    {
                        "tsMs": cur_ms,
                        "wakeWord": matched_wake,
                        "micScore": round(float(score), 3),
                        "micThreshold": round(float(eff_oww_thr), 3),
                        "refOwwScore": round(veto_peak, 3),
                        "refVetoThreshold": round(eff_ref_thr, 3),
                        **({"songBankSim": round(sb_sim, 3), "songBankId": sb_id} if sb_active else {}),
                        "remoteMic": bool(remote_mic),
                        "reason": veto_reason,
                    },
                )
            elif aec_active:
                self._bump_ref_veto_stat("allowedWakes", 1)
        if triggered:
            with self.lock:
                self._last_oww_wake_word = matched_wake
            with self._ref_veto_lock:
                self._pending_wake_ref_snap = None
                if aec_active and not remote_mic and not self._armed_by_manual_wake and self._ref_emb_ring:
                    t_e, e_vec, r_sc, r_db = self._ref_emb_ring[-1]
                    if (cur_mono - t_e) <= 3.0:
                        self._pending_wake_ref_snap = {
                            "tsMs": cur_ms,
                            "mono": cur_mono,
                            "emb": e_vec.copy(),
                            "micScore": float(score),
                            "refOwwScore": float(r_sc),
                            "lineInDb": float(r_db),
                            "micProfile": self._active_mic_profile(),
                        }
            self._rescue_active = False
            self._rescue_chunks.clear()
            self._rescue_post_samples = 0
            self._utt_queue.purge_rescue()
            self._aec_vad_detector.reset()
            self._didnt_catch_streak = 0
            self._mute_until_mono = 0.0
            self._remote_mic_mute_until_mono = 0.0
            self._pending_oww_score = float(score)
            self._pending_oww_aec_active = bool(
                self._is_tv_audio_active(now_mono=cur_mono, aec_active=aec_active)
            )
            try:
                self._pending_oww_line_in_db = (
                    float(self._aec.status_dict().get("lineInDb", -99.0) or -99.0)
                    if self._aec is not None
                    else -99.0
                )
            except Exception:
                self._pending_oww_line_in_db = -99.0
            audio_active_wake = bool(
                self._pending_oww_aec_active
                or (self._pending_oww_line_in_db is not None and float(self._pending_oww_line_in_db) > -52.0)
            )
            # Adaptive post-wake ceiling: quiet room allows up to 8.0s for longer run-on lookups
            # (VAD still exits at 380ms silence on short gym commands); loud TV/music stays capped at 5.0s
            # so a false wake over TV dialogue never locks the Denon ducked.
            eff_max_post = 5.0 if audio_active_wake else 8.0
            self.armed_until_ms = cur_ms + max(ARM_WINDOW_MS, int(round((eff_max_post + 2.0) * 1000.0)))
            self._oww_awaiting_cmd = True
            self._armed_by_manual_wake = False
            self._oww_followup_after_lone_wake = False
            self._awaiting_lookup_query_until_ms = 0
            self._idle_local_grace_until_ms = 0
            # Seed an immediately-active utterance with the FULL unbroken 1.2s pre-roll so one-breath
            # short commands ("Hey Jarvis, done") are NEVER sliced mid-word or dropped by minSpeechMs!
            pre_chunks = list(self._oww_preroll)
            self._oww_preroll.clear()
            pre_cat = np.concatenate(pre_chunks).astype(np.float32, copy=False) if pre_chunks else np.zeros(0, dtype=np.float32)
            self._detector.begin_armed_utterance(
                pre_cat,
                preroll_sec=1.2,
                max_post_sec=eff_max_post,
                end_silence_ms=380,
                initial_silence_ms=1050,
            )
            pool = self._wake_duck_pool
            if pool is not None and not self._stop_event.is_set():
                try:
                    pool.submit(self._on_oww_wake_detected, score, eff_oww_thr, matched_wake)
                    return
                except Exception:
                    pass
            threading.Thread(
                target=self._on_oww_wake_detected,
                args=(score, eff_oww_thr, matched_wake),
                name="armory-oww-wake",
                daemon=True,
            ).start()
            return

        # Zero-Miss Silero-VAD Safety Net (active BOTH during Line-In AEC AND in quiet rooms when AEC is idle):
        # Run Silero VAD on RES-cleaned audio (when AEC is active) or raw 16 kHz mic audio (quiet room)
        # and silently verify any speech burst via fast GPU Whisper (zero false Denon ducks, catches OWW misses on try #1).
        # Suppress background tier2_rescue while an active show is playing so show voiceovers never clog the GPU queue.
        show_playing_now = self._is_show_active()
        if muted or show_playing_now:
            self._aec_vad_detector.push_samples(lin_16k, muted=True)
            vad_utts: list[np.ndarray] = []
        else:
            vad_utts = self._aec_vad_detector.push_samples(
                lin_16k,
                muted=False,
                vad_samples_16k=(vad_in if aec_active else None),
            )
            vad_score = 0.99 if aec_active else 0.98
            with self._ref_veto_lock:
                recent_t2_spike = bool(self.cfg.ref_veto_enabled) and (
                    self._ref_oww_last_tier2_spike_mono > 0.0
                    and (cur_mono - self._ref_oww_last_tier2_spike_mono) <= 4.0
                )
                recent_t2_peak = float(self._ref_oww_last_tier2_peak)
            for utt in vad_utts:
                self._rescue_active = False
                self._rescue_chunks.clear()
                self._rescue_post_samples = 0
                meta_t2: dict[str, Any] = {"queuedMono": cur_mono}
                if remote_mic:
                    meta_t2["remoteMic"] = True
                if recent_t2_spike:
                    meta_t2["refVetoCheck"] = True
                    meta_t2["refOwwScore"] = round(recent_t2_peak, 3)
                    if self._aec is not None and hasattr(self._aec, "read_recent_ref_16k"):
                        try:
                            ref_dur = min(4.0, max(2.0, float(utt.size) / float(SAMPLE_RATE_16K) + 0.4))
                            ref_sl, _ = self._aec.read_recent_ref_16k(ref_dur)
                            if ref_sl.size > 0:
                                meta_t2["refSlice"] = ref_sl
                        except Exception:
                            pass
                self._enqueue_utterance((utt, False, True, vad_score, meta_t2))

        if aec_active or vad_utts or self._aec_vad_detector._in_speech or show_playing_now:
            if aec_active or vad_utts or show_playing_now:
                self._rescue_active = False
                self._rescue_chunks.clear()
                self._rescue_post_samples = 0
            return

        # Two-Tier Silent Rescue Gate (when Line-In AEC is idle/bypassed): grey-zone hits
        # (rescueThreshold <= score < wakeThreshold) capture quietly and verify via fast GPU Whisper.
        rescue_thr = float(getattr(self.cfg, "rescue_threshold", 0.0) or 0.0)
        if self._rescue_active:
            self._rescue_chunks.append(lin_16k.copy())
            self._rescue_post_samples += int(lin_16k.size)
            if score > self._rescue_peak_score:
                self._rescue_peak_score = score
            if self._rescue_post_samples >= int(1.9 * SAMPLE_RATE_16K):
                cat = np.concatenate(self._rescue_chunks).astype(np.float32, copy=False)
                pk_sc = self._rescue_peak_score
                self._rescue_active = False
                self._rescue_chunks.clear()
                self._rescue_post_samples = 0
                self._rescue_peak_score = 0.0
                gz_meta: dict[str, Any] = {"queuedMono": cur_mono}
                if remote_mic:
                    gz_meta["remoteMic"] = True
                self._enqueue_utterance((cat, False, True, pk_sc, gz_meta))
        elif (
            rescue_thr > 0.0
            and rescue_thr <= score < float(self.cfg.wake_threshold)
            and not muted
            and (cur_mono - self._rescue_last_mono) >= 2.4
        ):
            self._rescue_active = True
            self._rescue_chunks = list(self._oww_preroll)[-32:]  # ~1.0s unbroken pre-roll
            self._rescue_post_samples = 0
            self._rescue_peak_score = score
            self._rescue_last_mono = cur_mono

    def _open_stream(self, *, force_reinit: bool = False) -> bool:
        with self._audio_lock:
            if self._stream is not None:
                return True
            with _PORTAUDIO_LOCK:
                if force_reinit:
                    try:
                        sd._terminate()
                        sd._initialize()
                    except Exception:
                        pass
                snap = list_audio_devices(force_refresh=force_reinit)
                dev = resolve_audio_device("in", self.cfg.device_match, snap)
                if dev is None and not force_reinit:
                    try:
                        sd._terminate()
                        sd._initialize()
                    except Exception:
                        pass
                    snap = list_audio_devices(force_refresh=True)
                    dev = resolve_audio_device("in", self.cfg.device_match, snap)
            if dev is None:
                with self.lock:
                    self.last_error = f"Audio input '{self.cfg.device_match}' not connected"
                    self.listening = False
                    self._bump_status_locked()
                return False

            if dev["hostApi"] != "Windows WASAPI" and not self._host_api_diag_logged:
                self._host_api_diag_logged = True
                q = (self.cfg.device_match or "").lower()
                avail = [
                    f"{d.get('name')} [{d.get('hostApi')}]"
                    for d in snap.get("inputs", [])
                    if not q or q in str(d.get("name", "")).lower()
                ]
                self.log.info("WASAPI not chosen for '%s'; candidates=%s", self.cfg.device_match, avail)

            sr = int(dev["sampleRate"] or 48_000)
            max_ch = max(1, int(dev["channels"] or 1))
            ch_order = [min(2, max_ch), 1] if dev["hostApi"] == "Windows WDM-KS" and max_ch >= 2 else [1, min(2, max_ch)]
            seen_ch: list[int] = []
            for ch in ch_order:
                if ch not in seen_ch:
                    seen_ch.append(ch)

            audio_cb_err_mono = 0.0
            mic_resampler = StreamingMono16kResampler(sr)

            def _audio_cb(indata: np.ndarray, _frames: int, _time_info: Any, _status: Any) -> None:
                nonlocal audio_cb_err_mono
                try:
                    if self._stop_event.is_set():
                        return
                    cur_mono = time.monotonic()
                    self._last_mic_cb_mono = cur_mono
                    mono = indata.mean(axis=1) if indata.ndim > 1 and indata.shape[1] > 1 else indata.reshape(-1)
                    if self._on_pcm_chunk is not None:
                        try:
                            self._on_pcm_chunk(mono.copy(), sr, time.time())
                        except Exception:
                            pass
                    with self._ingest_lock:
                        if self._hot_mic_last_mono > 0.0 and (cur_mono - self._hot_mic_last_mono) < 0.75:
                            return
                        if self._hot_mic_prev_active:
                            self._hot_mic_prev_active = False
                            self._detector.reset()
                            self._aec_vad_detector.reset()
                            self._oww_preroll.clear()
                            self._rescue_active = False
                            self._rescue_chunks.clear()
                            self._rescue_post_samples = 0
                        pcm16 = mic_resampler.process(mono)
                        muted = cur_mono < max(self._mute_until_mono, self._remote_mic_mute_until_mono)
                        self._ingest_pcm16_frame(pcm16, muted=muted, now_mono=cur_mono)
                except Exception as exc:  # noqa: BLE001
                    now_m = time.monotonic()
                    if (now_m - audio_cb_err_mono) >= 10.0:
                        audio_cb_err_mono = now_m
                        self.log.warning("Room mic callback error suppressed: %s", exc)

            last_err = ""
            for ch in seen_ch:
                try:
                    mic_resampler.reset()
                    with _PORTAUDIO_LOCK:
                        stream = sd.InputStream(
                            device=dev["index"],
                            samplerate=sr,
                            channels=ch,
                            dtype="float32",
                            blocksize=int(round(sr * 0.032)),
                            callback=_audio_cb,
                        )
                        stream.start()
                    self._stream = stream
                    self._stream_sr = sr
                    self._stream_dev_index = int(dev["index"])
                    self._stream_dev_name = dev["name"]
                    self._stream_host_api = dev["hostApi"]
                    self._stream_opened_mono = time.monotonic()
                    self._last_mic_cb_mono = 0.0
                    if dev["hostApi"] == "Windows WASAPI":
                        self._wasapi_probe_misses = 0
                    self._detector.reset()
                    self._aec_vad_detector.reset()
                    self._open_aec_stream_locked(snap, main_dev_index=int(dev["index"]))
                    with self.lock:
                        self.listening = True
                        self.last_error = None
                        self._bump_status_locked()
                    self.log.info("Room mic open: %s [%s @ %d Hz, %d ch]", dev["name"], dev["hostApi"], sr, ch)
                    return True
                except Exception as exc:
                    last_err = str(exc)

            if not force_reinit:
                with _PORTAUDIO_LOCK:
                    try:
                        sd._terminate()
                        sd._initialize()
                    except Exception:
                        pass
            with self.lock:
                self.listening = False
                self.last_error = last_err or f"Could not open {dev['name']}"
                self._bump_status_locked()
            return False

    def _open_aec_stream_locked(self, snap: dict[str, Any], *, main_dev_index: int) -> None:
        """Open optional Line-In reference stream for real-time Denon PRE OUT echo cancellation (fail-safe)."""
        self._close_aec_stream_locked()
        if not (self.cfg.aec_enabled and self._allow_hardware_audio and self.cfg.aec_device_match):
            return
        aec_dev = resolve_audio_device("in", self.cfg.aec_device_match, snap)
        if aec_dev is None or int(aec_dev["index"]) == int(main_dev_index):
            self._aec.stream_open = False
            self._aec.device_name = ""
            self._aec.host_api = ""
            self._aec.last_error = f"AEC ref '{self.cfg.aec_device_match}' not found"
            return
        aec_sr = int(aec_dev["sampleRate"] or 48_000)
        aec_max_ch = max(1, int(aec_dev["channels"] or 1))
        aec_ch_order = [min(2, aec_max_ch), 1] if aec_max_ch >= 2 else [1]

        aec_cb_err_mono = 0.0
        aec_resampler = StreamingMono16kResampler(aec_sr)

        def _aec_cb(indata: np.ndarray, _frames: int, _time_info: Any, _status: Any) -> None:
            nonlocal aec_cb_err_mono
            try:
                if self._stop_event.is_set():
                    return
                mono = indata.mean(axis=1) if indata.ndim > 1 and indata.shape[1] > 1 else indata.reshape(-1)
                if self._on_aec_ref_chunk is not None:
                    try:
                        self._on_aec_ref_chunk(mono.copy(), aec_sr, time.time())
                    except Exception:
                        pass
                ref16 = aec_resampler.process(mono)
                self._aec.push_ref_samples(ref16)
            except Exception as exc:  # noqa: BLE001
                now_m = time.monotonic()
                if (now_m - aec_cb_err_mono) >= 10.0:
                    aec_cb_err_mono = now_m
                    self.log.warning("Line-In AEC callback error suppressed: %s", exc)

        last_err = ""
        for ch in aec_ch_order:
            try:
                aec_resampler.reset()
                self._aec.reset()
                with _PORTAUDIO_LOCK:
                    astream = sd.InputStream(
                        device=aec_dev["index"],
                        samplerate=aec_sr,
                        channels=ch,
                        dtype="float32",
                        blocksize=int(round(aec_sr * 0.032)),
                        callback=_aec_cb,
                    )
                    astream.start()
                self._aec_stream = astream
                self._aec_opened_mono = time.monotonic()
                self._aec.stream_open = True
                self._aec.device_name = str(aec_dev["name"])
                self._aec.host_api = str(aec_dev["hostApi"])
                self._aec.last_error = None
                if ch == 1 and aec_max_ch >= 2:
                    self._aec_degraded_mono = True
                    self._aec_degraded_since_mono = self._aec_opened_mono
                    self.log.warning(
                        "Line-In AEC ref open in degraded 1-ch fallback: %s [%s @ %d Hz, 1/%d ch] (will retry 2-ch once WASAPI settles)",
                        aec_dev["name"],
                        aec_dev["hostApi"],
                        aec_sr,
                        aec_max_ch,
                    )
                else:
                    self._aec_degraded_mono = False
                    self._aec_degraded_since_mono = 0.0
                    self._aec_mono_recovery_attempts = 0
                    self.log.info(
                        "Line-In AEC ref open: %s [%s @ %d Hz, %d ch]",
                        aec_dev["name"],
                        aec_dev["hostApi"],
                        aec_sr,
                        ch,
                    )
                return
            except Exception as exc:
                last_err = str(exc)
                if ch >= 2 and 1 in aec_ch_order:
                    self.log.warning(
                        "Line-In AEC ref %d-ch open failed for %s [%s @ %d Hz] (%s); trying 1-ch fallback",
                        ch,
                        aec_dev["name"],
                        aec_dev["hostApi"],
                        aec_sr,
                        exc,
                    )
        self._aec.stream_open = False
        self._aec.last_error = last_err or f"Could not open AEC ref {aec_dev['name']}"
        self.log.warning("Line-In AEC ref unavailable (continuing S330-only): %s", self._aec.last_error)

    def _close_aec_stream_locked(self) -> None:
        astream = self._aec_stream
        self._aec_stream = None
        if astream is not None:
            with _PORTAUDIO_LOCK:
                try:
                    astream.stop()
                except Exception:
                    pass
                try:
                    astream.close()
                except Exception:
                    pass
            self.log.info("Line-In AEC ref closed (%s)", self._aec.device_name or "idle")
        self._aec.stream_open = False
        self._aec_opened_mono = 0.0
        self._aec_degraded_mono = False
        self._aec_degraded_since_mono = 0.0
        self._aec.reset()

    def _check_and_recover_aec_stream(self, now_m: float, *, can_reinit_all: bool = True) -> bool:
        """Detect stalled/inactive Line-In AEC reference stream and reopen in-place (returns True to request full PA reinit)."""
        if not (self.cfg.aec_enabled and self._allow_hardware_audio and self.cfg.aec_device_match):
            return False
        if self._stream is None:
            return False

        astream = self._aec_stream
        if astream is None:
            if (now_m - self._aec_last_reopen_mono) < 15.0:
                return False
            self._aec_last_reopen_mono = now_m
            with self._audio_lock:
                if self._stream is not None and self._aec_stream is None:
                    snap = list_audio_devices(force_refresh=False)
                    self._open_aec_stream_locked(snap, main_dev_index=self._stream_dev_index)
            with self.lock:
                self._bump_status_locked()
            return False

        try:
            aec_active = bool(astream.active)
        except Exception:
            aec_active = False
        aec_stale = self._aec.is_ref_stale(now_m, opened_mono=self._aec_opened_mono)
        age = self._aec.ref_age_sec(now_m)

        # WDM-KS astream.active can transiently report False across threads even while
        # callbacks are actively delivering samples (< 2.5 s old); treat fresh callbacks as healthy
        # so brief Windows CPU blips do not needlessly tear down and reset converged AEC weights.
        if not aec_stale and (aec_active or (age is not None and age < 2.5)):
            if self._aec_consec_stalls > 0 and self._aec_opened_mono > 0.0 and (now_m - self._aec_opened_mono) >= 30.0:
                self._aec_consec_stalls = 0
            if (
                self._aec_degraded_mono
                and can_reinit_all
                and self._aec_mono_recovery_attempts < 3
                and self._aec_degraded_since_mono > 0.0
                and (now_m - self._aec_degraded_since_mono) >= 15.0
                and (now_m - self._aec_last_reopen_mono) >= 15.0
            ):
                self._aec_last_reopen_mono = now_m
                self._aec_mono_recovery_attempts += 1
                self.log.info(
                    "Line-In AEC ref attempting clean 2-ch recovery from 1-ch fallback (%d/3)",
                    self._aec_mono_recovery_attempts,
                )
                with self._audio_lock:
                    if self._stream is not None:
                        snap = list_audio_devices(force_refresh=True)
                        self._open_aec_stream_locked(snap, main_dev_index=self._stream_dev_index)
                with self.lock:
                    self._bump_status_locked()
            return False

        if (now_m - self._aec_last_reopen_mono) < 5.0:
            return False

        self._aec_last_reopen_mono = now_m
        self._aec.ref_stall_reopens += 1
        if (now_m - self._aec_stall_window_mono) > 90.0:
            self._aec_consec_stalls = 0
            self._aec_stall_window_mono = now_m
        self._aec_consec_stalls += 1
        self.log.warning(
            "Line-In AEC ref stalled/inactive (active=%s, age=%.2fs, streak=%d) -> reopening",
            aec_active,
            age if age is not None else -1.0,
            self._aec_consec_stalls,
        )

        if self._aec_consec_stalls >= 3 and can_reinit_all:
            self._aec_consec_stalls = 0
            return True

        with self._audio_lock:
            if self._stream is not None:
                snap = list_audio_devices(force_refresh=False)
                self._open_aec_stream_locked(snap, main_dev_index=self._stream_dev_index)
        with self.lock:
            self._bump_status_locked()
        return False

    def _close_stream(self) -> None:
        with self._audio_lock:
            self._close_aec_stream_locked()
            stream = self._stream
            self._stream = None
            if stream is not None:
                with _PORTAUDIO_LOCK:
                    try:
                        stream.stop()
                    except Exception:
                        pass
                    try:
                        stream.close()
                    except Exception:
                        pass
                self.log.info("Room mic closed (%s)", self._stream_dev_name or "idle")
            self._stream_dev_index = -1
            self._stream_dev_name = ""
            self._stream_host_api = ""
            self._stream_opened_mono = 0.0
            self._last_mic_cb_mono = 0.0
        self._detector.reset()
        self._aec_vad_detector.reset()
        with self.lock:
            if self.listening:
                self.listening = False
                self._bump_status_locked()

    def _probe_wasapi_input_available(self, device_match: str) -> bool:
        """Non-destructively verify whether a usable Windows WASAPI input exists in a fresh subprocess."""
        if not self._allow_hardware_audio:
            return False
        probe_script = (
            "import sys, sounddevice as sd\n"
            "raw_q = (sys.argv[1] if len(sys.argv) > 1 else '').strip().lower()\n"
            "queries = [raw_q] if raw_q else ['powerconf', '']\n"
            "if raw_q:\n"
            "    for fb in ('powerconf', 'anker'):\n"
            "        if fb not in raw_q: queries.append(fb)\n"
            "devs = sd.query_devices()\n"
            "hosts = {}\n"
            "wasapi_in = []\n"
            "for i, d in enumerate(devs):\n"
            "    if int(d.get('max_input_channels') or 0) <= 0: continue\n"
            "    hi = int(d.get('hostapi', -1))\n"
            "    if hi not in hosts:\n"
            "        try: hosts[hi] = str(sd.query_hostapis(hi).get('name', ''))\n"
            "        except Exception: hosts[hi] = ''\n"
            "    if hosts[hi] == 'Windows WASAPI':\n"
            "        wasapi_in.append((i, str(d.get('name', '')), int(d.get('max_input_channels') or 1), int(round(float(d.get('default_samplerate') or 48000)))))\n"
            "for q in queries:\n"
            "    for idx, name, max_ch, sr in wasapi_in:\n"
            "        if q and q not in name.lower(): continue\n"
            "        for ch in (1, min(2, max_ch)):\n"
            "            try:\n"
            "                sd.check_input_settings(device=idx, channels=ch, samplerate=sr, dtype='float32')\n"
            "                print('WASAPI_OK')\n"
            "                sys.exit(0)\n"
            "            except Exception:\n"
            "                pass\n"
            "sys.exit(1)\n"
        )
        try:
            proc = subprocess.run(
                [sys.executable, "-c", probe_script, str(device_match or "")],
                capture_output=True,
                text=True,
                timeout=4.0,
                check=False,
                **_no_window_kwargs(),
            )
            return proc.returncode == 0 and "WASAPI_OK" in (proc.stdout or "")
        except Exception as exc:
            self.log.debug("Non-destructive WASAPI probe failed: %s", exc)
            return False

    def _capture_supervisor_loop(self) -> None:
        last_wasapi_probe = time.monotonic()
        last_denon_refresh = 0.0
        probe_intervals = (30.0, 120.0, 600.0)
        pending_force_reinit = False
        mic_reopen_backoff = 1.0
        while not self._stop_event.is_set():
            now_m = time.monotonic()
            self._expire_stale_context_if_needed(now_m)
            want = self.should_capture_now(now_m)
            now_ms = int(time.time() * 1000)

            # Auto-release wake duck if armed window expired with no command spoken
            if (
                self._oww_awaiting_cmd
                and now_ms >= self.armed_until_ms
                and now_ms >= self._oww_in_flight_until_ms
                and not self._detector.is_user_speaking()
            ):
                was_manual_timeout = bool(self._armed_by_manual_wake)
                self._oww_awaiting_cmd = False
                self._oww_in_flight_until_ms = 0
                self._armed_by_manual_wake = False
                self._oww_followup_after_lone_wake = False
                self._didnt_catch_streak = 0
                self._detector.reset()
                if self._oww_spotter is not None:
                    self._oww_spotter.reset()
                self._reset_ref_oww_spotter()
                with self._ref_veto_lock:
                    timeout_snap = self._pending_wake_ref_snap
                    self._pending_wake_ref_snap = None
                if not was_manual_timeout and timeout_snap is not None:
                    self._maybe_learn_false_duck_song(timeout_snap, transcript="", reason="oww_armed_timeout_no_utt")
                self._release_wake_duck_async()
                with self.lock:
                    self._bump_status_locked()

            # Periodically refresh Denon status cache while listening & idle so wake-duck executes in 1 HTTP call
            if (
                want
                and self._using_oww_spotter()
                and not self._oww_awaiting_cmd
                and not self._wake_duck_held
                and (now_m - last_denon_refresh) >= 3.0
            ):
                last_denon_refresh = now_m
                ref_fn = self._wake_duck_cbs.get("refresh")
                if callable(ref_fn):
                    threading.Thread(target=ref_fn, name="armory-denon-cache", daemon=True).start()

            if want:
                if self._stream is None:
                    if not self._open_stream(force_reinit=pending_force_reinit):
                        pending_force_reinit = False
                        self._stop_event.wait(2.5)
                        continue
                    pending_force_reinit = False
                    last_wasapi_probe = time.monotonic()
                else:
                    # Check stream health: tolerate transient `not active` unless callback age >= 2.0s or stream closed
                    stream_err = False
                    try:
                        active = bool(self._stream.active)
                    except Exception:
                        active = False
                        stream_err = True
                    cb_ref = self._last_mic_cb_mono if self._last_mic_cb_mono > 0.0 else self._stream_opened_mono
                    cb_age = (now_m - cb_ref) if cb_ref > 0.0 else (999.0 if not active else 0.0)
                    if not active and (stream_err or cb_age >= 2.0):
                        self.log.warning(
                            "Room mic stream stalled/inactive (active=%s, age=%.2fs, dev=%s [%s]) -> reinit in %.1fs",
                            active,
                            cb_age,
                            self._stream_dev_name or self.cfg.device_match,
                            self._stream_host_api or "?",
                            mic_reopen_backoff,
                        )
                        pending_force_reinit = True
                        self._close_stream()
                        self._stop_event.wait(mic_reopen_backoff)
                        mic_reopen_backoff = min(4.0, mic_reopen_backoff * 2.0)
                        continue
                    if active and self._stream_opened_mono > 0.0 and (now_m - self._stream_opened_mono) >= 10.0 and cb_age < 2.0:
                        mic_reopen_backoff = 1.0
                    probe_now_ms = int(time.time() * 1000)
                    voice_idle = (
                        not self._detector._in_speech
                        and probe_now_ms >= self.armed_until_ms
                        and not self._oww_awaiting_cmd
                        and probe_now_ms >= self._oww_in_flight_until_ms
                        and not self._wake_duck_held
                        and now_m >= max(self._mute_until_mono, self._remote_mic_mute_until_mono)
                    )
                    if self._check_and_recover_aec_stream(now_m, can_reinit_all=voice_idle):
                        pending_force_reinit = True
                        self._close_stream()
                        self._stop_event.wait(0.5)
                        continue
                    # If on WDM-KS fallback (RDP) and idle, probe WASAPI non-destructively before tearing down live streams
                    if (
                        self._stream_host_api == "Windows WDM-KS"
                        and self._wasapi_probe_misses < len(probe_intervals)
                        and voice_idle
                    ):
                        interval = probe_intervals[self._wasapi_probe_misses]
                        if (time.monotonic() - last_wasapi_probe) >= interval:
                            last_wasapi_probe = time.monotonic()
                            if self._probe_wasapi_input_available(self.cfg.device_match):
                                self.log.info(
                                    "WASAPI endpoint confirmed available for '%s' -> upgrading from WDM-KS",
                                    self.cfg.device_match,
                                )
                                self._wasapi_probe_misses = 0
                                pending_force_reinit = True
                                self._close_stream()
                                continue
                            self._wasapi_probe_misses += 1
                            self.log.debug(
                                "Non-destructive WASAPI probe unavailable for '%s' (miss %d/%d); keeping live WDM-KS stream",
                                self.cfg.device_match,
                                self._wasapi_probe_misses,
                                len(probe_intervals),
                            )
            else:
                mic_reopen_backoff = 1.0
                if self._stream is not None:
                    self._close_stream()

            self._stop_event.wait(0.35)

        self._close_stream()

    def _transcribe_utterance(self, audio16: np.ndarray, *, from_rescue: bool = False, remote_mic: bool = False) -> str:
        return self._transcribe_conf(audio16, from_rescue=from_rescue, remote_mic=remote_mic)[0]

    def _transcribe_conf(
        self,
        audio16: np.ndarray,
        *,
        from_rescue: bool = False,
        remote_mic: bool = False,
        model_override: Any | None = None,
        as_remote_audio: bool | None = None,
    ) -> tuple[str, float | None]:
        """Whisper decode returning ``(text, mean avg_logprob)`` (lp closer to 0.0 = more certain; None if unknown)."""
        with self.lock:
            wake = self._effective_wake_word_locked()
            phrases = list(self.bias_phrases)
            fn = self._asr_transcribe_fn
            model = model_override if model_override is not None else self._model
            workout_active = bool(self.context_active or self.wallboard_active)
        replay_active = self._is_replay_active()
        prompt, hotwords = (
            build_remote_mic_prompt(wake, phrases)
            if remote_mic
            else build_whisper_prompt(wake, phrases, workout_active=workout_active, replay_active=replay_active)
        )
        eff_prompt = None if from_rescue else prompt
        if fn is not None and model_override is None:
            raw = str(fn(audio16, eff_prompt or "", hotwords) or "").strip()
            lp_out: float | None = None
        elif model is None:
            return "", None
        else:
            use_remote_prep = remote_mic if as_remote_audio is None else bool(as_remote_audio)
            prepared = prepare_remote_mic_audio(audio16) if use_remote_prep else prepare_asr_audio(audio16)
            eff_beam = max(1, min(5, int(self.cfg.beam_size or 1)))
            fit_prompt, fit_hotwords = fit_whisper_prompt_budget(
                eff_prompt,
                hotwords,
                max_new_tokens=WHISPER_MAX_NEW_TOKENS,
                max_length=int(getattr(model, "max_length", WHISPER_MAX_LENGTH) or WHISPER_MAX_LENGTH),
                hf_tokenizer=getattr(model, "hf_tokenizer", None),
            )
            with self._whisper_gpu_lock:
                segs, _info = model.transcribe(
                    prepared,
                    language="en",
                    beam_size=eff_beam,
                    best_of=eff_beam,
                    temperature=0.0,
                    condition_on_previous_text=False,
                    vad_filter=False,
                    no_speech_threshold=(0.55 if from_rescue else 0.72),
                    log_prob_threshold=(-0.85 if from_rescue else -1.2),
                    repetition_penalty=1.15,
                    no_repeat_ngram_size=3,
                    max_new_tokens=WHISPER_MAX_NEW_TOKENS,
                    initial_prompt=fit_prompt,
                    hotwords=fit_hotwords,
                )
                seg_list = list(segs)
            kept: list[str] = []
            lps: list[float] = []
            for s in seg_list:
                if from_rescue:
                    ns_prob = float(getattr(s, "no_speech_prob", 0.0) or 0.0)
                    avg_lp = float(getattr(s, "avg_logprob", 0.0) or 0.0)
                    if ns_prob > 0.55 or avg_lp < -0.85:
                        continue
                st = str(getattr(s, "text", "") or "").strip()
                if st:
                    kept.append(st)
                    lps.append(float(getattr(s, "avg_logprob", 0.0) or 0.0))
            raw = " ".join(kept).strip()
            lp_out = (sum(lps) / len(lps)) if lps else None
        if raw and is_prompt_echo(raw, prompt):
            self.log.debug("Dropped Whisper prompt-echo hallucination: %s", raw)
            return "", None
        return raw, lp_out

    def _asr_worker_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                raw_item = self._utt_queue.get(timeout=0.4)
            except queue.Empty:
                continue
            if self._stop_event.is_set():
                break
            from_rescue = False
            rescue_score = 0.0
            oww_meta: dict[str, Any] = {}
            if isinstance(raw_item, tuple) and len(raw_item) == 5:
                audio16, from_oww, from_rescue, rescue_score, raw_meta = raw_item
                if isinstance(raw_meta, dict):
                    oww_meta = raw_meta
            elif isinstance(raw_item, tuple) and len(raw_item) == 4:
                audio16, from_oww, from_rescue, rescue_score = raw_item
            elif isinstance(raw_item, tuple) and len(raw_item) == 2:
                audio16, from_oww = raw_item
            else:
                audio16, from_oww = raw_item, False
            oww_score = oww_meta.get("owwScore") if oww_meta else None
            aec_active_at_wake = oww_meta.get("aecActive") if oww_meta else None
            line_in_db_at_wake = oww_meta.get("lineInDb") if oww_meta else None
            oww_followup = bool(oww_meta.get("followup")) if oww_meta else False
            remote_mic = bool(oww_meta.get("remoteMic")) if oww_meta else False
            ref_veto_check = bool(oww_meta.get("refVetoCheck")) if oww_meta else False
            ref_oww_score = float(oww_meta.get("refOwwScore") or 0.0) if oww_meta else 0.0
            ref_slice = oww_meta.get("refSlice") if oww_meta else None
            queued_mono = float(oww_meta.get("queuedMono") or 0.0) if oww_meta else 0.0
            if from_rescue:
                if (
                    (queued_mono > 0.0 and (time.monotonic() - queued_mono) > 2.5)
                    or self._is_show_active()
                    or (self._oww_awaiting_cmd and not self._oww_followup_after_lone_wake)
                ):
                    continue
            t0 = time.perf_counter()
            text = ""
            asr_lp: float | None = None
            asr_stage = ""
            drop_reason = ""
            raw_debug_text = ""
            alt_text = ""
            with self.lock:
                has_custom_fn = self._asr_transcribe_fn is not None
                fast_mdl = self._fast_model if not has_custom_fn else None
                active_w = self._active_set_weight
                active_r = self._active_set_reps
                cur_wakes = (self._effective_wake_word_locked(), *self.cfg.extra_wake_words)
                grace_open = bool(
                    self._oww_followup_after_lone_wake
                    or (int(time.time() * 1000) < self._idle_local_grace_until_ms)
                )
            if line_in_db_at_wake is None and self._aec is not None:
                try:
                    line_in_db_at_wake = float(self._aec.status_dict().get("lineInDb", -99.0) or -99.0)
                except Exception:
                    line_in_db_at_wake = -99.0
            audio_active = bool(aec_active_at_wake) or (
                line_in_db_at_wake is not None and float(line_in_db_at_wake) > -52.0
            )
            local_matcher = self._local_command_matcher
            halluc_fn = lambda t: is_hallucination(t) or _arb_is_repetition(t)  # noqa: E731

            def _local_key(t: str) -> str | None:
                if local_matcher is None or not t or halluc_fn(t):
                    return None
                try:
                    return local_matcher(t)
                except Exception:
                    return None

            def _is_lone_wake_txt(t: str) -> bool:
                return bool(
                    t
                    and not halluc_fn(t)
                    and matches_any_wake_word(t, cur_wakes)
                    and not strip_any_wake_word(t, cur_wakes)
                )

            # PowerConf "Hey Jarvis" Dual-Brain path: parallel base.en (GPU) + Cohere 2 Nano (CPU, falling back to Parakeet v2)
            # -> small.en -> music-gated Kim
            using_cohere = bool(self._cohere_nano.ready)
            room_cpu_asr = self._cohere_nano if using_cohere else self._parakeet
            use_dual = from_oww and not from_rescue and not remote_mic and not has_custom_fn and room_cpu_asr.ready and audio16.size >= int(0.4 * SAMPLE_RATE_16K)
            if use_dual:
                try:
                    f_para = self._arb_pool.submit(room_cpu_asr.recognize, audio16)
                    first_src = "base" if fast_mdl is not None else "small"
                    w_txt, w_lp = self._transcribe_conf(audio16, from_rescue=False, remote_mic=False, model_override=fast_mdl)
                    s_txt: str = ""
                    s_lp: float | None = None
                    w_local = _local_key(w_txt)
                    w_is_lookup = bool(w_local and str(w_local).startswith("lookup:"))
                    # Quiet-room Stage-1 shortcut: if base.en cleanly matched a known local room/show/AV command,
                    # fast-exit immediately on high confidence (-0.35) or give the CPU brain a short confirm window.
                    # For web lookups ("lookup:..."), give Cohere 2 Nano 1.20 s (Parakeet 0.45 s) after base.en
                    # so unprompted general-English proper nouns & technical terms finish cleanly for Gemini.
                    para_timeout = (
                        (1.20 if using_cohere else 0.45)
                        if w_is_lookup
                        else 0.04
                        if (not audio_active and w_local and w_lp is not None and w_lp >= -0.35)
                        else (0.45 if using_cohere else 0.22)
                        if (not audio_active and w_local and w_lp is not None and w_lp >= -0.45)
                        else 3.5
                    )
                    p_txt = ""
                    try:
                        p_txt = f_para.result(timeout=para_timeout)
                    except concurrent.futures.TimeoutError:
                        self.log.debug("S330 CPU ASR skipped via quiet-room Stage-1 local shortcut (%s)", w_local)
                    except Exception as exc:  # noqa: BLE001
                        self.log.debug("S330 CPU ASR error: %s", exc)
                    p_local = _local_key(p_txt)

                    # Fast-exit 1: Stage-1 local room/show/AV command match (skips small.en + Kim completely!)
                    local_fast_txt = ""
                    local_fast_lp: float | None = w_lp
                    if w_local and p_local and w_local == p_local:
                        if str(w_local).startswith("lookup:") and p_txt and not halluc_fn(p_txt):
                            # Prefer unprompted Parakeet text for general-English web queries; keep base.en as alt.
                            if w_txt and matches_any_wake_word(w_txt, cur_wakes) and not matches_any_wake_word(p_txt, cur_wakes):
                                local_fast_txt = f"{format_wake_display(cur_wakes[0])}, {p_txt}"
                            else:
                                local_fast_txt = p_txt
                            alt_text = w_txt
                        else:
                            local_fast_txt = w_txt
                        local_fast_lp = w_lp
                        asr_stage = "s1_local_agree"
                    elif w_local and not p_local and (w_lp is None or w_lp >= -0.68):
                        p_is_other_cmd = bool(p_txt and not halluc_fn(p_txt) and _arb_looks_like_command(p_txt))
                        if not p_is_other_cmd or (not audio_active and w_lp is not None and w_lp >= -0.45):
                            local_fast_txt = w_txt
                            if str(w_local).startswith("lookup:") and p_txt and not halluc_fn(p_txt):
                                alt_text = p_txt
                            local_fast_lp = w_lp
                            asr_stage = "s1_local_base"
                    elif p_local and not w_local:
                        w_is_other_cmd = bool(
                            w_txt
                            and not halluc_fn(w_txt)
                            and _arb_looks_like_command(w_txt)
                            and (w_lp is None or w_lp >= -0.68)
                        )
                        if not w_is_other_cmd:
                            # Preserve verified wake word if base.en heard it and Parakeet dropped the prefix.
                            if w_txt and matches_any_wake_word(w_txt, cur_wakes) and not matches_any_wake_word(p_txt, cur_wakes):
                                local_fast_txt = f"{format_wake_display(cur_wakes[0])}, {p_txt}"
                            else:
                                local_fast_txt = p_txt
                            if str(p_local).startswith("lookup:") and w_txt and not halluc_fn(w_txt):
                                alt_text = w_txt
                            local_fast_lp = w_lp
                            asr_stage = "s1_local_para"

                    # Fast-exit 2: Stage-1 bare lone wake ("Hey Jarvis") — arm immediately without Stage 2/3!
                    lone_wake_fast_txt = ""
                    if not local_fast_txt:
                        w_lone = _is_lone_wake_txt(w_txt) and (w_lp is None or w_lp >= -0.80)
                        p_lone = _is_lone_wake_txt(p_txt)
                        p_empty = not str(p_txt or "").strip()
                        if (w_lone and p_lone) or (not audio_active and w_lone and p_empty and (w_lp is None or w_lp >= -0.55)):
                            lone_wake_fast_txt = w_txt
                            asr_stage = "s1_lone_wake"

                    if local_fast_txt:
                        text = _arb_normalize_for_app(local_fast_txt)
                        asr_lp = local_fast_lp
                    elif lone_wake_fast_txt:
                        text = lone_wake_fast_txt
                        asr_lp = w_lp
                    else:
                        cands = [_ArbCand(first_src, w_txt, w_lp), _ArbCand("parakeet", p_txt, None)]
                        d = _arb_decide(cands, is_halluc=halluc_fn, active_weight=active_w, active_reps=active_r)
                        if d.confident:
                            asr_stage = f"s1_{d.reason}"
                        if not d.confident and fast_mdl is not None:
                            s_txt, s_lp = self._transcribe_conf(audio16, from_rescue=False, remote_mic=False)
                            s_local = _local_key(s_txt)
                            if s_local and (s_lp is None or s_lp >= -0.68):
                                text = _arb_normalize_for_app(s_txt)
                                asr_lp = s_lp
                                asr_stage = "s2_local"
                            else:
                                cands.append(_ArbCand("small", s_txt, s_lp))
                                d = _arb_decide(cands, is_halluc=halluc_fn, active_weight=active_w, active_reps=active_r)
                                if d.confident:
                                    asr_stage = f"s2_{d.reason}"
                        if not text:
                            # Stage 3 (Kim_Vocal_2) is strictly gated on live room/TV audio (lineInDb > -52 dB or AEC active):
                            # in a quiet room Kim adds ~1.4s latency and degrades clean speech (D025).
                            if not d.confident and audio_active and self._vocal.ready:
                                clean_pc = self._vocal.strip(audio16)
                                k_txt, k_lp = self._transcribe_conf(clean_pc, from_rescue=False, remote_mic=False, as_remote_audio=True)
                                k_local = _local_key(k_txt)
                                if k_local and (k_lp is None or k_lp >= -0.75):
                                    text = _arb_normalize_for_app(k_txt)
                                    asr_lp = k_lp
                                    asr_stage = "s3_kim_local"
                                else:
                                    cands.append(_ArbCand("kim", k_txt, k_lp))
                                    d = _arb_decide(cands, final=True, is_halluc=halluc_fn, active_weight=active_w, active_reps=active_r)
                                    if d.confident:
                                        asr_stage = f"s3_kim_{d.reason}"
                            else:
                                d = _arb_decide(cands, final=True, is_halluc=halluc_fn, active_weight=active_w, active_reps=active_r)
                                if d.confident and not asr_stage:
                                    asr_stage = f"s2_final_{d.reason}"
                        if not text:
                            if d.confident and d.text:
                                text = _arb_normalize_for_app(d.text)
                                asr_lp = d.cand.lp if d.cand else w_lp
                            else:
                                fb_cands = [
                                    (txt_c, lp_c)
                                    for (txt_c, lp_c) in ((w_txt, w_lp), (s_txt, s_lp))
                                    if txt_c and not halluc_fn(txt_c)
                                ]
                                lone_wake_cands = [
                                    (txt_c, lp_c)
                                    for (txt_c, lp_c) in [*fb_cands, (p_txt, -0.45)]
                                    if txt_c
                                    and matches_any_wake_word(txt_c, cur_wakes)
                                    and not strip_any_wake_word(txt_c, cur_wakes)
                                    and (lp_c is None or lp_c >= -0.95)
                                ]
                                if lone_wake_cands:
                                    raw_fb, fb_lp = max(lone_wake_cands, key=lambda x: -99.0 if x[1] is None else float(x[1]))
                                    is_lone_wake = True
                                elif fb_cands:
                                    raw_fb, fb_lp = max(fb_cands, key=lambda x: -99.0 if x[1] is None else float(x[1]))
                                    is_lone_wake = False
                                else:
                                    raw_fb, fb_lp = "", w_lp
                                    is_lone_wake = False
                                bare_fb = bool(raw_fb) and len(_arb_number_key(raw_fb)) == 1 and not _arb_looks_like_command(raw_fb)
                                if (
                                    raw_fb
                                    and d.reason != "silence_guarded"
                                    and not bare_fb
                                    and (
                                        is_lone_wake
                                        or (len(raw_fb.split()) >= 2 and fb_lp is not None and fb_lp >= -0.75)
                                    )
                                ):
                                    text, asr_lp = _arb_normalize_for_app(raw_fb), fb_lp
                                    if not asr_stage:
                                        asr_stage = "s2_lone_wake_fb" if is_lone_wake else "s2_fb"
                                else:
                                    text, asr_lp = "", fb_lp
                                    drop_reason = str(d.reason or "dual_brain_rejected")
                                    raw_debug_text = str(d.text or raw_fb or next((c.text for c in reversed(cands) if c.text), "")).strip()
                                    if not asr_stage:
                                        asr_stage = "s3_drop" if (audio_active and self._vocal.ready) else "s2_drop"
                except Exception as exc:
                    self.log.warning("S330 Dual-Brain ASR error: %s", exc)
                    text = ""
                    drop_reason = "dual_brain_error"
                    asr_stage = "dual_error"
            elif from_rescue and not has_custom_fn and fast_mdl is not None:
                # Fast tier2_rescue: screen background room chatter with base.en (~180 ms) instead of small.en (~900 ms).
                # Drop 99.5% of non-wake chatter immediately; only confirm with small.en if wake matched ambiguously.
                try:
                    text, asr_lp = self._transcribe_conf(
                        audio16, from_rescue=True, remote_mic=remote_mic, model_override=fast_mdl
                    )
                    asr_stage = "rescue_base"
                except Exception as exc:
                    self.log.warning("ASR rescue fast transcription error: %s", exc)
                    continue
                if text and not halluc_fn(text):
                    wake_hit = matches_any_wake_word(text, cur_wakes)
                    if wake_hit or grace_open:
                        tail_now = strip_any_wake_word(text, cur_wakes) if wake_hit else text
                        need_confirm = (
                            (asr_lp is not None and asr_lp < -0.65)
                            or not tail_now
                            or (
                                wake_hit
                                and not _local_key(text)
                                and not looks_like_workout_app_command(
                                    text,
                                    cur_wakes[0],
                                    replay_active=bool(self.context_active or self.wallboard_active or self._is_replay_active()),
                                )
                            )
                        )
                        if need_confirm and self._model is not None:
                            try:
                                s_txt, s_lp = self._transcribe_conf(audio16, from_rescue=True, remote_mic=remote_mic)
                                if s_txt and not halluc_fn(s_txt):
                                    s_wake = matches_any_wake_word(s_txt, cur_wakes)
                                    s_tail = strip_any_wake_word(s_txt, cur_wakes) if s_wake else s_txt
                                    if (s_wake and s_tail) or (grace_open and not wake_hit):
                                        text, asr_lp = s_txt, s_lp
                                        asr_stage = "rescue_small"
                            except Exception as exc:
                                self.log.debug("ASR rescue small.en confirm error: %s", exc)
                    else:
                        # Non-wake background chatter screened out by base.en — skip small.en and emit path.
                        continue
            else:
                try:
                    text, asr_lp = self._transcribe_conf(audio16, from_rescue=from_rescue, remote_mic=remote_mic)
                    asr_stage = "rescue_single" if from_rescue else "single_whisper"
                except Exception as exc:
                    self.log.warning("ASR transcription error: %s", exc)
                    continue
                # PowerConf fallback when Parakeet isn't ready: strip leftover music with Kim vocal AI ONLY when room audio is active
                if (
                    from_oww
                    and not from_rescue
                    and not remote_mic
                    and not has_custom_fn
                    and audio_active
                    and audio16.size >= int(0.4 * SAMPLE_RATE_16K)
                    and self._vocal.ready
                ):
                    bare_num = bool(text) and len(_arb_number_key(text)) == 1 and not _arb_looks_like_command(text)
                    bad = (
                        not text
                        or is_hallucination(text)
                        or _arb_is_repetition(text)
                        or bare_num
                        or (asr_lp is not None and asr_lp < -0.80)
                    )
                    if bad:
                        try:
                            clean_pc = self._vocal.strip(audio16)
                            txt2, lp2 = self._transcribe_conf(clean_pc, from_rescue=False, remote_mic=True)
                            orig_bad = (not text) or is_hallucination(text) or _arb_is_repetition(text)
                            clean_ok = bool(txt2) and not is_hallucination(txt2) and not _arb_is_repetition(txt2)
                            cmd2 = clean_ok and _arb_looks_like_command(txt2)
                            lp2v = -0.60 if lp2 is None else lp2
                            better = clean_ok and (
                                (bare_num and cmd2 and lp2v >= -1.0)
                                or (orig_bad and (cmd2 or lp2v >= -0.60) and lp2v >= -0.90)
                                or (asr_lp is not None and lp2v > asr_lp + 0.15 and lp2v >= -0.80)
                            )
                            self.log.info("S330 Kim rescue: %r (lp=%s) -> %r (lp=%s) %s", text, asr_lp, txt2, lp2, "ADOPT" if better else "keep")
                            if better:
                                text = txt2
                                asr_stage = "s3_kim_fallback"
                        except Exception as exc:  # noqa: BLE001
                            self.log.debug("S330 Kim rescue error: %s", exc)
            dt_ms = int(round((time.perf_counter() - t0) * 1000.0))
            if not text or is_hallucination(text):
                if from_oww:
                    with self.lock:
                        was_manual_miss = bool(self._armed_by_manual_wake and self._oww_awaiting_cmd)
                        self._oww_in_flight_until_ms = 0
                        self._oww_awaiting_cmd = False
                        self._armed_by_manual_wake = False
                        self._oww_followup_after_lone_wake = False
                    with self._ref_veto_lock:
                        miss_snap = self._pending_wake_ref_snap
                        self._pending_wake_ref_snap = None
                    if not was_manual_miss and miss_snap is not None:
                        self._maybe_learn_false_duck_song(
                            miss_snap,
                            transcript=raw_debug_text or text,
                            reason=drop_reason or ("hallucination" if text else "empty_asr"),
                        )
                    if was_manual_miss and self.cfg.speaker_readback:
                        self.play_error_chime()
                    self._release_wake_duck_async()
                    self._log_voice_event(
                        "utterance",
                        {
                            "tier": "tier1_oww",
                            "source": ("manual_wake" if was_manual_miss else "mic"),
                            "utteranceTsMs": int(time.time() * 1000),
                            "emitted": False,
                            "asrDropped": True,
                            "reason": drop_reason or ("hallucination" if text else "empty_asr"),
                            **({"asrStage": asr_stage} if asr_stage else {}),
                            "transcript": raw_debug_text or text,
                            "owwScore": round(float(oww_score), 3) if oww_score is not None else 0.0,
                            "latencyMs": int(dt_ms),
                            "rescueScore": 0.0,
                        },
                    )
                continue
            if from_rescue and ref_veto_check:
                with self.lock:
                    cur_wakes = (self._effective_wake_word_locked(), *self.cfg.extra_wake_words)
                if matches_any_wake_word(text, cur_wakes):
                    ref_matched = False
                    ref_txt = ""
                    if isinstance(ref_slice, np.ndarray) and ref_slice.size >= 4000:
                        try:
                            ref_txt, _ = self._transcribe_conf(ref_slice, from_rescue=True, remote_mic=False)
                            ref_matched = bool(ref_txt and matches_any_wake_word(ref_txt, cur_wakes))
                        except Exception as exc:
                            self.log.debug("Tier-2 Line-In ref check error: %s", exc)
                    if ref_matched:
                        self._bump_ref_veto_stat("tier2TvDrops", 1)
                        self.log.info(
                            "Dropped Tier-2 wake matching Denon Line-In (ref_oww=%.3f, mic=%r, ref=%r)",
                            ref_oww_score,
                            text,
                            ref_txt,
                        )
                        self._log_voice_event(
                            "utterance",
                            {
                                "tier": "tier2_rescue",
                                "source": ("remote_mic" if remote_mic else "mic"),
                                "utteranceTsMs": int(time.time() * 1000),
                                "emitted": False,
                                "refVetoDropped": True,
                                "reason": "linein_tier2_wake_match",
                                "transcript": text,
                                "refTranscript": ref_txt,
                                "refOwwScore": round(ref_oww_score, 3),
                                "latencyMs": int(dt_ms),
                                "rescueScore": round(float(rescue_score), 3),
                            },
                        )
                        continue
                    self._bump_ref_veto_stat("tier2RescuesDuringVeto", 1)
            if remote_mic:
                self._save_remote_mic_debug_clip(
                    audio16,
                    {
                        "tsMs": int(time.time() * 1000),
                        "source": "armoryclicker_hot",
                        "from_oww": bool(from_oww),
                        "from_rescue": bool(from_rescue),
                        "transcript": text,
                        "latency_ms": dt_ms,
                    },
                )
            pool = self._local_cmd_pool
            if pool is not None:
                try:
                    pool.submit(
                        self._emit_transcript,
                        text,
                        dt_ms,
                        False,
                        from_oww=from_oww,
                        from_rescue=from_rescue,
                        rescue_score=rescue_score,
                        oww_score=oww_score,
                        aec_active_at_wake=aec_active_at_wake,
                        oww_followup=oww_followup,
                        asr_stage=asr_stage,
                        alt_transcript=alt_text,
                    )
                    continue
                except Exception:
                    pass
            self._emit_transcript(
                text,
                latency_ms=dt_ms,
                force_emit=False,
                from_oww=from_oww,
                from_rescue=from_rescue,
                rescue_score=rescue_score,
                oww_score=oww_score,
                aec_active_at_wake=aec_active_at_wake,
                oww_followup=oww_followup,
                asr_stage=asr_stage,
                alt_transcript=alt_text,
            )
