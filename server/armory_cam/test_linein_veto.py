"""Unit tests for the 2-Tier Denon Line-In openWakeWord veto, stereo proof ring, and daily audit."""

from __future__ import annotations

from collections import deque
from datetime import datetime
import json
from pathlib import Path
import queue
import tempfile
import threading
import time
import unittest
import wave

import numpy as np

from server.armory_cam.aec_linein import LineInAecProcessor, SAMPLE_RATE_16K
from server.armory_cam.nightly_voice_audit import (
    assess_audit_anomalies,
    build_morning_ntfy_payload,
    evaluate_song_bank_trial,
    match_live_events,
    render_markdown_report,
    summarize_linein_veto_events,
)
from server.armory_cam.room_voice import (
    OpenWakeWordSpotter,
    RoomVoiceConfig,
    RoomVoiceService,
    _vad_cut_remote_pcm,
    matches_wake_word,
    resolve_oww_model_name,
    strip_wake_word,
)


class _FakeSpotter:
    def __init__(self, threshold: float = 0.46) -> None:
        self.ready = True
        self.threshold = threshold
        self.latest_score = 0.0
        self.reset_calls = 0
        self.push_calls = 0
        self.next_emb: np.ndarray | None = None
        self._seq: deque[tuple[bool, float]] = deque()

    def queue_result(self, triggered: bool, score: float) -> None:
        self._seq.append((bool(triggered), float(score)))

    def load(self) -> bool:
        self.ready = True
        return True

    def reset(self) -> None:
        self.latest_score = 0.0
        self.reset_calls += 1

    def push_samples(self, samples_16k: np.ndarray, now_mono: float | None = None, **_: object) -> tuple[bool, float]:
        self.push_calls += 1
        if self._seq:
            trig, sc = self._seq.popleft()
        else:
            trig, sc = False, 0.0
        self.latest_score = sc
        return trig, sc

    def latest_embedding_1536(self) -> np.ndarray | None:
        return self.next_emb


class _FakeAec:
    def __init__(self) -> None:
        self.enabled = True
        self.active = True
        self.stale = False
        self.line_in_db = -30.0
        self.ref_amp = 0.05
        self.unshifted_amp = 0.05
        self.recent_ref = np.full(SAMPLE_RATE_16K, 0.05, dtype=np.float32)

    def is_ref_stale(self, now_mono: float | None = None, *, opened_mono: float = 0.0) -> bool:
        return self.stale

    def reset(self) -> None:
        pass

    def process_mic_frame(self, mic_16k: np.ndarray) -> tuple[np.ndarray, np.ndarray, bool]:
        return mic_16k, mic_16k, bool(self.active)

    def last_aligned_ref_16k(self) -> np.ndarray:
        if not self.active or self.stale:
            return np.zeros(0, dtype=np.float32)
        return np.full(1280, self.ref_amp, dtype=np.float32)

    def read_recent_ref_16k(self, duration_sec: float = 2.0) -> tuple[np.ndarray, float]:
        if self.stale:
            return np.zeros(0, dtype=np.float32), -99.0
        return self.recent_ref.copy(), self.line_in_db

    def read_recent_unshifted_ref_16k(self, n: int) -> tuple[np.ndarray, float, bool]:
        if self.stale or self.unshifted_amp <= 0.0:
            return np.zeros(0, dtype=np.float32), -99.0, False
        arr = np.full(int(n), self.unshifted_amp, dtype=np.float32)
        db = 20.0 * float(np.log10(max(1e-9, float(np.sqrt(np.mean(arr * arr))))))
        return arr, db, True

    def status_dict(self) -> dict[str, object]:
        return {
            "enabled": True,
            "streamOpen": True,
            "active": self.active and not self.stale,
            "locked": True,
            "lineInDb": -99.0 if self.stale else self.line_in_db,
            "erleDb": 9.2 if self.active else 0.0,
        }


def _make_service(
    root: Path,
    *,
    mic_spotter: _FakeSpotter | None = None,
    ref_spotter: _FakeSpotter | None = None,
    aec: _FakeAec | None = None,
    duck_calls: list[str] | None = None,
    emitted: list[str] | None = None,
    asr_fn=None,
) -> tuple[RoomVoiceService, _FakeSpotter, _FakeSpotter, _FakeAec]:
    ms = mic_spotter or _FakeSpotter(0.46)
    rs = ref_spotter or _FakeSpotter(0.15)
    ap = aec or _FakeAec()
    ducks = duck_calls if duck_calls is not None else []
    em = emitted if emitted is not None else []
    cfg = RoomVoiceConfig(
        enabled=True,
        listen_mode="workout",
        wake_word="hey jarvis",
        wake_engine="openwakeword",
        wake_threshold=0.46,
        ref_veto_enabled=True,
        ref_veto_threshold=0.15,
        ref_veto_window_ms=700,
        ref_veto_remote_threshold=0.45,
        speaker_readback=False,
    )
    svc = RoomVoiceService(
        config=cfg,
        on_fallback_transcript=lambda txt: em.append(txt),
        asr_transcribe_fn=asr_fn or (lambda a, p, h: ""),
        allow_hardware_audio=False,
        root_dir=root,
        wake_duck_callbacks={"begin": lambda: (ducks.append("begin") or {"ducked": True, "dropDb": 6.5})},
        wake_spotter=ms,
        ref_wake_spotter=rs,
        aec_processor=ap,
    )
    svc.context_active = True
    return svc, ms, rs, ap


