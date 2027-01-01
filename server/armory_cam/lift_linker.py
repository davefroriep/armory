"""Verified-lifts-only clip linker, 5-frame JPEG strip labeler & Finish-Workout reconciler.

Layer 1 (100% local GTX 1650, free):
  - Subtracts already-claimed clip spans on the station camera across the ENTIRE session.
  - Scans unclaimed motion windows with `yolo11n-pose` (`lift_detector.py`) and strictly
    drops non-lifts (walking around, loading plates, adjusting benches).
  - Supports stationary-hold detection for timed/isometric exercises (`ex_type == "time"`).
  - Falls back to `bar_tracker` ONLY for `chest_fly_cam` / `leg_machine` when pose finds 0.
  - NEVER returns raw motion bursts.

Layer 2 (5-frame horizontal JPEG contact strip via `gemini-flash-latest`, cheap & cached):
  - Builds a 5-frame JPEG strip straight from `service.get_tape_frame_jpeg` (no video encode).
  - Scopes classification to today's active workout exercise list + home-gym plate math.
  - Caches labels in `S:\\ArmoryCam\\tapes\\<sid>\\strip_labels_v1.json`.
  - Gracefully pauses when Gemini API spend cap (`429 RESOURCE_EXHAUSTED`) is active.
"""

from __future__ import annotations

from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import threading
import time
from typing import Any, Sequence
import uuid

import cv2
import numpy as np

try:
    from . import backfill_manager as bm  # noqa: E402
    from . import bar_tracker as bt  # noqa: E402
    from . import legacy_pipeline as lp  # noqa: E402
    from . import lift_detector as ld  # noqa: E402
    from . import station_config as sc  # noqa: E402
except ImportError:
    import backfill_manager as bm  # noqa: E402
    import bar_tracker as bt  # noqa: E402
    import legacy_pipeline as lp  # noqa: E402
    import lift_detector as ld  # noqa: E402
    import station_config as sc  # noqa: E402


STRIP_MODEL = "gemini-flash-latest"
SAMPLE_FRACS: tuple[float, ...] = (0.08, 0.28, 0.50, 0.72, 0.90)
TILE_HEIGHT = 240
DIVIDER_PX = 2
MAX_IDENTIFY_CANDIDATES = 8
MAX_VERIFIED_CACHE_KEYS = 48
DEFAULT_DAILY_SPEND_CAP_USD = 2.00
MODEL_RATES_PER_M: dict[str, tuple[float, float]] = {
    "gemini-flash-latest": (0.50, 3.00),
    "gemini-pro-latest": (2.00, 12.00),
}
_CACHE_LOCK = threading.RLock()
_USAGE_LOCK = threading.Lock()
_TTS_SECRETS_PATH = Path(r"S:\ArmoryCam\tts_secrets.json")


def usage_log_path(root: Path) -> Path:
    return Path(root) / "audits" / "gemini_api_usage.jsonl"


def _effective_daily_cap_usd() -> float:
    raw = str(os.environ.get("ARMORY_GEMINI_DAILY_CAP_USD") or "").strip()
    if raw:
        try:
            val = float(raw)
            if val > 0:
                return round(val, 2)
        except ValueError:
            pass
    return DEFAULT_DAILY_SPEND_CAP_USD


def _parse_usage_tokens(usage: dict[str, int] | None) -> tuple[int, int, int, int]:
    u = usage or {}
    in_tok = max(0, int(u.get("prompt") or u.get("prompt_tokens") or u.get("promptTokenCount") or 0))
    out_tok = max(0, int(u.get("output") or u.get("output_tokens") or u.get("candidatesTokenCount") or 0))
    think_tok = max(0, int(u.get("thoughts") or u.get("thinking_tokens") or u.get("thoughtsTokenCount") or 0))
    total_tok = max(in_tok + out_tok + think_tok, int(u.get("total") or u.get("total_tokens") or u.get("totalTokenCount") or 0))
    return (in_tok, out_tok, think_tok, total_tok)


def estimate_usage_usd(model: str, usage: dict[str, int] | None) -> float:
    in_tok, out_tok, think_tok, _ = _parse_usage_tokens(usage)
    in_rate, out_rate = MODEL_RATES_PER_M.get(str(model or "").strip(), MODEL_RATES_PER_M[STRIP_MODEL])
    return (in_tok * in_rate + (out_tok + think_tok) * out_rate) / 1_000_000.0


def record_gemini_usage(
    root: Path,
    *,
    caller: str,
    model: str,
    usage: dict[str, int] | None,
    date_str: str | None = None,
) -> dict[str, Any]:
    prompt_t, output_t, think_t, total_t = _parse_usage_tokens(usage)
    est_usd = estimate_usage_usd(model, usage)
    now_dt = datetime.now()
    eff_date = str(date_str or now_dt.strftime("%Y-%m-%d"))
    row = {
        "ts": now_dt.strftime("%Y-%m-%d %H:%M:%S"),
        "date": eff_date,
        "caller": str(caller or "unknown"),
        "model": str(model or STRIP_MODEL),
        "promptTokens": prompt_t,
        "outputTokens": output_t,
        "thinkingTokens": think_t,
        "totalTokens": total_t,
        "estUsd": round(est_usd, 6),
    }
    p = usage_log_path(root)
    with _USAGE_LOCK:
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            with p.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row) + "\n")
        except OSError:
            pass
    return row


def summarize_gemini_usage(root: Path, *, date_str: str | None = None) -> dict[str, Any]:
    eff_date = str(date_str or datetime.now().strftime("%Y-%m-%d"))
    eff_month = eff_date[:7]
    today_calls = today_tokens = 0
    today_usd = 0.0
    month_calls = month_tokens = 0
    month_usd = 0.0
    p = usage_log_path(root)
    if p.is_file():
        with _USAGE_LOCK:
            lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        for line in lines:
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            d = str(r.get("date") or r.get("ts", "")[:10])
            tok = int(r.get("totalTokens") or 0)
            usd = float(r.get("estUsd") or 0.0)
            if d[:7] == eff_month:
                month_calls += 1
                month_tokens += tok
                month_usd += usd
            if d == eff_date:
                today_calls += 1
                today_tokens += tok
                today_usd += usd
    return {
        "date": eff_date,
        "month": eff_month,
        "todayCalls": today_calls,
        "todayTokens": today_tokens,
        "todayUsd": round(today_usd, 6),
        "monthCalls": month_calls,
        "monthTokens": month_tokens,
        "monthUsd": round(month_usd, 6),
        "dailyCapUsd": _effective_daily_cap_usd(),
    }

_STRIP_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "is_lift": {"type": "boolean"},
        "is_owner": {"type": "boolean"},
        "ex_id": {"type": "string"},
        "ex_name": {"type": "string"},
        "estimated_weight_lb": {"type": "number", "nullable": True},
        "confidence": {"type": "number"},
        "reason": {"type": "string"},
    },
    "required": [
        "is_lift",
        "is_owner",
        "ex_id",
        "ex_name",
        "confidence",
        "reason",
    ],
}

_STRIP_SYSTEM = """You are identifying a SINGLE gym exercise set from a 5-frame horizontal contact strip (sampled across the clip at 8%, 28%, 50%, 72%, and 90% with timestamps stamped in each tile).

Choose ONLY from the provided workout exercise list (matching `ex_id` and `ex_name` exactly), OR:
- `ex_id="other"` if it is a real resistance lift not in the workout list
- `ex_id="non_lift"` (`is_lift=false`) if no resistance lift is occurring (walking, resting, loading plates, adjusting bench, empty room)

Owner identity rules (`is_owner`):
- When reference image(s) of the workout owner (Dave) are provided BEFORE the 5-frame strip, set `is_owner=true` ONLY if the person actively PERFORMING the lift in the 5-frame strip is clearly the same person as Dave (build, head/hair, outfit, shoes, sleeves/wraps). Ignore anyone spotting, resting, sitting, or walking in the background.
- Set `is_owner=false` if a DIFFERENT person (e.g. a training partner / buddy) is actively performing the lift.
- If no owner reference image is provided, default `is_owner=true`.

Home-gym exact weight rules (when plates/barbell/stack are clearly visible):
- Standard barbell unloaded tare = {bb_tare:g} lb.
- Smith machine carriage unloaded tare = {smith_tare:g} lb (total = {smith_tare:g} + 2 * plates_per_side).
- Weight stacks = 10 lb per plate (count plates above the pin * 10 lb).
- Standard iron plates per side: 45, 25, 10, 5 lb (NO 35 lb plates!). Fractional plates: bright green = 2.5 lb, white = 1.25 lb.
- Plates are almost always loaded big-to-small inside-out, though rarely out-of-order during buddy workouts (e.g., stacking a 45 lb plate outside a 25 lb plate) — judge each visible plate by its diameter rather than assuming strictly decreasing order.
- Return `estimated_weight_lb = null` when plates/dumbbells/stack pin cannot be read reliably. Do NOT guess.

Keep `reason` concise (<= 100 chars). Return strictly JSON matching the schema.""".format(
    bb_tare=sc.get_bar_tare_lb("bb", default=45.0),
    smith_tare=sc.get_bar_tare_lb("smith", default=50.0),
)

_TIEBREAK_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "is_owner": {"type": "boolean"},
        "is_working_set": {"type": "boolean"},
        "completed_reps": {"type": "integer"},
        "confidence": {"type": "number"},
        "reason": {"type": "string"},
    },
    "required": [
        "is_owner",
        "is_working_set",
        "completed_reps",
        "confidence",
        "reason",
    ],
}

_TIEBREAK_SYSTEM = """You are reviewing a short 4 fps silent video clip of a gym station to break a tie between candidate clips for ONE missing logged set.
Determine:
1. `is_owner`: true ONLY if the person actively performing the lift matches the workout owner (Dave) shown in the preceding reference image(s). Ignore anyone resting/walking in the background.
2. `is_working_set`: true ONLY if the lifter performs actual completed repetitions of the exercise (false if merely sitting, setting up, adjusting grip/bench, unracking briefly without completing reps, or stretching).
3. `completed_reps`: count of full completed repetitions actually performed in this clip (0 if none).
4. `confidence`: 0.0 to 1.0.
5. `reason`: concise <= 100 chars.
Return strictly JSON matching the schema."""

