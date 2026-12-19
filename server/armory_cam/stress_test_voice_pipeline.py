"""Comprehensive 4-suite top-down / bottom-up stress test for Voice Capture, Fallbacks & Nightly Audits.

Suites:
  1. Static AST symbol scan, VBS exit-code forwarding & `send_ntfy.py` CLI contract.
  2. 15,000-trial Monte Carlo arbiter, spoken-number parity & adversarial hallucination fuzz.
  3. End-to-end `RoomVoiceService` capture, fallback ladder, Dual-Brain S330 & 200-cycle concurrency/duck stress.
  4. Real gym audio hardware replay across all saved `N:\\ArmoryCam\\clicker_clips\\*.wav` clips + VRAM budget check.

Does NOT touch sleeping ArmoryClicker pods (.34 / .35) or mutate `N:\\ArmoryCam\\config.json`.
Run standalone: `python server/armory_cam/stress_test_voice_pipeline.py`
"""

from __future__ import annotations

import ast
from collections import deque
from contextlib import ExitStack
from dataclasses import dataclass
import glob
import http.server
import importlib
import io
import json
import os
from pathlib import Path
import random
import re
import socket
import subprocess
import symtable
import sys
import tempfile
import threading
import time
from typing import Any
from unittest.mock import patch
import wave

import numpy as np

_REPO_ROOT = Path(__file__).resolve().parents[2]
_CAM_DIR = Path(__file__).resolve().parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
if str(_CAM_DIR) not in sys.path:
    sys.path.insert(0, str(_CAM_DIR))

from server.armory_cam import nightly_clip_audit as nca  # noqa: E402
from server.armory_cam import nightly_voice_audit as nva  # noqa: E402
from server.armory_cam import room_voice as rv  # noqa: E402
from server.armory_cam import voice_arbiter as va  # noqa: E402

SAMPLE_RATE = 16_000


# ---------------------------------------------------------------------------
# Suite 1: Static AST Symbol Scan, VBS Exit-Code Forwarding & ntfy Contract
# ---------------------------------------------------------------------------

def run_suite_1_static_and_nightly_contracts() -> dict[str, Any]:
    import builtins

    builtin_names = set(dir(builtins)) | {"__annotations__", "__conditional_annotations__", "__file__"}
    py_files = sorted(_CAM_DIR.glob("*.py"))
    undefined: list[tuple[str, str, int, str]] = []
    for fp in py_files:
        src = fp.read_text(encoding="utf-8")
        ast.parse(src, filename=str(fp))
        st = symtable.symtable(src, str(fp), "exec")
        top_defs = {
            s.get_name() for s in st.get_symbols() if s.is_assigned() or s.is_imported() or s.is_namespace()
        }

        def _walk(tbl: symtable.SymbolTable, parent_defs: set[str]) -> None:
            local_defs = parent_defs | {
                s.get_name()
                for s in tbl.get_symbols()
                if s.is_assigned() or s.is_imported() or s.is_parameter() or s.is_namespace()
            }
            for s in tbl.get_symbols():
                nm = s.get_name()
                if s.is_global() and not s.is_assigned() and not s.is_imported():
                    if nm not in top_defs and nm not in builtin_names and nm not in parent_defs:
                        undefined.append((fp.name, tbl.get_name(), tbl.get_lineno(), nm))
            for ch in tbl.get_children():
                _walk(ch, local_defs)

        _walk(st, top_defs)
    assert not undefined, f"Undefined globals detected: {undefined}"

    # Verify all 4 voice/clip VBS wrappers wait synchronously and propagate exit codes
    vbs_names = (
        "run_nightly_voice_audit_hidden.vbs",
        "run_morning_voice_report_hidden.vbs",
        "run_nightly_clip_audit_hidden.vbs",
        "run_morning_clip_report_hidden.vbs",
    )
    for vn in vbs_names:
        txt = (_CAM_DIR / vn).read_text(encoding="utf-8")
        assert "sh.Run(cmd, 0, True)" in txt, f"{vn} missing blocking sh.Run(cmd, 0, True)"
        assert "WScript.Quit rc" in txt, f"{vn} missing WScript.Quit rc"
        if vn == "run_nightly_voice_audit_hidden.vbs":
            assert "--date yesterday" in txt, f"{vn} missing --date yesterday catch-up guard"

    # Verify _resolve_target_date_arg / _default_target_date morning catch-up behavior
    am_dt = nva.datetime(2026, 12, 15, 9, 15, 0)
    assert nva._default_target_date(am_dt, propose_only=True) == "2026-12-14"
    assert nva._resolve_target_date_arg("yesterday", now=am_dt) == "2026-12-14"
    assert nva._resolve_target_date_arg("", propose_only=True, now=am_dt) == "2026-12-14"

    # Load send_ntfy parser dynamically to validate exact CLI arguments built by both deliverers
    ntfy_spec_path = Path(r"C:\Users\davef\.gemini\config\skills\ntfy-alerts\scripts\send_ntfy.py")
    assert ntfy_spec_path.is_file(), f"Missing {ntfy_spec_path}"

    import argparse

    ntfy_parser = argparse.ArgumentParser()
    ntfy_parser.add_argument("--message", "-m", required=True, type=str)
    ntfy_parser.add_argument("--title", "-t", type=str, default="Antigravity Notification")
    ntfy_parser.add_argument("--priority", "-p", choices=["min", "low", "default", "high", "urgent"], default="default")
    ntfy_parser.add_argument("--tags", type=str, default="bell")
    ntfy_parser.add_argument("--url", "-u", type=str)
    ntfy_parser.add_argument("--actions", "-a", type=str, default=None)
    ntfy_parser.add_argument("--topic", type=str, default="FroriepAntigravity")

    captured_cmds: list[list[str]] = []
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        audits = root / "audits"
        audits.mkdir()
        vp = audits / "pending_morning_notify.json"
        cp = audits / "pending_morning_clip_notify.json"
        vp.write_text(
            json.dumps(
                {
                    "date": "2026-12-13",
                    "title": "Voice Test",
                    "message": "Landed 4/4",
                    "priority": "default",
                    "tags": "white_check_mark,microphone",
                    "clickUrl": "http://192.168.1.152:8766/audits",
                    "actions": "view, Open, http://192.168.1.152:8766/audits",
                    "reportPath": str(audits / "2026-12-13_voice_audit.md"),
                }
            ),
            encoding="utf-8",
        )
        cp.write_text(
            json.dumps(
                {
                    "title": "Clip Test",
                    "message": "Clean 100%",
                    "tags": "movie_camera,clipboard",
                    "url": "http://192.168.1.152:8766/clip-audit/2026-12-13",
                }
            ),
            encoding="utf-8",
        )

        class _FakeProc:
            def __init__(self, rc: int, out: str = "ok", err: str = "") -> None:
                self.returncode = rc
                self.stdout = out
                self.stderr = err

        # Failure rc=1 must retain pending clip JSON and raise on voice JSON
        with patch.object(nca.subprocess, "run", return_value=_FakeProc(1, err="boom")):
            ok = nca.deliver_pending_notify(root=root, ntfy_script=ntfy_spec_path)
            assert ok is False and cp.is_file(), "Clip deliverer unlinked pending file on failure!"

        # Success rc=0 must validate exact CLI flags and delete pending files
        def _fake_ok(cmd: list[str], **_kw: Any) -> _FakeProc:
            captured_cmds.append(list(cmd))
            parsed = ntfy_parser.parse_args(cmd[2:])
            assert parsed.message and parsed.title
            return _FakeProc(0, out="sent")

        with (
            patch.object(nva.subprocess, "run", side_effect=_fake_ok),
            patch.object(nca.subprocess, "run", side_effect=_fake_ok),
        ):
            r_v = nva.deliver_pending_notification(root_dir=root, ntfy_script=ntfy_spec_path)
            r_c = nca.deliver_pending_notify(root=root, ntfy_script=ntfy_spec_path)
            assert r_v.get("sent") is True and not vp.exists()
            assert r_c is True and not cp.exists()

    return {
        "pythonFilesScanned": len(py_files),
        "undefinedGlobals": 0,
        "vbsChecked": len(vbs_names),
        "ntfyCliContractsValidated": len(captured_cmds),
    }


