"""Nightly Shadow Model Audit & 4-Metric Gym Scoreboard for Clicker + Dual-Brain ASR.

Replays each workout day's real clicker clips (`S:\\ArmoryCam\\clicker_clips\\`) across:
  - tiny.en  (GPU) + Parakeet TDT v2 (CPU)
  - base.en  (GPU) + Parakeet TDT v2 (CPU)   [live Stage-1]
  - small.en (GPU) + Parakeet TDT v2 (CPU)
  - MK1 vs MK2 (NLMS) vs Kim_Vocal_2 vs PowerConf (*_pc.wav)

Grades every model pair against the 4 practical gym metrics:
  1. Wrong-Set Rate (wrong weight/reps + automatic 15s undo/retry detector)
  2. First-Try Catch Rate (Stage-1 % + Final % after backup)
  3. Real Wait Time (median & p95 ms)
  4. Save Counter ("Who Earned Their Keep?": Parakeet, MK2 NLMS, Kim AI, PowerConf)
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta
import gc
import json
import logging
from pathlib import Path
import re
import sys
import time
from typing import Any, Sequence
import wave

import numpy as np

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

try:
    from .dual_mic_dsp import nlms_cancel
    from .parakeet_asr import ParakeetAsr
    from .room_voice import (
        _load_whisper_model,
        _register_cuda_dll_dirs,
        build_remote_mic_prompt,
        is_hallucination,
        prepare_remote_mic_audio,
    )
    from .vocal_ai import VocalStripper
    from .voice_arbiter import Cand, command_sig, decide, is_repetition, looks_like_command
except ImportError:  # pragma: no cover
    from dual_mic_dsp import nlms_cancel  # type: ignore[no-redef]
    from parakeet_asr import ParakeetAsr  # type: ignore[no-redef]
    from room_voice import (  # type: ignore[no-redef]
        _load_whisper_model,
        _register_cuda_dll_dirs,
        build_remote_mic_prompt,
        is_hallucination,
        prepare_remote_mic_audio,
    )
    from vocal_ai import VocalStripper  # type: ignore[no-redef]
    from voice_arbiter import Cand, command_sig, decide, is_repetition, looks_like_command  # type: ignore[no-redef]

DEFAULT_ROOT = Path(r"S:\ArmoryCam")
_CORRECTION_RE = re.compile(
    r"\b(?:undo|uncheck|last\s+set\s+was|change\s+last\s+set|modify\s+last\s+set|make\s+that|nevermind)\b",
    re.IGNORECASE,
)


def _day_bounds_ms(date_str: str) -> tuple[int, int]:
    dt = datetime.strptime(date_str, "%Y-%m-%d")
    start = int(dt.timestamp() * 1000)
    end = int((dt + timedelta(days=1)).timestamp() * 1000) - 1
    return start, end


def _read_wav_f32(path: Path) -> tuple[int, np.ndarray]:
    with wave.open(str(path), "rb") as w:
        ch = int(w.getnchannels() or 1)
        raw = w.readframes(w.getnframes())
    pcm = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if ch >= 2:
        arr = pcm.reshape(-1, ch)[:, :2].copy()
        return 2, arr
    return 1, pcm.copy()


def load_day_clicker_clips(root_dir: Path, target_date: str = "all") -> list[dict[str, Any]]:
    """Load non-`_pc` clicker WAV+JSON clips (filtering to `target_date` unless `target_date == 'all'`)."""
    clip_dir = Path(root_dir) / "clicker_clips"
    if not clip_dir.is_dir():
        return []
    day_lo, day_hi = (0, 10**15) if target_date == "all" else _day_bounds_ms(target_date)
    clips: list[dict[str, Any]] = []
    for jp in sorted(clip_dir.glob("*.json"), key=lambda p: p.name):
        wp = jp.with_suffix(".wav")
        if not wp.is_file():
            continue
        try:
            meta = json.loads(jp.read_text(encoding="utf-8"))
        except Exception:
            continue
        ts_ms = int(meta.get("tsMs") or 0)
        if not (day_lo <= ts_ms <= day_hi):
            continue
        try:
            ch, arr = _read_wav_f32(wp)
        except Exception:
            continue
        left = arr[:, 0].copy() if ch == 2 else arr.copy()
        right = arr[:, 1].copy() if ch == 2 else None
        pc_path = clip_dir / f"{wp.stem}_pc.wav"
        pc_audio: np.ndarray | None = None
        if pc_path.is_file():
            try:
                _pch, parr = _read_wav_f32(pc_path)
                pc_audio = parr[:, 0].copy() if parr.ndim == 2 else parr.copy()
            except Exception:
                pc_audio = None
        clips.append({
            "stem": wp.stem,
            "tsMs": ts_ms,
            "channels": ch,
            "left": left,
            "right": right,
            "pc_audio": pc_audio,
            "floor_db": float(meta.get("floor_db") or -45.0),
            "stop_reason": str(meta.get("stop_reason") or ""),
            "live_transcript": str(meta.get("transcript") or ""),
            "live_latency_ms": int(meta.get("latency_ms") or 0),
            "arb_stage": meta.get("arb_stage"),
            "arb_reason": meta.get("arb_reason"),
        })
    return clips


def detect_user_corrections(
    clips: Sequence[dict[str, Any]],
    live_events: Sequence[dict[str, Any]] | None = None,
    *,
    window_ms: int = 15_000,
) -> list[bool]:
    """Flag clips followed within 15 s by an undo / amend / immediate retry (implicit wrong-set signal)."""
    ev_utts: list[tuple[int, str]] = []
    for ev in live_events or ():
        if ev.get("kind") == "utterance" and ev.get("transcript"):
            ev_utts.append((int(ev.get("tsMs") or 0), str(ev.get("transcript") or "")))
    out: list[bool] = []
    for i, c in enumerate(clips):
        ts = int(c.get("tsMs") or 0)
        t_live = str(c.get("live_transcript") or "").strip()
        flagged = False
        # 1) Next clicker clip within 15s was a retry after an empty/invalid clip OR an undo/amend
        if i + 1 < len(clips):
            nxt = clips[i + 1]
            dt = int(nxt.get("tsMs") or 0) - ts
            if 0 < dt <= window_ms:
                nxt_txt = str(nxt.get("live_transcript") or "").strip()
                if nxt_txt and _CORRECTION_RE.search(nxt_txt):
                    flagged = True
                elif (not t_live or not looks_like_command(t_live)) and nxt_txt and looks_like_command(nxt_txt):
                    flagged = True
        # 2) Any PowerConf / room voice utterance within 15s issuing undo or "last set was"
        if not flagged:
            for e_ts, e_txt in ev_utts:
                if 0 < (e_ts - ts) <= window_ms and _CORRECTION_RE.search(e_txt):
                    flagged = True
                    break
        out.append(flagged)
    return out


def _is_valid(txt: str) -> bool:
    return bool(txt) and not is_hallucination(txt) and not is_repetition(txt) and looks_like_command(txt)


def _sim_pair(rec: dict[str, Any], whisper_key: str) -> tuple[str, int, int]:
    """Replay production Dual-Brain Stage-1 + Stage-2 backup using recorded per-model candidates."""
    w_txt, w_lp, w_ms = rec[f"{whisper_key}_txt"], rec[f"{whisper_key}_lp"], float(rec[f"{whisper_key}_ms"])
    p_txt, p_ms = rec["para_txt"], float(rec["para_ms"])
    halluc = lambda t: is_hallucination(t) or is_repetition(t)  # noqa: E731

    src_name = "base" if whisper_key != "small" else "small"
    cands = [Cand(src_name, w_txt, w_lp), Cand("parakeet", p_txt, None)]
    s1_ms = int(round(max(w_ms, p_ms)))
    d = decide(cands, is_halluc=halluc)
    if d.confident:
        return d.text, 1, s1_ms

    tot_ms = s1_ms
    if whisper_key != "small":
        s_txt, s_lp, s_ms = rec["small_txt"], rec["small_lp"], float(rec["small_ms"])
        cands.append(Cand("small", s_txt, s_lp))
        tot_ms += int(round(s_ms))
        d = decide(cands, is_halluc=halluc)
        if d.confident:
            return d.text, 2, tot_ms

    if rec.get("nlms_txt") is not None:
        cands.append(Cand("nlms", rec["nlms_txt"], rec.get("nlms_lp")))
        tot_ms += int(round(float(rec.get("nlms_ms") or 0)))
    if rec.get("kim_txt") is not None:
        cands.append(Cand("kim", rec["kim_txt"], rec.get("kim_lp")))
        tot_ms += int(round(float(rec.get("kim_ms") or 0)))
    if rec.get("pc_small_txt") is not None:
        cands.append(Cand("pc", rec["pc_small_txt"], rec.get("pc_small_lp")))
    d = decide(cands, final=True, is_halluc=halluc)
    return (d.text if d.confident else ""), 2, tot_ms


def evaluate_clip_records(
    records: Sequence[dict[str, Any]],
    live_events: Sequence[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Pure computation of the 4 gym metrics across all 3 pairs from decoded clip records."""
    corrected = detect_user_corrections(records, live_events)
    spoken = [(i, r) for i, r in enumerate(records) if not r.get("is_silence")]
    silent = [(i, r) for i, r in enumerate(records) if r.get("is_silence")]
    n_spoken = len(spoken)
    n_silent = len(silent)

    # Who earned their keep?
    saves = {"parakeet": 0, "mk2Nlms": 0, "kimAi": 0, "powerconf": 0, "userCorrections": sum(corrected)}
    for _i, r in spoken:
        ref_sig = command_sig(r["ref_txt"]) if _is_valid(r["ref_txt"]) else None
        if ref_sig is None:
            continue
        base_ok = _is_valid(r["base_txt"]) and command_sig(r["base_txt"]) == ref_sig
        small_ok = _is_valid(r["small_txt"]) and command_sig(r["small_txt"]) == ref_sig
        para_ok = _is_valid(r["para_txt"]) and command_sig(r["para_txt"]) == ref_sig
        nlms_ok = _is_valid(str(r.get("nlms_txt") or "")) and command_sig(str(r.get("nlms_txt") or "")) == ref_sig
        kim_ok = _is_valid(str(r.get("kim_txt") or "")) and command_sig(str(r.get("kim_txt") or "")) == ref_sig
        pc_ok = (
            (_is_valid(str(r.get("pc_small_txt") or "")) and command_sig(str(r.get("pc_small_txt") or "")) == ref_sig)
            or (_is_valid(str(r.get("pc_para_txt") or "")) and command_sig(str(r.get("pc_para_txt") or "")) == ref_sig)
        )
        if para_ok and not base_ok:
            saves["parakeet"] += 1
        if r.get("channels") == 2 and nlms_ok and not base_ok and not small_ok:
            saves["mk2Nlms"] += 1
        if kim_ok and not base_ok and not small_ok and not nlms_ok:
            saves["kimAi"] += 1
        if pc_ok and not base_ok and not small_ok and not para_ok:
            saves["powerconf"] += 1

    models_out: dict[str, dict[str, Any]] = {}
    for key, label in (
        ("tiny", "tiny.en + Parakeet"),
        ("base", "base.en + Parakeet (live)"),
        ("small", "small.en + Parakeet"),
    ):
        s1_hits = final_hits = wrong_sets = sil_fa = 0
        lats: list[int] = []
        for _i, r in spoken:
            pred, st, ms = _sim_pair(r, key)
            lats.append(ms)
            ref_txt = r["ref_txt"]
            if _is_valid(pred):
                if _is_valid(ref_txt) and command_sig(pred) == command_sig(ref_txt):
                    final_hits += 1
                    if st == 1:
                        s1_hits += 1
                elif _is_valid(ref_txt):
                    wrong_sets += 1
        for _i, r in silent:
            pred, _st, _ms = _sim_pair(r, key)
            if _is_valid(pred):
                sil_fa += 1
        models_out[key] = {
            "label": label,
            "spokenCount": n_spoken,
            "stage1Hits": s1_hits,
            "finalHits": final_hits,
            "wrongSetCount": wrong_sets,
            "silenceFalseAlarms": sil_fa,
            "firstTryStage1Pct": round(100.0 * s1_hits / n_spoken, 1) if n_spoken else 0.0,
            "finalCatchPct": round(100.0 * final_hits / n_spoken, 1) if n_spoken else 0.0,
            "wrongSetPct": round(100.0 * wrong_sets / n_spoken, 1) if n_spoken else 0.0,
            "medianMs": int(round(float(np.median(lats)))) if lats else 0,
            "p95Ms": int(round(float(np.percentile(lats, 95)))) if lats else 0,
        }

    return {
        "clipCount": len(records),
        "spokenCount": n_spoken,
        "silenceCount": n_silent,
        "models": models_out,
        "saves": saves,
    }