def _read_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


class LineInAecHelpersTests(unittest.TestCase):
    def test_aligned_and_recent_ref_helpers(self) -> None:
        aec = LineInAecProcessor(enabled=True, default_lag_ms=60.0, active_ref_rms_threshold=0.001)
        t = np.arange(8000, dtype=np.float32) / float(SAMPLE_RATE_16K)
        ref_sig = 0.08 * np.sin(2.0 * np.pi * 440.0 * t)
        aec.push_ref_samples(ref_sig, now_mono=time.monotonic())
        mic_frame = np.zeros(512, dtype=np.float32)
        _lin, _cln, active = aec.process_mic_frame(mic_frame)
        self.assertTrue(active)
        al = aec.last_aligned_ref_16k()
        self.assertEqual(al.size, 512)
        recent, db = aec.read_recent_ref_16k(0.25)
        self.assertEqual(recent.size, 4000)
        self.assertGreater(db, -40.0)
        unsh, udb, ok = aec.read_recent_unshifted_ref_16k(1280)
        self.assertTrue(ok)
        self.assertEqual(unsh.size, 1280)
        self.assertGreater(udb, -40.0)


class LineInVetoTests(unittest.TestCase):
    def test_1_tier1_veto_blocks_duck_writes_stereo_proof_and_prunes_to_30(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ducks: list[str] = []
            svc, ms, rs, ap = _make_service(root, duck_calls=ducks)
            frame = np.full(1280, 0.04, dtype=np.float32)
            # Ref fires 0.25 (>= 0.15); mic fires 0.72 -> vetoed!
            rs.queue_result(False, 0.25)
            ms.queue_result(True, 0.72)
            now_m = time.monotonic()
            svc._ingest_pcm16_frame(frame, now_ms=1_797_380_000_000, now_mono=now_m)
            time.sleep(0.12)

            self.assertEqual(ducks, [])
            self.assertEqual(svc.armed_until_ms, 0)
            st = svc.status_dict()["refVeto"]
            self.assertEqual(st["vetoedWakes"], 1)
            self.assertEqual(st["allowedWakes"], 0)
            self.assertTrue(st["vetoActive"])

            evs = _read_jsonl(root / "logs" / "voice_events.jsonl")
            veto_evs = [e for e in evs if e.get("kind") == "wake_tier1" and e.get("vetoed")]
            self.assertEqual(len(veto_evs), 1)
            self.assertFalse(veto_evs[0]["ducked"])
            self.assertEqual(veto_evs[0]["reason"], "linein_ref_oww_veto")
            self.assertAlmostEqual(veto_evs[0]["refOwwScore"], 0.25, places=3)

            wavs = list((root / "veto_clips").glob("veto_*.wav"))
            self.assertEqual(len(wavs), 1)
            with wave.open(str(wavs[0]), "rb") as wf:
                self.assertEqual(wf.getnchannels(), 2)
                self.assertEqual(wf.getframerate(), SAMPLE_RATE_16K)

            # Verify ring prune caps at 30 clips
            for idx in range(34):
                svc._save_veto_proof_clip(frame, frame, {"tsMs": 1_797_380_010_000 + idx * 100})
            wavs_after = sorted((root / "veto_clips").glob("veto_*.wav"))
            self.assertEqual(len(wavs_after), 30)
            self.assertEqual(len(list((root / "veto_clips").glob("veto_*.json"))), 30)

    def test_2_causal_forward_window_timing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ducks: list[str] = []
            svc, ms, rs, ap = _make_service(root, duck_calls=ducks)
            frame = np.full(1280, 0.04, dtype=np.float32)

            # Frame A: mic triggers BEFORE any ref spike -> allowed
            rs.queue_result(False, 0.02)
            ms.queue_result(True, 0.85)
            svc._ingest_pcm16_frame(frame, now_ms=10_000, now_mono=10.0)
            time.sleep(0.1)
            self.assertEqual(len(ducks), 1)
            self.assertEqual(svc.status_dict()["refVeto"]["allowedWakes"], 1)

            # Disarm for next wake
            svc.armed_until_ms = 0
            svc._oww_awaiting_cmd = False

            # Frame B: ref spike at t=20.0 sets veto until 20.70; mic wake at t=20.80 (>700ms) -> allowed
            rs.queue_result(False, 0.30)
            ms.queue_result(False, 0.01)
            svc._ingest_pcm16_frame(frame, now_ms=20_000, now_mono=20.0)

            rs.queue_result(False, 0.01)
            ms.queue_result(True, 0.80)
            svc._ingest_pcm16_frame(frame, now_ms=20_800, now_mono=20.80)
            time.sleep(0.1)
            self.assertEqual(len(ducks), 2)
            self.assertEqual(svc.status_dict()["refVeto"]["vetoedWakes"], 0)
            self.assertEqual(svc.status_dict()["refVeto"]["allowedWakes"], 2)

    def test_3_already_armed_followup_never_blocked_by_ref_veto(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            svc, ms, rs, ap = _make_service(root)
            frame = np.full(1280, 0.04, dtype=np.float32)
            # Trigger ref veto with 0.95 score while already armed
            svc.armed_until_ms = 50_000
            rs.queue_result(False, 0.95)
            svc._ingest_pcm16_frame(frame, now_ms=45_000, now_mono=45.0)
            self.assertGreater(svc.armed_until_ms, 45_000)
            # Mic spotter was never called because armed path returns before OWW
            self.assertEqual(ms.push_calls, 0)
            self.assertEqual(svc.status_dict()["refVeto"]["vetoedWakes"], 0)

    def test_4_manual_wake_supersedes_active_veto(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ducks: list[str] = []
            svc, ms, rs, ap = _make_service(root, duck_calls=ducks)
            frame = np.full(1280, 0.04, dtype=np.float32)
            rs.queue_result(False, 0.88)
            ms.queue_result(False, 0.01)
            svc._ingest_pcm16_frame(frame, now_ms=int(time.time() * 1000), now_mono=time.monotonic())
            self.assertTrue(svc.status_dict()["refVeto"]["vetoActive"])

            res = svc.trigger_manual_wake(source="armoryclicker", chime=False)
            self.assertTrue(res["ok"])
            self.assertGreater(svc.armed_until_ms, int(time.time() * 1000))
            time.sleep(0.05)
            self.assertEqual(ducks, ["begin"])

    def test_5_quiet_and_stale_ref_fail_open_and_reset_spotter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ducks: list[str] = []
            svc, ms, rs, ap = _make_service(root, duck_calls=ducks)
            frame = np.full(1280, 0.04, dtype=np.float32)

            # First make ref active once so spotter marks was_active=True
            rs.queue_result(False, 0.05)
            ms.queue_result(False, 0.01)
            svc._ingest_pcm16_frame(frame, now_ms=10_000, now_mono=10.0)
            self.assertEqual(rs.reset_calls, 0)

            # Quiet ref (-70 dBFS = 0.0003) bypasses ref spotter & resets it
            ap.ref_amp = 0.0003
            rs.queue_result(False, 0.99)  # would veto if called, must NOT be consumed!
            ms.queue_result(True, 0.80)
            svc._ingest_pcm16_frame(frame, now_ms=12_000, now_mono=12.0)
            time.sleep(0.1)
            self.assertEqual(rs.reset_calls, 1)
            self.assertEqual(len(ducks), 1)

            # Stale ref also fails open and allows wake
            svc.armed_until_ms = 0
            ap.ref_amp = 0.05
            ap.stale = True
            ms.queue_result(True, 0.82)
            svc._ingest_pcm16_frame(frame, now_ms=14_000, now_mono=14.0)
            time.sleep(0.1)
            self.assertEqual(len(ducks), 2)

    def test_6_remote_mic_uses_strong_threshold_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ducks: list[str] = []
            svc, ms, rs, ap = _make_service(root, duck_calls=ducks)
            ap.active = False  # bypass_aec=True for remote_mic still reads unshifted ref!
            frame = np.full(1280, 0.04, dtype=np.float32)

            # Moderate ref score 0.25 (< 0.45): room mic would veto, chest remote_mic allows!
            rs.queue_result(False, 0.25)
            ms.queue_result(True, 0.80)
            svc._ingest_pcm16_frame(frame, bypass_aec=True, remote_mic=True, now_ms=10_000, now_mono=10.0)
            time.sleep(0.1)
            self.assertEqual(len(ducks), 1)
            self.assertEqual(svc.status_dict()["refVeto"]["vetoedWakes"], 0)

            svc.armed_until_ms = 0
            # Strong ref score 0.60 (>= 0.45): chest remote_mic ALSO vetoed!
            rs.queue_result(False, 0.60)
            ms.queue_result(True, 0.80)
            svc._ingest_pcm16_frame(frame, bypass_aec=True, remote_mic=True, now_ms=12_000, now_mono=12.0)
            time.sleep(0.1)
            self.assertEqual(len(ducks), 1)
            self.assertEqual(svc.status_dict()["refVeto"]["vetoedWakes"], 1)

    def test_7_tier2_rescues_human_during_veto_and_drops_tv_match(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            emitted: list[str] = []

            def fake_asr(audio16: np.ndarray, prompt: str, hotwords: str) -> str:
                # Marker amplitude distinguishes mic utterance (0.2) from ref slice (0.7)
                pk = float(np.max(np.abs(audio16))) if audio16.size else 0.0
                if pk >= 0.5:
                    return "Hey Jarvis, close the gym."
                if pk >= 0.3:
                    return "never mind the song lyrics"
                return "Hey Jarvis, 225 for 10."

            svc, ms, rs, ap = _make_service(root, emitted=emitted, asr_fn=fake_asr)
            t = threading.Thread(target=svc._asr_worker_loop, daemon=True)
            t.start()
            try:
                mic_utt = np.full(16_000, 0.2, dtype=np.float32)

                # Case A: Line-In does NOT say Hey Jarvis -> Tier-2 rescue emits!
                ref_song = np.full(16_000, 0.35, dtype=np.float32)
                svc._enqueue_utterance(
                    (mic_utt, False, True, 0.99, {"refVetoCheck": True, "refOwwScore": 0.22, "refSlice": ref_song})
                )
                for _ in range(30):
                    if svc.status_dict()["refVeto"]["tier2RescuesDuringVeto"] >= 1:
                        break
                    time.sleep(0.05)
                time.sleep(0.08)
                self.assertEqual(svc.status_dict()["refVeto"]["tier2RescuesDuringVeto"], 1)
                self.assertEqual(len(emitted), 1)
                self.assertIn("225 for 10", emitted[0])

                # Case B: Line-In DOES say "Hey Jarvis, close the gym." -> hard-dropped!
                ref_tv_cmd = np.full(16_000, 0.7, dtype=np.float32)
                svc._enqueue_utterance(
                    (mic_utt, False, True, 0.99, {"refVetoCheck": True, "refOwwScore": 0.65, "refSlice": ref_tv_cmd})
                )
                for _ in range(30):
                    if svc.status_dict()["refVeto"]["tier2TvDrops"] >= 1:
                        break
                    time.sleep(0.05)
                time.sleep(0.08)
                self.assertEqual(svc.status_dict()["refVeto"]["tier2TvDrops"], 1)
                self.assertEqual(len(emitted), 1)
                evs = _read_jsonl(root / "logs" / "voice_events.jsonl")
                t2_drops = [e for e in evs if e.get("refVetoDropped")]
                self.assertEqual(len(t2_drops), 1)
                self.assertEqual(t2_drops[0]["reason"], "linein_tier2_wake_match")
            finally:
                svc._stop_event.set()
                t.join(timeout=1.5)


class NightlyLineInVetoAuditTests(unittest.TestCase):
    def test_8_nightly_audit_rollup_false_duck_exclusion_anomaly_and_markdown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            day = "2026-12-16"
            ts_ms = int(datetime.strptime(day + " 18:30:00", "%Y-%m-%d %H:%M:%S").timestamp() * 1000)
            clip_dir = root / "veto_clips"
            clip_dir.mkdir(parents=True, exist_ok=True)
            (clip_dir / f"veto_{ts_ms}.wav").write_bytes(b"RIFF")

            events = [
                {
                    "kind": "ref_veto_rollup",
                    "activeSec": 600.0,
                    "blockedSec": 9.0,  # 1.5% > 1.0% threshold -> triggers anomaly
                    "episodes": 12,
                    "buckets": {"0.10": 18, "0.15": 12, "0.20": 7, "0.35": 3, "0.50": 1},
                    "vetoedWakes": 2,
                    "allowedWakes": 4,
                    "tier2RescuesDuringVeto": 1,
                    "tier2TvDrops": 1,
                },
                {
                    "kind": "wake_tier1",
                    "tsMs": ts_ms,
                    "score": 0.49,
                    "ducked": False,
                    "vetoed": True,
                    "reason": "linein_ref_oww_veto",
                    "aecActive": True,
                },
                {
                    "kind": "utterance",
                    "tsMs": ts_ms + 500,
                    "tier": "tier2_rescue",
                    "emitted": False,
                    "refVetoDropped": True,
                },
                {
                    "kind": "wake_tier1",
                    "tsMs": ts_ms + 900,
                    "score": 0.48,
                    "ducked": False,
                    "vetoed": True,
                    "reason": "linein_song_bank_veto",
                    "songBankId": "sb_123",
                    "aecActive": True,
                },
            ]

            # match_live_events MUST NOT count either ref_oww or song_bank vetoed wake_tier1 as a false duck!
            sc = match_live_events([], events)
            self.assertEqual(sc["falseDucks"], 0)

            veto_sum = summarize_linein_veto_events(events, root_dir=root, target_date=day)
            self.assertAlmostEqual(veto_sum["activeMin"], 10.0, places=2)
            self.assertAlmostEqual(veto_sum["blockedSec"], 9.0, places=1)
            self.assertAlmostEqual(veto_sum["dutyCyclePct"], 1.5, places=3)
            self.assertEqual(veto_sum["vetoedWakes"], 2)
            self.assertEqual(veto_sum["allowedDenonWakes"], 4)
            self.assertEqual(veto_sum["tier2RescuesDuringVeto"], 1)
            self.assertEqual(veto_sum["tier2TvDrops"], 1)
            self.assertEqual(veto_sum["proofClipCount"], 1)
            self.assertEqual(veto_sum["buckets"]["0.15"], 12)

            summary = {
                "date": day,
                "generatedAt": f"{day}T02:00:00",
                "elapsedSec": 12.0,
                "whisperModel": "medium.en",
                "whisperDevice": "cuda",
                "configSource": "live",
                "wakeWords": ["hey jarvis"],
                "audioMinutes": 10.0,
                "refCoveragePct": 100.0,
                "windows": [],
                "scorecard": sc,
                "baselineSweep": {
                    "label": "hey_jarvis_v0.1 thr=0.46",
                    "landed": 0,
                    "total_commands": 0,
                    "tier1_hits": 0,
                    "tier2_hits": 0,
                    "false_ducks": 0,
                    "false_emits": 0,
                    "score": 100.0,
                    "is_baseline": True,
                    "auto_apply_eligible": False,
                },
                "leaderboard": [],
                "commands": [],
                "tuning": {"applied": False, "proposed": False, "reason": "ok", "recommendedDelta": {}},
                "lineInVeto": veto_sum,
            }
            anom = assess_audit_anomalies(summary, events)
            self.assertTrue(anom["needsReview"])
            self.assertTrue(any("duty cycle" in r for r in anom["reasons"]))
            summary["anomalies"] = anom

            md = render_markdown_report(summary)
            self.assertIn("## Line-In Veto Audit", md)
            self.assertIn("`>= 0.15` | `12`", md)
            self.assertIn("`2` vetoed / `4` allowed", md)
            self.assertIn("`1` rescued / `1` TV-dropped", md)


def _unit_vec(seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    v = rng.standard_normal(1536).astype(np.float32)
    return (v / float(np.linalg.norm(v))).astype(np.float32)


class LineInSongBankAndPurePttTests(unittest.TestCase):
    def test_9_song_bank_2strike_autolearn_veto_and_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ducks: list[str] = []
            svc, ms, rs, ap = _make_service(root, duck_calls=ducks)
            frame = np.full(1280, 0.04, dtype=np.float32)
            song_emb = _unit_vec(101)

            # 1) Ref OWW is low (0.02), mic triggers (0.52) over loud -30dB Line-In -> ducks & arms
            rs.next_emb = song_emb
            rs.queue_result(False, 0.02)
            ms.queue_result(True, 0.52)
            now_m = time.monotonic()
            svc._ingest_pcm16_frame(frame, now_ms=1_797_380_100_000, now_mono=now_m)
            time.sleep(0.08)
            self.assertEqual(len(ducks), 1)
            self.assertEqual(svc.status_dict()["refVeto"]["songBankActive"], 0)

            # 2) Strike 1 (empty_asr drop) goes to pending even for mic=0.52 (<0.60)
            with svc._ref_veto_lock:
                snap = svc._pending_wake_ref_snap
                svc._pending_wake_ref_snap = None
            res_learn1 = svc._maybe_learn_false_duck_song(snap, transcript="Wait wait wait for me sister", reason="empty_asr")
            self.assertEqual(res_learn1, "pending_1strike")
            st1 = svc.status_dict()["refVeto"]
            self.assertEqual(st1["songBankActive"], 0)
            self.assertEqual(st1["songBankPending"], 1)

            # 3) Strike 2 on the same song snapshot promotes to active!
            res_learn2 = svc._maybe_learn_false_duck_song(snap, transcript="Wait wait wait for me sister", reason="empty_asr")
            self.assertEqual(res_learn2, "promoted_2strike")
            st = svc.status_dict()["refVeto"]
            self.assertEqual(st["songBankActive"], 1)
            self.assertEqual(st["songBankPending"], 0)
            self.assertEqual(st["songBankLearned"], 1)

            # 3) Later playback of slightly perturbed repeat song (sim >= 0.93) vetoes even when ref_oww=0.01!
            svc.armed_until_ms = 0
            svc._oww_awaiting_cmd = False
            repeat_emb = song_emb * 0.98 + _unit_vec(102) * 0.15
            repeat_emb = (repeat_emb / float(np.linalg.norm(repeat_emb))).astype(np.float32)
            rs.next_emb = repeat_emb
            rs.queue_result(False, 0.01)
            ms.queue_result(True, 0.51)
            svc._ingest_pcm16_frame(frame, now_ms=1_797_380_200_000, now_mono=time.monotonic())
            time.sleep(0.08)
            self.assertEqual(len(ducks), 1)  # Vetoed!
            self.assertEqual(svc.status_dict()["refVeto"]["songBankVetoed"], 1)

            evs = _read_jsonl(root / "logs" / "voice_events.jsonl")
            sb_veto = [e for e in evs if e.get("kind") == "wake_tier1" and e.get("reason") == "linein_song_bank_veto"]
            self.assertEqual(len(sb_veto), 1)

            # 4) Reloading RoomVoiceService from disk restores the active fingerprint
            svc2, _, _, _ = _make_service(root)
            self.assertEqual(svc2.status_dict()["refVeto"]["songBankActive"], 1)

    def test_10_song_bank_2strike_and_exclusions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            svc, ms, rs, ap = _make_service(root)
            svc._last_manual_wake_mono = 0.0
            emb_a = _unit_vec(201)

            # A) Exclusions: lone "Hey Jarvis" or "jarvis" token or quiet Line-In or recent manual wake NEVER learns
            self.assertEqual(
                svc._maybe_learn_false_duck_song(
                    {"tsMs": 1000, "emb": emb_a, "micScore": 0.48, "lineInDb": -30.0},
                    transcript="Hey Jarvis.",
                    reason="test",
                ),
                "human_wake_detected",
            )
            self.assertEqual(
                svc._maybe_learn_false_duck_song(
                    {"tsMs": 1000, "emb": emb_a, "micScore": 0.48, "lineInDb": -30.0},
                    transcript="jarvis hold on",
                    reason="test",
                ),
                "human_wake_detected",
            )
            self.assertEqual(
                svc._maybe_learn_false_duck_song(
                    {"tsMs": 1000, "emb": emb_a, "micScore": 0.48, "lineInDb": -30.0},
                    transcript="jarviss hold on",
                    reason="test",
                ),
                "human_wake_token",
            )
            self.assertEqual(
                svc._maybe_learn_false_duck_song(
                    {"tsMs": 1000, "emb": emb_a, "micScore": 0.48, "lineInDb": -65.0},
                    transcript="",
                    reason="test",
                ),
                "quiet_linein",
            )
            svc._last_manual_wake_mono = time.monotonic()
            self.assertEqual(
                svc._maybe_learn_false_duck_song(
                    {"tsMs": 1000, "emb": emb_a, "micScore": 0.48, "lineInDb": -30.0},
                    transcript="",
                    reason="test",
                ),
                "near_manual_wake",
            )
            svc._last_manual_wake_mono = 0.0

            # B) 2-strike promotion for strong micScore >= 0.60
            s1 = svc._maybe_learn_false_duck_song(
                {"tsMs": 2000, "emb": emb_a, "micScore": 0.85, "lineInDb": -32.0},
                transcript="",
                reason="empty_asr",
            )
            self.assertEqual(s1, "pending_1strike")
            self.assertEqual(svc.status_dict()["refVeto"]["songBankActive"], 0)
            self.assertEqual(svc.status_dict()["refVeto"]["songBankPending"], 1)

            s2 = svc._maybe_learn_false_duck_song(
                {"tsMs": 3000, "emb": emb_a, "micScore": 0.82, "lineInDb": -31.0},
                transcript="",
                reason="empty_asr",
            )
            self.assertEqual(s2, "promoted_2strike")
            self.assertEqual(svc.status_dict()["refVeto"]["songBankActive"], 1)
            self.assertEqual(svc.status_dict()["refVeto"]["songBankPending"], 0)

    def test_11_mic_profile_isolation_and_purge(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            svc, _, _, _ = _make_service(root)
            svc._last_manual_wake_mono = 0.0
            emb_s330 = _unit_vec(301)
            emb_441 = _unit_vec(302)

            svc.update_config({"deviceMatch": "PowerConf S330"})
            self.assertEqual(
                svc._maybe_learn_false_duck_song(
                    {"tsMs": 1000, "emb": emb_s330, "micScore": 0.49, "lineInDb": -32.0},
                    transcript="",
                    reason="test",
                ),
                "pending_1strike",
            )
            self.assertEqual(
                svc._maybe_learn_false_duck_song(
                    {"tsMs": 1100, "emb": emb_s330, "micScore": 0.49, "lineInDb": -32.0},
                    transcript="",
                    reason="test",
                ),
                "promoted_2strike",
            )
            self.assertEqual(svc.status_dict()["refVeto"]["songBankActive"], 1)
            self.assertEqual(svc.status_dict()["refVeto"]["micProfile"], "PowerConf S330")

            # Switch to INMP441_Array -> S330 fingerprint must NOT apply
            svc.update_config({"deviceMatch": "INMP441_Array"})
            self.assertEqual(svc.status_dict()["refVeto"]["songBankActive"], 0)
            self.assertEqual(
                svc._maybe_learn_false_duck_song(
                    {"tsMs": 2000, "emb": emb_441, "micScore": 0.50, "lineInDb": -32.0},
                    transcript="",
                    reason="test",
                ),
                "pending_1strike",
            )
            self.assertEqual(
                svc._maybe_learn_false_duck_song(
                    {"tsMs": 2100, "emb": emb_441, "micScore": 0.50, "lineInDb": -32.0},
                    transcript="",
                    reason="test",
                ),
                "promoted_2strike",
            )
            self.assertEqual(svc.status_dict()["refVeto"]["songBankActive"], 1)

            # Purge INMP441_Array only -> S330 stays intact!
            res = svc.purge_ref_song_bank(all_profiles=False)
            self.assertEqual(res["removedActive"], 1)
            self.assertEqual(res["remainingActive"], 1)
            svc.update_config({"deviceMatch": "PowerConf S330"})
            self.assertEqual(svc.status_dict()["refVeto"]["songBankActive"], 1)

            # Purge all profiles -> empty
            res_all = svc.purge_ref_song_bank(all_profiles=True)
            self.assertEqual(res_all["remainingActive"], 0)

    def test_12_pure_true_ptt_no_early_vad_cut_and_jam_cap(self) -> None:
        # Build synthetic stream: 0.4s speech -> 1.2s silence -> 0.4s speech -> EOF (total 2.0s)
        t_seg = np.arange(int(0.4 * SAMPLE_RATE_16K), dtype=np.float32) / float(SAMPLE_RATE_16K)
        sp = (0.35 * np.sin(2.0 * np.pi * 320.0 * t_seg)).astype(np.float32)
        sil = np.zeros(int(1.2 * SAMPLE_RATE_16K), dtype=np.float32)
        full = np.concatenate([sp, sil, sp])
        frames = [full[i : i + 512] for i in range(0, len(full), 512)]

        # In Pure True PTT mode, must NOT cut during the 1.2s silence; ends with ptt_release at EOF (~2.0s)
        audio_ptt, stats_ptt = _vad_cut_remote_pcm(iter(frames), max_sec=6.0, ptt_mode=True, vad=None)
        self.assertEqual(stats_ptt["stop_reason"], "ptt_release")
        self.assertGreaterEqual(len(audio_ptt), int(1.9 * SAMPLE_RATE_16K))

        # Jam safety cap still stops at max_sec=1.5s
        long_frames = [np.full(512, 0.25, dtype=np.float32) for _ in range(100)]
        audio_cap, stats_cap = _vad_cut_remote_pcm(iter(long_frames), max_sec=1.5, ptt_mode=True, vad=None)
        self.assertEqual(stats_cap["stop_reason"], "max_sec")
        self.assertLessEqual(len(audio_cap), int(1.65 * SAMPLE_RATE_16K))

    def test_13_song_bank_21day_trial_reminder_and_mic_profile_reset(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # Day 0 (2026-12-16, PowerConf S330) -> starts 21-day window ending 2027-01-06
            t0 = evaluate_song_bank_trial(root, target_date="2026-12-16", mic_profile="PowerConf S330", persist=True)
            self.assertEqual(t0["daysElapsed"], 0)
            self.assertFalse(t0["reviewDue"])
            self.assertEqual(t0["dueDate"], "2027-01-06")
            self.assertEqual(t0["verdict"], "in_progress")

            # Day 21 (2027-01-06, 0 active / 0 hits) -> reviewDue, anomaly, Markdown, and ntfy reminder!
            veto_sum = summarize_linein_veto_events(
                [],
                root_dir=root,
                target_date="2027-01-06",
                mic_profile="PowerConf S330",
            )
            trial = veto_sum["songBankTrial"]
            self.assertEqual(trial["daysElapsed"], 21)
            self.assertTrue(trial["reviewDue"])
            self.assertTrue(trial["firstReminderDue"])
            self.assertEqual(trial["verdict"], "recommend_remove")

            summary = {
                "date": "2027-01-06",
                "generatedAt": "2027-01-06T02:00:00",
                "elapsedSec": 5.0,
                "whisperModel": "medium.en",
                "whisperDevice": "cuda",
                "configSource": "live",
                "wakeWords": ["hey jarvis"],
                "audioMinutes": 60.0,
                "refCoveragePct": 100.0,
                "windows": [],
                "scorecard": match_live_events([], []),
                "baselineSweep": {
                    "label": "hey_jarvis_v0.1 thr=0.46",
                    "landed": 0,
                    "total_commands": 0,
                    "tier1_hits": 0,
                    "tier2_hits": 0,
                    "false_ducks": 0,
                    "false_emits": 0,
                    "score": 100.0,
                    "is_baseline": True,
                    "auto_apply_eligible": False,
                },
                "leaderboard": [],
                "commands": [],
                "tuning": {"applied": False, "proposed": False, "reason": "ok"},
                "lineInVeto": veto_sum,
            }
            anom = assess_audit_anomalies(summary, [])
            self.assertTrue(anom["needsReview"])
            self.assertTrue(any("21-day Song Bank audit due" in r for r in anom["reasons"]))

            md = render_markdown_report(summary)
            self.assertIn("Song Bank 21-Day Trial", md)
            self.assertIn("REVIEW DUE", md)

            ntfy = build_morning_ntfy_payload(summary, root / "audits" / "2027-01-06_voice_audit.md")
            self.assertIn("21-day Song Bank audit due", ntfy["message"])

            # Mark reminded on 2027-01-06 -> returns firstReminderDue=True on the trigger call,
            # records remindedAt, and stays False on subsequent days (no daily nag).
            t_after = evaluate_song_bank_trial(
                root,
                target_date="2027-01-06",
                mic_profile="PowerConf S330",
                persist=True,
                mark_reminded=True,
            )
            self.assertEqual(t_after["remindedAt"], "2027-01-06")
            self.assertTrue(t_after["firstReminderDue"])
            t_next_day = evaluate_song_bank_trial(
                root,
                target_date="2027-01-07",
                mic_profile="PowerConf S330",
                persist=True,
            )
            self.assertFalse(t_next_day["firstReminderDue"])

            # Switching mic_profile to INMP441_Array automatically starts a fresh 21-day trial!
            t_new = evaluate_song_bank_trial(
                root,
                target_date="2027-01-07",
                mic_profile="INMP441_Array",
                persist=True,
            )
            self.assertTrue(t_new["profileReset"])
            self.assertEqual(t_new["previousProfile"], "PowerConf S330")
            self.assertEqual(t_new["startedAt"], "2027-01-07")
            self.assertEqual(t_new["dueDate"], "2027-01-28")
            self.assertFalse(t_new["reviewDue"])

    def test_14_borderline_preduck_asr_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ducks: list[str] = []
            svc, _, _, aec = _make_service(root, duck_calls=ducks)
            aec.line_in_db = -31.0
            pre_calls: list[str] = []
            next_txt = {"v": ""}

            def fake_preduck(audio16: np.ndarray, prompt: str) -> str:
                pre_calls.append(f"{audio16.size}:{prompt}")
                return next_txt["v"]

            svc._preduck_asr_fn = fake_preduck
            frame = np.full(1280, 0.04, dtype=np.float32)
            for _ in range(10):  # 0.8s into _pc_ring (>= 0.5s guard)
                svc._pc_ring_push(frame, None)

            # 1) Borderline music (0.51 < 0.62) + non-wake lyrics -> REJECTED before ducking!
            next_txt["v"] = "You show them?"
            svc._on_oww_wake_detected(0.51)
            self.assertEqual(len(pre_calls), 1)
            self.assertEqual(len(ducks), 0)
            self.assertEqual(svc.status_dict()["refVeto"]["preduckRejected"], 1)
            evs = _read_jsonl(root / "logs" / "voice_events.jsonl")
            rej = [e for e in evs if e.get("reason") == "preduck_asr_reject"]
            self.assertEqual(len(rej), 1)
            self.assertFalse(rej[0]["ducked"])
            self.assertTrue(rej[0]["vetoed"])
            self.assertEqual(match_live_events([], evs)["falseDucks"], 0)

            # 2) Borderline music (0.49 < 0.62) + confirmed "Hey Jarvis." -> ALLOWED to duck!
            next_txt["v"] = "Hey Jarvis."
            svc._on_oww_wake_detected(0.49)
            self.assertEqual(len(pre_calls), 2)
            self.assertEqual(len(ducks), 1)
            self.assertEqual(svc.status_dict()["refVeto"]["preduckAllowed"], 1)

            # 3) Confident wake (0.72 >= 0.62) over music -> BYPASSES pre-duck ASR (0ms extra delay)!
            svc._on_oww_wake_detected(0.72)
            self.assertEqual(len(pre_calls), 2)
            self.assertEqual(len(ducks), 2)

            # 4) Quiet room (-70 dB <= -48 dB) -> BYPASSES pre-duck ASR even for 0.51!
            aec.line_in_db = -70.0
            svc._on_oww_wake_detected(0.51)
            self.assertEqual(len(pre_calls), 2)
            self.assertEqual(len(ducks), 3)

    def test_15_dual_wake_hey_jarvis_plus_hey_apollo(self) -> None:
        self.assertEqual(resolve_oww_model_name("hey apollo"), "hey_apollo_v0.1")
        self.assertTrue(matches_wake_word("Hey Apollo, 225 for 8", "hey apollo"))
        self.assertEqual(strip_wake_word("Hey Apollo, open the gym", "hey apollo"), "open the gym")

        # Test OpenWakeWordSpotter multi-model loading + winning wake tracking (using disk models if present)
        oww_dir = Path(r"S:\ArmoryCam\models\openwakeword")
        if (oww_dir / "hey_jarvis_v0.1.onnx").is_file() and (oww_dir / "hey_apollo_v0.1.onnx").is_file():
            spotter = OpenWakeWordSpotter(
                models_dir=oww_dir,
                model_name="hey_jarvis_v0.1",
                extra_model_names=("hey_apollo_v0.1",),
                threshold=0.46,
            )
            self.assertTrue(spotter.load(), spotter.load_error)
            self.assertEqual(len(spotter._model_keys), 2)

        # Fake dual-model predict test for last_triggered_wake()
        class _FakeMultiOww:
            models = {"hey_jarvis_v0.1": object(), "hey_apollo_v0.1": object()}
            def reset(self) -> None: pass
            def predict(self, _pcm: np.ndarray) -> dict[str, float]:
                return {"hey_jarvis_v0.1": 0.12, "hey_apollo_v0.1": 0.88}

        fake_sp = OpenWakeWordSpotter(
            model_name="hey_jarvis_v0.1",
            extra_model_names=("hey_apollo_v0.1",),
            threshold=0.46,
            oww_model=_FakeMultiOww(),
        )
        fake_sp._model_keys = ["hey_jarvis_v0.1", "hey_apollo_v0.1"]
        trig, pk = fake_sp.push_samples(np.zeros(1280, dtype=np.float32), now_mono=10.0)
        self.assertTrue(trig)
        self.assertAlmostEqual(pk, 0.88, places=2)
        self.assertEqual(fake_sp.last_triggered_wake(), "hey apollo")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ducks: list[str] = []
            svc, _, _, aec = _make_service(root, duck_calls=ducks)
            svc.update_config({"wakeWord": "hey jarvis", "extraWakeWords": ["hey apollo"]})
            aec.line_in_db = -31.0
            pre_prompts: list[str] = []

            def fake_preduck(audio16: np.ndarray, prompt: str) -> str:
                pre_prompts.append(prompt)
                return "Hey Apollo."

            svc._preduck_asr_fn = fake_preduck
            frame = np.full(1280, 0.04, dtype=np.float32)
            for _ in range(10):
                svc._pc_ring_push(frame, None)

            svc._on_oww_wake_detected(0.51, triggered_wake="hey apollo")
            self.assertEqual(pre_prompts[-1], "Hey Apollo.")
            self.assertEqual(len(ducks), 1)

            svc._last_oww_wake_word = "hey apollo"
            entry = svc._emit_transcript("Hey Apollo, 225 for 8", 120, from_oww=True, oww_score=0.88)
            self.assertTrue(entry["emitted"])
            self.assertTrue(entry["wakeMatched"])
            self.assertEqual(entry["transcript"], "Hey Jarvis, 225 for 8")


if __name__ == "__main__":
    unittest.main()
