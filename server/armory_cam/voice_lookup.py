"""Jarvis Live Web Lookup — explicit voice-triggered Gemini Flash + Google Search grounding.

Handles spoken queries such as:
- "Hey Jarvis, look up what's tomorrow's weather in Toms River"
- "Hey Jarvis, lookup why birds fly south"
- "Hey Jarvis, search when is the next Rangers game"
- "Hey Jarvis, look up" (bare trigger -> arms an extended run-on follow-up capture window)

Uses `gemini-flash-latest` with built-in `google_search` grounding (`S:\\ArmoryCam\\tts_secrets.json`
`geminiKey` or `GEMINI_API_KEY`) and returns concise, spoken-audio-ready prose routed to local
Kokoro GPU (`kokoro:onyx_george_hbo`).
"""

from __future__ import annotations

from datetime import datetime
import json
import logging
import os
from pathlib import Path
import re
import time
from typing import Any, Callable, Sequence
import urllib.error
import urllib.request

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore[assignment]

LOG = logging.getLogger("armory-voice-lookup")

LOOKUP_MODEL = "gemini-flash-latest"
LOOKUP_TTS_VOICE = "kokoro:onyx_george_hbo"
LOOKUP_ACK_SPEECH = "Looking that up"
DEFAULT_LOCATION = "Toms River, New Jersey, USA"
DEFAULT_TIMEZONE = "America/New_York"
DEFAULT_TIMEOUT_SEC = 14.0
MAX_SPOKEN_CHARS = 440

_SECRETS_FALLBACK = Path(r"S:\ArmoryCam\tts_secrets.json")

_FILLER_LEAD_RE = re.compile(
    r"^(?:(?:hey|okay|ok|um|uh|so|well|please|can\s+you|could\s+you|would\s+you|go\s+ahead\s+and)\b[\s,.:;!?-]*)+",
    re.IGNORECASE,
)

# Explicit trigger prefixes — strictly bounded so ordinary gym sets, Denon/TV commands, and TV
# bleed never accidentally trigger internet lookups.
_LOOKUP_PREFIX_RE = re.compile(
    r"^(?P<prefix>"
    r"look\s*up(?:\s+for\s+me)?"
    r"|search(?:\s+the\s+(?:web|internet))?(?:\s+for)?"
    r"|web\s+search(?:\s+for)?"
    r"|google(?:\s+for\s+me)?"
    r"|ask\s+(?:google|gemini)(?:\s+(?:about|for))?"
    r")(?:\b[\s,.:;!?-]*(?P<query>.*))?$",
    re.IGNORECASE,
)

_TRAILING_FILLER_RE = re.compile(r"[\s,.:;!?-]+(?:please|thanks|thank\s+you)[\s.!?]*$", re.IGNORECASE)


def _strip_leading_wake(text: str, wake_word: str = "hey jarvis") -> str:
    """Strip a leading wake word while preserving punctuation/apostrophes inside the remaining query."""
    raw = str(text or "").strip()
    if not raw:
        return ""
    wakes: list[str] = []
    ww = re.sub(r"\s+", " ", str(wake_word or "").strip().lower())
    if ww:
        wakes.append(ww)
    if "hey jarvis" not in wakes:
        wakes.append("hey jarvis")
    if "jarvis" not in wakes:
        wakes.append("jarvis")
    out = raw
    for _ in range(3):
        changed = False
        for w in wakes:
            parts = [re.escape(tok) for tok in re.findall(r"[a-z0-9]+", w)]
            if not parts:
                continue
            pat = re.compile(
                r"^\s*(?:hey[\s,.:;!?-]+)?" + r"[\s,.:;!?-]+".join(parts) + r"\b[\s,.:;!?-]*",
                re.IGNORECASE,
            )
            m = pat.match(out)
            if m:
                out = out[m.end() :].strip()
                changed = True
                break
        if not changed:
            break
    return out


def extract_lookup_query(transcript: str, wake_word: str = "hey jarvis") -> tuple[str, str] | None:
    """Return ``(prefix, query)`` if transcript starts with an explicit lookup prefix, else None."""
    tail = _strip_leading_wake(transcript, wake_word=wake_word)
    if not tail:
        return None
    tail = _FILLER_LEAD_RE.sub("", tail).strip()
    if not tail:
        return None
    m = _LOOKUP_PREFIX_RE.match(tail)
    if not m:
        return None
    prefix = re.sub(r"\s+", " ", str(m.group("prefix") or "look up").strip().lower())
    query = str(m.group("query") or "").strip()
    # Strip leftover conversational lead-in like "look up, um, why birds fly south"
    query = re.sub(r"^(?:um|uh|like)\b[\s,.:;!?-]+", "", query, flags=re.IGNORECASE).strip()
    query = _TRAILING_FILLER_RE.sub("", query).strip()
    query = re.sub(r"\s+", " ", query).strip()
    return prefix, query


