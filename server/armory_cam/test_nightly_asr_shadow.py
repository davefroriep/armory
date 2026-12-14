"""Unit tests for nightly_asr_shadow metrics, undo/retry detection, history rollup & report integration."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from server.armory_cam import nightly_voice_audit as nva
from server.armory_cam.nightly_asr_shadow import (
    detect_user_corrections,
    evaluate_clip_records,
    render_shadow_markdown,
    update_shadow_history,
)


def _rec(
    *,
    ts_ms: int = 1_000_000,
    ref_txt: str = "225 for 10.",
    base_txt: str = "225 for 10.",
    base_lp: float = -0.35,
    base_ms: float = 210.0,
    tiny_txt: str = "225 for 10.",
    tiny_lp: float = -0.30,
    tiny_ms: float = 130.0,
    small_txt: str = "225 for 10.",
    small_lp: float = -0.40,
    small_ms: float = 590.0,
    para_txt: str = "225 for 10.",
    para_ms: float = 360.0,
    nlms_txt: str | None = None,
    nlms_lp: float | None = None,
    kim_txt: str | None = None,
    kim_lp: float | None = None,
    pc_small_txt: str | None = None,
    pc_small_lp: float | None = None,
    channels: int = 2,
    is_silence: bool = False,
    live_transcript: str = "225 for 10.",
) -> dict:
    return {
        "tsMs": ts_ms,
        "channels": channels,
        "is_silence": is_silence,
        "live_transcript": live_transcript,
        "ref_txt": ref_txt,
        "base_txt": base_txt,
        "base_lp": base_lp,
        "base_ms": base_ms,
        "tiny_txt": tiny_txt,
        "tiny_lp": tiny_lp,
        "tiny_ms": tiny_ms,
        "small_txt": small_txt,
        "small_lp": small_lp,
        "small_ms": small_ms,
        "para_txt": para_txt,
        "para_ms": para_ms,
        "nlms_txt": nlms_txt,
        "nlms_lp": nlms_lp,
        "nlms_ms": 120.0 if nlms_txt is not None else None,
        "kim_txt": kim_txt,
        "kim_lp": kim_lp,
        "kim_ms": 480.0 if kim_txt is not None else None,
        "pc_small_txt": pc_small_txt,
        "pc_small_lp": pc_small_lp,
    }


class NightlyAsrShadowTests(unittest.TestCase):
    def test_detect_user_corrections_15s_window(self) -> None:
        clips = [
            {"tsMs": 100_000, "live_transcript": "300 for 12."},
            {"tsMs": 106_000, "live_transcript": "Undo."},
            {"tsMs": 200_000, "live_transcript": "320."},
            {"tsMs": 205_000, "live_transcript": "300 for 20."},
            {"tsMs": 300_000, "live_transcript": "225 for 10."},
            {"tsMs": 330_000, "live_transcript": "Last set was 225 for 8."},  # >15s later -> NOT flagged
        ]
        evs = [{"kind": "utterance", "tsMs": 304_000, "transcript": "Hey Jarvis, change last set to 225 for 8"}]
        flags = detect_user_corrections(clips, evs)
        self.assertEqual(flags, [True, False, True, False, True, False])

    def test_evaluate_clip_records_4_metrics_and_saves(self) -> None:
        recs = [
            # 1) Easy Stage-1 match across all
            _rec(ts_ms=10_000),
            # 2) Loud set: tiny/base fail ('320.'), Parakeet nails -> Parakeet save!
            _rec(
                ts_ms=30_000,
                ref_txt="300 for 20.",
                tiny_txt="320.", tiny_lp=-0.40,
                base_txt="320.", base_lp=-0.42,
                small_txt="320.", small_lp=-0.45,
                para_txt="300 for 20.",
            ),
            # 3) Loud set: tiny/base/small/para miss, Kim AI nails -> Kim save!
            _rec(
                ts_ms=50_000,
                ref_txt="300 for 20.",
                tiny_txt="320.", base_txt="320.", small_txt="320.", para_txt="",
                nlms_txt="320.", nlms_lp=-0.50,
                kim_txt="300 for 20.", kim_lp=-0.55,
            ),
            # 4) MK2 NLMS save where base & small missed
            _rec(
                ts_ms=70_000,
                ref_txt="185 for 8.",
                tiny_txt="320.", base_txt="320.", small_txt="320.", para_txt="",
                nlms_txt="185 for 8.", nlms_lp=-0.52,
            ),
            # 5) PowerConf third-opinion save
            _rec(
                ts_ms=90_000,
                ref_txt="135 for 12.",
                tiny_txt="320.", base_txt="320.", small_txt="320.", para_txt="",
                pc_small_txt="135 for 12.", pc_small_lp=-0.58,
            ),
            # 6) True silence -> must NOT trigger false alarm
            _rec(
                ts_ms=110_000,
                ref_txt="", is_silence=True, live_transcript="",
                tiny_txt="Check.", tiny_lp=-1.10,
                base_txt="Check.", base_lp=-1.20,
                small_txt="Check.", small_lp=-1.35,
                para_txt="",
            ),
        ]
        res = evaluate_clip_records(recs)
        self.assertEqual(res["clipCount"], 6)
        self.assertEqual(res["spokenCount"], 5)
        self.assertEqual(res["silenceCount"], 1)
        self.assertEqual(res["saves"]["parakeet"], 1)
        self.assertEqual(res["saves"]["mk2Nlms"], 1)
        self.assertEqual(res["saves"]["kimAi"], 1)
        self.assertEqual(res["saves"]["powerconf"], 1)
        bm = res["models"]["base"]
        self.assertEqual(bm["wrongSetCount"], 0)
        self.assertEqual(bm["silenceFalseAlarms"], 0)
        self.assertEqual(bm["stage1Hits"], 2)
        self.assertEqual(bm["finalHits"], 5)
        self.assertGreater(bm["medianMs"], 0)

    def test_history_upsert_and_report_rendering(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            audits = Path(td)
            e1 = {
                "date": "2026-12-13", "clipCount": 10, "spokenCount": 9, "silenceCount": 1,
                "saves": {"parakeet": 2, "mk2Nlms": 1, "kimAi": 1, "powerconf": 0, "userCorrections": 0},
                "models": {
                    "tiny": {"label": "tiny.en + Parakeet", "spokenCount": 9, "stage1Hits": 6, "finalHits": 9, "wrongSetCount": 0, "firstTryStage1Pct": 66.7, "finalCatchPct": 100.0, "wrongSetPct": 0.0, "medianMs": 365, "p95Ms": 1400, "silenceFalseAlarms": 0},
                    "base": {"label": "base.en + Parakeet (live)", "spokenCount": 9, "stage1Hits": 8, "finalHits": 9, "wrongSetCount": 0, "firstTryStage1Pct": 88.9, "finalCatchPct": 100.0, "wrongSetPct": 0.0, "medianMs": 370, "p95Ms": 1200, "silenceFalseAlarms": 0},
                    "small": {"label": "small.en + Parakeet", "spokenCount": 9, "stage1Hits": 8, "finalHits": 9, "wrongSetCount": 0, "firstTryStage1Pct": 88.9, "finalCatchPct": 100.0, "wrongSetPct": 0.0, "medianMs": 595, "p95Ms": 1350, "silenceFalseAlarms": 0},
                },
            }
            # Upsert twice on same date -> stays 1 row, then add day 2 -> 2-day rolling
            update_shadow_history(audits, e1)
            update_shadow_history(audits, e1)
            e2 = dict(e1, date="2026-12-14")
            roll = update_shadow_history(audits, e2)
            self.assertEqual(roll["days"], 2)
            self.assertEqual(roll["totalSpoken"], 18)
            self.assertEqual(roll["saves"]["parakeet"], 4)

            e2["rolling"] = roll
            md = "\n".join(render_shadow_markdown(e2))
            self.assertIn("Who Earned Their Keep", md)
            self.assertIn("2-Day Rolling Total", md)

            # Full nightly_voice_audit report + ntfy digest include shadow summary cleanly
            summary = {
                "date": "2026-12-14", "generatedAt": "2026-12-14T02:05:00", "elapsedSec": 45.0,
                "whisperModel": "medium.en", "whisperDevice": "cuda/int8_float16", "configSource": "live",
                "wakeWords": ["hey jarvis"], "audioMinutes": 10.0, "refCoveragePct": 90.0,
                "windows": [], "commands": [],
                "scorecard": {"source": "live", "totalCommands": 4, "landed": 4, "tier1Hits": 3, "tier2Hits": 1, "missed": 0, "falseDucks": 0, "falseEmits": 0, "btButtonEmits": 2, "manualWakeEmits": 0, "hitRatePct": 100.0, "tier1RatePct": 75.0, "score": 100.0},
                "baselineSweep": {"label": "live", "score": 100.0, "landed": 4, "total_commands": 4, "tier1_hits": 3, "tier2_hits": 1, "false_ducks": 0, "false_emits": 0},
                "leaderboard": [], "tuning": {"applied": False, "proposed": False, "reason": "Optimal"},
                "asrShadow": e2,
            }
            full_md = nva.render_markdown_report(summary)
            self.assertIn("Clicker & Dual-Brain Shadow Audit", full_md)
            ntfy = nva.build_morning_ntfy_payload(summary, audits / "2026-12-14_voice_audit.md")
            self.assertIn("Dual-Brain (9 clips): base+Para 89% 1st-try", ntfy["message"])


if __name__ == "__main__":
    unittest.main()
