"""Jarvis Live Web Lookup — Streaming Flash + Pro Deep Search, 5-min follow-up memory & rotating Brian acks.

Primary fast lookup (`look up` / `google` / `search`):
- Streams `gemini-flash-latest` (`google_search`, `thinking_budget=0`) with abbreviation-safe
  sentence breaks into unified single-take ElevenLabs Brian Studio (`~3.8-4.5s` Denon WAV ready),
  passing recent 5-minute lookup context for natural follow-up questions ("what about Sunday?").

Deep Search / Think Harder (`deep search` / `research` / `think hard about` / follow-up `think harder`
/ `dig deeper` / `double check that`):
- Uses `gemini-pro-latest` with live `google_search` + full Thinking (`max_output_tokens=4096`,
  thought tokens strictly filtered out before TTS) to cross-check multiple sources and verify details.
- Releases the Denon music duck while Pro thinks (~12-22s), then smoothly re-ducks when Sentence 1
  is ready to speak in ElevenLabs Brian.

Automatic fallback: `gemini-4-live` (`Umbriel`) if ElevenLabs quota/API fails, and lazy Kokoro if offline.
"""

from __future__ import annotations

import asyncio
from collections import deque
from datetime import datetime
import json
import logging
import os
from pathlib import Path
import re
import threading
import time
from typing import Any, Callable, Sequence
import urllib.error
import urllib.request

import numpy as np

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore[assignment]

LOG = logging.getLogger("armory-voice-lookup")

LOOKUP_MODEL = "gemini-flash-latest"
DEEP_LOOKUP_MODEL = "gemini-pro-latest"
LIVE_MODEL_PREFERENCE: tuple[str, ...] = (
    "gemini-4-live",
    "gemini-3.8-live",
    "gemini-3.1-flash-live-preview",
    "gemini-2.5-flash-native-audio-latest",
)
LIVE_VOICE_NAME = "Umbriel"
LOOKUP_TTS_VOICE = "kokoro:onyx_george_hbo"  # Offline emergency fallback only

# Natural ~1.5-1.8s Beat-1 rotating confirmation phrases (pre-cached in ElevenLabs Brian = 0 ms)
LOOKUP_ACK_PHRASES: tuple[str, ...] = (
    "Sure, let me look that up for you.",
    "One sec, let me check on that.",
    "Let me pull that up for you.",
    "Sure, checking that now.",
)
DEEP_LOOKUP_ACK_PHRASES: tuple[str, ...] = (
    "Give me about twenty seconds to dig deeper on that.",
    "Let me think harder on that, hang tight.",
    "Digging deeper on that, give me a moment.",
)
NO_RECENT_LOOKUP_SPEECH = "I don't have a recent lookup to dig deeper on."
LOOKUP_ACK_SPEECH = LOOKUP_ACK_PHRASES[0]
ALL_LOOKUP_PREWARM_PHRASES: tuple[str, ...] = (
    *LOOKUP_ACK_PHRASES,
    *DEEP_LOOKUP_ACK_PHRASES,
    NO_RECENT_LOOKUP_SPEECH,
)

DEFAULT_LOCATION = "Toms River, New Jersey, USA"
DEFAULT_TIMEZONE = "America/New_York"
DEFAULT_TIMEOUT_SEC = 14.0
DEFAULT_DEEP_TIMEOUT_SEC = 55.0
DEFAULT_LIVE_TIMEOUT_SEC = 18.0
MAX_SPOKEN_CHARS = 440
MAX_DEEP_SPOKEN_CHARS = 700
LOOKUP_HISTORY_TTL_SEC = 300.0

_SECRETS_FALLBACK = Path(r"S:\ArmoryCam\tts_secrets.json")

_LIVE_MODEL_CACHE_LOCK = threading.Lock()
_LIVE_MODEL_CACHE_NAME: str = ""
_LIVE_MODEL_CACHE_TS: float = 0.0
_LIVE_MODEL_CACHE_TTL_SEC: float = 12.0 * 3600.0

_ACK_ROTATE_LOCK = threading.Lock()
_ACK_FAST_IDX = 0
_ACK_DEEP_IDX = 0


def pick_lookup_ack_phrase(*, deep: bool = False) -> str:
    """Return the next rotating Beat-1 phrase (never repeating back-to-back)."""
    global _ACK_FAST_IDX, _ACK_DEEP_IDX
    with _ACK_ROTATE_LOCK:
        if deep:
            phrase = DEEP_LOOKUP_ACK_PHRASES[_ACK_DEEP_IDX % len(DEEP_LOOKUP_ACK_PHRASES)]
            _ACK_DEEP_IDX += 1
            return phrase
        phrase = LOOKUP_ACK_PHRASES[_ACK_FAST_IDX % len(LOOKUP_ACK_PHRASES)]
        _ACK_FAST_IDX += 1
        return phrase


