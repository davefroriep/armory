"""Unified "best-of-every-mic" voice arbiter for ArmoryClicker (MK1/MK2) and PowerConf (Hey Jarvis).

Pure logic (no audio / no models) so it can be unit-tested and replayed offline.

Staged ladder (stop at the first stage that is *confident* -> zero extra delay on normal sets):
  stage 1  MK1 solo (or PowerConf AEC text for Hey Jarvis)
  stage 2  NLMS(MK1,MK2)  +  Kim vocal-stripper(MK1)  [+ PowerConf third opinion]
  stage 3  Kim(MK1) & Kim(MK2) -> NLMS  (tie-breaker, loud music only)

Every candidate carries Whisper's avg log-prob.  Candidates that "look like real commands" are grouped by
their number sequence; independent agreement wins, otherwise trust is weighted by measured source reliability
(real 25-clip gym test: NLMS alone was wrong on 3/5 loud-music clips, Kim-class sources 5/5).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable

LP_OK = -0.68          # MK1/first-stage confidence needed to stop immediately
LP_AI_SINGLE = -0.75   # a lone AI-cleaned candidate may stop the ladder at this confidence
LP_REJECT = -1.00      # below this a lone candidate is not trusted at the final stage
AGREE_BONUS = 0.15
MARGIN_CONFIDENT = 0.10

# Reliability bonus added to avg_logprob when candidates disagree (higher = more trusted).
SRC_BONUS = {
    "mk1": 0.0,
    "pc": -0.05,
    "nlms": 0.0,
    "kim": 0.15,
    "kimboth": 0.25,
}
AI_SOURCES = frozenset({"kim", "kimboth"})

_CMD_WORDS = (
    "check", "recheck", "done", "next", "undo", "cancel", "skip",
    "record", "clip", "replay", "start", "stop", "pause", "resume",
    "sleep", "volume", "louder", "quieter", "mute", "unmute", "lights",
    "gym", "close", "open", "same", "repeat", "rest", "timer", "hype",
    "ready", "finish", "log",
    # amend / set-edit vocabulary (voiceParser.ts accepts these with a bare number)
    "change", "make", "weight", "reps", "rep", "amend", "last", "bodyweight",
    "hold", "seconds", "second", "exercise", "delete", "remove", "jump", "switch",
)


def looks_like_command(text: str) -> bool:
    """True when transcript looks like a real Armory command rather than a bare number / music fragment."""
    clean = re.sub(r"^\s*(?:hey\s+(?:jarvis|armory|pixel)\s*[,:\-!\.]?\s*)", "", str(text or ""), flags=re.I)
    clean = re.sub(r"[^\w\s.]", " ", clean.lower()).strip().rstrip(".")
    if not clean:
        return False
    nums = re.findall(r"\b\d+(?:\.\d+)?\b", clean)
    if len(set(nums)) >= 2:  # "320. 320." (stuttered music echo) is NOT two numbers
        return True
    if re.search(r"\b(?:for|rpe|set|add)\s+\d+(?:\.\d+)?", clean):
        return True
    tokens = {t.strip(".") for t in clean.split() if t.strip(".")}
    return any(w in tokens for w in _CMD_WORDS)


def is_repetition(text: str) -> bool:
    """Music/echo stutter like 'Yeah. Yeah. Yeah.' or 'Red. Red. Red.' (Whisper is very confident on these)."""
    toks = re.findall(r"[a-z0-9']+", str(text or "").lower())
    return len(toks) >= 3 and (len(set(toks)) / len(toks)) <= 0.34


def number_key(text: str) -> tuple[str, ...]:
    clean = re.sub(r"[^\w\s.]", " ", str(text or "").lower())
    return tuple(re.findall(r"\d+(?:\.\d+)?", clean))


@dataclass
class Cand:
    src: str                     # mk1 | pc | nlms | kim | kimboth
    text: str
    lp: float | None = None      # Whisper avg_logprob (closer to 0 = more confident)
    ms: int = 0
    valid: bool = field(default=False)

    def __post_init__(self) -> None:
        self.text = str(self.text or "").strip()
        self.valid = bool(self.text) and looks_like_command(self.text)

    @property
    def eff_lp(self) -> float:
        return -0.60 if self.lp is None else float(self.lp)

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


def decide(
    cands: Iterable[Cand],
    *,
    final: bool = False,
    is_halluc=None,
) -> Decision:
    """Pick the best candidate so far.  ``confident=True`` means the caller may stop escalating."""
    pool = [c for c in cands if c.text and not (is_halluc and is_halluc(c.text))]
    valid = [c for c in pool if c.valid]
    if not valid:
        return Decision(None, False, "no_valid_candidate")

    groups: dict[tuple[str, ...], list[Cand]] = {}
    for c in valid:
        groups.setdefault(number_key(c.text), []).append(c)

    def gscore(members: list[Cand]) -> float:
        srcs = {m.src for m in members}
        return max(m.score for m in members) + AGREE_BONUS * (len(srcs) - 1)

    ranked = sorted(groups.values(), key=gscore, reverse=True)
    top = ranked[0]
    top_srcs = {m.src for m in top}
    best = max(top, key=lambda m: m.score)
    n_agree = len(top_srcs)

    if n_agree >= 2 and len(ranked) == 1:
        return Decision(best, True, "independent_agree", n_agree)

    margin = gscore(top) - (gscore(ranked[1]) if len(ranked) > 1 else -9.0)

    if len(ranked) == 1:
        # single opinion
        if best.src == "mk1" or best.src == "pc":
            if best.eff_lp >= LP_OK:
                return Decision(best, True, f"{best.src}_confident", 1)
        elif best.src in AI_SOURCES:
            if best.eff_lp >= LP_AI_SINGLE:
                return Decision(best, True, f"{best.src}_single", 1)
        # NLMS alone is never enough (3/5 wrong on loud-music clips); needs Kim corroboration
        if final and best.eff_lp >= LP_REJECT:
            return Decision(best, True, f"final_best_effort_{best.src}", 1)
        return Decision(best, False, f"uncertain_{best.src}", 1)

    # conflicting valid candidates
    if n_agree >= 2 and margin >= MARGIN_CONFIDENT:
        return Decision(best, True, "majority", n_agree)
    if margin >= MARGIN_CONFIDENT and best.src in AI_SOURCES and best.eff_lp >= LP_AI_SINGLE:
        return Decision(best, True, "ai_wins_conflict", 1)
    if final and best.eff_lp >= LP_REJECT:
        return Decision(best, True, "final_conflict_best", n_agree)
    return Decision(best, False, "conflict", n_agree)