_SHORT_EX_OVERRIDES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\btriceps?\s+isometric\s+hold\b", re.I), "Tri Iso"),
    (re.compile(r"\bleg\s+machine\s+sit\s*up\b", re.I), "Sit-Up"),
    (re.compile(r"\bstanding\s+calf\s+raise\b", re.I), "Calf Raise"),
    (re.compile(r"\bbulgarian\s+split\s+squat\b", re.I), "Split Squat"),
    (re.compile(r"\bromanian\s+deadlift\b", re.I), "RDL"),
    (re.compile(r"\blow\s+bar\s+squat\b", re.I), "Squat"),
    (re.compile(r"\bbarbell\s+back\s+squat\b", re.I), "Squat"),
    (re.compile(r"\bdeadlift\b", re.I), "Deadlift"),
    (re.compile(r"\bbarbell\s+bench\s+press\b", re.I), "Bench"),
    (re.compile(r"\bsmith\s+machine\s+incline\s+press\b", re.I), "Smith Incline"),
    (re.compile(r"\bsmith\s+machine\s+row\b", re.I), "Smith Row"),
    (re.compile(r"\bsmith\s+machine\s+overhead\s+press\b", re.I), "Smith OHP"),
    (re.compile(r"\bseated\s+dumbbell\s+shoulder\s+press\b", re.I), "DB OHP"),
    (re.compile(r"\bdumbbell\s+lateral\s+raise\b", re.I), "Lat Raise"),
    (re.compile(r"\bcable\s+triceps?\s+pushdown\b", re.I), "Pushdown"),
    (re.compile(r"\bneutral[- ]grip\s+lat\s+pulldown\b", re.I), "Pulldown"),
    (re.compile(r"\blat\s+pulldown\b", re.I), "Pulldown"),
    (re.compile(r"\bchest\s+fly\s+machine\b", re.I), "Chest Fly"),
    (re.compile(r"\bdumbbell\s+row\b", re.I), "DB Row"),
    (re.compile(r"\brear\s+delt\s+fly\b", re.I), "Rear Delt"),
    (re.compile(r"\bdumbbell\s+curl\b", re.I), "DB Curl"),
    (re.compile(r"\bpull[- ]?up\b", re.I), "Pull-Up"),
    (re.compile(r"\bcable\s+crunch\b", re.I), "Cable Crunch"),
)


def _safe_slug(s: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", str(s or "").strip()).strip("_")
    return cleaned or "ring"


def _atomic_write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(json.dumps(obj), encoding="utf-8")
    os.replace(tmp, path)


def _read_json(path: Path, default: Any) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _short_ex_name(name: str) -> str:
    raw = str(name or "").strip()
    if not raw:
        return "Lift"
    for pat, label in _SHORT_EX_OVERRIDES:
        if pat.search(raw):
            return label
    cleaned = re.sub(r"\b(barbell|smith machine|dumbbell|cable|machine|standing|seated)\b", "", raw, flags=re.I)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:20] if cleaned else raw[:20]


def _fmt_clock(ms: int) -> str:
    return datetime.fromtimestamp(float(ms) / 1000.0).strftime("%I:%M:%S %p").lstrip("0")


def _load_gemini_key() -> str:
    env_key = str(os.environ.get("GEMINI_API_KEY") or "").strip()
    if env_key:
        return env_key
    if _TTS_SECRETS_PATH.is_file():
        try:
            doc = json.loads(_TTS_SECRETS_PATH.read_text(encoding="utf-8"))
            if isinstance(doc, dict):
                return str(doc.get("geminiKey") or "").strip()
        except Exception:
            return ""
    return ""


def _parse_claimed_spans(raw: Any) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    if not raw:
        return out
    for item in raw:
        s = e = None
        if isinstance(item, dict):
            s = item.get("startMs")
            e = item.get("endMs")
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            s, e = item[0], item[1]
        if s is None or e is None:
            continue
        try:
            si, ei = int(s), int(e)
        except (TypeError, ValueError):
            continue
        if ei > si:
            out.append((si, ei))
    return out


def subtract_claimed_spans(
    windows: Sequence[tuple[int, int]],
    claimed_spans: Sequence[tuple[int, int]],
    *,
    pad_ms: int = 2000,
    min_gap_ms: int = 5000,
) -> list[tuple[int, int]]:
    """Merge `windows`, subtract `[c_start - pad_ms, c_end + pad_ms]`, keep gaps `>= min_gap_ms`."""
    valid_w = sorted((int(s), int(e)) for s, e in windows if int(e) > int(s))
    if not valid_w:
        return []
    merged_w: list[tuple[int, int]] = []
    for s, e in valid_w:
        if not merged_w or s > merged_w[-1][1]:
            merged_w.append((s, e))
        else:
            merged_w[-1] = (merged_w[-1][0], max(merged_w[-1][1], e))

    padded_c = sorted(
        (max(0, int(s) - int(pad_ms)), int(e) + int(pad_ms))
        for s, e in claimed_spans
        if int(e) > int(s)
    )
    if not padded_c:
        return [(s, e) for s, e in merged_w if (e - s) >= min_gap_ms]

    merged_c: list[tuple[int, int]] = []
    for s, e in padded_c:
        if not merged_c or s > merged_c[-1][1]:
            merged_c.append((s, e))
        else:
            merged_c[-1] = (merged_c[-1][0], max(merged_c[-1][1], e))

    gaps: list[tuple[int, int]] = []
    for ws, we in merged_w:
        cur = ws
        for cs, ce in merged_c:
            if ce <= cur:
                continue
            if cs >= we:
                break
            if cs > cur:
                if (cs - cur) >= min_gap_ms:
                    gaps.append((cur, cs))
            cur = max(cur, ce)
            if cur >= we:
                break
        if we > cur and (we - cur) >= min_gap_ms:
            gaps.append((cur, we))
    return gaps


def _overlap_ratio(s1: int, e1: int, s2: int, e2: int) -> float:
    d1 = max(1, e1 - s1)
    d2 = max(1, e2 - s2)
    ov = min(e1, e2) - max(s1, s2)
    if ov <= 0:
        return 0.0
    return ov / float(min(d1, d2))


def _load_strip_labels(service: Any, session_id: str) -> dict[str, dict[str, Any]]:
    clean_sid = _safe_slug(session_id)
    p = Path(service.tapes_root) / clean_sid / "strip_labels_v2.json"
    with _CACHE_LOCK:
        raw = _read_json(p, {})
    return raw if isinstance(raw, dict) else {}


def _save_strip_labels(service: Any, session_id: str, labels: dict[str, dict[str, Any]]) -> None:
    clean_sid = _safe_slug(session_id)
    p = Path(service.tapes_root) / clean_sid / "strip_labels_v2.json"
    with _CACHE_LOCK:
        if len(labels) > 96:
            keys = sorted(labels.keys(), key=lambda k: str(labels[k].get("ts") or ""))
            for k in keys[: len(labels) - 96]:
                labels.pop(k, None)
        _atomic_write_json(p, labels)


def _load_tiebreak_cache(service: Any, session_id: str) -> dict[str, dict[str, Any]]:
    clean_sid = _safe_slug(session_id)
    p = Path(service.tapes_root) / clean_sid / "tiebreak_v1.json"
    with _CACHE_LOCK:
        raw = _read_json(p, {})
    return raw if isinstance(raw, dict) else {}


def _save_tiebreak_cache(service: Any, session_id: str, cache: dict[str, dict[str, Any]]) -> None:
    clean_sid = _safe_slug(session_id)
    p = Path(service.tapes_root) / clean_sid / "tiebreak_v1.json"
    with _CACHE_LOCK:
        if len(cache) > 96:
            keys = sorted(cache.keys(), key=lambda k: str(cache[k].get("ts") or ""))
            for k in keys[: len(cache) - 96]:
                cache.pop(k, None)
        _atomic_write_json(p, cache)


def _lookup_strip_label(
    labels: dict[str, dict[str, Any]],
    camera: str,
    start_ms: int,
    end_ms: int,
) -> dict[str, Any] | None:
    cam_l = camera.strip().lower()
    exact_key = f"{camera}|{int(start_ms)}|{int(end_ms)}"
    if isinstance(labels.get(exact_key), dict):
        return labels[exact_key]
    best_lbl: dict[str, Any] | None = None
    best_ov = 0.0
    for k, val in labels.items():
        if not isinstance(val, dict):
            continue
        lbl_cam = str(val.get("camera") or k.split("|", 1)[0]).strip().lower()
        if lbl_cam != cam_l:
            continue
        ls = int(val.get("startMs") or 0)
        le = int(val.get("endMs") or 0)
        if le <= ls:
            continue
        ov = _overlap_ratio(start_ms, end_ms, ls, le)
        if ov >= 0.70 and ov > best_ov:
            best_ov = ov
            best_lbl = val
    return best_lbl


def _posture_compatibility(posture: str, ex_id: str, ex_name: str) -> int:
    """Return +10 when posture agrees with exercise, -15 on strong contradiction, else 0."""
    pos = (posture or "").strip().lower()
    hay = f"{ex_id} {ex_name}".lower()
    if not pos or not hay.strip():
        return 0
    is_press_bench = any(w in hay for w in ("bench", "incline press", "incline-press", "chest-fly", "chest fly", "lying-leg-curl", "lying leg curl"))
    is_pullup = any(w in hay for w in ("pull-up", "pull up", "pullup", "chin-up", "chin up", "hanging-leg"))
    is_standing_hinge = any(w in hay for w in ("squat", "deadlift", "rdl", "romanian", "row", "calf", "ohp", "overhead-press", "overhead press", "lateral", "curl", "pushdown", "face-pull", "shrug"))
    is_seated = any(w in hay for w in ("pulldown", "seated", "chest-fly", "leg-extension", "leg extension", "cable-crunch", "crunch"))
    if pos in ("supine", "bench", "horizontal"):
        if is_press_bench:
            return 10
        if is_pullup or ("deadlift" in hay) or ("squat" in hay):
            return -15
    if pos in ("hanging", "pullup", "overhead"):
        if is_pullup:
            return 10
        if is_press_bench:
            return -15
    if pos in ("standing", "hinge", "upright"):
        if is_standing_hinge:
            return 10
        if "bench" in hay or "incline-press" in hay:
            return -15
    if pos == "seated" and is_seated:
        return 10
    if pos == "hold" and any(w in hay for w in ("hold", "iso", "isometric", "plank", "hang")):
        return 10
    return 0