def parse_lookup_voice_command(transcript: str, wake_word: str = "hey jarvis") -> dict[str, Any] | None:
    """Parse an explicit Jarvis web lookup command.

    Returns:
      - ``{"action": "query", "prefix": ..., "query": ...}`` when a query follows the prefix.
      - ``{"action": "await_query", "prefix": ..., "query": ""}`` for bare ``"Hey Jarvis, look up"``
        so the voice engine can open an extended run-on follow-up listening window.
      - ``None`` when the transcript is not an explicit lookup command.
    """
    parsed = extract_lookup_query(transcript, wake_word=wake_word)
    if parsed is None:
        return None
    prefix, query = parsed
    # Guard: bare single punctuation/noise after prefix counts as await_query
    alnum_q = re.sub(r"[^a-z0-9]+", "", query.lower())
    if not alnum_q:
        return {
            "action": "await_query",
            "prefix": prefix,
            "query": "",
        }
    return {
        "action": "query",
        "prefix": prefix,
        "query": query,
    }


def load_gemini_api_key(secrets_path: Path | None = None) -> str:
    """Resolve funded Gemini API key from `tts_secrets.json` or `GEMINI_API_KEY` (never logs raw key)."""
    candidates: list[Path] = []
    if secrets_path is not None:
        candidates.append(Path(secrets_path))
    if _SECRETS_FALLBACK not in candidates:
        candidates.append(_SECRETS_FALLBACK)
    for p in candidates:
        try:
            if p.is_file():
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    key = str(data.get("geminiKey") or data.get("gemini_api_key") or "").strip()
                    if key:
                        return key
        except Exception:
            continue
    return str(os.environ.get("GEMINI_API_KEY") or "").strip()


def sanitize_lookup_speech(text: str, max_chars: int = MAX_SPOKEN_CHARS) -> str:
    """Convert raw Gemini prose into crisp, natural text safe for local Kokoro TTS playback."""
    s = str(text or "").strip()
    if not s:
        return ""
    # Strip markdown links [label](url) -> label
    s = re.sub(r"\[([^\]]+)\]\((?:https?://|www\.)[^)]+\)", r"\1", s)
    # Strip bare URLs
    s = re.sub(r"https?://\S+|www\.\S+", "", s)
    # Strip inline citation markers like [1], [1, 2], [citation needed]
    s = re.sub(r"\[\s*\d+(?:\s*[,;-]\s*\d+)*\s*\]", "", s)
    # Strip markdown headings, bold/italic/code markers, bullet prefixes
    s = re.sub(r"(?m)^\s{0,3}#{1,6}\s+", "", s)
    s = re.sub(r"(?m)^\s*[-*•]\s+", "", s)
    s = re.sub(r"[*_`~]+", "", s)
    # Replace common symbols with clean spoken words
    s = re.sub(r"(\d)\s*°\s*F\b", r"\1 degrees", s)
    s = re.sub(r"(\d)\s*°\s*C\b", r"\1 degrees Celsius", s)
    s = re.sub(r"(\d)\s*°(?!\s*(?:F|C)\b)", r"\1 degrees", s)
    s = re.sub(r"(\d)\s*%", r"\1 percent", s)
    s = s.replace("&", " and ")
    # Flatten newlines into sentence-separated prose
    s = re.sub(r"[\r\n]+", " ", s)
    s = re.sub(r"\s+([,.;:!?])", r"\1", s)
    s = re.sub(r"\s+", " ", s).strip()
    if not s:
        return ""
    if max_chars > 0 and len(s) > max_chars:
        # Trim cleanly at the last sentence boundary before max_chars
        window = s[: max_chars + 1]
        best_end = -1
        for m in re.finditer(r"[.!?](?:\s|$)", window):
            if m.end() >= 60:
                best_end = m.end()
        if best_end > 0:
            s = window[:best_end].strip()
        else:
            cut = window[:max_chars].rsplit(" ", 1)[0].rstrip(",;:- ")
            s = (cut + ".") if cut else window[:max_chars].strip()
    if s and s[-1] not in ".!?":
        s += "."
    return s


def _local_now(now_local: datetime | None = None, tz_name: str = DEFAULT_TIMEZONE) -> datetime:
    if now_local is not None:
        return now_local
    if ZoneInfo is not None:
        try:
            return datetime.now(ZoneInfo(tz_name))
        except Exception:
            pass
    return datetime.now()


def _default_http_post(url: str, payload: dict[str, Any], timeout_sec: float) -> tuple[int, str]:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=float(timeout_sec)) as resp:
            return int(getattr(resp, "status", 200) or 200), resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        return int(exc.code or 500), err_body


