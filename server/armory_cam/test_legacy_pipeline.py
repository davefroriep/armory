"""Unit tests for Stage 1–3 Legacy Lift Archive pipeline & `/legacy-audit` API."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from flask import Flask

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import legacy_audit_ui as lau  # noqa: E402
import legacy_pipeline as lp  # noqa: E402
import legacy_takeout_pull as ltp  # noqa: E402
import legacy_takeout_watchdog as ltw  # noqa: E402


class TestLegacyPipeline(unittest.TestCase):
    def test_load_armory_library_matches_canonical_slugs(self) -> None:
        exs = lp.load_armory_library()
        ids = {e["id"] for e in exs}
        self.assertGreater(len(exs), 80)
        self.assertIn("low-bar-squat", ids)
        self.assertIn("barbell-bench-press", ids)
        self.assertIn("deadlift", ids)
        self.assertIn("smith-machine-romanian-deadlift", ids)
        self.assertIn("dumbbell-lateral-raise", ids)

    def test_home_gym_plate_solver_inventory_rules(self) -> None:
        # Valid stepped iron + bright green 2.5 + white 1.25
        ok = lp.solve_home_gym_plates([45, 25, 10, 5, 2.5, 1.25], 45, "bb", "home")
        self.assertTrue(ok["solver_valid"])
        self.assertEqual(ok["computed_total_lb"], 45 + 2 * 88.75)
        self.assertFalse(ok["needs_verify"])

        # Rejects 35 lb plate at home (Dave owns NO 35 lb plates)
        bad35 = lp.solve_home_gym_plates([45, 35], 45, "bb", "home")
        self.assertFalse(bad35["solver_valid"])
        self.assertTrue(bad35["needs_verify"])
        self.assertIn(35.0, bad35["invalid_plates_lb"])
        self.assertTrue(len(bad35["suggestions_lb"]) >= 1)

        # Commercial gym bypasses home constraint and flags needs_verify
        comm = lp.solve_home_gym_plates([45, 35], 45, "bb", "commercial")
        self.assertFalse(comm["solver_applied"])
        self.assertTrue(comm["needs_verify"])
        self.assertEqual(comm["computed_total_lb"], 205.0)

        # Dumbbells pass without barbell plate validation
        db = lp.solve_home_gym_plates([], 0, "db", "home")
        self.assertTrue(db["solver_valid"])
        self.assertFalse(db["solver_applied"])

    def test_takeout_cross_zip_sidecar_matching(self) -> None:
        jsons = {
            "Takeout/Google Photos/Photos from 2024": [
                "Takeout/Google Photos/Photos from 2024/PXL_20240101_120000123.mp4.supplemental-metadata.json",
                "Takeout/Google Photos/Photos from 2024/legacy_clip.mp4.json",
                "Takeout/Google Photos/Photos from 2024/VERY_LONG_VIDEO_FILENAME_EXAMPLE_1234567890.mp4.suppl.json",
                "Takeout/Google Photos/Photos from 2024/dup.mp4.supplemental-metadata(1).json",
            ]
        }
        self.assertTrue(
            ltp.match_sidecar_entry("Takeout/Google Photos/Photos from 2024/PXL_20240101_120000123.mp4", jsons).endswith(
                "supplemental-metadata.json"
            )
        )
        self.assertTrue(
            ltp.match_sidecar_entry("Takeout/Google Photos/Photos from 2024/legacy_clip.mp4", jsons).endswith(
                "legacy_clip.mp4.json"
            )
        )
        self.assertIsNotNone(
            ltp.match_sidecar_entry(
                "Takeout/Google Photos/Photos from 2024/VERY_LONG_VIDEO_FILENAME_EXAMPLE_1234567890.mp4",
                jsons,
            )
        )
        self.assertTrue(
            ltp.match_sidecar_entry("Takeout/Google Photos/Photos from 2024/dup(1).mp4", jsons).endswith("(1).json")
        )

    def test_motion_photo_and_vb_cover_filtering(self) -> None:
        entries = [
            {"name": "PXL_20260701_100000.mp4", "rel_path": "PXL_20260701_100000.mp4", "size": 1_500_000},
            {"name": "PXL_20260702_100000.MP.mp4", "rel_path": "PXL_20260702_100000.MP.mp4", "size": 1_200_000},
            {"name": "PXL_20260703_180422421.VB-01.COVER.mp4", "rel_path": "a.mp4", "size": 20_000_000},
            {"name": "PXL_20260703_180422421.VB-02.MAIN.mp4", "rel_path": "b.mp4", "size": 90_000_000},
            {"name": "PXL_20260727_004616229.VB-01.COVER.mp4", "rel_path": "c.mp4", "size": 25_000_000},
        ]
        mp_stems = {"pxl_20260701_100000.mp"}
        kept, skipped = ltp.filter_video_candidates(entries, mp_stems)
        kept_names = {e["name"] for e in kept}
        skipped_map = {e["name"]: e["skip_reason"] for e in skipped}

        self.assertEqual(skipped_map.get("PXL_20260701_100000.mp4"), "motion_photo_companion")
        self.assertEqual(skipped_map.get("PXL_20260702_100000.MP.mp4"), "motion_photo_mp_ext")
        self.assertEqual(skipped_map.get("PXL_20260703_180422421.VB-01.COVER.mp4"), "vb_cover_duplicate")
        self.assertIn("PXL_20260703_180422421.VB-02.MAIN.mp4", kept_names)
        # Lone VB-01.COVER without sibling MUST be kept so nothing is ever lost!
        self.assertIn("PXL_20260727_004616229.VB-01.COVER.mp4", kept_names)

    def test_timestamp_fallback_order(self) -> None:
        ts1, _, src1 = ltp.resolve_capture_timestamp(
            "PXL_20240101_120000.mp4",
            {"photoTakenTime": {"timestamp": "1700000000"}},
            "2025-01-01T00:00:00Z",
            1750000000.0,
        )
        self.assertEqual((ts1, src1), (1700000000000, "sidecar"))

        _, _, src2 = ltp.resolve_capture_timestamp(
            "PXL_20240101_120000.mp4",
            None,
            "2025-01-01T00:00:00Z",
            1750000000.0,
        )
        self.assertEqual(src2, "ffprobe")

        _, _, src3 = ltp.resolve_capture_timestamp("PXL_20240101_120000.mp4", None, None, 1750000000.0)
        self.assertEqual(src3, "filename")

        _, _, src4 = ltp.resolve_capture_timestamp("random.mp4", None, None, 1750000000.0)
        self.assertEqual(src4, "mtime")

    def test_manifest_atomic_and_flask_routes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ltp.ensure_legacy_dirs(root)
            crop = root / "crops" / "c1_plates.jpg"
            crop.write_bytes(b"\xff\xd8\xff\xd9")

            doc = ltp.load_manifest(root)
            doc["clips"]["c1"] = {
                "clip_id": "c1",
                "source": "dcim",
                "original_name": "test.mp4",
                "date": "2026-11-01",
                "captured_ms": 1793500000000,
                "duration_sec": 20.0,
                "is_lift": True,
                "ex_id": "low-bar-squat",
                "equip": "bb",
                "venue": "home",
                "estimated_total_lb": 225,
                "plates_per_side_lb": [45, 45],
                "estimated_reps": 5,
                "plate_crop_rel": "crops/c1_plates.jpg",
                "review_status": "pending",
            }
            ltp.save_manifest_atomic(doc, root)

            app = Flask(__name__)
            lau.register_legacy_routes(app, legacy_root=root)
            cli = app.test_client()

            r_page = cli.get("/legacy-audit")
            self.assertEqual(r_page.status_code, 200)
            self.assertIn(b"4-Second Lift", r_page.data)

            r_man = cli.get("/api/legacy/manifest")
            self.assertEqual(r_man.status_code, 200)
            j = r_man.get_json()
            self.assertEqual(j["summary"]["total"], 1)
            self.assertEqual(j["summary"]["pending"], 1)

            # Path traversal MUST be rejected
            r_bad = cli.get("/api/legacy/media/../../secret.txt")
            self.assertEqual(r_bad.status_code, 404)
            r_bad.close()
            r_crop = cli.get("/api/legacy/media/crops/c1_plates.jpg")
            self.assertEqual(r_crop.status_code, 200)
            r_crop.close()

            # Approve + Plate Ref
            r_rev = cli.post(
                "/api/legacy/review/c1",
                data=json.dumps({
                    "final_ex_id": "low-bar-squat",
                    "final_weight_lb": 225,
                    "final_reps": 5,
                    "review_status": "approved",
                    "is_plate_ref": True,
                }),
                content_type="application/json",
            )
            self.assertEqual(r_rev.status_code, 200)
            rj = r_rev.get_json()
            self.assertTrue(rj["ok"])
            self.assertEqual(rj["plate_refs_count"], 1)
            self.assertEqual(rj["clip"]["review_status"], "approved")

    def test_zero_byte_guard_spend_cap_and_unprocessed_bucket(self) -> None:
        self.assertTrue(lp.is_spend_cap_error(RuntimeError("429 RESOURCE_EXHAUSTED monthly spending cap")))
        self.assertTrue(lp.is_spend_cap_error("Please raise your project spend cap"))
        self.assertFalse(lp.is_spend_cap_error("503 Service Unavailable"))

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ltp.ensure_legacy_dirs(root)
            empty = root / "raw" / "dcim" / "empty.mp4"
            empty.write_bytes(b"")

            # Must short-circuit without calling client
            res1b = lp.run_stage1b_for_clip(None, {"clip_id": "e1", "raw_path": str(empty), "bytes": 0, "duration_sec": 0.0}, root)
            self.assertEqual(res1b["triage_status"], "corrupt")
            self.assertEqual(res1b["stage2_status"], "done")
            self.assertFalse(res1b["is_lift"])

            res2 = lp.run_stage2_for_clip(None, {"clip_id": "e1", "raw_path": str(empty), "bytes": 0, "duration_sec": 0.0}, [], set(), root)
            self.assertEqual(res2["triage_status"], "corrupt")
            self.assertFalse(res2["is_lift"])

            doc = ltp.load_manifest(root)
            doc["clips"]["u1"] = {"clip_id": "u1", "is_lift": None, "stage2_status": "pending", "review_status": "pending"}
            doc["clips"]["n1"] = {"clip_id": "n1", "is_lift": False, "stage2_status": "done", "review_status": "pending"}
            doc["clips"]["l1"] = {"clip_id": "l1", "is_lift": True, "stage2_status": "done", "review_status": "pending"}
            ltp.save_manifest_atomic(doc, root)

            app = Flask(__name__)
            lau.register_legacy_routes(app, legacy_root=root)
            cli = app.test_client()
            j = cli.get("/api/legacy/manifest").get_json()
            self.assertEqual(j["summary"]["unprocessed"], 1)
            self.assertEqual(j["summary"]["non_lifts"], 1)
            self.assertEqual(j["summary"]["lifts"], 1)

    def test_watchdog_stability_lock_and_usage_extraction(self) -> None:
        # 1. Stability state machine
        st0 = {"status": "waiting", "stable_ticks": 0, "seen_signature": []}
        act, st1 = ltw.evaluate_takeout_stability([], st0)
        self.assertEqual((act, st1["stable_ticks"]), ("waiting", 0))

        z1 = [{"id": "a", "name": "takeout-001.zip", "size": 1000, "modifiedTime": "2026-12-19T17:00:00Z"}]
        act, st2 = ltw.evaluate_takeout_stability(z1, st1)
        self.assertEqual((act, st2["stable_ticks"]), ("settling", 1))

        # Size changed -> resets to tick 1
        z1_grow = [{"id": "a", "name": "takeout-001.zip", "size": 2000, "modifiedTime": "2026-12-19T17:05:00Z"}]
        act, st3 = ltw.evaluate_takeout_stability(z1_grow, st2)
        self.assertEqual((act, st3["stable_ticks"]), ("settling", 1))

        # Unchanged on tick 2 -> ready!
        act, st4 = ltw.evaluate_takeout_stability(z1_grow, st3)
        self.assertEqual((act, st4["stable_ticks"]), ("ready", 2))

        # 2. Lock file acquire/release + stale PID recovery
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self.assertTrue(ltw.acquire_lock(root))
            # Write stale dead PID
            (root / ".watchdog.lock").write_text(json.dumps({"pid": 99999999}), encoding="utf-8")
            self.assertTrue(ltw.acquire_lock(root))
            ltw.release_lock(root)
            self.assertFalse((root / ".watchdog.lock").exists())

        # 3. _extract_usage on mock with and without usage_metadata
        class _UM:
            prompt_token_count = 120
            candidates_token_count = 30
            thoughts_token_count = 50
            total_token_count = 200

        class _Resp:
            usage_metadata = _UM()

        class _NoUM:
            pass

        self.assertEqual(lp._extract_usage(_Resp()), {"prompt": 120, "output": 30, "thoughts": 50, "total": 200})
        self.assertEqual(lp._extract_usage(_NoUM()), {"prompt": 0, "output": 0, "thoughts": 0, "total": 0})

    def test_list_takeout_zips_accepts_application_x_zip(self) -> None:
        import io as _io
        import urllib.parse as _up

        captured_urls: list[str] = []

        class _FakeResp(_io.BytesIO):
            def __enter__(self) -> "_FakeResp":
                return self

            def __exit__(self, *args: object) -> None:
                self.close()

        class _FakeDrive(ltp.DriveAuthClient):
            def __init__(self) -> None:
                pass

            def request(self, url: str, headers=None, timeout: int = 60):  # type: ignore[override]
                captured_urls.append(_up.unquote(url))
                if "mimeType = 'application/vnd.google-apps.folder'" in _up.unquote(url):
                    return _FakeResp(json.dumps({"files": []}).encode("utf-8"))
                return _FakeResp(json.dumps({"files": [
                    {"id": "1", "name": "takeout-001.zip", "mimeType": "application/x-zip", "size": "47000"},
                    {"id": "2", "name": "takeout_script.py", "mimeType": "text/x-python", "size": "1200"},
                ]}).encode("utf-8"))

        got = _FakeDrive().list_takeout_zips()
        self.assertEqual([z["name"] for z in got], ["takeout-001.zip"])
        self.assertTrue(any("application/x-zip" in u for u in captured_urls))
        self.assertTrue(any("application/x-zip-compressed" in u for u in captured_urls))

    def test_drive_range_backoff_and_fatal_403(self) -> None:
        import io as _io
        import urllib.error as _ue
        from unittest import mock as _mock

        class _OkResp(_io.BytesIO):
            def __enter__(self) -> "_OkResp":
                return self

            def __exit__(self, *args: object) -> None:
                self.close()

        class _FlakyDrive:
            def __init__(self, seq):
                self.seq = list(seq)

            def request(self, url, headers=None, timeout=60):
                nxt = self.seq.pop(0)
                if isinstance(nxt, Exception):
                    raise nxt
                return _OkResp(nxt)

        def _http_err(code: int, body: str) -> _ue.HTTPError:
            return _ue.HTTPError("https://example", code, "Forbidden", {}, _io.BytesIO(body.encode("utf-8")))

        # Transient rateLimitExceeded 403 retries and succeeds
        d_ok = _FlakyDrive([_http_err(403, '{"error":{"errors":[{"reason":"rateLimitExceeded"}]}}'), b"hello"])
        rf = ltp.DriveRangeFile(d_ok, "fid", 5, chunk_size=65536)  # type: ignore[arg-type]
        with _mock.patch("legacy_takeout_pull.time.sleep", return_value=None):
            self.assertEqual(rf._fetch_range(0, 4), b"hello")

        # Hard downloadQuotaExceeded 403 fails fast without retrying
        d_fatal = _FlakyDrive([_http_err(403, '{"error":{"errors":[{"reason":"downloadQuotaExceeded"}]}}'), b"never"])
        rf2 = ltp.DriveRangeFile(d_fatal, "fid", 5, chunk_size=65536)  # type: ignore[arg-type]
        with _mock.patch("legacy_takeout_pull.time.sleep", return_value=None):
            with self.assertRaises(RuntimeError) as ctx:
                rf2._fetch_range(0, 4)
        self.assertIn("downloadQuotaExceeded", str(ctx.exception))
        self.assertEqual(len(d_fatal.seq), 1)

    def test_replace_retry_and_local_multizip_extract(self) -> None:
        import zipfile as _zf
        from unittest import mock as _mock

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ltp.ensure_legacy_dirs(root)

            # 1. _replace_with_retry recovers from transient PermissionError (WinError 32)
            src = root / "a.tmp"
            dst = root / "a.mp4"
            src.write_bytes(b"ok")
            calls = {"n": 0}
            real_replace = ltp.os.replace

            def _flaky_replace(s, d):
                calls["n"] += 1
                if calls["n"] < 3:
                    raise PermissionError("WinError 32 busy")
                return real_replace(s, d)

            with _mock.patch("legacy_takeout_pull.os.replace", side_effect=_flaky_replace), _mock.patch("legacy_takeout_pull.time.sleep", return_value=None):
                ltp._replace_with_retry(src, dst)
            self.assertEqual(calls["n"], 3)
            self.assertEqual(dst.read_bytes(), b"ok")

            # 2. Local multi-ZIP extraction skips photos & matches cross-ZIP JSON sidecar
            z1 = root / "part1.zip"
            z2 = root / "part2.zip"
            with _zf.ZipFile(z1, "w") as zf1:
                zf1.writestr("Takeout/Google Photos/Photos from 2024/photo.jpg", b"not-a-video")
                zf1.writestr("Takeout/Google Photos/Photos from 2024/PXL_20240501_120000.mp4", b"fake-video-bytes-123")
            with _zf.ZipFile(z2, "w") as zf2:
                zf2.writestr(
                    "Takeout/Google Photos/Photos from 2024/PXL_20240501_120000.mp4.supplemental-metadata.json",
                    json.dumps({"photoTakenTime": {"timestamp": "1714564800"}}),
                )

            res = ltp.extract_videos_from_local_zips([z1, z2], root=root)
            self.assertEqual(res["added"], 1)
            self.assertTrue((root / "raw" / "takeout" / "PXL_20240501_120000.mp4").exists())
            self.assertFalse((root / "raw" / "takeout" / "photo.jpg").exists())
            self.assertTrue((root / "raw" / "takeout" / "PXL_20240501_120000.mp4.json").exists())
            man = ltp.load_manifest(root)
            rec = next(iter(man["clips"].values()))
            self.assertEqual(rec["timestamp_source"], "sidecar")

    def test_update_manifest_atomic_prevents_stale_clobber(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ltp.ensure_legacy_dirs(root)
            doc = ltp.load_manifest(root)
            doc["clips"]["c1"] = {
                "clip_id": "c1",
                "sha256": "aaa111",
                "stage2_status": "pending",
                "is_lift": None,
            }
            ltp.save_manifest_atomic(doc, root)

            # Process B marks c1 done with Stage 2 results via update_manifest_atomic
            def _stage2_update(d: dict) -> None:
                d["clips"]["c1"].update({
                    "stage2_status": "done",
                    "is_lift": True,
                    "ex_id": "deadlift",
                })

            ltp.update_manifest_atomic(_stage2_update, root)

            # Process A (stale snapshot) flushes a brand-new clip c2 AND tries to include stale c1
            stale_new_clips = {
                "c1": {"clip_id": "c1", "sha256": "aaa111", "stage2_status": "pending", "is_lift": None},
                "c2": {"clip_id": "c2", "sha256": "bbb222", "stage2_status": "pending", "is_lift": None},
            }
            ltp._merge_new_clips_into_manifest(root, stale_new_clips)

            reloaded = ltp.load_manifest(root)
            self.assertEqual(set(reloaded["clips"].keys()), {"c1", "c2"})
            self.assertEqual(reloaded["clips"]["c1"]["stage2_status"], "done")
            self.assertTrue(reloaded["clips"]["c1"]["is_lift"])
            self.assertEqual(reloaded["clips"]["c1"]["ex_id"], "deadlift")
            self.assertEqual(reloaded["clips"]["c2"]["stage2_status"], "pending")

    def test_make_genai_client_sets_http_timeout_ms(self) -> None:
        from unittest import mock as _mock

        captured: dict = {}

        def _fake_client(*, api_key: str, http_options=None):
            captured["api_key"] = api_key
            captured["http_options"] = http_options
            return object()

        with (
            _mock.patch("legacy_pipeline.gvt.resolve_gemini_api_key", return_value="fake-key"),
            _mock.patch("google.genai.Client", side_effect=_fake_client),
        ):
            lp._make_genai_client()

        self.assertEqual(captured["api_key"], "fake-key")
        self.assertIsNotNone(captured["http_options"])
        self.assertEqual(captured["http_options"].timeout, lp.GEMINI_HTTP_TIMEOUT_MS)
        self.assertEqual(lp.GEMINI_HTTP_TIMEOUT_MS, 240_000)

    def test_spend_cap_aborts_pool_immediately(self) -> None:
        import threading as _th
        import time as _time
        from unittest import mock as _mock

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ltp.ensure_legacy_dirs(root)
            doc = ltp.load_manifest(root)
            for i in range(20):
                cid = f"c{i:02d}"
                doc["clips"][cid] = {
                    "clip_id": cid,
                    "original_name": f"clip_{i:02d}.mp4",
                    "raw_path": str(root / "raw" / "takeout" / f"clip_{i:02d}.mp4"),
                    "captured_ms": 1700000000000 + i * 1000,
                    "stage1b_status": "done",
                    "stage1b_candidate": True,
                    "stage2_status": "pending",
                    "stage3_status": "pending",
                    "review_status": "pending",
                    "is_lift": None,
                }
            ltp.save_manifest_atomic(doc, root)

            lock = _th.Lock()
            calls = {"n": 0}

            def _fake_s2(client, clip, exercises, ex_id_set, root, *, stop_event=None, **kwargs):
                if stop_event is not None and stop_event.is_set():
                    return {"stage2_status": "pending", "aborted": True}
                with lock:
                    calls["n"] += 1
                    n = calls["n"]
                if n == 1:
                    return {
                        "stage2_status": "pending",
                        "spend_cap_hit": True,
                        "spend_cap_error": "429 monthly spending cap",
                    }
                _time.sleep(0.05)
                return {"stage2_status": "pending", "spend_cap_hit": True, "spend_cap_error": "429 monthly spending cap"}

            with (
                _mock.patch("legacy_pipeline._make_genai_client", return_value=object()),
                _mock.patch("legacy_pipeline.run_stage2_for_clip", side_effect=_fake_s2),
            ):
                res = lp.run_batch(root=root, do_stage1b=False, do_stage2=True, do_stage3=False, workers=2)

            self.assertEqual(res["status"], "SPEND_CAP_HIT")
            self.assertLess(calls["n"], 10)

    def test_smith_tare_bb_zero_tare_and_math_str(self) -> None:
        # Smith defaults to 50 lb tare (D088) in BOTH solver and format_plate_math_str
        sm = lp.solve_home_gym_plates([45], None, "smith", "home")
        self.assertTrue(sm["solver_valid"])
        self.assertEqual(sm["effective_bar_tare_lb"], 50.0)
        self.assertEqual(sm["computed_total_lb"], 140.0)
        self.assertEqual(lp.format_plate_math_str([45], None, 140.0, equip="smith"), "50 bar + 2 × [45] = 140 lb")

        # Barbell rejects 0.0 lb tare
        bad_bb = lp.solve_home_gym_plates([45], 0.0, "bb", "home")
        self.assertFalse(bad_bb["solver_valid"])
        self.assertTrue(bad_bb["needs_verify"])

    def test_short480_4fps_and_hdr_detection(self) -> None:
        from unittest import mock as _mock

        captured_cmds: list[list[str]] = []

        def _fake_run(cmd, **kwargs):
            captured_cmds.append(list(cmd))
            Path(cmd[-1]).write_bytes(b"mp4")
            return None

        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "in.mov"
            dst = Path(td) / "out.mp4"
            src.write_bytes(b"in")
            with _mock.patch("gemini_video_referee.subprocess.run", side_effect=_fake_run):
                data, fps, h = gvr_mod_ref.compress_video_for_referee(src, dst, 30.0, quality="short480_4fps") if False else lp.gvr.compress_video_for_referee(src, dst, 30.0, quality="short480_4fps")
            self.assertEqual((data, fps, h), (b"mp4", 4.0, 480))
            vf_arg = captured_cmds[0][captured_cmds[0].index("-vf") + 1]
            self.assertIn("if(gte(iw,ih),-2,480)", vf_arg)

        self.assertTrue(lp._is_hdr_color_info({"pix_fmt": "yuv420p10le", "color_transfer": "arib-std-b67"}))
        self.assertFalse(lp._is_hdr_color_info({"pix_fmt": "yuv420p", "color_transfer": "bt709"}))
        self.assertIn("tonemap=hable", lp._HDR_TONEMAP_VF)

    def test_clean_legacy_queue_and_owner_and_stage3_gating(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ltp.ensure_legacy_dirs(root)
            log_p = root / "takeout_ai_run.log"
            log_p.write_text("[Stage2 1/5 20%] dog_walk.mp4 -> NOT_A_LIFT | ETA 10s\n", encoding="utf-8")

            doc = ltp.load_manifest(root)
            doc["clips"] = {
                "raw1": {"clip_id": "raw1", "original_name": "IMG_7927.MOV", "date": "2022-01-01", "captured_ms": 1640995200000, "timestamp_source": "folder_year", "duration_sec": 35.0, "stage1b_candidate": True, "stage2_status": "pending", "review_status": "pending"},
                "dup1": {"clip_id": "dup1", "original_name": "IMG_7927~2.mp4", "date": "2022-11-12", "captured_ms": 1668211200000, "timestamp_source": "ffprobe", "duration_sec": 12.8, "stage1b_candidate": True, "stage2_status": "pending", "review_status": "pending"},
                "dvr1": {"clip_id": "dvr1", "original_name": "Rear_Delt_Fly_215238_e0180f.mp4", "date": "2026-01-01", "duration_sec": 20.0, "stage1b_candidate": True, "stage2_status": "pending", "review_status": "pending"},
                "scr1": {"clip_id": "scr1", "original_name": "screen-20241029-222146.mp4", "date": "2024-10-29", "duration_sec": 18.0, "stage1b_candidate": True, "stage2_status": "pending", "review_status": "pending"},
                "live1": {"clip_id": "live1", "original_name": "IMG_9531.MP4", "date": "2023-10-14", "duration_sec": 2.86, "stage1b_candidate": True, "stage2_status": "pending", "review_status": "pending"},
                "nl1": {"clip_id": "nl1", "original_name": "dog_walk.mp4", "date": "2024-05-01", "duration_sec": 10.0, "stage1b_candidate": True, "stage2_status": "pending", "review_status": "pending"},
                "keep1": {"clip_id": "keep1", "original_name": "PXL_20241115_193452630.mp4", "date": "2024-11-15", "duration_sec": 30.0, "stage1b_candidate": True, "stage2_status": "pending", "review_status": "pending"},
            }
            ltp.save_manifest_atomic(doc, root)

            st = lp.clean_legacy_queue(root=root, log_path=log_p)
            self.assertEqual(st["pending_before"], 7)
            self.assertEqual(st["pending_after"], 2)  # raw1 + keep1
            self.assertEqual(st["dates_backfilled"], 1)
            reloaded = ltp.load_manifest(root)
            self.assertEqual(reloaded["clips"]["raw1"]["date"], "2022-11-12")
            self.assertEqual(reloaded["clips"]["raw1"]["timestamp_source"], "edit_sibling")
            self.assertEqual(reloaded["clips"]["dup1"]["triage_status"], "duplicate")
            self.assertEqual(reloaded["clips"]["dvr1"]["triage_status"], "armory_dvr_dupe")
            self.assertEqual(reloaded["clips"]["scr1"]["triage_status"], "screen_recording")
            self.assertEqual(reloaded["clips"]["live1"]["triage_status"], "live_photo_micro")
            self.assertEqual(reloaded["clips"]["nl1"]["stage2_status"], "done")

            # Stage 2 parser forces NOT_A_LIFT when is_owner is False
            s2_non_owner = lp._parse_stage2_response_dict(
                {"is_owner": False, "is_lift": True, "ex_id": "deadlift", "equip": "bb", "venue": "commercial", "verdict": "CLEAN", "set_count": 1, "start_sec": 1.0, "end_sec": 5.0, "estimated_reps": 5, "confidence": 0.9, "reason": "coach demo", "sets": []},
                dur=10.0,
                ex_id_set={"deadlift"},
                usage={"prompt": 100, "output": 10, "thoughts": 0, "total": 110},
            )
            self.assertFalse(s2_non_owner["is_owner"])
            self.assertFalse(s2_non_owner["is_lift"])
            self.assertEqual(s2_non_owner["verdict"], "NOT_A_LIFT")

            # Stage 3 equipment gating: bw -> 0 lb free, cable -> skipped_non_plate
            bw_res = lp.run_stage3_for_clip(None, {"clip_id": "b1", "is_lift": True, "equip": "bw"}, root)
            self.assertEqual(bw_res["stage3_status"], "done")
            self.assertEqual(bw_res["estimated_total_lb"], 0.0)
            cab_res = lp.run_stage3_for_clip(None, {"clip_id": "cb1", "is_lift": True, "equip": "cable"}, root)
            self.assertEqual(cab_res["stage3_status"], "skipped_non_plate")
            self.assertTrue(cab_res["needs_verify"])

            # Isolated usage ledger + batch 50% discount
            row_rt = lp.record_legacy_usage(root, stage="stage3", model="gemini-pro-latest", clip_id="x", usage={"prompt": 1_000_000, "output": 0, "thoughts": 0, "total": 1_000_000}, batch=False)
            row_b = lp.record_legacy_usage(root, stage="stage3", model="gemini-pro-latest", clip_id="x", usage={"prompt": 1_000_000, "output": 0, "thoughts": 0, "total": 1_000_000}, batch=True)
            self.assertAlmostEqual(row_rt["est_usd"], 2.00, places=4)
            self.assertAlmostEqual(row_b["est_usd"], 1.00, places=4)
            self.assertTrue((root / "legacy_api_usage.jsonl").exists())

    def test_approve_ref_non_poisoning_and_batch_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ltp.ensure_legacy_dirs(root)
            crop = root / "crops" / "c1_plates.jpg"
            crop.write_bytes(b"\xff\xd8\xff\xd9")

            doc = ltp.load_manifest(root)
            doc["clips"]["c1"] = {
                "clip_id": "c1",
                "original_name": "test.mp4",
                "date": "2026-11-01",
                "captured_ms": 1793500000000,
                "duration_sec": 20.0,
                "is_lift": True,
                "ex_id": "low-bar-squat",
                "equip": "bb",
                "venue": "home",
                "estimated_total_lb": 275,
                "plates_per_side_lb": [45, 45, 25],
                "plate_crop_rel": "crops/c1_plates.jpg",
                "review_status": "pending",
            }
            doc["clips"]["c2"] = {
                "clip_id": "c2",
                "original_name": "nocrop.mp4",
                "date": "2026-11-02",
                "captured_ms": 1793600000000,
                "duration_sec": 20.0,
                "is_lift": True,
                "ex_id": "deadlift",
                "equip": "bb",
                "venue": "home",
                "review_status": "pending",
            }
            ltp.save_manifest_atomic(doc, root)

            app = Flask(__name__)
            lau.register_legacy_routes(app, legacy_root=root)
            cli = app.test_client()

            # Editing weight from AI 275 -> 225 MUST replace stale [45,45,25] with clean [45,45]
            r1 = cli.post(
                "/api/legacy/review/c1",
                data=json.dumps({"final_weight_lb": 225, "review_status": "approved", "is_plate_ref": True}),
                content_type="application/json",
            )
            j1 = r1.get_json()
            self.assertTrue(j1["ref_saved"])
            refs = lp.load_plate_refs(root)
            self.assertEqual(refs[0]["weight_lb"], 225.0)
            self.assertEqual(refs[0]["plates_per_side_lb"], [45.0, 45.0])
            self.assertEqual(lp.decompose_home_gym_weight(320.0, "bb"), [45.0, 45.0, 45.0, 2.5])
            self.assertEqual(lp.decompose_home_gym_weight(350.0, "bb"), [45.0, 45.0, 45.0, 10.0, 5.0, 2.5])
            self.assertEqual(lp.decompose_home_gym_weight(140.0, "smith"), [45.0])

            # Missing crop + missing raw_path returns ref_saved=False honestly
            r2 = cli.post(
                "/api/legacy/review/c2",
                data=json.dumps({"final_weight_lb": 315, "review_status": "approved", "is_plate_ref": True}),
                content_type="application/json",
            )
            self.assertFalse(r2.get_json()["ref_saved"])

            # Batch JSONL request builder & response parser round-trip
            req = lp._build_stage2_batch_request(
                doc["clips"]["c1"],
                mp4_bytes=b"fake",
                used_fps=4.0,
                used_h=480,
                dur=20.0,
                exercises=[{"id": "low-bar-squat", "name": "Low Bar Squat", "equip": "bb"}],
                media_res="low",
                thinking="medium",
            )
            self.assertEqual(req["key"], "c1")
            self.assertEqual(req["request"]["generationConfig"]["mediaResolution"], "MEDIA_RESOLUTION_LOW")
            self.assertEqual(req["request"]["generationConfig"]["thinkingConfig"]["thinkingLevel"], "MEDIUM")
            self.assertEqual(req["request"]["generationConfig"]["responseSchema"]["type"], "OBJECT")
            fake_row = {
                "key": "c1",
                "response": {
                    "candidates": [{"content": {"parts": [{"text": '{"is_owner":true,"is_lift":true}'}]}}],
                    "usageMetadata": {"promptTokenCount": 500, "candidatesTokenCount": 50, "thoughtsTokenCount": 25, "totalTokenCount": 575},
                    "modelVersion": "gemini-flash-test",
                },
            }
            txt, usage, mver = lp._extract_batch_response_text_and_usage(fake_row)
            self.assertEqual(json.loads(txt)["is_owner"], True)
            self.assertEqual(usage["total"], 575)
            self.assertEqual(mver, "gemini-flash-test")

    def test_fullres_frame_and_manual_crop_endpoint(self) -> None:
        import cv2
        import numpy as np

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ltp.ensure_legacy_dirs(root)
            vid_p = root / "raw" / "dcim" / "synth.mp4"
            vid_p.parent.mkdir(parents=True, exist_ok=True)
            fourcc = cv2.VideoWriter_fourcc(*"mp4v")
            vw = cv2.VideoWriter(str(vid_p), fourcc, 10.0, (640, 480))
            self.assertTrue(vw.isOpened())
            for i in range(20):
                frame = np.full((480, 640, 3), 40, dtype=np.uint8)
                if i == 10:
                    # High-contrast checkerboard so Laplacian sharpness selects this frame
                    for y in range(0, 480, 16):
                        for x in range(0, 640, 16):
                            if ((x // 16) + (y // 16)) % 2 == 0:
                                frame[y:y + 16, x:x + 16] = 230
                vw.write(frame)
            vw.release()

            doc = ltp.load_manifest(root)
            doc["clips"]["c1"] = {
                "clip_id": "c1",
                "original_name": "synth.mp4",
                "raw_path": str(vid_p),
                "raw_rel": "raw/dcim/synth.mp4",
                "date": "2026-11-01",
                "captured_ms": 1793500000000,
                "duration_sec": 2.0,
                "start_sec": 0.2,
                "end_sec": 1.8,
                "is_lift": True,
                "is_plate_ref": True,
                "ex_id": "bench-press",
                "equip": "bb",
                "venue": "home",
                "review_status": "pending",
            }
            ltp.save_manifest_atomic(doc, root)

            # 1. Direct full-res extractor keeps native 640x480 resolution
            frame_p = root / "crops" / "c1_frame.jpg"
            info = lp.extract_best_fullres_frame(vid_p, frame_p, start_sec=0.2, end_sec=1.8)
            self.assertTrue(info["ok"])
            self.assertEqual((info["width"], info["height"]), (640, 480))
            self.assertTrue(frame_p.exists())

            # 2. prep_fullres_frames backfills frame_rel in manifest when frame already exists
            prep = lp.prep_fullres_frames(root, workers=2, force=False)
            self.assertEqual(prep["backfilled"], 1)
            self.assertEqual(prep["todo"], 0)
            self.assertEqual(ltp.load_manifest(root)["clips"]["c1"]["frame_rel"], "crops/c1_frame.jpg")

            # 3. Flask UI + POST /api/legacy/crop/<clip_id>
            app = Flask(__name__)
            lau.register_legacy_routes(app, legacy_root=root)
            cli = app.test_client()

            html = cli.get("/legacy-audit").data.decode("utf-8")
            self.assertIn("lbStage", html)
            self.assertIn("lbSaveCrop", html)
            self.assertIn("Full Frame / Crop", html)
            self.assertNotIn("c.plate_crop_rel", html)

            r_ok = cli.post(
                "/api/legacy/crop/c1",
                data=json.dumps({"x": 0.25, "y": 0.25, "w": 0.5, "h": 0.5}),
                content_type="application/json",
            )
            self.assertEqual(r_ok.status_code, 200)
            j_ok = r_ok.get_json()
            self.assertTrue(j_ok["ok"])
            self.assertEqual((j_ok["width"], j_ok["height"]), (320, 240))
            self.assertEqual(j_ok["clip"]["manual_crop_rel"], "crops/c1_manual_crop.jpg")
            self.assertEqual(j_ok["clip"]["plate_crop_rel"], "crops/c1_manual_crop.jpg")
            self.assertTrue((root / "crops" / "c1_manual_crop.jpg").exists())
            self.assertTrue((root / "plate_refs" / "c1_ref.jpg").exists())

            # 4. Tiny out-of-bounds rect clamps to >= 32x32 px within bounds
            r_clamp = cli.post(
                "/api/legacy/crop/c1",
                data=json.dumps({"x": 0.99, "y": 0.99, "w": 0.001, "h": 0.001}),
                content_type="application/json",
            )
            self.assertEqual(r_clamp.status_code, 200)
            j_clamp = r_clamp.get_json()
            self.assertEqual((j_clamp["width"], j_clamp["height"]), (32, 32))

            # 5. Invalid clip id returns 404
            r_miss = cli.post("/api/legacy/crop/doesnotexist", data="{}", content_type="application/json")
            self.assertEqual(r_miss.status_code, 404)

    def test_independent_weight_and_reps_locks(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ltp.ensure_legacy_dirs(root)
            crops_dir = root / "crops"
            (crops_dir / "c1_plates.jpg").write_bytes(b"OLD_PLATE_SHEET")
            (crops_dir / "c1_manual_crop.jpg").write_bytes(b"MANUAL_SLEEVE_CROP")

            doc = ltp.load_manifest(root)
            doc["clips"]["c1"] = {
                "clip_id": "c1",
                "original_name": "eight_rep.mp4",
                "date": "2026-11-01",
                "captured_ms": 1793500000000,
                "duration_sec": 30.0,
                "is_lift": True,
                "ex_id": "low-bar-squat",
                "equip": "bb",
                "venue": "home",
                "estimated_total_lb": 225,
                "estimated_reps": 8,
                "final_reps": 8,
                "manual_crop_rel": "crops/c1_manual_crop.jpg",
                "plate_crop_rel": "crops/c1_plates.jpg",
                "review_status": "pending",
            }
            doc["clips"]["c2"] = {
                "clip_id": "c2",
                "original_name": "three_rep.mp4",
                "date": "2026-11-02",
                "captured_ms": 1793600000000,
                "duration_sec": 15.0,
                "is_lift": True,
                "ex_id": "barbell-bench-press",
                "equip": "bb",
                "venue": "home",
                "estimated_total_lb": 275,
                "estimated_reps": 3,
                "review_status": "pending",
            }
            doc["clips"]["legacy_ok"] = {
                "clip_id": "legacy_ok",
                "original_name": "old_approved.mp4",
                "date": "2026-10-01",
                "captured_ms": 1790800000000,
                "duration_sec": 12.0,
                "is_lift": True,
                "ex_id": "deadlift",
                "equip": "bb",
                "venue": "home",
                "estimated_total_lb": 405,
                "estimated_reps": 1,
                "review_status": "approved",
            }
            ltp.save_manifest_atomic(doc, root)

            app = Flask(__name__)
            lau.register_legacy_routes(app, legacy_root=root)
            cli = app.test_client()

            # Initial summary: legacy_ok counts as both locked; high_reps_pending == 1 (c1 only); sbd_singles_pending == 0
            s0 = cli.get("/api/legacy/manifest").get_json()["summary"]
            self.assertEqual(s0["weight_locked"], 1)
            self.assertEqual(s0["reps_locked"], 1)
            self.assertEqual(s0["needs_weight"], 2)
            self.assertEqual(s0["needs_reps"], 2)
            self.assertEqual(s0["high_reps_pending"], 1)
            self.assertEqual(s0["sbd_singles_pending"], 0)
            self.assertIn(b'data-tab="sbd_singles"', cli.get("/legacy-audit").data)

            # Weight-only lock: keeps review_status pending and does NOT clobber final_reps
            rw = cli.post(
                "/api/legacy/review/c1",
                data=json.dumps({"final_weight_lb": 245, "weight_locked": True, "is_lift": True}),
                content_type="application/json",
            )
            self.assertEqual(rw.status_code, 200)
            cw = rw.get_json()["clip"]
            self.assertTrue(cw["weight_locked"])
            self.assertEqual(cw["review_status"], "pending")
            self.assertEqual(cw["final_weight_lb"], 245.0)
            self.assertEqual(cw["final_reps"], 8)

            s1 = cli.get("/api/legacy/manifest").get_json()["summary"]
            self.assertEqual(s1["weight_locked"], 2)
            self.assertEqual(s1["needs_weight"], 1)
            self.assertEqual(s1["needs_reps"], 2)

            # Subsequent reps lock auto-promotes to approved (Golden) while preserving final_weight_lb
            rr = cli.post(
                "/api/legacy/review/c1",
                data=json.dumps({"final_reps": 9, "reps_locked": True, "is_lift": True}),
                content_type="application/json",
            )
            self.assertEqual(rr.status_code, 200)
            cr = rr.get_json()["clip"]
            self.assertTrue(cr["reps_locked"])
            self.assertEqual(cr["review_status"], "approved")
            self.assertEqual(cr["final_weight_lb"], 245.0)
            self.assertEqual(cr["final_reps"], 9.0)

            s2 = cli.get("/api/legacy/manifest").get_json()["summary"]
            self.assertEqual(s2["approved"], 2)
            self.assertEqual(s2["high_reps_pending"], 0)

            # Unlocking reps demotes back to pending while keeping weight_locked=True
            ru = cli.post(
                "/api/legacy/review/c1",
                data=json.dumps({"reps_locked": False}),
                content_type="application/json",
            )
            cu = ru.get_json()["clip"]
            self.assertFalse(cu["reps_locked"])
            self.assertTrue(cu["weight_locked"])
            self.assertEqual(cu["review_status"], "pending")

            # Approve + Ref prefers manual_crop_rel over stale plate_crop_rel
            rref = cli.post(
                "/api/legacy/review/c1",
                data=json.dumps({"review_status": "approved", "is_lift": True, "is_plate_ref": True}),
                content_type="application/json",
            )
            self.assertTrue(rref.get_json()["ref_saved"])
            self.assertEqual((root / "plate_refs" / "c1_ref.jpg").read_bytes(), b"MANUAL_SLEEVE_CROP")
            c_ref = rref.get_json()["clip"]
            self.assertTrue(c_ref["weight_locked"])
            self.assertTrue(c_ref["reps_locked"])

            # Not Me marks is_owner=False, is_lift=False, removes from lifts; Restore clears is_owner=True
            r_nm = cli.post(
                "/api/legacy/review/c2",
                data=json.dumps({"is_owner": False, "is_lift": False, "review_status": "non_lift"}),
                content_type="application/json",
            )
            self.assertEqual(r_nm.status_code, 200)
            c_nm = r_nm.get_json()["clip"]
            self.assertFalse(c_nm["is_owner"])
            self.assertFalse(c_nm["is_lift"])
            s_nm = cli.get("/api/legacy/manifest").get_json()["summary"]
            self.assertEqual(s_nm["lifts"], 2)

            r_res = cli.post(
                "/api/legacy/review/c2",
                data=json.dumps({"is_owner": True, "is_lift": True, "review_status": "pending"}),
                content_type="application/json",
            )
            self.assertEqual(r_res.status_code, 200)
            c_res = r_res.get_json()["clip"]
            self.assertTrue(c_res["is_owner"])
            self.assertTrue(c_res["is_lift"])
            s_res = cli.get("/api/legacy/manifest").get_json()["summary"]
            self.assertEqual(s_res["lifts"], 3)

    def test_crop_sleeve_from_box2d_and_ui_fallback(self) -> None:
        import cv2
        import numpy as np

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ltp.ensure_legacy_dirs(root)
            frame_p = root / "crops" / "s1_frame.jpg"
            img = np.full((1000, 1000, 3), 30, dtype=np.uint8)
            img[400:600, 500:700] = (0, 220, 0)
            cv2.imwrite(str(frame_p), img)

            # Normal box [ymin, xmin, ymax, xmax] = [400, 500, 600, 700] -> 200x200 + 22% pad each side = 288x288
            out_p = root / "crops" / "s1_sleeve.jpg"
            info = lp.crop_sleeve_from_box2d(frame_p, [400, 500, 600, 700], out_p, pad_frac=0.22)
            self.assertTrue(info["ok"])
            self.assertEqual((info["width"], info["height"]), (288, 288))
            self.assertTrue(out_p.exists())

            # Tiny edge box clamps to >= 240x240 inside bounds
            out_small = root / "crops" / "s2_sleeve.jpg"
            info_s = lp.crop_sleeve_from_box2d(frame_p, [980, 980, 990, 990], out_small, pad_frac=0.22)
            self.assertTrue(info_s["ok"])
            self.assertEqual((info_s["width"], info_s["height"]), (240, 240))

            # UI includes sleeve_crop_rel fallback display
            app = Flask(__name__)
            lau.register_legacy_routes(app, legacy_root=root)
            html = app.test_client().get("/legacy-audit").data.decode("utf-8")
            self.assertIn("sleeve_crop_rel", html)
            self.assertIn("manualCropUrl || sleeveCropUrl || frameUrl", html)
            self.assertIn("Sleeve zoom", html)

    def test_stage3_sleeve_plus_frame_and_exclude_self_refs(self) -> None:
        from unittest import mock as _mock

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ltp.ensure_legacy_dirs(root)
            frame_p = root / "crops" / "c1_frame.jpg"
            sleeve_p = root / "crops" / "c1_sleeve.jpg"
            manual_p = root / "crops" / "c1_manual.jpg"
            sheet_p = root / "crops" / "c1_plates.jpg"
            frame_p.write_bytes(b"FRAME_BYTES")
            sleeve_p.write_bytes(b"SLEEVE_BYTES")
            manual_p.write_bytes(b"MANUAL_BYTES")
            sheet_p.write_bytes(b"SHEET_BYTES")

            r1 = root / "plate_refs" / "c1_ref.jpg"
            r2 = root / "plate_refs" / "c2_ref.jpg"
            r1.write_bytes(b"REF1_BYTES")
            r2.write_bytes(b"REF2_BYTES")
            refs = [
                {"clip_id": "c1", "equip": "bb", "ex_name": "Squat", "weight_lb": 225.0, "plates_per_side_lb": [45, 45], "image_path": str(r1)},
                {"clip_id": "c2", "equip": "bb", "ex_name": "Bench", "weight_lb": 315.0, "plates_per_side_lb": [45, 45, 45], "image_path": str(r2)},
            ]
            lp.save_plate_refs(refs, root)

            # 1. Self-exclusion in pick_few_shot_refs
            picked = lp.pick_few_shot_refs(refs, equip="bb", limit=4, exclude_clip_id="c1")
            self.assertEqual([r["clip_id"] for r in picked], ["c2"])

            # 2. Priority: manual_crop_rel > sleeve_crop_rel (+ frame) > _plates.jpg fallback
            c_manual = {"clip_id": "c1", "equip": "bb", "manual_crop_rel": "crops/c1_manual.jpg", "sleeve_crop_rel": "crops/c1_sleeve.jpg", "frame_rel": "crops/c1_frame.jpg"}
            im_m = lp._resolve_stage3_images(c_manual, root)
            self.assertTrue(im_m["ok"])
            self.assertEqual(im_m["mode"], "sleeve_plus_frame")
            self.assertEqual(im_m["primary_rel"], "crops/c1_manual.jpg")
            self.assertEqual(Path(im_m["context_path"]), frame_p)

            c_sleeve = {"clip_id": "c1", "equip": "bb", "sleeve_crop_rel": "crops/c1_sleeve.jpg", "frame_rel": "crops/c1_frame.jpg"}
            im_s = lp._resolve_stage3_images(c_sleeve, root)
            self.assertTrue(im_s["ok"])
            self.assertEqual(im_s["mode"], "sleeve_plus_frame")
            self.assertEqual(im_s["primary_rel"], "crops/c1_sleeve.jpg")
            self.assertEqual(Path(im_s["context_path"]), frame_p)

            c_sheet = {"clip_id": "c1", "equip": "bb"}
            im_sh = lp._resolve_stage3_images(c_sheet, root)
            self.assertTrue(im_sh["ok"])
            self.assertEqual(im_sh["mode"], "sheet")
            self.assertEqual(im_sh["primary_rel"], "crops/c1_plates.jpg")
            self.assertIsNone(im_sh["context_path"])

            # 3. run_stage3_for_clip sends context frame + sleeve crop bytes, excludes self ref
            captured_contents = {}

            class _Resp:
                text = json.dumps({
                    "estimated_total_lb": 315,
                    "bar_tare_lb": 45,
                    "plates_per_side_lb": [45, 45, 45],
                    "per_hand_lb": None,
                    "visibility": "clear",
                    "venue_check": "home",
                    "confidence": 0.95,
                    "reason": "Three 45s per side",
                })
                model_version = "mock-pro"
                usage_metadata = None

            class _FakeClient:
                class models:
                    @staticmethod
                    def generate_content(model, contents, config):
                        captured_contents["model"] = model
                        captured_contents["contents"] = contents
                        return _Resp()

            clip = {
                "clip_id": "c1",
                "is_lift": True,
                "equip": "bb",
                "venue": "home",
                "date": "2025-12-01",
                "ex_id": "low-bar-squat",
                "sleeve_crop_rel": "crops/c1_sleeve.jpg",
                "frame_rel": "crops/c1_frame.jpg",
            }
            patch = lp.run_stage3_for_clip(_FakeClient(), clip, root, thinking="high", same_day_context="")
            self.assertEqual(patch["stage3_status"], "done")
            self.assertEqual(patch["stage3_image_mode"], "sleeve_plus_frame")
            self.assertEqual(patch["refs_used"], 1)
            self.assertEqual(patch["estimated_total_lb"], 315.0)
            self.assertEqual(patch["plate_crop_rel"], "crops/c1_sleeve.jpg")

            raw_blobs = []
            for part in captured_contents["contents"]:
                inline = getattr(part, "inline_data", None)
                if inline is not None and getattr(inline, "data", None):
                    raw_blobs.append(inline.data)
            self.assertIn(b"REF2_BYTES", raw_blobs)
            self.assertNotIn(b"REF1_BYTES", raw_blobs)
            self.assertIn(b"FRAME_BYTES", raw_blobs)
            self.assertIn(b"SLEEVE_BYTES", raw_blobs)
            self.assertNotIn(b"SHEET_BYTES", raw_blobs)

    def test_rep_arbiter_and_idempotent_clips_drive_promotion(self) -> None:
        import legacy_rep_verifier as lrv

        # 1. 2-of-3 majority lock (S2=1, CV=5, Flash5fps=1 -> locks 1)
        a1 = lrv.resolve_rep_arbiter(s2_reps=1, cv_reps=5, tb_completed_reps=1, lockout_timestamps_sec=[3.2])
        self.assertTrue(a1["locked"])
        self.assertEqual(a1["final_reps"], 1.0)
        self.assertFalse(a1["needs_verify"])

        # 2. 2-of-3 majority with CV (S2=29, CV=30, Flash5fps=30 -> locks 30)
        a2 = lrv.resolve_rep_arbiter(s2_reps=29, cv_reps=30, tb_completed_reps=30, lockout_timestamps_sec=[float(i) for i in range(30)])
        self.assertTrue(a2["locked"])
        self.assertEqual(a2["final_reps"], 30.0)

        # 3. High-rep AMRAP timestamp enumeration (S2=10 @ 1fps, CV=27, Flash5fps=22 w/ 22 timestamps -> locks 22)
        a3 = lrv.resolve_rep_arbiter(s2_reps=10, cv_reps=27, tb_completed_reps=22, lockout_timestamps_sec=[float(i) for i in range(22)])
        self.assertTrue(a3["locked"])
        self.assertEqual(a3["final_reps"], 22.0)

        # 4. True 3-way split (S2=10, CV=11, Flash5fps=9 -> quarantines instead of silently guessing!)
        a4 = lrv.resolve_rep_arbiter(s2_reps=10, cv_reps=11, tb_completed_reps=9, lockout_timestamps_sec=[float(i) for i in range(9)])
        self.assertFalse(a4["locked"])
        self.assertTrue(a4["needs_verify"])
        self.assertEqual(a4["source"], "three_way_split")

        # 5. Idempotent promotion to S:\ArmoryCam\clips + Google Drive mirror + strict quarantine of unweighed clips
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            leg_root = base / "legacy"
            clips_root = base / "clips"
            drive_parent = base / "drive_backup"
            drive_parent.mkdir(parents=True, exist_ok=True)
            drive_clips = drive_parent / "Clips"
            drive_meta = drive_parent / "Legacy_Meta"
            ltp.ensure_legacy_dirs(leg_root)

            tr_dir = leg_root / "trimmed" / "2025-08-26"
            tr_dir.mkdir(parents=True, exist_ok=True)
            mp4_ok = tr_dir / "g1.mp4"
            mp4_unweighed = tr_dir / "u1.mp4"
            mp4_ok.write_bytes(b"FAKE_GOLDEN_MP4_DATA")
            mp4_unweighed.write_bytes(b"FAKE_UNWEIGHED_MP4")

            doc = ltp.load_manifest(leg_root)
            doc["clips"]["g1"] = {
                "clip_id": "g1",
                "sha256": "abcdef123456",
                "date": "2025-08-26",
                "captured_ms": 1756222129000,
                "is_lift": True,
                "ex_id": "low-bar-squat",
                "equip": "bb",
                "venue": "home",
                "final_weight_lb": 315.0,
                "final_reps": 5.0,
                "weight_locked": True,
                "reps_locked": True,
                "review_status": "approved",
                "trimmed_rel": "trimmed/2025-08-26/g1.mp4",
                "trimmed_duration_sec": 18.4,
            }
            doc["clips"]["u1"] = {
                "clip_id": "u1",
                "sha256": "999999888888",
                "date": "2025-08-26",
                "captured_ms": 1756222500000,
                "is_lift": True,
                "ex_id": "barbell-bench-press",
                "equip": "bb",
                "venue": "home",
                "estimated_reps": 8.0,
                "reps_locked": True,
                "weight_locked": False,
                "review_status": "pending",
                "trimmed_rel": "trimmed/2025-08-26/u1.mp4",
                "trimmed_duration_sec": 22.0,
            }
            ltp.save_manifest_atomic(doc, leg_root)

            app = Flask(__name__)
            lau.register_legacy_routes(
                app,
                legacy_root=leg_root,
                clips_root=clips_root,
                drive_clips_root=drive_clips,
                drive_meta_root=drive_meta,
            )
            cli = app.test_client()

            # Speed-Tag UI & filter controls present
            page_html = cli.get("/legacy-audit").data.decode("utf-8")
            self.assertIn('data-tab="speed_days"', page_html)
            self.assertIn('id="exFilter"', page_html)
            self.assertIn('id="yearFilter"', page_html)

            # Promote endpoint copies ONLY Golden g1 (quarantines unweighed u1) + mirrors to Drive
            p1 = cli.post("/api/legacy/promote").get_json()
            self.assertTrue(p1["ok"])
            self.assertEqual(p1["approved_eligible"], 1)
            self.assertEqual(p1["promoted_new"], 1)
            self.assertEqual(p1["drive_clips_mirrored"], 1)
            self.assertTrue((drive_meta / "manifest.json").exists())

            idx_lines = (clips_root / "index.jsonl").read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(idx_lines), 1)
            row = json.loads(idx_lines[0])
            self.assertEqual(row["legacyClipId"], "g1")
            self.assertEqual(row["weightLb"], 315.0)
            self.assertEqual(row["loggedReps"], 5.0)
            self.assertTrue((drive_clips / "2025-08-26" / row["fileName"]).exists())

            # Second run is strictly idempotent (0 new rows, still 1 line in index.jsonl)
            p2 = cli.post("/api/legacy/promote").get_json()
            self.assertEqual(p2["promoted_new"], 0)
            self.assertEqual(p2["updated_existing"], 1)
            idx_lines_2 = (clips_root / "index.jsonl").read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(idx_lines_2), 1)

            # Vault API exposes structured records with unweighed u1 weightLb=None (hard quarantine!)
            vj = cli.get("/api/legacy/vault").get_json()
            self.assertTrue(vj["ok"])
            self.assertEqual(vj["count"], 2)
            by_cid = {it["clipId"]: it for it in vj["items"]}
            self.assertEqual(by_cid["g1"]["weightLb"], 315.0)
            self.assertIsNotNone(by_cid["g1"]["e1rmLb"])
            self.assertIsNone(by_cid["u1"]["weightLb"])
            self.assertIsNone(by_cid["u1"]["e1rmLb"])

            # 6. Unknown lb + Failed Rep (+Fail -> setKind='f') workflow & zero-PR-pollution guarantee
            r_unk = cli.post(
                "/api/legacy/review/u1",
                data=json.dumps({
                    "final_ex_id": "paused-bench-press",
                    "weight_unknown": True,
                    "weight_locked": True,
                    "final_reps": 7,
                    "had_failed_rep": True,
                    "reps_locked": True,
                    "review_status": "approved",
                    "is_lift": True,
                }),
                content_type="application/json",
            ).get_json()
            self.assertTrue(r_unk["ok"])
            self.assertTrue(r_unk["clip"]["weight_unknown"])
            self.assertIsNone(r_unk["clip"]["final_weight_lb"])
            self.assertTrue(r_unk["clip"]["had_failed_rep"])
            self.assertEqual(r_unk["clip"]["final_ex_id"], "paused-bench-press")

            # Promoting u1 copies video to Clips & Drive with weightLb=None and setKind='f'
            p3 = cli.post("/api/legacy/promote").get_json()
            self.assertEqual(p3["approved_eligible"], 2)
            self.assertEqual(p3["promoted_new"], 1)

            vj2 = {it["clipId"]: it for it in cli.get("/api/legacy/vault").get_json()["items"]}
            self.assertTrue(vj2["u1"]["weightUnknown"])
            self.assertIsNone(vj2["u1"]["weightLb"])
            self.assertIsNone(vj2["u1"]["e1rmLb"])
            self.assertTrue(vj2["u1"]["hadFailedRep"])
            self.assertEqual(vj2["u1"]["setKind"], "f")

            # Entering a real numeric weight later automatically clears weight_unknown
            r_fix = cli.post(
                "/api/legacy/review/u1",
                data=json.dumps({"final_weight_lb": 295.0, "weight_locked": True}),
                content_type="application/json",
            ).get_json()
            self.assertFalse(r_fix["clip"]["weight_unknown"])
            self.assertEqual(r_fix["clip"]["final_weight_lb"], 295.0)

            # UI contains all 5 requested Speed-Tag controls + inline trim controls (Raw, +4s, End Here)
            self.assertIn("const SPEED_STEPS = [0.5, 1, 1.5, 2, 2.5, 3]", page_html)
            self.assertIn('data-spd="${s}"', page_html)
            self.assertIn('data-st-act="not-me"', page_html)
            self.assertIn('data-st-act="unknown"', page_html)
            self.assertIn('data-st-act="toggle-fail"', page_html)
            self.assertIn('data-st-fld="ex_id"', page_html)
            self.assertIn('data-st-trim="toggle-raw"', page_html)
            self.assertIn('data-st-trim="plus4"', page_html)
            self.assertIn('data-st-trim="end-here"', page_html)
            self.assertIn("?b=${encodeURIComponent(c.trimmed_bytes)}", page_html)

    def test_find_settled_end_sec_extends_cut_short_failed_rep(self) -> None:
        import cv2
        import legacy_rep_verifier as lrv
        import numpy as np

        with tempfile.TemporaryDirectory() as td:
            mp4 = Path(td) / "synth_fail.mp4"
            fourcc = cv2.VideoWriter_fourcc(*"mp4v")
            vw = cv2.VideoWriter(str(mp4), fourcc, 10.0, (320, 240))
            self.assertTrue(vw.isOpened())
            try:
                # 10s video @ 10fps: bar moves actively until t=7.2s, then settles still on safeties 7.2s..10.0s
                for i in range(100):
                    t = i / 10.0
                    fr = np.zeros((240, 320, 3), dtype=np.uint8)
                    y = int(120 + (45 * np.sin(t * 5.0))) if t < 7.2 else 148
                    cv2.rectangle(fr, (90, y - 14), (230, y + 14), (230, 230, 230), -1)
                    vw.write(fr)
            finally:
                vw.release()

            # Cut short at 4.5s -> must extend past 7.2s (+~0.6s settle)
            healed = lrv.find_settled_end_sec(mp4, cur_end_sec=4.5, dur_sec=10.0)
            self.assertGreaterEqual(healed, 7.5)
            self.assertLessEqual(healed, 8.5)

            # Already settled at 8.2s -> must NOT extend
            unchanged = lrv.find_settled_end_sec(mp4, cur_end_sec=8.2, dur_sec=10.0)
            self.assertEqual(unchanged, 8.2)

    def test_rack_pull_ban_boostcamp_hints_bulk_triage_and_promote_cleanup(self) -> None:
        import legacy_rep_verifier as lrv

        # 1. rack-pull MUST be banned from library list and coerced to deadlift in Stage 2 normalization
        exs = lp.load_armory_library()
        ids = {e["id"] for e in exs}
        self.assertNotIn("rack-pull", ids)
        norm = lp._parse_stage2_response_dict(
            {
                "is_owner": True,
                "is_lift": True,
                "ex_id": "rack-pull",
                "ex_name_guess": "Rack Pull",
                "equip": "bb",
                "venue": "home",
                "verdict": "CLEAN",
                "set_count": 1,
                "start_sec": 1.0,
                "end_sec": 6.0,
                "estimated_reps": 1,
                "confidence": 0.9,
                "reason": "barbell pull",
                "sets": [],
            },
            dur=8.0,
            ex_id_set=ids,
            usage={},
        )
        self.assertEqual(norm["ex_id"], "deadlift")

        # 2. Boostcamp hints match real Boostcamp sessions across midnight & paused-squat -> low-bar-squat
        bc_sessions = lau._load_boostcamp_sessions()
        self.assertGreaterEqual(len(bc_sessions), 100)
        hint_oct27 = lau._match_boostcamp_hint(
            {"is_lift": True, "review_status": "pending", "ex_id": "deadlift", "date": "2025-10-27", "captured_ms": 1761609211000, "estimated_reps": 3},
            bc_sessions,
        )
        self.assertIsNotNone(hint_oct27)
        self.assertEqual(hint_oct27["exactWeightLb"], 365)
        self.assertEqual(hint_oct27["exactReps"], 3)

        # Multiple 1-rep weights on Oct 27 (365, 405, 455) -> sets listed, exactWeightLb stays None (no blind guess!)
        hint_oct27_single = lau._match_boostcamp_hint(
            {"is_lift": True, "review_status": "pending", "ex_id": "deadlift", "date": "2025-10-27", "captured_ms": 1761609211000, "estimated_reps": 1},
            bc_sessions,
        )
        self.assertIsNotNone(hint_oct27_single)
        self.assertIsNone(hint_oct27_single["exactWeightLb"])
        self.assertGreaterEqual(len(hint_oct27_single["sets"]), 3)

        # paused-squat on Nov 8 matches Boostcamp low-bar-squat 320x8 with suggestLowBar=True
        hint_nov8 = lau._match_boostcamp_hint(
            {"is_lift": True, "review_status": "pending", "ex_id": "paused-squat", "date": "2025-11-08", "captured_ms": 1762644278000, "estimated_reps": 8},
            bc_sessions,
        )
        self.assertIsNotNone(hint_nov8)
        self.assertEqual(hint_nov8["exactWeightLb"], 320)
        self.assertTrue(hint_nov8["suggestLowBar"])

        # 3. Bulk triage (archive_accessories, relabel_paused_squat, archive_day, restore_clips) + promote cleanup
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            root = base / "legacy"
            clips_root = base / "clips"
            ltp.ensure_legacy_dirs(root)
            mp4 = root / "trimmed" / "2024-11-29" / "a1.mp4"
            mp4.parent.mkdir(parents=True, exist_ok=True)
            mp4.write_bytes(b"MP4_GOLDEN_DATA")

            doc = ltp.load_manifest(root)
            doc["clips"] = {
                "sq_paused": {
                    "clip_id": "sq_paused", "date": "2024-11-29", "captured_ms": 1732900000000,
                    "is_lift": True, "ex_id": "paused-squat", "review_status": "pending", "estimated_reps": 5,
                },
                "acc_row": {
                    "clip_id": "acc_row", "date": "2024-11-29", "captured_ms": 1732900100000,
                    "is_lift": True, "ex_id": "dumbbell-row", "review_status": "pending", "estimated_reps": 10,
                },
                "dl_gold": {
                    "clip_id": "dl_gold", "sha256": "112233445566", "date": "2024-11-29", "captured_ms": 1732900200000,
                    "is_lift": True, "ex_id": "deadlift", "review_status": "approved",
                    "final_weight_lb": 405.0, "final_reps": 1.0, "weight_locked": True, "reps_locked": True,
                    "trimmed_rel": "trimmed/2024-11-29/a1.mp4",
                },
                "bp_pend": {
                    "clip_id": "bp_pend", "date": "2024-11-29", "captured_ms": 1732900300000,
                    "is_lift": True, "ex_id": "barbell-bench-press", "review_status": "pending", "estimated_reps": 5,
                },
            }
            ltp.save_manifest_atomic(doc, root)

            app = Flask(__name__)
            lau.register_legacy_routes(app, legacy_root=root, clips_root=clips_root)
            cli = app.test_client()

            # Promote golden dl_gold first
            p1 = cli.post("/api/legacy/promote").get_json()
            self.assertEqual(p1["promoted_new"], 1)
            self.assertEqual(len((clips_root / "index.jsonl").read_text(encoding="utf-8").strip().splitlines()), 1)

            # Archive accessories -> only acc_row archived, SBD & Golden untouched
            r_acc = cli.post("/api/legacy/bulk", json={"action": "archive_accessories"}).get_json()
            self.assertEqual(r_acc["affected"], 1)
            self.assertEqual(r_acc["clip_ids"], ["acc_row"])

            # Relabel paused squat -> sq_paused becomes low-bar-squat
            r_ps = cli.post("/api/legacy/bulk", json={"action": "relabel_paused_squat"}).get_json()
            self.assertEqual(r_ps["affected"], 1)
            self.assertEqual(r_ps["clips"][0]["final_ex_id"], "low-bar-squat")

            # Archive day 2024-11-29 -> archives pending sq_paused & bp_pend, leaves dl_gold approved!
            r_day = cli.post("/api/legacy/bulk", json={"action": "archive_day", "date": "2024-11-29"}).get_json()
            self.assertEqual(set(r_day["clip_ids"]), {"sq_paused", "bp_pend"})
            man = cli.get("/api/legacy/manifest").get_json()
            self.assertEqual(man["summary"]["approved"], 1)
            self.assertEqual(man["summary"]["archived"], 3)
            self.assertEqual(man["summary"]["pending"], 0)

            # Restore bp_pend -> returns to pending
            r_res = cli.post("/api/legacy/bulk", json={"action": "restore_clips", "clip_ids": ["bp_pend"]}).get_json()
            self.assertEqual(r_res["affected"], 1)
            self.assertEqual(cli.get("/api/legacy/manifest").get_json()["summary"]["pending"], 1)

            # Review endpoint coerces rack-pull -> deadlift
            r_rp = cli.post("/api/legacy/review/bp_pend", json={"final_ex_id": "rack-pull"}).get_json()
            self.assertEqual(r_rp["clip"]["final_ex_id"], "deadlift")

            # Un-approving/archiving dl_gold + promote removes stale index.jsonl row & file
            cli.post("/api/legacy/bulk", json={"action": "archive_clips", "clip_ids": ["dl_gold"], "include_approved": True})
            p2 = cli.post("/api/legacy/promote").get_json()
            self.assertEqual(p2["removed_unapproved"], 1)
            self.assertEqual((clips_root / "index.jsonl").read_text(encoding="utf-8").strip(), "")

            # Promote-status endpoint healthy
            ps = cli.get("/api/legacy/promote-status").get_json()
            self.assertTrue(ps["ok"])

            # Verify /api/legacy/extend/<cid> extends from raw video & returns boundary error at 0.0s
            import cv2
            import numpy as np
            raw_mp4 = root / "raw" / "dl_raw.mp4"
            raw_mp4.parent.mkdir(parents=True, exist_ok=True)
            vw = cv2.VideoWriter(str(raw_mp4), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (160, 120))
            for _ in range(120):  # 12.0s raw video
                vw.write(np.full((120, 160, 3), 80, dtype=np.uint8))
            vw.release()
            doc2 = ltp.load_manifest(root)
            doc2["clips"]["ext_dl"] = {
                "clip_id": "ext_dl", "sha256": "aabbcc112233", "date": "2025-11-15",
                "captured_ms": 1763255641000, "duration_sec": 12.0,
                "raw_path": str(raw_mp4), "is_lift": True, "ex_id": "deadlift",
                "review_status": "approved", "final_weight_lb": 475.0, "final_reps": 1.0,
                "weight_locked": True, "reps_locked": True,
                "final_start_sec": 6.0, "final_end_sec": 10.0,
            }
            ltp.save_manifest_atomic(doc2, root)

            r_ext = cli.post("/api/legacy/extend/ext_dl", json={"addBeforeSec": 5.0, "addAfterSec": 0.0})
            self.assertEqual(r_ext.status_code, 200)
            ej = r_ext.get_json()
            self.assertTrue(ej["ok"])
            self.assertLessEqual(ej["rawHeadroomBeforeSec"], 1.1)
            self.assertGreaterEqual(ej["durationSec"], 8.5)
            self.assertTrue(ej["lanUrl"].startswith("/clips/2025-11-15/Deadlift_"))

            # Extending past 0.0s clamps to 0.0s; second call at 0.0s returns 400 atBoundary
            cli.post("/api/legacy/extend/ext_dl", json={"addBeforeSec": 5.0, "addAfterSec": 0.0})
            r_edge = cli.post("/api/legacy/extend/ext_dl", json={"addBeforeSec": 5.0, "addAfterSec": 0.0})
            self.assertEqual(r_edge.status_code, 400)
            self.assertTrue(r_edge.get_json()["atBoundary"])

            # Verify -4s and Start Here buttons are present in /legacy-audit HTML
            html = cli.get("/legacy-audit").data.decode("utf-8")
            self.assertIn('data-st-trim="minus4"', html)
            self.assertIn('data-st-trim="start-here"', html)

            # Verify GPU deadlift trim refiner cleanly ignores non-deadlifts & missing files
            no_dl = lrv.refine_legacy_deadlift_trim_bounds(
                raw_mp4, ex_id="low-bar-squat", start_sec=5.0, end_sec=10.0, duration_sec=12.0
            )
            self.assertEqual(no_dl["method"], "not_deadlift")
            self.assertFalse(no_dl["refined"])


if __name__ == "__main__":
    unittest.main()