def score_candidate(
    cand: dict[str, Any],
    *,
    ex_id: str | None = None,
    ex_name: str | None = None,
    target_reps: float | None = None,
    target_weight_lb: float | None = None,
) -> int:
    """Deterministic 0..100 match score combining AI strip label, rep count, weight & posture."""
    score = 0
    ai_done = bool(cand.get("aiIdentified"))
    if ai_done:
        cand_ex_id = str(cand.get("exId") or "").strip().lower()
        tgt_ex_id = str(ex_id or "").strip().lower()
        if tgt_ex_id and cand_ex_id == tgt_ex_id:
            score += 45
        elif ex_name and str(cand.get("exName") or "").strip().lower() == str(ex_name).strip().lower():
            score += 40
        if not cand.get("isWarmup"):
            score += 15
        est_w = cand.get("weightLb")
        if est_w is not None and target_weight_lb is not None and float(target_weight_lb) > 0:
            if abs(float(est_w) - float(target_weight_lb)) <= 15.0:
                score += 15
            elif abs(float(est_w) - float(target_weight_lb)) <= 30.0:
                score += 5

    reps = cand.get("repCount")
    if reps is not None and target_reps is not None and float(target_reps) > 0:
        diff = abs(float(reps) - float(target_reps))
        if diff <= 1.0:
            score += 25
        elif diff <= 3.0:
            score += 15
        elif diff <= 5.0:
            score += 5

    score += _posture_compatibility(str(cand.get("posture") or ""), str(ex_id or ""), str(ex_name or ""))
    return max(0, min(100, int(round(score))))


def format_candidate_note(cand: dict[str, Any]) -> str:
    """Build concise, human-readable label for a linker candidate pill."""
    dur = max(1, int(round(float(cand.get("durationSec") or 0))))
    reps = cand.get("repCount")
    if cand.get("aiIdentified") and cand.get("exName"):
        short = _short_ex_name(str(cand["exName"]))
        prefix = "Warm-up · " if cand.get("isWarmup") else ""
        parts = [f"{prefix}{short}"]
        est_w = cand.get("weightLb")
        if est_w is not None and float(est_w) > 0:
            w_int = int(round(float(est_w)))
            if reps is not None and float(reps) >= 1.5:
                parts.append(f"{w_int} lb × {int(round(float(reps)))}")
            else:
                parts.append(f"{w_int} lb")
        elif reps is not None and float(reps) >= 1.5:
            parts.append(f"~{int(round(float(reps)))} reps")
        return " · ".join(parts)

    if cand.get("source") == "pose_hold":
        return f"Hold · {dur}s"

    posture = str(cand.get("posture") or "").strip().lower()
    if reps is not None and float(reps) >= 1.5:
        r_txt = f"~{int(round(float(reps)))} reps"
        return f"{r_txt} · {posture}" if posture and posture != "unknown" else r_txt
    if cand.get("source") == "equipment":
        return f"Machine · {dur}s"
    return f"Lift · {dur}s"


def detect_stationary_holds_from_pose(
    pose_frames: Sequence[Any],
    *,
    min_hold_sec: float = 12.0,
    min_presence_frac: float = 0.75,
    max_center_drift: float = 0.14,
) -> list[dict[str, Any]]:
    """Find continuous stationary person spans for timed/isometric holds (rejects walking across room)."""
    if len(pose_frames) < 4:
        return []
    blocks: list[dict[str, Any]] = []
    n = len(pose_frames)
    i = 0
    while i < n:
        pf = pose_frames[i]
        if not bool(getattr(pf, "present", False)):
            i += 1
            continue
        start_i = i
        j = i
        present = 0
        xs: list[float] = []
        ys: list[float] = []
        gap_run = 0
        while j < n:
            cur = pose_frames[j]
            if bool(getattr(cur, "present", False)):
                present += 1
                gap_run = 0
                cx = float(getattr(cur, "cx", 0.0) or 0.0)
                cy = float(getattr(cur, "cy", 0.0) or 0.0)
                if cx > 0.0 or cy > 0.0:
                    xs.append(cx)
                    ys.append(cy)
            else:
                gap_run += 1
                if gap_run > 3:
                    break
            j += 1
        end_i = j - 1 - gap_run
        i = max(j, i + 1)
        if end_i <= start_i:
            continue
        t0 = float(pose_frames[start_i].t)
        t1 = float(pose_frames[end_i].t)
        dur = t1 - t0
        span_len = max(1, end_i - start_i + 1)
        if dur < min_hold_sec or (present / float(span_len)) < min_presence_frac:
            continue
        if len(xs) >= 3 and len(ys) >= 3:
            drift = max(
                float(np.percentile(xs, 90) - np.percentile(xs, 10)),
                float(np.percentile(ys, 90) - np.percentile(ys, 10)),
            )
            if drift > max_center_drift:
                continue
        blocks.append({
            "startSec": max(0.0, t0 - 0.5),
            "endSec": t1 + 0.5,
            "posture": "hold",
            "repCount": None,
            "source": "pose_hold",
            "peakScore": 0.8,
        })
    return blocks


def _tile_gaps(
    gaps: Sequence[tuple[int, int]],
    *,
    chunk_ms: int = 120_000,
    overlap_ms: int = 15_000,
) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    step_ms = max(15_000, chunk_ms - overlap_ms)
    for gs, ge in gaps:
        if (ge - gs) <= chunk_ms:
            out.append((gs, ge))
            continue
        cur = gs
        while cur < ge:
            w1 = min(ge, cur + chunk_ms)
            w0 = max(gs, w1 - chunk_ms) if w1 == ge else cur
            out.append((w0, w1))
            if w1 >= ge:
                break
            cur += step_ms
    return out


def _order_gaps(
    gaps: Sequence[tuple[int, int]],
    *,
    window_start_ms: int | None = None,
    window_end_ms: int | None = None,
    around_ms: int | None = None,
    max_start_ms: int | None = None,
) -> list[tuple[int, int]]:
    pad = 180_000

    def _key(g: tuple[int, int]) -> tuple[int, int, int, int]:
        gs, ge = g
        after = 1 if (max_start_ms is not None and gs > int(max_start_ms)) else 0
        in_win = 0
        if window_start_ms is not None and window_end_ms is not None and window_end_ms > window_start_ms:
            in_win = 0 if (ge >= (window_start_ms - pad) and gs <= (window_end_ms + pad)) else 1
        elif around_ms is not None:
            in_win = 0 if (gs - pad <= around_ms <= ge + pad) else 1
        if around_ms is not None:
            dist = 0 if (gs <= around_ms <= ge) else min(abs(around_ms - gs), abs(around_ms - ge))
            return (after, in_win, dist, -ge)
        # Newest-first when no anchor is given (missing sets are usually recent)
        return (after, in_win, -ge, -gs)

    return sorted(gaps, key=_key)


def _compute_crop_out_dims(cam_cfg: Any, max_dim: int = 416) -> tuple[int, int]:
    """Compute even `(out_w, out_h)` preserving cropped/rotated aspect ratio (portrait stays portrait)."""
    ref_w, ref_h = 1920.0, 1080.0
    crop = getattr(cam_cfg, "crop", None)
    if isinstance(crop, (list, tuple)) and len(crop) == 4:
        cw = max(0.05, float(crop[2])) * ref_w
        ch = max(0.05, float(crop[3])) * ref_h
    else:
        cw, ch = ref_w, ref_h
    rot = int(getattr(cam_cfg, "rotate", 0) or 0) % 360
    if rot in (90, 270):
        cw, ch = ch, cw
    scale = float(max_dim) / max(cw, ch)
    out_w = max(64, int(round(cw * scale / 2.0)) * 2)
    out_h = max(64, int(round(ch * scale / 2.0)) * 2)
    return out_w, out_h


def _decode_gap_frames_fast(
    service: Any,
    cam_cfg: Any,
    segs: Sequence[Any],
    start_ms: int,
    end_ms: int,
    *,
    sample_hz: float = 2.0,
    max_dim: int = 416,
) -> list[tuple[int, np.ndarray]]:
    """Fast FFmpeg NVDEC raw-BGR pipe decoder (CPU fallback -> OpenCV fallback for fake test segs)."""
    from armory_cam_server import apply_frame_transform, build_ffmpeg_vf

    win_segs = [s for s in segs if int(s.end_ms) >= start_ms - 2000 and int(s.start_ms) <= end_ms + 2000]
    if not win_segs:
        return []
    ff = getattr(service, "ffmpeg_bin", None) or r"C:\Users\davef\Tools\ffmpeg\bin\ffmpeg.exe"
    if Path(ff).is_file() or ff == "ffmpeg":
        out_w, out_h = _compute_crop_out_dims(cam_cfg, max_dim=max_dim)
        ss_sec = max(0.0, (start_ms - int(win_segs[0].start_ms)) / 1000.0)
        dur_sec = max(1.0, (end_ms - start_ms) / 1000.0)
        vf_cam = build_ffmpeg_vf(
            getattr(cam_cfg, "crop", None),
            int(getattr(cam_cfg, "rotate", 0) or 0),
            tilt=float(getattr(cam_cfg, "tilt", 0.0) or 0.0),
            defish=False,
            pre_fps=sample_hz,
            max_out_w=out_w,
        )
        vf = f"{vf_cam},scale={out_w}:{out_h}" if vf_cam else f"fps={sample_hz:g},scale={out_w}:{out_h}"
        concat_p = Path(service.previews_root) / f".ll_pipe_{uuid.uuid4().hex[:8]}.txt"
        try:
            concat_p.parent.mkdir(parents=True, exist_ok=True)
            lines = [
                f"file '{s.path.resolve().as_posix().replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'"
                for s in win_segs
            ]
            concat_p.write_text("\n".join(lines) + "\n", encoding="utf-8")
            fbytes = out_w * out_h * 3
            step_ms = 1000.0 / max(0.5, float(sample_hz))
            for use_cuda in (True, False):
                cmd = [ff, "-hide_banner", "-loglevel", "error"]
                if use_cuda:
                    cmd += ["-hwaccel", "cuda"]
                cmd += [
                    "-f", "concat", "-safe", "0", "-i", str(concat_p),
                    "-ss", f"{ss_sec:.3f}", "-t", f"{dur_sec:.3f}",
                    "-vf", vf,
                    "-an", "-f", "rawvideo", "-pix_fmt", "bgr24", "pipe:1",
                ]
                try:
                    proc = subprocess.run(cmd, capture_output=True, timeout=25)
                except (OSError, subprocess.TimeoutExpired):
                    continue
                if proc.returncode == 0 and len(proc.stdout) >= fbytes:
                    n = len(proc.stdout) // fbytes
                    arr = np.frombuffer(proc.stdout[: n * fbytes], dtype=np.uint8).reshape((n, out_h, out_w, 3)).copy()
                    return [(int(start_ms + round(i * step_ms)), arr[i]) for i in range(n)]
        finally:
            concat_p.unlink(missing_ok=True)

    return ld.decode_tape_window_frames(
        win_segs,
        cam_cfg,
        start_ms,
        end_ms,
        sample_hz=sample_hz,
        use_defish=False,
        transform_fn=apply_frame_transform,
    )


