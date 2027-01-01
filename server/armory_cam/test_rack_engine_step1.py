"""Comprehensive unit & integration tests for Step 1 of the RackClip / Armory Fit refactor.

Covers:
  1. `bar_tracker.py:221` (and `:787`, `:2730`) + `lift_detector.py:417` VRAM batch chunking
     (`batch=8` standard, `batch=4` for `11x`/`11l`/`26l`).
  2. Externalized `stations.json` (`station_config.py`) with safe fallback defaults & overrides.
  3. Pluggable `pose_backends.py` (Ultralytics YOLO + Apache-2.0 ONNX channel orders,
     `CUDAExecutionProvider` `kSameAsRequested`, COCO-17 output shims, Pass-2 `yolo11x` default).
  4. 3-method `StorageAdapter` + `LocalDiskStore` (`save_file`, `get_url`, `delete_file`)
     with strict path-traversal rejection & isolation from `clips/`.
  5. Locked `RackEngine` (`RC`/`RA`/`RR`) sidecar schemas (`clip.json`, `analytics.json`
     with optional `barPath[]`, `load.json` seam) + Flask `/api/clips/rackengine/*` routes.
"""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

import numpy as np

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import bar_tracker as bt
import clip_analytics as ca
import lift_detector as ld
import nightly_clip_audit as nca
import pose_backends as pb
import rack_engine as re_mod
import station_config as sc
import storage_adapter as sa


def _make_fake_pose_result(n_persons: int = 1, w: int = 320, h: int = 240) -> pb.PoseDetectionResult:
    if n_persons <= 0:
        return pb.PoseDetectionResult.empty()
    boxes = np.array([[w * 0.35, h * 0.2, w * 0.65, h * 0.85]] * n_persons, dtype=np.float32)
    bconf = np.full((n_persons,), 0.92, dtype=np.float32)
    kxy = np.zeros((n_persons, 17, 2), dtype=np.float32)
    for i in range(n_persons):
        kxy[i, 5] = [w * 0.45, h * 0.32]
        kxy[i, 6] = [w * 0.55, h * 0.32]
        kxy[i, 9] = [w * 0.44, h * 0.38]
        kxy[i, 10] = [w * 0.56, h * 0.38]
        kxy[i, 11] = [w * 0.46, h * 0.60]
        kxy[i, 12] = [w * 0.54, h * 0.60]
    kconf = np.full((n_persons, 17), 0.90, dtype=np.float32)
    return pb.PoseDetectionResult(boxes, bconf, kxy, kconf)


