"""House Audio routing & AVR control for The Armory (Denon AVR-3313CI + Fire TV Cube mixer APK).

Provides:
  - `HouseAudioConfig`: persistent settings for Denon loud-only volume ducking & Fire TV Cube mixing.
  - `DenonAvrClient`: read-only status XML parser + threshold-gated smooth `MV` ramp duck/restore.
  - `FireTvCubeAudioClient`: HTTP `:8767` playback/health client + ADB probe & foreground-service revival.
  - `AudioMatrixStore`: persistent app-by-mode test compatibility grid (`Spotify`, `YouTube`, `Netflix`, etc.).
  - `HouseAudioManager`: routes `RoomVoiceService` chimes/readbacks to Fire TV Cube or PowerConf S330.
"""

from __future__ import annotations

from contextlib import contextmanager
import copy
from dataclasses import dataclass
from datetime import datetime, timezone
import io
import json
import math
from pathlib import Path
import re
import select
import socket
import threading
import time
from typing import Any, Callable, Iterator, Sequence
import urllib.parse
import urllib.request
import wave
import xml.etree.ElementTree as ET

import numpy as np
from scipy.signal import resample_poly


VALID_OUTPUT_ROUTES = ("s330", "cube", "auto")
VALID_MIX_MODES = ("overlay", "duck", "takeover")
VALID_CUBE_USAGES = ("media", "assist", "sonification", "alarm")
VALID_SFX_EXTS = (".wav", ".mp3", ".ogg", ".m4a")
MATRIX_APPS = (
    "Spotify",
    "YouTube",
    "Netflix",
    "Prime Video",
    "Amazon / Apple Music",
    "Live TV / Sports",
)
MATRIX_MODES = ("overlay", "duck", "takeover")
VALID_MATRIX_STATUSES = ("untested", "pass", "warn", "fail")

_NIGHT_MODE_CV_KEYS = ("CVFL", "CVFR", "CVC", "CVSL", "CVSR")
DEFAULT_NIGHT_MODE_PRESET: dict[str, Any] = {
    "surround": "MSDOLBY DIGITAL",  # Dolby Digital / PL2 Movie (locks dialogue to Center by Spin Bike)
    "mode": "PSMODE:CINEMA",        # Ensure Cinema (PL2 Movie) on 2.0 streams instead of Game
    "dco": "PSDCO HIGH",            # Denon Dynamic Compression High (works with Audyssey OFF)
    "drc": "PSDRC HI",              # TrueHD DRC High
    "toneCtrl": "PSTONE CTRL ON",
    "bass": "PSBAS 45",             # -5 dB bass cut (Subwoofer = No; tames tower boom)
    "treble": "PSTRE 54",           # Preserve +4 dB treble clarity
    "cv": {
        "CVFL": "47",               # -3 dB Front Left (Polk R30 by Spin Bike)
        "CVFR": "47",               # -3 dB Front Right (Polk R30 by Spin Bike)
        "CVC": "53",                # +3 dB Center (Yamaha NS-C310 vocal boost -> +6 dB over fronts)
        "CVSL": "38",               # -12 dB Rear Left (8" AR 318 PS by Rack)
        "CVSR": "38",               # -12 dB Rear Right (8" AR 318 PS by Smith)
    },
}
DEFAULT_NORMAL_MODE_RESTORE: dict[str, Any] = {
    "surround": "MSMCH STEREO",
    "dco": "PSDCO OFF",
    "drc": "PSDRC AUTO",
    "toneCtrl": "PSTONE CTRL ON",
    "bass": "PSBAS 50",
    "treble": "PSTRE 54",
    "cv": {
        "CVFL": "50",
        "CVFR": "50",
        "CVC": "50",
        "CVSL": "50",
        "CVSR": "50",
    },
}

DENON_AUDIO_PRESETS: tuple[dict[str, Any], ...] = (
    {
        "id": "music_5ch",
        "label": "Music 5ch",
        "shortLabel": "Music",
        "surround": "MSMCH STEREO",
        "dco": "PSDCO OFF",
        "drc": "PSDRC AUTO",
        "toneCtrl": "PSTONE CTRL ON",
        "bass": "PSBAS 50",
        "treble": "PSTRE 54",
        "cv": {"CVFL": "50", "CVFR": "50", "CVC": "50", "CVSL": "50", "CVSR": "50"},
    },
    {
        "id": "tv_movie",
        "label": "TV / Movie",
        "shortLabel": "TV / Movie",
        "surround": "MSDOLBY DIGITAL",
        "mode": "PSMODE:CINEMA",
        "dco": "PSDCO OFF",
        "drc": "PSDRC AUTO",
        "toneCtrl": "PSTONE CTRL ON",
        "bass": "PSBAS 50",
        "treble": "PSTRE 54",
        "cv": {"CVFL": "50", "CVFR": "50", "CVC": "525", "CVSL": "50", "CVSR": "50"},
    },
    {
        "id": "treadmill",
        "label": "Treadmill",
        "shortLabel": "Treadmill",
        "surround": "MSDOLBY DIGITAL",
        "mode": "PSMODE:CINEMA",
        "dco": "PSDCO LOW",
        "drc": "PSDRC LOW",
        "toneCtrl": "PSTONE CTRL ON",
        "bass": "PSBAS 50",
        "treble": "PSTRE 54",
        "cv": {"CVFL": "50", "CVFR": "50", "CVC": "535", "CVSL": "50", "CVSR": "50"},
    },
    {
        "id": "night",
        "label": "Night",
        "shortLabel": "Night",
        **copy.deepcopy(DEFAULT_NIGHT_MODE_PRESET),
    },
)

DENON_AUDIO_PRESET_MAP: dict[str, dict[str, Any]] = {p["id"]: p for p in DENON_AUDIO_PRESETS}
DENON_AUDIO_PRESET_META: list[dict[str, str]] = [
    {"id": str(p["id"]), "label": str(p["label"]), "shortLabel": str(p["shortLabel"])}
    for p in DENON_AUDIO_PRESETS
]


def normalize_denon_preset_id(raw: Any) -> str | None:
    """Map preset aliases (`music`, `tv`, `movie`, `treadmill`, `night`, etc.) to a canonical preset ID."""
    s = re.sub(r"[\s\-/]+", "_", str(raw or "").strip().lower()).strip("_")
    if not s:
        return None
    if s in DENON_AUDIO_PRESET_MAP:
        return s
    aliases = {
        "music": "music_5ch",
        "music5ch": "music_5ch",
        "normal": "music_5ch",
        "mch": "music_5ch",
        "mch_stereo": "music_5ch",
        "multi_ch": "music_5ch",
        "multi_ch_stereo": "music_5ch",
        "tv": "tv_movie",
        "movie": "tv_movie",
        "tv_movie": "tv_movie",
        "dolby_movie": "tv_movie",
        "cinema": "tv_movie",
        "tread": "treadmill",
        "run": "treadmill",
        "running": "treadmill",
        "ruck": "treadmill",
        "quiet": "night",
        "night_mode": "night",
    }
    return aliases.get(s)


def detect_denon_active_preset(state: dict[str, Any]) -> str:
    """Infer the active canonical preset (`music_5ch`, `tv_movie`, `treadmill`, `night`, or `custom`)."""
    nm = state.get("nightMode")
    if isinstance(nm, dict) and nm.get("enabled"):
        return "night"
    sur = str(state.get("surround") or "").upper()
    dco = str(state.get("dco") or "").upper()
    cv_db = state.get("cvDb") if isinstance(state.get("cvDb"), dict) else {}
    try:
        cv_c = float(cv_db.get("CVC") or 0.0)
        cv_sl = float(cv_db.get("CVSL") or 0.0)
        cv_sr = float(cv_db.get("CVSR") or 0.0)
    except (TypeError, ValueError):
        cv_c, cv_sl, cv_sr = 0.0, 0.0, 0.0
    if "DOLBY" in sur and dco == "HIGH" and cv_sl <= -6.0 and cv_sr <= -6.0:
        return "night"
    if "MCH" in sur:
        return "music_5ch"
    if "DOLBY" in sur and (dco in ("LOW", "MID") or cv_c >= 3.25):
        return "treadmill"
    if "DOLBY" in sur:
        return "tv_movie"
    return "custom"


def _parse_denon_dsp_snapshot(responses: dict[str, str]) -> dict[str, Any]:
    """Parse Denon Telnet query responses (`MS?`, `PSDCO ?`, `PSBAS ?`, `CV?`, etc.) into a snapshot."""
    snap: dict[str, Any] = {}
    cv: dict[str, str] = {}
    tokens: list[str] = []
    for key in ("MS?", "PSDCO ?", "PSDRC ?", "PSTONE CTRL ?", "PSBAS ?", "PSTRE ?", "CV?"):
        raw = str(responses.get(key) or "")
        for part in re.split(r"[\r\n|]+", raw):
            t = part.strip()
            if t:
                tokens.append(t)
    for k, raw in responses.items():
        if k not in ("MS?", "PSDCO ?", "PSDRC ?", "PSTONE CTRL ?", "PSBAS ?", "PSTRE ?", "CV?"):
            for part in re.split(r"[\r\n|]+", str(raw or "")):
                t = part.strip()
                if t:
                    tokens.append(t)

    for tok in tokens:
        up = tok.upper()
        if up.startswith("MS") and "surround" not in snap:
            snap["surround"] = up
        elif up.startswith("PSDCO ") and "dco" not in snap:
            val = up.split(None, 1)[1].strip()
            if val in ("OFF", "LOW", "MID", "HIGH"):
                snap["dco"] = f"PSDCO {val}"
        elif up.startswith("PSDRC ") and "drc" not in snap:
            val = up.split(None, 1)[1].strip()
            if val in ("OFF", "LOW", "MID", "HI", "HIGH", "AUTO"):
                snap["drc"] = f"PSDRC {'HI' if val == 'HIGH' else val}"
        elif up.startswith("PSTONE CTRL ") and "toneCtrl" not in snap:
            val = up.split(None, 2)[2].strip() if len(up.split(None, 2)) == 3 else ""
            if val in ("ON", "OFF"):
                snap["toneCtrl"] = f"PSTONE CTRL {val}"
        elif up.startswith("PSBAS ") and "bass" not in snap:
            m = re.match(r"^PSBAS\s+(\d+)", up)
            if m:
                snap["bass"] = f"PSBAS {m.group(1)}"
        elif up.startswith("PSTRE ") and "treble" not in snap:
            m = re.match(r"^PSTRE\s+(\d+)", up)
            if m:
                snap["treble"] = f"PSTRE {m.group(1)}"
        for ch in _NIGHT_MODE_CV_KEYS:
            m_cv = re.match(rf"^{ch}\s+(\d{{2,3}})\b", up)
            if m_cv and ch not in cv:
                cv[ch] = m_cv.group(1)
    if cv:
        snap["cv"] = cv
    return snap


def _merge_denon_preset(base: dict[str, Any], patch: dict[str, Any] | None = None) -> dict[str, Any]:
    out = copy.deepcopy(base)
    if not isinstance(patch, dict):
        return out
    for k in ("surround", "mode", "dco", "drc", "toneCtrl", "bass", "treble"):
        v = patch.get(k)
        if isinstance(v, str) and v.strip():
            out[k] = v.strip().upper()
    if isinstance(patch.get("cv"), dict):
        cv_out = dict(out.get("cv") or {})
        for ch in _NIGHT_MODE_CV_KEYS:
            val = patch["cv"].get(ch)
            if val is not None and str(val).strip().isdigit():
                cv_out[ch] = str(val).strip()
        out["cv"] = cv_out
    # Friendly numeric overrides (dB offsets relative to 50 = 0.0 dB)
    if patch.get("bassDb") is not None:
        v_num = int(round(_clamp(float(patch["bassDb"]), -6.0, 6.0))) + 50
        out["bass"] = f"PSBAS {v_num:02d}"
    if patch.get("trebleDb") is not None:
        v_num = int(round(_clamp(float(patch["trebleDb"]), -6.0, 6.0))) + 50
        out["treble"] = f"PSTRE {v_num:02d}"
    cv_out = dict(out.get("cv") or {})
    if patch.get("frontDb") is not None:
        v_str = f"{int(round(_clamp(float(patch['frontDb']), -12.0, 12.0))) + 50:02d}"
        cv_out["CVFL"] = v_str
        cv_out["CVFR"] = v_str
    if patch.get("centerDb") is not None:
        cv_out["CVC"] = f"{int(round(_clamp(float(patch['centerDb']), -12.0, 12.0))) + 50:02d}"
    if patch.get("rearDb") is not None:
        v_str = f"{int(round(_clamp(float(patch['rearDb']), -12.0, 12.0))) + 50:02d}"
        cv_out["CVSL"] = v_str
        cv_out["CVSR"] = v_str
    out["cv"] = cv_out
    return out


def _build_denon_preset_commands(preset: dict[str, Any]) -> list[str]:
    cmds: list[str] = []
    for k in ("surround", "mode", "dco", "drc", "toneCtrl", "bass", "treble"):
        v = str(preset.get(k) or "").strip()
        if v:
            cmds.append(v)
    cv = preset.get("cv") if isinstance(preset.get("cv"), dict) else {}
    for ch in _NIGHT_MODE_CV_KEYS:
        val = str(cv.get(ch) or "").strip()
        if val:
            cmds.append(f"{ch} {val}")
    return cmds


_SAFE_DENON_REMOTE_CMD_RE = re.compile(
    r"^(?:"
    r"PW(?:ON|STANDBY)"
    r"|MV(?:UP|DOWN|\d{2,3})"
    r"|MU(?:ON|OFF)"
    r"|SI[A-Z0-9/ ]{1,20}"
    r"|MS(?:MOVIE|MUSIC|GAME|DOLBY DIGITAL|MCH STEREO|STEREO|DIRECT|PURE DIRECT|STANDARD|VIRTUAL|MATRIX)"
    r"|PSMODE:(?:CINEMA|MUSIC|GAME)"
    r"|PSDCO (?:OFF|LOW|MID|HIGH)"
    r"|PSDRC (?:OFF|LOW|MID|HI|AUTO)"
    r"|PSCINEMA EQ\.(?:ON|OFF)"
    r"|PSTONE CTRL (?:ON|OFF)"
    r"|PSBAS \d{2}"
    r"|PSTRE \d{2}"
    r"|CV(?:FL|FR|C|SL|SR) \d{2,3}"
    r"|CVZRL"
    r")$"
)


def _denon_code_to_offset(code_str: str, zero_ref: float) -> float:
    raw = code_str.strip()
    val = (float(int(raw)) / 10.0) if len(raw) == 3 else float(int(raw))
    return round(val - zero_ref, 1)


def _parse_denon_live_remote_responses(
    responses: dict[str, str],
    *,
    default_mvmax_abs: float = 80.0,
) -> dict[str, Any]:
    """Parse Denon Telnet query responses into a clean UI state dict for `/denon`."""
    dsp = _parse_denon_dsp_snapshot(responses)
    fallback_max = max(40.0, min(98.0, float(default_mvmax_abs)))
    out: dict[str, Any] = {
        "power": "",
        "input": "",
        "volumeDb": None,
        "volumeAbs": None,
        "volumeMaxAbs": fallback_max,
        "volumeMaxDb": round(fallback_max - 80.0, 1),
        "muted": False,
        "surround": dsp.get("surround", ""),
        "psMode": "",
        "dco": str(dsp.get("dco") or "").replace("PSDCO ", "").strip() or "OFF",
        "drc": str(dsp.get("drc") or "").replace("PSDRC ", "").strip() or "AUTO",
        "cinemaEq": "OFF",
        "toneCtrl": str(dsp.get("toneCtrl") or "").replace("PSTONE CTRL ", "").strip() or "OFF",
        "bassDb": 0,
        "trebleDb": 0,
        "cv": {},
        "cvDb": {},
    }
    tokens: list[str] = []
    for raw in responses.values():
        for part in re.split(r"[\r\n|]+", str(raw or "")):
            t = part.strip().upper()
            if t:
                tokens.append(t)

    seen_mvmax = False
    for tok in tokens:
        if tok in ("PWON", "PWSTANDBY") and not out["power"]:
            out["power"] = "ON" if tok == "PWON" else "STANDBY"
        elif tok.startswith("SI") and not tok.startswith("SID") and not out["input"]:
            out["input"] = tok[2:].strip()
        elif re.match(r"^MV\d{2,3}$", tok) and out["volumeDb"] is None:
            code = tok[2:]
            v_db = _denon_code_to_offset(code, 80.0)
            out["volumeDb"] = v_db
            out["volumeAbs"] = round(80.0 + v_db, 1)
        elif re.match(r"^MVMAX\s+\d{2,3}$", tok) and not seen_mvmax:
            seen_mvmax = True
            code = tok.split(None, 1)[1].strip()
            max_raw = (float(int(code)) / 10.0) if len(code) == 3 else float(int(code))
            max_clamped = round(max(40.0, min(98.0, max_raw)), 1)
            out["volumeMaxAbs"] = max_clamped
            out["volumeMaxDb"] = round(max_clamped - 80.0, 1)
        elif tok in ("MUON", "MUOFF"):
            out["muted"] = tok == "MUON"
        elif tok.startswith("PSMODE:") and not out["psMode"]:
            out["psMode"] = tok.split(":", 1)[1].strip()
        elif tok.startswith("PSCINEMA EQ."):
            out["cinemaEq"] = tok.split(".", 1)[1].strip()

    if dsp.get("bass"):
        m_b = re.match(r"^PSBAS\s+(\d+)", str(dsp["bass"]))
        if m_b:
            out["bassDb"] = int(round(_denon_code_to_offset(m_b.group(1), 50.0)))
    if dsp.get("treble"):
        m_t = re.match(r"^PSTRE\s+(\d+)", str(dsp["treble"]))
        if m_t:
            out["trebleDb"] = int(round(_denon_code_to_offset(m_t.group(1), 50.0)))
    cv_raw = dict(dsp.get("cv") or {})
    cv_db: dict[str, float] = {}
    for ch in _NIGHT_MODE_CV_KEYS:
        code = cv_raw.get(ch)
        if code:
            cv_db[ch] = _denon_code_to_offset(code, 50.0)
        else:
            cv_raw[ch] = "50"
            cv_db[ch] = 0.0
    out["cv"] = cv_raw
    out["cvDb"] = cv_db
    return out


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def _utc_iso_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def compute_proportional_duck_db(
    current_db: float,
    *,
    threshold_db: float = -35.0,
    max_drop_db: float = 24.0,
    span_db: float = 30.0,
    exponent: float = 1.55,
) -> float:
    """Compute smooth exponential Denon duck depth (in 0.5 dB steps) proportional to music volume.

    Default curve (`threshold_db = -35.0` = Denon Vol 45, `span_db = 30.0` -> Vol 75, `exponent = 1.55`,
    `max_drop_db = 24.0`):
      - Vol <= 45 (-35 dB):  0.0 dB  (quiet ambient -> zero ducking)
      - Vol 50    (-30 dB):  1.5 dB  -> Vol 48.5
      - Vol 55    (-25 dB):  4.5 dB  -> Vol 50.5
      - Vol 60    (-20 dB):  8.0 dB  -> Vol 52.0
      - Vol 65    (-15 dB): 13.0 dB  -> Vol 52.0
      - Vol 70    (-10 dB): 18.0 dB  -> Vol 52.0
      - Vol 75    ( -5 dB): 24.0 dB  -> Vol 51.0
    """
    above = float(current_db) - float(threshold_db)
    if above <= 0.0:
        return 0.0
    span = max(1.0, float(span_db))
    frac = min(1.0, above / span)
    raw_drop = max(0.0, float(max_drop_db)) * (frac ** max(1.0, float(exponent)))
    return round(raw_drop * 2.0) / 2.0


