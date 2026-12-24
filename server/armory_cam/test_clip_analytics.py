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


if __name__ == "__main__":
    unittest.main()