class TestBatchChunkingVramFix(unittest.TestCase):
    def test_resolve_pose_batch_size_caps_heavy_and_standard_models(self) -> None:
        self.assertEqual(pb.resolve_pose_batch_size("yolo11n-pose.pt"), 8)
        self.assertEqual(pb.resolve_pose_batch_size("yolo11m-pose.pt"), 8)
        self.assertEqual(pb.resolve_pose_batch_size("yolo26s-pose.pt"), 8)
        self.assertEqual(pb.resolve_pose_batch_size("yolo11x-pose.pt"), 4)
        self.assertEqual(pb.resolve_pose_batch_size("yolo11l-pose.pt"), 4)
        self.assertEqual(pb.resolve_pose_batch_size("yolo26l-pose.pt"), 4)
        self.assertEqual(pb.resolve_pose_batch_size(Path(r"S:\ArmoryCam\models\pose\yolo11x-pose.pt")), 4)
        # Caller requesting smaller batch is respected; requesting >8 is capped
        self.assertEqual(pb.resolve_pose_batch_size("yolo11n-pose.pt", default_batch=3), 3)
        self.assertEqual(pb.resolve_pose_batch_size("yolo11n-pose.pt", default_batch=66), 8)
        self.assertEqual(pb.resolve_pose_batch_size("yolo11x-pose.pt", default_batch=16), 4)

    def test_predict_pose_chunked_66_frames_and_cpu_fallback(self) -> None:
        frames_66 = [np.zeros((120, 160, 3), dtype=np.uint8) for _ in range(66)]

        # Standard model -> chunks of <= 8 (66 = 8*8 + 2 -> 9 calls)
        seen_std: list[int] = []
        m_std = SimpleNamespace(
            ckpt_path="yolo11n-pose.pt",
            predict=lambda chunk, **kw: (seen_std.append(len(chunk)) or [_make_fake_pose_result() for _ in chunk]),
        )
        out_std = pb.predict_pose_chunked(m_std, frames_66, device="cuda:0")
        self.assertEqual(len(out_std), 66)
        self.assertEqual(max(seen_std), 8)
        self.assertEqual(sum(seen_std), 66)

        # Heavy model (11x / 11l / 26l) -> chunks of <= 4 (66 = 16*4 + 2 -> 17 calls)
        for heavy in ("yolo11x-pose.pt", "yolo11l-pose.pt", "yolo26l-pose.pt"):
            seen_h: list[int] = []
            m_h = SimpleNamespace(
                ckpt_path=heavy,
                predict=lambda chunk, **kw: (seen_h.append(len(chunk)) or [_make_fake_pose_result() for _ in chunk]),
            )
            out_h = pb.predict_pose_chunked(m_h, frames_66, device="cuda:0")
            self.assertEqual(len(out_h), 66)
            self.assertEqual(max(seen_h), 4, f"{heavy} exceeded batch=4")
            self.assertEqual(sum(seen_h), 66)

        # CUDA failure falls back cleanly to CPU without dropping frames
        devs_used: list[str] = []

        def _flaky_predict(chunk, **kw):
            devs_used.append(str(kw.get("device")))
            if kw.get("device") != "cpu":
                raise RuntimeError("CUDA OOM simulated")
            return [_make_fake_pose_result() for _ in chunk]

        m_flaky = SimpleNamespace(ckpt_path="yolo11n-pose.pt", predict=_flaky_predict)
        out_fb = pb.predict_pose_chunked(m_flaky, frames_66[:10], device="cuda:0")
        self.assertEqual(len(out_fb), 10)
        self.assertEqual(devs_used, ["cuda:0", "cpu", "cpu"])

        # Empty input & single ndarray edge cases
        self.assertEqual(pb.predict_pose_chunked(m_std, [], device="cpu"), [])
        one = pb.predict_pose_chunked(m_std, frames_66[0], device="cpu")
        self.assertEqual(len(one), 1)

    def test_bar_tracker_inspect_smith_chunks_66_frames_at_line_221(self) -> None:
        """Directly exercises `bar_tracker._inspect_smith_pose_and_tail` with 60+ requested frames."""
        fps = 25.0
        n_fr = 750  # 30.0s -> triggers head_ts + row_head_ts + core_ts + tail_ts (~60+ frames)
        times = np.arange(n_fr, dtype=np.float64) / fps
        ext = [(int(round((2.0 + k * 1.8) * fps)), (10.0 if k % 2 else 0.0), ("max" if k % 2 else "min")) for k in range(14)]

        class _FakeCap:
            def __init__(self) -> None:
                self._fi = 0

            def isOpened(self) -> bool:
                return True

            def get(self, prop: int) -> float:
                if prop == bt.cv2.CAP_PROP_FPS:
                    return fps
                if prop == bt.cv2.CAP_PROP_FRAME_WIDTH:
                    return 320.0
                if prop == bt.cv2.CAP_PROP_FRAME_HEIGHT:
                    return 240.0
                if prop == bt.cv2.CAP_PROP_FRAME_COUNT:
                    return float(n_fr)
                return 0.0

            def grab(self) -> bool:
                if self._fi >= n_fr:
                    return False
                self._fi += 1
                return True

            def retrieve(self):
                return True, np.zeros((240, 320, 3), dtype=np.uint8)

            def release(self) -> None:
                return None

        for model_name, want_max in (("yolo11n-pose.pt", 8), ("yolo11x-pose.pt", 4)):
            chunk_sizes: list[int] = []
            fake_model = SimpleNamespace(
                ckpt_path=model_name,
                predict=lambda chunk, **kw: (chunk_sizes.append(len(chunk)) or [_make_fake_pose_result() for _ in chunk]),
            )
            with mock.patch.object(bt, "_get_pose_veto_model", return_value=(fake_model, "cuda:0")):
                with mock.patch.object(bt.cv2, "VideoCapture", return_value=_FakeCap()):
                    bt._inspect_smith_pose_and_tail(Path("dummy_smith_66.mp4"), ext, times)
            self.assertGreaterEqual(sum(chunk_sizes), 45, "Expected large multi-segment frame batch")
            self.assertLessEqual(max(chunk_sizes), want_max, f"{model_name} sent batch>{want_max}: {chunk_sizes}")