def _whisper_decode(mdl: Any, audio16: np.ndarray, prompt: str, hotwords: str, *, beam: int = 1) -> tuple[str, float | None, float]:
    prep = prepare_remote_mic_audio(audio16)
    t0 = time.perf_counter()
    segs, _ = mdl.transcribe(
        prep,
        language="en",
        beam_size=beam,
        best_of=beam,
        temperature=0.0,
        condition_on_previous_text=False,
        vad_filter=False,
        no_speech_threshold=0.72,
        log_prob_threshold=-1.2,
        repetition_penalty=1.15,
        no_repeat_ngram_size=3,
        max_new_tokens=36,
        initial_prompt=prompt,
        hotwords=hotwords,
    )
    dt_ms = (time.perf_counter() - t0) * 1000.0
    segs_l = list(segs)
    txt = " ".join(str(getattr(s, "text", "") or "").strip() for s in segs_l).strip()
    lps = [float(getattr(s, "avg_logprob", 0.0) or 0.0) for s in segs_l if str(getattr(s, "text", "") or "").strip()]
    lp = round(float(sum(lps) / len(lps)), 2) if lps else None
    return txt, lp, dt_ms


def update_shadow_history(audits_dir: Path, entry: dict[str, Any], *, dry_run: bool = False) -> dict[str, Any]:
    """Upsert `entry` by date into `asr_shadow_history.jsonl` and return 30-day rolling aggregates."""
    hist_path = Path(audits_dir) / "asr_shadow_history.jsonl"
    rows: list[dict[str, Any]] = []
    if hist_path.is_file():
        for ln in hist_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            ln = ln.strip()
            if not ln:
                continue
            try:
                rows.append(json.loads(ln))
            except Exception:
                continue
    row_date = str(entry.get("date") or "")
    if not dry_run and entry.get("clipCount", 0) > 0 and row_date:
        rows = [r for r in rows if str(r.get("date") or "") != row_date]
        rows.append({k: v for k, v in entry.items() if k != "rolling"})
        rows.sort(key=lambda r: str(r.get("date") or ""))
        rows = rows[-30:]
        hist_path.parent.mkdir(parents=True, exist_ok=True)
        hist_path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")

    # Compute rolling multi-day totals across stored rows (excluding current dry-run)
    tot_spoken = sum(int(r.get("spokenCount") or 0) for r in rows)
    roll_saves = {
        k: sum(int((r.get("saves") or {}).get(k) or 0) for r in rows)
        for k in ("parakeet", "mk2Nlms", "kimAi", "powerconf", "userCorrections")
    }
    roll_models: dict[str, dict[str, Any]] = {}
    for mkey in ("tiny", "base", "small"):
        s1 = sum(int(((r.get("models") or {}).get(mkey) or {}).get("stage1Hits") or 0) for r in rows)
        fh = sum(int(((r.get("models") or {}).get(mkey) or {}).get("finalHits") or 0) for r in rows)
        wr = sum(int(((r.get("models") or {}).get(mkey) or {}).get("wrongSetCount") or 0) for r in rows)
        meds = [int(((r.get("models") or {}).get(mkey) or {}).get("medianMs") or 0) for r in rows if ((r.get("models") or {}).get(mkey) or {}).get("medianMs")]
        roll_models[mkey] = {
            "firstTryPct": round(100.0 * s1 / tot_spoken, 1) if tot_spoken else 0.0,
            "finalPct": round(100.0 * fh / tot_spoken, 1) if tot_spoken else 0.0,
            "wrongPct": round(100.0 * wr / tot_spoken, 1) if tot_spoken else 0.0,
            "medianMs": int(round(float(np.median(meds)))) if meds else 0,
        }
    return {"days": len(rows), "totalSpoken": tot_spoken, "models": roll_models, "saves": roll_saves}