@dataclass
class HouseAudioConfig:
    """Configuration for Denon AVR-3313CI loud-only ducking and Fire TV Cube house-speaker mixing."""

    denon_enabled: bool = True
    denon_host: str = "192.168.1.15"
    denon_port: int = 80
    denon_duck_enabled: bool = False  # Listening/legacy duck enable
    denon_duck_mode: str = "fixed"    # "fixed" | "proportional" (exponential growth above threshold)
    denon_duck_threshold_db: float = -20.0
    denon_duck_drop_db: float = 5.0
    denon_duck_max_drop_db: float = 24.0
    denon_duck_span_db: float = 30.0
    denon_duck_exponent: float = 1.55
    denon_duck_floor_db: float = -35.0
    denon_output_duck_mode: str = "match"  # "match" | "off" | "fixed" | "proportional"
    denon_output_duck_threshold_db: float = -30.0  # Denon Vol 50
    denon_output_duck_drop_db: float = 5.0
    denon_output_duck_max_drop_db: float = 12.0     # Milder default when Jarvis speaks over Cube towers
    denon_output_duck_span_db: float = 25.0        # Vol 50 -> Vol 75
    denon_output_duck_exponent: float = 1.50
    denon_output_duck_floor_db: float = -35.0
    denon_ramp_steps: int = 3
    denon_ramp_step_ms: int = 70

    cube_enabled: bool = False
    cube_host: str = ""
    cube_port: int = 8767
    cube_adb_port: int = 5555
    output_route: str = "s330"  # "s330" | "cube" | "auto"
    readback_mode: str = "overlay"
    chime_mode: str = "overlay"
    hype_mode: str = "takeover"
    cube_usage: str = "media"
    readback_gain: float = 0.85
    sfx_gain: float = 0.90

    def to_dict(self) -> dict[str, Any]:
        return {
            "denonEnabled": bool(self.denon_enabled),
            "denonHost": self.denon_host,
            "denonPort": int(self.denon_port),
            "denonDuckEnabled": bool(self.denon_duck_enabled),
            "denonDuckMode": self.denon_duck_mode,
            "denonDuckThresholdDb": round(float(self.denon_duck_threshold_db), 1),
            "denonDuckDropDb": round(float(self.denon_duck_drop_db), 1),
            "denonDuckMaxDropDb": round(float(self.denon_duck_max_drop_db), 1),
            "denonDuckSpanDb": round(float(self.denon_duck_span_db), 1),
            "denonDuckExponent": round(float(self.denon_duck_exponent), 2),
            "denonDuckFloorDb": round(float(self.denon_duck_floor_db), 1),
            "denonOutputDuckMode": self.denon_output_duck_mode,
            "denonOutputDuckThresholdDb": round(float(self.denon_output_duck_threshold_db), 1),
            "denonOutputDuckDropDb": round(float(self.denon_output_duck_drop_db), 1),
            "denonOutputDuckMaxDropDb": round(float(self.denon_output_duck_max_drop_db), 1),
            "denonOutputDuckSpanDb": round(float(self.denon_output_duck_span_db), 1),
            "denonOutputDuckExponent": round(float(self.denon_output_duck_exponent), 2),
            "denonOutputDuckFloorDb": round(float(self.denon_output_duck_floor_db), 1),
            "denonRampSteps": int(self.denon_ramp_steps),
            "denonRampStepMs": int(self.denon_ramp_step_ms),
            "cubeEnabled": bool(self.cube_enabled),
            "cubeHost": self.cube_host,
            "cubePort": int(self.cube_port),
            "cubeAdbPort": int(self.cube_adb_port),
            "outputRoute": self.output_route,
            "readbackMode": self.readback_mode,
            "chimeMode": self.chime_mode,
            "hypeMode": self.hype_mode,
            "cubeUsage": self.cube_usage,
            "readbackGain": round(float(self.readback_gain), 2),
            "sfxGain": round(float(self.sfx_gain), 2),
        }

    @classmethod
    def from_dict(cls, raw: Any) -> "HouseAudioConfig":
        if not isinstance(raw, dict):
            return cls()

        def _f(key: str, default: float) -> float:
            try:
                v = raw.get(key, default)
                return float(default if v is None or v == "" else v)
            except (TypeError, ValueError):
                return default

        def _i(key: str, default: int) -> int:
            try:
                v = raw.get(key, default)
                return int(round(float(default if v is None or v == "" else v)))
            except (TypeError, ValueError):
                return default

        def _choice(key: str, allowed: tuple[str, ...], default: str) -> str:
            val = str(raw.get(key, default) or default).strip().lower()
            return val if val in allowed else default

        return cls(
            denon_enabled=bool(raw.get("denonEnabled", True)),
            denon_host=str(raw.get("denonHost", "192.168.1.15") or "").strip(),
            denon_port=max(1, min(65535, _i("denonPort", 80))),
            denon_duck_enabled=bool(raw.get("denonDuckEnabled", False)),
            denon_duck_mode=_choice("denonDuckMode", ("fixed", "proportional"), "fixed"),
            denon_duck_threshold_db=_clamp(_f("denonDuckThresholdDb", -20.0), -65.0, 10.0),
            denon_duck_drop_db=_clamp(_f("denonDuckDropDb", 5.0), 0.5, 30.0),
            denon_duck_max_drop_db=_clamp(_f("denonDuckMaxDropDb", 24.0), 1.0, 35.0),
            denon_duck_span_db=_clamp(_f("denonDuckSpanDb", 30.0), 5.0, 50.0),
            denon_duck_exponent=_clamp(_f("denonDuckExponent", 1.55), 1.0, 3.0),
            denon_duck_floor_db=_clamp(_f("denonDuckFloorDb", -35.0), -75.0, 0.0),
            denon_output_duck_mode=_choice("denonOutputDuckMode", ("match", "off", "fixed", "proportional"), "match"),
            denon_output_duck_threshold_db=_clamp(_f("denonOutputDuckThresholdDb", -30.0), -65.0, 10.0),
            denon_output_duck_drop_db=_clamp(_f("denonOutputDuckDropDb", 5.0), 0.5, 30.0),
            denon_output_duck_max_drop_db=_clamp(_f("denonOutputDuckMaxDropDb", 12.0), 1.0, 35.0),
            denon_output_duck_span_db=_clamp(_f("denonOutputDuckSpanDb", 25.0), 5.0, 50.0),
            denon_output_duck_exponent=_clamp(_f("denonOutputDuckExponent", 1.50), 1.0, 3.0),
            denon_output_duck_floor_db=_clamp(_f("denonOutputDuckFloorDb", -35.0), -75.0, 0.0),
            denon_ramp_steps=max(1, min(10, _i("denonRampSteps", 3))),
            denon_ramp_step_ms=max(20, min(300, _i("denonRampStepMs", 70))),
            cube_enabled=bool(raw.get("cubeEnabled", False)),
            cube_host=str(raw.get("cubeHost", "") or "").strip(),
            cube_port=max(1, min(65535, _i("cubePort", 8767))),
            cube_adb_port=max(1, min(65535, _i("cubeAdbPort", 5555))),
            output_route=_choice("outputRoute", VALID_OUTPUT_ROUTES, "s330"),
            readback_mode=_choice("readbackMode", VALID_MIX_MODES, "overlay"),
            chime_mode=_choice("chimeMode", VALID_MIX_MODES, "overlay"),
            hype_mode=_choice("hypeMode", VALID_MIX_MODES, "takeover"),
            cube_usage=_choice("cubeUsage", VALID_CUBE_USAGES, "media"),
            readback_gain=_clamp(_f("readbackGain", 0.85), 0.05, 1.0),
            sfx_gain=_clamp(_f("sfxGain", 0.90), 0.05, 1.0),
        )


def vol_abs_to_denon_mv(abs_val: float) -> str:
    """Convert Denon absolute volume (0..98) to `MV<XX>` / `MV<XX5>` command string."""
    return db_to_denon_mv(float(abs_val) - 80.0)


def db_to_denon_mv(db: float) -> str:
    """Convert dB (-80.0 .. +18.0) to Denon AVR `MV<XX>` / `MV<XX5>` command string."""
    abs_half = max(0, min(196, int(round((float(db) + 80.0) * 2.0))))
    whole = abs_half // 2
    if abs_half % 2 == 0:
        return f"MV{whole:02d}"
    return f"MV{whole:02d}5"


def parse_denon_status_xml(xml_text: str) -> dict[str, Any]:
    """Parse Denon AVR-3313CI XML status response into clean normalized fields."""
    text = (xml_text or "").strip()
    if not text:
        return {"ok": False, "error": "Empty XML response"}
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        return {"ok": False, "error": f"XML parse error: {exc}"}

    def _val(tag: str) -> str:
        el = root.find(f"./{tag}/value")
        if el is None or el.text is None:
            return ""
        return el.text.strip()

    power = _val("Power") or _val("ZonePower")
    inp = _val("InputFuncSelect")
    mv_raw = _val("MasterVolume")
    mute_raw = _val("Mute")
    surr = _val("SurrMode") or _val("selectSurround")

    vol_db: float | None = None
    vol_abs: float | None = None
    if mv_raw and mv_raw != "--":
        try:
            vol_db = round(float(mv_raw), 1)
            vol_abs = round(80.0 + vol_db, 1)
        except ValueError:
            vol_db = None
            vol_abs = None

    if not power and not inp:
        return {"ok": False, "error": "Unexpected Denon XML payload"}

    return {
        "ok": True,
        "power": power.upper(),
        "input": inp,
        "volumeDb": vol_db,
        "volumeAbs": vol_abs,
        "muted": mute_raw.lower() == "on",
        "surround": re.sub(r"\s+", " ", surr).strip(),
    }


def _default_http_get(url: str, timeout: float = 1.2) -> tuple[int, bytes]:
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return int(resp.status), resp.read()


def _default_http_post(
    url: str,
    body: bytes = b"",
    headers: dict[str, str] | None = None,
    timeout: float = 3.0,
) -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=body, headers=headers or {}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return int(resp.status), resp.read()


CUBE_DENON_INPUTS = frozenset({"MPLAY", "MEDIA PLAYER"})
S330_FALLBACK_DUCK_DROP_DB = 12.0
S330_FALLBACK_DUCK_THRESHOLD_DB = -42.0
S330_FALLBACK_DUCK_FLOOR_DB = -46.0


