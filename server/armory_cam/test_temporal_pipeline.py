"""Verification tests for Armory Vision temporal & Gemini triage pipelines.

Runs cleanly with either ``python -m unittest server/armory_cam/test_temporal_pipeline.py``
or ``pytest server/armory_cam/test_temporal_pipeline.py``.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import export_temporal_dataset as etd  # noqa: E402
import gemini_vision_triage as gvt  # noqa: E402
import lift_detector  # noqa: E402
import train_lift_temporal as tlt  # noqa: E402

ONNX_PATH = Path(r"S:\ArmoryCam\models\lift_temporal.onnx")
META_PATH = Path(r"S:\ArmoryCam\models\lift_temporal_meta.json")
DATASET_PATH = Path(r"S:\ArmoryCam\training\lift_temporal_dataset.npz")
NOTEBOOK_PATH = _HERE / "notebooks" / "train_lift_temporal_colab.ipynb"


def _make_synthetic_pose_frames(n: int = 30) -> list[lift_detector.PoseFrame]:
    frames: list[lift_detector.PoseFrame] = []
    for i in range(n):
        t = round(i * 0.2, 3)
        if 8 <= i <= 9:
            frames.append(lift_detector.PoseFrame(t=t, present=False))
            continue
        osc = float(np.sin(i * 0.5))
        frames.append(
            lift_detector.PoseFrame(
                t=t,
                present=True,
                cx=0.50 + 0.01 * osc,
                cy=0.55 + 0.05 * osc,
                bw=0.22,
                bh=0.60 - 0.06 * osc,
                torso_ang=15.0 + 10.0 * osc,
                sh_y=0.35 + 0.06 * osc,
                hip_y=0.55 + 0.06 * osc,
                wrist_y=0.45 + 0.10 * osc,
                wrist_to_sh_y=0.10,
                elbow_ang=120.0 + 40.0 * osc,
                knee_ang=140.0 - 30.0 * osc,
                ankle_x=0.50,
                ankle_y=0.88,
                torso_len=0.22,
                hip_ankle_dy=0.33,
            )
        )
    return frames


class TemporalPipelineTests(unittest.TestCase):
    def test_feature_matrix_determinism_and_roundtrip(self) -> None:
        pfs = _make_synthetic_pose_frames(30)
        f1, t1 = etd.build_feature_matrix(pfs)
        f2, t2 = etd.build_feature_matrix(pfs)

        self.assertEqual(f1.shape, (30, 28))
        self.assertEqual(f1.dtype, np.float32)
        self.assertTrue(np.array_equal(f1, f2))
        self.assertTrue(np.array_equal(t1, t2))
        self.assertTrue(np.isfinite(f1).all())
        # Missing frames (idx 8, 9) and first frame after gap (idx 10) must have zero velocities
        self.assertTrue(np.all(f1[8, :22] == 0.0))
        self.assertTrue(np.all(f1[9, 16:22] == 0.0))
        self.assertTrue(np.all(f1[10, 16:22] == 0.0))

        rec = etd.features_to_pose_frames(f1, t1)
        self.assertEqual(len(rec), len(pfs))
        self.assertFalse(rec[8].present)
        self.assertAlmostEqual(rec[5].elbow_ang, pfs[5].elbow_ang, places=4)
        self.assertAlmostEqual(rec[5].torso_ang, pfs[5].torso_ang, places=4)

    def test_classify_labeled_clip_filters_bad_data(self) -> None:
        # Unverified TRIM_LOOSE without bounds is excluded
        tier, *_ = etd.classify_labeled_clip("a.mp4", {"autoStatus": "TRIM_LOOSE", "verdicts": ["clean"]}, None, 30.0)
        self.assertIsNone(tier)
        # Ambiguous BOGUS_NON_LIFT Pull-Up is excluded
        tier, *_ = etd.classify_labeled_clip("b.mp4", {"autoStatus": "BOGUS_NON_LIFT", "verdicts": ["clean"], "notes": ""}, None, 25.0)
        self.assertIsNone(tier)
        # Confirmed non-lift becomes negative
        tier, _, _, w, _ = etd.classify_labeled_clip("c.mp4", {"autoStatus": "BOGUS_NON_LIFT", "verdicts": ["not_a_lift"]}, None, 20.0)
        self.assertEqual(tier, "confirmed_negative")
        self.assertEqual(w, 2.0)
        # Manual trim gets highest weight
        tier, ts, te, w, _ = etd.classify_labeled_clip("d.mp4", {"autoStatus": "MANUAL_TRIM", "trimStartSec": 2.0, "trimEndSec": 18.0}, None, 22.0)
        self.assertEqual(tier, "manual_trim")
        self.assertEqual((ts, te, w), (2.0, 18.0, 2.5))
        # Human reviewed with end_cut_off is excluded
        tier, *_ = etd.classify_labeled_clip("e.mp4", {"autoStatus": "OK", "trimStartSec": 1.0, "trimEndSec": 18.0, "verdicts": ["end_cut_off"]}, None, 20.0)
        self.assertIsNone(tier)

    def test_triage_schema_validation_and_strip_crop(self) -> None:
        clean = gvt.validate_triage_payload(
            {
                "verdict": "invalid_value",
                "confidence": 1.7,
                "start_issue": "BOGUS",
                "end_issue": "too_late_walkout",
                "person_lifting_in_middle": True,
                "reason": "x" * 200,
            }
        )
        self.assertEqual(clean["verdict"], "NEEDS_HUMAN_REVIEW")
        self.assertEqual(clean["confidence"], 1.0)
        self.assertEqual(clean["start_issue"], "unclear")
        self.assertEqual(clean["end_issue"], "too_late_walkout")
        self.assertEqual(len(clean["reason"]), 140)

        with tempfile.TemporaryDirectory() as td:
            img = np.full((274, 800, 3), 120, dtype=np.uint8)
            img[:34, :, :] = (0, 0, 255)  # old status banner
            img[:, :4, :] = (0, 255, 0)   # old colored border
            img[:, -4:, :] = (0, 255, 0)
            p = Path(td) / "strip.jpg"
            self.assertTrue(cv2.imwrite(str(p), img))
            cropped_bytes = gvt.crop_existing_strip_jpeg(p)
            decoded = cv2.imdecode(np.frombuffer(cropped_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
            self.assertIsNotNone(decoded)
            self.assertLess(decoded.shape[0], 240)
            self.assertEqual(decoded.shape[1], 792)
            b, g, r = [int(v) for v in decoded[0, 100]]
            self.assertLess(abs(r - b), 20)
            self.assertLess(abs(g - 120), 20)

    def test_resolve_gemini_api_key_precedence(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            sec = root / "tts_secrets.json"
            sec.write_text(
                json.dumps({"geminiKey": "LEGACY_DUMMY", "exerciseAnalyzerGeminiKey": "PAID_DUMMY"}),
                encoding="utf-8",
            )
            env_clean = {k: v for k, v in os.environ.items() if k not in ("GEMINI_API_KEY", "GOOGLE_API_KEY")}
            with mock.patch.dict(os.environ, env_clean, clear=True):
                self.assertEqual(gvt.resolve_gemini_api_key(root), "PAID_DUMMY")
                sec.write_text(json.dumps({"geminiKey": "LEGACY_DUMMY"}), encoding="utf-8")
                self.assertEqual(gvt.resolve_gemini_api_key(root), "LEGACY_DUMMY")
            with mock.patch.dict(os.environ, {**env_clean, "GEMINI_API_KEY": "ENV_DUMMY"}, clear=True):
                self.assertEqual(gvt.resolve_gemini_api_key(root), "ENV_DUMMY")

    def test_colab_notebook_is_valid_json(self) -> None:
        self.assertTrue(NOTEBOOK_PATH.exists())
        nb = json.loads(NOTEBOOK_PATH.read_text(encoding="utf-8"))
        self.assertEqual(nb["nbformat"], 4)
        self.assertGreaterEqual(len(nb["cells"]), 5)
        joined = "\n".join("".join(c.get("source", [])) for c in nb["cells"])
        self.assertIn("LiftTemporalNet", joined)
        self.assertIn("lift_temporal.onnx", joined)
        self.assertIn("GroupKFold", joined)

    def test_dataset_bundle_integrity(self) -> None:
        if not DATASET_PATH.exists():
            self.skipTest("Dataset not exported yet")
        d = np.load(DATASET_PATH, allow_pickle=False)
        feats = d["features"]
        self.assertEqual(feats.ndim, 2)
        self.assertEqual(feats.shape[1], 28)
        self.assertTrue(np.isfinite(feats).all())
        self.assertLess(DATASET_PATH.stat().st_size, 10 * 1024 * 1024)

    def test_onnx_dynamic_shapes_size_and_latency(self) -> None:
        if not ONNX_PATH.exists():
            self.skipTest("ONNX model not trained yet")
        import onnxruntime as ort  # type: ignore

        size_mb = ONNX_PATH.stat().st_size / (1024.0 * 1024.0)
        self.assertLess(size_mb, 2.0, f"ONNX too large: {size_mb:.3f} MB")

        sess = ort.InferenceSession(str(ONNX_PATH), providers=["CPUExecutionProvider"])
        for t_len in (50, 300, 600):
            arr = np.random.randn(1, t_len, 28).astype(np.float32)
            logits, rep_d = sess.run(None, {"features": arr})
            self.assertEqual(logits.shape, (1, t_len))
            self.assertEqual(rep_d.shape, (1, t_len))
            self.assertTrue(np.isfinite(logits).all())
            self.assertTrue(np.isfinite(rep_d).all())
            self.assertTrue((rep_d >= 0.0).all())

        bench = np.random.randn(1, 300, 28).astype(np.float32)
        for _ in range(10):
            sess.run(None, {"features": bench})
        lat_ms = []
        for _ in range(100):
            t0 = time.perf_counter()
            sess.run(None, {"features": bench})
            lat_ms.append((time.perf_counter() - t0) * 1000.0)
        p50 = float(np.percentile(lat_ms, 50))
        p95 = float(np.percentile(lat_ms, 95))
        print(f"[test] CPU ORT latency T=300: p50={p50:.3f} ms, p95={p95:.3f} ms, size={size_mb:.3f} MB")
        self.assertLess(p50, 5.0, f"CPU latency too high: p50={p50:.3f} ms p95={p95:.3f} ms")

        if META_PATH.exists():
            meta = json.loads(META_PATH.read_text(encoding="utf-8"))
            self.assertLess(meta["onnx"]["max_abs_diff"], 1e-4)

    def test_decode_active_span_hysteresis(self) -> None:
        times = np.arange(50, dtype=np.float32) * 0.2
        probs = np.zeros(50, dtype=np.float32)
        probs[10:35] = 0.9
        probs[20] = 0.2  # single-frame dip should be bridged
        span = tlt.decode_active_span(probs, times)
        self.assertIsNotNone(span)
        assert span is not None
        self.assertAlmostEqual(span[0], 2.0, delta=0.4)
        self.assertAlmostEqual(span[1], 6.8, delta=0.4)

    def test_ground_truth_priority_merge_preserves_human_reviews(self) -> None:
        human_row = {
            "fileName": "Lat_Pulldown_test.mp4",
            "autoStatus": "OK",
            "verdicts": ["end_cut_off"],
            "trimStartSec": 1.5,
            "trimEndSec": 28.0,
            "updatedAt": "2026-12-08T10:00:00",
        }
        auto_row = {
            "fileName": "Lat_Pulldown_test.mp4",
            "source": "auto_verified",
            "autoStatus": "OK",
            "verdicts": ["CLEAN"],
            "updatedAt": "2026-12-09T10:00:00",
        }
        manual_row = {
            "fileName": "Manual_test.mp4",
            "source": "manual_trim",
            "autoStatus": "MANUAL_TRIM",
            "verdicts": ["manual_trim_confirmed"],
            "updatedAt": "2026-12-08T10:00:00",
        }
        auto_manual = {
            "fileName": "Manual_test.mp4",
            "source": "auto_verified",
            "autoStatus": "OK",
            "verdicts": ["CLEAN"],
            "updatedAt": "2026-12-10T10:00:00",
        }
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            audits = root / "audits"
            audits.mkdir(parents=True)
            # Put auto_verified AFTER human/manual so naive dict overwrite fails
            payload = {
                "human|Lat_Pulldown_test.mp4": human_row,
                "auto_verified|Lat_Pulldown_test.mp4": auto_row,
                "manual|Manual_test.mp4": manual_row,
                "auto_verified|Manual_test.mp4": auto_manual,
            }
            (audits / "ground_truth_index.json").write_text(json.dumps(payload), encoding="utf-8")

            etd_map = etd.load_ground_truth_by_file(root)
            gvt_map = gvt._load_ground_truth_by_file(root)
            for m in (etd_map, gvt_map):
                self.assertEqual(m["Lat_Pulldown_test.mp4"]["verdicts"], ["end_cut_off"])
                self.assertEqual(m["Lat_Pulldown_test.mp4"]["trimStartSec"], 1.5)
                self.assertEqual(m["Manual_test.mp4"]["autoStatus"], "MANUAL_TRIM")

    def test_stale_orig_dur_mismatch_rejected(self) -> None:
        stale_row = {
            "autoStatus": "TRIM_LOOSE",
            "verdicts": ["rep_count_off"],
            "trimStartSec": 9.2,
            "trimEndSec": 30.9,
            "origDurSec": 30.9,
        }
        # Disk clip was already re-trimmed down to 25.6s
        tier, *_ , rsn = etd.classify_labeled_clip("Deadlift_204552_84954a.mp4", stale_row, None, 25.6)
        self.assertIsNone(tier)
        self.assertEqual(rsn, "stale_orig_dur_mismatch")

    def test_is_unilateral_exercise_helper(self) -> None:
        self.assertTrue(etd.is_unilateral_exercise("bulgarian-split-squat", "Bulgarian Split Squat"))
        self.assertTrue(etd.is_unilateral_exercise("", "Single-Arm Dumbbell Row"))
        self.assertFalse(etd.is_unilateral_exercise("barbell-bench-press", "Barbell Bench Press"))
        self.assertFalse(etd.is_unilateral_exercise("deadlift", "Deadlift"))

    def test_augment_features_never_mirrors_fixed_camera(self) -> None:
        import random

        feats = np.zeros((20, 28), dtype=np.float32)
        feats[:, 0] = 1.0   # present
        feats[:, 1] = 0.25  # cx (left side of fixed camera frame)
        feats[:, 12] = 0.22 # ankle_x
        rng = random.Random(123)
        for _ in range(40):
            aug = tlt._augment_features(feats, rng)
            present = aug[:, 0] > 0.5
            # Should stay near 0.25, never flip to ~0.75
            self.assertTrue(np.all(aug[present, 1] < 0.40))
            self.assertTrue(np.all(aug[present, 12] < 0.40))

    def test_horizontal_wrist_channels_detect_fly_cycles(self) -> None:
        # Stationary chest fly: vertical wrist_y is flat, but wrist_spread oscillates strongly
        frames: list[lift_detector.PoseFrame] = []
        for i in range(60):
            t = round(i * 0.4, 3)
            wave = 0.5 * (1.0 - np.cos(i * 0.9))  # 0..1 periodic spread
            frames.append(
                lift_detector.PoseFrame(
                    t=t,
                    present=True,
                    cx=0.50,
                    cy=0.55,
                    bw=0.28,
                    bh=0.60,
                    torso_ang=5.0,
                    sh_y=0.35,
                    hip_y=0.55,
                    wrist_y=0.38,  # flat vertical!
                    wrist_to_sh_y=0.14,
                    elbow_ang=150.0,  # constant elbow angle!
                    knee_ang=110.0,
                    ankle_x=0.50,
                    ankle_y=0.85,
                    torso_len=0.20,
                    hip_ankle_dy=0.30,
                    wrist_to_sh_x=0.0,
                    wrist_spread=float(0.08 + 0.32 * wave),
                    wrist_conf=0.85,
                )
            )
        cyc = lift_detector._detect_rep_cycles(frames, 0, len(frames) - 1, expected_reps=8.0)
        self.assertIsNotNone(cyc)
        assert cyc is not None
        self.assertEqual(cyc["channel"], "wrist_spread")
        self.assertGreaterEqual(cyc["repCount"], 6.0)

        # Low wrist_conf must gate out horizontal channels cleanly
        low_conf_frames = [
            lift_detector.PoseFrame(**{**pf.__dict__, "wrist_conf": 0.10})
            for pf in frames
        ]
        cyc_low = lift_detector._detect_rep_cycles(low_conf_frames, 0, len(low_conf_frames) - 1)
        if cyc_low is not None:
            self.assertNotIn(cyc_low["channel"], ("wrist_spread", "wrist_to_sh_x"))

    def test_torso_cx_prevents_arm_swing_false_walking(self) -> None:
        # Stationary seated fly where wide arms swing bbox `cx` (0.40..0.52) while torso stays put
        frames: list[lift_detector.PoseFrame] = []
        for i in range(40):
            t = round(i * 0.4, 3)
            swing = float(np.sin(i * 0.9))
            frames.append(
                lift_detector.PoseFrame(
                    t=t,
                    present=True,
                    cx=0.46 + 0.06 * swing,
                    cy=0.55,
                    bw=0.75 + 0.15 * swing,
                    bh=0.86,
                    sh_y=0.35,
                    hip_y=0.60,
                    ankle_x=0.46,  # ankles fallback to torso_cx when off-screen
                    ankle_y=0.95,
                    torso_cx=0.46,
                    wrist_spread=0.40 + 0.35 * swing,
                    wrist_conf=0.90,
                )
            )
        sigs = lift_detector._compute_kinematic_signals(frames)
        max_loc = max(s["locomotion"] for s in sigs)
        self.assertLess(max_loc, 0.05, f"Arm swing falsely triggered walking locomotion={max_loc:.4f}")

    def test_video_referee_clamp_and_default_model(self) -> None:
        import gemini_video_referee as gvr

        self.assertEqual(gvr.DEFAULT_MODEL, "gemini-flash-latest")
        self.assertEqual(gvt.DEFAULT_MODEL, "gemini-flash-latest")
        s, e, clamped = gvr.clamp_trim_bounds(-1.5, 111.0, 74.0)
        self.assertEqual((s, e, clamped), (0.0, 74.0, True))
        s2, e2, clamped2 = gvr.clamp_trim_bounds(30.0, 10.0, 60.0)
        self.assertEqual((s2, e2, clamped2), (10.0, 30.0, True))
        s3, e3, clamped3 = gvr.clamp_trim_bounds(3.5, 24.4, 30.0)
        self.assertEqual((s3, e3, clamped3), (3.5, 24.4, False))


if __name__ == "__main__":
    unittest.main(verbosity=2)