class TestStationConfigExternalization(unittest.TestCase):
    def tearDown(self) -> None:
        sc.clear_station_config_cache()
        bt.reload_station_rois()

    def test_live_stations_json_and_fallback_resilience(self) -> None:
        live_path = Path(r"S:\ArmoryCam\stations.json")
        self.assertTrue(live_path.is_file(), "S:\\ArmoryCam\\stations.json must exist")
        cfg = sc.load_station_config(live_path, force_reload=True)
        self.assertEqual(cfg["schema"], sc.STATIONS_SCHEMA_ID)
        self.assertEqual(cfg["defaultCamera"], "Rack Cam")
        self.assertEqual(sc.get_bar_tare_lb("bb", path=live_path), 45.0)
        self.assertEqual(sc.get_bar_tare_lb("smith", path=live_path), 50.0)
        self.assertEqual(sc.get_station_rois(live_path)["rack_barbell"], (0.14, 0.25, 0.36, 0.82))
        self.assertEqual(sc.get_station_fallback_rois(live_path)["smith_bar"], (0.02, 0.20, 0.28, 0.86))

        with tempfile.TemporaryDirectory() as td:
            # Missing file -> safe defaults
            missing = Path(td) / "nope.json"
            self.assertEqual(sc.get_default_camera(missing), "Rack Cam")
            self.assertEqual(sc.get_bar_tare_lb("smith", path=missing), 50.0)
            self.assertIn("rack_barbell", sc.get_station_rois(missing))

            # Corrupt JSON -> safe defaults
            corrupt = Path(td) / "corrupt.json"
            corrupt.write_text("{not valid json", encoding="utf-8")
            self.assertEqual(sc.get_default_camera(corrupt), "Rack Cam")
            self.assertEqual(sc.get_station_rois(corrupt)["cable_stack"], (0.87, 0.30, 0.99, 0.80))

            # Custom gym override + invalid ROI safely ignored
            custom = Path(td) / "custom_stations.json"
            custom.write_text(
                json.dumps({
                    "defaultCamera": "Main Rack",
                    "cameras": {
                        "rack": {"name": "Main Rack", "aliases": ["main rack", "rack"], "defaultStation": "rack_barbell"},
                    },
                    "stationRois": {
                        "rack_barbell": [0.10, 0.20, 0.40, 0.80],
                        "bad_roi": [0.90, 0.20, 0.10, 0.80],
                    },
                    "barTareWeightsLb": {"bb": 44.0, "smith": 35.0},
                }),
                encoding="utf-8",
            )
            rois = sc.get_station_rois(custom)
            self.assertEqual(rois["rack_barbell"], (0.10, 0.20, 0.40, 0.80))
            self.assertNotIn("bad_roi", rois)
            self.assertEqual(sc.get_default_camera(custom), "Main Rack")
            self.assertEqual(sc.get_bar_tare_lb("bb", path=custom), 44.0)
            self.assertEqual(sc.get_bar_tare_lb("smith", path=custom), 35.0)
            self.assertEqual(
                sc.resolve_station_for_camera("Main Rack", ex_id="low-bar-squat", mode="analytics", path=custom),
                "rack_barbell",
            )
            self.assertIsNone(sc.resolve_station_for_camera("Phone Cam", ex_id="low-bar-squat", mode="analytics", path=custom))
            self.assertIsNone(sc.resolve_station_for_camera("Smith Wide", equip="db", ex_name="Dumbbell Curl", mode="smart", path=custom))

            bt.reload_station_rois(custom)
            self.assertEqual(bt.STATION_ROIS["rack_barbell"], (0.10, 0.20, 0.40, 0.80))