class DenonAvrClient:
    """Thread-safe Denon AVR-3313CI HTTP status reader and loud-only smooth volume ducker."""

    def __init__(
        self,
        get_cfg: Callable[[], HouseAudioConfig],
        *,
        http_get: Callable[[str, float], tuple[int, bytes]] | None = None,
        telnet_exec: Callable[[str, Sequence[str], bool], dict[str, Any]] | None = None,
        sleep_fn: Callable[[float], None] | None = None,
        allow_network: bool = True,
        state_dir: Path | None = None,
        async_output_restore: bool | None = None,
        telnet_port: int = 23,
    ) -> None:
        self._get_cfg = get_cfg
        self._http_get = http_get
        self._telnet_exec = telnet_exec
        self._sleep = sleep_fn or time.sleep
        self._allow_network = bool(allow_network)
        self._async_output_restore_override: bool | None = async_output_restore
        self._telnet_port: int = max(1, min(65535, int(telnet_port)))
        self._guard_path = (Path(state_dir) / "denon_vol_guard.json") if state_dir is not None else None
        self._night_mode_path = (Path(state_dir) / "denon_night_mode.json") if state_dir is not None else None
        self._lock = threading.RLock()
        self._tx_lock = threading.Lock()
        self._port23_lock = threading.Lock()
        self._audio_info_lock = threading.Lock()
        self._daemon_lock = threading.Lock()
        self._daemon_cond = threading.Condition(self._daemon_lock)
        self._daemon_stop = threading.Event()
        self._daemon_thread: threading.Thread | None = None
        self._daemon_sock: socket.socket | None = None
        self._daemon_host: str = ""
        self._daemon_connected: bool = False
        self._daemon_hydrated: bool = False
        self._daemon_last_rx_mono: float = 0.0
        self._daemon_last_tx_mono: float = 0.0
        self._daemon_reconnects: int = 0
        self._daemon_seq: int = 0
        self._daemon_mv_seq: int = 0
        self._daemon_mu_seq: int = 0
        self._daemon_pw_seq: int = 0
        self._daemon_rehydrate_at: float = 0.0
        self._daemon_capture: list[str] | None = None
        self._daemon_state: dict[str, Any] = self._blank_daemon_state()
        self._duck_depth = 0
        self._duck_gen: int = 0
        self._hold_listen_duck: bool = False
        self._wake_duck_s330_fallback: bool = False
        self._wake_duck_active = False
        self._wake_duck_timer: threading.Timer | None = None
        self._show_volume_active: bool = False
        self._show_saved_db: float | None = None
        self._show_current_db: float | None = None
        self._saved_db: float | None = None
        self._ducked_db: float | None = None
        self._last_ramp_db: float | None = None
        self._last_status_mono: float = 0.0
        self._last_audio_info_mono: float = 0.0
        self._last_audio_info: dict[str, str] = {}
        self._audio_info_inflight: bool = False
        self._live_state_cache: dict[str, Any] | None = None
        self._live_state_mono: float = 0.0
        self._mvmax_abs: float = 80.0
        self.last_status: dict[str, Any] = {"ok": False, "error": "Not polled yet"}
        self.last_duck_info: dict[str, Any] = {}
        self._night_mode_state: dict[str, Any] = self._load_night_mode_state()

    def _use_async_output_restore(self) -> bool:
        if self._async_output_restore_override is not None:
            return bool(self._async_output_restore_override)
        return bool(self._allow_network and self._http_get is None)

    def _default_night_mode_state(self) -> dict[str, Any]:
        return {
            "enabled": False,
            "updatedAtMs": 0,
            "preset": copy.deepcopy(DEFAULT_NIGHT_MODE_PRESET),
            "snapshot": None,
            "lastApplied": [],
            "lastError": "",
        }

    def _load_night_mode_state(self) -> dict[str, Any]:
        base = self._default_night_mode_state()
        if self._night_mode_path is None or not self._night_mode_path.is_file():
            return base
        try:
            raw = json.loads(self._night_mode_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                base["enabled"] = bool(raw.get("enabled", False))
                base["updatedAtMs"] = int(raw.get("updatedAtMs") or 0)
                if isinstance(raw.get("preset"), dict):
                    base["preset"] = _merge_denon_preset(DEFAULT_NIGHT_MODE_PRESET, raw["preset"])
                if isinstance(raw.get("snapshot"), dict):
                    base["snapshot"] = _merge_denon_preset(DEFAULT_NORMAL_MODE_RESTORE, raw["snapshot"])
                if isinstance(raw.get("lastApplied"), list):
                    base["lastApplied"] = [str(x) for x in raw["lastApplied"]]
                base["lastError"] = str(raw.get("lastError") or "")
        except Exception:
            pass
        return base

    def _save_night_mode_state(self) -> None:
        if self._night_mode_path is None:
            return
        try:
            self._night_mode_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._night_mode_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(self._night_mode_state, indent=2), encoding="utf-8")
            tmp.replace(self._night_mode_path)
        except OSError:
            pass

    def get_night_mode_state(self) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._night_mode_state)

    def _blank_daemon_state(self) -> dict[str, Any]:
        return {
            "power": "",
            "input": "",
            "volumeDb": None,
            "volumeAbs": None,
            "volumeMaxAbs": float(getattr(self, "_mvmax_abs", 80.0) or 80.0),
            "volumeMaxDb": round(float(getattr(self, "_mvmax_abs", 80.0) or 80.0) - 80.0, 1),
            "muted": False,
            "surround": "",
            "psMode": "",
            "dco": "OFF",
            "drc": "AUTO",
            "cinemaEq": "OFF",
            "toneCtrl": "OFF",
            "bassDb": 0,
            "trebleDb": 0,
            "cv": {ch: "50" for ch in _NIGHT_MODE_CV_KEYS},
            "cvDb": {ch: 0.0 for ch in _NIGHT_MODE_CV_KEYS},
        }

    def start_telnet_daemon(self) -> bool:
        """Start the single persistent Denon Telnet port-23 daemon (safe no-op in mocked/offline mode)."""
        if not self._allow_network or self._http_get is not None or self._telnet_exec is not None:
            return False
        with self._daemon_lock:
            if self._daemon_thread is not None and self._daemon_thread.is_alive():
                return True
            self._daemon_stop.clear()
            t = threading.Thread(target=self._daemon_loop, name="denon-telnet-daemon", daemon=True)
            self._daemon_thread = t
            t.start()
            return True

    def stop_telnet_daemon(self, join_timeout: float = 1.5) -> None:
        """Cleanly close the persistent Denon Telnet socket so port 23 is released immediately."""
        self._daemon_stop.set()
        sock_to_close: socket.socket | None = None
        thr: threading.Thread | None = None
        with self._daemon_lock:
            sock_to_close = self._daemon_sock
            self._daemon_sock = None
            self._daemon_connected = False
            self._daemon_hydrated = False
            thr = self._daemon_thread
            self._daemon_cond.notify_all()
        if sock_to_close is not None:
            try:
                sock_to_close.shutdown(socket.SHUT_RDWR)
            except Exception:
                pass
            try:
                sock_to_close.close()
            except Exception:
                pass
        if thr is not None and thr.is_alive() and thr is not threading.current_thread():
            thr.join(timeout=max(0.1, float(join_timeout)))

    def is_telnet_daemon_connected(self) -> bool:
        with self._daemon_lock:
            return bool(self._daemon_connected and self._daemon_sock is not None)

    def get_telnet_daemon_info(self) -> dict[str, Any]:
        with self._daemon_lock:
            return {
                "connected": bool(self._daemon_connected),
                "hydrated": bool(self._daemon_hydrated),
                "host": self._daemon_host,
                "port": self._telnet_port,
                "seq": self._daemon_seq,
                "mvSeq": self._daemon_mv_seq,
                "reconnects": self._daemon_reconnects,
                "lastRxAgeSec": (
                    round(max(0.0, time.monotonic() - self._daemon_last_rx_mono), 2)
                    if self._daemon_last_rx_mono > 0.0
                    else None
                ),
            }

    def _apply_daemon_token_locked(self, raw_tok: str) -> None:
        tok = raw_tok.strip().upper()
        if not tok:
            return
        now_m = time.monotonic()
        self._daemon_last_rx_mono = now_m
        self._daemon_seq += 1
        if self._daemon_capture is not None:
            self._daemon_capture.append(tok)

        st = self._daemon_state
        if tok in ("PWON", "PWSTANDBY"):
            prev_pwr = st.get("power")
            st["power"] = "ON" if tok == "PWON" else "STANDBY"
            self._daemon_pw_seq += 1
            if tok == "PWSTANDBY":
                st["volumeDb"] = None
                st["volumeAbs"] = None
            elif prev_pwr == "STANDBY":
                self._daemon_rehydrate_at = now_m + 0.45
        elif tok.startswith("SI") and not tok.startswith("SID"):
            val = tok[2:].strip()
            if val:
                st["input"] = val
        elif re.match(r"^MV\d{2,3}$", tok):
            v_db = _denon_code_to_offset(tok[2:], 80.0)
            v_abs = round(80.0 + v_db, 1)
            st["volumeDb"] = v_db
            st["volumeAbs"] = v_abs
            if not st.get("power"):
                st["power"] = "ON"
            self._daemon_mv_seq += 1
        elif re.match(r"^MVMAX\s+\d{2,3}$", tok):
            code = tok.split(None, 1)[1].strip()
            max_raw = (float(int(code)) / 10.0) if len(code) == 3 else float(int(code))
            max_clamped = round(max(40.0, min(98.0, max_raw)), 1)
            self._mvmax_abs = max_clamped
            st["volumeMaxAbs"] = max_clamped
            st["volumeMaxDb"] = round(max_clamped - 80.0, 1)
        elif tok in ("MUON", "MUOFF"):
            st["muted"] = tok == "MUON"
            self._daemon_mu_seq += 1
        elif tok.startswith("MS"):
            st["surround"] = tok
        elif tok.startswith("PSMODE:"):
            st["psMode"] = tok.split(":", 1)[1].strip()
        elif tok.startswith("PSCINEMA EQ."):
            st["cinemaEq"] = tok.split(".", 1)[1].strip()
        elif tok.startswith("PSDCO "):
            val = tok.split(None, 1)[1].strip()
            if val in ("OFF", "LOW", "MID", "HIGH"):
                st["dco"] = val
        elif tok.startswith("PSDRC "):
            val = tok.split(None, 1)[1].strip()
            if val in ("OFF", "LOW", "MID", "HI", "HIGH", "AUTO"):
                st["drc"] = "HI" if val == "HIGH" else val
        elif tok.startswith("PSTONE CTRL "):
            parts = tok.split(None, 2)
            if len(parts) == 3 and parts[2].strip() in ("ON", "OFF"):
                st["toneCtrl"] = parts[2].strip()
        elif tok.startswith("PSBAS "):
            m_b = re.match(r"^PSBAS\s+(\d+)", tok)
            if m_b:
                st["bassDb"] = int(round(_denon_code_to_offset(m_b.group(1), 50.0)))
        elif tok.startswith("PSTRE "):
            m_t = re.match(r"^PSTRE\s+(\d+)", tok)
            if m_t:
                st["trebleDb"] = int(round(_denon_code_to_offset(m_t.group(1), 50.0)))
        else:
            for ch in _NIGHT_MODE_CV_KEYS:
                m_cv = re.match(rf"^{ch}\s+(\d{{2,3}})\b", tok)
                if m_cv:
                    code = m_cv.group(1)
                    st["cv"][ch] = code
                    st["cvDb"][ch] = _denon_code_to_offset(code, 50.0)
                    break

        if st.get("power") == "STANDBY":
            self._daemon_hydrated = True
        self._daemon_cond.notify_all()

    def _daemon_snapshot_dict(self, cfg: HouseAudioConfig) -> dict[str, Any] | None:
        with self._daemon_lock:
            if not (self._daemon_connected and self._daemon_hydrated):
                return None
            snap = copy.deepcopy(self._daemon_state)
            host = self._daemon_host or self._extract_host(cfg)
            seq = self._daemon_seq
        sig_info = self._fetch_denon_audio_info(cfg)
        out: dict[str, Any] = {
            "ok": True,
            "host": host,
            **snap,
            "signal": sig_info.get("signal", ""),
            "format": sig_info.get("format", ""),
            "fs": sig_info.get("fs", ""),
            "soundModeLabel": sig_info.get("soundModeLabel", ""),
            "nightMode": copy.deepcopy(self._night_mode_state),
            "presets": copy.deepcopy(DENON_AUDIO_PRESET_META),
            "telnetConnected": True,
            "seq": seq,
        }
        out["activePreset"] = detect_denon_active_preset(out)
        return out

    def _daemon_drop_socket(self, sock: socket.socket | None) -> None:
        with self._daemon_lock:
            if sock is not None and self._daemon_sock is sock:
                self._daemon_sock = None
                self._daemon_connected = False
                self._daemon_cond.notify_all()
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass

    def _daemon_send_raw(self, cmd: str) -> bool:
        with self._tx_lock:
            with self._daemon_lock:
                sock = self._daemon_sock
                if sock is None or not self._daemon_connected:
                    return False
            try:
                sock.sendall((cmd.strip() + "\r").encode("ascii"))
                with self._daemon_lock:
                    self._daemon_last_tx_mono = time.monotonic()
                return True
            except OSError:
                self._daemon_drop_socket(sock)
                return False

    def _is_daemon_state_hydrated_locked(self) -> bool:
        st = self._daemon_state
        pwr = str(st.get("power") or "").upper()
        if not pwr:
            return False
        if pwr == "STANDBY":
            return True
        return bool(st.get("input")) and bool(st.get("surround")) and (st.get("volumeAbs") is not None)

    def _daemon_bootstrap_queries(self, sock: socket.socket) -> None:
        boot_cmds = (
            "PW?",
            "SI?",
            "MV?",
            "MU?",
            "MS?",
            "PSMODE: ?",
            "PSCINEMA EQ. ?",
            "PSDCO ?",
            "PSDRC ?",
            "PSTONE CTRL ?",
            "PSBAS ?",
            "PSTRE ?",
            "CV?",
        )
        with self._tx_lock:
            for idx, q in enumerate(boot_cmds):
                if self._daemon_stop.is_set():
                    return
                with self._daemon_lock:
                    if self._daemon_sock is not sock or not self._daemon_connected:
                        return
                try:
                    sock.sendall((q + "\r").encode("ascii"))
                    with self._daemon_lock:
                        self._daemon_last_tx_mono = time.monotonic()
                except OSError:
                    self._daemon_drop_socket(sock)
                    return
                if idx < len(boot_cmds) - 1:
                    self._daemon_stop.wait(0.025)
        # Wait up to 0.5s until power + (STANDBY or input+surround+volumeAbs) are populated
        deadline = time.monotonic() + 0.50
        with self._daemon_lock:
            while not self._daemon_stop.is_set():
                if self._daemon_sock is not sock or not self._daemon_connected:
                    return
                if self._is_daemon_state_hydrated_locked():
                    break
                rem = deadline - time.monotonic()
                if rem <= 0.0:
                    break
                self._daemon_cond.wait(timeout=min(0.05, rem))
            # Brief drain window (bounded by remaining 0.5s budget) for trailing PS*/CV* tokens
            settle_rem = min(0.08, max(0.0, deadline - time.monotonic()))
            if settle_rem > 0.0 and self._daemon_sock is sock and self._daemon_connected:
                self._daemon_cond.wait(timeout=settle_rem)
            if self._daemon_sock is sock and self._daemon_connected and self._is_daemon_state_hydrated_locked():
                self._daemon_hydrated = True
                self._daemon_cond.notify_all()

    def _daemon_loop(self) -> None:
        backoff = 0.5
        keepalive_sec = 25.0
        keepalive_timeout_sec = 5.0
        while not self._daemon_stop.is_set():
            cfg = self._get_cfg()
            host = self._extract_host(cfg) if cfg.denon_enabled else ""
            if not host:
                self._daemon_stop.wait(2.0)
                continue
            sock: socket.socket | None = None
            try:
                with self._port23_lock:
                    sock = socket.create_connection((host, self._telnet_port), timeout=2.5)
                    try:
                        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    except OSError:
                        pass
                    try:
                        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
                    except OSError:
                        pass
                    sock.setblocking(False)
                    now_m = time.monotonic()
                    with self._daemon_lock:
                        self._daemon_sock = sock
                        self._daemon_host = host
                        self._daemon_connected = True
                        self._daemon_hydrated = False
                        self._daemon_state = self._blank_daemon_state()
                        self._daemon_last_rx_mono = now_m
                        self._daemon_last_tx_mono = now_m
                        self._daemon_rehydrate_at = 0.0
                        self._daemon_cond.notify_all()
                backoff = 0.5
                boot_t = threading.Thread(
                    target=self._daemon_bootstrap_queries,
                    args=(sock,),
                    name="denon-telnet-boot",
                    daemon=True,
                )
                boot_t.start()

                buf = ""
                ping_sent_at = 0.0
                while not self._daemon_stop.is_set():
                    cfg_now = self._get_cfg()
                    host_now = self._extract_host(cfg_now) if cfg_now.denon_enabled else ""
                    if host_now != host:
                        break
                    with self._daemon_lock:
                        if self._daemon_sock is not sock or not self._daemon_connected:
                            break
                        rehyd_at = self._daemon_rehydrate_at
                    now_m = time.monotonic()
                    if rehyd_at > 0.0 and now_m >= rehyd_at:
                        with self._daemon_lock:
                            self._daemon_rehydrate_at = 0.0
                        threading.Thread(
                            target=self._daemon_bootstrap_queries,
                            args=(sock,),
                            name="denon-telnet-rehydrate",
                            daemon=True,
                        ).start()

                    try:
                        r_ready, _, _ = select.select([sock], [], [], 0.25)
                    except (OSError, ValueError):
                        break

                    if r_ready:
                        try:
                            chunk = sock.recv(4096)
                        except BlockingIOError:
                            chunk = b""
                        except OSError:
                            break
                        if not chunk:
                            break
                        ping_sent_at = 0.0
                        buf += chunk.decode("ascii", errors="replace")
                        if len(buf) > 16384:
                            buf = buf[-4096:]
                        if "\r" in buf or "\n" in buf:
                            parts = re.split(r"[\r\n]+", buf)
                            buf = parts.pop()
                            with self._daemon_lock:
                                for p in parts:
                                    if p.strip():
                                        self._apply_daemon_token_locked(p)
                    else:
                        with self._daemon_lock:
                            last_rx = self._daemon_last_rx_mono
                        idle = time.monotonic() - last_rx
                        if ping_sent_at > 0.0:
                            if (time.monotonic() - ping_sent_at) >= keepalive_timeout_sec:
                                break
                        elif idle >= keepalive_sec:
                            # Non-blocking _tx_lock acquire prevents ABBA deadlock if another thread
                            # holds _tx_lock while waiting for this reader loop to deliver tokens!
                            if self._tx_lock.acquire(blocking=False):
                                try:
                                    with self._daemon_lock:
                                        active_sock = self._daemon_sock if self._daemon_connected else None
                                    if active_sock is not sock:
                                        break
                                    try:
                                        sock.sendall(b"PW?\r")
                                        tx_now = time.monotonic()
                                        with self._daemon_lock:
                                            self._daemon_last_tx_mono = tx_now
                                        ping_sent_at = tx_now
                                    except OSError:
                                        break
                                finally:
                                    self._tx_lock.release()
            except OSError:
                pass
            finally:
                self._daemon_drop_socket(sock)
                with self._daemon_lock:
                    self._daemon_reconnects += 1
            if not self._daemon_stop.is_set():
                self._daemon_stop.wait(backoff)
                backoff = min(5.0, backoff * 1.8)

    def _daemon_run_session(
        self,
        cfg: HouseAudioConfig,
        cmds: Sequence[str],
        *,
        is_query: bool = False,
        spacing_sec: float = 0.09,
        follow_up_queries: Sequence[str] | None = None,
    ) -> dict[str, Any] | None:
        """Execute a Telnet batch/query over the live persistent socket without opening a 2nd port-23 connection."""
        clean_cmds = [str(c).strip() for c in cmds if str(c).strip()]
        clean_fq = [str(c).strip() for c in (follow_up_queries or []) if str(c).strip()]
        host = self._extract_host(cfg)
        with self._tx_lock:
            with self._daemon_lock:
                sock = self._daemon_sock
                if sock is None or not self._daemon_connected or self._daemon_host != host:
                    return None
                cap: list[str] = []
                self._daemon_capture = cap
                start_seq = self._daemon_seq
            responses: dict[str, str] = {}
            try:
                def _run_queries(q_list: Sequence[str]) -> bool:
                    if not q_list:
                        return True
                    has_cv = any(str(q).strip().upper() == "CV?" for q in q_list)
                    with self._daemon_lock:
                        cap.clear()
                        seq_before = self._daemon_seq
                    for qi, q_str in enumerate(q_list):
                        sock.sendall((q_str + "\r").encode("ascii"))
                        if qi < len(q_list) - 1:
                            self._sleep(0.025)
                    self._sleep(0.04)
                    # Quiet-window idle timeout (60ms since last received token) bounded by outer deadline
                    # (never shrink outer_deadline on token #1 so multi-line CV? bursts never truncate).
                    outer_deadline = time.monotonic() + (0.45 if has_cv else 0.35)
                    quiet_sec = 0.06
                    with self._daemon_lock:
                        last_seen = self._daemon_seq
                        last_tok_mono = time.monotonic() if last_seen > seq_before else 0.0
                        while True:
                            now_m = time.monotonic()
                            rem_outer = outer_deadline - now_m
                            if rem_outer <= 0.0 or not self._daemon_connected:
                                break
                            if has_cv and "CVEND" in cap:
                                if len(q_list) == 1 or (last_tok_mono > 0.0 and (now_m - last_tok_mono) >= 0.03):
                                    break
                            if last_seen > seq_before:
                                rem_quiet = quiet_sec - (now_m - last_tok_mono)
                                if rem_quiet <= 0.0:
                                    break
                                wait_t = min(rem_outer, rem_quiet)
                            else:
                                wait_t = rem_outer
                            self._daemon_cond.wait(timeout=max(0.005, wait_t))
                            if self._daemon_seq > last_seen:
                                last_seen = self._daemon_seq
                                last_tok_mono = time.monotonic()
                        responses[q_list[0]] = "\r".join(cap)
                    return True

                if is_query:
                    _run_queries(clean_cmds)
                else:
                    has_followup = bool(clean_fq)
                    for idx, c_str in enumerate(clean_cmds):
                        sock.sendall((c_str + "\r").encode("ascii"))
                        has_more = (idx < len(clean_cmds) - 1) or has_followup
                        up = c_str.upper()
                        if up.startswith("SI"):
                            wait_s = max(0.40, spacing_sec) if has_more else 0.08
                        elif up.startswith("MS"):
                            wait_s = max(0.22, spacing_sec) if has_more else 0.05
                        elif up.startswith("PS"):
                            wait_s = max(0.10, spacing_sec) if has_more else 0.04
                        else:
                            wait_s = spacing_sec if has_more else 0.03
                        self._sleep(wait_s)
                    if clean_fq:
                        _run_queries(clean_fq)
                with self._daemon_lock:
                    self._daemon_last_tx_mono = time.monotonic()
                return {"ok": True, "host": host, "responses": responses, "persistent": True, "seq": start_seq}
            except OSError:
                self._daemon_drop_socket(sock)
                return None
            finally:
                with self._daemon_lock:
                    self._daemon_capture = None

    def _daemon_send_fast_single(
        self,
        cfg: HouseAudioConfig,
        cmd: str,
        *,
        wait_kind: str = "mv",
        expect_unchanged: bool = False,
        timeout_sec: float = 0.18,
    ) -> dict[str, Any] | None:
        """Send one MV/MU/PW command over the persistent Telnet pipe and wait ~15-40ms for Denon's live push."""
        host = self._extract_host(cfg)
        with self._tx_lock:
            with self._daemon_lock:
                sock = self._daemon_sock
                if sock is None or not self._daemon_connected or self._daemon_host != host:
                    return None
                if wait_kind == "mv":
                    seq0 = self._daemon_mv_seq
                elif wait_kind == "mu":
                    seq0 = self._daemon_mu_seq
                else:
                    seq0 = self._daemon_pw_seq
            try:
                sock.sendall((cmd.strip() + "\r").encode("ascii"))
            except OSError:
                self._daemon_drop_socket(sock)
                return None
            wait_lim = 0.04 if expect_unchanged else float(timeout_sec)
            deadline = time.monotonic() + wait_lim
            confirmed = False
            with self._daemon_lock:
                self._daemon_last_tx_mono = time.monotonic()
                while True:
                    cur_seq = (
                        self._daemon_mv_seq if wait_kind == "mv"
                        else (self._daemon_mu_seq if wait_kind == "mu" else self._daemon_pw_seq)
                    )
                    if cur_seq > seq0:
                        confirmed = True
                        break
                    rem = deadline - time.monotonic()
                    if rem <= 0.0 or not self._daemon_connected:
                        break
                    self._daemon_cond.wait(timeout=rem)
        snap = self._daemon_snapshot_dict(cfg)
        if snap is None:
            return None
        return {"ok": True, "confirmed": confirmed, "via": "telnet_persistent", "state": snap}

    def fast_set_volume_abs(self, raw_val: float, *, min_abs: float = 20.0) -> dict[str, Any]:
        """Ultra-fast (~20-45 ms) Denon volume setter using persistent Telnet push (with HTTP/Telnet fallback)."""
        with self._lock:
            cfg = self._get_cfg()
            if not cfg.denon_enabled:
                return {"ok": False, "error": "Denon AVR disabled"}
            host = self._extract_host(cfg)
            if not host:
                return {"ok": False, "error": "Denon host empty"}
            max_abs = float(self._mvmax_abs or 80.0)
            clamped = round(max(float(min_abs), min(max_abs, float(raw_val))) * 2.0) / 2.0
            mv_cmd = vol_abs_to_denon_mv(clamped)
            vol_str = str(int(clamped)) if clamped.is_integer() else f"{clamped:.1f}"

            if self._telnet_exec is None and self.is_telnet_daemon_connected():
                with self._daemon_lock:
                    cur_v = self._daemon_state.get("volumeAbs")
                    already_same = cur_v is not None and abs(float(cur_v) - clamped) < 0.1
                fast = self._daemon_send_fast_single(cfg, mv_cmd, wait_kind="mv", expect_unchanged=already_same)
                if fast and fast.get("ok"):
                    st = fast["state"]
                    # If Denon didn't echo an unchanged value, ensure requested level is reflected
                    if st.get("volumeAbs") is None or (not fast.get("confirmed") and already_same):
                        st["volumeAbs"] = clamped
                        st["volumeDb"] = round(clamped - 80.0, 1)
                    self._live_state_cache = copy.deepcopy(st)
                    self._live_state_mono = time.monotonic()
                    if st.get("volumeDb") is not None:
                        self.last_status = {
                            "ok": True,
                            "power": st.get("power") or "ON",
                            "input": st.get("input") or "",
                            "volumeDb": st.get("volumeDb"),
                            "volumeAbs": st.get("volumeAbs"),
                            "muted": bool(st.get("muted")),
                            "surround": st.get("surround") or "",
                        }
                        self._last_status_mono = self._live_state_mono
                    return {
                        "ok": True,
                        "command": mv_cmd,
                        "via": "telnet_persistent",
                        "confirmed": bool(fast.get("confirmed")),
                        "volumeAbs": st.get("volumeAbs"),
                        "volumeDb": st.get("volumeDb"),
                        "state": st,
                        "message": f"Vol {vol_str}",
                    }

            if self._telnet_exec is not None:
                res = self.send_remote_commands([mv_cmd])
                if res.get("ok"):
                    res["message"] = f"Vol {vol_str}"
                return res

            # HTTP fast fallback (no 8-query Telnet scrape!)
            h_res = self.send_command(mv_cmd)
            if not h_res.get("ok"):
                return {"ok": False, "error": str(h_res.get("error") or "Denon volume failed")}
            v_db = round(clamped - 80.0, 1)
            base_st = copy.deepcopy(self._live_state_cache) if isinstance(self._live_state_cache, dict) else {"ok": True, "host": host, "power": "ON"}
            base_st["ok"] = True
            base_st["power"] = base_st.get("power") or "ON"
            base_st["volumeAbs"] = clamped
            base_st["volumeDb"] = v_db
            base_st["volumeMaxAbs"] = max_abs
            base_st["volumeMaxDb"] = round(max_abs - 80.0, 1)
            self._live_state_cache = copy.deepcopy(base_st)
            self._live_state_mono = time.monotonic()
            self.last_status["volumeAbs"] = clamped
            self.last_status["volumeDb"] = v_db
            self._last_status_mono = self._live_state_mono
            return {
                "ok": True,
                "command": mv_cmd,
                "via": "http",
                "volumeAbs": clamped,
                "volumeDb": v_db,
                "state": base_st,
                "message": f"Vol {vol_str}",
            }

    def fast_step_volume_abs(self, delta: float, *, base_abs: float | None = None, min_abs: float = 20.0) -> dict[str, Any]:
        """Step Denon volume by `delta` from live daemon state (or explicit `base_abs`) in ~20-45 ms."""
        with self._lock:
            cur_abs = float(base_abs) if base_abs is not None else None
            if cur_abs is None:
                with self._daemon_lock:
                    dv = self._daemon_state.get("volumeAbs") if (self._daemon_connected and self._daemon_hydrated) else None
                if dv is not None:
                    cur_abs = float(dv)
            if cur_abs is None:
                live_st = self.get_live_remote_state()
                if not live_st.get("ok"):
                    return {"ok": False, "error": str(live_st.get("error") or "Denon unreachable")}
                raw_v = live_st.get("volumeAbs")
                cur_abs = float(raw_v) if raw_v is not None else None
            if cur_abs is None:
                return {"ok": False, "error": "Denon volume unknown"}
            return self.fast_set_volume_abs(cur_abs + float(delta), min_abs=min_abs)

    def fast_set_mute(self, muted: bool) -> dict[str, Any]:
        """Ultra-fast Denon mute/unmute over persistent Telnet (with fallback)."""
        want = bool(muted)
        cmd = "MUON" if want else "MUOFF"
        with self._lock:
            cfg = self._get_cfg()
            if not cfg.denon_enabled:
                return {"ok": False, "error": "Denon AVR disabled"}
            if self._telnet_exec is None and self.is_telnet_daemon_connected():
                with self._daemon_lock:
                    same = bool(self._daemon_state.get("muted")) == want
                fast = self._daemon_send_fast_single(cfg, cmd, wait_kind="mu", expect_unchanged=same)
                if fast and fast.get("ok"):
                    st = fast["state"]
                    st["muted"] = want
                    self._live_state_cache = copy.deepcopy(st)
                    self._live_state_mono = time.monotonic()
                    self.last_status["muted"] = want
                    return {
                        "ok": True,
                        "command": cmd,
                        "via": "telnet_persistent",
                        "muted": want,
                        "state": st,
                        "message": "Muted" if want else "Unmuted",
                    }
            res = self.send_remote_commands([cmd])
            if res.get("ok"):
                res["message"] = "Muted" if want else "Unmuted"
            return res

    def _telnet_session(
        self,
        cfg: HouseAudioConfig,
        cmds: Sequence[str],
        *,
        is_query: bool = False,
        spacing_sec: float = 0.09,
        timeout: float = 2.5,
        follow_up_queries: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        host = self._extract_host(cfg)
        if not host:
            return {"ok": False, "error": "Denon host empty", "responses": {}}
        if self._telnet_exec is not None:
            return self._telnet_exec(host, list(cmds), bool(is_query))
        if not self._allow_network or self._http_get is not None:
            return {"ok": False, "error": "Network disabled", "responses": {}}
        if self.is_telnet_daemon_connected():
            d_res = self._daemon_run_session(
                cfg,
                cmds,
                is_query=is_query,
                spacing_sec=spacing_sec,
                follow_up_queries=follow_up_queries,
            )
            if d_res is not None:
                return d_res
        sock: socket.socket | None = None
        responses: dict[str, str] = {}
        clean_cmds = [str(c).strip() for c in cmds if str(c).strip()]
        clean_fq = [str(c).strip() for c in (follow_up_queries or []) if str(c).strip()]

        def _drain_pipelined(q_list: Sequence[str]) -> None:
            if not q_list or sock is None:
                return
            for qi, q_str in enumerate(q_list):
                sock.sendall((q_str + "\r").encode("ascii"))
                if qi < len(q_list) - 1:
                    self._sleep(0.025)
            self._sleep(0.04)
            sock.settimeout(0.18)
            chunks: list[str] = []
            while True:
                try:
                    data = sock.recv(4096)
                    if not data:
                        break
                    chunks.append(data.decode("ascii", errors="replace"))
                    sock.settimeout(0.06)
                except socket.timeout:
                    break
            responses[q_list[0]] = "".join(chunks)

        try:
            with self._port23_lock:
                if self.is_telnet_daemon_connected():
                    daemon_ready = True
                else:
                    daemon_ready = False
                    sock = socket.create_connection((host, self._telnet_port), timeout=timeout)
                    sock.settimeout(0.03)
                    try:
                        while sock.recv(4096):
                            pass
                    except socket.timeout:
                        pass
                    if is_query:
                        _drain_pipelined(clean_cmds)
                    else:
                        has_followup = bool(clean_fq)
                        for idx, c_str in enumerate(clean_cmds):
                            sock.sendall((c_str + "\r").encode("ascii"))
                            has_more = (idx < len(clean_cmds) - 1) or has_followup
                            up = c_str.upper()
                            if up.startswith("SI"):
                                wait_s = max(0.40, spacing_sec) if has_more else 0.08
                            elif up.startswith("MS"):
                                wait_s = max(0.22, spacing_sec) if has_more else 0.06
                            elif up.startswith("PS"):
                                wait_s = max(0.10, spacing_sec) if has_more else 0.05
                            else:
                                wait_s = spacing_sec if has_more else 0.04
                            self._sleep(wait_s)
                            try:
                                while sock.recv(1024):
                                    pass
                            except socket.timeout:
                                pass
                        if clean_fq:
                            _drain_pipelined(clean_fq)
                    return {"ok": True, "host": host, "responses": responses}
            if daemon_ready:
                d_res = self._daemon_run_session(
                    cfg,
                    cmds,
                    is_query=is_query,
                    spacing_sec=spacing_sec,
                    follow_up_queries=follow_up_queries,
                )
                if d_res is not None:
                    return d_res
                return {"ok": False, "host": host, "error": "Denon daemon disconnected", "responses": responses}
        except Exception as exc:
            return {"ok": False, "host": host, "error": str(exc), "responses": responses}
        finally:
            if sock is not None:
                try:
                    sock.close()
                except Exception:
                    pass

    def _apply_preset_and_verify_cv(
        self,
        cfg: HouseAudioConfig,
        preset: dict[str, Any],
    ) -> tuple[bool, list[str], str]:
        send_cmds = _build_denon_preset_commands(preset)
        s_res = self._telnet_session(cfg, send_cmds, is_query=False)
        if not s_res.get("ok"):
            return False, send_cmds, str(s_res.get("error") or "Denon telnet apply failed")
        if self._telnet_exec is None and isinstance(preset.get("cv"), dict):
            q_res = self._telnet_session(cfg, ["CV?"], is_query=True)
            if q_res.get("ok"):
                actual_cv = (_parse_denon_dsp_snapshot(q_res.get("responses") or {}).get("cv") or {})
                retry_cmds = [
                    f"{ch} {val}"
                    for ch, val in preset["cv"].items()
                    if ch in _NIGHT_MODE_CV_KEYS and actual_cv.get(ch) != str(val)
                ]
                if retry_cmds:
                    self._telnet_session(cfg, retry_cmds, is_query=False, spacing_sec=0.22)
        return True, send_cmds, ""

    def set_night_mode(
        self,
        enabled: bool,
        *,
        overrides: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Enable or disable Denon Night Mode, snapshotting & restoring pre-Night-Mode settings."""
        want = bool(enabled)
        with self._lock:
            cfg = self._get_cfg()
            if not cfg.denon_enabled:
                return {"ok": False, "enabled": self._night_mode_state["enabled"], "error": "Denon AVR is disabled"}
            host = self._extract_host(cfg)
            if not host:
                return {"ok": False, "enabled": self._night_mode_state["enabled"], "error": "Denon host empty"}

            if want:
                snap = self._night_mode_state.get("snapshot")
                if not self._night_mode_state.get("enabled") or not isinstance(snap, dict):
                    q_cmds = ["MS?", "PSDCO ?", "PSDRC ?", "PSTONE CTRL ?", "PSBAS ?", "PSTRE ?", "CV?"]
                    q_res = self._telnet_session(cfg, q_cmds, is_query=True)
                    if not q_res.get("ok"):
                        err = str(q_res.get("error") or "Denon telnet query failed")
                        self._night_mode_state["lastError"] = err
                        self._save_night_mode_state()
                        return {"ok": False, "enabled": self._night_mode_state["enabled"], "error": err}
                    parsed = _parse_denon_dsp_snapshot(q_res.get("responses") or {})
                    snap = _merge_denon_preset(DEFAULT_NORMAL_MODE_RESTORE, parsed)

                preset = _merge_denon_preset(DEFAULT_NIGHT_MODE_PRESET, overrides)
                ok, send_cmds, err = self._apply_preset_and_verify_cv(cfg, preset)
                if not ok:
                    self._night_mode_state["lastError"] = err
                    self._save_night_mode_state()
                    return {"ok": False, "enabled": self._night_mode_state["enabled"], "error": err}

                self._night_mode_state = {
                    "enabled": True,
                    "updatedAtMs": int(time.time() * 1000),
                    "preset": preset,
                    "snapshot": snap,
                    "lastApplied": send_cmds,
                    "lastError": "",
                }
                self._save_night_mode_state()
                self._last_status_mono = 0.0
                self._last_audio_info_mono = 0.0
                self._live_state_mono = 0.0
                return {
                    "ok": True,
                    "enabled": True,
                    "mode": "night",
                    "commands": send_cmds,
                    "state": copy.deepcopy(self._night_mode_state),
                    "message": "Denon Night Mode ON",
                }

            # Restore Normal Mode from persisted snapshot (falling back cleanly to defaults)
            snap_raw = self._night_mode_state.get("snapshot")
            restore_preset = _merge_denon_preset(
                DEFAULT_NORMAL_MODE_RESTORE,
                snap_raw if isinstance(snap_raw, dict) else None,
            )
            ok, send_cmds, err = self._apply_preset_and_verify_cv(cfg, restore_preset)
            if not ok:
                self._night_mode_state["lastError"] = err
                self._save_night_mode_state()
                return {"ok": False, "enabled": self._night_mode_state["enabled"], "error": err}

            self._night_mode_state = {
                "enabled": False,
                "updatedAtMs": int(time.time() * 1000),
                "preset": self._night_mode_state.get("preset") or copy.deepcopy(DEFAULT_NIGHT_MODE_PRESET),
                "snapshot": restore_preset,
                "lastApplied": send_cmds,
                "lastError": "",
            }
            self._save_night_mode_state()
            self._last_status_mono = 0.0
            self._last_audio_info_mono = 0.0
            self._live_state_mono = 0.0
            return {
                "ok": True,
                "enabled": False,
                "mode": "normal",
                "commands": send_cmds,
                "state": copy.deepcopy(self._night_mode_state),
                "message": "Denon Normal Mode",
            }

    def _fetch_denon_audio_info_sync(self, cfg: HouseAudioConfig) -> dict[str, str]:
        """Synchronously read incoming audio Signal / Format / Fs from Denon web status."""
        base = self._base_url(cfg)
        if not base or (not self._allow_network and self._http_get is None):
            return {}
        try:
            self._do_get(f"{base}/SETUP/INFORMATION/r_information.asp", 2.0)
            code, raw = self._do_get(f"{base}/SETUP/INFORMATION/d_information.asp", 6.0)
            if code >= 400:
                return {}
            html = raw.decode("utf-8", errors="ignore")
            clean = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html, flags=re.S | re.I)
            txt = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", clean)).strip()
            txt = txt.replace("\xa0", " ")
            m_blk = re.search(r"AUDIO\s+(.*?)\s+VIDEO", txt)
            blk = m_blk.group(1) if m_blk else txt[:400]
            info: dict[str, str] = {}
            m_sig = re.search(r"Signal\s+(.+?)\s+Format\b", blk)
            m_fmt = re.search(r"Format\s+(\S+)\s+Fs\b", blk)
            m_fs = re.search(r"Fs\s+(\S+)", blk)
            m_sm = re.search(r"Sound Mode\s+(.+?)\s+Signal\b", blk)
            if m_sig:
                info["signal"] = m_sig.group(1).strip()
            if m_fmt:
                info["format"] = m_fmt.group(1).strip()
            if m_fs:
                info["fs"] = m_fs.group(1).strip()
            if m_sm:
                info["soundModeLabel"] = m_sm.group(1).strip()
            return info
        except Exception:
            return {}

    def _fetch_denon_audio_info(self, cfg: HouseAudioConfig, *, force: bool = False) -> dict[str, str]:
        """Read incoming audio Signal / Format / Fs (non-blocking background refresh on live AVR)."""
        base = self._base_url(cfg)
        if not base or (not self._allow_network and self._http_get is None):
            return {}
        now = time.monotonic()
        if self._http_get is not None:
            info = self._fetch_denon_audio_info_sync(cfg)
            with self._audio_info_lock:
                if info:
                    self._last_audio_info = dict(info)
                    self._last_audio_info_mono = now
                return dict(self._last_audio_info)

        should_spawn = False
        with self._audio_info_lock:
            if (force or not self._last_audio_info or (now - self._last_audio_info_mono) >= 12.0) and not self._audio_info_inflight:
                self._audio_info_inflight = True
                should_spawn = True
            snap = dict(self._last_audio_info)

        if should_spawn:
            def _bg_refresh() -> None:
                info: dict[str, str] = {}
                try:
                    info = self._fetch_denon_audio_info_sync(cfg)
                finally:
                    with self._audio_info_lock:
                        if info:
                            self._last_audio_info = dict(info)
                            self._last_audio_info_mono = time.monotonic()
                        else:
                            self._last_audio_info_mono = time.monotonic() - 6.0
                        self._audio_info_inflight = False

            threading.Thread(target=_bg_refresh, daemon=True).start()

        return snap

    def _enrich_live_remote_state(self, cfg: HouseAudioConfig, host: str, responses: dict[str, str]) -> dict[str, Any]:
        parsed = _parse_denon_live_remote_responses(responses, default_mvmax_abs=self._mvmax_abs)
        if parsed.get("volumeMaxAbs"):
            self._mvmax_abs = float(parsed["volumeMaxAbs"])
        sig_info = self._fetch_denon_audio_info(cfg)
        out: dict[str, Any] = {
            "ok": True,
            "host": host,
            **parsed,
            "signal": sig_info.get("signal", ""),
            "format": sig_info.get("format", ""),
            "fs": sig_info.get("fs", ""),
            "soundModeLabel": sig_info.get("soundModeLabel", ""),
            "nightMode": copy.deepcopy(self._night_mode_state),
            "presets": copy.deepcopy(DENON_AUDIO_PRESET_META),
        }
        out["activePreset"] = detect_denon_active_preset(out)
        return out

    def get_live_remote_state(self, *, force: bool = False) -> dict[str, Any]:
        """Query live Denon Telnet + HTTP signal metadata for the `/denon` remote control UI."""
        # If another Denon command (preset switch / voice duck) currently holds the lock,
        # serve a recent cached state instead of stalling the Room sheet past its 3.5s HTTP timeout.
        acquired = self._lock.acquire(timeout=1.2)
        if not acquired:
            cached = self._live_state_cache
            if cached is not None and (time.monotonic() - self._live_state_mono) < 60.0:
                out = copy.deepcopy(cached)
                out["busy"] = True
                return out
            self._lock.acquire()
        try:
            cfg = self._get_cfg()
            if not cfg.denon_enabled:
                return {"ok": False, "disabled": True, "error": "Denon AVR disabled"}
            host = self._extract_host(cfg)
            if not host:
                return {"ok": False, "error": "Denon host empty"}
            now_m = time.monotonic()
            # Fast RAM hit when persistent Telnet daemon is live & hydrated (Denon pushes all changes live!)
            if self._telnet_exec is None and self.is_telnet_daemon_connected():
                if not force:
                    snap = self._daemon_snapshot_dict(cfg)
                    if snap is not None:
                        self._live_state_cache = copy.deepcopy(snap)
                        self._live_state_mono = now_m
                        return snap
                else:
                    # Force refresh over the ALREADY-OPEN socket (quick core queries ~80ms instead of 1.7s!)
                    q_fast = ["PW?", "SI?", "MV?", "MU?", "MS?"]
                    q_res = self._daemon_run_session(cfg, q_fast, is_query=True)
                    snap = self._daemon_snapshot_dict(cfg) if q_res is not None else None
                    if snap is not None:
                        self._live_state_cache = copy.deepcopy(snap)
                        self._live_state_mono = time.monotonic()
                        return snap
            if not force and self._live_state_cache is not None and (now_m - self._live_state_mono) < 1.5:
                return copy.deepcopy(self._live_state_cache)
            # Note: `MS?` returns surround mode + PSDCO + PSDRC + PSBAS + PSTRE + PSTONE CTRL in one reply.
            q_cmds = [
                "PW?",
                "SI?",
                "MV?",
                "MU?",
                "MS?",
                "PSMODE: ?",
                "PSCINEMA EQ. ?",
                "CV?",
            ]
            q_res = self._telnet_session(cfg, q_cmds, is_query=True)
            if not q_res.get("ok"):
                return {"ok": False, "error": str(q_res.get("error") or "Denon telnet query failed")}
            out = self._enrich_live_remote_state(cfg, host, q_res.get("responses") or {})
            self._live_state_cache = copy.deepcopy(out)
            self._live_state_mono = time.monotonic()
            return out
        finally:
            self._lock.release()

    def apply_audio_preset(
        self,
        preset_id: str,
        *,
        blast_guard: bool = True,
        blast_drop: float = 8.0,
        blast_cap_abs: float = 65.0,
    ) -> dict[str, Any]:
        """Apply a canonical sound-mode preset in one TCP session, with Music-5ch blast-guard."""
        pid = normalize_denon_preset_id(preset_id)
        if not pid:
            return {"ok": False, "error": f"Unknown Denon preset: {preset_id}"}
        spec = DENON_AUDIO_PRESET_MAP[pid]

        with self._lock:
            cfg = self._get_cfg()
            if not cfg.denon_enabled:
                return {"ok": False, "error": "Denon AVR is disabled"}
            host = self._extract_host(cfg)
            if not host:
                return {"ok": False, "error": "Denon host empty"}

            # Check live power, input, surround & volume for Music 5ch Cube input return & blast-guard
            cur_power = ""
            cur_input = ""
            cur_surround = ""
            cur_vol_abs: float | None = None
            if pid == "music_5ch":
                # Prefer live persistent Telnet daemon push state first so instant input transitions
                # (e.g. Matt connecting AirPlay) are never masked by a <5 s _live_state_cache snapshot.
                if self._telnet_exec is None:
                    with self._daemon_lock:
                        if self._daemon_connected and self._daemon_hydrated:
                            cur_power = str(self._daemon_state.get("power") or "").upper()
                            cur_input = str(self._daemon_state.get("input") or "").upper()
                            cur_surround = str(self._daemon_state.get("surround") or "").upper()
                            raw_v = self._daemon_state.get("volumeAbs")
                            cur_vol_abs = float(raw_v) if raw_v is not None else None
                if not cur_power or not cur_input or (blast_guard and cur_vol_abs is None):
                    now_m = time.monotonic()
                    if (
                        self._live_state_cache is not None
                        and (now_m - self._live_state_mono) < 5.0
                        and self._live_state_cache.get("ok")
                    ):
                        cur_power = cur_power or str(self._live_state_cache.get("power") or "").upper()
                        cur_input = cur_input or str(self._live_state_cache.get("input") or "").upper()
                        cur_surround = cur_surround or str(self._live_state_cache.get("surround") or "").upper()
                        if cur_vol_abs is None:
                            raw_v = self._live_state_cache.get("volumeAbs")
                            cur_vol_abs = float(raw_v) if raw_v is not None else None
                if not cur_power or not cur_input or (blast_guard and cur_vol_abs is None):
                    pre_q = self._telnet_session(cfg, ["PW?", "SI?", "MV?", "MS?"], is_query=True)
                    if pre_q.get("ok"):
                        pre_p = _parse_denon_live_remote_responses(
                            pre_q.get("responses") or {},
                            default_mvmax_abs=self._mvmax_abs,
                        )
                        if pre_p.get("volumeMaxAbs"):
                            self._mvmax_abs = float(pre_p["volumeMaxAbs"])
                        cur_power = str(pre_p.get("power") or "").upper()
                        cur_input = str(pre_p.get("input") or "").upper()
                        cur_surround = str(pre_p.get("surround") or "").upper()
                        raw_v = pre_p.get("volumeAbs")
                        cur_vol_abs = float(raw_v) if raw_v is not None else None

            blast_guarded = False
            guarded_abs: float | None = None
            switched_input = False
            send_cmds = _build_denon_preset_commands(spec)
            if pid == "music_5ch" and cur_input not in CUBE_DENON_INPUTS:
                # Multichannel / Music 5ch always returns Denon input to Fire TV Cube (MPLAY),
                # cleanly exiting AirPlay or TV/Optical without resending SIMPLAY when already on Cube.
                send_cmds = ["SIMPLAY", *send_cmds]
                switched_input = True
            if (
                pid == "music_5ch"
                and blast_guard
                and cur_power == "ON"
                and "MCH" not in cur_surround
                and cur_vol_abs is not None
                and cur_vol_abs > float(blast_cap_abs)
            ):
                guarded_abs = round(min(float(blast_cap_abs), max(20.0, cur_vol_abs - float(blast_drop))) * 2.0) / 2.0
                if guarded_abs < cur_vol_abs:
                    blast_guarded = True
                    # Drop Master Volume BEFORE switching input or engaging +6..10 dB louder 5-channel stereo
                    send_cmds = [vol_abs_to_denon_mv(guarded_abs), *send_cmds]

            # Diff unchanged PS*/CV*/MS* commands against hydrated daemon state when staying on the same
            # surround mode & input (Denon resets per-mode DSP on MS*/SI* changes, so keep full set then).
            daemon_hydrated = False
            daemon_snap: dict[str, Any] = {}
            diff_ran = False
            skipped_cmds: list[str] = []
            if self._telnet_exec is None:
                with self._daemon_lock:
                    daemon_hydrated = bool(self._daemon_connected and self._daemon_hydrated)
                    if daemon_hydrated:
                        daemon_snap = copy.deepcopy(self._daemon_state)
            if daemon_hydrated and not switched_input and not blast_guarded:
                cur_ms_raw = str(daemon_snap.get("surround") or "").strip().upper()
                want_ms = str(spec.get("surround") or "").strip().upper()
                want_ms_name = want_ms[2:] if want_ms.startswith("MS") else want_ms
                same_surround = bool(
                    cur_ms_raw
                    and want_ms_name
                    and (
                        cur_ms_raw == want_ms_name
                        or cur_ms_raw == want_ms
                        or (want_ms_name == "DOLBY DIGITAL" and "DOLBY" in cur_ms_raw)
                        or (want_ms_name == "MCH STEREO" and "MCH" in cur_ms_raw)
                    )
                )
                if same_surround:
                    diff_ran = True
                    cur_dco = str(daemon_snap.get("dco") or "").strip().upper()
                    cur_drc = str(daemon_snap.get("drc") or "").strip().upper()
                    cur_ps_mode = str(daemon_snap.get("psMode") or "").strip().upper()
                    raw_tone = daemon_snap.get("toneCtrl")
                    if raw_tone is True:
                        cur_tone = "ON"
                    elif raw_tone is False:
                        cur_tone = "OFF"
                    else:
                        cur_tone = str(raw_tone or "").strip().upper()
                    cur_bas = daemon_snap.get("bassDb")
                    cur_tre = daemon_snap.get("trebleDb")
                    cur_cv_db = daemon_snap.get("cvDb") if isinstance(daemon_snap.get("cvDb"), dict) else {}
                    filtered: list[str] = []
                    for c in send_cmds:
                        cu = c.strip().upper()
                        if cu.startswith("MS"):
                            skipped_cmds.append(c)
                            continue
                        if cu.startswith("PSMODE:"):
                            want_mode = cu.split(":", 1)[1].strip()
                            if cur_ps_mode and cur_ps_mode == want_mode:
                                skipped_cmds.append(c)
                                continue
                        if cu.startswith("PSDCO ") and cur_dco and cu.split(" ", 1)[1] == cur_dco:
                            skipped_cmds.append(c)
                            continue
                        if cu.startswith("PSDRC ") and cur_drc and cu.split(" ", 1)[1] == cur_drc:
                            skipped_cmds.append(c)
                            continue
                        if cu == "PSTONE CTRL ON" and cur_tone == "ON":
                            skipped_cmds.append(c)
                            continue
                        if cu == "PSTONE CTRL OFF" and cur_tone == "OFF":
                            skipped_cmds.append(c)
                            continue
                        if cu.startswith("PSBAS ") and cur_bas is not None:
                            try:
                                if abs(_denon_code_to_offset(cu.split(" ", 1)[1], 50.0) - float(cur_bas)) < 0.05:
                                    skipped_cmds.append(c)
                                    continue
                            except Exception:
                                pass
                        if cu.startswith("PSTRE ") and cur_tre is not None:
                            try:
                                if abs(_denon_code_to_offset(cu.split(" ", 1)[1], 50.0) - float(cur_tre)) < 0.05:
                                    skipped_cmds.append(c)
                                    continue
                            except Exception:
                                pass
                        if cu.startswith("CV") and " " in cu:
                            ch_k, ch_v = cu.split(" ", 1)
                            if ch_k in cur_cv_db and cur_cv_db[ch_k] is not None:
                                try:
                                    if abs(_denon_code_to_offset(ch_v, 50.0) - float(cur_cv_db[ch_k])) < 0.05:
                                        skipped_cmds.append(c)
                                        continue
                                except Exception:
                                    pass
                        filtered.append(c)
                    send_cmds = filtered

            if diff_ran and not send_cmds:
                # Zero-diff short-circuit: preset already active -> zero Telnet writes and zero readback!
                if bool(self._night_mode_state.get("enabled")) != (pid == "night"):
                    self._night_mode_state["enabled"] = (pid == "night")
                    self._night_mode_state["updatedAtMs"] = int(time.time() * 1000)
                    self._night_mode_state["lastError"] = ""
                    self._save_night_mode_state()
                snap = self._daemon_snapshot_dict(cfg)
                if snap is not None:
                    self._live_state_cache = copy.deepcopy(snap)
                    self._live_state_mono = time.monotonic()
                label = str(spec["label"])
                msg = f"Denon {label}"
                speech = f"{label} mode" if pid != "night" else "Night mode on"
                return {
                    "ok": True,
                    "alreadyActive": True,
                    "preset": pid,
                    "label": label,
                    "switchedInput": False,
                    "blastGuarded": False,
                    "previousVolumeAbs": None,
                    "guardedVolumeAbs": None,
                    "commands": [],
                    "skippedCommands": skipped_cmds,
                    "state": snap if snap is not None else copy.deepcopy(self._live_state_cache or {}),
                    "message": msg,
                    "speech": speech,
                }

            self._live_state_mono = 0.0
            self._last_status_mono = 0.0
            self._last_audio_info_mono = 0.0
            q_cmds = (
                ["MS?", "CV?"]
                if daemon_hydrated
                else ["PW?", "SI?", "MV?", "MU?", "MS?", "PSMODE: ?", "PSCINEMA EQ. ?", "CV?"]
            )
            cv_targets = {
                ch: str(val)
                for ch, val in (spec.get("cv") or {}).items()
                if ch in _NIGHT_MODE_CV_KEYS and str(val).strip()
            }

            if self._telnet_exec is None:
                s_res = self._telnet_session(cfg, send_cmds, is_query=False, follow_up_queries=q_cmds)
                if not s_res.get("ok"):
                    return {"ok": False, "error": str(s_res.get("error") or "Denon telnet preset apply failed")}
                if cv_targets:
                    actual_cv = (_parse_denon_dsp_snapshot(s_res.get("responses") or {}).get("cv") or {})
                    retry_cmds = [f"{ch} {val}" for ch, val in cv_targets.items() if actual_cv.get(ch) != val]
                    if retry_cmds:
                        s_res = self._telnet_session(
                            cfg, retry_cmds, is_query=False, spacing_sec=0.14, follow_up_queries=q_cmds
                        )
                self._night_mode_state["enabled"] = (pid == "night")
                self._night_mode_state["updatedAtMs"] = int(time.time() * 1000)
                self._night_mode_state["lastApplied"] = list(send_cmds)
                self._night_mode_state["lastError"] = ""
                self._save_night_mode_state()
                snap = self._daemon_snapshot_dict(cfg) if daemon_hydrated else None
                state = snap if snap is not None else self._enrich_live_remote_state(cfg, host, s_res.get("responses") or {})
                self._live_state_cache = copy.deepcopy(state)
                self._live_state_mono = time.monotonic()
            else:
                s_res = self._telnet_session(cfg, send_cmds, is_query=False)
                if not s_res.get("ok"):
                    return {"ok": False, "error": str(s_res.get("error") or "Denon telnet preset apply failed")}
                self._night_mode_state["enabled"] = (pid == "night")
                self._night_mode_state["updatedAtMs"] = int(time.time() * 1000)
                self._night_mode_state["lastApplied"] = list(send_cmds)
                self._night_mode_state["lastError"] = ""
                self._save_night_mode_state()
                state = self.get_live_remote_state(force=True)

            label = str(spec["label"])
            if blast_guarded and cur_vol_abs is not None and guarded_abs is not None:
                prev_s = str(int(cur_vol_abs)) if float(cur_vol_abs).is_integer() else f"{cur_vol_abs:.1f}"
                next_s = str(int(guarded_abs)) if float(guarded_abs).is_integer() else f"{guarded_abs:.1f}"
                msg = f"{label} · Blast-guard Vol {prev_s} → {next_s}"
                speech = f"{label}, volume lowered to {next_s}"
            else:
                msg = f"Denon {label}"
                speech = f"{label} mode" if pid != "night" else "Night mode on"

            return {
                "ok": True,
                "preset": pid,
                "label": label,
                "switchedInput": switched_input,
                "blastGuarded": blast_guarded,
                "previousVolumeAbs": cur_vol_abs if blast_guarded else None,
                "guardedVolumeAbs": guarded_abs if blast_guarded else None,
                "commands": send_cmds,
                "state": state,
                "message": msg,
                "speech": speech,
            }

    def send_remote_commands(self, commands: Sequence[str]) -> dict[str, Any]:
        """Validate and send safe Denon Telnet commands (e.g. from `/denon`), returning fresh state."""
        clean_cmds: list[str] = []
        for raw_c in commands:
            c = re.sub(r"\s+", " ", str(raw_c or "").strip().upper())
            if not c:
                continue
            if not _SAFE_DENON_REMOTE_CMD_RE.match(c):
                return {"ok": False, "error": f"Unsupported Denon command: {c}"}
            clean_cmds.append(c)
        if not clean_cmds:
            return {"ok": False, "error": "No commands provided"}

        with self._lock:
            cfg = self._get_cfg()
            if not cfg.denon_enabled:
                return {"ok": False, "error": "Denon AVR disabled"}
            host = self._extract_host(cfg)
            if not host:
                return {"ok": False, "error": "Denon host empty"}

            self._live_state_mono = 0.0
            self._last_status_mono = 0.0
            self._last_audio_info_mono = 0.0
            q_cmds = ["PW?", "SI?", "MV?", "MU?", "MS?", "PSMODE: ?", "PSCINEMA EQ. ?", "CV?"]

            cv_targets: dict[str, str] = {}
            for c in clean_cmds:
                m_cv = re.match(r"^(CV(?:FL|FR|C|SL|SR))\s+(\d{2,3})$", c)
                if m_cv:
                    cv_targets[m_cv.group(1)] = m_cv.group(2)

            if self._telnet_exec is None:
                # Single-command fast path over persistent Telnet pipe (zero 8-query DSP scrape!)
                if len(clean_cmds) == 1 and self.is_telnet_daemon_connected():
                    c0 = clean_cmds[0]
                    if re.match(r"^MV(?:UP|DOWN|\d{2,3})$", c0):
                        with self._daemon_lock:
                            cur_v = self._daemon_state.get("volumeAbs")
                            req_same = (
                                c0[2:].isdigit()
                                and cur_v is not None
                                and abs(float(cur_v) - (80.0 + _denon_code_to_offset(c0[2:], 80.0))) < 0.1
                            )
                        fast = self._daemon_send_fast_single(cfg, c0, wait_kind="mv", expect_unchanged=req_same)
                        if fast and fast.get("ok"):
                            st = fast["state"]
                            self._live_state_cache = copy.deepcopy(st)
                            self._live_state_mono = time.monotonic()
                            return {"ok": True, "commands": clean_cmds, "via": "telnet_persistent", "state": st}
                    elif c0 in ("MUON", "MUOFF"):
                        with self._daemon_lock:
                            same = bool(self._daemon_state.get("muted")) == (c0 == "MUON")
                        fast = self._daemon_send_fast_single(cfg, c0, wait_kind="mu", expect_unchanged=same)
                        if fast and fast.get("ok"):
                            st = fast["state"]
                            self._live_state_cache = copy.deepcopy(st)
                            self._live_state_mono = time.monotonic()
                            return {"ok": True, "commands": clean_cmds, "via": "telnet_persistent", "state": st}
                    elif c0 in ("PWON", "PWSTANDBY"):
                        with self._daemon_lock:
                            same = (self._daemon_state.get("power") == ("ON" if c0 == "PWON" else "STANDBY"))
                        fast = self._daemon_send_fast_single(cfg, c0, wait_kind="pw", expect_unchanged=same, timeout_sec=0.35)
                        if fast and fast.get("ok"):
                            st = fast["state"]
                            self._live_state_cache = copy.deepcopy(st)
                            self._live_state_mono = time.monotonic()
                            return {"ok": True, "commands": clean_cmds, "via": "telnet_persistent", "state": st}

                # Single-TCP send + readback avoids Denon close/reopen wait & cuts mode-switch lag >2x
                s_res = self._telnet_session(cfg, clean_cmds, is_query=False, follow_up_queries=q_cmds)
                if not s_res.get("ok"):
                    return {"ok": False, "error": str(s_res.get("error") or "Denon telnet send failed")}
                if cv_targets:
                    actual_cv = (_parse_denon_dsp_snapshot(s_res.get("responses") or {}).get("cv") or {})
                    retry_cmds = [f"{ch} {val}" for ch, val in cv_targets.items() if actual_cv.get(ch) != val]
                    if retry_cmds:
                        s_res = self._telnet_session(cfg, retry_cmds, is_query=False, spacing_sec=0.14, follow_up_queries=q_cmds)
                state = self._enrich_live_remote_state(cfg, host, s_res.get("responses") or {})
                self._live_state_cache = copy.deepcopy(state)
                self._live_state_mono = time.monotonic()
                return {"ok": True, "commands": clean_cmds, "state": state}

            s_res = self._telnet_session(cfg, clean_cmds, is_query=False)
            if not s_res.get("ok"):
                return {"ok": False, "error": str(s_res.get("error") or "Denon telnet send failed")}
            state = self.get_live_remote_state(force=True)
            return {"ok": True, "commands": clean_cmds, "state": state}

    def save_volume_guard(self, saved_db: float, *, owner: str = "duck") -> None:
        if self._guard_path is None:
            return
        own = "show" if str(owner or "").strip().lower() == "show" else "duck"
        if own == "duck" and self._show_volume_active:
            return
        try:
            self._guard_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._guard_path.with_suffix(".json.tmp")
            tmp.write_text(
                json.dumps({"savedDb": float(saved_db), "ts": time.time(), "owner": own}),
                encoding="utf-8",
            )
            tmp.replace(self._guard_path)
        except OSError:
            pass

    def clear_volume_guard(self, *, owner: str | None = None) -> None:
        if self._guard_path is None:
            return
        if owner is not None and str(owner).strip().lower() == "duck" and self._show_volume_active:
            return
        try:
            self._guard_path.unlink(missing_ok=True)
        except OSError:
            pass

    def acquire_show_volume(
        self,
        target_db: float,
        *,
        baseline_db: float | None = None,
        steps: int = 3,
        step_ms: int = 20,
    ) -> dict[str, Any]:
        """Claim Denon volume ownership for a ShowDirector run without clobbering pre-duck baseline."""
        pre_st: dict[str, Any] | None = None
        with self._lock:
            need_status = not (self._duck_depth > 0 and self._saved_db is not None) and baseline_db is None
        if need_status:
            pre_st = self.get_status()
        with self._lock:
            if self._duck_depth > 0 and self._saved_db is not None:
                orig_db = float(self._saved_db)
                start_db = float(self._ducked_db) if self._ducked_db is not None else orig_db
            elif baseline_db is not None:
                orig_db = float(baseline_db)
                start_db = orig_db
            elif pre_st is not None and pre_st.get("ok") and pre_st.get("volumeDb") is not None:
                orig_db = float(pre_st["volumeDb"])
                start_db = orig_db
            else:
                return {"ok": False, "hasBaseline": False, "reason": "volume_unknown"}

            self._cancel_wake_timer_locked()
            self._show_volume_active = True
            self._show_saved_db = orig_db
            self.save_volume_guard(orig_db, owner="show")
            ok = self._ramp_volume(start_db, float(target_db), steps=steps, step_ms=step_ms)
            self._show_current_db = (
                float(self._last_ramp_db) if self._last_ramp_db is not None else float(target_db)
            )
            return {
                "ok": bool(ok),
                "hasBaseline": True,
                "baselineDb": orig_db,
                "fromDb": start_db,
                "targetDb": float(target_db),
            }

    def release_show_volume(
        self,
        restore_db: float | None = None,
        *,
        fast: bool = False,
        from_db: float | None = None,
        skip_ramp: bool = False,
    ) -> dict[str, Any]:
        """Release ShowDirector volume ownership, ramping back to baseline and clearing guard only on success."""
        with self._lock:
            if not self._show_volume_active and restore_db is None:
                return {"ok": True, "skipped": True}
            target_db = float(restore_db) if restore_db is not None else self._show_saved_db
            cur_db = float(from_db) if from_db is not None else self._show_current_db
            if cur_db is None and self.last_status.get("ok") and self.last_status.get("volumeDb") is not None:
                cur_db = float(self.last_status["volumeDb"])

            ok = True
            if not skip_ramp and target_db is not None:
                steps = 3 if fast else 6
                step_ms = 50 if fast else 135
                if cur_db is not None and abs(cur_db - target_db) > 0.4:
                    ok = bool(self._ramp_volume_retry(cur_db, target_db, steps, step_ms, attempts=3))
                else:
                    ok = False
                    for attempt in range(3):
                        res = self.send_command(db_to_denon_mv(target_db))
                        if res.get("ok"):
                            ok = True
                            break
                        if attempt < 2:
                            self._sleep(0.3)

            self._show_volume_active = False
            self._show_saved_db = None
            self._show_current_db = None
            if ok:
                self.clear_volume_guard(owner="show")
            return {"ok": ok, "restoredToDb": target_db, "fromDb": cur_db}

    def restore_stale_volume_guard(self, max_age_sec: float = 1800.0) -> dict[str, Any]:
        """Recover Denon volume if the process died mid-duck or mid-show within `max_age_sec`."""
        if self._guard_path is None or not self._guard_path.is_file():
            return {"ok": False, "skipped": True, "reason": "none"}
        try:
            data = json.loads(self._guard_path.read_text(encoding="utf-8"))
            saved_db = float(data["savedDb"])
            age_sec = time.time() - float(data.get("ts") or 0.0)
            owner = str(data.get("owner") or "").strip().lower()
        except Exception:
            self.clear_volume_guard()
            return {"ok": False, "skipped": True, "reason": "invalid"}
        if age_sec > max_age_sec or age_sec < 0:
            self.clear_volume_guard()
            return {"ok": False, "skipped": True, "reason": "expired"}
        # Perform HTTP/status read outside self._lock so volume sliders never freeze
        st = self.get_status()
        if not st.get("ok"):
            return {"ok": False, "skipped": True, "reason": "denon_offline"}
        now_db = st.get("volumeDb")
        if st.get("power") == "ON" and now_db is not None:
            cur_db = float(now_db)
            if owner == "show" and cur_db <= saved_db + 0.4:
                self.clear_volume_guard()
                return {"ok": True, "alreadySafe": True, "restoredToDb": saved_db, "fromDb": cur_db}
            with self._lock:
                cfg = self._get_cfg()
                ok = self._ramp_volume_retry(cur_db, saved_db, cfg.denon_ramp_steps, cfg.denon_ramp_step_ms)
            if ok or cur_db <= saved_db:
                self.clear_volume_guard()
            return {"ok": ok, "restoredToDb": saved_db, "fromDb": cur_db}
        return {"ok": False, "skipped": True, "reason": "denon_standby"}

    def _base_url(self, cfg: HouseAudioConfig) -> str:
        host = (cfg.denon_host or "").strip()
        if not host:
            return ""
        if ":" in host and not host.startswith("["):
            return f"http://{host}"
        return f"http://{host}:{int(cfg.denon_port)}"

    def _do_get(self, url: str, timeout: float = 1.2) -> tuple[int, bytes]:
        if self._http_get is not None:
            return self._http_get(url, timeout)
        if not self._allow_network:
            raise RuntimeError("Network I/O disabled in offline mode")
        return _default_http_get(url, timeout)

    def get_status(self) -> dict[str, Any]:
        cfg = self._get_cfg()
        if not cfg.denon_enabled:
            res = {"ok": False, "disabled": True, "error": "Denon control disabled"}
            self.last_status = res
            return res
        base = self._base_url(cfg)
        if not base:
            res = {"ok": False, "error": "Denon IP not configured"}
            self.last_status = res
            return res
        if self._http_get is None and self._telnet_exec is None:
            with self._daemon_lock:
                if (
                    self._daemon_connected
                    and self._daemon_hydrated
                    and self._daemon_last_rx_mono > 0.0
                    and (time.monotonic() - self._daemon_last_rx_mono) < 35.0
                ):
                    st_d = self._daemon_state
                    res = {
                        "ok": True,
                        "power": str(st_d.get("power") or "").upper(),
                        "input": str(st_d.get("input") or ""),
                        "volumeDb": st_d.get("volumeDb"),
                        "volumeAbs": st_d.get("volumeAbs"),
                        "muted": bool(st_d.get("muted")),
                        "surround": str(st_d.get("surround") or ""),
                    }
                    self.last_status = res
                    self._last_status_mono = time.monotonic()
                    return res
        try:
            code, raw = self._do_get(f"{base}/goform/formMainZone_MainZoneXmlStatus.xml", 1.2)
            if code >= 400:
                res = {"ok": False, "error": f"HTTP {code}"}
            else:
                res = parse_denon_status_xml(raw.decode("utf-8", errors="ignore"))
        except Exception as exc:
            res = {"ok": False, "error": str(exc)}
        self.last_status = res
        if res.get("ok"):
            self._last_status_mono = time.monotonic()
        return res

    def get_cached_status(self, max_age_sec: float = 8.0) -> dict[str, Any]:
        """Return recent Denon status without blocking on HTTP when fresh within `max_age_sec`."""
        if (
            self.last_status.get("ok")
            and self._last_status_mono > 0.0
            and (time.monotonic() - self._last_status_mono) <= float(max_age_sec)
        ):
            return dict(self.last_status)
        return self.get_status()

    @staticmethod
    def _is_external_input(den_st: dict[str, Any] | None) -> bool:
        if not isinstance(den_st, dict):
            return False
        inp = str(den_st.get("input") or "").strip().upper()
        return bool(inp) and inp not in CUBE_DENON_INPUTS

    def _resolve_stage_target(
        self,
        cfg: HouseAudioConfig,
        base_db: float,
        *,
        stage: str = "output",
        drop_db: float | None = None,
        force: bool = False,
        s330_fallback: bool = False,
    ) -> tuple[bool, float, float, str]:
        """Resolve `(should_duck, target_db, drop_db, reason)` for stage `'listen'` or `'output'`."""
        if s330_fallback:
            if not force and not cfg.denon_duck_enabled:
                return False, base_db, 0.0, "disabled"
            eff_thr = min(float(cfg.denon_duck_threshold_db), S330_FALLBACK_DUCK_THRESHOLD_DB)
            eff_floor = min(float(cfg.denon_duck_floor_db), S330_FALLBACK_DUCK_FLOOR_DB)
            if not force and float(base_db) < eff_thr:
                return False, base_db, 0.0, "below_threshold"
            if cfg.denon_duck_mode == "proportional":
                listen_drop = compute_proportional_duck_db(
                    base_db,
                    threshold_db=cfg.denon_duck_threshold_db,
                    max_drop_db=cfg.denon_duck_max_drop_db,
                    span_db=cfg.denon_duck_span_db,
                    exponent=cfg.denon_duck_exponent,
                )
            else:
                listen_drop = max(0.5, float(cfg.denon_duck_drop_db))
            drop = (
                max(0.5, float(drop_db))
                if drop_db is not None
                else max(S330_FALLBACK_DUCK_DROP_DB, float(listen_drop))
            )
            target_db = round(max(eff_floor, float(base_db) - drop) * 2.0) / 2.0
            if target_db >= float(base_db) - 0.4:
                return False, base_db, 0.0, "at_floor"
            return True, target_db, round(float(base_db) - target_db, 1), "s330_fallback"

        st_kind = "listen" if str(stage or "").strip().lower() == "listen" else "output"
        if st_kind == "output" and cfg.denon_output_duck_mode != "match":
            mode = cfg.denon_output_duck_mode
            if mode == "off" and not force:
                return False, base_db, 0.0, "output_off"
            thr = cfg.denon_output_duck_threshold_db
            fixed_drop = cfg.denon_output_duck_drop_db
            max_drop = cfg.denon_output_duck_max_drop_db
            span_db = cfg.denon_output_duck_span_db
            exp = cfg.denon_output_duck_exponent
            floor_db = cfg.denon_output_duck_floor_db
            enabled = (mode != "off")
        else:
            mode = cfg.denon_duck_mode
            thr = cfg.denon_duck_threshold_db
            fixed_drop = cfg.denon_duck_drop_db
            max_drop = cfg.denon_duck_max_drop_db
            span_db = cfg.denon_duck_span_db
            exp = cfg.denon_duck_exponent
            floor_db = cfg.denon_duck_floor_db
            enabled = bool(cfg.denon_duck_enabled)

        if not force and not enabled:
            return False, base_db, 0.0, "disabled"
        if not force and float(base_db) < float(thr):
            return False, base_db, 0.0, "below_threshold"

        if drop_db is not None:
            drop = max(0.5, float(drop_db))
        elif mode == "proportional":
            drop = compute_proportional_duck_db(
                base_db,
                threshold_db=thr,
                max_drop_db=max_drop,
                span_db=span_db,
                exponent=exp,
            )
            if drop < 0.5:
                if not force:
                    return False, base_db, 0.0, "below_threshold"
                drop = max(0.5, float(fixed_drop))
        else:
            drop = max(0.5, float(fixed_drop))

        target_db = round(max(float(floor_db), float(base_db) - drop) * 2.0) / 2.0
        if target_db >= float(base_db) - 0.4:
            return False, base_db, 0.0, "at_floor"
        return True, target_db, round(float(base_db) - target_db, 1), mode

    def _effective_drop_db(self, cfg: HouseAudioConfig, current_db: float, drop_db: float | None = None) -> float:
        _ok, _tgt, drop, _rsn = self._resolve_stage_target(cfg, current_db, stage="listen", drop_db=drop_db, force=True)
        return drop

    def _cancel_wake_timer_locked(self) -> None:
        t = self._wake_duck_timer
        self._wake_duck_timer = None
        if t is not None:
            try:
                t.cancel()
            except Exception:
                pass

    def _arm_wake_timer_locked(self, hold_sec: float) -> None:
        self._cancel_wake_timer_locked()
        sec = max(1.0, float(hold_sec))
        t = threading.Timer(sec, self.end_wake_duck)
        t.daemon = True
        self._wake_duck_timer = t
        t.start()

    def _restore_if_zero_locked(self) -> dict[str, Any]:
        cfg_now = self._get_cfg()
        saved = self._saved_db
        ducked = self._ducked_db
        self._saved_db = None
        self._ducked_db = None
        self._duck_gen += 1
        self._hold_listen_duck = False
        self._wake_duck_s330_fallback = False
        res_info: dict[str, Any] = {"restored": False}
        try:
            if saved is not None and ducked is not None:
                st_now = self.get_status()
                now_db = st_now.get("volumeDb") if st_now.get("ok") else None
                if st_now.get("power") == "ON" and now_db is not None:
                    if abs(float(now_db) - saved) <= 0.4:
                        res_info = {
                            "ducked": True,
                            "restored": True,
                            "alreadyAtSaved": True,
                            "restoredToDb": saved,
                            "restoreOk": True,
                            "at": _utc_iso_now(),
                        }
                        self.last_duck_info = res_info
                    elif abs(float(now_db) - ducked) <= 1.5:
                        restored = self._ramp_volume_retry(
                            float(now_db),
                            saved,
                            cfg_now.denon_ramp_steps,
                            cfg_now.denon_ramp_step_ms,
                        )
                        res_info = {
                            "ducked": True,
                            "restored": bool(restored),
                            "restoredToDb": saved,
                            "restoreOk": restored,
                            "at": _utc_iso_now(),
                        }
                        self.last_duck_info = res_info
                    else:
                        res_info = {
                            "ducked": True,
                            "restored": False,
                            "restoreSkipped": "manual_volume_change",
                            "nowDb": float(now_db),
                            "expectedDuckedDb": ducked,
                            "at": _utc_iso_now(),
                        }
                        self.last_duck_info = res_info
        finally:
            self.clear_volume_guard(owner="duck")
        return res_info

    def begin_wake_duck(
        self,
        *,
        max_hold_sec: float = 11.0,
        use_cache_sec: float = 3.5,
        drop_db: float | None = None,
    ) -> dict[str, Any]:
        """Instantly dip Denon volume (single-step MV) when wake-word triggers, with leak-proof auto-restore."""
        # Fast path check under lock; perform any slow HTTP status probe outside self._lock
        with self._lock:
            cfg = self._get_cfg()
            if self._wake_duck_active or self._duck_depth > 0:
                if not self._wake_duck_active:
                    self._duck_depth += 1
                    self._wake_duck_active = True
                re_ducked = False
                drop_actual = 0.0
                if (
                    cfg.denon_enabled
                    and self._base_url(cfg)
                    and cfg.denon_duck_enabled
                    and self._saved_db is not None
                    and self._ducked_db is not None
                ):
                    want_duck, target_db, _drop, eff_mode = self._resolve_stage_target(
                        cfg,
                        float(self._saved_db),
                        stage="listen",
                        drop_db=drop_db,
                        force=False,
                        s330_fallback=self._wake_duck_s330_fallback,
                    )
                    if want_duck and (float(self._ducked_db) - target_db) >= 0.9:
                        if self._ramp_volume(float(self._ducked_db), target_db, steps=1, step_ms=0):
                            actual = self._last_ramp_db if self._last_ramp_db is not None else target_db
                            self._ducked_db = actual
                            self._duck_gen += 1
                            re_ducked = True
                            drop_actual = round(float(self._saved_db) - actual, 1)
                            self.last_duck_info = {
                                "ducked": True,
                                "wakeDuck": True,
                                "reDucked": True,
                                "stage": "listen",
                                "mode": eff_mode,
                                "dropDb": drop_actual,
                                "fromDb": self._saved_db,
                                "toDb": actual,
                                "at": _utc_iso_now(),
                            }
                self._arm_wake_timer_locked(max_hold_sec)
                res_active: dict[str, Any] = {
                    "ducked": True,
                    "alreadyActive": True,
                    "fromDb": self._saved_db,
                    "toDb": self._ducked_db,
                }
                if re_ducked:
                    res_active["reDucked"] = True
                    res_active["dropDb"] = drop_actual
                return res_active
            if not (cfg.denon_enabled and self._base_url(cfg) and cfg.denon_duck_enabled):
                return {"ducked": False, "reason": "disabled"}

        st = self.get_cached_status(max_age_sec=use_cache_sec)
        with self._lock:
            cfg = self._get_cfg()
            if self._wake_duck_active or self._duck_depth > 0:
                if not self._wake_duck_active:
                    self._duck_depth += 1
                    self._wake_duck_active = True
                self._arm_wake_timer_locked(max_hold_sec)
                return {
                    "ducked": True,
                    "alreadyActive": True,
                    "fromDb": self._saved_db,
                    "toDb": self._ducked_db,
                }
            if not (cfg.denon_enabled and self._base_url(cfg) and cfg.denon_duck_enabled):
                return {"ducked": False, "reason": "disabled"}
            cur = st.get("volumeDb")
            if not st.get("ok"):
                return {"ducked": False, "reason": st.get("error", "unreachable")}
            if st.get("power") != "ON":
                return {"ducked": False, "reason": "standby"}
            if st.get("muted"):
                return {"ducked": False, "reason": "muted"}
            if cur is None:
                return {"ducked": False, "reason": "volume_unknown"}
            current_db = float(cur)
            ext_input = self._is_external_input(st)
            want_duck, target_db, drop, eff_mode = self._resolve_stage_target(
                cfg, current_db, stage="listen", drop_db=drop_db, force=False, s330_fallback=ext_input
            )
            if not want_duck:
                return {
                    "ducked": False,
                    "reason": eff_mode,
                    "volumeDb": current_db,
                    "thresholdDb": (
                        min(float(cfg.denon_duck_threshold_db), S330_FALLBACK_DUCK_THRESHOLD_DB)
                        if ext_input
                        else cfg.denon_duck_threshold_db
                    ),
                }

            # Single-step fast drop (~60-100ms on wired LAN) so music dips immediately on "Hey Jarvis"
            if self._ramp_volume(current_db, target_db, steps=1, step_ms=0):
                actual_ducked = self._last_ramp_db if self._last_ramp_db is not None else target_db
                self._saved_db = current_db
                self._ducked_db = actual_ducked
                self._duck_depth = 1
                self._duck_gen += 1
                self._hold_listen_duck = False
                self._wake_duck_s330_fallback = ext_input
                self._wake_duck_active = True
                self.save_volume_guard(current_db, owner="duck")
                self._arm_wake_timer_locked(max_hold_sec)
                info = {
                    "ducked": True,
                    "wakeDuck": True,
                    "stage": "listen",
                    "mode": eff_mode,
                    "dropDb": round(current_db - actual_ducked, 1),
                    "fromDb": current_db,
                    "toDb": actual_ducked,
                }
                self.last_duck_info = {**info, "at": _utc_iso_now()}
                return info
            return {"ducked": False, "reason": "command_failed"}

    def extend_wake_duck(self, hold_sec: float = 6.0, *, hold_listen_level: bool | None = None) -> None:
        """Push out the wake-duck safety deadline (e.g. while Jarvis is speaking readback)."""
        with self._lock:
            if self._wake_duck_active:
                if hold_listen_level is not None:
                    self._hold_listen_duck = bool(hold_listen_level)
                self._arm_wake_timer_locked(hold_sec)

    def end_wake_duck(self) -> dict[str, Any]:
        """Release wake-word duck hold and smoothly ramp Denon back to pre-duck volume if last holder."""
        with self._lock:
            self._cancel_wake_timer_locked()
            if not self._wake_duck_active:
                return {"restored": False, "skipped": True}
            self._wake_duck_active = False
            self._duck_depth = max(0, self._duck_depth - 1)
            if self._show_volume_active:
                if self._duck_depth == 0:
                    self._saved_db = None
                    self._ducked_db = None
                    self._duck_gen += 1
                    self._hold_listen_duck = False
                    self._wake_duck_s330_fallback = False
                return {"restored": False, "suppressedByShow": True}
            if self._duck_depth > 0:
                return {"restored": False, "stillNested": True}
            return self._restore_if_zero_locked()

    @staticmethod
    def _extract_host(cfg: HouseAudioConfig) -> str:
        raw_host = str(cfg.denon_host or "").strip()
        if not raw_host:
            return ""
        if raw_host.startswith("["):
            return raw_host.split("]", 1)[0].lstrip("[")
        if ":" in raw_host:
            return raw_host.rpartition(":")[0]
        return raw_host

    def _send_telnet_command(self, cfg: HouseAudioConfig, cmd: str, timeout: float = 1.5) -> dict[str, Any]:
        host = self._extract_host(cfg)
        if not host:
            return {"ok": False, "command": cmd, "via": "telnet", "error": "Denon host empty"}
        if self.is_telnet_daemon_connected() and self._daemon_send_raw(cmd):
            return {"ok": True, "command": cmd, "via": "telnet_persistent"}
        sock: socket.socket | None = None
        try:
            with self._port23_lock:
                if self.is_telnet_daemon_connected():
                    daemon_ready = True
                else:
                    daemon_ready = False
                    sock = socket.create_connection((host, self._telnet_port), timeout=timeout)
                    sock.settimeout(0.15)
                    sock.sendall((cmd + "\r").encode("ascii"))
                    try:
                        sock.recv(256)
                    except socket.timeout:
                        pass
                    return {"ok": True, "command": cmd, "via": "telnet"}
            if daemon_ready and self._daemon_send_raw(cmd):
                return {"ok": True, "command": cmd, "via": "telnet_persistent"}
            return {"ok": False, "command": cmd, "via": "telnet", "error": "Denon daemon send failed"}
        except Exception as exc:
            return {"ok": False, "command": cmd, "via": "telnet", "error": str(exc)}
        finally:
            if sock is not None:
                try:
                    sock.close()
                except Exception:
                    pass

    def send_command(self, cmd: str) -> dict[str, Any]:
        cfg = self._get_cfg()
        base = self._base_url(cfg)
        if not cfg.denon_enabled or not base:
            return {"ok": False, "error": "Denon disabled or unconfigured"}
        clean = str(cmd or "").strip()
        if not clean:
            return {"ok": False, "error": "Empty command"}
        if (
            self._http_get is None
            and self._telnet_exec is None
            and self._allow_network
            and self.is_telnet_daemon_connected()
            and clean.upper().startswith(("MV", "MU", "PW"))
        ):
            if self._daemon_send_raw(clean):
                return {"ok": True, "command": clean, "via": "telnet_persistent"}
        encoded = urllib.parse.quote(clean, safe="")
        http_err = ""
        try:
            code, _ = self._do_get(f"{base}/goform/formiPhoneAppDirect.xml?{encoded}", 1.2)
            if code < 400:
                return {"ok": True, "command": clean, "status": code}
            http_err = f"HTTP {code}"
        except Exception as exc:
            http_err = str(exc)

        if self._http_get is None and self._allow_network and clean.upper() in ("PWON", "PWSTANDBY", "ZMON", "ZMOFF"):
            t_res = self._send_telnet_command(cfg, clean)
            if t_res.get("ok"):
                return t_res
            return {
                "ok": False,
                "command": clean,
                "error": f"{http_err}; telnet: {t_res.get('error', 'failed')}",
            }
        return {"ok": False, "command": clean, "error": http_err}

    def _apply_volume_abs_locked(
        self,
        raw_target_abs: float,
        *,
        ducked_now: bool,
        max_abs: float,
        unmute_if_needed: bool,
    ) -> dict[str, Any]:
        clamped_abs = max(0.0, min(float(max_abs), round(float(raw_target_abs) * 2.0) / 2.0))
        target_db = round(clamped_abs - 80.0, 1)
        vol_str = str(int(clamped_abs)) if float(clamped_abs).is_integer() else f"{clamped_abs:.1f}"

        if ducked_now:
            immediate_sent = False
            if self._ducked_db is not None and target_db < float(self._ducked_db):
                mv_cmd = db_to_denon_mv(target_db)
                res = self.send_command(mv_cmd)
                if not res.get("ok"):
                    return {"ok": False, "command": mv_cmd, "error": res.get("error", "Denon volume failed")}
                self._ducked_db = target_db
                immediate_sent = True
                if self.last_status.get("ok"):
                    self.last_status["volumeDb"] = target_db
                    self.last_status["volumeAbs"] = clamped_abs
                    self._last_status_mono = time.monotonic()
            self._saved_db = target_db
            self._duck_gen += 1
            self.save_volume_guard(target_db)
            return {
                "ok": True,
                "volumeAbs": clamped_abs,
                "volumeDb": target_db,
                "deferredToDuckRestore": not immediate_sent,
                "speech": f"Volume {vol_str}",
                "message": f"Denon volume {vol_str} ({target_db:+.1f} dB)",
            }

        if unmute_if_needed and self.last_status.get("muted"):
            self.send_command("MUOFF")
            self.last_status["muted"] = False
        mv_cmd = db_to_denon_mv(target_db)
        res = self.send_command(mv_cmd)
        if not res.get("ok"):
            return {"ok": False, "command": mv_cmd, "error": res.get("error", "Denon volume failed")}
        self.last_status["volumeDb"] = target_db
        self.last_status["volumeAbs"] = clamped_abs
        self._last_status_mono = time.monotonic()
        return {
            "ok": True,
            "command": mv_cmd,
            "volumeAbs": clamped_abs,
            "volumeDb": target_db,
            "deferredToDuckRestore": False,
            "speech": f"Volume {vol_str}",
            "message": f"Denon volume {vol_str} ({target_db:+.1f} dB)",
        }

    def set_volume_abs(self, target_abs: float, *, max_abs: float | None = None) -> dict[str, Any]:
        """Set Denon absolute volume (0-98 scale, clamped to live MVMAX) without clobbering wake-duck."""
        with self._lock:
            cfg = self._get_cfg()
            if not (cfg.denon_enabled and self._base_url(cfg)):
                return {"ok": False, "error": "Denon disabled or unconfigured"}
            ducked_now = bool(self._duck_depth > 0 and self._saved_db is not None)
        st: dict[str, Any] | None = None
        if not ducked_now:
            st = self.get_status()
        with self._lock:
            cfg = self._get_cfg()
            if not (cfg.denon_enabled and self._base_url(cfg)):
                return {"ok": False, "error": "Denon disabled or unconfigured"}
            effective_max = float(self._mvmax_abs if max_abs is None else max_abs)
            ducked_now = bool(self._duck_depth > 0 and self._saved_db is not None)
            if not ducked_now:
                if st is None:
                    st = self.get_status()
                if not st.get("ok"):
                    return {"ok": False, "error": st.get("error", "Denon unreachable")}
                if st.get("power") != "ON":
                    return {"ok": False, "error": "Denon is off"}
            return self._apply_volume_abs_locked(
                float(target_abs),
                ducked_now=ducked_now,
                max_abs=effective_max,
                unmute_if_needed=float(target_abs) > 0.0,
            )

    def adjust_volume_abs(self, delta_abs: float, *, max_abs: float | None = None) -> dict[str, Any]:
        """Adjust Denon volume relative to pre-duck base level (or live level when idle)."""
        with self._lock:
            cfg = self._get_cfg()
            if not (cfg.denon_enabled and self._base_url(cfg)):
                return {"ok": False, "error": "Denon disabled or unconfigured"}
            ducked_now = bool(self._duck_depth > 0 and self._saved_db is not None)
        st: dict[str, Any] | None = None
        if not ducked_now:
            st = self.get_status()
        with self._lock:
            cfg = self._get_cfg()
            if not (cfg.denon_enabled and self._base_url(cfg)):
                return {"ok": False, "error": "Denon disabled or unconfigured"}
            effective_max = float(self._mvmax_abs if max_abs is None else max_abs)
            ducked_now = bool(self._duck_depth > 0 and self._saved_db is not None)
            if ducked_now:
                base_db = float(self._saved_db)  # type: ignore[arg-type]
            else:
                if st is None:
                    st = self.get_status()
                if not st.get("ok"):
                    return {"ok": False, "error": st.get("error", "Denon unreachable")}
                if st.get("power") != "ON":
                    return {"ok": False, "error": "Denon is off"}
                if st.get("volumeDb") is None:
                    return {"ok": False, "error": "Denon volume unknown"}
                base_db = float(st["volumeDb"])
            cur_abs = 80.0 + base_db
            return self._apply_volume_abs_locked(
                cur_abs + float(delta_abs),
                ducked_now=ducked_now,
                max_abs=effective_max,
                unmute_if_needed=float(delta_abs) > 0.0,
            )

    def set_mute(self, muted: bool) -> dict[str, Any]:
        """Mute or unmute Denon cleanly without wake-duck restore overriding Mute ON."""
        with self._lock:
            cfg = self._get_cfg()
            if not (cfg.denon_enabled and self._base_url(cfg)):
                return {"ok": False, "error": "Denon disabled or unconfigured"}
            cmd = "MUON" if muted else "MUOFF"
            res = self.send_command(cmd)
            if not res.get("ok"):
                return {"ok": False, "command": cmd, "error": res.get("error", "Denon mute failed")}
            if muted and self._duck_depth > 0:
                self._saved_db = None
                self._ducked_db = None
                self._duck_gen += 1
                self._hold_listen_duck = False
                self.clear_volume_guard()
            self.last_status["muted"] = bool(muted)
            return {
                "ok": True,
                "command": cmd,
                "muted": bool(muted),
                "speech": ("Muted" if muted else "Unmuted"),
                "message": ("Denon muted" if muted else "Denon unmuted"),
            }

    def _ramp_volume(self, start_db: float, end_db: float, steps: int, step_ms: int) -> bool:
        n_steps = max(1, int(steps))
        delay_sec = max(0.0, float(step_ms) / 1000.0)
        sent_cmds: list[str] = []
        last_cmd = ""
        self._last_ramp_db = None
        for i in range(1, n_steps + 1):
            frac = float(i) / float(n_steps)
            step_db = start_db + (end_db - start_db) * frac
            cmd = db_to_denon_mv(step_db)
            if cmd != last_cmd:
                res = self.send_command(cmd)
                if not res.get("ok"):
                    self._sleep(0.15)
                    res = self.send_command(cmd)
                if not res.get("ok"):
                    return bool(sent_cmds)
                sent_cmds.append(cmd)
                last_cmd = cmd
                self._last_ramp_db = round(step_db * 2.0) / 2.0
                if self.last_status.get("ok"):
                    self.last_status["volumeDb"] = self._last_ramp_db
                    self.last_status["volumeAbs"] = round(80.0 + self._last_ramp_db, 1)
                    self._last_status_mono = time.monotonic()
            if i < n_steps and delay_sec > 0.0:
                self._sleep(delay_sec)
        return bool(sent_cmds)

    def _ramp_volume_retry(self, start_db: float, end_db: float, steps: int, step_ms: int, attempts: int = 3) -> bool:
        cur = float(start_db)
        last_ok_db: float | None = None
        for attempt in range(max(1, attempts)):
            if self._ramp_volume(cur, end_db, steps, step_ms):
                if self._last_ramp_db is not None:
                    last_ok_db = self._last_ramp_db
                if self._last_ramp_db is None or abs(self._last_ramp_db - end_db) <= 0.6:
                    return True
                cur = self._last_ramp_db
            elif self._last_ramp_db is not None:
                last_ok_db = self._last_ramp_db
            if attempt + 1 < attempts:
                self._sleep(0.3)
        self._last_ramp_db = last_ok_db
        return False

    @contextmanager
    def duck_context(
        self,
        *,
        drop_db: float | None = None,
        force: bool = False,
        stage: str = "output",
        s330_fallback: bool = False,
    ) -> Iterator[dict[str, Any]]:
        """Threshold-gated smooth Denon volume dip during voice/alert playback, restoring on exit.

        When nested inside an active wake/listening duck (`_duck_depth > 0`), smoothly transitions
        from the Listening Duck level to the configured Output/Speaking Duck level (relative to the
        saved pre-duck volume) whenever they differ by `>= 1.0 dB`.
        """
        participating = False
        info: dict[str, Any] = {"ducked": False, "reason": "skipped"}
        need_probe = False
        with self._lock:
            cfg = self._get_cfg()
            if self._duck_depth == 0 and cfg.denon_enabled and self._base_url(cfg):
                st_kind_pre = "listen" if str(stage or "").strip().lower() == "listen" else "output"
                stage_enabled_pre = (
                    bool(cfg.denon_duck_enabled)
                    if s330_fallback
                    else (
                        (cfg.denon_output_duck_mode != "off")
                        if (st_kind_pre == "output" and cfg.denon_output_duck_mode != "match")
                        else bool(cfg.denon_duck_enabled)
                    )
                )
                need_probe = bool(force or stage_enabled_pre)
        pre_st: dict[str, Any] | None = self.get_status() if need_probe else None
        with self._lock:
            cfg = self._get_cfg()
            if self._duck_depth > 0:
                self._duck_depth += 1
                participating = True
                saved = self._saved_db
                cur_ducked = self._ducked_db
                # If an independent output/speaking curve is configured, smoothly transition to its target!
                if (
                    saved is not None
                    and cur_ducked is not None
                    and not self._show_volume_active
                    and str(stage or "output").lower() == "output"
                    and (s330_fallback or cfg.denon_output_duck_mode != "match")
                ):
                    want_out, out_tgt, out_drop, out_mode = self._resolve_stage_target(
                        cfg, saved, stage="output", drop_db=drop_db, force=force, s330_fallback=s330_fallback
                    )
                    desired_db = out_tgt if want_out else saved
                    if not (self._hold_listen_duck and desired_db > cur_ducked) and abs(desired_db - cur_ducked) >= 0.9:
                        steps_n = max(1, min(2, cfg.denon_ramp_steps))
                        step_d = min(50, cfg.denon_ramp_step_ms)
                        is_restore_up = (not want_out) and (desired_db > cur_ducked)
                        if is_restore_up and self._use_async_output_restore():
                            # Output duck is Off (e.g. Cube MAY_DUCK owns voice): ramp Denon back up
                            # asynchronously so voice playback starts ~200-250ms faster, without
                            # advancing _ducked_db until Denon actually confirms the ramp.
                            start_from = float(cur_ducked)
                            target_to = float(desired_db)
                            gen = self._duck_gen
                            saved_ref = float(saved)
                            def _bg_restore() -> None:
                                with self._lock:
                                    if (
                                        self._duck_gen != gen
                                        or self._duck_depth <= 0
                                        or self._saved_db is None
                                        or self._ducked_db is None
                                        or self._hold_listen_duck
                                        or self._show_volume_active
                                    ):
                                        return
                                    ok = self._ramp_volume_retry(start_from, target_to, steps_n, step_d, attempts=2)
                                    actual = self._last_ramp_db
                                    if actual is not None:
                                        self._ducked_db = actual
                                        self.last_duck_info = {
                                            "ducked": True,
                                            "stage": "output",
                                            "mode": out_mode,
                                            "fromDb": saved_ref,
                                            "toDb": actual,
                                            "dropDb": round(saved_ref - actual, 1),
                                            "asyncRestore": True,
                                            "restoreOk": bool(ok and abs(actual - target_to) <= 0.6),
                                            "at": _utc_iso_now(),
                                        }
                            threading.Thread(target=_bg_restore, name="denon-output-restore", daemon=True).start()
                        elif self._ramp_volume(cur_ducked, desired_db, steps_n, step_d):
                            actual = self._last_ramp_db if self._last_ramp_db is not None else desired_db
                            self._ducked_db = actual
                            cur_ducked = actual
                            self.last_duck_info = {
                                "ducked": True,
                                "stage": "output",
                                "mode": out_mode,
                                "fromDb": saved,
                                "toDb": actual,
                                "dropDb": round(saved - actual, 1),
                                "at": _utc_iso_now(),
                            }
                info = {"ducked": True, "nested": True, "stage": stage, "fromDb": self._saved_db, "toDb": cur_ducked}
            elif cfg.denon_enabled and self._base_url(cfg):
                # Check stage enablement before even hitting the network
                st_kind = "listen" if str(stage or "").strip().lower() == "listen" else "output"
                stage_enabled = (
                    bool(cfg.denon_duck_enabled)
                    if s330_fallback
                    else (
                        (cfg.denon_output_duck_mode != "off")
                        if (st_kind == "output" and cfg.denon_output_duck_mode != "match")
                        else bool(cfg.denon_duck_enabled)
                    )
                )
                if not force and not stage_enabled:
                    info = {"ducked": False, "reason": "disabled" if s330_fallback or st_kind == "listen" or cfg.denon_output_duck_mode == "match" else "output_off"}
                else:
                    st = pre_st if pre_st is not None else self.get_status()
                    cur = st.get("volumeDb")
                    if not st.get("ok"):
                        info = {"ducked": False, "reason": st.get("error", "unreachable")}
                    elif st.get("power") != "ON":
                        info = {"ducked": False, "reason": "standby"}
                    elif st.get("muted"):
                        info = {"ducked": False, "reason": "muted"}
                    elif cur is None:
                        info = {"ducked": False, "reason": "volume_unknown"}
                    else:
                        current_db = float(cur)
                        want_duck, target_db, eff_drop, eff_mode = self._resolve_stage_target(
                            cfg, current_db, stage=stage, drop_db=drop_db, force=force, s330_fallback=s330_fallback
                        )
                        if not want_duck:
                            info = {
                                "ducked": False,
                                "reason": eff_mode,
                                "volumeDb": current_db,
                                "thresholdDb": (
                                    min(float(cfg.denon_duck_threshold_db), S330_FALLBACK_DUCK_THRESHOLD_DB)
                                    if s330_fallback
                                    else (
                                        cfg.denon_output_duck_threshold_db
                                        if (st_kind == "output" and cfg.denon_output_duck_mode != "match")
                                        else cfg.denon_duck_threshold_db
                                    )
                                ),
                            }
                        elif self._ramp_volume(current_db, target_db, cfg.denon_ramp_steps, cfg.denon_ramp_step_ms):
                            actual_ducked = self._last_ramp_db if self._last_ramp_db is not None else target_db
                            self._saved_db = current_db
                            self._ducked_db = actual_ducked
                            self._duck_depth = 1
                            participating = True
                            self.save_volume_guard(current_db, owner="duck")
                            info = {
                                "ducked": True,
                                "stage": st_kind,
                                "mode": eff_mode,
                                "dropDb": round(current_db - actual_ducked, 1),
                                "fromDb": current_db,
                                "toDb": actual_ducked,
                            }
                            self.last_duck_info = {**info, "at": _utc_iso_now()}
                        else:
                            info = {"ducked": False, "reason": "command_failed"}
            elif not force:
                info = {"ducked": False, "reason": "disabled"}

        try:
            yield info
        finally:
            if participating:
                with self._lock:
                    self._duck_depth = max(0, self._duck_depth - 1)
                    if self._duck_depth == 0:
                        if self._show_volume_active:
                            self._saved_db = None
                            self._ducked_db = None
                            self._duck_gen += 1
                            self._hold_listen_duck = False
                            self._wake_duck_s330_fallback = False
                        else:
                            self._restore_if_zero_locked()


def normalize_wav_for_cube(wav_bytes: bytes, target_sr: int = 48_000, target_ch: int = 2) -> bytes:
    """Normalize PCM16 WAV bytes to uniform 48 kHz stereo PCM16 for glitch-free Fire TV HDMI output.

    Returns the exact input bytes untouched (zero-copy) when already at `target_sr` & `target_ch`.
    """
    if not wav_bytes or len(wav_bytes) < 44 or wav_bytes[:4] != b"RIFF" or wav_bytes[8:12] != b"WAVE":
        return wav_bytes
    try:
        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            ch = int(wf.getnchannels())
            sw = int(wf.getsampwidth())
            sr = int(wf.getframerate())
            comptype = wf.getcomptype()
            if comptype != "NONE" or sw != 2 or ch not in (1, 2) or sr <= 0:
                return wav_bytes
            if sr == int(target_sr) and ch == int(target_ch):
                return wav_bytes
            raw_frames = wf.readframes(wf.getnframes())
    except Exception:
        return wav_bytes

    if not raw_frames:
        return wav_bytes

    arr = np.frombuffer(raw_frames, dtype="<i2").astype(np.float32) / 32768.0
    if ch == 2:
        arr = arr.reshape(-1, 2)
    else:
        arr = arr.reshape(-1)

    if sr != int(target_sr):
        g = math.gcd(int(target_sr), sr)
        up = int(target_sr) // g
        down = sr // g
        if arr.ndim == 2:
            arr = resample_poly(arr, up, down, axis=0).astype(np.float32)
        else:
            arr = resample_poly(arr, up, down).astype(np.float32)

    if int(target_ch) == 2 and arr.ndim == 1:
        arr = np.stack([arr, arr], axis=1)
    elif int(target_ch) == 1 and arr.ndim == 2:
        arr = arr.mean(axis=1)

    if arr.size == 0:
        return wav_bytes
    peak = float(np.max(np.abs(arr)))
    if peak > 0.99:
        arr = arr * (0.98 / peak)
    arr = np.clip(arr, -0.99, 0.99)
    pcm16 = np.round(arr * 32767.0).astype("<i2")
    bio = io.BytesIO()
    with wave.open(bio, "wb") as wf_out:
        wf_out.setnchannels(int(target_ch))
        wf_out.setsampwidth(2)
        wf_out.setframerate(int(target_sr))
        wf_out.writeframes(pcm16.tobytes())
    return bio.getvalue()


def encode_mono_pcm_to_wav(mono_pcm: np.ndarray, sr: int, *, lead_ms: int = 0, tail_ms: int = 0) -> bytes:
    """Convert mono float32 PCM (`-1..1`) into standard 16-bit PCM WAV bytes with optional digital silence padding."""
    arr = np.asarray(mono_pcm, dtype=np.float32).reshape(-1)
    eff_sr = max(8000, int(sr))
    if arr.size == 0:
        arr = np.zeros(int(max(1, eff_sr * 0.05)), dtype=np.float32)
    peak = float(np.max(np.abs(arr)))
    if peak > 0.98:
        arr = arr * (0.95 / peak)
    arr = np.clip(arr, -0.98, 0.98)
    lead_n = max(0, int(round(eff_sr * (max(0, int(lead_ms)) / 1000.0))))
    tail_n = max(0, int(round(eff_sr * (max(0, int(tail_ms)) / 1000.0))))
    if lead_n or tail_n:
        arr = np.concatenate([
            np.zeros(lead_n, dtype=np.float32),
            arr,
            np.zeros(tail_n, dtype=np.float32),
        ])
    pcm16 = np.round(arr * 32767.0).astype("<i2")
    bio = io.BytesIO()
    with wave.open(bio, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(eff_sr)
        wf.writeframes(pcm16.tobytes())
    return bio.getvalue()


def _tone_segment(freqs_hz: list[float], dur_sec: float, sr: int = 48_000, amp: float = 0.72) -> np.ndarray:
    n = max(1, int(round(dur_sec * sr)))
    t = np.linspace(0.0, dur_sec, n, endpoint=False, dtype=np.float32)
    sig = np.zeros(n, dtype=np.float32)
    for idx, f in enumerate(freqs_hz):
        weight = 1.0 / (1.0 + 0.35 * idx)
        sig += weight * (
            0.72 * np.sin(2.0 * np.pi * f * t)
            + 0.22 * np.sin(2.0 * np.pi * (f * 2.0) * t)
            + 0.08 * np.sin(2.0 * np.pi * (f * 3.0) * t)
        )
    atk = min(n // 4, max(4, int(round(0.012 * sr))))
    rel = min(n // 2, max(4, int(round(0.045 * sr))))
    env = np.ones(n, dtype=np.float32)
    env[:atk] = np.linspace(0.0, 1.0, atk, dtype=np.float32)
    env[-rel:] = np.linspace(1.0, 0.0, rel, dtype=np.float32)
    peak = float(np.max(np.abs(sig)))
    if peak > 1e-6:
        sig = sig * (amp / peak)
    return (sig * env).astype(np.float32)


def synth_ready_chime(sr: int = 48_000) -> bytes:
    """Two-tone crisp ready chime WAV."""
    a = _tone_segment([880.0], 0.065, sr=sr, amp=0.65)
    b = _tone_segment([1174.66], 0.095, sr=sr, amp=0.72)
    return encode_mono_pcm_to_wav(np.concatenate([a, b]), sr)


def synth_rest_done(sr: int = 48_000) -> bytes:
    """Three-note ascending rest-timer complete cue WAV."""
    gap = np.zeros(int(sr * 0.035), dtype=np.float32)
    p1 = _tone_segment([880.0], 0.11, sr=sr, amp=0.70)
    p2 = _tone_segment([1108.73], 0.11, sr=sr, amp=0.72)
    p3 = _tone_segment([1318.51], 0.22, sr=sr, amp=0.78)
    return encode_mono_pcm_to_wav(np.concatenate([p1, gap, p2, gap, p3]), sr)


def synth_pr_fanfare(sr: int = 48_000) -> bytes:
    """Offline fallback cue: dark 1.4s cinematic sub-bass impact drop (no MIDI fanfare triads)."""
    n = max(1, int(round(1.4 * sr)))
    t = np.linspace(0.0, 1.4, n, endpoint=False, dtype=np.float32)
    freq = 32.0 + 48.0 * np.exp(-t / 0.16)
    phase = 2.0 * np.pi * np.cumsum(freq) / float(sr)
    sub = np.sin(phase) * np.exp(-t / 0.52)
    transient = np.sin(2.0 * np.pi * 140.0 * t) * np.exp(-t / 0.035) * 0.45
    pcm = np.tanh(1.35 * (sub + transient)).astype(np.float32)
    rel = min(n // 2, int(0.18 * sr))
    pcm[-rel:] *= np.linspace(1.0, 0.0, rel, dtype=np.float32)
    return encode_mono_pcm_to_wav(pcm, sr)


def validate_sfx_filename(name: str) -> str | None:
    """Validate custom SFX basename safely (no path traversal)."""
    raw = str(name or "").strip()
    if not raw or "/" in raw or "\\" in raw or ".." in raw:
        return None
    p = Path(raw)
    if p.name != raw or p.suffix.lower() not in VALID_SFX_EXTS:
        return None
    return raw


class FireTvCubeAudioClient:
    """HTTP :8767 playback client & ADB audit/revive helper for the Fire TV Cube mixer APK."""

    def __init__(
        self,
        *,
        http_get: Callable[[str, float], tuple[int, bytes]] | None = None,
        http_post: Callable[[str, bytes, dict[str, str] | None, float], tuple[int, bytes]] | None = None,
        sleep_fn: Callable[[float], None] | None = None,
        allow_network: bool = True,
    ) -> None:
        self._http_get = http_get
        self._http_post = http_post
        self._sleep = sleep_fn or time.sleep
        self._allow_network = bool(allow_network)
        self.last_health: dict[str, Any] = {"ok": False, "error": "Not polled yet"}
        self._last_health_mono: float = 0.0
        self._last_health_key: str = ""
        self.last_adb_probe: dict[str, Any] = {}

    def _do_get(self, url: str, timeout: float = 0.9) -> tuple[int, bytes]:
        if self._http_get is not None:
            return self._http_get(url, timeout)
        if not self._allow_network:
            raise RuntimeError("Network I/O disabled in offline mode")
        return _default_http_get(url, timeout)

    def _do_post(
        self,
        url: str,
        body: bytes = b"",
        headers: dict[str, str] | None = None,
        timeout: float = 3.0,
    ) -> tuple[int, bytes]:
        if self._http_post is not None:
            return self._http_post(url, body, headers, timeout)
        if not self._allow_network:
            raise RuntimeError("Network I/O disabled in offline mode")
        return _default_http_post(url, body, headers, timeout)

    @staticmethod
    def _base_url(host: str, port: int) -> str:
        clean = str(host or "").strip()
        if not clean:
            return ""
        if ":" in clean and not clean.startswith("["):
            clean = clean.split(":", 1)[0].strip()
        return f"http://{clean}:{int(port)}"

    @staticmethod
    def _adb_serial(host: str, adb_port: int) -> str:
        clean = str(host or "").strip()
        if not clean:
            return ""
        if ":" in clean:
            return clean
        return f"{clean}:{int(adb_port)}"

    def health(self, host: str, port: int = 8767) -> dict[str, Any]:
        base = self._base_url(host, port)
        if not base:
            res = {"ok": False, "unconfigured": True, "error": "Cube IP not configured"}
            self.last_health = res
            return res
        try:
            code, raw = self._do_get(f"{base}/health", 1.5)
            if code >= 400:
                res = {"ok": False, "error": f"HTTP {code}"}
            else:
                parsed = json.loads(raw.decode("utf-8", errors="ignore"))
                if isinstance(parsed, dict):
                    res = {"ok": bool(parsed.get("ok", True)), **parsed}
                else:
                    res = {"ok": False, "error": "Invalid JSON health payload"}
        except Exception as exc:
            res = {"ok": False, "error": str(exc)}
        self.last_health = res
        if res.get("ok"):
            self._last_health_mono = time.monotonic()
            self._last_health_key = f"{host}:{int(port)}"
        else:
            self._last_health_mono = 0.0
        return res

    def cached_health(self, host: str, port: int = 8767, max_age_sec: float = 15.0) -> dict[str, Any]:
        """Return recent OK Cube health without blocking on HTTP when fresh within `max_age_sec`."""
        key = f"{host}:{int(port)}"
        if (
            self.last_health.get("ok")
            and self._last_health_key == key
            and self._last_health_mono > 0.0
            and (time.monotonic() - self._last_health_mono) <= float(max_age_sec)
        ):
            return dict(self.last_health)
        return self.health(host, port)

    def invalidate_health_cache(self) -> None:
        self._last_health_mono = 0.0

    def play_audio_bytes(
        self,
        host: str,
        port: int,
        audio_bytes: bytes,
        *,
        mode: str = "overlay",
        usage: str = "media",
        gain: float = 0.85,
        max_sec: int = 20,
        sync: bool = False,
        content_type: str = "audio/wav",
    ) -> dict[str, Any]:
        base = self._base_url(host, port)
        if not base:
            return {"ok": False, "error": "Cube IP not configured"}
        if content_type == "audio/wav":
            audio_bytes = normalize_wav_for_cube(audio_bytes, target_sr=48_000, target_ch=2)
        qs = urllib.parse.urlencode({
            "mode": mode if mode in VALID_MIX_MODES else "overlay",
            "usage": usage if usage in VALID_CUBE_USAGES else "media",
            "gain": f"{_clamp(float(gain), 0.05, 1.0):.2f}",
            "maxSec": str(max(1, min(60, int(max_sec)))),
            "sync": "1" if sync else "0",
        })
        timeout = max(5.0, float(max_sec) + 4.0) if sync else 5.0
        try:
            code, raw = self._do_post(
                f"{base}/play?{qs}",
                audio_bytes,
                {"Content-Type": content_type},
                timeout,
            )
            parsed = json.loads(raw.decode("utf-8", errors="ignore") or "{}")
            if code >= 400:
                return {"ok": False, "status": code, **parsed}
            return {"ok": bool(parsed.get("ok", True)), **parsed}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def play_wav_bytes(
        self,
        host: str,
        port: int,
        wav_bytes: bytes,
        *,
        mode: str = "overlay",
        usage: str = "media",
        gain: float = 0.85,
        max_sec: int = 20,
        sync: bool = False,
    ) -> dict[str, Any]:
        return self.play_audio_bytes(
            host,
            port,
            wav_bytes,
            mode=mode,
            usage=usage,
            gain=gain,
            max_sec=max_sec,
            sync=sync,
            content_type="audio/wav",
        )

    def play_url(
        self,
        host: str,
        port: int,
        url: str,
        *,
        mode: str = "takeover",
        usage: str = "media",
        gain: float = 0.90,
        max_sec: int = 30,
        sync: bool = False,
    ) -> dict[str, Any]:
        base = self._base_url(host, port)
        if not base:
            return {"ok": False, "error": "Cube IP not configured"}
        qs = urllib.parse.urlencode({
            "mode": mode if mode in VALID_MIX_MODES else "takeover",
            "usage": usage if usage in VALID_CUBE_USAGES else "media",
            "gain": f"{_clamp(float(gain), 0.05, 1.0):.2f}",
            "maxSec": str(max(1, min(60, int(max_sec)))),
            "sync": "1" if sync else "0",
            "url": str(url or "").strip(),
        })
        timeout = max(4.0, float(max_sec) + 4.0) if sync else 3.5
        try:
            code, raw = self._do_post(f"{base}/play?{qs}", b"", {}, timeout)
            parsed = json.loads(raw.decode("utf-8", errors="ignore") or "{}")
            return {"ok": code < 400 and bool(parsed.get("ok", True)), **parsed}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def stop(self, host: str, port: int = 8767) -> dict[str, Any]:
        base = self._base_url(host, port)
        if not base:
            return {"ok": False, "error": "Cube IP not configured"}
        try:
            code, raw = self._do_post(f"{base}/stop", b"", {}, 2.0)
            parsed = json.loads(raw.decode("utf-8", errors="ignore") or "{}")
            return {"ok": code < 400 and bool(parsed.get("ok", True)), **parsed}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def adb_probe_and_audit(
        self,
        adb_controller: Any,
        host: str,
        adb_port: int = 5555,
        cube_port: int = 8767,
    ) -> dict[str, Any]:
        serial = self._adb_serial(host, adb_port)
        if not serial:
            return {"ok": False, "state": "unconfigured", "message": "Enter the Fire TV Cube IP address first."}
        if adb_controller is None:
            return {"ok": False, "state": "error", "serial": serial, "message": "ADB controller unavailable."}

        st, detail = adb_controller._connect_and_status(serial)
        if st != "device":
            msg = (
                f"Accept the 'Allow USB debugging' prompt on the Fire TV Cube ({serial})."
                if st == "unauthorized"
                else f"Cube ADB offline at {serial}: {detail or 'Enable ADB Debugging on the Cube'}"
            )
            res = {"ok": False, "state": st, "serial": serial, "message": msg, "health": self.health(host, cube_port)}
            self.last_adb_probe = res
            return res

        def _sh(*args: str, timeout: float = 4.0) -> str:
            rc, out, _ = adb_controller._run(["-s", serial, "shell", *args], timeout=timeout)
            return out.strip() if rc == 0 else ""

        model = (_sh("getprop", "ro.product.model").splitlines() or [""])[0].strip()
        android_ver = (_sh("getprop", "ro.build.version.release").splitlines() or [""])[0].strip()
        surr_out = _sh("settings", "get", "global", "encoded_surround_output")
        surr_mode = _sh("settings", "get", "global", "surround_sound_mode")
        apk_path = _sh("pm", "path", "com.froriep.armoryaudio")
        pkgs_raw = _sh("pm", "list", "packages", "-3", timeout=6.0)
        third_party = sorted(
            line[len("package:") :].strip()
            for line in pkgs_raw.splitlines()
            if line.strip().startswith("package:")
        )
        health_res = self.health(host, cube_port)
        res = {
            "ok": True,
            "state": "device",
            "serial": serial,
            "model": model,
            "androidVersion": android_ver,
            "surroundOutput": surr_out,
            "surroundMode": surr_mode,
            "apkInstalled": bool(apk_path),
            "apkPath": apk_path,
            "thirdPartyPackages": third_party,
            "health": health_res,
            "message": f"Connected to {model or serial} (Android {android_ver or '?'}) · APK {'installed' if apk_path else 'not installed yet'}",
        }
        self.last_adb_probe = res
        return res

    def adb_ensure_service(
        self,
        adb_controller: Any,
        host: str,
        adb_port: int = 5555,
        cube_port: int = 8767,
    ) -> dict[str, Any]:
        serial = self._adb_serial(host, adb_port)
        if not serial:
            return {"ok": False, "state": "unconfigured", "message": "Enter the Fire TV Cube IP address first."}
        if adb_controller is None:
            return {"ok": False, "state": "error", "serial": serial, "message": "ADB controller unavailable."}

        st, detail = adb_controller._connect_and_status(serial)
        if st != "device":
            return {"ok": False, "state": st, "serial": serial, "message": f"ADB not ready ({st}): {detail}"}

        adb_controller._run(
            ["-s", serial, "shell", "dumpsys", "deviceidle", "whitelist", "+com.froriep.armoryaudio"],
            timeout=5.0,
        )
        rc, out, err = adb_controller._run(
            ["-s", serial, "shell", "am", "start-foreground-service", "-n", "com.froriep.armoryaudio/.ArmoryAudioService"],
            timeout=5.0,
        )
        if rc != 0:
            adb_controller._run(
                ["-s", serial, "shell", "am", "startservice", "-n", "com.froriep.armoryaudio/.ArmoryAudioService"],
                timeout=5.0,
            )

        health_res: dict[str, Any] = {"ok": False}
        for _ in range(3):
            health_res = self.health(host, cube_port)
            if health_res.get("ok"):
                break
            self._sleep(0.4)

        return {
            "ok": bool(health_res.get("ok")),
            "state": "online" if health_res.get("ok") else "started",
            "serial": serial,
            "health": health_res,
            "message": (
                f"Cube service online on :{cube_port}"
                if health_res.get("ok")
                else f"Start sent ({(out or err).strip() or 'ok'}), waiting for :{cube_port}/health"
            ),
        }


class AudioMatrixStore:
    """Persistent Gym App × Mix Mode compatibility matrix (`audio_matrix.json`)."""

    def __init__(self, root_dir: Path | None = None) -> None:
        self.path = (root_dir / "audio_matrix.json") if root_dir is not None else None
        self._lock = threading.RLock()
        self._cells: dict[str, dict[str, dict[str, str]]] = {}
        self._init_defaults()
        self._load()

    def _init_defaults(self) -> None:
        self._cells = {
            app: {
                mode: {"status": "untested", "behavior": "", "notes": "", "updatedAt": ""}
                for mode in MATRIX_MODES
            }
            for app in MATRIX_APPS
        }

    def _load(self) -> None:
        if self.path is None or not self.path.is_file():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            cells = raw.get("cells") if isinstance(raw, dict) else None
            if not isinstance(cells, dict):
                return
            for app, row in cells.items():
                if not isinstance(row, dict):
                    continue
                dst_row = self._cells.setdefault(str(app), {
                    m: {"status": "untested", "behavior": "", "notes": "", "updatedAt": ""}
                    for m in MATRIX_MODES
                })
                for mode, entry in row.items():
                    if mode in MATRIX_MODES and isinstance(entry, dict):
                        st = str(entry.get("status", "untested")).lower()
                        dst_row[mode] = {
                            "status": st if st in VALID_MATRIX_STATUSES else "untested",
                            "behavior": str(entry.get("behavior", "") or ""),
                            "notes": str(entry.get("notes", "") or ""),
                            "updatedAt": str(entry.get("updatedAt", "") or ""),
                        }
        except Exception:
            pass

    def _save_locked(self) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.snapshot_dict(), indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def record(
        self,
        app: str,
        mode: str,
        *,
        status: str,
        behavior: str = "",
        notes: str = "",
    ) -> dict[str, Any]:
        app_clean = str(app or "").strip()
        mode_clean = str(mode or "").strip().lower()
        st_clean = str(status or "untested").strip().lower()
        if not app_clean or mode_clean not in MATRIX_MODES:
            raise ValueError("Invalid app or mode")
        if st_clean not in VALID_MATRIX_STATUSES:
            st_clean = "untested"
        with self._lock:
            row = self._cells.setdefault(
                app_clean,
                {m: {"status": "untested", "behavior": "", "notes": "", "updatedAt": ""} for m in MATRIX_MODES},
            )
            row[mode_clean] = {
                "status": st_clean,
                "behavior": str(behavior or "").strip(),
                "notes": str(notes or "").strip(),
                "updatedAt": _utc_iso_now() if st_clean != "untested" or behavior or notes else "",
            }
            self._save_locked()
            return self.snapshot_dict()

    def reset(self) -> dict[str, Any]:
        with self._lock:
            self._init_defaults()
            self._save_locked()
            return self.snapshot_dict()

    def snapshot_dict(self) -> dict[str, Any]:
        with self._lock:
            apps = list(dict.fromkeys([*MATRIX_APPS, *self._cells.keys()]))
            return {
                "apps": apps,
                "modes": list(MATRIX_MODES),
                "cells": {
                    app: {mode: dict(self._cells[app][mode]) for mode in MATRIX_MODES}
                    for app in apps
                },
            }


class HouseAudioManager:
    """Unified coordinator for Denon AVR-3313CI ducking, Fire TV Cube playback, and S330 fallback."""

    def __init__(
        self,
        *,
        root_dir: Path | None = None,
        config: HouseAudioConfig | None = None,
        adb_controller: Any = None,
        allow_network: bool = True,
        denon_http_get: Callable[[str, float], tuple[int, bytes]] | None = None,
        denon_telnet_exec: Callable[[str, Sequence[str], bool], dict[str, Any]] | None = None,
        cube_http_get: Callable[[str, float], tuple[int, bytes]] | None = None,
        cube_http_post: Callable[[str, bytes, dict[str, str] | None, float], tuple[int, bytes]] | None = None,
        sleep_fn: Callable[[float], None] | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self.cfg = config or HouseAudioConfig()
        self.root_dir = root_dir
        self.sfx_dir = (root_dir / "sfx") if root_dir is not None else None
        if self.sfx_dir is not None:
            self.sfx_dir.mkdir(parents=True, exist_ok=True)
        self.adb = adb_controller
        self.allow_network = bool(allow_network)
        self.denon = DenonAvrClient(
            self.get_config,
            http_get=denon_http_get,
            telnet_exec=denon_telnet_exec,
            sleep_fn=sleep_fn,
            allow_network=allow_network,
            state_dir=root_dir,
        )
        self.cube = FireTvCubeAudioClient(
            http_get=cube_http_get,
            http_post=cube_http_post,
            sleep_fn=sleep_fn,
            allow_network=allow_network,
        )
        self.matrix = AudioMatrixStore(root_dir=root_dir)
        self._probe_cache_ts: float = 0.0
        self._probe_denon: dict[str, Any] | None = None
        self._probe_cube: dict[str, Any] | None = None
        self._last_cube_revive_mono: float = 0.0

    def invalidate_probe_cache(self) -> None:
        with self._lock:
            self._probe_cache_ts = 0.0
            self._probe_denon = None
            self._probe_cube = None

    def get_config(self) -> HouseAudioConfig:
        with self._lock:
            return self.cfg

    def update_config(self, raw: dict[str, Any]) -> HouseAudioConfig:
        with self._lock:
            merged = {**self.cfg.to_dict(), **(raw or {})}
            self.cfg = HouseAudioConfig.from_dict(merged)
            self._probe_cache_ts = 0.0
            self._probe_denon = None
            self._probe_cube = None
            return self.cfg

    def list_sfx_files(self) -> list[dict[str, Any]]:
        if self.sfx_dir is None or not self.sfx_dir.is_dir():
            return []
        items: list[dict[str, Any]] = []
        for p in sorted(self.sfx_dir.iterdir(), key=lambda x: x.name.lower()):
            if not p.is_file():
                continue
            valid = validate_sfx_filename(p.name)
            if not valid:
                continue
            items.append({"name": valid, "bytes": int(p.stat().st_size), "ext": p.suffix.lower()})
        return items

    def _maybe_auto_revive_cube(self, cfg: HouseAudioConfig) -> None:
        if not self.allow_network or self.adb is None or not cfg.cube_enabled or not cfg.cube_host:
            return
        now = time.monotonic()
        with self._lock:
            if (now - self._last_cube_revive_mono) < 300.0:
                return
            self._last_cube_revive_mono = now

        def _worker() -> None:
            try:
                ser = self.cube._adb_serial(cfg.cube_host, cfg.cube_adb_port)
                st, _ = self.adb._connect_and_status(ser)
                if st == "device":
                    self.cube.adb_ensure_service(self.adb, cfg.cube_host, cfg.cube_adb_port, cfg.cube_port)
                    self.invalidate_probe_cache()
            except Exception:
                pass

        threading.Thread(target=_worker, name="cube-audio-auto-revive", daemon=True).start()

    def resolve_voice_target(
        self,
        kind: str = "tts",
        *,
        denon_status: dict[str, Any] | None = None,
        cube_health: dict[str, Any] | None = None,
    ) -> str:
        cfg = self.get_config()
        if cfg.output_route == "s330":
            return "s330"
        if not cfg.cube_enabled or not cfg.cube_host:
            return "s330"
        if cfg.output_route == "cube":
            return "cube"
        # "auto": play on Cube only when Denon is ON on Media Player AND Cube :8767/health is alive
        use_cache = bool(self.allow_network and self.denon._http_get is None)
        if cfg.denon_enabled and cfg.denon_host:
            den_st = (
                denon_status
                if denon_status is not None
                else (self.denon.get_cached_status(max_age_sec=8.0) if use_cache else self.denon.get_status())
            )
            if not den_st.get("ok") or den_st.get("power") != "ON":
                return "s330"
            inp = str(den_st.get("input") or "").upper()
            if inp not in CUBE_DENON_INPUTS:
                return "s330"
        use_cube_cache = bool(self.allow_network and self.cube._http_get is None)
        health = (
            cube_health
            if cube_health is not None
            else (self.cube.cached_health(cfg.cube_host, cfg.cube_port, max_age_sec=15.0) if use_cube_cache else self.cube.health(cfg.cube_host, cfg.cube_port))
        )
        res_target = "cube" if health.get("ok") else "s330"
        if not health.get("ok"):
            self._maybe_auto_revive_cube(cfg)
        return res_target

    def _s330_duck_context(self) -> Any:
        return self.denon.duck_context(stage="output", s330_fallback=True)

    def try_route_voice_pcm(self, mono_pcm: np.ndarray, sr: int, *, kind: str = "tts") -> dict[str, Any]:
        """Route RoomVoice chimes/TTS to Fire TV Cube when active, falling back cleanly to PowerConf S330."""
        cfg = self.get_config()
        target = self.resolve_voice_target(kind=kind)
        if target != "cube":
            if kind == "ready_chime":
                return {"handled": False, "route": "s330"}
            return {"handled": False, "route": "s330", "duckContext": self._s330_duck_context}

        if kind == "rec_chime":
            mode = "duck"
            gain = cfg.sfx_gain
            lead_ms = 180
            tail_ms = 60
        elif kind in ("chime", "ready_chime", "rest_done", "err_chime"):
            mode = cfg.chime_mode
            gain = min(cfg.sfx_gain, 0.65) if kind == "err_chime" else cfg.sfx_gain
            lead_ms = 80 if kind == "ready_chime" else (120 if kind == "err_chime" else 140)
            tail_ms = 40 if kind == "ready_chime" else 60
        elif kind == "hype":
            mode = cfg.hype_mode
            gain = cfg.sfx_gain
            lead_ms = 140
            tail_ms = 60
        else:
            mode = cfg.readback_mode
            gain = cfg.readback_gain
            lead_ms = 220
            tail_ms = 60
        dur_sec = (float(np.asarray(mono_pcm).size) / float(max(1, sr))) + ((lead_ms + tail_ms) / 1000.0)
        wav_bytes = encode_mono_pcm_to_wav(mono_pcm, sr, lead_ms=lead_ms, tail_ms=tail_ms)

        if kind == "ready_chime":
            res = self.cube.play_wav_bytes(
                cfg.cube_host,
                cfg.cube_port,
                wav_bytes,
                mode=mode,
                usage=cfg.cube_usage,
                gain=gain,
                max_sec=max(5, int(math.ceil(dur_sec + 3.0))),
                sync=True,
            )
        else:
            with self.denon.duck_context():
                res = self.cube.play_wav_bytes(
                    cfg.cube_host,
                    cfg.cube_port,
                    wav_bytes,
                    mode=mode,
                    usage=cfg.cube_usage,
                    gain=gain,
                    max_sec=max(5, int(math.ceil(dur_sec + 3.0))),
                    sync=True,
                )
        if res.get("ok"):
            return {"handled": True, "route": "cube", "mode": mode, "durationSec": dur_sec}
        self.cube.invalidate_health_cache()
        self._maybe_auto_revive_cube(cfg)
        return {
            "handled": False,
            "route": "s330",
            "fallback": True,
            "error": res.get("error", ""),
            "duckContext": self._s330_duck_context,
        }

    def test_play(
        self,
        *,
        kind: str = "chime",
        mode: str | None = None,
        usage: str | None = None,
        gain: float | None = None,
        target: str = "auto",
        text: str = "225 for 8, got it",
        sfx_file: str = "",
        with_denon_duck: bool = False,
        synthesize_tts_fn: Callable[[str], tuple[np.ndarray, int] | None] | None = None,
        play_s330_fn: Callable[[np.ndarray, int, str], bool] | None = None,
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        cfg = self.get_config()
        kind_clean = str(kind or "chime").strip().lower()
        mode_clean = str(mode or "").strip().lower()
        if mode_clean not in VALID_MIX_MODES:
            mode_clean = (
                cfg.hype_mode
                if kind_clean in ("pr_fanfare", "sfx")
                else (cfg.chime_mode if kind_clean in ("chime", "rest_done") else cfg.readback_mode)
            )
        usage_clean = str(usage or cfg.cube_usage).strip().lower()
        if usage_clean not in VALID_CUBE_USAGES:
            usage_clean = cfg.cube_usage
        gain_val = _clamp(
            float(gain if gain is not None else (cfg.readback_gain if kind_clean == "tts" else cfg.sfx_gain)),
            0.05,
            1.0,
        )

        # Build audio bytes (or WAV PCM for S330)
        payload_bytes: bytes = b""
        content_type = "audio/wav"
        pcm_pair: tuple[np.ndarray, int] | None = None

        if kind_clean == "chime":
            payload_bytes = synth_ready_chime()
        elif kind_clean == "rest_done":
            payload_bytes = synth_rest_done()
        elif kind_clean == "pr_fanfare":
            candidates: list[Path] = []
            if self.sfx_dir is not None:
                candidates.append(self.sfx_dir / "pr_bell_crowd.wav")
            if self.allow_network:
                candidates.append(Path(r"S:\ArmoryCam\sfx\pr_bell_crowd.wav"))
            bell_path = next((p for p in candidates if p.is_file() and p.stat().st_size > 1000), None)
            payload_bytes = bell_path.read_bytes() if bell_path is not None else synth_pr_fanfare()
        elif kind_clean == "tts":
            clean_txt = str(text or "225 for 8, got it").strip()
            if synthesize_tts_fn is not None:
                pcm_pair = synthesize_tts_fn(clean_txt)
            if pcm_pair is not None:
                payload_bytes = encode_mono_pcm_to_wav(pcm_pair[0], pcm_pair[1])
            else:
                payload_bytes = synth_ready_chime()
        elif kind_clean == "sfx":
            valid_name = validate_sfx_filename(sfx_file)
            if not valid_name or self.sfx_dir is None:
                return {"ok": False, "error": "Select a valid SFX file in S:\\ArmoryCam\\sfx\\"}
            fpath = self.sfx_dir / valid_name
            if not fpath.is_file():
                return {"ok": False, "error": f"Missing SFX file: {valid_name}"}
            payload_bytes = fpath.read_bytes()
            ext = fpath.suffix.lower()
            content_type = {
                ".wav": "audio/wav",
                ".mp3": "audio/mpeg",
                ".ogg": "audio/ogg",
                ".m4a": "audio/mp4",
            }.get(ext, "application/octet-stream")
        else:
            return {"ok": False, "error": f"Unknown test sound kind: {kind_clean}"}

        tgt = str(target or "auto").strip().lower()
        if tgt not in ("auto", "cube", "s330"):
            tgt = "auto"
        chosen = self.resolve_voice_target(kind=kind_clean) if tgt == "auto" else tgt
        if chosen == "cube" and not cfg.cube_host:
            if tgt == "cube":
                return {"ok": False, "error": "Enter the Fire TV Cube IP first"}
            chosen = "s330"

        def _exec_play() -> dict[str, Any]:
            if chosen == "cube":
                res = self.cube.play_audio_bytes(
                    cfg.cube_host,
                    cfg.cube_port,
                    payload_bytes,
                    mode=mode_clean,
                    usage=usage_clean,
                    gain=gain_val,
                    max_sec=25,
                    sync=bool(with_denon_duck),
                    content_type=content_type,
                )
                return {**res, "route": "cube", "mode": mode_clean, "usage": usage_clean, "kind": kind_clean}

            # S330 path
            if pcm_pair is None and content_type == "audio/wav":
                try:
                    with wave.open(io.BytesIO(payload_bytes), "rb") as wf:
                        frames = wf.readframes(wf.getnframes())
                        sr_w = wf.getframerate()
                        arr = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32767.0
                        if wf.getnchannels() > 1:
                            arr = arr.reshape(-1, wf.getnchannels()).mean(axis=1)
                        pcm_pair_local = (arr, sr_w)
                except Exception:
                    pcm_pair_local = None
            else:
                pcm_pair_local = pcm_pair

            if play_s330_fn is not None and pcm_pair_local is not None:
                ok = bool(play_s330_fn(pcm_pair_local[0], pcm_pair_local[1], kind_clean))
                return {"ok": ok, "route": "s330", "mode": "s330", "kind": kind_clean}
            return {"ok": False, "route": "s330", "error": "S330 playback unavailable for this file"}

        t_prep_done = time.perf_counter()
        if with_denon_duck:
            with self.denon.duck_context(force=True) as duck_info:
                out = _exec_play()
            t_end = time.perf_counter()
            timing = {
                "prepMs": int(round((t_prep_done - t0) * 1000.0)),
                "playMs": int(round((t_end - t_prep_done) * 1000.0)),
                "totalMs": int(round((t_end - t0) * 1000.0)),
            }
            return {**out, "denonDuck": duck_info, "timing": timing}
        out = _exec_play()
        t_end = time.perf_counter()
        timing = {
            "prepMs": int(round((t_prep_done - t0) * 1000.0)),
            "playMs": int(round((t_end - t_prep_done) * 1000.0)),
            "totalMs": int(round((t_end - t0) * 1000.0)),
        }
        return {**out, "timing": timing}

    def wake_duck_callbacks(self) -> dict[str, Callable[..., Any]]:
        """Expose fast wake-duck lifecycle hooks for RoomVoiceService."""
        return {
            "begin": self.denon.begin_wake_duck,
            "end": self.denon.end_wake_duck,
            "extend": self.denon.extend_wake_duck,
            "refresh": lambda: self.denon.get_status() if self.denon._duck_depth == 0 else self.denon.last_status,
        }

    def status_dict(self, *, live_probe: bool = True, force_probe: bool = False) -> dict[str, Any]:
        cfg = self.get_config()
        now = time.monotonic()
        if live_probe:
            with self._lock:
                cache_valid = (
                    not force_probe
                    and self._probe_denon is not None
                    and (now - self._probe_cache_ts) < 10.0
                )
                cached_denon = self._probe_denon
                cached_cube = self._probe_cube
            if cache_valid:
                denon_st = cached_denon  # type: ignore[assignment]
                cube_st = (
                    cached_cube
                    if (cfg.cube_host and cached_cube is not None)
                    else {"ok": False, "unconfigured": True, "error": "Cube IP not configured"}
                )
            else:
                denon_st = self.denon.get_status()
                cube_st = (
                    self.cube.health(cfg.cube_host, cfg.cube_port)
                    if cfg.cube_host
                    else {"ok": False, "unconfigured": True, "error": "Cube IP not configured"}
                )
                with self._lock:
                    self._probe_denon = denon_st
                    self._probe_cube = cube_st if cfg.cube_host else None
                    self._probe_cache_ts = time.monotonic()
        else:
            denon_st = self.denon.last_status
            cube_st = (
                {"ok": False, "unconfigured": True, "error": "Cube IP not configured"}
                if not cfg.cube_host
                else self.cube.last_health
            )
        return {
            "config": cfg.to_dict(),
            "denon": denon_st,
            "nightMode": self.denon.get_night_mode_state(),
            "cube": cube_st,
            "activeRoute": self.resolve_voice_target(denon_status=denon_st, cube_health=cube_st),
            "sfxFiles": self.list_sfx_files(),
            "matrix": self.matrix.snapshot_dict(),
            "lastDuck": self.denon.last_duck_info,
            "lastAdbProbe": self.cube.last_adb_probe,
        }