def _build_lookup_payload(
    query: str,
    *,
    alt_queries: Sequence[str] = (),
    now_dt: datetime,
    location: str = DEFAULT_LOCATION,
    tz_name: str = DEFAULT_TIMEZONE,
    include_thinking_zero: bool = True,
) -> dict[str, Any]:
    stamp = now_dt.strftime("%A, %B %d, %Y at %I:%M %p").replace(" 0", " ")
    sys_prompt = (
        f"You are Jarvis, a concise, natural-sounding voice assistant in a home gym. "
        f"Current local date and time: {stamp} ({tz_name}). "
        f"Default user location if unspecified: {location}. "
        f"Use live Google Search whenever a question involves weather, dates, current events, sports, "
        f"prices, hours, or verifiable facts. "
        f"Respond in 1 to 3 short, direct, conversational spoken sentences (roughly 20 to 55 words) "
        f"ready to be read aloud on a room speaker. "
        f"Use everyday contractions, Fahrenheit and US imperial units unless metric was asked, and "
        f"plain spoken language. Never use markdown, bullet points, asterisks, URLs, source citations, "
        f"or robotic filler like 'Based on my search' or 'As an AI'. "
        f"If two speech-to-text candidates are provided, silently infer the intended question from "
        f"context without mentioning transcription errors. "
        f"If you genuinely cannot verify a current fact, say so plainly in one short sentence."
    )
    dedup_alts: list[str] = []
    q_norm = re.sub(r"\s+", " ", query.strip().lower())
    for cand in alt_queries:
        c = re.sub(r"\s+", " ", str(cand or "").strip())
        if c and c.lower() != q_norm and c.lower() not in {a.lower() for a in dedup_alts}:
            dedup_alts.append(c)
    if dedup_alts:
        lines = [
            "Voice transcription candidates for the user's question (infer the intended meaning silently):",
            f"1. {query.strip()}",
        ]
        for idx, alt in enumerate(dedup_alts[:2], start=2):
            lines.append(f"{idx}. {alt}")
        user_text = "\n".join(lines)
    else:
        user_text = query.strip()

    gen_cfg: dict[str, Any] = {
        "temperature": 0.2,
        "maxOutputTokens": 240,
    }
    if include_thinking_zero:
        gen_cfg["thinkingConfig"] = {"thinkingBudget": 0}

    return {
        "systemInstruction": {"parts": [{"text": sys_prompt}]},
        "contents": [{"role": "user", "parts": [{"text": user_text}]}],
        "tools": [{"google_search": {}}],
        "generationConfig": gen_cfg,
    }


def _extract_gemini_text_and_queries(outer: dict[str, Any]) -> tuple[str, list[str]]:
    cands = outer.get("candidates")
    if not isinstance(cands, list) or not cands:
        return "", []
    first = cands[0] if isinstance(cands[0], dict) else {}
    content = first.get("content") if isinstance(first.get("content"), dict) else {}
    parts = content.get("parts") if isinstance(content.get("parts"), list) else []
    texts: list[str] = []
    for part in parts:
        if not isinstance(part, dict):
            continue
        if part.get("thought"):
            continue
        t = str(part.get("text") or "").strip()
        if t:
            texts.append(t)
    gm = first.get("groundingMetadata") if isinstance(first.get("groundingMetadata"), dict) else {}
    raw_qs = gm.get("webSearchQueries") if isinstance(gm.get("webSearchQueries"), list) else []
    web_qs = [str(q).strip() for q in raw_qs if str(q or "").strip()]
    return " ".join(texts).strip(), web_qs


