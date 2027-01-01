"""Automatic exercise identification from a compact 5-frame JPEG strip via `gemini-flash-latest`.

Used by Buddy Phone-Cam (and future standalone RackClip) on untagged clips to populate
`lift.exName`, `lift.equipment`, and `detection.isHold` while feeding smart `hip` vs `wrist`
bar-path selection.

Safety invariants:
  - Uses ONLY `gemini-flash-latest` (never deprecated `gemini-2.5-flash`).
  - Checks `lift_linker.summarize_gemini_usage` daily spend cap BEFORE making any call and
    logs token/cost rows into `gemini_api_usage.jsonl` via `lift_linker.record_gemini_usage`.
  - Enforces a strict finite wall-clock timeout (both SDK `HttpOptions.timeout` and a
    bounded worker join) and returns non-fatal error dicts so clips NEVER fail if Gemini
    is unavailable, slow, or budget-capped.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import re
import threading
import time
from typing import Any

import cv2
import numpy as np

try:
    from . import legacy_pipeline as lp
    from . import lift_linker as ll
    from . import rack_engine as re_mod
except ImportError:
    import legacy_pipeline as lp  # type: ignore[no-redef]
    import lift_linker as ll  # type: ignore[no-redef]
    import rack_engine as re_mod  # type: ignore[no-redef]

IDENTIFY_MODEL = "gemini-flash-latest"
STRIP_SAMPLE_FRACS: tuple[float, ...] = (0.08, 0.28, 0.50, 0.72, 0.90)
DEFAULT_IDENTIFY_TIMEOUT_SEC = 10.0

_INVALID_NAMES = frozenset({
    "",
    "none",
    "null",
    "n/a",
    "na",
    "non_lift",
    "non-lift",
    "not a lift",
    "unknown",
    "other",
    "exercise",
    "lift",
})

_BUDDY_IDENTIFY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "is_lift": {"type": "boolean"},
        "ex_name": {"type": "string"},
        "equipment": {
            "type": "string",
            "enum": list(re_mod.VALID_EQUIPMENT),
        },
        "is_hold": {"type": "boolean"},
        "confidence": {"type": "number"},
        "reason": {"type": "string"},
    },
    "required": [
        "is_lift",
        "ex_name",
        "equipment",
        "is_hold",
        "confidence",
        "reason",
    ],
}

_BUDDY_IDENTIFY_SYSTEM = """You are identifying ONE gym exercise performed by the main person in a 5-frame horizontal contact strip sampled across their set (timestamps are stamped in the top-left of each tile).

Rules:
1. `is_lift`: true if the person is performing a strength/resistance/bodyweight exercise; false if only walking, resting, adjusting gear, or empty frame.
2. `ex_name`: concise, standard Title Case gym exercise name (<= 40 chars) such as "Air Squat", "Barbell Back Squat", "Front Squat", "Goblet Squat", "Bulgarian Split Squat", "Lunge", "Deadlift", "Romanian Deadlift", "Barbell Bench Press", "Dumbbell Bench Press", "Incline Dumbbell Press", "Overhead Press", "Push-Up", "Barbell Row", "Dumbbell Row", "Seated Cable Row", "Pull-Up", "Lat Pulldown", "Dumbbell Curl", "Barbell Curl", "Cable Pushdown", "Lateral Raise", "Plank", "Dead Hang", "Hip Thrust", "Calf Raise". If `is_lift=false`, return "".
3. `equipment`: pick the exact primary equipment used:
   - "bw": bodyweight only (Air Squat, Push-Up, Pull-Up, Dip, Lunge, Plank, Sit-Up)
   - "bb": free barbell (including EZ-bar or trap bar)
   - "smith": Smith machine guided bar
   - "cable": cable pulley / functional trainer stack
   - "machine": pin-loaded or plate-loaded machine (leg press, chest fly, hack squat, leg curl/extension)
   - "db": dumbbell or kettlebell
   - "other": bands, sled, medicine ball, or unclear
