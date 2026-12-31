"""Overnight Post-Workout Voice Dissection & Safe Revertible Optimizer for The Armory.

Runs at 02:00 AM daily via Windows Scheduled Task (`ArmoryVoiceNightlyAudit`):
  1. Smart-skips rest / non-strength days (zero CPU/GPU work, zero morning buzz).
  2. Dissects the full strength workout's room mic (`aud_*.m4a`) + paired Denon Line-In
     reference (`ref_*.m4a`, passed through `LineInAecProcessor`) using heavyweight offline
     GPU Whisper (`medium.en`, `beam_size=5`) to find every spoken `"Hey Armory..."` command.
  3. Matches 1-to-1 against live telemetry (`S:\\ArmoryCam\\logs\\voice_events.jsonl`) to
     score Tier-1 instant ducks, Tier-2 AEC-VAD rescues, misses, false ducks, and false emits.
  4. Sweeps real-world streaming parameters (`wakeThreshold`, `armory_v0.1` vs
     `hey_armory_v0.1`, `aecResOverSub`, `aecResGMin`, `aecVadThreshold`, `rescueThreshold`)
     against that workout's real audio.
  5. With `--auto-apply`, backs up the current voice config to
     `S:\\ArmoryCam\\audits\\rollback_<ts>.json` (1-command `--rollback`) and applies ONLY
     bounded numeric config improvements that strictly increase hit/Tier-1 performance with
     zero added false ducks or false emits. Never modifies Python source code.
  6. Writes `S:\\ArmoryCam\\audits\\YYYY-MM-DD_voice_audit.{md,json}` and queues
     `pending_morning_notify.json` for 07:30 AM `ntfy` delivery (`--deliver-pending`).
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
import gc
import json
import logging
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from typing import Any, Callable, Sequence
import urllib.error
import urllib.request
import wave

import numpy as np

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

from aec_linein import LineInAecProcessor, SAMPLE_RATE_16K  # noqa: E402
from nightly_asr_shadow import load_day_clicker_clips, render_shadow_markdown, run_clicker_shadow_audit  # noqa: E402
from room_voice import (  # noqa: E402
    OWW_FRAME_SAMPLES,
    OpenWakeWordSpotter,
    RoomVoiceConfig,
    SileroStreamingVad,
    UtteranceDetector,
    VAD_FRAME_SAMPLES,
    _load_whisper_model,
    _register_cuda_dll_dirs,
    is_hallucination,
    matches_wake_word,
    prepare_asr_audio,
    resample_to_mono_16k,
    resolve_oww_model_name,
    strip_wake_word,
)

DEFAULT_ROOT = Path(r"S:\ArmoryCam")
DEFAULT_BACKUP = Path(r"J:\My Drive\Backups\ArmoryFit Backup\armory-fit-latest.json")
DEFAULT_SERVER_URL = "http://127.0.0.1:8766"
DEFAULT_TAILNET_REPORT_BASE = "http://optiplex.tail985e99.ts.net:8766"
DEFAULT_LAN_REPORT_BASE = "http://192.168.1.152:8766"
DEFAULT_NTFY_SCRIPT = Path(r"C:\Users\davef\.gemini\config\skills\ntfy-alerts\scripts\send_ntfy.py")

_SEG_RE = re.compile(r"^(aud|ref)_(\d+)_(\d+)\.m4a$")

# Bounded safe numeric ranges for --auto-apply (never touches source code or wake word silently)
SAFE_PARAM_BOUNDS: dict[str, tuple[float, float]] = {
    "wakeThreshold": (0.30, 0.50),
    "rescueThreshold": (0.06, 0.22),
    "aecResOverSub": (0.80, 1.35),
    "aecResGMin": (0.12, 0.30),
    "aecVadThreshold": (0.34, 0.52),
}

_AUDIT_INITIAL_PROMPT = (
    "Armory gym workout log: 185 for 10, 225 for 8, RPE 8, RPE 8.5, "
    "check, done, skip, next, back, undo, start timer, rest, open the gym, "
    "close the gym, pause, resume, lights on, lights off, tread fan on, tread fan off, treadmill fan."
)

# Phonetic near-misses that offline Whisper occasionally emits under heavy rock music
_WAKE_FUZZY_RE = re.compile(
    r"\b(?:hey[\s,;:.\-]+)?(?:armory|armery|armori|armoury|armour\s*y|armoree|arm\s+ready)\b",
    re.IGNORECASE,
)
_WAKE_SOFT_HEY_RE = re.compile(
    r"\bhey[\s,;:.\-]+(?:harmony|emery|amory|henry|marry|memory|armour)\b",
    re.IGNORECASE,
)
_JARVIS_FUZZY_RE = re.compile(
    r"\b(?:hey[\s,;:.\-]+)?(?:jarvis|jarvas|jarvus|jarves|jarvish|jarvies|gervis)\b",
    re.IGNORECASE,
)
_JARVIS_SOFT_HEY_RE = re.compile(
    r"\bhey[\s,;:.\-]+(?:travis|service|davis|marvis|javis|garvis|jarret|jarrod|george)\b",
    re.IGNORECASE,
)
_ATLAS_FUZZY_RE = re.compile(
    r"\b(?:hey[\s,;:.\-]+)?(?:atlas|atlass|atlus|atlis)\b",
    re.IGNORECASE,
)
_ATLAS_SOFT_HEY_RE = re.compile(
    r"\bhey[\s,;:.\-]+(?:alice|alex|at\s+last|at\s+us)\b",
    re.IGNORECASE,
)
_GYM_CMD_HINT_RE = re.compile(
    r"\b(?:\d+(?:\.\d+)?|record|recording|clip|log|logged|check|done|set|reps?|rpe|"
    r"open|close|shut|gym|lights?|fans?|tread(?:mill)?|skip|next|previous|back|undo|rest|timer|pause|resume|"
    r"stop|start|weight|pounds?|lbs?|for|plus|minus|pr|bench|squat|deadlift|press)\b",
    re.IGNORECASE,
)


def normalize_audit_wake_words(
    wake_words: Sequence[str] | None,
    *,
    fallback: str = "hey armory",
) -> list[str]:
    """Normalize and deduplicate wake phrases while preserving order."""
    out: list[str] = []
    seen: set[str] = set()
    raw_list = list(wake_words) if wake_words is not None else []
    for raw in raw_list:
        clean = re.sub(r"\s+", " ", str(raw or "").strip().lower())
        if clean and clean not in seen:
            seen.add(clean)
            out.append(clean)
    if not out:
        fb = re.sub(r"\s+", " ", str(fallback or "hey armory").strip().lower()) or "hey armory"
        out.append(fb)
    return out


def collect_day_wake_words(
    base_cfg: dict[str, Any],
    live_events: Sequence[dict[str, Any]],
) -> list[str]:
    """Collect active wake phrase(s) from live config plus same-day `wake_tier1` telemetry."""
    cands: list[str] = []
    cfg_wake = str(base_cfg.get("wakeWord") or "").strip()
    if cfg_wake:
        cands.append(cfg_wake)
    for ev in live_events:
        if ev.get("kind") == "wake_tier1":
            ww = str(ev.get("wakeWord") or "").strip()
            if ww:
                cands.append(ww)
    return normalize_audit_wake_words(cands, fallback="hey armory")


def build_audit_initial_prompt(wake_words: Sequence[str] | None = None) -> str:
    """Build an offline Whisper `initial_prompt` seeded with the day's active wake phrase(s)."""
    norm = normalize_audit_wake_words(wake_words, fallback="hey armory")
    examples: list[str] = []
    for w in norm[:3]:
        disp = " ".join(part[:1].upper() + part[1:] for part in w.split(" ") if part)
        if not disp:
            continue
        examples.append(f"{disp}, done. {disp}, record this. {disp}, open the gym. {disp}, close the gym.")
    prefix = " ".join(examples)
    return f"{prefix} {_AUDIT_INITIAL_PROMPT}".strip() if prefix else _AUDIT_INITIAL_PROMPT


def _dbfs(rms: float) -> float:
    return 20.0 * math.log10(max(1e-9, float(rms)))


def _fmt_clock(ts_ms: int) -> str:
    return datetime.fromtimestamp(ts_ms / 1000.0).strftime("%H:%M:%S")


def _default_target_date(now: datetime | None = None, *, propose_only: bool = False) -> str:
    dt = now or datetime.now()
    cutoff_hour = 12 if propose_only else 6
    if dt.hour < cutoff_hour:
        dt = dt - timedelta(days=1)
    return dt.strftime("%Y-%m-%d")


def _resolve_target_date_arg(raw_date: str, *, propose_only: bool = False, now: datetime | None = None) -> str:
    clean = str(raw_date or "").strip()
    if clean.lower() == "yesterday":
        dt = (now or datetime.now()) - timedelta(days=1)
        return dt.strftime("%Y-%m-%d")
    return clean or _default_target_date(now=now, propose_only=propose_only)


def _day_bounds_ms(date_str: str) -> tuple[int, int]:
    d0 = datetime.strptime(date_str, "%Y-%m-%d")
    d1 = d0 + timedelta(days=1)
    return int(d0.timestamp() * 1000), int(d1.timestamp() * 1000)


@dataclass
class WorkoutWindow:
    start_ms: int
    end_ms: int
    sources: list[str] = field(default_factory=list)
    label: str = ""

    @property
    def duration_sec(self) -> float:
        return max(0.0, (self.end_ms - self.start_ms) / 1000.0)


@dataclass
class SpokenCommand:
    offset_sec: float
    ts_ms: int
    clock: str
    transcript: str
    command_tail: str
    mic_db: float
    bg_db: float
    ref_db: float
    snr_db: float
    has_ref: bool
    status: str = "MISSED"          # TIER-1 DUCKED | TIER-2 RESCUED | MISSED
    matched_tier: str = ""
    matched_transcript: str = ""
    matched_delay_ms: int | None = None
    oww_peak: float = 0.0


@dataclass
class CandidateResult:
    label: str
    wake_word: str
    wake_model: str
    wake_threshold: float
    rescue_threshold: float
    aec_res_over_sub: float
    aec_res_g_min: float
    aec_vad_threshold: float
    total_commands: int
    landed: int
    tier1_hits: int
    tier2_hits: int
    missed: int
    false_ducks: int
    false_emits: int
    score: float
    is_baseline: bool = False
    auto_apply_eligible: bool = True

    @property
    def hit_rate(self) -> float:
        return (self.landed / self.total_commands) if self.total_commands > 0 else 1.0

    @property
    def tier1_rate(self) -> float:
        return (self.tier1_hits / self.total_commands) if self.total_commands > 0 else 1.0

    def config_delta(self, base: dict[str, Any]) -> dict[str, Any]:
        """Return bounded numeric config changes vs `base`."""
        cand_map = {
            "wakeThreshold": round(float(self.wake_threshold), 2),
            "rescueThreshold": round(float(self.rescue_threshold), 2),
            "aecResOverSub": round(float(self.aec_res_over_sub), 2),
            "aecResGMin": round(float(self.aec_res_g_min), 2),
            "aecVadThreshold": round(float(self.aec_vad_threshold), 2),
        }
        delta: dict[str, Any] = {}
        for k, v in cand_map.items():
            lo, hi = SAFE_PARAM_BOUNDS[k]
            v_clamped = round(max(lo, min(hi, float(v))), 2)
            cur = base.get(k)
            try:
                cur_f = round(float(cur), 2) if cur is not None else None
            except (TypeError, ValueError):
                cur_f = None
            if cur_f is None or abs(v_clamped - cur_f) >= 0.005:
                delta[k] = v_clamped
        return delta


def compute_composite_score(
    *,
    total_commands: int,
    landed: int,
    tier1_hits: int,
    false_ducks: int,
    false_emits: int,
) -> float:
    """Weighted voice quality score prioritizing 100% catch rate and zero false triggers."""
    hit_rate = (landed / total_commands) if total_commands > 0 else 1.0
    tier1_rate = (tier1_hits / total_commands) if total_commands > 0 else 1.0
    return round(
        100.0 * hit_rate
        + 30.0 * tier1_rate
        - 50.0 * float(false_ducks)
        - 100.0 * float(false_emits),
        2,
    )


# ---------------------------------------------------------------------------
# 1. Workout window detection & voice_events loading
# ---------------------------------------------------------------------------

def load_voice_events(root_dir: Path, start_ms: int, end_ms: int) -> list[dict[str, Any]]:
    """Read structured voice telemetry rows within `[start_ms, end_ms]`."""
    rows: list[dict[str, Any]] = []
    logs_dir = Path(root_dir) / "logs"
    for name in ("voice_events.jsonl.1", "voice_events.jsonl"):
        p = logs_dir / name
        if not p.is_file():
            continue
        try:
            for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                ts = int(obj.get("tsMs") or 0)
                if start_ms <= ts <= end_ms:
                    rows.append(obj)
        except OSError:
            continue
    rows.sort(key=lambda r: int(r.get("tsMs") or 0))
    return rows


def _extract_session_set_timestamps(sess: dict[str, Any], day_start_ms: int, day_end_ms: int) -> list[int]:
    stamps: list[int] = []
    for ex in sess.get("exs") or []:
        if not isinstance(ex, dict):
            continue
        for st in ex.get("sets") or []:
            if not isinstance(st, dict):
                continue
            for key in ("doneAt", "completedAt", "tsMs", "ts", "loggedAt"):
                val = st.get(key)
                if isinstance(val, (int, float)) and day_start_ms <= int(val) <= day_end_ms:
                    stamps.append(int(val))
    return stamps


def detect_workout_windows(
    target_date: str,
    root_dir: Path = DEFAULT_ROOT,
    backup_path: Path | None = DEFAULT_BACKUP,
    *,
    merge_gap_ms: int = 10 * 60_000,
) -> list[WorkoutWindow]:
    """Identify strength-workout time windows for `target_date` from logs, backup, and clips.

    Returns an empty list on rest days so the nightly auditor cleanly exits with zero work.
    """
    day_start_ms, day_end_ms = _day_bounds_ms(target_date)
    raw_spans: list[tuple[int, int, str, str]] = []  # (start_ms, end_ms, source, label)

    # Source 2: Armory Fit backup strength sessions (primary truth)
    strength_spans: list[tuple[int, int, str, str]] = []
    _NON_STRENGTH_EQ = {"airbike", "spin", "treadmill", "ruck", "cardio", "run", "ride", "walk"}
    if backup_path is not None and Path(backup_path).is_file():
        try:
            bak = json.loads(Path(backup_path).read_text(encoding="utf-8"))
            for sess in bak.get("sessions") or []:
                if not isinstance(sess, dict):
                    continue
                eq = str(sess.get("equipment") or "").strip().lower()
                prog = str(sess.get("programId") or "").strip().lower()
                if eq in _NON_STRENGTH_EQ or prog == "ruck":
                    continue
                s_ms = int(sess.get("startMs") or 0)
                if not (day_start_ms <= s_ms <= day_end_ms):
                    continue
                e_ms = int(sess.get("endMs") or 0)
                status = str(sess.get("status") or "").lower()
                name = str(sess.get("name") or "Strength").strip() or "Strength"
                set_stamps = _extract_session_set_timestamps(sess, day_start_ms, day_end_ms)

                if e_ms > s_ms and (e_ms - s_ms) <= 4 * 3600_000:
                    strength_spans.append((s_ms - 120_000, e_ms + 120_000, "armory_backup", name))
                elif set_stamps:
                    w_s = min(s_ms, min(set_stamps)) - 120_000
                    w_e = max(s_ms + 300_000, max(set_stamps) + 180_000)
                    strength_spans.append((w_s, w_e, "armory_backup", name))
                elif status == "done":
                    # Completed session with missing/huge endMs -> cap cleanly at 90 min
                    strength_spans.append((s_ms - 120_000, s_ms + 90 * 60_000, "armory_backup", name))
        except Exception as exc:
            logging.getLogger("armory-voice-audit").warning("Could not parse backup %s: %s", backup_path, exc)

    # Source 3: Saved lift clips on target_date (primary strength truth)
    clips_idx = Path(root_dir) / "clips" / "index.jsonl"
    if clips_idx.is_file():
        try:
            for line in clips_idx.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    c = json.loads(line)
                except json.JSONDecodeError:
                    continue
                cs = int(c.get("startMs") or 0)
                ce = int(c.get("endMs") or 0)
                if cs and day_start_ms <= cs <= day_end_ms:
                    ce_eff = ce if ce > cs else (cs + 60_000)
                    ex_name = str(c.get("exName") or "Lift Clip")
                    strength_spans.append((cs - 180_000, ce_eff + 180_000, "clips", ex_name))
        except OSError:
            pass

    if strength_spans:
        raw_spans.extend(strength_spans)
    else:
        # Source 1 fallback (only when backup + clips have no strength records yet):
        # Strictly wallboard-active strength voice_context spans; never let standalone
        # daytime/evening room voice_events fabricate workout windows on rest/cardio days.
        events = load_voice_events(root_dir, day_start_ms, day_end_ms)
        activity_ts = [
            int(ev.get("tsMs") or 0)
            for ev in events
            if str(ev.get("kind") or "") in ("wake_tier1", "manual_wake", "remote_mic_wake", "ack")
            or (str(ev.get("kind") or "") == "utterance" and ev.get("emitted"))
        ]
        ctx_start: int | None = None
        ctx_has_wallboard: bool = False
        ctx_is_non_strength: bool = False
        for ev in events:
            kind = str(ev.get("kind") or "")
            ts = int(ev.get("tsMs") or 0)
            if kind == "context":
                ev_eq = str(ev.get("equipment") or "").strip().lower()
                ev_mode = str(ev.get("mode") or "").strip().lower()
                non_str = (ev_eq in _NON_STRENGTH_EQ) or (ev_mode in _NON_STRENGTH_EQ)
                if ev.get("active"):
                    if ctx_start is None:
                        ctx_start = ts
                        ctx_has_wallboard = bool(ev.get("wallboardActive"))
                        ctx_is_non_strength = non_str
                    else:
                        if ev.get("wallboardActive"):
                            ctx_has_wallboard = True
                        if non_str:
                            ctx_is_non_strength = True
                elif not ev.get("active") and ctx_start is not None:
                    if ts > ctx_start and ctx_has_wallboard and not ctx_is_non_strength:
                        has_activity = any(
                            (ctx_start - 60_000) <= ats <= (ts + 60_000) for ats in activity_ts
                        )
                        if has_activity:
                            end_ms = min(ts, ctx_start + 3 * 3600_000)
                            raw_spans.append((ctx_start - 60_000, end_ms + 60_000, "voice_context", "Voice Active"))
                    ctx_start = None
                    ctx_has_wallboard = False
                    ctx_is_non_strength = False
        if ctx_start is not None and ctx_has_wallboard and not ctx_is_non_strength:
            unclosed_end = min(day_end_ms, ctx_start + 90 * 60_000)
            has_activity = any(
                (ctx_start - 60_000) <= ats <= (unclosed_end + 60_000) for ats in activity_ts
            )
            if has_activity:
                raw_spans.append((ctx_start - 60_000, unclosed_end, "voice_context", "Voice Active"))

    if not raw_spans:
        return []

    # Clamp to day bounds and merge adjacent/overlapping spans
    clamped: list[tuple[int, int, str, str]] = []
    for s_ms, e_ms, src, lbl in raw_spans:
        cs = max(day_start_ms, int(s_ms))
        ce = min(day_end_ms, int(e_ms))
        if ce > cs:
            clamped.append((cs, ce, src, lbl))
    clamped.sort(key=lambda x: x[0])

    merged: list[WorkoutWindow] = []
    for s_ms, e_ms, src, lbl in clamped:
        if merged and s_ms <= merged[-1].end_ms + merge_gap_ms:
            win = merged[-1]
            win.end_ms = max(win.end_ms, e_ms)
            if src not in win.sources:
                win.sources.append(src)
            if lbl and lbl not in win.label:
                win.label = f"{win.label} / {lbl}" if win.label else lbl
        else:
            merged.append(WorkoutWindow(start_ms=s_ms, end_ms=e_ms, sources=[src], label=lbl))
    return merged


# ---------------------------------------------------------------------------
# 2. Fast Audio Timeline Loading (PyAV + WAV pair mode)
# ---------------------------------------------------------------------------

def _decode_m4a_to_16k(path: Path) -> np.ndarray:
    """Decode an `.m4a` tape segment cleanly to 16 kHz mono float32 via PyAV."""
    import av

    resampler = av.AudioResampler(format="flt", layout="mono", rate=SAMPLE_RATE_16K)
    parts: list[np.ndarray] = []
    with av.open(str(path)) as container:
        if not container.streams.audio:
            return np.zeros(0, dtype=np.float32)
        for frame in container.decode(audio=0):
            for rf in resampler.resample(frame):
                parts.append(rf.to_ndarray().reshape(-1))
        for rf in resampler.resample(None):
            parts.append(rf.to_ndarray().reshape(-1))
    if not parts:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(parts).astype(np.float32, copy=False)