def run_voice_web_lookup(
    query: str,
    *,
    alt_queries: Sequence[str] = (),
    secrets_path: Path | None = None,
    timeout_sec: float = DEFAULT_TIMEOUT_SEC,
    http_post_fn: Callable[[str, dict[str, Any], float], tuple[int, str]] | None = None,
    now_local: datetime | None = None,
    location: str = DEFAULT_LOCATION,
    voice: str = LOOKUP_TTS_VOICE,
) -> dict[str, Any]:
    """Execute a live grounded Gemini Flash lookup and return a `followUpFn`-compatible dict."""
    t0 = time.perf_counter()
    clean_q = re.sub(r"\s+", " ", str(query or "").strip())
    if not clean_q:
        return {
            "ok": False,
            "query": "",
            "speech": "I didn't catch what you wanted me to look up.",
            "ackText": "🌐 Lookup query empty",
            "voice": voice,
            "rawNumbers": True,
            "noCache": True,
            "latencyMs": 0,
            "error": "empty_query",
        }

    api_key = load_gemini_api_key(secrets_path)
    if not api_key:
        LOG.warning("Voice web lookup failed: Gemini API key not configured")
        return {
            "ok": False,
            "query": clean_q,
            "speech": "My Gemini API key isn't configured right now.",
            "ackText": "✗ Gemini key missing",
            "voice": voice,
            "rawNumbers": True,
            "noCache": True,
            "latencyMs": int(round((time.perf_counter() - t0) * 1000.0)),
            "error": "missing_api_key",
        }

    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{LOOKUP_MODEL}:generateContent?key={api_key}"
    )
    post = http_post_fn or _default_http_post
    now_dt = _local_now(now_local)

    code = 0
    raw = ""
    try:
        payload = _build_lookup_payload(
            clean_q,
            alt_queries=alt_queries,
            now_dt=now_dt,
            location=location,
            include_thinking_zero=True,
        )
        code, raw = post(url, payload, float(timeout_sec))
        # Graceful fallback if model rejects thinkingBudget=0 with google_search
        if code == 400 and "thinking" in raw.lower():
            payload_fb = _build_lookup_payload(
                clean_q,
                alt_queries=alt_queries,
                now_dt=now_dt,
                location=location,
                include_thinking_zero=False,
            )
            code, raw = post(url, payload_fb, float(timeout_sec))
    except TimeoutError:
        dt_ms = int(round((time.perf_counter() - t0) * 1000.0))
        LOG.warning("Voice web lookup timed out after %d ms for %r", dt_ms, clean_q)
        return {
            "ok": False,
            "query": clean_q,
            "speech": "That lookup timed out. Try asking again in a second.",
            "ackText": "✗ Lookup timed out",
            "voice": voice,
            "rawNumbers": True,
            "noCache": True,
            "latencyMs": dt_ms,
            "error": "timeout",
        }
    except Exception as exc:
        dt_ms = int(round((time.perf_counter() - t0) * 1000.0))
        is_to = "timed out" in str(exc).lower()
        LOG.warning("Voice web lookup network error (%d ms) for %r: %s", dt_ms, clean_q, exc)
        return {
            "ok": False,
            "query": clean_q,
            "speech": (
                "That lookup timed out. Try asking again in a second."
                if is_to
                else "I couldn't reach the internet lookup right now."
            ),
            "ackText": "✗ Lookup unreachable",
            "voice": voice,
            "rawNumbers": True,
            "noCache": True,
            "latencyMs": dt_ms,
            "error": "timeout" if is_to else str(exc)[:120],
        }

    dt_ms = int(round((time.perf_counter() - t0) * 1000.0))
    if code >= 400:
        LOG.warning("Voice web lookup HTTP %d (%d ms) for %r: %s", code, dt_ms, clean_q, raw[:220])
        return {
            "ok": False,
            "query": clean_q,
            "speech": "The internet lookup returned an error just now.",
            "ackText": f"✗ Lookup HTTP {code}",
            "voice": voice,
            "rawNumbers": True,
            "noCache": True,
            "latencyMs": dt_ms,
            "error": f"http_{code}",
        }

    try:
        outer = json.loads(raw or "{}")
    except Exception as exc:
        LOG.warning("Voice web lookup bad JSON (%d ms): %s", dt_ms, exc)
        return {
            "ok": False,
            "query": clean_q,
            "speech": "I got a garbled response from the lookup service.",
            "ackText": "✗ Lookup parse error",
            "voice": voice,
            "rawNumbers": True,
            "noCache": True,
            "latencyMs": dt_ms,
            "error": "invalid_json",
        }

    raw_text, web_qs = _extract_gemini_text_and_queries(outer if isinstance(outer, dict) else {})
    speech = sanitize_lookup_speech(raw_text)
    if not speech:
        LOG.warning("Voice web lookup empty answer (%d ms) for %r", dt_ms, clean_q)
        return {
            "ok": False,
            "query": clean_q,
            "speech": "I couldn't find a clear answer for that.",
            "ackText": "🌐 No clear answer",
            "voice": voice,
            "rawNumbers": True,
            "noCache": True,
            "latencyMs": dt_ms,
            "error": "empty_answer",
        }

    preview = speech if len(speech) <= 110 else (speech[:107].rstrip() + "…")
    LOG.info(
        "Voice web lookup OK (%d ms, grounded=%s, q=%r) -> %r",
        dt_ms,
        bool(web_qs),
        clean_q,
        preview,
    )
    return {
        "ok": True,
        "query": clean_q,
        "speech": speech,
        "ackText": f"🌐 {preview}",
        "voice": voice,
        "rawNumbers": True,
        "noCache": True,
        "splitSentences": True,
        "grounded": bool(web_qs),
        "searchQueries": web_qs,
        "latencyMs": dt_ms,
        "model": LOOKUP_MODEL,
    }