class LookupHistory:
    """Thread-safe rolling 5-minute lookup memory enabling 'think harder' & follow-up queries."""

    def __init__(self, ttl_sec: float = LOOKUP_HISTORY_TTL_SEC, max_items: int = 4) -> None:
        self.ttl_sec = max(10.0, float(ttl_sec))
        self.max_items = max(1, int(max_items))
        self._lock = threading.Lock()
        self._items: deque[dict[str, Any]] = deque()

    def _prune_locked(self, now_mono: float) -> None:
        cutoff = now_mono - self.ttl_sec
        while self._items and float(self._items[0].get("tsMono") or 0.0) < cutoff:
            self._items.popleft()

    def record(
        self,
        query: str,
        answer: str,
        *,
        model: str = "",
        deep: bool = False,
        now_mono: float | None = None,
    ) -> None:
        q = re.sub(r"\s+", " ", str(query or "").strip())
        a = re.sub(r"\s+", " ", str(answer or "").strip())
        if not q or not a:
            return
        t = time.monotonic() if now_mono is None else float(now_mono)
        with self._lock:
            self._prune_locked(t)
            self._items.append({
                "tsMono": t,
                "query": q,
                "answer": a,
                "model": str(model or ""),
                "deep": bool(deep),
            })
            while len(self._items) > self.max_items:
                self._items.popleft()

    def latest(self, *, now_mono: float | None = None) -> dict[str, Any] | None:
        t = time.monotonic() if now_mono is None else float(now_mono)
        with self._lock:
            self._prune_locked(t)
            return dict(self._items[-1]) if self._items else None

    def recent_context(self, max_items: int = 2, *, now_mono: float | None = None) -> list[dict[str, Any]]:
        t = time.monotonic() if now_mono is None else float(now_mono)
        with self._lock:
            self._prune_locked(t)
            if not self._items:
                return []
            return [dict(x) for x in list(self._items)[-max(1, int(max_items)) :]]

    def clear(self) -> None:
        with self._lock:
            self._items.clear()


_FILLER_LEAD_RE = re.compile(
    r"^(?:(?:hey|okay|ok|um|uh|so|well|just|please|can\s+you|could\s+you|would\s+you|go\s+ahead\s+and)\b[\s,.:;!?-]*)+",
    re.IGNORECASE,
)

_TRAILING_FILLER_RE = re.compile(
    r"(?:[\s,.:;!?-]+(?:for\s+me|please|real\s+quick|quickly|right\s+now|thanks|thank\s+you))[\s.!?]*$",
    re.IGNORECASE,
)

# Follow-up escalation onto the previous lookup ("Hey Jarvis, think harder" / "dig deeper on that" / "double check that")
_DEEP_FOLLOWUP_RE = re.compile(
    r"^(?:"
    r"think\s+(?:harder|deeper|more\s+carefully)(?:\s+(?:about|on)\s+(?:that|it|this))?"
    r"|dig\s+deeper(?:\s+(?:on|into|about)\s+(?:that|it|this))?"
    r"|go\s+deeper(?:\s+(?:on|into|about)\s+(?:that|it|this))?"
    r"|(?:do\s+a\s+)?deep\s+(?:search|lookup)(?:\s+(?:on|for|about))?\s+(?:that|it|this)"
    r"|double\s+check\s+(?:that|it|this)"
    r"|check\s+deeper(?:\s+(?:on|into)\s+(?:that|it|this))?"
    r"|(?:research|verify)\s+(?:that|it|this)(?:\s+(?:more|deeper))?"
    r")[\s.!?]*$",
    re.IGNORECASE,
)

# Bare / "something" chime-wait triggers for Deep Search
_AWAIT_DEEP_QUERY_RE = re.compile(
    r"^(?P<prefix>"
    r"(?:do\s+a\s+)?deep\s+(?:search|lookup|google)(?:\s+(?:for|on|about))?(?:\s+(?:something|anything))?"
    r"|deep\s+search\s+(?:something|anything)"
    r"|research(?:\s+(?:something|anything))?"
    r"|think\s+(?:hard|harder)(?:\s+(?:about\s+)?(?:something|anything))?"
    r")[\s.!?]*$",
    re.IGNORECASE,
)

# Inline Deep Search triggers ("Hey Jarvis, deep search ...", "Hey Jarvis, research ...", "Hey Jarvis, think hard about ...")
_DEEP_PREFIX_RE = re.compile(
    r"^(?P<prefix>"
    r"(?:do\s+a\s+)?deep\s+(?:search|lookup|google)(?:\s+(?:for|on|about))?"
    r"|research(?:\s+(?:about|for|on))?"
    r"|think\s+(?:hard|harder|deeper)\s+(?:about|on)"
    r"|dig\s+deeper\s+(?:into|on|about)"
    r")(?:\b[\s,.:;!?-]*(?P<query>.*))?$",
    re.IGNORECASE,
)

# Bare / "something" chime-wait triggers for Fast Lookup
_AWAIT_QUERY_RE = re.compile(
    r"^(?P<prefix>"
    r"look\s+(?:something|anything|a\s+thing)\s+up"
    r"|look\s*up(?:\s+(?:something|anything|a\s+thing))?"
    r"|google(?:\s+(?:something|anything))?"
    r"|search(?:\s+(?:the\s+(?:web|internet)|for))?(?:\s+(?:something|anything))?"
    r"|web\s+search(?:\s+for)?(?:\s+(?:something|anything))?"
    r"|ask\s+(?:google|gemini)(?:\s+(?:something|anything|a\s+question))?"
    r")[\s.!?]*$",
    re.IGNORECASE,
)

# Inline Fast Lookup triggers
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

_SENTENCE_END_RE = re.compile(r"[.!?](?:\s+|$)")
_ABBREV_END_RE = re.compile(
    r"(?:\b(?:mr|mrs|ms|dr|prof|sr|jr|st|vs|vol|no|ft|mt|ave|blvd|rd|ln|ct|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec|est|edt|pst|pdt|cst|cdt|u\.s|u\.k|a\.m|p\.m|e\.g|i\.e)\.|"
    r"(?:^|\s)[A-Z]\.)$",
    re.IGNORECASE,
)


