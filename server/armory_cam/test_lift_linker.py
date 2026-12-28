"""Unit tests for lift_linker.py (Layer 1 verified lifts, Layer 2 5-frame strip, Finish reconcile)."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

import cv2
import numpy as np

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

import lift_linker as ll  # noqa: E402


def _make_fake_jpg(w: int = 160, h: int = 120) -> bytes:
    img = np.full((h, w, 3), (40, 80, 120), dtype=np.uint8)
    ok, buf = cv2.imencode(".jpg", img)
    assert ok
    return buf.tobytes()


class _FakeSeg:
    def __init__(self, path: Path, start_ms: int, end_ms: int) -> None:
        self.path = path
        self.start_ms = start_ms
        self.end_ms = end_ms


class _FakeService:
    def __init__(self, root: Path, *, segs: list[_FakeSeg], samples: list[dict]) -> None:
        self.root = root
        self.tapes_root = root / "tapes"
        self.clips_root = root / "clips"
        self.previews_root = root / "previews"
        self.tapes_root.mkdir(parents=True, exist_ok=True)
        self.clips_root.mkdir(parents=True, exist_ok=True)
        self.previews_root.mkdir(parents=True, exist_ok=True)
        self._segs = segs
        self._samples = samples
        self._cam = SimpleNamespace(name="Smith Cam", motion_threshold=1.8)
        self.saved_clips: list[dict] = []
        self.cut_calls: list[dict] = []
        self.voice = SimpleNamespace(notified=[], notify_pending_attach=lambda n: self.voice.notified.append(n))

    def _find_camera(self, name: str):
        return self._cam

    def _list_camera_segments(self, cam: str, sid: str):
        return list(self._segs)

    def session_samples(self, sid: str):
        return list(self._samples)

    def _map_smart_station(self, cam: str, equip=None, ex_name=None):
        return "smith_bar"

    def _attach_burst_thumbs(self, sid: str, items: list[dict]):
        return [{**it, "thumb": "data:image/jpeg;base64,abc"} for it in items]

    def get_tape_frame_jpeg(self, cam: str, sid: str, t_ms: int, max_w: int = 420):
        return _make_fake_jpg()

    def _clips_for_range(self, min_ms: int, max_ms: int):
        return list(self.saved_clips)

    def cut_clips_multi(self, **kwargs):
        self.cut_calls.append(kwargs)
        d = self.clips_root / "2026-12-19"
        d.mkdir(parents=True, exist_ok=True)
        fn = f"cut_{len(self.cut_calls)}.mp4"
        (d / fn).write_bytes(b"mp4data")
        return [{
            "fileName": fn,
            "camera": kwargs["cameras"][0],
            "lanUrl": f"/clips/2026-12-19/{fn}",
            "durationSec": max(1, (kwargs["end_ms"] - kwargs["start_ms"]) // 1000),
            "startMs": kwargs["start_ms"],
            "endMs": kwargs["end_ms"],
            "bytes": 7,
            "hasAudio": True,
        }]


class TestLiftLinker(unittest.TestCase):
    def test_subtract_claimed_spans_merges_and_pads(self) -> None:
        windows = [(10_000, 100_000), (90_000, 150_000)]
        claimed = [(30_000, 50_000), (120_000, 130_000)]
        gaps = ll.subtract_claimed_spans(windows, claimed, pad_ms=2000, min_gap_ms=5000)
        self.assertEqual(gaps, [(10_000, 28_000), (52_000, 118_000), (132_000, 150_000)])

        tiny = ll.subtract_claimed_spans([(0, 10_000)], [(2000, 8000)], pad_ms=1000, min_gap_ms=5000)
        self.assertEqual(tiny, [])

    def test_detect_stationary_holds_accepts_static_and_rejects_walking(self) -> None:
        def _pf(t: float, cx: float, cy: float, present: bool = True):
            return SimpleNamespace(t=t, present=present, cx=cx, cy=cy)

        static_frames = [_pf(i * 1.0, 0.50 + (0.01 if i % 2 else -0.01), 0.45) for i in range(20)]
        holds = ll.detect_stationary_holds_from_pose(static_frames, min_hold_sec=12.0)
        self.assertEqual(len(holds), 1)
        self.assertEqual(holds[0]["posture"], "hold")
        self.assertEqual(holds[0]["source"], "pose_hold")

        walking_frames = [_pf(i * 1.0, 0.1 + i * 0.04, 0.5) for i in range(20)]
        self.assertEqual(ll.detect_stationary_holds_from_pose(walking_frames, min_hold_sec=12.0), [])

    def test_detect_unclaimed_lifts_rejects_low_reps_caches_and_scores(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp_path = Path(td)
            seg_p = tmp_path / "seg1.mp4"
            seg_p.write_bytes(b"seg")
            t0 = 1_700_000_000_000
            segs = [_FakeSeg(seg_p, t0, t0 + 120_000)]
            samples = [
                {"camera": "Smith Cam", "startMs": t0 + 10_000, "endMs": t0 + 45_000, "energy": 5.0},
                {"camera": "Smith Cam", "startMs": t0 + 60_000, "endMs": t0 + 95_000, "energy": 6.0},
            ]
            svc = _FakeService(tmp_path, segs=segs, samples=samples)
            fake_decoded = [(t0 + i * 500, np.zeros((32, 32, 3), dtype=np.uint8)) for i in range(80)]
            call_count = {"pass": 0}

            def _fake_blocks(pose_frames, **kwargs):
                call_count["pass"] += 1
                return [
                    {"startSec": 2.0, "endSec": 18.0, "posture": "supine", "repCount": 1.0, "peakScore": 0.4},
                    {"startSec": 20.0, "endSec": 45.0, "posture": "supine", "repCount": 10.0, "peakScore": 2.8, "channel": "wrist"},
                ]

            with (
                mock.patch.object(ll.ld, "_merge_motion_gap_coverage", return_value=(segs, samples)),
                mock.patch.object(ll, "_decode_gap_frames_fast", return_value=fake_decoded),
                mock.patch.object(ll.ld, "extract_pose_frames", return_value=[SimpleNamespace(t=i * 0.5, present=True, cx=0.5, cy=0.5) for i in range(10)]),
                mock.patch.object(ll.ld, "_prep_gray_frames", return_value=[]),
                mock.patch.object(ll.ld, "detect_lift_blocks_from_pose", side_effect=_fake_blocks),
            ):
                res1 = ll.detect_unclaimed_lifts_on_tape(
                    svc, "sess1", "Smith Cam",
                    ex_id="barbell-bench-press",
                    ex_name="Barbell Bench Press",
                    target_reps=10,
                    claimed_spans=[(t0 + 60_000, t0 + 95_000)],
                )
                self.assertEqual(len(res1), 1)
                self.assertEqual(res1[0]["source"], "pose_lift")
                self.assertEqual(res1[0]["repCount"], 10.0)
                self.assertGreaterEqual(res1[0]["matchScore"], 35)
                self.assertIn("10 reps", res1[0]["note"])
                self.assertTrue(res1[0]["thumb"].startswith("data:image/jpeg"))

                before = call_count["pass"]
                res2 = ll.detect_unclaimed_lifts_on_tape(
                    svc, "sess1", "Smith Cam",
                    ex_id="barbell-bench-press",
                    ex_name="Barbell Bench Press",
                    target_reps=10,
                    claimed_spans=[(t0 + 60_000, t0 + 95_000)],
                )
                self.assertEqual(len(res2), 1)
                self.assertEqual(call_count["pass"], before)

    def test_identify_5frame_strip_caches_and_handles_quota_pause(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp_path = Path(td)
            svc = _FakeService(tmp_path, segs=[], samples=[])
            t0 = 1_700_000_000_000
            cands = [{"startMs": t0, "endMs": t0 + 30_000, "repCount": 10, "posture": "supine"}]
            workout_exs = [{"exId": "barbell-bench-press", "exName": "Barbell Bench Press", "equip": "barbell", "workingSummary": "225x10"}]

            fake_resp = SimpleNamespace(text=json.dumps({
                "is_lift": True,
                "is_owner": True,
                "ex_id": "barbell-bench-press",
                "ex_name": "Barbell Bench Press",
                "estimated_weight_lb": 225,
                "confidence": 0.92,
                "reason": "2x45 per side",
            }))
            fake_client = SimpleNamespace(models=SimpleNamespace(generate_content=mock.Mock(return_value=fake_resp)))

            r1 = ll.identify_candidates_5frame_strip(
                svc, "sess1", "Smith Cam", cands,
                workout_exercises=workout_exs,
                target_set={"exId": "barbell-bench-press", "exName": "Barbell Bench Press", "reps": 10, "weightLb": 225},
                client_override=fake_client,
            )
            self.assertTrue(r1["ok"])
            self.assertFalse(r1["quotaPaused"])
            self.assertEqual(len(r1["results"]), 1)
            self.assertEqual(r1["results"][0]["exId"], "barbell-bench-press")
            self.assertEqual(r1["results"][0]["estimatedWeightLb"], 225.0)
            self.assertEqual(fake_client.models.generate_content.call_count, 1)

            r2 = ll.identify_candidates_5frame_strip(
                svc, "sess1", "Smith Cam", cands,
                workout_exercises=workout_exs,
                client_override=fake_client,
            )
            self.assertTrue(r2["ok"])
            self.assertEqual(fake_client.models.generate_content.call_count, 1)

            cands2 = [{"startMs": t0 + 90_000, "endMs": t0 + 120_000, "repCount": 8, "posture": "supine"}]
            quota_client = SimpleNamespace(
                models=SimpleNamespace(generate_content=mock.Mock(side_effect=RuntimeError("429 RESOURCE_EXHAUSTED: spend cap")))
            )
            rq = ll.identify_candidates_5frame_strip(
                svc, "sess1", "Smith Cam", cands2,
                workout_exercises=workout_exs,
                client_override=quota_client,
            )
            self.assertFalse(rq["ok"])
            self.assertTrue(rq["quotaPaused"])

    def test_reconcile_rules_a_b_c_and_no_guess(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp_path = Path(td)
            seg_p = tmp_path / "seg1.mp4"
            seg_p.write_bytes(b"seg")
            t0 = 1_700_000_000_000
            segs = [_FakeSeg(seg_p, t0, t0 + 300_000)]

            # Rule A
            svc_a = _FakeService(tmp_path / "a", segs=segs, samples=[])
            svc_a.saved_clips = [{
                "fileName": "Smith_Incline_1.mp4",
                "camera": "Smith Cam",
                "lanUrl": "/clips/2026-12-19/Smith_Incline_1.mp4",
                "exName": "Smith Machine Incline Press",
                "startMs": t0 + 10_000,
                "endMs": t0 + 40_000,
                "durationSec": 30,
                "bytes": 1000,
                "hasAudio": True,
            }]
            res_a = ll.reconcile_session_missing_sets(svc_a, {
                "sessionId": "s_a",
                "exs": [{
                    "exId": "smith-machine-incline-press",
                    "exName": "Smith Machine Incline Press",
                    "exType": "weight",
                    "cams": ["Smith Cam"],
                    "sets": [{"setId": "st1", "kind": "n", "done": True, "hasClip": False, "reps": 10, "weightLb": 185, "atMs": t0 + 50_000}],
                }],
                "linkedSpans": [],
            })
            self.assertEqual(res_a, {"ok": True, "missing": 1, "attached": 1})
            self.assertEqual(svc_a.cut_calls, [])
            self.assertEqual(svc_a.voice.notified, [1])

            # Rule B
            svc_b = _FakeService(tmp_path / "b", segs=segs, samples=[])
            with mock.patch.object(
                ll, "detect_unclaimed_lifts_on_tape",
                return_value=[{"startMs": t0 + 20_000, "endMs": t0 + 50_000, "repCount": 10, "posture": "supine", "durationSec": 30}],
            ):
                res_b = ll.reconcile_session_missing_sets(svc_b, {
                    "sessionId": "s_b",
                    "exs": [{
                        "exId": "barbell-bench-press",
                        "exName": "Barbell Bench Press",
                        "exType": "weight",
                        "cams": ["Smith Cam"],
                        "sets": [{"setId": "st2", "kind": "n", "done": True, "hasClip": False, "reps": 10, "weightLb": 225, "atMs": t0 + 60_000}],
                    }],
                    "linkedSpans": [],
                })
            self.assertEqual(res_b, {"ok": True, "missing": 1, "attached": 1})
            self.assertEqual(len(svc_b.cut_calls), 1)

            # Rule C (weight separates 135 lb light set from 225 lb target — no is_warmup needed)
            svc_c = _FakeService(tmp_path / "c", segs=segs, samples=[])
            two_lifts = [
                {"startMs": t0 + 10_000, "endMs": t0 + 35_000, "repCount": 10, "posture": "supine", "durationSec": 25},
                {"startMs": t0 + 100_000, "endMs": t0 + 130_000, "repCount": 10, "posture": "supine", "durationSec": 30},
            ]
            with (
                mock.patch.object(ll, "detect_unclaimed_lifts_on_tape", return_value=two_lifts),
                mock.patch.object(ll, "identify_candidates_5frame_strip", return_value={
                    "ok": True,
                    "quotaPaused": False,
                    "results": [
                        {"startMs": t0 + 10_000, "endMs": t0 + 35_000, "isLift": True, "isOwner": True, "exId": "barbell-bench-press", "estimatedWeightLb": 135, "confidence": 0.9},
                        {"startMs": t0 + 100_000, "endMs": t0 + 130_000, "isLift": True, "isOwner": True, "exId": "barbell-bench-press", "estimatedWeightLb": 225, "confidence": 0.93},
                    ],
                }),
            ):
                res_c = ll.reconcile_session_missing_sets(svc_c, {
                    "sessionId": "s_c",
                    "exs": [{
                        "exId": "barbell-bench-press",
                        "exName": "Barbell Bench Press",
                        "exType": "weight",
                        "cams": ["Smith Cam"],
                        "sets": [{"setId": "st3", "kind": "n", "done": True, "hasClip": False, "reps": 10, "weightLb": 225, "atMs": t0 + 140_000}],
                    }],
                    "linkedSpans": [],
                })
            self.assertEqual(res_c, {"ok": True, "missing": 1, "attached": 1})
            self.assertEqual(svc_c.cut_calls[0]["start_ms"], t0 + 100_000)

            # Ambiguous -> Stage 3 tiebreak returns None -> NO guess
            svc_d = _FakeService(tmp_path / "d", segs=segs, samples=[])
            with (
                mock.patch.object(ll, "detect_unclaimed_lifts_on_tape", return_value=two_lifts),
                mock.patch.object(ll, "identify_candidates_5frame_strip", return_value={
                    "ok": True,
                    "quotaPaused": False,
                    "results": [
                        {"startMs": t0 + 10_000, "endMs": t0 + 35_000, "isLift": True, "isOwner": True, "exId": "barbell-bench-press", "estimatedWeightLb": 225, "confidence": 0.9},
                        {"startMs": t0 + 100_000, "endMs": t0 + 130_000, "isLift": True, "isOwner": True, "exId": "barbell-bench-press", "estimatedWeightLb": 225, "confidence": 0.9},
                    ],
                }),
                mock.patch.object(ll, "_tiebreak_candidates_4fps_video", return_value=None),
            ):
                res_d = ll.reconcile_session_missing_sets(svc_d, {
                    "sessionId": "s_d",
                    "exs": [{
                        "exId": "barbell-bench-press",
                        "exName": "Barbell Bench Press",
                        "exType": "weight",
                        "cams": ["Smith Cam"],
                        "sets": [{"setId": "st4", "kind": "n", "done": True, "hasClip": False, "reps": 10, "weightLb": 225, "atMs": t0 + 140_000}],
                    }],
                    "linkedSpans": [],
                })
            self.assertEqual(res_d, {"ok": True, "missing": 1, "attached": 0})
            self.assertEqual(svc_d.cut_calls, [])

            # Pre-check rule: lift starting AFTER atMs + 15s must be rejected by Rules A, B, and C
            svc_e = _FakeService(tmp_path / "e", segs=segs, samples=[])
            with mock.patch.object(
                ll, "detect_unclaimed_lifts_on_tape",
                return_value=[{"startMs": t0 + 90_000, "endMs": t0 + 120_000, "repCount": 10, "posture": "supine", "durationSec": 30}],
            ):
                res_e = ll.reconcile_session_missing_sets(svc_e, {
                    "sessionId": "s_e",
                    "exs": [{
                        "exId": "barbell-bench-press",
                        "exName": "Barbell Bench Press",
                        "exType": "weight",
                        "cams": ["Smith Cam"],
                        "sets": [{"setId": "st5", "kind": "n", "done": True, "hasClip": False, "reps": 10, "weightLb": 225, "atMs": t0 + 60_000}],
                    }],
                    "linkedSpans": [],
                })
            self.assertEqual(res_e, {"ok": True, "missing": 1, "attached": 0})
            self.assertEqual(svc_e.cut_calls, [])

    def test_gemini_usage_ledger_daily_cap_and_morning_ntfy(self) -> None:
        import nightly_clip_audit as nca

        with tempfile.TemporaryDirectory() as td:
            tmp_path = Path(td)
            svc = _FakeService(tmp_path, segs=[], samples=[])
            ll.record_gemini_usage(
                tmp_path,
                caller="linker_strip",
                model="gemini-flash-latest",
                usage={"prompt_tokens": 1000, "output_tokens": 200, "thinking_tokens": 100},
                date_str="2026-12-18",
            )
            ll.record_gemini_usage(
                tmp_path,
                caller="linker_strip",
                model="gemini-flash-latest",
                usage={"prompt_tokens": 2000, "output_tokens": 500, "thinking_tokens": 0},
                date_str="2026-12-19",
            )
            s_day = ll.summarize_gemini_usage(tmp_path, date_str="2026-12-19")
            self.assertEqual(s_day["todayCalls"], 1)
            self.assertEqual(s_day["monthCalls"], 2)
            self.assertGreater(s_day["monthUsd"], s_day["todayUsd"])

            # Morning notify appends daily + MTD Gemini API line
            report = {
                "date": "2026-12-19",
                "skipped": False,
                "scorecard": {"ok": 8, "totalSets": 10, "cleanRatePct": 80, "trimLoose": 1, "cutShort": 0, "overlap": 0, "bogus": 0, "missing": 1},
            }
            p_out = nca.queue_morning_notify(report, root=tmp_path)
            assert p_out is not None
            msg = json.loads(p_out.read_text(encoding="utf-8"))["message"]
            self.assertIn("Gemini API: 1 call(s)", msg)
            self.assertIn("MTD", msg)

            # Hard daily spend cap blocks additional calls
            today_str = ll.datetime.now().strftime("%Y-%m-%d")
            ll.record_gemini_usage(
                tmp_path,
                caller="test_cap",
                model="gemini-pro-latest",
                usage={"prompt_tokens": 1_000_000, "output_tokens": 0, "thinking_tokens": 0},
                date_str=today_str,
            )
            t0 = 1_700_000_000_000
            fake_client = SimpleNamespace(models=SimpleNamespace(generate_content=mock.Mock()))
            capped = ll.identify_candidates_5frame_strip(
                svc, "sess_cap", "Smith Cam",
                [{"startMs": t0, "endMs": t0 + 25_000, "repCount": 10}],
                workout_exercises=[{"exId": "barbell-bench-press", "exName": "Barbell Bench Press"}],
                client_override=fake_client,
            )
            self.assertFalse(capped["ok"])
            self.assertTrue(capped["quotaPaused"])
            self.assertTrue(capped["dailyCapHit"])
            self.assertEqual(fake_client.models.generate_content.call_count, 0)

    def test_usage_accepts_legacy_pipeline_short_keys_and_end_to_end_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp_path = Path(td)
            svc = _FakeService(tmp_path, segs=[], samples=[])
            # Direct lp._extract_usage() key shape: prompt / output / thoughts / total
            short_usage = {"prompt": 1800, "output": 140, "thoughts": 60, "total": 2000}
            est = ll.estimate_usage_usd("gemini-flash-latest", short_usage)
            self.assertAlmostEqual(est, (1800 * 0.50 + 200 * 3.00) / 1_000_000.0, places=9)
            row = ll.record_gemini_usage(
                tmp_path,
                caller="finish_reconcile",
                model="gemini-flash-latest",
                usage=short_usage,
                date_str="2026-11-10",
            )
            self.assertEqual(row["promptTokens"], 1800)
            self.assertEqual(row["outputTokens"], 140)
            self.assertEqual(row["thinkingTokens"], 60)
            self.assertEqual(row["totalTokens"], 2000)
            self.assertGreater(row["estUsd"], 0.0)

            # End-to-end identify_candidates_5frame_strip with real SDK usage_metadata object
            today_str = ll.datetime.now().strftime("%Y-%m-%d")
            t0 = 1_700_000_000_000
            fake_resp = SimpleNamespace(
                text=json.dumps({
                    "is_lift": True,
                    "is_owner": True,
                    "ex_id": "barbell-bench-press",
                    "ex_name": "Barbell Bench Press",
                    "estimated_weight_lb": 225,
                    "confidence": 0.91,
                    "reason": "2x45 per side",
                }),
                usage_metadata=SimpleNamespace(
                    prompt_token_count=2200,
                    candidates_token_count=120,
                    thoughts_token_count=80,
                    total_token_count=2400,
                ),
            )
            fake_client = SimpleNamespace(models=SimpleNamespace(generate_content=mock.Mock(return_value=fake_resp)))
            res = ll.identify_candidates_5frame_strip(
                svc, "sess_meta", "Smith Cam",
                [{"startMs": t0, "endMs": t0 + 25_000, "repCount": 10}],
                workout_exercises=[{"exId": "barbell-bench-press", "exName": "Barbell Bench Press"}],
                client_override=fake_client,
            )
            self.assertTrue(res["ok"])
            summary = ll.summarize_gemini_usage(tmp_path, date_str=today_str)
            self.assertEqual(summary["todayCalls"], 1)
            self.assertEqual(summary["todayTokens"], 2400)
            self.assertGreater(summary["todayUsd"], 0.0)

    def test_reconcile_anchors_scan_per_missing_set_across_wide_gap(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp_path = Path(td)
            seg_p = tmp_path / "seg1.mp4"
            seg_p.write_bytes(b"seg")
            t0 = 1_700_000_000_000
            t_set1 = t0 + 10 * 60_000
            t_set2 = t0 + 55 * 60_000  # 45 minutes later
            segs = [_FakeSeg(seg_p, t0, t0 + 70 * 60_000)]
            svc = _FakeService(tmp_path, segs=segs, samples=[])

            calls: list[dict] = []

            def _fake_detect(_svc, _sid, _cam, **kwargs):
                calls.append(kwargs)
                around = kwargs.get("around_ms")
                if around == t_set1:
                    return [{"startMs": t_set1 - 30_000, "endMs": t_set1 - 5_000, "repCount": 10, "posture": "standing", "durationSec": 25}]
                if around == t_set2:
                    return [{"startMs": t_set2 - 35_000, "endMs": t_set2 - 10_000, "repCount": 4, "posture": "supine", "durationSec": 25}]
                return []

            with (
                mock.patch.object(ll, "detect_unclaimed_lifts_on_tape", side_effect=_fake_detect),
                mock.patch.object(ll, "identify_candidates_5frame_strip", return_value={
                    "ok": True,
                    "quotaPaused": False,
                    "results": [
                        {"startMs": t_set1 - 30_000, "endMs": t_set1 - 5_000, "isLift": True, "isOwner": True, "exId": "smith-machine-row", "estimatedWeightLb": 160, "confidence": 0.92},
                        {"startMs": t_set2 - 35_000, "endMs": t_set2 - 10_000, "isLift": True, "isOwner": True, "exId": "smith-machine-incline-press", "estimatedWeightLb": 190, "confidence": 0.94},
                    ],
                }),
            ):
                res = ll.reconcile_session_missing_sets(svc, {
                    "sessionId": "s_two_wide",
                    "exs": [
                        {
                            "exId": "smith-machine-row",
                            "exName": "Smith Machine Row",
                            "exType": "weight",
                            "cams": ["Smith Cam"],
                            "sets": [{"setId": "r1", "kind": "n", "done": True, "hasClip": False, "reps": 10, "weightLb": 160, "atMs": t_set1}],
                        },
                        {
                            "exId": "smith-machine-incline-press",
                            "exName": "Smith Machine Incline Press",
                            "exType": "weight",
                            "cams": ["Smith Cam"],
                            "sets": [{"setId": "p3", "kind": "n", "done": True, "hasClip": False, "reps": 4, "weightLb": 190, "atMs": t_set2}],
                        },
                    ],
                    "linkedSpans": [],
                })
            self.assertEqual([c.get("around_ms") for c in calls], [t_set1, t_set2])
            self.assertEqual(res, {"ok": True, "missing": 2, "attached": 2})
            self.assertEqual(len(svc.cut_calls), 2)

    def test_owner_filter_no_2fps_rep_veto_and_stage3_4fps_tiebreak(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp_path = Path(td)
            seg_p = tmp_path / "seg1.mp4"
            seg_p.write_bytes(b"seg")
            t0 = 1_700_000_000_000
            segs = [_FakeSeg(seg_p, t0, t0 + 300_000)]

            # 1) Buddy clip (isOwner=False) is dropped AND noisy 2 fps repCount=4 does NOT veto Dave's 10-rep row
            svc_row = _FakeService(tmp_path / "row", segs=segs, samples=[])
            two_rows = [
                {"startMs": t0 + 10_000, "endMs": t0 + 25_000, "repCount": 4.0, "posture": "dynamic", "durationSec": 15},
                {"startMs": t0 + 60_000, "endMs": t0 + 80_000, "repCount": 9.0, "posture": "dynamic", "durationSec": 20},
            ]
            with (
                mock.patch.object(ll, "detect_unclaimed_lifts_on_tape", return_value=two_rows),
                mock.patch.object(ll, "identify_candidates_5frame_strip", return_value={
                    "ok": True,
                    "quotaPaused": False,
                    "results": [
                        {"startMs": t0 + 10_000, "endMs": t0 + 25_000, "isLift": True, "isOwner": True, "exId": "smith-machine-row", "estimatedWeightLb": 160, "confidence": 0.98},
                        {"startMs": t0 + 60_000, "endMs": t0 + 80_000, "isLift": True, "isOwner": False, "exId": "smith-machine-row", "estimatedWeightLb": 160, "confidence": 0.95},
                    ],
                }),
            ):
                res_row = ll.reconcile_session_missing_sets(svc_row, {
                    "sessionId": "s_row",
                    "exs": [{
                        "exId": "smith-machine-row",
                        "exName": "Smith Machine Row",
                        "exType": "weight",
                        "cams": ["Smith Cam"],
                        "sets": [{"setId": "r1", "kind": "n", "done": True, "hasClip": False, "reps": 10, "weightLb": 160, "atMs": t0 + 95_000}],
                    }],
                    "linkedSpans": [],
                })
            self.assertEqual(res_row, {"ok": True, "missing": 1, "attached": 1})
            self.assertEqual(svc_row.cut_calls[0]["start_ms"], t0 + 10_000)

            # 2) Stage 3 4 fps tiebreaker drops 0-rep setup clip and picks 4-rep working set
            svc_tb = _FakeService(tmp_path / "tb", segs=segs, samples=[])
            tied = [
                {"startMs": t0 + 20_000, "endMs": t0 + 55_000, "repCount": 5.0, "posture": "dynamic", "durationSec": 35},
                {"startMs": t0 + 70_000, "endMs": t0 + 115_000, "repCount": 12.0, "posture": "dynamic", "durationSec": 45},
            ]
            # ordered closest-to-atMs first: t0 + 70_000 is checked before t0 + 20_000
            tb_responses = [
                SimpleNamespace(
                    text=json.dumps({"is_owner": True, "is_working_set": True, "completed_reps": 4, "confidence": 0.94, "reason": "4 full incline press reps"}),
                    usage_metadata=SimpleNamespace(prompt_token_count=3200, candidates_token_count=65, thoughts_token_count=25, total_token_count=3290),
                ),
                SimpleNamespace(
                    text=json.dumps({"is_owner": True, "is_working_set": False, "completed_reps": 0, "confidence": 0.91, "reason": "just sitting/adjusting grip"}),
                    usage_metadata=SimpleNamespace(prompt_token_count=3000, candidates_token_count=60, thoughts_token_count=20, total_token_count=3080),
                ),
            ]
            fake_client = SimpleNamespace(models=SimpleNamespace(generate_content=mock.Mock(side_effect=tb_responses)))
            with (
                mock.patch.object(ll, "detect_unclaimed_lifts_on_tape", return_value=tied),
                mock.patch.object(ll, "identify_candidates_5frame_strip", return_value={
                    "ok": True,
                    "quotaPaused": False,
                    "results": [
                        {"startMs": t0 + 20_000, "endMs": t0 + 55_000, "isLift": True, "isOwner": True, "exId": "smith-machine-incline-press", "estimatedWeightLb": 190, "confidence": 0.95},
                        {"startMs": t0 + 70_000, "endMs": t0 + 115_000, "isLift": True, "isOwner": True, "exId": "smith-machine-incline-press", "estimatedWeightLb": 190, "confidence": 0.95},
                    ],
                }),
                mock.patch.object(ll, "_encode_clip_4fps_mp4", return_value=b"0" * 4096),
            ):
                res_tb = ll.reconcile_session_missing_sets(svc_tb, {
                    "sessionId": "s_tb",
                    "exs": [{
                        "exId": "smith-machine-incline-press",
                        "exName": "Smith Machine Incline Press",
                        "exType": "weight",
                        "cams": ["Smith Cam"],
                        "sets": [{"setId": "p3", "kind": "n", "done": True, "hasClip": False, "reps": 4, "weightLb": 190, "atMs": t0 + 130_000}],
                    }],
                    "linkedSpans": [],
                }, client_override=fake_client)
            self.assertEqual(res_tb, {"ok": True, "missing": 1, "attached": 1})
            self.assertEqual(svc_tb.cut_calls[0]["start_ms"], t0 + 70_000)
            usage = ll.summarize_gemini_usage(tmp_path / "tb")
            self.assertEqual(usage["todayCalls"], 2)
            self.assertGreater(usage["todayUsd"], 0.0)

    def test_enqueue_and_notify_prefers_service_ipc_over_local_voice(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp_path = Path(td)
            ipc_notified: list[int] = []
            local_voice_notified: list[int] = []
            svc = SimpleNamespace(
                root=tmp_path,
                notify_pending_attach=lambda n: ipc_notified.append(int(n)),
                voice=SimpleNamespace(notify_pending_attach=lambda n: local_voice_notified.append(int(n))),
            )
            cnt = ll._enqueue_and_notify(svc, [{"id": "vid_ipc_1", "sessionId": "s1", "setId": "set1", "lanUrl": "/clips/a.mp4"}])
            self.assertEqual(cnt, 1)
            self.assertEqual(ipc_notified, [1])
            self.assertEqual(local_voice_notified, [])


if __name__ == "__main__":
    unittest.main()
