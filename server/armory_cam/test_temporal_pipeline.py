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

    def test_extended_trim_station_pad_learning_and_decay(self) -> None:
        import pose_calibration as pc

        def _sample(date: str, key: str, start_ext: float, end_ext: float) -> dict[str, object]:
            return {
                "key": key,
                "date": date,
                "channel": "wrist_y",
                "medAmp": 0.2,
                "channelAmps": {"wrist_y": 0.2},
                "stationCx": 0.5,
                "medBh": 0.6,
                "repPeriodSec": 2.5,
                "leadOffsetSec": 1.0 + start_ext,
                "tailOffsetSec": 0.8 + end_ext,
                "startExtendSec": start_ext,
                "endExtendSec": end_ext,
                "templateWave": None,
            }

        # Single saved extended trim immediately teaches extra station padding (even with active=False)
        doc1 = pc.aggregate_golden_samples([
            {
                **_sample("2026-12-18", "k1", 2.25, 1.5),
                "exId": "low-bar-squat",
                "exName": "Low-Bar Squat",
                "exSlug": "low-bar-squat",
                "exNameSlug": "low-bar-squat",
                "camera": "Rack Cam",
                "camSlug": "rack-cam",
            }
        ])
        prof1 = doc1["profiles"]["low-bar-squat|rack-cam"]
        self.assertFalse(prof1["active"])
        self.assertEqual(prof1["stationExtraLeadSec"], 2.25)
        self.assertEqual(prof1["stationExtraTailSec"], 1.5)
        self.assertEqual(
            pc.lookup_station_pad_adjust(doc1, ex_id="low-bar-squat", camera="Rack Cam"),
            (2.25, 1.5),
        )
        # Wildcard fallback works too
        self.assertEqual(
            pc.lookup_station_pad_adjust(doc1, ex_id="low-bar-squat", camera="Smith Cam"),
            (2.25, 1.5),
        )

        # Cap at 3.0 s
        grp_cap = [_sample("2026-12-18", "k1", 7.5, 5.2)]
        prof_cap = pc._aggregate_group(grp_cap)
        self.assertEqual(prof_cap["stationExtraLeadSec"], 3.0)
        self.assertEqual(prof_cap["stationExtraTailSec"], 3.0)

        # Decays back to 0.0 after 3 clean newer clips
        grp_decay = [
            _sample("2026-12-10", "k0", 2.25, 1.5),
            _sample("2026-12-11", "k1", 0.0, 0.0),
            _sample("2026-12-12", "k2", 0.0, 0.0),
            _sample("2026-12-13", "k3", 0.0, 0.0),
        ]
        prof_decay = pc._aggregate_group(grp_decay)
        self.assertEqual(prof_decay["stationExtraLeadSec"], 0.0)
        self.assertEqual(prof_decay["stationExtraTailSec"], 0.0)

        # Verify extract_golden_sample computes startExtendSec / endExtendSec directly
        with tempfile.TemporaryDirectory() as td:
            vpath = Path(td) / "clip.mp4"
            fourcc = cv2.VideoWriter_fourcc(*"mp4v")
            vw = cv2.VideoWriter(str(vpath), fourcc, 10.0, (64, 64))
            for _ in range(100):  # 10.0 s clip
                vw.write(np.zeros((64, 64, 3), dtype=np.uint8))
            vw.release()
            pfs = _make_synthetic_pose_frames(30)  # t=0..5.8
            cyc = {"channel": "sh_y", "extremaLocal": [(2, 0.2, "min"), (6, 0.5, "max"), (10, 0.2, "min")]}
            with (
                mock.patch.object(lift_detector, "extract_pose_frames", return_value=pfs),
                mock.patch.object(lift_detector, "_detect_rep_cycles", return_value=cyc),
            ):
                feat = pc.extract_golden_sample(
                    vpath,
                    trim_start_sec=-2.25,
                    trim_end_sec=11.5,
                    gt_reps=5,
                )
            self.assertIsNotNone(feat)
            assert feat is not None
            self.assertAlmostEqual(feat["startExtendSec"], 2.25, places=2)
            self.assertAlmostEqual(feat["endExtendSec"], 1.5, places=2)

    def test_station_auto_clip_applies_extra_pad_from_profiles(self) -> None:
        import armory_cam_server as ac

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            svc = ac.ArmoryCamService(
                root_dir=tmp,
                drive_backup_dir="",
                voice_autostart=False,
                share_publish_enabled=False,
            )
            try:
                cal_dir = tmp / "calibration"
                cal_dir.mkdir(parents=True, exist_ok=True)
                (cal_dir / "pose_profiles.json").write_text(
                    json.dumps({
                        "version": 1,
                        "goldenClips": 1,
                        "profiles": {
                            "smith-machine-romanian-deadlift|smith-cam": {
                                "sampleCount": 1,
                                "active": False,
                                "stationExtraLeadSec": 1.75,
                                "stationExtraTailSec": 1.25,
                            }
                        },
                    }),
                    encoding="utf-8",
                )
                cam = svc._find_camera("Smith Cam") or svc.cameras[0]
                scan = tmp / "scan.mp4"
                scan.write_bytes(b"mp4")
                now_ms = int(time.time() * 1000)
                with mock.patch.object(
                    ac,
                    "detect_station_sets_for_video",
                    return_value=[{"startSec": 5.0, "endSec": 25.0, "durationSec": 20.0, "repCount": 8}],
                ) as m_det:
                    svc._detect_window_for_method(
                        "marker_bar",
                        session_id="s_pad",
                        cam_cfg=cam,
                        win_s=now_ms - 40_000,
                        win_e=now_ms + 3_000,
                        set_at_ms=now_ms,
                        equip="smith",
                        ex_id="smith-machine-romanian-deadlift",
                        ex_name="Smith Machine Romanian Deadlift",
                        shared_scan_path=scan,
                    )
                self.assertEqual(m_det.call_count, 1)
                self.assertAlmostEqual(m_det.call_args.kwargs["pre_pad_sec"], 2.75, places=2)
                self.assertAlmostEqual(m_det.call_args.kwargs["post_pad_sec"], 2.0, places=2)
            finally:
                svc.stop_background()

    def test_clip_audit_ui_extended_trim_guards(self) -> None:
        import clip_audit_ui as cau

        html = cau.CLIP_AUDIT_HTML
        self.assertIn("round2(vid.duration)", html)
        self.assertIn("Math.min(-cs.tapeOffsetSec", html)
        self.assertIn("camera: s.camera", html)
        self.assertIn("lanUrl: s.lanUrl", html)
        self.assertIn("!cs.reviewedAt && !cs.dirty && (!cs.trimEndSec || cs.trimEndSec > cs.origDur)", html)
        self.assertIn("extendedStart", html)
        self.assertIn("extendedEnd", html)

    def test_audit_review_api_persists_negative_in_and_extended_out(self) -> None:
        import armory_cam_server as ac

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            audits_dir = tmp / "audits"
            audits_dir.mkdir(parents=True, exist_ok=True)
            (audits_dir / "2026-12-18_clip_audit.json").write_text(
                json.dumps({"date": "2026-12-18", "scorecard": {"totalSets": 1}, "sets": []}),
                encoding="utf-8",
            )
            svc = ac.ArmoryCamService(
                root_dir=tmp,
                drive_backup_dir="",
                voice_autostart=False,
                share_publish_enabled=False,
            )
            try:
                app = ac.create_app(svc)
                cli = app.test_client()
                sk = "sess:smith-machine-rdl:s1"
                resp = cli.post(
                    "/api/clips/audits/2026-12-18/review",
                    json={
                        "setKey": sk,
                        "entry": {
                            "reviewed": True,
                            "exId": "smith-machine-rdl",
                            "exName": "Smith Machine RDL",
                            "camera": "Smith Cam",
                            "lanUrl": "/clips/2026-12-18/test.mp4",
                            "setLabel": "Set 1",
                            "fileName": "test.mp4",
                            "trimStartSec": -2.4,
                            "trimEndSec": 26.5,
                            "origDurSec": 25.0,
                            "verdicts": ["start_cut_off", "end_cut_off"],
                        },
                    },
                )
                self.assertEqual(resp.status_code, 200)
                data = resp.get_json()
                self.assertTrue(data["ok"])

                det = cli.get("/api/clips/audits/2026-12-18").get_json()
                saved = det["review"]["sets"][sk]
                self.assertEqual(saved["trimStartSec"], -2.4)
                self.assertEqual(saved["trimEndSec"], 26.5)
                self.assertEqual(saved["camera"], "Smith Cam")

                gt = json.loads((audits_dir / "ground_truth_index.json").read_text(encoding="utf-8"))
                gt_row = gt[f"2026-12-18|{sk}"]
                self.assertEqual(gt_row["trimStartSec"], -2.4)
                self.assertEqual(gt_row["trimEndSec"], 26.5)
                self.assertEqual(gt_row["camera"], "Smith Cam")
                self.assertEqual(gt_row["date"], "2026-12-18")
            finally:
                svc.stop_background()

    def test_motion_energy_suppresses_awb_led_flicker_but_keeps_real_motion(self) -> None:
        import armory_cam_server as ac

        rng = np.random.default_rng(7)
        # Textured blue-lit room baseline
        y_grid, x_grid = np.mgrid[0:135, 0:240]
        tex = (30 + 25 * np.sin(x_grid * 0.15) + 20 * np.cos(y_grid * 0.2)).astype(np.float32)
        f1 = np.zeros((135, 240, 3), dtype=np.float32)
        f1[:, :, 0] = np.clip(tex * 1.9 + 40, 0, 255)  # Blue dominant
        f1[:, :, 1] = np.clip(tex * 0.8 + 15, 0, 255)
        f1[:, :, 2] = np.clip(tex * 0.5 + 10, 0, 255)  # Red low

        # Reproduce Dec 18 00:30 AWB red-channel jump (+26 R, -5 B, -2 G) + mild +/-2 sensor noise
        noise = rng.integers(-2, 3, size=f1.shape).astype(np.float32)
        f2_awb = np.clip(f1 + np.array([-5.0, -2.0, 26.0], dtype=np.float32) + noise, 0, 255)
        sc_awb = ac.compute_motion_energy_from_frames([f1.astype(np.uint8), f2_awb.astype(np.uint8)])
        self.assertLess(sc_awb, 1.0, f"AWB LED jump should stay < 1.0, got {sc_awb}")

        # Real localized person-sized motion on top of that exact same AWB jump must still trigger strongly
        f2_person = f2_awb.copy()
        f2_person[40:100, 100:130, :] = np.clip(f2_person[40:100, 100:130, :] + 110.0, 0, 255)
        sc_person = ac.compute_motion_energy_from_frames([f1.astype(np.uint8), f2_person.astype(np.uint8)])
        self.assertGreater(sc_person, 4.0, f"Person motion under AWB jump should score > 4.0, got {sc_person}")

        # Extreme light switch / flash (dark luma=8 -> bright luma=150) must still trigger strongly
        dark = np.clip(np.full((135, 240, 3), 8, dtype=np.int16) + rng.integers(-1, 2, size=(135, 240, 3)), 0, 255).astype(np.uint8)
        bright = np.clip(np.full((135, 240, 3), 150, dtype=np.int16) + rng.integers(-1, 2, size=(135, 240, 3)), 0, 255).astype(np.uint8)
        sc_flash = ac.compute_motion_energy_from_frames([dark, bright])
        self.assertGreater(sc_flash, 10.0, f"Light switch dark->bright should score > 10.0, got {sc_flash}")

    def test_extended_review_recuts_mp4_and_preserves_shortfall(self) -> None:
        import armory_cam_server as ac
        import pose_calibration as pc

        def _write_mp4(path: Path, dur_sec: float, fps: float = 10.0) -> None:
            path.parent.mkdir(parents=True, exist_ok=True)
            vw = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (64, 64))
            for _ in range(int(round(dur_sec * fps))):
                vw.write(np.zeros((64, 64, 3), dtype=np.uint8))
            vw.release()

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            clip_path = tmp / "clips" / "2026-12-18" / "test.mp4"
            _write_mp4(clip_path, 10.0)
            (tmp / "clips" / "index.jsonl").write_text(
                json.dumps({
                    "fileName": "test.mp4",
                    "lanUrl": "/clips/2026-12-18/test.mp4",
                    "camera": "Rack Cam",
                    "startMs": 100_000,
                    "endMs": 110_000,
                    "durationSec": 10,
                    "hasAudio": False,
                }) + "\n",
                encoding="utf-8",
            )
            audits_dir = tmp / "audits"
            audits_dir.mkdir(parents=True, exist_ok=True)
            sk = "sess1:low-bar-squat:s1"
            (audits_dir / "2026-12-18_clip_audit.json").write_text(
                json.dumps({
                    "date": "2026-12-18",
                    "scorecard": {"totalSets": 1},
                    "sets": [{
                        "setKey": sk,
                        "sessionId": "sess1",
                        "camera": "Rack Cam",
                        "fileName": "test.mp4",
                        "lanUrl": "/clips/2026-12-18/test.mp4",
                        "clipStartMs": 100_000,
                        "clipEndMs": 110_000,
                        "clipDurSec": 10.0,
                        "exId": "low-bar-squat",
                        "exName": "Low Bar Squat",
                    }],
                }),
                encoding="utf-8",
            )

            svc = ac.ArmoryCamService(
                root_dir=tmp,
                drive_backup_dir="",
                voice_autostart=False,
                share_publish_enabled=False,
            )
            try:
                fake_segs = [
                    ac.SegmentInfo(
                        path=tmp / "seg0.ts",
                        start_ms=95_000,
                        end_ms=115_000,
                        camera="Rack Cam",
                        energy=0.0,
                    )
                ]

                def _fake_encode(_segs, _cam, _s_ms, _e_ms, out_path: Path, **_kw) -> bool:
                    _write_mp4(Path(out_path), 12.5)
                    return True

                with (
                    mock.patch.object(svc, "find_segments", return_value=fake_segs),
                    mock.patch.object(svc, "_encode_segments_mp4", side_effect=_fake_encode),
                    mock.patch.object(svc, "_postprocess_clip_bg", return_value=None),
                ):
                    app = ac.create_app(svc)
                    cli = app.test_client()
                    resp = cli.post(
                        "/api/clips/audits/2026-12-18/review",
                        json={
                            "setKey": sk,
                            "entry": {
                                "reviewed": True,
                                "exId": "low-bar-squat",
                                "exName": "Low Bar Squat",
                                "camera": "Rack Cam",
                                "lanUrl": "/clips/2026-12-18/test.mp4",
                                "sessionId": "sess1",
                                "clipStartMs": 100_000,
                                "clipEndMs": 110_000,
                                "fileName": "test.mp4",
                                "trimStartSec": -2.5,
                                "trimEndSec": 10.0,
                                "origDurSec": 10.0,
                                "verdicts": ["start_cut_off"],
                            },
                        },
                    )
                    self.assertEqual(resp.status_code, 200)
                    body = resp.get_json()
                    self.assertTrue(body["ok"])
                    jid = body.get("recutJobId")
                    self.assertTrue(jid, "Expected recutJobId for extended trim")

                    job = None
                    for _ in range(50):
                        jr = cli.get(f"/api/clips/audits/recut/{jid}")
                        self.assertEqual(jr.status_code, 200)
                        job = jr.get_json()
                        if job["status"] != "running":
                            break
                        time.sleep(0.1)
                    assert job is not None
                    self.assertEqual(job["status"], "done", f"Unexpected job status: {job}")
                    self.assertAlmostEqual(job["newDurSec"], 12.5, places=1)

                # Verify disk MP4 was atomically replaced (~12.5s)
                cap = cv2.VideoCapture(str(clip_path))
                fps = float(cap.get(cv2.CAP_PROP_FPS) or 10.0)
                nf = float(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0)
                cap.release()
                self.assertAlmostEqual(nf / fps, 12.5, places=1)

                # Verify index.jsonl updated
                idx_row = json.loads((tmp / "clips" / "index.jsonl").read_text(encoding="utf-8").splitlines()[-1])
                self.assertEqual(idx_row["startMs"], 97_500)
                self.assertEqual(idx_row["endMs"], 110_000)

                # Verify audit JSON updated
                adoc = json.loads((audits_dir / "2026-12-18_clip_audit.json").read_text(encoding="utf-8"))
                self.assertEqual(adoc["sets"][0]["clipStartMs"], 97_500)
                self.assertEqual(adoc["sets"][0]["clipEndMs"], 110_000)
                self.assertAlmostEqual(adoc["sets"][0]["clipDurSec"], 12.5, places=1)

                # Verify review JSON & GT index reset trim bounds, clear start_cut_off, and keep origStartExtendSec=2.5
                rev = json.loads((audits_dir / "reviews" / "2026-12-18_clip_review.json").read_text(encoding="utf-8"))
                ent = rev["sets"][sk]
                self.assertEqual(ent["trimStartSec"], 0.0)
                self.assertAlmostEqual(ent["trimEndSec"], 12.5, places=1)
                self.assertAlmostEqual(ent["origDurSec"], 12.5, places=1)
                self.assertAlmostEqual(ent["origStartExtendSec"], 2.5, places=2)
                self.assertEqual(ent["verdicts"], ["clean"])
                self.assertIsInstance(ent.get("recutFromTape"), dict)

                gt = json.loads((audits_dir / "ground_truth_index.json").read_text(encoding="utf-8"))
                gt_row = gt[f"2026-12-18|{sk}"]
                self.assertEqual(gt_row["trimStartSec"], 0.0)
                self.assertAlmostEqual(gt_row["origStartExtendSec"], 2.5, places=2)
                self.assertEqual(gt_row["verdicts"], ["clean"])

                # Verify calibration still preserves shortfall from orig_start_extend_sec=2.5
                pfs = _make_synthetic_pose_frames(30)
                cyc = {"channel": "sh_y", "extremaLocal": [(2, 0.2, "min"), (6, 0.5, "max"), (10, 0.2, "min")]}
                with (
                    mock.patch.object(lift_detector, "extract_pose_frames", return_value=pfs),
                    mock.patch.object(lift_detector, "_detect_rep_cycles", return_value=cyc),
                ):
                    feat = pc.extract_golden_sample(
                        clip_path,
                        trim_start_sec=0.0,
                        trim_end_sec=12.5,
                        orig_start_extend_sec=2.5,
                        orig_end_extend_sec=0.0,
                    )
                self.assertIsNotNone(feat)
                assert feat is not None
                self.assertAlmostEqual(feat["startExtendSec"], 2.5, places=2)
            finally:
                svc.stop_background()

    def test_extended_review_skips_gracefully_when_tape_expired_and_ignores_inbounds(self) -> None:
        import armory_cam_server as ac

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            clip_path = tmp / "clips" / "2026-12-18" / "test2.mp4"
            clip_path.parent.mkdir(parents=True, exist_ok=True)
            vw = cv2.VideoWriter(str(clip_path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (64, 64))
            for _ in range(100):
                vw.write(np.zeros((64, 64, 3), dtype=np.uint8))
            vw.release()
            (tmp / "clips" / "index.jsonl").write_text(
                json.dumps({
                    "fileName": "test2.mp4",
                    "lanUrl": "/clips/2026-12-18/test2.mp4",
                    "camera": "Rack Cam",
                    "startMs": 100_000,
                    "endMs": 110_000,
                    "durationSec": 10,
                    "hasAudio": False,
                }) + "\n",
                encoding="utf-8",
            )
            audits_dir = tmp / "audits"
            audits_dir.mkdir(parents=True, exist_ok=True)
            (audits_dir / "2026-12-18_clip_audit.json").write_text(
                json.dumps({"date": "2026-12-18", "scorecard": {"totalSets": 1}, "sets": []}),
                encoding="utf-8",
            )
            svc = ac.ArmoryCamService(
                root_dir=tmp,
                drive_backup_dir="",
                voice_autostart=False,
                share_publish_enabled=False,
            )
            try:
                app = ac.create_app(svc)
                cli = app.test_client()
                sk = "sess2:squat:s1"

                # In-bounds save must NOT trigger recutJobId
                r_in = cli.post(
                    "/api/clips/audits/2026-12-18/review",
                    json={
                        "setKey": sk,
                        "entry": {
                            "reviewed": True,
                            "camera": "Rack Cam",
                            "lanUrl": "/clips/2026-12-18/test2.mp4",
                            "clipStartMs": 100_000,
                            "clipEndMs": 110_000,
                            "fileName": "test2.mp4",
                            "trimStartSec": 1.5,
                            "trimEndSec": 9.0,
                            "origDurSec": 10.0,
                            "verdicts": ["clean"],
                        },
                    },
                ).get_json()
                self.assertTrue(r_in["ok"])
                self.assertNotIn("recutJobId", r_in)

                # Extended save with no raw tape segments -> skipped gracefully, review retains -2.5
                with mock.patch.object(svc, "find_segments", return_value=[]):
                    r_ext = cli.post(
                        "/api/clips/audits/2026-12-18/review",
                        json={
                            "setKey": sk,
                            "entry": {
                                "reviewed": True,
                                "camera": "Rack Cam",
                                "lanUrl": "/clips/2026-12-18/test2.mp4",
                                "clipStartMs": 100_000,
                                "clipEndMs": 110_000,
                                "fileName": "test2.mp4",
                                "trimStartSec": -2.5,
                                "trimEndSec": 10.0,
                                "origDurSec": 10.0,
                                "verdicts": ["start_cut_off"],
                            },
                        },
                    ).get_json()
                    self.assertTrue(r_ext["ok"])
                    jid = r_ext["recutJobId"]
                    job = None
                    for _ in range(30):
                        job = cli.get(f"/api/clips/audits/recut/{jid}").get_json()
                        if job["status"] != "running":
                            break
                        time.sleep(0.1)
                    assert job is not None
                    self.assertEqual(job["status"], "skipped")

                rev = json.loads((audits_dir / "reviews" / "2026-12-18_clip_review.json").read_text(encoding="utf-8"))
                self.assertEqual(rev["sets"][sk]["trimStartSec"], -2.5)
            finally:
                svc.stop_background()


if __name__ == "__main__":
    unittest.main(verbosity=2)