def _merge_detected_blocks(blocks: Sequence[dict[str, Any]], gap_ms: int = 2500) -> list[dict[str, Any]]:
    ordered = sorted(blocks, key=lambda b: int(b["startMs"]))
    merged: list[dict[str, Any]] = []
    for item in ordered:
        s_ms = int(item["startMs"])
        e_ms = int(item["endMs"])
        if not merged or s_ms > int(merged[-1]["endMs"]) + gap_ms or item.get("source") != merged[-1].get("source"):
            merged.append(dict(item))
            continue
        prev = merged[-1]
        u_s = min(int(prev["startMs"]), s_ms)
        u_e = max(int(prev["endMs"]), e_ms)
        p_r = float(prev["repCount"]) if prev.get("repCount") is not None else -1.0
        c_r = float(item["repCount"]) if item.get("repCount") is not None else -1.0
        best_r = item.get("repCount") if c_r > p_r else prev.get("repCount")
        prev.update({
            "startMs": u_s,
            "endMs": u_e,
            "durationSec": max(1, int(round((u_e - u_s) / 1000.0))),
            "repCount": best_r,
            "peakScore": max(float(prev.get("peakScore") or 0.0), float(item.get("peakScore") or 0.0)),
        })
    return merged


def _detect_machine_fallback_in_gap(
    service: Any,
    cam_cfg: Any,
    session_id: str,
    station: str,
    gap_start_ms: int,
    gap_end_ms: int,
) -> list[dict[str, Any]]:
    """Run `bar_tracker` fallback when pose finds 0 blocks (machines + blind 1–2 rep Rack/Smith singles)."""
    clean_sid = _safe_slug(session_id)
    scan_tmp = Path(service.previews_root) / f".ll_mach_{clean_sid[:14]}_{uuid.uuid4().hex[:8]}.mp4"
    is_bar_st = station in ("rack_barbell", "smith_bar")
    try:
        scan_tmp.parent.mkdir(parents=True, exist_ok=True)
        if not service._encode_smart_scan_clip(cam_cfg, session_id, gap_start_ms, gap_end_ms, scan_tmp, scan_fps=25.0):
            return []
        found = bt.detect_station_sets_for_video(
            scan_tmp,
            station,
            min_reps=(1.0 if is_bar_st else 2.5),
            use_nvdec=True,
        )
    except Exception:
        return []
    finally:
        scan_tmp.unlink(missing_ok=True)

    out: list[dict[str, Any]] = []
    for item in found or []:
        s_ms = gap_start_ms + int(round(float(item.get("startSec") or 0.0) * 1000.0))
        e_ms = gap_start_ms + int(round(float(item.get("endSec") or 0.0) * 1000.0))
        dur = (e_ms - s_ms) / 1000.0
        reps = item.get("repCount")
        if dur < (4.0 if is_bar_st else 5.0):
            continue
        if reps is not None and float(reps) < (1.0 if is_bar_st else 1.5):
            continue
        out.append({
            "id": f"{_safe_slug(cam_cfg.name)}_{s_ms}",
            "camera": cam_cfg.name,
            "startMs": s_ms,
            "endMs": e_ms,
            "durationSec": max(1, int(round(dur))),
            "source": "equipment",
            "station": station,
            "posture": "standing" if is_bar_st else "seated",
            "repCount": reps,
            "peakScore": 0.65,
            "peakEnergy": 25.0,
        })
    return out