class TestPoseBackendsAndPass2Upgrade(unittest.TestCase):
    def test_verified_channel_orders_and_ort_cuda_options(self) -> None:
        self.assertTrue(pb.VERIFIED_CHANNEL_RGB["rfdetr"])
        self.assertFalse(pb.VERIFIED_CHANNEL_RGB["yolox"])
        self.assertFalse(pb.VERIFIED_CHANNEL_RGB["rtmpose"])
        self.assertTrue(pb.VERIFIED_CHANNEL_RGB["vitpose"])

        rf_spec = pb.resolve_backend_spec("rfdetr_m+rtmpose-x")
        self.assertEqual(rf_spec["license"], "Apache-2.0")
        self.assertTrue(rf_spec["det_rgb"])
        self.assertFalse(rf_spec["pose_rgb"])

        yx_spec = pb.resolve_backend_spec("yolox_x+rtmpose-x")
        self.assertEqual(yx_spec["license"], "Apache-2.0")
        self.assertFalse(yx_spec["det_rgb"])
        self.assertFalse(yx_spec["pose_rgb"])

        vp_spec = pb.resolve_backend_spec("yolox_x+vitpose-b")
        self.assertFalse(vp_spec["det_rgb"])
        self.assertTrue(vp_spec["pose_rgb"])

        provs = pb.build_ort_providers()
        self.assertEqual(provs[0][0], "CUDAExecutionProvider")
        self.assertEqual(provs[0][1]["arena_extend_strategy"], "kSameAsRequested")
        self.assertEqual(provs[1], "CPUExecutionProvider")
        self.assertEqual(pb.build_ort_providers(device="cpu"), ["CPUExecutionProvider"])

    def test_coco17_result_parity_and_indexed_slice_shim(self) -> None:
        empty = pb.PoseDetectionResult.empty()
        self.assertEqual(len(empty), 0)
        self.assertIsNone(empty.boxes)
        self.assertIsNone(empty.keypoints)
        self.assertEqual(empty.keypoints_data.shape, (0, 17, 3))

        res = _make_fake_pose_result(n_persons=2)
        self.assertEqual(len(res), 2)
        self.assertEqual(res.boxes_xyxy.shape, (2, 4))
        self.assertEqual(res.keypoints_xy.shape, (2, 17, 2))
        self.assertEqual(res.keypoints_conf.shape, (2, 17))
        self.assertEqual(res.keypoints_data.shape, (2, 17, 3))
        # Ultralytics-compatible shim + indexed `.cpu().numpy()` used by legacy_rep_verifier.py
        self.assertEqual(res.boxes.xyxy.cpu().numpy().shape, (2, 4))
        self.assertEqual(res.keypoints.data[0].cpu().numpy().shape, (17, 3))
        roundtrip = pb.PoseDetectionResult.from_ultralytics(res)
        np.testing.assert_allclose(roundtrip.keypoints_data, res.keypoints_data)

    def test_live_dvr_stays_yolo11n_and_nightly_pass2_upgraded_to_yolo11x(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ARMORY_POSE_BACKEND", None)
            os.environ.pop("ARMORY_POSE_MODEL", None)
            self.assertEqual(pb.normalize_backend_name(None), "yolo11n-pose")
            self.assertEqual(ld.DEFAULT_POSE_MODEL_PATH.name, "yolo11n-pose.pt")
            self.assertEqual(bt.DEFAULT_POSE_VETO_MODEL.name, "yolo11n-pose.pt")

        # Nightly Pass-2 defaults upgraded to yolo11x-pose.pt across audit, pipeline, and VBS launcher
        self.assertEqual(pb.DEFAULT_NIGHTLY_PASS2_MODEL_NAME, "yolo11x-pose.pt")
        nca_txt = (_HERE / "nightly_clip_audit.py").read_text(encoding="utf-8")
        self.assertIn('default="yolo11x-pose.pt"', nca_txt)
        pipe_txt = (_HERE / "run_nightly_pipeline.py").read_text(encoding="utf-8")
        self.assertIn('"yolo11x-pose.pt"', pipe_txt)
        self.assertNotIn('"yolo11m-pose.pt"', pipe_txt)
        vbs_txt = (_HERE / "run_nightly_clip_audit_hidden.vbs").read_text(encoding="utf-8")
        self.assertIn("--hybrid-model yolo11x-pose.pt", vbs_txt)

        # Verify dynamic model label in merge_hybrid_audit_result warning
        n_res = {"status": "OK", "clipDurSec": 20.0, "suggestStartSec": 2.0, "suggestEndSec": 18.0, "repsDetected": 5.0, "detector": "pose_v2"}
        x_chop = {"status": "OK", "clipDurSec": 20.0, "suggestStartSec": 8.0, "suggestEndSec": 18.0, "repsDetected": 5.0, "detector": "pose_v2"}
        merged = nca.merge_hybrid_audit_result(n_res, x_chop, logged_reps=5)
        self.assertEqual(merged["hybrid"]["mode"], "yolo11n+yolo11x")
        self.assertTrue(any("yolo11x sanity guard blocked" in w for w in merged["warnings"]))


class TestStorageAdapterAndRackEngineContracts(unittest.TestCase):
    def test_local_disk_store_3_methods_and_traversal_hardening(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = sa.LocalDiskStore(Path(td) / "rackclip_sessions")
            self.assertIsInstance(store, sa.StorageAdapter)

            # Save bytes, Path, and BytesIO
            k1 = store.save_file("sessions/s1/c1/clip.json", b'{"ok":true}', content_type="application/json")
            self.assertEqual(k1, "sessions/s1/c1/clip.json")
            self.assertEqual(store.get_url(k1), "/api/clips/rackengine/files/sessions/s1/c1/clip.json")
            self.assertEqual(store.resolve_local_path(k1).read_bytes(), b'{"ok":true}')

            src_f = Path(td) / "src.mp4"
            src_f.write_bytes(b"mp4bytes")
            k2 = store.save_file("sessions/s1/c1/clip.mp4", src_f, content_type="video/mp4")
            self.assertEqual(store.resolve_local_path(k2).read_bytes(), b"mp4bytes")

            k3 = store.save_file("sessions/s1/c1/load.json", io.BytesIO(b'{"v":1}'))
            self.assertEqual(store.resolve_local_path(k3).read_bytes(), b'{"v":1}')

            # Delete idempotency
            self.assertTrue(store.delete_file(k1))
            self.assertFalse(store.delete_file(k1))

            # Path traversal & invalid key attacks
            for bad in ("", "   ", "../evil.txt", "sessions/../../evil.txt", "/etc/passwd", r"C:\Windows\win.ini", "a\x00b", "a:b/c.json"):
                with self.assertRaises(ValueError, msg=f"Should reject unsafe key {bad!r}"):
                    store.save_file(bad, b"x")
                with self.assertRaises(ValueError, msg=f"Should reject unsafe url key {bad!r}"):
                    store.get_url(bad)
                with self.assertRaises(ValueError, msg=f"Should reject unsafe delete key {bad!r}"):
                    store.delete_file(bad)

    def test_rack_engine_schemas_validators_bar_path_and_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            clips_dir = root / "clips"
            clips_dir.mkdir()
            fake_mp4 = root / "sample_squat.mp4"
            fake_mp4.write_bytes(b"fake-video-payload")

            store = sa.LocalDiskStore(root / "rackclip_sessions")
            engine = re_mod.RackEngine(storage=store, pose_backend="rfdetr_m+rtmpose-x")

            # Build normalized barPath
            ts = np.linspace(0.0, 5.0, 120)
            xs = np.full_like(ts, 0.25)
            ys = 0.50 + 0.15 * np.sin(2.0 * np.pi * ts / 2.5)
            bp = re_mod.build_bar_path_samples(ts, xs, ys, source="marker", max_hz=10.0)
            self.assertGreaterEqual(len(bp), 40)
            self.assertLessEqual(len(bp), 65)
            self.assertEqual(bp[0]["source"], "marker")

            # Build RC, RA, RR sidecars
            base_an = ca.summarize_reps_payload(
                [{"n": 1, "startSec": 1.0, "turnSec": 2.2, "endSec": 3.5, "durSec": 2.5, "upSec": 1.3, "downSec": 1.1, "pauseSec": 0.1}],
                clip_path=fake_mp4,
                clip_dur_sec=5.0,
                ex_id="low-bar-squat",
                ex_name="Low Bar Squat",
                camera="Rack Cam",
                method="bar_tracker:rack_barbell",
                confidence=0.95,
                logged_reps=1,
            )
            ra_doc = re_mod.build_analytics_sidecar(base_an, clip_id="rc_test1", pose_backend="rfdetr_m+rtmpose-x", bar_path=bp)
            ok_a, errs_a = re_mod.validate_analytics_sidecar(ra_doc)
            self.assertTrue(ok_a, errs_a)
            # Backward compatibility with Phone compact sync
            compact_default = ca.compact_for_phone(ra_doc)
            self.assertNotIn("barPath", compact_default)
            compact_bp = ca.compact_for_phone(ra_doc, include_bar_path=True)
            self.assertEqual(len(compact_bp["barPath"]), len(bp))

            rr_doc = re_mod.build_load_sidecar(
                clip_id="rc_test1",
                status="ok",
                station="rack_barbell",
                equipment="bb",
                plates_per_side_lb=[45.0, 25.0],
                confidence=0.96,
                method="barbell_plate_solver",
                logged_weight_lb=185.0,
            )
            ok_l, errs_l = re_mod.validate_load_sidecar(rr_doc)
            self.assertTrue(ok_l, errs_l)
            self.assertEqual(rr_doc["barTareLb"], 45.0)
            self.assertEqual(rr_doc["totalLb"], 185.0)
            self.assertFalse(rr_doc["mismatchFlag"])

            # plate_reader adapter seam (read-only, never modifies plate_reader.py)
            rr_cable = re_mod.from_plate_reader_result(
                "rc_test1",
                {"ok": True, "station": "cable_stack", "weightLb": 120.0, "rawLb": 119.4, "confidence": 0.97},
                logged_weight_lb=110.0,
            )
            self.assertIsNotNone(rr_cable)
            self.assertTrue(rr_cable["mismatchFlag"])
            self.assertEqual(rr_cable["mismatchDeltaLb"], 10.0)

            rc_doc = re_mod.build_clip_sidecar(
                clip_id="rc_test1",
                session_id="buddy_sess_1",
                file_name=fake_mp4.name,
                source_kind="phone_stream",
                camera="",
                station=None,
                zero_roi=True,
                pose_backend="rfdetr_m+rtmpose-x",
                duration_sec=5.0,
                ex_id="low-bar-squat",
                ex_name="Low Bar Squat",
                equipment="bb",
                detector="pose_v2:hip_y",
                confidence=0.95,
                rep_count=1.0,
                low_rep_verified=True,
            )
            ok_c, errs_c = re_mod.validate_clip_sidecar(rc_doc)
            self.assertTrue(ok_c, errs_c)

            # Persist isolated from personal clips/
            urls = engine.save_sidecars(
                "buddy_sess_1",
                "rc_test1",
                clip_doc=rc_doc,
                analytics_doc=ra_doc,
                load_doc=rr_doc,
                video_path=fake_mp4,
            )
            self.assertIn("video", urls)
            self.assertIn("clip", urls)
            self.assertIn("analytics", urls)
            self.assertIn("load", urls)
            self.assertEqual(list(clips_dir.iterdir()), [], "Personal clips/ must stay untouched")

            # Validator rejects corrupted payloads
            bad_rc = dict(rc_doc, window={**rc_doc["window"], "trimStartSec": 5.0, "trimEndSec": 2.0})
            self.assertFalse(re_mod.validate_clip_sidecar(bad_rc)[0])
            bad_ra = dict(ra_doc, barPath=[{"t": 0.1, "x": 1.5, "y": 0.5, "conf": 0.9, "source": "marker"}])
            self.assertFalse(re_mod.validate_analytics_sidecar(bad_ra)[0])
            bad_rr = dict(rr_doc, barTareLb=-5.0)
            self.assertFalse(re_mod.validate_load_sidecar(bad_rr)[0])

            # Clean artifact delete
            deleted = engine.delete_clip_artifacts("buddy_sess_1", "rc_test1")
            self.assertTrue(all(deleted.values()))

    def test_flask_rackengine_endpoints(self) -> None:
        import armory_cam_server as acs

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            svc = acs.ArmoryCamService(root_dir=root, voice_autostart=False, role="clips")
            app = acs.create_app(svc)
            client = app.test_client()

            r_h = client.get("/api/clips/rackengine/health")
            self.assertEqual(r_h.status_code, 200)
            jh = r_h.get_json()
            self.assertTrue(jh["ok"])
            self.assertEqual(jh["liveBackend"], "yolo11n-pose")
            self.assertEqual(jh["nightlyPass2Default"], "yolo11x-pose.pt")
            self.assertIn("RC", jh["schemas"])
            self.assertIn("RA", jh["schemas"])
            self.assertIn("RR", jh["schemas"])

            r_s = client.get("/api/clips/rackengine/stations")
            self.assertEqual(r_s.status_code, 200)
            self.assertEqual(r_s.get_json()["config"]["defaultCamera"], "Rack Cam")

            r_sc = client.get("/api/clips/rackengine/schemas")
            self.assertEqual(r_sc.status_code, 200)
            self.assertEqual(r_sc.get_json()["modules"]["RA"]["schema"], re_mod.ANALYTICS_SCHEMA_ID)

            # Serve persisted isolated JSON & block traversal
            store = sa.LocalDiskStore(root / "rackclip_sessions")
            store.save_file("sessions/s1/c1/clip.json", b'{"schema":"rackengine.clip.v1"}')
            r_f = client.get("/api/clips/rackengine/files/sessions/s1/c1/clip.json")
            self.assertEqual(r_f.status_code, 200)
            self.assertIn(b"rackengine.clip.v1", r_f.data)
            r_404 = client.get("/api/clips/rackengine/files/sessions/s1/c1/missing.json")
            self.assertEqual(r_404.status_code, 404)
            r_trav = client.get("/api/clips/rackengine/files/..%2Fconfig.json")
            self.assertIn(r_trav.status_code, (400, 403, 404))

            r_del = client.delete("/api/clips/rackengine/sessions/s1/c1")
            self.assertEqual(r_del.status_code, 200)
            self.assertTrue(r_del.get_json()["deleted"]["clip.json"])


if __name__ == "__main__":
    unittest.main()