def find_safe_sentence_break(buf: str, *, min_chars: int = 28) -> int:
    """Return index right after the first clean sentence break (skipping abbreviations like 'Vol. 28')."""
    s = str(buf or "")
    if len(s) < min_chars:
        return -1
    for m in re.finditer(r"[.!?](?=\s+|$)", s):
        end_idx = m.end()
        if end_idx < min_chars:
            continue
        if m.group(0) == ".":
            if end_idx < len(s) and s[end_idx : end_idx + 1].isdigit():
                continue
            prefix_slice = s[:end_idx].rstrip()
            if _ABBREV_END_RE.search(prefix_slice):
                continue
        if end_idx < len(s) and s[end_idx].isspace():
            return end_idx
    return -1


def _strip_leading_wake(text: str, wake_word: str = "hey jarvis") -> str:
    """Strip leading wake word(s) while preserving punctuation/apostrophes inside the remaining query."""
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


def _strip_trailing_fillers(text: str) -> str:
    out = str(text or "").strip()
    for _ in range(4):
        nxt = _TRAILING_FILLER_RE.sub("", out).strip()
        if nxt == out:
            break
        out = nxt
    return out


def _canonical_prefix(raw_prefix: str, *, deep: bool = False) -> str:
    if deep:
        return "deep search"
    low = re.sub(r"\s+", " ", str(raw_prefix or "").strip().lower())
    if "google" in low:
        return "google"
    if "search" in low:
        return "search"
    return "look up"


def extract_lookup_query(transcript: str, wake_word: str = "hey jarvis") -> tuple[str, str] | None:
    """Return ``(prefix, query)`` if transcript matches any explicit fast or deep lookup trigger."""
    parsed = parse_lookup_voice_command(transcript, wake_word=wake_word)
    if not parsed:
        return None
    return str(parsed.get("prefix") or "look up"), str(parsed.get("query") or "")