def detect_unclaimed_lifts_on_tape(
    service: Any,
    session_id: str,
    camera_name: str,
    *,
    claimed_spans: Sequence[Any] | None = None,
    equip: str | None = None,
    ex_id: str | None = None,
    ex_name: str | None = None,
    ex_type: str = "weight",
    target_reps: float | None = None,
    target_weight_lb: float | None = None,
    around_ms: int | None = None,
    window_start_ms: int | None = None,
    window_end_ms: int | None = None,
    max_start_ms: int | None = None,
    max_scan_sec: float = 14.0,
    attach_thumbs: bool = True,
) -> list[dict[str, Any]]:
    """Scan unclaimed session gaps with single-pass NVDEC+YOLO11n-Pose (+ hold / machine fallback) — NEVER raw motion."""
    from armory_cam_server import cluster_motion_bursts

    cam_cfg = service._find_camera(camera_name)
    canon = cam_cfg.name if cam_cfg else (camera_name or sc.get_default_camera()).strip()
    if cam_cfg is None or not session_id:
        return []

    try:
        segs, samples = ld._merge_motion_gap_coverage(service, canon, session_id)
    except Exception:
        segs = service._list_camera_segments(canon, session_id)
        samples = service.session_samples(session_id)
    if not segs or not samples:
        return []

    thresh = max(1.2, min(float(getattr(cam_cfg, "motion_threshold", 1.8) or 1.8), 2.0))
    raw_bursts = cluster_motion_bursts(
        samples,
        threshold=thresh,
        min_dur_ms=10_000,
        merge_gap_ms=4500,
        pad_before_ms=3000,
        pad_after_ms=2500,
        camera=canon,
        resolve_overlap=False,
    )
    windows = [(int(b["startMs"]), int(b["endMs"])) for b in raw_bursts if int(b["endMs"]) > int(b["startMs"])]
    parsed_claimed = _parse_claimed_spans(claimed_spans)
    unclaimed_gaps = subtract_claimed_spans(windows, parsed_claimed, pad_ms=2000, min_gap_ms=10_000)
    if not unclaimed_gaps:
        return []

    tiled = _tile_gaps(unclaimed_gaps, chunk_ms=90_000, overlap_ms=12_000)
    ordered_chunks = _order_gaps(
        tiled,
        window_start_ms=window_start_ms,
        window_end_ms=window_end_ms,
        around_ms=around_ms,
        max_start_ms=max_start_ms,
    )

    clean_sid = _safe_slug(session_id)
    ex_type_key = "time" if str(ex_type or "").strip().lower() == "time" else "lift"
    cache_path = Path(service.tapes_root) / clean_sid / "verified_lifts_v1.json"

    with _CACHE_LOCK:
        cache_doc = _read_json(cache_path, {})
        if not isinstance(cache_doc, dict):
            cache_doc = {}

    station = service._map_smart_station(canon, equip=equip, ex_name=ex_name)
    t0 = time.monotonic()
    found_all: list[dict[str, Any]] = []
    cache_dirty = False
    scanned_uncached = 0

    for c_s, c_e in ordered_chunks:
        rel_segs = [s for s in segs if int(s.end_ms) >= c_s and int(s.start_ms) <= c_e]
        if not rel_segs:
            continue
        mtime_sig = hashlib.sha1(
            "|".join(f"{s.path.name}:{s.end_ms}:{(s.path.stat().st_mtime_ns if s.path.exists() else 0)}" for s in rel_segs[-12:]).encode()
        ).hexdigest()[:10]
        chunk_key = f"{canon}|{ex_type_key}|{c_s}|{c_e}|{mtime_sig}"

        cached_chunk = cache_doc.get(chunk_key)
        if isinstance(cached_chunk, list):
            found_all.extend(dict(x) for x in cached_chunk)
            continue

        if scanned_uncached > 0 and (time.monotonic() - t0) > float(max_scan_sec):
            continue
        scanned_uncached += 1

        chunk_found: list[dict[str, Any]] = []
        if ex_type_key == "time":
            decoded = _decode_gap_frames_fast(service, cam_cfg, rel_segs, c_s, c_e, sample_hz=1.5, max_dim=416)
            if len(decoded) >= 6:
                t_base = decoded[0][0]
                frames_t = [((ms - t_base) / 1000.0, fr) for ms, fr in decoded]
                pose_frames = ld.extract_pose_frames(frames_t, imgsz=320, batch_size=32)
                holds = detect_stationary_holds_from_pose(pose_frames, min_hold_sec=12.0)
                for h in holds:
                    bs = t_base + int(round(float(h["startSec"]) * 1000.0))
                    be = t_base + int(round(float(h["endSec"]) * 1000.0))
                    dur_s = max(1, int(round((be - bs) / 1000.0)))
                    chunk_found.append({
                        "id": f"{_safe_slug(canon)}_{bs}",
                        "camera": canon,
                        "startMs": bs,
                        "endMs": be,
                        "durationSec": dur_s,
                        "source": "pose_hold",
                        "posture": "hold",
                        "repCount": None,
                        "peakScore": float(h.get("peakScore") or 0.8),
                        "peakEnergy": 12.0,
                    })
        else:
            # Single-pass NVDEC + 2.0 Hz / 320px YOLO discovery (no redundant Pass-2 video decode!)
            decoded = _decode_gap_frames_fast(service, cam_cfg, rel_segs, c_s, c_e, sample_hz=2.0, max_dim=416)
            if len(decoded) >= 6:
                t_base = decoded[0][0]
                frames_t = [((ms - t_base) / 1000.0, fr) for ms, fr in decoded]
                pose_frames = ld.extract_pose_frames(frames_t, imgsz=320, batch_size=32)
                grays = ld._prep_gray_frames(frames_t)
                blks = ld.detect_lift_blocks_from_pose(
                    pose_frames,
                    clip_dur_sec=(decoded[-1][0] - t_base) / 1000.0 + 0.5,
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
                    dur_s = (be - bs) / 1000.0
                    if dur_s < 6.0:
                        continue
                    chunk_found.append({
                        "id": f"{_safe_slug(canon)}_{bs}",
                        "camera": canon,
                        "startMs": bs,
                        "endMs": be,
                        "durationSec": max(1, int(round(dur_s))),
                        "source": "pose_lift",
                        "posture": str(blk.get("posture") or ""),
                        "channel": str(blk.get("channel") or ""),
                        "repCount": round(float(reps), 1),
                        "peakScore": round(pk, 3),
                        "peakEnergy": 30.0,
                    })

            if not chunk_found and station in ("chest_fly_cam", "leg_machine", "rack_barbell", "smith_bar"):
                chunk_found = _detect_machine_fallback_in_gap(service, cam_cfg, session_id, station, c_s, c_e)

        found_all.extend(chunk_found)
        cache_doc[chunk_key] = chunk_found
        cache_dirty = True

    if cache_dirty:
        with _CACHE_LOCK:
            existing = _read_json(cache_path, {})
            if isinstance(existing, dict):
                existing.update(cache_doc)
                cache_doc = existing
            if len(cache_doc) > 128:
                oldest = list(cache_doc.keys())[: len(cache_doc) - 128]
                for k_old in oldest:
                    cache_doc.pop(k_old, None)
            try:
                _atomic_write_json(cache_path, cache_doc)
            except OSError:
                pass

    blocks = _merge_detected_blocks(found_all, gap_ms=2500)

    # Overlay cached 5-frame AI strip labels & drop confirmed non-lifts / buddy sets
    strip_labels = _load_strip_labels(service, session_id)
    results: list[dict[str, Any]] = []
    for raw_b in blocks:
        item = dict(raw_b)
        s_ms = int(item["startMs"])
        e_ms = int(item["endMs"])
        lbl = _lookup_strip_label(strip_labels, canon, s_ms, e_ms)
        if lbl is not None:
            if lbl.get("isLift") is False or lbl.get("isOwner") is False:
                continue
            item["aiIdentified"] = True
            item["isOwner"] = lbl.get("isOwner", True)
            item["exId"] = str(lbl.get("exId") or "")
            item["exName"] = str(lbl.get("exName") or "")
            if lbl.get("estimatedWeightLb") is not None:
                item["weightLb"] = lbl.get("estimatedWeightLb")
            if lbl.get("confidence") is not None:
                item["aiConfidence"] = float(lbl["confidence"])
            if lbl.get("reason"):
                item["aiReason"] = str(lbl["reason"])
        item["matchScore"] = score_candidate(
            item,
            ex_id=ex_id,
            ex_name=ex_name,
            target_reps=target_reps,
            target_weight_lb=target_weight_lb,
        )
        item["afterCheck"] = bool(max_start_ms is not None and int(item["startMs"]) > int(max_start_ms))
        item["note"] = format_candidate_note(item)
        results.append(item)

    results.sort(key=lambda b: int(b["startMs"]))
    if attach_thumbs and results:
        try:
            results = service._attach_burst_thumbs(session_id, results)
        except Exception:
            for item in results:
                if not item.get("thumb"):
                    mid = (int(item["startMs"]) + int(item["endMs"])) // 2
                    try:
                        item["thumb"] = service._thumb_near_ms(canon, session_id, mid)
                    except Exception:
                        pass
    return results


def _build_5frame_strip_jpeg(
    service: Any,
    session_id: str,
    camera: str,
    start_ms: int,
    end_ms: int,
) -> bytes | None:
    """Assemble a clean 5-frame horizontal JPEG strip directly from tape frames (zero video encode)."""
    dur = max(1000, int(end_ms) - int(start_ms))
    tiles: list[np.ndarray] = []
    for frac in SAMPLE_FRACS:
        t_ms = int(start_ms + dur * frac)
        jpg = service.get_tape_frame_jpeg(camera, session_id, t_ms, max_w=420)
        if not jpg:
            continue
        arr = np.frombuffer(jpg, dtype=np.uint8)
        frm = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if frm is None or frm.size == 0:
            continue
        h, w = frm.shape[:2]
        scale = TILE_HEIGHT / float(max(1, h))
        tile = cv2.resize(frm, (max(1, int(round(w * scale))), TILE_HEIGHT), interpolation=cv2.INTER_AREA)
        stamp = _fmt_clock(t_ms)
        cv2.rectangle(tile, (4, 4), (104, 24), (12, 16, 24), -1)
        cv2.putText(tile, stamp, (8, 19), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (240, 244, 250), 1, cv2.LINE_AA)
        tiles.append(tile)
    if len(tiles) < 2:
        return None
    sep = np.full((TILE_HEIGHT, DIVIDER_PX, 3), 24, dtype=np.uint8)
    parts: list[np.ndarray] = []
    for i, tile in enumerate(tiles):
        if i > 0:
            parts.append(sep)
        parts.append(tile)
    strip = np.hstack(parts)
    ok, buf = cv2.imencode(".jpg", strip, [int(cv2.IMWRITE_JPEG_QUALITY), 84])
    return buf.tobytes() if ok else None


def _load_owner_ref_jpegs(
    service: Any,
    session_id: str,
    camera: str,
    session_ref_spans: Sequence[dict[str, Any]] | None = None,
) -> tuple[bytes | None, bytes | None]:
    """Return (permanent_4angle_sheet_jpg, today_session_outfit_jpg) for owner identity verification."""
    perm_jpg: bytes | None = None
    sheet_path = Path(service.root) / "owner_profile" / "owner_reference_sheet.jpg"
    if sheet_path.is_file():
        try:
            raw = sheet_path.read_bytes()
            if len(raw) > 1024:
                perm_jpg = raw
        except OSError:
            perm_jpg = None

    sess_jpg: bytes | None = None
    if session_ref_spans:
        cam_low = str(camera or "").strip().lower()
        same_cam = [
            sp for sp in session_ref_spans
            if isinstance(sp, dict)
            and str(sp.get("camera") or "").strip().lower() == cam_low
            and isinstance(sp.get("startMs"), (int, float))
            and isinstance(sp.get("endMs"), (int, float))
            and int(sp["endMs"]) > int(sp["startMs"])
        ]
        other_cam = [
            sp for sp in session_ref_spans
            if isinstance(sp, dict)
            and isinstance(sp.get("startMs"), (int, float))
            and isinstance(sp.get("endMs"), (int, float))
            and int(sp["endMs"]) > int(sp["startMs"])
        ]
        pick_pool = same_cam or other_cam
        for sp in reversed(pick_pool):
            sp_cam = str(sp.get("camera") or camera or sc.get_default_camera())
            ss, se = int(sp["startMs"]), int(sp["endMs"])
            t_mid = int(ss + (se - ss) * 0.45)
            try:
                raw_f = service.get_tape_frame_jpeg(sp_cam, session_id, t_mid, max_w=540)
            except Exception:
                raw_f = None
            if not raw_f:
                continue
            arr = np.frombuffer(raw_f, dtype=np.uint8)
            frm = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            if frm is None or frm.size == 0:
                continue
            banner_h = 28
            banner = np.full((banner_h, frm.shape[1], 3), (18, 42, 24), dtype=np.uint8)
            cv2.putText(
                banner,
                "OWNER (DAVE) TODAY - CONFIRMED SET",
                (10, 19),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.52,
                (235, 255, 240),
                1,
                cv2.LINE_AA,
            )
            stamped = np.vstack([banner, frm])
            ok, buf = cv2.imencode(".jpg", stamped, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
            if ok:
                sess_jpg = buf.tobytes()
                break
    return (perm_jpg, sess_jpg)


def _build_strip_prompt(
    workout_exercises: Sequence[dict[str, Any]],
    duration_sec: float,
    posture: str = "",
    *,
    has_perm_ref: bool = False,
    has_session_ref: bool = False,
) -> str:
    lines: list[str] = []
    if has_perm_ref or has_session_ref:
        ref_desc: list[str] = []
        idx = 1
        if has_perm_ref:
            ref_desc.append(f"Image {idx} = permanent 4-angle reference sheet of the workout owner (Dave).")
            idx += 1
        if has_session_ref:
            ref_desc.append(f"Image {idx} = confirmed frame of Dave from TODAY'S workout (use this for today's outfit/build).")
            idx += 1
        ref_desc.append(f"Image {idx} = the candidate 5-frame horizontal contact strip to evaluate.")
        lines.extend(ref_desc)
        lines.append("")
    lines.append("Today's workout exercises (choose exact `ex_id` and `ex_name` if it matches):")
    for ex in workout_exercises or []:
        eid = str(ex.get("exId") or ex.get("id") or "").strip()
        ename = str(ex.get("exName") or ex.get("name") or eid).strip()
        if not eid:
            continue
        eq = str(ex.get("equip") or "").strip()
        sets_txt = str(ex.get("workingSummary") or "").strip()
        extra = f" [{eq}]" if eq else ""
        if sets_txt:
            extra += f" — logged sets: {sets_txt}"
        lines.append(f"- {eid}: {ename}{extra}")
    lines.append("- other: Other resistance lift not in today's list")
    lines.append("- non_lift: Not a lift (walking, resting, loading plates, adjusting bench)")
    meta = f"Clip duration: {duration_sec:.1f}s"
    if posture:
        meta += f" | Local posture: {posture}"
    lines.append("")
    lines.append(meta)
    lines.append("Identify whether this is a real lift, whether the active lifter is Dave (`is_owner`), which exercise it is, and estimate weight in lb if clearly readable.")
    return "\n".join(lines)


def identify_candidates_5frame_strip(
    service: Any,
    session_id: str,
    camera_name: str,
    candidates: Sequence[dict[str, Any]],
    *,
    workout_exercises: Sequence[dict[str, Any]],
    target_set: dict[str, Any] | None = None,
    session_ref_spans: Sequence[dict[str, Any]] | None = None,
    caller: str = "linker_strip",
    client_override: Any = None,
) -> dict[str, Any]:
    """Label unclaimed verified lifts with a 5-frame JPEG strip + Dave owner refs via `gemini-flash-latest` (cached)."""
    canon = (service._find_camera(camera_name).name if service._find_camera(camera_name) else camera_name) or sc.get_default_camera()
    labels = _load_strip_labels(service, session_id)
    results: list[dict[str, Any]] = []
    to_call: list[dict[str, Any]] = []

    for c in list(candidates or [])[:MAX_IDENTIFY_CANDIDATES]:
        s_ms = int(c.get("startMs") or 0)
        e_ms = int(c.get("endMs") or 0)
        if e_ms <= s_ms:
            continue
        cached = _lookup_strip_label(labels, canon, s_ms, e_ms)
        if cached is not None:
            results.append(dict(cached))
        else:
            to_call.append(dict(c))

    if not to_call:
        return {"ok": True, "quotaPaused": False, "results": results}

    api_key = "" if client_override is not None else _load_gemini_key()
    if client_override is None and not api_key:
        return {
            "ok": False,
            "quotaPaused": False,
            "error": "Gemini API key not configured",
            "results": results,
        }

    client = client_override
    types_mod: Any = None
    if client is None:
        from google import genai  # type: ignore
        from google.genai import types as types_mod  # type: ignore

        client = genai.Client(api_key=api_key)
    else:
        try:
            from google.genai import types as types_mod  # type: ignore
        except Exception:
            types_mod = None

    perm_ref_jpg, sess_ref_jpg = _load_owner_ref_jpegs(service, session_id, canon, session_ref_spans)
    quota_paused = False
    daily_cap_hit = False
    dirty = False
    err_msg = ""

    for c in to_call:
        usage_now = summarize_gemini_usage(Path(service.root))
        if usage_now["todayUsd"] >= usage_now["dailyCapUsd"]:
            quota_paused = True
            daily_cap_hit = True
            err_msg = (
                f"Daily Gemini spend cap reached (${usage_now['todayUsd']:.2f}/${usage_now['dailyCapUsd']:.2f})"
                " — showing local verified lifts"
            )
            break
        s_ms = int(c["startMs"])
        e_ms = int(c["endMs"])
        dur_s = max(1.0, (e_ms - s_ms) / 1000.0)
        strip_jpg = _build_5frame_strip_jpeg(service, session_id, canon, s_ms, e_ms)
        if not strip_jpg:
            continue

        prompt = _build_strip_prompt(
            workout_exercises,
            dur_s,
            posture=str(c.get("posture") or ""),
            has_perm_ref=perm_ref_jpg is not None,
            has_session_ref=sess_ref_jpg is not None,
        )
        try:
            if types_mod is not None:
                cfg_kw: dict[str, Any] = {
                    "system_instruction": _STRIP_SYSTEM,
                    "temperature": 0.0,
                    "response_mime_type": "application/json",
                    "response_schema": _STRIP_SCHEMA,
                }
                if hasattr(types_mod, "ThinkingConfig") and hasattr(types_mod, "ThinkingLevel"):
                    cfg_kw["thinking_config"] = types_mod.ThinkingConfig(thinking_level=types_mod.ThinkingLevel.LOW)
                contents: list[Any] = []
                if perm_ref_jpg is not None:
                    contents.append(types_mod.Part.from_bytes(data=perm_ref_jpg, mime_type="image/jpeg"))
                if sess_ref_jpg is not None:
                    contents.append(types_mod.Part.from_bytes(data=sess_ref_jpg, mime_type="image/jpeg"))
                contents.append(types_mod.Part.from_bytes(data=strip_jpg, mime_type="image/jpeg"))
                contents.append(prompt)
                cfg = types_mod.GenerateContentConfig(**cfg_kw)
                resp = client.models.generate_content(model=STRIP_MODEL, contents=contents, config=cfg)
            else:
                raw_contents: list[Any] = []
                if perm_ref_jpg is not None:
                    raw_contents.append(perm_ref_jpg)
                if sess_ref_jpg is not None:
                    raw_contents.append(sess_ref_jpg)
                raw_contents.extend([strip_jpg, prompt])
                resp = client.models.generate_content(model=STRIP_MODEL, contents=raw_contents)

            try:
                usage_meta = lp._extract_usage(resp)
                record_gemini_usage(Path(service.root), caller=caller, model=STRIP_MODEL, usage=usage_meta)
            except Exception:
                pass

            data = json.loads(str(getattr(resp, "text", "") or "{}").strip())
            is_lift = bool(data.get("is_lift", True))
            is_owner = bool(data.get("is_owner", True))
            ex_id_val = str(data.get("ex_id") or "").strip()
            if ex_id_val == "non_lift":
                is_lift = False
            est_w_raw = data.get("estimated_weight_lb")
            est_w = float(est_w_raw) if isinstance(est_w_raw, (int, float)) and float(est_w_raw) > 0 else None
            entry: dict[str, Any] = {
                "camera": canon,
                "startMs": s_ms,
                "endMs": e_ms,
                "isLift": is_lift,
                "isOwner": is_owner,
                "exId": ex_id_val,
                "exName": str(data.get("ex_name") or "").strip(),
                "estimatedWeightLb": round(est_w, 1) if est_w is not None else None,
                "confidence": round(float(data.get("confidence") or 0.0), 2),
                "reason": str(data.get("reason") or "")[:120],
                "aiIdentified": True,
                "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }
            if target_set:
                entry["matchScore"] = score_candidate(
                    {**c, **entry, "weightLb": entry["estimatedWeightLb"]},
                    ex_id=target_set.get("exId"),
                    ex_name=target_set.get("exName"),
                    target_reps=target_set.get("reps"),
                    target_weight_lb=target_set.get("weightLb"),
                )
            key = f"{canon}|{s_ms}|{e_ms}"
            labels[key] = entry
            results.append(entry)
            dirty = True
        except Exception as exc:
            if lp.is_spend_cap_error(exc):
                quota_paused = True
                err_msg = "Gemini API spend cap reached — showing local verified lifts"
                break
            err_msg = str(exc)[:200]

    if dirty:
        try:
            _save_strip_labels(service, session_id, labels)
        except OSError:
            pass

    if quota_paused:
        return {"ok": False, "quotaPaused": True, "dailyCapHit": daily_cap_hit, "error": err_msg, "results": results}
    if err_msg and len(results) == 0:
        return {"ok": False, "quotaPaused": False, "dailyCapHit": False, "error": err_msg, "results": results}
    return {"ok": True, "quotaPaused": False, "dailyCapHit": False, "results": results}


def _enqueue_and_notify(service: Any, entries: list[dict[str, Any]]) -> int:
    if not entries:
        return 0
    bm.enqueue_phone_attachments(Path(service.root), entries)
    if hasattr(service, "notify_pending_attach"):
        try:
            service.notify_pending_attach(len(entries))
            return len(entries)
        except Exception:
            pass
    voice_svc = getattr(service, "voice", None)
    if voice_svc is not None and hasattr(voice_svc, "notify_pending_attach"):
        try:
            voice_svc.notify_pending_attach(len(entries))
        except Exception:
            pass
    return len(entries)


def _pad_real_clip_bounds(service: Any, camera: str, session_id: str, start_ms: int, end_ms: int, pad_ms: int = 1500) -> tuple[int, int]:
    """Pad cut bounds slightly on real video tapes without breaking small unit-test mock segments."""
    try:
        segs = service._list_camera_segments(camera, session_id)
        if not segs:
            return (int(start_ms), int(end_ms))
        first_p = getattr(segs[0], "path", None)
        if first_p is None or not Path(first_p).exists() or Path(first_p).stat().st_size <= 1024:
            return (int(start_ms), int(end_ms))
        min_s = int(segs[0].start_ms)
        max_e = int(segs[-1].end_ms)
        return (max(min_s, int(start_ms) - pad_ms), min(max_e, int(end_ms) + pad_ms))
    except Exception:
        return (int(start_ms), int(end_ms))


def _encode_clip_4fps_mp4(
    service: Any,
    session_id: str,
    camera: str,
    start_ms: int,
    end_ms: int,
    *,
    fps: int = 4,
    height: int = 480,
) -> bytes | None:
    """Concatenate tape segments for `[start_ms, end_ms]` into a compact silent 4 fps MP4 in memory."""
    segs = service._list_camera_segments(camera, session_id)
    if not segs:
        return None
    rel = [s for s in segs if int(s.end_ms) >= start_ms and int(s.start_ms) <= end_ms and Path(s.path).is_file()]
    if not rel:
        return None
    ffmpeg_bin = str(getattr(service, "ffmpeg", "") or "ffmpeg")
    if not Path(ffmpeg_bin).exists() and ffmpeg_bin != "ffmpeg":
        ffmpeg_bin = "ffmpeg"
    clean_sid = _safe_slug(session_id)
    tmp_dir = Path(service.previews_root)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    uid = uuid.uuid4().hex[:8]
    list_path = tmp_dir / f".ll_tb_{clean_sid[:12]}_{uid}.txt"
    out_path = tmp_dir / f".ll_tb_{clean_sid[:12]}_{uid}.mp4"
    try:
        concat_start = int(rel[0].start_ms)
        off_s = max(0.0, (int(start_ms) - concat_start) / 1000.0)
        dur_s = max(2.0, min(90.0, (int(end_ms) - int(start_ms)) / 1000.0))
        lines = []
        for s in rel:
            esc = str(Path(s.path).resolve()).replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))
            lines.append(f"file '{esc}'")
        list_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        cmd = [
            ffmpeg_bin,
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_path),
            "-ss",
            f"{off_s:.2f}",
            "-t",
            f"{dur_s:.2f}",
            "-an",
            "-vf",
            f"fps={int(fps)},scale=-2:{int(height)}",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "28",
            "-movflags",
            "+faststart",
            "-y",
            str(out_path),
        ]
        subprocess.run(cmd, check=True, timeout=30)
        if out_path.is_file() and out_path.stat().st_size > 1024:
            return out_path.read_bytes()
        return None
    except Exception:
        return None
    finally:
        list_path.unlink(missing_ok=True)
        out_path.unlink(missing_ok=True)