4. `is_hold`: true ONLY for static isometric holds (plank, wall sit, dead hang, isometric hold) where the person holds still instead of doing repeating up/down reps.
5. `confidence`: 0.0 to 1.0.
6. `reason`: <= 80 chars describing the key visual cue.

Return strictly valid JSON matching the schema."""


def normalize_ex_slug(ex_name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(ex_name or "").strip().lower()).strip("-")
    return slug[:60]


def build_clip_5frame_strip_jpeg(
    video_path: str | Path,
    *,
    start_sec: float | None = None,
    end_sec: float | None = None,
    tile_height: int = 240,
    max_tile_width: int = 280,
    jpeg_quality: int = 82,
) -> bytes | None:
    """Extract a compact 5-frame horizontal JPEG strip across `[start_sec .. end_sec]` (fallback full clip)."""
    p = Path(video_path)
    if not p.is_file():
        return None
    cap = cv2.VideoCapture(str(p))
    if not cap.isOpened():
        return None
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 24.0)
        if not math.isfinite(fps) or fps <= 1.0 or fps > 120.0:
            fps = 24.0
        n_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        dur = (n_frames / fps) if n_frames > 0 else 0.0
        if dur <= 0.2 or n_frames < 2:
            return None

        use_s = 0.0
        use_e = dur
        if (
            start_sec is not None
            and end_sec is not None
            and math.isfinite(float(start_sec))
            and math.isfinite(float(end_sec))
        ):
            s_c = max(0.0, min(dur, float(start_sec)))
            e_c = max(0.0, min(dur, float(end_sec)))
            if e_c - s_c >= 0.8:
                use_s, use_e = s_c, e_c

        span = max(0.2, use_e - use_s)
        sample_ts = [max(0.0, min(dur - 0.04, use_s + span * frac)) for frac in STRIP_SAMPLE_FRACS]

        tiles: list[np.ndarray] = []
        th = max(120, min(320, int(tile_height)))
        mw = max(120, min(420, int(max_tile_width)))
        for t_sec in sample_ts:
            fi = max(0, min(n_frames - 1, int(round(t_sec * fps))))
            cap.set(cv2.CAP_PROP_POS_FRAMES, float(fi))
            ok, frm = cap.read()
            if not ok or frm is None or frm.size == 0:
                continue
            fh, fw = frm.shape[:2]
            if fh <= 0 or fw <= 0:
                continue
            scale = min(th / float(fh), mw / float(fw))
            tw = max(16, int(round(fw * scale)))
            nh = max(16, int(round(fh * scale)))
            tile = cv2.resize(frm, (tw, nh), interpolation=cv2.INTER_AREA)
            if nh != th:
                # Pad vertically to uniform height when mixed (defensive)
                pad_top = max(0, (th - nh) // 2)
                pad_bot = max(0, th - nh - pad_top)
                tile = cv2.copyMakeBorder(tile, pad_top, pad_bot, 0, 0, cv2.BORDER_CONSTANT, value=(16, 16, 20))
            stamp = f"{t_sec:.1f}s"
            cv2.rectangle(tile, (4, 4), (58, 22), (10, 14, 22), -1)
            cv2.putText(tile, stamp, (8, 17), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (240, 244, 250), 1, cv2.LINE_AA)
            tiles.append(tile)
    finally:
        cap.release()

    if len(tiles) < 2:
        return None
    target_h = tiles[0].shape[0]
    sep = np.full((target_h, 2, 3), 24, dtype=np.uint8)
    parts: list[np.ndarray] = []
    for idx, tile in enumerate(tiles):
        if idx > 0:
            parts.append(sep)
        parts.append(tile)
    strip = np.hstack(parts)
    ok, buf = cv2.imencode(".jpg", strip, [int(cv2.IMWRITE_JPEG_QUALITY), int(jpeg_quality)])
    return buf.tobytes() if ok else None


def _sanitize_identify_payload(data: dict[str, Any], *, elapsed_ms: int) -> dict[str, Any]:
    is_lift = bool(data.get("is_lift", False))
    raw_name = re.sub(r"\s+", " ", str(data.get("ex_name") or "")).strip()[:60]
    conf_raw = data.get("confidence")
    try:
        conf = float(conf_raw) if conf_raw is not None and not isinstance(conf_raw, bool) else 0.0
    except (TypeError, ValueError):
        conf = 0.0
    if not math.isfinite(conf):
        conf = 0.0
    conf = round(max(0.0, min(1.0, conf)), 3)

    eq = str(data.get("equipment") or "other").strip().lower()
    if eq not in re_mod.VALID_EQUIPMENT:
        eq = "other"

    is_hold = bool(data.get("is_hold", False)) and is_lift and conf >= 0.65
    reason = str(data.get("reason") or "").strip()[:120]

    if not is_lift or raw_name.lower() in _INVALID_NAMES or conf < 0.40:
        raw_name = ""
        is_hold = False

    return {
        "ok": True,
        "isLift": is_lift and bool(raw_name),
        "exName": raw_name,
        "exId": normalize_ex_slug(raw_name) if raw_name else "",
        "equipment": eq,
        "isHold": is_hold,
        "confidence": conf,
        "reason": reason,
        "model": IDENTIFY_MODEL,
        "elapsedMs": elapsed_ms,
    }


def identify_clip_from_strip(
    strip_jpg: bytes,
    *,
    usage_root: Path | None = None,
    duration_sec: float = 0.0,
    timeout_sec: float = DEFAULT_IDENTIFY_TIMEOUT_SEC,
    caller: str = "buddy_strip",
    client_override: Any = None,
    api_key_override: str | None = None,
) -> dict[str, Any]:
    """Identify an untagged lift from a 5-frame JPEG strip via `gemini-flash-latest`.

    Strictly non-fatal: returns `{"ok": False, ...}` on missing key, daily spend cap,
    timeout, network failure, or invalid JSON without raising.
    """
    t0 = time.monotonic()
    eff_timeout = max(0.2, float(timeout_sec))

    if not strip_jpg:
        return {"ok": False, "skipped": "empty_strip", "error": "No strip frames available", "elapsedMs": 0}

    if usage_root is not None:
        try:
            usage_now = ll.summarize_gemini_usage(Path(usage_root))
            if float(usage_now.get("todayUsd") or 0.0) >= float(usage_now.get("dailyCapUsd") or 2.0):
                return {
                    "ok": False,
                    "skipped": "daily_cap",
                    "error": f"Daily Gemini spend cap reached (${usage_now['todayUsd']:.2f}/${usage_now['dailyCapUsd']:.2f})",
                    "elapsedMs": int(round((time.monotonic() - t0) * 1000)),
                }
        except Exception:
            pass

    api_key = ""
    if client_override is None:
        api_key = str(api_key_override or "").strip() or ll._load_gemini_key()
        if not api_key:
            return {
                "ok": False,
                "skipped": "no_key",
                "error": "Gemini API key not configured",
                "elapsedMs": int(round((time.monotonic() - t0) * 1000)),
            }

    prompt = (
        f"Clip duration: {max(0.0, float(duration_sec)):.1f}s. "
        "Identify the exact exercise performed in this 5-frame strip, its primary equipment, "
        "and whether it is a static isometric hold."
    )

    result_box: dict[str, Any] = {}
    done_ev = threading.Event()

    def _invoke() -> None:
        try:
            types_mod: Any = None
            client = client_override
            if client is None:
                from google import genai  # type: ignore
                from google.genai import types as types_mod  # type: ignore

                http_opts = None
                if hasattr(types_mod, "HttpOptions"):
                    try:
                        http_opts = types_mod.HttpOptions(timeout=int(max(1000, eff_timeout * 1000)))
                    except Exception:
                        http_opts = None
                client = genai.Client(api_key=api_key, http_options=http_opts) if http_opts is not None else genai.Client(api_key=api_key)
            else:
                try:
                    from google.genai import types as types_mod  # type: ignore
                except Exception:
                    types_mod = None

            if types_mod is not None:
                cfg_kw: dict[str, Any] = {
                    "system_instruction": _BUDDY_IDENTIFY_SYSTEM,
                    "temperature": 0.0,
                    "response_mime_type": "application/json",
                    "response_schema": _BUDDY_IDENTIFY_SCHEMA,
                }
                if hasattr(types_mod, "ThinkingConfig") and hasattr(types_mod, "ThinkingLevel"):
                    lvl = getattr(types_mod.ThinkingLevel, "LOW", None)
                    if lvl is not None:
                        cfg_kw["thinking_config"] = types_mod.ThinkingConfig(thinking_level=lvl)
                contents: list[Any] = [
                    types_mod.Part.from_bytes(data=strip_jpg, mime_type="image/jpeg"),
                    prompt,
                ]
                cfg = types_mod.GenerateContentConfig(**cfg_kw)
                resp = client.models.generate_content(model=IDENTIFY_MODEL, contents=contents, config=cfg)
            else:
                resp = client.models.generate_content(model=IDENTIFY_MODEL, contents=[strip_jpg, prompt])

            if usage_root is not None:
                try:
                    usage_meta = lp._extract_usage(resp)
                    ll.record_gemini_usage(Path(usage_root), caller=caller, model=IDENTIFY_MODEL, usage=usage_meta)
                except Exception:
                    pass

            raw_txt = str(getattr(resp, "text", "") or "").strip()
            data = json.loads(raw_txt)
            if not isinstance(data, dict):
                raise ValueError("Gemini response was not a JSON object")
            result_box["value"] = _sanitize_identify_payload(
                data,
                elapsed_ms=int(round((time.monotonic() - t0) * 1000)),
            )
        except Exception as exc:
            result_box["error"] = exc
        finally:
            done_ev.set()

    worker = threading.Thread(target=_invoke, name="buddy-gemini-identify", daemon=True)
    worker.start()
    finished = done_ev.wait(timeout=eff_timeout)
    elapsed_ms = int(round((time.monotonic() - t0) * 1000))

    if not finished:
        return {
            "ok": False,
            "timedOut": True,
            "error": f"Gemini identification timed out after {eff_timeout:.1f}s",
            "elapsedMs": elapsed_ms,
        }
    if "value" in result_box:
        return result_box["value"]
    exc = result_box.get("error")
    err_str = str(exc)[:200] if exc is not None else "Unknown Gemini error"
    quota_hit = bool(exc is not None and lp.is_spend_cap_error(exc))
    return {
        "ok": False,
        "quotaPaused": quota_hit,
        "error": err_str,
        "elapsedMs": elapsed_ms,
    }


def identify_clip_file(
    video_path: str | Path,
    *,
    start_sec: float | None = None,
    end_sec: float | None = None,
    usage_root: Path | None = None,
    duration_sec: float = 0.0,
    timeout_sec: float = DEFAULT_IDENTIFY_TIMEOUT_SEC,
    caller: str = "buddy_strip",
    client_override: Any = None,
    api_key_override: str | None = None,
) -> dict[str, Any]:
    """Build a 5-frame strip from `video_path` and identify the exercise via `gemini-flash-latest`."""
    strip = build_clip_5frame_strip_jpeg(video_path, start_sec=start_sec, end_sec=end_sec)
    if not strip:
        return {"ok": False, "skipped": "empty_strip", "error": "Could not extract 5-frame strip", "elapsedMs": 0}
    return identify_clip_from_strip(
        strip,
        usage_root=usage_root,
        duration_sec=duration_sec,
        timeout_sec=timeout_sec,
        caller=caller,
        client_override=client_override,
        api_key_override=api_key_override,
    )