def parse_lookup_voice_command(transcript: str, wake_word: str = "hey jarvis") -> dict[str, Any] | None:
    """Parse explicit Jarvis fast lookup, deep search, and 'think harder' follow-up commands.

    Returns one of:
      - ``{"action": "deep_followup", "prefix": "think harder", "query": "", "deep": True}``
      - ``{"action": "await_deep_query", "prefix": "deep search", "query": "", "deep": True}``
      - ``{"action": "deep_query", "prefix": ..., "query": ..., "deep": True}``
      - ``{"action": "await_query", "prefix": ..., "query": "", "deep": False}``
      - ``{"action": "query", "prefix": ..., "query": ..., "deep": False}``
      - ``None`` when transcript is not a web lookup command.
    """
    tail = _strip_leading_wake(transcript, wake_word=wake_word)
    if not tail:
        return None
    tail = _FILLER_LEAD_RE.sub("", tail).strip()
    if not tail:
        return None

    trimmed = _strip_trailing_fillers(tail)

    # 1. Explicit follow-up escalation ("Hey Jarvis, think harder", "dig deeper on that", "double check that")
    if _DEEP_FOLLOWUP_RE.match(trimmed):
        return {
            "action": "deep_followup",
            "prefix": "think harder",
            "query": "",
            "deep": True,
        }

    # 2. Bare / "something" Deep Search chime-wait triggers
    m_await_deep = _AWAIT_DEEP_QUERY_RE.match(trimmed)
    if m_await_deep:
        return {
            "action": "await_deep_query",
            "prefix": "deep search",
            "query": "",
            "deep": True,
        }

    # 3. Inline Deep Search ("Hey Jarvis, deep search ...", "research ...", "think hard about ...")
    m_deep = _DEEP_PREFIX_RE.match(tail)
    if m_deep:
        prefix = re.sub(r"\s+", " ", str(m_deep.group("prefix") or "deep search").strip().lower())
        query = str(m_deep.group("query") or "").strip()
        query = re.sub(r"^(?:um|uh|like)\b[\s,.:;!?-]+", "", query, flags=re.IGNORECASE).strip()
        query = _strip_trailing_fillers(query)
        query = re.sub(r"\s+", " ", query).strip()
        if not re.sub(r"[^a-z0-9]+", "", query.lower()):
            return {
                "action": "await_deep_query",
                "prefix": "deep search",
                "query": "",
                "deep": True,
            }
        return {
            "action": "deep_query",
            "prefix": prefix,
            "query": query,
            "deep": True,
        }

    # 4. Bare / "something" Fast Lookup chime-wait triggers
    m_await = _AWAIT_QUERY_RE.match(trimmed)
    if m_await:
        return {
            "action": "await_query",
            "prefix": _canonical_prefix(m_await.group("prefix") or "look up"),
            "query": "",
            "deep": False,
        }

    # 5. Inline Fast Lookup ("look up ...", "google ...", "search ...", "ask gemini ...")
    m = _LOOKUP_PREFIX_RE.match(tail)
    if not m:
        return None
    prefix = re.sub(r"\s+", " ", str(m.group("prefix") or "look up").strip().lower())
    query = str(m.group("query") or "").strip()
    query = re.sub(r"^(?:um|uh|like)\b[\s,.:;!?-]+", "", query, flags=re.IGNORECASE).strip()
    query = _strip_trailing_fillers(query)
    query = re.sub(r"\s+", " ", query).strip()
    if not re.sub(r"[^a-z0-9]+", "", query.lower()):
        return {
            "action": "await_query",
            "prefix": _canonical_prefix(prefix),
            "query": "",
            "deep": False,
        }
    return {
        "action": "query",
        "prefix": prefix,
        "query": query,
        "deep": False,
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


def resolve_best_live_model(
    api_key: str = "",
    *,
    force_refresh: bool = False,
    list_models_fn: Callable[[], Sequence[tuple[str, Sequence[str]]]] | None = None,
) -> str:
    """Auto-select the newest general Gemini Live native-audio model available on the key (cached 12h)."""
    global _LIVE_MODEL_CACHE_NAME, _LIVE_MODEL_CACHE_TS
    now = time.monotonic()
    if list_models_fn is None and not force_refresh:
        with _LIVE_MODEL_CACHE_LOCK:
            if _LIVE_MODEL_CACHE_NAME and (now - _LIVE_MODEL_CACHE_TS) < _LIVE_MODEL_CACHE_TTL_SEC:
                return _LIVE_MODEL_CACHE_NAME

    discovered: list[str] = []
    try:
        if list_models_fn is not None:
            raw_models = list(list_models_fn())
        else:
            from google import genai  # type: ignore[import-untyped]

            if not api_key:
                return LIVE_MODEL_PREFERENCE[0]
            client = genai.Client(api_key=api_key)
            raw_models = []
            for m in client.models.list():
                nm = str(getattr(m, "name", "") or "").replace("models/", "").strip()
                acts = list(getattr(m, "supported_actions", None) or getattr(m, "supported_generation_methods", None) or [])
                raw_models.append((nm, acts))

        for nm, acts in raw_models:
            clean_nm = str(nm or "").replace("models/", "").strip()
            low = clean_nm.lower()
            acts_low = {str(a).lower() for a in acts}
            if "bidigeneratecontent" not in acts_low:
                continue
            if any(bad in low for bad in ("translate", "transcribe", "extended-thinking", "duplex")):
                continue
            if "live" in low or "native-audio" in low:
                discovered.append(clean_nm)
    except Exception as exc:
        LOG.debug("Live model discovery skipped (using default %s): %s", LIVE_MODEL_PREFERENCE[0], exc)

    chosen = LIVE_MODEL_PREFERENCE[0]
    if discovered:
        def _rank(name: str) -> tuple[int, float, int, int]:
            low = name.lower()
            m_ver = re.search(r"gemini-(\d+(?:\.\d+)?)", low)
            ver = float(m_ver.group(1)) if m_ver else 0.0
            is_ga = 0 if ("preview" in low or "exp" in low) else 1
            is_live_gen = 1 if ("-live" in low and "native-audio" not in low) else 0
            pref_bonus = 1 if name in LIVE_MODEL_PREFERENCE else 0
            return (is_live_gen, ver, is_ga, pref_bonus)

        chosen = max(discovered, key=_rank)

    if list_models_fn is None:
        with _LIVE_MODEL_CACHE_LOCK:
            _LIVE_MODEL_CACHE_NAME = chosen
            _LIVE_MODEL_CACHE_TS = now
    return chosen


def sanitize_lookup_speech(text: str, max_chars: int = MAX_SPOKEN_CHARS) -> str:
    """Convert raw Gemini prose into crisp, natural text safe for spoken TTS playback."""
    s = str(text or "").strip()
    if not s:
        return ""
    s = re.sub(r"\[([^\]]+)\]\((?:https?://|www\.)[^)]+\)", r"\1", s)
    s = re.sub(r"https?://\S+|www\.\S+", "", s)
    s = re.sub(r"\[\s*\d+(?:\s*[,;-]\s*\d+)*\s*\]", "", s)
    s = re.sub(r"(?m)^\s{0,3}#{1,6}\s+", "", s)
    s = re.sub(r"(?m)^\s*[-*•]\s+", "", s)
    s = re.sub(r"[*_`~]+", "", s)
    s = re.sub(r"(\d)\s*°\s*F\b", r"\1 degrees", s)
    s = re.sub(r"(\d)\s*°\s*C\b", r"\1 degrees Celsius", s)
    s = re.sub(r"(\d)\s*°(?!\s*(?:F|C)\b)", r"\1 degrees", s)
    s = re.sub(r"(\d)\s*%", r"\1 percent", s)
    s = s.replace("&", " and ")
    s = re.sub(r"[\r\n]+", " ", s)
    s = re.sub(r"\s+([,.;:!?])", r"\1", s)
    s = re.sub(r"\s+", " ", s).strip()
    if not s:
        return ""
    if max_chars > 0 and len(s) > max_chars:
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


def _format_user_query_text(
    query: str,
    *,
    alt_queries: Sequence[str] = (),
    prior_turns: Sequence[dict[str, Any]] = (),
    escalate_from: dict[str, Any] | None = None,
) -> str:
    blocks: list[str] = []
    if escalate_from:
        orig_q = str(escalate_from.get("query") or query).strip()
        prev_a = str(escalate_from.get("answer") or "").strip()
        blocks.append(
            "The user asked this question a moment ago and requested a DEEPER, more carefully verified answer "
            "('think harder' / 'dig deeper'):\n"
            f"Original question: {orig_q}\n"
            f"Quick answer already given: {prev_a}\n\n"
            "Verify across multiple live sources, resolve any gaps or vagueness, include concrete confirmed "
            "details (exact dates, venues, numbers, or nuances), and deliver a clear spoken answer."
        )
        return "\n\n".join(blocks)

    if prior_turns:
        ctx_lines = ["Recent conversation context (use only if the new question refers back to it):"]
        for t in prior_turns[-2:]:
            pq = str(t.get("query") or "").strip()
            pa = str(t.get("answer") or "").strip()
            if pq and pa:
                ctx_lines.append(f"- User asked: {pq} | Jarvis answered: {pa}")
        if len(ctx_lines) > 1:
            blocks.append("\n".join(ctx_lines))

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
        blocks.append("\n".join(lines))
    else:
        blocks.append(query.strip())
    return "\n\n".join(blocks)


def _build_system_instruction(
    now_dt: datetime,
    *,
    location: str = DEFAULT_LOCATION,
    tz_name: str = DEFAULT_TIMEZONE,
    deep: bool = False,
) -> str:
    stamp = now_dt.strftime("%A, %B %d, %Y at %I:%M %p").replace(" 0", " ")
    length_guide = (
        "Answer in 3 to 5 clear, thorough, well-verified spoken sentences (roughly 55 to 110 words) "
        "cross-checking multiple live sources for exact dates, numbers, venues, or caveats."
        if deep
        else "Answer directly in 1 to 3 short, relaxed, conversational spoken sentences (roughly 20 to 55 words)."
    )
    return (
        f"You are Jarvis, a concise, natural-sounding voice assistant in a home gym. "
        f"Current local date and time: {stamp} ({tz_name}). "
        f"Default user location if unspecified: {location}. "
        f"Use live Google Search whenever a question involves weather, dates, current events, sports, "
        f"release dates, prices, hours, or verifiable facts. "
        f"{length_guide} "
        f"Your response will be read aloud on a room speaker: use everyday contractions, Fahrenheit and "
        f"US imperial units unless metric was asked, and plain spoken language. Never use markdown, bullet "
        f"points, asterisks, URLs, source citations, or robotic filler like 'Based on my search' or 'As an AI'. "
        f"If two speech-to-text candidates are provided, silently infer the intended question from "
        f"context without mentioning transcription errors. "
        f"If you genuinely cannot verify a current fact, say so plainly in one short sentence."
    )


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
    sys_prompt = _build_system_instruction(now_dt, location=location, tz_name=tz_name, deep=False)
    user_text = _format_user_query_text(query, alt_queries=alt_queries)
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
    """Execute a 2-step grounded Gemini Flash text lookup (non-streaming fallback)."""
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
        "Voice web lookup (Flash fallback) OK (%d ms, grounded=%s, q=%r) -> %r",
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


def _extract_non_thought_chunk_text(chunk: Any) -> str:
    """Extract ONLY visible (non-thought) text from a Gemini streaming response chunk."""
    cands = getattr(chunk, "candidates", None) or []
    if cands:
        out: list[str] = []
        for c in cands:
            cnt = getattr(c, "content", None)
            for p in (getattr(cnt, "parts", None) or []):
                if getattr(p, "thought", False):
                    continue
                t = getattr(p, "text", None) or ""
                if t:
                    out.append(str(t))
        return "".join(out)
    return str(getattr(chunk, "text", None) or "")


def run_voice_streaming_lookup(
    query: str,
    *,
    alt_queries: Sequence[str] = (),
    secrets_path: Path | None = None,
    on_sentence: Callable[[str], bool] | None = None,
    on_before_first_sentence: Callable[[], None] | None = None,
    on_pcm_segment: Callable[[np.ndarray, int], None] | None = None,
    timeout_sec: float | None = None,
    now_local: datetime | None = None,
    location: str = DEFAULT_LOCATION,
    voice: str = "",
    deep: bool = False,
    prior_turns: Sequence[dict[str, Any]] = (),
    escalate_from: dict[str, Any] | None = None,
    history: LookupHistory | None = None,
    stream_chunks_fn: Callable[[str, str, str, bool, float], Sequence[str]] | None = None,
    live_fallback_fn: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Stream Gemini + Google Search sentence-by-sentence into unified TTS (ElevenLabs Brian).

    - Fast mode (`deep=False`): `gemini-flash-latest` with `thinking_budget=0` (~3.8-4.5s Denon start).
    - Deep mode (`deep=True`): `gemini-pro-latest` with full Thinking (`max_output_tokens=4096`,
      thought parts filtered out) and automatic fallback to `gemini-flash-latest` (with Thinking) if
      Pro errors before outputting any text. Calls `on_before_first_sentence()` right before Sentence 1
      plays so `room_voice.py` can smoothly re-duck the Denon after playing music during Pro's think phase.
    """
    t0 = time.perf_counter()
    eff_query = str((escalate_from or {}).get("query") or query or "").strip()
    clean_q = re.sub(r"\s+", " ", eff_query).strip()
    if not clean_q:
        return {
            "ok": False,
            "query": "",
            "speech": "I didn't catch what you wanted me to look up.",
            "ackText": "🌐 Lookup query empty",
            "rawNumbers": True,
            "noCache": True,
            "singleTake": True,
            "error": "empty_query",
        }

    api_key = load_gemini_api_key(secrets_path)
    if not api_key:
        LOG.warning("Voice streaming lookup failed: Gemini API key not configured")
        return {
            "ok": False,
            "query": clean_q,
            "speech": "My Gemini API key isn't configured right now.",
            "ackText": "✗ Gemini key missing",
            "rawNumbers": True,
            "noCache": True,
            "singleTake": True,
            "error": "missing_api_key",
        }

    eff_timeout = float(timeout_sec if timeout_sec is not None else (DEFAULT_DEEP_TIMEOUT_SEC if deep else DEFAULT_TIMEOUT_SEC))
    primary_model = DEEP_LOOKUP_MODEL if deep else LOOKUP_MODEL
    max_total_chars = MAX_DEEP_SPOKEN_CHARS if deep else MAX_SPOKEN_CHARS
    now_dt = _local_now(now_local)
    sys_instruction = _build_system_instruction(now_dt, location=location, deep=deep)
    user_text = _format_user_query_text(
        clean_q,
        alt_queries=alt_queries,
        prior_turns=prior_turns,
        escalate_from=escalate_from,
    )

    def _iter_model_stream(model_id: str, use_thinking: bool) -> Any:
        from google import genai  # type: ignore[import-untyped]
        from google.genai import types  # type: ignore[import-untyped]

        client = genai.Client(api_key=api_key)
        cfg_kwargs: dict[str, Any] = {
            "system_instruction": sys_instruction,
            "tools": [types.Tool(google_search=types.GoogleSearch())],
            "temperature": 0.2,
            # Thinking models count thought tokens toward max_output_tokens; 4096 prevents Pro starvation.
            "max_output_tokens": 4096 if use_thinking else 240,
        }
        if not use_thinking:
            cfg_kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
        for ch in client.models.generate_content_stream(
            model=model_id,
            contents=user_text,
            config=types.GenerateContentConfig(**cfg_kwargs),
        ):
            txt = _extract_non_thought_chunk_text(ch)
            if txt:
                yield txt

    emitted_sents: list[str] = []
    full_parts: list[str] = []
    pending = ""
    s1_ms: int | None = None
    tts_failed_first = False
    before_fired = False
    used_model = primary_model

    def _emit_sentence(raw_piece: str) -> None:
        nonlocal s1_ms, tts_failed_first, before_fired
        clean_s = sanitize_lookup_speech(raw_piece, max_chars=300)
        if not clean_s:
            return
        if s1_ms is None:
            s1_ms = int(round((time.perf_counter() - t0) * 1000.0))
        if not before_fired and callable(on_before_first_sentence):
            before_fired = True
            try:
                on_before_first_sentence()
            except Exception as exc:
                LOG.debug("on_before_first_sentence error: %s", exc)
        if callable(on_sentence):
            ok_sent = False
            try:
                ok_sent = bool(on_sentence(clean_s))
            except Exception as exc:
                LOG.warning("Voice streaming lookup TTS callback failed: %s", exc)
                ok_sent = False
            if ok_sent:
                emitted_sents.append(clean_s)
            elif not emitted_sents:
                tts_failed_first = True

    def _consume_stream(model_id: str, use_thinking: bool) -> None:
        nonlocal pending, used_model
        used_model = model_id
        chunk_iter = (
            stream_chunks_fn(model_id, sys_instruction, user_text, use_thinking, eff_timeout)
            if stream_chunks_fn is not None
            else _iter_model_stream(model_id, use_thinking)
        )
        for piece in chunk_iter:
            if not piece:
                continue
            full_parts.append(piece)
            pending += piece
            while callable(on_sentence) and not tts_failed_first:
                brk = find_safe_sentence_break(pending, min_chars=28)
                if brk < 0:
                    break
                seg = pending[:brk].strip()
                pending = pending[brk:].lstrip()
                if seg:
                    _emit_sentence(seg)
            if tts_failed_first:
                break
        if pending.strip() and callable(on_sentence) and not tts_failed_first:
            _emit_sentence(pending)
            pending = ""

    try:
        _consume_stream(primary_model, use_thinking=deep)
        # If Pro returned zero visible text (e.g., transient safety/empty stop), retry once on Flash w/ Thinking
        if deep and not emitted_sents and not "".join(full_parts).strip() and not tts_failed_first:
            LOG.warning("Deep Search (%s) returned empty text for %r -> retrying with %s (thinking)", primary_model, clean_q, LOOKUP_MODEL)
            pending = ""
            full_parts.clear()
            _consume_stream(LOOKUP_MODEL, use_thinking=True)
    except Exception as exc:
        if deep and not emitted_sents and not tts_failed_first:
            LOG.warning("Deep Search (%s) error for %r (%s) -> retrying with %s (thinking)", primary_model, clean_q, exc, LOOKUP_MODEL)
            try:
                pending = ""
                full_parts.clear()
                _consume_stream(LOOKUP_MODEL, use_thinking=True)
            except Exception as exc2:
                exc = exc2
        if not emitted_sents and not "".join(full_parts).strip():
            dt_ms = int(round((time.perf_counter() - t0) * 1000.0))
            LOG.warning("Voice streaming lookup failed (%d ms, deep=%s) for %r: %s", dt_ms, deep, clean_q, exc)
            if not deep and (live_fallback_fn is not None or callable(on_pcm_segment)):
                fb = (live_fallback_fn or run_voice_live_lookup)(
                    clean_q,
                    alt_queries=alt_queries,
                    secrets_path=secrets_path,
                    on_pcm_segment=on_pcm_segment,
                    now_local=now_local,
                    location=location,
                )
                if isinstance(fb, dict) and fb.get("ok"):
                    if history is not None and fb.get("transcript"):
                        history.record(clean_q, str(fb["transcript"]), model=str(fb.get("model") or ""), deep=False)
                    return fb
            is_to = "timed out" in str(exc).lower()
            return {
                "ok": False,
                "query": clean_q,
                "speech": (
                    "That lookup timed out. Try asking again in a second."
                    if is_to
                    else "I couldn't reach the internet lookup right now."
                ),
                "ackText": "✗ Lookup error",
                "voice": voice,
                "rawNumbers": True,
                "noCache": True,
                "singleTake": True,
                "latencyMs": dt_ms,
                "error": "timeout" if is_to else str(exc)[:120],
            }

    # If ElevenLabs TTS failed on sentence 1 (e.g. quota exhausted), fall back smoothly to Gemini 4 Live Umbriel
    if tts_failed_first and not emitted_sents and (live_fallback_fn is not None or callable(on_pcm_segment)):
        LOG.warning("Voice streaming lookup TTS failed on sent-1 -> falling back to Gemini Live (Umbriel)")
        fb_live = (live_fallback_fn or run_voice_live_lookup)(
            clean_q,
            alt_queries=alt_queries,
            secrets_path=secrets_path,
            on_pcm_segment=on_pcm_segment,
            now_local=now_local,
            location=location,
        )
        if history is not None and isinstance(fb_live, dict) and fb_live.get("ok") and fb_live.get("transcript"):
            history.record(clean_q, str(fb_live["transcript"]), model=str(fb_live.get("model") or ""), deep=deep)
        return fb_live

    dt_ms = int(round((time.perf_counter() - t0) * 1000.0))
    full_speech = sanitize_lookup_speech("".join(full_parts), max_chars=max_total_chars)
    if not full_speech and not emitted_sents:
        return {
            "ok": False,
            "query": clean_q,
            "speech": "I couldn't find a clear answer for that.",
            "ackText": "🌐 No clear answer",
            "voice": voice,
            "rawNumbers": True,
            "noCache": True,
            "singleTake": True,
            "latencyMs": dt_ms,
            "error": "empty_answer",
        }

    final_txt = full_speech or " ".join(emitted_sents)
    if history is not None and final_txt:
        history.record(clean_q, final_txt, model=used_model, deep=deep)

    icon = "🧠" if deep else "🌐"
    preview = final_txt if len(final_txt) <= 110 else (final_txt[:107].rstrip() + "…")
    LOG.info(
        "Voice streaming lookup OK (deep=%s, model=%s, s1=%sms, total=%dms, sents=%d, q=%r) -> %r",
        deep,
        used_model,
        s1_ms if s1_ms is not None else dt_ms,
        dt_ms,
        len(emitted_sents),
        clean_q,
        preview,
    )
    return {
        "ok": True,
        "deep": bool(deep),
        "query": clean_q,
        "speech": "" if emitted_sents else final_txt,
        "transcript": final_txt,
        "handledAudio": bool(emitted_sents),
        "ackText": f"{icon} {preview}",
        "voice": voice,
        "rawNumbers": True,
        "noCache": True,
        "singleTake": True,
        "splitSentences": True,
        "s1Ms": s1_ms if s1_ms is not None else dt_ms,
        "latencyMs": dt_ms,
        "model": used_model,
    }


def _pcm16_bytes_to_float32(raw_pcm16: bytes) -> np.ndarray:
    if not raw_pcm16 or len(raw_pcm16) < 2:
        return np.zeros(0, dtype=np.float32)
    usable = len(raw_pcm16) - (len(raw_pcm16) % 2)
    return np.frombuffer(raw_pcm16[:usable], dtype=np.int16).astype(np.float32) / 32768.0


def _run_gemini_live_once(
    *,
    api_key: str,
    model: str,
    voice_name: str,
    sys_instruction: str,
    user_text: str,
    timeout_sec: float,
    on_pcm_segment: Callable[[np.ndarray, int], None] | None = None,
) -> dict[str, Any]:
    """Connect to Gemini Live native audio, stream Google-grounded `Umbriel` PCM, and flush by sentence."""
    from google import genai  # type: ignore[import-untyped]
    from google.genai import types  # type: ignore[import-untyped]

    async def _go() -> dict[str, Any]:
        t0 = time.perf_counter()
        aclient = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
        cfg = types.LiveConnectConfig(
            response_modalities=["AUDIO"],
            output_audio_transcription=types.AudioTranscriptionConfig(),
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice_name)
                )
            ),
            tools=[types.Tool(google_search=types.GoogleSearch())],
            system_instruction=sys_instruction,
        )
        ttfa_ms: int | None = None
        connect_ms = 0
        total_bytes = 0
        segments_emitted = 0
        seg_buf = bytearray()
        all_pcm = bytearray()
        transcript_parts: list[str] = []
        seg_text = ""
        web_queries: list[str] = []
        min_seg_bytes = int(24_000 * 2 * 1.8)

        def _flush_segment() -> None:
            nonlocal seg_buf, seg_text, segments_emitted
            if len(seg_buf) < 960:
                return
            arr = _pcm16_bytes_to_float32(bytes(seg_buf))
            seg_buf = bytearray()
            seg_text = ""
            if arr.size > 0 and callable(on_pcm_segment):
                on_pcm_segment(arr, 24_000)
                segments_emitted += 1

        async with aclient.aio.live.connect(model=model, config=cfg) as session:
            connect_ms = int(round((time.perf_counter() - t0) * 1000.0))
            await session.send_client_content(
                turns=types.Content(role="user", parts=[types.Part(text=user_text)]),
                turn_complete=True,
            )
            t_send = time.perf_counter()
            async for msg in session.receive():
                sc = getattr(msg, "server_content", None)
                if sc is None:
                    continue
                gm = getattr(sc, "grounding_metadata", None)
                if gm is not None:
                    qs = getattr(gm, "web_search_queries", None)
                    if qs:
                        for q_item in qs:
                            qs_str = str(q_item or "").strip()
                            if qs_str and qs_str not in web_queries:
                                web_queries.append(qs_str)
                ot = getattr(sc, "output_transcription", None)
                if ot is not None and getattr(ot, "text", None):
                    ot_txt = str(ot.text)
                    transcript_parts.append(ot_txt)
                    seg_text += ot_txt
                mt = getattr(sc, "model_turn", None)
                if mt is not None and getattr(mt, "parts", None):
                    for part in mt.parts:
                        inl = getattr(part, "inline_data", None)
                        data = getattr(inl, "data", None) if inl is not None else None
                        if data:
                            if ttfa_ms is None:
                                ttfa_ms = int(round((time.perf_counter() - t_send) * 1000.0))
                            seg_buf.extend(data)
                            all_pcm.extend(data)
                            total_bytes += len(data)
                if (
                    callable(on_pcm_segment)
                    and len(seg_buf) >= min_seg_bytes
                    and _SENTENCE_END_RE.search(seg_text.strip())
                ):
                    _flush_segment()
                if getattr(sc, "turn_complete", False):
                    break

        _flush_segment()
        total_ms = int(round((time.perf_counter() - t0) * 1000.0))
        return {
            "ok": total_bytes >= 4800,
            "model": model,
            "voice": voice_name,
            "connectMs": connect_ms,
            "ttfaMs": ttfa_ms if ttfa_ms is not None else total_ms,
            "latencyMs": total_ms,
            "audioSec": round(float(total_bytes) / float(24_000 * 2), 2),
            "segmentsEmitted": segments_emitted,
            "pcm": _pcm16_bytes_to_float32(bytes(all_pcm)) if not callable(on_pcm_segment) else np.zeros(0, dtype=np.float32),
            "sr": 24_000,
            "transcript": sanitize_lookup_speech("".join(transcript_parts)),
            "grounded": bool(web_queries),
            "searchQueries": web_queries,
        }

    return asyncio.run(asyncio.wait_for(_go(), timeout=float(timeout_sec)))


def run_voice_live_lookup(
    query: str,
    *,
    alt_queries: Sequence[str] = (),
    secrets_path: Path | None = None,
    on_pcm_segment: Callable[[np.ndarray, int], None] | None = None,
    timeout_sec: float = DEFAULT_LIVE_TIMEOUT_SEC,
    now_local: datetime | None = None,
    location: str = DEFAULT_LOCATION,
    voice_name: str = LIVE_VOICE_NAME,
    live_runner_fn: Callable[..., dict[str, Any]] | None = None,
    fallback_lookup_fn: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Single-shot Gemini Live (`Umbriel` + Google Search) lookup (automatic fallback if ElevenLabs fails)."""
    clean_q = re.sub(r"\s+", " ", str(query or "").strip())
    if not clean_q:
        return {
            "ok": False,
            "query": "",
            "speech": "I didn't catch what you wanted me to look up.",
            "ackText": "🌐 Lookup query empty",
            "voice": LOOKUP_TTS_VOICE,
            "rawNumbers": True,
            "noCache": True,
            "error": "empty_query",
        }

    api_key = load_gemini_api_key(secrets_path)
    if not api_key:
        return (fallback_lookup_fn or run_voice_web_lookup)(
            clean_q,
            alt_queries=alt_queries,
            secrets_path=secrets_path,
            now_local=now_local,
            location=location,
        )

    now_dt = _local_now(now_local)
    sys_instruction = _build_system_instruction(now_dt, location=location, deep=False)
    user_text = _format_user_query_text(clean_q, alt_queries=alt_queries)
    runner = live_runner_fn or _run_gemini_live_once
    model = resolve_best_live_model(api_key) if live_runner_fn is None else LIVE_MODEL_PREFERENCE[0]

    emitted_any = False

    def _wrapped_emit(pcm_f32: np.ndarray, sr: int) -> None:
        nonlocal emitted_any
        emitted_any = True
        if callable(on_pcm_segment):
            on_pcm_segment(pcm_f32, sr)

    try:
        res = runner(
            api_key=api_key,
            model=model,
            voice_name=voice_name,
            sys_instruction=sys_instruction,
            user_text=user_text,
            timeout_sec=float(timeout_sec),
            on_pcm_segment=(_wrapped_emit if callable(on_pcm_segment) else None),
        )
        if isinstance(res, dict) and res.get("ok"):
            transcript = str(res.get("transcript") or "").strip()
            preview = transcript if len(transcript) <= 110 else (transcript[:107].rstrip() + "…")
            LOG.info(
                "Voice Live lookup OK (model=%s, voice=%s, connect=%sms, ttfa=%sms, audio=%.2fs, grounded=%s, q=%r) -> %r",
                res.get("model", model),
                voice_name,
                res.get("connectMs", "?"),
                res.get("ttfaMs", "?"),
                float(res.get("audioSec") or 0.0),
                bool(res.get("grounded")),
                clean_q,
                preview,
            )
            return {
                "ok": True,
                "query": clean_q,
                "model": str(res.get("model") or model),
                "voice": f"gemini_live:{voice_name}",
                "transcript": transcript,
                "speech": "" if emitted_any else transcript,
                "handledAudio": bool(emitted_any),
                "pcm": res.get("pcm"),
                "sr": int(res.get("sr") or 24_000),
                "audioSec": float(res.get("audioSec") or 0.0),
                "connectMs": int(res.get("connectMs") or 0),
                "ttfaMs": int(res.get("ttfaMs") or 0),
                "latencyMs": int(res.get("latencyMs") or 0),
                "grounded": bool(res.get("grounded")),
                "searchQueries": list(res.get("searchQueries") or []),
                "ackText": f"🌐 {preview}" if preview else f"🌐 {clean_q[:72]}",
            }
        LOG.warning("Voice Live lookup returned empty/non-ok (%s) -> falling back to Flash text", res)
    except Exception as exc:
        LOG.warning("Voice Live lookup (%s) failed for %r (%s) -> falling back to Flash text", model, clean_q, exc)

    if emitted_any:
        return {
            "ok": True,
            "query": clean_q,
            "handledAudio": True,
            "speech": "",
            "ackText": f"🌐 {clean_q[:72]}",
        }

    return (fallback_lookup_fn or run_voice_web_lookup)(
        clean_q,
        alt_queries=alt_queries,
        secrets_path=secrets_path,
        now_local=now_local,
        location=location,
    )