def run_clicker_shadow_audit(
    *,
    root_dir: Path = DEFAULT_ROOT,
    target_date: str,
    live_events: Sequence[dict[str, Any]] | None = None,
    heavy_whisper: Any | None = None,
    fast_whisper: Any | None = None,
    precomputed_heavy_refs: dict[str, tuple[str, float | None]] | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Run offline sequential GPU/CPU shadow comparison on `target_date`'s clicker clips."""
    log = logging.getLogger("armory.shadow")
    clips = load_day_clicker_clips(root_dir, target_date)
    if not clips:
        return {"clipCount": 0, "spokenCount": 0, "date": target_date}

    _register_cuda_dll_dirs()
    import torch

    prompt, hotwords = build_remote_mic_prompt("jarvis", [])
    records: list[dict[str, Any]] = [dict(c) for c in clips]

    # 1. CPU Parakeet TDT v2 (zero GPU VRAM)
    para = ParakeetAsr()
    para_ok = para.load()
    for r in records:
        if para_ok:
            t0 = time.perf_counter()
            r["para_txt"] = para.recognize(r["left"])
            r["para_ms"] = (time.perf_counter() - t0) * 1000.0
            if r.get("pc_audio") is not None and r["pc_audio"].size > 1600:
                r["pc_para_txt"] = para.recognize(r["pc_audio"])
        else:
            r["para_txt"], r["para_ms"] = "", 0.0
    del para
    gc.collect()

    # 2. Kim_Vocal_2 (loud clips & Kim rescue check) -> then free VRAM if loaded locally
    vocal = VocalStripper()
    kim_audios: dict[int, np.ndarray] = {}
    if vocal.load():
        for idx, r in enumerate(records):
            if r["floor_db"] >= -34.0 or r["channels"] == 1:
                kim_audios[idx] = vocal.strip(r["left"])
        if vocal._sess is not None:
            del vocal._sess
            vocal._sess = None
    del vocal
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()

    # 3. Referee pass (medium.en, beam=5) — reuse precomputed_heavy_refs or heavy_whisper when available
    pre_refs = precomputed_heavy_refs or {}
    need_heavy_idxs = [
        idx for idx, r in enumerate(records)
        if (r["stem"] not in pre_refs) or (not _is_valid(pre_refs[r["stem"]][0]) and idx in kim_audios)
    ]
    owns_heavy = heavy_whisper is None and bool(need_heavy_idxs)
    ref_mdl = heavy_whisper if heavy_whisper is not None else (_load_whisper_model("medium.en")[0] if need_heavy_idxs else None)
    for idx, r in enumerate(records):
        if r["stem"] in pre_refs:
            rt, rlp = pre_refs[r["stem"]]
        elif ref_mdl is not None:
            rt, rlp, _ = _whisper_decode(ref_mdl, r["left"], prompt, hotwords, beam=5)
        else:
            rt, rlp = "", None
        if rlp is not None and rlp < -0.95:
            rt = ""
        if not _is_valid(rt) and idx in kim_audios and ref_mdl is not None:
            rt_k, rlp_k, _ = _whisper_decode(ref_mdl, kim_audios[idx], prompt, hotwords, beam=5)
            if rlp_k is not None and rlp_k < -0.95:
                rt_k = ""
            if _is_valid(rt_k):
                rt, rlp = rt_k, rlp_k
        r["ref_txt"] = rt
        r["ref_lp"] = rlp
        r["is_silence"] = (
            r["stop_reason"] == "no_speech_timeout"
            and not _is_valid(r["para_txt"])
            and not _is_valid(rt)
        )
    if owns_heavy and ref_mdl is not None:
        del ref_mdl
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

    # 4. Whisper small.en (MK1 + NLMS + Kim + PowerConf *_pc.wav)
    owns_fast = fast_whisper is None
    sm_mdl = fast_whisper if fast_whisper is not None else _load_whisper_model("small.en")[0]
    for idx, r in enumerate(records):
        st, slp, sms = _whisper_decode(sm_mdl, r["left"], prompt, hotwords, beam=1)
        r["small_txt"], r["small_lp"], r["small_ms"] = st, slp, sms
        if r["channels"] == 2 and r["right"] is not None:
            nl_a, _ = nlms_cancel(r["left"], r["right"], sr=16_000)
            nt, nlp, nms = _whisper_decode(sm_mdl, nl_a, prompt, hotwords, beam=1)
            r["nlms_txt"], r["nlms_lp"], r["nlms_ms"] = nt, nlp, nms
        if idx in kim_audios:
            kt, klp, kms = _whisper_decode(sm_mdl, kim_audios[idx], prompt, hotwords, beam=1)
            r["kim_txt"], r["kim_lp"], r["kim_ms"] = kt, klp, kms
        if r.get("pc_audio") is not None and r["pc_audio"].size > 1600:
            pt, plp, _ = _whisper_decode(sm_mdl, r["pc_audio"], prompt, hotwords, beam=1)
            r["pc_small_txt"], r["pc_small_lp"] = pt, plp
    if owns_fast:
        del sm_mdl
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

    # 5. Whisper base.en then tiny.en sequentially (minimal VRAM footprint)
    for mkey, mname in (("base", "base.en"), ("tiny", "tiny.en")):
        mdl, _ = _load_whisper_model(mname)
        for r in records:
            tx, lp, ms = _whisper_decode(mdl, r["left"], prompt, hotwords, beam=1)
            r[f"{mkey}_txt"], r[f"{mkey}_lp"], r[f"{mkey}_ms"] = tx, lp, ms
        del mdl
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

    eval_res = evaluate_clip_records(records, live_events)
    eval_res["date"] = target_date
    eval_res["rolling"] = update_shadow_history(Path(root_dir) / "audits", eval_res, dry_run=dry_run)
    log.info(
        "Shadow audit (%s): %d clips (%d spoken), base+Para 1st-try=%.1f%% wrong=%.1f%% med=%dms",
        target_date, eval_res["clipCount"], eval_res["spokenCount"],
        eval_res["models"]["base"]["firstTryStage1Pct"],
        eval_res["models"]["base"]["wrongSetPct"],
        eval_res["models"]["base"]["medianMs"],
    )
    return eval_res


def render_shadow_markdown(shadow: dict[str, Any]) -> list[str]:
    """Render concise plain-English Markdown section for the nightly report."""
    if not shadow or int(shadow.get("clipCount") or 0) == 0:
        return []
    models = shadow.get("models") or {}
    saves = shadow.get("saves") or {}
    rolling = shadow.get("rolling") or {}
    lines = [
        "## Clicker & Dual-Brain Shadow Audit",
        "",
        f"- **Clips Analyzed:** `{shadow.get('clipCount', 0)}` total (`{shadow.get('spokenCount', 0)}` spoken, `{shadow.get('silenceCount', 0)}` silence)",
        f"- **Who Earned Their Keep (Unique Saves):** Parakeet=`{saves.get('parakeet', 0)}`, MK2 NLMS=`{saves.get('mk2Nlms', 0)}`, Kim AI=`{saves.get('kimAi', 0)}`, PowerConf=`{saves.get('powerconf', 0)}` · Live Undo/Retries=`{saves.get('userCorrections', 0)}`",
        "",
        "| Stage-1 Pair | Wrong-Set Rate | 1st-Try Stage-1 | Final Catch | Median / p95 Wait | Silence False Alarms |",
        "| :--- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for k in ("tiny", "base", "small"):
        m = models.get(k) or {}
        lines.append(
            f"| `{m.get('label', k)}` | `{m.get('wrongSetCount', 0)}/{m.get('spokenCount', 0)} ({m.get('wrongSetPct', 0.0):.1f}%)` | "
            f"`{m.get('stage1Hits', 0)}/{m.get('spokenCount', 0)} ({m.get('firstTryStage1Pct', 0.0):.1f}%)` | "
            f"`{m.get('finalHits', 0)}/{m.get('spokenCount', 0)} ({m.get('finalCatchPct', 0.0):.1f}%)` | "
            f"`{m.get('medianMs', 0)} / {m.get('p95Ms', 0)} ms` | `{m.get('silenceFalseAlarms', 0)}` |"
        )
    if int(rolling.get("days") or 0) >= 2:
        rm = rolling.get("models") or {}
        rs = rolling.get("saves") or {}
        lines += [
            "",
            f"### {rolling['days']}-Day Rolling Total ({rolling.get('totalSpoken', 0)} Spoken Sets)",
            "",
            f"- **Cumulative Saves:** Parakeet=`{rs.get('parakeet', 0)}`, MK2=`{rs.get('mk2Nlms', 0)}`, Kim=`{rs.get('kimAi', 0)}`, PowerConf=`{rs.get('powerconf', 0)}`, Undos=`{rs.get('userCorrections', 0)}`",
            f"- **1st-Try / Wrong / Median Wait:** tiny+Para `{rm.get('tiny', {}).get('firstTryPct', 0):.1f}% / {rm.get('tiny', {}).get('wrongPct', 0):.1f}% / {rm.get('tiny', {}).get('medianMs', 0)}ms` · "
            f"base+Para `{rm.get('base', {}).get('firstTryPct', 0):.1f}% / {rm.get('base', {}).get('wrongPct', 0):.1f}% / {rm.get('base', {}).get('medianMs', 0)}ms` · "
            f"small+Para `{rm.get('small', {}).get('firstTryPct', 0):.1f}% / {rm.get('small', {}).get('wrongPct', 0):.1f}% / {rm.get('small', {}).get('medianMs', 0)}ms`",
        ]
    lines.append("")
    return lines


def main() -> int:
    ap = argparse.ArgumentParser(description="Shadow-replay daily clicker clips across tiny/base/small + Parakeet")
    ap.add_argument("--date", default="all", help="YYYY-MM-DD or 'all'")
    ap.add_argument("--root", default=str(DEFAULT_ROOT))
    ap.add_argument("--dry-run", action="store_true", help="Do not write asr_shadow_history.jsonl")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    res = run_clicker_shadow_audit(root_dir=Path(args.root), target_date=args.date, dry_run=bool(args.dry_run))
    print("\n".join(render_shadow_markdown(res)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
