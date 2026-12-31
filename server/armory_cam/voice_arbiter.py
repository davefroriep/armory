"""Unified "best-of-every-mic" voice arbiter for ArmoryClicker (MK1/MK2) and PowerConf (Hey Jarvis).

Pure logic (no audio / no models) so it can be unit-tested and replayed offline.

Staged Dual-Brain Ladder (stop at the first *confident* stage -> fast on normal sets):
  Stage 1 (parallel): Whisper base.en (GPU ~216 ms) + NVIDIA Parakeet TDT v2 (CPU ~368 ms, 0 GPU RAM)
  Stage 2 (only on miss/conflict): Whisper small.en (GPU) + NLMS(MK1,MK2) + Kim_Vocal_2(MK1) + PowerConf
  Stage 3 (last resort loud conflict): Kim(MK1) + Kim(MK2) -> NLMS

Every candidate carries Whisper's avg_logprob (or Parakeet's 0-hallucination reliability bonus). Candidates that
"look like real commands" after spoken-number normalization are grouped by command signature (`nums` or `words`);
independent cross-architecture agreement wins, silence hallucinations are gated out, and active-set weight
breaks genuine conflicts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable

LP_OK = -0.68          # small/mk1/pc confidence threshold to stop without escalation
LP_BASE_OK = -0.55     # base.en single-source threshold (stricter since smaller model)
LP_SILENCE_GUARD = -0.50  # Whisper-only non-numeric single word when Parakeet heard nothing
LP_AI_SINGLE = -0.75   # lone Kim-cleaned candidate threshold
LP_REJECT = -0.85      # below this a lone uncertain candidate is not trusted at final stage
AGREE_BONUS = 0.20
MARGIN_CONFIDENT = 0.10

# Reliability bonus added to avg_logprob when candidates disagree (higher = more trusted).
SRC_BONUS = {
    "base": -0.10,
    "small": 0.05,
    "mk1": 0.0,
    "parakeet": 0.12,
    "pc_parakeet": 0.12,
    "pc": -0.05,
    "nlms": 0.0,
    "kim": 0.15,
    "kimboth": 0.25,
}
AI_SOURCES = frozenset({"kim", "kimboth"})
PARAKEET_SOURCES = frozenset({"parakeet", "pc_parakeet"})
WHISPER_SOURCES = frozenset({"base", "small", "mk1", "pc", "nlms", "kim", "kimboth"})

_CMD_WORDS = (
    "check", "recheck", "done", "next", "undo", "cancel", "skip",
    "record", "clip", "replay", "start", "stop", "pause", "resume",
    "sleep", "volume", "louder", "quieter", "mute", "unmute", "lights", "fan", "fans",
    "gym", "close", "open", "same", "repeat", "rest", "timer", "hype",
    "finish", "log",
    # amend / set-edit / navigation / media commands in voiceParser.ts & room_voice.py
    "change", "make", "weight", "reps", "rep", "amend", "last", "bodyweight",
    "delete", "remove", "jump", "switch",
    "uncheck", "clear", "previous", "prev", "film", "complete",
    "buddy", "solo", "guest", "guests", "remote", "wallboard", "tread", "treadmill", "smarttread",
    "bw", "rpe", "pr", "prd", "checked", "logged", "music",
    "tv", "cube", "smartspin", "spin", "hdmi", "denon",
    "movie", "night", "mode", "shutdown", "power", "unpause",
    "test", "testing", "diagnostic", "diagnostics", "mic", "microphone",
    "armory", "show",
)

_REPS_ONLY_RE = re.compile(
    r"^\s*(?:hey\s+(?:jarvis|armory|pixel|apollo)\s*[,:\-!\.]?\s*)?(?:for|did|got|hit|rpe)\s+\d+(?:\.\d+)?\b",
    re.I,
)

# Closed vocabulary of legitimate non-number tokens around numeric commands (kills OOV prefixes like "Be 15 for 6").
_NUMERIC_ALLOWED_WORDS = frozenset({
    "hey", "ok", "okay", "jarvis", "armory", "pixel", "atlas",
    "for", "four", "by", "x", "times", "at", "to", "or", "of", "on", "in",
    "a", "an", "the", "my", "that", "it", "is", "was", "were", "with", "and", "equals",
    "lb", "lbs", "pound", "pounds", "kg", "kgs", "kilo", "kilos", "plate", "plates",
    "rep", "reps", "set", "sets", "s", "sec", "secs", "second", "seconds",
    "min", "mins", "minute", "minutes", "rpe", "bw", "bodyweight", "body", "weight",
    "each", "per", "side", "arm", "leg", "hand", "dumbbell", "dumbbells", "db", "dbs",
    "barbell", "bar", "kettlebell", "cable", "machine", "smith", "rack", "percent",
    "log", "logged", "check", "checked", "recheck", "done", "did", "got", "hit",
    "make", "change", "changed", "modify", "adjust", "fix", "edit", "amend", "update",
    "correct", "replace", "actually", "meant", "last", "previous", "prev", "prior",
    "current", "next", "add", "plus", "more", "extra", "another", "one", "minus",
    "subtract", "remove", "less", "rest", "timer", "hold", "start", "stop", "pause",
    "resume", "finish", "complete", "go", "jump", "switch", "move", "replay", "show",
    "watch", "play", "slow", "motion", "slomo", "record", "film", "clip", "save",
    "exercise", "station", "superset", "volume", "denon", "up", "down", "same",
    "repeat", "undo", "uncheck", "clear", "delete", "cancel", "hype", "sleep",
    "lights", "gym", "open", "close", "louder", "quieter", "mute", "unmute",
    "treadmill", "music", "movie", "night", "mode", "tv", "cube", "wallboard",
    "remote", "launch", "buddy", "solo", "guest", "pr", "here", "just", "back",
    "half", "point", "dot", "please", "uh", "um", "alright", "ahead",
}) | frozenset(_CMD_WORDS)

_STRUCTURAL_CMD_RE = re.compile(
    r"\b(?:set\s+\d+|exercise|replay|go\s+to|jump\s+to|switch\s+to|move\s+to|play|volume|pr|here)\b",
    re.IGNORECASE,
)

_ONES = {
    "zero": 0, "oh": 0, "o": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
}
_TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}
_PLURAL_TENS = {
    "twenties": 20, "thirties": 30, "forties": 40, "fifties": 50,
    "sixties": 60, "seventies": 70, "eighties": 80, "nineties": 90,
}
_CONNECTORS = {"for", "four", "by", "x", "times", "at", "to", "or", "lb", "lbs", "pound", "pounds", "kg", "kgs"}
_PROTECTED_BEFORE_TO = {"go", "jump", "switch", "move", "set", "weight", "reps", "rep", "exercise", "change", "modify", "adjust", "fix", "edit", "amend"}


def normalize_spoken_numbers(text: str) -> str:
    """Convert English number words ('three hundred for twenty', 'thirties') to digits like voiceParser.ts."""
    s = re.sub(r"[—–\-/,?!:;]+", " ", str(text or "").lower())
    s = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", s)
    s = re.sub(r"['’]", "", s).strip()
    if not s:
        return ""
    toks = s.split()
    out: list[str] = []
    i = 0
    while i < len(toks):
        t = toks[i]
        if re.fullmatch(r"\d+(?:\.\d+)?", t):
            out.append(t)
            i += 1
            continue
        m_s = re.fullmatch(r"(\d+(?:\.\d+)?)s", t)
        if m_s and i + 1 < len(toks) and toks[i + 1] in _CONNECTORS:
            out.append(m_s.group(1))
            i += 1
            continue
        if t == "four" and out and re.fullmatch(r"\d+(?:\.\d+)?", out[-1]) and i + 1 < len(toks):
            nxt = toks[i + 1]
            if re.fullmatch(r"\d+", nxt) or nxt in _ONES or nxt in _TENS or nxt in _PLURAL_TENS or nxt == "ate":
                out.append("for")
                i += 1
                continue
        if t in _ONES and 1 <= _ONES[t] <= 9 and i + 1 < len(toks):
            t1 = toks[i + 1]
            t2 = toks[i + 2] if i + 2 < len(toks) else ""
            if t1 == "hundred":
                val = _ONES[t] * 100
                j = i + 2
                if j < len(toks) and toks[j] == "and":
                    j += 1
                if j < len(toks) and toks[j] in _TENS:
                    val += _TENS[toks[j]]
                    j += 1
                    if j < len(toks) and toks[j] in _ONES and _ONES[toks[j]] < 10:
                        val += _ONES[toks[j]]
                        j += 1
                elif j < len(toks) and toks[j] in _ONES:
                    # "three hundred four 16" -> 300 for 16 (unless preceded by "and" or followed by non-number)
                    nxt_after = toks[j + 1] if j + 1 < len(toks) else ""
                    if (
                        toks[j] == "four"
                        and toks[j - 1] != "and"
                        and nxt_after
                        and (
                            re.fullmatch(r"\d+", nxt_after)
                            or nxt_after in _ONES
                            or nxt_after in _TENS
                            or nxt_after in _PLURAL_TENS
                            or nxt_after == "ate"
                        )
                    ):
                        pass
                    else:
                        val += _ONES[toks[j]]
                        j += 1
                out.append(str(val))
                i = j
                continue
            if t1 in _TENS:
                val = _ONES[t] * 100 + _TENS[t1]
                j = i + 2
                if t2 in _ONES and 1 <= _ONES[t2] <= 9:
                    val += _ONES[t2]
                    j = i + 3
                out.append(str(val))
                i = j
                continue
            if t1 in ("oh", "o") and t2 in _ONES and 1 <= _ONES[t2] <= 9:
                out.append(str(_ONES[t] * 100 + _ONES[t2]))
                i += 3
                continue
            if t1 in _ONES and 10 <= _ONES[t1] <= 19:
                out.append(str(_ONES[t] * 100 + _ONES[t1]))
                i += 2
                continue
        if t in _TENS:
            val = _TENS[t]
            j = i + 1
            if j < len(toks) and toks[j] == "fives":
                val += 5
                j += 1
            elif j < len(toks) and toks[j] in _ONES and 1 <= _ONES[toks[j]] <= 9:
                val += _ONES[toks[j]]
                j += 1
            out.append(str(val))
            i = j
            continue
        if t in _PLURAL_TENS:
            out.append(str(_PLURAL_TENS[t]))
            i += 1
            continue
        if t in ("fives", "tens", "fifteens") and i + 1 < len(toks) and toks[i + 1] in _CONNECTORS:
            out.append("5" if t == "fives" else ("10" if t == "tens" else "15"))
            i += 1
            continue
        if t == "ate" and (
            (out and out[-1] in ("for", "by", "x", "times", "did", "got", "hit"))
            or (i + 1 < len(toks) and toks[i + 1] in ("rep", "reps"))
        ):
            out.append("8")
            i += 1
            continue
        if t in _ONES and t not in ("oh", "o"):
            out.append(str(_ONES[t]))
            i += 1
            continue
        out.append(t)
        i += 1
    return " ".join(out)


def normalize_for_app(text: str) -> str:
    """Normalize ASR output cleanly for voiceParser.ts (e.g. Parakeet '300 to 20' / '225 or 12' -> 'for')."""
    raw = str(text or "").strip()
    if not raw:
        return ""
    wake_m = re.match(r"^\s*(hey\s+(?:jarvis|armory|pixel)\s*[,:\-!\.]?\s*)(.*)$", raw, flags=re.I)
    prefix = wake_m.group(1) if wake_m else ""
    body = wake_m.group(2) if wake_m else raw
    norm = normalize_spoken_numbers(body)
    if not norm:
        return raw
    toks = norm.split()
    changed = False
    for idx in range(1, len(toks) - 1):
        if toks[idx] in ("to", "or"):
            prev_tok = toks[idx - 1]
            next_tok = toks[idx + 1]
            lead_tok = toks[idx - 2] if idx >= 2 else ""
            if lead_tok in _PROTECTED_BEFORE_TO:
                continue
            try:
                w = float(prev_tok)
                r = float(next_tok)
            except ValueError:
                continue
            if w >= 10.0 and r.is_integer() and 1.0 <= r <= 30.0:
                toks[idx] = "for"
                changed = True
    is_protected_nav = bool(
        re.match(r"^(?:go|jump|switch|move)\s+to\b", norm)
        or re.search(r"\bexercise\s+\d+\s*[a-z]?\b", norm)
    )
    converted_spoken = len(re.findall(r"\b\d+(?:\.\d+)?\b", norm)) > len(re.findall(r"\b\d+(?:\.\d+)?\b", body))
    if changed or (converted_spoken and not is_protected_nav):
        return f"{prefix}{' '.join(toks)}".strip()
    return raw


def has_oov_numeric_prefix(text: str, extra_vocab: Iterable[str] = ()) -> bool:
    """Return True when a bare numeric command has an out-of-vocabulary word before the first number (e.g. 'be 15 for 6')."""
    clean = re.sub(r"^\s*(?:hey\s+(?:jarvis|armory|pixel)\s*[,:\-!\.]?\s*)", "", str(text or ""), flags=re.I)
    clean = normalize_spoken_numbers(clean)
    if not clean or _STRUCTURAL_CMD_RE.search(clean):
        return False
    m = re.search(r"(?:^|\s)(\d+(?:\.\d+)?)(?:\s|$)", clean)
    if not m or m.start() <= 0:
        return False
    prefix = clean[:m.start()].strip()
    if not prefix:
        return False
    prefix_toks = re.findall(r"[a-z0-9]+", prefix.lower())
    if not (1 <= len(prefix_toks) <= 4):
        return False
    extra_set = {w.lower() for w in extra_vocab if w}
    allowed = _NUMERIC_ALLOWED_WORDS | extra_set
    for tok in prefix_toks:
        if tok in allowed or tok.isdigit() or re.fullmatch(r"[1-9][a-d]", tok):
            continue
        return True
    return False


def _normalize_acronym_tokens(clean: str) -> str:
    """Collapse spaced acronyms Parakeet splits ('p r' -> 'pr', 't v' -> 'tv') without altering numbers."""
    s = re.sub(r"\bp\.?\s+r\.?(?:'?e?d)?\b", lambda m: "prd" if m.group(0).lower().endswith("d") else "pr", clean)
    s = re.sub(r"\bt\.?\s+v\.?\b", "tv", s)
    return s


def looks_like_command(text: str, extra_vocab: Iterable[str] = ()) -> bool:
    """True when transcript looks like a real Armory command rather than a bare number / OOV prefix / music fragment."""
    clean = re.sub(r"^\s*(?:hey\s+(?:jarvis|armory|pixel)\s*[,:\-!\.]?\s*)", "", str(text or ""), flags=re.I)
    clean = _normalize_acronym_tokens(normalize_spoken_numbers(clean))
    if not clean:
        return False
    if has_oov_numeric_prefix(clean, extra_vocab=extra_vocab):
        return False
    nums = re.findall(r"\b\d+(?:\.\d+)?\b", clean)
    if len(set(nums)) >= 2:  # "320. 320." (stuttered music echo) is NOT two numbers
        return True
    if re.search(r"\b(?:for|by|x|times|did|got|hit|rpe|set|add|subtract)\s+\d+(?:\.\d+)?", clean):
        return True
    if re.search(
        r"\b(?:(?:next|previous|prev|go\s+to|jump\s+to|switch\s+to)\s+exercise"
        r"|(?:go|jump|switch|move)\s+to\s+(?:[1-9]\s*[a-d]|set\s+\d+)"
        r"|(?:add(?:\s+(?:a|1|one|another))?|(?:1|one)\s+more)\s+set"
        r"|go\s+back|(?:night|treadmill|movie|music|normal)\s+mode|(?:is|are)\s+here|just\s+got\s+here"
        r"|(?:start|begin)\s+(?:(?:the|a)\s+)?(?:hold|timer|countdown)"
        r"|(?:turn|switch|power|shut)\s+(?:on|off|down)"
        r"|(?:open|close)\s+up"
        r"|volume\s+(?:up|down)"
        r"|(?:next|previous|prev|skip)\s+(?:song|track|camera)"
        r"|(?:sound|system|health|status)\s+(?:check|report|status)"
        r"|(?:can|do)\s+you\s+hear\s+me"
        r"|(?:are\s+)?you\s+there)\b",
        clean,
    ):
        return True
    if re.fullmatch(r"[1-9]\s*[a-d]", clean):
        return True
    m_sec = re.fullmatch(r"(\d+(?:\.\d+)?)\s+(?:sec|secs|seconds?)", clean)
    if m_sec:
        return float(m_sec.group(1)) >= 5.0
    tokens = {t.strip(".") for t in clean.split() if t.strip(".")}
    return any(w in tokens for w in _CMD_WORDS)


_ALLOWED_REPETITION_WORDS = frozenset({"test", "testing"})


def is_repetition(text: str) -> bool:
    """Music/echo stutter like 'Yeah. Yeah. Yeah.' or 'Red. Red. Red.' (Whisper is very confident on these)."""
    toks = re.findall(r"[a-z0-9']+", str(text or "").lower())
    if not toks:
        return False
    uniq = set(toks)
    if uniq.issubset(_ALLOWED_REPETITION_WORDS):
        return False
    return len(toks) >= 3 and (len(uniq) / len(toks)) <= 0.34


def number_key(text: str) -> tuple[str, ...]:
    norm = normalize_spoken_numbers(text)
    return tuple(re.findall(r"\b\d+(?:\.\d+)?\b", norm))


_SIG_ARTICLES = frozenset({"the", "a", "an"})


def command_sig(text: str) -> tuple:
    """Group key preventing empty () == () false-agreement across non-numeric commands."""
    nums = number_key(text)
    if nums:
        return ("nums", nums)
    clean = re.sub(r"^\s*(?:hey\s+(?:jarvis|armory|pixel)\s*[,:\-!\.]?\s*)", "", str(text or ""), flags=re.I)
    norm = _normalize_acronym_tokens(normalize_spoken_numbers(clean))
    toks = norm.split()
    if len(toks) >= 2:
        stripped = [t for t in toks if t not in _SIG_ARTICLES]
        if stripped:
            toks = stripped
    return ("words", tuple(toks))


@dataclass
class Cand:
    src: str                     # base | small | mk1 | parakeet | pc_parakeet | pc | nlms | kim | kimboth
    text: str
    lp: float | None = None      # Whisper avg_logprob (closer to 0 = more confident); None for Parakeet
    ms: int = 0
    extra_vocab: frozenset[str] = field(default_factory=frozenset, repr=False)
    valid: bool = field(default=False)

    def __post_init__(self) -> None:
        self.text = str(self.text or "").strip()
        self.valid = bool(self.text) and not is_repetition(self.text) and looks_like_command(self.text, extra_vocab=self.extra_vocab)

    @property
    def eff_lp(self) -> float:
        if self.lp is not None:
            return float(self.lp)
        return -0.45 if self.src in PARAKEET_SOURCES else -0.60

    @property
    def score(self) -> float:
        return self.eff_lp + SRC_BONUS.get(self.src, 0.0)


@dataclass
class Decision:
    cand: Cand | None
    confident: bool
    reason: str
    agree: int = 0

    @property
    def text(self) -> str:
        return self.cand.text if self.cand else ""


def _active_weight_bonus(
    sig: tuple,
    active_weight: float | None,
    active_reps: int | None,
) -> float:
    """Gentle tie-breaker when >=2 valid candidates conflict on weight (never invents commands)."""
    if active_weight is None or active_weight <= 0 or not sig or sig[0] != "nums":
        return 0.0
    nums = sig[1]
    try:
        w = float(nums[0])
    except (IndexError, ValueError):
        return 0.0
    tol = max(15.0, 0.15 * float(active_weight))
    bonus = 0.0
    if abs(w - float(active_weight)) <= tol:
        bonus += 0.12
    if active_reps is not None and len(nums) >= 2:
        try:
            if abs(float(nums[1]) - float(active_reps)) <= 2:
                bonus += 0.04
        except ValueError:
            pass
    return bonus


_WAKE_PREFIX_RE = re.compile(r"^\s*hey\s+(?:jarvis|armory|pixel)\b", re.I)


def _whisper_silence_guarded(
    cand: Cand,
    *,
    parakeet_ran: bool,
    parakeet_valid: bool,
    parakeet_empty: bool = True,
    sig_agree_count: int = 1,
) -> bool:
    """True when a Whisper output is near-certain garbage (lp < -1.05) or a lone silence hallucination."""
    if cand.src in WHISPER_SOURCES and cand.lp is not None and float(cand.lp) < -1.05:
        return True
    if not parakeet_ran or parakeet_valid:
        return False
    if cand.src not in WHISPER_SOURCES:
        return False
    sig = command_sig(cand.text)
    if sig[0] == "words" and len(sig[1]) <= 2 and cand.eff_lp < LP_SILENCE_GUARD:
        if (
            not parakeet_empty
            and sig_agree_count >= 2
            and cand.eff_lp >= -0.75
            and _WAKE_PREFIX_RE.match(cand.text)
        ):
            return False
        return True
    return False


def decide(
    cands: Iterable[Cand],
    *,
    final: bool = False,
    is_halluc=None,
    active_weight: float | None = None,
    active_reps: int | None = None,
    has_pc_candidate: bool | None = None,
) -> Decision:
    """Pick the best candidate so far. ``confident=True`` means the caller may stop escalating."""
    all_cands = list(cands)
    parakeet_ran = any(c.src in PARAKEET_SOURCES for c in all_cands)
    parakeet_empty = parakeet_ran and all(not c.text for c in all_cands if c.src in PARAKEET_SOURCES)
    pc_checked = any(c.src in ("pc", "pc_parakeet") for c in all_cands) if has_pc_candidate is None else bool(has_pc_candidate)
    pool = [c for c in all_cands if c.text and not (is_halluc and is_halluc(c.text))]
    valid = [c for c in pool if c.valid]
    if not valid:
        return Decision(None, False, "no_valid_candidate")

    parakeet_valid = any(c.src in PARAKEET_SOURCES for c in valid)
    sig_non_garbage_srcs: dict[tuple, set[str]] = {}
    for c in valid:
        if c.eff_lp >= -0.75:
            sig_non_garbage_srcs.setdefault(command_sig(c.text), set()).add(c.src)

    filtered = [
        c for c in valid
        if not _whisper_silence_guarded(
            c,
            parakeet_ran=parakeet_ran,
            parakeet_valid=parakeet_valid,
            parakeet_empty=parakeet_empty,
            sig_agree_count=len(sig_non_garbage_srcs.get(command_sig(c.text), ())),
        )
    ]
    if not filtered:
        return Decision(None, False, "silence_guarded")

    groups: dict[tuple, list[Cand]] = {}
    for c in filtered:
        groups.setdefault(command_sig(c.text), []).append(c)

    apply_ctx = len(groups) > 1

    def gscore(sig: tuple, members: list[Cand]) -> float:
        srcs = {m.src for m in members}
        base = max(m.score for m in members) + AGREE_BONUS * (len(srcs) - 1)
        if apply_ctx:
            base += _active_weight_bonus(sig, active_weight, active_reps)
        return base

    ranked_items = sorted(groups.items(), key=lambda kv: gscore(kv[0], kv[1]), reverse=True)
    top_sig, top = ranked_items[0]
    top_srcs = {m.src for m in top}
    best = max(top, key=lambda m: m.score)
    n_agree = len(top_srcs)

    top_sc = gscore(top_sig, top)
    second_sc = gscore(ranked_items[1][0], ranked_items[1][1]) if len(ranked_items) > 1 else -9.0
    margin = top_sc - second_sc

    # Clipped leading-digit guard ('315' -> '15'/'115'): escalate to Stage 2 / PowerConf before locking an implausible weight.
    # Skip for explicit single-number reps-only commands ("For 12.", "Got 15.") which intentionally omit weight.
    is_reps_only = (
        top_sig[0] == "nums"
        and len(top_sig[1]) == 1
        and any(_REPS_ONLY_RE.match(c.text) for c in top)
    )
    if not final and not pc_checked and not is_reps_only and active_weight is not None and active_weight >= 80.0 and top_sig[0] == "nums":
        try:
            top_w = float(top_sig[1][0])
        except (IndexError, ValueError):
            top_w = None
        if top_w is not None and (top_w < 0.50 * float(active_weight) or top_w > 2.20 * float(active_weight)):
            ultra_conf = any(
                c.src in WHISPER_SOURCES and c.lp is not None and float(c.lp) >= -0.20
                for c in top
            )
            if not ultra_conf:
                return Decision(best, False, "implausible_weight_escalate", n_agree)

    if n_agree >= 2 and len(ranked_items) == 1:
        return Decision(best, True, "independent_agree", n_agree)

    if len(ranked_items) == 1:
        if top_srcs & PARAKEET_SOURCES:
            return Decision(best, True, "parakeet_single", n_agree)
        if best.src == "base":
            if best.eff_lp >= LP_BASE_OK:
                return Decision(best, True, "base_confident", n_agree)
        elif best.src in ("small", "mk1", "pc"):
            if best.eff_lp >= LP_OK:
                return Decision(best, True, f"{best.src}_confident", n_agree)
        elif best.src in AI_SOURCES:
            if best.eff_lp >= LP_AI_SINGLE:
                return Decision(best, True, f"{best.src}_single", n_agree)
        if final and best.eff_lp >= LP_REJECT:
            return Decision(best, True, f"final_best_effort_{best.src}", n_agree)
        return Decision(best, False, f"uncertain_{best.src}", n_agree)

    # Conflicting valid candidates
    if n_agree >= 2 and margin >= MARGIN_CONFIDENT:
        return Decision(best, True, "majority", n_agree)
    if margin >= MARGIN_CONFIDENT and (best.src in AI_SOURCES or best.src in PARAKEET_SOURCES):
        if best.src in PARAKEET_SOURCES:
            # Parakeet has no logprob confidence (lp=None); never let it blindly override a confident
            # Stage-1 Whisper command before Stage 2 (small.en) gets to break the tie 2-vs-1.
            runner_up = ranked_items[1][1]
            confident_whisper_rival = any(
                c.src in WHISPER_SOURCES and c.lp is not None and float(c.lp) >= -0.60
                for c in runner_up
            )
            if final or not confident_whisper_rival:
                return Decision(best, True, f"{best.src}_wins_conflict", n_agree)
        elif best.eff_lp >= LP_AI_SINGLE:
            return Decision(best, True, f"{best.src}_wins_conflict", n_agree)
    if (
        margin >= MARGIN_CONFIDENT
        and best.src == "base"
        and best.lp is not None
        and float(best.lp) >= -0.18
        and top_sig[0] != "nums"
    ):
        return Decision(best, True, "base_wins_conflict", n_agree)
    if final and best.eff_lp >= LP_REJECT:
        return Decision(best, True, "final_conflict_best", n_agree)
    return Decision(best, False, "conflict", n_agree)