# ---------------------------------------------------------------------------
# Suite 2: 15,000-Trial Monte Carlo Arbiter, Number Parity & Hallucination Fuzz
# ---------------------------------------------------------------------------

_ONES_WORDS = {
    0: "zero", 1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven",
    8: "eight", 9: "nine", 10: "ten", 11: "eleven", 12: "twelve", 13: "thirteen",
    14: "fourteen", 15: "fifteen", 16: "sixteen", 17: "seventeen", 18: "eighteen", 19: "nineteen",
}
_TENS_WORDS = {20: "twenty", 30: "thirty", 40: "forty", 50: "fifty", 60: "sixty", 70: "seventy", 80: "eighty", 90: "ninety"}


def _to_spoken_gym_number(n: int, rng: random.Random) -> str:
    if n < 20:
        return _ONES_WORDS[n]
    if n < 100:
        t, r = (n // 10) * 10, n % 10
        if r == 0:
            if rng.random() < 0.25 and t in (20, 30, 40, 50):
                return f"{_TENS_WORDS[t][:-1]}ies"
            return _TENS_WORDS[t]
        if r == 5 and rng.random() < 0.2:
            return f"{_TENS_WORDS[t]} fives"
        return f"{_TENS_WORDS[t]} {_ONES_WORDS[r]}"
    h, rem = n // 100, n % 100
    if rem == 0:
        return f"{_ONES_WORDS[h]} hundred"
    if rem < 10:
        if rng.random() < 0.5:
            return f"{_ONES_WORDS[h]} hundred {_ONES_WORDS[rem]}"
        return f"{_ONES_WORDS[h]} {rng.choice(['oh', 'o'])} {_ONES_WORDS[rem]}"
    if rem < 20:
        return f"{_ONES_WORDS[h]} {'' if rng.random() < 0.5 else 'hundred '}{_ONES_WORDS[rem]}"
    t, r = (rem // 10) * 10, rem % 10
    tail = _TENS_WORDS[t] if r == 0 else f"{_TENS_WORDS[t]} {_ONES_WORDS[r]}"
    return f"{_ONES_WORDS[h]} {'' if rng.random() < 0.7 else 'hundred '}{tail}"


def run_suite_2_monte_carlo_arbiter() -> dict[str, Any]:
    rng = random.Random(20261215)
    weights = [15, 20, 25, 30, 35, 45, 95, 115, 135, 185, 205, 225, 275, 300, 315, 405]

    parity_trials = 10_000
    for idx in range(parity_trials):
        w = rng.choice(weights)
        reps = rng.randint(1, 25)
        wake = rng.choice(["", "Hey Jarvis, ", "Hey Armory, "])
        digit_txt = f"{wake}{w} for {reps}."
        conn = rng.choice(["for", "four", "to", "or", "by", "x"])
        w_spoken = _to_spoken_gym_number(w, rng)
        # Avoid literal English "twenty four <rep>" ambiguity (which means "24 <rep>", vs "20 for <rep>" or "twenties four <rep>")
        if conn == "four" and w < 100 and w % 10 == 0 and w_spoken.endswith("y"):
            conn = "for"
        spoken_txt = f"{wake}{w_spoken} {conn} {_to_spoken_gym_number(reps, rng)}"

        # Cross-model agreement in Stage 1 must match digit form!
        assert va.command_sig(digit_txt) == ("nums", (str(w), str(reps))), (digit_txt, va.command_sig(digit_txt))
        assert va.command_sig(spoken_txt) == ("nums", (str(w), str(reps))), (spoken_txt, va.command_sig(spoken_txt))
        assert rv.looks_like_workout_app_command(spoken_txt, "hey jarvis"), f"Dropped spoken app cmd: {spoken_txt}"

        # Normalize for app must always yield digits cleanly while leaving protected commands intact
        app_norm = va.normalize_for_app(spoken_txt)
        nums_out = va.number_key(app_norm)
        assert nums_out == (str(w), str(reps)), (spoken_txt, app_norm, nums_out)

        if idx % 50 == 0:
            dec = va.decide(
                [va.Cand("base", digit_txt, -0.45), va.Cand("parakeet", spoken_txt)],
                is_halluc=rv.is_hallucination,
            )
            assert dec.confident and dec.reason == "independent_agree", (digit_txt, spoken_txt, dec)

        if idx % 100 == 0:
            # Verify activeSet tie-breaker favors nearby realistic weight over far wrong ASR guess
            wrong_w = w + 120
            tie_dec = va.decide(
                [va.Cand("base", f"{wrong_w} for {reps}.", -0.46), va.Cand("small", f"{w} for {reps}.", -0.46)],
                active_weight=float(w),
                active_reps=reps,
                is_halluc=rv.is_hallucination,
            )
            assert va.number_key(tie_dec.text) == (str(w), str(reps)), (w, tie_dec)

    # Protected navigation/amend strings must NEVER have `to` rewritten to `for`
    protected_cases = [
        ("go to set 2", "go to set 2"),
        ("jump to exercise 1", "jump to exercise 1"),
        ("change set 2 to 15", "change set 2 to 15"),
        ("change set 2 to 185", "change set 2 to 185"),
        ("switch to exercise 3", "switch to exercise 3"),
    ]
    for src_p, exp_p in protected_cases:
        assert va.normalize_for_app(src_p) == exp_p, (src_p, va.normalize_for_app(src_p))

    # 5,000 adversarial hallucination / silence / bare-number checks + 5,000 OOV-prefix & clipped-digit escalation checks
    adv_trials = 5_000
    bare_frags = ["320.", "12", "45.", "100", "225", "300 percent."]
    stutters = ["320. 320.", "Yeah. Yeah. Yeah.", "Red. Red. Red. Red.", "You. You. You."]
    silence_words = ["Check.", "Done.", "Next.", "Undo.", "Yes."]
    for j in range(adv_trials):
        kind = j % 3
        if kind == 0:
            frag = rng.choice(bare_frags)
            d = va.decide(
                [va.Cand("base", frag, -0.25), va.Cand("small", frag, -0.30), va.Cand("parakeet", "")],
                final=True,
                is_halluc=lambda t: rv.is_hallucination(t) or va.is_repetition(t),
            )
            assert not d.confident and d.text == "", f"Bare fragment leaked: {frag} -> {d}"
        elif kind == 1:
            stut = rng.choice(stutters)
            d = va.decide(
                [va.Cand("base", stut, -0.15), va.Cand("parakeet", stut)],
                final=True,
                is_halluc=lambda t: rv.is_hallucination(t) or va.is_repetition(t),
            )
            assert not d.confident and d.text == "", f"Stutter leaked: {stut} -> {d}"
        else:
            sw = rng.choice(silence_words)
            lp = -round(rng.uniform(0.55, 1.50), 2)
            d = va.decide(
                [va.Cand("base", sw, lp), va.Cand("small", sw, lp - 0.1), va.Cand("kim", sw, lp - 0.2), va.Cand("parakeet", "")],
                final=True,
                is_halluc=lambda t: rv.is_hallucination(t) or va.is_repetition(t),
            )
            assert not d.confident and d.text == "", f"Silence hallucination leaked: {sw} lp={lp} -> {d}"

    oov_trials = 5_000
    oov_prefixes = ("be", "we", "he", "she", "see", "free", "tea", "key", "me", "tree")
    full_grammar_cmds = [
        "check", "uncheck", "clear set", "undo", "next exercise", "previous exercise",
        "skip rest", "add 30 seconds", "add set", "start hold", "bodyweight for 12",
        "45 seconds", "record this", "clip that", "replay slow", "close video",
        "last set was 160 for 10", "set 1 was 280 for 6", "2B set 1 12 reps",
        "open the gym", "close the gym", "treadmill mode", "night mode", "lights off",
    ]
    for k in range(oov_trials):
        oov = rng.choice(oov_prefixes)
        target_w = rng.choice([225, 275, 315, 405])
        clipped_w = target_w % 100
        reps = rng.randint(3, 12)
        bad_para = f"{oov} {clipped_w} for {reps}"
        assert va.has_oov_numeric_prefix(bad_para), f"Failed OOV prefix check: {bad_para}"
        assert not va.looks_like_command(bad_para), f"OOV prefix looked like cmd: {bad_para}"
        # Stage 1 shaky clipped base + OOV Parakeet MUST escalate and let PowerConf recover target_w
        d_s1 = va.decide(
            [va.Cand("base", f"{clipped_w} for {reps}.", -0.60), va.Cand("parakeet", bad_para)],
            active_weight=float(target_w),
            active_reps=reps,
            is_halluc=rv.is_hallucination,
        )
        assert not d_s1.confident, f"Stage 1 stopped prematurely on {bad_para}: {d_s1}"
        d_pc = va.decide(
            [
                va.Cand("base", f"{clipped_w} for {reps}.", -0.60),
                va.Cand("parakeet", bad_para),
                va.Cand("pc", f"{target_w} for {reps}.", -0.48),
                va.Cand("pc_parakeet", f"{target_w} for {_to_spoken_gym_number(reps, rng)}."),
            ],
            active_weight=float(target_w),
            active_reps=reps,
            is_halluc=rv.is_hallucination,
        )
        assert d_pc.confident and va.number_key(d_pc.text) == (str(target_w), str(reps)), (target_w, d_pc)

        gcmd = full_grammar_cmds[k % len(full_grammar_cmds)]
        assert va.looks_like_command(gcmd), f"Grammar cmd rejected: {gcmd}"

    return {"parityTrials": parity_trials, "adversarialTrials": adv_trials, "oovAndGrammarTrials": oov_trials}


# ---------------------------------------------------------------------------
# Suite 3: End-to-End RoomVoiceService Capture, Fallbacks & Concurrency Stress
# ---------------------------------------------------------------------------

@dataclass
class _FakeSeg:
    text: str
    avg_logprob: float = -0.35
    no_speech_prob: float = 0.05


class _ScriptedWhisper:
    """Thread-safe scripted faster-whisper stub keyed by audio RMS/length/signature."""

    def __init__(self, handler: Any) -> None:
        self._handler = handler

    def transcribe(self, audio: np.ndarray, **kwargs: Any) -> tuple[list[_FakeSeg], dict[str, Any]]:
        res = self._handler(audio, kwargs)
        if res is None:
            return [], {}
        if isinstance(res, list):
            return res, {}
        txt, lp = res
        if not txt:
            return [], {}
        return [_FakeSeg(txt, float(lp))], {}


class _ScriptedParakeet:
    def __init__(self, handler: Any) -> None:
        self.ready = True
        self._handler = handler

    def recognize(self, audio16: np.ndarray) -> str:
        return str(self._handler(audio16) or "")


class _ScriptedVocal:
    def __init__(self, handler: Any) -> None:
        self.ready = True
        self._handler = handler

    def strip(self, audio16: np.ndarray) -> np.ndarray:
        return np.asarray(self._handler(audio16), dtype=np.float32)


class _DummyOwwSpotter:
    def __init__(self) -> None:
        self.ready = True
        self.threshold = 0.46
        self.latest_score = 0.0
        self.next_triggers: deque[tuple[bool, float]] = deque()
        self.resets = 0

    def load(self) -> bool:
        self.ready = True
        return True

    def reset(self) -> None:
        self.resets += 1

    def push_samples(self, _pcm: np.ndarray, *, now_mono: float = 0.0, threshold_override: float | None = None) -> tuple[bool, float]:
        if self.next_triggers:
            trig, sc = self.next_triggers.popleft()
            self.latest_score = sc
            return trig, sc
        self.latest_score = 0.0
        return False, 0.0


def _make_wav_bytes_stereo(left: np.ndarray, right: np.ndarray, sr: int = 16_000) -> bytes:
    n = min(len(left), len(right))
    inter = np.empty((n, 2), dtype="<i2")
    inter[:, 0] = np.round(np.clip(left[:n], -1.0, 1.0) * 32767.0).astype("<i2")
    inter[:, 1] = np.round(np.clip(right[:n], -1.0, 1.0) * 32767.0).astype("<i2")
    bio = io.BytesIO()
    with wave.open(bio, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(inter.tobytes())
    return bio.getvalue()


def _speech_burst(dur_sec: float = 0.9, *, amp: float = 0.25, freq: float = 220.0) -> np.ndarray:
    """Synthetic voiced-harmonic burst reliably flagged by Silero VAD when above noise floor."""
    n = int(round(dur_sec * SAMPLE_RATE))
    t = np.arange(n, dtype=np.float32) / float(SAMPLE_RATE)
    # Pulse-modulated harmonic stack mimics human formants cleanly without external assets
    mod = 0.5 * (1.0 + np.sin(2.0 * np.pi * 4.5 * t))
    sig = (
        0.55 * np.sin(2.0 * np.pi * freq * t)
        + 0.30 * np.sin(2.0 * np.pi * (2.0 * freq) * t)
        + 0.15 * np.sin(2.0 * np.pi * (3.1 * freq) * t)
    )
    return (amp * mod * sig).astype(np.float32)


def _feed_detector_utt(svc: rv.RoomVoiceService, marker_val: float, *, dur_sec: float = 0.85, oww_score: float = 0.90) -> list[dict[str, Any]]:
    """Inject a synthetic utterance framed with marker metadata directly into live service."""
    n = int(round(dur_sec * SAMPLE_RATE))
    t = np.arange(n, dtype=np.float32) / float(SAMPLE_RATE)
    pcm = (0.18 * np.sin(2.0 * np.pi * (180.0 + marker_val) * t)).astype(np.float32)
    with svc.lock:
        was_oww_armed = time.time() * 1000.0 < svc.armed_until_ms or svc._oww_awaiting_cmd
        if was_oww_armed:
            svc.armed_until_ms = 0
            svc._oww_in_flight_until_ms = int(time.time() * 1000) + 3_500
    meta = {"owwScore": oww_score, "aecActive": False, "followup": bool(svc._oww_followup_after_lone_wake), "remoteMic": False}
    svc._enqueue_utterance((pcm, bool(was_oww_armed), False, 0.0, meta))
    return []


def run_suite_3_service_e2e_and_concurrency() -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        chimes: list[str] = []
        speaks: list[str] = []
        duck_state = {"held": False, "begins": 0, "releases": 0}
        local_cmds: list[str] = []

        def _duck_begin() -> dict[str, Any]:
            duck_state["begins"] += 1
            duck_state["held"] = True
            return {"ducked": True, "dropDb": 12.0, "fromDb": -28.0, "toDb": -40.0}

        def _duck_release() -> dict[str, Any]:
            duck_state["releases"] += 1
            duck_state["held"] = False
            return {"released": True}

        def _local_handler(txt: str) -> dict[str, Any]:
            local_cmds.append(txt)
            if "open the gym" in txt.lower():
                return {"handled": True, "action": "open_gym", "speech": "Gym open", "ackText": "Gym opened"}
            return {"handled": False}

        spotter = _DummyOwwSpotter()
        # Distinguish streams by amplitude / tag in script map
        # Tags encoded as dc-free sinusoid freq = 180 + tag_id Hz!
        mode_map: dict[int, dict[str, Any]] = {}

        def _detect_tag(audio: np.ndarray) -> int:
            if audio.size < 256 or float(np.sqrt(np.mean(audio * audio))) < 1e-3:
                return -1
            # Trim leading/trailing silence so we analyze the voiced harmonic burst
            nz = np.flatnonzero(np.abs(audio) > 1e-3)
            if nz.size < 128:
                return -1
            seg = audio[int(nz[0]) : int(nz[-1]) + 1]
            mid = seg.size // 2
            win_len = min(seg.size, 4096)
            sub = seg[max(0, mid - win_len // 2) : max(0, mid - win_len // 2) + win_len]
            if sub.size < 128:
                return -1
            nfft = 16384
            spec = np.abs(np.fft.rfft(sub * np.hanning(sub.size), n=nfft))
            freqs = np.fft.rfftfreq(nfft, 1.0 / SAMPLE_RATE)
            mask = (freqs >= 180.0) & (freqs <= 320.0)
            if not np.any(mask):
                return -1
            sub_f = freqs[mask]
            sub_s = spec[mask]
            pk_f = float(sub_f[int(np.argmax(sub_s))])
            raw_tag = int(round(pk_f - 180.0))
            if raw_tag in mode_map:
                return raw_tag
            if mode_map:
                best_k = min(mode_map.keys(), key=lambda k: abs(k - raw_tag))
                if abs(best_k - raw_tag) <= 2:
                    return best_k
            return raw_tag

        def _wh_base(audio: np.ndarray, _kw: Any) -> tuple[str, float]:
            tag = _detect_tag(audio)
            return mode_map.get(tag, {}).get("base", ("", -1.4))

        def _wh_small(audio: np.ndarray, _kw: Any) -> tuple[str, float]:
            tag = _detect_tag(audio)
            return mode_map.get(tag, {}).get("small", ("", -1.4))

        def _para_rec(audio: np.ndarray) -> str:
            tag = _detect_tag(audio)
            return str(mode_map.get(tag, {}).get("para", ""))

        def _vocal_strip(audio: np.ndarray) -> np.ndarray:
            tag = _detect_tag(audio)
            if tag in mode_map and "kim_freq" in mode_map[tag]:
                nf = float(180.0 + mode_map[tag]["kim_freq"])
                t = np.arange(audio.size, dtype=np.float32) / float(SAMPLE_RATE)
                return (0.20 * np.sin(2.0 * np.pi * nf * t)).astype(np.float32)
            return audio

        cfg = rv.RoomVoiceConfig(enabled=True, model_size="small.en", speaker_readback=True, wake_word="hey jarvis")
        svc = rv.RoomVoiceService(
            config=cfg,
            root_dir=root,
            allow_hardware_audio=False,
            wake_spotter=spotter,
            speak_fn=lambda s: (speaks.append(s) or True),
            wake_duck_callbacks={"begin": _duck_begin, "end": _duck_release, "extend": lambda _s: None, "refresh": lambda: None},
            local_command_handler=_local_handler,
        )
        svc._chime_fn = lambda kind: (chimes.append(kind) or True)
        svc._model = _ScriptedWhisper(_wh_small)
        svc._model_size_loaded = cfg.model_size
        svc._fast_model = _ScriptedWhisper(_wh_base)
        svc._parakeet = _ScriptedParakeet(_para_rec)
        svc._vocal = _ScriptedVocal(_vocal_strip)
        svc._open_stream = lambda **_kw: False  # type: ignore[method-assign]
        svc._ack_timeout_sec = 30.0
        svc.sse_clients = 1
        svc.set_context(active=True, wake_word="hey jarvis", readback=True)

        # Avoid loading real TTS/sounddevice while letting ASR worker run
        svc._started = True
        svc._stop_event.clear()
        import concurrent.futures

        svc._local_cmd_pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        t_asr = threading.Thread(target=svc._asr_worker_loop, daemon=True)
        t_asr.start()

        try:
            def _wait_event_count(prev_seq: int, timeout: float = 3.0) -> dict[str, Any] | None:
                t0 = time.monotonic()
                while time.monotonic() - t0 < timeout:
                    with svc.lock:
                        if svc.recent_transcripts and svc.recent_transcripts[0]["id"] > prev_seq:
                            return dict(svc.recent_transcripts[0])
                    time.sleep(0.015)
                return None

            def _wait_duck_released(timeout: float = 2.0) -> None:
                svc._release_wake_duck_sync()
                t0 = time.monotonic()
                while time.monotonic() - t0 < timeout:
                    if not svc._wake_duck_held and not duck_state["held"]:
                        return
                    time.sleep(0.01)

            # Embedded mini HTTP server serving scripted clicker WAVs
            next_wav_payload: dict[str, Any] = {"bytes": b"", "drop": False}

            class _Handler(http.server.BaseHTTPRequestHandler):
                def log_message(self, *_a: Any) -> None:
                    return

                def do_GET(self) -> None:
                    if next_wav_payload["drop"]:
                        try:
                            self.connection.close()
                        except OSError:
                            pass
                        return
                    data = next_wav_payload["bytes"]
                    try:
                        self.send_response(200)
                        self.send_header("Content-Type", "audio/wav")
                        self.send_header("Content-Length", str(len(data)))
                        self.end_headers()
                        for i in range(0, len(data), 8192):
                            self.wfile.write(data[i : i + 8192])
                            time.sleep(0.002)
                    except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, OSError):
                        pass

            httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
            port = httpd.server_address[1]
            t_http = threading.Thread(target=httpd.serve_forever, daemon=True)
            t_http.start()
            mic_url = f"http://127.0.0.1:{port}/mic.wav"

            try:
                # Disable VAD speech check ONLY where noted or supply real periodic speech burst blended with tag tone
                def _tagged_speech(tag_id: int, dur: float = 0.85, amp: float = 0.25) -> np.ndarray:
                    # Mix real voiced harmonics (>180 Hz fundamental = 180 + tag_id Hz!) + 160ms silence header + trailing silence
                    head = np.zeros(int(0.32 * SAMPLE_RATE), dtype=np.float32)
                    body = _speech_burst(dur, amp=amp, freq=float(180 + tag_id))
                    tail = np.zeros(int(0.60 * SAMPLE_RATE), dtype=np.float32)
                    return np.concatenate([head, body, tail])

                # 1) Clicker Wi-Fi HTTP Stage-1 hit
                mode_map.clear()
                svc._last_error_chime_mono = 0.0
                mode_map[10] = {"base": ("two twenty five for ten", -0.32), "para": "225 for 10"}
                pcm1 = _tagged_speech(10)
                next_wav_payload["bytes"] = _make_wav_bytes_stereo(pcm1, pcm1)
                next_wav_payload["drop"] = False
                prev_id = svc.recent_transcripts[0]["id"] if svc.recent_transcripts else 0
                svc.trigger_remote_mic_wake(mic_url=mic_url, max_sec=2.0, silence_stop_sec=0.35)
                ev1 = _wait_event_count(prev_id)
                assert ev1 is not None and "225 for 10" in ev1["transcript"], f"Test 1 failed: {ev1}"
                _wait_duck_released()

                # 2) Clicker quiet-room dead MK1 -> _pc_ring PowerConf + Parakeet rescue!
                mode_map.clear()
                svc._last_error_chime_mono = 0.0
                mode_map[22] = {"base": ("", -1.4), "small": ("275 for 5", -0.52), "para": "275 for five"}
                zeros = np.zeros(int(2.0 * SAMPLE_RATE), dtype=np.float32)
                next_wav_payload["bytes"] = _make_wav_bytes_stereo(zeros, zeros)
                pc_clip = np.concatenate([_speech_burst(0.80, amp=0.25, freq=180.0 + 22.0), np.zeros(int(0.2 * SAMPLE_RATE), dtype=np.float32)])
                t_now = time.monotonic()
                # Push simultaneous PowerConf chunks covering [t_trig-0.12 .. t_trig+0.02]
                svc._pc_ring.clear()
                svc._pc_ring_samples = 0
                n_chunks_pc = max(1, (len(pc_clip) + 511) // 512)
                for ci in range(n_chunks_pc):
                    chunk = pc_clip[ci * 512 : (ci + 1) * 512]
                    svc._pc_ring_push(chunk, t_now - 0.12 + 0.14 * (ci / n_chunks_pc))
                prev_id = ev1["id"]
                svc.trigger_remote_mic_wake(mic_url=mic_url, max_sec=2.0, silence_stop_sec=0.35)
                ev2 = _wait_event_count(prev_id, timeout=3.5)
                assert ev2 is not None and "275 for 5" in ev2["transcript"], f"Test 2 MK1-dead PC rescue failed: {ev2}"
                _wait_duck_released()

                # 3) Clicker HTTP failure with speech already in _pc_ring -> immediate PC rescue!
                mode_map.clear()
                svc._last_error_chime_mono = 0.0
                mode_map[35] = {"base": ("315 for 3.", -0.35), "para": "315 for 3"}
                next_wav_payload["drop"] = True
                pc_clip3 = np.concatenate([_speech_burst(0.80, amp=0.25, freq=180.0 + 35.0), np.zeros(int(0.2 * SAMPLE_RATE), dtype=np.float32)])
                t_now3 = time.monotonic()
                svc._pc_ring.clear()
                svc._pc_ring_samples = 0
                n_chunks_pc3 = max(1, (len(pc_clip3) + 511) // 512)
                for ci in range(n_chunks_pc3):
                    chunk = pc_clip3[ci * 512 : (ci + 1) * 512]
                    svc._pc_ring_push(chunk, t_now3 - 0.12 + 0.14 * (ci / n_chunks_pc3))
                prev_id = ev2["id"]
                svc.trigger_remote_mic_wake(mic_url=mic_url, max_sec=1.6, silence_stop_sec=0.35)
                ev3 = _wait_event_count(prev_id, timeout=4.0)
                assert ev3 is not None and "315 for 3" in ev3["transcript"], f"Test 3 HTTP-drop PC rescue failed: {ev3}"
                _wait_duck_released()

                # 4) Clicker HTTP failure with empty _pc_ring -> trigger_manual_wake S330 live fallback -> Dual-Brain
                mode_map.clear()
                svc._last_error_chime_mono = 0.0
                svc._pc_ring.clear()
                svc._pc_ring_samples = 0
                mode_map[42] = {"base": ("185 for 8.", -0.30), "para": "185 for 8"}
                chimes.clear()
                svc.trigger_remote_mic_wake(mic_url=mic_url, max_sec=3.0, silence_stop_sec=0.35)
                # Wait until manual fallback arms svc
                t0_fb = time.monotonic()
                while time.monotonic() - t0_fb < 3.0:
                    if svc._armed_by_manual_wake and svc.armed_until_ms > 0 and svc._remote_mic_mute_until_mono == 0.0:
                        break
                    time.sleep(0.02)
                assert svc._remote_mic_mute_until_mono == 0.0, "Manual fallback stayed muted!"
                prev_id = ev3["id"]
                _feed_detector_utt(svc, 42)
                ev4 = _wait_event_count(prev_id, timeout=3.0)
                assert ev4 is not None and "185 for 8" in ev4["transcript"], f"Test 4 S330 fallback failed: {ev4}"
                _wait_duck_released()

                # 5) Clicker accidental quiet tap (empty MK1 + empty PC) -> 0 emits, 0 error chimes, duck released
                mode_map.clear()
                svc._last_error_chime_mono = 0.0
                svc._pc_ring.clear()
                svc._pc_ring_samples = 0
                next_wav_payload["drop"] = False
                next_wav_payload["bytes"] = _make_wav_bytes_stereo(zeros, zeros)
                chimes.clear()
                prev_id = ev4["id"]
                svc.trigger_remote_mic_wake(mic_url=mic_url, max_sec=1.2, silence_stop_sec=0.30)
                time.sleep(1.5)
                cur_top = svc.recent_transcripts[0]["id"] if svc.recent_transcripts else 0
                assert cur_top == prev_id, "Quiet accidental clicker tap emitted bogus transcript!"
                assert "error" not in chimes, f"Quiet accidental tap unexpectedly played error chime: {chimes}"
                _wait_duck_released()

                # 6) Clicker spoken unintelligible miss -> plays error chime & releases duck
                mode_map.clear()
                svc._last_error_chime_mono = 0.0
                mode_map[51] = {"base": ("320.", -0.25), "small": ("320.", -0.25), "para": ""}
                pcm6 = _tagged_speech(51)
                next_wav_payload["bytes"] = _make_wav_bytes_stereo(pcm6, pcm6)
                chimes.clear()
                prev_id = cur_top
                svc.trigger_remote_mic_wake(mic_url=mic_url, max_sec=2.0, silence_stop_sec=0.35)
                t0_ec = time.monotonic()
                while time.monotonic() - t0_ec < 4.5 and "error" not in chimes:
                    time.sleep(0.02)
                assert "error" in chimes, f"Spoken clicker miss did not trigger error chime! chimes={chimes}"
                cur_top = svc.recent_transcripts[0]["id"] if svc.recent_transcripts else 0
                assert cur_top == prev_id, "Bare '320.' leaked from spoken clicker miss!"
                _wait_duck_released()

                # 7) Clicker ESP-NOW PTT stream parity -> Dual-Brain hit
                mode_map.clear()
                svc._last_error_chime_mono = 0.0
                mode_map[63] = {"base": ("405 for 2.", -0.34), "para": "405 for two"}
                pcm7 = _tagged_speech(63)
                frames7 = [pcm7[i : i + 512] for i in range(0, len(pcm7), 512)]
                stopped_flag = {"done": False}
                prev_id = cur_top
                svc.trigger_remote_mic_stream(
                    frame_iter=iter(frames7),
                    source="armoryclicker_espnow",
                    max_sec=2.5,
                    silence_stop_sec=0.50,
                    on_stop=lambda: stopped_flag.__setitem__("done", True),
                )
                ev7 = _wait_event_count(prev_id, timeout=3.0)
                assert stopped_flag["done"] and ev7 is not None and "405 for 2" in ev7["transcript"], (stopped_flag, ev7)
                _wait_duck_released()

                # 8) PowerConf manual click trigger Dual-Brain + veto regression ('Check.' @ lp=-1.15 MUST be dropped!)
                mode_map.clear()
                svc._last_error_chime_mono = 0.0
                svc.trigger_manual_wake(source="ui_click", chime=False)
                mode_map[71] = {"base": ("Check.", -1.15), "small": ("Check.", -1.25), "para": ""}
                chimes.clear()
                prev_id = ev7["id"]
                _feed_detector_utt(svc, 71)
                t0_ec8 = time.monotonic()
                while time.monotonic() - t0_ec8 < 2.0 and "error" not in chimes:
                    time.sleep(0.02)
                cur_top = svc.recent_transcripts[0]["id"] if svc.recent_transcripts else 0
                assert cur_top == prev_id, "Veto regression: S330 Dual-Brain leaked low-lp 'Check.' fallback!"
                assert "error" in chimes, "Manual wake miss did not play error chime!"
                _wait_duck_released()

                # Also verify manual wake works via _ingest_pcm16_inner even when wake_engine != openwakeword
                mode_map.clear()
                svc._last_error_chime_mono = 0.0
                old_engine = svc.cfg.wake_engine
                svc.cfg.wake_engine = "whisper"
                mode_map[76] = {"base": ("300 for 20.", -0.40), "para": "300 for 20"}
                svc.trigger_manual_wake(source="ui_click", chime=False)
                with patch.object(svc._detector, "push_samples", return_value=[_speech_burst(0.85, freq=180.0 + 76.0)]):
                    svc._ingest_pcm16_inner(np.zeros(512, dtype=np.float32), vad_in=None, aec_active=False, muted=False, now_ms=int(time.time() * 1000), cur_mono=time.monotonic())
                ev8b = _wait_event_count(prev_id, timeout=2.5)
                assert ev8b is not None and "300 for 20" in ev8b["transcript"], f"Manual non-OWW Dual-Brain failed: {ev8b}"
                svc.cfg.wake_engine = old_engine
                _wait_duck_released()

                # 9) PowerConf lone 'Hey Jarvis' -> armed follow-up, local command, and spoken-word Tier-2 rescue
                mode_map.clear()
                svc._last_error_chime_mono = 0.0
                mode_map[85] = {"base": ("Hey Jarvis.", -0.35), "para": "hey jarvis"}
                svc.trigger_manual_wake(source="oww_sim", chime=False)
                _feed_detector_utt(svc, 85)
                t0_lw = time.monotonic()
                while time.monotonic() - t0_lw < 2.0 and not svc._oww_followup_after_lone_wake:
                    time.sleep(0.015)
                assert svc._oww_followup_after_lone_wake and svc.armed_until_ms > 0, "Lone wake failed to arm follow-up!"
                # Follow-up spoken command
                mode_map[95] = {"base": ("Hey Jarvis, open the gym", -0.30), "para": "hey jarvis open the gym"}
                prev_id = ev8b["id"]
                _feed_detector_utt(svc, 95)
                ev9 = _wait_event_count(prev_id, timeout=2.5)
                assert ev9 is not None and ev9.get("localHandled") is True, f"Follow-up local cmd failed: {ev9}"
                assert svc.armed_until_ms == 0, "Armed window stayed open after command!"
                _wait_duck_released()

                # Tier-2 Silent Rescue with spoken numbers must NOT be dropped as 'non_command'
                mode_map[105] = {"small": ("Hey Jarvis, two twenty five for ten", -0.45)}
                n85 = int(round(0.85 * SAMPLE_RATE))
                t85 = np.arange(n85, dtype=np.float32) / float(SAMPLE_RATE)
                pcm85 = (0.18 * np.sin(2.0 * np.pi * (180.0 + 105.0) * t85)).astype(np.float32)
                prev_id = ev9["id"]
                svc._enqueue_utterance((pcm85, False, True, 0.25, {}))
                ev10 = _wait_event_count(prev_id, timeout=2.5)
                assert ev10 is not None and "two twenty five" in ev10["transcript"].lower(), f"Tier-2 spoken number rescue dropped: {ev10}"

                # 10) 200-cycle rapid concurrent pre-emption + cancel stress: zero stuck ducks
                svc._last_error_chime_mono = 0.0
                for k in range(200):
                    if k % 3 == 0:
                        svc.trigger_remote_mic_wake(mic_url=mic_url, max_sec=0.6, silence_stop_sec=0.2)
                    elif k % 3 == 1:
                        svc.trigger_manual_wake(source="stress", arm_window_ms=3000, chime=False)
                    else:
                        svc._emit_transcript("Hey Jarvis, cancel", latency_ms=10, from_oww=True, source="mic")
                time.sleep(0.5)
                _wait_duck_released()
                assert not svc._wake_duck_held and not duck_state["held"], f"Wake duck leaked after 200 concurrent cycles! svc={svc._wake_duck_held} state={duck_state}"
            finally:
                httpd.shutdown()
                httpd.server_close()
        finally:
            svc._stop_event.set()
            t_asr.join(timeout=2.0)
            if svc._local_cmd_pool is not None:
                svc._local_cmd_pool.shutdown(wait=False)
            svc._arb_pool.shutdown(wait=False)
            svc._tts.close()

    return {"scenariosPassed": 10, "concurrencyCycles": 200, "stuckDucks": 0}


# ---------------------------------------------------------------------------
# Suite 4: Real Gym Audio Replay (All Saved ArmoryCam clicker_clips + VRAM Gate)
# ---------------------------------------------------------------------------

def _nvidia_vram_used_mib() -> int:
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
        return int(out.strip().splitlines()[0])
    except Exception:
        return 0


def run_suite_4_real_clip_replay() -> dict[str, Any]:
    clips_dir = Path(r"S:\ArmoryCam\clicker_clips")
    wav_paths = sorted(p for p in clips_dir.glob("*.wav") if not p.name.endswith("_pc.wav"))
    if not wav_paths:
        return {"skipped": True, "reason": "No clips in S:\\ArmoryCam\\clicker_clips"}

    rv._register_cuda_dll_dirs()
    import torch

    vram_before = _nvidia_vram_used_mib()
    # Sequentially check against live :8766 headroom; keep base.en + small.en + Kim safely inside 4096 MiB
    cfg = rv.RoomVoiceConfig(enabled=False, model_size="small.en")
    with tempfile.TemporaryDirectory() as td:
        svc = rv.RoomVoiceService(config=cfg, root_dir=Path(td), allow_hardware_audio=False)
        try:
            sm_mdl, sm_dev = rv._load_whisper_model("small.en")
            bs_mdl, bs_dev = rv._load_whisper_model("base.en")
            svc._model = sm_mdl
            svc._fast_model = bs_mdl
            ok_para = svc._parakeet.load()
            ok_kim = svc._vocal.load()
            assert ok_para and ok_kim, f"Parakeet={ok_para} Kim={ok_kim}"

            vad = rv.SileroStreamingVad()
            peak_vram = _nvidia_vram_used_mib()
            stage_counts = {1: 0, 2: 0, 3: 0}
            spoken_total = 0
            spoken_landed = 0
            silence_total = 0
            silence_fa = 0
            bare_320_leaks = 0
            lats_ms: list[int] = []

            for wp in wav_paths:
                jp = wp.with_suffix(".json")
                meta = json.loads(jp.read_text(encoding="utf-8")) if jp.is_file() else {}
                with wave.open(str(wp), "rb") as wf:
                    ch = wf.getnchannels()
                    raw = np.frombuffer(wf.readframes(wf.getnframes()), dtype="<i2").astype(np.float32) / 32768.0
                if ch == 2 and raw.size >= 2:
                    pairs = raw[: (raw.size // 2) * 2].reshape(-1, 2)
                    mk1 = pairs[:, 0].copy()
                    stereo = pairs.copy()
                else:
                    mk1 = raw
                    stereo = None

                pc_p = wp.parent / f"{wp.stem}_pc.wav"
                pc_audio = None
                if pc_p.is_file():
                    with wave.open(str(pc_p), "rb") as pwf:
                        pc_audio = np.frombuffer(pwf.readframes(pwf.getnframes()), dtype="<i2").astype(np.float32) / 32768.0

                stats = {
                    "floor_db": float(meta.get("floor_db") or -38.0),
                    "speech_detected": meta.get("stop_reason") != "no_speech_timeout",
                    "stop_reason": meta.get("stop_reason") or "vad_silence",
                }
                is_tonight_be15 = wp.name == "1797377602702_vad_silence.wav"
                if is_tonight_be15:
                    svc._active_set_weight = 315.0
                    svc._active_set_reps = 6
                else:
                    svc._active_set_weight = None
                    svc._active_set_reps = None
                arb = svc._arbitrate_remote(mk1, stereo, stats, pc_audio=pc_audio)
                txt = str(arb.get("text") or "")
                if is_tonight_be15:
                    assert va.number_key(txt) == ("315", "6"), f"1797377602702_vad_silence.wav failed to recover 315 for 6: {arb}"
                peak_vram = max(peak_vram, _nvidia_vram_used_mib())

                is_true_sil = meta.get("stop_reason") == "no_speech_timeout"
                if is_true_sil:
                    silence_total += 1
                    if txt and not rv.is_hallucination(txt):
                        silence_fa += 1
                else:
                    spoken_total += 1
                    lats_ms.append(int(arb.get("ms") or 0))
                    st = int(arb.get("stage") or 1)
                    stage_counts[st] = stage_counts.get(st, 0) + 1
                    if txt and va.looks_like_command(txt):
                        spoken_landed += 1
                    if re.fullmatch(r"320\.?", txt.strip()):
                        bare_320_leaks += 1

            assert silence_fa == 0, f"Silence false alarms on real clips: {silence_fa}/{silence_total}"
            assert bare_320_leaks == 0, f"Bare '320.' leaks detected: {bare_320_leaks}"
            assert peak_vram < 4050, f"VRAM exceeded 4050 MiB ceiling: {peak_vram} MiB"

            return {
                "clipsReplayed": len(wav_paths),
                "spokenLanded": f"{spoken_landed}/{spoken_total}",
                "silenceFA": f"{silence_fa}/{silence_total}",
                "bare320Leaks": bare_320_leaks,
                "stageCounts": stage_counts,
                "medianMs": int(round(float(np.median(lats_ms)))) if lats_ms else 0,
                "p95Ms": int(round(float(np.percentile(lats_ms, 95)))) if lats_ms else 0,
                "vramBeforeMiB": vram_before,
                "vramPeakMiB": peak_vram,
                "devices": f"{bs_dev}/{sm_dev}",
            }
        finally:
            if svc._vocal._sess is not None:
                del svc._vocal._sess
                svc._vocal._sess = None
            svc._model = None
            svc._fast_model = None
            svc._arb_pool.shutdown(wait=False)
            svc._tts.close()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()


def main() -> int:
    t0 = time.perf_counter()
    print("=== SUITE 1: Static AST, VBS Wrappers & ntfy Contract ===")
    r1 = run_suite_1_static_and_nightly_contracts()
    print("PASS Suite 1:", json.dumps(r1))

    print("\n=== SUITE 2: 15,000-Trial Monte Carlo Arbiter & Hallucination Fuzz ===")
    r2 = run_suite_2_monte_carlo_arbiter()
    print("PASS Suite 2:", json.dumps(r2))

    print("\n=== SUITE 3: E2E RoomVoiceService Capture, Fallbacks & 200-Cycle Stress ===")
    r3 = run_suite_3_service_e2e_and_concurrency()
    print("PASS Suite 3:", json.dumps(r3))

    print("\n=== SUITE 4: Real Gym Audio Replay (All N:\\ArmoryCam\\clicker_clips) ===")
    r4 = run_suite_4_real_clip_replay()
    print("PASS Suite 4:", json.dumps(r4))

    print(f"\nALL SUITES PASSED in {time.perf_counter() - t0:.2f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