def _read_wav_to_16k(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as wf:
        sr = int(wf.getframerate())
        ch = max(1, int(wf.getnchannels()))
        sw = int(wf.getsampwidth())
        raw = wf.readframes(wf.getnframes())
    if sw == 2:
        arr = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    elif sw == 4:
        arr = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0
    else:
        raise ValueError(f"Unsupported WAV sample width {sw} in {path}")
    if ch > 1:
        arr = arr[: (arr.size // ch) * ch].reshape(-1, ch).mean(axis=1)
    return resample_to_mono_16k(arr, sr)


def load_pair_dir_16k(pair_dir: Path) -> tuple[np.ndarray, np.ndarray, int, float, str]:
    """Load paired mic + Line-In WAVs from a calibration/stress-test folder."""
    pdir = Path(pair_dir)
    mic_p = pdir / "s330_48k.wav"
    ref_p = pdir / "linein_48k.wav"
    if not mic_p.is_file():
        cands = [p for p in sorted(pdir.glob("*.wav")) if any(k in p.name.lower() for k in ("s330", "mic", "room"))]
        if not cands:
            raise FileNotFoundError(f"No mic WAV found in {pdir}")
        mic_p = cands[0]
    if not ref_p.is_file():
        cands = [p for p in sorted(pdir.glob("*.wav")) if any(k in p.name.lower() for k in ("linein", "ref", "denon"))]
        ref_p = cands[0] if cands else None

    mic_16k = _read_wav_to_16k(mic_p)
    if ref_p is not None and ref_p.is_file():
        ref_16k = _read_wav_to_16k(ref_p)
        n = min(mic_16k.size, ref_16k.size)
        mic_16k = mic_16k[:n]
        ref_16k = ref_16k[:n]
    else:
        ref_16k = np.zeros_like(mic_16k)

    # Measure active ref coverage (512-sample frames above -72 dBFS)
    n_blk = ref_16k.size // 512
    if n_blk > 0:
        rms_blk = np.sqrt(np.mean(ref_16k[: n_blk * 512].reshape(n_blk, 512) ** 2, axis=1))
        ref_cov = float(np.mean(rms_blk >= 0.00025))
    else:
        ref_cov = 0.0
    start_ms = int(mic_p.stat().st_mtime * 1000) - int(round(mic_16k.size * 1000.0 / SAMPLE_RATE_16K))
    return mic_16k, ref_16k, start_ms, ref_cov, pdir.name


def load_window_audio_16k(
    root_dir: Path,
    start_ms: int,
    end_ms: int,
) -> tuple[np.ndarray, np.ndarray, int, int, float]:
    """Load wall-clock aligned `aud_*.m4a` and paired `ref_*.m4a` for `[start_ms, end_ms]`."""
    tapes_root = Path(root_dir) / "audio_tapes"
    total_samples = max(0, int(round((end_ms - start_ms) * SAMPLE_RATE_16K / 1000.0)))
    if total_samples == 0 or not tapes_root.is_dir():
        z = np.zeros(0, dtype=np.float32)
        return z, z, 0, 0, 0.0

    mic = np.zeros(total_samples, dtype=np.float32)
    ref = np.zeros(total_samples, dtype=np.float32)
    d0 = datetime.fromtimestamp(max(0, start_ms - 60_000) / 1000.0).date()
    d1 = datetime.fromtimestamp(max(0, end_ms + 60_000) / 1000.0).date()

    aud_files: list[tuple[int, int, Path]] = []
    ref_files: list[tuple[int, int, Path]] = []
    cur = d0
    while cur <= d1:
        dd = tapes_root / cur.strftime("%Y-%m-%d")
        if dd.is_dir():
            for p in dd.iterdir():
                m = _SEG_RE.match(p.name)
                if not m:
                    continue
                s_ms = int(m.group(2))
                e_ms = int(m.group(3))
                if e_ms > start_ms and s_ms < end_ms and p.stat().st_size > 128:
                    if m.group(1) == "aud":
                        aud_files.append((s_ms, e_ms, p))
                    else:
                        ref_files.append((s_ms, e_ms, p))
        cur += timedelta(days=1)

    aud_files.sort(key=lambda x: x[0])
    ref_files.sort(key=lambda x: x[0])

    def _place(files: list[tuple[int, int, Path]], target: np.ndarray) -> int:
        count = 0
        for s_ms, _e_ms, path in files:
            try:
                pcm = _decode_m4a_to_16k(path)
            except Exception:
                continue
            if pcm.size == 0:
                continue
            pos = int(round((s_ms - start_ms) * SAMPLE_RATE_16K / 1000.0))
            src_a = max(0, -pos)
            dst_a = max(0, pos)
            n_copy = min(pcm.size - src_a, target.size - dst_a)
            if n_copy > 0:
                target[dst_a : dst_a + n_copy] = pcm[src_a : src_a + n_copy]
                count += 1
        return count

    n_aud = _place(aud_files, mic)
    n_ref = _place(ref_files, ref)

    n_blk = ref.size // 512
    if n_blk > 0 and n_ref > 0:
        rms_blk = np.sqrt(np.mean(ref[: n_blk * 512].reshape(n_blk, 512) ** 2, axis=1))
        ref_cov = float(np.mean(rms_blk >= 0.00025))
    else:
        ref_cov = 0.0
    return mic, ref, n_aud, n_ref, ref_cov


# ---------------------------------------------------------------------------
# 3. Streaming AEC helper & Offline Heavyweight Ground-Truth Dissection
# ---------------------------------------------------------------------------

def run_aec_offline(
    mic_16k: np.ndarray,
    ref_16k: np.ndarray,
    *,
    res_over_sub: float = 1.00,
    res_g_min: float = 0.20,
    frame_samples: int = 512,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Stream `mic_16k` + `ref_16k` through `LineInAecProcessor` frame-by-frame.

    Returns `(lin_16k, clean_16k, aec_active_mask)` matching the exact live pipeline.
    """
    n = int(min(mic_16k.size, ref_16k.size))
    if n == 0:
        z = np.zeros(0, dtype=np.float32)
        return z, z, np.zeros(0, dtype=bool)
    aec = LineInAecProcessor(enabled=True, res_over_sub=res_over_sub, res_g_min=res_g_min)
    lin_out = np.empty(n, dtype=np.float32)
    cln_out = np.empty(n, dtype=np.float32)
    n_frames = (n + frame_samples - 1) // frame_samples
    active_mask = np.zeros(n_frames, dtype=bool)

    for fi, pos in enumerate(range(0, n, frame_samples)):
        end = min(n, pos + frame_samples)
        r_blk = ref_16k[pos:end]
        m_blk = mic_16k[pos:end]
        aec.push_ref_samples(r_blk)
        lin_blk, cln_blk, is_act = aec.process_mic_frame(m_blk)
        k = min(end - pos, lin_blk.size)
        if k > 0:
            lin_out[pos : pos + k] = lin_blk[:k]
            cln_out[pos : pos + k] = cln_blk[:k]
        if k < (end - pos):
            lin_out[pos + k : end] = m_blk[k:]
            cln_out[pos + k : end] = m_blk[k:]
        active_mask[fi] = bool(is_act)
    return lin_out, cln_out, active_mask


def run_aec_offline_multi(
    mic_16k: np.ndarray,
    ref_16k: np.ndarray,
    res_pairs: Sequence[tuple[float, float]],
    *,
    frame_samples: int = 512,
) -> tuple[np.ndarray, dict[tuple[float, float], np.ndarray], np.ndarray]:
    """Run Stage-1 PBFDAF + RES spectra ONCE and produce Stage-2 clean outputs for all `res_pairs`."""
    pairs = [(round(float(ov), 4), round(float(gm), 4)) for ov, gm in res_pairs]
    n = int(min(mic_16k.size, ref_16k.size))
    if n == 0 or not pairs:
        z = np.zeros(0, dtype=np.float32)
        return z, {p: z for p in pairs}, np.zeros(0, dtype=bool)
    p0 = pairs[0]
    extras = pairs[1:]
    aec = LineInAecProcessor(
        enabled=True,
        res_over_sub=p0[0],
        res_g_min=p0[1],
        extra_res_pairs=extras,
    )
    lin_out = np.empty(n, dtype=np.float32)
    cln_by_pair: dict[tuple[float, float], np.ndarray] = {
        p: np.empty(n, dtype=np.float32) for p in pairs
    }
    n_frames = (n + frame_samples - 1) // frame_samples
    active_mask = np.zeros(n_frames, dtype=bool)

    for fi, pos in enumerate(range(0, n, frame_samples)):
        end = min(n, pos + frame_samples)
        r_blk = ref_16k[pos:end]
        m_blk = mic_16k[pos:end]
        aec.push_ref_samples(r_blk)
        lin_blk, cln_blk, is_act = aec.process_mic_frame(m_blk)
        extra_blks = aec.last_extra_clean_16k()
        k = min(end - pos, lin_blk.size)
        if k > 0:
            lin_out[pos : pos + k] = lin_blk[:k]
            cln_by_pair[p0][pos : pos + k] = cln_blk[:k]
            for ej, ep in enumerate(extras):
                eb = extra_blks[ej] if ej < len(extra_blks) else cln_blk
                ek = min(end - pos, eb.size)
                if ek > 0:
                    cln_by_pair[ep][pos : pos + ek] = eb[:ek]
                if ek < (end - pos):
                    cln_by_pair[ep][pos + ek : end] = m_blk[ek:]
        if k < (end - pos):
            lin_out[pos + k : end] = m_blk[k:]
            cln_by_pair[p0][pos + k : end] = m_blk[k:]
            if k == 0:
                for ep in extras:
                    cln_by_pair[ep][pos:end] = m_blk
        active_mask[fi] = bool(is_act)
    return lin_out, cln_by_pair, active_mask


def extract_wake_phrase_hits(
    text: str,
    wake_words: Sequence[str] | None = None,
) -> tuple[bool, str]:
    """Return `(is_command, command_tail)` when text contains an active wake command."""
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    if not clean or is_hallucination(clean):
        return False, ""

    active_wakes = normalize_audit_wake_words(wake_words, fallback="hey armory")

    for w in active_wakes:
        base = re.sub(r"^(?:hey|ok|okay)\s+", "", w).strip() or w
        has_hey_prefix = bool(re.search(rf"\b(?:hey|ok|okay)[\s,;:.\-]+{re.escape(base)}\b", clean, re.IGNORECASE))
        # Exact wake match via production helper (requires gym command hint when "hey/ok" is absent)
        if matches_wake_word(clean, w) or (base != w and matches_wake_word(clean, base)):
            tail = strip_wake_word(clean, w).strip(" ,.-!?")
            if not tail and base != w:
                tail = strip_wake_word(clean, base).strip(" ,.-!?")
            if has_hey_prefix or base == w:
                if tail and not is_hallucination(tail):
                    if len(tail.split()) <= 12 or _GYM_CMD_HINT_RE.search(tail):
                        return True, tail
                elif has_hey_prefix:
                    return True, ""
            else:
                if tail and not is_hallucination(tail) and _GYM_CMD_HINT_RE.search(tail) and len(tail.split()) <= 10:
                    return True, tail

        # Family-specific fuzzy + soft phonetic match
        if "armory" in w or "armoury" in w:
            fuzzy_re, soft_re = _WAKE_FUZZY_RE, _WAKE_SOFT_HEY_RE
        elif "jarvis" in w:
            fuzzy_re, soft_re = _JARVIS_FUZZY_RE, _JARVIS_SOFT_HEY_RE
        elif "atlas" in w:
            fuzzy_re, soft_re = _ATLAS_FUZZY_RE, _ATLAS_SOFT_HEY_RE
        else:
            fuzzy_re, soft_re = None, None

        if fuzzy_re is not None:
            m = fuzzy_re.search(clean)
            if m:
                tail = clean[m.end() :].strip(" ,.-!?")
                if tail and _GYM_CMD_HINT_RE.search(tail) and not is_hallucination(tail):
                    return True, tail

        if soft_re is not None:
            m2 = soft_re.search(clean)
            if m2:
                tail = clean[m2.end() :].strip(" ,.-!?")
                if tail and _GYM_CMD_HINT_RE.search(tail) and len(tail.split()) <= 10:
                    return True, tail

    return False, ""


def _split_segment_wake_clauses(
    seg: Any,
    wake_words: Sequence[str] | None = None,
) -> list[tuple[float, str]]:
    """Split a Whisper segment containing 1+ wake words into `(rel_start_sec, clause_text)` pairs."""
    seg_txt = re.sub(r"\s+", " ", str(getattr(seg, "text", "") or "")).strip()
    if not seg_txt:
        return []
    words = list(getattr(seg, "words", None) or [])
    seg_start = float(getattr(seg, "start", 0.0) or 0.0)
    if not words:
        return [(seg_start, seg_txt)]

    active_wakes = normalize_audit_wake_words(wake_words, fallback="hey armory")
    hey_next_tokens: set[str] = set()
    solo_tokens: set[str] = set()
    for w in active_wakes:
        base = re.sub(r"^(?:hey|ok|okay)\s+", "", w).strip() or w
        base_alpha = re.sub(r"[^a-z]", "", base.lower())
        if base_alpha:
            hey_next_tokens.add(base_alpha)
            solo_tokens.add(base_alpha)
        if "armory" in w or "armoury" in w:
            hey_next_tokens.update({"armory", "armery", "armori", "armoury", "armoree", "harmony", "emery", "amory", "henry", "armour"})
            solo_tokens.update({"armory", "armery", "armori", "armoury", "armoree"})
        if "jarvis" in w:
            hey_next_tokens.update({"jarvis", "jarvas", "jarvus", "jarves", "jarvish", "jarvies", "gervis", "travis", "service", "davis", "marvis", "javis", "garvis"})
            solo_tokens.update({"jarvis", "jarvas", "jarvus", "jarves", "jarvish", "jarvies", "gervis"})
        if "atlas" in w:
            hey_next_tokens.update({"atlas", "atlass", "atlus", "atlis", "alice", "alex"})
            solo_tokens.update({"atlas", "atlass", "atlus", "atlis"})

    wake_starts: list[int] = []
    n_w = len(words)
    i = 0
    while i < n_w:
        w = re.sub(r"[^a-z]", "", str(getattr(words[i], "word", "") or "").lower())
        nxt = re.sub(r"[^a-z]", "", str(getattr(words[i + 1], "word", "") or "").lower()) if i + 1 < n_w else ""
        if w == "hey" and nxt in hey_next_tokens:
            wake_starts.append(i)
            i += 2
            continue
        if w in solo_tokens:
            wake_starts.append(i)
            i += 1
            continue
        i += 1

    if len(wake_starts) <= 1:
        rel_s = float(getattr(words[wake_starts[0]], "start", seg_start) or seg_start) if wake_starts else seg_start
        txt = "".join(str(getattr(wobj, "word", "") or "") for wobj in words[wake_starts[0]:]).strip() if wake_starts else seg_txt
        return [(rel_s, re.sub(r"\s+", " ", txt).strip() or seg_txt)]

    clauses: list[tuple[float, str]] = []
    for k, wi in enumerate(wake_starts):
        w_end = wake_starts[k + 1] if k + 1 < len(wake_starts) else n_w
        rel_s = float(getattr(words[wi], "start", seg_start) or seg_start)
        clause_txt = re.sub(r"\s+", " ", "".join(str(getattr(wobj, "word", "") or "") for wobj in words[wi:w_end])).strip()
        if clause_txt:
            clauses.append((rel_s, clause_txt))
    return clauses


def _confirm_unbiased_wake_hit(
    whisper_model: Any,
    audio_slice: np.ndarray,
    wake_words: Sequence[str],
    *,
    beam_size: int = 3,
) -> tuple[bool, str]:
    """Re-transcribe a candidate command slice with `initial_prompt=None` to reject prompt priming hallucinations."""
    if whisper_model is None or audio_slice.size < SAMPLE_RATE_16K // 2:
        return True, ""
    prep = prepare_asr_audio(audio_slice)
    segs, _info = whisper_model.transcribe(
        prep,
        language="en",
        beam_size=max(1, min(3, int(beam_size))),
        best_of=max(1, min(3, int(beam_size))),
        temperature=0.0,
        condition_on_previous_text=False,
        no_speech_threshold=0.75,
        log_prob_threshold=-1.2,
        vad_filter=False,
        word_timestamps=False,
        initial_prompt=None,
    )
    txt = re.sub(r"\s+", " ", " ".join(str(getattr(s, "text", "") or "") for s in segs)).strip()
    if not txt or is_hallucination(txt):
        return False, txt
    if extract_wake_phrase_hits(txt, wake_words=wake_words)[0]:
        return True, txt
    for w in normalize_audit_wake_words(wake_words, fallback="hey armory"):
        base = re.sub(r"^(?:hey|ok|okay)\s+", "", w).strip() or w
        if re.search(rf"\b(?:hey|ok|okay)[\s,;:.\-]+{re.escape(base)}\b", txt, re.IGNORECASE):
            return True, txt
        if "armory" in w or "armoury" in w:
            fuzzy_re, soft_re = _WAKE_FUZZY_RE, _WAKE_SOFT_HEY_RE
        elif "jarvis" in w:
            fuzzy_re, soft_re = _JARVIS_FUZZY_RE, _JARVIS_SOFT_HEY_RE
        elif "atlas" in w:
            fuzzy_re, soft_re = _ATLAS_FUZZY_RE, _ATLAS_SOFT_HEY_RE
        else:
            fuzzy_re, soft_re = None, None
        if ((fuzzy_re and fuzzy_re.search(txt)) or (soft_re and soft_re.search(txt))) and _GYM_CMD_HINT_RE.search(txt):
            return True, txt
    return False, txt


def dissect_ground_truth_commands(
    mic_16k: np.ndarray,
    ref_16k: np.ndarray,
    start_ms: int,
    *,
    whisper_model: Any,
    wake_words: Sequence[str] | None = None,
    lin_16k: np.ndarray | None = None,
    clean_16k: np.ndarray | None = None,
    active_mask: np.ndarray | None = None,
    window_sec: float = 18.0,
    overlap_sec: float = 3.0,
    beam_size: int = 5,
    verify_unbiased: bool = True,
) -> list[SpokenCommand]:
    """Find every spoken wake command using dual-pass offline GPU Whisper (never drops speech to music VAD).

    Pass 1: 12-second overlapping windows with `vad_filter=False` over `lin_16k` (pristine
            Stage-1 linear PBFDAF when Line-In ref exists, else raw mic).
    Pass 2: Targeted Stage-2 RES Silero-VAD bursts (when `clean_16k` exists) transcribed
            directly on the matching `lin_16k` slice so isolated speech over Vol 69 rock
            lyrics is captured cleanly even inside dense choruses.
    """
    src_audio = lin_16k if (lin_16k is not None and lin_16k.size == mic_16k.size) else mic_16k
    n = int(src_audio.size)
    if n < SAMPLE_RATE_16K:
        return []

    active_wakes = normalize_audit_wake_words(wake_words, fallback="hey armory")
    initial_prompt = build_audit_initial_prompt(active_wakes)
    candidates: list[tuple[float, SpokenCommand]] = []  # (edge_dist_sec, cmd)

    def _scan_slice(slice_start_samp: int, slice_end_samp: int, edge_bonus: float = 0.0) -> None:
        chunk = src_audio[slice_start_samp:slice_end_samp]
        if chunk.size < SAMPLE_RATE_16K // 2:
            return
        rms = float(np.sqrt(np.mean(chunk * chunk)))
        if rms < 0.0008:
            return
        win_start_sec = slice_start_samp / float(SAMPLE_RATE_16K)
        win_dur_sec = chunk.size / float(SAMPLE_RATE_16K)
        prep = prepare_asr_audio(chunk)
        segs, _info = whisper_model.transcribe(
            prep,
            language="en",
            beam_size=beam_size,
            best_of=max(1, min(5, beam_size)),
            temperature=0.0,
            condition_on_previous_text=False,
            no_speech_threshold=0.75,
            log_prob_threshold=-1.2,
            vad_filter=False,
            word_timestamps=True,
            initial_prompt=initial_prompt,
        )
        for seg in segs:
            if float(getattr(seg, "no_speech_prob", 0.0) or 0.0) > 0.62:
                continue
            if float(getattr(seg, "compression_ratio", 0.0) or 0.0) > 2.4:
                continue
            for seg_rel_start, clause_txt in _split_segment_wake_clauses(seg, wake_words=active_wakes):
                is_cmd, tail = extract_wake_phrase_hits(clause_txt, wake_words=active_wakes)
                if not is_cmd:
                    continue

                abs_sec = win_start_sec + seg_rel_start
                edge_dist = min(seg_rel_start, max(0.0, win_dur_sec - seg_rel_start)) + edge_bonus

                # Measure local mic, background, and Line-In reference dBFS around the spoken command
                c_i0 = max(0, int(round(abs_sec * SAMPLE_RATE_16K)))
                c_i1 = min(n, c_i0 + int(2.2 * SAMPLE_RATE_16K))
                b_i0 = max(0, c_i0 - int(1.5 * SAMPLE_RATE_16K))
                b_i1 = max(b_i0 + 1, c_i0)
                mic_slice = mic_16k[c_i0:c_i1]
                bg_slice = mic_16k[b_i0:b_i1]
                ref_slice = ref_16k[c_i0:c_i1] if ref_16k.size >= c_i1 else np.zeros(1, dtype=np.float32)

                mic_rms = float(np.sqrt(np.mean(mic_slice * mic_slice))) if mic_slice.size else 1e-9
                bg_rms = float(np.sqrt(np.mean(bg_slice * bg_slice))) if bg_slice.size else 1e-9
                ref_rms = float(np.sqrt(np.mean(ref_slice * ref_slice))) if ref_slice.size else 1e-9
                mic_db = round(_dbfs(mic_rms), 1)
                bg_db = round(_dbfs(bg_rms), 1)
                ref_db = round(_dbfs(ref_rms), 1) if ref_rms > 1e-7 else -99.0
                snr_db = round(mic_db - bg_db, 1)

                cmd_ts_ms = start_ms + int(round(abs_sec * 1000.0))
                cmd = SpokenCommand(
                    offset_sec=round(abs_sec, 2),
                    ts_ms=cmd_ts_ms,
                    clock=_fmt_clock(cmd_ts_ms),
                    transcript=clause_txt,
                    command_tail=tail,
                    mic_db=mic_db,
                    bg_db=bg_db,
                    ref_db=ref_db,
                    snr_db=snr_db,
                    has_ref=bool(ref_rms >= 0.00025),
                )
                candidates.append((edge_dist, cmd))

    # Precompute Silero VAD on RES-cleaned audio once (reused for Pass-1 pure-music gating AND Pass 2)
    pre_vad_probs: np.ndarray | None = None
    has_clean_vad = (
        clean_16k is not None
        and active_mask is not None
        and clean_16k.size == mic_16k.size
        and bool(np.any(active_mask))
    )
    if has_clean_vad:
        pre_vad_probs = _score_silero_vad_curve(clean_16k, active_mask)  # type: ignore[arg-type]

    # Pass 1: Continuous overlapping 18s windows with vad_filter=False
    # Skip pure music-only AEC windows where RES Silero VAD never exceeds 0.08 across the entire 18s window.
    win_n = int(round(window_sec * SAMPLE_RATE_16K))
    hop_n = max(SAMPLE_RATE_16K, int(round((window_sec - overlap_sec) * SAMPLE_RATE_16K)))
    total_wins = max(1, (max(0, n - 1) // hop_n) + 1)
    log_d = logging.getLogger("armory-voice-audit")
    t_p1 = time.monotonic()
    pos = 0
    win_i = 0
    skipped_music_wins = 0
    while pos < n:
        end = min(n, pos + win_n)
        skip_win = False
        if pre_vad_probs is not None and active_mask is not None:
            f0 = pos // VAD_FRAME_SAMPLES
            f1 = min(int(pre_vad_probs.size), (end + VAD_FRAME_SAMPLES - 1) // VAD_FRAME_SAMPLES)
            if f1 > f0 and bool(np.all(active_mask[f0:f1])) and float(np.max(pre_vad_probs[f0:f1])) < 0.08:
                skip_win = True
                skipped_music_wins += 1
        if not skip_win:
            _scan_slice(pos, end, edge_bonus=0.0)
        win_i += 1
        if total_wins >= 30 and (win_i % 25 == 0 or end >= n):
            log_d.info(
                "Dissecting audio: %d/%d windows (%.0f%%, skipped %d music-only) — %d candidate hit(s)",
                win_i,
                total_wins,
                (win_i * 100.0) / total_wins,
                skipped_music_wins,
                len(candidates),
            )
        if end >= n:
            break
        pos += hop_n
    if total_wins >= 10:
        log_d.info(
            "Pass 1 complete in %.1fs (%d/%d windows scanned, %d pure-music skipped)",
            time.monotonic() - t_p1,
            win_i - skipped_music_wins,
            win_i,
            skipped_music_wins,
        )

    # Pass 2: Targeted RES-VAD isolated speech bursts (when paired Line-In AEC is active)
    if has_clean_vad and pre_vad_probs is not None and clean_16k is not None and active_mask is not None:
        t_p2 = time.monotonic()
        bursts = _simulate_tier2_vad_utterances(
            src_audio, clean_16k, active_mask, vad_probs=pre_vad_probs, vad_threshold=0.35
        )
        for t0, t1, _clip in bursts:
            s_i0 = max(0, int(round((t0 - 0.35) * SAMPLE_RATE_16K)))
            s_i1 = min(n, int(round((t1 + 0.35) * SAMPLE_RATE_16K)))
            _scan_slice(s_i0, s_i1, edge_bonus=2.0)
        if bursts:
            log_d.info("Pass 2 RES-VAD bursts complete in %.1fs (%d burst(s))", time.monotonic() - t_p2, len(bursts))

    # Deduplicate overlapping detections within +/- 1.7s, preferring centered + fuller transcripts
    candidates.sort(key=lambda item: item[1].offset_sec)
    deduped: list[tuple[float, SpokenCommand]] = []
    for edge_d, cmd in candidates:
        if deduped and abs(cmd.offset_sec - deduped[-1][1].offset_sec) <= 1.7:
            prev_edge, prev_cmd = deduped[-1]
            # Prefer detection with a non-empty tail and better interior margin
            cur_rank = (1 if cmd.command_tail else 0, len(cmd.command_tail), edge_d)
            prev_rank = (1 if prev_cmd.command_tail else 0, len(prev_cmd.command_tail), prev_edge)
            if cur_rank > prev_rank:
                deduped[-1] = (edge_d, cmd)
        else:
            deduped.append((edge_d, cmd))

    if not verify_unbiased:
        return [cmd for _ed, cmd in deduped]

    verified: list[SpokenCommand] = []
    for _ed, cmd in deduped:
        c_i0 = max(0, int(round((cmd.offset_sec - 0.8) * SAMPLE_RATE_16K)))
        c_i1 = min(n, int(round((cmd.offset_sec + 2.5) * SAMPLE_RATE_16K)))
        ok_unbiased, unbiased_txt = _confirm_unbiased_wake_hit(
            whisper_model,
            src_audio[c_i0:c_i1],
            active_wakes,
            beam_size=beam_size,
        )
        if ok_unbiased:
            verified.append(cmd)
        else:
            log_d.info(
                "Dropped prompt-primed candidate at %s (%r -> unbiased=%r)",
                cmd.clock,
                cmd.transcript,
                unbiased_txt,
            )
    return verified


# ---------------------------------------------------------------------------
# 4. Matching against Live voice_events.jsonl & Real-World Parameter Sweep
# ---------------------------------------------------------------------------

def _emit_ts_ms(ev: dict[str, Any]) -> int:
    """Return the speech-time timestamp of an utterance log row (preferring `utteranceTsMs`)."""
    return int(ev.get("utteranceTsMs") or ev.get("tsMs") or 0)


def _is_synthetic_button_emit(ev: dict[str, Any]) -> bool:
    """True when an emitted utterance came from clicker button or manual UI inject (not live mic)."""
    src = str(ev.get("source") or "").strip().lower()
    if src in ("armoryclicker", "clicker", "bt_button", "inject", "manual_button"):
        return True
    # Backward compatibility for pre-source logs: bt_button explicitly logged latencyMs == 0
    lat = ev.get("latencyMs")
    return (not src) and (lat is not None) and int(lat) == 0


def _is_near_manual_wake(
    ev: dict[str, Any],
    ev_ts: int,
    manual_wakes: Sequence[dict[str, Any]],
) -> bool:
    """True when an utterance was triggered via hardware manual_wake or ArmoryClicker push-to-talk."""
    src = str(ev.get("source") or "").strip().lower()
    if src in ("manual_wake", "armoryclicker_mic", "armoryclicker_hot"):
        return True
    extra_pad = 20_000 if ev.get("localHandled") else 5_000
    for mw in manual_wakes:
        mw_ts = int(mw.get("tsMs") or 0)
        arm_win = int(mw.get("armWindowMs") or 7_500)
        dt = ev_ts - mw_ts
        if -500 <= dt <= (arm_win + extra_pad):
            return True
    return False


def _is_in_retry_window(
    ev_ts: int,
    retry_acks: Sequence[dict[str, Any]],
    window_ms: int = 15_000,
) -> bool:
    """True when an unmatched emit occurred inside an active keptDuckForRetry follow-up window."""
    for ack in retry_acks:
        ack_ts = int(ack.get("tsMs") or 0)
        dt = ev_ts - ack_ts
        if 0 <= dt <= window_ms:
            return True
    return False


def _is_vetoed_wake_event(ev: dict[str, Any]) -> bool:
    return bool(ev.get("vetoed")) or str(ev.get("reason") or "") in (
        "linein_ref_oww_veto",
        "linein_song_bank_veto",
        "preduck_asr_reject",
    )


def match_live_events(
    commands: list[SpokenCommand],
    events: list[dict[str, Any]],
) -> dict[str, Any]:
    """Match ground-truth spoken commands 1-to-1 against `voice_events.jsonl`."""
    ducks = [ev for ev in events if ev.get("kind") == "wake_tier1" and not _is_vetoed_wake_event(ev)]
    all_emits = [ev for ev in events if ev.get("kind") == "utterance" and ev.get("emitted")]
    bt_button_emits = [ev for ev in all_emits if _is_synthetic_button_emit(ev)]
    emits = [ev for ev in all_emits if not _is_synthetic_button_emit(ev)]
    cancel_events = [
        ev
        for ev in events
        if ev.get("kind") == "utterance"
        and ev.get("localHandled")
        and ev.get("cancelled")
        and not ev.get("emitted")
        and not _is_synthetic_button_emit(ev)
    ]
    match_pool = emits + cancel_events
    manual_wakes = [ev for ev in events if ev.get("kind") in ("manual_wake", "remote_mic_wake")]
    retry_acks = [ev for ev in events if ev.get("kind") == "ack" and ev.get("keptDuckForRetry")]

    # Global nearest-timestamp 1-to-1 matching for emits (+ localHandled cancels);
    # prefer causal post-onset matches (dt >= -400 ms) over pre-command negative offsets.
    emit_candidates: list[tuple[int, int, int, int, int]] = []
    for ci, cmd in enumerate(commands):
        for pi, ev in enumerate(match_pool):
            max_dt = 20_000 if ev.get("localHandled") else 7_500
            dt = _emit_ts_ms(ev) - cmd.ts_ms
            if -2_000 <= dt <= max_dt:
                emit_candidates.append((0 if dt >= -400 else 1, abs(dt), ci, pi, dt))
    emit_candidates.sort()

    used_cmd_emit: set[int] = set()
    used_pool: set[int] = set()
    matched_emit_for_cmd: dict[int, tuple[int, int]] = {}
    for _pre, _abs_dt, ci, pi, dt in emit_candidates:
        if ci in used_cmd_emit or pi in used_pool:
            continue
        used_cmd_emit.add(ci)
        used_pool.add(pi)
        matched_emit_for_cmd[ci] = (pi, dt)

    # Global nearest-timestamp 1-to-1 matching for Tier-1 OWW ducks
    duck_candidates: list[tuple[int, int, int]] = []
    for ci, cmd in enumerate(commands):
        for di, ev in enumerate(ducks):
            dt = int(ev.get("tsMs") or 0) - cmd.ts_ms
            if -2_000 <= dt <= 3_500:
                duck_candidates.append((abs(dt), ci, di))
    duck_candidates.sort()

    used_cmd_duck: set[int] = set()
    used_ducks: set[int] = set()
    matched_duck_for_cmd: dict[int, int] = {}
    for _abs_dt, ci, di in duck_candidates:
        if ci in used_cmd_duck or di in used_ducks:
            continue
        used_cmd_duck.add(ci)
        used_ducks.add(di)
        matched_duck_for_cmd[ci] = di

    used_emits = {pi for pi in used_pool if pi < len(emits)}
    tier1_hits = 0
    tier2_hits = 0
    missed = 0

    for ci, cmd in enumerate(commands):
        best_di = matched_duck_for_cmd.get(ci)
        if best_di is not None:
            cmd.oww_peak = round(float(ducks[best_di].get("score") or 0.0), 3)

        emit_match = matched_emit_for_cmd.get(ci)
        if emit_match is not None:
            pi, dt = emit_match
            ev = match_pool[pi]
            tier = str(ev.get("tier") or "")
            cmd.matched_tier = tier
            cmd.matched_transcript = str(ev.get("transcript") or "")
            cmd.matched_delay_ms = dt
            if tier == "tier1_oww" or best_di is not None:
                cmd.status = "TIER-1 DUCKED"
                tier1_hits += 1
            else:
                cmd.status = "TIER-2 RESCUED"
                tier2_hits += 1
        else:
            cmd.status = "MISSED"
            missed += 1

    false_ducks = 0
    for di, ev in enumerate(ducks):
        if di in used_ducks:
            continue
        ts = int(ev.get("tsMs") or 0)
        if not any(abs(ts - c.ts_ms) <= 4_000 for c in commands):
            false_ducks += 1

    false_emits = 0
    manual_wake_emits = 0
    retry_emits = 0
    for ei, ev in enumerate(emits):
        if ei in used_emits:
            continue
        ts = _emit_ts_ms(ev)
        max_dt = 20_000 if ev.get("localHandled") else 7_500
        if any(-3_000 <= (ts - c.ts_ms) <= max_dt for c in commands):
            continue
        if _is_near_manual_wake(ev, ts, manual_wakes):
            manual_wake_emits += 1
            continue
        if _is_in_retry_window(ts, retry_acks):
            retry_emits += 1
            continue
        false_emits += 1

    total = len(commands)
    landed = tier1_hits + tier2_hits
    return {
        "source": "voice_events.jsonl",
        "totalCommands": total,
        "landed": landed,
        "tier1Hits": tier1_hits,
        "tier2Hits": tier2_hits,
        "missed": missed,
        "falseDucks": false_ducks,
        "falseEmits": false_emits,
        "btButtonEmits": len(bt_button_emits),
        "manualWakeEmits": manual_wake_emits,
        "retryEmits": retry_emits,
        "hitRatePct": round((landed / total) * 100.0, 1) if total else 100.0,
        "tier1RatePct": round((tier1_hits / total) * 100.0, 1) if total else 100.0,
        "score": compute_composite_score(
            total_commands=total,
            landed=landed,
            tier1_hits=tier1_hits,
            false_ducks=false_ducks,
            false_emits=false_emits,
        ),
    }


def _scan_oww_score_curve(
    audio_16k: np.ndarray,
    models_dir: Path,
    model_name: str,
) -> tuple[np.ndarray, np.ndarray] | None:
    """Run `OpenWakeWordSpotter` raw inference once per 80 ms frame across `audio_16k`.

    Returns `(frame_times_sec, frame_scores)` so arbitrary thresholds can be swept in <5 ms.
    """
    spotter = OpenWakeWordSpotter(models_dir=models_dir, model_name=model_name, threshold=1.1)
    if not spotter.load():
        return None
    n_frames = int(audio_16k.size) // OWW_FRAME_SAMPLES
    if n_frames <= 0:
        return np.zeros(0, dtype=np.float32), np.zeros(0, dtype=np.float32)
    times = np.empty(n_frames, dtype=np.float32)
    scores = np.empty(n_frames, dtype=np.float32)
    mdl = spotter._model
    key = spotter._model_key
    for i in range(n_frames):
        a = i * OWW_FRAME_SAMPLES
        chunk = audio_16k[a : a + OWW_FRAME_SAMPLES]
        pcm_i16 = np.round(np.clip(chunk, -1.0, 1.0) * 32767.0).astype("<i2")
        try:
            preds = mdl.predict(pcm_i16)
            sc = float(preds.get(key, 0.0)) if isinstance(preds, dict) else 0.0
        except Exception:
            sc = 0.0
        times[i] = (a + OWW_FRAME_SAMPLES) / float(SAMPLE_RATE_16K)
        scores[i] = sc
    return times, scores


def _simulate_oww_triggers(
    times: np.ndarray,
    scores: np.ndarray,
    threshold: float,
    cooldown_sec: float = 1.4,
) -> list[tuple[float, float]]:
    """Simulate exact cooldown-gated openWakeWord triggers on a precomputed score curve."""
    hits: list[tuple[float, float]] = []
    last_t = -999.0
    for t, sc in zip(times.tolist(), scores.tolist()):
        if sc >= threshold and (t - last_t) >= cooldown_sec:
            hits.append((float(t), float(sc)))
            last_t = float(t)
    return hits


def _simulate_tier2_vad_utterances(
    lin_16k: np.ndarray,
    vad_clean_16k: np.ndarray,
    active_mask: np.ndarray,
    *,
    vad_probs: np.ndarray,
    vad_threshold: float,
) -> list[tuple[float, float, np.ndarray]]:
    """Replay the live `UtteranceDetector` onset/hang state machine over precomputed Silero VAD probs."""
    n = int(lin_16k.size)
    n_frames = min(int(vad_probs.size), n // VAD_FRAME_SAMPLES, int(active_mask.size))
    if n_frames <= 0:
        return []

    min_speech_frames = 5      # 160 ms
    end_silence_frames = 18    # 576 ms
    max_frames = 140           # 4.48 s
    preroll_frames = 18        # 576 ms
    rms_gate = 0.0025

    in_speech = False
    onset_streak = 0
    silence_streak = 0
    speech_frames = 0
    start_fi = 0
    out: list[tuple[float, float, np.ndarray]] = []

    for fi in range(n_frames):
        if not active_mask[fi]:
            in_speech = False
            onset_streak = 0
            silence_streak = 0
            speech_frames = 0
            continue
        a = fi * VAD_FRAME_SAMPLES
        blk = lin_16k[a : a + VAD_FRAME_SAMPLES]
        rms = float(np.sqrt(np.mean(blk * blk)))
        is_sp = (rms >= rms_gate) and (float(vad_probs[fi]) >= vad_threshold)

        if not in_speech:
            if is_sp:
                onset_streak += 1
                if onset_streak >= 2:
                    in_speech = True
                    start_fi = max(0, fi - preroll_frames)
                    speech_frames = onset_streak
                    silence_streak = 0
                    onset_streak = 0
            else:
                onset_streak = 0
        else:
            if is_sp:
                speech_frames += 1
                silence_streak = 0
            else:
                silence_streak += 1
            cur_len = fi - start_fi + 1
            if silence_streak >= end_silence_frames or cur_len >= max_frames:
                if speech_frames >= min_speech_frames:
                    s_idx = start_fi * VAD_FRAME_SAMPLES
                    e_idx = min(n, (fi + 1) * VAD_FRAME_SAMPLES)
                    t0 = s_idx / float(SAMPLE_RATE_16K)
                    t1 = e_idx / float(SAMPLE_RATE_16K)
                    out.append((t0, t1, lin_16k[s_idx:e_idx]))
                in_speech = False
                onset_streak = 0
                silence_streak = 0
                speech_frames = 0

    return out


def _score_silero_vad_curve(vad_clean_16k: np.ndarray, active_mask: np.ndarray) -> np.ndarray:
    """Compute per-512-sample Silero VAD probabilities over AEC-active frames."""
    n_frames = min(int(vad_clean_16k.size) // VAD_FRAME_SAMPLES, int(active_mask.size))
    probs = np.zeros(n_frames, dtype=np.float32)
    vad = SileroStreamingVad()
    idle = 0
    for fi in range(n_frames):
        if not active_mask[fi]:
            if idle == 0:
                vad.reset()
            idle += 1
            continue
        idle = 0
        a = fi * VAD_FRAME_SAMPLES
        blk = np.clip(vad_clean_16k[a : a + VAD_FRAME_SAMPLES] * 3.0, -0.98, 0.98).astype(np.float32)
        probs[fi] = float(vad.score_frame(blk, rms_gate=0.0025))
    return probs


def run_streaming_sweep(
    mic_16k: np.ndarray,
    ref_16k: np.ndarray,
    commands: list[SpokenCommand],
    *,
    models_dir: Path,
    base_cfg: dict[str, Any],
    ref_coverage: float,
    fast_whisper: Any,
    quick: bool = False,
    audit_wake_words: Sequence[str] | None = None,
    precomputed_base_aec: tuple[np.ndarray, np.ndarray | None, np.ndarray | None] | None = None,
    skip_multi_aec: bool = False,
) -> tuple[CandidateResult, list[CandidateResult], dict[str, tuple[np.ndarray, np.ndarray]]]:
    """Sweep wake models, thresholds, and (when ref exists) AEC RES + VAD parameters on real audio."""
    base_wake_word = str(base_cfg.get("wakeWord") or "hey armory").strip().lower()
    base_wake_model = resolve_oww_model_name(base_wake_word)
    base_wake_thr = round(float(base_cfg.get("wakeThreshold", 0.38) or 0.38), 2)
    base_rescue_thr = round(float(base_cfg.get("rescueThreshold", 0.10) or 0.10), 2)
    base_over_sub = round(float(base_cfg.get("aecResOverSub", 1.00) or 1.00), 2)
    base_g_min = round(float(base_cfg.get("aecResGMin", 0.20) or 0.20), 2)
    base_aec_vad = round(float(base_cfg.get("aecVadThreshold", 0.42) or 0.42), 2)

    has_active_ref = ref_coverage >= 0.02 and ref_16k.size == mic_16k.size
    if has_active_ref:
        if (
            precomputed_base_aec is not None
            and precomputed_base_aec[1] is not None
            and precomputed_base_aec[2] is not None
            and precomputed_base_aec[0].size == mic_16k.size
        ):
            lin_base, cln_base, act_base = (
                precomputed_base_aec[0],
                precomputed_base_aec[1],
                precomputed_base_aec[2],
            )
        else:
            lin_base, cln_base, act_base = run_aec_offline(
                mic_16k, ref_16k, res_over_sub=base_over_sub, res_g_min=base_g_min
            )
    else:
        lin_base = mic_16k
        cln_base = mic_16k
        act_base = np.zeros(int(mic_16k.size) // VAD_FRAME_SAMPLES, dtype=bool)

    # Record per-command peak OWW score on baseline model (plus any alt wake model actually used today)
    oww_curves: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    wake_models_to_test: list[tuple[str, str]] = [(base_wake_word, base_wake_model)]
    seen_models: set[str] = {base_wake_model}
    for w in normalize_audit_wake_words(audit_wake_words, fallback=base_wake_word):
        mname = resolve_oww_model_name(w)
        if mname not in seen_models and (
            (models_dir / "openwakeword" / f"{mname}.onnx").is_file()
            or (models_dir / f"{mname}.onnx").is_file()
        ):
            wake_models_to_test.append((w, mname))
            seen_models.add(mname)

    for _ww, mname in wake_models_to_test:
        curve = _scan_oww_score_curve(lin_base, models_dir, mname)
        if curve is not None:
            oww_curves[mname] = curve

    # Annotate commands with baseline OWW peak score if not already populated from live events
    if base_wake_model in oww_curves:
        b_times, b_scores = oww_curves[base_wake_model]
        for cmd in commands:
            if cmd.oww_peak == 0.0 and b_times.size > 0:
                mask = (b_times >= cmd.offset_sec - 1.5) & (b_times <= cmd.offset_sec + 2.5)
                if np.any(mask):
                    cmd.oww_peak = round(float(np.max(b_scores[mask])), 3)

    # Cache Whisper verification results by quantized (t0, t1) slice so we never re-run ASR on identical audio
    asr_cache: dict[tuple[int, int, str], tuple[bool, str]] = {}

    def _verify_rescue_clip(t0: float, t1: float, clip_16k: np.ndarray, wake_word: str) -> tuple[bool, str]:
        key = (int(round(t0 * 4.0)), int(round(t1 * 4.0)), wake_word)
        if key in asr_cache:
            return asr_cache[key]
        if fast_whisper is None or clip_16k.size < int(0.35 * SAMPLE_RATE_16K):
            asr_cache[key] = (False, "")
            return False, ""
        prep = prepare_asr_audio(clip_16k)
        segs, _ = fast_whisper.transcribe(
            prep,
            language="en",
            beam_size=1,
            best_of=1,
            temperature=0.0,
            condition_on_previous_text=False,
            vad_filter=False,
            initial_prompt=_AUDIT_INITIAL_PROMPT,
        )
        txt = re.sub(r"\s+", " ", " ".join(str(s.text or "") for s in segs)).strip()
        has_w = matches_wake_word(txt, wake_word)
        tail = strip_wake_word(txt, wake_word) if has_w else ""
        tail_words = re.findall(r"[a-z0-9]+", tail.lower())
        ok = bool(has_w and tail and tail_words and len(tail_words) <= 9 and not is_hallucination(tail))
        asr_cache[key] = (ok, txt)
        return ok, txt

    def _eval_oww_triggers(triggers: list[tuple[float, float]]) -> tuple[set[int], int]:
        """Match OWW triggers against `commands`; returns `(hit_cmd_indices, false_ducks)`."""
        hit_cmds: set[int] = set()
        used_trigs: set[int] = set()
        for ci, cmd in enumerate(commands):
            best_ti: int | None = None
            best_dt = 999.0
            for ti, (t_trig, _sc) in enumerate(triggers):
                if ti in used_trigs:
                    continue
                dt = t_trig - cmd.offset_sec
                if -0.8 <= dt <= 2.2 and abs(dt) < best_dt:
                    best_dt = abs(dt)
                    best_ti = ti
            if best_ti is not None:
                hit_cmds.add(ci)
                used_trigs.add(best_ti)
        false_ducks = 0
        for ti, (t_trig, _sc) in enumerate(triggers):
            if ti in used_trigs:
                continue
            if not any(abs(t_trig - c.offset_sec) <= 3.5 for c in commands):
                false_ducks += 1
        return hit_cmds, false_ducks

    # Precompute Tier-2 AEC-VAD bursts per (res_over_sub, res_g_min, aec_vad_threshold) when paired ref exists
    if skip_multi_aec:
        aec_pairs: list[tuple[float, float]] = [(base_over_sub, base_g_min)]
    else:
        aec_pairs = (
            [(base_over_sub, base_g_min), (0.85, 0.20), (1.15, 0.20)]
            if quick
            else [
                (0.85, 0.14),
                (0.85, 0.20),
                (1.00, 0.14),
                (1.00, 0.20),
                (1.00, 0.26),
                (1.15, 0.20),
                (1.25, 0.20),
            ]
        )
        if (base_over_sub, base_g_min) not in aec_pairs:
            aec_pairs.insert(0, (base_over_sub, base_g_min))

    vad_thrs = sorted({base_aec_vad, 0.36, 0.42, 0.48})
    wake_thrs = sorted({base_wake_thr, 0.30, 0.34, 0.38, 0.42, 0.46})
    rescue_thrs = sorted({base_rescue_thr, 0.06, 0.10, 0.14})

    # Map (over_sub, g_min, vad_thr) -> list of verified (t0, t1, clip) utterances
    tier2_vad_cache: dict[tuple[float, float, float], list[tuple[float, float, np.ndarray]]] = {}
    if has_active_ref:
        extra_pairs = [
            (ov, gm) for ov, gm in aec_pairs
            if not (abs(ov - base_over_sub) < 1e-6 and abs(gm - base_g_min) < 1e-6)
        ]
        # Evaluate all non-baseline (over_sub, g_min) pairs in ONE vectorized Stage-1+RES pass
        multi_lin: np.ndarray | None = None
        multi_cln: dict[tuple[float, float], np.ndarray] = {}
        multi_act: np.ndarray | None = None
        if extra_pairs:
            multi_lin, multi_cln, multi_act = run_aec_offline_multi(mic_16k, ref_16k, extra_pairs)

        for ov, gm in aec_pairs:
            if abs(ov - base_over_sub) < 1e-6 and abs(gm - base_g_min) < 1e-6:
                lin_c, cln_c, act_c = lin_base, cln_base, act_base
            else:
                k_pair = (round(float(ov), 4), round(float(gm), 4))
                lin_c = multi_lin if multi_lin is not None else lin_base
                cln_c = multi_cln.get(k_pair, cln_base)
                act_c = multi_act if multi_act is not None else act_base
            vad_probs = _score_silero_vad_curve(cln_c, act_c)
            for vt in vad_thrs:
                tier2_vad_cache[(ov, gm, vt)] = _simulate_tier2_vad_utterances(
                    lin_c, cln_c, act_c, vad_probs=vad_probs, vad_threshold=vt
                )

    def _eval_tier2_vad(
        tier1_hit_cmds: set[int],
        ov: float,
        gm: float,
        vt: float,
        wake_word: str,
    ) -> tuple[set[int], int]:
        utts = tier2_vad_cache.get((ov, gm, vt), [])
        t2_cmds: set[int] = set()
        false_emits = 0
        for t0, t1, clip in utts:
            near_cis = [
                ci for ci, cmd in enumerate(commands)
                if (t0 - 1.2) <= cmd.offset_sec <= (t1 + 1.2)
            ]
            if near_cis:
                uncaught = [ci for ci in near_cis if ci not in tier1_hit_cmds and ci not in t2_cmds]
                if not uncaught:
                    continue
                ok, _txt = _verify_rescue_clip(t0, t1, clip, wake_word)
                if ok:
                    for ci in uncaught:
                        t2_cmds.add(ci)
            else:
                if (t1 - t0) >= 0.6:
                    ok, _txt = _verify_rescue_clip(t0, t1, clip, wake_word)
                    if ok:
                        false_emits += 1
        return t2_cmds, false_emits

    def _eval_tier2_silent_rescue(
        times: np.ndarray,
        scores: np.ndarray,
        wake_thr: float,
        rescue_thr: float,
        tier1_hit_cmds: set[int],
        wake_word: str,
        *,
        skip_active_mask: np.ndarray | None = None,
        already_hit_cmds: set[int] | None = None,
    ) -> tuple[set[int], int]:
        """Evaluate grey-zone Silent Rescue Gate (`rescue_thr <= score < wake_thr`) when AEC is inactive."""
        if rescue_thr <= 0.0 or times.size == 0:
            return set(), 0
        t2_cmds: set[int] = set()
        prior_hits = already_hit_cmds or set()
        false_emits = 0
        last_r = -999.0
        for t, sc in zip(times.tolist(), scores.tolist()):
            if skip_active_mask is not None:
                fi = min(int(skip_active_mask.size) - 1, max(0, int(round(t * SAMPLE_RATE_16K)) // VAD_FRAME_SAMPLES))
                if skip_active_mask.size > 0 and bool(skip_active_mask[fi]):
                    continue
            if rescue_thr <= sc < wake_thr and (t - last_r) >= 2.4:
                last_r = float(t)
                i0 = max(0, int(round((t - 1.0) * SAMPLE_RATE_16K)))
                i1 = min(int(lin_base.size), int(round((t + 1.9) * SAMPLE_RATE_16K)))
                clip = lin_base[i0:i1]
                near_ci: int | None = None
                for ci, cmd in enumerate(commands):
                    if abs(t - cmd.offset_sec) <= 2.5:
                        near_ci = ci
                        break
                if near_ci is not None:
                    if near_ci in tier1_hit_cmds or near_ci in prior_hits or near_ci in t2_cmds:
                        continue
                    ok, _ = _verify_rescue_clip(i0 / SAMPLE_RATE_16K, i1 / SAMPLE_RATE_16K, clip, wake_word)
                    if ok:
                        t2_cmds.add(near_ci)
                else:
                    ok, _ = _verify_rescue_clip(i0 / SAMPLE_RATE_16K, i1 / SAMPLE_RATE_16K, clip, wake_word)
                    if ok:
                        false_emits += 1
        return t2_cmds, false_emits

    results: list[CandidateResult] = []
    total = len(commands)

    for ww, mname in wake_models_to_test:
        if mname not in oww_curves:
            continue
        times, scores = oww_curves[mname]
        same_wake = (mname == base_wake_model)

        for wt in wake_thrs:
            triggers = _simulate_oww_triggers(times, scores, wt)
            t1_cmds, f_ducks = _eval_oww_triggers(triggers)

            if has_active_ref:
                # Also evaluate silent-rescue on non-AEC frames (before/after Denon is playing)
                sr_cmds, sr_false = _eval_tier2_silent_rescue(
                    times,
                    scores,
                    wt,
                    base_rescue_thr,
                    t1_cmds,
                    ww,
                    skip_active_mask=act_base,
                )
                # Sweep AEC RES + VAD around this wake threshold (full grid for primary wake model, baseline AEC for alt model)
                combos = [(ov, gm, vt) for ov, gm in aec_pairs for vt in vad_thrs] if same_wake else [(base_over_sub, base_g_min, base_aec_vad)]
                for ov, gm, vt in combos:
                    t2_vad_cmds, f_vad_emits = _eval_tier2_vad(t1_cmds, ov, gm, vt, ww)
                    t2_hits = len(t2_vad_cmds | sr_cmds)
                    f_emits = f_vad_emits + sr_false
                    landed = len(t1_cmds) + t2_hits
                    is_base = (
                        same_wake
                        and abs(wt - base_wake_thr) < 1e-6
                        and abs(ov - base_over_sub) < 1e-6
                        and abs(gm - base_g_min) < 1e-6
                        and abs(vt - base_aec_vad) < 1e-6
                    )
                    results.append(
                        CandidateResult(
                            label=f"{mname} thr={wt:.2f} res={ov:.2f}/{gm:.2f} vad={vt:.2f}",
                            wake_word=ww,
                            wake_model=mname,
                            wake_threshold=wt,
                            rescue_threshold=base_rescue_thr,
                            aec_res_over_sub=ov,
                            aec_res_g_min=gm,
                            aec_vad_threshold=vt,
                            total_commands=total,
                            landed=landed,
                            tier1_hits=len(t1_cmds),
                            tier2_hits=t2_hits,
                            missed=max(0, total - landed),
                            false_ducks=f_ducks,
                            false_emits=f_emits,
                            score=compute_composite_score(
                                total_commands=total,
                                landed=landed,
                                tier1_hits=len(t1_cmds),
                                false_ducks=f_ducks,
                                false_emits=f_emits,
                            ),
                            is_baseline=is_base,
                            auto_apply_eligible=same_wake,
                        )
                    )
            else:
                r_list = rescue_thrs if same_wake else [base_rescue_thr]
                for rt in r_list:
                    t2_sr_cmds, f_emits = _eval_tier2_silent_rescue(times, scores, wt, rt, t1_cmds, ww)
                    t2_hits = len(t2_sr_cmds)
                    landed = len(t1_cmds) + t2_hits
                    is_base = same_wake and abs(wt - base_wake_thr) < 1e-6 and abs(rt - base_rescue_thr) < 1e-6
                    results.append(
                        CandidateResult(
                            label=f"{mname} thr={wt:.2f} rescue={rt:.2f}",
                            wake_word=ww,
                            wake_model=mname,
                            wake_threshold=wt,
                            rescue_threshold=rt,
                            aec_res_over_sub=base_over_sub,
                            aec_res_g_min=base_g_min,
                            aec_vad_threshold=base_aec_vad,
                            total_commands=total,
                            landed=landed,
                            tier1_hits=len(t1_cmds),
                            tier2_hits=t2_hits,
                            missed=max(0, total - landed),
                            false_ducks=f_ducks,
                            false_emits=f_emits,
                            score=compute_composite_score(
                                total_commands=total,
                                landed=landed,
                                tier1_hits=len(t1_cmds),
                                false_ducks=f_ducks,
                                false_emits=f_emits,
                            ),
                            is_baseline=is_base,
                            auto_apply_eligible=same_wake,
                        )
                    )

    if not results:
        fallback = CandidateResult(
            label=f"{base_wake_model} thr={base_wake_thr:.2f}",
            wake_word=base_wake_word,
            wake_model=base_wake_model,
            wake_threshold=base_wake_thr,
            rescue_threshold=base_rescue_thr,
            aec_res_over_sub=base_over_sub,
            aec_res_g_min=base_g_min,
            aec_vad_threshold=base_aec_vad,
            total_commands=total,
            landed=0,
            tier1_hits=0,
            tier2_hits=0,
            missed=total,
            false_ducks=0,
            false_emits=0,
            score=compute_composite_score(total_commands=total, landed=0, tier1_hits=0, false_ducks=0, false_emits=0),
            is_baseline=True,
            auto_apply_eligible=True,
        )
        return fallback, [fallback], oww_curves

    baseline = next((r for r in results if r.is_baseline), results[0])
    # Sort leaderboard: highest score, then fewer false triggers, then minimal drift from baseline
    results.sort(
        key=lambda r: (
            r.score,
            r.landed,
            r.tier1_hits,
            -r.false_emits,
            -r.false_ducks,
            1 if r.is_baseline else 0,
            -len(r.config_delta(base_cfg)),
            -round(
                abs(r.wake_threshold - base_wake_thr)
                + abs(r.rescue_threshold - base_rescue_thr)
                + abs(r.aec_res_over_sub - base_over_sub)
                + abs(r.aec_res_g_min - base_g_min)
                + abs(r.aec_vad_threshold - base_aec_vad),
                4,
            ),
        ),
        reverse=True,
    )
    return baseline, results, oww_curves


def select_safe_auto_apply(
    baseline: CandidateResult,
    leaderboard: list[CandidateResult],
    base_cfg: dict[str, Any],
    *,
    min_commands: int = 3,
    min_score_gain: float = 2.0,
    ref_coverage: float = 1.0,
) -> tuple[CandidateResult | None, dict[str, Any], str]:
    """Select the safest dominating numeric candidate, or explain why no change should be applied."""
    if baseline.total_commands < min_commands:
        return None, {}, f"Skipped auto-apply: only {baseline.total_commands} spoken commands (< {min_commands} min sample)."

    saw_zero_landed_only = False
    for cand in leaderboard:
        if not cand.auto_apply_eligible or cand.is_baseline:
            continue
        if cand.false_emits > 0:
            continue
        if cand.false_ducks > baseline.false_ducks:
            continue
        if cand.hit_rate < baseline.hit_rate:
            continue
        if cand.score < baseline.score + min_score_gain:
            continue
        if baseline.landed == 0 and cand.landed == 0:
            saw_zero_landed_only = True
            continue
        delta = cand.config_delta(base_cfg)
        if ref_coverage < 0.10:
            delta = {k: v for k, v in delta.items() if k not in ("aecResOverSub", "aecResGMin", "aecVadThreshold")}
        if not delta:
            continue
        return (
            cand,
            delta,
            (
                f"Strictly improved score {baseline.score:.1f} -> {cand.score:.1f} "
                f"(landed {baseline.landed}/{baseline.total_commands} -> {cand.landed}/{cand.total_commands}, "
                f"Tier-1 {baseline.tier1_hits} -> {cand.tier1_hits}, false ducks {cand.false_ducks}, false emits 0)."
            ),
        )

    if saw_zero_landed_only:
        return None, {}, "Skipped auto-apply: streaming sweep landed 0 commands (no signal to tune)."
    return None, {}, "Current live voice settings are already optimal for this workout (no strictly dominating change)."


# ---------------------------------------------------------------------------
# 5. Live Config I/O, Safe Revertible Apply & 1-Command Rollback
# ---------------------------------------------------------------------------

def fetch_live_voice_config(server_url: str, root_dir: Path) -> tuple[dict[str, Any], str]:
    """Read current voice config from live ArmoryCamDVR HTTP API, falling back to `config.json`."""
    url = f"{server_url.rstrip('/')}/api/voice/status"
    try:
        with urllib.request.urlopen(url, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        cfg = data.get("config")
        if isinstance(cfg, dict) and cfg:
            return dict(cfg), "http"
    except Exception:
        pass

    cfg_path = Path(root_dir) / "config.json"
    if cfg_path.is_file():
        try:
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(raw.get("voice"), dict):
                return RoomVoiceConfig.from_dict(raw["voice"]).to_dict(), "config.json"
        except Exception:
            pass
    return RoomVoiceConfig().to_dict(), "default"


def push_voice_config(server_url: str, root_dir: Path, patch: dict[str, Any]) -> tuple[bool, str, dict[str, Any]]:
    """Apply a voice config patch via live HTTP API (fallback: `config.json`)."""
    url = f"{server_url.rstrip('/')}/api/voice/config"
    body = json.dumps(patch).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        cfg = data.get("config") if isinstance(data, dict) else {}
        return True, "http", dict(cfg or {})
    except Exception as exc:
        # Fallback: persist directly into config.json if server is offline
        cfg_path = Path(root_dir) / "config.json"
        if cfg_path.is_file():
            try:
                raw = json.loads(cfg_path.read_text(encoding="utf-8"))
                voice_cfg = dict(raw.get("voice") or {})
                voice_cfg.update(patch)
                validated = RoomVoiceConfig.from_dict(voice_cfg).to_dict()
                raw["voice"] = validated
                tmp = cfg_path.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(raw, indent=2), encoding="utf-8")
                tmp.replace(cfg_path)
                return True, f"config.json (server unreachable: {exc})", validated
            except Exception as exc2:
                return False, f"Failed HTTP ({exc}) and config.json ({exc2})", {}
        return False, f"HTTP failed ({exc}) and config.json missing", {}


def apply_safe_tuning(
    root_dir: Path,
    server_url: str,
    *,
    target_date: str,
    previous_cfg: dict[str, Any],
    delta: dict[str, Any],
    reason: str,
) -> dict[str, Any]:
    """Back up current voice config to `audits/rollback_<ts>.json`, then apply bounded numeric delta."""
    audits_dir = Path(root_dir) / "audits"
    audits_dir.mkdir(parents=True, exist_ok=True)
    ts_tag = datetime.now().strftime("%Y%m%d_%H%M%S")
    rb_path = audits_dir / f"rollback_{ts_tag}.json"
    rb_payload = {
        "savedAt": datetime.now().isoformat(timespec="seconds"),
        "date": target_date,
        "reason": reason,
        "previousVoiceConfig": {k: previous_cfg.get(k) for k in SAFE_PARAM_BOUNDS if k in previous_cfg},
        "fullPreviousVoiceConfig": previous_cfg,
        "appliedDelta": delta,
    }
    rb_path.write_text(json.dumps(rb_payload, indent=2), encoding="utf-8")

    # Enforce strict bounds one more time before sending
    safe_delta: dict[str, Any] = {}
    for k, v in delta.items():
        if k not in SAFE_PARAM_BOUNDS:
            continue
        lo, hi = SAFE_PARAM_BOUNDS[k]
        safe_delta[k] = round(max(lo, min(hi, float(v))), 2)

    ok, via, after_cfg = push_voice_config(server_url, root_dir, safe_delta)
    return {
        "applied": bool(ok),
        "via": via,
        "rollbackFile": str(rb_path),
        "delta": safe_delta,
        "afterConfig": {k: after_cfg.get(k) for k in safe_delta} if after_cfg else {},
        "reason": reason,
    }


def rollback_voice_config(
    root_dir: Path = DEFAULT_ROOT,
    server_url: str = DEFAULT_SERVER_URL,
    rollback_file: str | Path | None = None,
) -> dict[str, Any]:
    """Restore previous voice config from latest (or explicit) `audits/rollback_*.json`."""
    audits_dir = Path(root_dir) / "audits"
    if rollback_file:
        rb_path = Path(rollback_file)
    else:
        cands = sorted(audits_dir.glob("rollback_*.json"), key=lambda p: p.name, reverse=True)
        if not cands:
            raise FileNotFoundError(f"No rollback_*.json files found in {audits_dir}")
        rb_path = cands[0]

    data = json.loads(rb_path.read_text(encoding="utf-8"))
    prev = data.get("previousVoiceConfig") or data.get("fullPreviousVoiceConfig")
    if not isinstance(prev, dict) or not prev:
        raise ValueError(f"Invalid rollback snapshot in {rb_path}")

    # Only restore the safe numeric keys (or keys touched in appliedDelta) so unrelated settings stay untouched
    restore_patch = {k: prev[k] for k in SAFE_PARAM_BOUNDS if k in prev and prev[k] is not None}
    ok, via, after_cfg = push_voice_config(server_url, root_dir, restore_patch)
    return {
        "ok": bool(ok),
        "via": via,
        "rollbackFile": str(rb_path),
        "restored": restore_patch,
        "afterConfig": {k: after_cfg.get(k) for k in restore_patch} if after_cfg else {},
    }


# ---------------------------------------------------------------------------
# 6. Reports, Anomaly Gate & 7:30 AM Morning Notification Delivery
# ---------------------------------------------------------------------------

def _report_slug_from_path(report_path: str | Path | None, date_str: str) -> str:
    """Extract clean audit slug (e.g. `2026-12-04`) from `<slug>_voice_audit.md`."""
    if report_path:
        stem = Path(str(report_path)).stem
        if stem.endswith("_voice_audit"):
            stem = stem[: -len("_voice_audit")]
        if stem:
            return stem
    return str(date_str or "").strip() or "latest"


def build_audit_report_urls(
    report_slug: str,
    *,
    tailnet_base: str = DEFAULT_TAILNET_REPORT_BASE,
    lan_base: str = DEFAULT_LAN_REPORT_BASE,
) -> tuple[str, str]:
    """Return `(tailnet_url, lan_url)` for the mobile-first web Voice Audit viewer."""
    clean_slug = re.sub(r"[^A-Za-z0-9_-]", "", str(report_slug or "").strip()) or "latest"
    t_url = f"{tailnet_base.rstrip('/')}/voice-audit/{clean_slug}"
    l_url = f"{lan_base.rstrip('/')}/voice-audit/{clean_slug}"
    return t_url, l_url


def _ntfy_actions_for_report(tailnet_url: str, lan_url: str) -> str:
    """Build ntfy Actions header providing a single canonical LAN Open Report button."""
    return f"view, Open Report, {lan_url}"


def _compute_aec_stats(live_events: Sequence[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Summarize active Line-In AEC telemetry (`lineInDb`, `erleDb`) from `voice_events.jsonl`."""
    aec_ldbs: list[float] = []
    aec_erles: list[float] = []
    for ev in (live_events or []):
        if ev.get("aecActive"):
            ldb = float(ev.get("lineInDb") if ev.get("lineInDb") is not None else -99.0)
            erle = float(ev.get("erleDb") or 0.0)
            if ldb > -95.0:
                aec_ldbs.append(ldb)
            aec_erles.append(erle)

    aec_stats: dict[str, Any] = {"count": len(aec_erles)}
    if aec_erles:
        aec_stats.update(
            {
                "lineInMedianDb": round(float(np.median(aec_ldbs)), 1) if aec_ldbs else -99.0,
                "lineInP90Db": round(float(np.percentile(aec_ldbs, 90)), 1) if aec_ldbs else -99.0,
                "erleMedianDb": round(float(np.median(aec_erles)), 1),
                "erleP90Db": round(float(np.percentile(aec_erles, 90)), 1),
            }
        )
    return aec_stats


def assess_audit_anomalies(
    summary: dict[str, Any],
    live_events: Sequence[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Evaluate whether the overnight audit warrants a pre-07:30 Antigravity sanity review."""
    sc = summary.get("scorecard") or {}
    tuning = summary.get("tuning") or {}
    base_sweep = summary.get("baselineSweep") or {}
    after_action = summary.get("afterAction") or {}
    adj = after_action.get("adjustedScorecard") or {}
    events = list(live_events or [])

    reasons: list[str] = []
    raw_missed = int(sc.get("missed") or 0)
    raw_false_ducks = int(sc.get("falseDucks") or 0)
    raw_false_emits = int(sc.get("falseEmits") or 0)
    if adj:
        missed = max(0, raw_missed - int(adj.get("excludedHallucinations") or 0))
        false_ducks = int(adj.get("trueFalseDucks")) if adj.get("trueFalseDucks") is not None else raw_false_ducks
        false_emits = int(adj.get("trueFalseEmits")) if adj.get("trueFalseEmits") is not None else raw_false_emits
    else:
        missed = raw_missed
        false_ducks = raw_false_ducks
        false_emits = raw_false_emits
    total_cmds = int(sc.get("totalCommands") or 0)
    sweep_landed = int(base_sweep.get("landed") or 0)

    if missed > 0:
        reasons.append(f"{missed} missed command(s)")
    if false_ducks > 0 or false_emits > 0:
        reasons.append(f"{false_ducks} false duck(s) / {false_emits} false emit(s)")
    if tuning.get("applied") or bool(tuning.get("recommendedDelta")):
        reasons.append("Config tuning proposed/applied")
    if total_cmds > 0 and sweep_landed == 0 and missed > 0:
        reasons.append(f"Streaming sweep landed 0/{total_cmds} commands")

    aec_stats = _compute_aec_stats(events)
    if (
        int(aec_stats.get("count") or 0) >= 20
        and float(aec_stats.get("lineInMedianDb", -99.0)) < -50.0
        and float(aec_stats.get("erleP90Db", 0.0)) < 8.0
    ):
        reasons.append(
            f"Weak Line-In/ERLE while AEC active (median {aec_stats['lineInMedianDb']:.1f} dB, "
            f"p90 ERLE {aec_stats['erleP90Db']:.1f} dB)"
        )

    veto_sum = summary.get("lineInVeto") or {}
    veto_active_min = float(veto_sum.get("activeMin") or 0.0)
    veto_duty_pct = float(veto_sum.get("dutyCyclePct") or 0.0)
    if veto_active_min >= 5.0 and veto_duty_pct > 1.0:
        reasons.append(
            f"High Line-In veto duty cycle ({veto_duty_pct:.2f}% over {veto_active_min:.1f}m active audio)"
        )
    sb_trial = veto_sum.get("songBankTrial") or {}
    if sb_trial.get("reviewDue"):
        reasons.append(
            f"21-day Song Bank audit due for '{sb_trial.get('micProfile', 'default')}' "
            f"(Day {int(sb_trial.get('daysElapsed') or 0)}/{int(sb_trial.get('trialDays') or 21)}): "
            f"{int(sb_trial.get('profileActive') or 0)} active, "
            f"{int(sb_trial.get('profilePending') or 0)} pending, "
            f"{int(sb_trial.get('profileTotalHits') or 0)} vetoes prevented — {sb_trial.get('verdict', 'review')}"
        )

    return {
        "needsReview": bool(reasons),
        "reasons": reasons,
        "aecStats": aec_stats,
    }


def _norm_mic_profile(mic_profile: str) -> str:
    clean = re.sub(r"\s+", " ", str(mic_profile or "PowerConf S330").strip())
    return clean or "default"


def evaluate_song_bank_trial(
    root_dir: Path,
    *,
    target_date: str,
    mic_profile: str = "",
    trial_days: int = 21,
    persist: bool = True,
    mark_reminded: bool = False,
) -> dict[str, Any]:
    """Track per-`micProfile` 21-day Song Bank trial state, auto-resetting on mic swaps."""
    root = Path(root_dir)
    state_p = root / "song_bank_trial_state.json"
    meta_p = root / "ref_song_bank_meta.json"
    days_target = max(1, int(trial_days))

    try:
        target_dt = datetime.strptime(str(target_date), "%Y-%m-%d").date()
    except ValueError:
        target_dt = datetime.now().date()
        target_date = target_dt.strftime("%Y-%m-%d")

    state: dict[str, Any] = {"currentProfile": "", "profiles": {}}
    if state_p.is_file():
        try:
            loaded = json.loads(state_p.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                state["currentProfile"] = str(loaded.get("currentProfile") or "")
                if isinstance(loaded.get("profiles"), dict):
                    state["profiles"] = dict(loaded["profiles"])
        except Exception:
            pass

    prof_display = _norm_mic_profile(mic_profile or state.get("currentProfile") or "PowerConf S330")
    prof_key = prof_display.lower()
    prev_prof = str(state.get("currentProfile") or "")
    profiles = dict(state.get("profiles") or {})

    entry = dict(profiles.get(prof_key) or {})
    profile_reset = False
    dirty = False
    if not entry or not entry.get("startedAt"):
        started_str = target_date
        due_str = (target_dt + timedelta(days=days_target)).strftime("%Y-%m-%d")
        entry = {
            "micProfile": prof_display,
            "startedAt": started_str,
            "dueDate": due_str,
            "trialDays": days_target,
            "remindedAt": None,
        }
        if prev_prof and prev_prof.lower() != prof_key:
            profile_reset = True
        dirty = True
    else:
        started_str = str(entry.get("startedAt") or target_date)
        try:
            started_dt = datetime.strptime(started_str, "%Y-%m-%d").date()
        except ValueError:
            started_dt = target_dt
            started_str = target_date
            entry["startedAt"] = started_str
            dirty = True
        due_str = (started_dt + timedelta(days=days_target)).strftime("%Y-%m-%d")
        if entry.get("dueDate") != due_str or int(entry.get("trialDays") or 0) != days_target:
            entry["dueDate"] = due_str
            entry["trialDays"] = days_target
            dirty = True
        if prev_prof and prev_prof.lower() != prof_key:
            profile_reset = True

    if state.get("currentProfile") != prof_display:
        state["currentProfile"] = prof_display
        dirty = True

    started_dt = datetime.strptime(started_str, "%Y-%m-%d").date()
    days_elapsed = max(0, (target_dt - started_dt).days)
    days_remaining = max(0, days_target - days_elapsed)
    review_due = days_elapsed >= days_target
    reminded_at = entry.get("remindedAt")
    first_reminder_due = bool(review_due and not reminded_at)

    if mark_reminded and first_reminder_due:
        entry["remindedAt"] = target_date
        reminded_at = target_date
        dirty = True

    profiles[prof_key] = entry
    state["profiles"] = profiles

    if persist and dirty:
        root.mkdir(parents=True, exist_ok=True)
        tmp_p = root / "song_bank_trial_state.json.tmp"
        tmp_p.write_text(json.dumps(state, indent=2), encoding="utf-8")
        os.replace(tmp_p, state_p)

    prof_active = 0
    prof_pending = 0
    prof_hits = 0
    if meta_p.is_file():
        try:
            m_obj = json.loads(meta_p.read_text(encoding="utf-8"))
            for m in list(m_obj.get("active") or []):
                if _norm_mic_profile(str(m.get("micProfile") or "default")).lower() == prof_key:
                    prof_active += 1
                    prof_hits += int(m.get("hits") or 0)
            for m in list(m_obj.get("pending") or []):
                if _norm_mic_profile(str(m.get("micProfile") or "default")).lower() == prof_key:
                    prof_pending += 1
        except Exception:
            pass

    if not review_due:
        verdict = "in_progress"
    elif prof_hits == 0 and prof_active == 0:
        verdict = "recommend_remove"
    elif prof_hits == 0 and prof_active > 0:
        verdict = "borderline_review"
    else:
        verdict = "keep_working"

    return {
        "micProfile": prof_display,
        "startedAt": started_str,
        "dueDate": due_str,
        "trialDays": days_target,
        "daysElapsed": days_elapsed,
        "daysRemaining": days_remaining,
        "reviewDue": review_due,
        "firstReminderDue": first_reminder_due,
        "remindedAt": reminded_at,
        "profileReset": profile_reset,
        "previousProfile": prev_prof if profile_reset else "",
        "profileActive": prof_active,
        "profilePending": prof_pending,
        "profileTotalHits": prof_hits,
        "verdict": verdict,
    }


def summarize_linein_veto_events(
    live_events: Sequence[dict[str, Any]],
    *,
    root_dir: Path | None = None,
    target_date: str | None = None,
    mic_profile: str = "",
) -> dict[str, Any]:
    """Aggregate Line-In OWW veto telemetry (`ref_veto_rollup`, `wake_tier1`, `utterance`) and proof clips."""
    bucket_keys = ("0.10", "0.15", "0.20", "0.35", "0.50")
    buckets: dict[str, int] = {k: 0 for k in bucket_keys}
    active_sec = 0.0
    blocked_sec = 0.0
    episodes = 0
    rollup_vetoed = 0
    rollup_allowed = 0
    rollup_t2_rescues = 0
    rollup_t2_drops = 0
    rollup_sb_vetoed = 0
    rollup_sb_learned = 0
    rollup_sb_pending = 0
    rollup_preduck_rejected = 0

    ev_vetoed = 0
    ev_sb_vetoed = 0
    ev_preduck_rejected = 0
    ev_allowed_denon = 0
    ev_t2_drops = 0

    for ev in live_events:
        kind = str(ev.get("kind") or "")
        if kind == "ref_veto_rollup":
            active_sec += float(ev.get("activeSec") or 0.0)
            blocked_sec += float(ev.get("blockedSec") or 0.0)
            episodes += int(ev.get("episodes") or 0)
            rollup_vetoed += int(ev.get("vetoedWakes") or 0)
            rollup_allowed += int(ev.get("allowedWakes") or 0)
            rollup_t2_rescues += int(ev.get("tier2RescuesDuringVeto") or 0)
            rollup_t2_drops += int(ev.get("tier2TvDrops") or 0)
            rollup_sb_vetoed += int(ev.get("songBankVetoed") or 0)
            rollup_sb_learned += int(ev.get("songBankLearned") or 0)
            rollup_sb_pending += int(ev.get("songBankPendingAdded") or 0)
            rollup_preduck_rejected += int(ev.get("preduckRejected") or 0)
            b_raw = ev.get("buckets") or {}
            if isinstance(b_raw, dict):
                for k in bucket_keys:
                    buckets[k] += int(b_raw.get(k) or 0)
        elif kind == "wake_tier1":
            if _is_vetoed_wake_event(ev):
                ev_vetoed += 1
                if str(ev.get("reason") or "") == "linein_song_bank_veto" or ev.get("songBankId"):
                    ev_sb_vetoed += 1
                elif str(ev.get("reason") or "") == "preduck_asr_reject":
                    ev_preduck_rejected += 1
            elif ev.get("aecActive"):
                ev_allowed_denon += 1
        elif kind == "utterance" and ev.get("refVetoDropped"):
            ev_t2_drops += 1

    vetoed_wakes = max(ev_vetoed, rollup_vetoed)
    sb_vetoed = max(ev_sb_vetoed, rollup_sb_vetoed)
    preduck_rejected = max(ev_preduck_rejected, rollup_preduck_rejected)
    allowed_wakes = max(ev_allowed_denon, rollup_allowed)
    t2_tv_drops = max(ev_t2_drops, rollup_t2_drops)
    active_min = round(active_sec / 60.0, 2)
    blocked_round = round(blocked_sec, 1)
    duty_pct = round(100.0 * blocked_sec / active_sec, 3) if active_sec > 0.0 else 0.0

    sb_active_total = 0
    sb_pending_total = 0
    proof_clips = 0
    if root_dir is not None:
        meta_p = Path(root_dir) / "ref_song_bank_meta.json"
        if meta_p.is_file():
            try:
                m_obj = json.loads(meta_p.read_text(encoding="utf-8"))
                sb_active_total = len(list(m_obj.get("active") or []))
                sb_pending_total = len(list(m_obj.get("pending") or []))
            except Exception:
                pass
        clip_dir = Path(root_dir) / "veto_clips"
        if clip_dir.is_dir():
            for wav_p in clip_dir.glob("veto_*.wav"):
                if target_date:
                    parts = wav_p.stem.split("_")
                    try:
                        ts_ms = int(parts[1]) if len(parts) >= 2 else 0
                    except ValueError:
                        ts_ms = 0
                    if ts_ms > 0:
                        clip_day = datetime.fromtimestamp(ts_ms / 1000.0).strftime("%Y-%m-%d")
                    else:
                        clip_day = datetime.fromtimestamp(wav_p.stat().st_mtime).strftime("%Y-%m-%d")
                    if clip_day != target_date:
                        continue
                proof_clips += 1

    song_bank_trial: dict[str, Any] = {}
    if root_dir is not None and target_date:
        song_bank_trial = evaluate_song_bank_trial(
            Path(root_dir),
            target_date=target_date,
            mic_profile=mic_profile,
            persist=bool(mic_profile),
        )

    return {
        "activeMin": active_min,
        "activeSec": round(active_sec, 1),
        "blockedSec": blocked_round,
        "dutyCyclePct": duty_pct,
        "episodes": episodes,
        "buckets": buckets,
        "vetoedWakes": vetoed_wakes,
        "allowedDenonWakes": allowed_wakes,
        "tier2RescuesDuringVeto": rollup_t2_rescues,
        "tier2TvDrops": t2_tv_drops,
        "songBankVetoed": sb_vetoed,
        "songBankLearned": rollup_sb_learned,
        "songBankPendingAdded": rollup_sb_pending,
        "songBankActiveTotal": sb_active_total,
        "songBankPendingTotal": sb_pending_total,
        "preduckRejected": preduck_rejected,
        "proofClipCount": proof_clips,
        **({"songBankTrial": song_bank_trial} if song_bank_trial else {}),
    }


def diagnose_audit_after_action(
    summary: dict[str, Any],
    live_events: Sequence[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Cross-reference missed commands and unmatched emits against `voice_events.jsonl` to produce
    a deterministic After-Action Diagnosis and actionable Proposed Modifications."""
    events = list(live_events or [])
    sc = summary.get("scorecard") or {}
    cmds = list(summary.get("commands") or [])
    anomalies = summary.get("anomalies") or {}
    aec_stats = anomalies.get("aecStats") or _compute_aec_stats(events)
    tuning = summary.get("tuning") or {}

    ducks = [ev for ev in events if ev.get("kind") == "wake_tier1" and not _is_vetoed_wake_event(ev)]
    utterances = [ev for ev in events if ev.get("kind") == "utterance"]
    manual_wakes = [ev for ev in events if ev.get("kind") in ("manual_wake", "remote_mic_wake")]
    retry_acks = [ev for ev in events if ev.get("kind") == "ack" and ev.get("keptDuckForRetry")]

    # Assign each wake_tier1 event 1-to-1 to its nearest command (same logic as match_live_events)
    # so a subsequent command's OWW wake cannot bleed onto an earlier missed/TV candidate.
    duck_pairs: list[tuple[int, int, int]] = []
    for ci, c in enumerate(cmds):
        c_ts = int(c.get("ts_ms") or 0)
        for di, ev in enumerate(ducks):
            dt = int(ev.get("tsMs") or 0) - c_ts
            if -2000 <= dt <= 3500:
                duck_pairs.append((abs(dt), ci, di))
    duck_pairs.sort()
    used_ci_duck: set[int] = set()
    used_di_duck: set[int] = set()
    duck_by_cmd: dict[int, dict[str, Any]] = {}
    for _abs_dt, ci, di in duck_pairs:
        if ci in used_ci_duck or di in used_di_duck:
            continue
        used_ci_duck.add(ci)
        used_di_duck.add(di)
        duck_by_cmd[ci] = ducks[di]

    miss_analyses: list[dict[str, Any]] = []
    mods: list[str] = []

    def _add_mod(text: str) -> None:
        clean = str(text or "").strip()
        if clean and clean not in mods:
            mods.append(clean)

    likely_hallucinations = 0
    for ci, c in enumerate(cmds):
        if c.get("status") != "MISSED":
            continue
        ts_ms = int(c.get("ts_ms") or 0)
        clock = str(c.get("clock") or "")
        transcript = str(c.get("transcript") or "")
        mic_db = float(c.get("mic_db") if c.get("mic_db") is not None else -99.0)
        snr_db = float(c.get("snr_db") if c.get("snr_db") is not None else 0.0)
        oww_peak = float(c.get("oww_peak") or 0.0)

        near_duck = duck_by_cmd.get(ci)
        near_idle = [
            ev
            for ev in utterances
            if ev.get("idleDropped") and -1500 <= (_emit_ts_ms(ev) - ts_ms) <= 6000
        ]
        near_rescue_drops = [
            ev
            for ev in utterances
            if ev.get("rescueDropped") and -500 <= (_emit_ts_ms(ev) - ts_ms) <= 6500
        ]
        near_asr_drops = [
            ev
            for ev in utterances
            if ev.get("asrDropped") and -1500 <= (_emit_ts_ms(ev) - ts_ms) <= 7500
        ]

        ev_oww = float((near_duck or {}).get("score") or 0.0)
        eff_oww = max(oww_peak, ev_oww)
        live_thr = float((near_duck or {}).get("threshold") or (summary.get("baselineSweep") or {}).get("wake_threshold") or 0.46)

        if near_idle:
            drop_ev = near_idle[0]
            drop_reason = str(drop_ev.get("reason") or "idle_dropped")
            drop_txt = str(drop_ev.get("transcript") or "").strip()
            followup_drops = [
                ev
                for ev in near_rescue_drops
                if _emit_ts_ms(ev) > _emit_ts_ms(drop_ev)
                and (_emit_ts_ms(ev) - _emit_ts_ms(drop_ev)) <= 4500
                and len(str(ev.get("transcript") or "").split()) <= 8
            ]
            if followup_drops:
                f_txt = str(followup_drops[0].get("transcript") or "").strip()
                category = "split_utterance_idle_drop"
                root_cause = (
                    f"OWW woke cleanly ({eff_oww:.3f}), but end-of-speech silence chopped the fragment "
                    f"{drop_txt!r} -> dropped as {drop_reason}; follow-up {f_txt!r} arrived right after "
                    f"and was dropped by Tier-2 because the mic had already disarmed."
                )
                proposed_fix = (
                    "Consider increasing post-wake end_silence_ms or extending the post-drop local-command "
                    "continuation window if mid-command pauses keep splitting utterances."
                )
                _add_mod(
                    "Review post-wake end-silence tolerance so mid-command pauses or self-corrections don't clip early."
                )
                _add_mod(
                    "Check idle local-command continuation window after high-confidence OWW wakes so split follow-ups aren't dropped."
                )
            else:
                category = "command_grammar_gap_idle_drop"
                root_cause = (
                    f"OWW woke cleanly ({eff_oww:.3f}) and transcribed {drop_txt!r}, but no idle local rule "
                    f"matched it so {drop_reason} silently dropped it."
                )
                proposed_fix = (
                    f"Add idle local-command grammar coverage for {drop_txt!r} (e.g. bare 'resume'/'pause' when no workout is active)."
                )
                _add_mod(
                    "Allow bare 'resume' / 'pause' media control when no workout is active (prevents idle_tv_non_local drops on short retries)."
                )
        elif eff_oww < 0.05 and snr_db < -2.0 and mic_db < -31.0:
            likely_hallucinations += 1
            category = "likely_tv_crosstalk_or_hallucination"
            root_cause = (
                f"Likely background conversation or TV crosstalk / audit prompt bleed (mic {mic_db:.1f} dBFS, SNR {snr_db:.1f} dB, "
                f"OWW peak {eff_oww:.3f}); no live wake trigger occurred."
            )
            proposed_fix = (
                "No live voice change needed — likely background speech or offline audit prompt bleed."
            )
            _add_mod(
                "No live voice change needed for likely background/TV crosstalk picked up by offline audit Whisper."
            )
        elif near_asr_drops:
            asr_ev = near_asr_drops[0]
            asr_reason = str(asr_ev.get("reason") or "asr_dropped")
            asr_txt = str(asr_ev.get("transcript") or "").strip()
            category = "oww_woke_asr_dropped"
            root_cause = (
                f"OWW woke ({eff_oww:.3f}), but Dual-Brain ASR dropped {asr_txt!r} ({asr_reason})."
            )
            proposed_fix = (
                "Review Dual-Brain ASR/arbiter rejection reason and expand command grammar or silence-guard rules if a real command was rejected."
            )
            _add_mod(
                f"Inspect Tier-1 ASR drops ({asr_reason}) so genuine wake-triggered commands aren't silently discarded."
            )
        elif eff_oww >= live_thr or near_duck is not None:
            category = "oww_triggered_not_emitted"
            root_cause = (
                f"OWW peaked at {eff_oww:.3f} (above live wake threshold {live_thr:.2f}) but ASR/pipeline did not emit (check ASR drop, queue delay, or borderline silent verify)."
            )
            proposed_fix = (
                "Check voice_events.jsonl for asrDropped / queue delay or borderline_music_silent_verify around this timestamp."
            )
            _add_mod(
                "Check Tier-1 ASR drop / wake-duck queue latency when OWW triggers above threshold without emitting."
            )
        elif eff_oww >= 0.15:
            category = "oww_below_threshold"
            root_cause = (
                f"OWW peaked at {eff_oww:.3f} (below live wake threshold {live_thr:.2f}) and Tier-2 rescue did not emit."
            )
            proposed_fix = (
                "Enroll 5-10 training reps of the missed phrasing in Wake Studio or nudge wakeThreshold down slightly if false ducks stay 0."
            )
            _add_mod(
                "Add spoken reps of missed wake phrasing in Wake Studio or test a lower wakeThreshold if false ducks remain 0."
            )
        else:
            category = "low_snr_or_weak_aec"
            root_cause = (
                f"Weak acoustic signal or heavy TV masking (mic {mic_db:.1f} dBFS, SNR {snr_db:.1f} dB, "
                f"OWW {eff_oww:.3f})."
            )
            proposed_fix = (
                "Check Denon/Line-In AEC reference level and consider ArmoryClicker push-to-talk during loud surround dialogue."
            )
            _add_mod(
                "Verify Denon Line-In reference levels / ERLE headroom; use ArmoryClicker PTT during heavy TV dialogue."
            )

        miss_analyses.append(
            {
                "clock": clock,
                "transcript": transcript,
                "category": category,
                "owwPeak": round(eff_oww, 3),
                "micDb": round(mic_db, 1),
                "snrDb": round(snr_db, 1),
                "rootCause": root_cause,
                "proposedFix": proposed_fix,
            }
        )

    # Check if any reported "falseEmits" were actually localHandled real gym commands missed by audit Whisper
    unmatched_emit_analyses: list[dict[str, Any]] = []
    likely_real_false_emits = 0
    credited_local_duck_indices: set[int] = set()
    unmatched_duck_indices = [
        di
        for di, ev in enumerate(ducks)
        if di not in used_di_duck
        and not any(abs(int(ev.get("tsMs") or 0) - int(c.get("ts_ms") or 0)) <= 4_000 for c in cmds)
    ]
    for ev in utterances:
        if not ev.get("emitted") or _is_synthetic_button_emit(ev):
            continue
        ts_ms = _emit_ts_ms(ev)
        max_dt = 20_000 if ev.get("localHandled") else 7_500
        if any(-3_000 <= (ts_ms - int(c.get("ts_ms") or 0)) <= max_dt for c in cmds):
            continue
        if _is_near_manual_wake(ev, ts_ms, manual_wakes):
            continue
        if _is_in_retry_window(ts_ms, retry_acks):
            continue
        # Only inspect emits inside the audited workout windows
        windows = summary.get("windows") or []
        if windows and not any(int(w["startMs"]) - 5_000 <= ts_ms <= int(w["endMs"]) + 5_000 for w in windows):
            continue
        txt = str(ev.get("transcript") or "").strip()
        if ev.get("localHandled"):
            likely_real_false_emits += 1
            # Credit any paired Tier-1 wake duck that immediately preceded this real local command
            best_di: int | None = None
            best_dt = 999_999
            for di in unmatched_duck_indices:
                if di in credited_local_duck_indices:
                    continue
                d_ts = int(ducks[di].get("tsMs") or 0)
                dt = ts_ms - d_ts
                if -3_000 <= dt <= 20_000 and abs(dt) < best_dt:
                    best_dt = abs(dt)
                    best_di = di
            if best_di is not None:
                credited_local_duck_indices.add(best_di)
            unmatched_emit_analyses.append(
                {
                    "clock": _fmt_clock(ts_ms),
                    "transcript": txt,
                    "ackText": str(ev.get("ackText") or ""),
                    "category": "likely_real_command_missed_by_audit",
                    "note": "Live pipeline executed a valid local command that offline audit Whisper did not transcribe; credited toward verified catch rate (no live voice fix needed).",
                }
            )
        else:
            unmatched_emit_analyses.append(
                {
                    "clock": _fmt_clock(ts_ms),
                    "transcript": txt,
                    "ackText": str(ev.get("ackText") or ""),
                    "category": "genuine_false_emit",
                    "note": "Non-local utterance emitted without a matching spoken wake command in audit ground truth.",
                }
            )
            _add_mod(
                "Review unmatched false emit transcript and tighten idle-TV / rescue confirmation filters if recurring."
            )

    if aec_stats.get("count", 0) >= 20 and float(aec_stats.get("lineInMedianDb", -99.0)) < -50.0 and float(aec_stats.get("erleP90Db", 0.0)) < 8.0:
        _add_mod(
            f"Weak Line-In AEC reference (median {aec_stats.get('lineInMedianDb', -99.0):.1f} dB, p90 ERLE {aec_stats.get('erleP90Db', 0.0):.1f} dB): verify Denon Zone2/Pre-Out feed level."
        )

    if tuning.get("recommendedDelta"):
        _add_mod(f"Consider bounded config tune: {json.dumps(tuning.get('recommendedDelta'))} ({tuning.get('reason', '')}).")

    raw_total = int(sc.get("totalCommands") or 0)
    raw_landed = int(sc.get("landed") or 0)
    raw_missed = int(sc.get("missed") or 0)
    raw_false_ducks = int(sc.get("falseDucks") or 0)
    raw_false_emits = int(sc.get("falseEmits") or 0)
    credited_local_ducks = len(credited_local_duck_indices)
    adj_total = max(0, raw_total - likely_hallucinations + likely_real_false_emits)
    adj_landed = raw_landed + likely_real_false_emits
    adj_missed = max(0, raw_missed - likely_hallucinations)
    adj_false_ducks = max(0, raw_false_ducks - credited_local_ducks)
    adj_false_emits = max(0, raw_false_emits - likely_real_false_emits)
    adj_rate = round((adj_landed / adj_total) * 100.0, 1) if adj_total else 100.0

    if not mods and adj_missed == 0 and adj_false_emits == 0 and adj_false_ducks == 0:
        if likely_real_false_emits > 0 or likely_hallucinations > 0:
            headline = (
                f"Clean night — verified catch rate {adj_landed}/{adj_total} ({adj_rate:.1f}%) "
                f"after excluding {likely_hallucinations} likely background/prompt hallucination(s) "
                f"and crediting {likely_real_false_emits} local-handled command(s) missed by offline audit Whisper."
            )
        else:
            headline = "Clean night — 100% of spoken wake commands landed with zero false ducks or false emits."
    else:
        headline = (
            f"Verified catch rate {adj_landed}/{adj_total} ({adj_rate:.1f}%) after excluding "
            f"{likely_hallucinations} likely background/prompt hallucination(s) and crediting {likely_real_false_emits} local-handled emit(s)."
        )

    return {
        "headline": headline,
        "missAnalyses": miss_analyses,
        "unmatchedEmitAnalyses": unmatched_emit_analyses,
        "proposedModifications": mods,
        "adjustedScorecard": {
            "realCommandsTotal": adj_total,
            "realCommandsLanded": adj_landed,
            "realCommandsMissed": adj_missed,
            "realHitRatePct": adj_rate,
            "excludedHallucinations": likely_hallucinations,
            "creditedLocalEmits": likely_real_false_emits,
            "creditedLocalDucks": credited_local_ducks,
            "trueFalseDucks": adj_false_ducks,
            "trueFalseEmits": adj_false_emits,
        },
    }


def apply_pending_tune(
    root_dir: Path = DEFAULT_ROOT,
    server_url: str = DEFAULT_SERVER_URL,
) -> dict[str, Any]:
    """Apply `proposedDelta` from `audits/pending_ai_review.json` with rollback snapshot."""
    audits_dir = Path(root_dir) / "audits"
    review_path = audits_dir / "pending_ai_review.json"
    if not review_path.is_file():
        return {"applied": False, "reason": f"No pending_ai_review.json found in {audits_dir}"}

    review = json.loads(review_path.read_text(encoding="utf-8"))
    delta = review.get("proposedDelta") or {}
    if not isinstance(delta, dict) or not delta:
        return {"applied": False, "reason": "No proposedDelta in pending_ai_review.json"}

    base_cfg, _ = fetch_live_voice_config(server_url, root_dir)
    res = apply_safe_tuning(
        root_dir,
        server_url,
        target_date=str(review.get("date") or _default_target_date()),
        previous_cfg=base_cfg,
        delta=delta,
        reason=str(review.get("tuningReason") or "Approved by AI sanity review"),
    )
    review["tuneApplied"] = bool(res.get("applied"))
    review["rollbackFile"] = res.get("rollbackFile", "")
    review["appliedResult"] = res
    review_path.write_text(json.dumps(review, indent=2), encoding="utf-8")
    return res


def set_review_verdict(
    *,
    root_dir: Path = DEFAULT_ROOT,
    verdict_title: str,
    verdict_body: str,
    verdict_tags: str = "microphone,white_check_mark",
) -> dict[str, Any]:
    """Update `pending_morning_notify.json` with the AI sanity verdict and archive `pending_ai_review.json`."""
    audits_dir = Path(root_dir) / "audits"
    audits_dir.mkdir(parents=True, exist_ok=True)
    notify_path = audits_dir / "pending_morning_notify.json"
    review_path = audits_dir / "pending_ai_review.json"

    review_data: dict[str, Any] = {}
    if review_path.is_file():
        try:
            review_data = json.loads(review_path.read_text(encoding="utf-8"))
        except Exception:
            review_data = {}

    date_str = str(review_data.get("date") or _default_target_date())
    report_path = str(review_data.get("reportMd") or (audits_dir / f"{date_str}_voice_audit.md"))
    report_slug = _report_slug_from_path(report_path, date_str)
    tailnet_url, lan_url = build_audit_report_urls(report_slug)

    payload: dict[str, Any] = {}
    if notify_path.is_file():
        try:
            payload = json.loads(notify_path.read_text(encoding="utf-8"))
        except Exception:
            payload = {}

    clean_body = re.sub(r"\n?Report:\s*\S+\.md\s*$", "", verdict_body.strip(), flags=re.IGNORECASE).strip()
    raw_click = str(payload.get("clickUrl") or "").strip()
    click_url = lan_url if (not raw_click or "optiplex.tail985e99.ts.net" in raw_click) else raw_click
    raw_actions = str(payload.get("actions") or "").strip()
    actions_hdr = _ntfy_actions_for_report(tailnet_url, lan_url) if (not raw_actions or "optiplex.tail985e99.ts.net" in raw_actions) else raw_actions
    payload.update(
        {
            "date": payload.get("date") or date_str,
            "queuedAt": payload.get("queuedAt") or datetime.now().isoformat(timespec="seconds"),
            "reviewedAt": datetime.now().isoformat(timespec="seconds"),
            "title": verdict_title.strip(),
            "message": clean_body,
            "tags": (verdict_tags or "microphone,white_check_mark").strip(),
            "priority": payload.get("priority") or "default",
            "clickUrl": click_url,
            "actions": actions_hdr,
            "reportPath": payload.get("reportPath") or report_path,
        }
    )
    notify_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    archived_path = ""
    if review_path.is_file():
        review_data["reviewed"] = True
        review_data["reviewedAt"] = payload["reviewedAt"]
        review_data["verdictTitle"] = payload["title"]
        review_data["verdictBody"] = payload["message"]
        dest = audits_dir / f"reviewed_{date_str}.json"
        dest.write_text(json.dumps(review_data, indent=2), encoding="utf-8")
        review_path.unlink(missing_ok=True)
        archived_path = str(dest)

    return {
        "ok": True,
        "notifyPath": str(notify_path),
        "archivedReviewPath": archived_path,
        "title": payload["title"],
    }


def render_markdown_report(summary: dict[str, Any]) -> str:
    """Format a clean, scannable Markdown after-action report."""
    date_str = summary["date"]
    sc = summary["scorecard"]
    base = summary["baselineSweep"]
    lb = summary["leaderboard"][:10]
    cmds = summary["commands"]
    tuning = summary.get("tuning") or {}
    wake_words = summary.get("wakeWords") or []
    landed_str = (
        f"{sc['landed']}/{sc['totalCommands']} ({sc['hitRatePct']:.1f}%)"
        if sc["totalCommands"] > 0
        else "0/0 (n/a)"
    )
    tier1_str = (
        f"{sc['tier1Hits']}/{sc['totalCommands']} ({sc['tier1RatePct']:.1f}%)"
        if sc["totalCommands"] > 0
        else "0/0 (n/a)"
    )

    lines: list[str] = [
        f"# Armory Voice Overnight Audit — {date_str}",
        "",
        f"- **Generated:** `{summary['generatedAt']}` (`{summary['elapsedSec']:.1f}s` on `{summary['whisperDevice']}`)",
        f"- **Audio Dissected:** `{summary['audioMinutes']:.1f} min` across `{len(summary['windows'])}` window(s) | Paired Line-In Ref: `{summary['refCoveragePct']:.1f}%`",
        f"- **Wake Word(s) Audited:** {', '.join(f'`{w}`' for w in wake_words) if wake_words else '`hey armory`'}",
        f"- **Scorecard Source:** `{sc['source']}`",
        "",
        "## Live Performance Scorecard",
        "",
        "| Metric | Result |",
        "| :--- | :--- |",
        f"| **Spoken Commands Found** | `{sc['totalCommands']}` |",
        f"| **Total Landed** | **`{landed_str}`** |",
        f"| **Tier-1 Instant Duck (OWW)** | `{tier1_str}` |",
        f"| **Tier-2 Silent Rescue / AEC-VAD** | `{sc['tier2Hits']}` |",
        f"| **Missed Commands** | `{sc['missed']}` |",
        f"| **False Ducks / False Emits** | `{sc['falseDucks']}` / `{sc['falseEmits']}` |",
    ]
    if int(sc.get("btButtonEmits") or 0) > 0:
        lines.append(f"| **Clicker Button Emits (excluded from false)** | `{sc['btButtonEmits']}` |")
    if int(sc.get("manualWakeEmits") or 0) > 0:
        lines.append(f"| **Manual-Wake (Push-to-Talk) Emits** | `{sc['manualWakeEmits']}` |")
    lines.extend([
        f"| **Composite Score** | `{sc['score']:.1f}` |",
        "",
    ])

    if tuning.get("applied"):
        lines += [
            "## Auto-Applied Safe Tuning (Revertible)",
            "",
            f"- **Reason:** {tuning.get('reason', '')}",
            f"- **Applied Delta:** `{json.dumps(tuning.get('delta', {}))}` (via `{tuning.get('via', '')}`)",
            f"- **1-Command Rollback:** `C:\\Python314\\python.exe server\\armory_cam\\nightly_voice_audit.py --rollback \"{tuning.get('rollbackFile', '')}\"`",
            "",
        ]
    elif tuning.get("proposed") and tuning.get("recommendedDelta"):
        lines += [
            "## Proposed Safe Tuning (Pending AI Review)",
            "",
            f"- **Status:** Queued for pre-07:30 sanity review — {tuning.get('reason', '')}",
            f"- **Proposed Delta:** `{json.dumps(tuning.get('recommendedDelta', {}))}`",
            "",
        ]
    else:
        lines += [
            "## Tuning Decision",
            "",
            f"- **Status:** No config change applied — {tuning.get('reason', 'Auto-apply not enabled')}",
            "",
        ]

    anomalies = summary.get("anomalies") or {}
    if anomalies.get("needsReview"):
        aec_s = anomalies.get("aecStats") or {}
        lines += [
            "## Anomalies & Review Status",
            "",
            "- **Status:** Flagged for pre-07:30 Antigravity sanity review",
            f"- **Reasons:** {'; '.join(anomalies.get('reasons') or [])}",
        ]
        if aec_s.get("count"):
            lines.append(
                f"- **Live AEC Stats:** `{aec_s.get('count')}` active logs | "
                f"Line-In median `{aec_s.get('lineInMedianDb', -99.0):.1f} dB` (p90 `{aec_s.get('lineInP90Db', -99.0):.1f} dB`) | "
                f"ERLE median `{aec_s.get('erleMedianDb', 0.0):.1f} dB` (p90 `{aec_s.get('erleP90Db', 0.0):.1f} dB`)"
            )
        lines.append("")

    after_action = summary.get("afterAction") or {}
    miss_analyses = list(after_action.get("missAnalyses") or [])
    unmatched_emits = list(after_action.get("unmatchedEmitAnalyses") or [])
    proposed_mods = list(after_action.get("proposedModifications") or [])
    if after_action or miss_analyses or proposed_mods:
        lines += [
            "## After-Action Diagnosis & Proposed Modifications",
            "",
        ]
        if after_action.get("headline"):
            lines.append(f"- **Summary:** {after_action['headline']}")
        for m in miss_analyses:
            lines.append(
                f"- **Miss `{m.get('clock', '')}` (`{m.get('category', '')}`):** {m.get('rootCause', '')} "
                f"*Fix:* {m.get('proposedFix', '')}"
            )
        for u in unmatched_emits:
            lines.append(
                f"- **Unmatched Emit `{u.get('clock', '')}` (`{u.get('category', '')}`):** "
                f"`{u.get('transcript', '')}` — {u.get('note', '')}"
            )
        if proposed_mods:
            lines.append("")
            lines.append("### Proposed Modifications")
            for idx, mod in enumerate(proposed_mods, 1):
                lines.append(f"{idx}. {mod}")
        lines.append("")

    # Missed commands callout
    missed_cmds = [c for c in cmds if c.get("status") == "MISSED"]
    if missed_cmds:
        lines += [
            "## Missed Commands Dissection",
            "",
            "| Clock | Offset | Mic dB | Bg dB | Ref dB | OWW Peak | Spoken Transcript |",
            "| :--- | ---: | ---: | ---: | ---: | ---: | :--- |",
        ]
        for c in missed_cmds:
            lines.append(
                f"| `{c['clock']}` | `{c['offset_sec']:.1f}s` | `{c['mic_db']:.1f}` | `{c['bg_db']:.1f}` | "
                f"`{c['ref_db']:.1f}` | `{c['oww_peak']:.3f}` | {c['transcript']} |"
            )
        lines.append("")

    # Full command table
    lines += [
        "## All Dissected Commands",
        "",
        "| Clock | Status | Mic / Ref dB | OWW Peak | Spoken Transcript | Live Matched |",
        "| :--- | :--- | :--- | ---: | :--- | :--- |",
    ]
    if cmds:
        for c in cmds:
            m_txt = str(c.get("matched_transcript") or "—")
            if len(m_txt) > 96:
                m_txt = m_txt[:93] + "..."
            lines.append(
                f"| `{c['clock']}` | `{c['status']}` | `{c['mic_db']:.1f} / {c['ref_db']:.1f}` | "
                f"`{c['oww_peak']:.3f}` | {c['transcript']} | {m_txt} |"
            )
    else:
        lines.append("| — | — | — | — | *(No wake-word commands detected)* | — |")
    lines.append("")

    # Parameter sweep leaderboard
    lines += [
        "## Real-World Parameter Sweep Leaderboard (Top 10)",
        "",
        f"- **Baseline:** `{base['label']}` → Score `{base['score']:.1f}` (`{base['landed']}/{base['total_commands']}`, Tier-1 `{base['tier1_hits']}`, False Ducks `{base['false_ducks']}`, False Emits `{base['false_emits']}`)",
        "",
        "| Rank | Candidate | Landed | Tier-1 | Tier-2 | False Ducks | False Emits | Score |",
        "| ---: | :--- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for idx, r in enumerate(lb, 1):
        tag = " **(live)**" if r.get("is_baseline") else (" *(alt wake)*" if not r.get("auto_apply_eligible") else "")
        lines.append(
            f"| {idx} | `{r['label']}`{tag} | `{r['landed']}/{r['total_commands']}` | `{r['tier1_hits']}` | "
            f"`{r['tier2_hits']}` | `{r['false_ducks']}` | `{r['false_emits']}` | **{r['score']:.1f}** |"
        )
    lines.append("")
    veto_sum = summary.get("lineInVeto") or {}
    sb_trial = veto_sum.get("songBankTrial") or {}
    if (
        float(veto_sum.get("activeMin") or 0.0) > 0.0
        or int(veto_sum.get("vetoedWakes") or 0) > 0
        or int(veto_sum.get("tier2TvDrops") or 0) > 0
        or int(veto_sum.get("episodes") or 0) > 0
        or int(veto_sum.get("songBankLearned") or 0) > 0
        or int(veto_sum.get("songBankActiveTotal") or 0) > 0
        or int(veto_sum.get("preduckRejected") or 0) > 0
        or bool(sb_trial.get("reviewDue"))
    ):
        buckets = veto_sum.get("buckets") or {}
        lines += [
            "## Line-In Veto Audit",
            "",
            "| Metric | Value |",
            "| :--- | :--- |",
            f"| **Active Denon Audio** | `{float(veto_sum.get('activeMin') or 0.0):.1f} min` |",
            f"| **Blocked Time / Duty Cycle** | `{float(veto_sum.get('blockedSec') or 0.0):.1f} s` (`{float(veto_sum.get('dutyCyclePct') or 0.0):.3f}%`) |",
            f"| **Tier-1 Wakes Vetoed / Allowed** | `{int(veto_sum.get('vetoedWakes') or 0)}` vetoed / `{int(veto_sum.get('allowedDenonWakes') or 0)}` allowed |",
            f"| **Tier-2 Rescues / TV Drops** | `{int(veto_sum.get('tier2RescuesDuringVeto') or 0)}` rescued / `{int(veto_sum.get('tier2TvDrops') or 0)}` TV-dropped |",
            f"| **Song Bank Vetoed / Learned** | `{int(veto_sum.get('songBankVetoed') or 0)}` vetoed / `+{int(veto_sum.get('songBankLearned') or 0)}` learned (`{int(veto_sum.get('songBankPendingAdded') or 0)}` staged) |",
            f"| **Song Bank Inventory** | `{int(veto_sum.get('songBankActiveTotal') or 0)}` active / `{int(veto_sum.get('songBankPendingTotal') or 0)}` pending |",
        ]
        if int(veto_sum.get("preduckRejected") or 0) > 0:
            lines.append(
                f"| **Pre-Duck ASR Gate** | `{int(veto_sum.get('preduckRejected') or 0)}` borderline music wakes rejected |"
            )
        if sb_trial:
            due_tag = " — **REVIEW DUE**" if sb_trial.get("reviewDue") else ""
            lines.append(
                f"| **Song Bank 21-Day Trial** | `{sb_trial.get('micProfile', 'default')}`: "
                f"Day `{int(sb_trial.get('daysElapsed') or 0)}/{int(sb_trial.get('trialDays') or 21)}` "
                f"(due `{sb_trial.get('dueDate', '')}`) — "
                f"`{int(sb_trial.get('profileActive') or 0)}` active / "
                f"`{int(sb_trial.get('profilePending') or 0)}` pending / "
                f"`{int(sb_trial.get('profileTotalHits') or 0)}` vetoes prevented ({sb_trial.get('verdict', 'in_progress')}){due_tag} |"
            )
        lines += [
            f"| **Stereo Proof Clips (`veto_clips/`)** | `{int(veto_sum.get('proofClipCount') or 0)}` |",
            "",
            "| `ref_oww` Threshold | Episodes |",
            "| :--- | ---: |",
        ]
        for k in ("0.10", "0.15", "0.20", "0.35", "0.50"):
            lines.append(f"| `>= {k}` | `{int(buckets.get(k) or 0)}` |")
        lines.append("")
    if summary.get("asrShadow"):
        lines.extend(render_shadow_markdown(summary["asrShadow"]))
    return "\n".join(lines)


def build_morning_ntfy_payload(summary: dict[str, Any], md_path: Path) -> dict[str, str]:
    """Compose a concise mobile push digest with clickable web After-Action Report links (never bare `.md`)."""
    date_str = summary["date"]
    sc = summary["scorecard"]
    tuning = summary.get("tuning") or {}
    after_action = summary.get("afterAction") or {}
    adj = after_action.get("adjustedScorecard") or {}
    miss_analyses = list(after_action.get("missAnalyses") or [])
    proposed_mods = list(after_action.get("proposedModifications") or [])
    missed_cmds = [c for c in summary.get("commands") or [] if c.get("status") == "MISSED"]

    report_slug = _report_slug_from_path(md_path, date_str)
    tailnet_url, lan_url = build_audit_report_urls(report_slug)
    actions_hdr = _ntfy_actions_for_report(tailnet_url, lan_url)

    extra_bits: list[str] = []
    if int(sc.get("btButtonEmits") or 0) > 0:
        extra_bits.append(f"Clicker: {sc['btButtonEmits']}")
    if int(sc.get("manualWakeEmits") or 0) > 0:
        extra_bits.append(f"Push-to-talk: {sc['manualWakeEmits']}")
    extra_suffix = f" ({', '.join(extra_bits)})" if extra_bits else ""

    disp_total = int(adj.get("realCommandsTotal", sc["totalCommands"])) if adj else int(sc["totalCommands"])
    disp_landed = int(adj.get("realCommandsLanded", sc["landed"])) if adj else int(sc["landed"])
    disp_missed = int(adj.get("realCommandsMissed", sc["missed"])) if adj else int(sc["missed"])
    disp_pct = float(adj.get("realHitRatePct", sc["hitRatePct"])) if adj else float(sc["hitRatePct"])
    disp_fd = int(adj["trueFalseDucks"]) if adj and adj.get("trueFalseDucks") is not None else int(sc["falseDucks"])
    disp_fe = int(adj["trueFalseEmits"]) if adj and adj.get("trueFalseEmits") is not None else int(sc["falseEmits"])

    if disp_total == 0:
        title = f"Armory Voice Audit ({date_str}): 0 wake cmds"
        parts = [
            f"No wake-word commands found — False ducks/emits: {disp_fd}/{disp_fe}{extra_suffix}."
        ]
    else:
        title = f"Armory Voice Audit ({date_str}): {disp_landed}/{disp_total} ({disp_pct:.0f}%)"
        parts = [
            f"Landed {disp_landed}/{disp_total} ({disp_pct:.1f}%) — "
            f"Tier-1 duck: {sc['tier1Hits']}, Tier-2 rescue: {sc['tier2Hits']}, "
            f"False ducks/emits: {disp_fd}/{disp_fe}{extra_suffix}."
        ]
    if miss_analyses:
        diag_txt = "; ".join(f"{m['clock']} ({m['category']})" for m in miss_analyses[:3])
        parts.append(f"Miss causes: {diag_txt}")
    elif missed_cmds:
        m_txt = "; ".join(f"{c['clock']} '{c['transcript'][:42]}' ({c['mic_db']:.0f} dB)" for c in missed_cmds[:3])
        parts.append(f"Missed: {m_txt}")
    if proposed_mods:
        parts.append(f"Proposed fix: {proposed_mods[0]}")
    shadow = summary.get("asrShadow") or {}
    if int(shadow.get("spokenCount") or 0) >= 3:
        bm = ((shadow.get("models") or {}).get("base") or {})
        sv = shadow.get("saves") or {}
        parts.append(
            f"Dual-Brain ({shadow['spokenCount']} clips): base+Para {bm.get('firstTryStage1Pct', 0.0):.0f}% 1st-try "
            f"({bm.get('medianMs', 0)}ms), {bm.get('wrongSetCount', 0)} wrong; "
            f"saves: Para={sv.get('parakeet', 0)}, MK2={sv.get('mk2Nlms', 0)}, Kim={sv.get('kimAi', 0)}, PC={sv.get('powerconf', 0)}."
        )
    if tuning.get("applied"):
        parts.append(f"Auto-tuned: {json.dumps(tuning.get('delta', {}))} (rollback saved).")
    elif tuning.get("proposed") and tuning.get("recommendedDelta"):
        parts.append(f"Proposed tune (pending review): {json.dumps(tuning.get('recommendedDelta', {}))}.")
    else:
        # Check if an alt wake model beat baseline meaningfully (only when sample >= 3 commands)
        alt_best = (
            next(
                (r for r in summary.get("leaderboard") or [] if not r.get("auto_apply_eligible") and r["score"] > summary["baselineSweep"]["score"] + 5.0),
                None,
            )
            if int(sc["totalCommands"]) >= 3
            else None
        )
        if alt_best is not None:
            parts.append(f"Tip: {alt_best['wake_model']} scored {alt_best['score']:.1f} vs {summary['baselineSweep']['score']:.1f}.")
        elif not proposed_mods:
            parts.append("Settings unchanged (already optimal).")
    sb_trial = ((summary.get("lineInVeto") or {}).get("songBankTrial") or {})
    if sb_trial.get("reviewDue"):
        parts.append(
            f"21-day Song Bank audit due ({sb_trial.get('micProfile', 'default')}): "
            f"{int(sb_trial.get('profileActive') or 0)} active, "
            f"{int(sb_trial.get('profilePending') or 0)} pending, "
            f"{int(sb_trial.get('profileTotalHits') or 0)} vetoes prevented — {sb_trial.get('verdict', 'review')}."
        )
    parts.append("Tap notification to open full After-Action Report.")

    tags = "white_check_mark,microphone" if disp_missed == 0 and disp_fe == 0 and disp_fd == 0 else "microphone,bar_chart"
    priority = "default"
    return {
        "date": date_str,
        "queuedAt": datetime.now().isoformat(timespec="seconds"),
        "title": title,
        "message": "\n".join(parts),
        "tags": tags,
        "priority": priority,
        "clickUrl": lan_url,
        "actions": actions_hdr,
        "reportPath": str(md_path),
    }


def deliver_pending_notification(
    root_dir: Path = DEFAULT_ROOT,
    ntfy_script: Path = DEFAULT_NTFY_SCRIPT,
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Send queued `audits/pending_morning_notify.json` via `send_ntfy.py` and clear on success."""
    pending_path = Path(root_dir) / "audits" / "pending_morning_notify.json"
    if not pending_path.is_file():
        return {"sent": False, "reason": "No pending morning notification (rest day or already delivered)."}

    payload = json.loads(pending_path.read_text(encoding="utf-8"))
    if dry_run:
        return {"sent": False, "dryRun": True, "payload": payload}

    if not Path(ntfy_script).is_file():
        raise FileNotFoundError(f"ntfy script not found: {ntfy_script}")

    report_slug = _report_slug_from_path(payload.get("reportPath"), str(payload.get("date") or ""))
    tailnet_url, lan_url = build_audit_report_urls(report_slug)
    raw_click = str(payload.get("clickUrl") or "").strip()
    click_url = lan_url if (not raw_click or "optiplex.tail985e99.ts.net" in raw_click) else raw_click
    raw_actions = str(payload.get("actions") or "").strip()
    actions_hdr = _ntfy_actions_for_report(tailnet_url, lan_url) if (not raw_actions or "optiplex.tail985e99.ts.net" in raw_actions) else raw_actions

    cmd = [
        sys.executable,
        str(ntfy_script),
        "--title",
        str(payload.get("title") or "Armory Voice Audit"),
        "--message",
        str(payload.get("message") or ""),
        "--priority",
        str(payload.get("priority") or "default"),
        "--tags",
        str(payload.get("tags") or "microphone"),
    ]
    if click_url:
        cmd.extend(["--url", click_url])
    if actions_hdr:
        cmd.extend(["--actions", actions_hdr])
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=25)
    if res.returncode != 0:
        raise RuntimeError(f"send_ntfy.py failed (rc={res.returncode}): {res.stderr or res.stdout}")
    pending_path.unlink(missing_ok=True)
    return {"sent": True, "title": payload.get("title"), "stdout": res.stdout.strip()}


# ---------------------------------------------------------------------------
# 7. End-to-End Audit Orchestrator & CLI
# ---------------------------------------------------------------------------

def run_audit(
    *,
    target_date: str,
    root_dir: Path = DEFAULT_ROOT,
    backup_path: Path | None = DEFAULT_BACKUP,
    server_url: str = DEFAULT_SERVER_URL,
    whisper_model_name: str = "medium.en",
    pair_dir: Path | None = None,
    auto_apply: bool = False,
    propose_only: bool = False,
    queue_notify: bool = True,
    max_minutes: float = 0.0,
    sweep_quick: bool = False,
    force_sweep: bool = False,
    wake_word_override: str = "",
) -> dict[str, Any]:
    """Execute the full overnight voice dissection, sweep, reporting, and optional safe apply."""
    t0 = time.monotonic()
    log = logging.getLogger("armory-voice-audit")
    root_dir = Path(root_dir)
    audits_dir = root_dir / "audits"
    audits_dir.mkdir(parents=True, exist_ok=True)
    models_dir = root_dir / "models"

    base_cfg, cfg_src = fetch_live_voice_config(server_url, root_dir)
    base_over_sub = float(base_cfg.get("aecResOverSub", 1.00) or 1.00)
    base_g_min = float(base_cfg.get("aecResGMin", 0.20) or 0.20)
    live_mic_profile = _norm_mic_profile(str(base_cfg.get("deviceMatch") or "PowerConf S330"))

    # 1. Load audio (either direct --pair-dir or detected workout windows for target_date)
    windows_meta: list[dict[str, Any]] = []
    if pair_dir is not None:
        mic_16k, ref_16k, win_start_ms, ref_cov, label = load_pair_dir_16k(Path(pair_dir))
        if max_minutes > 0.0:
            cap = int(round(max_minutes * 60.0 * SAMPLE_RATE_16K))
            mic_16k = mic_16k[:cap]
            ref_16k = ref_16k[:cap]
        win_end_ms = win_start_ms + int(round(mic_16k.size * 1000.0 / SAMPLE_RATE_16K))
        windows_meta.append(
            {
                "startMs": win_start_ms,
                "endMs": win_end_ms,
                "startClock": _fmt_clock(win_start_ms),
                "endClock": _fmt_clock(win_end_ms),
                "durationSec": round(mic_16k.size / float(SAMPLE_RATE_16K), 1),
                "sources": ["pair_dir"],
                "label": label,
            }
        )
        all_mic = [(win_start_ms, mic_16k, ref_16k, ref_cov)]
        live_events: list[dict[str, Any]] = []
        report_slug = f"{target_date}_{re.sub(r'[^a-zA-Z0-9_-]+', '_', label)}"
    else:
        wins = detect_workout_windows(target_date, root_dir=root_dir, backup_path=backup_path)
        if not wins:
            sb_trial = evaluate_song_bank_trial(
                root_dir,
                target_date=target_date,
                mic_profile=live_mic_profile,
                persist=True,
                mark_reminded=bool(queue_notify),
            )
            if queue_notify and sb_trial.get("firstReminderDue"):
                report_slug = f"{target_date}_song_bank"
                md_path = audits_dir / f"{report_slug}_voice_audit.md"
                md_lines = [
                    f"# Armory 21-Day Song Bank Audit Due ({target_date})",
                    "",
                    f"- **Mic Profile:** `{sb_trial['micProfile']}`",
                    f"- **Trial Window:** `{sb_trial['startedAt']}` to `{sb_trial['dueDate']}` (Day `{sb_trial['daysElapsed']}/{sb_trial['trialDays']}`)",
                    f"- **Inventory:** `{sb_trial['profileActive']}` active / `{sb_trial['profilePending']}` pending / `{sb_trial['profileTotalHits']}` vetoes prevented",
                    f"- **Verdict:** `{sb_trial['verdict']}`",
                    "",
                ]
                md_path.write_text("\n".join(md_lines), encoding="utf-8")
                tailnet_url, lan_url = build_audit_report_urls(report_slug)
                pending_p = audits_dir / "pending_morning_notify.json"
                ntfy_payload = {
                    "date": target_date,
                    "queuedAt": datetime.now().isoformat(timespec="seconds"),
                    "title": f"Armory 21-Day Song Bank Audit Due ({sb_trial['micProfile']})",
                    "message": (
                        f"Day {sb_trial['daysElapsed']}/{sb_trial['trialDays']} ({sb_trial['startedAt']}..{sb_trial['dueDate']}): "
                        f"{sb_trial['profileActive']} active, {sb_trial['profilePending']} pending, "
                        f"{sb_trial['profileTotalHits']} vetoes prevented ({sb_trial['verdict']})."
                    ),
                    "tags": "microphone,bar_chart",
                    "priority": "default",
                    "clickUrl": tailnet_url,
                    "actions": _ntfy_actions_for_report(tailnet_url, lan_url),
                    "reportPath": str(md_path),
                }
                pending_p.write_text(json.dumps(ntfy_payload, indent=2), encoding="utf-8")
            log.info("Rest day — no strength workout detected for %s; skipping.", target_date)
            return {
                "skipped": True,
                "date": target_date,
                "reason": "Rest day — no strength workout detected.",
                "songBankTrial": sb_trial,
            }
        all_mic = []
        live_events = []
        remaining_samples = int(round(max_minutes * 60.0 * SAMPLE_RATE_16K)) if max_minutes > 0.0 else 0
        for w in wins:
            mic_w, ref_w, n_aud, n_ref, ref_cov = load_window_audio_16k(root_dir, w.start_ms, w.end_ms)
            if n_aud == 0 or mic_w.size < SAMPLE_RATE_16K:
                continue
            if remaining_samples > 0:
                if mic_w.size > remaining_samples:
                    mic_w = mic_w[:remaining_samples]
                    ref_w = ref_w[:remaining_samples]
                remaining_samples = max(0, remaining_samples - mic_w.size)
            all_mic.append((w.start_ms, mic_w, ref_w, ref_cov))
            live_events.extend(load_voice_events(root_dir, w.start_ms - 5_000, w.end_ms + 5_000))
            windows_meta.append(
                {
                    "startMs": w.start_ms,
                    "endMs": w.end_ms,
                    "startClock": _fmt_clock(w.start_ms),
                    "endClock": _fmt_clock(w.end_ms),
                    "durationSec": round(mic_w.size / float(SAMPLE_RATE_16K), 1),
                    "sources": w.sources,
                    "label": w.label,
                    "audSegments": n_aud,
                    "refSegments": n_ref,
                    "refCoveragePct": round(ref_cov * 100.0, 1),
                }
            )
            if max_minutes > 0.0 and remaining_samples <= 0:
                break
        if not all_mic:
            day_clips = load_day_clicker_clips(root_dir, target_date) if pair_dir is None else []
            if not day_clips:
                log.info("Workout found on %s, but no audio_tapes segments exist; skipping.", target_date)
                return {
                    "skipped": True,
                    "date": target_date,
                    "reason": "No audio tape segments available for detected workout window(s).",
                }
            log.info(
                "No audio_tapes segments for %s, running Dual-Brain clicker shadow audit on %d clip(s)...",
                target_date,
                len(day_clips),
            )
            day_start_ms, day_end_ms = _day_bounds_ms(target_date)
            live_events = load_voice_events(root_dir, day_start_ms, day_end_ms)
            asr_shadow = run_clicker_shadow_audit(
                root_dir=root_dir,
                target_date=target_date,
                live_events=live_events,
                heavy_whisper=None,
                fast_whisper=None,
                dry_run=not queue_notify,
            )
            audit_wake_words = (
                normalize_audit_wake_words([wake_word_override])
                if wake_word_override.strip()
                else collect_day_wake_words(base_cfg, live_events)
            )
            bt_cnt = sum(
                1
                for ev in live_events
                if ev.get("kind") == "utterance" and ev.get("emitted") and _is_synthetic_button_emit(ev)
            )
            mw_cnt = sum(
                1
                for ev in live_events
                if ev.get("kind") == "utterance" and ev.get("emitted") and not _is_synthetic_button_emit(ev)
                and _is_near_manual_wake(
                    ev,
                    _emit_ts_ms(ev),
                    [e for e in live_events if e.get("kind") in ("manual_wake", "remote_mic_wake")],
                )
            )
            base_w_model = resolve_oww_model_name(str(base_cfg.get("wakeWord") or "hey armory"))
            baseline_cand = CandidateResult(
                label=f"{base_w_model} thr={float(base_cfg.get('wakeThreshold') or 0.46):.2f}",
                wake_word=str(base_cfg.get("wakeWord") or "hey armory"),
                wake_model=base_w_model,
                wake_threshold=float(base_cfg.get("wakeThreshold") or 0.46),
                rescue_threshold=float(base_cfg.get("rescueThreshold") or 0.10),
                aec_res_over_sub=base_over_sub,
                aec_res_g_min=base_g_min,
                aec_vad_threshold=float(base_cfg.get("aecVadThreshold") or 0.42),
                total_commands=0,
                landed=0,
                tier1_hits=0,
                tier2_hits=0,
                missed=0,
                false_ducks=0,
                false_emits=0,
                score=100.0,
                is_baseline=True,
                auto_apply_eligible=False,
            )
            scorecard = {
                "source": "clicker_shadow_only (no audio_tapes for date)",
                "totalCommands": 0,
                "landed": 0,
                "tier1Hits": 0,
                "tier2Hits": 0,
                "missed": 0,
                "falseDucks": 0,
                "falseEmits": 0,
                "btButtonEmits": bt_cnt,
                "manualWakeEmits": mw_cnt,
                "hitRatePct": 100.0,
                "tier1RatePct": 100.0,
                "score": 100.0,
            }
            summary: dict[str, Any] = {
                "skipped": False,
                "date": target_date,
                "generatedAt": datetime.now().isoformat(timespec="seconds"),
                "elapsedSec": round(time.monotonic() - t0, 1),
                "whisperModel": whisper_model_name,
                "whisperDevice": "sequential",
                "configSource": cfg_src,
                "wakeWords": audit_wake_words,
                "audioMinutes": 0.0,
                "refCoveragePct": 0.0,
                "windows": [],
                "scorecard": scorecard,
                "baselineSweep": asdict(baseline_cand),
                "leaderboard": [asdict(baseline_cand)],
                "commands": [],
                "tuning": {"applied": False, "proposed": False, "reason": "Clicker-shadow-only day (no room audio tapes).", "recommendedDelta": {}},
                "lineInVeto": summarize_linein_veto_events(live_events, root_dir=root_dir, target_date=target_date),
                **({"asrShadow": asr_shadow} if int(asr_shadow.get("clipCount") or 0) > 0 else {}),
            }
            anomaly_info = assess_audit_anomalies(summary, live_events)
            summary["anomalies"] = anomaly_info
            summary["afterAction"] = diagnose_audit_after_action(summary, live_events)
            md_path = audits_dir / f"{target_date}_voice_audit.md"
            json_path = audits_dir / f"{target_date}_voice_audit.json"
            md_path.write_text(render_markdown_report(summary), encoding="utf-8")
            json_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
            summary["reportMd"] = str(md_path)
            summary["reportJson"] = str(json_path)
            if queue_notify:
                pending_p = audits_dir / "pending_morning_notify.json"
                ntfy_payload = build_morning_ntfy_payload(summary, md_path)
                pending_p.write_text(json.dumps(ntfy_payload, indent=2), encoding="utf-8")
                summary["pendingNotify"] = str(pending_p)
            return summary
        report_slug = target_date

    # Concatenate windows cleanly with 3.0s silence separators for unified streaming sweep
    sep = np.zeros(3 * SAMPLE_RATE_16K, dtype=np.float32)
    mic_parts: list[np.ndarray] = []
    ref_parts: list[np.ndarray] = []
    window_offsets: list[tuple[int, int, int]] = []  # (sample_offset, win_start_ms, length)
    cursor = 0
    for idx, (w_start, m_w, r_w, _rcov) in enumerate(all_mic):
        if idx > 0:
            mic_parts.append(sep)
            ref_parts.append(sep)
            cursor += sep.size
        window_offsets.append((cursor, w_start, int(m_w.size)))
        mic_parts.append(m_w)
        ref_parts.append(r_w)
        cursor += int(m_w.size)

    mic_cat = np.concatenate(mic_parts).astype(np.float32, copy=False)
    ref_cat = np.concatenate(ref_parts).astype(np.float32, copy=False)
    n_blk = ref_cat.size // 512
    overall_ref_cov = (
        float(np.mean(np.sqrt(np.mean(ref_cat[: n_blk * 512].reshape(n_blk, 512) ** 2, axis=1)) >= 0.00025))
        if n_blk > 0
        else 0.0
    )

    # 2. Sequential GPU discipline: load offline heavy Whisper for ground-truth dissection ONLY,
    #    then unload before loading fast small.en so GTX 1650 (4 GB VRAM) never OOMs alongside :8766.
    _register_cuda_dll_dirs()
    import torch

    # 3. Run baseline AEC once for ground-truth dissection (when paired ref exists)
    if overall_ref_cov >= 0.02:
        lin_cat, cln_cat, act_cat = run_aec_offline(
            mic_cat, ref_cat, res_over_sub=base_over_sub, res_g_min=base_g_min
        )
    else:
        lin_cat = mic_cat
        cln_cat = None
        act_cat = None

    # 4. Ground-truth spoken command dissection per window
    log.info("Loading offline Whisper model %s...", whisper_model_name)
    heavy_whisper, heavy_dev = _load_whisper_model(whisper_model_name)
    audit_wake_words = (
        normalize_audit_wake_words([wake_word_override])
        if wake_word_override.strip()
        else collect_day_wake_words(base_cfg, live_events)
    )
    log.info("Auditing wake phrase(s): %s", ", ".join(audit_wake_words))
    all_commands: list[SpokenCommand] = []
    for sample_off, w_start_ms, w_len in window_offsets:
        sub_mic = mic_cat[sample_off : sample_off + w_len]
        sub_ref = ref_cat[sample_off : sample_off + w_len]
        sub_lin = lin_cat[sample_off : sample_off + w_len]
        sub_cln = cln_cat[sample_off : sample_off + w_len] if cln_cat is not None else None
        if act_cat is not None:
            f0 = sample_off // VAD_FRAME_SAMPLES
            f1 = (sample_off + w_len) // VAD_FRAME_SAMPLES
            sub_act = act_cat[f0:f1]
        else:
            sub_act = None
        win_cmds = dissect_ground_truth_commands(
            sub_mic,
            sub_ref,
            w_start_ms,
            whisper_model=heavy_whisper,
            wake_words=audit_wake_words,
            lin_16k=sub_lin,
            clean_16k=sub_cln,
            active_mask=sub_act,
            beam_size=5,
        )
        # Convert offset_sec to unified concatenated timeline seconds for streaming sweep
        off_sec_shift = sample_off / float(SAMPLE_RATE_16K)
        for c in win_cmds:
            c.offset_sec = round(c.offset_sec + off_sec_shift, 2)
        all_commands.extend(win_cmds)

    log.info("Dissected %d spoken wake-word command(s) across %.1f min of audio.", len(all_commands), mic_cat.size / (60.0 * SAMPLE_RATE_16K))

    # Pre-score clicker clips with already-loaded heavy_whisper before unloading it (avoids reloading medium.en)
    precomputed_heavy_refs: dict[str, tuple[str, float | None]] = {}
    if pair_dir is None and whisper_model_name == "medium.en":
        try:
            try:
                from .nightly_asr_shadow import _whisper_decode as _sh_decode, load_day_clicker_clips as _sh_load
                from .room_voice import build_remote_mic_prompt as _sh_prompt
            except ImportError:
                from nightly_asr_shadow import _whisper_decode as _sh_decode, load_day_clicker_clips as _sh_load  # type: ignore[no-redef]
                from room_voice import build_remote_mic_prompt as _sh_prompt  # type: ignore[no-redef]
            day_clips = _sh_load(root_dir, target_date)
            if day_clips:
                p_txt, p_hw = _sh_prompt("jarvis", [])
                for cl in day_clips:
                    rt, rlp, _ = _sh_decode(heavy_whisper, cl["left"], p_txt, p_hw, beam=5)
                    precomputed_heavy_refs[cl["stem"]] = (rt, rlp)
                log.info("Pre-scored %d clicker clip(s) with loaded medium.en (reused in shadow audit).", len(precomputed_heavy_refs))
        except Exception as exc:
            log.warning("Clicker heavy pre-score skipped: %s", exc)

    if whisper_model_name == "small.en":
        fast_whisper = heavy_whisper
    else:
        del heavy_whisper
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        log.info("Loading fast live-equivalent Whisper small.en for Tier-2 verification...")
        fast_whisper, _fast_dev = _load_whisper_model("small.en")

    # 5. Live scorecard check first -> skip multi-pass AEC grid sweep on 100% clean nights!
    has_live_events = any(ev.get("kind") in ("wake_tier1", "utterance") for ev in live_events)
    live_scorecard = match_live_events(all_commands, live_events) if has_live_events else None
    is_clean_night = bool(
        live_scorecard is not None
        and int(live_scorecard.get("missed") or 0) == 0
        and int(live_scorecard.get("falseDucks") or 0) == 0
        and int(live_scorecard.get("falseEmits") or 0) == 0
        and not force_sweep
    )
    if is_clean_night:
        log.info(
            "Clean-night fast-path: %d/%d caught, 0 misses, 0 false triggers — skipping 6-pair AEC sweep (reusing baseline AEC).",
            live_scorecard["landed"],
            live_scorecard["totalCommands"],
        )

    baseline_cand, leaderboard, oww_curves = run_streaming_sweep(
        mic_cat,
        ref_cat,
        all_commands,
        models_dir=models_dir,
        base_cfg=base_cfg,
        ref_coverage=overall_ref_cov,
        fast_whisper=fast_whisper,
        quick=sweep_quick,
        audit_wake_words=audit_wake_words,
        precomputed_base_aec=(lin_cat, cln_cat, act_cat),
        skip_multi_aec=is_clean_night,
    )

    # 6. Scorecard: prefer real live voice_events.jsonl when available, else baseline streaming replay
    if live_scorecard is not None:
        scorecard = live_scorecard
    else:
        # Annotate commands with baseline replay outcomes reusing the already-computed OWW curve
        base_model = baseline_cand.wake_model
        base_curve = oww_curves.get(base_model)
        t1_trigs = _simulate_oww_triggers(base_curve[0], base_curve[1], baseline_cand.wake_threshold) if base_curve else []
        for cmd in all_commands:
            matched_t1 = next((sc for t_tr, sc in t1_trigs if -0.8 <= (t_tr - cmd.offset_sec) <= 2.2), None)
            if matched_t1 is not None:
                cmd.status = "TIER-1 DUCKED"
                cmd.matched_tier = "tier1_oww_replay"
                cmd.oww_peak = round(float(matched_t1), 3)
                cmd.matched_transcript = cmd.transcript
            elif baseline_cand.tier2_hits > 0:
                # Re-verify individual Tier-2 status cleanly
                i0 = max(0, int(round((cmd.offset_sec - 0.5) * SAMPLE_RATE_16K)))
                i1 = min(lin_cat.size, int(round((cmd.offset_sec + 3.2) * SAMPLE_RATE_16K)))
                prep = prepare_asr_audio(lin_cat[i0:i1])
                segs, _ = fast_whisper.transcribe(
                    prep,
                    language="en",
                    beam_size=1,
                    temperature=0.0,
                    condition_on_previous_text=False,
                    vad_filter=False,
                    max_new_tokens=32,
                    initial_prompt=_AUDIT_INITIAL_PROMPT,
                )
                txt = re.sub(r"\s+", " ", " ".join(str(s.text or "") for s in segs)).strip()
                if matches_wake_word(txt, baseline_cand.wake_word) and strip_wake_word(txt, baseline_cand.wake_word):
                    cmd.status = "TIER-2 RESCUED"
                    cmd.matched_tier = "tier2_replay"
                    cmd.matched_transcript = txt
                else:
                    cmd.status = "MISSED"
            else:
                cmd.status = "MISSED"

        scorecard = {
            "source": "streaming_replay (no voice_events.jsonl for date)",
            "totalCommands": baseline_cand.total_commands,
            "landed": baseline_cand.landed,
            "tier1Hits": baseline_cand.tier1_hits,
            "tier2Hits": baseline_cand.tier2_hits,
            "missed": baseline_cand.missed,
            "falseDucks": baseline_cand.false_ducks,
            "falseEmits": baseline_cand.false_emits,
            "btButtonEmits": 0,
            "manualWakeEmits": 0,
            "hitRatePct": round(baseline_cand.hit_rate * 100.0, 1),
            "tier1RatePct": round(baseline_cand.tier1_rate * 100.0, 1),
            "score": baseline_cand.score,
        }

    # 6b. Shadow model comparison on daily clicker clips (reuses precomputed medium.en refs + loaded small.en)
    asr_shadow: dict[str, Any] = {}
    if pair_dir is None:
        try:
            asr_shadow = run_clicker_shadow_audit(
                root_dir=root_dir,
                target_date=target_date,
                live_events=live_events,
                heavy_whisper=None,
                fast_whisper=fast_whisper,
                precomputed_heavy_refs=precomputed_heavy_refs,
                dry_run=not queue_notify,
            )
        except Exception as exc:
            log.warning("Clicker shadow audit failed (non-fatal): %s", exc)
            asr_shadow = {}

    del fast_whisper
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()

    # 7. Safe bounded auto-apply (or propose-only for pre-07:30 AI review)
    winner, delta, reason = select_safe_auto_apply(
        baseline_cand,
        leaderboard,
        base_cfg,
        ref_coverage=overall_ref_cov,
    )
    if propose_only:
        tuning_info = {
            "applied": False,
            "proposed": bool(winner is not None and delta),
            "reason": (f"Pending AI review. {reason}" if (winner is not None and delta) else reason),
            "recommendedDelta": delta,
        }
    elif auto_apply and winner is not None and delta:
        tuning_info = apply_safe_tuning(
            root_dir,
            server_url,
            target_date=target_date,
            previous_cfg=base_cfg,
            delta=delta,
            reason=reason,
        )
    else:
        tuning_info = {
            "applied": False,
            "proposed": False,
            "reason": (reason if auto_apply else f"Dry run (--auto-apply off). {reason}"),
            "recommendedDelta": delta,
        }

    elapsed = round(time.monotonic() - t0, 1)
    summary: dict[str, Any] = {
        "skipped": False,
        "date": target_date,
        "generatedAt": datetime.now().isoformat(timespec="seconds"),
        "elapsedSec": elapsed,
        "whisperModel": whisper_model_name,
        "whisperDevice": heavy_dev,
        "configSource": cfg_src,
        "wakeWords": audit_wake_words,
        "audioMinutes": round(mic_cat.size / (60.0 * SAMPLE_RATE_16K), 2),
        "refCoveragePct": round(overall_ref_cov * 100.0, 1),
        "windows": windows_meta,
        "scorecard": scorecard,
        "baselineSweep": asdict(baseline_cand),
        "leaderboard": [asdict(r) for r in leaderboard[:20]],
        "commands": [asdict(c) for c in all_commands],
        "tuning": tuning_info,
        "lineInVeto": summarize_linein_veto_events(
            live_events,
            root_dir=root_dir,
            target_date=target_date,
            mic_profile=live_mic_profile,
        ),
        **({"asrShadow": asr_shadow} if int(asr_shadow.get("clipCount") or 0) > 0 else {}),
    }
    summary["afterAction"] = diagnose_audit_after_action(summary, live_events)
    anomaly_info = assess_audit_anomalies(summary, live_events)
    summary["anomalies"] = anomaly_info

    md_path = audits_dir / f"{report_slug}_voice_audit.md"
    json_path = audits_dir / f"{report_slug}_voice_audit.json"
    md_path.write_text(render_markdown_report(summary), encoding="utf-8")
    json_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    summary["reportMd"] = str(md_path)
    summary["reportJson"] = str(json_path)

    if queue_notify:
        sb_trial = ((summary.get("lineInVeto") or {}).get("songBankTrial") or {})
        if sb_trial.get("firstReminderDue"):
            evaluate_song_bank_trial(
                root_dir,
                target_date=target_date,
                mic_profile=live_mic_profile,
                persist=True,
                mark_reminded=True,
            )
        pending_p = audits_dir / "pending_morning_notify.json"
        ntfy_payload = build_morning_ntfy_payload(summary, md_path)
        pending_p.write_text(json.dumps(ntfy_payload, indent=2), encoding="utf-8")
        summary["pendingNotify"] = str(pending_p)

        ai_review_p = audits_dir / "pending_ai_review.json"
        if anomaly_info.get("needsReview"):
            review_payload = {
                "date": target_date,
                "generatedAt": summary["generatedAt"],
                "reportMd": str(md_path),
                "reportJson": str(json_path),
                "pendingNotifyPath": str(pending_p),
                "anomalies": anomaly_info,
                "scorecard": scorecard,
                "proposedDelta": tuning_info.get("recommendedDelta") or {},
                "tuningReason": tuning_info.get("reason", ""),
                "baseConfig": {k: base_cfg.get(k) for k in ("wakeWord", *SAFE_PARAM_BOUNDS)},
                "reviewed": False,
            }
            ai_review_p.write_text(json.dumps(review_payload, indent=2), encoding="utf-8")
            summary["pendingAiReview"] = str(ai_review_p)
        else:
            if ai_review_p.is_file():
                try:
                    prev_rev = json.loads(ai_review_p.read_text(encoding="utf-8"))
                    if not prev_rev.get("reviewed"):
                        prev_date = str(prev_rev.get("date") or "unknown")
                        arch_p = audits_dir / f"{prev_date}_unreviewed_ai_review.json"
                        ai_review_p.replace(arch_p)
                        log.warning("Archived unreviewed pending_ai_review.json (%s) -> %s", prev_date, arch_p.name)
                    else:
                        ai_review_p.unlink(missing_ok=True)
                except Exception:
                    ai_review_p.unlink(missing_ok=True)

    log.info(
        "Audit complete in %.1fs -> %s (landed %d/%d, score=%.1f)",
        elapsed,
        md_path,
        scorecard["landed"],
        scorecard["totalCommands"],
        scorecard["score"],
    )
    return summary


def main(argv: list[str] | None = None) -> int:
    if os.name == "nt":
        try:
            import ctypes as _ct
            _k32 = _ct.windll.kernel32
            _k32.GetCurrentProcess.restype = _ct.c_void_p
            _k32.SetPriorityClass.argtypes = [_ct.c_void_p, _ct.c_uint32]
            _k32.SetPriorityClass.restype = _ct.c_int
            _k32.SetPriorityClass(_k32.GetCurrentProcess(), 0x00004000)
        except Exception:
            pass
    parser = argparse.ArgumentParser(
        description="Armory Fit Overnight Post-Workout Voice Dissection & Safe Revertible Optimizer"
    )
    parser.add_argument("--date", type=str, default="", help="Target YYYY-MM-DD (default: yesterday if hour < 6 else today)")
    parser.add_argument("--root", type=str, default=str(DEFAULT_ROOT), help="ArmoryCam root directory")
    parser.add_argument("--backup", type=str, default=str(DEFAULT_BACKUP), help="Armory Fit latest backup JSON")
    parser.add_argument("--server-url", type=str, default=DEFAULT_SERVER_URL, help="ArmoryCamDVR HTTP URL")
    parser.add_argument("--model", type=str, default="medium.en", help="Offline Whisper model (default: medium.en)")
    parser.add_argument("--pair-dir", type=str, default="", help="Direct paired WAV dir (e.g. voice_cal_...) for stress testing")
    parser.add_argument("--auto-apply", action="store_true", help="Safely apply strictly-dominating bounded numeric config tweaks")
    parser.add_argument("--propose-only", action="store_true", help="Stage winning tuning in pending_ai_review.json instead of auto-applying")
    parser.add_argument("--apply-pending-tune", action="store_true", help="Apply proposedDelta from pending_ai_review.json with rollback snapshot")
    parser.add_argument("--set-review-verdict", action="store_true", help="Update pending_morning_notify.json with AI review verdict and archive pending_ai_review.json")
    parser.add_argument("--verdict-title", type=str, default="", help="Title for --set-review-verdict")
    parser.add_argument("--verdict-body", type=str, default="", help="Message body for --set-review-verdict")
    parser.add_argument("--verdict-tags", type=str, default="microphone,white_check_mark", help="Comma-separated ntfy tags for --set-review-verdict")
    parser.add_argument("--rollback", nargs="?", const="__LATEST__", default="", help="Revert voice config from latest or specified rollback JSON")
    parser.add_argument("--deliver-pending", action="store_true", help="Deliver queued 07:30 AM ntfy report if present")
    parser.add_argument("--no-queue-notify", action="store_true", help="Do not queue pending_morning_notify.json")
    parser.add_argument("--max-minutes", type=float, default=0.0, help="Optional cap on audio minutes (0 = unlimited)")
    parser.add_argument("--sweep-quick", action="store_true", help="Use reduced AEC sweep grid for fast verification")
    parser.add_argument("--force-sweep", action="store_true", help="Run full multi-pair AEC sweep even on 100%% clean nights")
    parser.add_argument("--wake-word", type=str, default="", help="Override wake phrase(s) to audit (default: live config + wake_tier1 logs)")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    root_dir = Path(args.root)
    if args.deliver_pending:
        res = deliver_pending_notification(root_dir=root_dir)
        print(json.dumps(res, indent=2))
        return 0

    if args.apply_pending_tune:
        res = apply_pending_tune(root_dir=root_dir, server_url=args.server_url)
        print(json.dumps(res, indent=2))
        return 0 if res.get("applied") else 1

    if args.set_review_verdict:
        if not args.verdict_title.strip() or not args.verdict_body.strip():
            print(json.dumps({"ok": False, "error": "--verdict-title and --verdict-body are required"}, indent=2))
            return 2
        res = set_review_verdict(
            root_dir=root_dir,
            verdict_title=args.verdict_title,
            verdict_body=args.verdict_body,
            verdict_tags=args.verdict_tags,
        )
        print(json.dumps(res, indent=2))
        return 0

    if args.rollback:
        rb_arg = None if args.rollback == "__LATEST__" else args.rollback
        res = rollback_voice_config(root_dir=root_dir, server_url=args.server_url, rollback_file=rb_arg)
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1

    target_date = _resolve_target_date_arg(args.date, propose_only=bool(args.propose_only))
    summary = run_audit(
        target_date=target_date,
        root_dir=root_dir,
        backup_path=Path(args.backup) if args.backup else None,
        server_url=args.server_url,
        whisper_model_name=args.model,
        pair_dir=Path(args.pair_dir) if args.pair_dir else None,
        auto_apply=bool(args.auto_apply),
        propose_only=bool(args.propose_only),
        queue_notify=not bool(args.no_queue_notify),
        max_minutes=float(args.max_minutes or 0.0),
        sweep_quick=bool(args.sweep_quick),
        force_sweep=bool(args.force_sweep),
        wake_word_override=str(args.wake_word or ""),
    )
    compact = {k: v for k, v in summary.items() if k not in ("leaderboard", "commands")}
    print(json.dumps(compact, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
