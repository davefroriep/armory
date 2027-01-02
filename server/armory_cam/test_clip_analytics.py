"""Unit tests for server/armory_cam/clip_analytics.py and sidecar sync hooks."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import clip_analytics as ca


class TestClipAnalyticsCore(unittest.TestCase):
    def test_measure_half_active_strips_deadlift_floor_reset(self) -> None:
        # 24 fps signal: sits still on floor (y=100) for 2.0s, pulls smoothly to y=20 over 1.2s, holds 0.5s
        fps = 24.0
        t = np.arange(0, int(3.7 * fps)) / fps
        y = np.full_like(t, 100.0)
        for i, ts in enumerate(t):
            if 2.0 <= ts <= 3.2:
                u = (ts - 2.0) / 1.2
                # Smooth cosine pull from 100 -> 20
                y[i] = 100.0 - 80.0 * (0.5 - 0.5 * np.cos(np.pi * u))
            elif ts > 3.2:
                y[i] = 20.0
        act_s, act_e, act_d = ca._measure_half_active(y, t, 0, len(t) - 1)
        self.assertGreaterEqual(act_s, 1.9)
        self.assertLessEqual(act_s, 2.25)
        self.assertGreaterEqual(act_e, 3.0)
        self.assertLessEqual(act_e, 3.3)
        self.assertGreaterEqual(act_d, 0.9)
        self.assertLessEqual(act_d, 1.35)

    def test_complete_tail_extremum_closes_sixth_rep(self) -> None:
        # 6-rep deadlift missing final floor set-down extremum (12 extrema instead of 13)
        fps = 24.0
        t = np.arange(0, int(25.0 * fps)) / fps
        y = np.sin(2.0 * np.pi * t / 4.0) * 40.0
        ext = [(int(k * 2.0 * fps), float(y[int(k * 2.0 * fps)]), "max" if k % 2 == 0 else "min") for k in range(12)]
        closed = ca._complete_tail_extremum(ext, y, t, logged_reps=6)
        self.assertEqual(len(closed), 13)
        self.assertEqual(closed[-1][2], "max")

    def test_gravity_vertical_separates_deadlift_vs_squat_concentric(self) -> None:
        fps = 24.0
        # 1 rep: 0->1.0s (y: 0 -> 100, fast down), 1.0->2.8s (y: 100 -> 0, slow up)
        t = np.arange(0, int(3.0 * fps)) / fps
        y = np.zeros_like(t)
        for i, ts in enumerate(t):
            if ts <= 1.0:
                y[i] = 100.0 * (ts / 1.0)
            elif ts <= 2.8:
                y[i] = 100.0 * (1.0 - (ts - 1.0) / 1.8)
            else:
                y[i] = 0.0
        ext = [(0, 0.0, "min"), (int(1.0 * fps), 100.0, "max"), (int(2.8 * fps), 0.0, "min")]
        reps = ca._extrema_to_kinematic_reps(
            ext,
            y,
            t,
            ex_id="low-bar-squat",
            ex_name="Low Bar Squat",
            gravity_vertical_y=True,
        )
        self.assertEqual(len(reps), 1)
        # Half 1 (min->max = down) is ~1.0s; Half 2 (max->min = up/concentric) is ~1.8s
        self.assertLess(reps[0]["downSec"], 1.2)
        self.assertGreater(reps[0]["upSec"], 1.45)

    def test_slowdown_and_unilateral_summary(self) -> None:
        # 6 left + 6 right split squat with a 4s foot switch gap between rep 6 and rep 7
        reps = []
        t = 1.0
        for side in range(2):
            for k in range(6):
                up = 1.0 + 0.08 * k + (0.05 * side)
                dn = 1.1
                reps.append({
                    "n": len(reps) + 1,
                    "startSec": round(t, 2),
                    "turnSec": round(t + dn, 2),
                    "endSec": round(t + dn + up, 2),
                    "durSec": round(dn + up, 2),
                    "upSec": round(up, 2),
                    "downSec": dn,
                    "pauseSec": 0.1,
                })
                t += dn + up + 0.2
            t += 4.2  # foot switch gap
        uni = ca._summarize_unilateral(reps, logged_reps=6)
        self.assertIsNotNone(uni)
        self.assertEqual(uni["splitIndex"], 6)
        self.assertEqual(uni["sideA"]["reps"], 6)
        self.assertEqual(uni["sideB"]["reps"], 6)
        self.assertGreater(uni["sideB"]["avgUpSec"], uni["sideA"]["avgUpSec"])
        self.assertEqual(ca._compute_slowdown_pct([1.0, 1.0, 1.1, 1.25, 1.4]), 40)

    def test_sidecar_save_load_invalidate_and_delete(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            clips = Path(td) / "clips" / "2026-12-24"
            drive = Path(td) / "drive"
            clips.mkdir(parents=True)
            mp4 = clips / "Deadlift_194926_38b80b.mp4"
            mp4.write_bytes(b"fake-mp4-v1")

            doc = ca.summarize_reps_payload(
                [{"n": 1, "startSec": 1.0, "turnSec": 2.1, "endSec": 3.2, "durSec": 2.2, "upSec": 1.1, "downSec": 0.9, "pauseSec": 0.2}],
                clip_path=mp4,
                clip_dur_sec=10.0,
                ex_id="deadlift",
                ex_name="Deadlift",
                camera="Rack Cam",
                method="bar_tracker:rack_barbell",
                confidence=0.95,
                logged_reps=1,
            )
            sc = ca.save_clip_analytics(mp4, doc, drive_backup_dir=drive)
            self.assertTrue(sc.is_file())
            self.assertTrue((drive / "2026-12-24" / sc.name).is_file())

            loaded = ca.load_clip_analytics(mp4, verify_fresh=True)
            self.assertIsNotNone(loaded)
            self.assertEqual(loaded["avgUpSec"], 1.1)

            compact = ca.compact_for_phone(loaded)
            self.assertNotIn("clipMtimeNs", compact)
            self.assertEqual(compact["detectedReps"], 1)

            # Modifying the MP4 (e.g. Edit trim) invalidates stale sidecar cleanly
            mp4.write_bytes(b"fake-mp4-v2-trimmed-longer")
            self.assertIsNone(ca.load_clip_analytics(mp4, verify_fresh=True))

            ca.delete_clip_analytics(mp4, drive_backup_dir=drive)
            self.assertFalse(sc.is_file())
            self.assertFalse((drive / "2026-12-24" / sc.name).is_file())

    def test_service_sync_clip_analytics_and_sidecar_rep_peek(self) -> None:
        import armory_cam_server as acs

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            clips_dir = root / "clips" / "2026-12-23"
            clips_dir.mkdir(parents=True)
            mp4 = clips_dir / "Deadlift_194926_38b80b.mp4"
            mp4.write_bytes(b"0" * 1024)

            leg_dir = root / "clips" / "2025-10-27"
            leg_dir.mkdir(parents=True)
            leg_mp4 = leg_dir / "Deadlift_190500_leg_abc123.mp4"
            leg_mp4.write_bytes(b"1" * 1024)

            idx_path = root / "clips" / "index.jsonl"
            idx_path.write_text(
                "\n".join([
                    json.dumps({
                        "exId": "deadlift",
                        "exName": "Deadlift",
                        "fileName": mp4.name,
                        "lanUrl": f"/clips/2026-12-23/{mp4.name}",
                        "camera": "Rack Cam",
                        "durationSec": 31,
                    }),
                    json.dumps({
                        "ok": True,
                        "legacyArchive": True,
                        "legacyClipId": "takeout_dl_455",
                        "exId": "deadlift",
                        "date": "2025-10-27",
                        "weightLb": 455.0,
                        "loggedReps": 1.0,
                        "fileName": leg_mp4.name,
                        "lanUrl": f"/clips/2025-10-27/{leg_mp4.name}",
                        "camera": "Phone Cam",
                        "durationSec": 12.0,
                        "startMs": 1761606000000,
                        "endMs": 1761606012000,
                    }),
                ]) + "\n",
                encoding="utf-8",
            )

            doc = ca.summarize_reps_payload(
                [
                    {"n": 1, "startSec": 3.0, "turnSec": 4.2, "endSec": 5.5, "durSec": 4.1, "upSec": 1.2, "downSec": 0.9, "pauseSec": 2.0, "amp": 80.0, "ampSym": 0.95, "halfRatio": 0.5},
                    {"n": 2, "startSec": 7.5, "turnSec": 8.6, "endSec": 9.8, "durSec": 4.0, "upSec": 1.1, "downSec": 0.9, "pauseSec": 2.0, "amp": 82.0, "ampSym": 0.96, "halfRatio": 0.5},
                    {"n": 3, "startSec": 11.8, "turnSec": 13.0, "endSec": 14.3, "durSec": 4.2, "upSec": 1.2, "downSec": 0.9, "pauseSec": 2.1, "amp": 81.0, "ampSym": 0.95, "halfRatio": 0.5},
                    {"n": 4, "startSec": 16.0, "turnSec": 17.4, "endSec": 18.8, "durSec": 4.5, "upSec": 1.4, "downSec": 1.0, "pauseSec": 2.1, "amp": 84.0, "ampSym": 0.94, "halfRatio": 0.5},
                ],
                clip_path=mp4,
                clip_dur_sec=31.0,
                ex_id="deadlift",
                ex_name="Deadlift",
                camera="Rack Cam",
                method="bar_tracker:rack_barbell",
                confidence=0.98,
                logged_reps=4,
            )
            ca.save_clip_analytics(mp4, doc)

            svc = acs.ArmoryCamService.__new__(acs.ArmoryCamService)
            svc.clips_root = root / "clips"
            svc.clips_index_path = idx_path
            svc._clips_index_lock = __import__("threading").Lock()
            svc._rep_window_lock = __import__("threading").Lock()
            svc._rep_window_cache = {}
            svc.log = __import__("logging").getLogger("test_clip_analytics")
            svc._probe_duration_sec = lambda _p: 31
            svc.get_pose_profile = lambda **_kw: None

            payload, code = svc.sync_clip_analytics({"includeLegacyPromoted": True})
            self.assertEqual(code, 200)
            self.assertTrue(payload["ok"])
            self.assertIn(mp4.name, payload["analytics"])
            self.assertEqual(payload["analytics"][mp4.name]["detectedReps"], 4)
            self.assertEqual(len(payload["legacyClips"]), 1)
            self.assertEqual(payload["legacyClips"][0]["legacyClipId"], "takeout_dl_455")

            # Verify Rep Peek uses sidecar instantly without decoding the fake MP4
            peek = svc._analyze_clip_rep_windows(
                {"key": "k1", "lanUrl": f"/clips/2026-12-23/{mp4.name}", "fileName": mp4.name, "exId": "deadlift", "exName": "Deadlift", "camera": "Rack Cam", "loggedReps": 4},
                rep_count=2,
            )
            self.assertTrue(peek["ok"])
            self.assertTrue(str(peek["method"]).startswith("sidecar:"))
            self.assertEqual(peek["totalReps"], 4)
            self.assertIn("middle", peek["presets"])

    def test_complete_head_extremum_restores_first_rep_and_low_rep_physics_gate(self) -> None:
        import bar_tracker as bt

        # 1) Head anchor restore: 10 extrema starting on Rep 1 turnaround (e.g. walkout pause pruned top) -> 11 (5 reps)
        times = np.linspace(0.0, 28.0, 281)
        y = np.zeros_like(times)
        # 5 squat cycles peaking at 10.8, 13.8, 16.9, 20.3, 24.0 with top at ~8.0
        for i, t in enumerate(times):
            if 8.0 <= t <= 26.0:
                y[i] = -30.0 * np.cos((t - 8.0) * (2.0 * np.pi / 3.4))
        ext_missing_head = [
            (int(round(9.7 * 10)), float(y[97]), "max"),
            (int(round(11.4 * 10)), float(y[114]), "min"),
            (int(round(13.1 * 10)), float(y[131]), "max"),
            (int(round(14.8 * 10)), float(y[148]), "min"),
            (int(round(16.5 * 10)), float(y[165]), "max"),
            (int(round(18.2 * 10)), float(y[182]), "min"),
            (int(round(19.9 * 10)), float(y[199]), "max"),
            (int(round(21.6 * 10)), float(y[216]), "min"),
            (int(round(23.3 * 10)), float(y[233]), "max"),
            (int(round(25.0 * 10)), float(y[250]), "min"),
        ]
        restored = ca._complete_head_extremum(ext_missing_head, y, times, logged_reps=None)
        self.assertEqual(len(restored), 11)
        self.assertEqual(restored[0][2], "min")

        # 2) Low-rep physics gate accepts clean 1-rep single & 2-rep double, rejects 1-way J-cup move & tiny bumps
        ts_lr = np.linspace(0.0, 20.0, 201)
        y_single = np.zeros_like(ts_lr)
        for i, t in enumerate(ts_lr):
            if 8.0 <= t <= 11.0:
                y_single[i] = 32.0 * np.sin(np.pi * (t - 8.0) / 3.0)
        run_single = [(80, 0.0, "min"), (95, 32.0, "max"), (110, 0.0, "min")]
        self.assertTrue(
            bt._is_valid_low_rep_bar_run(run_single, y_single, ts_lr, min_reps=1.0, min_stroke_px=13.5, use_marker=False, fps=10.0)
        )

        # 1-way J-cup move (drops 30px, rises only 6px -> asymmetric) must be rejected
        y_jcup = np.zeros_like(ts_lr)
        y_jcup[80:95] = np.linspace(0.0, 30.0, 15)
        y_jcup[95:] = 24.0
        run_jcup = [(80, 0.0, "min"), (95, 30.0, "max"), (110, 24.0, "min")]
        self.assertFalse(
            bt._is_valid_low_rep_bar_run(run_jcup, y_jcup, ts_lr, min_reps=1.0, min_stroke_px=13.5, use_marker=False, fps=10.0)
        )

        # Small 8px bump must be rejected
        y_bump = np.zeros_like(ts_lr)
        for i, t in enumerate(ts_lr):
            if 8.0 <= t <= 11.0:
                y_bump[i] = 8.0 * np.sin(np.pi * (t - 8.0) / 3.0)
        run_bump = [(80, 0.0, "min"), (95, 8.0, "max"), (110, 0.0, "min")]
        self.assertFalse(
            bt._is_valid_low_rep_bar_run(run_bump, y_bump, ts_lr, min_reps=1.0, min_stroke_px=13.5, use_marker=False, fps=10.0)
        )

    def test_is_sidecar_suspect_and_sync_self_heal(self) -> None:
        import armory_cam_server as acs

        # 1) Stale Dec 28 Bench sidecar (impossible 0.23s tempo, 12 blind reps) -> suspect
        stale_bench = {
            "v": 1,
            "exId": "barbell-bench-press",
            "method": "bar_tracker:rack_barbell",
            "mode": "reps",
            "loggedReps": None,
            "detectedReps": 12,
            "avgUpSec": 0.23,
            "avgDownSec": 0.29,
        }
        self.assertTrue(ca.is_sidecar_suspect(stale_bench))
        self.assertTrue(ca.is_sidecar_suspect(stale_bench, logged_reps=6))

        # 2) Healed Bench sidecar -> clean
        good_bench = {
            "v": 1,
            "exId": "barbell-bench-press",
            "method": "bar_tracker:rack_barbell",
            "mode": "reps",
            "loggedReps": 6,
            "detectedReps": 6,
            "avgUpSec": 1.03,
            "avgDownSec": 1.15,
        }
        self.assertFalse(ca.is_sidecar_suspect(good_bench, logged_reps=6))

        # 3) Fast calf raise & unilateral 2x split squat are NOT falsely flagged
        calf_doc = {
            "v": 1,
            "exId": "standing-calf-raise",
            "method": "bar_tracker:smith_bar",
            "mode": "reps",
            "loggedReps": 10,
            "detectedReps": 11,
            "avgUpSec": 0.31,
            "avgDownSec": 0.28,
        }
        self.assertFalse(ca.is_sidecar_suspect(calf_doc, logged_reps=10))

        bss_doc = {
            "v": 1,
            "exId": "bulgarian-split-squat",
            "method": "bar_tracker:smith_bar",
            "mode": "reps",
            "loggedReps": None,
            "detectedReps": 20,
            "avgUpSec": 0.95,
            "avgDownSec": 1.15,
        }
        self.assertFalse(ca.is_sidecar_suspect(bss_doc, logged_reps=10))

        # 4) Blind sidecar with normal tempo but wildly wrong count vs loggedReps -> suspect
        blind_wrong = {
            "v": 1,
            "exId": "barbell-bench-press",
            "method": "bar_tracker:rack_barbell",
            "mode": "reps",
            "loggedReps": None,
            "detectedReps": 10,
            "avgUpSec": 0.95,
            "avgDownSec": 1.05,
        }
        self.assertTrue(ca.is_sidecar_suspect(blind_wrong, logged_reps=6))
        self.assertFalse(ca.is_sidecar_suspect(blind_wrong, logged_reps=None))

        # 5) sync_clip_analytics heals suspect clip inline using loggedRepsByFile
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            day_dir = root / "clips" / "2026-12-28"
            day_dir.mkdir(parents=True)
            mp4 = day_dir / "Barbell_Bench_Press_132535_f4cb50.mp4"
            mp4.write_bytes(b"0" * 512)
            ca.save_clip_analytics(mp4, {**stale_bench, "analyzedAtMs": 1000, "reps": []})

            svc = acs.ArmoryCamService.__new__(acs.ArmoryCamService)
            svc.clips_root = root / "clips"
            svc.clips_index_path = root / "clips" / "index.jsonl"
            svc._clips_index_lock = __import__("threading").Lock()
            svc.log = __import__("logging").getLogger("test_clip_analytics")
            healed_calls: list[tuple[str, float | None]] = []

            def _fake_heal(out_path: Path, _day: str, *, logged_reps_override: float | None = None, **_kw):
                healed_calls.append((out_path.name, logged_reps_override))
                return {**good_bench, "analyzedAtMs": 2000, "reps": [{"n": i + 1, "startSec": i * 2.0, "turnSec": i * 2.0 + 1.0, "endSec": i * 2.0 + 2.0, "durSec": 2.0, "upSec": 1.03, "downSec": 1.15, "pauseSec": 0.1} for i in range(6)]}

            svc._compute_clip_analytics_bg = _fake_heal
            payload, code = svc.sync_clip_analytics({
                "includeLegacyPromoted": False,
                "loggedRepsByFile": {mp4.name: 6},
            })
            self.assertEqual(code, 200)
            self.assertEqual(healed_calls, [(mp4.name, 6.0)])
            self.assertEqual(payload["analytics"][mp4.name]["detectedReps"], 6)
            self.assertEqual(payload["analytics"][mp4.name]["analyzedAtMs"], 2000)

    def test_rep_counter_v2_alternation_phase_lock_and_edge_physics(self) -> None:
        import bar_tracker as bt
        import lift_detector as ld
        import rep_counter as rc

        # 1) Regression: fast micro-spike (<min_half_sec) must NEVER produce back-to-back min->min in zigzag
        t_z = np.linspace(0.0, 20.0, 201)
        y_z = -25.0 * np.cos(2.0 * np.pi * t_z / 3.0)
        # Inject a 0.1s downward glitch right after peak 1
        y_z[16] = -30.0
        for ext in (
            bt._zigzag_extrema_1d(y_z, t_z, min_prom=10.0, min_half_sec=0.35),
            ld._zigzag_extrema(y_z, t_z, min_prom=10.0, min_half_sec=0.35),
        ):
            self.assertGreaterEqual(len(ext), 7)
            for k in range(1, len(ext)):
                self.assertNotEqual(ext[k][2], ext[k - 1][2], f"Broken alternation at {k}: {ext}")

        # 2) Verified physical start polarities (including Standing Calf Raise = top-start 'min')
        self.assertEqual(rc.expected_start_polarity("standing-calf-raise", "Standing Calf Raise", "smith_bar"), "min")
        self.assertEqual(rc.expected_start_polarity("low-bar-squat", "Low Bar Squat", "rack_barbell"), "min")
        self.assertEqual(rc.expected_start_polarity("barbell-bench-press", "Bench", "rack_barbell"), "min")
        self.assertEqual(rc.expected_start_polarity("deadlift", "Deadlift", "rack_barbell"), "max")
        self.assertEqual(rc.expected_start_polarity("smith-machine-row", "Smith Row", "smith_bar"), "max")
        self.assertEqual(rc.expected_start_polarity("cable-triceps-pushdown", "Pushdown", "cable_stack"), "max")

        # 3) Cable Triceps Pushdown asymmetric Rep 1 pull-from-pins (110 px lift, 45 px working reps) must count ALL 10 reps
        fps = 12.0
        t_c = np.arange(0, int(35.0 * fps)) / fps
        y_c = np.full_like(t_c, 200.0)
        # Pull off resting pin (y=200 -> y=90) then 10 pushdowns (90 <-> 140), then release back to pin (200)
        for rep_i in range(10):
            ts0 = 3.0 + rep_i * 2.6
            for idx, tv in enumerate(t_c):
                if ts0 <= tv < ts0 + 1.3:
                    u = (tv - ts0) / 1.3
                    start_y = 200.0 if rep_i == 0 else 140.0
                    y_c[idx] = start_y + (90.0 - start_y) * (0.5 - 0.5 * np.cos(np.pi * u))
                elif ts0 + 1.3 <= tv < ts0 + 2.6:
                    u = (tv - (ts0 + 1.3)) / 1.3
                    end_y = 200.0 if rep_i == 9 else 140.0
                    y_c[idx] = 90.0 + (end_y - 90.0) * (0.5 - 0.5 * np.cos(np.pi * u))
        trips_c, _ = rc.count_reps_phase_locked(y_c, t_c, start_pol="max", min_stroke=12.0)
        self.assertEqual(len(trips_c), 10)

        # 4) Chest Fly handle-grab leading ramp (0.50 in vs 0.85 working) is pruned while 15 real reps survive
        t_f = np.arange(0, int(45.0 * 6.0)) / 6.0
        y_f = np.full_like(t_f, 0.55)
        # Leading handle-grab bump (0.55 -> 0.08 -> 0.90)
        for idx, tv in enumerate(t_f):
            if 2.0 <= tv < 3.0:
                y_f[idx] = 0.55 - 0.47 * np.sin(0.5 * np.pi * (tv - 2.0))
            elif 3.0 <= tv < 4.5:
                y_f[idx] = 0.08 + 0.82 * np.sin(0.5 * np.pi * (tv - 3.0) / 1.5)
            elif 4.5 <= tv < 4.5 + 15 * 2.2:
                u = ((tv - 4.5) % 2.2) / 2.2
                y_f[idx] = 0.90 - 0.82 * np.sin(np.pi * u)
            elif tv >= 4.5 + 15 * 2.2:
                y_f[idx] = 0.90
        trips_f, _ = rc.count_reps_phase_locked(y_f, t_f, start_pol="max", min_stroke=0.08, edge_setup_ratio=0.72)
        self.assertEqual(len(trips_f), 15)

        # 5) Stand-up 4x spike + pre-set walk-in orphan blip are both rejected while unilateral 10L+10R is preserved
        t_u = np.arange(0, int(75.0 * 6.0)) / 6.0
        y_u = np.zeros_like(t_u)
        # Isolated 1-rep walk-in blip at t=3..5s
        for idx, tv in enumerate(t_u):
            if 3.0 <= tv <= 5.0:
                y_u[idx] = 0.14 * np.sin(np.pi * (tv - 3.0) / 2.0)
            # Side A: 10 reps at t=14..34s
            elif 14.0 <= tv < 34.0:
                y_u[idx] = 0.15 * np.sin(np.pi * ((tv - 14.0) % 2.0) / 2.0)
            # 6.0s foot switch gap at 34..40s, then Side B: 10 reps at t=40..60s
            elif 40.0 <= tv < 60.0:
                y_u[idx] = 0.15 * np.sin(np.pi * ((tv - 40.0) % 2.0) / 2.0)
            # Huge 0.50 stand-up spike at t=64..67s
            elif 64.0 <= tv <= 67.0:
                y_u[idx] = 0.50 * np.sin(np.pi * (tv - 64.0) / 3.0)
        trips_u, _ = rc.count_reps_phase_locked(y_u, t_u, start_pol="min", min_stroke=0.04)
        self.assertEqual(len(trips_u), 20)

        # 6) Pose-preferred hard-cam routing vs Smith marcy_cable_stack routing
        self.assertTrue(rc.should_prefer_pose_v3("Rack Cam", "seated-cable-row", "Seated Cable Row"))
        self.assertFalse(rc.should_prefer_pose_v3("Smith Cam", "seated-cable-row", "Seated Cable Row"))
        self.assertTrue(rc.should_prefer_pose_v3("Fly Machine Cam", "chest-fly-machine", "Chest Fly Machine"))
        self.assertEqual(ca.map_station_for_clip("Smith Cam", "seated-cable-row", "Seated Cable Row"), "marcy_cable_stack")

    def test_rep_counter_pose_v3_1_facing_invariance_posture_anchor_and_equip_edge(self) -> None:
        import rep_counter as rc

        # 1) Equipment Rep 1 floor-pull (>2.4x working stroke) survives when prune_huge_edge_spikes=False
        fps_eq = 12.0
        t_eq = np.arange(0, int(24.0 * fps_eq)) / fps_eq
        y_eq = np.full_like(t_eq, 100.0)
        for rep_i in range(10):
            ts0 = 2.0 + rep_i * 1.8
            amp = 25.0 if rep_i == 0 else 9.0
            for idx, tv in enumerate(t_eq):
                if ts0 <= tv < ts0 + 1.8:
                    u = (tv - ts0) / 1.8
                    y_eq[idx] = 100.0 - amp * np.sin(np.pi * u)
        tr_pose, _ = rc.count_reps_phase_locked(y_eq, t_eq, start_pol="max", min_stroke=4.0, prune_huge_edge_spikes=True)
        tr_equip, _ = rc.count_reps_phase_locked(y_eq, t_eq, start_pol="max", min_stroke=4.0, prune_huge_edge_spikes=False)
        self.assertEqual(len(tr_pose), 9)
        self.assertEqual(len(tr_equip), 10)

        # 2) Seated Cable Row facing-invariance (facing LEFT or RIGHT produces identical 'min' pull polarity)
        fps_p = 6.0
        n_p = int(32.0 * fps_p)
        t_p = np.arange(n_p) / fps_p
        for facing in (-1.0, 1.0):
            frames = {}
            for fi, tv in enumerate(t_p):
                kp = np.zeros((17, 2), dtype=np.float32)
                cf = np.zeros(17, dtype=np.float32)
                sh_x = 0.55
                # Extended toward cable = sh_x + facing*0.18; pulled to ribs = sh_x + facing*0.04
                if 4.0 <= tv < 24.0:
                    u = ((tv - 4.0) % 2.0) / 2.0
                    pull = 0.5 - 0.5 * np.cos(2.0 * np.pi * u)  # 0 at start/end, 1 at peak pull
                    wr_x = sh_x + facing * (0.18 - 0.14 * pull)
                    bh = 0.40
                    wr_y = 0.65
                elif 25.5 <= tv < 28.5:
                    # Post-rack empty-handed sit-up (never reaches working pull depth + stands up taller)
                    u = (tv - 25.5) / 3.0
                    wr_x = sh_x + facing * (0.28 - 0.12 * np.sin(np.pi * u))
                    bh = 0.40 + 0.08 * np.sin(np.pi * u)
                    wr_y = 0.65
                else:
                    wr_x = sh_x + facing * 0.18
                    bh = 0.40
                    wr_y = 0.65
                # Near-side left arm clean (conf 0.95), far-side right arm occluded (conf 0.15)
                kp[5] = [sh_x, 0.55]; cf[5] = 0.95
                kp[7] = [wr_x - facing * 0.05, 0.62]; cf[7] = 0.95
                kp[9] = [wr_x, wr_y]; cf[9] = 0.95
                kp[6] = [sh_x, 0.55]; cf[6] = 0.40
                kp[8] = [sh_x, 0.62]; cf[8] = 0.15
                kp[10] = [sh_x, 0.65]; cf[10] = 0.15
                frames[fi] = {"cx": 0.55, "cy": 0.65, "bw": 0.20, "bh": bh, "kp": kp, "cf": cf}
            tr = {"frames": frames}
            self.assertEqual(rc._track_facing_sign(tr), facing)
            self.assertEqual(rc._track_near_side(tr, joints=(7, 9)), "l")
            chans = rc.build_track_channels(tr, n_p, fps_p)
            sig, _ = chans["l_pull_wrist_x"]
            trips, _ = rc.count_reps_phase_locked(sig, t_p, start_pol="min", min_stroke=0.025)
            trips_f = rc.filter_stationary_posture_reps(
                trips, sig, t_p, frames, start_pol="min", ex_id="seated-cable-row"
            )
            self.assertEqual(len(trips_f), 10, f"facing={facing} raw={len(trips)} filtered={len(trips_f)}")

        # 3) Rear Delt Fly sitting-tall setup peak (d_bh > 0.09 & d_sy > 0.055) is pruned while real reps survive
        frames_rd = {}
        for fi, tv in enumerate(t_p):
            kp = np.zeros((17, 2), dtype=np.float32)
            cf = np.zeros(17, dtype=np.float32)
            if 1.0 <= tv < 3.4:
                # Sitting upright before bending over
                u = (tv - 1.0) / 2.4
                el_y = 0.72 - 0.12 * np.sin(np.pi * u)
                sh_y = 0.50
                cy = 0.60
                bh = 0.58
            elif 6.0 <= tv < 26.0:
                u = ((tv - 6.0) % 2.0) / 2.0
                el_y = 0.74 - 0.14 * (0.5 - 0.5 * np.cos(2.0 * np.pi * u))
                sh_y = 0.58
                cy = 0.68
                bh = 0.45
            else:
                el_y = 0.74; sh_y = 0.58; cy = 0.68; bh = 0.45
            kp[5] = [0.50, sh_y]; cf[5] = 0.90
            kp[6] = [0.52, sh_y]; cf[6] = 0.95
            kp[8] = [0.54, el_y]; cf[8] = 0.96
            kp[7] = [0.48, 0.70]; cf[7] = 0.18
            frames_rd[fi] = {"cx": 0.52, "cy": cy, "bw": 0.22, "bh": bh, "kp": kp, "cf": cf}
        tr_rd = {"frames": frames_rd}
        self.assertEqual(rc._track_near_side(tr_rd, joints=(7,)), "r")
        chans_rd = rc.build_track_channels(tr_rd, n_p, fps_p)
        sig_rd, _ = chans_rd["r_elbow_y"]
        trips_rd, _ = rc.count_reps_phase_locked(sig_rd, t_p, start_pol="max", min_stroke=0.025)
        trips_rd_f = rc.filter_stationary_posture_reps(
            trips_rd, sig_rd, t_p, frames_rd, start_pol="max", ex_id="rear-delt-fly"
        )
        self.assertEqual(len(trips_rd_f), 10)


if __name__ == "__main__":
    unittest.main()