def _tiebreak_candidates_4fps_video(
    service: Any,
    session_id: str,
    camera: str,
    missing: dict[str, Any],
    candidates: Sequence[dict[str, Any]],
    owner_ref_jpgs: tuple[bytes | None, bytes | None] = (None, None),
    *,
    caller: str = "finish_reconcile_tiebreak",
    client_override: Any = None,
) -> dict[str, Any] | None:
    """Stage 3: escalate ONLY tied `is_owner` candidates to 4 fps 480p Gemini video rep check."""
    if len(candidates) < 2:
        return None
    canon = (service._find_camera(camera).name if service._find_camera(camera) else camera) or sc.get_default_camera()
    m_at = missing.get("atMs")
    ordered = sorted(
        list(candidates),
        key=lambda x: abs(int(m_at) - int(x["startMs"])) if isinstance(m_at, (int, float)) else -int(x["startMs"]),
    )[:3]

    cache = _load_tiebreak_cache(service, session_id)
    cache_dirty = False
    tb_rows: list[tuple[dict[str, Any], dict[str, Any]]] = []

    api_key = "" if client_override is not None else _load_gemini_key()
    client = client_override
    types_mod: Any = None
    perm_ref_jpg, sess_ref_jpg = owner_ref_jpgs

    for cand in ordered:
        s_ms, e_ms = int(cand["startMs"]), int(cand["endMs"])
        ck = f"{canon}|{s_ms}|{e_ms}|{missing.get('exId', '')}"
        cached = cache.get(ck)
        if isinstance(cached, dict):
            tb_rows.append((cand, cached))
            continue

        usage_now = summarize_gemini_usage(Path(service.root))
        if usage_now["todayUsd"] >= usage_now["dailyCapUsd"]:
            break
        if client is None:
            if not api_key:
                break
            from google import genai  # type: ignore
            from google.genai import types as types_mod  # type: ignore

            client = genai.Client(api_key=api_key)
        elif types_mod is None:
            try:
                from google.genai import types as types_mod  # type: ignore
            except Exception:
                types_mod = None

        ps, pe = _pad_real_clip_bounds(service, canon, session_id, s_ms, e_ms, pad_ms=1000)
        mp4_bytes = _encode_clip_4fps_mp4(service, session_id, canon, ps, pe, fps=4, height=480)
        if not mp4_bytes:
            continue

        ref_note = ""
        if perm_ref_jpg is not None or sess_ref_jpg is not None:
            ref_note = "Preceding image(s) show the workout owner (Dave). "
        tgt_reps = missing.get("reps")
        tgt_w = missing.get("weightLb")
        prompt = (
            f"{ref_note}Target missing set: {missing.get('exName')} "
            f"{f'({tgt_w} lb)' if tgt_w is not None else ''} "
            f"{f'x {tgt_reps} reps' if tgt_reps is not None else ''}. "
            "Check if Dave is actively lifting, if this is a real working set with completed reps (not just setup/sitting/adjusting), and count completed reps."
        )
        try:
            if types_mod is not None:
                cfg_kw: dict[str, Any] = {
                    "system_instruction": _TIEBREAK_SYSTEM,
                    "temperature": 0.0,
                    "response_mime_type": "application/json",
                    "response_schema": _TIEBREAK_SCHEMA,
                }
                if hasattr(types_mod, "MediaResolution"):
                    cfg_kw["media_resolution"] = types_mod.MediaResolution.MEDIA_RESOLUTION_LOW
                if hasattr(types_mod, "ThinkingConfig") and hasattr(types_mod, "ThinkingLevel"):
                    cfg_kw["thinking_config"] = types_mod.ThinkingConfig(thinking_level=types_mod.ThinkingLevel.LOW)
                contents: list[Any] = []
                if perm_ref_jpg is not None:
                    contents.append(types_mod.Part.from_bytes(data=perm_ref_jpg, mime_type="image/jpeg"))
                if sess_ref_jpg is not None:
                    contents.append(types_mod.Part.from_bytes(data=sess_ref_jpg, mime_type="image/jpeg"))
                if hasattr(types_mod, "VideoMetadata"):
                    vid_part = types_mod.Part(
                        inline_data=types_mod.Blob(data=mp4_bytes, mime_type="video/mp4"),
                        video_metadata=types_mod.VideoMetadata(fps=4),
                    )
                else:
                    vid_part = types_mod.Part.from_bytes(data=mp4_bytes, mime_type="video/mp4")
                contents.append(vid_part)
                contents.append(prompt)
                resp = client.models.generate_content(
                    model=STRIP_MODEL,
                    contents=contents,
                    config=types_mod.GenerateContentConfig(**cfg_kw),
                )
            else:
                resp = client.models.generate_content(model=STRIP_MODEL, contents=[mp4_bytes, prompt])

            try:
                usage_meta = lp._extract_usage(resp)
                record_gemini_usage(Path(service.root), caller=caller, model=STRIP_MODEL, usage=usage_meta)
            except Exception:
                pass

            data = json.loads(str(getattr(resp, "text", "") or "{}").strip())
            row = {
                "isOwner": bool(data.get("is_owner", True)),
                "isWorkingSet": bool(data.get("is_working_set", False)),
                "completedReps": max(0, int(data.get("completed_reps") or 0)),
                "confidence": round(float(data.get("confidence") or 0.0), 2),
                "reason": str(data.get("reason") or "")[:120],
                "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }
            cache[ck] = row
            cache_dirty = True
            tb_rows.append((cand, row))
        except Exception as exc:
            if lp.is_spend_cap_error(exc):
                break
            continue

    if cache_dirty:
        try:
            _save_tiebreak_cache(service, session_id, cache)
        except OSError:
            pass

    survivors = [
        (cand, row)
        for cand, row in tb_rows
        if row.get("isOwner") is True
        and row.get("isWorkingSet") is True
        and int(row.get("completedReps") or 0) >= 1
        and float(row.get("confidence") or 0.0) >= 0.75
    ]
    if len(survivors) == 1:
        return survivors[0][0]
    if len(survivors) > 1 and missing.get("reps") is not None and float(missing["reps"]) > 0:
        tgt = float(missing["reps"])
        ranked = sorted(survivors, key=lambda pair: abs(float(pair[1].get("completedReps") or 0) - tgt))
        d0 = abs(float(ranked[0][1].get("completedReps") or 0) - tgt)
        d1 = abs(float(ranked[1][1].get("completedReps") or 0) - tgt)
        if d0 <= 2.0 and (d1 - d0) >= 2.0:
            return ranked[0][0]
    return None


def _cut_and_enqueue_set(
    service: Any,
    *,
    session_id: str,
    missing: dict[str, Any],
    cand: dict[str, Any],
    cams: list[str],
    source_tag: str,
) -> bool:
    s_ms, e_ms = _pad_real_clip_bounds(
        service,
        cams[0] if cams else sc.get_default_camera(),
        session_id,
        int(cand["startMs"]),
        int(cand["endMs"]),
        pad_ms=1500,
    )
    clips = service.cut_clips_multi(
        session_id=session_id,
        ex_name=str(missing["exName"]),
        start_ms=s_ms,
        end_ms=e_ms,
        cameras=cams,
        include_audio=True,
        extra_meta={"autoClip": True, "autoReconcile": True, "setId": missing["setId"], "exId": missing["exId"]},
    )
    if not clips:
        return False
    entries = bm.build_attach_entries(
        clips,
        clips_root=Path(service.clips_root),
        session_id=session_id,
        ex_id=str(missing["exId"]),
        set_id=str(missing["setId"]),
        source=source_tag,
        backfill_id=f"rec_{_safe_slug(session_id)}_{_safe_slug(missing['setId'])}",
    )
    return _enqueue_and_notify(service, entries) > 0


def _before_check(cand_start_ms: int, at_ms: Any) -> bool:
    """Strictly require candidate to start before `atMs + 15s` when check time is known."""
    if at_ms is None:
        return True
    try:
        at_i = int(at_ms)
    except (TypeError, ValueError):
        return True
    if at_i <= 0:
        return True
    return int(cand_start_ms) <= at_i + 15_000


def _reps_agree(detected: Any, target: Any) -> bool:
    if target is None or float(target) <= 0:
        return True
    if detected is None:
        return True
    tol = max(3.0, round(float(target) * 0.35))
    return abs(float(detected) - float(target)) <= tol


def reconcile_session_missing_sets(
    service: Any,
    payload: dict[str, Any],
    *,
    client_override: Any = None,
) -> dict[str, Any]:
    """Conservative Finish-Workout reconciliation across unclaimed session gaps (Rules A, B, C)."""
    session_id = str(payload.get("sessionId") or "").strip()
    exs = list(payload.get("exs") or [])
    linked_spans = list(payload.get("linkedSpans") or [])
    if not session_id or not exs:
        return {"ok": True, "missing": 0, "attached": 0}

    # Build workout exercise summary for optional Layer 2 strip labeling
    workout_exercises: list[dict[str, Any]] = []
    missing_by_cam: dict[str, list[dict[str, Any]]] = {}
    linked_refs: set[str] = set()
    claimed_by_cam: dict[str, list[tuple[int, int]]] = {}

    for sp in linked_spans:
        if not isinstance(sp, dict):
            continue
        cam = str(sp.get("camera") or "").strip()
        s_ms = sp.get("startMs")
        e_ms = sp.get("endMs")
        if sp.get("fileName"):
            linked_refs.add(str(sp["fileName"]).lower())
        if sp.get("lanUrl"):
            linked_refs.add(str(sp["lanUrl"]))
        if cam and isinstance(s_ms, (int, float)) and isinstance(e_ms, (int, float)) and e_ms > s_ms:
            claimed_by_cam.setdefault(cam, []).append((int(s_ms), int(e_ms)))

    for ex in exs:
        if not isinstance(ex, dict):
            continue
        ex_id = str(ex.get("exId") or "").strip()
        ex_name = str(ex.get("exName") or ex_id).strip()
        ex_type = str(ex.get("exType") or "weight").strip()
        equip = str(ex.get("equip") or "").strip()
        cams = [str(c).strip() for c in (ex.get("cams") or []) if str(c).strip()] or [sc.get_default_camera()]
        working_strs: list[str] = []
        for st in ex.get("sets") or []:
            if not isinstance(st, dict):
                continue
            if st.get("kind") == "w":
                continue
            w_lb = st.get("weightLb")
            reps = st.get("reps")
            if st.get("done"):
                if w_lb and reps:
                    working_strs.append(f"{int(round(float(w_lb)))}x{int(round(float(reps)))}")
                elif reps:
                    working_strs.append(f"{int(round(float(reps)))} reps")
            if st.get("done") and not st.get("hasClip"):
                missing_by_cam.setdefault(cams[0], []).append({
                    "exId": ex_id,
                    "exName": ex_name,
                    "exType": ex_type,
                    "equip": equip,
                    "cams": cams,
                    "setId": str(st.get("setId") or ""),
                    "reps": reps,
                    "weightLb": w_lb,
                    "atMs": st.get("atMs"),
                })
        workout_exercises.append({
            "exId": ex_id,
            "exName": ex_name,
            "equip": equip,
            "workingSummary": ", ".join(working_strs[:5]),
        })

    total_missing = sum(len(v) for v in missing_by_cam.values())
    if total_missing == 0:
        return {"ok": True, "missing": 0, "attached": 0}

    attached = 0
    for cam_name, miss_list in missing_by_cam.items():
        claimed = claimed_by_cam.get(cam_name, [])
        segs = service._list_camera_segments(cam_name, session_id)
        if not segs:
            continue
        min_ms = int(segs[0].start_ms)
        max_ms = int(segs[-1].end_ms)

        # Rule A: Unattached saved orphan clip on this camera
        orphans: list[dict[str, Any]] = []
        for sc in service._clips_for_range(min_ms, max_ms):
            if str(sc.get("camera") or "").strip().lower() != cam_name.lower():
                continue
            fn = str(sc.get("fileName") or "").lower()
            lu = str(sc.get("lanUrl") or "")
            if fn in linked_refs or lu in linked_refs:
                continue
            ss, se = int(sc["startMs"]), int(sc["endMs"])
            if any(_overlap_ratio(ss, se, cs, ce) > 0.45 for cs, ce in claimed):
                continue
            orphans.append(sc)

        if len(miss_list) == 1 and len(orphans) == 1:
            m = miss_list[0]
            o = orphans[0]
            o_ex = str(o.get("exName") or "").strip().lower()
            if _before_check(int(o["startMs"]), m.get("atMs")) and (
                not o_ex or m["exName"].lower() in o_ex or _short_ex_name(m["exName"]).lower() in o_ex or len(miss_list) == 1
            ):
                entry = {
                    "id": f"rec_orph_{_safe_slug(m['setId'])}_{_safe_slug(str(o.get('fileName') or ''))}",
                    "sessionId": session_id,
                    "exId": m["exId"],
                    "setId": m["setId"],
                    "camera": cam_name,
                    "fileName": str(o.get("fileName") or ""),
                    "lanUrl": str(o.get("lanUrl") or ""),
                    "durationSec": o.get("durationSec"),
                    "bytes": o.get("bytes"),
                    "clipStartMs": o.get("startMs"),
                    "clipEndMs": o.get("endMs"),
                    "hasAudio": bool(o.get("hasAudio")),
                    "ms": int(m.get("atMs") or o.get("endMs") or 0),
                }
                if _enqueue_and_notify(service, [entry]) > 0:
                    attached += 1
                    claimed.append((int(o["startMs"]), int(o["endMs"])))
                    continue

        # Scan unclaimed verified lifts anchored near EACH missing set (also warms verified_lifts_v1.json cache!)
        merged_lifts: list[dict[str, Any]] = []
        per_set_budget = 35.0 if len(miss_list) == 1 else max(15.0, min(30.0, 60.0 / len(miss_list)))
        for m in miss_list:
            m_at_raw = m.get("atMs")
            m_at = int(m_at_raw) if isinstance(m_at_raw, (int, float)) and int(m_at_raw) > 0 else None
            found_part = detect_unclaimed_lifts_on_tape(
                service,
                session_id,
                cam_name,
                claimed_spans=claimed,
                ex_id=m["exId"],
                ex_name=m["exName"],
                ex_type=m["exType"],
                target_reps=m.get("reps"),
                target_weight_lb=m.get("weightLb"),
                around_ms=m_at,
                window_start_ms=(m_at - 15 * 60_000) if m_at is not None else None,
                window_end_ms=(m_at + 15_000) if m_at is not None else None,
                max_start_ms=(m_at + 15_000) if m_at is not None else None,
                max_scan_sec=per_set_budget,
                attach_thumbs=False,
            )
            for cand in found_part:
                cs_ms = int(cand["startMs"])
                ce_ms = int(cand["endMs"])
                cand_score = float(cand.get("matchScore") or 0.0)
                cand_dur = ce_ms - cs_ms
                dup_idx: int | None = None
                for i_ex, ex_cand in enumerate(merged_lifts):
                    es_ms = int(ex_cand["startMs"])
                    ee_ms = int(ex_cand["endMs"])
                    if (cs_ms == es_ms and ce_ms == ee_ms) or _overlap_ratio(cs_ms, ce_ms, es_ms, ee_ms) > 0.6:
                        dup_idx = i_ex
                        break
                if dup_idx is None:
                    merged_lifts.append(dict(cand))
                else:
                    ex_cand = merged_lifts[dup_idx]
                    ex_score = float(ex_cand.get("matchScore") or 0.0)
                    ex_dur = int(ex_cand["endMs"]) - int(ex_cand["startMs"])
                    if (cand_score, cand_dur) > (ex_score, ex_dur):
                        merged_lifts[dup_idx] = dict(cand)
        lifts_found = sorted(merged_lifts, key=lambda x: (int(x["startMs"]), int(x["endMs"])))
        if not lifts_found:
            continue

        # Rule B: 1 missing working set + 1 unclaimed verified lift matching reps, posture & pre-check timing
        if len(miss_list) == 1 and len(lifts_found) == 1:
            m = miss_list[0]
            cand = lifts_found[0]
            pos_ok = _posture_compatibility(str(cand.get("posture") or ""), m["exId"], m["exName"]) >= 0
            if _before_check(int(cand["startMs"]), m.get("atMs")) and pos_ok and _reps_agree(cand.get("repCount"), m.get("reps")):
                if _cut_and_enqueue_set(service, session_id=session_id, missing=m, cand=cand, cams=m["cams"], source_tag="reconcile_unique"):
                    attached += 1
                    continue

        # Rule C: Multiple unclaimed lifts (e.g. warm-ups + working set) -> 5-frame strip disambiguation
        if lifts_found:
            eligible = [
                lf for lf in lifts_found
                if any(_before_check(int(lf["startMs"]), m.get("atMs")) for m in miss_list)
            ]
            if not eligible:
                continue
            if len(eligible) > MAX_IDENTIFY_CANDIDATES:
                def _min_dist_to_missing(lf: dict[str, Any]) -> int:
                    ls = int(lf["startMs"])
                    dists = [
                        abs(int(m["atMs"]) - ls)
                        for m in miss_list
                        if isinstance(m.get("atMs"), (int, float)) and int(m["atMs"]) > 0 and _before_check(ls, m.get("atMs"))
                    ]
                    return min(dists) if dists else 10**12

                eligible = sorted(eligible, key=_min_dist_to_missing)[:MAX_IDENTIFY_CANDIDATES]
            id_res = identify_candidates_5frame_strip(
                service,
                session_id,
                cam_name,
                eligible,
                workout_exercises=workout_exercises,
                session_ref_spans=linked_spans,
                caller="finish_reconcile",
                client_override=client_override,
            )
            ai_rows = list(id_res.get("results") or [])
            if not ai_rows:
                continue
            owner_refs: tuple[bytes | None, bytes | None] | None = None
            for m in miss_list:
                matches: list[dict[str, Any]] = []
                for row in ai_rows:
                    if not _before_check(int(row["startMs"]), m.get("atMs")):
                        continue
                    if row.get("isLift") is False or row.get("isOwner") is False:
                        continue
                    if str(row.get("exId") or "").strip().lower() != m["exId"].lower():
                        continue
                    if float(row.get("confidence") or 0.0) < 0.75:
                        continue
                    est_w = row.get("estimatedWeightLb")
                    tgt_w = m.get("weightLb")
                    if est_w is not None and tgt_w is not None and float(tgt_w) > 0:
                        if abs(float(est_w) - float(tgt_w)) > 15.0:
                            continue
                    if any(_overlap_ratio(int(row["startMs"]), int(row["endMs"]), cs, ce) > 0.45 for cs, ce in claimed):
                        continue
                    matches.append(row)
                if len(matches) == 1:
                    chosen = matches[0]
                    if _cut_and_enqueue_set(service, session_id=session_id, missing=m, cand=chosen, cams=m["cams"], source_tag="reconcile_strip"):
                        attached += 1
                        claimed.append((int(chosen["startMs"]), int(chosen["endMs"])))
                elif len(matches) >= 2:
                    if owner_refs is None:
                        owner_refs = _load_owner_ref_jpegs(service, session_id, cam_name, linked_spans)
                    winner = _tiebreak_candidates_4fps_video(
                        service,
                        session_id,
                        cam_name,
                        m,
                        matches,
                        owner_ref_jpgs=owner_refs,
                        client_override=client_override,
                    )
                    if winner is not None:
                        if _cut_and_enqueue_set(service, session_id=session_id, missing=m, cand=winner, cams=m["cams"], source_tag="reconcile_tiebreak"):
                            attached += 1
                            claimed.append((int(winner["startMs"]), int(winner["endMs"])))

    return {"ok": True, "missing": total_missing, "attached": attached}
