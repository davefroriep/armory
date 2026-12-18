"""End-to-end tests for Armory Cam motion-burst detection, dual-cam auto-selection, and FFmpeg clip cutting."""

from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
import urllib.parse

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

import armory_cam_server as ac  # noqa: E402
import cardio_nodes as cn  # noqa: E402
import display_control as dc  # noqa: E402
import house_audio as ha  # noqa: E402
import nightly_motion_compactor as nmc  # noqa: E402
import room_audio as ra  # noqa: E402
import room_voice as rv  # noqa: E402
import show_director as sd  # noqa: E402


class ArmoryCamTests(unittest.TestCase):
    def test_motion_burst_clustering_and_dual_camera_collision_resolution(self) -> None:
        base = 1_763_500_000_000
        samples = [
            # Idle mirror flicker on both cameras
            {"camera": "Rack Cam", "startMs": base, "endMs": base + 2000, "energy": 0.4},
            {"camera": "Smith Cam", "startMs": base, "endMs": base + 2000, "energy": 0.5},
            # Squat set in Rack Cam (stronger) with faint mirror reflection in Smith Cam
            {"camera": "Rack Cam", "startMs": base + 10_000, "endMs": base + 12_000, "energy": 8.4},
            {"camera": "Rack Cam", "startMs": base + 12_000, "endMs": base + 14_000, "energy": 11.2},
            {"camera": "Rack Cam", "startMs": base + 14_000, "endMs": base + 16_000, "energy": 9.1},
            {"camera": "Smith Cam", "startMs": base + 10_000, "endMs": base + 12_000, "energy": 3.0},
            {"camera": "Smith Cam", "startMs": base + 12_000, "endMs": base + 14_000, "energy": 3.2},
            # Later Smith row set in Smith Cam
            {"camera": "Smith Cam", "startMs": base + 90_000, "endMs": base + 92_000, "energy": 9.5},
            {"camera": "Smith Cam", "startMs": base + 92_000, "endMs": base + 94_000, "energy": 10.4},
            {"camera": "Smith Cam", "startMs": base + 94_000, "endMs": base + 96_000, "energy": 8.8},
        ]
        bursts = ac.cluster_motion_bursts(samples, threshold=2.2)
        self.assertEqual(len(bursts), 2)
        self.assertEqual(bursts[0]["camera"], "Rack Cam")
        self.assertEqual(bursts[1]["camera"], "Smith Cam")
        self.assertEqual(bursts[0]["startMs"], base + 7000)
        self.assertEqual(bursts[0]["endMs"], base + 18000)

        picked = ac.select_camera_for_window(samples, base + 10_000, base + 16_000)
        self.assertEqual(picked, "Rack Cam")
        overridden = ac.select_camera_for_window(samples, base + 10_000, base + 16_000, preferred_camera="Smith Cam")
        self.assertEqual(overridden, "Smith Cam")

        # All enabled views compete equally on motion energy; explicit selection always wins
        extra_samples = samples + [
            {"camera": "Fly Machine Cam", "startMs": base + 10_000, "endMs": base + 14_000, "energy": 25.0},
        ]
        auto_picked = ac.select_camera_for_window(extra_samples, base + 10_000, base + 16_000)
        self.assertEqual(auto_picked, "Fly Machine Cam")
        explicit_pick = ac.select_camera_for_window(
            extra_samples,
            base + 10_000,
            base + 16_000,
            preferred_camera="Rack Cam",
        )
        self.assertEqual(explicit_pick, "Rack Cam")

    def test_select_pr_window_respects_prev_set_and_batch_boundary(self) -> None:
        base = 1_763_500_000_000
        bursts = [
            {"id": "b1", "camera": "Rack Cam", "startMs": base + 10_000, "endMs": base + 22_000},
            {"id": "b2", "camera": "Rack Cam", "startMs": base + 120_000, "endMs": base + 135_000},
        ]
        # PR tapped right after b2 with prev set ending at +60s -> picks b2
        s_ms, e_ms, cam = ac.select_pr_window(bursts, set_at_ms=base + 137_000, prev_set_at_ms=base + 60_000)
        self.assertEqual((s_ms, e_ms, cam), (base + 120_000, base + 135_000, "Rack Cam"))

        # No burst in window -> falls back cleanly
        fs, fe, fcam = ac.select_pr_window([], set_at_ms=base + 200_000, prev_set_at_ms=base + 100_000)
        self.assertEqual((fs, fe, fcam), (base + 165_000, base + 202_000, None))

    def test_crop_rotate_normalization_and_vf_builder(self) -> None:
        self.assertEqual(ac.normalize_crop([0.25, 0.25, 0.75, 0.75]), (0.25, 0.25, 0.75, 0.75))
        self.assertEqual(ac.normalize_crop([0.9, 0.9, 0.92, 0.92]), (0.85, 0.85, 1.0, 1.0))
        self.assertEqual(ac.normalize_rotate(90), 90)
        self.assertEqual(ac.normalize_rotate(45), 0)
        self.assertIsNone(ac.build_ffmpeg_vf((0.0, 0.0, 1.0, 1.0), 0))
        vf = ac.build_ffmpeg_vf((0.25, 0.25, 0.75, 0.75), 90)
        self.assertIsNotNone(vf)
        self.assertIn("transpose=1", vf)
        self.assertIn("crop=", vf)

    def test_flask_api_synthetic_clip_crop_and_http_206_byte_range(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_cam_test_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp)
            app = ac.create_app(svc)
            client = app.test_client()

            # 1. Verify /api/ping + /api/config round-trip with crop & rotate
            ping = client.get("/api/ping").get_json()
            self.assertEqual(ping["service"], "armory-cam")
            self.assertEqual(ping["cameras"], ["Rack Cam", "Smith Cam"])
            self.assertEqual(ping["retentionDays"], 14)
            self.assertFalse(ping["recording"])

            dash_html = client.get("/").get_data(as_text=True)
            self.assertIn("+ Mask Mirror (Red)", dash_html)
            self.assertIn("data-addexcl", dash_html)
            self.assertIn("maskModal", dash_html)
            self.assertIn("mmSaveBtn", dash_html)
            self.assertIn("quad-dot", dash_html)
            self.assertIn("Saved!", dash_html)

            cfg_res = client.post(
                "/api/config",
                json={
                    "retentionDays": 21,
                    "cameras": [
                        {
                            "name": "Rack Cam",
                            "slug": "rack_cam",
                            "rtspUrl": "",
                            "enabled": True,
                            "motionThreshold": 2.0,
                            "roi": [0.3, 0.3, 0.7, 0.7],
                            "exclusions": [[0.55, 0.1, 0.9, 0.6]],
                            "crop": [0.25, 0.25, 0.75, 0.75],
                            "rotate": 0,
                            "defish": False,
                        },
                        {"name": "Smith Cam", "slug": "smith_cam", "rtspUrl": "", "enabled": True, "motionThreshold": 2.0},
                    ],
                },
            )
            self.assertEqual(cfg_res.status_code, 200)
            saved_cfg = json.loads((tmp / "config.json").read_text(encoding="utf-8"))
            self.assertEqual(saved_cfg["retentionDays"], 21)
            self.assertEqual(client.get("/api/ping").get_json()["retentionDays"], 21)
            self.assertEqual(saved_cfg["cameras"][0]["crop"], [0.25, 0.25, 0.75, 0.75])
            self.assertEqual(saved_cfg["cameras"][0]["roi"], [0.3, 0.3, 0.7, 0.7])
            self.assertEqual(
                saved_cfg["cameras"][0]["exclusions"],
                [[[0.55, 0.1], [0.9, 0.1], [0.9, 0.6], [0.55, 0.6]]],
            )

            skew_quad = [[0.4, 0.1], [0.7, 0.2], [0.65, 0.8], [0.35, 0.7]]
            skew_res = client.post(
                "/api/config",
                json={
                    "cameras": [
                        {"name": "Rack Cam", "slug": "rack_cam", "exclusions": [skew_quad]},
                        {"name": "Smith Cam", "slug": "smith_cam"},
                    ]
                },
            )
            self.assertEqual(skew_res.status_code, 200)
            saved_skew = json.loads((tmp / "config.json").read_text(encoding="utf-8"))
            self.assertEqual(saved_skew["cameras"][0]["exclusions"], [skew_quad])
            got_cfg = client.get("/api/config").get_json()
            self.assertEqual(got_cfg["cameras"][0]["exclusions"], [skew_quad])

            # 2. Start session and synthesize real 2s MPEG-TS segments in Rack Cam ring
            self.assertEqual(client.post("/api/session/start", json={"sessionId": "sess-1", "name": "Lower 1"}).status_code, 200)

            ff = shutil.which("ffmpeg") or svc.ffmpeg
            base_dt = datetime(2026, 11, 18, 17, 50, 0)
            base_ms = int(base_dt.timestamp() * 1000)
            rack_tape = svc.tapes_root / "sess-1" / "rack_cam"
            rack_tape.mkdir(parents=True, exist_ok=True)
            motion_lines = []

            for i in range(4):
                seg_dt = datetime.fromtimestamp((base_ms + i * 2000) / 1000.0)
                seg_name = f"seg_{seg_dt.strftime('%Y%m%d_%H%M%S')}.ts"
                seg_path = rack_tape / seg_name
                color = "blue" if i in (1, 2) else "black"
                subprocess.run(
                    [
                        ff, "-y", "-hide_banner", "-loglevel", "error",
                        "-f", "lavfi", "-i", f"color=c={color}:s=320x240:r=20:d=2",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-f", "mpegts", str(seg_path),
                    ],
                    check=True,
                )
                motion_lines.append(
                    json.dumps(
                        {
                            "camera": "Rack Cam",
                            "slug": "rack_cam",
                            "file": seg_name,
                            "startMs": base_ms + i * 2000,
                            "endMs": base_ms + (i + 1) * 2000,
                            "energy": 9.5 if i in (1, 2) else 0.3,
                        }
                    )
                )
            (svc.tapes_root / "sess-1" / "motion.jsonl").write_text("\n".join(motion_lines) + "\n", encoding="utf-8")

            # 3. Cut a 4s clip and stream it via HTTP 206 Partial Content
            clip_res = client.post(
                "/api/clip",
                json={
                    "sessionId": "sess-1",
                    "exId": "low-bar-squat",
                    "exName": "Low-Bar Squat",
                    "setId": "s1",
                    "startMs": base_ms + 2000,
                    "endMs": base_ms + 6000,
                },
            )
            self.assertEqual(clip_res.status_code, 200)
            clip_data = clip_res.get_json()
            self.assertTrue(clip_data["ok"])
            self.assertEqual(clip_data["camera"], "Rack Cam")
            self.assertTrue(clip_data["lanUrl"].startswith("/clips/"))
            self.assertGreater(clip_data["bytes"], 1000)
            self.assertTrue(clip_data["thumb"].startswith("data:image/jpeg;base64,"))

            # Verify 50% crop on 320x240 input yielded exact 160x120 FastStart MP4 with zero B-frames (fast scrub)
            out_file = svc.clips_root / clip_data["lanUrl"].removeprefix("/clips/")
            probe_out = subprocess.check_output(
                [
                    svc.ffprobe, "-v", "error", "-select_streams", "v:0",
                    "-show_entries", "stream=width,height,has_b_frames",
                    "-of", "csv=p=0:s=x", str(out_file),
                ],
                text=True,
            ).strip()
            self.assertEqual(probe_out, "160x120x0")

            status = client.get("/api/status").get_json()
            self.assertEqual(status["service"], "armory-cam")
            self.assertEqual(len(status["cameras"]), 2)

            r206 = client.get(clip_data["lanUrl"], headers={"Range": "bytes=0-1023"})
            self.assertEqual(r206.status_code, 206)
            self.assertEqual(len(r206.data), 1024)
            self.assertEqual(r206.headers["Accept-Ranges"], "bytes")
            self.assertTrue(r206.headers["Content-Range"].startswith(f"bytes 0-1023/{clip_data['bytes']}"))

            # 4. Path traversal check
            self.assertIn(client.get("/clips/../../config.json").status_code, (403, 404))

            # 5. Pause/Resume/Stop
            self.assertEqual(client.post("/api/session/pause", json={"sessionId": "sess-1"}).status_code, 200)
            self.assertTrue(client.get("/api/ping").get_json()["paused"])
            self.assertEqual(client.post("/api/session/resume", json={"sessionId": "sess-1"}).status_code, 200)
            self.assertFalse(client.get("/api/ping").get_json()["paused"])
            self.assertEqual(client.post("/api/session/stop", json={"sessionId": "sess-1", "discard": False}).status_code, 200)
            self.assertFalse(client.get("/api/ping").get_json()["recording"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_wallboard_relay_html_state_config_and_adb_lifecycle(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_wb_test_"))
        cmds: list[list[str]] = []
        dev_state = {"state": "device"}

        def fake_runner(cmd: list[str], timeout: float) -> tuple[int, str, str]:
            cmds.append(cmd[1:])
            args = cmd[1:]
            if args[:1] == ["connect"]:
                return 0, f"connected to {args[1]}", ""
            if args[:1] == ["devices"]:
                return 0, f"List of devices attached\n192.168.1.99:5555\t{dev_state['state']}\n", ""
            if args[-2:] == ["getprop", "ro.product.model"]:
                return 0, "AFTR\n", ""
            return 0, "Status: ok\n", ""

        try:
            adb = ac.FireTvAdbController(adb_bin="adb.exe", runner=fake_runner, settle_sec=0.0)
            svc = ac.ArmoryCamService(root_dir=tmp, adb_controller=adb)
            app = ac.create_app(svc)
            client = app.test_client()

            # 1. GET /wallboard extracts live WALLBOARD_HTML with dual-mount base-path helpers
            wb_page = client.get("/wallboard")
            self.assertEqual(wb_page.status_code, 200)
            html = wb_page.get_data(as_text=True)
            self.assertIn("Armory Fit · Gym Wallboard", html)
            self.assertIn("wbUrl('/state')", html)
            self.assertIn("wbUrl('/events')", html)

            # 2. GET /wallboard/state returns valid standby JSON before workout starts
            st0 = client.get("/wallboard/state").get_json()
            self.assertEqual(st0["mode"], "standby")
            self.assertEqual(st0["standby"]["weekLabel"], "")
            self.assertFalse(st0["standby"]["scheduleSynced"])
            self.assertEqual(st0["standby"]["todayItems"], [])

            # 3. POST /api/config persists wallboard settings without clobbering cameras
            cfg_res = client.post(
                "/api/config",
                json={
                    "wallboard": {
                        "fireTvHost": "192.168.1.99",
                        "adbPort": 5555,
                        "displayClient": "silk",
                        "wallboardUrl": "http://192.168.1.152:8766/wallboard",
                        "wakeOnStart": True,
                        "sleepOnStop": True,
                        "idleSleepSec": 600,
                    }
                },
            )
            self.assertEqual(cfg_res.status_code, 200)
            saved_cfg = json.loads((tmp / "config.json").read_text(encoding="utf-8"))
            self.assertEqual(len(saved_cfg["cameras"]), 2)
            self.assertEqual(saved_cfg["wallboard"]["fireTvHost"], "192.168.1.99")

            # 4. ADB probe handles authorized, unauthorized, and offline states
            probe_ok = client.post("/api/wallboard/adb/test", json={}).get_json()
            self.assertTrue(probe_ok["ok"])
            self.assertEqual(probe_ok["state"], "ready")
            self.assertEqual(probe_ok["model"], "AFTR")

            dev_state["state"] = "unauthorized"
            probe_unauth = client.post("/api/wallboard/adb/test", json={}).get_json()
            self.assertFalse(probe_unauth["ok"])
            self.assertEqual(probe_unauth["state"], "unauthorized")
            self.assertIn("Always allow", probe_unauth["message"])

            dev_state["state"] = "offline"
            probe_off = client.post("/api/wallboard/adb/test", json={}).get_json()
            self.assertFalse(probe_off["ok"])
            self.assertEqual(probe_off["state"], "offline")

            # 5. Active state push wakes TV with KEYCODE_WAKEUP, disables screensaver, and opens Silk
            dev_state["state"] = "device"
            cmds.clear()
            snap_lift = {
                "ts": 1_763_500_000_000,
                "mode": "lift",
                "lift": {"title": "Upper 1", "started": True, "paused": False, "setsDone": 1, "setsTotal": 10},
            }
            self.assertEqual(
                client.post(
                    "/api/wallboard/state",
                    json={"state": snap_lift, "workoutActive": True, "sourceUrl": "http://192.168.1.50:8765"},
                ).status_code,
                200,
            )
            import time as _time
            for _ in range(40):
                if adb.tv_awake_requested:
                    break
                _time.sleep(0.02)
            self.assertTrue(adb.tv_awake_requested)
            flat = [" ".join(c) for c in cmds]
            self.assertTrue(any("KEYCODE_WAKEUP" in x for x in flat))
            self.assertTrue(any("screensaver_enabled 0" in x for x in flat))
            self.assertTrue(any("com.amazon.cloud9/.BrowserActivity" in x for x in flat))
            self.assertEqual(client.get("/wallboard/state").get_json()["lift"]["title"], "Upper 1")

            # 6. Delayed sleep schedules timer, and active push cancels it; immediate sleep executes KEYCODE_SLEEP
            slp_sched = client.post(
                "/api/wallboard/sleep",
                json={"reason": "workout_finished", "delaySec": 30},
            ).get_json()
            self.assertEqual(slp_sched["scheduledDelaySec"], 30)
            self.assertIsNotNone(adb.pending_sleep_at_ms)

            self.assertEqual(
                client.post("/api/wallboard/state", json={"state": snap_lift, "workoutActive": True}).status_code,
                200,
            )
            self.assertIsNone(adb.pending_sleep_at_ms)

            cmds.clear()
            slp_now = client.post(
                "/api/wallboard/sleep",
                json={"reason": "manual", "delaySec": 0, "sync": True},
            ).get_json()
            self.assertTrue(slp_now["adb"]["ok"])
            flat2 = [" ".join(c) for c in cmds]
            self.assertFalse(any("sleep_timeout 1200000" in x for x in flat2))
            self.assertTrue(any("sleep_timeout 0" in x for x in flat2))
            self.assertTrue(any("dumpsys deviceidle disable" in x for x in flat2))
            self.assertTrue(any("KEYCODE_SLEEP" in x for x in flat2))
            self.assertFalse(adb.tv_awake_requested)

            # 7. Idle watchdog triggers KEYCODE_SLEEP after idleSleepSec elapses
            adb.tv_awake_requested = True
            cmds.clear()
            now_ms = int(_time.time() * 1000)
            res_idle = adb.check_timers(
                svc.wallboard_cfg,
                last_active_push_ms=now_ms - 700_000,
                workout_active=True,
                now_ms=now_ms,
            )
            self.assertIsNotNone(res_idle)
            self.assertTrue(any("KEYCODE_SLEEP" in " ".join(c) for c in cmds))
            self.assertFalse(adb.tv_awake_requested)
            self.assertEqual(adb.last_wake_ms, 0)

            # 8. Regression: stale earlier workout must NOT sleep a fresh wake/open_gym after 2s
            cmds.clear()
            svc.wallboard.update_state({"mode": "lift", "title": "Old Workout"}, workout_active=True)
            with svc.wallboard.cond:
                svc.wallboard.last_active_push_ms = now_ms - 700_000
            svc.voice.set_wallboard_active(True)
            wake_open = svc._wake_wallboard_sync(force=True)
            self.assertTrue(wake_open["ok"])
            self.assertTrue(adb.tv_awake_requested)
            self.assertFalse(svc.wallboard.workout_active)
            self.assertEqual(svc.wallboard.mode, "standby")
            self.assertEqual(svc.wallboard.last_active_push_ms, 0)
            self.assertFalse(svc.voice.wallboard_active)
            # Even if workout_active were True with stale push, check_timers respects fresh last_wake_ms
            adb.last_wake_ms = now_ms
            res_after_wake = adb.check_timers(
                svc.wallboard_cfg,
                last_active_push_ms=now_ms - 700_000,
                workout_active=True,
                now_ms=now_ms + 2_000,
            )
            self.assertIsNone(res_after_wake)
            self.assertTrue(adb.tv_awake_requested)

            # 9. Regression: explicit "close the gym" (display_off) stays asleep across phone heartbeats until
            # explicit "open the gym" (force=True) or workout finish (workoutActive=False)
            cmds.clear()
            slp_close = svc._sleep_wallboard_sync()
            self.assertTrue(slp_close["ok"])
            self.assertFalse(adb.tv_awake_requested)
            self.assertTrue(adb.manual_sleep_active)
            cmds.clear()
            self.assertEqual(
                client.post(
                    "/api/wallboard/state",
                    json={"state": snap_lift, "workoutActive": True},
                ).status_code,
                200,
            )
            _time.sleep(0.08)
            self.assertFalse(adb.tv_awake_requested)
            self.assertFalse(any("KEYCODE_WAKEUP" in " ".join(c) for c in cmds))
            # Non-forced /api/wallboard/wake is also suppressed while manual_sleep_active is latched
            wk_sup = client.post(
                "/api/wallboard/wake",
                json={"state": snap_lift, "force": False, "sync": True},
            ).get_json()
            self.assertTrue(wk_sup["adb"]["skipped"])
            self.assertFalse(adb.tv_awake_requested)
            # Explicit open_gym clears the latch and wakes immediately
            wk_open2 = svc._wake_wallboard_sync(force=True)
            self.assertTrue(wk_open2["ok"])
            self.assertTrue(adb.tv_awake_requested)
            self.assertFalse(adb.manual_sleep_active)
            # Re-latch close_gym, then finish workout (workoutActive=False) -> latch clears and next workout wakes
            svc._sleep_wallboard_sync()
            self.assertTrue(adb.manual_sleep_active)
            self.assertEqual(
                client.post("/api/wallboard/state", json={"state": {"mode": "standby"}, "workoutActive": False}).status_code,
                200,
            )
            self.assertFalse(adb.manual_sleep_active)
            cmds.clear()
            self.assertEqual(
                client.post("/api/wallboard/state", json={"state": snap_lift, "workoutActive": True}).status_code,
                200,
            )
            for _ in range(40):
                if adb.tv_awake_requested:
                    break
                _time.sleep(0.02)
            self.assertTrue(adb.tv_awake_requested)
            self.assertTrue(any("KEYCODE_WAKEUP" in " ".join(c) for c in cmds))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_find_segments_fills_restart_gap_from_ring_and_motion_tape(self) -> None:
        from datetime import datetime as _dt

        tmp = Path(tempfile.mkdtemp(prefix="armory_gap_test_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp)
            # Existing workout session dir has segments up to 14:01:00, then server restarted (active_session_id=None)
            sess_dir = tmp / "tapes" / "sess_gap" / "rack_cam"
            sess_dir.mkdir(parents=True, exist_ok=True)
            (sess_dir / "seg_20261126_140058.ts").write_bytes(b"old1")
            (sess_dir / "seg_20261126_140100.ts").write_bytes(b"old2")
            # 24/7 motion tape captured 14:02:50..14:02:58 during the restart gap
            motion_dir = tmp / "tapes" / "motion_2026-11-26" / "rack_cam"
            motion_dir.mkdir(parents=True, exist_ok=True)
            for sec in (50, 52, 54, 56, 58):
                (motion_dir / f"seg_20261126_1402{sec:02d}.ts").write_bytes(b"mot")
            # Live ring buffer holds the newest segment at 14:03:00
            ring_dir = tmp / "ring" / "rack_cam"
            ring_dir.mkdir(parents=True, exist_ok=True)
            ring_p = ring_dir / "seg_20261126_140300.ts"
            ring_p.write_bytes(b"ring")
            t_start = int(_dt(2026, 11, 26, 14, 2, 50).timestamp() * 1000)
            t_ring = int(_dt(2026, 11, 26, 14, 3, 0).timestamp() * 1000)
            t_end = int(_dt(2026, 11, 26, 14, 3, 2).timestamp() * 1000)
            with svc.lock:
                svc.active_session_id = None
                svc.ring_segments["rack_cam"].append(
                    ac.SegmentInfo(
                        path=ring_p,
                        start_ms=t_ring,
                        end_ms=t_ring + 2000,
                        energy=1.5,
                        camera="Rack Cam",
                    )
                )

            segs = svc.find_segments("Rack Cam", "sess_gap", t_start, t_end, source_filter="all")
            names = [s.path.name for s in segs]
            self.assertIn("seg_20261126_140250.ts", names)
            self.assertIn("seg_20261126_140258.ts", names)
            self.assertIn("seg_20261126_140300.ts", names)
            # Strict workout-only source_filter must NOT bleed motion/ring segments
            strict_segs = svc.find_segments("Rack Cam", "sess_gap", t_start, t_end, source_filter="workout")
            self.assertEqual(strict_segs, [])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_find_segments_filters_cached_session_list_and_gap_fills(self) -> None:
        from datetime import datetime as _dt, timedelta as _td

        tmp = Path(tempfile.mkdtemp(prefix="armory_segcache_test_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp, voice_autostart=False, drive_backup_dir="")
            sess_dir = tmp / "tapes" / "sess_cache" / "smith_cam"
            sess_dir.mkdir(parents=True, exist_ok=True)
            base_dt = _dt(2026, 12, 11, 16, 30, 0)
            for i in range(20):
                dt_i = base_dt + _td(seconds=i * 2)
                (sess_dir / f"seg_{dt_i.strftime('%Y%m%d_%H%M%S')}.ts").write_bytes(b"seg")

            with svc.lock:
                svc.active_session_id = None

            # Warm _seg_list_cache just like /api/tape/timeline does
            all_segs = svc._list_camera_segments("Smith Cam", "sess_cache", source_filter="all")
            self.assertEqual(len(all_segs), 20)

            # Query a 6-second window near the end -> MUST return only the overlapping segments, never all 20
            win_start = int((base_dt + _td(seconds=32)).timestamp() * 1000)
            win_end = int((base_dt + _td(seconds=38)).timestamp() * 1000)
            sub_segs = svc.find_segments("Smith Cam", "sess_cache", win_start, win_end, source_filter="all")
            self.assertGreaterEqual(len(sub_segs), 3)
            self.assertLess(len(sub_segs), 8)
            self.assertGreaterEqual(sub_segs[0].start_ms, win_start - 4000)
            self.assertLessEqual(sub_segs[-1].start_ms, win_end + 4000)

            # Gap-fill from motion tape must still fire on cache hit when window falls outside workout segments
            mot_dir = tmp / "tapes" / "motion_2026-12-11" / "smith_cam"
            mot_dir.mkdir(parents=True, exist_ok=True)
            for sec in (50, 52, 54):
                dt_m = _dt(2026, 12, 11, 16, 31, sec)
                (mot_dir / f"seg_{dt_m.strftime('%Y%m%d_%H%M%S')}.ts").write_bytes(b"mot")
            gap_s = int(_dt(2026, 12, 11, 16, 31, 50).timestamp() * 1000)
            gap_e = int(_dt(2026, 12, 11, 16, 31, 54).timestamp() * 1000)
            gap_segs = svc.find_segments("Smith Cam", "sess_cache", gap_s, gap_e, source_filter="all")
            gap_names = [s.path.name for s in gap_segs]
            self.assertIn("seg_20261211_163150.ts", gap_names)
            self.assertIn("seg_20261211_163154.ts", gap_names)
        finally:
            svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_api_clip_returns_504_on_encode_timeout_not_404(self) -> None:
        from datetime import datetime as _dt

        tmp = Path(tempfile.mkdtemp(prefix="armory_clip_timeout_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp, voice_autostart=False, drive_backup_dir="")
            sess_dir = tmp / "tapes" / "sess_to" / "smith_cam"
            sess_dir.mkdir(parents=True, exist_ok=True)
            t0 = _dt(2026, 12, 11, 16, 31, 48)
            for off in (0, 2, 4):
                dt_s = _dt(2026, 12, 11, 16, 31, 48 + off)
                (sess_dir / f"seg_{dt_s.strftime('%Y%m%d_%H%M%S')}.ts").write_bytes(b"ts")
            s_ms = int(t0.timestamp() * 1000)
            e_ms = s_ms + 6000

            def fake_encode(*args, **kwargs):
                svc._set_cut_error("encode_timeout", "Clip encode timed out after 120s", 504)
                return False

            svc._encode_segments_mp4 = fake_encode  # type: ignore[method-assign]
            app = ac.create_app(svc)
            client = app.test_client()
            res = client.post(
                "/api/clip",
                json={
                    "sessionId": "sess_to",
                    "exName": "Smith Machine Row",
                    "camera": "Smith Cam",
                    "startMs": s_ms,
                    "endMs": e_ms,
                    "includeAudio": False,
                },
            )
            self.assertEqual(res.status_code, 504)
            body = res.get_json()
            self.assertFalse(body["ok"])
            self.assertEqual(body["errorCode"], "encode_timeout")
            self.assertIn("timed out", body["error"].lower())
        finally:
            svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_detect_smart_sets_does_not_cache_empty_on_encode_failure(self) -> None:
        from datetime import datetime as _dt

        tmp = Path(tempfile.mkdtemp(prefix="armory_smart_nocache_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp, voice_autostart=False, drive_backup_dir="")
            sess_dir = tmp / "tapes" / "sess_sc" / "smith_cam"
            sess_dir.mkdir(parents=True, exist_ok=True)
            base_dt = _dt(2026, 12, 11, 16, 31, 40)
            samples = []
            for i in range(6):
                t_i = int(base_dt.timestamp() * 1000) + i * 2000
                fn = f"seg_20261211_1631{40 + i * 2:02d}.ts"
                (sess_dir / fn).write_bytes(b"ts")
                samples.append({"camera": "Smith Cam", "startMs": t_i, "endMs": t_i + 2000, "energy": 20.0, "file": fn})
            (tmp / "tapes" / "sess_sc" / "motion.jsonl").write_text(
                "\n".join(json.dumps(s) for s in samples) + "\n", encoding="utf-8"
            )
            svc._encode_smart_scan_clip = lambda *a, **kw: False  # type: ignore[method-assign]
            svc.detect_smart_sets(
                "sess_sc",
                camera="Smith Cam",
                equip="smith",
                ex_name="Smith Machine Row",
                around_ms=samples[2]["startMs"],
                window_start_ms=samples[0]["startMs"],
                window_end_ms=samples[-1]["endMs"],
            )
            cache_path = tmp / "tapes" / "sess_sc" / "smart_sets_v5.json"
            self.assertFalse(cache_path.exists())
        finally:
            svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_wallboard_armory_kiosk_client_and_wol_recovery(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_wb_wol_test_"))
        cmds: list[list[str]] = []
        wol_calls: list[str] = []
        connect_attempts = {"n": 0}

        def fake_runner(cmd: list[str], timeout: float) -> tuple[int, str, str]:
            args = cmd[1:]
            cmds.append(args)
            if args[:1] == ["connect"]:
                connect_attempts["n"] += 1
                return 0, f"connected to {args[1]}", ""
            if args[:1] == ["devices"]:
                # First attempt is offline; after WoL fires, second attempt succeeds
                st = "offline" if connect_attempts["n"] < 2 else "device"
                return 0, f"List of devices attached\n192.168.1.204:5555\t{st}\n", ""
            return 0, "Status: ok\n", ""

        def fake_wol(mac_str: str) -> list[str]:
            wol_calls.append(mac_str)
            return ["08:97:98:1f:4c:2b"]

        try:
            adb = ac.FireTvAdbController(
                adb_bin="adb.exe",
                runner=fake_runner,
                settle_sec=0.0,
                wol_sender=fake_wol,
                wol_wait_sec=0.0,
                wol_retries=2,
            )
            svc = ac.ArmoryCamService(root_dir=tmp, adb_controller=adb)
            app = ac.create_app(svc)
            client = app.test_client()

            cfg_res = client.post(
                "/api/config",
                json={
                    "wallboard": {
                        "fireTvHost": "192.168.1.204",
                        "fireTvMac": "08:97:98:1f:4c:2b, 08:97:98:22:59:6b",
                        "adbPort": 5555,
                        "displayClient": "armory",
                        "wallboardUrl": "http://192.168.1.152:8766/wallboard",
                    }
                },
            )
            self.assertEqual(cfg_res.status_code, 200)
            saved = json.loads((tmp / "config.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["wallboard"]["displayClient"], "armory")
            self.assertEqual(saved["wallboard"]["fireTvMac"], "08:97:98:1f:4c:2b, 08:97:98:22:59:6b")

            res = adb.wake_and_launch(svc.wallboard_cfg, "http://192.168.1.152:8766/wallboard", force=True)
            self.assertTrue(res["ok"])
            self.assertEqual(res["state"], "awake")
            self.assertEqual(wol_calls, ["08:97:98:1f:4c:2b, 08:97:98:22:59:6b"])
            flat = [" ".join(c) for c in cmds]
            self.assertTrue(any("com.froriep.armorywallboard/.WallboardActivity" in x for x in flat))
            self.assertTrue(any("wifi_sleep_policy 2" in x for x in flat))
            self.assertEqual(adb.status_dict(svc.wallboard_cfg)["fireTvMac"], "08:97:98:1f:4c:2b, 08:97:98:22:59:6b")
            self.assertEqual(ac.send_wol_magic_packet("invalid-mac"), [])

            # Standby schedule push (workoutActive=False) must NOT wake ADB and must persist across restarts
            cmds.clear()
            standby_payload = {
                "ts": int(time.time() * 1000),
                "mode": "standby",
                "standby": {
                    "dateLabel": "Friday, Nov 20",
                    "timeLabel": "10:00 PM",
                    "weekLabel": "Wk 1 · Step 4/24",
                    "todayItems": [
                        {
                            "title": "Lower 2",
                            "equipmentLabel": "Strength",
                            "carried": False,
                            "preview": "Deadlift (3) · Bulgarian Split Squat (3)",
                        }
                    ],
                },
            }
            sb_res = client.post(
                "/api/wallboard/state",
                json={"state": standby_payload, "workoutActive": False, "sourceUrl": ""},
            )
            self.assertEqual(sb_res.status_code, 200)
            self.assertEqual(cmds, [])
            self.assertTrue((tmp / "wallboard_standby.json").is_file())

            restarted_relay = ac.WallboardRelay(tmp)
            st_restarted = json.loads(restarted_relay.current_state_json())
            self.assertTrue(st_restarted["standby"]["scheduleSynced"])
            self.assertEqual(st_restarted["standby"]["weekLabel"], "Wk 1 · Step 4/24")
            self.assertEqual(st_restarted["standby"]["todayItems"][0]["title"], "Lower 2")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_per_camera_30s_burst_filtering_and_tape_timeline_frame_endpoints(self) -> None:
        base = 1_763_500_000_000
        # 1. Build synthetic 2s samples with an 11s Rack blip (skipped at 30s+) and a 34s Rack set
        # while Smith Cam has louder overlapping buddy motion (preserved when camera="Rack Cam").
        samples = []
        # 11s Rack blip (5 x 2s = 10s raw, +5s = 15s < 30s)
        for i in range(5):
            samples.append({"camera": "Rack Cam", "slug": "rack_cam", "startMs": base + i * 2000, "endMs": base + (i + 1) * 2000, "energy": 8.0})
        # 34s Rack set (17 x 2s = 34s raw, +5s = 39s >= 30s) at +60s..+94s
        for i in range(17):
            s0 = base + 60_000 + i * 2000
            samples.append({"camera": "Rack Cam", "slug": "rack_cam", "startMs": s0, "endMs": s0 + 2000, "energy": 6.5})
            samples.append({"camera": "Smith Cam", "slug": "smith_cam", "startMs": s0, "endMs": s0 + 2000, "energy": 14.0})

        rack_30 = ac.cluster_motion_bursts(samples, threshold=2.2, min_dur_ms=30_000, camera="Rack Cam")
        self.assertEqual(len(rack_30), 1)
        self.assertEqual(rack_30[0]["camera"], "Rack Cam")
        self.assertGreaterEqual(rack_30[0]["durationSec"], 30)

        # 2. HTTP /api/bursts?camera=Rack%20Cam&minDurSec=30 + /api/tape/timeline + /api/tape/frame
        tmp = Path(tempfile.mkdtemp(prefix="armory_tape_test_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp)
            app = ac.create_app(svc)
            client = app.test_client()
            client.post("/api/config", json={
                "cameras": [
                    {"name": "Rack Cam", "slug": "rack_cam", "rtspUrl": "", "enabled": True, "crop": [0.25, 0.25, 0.75, 0.75]},
                    {"name": "Smith Cam", "slug": "smith_cam", "rtspUrl": "", "enabled": True},
                ]
            })
            client.post("/api/session/start", json={"sessionId": "sess-tape", "name": "Buddy Lift"})

            ff = shutil.which("ffmpeg") or svc.ffmpeg
            t0_dt = datetime(2026, 11, 18, 20, 10, 0)
            t0_ms = int(t0_dt.timestamp() * 1000)
            rack_dir = svc.tapes_root / "sess-tape" / "rack_cam"
            rack_dir.mkdir(parents=True, exist_ok=True)
            m_lines = []

            # 22 x 2s segments = 44s on Rack Cam: first 5 idle/short blip, then pause, then 14-seg (28s+pad=33s) set
            for i in range(22):
                seg_dt = datetime.fromtimestamp((t0_ms + i * 2000) / 1000.0)
                seg_name = f"seg_{seg_dt.strftime('%Y%m%d_%H%M%S')}.ts"
                seg_path = rack_dir / seg_name
                if i in (0, 7, 15, 21):
                    subprocess.run(
                        [
                            ff, "-y", "-hide_banner", "-loglevel", "error",
                            "-f", "lavfi", "-i", "color=c=green:s=320x240:r=20:d=2",
                            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-f", "mpegts", str(seg_path),
                        ],
                        check=True,
                    )
                else:
                    shutil.copy2(rack_dir / f"seg_{datetime.fromtimestamp(t0_ms / 1000.0).strftime('%Y%m%d_%H%M%S')}.ts", seg_path)
                # 8..20 (13*2=26s raw + 5s pad = 31s) is 30s+; 1..4 (4*2=8s) is blip
                e = 9.0 if (1 <= i <= 4 or 8 <= i <= 20) else 0.4
                m_lines.append(json.dumps({
                    "camera": "Rack Cam",
                    "slug": "rack_cam",
                    "file": seg_name,
                    "startMs": t0_ms + i * 2000,
                    "endMs": t0_ms + (i + 1) * 2000,
                    "energy": e,
                }))
                m_lines.append(json.dumps({
                    "camera": "Smith Cam",
                    "slug": "smith_cam",
                    "file": seg_name,
                    "startMs": t0_ms + i * 2000,
                    "endMs": t0_ms + (i + 1) * 2000,
                    "energy": 18.0 if 8 <= i <= 20 else 0.3,
                }))
            (svc.tapes_root / "sess-tape" / "motion.jsonl").write_text("\n".join(m_lines) + "\n", encoding="utf-8")

            b_res = client.get(f"/api/bursts?sessionId=sess-tape&camera=Rack%20Cam&minDurSec=30&aroundMs={t0_ms + 42000}")
            self.assertEqual(b_res.status_code, 200)
            bursts = b_res.get_json()["bursts"]
            self.assertEqual(len(bursts), 1)
            self.assertEqual(bursts[0]["camera"], "Rack Cam")
            self.assertGreaterEqual(bursts[0]["durationSec"], 30)
            self.assertTrue(bursts[0]["thumb"].startswith("data:image/jpeg;base64,"))

            tl_res = client.get("/api/tape/timeline?sessionId=sess-tape&camera=Rack%20Cam&buckets=20")
            self.assertEqual(tl_res.status_code, 200)
            tl = tl_res.get_json()
            self.assertEqual(tl["segmentCount"], 22)
            self.assertEqual(tl["minMs"], t0_ms)
            self.assertEqual(len(tl["activity"]), 20)
            self.assertEqual(len(tl["bursts30"]), 1)

            fr_res = client.get(f"/api/tape/frame?sessionId=sess-tape&camera=Rack%20Cam&tsMs={t0_ms + 30500}&w=480")
            self.assertEqual(fr_res.status_code, 200)
            self.assertTrue(fr_res.data.startswith(b"\xff\xd8"))

            # Batch /api/tape/pack builds and reuses daily SQLite raw960 cache under thumbs/*.db (zero loose .jpg dirs)
            import base64 as _b64
            pack_res = client.get(
                f"/api/tape/pack?sessionId=sess-tape&camera=Rack%20Cam&startMs={t0_ms}&endMs={t0_ms + 44000}&count=8"
            )
            self.assertEqual(pack_res.status_code, 200)
            pack = pack_res.get_json()
            self.assertTrue(pack["ok"])
            self.assertEqual(pack["camera"], "Rack Cam")
            self.assertEqual(len(pack["frames"]), 8)
            for item in pack["frames"]:
                self.assertGreaterEqual(item["tsMs"], t0_ms)
                raw_jpg = _b64.b64decode(item["jpg"])
                self.assertTrue(raw_jpg.startswith(b"\xff\xd8"))

            self.assertGreaterEqual(svc.thumb_store.stats()["dbFiles"], 1)
            self.assertEqual(list(svc.thumbs_root.rglob("*.jpg")), [])
            self.assertFalse((svc.thumbs_root / "rack_cam").exists())
            ck_before = svc._crop_cache_key(svc._find_camera("Rack Cam"))

            # Updating crop renders cleanly from existing SQLite raw960 (never serves stale RAM thumbs)
            client.post("/api/config", json={
                "cameras": [
                    {"name": "Rack Cam", "slug": "rack_cam", "rtspUrl": "", "enabled": True, "crop": [0.1, 0.1, 0.9, 0.9]},
                    {"name": "Smith Cam", "slug": "smith_cam", "rtspUrl": "", "enabled": True},
                ]
            })
            pack_res2 = client.get(f"/api/tape/pack?sessionId=sess-tape&camera=Rack%20Cam&count=4")
            self.assertEqual(pack_res2.status_code, 200)
            self.assertEqual(len(pack_res2.get_json()["frames"]), 4)
            ck_after = svc._crop_cache_key(svc._find_camera("Rack Cam"))
            self.assertNotEqual(ck_before, ck_after)
            self.assertTrue(any(k.startswith(f"rack_cam/{ck_after}/") for k in svc._thumb_mem))

            # /api/clip/auto-pr respects explicit camera override even when another camera has stronger motion
            pr_res = client.post(
                "/api/clip/auto-pr",
                json={
                    "sessionId": "sess-tape",
                    "exName": "Squat",
                    "setAtMs": t0_ms + 42_000,
                    "camera": "Rack Cam",
                },
            )
            self.assertEqual(pr_res.status_code, 200)
            self.assertEqual(pr_res.get_json()["camera"], "Rack Cam")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_exclusion_zones_mask_mirror_motion(self) -> None:
        import cv2
        import numpy as np

        f0 = np.zeros((180, 320, 3), dtype=np.uint8)
        f_mirror = f0.copy()
        # Simulate bright flickering reflection only inside right-half mirror [0.65..0.95, 0.1..0.9]
        f_mirror[18:162, 208:304] = 245

        unmasked = ac.compute_motion_energy_from_frames([f0, f_mirror])
        masked = ac.compute_motion_energy_from_frames(
            [f0, f_mirror],
            exclusions=[(0.6, 0.05, 1.0, 0.95)],
        )
        self.assertGreater(unmasked, 5.0)
        self.assertLess(masked, 0.5)

        # Lifter moving on left side still scores high when mirror is masked
        f_lift = f_mirror.copy()
        f_lift[30:150, 30:120] = 230
        with_lifter = ac.compute_motion_energy_from_frames(
            [f0, f_lift],
            exclusions=[(0.6, 0.05, 1.0, 0.95)],
        )
        self.assertGreater(with_lifter, 5.0)

        # Angled / skewed 4-dot quad mask rejects mirror motion while preserving pocket pixels inside bounding box
        skew_quad = ((0.49, 0.07), (0.76, 0.07), (0.96, 0.93), (0.69, 0.93))
        f_skew_mirror = f0.copy()
        mirror_pts = np.array([[int(x * 320), int(y * 180)] for x, y in [(0.52, 0.12), (0.73, 0.12), (0.92, 0.88), (0.72, 0.88)]], dtype=np.int32)
        cv2.fillPoly(f_skew_mirror, [mirror_pts], (245, 245, 245))

        self.assertGreater(ac.compute_motion_energy_from_frames([f0, f_skew_mirror]), 5.0)
        self.assertLess(ac.compute_motion_energy_from_frames([f0, f_skew_mirror], exclusions=[skew_quad]), 0.5)

        # Lifter motion in lower-left pocket of skew_quad's bounding box [0.49..0.59, 0.60..0.92]
        # (outside skew_quad, inside axis-aligned rect [0.49, 0.07, 0.96, 0.93])
        f_pocket = f_skew_mirror.copy()
        f_pocket[108:166, 157:189] = 240
        pocket_with_quad = ac.compute_motion_energy_from_frames([f0, f_pocket], exclusions=[skew_quad])
        pocket_with_rect = ac.compute_motion_energy_from_frames(
            [f0, f_pocket], exclusions=[(0.49, 0.07, 0.96, 0.93)]
        )
        self.assertGreater(pocket_with_quad, 3.0)
        self.assertLess(pocket_with_rect, 0.5)

        # Degenerate collinear / zero-area quads rejected and MAX_EXCLUSIONS respected
        many = [
            [[0.0, 0.0], [0.5, 0.0], [0.5, 0.0], [0.0, 0.0]],  # collapsed area=0
            [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2], [0.1, 0.2]],
        ] * 8
        normed = ac.normalize_exclusions(many)
        self.assertEqual(len(normed), ac.MAX_EXCLUSIONS)

        # Hi-res snapshot endpoint returns valid JPEG when ring segments exist
        tmp = Path(tempfile.mkdtemp(prefix="armory_snap_test_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp)
            app = ac.create_app(svc)
            client = app.test_client()
            ff = shutil.which("ffmpeg") or svc.ffmpeg
            seg_dir = svc.ring_root / "rack_cam"
            seg_dir.mkdir(parents=True, exist_ok=True)
            seg_path = seg_dir / "seg_20261119_120000.ts"
            subprocess.run(
                [
                    ff, "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi", "-i", "color=c=red:s=320x240:r=20:d=1",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-f", "mpegts", str(seg_path),
                ],
                check=True,
            )
            svc.ring_segments["rack_cam"] = [
                ac.SegmentInfo(path=seg_path, start_ms=1_763_500_000_000, end_ms=1_763_500_001_000, energy=1.0, camera="Rack Cam")
            ]
            snap = client.get("/api/snapshot?camera=Rack%20Cam&raw=1&hires=1")
            self.assertEqual(snap.status_code, 200)
            self.assertEqual(snap.mimetype, "image/jpeg")
            self.assertTrue(snap.data.startswith(b"\xff\xd8"))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_drive_backup_mirror_and_backfill(self) -> None:
        from unittest import mock

        tmp = Path(tempfile.mkdtemp(prefix="armory_cam_drive_"))
        try:
            root = tmp / "camroot"
            drive_dir = tmp / "drive_clips"
            svc = ac.ArmoryCamService(root_dir=root, drive_backup_dir=drive_dir)
            app = ac.create_app(svc)
            client = app.test_client()

            cfg = client.get("/api/config").get_json()
            self.assertEqual(cfg["driveBackupDir"], str(drive_dir))

            t0_ms = int(datetime(2026, 11, 18, 20, 0, 0).timestamp() * 1000)
            rack_dir = svc.tapes_root / "sess-drv" / "rack_cam"
            rack_dir.mkdir(parents=True, exist_ok=True)
            seg_path = rack_dir / f"seg_{datetime.fromtimestamp(t0_ms / 1000.0).strftime('%Y%m%d_%H%M%S')}.ts"
            subprocess.run(
                [
                    svc.ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi", "-i", "color=c=blue:s=320x240:r=20:d=4",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-f", "mpegts", str(seg_path),
                ],
                check=True,
            )
            svc.ring_segments["rack_cam"] = [
                ac.SegmentInfo(path=seg_path, start_ms=t0_ms, end_ms=t0_ms + 4000, energy=12.0, camera="Rack Cam")
            ]

            with mock.patch.object(ac, "read_google_drive_file_id", return_value="1AbCdEfGhIjKlMnOpQrStUvWxYz"):
                res = client.post(
                    "/api/clip",
                    json={"sessionId": "sess-drv", "exName": "Bench", "startMs": t0_ms, "endMs": t0_ms + 3000, "camera": "Rack Cam"},
                )
                self.assertEqual(res.status_code, 200)
                body = res.get_json()
                day_str = datetime.fromtimestamp(t0_ms / 1000.0).strftime("%Y-%m-%d")
                mirrored = drive_dir / day_str / body["fileName"]
                import time as _time
                deadline = _time.monotonic() + 5.0
                while not mirrored.is_file() and _time.monotonic() < deadline:
                    _time.sleep(0.05)
                self.assertTrue(mirrored.is_file())

                # Simulate an existing older clip mirrored only after backfill ran
                pre_dir = svc.clips_root / "2026-11-17"
                pre_dir.mkdir(parents=True, exist_ok=True)
                pre_clip = pre_dir / "Squat_180000_aaaaaa.mp4"
                pre_clip.write_bytes(b"fake-mp4-data")
                copied = svc.backfill_drive_clips()
                self.assertEqual(copied, 1)
                self.assertTrue((drive_dir / "2026-11-17" / "Squat_180000_aaaaaa.mp4").is_file())

                clips_list = client.get("/api/clips?limit=200").get_json()["clips"]
                self.assertEqual(clips_list[0]["driveFileId"], "1AbCdEfGhIjKlMnOpQrStUvWxYz")
                self.assertEqual(clips_list[0]["driveUrl"], "https://drive.google.com/file/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/view")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_delete_clip_cleans_local_drive_and_calibration_milestones(self) -> None:
        from unittest import mock

        tmp = Path(tempfile.mkdtemp(prefix="armory_cam_del_"))
        try:
            root = tmp / "camroot"
            drive_dir = tmp / "drive_clips"
            svc = ac.ArmoryCamService(root_dir=root, drive_backup_dir=drive_dir, ntfy_topic="TestTopic")
            app = ac.create_app(svc)
            client = app.test_client()

            day = "2026-11-19"
            (svc.clips_root / day).mkdir(parents=True, exist_ok=True)
            (drive_dir / day).mkdir(parents=True, exist_ok=True)
            entries = []
            for idx in range(5):
                fname = f"Squat_{idx}_abc12{idx}.mp4"
                (svc.clips_root / day / fname).write_bytes(b"mp4-bytes")
                (drive_dir / day / fname).write_bytes(b"mp4-bytes")
                entries.append(json.dumps({"fileName": fname, "lanUrl": f"/clips/{day}/{fname}", "camera": "Rack Cam", "durationSec": 20, "bytes": 9}))
            svc.clips_index_path.write_text("\n".join(entries) + "\n", encoding="utf-8")

            # Legacy 5/15/50 milestone ntfy alerts were retired (kept no-op for API compat)
            with mock.patch.object(ac, "send_ntfy_alert", return_value=True) as m_ntfy:
                crossed = svc.check_calibration_milestones()
                self.assertEqual(crossed, [])
                self.assertEqual(m_ntfy.call_count, 0)

                (svc.clips_root / day / "Bench_6_xyz999.mp4").write_bytes(b"mp4-bytes")
                self.assertEqual(svc.check_calibration_milestones(), [])

            st = client.get("/api/status").get_json()
            self.assertEqual(st["calibration"]["clipCount"], 6)
            self.assertEqual(st["calibration"]["nextMilestone"], 15)

            # Deleting clip removes local MP4, Google Drive MP4, and index.jsonl row
            del_res = client.post(
                "/api/clip/delete",
                json={"lanUrl": f"http://192.168.1.152:8766/clips/{day}/Squat_0_abc120.mp4", "fileName": "Squat_0_abc120.mp4"},
            )
            self.assertEqual(del_res.status_code, 200)
            body = del_res.get_json()
            self.assertTrue(body["ok"])
            self.assertTrue(body["localDeleted"])
            self.assertTrue(body["driveDeleted"])
            self.assertFalse((svc.clips_root / day / "Squat_0_abc120.mp4").exists())
            self.assertFalse((drive_dir / day / "Squat_0_abc120.mp4").exists())
            remaining_names = [c["fileName"] for c in client.get("/api/clips").get_json()["clips"]]
            self.assertNotIn("Squat_0_abc120.mp4", remaining_names)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_alternate_angle_preview_endpoints_caching_isolation_and_pruning(self) -> None:
        from unittest import mock

        tmp = Path(tempfile.mkdtemp(prefix="armory_cam_prev_"))
        try:
            root = tmp / "camroot"
            drive_dir = tmp / "drive_clips"
            svc = ac.ArmoryCamService(root_dir=root, drive_backup_dir=drive_dir, ntfy_topic="TestTopic")
            app = ac.create_app(svc)
            client = app.test_client()

            t0_ms = int(datetime(2026, 11, 19, 10, 0, 0).timestamp() * 1000)
            for slug, color in (("rack_cam", "blue"), ("smith_cam", "green")):
                cam_dir = svc.tapes_root / "sess-alt" / slug
                cam_dir.mkdir(parents=True, exist_ok=True)
                for i in range(3):
                    seg_dt = datetime.fromtimestamp((t0_ms + i * 2000) / 1000.0)
                    seg_name = f"seg_{seg_dt.strftime('%Y%m%d_%H%M%S')}.ts"
                    seg_path = cam_dir / seg_name
                    subprocess.run(
                        [
                            svc.ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                            "-f", "lavfi", "-i", f"color=c={color}:s=320x240:r=20:d=2",
                            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-f", "mpegts", str(seg_path),
                        ],
                        check=True,
                    )

            ang_res = client.get(f"/api/tape/angles?sessionId=sess-alt&startMs={t0_ms}&endMs={t0_ms + 5000}")
            self.assertEqual(ang_res.status_code, 200)
            ang_data = ang_res.get_json()
            self.assertEqual(ang_data["retentionDays"], 14)
            self.assertEqual(ang_data["cameras"], ["Rack Cam", "Smith Cam"])

            # Non-overlapping timestamp & non-existent session report empty cameras
            miss_win = client.get(f"/api/tape/angles?sessionId=sess-alt&startMs={t0_ms + 120_000}&endMs={t0_ms + 130_000}").get_json()
            self.assertEqual(miss_win["cameras"], [])
            miss_sess = client.get(f"/api/tape/angles?sessionId=expired-sess&startMs={t0_ms}&endMs={t0_ms + 5000}").get_json()
            self.assertEqual(miss_sess["cameras"], [])

            with mock.patch.object(ac, "send_ntfy_alert", return_value=True) as m_ntfy:
                p1 = client.post(
                    "/api/tape/preview",
                    json={"sessionId": "sess-alt", "startMs": t0_ms, "endMs": t0_ms + 4000, "camera": "Smith Cam"},
                )
                self.assertEqual(p1.status_code, 200)
                d1 = p1.get_json()
                self.assertTrue(d1["ok"])
                self.assertTrue(d1["ephemeral"])
                self.assertFalse(d1["cached"])
                self.assertTrue(d1["lanUrl"].startswith("/previews/"))
                self.assertEqual(d1["camera"], "Smith Cam")
                self.assertGreater(d1["bytes"], 1000)

                # Byte-range 206 streaming + path traversal block on /previews/
                r206 = client.get(d1["lanUrl"], headers={"Range": "bytes=0-511"})
                self.assertEqual(r206.status_code, 206)
                self.assertEqual(len(r206.data), 512)
                self.assertEqual(r206.headers["Accept-Ranges"], "bytes")
                self.assertIn(client.get("/previews/../../config.json").status_code, (403, 404))

                # Zero side effects: no permanent clip, no Drive file, no index row, no calibration bump, no ntfy
                self.assertEqual(list(svc.clips_root.glob("*/*.mp4")), [])
                self.assertFalse(drive_dir.exists() and any(drive_dir.rglob("*")))
                self.assertFalse(svc.clips_index_path.exists() and bool(svc.clips_index_path.read_text(encoding="utf-8").strip()))
                self.assertEqual(svc.calibration_status()["clipCount"], 0)
                self.assertEqual(m_ntfy.call_count, 0)

                # Second call hits cached file
                p2 = client.post(
                    "/api/tape/preview",
                    json={"sessionId": "sess-alt", "startMs": t0_ms, "endMs": t0_ms + 4000, "camera": "Smith Cam"},
                )
                self.assertEqual(p2.status_code, 200)
                d2 = p2.get_json()
                self.assertTrue(d2["cached"])
                self.assertEqual(d2["fileName"], d1["fileName"])

                # Updating crop creates a fresh preview key
                client.post(
                    "/api/config",
                    json={"cameras": [{"name": "Smith Cam", "slug": "smith_cam", "crop": [0.1, 0.1, 0.9, 0.9]}]},
                )
                p3 = client.post(
                    "/api/tape/preview",
                    json={"sessionId": "sess-alt", "startMs": t0_ms, "endMs": t0_ms + 4000, "camera": "Smith Cam"},
                )
                self.assertEqual(p3.status_code, 200)
                d3 = p3.get_json()
                self.assertFalse(d3["cached"])
                self.assertNotEqual(d3["fileName"], d1["fileName"])

            # Unknown camera returns 404 (must not fall back to Rack Cam)
            ghost = client.post(
                "/api/tape/preview",
                json={"sessionId": "sess-alt", "startMs": t0_ms, "endMs": t0_ms + 4000, "camera": "Ghost Cam"},
            )
            self.assertEqual(ghost.status_code, 404)

            # Old ephemeral previews (>24h) are pruned while fresh ones remain
            old_path = svc.previews_root / d1["fileName"]
            fresh_path = svc.previews_root / d3["fileName"]
            stale_ts = time.time() - 25 * 3600
            os.utime(old_path, (stale_ts, stale_ts))
            svc._prune_storage(time.time())
            self.assertFalse(old_path.exists())
            self.assertTrue(fresh_path.exists())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_virtual_views_shared_capture_independent_motion_and_coach_angles(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_cam_virt_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp)
            app = ac.create_app(svc)
            client = app.test_client()

            dash_html = client.get("/").get_data(as_text=True)
            self.assertIn("data-addview", dash_html)
            self.assertIn("sourceSlug", dash_html)

            res = client.post(
                "/api/config",
                json={
                    "cameras": [
                        {
                            "name": "Rack Cam",
                            "slug": "rack_cam",
                            "rtspUrl": "",
                            "enabled": True,
                            "motionThreshold": 2.0,
                            "crop": [0.0, 0.0, 1.0, 1.0],
                            "defish": False,
                        },
                        {
                            "name": "Smith Cam",
                            "slug": "smith_cam",
                            "rtspUrl": "",
                            "enabled": True,
                            "motionThreshold": 2.0,
                        },
                        {
                            "name": "Fly Machine Cam",
                            "slug": "fly_machine_cam",
                            "sourceSlug": "rack_cam",
                            "rtspUrl": "rtsp://should-be-cleared",
                            "enabled": True,
                            "motionThreshold": 2.0,
                            "crop": [0.0, 0.0, 0.45, 1.0],
                            "defish": False,
                        },
                        {
                            "name": "Smith Wide",
                            "slug": "smith_wide",
                            "sourceSlug": "rack_cam",
                            "enabled": True,
                            "motionThreshold": 2.0,
                            "crop": [0.55, 0.0, 1.0, 1.0],
                            "defish": False,
                        },
                    ]
                },
            )
            self.assertEqual(res.status_code, 200)
            saved_cfg = json.loads((tmp / "config.json").read_text(encoding="utf-8"))
            fly_cfg = next(c for c in saved_cfg["cameras"] if c["slug"] == "fly_machine_cam")
            self.assertEqual(fly_cfg["sourceSlug"], "rack_cam")
            self.assertEqual(fly_cfg["rtspUrl"], "")
            self.assertNotIn("primary", fly_cfg)

            self.assertEqual(
                [c.slug for c in svc._physical_cameras()],
                ["rack_cam", "smith_cam"],
            )
            self.assertFalse(svc._is_virtual(svc._find_camera("Rack Cam")))
            self.assertTrue(svc._is_virtual(svc._find_camera("Fly Machine Cam")))
            self.assertEqual(svc._source_slug_for(svc._find_camera("Fly Machine Cam")), "rack_cam")

            self.assertEqual(client.post("/api/session/start", json={"sessionId": "sess-virt", "name": "Virt Lift"}).status_code, 200)

            # Create 3 x 2s segments in ring/rack_cam only: seg 0 & 2 quiet, seg 1 & 2 have motion strictly in left 45%
            t0_dt = datetime(2026, 11, 19, 14, 0, 0)
            t0_ms = int(t0_dt.timestamp() * 1000)
            ring_rack = svc.ring_root / "rack_cam"
            ring_rack.mkdir(parents=True, exist_ok=True)
            for i in range(3):
                seg_dt = datetime.fromtimestamp((t0_ms + i * 2000) / 1000.0)
                seg_path = ring_rack / f"seg_{seg_dt.strftime('%Y%m%d_%H%M%S')}.ts"
                vf_src = (
                    "color=c=black:s=320x240:r=20:d=2,drawbox=x=10:y=10:w=120:h=220:color=white@1.0:t=fill:enable='gte(n,2)'"
                    if i in (1, 2)
                    else "color=c=black:s=320x240:r=20:d=2"
                )
                subprocess.run(
                    [
                        svc.ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                        "-f", "lavfi", "-i", vf_src,
                        "-c:v", "libx264", "-g", "10", "-bf", "0", "-pix_fmt", "yuv420p", "-f", "mpegts", str(seg_path),
                    ],
                    check=True,
                )
                old_m = time.time() - 5.0
                os.utime(seg_path, (old_m, old_m))

            rack_phys = svc._find_camera("Rack Cam")
            svc._ingest_closed_segments(rack_phys, time.time())

            self.assertGreater(svc.latest_energy["fly_machine_cam"], 8.0)
            self.assertEqual(svc.latest_energy["smith_wide"], 0.0)
            self.assertTrue((svc.tapes_root / "sess-virt" / "rack_cam").is_dir())
            self.assertFalse((svc.tapes_root / "sess-virt" / "fly_machine_cam").exists())
            self.assertFalse((svc.tapes_root / "sess-virt" / "smith_wide").exists())

            # All enabled cameras participate equally (no primary/secondary suppression)
            auto_bursts = client.get("/api/bursts?sessionId=sess-virt").get_json()["bursts"]
            self.assertTrue(auto_bursts)
            self.assertIn(auto_bursts[0]["camera"], ("Rack Cam", "Fly Machine Cam"))
            fly_bursts = client.get("/api/bursts?sessionId=sess-virt&camera=Fly%20Machine%20Cam").get_json()["bursts"]
            self.assertEqual(len(fly_bursts), 1)
            self.assertEqual(fly_bursts[0]["camera"], "Fly Machine Cam")

            # Coach View tape angles include virtual views sharing Rack Cam tape
            ang_data = client.get(f"/api/tape/angles?sessionId=sess-virt&startMs={t0_ms}&endMs={t0_ms + 5000}").get_json()
            self.assertEqual(ang_data["cameras"], ["Rack Cam", "Fly Machine Cam", "Smith Wide"])

            # Cutting explicit clip on Fly Machine Cam uses virtual view's own [0,0,0.45,1] crop -> 144x240
            clip_res = client.post(
                "/api/clip",
                json={
                    "sessionId": "sess-virt",
                    "exName": "Chest Fly Machine",
                    "startMs": t0_ms + 2000,
                    "endMs": t0_ms + 5500,
                    "camera": "Fly Machine Cam",
                },
            )
            self.assertEqual(clip_res.status_code, 200)
            clip_data = clip_res.get_json()
            self.assertEqual(clip_data["camera"], "Fly Machine Cam")
            out_file = svc.clips_root / clip_data["lanUrl"].removeprefix("/clips/")
            probe_out = subprocess.check_output(
                [
                    svc.ffprobe, "-v", "error", "-select_streams", "v:0",
                    "-show_entries", "stream=width,height",
                    "-of", "csv=p=0:s=x", str(out_file),
                ],
                text=True,
            ).strip()
            self.assertEqual(probe_out, "144x240")

            # Snapshot & ephemeral preview also work on virtual views
            snap = client.get("/api/snapshot?camera=Fly%20Machine%20Cam")
            self.assertEqual(snap.status_code, 200)
            self.assertTrue(snap.data.startswith(b"\xff\xd8"))
            prev_res = client.post(
                "/api/tape/preview",
                json={"sessionId": "sess-virt", "startMs": t0_ms, "endMs": t0_ms + 3000, "camera": "Smith Wide"},
            )
            self.assertEqual(prev_res.status_code, 200)
            self.assertEqual(prev_res.get_json()["camera"], "Smith Wide")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_tilt_normalization_vf_and_frame_parity(self) -> None:
        self.assertEqual(ac.normalize_tilt(None), 0.0)
        self.assertEqual(ac.normalize_tilt("nan"), 0.0)
        self.assertEqual(ac.normalize_tilt(0.02), 0.0)
        self.assertEqual(ac.normalize_tilt(-60), -45.0)
        self.assertEqual(ac.normalize_tilt(12.34), 12.3)
        self.assertEqual(ac.normalize_tilt(-3.5), -3.5)

        self.assertIsNone(ac.build_ffmpeg_vf((0.0, 0.0, 1.0, 1.0), rotate=0, tilt=0.0))
        vf = ac.build_ffmpeg_vf((0.1, 0.1, 0.9, 0.9), rotate=0, tilt=6.5)
        self.assertIsNotNone(vf)
        self.assertIn("rotate=", vf)
        self.assertIn("crop=", vf)
        self.assertLess(vf.index("rotate="), vf.index("crop="))

        w, h = 320, 180
        img = np.zeros((h, w, 3), dtype=np.uint8)
        cv2.rectangle(img, (24, 24), (296, 156), (180, 110, 60), 4)
        cv2.line(img, (160, 0), (160, 180), (50, 210, 90), 3)

        tmp = Path(tempfile.mkdtemp(prefix="armory_cam_tilt_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp)
            inp = tmp / "in.png"
            outp = tmp / "out.png"
            cv2.imwrite(str(inp), img)

            # Exact pixel & shape parity across rotate + tilt before crop
            for rot_deg, tlt_deg in ((0, -8.5), (90, 12.5)):
                cv_rot = ac.apply_frame_transform(img, crop=(0.0, 0.0, 1.0, 1.0), rotate=rot_deg, apply_crop=False, tilt=tlt_deg)
                vf_rot = ac.build_ffmpeg_vf(crop=(0.0, 0.0, 1.0, 1.0), rotate=rot_deg, tilt=tlt_deg)
                self.assertIsNotNone(vf_rot)
                subprocess.run(
                    [svc.ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(inp), "-vf", vf_rot, "-frames:v", "1", str(outp)],
                    check=True,
                )
                ff_rot = cv2.imread(str(outp))
                self.assertEqual(cv_rot.shape, ff_rot.shape)
                mad = float(np.mean(np.abs(cv_rot.astype(float) - ff_rot.astype(float))))
                self.assertLess(mad, 1.5)

            # Combined rotate + tilt + crop stays aligned within <=2px even-truncation tolerance
            crop = (0.1, 0.1, 0.9, 0.9)
            cv_crop = ac.apply_frame_transform(img, crop=crop, rotate=90, apply_crop=True, tilt=6.5)
            vf_crop = ac.build_ffmpeg_vf(crop=crop, rotate=90, tilt=6.5)
            self.assertIsNotNone(vf_crop)
            self.assertLess(vf_crop.index("transpose=1"), vf_crop.index("rotate="))
            self.assertLess(vf_crop.index("rotate="), vf_crop.index("crop="))
            subprocess.run(
                [svc.ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(inp), "-vf", vf_crop, "-frames:v", "1", str(outp)],
                check=True,
            )
            ff_crop = cv2.imread(str(outp))
            self.assertEqual(cv_crop.shape, ff_crop.shape)
            self.assertLess(float(np.mean(np.abs(cv_crop.astype(float) - ff_crop.astype(float)))), 1.5)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_virtual_views_independent_tilt_config_cache_and_clip_encode(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_cam_virt_tilt_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp)
            app = ac.create_app(svc)
            client = app.test_client()

            dash_html = client.get("/").get_data(as_text=True)
            self.assertIn("data-tiltstep", dash_html)
            self.assertIn("data-tiltreset", dash_html)
            self.assertIn("level-grid", dash_html)
            for fs_marker in (
                "openEditorTop",
                "data-fullscreen",
                "mmViewSel",
                "mmModeCrop",
                "mmModeMask",
                "mmPreviewBtn",
                "mmTiltRange",
                "mmGridBtn",
                "mmResetCropBtn",
            ):
                self.assertIn(fs_marker, dash_html)

            cfg_res = client.post(
                "/api/config",
                json={
                    "cameras": [
                        {
                            "name": "Rack Cam",
                            "slug": "rack_cam",
                            "rtspUrl": "rtsp://127.0.0.1:554/rack",
                            "enabled": True,
                            "motionThreshold": 2.2,
                            "crop": [0.0, 0.0, 1.0, 1.0],
                            "rotate": 0,
                            "tilt": -2.5,
                            "defish": False,
                        },
                        {
                            "name": "Fly Machine Cam",
                            "slug": "fly_machine_cam",
                            "sourceSlug": "rack_cam",
                            "rtspUrl": "",
                            "enabled": True,
                            "motionThreshold": 2.2,
                            "crop": [0.0, 0.1, 0.45, 0.9],
                            "rotate": 0,
                            "tilt": 6.0,
                            "defish": False,
                        },
                    ]
                },
            )
            self.assertEqual(cfg_res.status_code, 200)
            cfg_data = client.get("/api/config").get_json()
            by_slug = {c["slug"]: c for c in cfg_data["cameras"]}
            self.assertAlmostEqual(by_slug["rack_cam"]["tilt"], -2.5, places=1)
            self.assertAlmostEqual(by_slug["fly_machine_cam"]["tilt"], 6.0, places=1)

            cam_zero = ac.CameraConfig(name="Z", slug="z", crop=(0.0, 0.0, 1.0, 1.0), rotate=0, tilt=0.0, defish=False)
            cam_tilted = ac.CameraConfig(name="T", slug="t", crop=(0.0, 0.0, 1.0, 1.0), rotate=0, tilt=6.0, defish=False)
            cam_defish = ac.CameraConfig(name="D", slug="d", crop=(0.0, 0.0, 1.0, 1.0), rotate=0, tilt=0.0, defish=True)
            self.assertEqual(svc._crop_cache_key(cam_zero), "r0_0_0_1000_1000")
            self.assertEqual(svc._crop_cache_key(cam_tilted), "r0_0_0_1000_1000_t60")
            self.assertEqual(svc._crop_cache_key(cam_defish), "r0_0_0_1000_1000_d1")

            self.assertEqual(client.post("/api/session/start", json={"sessionId": "sess-tilt", "name": "Tilt Lift"}).status_code, 200)
            t0_dt = datetime(2026, 11, 19, 15, 0, 0)
            t0_ms = int(t0_dt.timestamp() * 1000)
            ring_rack = svc.ring_root / "rack_cam"
            ring_rack.mkdir(parents=True, exist_ok=True)
            for i in range(2):
                seg_dt = datetime.fromtimestamp((t0_ms + i * 2000) / 1000.0)
                seg_path = ring_rack / f"seg_{seg_dt.strftime('%Y%m%d_%H%M%S')}.ts"
                vf_src = "color=c=black:s=320x240:r=20:d=2,drawbox=x=10:y=20:w=110:h=180:color=white@1.0:t=fill:enable='gte(n,2)'"
                subprocess.run(
                    [
                        svc.ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                        "-f", "lavfi", "-i", vf_src,
                        "-c:v", "libx264", "-g", "10", "-bf", "0", "-pix_fmt", "yuv420p", "-f", "mpegts", str(seg_path),
                    ],
                    check=True,
                )
                old_m = time.time() - 5.0
                os.utime(seg_path, (old_m, old_m))

            svc._ingest_closed_segments(svc._find_camera("Rack Cam"), time.time())
            self.assertGreater(svc.latest_energy["fly_machine_cam"], 5.0)

            snap = client.get("/api/snapshot?camera=Fly%20Machine%20Cam&raw=1&hires=1&tilt=4.5")
            self.assertEqual(snap.status_code, 200)
            snap_img = cv2.imdecode(np.frombuffer(snap.data, np.uint8), cv2.IMREAD_COLOR)
            self.assertIsNotNone(snap_img)
            exp_w, exp_h = ac.tilted_frame_size(320, 240, 4.5)
            self.assertEqual((snap_img.shape[1], snap_img.shape[0]), (exp_w, exp_h))

            snap_crop = client.get("/api/snapshot?camera=Fly%20Machine%20Cam&raw=0&hires=1&tilt=4.5&crop=0.1,0.1,0.7,0.8")
            self.assertEqual(snap_crop.status_code, 200)
            snap_crop_img = cv2.imdecode(np.frombuffer(snap_crop.data, np.uint8), cv2.IMREAD_COLOR)
            self.assertIsNotNone(snap_crop_img)
            exp_cropped = ac.apply_frame_transform(
                np.zeros((240, 320, 3), dtype=np.uint8),
                crop=(0.1, 0.1, 0.7, 0.8),
                rotate=0,
                apply_crop=True,
                tilt=4.5,
            )
            self.assertEqual(snap_crop_img.shape, exp_cropped.shape)

            clip_res = client.post(
                "/api/clip",
                json={
                    "sessionId": "sess-tilt",
                    "exName": "Chest Fly Machine",
                    "startMs": t0_ms,
                    "endMs": t0_ms + 3500,
                    "camera": "Fly Machine Cam",
                },
            )
            self.assertEqual(clip_res.status_code, 200)
            clip_data = clip_res.get_json()
            out_file = svc.clips_root / clip_data["lanUrl"].removeprefix("/clips/")
            self.assertTrue(out_file.is_file())
            self.assertGreater(out_file.stat().st_size, 1000)
            probe_out = subprocess.check_output(
                [
                    svc.ffprobe, "-v", "error", "-select_streams", "v:0",
                    "-show_entries", "stream=width,height",
                    "-of", "csv=p=0:s=x", str(out_file),
                ],
                text=True,
            ).strip()
            pw, ph = (int(x) for x in probe_out.split("x"))
            self.assertGreater(pw, 0)
            self.assertGreater(ph, 0)
            self.assertEqual(pw % 2, 0)
            self.assertEqual(ph % 2, 0)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_bump_ntfy_only_and_no_autolevel_realign_primary_artifacts(self) -> None:
        # 1. Lightweight phase-correlation bump detector: shift detected, lighting shift ignored
        w, h = 640, 360
        base = np.full((h, w, 3), 24, dtype=np.uint8)
        for x in range(80, 580, 60):
            cv2.line(base, (x, 20), (x, 340), (225, 225, 225), 4)
        for y in range(40, 340, 55):
            cv2.line(base, (60, y), (580, y), (185, 185, 185), 3)
        for k, (cx, cy) in enumerate([(130, 90), (270, 150), (410, 110), (500, 230), (210, 270), (350, 250)]):
            cv2.putText(base, f"R{k}", (cx, cy), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (90, 210, 255), 2)
            cv2.circle(base, (cx + 18, cy + 16), 14, (240, 140, 70), 2)

        ref_gray_small = cv2.resize(cv2.cvtColor(base, cv2.COLOR_BGR2GRAY), ac.BUMP_REF_SIZE, interpolation=cv2.INTER_AREA)

        bright = np.clip(base.astype(np.int16) + 35, 0, 255).astype(np.uint8)
        res_bright = ac.detect_camera_bump(ref_gray_small, bright)
        self.assertTrue(res_bright["ok"], res_bright)
        self.assertFalse(res_bright["bumped"], res_bright)

        m_shift = np.float32([[1, 0, 28.0], [0, 1, -12.0]])
        shifted = cv2.warpAffine(base, m_shift, (w, h), borderValue=(24, 24, 24))
        res_shift = ac.detect_camera_bump(ref_gray_small, shifted)
        self.assertTrue(res_shift["ok"], res_shift)
        self.assertTrue(res_shift["bumped"], res_shift)
        self.assertGreater(res_shift["shiftPx"], ac.BUMP_PX_THRESHOLD)

        tmp = Path(tempfile.mkdtemp(prefix="armory_cam_bump_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp, ntfy_topic="TestBumpTopic")
            app = ac.create_app(svc)
            client = app.test_client()

            dash_html = client.get("/").get_data(as_text=True)
            self.assertIn("bumpAlertNtfy", dash_html)
            self.assertIn("defish-", dash_html)
            for removed in (
                "alignBar",
                "pinRefBtn",
                "realignModeBtn",
                "realignNowBtn",
                "driftNtfyBtn",
                "autoLvl-",
                "autoAxis-",
                "mmAutoLvlBtn",
                "mmAutoAxisSel",
                "mmRealignModeBtn",
                "mmRealignNowBtn",
                "mmDriftNtfyBtn",
                "Secondary / Pinned",
            ):
                self.assertNotIn(removed, dash_html)

            # Removed alignment endpoints must be gone (404/405 due to OPTIONS catch-all)
            for dead_url in ("/api/camera/auto-level", "/api/camera/reference", "/api/camera/realign"):
                self.assertIn(client.post(dead_url, json={}).status_code, (404, 405))

            # Legacy primary/autoLevel/realignMode/driftAlertNtfy keys are ignored & stripped from config
            cfg_res = client.post(
                "/api/config",
                json={
                    "bumpAlertNtfy": True,
                    "realignMode": "auto",
                    "driftAlertNtfy": True,
                    "cameras": [
                        {
                            "name": "Rack Cam",
                            "slug": "rack_cam",
                            "rtspUrl": "rtsp://127.0.0.1:554/rack",
                            "enabled": True,
                            "primary": True,
                            "autoLevel": True,
                            "autoLevelAxis": "vertical",
                            "crop": [0.25, 0.15, 0.75, 0.85],
                            "defish": True,
                        },
                        {
                            "name": "Fly Machine Cam",
                            "slug": "fly_machine_cam",
                            "sourceSlug": "rack_cam",
                            "enabled": True,
                            "primary": False,
                            "crop": [0.02, 0.25, 0.25, 0.88],
                            "defish": True,
                        },
                    ],
                },
            )
            self.assertEqual(cfg_res.status_code, 200)
            got_cfg = client.get("/api/config").get_json()
            self.assertTrue(got_cfg["bumpAlertNtfy"])
            self.assertNotIn("realignMode", got_cfg)
            self.assertNotIn("driftAlertNtfy", got_cfg)
            self.assertNotIn("alignment", got_cfg)
            for c_obj in got_cfg["cameras"]:
                self.assertNotIn("primary", c_obj)
                self.assertNotIn("autoLevel", c_obj)
                self.assertNotIn("autoLevelAxis", c_obj)
                self.assertTrue(c_obj["defish"])

            # Seed baseline in bump_refs/<slug>.png from unshifted frame
            ring_rack = svc.ring_root / "rack_cam"
            ring_rack.mkdir(parents=True, exist_ok=True)
            t0_ms = int(datetime(2026, 11, 19, 16, 0, 0).timestamp() * 1000)

            def _write_img_ts(img_bgr: np.ndarray, ts_ms: int) -> Path:
                png_p = tmp / f"frame_{ts_ms}.png"
                seg_dt = datetime.fromtimestamp(ts_ms / 1000.0)
                seg_p = ring_rack / f"seg_{seg_dt.strftime('%Y%m%d_%H%M%S')}.ts"
                cv2.imwrite(str(png_p), img_bgr)
                subprocess.run(
                    [
                        svc.ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                        "-loop", "1", "-t", "1.2", "-i", str(png_p),
                        "-r", "15", "-c:v", "libx264", "-g", "10", "-bf", "0", "-pix_fmt", "yuv420p",
                        "-f", "mpegts", str(seg_p),
                    ],
                    check=True,
                )
                return seg_p

            ref_seg = _write_img_ts(base, t0_ms)
            svc.cam_connected["rack_cam"] = True
            svc.ring_segments["rack_cam"] = [ac.SegmentInfo(path=ref_seg, start_ms=t0_ms, end_ms=t0_ms + 1200, energy=0.0, camera="Rack Cam")]
            svc.latest_energy = {"rack_cam": 0.1, "fly_machine_cam": 0.1}

            # First quiet tick lazily saves baseline PNG in bump_refs without firing ntfy
            self.assertEqual(svc.check_camera_bump_background(900.0), [])
            self.assertTrue((svc.bump_refs_root / "rack_cam.png").is_file())
            self.assertFalse((svc.root / "refs").exists())

            # Bumped segment: requires 2 consecutive quiet strikes + respects 6h cooldown
            bumped_seg = _write_img_ts(shifted, t0_ms + 4000)
            svc.ring_segments["rack_cam"].append(
                ac.SegmentInfo(path=bumped_seg, start_ms=t0_ms + 4000, end_ms=t0_ms + 5200, energy=0.0, camera="Rack Cam")
            )
            with mock.patch.object(ac, "send_ntfy_alert", return_value=True) as m_ntfy:
                self.assertEqual(svc.check_camera_bump_background(1000.0), [])
                self.assertEqual(m_ntfy.call_count, 0)

                ev2 = svc.check_camera_bump_background(1035.0)
                self.assertEqual(len(ev2), 1)
                self.assertTrue(ev2[0]["notified"])
                time.sleep(0.15)
                self.assertEqual(m_ntfy.call_count, 1)

                # Within 6h cooldown -> no second alert
                svc._bump_strikes["rack_cam"] = 1
                svc.check_camera_bump_background(1070.0)
                time.sleep(0.1)
                self.assertEqual(m_ntfy.call_count, 1)
                self.assertTrue((svc.bump_refs_root / "bump_state.json").is_file())

                # Simulated server restart ~1h later still honors persisted 6h cooldown (no duplicate push)
                svc2 = ac.ArmoryCamService(root_dir=tmp, ntfy_topic="TestBumpTopic")
                svc2.cam_connected["rack_cam"] = True
                svc2.latest_energy = {"rack_cam": 0.1, "fly_machine_cam": 0.1}
                self.assertEqual(svc2.check_camera_bump_background(4600.0), [])
                ev_restart = svc2.check_camera_bump_background(4635.0)
                self.assertEqual(len(ev_restart), 1)
                self.assertFalse(ev_restart[0]["notified"])
                time.sleep(0.1)
                self.assertEqual(m_ntfy.call_count, 1)

                # Refreshing baseline clears persisted cooldown so future bumps alert immediately
                svc2.capture_bump_baseline("rack_cam")
                self.assertNotIn("rack_cam", svc2._bump_last_ntfy)

                # When bumpAlertNtfy is disabled -> zero bump image processing occurs
                svc.bump_alert_ntfy = False
                with mock.patch.object(ac, "detect_camera_bump") as m_det:
                    self.assertEqual(svc.check_camera_bump_background(50_000.0), [])
                    m_det.assert_not_called()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_realign_live_overlay_and_baseline_api(self) -> None:
        w, h = 1280, 720
        base = np.full((h, w, 3), 26, dtype=np.uint8)
        for x in range(80, w - 40, 140):
            cv2.line(base, (x, 30), (x, h - 30), (225, 225, 225), 5)
        for y in range(70, h - 40, 120):
            cv2.line(base, (40, y), (w - 40, y), (165, 210, 240), 4)
        cv2.rectangle(base, (220, 180), (480, 360), (240, 240, 240), 5)
        cv2.circle(base, (820, 420), 95, (120, 235, 160), 5)

        tmp = Path(tempfile.mkdtemp(prefix="armory_cam_realign_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp, ntfy_topic="TestRealign")
            app = ac.create_app(svc)
            client = app.test_client()

            dash = client.get("/").get_data(as_text=True)
            self.assertIn('id="realignModal"', dash)
            self.assertIn("data-realign=", dash)
            self.assertIn("/api/bump/live", dash)
            self.assertIn("/api/bump/overlay.png", dash)

            # Seed live_hub with 960x540 frame + ring segment (1280x720) to verify native pixel scaling
            ring_rack = svc.ring_root / "rack_cam"
            ring_rack.mkdir(parents=True, exist_ok=True)
            t0_ms = int(datetime(2026, 11, 26, 8, 0, 0).timestamp() * 1000)
            seg_p = ring_rack / "seg_20261126_080000.ts"
            png_p = tmp / "base.png"
            cv2.imwrite(str(png_p), base)
            subprocess.run(
                [
                    svc.ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                    "-loop", "1", "-t", "1.0", "-i", str(png_p),
                    "-r", "15", "-c:v", "libx264", "-g", "10", "-bf", "0", "-pix_fmt", "yuv420p",
                    "-f", "mpegts", str(seg_p),
                ],
                check=True,
            )
            svc.ring_segments["rack_cam"] = [
                ac.SegmentInfo(path=seg_p, start_ms=t0_ms, end_ms=t0_ms + 1000, energy=0.0, camera="Rack Cam")
            ]

            def _push_live(img_bgr: np.ndarray) -> None:
                live_960 = cv2.resize(img_bgr, (960, 540), interpolation=cv2.INTER_AREA)
                ok, buf = cv2.imencode(".jpg", live_960, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
                self.assertTrue(ok)
                svc.live_hub.publish_frame("rack_cam", buf.tobytes())

            _push_live(base)

            # Explicit POST /api/bump/baseline saves 960x540 PNG
            r_base = client.post("/api/bump/baseline", json={"camera": "rack_cam"})
            self.assertEqual(r_base.status_code, 200)
            self.assertEqual(r_base.get_json()["refDims"], [960, 540])
            ref_path = svc.bump_refs_root / "rack_cam.png"
            ref_img = cv2.imread(str(ref_path), cv2.IMREAD_GRAYSCALE)
            self.assertIsNotNone(ref_img)
            self.assertEqual((ref_img.shape[1], ref_img.shape[0]), (960, 540))

            # Overlay endpoints return valid 960x540 PNGs (RGBA wireframe & grayscale ghost)
            r_edges = client.get("/api/bump/overlay.png?camera=rack_cam&mode=edges&color=cyan")
            self.assertEqual(r_edges.status_code, 200)
            self.assertEqual(r_edges.mimetype, "image/png")
            rgba = cv2.imdecode(np.frombuffer(r_edges.data, np.uint8), cv2.IMREAD_UNCHANGED)
            self.assertEqual(rgba.shape, (540, 960, 4))
            self.assertGreater(int((rgba[:, :, 3] == 255).sum()), 500)
            self.assertGreater(int((rgba[:, :, 3] == 0).sum()), 100000)

            r_ghost = client.get("/api/bump/overlay.png?camera=rack_cam&mode=ghost")
            self.assertEqual(r_ghost.status_code, 200)
            ghost = cv2.imdecode(np.frombuffer(r_ghost.data, np.uint8), cv2.IMREAD_GRAYSCALE)
            self.assertEqual(ghost.shape, (540, 960))

            # Aligned live frame -> aligned=True, all guides "ok"
            r_ok = client.get("/api/bump/live?camera=rack_cam").get_json()
            self.assertTrue(r_ok["ok"])
            self.assertTrue(r_ok["aligned"], r_ok)
            self.assertEqual(r_ok["guide"]["pitch"], "ok")
            self.assertEqual(r_ok["guide"]["yaw"], "ok")
            self.assertEqual(r_ok["guide"]["roll"], "ok")

            # Simulate camera tilted DOWN -> scene moves UP (-24 px) -> guide says tilt UP!
            shifted_up = np.roll(base, -24, axis=0)
            _push_live(shifted_up)
            r_up = client.get("/api/bump/live?camera=rack_cam").get_json()
            self.assertTrue(r_up["ok"])
            self.assertFalse(r_up["aligned"])
            self.assertTrue(r_up["bumped"], r_up)
            self.assertLess(r_up["dyPx"], -18.0)
            self.assertEqual(r_up["guide"]["pitch"], "up", r_up)

            # Simulate camera rolled CW -> scene rotates CCW (+2.5 deg in cv2) -> guide says roll CCW!
            M_ccw = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), +2.5, 1.0)
            rot_ccw = cv2.warpAffine(base, M_ccw, (w, h), borderMode=cv2.BORDER_REPLICATE)
            _push_live(rot_ccw)
            r_roll = client.get("/api/bump/live?camera=rack_cam").get_json()
            self.assertTrue(r_roll["ok"])
            self.assertLess(r_roll["dAngle"], -1.0, r_roll)
            self.assertEqual(r_roll["guide"]["roll"], "ccw", r_roll)

            # Editing a crop via POST /api/config must NOT silently overwrite existing bump baseline
            orig_bytes = ref_path.read_bytes()
            svc._started = True
            cfg_now = client.get("/api/config").get_json()
            cfg_now["cameras"][0]["crop"] = [0.0, 0.1, 0.9, 0.95]
            cfg_now["cameras"][0]["tilt"] = 1.5
            cfg_now["cameras"][0]["exclusions"] = [[[0.35, 0.30], [0.55, 0.30], [0.55, 0.70], [0.35, 0.70]]]
            self.assertEqual(client.post("/api/config", json={"cameras": cfg_now["cameras"]}).status_code, 200)
            time.sleep(0.15)
            self.assertEqual(ref_path.read_bytes(), orig_bytes)

            # Combined rotation (+2.5 deg CW scene) + shift (+24px down) stays confident via ORB-RANSAC
            M_comb = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), -2.5, 1.0)
            M_comb[1, 2] += 24.0
            shifted_rot = cv2.warpAffine(base, M_comb, (w, h), borderMode=cv2.BORDER_REPLICATE)
            _push_live(shifted_rot)
            r_comb = client.get("/api/bump/live?camera=rack_cam").get_json()
            self.assertTrue(r_comb["ok"] and r_comb["confident"], r_comb)
            self.assertGreater(r_comb["dyPx"], 16.0, r_comb)
            self.assertGreater(r_comb["dAngle"], 1.8, r_comb)
            self.assertEqual(r_comb["guide"]["pitch"], "down", r_comb)
            self.assertEqual(r_comb["guide"]["roll"], "cw", r_comb)

            # POST /api/bump/adapt_views auto-shifts crops, tilts, and mirror masks + updates baseline
            r_adapt = client.post("/api/bump/adapt_views", json={"camera": "rack_cam"})
            self.assertEqual(r_adapt.status_code, 200, r_adapt.get_json())
            ad = r_adapt.get_json()
            self.assertTrue(ad["ok"] and ad["baselineSaved"], ad)
            v0 = ad["views"][0]
            self.assertAlmostEqual(v0["newTilt"], 1.5 - ad["dAngle"], delta=0.2)
            self.assertEqual(v0["newCrop"][0], 0.0)  # preserves x0=0.0 edge pin!
            self.assertEqual(v0["exclusionsUpdated"], 1)
            # After adapting, live alignment against refreshed baseline is locked!
            r_post = client.get("/api/bump/live?camera=rack_cam").get_json()
            self.assertTrue(r_post["aligned"], r_post)
            svc._started = False
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_v360_defish_parity_cache_and_clip_encode(self) -> None:
        w, h = 640, 360
        src = np.full((h, w, 3), 24, dtype=np.uint8)
        for x in range(40, w, 60):
            cv2.line(src, (x, 10), (x, h - 10), (220, 220, 220), 3)
        for y in range(40, h, 50):
            cv2.line(src, (10, y), (w - 10, y), (140, 190, 240), 2)
        cv2.circle(src, (160, 180), 42, (80, 220, 120), 3)

        crop = (0.04, 0.20, 0.42, 0.88)
        tilt = 1.7
        vf = ac.build_ffmpeg_vf(crop=crop, rotate=0, tilt=tilt, defish=True, src_size=(w, h))
        self.assertIsNotNone(vf)
        self.assertIn("v360=input=fisheye", vf)

        cv_out = ac.apply_frame_transform(src, crop=crop, rotate=0, apply_crop=True, tilt=tilt, defish=True)
        _, png_bytes = cv2.imencode(".png", src)
        ff = ac.resolve_tool_bin("ffmpeg", "ARMORY_CAM_FFMPEG")
        proc = subprocess.run(
            [ff, "-hide_banner", "-loglevel", "error", "-f", "image2pipe", "-vcodec", "png", "-i", "-", "-vf", vf, "-f", "image2pipe", "-vcodec", "png", "-"],
            input=png_bytes.tobytes(),
            capture_output=True,
            check=True,
        )
        ff_out = cv2.imdecode(np.frombuffer(proc.stdout, np.uint8), cv2.IMREAD_COLOR)
        self.assertEqual(cv_out.shape, ff_out.shape)
        mad = float(np.mean(np.abs(cv_out.astype(np.float32) - ff_out.astype(np.float32))))
        self.assertLess(mad, 5.0)

        tmp = Path(tempfile.mkdtemp(prefix="armory_cam_v360_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp)
            app = ac.create_app(svc)
            client = app.test_client()
            client.post("/api/config", json={
                "cameras": [{
                    "name": "Rack Cam",
                    "slug": "rack_cam",
                    "enabled": True,
                    "crop": [0.20, 0.15, 0.80, 0.90],
                    "tilt": 1.5,
                    "defish": True,
                }]
            })
            t0_ms = int(datetime(2026, 11, 20, 9, 0, 0).timestamp() * 1000)
            seg_dir = svc.tapes_root / "sess-v360" / "rack_cam"
            seg_dir.mkdir(parents=True, exist_ok=True)
            seg_p = seg_dir / f"seg_{datetime.fromtimestamp(t0_ms / 1000.0).strftime('%Y%m%d_%H%M%S')}.ts"
            png_p = tmp / "in.png"
            cv2.imwrite(str(png_p), src)
            subprocess.run(
                [svc.ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-loop", "1", "-t", "2.0", "-i", str(png_p),
                 "-r", "15", "-c:v", "libx264", "-g", "10", "-bf", "0", "-pix_fmt", "yuv420p", "-f", "mpegts", str(seg_p)],
                check=True,
            )
            res = client.post("/api/clip", json={
                "sessionId": "sess-v360",
                "exName": "Squat",
                "startMs": t0_ms,
                "endMs": t0_ms + 2000,
                "camera": "Rack Cam",
            })
            self.assertEqual(res.status_code, 200)
            mp4 = svc.clips_root / res.get_json()["lanUrl"].removeprefix("/clips/")
            self.assertTrue(mp4.is_file())
            self.assertGreater(mp4.stat().st_size, 1000)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_multi_camera_clip_and_auto_pr(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_cam_multi_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp)
            app = ac.create_app(svc)
            client = app.test_client()
            client.post("/api/config", json={
                "cameras": [
                    {"name": "Rack Cam", "slug": "rack_cam", "enabled": True, "crop": [0.25, 0.1, 0.75, 0.9], "defish": False},
                    {"name": "Smith Cam", "slug": "smith_cam", "enabled": True, "crop": [0.25, 0.0, 0.75, 1.0], "defish": False},
                    {"name": "Smith Wide", "slug": "smith_wide", "sourceSlug": "rack_cam", "enabled": True, "crop": [0.45, 0.0, 0.95, 1.0], "defish": False},
                ]
            })
            t0_ms = int(datetime(2026, 11, 20, 10, 0, 0).timestamp() * 1000)
            rack_dir = svc.tapes_root / "sess-multi" / "rack_cam"
            rack_dir.mkdir(parents=True, exist_ok=True)
            motion_lines = []
            for i in range(3):
                seg_dt = datetime.fromtimestamp((t0_ms + i * 2000) / 1000.0)
                seg_p = rack_dir / f"seg_{seg_dt.strftime('%Y%m%d_%H%M%S')}.ts"
                subprocess.run(
                    [svc.ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
                     "-i", f"color=c={'white' if i == 1 else 'black'}:s=320x240:r=15:d=2",
                     "-c:v", "libx264", "-pix_fmt", "yuv420p", "-f", "mpegts", str(seg_p)],
                    check=True,
                )
                motion_lines.append(json.dumps({
                    "camera": "Rack Cam", "slug": "rack_cam", "file": seg_p.name,
                    "startMs": t0_ms + i * 2000, "endMs": t0_ms + (i + 1) * 2000,
                    "energy": 9.0 if i == 1 else 0.2,
                }))
            (svc.tapes_root / "sess-multi" / "motion.jsonl").write_text("\n".join(motion_lines) + "\n", encoding="utf-8")

            res = client.post("/api/clip", json={
                "sessionId": "sess-multi",
                "exName": "Standing Calf Raise",
                "startMs": t0_ms + 1000,
                "endMs": t0_ms + 5000,
                "cameras": ["Rack Cam", "Smith Wide"],
            })
            self.assertEqual(res.status_code, 200)
            data = res.get_json()
            self.assertEqual(len(data["clips"]), 2)
            self.assertEqual([c["camera"] for c in data["clips"]], ["Rack Cam", "Smith Wide"])
            for item in data["clips"]:
                self.assertTrue((svc.clips_root / item["lanUrl"].removeprefix("/clips/")).is_file())

            pr_res = client.post("/api/clip/auto-pr", json={
                "sessionId": "sess-multi",
                "exName": "Pull-up",
                "setAtMs": t0_ms + 5000,
                "cameras": ["Rack Cam", "Smith Wide"],
            })
            self.assertEqual(pr_res.status_code, 200)
            pr_data = pr_res.get_json()
            self.assertEqual(len(pr_data["clips"]), 2)
            self.assertEqual(pr_data["clips"][0]["startMs"], pr_data["clips"][1]["startMs"])
            self.assertEqual(pr_data["clips"][0]["endMs"], pr_data["clips"][1]["endMs"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_drive_preview_overview_render_routes_and_ping_fields(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_cam_preview_"))
        try:
            drive_clips = tmp / "drive" / "Clips"
            drive_clips.mkdir(parents=True, exist_ok=True)
            drive_preview = drive_clips.parent / ac.PREVIEW_DRIVE_FILENAME
            sentinel_bytes = b"sentinel-keep-me"
            drive_preview.write_bytes(sentinel_bytes)

            svc = ac.ArmoryCamService(root_dir=tmp / "root", drive_backup_dir=drive_clips)
            app = ac.create_app(svc)
            client = app.test_client()

            client.post(
                "/api/config",
                json={
                    "cameras": [
                        {
                            "name": "Rack Cam",
                            "slug": "rack_cam",
                            "rtspUrl": "rtsp://127.0.0.1:554/rack",
                            "enabled": True,
                            "motionThreshold": 2.2,
                            "crop": [0.0, 0.0, 1.0, 1.0],
                            "rotate": 0,
                            "tilt": -1.5,
                        },
                        {
                            "name": "Fly Machine Cam",
                            "slug": "fly_machine_cam",
                            "sourceSlug": "rack_cam",
                            "rtspUrl": "",
                            "enabled": True,
                            "motionThreshold": 2.2,
                            "crop": [0.0, 0.05, 0.45, 0.95],
                            "rotate": 0,
                            "tilt": 5.0,
                        },
                    ]
                },
            )

            # With no live frames/segments, refresh returns 503 and preserves existing Drive preview
            no_res = client.post("/api/preview/refresh")
            self.assertEqual(no_res.status_code, 503)
            self.assertFalse(no_res.get_json()["ok"])
            self.assertEqual(drive_preview.read_bytes(), sentinel_bytes)

            # Generate synthetic MPEG-TS segment for Rack Cam
            t0_ms = int(datetime(2026, 11, 20, 6, 30, 0).timestamp() * 1000)
            seg_dir = svc.ring_root / "rack_cam"
            seg_dir.mkdir(parents=True, exist_ok=True)
            seg_p = seg_dir / "seg_20261120_063000.ts"
            png_p = tmp / "frame.png"
            img = np.zeros((360, 640, 3), dtype=np.uint8)
            cv2.rectangle(img, (20, 20), (620, 340), (60, 130, 200), 4)
            cv2.line(img, (320, 0), (320, 360), (90, 220, 120), 3)
            cv2.imwrite(str(png_p), img)
            subprocess.run(
                [
                    svc.ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                    "-loop", "1", "-t", "1.0", "-i", str(png_p),
                    "-r", "15", "-c:v", "libx264", "-g", "10", "-bf", "0", "-pix_fmt", "yuv420p",
                    "-f", "mpegts", str(seg_p),
                ],
                check=True,
            )
            seg_info = ac.SegmentInfo(path=seg_p, start_ms=t0_ms, end_ms=t0_ms + 1000, energy=0.0, camera="Rack Cam")
            svc.ring_segments["rack_cam"] = [seg_info]
            svc.ring_segments["fly_machine_cam"] = [seg_info]

            fake_fid = "1AbCdEfGhIjKlMnOpQrStUvWxYz012345"
            with mock.patch.object(ac, "read_google_drive_file_id", return_value=fake_fid):
                ref_res = client.post("/api/preview/refresh")
                self.assertEqual(ref_res.status_code, 200)
                ref_json = ref_res.get_json()
                self.assertTrue(ref_json["ok"])
                self.assertEqual(ref_json["views"], 2)
                self.assertEqual(ref_json["liveViews"], 2)
                self.assertEqual(ref_json["driveUrl"], f"https://drive.google.com/file/d/{fake_fid}/view")
                self.assertIsNotNone(ref_json["updatedMs"])

                self.assertTrue(drive_preview.is_file())
                self.assertTrue(svc.preview_local_path.is_file())
                decoded = cv2.imread(str(drive_preview))
                self.assertIsNotNone(decoded)
                self.assertGreaterEqual(decoded.shape[1], 1500)

                jpg_res = client.get("/api/preview.jpg")
                self.assertEqual(jpg_res.status_code, 200)
                self.assertTrue(jpg_res.data.startswith(b"\xff\xd8"))
                self.assertEqual(jpg_res.headers.get("Cache-Control"), "no-store")

                ping_json = client.get("/api/ping").get_json()
                self.assertEqual(ping_json["previewDriveUrl"], f"https://drive.google.com/file/d/{fake_fid}/view")
                self.assertIsNotNone(ping_json["previewUpdatedMs"])

                status_json = client.get("/api/status").get_json()
                self.assertEqual(status_json["preview"]["driveUrl"], f"https://drive.google.com/file/d/{fake_fid}/view")
                self.assertIsNotNone(status_json["preview"]["updatedMs"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_room_voice_helpers_config_sse_and_ack(self) -> None:
        # Pure helpers: wake matching, hallucination guard, host API priority, and prompt seeding
        self.assertTrue(rv.matches_wake_word("Armory 225 for 8"))
        self.assertTrue(rv.matches_wake_word("Hey army, check"))
        self.assertFalse(rv.matches_wake_word("just chatting between sets"))
        self.assertTrue(rv.has_command_tail("Armory 225 for 8"))
        self.assertFalse(rv.has_command_tail("Armory"))
        self.assertTrue(rv.is_hallucination("Thank you."))
        self.assertTrue(rv.is_hallucination("..."))
        self.assertTrue(rv.is_hallucination("back, back, back, back, back, back, back"))
        self.assertFalse(rv.is_hallucination("Armory check"))
        self.assertTrue(rv.matches_wake_word("Armery 225 for 10"))

        t_asr = np.linspace(0.0, 0.25, 4_000, endpoint=False, dtype=np.float32)
        quiet_tone = (0.08 * np.sin(2.0 * np.pi * 400.0 * t_asr)).astype(np.float32)
        boosted_tone = rv.prepare_asr_audio(quiet_tone)
        self.assertGreaterEqual(float(np.max(np.abs(boosted_tone))), 0.65)
        self.assertLessEqual(float(np.max(np.abs(boosted_tone))), 0.80)
        near_silence = (0.001 * np.sin(2.0 * np.pi * 400.0 * t_asr)).astype(np.float32)
        self.assertLess(float(np.max(np.abs(rv.prepare_asr_audio(near_silence)))), 0.01)

        # Forced max_frames flush keeps trailing PRE_ROLL_FRAMES and does not reset VAD LSTM state
        class _AlwaysSpeechVad:
            def __init__(self) -> None:
                self.resets = 0

            def reset(self) -> None:
                self.resets += 1

            def score_frame(self, _frame: np.ndarray, rms_gate: float = 0.0025) -> float:
                return 0.9

        fake_vad = _AlwaysSpeechVad()
        det = rv.UtteranceDetector(vad=fake_vad, min_speech_ms=64, end_silence_ms=160, max_utterance_sec=0.70, rms_gate=0.0025)
        resets_before = fake_vad.resets
        speech_chunk = np.full(rv.VAD_FRAME_SAMPLES * 25, 0.05, dtype=np.float32)
        utts = det.push_samples(speech_chunk)
        self.assertEqual(len(utts), 1)
        self.assertEqual(len(det._pre_roll), rv.PRE_ROLL_FRAMES)
        self.assertEqual(fake_vad.resets, resets_before)

        prompt, hotwords = rv.build_whisper_prompt("armory", ["Barbell Bench Press", "Smith Machine Row"])
        self.assertIn("Barbell Bench Press", prompt)
        self.assertIn("Smith Machine Row", hotwords)
        self.assertIn("open the gym", hotwords)
        self.assertIn("close the gym", hotwords)
        self.assertIn("shut down", hotwords)

        fake_devs = {
            "inputs": [
                {"index": 11, "name": "Anker PowerConf S330 (Anker PowerConf S330)", "hostApi": "Windows WDM-KS", "channels": 2, "sampleRate": 48000},
                {"index": 15, "name": "Anker PowerConf S330 (Anker PowerConf S330)", "hostApi": "Windows WASAPI", "channels": 2, "sampleRate": 48000},
            ],
            "outputs": [
                {"index": 10, "name": "Speakers (Anker PowerConf S330)", "hostApi": "Windows WDM-KS", "channels": 2, "sampleRate": 48000},
            ],
        }
        picked_in = rv.resolve_audio_device("in", "PowerConf S330", fake_devs)
        self.assertIsNotNone(picked_in)
        self.assertEqual(picked_in["hostApi"], "Windows WASAPI")
        picked_out = rv.resolve_audio_device("out", "PowerConf S330", fake_devs)
        self.assertIsNotNone(picked_out)
        self.assertEqual(picked_out["hostApi"], "Windows WDM-KS")

        tmp = Path(tempfile.mkdtemp(prefix="armory_voice_test_"))
        spoken: list[str] = []
        try:
            svc = ac.ArmoryCamService(root_dir=tmp)
            svc.voice._speak_fn = lambda txt: (spoken.append(txt), True)[1]
            app = ac.create_app(svc)
            client = app.test_client()

            dash = client.get("/").get_data(as_text=True)
            self.assertIn("Room Voice Mic (PowerConf S330)", dash)
            self.assertIn("vxTestBtn", dash)
            self.assertIn("vxSpeakBtn", dash)
            self.assertIn("vxSaveBtn", dash)
            self.assertIn("vxTtsVoice", dash)
            self.assertIn("vxSetCommitMode", dash)
            self.assertIn("kokoro:am_michael", dash)
            self.assertNotIn("vxAbBox", dash)
            self.assertNotIn("Microsoft Cloud Neural", dash)

            ping = client.get("/api/ping").get_json()
            self.assertIn("voice", ping)
            self.assertTrue(ping["voice"]["enabled"])
            self.assertFalse(ping["voice"]["listening"])

            # Default & legacy TTS voice normalization + config persistence across service reload
            self.assertEqual(rv.RoomVoiceConfig().tts_voice, "kokoro:am_michael")
            self.assertEqual(
                rv.RoomVoiceConfig.from_dict({"ttsVoice": "en-US-AndrewNeural"}).tts_voice,
                "en-US-AndrewMultilingualNeural",
            )
            self.assertEqual(
                rv.RoomVoiceConfig.from_dict({"ttsVoice": "en-US-AvaNeural"}).tts_voice,
                "en-US-AvaMultilingualNeural",
            )
            self.assertEqual(
                rv.RoomVoiceConfig.from_dict({"ttsVoice": "en-US-BrianNeural"}).tts_voice,
                "kokoro:am_michael",
            )

            cfg_res = client.post(
                "/api/voice/config",
                json={"listenMode": "always", "modelSize": "tiny.en", "vadThreshold": 0.55, "ttsVoice": "en-US-AvaMultilingualNeural"},
            )
            self.assertEqual(cfg_res.status_code, 200)
            self.assertEqual(cfg_res.get_json()["config"]["listenMode"], "always")
            self.assertEqual(cfg_res.get_json()["config"]["ttsVoice"], "en-US-AvaMultilingualNeural")

            svc_reload = ac.ArmoryCamService(root_dir=tmp)
            self.assertEqual(svc_reload.voice_cfg.listen_mode, "always")
            self.assertEqual(svc_reload.voice_cfg.model_size, "tiny.en")
            self.assertEqual(svc_reload.voice_cfg.tts_voice, "en-US-AvaMultilingualNeural")
            self.assertAlmostEqual(svc_reload.voice_cfg.vad_threshold, 0.55)

            # Context update + SSE stream + inject + ack
            ctx_res = client.post(
                "/api/voice/context",
                json={"active": True, "wakeWord": "armory", "biasPhrases": ["Low Bar Squat"], "readback": True},
            )
            self.assertEqual(ctx_res.status_code, 200)
            self.assertTrue(ctx_res.get_json()["status"]["contextActive"])

            svc.voice._stop_event.clear()
            stream = svc.voice.subscribe_sse()
            first_frame = next(stream).decode("utf-8")
            self.assertIn('"type":"status"', first_frame)

            inj_res = client.post("/api/voice/inject", json={"transcript": "Armory 225 for 8"})
            self.assertEqual(inj_res.status_code, 200)
            self.assertTrue(inj_res.get_json()["entry"]["emitted"])

            second_frame = next(stream).decode("utf-8")
            self.assertIn('"type":"transcript"', second_frame)
            self.assertIn("Armory 225 for 8", second_frame)
            stream.close()

            chimes: list[str] = []
            svc.voice._chime_fn = lambda kind: chimes.append(kind) or True

            # Default setCommitMode is "voice": logged sets speak at +10% speed (no chime)
            self.assertEqual(svc.voice.cfg.set_commit_mode, "voice")
            self.assertNotEqual(
                rv._NeuralTtsSynthesizer._cache_key("50 for 10, check", "kokoro:am_michael", speed=1.0),
                rv._NeuralTtsSynthesizer._cache_key("50 for 10, check", "kokoro:am_michael", speed=1.10),
            )

            speed_calls: list[tuple[str, float]] = []
            orig_speak_conf = svc.voice.speak_confirmation

            def _spy_speak(text: str, *, speed: float = 1.0) -> bool:
                speed_calls.append((text, speed))
                return orig_speak_conf(text, speed=speed)

            svc.voice.speak_confirmation = _spy_speak  # type: ignore[method-assign]
            try:
                ack_res = client.post(
                    "/api/voice/ack",
                    json={
                        "armed": False,
                        "speech": "225 for 8, got it",
                        "text": "✓ 1 Low Bar Squat · 225 lb × 8",
                        "kind": "ok",
                    },
                )
                self.assertEqual(ack_res.status_code, 200)
                ack_json = ack_res.get_json()
                self.assertTrue(ack_json["spoke"])
                self.assertFalse(ack_json["chime"])
                self.assertEqual(chimes, [])
                self.assertEqual(spoken, ["225 for 8, got it"])

                st = client.get("/api/voice/status").get_json()
                self.assertEqual(st["recent"][0]["ackText"], "✓ 1 Low Bar Squat · 225 lb × 8")
                self.assertIn("ttsDevice", st)
                self.assertEqual(st["setCommitMode"], "voice")

                # Errors and non-set commands speak at 1.0x speed
                err_res = client.post(
                    "/api/voice/ack",
                    json={"armed": False, "speech": "Didn't catch that", "text": "Didn’t catch “blah”", "kind": "warn"},
                )
                self.assertEqual(err_res.status_code, 200)
                self.assertTrue(err_res.get_json()["spoke"])
                self.assertFalse(err_res.get_json()["chime"])

                act_res = client.post(
                    "/api/voice/ack",
                    json={"armed": False, "speech": "Rest skipped", "text": "Rest timer skipped", "kind": "info"},
                )
                self.assertEqual(act_res.status_code, 200)
                self.assertTrue(act_res.get_json()["spoke"])
                self.assertFalse(act_res.get_json()["chime"])
                self.assertEqual(spoken, ["225 for 8, got it", "Didn't catch that", "Rest skipped"])
                self.assertEqual(
                    speed_calls,
                    [("225 for 8, got it", 1.10), ("Didn't catch that", 1.0), ("Rest skipped", 1.0)],
                )
            finally:
                svc.voice.speak_confirmation = orig_speak_conf  # type: ignore[method-assign]

            # Per-ack setCommitMode="chime" override plays commit chime without speaking
            ack_ovr = client.post(
                "/api/voice/ack",
                json={
                    "armed": False,
                    "speech": "185 for 10, check",
                    "text": "✓ 1 Low Bar Squat · 185 lb × 10",
                    "kind": "ok",
                    "setCommitMode": "chime",
                },
            )
            self.assertEqual(ack_ovr.status_code, 200)
            self.assertTrue(ack_ovr.get_json()["spoke"])
            self.assertTrue(ack_ovr.get_json()["chime"])
            self.assertEqual(chimes, ["commit"])
            self.assertEqual(len(spoken), 3)

            # Switching config -> setCommitMode="chime" & ttsVoice="kokoro:am_michael" persists & defaults to chime
            vc_res = client.post("/api/voice/config", json={"setCommitMode": "chime", "ttsVoice": "kokoro:am_michael"})
            self.assertEqual(vc_res.status_code, 200)
            self.assertEqual(vc_res.get_json()["config"]["setCommitMode"], "chime")
            self.assertEqual(vc_res.get_json()["config"]["ttsVoice"], "kokoro:am_michael")
            st2 = client.get("/api/voice/status").get_json()
            self.assertEqual(st2["setCommitMode"], "chime")
            self.assertEqual(st2["ttsVoice"], "kokoro:am_michael")

            svc.voice._last_commit_chime_mono = 0.0
            ack_c = client.post(
                "/api/voice/ack",
                json={
                    "armed": False,
                    "speech": "135 for 12, got it",
                    "text": "✓ 2 Low Bar Squat · 135 lb × 12",
                    "kind": "ok",
                },
            )
            self.assertTrue(ack_c.get_json()["spoke"])
            self.assertTrue(ack_c.get_json()["chime"])
            self.assertEqual(chimes, ["commit", "commit"])
            err_still = client.post(
                "/api/voice/ack",
                json={"armed": False, "speech": "Need weight and reps", "text": "Need weight", "kind": "warn"},
            )
            self.assertTrue(err_still.get_json()["spoke"])
            self.assertFalse(err_still.get_json()["chime"])
            self.assertEqual(spoken[-1], "Need weight and reps")

            # Commit chime PCM loader yields crisp normalized mono float32 audio (0.15s..0.55s)
            chime_pcm, chime_sr = rv._load_commit_chime_pcm()
            self.assertGreater(chime_sr, 8000)
            self.assertGreaterEqual(len(chime_pcm) / float(chime_sr), 0.15)
            self.assertLessEqual(len(chime_pcm) / float(chime_sr), 0.55)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_speaker_padding_and_dual_mic_ab_tracker_endpoints(self) -> None:
        # 1. Speaker PCM padding & peak normalization prevents clipping
        tone = 0.25 * np.sin(2.0 * np.pi * 440.0 * np.linspace(0, 0.5, 12_000, endpoint=False, dtype=np.float32))
        padded = rv.prepare_speaker_pcm(tone, src_sr=24_000, dst_sr=48_000, dst_ch=2, lead_ms=420, tail_ms=300, target_peak=0.84)
        self.assertEqual(padded.ndim, 2)
        self.assertEqual(padded.shape[1], 2)
        expected_min = int(round(48_000 * (0.42 + 0.50 + 0.30)))
        self.assertGreaterEqual(padded.shape[0], expected_min - 8)
        self.assertLessEqual(float(np.max(np.abs(padded))), 0.85)
        self.assertLess(float(np.max(np.abs(padded[:10_000]))), 0.01)
        self.assertAlmostEqual(float(np.max(np.abs(padded[-10_000:]))), 0.0, places=5)

        # 2. A/B Tracker pairing, missed-wake raw attachment, metrics, adjudication, shootout runs, and persistence
        tmp = Path(tempfile.mkdtemp(prefix="armory_ab_test_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp)
            app = ac.create_app(svc)
            client = app.test_client()
            t0 = 1_763_600_000_000

            # Trial 1: Both match within 4.5s
            client.post("/api/voice/ab/sample", json={
                "source": "mic", "tsMs": t0, "transcript": "Armory 225 for 8",
                "matched": True, "intentKey": "log:225:8", "intentLabel": "225 × 8", "hasWake": True, "station": "Barbell Bench Press", "executed": True,
            })
            res1 = client.post("/api/voice/ab/sample", json={
                "source": "room", "tsMs": t0 + 900, "transcript": "Armory 225 for 8",
                "matched": True, "intentKey": "log:225:8", "intentLabel": "225 × 8", "hasWake": True, "station": "Barbell Bench Press", "executed": False,
            }).get_json()
            self.assertEqual(res1["trial"]["outcome"], "both_match")

            # Trial 2: Room catches command while Phone misses
            client.post("/api/voice/ab/sample", json={
                "source": "room", "tsMs": t0 + 20_000, "transcript": "Armory skip rest",
                "matched": True, "intentKey": "rest_skip", "intentLabel": "Skip rest", "hasWake": True, "station": "Barbell Bench Press", "executed": True,
            })
            res2 = client.post("/api/voice/ab/sample", json={
                "source": "mic", "tsMs": t0 + 20_400, "transcript": "armory ...",
                "matched": False, "intentKey": "none", "intentLabel": "Unmatched", "hasWake": True, "station": "Barbell Bench Press", "executed": False,
            }).get_json()
            self.assertEqual(res2["trial"]["outcome"], "room_only")

            # Trial 3: Phone catches, Room missed wake (raw transcript attached from recent_transcripts)
            svc.voice.recent_transcripts.appendleft({
                "id": 99, "tsMs": t0 + 40_200, "transcript": "225 for 8", "wakeMatched": False, "emitted": False, "latencyMs": 950, "ackText": "",
            })
            res3 = client.post("/api/voice/ab/sample", json={
                "source": "mic", "tsMs": t0 + 40_000, "transcript": "Armory 225 for 8",
                "matched": True, "intentKey": "log:225:8", "intentLabel": "225 × 8", "hasWake": True, "station": "Smith Machine Row", "executed": True,
            }).get_json()
            self.assertEqual(res3["trial"]["outcome"], "phone_only")
            self.assertEqual(res3["trial"]["room"]["transcript"], "225 for 8")

            # Trial 4: Disagreement adjudicated in Room's favor
            client.post("/api/voice/ab/sample", json={
                "source": "mic", "tsMs": t0 + 60_000, "transcript": "Armory for 6",
                "matched": True, "intentKey": "log:r:6", "intentLabel": "For 6", "hasWake": True, "station": "Smith Machine Row", "executed": True,
            })
            t4 = client.post("/api/voice/ab/sample", json={
                "source": "room", "tsMs": t0 + 61_000, "transcript": "Armory for 8",
                "matched": True, "intentKey": "log:r:8", "intentLabel": "For 8", "hasWake": True, "station": "Smith Machine Row", "executed": False,
            }).get_json()["trial"]
            self.assertEqual(t4["outcome"], "disagree")

            resolved = client.post("/api/voice/ab/resolve", json={"trialId": t4["id"], "winner": "room"}).get_json()
            s = resolved["summary"]
            self.assertEqual(s["totalTrials"], 4)
            self.assertEqual(s["roomWins"], 3)
            self.assertEqual(s["phoneWins"], 2)
            self.assertAlmostEqual(s["roomCatchPct"], 75.0)
            self.assertAlmostEqual(s["phoneCatchPct"], 50.0)
            self.assertAlmostEqual(s["deltaPts"], 25.0)
            self.assertAlmostEqual(s["relativeGainPct"], 50.0)
            self.assertAlmostEqual(s["agreementPct"], 50.0)

            # Save a Guided 10-Phrase Shootout run and verify persistence across service reload
            run_res = client.post("/api/voice/ab/run", json={
                "label": "S330 Walking Desk",
                "phrasesCount": 10,
                "roomIntentPct": 90.0,
                "phoneIntentPct": 60.0,
                "roomWordPct": 93.4,
                "phoneWordPct": 71.2,
                "items": [{"phrase": "Armory 225 for 8", "roomMatch": True, "phoneMatch": False}],
            }).get_json()
            self.assertTrue(run_res["ok"])
            self.assertAlmostEqual(run_res["run"]["deltaPts"], 30.0)

            svc_reload = ac.ArmoryCamService(root_dir=tmp)
            snap = svc_reload.voice.ab.snapshot_dict()
            self.assertEqual(snap["summary"]["totalTrials"], 4)
            self.assertEqual(snap["runs"][0]["label"], "S330 Walking Desk")

            # Reset passive trials while keeping saved shootout runs
            rst = client.post("/api/voice/ab/reset", json={"clearRuns": False}).get_json()
            self.assertEqual(rst["summary"]["totalTrials"], 0)
            self.assertEqual(len(client.get("/api/voice/ab").get_json()["runs"]), 1)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_denon_xml_mv_and_loud_only_ducking(self) -> None:
        self.assertEqual(ha.db_to_denon_mv(-21.0), "MV59")
        self.assertEqual(ha.db_to_denon_mv(-21.5), "MV585")
        self.assertEqual(ha.db_to_denon_mv(-80.0), "MV00")

        sample_xml = """<?xml version="1.0" encoding="utf-8" ?>
        <item>
          <Power><value>ON</value></Power>
          <InputFuncSelect><value>MPLAY</value></InputFuncSelect>
          <SurrMode><value>MULTI CH STEREO               </value></SurrMode>
          <MasterVolume><value>-21.0</value></MasterVolume>
          <Mute><value>off</value></Mute>
        </item>"""
        parsed = ha.parse_denon_status_xml(sample_xml)
        self.assertTrue(parsed["ok"])
        self.assertEqual(parsed["power"], "ON")
        self.assertEqual(parsed["input"], "MPLAY")
        self.assertAlmostEqual(parsed["volumeDb"], -21.0)
        self.assertAlmostEqual(parsed["volumeAbs"], 59.0)
        self.assertFalse(parsed["muted"])
        self.assertEqual(parsed["surround"], "MULTI CH STEREO")

        muted_xml = """<item><Power><value>ON</value></Power><InputFuncSelect><value>MPLAY</value></InputFuncSelect><MasterVolume><value>--</value></MasterVolume><Mute><value>on</value></Mute></item>"""
        parsed_muted = ha.parse_denon_status_xml(muted_xml)
        self.assertTrue(parsed_muted["ok"])
        self.assertIsNone(parsed_muted["volumeDb"])
        self.assertTrue(parsed_muted["muted"])

        # Fake Denon HTTP responder tracking volume + MV commands sent
        state = {"vol": -18.0, "power": "ON", "input": "MPLAY", "cmds": []}

        def fake_denon_get(url: str, _timeout: float) -> tuple[int, bytes]:
            if "formMainZone_MainZoneXmlStatus.xml" in url:
                xml = (
                    f"<item><Power><value>{state['power']}</value></Power>"
                    f"<InputFuncSelect><value>{state['input']}</value></InputFuncSelect>"
                    f"<MasterVolume><value>{state['vol']:.1f}</value></MasterVolume>"
                    f"<Mute><value>off</value></Mute><SurrMode><value>STEREO</value></SurrMode></item>"
                )
                return 200, xml.encode("utf-8")
            if "formiPhoneAppDirect.xml?" in url:
                cmd = url.split("?", 1)[1]
                state["cmds"].append(cmd)
                if cmd.startswith("MV") and cmd[2:].isdigit():
                    raw = cmd[2:]
                    val = float(raw[:2]) + (0.5 if len(raw) == 3 and raw[2] == "5" else 0.0)
                    state["vol"] = round(val - 80.0, 1)
                return 200, b""
            return 404, b""

        cfg = ha.HouseAudioConfig(
            denon_enabled=True,
            denon_host="192.168.1.15",
            denon_duck_enabled=False,
            denon_duck_threshold_db=-20.0,
            denon_duck_drop_db=5.0,
            denon_ramp_steps=3,
            denon_ramp_step_ms=0,
        )
        client = ha.DenonAvrClient(lambda: cfg, http_get=fake_denon_get, sleep_fn=lambda _s: None)

        # 1. Disabled by default -> sends 0 MV commands
        with client.duck_context() as d1:
            self.assertFalse(d1["ducked"])
            self.assertEqual(d1["reason"], "disabled")
        self.assertEqual(state["cmds"], [])

        # 2. Enabled, but current volume (-26.0) is below -20.0 threshold -> sends 0 MV commands
        cfg.denon_duck_enabled = True
        state["vol"] = -26.0
        with client.duck_context() as d2:
            self.assertFalse(d2["ducked"])
            self.assertEqual(d2["reason"], "below_threshold")
        self.assertEqual(state["cmds"], [])

        # 3. Loud (-16.0 >= -20.0) -> ramps smoothly down 5 dB to -21.0 and restores exact -16.0
        state["vol"] = -16.0
        with client.duck_context() as d3:
            self.assertTrue(d3["ducked"])
            self.assertAlmostEqual(state["vol"], -21.0)
        self.assertAlmostEqual(state["vol"], -16.0)
        self.assertGreaterEqual(len(state["cmds"]), 4)
        self.assertEqual(state["cmds"][-1], "MV64")

        # 4. Manual remote volume change (> 1 dB drift) during duck -> must NOT overwrite user's manual level
        state["cmds"].clear()
        state["vol"] = -16.0
        with client.duck_context() as d4:
            self.assertTrue(d4["ducked"])
            self.assertAlmostEqual(state["vol"], -21.0)
            state["vol"] = -12.0  # Dave cranked the knob manually mid-duck
        self.assertAlmostEqual(state["vol"], -12.0)
        self.assertEqual(client.last_duck_info.get("restoreSkipped"), "manual_volume_change")

    def test_house_audio_routing_matrix_and_flask_endpoints(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_ha_test_"))
        try:
            denon_state = {"power": "ON", "input": "MPLAY", "vol": -22.0}
            cube_calls: list[dict[str, object]] = []
            cube_healthy = {"ok": True}

            def fake_denon_get(url: str, _timeout: float) -> tuple[int, bytes]:
                if "formMainZone_MainZoneXmlStatus.xml" in url:
                    xml = (
                        f"<item><Power><value>{denon_state['power']}</value></Power>"
                        f"<InputFuncSelect><value>{denon_state['input']}</value></InputFuncSelect>"
                        f"<MasterVolume><value>{denon_state['vol']:.1f}</value></MasterVolume>"
                        f"<Mute><value>off</value></Mute><SurrMode><value>MULTI CH STEREO</value></SurrMode></item>"
                    )
                    return 200, xml.encode("utf-8")
                return 200, b""

            def fake_cube_get(url: str, _timeout: float) -> tuple[int, bytes]:
                if url.endswith("/health"):
                    if cube_healthy["ok"]:
                        return 200, b'{"ok":true,"pkg":"com.froriep.armoryaudio","port":8767,"playing":false,"streamVol":12,"streamMaxVol":15,"playCount":3}'
                    raise OSError("Cube unreachable")
                return 404, b""

            def fake_cube_post(url: str, body: bytes, _hdrs: dict[str, str] | None, _to: float) -> tuple[int, bytes]:
                cube_calls.append({"url": url, "bytes": len(body), "is_wav": body[:4] == b"RIFF"})
                if not cube_healthy["ok"]:
                    raise OSError("Cube down")
                return 200, b'{"ok":true,"played":true}'

            mgr = ha.HouseAudioManager(
                root_dir=tmp,
                config=ha.HouseAudioConfig(cube_enabled=True, cube_host="192.168.1.99", output_route="auto"),
                allow_network=True,
                denon_http_get=fake_denon_get,
                cube_http_get=fake_cube_get,
                cube_http_post=fake_cube_post,
                sleep_fn=lambda _s: None,
            )

            pcm = 0.3 * np.sin(2.0 * np.pi * 440.0 * np.linspace(0, 0.25, 12_000, endpoint=False, dtype=np.float32))
            # 1. Auto route with Denon ON + MPLAY + Cube healthy -> routes WAV to Cube
            r_cube = mgr.try_route_voice_pcm(pcm, 48_000, kind="tts")
            self.assertTrue(r_cube["handled"])
            self.assertEqual(r_cube["route"], "cube")
            self.assertEqual(len(cube_calls), 1)
            self.assertTrue(cube_calls[0]["is_wav"])
            self.assertIn("mode=overlay", str(cube_calls[0]["url"]))

            # 2. Denon switched away from MPLAY (e.g. CBL/SAT) -> cleanly falls back to S330
            denon_state["input"] = "CBL/SAT"
            r_s330 = mgr.try_route_voice_pcm(pcm, 48_000, kind="tts")
            self.assertFalse(r_s330["handled"])
            self.assertEqual(r_s330["route"], "s330")

            # 3. Forced Cube route fails when Cube POST raises -> cleanly falls back to S330
            denon_state["input"] = "MPLAY"
            mgr.update_config({"outputRoute": "cube"})
            cube_healthy["ok"] = False
            r_fail = mgr.try_route_voice_pcm(pcm, 48_000, kind="tts")
            self.assertFalse(r_fail["handled"])
            self.assertTrue(r_fail["fallback"])

            # 4. AudioMatrixStore persistence & reset
            snap1 = mgr.matrix.record("Spotify", "overlay", status="pass", behavior="Clean mix, zero pause")
            self.assertEqual(snap1["cells"]["Spotify"]["overlay"]["status"], "pass")
            reloaded = ha.AudioMatrixStore(root_dir=tmp)
            self.assertEqual(reloaded.snapshot_dict()["cells"]["Spotify"]["overlay"]["behavior"], "Clean mix, zero pause")
            snap_rst = reloaded.reset()
            self.assertEqual(snap_rst["cells"]["Spotify"]["overlay"]["status"], "untested")

            # 5. Flask API endpoints + dashboard UI + SFX path-traversal guard
            svc = ac.ArmoryCamService(root_dir=tmp)
            svc.house_audio.denon._http_get = fake_denon_get
            svc.house_audio.cube._http_get = fake_cube_get
            svc.house_audio.cube._http_post = fake_cube_post
            cube_healthy["ok"] = True
            app = ac.create_app(svc)
            client = app.test_client()

            dash = client.get("/").get_data(as_text=True)
            self.assertIn("House Audio (Denon AVR-3313CI + Fire TV Cube Mixer)", dash)
            self.assertIn("haDenonPill", dash)
            self.assertNotIn("haMatrixTable", dash)

            st_res = client.get("/api/audio/status")
            self.assertEqual(st_res.status_code, 200)
            st_json = st_res.get_json()
            self.assertTrue(st_json["denon"]["ok"])
            self.assertFalse(st_json["config"]["denonDuckEnabled"])

            cfg_res = client.post(
                "/api/audio/config",
                json={"cubeEnabled": True, "cubeHost": "192.168.1.99", "outputRoute": "auto", "denonDuckEnabled": False},
            )
            self.assertEqual(cfg_res.status_code, 200)
            self.assertEqual(cfg_res.get_json()["config"]["cubeHost"], "192.168.1.99")

            svc_reload = ac.ArmoryCamService(root_dir=tmp)
            self.assertEqual(svc_reload.house_audio_cfg.cube_host, "192.168.1.99")
            self.assertEqual(svc_reload.house_audio_cfg.output_route, "auto")

            tp_res = client.post(
                "/api/audio/test-play",
                json={"kind": "pr_fanfare", "mode": "takeover", "target": "cube"},
            )
            self.assertEqual(tp_res.status_code, 200)
            self.assertEqual(tp_res.get_json()["route"], "cube")

            mx_res = client.post(
                "/api/audio/matrix",
                json={"app": "YouTube", "mode": "duck", "status": "warn", "behavior": "Paused briefly"},
            )
            self.assertEqual(mx_res.status_code, 200)
            self.assertEqual(mx_res.get_json()["matrix"]["cells"]["YouTube"]["duck"]["status"], "warn")

            # Traversal protection on SFX route
            bad1 = client.get("/api/audio/sfx/../config.json")
            self.assertIn(bad1.status_code, (400, 404))
            bad2 = client.get("/api/audio/sfx/%2e%2e%2fconfig.json")
            self.assertIn(bad2.status_code, (400, 404))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_display_voice_parser_controller_and_flask_endpoints(self) -> None:
        # 1. Lifting/cardio phrases must NEVER trigger display commands
        for phrase in ("Armory 225 for 8", "Armory check", "Armory skip rest", "Armory replay", "Armory add 10 pounds"):
            self.assertIsNone(dc.parse_display_voice_command(phrase), msg=phrase)

        self.assertEqual(dc.parse_display_voice_command("Armory, open the gym"), {"target": "open_gym", "targets": ["open_gym"], "action": "run", "speech": "", "silent": True})
        self.assertEqual(dc.parse_display_voice_command("Armory, close the gym"), {"target": "close_gym", "targets": ["close_gym"], "action": "run", "speech": "", "silent": True})
        for close_phrase in (
            "Armory, shut down",
            "Armory, close gym",
            "Armory, close up",
            "Armory, clothes the gym",
            "Armory, first the gym",
        ):
            self.assertEqual(
                dc.parse_display_voice_command(close_phrase),
                {"target": "close_gym", "targets": ["close_gym"], "action": "run", "speech": "", "silent": True},
                msg=close_phrase,
            )
        self.assertEqual(
            dc.parse_display_voice_command("Armory, shut down TV"),
            {"target": "tv", "targets": ["tv"], "action": "off", "speech": "TV off"},
        )
        self.assertEqual(dc.parse_display_voice_command("Armory, turn on TV"), {"target": "tv", "targets": ["tv"], "action": "on", "speech": "TV on"})
        self.assertEqual(dc.parse_display_voice_command("Armory, turn on SmartSpin TV"), {"target": "spin", "targets": ["spin"], "action": "on", "speech": "SmartSpin TV on"})
        self.assertEqual(dc.parse_display_voice_command("Armory, turn on TV and SmartSpin TV"), {"target": "multi", "targets": ["tv", "spin"], "action": "on", "speech": "TV and SmartSpin TV on"})
        self.assertEqual(dc.parse_display_voice_command("Armory, turn on TV and wallboard"), {"target": "multi", "targets": ["tv", "wallboard"], "action": "on", "speech": "TV and Wallboard on"})
        self.assertEqual(dc.parse_display_voice_command("Armory, turn off all TVs"), {"target": "all_tvs", "targets": ["tv", "wallboard", "spin"], "action": "off", "speech": "All TVs off"})
        self.assertEqual(dc.parse_display_voice_command("Armory turn off hisense")["action"], "off")
        self.assertEqual(dc.parse_display_voice_command("Armory switch primary to PC")["action"], "hdmi1")
        self.assertEqual(dc.parse_display_voice_command("Armory switch TV to Fire TV")["action"], "hdmi2")
        self.assertEqual(dc.parse_display_voice_command("Armory, turn on Fire TV Cube"), {"target": "cube", "targets": ["cube"], "action": "on", "speech": "Fire TV Cube on"})
        self.assertEqual(dc.parse_display_voice_command("Armory, turn off Fire TV Cube"), {"target": "cube", "targets": ["cube"], "action": "off", "speech": "Fire TV Cube off"})
        self.assertEqual(dc.parse_display_voice_command("Armory, sleep the cube"), {"target": "cube", "targets": ["cube"], "action": "off", "speech": "Fire TV Cube off"})
        self.assertEqual(dc.parse_display_voice_command("Armory, wake up Fire TV Cube"), {"target": "cube", "targets": ["cube"], "action": "on", "speech": "Fire TV Cube on"})
        self.assertEqual(dc.parse_display_voice_command("Armory, switch on Fire TV Cube"), {"target": "cube", "targets": ["cube"], "action": "on", "speech": "Fire TV Cube on"})
        self.assertEqual(dc.parse_display_voice_command("Armory, switch off Fire TV Cube"), {"target": "cube", "targets": ["cube"], "action": "off", "speech": "Fire TV Cube off"})
        self.assertEqual(dc.parse_display_voice_command("Armory, Fire TV Cube home"), {"target": "cube", "targets": ["cube"], "action": "home", "speech": "Fire TV Cube home"})
        self.assertEqual(dc.parse_display_voice_command("Armory, turn on TV and Fire TV Cube"), {"target": "multi", "targets": ["tv", "cube"], "action": "on", "speech": "TV and Fire TV Cube on"})
        self.assertEqual(dc.parse_display_voice_command("Armory sleep wallboard"), {"target": "wallboard", "targets": ["wallboard"], "action": "off", "speech": "Wallboard off"})
        self.assertEqual(dc.parse_display_voice_command("Armory turn off denon")["target"], "avr")
        self.assertEqual(dc.parse_display_voice_command("Armory, play music"), {"target": "music", "targets": ["music"], "action": "play", "speech": "Playing music"})
        self.assertEqual(dc.parse_display_voice_command("Armory, play 90s hip hop music"), {"target": "music", "targets": ["music"], "action": "play:90s hip hop", "speech": "Playing 90s hip hop"})
        self.assertEqual(dc.parse_display_voice_command("Armory, play 90s hits on amazon music"), {"target": "music", "targets": ["music"], "action": "play:90s hits", "speech": "Playing 90s hits"})
        self.assertEqual(dc.parse_display_voice_command("Armory, pause music"), {"target": "music", "targets": ["music"], "action": "pause", "speech": "Music paused"})
        self.assertEqual(dc.parse_display_voice_command("Armory, resume music"), {"target": "music", "targets": ["music"], "action": "resume", "speech": "Resuming music"})
        self.assertEqual(dc.parse_display_voice_command("Armory, next song"), {"target": "music", "targets": ["music"], "action": "next", "speech": "Next track"})
        self.assertEqual(dc.parse_display_voice_command("Armory, previous track"), {"target": "music", "targets": ["music"], "action": "prev", "speech": "Previous track"})
        self.assertIsNone(dc.parse_display_voice_command("Armory play replay video"))
        self.assertEqual(dc.normalize_amazon_music_url("https://music.amazon.com/stations/A3T0EGWSD7I0PD"), "https://music.amazon.com/stations/A3T0EGWSD7I0PD?do=play")
        self.assertEqual(dc.normalize_amazon_music_url("https://music.amazon.com/stations/A3T0EGWSD7I0PD?do=play"), "https://music.amazon.com/stations/A3T0EGWSD7I0PD?do=play")
        station_pool_ids = {sid for _, sid in dc.DEFAULT_AMAZON_MUSIC_HITS_STATIONS}
        picked_first = dc.pick_amazon_music_station("workout music mix")
        self.assertIsNotNone(picked_first)
        self.assertIn(picked_first[1], station_pool_ids)
        for _ in range(10):
            picked_next = dc.pick_amazon_music_station("hits", exclude_id=picked_first[1])
            self.assertIsNotNone(picked_next)
            self.assertNotEqual(picked_next[1], picked_first[1])
        self.assertEqual(dc.pick_amazon_music_station("90s")[1], "A1R9PO9D5RHM1U")
        self.assertEqual(dc.pick_amazon_music_station("classic rock")[1], "A2XEBUI9EJ55OK")
        self.assertIsNone(dc.pick_amazon_music_station("obscure polka accordion"))
        self.assertEqual(dc.normalize_youtube_tv_url("https://music.youtube.com/playlist?list=PL123"), "https://www.youtube.com/playlist?list=PL123")
        self.assertEqual(
            dc.resolve_youtube_music_url(
                "workout music mix",
                http_get=lambda _u, _t: (200, b'<html>"videoId":"ld8nm6rcOm0"</html>'),
            ),
            "https://www.youtube.com/watch?v=ld8nm6rcOm0&list=RDld8nm6rcOm0",
        )
        self.assertTrue(dc.SpinDisplayConfig().auto_denon_dual)
        self.assertEqual(dc.SpinDisplayConfig().primary_denon_monitor, "1")

        # 2. Controller: Primary ADB discrete keyevents + Roku ECP + Denon + Wallboard + Open/Close Gym
        adb_cmds: list[list[str]] = []

        def fake_runner(cmd: list[str], _timeout: float) -> tuple[int, str, str]:
            adb_cmds.append(cmd)
            if "devices" in cmd:
                return 0, "List of devices attached\n192.168.1.230:5555\tdevice\n192.168.1.151:5555\tdevice\n", ""
            if "ro.product.model" in cmd:
                return 0, "AFTGAZL\n", ""
            if "dumpsys" in cmd and "power" in cmd:
                return 0, "  mWakefulness=Awake\nDisplay Power: state=ON\n", ""
            return 0, "connected", ""

        fake_adb = ac.FireTvAdbController(adb_bin="adb", runner=fake_runner, settle_sec=0.0)
        denon_cmds: list[str] = []

        def fake_denon_get(url: str, _to: float) -> tuple[int, bytes]:
            if "formiPhoneAppDirect.xml?" in url:
                denon_cmds.append(url.split("?", 1)[1])
                return 200, b""
            return 404, b""

        roku_posts: list[str] = []
        denon_posts: list[tuple[str, bytes]] = []
        mock_denon_video = {"serve_html": False}
        mock_roku_power = {"mode": "Ready"}

        def fake_ctrl_get(url: str, _to: float) -> tuple[int, bytes]:
            if mock_denon_video["serve_html"] and "d_video.asp" in url:
                return 200, b'<FORM name="video"><INPUT type="radio" name="radioMonitorOut" value="AUTO" checked><INPUT type="radio" name="radioVideoConvMode" value="OFF" checked></FORM>'
            if "192.168.1.88:8060/query/device-info" in url:
                return 200, f"<device-info><power-mode>{mock_roku_power['mode']}</power-mode></device-info>".encode("ascii")
            if "youtube.com/results" in url:
                return 200, b'{"videoId":"ld8nm6rcOm0"}'
            return 404, b""

        def fake_ctrl_post(url: str, body: bytes, _hdrs: dict[str, str] | None, _to: float) -> tuple[int, bytes]:
            if "192.168.1.88:8060" in url:
                roku_posts.append(url)
            else:
                denon_posts.append((url, body))
            return 200, b""

        wb_calls: list[str] = []
        lights_calls: list[str] = []
        ha_cfg = ha.HouseAudioConfig(denon_enabled=True, denon_host="192.168.1.15")
        denon_cli = ha.DenonAvrClient(lambda: ha_cfg, http_get=fake_denon_get, sleep_fn=lambda _s: None)
        ctrl = dc.GymDisplayController(
            config=dc.GymDisplaysConfig(
                primary=dc.PrimaryDisplayConfig(host="192.168.1.230", mac="bc:09:b9:e7:35:26"),
                spin=dc.SpinDisplayConfig(host="192.168.1.88", auto_denon_dual=True),
            ),
            adb_controller=fake_adb,
            denon_client=denon_cli,
            wake_wallboard_fn=lambda force=True: (wb_calls.append("wake"), {"ok": True, "message": "Wallboard on"})[1],
            ensure_wallboard_fn=lambda: (wb_calls.append("ensure"), {"ok": True, "message": "Wallboard on"})[1],
            sleep_wallboard_fn=lambda: (wb_calls.append("sleep"), {"ok": True, "message": "Wallboard off"})[1],
            lights_on_fn=lambda: (lights_calls.append("on"), {"ok": True, "target": "lights", "action": "on"})[1],
            http_get=fake_ctrl_get,
            http_post=fake_ctrl_post,
            sleep_fn=lambda _s: None,
            allow_network=False,
        )

        self.assertEqual(dc.resolve_hdmi_keyevent("com.mediatek.tis/.HdmiInputService/HW2", "243"), "243")
        self.assertEqual(dc.resolve_hdmi_keyevent("com.mediatek.tis/.HdmiInputService/HW3", "244"), "244")
        self.assertTrue(ctrl.execute("primary", "on")["ok"])
        self.assertTrue(any(c[-3:] == ["input", "keyevent", "224"] for c in adb_cmds))
        self.assertTrue(ctrl.execute("primary", "off")["ok"])
        self.assertTrue(any(c[-3:] == ["input", "keyevent", "223"] for c in adb_cmds))
        self.assertTrue(ctrl.execute("primary", "hdmi1")["ok"])
        self.assertTrue(any(c[-3:] == ["input", "keyevent", "243"] for c in adb_cmds))
        self.assertFalse(any("android.media.tv/passthrough/" in " ".join(c) for c in adb_cmds))
        denon_cmds.clear()
        self.assertTrue(ctrl.execute("tv", "hdmi2")["ok"])
        self.assertTrue(any(c[-3:] == ["input", "keyevent", "244"] for c in adb_cmds))
        # SmartSpin is Ready (OFF), so tv:hdmi2 syncs Denon to Monitor 1 automatically
        self.assertIn("VSMONI1", denon_cmds)

        mock_roku_power["mode"] = "PowerOn"
        denon_cmds.clear()
        self.assertTrue(ctrl.sync_denon_monitor_for_spin()["ok"])
        self.assertIn("VSMONIAUTO", denon_cmds)
        mock_roku_power["mode"] = "Ready"

        # Test Roku ECP + Denon VSMONIAUTO / VSMONI1 fallback
        self.assertTrue(ctrl.execute("spin", "on")["ok"])
        self.assertEqual(roku_posts, ["http://192.168.1.88:8060/keypress/PowerOn", "http://192.168.1.88:8060/keypress/InputHDMI1"])
        self.assertIn("VSMONIAUTO", denon_cmds)

        self.assertTrue(ctrl.execute("spin", "off")["ok"])
        self.assertEqual(roku_posts[-1], "http://192.168.1.88:8060/keypress/PowerOff")
        self.assertIn("VSMONI1", denon_cmds)

        # Also verify Denon AVR-3313CI s_video.asp read-before-write preserves unrelated fields
        mock_denon_video["serve_html"] = True
        m_res = ctrl.execute("avr", "monitor1")
        self.assertTrue(m_res["ok"])
        self.assertEqual(m_res["via"], "s_video.asp")
        self.assertEqual(len(denon_posts), 1)
        self.assertIn(b"radioMonitorOut=1", denon_posts[0][1])
        self.assertIn(b"radioVideoConvMode=OFF", denon_posts[0][1])

        self.assertTrue(ctrl.execute("wallboard", "on")["ok"])
        self.assertTrue(ctrl.execute("wallboard", "off")["ok"])
        self.assertEqual(wb_calls, ["wake", "sleep"])

        # Open Gym & Close Gym macros: never launch Amazon Music or YouTube, turn on TVs + Fire TV + Denon + Lights
        ctrl.update_config({
            "openGymPlayMusic": True,
            "openGymMusicProvider": "youtube",
            "openGymMusicUrl": "https://music.youtube.com/playlist?list=PLgym99",
        })
        self.assertFalse(ctrl.get_config().open_gym_play_music)
        adb_cmds.clear()
        denon_cmds.clear()
        roku_posts.clear()
        wb_calls.clear()
        lights_calls.clear()
        og = ctrl.execute("open_gym", "run")
        self.assertTrue(og["ok"])
        self.assertEqual(og["message"], "Gym opened (TVs, Fire TV, Denon, Lights)")
        self.assertNotIn("music", og["results"])
        self.assertIn("PWON", denon_cmds)
        self.assertIn("SIMPLAY", denon_cmds)
        self.assertIn("MSMCH%20STEREO", denon_cmds)
        self.assertEqual(wb_calls, ["ensure"])
        self.assertEqual(lights_calls, ["on"])
        self.assertIn("http://192.168.1.88:8060/keypress/PowerOn", roku_posts)
        self.assertIn("http://192.168.1.88:8060/keypress/InputHDMI1", roku_posts)
        self.assertTrue(any("192.168.1.230:5555" in c and c[-3:] == ["input", "keyevent", "244"] for c in adb_cmds))
        self.assertFalse(any(dc.YOUTUBE_TV_PACKAGE in " ".join(c) or dc.AMAZON_MUSIC_PACKAGE in " ".join(c) for c in adb_cmds))

        # Open Gym also ignores Amazon Music even if configured, and wakes Cube when asleep
        ctrl.update_config({"openGymMusicProvider": "amazon_music", "openGymMusicUrl": "https://music.amazon.com/stations/A3T0EGWSD7I0PD"})
        asleep_cmds: list[list[str]] = []

        def asleep_cube_runner(cmd: list[str], _timeout: float) -> tuple[int, str, str]:
            asleep_cmds.append(cmd)
            if "devices" in cmd:
                return 0, "List of devices attached\n192.168.1.151:5555\tdevice\n", ""
            if "dumpsys" in cmd and "power" in cmd:
                return 0, "  mWakefulness=Asleep\nDisplay Power: state=OFF\n", ""
            return 0, "connected", ""

        cube_wake_ctrl = dc.GymDisplayController(
            config=dc.GymDisplaysConfig(
                primary=dc.PrimaryDisplayConfig(enabled=False, host=""),
                spin=dc.SpinDisplayConfig(enabled=False, host=""),
            ),
            adb_controller=ac.FireTvAdbController(adb_bin="adb", runner=asleep_cube_runner, settle_sec=0.0),
            lights_on_fn=lambda: {"ok": True, "target": "lights", "action": "on"},
            sleep_fn=lambda _s: None,
            allow_network=False,
        )
        og_wake = cube_wake_ctrl.execute("open_gym", "run")
        self.assertTrue(og_wake["ok"])
        self.assertFalse(og_wake["results"]["cube"]["alreadyReady"])
        self.assertTrue(og_wake["results"]["cube"]["switched"])
        self.assertTrue(any("192.168.1.151:5555" in c and c[-3:] == ["input", "keyevent", "224"] for c in asleep_cmds))
        self.assertFalse(any(dc.AMAZON_MUSIC_PACKAGE in " ".join(c) or dc.YOUTUBE_TV_PACKAGE in " ".join(c) for c in asleep_cmds))

        # Idempotency: when Main TV, SmartSpin, Fire TV Cube, Denon, and Wallboard are ALREADY ON, Open Gym skips redundant power/input cmds
        ready_adb_cmds: list[list[str]] = []

        def already_ready_runner(cmd: list[str], _timeout: float) -> tuple[int, str, str]:
            ready_adb_cmds.append(cmd)
            if "devices" in cmd:
                return 0, "List of devices attached\n192.168.1.230:5555\tdevice\n192.168.1.151:5555\tdevice\n192.168.1.204:5555\tdevice\n", ""
            joined = " ".join(cmd)
            if "dumpsys tv_input" in joined:
                return 0, (
                    "  inputId: com.mediatek.tis/.HdmiInputService/HW2\n"
                    "  com.mediatek.tis/.HdmiInputService/HW1\n"
                    "  com.mediatek.tis/.HdmiInputService/HW2\n"
                ), ""
            if "dumpsys" in joined and "power" in joined:
                return 0, (
                    "  mWakefulness=Awake\nDisplay Power: state=ON\n"
                    "---ACT---\n"
                    "  mResumedActivity: ActivityRecord{abc com.froriep.armorywallboard/.WallboardActivity}\n"
                ), ""
            return 0, "connected", ""

        ready_adb = ac.FireTvAdbController(adb_bin="adb", runner=already_ready_runner, settle_sec=0.0)
        wb_cfg_ready = ac.WallboardConfig(enabled=True, fire_tv_host="192.168.1.204", display_client="armory")
        ready_denon_cmds: list[str] = []
        ready_roku_posts: list[str] = []
        ready_lights_calls: list[str] = []

        def ready_denon_get(url: str, _to: float) -> tuple[int, bytes]:
            if "formMainZone_MainZoneXmlStatus.xml" in url:
                return 200, b"<item><Power><value>ON</value></Power><InputFuncSelect><value>MPLAY</value></InputFuncSelect></item>"
            if "d_video.asp" in url:
                return 200, b'<FORM name="video"><INPUT type="radio" name="radioMonitorOut" value="AUTO" checked></FORM>'
            if "formiPhoneAppDirect.xml?" in url:
                ready_denon_cmds.append(url.split("?", 1)[1])
                return 200, b""
            return 404, b""

        def ready_ctrl_get(url: str, _to: float) -> tuple[int, bytes]:
            if "192.168.1.88:8060/query/device-info" in url:
                return 200, b"<device-info><power-mode>PowerOn</power-mode></device-info>"
            if "192.168.1.88:8060/query/active-app" in url:
                return 200, b'<active-app><app id="tvinput.hdmi1">HDMI 1</app></active-app>'
            return ready_denon_get(url, _to)

        def ready_ctrl_post(url: str, _b: bytes, _h: dict[str, str] | None, _to: float) -> tuple[int, bytes]:
            if "192.168.1.88:8060" in url:
                ready_roku_posts.append(url)
            return 200, b""

        ready_denon = ha.DenonAvrClient(lambda: ha_cfg, http_get=ready_denon_get, sleep_fn=lambda _s: None)
        ready_ctrl = dc.GymDisplayController(
            config=dc.GymDisplaysConfig(
                primary=dc.PrimaryDisplayConfig(host="192.168.1.230", mac="bc:09:b9:e7:35:26"),
                spin=dc.SpinDisplayConfig(host="192.168.1.88", auto_denon_dual=True),
            ),
            adb_controller=ready_adb,
            denon_client=ready_denon,
            ensure_wallboard_fn=lambda: ready_adb.ensure_awake_and_launched(wb_cfg_ready, "http://192.168.1.152:8766/wallboard"),
            lights_on_fn=lambda: (ready_lights_calls.append("on"), {"ok": True, "target": "lights", "action": "on"})[1],
            http_get=ready_ctrl_get,
            http_post=ready_ctrl_post,
            sleep_fn=lambda _s: None,
            allow_network=False,
        )
        og_ready = ready_ctrl.execute("open_gym", "run")
        self.assertTrue(og_ready["ok"])
        self.assertEqual(og_ready["message"], "Gym opened (TVs, Fire TV, Denon, Lights)")
        for key in ("tv", "spin", "wallboard", "cube", "avr"):
            self.assertTrue(og_ready["results"][key]["alreadyReady"], msg=key)
            self.assertFalse(og_ready["results"][key]["switched"], msg=key)
        self.assertEqual(ready_denon_cmds, [])
        self.assertEqual(ready_roku_posts, [])
        self.assertEqual(ready_lights_calls, ["on"])
        self.assertFalse(any("keyevent" in " ".join(c) or "am start" in " ".join(c) for c in ready_adb_cmds))

        adb_cmds.clear()
        self.assertTrue(ctrl.execute("cube", "on")["ok"])
        self.assertTrue(any("192.168.1.151:5555" in c and c[-3:] == ["input", "keyevent", "224"] for c in adb_cmds))
        self.assertFalse(any("192.168.1.151:5555" in c and c[-3:] == ["input", "keyevent", "26"] for c in adb_cmds))
        self.assertTrue(ctrl.execute("cube", "off")["ok"])
        self.assertTrue(any("192.168.1.151:5555" in c and c[-3:] == ["input", "keyevent", "127"] for c in adb_cmds))
        self.assertTrue(any("192.168.1.151:5555" in c and c[-3:] == ["input", "keyevent", "223"] for c in adb_cmds))
        self.assertTrue(ctrl.execute("cube", "home")["ok"])
        self.assertTrue(any("192.168.1.151:5555" in c and c[-3:] == ["input", "keyevent", "3"] for c in adb_cmds))
        cube_probe = ctrl.probe_cube()
        self.assertTrue(cube_probe["ok"])
        self.assertEqual(cube_probe["model"], "AFTGAZL")
        self.assertEqual(cube_probe["wakefulness"], "Awake")
        self.assertEqual(cube_probe["displayPower"], "ON")

        adb_cmds.clear()
        denon_cmds.clear()
        roku_posts.clear()
        wb_calls.clear()
        cg = ctrl.execute("close_gym", "run")
        self.assertTrue(cg["ok"])
        self.assertTrue(any("192.168.1.151:5555" in c and c[-3:] == ["input", "keyevent", "127"] for c in adb_cmds))
        self.assertTrue(any("192.168.1.151:5555" in c and c[-3:] == ["input", "keyevent", "223"] for c in adb_cmds))
        self.assertIn("PWSTANDBY", denon_cmds)
        self.assertNotIn("VSMONI1", denon_cmds)
        self.assertIn("http://192.168.1.88:8060/keypress/PowerOff", roku_posts)
        self.assertEqual(wb_calls, ["sleep"])

        # Standalone voice/API music control still works (Amazon Music random Hits station + explicit YouTube)
        ctrl.update_config({"openGymMusicProvider": "amazon_music", "openGymMusicUrl": "", "openGymMusicQuery": "workout music mix"})
        adb_cmds.clear()
        m1 = ctrl.execute("music", "play")
        self.assertTrue(m1["ok"])
        self.assertEqual(m1["provider"], "amazon_music")
        self.assertEqual(m1["mode"], "station")
        self.assertIn(m1["stationId"], station_pool_ids)
        self.assertTrue(any(f"https://music.amazon.com/stations/{m1['stationId']}?do=play" in " ".join(c) and dc.AMAZON_MUSIC_PACKAGE in " ".join(c) and "192.168.1.151:5555" in c for c in adb_cmds))
        self.assertFalse(any(dc.YOUTUBE_TV_PACKAGE in " ".join(c) for c in adb_cmds))

        adb_cmds.clear()
        m2 = ctrl.execute("music", "play")
        self.assertTrue(m2["ok"])
        self.assertEqual(m2["provider"], "amazon_music")
        self.assertIn(m2["stationId"], station_pool_ids)
        self.assertNotEqual(m2["stationId"], m1["stationId"])

        # Genre query & custom Amazon station URL on Cube
        adb_cmds.clear()
        m_90s = ctrl.execute("music", "play:90s")
        self.assertTrue(m_90s["ok"])
        self.assertEqual(m_90s["stationId"], "A1R9PO9D5RHM1U")
        self.assertTrue(any("https://music.amazon.com/stations/A1R9PO9D5RHM1U?do=play" in " ".join(c) and dc.AMAZON_MUSIC_PACKAGE in " ".join(c) for c in adb_cmds))

        adb_cmds.clear()
        ctrl.update_config({"openGymMusicUrl": "https://music.amazon.com/stations/A3T0EGWSD7I0PD"})
        m_amz_url = ctrl.execute("music", "play")
        self.assertTrue(m_amz_url["ok"])
        self.assertEqual(m_amz_url["mode"], "url")
        self.assertTrue(any("https://music.amazon.com/stations/A3T0EGWSD7I0PD?do=play" in " ".join(c) and dc.AMAZON_MUSIC_PACKAGE in " ".join(c) for c in adb_cmds))

        # Explicit YouTube provider fallback still works for YouTube mix queries
        adb_cmds.clear()
        denon_cmds.clear()
        ctrl.update_config({"openGymMusicProvider": "youtube", "openGymMusicUrl": ""})
        m_play = ctrl.execute("music", "play:90s hip hop")
        self.assertTrue(m_play["ok"])
        self.assertIn("PWON", denon_cmds)
        self.assertIn("MSMCH%20STEREO", denon_cmds)
        self.assertTrue(any("ld8nm6rcOm0" in " ".join(c) and "192.168.1.151:5555" in c for c in adb_cmds))
        ctrl.update_config({"openGymMusicProvider": "amazon_music"})
        self.assertTrue(ctrl.execute("music", "next")["ok"])
        self.assertTrue(any("keyevent 87" in " ".join(c) for c in adb_cmds))
        self.assertTrue(ctrl.execute("music", "pause")["ok"])

        # 3. RoomVoiceService local command interception + Flask display endpoints
        tmp = Path(tempfile.mkdtemp(prefix="armory_disp_test_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp, adb_controller=fake_adb)
            svc.displays = ctrl
            spoken_msgs: list[str] = []
            svc.voice._speak_fn = lambda txt: (spoken_msgs.append(txt), True)[1]
            app = ac.create_app(svc)
            client = app.test_client()

            dash = client.get("/").get_data(as_text=True)
            self.assertIn("Gym Displays &amp; Discrete Power Control", dash)
            self.assertIn("vxRoomCmdReadback", dash)
            self.assertIn("dpPrimHost", dash)
            self.assertIn("dpSpinHost", dash)
            self.assertIn("dpCubeHost", dash)
            self.assertIn('data-dpact="open_gym:run"', dash)
            self.assertNotIn("dpOpenMusic", dash)
            self.assertNotIn("dpMusicProvider", dash)
            self.assertNotIn("dpMusicUrl", dash)
            self.assertNotIn("dpMusicQuery", dash)
            self.assertIn('data-dpact="cube:on"', dash)
            self.assertIn('data-dpact="cube:off"', dash)
            self.assertIn('data-dpact="cube:home"', dash)
            self.assertIn("dpProbeCubeBtn", dash)

            svc.voice._stop_event.clear()
            stream = svc.voice.subscribe_sse()
            _init_frame = next(stream)

            # Display voice command handled locally — must NOT emit to Pixel SSE
            disp_evt = svc.voice.inject_transcript("Armory, turn on SmartSpin TV")
            self.assertTrue(disp_evt["localHandled"])
            self.assertIn("SmartSpin TV on", disp_evt["ackText"])

            # Open gym & Close gym handled locally, silently (zero TTS confirmation)
            spoken_msgs.clear()
            svc.voice.set_context(active=True, readback=True)
            open_evt = svc.voice.inject_transcript("Armory, open the gym")
            self.assertTrue(open_evt["localHandled"])
            self.assertIn("Gym opened", open_evt["ackText"])
            self.assertEqual(spoken_msgs, [])

            close_evt = svc.voice.inject_transcript("Armory, close the gym")
            self.assertTrue(close_evt["localHandled"])
            self.assertEqual(close_evt["ackText"], "✓ Gym closed")
            self.assertEqual(spoken_msgs, [])

            # roomCommandReadback=False silences room/TV voice replies while workout readback stays enabled
            cfg_rc = client.post("/api/voice/config", json={"roomCommandReadback": False})
            self.assertEqual(cfg_rc.status_code, 200)
            self.assertFalse(cfg_rc.get_json()["config"]["roomCommandReadback"])
            self.assertFalse(client.get("/api/voice/status").get_json()["roomCommandReadback"])
            spoken_msgs.clear()
            quiet_tv = svc.voice.inject_transcript("Armory, turn on SmartSpin TV")
            self.assertTrue(quiet_tv["localHandled"])
            self.assertEqual(spoken_msgs, [])
            client.post("/api/voice/config", json={"roomCommandReadback": True})

            # Compound voice command handled locally
            wb_calls.clear()
            comp_evt = svc.voice.inject_transcript("Armory, turn on TV and wallboard")
            self.assertTrue(comp_evt["localHandled"])
            self.assertIn("TV and Wallboard on", comp_evt["ackText"])
            self.assertEqual(wb_calls, ["wake"])

            # Normal lifting command still emits over Pixel SSE
            lift_evt = svc.voice.inject_transcript("Armory 225 for 8")
            self.assertTrue(lift_evt["emitted"])
            self.assertFalse(lift_evt.get("localHandled", False))
            sse_frame = next(stream).decode("utf-8")
            self.assertIn("Armory 225 for 8", sse_frame)
            self.assertNotIn("SmartSpin", sse_frame)
            stream.close()

            cfg_res = client.post(
                "/api/displays/config",
                json={"spin": {"host": "192.168.1.77", "mac": "aa:bb:cc:dd:ee:ff"}, "openGymMusicProvider": "amazon_music"},
            )
            self.assertEqual(cfg_res.status_code, 200)
            self.assertEqual(cfg_res.get_json()["config"]["spin"]["host"], "192.168.1.77")
            self.assertEqual(cfg_res.get_json()["config"]["openGymMusicProvider"], "amazon_music")

            st_res = client.get("/api/displays/status")
            self.assertEqual(st_res.status_code, 200)
            self.assertEqual(st_res.get_json()["config"]["primary"]["host"], "192.168.1.230")

            act_res = client.post("/api/displays/action", json={"target": "tv", "action": "on"})
            self.assertEqual(act_res.status_code, 200)
            self.assertTrue(act_res.get_json()["ok"])

            cube_act_res = client.post("/api/displays/action", json={"target": "cube", "action": "on"})
            self.assertEqual(cube_act_res.status_code, 200)
            self.assertTrue(cube_act_res.get_json()["ok"])

            cube_st_res = client.get("/api/displays/status?probe=cube")
            self.assertEqual(cube_st_res.status_code, 200)
            self.assertTrue(cube_st_res.get_json()["cube"]["probe"]["ok"])
            self.assertEqual(cube_st_res.get_json()["cube"]["probe"]["model"], "AFTGAZL")

            multi_res = client.post("/api/displays/action", json={"targets": ["tv", "wallboard"], "action": "on"})
            self.assertEqual(multi_res.status_code, 200)
            self.assertTrue(multi_res.get_json()["ok"])

            # Verify dpIdleMin field + /api/displays/config idleSleepSec roundtrip
            self.assertIn("dpIdleMin", dash)
            self.assertIn("dpIdleStatus", dash)
            idle_cfg = client.post("/api/displays/config", json={"idleSleepSec": 1800}).get_json()
            self.assertEqual(idle_cfg["config"]["idleSleepSec"], 1800)
            idle_off = client.post("/api/displays/config", json={"idleSleepSec": 0}).get_json()
            self.assertEqual(idle_off["config"]["idleSleepSec"], 0)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_spin_remote_power_watcher_syncs_denon_monitor_out(self) -> None:
        sim = {"roku_power": "Ready", "denon_power": "ON", "monitor": "AUTO", "posts": []}

        def _http_get(url: str, _timeout: float = 2.0) -> tuple[int, bytes]:
            if ":8060/query/device-info" in url:
                xml = f"<device-info><power-mode>{sim['roku_power']}</power-mode><user-device-name>SmartSpin</user-device-name></device-info>"
                return 200, xml.encode("utf-8")
            if "MainZoneXml" in url:
                xml = (
                    f"<item><Power><value>{sim['denon_power']}</value></Power>"
                    f"<InputFuncSelect><value>MEDIA PLAYER</value></InputFuncSelect>"
                    f"<MasterVolume><value>-20.0</value></MasterVolume><Mute><value>off</value></Mute></item>"
                )
                return 200, xml.encode("utf-8")
            if "/SETUP/VIDEO/d_video.asp" in url:
                checked_auto = " checked" if sim["monitor"] == "AUTO" else ""
                checked_1 = " checked" if sim["monitor"] == "1" else ""
                checked_2 = " checked" if sim["monitor"] == "2" else ""
                html = (
                    f"<form name='video'>"
                    f"<input type='radio' name='radioMonitorOut' value='AUTO'{checked_auto}>"
                    f"<input type='radio' name='radioMonitorOut' value='1'{checked_1}>"
                    f"<input type='radio' name='radioMonitorOut' value='2'{checked_2}>"
                    f"</form>"
                )
                return 200, html.encode("utf-8")
            return 200, b""

        def _http_post(url: str, body: bytes = b"", _headers: Any = None, _timeout: float = 2.0) -> tuple[int, bytes]:
            if "/SETUP/VIDEO/s_video.asp" in url:
                params = urllib.parse.parse_qs(body.decode("ascii"))
                m_val = (params.get("radioMonitorOut") or [""])[0]
                sim["monitor"] = m_val
                sim["posts"].append(m_val)
            return 200, b"ok"

        hcfg = ha.HouseAudioConfig(denon_enabled=True, denon_host="192.168.1.15")
        denon = ha.DenonAvrClient(lambda: hcfg, http_get=_http_get, sleep_fn=lambda _s: None, allow_network=False)
        dcfg = dc.GymDisplaysConfig.from_dict({
            "spin": {"enabled": True, "host": "192.168.1.220", "autoDenonDual": True, "primaryDenonMonitor": "1"},
        })
        ctrl = dc.GymDisplayController(
            config=dcfg,
            denon_client=denon,
            http_get=_http_get,
            http_post=_http_post,
            sleep_fn=lambda _s: None,
            allow_network=False,
        )

        # 1. Initial Ready -> drops Denon from AUTO to Monitor 1
        r1 = ctrl.poll_spin_power_sync(force_recheck_sec=60.0)
        self.assertTrue(r1["ok"])
        self.assertFalse(r1["spinOn"])
        self.assertEqual(sim["monitor"], "1")
        self.assertEqual(sim["posts"], ["1"])

        # 2. Physical Roku remote turns SmartSpin ON -> immediately flips Denon to AUTO (Dual)
        sim["roku_power"] = "PowerOn"
        r2 = ctrl.poll_spin_power_sync(force_recheck_sec=60.0)
        self.assertTrue(r2["ok"])
        self.assertTrue(r2["changed"])
        self.assertTrue(r2["spinOn"])
        self.assertEqual(sim["monitor"], "AUTO")
        self.assertEqual(sim["posts"], ["1", "AUTO"])

        # 3. Steady PowerOn within 60s -> no extra Denon HTTP calls
        r3 = ctrl.poll_spin_power_sync(force_recheck_sec=60.0)
        self.assertTrue(r3["ok"])
        self.assertFalse(r3["changed"])
        self.assertEqual(sim["posts"], ["1", "AUTO"])

        # 4. Physical Roku remote turns SmartSpin OFF -> drops Denon back to Monitor 1 (protects Hisense)
        sim["roku_power"] = "Ready"
        r4 = ctrl.poll_spin_power_sync(force_recheck_sec=60.0)
        self.assertTrue(r4["ok"])
        self.assertTrue(r4["changed"])
        self.assertFalse(r4["spinOn"])
        self.assertEqual(sim["monitor"], "1")
        self.assertEqual(sim["posts"], ["1", "AUTO", "1"])

        # 5. When Denon is in STANDBY, skips without waking Denon
        sim["denon_power"] = "STANDBY"
        sim["roku_power"] = "PowerOn"
        r5 = ctrl.poll_spin_power_sync(force_recheck_sec=60.0)
        self.assertTrue(r5["ok"])
        self.assertTrue(r5["skipped"])
        self.assertEqual(r5["reason"], "denon_standby")
        self.assertEqual(sim["posts"], ["1", "AUTO", "1"])

    def test_display_idle_autosleep_main_tv_and_smartspin(self) -> None:
        # 1. Config defaults, clamping, and zero-disable
        self.assertEqual(dc.GymDisplaysConfig().idle_sleep_sec, 3600)
        self.assertEqual(dc.GymDisplaysConfig.from_dict({"idleSleepSec": 0}).idle_sleep_sec, 0)
        self.assertEqual(dc.GymDisplaysConfig.from_dict({"idleSleepSec": 120}).idle_sleep_sec, 300)
        self.assertEqual(dc.GymDisplaysConfig.from_dict({"idleSleepSec": 99999}).idle_sleep_sec, 28800)
        self.assertEqual(dc.GymDisplaysConfig.from_dict({"idleSleepSec": None}).idle_sleep_sec, 3600)

        # 2. Pure parsers: Roku media-player + ADB activity dump (distinguishes historical audio logs & paused state=2)
        self.assertEqual(dc.parse_roku_media_player('<player state="play"><plugin id="12"/></player>'), {"ok": True, "state": "play"})
        self.assertEqual(dc.parse_roku_media_player('<player state="pause" />'), {"ok": True, "state": "pause"})
        self.assertEqual(dc.parse_roku_media_player('<player state="none" />'), {"ok": True, "state": "none"})

        hist_audio_dump = "\n".join([
            "---PWR---",
            "  mWakefulness=Awake",
            "  mLastUserActivityTime=52965703 (3700000 ms ago)",
            "Display Power: state=ON",
            "---TVIN---",
            "  inputId: com.mediatek.tis/.HdmiInputService/HW2",
            "  com.mediatek.tis/.HdmiInputService/HW2",
            "  com.mediatek.tis/.HdmiInputService/HW3",
            "---ACT---",
            "  mResumedActivity: ActivityRecord{85bbbec u0 com.amazon.tv.inputpreference.service/.PassthroughPlayerActivity}",
            "---MS---",
            "  package=com.amazon.firetv.youtube",
            "  active=true",
            "  state=PlaybackState {state=2, position=100}",
            "---AUD---",
            "  AudioPlaybackConfiguration piid:15 state:idle",
            "11-27 10:45:41:227 player piid:3111 state:started",
        ])
        parsed_idle = dc.parse_adb_activity_dump(hist_audio_dump)
        self.assertTrue(parsed_idle["awake"])
        self.assertAlmostEqual(parsed_idle["user_idle_sec"], 3700.0, places=1)
        self.assertEqual(parsed_idle["active_input"], "com.mediatek.tis/.HdmiInputService/HW2")
        self.assertTrue(parsed_idle["passthrough_active"])
        self.assertFalse(parsed_idle["playing"])

        live_audio_dump = hist_audio_dump.replace(
            "AudioPlaybackConfiguration piid:15 state:idle",
            "AudioPlaybackConfiguration piid:15 state:started",
        )
        self.assertTrue(dc.parse_adb_activity_dump(live_audio_dump)["playing"])

        live_ms_dump = hist_audio_dump.replace("state=2", "state=3")
        self.assertTrue(dc.parse_adb_activity_dump(live_ms_dump)["playing"])

        # 3. End-to-end state machine across HDMI 1 (PC), HDMI 2 (Denon/Cube), and SmartSpin (Roku)
        sim: dict[str, Any] = {
            "primary_awake": True,
            "primary_user_idle_ms": 4_000_000,
            "primary_input": "com.mediatek.tis/.HdmiInputService/HW2",  # HDMI 1 (OptiPlex)
            "primary_passthrough": True,
            "primary_playing": False,
            "pc_idle_sec": 300.0,
            "cube_awake": True,
            "cube_user_idle_ms": 4_000_000,
            "cube_playing": False,
            "denon_power": "OFF",
            "spin_power": "PowerOn",
            "spin_app_id": "tvinput.hdmi1",
            "spin_app_type": "tvin",
            "spin_player": "none",
        }
        adb_cmds: list[list[str]] = []
        roku_posts: list[str] = []
        denon_cmds: list[str] = []

        def fake_runner(cmd: list[str], _timeout: float) -> tuple[int, str, str]:
            adb_cmds.append(cmd)
            if "devices" in cmd:
                return 0, "List of devices attached\n192.168.1.230:5555\tdevice\n192.168.1.151:5555\tdevice\n", ""
            ser = cmd[2] if len(cmd) > 3 and cmd[1] == "-s" else ""
            shell_str = cmd[-1] if cmd else ""
            if "---PWR---" in shell_str:
                if "192.168.1.230" in ser:
                    wake = "Awake" if sim["primary_awake"] else "Asleep"
                    disp = "ON" if sim["primary_awake"] else "OFF"
                    act = "PassthroughPlayerActivity" if sim["primary_passthrough"] else "HomeActivity"
                    ms = "  active=true\n  state=PlaybackState {state=3}" if sim["primary_playing"] else "  active=false"
                    out = "\n".join([
                        "---PWR---",
                        f"  mWakefulness={wake}",
                        f"  mLastUserActivityTime=100 ({sim['primary_user_idle_ms']} ms ago)",
                        f"Display Power: state={disp}",
                        "---TVIN---",
                        f"  inputId: {sim['primary_input']}",
                        "  com.mediatek.tis/.HdmiInputService/HW2",
                        "  com.mediatek.tis/.HdmiInputService/HW3",
                        "---ACT---",
                        f"  mResumedActivity: {act}",
                        "---MS---",
                        ms,
                        "---AUD---",
                        "  AudioPlaybackConfiguration piid:15 state:idle",
                    ])
                    return 0, out, ""
                if "192.168.1.151" in ser:
                    wake = "Awake" if sim["cube_awake"] else "Asleep"
                    disp = "ON" if sim["cube_awake"] else "OFF"
                    ms = "  active=true\n  state=PlaybackState {state=3}" if sim["cube_playing"] else "  active=true\n  state=PlaybackState {state=2}"
                    out = "\n".join([
                        "---PWR---",
                        f"  mWakefulness={wake}",
                        f"  mLastUserActivityTime=200 ({sim['cube_user_idle_ms']} ms ago)",
                        f"Display Power: state={disp}",
                        "---MS---",
                        ms,
                        "---AUD---",
                        "  AudioPlaybackConfiguration piid:15 state:idle",
                    ])
                    return 0, out, ""
            if "KEYCODE_SLEEP" in shell_str or (len(cmd) >= 3 and cmd[-3:] == ["input", "keyevent", "223"]):
                if "192.168.1.230" in ser:
                    sim["primary_awake"] = False
            return 0, "connected", ""

        def fake_get(url: str, _to: float) -> tuple[int, bytes]:
            if "formMainZone_MainZoneXml.xml" in url:
                return 200, f"<item><Power><value>{sim['denon_power']}</value></Power></item>".encode("ascii")
            if "formiPhoneAppDirect.xml?" in url:
                denon_cmds.append(url.split("?", 1)[1])
                return 200, b""
            if "192.168.1.220:8060/query/device-info" in url:
                return 200, f"<device-info><power-mode>{sim['spin_power']}</power-mode></device-info>".encode("ascii")
            if "192.168.1.220:8060/query/active-app" in url:
                return 200, f'<active-app><app id="{sim["spin_app_id"]}" type="{sim["spin_app_type"]}">App</app></active-app>'.encode("ascii")
            if "192.168.1.220:8060/query/media-player" in url:
                return 200, f'<player state="{sim["spin_player"]}" />'.encode("ascii")
            return 404, b""

        def fake_post(url: str, _body: bytes, _hdrs: dict[str, str] | None, _to: float) -> tuple[int, bytes]:
            roku_posts.append(url)
            if url.endswith("/keypress/PowerOff"):
                sim["spin_power"] = "Ready"
            return 200, b""

        fake_adb = ac.FireTvAdbController(adb_bin="adb", runner=fake_runner, settle_sec=0.0)
        ha_cfg = ha.HouseAudioConfig(denon_enabled=True, denon_host="192.168.1.15")
        denon_cli = ha.DenonAvrClient(lambda: ha_cfg, http_get=fake_get, sleep_fn=lambda _s: None)
        ctrl = dc.GymDisplayController(
            config=dc.GymDisplaysConfig(
                primary=dc.PrimaryDisplayConfig(host="192.168.1.230", mac="bc:09:b9:e7:35:26"),
                spin=dc.SpinDisplayConfig(host="192.168.1.220", auto_denon_dual=True),
                idle_sleep_sec=3600,
            ),
            adb_controller=fake_adb,
            denon_client=denon_cli,
            http_get=fake_get,
            http_post=fake_post,
            sleep_fn=lambda _s: None,
            allow_network=False,
            pc_idle_fn=lambda: sim["pc_idle_sec"],
        )

        t0 = 1_000_000_000
        # 3a. Main TV on HDMI 1 (OptiPlex) stays awake while PC is active (<3600s); SmartSpin starts idle countdown
        r1 = ctrl.check_idle_sleep(now_ms=t0)
        self.assertEqual(r1["slept"], [])
        self.assertEqual(r1["primary"]["state"], "active")
        self.assertEqual(r1["primary"]["reason"], "pc_input")
        self.assertEqual(r1["spin"]["state"], "idle")
        # Verify ADB disconnected cleanly after probing Hisense
        self.assertIn(["adb", "disconnect", "192.168.1.230:5555"], adb_cmds)

        # 3b. Once PC is idle >= 3600s too (2 polls -> hw_confirmed_idle), Main TV sleeps with NO_DEEP_SLEEP_SHELL + KEYCODE_SLEEP + disconnect
        sim["pc_idle_sec"] = 3650.0
        adb_cmds.clear()
        r2 = ctrl.check_idle_sleep(now_ms=t0 + 60_000)
        self.assertEqual(r2["slept"], [])
        self.assertEqual(r2["primary"]["state"], "idle")
        r3 = ctrl.check_idle_sleep(now_ms=t0 + 120_000)
        self.assertEqual(r3["slept"], ["tv"])
        self.assertFalse(sim["primary_awake"])
        flat_adb = [" ".join(c) for c in adb_cmds]
        self.assertTrue(any("sleep_timeout 0" in s for s in flat_adb))
        self.assertTrue(any("223" in s for s in flat_adb))
        self.assertIn(["adb", "disconnect", "192.168.1.230:5555"], adb_cmds)

        # 3c. SmartSpin Roku app/state change resets idle timer; after 60m continuous idle with Denon OFF, sleeps with sync_denon=False
        sim["spin_app_id"] = "12"
        sim["spin_app_type"] = "appl"
        sim["spin_player"] = "play"
        r4 = ctrl.check_idle_sleep(now_ms=t0 + 180_000)
        self.assertEqual(r4["spin"]["state"], "active")
        self.assertEqual(r4["spin"]["reason"], "roku_media")

        sim["spin_player"] = "pause"
        r5 = ctrl.check_idle_sleep(now_ms=t0 + 240_000)
        self.assertEqual(r5["spin"]["state"], "idle")
        r6 = ctrl.check_idle_sleep(now_ms=t0 + 240_000 + 3_599_000)
        self.assertEqual(r6["slept"], [])
        denon_cmds.clear()
        roku_posts.clear()
        r7 = ctrl.check_idle_sleep(now_ms=t0 + 240_000 + 3_600_000)
        self.assertEqual(r7["slept"], ["spin"])
        self.assertIn("http://192.168.1.220:8060/keypress/PowerOff", roku_posts)
        self.assertNotIn("VSMONI1", denon_cmds)

        # 3d. Main TV on HDMI 2 (Denon/Cube) stays awake while Cube is playing, sleeps when Cube paused & Denon OFF; SmartSpin syncs Denon when Denon ON
        sim["primary_awake"] = True
        sim["primary_input"] = "com.mediatek.tis/.HdmiInputService/HW3"  # HDMI 2 (Denon)
        sim["denon_power"] = "ON"
        sim["cube_playing"] = True
        sim["spin_power"] = "PowerOn"
        sim["spin_app_id"] = "tvinput.hdmi1"
        sim["spin_app_type"] = "tvin"
        sim["spin_player"] = "none"
        t1 = t0 + 10_000_000
        r8 = ctrl.check_idle_sleep(now_ms=t1)
        self.assertEqual(r8["primary"]["reason"], "cube_media")
        self.assertEqual(r8["spin"]["reason"], "cube_media")

        # workout_active=True protects both TVs even if Cube pauses
        sim["cube_playing"] = False
        r9 = ctrl.check_idle_sleep(now_ms=t1 + 60_000, workout_active=True)
        self.assertEqual(r9["primary"]["reason"], "workout_active")
        self.assertEqual(r9["spin"]["reason"], "workout_active")

        # Cube paused + Denon still ON -> both enter idle; SmartSpin sleeps after 60m AND flips Denon back to Monitor 1
        r10 = ctrl.check_idle_sleep(now_ms=t1 + 120_000)
        self.assertEqual(r10["primary"]["state"], "idle")
        self.assertEqual(r10["spin"]["state"], "idle")
        denon_cmds.clear()
        r11 = ctrl.check_idle_sleep(now_ms=t1 + 120_000 + 3_600_000)
        self.assertEqual(set(r11["slept"]), {"tv", "spin"})
        self.assertIn("VSMONI1", denon_cmds)

        # 3e. idleSleepSec=0 disables auto-sleep completely
        ctrl.update_config({"idleSleepSec": 0})
        r_dis = ctrl.check_idle_sleep(now_ms=t1 + 20_000_000)
        self.assertFalse(r_dis["enabled"])
        self.assertEqual(r_dis["slept"], [])
        self.assertFalse(ctrl.status_dict()["idleSleep"]["enabled"])

    def test_denon_ip_control_auto_provisioner_and_safety_guards(self) -> None:
        ha_cfg = ha.HouseAudioConfig(denon_enabled=True, denon_host="192.168.1.15")
        denon_cli = ha.DenonAvrClient(lambda: ha_cfg, http_get=lambda _u, _t: (200, b""), sleep_fn=lambda _s: None)

        # 1. Dedicated radio form (Off in Standby -> Always On) with read-before-write + verify + cache noop
        tmp1 = Path(tempfile.mkdtemp(prefix="denon_ipctrl_1_"))
        try:
            mode_state = {"val": "STANDBY"}
            get_calls: list[str] = []
            post_calls: list[tuple[str, bytes]] = []

            def fake_get_1(url: str, _to: float) -> tuple[int, bytes]:
                get_calls.append(url)
                if url.endswith("/SETUP/l_menu.asp"):
                    return 200, b'<a href="/SETUP/NETWORK/d_ipcontrol.asp">IP Control</a>'
                if url.endswith("/SETUP/NETWORK/d_ipcontrol.asp"):
                    chk_a = " checked" if mode_state["val"] == "ALWAYS" else ""
                    chk_s = " checked" if mode_state["val"] == "STANDBY" else ""
                    html_doc = (
                        '<FORM name="ipcontrol" action="s_ipcontrol.asp" method="post">'
                        '<INPUT type="hidden" name="tokenId" value="42">'
                        f'<INPUT type="radio" name="radioIpControl" value="ALWAYS"{chk_a}>Always On'
                        f'<INPUT type="radio" name="radioIpControl" value="STANDBY"{chk_s}>Off In Standby'
                        '</FORM>'
                    )
                    return 200, html_doc.encode("ascii")
                return 404, b""

            def fake_post_1(url: str, body: bytes, _hdrs: dict[str, str] | None, _to: float) -> tuple[int, bytes]:
                post_calls.append((url, body))
                parsed = urllib.parse.parse_qs(body.decode("ascii"))
                mode_state["val"] = parsed["radioIpControl"][0]
                return 200, b""

            ctrl1 = dc.GymDisplayController(
                denon_client=denon_cli,
                http_get=fake_get_1,
                http_post=fake_post_1,
                sleep_fn=lambda _s: None,
                allow_network=False,
                state_dir=tmp1,
            )
            res1 = ctrl1.ensure_denon_ip_control_always_on()
            self.assertTrue(res1["ok"])
            self.assertEqual(res1["state"], "verified_always_on")
            self.assertTrue(res1["changed"])
            self.assertEqual(len(post_calls), 1)
            self.assertTrue(post_calls[0][0].endswith("/SETUP/NETWORK/s_ipcontrol.asp"))
            post_qs = urllib.parse.parse_qs(post_calls[0][1].decode("ascii"))
            self.assertEqual(post_qs["tokenId"], ["42"])
            self.assertEqual(post_qs["radioIpControl"], ["ALWAYS"])
            self.assertTrue((tmp1 / "denon_ip_control_state.json").is_file())
            self.assertTrue((tmp1 / "denon_network_dump.json").is_file())
            self.assertEqual(ctrl1.status_dict()["denonIpControl"]["state"], "verified_always_on")

            # Subsequent non-forced call is instant cached no-op (zero extra HTTP calls)
            prev_gets = len(get_calls)
            res1_cached = ctrl1.ensure_denon_ip_control_always_on()
            self.assertEqual(res1_cached["state"], "verified_always_on")
            self.assertEqual(len(get_calls), prev_gets)
            self.assertEqual(len(post_calls), 1)

            # 2. Reload controller from same state_dir when already Always On -> zero POSTs
            post_calls.clear()
            ctrl1_reloaded = dc.GymDisplayController(
                denon_client=denon_cli,
                http_get=fake_get_1,
                http_post=fake_post_1,
                sleep_fn=lambda _s: None,
                allow_network=False,
                state_dir=tmp1,
            )
            res_already = ctrl1_reloaded.ensure_denon_ip_control_always_on(force=True)
            self.assertTrue(res_already["ok"])
            self.assertEqual(res_already["state"], "verified_always_on")
            self.assertFalse(res_already["changed"])
            self.assertEqual(post_calls, [])
        finally:
            shutil.rmtree(tmp1, ignore_errors=True)

        # 3. Safety Guard 1: reject combined DHCP / IP address form (zero POSTs, saves dump, needs_review)
        tmp2 = Path(tempfile.mkdtemp(prefix="denon_ipctrl_2_"))
        try:
            unsafe_posts: list[str] = []

            def fake_get_unsafe(url: str, _to: float) -> tuple[int, bytes]:
                if url.endswith("/SETUP/NETWORK/d_network.asp"):
                    html_doc = (
                        '<FORM name="net" action="s_network.asp">'
                        '<INPUT type="radio" name="radioDhcp" value="ON" checked>DHCP On'
                        '<INPUT type="text" name="txtIpAddress" value="192.168.1.15">'
                        '<INPUT type="radio" name="radioIpControl" value="ALWAYS">Always On'
                        '<INPUT type="radio" name="radioIpControl" value="STANDBY" checked>Off In Standby'
                        '</FORM>'
                    )
                    return 200, html_doc.encode("ascii")
                return 404, b""

            ctrl2 = dc.GymDisplayController(
                denon_client=denon_cli,
                http_get=fake_get_unsafe,
                http_post=lambda u, _b, _h, _t: (unsafe_posts.append(u), (200, b""))[1],
                sleep_fn=lambda _s: None,
                allow_network=False,
                state_dir=tmp2,
            )
            res2 = ctrl2.ensure_denon_ip_control_always_on()
            self.assertFalse(res2["ok"])
            self.assertEqual(res2["state"], "needs_review")
            self.assertEqual(unsafe_posts, [])
            self.assertTrue((tmp2 / "denon_network_dump.json").is_file())
        finally:
            shutil.rmtree(tmp2, ignore_errors=True)

        # 4. <SELECT> form variant works cleanly & 5. Unreachable Denon stays pending
        tmp3 = Path(tempfile.mkdtemp(prefix="denon_ipctrl_3_"))
        try:
            sel_state = {"val": "0"}
            sel_posts: list[bytes] = []

            def fake_get_select(url: str, _to: float) -> tuple[int, bytes]:
                if url.endswith("/SETUP/NETWORK/d_netcontrol.asp"):
                    s0 = " selected" if sel_state["val"] == "0" else ""
                    s1 = " selected" if sel_state["val"] == "1" else ""
                    html_doc = (
                        '<FORM name="nc">'
                        '<SELECT name="listNetControl">'
                        f'<OPTION value="0"{s0}>Off In Standby</OPTION>'
                        f'<OPTION value="1"{s1}>Always On</OPTION>'
                        '</SELECT></FORM>'
                    )
                    return 200, html_doc.encode("ascii")
                return 404, b""

            def fake_post_select(url: str, body: bytes, _hdrs: dict[str, str] | None, _to: float) -> tuple[int, bytes]:
                self.assertTrue(url.endswith("/SETUP/NETWORK/s_netcontrol.asp"))
                sel_posts.append(body)
                sel_state["val"] = urllib.parse.parse_qs(body.decode("ascii"))["listNetControl"][0]
                return 200, b""

            ctrl3 = dc.GymDisplayController(
                denon_client=denon_cli,
                http_get=fake_get_select,
                http_post=fake_post_select,
                sleep_fn=lambda _s: None,
                allow_network=False,
                state_dir=tmp3,
            )
            res3 = ctrl3.ensure_denon_ip_control_always_on()
            self.assertTrue(res3["ok"])
            self.assertEqual(res3["state"], "verified_always_on")
            self.assertEqual(len(sel_posts), 1)
        finally:
            shutil.rmtree(tmp3, ignore_errors=True)

        tmp4 = Path(tempfile.mkdtemp(prefix="denon_ipctrl_4_"))
        try:
            def fake_get_down(_url: str, _to: float) -> tuple[int, bytes]:
                raise TimeoutError("timed out")

            ctrl4 = dc.GymDisplayController(
                denon_client=denon_cli,
                http_get=fake_get_down,
                http_post=lambda _u, _b, _h, _t: (200, b""),
                sleep_fn=lambda _s: None,
                allow_network=False,
                state_dir=tmp4,
            )
            res4 = ctrl4.ensure_denon_ip_control_always_on()
            self.assertFalse(res4["ok"])
            self.assertEqual(res4["state"], "pending")
            self.assertFalse(res4.get("reachable", True))
            self.assertEqual(ctrl4.get_denon_ip_control_state()["state"], "pending")
        finally:
            shutil.rmtree(tmp4, ignore_errors=True)

    def test_denon_r_asp_refresh_self_healing_telnet_fallback_and_open_gym_honesty(self) -> None:
        from unittest import mock

        ha_cfg = ha.HouseAudioConfig(denon_enabled=True, denon_host="192.168.1.15")
        denon_cli = ha.DenonAvrClient(lambda: ha_cfg, http_get=lambda _u, _t: (200, b""), sleep_fn=lambda _s: None)

        # 1. r_network.asp refresh before initial read & post-POST verify detects stale web RAM vs real MCU state
        tmp1 = Path(tempfile.mkdtemp(prefix="denon_r_refresh_"))
        try:
            mcu_state = {"val": "OFF"}
            ram_cache = {"val": "ON"}  # Stale BridgeCo RAM would lie unless r_network.asp runs
            persist_to_mcu = {"enabled": False}
            seq: list[str] = []

            def fake_get_refresh(url: str, _to: float) -> tuple[int, bytes]:
                seq.append(url.rsplit("/", 1)[-1])
                if url.endswith("/SETUP/NETWORK/r_network.asp"):
                    ram_cache["val"] = mcu_state["val"]
                    return 200, b"<HTML>refresh</HTML>"
                if url.endswith("/SETUP/NETWORK/d_network.asp"):
                    chk_on = " checked" if ram_cache["val"] == "ON" else ""
                    chk_off = " checked" if ram_cache["val"] == "OFF" else ""
                    html_doc = (
                        '<FORM name="networksetup" action="s_network.asp">'
                        f'<INPUT type="radio" name="radioNetworkStandby" value="ON"{chk_on}>Always On'
                        f'<INPUT type="radio" name="radioNetworkStandby" value="OFF"{chk_off}>Off In Standby'
                        '</FORM>'
                    )
                    return 200, html_doc.encode("ascii")
                return 404, b""

            def fake_post_refresh(url: str, body: bytes, _hdrs: dict[str, str] | None, _to: float) -> tuple[int, bytes]:
                seq.append("POST:" + url.rsplit("/", 1)[-1])
                val = urllib.parse.parse_qs(body.decode("ascii"))["radioNetworkStandby"][0]
                ram_cache["val"] = val
                if persist_to_mcu["enabled"]:
                    mcu_state["val"] = val
                return 200, b""

            ctrl = dc.GymDisplayController(
                denon_client=denon_cli,
                http_get=fake_get_refresh,
                http_post=fake_post_refresh,
                sleep_fn=lambda _s: None,
                allow_network=False,
                state_dir=tmp1,
            )

            # First run: MCU drops the POST -> r_network.asp reveals OFF instead of stale RAM ON
            res_fail = ctrl.ensure_denon_ip_control_always_on()
            self.assertFalse(res_fail["ok"])
            self.assertEqual(res_fail["state"], "needs_review")
            self.assertIn("r_network.asp", seq)
            post_idx = seq.index("POST:s_network.asp")
            self.assertGreater(post_idx, seq.index("r_network.asp"))
            self.assertEqual(seq[post_idx + 1 : post_idx + 3], ["r_network.asp", "d_network.asp"])

            # Second run: MCU persists -> verified_always_on
            seq.clear()
            persist_to_mcu["enabled"] = True
            res_ok = ctrl.ensure_denon_ip_control_always_on(force=True)
            self.assertTrue(res_ok["ok"])
            self.assertTrue(res_ok["changed"])
            self.assertEqual(res_ok["state"], "verified_always_on")

            # max_age_sec fresh -> cached noop (0 HTTP requests)
            seq.clear()
            res_fresh = ctrl.ensure_denon_ip_control_always_on(max_age_sec=3600.0)
            self.assertTrue(res_fresh["ok"])
            self.assertEqual(seq, [])

            # Stale updatedAtMs + MCU reverted to OFF -> self-heals back to ON
            state_path = tmp1 / "denon_ip_control_state.json"
            stale_doc = json.loads(state_path.read_text(encoding="utf-8"))
            stale_doc["updatedAtMs"] = int((time.time() - 7200.0) * 1000)
            state_path.write_text(json.dumps(stale_doc), encoding="utf-8")
            ctrl._denon_ip_ctrl_state = stale_doc
            mcu_state["val"] = "OFF"
            res_heal = ctrl.ensure_denon_ip_control_always_on(max_age_sec=3600.0)
            self.assertTrue(res_heal["ok"])
            self.assertTrue(res_heal["changed"])
            self.assertEqual(mcu_state["val"], "ON")
        finally:
            shutil.rmtree(tmp1, ignore_errors=True)

        # 2. set_denon_monitor_out requests r_video.asp before d_video.asp
        video_gets: list[str] = []

        def fake_video_get(url: str, _to: float) -> tuple[int, bytes]:
            video_gets.append(url.rsplit("/", 1)[-1])
            if url.endswith("/SETUP/VIDEO/r_video.asp"):
                return 200, b""
            if url.endswith("/SETUP/VIDEO/d_video.asp"):
                return 200, b'<FORM name="video"><INPUT type="radio" name="radioMonitorOut" value="AUTO" checked></FORM>'
            return 404, b""

        v_ctrl = dc.GymDisplayController(
            denon_client=denon_cli,
            http_get=fake_video_get,
            http_post=lambda _u, _b, _h, _t: (200, b""),
            sleep_fn=lambda _s: None,
            allow_network=False,
        )
        v_res = v_ctrl.set_denon_monitor_out("1")
        self.assertTrue(v_res["ok"])
        self.assertEqual(video_gets[:2], ["r_video.asp", "d_video.asp"])

        # 3. open_gym honesty when Denon AVR fails vs succeeds
        def fake_adb_runner(_cmd: list[str], _to: float) -> tuple[int, str, str]:
            return 0, "List of devices attached\n192.168.1.230:5555\tdevice\n192.168.1.151:5555\tdevice\n", ""

        fake_adb = ac.FireTvAdbController(adb_bin="adb", runner=fake_adb_runner, settle_sec=0.0)
        denon_up = {"ok": False}

        def fake_denon_flaky(url: str, _to: float) -> tuple[int, bytes]:
            if not denon_up["ok"]:
                raise TimeoutError("timed out")
            return 200, b""

        denon_flaky = ha.DenonAvrClient(lambda: ha_cfg, http_get=fake_denon_flaky, sleep_fn=lambda _s: None)
        og_ctrl = dc.GymDisplayController(
            config=dc.GymDisplaysConfig(
                primary=dc.PrimaryDisplayConfig(host="192.168.1.230", mac="bc:09:b9:e7:35:26"),
                spin=dc.SpinDisplayConfig(enabled=False, host=""),
                open_gym_play_music=True,
                open_gym_music_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            ),
            adb_controller=fake_adb,
            denon_client=denon_flaky,
            wake_wallboard_fn=lambda _force=True: {"ok": True},
            sleep_fn=lambda _s: None,
            allow_network=False,
        )
        og_fail = og_ctrl.execute("open_gym", "run")
        self.assertTrue(og_fail["ok"])
        self.assertEqual(og_fail.get("failedTargets"), ["avr"])
        self.assertEqual(og_fail["message"], "Gym opened (Denon unreachable)")
        self.assertFalse(og_fail["results"]["avr"]["ok"])
        self.assertIn("failed", og_fail["results"]["avr"]["message"].lower())

        denon_up["ok"] = True
        og_ok = og_ctrl.execute("open_gym", "run")
        self.assertTrue(og_ok["ok"])
        self.assertNotIn("failedTargets", og_ok)
        self.assertNotIn("music", og_ok["results"])
        self.assertEqual(og_ok["message"], "Gym opened (TVs, Fire TV, Denon)")

        # 4. Telnet (:23) fallback on DenonAvrClient.send_command("PWON") when HTTP fails
        telnet_cli = ha.DenonAvrClient(lambda: ha_cfg, sleep_fn=lambda _s: None, allow_network=True)
        sent_telnet: list[bytes] = []

        class FakeSock:
            def settimeout(self, _t: float) -> None:
                pass

            def sendall(self, data: bytes) -> None:
                sent_telnet.append(data)

            def recv(self, _n: int) -> bytes:
                return b"PWON\r"

            def close(self) -> None:
                pass

        with mock.patch.object(ha, "_default_http_get", side_effect=TimeoutError("http timeout")), \
             mock.patch("house_audio.socket.create_connection", return_value=FakeSock()) as mk_conn:
            t_res = telnet_cli.send_command("PWON")
            self.assertTrue(t_res["ok"])
            self.assertEqual(t_res.get("via"), "telnet")
            mk_conn.assert_called_once_with(("192.168.1.15", 23), timeout=1.5)
            self.assertEqual(sent_telnet, [b"PWON\r"])

    def test_room_audio_recorder_silent_clips_and_mux_endpoints(self) -> None:
        ffmpeg = ac.resolve_tool_bin("ffmpeg", "ARMORY_CAM_FFMPEG")
        ffprobe = ac.resolve_tool_bin("ffprobe", "ARMORY_CAM_FFPROBE")
        if not shutil.which(ffmpeg) and not Path(ffmpeg).is_file():
            self.skipTest("ffmpeg unavailable")

        def audio_stream_count(mp4_path: Path) -> int:
            res = subprocess.run(
                [ffprobe, "-v", "error", "-select_streams", "a", "-show_entries", "stream=codec_name", "-of", "csv=p=0", str(mp4_path)],
                capture_output=True, text=True, timeout=8,
            )
            return len([ln for ln in res.stdout.splitlines() if ln.strip()])

        def video_stream_count(mp4_path: Path) -> int:
            res = subprocess.run(
                [ffprobe, "-v", "error", "-select_streams", "v", "-show_entries", "stream=codec_name", "-of", "csv=p=0", str(mp4_path)],
                capture_output=True, text=True, timeout=8,
            )
            return len([ln for ln in res.stdout.splitlines() if ln.strip()])

        tmp = Path(tempfile.mkdtemp(prefix="armory_audio_clip_test_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp, voice_autostart=False)
            svc.update_config({
                "retentionDays": 14,
                "cameras": [{"name": "Rack Cam", "rtspUrl": "rtsp://127.0.0.1/none", "enabled": True}],
            })
            app = ac.create_app(svc)
            client = app.test_client()

            # Build synthetic 4s TS segment WITH embedded camera audio (simulating Wyze pinhole mic)
            base_ms = (int(time.time()) - 8) * 1000
            day_dir = svc.tapes_root / "sess_a" / "rack_cam"
            day_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.fromtimestamp(base_ms / 1000.0).strftime("%Y%m%d_%H%M%S")
            seg_ts = day_dir / f"seg_{stamp}.ts"
            gen_cmd = [
                ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "color=c=black:s=320x240:r=15:d=4",
                "-f", "lavfi", "-i", "sine=frequency=1000:sample_rate=48000:duration=4",
                "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "96k",
                str(seg_ts),
            ]
            subprocess.run(gen_cmd, check=True, timeout=20)
            (svc.tapes_root / "sess_a" / "motion.jsonl").write_text(
                json.dumps({
                    "slug": "rack_cam",
                    "camera": "Rack Cam",
                    "file": seg_ts.name,
                    "startMs": base_ms,
                    "endMs": base_ms + 4000,
                    "energy": 8.0,
                }) + "\n",
                encoding="utf-8",
            )

            # Feed matching 4s PowerConf S330 PCM into RoomAudioRecorder and flush to audio_tapes
            sr = 16_000
            t_arr = np.linspace(0.0, 4.0, sr * 4, endpoint=False, dtype=np.float32)
            pcm = 0.25 * np.sin(2.0 * np.pi * 440.0 * t_arr)
            svc.room_audio.push_pcm(pcm, sr, wall_end_s=(base_ms + 4000) / 1000.0)
            flushed = svc.room_audio.flush_now(blocking=True)
            self.assertIsNotNone(flushed)
            self.assertTrue(svc.room_audio.has_audio(base_ms, base_ms + 4000))

            # 1. Default POST /api/clip includes PowerConf S330 room audio when available
            c_def = client.post("/api/clip", json={
                "sessionId": "sess_a",
                "exName": "Squat",
                "startMs": base_ms,
                "endMs": base_ms + 3000,
                "camera": "Rack Cam",
            })
            self.assertEqual(c_def.status_code, 200)
            j_def = c_def.get_json()
            self.assertTrue(j_def["hasAudio"])
            self.assertEqual(j_def["audioSource"], "powerconf")
            def_mp4 = svc.clips_root / j_def["lanUrl"].split("/clips/", 1)[1]
            self.assertEqual(video_stream_count(def_mp4), 1)
            self.assertEqual(audio_stream_count(def_mp4), 1)

            # 1b. Explicit includeAudio=False still produces a silent MP4 (strips camera mic)
            c_silent = client.post("/api/clip", json={
                "sessionId": "sess_a",
                "exName": "SquatSilent",
                "startMs": base_ms,
                "endMs": base_ms + 3000,
                "camera": "Rack Cam",
                "includeAudio": False,
            })
            self.assertEqual(c_silent.status_code, 200)
            j_silent = c_silent.get_json()
            self.assertFalse(j_silent["hasAudio"])
            self.assertEqual(j_silent["audioSource"], "none")
            silent_mp4 = svc.clips_root / j_silent["lanUrl"].split("/clips/", 1)[1]
            self.assertEqual(video_stream_count(silent_mp4), 1)
            self.assertEqual(audio_stream_count(silent_mp4), 0)

            # 2. Auto-PR ALSO defaults to including room audio when available
            c_pr = client.post("/api/clip/auto-pr", json={
                "sessionId": "sess_a",
                "exName": "Squat",
                "setAtMs": base_ms + 3000,
                "camera": "Rack Cam",
            })
            self.assertEqual(c_pr.status_code, 200)
            j_pr = c_pr.get_json()
            self.assertTrue(j_pr["hasAudio"])
            self.assertEqual(j_pr["audioSource"], "powerconf")
            pr_mp4 = svc.clips_root / j_pr["lanUrl"].split("/clips/", 1)[1]
            self.assertEqual(audio_stream_count(pr_mp4), 1)

            # 3. Availability & Preview Audio endpoint
            ang = client.get(f"/api/tape/angles?sessionId=sess_a&startMs={base_ms}&endMs={base_ms + 3000}")
            self.assertEqual(ang.status_code, 200)
            self.assertTrue(ang.get_json()["audioAvailable"])

            av = client.get(f"/api/audio/availability?startMs={base_ms}&endMs={base_ms + 3000}")
            self.assertEqual(av.status_code, 200)
            self.assertTrue(av.get_json()["available"])

            aud_resp = client.get(f"/api/audio/clip?startMs={base_ms}&endMs={base_ms + 3000}")
            self.assertEqual(aud_resp.status_code, 200)
            self.assertGreater(len(aud_resp.data), 500)

            # 4. Losslessly Add Room Audio -> Verify AAC stream added; then Strip -> Verify silent again
            mux_resp = client.post("/api/clip/audio", json={
                "lanUrl": j_silent["lanUrl"],
                "fileName": j_silent["fileName"],
                "includeAudio": True,
            })
            self.assertEqual(mux_resp.status_code, 200)
            self.assertTrue(mux_resp.get_json()["hasAudio"])
            self.assertEqual(video_stream_count(silent_mp4), 1)
            self.assertEqual(audio_stream_count(silent_mp4), 1)

            strip_resp = client.post("/api/clip/audio", json={
                "lanUrl": j_silent["lanUrl"],
                "fileName": j_silent["fileName"],
                "includeAudio": False,
            })
            self.assertEqual(strip_resp.status_code, 200)
            self.assertFalse(strip_resp.get_json()["hasAudio"])
            self.assertEqual(audio_stream_count(silent_mp4), 0)

            # 5. 14-day prune drops expired room audio chunks automatically
            svc.room_audio.prune((base_ms / 1000.0) + (15 * 86_400), retention_days=14)
            self.assertFalse(flushed.exists())
        finally:
            svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_delete_clip_rejects_wildcards_and_traversal(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_cam_del_guard_"))
        try:
            root = tmp / "camroot"
            drive_dir = tmp / "drive_clips"
            svc = ac.ArmoryCamService(root_dir=root, drive_backup_dir=drive_dir)
            app = ac.create_app(svc)
            client = app.test_client()

            day = "2026-11-19"
            (svc.clips_root / day).mkdir(parents=True, exist_ok=True)
            (drive_dir / day).mkdir(parents=True, exist_ok=True)
            fname = "Squat_0_abc120.mp4"
            local_clip = svc.clips_root / day / fname
            drive_clip = drive_dir / day / fname
            local_clip.write_bytes(b"mp4-bytes")
            drive_clip.write_bytes(b"mp4-bytes")
            svc.clips_index_path.write_text(
                json.dumps({"fileName": fname, "lanUrl": f"/clips/{day}/{fname}", "camera": "Rack Cam"}) + "\n",
                encoding="utf-8",
            )

            for bad_payload in (
                {"fileName": "*"},
                {"fileName": "*.mp4"},
                {"fileName": f"../{fname}"},
                {"lanUrl": f"/clips/{day}/*.mp4"},
                {"lanUrl": "/clips/2026-11-19/Squat_0_abc120.mp4", "fileName": "*.mp4"},
            ):
                res = client.post("/api/clip/delete", json=bad_payload)
                self.assertEqual(res.status_code, 400, msg=str(bad_payload))
                self.assertFalse(res.get_json()["ok"])

            self.assertTrue(local_clip.is_file())
            self.assertTrue(drive_clip.is_file())
            self.assertEqual(len(client.get("/api/clips").get_json()["clips"]), 1)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_cors_origin_enforcement_blocks_external_posts(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_cam_cors_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp)
            app = ac.create_app(svc)
            client = app.test_client()

            evil = client.post("/api/session/start", json={"sessionId": "x"}, headers={"Origin": "https://evil.example"})
            self.assertEqual(evil.status_code, 403)
            self.assertIsNone(evil.headers.get("Access-Control-Allow-Origin"))
            self.assertIsNone(evil.headers.get("Access-Control-Allow-Private-Network"))

            cap = client.post("/api/session/start", json={"sessionId": "s1"}, headers={"Origin": "capacitor://localhost"})
            self.assertEqual(cap.status_code, 200)
            self.assertEqual(cap.headers.get("Access-Control-Allow-Origin"), "capacitor://localhost")
            self.assertIsNone(cap.headers.get("Access-Control-Allow-Private-Network"))

            lan = client.post(
                "/api/session/stop",
                json={"sessionId": "s1"},
                headers={"Origin": "http://192.168.1.50:8766"},
            )
            self.assertEqual(lan.status_code, 200)
            self.assertEqual(lan.headers.get("Access-Control-Allow-Origin"), "http://192.168.1.50:8766")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_sapi_removed_and_prompt_echo_filtering(self) -> None:
        self.assertFalse(hasattr(rv, "_SapiSynthesizer"))
        self.assertNotIn("sapi", rv.TTS_VOICES)
        self.assertEqual(rv.RoomVoiceConfig.from_dict({"ttsVoice": "sapi"}).tts_voice, "kokoro:am_michael")
        self.assertNotIn('value="sapi"', ac.DASHBOARD_HTML)

        prompt, _hotwords = rv.build_whisper_prompt("armory", ["Bench Press"])
        long_echo = " ".join(prompt.replace(",", " ").split()[:10])
        self.assertTrue(rv.is_prompt_echo(long_echo, prompt))
        for real_cmd in ("Armory I just hit a PR", "wake", "log 225 for 10", "Armory next exercise"):
            self.assertFalse(rv.is_prompt_echo(real_cmd, prompt), msg=real_cmd)

    def test_optiplex_config_backup_and_restore_roundtrip(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_cam_cfg_bkp_"))
        try:
            root = tmp / "camroot"
            drive_dir = tmp / "drive_root" / "Clips"
            svc = ac.ArmoryCamService(root_dir=root, drive_backup_dir=drive_dir)
            (root / "shows.json").write_text(json.dumps({"shows": [{"id": "pr"}]}), encoding="utf-8")
            (root / "tts_secrets.json").write_text(json.dumps({"openaiApiKey": "sk-test-123"}), encoding="utf-8")

            app = ac.create_app(svc)
            client = app.test_client()

            b_res = client.post("/api/config/backup", json={})
            self.assertEqual(b_res.status_code, 200)
            b_json = b_res.get_json()
            self.assertTrue(b_json["ok"])
            self.assertIn("config.json", b_json["files"])
            self.assertIn("shows.json", b_json["files"])
            self.assertIn("tts_secrets.json", b_json["files"])

            bkp_dir = tmp / "drive_root" / "OptiPlex"
            self.assertTrue((bkp_dir / "manifest.json").is_file())
            self.assertTrue((bkp_dir / "tts_secrets.json").is_file())

            (root / "shows.json").unlink()
            (root / "tts_secrets.json").unlink()

            r_res = client.post("/api/config/restore", json={"overwrite": False})
            self.assertEqual(r_res.status_code, 200)
            r_json = r_res.get_json()
            self.assertTrue(r_json["ok"])
            self.assertIn("shows.json", r_json["restored"])
            self.assertIn("tts_secrets.json", r_json["restored"])
            self.assertEqual(json.loads((root / "tts_secrets.json").read_text(encoding="utf-8"))["openaiApiKey"], "sk-test-123")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_denon_partial_ramp_restore_and_manual_override(self) -> None:
        state: dict[str, object] = {"vol": -16.0, "fail_after": None, "mv_calls": 0}

        def fake_get(url: str, _to: float) -> tuple[int, bytes]:
            if "formMainZone_MainZoneXmlStatus.xml" in url:
                xml = (
                    f"<item><Power><value>ON</value></Power><InputFuncSelect><value>MPLAY</value></InputFuncSelect>"
                    f"<MasterVolume><value>{float(state['vol']):.1f}</value></MasterVolume><Mute><value>off</value></Mute></item>"
                )
                return 200, xml.encode("utf-8")
            if "?" in url:
                cmd = url.split("?", 1)[1]
                if cmd.startswith("MV"):
                    state["mv_calls"] = int(state["mv_calls"]) + 1
                    fail_after = state["fail_after"]
                    if fail_after is not None and int(state["mv_calls"]) > int(fail_after):
                        return 500, b""
                    raw = cmd[2:]
                    val = int(raw[:2]) + (0.5 if len(raw) == 3 and raw[2] == "5" else 0.0)
                    state["vol"] = val - 80.0
            return 200, b""

        cfg = ha.HouseAudioConfig(
            denon_enabled=True,
            denon_host="192.168.1.15",
            denon_duck_enabled=True,
            denon_duck_threshold_db=-20.0,
            denon_duck_drop_db=5.0,
            denon_ramp_steps=4,
            denon_ramp_step_ms=0,
        )
        denon = ha.DenonAvrClient(lambda: cfg, http_get=fake_get, sleep_fn=lambda _s: None, allow_network=True)

        # Partial duck-down (only first 2 MV commands succeed, volume reaches -18.5):
        # exit still restores cleanly to -16.0 rather than misclassifying as manual knob change.
        state["fail_after"] = 2
        with denon.duck_context() as d1:
            self.assertTrue(d1["ducked"])
            state["fail_after"] = None
        self.assertAlmostEqual(float(state["vol"]), -16.0)
        self.assertIsNone(denon.last_duck_info.get("restoreSkipped"))

        # External manual knob movement mid-duck is still preserved and never overwritten
        with denon.duck_context() as d2:
            self.assertTrue(d2["ducked"])
            state["vol"] = -12.0
        self.assertAlmostEqual(float(state["vol"]), -12.0)
        self.assertEqual(denon.last_duck_info.get("restoreSkipped"), "manual_volume_change")

    def test_adb_status_nonblocking_and_failed_sleep_rearms_retry(self) -> None:
        def offline_runner(cmd: list[str], _to: float) -> tuple[int, str, str]:
            args = cmd[1:]
            if args[:1] == ["devices"]:
                return 0, "List of devices attached\n192.168.1.204:5555\toffline\n", ""
            return 0, "", ""

        adb = ac.FireTvAdbController(adb_bin="adb.exe", runner=offline_runner, settle_sec=0.0, wol_wait_sec=0.0)
        cfg = ac.WallboardConfig(enabled=True, fire_tv_host="192.168.1.204")

        # 1. Holding op_lock from another thread must not block status_dict()
        held = threading.Event()
        release = threading.Event()

        def blocker() -> None:
            with adb.op_lock:
                held.set()
                release.wait(timeout=2.0)

        t = threading.Thread(target=blocker, daemon=True)
        t.start()
        try:
            self.assertTrue(held.wait(timeout=1.0))
            t0 = time.monotonic()
            st = adb.status_dict(cfg)
            elapsed = time.monotonic() - t0
            self.assertLess(elapsed, 0.2)
            self.assertEqual(st["fireTvHost"], "192.168.1.204")
        finally:
            release.set()
            t.join(timeout=1.0)

        # 2. Failed auto-sleep on offline TV re-arms a backoff retry rather than clearing pending sleep
        adb.tv_awake_requested = True
        now_ms = int(time.time() * 1000)
        adb.pending_sleep_at_ms = now_ms - 1000
        res = adb.sleep_now(cfg, reason="workout_end", only_if_pending=True)
        self.assertFalse(res["ok"])
        self.assertIsNotNone(adb.pending_sleep_at_ms)
        self.assertGreater(adb.pending_sleep_at_ms or 0, now_ms)
        self.assertEqual(adb._sleep_retry_count, 1)

    def test_run_server_preserves_none_root_dir(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_run_srv_"))
        orig_sys_hook = sys.excepthook
        orig_thr_hook = threading.excepthook
        try:
            fake_svc = mock.MagicMock()
            fake_svc.port = 8766
            fake_svc.root = tmp
            fake_svc.ffmpeg = "ffmpeg"
            fake_srv = mock.MagicMock()
            with (
                mock.patch.object(ac, "default_root_dir", return_value=tmp),
                mock.patch.object(ac.logging.handlers, "RotatingFileHandler", return_value=mock.MagicMock()),
                mock.patch.object(ac.logging, "basicConfig"),
                mock.patch.object(ac, "ArmoryCamService", return_value=fake_svc) as m_svc,
                mock.patch.object(ac, "create_app", return_value=mock.MagicMock()),
                mock.patch.object(ac, "make_server", return_value=fake_srv),
            ):
                ac.run_server(root_dir=None)
            m_svc.assert_called_once_with(root_dir=None)
            fake_svc.start_background.assert_called_once()
            fake_srv.serve_forever.assert_called_once()
            fake_svc.stop_background.assert_called_once()
        finally:
            sys.excepthook = orig_sys_hook
            threading.excepthook = orig_thr_hook
            for h in list(ac.logging.getLogger().handlers):
                h.close()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_api_clip_auto_recent_policy_routing_and_none_skip(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_auto_recent_"))
        svc = ac.ArmoryCamService(root_dir=tmp, voice_autostart=False)
        try:
            app = ac.create_app(svc)
            client = app.test_client()
            now_ms = int(time.time() * 1000)

            svc.server_armed_clip = {"armedAtMs": now_ms - 5000, "camera": "Rack Cam", "sessionId": "s-ar"}

            r_none = client.post("/api/clip/auto-recent", json={
                "sessionId": "s-ar",
                "exName": "Plank",
                "setAtMs": now_ms,
                "trackPolicy": {"primary": "none"},
            })
            self.assertEqual(r_none.status_code, 200)
            self.assertEqual(r_none.get_json(), {"ok": True, "skipped": True, "reason": "policy_none"})
            self.assertIsNotNone(svc.server_armed_clip)

            r_batch = client.post("/api/clip/auto-recent", json={
                "sessionId": "s-ar",
                "exName": "Lat Pulldown",
                "setAtMs": now_ms,
                "prevSetAtMs": now_ms - 8_000,
                "trackPolicy": {"primary": "marker_cable", "fallback": "pose_v2"},
            })
            self.assertEqual(r_batch.status_code, 200)
            self.assertEqual(r_batch.get_json(), {"ok": True, "skipped": True, "reason": "batch_check"})

            cut_calls: list[dict[str, Any]] = []

            def fake_cut(**kw: Any) -> list[dict[str, Any]]:
                cut_calls.append(kw)
                return [{
                    "fileName": "auto_mock.mp4",
                    "lanUrl": "http://127.0.0.1:8766/clips/2026-12-02/auto_mock.mp4",
                    "camera": "Rack Cam",
                    "startMs": kw["start_ms"],
                    "endMs": kw["end_ms"],
                    "durationSec": round((kw["end_ms"] - kw["start_ms"]) / 1000.0, 1),
                    "hasAudio": True,
                }]

            with mock.patch.object(svc, "cut_clips_multi_dedup", side_effect=fake_cut):
                r_timer = client.post("/api/clip/auto-recent", json={
                    "sessionId": "s-ar",
                    "exName": "Triceps Isometric Hold",
                    "setId": "set_iso_1",
                    "setAtMs": now_ms,
                    "holdSec": 45,
                    "cameras": ["Rack Cam"],
                    "trackPolicy": {"primary": "timer_window", "fallback": "none"},
                })
                self.assertEqual(r_timer.status_code, 200)
                d_timer = r_timer.get_json()
                self.assertTrue(d_timer["autoClip"])
                self.assertEqual(d_timer["methodUsed"], "timer_window")
                self.assertEqual(cut_calls[-1]["start_ms"], now_ms - 55_000)
                self.assertEqual(cut_calls[-1]["end_ms"], now_ms + 2_000)

                methods_tried: list[str] = []

                def fake_detect(meth: str, **_: Any) -> tuple[int, int] | None:
                    methods_tried.append(meth)
                    if meth == "pose_v2":
                        return (now_ms - 38_000, now_ms - 2_000)
                    return None

                with mock.patch.object(svc, "_detect_window_for_method", side_effect=fake_detect):
                    r_fb = client.post("/api/clip/auto-recent", json={
                        "sessionId": "s-ar",
                        "exName": "Seated Cable Row",
                        "setId": "set_row_1",
                        "setAtMs": now_ms,
                        "cameras": ["Rack Cam"],
                        "trackPolicy": {"primary": "marker_cable", "fallback": "pose_v2"},
                    })
                    self.assertEqual(r_fb.status_code, 200)
                    d_fb = r_fb.get_json()
                    self.assertEqual(methods_tried, ["marker_cable", "pose_v2"])
                    self.assertEqual(d_fb["methodUsed"], "pose_v2")
                    self.assertTrue(d_fb["auditSuggested"])
                    self.assertEqual(cut_calls[-1]["start_ms"], now_ms - 38_000)
                    self.assertEqual(cut_calls[-1]["end_ms"], now_ms - 2_000)

            self.assertIsNotNone(svc.server_armed_clip)
        finally:
            svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_shares_serving_and_retired_calibration_milestones(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_shares_"))
        svc = ac.ArmoryCamService(root_dir=tmp, voice_autostart=False)
        try:
            share_dir = svc.shares_root / "upper2-demo"
            (share_dir / "clips").mkdir(parents=True, exist_ok=True)
            (share_dir / "index.html").write_text("<html><body>Demo</body></html>", encoding="utf-8")
            (share_dir / "clips" / "set1.mp4").write_bytes(b"0123456789ABCDEF")
            app = ac.create_app(svc)
            client = app.test_client()

            r_idx = client.get("/shares/upper2-demo/")
            self.assertEqual(r_idx.status_code, 200)
            self.assertIn("text/html", r_idx.content_type)
            self.assertIn(b"Demo", r_idx.data)

            r_vid = client.get("/shares/upper2-demo/clips/set1.mp4", headers={"Range": "bytes=0-3"})
            self.assertEqual(r_vid.status_code, 206)
            self.assertEqual(r_vid.data, b"0123")

            r_esc = client.get("/shares/upper2-demo/../../secret")
            self.assertIn(r_esc.status_code, (403, 404))

            # /clips/<fileName> fallback resolves across date subfolders cleanly
            day_dir = svc.clips_root / "2026-12-02"
            day_dir.mkdir(parents=True, exist_ok=True)
            (day_dir / "demo_fallback.mp4").write_bytes(b"ABCDEF0123456789")
            r_clip = client.get("/clips/demo_fallback.mp4", headers={"Range": "bytes=6-9"})
            self.assertEqual(r_clip.status_code, 206)
            self.assertEqual(r_clip.data, b"0123")

            self.assertEqual(svc.check_calibration_milestones(), [])
        finally:
            svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_create_workout_share_audio_toggle_and_no_monster_mp4(self) -> None:
        ffmpeg = ac.resolve_tool_bin("ffmpeg", "ARMORY_CAM_FFMPEG")
        if not shutil.which(ffmpeg) and not Path(ffmpeg).is_file():
            self.skipTest("ffmpeg unavailable")
        ffprobe_bin = ac.resolve_tool_bin("ffprobe", "ARMORY_CAM_FFPROBE")
        if not shutil.which(ffprobe_bin) and not Path(ffprobe_bin).is_file():
            cand_probe = Path(ffmpeg).with_name("ffprobe.exe" if os.name == "nt" else "ffprobe")
            ffprobe_bin = str(cand_probe) if cand_probe.is_file() else ""
        if not ffprobe_bin:
            self.skipTest("ffprobe unavailable")

        tmp = Path(tempfile.mkdtemp(prefix="armory_share_api_"))
        svc = ac.ArmoryCamService(root_dir=tmp, voice_autostart=False, drive_backup_dir="", share_publish_enabled=False)
        try:
            day_dir = svc.clips_root / "2026-12-02"
            day_dir.mkdir(parents=True, exist_ok=True)
            clip_name = "Bench_Press_180000_aaa111.mp4"
            src_mp4 = day_dir / clip_name
            r_gen = subprocess.run(
                [
                    ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25:duration=1.6",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=1.6",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-shortest", str(src_mp4),
                ],
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(r_gen.returncode, 0, r_gen.stderr)

            app = ac.create_app(svc)
            client = app.test_client()

            def _audio_stream_count(path: Path) -> int:
                pr = subprocess.run(
                    [ffprobe_bin, "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "json", str(path)],
                    capture_output=True, text=True, timeout=15,
                )
                return len(json.loads(pr.stdout or "{}").get("streams", []))

            def _video_dims(path: Path) -> tuple[int, int]:
                pr = subprocess.run(
                    [ffprobe_bin, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "json", str(path)],
                    capture_output=True, text=True, timeout=15,
                )
                v = (json.loads(pr.stdout or "{}").get("streams") or [{}])[0]
                return int(v.get("width") or 0), int(v.get("height") or 0)

            # 1) Default includeAudio=false strips audio & builds Option B web share without monster MP4
            r_off = client.post("/api/shares/create", json={
                "sessionId": "sess-1",
                "slug": "upper-1-audio-off",
                "title": "Upper 1",
                "dateLabel": "Dec 2, 2026",
                "summaryMeta": "1 Top Set · 10,000 lb",
                "includeAudio": False,
                "items": [{
                    "exName": "Bench Press",
                    "subLabel": "Set 1 / 3 · Top Set",
                    "loadLabel": "225 lb × 5",
                    "rpe": "9",
                    "prLabel": "5RM",
                    "lanUrl": f"/clips/2026-12-02/{clip_name}",
                }],
            })
            self.assertEqual(r_off.status_code, 200, r_off.data)
            d_off = r_off.get_json()
            self.assertTrue(d_off["ok"])
            self.assertFalse(d_off["includeAudio"])
            self.assertEqual(d_off["clipCount"], 1)
            share_dir_off = svc.shares_root / "upper-1-audio-off"
            self.assertEqual(list(share_dir_off.glob("*.mp4")), [])
            out_clip_off = share_dir_off / d_off["items"][0]["srcRel"]
            self.assertTrue(out_clip_off.is_file())
            self.assertEqual(_audio_stream_count(out_clip_off), 0)
            self.assertEqual(_video_dims(out_clip_off), (ac.SHARE_PORTRAIT_W, ac.SHARE_PORTRAIT_H))

            html_off = client.get("/shares/upper-1-audio-off/").data.decode("utf-8")
            self.assertIn("Audio Off", html_off)
            self.assertIn("muted", html_off)
            self.assertIn("aspect-ratio:4/5", html_off)
            self.assertNotIn("Full Reel", html_off)

            # 2) includeAudio=true keeps audio track & renders unmuted player
            r_on = client.post("/api/shares/create", json={
                "sessionId": "sess-1",
                "slug": "upper-1-audio-on",
                "title": "Upper 1",
                "includeAudio": True,
                "items": [{
                    "exName": "Bench Press",
                    "subLabel": "Set 1 / 3",
                    "loadLabel": "225 lb × 5",
                    "lanUrl": f"/clips/2026-12-02/{clip_name}",
                }],
            })
            self.assertEqual(r_on.status_code, 200, r_on.data)
            d_on = r_on.get_json()
            self.assertTrue(d_on["includeAudio"])
            out_clip_on = svc.shares_root / "upper-1-audio-on" / d_on["items"][0]["srcRel"]
            self.assertEqual(_audio_stream_count(out_clip_on), 1)
            html_on = client.get("/shares/upper-1-audio-on/").data.decode("utf-8")
            self.assertIn("Audio On", html_on)

            r_list = client.get("/api/shares")
            self.assertEqual(r_list.status_code, 200)
            self.assertEqual(len(r_list.get_json()["shares"]), 2)

            # 3) Async /api/shares/start -> /api/shares/job/<id> populates pct up to 100
            r_start = client.post("/api/shares/start", json={
                "sessionId": "sess-1",
                "slug": "upper-1-async-pct",
                "title": "Upper 1",
                "includeAudio": False,
                "items": [{
                    "exName": "Bench Press",
                    "subLabel": "Set 1 / 3",
                    "loadLabel": "225 lb × 5",
                    "lanUrl": f"/clips/2026-12-02/{clip_name}",
                }],
            })
            self.assertEqual(r_start.status_code, 202, r_start.data)
            d_start = r_start.get_json()
            self.assertEqual(d_start.get("pct"), 5)
            job_id = d_start["jobId"]
            final_job = None
            for _ in range(80):
                rj = client.get(f"/api/shares/job/{job_id}")
                self.assertEqual(rj.status_code, 200)
                dj = rj.get_json()
                self.assertIsInstance(dj.get("pct"), int)
                if dj.get("status") == "done":
                    final_job = dj
                    break
                if dj.get("status") == "error":
                    self.fail(f"Async share job failed: {dj}")
                time.sleep(0.1)
            self.assertIsNotNone(final_job)
            self.assertEqual(final_job.get("pct"), 100)
            self.assertTrue(final_job["result"]["ok"])
        finally:
            svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_share_expiry_and_orphan_publish_pruning(self) -> None:
        ffmpeg = ac.resolve_tool_bin("ffmpeg", "ARMORY_CAM_FFMPEG")
        if not shutil.which(ffmpeg) and not Path(ffmpeg).is_file():
            self.skipTest("ffmpeg unavailable")

        tmp = Path(tempfile.mkdtemp(prefix="armory_share_pub_"))
        svc = ac.ArmoryCamService(root_dir=tmp / "srv", voice_autostart=False, drive_backup_dir="", share_publish_enabled=True)
        try:
            day_dir = svc.clips_root / "2026-12-02"
            day_dir.mkdir(parents=True, exist_ok=True)
            clip_name = "Squat_180000_bbb222.mp4"
            src_mp4 = day_dir / clip_name
            r_gen = subprocess.run(
                [
                    ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25:duration=1.5",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                    str(src_mp4),
                ],
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(r_gen.returncode, 0, r_gen.stderr)

            app = ac.create_app(svc)
            client = app.test_client()

            # Publish two shares via Tailscale Funnel base URL (instant, zero git repo) + verify Play All, OG/Twitter, trim & cache
            r1 = client.post("/api/shares/create", json={
                "sessionId": "s1",
                "slug": "old-lift",
                "title": "Old Lift",
                "retentionDays": 1,
                "items": [
                    {"exName": "Squat", "subLabel": "Set 1", "loadLabel": "315 lb × 5", "lanUrl": f"/clips/2026-12-02/{clip_name}"},
                    {"exName": "Squat", "subLabel": "Set 2 (Trimmed)", "loadLabel": "315 lb × 3", "lanUrl": f"/clips/2026-12-02/{clip_name}", "trimStartSec": 0.2, "trimEndSec": 1.0},
                ],
            })
            self.assertEqual(r1.status_code, 200, r1.data)
            d1 = r1.get_json()
            self.assertTrue(d1["publicReady"])
            self.assertEqual(d1["publicUrl"], f"{ac.SHARE_PUBLIC_BASE_URL}/old-lift/")
            self.assertTrue(d1["items"][0]["thumbDataUrl"].startswith("data:image/jpeg;base64,"))
            self.assertEqual(d1["items"][1]["durSec"], 1)
            self.assertGreater(d1["expiresAtMs"], d1["createdAtMs"])
            idx_html = (svc.shares_root / "old-lift" / "index.html").read_text(encoding="utf-8")
            self.assertIn('name="robots" content="noindex, nofollow"', idx_html)
            self.assertIn(f'property="og:image" content="{ac.SHARE_PUBLIC_BASE_URL}/old-lift/posters/', idx_html)
            self.assertIn('name="twitter:card" content="summary_large_image"', idx_html)
            self.assertIn('property="og:image:width"', idx_html)
            self.assertIn('class="clip-spds"', idx_html)
            self.assertNotIn('id="playAllBtn"', idx_html)
            self.assertIn("Auto-expires", idx_html)

            # share.json on disk must NOT store bloated thumbDataUrl, and .cache should be populated
            disk_json = json.loads((svc.shares_root / "old-lift" / "share.json").read_text(encoding="utf-8"))
            self.assertNotIn("thumbDataUrl", disk_json["items"][0])
            self.assertGreaterEqual(len(list((svc.shares_root / ".cache").glob("*.mp4"))), 2)

            r2 = client.post("/api/shares/create", json={
                "sessionId": "s2",
                "slug": "fresh-lift",
                "title": "Fresh Lift",
                "retentionDays": 7,
                "items": [{"exName": "Squat", "subLabel": "Top Set", "loadLabel": "325 lb × 5", "lanUrl": f"/clips/2026-12-02/{clip_name}"}],
            })
            self.assertEqual(r2.status_code, 200, r2.data)
            d2 = r2.get_json()

            # Prune at +2 days -> old-lift expires, fresh-lift stays, source clip stays
            prune_now = int(d1["createdAtMs"]) + 2 * 86_400_000
            r_pr = client.post("/api/shares/prune", json={"nowMs": prune_now})
            self.assertEqual(r_pr.status_code, 200)
            dp = r_pr.get_json()
            self.assertEqual(dp["removed"], ["old-lift"])
            self.assertFalse((svc.shares_root / "old-lift").exists())
            self.assertTrue((svc.shares_root / "fresh-lift").exists())
            self.assertTrue(src_mp4.is_file())
            self.assertGreater(d2["expiresAtMs"], prune_now)
        finally:
            svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_db_border_slice_rack_to_smith_wide_fallback(self) -> None:
        self.assertTrue(ac.is_roaming_db_exercise("Rear Delt Fly"))
        self.assertTrue(ac.is_roaming_db_exercise("Dumbbell Curl"))
        self.assertTrue(ac.is_roaming_db_exercise("Dumbbell Row"))
        self.assertTrue(ac.is_roaming_db_exercise("Seated Dumbbell Shoulder Press"))
        self.assertFalse(ac.is_roaming_db_exercise("Barbell Bench Press"))
        self.assertFalse(ac.is_roaming_db_exercise("Lat Pulldown"))
        self.assertFalse(ac.is_roaming_db_exercise("Chest Fly Machine"))
        self.assertFalse(ac.is_roaming_db_exercise("Seated Cable Row"))

        tmp = Path(tempfile.mkdtemp(prefix="armory_db_spill_"))
        svc = ac.ArmoryCamService(root_dir=tmp, voice_autostart=False, drive_backup_dir="", share_publish_enabled=False)
        try:
            import cv2
            import numpy as np

            rack_crop = [0.312, 0.1198, 0.78, 1.0]
            wide_crop = [0.4392, 0.0, 0.9316, 1.0]
            svc.cameras = [
                ac.CameraConfig(name="Rack Cam", slug="rack_cam", rtsp_url="", enabled=True, crop=tuple(rack_crop)),
                ac.CameraConfig(name="Smith Wide", slug="smith_wide", rtsp_url="", enabled=True, crop=tuple(wide_crop), source_slug="rack_cam"),
            ]

            def _write_seg(path: Path, box_x0: float, box_x1: float, *, toggle: int = 0) -> None:
                h, w = 90, 160
                fourcc = cv2.VideoWriter_fourcc(*"mp4v")
                vw = cv2.VideoWriter(str(path), fourcc, 10.0, (w, h))
                for f in range(4):
                    img = np.zeros((h, w, 3), dtype=np.uint8)
                    val = 220 if (f + toggle) % 2 == 0 else 40
                    x0 = int(round(box_x0 * w))
                    x1 = int(round(box_x1 * w))
                    img[24:76, x0:x1] = val
                    vw.write(img)
                vw.release()

            clean_dir = tmp / "clean"
            clean_dir.mkdir(parents=True, exist_ok=True)
            clean_segs: list[Path] = []
            for idx in range(10):
                p = clean_dir / f"seg_{idx:02d}.mp4"
                # 8 frames inside Rack Cam (0.48..0.72), 2 frames with far-right passerby blip (0.85..0.91)
                if idx in (3, 7):
                    _write_seg(p, 0.85, 0.91, toggle=idx)
                else:
                    _write_seg(p, 0.48, 0.72, toggle=idx)
                clean_segs.append(p)
            res_clean = ac.measure_rack_right_border_spill(clean_segs, rack_crop, wide_crop)
            self.assertFalse(res_clean["shouldFallback"])

            spill_dir = tmp / "spill"
            spill_dir.mkdir(parents=True, exist_ok=True)
            spill_segs: list[Path] = []
            now_ms = int(time.time() * 1000)
            seg_objs: list[ac.RingSegment] = []
            for idx in range(10):
                p = spill_dir / f"seg_{idx:02d}.mp4"
                _write_seg(p, 0.71, 0.87, toggle=idx)
                spill_segs.append(p)
                seg_objs.append(ac.SegmentInfo(path=p, start_ms=now_ms - 20_000 + idx * 2000, end_ms=now_ms - 18_000 + idx * 2000, energy=0.5, camera="rack_cam"))
            res_spill = ac.measure_rack_right_border_spill(spill_segs, rack_crop, wide_crop)
            self.assertTrue(res_spill["shouldFallback"])
            self.assertGreaterEqual(res_spill["connectedFrac"], 0.40)

            with (
                mock.patch.object(svc, "find_segments", return_value=seg_objs),
                mock.patch.object(svc, "_encode_segments_mp4", side_effect=lambda _s, _c, _st, _en, out, **_k: (out.write_bytes(b"mp4"), True)[1]),
                mock.patch.object(svc, "_probe_duration_sec", return_value=20),
                mock.patch.object(svc, "mirror_clip_to_drive", return_value={}),
            ):
                m_db = svc.cut_clip("s1", "Rear Delt Fly", now_ms - 20_000, now_ms, "Rack Cam", include_audio=False)
                self.assertIsNotNone(m_db)
                self.assertEqual(m_db["camera"], "Rack Cam")
                self.assertFalse(m_db.get("autoWideFallback", False))

                m_barbell = svc.cut_clip("s1", "Barbell Bench Press", now_ms - 20_000, now_ms, "Rack Cam", include_audio=False)
                self.assertIsNotNone(m_barbell)
                self.assertEqual(m_barbell["camera"], "Rack Cam")
                self.assertFalse(m_barbell.get("autoWideFallback", False))
        finally:
            svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_async_share_job_start_and_poll_progress(self) -> None:
        ffmpeg = ac.resolve_tool_bin("ffmpeg", "ARMORY_CAM_FFMPEG")
        if not shutil.which(ffmpeg) and not Path(ffmpeg).is_file():
            self.skipTest("ffmpeg unavailable")

        tmp = Path(tempfile.mkdtemp(prefix="armory_share_job_"))
        svc = ac.ArmoryCamService(root_dir=tmp, voice_autostart=False, drive_backup_dir="", share_publish_enabled=False)
        try:
            day_dir = svc.clips_root / "2026-12-02"
            day_dir.mkdir(parents=True, exist_ok=True)
            clip_name = "OHP_180000_ccc333.mp4"
            src_mp4 = day_dir / clip_name
            r_gen = subprocess.run(
                [
                    ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25:duration=1.2",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                    str(src_mp4),
                ],
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(r_gen.returncode, 0, r_gen.stderr)

            app = ac.create_app(svc)
            client = app.test_client()

            r_start = client.post("/api/shares/start", json={
                "sessionId": "sj-1",
                "slug": "async-job-demo",
                "title": "Async Job Demo",
                "includeAudio": False,
                "items": [{
                    "exName": "Overhead Press",
                    "subLabel": "Top Set",
                    "loadLabel": "130 lb × 12",
                    "lanUrl": f"/clips/2026-12-02/{clip_name}",
                }],
            })
            self.assertEqual(r_start.status_code, 202, r_start.data)
            job_id = r_start.get_json()["jobId"]

            final = None
            for _ in range(80):
                rj = client.get(f"/api/shares/job/{job_id}")
                self.assertEqual(rj.status_code, 200)
                data = rj.get_json()
                if data["status"] != "running":
                    final = data
                    break
                time.sleep(0.1)
            self.assertIsNotNone(final)
            self.assertEqual(final["status"], "done", final)
            self.assertEqual(final["result"]["slug"], "async-job-demo")
            self.assertEqual(final["result"]["clipCount"], 1)

            # Error reporting when no matching clips exist
            r_err_start = client.post("/api/shares/start", json={
                "sessionId": "sj-missing",
                "title": "Missing Clips",
                "items": [{"exName": "Squat", "subLabel": "Set 1", "loadLabel": "225", "lanUrl": "/clips/2026-12-02/does_not_exist.mp4"}],
            })
            self.assertEqual(r_err_start.status_code, 202)
            ejid = r_err_start.get_json()["jobId"]
            efinal = None
            for _ in range(40):
                erj = client.get(f"/api/shares/job/{ejid}").get_json()
                if erj["status"] != "running":
                    efinal = erj
                    break
                time.sleep(0.05)
            self.assertIsNotNone(efinal)
            self.assertEqual(efinal["status"], "error")
            self.assertIn("exist on OptiPlex", efinal["error"])
        finally:
            svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_unique_share_slugs_peek_html_and_suggest_rep_windows(self) -> None:
        ffmpeg = ac.resolve_tool_bin("ffmpeg", "ARMORY_CAM_FFMPEG")
        if not shutil.which(ffmpeg) and not Path(ffmpeg).is_file():
            self.skipTest("ffmpeg unavailable")

        tmp = Path(tempfile.mkdtemp(prefix="armory_peek_"))
        svc = ac.ArmoryCamService(root_dir=tmp / "srv", voice_autostart=False, drive_backup_dir="", share_publish_enabled=True)
        try:
            day_dir = svc.clips_root / "2026-12-10"
            day_dir.mkdir(parents=True, exist_ok=True)
            clip_hold = "Triceps_Isometric_Hold_195123_aaa111.mp4"
            clip_rep = "Low_Bar_Squat_201046_bbb222.mp4"
            for cname, dur in ((clip_hold, "14"), (clip_rep, "24")):
                r_gen = subprocess.run(
                    [
                        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                        "-f", "lavfi", "-i", f"testsrc2=size=640x360:rate=24:duration={dur}",
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                        str(day_dir / cname),
                    ],
                    capture_output=True, text=True, timeout=30,
                )
                self.assertEqual(r_gen.returncode, 0, r_gen.stderr)

            app = ac.create_app(svc)
            client = app.test_client()

            # 1) Unique non-overwriting share slugs + merged 720x900 fast-stream peek one-pager + workoutRows
            r1 = client.post("/api/shares/create", json={
                "sessionId": "s-uniq",
                "slug": "lower-1-shared",
                "title": "Lower 1",
                "summaryMeta": "53m · 12 sets · 27,771 lb",
                "prCount": 2,
                "shareMode": "peek",
                "includeAudio": True,
                "workoutRows": [
                    {"exName": "Low Bar Squat", "summary": "275×5 · 5 · 10 lb"},
                    {"exName": "Triceps Isometric Hold", "summary": "2×45s @ 50 lb", "prLabel": "10RM"},
                    {"exName": "Standing Calf Raise", "summary": "3×10 @ 230 lb"},
                ],
                "items": [
                    {
                        "exName": "Low Bar Squat",
                        "subLabel": "Set 3 / 3 · Top Set",
                        "loadLabel": "275 lb × 10",
                        "peekLabel": "Reps 4–6 of 10",
                        "lanUrl": f"/clips/2026-12-10/{clip_rep}",
                        "trimStartSec": 2.0,
                        "trimEndSec": 5.5,
                    },
                    {
                        "exName": "Triceps Isometric Hold",
                        "subLabel": "Set 1 / 2",
                        "loadLabel": "50 lb × 45s",
                        "peekLabel": "4s hold peek",
                        "lanUrl": f"/clips/2026-12-10/{clip_hold}",
                        "trimStartSec": 1.0,
                        "trimEndSec": 5.0,
                    },
                ],
            })
            self.assertEqual(r1.status_code, 200, r1.data)
            d1 = r1.get_json()
            self.assertEqual(d1["slug"], "lower-1-shared")
            self.assertEqual(d1["shareMode"], "peek")
            self.assertEqual(d1["reelRel"], "clips/peek_reel.mp4")
            self.assertEqual(d1["clipCount"], 2)
            self.assertEqual(len(d1["segments"]), 2)
            self.assertEqual(len(d1["workoutRows"]), 3)
            self.assertLess(d1["segments"][0]["startSec"], d1["segments"][0]["endSec"])
            self.assertLess(d1["segments"][1]["startSec"], d1["segments"][1]["endSec"])
            share_clips_1 = list((svc.shares_root / "lower-1-shared" / "clips").glob("*.mp4"))
            self.assertEqual([p.name for p in share_clips_1], ["peek_reel.mp4"])
            pr_v = subprocess.run(
                [ac.resolve_tool_bin("ffprobe", "ARMORY_CAM_FFPROBE"), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "json", str(share_clips_1[0])],
                capture_output=True, text=True, check=True,
            )
            st_v = json.loads(pr_v.stdout)["streams"][0]
            self.assertEqual((st_v["width"], st_v["height"]), (ac.SHARE_PEEK_W, ac.SHARE_PEEK_H))
            html_1 = (svc.shares_root / "lower-1-shared" / "index.html").read_text(encoding="utf-8")
            self.assertIn("ARMORY <b>FIT</b> <span>· 3-REP PEEK</span>", html_1)
            self.assertIn("height:100dvh;overflow:hidden", html_1)
            self.assertIn('muted loop playsinline preload="auto"', html_1)
            self.assertIn("TARGET_BUF_SEC", html_1)
            self.assertIn("buf-spin", html_1)
            self.assertIn("53m · 12 sets · 27,771 lb", html_1)
            self.assertIn("275×5 · 5 · 10 lb", html_1)
            self.assertIn("Standing Calf Raise", html_1)
            self.assertIn("wo-row unfilmed", html_1)

            r2 = client.post("/api/shares/create", json={
                "sessionId": "s-uniq",
                "slug": "lower-1-shared",
                "title": "Lower 1",
                "items": [{"exName": "Low Bar Squat", "subLabel": "Set 1 / 3", "loadLabel": "275 lb × 5", "lanUrl": f"/clips/2026-12-10/{clip_rep}"}],
            })
            self.assertEqual(r2.status_code, 200, r2.data)
            d2 = r2.get_json()
            self.assertNotEqual(d2["slug"], "lower-1-shared")
            self.assertTrue(d2["slug"].startswith("lower-1-shared-"))
            # Original share preserved untouched
            orig_disk = json.loads((svc.shares_root / "lower-1-shared" / "share.json").read_text(encoding="utf-8"))
            self.assertEqual(orig_disk["items"][0]["peekLabel"], "Reps 4–6 of 10")

            # Explicit overwrite=True replaces in place
            r3 = client.post("/api/shares/create", json={
                "sessionId": "s-uniq",
                "slug": "lower-1-shared",
                "overwrite": True,
                "title": "Lower 1 Restored",
                "items": [{"exName": "Low Bar Squat", "subLabel": "Restored", "loadLabel": "275 lb × 10", "lanUrl": f"/clips/2026-12-10/{clip_rep}"}],
            })
            self.assertEqual(r3.status_code, 200, r3.data)
            self.assertEqual(r3.get_json()["slug"], "lower-1-shared")
            restored_disk = json.loads((svc.shares_root / "lower-1-shared" / "share.json").read_text(encoding="utf-8"))
            self.assertEqual(restored_disk["title"], "Lower 1 Restored")

            # 2) suggest_rep_windows handles timed holds, short sets, and rep-based clips (mocked bar_tracker)
            fake_times = np.linspace(0.0, 24.0, 241)
            fake_ext = [(10 + k * 10, float(k % 2), "min" if k % 2 == 0 else "max") for k in range(21)]
            with mock.patch.object(ac.bt, "extract_equipment_track", return_value={"extrema": fake_ext, "times": fake_times}):
                r_sug = client.post("/api/clips/suggest_rep_windows", json={
                    "repCount": 3,
                    "items": [
                        {
                            "key": "k-hold",
                            "exName": "Triceps Isometric Hold",
                            "exType": "time",
                            "camera": "Rack Cam",
                            "lanUrl": f"/clips/2026-12-10/{clip_hold}",
                        },
                        {
                            "key": "k-short",
                            "exName": "Low Bar Squat",
                            "exType": "barbell",
                            "loggedReps": 3,
                            "camera": "Rack Cam",
                            "lanUrl": f"/clips/2026-12-10/{clip_rep}",
                        },
                        {
                            "key": "k-reps",
                            "exName": "Low Bar Squat",
                            "exType": "barbell",
                            "loggedReps": 10,
                            "camera": "Rack Cam",
                            "lanUrl": f"/clips/2026-12-10/{clip_rep}",
                        },
                    ],
                })
            self.assertEqual(r_sug.status_code, 200, r_sug.data)
            ds = r_sug.get_json()
            self.assertTrue(ds["ok"])
            by_k = {it["key"]: it for it in ds["items"]}
            self.assertEqual(by_k["k-hold"]["mode"], "hold")
            self.assertEqual(by_k["k-hold"]["suggested"]["durSec"], 8.0)
            self.assertEqual(by_k["k-short"]["mode"], "full")
            self.assertEqual(by_k["k-reps"]["mode"], "reps")
            self.assertEqual(by_k["k-reps"]["totalReps"], 10)
            self.assertEqual(by_k["k-reps"]["suggested"]["startIdx"], 3)
            self.assertEqual(by_k["k-reps"]["suggested"]["endIdx"], 5)
            self.assertEqual(by_k["k-reps"]["suggested"]["cadenceScore"], 100)

            # 3) repCount=1 produces singular "Rep X of 10" and peekRepCount=1 renders 1-REP PEEK eyebrow
            with mock.patch.object(ac.bt, "extract_equipment_track", return_value={"extrema": fake_ext, "times": fake_times}):
                r_sug1 = client.post("/api/clips/suggest_rep_windows", json={
                    "repCount": 1,
                    "items": [{
                        "key": "k-r1",
                        "exName": "Low Bar Squat",
                        "exType": "barbell",
                        "loggedReps": 10,
                        "camera": "Rack Cam",
                        "lanUrl": f"/clips/2026-12-10/{clip_rep}",
                    }],
                })
            self.assertEqual(r_sug1.status_code, 200, r_sug1.data)
            ds1 = r_sug1.get_json()["items"][0]
            self.assertEqual(ds1["suggested"]["label"], "Rep 5 of 10")

            r_pk1 = client.post("/api/shares/create", json={
                "sessionId": "s-uniq1",
                "slug": "lower-1-peek-one",
                "title": "Lower 1",
                "shareMode": "peek",
                "peekRepCount": 1,
                "includeAudio": False,
                "items": [{
                    "exName": "Low Bar Squat",
                    "subLabel": "Set 3 / 3",
                    "loadLabel": "275 lb × 10",
                    "peekLabel": "Rep 5 of 10",
                    "lanUrl": f"/clips/2026-12-10/{clip_rep}",
                    "trimStartSec": 8.0,
                    "trimEndSec": 11.0,
                }],
            })
            self.assertEqual(r_pk1.status_code, 200, r_pk1.data)
            html_pk1 = (svc.shares_root / "lower-1-peek-one" / "index.html").read_text(encoding="utf-8")
            self.assertIn("ARMORY <b>FIT</b> <span>· 1-REP PEEK</span>", html_pk1)
        finally:
            svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_api_clip_auto_trim_bounds_and_missing_clip(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_autotrim_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp, voice_autostart=False, drive_backup_dir="")
            app = ac.create_app(svc)
            client = app.test_client()

            r_404 = client.post("/api/clip/auto-trim", json={"fileName": "missing_clip.mp4"})
            self.assertEqual(r_404.status_code, 404)

            day_dir = svc.clips_root / "2026-12-03"
            day_dir.mkdir(parents=True, exist_ok=True)
            mp4_path = day_dir / "Bench_autotrim_test.mp4"
            # Synthesize 8s MP4: 2.5s static -> 3s moving bright box -> 2.5s static
            w, h, fps = 320, 240, 10
            fourcc = cv2.VideoWriter_fourcc(*"mp4v")
            vw = cv2.VideoWriter(str(mp4_path), fourcc, float(fps), (w, h))
            try:
                for fi in range(80):
                    frame = np.zeros((h, w, 3), dtype=np.uint8)
                    if 25 <= fi < 55:
                        x = 40 + ((fi - 25) * 6) % 180
                        cv2.rectangle(frame, (x, 60), (x + 60, 160), (240, 240, 240), -1)
                    vw.write(frame)
            finally:
                vw.release()

            r_ok = client.post(
                "/api/clip/auto-trim",
                json={
                    "lanUrl": "/clips/2026-12-03/Bench_autotrim_test.mp4",
                    "fileName": "Bench_autotrim_test.mp4",
                    "camera": "Rack Cam",
                    "equip": "bb",
                    "exName": "Barbell Bench Press",
                },
            )
            self.assertEqual(r_ok.status_code, 200)
            body = r_ok.get_json()
            self.assertTrue(body["ok"])
            self.assertGreaterEqual(body["durationSec"], 7.5)
            self.assertGreaterEqual(body["endSec"], body["startSec"] + 1.5)
            self.assertTrue(body["trimmed"])
            self.assertLess(body["endSec"] - body["startSec"], body["durationSec"] - 0.8)
        finally:
            svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)
    def test_voice_triggers_prompt_and_local_interception(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_show_trig_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp)
            tts_spoken: list[str] = []
            svc.voice._speak_fn = lambda txt: (tts_spoken.append(txt), True)[1]

            prompt, hotwords = rv.build_whisper_prompt("armory")
            self.assertIn("I just hit a PR", prompt)
            self.assertIn("I PR'd", prompt)
            self.assertIn("new PR", prompt)
            self.assertIn("Matt just got here", prompt)
            self.assertIn("Ryder is here", prompt)
            self.assertIn("Jared and Mark", prompt)

            sd_dir = svc.shows
            self.assertEqual(sd_dir.get_show("pr").name, "PR")
            self.assertFalse(any("matt" in t.lower() for t in sd_dir.get_show("pr").triggers))
            self.assertEqual(sd_dir.match_voice_command("Armory, I just hit a PR")["showId"], "pr")
            self.assertEqual(sd_dir.match_voice_command("Hey Armory hit a p.r.")["showId"], "pr")
            for pr_phrase in (
                "Armory, I PR'd",
                "Armory, I P.R.'d",
                "Armory, Ryder just PR'd",
                "Armory, I just hit a PR",
                "Armory, we broke a PR",
                "Armory, new PR",
                "Armory, PR",
            ):
                self.assertEqual(sd_dir.match_voice_command(pr_phrase)["showId"], "pr", msg=pr_phrase)
            self.assertEqual(sd_dir.match_voice_command("Armory Matt just got here")["showId"], "matt_walkin")
            self.assertEqual(sd_dir.match_voice_command("Armory Matt's in the gym")["showId"], "matt_walkin")
            self.assertEqual(sd_dir.match_voice_command("Armory, Matt is here")["showId"], "matt_walkin")
            self.assertEqual(sd_dir.match_voice_command("Armory Ryder is here")["showId"], "ryder_walkin")
            self.assertEqual(sd_dir.match_voice_command("Armory Rider debut")["showId"], "ryder_walkin")
            self.assertEqual(sd_dir.match_voice_command("Armory Jared and Mark are here")["showId"], "jared_mark_walkin")
            # Unfinished Josh/Gabe templates are disabled by default so ASR hallucinations never misfire them
            self.assertIsNone(sd_dir.match_voice_command("Armory Gabe is here"))
            self.assertIsNone(sd_dir.match_voice_command("Armory Josh is here"))
            sd_dir.update_show("gabe_walkin", {"enabled": True}, rebuild=False)
            sd_dir.update_show("josh_walkin", {"enabled": True}, rebuild=False)
            self.assertEqual(sd_dir.match_voice_command("Armory Gabe is here")["showId"], "gabe_walkin")
            self.assertEqual(sd_dir.match_voice_command("Armory Josh is here")["showId"], "josh_walkin")
            self.assertEqual(sd_dir.match_voice_command("Hey Armory, we have guests")["showId"], "welcome_armory")
            self.assertEqual(sd_dir.match_voice_command("Armory welcome to the armory")["showId"], "welcome_armory")
            self.assertEqual(sd_dir.match_voice_command("Armory stop show")["action"], "stop")
            self.assertIsNone(sd_dir.match_voice_command("Armory, incline press 185 for 6"))
            self.assertIsNone(sd_dir.match_voice_command("Armory 225 for 8"))
            self.assertIsNone(sd_dir.match_voice_command("Armory open the gym"))

            # Disabling pr cleanly disables both trigger matching and the PR fallback
            sd_dir.shows["pr"].enabled = False
            self.assertIsNone(sd_dir.match_voice_command("Armory, I PR'd"))
            sd_dir.shows["pr"].enabled = True

            # Voice injection for pr fires locally, stays off Pixel SSE, and suppresses S330 TTS readback
            with mock.patch.object(svc.shows, "fire_show", return_value={"ok": True, "showId": "pr", "showName": "PR"}) as m_fire:
                svc.voice._stop_event.clear()
                ev = svc.voice.inject_transcript("Armory, I just hit a PR")
                self.assertTrue(ev["localHandled"])
                m_fire.assert_called_once_with("pr", async_run=True, source="voice", caller="Armory, I just hit a PR")
                self.assertEqual(tts_spoken, [])
        finally:
            svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_anti_roller_coaster_ordering_and_emergency_stop(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_show_arc_"))
        try:
            events: list[tuple[str, Any]] = []
            denon_db = {"val": -30.0}  # MV50

            def fake_denon_get(url: str, _to: float) -> tuple[int, bytes]:
                if "formMainZone_MainZoneXmlStatus.xml" in url:
                    return 200, (
                        f"<item><Power><value>ON</value></Power>"
                        f"<InputFuncSelect><value>MPLAY</value></InputFuncSelect>"
                        f"<MasterVolume><value>{denon_db['val']:.1f}</value></MasterVolume>"
                        f"<Mute><value>off</value></Mute></item>"
                    ).encode("ascii")
                if "formiPhoneAppDirect.xml?" in url:
                    cmd = url.split("?", 1)[1]
                    events.append(("denon", cmd))
                    return 200, b""
                return 404, b""

            def fake_cube_post(url: str, body: bytes, _hdrs: dict[str, str] | None, _to: float) -> tuple[int, bytes]:
                events.append(("cube_play" if "/play" in url else "cube_stop", url, len(body)))
                return 200, b'{"ok":true,"queued":true}'

            ha_cfg = ha.HouseAudioConfig(
                denon_enabled=True,
                denon_host="192.168.1.15",
                cube_enabled=True,
                cube_host="192.168.1.151",
                cube_port=8767,
            )
            ham = ha.HouseAudioManager(
                root_dir=tmp,
                config=ha_cfg,
                allow_network=False,
                denon_http_get=fake_denon_get,
                cube_http_post=fake_cube_post,
                sleep_fn=lambda _s: None,
            )
            director = sd.ShowDirector(
                root_dir=tmp,
                house_audio=ham,
                allow_network=False,
                sleep_fn=lambda _s: None,
            )
            res = director.fire_show("pr", async_run=False)
            self.assertTrue(res["ok"])

            # Verify strict ordering: Cube duck play BEFORE first upward Denon MV ramp
            cube_idx = next(i for i, e in enumerate(events) if e[0] == "cube_play")
            mv_indices = [i for i, e in enumerate(events) if e[0] == "denon" and str(e[1]).startswith("MV")]
            self.assertGreater(len(mv_indices), 2)
            self.assertLess(cube_idx, mv_indices[0])
            cube_url = events[cube_idx][1]
            self.assertIn("mode=duck", cube_url)
            self.assertIn("gain=1.00", cube_url)
            self.assertIn("sync=0", cube_url)

            # Denon ramps up to MV70 (-10 dB) and then BACK DOWN to MV50 (-30 dB), never exceeding MV70
            mv_cmds = [events[i][1] for i in mv_indices]
            self.assertIn("MV70", mv_cmds)
            self.assertEqual(mv_cmds[-1], "MV50")
            self.assertFalse(any(c > "MV75" for c in mv_cmds if len(c) == 4))

            # Emergency cancel mid-show MUST restore Denon down BEFORE calling cube.stop()
            events.clear()
            cancel_ev = threading.Event()

            def cancel_during_play(sec: float) -> None:
                if sec > 1.0:
                    cancel_ev.set()

            director_cancel = sd.ShowDirector(
                root_dir=tmp,
                house_audio=ham,
                allow_network=False,
                sleep_fn=cancel_during_play,
            )
            spec = director_cancel.get_show("pr")
            assert spec is not None
            director_cancel._active_run_id = 99
            c_res = director_cancel._run_show_sequence(spec, 99, cancel_ev)
            self.assertTrue(c_res.get("canceled"))
            stop_idx = next(i for i, e in enumerate(events) if e[0] == "cube_stop")
            restore_mv50_idx = max(i for i, e in enumerate(events) if e == ("denon", "MV50"))
            self.assertLess(restore_mv50_idx, stop_idx)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_ryder_three_screen_and_fx_hooks_choreography(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_ryder_"))
        try:
            trace: list[tuple[str, str]] = []
            adb_cmds: list[list[str]] = []

            def fake_runner(cmd: list[str], _timeout: float) -> tuple[int, str, str]:
                adb_cmds.append(cmd)
                if "devices" in cmd:
                    return 0, (
                        "List of devices attached\n"
                        "192.168.1.230:5555\tdevice\n"
                        "192.168.1.151:5555\tdevice\n"
                        "192.168.1.204:5555\tdevice\n"
                    ), ""
                return 0, "ok", ""

            fake_adb = ac.FireTvAdbController(adb_bin="adb", runner=fake_runner, settle_sec=0.0)

            def fake_http_get(url: str, _to: float) -> tuple[int, bytes]:
                trace.append(("http_get", url))
                if "formMainZone_MainZoneXmlStatus.xml" in url:
                    return 200, b"<item><Power><value>ON</value></Power><InputFuncSelect><value>MPLAY</value></InputFuncSelect><MasterVolume><value>-30.0</value></MasterVolume><Mute><value>off</value></Mute></item>"
                if "192.168.1.88:8060/query/device-info" in url:
                    return 200, b"<device-info><power-mode>Ready</power-mode></device-info>"
                return 200, b"ok"

            def fake_http_post(url: str, body: bytes, _hdrs: dict[str, str] | None, _to: float) -> tuple[int, bytes]:
                trace.append(("http_post", url))
                return 200, b'{"ok":true,"queued":true}'

            ha_cfg = ha.HouseAudioConfig(denon_enabled=True, denon_host="192.168.1.15", cube_enabled=True, cube_host="192.168.1.151")
            ham = ha.HouseAudioManager(root_dir=tmp, config=ha_cfg, allow_network=False, denon_http_get=fake_http_get, cube_http_post=fake_http_post, sleep_fn=lambda _s: None)
            wb_cfg = ac.WallboardConfig(fire_tv_host="192.168.1.204")
            disp = dc.GymDisplayController(
                config=dc.GymDisplaysConfig(
                    primary=dc.PrimaryDisplayConfig(host="192.168.1.230"),
                    spin=dc.SpinDisplayConfig(host="192.168.1.88", auto_denon_dual=True),
                    cube_host="192.168.1.151",
                ),
                adb_controller=fake_adb,
                denon_client=ham.denon,
                wake_wallboard_fn=lambda force=True: (trace.append(("wb", "wake")), {"ok": True})[1],
                http_get=fake_http_get,
                http_post=fake_http_post,
                sleep_fn=lambda _s: None,
                allow_network=False,
            )
            director = sd.ShowDirector(
                root_dir=tmp,
                house_audio=ham,
                displays=disp,
                adb_controller=fake_adb,
                wallboard_cfg_fn=lambda: wb_cfg,
                allow_network=False,
                http_get=fake_http_get,
                sleep_fn=lambda _s: None,
            )
            director.update_fx_hooks({"lightsHost": "192.168.1.60", "fogHost": "192.168.1.61", "fogBurstSec": 4.5})
            res = director.fire_show("ryder_walkin", async_run=False)
            self.assertTrue(res["ok"])

            urls = [u for k, u in trace if k == "http_get"]
            self.assertIn("http://192.168.1.60/rpc/Switch.Set?id=0&on=false", urls)
            # Ryder uses dedicated 30s fog burst (while leaving other shows' 4.5s default intact)
            self.assertIn("http://192.168.1.61/rpc/Switch.Set?id=0&on=true&toggle_after=30", urls)
            # Lightning flash + 2x flash + 10x 0.25s strobe pulses + full lights on = 14+ ON triggers
            self.assertGreaterEqual(urls.count("http://192.168.1.60/rpc/Switch.Set?id=0&on=true"), 14)
            # Denon Dual HDMI Out (AUTO) + MV70 -> post-1:20 MV55 drop!
            self.assertTrue(any("VSMONIAUTO" in u for u in urls))
            self.assertTrue(any("MV70" in u for u in urls))
            mv70_idx = next(i for i, u in enumerate(urls) if "MV70" in u)
            last_mv55_idx = max(i for i, u in enumerate(urls) if "MV55" in u)
            self.assertGreater(last_mv55_idx, mv70_idx)
            mv_cmds = [u.split("?", 1)[1] for u in urls if "formiPhoneAppDirect.xml?MV" in u]
            self.assertEqual(mv_cmds[-1], "MV55")

            # Cube plays intro (takeover) then 1:20 overlay in mode=duck BEFORE Denon drops MV70->MV55
            cube_posts = [u for k, u in trace if k == "http_post" and "192.168.1.151:8767/play" in u]
            self.assertGreaterEqual(len(cube_posts), 2)
            self.assertIn("mode=duck", cube_posts[-1])
            self.assertIn("gain=1.00", cube_posts[-1])

            posts = [u for k, u in trace if k == "http_post"]
            self.assertIn("http://192.168.1.88:8060/keypress/PowerOn", posts)
            self.assertIn("http://192.168.1.88:8060/keypress/InputHDMI1", posts)
            self.assertIn(("wb", "wake"), trace)
            joined_adb = [" ".join(c) for c in adb_cmds]
            self.assertTrue(any("192.168.1.204:5555" in s and "media volume --stream 3 --set 0" in s for s in joined_adb))
            self.assertTrue(any("192.168.1.204:5555" in s and "05vwKMySzKw" in s for s in joined_adb))
            self.assertTrue(any("192.168.1.151:5555" in s and "05vwKMySzKw" in s for s in joined_adb))
            # Wallboard TV MUST force-stop YouTube and relaunch /wallboard when 3-screen show finishes
            idx_yt_stop = next(
                (i for i, s in enumerate(joined_adb) if "192.168.1.204:5555" in s and "force-stop com.amazon.firetv.youtube" in s),
                -1,
            )
            self.assertGreaterEqual(idx_yt_stop, 0)
            self.assertTrue(
                any(
                    "192.168.1.204:5555" in s and "am start" in s and "/wallboard" in s
                    for s in joined_adb[idx_yt_stop:]
                )
            )

            # Visual FX cues logged for on-screen SSE simulator
            cue_tags = [c["tag"] for c in director.recent_cues]
            for req_tag in ("lights_off", "fog", "flash", "screens", "pulse", "lights_on", "overlay", "denon_drop", "ended"):
                self.assertIn(req_tag, cue_tags)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_show_api_preview_onset_and_song_upload_trim(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_show_api_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp)
            app = ac.create_app(svc)
            client = app.test_client()

            dash = client.get("/").get_data(as_text=True)
            self.assertIn("Walk-Ins &amp; PR Drop-Ins (Show Lab)", dash)
            self.assertIn("devRyderBox", dash)
            self.assertIn("shStopAllBtn", dash)
            for fn_sig in (
                "function syncShowActiveBadge(",
                "function populateFxHookInputs(",
                "function populateTtsProviders(",
                "function populateRyderDevPanel(",
                "function renderShows(",
            ):
                self.assertIn(fn_sig, dash)

            v_resp = client.get("/api/shows/voices")
            self.assertEqual(v_resp.status_code, 200)
            self.assertEqual(v_resp.get_json()["defaultVoice"], sd.DEFAULT_ANNOUNCER_VOICE)

            ov_resp = client.get("/api/shows/ryder_walkin/overlay.wav")
            self.assertEqual(ov_resp.status_code, 200)
            self.assertEqual(ov_resp.mimetype, "audio/wav")

            # Banned legacy robotic voice auto-upgrades cleanly & never clips on master chain
            upgraded = sd.ShowSpec.from_dict({"id": "t1", "announcerVoice": "en-US-ChristopherNeural"})
            self.assertEqual(upgraded.announcer_voice, sd.DEFAULT_ANNOUNCER_VOICE)
            raw_sig = 0.9 * np.sin(2.0 * np.pi * 140.0 * np.linspace(0, 0.5, 12000, endpoint=False, dtype=np.float32))
            mastered = sd.master_announcer_stereo(raw_sig, 24000, boost_db=5.0)
            self.assertLessEqual(float(np.max(np.abs(mastered))), 0.92)

            # Real studio SFX WAV hooks: HouseAudio pr_fanfare uses sfx/pr_bell_crowd.wav when present
            sent_bodies: list[bytes] = []
            (tmp / "sfx").mkdir(parents=True, exist_ok=True)
            bell_wav = sd.encode_stereo_pcm16_wav(
                np.ones((4800, 2), dtype=np.float32) * 0.25, sr=48000
            )
            (tmp / "sfx" / "pr_bell_crowd.wav").write_bytes(bell_wav)
            ham_bell = ha.HouseAudioManager(
                root_dir=tmp,
                config=ha.HouseAudioConfig(cube_enabled=True, cube_host="192.168.1.151"),
                allow_network=False,
                cube_http_post=lambda _u, body, _h, _t: (sent_bodies.append(body), (200, b'{"ok":true}'))[1],
            )
            tp = ham_bell.test_play(kind="pr_fanfare", target="cube")
            self.assertTrue(tp["ok"])
            self.assertEqual(sent_bodies[0], bell_wav)
            self.assertGreater(len(ha.synth_pr_fanfare()), 1000)

            # ShowDirector loads shows/fx/{thunder_rumble,thunder_crack,stadium_crowd}.wav when present
            fx_dir = tmp / "shows" / "fx"
            fx_dir.mkdir(parents=True, exist_ok=True)
            for fn in ("thunder_rumble.wav", "thunder_crack.wav", "stadium_crowd.wav"):
                marker = np.ones((sd.SHOW_SR * 2, 2), dtype=np.float32) * 0.20
                (fx_dir / fn).write_bytes(sd.encode_stereo_pcm16_wav(marker, sr=sd.SHOW_SR))
            rb = svc.shows.build_show_preview("ryder_walkin", force=True)
            self.assertTrue(rb["ok"])

            lst = client.get("/api/shows")
            self.assertEqual(lst.status_code, 200)
            j_lst = lst.get_json()
            self.assertTrue(j_lst["ok"])
            ids = {s["id"] for s in j_lst["shows"]}
            self.assertEqual(
                ids,
                {
                    "pr",
                    "matt_walkin",
                    "ryder_walkin",
                    "jenna_walkin",
                    "avenleigh_walkin",
                    "jared_mark_walkin",
                    "jared_mark_vip",
                    "welcome_armory",
                    "gabe_walkin",
                    "josh_walkin",
                },
            )

            # Preview WAV builds cleanly, has instant non-silent onset in first 150ms and clean faded tail
            prev = client.get("/api/shows/pr/preview.wav")
            self.assertEqual(prev.status_code, 200)
            self.assertEqual(prev.mimetype, "audio/wav")
            prev_path = tmp / "shows" / "rendered" / "pr_preview.wav"
            arr = sd.read_wav_stereo_float(prev_path)
            self.assertGreater(arr.shape[0], 10 * sd.SHOW_SR)
            first_rms = float(np.sqrt(np.mean(arr[: int(0.15 * sd.SHOW_SR)] ** 2)))
            tail_rms = float(np.sqrt(np.mean(arr[-int(0.15 * sd.SHOW_SR) :] ** 2)))
            self.assertGreater(first_rms, 0.05)
            self.assertLess(tail_rms, 0.04)

            # Path traversal upload MUST be rejected with HTTP 400
            bad_up = client.post(
                "/api/shows/pr/upload?filename=../evil.wav",
                data=b"RIFF0000WAVE",
                content_type="application/octet-stream",
            )
            self.assertEqual(bad_up.status_code, 400)

            # Synthetic WAV with 0.6s dead leading silence + 2.5s loud tone -> upload strips leading silence!
            sr = sd.SHOW_SR
            sil = np.zeros((int(0.6 * sr), 2), dtype=np.float32)
            t = np.linspace(0.0, 2.5, int(2.5 * sr), endpoint=False, dtype=np.float32)
            tone = np.stack([0.8 * np.sin(2.0 * np.pi * 440.0 * t), 0.8 * np.sin(2.0 * np.pi * 440.0 * t)], axis=1)
            synth_wav = sd.encode_stereo_pcm16_wav(np.concatenate([sil, tone], axis=0), sr=sr)

            up = client.post(
                "/api/shows/pr/upload?filename=custom_best.wav&songStartSec=0&songDurationSec=3&trimLeadingSilence=1",
                data=synth_wav,
                content_type="audio/wav",
            )
            self.assertEqual(up.status_code, 200)
            j_up = up.get_json()
            self.assertTrue(j_up["ok"])
            self.assertEqual(j_up["show"]["sourceFile"], "pr_custom_best.wav")
            self.assertTrue((tmp / "shows" / "sources" / "pr_custom_best.wav").is_file())
            rebuilt = sd.read_wav_stereo_float(prev_path)
            onset_rms = float(np.sqrt(np.mean(rebuilt[: int(0.10 * sr)] ** 2)))
            self.assertGreater(onset_rms, 0.05)

            # Config update persists across reload
            cfg_res = client.post("/api/shows/pr/config", json={"denonVol": 68, "songStartSec": 1.25})
            self.assertEqual(cfg_res.status_code, 200)
            reloaded = sd.ShowDirector(root_dir=tmp, allow_network=False)
            self.assertEqual(reloaded.get_show("pr").denon_vol, 68)
            self.assertAlmostEqual(reloaded.get_show("pr").song_start_sec, 1.25)
        finally:
            svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_adb_stale_offline_recovery_autoplay_off_and_clean_disconnect(self) -> None:
        cmds: list[list[str]] = []
        evicted = {"done": False}

        def fake_runner(cmd: list[str], _timeout: float) -> tuple[int, str, str]:
            args = cmd[1:]
            cmds.append(args)
            if args == ["disconnect", "192.168.1.204:5555"]:
                return 0, "disconnected 192.168.1.204:5555", ""
            if args == ["reconnect", "offline"]:
                evicted["done"] = True
                return 0, "", ""
            if args == ["connect", "192.168.1.204:5555"]:
                if not evicted["done"]:
                    return 0, "already connected to 192.168.1.204:5555", ""
                return 0, "connected to 192.168.1.204:5555", ""
            if args == ["devices"]:
                st = "device" if evicted["done"] else "offline"
                return 0, f"List of devices attached\n192.168.1.204:5555\t{st}\n", ""
            if "ro.product.model" in args:
                return 0, "AFTBAMR311\n", ""
            return 0, "ok\n", ""

        adb = ac.FireTvAdbController(adb_bin="adb.exe", runner=fake_runner, settle_sec=0.0, wol_wait_sec=0.0)
        cfg = ac.WallboardConfig(
            enabled=True,
            fire_tv_host="192.168.1.204",
            fire_tv_mac="08:97:98:1f:4c:2b",
            adb_port=5555,
            display_client="armory",
            suppress_screensaver=True,
        )

        # 1. Probe auto-recovers from stale "already connected" + offline, sets autoplay off, and disconnects cleanly
        probe = adb.connect_and_probe(cfg)
        self.assertTrue(probe["ok"])
        self.assertEqual(probe["state"], "ready")
        self.assertIn(["disconnect", "192.168.1.204:5555"], cmds)
        self.assertIn(["reconnect", "offline"], cmds)
        flat = [" ".join(c) for c in cmds]
        self.assertTrue(any("featured_item_video_enabled 0" in s for s in flat))
        self.assertTrue(any("featured_item_video_volume 0.0" in s for s in flat))
        self.assertEqual(cmds[-1], ["disconnect", "192.168.1.204:5555"])

        # 2. Wake also applies autoplay-off + no-deep-sleep + screensaver suppression and disconnects cleanly
        evicted["done"] = False
        cmds.clear()
        wk = adb.wake_and_launch(cfg, "http://192.168.1.152:8766/wallboard", force=True)
        self.assertTrue(wk["ok"])
        flat_w = [" ".join(c) for c in cmds]
        self.assertTrue(any("featured_item_video_enabled 0" in s for s in flat_w))
        self.assertTrue(any("screensaver_enabled 0" in s for s in flat_w))
        self.assertTrue(any("sleep_timeout 0" in s for s in flat_w))
        self.assertTrue(any("screen_off_timeout 2147460000" in s for s in flat_w))
        self.assertTrue(any("wifi_sleep_policy 2" in s for s in flat_w))
        self.assertTrue(any("dumpsys deviceidle disable" in s for s in flat_w))
        self.assertEqual(cmds[-1], ["disconnect", "192.168.1.204:5555"])

        # 3. Sleep disconnects cleanly after KEYCODE_SLEEP and NEVER restores sleep_timeout 1200000
        cmds.clear()
        sl = adb.sleep_now(cfg, reason="manual")
        self.assertTrue(sl["ok"])
        flat_s = [" ".join(c) for c in cmds]
        self.assertTrue(any("KEYCODE_SLEEP" in s for s in flat_s))
        self.assertFalse(any("sleep_timeout 1200000" in s for s in flat_s))
        self.assertTrue(any("sleep_timeout 0" in s for s in flat_s))
        self.assertTrue(any("dumpsys deviceidle disable" in s for s in flat_s))
        self.assertEqual(cmds[-1], ["disconnect", "192.168.1.204:5555"])

    def test_house_audio_cube_wav_normalization_dedup_poll_and_timing(self) -> None:
        import io
        import wave

        # 1. 48 kHz stereo PCM16 WAV passes through untouched; 24 kHz mono upconverts to 48 kHz stereo PCM16
        stereo_pcm = np.ones((4800, 2), dtype=np.float32) * 0.25
        wav_48k_st = sd.encode_stereo_pcm16_wav(stereo_pcm, sr=48_000)
        self.assertEqual(ha.normalize_wav_for_cube(wav_48k_st), wav_48k_st)

        mono_24k = 0.3 * np.sin(2.0 * np.pi * 440.0 * np.linspace(0.0, 0.2, 4800, endpoint=False, dtype=np.float32))
        wav_24k_mono = ha.encode_mono_pcm_to_wav(mono_24k, 24_000)
        norm = ha.normalize_wav_for_cube(wav_24k_mono, target_sr=48_000, target_ch=2)
        with wave.open(io.BytesIO(norm), "rb") as wf:
            self.assertEqual(wf.getnchannels(), 2)
            self.assertEqual(wf.getsampwidth(), 2)
            self.assertEqual(wf.getframerate(), 48_000)
            self.assertEqual(wf.getnframes(), 9600)

        # 2. status_dict probes Denon & Cube ONCE (not twice via resolve_voice_target), and test_play returns timing + normalized WAV
        counts = {"denon": 0, "health": 0}
        posted_wavs: list[bytes] = []

        def fake_denon_get(url: str, _to: float) -> tuple[int, bytes]:
            counts["denon"] += 1
            return 200, b"<item><Power><value>ON</value></Power><InputFuncSelect><value>MPLAY</value></InputFuncSelect><MasterVolume><value>-20.0</value></MasterVolume><Mute><value>off</value></Mute></item>"

        def fake_cube_get(url: str, _to: float) -> tuple[int, bytes]:
            counts["health"] += 1
            return 200, b'{"ok":true,"version":"1.1","playCount":1}'

        def fake_cube_post(_url: str, body: bytes, _hdrs: dict[str, str] | None, _to: float) -> tuple[int, bytes]:
            posted_wavs.append(body)
            return 200, b'{"ok":true,"queued":true}'

        tmp = Path(tempfile.mkdtemp(prefix="armory_ha_norm_"))
        try:
            mgr = ha.HouseAudioManager(
                root_dir=tmp,
                config=ha.HouseAudioConfig(cube_enabled=True, cube_host="192.168.1.151", output_route="auto"),
                allow_network=False,
                denon_http_get=fake_denon_get,
                cube_http_get=fake_cube_get,
                cube_http_post=fake_cube_post,
                sleep_fn=lambda _s: None,
            )
            st = mgr.status_dict(live_probe=True)
            self.assertEqual(st["activeRoute"], "cube")
            self.assertEqual(counts["denon"], 1)
            self.assertEqual(counts["health"], 1)

            tp = mgr.test_play(
                kind="tts",
                mode="overlay",
                target="cube",
                text="225 for 8, got it",
                synthesize_tts_fn=lambda _txt: (mono_24k, 24_000),
            )
            self.assertTrue(tp["ok"])
            self.assertIn("timing", tp)
            self.assertGreaterEqual(tp["timing"]["totalMs"], 0)
            self.assertEqual(len(posted_wavs), 1)
            with wave.open(io.BytesIO(posted_wavs[0]), "rb") as wf_post:
                self.assertEqual((wf_post.getnchannels(), wf_post.getframerate()), (2, 48_000))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_room_voice_device_cache_and_winmm_truncated_name_matching(self) -> None:
        # 1. list_audio_devices() caches PortAudio snapshot for TTL unless force_refresh=True
        fake_devs = [
            {"name": "Anker PowerConf S330", "hostapi": 0, "default_samplerate": 48000, "max_input_channels": 2, "max_output_channels": 0},
            {"name": "Speakers (2- Anker PowerConf S330)", "hostapi": 0, "default_samplerate": 48000, "max_input_channels": 0, "max_output_channels": 2},
        ]
        rv._AUDIO_DEVICES_CACHE = None
        rv._AUDIO_DEVICES_TS = 0.0
        with (
            mock.patch.object(rv.sd, "query_devices", return_value=fake_devs) as m_qdev,
            mock.patch.object(rv.sd, "query_hostapis", return_value={"name": "Windows WASAPI"}),
        ):
            s1 = rv.list_audio_devices()
            s2 = rv.list_audio_devices()
            self.assertEqual(len(s1["inputs"]), 1)
            self.assertEqual(s1["outputs"][0]["hostApi"], "Windows WASAPI")
            self.assertEqual(m_qdev.call_count, 1)
            rv.list_audio_devices(force_refresh=True)
            self.assertEqual(m_qdev.call_count, 2)
        rv._AUDIO_DEVICES_CACHE = None

        # 2. Windows 31-char WAVEOUTCAPSW truncation ('Speakers (2- Anker PowerConf S3') resolves cleanly
        winmm_devs = [
            (0, "Speakers (2- Anker PowerConf S3"),
            (1, "HISENSE (NVIDIA High Definition"),
        ]
        self.assertEqual(rv._find_winmm_device_id("PowerConf S330", wave_devices=winmm_devs), 0)
        self.assertEqual(rv._find_winmm_device_id("PowerConf", wave_devices=winmm_devs), 0)
        self.assertEqual(rv._find_winmm_device_id("", wave_devices=winmm_devs), rv.WAVE_MAPPER_ID)
        self.assertIsNone(rv._find_winmm_device_id("NonExistentMic", wave_devices=winmm_devs))

    def test_display_prestage_noop_and_hdmi_readiness(self) -> None:
        # 1. set_denon_monitor_out("AUTO") no-ops when radioMonitorOut is already AUTO (zero POSTs)
        posts: list[str] = []

        def fake_get(url: str, _to: float) -> tuple[int, bytes]:
            if "d_video.asp" in url:
                return 200, (
                    '<FORM name="video">'
                    '<input type="radio" name="radioMonitorOut" value="AUTO" checked>'
                    '<input type="radio" name="radioMonitorOut" value="1">'
                    "</FORM>"
                ).encode("ascii")
            if "192.168.1.220:8060/query/device-info" in url:
                return 200, b"<device-info><power-mode>PowerOn</power-mode></device-info>"
            if "192.168.1.220:8060/query/active-app" in url:
                return 200, b'<active-app><app id="tvinput.hdmi1" type="tvin">Receiver</app></active-app>'
            return 200, b"ok"

        def fake_post(url: str, _b: bytes, _h: dict[str, str] | None, _t: float) -> tuple[int, bytes]:
            posts.append(url)
            return 200, b"ok"

        adb_cmds: list[list[str]] = []
        hisense_state = {"power": "ON", "input": "com.mediatek.tis/.HdmiInputService/HW3"}

        def fake_runner(cmd: list[str], _to: float) -> tuple[int, str, str]:
            adb_cmds.append(cmd)
            joined = " ".join(cmd)
            if "devices" in cmd:
                return 0, "List of devices attached\n192.168.1.230:5555\tdevice\n", ""
            if "dumpsys power" in joined:
                return 0, f"mWakefulness=Awake\nDisplay Power: state={hisense_state['power']}\n", ""
            if "dumpsys tv_input" in joined:
                return 0, (
                    "com.mediatek.tis/.HdmiInputService/HW2\n"
                    "com.mediatek.tis/.HdmiInputService/HW3\n"
                    "com.mediatek.tis/.HdmiInputService/HW4\n"
                    f"  inputId: {hisense_state['input']}\n"
                ), ""
            return 0, "ok", ""

        fake_adb = ac.FireTvAdbController(adb_bin="adb.exe", runner=fake_runner, settle_sec=0.0)
        ham = ha.HouseAudioManager(
            root_dir=Path(tempfile.mkdtemp(prefix="armory_disp_ha_")),
            config=ha.HouseAudioConfig(denon_enabled=True, denon_host="192.168.1.15"),
            allow_network=False,
            denon_http_get=fake_get,
            sleep_fn=lambda _s: None,
        )
        try:
            ctrl = dc.GymDisplayController(
                config=dc.GymDisplaysConfig(
                    primary=dc.PrimaryDisplayConfig(host="192.168.1.230"),
                    spin=dc.SpinDisplayConfig(host="192.168.1.220", auto_denon_dual=True),
                ),
                adb_controller=fake_adb,
                denon_client=ham.denon,
                http_get=fake_get,
                http_post=fake_post,
                sleep_fn=lambda _s: None,
                allow_network=False,
            )

            mon = ctrl.set_denon_monitor_out("AUTO")
            self.assertTrue(mon["ok"])
            self.assertEqual(mon["via"], "noop_already_set")
            self.assertEqual(posts, [])

            # Hisense ON + HW3 (HDMI 2) -> alreadyReady=True, switched=False, zero keyevent, disconnects cleanly
            r_tv1 = ctrl.ensure_primary_hdmi_ready("hdmi2")
            self.assertTrue(r_tv1["ok"])
            self.assertTrue(r_tv1["alreadyReady"])
            self.assertFalse(r_tv1["switched"])
            self.assertFalse(any("keyevent" in " ".join(c) for c in adb_cmds))
            self.assertEqual(adb_cmds[-1][1:], ["disconnect", "192.168.1.230:5555"])

            # Hisense OFF on HW2 -> wakes & switches to 244 (HDMI 2) with NO Denon flip POST
            adb_cmds.clear()
            hisense_state["power"] = "OFF"
            hisense_state["input"] = "com.mediatek.tis/.HdmiInputService/HW2"
            r_tv2 = ctrl.ensure_primary_hdmi_ready("hdmi2")
            self.assertTrue(r_tv2["ok"])
            self.assertFalse(r_tv2["alreadyReady"])
            self.assertTrue(r_tv2["switched"])
            flat_adb = [" ".join(c) for c in adb_cmds]
            self.assertTrue(any("keyevent 224" in s for s in flat_adb))
            self.assertTrue(any("keyevent 244" in s for s in flat_adb))
            self.assertEqual(posts, [])

            # SmartSpin ON + tvinput.hdmi1 -> alreadyReady=True, zero keypress POSTs
            r_sp = ctrl.ensure_spin_hdmi_ready()
            self.assertTrue(r_sp["ok"])
            self.assertTrue(r_sp["alreadyReady"])
            self.assertFalse(r_sp["switched"])
            self.assertEqual(posts, [])
        finally:
            shutil.rmtree(ham.root_dir, ignore_errors=True)

    def test_multimedia_show_build_stage_routes_and_prestage_orchestration(self) -> None:
        ffmpeg_bin = ac.resolve_tool_bin("ffmpeg", "ARMORY_CAM_FFMPEG")
        if not ffmpeg_bin:
            self.skipTest("FFmpeg binary not present")

        tmp = Path(tempfile.mkdtemp(prefix="armory_mm_show_"))
        try:
            # Synthesize a crisp 3s 720p H.264 test source clip into shows/sources/
            src_dir = tmp / "shows" / "sources"
            src_dir.mkdir(parents=True, exist_ok=True)
            sample_vid = src_dir / "ryder_walkin_video.mp4"
            proc = subprocess.run(
                [
                    ffmpeg_bin,
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=size=640x360:rate=30:duration=3.0",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=330:sample_rate=48000:duration=3.0",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    "-shortest",
                    str(sample_vid),
                ],
                capture_output=True,
                timeout=30,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr.decode("utf-8", "ignore"))

            trace: list[tuple[str, str]] = []
            adb_cmds: list[list[str]] = []

            def fake_runner(cmd: list[str], _to: float) -> tuple[int, str, str]:
                adb_cmds.append(cmd)
                joined = " ".join(cmd)
                if "devices" in cmd:
                    return 0, (
                        "List of devices attached\n"
                        "192.168.1.230:5555\tdevice\n"
                        "192.168.1.151:5555\tdevice\n"
                        "192.168.1.204:5555\tdevice\n"
                    ), ""
                if "dumpsys power" in joined:
                    return 0, "Display Power: state=ON\n", ""
                if "dumpsys tv_input" in joined:
                    return 0, (
                        "com.mediatek.tis/.HdmiInputService/HW2\n"
                        "com.mediatek.tis/.HdmiInputService/HW3\n"
                        "  inputId: com.mediatek.tis/.HdmiInputService/HW3\n"
                    ), ""
                return 0, "ok", ""

            fake_adb = ac.FireTvAdbController(adb_bin="adb.exe", runner=fake_runner, settle_sec=0.0)

            def fake_http_get(url: str, _to: float) -> tuple[int, bytes]:
                trace.append(("http_get", url))
                if "formMainZone_MainZoneXmlStatus.xml" in url:
                    return 200, b"<item><Power><value>ON</value></Power><InputFuncSelect><value>MPLAY</value></InputFuncSelect><MasterVolume><value>-30.0</value></MasterVolume><Mute><value>off</value></Mute></item>"
                if "d_video.asp" in url:
                    return 200, b'<FORM name="video"><input type="radio" name="radioMonitorOut" value="1" checked></FORM>'
                if "192.168.1.220:8060/query/device-info" in url:
                    return 200, b"<device-info><power-mode>Ready</power-mode></device-info>"
                if "192.168.1.220:8060/query/active-app" in url:
                    return 200, b"<active-app><app id=\"Home\">Home</app></active-app>"
                return 200, b"ok"

            def fake_http_post(url: str, _b: bytes, _h: dict[str, str] | None, _t: float) -> tuple[int, bytes]:
                trace.append(("http_post", url))
                return 200, b"ok"

            svc = ac.ArmoryCamService(root_dir=tmp)
            # Replace service controllers cleanly with offline mocked hardware + real ffmpeg ShowDirector
            ham = ha.HouseAudioManager(
                root_dir=tmp,
                config=ha.HouseAudioConfig(denon_enabled=True, denon_host="192.168.1.15", cube_enabled=True, cube_host="192.168.1.151"),
                allow_network=False,
                denon_http_get=fake_http_get,
                cube_http_post=fake_http_post,
                sleep_fn=lambda _s: None,
            )
            wb_cfg = ac.WallboardConfig(fire_tv_host="192.168.1.204")
            disp = dc.GymDisplayController(
                config=dc.GymDisplaysConfig(
                    primary=dc.PrimaryDisplayConfig(host="192.168.1.230"),
                    spin=dc.SpinDisplayConfig(host="192.168.1.220", auto_denon_dual=True),
                    cube_host="192.168.1.151",
                ),
                adb_controller=fake_adb,
                denon_client=ham.denon,
                http_get=fake_http_get,
                http_post=fake_http_post,
                sleep_fn=lambda _s: None,
                allow_network=False,
            )
            svc.shows = sd.ShowDirector(
                root_dir=tmp,
                house_audio=ham,
                displays=disp,
                adb_controller=fake_adb,
                wallboard_cfg_fn=lambda: wb_cfg,
                stage_base_url_fn=lambda: "http://192.168.1.152:8766",
                ffmpeg_bin=ffmpeg_bin,
                allow_network=False,
                http_get=fake_http_get,
                sleep_fn=lambda _s: None,
            )
            svc.shows.update_show("ryder_walkin", {"overlayAtSec": 1.2}, rebuild=False)
            svc.shows.update_fx_hooks({"lightsHost": "192.168.1.60", "fogHost": "192.168.1.61"})

            mm_res = svc.shows.build_show_multimedia("ryder_walkin", force=True)
            self.assertTrue(mm_res["ok"], msg=str(mm_res))
            self.assertTrue(mm_res["hasSourceVideo"])
            self.assertGreater(mm_res["introDurationSec"], 1.5)
            self.assertGreater(mm_res["totalDurationSec"], mm_res["introDurationSec"] + 2.0)

            mp4_out = svc.shows.show_mp4_path("ryder_walkin")
            self.assertTrue(mp4_out.is_file())
            ffprobe = sd._resolve_ffprobe_bin(ffmpeg_bin)
            pr = subprocess.run(
                [ffprobe, "-v", "error", "-show_entries", "stream=codec_type,codec_name,width,height,pix_fmt,sample_rate,channels", "-of", "json", str(mp4_out)],
                capture_output=True,
                text=True,
                timeout=15,
            )
            streams = json.loads(pr.stdout)["streams"]
            v_st = next(s for s in streams if s["codec_type"] == "video")
            a_st = next(s for s in streams if s["codec_type"] == "audio")
            self.assertEqual((v_st["codec_name"], v_st["width"], v_st["height"], v_st["pix_fmt"]), ("h264", 1920, 1080, "yuv420p"))
            self.assertEqual((a_st["codec_name"], int(a_st["sample_rate"]), int(a_st["channels"])), ("aac", 48000, 2))

            app = ac.create_app(svc)
            client = app.test_client()
            st_page = client.get("/stage")
            self.assertEqual(st_page.status_code, 200)
            self.assertIn("stVid", st_page.get_data(as_text=True))

            wb_html = client.get("/wallboard").get_data(as_text=True)
            self.assertIn("armoryShowStage", wb_html)
            self.assertIn("vid.onerror", ac.WALLBOARD_STAGE_OVERLAY_SNIPPET)
            self.assertIn("safetyTimer", ac.WALLBOARD_STAGE_OVERLAY_SNIPPET)

            t_resp = client.get("/api/shows/time")
            self.assertEqual(t_resp.status_code, 200)
            self.assertIn("nowMs", t_resp.get_json())

            ack_resp = client.post("/api/shows/stage/ack", json={"role": "wallboard", "runId": 7, "state": "ready"})
            self.assertEqual(ack_resp.status_code, 200)

            rng_resp = client.get("/api/shows/ryder_walkin/show.mp4", headers={"Range": "bytes=0-511"})
            self.assertEqual(rng_resp.status_code, 206)
            self.assertEqual(len(rng_resp.get_data()), 512)

            # Subscribe to SSE stage queue BEFORE running sequence to assert exact stage event ordering
            q = svc.shows.subscribe_events(role="test_observer")
            res = svc.shows.fire_show("ryder_walkin", async_run=False)
            self.assertTrue(res["ok"], msg=str(res))
            self.assertTrue(res.get("multimedia"))

            evts: list[dict[str, Any]] = []
            while not q.empty():
                evts.append(q.get_nowait())
            svc.shows.unsubscribe_events(q, role="test_observer")
            stage_types = [e.get("type") for e in evts if str(e.get("type", "")).startswith("stage_")]
            self.assertEqual(stage_types, ["stage_prepare", "stage_play", "stage_stop"])

            joined_adb = [" ".join(c) for c in adb_cmds]
            self.assertTrue(any("192.168.1.151:5555" in s and "/stage?role=cube&audio=1" in s for s in joined_adb))
            self.assertTrue(any("192.168.1.204:5555" in s and "media volume --stream 3 --set 0" in s for s in joined_adb))
            self.assertTrue(any("192.168.1.204:5555" in s and "/wallboard" in s for s in joined_adb))
            idx_cube_exit = next(
                (i for i, s in enumerate(joined_adb) if "192.168.1.151:5555" in s and "input keyevent 4" in s),
                -1,
            )
            self.assertGreaterEqual(idx_cube_exit, 0)
            wb_launches = [s for s in joined_adb if "192.168.1.204:5555" in s and "am start" in s and "/wallboard" in s]
            self.assertGreaterEqual(len(wb_launches), 2)
            self.assertFalse(any("com.amazon.firetv.youtube" in s for s in joined_adb))

            # SSE /api/shows/events replays stage_stop on connect/reconnect when idle
            with client.get("/api/shows/events?role=test_sse", buffered=False) as ev_resp:
                it = iter(ev_resp.response)
                c1 = json.loads(next(it).decode("utf-8").removeprefix("data: ").strip())
                c2 = json.loads(next(it).decode("utf-8").removeprefix("data: ").strip())
                self.assertEqual(c1["type"], "hello")
                self.assertEqual(c2["type"], "stage_stop")

            # stop_active_show(restore_wallboard=True) relaunches /wallboard when idle; default does not
            adb_cmds.clear()
            svc.shows.stop_active_show()
            self.assertEqual(adb_cmds, [])
            svc.shows.stop_active_show(restore_wallboard=True)
            joined_idle = [" ".join(c) for c in adb_cmds]
            self.assertTrue(any("192.168.1.204:5555" in s and "am start" in s and "/wallboard" in s for s in joined_idle))

            svc.stop_background()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_inline_speech_markup_parser_and_zero_phase_tempo_mastering(self) -> None:
        # 1. Inline pauses, scoped/nested speed & tempo, vol, style extraction, ElevenLabs v3 cues
        raw_script = (
            "[style:Booming championship announcer] "
            "[shouting] Ladies and gentlemen! [pause:100ms] "
            "[speed:+10%] Out of [tempo:1.25] Toms [/tempo] River [/speed] "
            '<break time="0.5s"/> [vol:+3dB] Ryder Curry!! [/vol]'
        )
        toks_clean, style_a = sd.parse_speech_markup(raw_script, keep_eleven_v3_tags=False)
        self.assertEqual(style_a, "Booming championship announcer")
        kinds_a = [(t["kind"], t.get("sec") or t.get("text"), t.get("speed"), t.get("gainDb")) for t in toks_clean]
        self.assertEqual(kinds_a[0], ("speech", "Ladies and gentlemen!", 1.0, 0.0))
        self.assertEqual(kinds_a[1], ("pause", 0.1, None, None))
        self.assertEqual(kinds_a[2], ("speech", "Out of", 1.1, 0.0))
        self.assertEqual(kinds_a[3], ("speech", "Toms", 1.25, 0.0))
        self.assertEqual(kinds_a[4], ("speech", "River", 1.1, 0.0))
        self.assertEqual(kinds_a[5], ("pause", 0.5, None, None))
        self.assertEqual(kinds_a[6], ("speech", "Ryder Curry!!", 1.0, 3.0))

        # ElevenLabs v3 keeps expressive bracket cues intact while non-v3 strips them
        toks_v3, _ = sd.parse_speech_markup(raw_script, keep_eleven_v3_tags=True)
        self.assertIn("[shouting]", toks_v3[0]["text"])

        # Explicit pause next to `...` never double-inserts a pause
        toks_dedup, _ = sd.parse_speech_markup("First ... [pause:120ms] Second")
        self.assertEqual([(t["kind"], t.get("sec")) for t in toks_dedup], [("speech", None), ("pause", 0.12), ("speech", None)])

        # 2. Zero-phase mastering produces clean stereo <= 0.90 peak
        t_arr = np.linspace(0.0, 0.5, 12_000, endpoint=False, dtype=np.float32)
        sine_mono = 0.7 * np.sin(2.0 * np.pi * 160.0 * t_arr)
        mastered = sd.master_announcer_stereo(sine_mono, 24_000, target_sr=sd.SHOW_SR, reverb_wet=0.06, boost_db=3.0)
        self.assertEqual(mastered.shape[1], 2)
        self.assertLessEqual(float(np.max(np.abs(mastered))), 0.91)

        # 3. Pitch-preserving tempo shift via FFmpeg atempo
        ffmpeg_bin = ac.resolve_tool_bin("ffmpeg", "ARMORY_CAM_FFMPEG")
        if ffmpeg_bin:
            one_sec = 0.4 * np.sin(2.0 * np.pi * 220.0 * np.linspace(0.0, 1.0, 24_000, endpoint=False, dtype=np.float32))
            fast = sd.time_stretch_mono_pcm(one_sec, 24_000, 1.20, ffmpeg_bin)
            slow = sd.time_stretch_mono_pcm(one_sec, 24_000, 0.85, ffmpeg_bin)
            self.assertLess(fast.size, 21_500)
            self.assertGreater(slow.size, 26_500)

    def test_cloud_tts_secrets_masking_custom_voice_and_fast_mezzanine(self) -> None:
        ffmpeg_bin = ac.resolve_tool_bin("ffmpeg", "ARMORY_CAM_FFMPEG")
        tmp = Path(tempfile.mkdtemp(prefix="armory_tts_cloud_"))
        try:
            posted: list[tuple[str, dict[str, str], dict[str, Any]]] = []
            gemini_calls: list[tuple[str, str, str]] = []

            # Pre-generate tiny real MP3 and WAV payloads using ffmpeg / wave for realistic decode tests
            tone_16k = 0.5 * np.sin(2.0 * np.pi * 180.0 * np.linspace(0.0, 0.4, 9600, endpoint=False, dtype=np.float32))
            tone_wav = sd.encode_stereo_pcm16_wav(tone_16k, sr=24_000)
            tone_pcm16_mono = (np.round(np.clip(tone_16k, -0.95, 0.95) * 32767.0).astype("<i2")).tobytes()
            mp3_bytes = b""
            if ffmpeg_bin:
                p_mp3 = subprocess.run(
                    [ffmpeg_bin, "-y", "-f", "wav", "-i", "pipe:0", "-c:a", "libmp3lame", "-f", "mp3", "pipe:1"],
                    input=tone_wav,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=15,
                )
                if p_mp3.returncode == 0 and len(p_mp3.stdout) > 200:
                    mp3_bytes = p_mp3.stdout

            def fake_post(url: str, body: bytes, hdrs: dict[str, str] | None, _to: float) -> tuple[int, bytes]:
                posted.append((url, dict(hdrs or {}), json.loads(body.decode("utf-8"))))
                if "api.elevenlabs.io" in url and mp3_bytes:
                    return 200, mp3_bytes
                if "api.openai.com" in url:
                    return 200, tone_wav
                return 404, b"unsupported"

            def fake_get(url: str, _to: float) -> tuple[int, bytes]:
                if "api.elevenlabs.io/v1/voices" in url:
                    return 200, json.dumps({"voices": [{"voice_id": "customClone99", "name": "Dave Buffer Clone", "category": "cloned"}]}).encode("utf-8")
                return 404, b""

            svc = ac.ArmoryCamService(root_dir=tmp)
            svc.shows = sd.ShowDirector(
                root_dir=tmp,
                ffmpeg_bin=ffmpeg_bin,
                allow_network=False,
                http_get=fake_get,
                http_post=fake_post,
                gemini_synth_fn=lambda p, v, s: (gemini_calls.append((p, v, s)), tone_pcm16_mono)[1],
            )
            app = ac.create_app(svc)
            client = app.test_client()

            # 1. Saving API keys stores them outside git in tts_secrets.json and NEVER leaks raw secrets in GET/POST responses
            r_post = client.post(
                "/api/shows/tts-providers",
                json={
                    "elevenlabsKey": "sk_test_secret_el_1234",
                    "geminiKey": "AIzaSecretGem9876",
                    "openaiKey": "sk-proj-secret-oai-4321",
                    "elevenlabsModel": "eleven_v3",
                },
            )
            self.assertEqual(r_post.status_code, 200)
            txt_post = r_post.get_data(as_text=True)
            self.assertNotIn("sk_test_secret_el_1234", txt_post)
            self.assertNotIn("AIzaSecretGem9876", txt_post)
            self.assertNotIn("sk-proj-secret-oai-4321", txt_post)
            j_get = client.get("/api/shows/tts-providers").get_json()
            self.assertTrue(j_get["hasElevenlabsKey"])
            self.assertEqual(j_get["elevenlabsHint"], "••••1234")
            self.assertTrue(j_get["hasGeminiKey"])
            self.assertTrue(j_get["hasOpenaiKey"])
            self.assertTrue(any(v["id"] == "elevenlabs:customClone99" for v in j_get["voices"]))

            # 2. Gemini 2.5 Flash TTS honors inline tags + voiceStyle
            out_gem = tmp / "gem_test.wav"
            sd.synthesize_announcer_wav(
                "[shouting] Intro [pause:100ms] Ryder!",
                voice="gemini:Fenrir",
                out_wav=out_gem,
                ffmpeg_bin=ffmpeg_bin,
                allow_network=False,
                voice_style="Championship announcer",
                tts_secrets=svc.shows.load_tts_secrets(),
                gemini_synth_fn=lambda p, v, s: (gemini_calls.append((p, v, s)), tone_pcm16_mono)[1],
            )
            self.assertTrue(out_gem.is_file())
            self.assertGreaterEqual(len(gemini_calls), 2)
            self.assertNotIn("[shouting]", gemini_calls[0][0])
            self.assertEqual(gemini_calls[0][1], "Fenrir")

            # 3. OpenAI gpt-4o-mini-tts sends instructions + wav format
            out_oai = tmp / "oai_test.wav"
            sd.synthesize_announcer_wav(
                "[speed:+15%] Faster hype! [/speed]",
                voice="openai:onyx",
                out_wav=out_oai,
                ffmpeg_bin=ffmpeg_bin,
                allow_network=False,
                voice_style="Arena boss",
                tts_secrets=svc.shows.load_tts_secrets(),
                http_post=fake_post,
            )
            self.assertTrue(out_oai.is_file())
            oai_req = next(p for p in posted if "api.openai.com" in p[0])
            self.assertEqual(oai_req[2]["model"], "gpt-4o-mini-tts")
            self.assertEqual(oai_req[2]["instructions"], "Arena boss")

            # 4. ElevenLabs v3 preserves `[shouting]` inline acting tag & includes xi-api-key header
            if mp3_bytes:
                out_el = tmp / "el_test.wav"
                sd.synthesize_announcer_wav(
                    "[shouting] Making his debut!",
                    voice="elevenlabs:JBFqnCBsd6RMkjVDRZzb",
                    out_wav=out_el,
                    ffmpeg_bin=ffmpeg_bin,
                    allow_network=False,
                    tts_secrets=svc.shows.load_tts_secrets(),
                    http_post=fake_post,
                )
                el_req = next(p for p in posted if "api.elevenlabs.io" in p[0])
                self.assertEqual(el_req[1]["xi-api-key"], "sk_test_secret_el_1234")
                self.assertIn("[shouting]", el_req[2]["text"])
                self.assertEqual(el_req[2]["model_id"], "eleven_v3")

            # 5. Custom voice upload override & revert + cached H.264 mezzanine stream-copy rebuild
            up_voice = client.post(
                "/api/shows/ryder_walkin/upload-voice?slot=intro&filename=real_announcer.wav",
                data=tone_wav,
                content_type="audio/wav",
            )
            self.assertEqual(up_voice.status_code, 200)
            self.assertTrue(up_voice.get_json()["show"]["customIntroVoiceFile"].endswith(".wav"))
            clr_voice = client.post("/api/shows/ryder_walkin/config", json={"clearCustomIntroVoice": True})
            self.assertEqual(clr_voice.status_code, 200)
            self.assertEqual(clr_voice.get_json()["show"]["customIntroVoiceFile"], "")

            if ffmpeg_bin:
                sample_vid = tmp / "shows" / "sources" / "ryder_walkin_video.mp4"
                sample_vid.parent.mkdir(parents=True, exist_ok=True)
                subprocess.run(
                    [
                        ffmpeg_bin, "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=2.5",
                        "-f", "lavfi", "-i", "sine=frequency=330:sample_rate=48000:duration=2.5",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(sample_vid),
                    ],
                    capture_output=True,
                    timeout=30,
                    check=True,
                )
                svc.shows.update_show("ryder_walkin", {"videoSourceFile": "ryder_walkin_video.mp4", "overlayAtSec": 1.0}, rebuild=False)
                b1 = svc.shows.build_show_multimedia("ryder_walkin", force=True)
                self.assertTrue(b1["ok"])
                norm_files = list((tmp / "shows" / "rendered").glob(".norm_*.mp4"))
                self.assertEqual(len(norm_files), 1)
                mtime1 = norm_files[0].stat().st_mtime_ns
                # Modify announcer script -> second rebuild MUST reuse cached .norm_*.mp4 without re-encoding video
                b2_cfg = svc.shows.update_show("ryder_walkin", {"announcerText": "Fast [pause:100ms] Mezzanine!!"}, rebuild=True)
                self.assertTrue(b2_cfg["ok"])
                self.assertEqual(norm_files[0].stat().st_mtime_ns, mtime1)

            svc.stop_background()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_stateless_voice_audition_without_mp4_rebuild(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_audition_"))
        try:
            tone_16k = 0.5 * np.sin(2.0 * np.pi * 190.0 * np.linspace(0.0, 0.4, 9600, endpoint=False, dtype=np.float32))
            tone_pcm16_mono = (np.round(np.clip(tone_16k, -0.95, 0.95) * 32767.0).astype("<i2")).tobytes()

            svc = ac.ArmoryCamService(root_dir=tmp)
            svc.shows = sd.ShowDirector(
                root_dir=tmp,
                allow_network=False,
                gemini_synth_fn=lambda _p, _v, _s: tone_pcm16_mono,
            )
            svc.shows.update_tts_secrets({"geminiKey": "AIzaDummyKey9999"})

            # Pre-seed an existing show MP4 + capture shows.json snapshot to prove audition never touches either
            show_mp4 = svc.shows.show_mp4_path("ryder_walkin")
            show_mp4.parent.mkdir(parents=True, exist_ok=True)
            show_mp4.write_bytes(b"FAKE_MP4_HEADER_BYTES")
            mp4_mtime_before = show_mp4.stat().st_mtime_ns
            shows_json_before = svc.shows.config_path.read_text(encoding="utf-8")

            app = ac.create_app(svc)
            client = app.test_client()

            # Dashboard UI contains instant audition controls + Top-3 star helper
            dash = client.get("/").get_data(as_text=True)
            for token in ("devRyTestIntroBtn", "devRyTestOvBtn", "devRyTestFxChk", "auditionRyderVoice", "/api/shows/audition-voice", "TOP_VOICES"):
                self.assertIn(token, dash)

            # Dry intro audition
            r_dry = client.post(
                "/api/shows/audition-voice",
                json={
                    "slot": "intro",
                    "text": "Ryder [pause:100ms] Curry!!",
                    "voice": "gemini:Fenrir",
                    "voiceStyle": "HBO ring announcer",
                    "voiceReverbWet": 0.06,
                    "voiceBoostDb": 2.0,
                    "withFx": False,
                },
            )
            self.assertEqual(r_dry.status_code, 200)
            self.assertEqual(r_dry.mimetype, "audio/wav")
            self.assertTrue(r_dry.data.startswith(b"RIFF"))
            dur_dry = float(r_dry.headers.get("X-Armory-Duration-Sec") or "0")
            self.assertGreater(dur_dry, 0.2)

            # Mixed intro (+ thunder & crowd bed)
            r_fx = client.post(
                "/api/shows/audition-voice",
                json={
                    "slot": "intro",
                    "text": "Ryder Curry!!",
                    "voice": "gemini:Fenrir",
                    "withFx": True,
                },
            )
            self.assertEqual(r_fx.status_code, 200)
            self.assertTrue(r_fx.data.startswith(b"RIFF"))
            dur_fx = float(r_fx.headers.get("X-Armory-Duration-Sec") or "0")
            self.assertGreater(dur_fx, dur_dry + 3.0)

            # Overlay slot works even with withFx=True forced false cleanly
            r_ov = client.post(
                "/api/shows/audition-voice",
                json={
                    "slot": "overlay",
                    "text": "Welcome to The Armory.",
                    "voice": "gemini:Fenrir",
                    "withFx": True,
                },
            )
            self.assertEqual(r_ov.status_code, 200)
            self.assertTrue(r_ov.data.startswith(b"RIFF"))

            # Verify shows.json & show MP4 remained completely untouched
            self.assertEqual(show_mp4.stat().st_mtime_ns, mp4_mtime_before)
            self.assertEqual(svc.shows.config_path.read_text(encoding="utf-8"), shows_json_before)

            # Error handling: empty script or missing API key returns 400 JSON
            r_empty = client.post("/api/shows/audition-voice", json={"slot": "intro", "text": "   ", "voice": "kokoro:am_onyx"})
            self.assertEqual(r_empty.status_code, 400)
            self.assertFalse(r_empty.get_json()["ok"])

            r_nokey = client.post("/api/shows/audition-voice", json={"slot": "intro", "text": "Test!", "voice": "elevenlabs:nPczCjzI2devNBz1zQrb"})
            self.assertEqual(r_nokey.status_code, 400)
            self.assertIn("ElevenLabs API key missing", r_nokey.get_json()["error"])

            svc.stop_background()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_cube_media_snapshot_parser_and_bare_voice_stop_commands(self) -> None:
        # 1. Active Fire TV Cube YouTube session + mCurrentFocus
        sample_playing = (
            "  Sessions Stack - have 3 sessions:\n"
            "    starboard_media com.amazon.firetv.youtube/starboard_media (userId=0)\n"
            "      package=com.amazon.firetv.youtube\n"
            "      active=true\n"
            "      state=PlaybackState {state=3, position=243199, speed=1.0}\n"
            "    A2dpMediaBrowserService com.android.bluetooth/A2dpMediaBrowserService (userId=0)\n"
            "      package=com.android.bluetooth\n"
            "      active=true\n"
            "      state=null\n"
            "---ARMORY_WIN---\n"
            "  mCurrentFocus=Window{4518633 u0 com.amazon.firetv.youtube/dev.cobalt.app.MainActivity}\n"
        )
        snap1 = sd.parse_cube_media_snapshot(sample_playing)
        self.assertTrue(snap1["wasPlaying"])
        self.assertEqual(snap1["mediaPackage"], "com.amazon.firetv.youtube")
        self.assertEqual(snap1["mediaState"], 3)
        self.assertEqual(snap1["focusedComponent"], "com.amazon.firetv.youtube/dev.cobalt.app.MainActivity")
        self.assertEqual(snap1["focusedPackage"], "com.amazon.firetv.youtube")

        # 2. Paused session (state=2) + ignored Armory Wallboard focus
        sample_paused = (
            "    MediaBrowserService com.amazon.bueller.music/MediaBrowserService (userId=0)\n"
            "      package=com.amazon.bueller.music\n"
            "      active=false\n"
            "      state=PlaybackState {state=2, position=205313}\n"
            "---ARMORY_WIN---\n"
            "  mCurrentFocus=Window{999 u0 com.froriep.armorywallboard/.WallboardActivity}\n"
        )
        snap2 = sd.parse_cube_media_snapshot(sample_paused)
        self.assertFalse(snap2["wasPlaying"])
        self.assertEqual(snap2["mediaPackage"], "com.amazon.bueller.music")
        self.assertEqual(snap2["mediaState"], 2)
        self.assertEqual(snap2["focusedComponent"], "")

        # 3. Bare voice stop commands ("stop", "enough", "end", "cancel") + workout undo preservation
        tmp = Path(tempfile.mkdtemp(prefix="armory_vstop_"))
        try:
            sd_dir = sd.ShowDirector(root_dir=tmp, allow_network=False)
            for phrase in ("Armory, stop", "Armory, enough", "Armory, end", "Armory cancel", "Armory stop sim"):
                res = sd_dir.match_voice_command(phrase, workout_active=False)
                self.assertEqual(res, {"action": "stop"}, msg=phrase)
            # During an active Strength workout with NO running show, bare "Armory, cancel" yields to workout undo!
            self.assertIsNone(sd_dir.match_voice_command("Armory, cancel", workout_active=True))
            # While a show IS active, bare "Armory, cancel" stops the show even during a workout!
            sd_dir._active_state["active"] = True
            self.assertEqual(sd_dir.match_voice_command("Armory, cancel", workout_active=True), {"action": "stop"})
            # But explicit "Armory, stop" ALWAYS stops stage/show
            sd_dir._active_state["active"] = False
            self.assertEqual(sd_dir.match_voice_command("Armory, stop", workout_active=True), {"action": "stop"})
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_timed_speech_fx_cues_exclude_main_tv_and_cube_auto_resume(self) -> None:
        ffmpeg_bin = ac.resolve_tool_bin("ffmpeg", "ARMORY_CAM_FFMPEG")
        if not ffmpeg_bin:
            self.skipTest("FFmpeg binary not present")
        tmp = Path(tempfile.mkdtemp(prefix="armory_fx_resume_"))
        try:
            src_vid = tmp / "shows" / "sources" / "ryder_walkin_video.mp4"
            src_vid.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(
                [
                    ffmpeg_bin, "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=4.5",
                    "-f", "lavfi", "-i", "sine=frequency=330:sample_rate=48000:duration=4.5",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(src_vid),
                ],
                capture_output=True,
                timeout=30,
                check=True,
            )

            adb_cmds: list[list[str]] = []
            http_calls: list[str] = []
            cube_state = {"playing": True, "stage_open": False}

            def fake_runner(cmd: list[str], _to: float) -> tuple[int, str, str]:
                adb_cmds.append(cmd)
                joined = " ".join(cmd)
                if "devices" in cmd:
                    return 0, "List of devices attached\n192.168.1.230:5555\tdevice\n192.168.1.151:5555\tdevice\n192.168.1.204:5555\tdevice\n", ""
                if "dumpsys media_session" in joined and "ARMORY_WIN" in joined:
                    st_num = 3 if cube_state["playing"] else 2
                    act_str = "true" if cube_state["playing"] else "false"
                    return 0, (
                        f"    starboard_media com.amazon.firetv.youtube/starboard_media (userId=0)\n"
                        f"      package=com.amazon.firetv.youtube\n      active={act_str}\n"
                        f"      state=PlaybackState {{state={st_num}, position=5000}}\n"
                        f"---ARMORY_WIN---\n"
                        f"  mCurrentFocus=Window{{111 u0 com.amazon.firetv.youtube/dev.cobalt.app.MainActivity}}\n"
                    ), ""
                if "am start" in joined and "armorywallboard" in joined:
                    cube_state["stage_open"] = True
                    return 0, "ok", ""
                if "am force-stop com.froriep.armorywallboard" in joined:
                    cube_state["stage_open"] = False
                    return 0, "ok", ""
                if "dumpsys window windows" in joined:
                    pkg = "com.froriep.armorywallboard/.WallboardActivity" if cube_state["stage_open"] else "com.amazon.firetv.youtube/dev.cobalt.app.MainActivity"
                    return 0, f"mCurrentFocus=Window{{222 u0 {pkg}}}", ""
                if "dumpsys media_session" in joined:
                    # Simulate paused right after force-stop, then playing after keyevent 126!
                    st_num = 2 if cube_state["playing"] else 0
                    return 0, (
                        f"    starboard_media com.amazon.firetv.youtube/starboard_media (userId=0)\n"
                        f"      package=com.amazon.firetv.youtube\n      active=false\n"
                        f"      state=PlaybackState {{state={st_num}, position=5000}}\n"
                    ), ""
                if "input keyevent 126" in joined:
                    cube_state["playing"] = True
                return 0, "ok", ""

            def fake_http_get(url: str, _to: float) -> tuple[int, bytes]:
                http_calls.append(url)
                if "formMainZone_MainZoneXmlStatus.xml" in url:
                    return 200, b"<item><Power><value>ON</value></Power><InputFuncSelect><value>MPLAY</value></InputFuncSelect><MasterVolume><value>-30.0</value></MasterVolume></item>"
                if "d_video.asp" in url:
                    return 200, b'<FORM name="video"><input type="radio" name="radioMonitorOut" value="1" checked></FORM>'
                if "192.168.1.220:8060/query/device-info" in url:
                    return 200, b"<device-info><power-mode>Ready</power-mode></device-info>"
                return 200, b"ok"

            fake_adb = ac.FireTvAdbController(adb_bin="adb.exe", runner=fake_runner, settle_sec=0.0)
            ham = ha.HouseAudioManager(
                root_dir=tmp,
                config=ha.HouseAudioConfig(denon_enabled=True, denon_host="192.168.1.15", cube_enabled=True, cube_host="192.168.1.151"),
                allow_network=False,
                denon_http_get=fake_http_get,
                cube_http_post=lambda _u, _b, _h, _t: (200, b"ok"),
                sleep_fn=lambda _s: None,
            )
            wb_cfg = ac.WallboardConfig(fire_tv_host="192.168.1.204")
            disp = dc.GymDisplayController(
                config=dc.GymDisplaysConfig(
                    primary=dc.PrimaryDisplayConfig(host="192.168.1.230"),
                    spin=dc.SpinDisplayConfig(host="192.168.1.220", auto_denon_dual=True),
                    cube_host="192.168.1.151",
                ),
                adb_controller=fake_adb,
                denon_client=ham.denon,
                http_get=fake_http_get,
                http_post=lambda _u, _b, _h, _t: (200, b"ok"),
                sleep_fn=lambda _s: None,
                allow_network=False,
            )
            svc = ac.ArmoryCamService(root_dir=tmp)
            svc.shows = sd.ShowDirector(
                root_dir=tmp,
                house_audio=ham,
                displays=disp,
                adb_controller=fake_adb,
                wallboard_cfg_fn=lambda: wb_cfg,
                ffmpeg_bin=ffmpeg_bin,
                allow_network=False,
                http_get=fake_http_get,
                sleep_fn=lambda _s: None,
            )
            svc.shows.update_fx_hooks({"lightsHost": "192.168.1.60", "fogHost": "192.168.1.61"})

            # 1. Multi-speech cues (1 intro + 2 video) + custom fxCues bake cleanly
            svc.shows.update_show(
                "ryder_walkin",
                {
                    "videoSourceFile": "ryder_walkin_video.mp4",
                    "introStartSec": 1.0,
                    "excludeMainTv": True,
                    "speechCues": [
                        {"id": "ic1", "target": "intro", "atSec": 3.5, "text": "Here comes Ryder!"},
                        {"id": "vc1", "target": "video", "atSec": 0.5, "text": "Part one!", "postDenonVol": 60},
                        {"id": "vc2", "target": "video", "atSec": 2.2, "text": "Part two!", "postDenonVol": 52},
                    ],
                    "fxCues": [
                        {"id": "fx1", "target": "video", "atSec": 1.0, "type": "flash", "durationSec": 0.25, "count": 2, "screenFlash": True},
                        {"id": "fx2", "target": "video", "atSec": 1.5, "type": "fog", "durationSec": 5.0, "count": 1, "screenFlash": False},
                    ],
                },
                rebuild=True,
            )
            mm_meta = svc.shows._read_show_meta("ryder_walkin")
            self.assertEqual(len(mm_meta.get("speechCueTimings") or []), 2)

            # 2. Live config update with rebuild=False preserves MP4 mtime!
            app = ac.create_app(svc)
            client = app.test_client()
            mp4_mtime = svc.shows.show_mp4_path("ryder_walkin").stat().st_mtime_ns
            r_quick = client.post(
                "/api/shows/ryder_walkin/config",
                json={"excludeMainTv": True, "fxCues": [{"id": "fx1", "target": "video", "atSec": 1.1, "type": "flash", "durationSec": 0.25, "count": 2, "screenFlash": True}, {"id": "fx2", "target": "video", "atSec": 1.5, "type": "fog", "durationSec": 5.0, "count": 1, "screenFlash": False}], "rebuild": False},
            )
            self.assertEqual(r_quick.status_code, 200)
            self.assertEqual(svc.shows.show_mp4_path("ryder_walkin").stat().st_mtime_ns, mp4_mtime)

            # 3. Fire show with exclude_main_tv=True and prev_media playing=True -> verify skip Hisense + flashEvents + auto-resume!
            q = svc.shows.subscribe_events(role="test_obs")
            res1 = svc.shows.fire_show("ryder_walkin", async_run=False, exclude_main_tv=True)
            self.assertTrue(res1["ok"])
            self.assertTrue(res1["prestage"]["tv"].get("excluded"))
            evts = []
            while not q.empty():
                evts.append(q.get_nowait())
            svc.shows.unsubscribe_events(q, role="test_obs")

            play_evt = next(e for e in evts if e.get("type") == "stage_play")
            self.assertEqual(len(play_evt.get("flashEvents") or []), 1)
            self.assertTrue(any("192.168.1.61/rpc/Switch.Set?id=0&on=true&toggle_after=5" in u for u in http_calls))

            joined_adb = [" ".join(c) for c in adb_cmds]
            # Primary Hisense (192.168.1.230) must NOT receive any ADB commands
            self.assertFalse(any("192.168.1.230" in s for s in joined_adb))
            # Cube must force-stop overlay + refocus YouTube + send keyevent 126
            self.assertTrue(any("192.168.1.151:5555" in s and "am force-stop com.froriep.armorywallboard" in s for s in joined_adb))
            self.assertTrue(any("192.168.1.151:5555" in s and "input keyevent 126" in s for s in joined_adb))

            # 4. When Cube was previously PAUSED (wasPlaying=False), MUST NOT send keyevent 126!
            adb_cmds.clear()
            cube_state["playing"] = False
            res2 = svc.shows.fire_show("ryder_walkin", async_run=False, exclude_main_tv=True)
            self.assertTrue(res2["ok"])
            joined_adb2 = [" ".join(c) for c in adb_cmds]
            self.assertFalse(any("192.168.1.151:5555" in s and "input keyevent 126" in s for s in joined_adb2))

            # 5. Dashboard HTML includes new Show Lab UI controls + Stage flash overlay
            dash = client.get("/").get_data(as_text=True)
            for tok in ("devRyExcludeMainTv", "devRyAddSpeechBtn", "devRyAddFxBtn", "devScrubClock", "devVidFlash", "devRySaveQuickBtn", "devRyIntroStart"):
                self.assertIn(tok, dash)
            self.assertIn("armoryStageFlash", client.get("/stage").get_data(as_text=True))

            svc.stop_background()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_dual_zone_house_lights_rack_smith_and_pr_drop_flashes(self) -> None:
        # 1. URL resolution for rack, smith, all, and legacy fallback
        fx_dual = sd.SmartFxConfig(lights_rack_host="192.168.1.71", lights_smith_host="192.168.1.72")
        self.assertEqual(fx_dual.resolve_lights_urls(True, "rack"), ["http://192.168.1.71/rpc/Switch.Set?id=0&on=true"])
        self.assertEqual(fx_dual.resolve_lights_urls(False, "smith"), ["http://192.168.1.72/rpc/Switch.Set?id=0&on=false"])
        self.assertEqual(
            fx_dual.resolve_lights_urls(True, "all"),
            ["http://192.168.1.71/rpc/Switch.Set?id=0&on=true", "http://192.168.1.72/rpc/Switch.Set?id=0&on=true"],
        )
        fx_leg = sd.SmartFxConfig(lights_host="192.168.1.70")
        self.assertEqual(fx_leg.resolve_lights_urls(True, "all"), ["http://192.168.1.70/rpc/Switch.Set?id=0&on=true"])
        self.assertEqual(fx_leg.resolve_lights_urls(True, "rack"), ["http://192.168.1.70/rpc/Switch.Set?id=0&on=true"])

        tmp = Path(tempfile.mkdtemp(prefix="armory_dual_lights_"))
        try:
            hits: list[str] = []

            def fake_get(url: str, _to: float) -> tuple[int, bytes]:
                hits.append(url)
                if "formMainZone_MainZoneXmlStatus.xml" in url:
                    return 200, b"<item><Power><value>ON</value></Power><MasterVolume><value>-30.0</value></MasterVolume></item>"
                return 200, b"ok"

            ham = ha.HouseAudioManager(
                root_dir=tmp,
                config=ha.HouseAudioConfig(denon_enabled=True, denon_host="192.168.1.15", cube_enabled=True, cube_host="192.168.1.151"),
                allow_network=False,
                denon_http_get=fake_get,
                cube_http_post=lambda _u, _b, _h, _t: (200, b"ok"),
                sleep_fn=lambda _s: None,
            )
            svc = ac.ArmoryCamService(root_dir=tmp)
            svc.shows = sd.ShowDirector(
                root_dir=tmp,
                house_audio=ham,
                allow_network=False,
                http_get=fake_get,
                sleep_fn=lambda _s: None,
            )
            app = ac.create_app(svc)
            client = app.test_client()

            # 2. Save dual-zone hosts & trigger manual Rack/Smith/Alt Flash endpoints
            r_rack_on = client.post(
                "/api/shows/fx-hooks",
                json={"lightsRackHost": "192.168.1.71", "lightsSmithHost": "192.168.1.72", "test": "rack_on"},
            )
            self.assertEqual(r_rack_on.status_code, 200)
            self.assertIn("http://192.168.1.71/rpc/Switch.Set?id=0&on=true", hits)

            hits.clear()
            client.post("/api/shows/fx-hooks", json={"lightsRackHost": "192.168.1.71", "lightsSmithHost": "192.168.1.72", "test": "smith_off"})
            self.assertEqual(hits, ["http://192.168.1.72/rpc/Switch.Set?id=0&on=false"])

            hits.clear()
            svc.shows._flash_lights(2, zone="alternate", end_on=True, on_sec=0.1, off_sec=0.1)
            # Step 1: Rack ON + Smith OFF, both OFF; Step 2: Smith ON + Rack OFF, end_on -> both ON
            self.assertIn("http://192.168.1.71/rpc/Switch.Set?id=0&on=true", hits)
            self.assertIn("http://192.168.1.72/rpc/Switch.Set?id=0&on=false", hits)
            self.assertEqual(
                set(hits[-2:]),
                {"http://192.168.1.71/rpc/Switch.Set?id=0&on=true", "http://192.168.1.72/rpc/Switch.Set?id=0&on=true"},
            )

            # 3. Voice commands for Rack / Smith / House lights
            hits.clear()
            self.assertEqual(svc.shows.match_voice_command("Armory, turn off rack lights"), {"action": "lights", "zone": "rack", "on": False})
            self.assertEqual(svc.shows.match_voice_command("Armory, smith lights on"), {"action": "lights", "zone": "smith", "on": True})
            self.assertEqual(svc.shows.match_voice_command("Armory, lights off"), {"action": "lights", "zone": "all", "on": False})
            hv = svc._handle_local_voice_command("Armory, turn off rack lights")
            self.assertIsNotNone(hv)
            self.assertTrue(hv["ok"])
            self.assertEqual(hv["speech"], "Rack lights off")
            self.assertIn("http://192.168.1.71/rpc/Switch.Set?id=0&on=false", hits)

            # 4. PR drop-in with lightsFlashCount=2 triggers dual-zone flashes cleanly
            hits.clear()
            svc.shows.update_show("pr", {"lightsFlashCount": 2, "songDurationSec": 1.0}, rebuild=True)
            res_pr = svc.shows.fire_show("pr", async_run=False)
            self.assertTrue(res_pr["ok"])
            self.assertTrue(any("192.168.1.71/rpc/Switch.Set" in u for u in hits))
            self.assertTrue(any("192.168.1.72/rpc/Switch.Set" in u for u in hits))

            # 5. Dashboard HTML exposes active Rack/Smith test controls without legacy Shelly/Silk/DEV DROP clutter
            dash = client.get("/").get_data(as_text=True)
            for tok in ("fxRackOnBtn", "fxRackOffBtn", "fxSmithOnBtn", "fxSmithOffBtn", "fxTestAltFlashBtn"):
                self.assertIn(tok, dash)
            for dead in ("fxLightsHost", "fxLightsRackHost", "Amazon Silk", "Fully Kiosk Browser", "Microsoft Cloud Neural", "DEV DROP"):
                self.assertNotIn(dead, dash, msg=f"Removed legacy token still in DASHBOARD_HTML: {dead}")

            svc.stop_background()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_ring_disk_fallback_cuts_full_clip_despite_ingest_backlog(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_ring_fallback_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp)
            app = ac.create_app(svc)
            client = app.test_client()

            client.post(
                "/api/config",
                json={
                    "cameras": [
                        {"name": "Rack Cam", "slug": "rack_cam", "rtspUrl": "", "enabled": True, "crop": [0.0, 0.0, 1.0, 1.0], "defish": False},
                    ]
                },
            )
            client.post("/api/session/start", json={"sessionId": "sess-lag", "name": "Deadlift Day"})

            ff = shutil.which("ffmpeg") or svc.ffmpeg
            base_dt = datetime(2026, 11, 21, 14, 34, 18)
            base_ms = int(base_dt.timestamp() * 1000)
            ring_dir = svc.ring_root / "rack_cam"
            ring_dir.mkdir(parents=True, exist_ok=True)

            # Write three 3-second segments ONLY to ring_root on disk without running _ingest_closed_segments
            for i in range(4):
                seg_dt = datetime.fromtimestamp((base_ms + i * 3000) / 1000.0)
                seg_path = ring_dir / f"seg_{seg_dt.strftime('%Y%m%d_%H%M%S')}.ts"
                subprocess.run(
                    [
                        ff, "-y", "-hide_banner", "-loglevel", "error",
                        "-f", "lavfi", "-i", "color=c=blue:s=320x240:r=20:d=3",
                        "-c:v", "libx264", "-g", "15", "-bf", "0", "-pix_fmt", "yuv420p", "-f", "mpegts", str(seg_path),
                    ],
                    check=True,
                )

            found = svc.find_segments("Rack Cam", "sess-lag", base_ms + 2000, base_ms + 11000)
            self.assertEqual(len(found), 4)
            self.assertEqual(found[0].end_ms - found[0].start_ms, 3000)

            clip_res = client.post(
                "/api/clip",
                json={
                    "sessionId": "sess-lag",
                    "exName": "Deadlift",
                    "startMs": base_ms + 2000,
                    "endMs": base_ms + 11000,
                    "camera": "Rack Cam",
                },
            )
            self.assertEqual(clip_res.status_code, 200)
            clip_data = clip_res.get_json()
            self.assertTrue(clip_data["ok"])
            self.assertGreaterEqual(clip_data["durationSec"], 8)
            out_file = svc.clips_root / clip_data["lanUrl"].removeprefix("/clips/")
            dur_txt = subprocess.check_output(
                [svc.ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out_file)],
                text=True,
            ).strip()
            self.assertGreaterEqual(float(dur_txt), 8.0)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_room_voice_speak_dedup_and_worker_coalescing(self) -> None:
        spoken_direct: list[str] = []
        v1 = rv.RoomVoiceService(
            config=rv.RoomVoiceConfig(enabled=True),
            speak_fn=lambda txt: spoken_direct.append(txt) or True,
            allow_hardware_audio=False,
        )
        self.assertTrue(v1.speak_confirmation("135 for 10, check"))
        self.assertTrue(v1.speak_confirmation("135 for 10, check"))
        self.assertTrue(v1.speak_confirmation("135 for 10, got it"))
        self.assertEqual(spoken_direct, ["135 for 10, check", "135 for 10, got it"])

        played: list[str] = []
        gate = threading.Event()
        done_all = threading.Event()

        class FakeTts:
            def synthesize(self, text: str, voice: str | None = None):
                return np.ones(1600, dtype=np.float32), 16_000

        v2 = rv.RoomVoiceService(
            config=rv.RoomVoiceConfig(enabled=True, tts_voice="en-US-AndrewMultilingualNeural"),
            allow_hardware_audio=False,
        )
        v2._tts = FakeTts()

        def fake_play(pcm, sr, **kwargs):
            played.append("played")
            if len(played) == 1:
                gate.wait(timeout=2.0)
            else:
                done_all.set()
            return True

        synthesized_texts: list[str] = []
        orig_synth = v2._tts.synthesize

        def tracked_synth(text: str, voice: str | None = None):
            synthesized_texts.append(text)
            return orig_synth(text, voice=voice)

        v2._tts.synthesize = tracked_synth
        v2._play_pcm_blocking = fake_play
        v2._started = True
        worker = threading.Thread(target=v2._speaker_worker_loop, daemon=True)
        worker.start()
        try:
            v2._speaker_queue.put_nowait(("tts", ("first", "v")))
            time.sleep(0.05)
            v2._speaker_queue.put_nowait(("tts", ("stale-2", "v")))
            v2._speaker_queue.put_nowait(("tts", ("stale-3", "v")))
            v2._speaker_queue.put_nowait(("tts", ("latest-4", "v")))
            gate.set()
            self.assertTrue(done_all.wait(timeout=2.0))
            self.assertEqual(synthesized_texts, ["first", "latest-4"])
        finally:
            v2._stop_event.set()
            v2._speaker_queue.put_nowait(("stop", None))
            worker.join(timeout=1.5)

    def test_room_voice_cuda_warmup_fallback_and_end_silence_default(self) -> None:
        cfg = rv.RoomVoiceConfig()
        self.assertEqual(cfg.end_silence_ms, 580)
        self.assertEqual(cfg.model_size, "small.en")
        self.assertAlmostEqual(cfg.vad_threshold, 0.48, places=2)
        svc = rv.RoomVoiceService(config=cfg, allow_hardware_audio=False)
        self.assertIn("asrDevice", svc.status_dict())

        # Prompt must lead with capitalized wake-word command pairs so Whisper never drops "Armory"
        prompt, hotwords = rv.build_whisper_prompt("armory", ["Lat Pulldown"])
        self.assertTrue(prompt.startswith("Armory, record this. Armory, done."))
        self.assertIn("Armory", hotwords)
        self.assertIn("record this", hotwords)

        # Idle Silero VAD LSTM reset prevents continuous music drift without interrupting speech
        class _IdleVad:
            def __init__(self) -> None:
                self.resets = 0

            def reset(self) -> None:
                self.resets += 1

            def score_frame(self, _frame: np.ndarray, rms_gate: float = 0.0025) -> float:
                return 0.05

        idle_vad = _IdleVad()
        det = rv.UtteranceDetector(vad=idle_vad, vad_threshold=0.48, rms_gate=0.0025, idle_reset_frames=10)
        music_chunk = np.full(rv.VAD_FRAME_SAMPLES * 25, 0.02, dtype=np.float32)
        self.assertEqual(det.push_samples(music_chunk), [])
        self.assertEqual(idle_vad.resets, 2)
        self.assertFalse(det.is_user_speaking())

        # Ready chime must NOT mute capture and must skip entirely if user is already speaking
        v_chime = rv.RoomVoiceService(config=cfg, allow_hardware_audio=True)
        v_chime._started = True
        v_chime._mute_until_mono = 0.0
        v_chime._detector._in_speech = True
        self.assertFalse(v_chime.play_ready_chime())
        self.assertEqual(v_chime._mute_until_mono, 0.0)
        v_chime._detector._in_speech = False
        self.assertTrue(v_chime.play_ready_chime())
        self.assertEqual(v_chime._mute_until_mono, 0.0)
        q_kind, _q_data = v_chime._speaker_queue.get_nowait()
        self.assertEqual(q_kind, "ready_chime")

        calls: list[tuple[str, str]] = []

        class FakeWhisperModel:
            def __init__(self, size: str, device: str = "cpu", compute_type: str = "int8", **kwargs):
                self.device = device
                self.compute_type = compute_type
                calls.append((device, compute_type))

            def transcribe(self, audio, **kwargs):
                if self.device == "cuda":
                    raise RuntimeError("cublas64_12.dll missing")
                return iter([]), None

        with (
            mock.patch("faster_whisper.WhisperModel", FakeWhisperModel),
            mock.patch("ctranslate2.get_cuda_device_count", return_value=1),
        ):
            model, asr_dev = rv._load_whisper_model("base.en")

        self.assertEqual(asr_dev, "cpu/int8")
        self.assertEqual(calls, [("cuda", "int8_float16"), ("cuda", "float16"), ("cpu", "int8")])

    def test_gemini_tts_coalesce_disk_cache_429_and_14day_scrubber_console(self) -> None:
        # 1. Gemini implicit '...' pause coalescing + disk cache reuse + 429 friendly message
        ffmpeg_bin = shutil.which("ffmpeg") or "ffmpeg"
        tmp = Path(tempfile.mkdtemp(prefix="armory_console_scrub_"))
        try:
            cache_dir = tmp / "tts_cache"
            gem_calls: list[str] = []
            tone_pcm16 = (
                np.sin(2.0 * np.pi * 220.0 * np.linspace(0, 0.35, 8400, endpoint=False)) * 12000.0
            ).astype("<i2").tobytes()

            def fake_gem(prompt_txt: str, _v: str, _style: str) -> bytes:
                gem_calls.append(prompt_txt)
                return tone_pcm16

            out1 = tmp / "gem1.wav"
            sd.synthesize_announcer_wav(
                "Ladies and gentlemen... Straight out of Brick... Ryder Curry!!",
                voice="gemini:Fenrir",
                out_wav=out1,
                ffmpeg_bin=ffmpeg_bin,
                allow_network=False,
                tts_cache_dir=cache_dir,
                voice_style="HBO ring announcer",
                tts_secrets={"geminiKey": "AIzaDummyTestKey"},
                gemini_synth_fn=fake_gem,
            )
            self.assertEqual(len(gem_calls), 1)
            self.assertIn("Ladies and gentlemen ... Straight out of Brick ... Ryder Curry!!", gem_calls[0])
            self.assertTrue(out1.is_file())

            # Re-rendering with different mastering settings hits disk cache -> 0 new Gemini requests
            out2 = tmp / "gem2.wav"
            sd.synthesize_announcer_wav(
                "Ladies and gentlemen... Straight out of Brick... Ryder Curry!!",
                voice="gemini:Fenrir",
                out_wav=out2,
                ffmpeg_bin=ffmpeg_bin,
                allow_network=False,
                tts_cache_dir=cache_dir,
                reverb_wet=0.14,
                boost_db=4.0,
                voice_style="HBO ring announcer",
                tts_secrets={"geminiKey": "AIzaDummyTestKey"},
                gemini_synth_fn=fake_gem,
            )
            self.assertEqual(len(gem_calls), 1)
            self.assertTrue(out2.is_file())

            err_msg = sd._format_tts_error(
                "gemini",
                RuntimeError("429 RESOURCE_EXHAUSTED quota exceeded 'retryDelay': '21749s'"),
            )
            self.assertIn("10 requests/day", err_msg)
            self.assertIn("~6h 2m", err_msg)

            # 2. 14-day tape discovery (/api/tapes) & zero historical ring bleed
            svc = ac.ArmoryCamService(root_dir=tmp)
            try:
                svc.post_config = None
                cfg_cams = [
                    {"name": "Rack Cam", "slug": "rack_cam", "rtspUrl": "", "enabled": True, "motionThreshold": 2.2, "crop": [0, 0, 1, 1], "defish": False},
                    {"name": "Smith Cam", "slug": "smith_cam", "rtspUrl": "", "enabled": True, "motionThreshold": 2.2, "crop": [0, 0, 1, 1], "defish": False},
                ]
                app = ac.create_app(svc)
                client = app.test_client()
                client.post("/api/config", json={"cameras": cfg_cams})

                # Old session on 2026-11-18
                nov18 = svc.tapes_root / "sess_nov18" / "rack_cam"
                nov18.mkdir(parents=True, exist_ok=True)
                for nm in ("seg_20261118_195610.ts", "seg_20261118_195612.ts", "seg_20261118_195620.ts"):
                    (nov18 / nm).write_bytes(b"ts" * 100)
                t0 = ac.parse_segment_start_ms("seg_20261118_195610.ts")
                assert t0 is not None
                motion_rows = [
                    {"camera": "Rack Cam", "slug": "rack_cam", "file": f"seg_20261118_1956{10 + i * 2}.ts", "startMs": t0 + i * 2000, "endMs": t0 + (i + 1) * 2000, "energy": 4.2}
                    for i in range(6)
                ]
                (svc.tapes_root / "sess_nov18" / "motion.jsonl").write_text(
                    "\n".join(json.dumps(r) for r in motion_rows) + "\n", encoding="utf-8"
                )

                # Session on 2026-11-21
                nov21 = svc.tapes_root / "sess_nov21" / "smith_cam"
                nov21.mkdir(parents=True, exist_ok=True)
                (nov21 / "seg_20261121_141410.ts").write_bytes(b"ts" * 100)

                # Today's live ring segment on disk (must NOT bleed into sess_nov18 timeline!)
                live_ring = svc.ring_root / "rack_cam"
                live_ring.mkdir(parents=True, exist_ok=True)
                (live_ring / "seg_20261122_090000.ts").write_bytes(b"ts" * 100)
                t_ring_max = ac.parse_segment_start_ms("seg_20261122_090000.ts")
                assert t_ring_max is not None

                tapes_res = client.get("/api/tapes")
                self.assertEqual(tapes_res.status_code, 200)
                tapes_json = tapes_res.get_json()
                self.assertTrue(tapes_json["ok"])
                self.assertIsNotNone(tapes_json["live"])
                self.assertEqual([d["date"] for d in tapes_json["days"]], ["2026-11-21", "2026-11-18"])

                tl_res = client.get("/api/tape/timeline?sessionId=sess_nov18&camera=Rack%20Cam&buckets=60")
                self.assertEqual(tl_res.status_code, 200)
                tl_json = tl_res.get_json()
                self.assertTrue(tl_json["ok"])
                self.assertLess(tl_json["maxMs"], t_ring_max)
                self.assertIn("threshold", tl_json)
                self.assertGreaterEqual(len(tl_json["bursts"]), 1)
                self.assertIn("v", tl_json["activity"][0])

                # 3. 6-page console overhaul + scrubber UI markers & zero legacy alignment tokens
                dash = client.get("/").get_data(as_text=True)
                for tok in (
                    'data-nav="overview"',
                    'data-nav="cameras"',
                    'data-nav="footage"',
                    'data-nav="shows"',
                    'data-nav="gym"',
                    'data-nav="audio"',
                    'data-nav="clicker"',
                    'data-page="overview"',
                    'data-page="cameras"',
                    'data-page="footage"',
                    'data-page="shows"',
                    'data-page="gym"',
                    'data-page="audio"',
                    'data-page="clicker"',
                    "tsTimelineCanvas",
                    "tsPlayBtn",
                    "tsSaveClipBtn",
                    "tsDayStrip",
                    "tsBurstList",
                ):
                    self.assertIn(tok, dash, msg=f"Missing token: {tok}")
                for dead_tok in ("alignBar", "pinRefBtn", "realignModeBtn", "driftNtfyBtn", "Secondary / Pinned"):
                    self.assertNotIn(dead_tok, dash)
            finally:
                svc.stop_background()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_personalized_walkins_smart_fogger_theater_hooks_and_no_beantown(self) -> None:
        # 1. SmartFxConfig theater URL resolution & fog fallback to theaterHost
        fx_t = sd.SmartFxConfig(theater_host="192.168.1.95")
        self.assertEqual(
            fx_t.resolve_theater_scene_url("jenna", duration_ms=48000, fog_ms=3500),
            "http://192.168.1.95/api/scene?mode=jenna&ms=48000&fog_ms=3500",
        )
        self.assertEqual(fx_t.resolve_theater_stop_url(), "http://192.168.1.95/api/stop")
        self.assertEqual(fx_t.resolve_fog_url(3.5), "http://192.168.1.95/api/trigger?sec=3.5")
        self.assertEqual(fx_t.resolve_theater_scene_url("invalid_mode"), "")

        tmp = Path(tempfile.mkdtemp(prefix="armory_vip_walkins_"))
        try:
            # Seed legacy shows.json with deprecated Beantown text on jared_mark_walkin to verify migration
            legacy_cfg = {
                "fxHooks": {"theaterHost": "192.168.1.95", "lightsHost": "192.168.1.60"},
                "shows": {
                    "jared_mark_walkin": {
                        "id": "jared_mark_walkin",
                        "name": "Jared & Mark Walk-In (All the Way From Beantown)",
                        "triggers": ["jared and mark are here", "beantown walk in"],
                        "announcerText": "All the way from Beantown... Jared and Mark!!",
                    }
                },
            }
            (tmp / "shows.json").write_text(json.dumps(legacy_cfg), encoding="utf-8")

            http_hits: list[str] = []

            def fake_get(url: str, _to: float) -> tuple[int, bytes]:
                http_hits.append(url)
                if "formMainZone_MainZoneXmlStatus.xml" in url:
                    return 200, b"<item><Power><value>ON</value></Power><MasterVolume><value>-30.0</value></MasterVolume></item>"
                return 200, b'{"ok":true}'

            ham = ha.HouseAudioManager(
                root_dir=tmp,
                config=ha.HouseAudioConfig(denon_enabled=True, denon_host="192.168.1.15", cube_enabled=True, cube_host="192.168.1.151"),
                allow_network=False,
                denon_http_get=fake_get,
                cube_http_post=lambda _u, _b, _h, _t: (200, b'{"ok":true}'),
                sleep_fn=lambda _s: None,
            )
            director = sd.ShowDirector(
                root_dir=tmp,
                house_audio=ham,
                allow_network=False,
                http_get=fake_get,
                sleep_fn=lambda _s: None,
            )

            # 2. Voice trigger matching for Jenna, Avenleigh (incl. ASR spellings), Jared & Mark Prism + VIP
            self.assertEqual(director.match_voice_command("Armory, Jenna just got here")["showId"], "jenna_walkin")
            self.assertEqual(director.match_voice_command("Armory, Avenleigh is here")["showId"], "avenleigh_walkin")
            self.assertEqual(director.match_voice_command("Armory, Avenly walk in")["showId"], "avenleigh_walkin")
            self.assertEqual(director.match_voice_command("Armory, Avenlee is here")["showId"], "avenleigh_walkin")
            self.assertEqual(director.match_voice_command("Hey Armory, Tavenly is here", wake_word="hey armory")["showId"], "avenleigh_walkin")
            self.assertEqual(director.match_voice_command("Hey Armory, Avonie is here", wake_word="hey armory")["showId"], "avenleigh_walkin")
            self.assertEqual(director.match_voice_command("Armory, Jared and Mark are here")["showId"], "jared_mark_walkin")
            self.assertEqual(director.match_voice_command("Armory, Jared and Mark VIP")["showId"], "jared_mark_vip")

            # Assert zero Beantown/Boston references remain after migration
            for sid in ("jared_mark_walkin", "jared_mark_vip"):
                sp = director.get_show(sid)
                assert sp is not None
                blob = json.dumps(sp.to_dict()).lower()
                self.assertNotIn("beantown", blob)
                self.assertNotIn("boston", blob)

            # 3. Preview builds cleanly on non-thunder debut shows (add_thunder=False)
            p_jenna = director.build_show_preview("jenna_walkin", force=True)
            p_aven = director.build_show_preview("avenleigh_walkin", force=True)
            self.assertTrue(p_jenna["ok"])
            self.assertTrue(p_aven["ok"])

            # 4. Firing show with theaterHost fires /api/scene once (no double /api/trigger fog), restores lights & stops FX in finally
            http_hits.clear()
            # Clear youtube_url on a copy or fire jared_mark_vip without displays to test _run_show_sequence theater hooks
            director.update_show("jenna_walkin", {"youtubeUrl": "", "threeScreenVideo": False}, rebuild=False)
            res = director.fire_show("jenna_walkin", async_run=False)
            self.assertTrue(res["ok"])
            scene_calls = [u for u in http_hits if "/api/scene?" in u]
            trigger_calls = [u for u in http_hits if "/api/trigger?" in u]
            stop_calls = [u for u in http_hits if u == "http://192.168.1.95/api/stop"]
            self.assertEqual(len(scene_calls), 1)
            self.assertIn("mode=jenna", scene_calls[0])
            self.assertIn("fog_ms=3500", scene_calls[0])
            self.assertEqual(len(trigger_calls), 0)
            self.assertGreaterEqual(len(stop_calls), 1)
            self.assertIn("http://192.168.1.60/rpc/Switch.Set?id=0&on=false", http_hits)
            self.assertIn("http://192.168.1.60/rpc/Switch.Set?id=0&on=true", http_hits)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_duck_bed_hold_smoothness(self) -> None:
        sr = sd.SHOW_SR
        bed = np.ones((int(round(3.0 * sr)), 2), dtype=np.float32) * 0.5
        speech = np.zeros((int(round(1.6 * sr)), 2), dtype=np.float32)
        # Word 1 [0.0..0.4s], 300ms inter-word silence gap [0.4..0.7s], Word 2 [0.7..1.2s]
        speech[: int(0.4 * sr)] = 0.40
        speech[int(0.7 * sr) : int(1.2 * sr)] = 0.40
        ducked = sd.duck_bed_under_speech(bed, speech, int(0.4 * sr), sr=sr, duck_gain=0.16, base_gain=0.85)
        gap_mid = ducked[int(0.95 * sr) : int(1.00 * sr)]
        tail = ducked[int(2.60 * sr) : int(2.90 * sr)]
        self.assertLess(float(np.mean(np.abs(gap_mid))), 0.14)
        self.assertGreater(float(np.mean(np.abs(tail))), 0.35)

    def test_dj_seamless_intro_multimedia_and_walkin_beat1(self) -> None:
        ffmpeg_bin = ac.resolve_tool_bin("ffmpeg", "ARMORY_CAM_FFMPEG")
        if not ffmpeg_bin:
            self.skipTest("FFmpeg binary not present")

        tmp = Path(tempfile.mkdtemp(prefix="armory_dj_seamless_"))
        try:
            src_dir = tmp / "shows" / "sources"
            src_dir.mkdir(parents=True, exist_ok=True)
            vid_path = src_dir / "jenna_walkin_video.mp4"
            proc = subprocess.run(
                [
                    ffmpeg_bin,
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=size=640x360:rate=30:duration=6.0",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=440:sample_rate=48000:duration=6.0",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    "-shortest",
                    str(vid_path),
                ],
                capture_output=True,
                timeout=30,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr.decode("utf-8", "ignore"))

            # Loud steady Beat-1 WAV for matt_walkin onset verification
            beat_pcm = np.ones((int(round(6.0 * sd.SHOW_SR)), 2), dtype=np.float32) * 0.45
            (src_dir / "matt_beat_test.wav").write_bytes(sd.encode_stereo_pcm16_wav(beat_pcm, sr=sd.SHOW_SR))

            director = sd.ShowDirector(root_dir=tmp, ffmpeg_bin=ffmpeg_bin, allow_network=False)
            director.update_show(
                "jenna_walkin",
                {"djSeamlessIntro": True, "djDropSec": 2.0, "videoSourceFile": "jenna_walkin_video.mp4", "overlayText": ""},
                rebuild=False,
            )
            mm_res = director.build_show_multimedia("jenna_walkin", force=True)
            self.assertTrue(mm_res["ok"], msg=str(mm_res))
            self.assertAlmostEqual(float(mm_res["introDurationSec"]), 2.0, delta=0.1)
            self.assertGreater(float(mm_res["totalDurationSec"]), 5.5)
            self.assertLess(float(mm_res["totalDurationSec"]), 6.5)

            director.update_show(
                "matt_walkin",
                {"sourceFile": "matt_beat_test.wav", "songStartSec": 0.0, "songDurationSec": 5.5, "fadeOutSec": 1.0, "addCheer": False},
                rebuild=False,
            )
            p_res = director.build_show_preview("matt_walkin", force=True)
            self.assertTrue(p_res["ok"], msg=str(p_res))
            wav_pcm = sd.read_wav_stereo_float(director.preview_wav_path("matt_walkin"))
            # Last 2.0s before outro fade must have strong beat energy (full-volume onset without muted ramp)
            mid_beat = wav_pcm[-int(round(2.5 * sd.SHOW_SR)) : -int(round(1.5 * sd.SHOW_SR))]
            self.assertGreater(float(np.sqrt(np.mean(mid_beat ** 2))), 0.20)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_show_lab_collapsible_cards_and_walkin_inline_tag_controls(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_show_lab_acc_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp)
            svc.shows.allow_network = False
            app = ac.create_app(svc)
            client = app.test_client()

            dash = client.get("/").get_data(as_text=True)
            # 1. Top-level Show Lab accordions start closed (no `open` attribute on launch)
            for tag_prefix in (
                '<details id="devRyderBox" class="dev-drop-box show-acc">',
                '<details id="ttsKeysCard" class="card show-acc"',
                '<details id="fxHooksCard" class="card show-acc"',
            ):
                self.assertIn(tag_prefix, dash)
                idx = dash.index(tag_prefix)
                close_gt = dash.index(">", idx)
                self.assertNotIn(" open", dash[idx:close_gt].lower())

            # 2. Expand/Collapse controls + shared inline hype/speed/voice helpers present
            for tok in (
                "shExpandAllBtn",
                "shCollapseAllBtn",
                "buildInlineTagBarHtml",
                "applyInlineTagToTextarea",
                "auditionShowVoice",
                "shVoice_",
                "shStyle_",
                "speed:+10%",
                "speed:+20%",
                "speed:-10%",
                "[excited]",
                "[shouting]",
                "vol:+3dB",
                "onShowAccToggle",
            ):
                self.assertIn(tok, dash, msg=f"Missing Show Lab token: {tok}")

            # 3. Updating script, voice & voiceStyle on any walk-in persists cleanly
            payload = {
                "announcerText": "[speed:+10%] [excited] Clear the floor! [shouting] JENNA!!",
                "announcerVoice": "kokoro:am_onyx",
                "voiceStyle": "High energy rockstar hype",
            }
            resp = client.post("/api/shows/jenna_walkin/config", json=payload)
            self.assertEqual(resp.status_code, 200)
            body = resp.get_json()
            self.assertTrue(body["ok"], msg=str(body))
            self.assertEqual(body["show"]["announcerText"], payload["announcerText"])
            self.assertEqual(body["show"]["announcerVoice"], payload["announcerVoice"])
            self.assertEqual(body["show"]["voiceStyle"], payload["voiceStyle"])

            reloaded = sd.ShowDirector(root_dir=tmp, allow_network=False)
            jenna = reloaded.get_show("jenna_walkin")
            assert jenna is not None
            self.assertEqual(jenna.announcer_text, payload["announcerText"])
            self.assertEqual(jenna.announcer_voice, payload["announcerVoice"])
            self.assertEqual(jenna.voice_style, payload["voiceStyle"])
        finally:
            svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_motion_engine_v2_slow_movement_and_inter_segment_continuity(self) -> None:
        # Static frames with subtle 1-LSB camera noise must stay well below threshold
        rng = np.random.default_rng(42)
        base = np.full((135, 240, 3), 80, dtype=np.uint8)
        f0 = np.clip(base.astype(np.int16) + rng.integers(-1, 2, size=base.shape), 0, 255).astype(np.uint8)
        f1 = np.clip(base.astype(np.int16) + rng.integers(-1, 2, size=base.shape), 0, 255).astype(np.uint8)
        f2 = np.clip(base.astype(np.int16) + rng.integers(-1, 2, size=base.shape), 0, 255).astype(np.uint8)
        self.assertLess(ac.compute_motion_energy_from_frames([f0, f1, f2]), 0.5)

        # Slow continuous shift across 3 frames (or across segment boundary via prev_frame) scores > 1.4
        s0 = np.full((135, 240, 3), 40, dtype=np.uint8)
        cv2.rectangle(s0, (60, 30), (110, 110), (220, 220, 220), -1)
        s1 = np.full((135, 240, 3), 40, dtype=np.uint8)
        cv2.rectangle(s1, (65, 30), (115, 110), (220, 220, 220), -1)
        s2 = np.full((135, 240, 3), 40, dtype=np.uint8)
        cv2.rectangle(s2, (70, 30), (120, 110), (220, 220, 220), -1)
        self.assertGreater(ac.compute_motion_energy_from_frames([s0, s1, s2]), 1.4)

        # Single static frame within segment vs shifted prev_frame still detects inter-segment motion
        self.assertGreater(ac.compute_motion_energy_from_frames([s2], prev_frame=s0), 1.4)

        # Masked mirror exclusion zone suppresses motion inside that quad to 0.0
        excl = [[(0.2, 0.1), (0.6, 0.1), (0.6, 0.9), (0.2, 0.9)]]
        self.assertEqual(ac.compute_motion_energy_from_frames([s0, s1, s2], exclusions=excl), 0.0)

    def test_always_on_ring_and_247_motion_archiving_lifecycle(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_m247_test_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp)
            app = ac.create_app(svc)
            client = app.test_client()
            client.post("/api/config", json={
                "motionRecord247": True,
                "cameras": [
                    {"name": "Rack Cam", "slug": "rack_cam", "rtspUrl": "", "enabled": True, "motionThreshold": 2.2},
                    {"name": "Smith Cam", "slug": "smith_cam", "rtspUrl": "", "enabled": True, "motionThreshold": 2.2},
                ],
            })
            self.assertTrue(svc.motion_record_247)

            ff = shutil.which("ffmpeg") or svc.ffmpeg
            static_ts = tmp / "static.ts"
            active_ts = tmp / "active.ts"
            subprocess.run(
                [ff, "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=gray:s=320x240:r=10:d=2",
                 "-c:v", "libx264", "-pix_fmt", "yuv420p", "-f", "mpegts", str(static_ts)],
                check=True,
            )
            subprocess.run(
                [ff, "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                 "color=c=black:s=320x240:r=10:d=2,geq=lum='if(lt(X\\,60*T)\\,240\\,10)':cb=128:cr=128",
                 "-c:v", "libx264", "-pix_fmt", "yuv420p", "-f", "mpegts", str(active_ts)],
                check=True,
            )

            rack_cfg = svc._find_camera("Rack Cam")
            assert rack_cfg is not None
            ring_rack = svc.ring_root / "rack_cam"
            ring_rack.mkdir(parents=True, exist_ok=True)
            base_dt = datetime(2026, 11, 22, 11, 0, 0)
            base_ms = int(base_dt.timestamp() * 1000)

            # 1. Idle quiet ring pre-roll segment (0s..6s) -> copied on trigger as pre-roll
            p0 = ring_rack / f"seg_{base_dt.strftime('%Y%m%d_%H%M%S')}.ts"
            shutil.copy2(static_ts, p0)
            old_t = time.time() - 2.0
            os.utime(p0, (old_t, old_t))
            svc._ingest_closed_segments(rack_cfg, time.time(), compute_energy=True)
            motion_sid = f"motion_{base_dt.strftime('%Y-%m-%d')}"
            self.assertFalse((svc.tapes_root / motion_sid).exists())

            # 2. High motion segment outside workout triggers motion_YYYY-MM-DD + copies pre-roll
            dt1 = datetime.fromtimestamp((base_ms + 3000) / 1000.0)
            p1 = ring_rack / f"seg_{dt1.strftime('%Y%m%d_%H%M%S')}.ts"
            shutil.copy2(active_ts, p1)
            os.utime(p1, (old_t, old_t))
            svc._ingest_closed_segments(rack_cfg, time.time(), compute_energy=True)
            self.assertTrue((svc.tapes_root / motion_sid / "rack_cam").is_dir())
            copied = sorted((svc.tapes_root / motion_sid / "rack_cam").glob("seg_*.ts"))
            self.assertEqual([c.name for c in copied], [p0.name, p1.name])
            self.assertGreater(svc.latest_energy.get("rack_cam", 0.0), 1.8)

            # Calling again never duplicates lines in motion.jsonl
            svc._copy_segment_to_session(motion_sid, rack_cfg, ac.SegmentInfo(path=p1, start_ms=base_ms + 3000, end_ms=base_ms + 5000, energy=8.0, camera="Rack Cam"))
            lines = (svc.tapes_root / motion_sid / "motion.jsonl").read_text(encoding="utf-8").splitlines()
            p1_lines = [ln for ln in lines if p1.name in ln]
            self.assertEqual(len(p1_lines), 1)

            # 3. During an active workout, segments go ONLY to the workout session, never to motion_YYYY-MM-DD
            client.post("/api/session/start", json={"sessionId": "workout_nov22", "name": "Upper 1"})
            dt2 = datetime.fromtimestamp((base_ms + 90_000) / 1000.0)
            p2 = ring_rack / f"seg_{dt2.strftime('%Y%m%d_%H%M%S')}.ts"
            shutil.copy2(active_ts, p2)
            os.utime(p2, (old_t, old_t))
            svc._ingest_closed_segments(rack_cfg, time.time(), compute_energy=True)
            self.assertTrue((svc.tapes_root / "workout_nov22" / "rack_cam" / p2.name).is_file())
            self.assertFalse((svc.tapes_root / motion_sid / "rack_cam" / p2.name).exists())
        finally:
            svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_nvr_scrubber_whole_day_source_filter_gap_frame_fmp4_stream_and_rescan(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_nvr_test_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp)
            app = ac.create_app(svc)
            client = app.test_client()

            cfg_res = client.post("/api/config", json={
                "motionRecord247": False,
                "cameras": [
                    {"name": "Rack Cam", "slug": "rack_cam", "rtspUrl": "", "enabled": True, "crop": [0.0, 0.0, 1.0, 1.0]},
                    {"name": "Rack Alt", "slug": "rack_alt", "sourceSlug": "rack_cam", "rtspUrl": "", "enabled": True, "crop": [0.1, 0.1, 0.9, 0.9]},
                ],
            })
            self.assertEqual(cfg_res.status_code, 200)
            self.assertTrue(cfg_res.get_json()["ok"])
            self.assertFalse(client.get("/api/config").get_json()["motionRecord247"])
            client.post("/api/config", json={"motionRecord247": True})
            self.assertTrue(client.get("/api/config").get_json()["motionRecord247"])

            ff = shutil.which("ffmpeg") or svc.ffmpeg
            green_ts = tmp / "green.ts"
            blue_ts = tmp / "blue.ts"
            subprocess.run(
                [ff, "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=green:s=320x240:r=20:d=2",
                 "-c:v", "libx264", "-pix_fmt", "yuv420p", "-f", "mpegts", str(green_ts)],
                check=True,
            )
            subprocess.run(
                [ff, "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                 "color=c=blue:s=320x240:r=20:d=2,geq=lum='if(lt(X\\,50*T)\\,230\\,20)':cb=128:cr=128",
                 "-c:v", "libx264", "-pix_fmt", "yuv420p", "-f", "mpegts", str(blue_ts)],
                check=True,
            )

            # Seed Nov 21 workout with two runs separated by a 60-minute gap, a 1-seg stub on same day,
            # a 24/7 motion tape on same day, AND a live ring segment (must not bleed into Nov 21).
            run1_ms = int(datetime(2026, 11, 21, 14, 0, 0).timestamp() * 1000)
            run2_ms = int(datetime(2026, 11, 21, 15, 0, 0).timestamp() * 1000)
            mot_ms = int(datetime(2026, 11, 21, 19, 30, 0).timestamp() * 1000)
            stub_ms = int(datetime(2026, 11, 21, 13, 0, 0).timestamp() * 1000)

            w_dir = svc.tapes_root / "w_nov21"
            (w_dir / "rack_cam").mkdir(parents=True, exist_ok=True)
            (w_dir / "session.json").write_text(json.dumps({"sessionId": "w_nov21", "name": "Lower 2", "kind": "workout", "startedAtMs": run1_ms}), encoding="utf-8")
            w_lines = []
            for base_t, count in ((run1_ms, 3), (run2_ms, 2)):
                for i in range(count):
                    tms = base_t + i * 2000
                    sn = f"seg_{datetime.fromtimestamp(tms / 1000.0).strftime('%Y%m%d_%H%M%S')}.ts"
                    shutil.copy2(blue_ts if i == 1 else green_ts, w_dir / "rack_cam" / sn)
                    w_lines.append(json.dumps({"camera": "Rack Cam", "slug": "rack_cam", "file": sn, "startMs": tms, "endMs": tms + 2000, "energy": 7.5 if i == 1 else 0.4}))
            (w_dir / "motion.jsonl").write_text("\n".join(w_lines) + "\n", encoding="utf-8")

            stub_dir = svc.tapes_root / "stub_nov21"
            (stub_dir / "rack_cam").mkdir(parents=True, exist_ok=True)
            shutil.copy2(green_ts, stub_dir / "rack_cam" / f"seg_{datetime.fromtimestamp(stub_ms / 1000.0).strftime('%Y%m%d_%H%M%S')}.ts")

            m_dir = svc.tapes_root / "motion_2026-11-21"
            (m_dir / "rack_cam").mkdir(parents=True, exist_ok=True)
            (m_dir / "session.json").write_text(json.dumps({"sessionId": "motion_2026-11-21", "name": "24/7 Motion (2026-11-21)", "kind": "motion", "startedAtMs": mot_ms}), encoding="utf-8")
            m_lines = []
            for i in range(2):
                tms = mot_ms + i * 2000
                sn = f"seg_{datetime.fromtimestamp(tms / 1000.0).strftime('%Y%m%d_%H%M%S')}.ts"
                shutil.copy2(blue_ts, m_dir / "rack_cam" / sn)
                m_lines.append(json.dumps({"camera": "Rack Cam", "slug": "rack_cam", "file": sn, "startMs": tms, "endMs": tms + 2000, "energy": 6.2}))
            (m_dir / "motion.jsonl").write_text("\n".join(m_lines) + "\n", encoding="utf-8")

            ring_dir = svc.ring_root / "rack_cam"
            ring_dir.mkdir(parents=True, exist_ok=True)
            ring_ms = int(datetime(2026, 11, 22, 9, 0, 0).timestamp() * 1000)
            shutil.copy2(green_ts, ring_dir / f"seg_{datetime.fromtimestamp(ring_ms / 1000.0).strftime('%Y%m%d_%H%M%S')}.ts")

            # 1. Zero live-ring bleed into historical workout session_samples()
            hist_samples = svc.session_samples("w_nov21")
            self.assertTrue(all(int(s["startMs"]) < ring_ms for s in hist_samples))

            # 2. /api/tapes?source=all|workout|motion suppresses 1-seg stub and exposes true durations & workoutNames
            t_all = client.get("/api/tapes?source=all").get_json()
            self.assertEqual(len(t_all["days"]), 1)
            day = t_all["days"][0]
            self.assertEqual(day["date"], "2026-11-21")
            self.assertEqual(day["tapeCount"], 2)  # stub suppressed!
            self.assertEqual(day["workoutNames"], ["Lower 2"])
            self.assertGreater(day["workoutSec"], 0)
            self.assertGreater(day["motionSec"], 0)
            self.assertLess(day["recordedSec"], 60)  # true recorded seconds, not 5.5h wall-clock span!

            t_mot = client.get("/api/tapes?source=motion").get_json()
            self.assertEqual(len(t_mot["days"]), 1)
            self.assertEqual(t_mot["days"][0]["tapes"][0]["kind"], "motion")

            t_wrk = client.get("/api/tapes?source=workout").get_json()
            self.assertEqual(t_wrk["days"][0]["tapes"][0]["sessionId"], "w_nov21")

            # 3. Whole-day timeline (__day__:2026-11-21) merges workout + 24/7 runs cleanly
            tl_day = client.get("/api/tape/timeline?sessionId=__day__:2026-11-21&camera=Rack%20Cam&source=all").get_json()
            self.assertTrue(tl_day["ok"])
            self.assertEqual(tl_day["segmentCount"], 7)
            self.assertEqual(len(tl_day["runs"]), 3)
            self.assertGreaterEqual(len(tl_day["samples"]), 7)
            self.assertIn("Rack Cam", tl_day["cameraActivity"])

            tl_only_mot = client.get("/api/tape/timeline?sessionId=__day__:2026-11-21&camera=Rack%20Cam&source=motion").get_json()
            self.assertEqual(tl_only_mot["segmentCount"], 2)
            self.assertEqual(len(tl_only_mot["runs"]), 1)

            # 4. Gap-aware /api/tape/frame?maxGapMs=10000 returns 204 inside 60m gap, 200 on footage
            gap_ts = run1_ms + 30 * 60_000
            gap_fr = client.get(f"/api/tape/frame?sessionId=__day__:2026-11-21&camera=Rack%20Cam&tsMs={gap_ts}&maxGapMs=10000")
            self.assertEqual(gap_fr.status_code, 204)
            ok_fr = client.get(f"/api/tape/frame?sessionId=__day__:2026-11-21&camera=Rack%20Cam&tsMs={run1_ms + 1000}&maxGapMs=10000")
            self.assertEqual(ok_fr.status_code, 200)
            self.assertTrue(ok_fr.data.startswith(b"\xff\xd8"))

            # 5. Continuous fMP4 /api/tape/stream.mp4 produces valid ISO BMFF boxes and 404 in empty gaps
            stream_gap = client.get(f"/api/tape/stream.mp4?sessionId=__day__:2026-11-21&camera=Rack%20Cam&startMs={gap_ts}")
            self.assertEqual(stream_gap.status_code, 404)
            self.assertTrue(stream_gap.get_json()["gap"])

            stream_ok = client.get(f"/api/tape/stream.mp4?sessionId=__day__:2026-11-21&camera=Rack%20Cam&startMs={run1_ms}&streamId=test_s1")
            self.assertEqual(stream_ok.status_code, 200)
            self.assertEqual(stream_ok.mimetype, "video/mp4")
            self.assertEqual(stream_ok.headers.get("Accept-Ranges"), "none")
            self.assertIn("X-Stream-Start-Ms", stream_ok.headers)
            self.assertIn("X-Stream-End-Ms", stream_ok.headers)
            mp4_bytes = stream_ok.data
            self.assertIn(b"ftyp", mp4_bytes[:64])
            self.assertIn(b"moov", mp4_bytes)
            self.assertIn(b"moof", mp4_bytes)

            stop_res = client.post("/api/tape/stream/stop", json={"streamId": "test_s1"})
            self.assertEqual(stop_res.status_code, 200)
            self.assertEqual(len(svc._stream_procs), 0)

            # 6. POST /api/tape/rescan writes motion_v2.json including virtual views ("Rack Alt")
            rescan_res = client.post("/api/tape/rescan", json={"sessionId": "__day__:2026-11-21", "force": True})
            self.assertEqual(rescan_res.status_code, 200)
            self.assertTrue(rescan_res.get_json()["ok"])
            deadline = time.time() + 5.0
            while time.time() < deadline:
                if (w_dir / "motion_v2.json").is_file() and not svc._scan_active:
                    break
                time.sleep(0.05)
            self.assertTrue((w_dir / "motion_v2.json").is_file())
            v2_obj = json.loads((w_dir / "motion_v2.json").read_text(encoding="utf-8"))
            self.assertEqual(v2_obj["version"], ac.MOTION_RESCAN_VERSION)
            self.assertIn("rack_cam", v2_obj["views"])
            self.assertIn("rack_alt", v2_obj["views"])
            self.assertEqual(len(v2_obj["views"]["rack_alt"]["scores"]), 5)
            tl_alt = client.get("/api/tape/timeline?sessionId=w_nov21&camera=Rack%20Alt").get_json()
            self.assertEqual(tl_alt["scanStatus"], "ready")

            # 7. Dashboard HTML exposes overhauled Workout Film Room & discrete Security NVR controls & zero legacy tokens
            dash = client.get("/").get_data(as_text=True)
            for tok in (
                "data-secview",
                "secSpeedBtn",
                'data-secstep="-30"',
                "touch-action:pan-y",
                "secZoomLbl",
                "secSnapChip",
                "data-tslayout",
                "data-tsspeed",
                "tsLoopBtn",
                "tsCastTvBtn",
                "data-tstab",
                "vaultExSel",
                "tsDaySel",
                "motionRecord247",
                "tsGapOverlay",
                "tsHoverPop",
                "tsSensSlider",
                "tsMotionOnlyBtn",
                "tsRescanBtn",
            ):
                self.assertIn(tok, dash, msg=f"Missing NVR UI token: {tok}")
            for dead_tok in ("alignBar", "pinRefBtn", "realignModeBtn", "driftNtfyBtn", "Secondary / Pinned", "secRunStrip", "secGapCollapseBtn"):
                self.assertNotIn(dead_tok, dash)
        finally:
            svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_ingest_precaches_scrub_thumbs_and_parallel_bursts(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_precache_"))
        svc = ac.ArmoryCamService(root_dir=tmp)
        try:
            app = ac.create_app(svc)
            client = app.test_client()
            client.post(
                "/api/config",
                json={
                    "cameras": [
                        {"name": "Rack Cam", "slug": "rack_cam", "rtspUrl": "", "enabled": True, "defish": False},
                    ]
                },
            )
            ff = shutil.which("ffmpeg") or svc.ffmpeg
            rack_cfg = svc._find_camera("Rack Cam")
            assert rack_cfg is not None
            ring_dir = svc.ring_root / "rack_cam"
            ring_dir.mkdir(parents=True, exist_ok=True)
            svc.recording = True
            svc.paused = False
            svc.active_session_id = "sess_precache"

            base_ms = int(datetime(2026, 11, 23, 22, 0, 0).timestamp() * 1000)
            seg_names: list[str] = []
            for i in range(4):
                seg_dt = datetime.fromtimestamp((base_ms + i * 2000) / 1000.0)
                seg_name = f"seg_{seg_dt.strftime('%Y%m%d_%H%M%S')}.ts"
                seg_names.append(seg_name)
                seg_path = ring_dir / seg_name
                if i == 0:
                    subprocess.run(
                        [
                            ff, "-y", "-hide_banner", "-loglevel", "error",
                            "-f", "lavfi", "-i", "color=c=blue:s=320x240:r=20:d=2",
                            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-f", "mpegts", str(seg_path),
                        ],
                        check=True,
                    )
                else:
                    shutil.copy2(ring_dir / seg_names[0], seg_path)
                old_t = time.time() - 5.0
                os.utime(seg_path, (old_t, old_t))

            svc._ingest_closed_segments(rack_cfg, time.time(), compute_energy=True)

            # Adaptive key-thumbing deduplicates 4 static identical frames into 1 raw960 row in daily SQLite
            self.assertGreaterEqual(svc.thumb_store.stats()["dbFiles"], 1)
            self.assertEqual(list(svc.thumbs_root.rglob("*.jpg")), [])
            db_files = list(svc.thumbs_root.glob("*.db"))
            self.assertEqual(len(db_files), 1)
            import sqlite3 as _sq
            with _sq.connect(str(db_files[0])) as _con:
                row_cnt = _con.execute("SELECT COUNT(*) FROM thumbs WHERE cam_slug='rack_cam'").fetchone()[0]
            self.assertEqual(row_cnt, 1)

            # Subsequent tape_frame_pack must hit the nearest pre-cached SQLite key-thumb for all 4 frames
            pack = svc.tape_frame_pack("Rack Cam", "sess_precache", count=4)
            self.assertTrue(pack["ok"])
            self.assertEqual(len(pack["frames"]), 4)
        finally:
            svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_camera_stall_watchdog_and_stale_connected_status(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_cam_wd_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp)

            class _FakeHungProc:
                def __init__(self, pid: int) -> None:
                    self.pid = pid
                    self.killed = False

                def poll(self):
                    return -9 if self.killed else None

                def kill(self) -> None:
                    self.killed = True

            p_rack = _FakeHungProc(1001)
            p_smith = _FakeHungProc(1002)
            now_m = 1000.0
            with svc.lock:
                svc._procs["rack_cam"] = p_rack  # type: ignore[assignment]
                svc._procs["smith_cam"] = p_smith  # type: ignore[assignment]
                svc._proc_started_mono["rack_cam"] = now_m - 60.0
                svc._proc_started_mono["smith_cam"] = now_m - 60.0
                # Rack Cam is healthy (fresh frame + fresh segment)
                svc._last_frame_mono["rack_cam"] = now_m - 1.0
                svc._last_seg_mono["rack_cam"] = now_m - 2.0
                svc.cam_connected["rack_cam"] = True
                # Smith Cam hung 25s ago (zero frames, zero segments)
                svc._last_frame_mono["smith_cam"] = now_m - 25.0
                svc._last_seg_mono["smith_cam"] = now_m - 25.0
                svc.cam_connected["smith_cam"] = True

            # Before watchdog kills it, stale connected check must already report False for smith_cam
            with svc.lock:
                self.assertTrue(svc._is_source_connected_locked("rack_cam", now_mono=now_m))
                self.assertFalse(svc._is_source_connected_locked("smith_cam", now_mono=now_m))

            restarted = svc.check_camera_stall_watchdog(now_mono=now_m, stall_sec=20.0)
            self.assertEqual(restarted, ["smith_cam"])
            self.assertFalse(p_rack.killed)
            self.assertTrue(p_smith.killed)
            self.assertFalse(svc.cam_connected["smith_cam"])
            self.assertTrue(svc.cam_connected["rack_cam"])
            self.assertEqual(svc._cam_watchdog_restarts.get("smith_cam"), 1)

            # Orphaned 0-byte .ts file older than 30s must be cleaned up during ingest
            rack_cfg = svc._find_camera("Rack Cam")
            assert rack_cfg is not None
            ring_dir = svc.ring_root / "rack_cam"
            ring_dir.mkdir(parents=True, exist_ok=True)
            zero_ts = ring_dir / "seg_20261124_121503.ts"
            zero_ts.write_bytes(b"")
            old_t = time.time() - 60.0
            os.utime(zero_ts, (old_t, old_t))
            svc._ingest_closed_segments(rack_cfg, time.time(), compute_energy=False)
            self.assertFalse(zero_ts.exists())
        finally:
            svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_proportional_denon_ducking_and_jarvis_openwakeword_flow(self) -> None:
        # 1. Exponential proportional duck curve: 0 dB <= Vol 45 (-35 dB), growing smoothly to ~18.5 dB @ Vol 70 & 24 dB @ Vol 75
        self.assertEqual(ha.compute_proportional_duck_db(-40.0), 0.0)
        self.assertEqual(ha.compute_proportional_duck_db(-35.0), 0.0)
        self.assertEqual(ha.compute_proportional_duck_db(-30.0), 1.5)
        self.assertEqual(ha.compute_proportional_duck_db(-25.0), 4.5)
        self.assertEqual(ha.compute_proportional_duck_db(-20.0), 8.0)
        self.assertEqual(ha.compute_proportional_duck_db(-15.0), 13.0)
        self.assertEqual(ha.compute_proportional_duck_db(-10.0), 18.0)
        self.assertEqual(ha.compute_proportional_duck_db(-5.0), 24.0)

        # 2. Fast 1-step begin_wake_duck -> nested duck_context -> smooth restore on end_wake_duck
        state = {"vol": -10.0, "cmds": []}

        def fake_denon(url: str, _timeout: float) -> tuple[int, bytes]:
            if "formMainZone_MainZoneXmlStatus.xml" in url:
                xml = (
                    f"<item><Power><value>ON</value></Power><InputFuncSelect><value>MPLAY</value></InputFuncSelect>"
                    f"<MasterVolume><value>{state['vol']:.1f}</value></MasterVolume>"
                    f"<Mute><value>off</value></Mute><SurrMode><value>MULTI CH STEREO</value></SurrMode></item>"
                )
                return 200, xml.encode("utf-8")
            if "formiPhoneAppDirect.xml?" in url:
                cmd = url.split("?", 1)[1]
                state["cmds"].append(cmd)
                if cmd.startswith("MV"):
                    raw = cmd[2:]
                    val = float(raw[:2]) + (0.5 if len(raw) == 3 and raw[2] == "5" else 0.0)
                    state["vol"] = val - 80.0
                return 200, b""
            return 404, b""

        ha_cfg = ha.HouseAudioConfig(
            denon_enabled=True,
            denon_host="192.168.1.15",
            denon_duck_enabled=True,
            denon_duck_mode="proportional",
            denon_duck_threshold_db=-35.0,
            denon_duck_max_drop_db=24.0,
            denon_duck_span_db=30.0,
            denon_duck_exponent=1.55,
            denon_duck_floor_db=-35.0,
            denon_ramp_steps=3,
            denon_ramp_step_ms=0,
        )
        denon = ha.DenonAvrClient(lambda: ha_cfg, http_get=fake_denon, sleep_fn=lambda _s: None)

        # Below Vol 45 (-36 dB) -> zero ducking
        state["vol"] = -36.0
        r_low = denon.begin_wake_duck()
        self.assertFalse(r_low["ducked"])
        self.assertEqual(state["cmds"], [])

        # At Vol 70 (-10 dB) -> single-step instant dip to -28.0 dB (Vol 52.0)
        state["vol"] = -10.0
        r_hi = denon.begin_wake_duck(max_hold_sec=30.0, use_cache_sec=0.0)
        self.assertTrue(r_hi["ducked"])
        self.assertAlmostEqual(r_hi["dropDb"], 18.0)
        self.assertAlmostEqual(state["vol"], -28.0)
        self.assertEqual(len(state["cmds"]), 1)

        # Nested duck_context during TTS readback does not double-duck or prematurely restore
        with denon.duck_context() as nested:
            self.assertTrue(nested["ducked"])
            self.assertTrue(nested["nested"])
            self.assertAlmostEqual(state["vol"], -28.0)
        self.assertAlmostEqual(state["vol"], -28.0)

        # Release wake duck -> smooth 3-step restore back to -10.0 dB (MV70)
        r_end = denon.end_wake_duck()
        self.assertTrue(r_end["restored"])
        self.assertAlmostEqual(state["vol"], -10.0)
        self.assertEqual(state["cmds"][-1], "MV70")

        # 3. Jarvis wake prefix stripping in display_control & room_voice + SSE translation for Armory APK
        self.assertEqual(dc._strip_wake_prefix("Hey Jarvis, open the gym", wake_word="hey jarvis"), "open the gym")
        self.assertEqual(dc._strip_wake_prefix("Jarvis, next song", wake_word="hey jarvis"), "next song")
        self.assertEqual(rv.strip_wake_word("Hey Jarvis, record this.", "hey jarvis"), "record this.")
        self.assertEqual(rv.strip_wake_word("Hey Jarvis", "hey jarvis"), "")
        self.assertTrue(rv.matches_wake_word("Hey Jarvis, 225 for 8", "hey jarvis"))
        p_j, hw_j = rv.build_whisper_prompt("hey jarvis", ["Lat Pulldown"])
        self.assertTrue(p_j.startswith("Hey Jarvis, record this. Hey Jarvis, done."))
        self.assertIn("Hey Jarvis", hw_j)

        # 4. Streaming openWakeWord flow: wake -> Denon duck (no chime) -> lone wake keeps armed -> command translates SSE to client wake
        duck_events: list[str] = []

        class _FakeOwwSpotter:
            ready = True
            latest_score = 0.0
            threshold = 0.38
            model_name = "hey_jarvis_v0.1"

            def __init__(self) -> None:
                self.fire_next = False

            def reset(self) -> None:
                pass

            def push_samples(self, _pcm: np.ndarray, now_mono: float | None = None) -> tuple[bool, float]:
                if self.fire_next:
                    self.fire_next = False
                    self.latest_score = 0.99
                    return True, 0.99
                return False, 0.02

        spot = _FakeOwwSpotter()
        spoken: list[str] = []
        vcfg = rv.RoomVoiceConfig(wake_word="hey jarvis", wake_engine="openwakeword", wake_threshold=0.38)
        svc = rv.RoomVoiceService(
            config=vcfg,
            speak_fn=lambda txt: (spoken.append(txt), True)[1],
            allow_hardware_audio=False,
            wake_spotter=spot,
            wake_duck_callbacks={
                "begin": lambda: (duck_events.append("begin"), {"ducked": True, "dropDb": 18.5, "fromDb": -10.0, "toDb": -28.5})[1],
                "end": lambda: (duck_events.append("end"), {"restored": True})[1],
                "extend": lambda _s=6.0: duck_events.append("extend"),
            },
        )
        # Pixel APK pushes "armory" context -> must NOT overwrite server's "hey jarvis" wake word
        svc.set_context(active=True, wake_word="armory", readback=True)
        self.assertEqual(svc.status_dict()["wakeWord"], "hey jarvis")

        # Idle audio with no wake -> 0 utterances queued
        idle_chunk = np.full(rv.VAD_FRAME_SAMPLES * 4, 0.05, dtype=np.float32)
        svc._ingest_pcm16_frame(idle_chunk, muted=False, now_ms=10_000, now_mono=10.0)
        self.assertTrue(svc._utt_queue.empty())
        self.assertEqual(duck_events, [])

        # Wake detected even during speaker-mute (barge-in) -> arms, clears mute, begins unbroken utterance, emits teal-pill SSE arm event
        svc.sse_clients = 1
        svc._mute_until_mono = 999999.0
        spot.fire_next = True
        svc._ingest_pcm16_frame(idle_chunk, muted=True, now_ms=11_000, now_mono=11.0)
        self.assertGreater(svc.armed_until_ms, 11_000)
        self.assertEqual(svc._mute_until_mono, 0.0)
        self.assertTrue(svc._detector._in_speech)
        # Wait briefly for wake callback thread
        for _ in range(30):
            if "begin" in duck_events and any(e.get("transcript") == "Hey Jarvis" for e in svc._events):
                break
            time.sleep(0.02)
        self.assertIn("begin", duck_events)
        self.assertTrue(svc._wake_duck_held)
        self.assertTrue(any(e.get("transcript") == "Hey Jarvis" for e in svc._events))

        # Lone "Hey Jarvis" transcribed during capture -> stays armed + stays ducked!
        lone = svc._emit_transcript("Hey Jarvis.", latency_ms=120, from_oww=True)
        self.assertFalse(lone["emitted"])
        self.assertTrue(lone.get("awaitingCommand"))
        self.assertTrue(svc._wake_duck_held)

        # Actual command "225 for 8" -> dashboard and SSE both emit "Hey Jarvis, 225 for 8" (never re-prefixed to client_wake)
        svc.sse_clients = 1
        em = svc._emit_transcript("225 for 8", latency_ms=280, from_oww=True)
        self.assertTrue(em["emitted"])
        self.assertEqual(em["transcript"], "Hey Jarvis, 225 for 8")
        self.assertEqual(svc._events[-1]["transcript"], "Hey Jarvis, 225 for 8")
        self.assertEqual(svc._events[-1]["wakeWord"], "hey jarvis")

        # Ack with TTS speech -> speaks confirmation & releases wake duck once finished
        svc.handle_ack(speech="225 for 8, locked in", text="✓ 225 lb × 8", kind="ok")
        self.assertEqual(spoken, ["225 for 8, locked in"])
        self.assertIn("extend", duck_events)
        self.assertIn("end", duck_events)
        self.assertFalse(svc._wake_duck_held)

        # Stale afterId higher than post-restart event_seq must NEVER drop new SSE events!
        svc._stop_event.clear()
        stream = svc.subscribe_sse(after_id=svc.event_seq + 999999)
        _ = next(stream)
        svc._emit_transcript("record this", latency_ms=150, from_oww=True)
        frame = next(stream).decode("utf-8")
        stream.close()
        self.assertIn("Hey Jarvis, record this", frame)

    def test_dual_stage_listening_vs_speaking_ducking_and_dashboard_api(self) -> None:
        state = {"vol": -10.0, "cmds": []}

        def fake_denon(url: str, _timeout: float) -> tuple[int, bytes]:
            if "formMainZone_MainZoneXmlStatus.xml" in url:
                xml = (
                    f"<item><Power><value>ON</value></Power><InputFuncSelect><value>MPLAY</value></InputFuncSelect>"
                    f"<MasterVolume><value>{state['vol']:.1f}</value></MasterVolume>"
                    f"<Mute><value>off</value></Mute><SurrMode><value>MULTI CH STEREO</value></SurrMode></item>"
                )
                return 200, xml.encode("utf-8")
            if "formiPhoneAppDirect.xml?" in url:
                cmd = url.split("?", 1)[1]
                state["cmds"].append(cmd)
                if cmd.startswith("MV"):
                    raw = cmd[2:]
                    val = float(raw[:2]) + (0.5 if len(raw) == 3 and raw[2] == "5" else 0.0)
                    state["vol"] = val - 80.0
                return 200, b""
            return 404, b""

        ha_cfg = ha.HouseAudioConfig(
            denon_enabled=True,
            denon_host="192.168.1.15",
            denon_duck_enabled=True,
            denon_duck_mode="proportional",
            denon_duck_threshold_db=-35.0,  # Vol 45
            denon_duck_max_drop_db=24.0,
            denon_duck_span_db=30.0,
            denon_duck_exponent=1.55,
            denon_duck_floor_db=-35.0,
            denon_output_duck_mode="proportional",
            denon_output_duck_threshold_db=-30.0,  # Vol 50
            denon_output_duck_max_drop_db=10.0,
            denon_output_duck_span_db=25.0,
            denon_output_duck_exponent=1.50,
            denon_output_duck_floor_db=-35.0,
            denon_ramp_steps=3,
            denon_ramp_step_ms=0,
        )
        denon = ha.DenonAvrClient(lambda: ha_cfg, http_get=fake_denon, sleep_fn=lambda _s: None)

        # 1. Listening Deep (-18 dB @ Vol 70 -> -28 dB) transitions smoothly to Speaking Mild (-7 dB @ Vol 70 -> -17 dB), then restores to -10 dB
        r_wake = denon.begin_wake_duck(max_hold_sec=30.0, use_cache_sec=0.0)
        self.assertTrue(r_wake["ducked"])
        self.assertEqual(r_wake["stage"], "listen")
        self.assertAlmostEqual(r_wake["dropDb"], 18.0)
        self.assertAlmostEqual(state["vol"], -28.0)

        with denon.duck_context(stage="output") as out_ctx:
            self.assertTrue(out_ctx["ducked"])
            self.assertTrue(out_ctx["nested"])
            self.assertAlmostEqual(out_ctx["toDb"], -17.0)
            self.assertAlmostEqual(state["vol"], -17.0)
        # Still held at output level until end_wake_duck releases
        self.assertAlmostEqual(state["vol"], -17.0)

        r_end = denon.end_wake_duck()
        self.assertTrue(r_end["restored"])
        self.assertAlmostEqual(state["vol"], -10.0)
        self.assertEqual(state["cmds"][-1], "MV70")

        # 2. Listening Deep + Speaking Off -> music restores immediately when Jarvis replies, and end_wake_duck avoids redundant MV ramp
        ha_cfg.denon_output_duck_mode = "off"
        state["cmds"].clear()
        r_wake2 = denon.begin_wake_duck(max_hold_sec=30.0, use_cache_sec=0.0)
        self.assertTrue(r_wake2["ducked"])
        self.assertAlmostEqual(state["vol"], -28.0)
        with denon.duck_context(stage="output") as out_off_ctx:
            self.assertTrue(out_off_ctx["nested"])
            self.assertAlmostEqual(state["vol"], -10.0)
        cmds_before_end = len(state["cmds"])
        r_end2 = denon.end_wake_duck()
        self.assertTrue(r_end2["restored"])
        self.assertTrue(r_end2.get("alreadyAtSaved"))
        self.assertEqual(len(state["cmds"]), cmds_before_end)

        # 3. Listening Off + Speaking Proportional -> wake leaves Denon untouched, standalone output speech still ducks -7 dB & restores
        ha_cfg.denon_duck_enabled = False
        ha_cfg.denon_output_duck_mode = "proportional"
        state["cmds"].clear()
        r_no_wake = denon.begin_wake_duck(max_hold_sec=30.0, use_cache_sec=0.0)
        self.assertFalse(r_no_wake["ducked"])
        self.assertEqual(r_no_wake["reason"], "disabled")
        self.assertEqual(state["cmds"], [])

        with denon.duck_context(stage="output") as solo_out:
            self.assertTrue(solo_out["ducked"])
            self.assertEqual(solo_out["stage"], "output")
            self.assertAlmostEqual(solo_out["dropDb"], 7.0)
            self.assertAlmostEqual(state["vol"], -17.0)
        self.assertAlmostEqual(state["vol"], -10.0)

        # 4. Dashboard HTML + /api/audio/config persistence + /api/audio/denon/test-duck stage support
        tmp = Path(tempfile.mkdtemp(prefix="armory_cam_dual_duck_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp)
            svc.house_audio.denon._http_get = fake_denon
            svc.house_audio.denon._sleep = lambda _s: None
            app = ac.create_app(svc)
            client = app.test_client()

            dash_html = client.get("/").get_data(as_text=True)
            for marker in (
                "haListenPresets",
                "haOutPresets",
                "haListenDuckMode",
                "haOutDuckMode",
                "haListenPreview",
                "haOutPreview",
                "haTestListenDipBtn",
                "haTestOutDipBtn",
                "HA_LISTEN_PRESETS",
                "HA_OUT_PRESETS",
                "runDenonStageDip",
            ):
                self.assertIn(marker, dash_html)

            save_res = client.post(
                "/api/audio/config",
                json={
                    "denonEnabled": True,
                    "denonHost": "192.168.1.15",
                    "denonDuckEnabled": True,
                    "denonDuckMode": "proportional",
                    "denonDuckThresholdDb": -35.0,
                    "denonDuckMaxDropDb": 24.0,
                    "denonDuckSpanDb": 30.0,
                    "denonDuckExponent": 1.55,
                    "denonDuckFloorDb": -35.0,
                    "denonOutputDuckMode": "proportional",
                    "denonOutputDuckThresholdDb": -30.0,
                    "denonOutputDuckMaxDropDb": 10.0,
                    "denonOutputDuckSpanDb": 25.0,
                    "denonOutputDuckExponent": 1.50,
                    "denonOutputDuckFloorDb": -35.0,
                    "denonRampStepMs": 20,
                },
            )
            self.assertEqual(save_res.status_code, 200)
            saved_cfg = save_res.get_json()["config"]
            self.assertEqual(saved_cfg["denonDuckMode"], "proportional")
            self.assertEqual(saved_cfg["denonOutputDuckMode"], "proportional")
            self.assertAlmostEqual(saved_cfg["denonOutputDuckMaxDropDb"], 10.0)
            self.assertAlmostEqual(saved_cfg["denonOutputDuckThresholdDb"], -30.0)

            # Test stage="listen" (force=False) dips -18 dB at Vol 70, stage="output" dips -7 dB
            state["vol"] = -10.0
            t_listen = client.post("/api/audio/denon/test-duck", json={"stage": "listen", "force": False, "holdSec": 0.3}).get_json()
            self.assertTrue(t_listen["ok"], t_listen)
            self.assertEqual(t_listen["stage"], "listen")
            self.assertAlmostEqual(t_listen["duck"]["dropDb"], 18.0)
            self.assertAlmostEqual(state["vol"], -10.0)

            t_out = client.post("/api/audio/denon/test-duck", json={"stage": "output", "force": False, "holdSec": 0.3}).get_json()
            self.assertTrue(t_out["ok"], t_out)
            self.assertEqual(t_out["stage"], "output")
            self.assertAlmostEqual(t_out["duck"]["dropDb"], 7.0)
            self.assertAlmostEqual(state["vol"], -10.0)

            # Setting Speaking Duck to "off" skips dip when force=False
            client.post("/api/audio/config", json={"denonOutputDuckMode": "off"})
            t_off = client.post("/api/audio/denon/test-duck", json={"stage": "output", "force": False, "holdSec": 0.3}).get_json()
            self.assertFalse(t_off["ok"], t_off)
            self.assertEqual(t_off["duck"]["reason"], "output_off")
        finally:
            svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_async_output_restore_failure_partial_race_and_retry_hold(self) -> None:
        state: dict[str, Any] = {"vol": -10.0, "cmds": [], "fail_mv": False, "fail_after_mv": None, "mv_calls": 0}

        def fake_denon(url: str, _timeout: float) -> tuple[int, bytes]:
            if "formMainZone_MainZoneXmlStatus.xml" in url:
                xml = (
                    f"<item><Power><value>ON</value></Power><InputFuncSelect><value>MPLAY</value></InputFuncSelect>"
                    f"<MasterVolume><value>{float(state['vol']):.1f}</value></MasterVolume>"
                    f"<Mute><value>off</value></Mute><SurrMode><value>MULTI CH STEREO</value></SurrMode></item>"
                )
                return 200, xml.encode("utf-8")
            if "formiPhoneAppDirect.xml?" in url:
                cmd = url.split("?", 1)[1]
                state["cmds"].append(cmd)
                if cmd.startswith("MV"):
                    state["mv_calls"] = int(state["mv_calls"]) + 1
                    fail_after = state["fail_after_mv"]
                    if state["fail_mv"] or (fail_after is not None and int(state["mv_calls"]) > int(fail_after)):
                        return 500, b""
                    raw = cmd[2:]
                    val = float(raw[:2]) + (0.5 if len(raw) == 3 and raw[2] == "5" else 0.0)
                    state["vol"] = val - 80.0
                return 200, b""
            return 404, b""

        def join_restore_threads() -> None:
            for th in list(threading.enumerate()):
                if th.name == "denon-output-restore" and th.is_alive():
                    th.join(timeout=2.0)

        ha_cfg = ha.HouseAudioConfig(
            denon_enabled=True,
            denon_host="192.168.1.15",
            denon_duck_enabled=True,
            denon_duck_mode="proportional",
            denon_duck_threshold_db=-35.0,
            denon_duck_max_drop_db=24.0,
            denon_duck_span_db=30.0,
            denon_duck_exponent=1.55,
            denon_duck_floor_db=-35.0,
            denon_output_duck_mode="off",
            denon_ramp_steps=2,
            denon_ramp_step_ms=0,
        )
        denon = ha.DenonAvrClient(
            lambda: ha_cfg,
            http_get=fake_denon,
            sleep_fn=lambda _s: None,
            async_output_restore=True,
        )

        # 1. Total HTTP failure in async _bg_restore: _ducked_db stays at -28.0 so end_wake_duck restores cleanly
        r1 = denon.begin_wake_duck(max_hold_sec=30.0, use_cache_sec=0.0)
        self.assertTrue(r1["ducked"])
        self.assertAlmostEqual(float(state["vol"]), -28.0)
        state["fail_mv"] = True
        with denon.duck_context(stage="output"):
            pass
        join_restore_threads()
        self.assertAlmostEqual(float(state["vol"]), -28.0)
        state["fail_mv"] = False
        end1 = denon.end_wake_duck()
        self.assertTrue(end1["restored"], end1)
        self.assertIsNone(end1.get("restoreSkipped"))
        self.assertAlmostEqual(float(state["vol"]), -10.0)

        # 2. Partial ramp in async _bg_restore (step 1 of 2 succeeds, step 2 fails on all retry attempts)
        state["cmds"].clear()
        state["mv_calls"] = 0
        state["fail_after_mv"] = None
        r2 = denon.begin_wake_duck(max_hold_sec=30.0, use_cache_sec=0.0)
        self.assertTrue(r2["ducked"])
        self.assertAlmostEqual(float(state["vol"]), -28.0)
        state["mv_calls"] = 0
        state["fail_after_mv"] = 1
        with denon.duck_context(stage="output"):
            pass
        join_restore_threads()
        self.assertAlmostEqual(float(state["vol"]), -19.0)
        state["fail_after_mv"] = None
        end2 = denon.end_wake_duck()
        self.assertTrue(end2["restored"], end2)
        self.assertIsNone(end2.get("restoreSkipped"))
        self.assertAlmostEqual(float(state["vol"]), -10.0)

        # 3. Late _bg_restore thread race: generation check aborts stale restore after end_wake_duck already finished
        state["cmds"].clear()
        r3 = denon.begin_wake_duck(max_hold_sec=30.0, use_cache_sec=0.0)
        self.assertTrue(r3["ducked"])
        denon._lock.acquire()
        try:
            with denon.duck_context(stage="output"):
                pass
            end3 = denon.end_wake_duck()
            self.assertTrue(end3["restored"], end3)
            self.assertAlmostEqual(float(state["vol"]), -10.0)
            cmds_at_end = list(state["cmds"])
        finally:
            denon._lock.release()
        join_restore_threads()
        self.assertEqual(state["cmds"], cmds_at_end)
        self.assertAlmostEqual(float(state["vol"]), -10.0)

        # 4. Retry hold (hold_listen_level=True): output duck=off must not ramp Denon up during retry prompt
        state["cmds"].clear()
        r4 = denon.begin_wake_duck(max_hold_sec=30.0, use_cache_sec=0.0)
        self.assertTrue(r4["ducked"])
        self.assertAlmostEqual(float(state["vol"]), -28.0)
        denon.extend_wake_duck(10.0, hold_listen_level=True)
        with denon.duck_context(stage="output"):
            pass
        join_restore_threads()
        self.assertAlmostEqual(float(state["vol"]), -28.0)
        end4 = denon.end_wake_duck()
        self.assertTrue(end4["restored"], end4)
        self.assertAlmostEqual(float(state["vol"]), -10.0)

    def test_no_app_session_spoken_alerts_and_atlas_voice_auditions(self) -> None:
        spoken: list[str] = []
        chimes: list[str] = []
        vcfg = rv.RoomVoiceConfig(wake_word="hey jarvis", wake_engine="openwakeword", speaker_readback=True)
        svc_v = rv.RoomVoiceService(
            config=vcfg,
            speak_fn=lambda txt: (spoken.append(txt), True)[1],
            on_fallback_transcript=lambda _txt: False,
            allow_hardware_audio=False,
        )
        svc_v._chime_fn = lambda kind: (chimes.append(kind), True)[1]

        # 1. No phone app connected (sse_clients == 0 and fallback False) -> plays subtle "bum bum" error chime ONLY on workout commands
        em_no_app = svc_v._emit_transcript("225 for 8", latency_ms=210, from_oww=True)
        self.assertTrue(em_no_app["emitted"])
        self.assertEqual(em_no_app["ackText"], "App not connected")
        self.assertEqual(spoken, [])
        self.assertEqual(chimes, ["error"])

        # 1b. Non-workout / room open phrases must NEVER play error chime or speak "App not connected"
        spoken.clear()
        chimes.clear()
        em_open_chatter = svc_v._emit_transcript("open", latency_ms=150, from_oww=True)
        self.assertTrue(em_open_chatter["emitted"])
        self.assertEqual(em_open_chatter["ackText"], "")
        self.assertEqual(spoken, [])
        self.assertEqual(chimes, [])
        self.assertEqual(
            dc.parse_display_voice_command("Hey Armory, open", wake_word="hey armory")["target"],
            "open_gym",
        )
        self.assertEqual(
            dc.parse_display_voice_command("Armory, open the gym", wake_word="hey armory")["target"],
            "open_gym",
        )
        self.assertEqual(
            dc.parse_display_voice_command("Hey Armoury, open up", wake_word="hey armory")["target"],
            "open_gym",
        )
        self.assertTrue(
            dc.parse_display_voice_command("Hey Armory, open", wake_word="hey armory").get("silent")
        )

        # 2. Phone app connected (sse_clients == 1) but no active workout session -> plays subtle error chime (no TTS)
        spoken.clear()
        chimes.clear()
        svc_v._last_error_chime_mono = 0.0
        svc_v.sse_clients = 1
        svc_v.context_active = False
        svc_v.wallboard_active = False
        em_no_sess = svc_v._emit_transcript("record this", latency_ms=190, from_oww=True)
        self.assertTrue(em_no_sess["emitted"])
        self.assertEqual(em_no_sess["ackText"], "Can't find session")
        self.assertEqual(spoken, [])
        self.assertEqual(chimes, ["error"])

        # 3. Active workout session -> does NOT interrupt with no-session alert (waits for phone ack)
        spoken.clear()
        chimes.clear()
        svc_v.context_active = True
        em_ok = svc_v._emit_transcript("225 for 8", latency_ms=180, from_oww=True)
        self.assertTrue(em_ok["emitted"])
        self.assertEqual(em_ok["ackText"], "")
        self.assertEqual(spoken, [])
        self.assertEqual(chimes, [])

        # 4. High-tier Atlas voice config validation (Kokoro blends + ElevenLabs + beamSize) & Audition API
        cfg_el = rv.RoomVoiceConfig.from_dict({
            "ttsVoice": "elevenlabs:pNInz6obpgDQGcFmaJgB",
            "modelSize": "medium.en",
            "beamSize": 3,
        })
        self.assertEqual(cfg_el.tts_voice, "elevenlabs:pNInz6obpgDQGcFmaJgB")
        self.assertEqual(cfg_el.model_size, "medium.en")
        self.assertEqual(cfg_el.beam_size, 3)

        cfg_blend = rv.RoomVoiceConfig.from_dict({"ttsVoice": "kokoro:onyx_fenrir_epic"})
        self.assertEqual(cfg_blend.tts_voice, "kokoro:onyx_fenrir_epic")

        # 5. Multi-wake-word ONNX resolution & hey armory regex/hot-swap (Atlas & 1-word Armory retired)
        self.assertEqual(rv.resolve_oww_model_name("hey armory"), "hey_armory_v0.1")
        self.assertEqual(rv.resolve_oww_model_name("armory"), "hey_armory_v0.1")
        self.assertEqual(rv.resolve_oww_model_name("hey jarvis"), "hey_jarvis_v0.1")
        self.assertEqual(rv.resolve_oww_model_name("hey atlas"), "hey_jarvis_v0.1")
        self.assertEqual(rv.strip_wake_word("Hey Armory, 225 for 8", "hey armory"), "225 for 8")
        self.assertEqual(rv.strip_wake_word("Hey Armoury, record this.", "hey armory"), "record this.")
        self.assertTrue(rv.matches_wake_word("Hey Armory, done", "hey armory"))
        svc_swap = rv.RoomVoiceService(
            config=rv.RoomVoiceConfig(wake_word="hey jarvis", wake_engine="openwakeword"),
            allow_hardware_audio=False,
        )
        self.assertEqual(svc_swap._oww_spotter.model_name, "hey_jarvis_v0.1")
        svc_swap.update_config({"wakeWord": "hey armory"})
        self.assertEqual(svc_swap._oww_spotter.model_name, "hey_armory_v0.1")

        tmp = Path(tempfile.mkdtemp(prefix="armory_cam_audition_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp)
            app = ac.create_app(svc)
            client = app.test_client()

            dash_html = client.get("/").get_data(as_text=True)
            self.assertIn("vxWakeWord", dash_html)
            wake_sel = dash_html.split('<select id="vxWakeWord">', 1)[1].split("</select>", 1)[0]
            self.assertIn('value="hey jarvis"', wake_sel)
            self.assertNotIn('value="hey armory"', wake_sel)
            self.assertNotIn('value="hey atlas"', wake_sel)
            self.assertNotIn('value="armory"', wake_sel)

            page = client.get("/voice-auditions")
            self.assertEqual(page.status_code, 200)
            html = page.get_data(as_text=True)
            self.assertIn("Atlas Voice Audition Booth", html)
            self.assertIn("/api/voice/auditions", html)

            aud = client.get("/api/voice/auditions").get_json()
            self.assertTrue(aud["ok"])
            slugs = {v["slug"] for v in aud["voices"]}
            self.assertIn("kokoro_am_onyx", slugs)
            self.assertIn("kokoro_onyx_fenrir_epic", slugs)

            # Cached WAV delivery via /api/voice/auditions/<slug>.wav
            aud_dir = tmp / "voice_auditions"
            aud_dir.mkdir(parents=True, exist_ok=True)
            (aud_dir / "kokoro_am_onyx.wav").write_bytes(b"RIFF" + b"\x00" * 1200)
            wav_res = client.get("/api/voice/auditions/kokoro_am_onyx.wav")
            self.assertEqual(wav_res.status_code, 200)
            self.assertEqual(wav_res.mimetype, "audio/wav")
            self.assertEqual(client.get("/api/voice/auditions/nonexistent.wav").status_code, 404)
        finally:
            svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_two_tier_silent_rescue_gate_cube_cache_and_7day_wallboard_rollover(self) -> None:
        """Verify Two-Tier Silent Rescue Gate, cached Cube health probes, and 7-day Wallboard midnight rollover."""
        import room_voice as rv
        import house_audio as ha

        # 1. Two-Tier Silent Rescue Gate: grey-zone score (0.29 < 0.45) rescues valid command w/o ducking,
        #    and silently drops music lyrics (0.31) w/o ducking or SSE emit!
        class _SeqSpotter:
            ready = True
            threshold = 0.45
            latest_score = 0.0

            def __init__(self, scores: list[float]) -> None:
                self._scores = list(scores)
                self._i = 0

            def reset(self) -> None:
                pass

            def push_samples(self, _pcm: np.ndarray, now_mono: float | None = None) -> tuple[bool, float]:
                sc = self._scores[self._i] if self._i < len(self._scores) else 0.0
                self._i += 1
                self.latest_score = sc
                return (sc >= self.threshold), sc

        ducks: list[str] = []
        transcripts = iter(["Hey Jarvis, done.", "the waves turn the minutes to hours"])
        svc = rv.RoomVoiceService(
            config=rv.RoomVoiceConfig(
                wake_word="hey jarvis",
                wake_engine="openwakeword",
                wake_threshold=0.45,
                rescue_threshold=0.10,
                end_silence_ms=390,
            ),
            asr_transcribe_fn=lambda _a, _p, _h: next(transcripts),
            allow_hardware_audio=False,
            wake_duck_callbacks={"begin": lambda: (ducks.append("duck"), {"ducked": True})[1]},
            wake_spotter=_SeqSpotter([0.29] + [0.02] * 80 + [0.31] + [0.02] * 80),
        )
        svc.sse_clients = 1
        svc.context_active = True

        frame = np.zeros(512, dtype=np.float32)
        t_mono = 100.0
        for _ in range(162):
            svc._ingest_pcm16_frame(frame, now_ms=int(t_mono * 1000), now_mono=t_mono)
            t_mono += 0.032

        self.assertEqual(ducks, [])  # ZERO Denon ducks in grey zone!
        self.assertEqual(svc._utt_queue.qsize(), 2)
        item1 = svc._utt_queue.get_nowait()
        self.assertEqual(len(item1), 4)
        self.assertTrue(item1[2])  # from_rescue=True
        e1 = svc._emit_transcript("Hey Jarvis, done.", 220, from_rescue=True, rescue_score=item1[3])
        self.assertTrue(e1["emitted"])
        self.assertEqual(len(svc._events), 1)
        self.assertIn("done", svc._events[-1]["transcript"].lower())

        item2 = svc._utt_queue.get_nowait()
        e2 = svc._emit_transcript("the waves turn the minutes to hours", 210, from_rescue=True, rescue_score=item2[3])
        self.assertFalse(e2["emitted"])
        self.assertTrue(e2.get("rescueDropped"))
        self.assertEqual(len(svc._events), 1)  # Still only 1 emitted event!
        self.assertEqual(len(svc.recent_transcripts), 1)  # Music lyric not logged!

        # 2. Cached Cube health avoids redundant HTTP probes within 15s and invalidates cleanly
        calls: list[str] = []
        cube = ha.FireTvCubeAudioClient(
            http_get=lambda u, _t: (calls.append(u), (200, b'{"ok":true,"v":1}'))[1],
            allow_network=False,
        )
        h1 = cube.cached_health("192.168.1.151", 8767, max_age_sec=15.0)
        h2 = cube.cached_health("192.168.1.151", 8767, max_age_sec=15.0)
        self.assertTrue(h1["ok"] and h2["ok"])
        self.assertEqual(len(calls), 1)
        cube.invalidate_health_cache()
        cube.cached_health("192.168.1.151", 8767, max_age_sec=15.0)
        self.assertEqual(len(calls), 2)

        # 3. WallboardRelay 7-day upcomingDays automatic midnight rollover + htmlVersion injection
        tmp = Path(tempfile.mkdtemp(prefix="armory_wb_7day_"))
        try:
            relay = ac.WallboardRelay(tmp)
            html_out = relay.get_html()
            ver = relay.get_html_version()
            self.assertIn(f'window.__WB_HTML_VER="{ver}"', html_out)

            # Save Wed Nov 25 completed state + Thu Nov 26 upcoming projection
            wed_ms = int(datetime(2026, 11, 25, 19, 45, 0).timestamp() * 1000)
            thu_ms = int(datetime(2026, 11, 26, 8, 10, 0).timestamp() * 1000)
            sun_ms = int(datetime(2026, 11, 29, 9, 0, 0).timestamp() * 1000)
            relay.saved_standby = relay._save_standby_schedule(
                "2026-11-25",
                "Wk 2 · Step 8/24",
                [],
                completed_items=[{"title": "Lower 1", "equipmentLabel": "Strength", "summary": "52m · 12 sets"}],
                next_up={"title": "Upper 1", "dateLabel": "Tomorrow"},
                is_rest_day=False,
                upcoming_days={
                    "2026-11-26": {
                        "weekLabel": "Wk 2 · Step 8/24",
                        "todayItems": [{"title": "Upper 1", "equipmentLabel": "Strength", "carried": False, "preview": "Bench (3)"}],
                        "isRestDay": False,
                        "nextUp": {"title": "Spin Z2", "dateLabel": "Tomorrow"},
                    },
                    "2026-11-29": {
                        "weekLabel": "Wk 2 · Step 10/24",
                        "todayItems": [],
                        "isRestDay": True,
                        "nextUp": {"title": "Lower 2", "dateLabel": "Tomorrow"},
                    },
                },
            )
            st_wed = relay.standby_state_dict(wed_ms)
            self.assertEqual(st_wed["htmlVersion"], ver)
            self.assertTrue(st_wed["standby"]["scheduleSynced"])
            self.assertEqual(len(st_wed["standby"]["completedItems"]), 1)

            st_thu = relay.standby_state_dict(thu_ms)
            self.assertTrue(st_thu["standby"]["scheduleSynced"])
            self.assertEqual(st_thu["standby"]["ymd"], "2026-11-26")
            self.assertEqual(st_thu["standby"]["todayItems"][0]["title"], "Upper 1")
            self.assertFalse(st_thu["standby"]["isRestDay"])

            st_sun = relay.standby_state_dict(sun_ms)
            self.assertTrue(st_sun["standby"]["scheduleSynced"])
            self.assertTrue(st_sun["standby"]["isRestDay"])
            self.assertEqual(st_sun["standby"]["todayItems"], [])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_matter_lights_lead_sec_and_audio_show_fx_cues(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_matter_lights_"))
        try:
            hits: list[tuple[float, str]] = []
            sim_now = [0.0]

            def fake_sleep(sec: float) -> None:
                sim_now[0] += max(0.0, float(sec))

            def fake_get(url: str, _to: float) -> tuple[int, bytes]:
                hits.append((round(sim_now[0], 2), url))
                if "formMainZone_MainZoneXmlStatus.xml" in url:
                    return 200, b"<item><Power><value>ON</value></Power><MasterVolume><value>-30.0</value></MasterVolume></item>"
                return 200, b"ok"

            ham = ha.HouseAudioManager(
                root_dir=tmp,
                config=ha.HouseAudioConfig(denon_enabled=True, denon_host="192.168.1.15", cube_enabled=True, cube_host="192.168.1.151"),
                allow_network=False,
                denon_http_get=fake_get,
                cube_http_post=lambda _u, _b, _h, _t: (200, b"ok"),
                sleep_fn=fake_sleep,
            )
            svc = ac.ArmoryCamService(root_dir=tmp)
            svc.shows = sd.ShowDirector(
                root_dir=tmp,
                house_audio=ham,
                allow_network=False,
                http_get=fake_get,
                sleep_fn=fake_sleep,
            )
            app = ac.create_app(svc)
            client = app.test_client()

            # 1. Save Matter Bridge lights ON/OFF URLs + lightsLeadSec via API and verify dashboard input
            r_fx = client.post(
                "/api/shows/fx-hooks",
                json={
                    "lightsOnUrl": "http://127.0.0.1:8787/api/armory-lights?on=1",
                    "lightsOffUrl": "http://127.0.0.1:8787/api/armory-lights?on=0",
                    "lightsLeadSec": 1.2,
                },
            )
            self.assertEqual(r_fx.status_code, 200)
            self.assertAlmostEqual(r_fx.get_json()["fxHooks"]["lightsLeadSec"], 1.2)
            self.assertIn("fxLightsLeadSec", client.get("/").get_data(as_text=True))

            # 2. PR drop (lightsOut=True, no fxCues) kills lights at start and auto-restores ON at end
            hits.clear()
            sim_now[0] = 0.0
            svc.shows.update_show("pr", {"lightsOut": True, "lightsFlashCount": 0, "songDurationSec": 3.0}, rebuild=True)
            res_pr = svc.shows.fire_show("pr", async_run=False)
            self.assertTrue(res_pr["ok"])
            light_hits = [(t, u) for t, u in hits if "armory-lights" in u]
            self.assertEqual(len(light_hits), 2)
            self.assertTrue(light_hits[0][1].endswith("on=0"))
            self.assertTrue(light_hits[1][1].endswith("on=1"))

            # 3. Audio walk-in with timed lights_on fxCue fires lights_on early by lightsLeadSec (no duplicate end ON)
            hits.clear()
            sim_now[0] = 0.0
            svc.shows.update_show(
                "matt_walkin",
                {
                    "lightsOut": True,
                    "lightsFlashCount": 0,
                    "songDurationSec": 3.0,
                    "fxCues": [{"id": "fx_drop_on", "target": "intro", "atSec": 3.0, "type": "lights_on", "zone": "all"}],
                },
                rebuild=True,
            )
            res_wk = svc.shows.fire_show("matt_walkin", async_run=False)
            self.assertTrue(res_wk["ok"])
            wk_lights = [(t, u) for t, u in hits if "armory-lights" in u]
            self.assertEqual(len(wk_lights), 2)
            self.assertTrue(wk_lights[0][1].endswith("on=0"))
            self.assertTrue(wk_lights[1][1].endswith("on=1"))
            # With lightsLeadSec=1.2, cue at 3.0s should fire around ~1.8s (well before full preview ends)
            self.assertLess(wk_lights[1][0], 2.6)

            # 4. Syncopated/dark-room flashes: endOn=False returns to OFF and auto-restores ON at show end;
            #    lightFlash=False skips relay while keeping screenFlash for TV syncopation
            svc.shows.update_fx_hooks({"lightsLeadSec": 0.0})
            hits.clear()
            sim_now[0] = 0.0
            svc.shows.update_show(
                "pr",
                {
                    "lightsOut": True,
                    "lightsFlashCount": 0,
                    "songDurationSec": 3.5,
                    "fxCues": [
                        {"id": "tv_only", "target": "intro", "atSec": 0.6, "type": "flash", "count": 1, "durationSec": 0.2, "lightFlash": False, "screenFlash": True},
                        {"id": "bolt_1", "target": "intro", "atSec": 1.0, "type": "flash", "count": 2, "durationSec": 0.2, "offSec": 0.25, "endOn": False, "lightFlash": True, "screenFlash": True},
                    ],
                },
                rebuild=True,
            )
            res_sync = svc.shows.fire_show("pr", async_run=False)
            self.assertTrue(res_sync["ok"])
            sync_lights = [u for _, u in hits if "armory-lights" in u]
            # Expected sequence: initial OFF, flash1 ON/OFF, flash2 ON/OFF, end-of-show safety restore ON
            self.assertEqual(
                [u.endswith("on=1") for u in sync_lights],
                [False, True, False, True, False, True],
            )

            svc.stop_background()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_welcome_armory_spec_mdns_ipv4_cache_and_storm_duck(self) -> None:
        from unittest import mock

        tmp = Path(tempfile.mkdtemp(prefix="armory_welcome_test_"))
        try:
            d = sd.ShowDirector(root_dir=tmp, allow_network=False)
            spec = d.get_show("welcome_armory")
            self.assertIsNotNone(spec)
            assert spec is not None
            self.assertEqual(spec.denon_vol, 70)
            self.assertEqual(spec.announcer_voice, "elevenlabs:nPczCjzI2devNBz1zQrb")
            self.assertTrue(spec.lights_out)
            self.assertTrue(spec.trigger_fog)
            self.assertTrue(spec.add_thunder)
            self.assertEqual(spec.theater_scene, "thunder")
            self.assertAlmostEqual(spec.dj_drop_sec, 8.0)
            self.assertTrue(spec.three_screen_video)
            # Lightning bolts render directly in 1080p video so screenFlash must not cover them with white overlay
            bolts = [c for c in spec.fx_cues if str(c.get("id", "")).startswith("wa_bolt")]
            self.assertEqual(len(bolts), 3)
            self.assertTrue(all(c.get("lightFlash") is True and c.get("screenFlash") is False for c in bolts))

            # Stage HTML must NEVER use mix-blend-mode (breaks Fire TV Cube Chromium hardware <video> overlay)
            # and must emit `playing` ack so overhead lights lock to real HDMI playback start
            self.assertNotIn("mix-blend-mode", ac.STAGE_PAGE_HTML)
            self.assertNotIn("mix-blend-mode", ac.WALLBOARD_STAGE_OVERLAY_SNIPPET)
            self.assertIn("postAck('playing'", ac.STAGE_PAGE_HTML)

            # Active show suppresses self-triggered wake-word Denon ducking & "App not connected" while keeping "stop"
            duck_calls: list[str] = []
            spoken_show: list[str] = []
            stopped_show: list[bool] = []
            v_show = rv.RoomVoiceService(
                config=rv.RoomVoiceConfig(wake_word="hey armory", wake_engine="openwakeword", speaker_readback=True),
                speak_fn=lambda txt: (spoken_show.append(txt), True)[1],
                wake_duck_callbacks={"begin": lambda: (duck_calls.append("begin"), {"ducked": True})[1]},
                local_command_handler=lambda txt: (
                    (stopped_show.append(True), {"handled": True, "action": "stop", "speech": "Show stopped"})[1]
                    if "stop" in txt.lower() else None
                ),
                show_active_fn=lambda: True,
                allow_hardware_audio=False,
            )
            v_show._on_oww_wake_detected(0.96)
            self.assertEqual(duck_calls, [])
            sup = v_show._emit_transcript("Hey Armory, Welcome to the Armory", latency_ms=120, from_oww=True)
            self.assertFalse(sup["emitted"])
            self.assertTrue(sup.get("suppressedDuringShow"))
            self.assertEqual(spoken_show, [])
            stp = v_show._emit_transcript("Hey Armory, stop", latency_ms=120, from_oww=True)
            self.assertTrue(stp["emitted"])
            self.assertTrue(stp.get("localHandled"))
            self.assertEqual(stopped_show, [True])

            # Stale SSE transcript (>12s old) must NEVER replay when a phone reconnects after screen lock
            v_sse = rv.RoomVoiceService(config=rv.RoomVoiceConfig(wake_word="hey armory"), allow_hardware_audio=False)
            now_ms = int(time.time() * 1000)
            v_sse.event_seq = 102
            v_sse._events.append({"type": "transcript", "id": 101, "tsMs": now_ms - 90_000, "transcript": "Hey Armory, record this"})
            v_sse._events.append({"type": "transcript", "id": 102, "tsMs": now_ms - 1_500, "transcript": "Hey Armory, check"})
            gen = v_sse.subscribe_sse(after_id=100, max_replay_age_ms=12_000)
            f0 = json.loads(next(gen).decode("utf-8").split("data: ", 1)[1])
            f1 = json.loads(next(gen).decode("utf-8").split("data: ", 1)[1])
            gen.close()
            self.assertEqual(f0["type"], "status")
            self.assertEqual(f1["type"], "transcript")
            self.assertEqual(f1["id"], 102)
            self.assertIn("check", f1["transcript"])

            # 1. .local mDNS resolver caches IPv4 and preserves Host header
            fake_info = [(2, 1, 6, "", ("192.168.1.21", 80))]
            with mock.patch("socket.getaddrinfo", return_value=fake_info) as m_ga:
                u1, h1 = d._resolve_local_url_ipv4("http://smart-fogger.local/api/scene?mode=thunder&ms=25000&fog_ms=5500")
                u2, h2 = d._resolve_local_url_ipv4("http://smart-fogger.local/api/stop")
                self.assertEqual(m_ga.call_count, 1)
                self.assertTrue(u1.startswith("http://192.168.1.21/api/scene?mode=thunder"))
                self.assertEqual(h1.get("Host"), "smart-fogger.local")
                self.assertEqual(h1.get("Connection"), "close")
                self.assertEqual(u2, "http://192.168.1.21/api/stop")
                self.assertEqual(h2.get("Host"), "smart-fogger.local")

            # 2. Storm DJ seamless mix keeps thunder loud before voice, ducks -14 dB under voice, full at drop
            sr = sd.STAGE_VIDEO_SR
            ent_pcm = np.full((int(12.0 * sr), 2), 0.5, dtype=np.float32)
            fake_voice_44k = np.full((int(2.0 * sd.SHOW_SR), 2), 0.05, dtype=np.float32)
            with mock.patch.object(d, "_get_announcer_stem", return_value=fake_voice_44k):
                mixed, drop_s = d._mix_dj_seamless_audio(spec, ent_pcm, sr=sr)
            self.assertAlmostEqual(drop_s, 8.0, places=2)
            # t=1.0..2.0s (lightning storm, before voice): full storm loudness (~0.5, un-ducked)
            storm_rms = float(np.sqrt(np.mean(mixed[int(1.0 * sr):int(2.0 * sr)] ** 2)))
            # t=6.2..7.2s (during voice, ducked -14 dB to 0.20 * 0.5 = 0.10 + 0.05 voice)
            voice_rms = float(np.sqrt(np.mean(mixed[int(6.2 * sr):int(7.2 * sr)] ** 2)))
            # t=9.0..10.0s (post-drop Simply the Best): full loudness
            drop_rms = float(np.sqrt(np.mean(mixed[int(9.0 * sr):int(10.0 * sr)] ** 2)))
            self.assertGreater(storm_rms, 0.42)
            self.assertLess(voice_rms, 0.25)
            self.assertGreater(drop_rms, 0.42)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_split_second_nonblocking_fx_and_stage_preload(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_fast_fx_"))
        try:
            d = sd.ShowDirector(root_dir=tmp, allow_network=False)
            d.fx_hooks.theater_host = "offline-fx-test.local"
            d.fx_hooks.lights_off_url = "http://127.0.0.1:8787/api/armory-lights?on=0"

            # 1. Negative mDNS cache skips repeat getaddrinfo stalls for 30s
            with mock.patch("socket.getaddrinfo", side_effect=OSError("no mdns")) as m_ga:
                u1, _ = d._resolve_local_url_ipv4("http://offline-fx-test.local/api/scene")
                u2, _ = d._resolve_local_url_ipv4("http://offline-fx-test.local/api/stop")
                self.assertEqual(m_ga.call_count, 1)
                self.assertEqual(u1, "http://offline-fx-test.local/api/scene")
                self.assertEqual(u2, "http://offline-fx-test.local/api/stop")

            # 2. Async FX hook never blocks show thread in live mode
            t0 = time.monotonic()
            with mock.patch.object(d, "_fire_http_hook", side_effect=lambda u: time.sleep(0.5) or {"ok": False}):
                res_async = d._fire_http_hook_async("http://offline-fx-test.local/api/scene")
                self.assertTrue(res_async.get("ok"))
                self.assertTrue(res_async.get("async"))
            self.assertLess(time.monotonic() - t0, 0.15)

            # 3. Stage page preloads query videoUrl immediately and acks ready on loadeddata
            self.assertIn("initVideoUrl", ac.STAGE_PAGE_HTML)
            self.assertIn("vid.onloadeddata = function(){ try { vid.currentTime = 0; } catch(e){} clearTimeout(fallbackT); sendReady(); };", ac.STAGE_PAGE_HTML)
            self.assertIn("vid.onloadeddata = function(){ try { vid.currentTime = 0; } catch(e){} clearTimeout(fallbackT); sendReady(); };", ac.WALLBOARD_STAGE_OVERLAY_SNIPPET)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_rolling_led_banding_detection_and_deflicker_filter(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_led_deflicker_"))
        try:
            ff = shutil.which("ffmpeg") or r"C:\Users\davef\Tools\ffmpeg\bin\ffmpeg.exe"
            self.assertTrue(Path(ff).exists(), f"ffmpeg not found at {ff}")
            w, h, fps, n_frames = 320, 180, 25.0, 100

            def write_synth_mp4(path: Path, band_amp: float, with_audio: bool = False) -> None:
                cmd = [
                    ff, "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}", "-r", "25", "-i", "pipe:0",
                    *(["-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=4", "-c:a", "aac", "-b:a", "96k", "-shortest"] if with_audio else []),
                    "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18", "-pix_fmt", "yuv420p", str(path),
                ]
                proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
                assert proc.stdin is not None
                yy = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
                xx = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :]
                base = (85.0 + 45.0 * xx + 25.0 * np.sin(2.0 * np.pi * yy)).astype(np.float32)
                for t in range(n_frames):
                    frame_y = base.copy()
                    # Add a moving "lifter" vertical bar on the left 18% to prove zero false trigger
                    cx = int(40 + 18 * np.sin(2.0 * np.pi * t / 40.0))
                    frame_y[30:160, cx:cx + 28] = 175.0
                    if band_amp > 0.0:
                        # 5.00 Hz rolling wave with 3 cycles per frame height
                        wave = band_amp * np.sin(2.0 * np.pi * (3.0 * yy - 5.0 * (t / fps)))
                        frame_y = frame_y + wave
                    u8 = np.clip(frame_y, 0.0, 255.0).astype(np.uint8)
                    bgr = np.repeat(u8[:, :, None], 3, axis=2)
                    proc.stdin.write(bgr.tobytes())
                proc.stdin.close()
                if proc.stderr is not None:
                    proc.stderr.read()
                    proc.stderr.close()
                rc = proc.wait(timeout=30)
                self.assertEqual(rc, 0)

            # 1. Clean 25 fps clip with moving subject must skip filtering (0 re-encode cost)
            clean_mp4 = tmp / "clean.mp4"
            write_synth_mp4(clean_mp4, band_amp=0.0)
            clean_mtime = clean_mp4.stat().st_mtime_ns
            res_clean = ac.deflicker_rolling_led_mp4(clean_mp4, ff)
            self.assertFalse(res_clean["filtered"])
            self.assertLess(res_clean["before"]["amp5Med"], 0.2)
            self.assertEqual(clean_mp4.stat().st_mtime_ns, clean_mtime)

            # 2. Banded 25 fps clip (±6 luma @ 5.00 Hz, 3 cyc/H) with audio triggers filter, drops >= 75%, and preserves audio
            banded_mp4 = tmp / "banded.mp4"
            write_synth_mp4(banded_mp4, band_amp=6.0, with_audio=True)
            before = ac.measure_rolling_led_banding(banded_mp4)
            self.assertGreater(before["amp5Med"], 4.0)
            self.assertGreater(before["ledP2p"], 9.0)

            res_band = ac.deflicker_rolling_led_mp4(banded_mp4, ff)
            self.assertTrue(res_band["filtered"], f"Expected filter to run: {res_band}")
            self.assertEqual(res_band["kFrames"], 5)
            self.assertEqual(res_band["framesWritten"], n_frames)

            after = ac.measure_rolling_led_banding(banded_mp4)
            self.assertLess(after["amp5Med"], before["amp5Med"] * 0.25)
            self.assertLess(after["ledP2p"], before["ledP2p"] * 0.25)

            ffprobe = shutil.which("ffprobe") or str(Path(ff).with_name("ffprobe.exe"))
            if Path(ffprobe).exists():
                aud_res = subprocess.run(
                    [ffprobe, "-v", "error", "-select_streams", "a", "-show_entries", "stream=codec_name", "-of", "csv=p=0", str(banded_mp4)],
                    capture_output=True, text=True, timeout=8,
                )
                self.assertEqual(len([ln for ln in aud_res.stdout.splitlines() if ln.strip()]), 1)

            cap = cv2.VideoCapture(str(banded_mp4))
            try:
                self.assertEqual(int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), w)
                self.assertEqual(int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)), h)
                self.assertEqual(int(cap.get(cv2.CAP_PROP_FRAME_COUNT)), n_frames)
            finally:
                cap.release()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_wake_038_single_follow_up_and_optiplex_hosted_camera_voice(self) -> None:
        from unittest import mock

        # 1. RoomVoiceConfig default wake_threshold restored to 0.38
        self.assertAlmostEqual(rv.RoomVoiceConfig().wake_threshold, 0.38, places=2)
        self.assertAlmostEqual(rv.RoomVoiceConfig.from_dict({}).wake_threshold, 0.38, places=2)
        self.assertIn("Clip saved", rv.PREWARM_TTS_PHRASES)
        self.assertTrue(rv.is_record_arm_ack("Recording"))

        # 2. Armed follow-up window closes on the first completed utterance so room chatter doesn't fire 3-4 commands
        class _FakeWakeOnce:
            ready = True
            threshold = 0.38
            latest_score = 0.0

            def reset(self) -> None:
                pass

            def push_samples(self, _pcm: np.ndarray, now_mono: float | None = None) -> tuple[bool, float]:
                self.latest_score = 0.50
                return True, 0.50

        v_once = rv.RoomVoiceService(
            config=rv.RoomVoiceConfig(wake_word="hey armory", wake_engine="openwakeword", wake_threshold=0.38),
            allow_hardware_audio=False,
            wake_spotter=_FakeWakeOnce(),
        )
        v_once._ingest_pcm16_frame(np.zeros(512, dtype=np.float32), now_ms=100_000, now_mono=100.0)
        self.assertGreater(v_once.armed_until_ms, 100_000)
        # First follow-up utterance completes -> enqueues once and immediately clears armed_until_ms
        with mock.patch.object(
            v_once._detector,
            "push_samples",
            side_effect=[[np.ones(512, dtype=np.float32)], [np.ones(512, dtype=np.float32) * 2]],
        ):
            v_once._ingest_pcm16_frame(np.zeros(512, dtype=np.float32), now_ms=100_500, now_mono=100.5)
        self.assertEqual(v_once.armed_until_ms, 0)
        self.assertEqual(v_once._utt_queue.qsize(), 1)

        # 3. OptiPlex-hosted camera voice parsing + fallback arm/stop/clip when phone workout isn't connected
        self.assertEqual(ac.parse_camera_voice_command("Hey Armory, record this", "hey armory"), {"action": "arm", "guest": False, "camera": None})
        self.assertEqual(ac.parse_camera_voice_command("Hey Armory, stop recording", "hey armory"), {"action": "stop", "camera": None})
        self.assertEqual(ac.parse_camera_voice_command("Hey Armory, record smith", "hey armory"), {"action": "arm", "guest": False, "camera": "Smith Cam"})

        tmp = Path(tempfile.mkdtemp(prefix="armory_optiplex_cam_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp)
            # Phone workout offline -> OptiPlex arms idempotently with silent chime cue + ackText
            r1 = svc._handle_local_voice_command("Hey Armory, record this")
            self.assertIsNotNone(r1)
            assert r1 is not None
            self.assertEqual(r1["cue"], "record_chime")
            self.assertEqual(r1["speech"], "")
            self.assertEqual(r1["ackText"], "🎥 Recording…")
            self.assertIsNotNone(svc.active_server_armed_clip())
            t0 = svc.active_server_armed_clip()["armedAtMs"]
            # Repeating "record this" keeps the original start timestamp (idempotent)
            r2 = svc._handle_local_voice_command("Hey Armory, record this")
            self.assertIsNotNone(r2)
            self.assertEqual(svc.active_server_armed_clip()["armedAtMs"], t0)
            # Saying "done" while OptiPlex-armed cuts locally and speaks "Clip saved"
            with mock.patch.object(
                svc,
                "cut_clips_multi",
                return_value=[{"ok": True, "fileName": "Gym_Clip_1.mp4", "lanUrl": "/clips/2026-11-26/Gym_Clip_1.mp4"}],
            ) as m_cut:
                r3 = svc._handle_local_voice_command("Hey Armory, done")
            self.assertIsNotNone(r3)
            assert r3 is not None
            self.assertTrue(r3["ok"])
            self.assertEqual(r3["speech"], "Clip saved")
            self.assertEqual(m_cut.call_count, 1)
            self.assertIsNone(svc.active_server_armed_clip())

            # When an active phone workout session is live on SSE, OptiPlex STILL executes camera recording & stop
            # immediately (zero wait on the Pixel), pushes fire-and-forget SSE, plays chime once & dedups phone echo acks!
            spoken_live: list[str] = []
            chime_live: list[str] = []
            svc.voice._speak_fn = lambda txt: (spoken_live.append(txt), True)[1]
            svc.voice._chime_fn = lambda kind: (chime_live.append(kind), True)[1]
            svc.voice.sse_clients = 1
            svc.voice.context_active = True
            svc.voice.cfg.speaker_readback = True
            r_live = svc.voice._emit_transcript("Hey Armory, record this", latency_ms=110, from_oww=True)
            self.assertTrue(r_live.get("localHandled"))
            self.assertEqual(r_live["ackText"], "🎥 Recording…")
            self.assertIsNotNone(svc.active_server_armed_clip())
            self.assertEqual(svc.voice._events[-1]["transcript"], "Armory, record this")
            self.assertEqual(chime_live, ["record"])
            self.assertEqual(spoken_live, [])

            # Phone later acks "Recording" -> suppressed via play_record_chime cooldown without double-chiming or speaking
            svc.voice.handle_ack(armed=False, kind="info", text="🎥 Recording", speech="Recording")
            self.assertEqual(chime_live, ["record"])
            self.assertEqual(spoken_live, [])

            # "stop recording" cuts immediately on OptiPlex even while phone workout is active
            with mock.patch.object(
                svc,
                "cut_clips_multi",
                return_value=[{"ok": True, "fileName": "Gym_Clip_2.mp4", "lanUrl": "/clips/2026-11-26/Gym_Clip_2.mp4"}],
            ) as m_cut_stop:
                r_stop = svc.voice._emit_transcript("Hey Armory, stop recording", latency_ms=105, from_oww=True)
            self.assertTrue(r_stop.get("localHandled"))
            self.assertEqual(m_cut_stop.call_count, 1)
            self.assertIsNone(svc.active_server_armed_clip())
            self.assertEqual(spoken_live, ["Clip saved"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_line_in_aec_processor_zero_miss_vad_dedup_and_show_audit(self) -> None:
        from server.armory_cam.aec_linein import LineInAecProcessor

        # 1. Auto-bypass on silent Line In
        aec = LineInAecProcessor(enabled=True)
        quiet_ref = np.zeros(512, dtype=np.float32)
        mic_sig = (0.05 * np.sin(2.0 * np.pi * 440.0 * np.arange(512) / 16000.0)).astype(np.float32)
        for _ in range(10):
            aec.push_ref_samples(quiet_ref)
            lin, cln, act = aec.process_mic_frame(mic_sig)
        self.assertFalse(act)
        np.testing.assert_allclose(lin, mic_sig, atol=1e-6)
        np.testing.assert_allclose(cln, mic_sig, atol=1e-6)

        # 2. Active echo cancellation on synthetic multi-tap room echo (lag = 1840 samp = 115 ms)
        rng = np.random.default_rng(42)
        n_total = 16000 * 6
        ref = rng.standard_normal(n_total).astype(np.float32) * 0.08
        # Multi-tap room impulse response starting at 1840 samples (115 ms)
        mic = np.zeros(n_total, dtype=np.float32)
        for delay, gain in ((1840, 0.55), (1920, -0.28), (2100, 0.16), (2450, 0.09)):
            mic[delay:] += gain * ref[:-delay]
        aec2 = LineInAecProcessor(enabled=True)
        lin_all = np.zeros(n_total, dtype=np.float32)
        cln_all = np.zeros(n_total, dtype=np.float32)
        active_cnt = 0
        for i in range(0, n_total - 512, 512):
            aec2.push_ref_samples(ref[i : i + 512])
            lo, co, act = aec2.process_mic_frame(mic[i : i + 512])
            lin_all[i : i + 512] = lo
            cln_all[i : i + 512] = co
            if act:
                active_cnt += 1
        self.assertGreater(active_cnt, 100)
        st = aec2.status_dict()
        self.assertTrue(st["active"])
        self.assertTrue(st["locked"])
        self.assertAlmostEqual(st["lagMs"], 115.0, delta=4.0)
        # Measure steady ERLE over last 2 seconds
        sl = slice(16000 * 4, 16000 * 5 + 8000)
        lin_erle = 10.0 * np.log10((np.mean(mic[sl] ** 2) + 1e-12) / (np.mean(lin_all[sl] ** 2) + 1e-12))
        cln_erle = 10.0 * np.log10((np.mean(mic[sl] ** 2) + 1e-12) / (np.mean(cln_all[sl] ** 2) + 1e-12))
        self.assertGreater(lin_erle, 12.0)
        self.assertGreater(cln_erle, 14.0)

        # 3. RoomVoiceService Zero-Miss AEC-VAD Safety Net + 3.0s Dedup Guard + status_dict()['aec']
        class _DummySpotter:
            ready = True
            threshold = 0.38
            latest_score = 0.0
            def push_samples(self, _x, now_mono=0.0):
                return False, 0.0
            def reset(self):
                pass

        class _FakeAec:
            enabled = True
            def process_mic_frame(self, pcm16):
                return pcm16, pcm16, True
            def status_dict(self):
                return {"enabled": True, "streamOpen": True, "active": True, "erleDb": 16.5, "lagMs": 118.0}
            def reset(self):
                pass

        rv_cfg = rv.RoomVoiceConfig(
            enabled=True,
            wake_engine="openwakeword",
            wake_word="hey armory",
            wake_threshold=0.38,
            rescue_threshold=0.10,
            speaker_readback=False,
        )
        v_aec = rv.RoomVoiceService(
            config=rv_cfg,
            allow_hardware_audio=False,
            wake_spotter=_DummySpotter(),
            aec_processor=_FakeAec(),
        )
        self.assertEqual(v_aec.status_dict()["aec"]["erleDb"], 16.5)
        fake_utt = np.ones(1600, dtype=np.float32) * 0.1
        with mock.patch.object(v_aec._aec_vad_detector, "push_samples", return_value=[fake_utt]):
            v_aec._ingest_pcm16_frame(np.zeros(512, dtype=np.float32), now_ms=50_000, now_mono=50.0)
        self.assertEqual(v_aec._utt_queue.qsize(), 1)
        q_item = v_aec._utt_queue.get_nowait()
        self.assertEqual(len(q_item), 4)
        self.assertFalse(q_item[1])  # from_oww = False
        self.assertTrue(q_item[2])   # from_rescue = True (zero Denon duck)

        # 3.0s deduplication guard blocks back-to-back duplicate Tier-1/Tier-2 command
        v_aec.sse_clients = 1
        v_aec.context_active = True
        e1 = v_aec._emit_transcript("Hey Armory, done", latency_ms=120, from_oww=True)
        e2 = v_aec._emit_transcript("Hey Armory, done", latency_ms=140, from_rescue=True, rescue_score=0.99)
        self.assertTrue(e1["emitted"])
        self.assertFalse(e2["emitted"])
        self.assertTrue(e2.get("dedupDropped"))

        # 4. Show-fire HTTP audit logging records source, remoteAddr, and User-Agent
        tmp = Path(tempfile.mkdtemp(prefix="armory_show_audit_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp)
            app = ac.create_app(svc)
            client = app.test_client()
            with mock.patch.object(svc.shows, "_run_show_sequence", return_value={"ok": True}):
                resp = client.post(
                    "/api/shows/pr/fire",
                    json={},
                    headers={"User-Agent": "AuditTestUA/1.0"},
                )
            self.assertEqual(resp.status_code, 200)
            st_shows = svc.shows.status_dict()
            trig = st_shows.get("lastTrigger") or {}
            self.assertEqual(trig.get("showId"), "pr")
            self.assertEqual(trig.get("source"), "http")
            self.assertIn("AuditTestUA/1.0", trig.get("caller", ""))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_room_audio_sync_offset_and_ref_archiver(self) -> None:
        from room_audio import RoomAudioRecorder

        tmp = Path(tempfile.mkdtemp(prefix="armory_sync_ref_test_"))
        try:
            # 1. Default -920 ms audioSyncOffsetMs persists & can be reverted to 0 via config API
            svc = ac.ArmoryCamService(root_dir=tmp)
            self.assertEqual(svc.audio_sync_offset_ms, -920)
            self.assertEqual(svc.room_audio.sync_offset_ms, -920)
            app = ac.create_app(svc)
            client = app.test_client()
            self.assertEqual(client.get("/api/config").get_json()["audioSyncOffsetMs"], -920)
            res = client.post("/api/config", json={"audioSyncOffsetMs": 0})
            self.assertEqual(res.status_code, 200)
            self.assertEqual(client.get("/api/config").get_json()["audioSyncOffsetMs"], 0)
            self.assertEqual(svc.audio_sync_offset_ms, 0)
            self.assertEqual(svc.room_audio.sync_offset_ms, 0)
            svc_reload = ac.ArmoryCamService(root_dir=tmp)
            self.assertEqual(svc_reload.audio_sync_offset_ms, 0)

            # 2. push_ref_pcm is strictly music-gated: silence writes nothing, music writes ref_*.m4a
            rec = RoomAudioRecorder(tmp, ffmpeg_bin=svc.ffmpeg, segment_sec=5.0, sync_offset_ms=-570)
            t0 = 1_795_700_000.0
            silent = np.zeros(16_000, dtype=np.float32)
            rec.push_ref_pcm(silent, 16_000, wall_end_s=t0 + 1.0)
            rec.flush_now(blocking=True)
            self.assertEqual(list((tmp / "audio_tapes").rglob("ref_*.m4a")), [])

            tone = (0.08 * np.sin(2.0 * np.pi * 440.0 * np.arange(16_000, dtype=np.float32) / 16_000.0)).astype(np.float32)
            rec.push_ref_pcm(tone, 16_000, wall_end_s=t0 + 2.0)
            rec.push_ref_pcm(tone, 16_000, wall_end_s=t0 + 3.0)
            rec.flush_now(blocking=True)
            ref_files = list((tmp / "audio_tapes").rglob("ref_*.m4a"))
            self.assertGreaterEqual(len(ref_files), 1)

            # 3. 14-day retention prune deletes expired ref_*.m4a alongside aud_*.m4a
            rec.prune(now_s=t0 + 16 * 86_400, retention_days=14)
            self.assertEqual(list((tmp / "audio_tapes").rglob("ref_*.m4a")), [])

            # 4. extract_window_m4a shifts request window by sync_offset_ms when apply_sync_offset=True
            seen_windows: list[tuple[int, int]] = []
            orig_find = rec._find_disk_segments

            def _spy_find(s_ms: int, e_ms: int):
                seen_windows.append((s_ms, e_ms))
                return orig_find(s_ms, e_ms)

            rec._find_disk_segments = _spy_find  # type: ignore[method-assign]
            rec.extract_window_m4a(1_795_700_000_000, 1_795_700_010_000, tmp / "x1.m4a", apply_sync_offset=True)
            rec.extract_window_m4a(1_795_700_000_000, 1_795_700_010_000, tmp / "x2.m4a", apply_sync_offset=False)
            # Negative sync_offset_ms (-570) shifts audio EARLIER by seeking +570 ms forward in the tape
            self.assertEqual(seen_windows[0], (1_795_700_000_000 + 570, 1_795_700_010_000 + 570))
            self.assertEqual(seen_windows[1], (1_795_700_000_000, 1_795_700_010_000))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_voice_event_telemetry_and_aec_tuning_config(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_voice_evlog_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp)
            app = ac.create_app(svc)
            client = app.test_client()

            # Persist AEC tuning parameters & verify live processor propagation
            r_cfg = client.post(
                "/api/voice/config",
                json={"aecResOverSub": 1.15, "aecResGMin": 0.16, "aecVadThreshold": 0.38},
            )
            self.assertEqual(r_cfg.status_code, 200)
            cfg_out = r_cfg.get_json()["config"]
            self.assertAlmostEqual(cfg_out["aecResOverSub"], 1.15, places=2)
            self.assertAlmostEqual(cfg_out["aecResGMin"], 0.16, places=2)
            self.assertAlmostEqual(cfg_out["aecVadThreshold"], 0.38, places=2)
            self.assertAlmostEqual(svc.voice._aec._res_over_sub, 1.15, places=2)
            self.assertAlmostEqual(svc.voice._aec._res_g_min, 0.16, places=2)
            self.assertAlmostEqual(svc.voice._aec_vad_detector.vad_threshold, 0.38, places=2)

            # Exercise context, wake_tier1, utterance (emitted + rescueDropped + dedupDropped), and ack
            svc.voice.set_context(active=True, wake_word="hey armory", readback=False)
            svc.voice._on_oww_wake_detected(0.74)
            svc.voice.sse_clients = 1
            e1 = svc.voice._emit_transcript("Hey Armory, 225 for 8", latency_ms=110, from_oww=True)
            e_dup = svc.voice._emit_transcript("Hey Armory, 225 for 8", latency_ms=120, from_rescue=True, rescue_score=0.99)
            e_drop = svc.voice._emit_transcript("random lyric", latency_ms=90, from_rescue=True, rescue_score=0.14)
            svc.voice.handle_ack(armed=False, text="225 x 8", speech="225 for 8, check", kind="ok")
            self.assertTrue(e1["emitted"])
            self.assertTrue(e_dup.get("dedupDropped"))
            self.assertTrue(e_drop.get("rescueDropped"))

            log_path = tmp / "logs" / "voice_events.jsonl"
            self.assertTrue(log_path.is_file())
            rows = [json.loads(l) for l in log_path.read_text(encoding="utf-8").splitlines() if l.strip()]
            kinds = [r["kind"] for r in rows]
            self.assertIn("context", kinds)
            self.assertIn("wake_tier1", kinds)
            self.assertIn("utterance", kinds)
            self.assertIn("ack", kinds)
            utt_rows = [r for r in rows if r["kind"] == "utterance"]
            self.assertTrue(any(r.get("emitted") and r.get("tier") == "tier1_oww" for r in utt_rows))
            self.assertTrue(any(r.get("dedupDropped") for r in utt_rows))
            self.assertTrue(any(r.get("rescueDropped") for r in utt_rows))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_nightly_voice_audit_detection_matching_and_rollback(self) -> None:
        import nightly_voice_audit as nva

        tmp = Path(tempfile.mkdtemp(prefix="armory_nightly_audit_"))
        try:
            # 1. Rest day detection returns empty list
            self.assertEqual(nva.detect_workout_windows("2026-11-20", root_dir=tmp, backup_path=None), [])

            # 2. Workout detection merges backup session + clips + voice_events cleanly
            d_start, _ = nva._day_bounds_ms("2026-11-26")
            s0 = d_start + 13 * 3600_000
            backup_p = tmp / "backup.json"
            backup_p.write_text(
                json.dumps(
                    {
                        "sessions": [
                            {"id": "s1", "name": "Upper 1", "status": "done", "startMs": s0, "endMs": s0 + 40 * 60_000, "exs": []},
                            # Unclosed active session with a set timestamp should cap near last set, not run all day
                            {
                                "id": "s2",
                                "name": "Upper 1 Finish",
                                "status": "active",
                                "startMs": s0 + 3 * 3600_000,
                                "exs": [{"sets": [{"doneAt": s0 + 3 * 3600_000 + 15 * 60_000}]}],
                            },
                        ]
                    }
                ),
                encoding="utf-8",
            )
            wins = nva.detect_workout_windows("2026-11-26", root_dir=tmp, backup_path=backup_p)
            self.assertEqual(len(wins), 2)
            self.assertAlmostEqual(wins[0].duration_sec, 44 * 60.0, delta=5.0)
            self.assertAlmostEqual(wins[1].duration_sec, 20 * 60.0, delta=5.0)

            # 3. Wake-phrase extraction accepts gym commands & phonetic near-misses, rejects rock lyrics
            self.assertEqual(nva.extract_wake_phrase_hits("Hey Armory, 225 for 8")[0], True)
            self.assertEqual(nva.extract_wake_phrase_hits("Hey Armery, record this")[0], True)
            self.assertEqual(nva.extract_wake_phrase_hits("Hey Harmony, done")[0], True)
            self.assertEqual(nva.extract_wake_phrase_hits("We will, we will rock you")[0], False)
            self.assertEqual(nva.extract_wake_phrase_hits("Hey there Delilah what's it like in New York")[0], False)

            # 4. 1-to-1 live event matching classifies Tier-1, Tier-2, Missed, False Duck, False Emit
            cmds = [
                nva.SpokenCommand(10.0, s0 + 10_000, "13:00:10", "Hey Armory, done", "done", -25.0, -40.0, -38.0, 15.0, True),
                nva.SpokenCommand(30.0, s0 + 30_000, "13:00:30", "Hey Armory, record this", "record this", -22.0, -30.0, -35.0, 8.0, True),
                nva.SpokenCommand(50.0, s0 + 50_000, "13:00:50", "Hey Armory, 225 for 8", "225 for 8", -28.0, -24.0, -32.0, -4.0, True),
            ]
            evs = [
                {"tsMs": s0 + 10_400, "kind": "wake_tier1", "score": 0.82},
                {"tsMs": s0 + 11_800, "kind": "utterance", "tier": "tier1_oww", "emitted": True, "transcript": "Hey Armory, done"},
                {"tsMs": s0 + 32_100, "kind": "utterance", "tier": "tier2_rescue", "emitted": True, "transcript": "Hey Armory, record this"},
                {"tsMs": s0 + 90_000, "kind": "wake_tier1", "score": 0.41},  # false duck
            ]
            sc = nva.match_live_events(cmds, evs)
            self.assertEqual(sc["totalCommands"], 3)
            self.assertEqual(sc["landed"], 2)
            self.assertEqual(sc["tier1Hits"], 1)
            self.assertEqual(sc["tier2Hits"], 1)
            self.assertEqual(sc["missed"], 1)
            self.assertEqual(sc["falseDucks"], 1)
            self.assertEqual(sc["falseEmits"], 0)
            self.assertEqual(cmds[0].status, "TIER-1 DUCKED")
            self.assertEqual(cmds[1].status, "TIER-2 RESCUED")
            self.assertEqual(cmds[2].status, "MISSED")

            # 5. Safe auto-apply guardrails + config backup & 1-command rollback round-trip
            base_cfg = rv.RoomVoiceConfig(wake_threshold=0.38, aec_res_over_sub=1.00, aec_res_g_min=0.20, aec_vad_threshold=0.42).to_dict()
            c_base = nva.CandidateResult("base", "hey armory", "hey_armory_v0.1", 0.38, 0.10, 1.00, 0.20, 0.42, 8, 6, 4, 2, 2, 0, 0, 90.0, is_baseline=True, auto_apply_eligible=True)
            c_bad = nva.CandidateResult("bad_false", "hey armory", "hey_armory_v0.1", 0.30, 0.10, 1.00, 0.20, 0.42, 8, 8, 8, 0, 0, 1, 0, 80.0, is_baseline=False, auto_apply_eligible=True)
            c_alt = nva.CandidateResult("alt_wake", "armory", "armory_v0.1", 0.38, 0.10, 1.00, 0.20, 0.42, 8, 8, 8, 0, 0, 0, 0, 130.0, is_baseline=False, auto_apply_eligible=False)
            c_win = nva.CandidateResult("win", "hey armory", "hey_armory_v0.1", 0.34, 0.10, 1.15, 0.20, 0.36, 8, 8, 7, 1, 0, 0, 0, 126.25, is_baseline=False, auto_apply_eligible=True)
            picked, delta, _why = nva.select_safe_auto_apply(c_base, [c_alt, c_win, c_base, c_bad], base_cfg)
            self.assertIsNotNone(picked)
            self.assertEqual(picked.label, "win")
            self.assertEqual(delta["wakeThreshold"], 0.34)
            self.assertEqual(delta["aecResOverSub"], 1.15)
            self.assertEqual(delta["aecVadThreshold"], 0.36)

            # Persist initial config.json, apply safe tuning (offline fallback), then rollback!
            (tmp / "config.json").write_text(json.dumps({"voice": base_cfg}, indent=2), encoding="utf-8")
            applied = nva.apply_safe_tuning(
                tmp,
                "http://127.0.0.1:1",  # unreachable port forces config.json fallback cleanly
                target_date="2026-11-26",
                previous_cfg=base_cfg,
                delta=delta,
                reason="Unit test improvement",
            )
            self.assertTrue(applied["applied"])
            self.assertTrue(Path(applied["rollbackFile"]).is_file())
            after_apply = json.loads((tmp / "config.json").read_text(encoding="utf-8"))["voice"]
            self.assertAlmostEqual(after_apply["wakeThreshold"], 0.34, places=2)
            self.assertAlmostEqual(after_apply["aecResOverSub"], 1.15, places=2)

            rb = nva.rollback_voice_config(root_dir=tmp, server_url="http://127.0.0.1:1")
            self.assertTrue(rb["ok"])
            after_rb = json.loads((tmp / "config.json").read_text(encoding="utf-8"))["voice"]
            self.assertAlmostEqual(after_rb["wakeThreshold"], 0.38, places=2)
            self.assertAlmostEqual(after_rb["aecResOverSub"], 1.00, places=2)
            self.assertAlmostEqual(after_rb["aecVadThreshold"], 0.42, places=2)

            # 6. Pending morning notification rest-day no-op + dry-run read
            self.assertFalse(nva.deliver_pending_notification(root_dir=tmp)["sent"])
            pend = tmp / "audits" / "pending_morning_notify.json"
            pend.write_text(json.dumps({"title": "Test", "message": "Hello"}), encoding="utf-8")
            dry = nva.deliver_pending_notification(root_dir=tmp, dry_run=True)
            self.assertTrue(dry["dryRun"])
            self.assertEqual(dry["payload"]["title"], "Test")
            self.assertTrue(pend.is_file())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_nightly_voice_audit_jarvis_bt_button_manual_wake_and_slow_local(self) -> None:
        from types import SimpleNamespace
        import nightly_voice_audit as nva
        import room_voice as rv

        # 1. Active wake words collected from config + wake_tier1 telemetry
        day_wakes = nva.collect_day_wake_words(
            {"wakeWord": "hey jarvis"},
            [
                {"kind": "wake_tier1", "wakeWord": "hey jarvis"},
                {"kind": "wake_tier1", "wakeWord": "hey atlas"},
            ],
        )
        self.assertEqual(day_wakes, ["hey jarvis", "hey atlas"])

        # 2. Jarvis wake extraction accepts exact + phonetic variants, rejects unrelated wakes/lyrics
        self.assertEqual(nva.extract_wake_phrase_hits("Hey Jarvis, open the gym.", wake_words=["hey jarvis"]), (True, "open the gym"))
        self.assertEqual(nva.extract_wake_phrase_hits("Hey Jarvis, record this.", wake_words=["hey jarvis"]), (True, "record this"))
        self.assertEqual(nva.extract_wake_phrase_hits("Hey Travis, done", wake_words=["hey jarvis"]), (True, "done"))
        self.assertEqual(nva.extract_wake_phrase_hits("Hey Armory, done", wake_words=["hey jarvis"])[0], False)
        self.assertEqual(nva.extract_wake_phrase_hits("We will rock you", wake_words=["hey jarvis"])[0], False)

        # Multi-wake day (e.g. Nov 26 armory + atlas switch)
        self.assertEqual(nva.extract_wake_phrase_hits("Hey Armory, open the gym.", wake_words=["hey armory", "hey atlas"]), (True, "open the gym"))
        self.assertEqual(nva.extract_wake_phrase_hits("Hey Atlas, record this.", wake_words=["hey armory", "hey atlas"]), (True, "record this"))

        # 3. Multi-clause splitting works for Hey Jarvis
        seg = SimpleNamespace(
            start=1.0,
            text="Hey Jarvis, record this. Hey Jarvis, close the gym.",
            words=[
                SimpleNamespace(word=" Hey", start=1.0),
                SimpleNamespace(word=" Jarvis,", start=1.3),
                SimpleNamespace(word=" record", start=1.7),
                SimpleNamespace(word=" this.", start=2.0),
                SimpleNamespace(word=" Hey", start=3.1),
                SimpleNamespace(word=" Jarvis,", start=3.4),
                SimpleNamespace(word=" close", start=3.8),
                SimpleNamespace(word=" the", start=4.0),
                SimpleNamespace(word=" gym.", start=4.2),
            ],
        )
        clauses = nva._split_segment_wake_clauses(seg, wake_words=["hey jarvis"])
        self.assertEqual(len(clauses), 2)
        self.assertIn("record this", clauses[0][1])
        self.assertIn("close the gym", clauses[1][1])

        # 4. match_live_events handles slow localHandled, bt_button emits, and manual_wake emits cleanly
        base_ms = 1_795_800_000_000
        cmds = [
            nva.SpokenCommand(10.0, base_ms + 10_000, "10:32:14", "Hey Jarvis, open the gym.", "open the gym", -24.0, -40.0, -99.0, 16.0, False),
            nva.SpokenCommand(40.0, base_ms + 40_000, "21:03:49", "Hey Jarvis, record this.", "record this", -23.0, -42.0, -56.0, 19.0, True),
        ]
        evs = [
            {"tsMs": base_ms + 10_400, "kind": "wake_tier1", "wakeWord": "hey jarvis", "score": 0.95},
            # Slow localHandled logged 12s after spoken command (utteranceTsMs missing -> still within 20s window)
            {"tsMs": base_ms + 22_000, "kind": "utterance", "tier": "tier1_oww", "emitted": True, "localHandled": True, "latencyMs": 972, "transcript": "Hey Jarvis, open the gym."},
            # Second spoken command
            {"tsMs": base_ms + 40_300, "kind": "wake_tier1", "wakeWord": "hey jarvis", "score": 0.87},
            {"tsMs": base_ms + 41_900, "kind": "utterance", "tier": "tier1_oww", "emitted": True, "localHandled": True, "latencyMs": 1247, "transcript": "Hey Jarvis, record this."},
            # Clicker button synthetic emits (explicit source + legacy latencyMs=0)
            {"tsMs": base_ms + 60_000, "kind": "utterance", "tier": "tier1_oww", "emitted": True, "source": "bt_button", "latencyMs": 0, "transcript": "Hey Jarvis, done"},
            {"tsMs": base_ms + 70_000, "kind": "utterance", "tier": "tier1_oww", "emitted": True, "latencyMs": 0, "transcript": "Hey Jarvis, done"},
            # Manual-wake push-to-talk emit
            {"tsMs": base_ms + 90_000, "kind": "manual_wake", "source": "bt_button", "armWindowMs": 7500},
            {"tsMs": base_ms + 95_000, "kind": "utterance", "tier": "tier1_oww", "emitted": True, "latencyMs": 1100, "transcript": "Hey Jarvis, 225 for 8"},
        ]
        sc = nva.match_live_events(cmds, evs)
        self.assertEqual(sc["totalCommands"], 2)
        self.assertEqual(sc["landed"], 2)
        self.assertEqual(sc["tier1Hits"], 2)
        self.assertEqual(sc["missed"], 0)
        self.assertEqual(sc["falseDucks"], 0)
        self.assertEqual(sc["falseEmits"], 0)
        self.assertEqual(sc["btButtonEmits"], 2)
        self.assertEqual(sc["manualWakeEmits"], 1)
        self.assertEqual(cmds[0].status, "TIER-1 DUCKED")
        self.assertEqual(cmds[1].status, "TIER-1 DUCKED")

        # 5. 0-command ntfy digest never reports 100% or bogus alt-wake Tip
        zero_summary = {
            "date": "2026-11-27",
            "generatedAt": "2026-11-28T03:00:00",
            "elapsedSec": 10.0,
            "whisperDevice": "cuda/int8_float16",
            "audioMinutes": 10.0,
            "refCoveragePct": 50.0,
            "wakeWords": ["hey jarvis"],
            "windows": [],
            "scorecard": {
                "source": "voice_events.jsonl",
                "totalCommands": 0,
                "landed": 0,
                "tier1Hits": 0,
                "tier2Hits": 0,
                "missed": 0,
                "falseDucks": 0,
                "falseEmits": 0,
                "btButtonEmits": 3,
                "manualWakeEmits": 1,
                "hitRatePct": 100.0,
                "tier1RatePct": 100.0,
                "score": 0.0,
            },
            "baselineSweep": {"label": "hey_jarvis_v0.1", "score": -50.0},
            "leaderboard": [{"wake_model": "hey_armory_v0.1", "score": 0.0, "auto_apply_eligible": False}],
            "commands": [],
            "tuning": {"applied": False, "reason": "Skipped"},
        }
        ntfy = nva.build_morning_ntfy_payload(zero_summary, Path("2026-11-27_voice_audit.md"))
        self.assertIn("0 wake cmds", ntfy["title"])
        self.assertNotIn("100%", ntfy["title"])
        self.assertNotIn("Tip:", ntfy["message"])
        self.assertIn("Clicker: 3", ntfy["message"])

        # 6. RoomVoiceService logs source (bt_button / inject / manual_wake) and utteranceTsMs
        tmp = Path(tempfile.mkdtemp(prefix="armory_voice_src_"))
        try:
            voice = rv.RoomVoiceService(
                config=rv.RoomVoiceConfig(wake_word="hey jarvis", speaker_readback=False),
                root_dir=tmp,
                allow_hardware_audio=False,
            )
            voice._emit_transcript("Hey Jarvis, done", latency_ms=0, from_oww=True, source="bt_button")
            voice.inject_transcript("Hey Jarvis, record this")
            voice.trigger_manual_wake(source="bt_button")
            voice._emit_transcript("Hey Jarvis, 225 for 8", latency_ms=820, from_oww=True)
            rows = [
                json.loads(line)
                for line in (tmp / "logs" / "voice_events.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            utts = [r for r in rows if r.get("kind") == "utterance"]
            self.assertEqual([u.get("source") for u in utts], ["bt_button", "inject", "manual_wake"])
            for u in utts:
                self.assertIsInstance(u.get("utteranceTsMs"), int)
                self.assertGreater(u["utteranceTsMs"], 0)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_nightly_voice_audit_hardening_and_ai_review_gate(self) -> None:
        from types import SimpleNamespace
        import numpy as np
        import nightly_voice_audit as nva
        import room_voice as rv

        # 1. Bare single-word wake phrases reject TV dialogue, while accepting gym commands
        self.assertEqual(
            nva.extract_wake_phrase_hits(
                "Jarvis, how are you feeling? Oh, like an old man who had a few too many.",
                wake_words=["hey jarvis"],
            )[0],
            False,
        )
        self.assertEqual(
            nva.extract_wake_phrase_hits("Jarvis, I'll make you right this way.", wake_words=["hey jarvis"])[0],
            False,
        )
        self.assertEqual(
            nva.extract_wake_phrase_hits("Jarvis, record this.", wake_words=["hey jarvis"]),
            (True, "record this"),
        )
        self.assertEqual(
            nva.extract_wake_phrase_hits("Hey Jarvis, open the gym.", wake_words=["hey jarvis"]),
            (True, "open the gym"),
        )
        self.assertEqual(
            nva.extract_wake_phrase_hits("Hey, Travis, close the gym.", wake_words=["hey jarvis"]),
            (True, "close the gym"),
        )

        # 2. Unbiased Whisper verification drops prompt-primed hallucinations
        class _PromptSensitiveWhisper:
            def transcribe(self, audio, **kwargs):
                prompt = kwargs.get("initial_prompt")
                # Distinguish TV slice (220 Hz) vs real command slice (1200 Hz) via spectrum
                spec = np.abs(np.fft.rfft(audio))
                freqs = np.fft.rfftfreq(len(audio), 1.0 / 16_000)
                e_hi = float(np.sum(spec[(freqs >= 1000) & (freqs <= 1400)]))
                e_lo = float(np.sum(spec[(freqs >= 150) & (freqs <= 350)]))
                is_real_cmd = e_hi > e_lo
                if prompt:
                    txt = "Hey Jarvis, done." if is_real_cmd else "Hey Jarvis, open the gym."
                else:
                    txt = "Hey Jarvis, done." if is_real_cmd else "I asked how you're feeling."
                idx = int(np.argmax(np.abs(audio) > 0.05))
                s_t = idx / 16_000.0
                seg = SimpleNamespace(start=s_t, end=s_t + 1.5, text=txt, no_speech_prob=0.05, compression_ratio=1.1, words=None)
                return [seg], None

        sr = 16_000
        t = np.arange(36 * sr, dtype=np.float32) / sr
        mic = np.zeros(36 * sr, dtype=np.float32)
        mic[2 * sr : 4 * sr] = 0.15 * np.sin(2 * np.pi * 220.0 * t[2 * sr : 4 * sr])    # TV dialogue slice (hallucinated only with prompt)
        mic[24 * sr : 26 * sr] = 0.25 * np.sin(2 * np.pi * 1200.0 * t[24 * sr : 26 * sr])  # Real command slice
        ref = np.zeros_like(mic)
        found = nva.dissect_ground_truth_commands(
            mic,
            ref,
            1_795_900_000_000,
            whisper_model=_PromptSensitiveWhisper(),
            wake_words=["hey jarvis"],
            window_sec=18.0,
            overlap_sec=3.0,
            beam_size=3,
            verify_unbiased=True,
        )
        self.assertEqual(len(found), 1)
        self.assertIn("done", found[0].command_tail.lower())

        # 3. select_safe_auto_apply refuses blind tuning when baseline & candidate both land 0 commands
        base_cfg = rv.RoomVoiceConfig(wake_threshold=0.38, aec_res_over_sub=1.00, aec_res_g_min=0.20, aec_vad_threshold=0.42).to_dict()
        c_zero_base = nva.CandidateResult("base", "hey jarvis", "hey_jarvis_v0.1", 0.38, 0.10, 1.00, 0.20, 0.42, 4, 0, 0, 0, 4, 2, 0, -100.0, is_baseline=True, auto_apply_eligible=True)
        c_zero_drift = nva.CandidateResult("drift", "hey jarvis", "hey_jarvis_v0.1", 0.46, 0.10, 0.85, 0.14, 0.36, 4, 0, 0, 0, 4, 0, 0, 0.0, is_baseline=False, auto_apply_eligible=True)
        picked0, delta0, why0 = nva.select_safe_auto_apply(c_zero_base, [c_zero_drift, c_zero_base], base_cfg)
        self.assertIsNone(picked0)
        self.assertEqual(delta0, {})
        self.assertIn("landed 0 commands", why0)

        # 4. assess_audit_anomalies flags weak Line-In/ERLE and false ducks, clears clean days
        clean_summary = {
            "scorecard": {"totalCommands": 4, "landed": 4, "missed": 0, "falseDucks": 0, "falseEmits": 0},
            "baselineSweep": {"landed": 4},
            "tuning": {"applied": False, "recommendedDelta": {}},
        }
        healthy_evs = [{"aecActive": True, "lineInDb": -34.0, "erleDb": 12.5} for _ in range(25)]
        self.assertFalse(nva.assess_audit_anomalies(clean_summary, healthy_evs)["needsReview"])

        tv_evs = [{"aecActive": True, "lineInDb": -58.0, "erleDb": 4.0} for _ in range(25)]
        tv_summary = {
            "scorecard": {"totalCommands": 2, "landed": 2, "missed": 0, "falseDucks": 4, "falseEmits": 0},
            "baselineSweep": {"landed": 2},
            "tuning": {"applied": False, "recommendedDelta": {"wakeThreshold": 0.46}},
        }
        anom = nva.assess_audit_anomalies(tv_summary, tv_evs)
        self.assertTrue(anom["needsReview"])
        self.assertEqual(anom["aecStats"]["lineInMedianDb"], -58.0)
        self.assertTrue(any("Weak Line-In/ERLE" in r for r in anom["reasons"]))

        # 5. --apply-pending-tune and --set-review-verdict round-trip cleanly
        tmp = Path(tempfile.mkdtemp(prefix="armory_ai_review_"))
        try:
            (tmp / "config.json").write_text(json.dumps({"voice": base_cfg}, indent=2), encoding="utf-8")
            audits = tmp / "audits"
            audits.mkdir(parents=True, exist_ok=True)
            (audits / "pending_morning_notify.json").write_text(
                json.dumps({"date": "2026-11-28", "title": "Raw", "message": "Raw msg", "reportPath": str(audits / "2026-11-28_voice_audit.md")}),
                encoding="utf-8",
            )
            (audits / "pending_ai_review.json").write_text(
                json.dumps(
                    {
                        "date": "2026-11-28",
                        "reportMd": str(audits / "2026-11-28_voice_audit.md"),
                        "proposedDelta": {"wakeThreshold": 0.46},
                        "tuningReason": "Blocks TV false ducks",
                    }
                ),
                encoding="utf-8",
            )
            tune_res = nva.apply_pending_tune(root_dir=tmp, server_url="http://127.0.0.1:1")
            self.assertTrue(tune_res["applied"])
            updated_cfg = json.loads((tmp / "config.json").read_text(encoding="utf-8"))["voice"]
            self.assertAlmostEqual(updated_cfg["wakeThreshold"], 0.46, places=2)

            verdict_res = nva.set_review_verdict(
                root_dir=tmp,
                verdict_title="Armory Voice Sanity Check (2026-11-28): 2/2 (100%)",
                verdict_body="Real cmds 2/2. 4 false ducks came from 5.1 Center TV dialogue; applied wakeThreshold=0.46.",
            )
            self.assertTrue(verdict_res["ok"])
            self.assertFalse((audits / "pending_ai_review.json").exists())
            self.assertTrue((audits / "reviewed_2026-11-28.json").is_file())
            final_ntfy = json.loads((audits / "pending_morning_notify.json").read_text(encoding="utf-8"))
            self.assertIn("2/2 (100%)", final_ntfy["title"])
            self.assertIn("5.1 Center TV", final_ntfy["message"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


    def test_wake_enrollment_capture_validation_and_auto_stop(self) -> None:
        import numpy as np
        import room_voice as rv

        tmp = Path(tempfile.mkdtemp(prefix="armory_wake_enroll_"))
        try:
            class _SpySpotter:
                ready = True
                latest_score = 0.0
                def __init__(self) -> None:
                    self.calls = 0
                def push_samples(self, _s, now_mono=None):
                    self.calls += 1
                    return False, 0.0
                def reset(self) -> None:
                    pass

            spy = _SpySpotter()
            vcfg = rv.RoomVoiceConfig(
                enabled=True,
                listen_mode="workout",
                wake_word="hey armory",
                wake_engine="openwakeword",
                speaker_readback=False,
            )
            svc = rv.RoomVoiceService(
                config=vcfg,
                allow_hardware_audio=False,
                root_dir=tmp,
                wake_spotter=spy,
            )
            self.assertFalse(svc.should_capture_now())
            st0 = svc.start_wake_enrollment("hey armory", target_reps=2)
            self.assertTrue(st0["active"])
            self.assertEqual(st0["slug"], "hey_armory")
            self.assertTrue(svc.should_capture_now())

            # During enrollment, OWW spotter is bypassed and never receives frames
            frame = np.zeros(512, dtype=np.float32)
            with mock.patch.object(svc._enroll_detector, "push_samples", return_value=[]):
                svc._ingest_pcm16_frame(frame, now_ms=10_000, now_mono=10.0)
            self.assertEqual(spy.calls, 0)

            # Too-quiet clip is rejected
            svc._handle_enrolled_utterance(np.ones(12_000, dtype=np.float32) * 0.002)
            self.assertEqual(svc.wake_enrollment_status()["sessionCaptured"], 0)

            # Too-short clip is rejected
            svc._handle_enrolled_utterance(np.ones(2_000, dtype=np.float32) * 0.2)
            self.assertEqual(svc.wake_enrollment_status()["sessionCaptured"], 0)

            # Two valid 0.7s speech bursts save 16kHz WAVs and auto-stop at target_reps=2
            good_pcm = np.sin(2.0 * np.pi * 220.0 * (np.arange(11_200, dtype=np.float32) / 16_000.0)) * 0.35
            svc._handle_enrolled_utterance(good_pcm)
            st1 = svc.wake_enrollment_status()
            self.assertEqual(st1["sessionCaptured"], 1)
            self.assertTrue(st1["active"])

            svc._handle_enrolled_utterance(good_pcm)
            st2 = svc.wake_enrollment_status()
            self.assertEqual(st2["sessionCaptured"], 2)
            self.assertFalse(st2["active"])
            wavs = list((tmp / "oww_training" / "hey_armory" / "user_positives").glob("*.wav"))
            self.assertEqual(len(wavs), 2)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_wake_studio_rest_endpoints_and_activation(self) -> None:
        import numpy as np
        import room_voice as rv

        tmp = Path(tempfile.mkdtemp(prefix="armory_wake_studio_"))
        try:
            oww_dir = tmp / "models" / "openwakeword"
            oww_dir.mkdir(parents=True, exist_ok=True)
            (oww_dir / "hey_jarvis_v0.1.onnx").write_bytes(b"fake-onnx")
            udir = tmp / "oww_training" / "hey_jarvis" / "user_positives"
            udir.mkdir(parents=True, exist_ok=True)
            clip_wav = rv.encode_pcm16_wav_bytes(np.ones(8000, dtype=np.float32) * 0.2, 16000)
            (udir / "dave_01.wav").write_bytes(clip_wav)

            svc = ac.ArmoryCamService(root_dir=tmp)
            app = ac.create_app(svc)
            client = app.test_client()

            html = client.get("/").get_data(as_text=True)
            wake_sel = html.split('<select id="vxWakeWord">', 1)[1].split("</select>", 1)[0]
            self.assertIn('value="hey jarvis"', wake_sel)
            self.assertNotIn('value="hey armory"', wake_sel)
            self.assertNotIn('value="hey atlas"', wake_sel)
            self.assertNotIn('value="armory"', wake_sel)
            self.assertIn("wakeStudioCard", html)

            r0 = client.get("/api/voice/wake-studio").get_json()
            self.assertTrue(r0["ok"])
            self.assertEqual([w["slug"] for w in r0["words"]], ["hey_jarvis"])
            hj = next(w for w in r0["words"] if w["slug"] == "hey_jarvis")
            self.assertTrue(hj["modelExists"])
            self.assertEqual(hj["clipCount"], 1)

            r_enr = client.post("/api/voice/wake-studio/enroll", json={"action": "start", "phrase": "hey jarvis", "targetReps": 20}).get_json()
            self.assertTrue(r_enr["enrollment"]["active"])
            r_stop = client.post("/api/voice/wake-studio/enroll", json={"action": "stop"}).get_json()
            self.assertFalse(r_stop["enrollment"]["active"])

            r_wav = client.get("/api/voice/wake-studio/clip/hey_jarvis/dave_01.wav")
            self.assertEqual(r_wav.status_code, 200)
            self.assertEqual(r_wav.mimetype, "audio/wav")

            self.assertEqual(client.get("/api/voice/wake-studio/clip/hey_jarvis/..%5Cconfig.json").status_code, 404)

            r_del = client.delete("/api/voice/wake-studio/clip/hey_jarvis/dave_01.wav").get_json()
            self.assertTrue(r_del["ok"])
            self.assertEqual(next(w for w in r_del["studio"]["words"] if w["slug"] == "hey_jarvis")["clipCount"], 0)

            r_act = client.post("/api/voice/wake-studio/activate", json={"phrase": "hey jarvis"}).get_json()
            self.assertTrue(r_act["ok"])
            self.assertEqual(r_act["config"]["wakeWord"], "hey jarvis")
            self.assertEqual(svc.voice.cfg.wake_word, "hey jarvis")
            self.assertEqual(svc.voice._oww_spotter.model_name, "hey_jarvis_v0.1")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


    def test_meter_sse_fft_spectrum_and_stream_endpoint(self) -> None:
        import numpy as np
        import room_voice as rv

        tmp = Path(tempfile.mkdtemp(prefix="armory_meter_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp)
            svc.voice.listening = True
            gen = svc.voice.subscribe_meter_sse()
            _ = next(gen)  # Advance generator to register _meter_clients == 1
            self.assertEqual(svc.voice._meter_clients, 1)
            # Push a 1 kHz sine frame after client subscribes
            t = np.arange(512, dtype=np.float32) / 16_000.0
            tone = np.sin(2.0 * np.pi * 1000.0 * t).astype(np.float32) * 0.25
            with mock.patch.object(svc.voice._oww_spotter, "push_samples", return_value=(False, 0.0)):
                svc.voice._ingest_pcm16_frame(tone, now_ms=10_000, now_mono=100.0)
            frame = next(gen).decode("utf-8")
            gen.close()
            self.assertEqual(svc.voice._meter_clients, 0)
            payload = json.loads(frame.split("data: ", 1)[1])
            self.assertEqual(len(payload["b"]), 24)
            self.assertGreater(max(payload["b"]), 40)
            self.assertGreater(payload["db"], -25.0)
            self.assertTrue(payload["listening"])

            # Flask SSE route streams valid text/event-stream frame
            app = ac.create_app(svc)
            client = app.test_client()
            resp = client.get("/api/voice/meter/stream", buffered=False)
            self.assertEqual(resp.status_code, 200)
            self.assertIn("text/event-stream", resp.mimetype)
            chunk = next(resp.response).decode("utf-8")
            resp.close()
            d_http = json.loads(chunk.split("data: ", 1)[1])
            self.assertEqual(len(d_http["b"]), 24)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_keep_ducked_retry_rescue_command_gate_quiet_vad_and_train_lock(self) -> None:
        import numpy as np
        import room_voice as rv

        # 1. "Didn't catch that" keeps Denon ducked & server armed for bare retry (capped at 2 retries)
        duck_ops: list[str] = []
        spoken: list[str] = []
        svc_v = rv.RoomVoiceService(
            config=rv.RoomVoiceConfig(
                wake_word="hey jarvis",
                wake_engine="openwakeword",
                speaker_readback=True,
            ),
            speak_fn=lambda txt: (spoken.append(txt), True)[1],
            allow_hardware_audio=False,
            wake_duck_callbacks={
                "begin": lambda: (duck_ops.append("begin"), {"ducked": True})[1],
                "end": lambda: (duck_ops.append("end"), {"restored": True})[1],
                "extend": lambda sec=6.0: duck_ops.append(f"extend:{int(round(float(sec)))}"),
            },
        )
        svc_v.set_context(active=True, wake_word="armory", readback=True)
        svc_v.sse_clients = 1
        svc_v._wake_duck_held = True
        svc_v._release_wake_duck_on_play_done = True

        # Retry #1: stays ducked, armed, awaiting cmd, zero "end" call
        ack1 = svc_v.handle_ack(armed=False, kind="warn", text='Didn’t catch "come on"', speech="Didn't catch that")
        self.assertTrue(ack1["keptDuckForRetry"])
        self.assertTrue(svc_v._wake_duck_held)
        self.assertFalse(svc_v._release_wake_duck_on_play_done)
        self.assertTrue(svc_v._oww_awaiting_cmd)
        self.assertGreater(svc_v.armed_until_ms, int(time.time() * 1000) + 5000)
        self.assertNotIn("end", duck_ops)
        self.assertIn("extend:10", duck_ops)

        # Bare follow-up "done" while armed preserves real wake word ("Hey Jarvis, done") on SSE
        retry_em = svc_v._emit_transcript("done", latency_ms=140, from_oww=True)
        self.assertTrue(retry_em["emitted"])
        self.assertEqual(retry_em["transcript"], "Hey Jarvis, done")
        self.assertEqual(svc_v._events[-1]["transcript"], "Hey Jarvis, done")
        self.assertEqual(svc_v._events[-1]["wakeWord"], "hey jarvis")

        # Subsequent non-warn ack releases duck cleanly and resets streak
        svc_v.handle_ack(armed=False, kind="ok", text="✓ 50 lb × 8", speech="50 for 8, check")
        self.assertFalse(svc_v._wake_duck_held)
        self.assertIn("end", duck_ops)
        self.assertEqual(svc_v._didnt_catch_streak, 0)

        # Capped at 2 consecutive retries so a stuck miss cannot hold Denon ducked indefinitely
        svc_v._wake_duck_held = True
        duck_ops.clear()
        self.assertTrue(svc_v.handle_ack(armed=False, kind="warn", speech="Didn't catch that")["keptDuckForRetry"])
        self.assertTrue(svc_v.handle_ack(armed=False, kind="warn", speech="Didn't catch that")["keptDuckForRetry"])
        ack3 = svc_v.handle_ack(armed=False, kind="warn", speech="Didn't catch that")
        self.assertFalse(ack3["keptDuckForRetry"])
        self.assertEqual(svc_v.armed_until_ms, 0)
        self.assertIn("end", duck_ops)

        # 2. tier2_rescue drops song-lyric hallucinations silently while passing real & local commands
        svc_v.update_config({"wakeWord": "hey armory"})
        local_calls: list[str] = []
        svc_v._local_command_handler = lambda txt: (
            (local_calls.append(txt), {"handled": True, "action": "run", "ackText": "✓ Gym opened"})[1]
            if "open the gym" in txt.lower()
            else None
        )
        ev_cnt_before = len(svc_v._events)
        recent_before = len(svc_v.recent_transcripts)
        spoken.clear()

        drop_switch = svc_v._emit_transcript("Hey Armory, every switch.", latency_ms=855, from_rescue=True, rescue_score=0.99)
        self.assertFalse(drop_switch["emitted"])
        self.assertTrue(drop_switch.get("rescueDropped"))

        drop_comeon = svc_v._emit_transcript("Hey Armory, come on.", latency_ms=610, from_rescue=True, rescue_score=0.98)
        self.assertFalse(drop_comeon["emitted"])
        self.assertTrue(drop_comeon.get("rescueDropped"))

        self.assertEqual(len(svc_v._events), ev_cnt_before)
        self.assertEqual(len(svc_v.recent_transcripts), recent_before)
        self.assertEqual(spoken, [])

        ok_rec = svc_v._emit_transcript("Hey Armory, record this", latency_ms=420, from_rescue=True, rescue_score=0.98)
        ok_wt = svc_v._emit_transcript("Hey Armory, 50 for 8", latency_ms=410, from_rescue=True, rescue_score=0.98)
        ok_loc = svc_v._emit_transcript("Hey Armory, open the gym", latency_ms=390, from_rescue=True, rescue_score=0.98)
        self.assertTrue(ok_rec["emitted"])
        self.assertTrue(ok_wt["emitted"])
        self.assertTrue(ok_loc["emitted"])
        self.assertTrue(ok_loc.get("localHandled"))
        self.assertEqual(local_calls, ["Hey Armory, open the gym"])
        self.assertTrue(rv.looks_like_workout_app_command("Hey Armory, close video", "hey armory"))
        self.assertTrue(rv.looks_like_workout_app_command("Hey Armory, guest rack", "hey armory"))

        # 3. Quiet-Room Silero-VAD Safety Net runs when aec_active=False and captures OWW=0.000 misses
        class _ZeroOww:
            ready = True
            threshold = 0.38
            latest_score = 0.0
            def push_samples(self, _pcm, now_mono=0.0):
                return False, 0.0
            def reset(self):
                pass

        svc_q = rv.RoomVoiceService(
            config=rv.RoomVoiceConfig(wake_word="hey armory", wake_engine="openwakeword"),
            allow_hardware_audio=False,
            wake_spotter=_ZeroOww(),
        )
        speech_burst = np.ones(1600, dtype=np.float32) * 0.2
        with mock.patch.object(svc_q._aec_vad_detector, "push_samples", return_value=[speech_burst]) as m_vad:
            svc_q._ingest_pcm16_frame(np.ones(512, dtype=np.float32) * 0.05, now_ms=90_000, now_mono=90.0)
        m_vad.assert_called_once()
        self.assertEqual(m_vad.call_args.kwargs.get("vad_samples_16k"), None)
        self.assertEqual(svc_q._utt_queue.qsize(), 1)
        q_item = svc_q._utt_queue.get_nowait()
        self.assertFalse(q_item[1])  # from_oww=False
        self.assertTrue(q_item[2])   # from_rescue=True (zero Denon duck)
        self.assertAlmostEqual(q_item[3], 0.98, places=2)

        # 4. WakeWordTrainerManager refuses ONNX training with HTTP 409 during active recording/workout
        tmp = Path(tempfile.mkdtemp(prefix="armory_train_lock_"))
        try:
            svc_busy = ac.ArmoryCamService(root_dir=tmp)
            app = ac.create_app(svc_busy)
            client = app.test_client()
            svc_busy.recording = True
            resp_rec = client.post("/api/voice/wake-studio/train", json={"phrase": "hey jarvis"})
            self.assertEqual(resp_rec.status_code, 409)
            self.assertIn("active workout", resp_rec.get_json()["error"].lower())

            svc_busy.recording = False
            svc_busy.wallboard.workout_active = True
            resp_wb = client.post("/api/voice/wake-studio/train", json={"phrase": "hey jarvis"})
            self.assertEqual(resp_wb.status_code, 409)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_idle_tv_false_trigger_guards(self) -> None:
        # 1. Dynamic OWW threshold: 0.55 only when idle + TV/AEC active (or within 6s hangover);
        #    0.46 in quiet room and during active workouts.
        class _FakeOwwModel:
            def __init__(self) -> None:
                self.next_score = 0.0
                self.resets = 0
            def predict(self, _pcm_i16):
                return {"hey_jarvis_v0.1": self.next_score}
            def reset(self) -> None:
                self.resets += 1

        fake_oww = _FakeOwwModel()
        spotter = rv.OpenWakeWordSpotter(model_name="hey_jarvis_v0.1", threshold=0.46, cooldown_sec=0.0, oww_model=fake_oww)
        duck_events: list[str] = []
        spoken: list[str] = []
        local_calls: list[str] = []

        def _local_cmd(txt: str) -> dict[str, Any]:
            if "close the gym" in txt.lower():
                local_calls.append(txt)
                return {"handled": True, "speech": "Gym closed", "ackText": "✓ Gym closed"}
            return {"handled": False}

        svc = rv.RoomVoiceService(
            config=rv.RoomVoiceConfig(
                wake_word="hey jarvis",
                wake_engine="openwakeword",
                wake_threshold=0.46,
                speaker_readback=True,
                aec_enabled=True,
            ),
            speak_fn=lambda txt: (spoken.append(txt), True)[1],
            on_fallback_transcript=lambda _txt: False,
            local_command_handler=_local_cmd,
            wake_duck_callbacks={
                "begin": lambda: (duck_events.append("begin"), {"ducked": True, "dropDb": 5.0, "fromDb": -15.0, "toDb": -20.0})[1],
                "end": lambda: duck_events.append("end"),
            },
            allow_hardware_audio=False,
            wake_spotter=spotter,
        )

        frame_80ms = np.full(rv.OWW_FRAME_SAMPLES, 0.05, dtype=np.float32)

        # Idle + AEC active: 0.50 does NOT trigger; 0.56 DOES trigger
        svc.context_active = False
        svc.wallboard_active = False
        fake_oww.next_score = 0.50
        svc._ingest_pcm16_inner(frame_80ms, vad_in=None, aec_active=True, muted=False, now_ms=100_000, cur_mono=100.0)
        self.assertEqual(svc.armed_until_ms, 0)
        self.assertEqual(duck_events, [])

        fake_oww.next_score = 0.56
        svc._ingest_pcm16_inner(frame_80ms, vad_in=None, aec_active=True, muted=False, now_ms=101_000, cur_mono=101.0)
        self.assertGreater(svc.armed_until_ms, 101_000)
        self.assertAlmostEqual(svc._pending_oww_score or 0.0, 0.56, places=2)
        self.assertTrue(svc._pending_oww_aec_active)
        svc.armed_until_ms = 0

        # AEC hangover within 6s after aec_active=True still enforces 0.55 while idle
        fake_oww.next_score = 0.47
        svc._ingest_pcm16_inner(frame_80ms, vad_in=None, aec_active=False, muted=False, now_ms=105_000, cur_mono=105.0)
        self.assertEqual(svc.armed_until_ms, 0)

        # After > 6s hangover (quiet room): 0.47 DOES trigger
        svc._ingest_pcm16_inner(frame_80ms, vad_in=None, aec_active=False, muted=False, now_ms=108_000, cur_mono=108.0)
        self.assertGreater(svc.armed_until_ms, 108_000)
        self.assertFalse(svc._pending_oww_aec_active)
        svc.armed_until_ms = 0

        # Active workout + AEC active: 0.47 DOES trigger (threshold stays 0.46)
        svc.context_active = True
        fake_oww.next_score = 0.47
        svc._ingest_pcm16_inner(frame_80ms, vad_in=None, aec_active=True, muted=False, now_ms=109_000, cur_mono=109.0)
        self.assertGreater(svc.armed_until_ms, 109_000)
        svc.armed_until_ms = 0

        # 2. Borderline OWW verification (< 0.60)
        duck_events.clear()
        spoken.clear()
        svc._wake_duck_held = True
        b_drop = svc._emit_transcript("New job.", latency_ms=140, from_oww=True, oww_score=0.56, aec_active_at_wake=True)
        self.assertFalse(b_drop["emitted"])
        self.assertTrue(b_drop.get("borderlineDropped"))
        self.assertEqual(spoken, [])
        # Wait briefly for async duck release
        for _ in range(20):
            if "end" in duck_events:
                break
            time.sleep(0.02)
        self.assertIn("end", duck_events)

        svc.context_active = False
        b_ok = svc._emit_transcript(
            "Hey Jarvis, close the gym",
            latency_ms=120,
            from_oww=True,
            oww_score=0.56,
            aec_active_at_wake=True,
        )
        self.assertTrue(b_ok["emitted"])
        self.assertTrue(b_ok.get("localHandled"))
        self.assertEqual(local_calls, ["Hey Jarvis, close the gym"])

        # Follow-up after lone wake word with context_active=True must emit even without repeating wake word
        svc.context_active = True
        b_follow = svc._emit_transcript(
            "225 for 8",
            latency_ms=130,
            from_oww=True,
            oww_score=0.56,
            oww_followup=True,
            aec_active_at_wake=True,
        )
        self.assertTrue(b_follow["emitted"])

        # 3. Idle-TV whitelist & zero "App not connected" over Netflix
        svc.context_active = False
        svc.wallboard_active = False
        svc._last_spoken_mono = 0.0
        local_calls.clear()
        spoken.clear()
        duck_events.clear()

        ok_gym = svc._emit_transcript(
            "Hey Jarvis, close the gym",
            latency_ms=110,
            from_oww=True,
            oww_score=0.72,
            aec_active_at_wake=True,
        )
        self.assertTrue(ok_gym["emitted"])
        self.assertTrue(ok_gym.get("localHandled"))
        self.assertEqual(local_calls, ["Hey Jarvis, close the gym"])
        self.assertEqual(spoken, ["Gym closed"])
        spoken.clear()

        svc._wake_duck_held = True
        drop_uncheck = svc._emit_transcript(
            "Hey Jarvis, Uncheck,",
            latency_ms=150,
            from_oww=True,
            oww_score=0.70,
            aec_active_at_wake=True,
        )
        self.assertFalse(drop_uncheck["emitted"])
        self.assertTrue(drop_uncheck.get("idleDropped"))
        self.assertEqual(drop_uncheck["ackText"], "")
        self.assertEqual(spoken, [])
        for _ in range(20):
            if "end" in duck_events:
                break
            time.sleep(0.02)
        self.assertIn("end", duck_events)

        drop_tv_chat = svc._emit_transcript(
            "Hey Jarvis, New job.",
            latency_ms=145,
            from_oww=True,
            oww_score=0.70,
            aec_active_at_wake=True,
        )
        self.assertFalse(drop_tv_chat["emitted"])
        self.assertTrue(drop_tv_chat.get("idleDropped"))
        self.assertEqual(spoken, [])

        # Quiet room (aec_active_at_wake=False) with local_command_handler: non-command chatter dropped silently
        svc._aec_last_active_mono = 0.0
        drop_quiet_chat = svc._emit_transcript(
            "Hey Jarvis, What?",
            latency_ms=120,
            from_oww=True,
            oww_score=0.75,
            aec_active_at_wake=False,
        )
        self.assertFalse(drop_quiet_chat["emitted"])
        self.assertTrue(drop_quiet_chat.get("idleDropped"))
        self.assertEqual(spoken, [])

        # Clicker / bt_button bypasses mic idle guard and plays subtle "bum bum" error chime (no speech)
        chimes_btn: list[str] = []
        svc._last_error_chime_mono = 0.0
        svc._chime_fn = lambda kind: (chimes_btn.append(kind), True)[1]
        btn_ok = svc._emit_transcript("Hey Jarvis, done", latency_ms=0, from_oww=True, source="bt_button")
        self.assertTrue(btn_ok["emitted"])
        self.assertEqual(btn_ok["ackText"], "App not connected")
        self.assertEqual(spoken, [])
        self.assertEqual(chimes_btn, ["error"])

    def test_denon_night_mode_snapshot_restore_voice_api_and_tv_lock(self) -> None:
        # 1. Mock Telnet transport on DenonAvrClient: snapshot, apply Night Mode, persist across reload, restore
        tmp = Path(tempfile.mkdtemp(prefix="armory_night_mode_"))
        try:
            sent_batches: list[tuple[bool, list[str]]] = []

            def _fake_telnet(host: str, cmds: list[str], is_query: bool) -> dict[str, Any]:
                sent_batches.append((bool(is_query), list(cmds)))
                if is_query:
                    return {
                        "ok": True,
                        "host": host,
                        "responses": {
                            "MS?": "MSMCH STEREO | PSDCO OFF | PSDRC AUTO | PSLFE 00 | PSBAS 50 | PSTRE 54 | PSTONE CTRL ON",
                            "PSDCO ?": "PSDCO OFF",
                            "PSDRC ?": "PSDRC AUTO",
                            "PSTONE CTRL ?": "PSTONE CTRL ON",
                            "PSBAS ?": "PSBAS 50",
                            "PSTRE ?": "PSTRE 54",
                            "CV?": "CVFL 50 | CVFR 50 | CVC 50 | CVSW 50 | CVSL 50 | CVSR 50",
                        },
                    }
                return {"ok": True, "host": host, "responses": {}}

            hcfg = ha.HouseAudioConfig(denon_enabled=True, denon_host="192.168.1.15")
            denon = ha.DenonAvrClient(
                lambda: hcfg,
                telnet_exec=_fake_telnet,
                allow_network=False,
                state_dir=tmp,
            )

            res_on = denon.set_night_mode(True)
            self.assertTrue(res_on["ok"], res_on)
            self.assertTrue(res_on["enabled"])
            self.assertEqual(res_on["mode"], "night")
            # Query + Set batches
            self.assertEqual(len(sent_batches), 2)
            self.assertTrue(sent_batches[0][0])
            self.assertFalse(sent_batches[1][0])
            applied = sent_batches[1][1]
            for expected in ("MSDOLBY DIGITAL", "PSDCO HIGH", "PSDRC HI", "PSTONE CTRL ON", "PSBAS 45", "PSTRE 54", "CVFL 47", "CVFR 47", "CVC 53", "CVSL 38", "CVSR 38"):
                self.assertIn(expected, applied)

            # Persistence across reload
            state_file = tmp / "denon_night_mode.json"
            self.assertTrue(state_file.is_file())
            denon_reloaded = ha.DenonAvrClient(
                lambda: hcfg,
                telnet_exec=_fake_telnet,
                allow_network=False,
                state_dir=tmp,
            )
            self.assertTrue(denon_reloaded.get_night_mode_state()["enabled"])

            res_off = denon_reloaded.set_night_mode(False)
            self.assertTrue(res_off["ok"], res_off)
            self.assertFalse(res_off["enabled"])
            self.assertEqual(res_off["mode"], "normal")
            restored = sent_batches[2][1]
            for expected in ("MSMCH STEREO", "PSDCO OFF", "PSDRC AUTO", "PSTONE CTRL ON", "PSBAS 50", "PSTRE 54", "CVFL 50", "CVFR 50", "CVC 50", "CVSL 50", "CVSR 50"):
                self.assertIn(expected, restored)

            # 2. Voice command parsing (Normal/Off matched before Night ON)
            p_on1 = dc.parse_display_voice_command("Hey Jarvis, night mode", wake_word="hey jarvis")
            p_on2 = dc.parse_display_voice_command("Hey Jarvis, turn on night mode", wake_word="hey jarvis")
            p_off1 = dc.parse_display_voice_command("Hey Jarvis, normal mode", wake_word="hey jarvis")
            p_off2 = dc.parse_display_voice_command("Hey Jarvis, night mode off", wake_word="hey jarvis")
            p_off3 = dc.parse_display_voice_command("Hey Jarvis, turn off night mode", wake_word="hey jarvis")
            self.assertEqual(p_on1["action"], "night_mode_on")
            self.assertEqual(p_on2["action"], "night_mode_on")
            self.assertEqual(p_off1["action"], "night_mode_off")
            self.assertEqual(p_off2["action"], "night_mode_off")
            self.assertEqual(p_off3["action"], "night_mode_off")

            # 3. Strict Night-Mode TV lock in RoomVoiceService even when AEC is idle
            night_flag = {"on": True}
            spoken: list[str] = []
            handled_cmds: list[str] = []

            def _local_handler(txt: str) -> dict[str, Any]:
                parsed = dc.parse_display_voice_command(txt, wake_word="hey jarvis")
                if parsed and parsed.get("target") == "avr" and parsed.get("action") == "night_mode_off":
                    night_flag["on"] = False
                    handled_cmds.append(txt)
                    return {"handled": True, "ok": True, "speech": "Normal mode", "ackText": "🔊 Normal mode"}
                return {"handled": False}

            svc_v = rv.RoomVoiceService(
                config=rv.RoomVoiceConfig(wake_word="hey jarvis", wake_engine="openwakeword", wake_threshold=0.46),
                speak_fn=lambda txt: (spoken.append(txt), True)[1],
                on_fallback_transcript=lambda _txt: False,
                local_command_handler=_local_handler,
                night_mode_active_fn=lambda: night_flag["on"],
                allow_hardware_audio=False,
            )
            svc_v.context_active = False
            svc_v.wallboard_active = False
            st_night = svc_v.status_dict()
            self.assertTrue(st_night["nightModeActive"])
            self.assertTrue(st_night["idleTvGuardActive"])
            self.assertAlmostEqual(st_night["effectiveWakeThreshold"], 0.55, places=2)

            # TV chatter / workout keyword dropped silently with zero "App not connected"
            drop_tv = svc_v._emit_transcript("Hey Jarvis, Uncheck,", latency_ms=140, from_oww=True, oww_score=0.70)
            self.assertFalse(drop_tv["emitted"])
            self.assertTrue(drop_tv.get("idleDropped"))
            self.assertEqual(spoken, [])

            # "Hey Jarvis, normal mode" executes locally and clears Night Mode lock
            ok_norm = svc_v._emit_transcript("Hey Jarvis, normal mode", latency_ms=110, from_oww=True, oww_score=0.75)
            self.assertTrue(ok_norm["emitted"])
            self.assertTrue(ok_norm.get("localHandled"))
            self.assertFalse(night_flag["on"])
            self.assertEqual(len(handled_cmds), 1)
            self.assertFalse(svc_v.status_dict()["nightModeActive"])

            # 4. Flask REST endpoints GET/POST /api/audio/night-mode & /api/house-audio/night-mode
            svc_srv = ac.ArmoryCamService(root_dir=tmp)
            svc_srv.house_audio.denon._telnet_exec = _fake_telnet
            svc_srv.house_audio_cfg = svc_srv.house_audio.update_config({"denonEnabled": True, "denonHost": "192.168.1.15"})
            app = ac.create_app(svc_srv)
            client = app.test_client()

            g1 = client.get("/api/audio/night-mode")
            self.assertEqual(g1.status_code, 200)
            self.assertFalse(g1.get_json()["enabled"])

            p1 = client.post("/api/house-audio/night-mode", json={"enabled": True})
            self.assertEqual(p1.status_code, 200)
            self.assertTrue(p1.get_json()["enabled"])

            g2 = client.get("/api/house-audio/night-mode")
            self.assertEqual(g2.status_code, 200)
            self.assertTrue(g2.get_json()["enabled"])

            p2 = client.post("/api/audio/night-mode", json={"enabled": False})
            self.assertEqual(p2.status_code, 200)
            self.assertFalse(p2.get_json()["enabled"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_denon_remote_api_and_html(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_denon_remote_"))
        try:
            sent_cmds: list[str] = []

            def _fake_telnet(host: str, cmds: list[str], is_query: bool) -> dict[str, Any]:
                if is_query:
                    return {
                        "ok": True,
                        "host": host,
                        "responses": {
                            "PW?": "PWON",
                            "SI?": "SIMPLAY",
                            "MV?": "MV555 | MVMAX 80",
                            "MU?": "MUOFF",
                            "MS?": "MSDOLBY PL2 M | PSDCO HIGH | PSDRC AUTO | PSLFE 00 | PSBAS 46 | PSTRE 54 | PSTONE CTRL ON",
                            "PSMODE: ?": "PSMODE:CINEMA",
                            "PSDCO ?": "PSDCO HIGH",
                            "PSDRC ?": "PSDRC AUTO",
                            "PSCINEMA EQ. ?": "PSCINEMA EQ.ON",
                            "PSTONE CTRL ?": "PSTONE CTRL ON",
                            "PSBAS ?": "PSBAS 46",
                            "PSTRE ?": "PSTRE 54",
                            "CV?": "CVFL 47 | CVFR 47 | CVC 53 | CVSW 50 | CVSL 38 | CVSR 38",
                        },
                    }
                sent_cmds.extend(cmds)
                return {"ok": True, "host": host, "responses": {}}

            svc = ac.ArmoryCamService(root_dir=tmp)
            svc.house_audio.denon._telnet_exec = _fake_telnet
            svc.house_audio.denon._http_get = lambda url, _t=2.0: (200, b"<html>AUDIO Sound Mode DOLBY PL2 M Signal Dolby Digital + Format 3/2/.1 Fs 48kHz VIDEO</html>")
            svc.house_audio_cfg = svc.house_audio.update_config({"denonEnabled": True, "denonHost": "192.168.1.15"})
            svc.displays.last_denon_monitor_out = "AUTO"
            app = ac.create_app(svc)
            client = app.test_client()

            # 1. GET /denon HTML page (no range sliders that misfire on mobile scroll)
            pg = client.get("/denon")
            self.assertEqual(pg.status_code, 200)
            html = pg.get_data(as_text=True)
            for needle in ("Music 5ch", "TV / Movie", "Treadmill", "Night", "D.COMP", "Center", "Cinema EQ", 'id="pwrBtn"', 'id="volMaxLbl"', ">80<"):
                self.assertIn(needle, html)
            self.assertIn('<span id="volAbs">--</span><span id="volDb" class="vol-sub">', html)
            self.assertNotIn('type="range"', html)
            self.assertNotIn("type=range", html)
            self.assertIn("touch-action:pan-y", html.replace(" ", ""))

            # 2. GET /api/audio/denon/live parses Telnet + MVMAX + signal metadata accurately
            lv = client.get("/api/audio/denon/live")
            self.assertEqual(lv.status_code, 200)
            st = lv.get_json()
            self.assertTrue(st["ok"])
            self.assertEqual(st["power"], "ON")
            self.assertEqual(st["input"], "MPLAY")
            self.assertAlmostEqual(st["volumeDb"], -24.5, places=1)
            self.assertAlmostEqual(st["volumeMaxAbs"], 80.0, places=1)
            self.assertAlmostEqual(st["volumeMaxDb"], 0.0, places=1)
            self.assertEqual(st["activePreset"], "night")
            self.assertEqual(st["psMode"], "CINEMA")
            self.assertEqual(st["dco"], "HIGH")
            self.assertEqual(st["cinemaEq"], "ON")
            self.assertEqual(st["bassDb"], -4)
            self.assertEqual(st["trebleDb"], 4)
            self.assertAlmostEqual(st["cvDb"]["CVC"], 3.0, places=1)
            self.assertAlmostEqual(st["cvDb"]["CVSL"], -12.0, places=1)
            self.assertEqual(st["signal"], "Dolby Digital +")
            self.assertEqual(st["format"], "3/2/.1")
            self.assertEqual(st["monitorOut"], "AUTO")

            # 3. POST /api/audio/denon/cmd accepts whitelisted commands
            ok_cmd = client.post(
                "/api/audio/denon/cmd",
                json={"commands": ["MSDOLBY DIGITAL", "PSMODE:CINEMA", "PSDCO HIGH", "CVC 54", "MV55"]},
            )
            self.assertEqual(ok_cmd.status_code, 200)
            self.assertTrue(ok_cmd.get_json()["ok"])
            self.assertEqual(sent_cmds, ["MSDOLBY DIGITAL", "PSMODE:CINEMA", "PSDCO HIGH", "CVC 54", "MV55"])

            # 4. POST /api/audio/denon/cmd rejects unknown/unsafe commands with HTTP 400
            bad_cmd = client.post("/api/audio/denon/cmd", json={"commands": ["SYRESET", "MV9999"]})
            self.assertEqual(bad_cmd.status_code, 400)
            self.assertFalse(bad_cmd.get_json()["ok"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_denon_presets_mvmax_blast_guard_and_room_api(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_room_api_"))
        try:
            avr_state: dict[str, Any] = {
                "power": "ON",
                "input": "MPLAY",
                "mv": "MV76",
                "mvmax": "MVMAX 80",
                "muted": False,
                "surround": "MSDOLBY DIGITAL",
                "psMode": "CINEMA",
                "dco": "MID",
                "drc": "MID",
                "cinemaEq": "OFF",
                "toneCtrl": "ON",
                "bass": "PSBAS 48",
                "treble": "PSTRE 54",
                "cv": {"CVFL": "50", "CVFR": "50", "CVC": "54", "CVSL": "50", "CVSR": "50"},
            }
            sent_batches: list[list[str]] = []

            def _fake_telnet(host: str, cmds: list[str], is_query: bool) -> dict[str, Any]:
                if is_query:
                    cv_str = " | ".join(f"{k} {v}" for k, v in avr_state["cv"].items())
                    return {
                        "ok": True,
                        "host": host,
                        "responses": {
                            "PW?": f"PW{avr_state['power']}",
                            "SI?": f"SI{avr_state['input']}",
                            "MV?": f"{avr_state['mv']} | {avr_state['mvmax']}",
                            "MU?": "MUON" if avr_state["muted"] else "MUOFF",
                            "MS?": f"{avr_state['surround']} | PSDCO {avr_state['dco']} | PSDRC {avr_state['drc']} | {avr_state['bass']} | {avr_state['treble']} | PSTONE CTRL {avr_state['toneCtrl']}",
                            "PSMODE: ?": f"PSMODE:{avr_state['psMode']}",
                            "PSCINEMA EQ. ?": f"PSCINEMA EQ.{avr_state['cinemaEq']}",
                            "CV?": cv_str,
                        },
                    }
                sent_batches.append(list(cmds))
                for c in cmds:
                    if c.startswith("MV") and c[2:].isdigit():
                        avr_state["mv"] = c
                    elif c in ("PWON", "PWSTANDBY"):
                        avr_state["power"] = "ON" if c == "PWON" else "STANDBY"
                    elif c in ("MUON", "MUOFF"):
                        avr_state["muted"] = (c == "MUON")
                    elif c.startswith("MS"):
                        avr_state["surround"] = c
                    elif c.startswith("PSMODE:"):
                        avr_state["psMode"] = c.split(":", 1)[1]
                    elif c.startswith("PSDCO "):
                        avr_state["dco"] = c.split(None, 1)[1]
                    elif c.startswith("PSDRC "):
                        avr_state["drc"] = c.split(None, 1)[1]
                    elif c.startswith("PSBAS "):
                        avr_state["bass"] = c
                    elif c.startswith("PSTRE "):
                        avr_state["treble"] = c
                    elif c.startswith("CV") and " " in c:
                        ch, val = c.split(None, 1)
                        avr_state["cv"][ch] = val
                return {"ok": True, "host": host, "responses": {}}

            # Verify half-dB MVMAX parsing (`MVMAX 785` -> 78.5)
            p_half = ha._parse_denon_live_remote_responses({"MV?": "MV62 | MVMAX 785"})
            self.assertAlmostEqual(p_half["volumeMaxAbs"], 78.5, places=1)
            self.assertAlmostEqual(p_half["volumeMaxDb"], -1.5, places=1)

            mb_state: dict[str, Any] = {
                "lightsOn": False,
                "fanOn": False,
                "fanLevel": "Low",
                "triggerCalls": [],
                "displayCalls": [],
            }

            svc = ac.ArmoryCamService(root_dir=tmp)
            svc.house_audio.denon._telnet_exec = _fake_telnet
            svc.house_audio.denon._http_get = lambda _u, _t=2.0: (200, b"<html>AUDIO Signal Dolby Digital + Format 3/2/.1 VIDEO</html>")
            svc.house_audio_cfg = svc.house_audio.update_config({"denonEnabled": True, "denonHost": "192.168.1.15"})
            svc.displays.last_denon_monitor_out = "2"

            def _fake_mb_fetch(_url: str, _to: float) -> dict[str, Any]:
                return {
                    "directPeers": [{"id": "armory_lights", "onOff": mb_state["lightsOn"], "productName": "Smart Wi-Fi Switch"}],
                    "devices": [
                        {
                            "id": "armory_floor_fan",
                            "name": "Floor Fan",
                            "group": "Armory",
                            "levels": ["Off", "Low", "Med", "High"],
                            "state": {"on": mb_state["fanOn"], "level": mb_state["fanLevel"]},
                        }
                    ],
                }

            def _fake_mb_trigger(url: str, payload: dict[str, Any]) -> bool:
                mb_state["triggerCalls"].append((url, payload))
                if "armory-lights" in url:
                    mb_state["lightsOn"] = bool(payload.get("on"))
                elif payload.get("id") == "armory_floor_fan" and "level" in payload:
                    mb_state["fanLevel"] = str(payload["level"])
                    mb_state["fanOn"] = mb_state["fanLevel"] != "Off"
                return True

            svc._matter_fetch_fn = _fake_mb_fetch
            svc._matter_trigger_fn = _fake_mb_trigger
            svc.displays.execute = lambda target, action: (mb_state["displayCalls"].append((target, action)), {"ok": True, "target": target, "action": action, "monitorOut": "AUTO" if action == "monitor_auto" else "1"})[1]

            app = ac.create_app(svc)
            client = app.test_client()

            # 1. Initial Room state detects treadmill preset, lights, and dynamic fan
            r0 = client.get("/api/room/state")
            self.assertEqual(r0.status_code, 200)
            st0 = r0.get_json()
            self.assertTrue(st0["ok"])
            self.assertEqual(st0["audio"]["activePreset"], "treadmill")
            self.assertEqual(st0["audio"]["volumeMaxAbs"], 80.0)
            self.assertFalse(st0["lights"][0]["on"])
            self.assertEqual(st0["fans"][0]["id"], "armory_floor_fan")
            self.assertEqual(st0["fans"][0]["levels"], ["Off", "Low", "Med", "High"])

            # 2. Blast-guard: switching Treadmill (Vol 76) -> Music 5ch prepends MV65 BEFORE MSMCH STEREO
            r_music = client.post("/api/audio/denon/preset", json={"preset": "music_5ch"})
            self.assertEqual(r_music.status_code, 200)
            j_music = r_music.get_json()
            self.assertTrue(j_music["ok"])
            self.assertTrue(j_music["blastGuarded"])
            self.assertEqual(j_music["previousVolumeAbs"], 76.0)
            self.assertEqual(j_music["guardedVolumeAbs"], 65.0)
            self.assertEqual(j_music["state"]["activePreset"], "music_5ch")
            last_batch = sent_batches[-1]
            self.assertLess(last_batch.index("MV65"), last_batch.index("MSMCH STEREO"))

            # 3. Switching back to Treadmill at Vol 60 -> Music 5ch does NOT trigger blast-guard
            client.post("/api/room/action", json={"domain": "audio", "action": "volume_set", "value": 60})
            client.post("/api/audio/denon/preset", json={"preset": "treadmill"})
            r_no_bg = client.post("/api/audio/denon/preset", json={"preset": "music_5ch"})
            self.assertFalse(r_no_bg.get_json()["blastGuarded"])

            # 4. TV/Movie and Night presets via /api/room/action
            r_tv = client.post("/api/room/action", json={"domain": "audio", "action": "preset", "preset": "tv_movie"})
            self.assertEqual(r_tv.status_code, 200)
            self.assertEqual(r_tv.get_json()["room"]["audio"]["activePreset"], "tv_movie")
            r_night = client.post("/api/room/action", json={"domain": "audio", "action": "preset", "preset": "night"})
            self.assertEqual(r_night.status_code, 200)
            self.assertEqual(r_night.get_json()["room"]["audio"]["activePreset"], "night")

            # 5. Lights, Displays, and dynamic Fan actions via /api/room/action
            r_light = client.post("/api/room/action", json={"domain": "lights", "action": "on"})
            self.assertEqual(r_light.status_code, 200)
            self.assertTrue(r_light.get_json()["room"]["lights"][0]["on"])

            r_disp = client.post("/api/room/action", json={"domain": "displays", "action": "monitor_auto"})
            self.assertEqual(r_disp.status_code, 200)
            self.assertEqual(mb_state["displayCalls"][-1], ("avr", "monitor_auto"))

            r_fan = client.post("/api/room/action", json={"domain": "fans", "action": "level", "id": "armory_floor_fan", "level": "High"})
            self.assertEqual(r_fan.status_code, 200)
            self.assertEqual(r_fan.get_json()["room"]["fans"][0]["level"], "High")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


    def test_rescue_whisper_omits_prompt_echo_and_drops_low_confidence_segments(self) -> None:
        import types
        import numpy as np
        import room_voice as rv

        seen_calls: list[dict[str, object]] = []

        class _FakeWhisperModel:
            def __init__(self, segs):
                self._segs = segs

            def transcribe(self, _audio, **kwargs):
                seen_calls.append(kwargs)
                return list(self._segs), types.SimpleNamespace(language="en")

        svc = rv.RoomVoiceService(
            config=rv.RoomVoiceConfig(wake_word="hey armory", wake_engine="openwakeword"),
            allow_hardware_audio=False,
        )
        sample = np.ones(8000, dtype=np.float32) * 0.25

        # 1. from_rescue=True must omit initial_prompt and drop high-no_speech / low-logprob segments
        svc._model = _FakeWhisperModel([
            types.SimpleNamespace(text="Hey Armory, check.", no_speech_prob=0.62, avg_logprob=-0.40),
            types.SimpleNamespace(text="Hey Armory, done.", no_speech_prob=0.10, avg_logprob=-1.10),
        ])
        self.assertEqual(svc._transcribe_utterance(sample, from_rescue=True), "")
        self.assertIsNone(seen_calls[-1]["initial_prompt"])
        self.assertAlmostEqual(float(seen_calls[-1]["no_speech_threshold"]), 0.55)
        self.assertAlmostEqual(float(seen_calls[-1]["log_prob_threshold"]), -0.85)

        # 2. Confident rescue segment passes cleanly with hotwords preserved
        svc._model = _FakeWhisperModel([
            types.SimpleNamespace(text="Hey Armory, record this.", no_speech_prob=0.05, avg_logprob=-0.32),
        ])
        self.assertEqual(svc._transcribe_utterance(sample, from_rescue=True), "Hey Armory, record this.")
        self.assertIn("Hey Armory", str(seen_calls[-1]["hotwords"]))

        # 3. Normal Tier-1 OWW path keeps initial_prompt & standard thresholds
        svc._model = _FakeWhisperModel([
            types.SimpleNamespace(text="Hey Armory, done.", no_speech_prob=0.15, avg_logprob=-0.95),
        ])
        self.assertEqual(svc._transcribe_utterance(sample, from_rescue=False), "Hey Armory, done.")
        self.assertIn("Hey Armory, check.", str(seen_calls[-1]["initial_prompt"]))
        self.assertAlmostEqual(float(seen_calls[-1]["no_speech_threshold"]), 0.72)

    def test_clicker_config_sync_gesture_mapping_and_optiplex_actions(self) -> None:
        # 1. ClickerConfig defaults (300 ms hold, 280 ms tap, 30 min sleep), clamping & legacy btButton migration
        d_cfg = ac.ClickerConfig()
        self.assertEqual(d_cfg.long_press_ms, 300)
        self.assertEqual(d_cfg.multi_tap_ms, 280)
        self.assertEqual(d_cfg.sleep_min, 30)

        migrated = ac.ClickerConfig.from_dict({
            "mode": "one_button",
            "holdMs": 420,
            "doubleTapMs": 260,
            "singleAction": "record",
            "bleKeepalive": True,
            "swallowVolumeKeys": True,
        })
        self.assertEqual(migrated.long_press_ms, 420)
        self.assertEqual(migrated.multi_tap_ms, 260)
        self.assertEqual(migrated.single_action, "record")
        self.assertNotIn("bleKeepalive", migrated.to_dict())
        self.assertNotIn("swallowVolumeKeys", migrated.to_dict())

        # 2. ArmoryCamService integration, REST endpoints, immediate + wake pod sync, & gesture mapping
        tmp = Path(tempfile.mkdtemp(prefix="armory_clicker_cfg_"))
        try:
            # Pre-seed a legacy btButton config.json to prove clean migration & purge on save
            (tmp / "config.json").write_text(
                json.dumps({"btButton": {"holdMs": 450, "doubleTapMs": 360, "bleKeepalive": True}}),
                encoding="utf-8",
            )
            svc = ac.ArmoryCamService(root_dir=tmp)
            self.assertEqual(svc.clicker_cfg.long_press_ms, 450)
            self.assertEqual(svc.clicker_cfg.multi_tap_ms, 360)

            spoken: list[str] = []
            ducks: list[str] = []
            chimes = [0]
            chime_kinds: list[str] = []
            svc.voice._speak_fn = lambda txt: (spoken.append(txt), True)[1]
            svc.voice._chime_fn = lambda _k: (chimes.__setitem__(0, chimes[0] + 1), chime_kinds.append(str(_k)), True)[2]
            svc.voice._wake_duck_cbs = {
                "begin": lambda: (ducks.append("begin"), {"ducked": True})[1],
                "end": lambda: (ducks.append("end"), {"restored": True})[1],
            }
            svc.voice.sse_clients = 1
            svc.voice.context_active = True

            pushed_calls: list[tuple[str, dict[str, object]]] = []
            pod_online = [True]

            def fake_push(ip: str, payload: dict[str, object]) -> bool:
                if not pod_online[0]:
                    return False
                pushed_calls.append((ip, dict(payload)))
                return True

            svc._push_clicker_config_fn = fake_push

            app = ac.create_app(svc)
            client = app.test_client()
            html = client.get("/").get_data(as_text=True)
            self.assertIn("clickerConfigCard", html)
            self.assertNotIn("btButtonCard", html)

            # 2a. Immediate push when pod is awake
            c_res = client.post(
                "/api/clicker/config",
                json={
                    "singleAction": "record",
                    "doubleAction": "check",
                    "tripleAction": "undo",
                    "longAction": "voice",
                    "longPressMs": 300,
                    "multiTapMs": 280,
                    "sleepMin": 25,
                },
            )
            self.assertEqual(c_res.status_code, 200)
            c_json = c_res.get_json()
            self.assertTrue(c_json["ok"])
            self.assertTrue(c_json["syncedNow"])
            self.assertEqual(c_json["syncStatus"], "synced")
            self.assertEqual(c_json["config"]["longPressMs"], 300)
            self.assertEqual(c_json["config"]["sleepMin"], 25)
            self.assertEqual(len(pushed_calls), 1)
            self.assertEqual(pushed_calls[-1][1], {"long_press_ms": 300, "multi_tap_ms": 280, "sleep_min": 25})
            saved_raw = json.loads((tmp / "config.json").read_text(encoding="utf-8"))
            self.assertIn("clicker", saved_raw)
            self.assertNotIn("btButton", saved_raw)

            # 2b. Offline queue + automatic sync on next wake telemetry (and drift detection)
            pod_online[0] = False
            off_res = client.post("/api/clicker/config", json={"longPressMs": 320, "multiTapMs": 240, "sleepMin": 20}).get_json()
            self.assertTrue(off_res["ok"])
            self.assertFalse(off_res["syncedNow"])
            self.assertEqual(off_res["syncStatus"], "pending_wake")
            self.assertTrue(off_res["clickerConfig"]["cfgSyncPending"])

            pod_online[0] = True
            t_res = client.post(
                "/api/clicker/telemetry",
                json={
                    "event": "boot",
                    "source": "armoryclicker",
                    "batt_pct": 92,
                    "batt_v": 4.11,
                    "long_press_ms": 500,
                    "multi_tap_ms": 280,
                    "sleep_min": 30,
                },
            )
            self.assertEqual(t_res.status_code, 200)
            deadline = time.monotonic() + 2.0
            while len(pushed_calls) < 2 and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertEqual(len(pushed_calls), 2)
            self.assertEqual(pushed_calls[-1][1], {"long_press_ms": 320, "multi_tap_ms": 240, "sleep_min": 20})
            st_after = client.get("/api/clicker/status").get_json()
            self.assertFalse(st_after["cfgSyncPending"])
            self.assertEqual(st_after["podLongPressMs"], 320)

            # 2c. Hardware gesture mapping (singleAction="record" maps raw single -> record) + enabled=False gating
            with mock.patch.object(
                svc,
                "cut_clips_multi",
                return_value=[{"ok": True, "fileName": "Clip_CK_1.mp4", "lanUrl": "/clips/2026-11-26/Clip_CK_1.mp4"}],
            ) as m_cut:
                r1 = client.post("/api/clicker/trigger", json={"action": "check", "gesture": "single", "source": "armoryclicker"}).get_json()
                self.assertTrue(r1["ok"])
                self.assertEqual(r1["action"], "record")
                self.assertIsNotNone(svc.active_server_armed_clip())
                self.assertIn("record", chime_kinds)

                # Second tap stops & cuts clip
                r2 = client.post("/api/bt-button/trigger", json={"action": "check", "gesture": "wake_single", "source": "armoryclicker"}).get_json()
                self.assertTrue(r2["ok"])
                self.assertEqual(m_cut.call_count, 1)
                self.assertIsNone(svc.active_server_armed_clip())
                self.assertEqual(spoken[-1], "Clip saved")

                # Disabled gate ignores hardware presses cleanly
                client.post("/api/clicker/config", json={"enabled": False})
                r_ign = client.post("/api/clicker/trigger", json={"action": "record", "gesture": "single", "source": "armoryclicker"}).get_json()
                self.assertTrue(r_ign.get("ignored"))
                self.assertIsNone(svc.active_server_armed_clip())
                client.post("/api/clicker/config", json={"enabled": True})

                # UI test trigger check stops armed recording & emits done
                client.post("/api/clicker/trigger", json={"action": "record"})
                self.assertIsNotNone(svc.active_server_armed_clip())
                r_chk = client.post("/api/clicker/trigger", json={"action": "check"}).get_json()
                self.assertTrue(r_chk["ok"])
                self.assertIn("done", svc.voice._events[-1]["transcript"].lower())
                svc.clear_server_armed_clip()

            # Undo & Voice actions
            r_un = client.post("/api/clicker/trigger", json={"action": "undo"}).get_json()
            self.assertTrue(r_un["ok"])
            self.assertIn("uncheck", svc.voice._events[-1]["transcript"].lower())

            with mock.patch.object(svc.voice, "play_ready_chime", side_effect=lambda: (chimes.__setitem__(0, chimes[0] + 1), True)[1]):
                r_vx = client.post("/api/clicker/trigger", json={"action": "voice"}).get_json()
            self.assertTrue(r_vx["ok"])
            self.assertIn("begin", ducks)
            self.assertGreaterEqual(chimes[0], 1)
            self.assertGreater(svc.voice.armed_until_ms, int(time.time() * 1000) + 4000)

            # Persistence across reload
            svc_reload = ac.ArmoryCamService(root_dir=tmp)
            self.assertEqual(svc_reload.clicker_cfg.single_action, "record")
            self.assertEqual(svc_reload.clicker_cfg.long_press_ms, 320)
            self.assertEqual(svc_reload.clicker_cfg.sleep_min, 20)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_trigger_to_trigger_armed_clip_dedup_and_calibration_set_counting(self) -> None:
        from unittest import mock

        tmp = Path(tempfile.mkdtemp(prefix="armory_cam_dedup_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp, ntfy_topic="TestTopic")
            app = ac.create_app(svc)
            client = app.test_client()

            # 1. Strict trigger-to-trigger endMs on server-armed clip (no +1500ms tail)
            with mock.patch.object(ac.time, "time", return_value=1700000.0):
                svc.arm_server_clip(camera="Rack Cam")
            captured: list[tuple[int, int]] = []

            def fake_cut_multi(**kwargs):
                captured.append((int(kwargs["start_ms"]), int(kwargs["end_ms"])))
                return [{"ok": True, "fileName": "Clip_1.mp4", "lanUrl": "/clips/2026-11-26/Clip_1.mp4"}]

            with mock.patch.object(ac.time, "time", return_value=1700025.0):
                with mock.patch.object(svc, "cut_clips_multi", side_effect=fake_cut_multi):
                    clips = svc.cut_server_armed_or_recent_clip(mode="armed")
            self.assertEqual(len(clips), 1)
            self.assertEqual(captured[0], (1700000000, 1700025000))

            # 2. POST /api/clip deduplicates retries / concurrent calls with same requestId
            call_count = 0

            def slow_cut(**kwargs):
                nonlocal call_count
                call_count += 1
                return [
                    {
                        "ok": True,
                        "fileName": "Dumbbell_Curl_215830_aaaaaa.mp4",
                        "lanUrl": "/clips/2026-11-23/Dumbbell_Curl_215830_aaaaaa.mp4",
                        "camera": "Rack Cam",
                    }
                ]

            with mock.patch.object(svc, "cut_clips_multi", side_effect=slow_cut):
                payload = {
                    "sessionId": "s1",
                    "exName": "Dumbbell Curl",
                    "startMs": 1700000000,
                    "endMs": 1700040000,
                    "cameras": ["Rack Cam"],
                    "requestId": "req-dup-123",
                }
                r1 = client.post("/api/clip", json=payload)
                r2 = client.post("/api/clip", json=payload)
            self.assertEqual(r1.status_code, 200)
            self.assertEqual(r2.status_code, 200)
            self.assertEqual(call_count, 1)
            self.assertEqual(r1.get_json()["fileName"], r2.get_json()["fileName"])

            # 3. calibration_status skips dotfiles & collapses multi-cam sibling files into 1 set
            day_dir = svc.clips_root / "2026-11-23"
            day_dir.mkdir(parents=True, exist_ok=True)
            for fn in (
                ".Deadlift_143415_c2f76d.86d9ab32.vid.mp4",
                "Dumbbell_Curl_215830_aaaaaa.mp4",
                "Dumbbell_Curl_215830_bbbbbb.mp4",
                "Dumbbell_Curl_215830_cccccc.mp4",
                "Bench_Press_220100_111111.mp4",
            ):
                (day_dir / fn).write_bytes(b"mp4-bytes")
            cal = svc.calibration_status()
            self.assertEqual(cal["clipCount"], 2)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_lift_detector_v2_periodic_exit_clamp_fp_rejection_and_eq_symmetry(self) -> None:
        import math
        from server.armory_cam import lift_detector as ld

        def _mk_pose(t: float, **kw) -> ld.PoseFrame:
            defaults = dict(
                present=True, cx=0.50, cy=0.56, bw=0.25, bh=0.56,
                torso_ang=6.0, sh_y=0.38, hip_y=0.56, wrist_y=0.50,
                wrist_to_sh_y=0.60, elbow_ang=150.0, knee_ang=170.0,
                ankle_x=0.50, ankle_y=0.84, torso_len=0.18, hip_ankle_dy=0.28,
            )
            defaults.update(kw)
            return ld.PoseFrame(t=float(t), **defaults)

        # 1. Periodic seated rep set + post-set stand-up & walk-away must clamp OUT before stand-up
        frames_seated: list[ld.PoseFrame] = []
        t = 0.0
        while t <= 26.0:
            if 2.0 <= t <= 18.0:
                phase = math.sin(2.0 * math.pi * (t - 2.0) / 3.2)
                elb = 105.0 + 55.0 * phase
                wr = 0.36 + 0.14 * (-phase)
                frames_seated.append(_mk_pose(
                    t, cx=0.52, bh=0.52, sh_y=0.46, hip_y=0.66, wrist_y=wr,
                    wrist_to_sh_y=(wr - 0.46) / 0.20, elbow_ang=elb, knee_ang=88.0, torso_len=0.20,
                ))
            elif t < 2.0:
                frames_seated.append(_mk_pose(
                    t, cx=0.52, bh=0.56, sh_y=0.45, hip_y=0.66, wrist_y=0.30,
                    wrist_to_sh_y=-0.75, elbow_ang=160.0, knee_ang=88.0, torso_len=0.21,
                ))
            else:
                # Immediate stand-up & walk away after rack at t > 18.5s
                dx = min(0.28, (t - 18.5) * 0.10)
                frames_seated.append(_mk_pose(
                    t, cx=0.52 + dx, bh=0.72, sh_y=0.33, hip_y=0.53, wrist_y=0.52,
                    wrist_to_sh_y=0.95, elbow_ang=155.0, knee_ang=170.0, torso_len=0.20,
                ))
            t += 0.4
        blks_seated = ld.detect_lift_blocks_from_pose(frames_seated, clip_dur_sec=26.0, multi_block=False)
        self.assertEqual(len(blks_seated), 1)
        self.assertGreaterEqual(blks_seated[0]["repCount"], 4.0)
        self.assertLessEqual(blks_seated[0]["endSec"], 19.2)

        # 2. Single-bend plate loading walk (translate to rack side -> 1 bend -> walk back) must return []
        frames_plate: list[ld.PoseFrame] = []
        t = 0.0
        while t <= 16.0:
            if t < 4.0:
                cx = 0.50 + 0.09 * t
                tang = 5.0
            elif t <= 8.0:
                cx = 0.85
                tang = 5.0 + 40.0 * math.sin(math.pi * (t - 4.0) / 4.0)
            else:
                cx = max(0.45, 0.85 - 0.08 * (t - 8.0))
                tang = 5.0
            frames_plate.append(_mk_pose(t, cx=cx, torso_ang=tang, sh_y=0.38 + 0.002 * tang))
            t += 0.4
        self.assertEqual(ld.detect_lift_blocks_from_pose(frames_plate, clip_dur_sec=16.0, multi_block=True), [])

        # 3. Foreground camera walk (bh=0.86, moving horizontally) must return []
        frames_fg = [
            _mk_pose(k * 0.4, cx=0.20 + 0.04 * k, bh=0.86, bw=0.36, elbow_ang=100.0 + 40.0 * math.sin(k))
            for k in range(25)
        ]
        self.assertEqual(ld.detect_lift_blocks_from_pose(frames_fg, clip_dur_sec=10.0, multi_block=True), [])

        # 4. Pre-unrack <-> rack grayscale bar symmetry snaps IN & OUT cleanly around lifted window
        # Bar visible at side bands (x=0..45, 115..160) resting at y=60 before t=6s and back at y=60 after t=20s; moved to y=95 during t=6..20s
        frames_squat: list[ld.PoseFrame] = []
        grays_squat: list[np.ndarray] = []
        t = 0.0
        while t <= 26.0:
            is_unracked = 6.0 <= t <= 20.0
            if 8.0 <= t <= 18.0:
                ph = 0.5 - 0.5 * math.cos(2.0 * math.pi * (t - 8.0) / 3.3)
                kn = 170.0 - 85.0 * ph
                sh = 0.36 + 0.14 * ph
                bh = 0.54 - 0.16 * ph
                hip = 0.52 + 0.12 * ph
            else:
                kn, sh, bh, hip = 170.0, 0.36, 0.54, 0.52
            if t < 2.0 or t > 22.0:
                cx, w2s, bh_cur = (0.58 if t > 22.0 else 0.50), (0.80 if t > 22.0 else 0.15), 0.72
            else:
                cx, w2s, bh_cur = 0.50, 0.12, bh
            frames_squat.append(_mk_pose(
                t, cx=cx, bh=bh_cur, sh_y=sh, hip_y=hip, wrist_y=sh + 0.02,
                wrist_to_sh_y=w2s, knee_ang=kn, elbow_ang=55.0,
            ))
            img = np.full((180, 160), 40, dtype=np.uint8)
            bar_y = 95 if is_unracked else 52
            cv2.rectangle(img, (10, bar_y - 14), (42, bar_y + 14), 220, -1)
            cv2.rectangle(img, (118, bar_y - 14), (150, bar_y + 14), 220, -1)
            grays_squat.append(cv2.GaussianBlur(img, (5, 5), 0))
            t += 0.4

        blks_sq = ld.detect_lift_blocks_from_pose(
            frames_squat, clip_dur_sec=26.0, multi_block=False, frames_gray=grays_squat
        )
        self.assertEqual(len(blks_sq), 1)
        self.assertTrue(blks_sq[0]["eqSignal"])
        self.assertGreaterEqual(blks_sq[0]["startSec"], 4.0)
        self.assertLessEqual(blks_sq[0]["startSec"], 7.5)
        self.assertLessEqual(blks_sq[0]["endSec"], 21.5)

    def test_bar_tracker_25fps_bounds_negative_control_and_marker(self) -> None:
        import math
        from unittest import mock
        from server.armory_cam import bar_tracker as bt

        tmp = Path(tempfile.mkdtemp(prefix="armory_bar_tracker_"))
        try:
            ff = ac.resolve_tool_bin("ffmpeg", "ARMORY_CAM_FFMPEG")

            def _write_mp4_frames(out_path: Path, frames_bgr: list[np.ndarray], fps: float = 25.0) -> None:
                h, w = frames_bgr[0].shape[:2]
                raw_bytes = b"".join(fr.tobytes() for fr in frames_bgr)
                subprocess.run(
                    [
                        ff, "-y", "-hide_banner", "-loglevel", "error",
                        "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}", "-r", f"{fps:.2f}", "-i", "-",
                        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "16", "-pix_fmt", "yuv420p", str(out_path),
                    ],
                    input=raw_bytes,
                    check=True,
                )

            w, h, fps = 320, 240, 25.0

            # 1. Bare-steel textured plate moving 5 full vertical cycles from 8.0s..22.0s inside rack_barbell ROI
            frames_bar: list[np.ndarray] = []
            y_base = 100
            for fi in range(int(30.0 * fps)):
                t = fi / fps
                fr = np.full((h, w, 3), 28, dtype=np.uint8)
                cv2.line(fr, (20, 30), (20, 220), (85, 85, 85), 2)
                if 8.0 <= t <= 22.0:
                    ph = 0.5 - 0.5 * math.cos(2.0 * math.pi * (t - 8.0) / 2.8)
                    cy = int(round(y_base + 78.0 * ph))
                else:
                    cy = y_base
                cv2.rectangle(fr, (24, cy - 22), (76, cy + 22), (175, 175, 175), -1)
                cv2.line(fr, (26, cy), (74, cy), (55, 55, 55), 3)
                cv2.circle(fr, (50, cy), 8, (230, 230, 230), -1)
                frames_bar.append(fr)

            p_bar = tmp / "bar.mp4"
            _write_mp4_frames(p_bar, frames_bar, fps=fps)
            res_bar = bt.detect_bar_lift_bounds(p_bar, station="rack_barbell", pre_pad_sec=0.25, post_pad_sec=0.25)
            self.assertIsNotNone(res_bar)
            self.assertFalse(res_bar["markerUsed"])
            self.assertGreaterEqual(res_bar["repCount"], 4.0)
            self.assertAlmostEqual(res_bar["firstMoveSec"], 8.0, delta=0.25)
            self.assertAlmostEqual(res_bar["lastMoveSec"], 22.0, delta=0.25)
            self.assertAlmostEqual(res_bar["startSec"], 7.75, delta=0.25)
            self.assertAlmostEqual(res_bar["endSec"], 22.25, delta=0.25)

            # 2. Negative control: single plate-loading bump inside ROI -> must return None
            frames_neg: list[np.ndarray] = []
            for fi in range(int(16.0 * fps)):
                t = fi / fps
                fr = np.full((h, w, 3), 28, dtype=np.uint8)
                dx = int(round(28.0 * math.sin(math.pi * (t - 6.0) / 1.4))) if 6.0 <= t <= 7.4 else 0
                cv2.rectangle(fr, (32 + dx, 110), (72 + dx, 150), (175, 175, 175), -1)
                frames_neg.append(fr)
            p_neg = tmp / "neg_plate.mp4"
            _write_mp4_frames(p_neg, frames_neg, fps=fps)
            self.assertIsNone(bt.detect_bar_lift_bounds(p_neg, station="rack_barbell"))

            # 3. High-contrast neon magenta sleeve marker auto-lock -> markerUsed=True & +/- 0.20s precision
            frames_mk: list[np.ndarray] = []
            for fi in range(int(26.0 * fps)):
                t = fi / fps
                fr = np.full((h, w, 3), 30, dtype=np.uint8)
                if 6.0 <= t <= 18.0:
                    ph = 0.5 - 0.5 * math.cos(2.0 * math.pi * (t - 6.0) / 2.4)
                    cy = int(round(90.0 + 70.0 * ph))
                else:
                    cy = 90
                cv2.circle(fr, (52, cy), 12, (210, 40, 235), -1)
                frames_mk.append(fr)
            p_mk = tmp / "marker.mp4"
            _write_mp4_frames(p_mk, frames_mk, fps=fps)
            res_mk = bt.detect_bar_lift_bounds(p_mk, station="rack_barbell", pre_pad_sec=0.25, post_pad_sec=0.25)
            self.assertIsNotNone(res_mk)
            self.assertTrue(res_mk["markerUsed"])
            self.assertGreaterEqual(res_mk["repCount"], 4.0)
            self.assertAlmostEqual(res_mk["firstMoveSec"], 6.0, delta=0.20)
            self.assertAlmostEqual(res_mk["lastMoveSec"], 18.0, delta=0.20)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_bar_tracker_multi_set_extraction_ignores_clutter(self) -> None:
        import math
        from unittest import mock
        from server.armory_cam import bar_tracker as bt

        tmp = Path(tempfile.mkdtemp(prefix="bar_trk_l2_"))
        try:
            ff = ac.resolve_tool_bin("ffmpeg", "ARMORY_CAM_FFMPEG")
            fps = 25.0
            w, h = 320, 240
            dur_s = 36.0
            frames: list[np.ndarray] = []
            # Set 1: 4.0..12.0s (4 reps @ 2s/rep); Clutter bump at 16.0..17.6s; Set 2: 22.0..30.0s (4 reps)
            for fi in range(int(dur_s * fps)):
                t = fi / fps
                fr = np.full((h, w, 3), 28, dtype=np.uint8)
                cv2.line(fr, (20, 30), (20, 220), (85, 85, 85), 2)
                if 4.0 <= t <= 12.0:
                    ph = 0.5 - 0.5 * math.cos(2.0 * math.pi * (t - 4.0) / 2.0)
                    cy = int(round(75.0 + 70.0 * ph))
                elif 22.0 <= t <= 30.0:
                    ph = 0.5 - 0.5 * math.cos(2.0 * math.pi * (t - 22.0) / 2.0)
                    cy = int(round(75.0 + 70.0 * ph))
                elif 16.0 <= t <= 17.6:
                    ph = 0.5 - 0.5 * math.cos(2.0 * math.pi * (t - 16.0) / 1.6)
                    cy = int(round(75.0 + 60.0 * ph))
                else:
                    cy = 75
                cv2.rectangle(fr, (24, cy - 22), (76, cy + 22), (175, 175, 175), -1)
                cv2.line(fr, (26, cy), (74, cy), (55, 55, 55), 3)
                cv2.circle(fr, (50, cy), 8, (230, 230, 230), -1)
                frames.append(fr)

            p_multi = tmp / "multi_2sets.mp4"
            raw_bytes = b"".join(fr.tobytes() for fr in frames)
            subprocess.run(
                [
                    ff, "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}", "-r", f"{fps:.2f}", "-i", "-",
                    "-c:v", "libx264", "-preset", "ultrafast", "-crf", "16", "-pix_fmt", "yuv420p", str(p_multi),
                ],
                input=raw_bytes,
                check=True,
            )
            res = bt.detect_bar_lifts_multi(p_multi, station="rack_barbell", pre_pad_sec=0.25, post_pad_sec=0.25)
            lifts = res["lifts"]
            self.assertEqual(len(lifts), 2)
            self.assertAlmostEqual(lifts[0]["firstMoveSec"], 4.0, delta=0.35)
            self.assertAlmostEqual(lifts[0]["lastMoveSec"], 12.0, delta=0.35)
            self.assertAlmostEqual(lifts[1]["firstMoveSec"], 22.0, delta=0.35)
            self.assertAlmostEqual(lifts[1]["lastMoveSec"], 30.0, delta=0.35)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_bar_tracker_smith_pullup_veto_rejects_overhead_hang(self) -> None:
        from types import SimpleNamespace
        from unittest import mock
        from server.armory_cam import bar_tracker as bt

        tmp = Path(tempfile.mkdtemp(prefix="bar_trk_veto_"))
        try:
            ff = ac.resolve_tool_bin("ffmpeg", "ARMORY_CAM_FFMPEG")
            w, h, fps = 320, 240, 25.0
            frames = [np.full((h, w, 3), 24, dtype=np.uint8) for _ in range(int(8.0 * fps))]
            p_vid = tmp / "sample.mp4"
            subprocess.run(
                [
                    ff, "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}", "-r", f"{fps:.2f}", "-i", "-",
                    "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18", "-pix_fmt", "yuv420p", str(p_vid),
                ],
                input=b"".join(fr.tobytes() for fr in frames),
                check=True,
            )

            def _fake_model(wrist_y_px: float):
                class _Tensor:
                    def __init__(self, arr: np.ndarray) -> None:
                        self._arr = arr
                    def __len__(self) -> int:
                        return len(self._arr)
                    def cpu(self):
                        return self
                    def numpy(self) -> np.ndarray:
                        return self._arr

                kpts = np.zeros((1, 17, 2), dtype=np.float32)
                kpts[0, 9] = [150.0, wrist_y_px]
                kpts[0, 10] = [170.0, wrist_y_px]
                conf = np.ones((1, 17), dtype=np.float32) * 0.9
                box = np.array([[100.0, 20.0, 220.0, 220.0]], dtype=np.float32)
                res = SimpleNamespace(
                    keypoints=SimpleNamespace(xy=_Tensor(kpts), conf=_Tensor(conf)),
                    boxes=SimpleNamespace(xyxy=_Tensor(box)),
                )
                return SimpleNamespace(predict=lambda *_a, **_kw: [res])

            with mock.patch.object(bt, "_get_pose_veto_model", return_value=(_fake_model(0.11 * h), "cpu")):
                self.assertTrue(bt._is_overhead_pullup_veto(p_vid, 0.0, 7.0))
            with mock.patch.object(bt, "_get_pose_veto_model", return_value=(_fake_model(0.35 * h), "cpu")):
                self.assertFalse(bt._is_overhead_pullup_veto(p_vid, 0.0, 7.0))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_ble_manual_wake_preserves_denon_duck_and_silent_cancel_disarms(self) -> None:
        from unittest import mock

        state = {"vol": -10.0, "cmds": [], "cube_plays": 0}

        def fake_denon(url: str, _to: float) -> tuple[int, bytes]:
            if "formMainZone_MainZoneXmlStatus.xml" in url:
                xml = (
                    f"<item><Power><value>ON</value></Power><InputFuncSelect><value>MPLAY</value></InputFuncSelect>"
                    f"<MasterVolume><value>{state['vol']:.1f}</value></MasterVolume>"
                    f"<Mute><value>off</value></Mute><SurrMode><value>MULTI CH STEREO</value></SurrMode></item>"
                )
                return 200, xml.encode("utf-8")
            if "formiPhoneAppDirect.xml?" in url:
                cmd = url.split("?", 1)[1]
                state["cmds"].append(cmd)
                if cmd.startswith("MV"):
                    raw = cmd[2:]
                    val = float(raw[:2]) + (0.5 if len(raw) == 3 and raw[2] == "5" else 0.0)
                    state["vol"] = val - 80.0
                return 200, b""
            return 404, b""

        def fake_cube_get(url: str, _to: float) -> tuple[int, bytes]:
            if "/health" in url:
                return 200, b'{"ok":true}'
            return 404, b""

        def fake_cube_post(url: str, _body: bytes, _hdrs: dict[str, str] | None, _to: float) -> tuple[int, bytes]:
            if "/play" in url:
                state["cube_plays"] += 1
                return 200, b'{"ok":true}'
            return 404, b""

        tmp = Path(tempfile.mkdtemp(prefix="armory_ble_duck_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp)
            svc.house_audio.update_config({
                "denonEnabled": True,
                "denonHost": "192.168.1.15",
                "denonDuckEnabled": True,
                "denonDuckMode": "proportional",
                "denonDuckThresholdDb": -35.0,
                "denonDuckMaxDropDb": 24.0,
                "denonDuckSpanDb": 30.0,
                "denonDuckExponent": 1.55,
                "denonDuckFloorDb": -35.0,
                "denonOutputDuckMode": "off",
                "cubeEnabled": True,
                "cubeHost": "192.168.1.151",
                "outputRoute": "auto",
            })
            svc.house_audio.denon._http_get = fake_denon
            svc.house_audio.denon._sleep = lambda _s: None
            svc.house_audio.cube._http_get = fake_cube_get
            svc.house_audio.cube._http_post = fake_cube_post

            spoken: list[str] = []
            svc.voice._speak_fn = lambda txt: (spoken.append(txt), True)[1]
            svc.voice.sse_clients = 1
            svc.voice.context_active = True
            stream = svc.voice.subscribe_sse()
            _init_frame = next(stream)

            # 1. BLE long-press triggers manual_wake: Denon ducks -18 dB (-10 -> -28 dB), ready_chime plays on Cube,
            #    and Denon MUST stay ducked at -28.0 dB (even though denonOutputDuckMode == "off")!
            res_mw = svc.execute_clicker_action("voice", {"gesture": "hold"})
            self.assertTrue(res_mw["ok"])
            self.assertTrue(res_mw["ducked"])
            self.assertEqual(state["cube_plays"], 1)
            self.assertAlmostEqual(state["vol"], -28.0)
            self.assertGreater(svc.voice.armed_until_ms, int(time.time() * 1000) + 3000)
            _wake_frame = next(stream)

            # 2. Saying "nevermind" (or "Hey Jarvis, cancel") while armed MUST silently disarm,
            #    immediately restore Denon back to -10.0 dB, emit SSE disarm frame, and NEVER speak/chime!
            res_cancel = svc.voice._emit_transcript("nevermind", latency_ms=42)
            self.assertTrue(res_cancel["localHandled"])
            self.assertTrue(res_cancel["cancelled"])
            self.assertFalse(res_cancel["emitted"])
            self.assertEqual(res_cancel["ackText"], "")
            self.assertEqual(svc.voice.armed_until_ms, 0)
            self.assertEqual(spoken, [])
            disarm_frame = next(stream).decode("utf-8")
            self.assertIn('"type":"disarm"', disarm_frame)

            # Release runs on local_cmd_pool or thread; wait briefly for async restore
            deadline = time.monotonic() + 2.0
            while abs(state["vol"] - (-10.0)) > 0.1 and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertAlmostEqual(state["vol"], -10.0)

            # 3. BLE long-press again -> timeout release restores Denon back to -10.0 dB identically to Hey Jarvis
            svc.voice.update_config({"wakeWord": "hey jarvis", "wakeEngine": "openwakeword"})
            cfg_frame = next(stream).decode("utf-8")
            self.assertIn('"type":"status"', cfg_frame)
            self.assertIn('"wakeWord":"hey jarvis"', cfg_frame)
            self.assertIn('"wakeEngine":"openwakeword"', cfg_frame)
            res_mw2 = svc.execute_clicker_action("voice", {"gesture": "hold"})
            self.assertTrue(res_mw2["ducked"])
            self.assertAlmostEqual(state["vol"], -28.0)
            _wake_frame2 = next(stream)

            res_cancel2 = svc.voice._emit_transcript("Hey Jarvis, cancel", latency_ms=35, from_oww=True)
            self.assertTrue(res_cancel2["cancelled"])
            self.assertEqual(spoken, [])
            disarm_frame2 = next(stream).decode("utf-8")
            self.assertIn('"type":"disarm"', disarm_frame2)
            deadline = time.monotonic() + 2.0
            while abs(state["vol"] - (-10.0)) > 0.1 and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertAlmostEqual(state["vol"], -10.0)
            stream.close()
        finally:
            svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_thumb_store_adaptive_virtual_views_and_activity_gated_audio(self) -> None:
        import base64 as _b64
        import sqlite3 as _sq
        try:
            from server.armory_cam.room_audio import RoomAudioRecorder
            from server.armory_cam.thumb_store import ThumbStore
        except ImportError:
            from room_audio import RoomAudioRecorder
            from thumb_store import ThumbStore

        tmp = Path(tempfile.mkdtemp(prefix="armory_eff_"))
        svc = ac.ArmoryCamService(root_dir=tmp)
        try:
            app = ac.create_app(svc)
            client = app.test_client()
            # 1 physical camera + 1 virtual defished crop camera sharing sourceSlug='rack_cam'
            client.post(
                "/api/config",
                json={
                    "cameras": [
                        {"name": "Rack Cam", "slug": "rack_cam", "rtspUrl": "", "enabled": True, "defish": False},
                        {
                            "name": "Fly Machine Cam",
                            "slug": "fly_machine_cam",
                            "rtspUrl": "",
                            "enabled": True,
                            "sourceSlug": "rack_cam",
                            "crop": [0.0, 0.25, 0.45, 0.90],
                            "tilt": -1.0,
                            "defish": True,
                        },
                    ]
                },
            )
            ff = shutil.which("ffmpeg") or svc.ffmpeg
            rack_cfg = svc._find_camera("Rack Cam")
            assert rack_cfg is not None
            ring_dir = svc.ring_root / "rack_cam"
            ring_dir.mkdir(parents=True, exist_ok=True)
            svc.recording = True
            svc.paused = False
            svc.active_session_id = "sess_eff"

            base_ms = int(datetime(2026, 11, 28, 10, 0, 0).timestamp() * 1000)
            # Segments at +0s (blue), +2s (blue static -> deduped), +10s (red changed -> saved), +75s (red >=60s heartbeat -> saved)
            specs = [
                (0, "color=c=blue:s=640x360:r=20:d=2"),
                (2000, "color=c=blue:s=640x360:r=20:d=2"),
                (10000, "color=c=red:s=640x360:r=20:d=2"),
                (75000, "color=c=red:s=640x360:r=20:d=2"),
            ]
            for off_ms, src_expr in specs:
                seg_dt = datetime.fromtimestamp((base_ms + off_ms) / 1000.0)
                seg_path = ring_dir / f"seg_{seg_dt.strftime('%Y%m%d_%H%M%S')}.ts"
                subprocess.run(
                    [
                        ff, "-y", "-hide_banner", "-loglevel", "error",
                        "-f", "lavfi", "-i", src_expr,
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-f", "mpegts", str(seg_path),
                    ],
                    check=True,
                )
                old_t = time.time() - 5.0
                os.utime(seg_path, (old_t, old_t))

            svc._ingest_closed_segments(rack_cfg, time.time(), compute_energy=True)

            db_path = svc.thumbs_root / "2026-11-28.db"
            self.assertTrue(db_path.is_file())
            with _sq.connect(str(db_path)) as con:
                rows = con.execute("SELECT cam_slug, seg_stem FROM thumbs ORDER BY ts_ms ASC").fetchall()
            # Exactly 3 rows saved (0s, 10s visual diff, 75s heartbeat) and 0 rows for virtual fly_machine_cam
            self.assertEqual(len(rows), 3)
            self.assertTrue(all(r[0] == "rack_cam" for r in rows))

            # Virtual camera pack serves valid JPEGs from parent rack_cam SQLite row with zero extra DB rows
            vpack = svc.tape_frame_pack("Fly Machine Cam", "sess_eff", count=4)
            self.assertTrue(vpack["ok"])
            self.assertEqual(len(vpack["frames"]), 4)
            for fr in vpack["frames"]:
                self.assertTrue(_b64.b64decode(fr["jpg"]).startswith(b"\xff\xd8"))
            with _sq.connect(str(db_path)) as con:
                rows_after = con.execute("SELECT COUNT(*) FROM thumbs").fetchone()[0]
            self.assertEqual(rows_after, 3)

            # ThumbStore.prune() deletes expired daily DBs cleanly
            old_ts_ms = int(datetime(2026, 11, 1, 12, 0, 0).timestamp() * 1000)
            svc.thumb_store.put("rack_cam", "raw720", "seg_20261101_120000", old_ts_ms, b"\xff\xd8old")
            self.assertTrue((svc.thumbs_root / "2026-11-01.db").is_file())
            svc.thumb_store.prune(14, datetime(2026, 11, 28, 12, 0, 0).timestamp())
            self.assertFalse((svc.thumbs_root / "2026-11-01.db").is_file())
            self.assertTrue(db_path.is_file())

            # Activity-gated 60s RoomAudioRecorder: idle writes 0 files, active backfills pre-roll & writes aud_*.m4a
            aud_root = tmp / "aud_gated_test"
            rec = RoomAudioRecorder(
                aud_root,
                ffmpeg_bin=ff,
                segment_sec=60.0,
                ram_tail_sec=75.0,
                activity_gated=True,
                pre_roll_sec=5.0,
            )
            rec.start()
            try:
                sr = 16_000
                t_arr = np.linspace(0.0, 2.0, sr * 2, endpoint=False, dtype=np.float32)
                pcm2s_quiet = 0.003 * np.sin(2.0 * np.pi * 330.0 * t_arr)
                pcm2s_active = 0.1 * np.sin(2.0 * np.pi * 330.0 * t_arr)
                t_base = datetime(2026, 11, 28, 11, 0, 0).timestamp()
                # Push 6s quiet ambient noise -> 0 disk files
                for k in range(3):
                    rec.push_pcm(pcm2s_quiet, sr, wall_end_s=t_base + (k + 1) * 2.0)
                flushed_idle = rec.flush_now(blocking=True)
                self.assertIsNone(flushed_idle)
                self.assertEqual(list((aud_root / "audio_tapes").rglob("*.m4a")), [])

                # Mark activity -> pre-roll from RAM tail + active audio flushes cleanly
                rec.mark_activity(hold_sec=30.0, now_s=t_base + 7.0)
                rec.push_pcm(pcm2s_active, sr, wall_end_s=t_base + 8.0)
                flushed_act = rec.flush_now(blocking=True)
                self.assertIsNotNone(flushed_act)
                self.assertTrue(flushed_act.is_file())
                # Pre-roll captured earlier than t_base+6s (t_base+2..8s)
                self.assertTrue(rec.has_audio(int((t_base + 3.0) * 1000), int((t_base + 7.5) * 1000)))
                ext_out = aud_root / "extracted.m4a"
                self.assertTrue(rec.extract_window_m4a(int((t_base + 3.0) * 1000), int((t_base + 7.5) * 1000), ext_out, apply_sync_offset=False))
                self.assertTrue(ext_out.is_file() and ext_out.stat().st_size > 200)
            finally:
                rec.stop()
        finally:
            svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_workout_only_standby_ram_ingest_and_audio_rollover_non_overlap(self) -> None:
        import sqlite3 as _sq
        try:
            from server.armory_cam.room_audio import RoomAudioRecorder
        except ImportError:
            from room_audio import RoomAudioRecorder

        tmp = Path(tempfile.mkdtemp(prefix="armory_standby_"))
        svc = ac.ArmoryCamService(root_dir=tmp)
        try:
            app = ac.create_app(svc)
            client = app.test_client()
            client.post(
                "/api/config",
                json={
                    "motionRecord247": False,
                    "cameras": [
                        {"name": "Rack Cam", "slug": "rack_cam", "rtspUrl": "", "enabled": True, "defish": False},
                    ],
                },
            )
            # 1. Idle in workout-only mode -> cameras NOT needed (standby=True)
            self.assertFalse(svc.motion_record_247)
            self.assertFalse(svc._cameras_needed_locked())
            st_idle = client.get("/api/status").get_json()
            self.assertFalse(st_idle["motionRecord247"])
            self.assertTrue(st_idle["cameras"][0]["standby"])

            # 2. Live workout start -> cameras needed; stop + grace expiry -> standby returns
            svc.start_session("sess_live_w", "Upper 1")
            self.assertTrue(svc._cameras_needed_locked())
            svc.stop_session("sess_live_w")
            self.assertTrue(svc._cameras_needed_locked())  # 8s stop grace active
            self.assertFalse(svc._cameras_needed_locked(now_mono=time.monotonic() + 10.0))

            # 3. wake_cameras() keeps cameras alive temporarily then expires cleanly
            svc._camera_stop_grace_until_mono = 0.0
            svc.wake_cameras(hold_sec=2.0)
            self.assertTrue(svc._cameras_needed_locked())
            self.assertFalse(svc._cameras_needed_locked(now_mono=time.monotonic() + 5.0))

            # 4. LiveStreamHub RAM frame sampling avoids 2nd OpenCV H.264 decode in _ingest_closed_segments
            import cv2 as _cv2
            rack_cfg = svc._find_camera("Rack Cam")
            assert rack_cfg is not None
            svc.start_session("sess_ram_ingest", "Lower 1")
            seg_dt = datetime.fromtimestamp(time.time() - 10.0)
            seg_ms = int(seg_dt.replace(microsecond=0).timestamp() * 1000)
            seg_path = svc.ring_root / "rack_cam" / f"seg_{seg_dt.strftime('%Y%m%d_%H%M%S')}.ts"
            seg_path.parent.mkdir(parents=True, exist_ok=True)
            # Dummy non-video bytes >1024B: ONLY succeeds if RAM frames are used instead of VideoCapture
            seg_path.write_bytes(b"DUMMY_TS_HEADER_" * 120)
            old_t = time.time() - 5.0
            os.utime(seg_path, (old_t, old_t))

            ch = svc.live_hub.get_channel("rack_cam")
            for k in range(3):
                img = np.zeros((180, 320, 3), dtype=np.uint8)
                _cv2.rectangle(img, (20 + k * 50, 30), (80 + k * 50, 140), (0, 255, 120), -1)
                ok_j, buf = _cv2.imencode(".jpg", img)
                self.assertTrue(ok_j)
                with ch.cond:
                    ch.recent_samples.append((seg_ms + k * 600, buf.tobytes()))
            sampled = svc.live_hub.sample_frames_for_window("rack_cam", seg_ms, seg_ms + 2000, max_frames=4)
            self.assertEqual(len(sampled), 3)

            svc._ingest_closed_segments(rack_cfg, time.time(), compute_energy=True)
            day_str = seg_dt.strftime("%Y-%m-%d")
            db_path = svc.thumbs_root / f"{day_str}.db"
            self.assertTrue(db_path.is_file())
            with _sq.connect(str(db_path)) as con:
                row = con.execute(
                    "SELECT crop_key, seg_stem FROM thumbs WHERE cam_slug='rack_cam' AND seg_stem=?",
                    (seg_path.stem,),
                ).fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row[0], "raw720")

            # 5. RoomAudioRecorder continuous rollover does NOT re-grab pre_roll_sec on chunk 2
            ff = shutil.which("ffmpeg") or svc.ffmpeg
            aud_root = tmp / "aud_rollover"
            rec = RoomAudioRecorder(
                aud_root,
                ffmpeg_bin=ff,
                segment_sec=4.0,
                ram_tail_sec=20.0,
                activity_gated=True,
                pre_roll_sec=2.0,
                mic_active_rms=0.04,
            )
            rec.start()
            try:
                sr = 16_000
                t_arr = np.linspace(0.0, 2.0, sr * 2, endpoint=False, dtype=np.float32)
                pcm_quiet = 0.003 * np.sin(2.0 * np.pi * 220.0 * t_arr)
                pcm_loud = 0.12 * np.sin(2.0 * np.pi * 440.0 * t_arr)
                t0 = datetime(2026, 11, 28, 14, 0, 0).timestamp()
                # 4s quiet pre-roll
                rec.push_pcm(pcm_quiet, sr, wall_end_s=t0 + 2.0)
                rec.push_pcm(pcm_quiet, sr, wall_end_s=t0 + 4.0)
                # 10s continuous loud audio -> triggers rollover at ~4s and ~8s
                for k in range(5):
                    rec.push_pcm(pcm_loud, sr, wall_end_s=t0 + 6.0 + k * 2.0)
                rec.flush_now(blocking=True)
            finally:
                rec.stop()

            m4as = sorted((aud_root / "audio_tapes").rglob("aud_*.m4a"))
            self.assertGreaterEqual(len(m4as), 2)
            bounds = []
            for p_m in m4as:
                parts = p_m.stem.split("_")
                bounds.append((int(parts[1]), int(parts[2])))
            bounds.sort()
            # Chunk 1 includes 2s pre-roll (starts <= t0+4s); Chunk 2 MUST NOT overlap Chunk 1!
            self.assertLessEqual(bounds[0][0], int((t0 + 3.0) * 1000))
            for i in range(1, len(bounds)):
                self.assertGreaterEqual(bounds[i][0], bounds[i - 1][1] - 100)
        finally:
            svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_room_audio_drops_sub_500ms_slivers(self) -> None:
        ff = ac.resolve_tool_bin("ffmpeg", "ARMORY_CAM_FFMPEG")
        if not shutil.which(ff) and not Path(ff).is_file():
            self.skipTest("ffmpeg unavailable")
        tmp = Path(tempfile.mkdtemp(prefix="armory_aud_sliver_"))
        try:
            rec = ra.RoomAudioRecorder(
                tmp,
                ffmpeg_bin=ff,
                segment_sec=2.0,
                ram_tail_sec=15.0,
                activity_gated=True,
                pre_roll_sec=0.0,
                mic_active_rms=0.04,
                min_segment_ms=500,
            )
            rec.start()
            try:
                sr = 16_000
                t_1s = np.linspace(0.0, 1.0, sr, endpoint=False, dtype=np.float32)
                t_32ms = np.linspace(0.0, 0.032, int(sr * 0.032), endpoint=False, dtype=np.float32)
                loud_1s = 0.15 * np.sin(2.0 * np.pi * 440.0 * t_1s)
                loud_32ms = 0.15 * np.sin(2.0 * np.pi * 440.0 * t_32ms)
                quiet_1s = 0.002 * np.sin(2.0 * np.pi * 220.0 * t_1s)
                ref_1s = 0.05 * np.sin(2.0 * np.pi * 330.0 * t_1s)
                ref_32ms = 0.05 * np.sin(2.0 * np.pi * 330.0 * t_32ms)
                ref_quiet_1s = np.zeros(sr, dtype=np.float32)

                t0 = datetime(2026, 11, 28, 16, 0, 0).timestamp()
                # Push 2.0s active mic + 2.0s active ref -> rolls over one full >=2s segment each
                rec.push_pcm(loud_1s, sr, wall_end_s=t0 + 1.0)
                rec.push_pcm(loud_1s, sr, wall_end_s=t0 + 2.0)
                rec.push_ref_pcm(ref_1s, sr, wall_end_s=t0 + 1.0)
                rec.push_ref_pcm(ref_1s, sr, wall_end_s=t0 + 2.0)

                # Push a single 32ms trailing sliver right after rollover
                rec.push_pcm(loud_32ms, sr, wall_end_s=t0 + 2.032)
                rec.push_ref_pcm(ref_32ms, sr, wall_end_s=t0 + 2.032)

                # Advance wall clock past activity_hold (45s) & ref_hold (3s) so gating expires
                rec.push_ref_pcm(ref_quiet_1s, sr, wall_end_s=t0 + 6.0)
                rec.push_pcm(quiet_1s, sr, wall_end_s=t0 + 60.0)
                time.sleep(0.6)
            finally:
                rec.stop()

            all_m4a = sorted((tmp / "audio_tapes").rglob("*.m4a"))
            aud_files = [p for p in all_m4a if p.name.startswith("aud_")]
            ref_files = [p for p in all_m4a if p.name.startswith("ref_")]
            self.assertEqual(len(aud_files), 1, f"Expected 1 full aud segment (no sliver): {aud_files}")
            self.assertEqual(len(ref_files), 1, f"Expected 1 full ref segment (no sliver): {ref_files}")
            for p_m in all_m4a:
                parts = p_m.stem.split("_")
                self.assertGreaterEqual(int(parts[2]) - int(parts[1]), 500, f"Sliver leaked to disk: {p_m}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_remote_mic_hpf130_dsp_lifting_prompt_vad_and_low_battery_alert(self) -> None:
        import armory_cam_server as acs
        import room_voice as rv

        sr = 16_000
        # 1. prepare_remote_mic_audio strips 55 Hz bass while leveling quiet 450 Hz voice cleanly
        t1 = np.linspace(0.0, 1.5, int(1.5 * sr), endpoint=False, dtype=np.float32)
        sub_bass = 0.40 * np.sin(2.0 * np.pi * 55.0 * t1)
        sub_out = rv.prepare_remote_mic_audio(sub_bass)
        self.assertLess(float(np.sqrt(np.mean(sub_out * sub_out))), 0.02)

        quiet_vox = 0.03 * np.sin(2.0 * np.pi * 450.0 * t1)
        vox_out = rv.prepare_remote_mic_audio(quiet_vox)
        vox_rms = float(np.sqrt(np.mean(vox_out * vox_out)))
        self.assertGreater(vox_rms, 0.08)
        self.assertLessEqual(float(np.max(np.abs(vox_out))), 0.91)

        # 2. build_remote_mic_prompt strips TV/guest clutter while keeping lifting grammar & active exercise
        prompt, hotwords = rv.build_remote_mic_prompt(
            "hey jarvis",
            ["Incline Dumbbell Press", "SmartSpin TV", "Matt just got here", "Ryder is here", "Jared and Mark"],
        )
        self.assertIn("225 for 10", prompt)
        self.assertIn("Incline Dumbbell Press", prompt)
        self.assertIn("Incline Dumbbell Press", hotwords)
        for blocked in ("SmartSpin", "Matt", "Ryder", "Jared", "Mark"):
            self.assertNotIn(blocked, prompt)

        # 3. _vad_cut_remote_pcm ignores 55 Hz rumble + 0 dBFS single-frame click & trims tail after speech
        n_frames = 44  # ~2.82 s at 1024 samples/frame
        click_only = []
        t_fr = np.arange(1024, dtype=np.float32) / float(sr)
        for idx in range(n_frames):
            fr = 0.12 * np.sin(2.0 * np.pi * 55.0 * t_fr)
            if idx == 5:
                fr[200:220] = 0.98  # transient single-frame switch click
            click_only.append(fr)
        _, st_click = rv._vad_cut_remote_pcm(iter(click_only), sr=sr, max_sec=4.5, silence_stop_sec=0.65, no_speech_timeout_sec=2.0)
        self.assertFalse(st_click["speech_detected"], f"Sub-bass/click falsely triggered speech: {st_click}")
        self.assertEqual(st_click["stop_reason"], "no_speech_timeout")
        self.assertEqual(st_click["vad_engine"], "p20_hpf130")

        # Speech burst (14 frames ~0.9s) followed by 2s silence stops cleanly at ~0.65s sil & crops trailing noise
        speech_then_sil = []
        for idx in range(50):
            if 4 <= idx < 18:
                speech_then_sil.append(0.15 * np.sin(2.0 * np.pi * 440.0 * t_fr))
            else:
                speech_then_sil.append(0.001 * np.sin(2.0 * np.pi * 55.0 * t_fr))
        cut_aud, st_sp = rv._vad_cut_remote_pcm(iter(speech_then_sil), sr=sr, max_sec=4.5, silence_stop_sec=0.65)
        self.assertTrue(st_sp["speech_detected"])
        self.assertEqual(st_sp["stop_reason"], "vad_silence")
        self.assertLess(float(len(cut_aud)) / float(sr), 1.65)

        # 4. _maybe_warn_clicker_low_battery alerts once per 30 min only for <=25% clicker events
        tmp2 = Path(tempfile.mkdtemp(prefix="armory_low_batt_"))
        try:
            srv = acs.ArmoryCamService(root_dir=tmp2, voice_autostart=False)
            spoken: list[str] = []
            srv.play_house_audio_test = lambda params: spoken.append(str(params.get("text") or "")) or {"ok": True}  # type: ignore[method-assign]
            self.assertFalse(srv._maybe_warn_clicker_low_battery({"source": "armoryclicker", "batt_pct": 80}, delay_sec=0.0))
            self.assertFalse(srv._maybe_warn_clicker_low_battery({"source": "bt_button", "batt_pct": 12}, delay_sec=0.0))
            self.assertTrue(srv._maybe_warn_clicker_low_battery({"source": "armoryclicker", "batt_pct": 18}, delay_sec=0.0))
            self.assertFalse(srv._maybe_warn_clicker_low_battery({"source": "armoryclicker", "batt_pct": 15}, delay_sec=0.0))
            time.sleep(0.12)
            self.assertEqual(len(spoken), 1)
            self.assertIn("18 percent", spoken[0])
        finally:
            shutil.rmtree(tmp2, ignore_errors=True)

    def test_trigger_remote_mic_wake_returns_200_and_saves_debug_clip(self) -> None:
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        sr = 16_000
        t_sp = np.linspace(0.0, 0.85, int(0.85 * sr), endpoint=False, dtype=np.float32)
        tone = 0.25 * np.sin(2.0 * np.pi * 440.0 * t_sp)
        sil = np.zeros(int(0.85 * sr), dtype=np.float32)
        wav_bytes = rv.encode_pcm16_wav_bytes(np.concatenate([tone, sil]), sr=sr)

        class _MicHandler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Content-Length", str(len(wav_bytes)))
                self.end_headers()
                for off in range(0, len(wav_bytes), 2048):
                    self.wfile.write(wav_bytes[off : off + 2048])
                    self.wfile.flush()

            def log_message(self, format: str, *args: object) -> None:
                return

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), _MicHandler)
        port = httpd.server_address[1]
        srv_thr = threading.Thread(target=httpd.serve_forever, daemon=True)
        srv_thr.start()

        tmp = Path(tempfile.mkdtemp(prefix="armory_remote_wake_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp, voice_autostart=False)
            emitted: list[str] = []
            svc.voice._asr_transcribe_fn = lambda audio16, prompt, hotwords: "225 for 10"
            svc.voice._remote_silero_vad.score_frame = (  # type: ignore[method-assign]
                lambda frame, rms_gate=0.004: 0.92 if float(np.sqrt(np.mean(frame * frame))) >= 0.05 else 0.05
            )
            orig_emit = svc.voice._emit_transcript

            def _capture_emit(text: str, **kwargs: object) -> dict[str, object]:
                emitted.append(text)
                return orig_emit(text, **kwargs)

            svc.voice._emit_transcript = _capture_emit  # type: ignore[method-assign]
            app = ac.create_app(svc)
            client = app.test_client()

            mic_url = f"http://127.0.0.1:{port}/api/mic/record?sec=3&gain=8"
            resp = client.post(
                "/api/bt-button/trigger",
                json={
                    "action": "voice",
                    "source": "armoryclicker",
                    "mic_ready": True,
                    "mic_url": mic_url,
                },
            )
            self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
            payload = resp.get_json()
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["result"]["mode"], "remote_mic")
            self.assertTrue(payload["result"]["duckAsync"])

            deadline = time.monotonic() + 4.0
            clip_dir = tmp / "clicker_clips"
            while time.monotonic() < deadline:
                if emitted and clip_dir.is_dir() and len(list(clip_dir.glob("*.json"))) >= 1:
                    break
                time.sleep(0.05)

            self.assertEqual(len(emitted), 1)
            self.assertIn("225 for 10", emitted[0])
            wavs = list(clip_dir.glob("*.wav"))
            jsons = list(clip_dir.glob("*.json"))
            self.assertEqual(len(wavs), 1)
            self.assertEqual(len(jsons), 1)
            meta = json.loads(jsons[0].read_text(encoding="utf-8"))
            self.assertEqual(meta["source"], "armoryclicker")
            self.assertEqual(meta["stop_reason"], "vad_silence")
            self.assertIn("225 for 10", meta["transcript"])
        finally:
            httpd.shutdown()
            httpd.server_close()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_remote_mic_cleanup_does_not_clobber_tts_mute(self) -> None:
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        sr = 16_000
        t_sp = np.linspace(0.0, 0.70, int(0.70 * sr), endpoint=False, dtype=np.float32)
        tone = 0.25 * np.sin(2.0 * np.pi * 440.0 * t_sp)
        sil = np.zeros(int(0.75 * sr), dtype=np.float32)
        wav_bytes = rv.encode_pcm16_wav_bytes(np.concatenate([tone, sil]), sr=sr)

        class _MicHandler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Content-Length", str(len(wav_bytes)))
                self.end_headers()
                self.wfile.write(wav_bytes)
                self.wfile.flush()

            def log_message(self, format: str, *args: object) -> None:
                return

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), _MicHandler)
        port = httpd.server_address[1]
        threading.Thread(target=httpd.serve_forever, daemon=True).start()

        tmp = Path(tempfile.mkdtemp(prefix="armory_remote_tts_mute_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp, voice_autostart=False)
            svc.voice._asr_transcribe_fn = lambda audio16, prompt, hotwords: "and skip for 12"
            svc.voice._remote_silero_vad.score_frame = (  # type: ignore[method-assign]
                lambda frame, rms_gate=0.004: 0.92 if float(np.sqrt(np.mean(frame * frame))) >= 0.05 else 0.05
            )
            emitted = threading.Event()
            orig_emit = svc.voice._emit_transcript

            def _emit_and_tts_mute(text: str, **kwargs: object) -> dict[str, object]:
                res = orig_emit(text, **kwargs)
                # Simulate phone ack -> speak_confirmation("Didn't catch that") extending TTS mute
                svc.voice._mute_until_mono = time.monotonic() + 2.0
                emitted.set()
                return res

            svc.voice._emit_transcript = _emit_and_tts_mute  # type: ignore[method-assign]
            svc.voice.trigger_remote_mic_wake(
                mic_url=f"http://127.0.0.1:{port}/api/mic/record?sec=3&gain=8",
                source="armoryclicker",
            )
            self.assertTrue(emitted.wait(timeout=3.5))
            # Wait past the worker's 0.25s post-emit cleanup sleep
            deadline = time.monotonic() + 1.5
            while time.monotonic() < deadline and svc.voice._remote_mic_mute_until_mono != 0.0:
                time.sleep(0.02)
            self.assertEqual(svc.voice._remote_mic_mute_until_mono, 0.0)
            self.assertGreater(svc.voice._mute_until_mono, time.monotonic() + 0.5)
        finally:
            httpd.shutdown()
            httpd.server_close()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_espnow_ima_adpcm_framing_and_end_to_end_voice_stream(self) -> None:
        import struct
        import espnow_bridge as eb

        def _adpcm_encode_block(pcm: np.ndarray, idx_in: int = 0) -> tuple[int, int, bytes, int]:
            pred = int(pcm[0])
            idx = max(0, min(88, int(idx_in)))
            out_pred, out_idx = pred, idx
            out_bytes = bytearray()
            packed = 0
            for k, sample in enumerate(pcm[1:]):
                step = eb._STEP_TABLE[idx]
                diff = int(sample) - pred
                code = 0
                if diff < 0:
                    code = 8
                    diff = -diff
                vpdiff = step >> 3
                if diff >= step:
                    code |= 4
                    diff -= step
                    vpdiff += step
                if diff >= (step >> 1):
                    code |= 2
                    diff -= (step >> 1)
                    vpdiff += (step >> 1)
                if diff >= (step >> 2):
                    code |= 1
                    vpdiff += (step >> 2)
                pred = (pred - vpdiff) if (code & 8) else (pred + vpdiff)
                pred = max(-32768, min(32767, pred))
                idx = max(0, min(88, idx + eb._INDEX_TABLE[code]))
                if (k & 1) == 0:
                    packed = code & 0x0F
                else:
                    out_bytes.append(packed | ((code & 0x0F) << 4))
            if ((len(pcm) - 1) & 1) != 0:
                out_bytes.append(packed)
            return out_pred, out_idx, bytes(out_bytes), idx

        # 1. Binary framing & CRC8 verification + IMA-ADPCM round-trip fidelity
        parser = eb.SerialFrameParser()
        raw_stream = b"\x00\xFF" + eb.encode_serial_frame(eb.SER_FRAME_HELLO, b'{"device":"ArmoryEspNowRx","ch":11}')
        bad_frame = bytearray(eb.encode_serial_frame(eb.SER_FRAME_HELLO, b'{"bad":1}'))
        bad_frame[-1] ^= 0xFF
        frames = parser.feed(raw_stream + bytes(bad_frame))
        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0][0], eb.SER_FRAME_HELLO)

        sr = 16_000
        t = np.linspace(0.0, 0.85, int(0.85 * sr), endpoint=False, dtype=np.float32)
        tone = np.round(0.28 * 32767.0 * np.sin(2.0 * np.pi * 440.0 * t)).astype("<i2")
        sil = np.zeros(int(0.85 * sr), dtype="<i2")
        full_pcm = np.concatenate([tone, sil])

        decoded_parts: list[np.ndarray] = []
        adpcm_idx = 0
        chunks: list[tuple[int, int, bytes]] = []
        for off in range(0, len(full_pcm), 473):
            blk = full_pcm[off : off + 473]
            if len(blk) < 2:
                continue
            p0, i0, enc, adpcm_idx = _adpcm_encode_block(blk, adpcm_idx)
            chunks.append((p0, i0, enc))
            decoded_parts.append(eb.decode_ima_adpcm_block(p0, i0, enc))
        rt = np.concatenate(decoded_parts)
        tone_n = len(tone) - 100
        err = full_pcm[:tone_n].astype(np.float64) - rt[:tone_n].astype(np.float64)
        snr = 10.0 * np.log10(np.mean(full_pcm[:tone_n].astype(np.float64) ** 2) / np.mean(err ** 2))
        self.assertGreater(snr, 20.0)

        # 2. End-to-end ArmoryCamService ESP-NOW button, dedup, voice stream, VAD stop & API checks
        tmp = Path(tempfile.mkdtemp(prefix="armory_espnow_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp, voice_autostart=False)
            emitted: list[str] = []
            stops: list[int] = []
            svc.voice._asr_transcribe_fn = lambda audio16, prompt, hotwords: "185 for 8"
            svc.voice._remote_silero_vad.score_frame = (  # type: ignore[method-assign]
                lambda frame, rms_gate=0.004: 0.92 if float(np.sqrt(np.mean(frame * frame))) >= 0.05 else 0.05
            )
            orig_emit = svc.voice._emit_transcript

            def _capture_emit(text: str, **kwargs: object) -> dict[str, object]:
                emitted.append(text)
                return orig_emit(text, **kwargs)

            svc.voice._emit_transcript = _capture_emit  # type: ignore[method-assign]
            svc.espnow_bridge.send_stop_audio = lambda sid: stops.append(sid) or True  # type: ignore[method-assign]

            mac = bytes.fromhex("58E6C519A3C8")
            # Check click + duplicate dedup
            pkt_chk = struct.pack("<BBHBBBBHIHHH", 0xA9, 0x01, 7, 1, 5, 0x07, 0, 3960, 120, 9, 85, 0)
            pl_chk = mac + struct.pack("<b", -58) + pkt_chk
            svc.espnow_bridge.feed_frame(eb.SER_FRAME_BUTTON, pl_chk)
            svc.espnow_bridge.feed_frame(eb.SER_FRAME_BUTTON, pl_chk)  # duplicate same (boot_count, seq)
            self.assertEqual(len(emitted), 1)
            self.assertIn("done", emitted[0].lower())
            ck = svc.get_clicker_wallboard_state()
            self.assertEqual(ck["battPct"], 71)

            # Voice hold start + streaming ADPCM chunks + AUDIO_END
            sid = 42
            pkt_vox = struct.pack("<BBHBBBBHIHHH", 0xA9, 0x01, 8, 4, 8, 0x07, 0, 3950, 125, 9, 88, sid)
            svc.espnow_bridge.feed_frame(eb.SER_FRAME_BUTTON, mac + struct.pack("<b", -55) + pkt_vox)
            for c_seq, (p0, i0, enc) in enumerate(chunks):
                svc.espnow_bridge.feed_frame(
                    eb.SER_FRAME_AUDIO,
                    struct.pack("<HHhBB", sid, c_seq, p0, i0, len(enc)) + enc,
                )
            svc.espnow_bridge.feed_frame(eb.SER_FRAME_AUDIO_END, struct.pack("<HHHB", sid, len(chunks), 3950, 1))

            deadline = time.monotonic() + 4.0
            clip_dir = tmp / "clicker_clips"
            while time.monotonic() < deadline:
                if len(emitted) >= 2 and stops and clip_dir.is_dir() and len(list(clip_dir.glob("*.json"))) >= 1:
                    break
                time.sleep(0.05)

            self.assertEqual(len(emitted), 2)
            self.assertIn("185 for 8", emitted[1])
            self.assertEqual(stops[0], sid)

            app = ac.create_app(svc)
            client = app.test_client()
            st_r = client.get("/api/espnow/status")
            self.assertEqual(st_r.status_code, 200)
            self.assertGreaterEqual(st_r.get_json()["voiceStreams"], 1)
            ota_r = client.post("/api/espnow/queue-ota", json={"enabled": True})
            self.assertEqual(ota_r.status_code, 200)
            self.assertTrue(ota_r.get_json()["otaQueued"])

            html = client.get("/").get_data(as_text=True)
            self.assertIn('data-nav="clicker"', html)
            audio_sec = html.split('<section class="page" data-page="audio">', 1)[1].split("</section>", 1)[0]
            clicker_sec = html.split('<section class="page" data-page="clicker">', 1)[1].split("</section>", 1)[0]
            self.assertNotIn("clickerBatteryCard", audio_sec)
            self.assertNotIn("clickerConfigCard", audio_sec)
            for card_id in ("clickerBatteryCard", "espnowCard", "enModeSel", "enApplyModeBtn", "enQueueOtaBtn", "clickerConfigCard", "ckLongPressMs", "ckMultiTapMs", "ckSleepMin", "ckSingleAct", "ckLongAct", "ckSaveBtn"):
                self.assertIn(card_id, clicker_sec, msg=f"Missing {card_id} inside clicker page")
            for legacy_tok in ("btButtonCard", "btBtnSwallow", "RAW HID", "btBtnMode", "btTwoBtnRow", "btBtnKeepalive", "PICO V0.1", "pollBtButtonStatus"):
                self.assertNotIn(legacy_tok, html, msg=f"Legacy token still in DASHBOARD_HTML: {legacy_tok}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_espnow_always_hot_mic_3_mode_control_and_dedup_fixes(self) -> None:
        import struct
        import espnow_bridge as eb

        # Verify both espnow_proto.h copies are byte-for-byte identical
        repo_root = Path(__file__).resolve().parents[2]
        p_btn = (repo_root / "hardware" / "armory_strap_button" / "PlatformIO" / "include" / "espnow_proto.h").read_bytes()
        p_rx = (repo_root / "hardware" / "armory_espnow_rx" / "PlatformIO" / "include" / "espnow_proto.h").read_bytes()
        self.assertEqual(p_btn, p_rx)

        tmp = Path(tempfile.mkdtemp(prefix="armory_espnow_hot_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp)
            svc.voice.sse_clients = 1
            svc.voice.context_active = True
            svc.voice._asr_transcribe_fn = lambda _a, _p, _h: "225 for 8"

            # 1. Verify 3-second dedup expiry + ACT_HEARTBEAT / ACT_SLEEP telemetry logging + mode_code tracking
            mac = bytes.fromhex("58E6C519A3C8")
            mac_s = "58:E6:C5:19:A3:C8"
            pl_hb = mac + struct.pack("<b", -51) + struct.pack("<BBHBBBBHIHHH", 0xA9, 0x01, 1, 8, 1, 0x0E, 3, 3910, 400, 1, 90, 0)
            svc.espnow_bridge.feed_frame(eb.SER_FRAME_BUTTON, pl_hb)
            svc.espnow_bridge.feed_frame(eb.SER_FRAME_BUTTON, pl_hb)  # immediate duplicate dropped (<3s)
            entries_1 = svc.get_clicker_battery_log(hours=24)["entries"]
            self.assertEqual(len(entries_1), 1)
            self.assertEqual(entries_1[0]["event"], "heartbeat")
            self.assertEqual(svc.espnow_bridge.clicker_mode, "espnow_hot")

            # Simulate >3s elapsed with same (boot_count=1, seq=1) -> sleep telemetry should NOT be dropped!
            with svc.espnow_bridge._lock:
                svc.espnow_bridge._seen_keys[mac_s] = (1, 1, int(time.time() * 1000) - 4000)
            pl_slp = mac + struct.pack("<b", -51) + struct.pack("<BBHBBBBHIHHH", 0xA9, 0x01, 1, 9, 1, 0x06, 2, 3890, 420, 1, 90, 0)
            svc.espnow_bridge.feed_frame(eb.SER_FRAME_BUTTON, pl_slp)
            entries_2 = svc.get_clicker_battery_log(hours=24)["entries"]
            self.assertEqual(len(entries_2), 2)
            self.assertEqual(entries_2[1]["event"], "sleep")
            self.assertEqual(svc.espnow_bridge.clicker_mode, "espnow_ptt")

            # 2. Verify Always-Hot stream_id 0xFFFE routes through feed_hot_mic_pcm -> armed OWW -> remote_mic ASR
            app = ac.create_app(svc)
            client = app.test_client()
            calls: list[dict[str, Any]] = []
            orig_tx = svc.voice._transcribe_utterance

            def _spy_tx(audio16: np.ndarray, *, from_rescue: bool = False, remote_mic: bool = False) -> str:
                calls.append({"len": len(audio16), "from_rescue": from_rescue, "remote_mic": remote_mic})
                return orig_tx(audio16, from_rescue=from_rescue, remote_mic=remote_mic)

            svc.voice._transcribe_utterance = _spy_tx  # type: ignore[method-assign]
            class _HotOww:
                ready = True
                latest_score = 0.0
                def __init__(self) -> None:
                    self.fired = False
                def push_samples(self, _lin: np.ndarray, *, now_mono: float = 0.0, threshold_override: float = 0.5) -> tuple[bool, float]:
                    if not self.fired:
                        self.fired = True
                        return True, 0.92
                    return False, 0.05
                def reset(self) -> None:
                    pass

            svc.voice.cfg.wake_engine = "openwakeword"
            svc.voice._oww_spotter = _HotOww()
            t0_mono = time.monotonic()
            t_mono = t0_mono
            for _ in range(5):
                svc.voice.feed_hot_mic_pcm(np.zeros(473, dtype=np.int16), now_ms=int(time.time() * 1000), now_mono=t_mono)
                t_mono += 0.0295
            self.assertTrue(svc.voice.status_dict()["hotMicActive"])
            # Feed SER_FRAME_AUDIO on reserved ESPNOW_HOT_STREAM_ID (0xFFFE)
            raw_hot = struct.pack("<HHhBB", eb.ESPNOW_HOT_STREAM_ID, 0, 0, 10, 4) + b"\x00\x00\x00\x00"
            svc.espnow_bridge.feed_frame(eb.SER_FRAME_AUDIO, raw_hot)
            self.assertEqual(svc.espnow_bridge.hot_mic_packets, 1)

            # Complete utterance inside armed window & verify remote_mic=True propagates to _transcribe_utterance
            # Simulate Detector emitting an utterance while armed:
            speech_utt = np.ones(8000, dtype=np.float32) * 0.1
            with mock.patch.object(svc.voice._detector, "push_samples", return_value=[speech_utt]):
                svc.voice.feed_hot_mic_pcm(np.zeros(473, dtype=np.int16), now_ms=int((t_mono + 0.03) * 1000), now_mono=t_mono + 0.03)
            self.assertEqual(svc.voice._utt_queue.qsize(), 1)
            q_item = svc.voice._utt_queue.get_nowait()
            self.assertTrue(q_item[4]["remoteMic"])

            # 3. Verify POST /api/espnow/mode persists desired mode & guards against kicking off Wi-Fi without dongle
            m_bad = client.post("/api/espnow/mode", json={"mode": "bogus"})
            self.assertEqual(m_bad.status_code, 400)
            m_ok = client.post("/api/espnow/mode", json={"mode": "espnow_hot"})
            self.assertEqual(m_ok.status_code, 200)
            mj = m_ok.get_json()
            self.assertEqual(mj["desiredMode"], "espnow_hot")
            self.assertEqual(mj["wifiPushSkipped"], "dongle_not_connected")
            self.assertEqual(svc._load_clicker_state()["desiredTransport"], "espnow_hot")

            # Verify SER_CMD_SET_MODE written when serial dongle is present
            sent_frames: list[bytes] = []
            class _FakeSer:
                def write(self, b: bytes) -> int:
                    sent_frames.append(bytes(b))
                    return len(b)
                def flush(self) -> None:
                    pass
            svc.espnow_bridge._ser = _FakeSer()
            svc.espnow_bridge.connected = True
            svc.set_clicker_transport_mode("espnow_ptt", apply_wifi=False)
            self.assertEqual(sent_frames[-1], eb.encode_serial_frame(eb.SER_CMD_SET_MODE, bytes([2])))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_backup247_capture_yield_and_raw_s330_audio_buffer(self) -> None:
        ff = ac.resolve_tool_bin("ffmpeg", "ARMORY_CAM_FFMPEG")
        if not shutil.which(ff) and not Path(ff).is_file():
            self.skipTest("ffmpeg unavailable")
        tmp = Path(tempfile.mkdtemp(prefix="armory_b247_"))
        svc = ac.ArmoryCamService(root_dir=tmp)
        try:
            app = ac.create_app(svc)
            client = app.test_client()
            client.post(
                "/api/config",
                json={
                    "motionRecord247": False,
                    "backup247Enabled": True,
                    "cameras": [
                        {"name": "Rack Cam", "slug": "rack_cam", "rtspUrl": "rtsp://127.0.0.1:1/ch0", "enabled": True, "defish": False},
                    ],
                },
            )
            self.assertTrue(svc.backup247_enabled)
            self.assertFalse(svc.motion_record_247)
            self.assertEqual(svc.room_audio._raw_backup_root, (svc.backup247_root / "s330_audio").resolve())

            # Unconditional raw S330 buffer writes raw_aud_*.m4a even when activity_gated is True & quiet
            svc.room_audio.raw_segment_sec = 2.0
            svc.room_audio.start()
            sr = 16_000
            t_arr = np.linspace(0.0, 1.5, int(sr * 1.5), endpoint=False, dtype=np.float32)
            quiet_pcm = 0.002 * np.sin(2.0 * np.pi * 240.0 * t_arr)
            t0 = datetime(2026, 11, 28, 9, 0, 0).timestamp()
            svc.room_audio.push_pcm(quiet_pcm, sr, wall_end_s=t0 + 1.5)
            svc.room_audio.push_pcm(quiet_pcm, sr, wall_end_s=t0 + 3.0)
            svc.room_audio.flush_now(blocking=True)
            deadline_a = time.monotonic() + 3.0
            raw_auds: list[Path] = []
            while time.monotonic() < deadline_a:
                raw_auds = list((svc.backup247_root / "s330_audio").rglob("raw_aud_*.m4a"))
                if raw_auds:
                    break
                time.sleep(0.1)
            self.assertGreaterEqual(len(raw_auds), 1)
            # Activity-gated audio_tapes should remain empty because audio was quiet
            self.assertEqual(list((tmp / "audio_tapes").rglob("aud_*.m4a")), [])

            # Check capture mode mutual exclusion: when workout starts, backup yields; when idle, backup runs
            started_modes: list[str] = []

            def _fake_backup_loop(cam, _gen=0):
                started_modes.append(f"backup:{cam.slug}")

            def _fake_rtsp_loop(cam, _gen=0):
                started_modes.append(f"full:{cam.slug}")

            svc._backup_capture_loop = _fake_backup_loop  # type: ignore[method-assign]
            svc._rtsp_capture_loop = _fake_rtsp_loop  # type: ignore[method-assign]
            with svc.lock:
                svc._started = True
                svc._restart_capture_workers()
            time.sleep(0.15)
            self.assertIn("backup:rack_cam", started_modes)

            svc.start_session("sess_yield", "Push")
            time.sleep(0.15)
            self.assertIn("full:rack_cam", started_modes)
            st = client.get("/api/backup247/status").get_json()
            self.assertTrue(st["enabled"])
            self.assertGreaterEqual(st["rawFiles"], 1)
        finally:
            svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_nightly_motion_compactor_person_nonperson_workout_skip_and_muxed_audio(self) -> None:
        ff = ac.resolve_tool_bin("ffmpeg", "ARMORY_CAM_FFMPEG")
        fp = ac.resolve_tool_bin("ffprobe", "ARMORY_CAM_FFPROBE")
        if not (shutil.which(ff) or Path(ff).is_file()):
            self.skipTest("ffmpeg unavailable")
        try:
            from server.armory_cam import nightly_motion_compactor as nmc
        except ImportError:
            import nightly_motion_compactor as nmc

        tmp = Path(tempfile.mkdtemp(prefix="armory_compact_test_"))
        svc = ac.ArmoryCamService(root_dir=tmp)
        try:
            app = ac.create_app(svc)
            client = app.test_client()
            client.post(
                "/api/config",
                json={
                    "motionRecord247": False,
                    "backup247Enabled": True,
                    "cameras": [
                        {
                            "name": "Rack Cam",
                            "slug": "rack_cam",
                            "rtspUrl": "",
                            "enabled": True,
                            "defish": False,
                            "motionThreshold": 2.0,
                            "crop": [0.3, 0.2, 0.7, 0.8],
                        },
                        {
                            "name": "Fly Machine Cam",
                            "slug": "fly_machine_cam",
                            "sourceSlug": "rack_cam",
                            "rtspUrl": "",
                            "enabled": True,
                            "defish": False,
                            "motionThreshold": 2.0,
                            "crop": [0.25, 0.15, 0.65, 0.75],
                        },
                    ],
                },
            )
            past_day = "2026-11-27"
            day_dt = datetime(2026, 11, 27, 10, 0, 0)
            chunk_s_ms = int(day_dt.timestamp() * 1000)
            raw_dir = svc.backup247_root / "rack_cam"
            raw_dir.mkdir(parents=True, exist_ok=True)
            mkv_path = raw_dir / f"raw_{day_dt.strftime('%Y%m%d_%H%M%S')}.mkv"

            w, h, fps = 320, 180, 10
            vw_proc = subprocess.Popen(
                [
                    ff, "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}", "-r", str(fps),
                    "-i", "pipe:0",
                    "-c:v", "libx264", "-preset", "ultrafast", "-g", str(fps), "-pix_fmt", "yuv420p",
                    str(mkv_path),
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
            assert vw_proc.stdin is not None
            for sec in range(65):
                for f_i in range(fps):
                    img = np.zeros((h, w, 3), dtype=np.uint8)
                    img[:] = (22, 24, 28)
                    if 20 <= sec < 30:
                        x_pos = 40 + ((sec * fps + f_i) * 7) % 180
                        cv2.rectangle(img, (x_pos, 30), (x_pos + 60, 140), (0, 230, 180), -1)
                    elif 45 <= sec < 55:
                        x_pos = 50 + ((sec * fps + f_i) * 9) % 170
                        cv2.circle(img, (x_pos, 90), 34, (40, 140, 255), -1)
                    vw_proc.stdin.write(img.tobytes())
            vw_proc.stdin.close()
            vw_proc.wait(timeout=30)
            self.assertTrue(mkv_path.is_file() and mkv_path.stat().st_size > 10_000)

            s330_day = svc.backup247_root / "s330_audio" / past_day
            s330_day.mkdir(parents=True, exist_ok=True)
            aud_s_ms = chunk_s_ms - 5000
            aud_e_ms = chunk_s_ms + 75_000
            raw_m4a = s330_day / f"raw_aud_{aud_s_ms}_{aud_e_ms}.m4a"
            subprocess.run(
                [
                    ff, "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi", "-i", "sine=frequency=520:sample_rate=48000:duration=80",
                    "-c:a", "aac", "-b:a", "64k", str(raw_m4a),
                ],
                check=True,
                timeout=20,
            )

            w_cam_dir = svc.tapes_root / "workout_test" / "rack_cam"
            w_cam_dir.mkdir(parents=True, exist_ok=True)
            from datetime import timedelta as _td
            w_dt = day_dt + _td(seconds=2)
            (w_cam_dir / f"seg_{w_dt.strftime('%Y%m%d_%H%M%S')}.ts").write_bytes(b"W" * 4096)

            def _fake_yolo(windows, chunks_by_slug, ffmpeg_bin, model_path, **_kwargs):
                for win in windows:
                    mid = (win["startMs"] + win["endMs"]) // 2
                    rel_s = (mid - chunk_s_ms) / 1000.0
                    if rel_s < 38.0:
                        win["personDetected"] = True
                        win["personCount"] = 1
                        win["personMaxConf"] = 0.89
                        win["personPeakMs"] = mid
                        win["personTimestampsMs"] = [mid]

            orig_yolo = nmc.detect_persons_in_windows
            nmc.detect_persons_in_windows = _fake_yolo
            try:
                res = nmc.compact_day(
                    svc.root,
                    svc.backup247_root,
                    past_day,
                    cameras=svc.cameras,
                    room_audio=svc.room_audio,
                    thumb_store=svc.thumb_store,
                    ffmpeg_bin=ff,
                    ffprobe_bin=fp,
                    delete_raw=True,
                    pre_roll_sec=2,
                    post_roll_sec=2,
                    merge_gap_sec=2,
                )
            finally:
                nmc.detect_persons_in_windows = orig_yolo

            self.assertTrue(res["ok"])
            self.assertEqual(res["windowsKept"], 2, f"Expected both person + non-person windows kept: {res}")
            self.assertEqual(res["personWindows"], 1)
            self.assertEqual(res["nonPersonWindows"], 1)
            self.assertGreater(res["segmentsCreated"], 0)
            self.assertGreater(res["thumbsSaved"], 0)
            self.assertFalse(mkv_path.exists())
            self.assertFalse(raw_m4a.exists())

            m_cam_dir = svc.tapes_root / f"motion_{past_day}" / "rack_cam"
            ts_segs = sorted(m_cam_dir.glob("seg_*.ts"))
            self.assertGreaterEqual(len(ts_segs), 4)
            probe_json = json.loads(
                subprocess.check_output(
                    [fp, "-v", "error", "-show_entries", "stream=codec_type,codec_name", "-of", "json", str(ts_segs[0])],
                    text=True,
                )
            )
            ctypes = {s["codec_type"] for s in probe_json["streams"]}
            self.assertEqual(ctypes, {"video", "audio"}, f"Expected muxed video+audio in {ts_segs[0]}: {probe_json}")

            tl = client.get(f"/api/tape/timeline?sessionId=motion_{past_day}&camera=Rack%20Cam&source=motion").get_json()
            self.assertTrue(tl["hasEmbeddedAudio"])
            self.assertTrue(tl["hasAudio"])
            self.assertEqual(len(tl["motionEvents"]), 2)
            self.assertTrue(any(e["personDetected"] for e in tl["motionEvents"]))
            self.assertTrue(any(not e["personDetected"] for e in tl["motionEvents"]))

            s_ms = tl["minMs"]
            stream_resp = client.get(
                f"/api/tape/stream.mp4?sessionId=motion_{past_day}&camera=Rack%20Cam&source=motion&raw=1&startMs={s_ms}&maxSec=15&audio=1"
            )
            self.assertEqual(stream_resp.status_code, 200)
            self.assertEqual(stream_resp.headers.get("X-Stream-Has-Audio"), "1")
            mp4_bytes = stream_resp.data
            self.assertGreater(len(mp4_bytes), 4000)
            self.assertIn(b"mp4a", mp4_bytes)

            # Physical-only 24/7 contract: no virtual cameras in motion_events.json, motion_v2.json, or /api/tapes?source=motion
            ev_doc = json.loads((svc.tapes_root / f"motion_{past_day}" / "motion_events.json").read_text(encoding="utf-8"))
            ev_rows = ev_doc.get("events") or []
            self.assertTrue(all("actionStartMs" in r and int(r["actionStartMs"]) >= int(r["startMs"]) for r in ev_rows))
            self.assertTrue(
                ev_rows and all(
                    (r.get("triggerCameras") or []) == ["Rack Cam"] or (r.get("triggerCameras") or []) == ["rack_cam"]
                    for r in ev_rows
                ),
                f"Expected physical-only triggerCameras in motion_events.json: {ev_rows}",
            )
            v2_meta = json.loads((svc.tapes_root / f"motion_{past_day}" / "motion_v2.json").read_text(encoding="utf-8"))
            v2_views = v2_meta.get("views") or {}
            self.assertIn("rack_cam", v2_views)
            self.assertNotIn("fly_machine_cam", v2_views)
            self.assertEqual(v2_views["rack_cam"].get("cropKey"), "full")

            tapes_resp1 = client.get("/api/tapes?source=motion").get_json()
            tapes_resp2 = client.get("/api/tapes?source=motion").get_json()
            self.assertEqual(tapes_resp1, tapes_resp2)
            self.assertGreater(len(svc._tape_dir_cache), 0)
            m_tapes = [t for d in (tapes_resp1.get("days") or []) for t in (d.get("tapes") or [])]
            self.assertTrue(m_tapes)
            for mt in m_tapes:
                self.assertNotIn("Fly Machine Cam", mt.get("cameras") or [])
                self.assertEqual(mt.get("cameras"), ["Rack Cam"])

            # raw=1 returns full uncropped 16:9 frame even when Rack Cam has a tight workout crop
            frame_resp = client.get(f"/api/tape/frame?sessionId=motion_{past_day}&camera=Rack%20Cam&source=motion&raw=1&tsMs={s_ms}&w=640")
            self.assertEqual(frame_resp.status_code, 200)
            arr = np.frombuffer(frame_resp.data, dtype=np.uint8)
            img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            self.assertIsNotNone(img)
            fh, fw = img.shape[:2]
            self.assertAlmostEqual(fw / max(1, fh), 16.0 / 9.0, delta=0.08)

            pack_resp = client.get(f"/api/tape/pack?sessionId=motion_{past_day}&camera=Rack%20Cam&source=motion&raw=1&startMs={s_ms}&endMs={tl['maxMs']}&count=4&w=240")
            self.assertEqual(pack_resp.status_code, 200)
            pack_json = pack_resp.get_json()
            self.assertGreater(len(pack_json.get("frames") or []), 0)
        finally:
            svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_film_room_timeline_cache_clip_thumb_and_wallboard_replay(self) -> None:
        ff = ac.resolve_tool_bin("ffmpeg", "ARMORY_CAM_FFMPEG")
        if not (shutil.which(ff) or Path(ff).is_file()):
            self.skipTest("ffmpeg unavailable")
        tmp = Path(tempfile.mkdtemp(prefix="armory_filmroom_"))
        svc = ac.ArmoryCamService(root_dir=tmp)
        try:
            app = ac.create_app(svc)
            client = app.test_client()
            client.post(
                "/api/config",
                json={
                    "cameras": [
                        {"name": "Rack Cam", "slug": "rack_cam", "rtspUrl": "", "enabled": True, "defish": False},
                    ]
                },
            )
            sess_id = "w_film_test"
            cam_dir = svc.tapes_root / sess_id / "rack_cam"
            cam_dir.mkdir(parents=True, exist_ok=True)
            t0_ms = int(datetime(2026, 11, 28, 18, 0, 0).timestamp() * 1000)
            (svc.tapes_root / sess_id / "session.json").write_text(
                json.dumps({"sessionId": sess_id, "name": "Upper 1", "kind": "workout", "startedMs": t0_ms}),
                encoding="utf-8",
            )
            for i in range(4):
                seg_ms = t0_ms + i * 2000
                seg_dt = datetime.fromtimestamp(seg_ms / 1000.0)
                seg_p = cam_dir / f"seg_{seg_dt.strftime('%Y%m%d_%H%M%S')}.ts"
                subprocess.run(
                    [
                        ff, "-y", "-hide_banner", "-loglevel", "error",
                        "-f", "lavfi", "-i", "testsrc=size=320x180:rate=10:duration=2",
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(seg_p),
                    ],
                    check=True,
                    timeout=15,
                )

            # Save a real MP4 clip inside the workout window
            clip_resp = client.post(
                "/api/clip",
                json={
                    "sessionId": sess_id,
                    "source": "workout",
                    "exName": "Bench Press",
                    "startMs": t0_ms,
                    "endMs": t0_ms + 6000,
                    "cameras": ["Rack Cam"],
                    "includeAudio": False,
                },
            )
            self.assertEqual(clip_resp.status_code, 200)
            clip_json = clip_resp.get_json()
            self.assertTrue(clip_json.get("ok"))
            lan_url = clip_json["lanUrl"]

            # 1. /api/clip/thumb extracts & caches valid JPEG
            th_resp = client.get(f"/api/clip/thumb?lanUrl={urllib.parse.quote(lan_url)}&w=320")
            self.assertEqual(th_resp.status_code, 200)
            self.assertEqual(th_resp.mimetype, "image/jpeg")
            self.assertGreater(len(th_resp.data), 500)
            self.assertTrue(any((svc.clips_root / ".thumbs").glob("*_320.jpg")))

            # 2. tape_timeline includes savedClips overlay and populates _timeline_cache once ready
            svc._save_motion_v2(
                sess_id,
                {
                    "version": ac.MOTION_RESCAN_VERSION,
                    "views": {
                        "rack_cam": {
                            "cropKey": svc._crop_cache_key(svc.cameras[0]),
                            "scores": {p.name: 3.5 for p in cam_dir.glob("seg_*.ts")},
                        }
                    },
                },
            )
            tl1 = client.get(f"/api/tape/timeline?sessionId={sess_id}&camera=Rack%20Cam&source=workout&buckets=80").get_json()
            self.assertEqual(len(tl1.get("savedClips") or []), 1)
            self.assertEqual(tl1["savedClips"][0]["exName"], "Bench Press")
            self.assertGreater(len(svc._timeline_cache), 0)
            tl2 = client.get(f"/api/tape/timeline?sessionId={sess_id}&camera=Rack%20Cam&source=workout&buckets=80").get_json()
            self.assertEqual(tl2.get("savedClips"), tl1.get("savedClips"))

            # 3. POST /api/wallboard/replay sets and clears wallboard replay payload
            wb_res = client.post(
                "/api/wallboard/replay",
                json={"url": lan_url, "title": "Bench Press", "camera": "Rack Cam", "rate": 0.5, "wake": False},
            )
            self.assertEqual(wb_res.status_code, 200)
            wb_json = wb_res.get_json()
            self.assertTrue(wb_json.get("ok"))
            self.assertEqual(wb_json["replay"]["rate"], 0.5)
            snap = json.loads(svc.wallboard.current_state_json())
            self.assertEqual((snap.get("replay") or {}).get("url"), lan_url)
            clr = client.post("/api/wallboard/replay", json={"clear": True}).get_json()
            self.assertTrue(clr.get("ok"))
            snap2 = json.loads(svc.wallboard.current_state_json())
            self.assertNotIn("replay", snap2)

            # 4. POST /api/clip/trim permanently trims the MP4, updates index.jsonl & mirrors to Drive
            drive_dir = tmp / "drive_backup"
            with svc.lock:
                svc.drive_backup_dir = str(drive_dir)
            trim_resp = client.post(
                "/api/clip/trim",
                json={"lanUrl": lan_url, "startSec": 1.0, "endSec": 3.5},
            )
            self.assertEqual(trim_resp.status_code, 200)
            trim_json = trim_resp.get_json()
            self.assertTrue(trim_json.get("ok"))
            self.assertLessEqual(int(trim_json["durationSec"]), 3)
            self.assertEqual(int(trim_json["startMs"]), t0_ms + 1000)
            self.assertEqual(int(trim_json["endMs"]), t0_ms + 3500)
            self.assertTrue(trim_json.get("thumb"))
            row_after = svc._find_clip_index_row(clip_json["fileName"])
            self.assertIsNotNone(row_after)
            self.assertEqual(int(row_after["startMs"]), t0_ms + 1000)
            self.assertTrue(any(drive_dir.rglob(clip_json["fileName"])))

            # 5. GET /api/sets/detect maps stations cleanly, uses 10s tightened motion fallback & caches
            self.assertIsNone(svc._map_smart_station("Smith Wide", equip="db", ex_name="Dumbbell Curl"))
            self.assertEqual(svc._map_smart_station("Smith Cam", equip="db", ex_name="Dumbbell Press"), "db_floor")
            self.assertEqual(svc._map_smart_station("Rack Cam", equip="cable", ex_name="Lat Pulldown"), "cable_stack")
            self.assertEqual(svc._map_smart_station("Fly Machine Cam", equip="machine", ex_name="Chest Fly"), "chest_fly_cam")
            self.assertEqual(svc._map_smart_station("Leg Machine Cam", equip="machine", ex_name="Leg Extension"), "leg_machine")
            self.assertEqual(svc._map_smart_station("Rack Cam", equip="bb", ex_name="Back Squat"), "rack_barbell")

            motion_samples = [
                {"camera": "Rack Cam", "file": f"m1_{k}.ts", "startMs": t0_ms + k * 2000, "endMs": t0_ms + (k + 1) * 2000, "energy": 4.0}
                for k in range(6)
            ] + [
                {"camera": "Rack Cam", "file": f"m2_{k}.ts", "startMs": t0_ms + (k + 10) * 2000, "endMs": t0_ms + (k + 11) * 2000, "energy": 4.0}
                for k in range(6)
            ]
            (svc.tapes_root / sess_id / "motion.jsonl").write_text(
                "\n".join(json.dumps(s) for s in motion_samples) + "\n",
                encoding="utf-8",
            )
            det_resp = client.get(
                f"/api/sets/detect?sessionId={sess_id}&camera=Rack%20Cam&equip=bw&exName=Pull-Up&aroundMs={t0_ms + 12000}&minDurSec=10"
            )
            self.assertEqual(det_resp.status_code, 200)
            det_sets = det_resp.get_json().get("sets") or []
            self.assertEqual(len(det_sets), 2)
            self.assertEqual(det_sets[0]["source"], "motion")

            # 6. detect_db_rack_unracks spots neon cradle reveal inside DB stand ROI
            import cv2 as _cv2
            import numpy as _np
            try:
                from server.armory_cam import bar_tracker as bt
            except ImportError:
                import bar_tracker as bt
            db_vid = tmp / "db_rack_synth.mp4"
            vw = _cv2.VideoWriter(str(db_vid), _cv2.VideoWriter_fourcc(*"mp4v"), 5.0, (160, 120))
            try:
                for f_idx in range(60):  # 12s @ 5fps: dark stand for 0..2s, neon pink cradle revealed for 2..10s, dark 10..12s
                    frame = _np.zeros((120, 160, 3), dtype=_np.uint8)
                    if 10 <= f_idx < 50:
                        frame[60:95, 95:152] = (180, 30, 235)  # BGR bright magenta neon inside db_rack ROI
                    vw.write(frame)
            finally:
                vw.release()
            unracks = bt.detect_db_rack_unracks(db_vid, roi_norm=(0.55, 0.45, 0.96, 0.82), fps_sample=5.0, use_nvdec=False)
            self.assertEqual(len(unracks), 1)
            self.assertTrue(unracks[0]["markerUsed"])
            self.assertEqual(unracks[0]["method"], "neon_cradle_reveal")
            self.assertGreaterEqual(unracks[0]["durationSec"], 6.0)

            # 7. detect_db_rack_unracks detects PowerBlock white hand grip disappearance (while outer shell remains)
            pb_vid = tmp / "pb_white_grip.mp4"
            vw2 = _cv2.VideoWriter(str(pb_vid), _cv2.VideoWriter_fourcc(*"mp4v"), 5.0, (160, 120))
            try:
                for f_idx in range(60):  # 12s @ 5fps: white grip present 0..2s & 10..12s, hollow core missing 2..10s
                    frame = _np.full((120, 160, 3), 25, dtype=_np.uint8)
                    frame[62:92, 96:148] = (45, 45, 45)  # Outer PowerBlock stack stays on stand
                    if f_idx < 10 or f_idx >= 50:
                        frame[68:84, 108:136] = (235, 235, 235)  # White PowerBlock center grip
                    vw2.write(frame)
            finally:
                vw2.release()
            pb_unracks = bt.detect_db_rack_unracks(pb_vid, roi_norm=(0.55, 0.45, 0.96, 0.82), fps_sample=5.0, use_nvdec=False)
            self.assertEqual(len(pb_unracks), 1)
            self.assertEqual(pb_unracks[0]["method"], "white_grip_gone")
            self.assertGreaterEqual(pb_unracks[0]["durationSec"], 6.0)

            # 8. detect_db_rack_unracks detects neon-on-handle disappearance when handle rails are taped
            neon_h_vid = tmp / "pb_neon_handle.mp4"
            vw3 = _cv2.VideoWriter(str(neon_h_vid), _cv2.VideoWriter_fourcc(*"mp4v"), 5.0, (160, 120))
            try:
                for f_idx in range(60):
                    frame = _np.full((120, 160, 3), 25, dtype=_np.uint8)
                    if f_idx < 10 or f_idx >= 50:
                        frame[66:88, 102:142] = (210, 220, 30)  # Neon cyan on handle top rails
                    vw3.write(frame)
            finally:
                vw3.release()
            nh_unracks = bt.detect_db_rack_unracks(neon_h_vid, roi_norm=(0.55, 0.45, 0.96, 0.82), fps_sample=5.0, use_nvdec=False)
            self.assertEqual(len(nh_unracks), 1)
            self.assertTrue(nh_unracks[0]["markerUsed"])
            self.assertEqual(nh_unracks[0]["method"], "neon_handle_gone")
            self.assertGreaterEqual(nh_unracks[0]["durationSec"], 6.0)

            # 9. detect_pose_rep_sets enforces half=False on CUDA and splits alternating-arm reps when mean is flat
            alt_vid = tmp / "alt_curls.mp4"
            vw4 = _cv2.VideoWriter(str(alt_vid), _cv2.VideoWriter_fourcc(*"mp4v"), 5.0, (160, 120))
            try:
                for _ in range(50):  # 10s @ 5fps
                    vw4.write(_np.zeros((120, 160, 3), dtype=_np.uint8))
            finally:
                vw4.release()

            class _ArrWrap:
                def __init__(self, arr: _np.ndarray):
                    self._arr = arr
                def __len__(self):
                    return len(self._arr)
                def cpu(self):
                    return self
                def numpy(self):
                    return self._arr

            class _FakeRes:
                def __init__(self, ly_val: float, ry_val: float):
                    kxy = _np.zeros((1, 17, 2), dtype=_np.float32)
                    kcf = _np.ones((1, 17), dtype=_np.float32)
                    kxy[0, 9] = [60.0, ly_val]
                    kxy[0, 10] = [100.0, ry_val]
                    self.keypoints = type("KP", (), {"xy": _ArrWrap(kxy), "conf": _ArrWrap(kcf)})()
                    self.boxes = type("BX", (), {"xyxy": _ArrWrap(_np.array([[40.0, 10.0, 120.0, 110.0]], dtype=_np.float32))})()

            saw_half_flags: list[bool] = []
            frame_cursor = [0]

            class _FakePoseModel:
                def predict(self, chunk, device="cpu", imgsz=320, half=False, verbose=False):
                    saw_half_flags.append(bool(half))
                    out = []
                    for _ in chunk:
                        idx_f = frame_cursor[0]
                        frame_cursor[0] += 1
                        # 180-deg out of phase L/R wrists so (L+R)/2 stays flat at 65.0
                        delta = 28.0 * _np.sin(2.0 * _np.pi * (idx_f / 5.0) / 2.0)
                        out.append(_FakeRes(65.0 + delta, 65.0 - delta))
                    return out

            orig_loader = bt._get_pose_veto_model
            bt._get_pose_veto_model = lambda: (_FakePoseModel(), "cuda:0")
            try:
                alt_sets = bt.detect_pose_rep_sets(alt_vid, sample_fps=5.0, min_reps=2.5)
            finally:
                bt._get_pose_veto_model = orig_loader

            self.assertTrue(saw_half_flags and all(h is False for h in saw_half_flags))
            self.assertGreaterEqual(len(alt_sets), 1)
            self.assertGreaterEqual(alt_sets[0]["repCount"], 3.0)

            # 10. build_ffmpeg_vf applies pre_fps before v360 and caps defish width to max_out_w
            fast_vf = ac.build_ffmpeg_vf(defish=True, pre_fps=5.0, max_out_w=480)
            self.assertIsNotNone(fast_vf)
            self.assertTrue(str(fast_vf).startswith("fps=5,"))
            self.assertIn("w=480:", str(fast_vf))

            # 11. Ultralytics (H, W, 1) single-channel 3D image regression guard for Realign/Bump helpers
            synth_bgr = _np.zeros((180, 320, 3), dtype=_np.uint8)
            for k in range(25, 290, 35):
                _cv2.rectangle(synth_bgr, (k, 25 + (k % 3) * 18), (k + 22, 140), (220, 220, 220), 2)
                _cv2.circle(synth_bgr, (k + 11, 80 + (k % 5) * 8), 8, (180, 180, 180), -1)
            gray_3d = _cv2.cvtColor(synth_bgr, _cv2.COLOR_BGR2GRAY)[:, :, None]
            self.assertEqual(ac._ensure_gray_2d(gray_3d).shape, (180, 320))
            orb_3d = ac.estimate_rigid_alignment_orb(gray_3d, synth_bgr, work_size=(320, 180))
            self.assertIsNotNone(orb_3d)
            bmp_3d = ac.detect_camera_bump(gray_3d, synth_bgr, high_res=True)
            self.assertTrue(bmp_3d.get("ok"))
            ov_png = ac.render_bump_overlay_png(gray_3d, mode="edges", color="cyan")
            self.assertTrue(ov_png and ov_png.startswith(b"\x89PNG"))

            # 12. _detect_marker_centroid detects neon orange & neon lime-green, ignoring muted skin/tan
            roi_or = _np.full((60, 80, 3), 30, dtype=_np.uint8)
            roi_or[20:32, 30:44] = (20, 140, 255)  # Bright neon orange BGR
            self.assertIsNotNone(bt._detect_marker_centroid(roi_or))
            roi_lime = _np.full((60, 80, 3), 30, dtype=_np.uint8)
            roi_lime[20:32, 30:44] = (40, 240, 110)  # Bright neon lime BGR
            self.assertIsNotNone(bt._detect_marker_centroid(roi_lime))
            roi_skin = _np.full((60, 80, 3), 30, dtype=_np.uint8)
            roi_skin[20:32, 30:44] = (145, 170, 200)  # Muted tan/skin tone BGR
            self.assertIsNone(bt._detect_marker_centroid(roi_skin))

            # 13. chest_fly_cam X-axis horizontal motion detects periodic fly swings
            fly_vid = tmp / "chest_fly_x.mp4"
            vw5 = _cv2.VideoWriter(str(fly_vid), _cv2.VideoWriter_fourcc(*"mp4v"), 25.0, (240, 200))
            try:
                for fi in range(300):  # 12s @ 25fps: rest 0..2s, 4 horizontal reps 2..10s, rest 10..12s
                    fr = _np.full((200, 240, 3), 25, dtype=_np.uint8)
                    if 50 <= fi < 250:
                        t_r = (fi - 50) / 25.0
                        x_pos = int(round(56 + 18 * _np.sin(2.0 * _np.pi * t_r / 2.0)))
                    else:
                        x_pos = 56
                    _cv2.rectangle(fr, (x_pos - 6, 35), (x_pos + 6, 85), (20, 140, 255), -1)  # Horizontal neon orange arm
                    vw5.write(fr)
            finally:
                vw5.release()
            fly_res = bt.detect_bar_lift_bounds(fly_vid, station="chest_fly_cam", roi_norm=(0.10, 0.12, 0.42, 0.48), use_nvdec=False)
            self.assertIsNotNone(fly_res)
            self.assertGreaterEqual(fly_res["repCount"], 3.0)
        finally:
            svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_wallboard_clicker_pill_midset_thumb_and_tts_onset_guard(self) -> None:
        import cv2 as _cv2
        import numpy as _np
        import wave as _wave
        import io as _io
        import room_voice as rv
        import house_audio as ha

        tmp = Path(tempfile.mkdtemp(prefix="armory_clicker_thumb_"))
        svc = ac.ArmoryCamService(root_dir=tmp, voice_autostart=False)
        try:
            # 1. Clicker pill state: initially disconnected, becomes connected with battPct on trigger, expires after 10 min
            init_wb = json.loads(svc.wallboard.current_state_json())
            self.assertIn("clicker", init_wb)
            self.assertFalse(init_wb["clicker"]["connected"])
            self.assertIsNone(init_wb["clicker"]["battPct"])

            now_ms = int(time.time() * 1000)
            app = ac.create_app(svc)
            client = app.test_client()
            res = client.post(
                "/api/bt-button/trigger",
                json={"action": "check", "source": "armoryclicker", "batt_pct": 27, "batt_v": 3.733, "tsMs": now_ms},
            )
            self.assertEqual(res.status_code, 200)
            wb_live = json.loads(svc.wallboard.current_state_json())
            self.assertTrue(wb_live["clicker"]["connected"])
            self.assertEqual(wb_live["clicker"]["battPct"], 27)
            self.assertEqual(wb_live["clicker"]["timeoutSec"], 600)
            self.assertTrue(svc.clicker_state_path.is_file())

            # Expired after 10 min + 1s
            expired = svc.get_clicker_wallboard_state(now_ms=now_ms + 601_000)
            self.assertFalse(expired["connected"])
            self.assertEqual(expired["battPct"], 27)

            # 2. select_clip_thumbnail_frame chooses highest-motion mid-set frame (ignoring walk-in/out & picking center for static)
            day_dir = svc.clips_root / "2026-12-01"
            day_dir.mkdir(parents=True, exist_ok=True)
            motion_clip = day_dir / "Bench_motion_120000_aaaaaa.mp4"
            vw = _cv2.VideoWriter(str(motion_clip), _cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (160, 120))
            try:
                for fi in range(60):
                    fr = _np.full((120, 160, 3), 20, dtype=_np.uint8)
                    if 22 <= fi <= 38:
                        # Strong mid-set motion around 40-60%
                        val = 230 if (fi % 2 == 0) else 40
                        _cv2.rectangle(fr, (20, 20), (140, 100), (val, val, val), -1)
                    vw.write(fr)
            finally:
                vw.release()
            picked = ac.select_clip_thumbnail_frame(motion_clip)
            self.assertIsNotNone(picked)
            self.assertGreater(float(_np.mean(picked)), 25.0)
            jpg = svc.get_clip_thumb_jpeg(lan_url="/clips/2026-12-01/Bench_motion_120000_aaaaaa.mp4", width=240)
            self.assertIsNotNone(jpg)
            self.assertTrue(jpg.startswith(b"\xff\xd8"))

            static_clip = day_dir / "Iso_static_120000_bbbbbb.mp4"
            vw2 = _cv2.VideoWriter(str(static_clip), _cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (160, 120))
            try:
                for fi in range(50):
                    # Uniform static brightness 180 across the whole hold so max motion diff < 3.0 -> center frame picked
                    fr = _np.full((120, 160, 3), 180, dtype=_np.uint8)
                    vw2.write(fr)
            finally:
                vw2.release()
            static_frm = ac.select_clip_thumbnail_frame(static_clip)
            self.assertIsNotNone(static_frm)
            self.assertGreater(float(_np.mean(static_frm)), 120.0)

            # 3. TTS onset clipping detector & leading-number spellout + Cube WAV lead-in silence padding
            self.assertEqual(rv._spell_leading_int_for_tts("45 seconds, got it"), "Forty-five seconds, got it")
            self.assertEqual(rv._spell_leading_int_for_tts("30 seconds, check"), "Thirty seconds, check")
            clipped_pcm = _np.full(2400, 0.35, dtype=_np.float32)
            self.assertTrue(rv._has_abrupt_audio_onset(clipped_pcm, 24_000))
            clean_pcm = _np.concatenate([_np.zeros(200, dtype=_np.float32), _np.full(2200, 0.25, dtype=_np.float32)])
            self.assertFalse(rv._has_abrupt_audio_onset(clean_pcm, 24_000))

            wav_padded = ha.encode_mono_pcm_to_wav(_np.ones(2400, dtype=_np.float32) * 0.5, 24_000, lead_ms=140, tail_ms=60)
            with _wave.open(_io.BytesIO(wav_padded), "rb") as wf:
                self.assertEqual(wf.getframerate(), 24_000)
                n_lead = int(round(24_000 * 0.140))
                lead_samples = _np.frombuffer(wf.readframes(n_lead), dtype="<i2")
                self.assertEqual(int(_np.max(_np.abs(lead_samples))), 0)
                self.assertEqual(wf.getnframes(), 2400 + n_lead + int(round(24_000 * 0.060)))

            # 4. Recording arm cue uses subtle ducked chime (no spoken "Recording"), v2 ElevenLabs cache key, and rec_chime ducking
            self.assertTrue(rv.is_record_arm_ack(text="Recording…", speech=""))
            self.assertTrue(rv.is_record_arm_ack(text="", speech="Recording Rack"))
            self.assertFalse(rv.is_record_arm_ack(text="✓ Bench Press", speech="120 for 12, got it"))
            k_el = rv._NeuralTtsSynthesizer._cache_key("120 for 12, check", "elevenlabs:nPczCjzI2devNBz1zQrb", 1.1)
            k_kok = rv._NeuralTtsSynthesizer._cache_key("120 for 12, check", "kokoro:am_onyx", 1.1)
            self.assertNotEqual(k_el, k_kok)

            chime_calls: list[str] = []
            orig_chime_fn = svc.voice._chime_fn
            svc.voice._chime_fn = lambda kind: chime_calls.append(kind) or True
            try:
                svc.voice.context_readback = True
                ack_rec = svc.voice.handle_ack(armed=False, text="Recording…", speech="Recording", kind="info")
                self.assertTrue(ack_rec["chime"])
                # Dedupe within 1.5s still returns True without re-triggering
                ack_rec2 = svc.voice.handle_ack(armed=False, text="Recording Rack…", speech="Recording Rack", kind="info")
                self.assertTrue(ack_rec2["chime"])
                self.assertEqual(chime_calls, ["record"])
            finally:
                svc.voice._chime_fn = orig_chime_fn

            captured_plays: list[dict[str, Any]] = []
            svc.house_audio.resolve_voice_target = lambda kind="tts": "cube"
            svc.house_audio.cube.play_wav_bytes = lambda host, port, wav_bytes, **kw: (captured_plays.append({"wav": wav_bytes, **kw}) or {"ok": True})
            svc.house_audio.try_route_voice_pcm(_np.ones(1200, dtype=_np.float32) * 0.4, 24_000, kind="rec_chime")
            svc.house_audio.try_route_voice_pcm(_np.ones(1200, dtype=_np.float32) * 0.4, 24_000, kind="tts")
            self.assertEqual(captured_plays[0]["mode"], "duck")
            with _wave.open(_io.BytesIO(captured_plays[0]["wav"]), "rb") as wf0:
                self.assertEqual(wf0.getnframes(), 1200 + int(round(24_000 * 0.180)) + int(round(24_000 * 0.060)))
            with _wave.open(_io.BytesIO(captured_plays[1]["wav"]), "rb") as wf1:
                self.assertEqual(wf1.getnframes(), 1200 + int(round(24_000 * 0.220)) + int(round(24_000 * 0.060)))
        finally:
            svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_elevenlabs_pitch_guard_and_calm_baritone(self) -> None:
        import hashlib as _hl
        import io as _io
        import json as _json
        import unittest.mock as _mock
        import numpy as _np
        import room_voice as rv

        sr = 24_000
        t = _np.arange(int(sr * 0.45), dtype=_np.float32) / float(sr)
        # Silence padding (10ms) + harmonic voice wave so _has_abrupt_audio_onset is False
        pad = _np.zeros(int(sr * 0.01), dtype=_np.float32)
        low_wave = _np.concatenate([pad, (0.30 * _np.sin(2.0 * _np.pi * 95.0 * t) + 0.15 * _np.sin(2.0 * _np.pi * 190.0 * t)).astype(_np.float32)])
        high_wave = _np.concatenate([pad, (0.30 * _np.sin(2.0 * _np.pi * 205.0 * t) + 0.15 * _np.sin(2.0 * _np.pi * 410.0 * t)).astype(_np.float32)])

        low_med, low_p90 = rv._estimate_voice_pitch_hz(low_wave, sr)
        high_med, high_p90 = rv._estimate_voice_pitch_hz(high_wave, sr)
        self.assertGreater(low_med, 80.0)
        self.assertLess(low_med, 110.0)
        self.assertGreater(high_med, 185.0)
        self.assertFalse(rv._is_high_pitched_take(low_wave, sr))
        self.assertTrue(rv._is_high_pitched_take(high_wave, sr))

        el_voice = "elevenlabs:nPczCjzI2devNBz1zQrb"
        expected_v4_normal = _hl.sha1(f"v4|{el_voice}|20 for 12, got it".encode("utf-8")).hexdigest()
        self.assertEqual(rv._NeuralTtsSynthesizer._cache_key("20 for 12, got it", el_voice, 1.0), expected_v4_normal)
        expected_v5 = _hl.sha1(f"v5|{el_voice}|@1.10|20 for 12, got it".encode("utf-8")).hexdigest()
        self.assertEqual(rv._NeuralTtsSynthesizer._cache_key("20 for 12, got it", el_voice, 1.10), expected_v5)

        tmp = Path(tempfile.mkdtemp(prefix="armory_tts_pitch_"))
        try:
            synth = rv._NeuralTtsSynthesizer(cache_dir=tmp / "tts_cache")
            sent_payloads: list[dict[str, Any]] = []

            class _FakeResp:
                def __init__(self, data: bytes) -> None:
                    self._data = data
                def read(self) -> bytes:
                    return self._data
                def __enter__(self):
                    return self
                def __exit__(self, *a):
                    return False

            def _fake_urlopen(req, timeout=5.0):
                sent_payloads.append(_json.loads(req.data.decode("utf-8")))
                tag = b"HIGH" if len(sent_payloads) == 1 else b"LOW"
                return _FakeResp(tag)

            class _FakeFrame:
                def __init__(self, arr: _np.ndarray) -> None:
                    self._arr = arr
                def to_ndarray(self) -> _np.ndarray:
                    return self._arr

            class _FakeContainer:
                def __init__(self, tag: bytes) -> None:
                    self._tag = tag
                def decode(self, audio=0):
                    return [_FakeFrame(high_wave if self._tag == b"HIGH" else low_wave)]
                def __enter__(self):
                    return self
                def __exit__(self, *a):
                    return False

            class _FakeResampler:
                def __init__(self, **kw) -> None:
                    pass
                def resample(self, frame):
                    return [] if frame is None else [frame]

            import av as _av
            with (
                _mock.patch.object(synth, "_load_elevenlabs_key", return_value="test_el_key"),
                _mock.patch("urllib.request.urlopen", side_effect=_fake_urlopen),
                _mock.patch.object(_av, "open", side_effect=lambda bio, **kw: _FakeContainer(bio.read())),
                _mock.patch.object(_av, "AudioResampler", _FakeResampler),
            ):
                out_pcm, out_sr = synth.synthesize("20 for 12, got it", voice=el_voice, speed=1.10) or (_np.array([]), 0)

            self.assertEqual(out_sr, 24_000)
            self.assertEqual(len(sent_payloads), 2)
            # First request: calm baritone conditioning, capped speed <= 1.10, trailing period
            p1 = sent_payloads[0]
            self.assertEqual(p1["text"], "20 for 12, got it.")
            self.assertGreaterEqual(p1["voice_settings"]["stability"], 0.85)
            self.assertEqual(p1["voice_settings"]["style"], 0.0)
            self.assertAlmostEqual(p1["voice_settings"]["speed"], 1.10, places=2)
            # Second request: higher stability retry triggered by 205 Hz high-pitch take
            p2 = sent_payloads[1]
            self.assertGreaterEqual(p2["voice_settings"]["stability"], 0.94)
            # Final cached WAV must be the calm 95 Hz take, NOT the 205 Hz eager take
            self.assertFalse(rv._is_high_pitched_take(out_pcm, out_sr))
            self.assertTrue((tmp / "tts_cache" / f"{expected_v5}.wav").is_file())

            # Escalation check: if both Flash tries roll high-pitched, try 3 escalates to eleven_multilingual_v2
            sent_payloads.clear()
            calls_esc = {"n": 0}

            def _fake_urlopen_esc(req, timeout=5.0):
                sent_payloads.append(_json.loads(req.data.decode("utf-8")))
                calls_esc["n"] += 1
                tag = b"LOW" if calls_esc["n"] >= 3 else b"HIGH"
                return _FakeResp(tag)

            with (
                _mock.patch.object(synth, "_load_elevenlabs_key", return_value="test_el_key"),
                _mock.patch("urllib.request.urlopen", side_effect=_fake_urlopen_esc),
                _mock.patch.object(_av, "open", side_effect=lambda bio, **kw: _FakeContainer(bio.read())),
                _mock.patch.object(_av, "AudioResampler", _FakeResampler),
            ):
                out_esc, out_esc_sr = synth.synthesize("Nothing to undo", voice=el_voice, speed=1.0) or (_np.array([]), 0)

            self.assertEqual(len(sent_payloads), 3)
            self.assertEqual(sent_payloads[0]["model_id"], "eleven_flash_v2_5")
            self.assertEqual(sent_payloads[1]["model_id"], "eleven_flash_v2_5")
            self.assertEqual(sent_payloads[2]["model_id"], "eleven_multilingual_v2")
            self.assertFalse(rv._is_high_pitched_take(out_esc, out_esc_sr))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_clicker_battery_log_and_telemetry(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_clicker_batt_"))
        svc = ac.ArmoryCamService(root_dir=tmp, voice_autostart=False)
        try:
            app = ac.create_app(svc)
            client = app.test_client()
            base_ms = int(time.time() * 1000) - 14 * 3_600_000

            # 1. USB charging span: 40% (3.80V) -> 100% (4.19V) over 60 min
            r1 = client.post("/api/clicker/telemetry", json={
                "source": "armoryclicker", "event": "usb_plug", "tsMs": base_ms,
                "batt_pct": 40, "batt_v": 3.800, "batt_source": "adc_a0", "usb_plugged": True,
                "awake_sec": 100, "boot_count": 1, "sleep_count": 0, "rev": "Rev v3.2.2",
            })
            self.assertEqual(r1.status_code, 200)
            self.assertTrue(r1.get_json()["ok"])

            r2 = client.post("/api/clicker/telemetry", json={
                "source": "armoryclicker", "event": "usb_unplug", "tsMs": base_ms + 3_600_000,
                "batt_pct": 100, "batt_v": 4.190, "batt_source": "adc_a0", "usb_plugged": False,
                "awake_sec": 3700, "boot_count": 1, "sleep_count": 0, "rev": "Rev v3.2.2",
            })
            self.assertEqual(r2.status_code, 200)

            # 2. 60-min awake workout (10-min steps <=15m): 100% (4.19V) -> 90% (4.09V) via clicks + heartbeats + sleep
            t_wk0 = base_ms + 3_600_000
            for step_min, pct, bv, kind_fn in (
                (10, 98, 4.170, "trigger"),
                (20, 97, 4.160, "hb"),
                (30, 95, 4.140, "trigger"),
                (40, 93, 4.120, "hb"),
                (50, 92, 4.110, "hb"),
            ):
                t_step = t_wk0 + step_min * 60_000
                awk_s = 3700 + step_min * 60
                if kind_fn == "trigger":
                    r_step = client.post("/api/bt-button/trigger", json={
                        "action": "check", "source": "armoryclicker", "gesture": "single", "tsMs": t_step,
                        "batt_pct": pct, "batt_v": bv, "batt_source": "adc_a0", "usb_plugged": False,
                        "awake_sec": awk_s, "rssi": -55, "rev": "Rev v3.2.2",
                    })
                else:
                    r_step = client.post("/api/clicker/telemetry", json={
                        "source": "armoryclicker", "event": "heartbeat", "tsMs": t_step,
                        "batt_pct": pct, "batt_v": bv, "batt_source": "adc_a0", "usb_plugged": False,
                        "awake_sec": awk_s, "rssi": -55, "rev": "Rev v3.2.2",
                    })
                self.assertEqual(r_step.status_code, 200)

            r4 = client.post("/api/clicker/telemetry", json={
                "source": "armoryclicker", "event": "sleep", "note": "idle_timeout", "tsMs": t_wk0 + 3_600_000,
                "batt_pct": 90, "batt_v": 4.090, "batt_source": "adc_a0", "usb_plugged": False,
                "awake_sec": 7300, "sleep_count": 1, "rev": "Rev v3.2.2",
            })
            self.assertEqual(r4.status_code, 200)
            sleep_wb = svc.get_clicker_wallboard_state(now_ms=t_wk0 + 3_600_000 + 1000)
            self.assertFalse(sleep_wb["connected"])
            self.assertIsNone(sleep_wb["lastSeenMs"])

            # 3. 10-hour deep sleep: 90% (4.09V) -> 88% (4.07V) -> 0.20 %/hr
            t_boot = t_wk0 + 3_600_000 + 10 * 3_600_000
            r5 = client.post("/api/clicker/telemetry", json={
                "source": "armoryclicker", "event": "boot", "reset_reason": "DEEPSLEEP", "tsMs": t_boot,
                "batt_pct": 88, "batt_v": 4.070, "batt_source": "adc_a0", "usb_plugged": False,
                "awake_sec": 7302, "boot_count": 2, "sleep_count": 1, "rev": "Rev v3.2.2",
            })
            self.assertEqual(r5.status_code, 200)
            self.assertTrue(svc.get_clicker_wallboard_state(now_ms=t_boot + 1000)["connected"])

            # 4. 2-hour stuck-awake gap (awake_sec +7200s): 88% -> 68% ending right now
            t_stuck = t_boot + 2 * 3_600_000
            r6 = client.post("/api/clicker/telemetry", json={
                "source": "armoryclicker", "event": "heartbeat", "tsMs": t_stuck,
                "batt_pct": 68, "batt_v": 3.930, "batt_source": "adc_a0", "usb_plugged": False,
                "awake_sec": 14502, "boot_count": 2, "sleep_count": 1, "rev": "Rev v3.2.2",
            })
            self.assertEqual(r6.status_code, 200)
            self.assertTrue(r6.get_json()["clicker"]["connected"])

            self.assertTrue(svc.clicker_batt_log_path.is_file())
            log_resp = client.get("/api/clicker/battery-log?hours=48")
            self.assertEqual(log_resp.status_code, 200)
            data = log_resp.get_json()
            self.assertTrue(data["ok"])
            self.assertEqual(data["totalEntries"], 10)
            kinds = [s["kind"] for s in data["sessions"]]
            self.assertEqual(kinds, ["charging", "awake", "deep_sleep", "stuck_awake"])
            s_awake = data["sessions"][1]
            self.assertEqual(s_awake["clicks"], 2)
            self.assertEqual(s_awake["dropPct"], 10)
            self.assertAlmostEqual(s_awake["drainPctPerHr"], 10.0, places=1)
            s_sleep = data["sessions"][2]
            self.assertAlmostEqual(s_sleep["drainPctPerHr"], 0.2, places=2)
            self.assertAlmostEqual(data["summary"]["sleepDrainPctPerHr"], 0.2, places=2)
            self.assertAlmostEqual(data["summary"]["activeDrainPctPerHr"], 10.0, places=1)
            self.assertGreater(data["summary"]["stuckAwakeMin"], 100.0)
            self.assertAlmostEqual(data["summary"]["estimatedWorkoutsPerCharge"], 10.0, places=1)

            csv_resp = client.get("/api/clicker/battery-log?hours=48&format=csv")
            self.assertEqual(csv_resp.status_code, 200)
            self.assertIn("text/csv", csv_resp.content_type)
            csv_lines = csv_resp.get_data(as_text=True).strip().splitlines()
            self.assertEqual(len(csv_lines), 11)
            self.assertIn("usb_plug", csv_lines[1])

            clr_resp = client.post("/api/clicker/battery-log/clear", json={})
            self.assertEqual(clr_resp.status_code, 200)
            self.assertFalse(svc.clicker_batt_log_path.is_file())

            # 5. Heartbeat anchors lastSeenMs to last activity (not heartbeat ts) & Finish Workout sleeps clicker
            hb_now = int(time.time() * 1000)
            hb_resp = client.post("/api/clicker/telemetry", json={
                "source": "armoryclicker", "event": "heartbeat", "tsMs": hb_now,
                "batt_pct": 82, "batt_v": 4.030, "usb_plugged": False,
                "sleep_min": 30, "sleep_in_sec": 1200, "rev": "Rev v3.2.4",
            })
            self.assertEqual(hb_resp.status_code, 200)
            hb_wb = hb_resp.get_json()["clicker"]
            self.assertTrue(hb_wb["connected"])
            self.assertEqual(hb_wb["timeoutSec"], 1800)
            self.assertEqual(hb_wb["lastSeenMs"], hb_now - 600_000)

            sleep_calls: list[str] = []
            svc.trigger_clicker_sleep_async = lambda *, reason="workout_finished": (sleep_calls.append(reason) or True)  # type: ignore[method-assign]
            p_res = client.post("/api/wallboard/sleep", json={"reason": "workout_paused", "delaySec": 30})
            self.assertEqual(p_res.status_code, 200)
            self.assertEqual(sleep_calls, [])
            f_res = client.post("/api/wallboard/sleep", json={"reason": "workout_finished", "delaySec": 30})
            self.assertEqual(f_res.status_code, 200)
            self.assertEqual(sleep_calls, ["workout_finished"])

            # 6. Voice command ("sleep clicker" / "put the clicker to sleep") triggers clicker sleep cleanly
            wake = svc.voice.cfg.wake_word or "hey armory"
            v1 = svc._handle_local_voice_command(f"{wake}, sleep clicker.")
            self.assertIsNotNone(v1)
            assert v1 is not None
            self.assertTrue(v1["handled"])
            self.assertEqual(v1["target"], "clicker")
            self.assertEqual(v1["action"], "sleep")
            self.assertEqual(v1["speech"], "Clicker sleeping")
            v2 = svc._handle_local_voice_command(f"{wake}, put the clicker to sleep")
            self.assertIsNotNone(v2)
            assert v2 is not None
            self.assertTrue(v2["handled"])
            self.assertEqual(sleep_calls, ["workout_finished", "voice_command", "voice_command"])
            v_noop = svc._handle_local_voice_command(f"{wake}, 225 for 8")
            self.assertIsNone(v_noop)
        finally:
            svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_clicker_battery_log_multipod_isolation_rest_voltage_and_hidden_wake(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_clicker_multipod_"))
        svc = ac.ArmoryCamService(root_dir=tmp, voice_autostart=False)
        try:
            app = ac.create_app(svc)
            client = app.test_client()
            t0 = int(time.time() * 1000) - 24 * 3_600_000

            # Pod 1 (.34) enters sleep at 3.900V; Pod 2 (.35) enters sleep 1 min later at 4.050V
            self.assertEqual(client.post("/api/clicker/telemetry", json={
                "source": "armoryclicker", "event": "sleep", "ip": "192.168.1.34", "pod": "single_mic",
                "tsMs": t0, "batt_pct": 62, "batt_v": 3.890, "awake_sec": 230_000, "boot_count": 1, "sleep_count": 1,
            }).status_code, 200)
            self.assertEqual(client.post("/api/clicker/telemetry", json={
                "source": "armoryclicker", "event": "sleep", "ip": "192.168.1.35", "pod": "d2_dual_mic",
                "tsMs": t0 + 60_000, "batt_pct": 85, "batt_v": 4.040, "awake_sec": 28_100, "boot_count": 1, "sleep_count": 1,
            }).status_code, 200)

            # Pod 2 wakes 10h later: click has -14mV TX sag, boot arrives 1s later with rest_v fields
            t_p2_wake = t0 + 60_000 + 10 * 3_600_000
            self.assertEqual(client.post("/api/bt-button/trigger", json={
                "action": "check", "source": "armoryclicker", "gesture": "wake_single", "ip": "192.168.1.35",
                "pod": "d2_dual_mic", "tsMs": t_p2_wake, "batt_pct": 83, "batt_v": 4.035,
                "wake_rest_v": 4.049, "prev_sleep_rest_v": 4.050, "prev_sleep_awake_sec": 28_100,
                "usb_plugged": False, "awake_sec": 28_102, "uptime_sec": 1, "boot_count": 2, "sleep_count": 1,
            }).status_code, 200)
            self.assertEqual(client.post("/api/clicker/telemetry", json={
                "source": "armoryclicker", "event": "boot", "reset_reason": "DEEPSLEEP", "ip": "192.168.1.35",
                "pod": "d2_dual_mic", "tsMs": t_p2_wake + 1_000, "batt_pct": 85, "batt_v": 4.044,
                "wake_rest_v": 4.049, "prev_sleep_rest_v": 4.050, "prev_sleep_awake_sec": 28_100,
                "usb_plugged": False, "awake_sec": 28_102, "uptime_sec": 2, "boot_count": 2, "sleep_count": 1,
            }).status_code, 200)

            # Pod 1 wakes 12h later WITH an unlogged 120s offline wake in between (contaminatedByHiddenWake=True)
            t_p1_wake = t0 + 12 * 3_600_000
            self.assertEqual(client.post("/api/clicker/telemetry", json={
                "source": "armoryclicker", "event": "boot", "reset_reason": "DEEPSLEEP", "ip": "192.168.1.34",
                "pod": "single_mic", "tsMs": t_p1_wake, "batt_pct": 58, "batt_v": 3.860,
                "wake_rest_v": 3.870, "prev_sleep_rest_v": 3.900, "prev_sleep_awake_sec": 230_000,
                "usb_plugged": False, "awake_sec": 230_122, "uptime_sec": 2, "boot_count": 3, "sleep_count": 2,
            }).status_code, 200)

            res = client.get("/api/clicker/battery-log?hours=48").get_json()
            self.assertTrue(res["ok"])
            self.assertEqual(set(res["byPod"].keys()), {"pod1", "pod2"})

            p2_sessions = res["byPod"]["pod2"]["sessions"]
            self.assertEqual(len(p2_sessions), 1)
            self.assertEqual(p2_sessions[0]["kind"], "deep_sleep")
            self.assertFalse(p2_sessions[0]["contaminatedByHiddenWake"])
            self.assertAlmostEqual(p2_sessions[0]["dropMv"], 1.0, places=1)
            self.assertAlmostEqual(res["byPod"]["pod2"]["summary"]["cleanSleepDrainMvPerHr"], 0.1, places=1)

            p1_sessions = res["byPod"]["pod1"]["sessions"]
            self.assertEqual(len(p1_sessions), 1)
            self.assertTrue(p1_sessions[0]["contaminatedByHiddenWake"])
            self.assertGreaterEqual(p1_sessions[0]["hiddenAwakeSec"], 110)
            self.assertIsNone(res["byPod"]["pod1"]["summary"]["cleanSleepDrainPctPerHr"])
            self.assertIsNotNone(res["byPod"]["pod1"]["summary"]["rawSleepDrainPctPerHr"])

            p2_only = client.get("/api/clicker/battery-log?hours=48&pod=pod2").get_json()
            self.assertEqual(set(p2_only["byPod"].keys()), {"pod2"})
        finally:
            svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_auto_clip_recent_shared_scan_and_motion_fallback(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="ac_autorecent_"))
        svc: ac.ArmoryCamService | None = None
        try:
            svc = ac.ArmoryCamService(
                root_dir=tmp,
                drive_backup_dir="",
                voice_autostart=False,
                share_publish_enabled=False,
            )
            now_ms = int(time.time() * 1000)
            cam_name = svc.cameras[0].name
            encode_calls: list[float] = []
            methods_tried: list[str] = []

            def fake_encode(cam_cfg, sid, s_ms, e_ms, out_path, *, scan_fps=12.5):
                encode_calls.append(float(scan_fps))
                out_path.write_bytes(b"fake_mp4")
                return True

            orig_detect = svc._detect_window_for_method

            def wrapped_detect(method, **kw):
                methods_tried.append(method)
                if method in ("marker_bar", "pose_v2"):
                    return None
                return orig_detect(method, **kw)

            svc._encode_smart_scan_clip = fake_encode  # type: ignore[method-assign]
            svc._detect_window_for_method = wrapped_detect  # type: ignore[method-assign]
            svc.session_samples = lambda sid: [  # type: ignore[method-assign]
                {
                    "startMs": now_ms - 45_000 + k * 2000,
                    "endMs": now_ms - 45_000 + k * 2000 + 2000,
                    "camera": cam_name,
                    "energy": 4.5,
                }
                for k in range(15)
            ]
            svc.cut_clips_multi_dedup = lambda **kw: [{  # type: ignore[method-assign]
                "fileName": "Smith_auto.mp4",
                "camera": "Smith Cam",
                "lanUrl": "/clips/2026-12-02/Smith_auto.mp4",
                "startMs": kw["start_ms"],
                "endMs": kw["end_ms"],
                "durationSec": (kw["end_ms"] - kw["start_ms"]) / 1000.0,
            }]

            res = svc.auto_clip_recent(
                session_id="sess_auto",
                ex_name="Standing Calf Raise",
                set_at_ms=now_ms,
                set_id="set1",
                cameras=[cam_name],
                equip="smith",
                track_policy={"primary": "marker_bar", "fallback": "pose_v2"},
            )
            self.assertTrue(res.get("autoClip"), f"Expected autoClip, got {res}")
            self.assertEqual(res.get("methodUsed"), "motion")
            self.assertEqual(len(encode_calls), 1)
            self.assertEqual(encode_calls[0], 24.0)
            self.assertEqual(methods_tried, ["marker_bar", "pose_v2", "motion"])

            # Verify empty motion returns skipped cleanly
            svc.session_samples = lambda sid: []  # type: ignore[method-assign]
            res_skip = svc.auto_clip_recent(
                session_id="sess_auto",
                ex_name="Standing Calf Raise",
                set_at_ms=now_ms + 30_000,
                set_id="set2",
                cameras=[cam_name],
                equip="smith",
                track_policy={"primary": "marker_bar", "fallback": "pose_v2"},
            )
            self.assertTrue(res_skip.get("skipped"))
            self.assertEqual(res_skip.get("reason"), "no_set_detected")
        finally:
            if svc is not None:
                svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_bar_tracker_marker_locked_stage_a_parity(self) -> None:
        import bar_tracker as bt
        import cv2
        import numpy as np

        tmp = Path(tempfile.mkdtemp(prefix="ac_bt_marker_"))
        try:
            mp4 = tmp / "smith_marker_125fps.mp4"
            fps = 12.5
            w, h = 240, 320
            fourcc = cv2.VideoWriter_fourcc(*"mp4v")
            vw = cv2.VideoWriter(str(mp4), fourcc, fps, (w, h))
            roi_cx = int(round(0.81 * w))
            n_frames = int(round(26.0 * fps))
            for fi in range(n_frames):
                t = fi / fps
                fr = np.zeros((h, w, 3), dtype=np.uint8)
                fr[:, :] = (28, 28, 30)
                if 5.0 <= t <= 20.0:
                    y_norm = 0.48 - 0.14 * np.sin(2.0 * np.pi * (t - 5.0) / 1.5)
                else:
                    y_norm = 0.48
                cy = int(round(y_norm * h))
                # Draw bright chartreuse-green marker strip for HSV detector
                cv2.rectangle(fr, (roi_cx - 10, cy - 5), (roi_cx + 10, cy + 5), (40, 245, 190), -1)
                vw.write(fr)
            vw.release()

            sa = bt._scan_stage_a_candidates(
                mp4,
                "smith_bar",
                bt.STATION_ROIS["smith_bar"],
                fps,
                w,
                h,
                min_reps=2.5,
                use_nvdec=False,
                stage_a_width=56,
            )
            self.assertIsNotNone(sa)
            assert sa is not None
            self.assertTrue(sa["markerUsed"])
            self.assertGreaterEqual(len(sa["candidates"]), 1)
            self.assertGreaterEqual(sa["candidates"][0]["repCount"], 6.0)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_contiguous_overlapping_workout_tapes_stitch_in_timeline(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="ac_stitch_"))
        svc: ac.ArmoryCamService | None = None
        try:
            svc = ac.ArmoryCamService(
                root_dir=tmp,
                drive_backup_dir="",
                voice_autostart=False,
                share_publish_enabled=False,
            )
            t0_ms = int(datetime(2026, 12, 2, 16, 32, 0).timestamp() * 1000)

            def write_seg(sid: str, ts_ms: int) -> None:
                d = svc.tapes_root / sid / "rack_cam"
                d.mkdir(parents=True, exist_ok=True)
                dt = datetime.fromtimestamp(ts_ms / 1000.0)
                (d / f"seg_{dt.strftime('%Y%m%d_%H%M%S')}.ts").write_bytes(b"ts")

            write_seg("sess_part1", t0_ms)
            write_seg("sess_part1", t0_ms + 120_000)
            (svc.tapes_root / "sess_part1" / "session.json").write_text(
                json.dumps({"sessionId": "sess_part1", "name": "Lower 2", "kind": "workout", "startedMs": t0_ms}),
                encoding="utf-8",
            )

            # Second workout tape overlaps / continues 1 min later
            write_seg("sess_part2", t0_ms + 90_000)
            write_seg("sess_part2", t0_ms + 600_000)
            (svc.tapes_root / "sess_part2" / "session.json").write_text(
                json.dumps({"sessionId": "sess_part2", "name": "Upper 1", "kind": "workout", "startedMs": t0_ms + 90_000}),
                encoding="utf-8",
            )

            # Unrelated workout tape 3 hours later must stay separate
            write_seg("sess_later", t0_ms + 10_800_000)
            (svc.tapes_root / "sess_later" / "session.json").write_text(
                json.dumps({"sessionId": "sess_later", "name": "Evening", "kind": "workout", "startedMs": t0_ms + 10_800_000}),
                encoding="utf-8",
            )

            clip_ms = t0_ms + 540_000
            clip_dir = svc.clips_root / "2026-12-02"
            clip_dir.mkdir(parents=True, exist_ok=True)
            (clip_dir / "Standing_Calf_Raise_late.mp4").write_bytes(b"mp4")
            svc.clips_index_path.write_text(json.dumps({
                "fileName": "Standing_Calf_Raise_late.mp4",
                "lanUrl": "/clips/2026-12-02/Standing_Calf_Raise_late.mp4",
                "camera": "Rack Cam",
                "startMs": clip_ms,
                "endMs": clip_ms + 30_000,
                "durationSec": 30,
                "bytes": 1234,
            }) + "\n", encoding="utf-8")

            entries = svc._resolve_session_entries("sess_part1")
            self.assertEqual([cid for cid, _ in entries], ["sess_part1", "sess_part2"])

            tl = svc.tape_timeline("Rack Cam", "sess_part1")
            self.assertGreaterEqual(tl["maxMs"], t0_ms + 603_000)
            self.assertIn("Standing_Calf_Raise_late.mp4", [c["fileName"] for c in tl["savedClips"]])

            tl_missing = svc.tape_timeline("Rack Cam", "expired-sess")
            self.assertEqual(tl_missing["segmentCount"], 0)
            self.assertEqual(tl_missing["savedClips"], [])
        finally:
            if svc is not None:
                svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_render_share_page_html_has_sticky_speed_bar_and_per_clip_pills(self) -> None:
        html_out = ac.render_share_page_html(
            title="Lower 2 (Finish)",
            date_label="Wed, Dec 2, 2026",
            summary_meta="6 sets · 12,072 lb",
            include_audio=False,
            items=[
                {
                    "exName": "Standing Calf Raise",
                    "subLabel": "Set 2 / 3",
                    "loadLabel": "140 lb × 12",
                    "srcRel": "clips/01.mp4",
                    "posterRel": "posters/01.jpg",
                    "durSec": 28,
                    "mb": 2.03,
                },
                {
                    "exName": "Leg machine sit up",
                    "subLabel": "Set 2 / 3",
                    "loadLabel": "BW × 12",
                    "srcRel": "clips/02.mp4",
                    "posterRel": "posters/02.jpg",
                    "durSec": 18,
                    "mb": 2.6,
                },
            ],
            public_url="https://optiplex.tail985e99.ts.net:8443/shares/test/",
            expires_at_ms=1796934220860,
            total_mb=4.63,
        )
        self.assertNotIn('id="ctrlBar"', html_out)
        self.assertNotIn('id="playAllBtn"', html_out)
        self.assertIn('scroll-margin-top:14px', html_out)
        self.assertIn('class="clip-spds"', html_out)
        self.assertEqual(html_out.count('data-rate="0.5"'), 2)
        self.assertEqual(html_out.count('data-rate="1"'), 2)
        self.assertEqual(html_out.count('data-rate="2"'), 2)
        self.assertNotIn('data-rate="1.5"', html_out)
        self.assertIn('v.defaultPlaybackRate = rate', html_out)

    def test_armed_post_wake_pause_and_lone_wake_followup_promotion(self) -> None:
        # 1. SpeechSegmentDetector keeps armed utterance open across a ~0.95s post-wake pause,
        #    then cuts promptly (~390ms) once the follow-up speech finishes.
        class _FakeVad:
            def __init__(self, probs: list[float]) -> None:
                self._probs = list(probs)
                self._idx = 0

            def reset(self) -> None:
                pass

            def score_frame(self, _frame: np.ndarray, rms_gate: float = 0.0025) -> float:
                val = self._probs[self._idx] if self._idx < len(self._probs) else 0.0
                self._idx += 1
                return val

        # 30 frames (960ms) silence gap -> 6 frames (192ms) speech -> 15 frames (480ms) trailing silence
        probs_pause = [0.05] * 30 + [0.95] * 6 + [0.05] * 15
        det_pause = rv.UtteranceDetector(
            vad=_FakeVad(probs_pause),
            vad_threshold=0.45,
            min_speech_ms=160,
            end_silence_ms=580,
            rms_gate=0.001,
        )
        det_pause.begin_armed_utterance(
            np.zeros(512 * 10, dtype=np.float32),
            preroll_sec=1.2,
            max_post_sec=3.8,
            end_silence_ms=390,
            initial_silence_ms=1350,
        )
        loud = np.full(512, 0.05, dtype=np.float32)
        out_gap = det_pause.push_samples(np.tile(loud, 30))
        self.assertEqual(out_gap, [])  # MUST NOT cut off at 390ms during the post-wake pause
        out_cmd = det_pause.push_samples(np.tile(loud, 6 + 13))
        self.assertEqual(len(out_cmd), 1)  # Cuts at 390ms (12 frames) once command speech finishes

        # One-breath command (>=8 speech frames immediately after wake) still cuts at 390ms
        probs_fast = [0.95] * 9 + [0.05] * 13
        det_fast = rv.UtteranceDetector(
            vad=_FakeVad(probs_fast),
            vad_threshold=0.45,
            min_speech_ms=160,
            end_silence_ms=580,
            rms_gate=0.001,
        )
        det_fast.begin_armed_utterance(
            np.zeros(512 * 10, dtype=np.float32),
            preroll_sec=1.2,
            max_post_sec=3.8,
            end_silence_ms=390,
            initial_silence_ms=1350,
        )
        out_fast = det_fast.push_samples(np.tile(loud, 9 + 12))
        self.assertEqual(len(out_fast), 1)

        # 2. Lone "Hey Jarvis" re-arms armed_until_ms, sets _oww_followup_after_lone_wake,
        #    promotes Tier-2 follow-ups ("cancel replay") and OWW follow-ups, and blocks WASAPI re-probe.
        from unittest import mock

        class _FakeWakeOnce:
            ready = True
            threshold = 0.46
            latest_score = 0.0

            def reset(self) -> None:
                pass

            def push_samples(self, _pcm: np.ndarray, now_mono: float | None = None, threshold_override: float | None = None) -> tuple[bool, float]:
                return False, 0.0

        svc = rv.RoomVoiceService(
            config=rv.RoomVoiceConfig(wake_word="hey jarvis", wake_engine="openwakeword", wake_threshold=0.46),
            allow_hardware_audio=False,
            wake_spotter=_FakeWakeOnce(),
        )
        svc.context_active = True
        svc.sse_clients = 1
        r_lone = svc._emit_transcript("Hey Jarvis.", latency_ms=500, from_oww=True, oww_score=0.95)
        self.assertTrue(r_lone["awaitingCommand"])
        self.assertFalse(r_lone["emitted"])
        self.assertTrue(svc._oww_followup_after_lone_wake)
        self.assertTrue(svc._oww_awaiting_cmd)
        self.assertGreater(svc.armed_until_ms, int(time.time() * 1000) + 3000)

        # Follow-up captured by Tier-2 rescue without repeating "Hey Jarvis" is promoted!
        r_rescue = svc._emit_transcript("cancel replay", latency_ms=480, from_rescue=True, rescue_score=0.99)
        self.assertTrue(r_rescue["emitted"])
        self.assertEqual(r_rescue["transcript"], "Hey Jarvis, cancel replay")
        self.assertFalse(svc._oww_followup_after_lone_wake)
        self.assertFalse(svc._oww_awaiting_cmd)

        # Follow-up captured via armed OWW path also lands cleanly
        svc._emit_transcript("Hey Jarvis.", latency_ms=400, from_oww=True, oww_score=0.93)
        r_oww = svc._emit_transcript("Ryder is in the gym", latency_ms=520, from_oww=True, oww_score=0.93, oww_followup=True)
        self.assertTrue(r_oww["emitted"])
        self.assertEqual(r_oww["transcript"], "Hey Jarvis, Ryder is in the gym")

        # WASAPI fallback probe in _capture_supervisor_loop must NOT trigger while in-flight/awaiting
        svc._stream = type("_FakeActiveStream", (), {"active": True})()
        svc._stream_host_api = "Windows WDM-KS"
        svc._wasapi_probe_misses = 0
        svc._oww_awaiting_cmd = True
        svc._oww_in_flight_until_ms = int(time.time() * 1000) + 5_000
        svc.armed_until_ms = 0
        svc._mute_until_mono = 0.0
        mono_vals = iter([100.0, 100.0, 100.0, 135.0, 135.0, 135.0])
        with mock.patch.object(rv.time, "monotonic", side_effect=lambda: next(mono_vals, 135.0)), \
             mock.patch.object(svc, "should_capture_now", return_value=True), \
             mock.patch.object(svc, "_close_stream") as m_close, \
             mock.patch.object(svc._stop_event, "is_set", side_effect=[False, True]), \
             mock.patch.object(svc._stop_event, "wait", return_value=True):
            svc._capture_supervisor_loop()
        self.assertEqual(svc._wasapi_probe_misses, 0)
        self.assertEqual(m_close.call_count, 1)  # exit cleanup only, never WASAPI re-probe mid-command

    def test_hey_jarvis_cancel_closes_active_replay_and_disarms_when_idle(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_cancel_replay_"))
        svc: ac.ArmoryCamService | None = None
        try:
            svc = ac.ArmoryCamService(root_dir=tmp)
            svc.voice.update_config({"wakeWord": "hey jarvis", "wakeEngine": "openwakeword"})
            svc.voice.context_active = True
            svc.voice.sse_clients = 1

            # Active replay -> "Hey Jarvis, cancel" closes the TV replay locally
            svc.wallboard.set_replay({"clip": "clip_01.mp4", "startedAtMs": int(time.time() * 1000)})
            self.assertTrue(svc.wallboard.has_active_replay())
            r_close = svc.voice._emit_transcript("Hey Jarvis, cancel.", latency_ms=300, from_oww=True, oww_score=0.94)
            self.assertTrue(r_close["localHandled"])
            self.assertTrue(r_close["emitted"])
            self.assertEqual(r_close["ackText"], "Closing TV replay…")
            self.assertIsNone(svc.wallboard.active_replay)
            self.assertFalse(svc.wallboard.has_active_replay())

            # No active replay (after dedup window) -> "Hey Jarvis, cancel" still silently disarms
            svc.voice._last_emitted_mono = 0.0
            r_disarm = svc.voice._emit_transcript("Hey Jarvis, cancel.", latency_ms=300, from_oww=True, oww_score=0.94)
            self.assertTrue(r_disarm["localHandled"])
            self.assertTrue(r_disarm["cancelled"])
            self.assertFalse(r_disarm["emitted"])
            self.assertEqual(r_disarm["ackText"], "")
        finally:
            if svc is not None:
                svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_nightly_voice_audit_cancel_credit_and_nearest_match(self) -> None:
        import nightly_voice_audit as nva

        t0 = 1_796_247_000_000
        cmds = [
            nva.SpokenCommand(100.0, t0 + 100_000, "16:36:03", "Hey Jarvis, cancel.", "cancel", -21.3, -23.1, -29.6, 1.8, True),
            nva.SpokenCommand(200.0, t0 + 200_000, "18:58:44", "Hey Jarvis, close the gym.", "close the gym", -29.9, -38.7, -54.6, 8.8, True),
            nva.SpokenCommand(206.0, t0 + 206_000, "18:58:50", "Hey Jarvis, close the gym.", "close the gym", -27.1, -43.9, -54.4, 16.8, True),
        ]
        events = [
            {"kind": "wake_tier1", "tsMs": t0 + 101_700, "score": 0.943},
            {
                "kind": "utterance",
                "tier": "tier1_oww",
                "source": "mic",
                "utteranceTsMs": t0 + 102_800,
                "tsMs": t0 + 102_900,
                "emitted": False,
                "localHandled": True,
                "cancelled": True,
                "transcript": "Hey Jarvis, cancel.",
                "latencyMs": 763,
            },
            # Unmatched manual-wake cancel must NOT inflate falseEmits
            {
                "kind": "utterance",
                "tier": "tier1_oww",
                "source": "manual_wake",
                "utteranceTsMs": t0 + 150_000,
                "tsMs": t0 + 150_050,
                "emitted": False,
                "localHandled": True,
                "cancelled": True,
                "transcript": "nevermind",
                "latencyMs": 120,
            },
            {"kind": "wake_tier1", "tsMs": t0 + 207_100, "score": 0.996},
            {
                "kind": "utterance",
                "tier": "tier1_oww",
                "source": "mic",
                "utteranceTsMs": t0 + 208_600,
                "tsMs": t0 + 215_700,
                "emitted": True,
                "localHandled": True,
                "transcript": "Hey Jarvis, close the gym.",
                "latencyMs": 835,
            },
        ]
        sc = nva.match_live_events(cmds, events)
        self.assertEqual(sc["landed"], 2)
        self.assertEqual(sc["tier1Hits"], 2)
        self.assertEqual(sc["missed"], 1)
        self.assertEqual(sc["falseEmits"], 0)
        self.assertEqual(sc["falseDucks"], 0)
        self.assertEqual(cmds[0].status, "TIER-1 DUCKED")
        self.assertEqual(cmds[1].status, "MISSED")
        self.assertEqual(cmds[2].status, "TIER-1 DUCKED")

    def test_nightly_voice_audit_clicker_mic_and_stale_context_windows(self) -> None:
        import nightly_voice_audit as nva

        # 1. ArmoryClicker push-to-talk emits (armoryclicker_mic / armoryclicker_hot / remote_mic_wake)
        # must count as manualWakeEmits rather than falseEmits.
        t0 = 1_796_330_000_000
        cmds = [
            nva.SpokenCommand(100.0, t0 + 100_000, "18:16:29", "Hey Jarvis, open the gym.", "open the gym", -25.5, -40.5, -69.7, 15.0, True),
        ]
        events = [
            {
                "kind": "utterance",
                "tier": "tier2_rescue",
                "source": "mic",
                "utteranceTsMs": t0 + 102_000,
                "tsMs": t0 + 103_000,
                "emitted": True,
                "localHandled": True,
                "transcript": "Hey Jarvis, open the gym.",
                "latencyMs": 678,
            },
            {"kind": "remote_mic_wake", "source": "armoryclicker", "tsMs": t0 + 200_000},
            {
                "kind": "utterance",
                "tier": "tier1_oww",
                "source": "armoryclicker_mic",
                "utteranceTsMs": t0 + 203_500,
                "tsMs": t0 + 204_000,
                "emitted": True,
                "localHandled": False,
                "transcript": "Hey Jarvis, 225 for 8.",
                "latencyMs": 733,
            },
            {
                "kind": "utterance",
                "tier": "tier1_oww",
                "source": "armoryclicker_hot",
                "utteranceTsMs": t0 + 260_000,
                "tsMs": t0 + 260_600,
                "emitted": True,
                "localHandled": False,
                "transcript": "Hey Jarvis, Last set was 150.",
                "latencyMs": 640,
            },
        ]
        sc = nva.match_live_events(cmds, events)
        self.assertEqual(sc["landed"], 1)
        self.assertEqual(sc["falseEmits"], 0)
        self.assertEqual(sc["manualWakeEmits"], 2)

        # 2. detect_workout_windows skips multi-hour empty voice_context spans while keeping real workouts
        tmp = Path(tempfile.mkdtemp(prefix="nva_stale_ctx_"))
        try:
            logs_dir = tmp / "logs"
            logs_dir.mkdir(parents=True, exist_ok=True)
            day_str = "2026-12-03"
            d0, _ = nva._day_bounds_ms(day_str)
            rows = [
                # 6.4h empty daytime context span with wallboardActive=False and 0 voice events -> skipped
                {"kind": "context", "active": True, "wallboardActive": False, "tsMs": d0 + 9 * 3600_000},
                {"kind": "context", "active": False, "wallboardActive": False, "tsMs": d0 + 15 * 3600_000 + 1440_000},
                # Real evening workout with wallboardActive=True and voice activity -> kept
                {"kind": "context", "active": True, "wallboardActive": True, "tsMs": d0 + 18 * 3600_000 + 900_000},
                {"kind": "wake_tier1", "tsMs": d0 + 18 * 3600_000 + 1200_000, "score": 0.85},
                {"kind": "context", "active": False, "wallboardActive": False, "tsMs": d0 + 20 * 3600_000 + 1500_000},
            ]
            (logs_dir / "voice_events.jsonl").write_text(
                "\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8"
            )
            wins = nva.detect_workout_windows(day_str, root_dir=tmp, backup_path=None)
            self.assertEqual(len(wins), 1)
            self.assertGreaterEqual(wins[0].start_ms, d0 + 18 * 3600_000)
            self.assertLess(wins[0].duration_sec, 3 * 3600.0)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_oww_energy_gate_workout_cmd_filter_and_stale_context_expiry(self) -> None:
        class _FakeOwwModel:
            def __init__(self) -> None:
                self.next_score = 0.0

            def predict(self, _pcm_i16):
                return {"hey_jarvis_v0.1": self.next_score}

            def reset(self) -> None:
                pass

        fake_oww = _FakeOwwModel()
        spotter = rv.OpenWakeWordSpotter(
            model_name="hey_jarvis_v0.1", threshold=0.46, cooldown_sec=0.0, oww_model=fake_oww
        )
        svc = rv.RoomVoiceService(
            config=rv.RoomVoiceConfig(wake_word="hey jarvis", wake_engine="openwakeword", wake_threshold=0.46),
            allow_hardware_audio=False,
            wake_spotter=spotter,
        )

        # 1. Quiet-room OWW spike (-53.5 dB RMS / -37.6 dB peak) must be suppressed
        quiet_80ms = np.full(rv.OWW_FRAME_SAMPLES, 0.002, dtype=np.float32)
        fake_oww.next_score = 0.984
        svc._ingest_pcm16_inner(quiet_80ms, vad_in=None, aec_active=False, muted=False, now_ms=10_000, cur_mono=10.0)
        self.assertEqual(svc.armed_until_ms, 0)

        # Speech-level audio passes the energy gate cleanly
        svc._oww_preroll.clear()
        speech_80ms = np.full(rv.OWW_FRAME_SAMPLES, 0.05, dtype=np.float32)
        fake_oww.next_score = 0.90
        svc._ingest_pcm16_inner(speech_80ms, vad_in=None, aec_active=False, muted=False, now_ms=20_000, cur_mono=20.0)
        self.assertGreater(svc.armed_until_ms, 20_000)

        # 2. Bare "workout" prose is rejected; explicit workout lifecycle commands still match
        self.assertFalse(rv.looks_like_workout_app_command("Hey Jarvis, Now, we're going to do a quick workout.", "hey jarvis"))
        self.assertTrue(rv.looks_like_workout_app_command("Hey Jarvis, finish workout", "hey jarvis"))
        self.assertTrue(rv.looks_like_workout_app_command("Hey Jarvis, start my workout", "hey jarvis"))

        # 3. Stale context_active auto-expires after STALE_CONTEXT_TIMEOUT_SEC with no SSE/wallboard
        svc.set_context(active=True)
        self.assertTrue(svc.context_active)
        svc.sse_clients = 0
        svc.wallboard_active = False
        with svc.lock:
            svc.last_client_seen_mono = 100.0
        self.assertFalse(svc._expire_stale_context_if_needed(now_mono=100.0 + rv.STALE_CONTEXT_TIMEOUT_SEC - 10.0))
        self.assertTrue(svc.context_active)
        self.assertTrue(svc._expire_stale_context_if_needed(now_mono=100.0 + rv.STALE_CONTEXT_TIMEOUT_SEC + 1.0))
        self.assertFalse(svc.context_active)

    def test_wallboard_phone_replay_sync_and_tier2_cancel_dismissal(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_phone_replay_"))
        svc: ac.ArmoryCamService | None = None
        try:
            svc = ac.ArmoryCamService(root_dir=tmp)
            svc.voice.update_config({"wakeWord": "hey jarvis", "wakeEngine": "openwakeword"})
            svc.voice.context_active = True
            svc.voice.sse_clients = 1

            now_ms = int(time.time() * 1000)
            rep_obj = {"url": "/api/clips/x.mp4", "startedAtMs": now_ms}
            svc.wallboard.update_state({"mode": "lift", "replay": rep_obj}, workout_active=True)
            self.assertTrue(svc.wallboard.has_active_replay())

            # Tier-2 rescue "Hey Jarvis, cancel." must close phone-cast replay instead of silent disarm
            r_close = svc.voice._emit_transcript(
                "Hey Jarvis, cancel.", latency_ms=750, from_rescue=True, rescue_score=0.99
            )
            self.assertTrue(r_close["localHandled"])
            self.assertTrue(r_close["emitted"])
            self.assertEqual(r_close["ackText"], "Closing TV replay…")
            self.assertFalse(svc.wallboard.has_active_replay())

            # Stale phone heartbeat carrying the dismissed (url, startedAtMs) must NOT resurrect replay
            svc.wallboard.update_state({"mode": "lift", "replay": rep_obj}, workout_active=True)
            self.assertFalse(svc.wallboard.has_active_replay())
            self.assertNotIn("replay", json.loads(svc.wallboard.latest_json))

            # A newer replay with a new startedAtMs opens cleanly
            rep_new = {"url": "/api/clips/x.mp4", "startedAtMs": now_ms + 5_000}
            svc.wallboard.update_state({"mode": "lift", "replay": rep_new}, workout_active=True)
            self.assertTrue(svc.wallboard.has_active_replay())

            # Phone clearing replay clears server active_replay too
            svc.wallboard.update_state({"mode": "lift"}, workout_active=True)
            self.assertFalse(svc.wallboard.has_active_replay())
        finally:
            if svc is not None:
                svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_aec_divergence_guard_and_low_erle_recovery_watchdog(self) -> None:
        import aec_linein as aec

        rng = np.random.default_rng(42)
        sr = aec.SAMPLE_RATE_16K
        lag_samp = 1920  # 120 ms

        # 1. Divergence guard catches corrupted _W immediately without exploding e_cur
        proc_div = aec.LineInAecProcessor(enabled=True)
        n_warmup = sr * 2
        ref_w = rng.normal(0.0, 0.08, n_warmup).astype(np.float32)
        mic_w = np.concatenate([np.zeros(lag_samp, dtype=np.float32), ref_w[:-lag_samp] * 0.6]).astype(np.float32)
        for i in range(0, n_warmup - 512, 512):
            proc_div.push_ref_samples(ref_w[i : i + 512])
            proc_div.process_mic_frame(mic_w[i : i + 512])
        with proc_div._proc_lock:
            proc_div._W[:] = 50.0 + 50.0j
        lin, _cln, act = proc_div.process_mic_frame(mic_w[-512:])
        self.assertTrue(act)
        self.assertLessEqual(float(np.mean(lin * lin)), float(np.mean(mic_w[-512:] * mic_w[-512:])) * 1.1)

        # 2. Sustained low-ERLE stall with mis-anchored cursor triggers recoveryResets >= 1 and restores positive ERLE
        proc = aec.LineInAecProcessor(enabled=True)
        n_total = sr * 20
        t_idx = np.arange(n_total, dtype=np.float32)
        ref = (0.12 * np.sin(2.0 * np.pi * 600.0 * t_idx / sr)).astype(np.float32)
        mic = (0.08 * np.sin(2.0 * np.pi * 2600.0 * t_idx / sr)).astype(np.float32)
        # Last 5s: correlated broadband echo so real GCC-PHAT locks sharply at lag_samp=1920 and converges
        bb = rng.normal(0.0, 0.08, n_total - sr * 15).astype(np.float32)
        ref[sr * 15 :] = bb
        mic[sr * 15 :] = np.concatenate([np.zeros(lag_samp, dtype=np.float32), bb[:-lag_samp] * 0.6]).astype(np.float32)

        proc.push_ref_samples(ref[: sr * 2])
        with proc._proc_lock:
            proc._target_lag = 17920.0
            proc._ref_cursor = float(sr * 2 - 17920 - 512)
            proc._lag_locked = True
        with mock.patch.object(aec, "estimate_gcc_phat_lag", return_value=(0, 0.0)):
            for i in range(sr * 2, sr * 15, 512):
                proc.push_ref_samples(ref[i : i + 512])
                proc.process_mic_frame(mic[i : i + 512])
        self.assertGreaterEqual(proc.status_dict()["recoveryResets"], 1)
        for i in range(sr * 15, n_total - 512, 512):
            proc.push_ref_samples(ref[i : i + 512])
            proc.process_mic_frame(mic[i : i + 512])
        st = proc.status_dict()
        self.assertGreater(st["erleDb"], 3.0)

    def test_aec_line_in_callback_stall_watchdog_and_recovery(self) -> None:
        import aec_linein as aec

        # 1. LineInAecProcessor freshness tracking + stale auto-bypass + status_dict telemetry
        proc = aec.LineInAecProcessor(enabled=True, ref_stale_sec=3.0)
        ref_blk = np.ones(4096, dtype=np.float32) * 0.05
        mic_blk = (0.04 * np.sin(2.0 * np.pi * 440.0 * np.arange(512) / 16000.0)).astype(np.float32)
        proc.push_ref_samples(ref_blk, now_mono=100.0)
        self.assertFalse(proc.is_ref_stale(101.0))
        self.assertTrue(proc.is_ref_stale(103.5))
        self.assertAlmostEqual(proc.ref_age_sec(102.0) or 0.0, 2.0, delta=1e-6)

        proc.reset()
        proc.push_ref_samples(ref_blk)
        _lin, _cln, act_live = proc.process_mic_frame(mic_blk)
        self.assertTrue(act_live)

        with proc._ring_lock:
            proc._last_ref_mono = time.monotonic() - 5.0
        lin_s, cln_s, act_stale = proc.process_mic_frame(mic_blk)
        self.assertFalse(act_stale)
        np.testing.assert_allclose(lin_s, mic_blk, atol=1e-6)
        np.testing.assert_allclose(cln_s, mic_blk, atol=1e-6)
        st = proc.status_dict()
        self.assertTrue(st["refStale"])
        self.assertFalse(st["active"])
        self.assertEqual(st["lineInDb"], -99.0)
        self.assertGreaterEqual(st["refAgeSec"], 3.0)

        # 2. RoomVoiceService._check_and_recover_aec_stream() reopens in-place, escalates on 3rd stall
        class _DummySpotter:
            ready = True
            threshold = 0.46
            latest_score = 0.0
            def push_samples(self, _x, now_mono=0.0):
                return False, 0.0
            def reset(self):
                pass

        class _FakeStream:
            active = True

        aec_live = aec.LineInAecProcessor(enabled=True, ref_stale_sec=3.0)
        cfg = rv.RoomVoiceConfig(enabled=True, aec_enabled=True, aec_device_match="Line In", speaker_readback=False)
        svc = rv.RoomVoiceService(
            config=cfg,
            allow_hardware_audio=True,
            wake_spotter=_DummySpotter(),
            aec_processor=aec_live,
        )
        main_stream = _FakeStream()
        aec_stream = _FakeStream()
        svc._stream = main_stream  # type: ignore[assignment]
        svc._stream_dev_index = 11
        svc._aec_stream = aec_stream  # type: ignore[assignment]
        svc._aec_opened_mono = 100.0
        aec_live.push_ref_samples(ref_blk, now_mono=100.0)

        reopen_calls: list[int] = []
        def _fake_open_aec(_snap, *, main_dev_index: int) -> None:
            reopen_calls.append(main_dev_index)
            svc._aec_opened_mono = 100.0 + len(reopen_calls) * 6.0
            aec_live.push_ref_samples(ref_blk, now_mono=100.0)

        with mock.patch.object(rv, "list_audio_devices", return_value={"inputs": [], "outputs": []}), \
             mock.patch.object(svc, "_open_aec_stream_locked", side_effect=_fake_open_aec):
            # Stall #1 -> reopen in-place without closing main_stream
            self.assertFalse(svc._check_and_recover_aec_stream(105.0, can_reinit_all=True))
            self.assertEqual(len(reopen_calls), 1)
            self.assertIs(svc._stream, main_stream)
            self.assertEqual(aec_live.ref_stall_reopens, 1)

            # Stall #2 -> reopen in-place
            self.assertFalse(svc._check_and_recover_aec_stream(111.0, can_reinit_all=True))
            self.assertEqual(len(reopen_calls), 2)
            self.assertEqual(aec_live.ref_stall_reopens, 2)

            # Stall #3 within 90s -> escalates to full PortAudio reinit (returns True)
            self.assertTrue(svc._check_and_recover_aec_stream(117.0, can_reinit_all=True))
            self.assertEqual(aec_live.ref_stall_reopens, 3)
            self.assertEqual(svc._aec_consec_stalls, 0)

    def test_motion_fallback_clamps_trailing_movement_and_records_missed_autoclip_audit(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="ac_missed_audit_"))
        svc: ac.ArmoryCamService | None = None
        try:
            svc = ac.ArmoryCamService(
                root_dir=tmp,
                drive_backup_dir="",
                voice_autostart=False,
                share_publish_enabled=False,
                ntfy_topic="test-topic",
            )
            now_ms = int(time.time() * 1000)
            cam_name = svc.cameras[0].name
            svc._encode_smart_scan_clip = lambda cam_cfg, sid, s_ms, e_ms, out_path, *, scan_fps=12.5: (  # type: ignore[method-assign]
                out_path.write_bytes(b"scan_bytes") or True
            )
            orig_detect = svc._detect_window_for_method
            svc._detect_window_for_method = (  # type: ignore[method-assign]
                lambda method, **kw: None if method in ("marker_bar", "pose_v2") else orig_detect(method, **kw)
            )
            # Continuous motion burst that keeps going 20s AFTER set_at_ms (previously dropped by endMs <= set_at_ms + 5000)
            svc.session_samples = lambda sid: [  # type: ignore[method-assign]
                {
                    "startMs": now_ms - 40_000 + k * 2000,
                    "endMs": now_ms - 40_000 + k * 2000 + 2000,
                    "camera": cam_name,
                    "energy": 9.0,
                }
                for k in range(30)
            ]
            svc.cut_clips_multi_dedup = lambda **kw: [{  # type: ignore[method-assign]
                "fileName": "Bench_clamped.mp4",
                "camera": cam_name,
                "lanUrl": "/clips/2026-12-04/Bench_clamped.mp4",
                "startMs": kw["start_ms"],
                "endMs": kw["end_ms"],
                "durationSec": (kw["end_ms"] - kw["start_ms"]) / 1000.0,
            }]

            res_ok = svc.auto_clip_recent(
                session_id="sess_clamp",
                ex_name="Barbell Bench Press",
                set_at_ms=now_ms,
                set_id="set_clamp",
                cameras=[cam_name],
                equip="barbell",
                track_policy={"primary": "marker_bar", "fallback": "pose_v2"},
            )
            self.assertTrue(res_ok.get("autoClip"), f"Expected clamped motion fallback clip, got {res_ok}")
            self.assertEqual(res_ok.get("methodUsed"), "motion")
            self.assertLessEqual(res_ok["endMs"], now_ms + 3000)

            # Now simulate zero motion -> must save audit MP4 copy, append missed_autoclips.jsonl, and trigger ntfy
            svc.session_samples = lambda sid: []  # type: ignore[method-assign]
            ntfy_calls: list[tuple[str, str, str]] = []
            with mock.patch.object(
                ac,
                "send_ntfy_alert",
                side_effect=lambda topic, title, msg, **kw: ntfy_calls.append((topic, title, msg)) or True,
            ):
                res_miss = svc.auto_clip_recent(
                    session_id="sess_clamp",
                    ex_name="Barbell Bench Press",
                    set_at_ms=now_ms + 120_000,
                    set_id="set_miss",
                    cameras=[cam_name],
                    equip="barbell",
                    track_policy={"primary": "marker_bar", "fallback": "pose_v2"},
                )
                time.sleep(0.15)
            self.assertTrue(res_miss.get("skipped"))
            self.assertTrue(res_miss.get("auditSaved"))
            jsonl = tmp / "audits" / "missed_autoclips.jsonl"
            self.assertTrue(jsonl.is_file())
            rows = [json.loads(ln) for ln in jsonl.read_text(encoding="utf-8").splitlines() if ln.strip()]
            self.assertEqual(rows[-1]["setId"], "set_miss")
            self.assertTrue(Path(rows[-1]["scanFile"]).is_file())
            self.assertGreaterEqual(len(ntfy_calls), 1)
            self.assertEqual(ntfy_calls[-1][0], "test-topic")
            self.assertIn("Barbell Bench Press", ntfy_calls[-1][2])
        finally:
            if svc is not None:
                svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_bar_tracker_scaled_marker_area_on_small_roi(self) -> None:
        import bar_tracker as bt
        import cv2
        import numpy as np

        small_roi = np.zeros((180, 64, 3), dtype=np.uint8)
        # Small 4x3 neon-orange collar (~12 px) that old fixed area>=18 dropped at 64px width
        cv2.rectangle(small_roi, (28, 90), (32, 93), (10, 110, 245), -1)
        pt = bt._detect_marker_centroid(small_roi)
        self.assertIsNotNone(pt)

    def test_bg_deflicker_serializes_yields_to_fg_cuts_and_uses_low_priority(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="ac_bg_df_"))
        svc: ac.ArmoryCamService | None = None
        try:
            svc = ac.ArmoryCamService(
                root_dir=tmp,
                drive_backup_dir="",
                voice_autostart=False,
                share_publish_enabled=False,
            )
            state = {"cur": 0, "max": 0, "calls": []}
            state_lock = threading.Lock()
            started_evt = threading.Event()

            def fake_df(mp4_path, ffmpeg_bin, **kw):
                with state_lock:
                    state["cur"] += 1
                    state["max"] = max(state["max"], state["cur"])
                    state["calls"].append((mp4_path.name, kw.get("low_priority"), kw.get("max_threads")))
                started_evt.set()
                time.sleep(0.08)
                with state_lock:
                    state["cur"] -= 1
                return {"filtered": False}

            with mock.patch.object(ac, "deflicker_rolling_led_mp4", side_effect=fake_df):
                # 1. Foreground cut active -> background deflicker waits until _active_fg_cuts drops to 0
                with svc._fg_cuts_cond:
                    svc._active_fg_cuts = 1
                t_yield = threading.Thread(target=svc._postprocess_clip_bg, args=(tmp / "yield.mp4", "2026-12-04"))
                t_yield.start()
                self.assertFalse(started_evt.wait(timeout=0.12))
                with svc._fg_cuts_cond:
                    svc._active_fg_cuts = 0
                    svc._fg_cuts_cond.notify_all()
                self.assertTrue(started_evt.wait(timeout=1.0))
                t_yield.join(timeout=2.0)

                # 2. 3 concurrent background deflickers run strictly 1-at-a-time with low_priority & max_threads=2
                state["cur"] = 0
                state["max"] = 0
                state["calls"].clear()
                threads = [
                    threading.Thread(target=svc._postprocess_clip_bg, args=(tmp / f"c{i}.mp4", "2026-12-04"))
                    for i in range(3)
                ]
                for th in threads:
                    th.start()
                for th in threads:
                    th.join(timeout=3.0)
                self.assertEqual(state["max"], 1)
                self.assertEqual(len(state["calls"]), 3)
                for _name, lp, mt in state["calls"]:
                    self.assertTrue(lp)
                    self.assertEqual(mt, 2)
        finally:
            if svc is not None:
                svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_nvenc_helper_and_best_in_yellow_cut_clip_contract(self) -> None:
        ffmpeg = ac.resolve_tool_bin("ffmpeg", "ARMORY_CAM_FFMPEG")
        with mock.patch.object(ac, "probe_ffmpeg_h264_nvenc", return_value=True):
            args_best, used_nv = ac.build_h264_video_enc_args(ffmpeg, quality="best")
            self.assertTrue(used_nv)
            self.assertIn("h264_nvenc", args_best)
            self.assertIn("15", args_best)
            args_share, used_nv_sh = ac.build_h264_video_enc_args(ffmpeg, quality="share")
            self.assertTrue(used_nv_sh)
            self.assertIn("17", args_share)
            self.assertIn("10000k", args_share)
            args_peek, used_nv_pk = ac.build_h264_video_enc_args(ffmpeg, quality="peek")
            self.assertTrue(used_nv_pk)
            self.assertIn("h264_nvenc", args_peek)
            self.assertIn("17", args_peek)
            self.assertIn("10000k", args_peek)
            self.assertIn("-g", args_peek)
            self.assertIn("24", args_peek)
            self.assertIn("-bf", args_peek)
            self.assertIn("0", args_peek)
            args_live, used_nv_live = ac.build_h264_video_enc_args(ffmpeg, quality="live")
            self.assertTrue(used_nv_live)
            self.assertIn("h264_nvenc", args_live)
            self.assertIn("ll", args_live)
            args_scan, used_nv_scan = ac.build_h264_video_enc_args(ffmpeg, quality="scan")
            self.assertTrue(used_nv_scan)
            self.assertIn("h264_nvenc", args_scan)
            self.assertIn("28", args_scan)
            args_cpu, used_nv_cpu = ac.build_h264_video_enc_args(ffmpeg, quality="best", force_cpu=True)
            self.assertFalse(used_nv_cpu)
            self.assertIn("libx264", args_cpu)
            args_live_cpu, used_live_cpu = ac.build_h264_video_enc_args(ffmpeg, quality="live", force_cpu=True)
            self.assertFalse(used_live_cpu)
            self.assertIn("zerolatency", args_live_cpu)
            args_scan_cpu, used_scan_cpu = ac.build_h264_video_enc_args(ffmpeg, quality="scan", force_cpu=True)
            self.assertFalse(used_scan_cpu)
            self.assertIn("libx264", args_scan_cpu)

        tmp = Path(tempfile.mkdtemp(prefix="ac_best_yellow_"))
        svc: ac.ArmoryCamService | None = None
        try:
            svc = ac.ArmoryCamService(
                root_dir=tmp,
                drive_backup_dir="",
                voice_autostart=False,
                share_publish_enabled=False,
            )
            fake_seg = ac.SegmentInfo(path=tmp / "seg.ts", start_ms=1000, end_ms=11000, energy=1.0, camera="Rack Cam")
            fake_seg.path.write_bytes(b"ts")
            enc_calls: list[dict[str, object]] = []
            bg_calls: list[dict[str, object]] = []
            bg_done = threading.Event()

            def fake_encode(segs, cam_cfg, s_ms, e_ms, out_path, **kw):
                enc_calls.append(dict(kw))
                Path(out_path).parent.mkdir(parents=True, exist_ok=True)
                Path(out_path).write_bytes(b"\x00" * 2048)
                return True

            def fake_bg(out_path, day_str, **kw):
                bg_calls.append(dict(kw))
                bg_done.set()

            with (
                mock.patch.object(svc, "find_segments", return_value=[fake_seg]),
                mock.patch.object(svc, "_encode_segments_mp4", side_effect=fake_encode),
                mock.patch.object(svc, "_postprocess_clip_bg", side_effect=fake_bg),
                mock.patch.object(ac, "extract_video_thumb", return_value=""),
                mock.patch.object(svc, "_probe_duration_sec", return_value=10),
            ):
                meta = svc.cut_clip("sess_1", "Bench Press", 2000, 9000, camera_override="Rack Cam", include_audio=False)
            self.assertIsNotNone(meta)
            self.assertEqual(len(enc_calls), 1)
            self.assertFalse(enc_calls[0].get("fast_defish"))
            self.assertTrue(enc_calls[0].get("deflicker"))
            self.assertTrue(bg_done.wait(timeout=2.0))
            self.assertEqual(len(bg_calls), 1)
            self.assertTrue(bg_calls[0].get("skip_deflicker"))
        finally:
            if svc is not None:
                svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_stale_manual_wake_arm_ack_no_double_chime_and_no_acktext_overwrite(self) -> None:
        from unittest import mock

        tmp = Path(tempfile.mkdtemp(prefix="armory_voice_nochime_"))
        try:
            v = ac.RoomVoiceService(
                config=ac.RoomVoiceConfig(wake_word="hey jarvis", speaker_readback=True),
                allow_hardware_audio=False,
                root_dir=tmp,
            )
            v.set_context(active=True, readback=True)
            with v.lock:
                v.sse_clients = 1
            chimes = [0]
            with mock.patch.object(v, "play_ready_chime", side_effect=lambda: (chimes.__setitem__(0, chimes[0] + 1), True)[1]):
                v.trigger_manual_wake(source="armoryclicker")
                self.assertEqual(chimes[0], 1)
                self.assertTrue(v._events[-1].get("silentArm"))

                # Command arrives & emits transcript ("225 for 10") -> clears _armed_by_manual_wake
                entry = v._emit_transcript("Hey Jarvis, 225 for 10.", latency_ms=250, from_oww=True, source="armoryclicker_mic")
                self.assertTrue(entry["emitted"])

                # Delayed stale "armed: true" ack arrives later from phone
                v.handle_ack(
                    armed=True,
                    kind="info",
                    text='Listening… say weight & reps or "check"',
                    speech="",
                )
                # Must NOT chime a second time, and must NOT overwrite ackText on "225 for 10"
                self.assertEqual(chimes[0], 1)
                self.assertEqual(v.recent_transcripts[0]["ackText"], "")
                v.stop()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_unacked_command_watchdog_speaks_and_cancels_on_ack(self) -> None:
        from unittest import mock

        tmp = Path(tempfile.mkdtemp(prefix="armory_voice_ack_to_"))
        try:
            spoken: list[str] = []
            v = ac.RoomVoiceService(
                config=ac.RoomVoiceConfig(wake_word="hey jarvis", speaker_readback=True),
                speak_fn=lambda txt: (spoken.append(txt), True)[1],
                allow_hardware_audio=False,
                root_dir=tmp,
            )
            v._ack_timeout_sec = 0.08
            v.set_context(active=True, readback=True)
            with v.lock:
                v.sse_clients = 1

            # 1. Timely ack cancels watchdog -> zero warning spoken
            with mock.patch.object(v, "play_ready_chime", return_value=True):
                v._emit_transcript("Hey Jarvis, 225 for 10.", latency_ms=100, from_oww=True, source="armoryclicker_mic")
            v.handle_ack(armed=False, kind="ok", text="✓ 225 lb × 10", speech="225 for 10, got it")
            time.sleep(0.15)
            self.assertNotIn("Phone didn't respond", spoken)

            # 2. Unacked workout command -> fires "Phone didn't respond"
            e2 = v._emit_transcript("Hey Jarvis, 235 for 8.", latency_ms=100, from_oww=True, source="armoryclicker_mic")
            deadline = time.monotonic() + 1.0
            while time.monotonic() < deadline and "Phone didn't respond" not in spoken:
                time.sleep(0.02)
            self.assertIn("Phone didn't respond", spoken)
            self.assertEqual(e2["ackText"], "Phone didn't respond")
            v.stop()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_workout_remote_ui_links_and_launch_voice_command(self) -> None:
        from unittest import mock

        tmp = Path(tempfile.mkdtemp(prefix="armory_remote_launch_"))
        svc = None
        try:
            svc = ac.ArmoryCamService(
                root_dir=tmp,
                ntfy_topic="TestTopic",
                voice_autostart=False,
                share_publish_enabled=False,
            )
            svc.port = 8766
            svc.voice.cfg.wake_word = "hey jarvis"
            launched_urls: list[str] = []
            svc._launch_url_fn = lambda url: (launched_urls.append(url), True)[1]
            app = ac.create_app(svc)
            client = app.test_client()

            # Bidirectional navigation links between / (Console) and /remote
            home_html = client.get("/").get_data(as_text=True)
            self.assertIn('href="/remote"', home_html)
            remote_html = client.get("/remote").get_data(as_text=True)
            self.assertIn("ARMORY WORKOUT REMOTE", remote_html)
            self.assertIn('href="/"', remote_html)

            # "Hey Jarvis, launch remote" works even in standby (context_active=False)
            svc.voice.set_context(active=False, readback=True)
            tv_calls: list[tuple[str, str]] = []
            with mock.patch.object(
                svc.displays,
                "execute",
                side_effect=lambda tgt, act: (tv_calls.append((tgt, act)), {"ok": True})[1],
            ):
                res = svc._handle_local_voice_command("Hey Jarvis, launch remote")
                self.assertIsNotNone(res)
                self.assertTrue(res["handled"])
                self.assertTrue(res["ok"])
                self.assertEqual(res["target"], "remote")
                self.assertEqual(res["action"], "launch")
                self.assertEqual(res["speech"], "Launching remote")
                self.assertEqual(launched_urls, ["http://127.0.0.1:8766/remote"])
                deadline = time.monotonic() + 1.0
                while time.monotonic() < deadline and not tv_calls:
                    time.sleep(0.02)
                self.assertEqual(tv_calls, [("tv", "pc")])
        finally:
            if svc is not None:
                svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_remote_cmd_503_offline_and_200_sse_ack_roundtrip(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_remote_rpc_"))
        svc = None
        try:
            svc = ac.ArmoryCamService(
                root_dir=tmp,
                ntfy_topic="TestTopic",
                voice_autostart=False,
                share_publish_enabled=False,
            )
            app = ac.create_app(svc)
            client = app.test_client()

            # 1. No phone SSE client connected -> 503
            r_off = client.post("/api/remote/cmd", json={"action": "start_workout", "payload": {"routineId": "upper-1"}})
            self.assertEqual(r_off.status_code, 503)
            self.assertFalse(r_off.get_json()["connected"])

            # 2. Live SSE client receives remote_cmd and posts /api/remote/ack -> 200 round-trip
            with svc.voice.lock:
                svc.voice.sse_clients = 1

            def _sim_phone_ack() -> None:
                deadline = time.monotonic() + 1.5
                cmd_ev = None
                while time.monotonic() < deadline:
                    with svc.voice.lock:
                        for ev in reversed(list(svc.voice._events)):
                            if ev.get("type") == "remote_cmd":
                                cmd_ev = dict(ev)
                                break
                    if cmd_ev is not None:
                        break
                    time.sleep(0.01)
                if cmd_ev is not None:
                    svc.voice.resolve_remote_ack(
                        str(cmd_ev["cmdId"]),
                        {"ok": True, "message": "Started Upper 1"},
                    )

            th = threading.Thread(target=_sim_phone_ack, daemon=True)
            th.start()
            r_ok = client.post("/api/remote/cmd", json={"action": "start_workout", "payload": {"routineId": "upper-1"}})
            th.join(timeout=2.0)
            self.assertEqual(r_ok.status_code, 200)
            body = r_ok.get_json()
            self.assertTrue(body["ok"])
            self.assertTrue(body["acked"])
            self.assertEqual(body["message"], "Started Upper 1")

            st = client.get("/api/remote/state").get_json()
            self.assertTrue(st["remoteMeta"]["phoneConnected"])
        finally:
            if svc is not None:
                svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_armory_calendar_projection_and_day_details(self) -> None:
        from server.armory_cam.armory_calendar import ArmoryCalendarStore, KG_PER_LB

        tmp = Path(tempfile.mkdtemp(prefix="armory_cal_proj_"))
        try:
            ts_dec04 = int(datetime(2026, 12, 4, 17, 30, 0).timestamp() * 1000)
            ts_dec04_end = ts_dec04 + 45 * 60 * 1000
            ts_dec04_bike = int(datetime(2026, 12, 4, 20, 15, 0).timestamp() * 1000)
            ts_nov28_ruck = int(datetime(2026, 11, 28, 10, 0, 0).timestamp() * 1000)
            backup_payload = {
                "app": "armory-fit-backup",
                "v": 2,
                "exportedMs": int(datetime(2026, 12, 5, 16, 0, 0).timestamp() * 1000),
                "liftSettings": {"unit": "lb"},
                "routines": [
                    {
                        "id": "day-lower-2",
                        "name": "Lower 2",
                        "items": [
                            {"exId": "deadlift", "sets": 3, "rx": {"reps": "5–6", "rpe": 7.5}},
                            {"exId": "bulgarian-split-squat", "sets": 3, "rx": {"reps": "8–10", "rpe": 7.5}},
                        ],
                    }
                ],
                "exercises": [
                    {"id": "c-custom-1", "custom": True, "name": "Cable Sit Up", "type": "bodyweight", "equip": "machine"},
                ],
                "sessions": [
                    {
                        "id": "sess-dec04",
                        "name": "Upper 1",
                        "planSlot": "13:0",
                        "status": "done",
                        "startMs": ts_dec04,
                        "endMs": ts_dec04_end,
                        "rpe": 8,
                        "note": "SECRET_SESSION_NOTE_RIR_2",
                        "exs": [
                            {
                                "uid": "e1",
                                "exId": "barbell-bench-press",
                                "ss": True,
                                "note": "SECRET_FORM_CUE_RIR",
                                "sets": [
                                    {"id": "w1", "w": 60 * KG_PER_LB, "r": 5, "done": True, "kind": "w"},
                                    {"id": "s1", "w": 225 * KG_PER_LB, "r": 10, "done": True, "kind": "n", "vids": ["v1"]},
                                    {"id": "s2", "w": 225 * KG_PER_LB, "r": 10, "done": True, "kind": "n", "vids": ["v2"]},
                                    {"id": "s3", "w": 225 * KG_PER_LB, "r": 9, "done": True, "kind": "n"},
                                ],
                            },
                            {
                                "uid": "e2",
                                "exId": "smith-machine-row",
                                "sets": [
                                    {"id": "r1", "w": 150 * KG_PER_LB, "r": 10, "done": True, "kind": "n"},
                                    {"id": "r2", "w": 150 * KG_PER_LB, "r": 10, "done": True, "kind": "n"},
                                ],
                            },
                        ],
                    }
                ],
                "workoutsMeta": [
                    {
                        "id": "bike-dec04",
                        "equipment": "airbike",
                        "programId": "n4x4",
                        "name": "AirBike Z5 — Norwegian 4×4",
                        "startEpochMs": ts_dec04_bike,
                        "status": "saved",
                        "seconds": 1740,
                        "avgW": 193,
                        "maxW": 248,
                        "avgHr": 155,
                        "maxHr": 172,
                        "kj": 335,
                        "rpe": 9,
                        "notes": "SECRET_BIKE_NOTE_RIR",
                    },
                    {
                        "id": "ruck-nov28",
                        "equipment": "strength",
                        "programId": "ruck",
                        "name": "Ruck",
                        "startEpochMs": ts_nov28_ruck,
                        "status": "saved",
                        "seconds": 1800,
                        "avgW": 0,
                        "maxW": 0,
                        "avgHr": 118,
                        "maxHr": 129,
                        "kj": 0,
                    },
                ],
                "appSettings": {
                    "restDay": 0,
                    "queue": {
                        "planId": "phase1",
                        "stepIndex": 15,  # Wk 3 Day 4 Lower 2
                        "completedSlots": [],
                        "stagedDate": "2026-12-05",  # Saturday
                        "carryOver": [{"planSlot": "11:1", "date": "2026-12-05"}],
                        "skippedSlots": {"1:1": "2026-11-16"},
                        "doneEarly": {"16:0": "2026-12-04"},
                        "extras": [
                            {
                                "id": "makeup-1",
                                "name": "Lower 1 (Finish)",
                                "date": "2026-12-04",
                                "equipment": "strength",
                                "seconds": 900,
                                "description": "Finish calves",
                                "items": [{"exId": "c-custom-1", "sets": 2, "rx": {"reps": "15", "rpe": 8}}],
                            }
                        ],
                    },
                },
            }
            (tmp / "armory-fit-latest.json").write_text(json.dumps(backup_payload), encoding="utf-8")

            store = ArmoryCalendarStore(backup_dir=tmp, repo_root=Path(__file__).resolve().parents[2])
            live_wb = {
                "mode": "lift",
                "lift": {"title": "Lower 2", "setsDone": 2, "setsTotal": 6},
                "standby": {
                    "ymd": "2026-12-05",
                    "completedItems": [
                        {"title": "Spin Bike Z2 (25m)", "equipmentLabel": "Spin Bike", "summary": "25 min · 130 W"}
                    ],
                },
            }
            state = store.get_state(
                today_ymd="2026-12-05",
                live_wallboard=live_wb,
                remote_meta={"phoneConnected": True},
                dvr_days=["2026-12-04"],
            )

            self.assertTrue(state["hasBackup"])
            self.assertEqual(state["unit"], "lb")
            self.assertEqual(state["stepIndex"], 15)
            self.assertTrue(state["live"]["phoneConnected"])
            self.assertEqual(state["live"]["activeTitle"], "Lower 2")

            # Dec 4: logged Upper 1 (warmup excluded, volume = 225*29 + 150*20 = 9525 lb) + AirBike
            dec04 = state["days"]["2026-12-04"]
            self.assertTrue(dec04["hasDvr"])
            self.assertEqual(len(dec04["liftsDone"]), 1)
            lift04 = dec04["liftsDone"][0]
            self.assertEqual(lift04["sets"], 5)
            self.assertEqual(lift04["volumeDisp"], 9525)
            self.assertEqual(lift04["clipCount"], 2)
            self.assertEqual(lift04["exercises"][0]["label"], "1A")
            self.assertEqual(lift04["exercises"][0]["summary"], "225×10 · 225×10 · 225×9 lb")
            self.assertEqual(lift04["exercises"][1]["label"], "1B")
            self.assertEqual(lift04["exercises"][1]["summary"], "2×10 @ 150 lb")
            self.assertEqual(len(dec04["cardioDone"]), 1)
            self.assertEqual(dec04["dots"], [{"kind": "strength", "logged": True}, {"kind": "cardio", "logged": True}])

            # Dec 5 (Sat): Lower 2 planned + carryOver 11:1 + overdue extra + liveDone Spin Z2
            dec05 = state["days"]["2026-12-05"]
            planned_titles = [p["title"] for p in dec05["planned"]]
            self.assertIn("Lower 2", planned_titles)
            self.assertIn("Ruck", planned_titles)
            self.assertEqual(dec05["extras"][0]["title"], "Lower 1 (Finish)")
            self.assertEqual(dec05["extras"][0]["exercises"][0]["name"], "Cable Sit Up")
            self.assertEqual(dec05["liveDone"][0]["title"], "Spin Bike Z2 (25m)")

            # Dec 6 (Sun) must be Rest (step 16 was doneEarly on Dec 4, step 17 lands Mon Dec 7 skipping Sun!)
            dec06 = state["days"].get("2026-12-06")
            if dec06:
                self.assertEqual(dec06["planned"], [])
            dec07 = state["days"]["2026-12-07"]
            self.assertTrue(any("Z5 #2" in p["stepTitle"] for p in dec07["planned"]))

            # Nov 28: Ruck dot
            self.assertEqual(state["days"]["2026-11-28"]["dots"], [{"kind": "ruck", "logged": True}])

            # Zero-clutter invariant: never leak RIR or session/exercise notes
            serialized = json.dumps(state)
            self.assertNotIn("SECRET_SESSION_NOTE", serialized)
            self.assertNotIn("SECRET_FORM_CUE", serialized)
            self.assertNotIn("SECRET_BIKE_NOTE", serialized)
            self.assertNotIn("RIR", serialized.upper())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_armory_calendar_routes_and_mission_control_pill(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_cal_routes_"))
        svc = None
        try:
            svc = ac.ArmoryCamService(
                root_dir=tmp,
                ntfy_topic="TestTopic",
                voice_autostart=False,
                share_publish_enabled=False,
            )
            svc.calendar_store.backup_dir = tmp
            app = ac.create_app(svc)
            client = app.test_client()

            home_html = client.get("/").get_data(as_text=True)
            self.assertIn('href="/remote"', home_html)
            self.assertIn('href="/calendar"', home_html)
            self.assertIn("Armory Calendar", home_html)

            remote_html = client.get("/remote").get_data(as_text=True)
            self.assertIn('href="/calendar"', remote_html)

            cal_resp = client.get("/calendar")
            self.assertEqual(cal_resp.status_code, 200)
            cal_html = cal_resp.get_data(as_text=True)
            self.assertIn("ARMORY CALENDAR", cal_html)
            self.assertIn('href="/"', cal_html)
            self.assertIn('href="/remote"', cal_html)
            self.assertIn("AbortController", cal_html)
            self.assertIn("data-retry-cal", cal_html)
            self.assertIn("Could Not Load Calendar", cal_html)

            api_resp = client.get("/api/calendar/state")
            self.assertEqual(api_resp.status_code, 200)
            body = api_resp.get_json()
            self.assertTrue(body["ok"])
            self.assertFalse(body["hasBackup"])
            self.assertIn("days", body)
            self.assertIn("live", body)
        finally:
            if svc is not None:
                svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_denon_and_firetv_voice_command_suite(self) -> None:
        from server.armory_cam import house_audio as ha

        # 1. Lifting / workout phrases must NEVER collide with Denon / Fire TV voice commands
        for no_match in (
            "Hey Jarvis, 225 for 10",
            "Hey Jarvis, add 5",
            "Hey Jarvis, up 5",
            "Hey Jarvis, skip rest",
            "Hey Jarvis, back",
            "Hey Jarvis, go back",
            "Hey Jarvis, pause workout",
            "Hey Jarvis, resume workout",
            "Hey Jarvis, next exercise",
            "Hey Jarvis, volume 225",
            "Hey Jarvis, max",
            "Hey Jarvis, open remote",
            "Hey Jarvis, mute microphone",
            "Hey Jarvis, rewind set",
        ):
            self.assertIsNone(dc.parse_display_voice_command(no_match, wake_word="hey jarvis"), msg=no_match)

        # 2. Denon volume, mute, sound mode, and monitor out parsing
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, volume up", wake_word="hey jarvis")["action"], "vol_up:3")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, turn volume down", wake_word="hey jarvis")["action"], "vol_down:3")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, turn up the music by 5", wake_word="hey jarvis")["action"], "vol_up:5")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, make it louder", wake_word="hey jarvis")["action"], "vol_up:3")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, a little quieter", wake_word="hey jarvis")["action"], "vol_down:3")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, drop the volume by 4", wake_word="hey jarvis")["action"], "vol_down:4")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, set volume to 50", wake_word="hey jarvis")["action"], "vol_set:50")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, set denon to fifty five", wake_word="hey jarvis")["action"], "vol_set:55")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, put volume at 62.5", wake_word="hey jarvis")["action"], "vol_set:62.5")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, set volume to 80", wake_word="hey jarvis")["action"], "vol_set:80")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, mute", wake_word="hey jarvis")["action"], "mute")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, unmute denon", wake_word="hey jarvis")["action"], "unmute")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, movie mode", wake_word="hey jarvis")["action"], "movie_mode")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, tv mode", wake_word="hey jarvis")["action"], "movie_mode")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, treadmill mode", wake_word="hey jarvis")["action"], "treadmill_mode")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, running mode", wake_word="hey jarvis")["action"], "treadmill_mode")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, music mode", wake_word="hey jarvis")["action"], "music_mode")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, 5 channel stereo", wake_word="hey jarvis")["action"], "music_mode")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, dolby music", wake_word="hey jarvis")["action"], "dolby_music")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, multi channel stereo", wake_word="hey jarvis")["action"], "mch_stereo")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, stereo mode", wake_word="hey jarvis")["action"], "stereo")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, direct mode", wake_word="hey jarvis")["action"], "direct")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, pure direct", wake_word="hey jarvis")["action"], "pure_direct")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, denon monitor 1", wake_word="hey jarvis")["action"], "monitor1")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, denon monitor 2", wake_word="hey jarvis")["action"], "monitor2")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, denon dual monitor", wake_word="hey jarvis")["action"], "monitor_auto")

        # 3. Fire TV media, nav, and app launches
        for next_phrase in ("Hey Jarvis, next song", "Hey Jarvis, next track", "Hey Jarvis, skip song", "Hey Jarvis, skip track", "Hey Jarvis, skip"):
            parsed = dc.parse_display_voice_command(next_phrase, wake_word="hey jarvis")
            self.assertEqual(parsed["target"], "music", msg=next_phrase)
            self.assertEqual(parsed["action"], "next", msg=next_phrase)
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, restart this song", wake_word="hey jarvis")["action"], "restart")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, pause the tv", wake_word="hey jarvis")["action"], "pause")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, unpause", wake_word="hey jarvis")["action"], "resume")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, rewind 10 seconds", wake_word="hey jarvis")["action"], "rewind")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, fast forward", wake_word="hey jarvis")["action"], "ffwd")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, fire tv back", wake_word="hey jarvis")["action"], "back")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, cube select", wake_word="hey jarvis")["action"], "select")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, cube down", wake_word="hey jarvis")["action"], "down")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, cube play pause", wake_word="hey jarvis")["action"], "play_pause")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, open youtube", wake_word="hey jarvis")["action"], "app:youtube")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, open amazon music", wake_word="hey jarvis")["action"], "app:amazon_music")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, open netflix", wake_word="hey jarvis")["action"], "app:netflix")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, open hulu", wake_word="hey jarvis")["action"], "app:hulu")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, open disney plus", wake_word="hey jarvis")["action"], "app:disney")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, open hbo max", wake_word="hey jarvis")["action"], "app:max")
        yt_music_cmd = dc.parse_display_voice_command("Hey Jarvis, play workout on youtube music", wake_word="hey jarvis")
        self.assertIsNotNone(yt_music_cmd)
        self.assertEqual(yt_music_cmd["target"], "music")

        # 4. Wake-duck-safe DenonAvrController volume & mute
        denon_state = {"power": "ON", "mv_db": -20.0, "muted": False, "cmds": []}

        def fake_denon_get(url: str, _to: float) -> tuple[int, bytes]:
            if "MainZoneXml" in url:
                mute_tag = "on" if denon_state["muted"] else "off"
                xml = (
                    f"<item><Power><value>{denon_state['power']}</value></Power>"
                    f"<InputFuncSelect><value>MPLAY</value></InputFuncSelect>"
                    f"<MasterVolume><value>{denon_state['mv_db']:.1f}</value></MasterVolume>"
                    f"<Mute><value>{mute_tag}</value></Mute>"
                    f"<SurrMode><value>MCH STEREO</value></SurrMode></item>"
                ).encode("utf-8")
                return 200, xml
            if "formiPhoneAppDirect.xml?" in url:
                cmd = urllib.parse.unquote(url.split("?", 1)[1])
                denon_state["cmds"].append(cmd)
                if cmd == "MUON":
                    denon_state["muted"] = True
                elif cmd == "MUOFF":
                    denon_state["muted"] = False
                elif cmd.startswith("MV") and len(cmd) >= 4 and cmd[2:4].isdigit():
                    whole = int(cmd[2:4])
                    half = 0.5 if len(cmd) > 4 and cmd[4] == "5" else 0.0
                    denon_state["mv_db"] = (whole + half) - 80.0
                return 200, b""
            return 404, b""

        tmp = Path(tempfile.mkdtemp(prefix="armory_denon_firetv_"))
        svc = None
        try:
            cfg = ha.HouseAudioConfig(
                denon_enabled=True,
                denon_host="192.168.1.15",
                denon_duck_enabled=True,
                denon_duck_threshold_db=-60.0,
                denon_duck_drop_db=10.0,
                denon_ramp_steps=1,
                denon_ramp_step_ms=0,
            )
            denon = ha.DenonAvrClient(
                lambda: cfg,
                http_get=fake_denon_get,
                sleep_fn=lambda _s: None,
                state_dir=tmp,
            )

            # Unducked adjust + safety clamp
            r_up = denon.adjust_volume_abs(3.0)
            self.assertTrue(r_up["ok"])
            self.assertEqual(r_up["volumeAbs"], 63.0)
            self.assertEqual(r_up["speech"], "Volume 63")
            self.assertIn("MV63", denon_state["cmds"])

            r_clamp = denon.set_volume_abs(90.0)
            self.assertEqual(r_clamp["volumeAbs"], 80.0)
            self.assertEqual(denon_state["mv_db"], 0.0)

            # Wake-ducked adjust computes off pre-duck _saved_db (-20.0 -> abs 60) and restores to new target (abs 65)
            denon_state["mv_db"] = -20.0
            denon_state["cmds"].clear()
            duck = denon.begin_wake_duck(max_hold_sec=10.0, use_cache_sec=0.0)
            self.assertTrue(duck["ducked"])
            self.assertEqual(denon_state["mv_db"], -30.0)
            r_duck_up = denon.adjust_volume_abs(5.0)
            self.assertTrue(r_duck_up["ok"])
            self.assertEqual(r_duck_up["volumeAbs"], 65.0)
            self.assertTrue(r_duck_up["deferredToDuckRestore"])
            restored = denon.end_wake_duck()
            self.assertTrue(restored["restored"])
            self.assertEqual(denon_state["mv_db"], -15.0)

            # Wake-ducked lowering below _ducked_db sends immediately & keeps lower target
            denon_state["mv_db"] = -20.0
            denon_state["cmds"].clear()
            denon.begin_wake_duck(max_hold_sec=10.0, use_cache_sec=0.0)
            r_quieter = denon.set_volume_abs(40.0)
            self.assertTrue(r_quieter["ok"])
            self.assertFalse(r_quieter["deferredToDuckRestore"])
            self.assertEqual(denon_state["mv_db"], -40.0)
            denon.end_wake_duck()
            self.assertEqual(denon_state["mv_db"], -40.0)

            # Muting while wake-ducked clears duck restore so Denon stays muted
            denon_state["mv_db"] = -20.0
            denon_state["cmds"].clear()
            denon.begin_wake_duck(max_hold_sec=10.0, use_cache_sec=0.0)
            r_mute = denon.set_mute(True)
            self.assertTrue(r_mute["ok"])
            self.assertTrue(denon_state["muted"])
            denon_state["cmds"].clear()
            denon.end_wake_duck()
            self.assertFalse(any(c.startswith("MV") for c in denon_state["cmds"]))
            self.assertTrue(denon_state["muted"])

            # 5. Controller + Service voice dispatch
            adb_cmds: list[list[str]] = []

            def fake_adb(cmd: list[str], _to: float) -> tuple[int, str, str]:
                adb_cmds.append(cmd)
                if "devices" in cmd:
                    return 0, "List of devices attached\n192.168.1.151:5555\tdevice\n", ""
                return 0, "connected", ""

            svc = ac.ArmoryCamService(
                root_dir=tmp / "svc",
                ntfy_topic="TestTopic",
                voice_autostart=False,
                share_publish_enabled=False,
            )
            svc.voice.cfg.wake_word = "hey jarvis"
            svc.house_audio.denon = denon
            svc.displays.denon = denon
            svc.displays.adb = ac.FireTvAdbController(adb_bin="adb", runner=fake_adb, settle_sec=0.0)
            svc.displays._sleep = lambda _s: None

            r_svc_vol = svc._handle_local_voice_command("Hey Jarvis, set volume to 50")
            self.assertIsNotNone(r_svc_vol)
            self.assertTrue(r_svc_vol["ok"])
            self.assertEqual(r_svc_vol["speech"], "Volume 50")
            self.assertEqual(denon_state["mv_db"], -30.0)
            self.assertFalse(denon_state["muted"])

            r_svc_next = svc._handle_local_voice_command("Hey Jarvis, skip song")
            self.assertIsNotNone(r_svc_next)
            self.assertTrue(r_svc_next["ok"])
            self.assertEqual(r_svc_next["speech"], "Next track")
            self.assertTrue(any(c[-3:] == ["input", "keyevent", "87"] for c in adb_cmds))

            r_rew = svc.displays.execute("music", "rewind")
            self.assertTrue(r_rew["ok"])
            self.assertTrue(any(c[-3:] == ["input", "keyevent", "89"] for c in adb_cmds))

            r_back = svc.displays.execute("cube", "back")
            self.assertTrue(r_back["ok"])
            self.assertTrue(any(c[-3:] == ["input", "keyevent", "4"] for c in adb_cmds))

            r_app = svc.displays.execute("cube", "app:netflix")
            self.assertTrue(r_app["ok"])
            self.assertTrue(any("com.netflix.ninja" in " ".join(c) for c in adb_cmds))
        finally:
            if svc is not None:
                svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_idle_continuation_window_bare_resume_and_voice_audit_web_viewer(self) -> None:
        from unittest import mock
        import display_control as dc
        import nightly_voice_audit as nva
        import room_voice as rv

        # 1. Bare "resume" / "pause" match when idle (workout_active=False), never when workout_active=True
        r_idle_res = dc.parse_display_voice_command("Hey Jarvis, resume.", wake_word="hey jarvis", workout_active=False)
        self.assertIsNotNone(r_idle_res)
        self.assertEqual((r_idle_res["target"], r_idle_res["action"]), ("music", "resume"))

        r_idle_pause = dc.parse_display_voice_command("Hey Jarvis, pause", wake_word="hey jarvis", workout_active=False)
        self.assertIsNotNone(r_idle_pause)
        self.assertEqual((r_idle_pause["target"], r_idle_pause["action"]), ("music", "pause"))

        self.assertIsNone(dc.parse_display_voice_command("Hey Jarvis, resume.", wake_word="hey jarvis", workout_active=True))
        self.assertIsNone(dc.parse_display_voice_command("Hey Jarvis, pause", wake_word="hey jarvis", workout_active=True))

        # 2. RoomVoiceService 3.0s silent idle local-command continuation window
        duck_events: list[str] = []
        spoken: list[str] = []
        local_calls: list[str] = []

        def _local_cmd(txt: str) -> dict[str, Any]:
            if "close the gym" in txt.lower():
                local_calls.append(txt)
                return {"handled": True, "speech": "Gym closed", "ackText": "✓ Gym closed"}
            return {"handled": False}

        svc_v = rv.RoomVoiceService(
            config=rv.RoomVoiceConfig(
                wake_word="hey jarvis",
                wake_engine="openwakeword",
                wake_threshold=0.46,
                speaker_readback=True,
                aec_enabled=True,
            ),
            speak_fn=lambda txt: (spoken.append(txt), True)[1],
            on_fallback_transcript=lambda _txt: False,
            local_command_handler=_local_cmd,
            wake_duck_callbacks={
                "begin": lambda: (duck_events.append("begin"), {"ducked": True, "dropDb": 1.0, "fromDb": -30.0, "toDb": -31.0})[1],
                "end": lambda: duck_events.append("end"),
            },
            allow_hardware_audio=False,
        )
        svc_v.context_active = False
        svc_v.wallboard_active = False
        svc_v._wake_duck_held = True

        # High-confidence OWW fragment ("Hey Jarvis, turn off.") drops as idle_tv_non_local and releases duck immediately
        r_frag = svc_v._emit_transcript(
            "Hey Jarvis, turn off.",
            latency_ms=140,
            from_oww=True,
            oww_score=0.985,
            aec_active_at_wake=True,
        )
        self.assertFalse(r_frag["emitted"])
        self.assertTrue(r_frag.get("idleDropped"))
        for _ in range(20):
            if "end" in duck_events:
                break
            time.sleep(0.02)
        self.assertIn("end", duck_events)
        self.assertGreater(svc_v._idle_local_grace_until_ms, int(time.time() * 1000) + 1500)

        # TV chatter during the 3s continuation window is dropped 100% silently (zero speech, keeps window alive)
        r_tv = svc_v._emit_transcript("you think?", latency_ms=110, from_rescue=True, rescue_score=0.99)
        self.assertFalse(r_tv["emitted"])
        self.assertTrue(r_tv.get("rescueDropped"))
        self.assertEqual(spoken, [])
        self.assertEqual(local_calls, [])

        # Real follow-up local command ("close the gym") within 3s executes cleanly without SSE/App-not-connected
        r_follow = svc_v._emit_transcript("close the gym", latency_ms=120, from_rescue=True, rescue_score=0.99)
        self.assertTrue(r_follow["emitted"])
        self.assertTrue(r_follow.get("localHandled"))
        self.assertEqual(local_calls, ["Hey Jarvis, close the gym"])
        self.assertEqual(spoken, ["Gym closed"])
        self.assertEqual(svc_v._idle_local_grace_until_ms, 0)

        # 3. Audit ground truth fuzzy match ("Hey, George, open the gym") + After-Action diagnosis + ntfy payload (no .md)
        self.assertEqual(
            nva.extract_wake_phrase_hits("Hey, George, open the gym.", wake_words=["hey jarvis"]),
            (True, "open the gym"),
        )
        self.assertEqual(
            nva.extract_wake_phrase_hits("Hey George, how are you doing?", wake_words=["hey jarvis"])[0],
            False,
        )

        tmp = Path(tempfile.mkdtemp(prefix="armory_audit_web_"))
        try:
            audits_dir = tmp / "audits"
            logs_dir = tmp / "logs"
            audits_dir.mkdir(parents=True, exist_ok=True)
            logs_dir.mkdir(parents=True, exist_ok=True)

            base_ts = 1_796_438_719_337
            events = [
                {"kind": "wake_tier1", "tsMs": base_ts + 980, "score": 0.985, "threshold": 0.55, "ducked": True},
                {
                    "kind": "utterance",
                    "tier": "tier1_oww",
                    "source": "mic",
                    "utteranceTsMs": base_ts + 2596,
                    "tsMs": base_ts + 2598,
                    "emitted": False,
                    "idleDropped": True,
                    "reason": "idle_tv_non_local",
                    "transcript": "Hey Jarvis, turn off.",
                    "owwScore": 0.985,
                },
                {
                    "kind": "utterance",
                    "tier": "tier2_rescue",
                    "source": "mic",
                    "utteranceTsMs": base_ts + 3511,
                    "tsMs": base_ts + 3511,
                    "emitted": False,
                    "rescueDropped": True,
                    "transcript": "close the gym",
                    "rescueScore": 0.99,
                },
                {
                    "kind": "utterance",
                    "tier": "tier2_rescue",
                    "source": "mic",
                    "utteranceTsMs": base_ts - 4_331_699,
                    "tsMs": base_ts - 4_320_941,
                    "emitted": True,
                    "localHandled": True,
                    "transcript": "Hey Jarvis, open the gym.",
                    "ackText": "✓ Gym opened",
                },
            ]
            (logs_dir / "voice_events.jsonl").write_text(
                "\n".join(json.dumps(e) for e in events) + "\n",
                encoding="utf-8",
            )
            summary = {
                "skipped": False,
                "date": "2026-12-04",
                "generatedAt": "2026-12-05T04:23:28",
                "elapsedSec": 12.3,
                "whisperModel": "medium.en",
                "whisperDevice": "cuda/int8_float16",
                "wakeWords": ["hey jarvis"],
                "audioMinutes": 10.0,
                "refCoveragePct": 80.0,
                "windows": [{"startMs": base_ts - 5_000_000, "endMs": base_ts + 60_000}],
                "scorecard": {
                    "source": "voice_events.jsonl",
                    "totalCommands": 2,
                    "landed": 0,
                    "tier1Hits": 0,
                    "tier2Hits": 0,
                    "missed": 2,
                    "falseDucks": 0,
                    "falseEmits": 1,
                    "btButtonEmits": 0,
                    "manualWakeEmits": 0,
                    "hitRatePct": 0.0,
                    "tier1RatePct": 0.0,
                    "score": -70.0,
                },
                "baselineSweep": {
                    "label": "hey_jarvis_v0.1 thr=0.46",
                    "score": -70.0,
                    "landed": 0,
                    "total_commands": 2,
                    "tier1_hits": 0,
                    "false_ducks": 0,
                    "false_emits": 1,
                },
                "leaderboard": [],
                "commands": [
                    {
                        "offset_sec": 100.0,
                        "ts_ms": base_ts,
                        "clock": "21:45:19",
                        "transcript": "Hey Jarvis, turn off, close the gym.",
                        "mic_db": -23.8,
                        "bg_db": -37.4,
                        "ref_db": -54.3,
                        "snr_db": 13.6,
                        "oww_peak": 0.985,
                        "status": "MISSED",
                    },
                    {
                        "offset_sec": 105.6,
                        "ts_ms": base_ts + 5660,
                        "clock": "21:45:24",
                        "transcript": "Hey Jarvis, close the gym. Wow.",
                        "mic_db": -33.6,
                        "bg_db": -30.0,
                        "ref_db": -56.0,
                        "snr_db": -3.6,
                        "oww_peak": 0.001,
                        "status": "MISSED",
                    },
                ],
                "tuning": {"applied": False, "proposed": False, "reason": "Optimal", "recommendedDelta": {}},
                "anomalies": {"needsReview": True, "reasons": ["2 missed"], "aecStats": {"count": 25, "lineInMedianDb": -53.2, "erleMedianDb": 4.1, "erleP90Db": 8.8}},
            }
            aa = nva.diagnose_audit_after_action(summary, events)
            summary["afterAction"] = aa
            self.assertEqual(aa["missAnalyses"][0]["category"], "split_utterance_idle_drop")
            self.assertEqual(aa["missAnalyses"][1]["category"], "likely_tv_crosstalk_or_hallucination")
            self.assertEqual(aa["unmatchedEmitAnalyses"][0]["category"], "likely_real_command_missed_by_audit")
            self.assertGreaterEqual(len(aa["proposedModifications"]), 3)
            self.assertEqual(aa["adjustedScorecard"]["realCommandsTotal"], 2)
            self.assertEqual(aa["adjustedScorecard"]["realCommandsLanded"], 1)
            self.assertEqual(aa["adjustedScorecard"]["trueFalseEmits"], 0)

            md_p = audits_dir / "2026-12-04_voice_audit.md"
            md_p.write_text(nva.render_markdown_report(summary), encoding="utf-8")
            # Write JSON WITHOUT afterAction to verify API dynamically synthesizes it on demand
            legacy_summary = {k: v for k, v in summary.items() if k != "afterAction"}
            (audits_dir / "2026-12-04_voice_audit.json").write_text(json.dumps(legacy_summary), encoding="utf-8")
            (audits_dir / "reviewed_2026-12-04.json").write_text(
                json.dumps({"date": "2026-12-04", "reviewed": True, "reviewedAt": "2026-12-05T07:20:00", "verdictTitle": "Verified 1/2", "verdictBody": "Split utterance fixed."}),
                encoding="utf-8",
            )

            ntfy_payload = nva.build_morning_ntfy_payload(summary, md_p)
            self.assertNotIn(".md", ntfy_payload["message"])
            self.assertNotIn(".md", ntfy_payload["title"])
            self.assertEqual(ntfy_payload["clickUrl"], "http://192.168.1.152:8766/voice-audit/2026-12-04")
            self.assertEqual(ntfy_payload["actions"], "view, Open Report, http://192.168.1.152:8766/voice-audit/2026-12-04")

            (audits_dir / "pending_morning_notify.json").write_text(json.dumps(ntfy_payload), encoding="utf-8")
            fake_ntfy = tmp / "send_ntfy.py"
            fake_ntfy.write_text("# stub", encoding="utf-8")
            with mock.patch.object(nva.subprocess, "run", return_value=mock.Mock(returncode=0, stdout="ok", stderr="")) as m_run:
                deliv = nva.deliver_pending_notification(root_dir=tmp, ntfy_script=fake_ntfy)
            self.assertTrue(deliv["sent"])
            passed_cmd = m_run.call_args[0][0]
            self.assertIn("--url", passed_cmd)
            self.assertIn(ntfy_payload["clickUrl"], passed_cmd)
            self.assertIn("--actions", passed_cmd)
            self.assertIn(ntfy_payload["actions"], passed_cmd)

            # 4. Flask Voice Audit Viewer & API routes
            svc = ac.ArmoryCamService(
                root_dir=tmp,
                ntfy_topic="TestTopic",
                voice_autostart=False,
                share_publish_enabled=False,
            )
            try:
                app = ac.create_app(svc)
                client = app.test_client()

                r_html = client.get("/voice-audit/2026-12-04")
                self.assertEqual(r_html.status_code, 200)
                self.assertIn(b"Armory Voice After-Action Report", r_html.data)

                r_list = client.get("/api/voice/audits")
                self.assertEqual(r_list.status_code, 200)
                aud_list = r_list.get_json()["audits"]
                self.assertEqual(len(aud_list), 1)
                self.assertEqual(aud_list[0]["slug"], "2026-12-04")
                self.assertTrue(aud_list[0]["reviewed"])

                r_det = client.get("/api/voice/audits/2026-12-04")
                self.assertEqual(r_det.status_code, 200)
                det = r_det.get_json()
                self.assertTrue(det["ok"])
                self.assertEqual(det["review"]["verdictTitle"], "Verified 1/2")
                self.assertEqual(det["summary"]["afterAction"]["missAnalyses"][0]["category"], "split_utterance_idle_drop")
                self.assertIn("After-Action Diagnosis", det["markdown"])

                # Path traversal / bad slug rejected
                self.assertEqual(client.get("/api/voice/audits/bad.slug!").status_code, 400)
                self.assertEqual(client.get("/voice-audit/bad.slug!").status_code, 400)
                self.assertEqual(client.get("/api/voice/audits/2026-99-99").status_code, 404)
            finally:
                svc.stop_background()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_cube_wake_verify_resume_and_error_chime_pcm(self) -> None:
        import display_control as dc
        import room_voice as rv
        import numpy as np

        # 1. _load_error_chime_pcm produces a gentle descending chime (peak <= 0.40)
        pcm, sr = rv._load_error_chime_pcm()
        self.assertGreater(pcm.size, int(sr * 0.12))
        self.assertLessEqual(float(np.max(np.abs(pcm))), 0.40)

        # 2. Asleep Cube: wakes (224), sends 126, detects not-yet-playing, sends 85 fallback -> playing!
        tmp = Path(tempfile.mkdtemp(prefix="armory_cube_resume_"))
        try:
            cmds_asleep: list[list[str]] = []
            play_state = {"calls": 0}

            def fake_adb_asleep(cmd: list[str], _to: float) -> tuple[int, str, str]:
                cmds_asleep.append(cmd)
                joined = " ".join(cmd)
                if "devices" in joined:
                    return 0, "List of devices attached\n192.168.1.151:5555\tdevice\n", ""
                if "dumpsys power" in joined:
                    return 0, "  mWakefulness=Asleep\nDisplay Power: state=OFF\n", ""
                if "dumpsys media_session" in joined:
                    play_state["calls"] += 1
                    if play_state["calls"] == 1:
                        return 0, (
                            "package=com.amazon.alexamediaplayer.runtime.ftv\n"
                            "active=false\n"
                            "state=PlaybackState {state=0, speed=0.0}\n"
                        ), ""
                    return 0, (
                        "package=com.amazon.alexamediaplayer.runtime.ftv\n"
                        "active=true\n"
                        "state=PlaybackState {state=3, speed=1.0}\n"
                    ), ""
                return 0, "connected", ""

            ctl1 = dc.GymDisplayController(
                config=dc.GymDisplaysConfig(cube_host="192.168.1.151", cube_adb_port=5555),
                adb_controller=ac.FireTvAdbController(adb_bin="adb", runner=fake_adb_asleep, settle_sec=0.0),
                sleep_fn=lambda _s: None,
                allow_network=False,
                state_dir=tmp,
            )
            r1 = ctl1.execute("music", "resume")
            self.assertTrue(r1["ok"])
            self.assertTrue(r1["woke"])
            self.assertTrue(r1["verifiedPlaying"])
            self.assertEqual(r1["attempts"], 2)
            key_seq1 = [c[-1] for c in cmds_asleep if len(c) >= 3 and c[-3:-1] == ["input", "keyevent"]]
            self.assertEqual(key_seq1, ["224", "126", "85"])

            # 3. Already Awake Cube that starts playing immediately on 126: NO wakeup (224) and NO toggle (85)!
            cmds_awake: list[list[str]] = []

            def fake_adb_awake(cmd: list[str], _to: float) -> tuple[int, str, str]:
                cmds_awake.append(cmd)
                joined = " ".join(cmd)
                if "devices" in joined:
                    return 0, "List of devices attached\n192.168.1.151:5555\tdevice\n", ""
                if "dumpsys power" in joined:
                    return 0, "  mWakefulness=Awake\nDisplay Power: state=ON\n", ""
                if "dumpsys media_session" in joined:
                    return 0, (
                        "package=com.amazon.firetv.youtube\nactive=false\nstate=PlaybackState {state=3, speed=0.0}\n"
                        "package=com.amazon.alexamediaplayer.runtime.ftv\nactive=true\nstate=PlaybackState {state=3, speed=1.0}\n"
                    ), ""
                return 0, "connected", ""

            ctl2 = dc.GymDisplayController(
                config=dc.GymDisplaysConfig(cube_host="192.168.1.151", cube_adb_port=5555),
                adb_controller=ac.FireTvAdbController(adb_bin="adb", runner=fake_adb_awake, settle_sec=0.0),
                sleep_fn=lambda _s: None,
                allow_network=False,
                state_dir=tmp,
            )
            r2 = ctl2.execute("music", "resume")
            self.assertTrue(r2["ok"])
            self.assertFalse(r2["woke"])
            self.assertTrue(r2["verifiedPlaying"])
            self.assertEqual(r2["attempts"], 1)
            key_seq2 = [c[-1] for c in cmds_awake if len(c) >= 3 and c[-3:-1] == ["input", "keyevent"]]
            self.assertEqual(key_seq2, ["126"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_cardio_nodes_monitor_routes_and_html(self) -> None:
        arp_sample = (
            "Interface: 192.168.1.152 --- 0xf\n"
            "  192.168.1.9           58-e6-c5-19-b7-b4     dynamic\n"
            "  192.168.1.142         58-e6-c5-19-a6-84     dynamic\n"
        )
        arp_map = cn.parse_arp_table(arp_sample)
        self.assertEqual(arp_map.get("58e6c519b7b4"), "192.168.1.9")
        self.assertEqual(arp_map.get("58e6c519a684"), "192.168.1.142")

        # Validate safe command allowlist
        self.assertEqual(cn.validate_spin_command("set_level:22"), "SET_LEVEL:22")
        self.assertEqual(cn.validate_spin_command("ota_mode"), "OTA_MODE")
        with self.assertRaises(ValueError):
            cn.validate_spin_command("SET_LEVEL:999")
        with self.assertRaises(ValueError):
            cn.validate_spin_command("DROP_TABLE")

        # Monitor with mocked HTTP (including ARP fallback for Air) + passive BLE for Spin
        def fake_json(url: str, _to: float) -> dict[str, object]:
            if url.startswith("http://192.168.1.9/"):
                return {"speed_mph": 0.0, "incline_pct": 0.0, "ble_connected": False, "rssi": -66, "uptime_sec": 42}
            if url.startswith("http://192.168.1.142/"):
                return {"watts": 132.0, "cadence_rpm": 45.0, "ble_connected": True, "ble_sleeping": False, "uptime_s": 88}
            raise OSError("unreachable")

        wb_state = {"workoutActive": False}
        mon = cn.CardioNodesMonitor(
            allow_network=False,
            wallboard_state_fn=lambda: wb_state,
            http_get_json_fn=fake_json,
            http_get_text_fn=lambda _u, _t: "",
            arp_map_fn=lambda: arp_map,
            ble_scan_fn=lambda _t: {"address": cn.SPIN_BLE_MAC, "name": cn.SPIN_BLE_NAME, "rssi": -58},
            ble_probe_fn=lambda _t: {"dev": "spin", "w": 129, "cad": 84.0, "lvl": 24.0, "tlvl": 24, "pot": 1150, "pos": 8500, "mode": 0, "tgt_w": 0, "sg": 220, "ma": 750, "ratio": 4.557},
            ble_cmd_fn=lambda cmd, _t: {"dev": "spin", "w": 0, "cad": 0.0, "lvl": 20.0, "tlvl": 20, "pot": 1000, "pos": 7000, "mode": 0, "tgt_w": 0, "sg": 250, "ma": 750, "ratio": 4.557},
        )
        snap = mon.refresh_now()
        nodes = snap["nodes"]
        self.assertTrue(nodes["tread"]["online"])
        self.assertEqual(nodes["tread"]["state"], "up")
        self.assertEqual(nodes["tread"]["url"], "http://192.168.1.9/")
        self.assertTrue(nodes["air"]["online"])
        self.assertEqual(nodes["air"]["state"], "active")
        self.assertEqual(nodes["air"]["ip"], "192.168.1.142")
        self.assertEqual(nodes["air"]["summary"], "132 W")
        self.assertTrue(nodes["spin"]["online"])
        self.assertEqual(nodes["spin"]["state"], "up")
        self.assertEqual(nodes["spin"]["url"], "/spin")
        self.assertEqual(nodes["spin"]["rssi"], -58)

        # Wallboard active Spin workout -> state="active" without touching BLE
        wb_state.update({"workoutActive": True, "equipment": "spin", "watts": 128})
        snap2 = mon.refresh_now()
        self.assertEqual(snap2["nodes"]["spin"]["state"], "active")
        self.assertEqual(snap2["nodes"]["spin"]["transport"], "ble-in-use")
        wb_state.update({"workoutActive": False, "equipment": ""})

        # On-demand BLE probe & command
        pr = mon.probe_spin_telemetry()
        self.assertTrue(pr["ok"])
        self.assertEqual(pr["telemetry"]["w"], 129)
        cr = mon.send_spin_command("SET_LEVEL:20")
        self.assertTrue(cr["ok"])

        # Flask routes & HTML pills / top links
        tmp = Path(tempfile.mkdtemp(prefix="armory_cardio_test_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp, voice_autostart=False)
            svc.cardio_nodes = mon
            app = ac.create_app(svc)
            client = app.test_client()

            r_home = client.get("/")
            self.assertEqual(r_home.status_code, 200)
            html_home = r_home.get_data(as_text=True)
            self.assertIn('id="espPillTread"', html_home)
            self.assertIn('id="espPillSpin"', html_home)
            self.assertIn('id="espPillAir"', html_home)

            r_spin = client.get("/spin")
            self.assertEqual(r_spin.status_code, 200)
            html_spin = r_spin.get_data(as_text=True)
            self.assertIn('href="/"', html_spin)
            self.assertIn("Mission Control", html_spin)

            r_status = client.get("/api/status")
            self.assertEqual(r_status.status_code, 200)
            st_json = r_status.get_json()
            self.assertIn("cardioNodes", st_json)
            self.assertIn("tread", st_json["cardioNodes"]["nodes"])
            self.assertIn("spin", st_json["cardioNodes"]["nodes"])
            self.assertIn("air", st_json["cardioNodes"]["nodes"])

            r_c = client.get("/api/cardio/status")
            self.assertEqual(r_c.status_code, 200)
            self.assertEqual(r_c.get_json()["nodes"]["air"]["summary"], "132 W")

            r_bad = client.post("/api/spin/cmd", json={"cmd": "INVALID_CMD"})
            self.assertEqual(r_bad.status_code, 400)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_decode_chunk_keyframes_devnull_and_timeout_cpu_fallback(self) -> None:
        frame_bytes = nmc.SCAN_FRAME_W * nmc.SCAN_FRAME_H * 3
        fake_frame = b"\x2a" * frame_bytes
        calls: list[dict[str, object]] = []

        class _HangingCudaStdout:
            def __init__(self, killed_evt: threading.Event) -> None:
                self._killed = killed_evt
                self.closed = False

            def read(self, _n: int) -> bytes:
                self._killed.wait(timeout=3.0)
                return b""

            def close(self) -> None:
                self.closed = True

        class _FakeCpuStdout:
            def __init__(self, payload: bytes) -> None:
                self._buf = payload
                self._off = 0
                self.closed = False

            def read(self, n: int) -> bytes:
                if self._off >= len(self._buf):
                    return b""
                chunk = self._buf[self._off : self._off + n]
                self._off += len(chunk)
                return chunk

            def close(self) -> None:
                self.closed = True

        class _FakeProc:
            def __init__(self, cmd: list[str], *, hang: bool = False) -> None:
                self._hang = hang
                self._killed = threading.Event()
                self.killed_count = 0
                self.returncode: int | None = None
                self.stdout = _HangingCudaStdout(self._killed) if self._hang else _FakeCpuStdout(fake_frame)

            def poll(self) -> int | None:
                return self.returncode

            def kill(self) -> None:
                self.killed_count += 1
                self.returncode = -9
                self._killed.set()

            def wait(self, timeout: float | None = None) -> int:
                if self._hang and not self._killed.is_set():
                    raise subprocess.TimeoutExpired(cmd="ffmpeg", timeout=timeout or 1.0)
                if self.returncode is None:
                    self.returncode = 0
                return self.returncode

        created: list[_FakeProc] = []
        hang_next = [False]

        def fake_popen(cmd: list[str], **kwargs: object) -> _FakeProc:
            calls.append({"cmd": list(cmd), "stderr": kwargs.get("stderr")})
            proc = _FakeProc(cmd, hang=hang_next[0])
            created.append(proc)
            return proc

        with mock.patch.object(nmc.subprocess, "Popen", side_effect=fake_popen):
            frames = nmc._decode_chunk_keyframes(
                Path("raw_20261201_095156.ts"),
                "ffmpeg",
                use_cuda=True,
                timeout_sec=1.0,
            )
            hang_next[0] = True
            frames_hung = nmc._decode_chunk_keyframes(
                Path("raw_20261201_095656.ts"),
                "ffmpeg",
                use_cuda=True,
                timeout_sec=0.5,
            )

        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0]["stderr"], subprocess.DEVNULL)
        self.assertEqual(calls[1]["stderr"], subprocess.DEVNULL)
        self.assertNotIn("-hwaccel", calls[0]["cmd"])
        self.assertNotIn("-hwaccel", calls[1]["cmd"])
        self.assertEqual(len(frames), 1)
        self.assertEqual(int(frames[0][0, 0, 0]), 0x2A)
        self.assertGreaterEqual(created[1].killed_count, 1)
        self.assertEqual(frames_hung, [])


class TestOrphanedRecordingWatchdog(unittest.TestCase):
    def test_orphaned_recording_watchdog_respects_live_clients_and_stops_abandoned_sessions(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_orphan_wd_"))
        svc = ac.ArmoryCamService(root_dir=tmp, voice_autostart=False)
        try:
            svc.start_session("sess_orphan_1", "Lower 1 (Finish)")
            tape_dir = svc.tapes_root / "sess_orphan_1"
            self.assertTrue(tape_dir.is_dir())
            t0 = svc._session_last_activity_mono
            self.assertGreater(t0, 0.0)

            # 1. Live wallboard workout keeps recording alive even past orphan timeout
            svc.wallboard.workout_active = True
            svc.wallboard.last_active_push_ms = int(time.time() * 1000)
            self.assertFalse(
                svc.check_orphaned_recording_watchdog(
                    now_mono=t0 + 2500.0,
                    orphan_timeout_sec=1800.0,
                )
            )
            self.assertTrue(svc.recording)

            # 2. Live SSE voice client also keeps recording alive
            svc.wallboard.workout_active = False
            svc.wallboard.last_active_push_ms = 0
            with svc.voice.lock:
                svc.voice.sse_clients = 1
                svc.voice.context_active = True
            self.assertFalse(
                svc.check_orphaned_recording_watchdog(
                    now_mono=t0 + 5000.0,
                    orphan_timeout_sec=1800.0,
                )
            )
            self.assertTrue(svc.recording)

            # 3. Disconnect phone & wallboard -> auto-stops after orphan timeout, preserving tape files
            with svc.voice.lock:
                svc.voice.sse_clients = 0
                svc.voice.context_active = False
            self.assertFalse(
                svc.check_orphaned_recording_watchdog(
                    now_mono=t0 + 5500.0,
                    orphan_timeout_sec=1800.0,
                )
            )
            self.assertTrue(
                svc.check_orphaned_recording_watchdog(
                    now_mono=t0 + 5000.0 + 1850.0,
                    orphan_timeout_sec=1800.0,
                )
            )
            self.assertFalse(svc.recording)
            self.assertIsNone(svc.active_session_id)
            self.assertTrue((tape_dir / "session.json").is_file())

            # 4. Paused session survives past 30m active timeout and auto-stops past 4h paused timeout
            svc.start_session("sess_orphan_2", "Upper 1")
            svc.pause_session("sess_orphan_2")
            t_pause = svc._session_last_activity_mono
            self.assertFalse(
                svc.check_orphaned_recording_watchdog(
                    now_mono=t_pause + 2500.0,
                    orphan_timeout_sec=1800.0,
                    paused_timeout_sec=14400.0,
                )
            )
            self.assertTrue(svc.recording)
            self.assertTrue(svc.paused)
            self.assertTrue(
                svc.check_orphaned_recording_watchdog(
                    now_mono=t_pause + 14450.0,
                    orphan_timeout_sec=1800.0,
                    paused_timeout_sec=14400.0,
                )
            )
            self.assertFalse(svc.recording)
            self.assertFalse(svc.paused)
            self.assertIsNone(svc.active_session_id)
        finally:
            svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)


class TestCompactorScoring(unittest.TestCase):
    def test_score_chunk_frames_compares_adjacent_single_keyframe_bins(self) -> None:
        try:
            from server.armory_cam import nightly_motion_compactor as nmc
        except ImportError:
            import nightly_motion_compactor as nmc

        cam = ac.CameraConfig(name="Rack Cam", slug="rack_cam", rtsp_url="", enabled=True, defish=False)
        dark = np.zeros((270, 480, 3), dtype=np.uint8)
        bright = np.full((270, 480, 3), 220, dtype=np.uint8)
        # 5 keyframes across 10s -> exactly 1 keyframe per 2s bin
        frames = [dark.copy(), dark.copy(), bright.copy(), bright.copy(), bright.copy()]
        ch = {"path": Path("raw_20261206_151125.ts"), "startMs": 1_796_587_885_000, "endMs": 1_796_587_895_000}
        samples = nmc._score_chunk_frames(ch, frames, [cam], prev_by_view={}, full_frame_only=True)
        self.assertEqual(len(samples), 5)
        self.assertLess(samples[1]["energy"], 0.5)
        self.assertGreater(samples[2]["energy"], 50.0)


class TestSecurityWorkoutBlocks(unittest.TestCase):
    def test_day_timeline_exposes_workout_blocks_and_stream_muxes_room_audio(self) -> None:
        from datetime import timedelta

        ff = ac.resolve_tool_bin("ffmpeg", "ARMORY_CAM_FFMPEG")
        fp = ac.resolve_tool_bin("ffprobe", "ARMORY_CAM_FFPROBE")
        if not ((shutil.which(ff) or Path(ff).is_file()) and (shutil.which(fp) or Path(fp).is_file())):
            self.skipTest("ffmpeg/ffprobe unavailable")

        tmp = Path(tempfile.mkdtemp(prefix="armory_sec_wk_"))
        svc = ac.ArmoryCamService(root_dir=tmp, voice_autostart=False)
        try:
            svc.cameras = [
                ac.CameraConfig(name="Rack Cam", slug="rack_cam", rtsp_url="", enabled=True, defish=False),
                ac.CameraConfig(name="Smith Cam", slug="smith_cam", rtsp_url="", enabled=True, defish=False),
            ]
            # Base day: 2026-12-07 10:00:00 -> motion event, 20:00:00 -> workout tape
            day_str = "2026-12-07"
            mot_dt = datetime(2026, 12, 7, 10, 0, 0)
            wk_dt = datetime(2026, 12, 7, 20, 0, 0)
            mot_s_ms = int(mot_dt.timestamp() * 1000)
            wk_s_ms = int(wk_dt.timestamp() * 1000)

            mot_dir = svc.tapes_root / f"motion_{day_str}"
            (mot_dir / "rack_cam").mkdir(parents=True, exist_ok=True)
            (mot_dir / "session.json").write_text(
                json.dumps({"sessionId": f"motion_{day_str}", "name": "24/7 Motion", "kind": "motion", "startedMs": mot_s_ms, "audioMuxed": True}),
                encoding="utf-8",
            )
            (mot_dir / "motion_events.json").write_text(
                json.dumps({
                    "version": 1,
                    "events": [{
                        "startMs": mot_s_ms,
                        "endMs": mot_s_ms + 4000,
                        "durationSec": 4,
                        "peakMs": mot_s_ms + 2000,
                        "peakEnergy": 8.5,
                        "triggerCameras": ["Rack Cam"],
                        "personDetected": True,
                        "personCount": 1,
                        "personMaxConf": 0.9,
                    }],
                }),
                encoding="utf-8",
            )

            wk_dir = svc.tapes_root / "sess_wk_test"
            (wk_dir / "rack_cam").mkdir(parents=True, exist_ok=True)
            (wk_dir / "smith_cam").mkdir(parents=True, exist_ok=True)
            (wk_dir / "session.json").write_text(
                json.dumps({"sessionId": "sess_wk_test", "name": "Lower 2", "kind": "workout", "startedMs": wk_s_ms}),
                encoding="utf-8",
            )

            def _make_vid_ts(out_p: Path, has_aud: bool = False) -> None:
                cmd = [
                    ff, "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi", "-i", "color=c=navy:s=320x180:r=10:d=2",
                    *(["-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=2"] if has_aud else []),
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                    *(["-c:a", "aac", "-b:a", "64k"] if has_aud else ["-an"]),
                    "-f", "mpegts", str(out_p),
                ]
                subprocess.check_call(cmd)

            for idx in range(2):
                m_i = mot_dt + timedelta(seconds=idx * 2)
                _make_vid_ts(mot_dir / "rack_cam" / f"seg_{m_i.strftime('%Y%m%d_%H%M%S')}.ts", has_aud=True)
            for idx in range(3):
                t_i = wk_dt + timedelta(seconds=idx * 2)
                _make_vid_ts(wk_dir / "rack_cam" / f"seg_{t_i.strftime('%Y%m%d_%H%M%S')}.ts", has_aud=False)
                _make_vid_ts(wk_dir / "smith_cam" / f"seg_{t_i.strftime('%Y%m%d_%H%M%S')}.ts", has_aud=False)

            # Write matching PowerConf room audio file for the workout window
            aud_day_dir = svc.root / "audio_tapes" / day_str
            aud_day_dir.mkdir(parents=True, exist_ok=True)
            aud_file = aud_day_dir / f"aud_{wk_s_ms - 2000}_{wk_s_ms + 10000}.m4a"
            subprocess.check_call([
                ff, "-y", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "sine=frequency=520:sample_rate=48000:duration=12",
                "-c:a", "aac", "-ac", "1", "-b:a", "64k", str(aud_file),
            ])

            tl_all = svc.tape_timeline("Rack Cam", f"__day__:{day_str}", source_filter="all")
            self.assertEqual(len(tl_all["motionEvents"]), 1)
            self.assertEqual(len(tl_all["workoutEvents"]), 1)
            wk_ev = tl_all["workoutEvents"][0]
            self.assertEqual(wk_ev["kind"], "workout")
            self.assertEqual(wk_ev["name"], "Lower 2")
            self.assertEqual(wk_ev["triggerCameras"], ["Rack Cam", "Smith Cam"])
            self.assertEqual(wk_ev["audioSource"], "powerconf")
            self.assertTrue(tl_all["hasAudio"])

            tl_mot = svc.tape_timeline("Rack Cam", f"__day__:{day_str}", source_filter="motion")
            self.assertEqual(len(tl_mot["motionEvents"]), 1)
            self.assertEqual(tl_mot["workoutEvents"], [])

            # Stream video-only workout segment with room audio muxed on the fly
            res = svc.stream_tape_fmp4(
                "Rack Cam",
                f"__day__:{day_str}",
                wk_s_ms + 500,
                source_filter="all",
                max_sec=15,
                stream_id="sec_wk_test",
                include_audio=True,
                raw_view=True,
            )
            self.assertIsNotNone(res)
            _, _, gen_fn = res
            self.assertTrue(getattr(gen_fn, "has_audio", False))
            mp4_bytes = b"".join(gen_fn())
            self.assertGreater(len(mp4_bytes), 4000)
            self.assertIn(b"mp4a", mp4_bytes)
            self.assertEqual(list(svc.previews_root.glob(".stream_aud_*.m4a")), [])
        finally:
            svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)


class TestAutoClipPrecisionAndAudit(unittest.TestCase):
    def test_marker_track_rejects_static_wall_clutter_and_locks_moving_clamp(self) -> None:
        from server.armory_cam import bar_tracker as bt

        n = 150
        fps = 25.0
        cands: list[list[tuple[float, float, int]]] = []
        for i in range(n):
            t = i / fps
            y_bar = 60.0 + 28.0 * np.sin(2.0 * np.pi * t / 1.8) if 1.0 <= t <= 5.2 else 88.0
            # Frame has huge static orange clutter at (10, 40) AND smaller moving clamp at (45, y_bar)
            cands.append([(10.0, 40.0, 220), (45.0, float(y_bar), 18)])
        pts, locked = bt._resolve_best_marker_track(cands, n, fps, "y")
        self.assertTrue(locked)
        valid_xs = [p[0] for p in pts if p is not None]
        self.assertGreater(len(valid_xs), 120)
        self.assertAlmostEqual(float(np.median(valid_xs)), 45.0, delta=0.5)

    def test_motion_fallback_rejects_decodable_non_lift_clip(self) -> None:
        import cv2
        import numpy as np

        tmp = Path(tempfile.mkdtemp(prefix="ac_nomot_"))
        svc: ac.ArmoryCamService | None = None
        try:
            svc = ac.ArmoryCamService(
                root_dir=tmp,
                drive_backup_dir="",
                voice_autostart=False,
                share_publish_enabled=False,
            )
            now_ms = int(time.time() * 1000)
            cam_name = svc.cameras[0].name

            def real_blank_encode(cam_cfg, sid, s_ms, e_ms, out_path, *, scan_fps=12.5):
                vw = cv2.VideoWriter(str(out_path), cv2.VideoWriter_fourcc(*"mp4v"), 5.0, (160, 120))
                blank = np.zeros((120, 160, 3), dtype=np.uint8)
                for _ in range(55):
                    vw.write(blank)
                vw.release()
                return True

            svc._encode_smart_scan_clip = real_blank_encode  # type: ignore[method-assign]
            svc.session_samples = lambda sid: [  # type: ignore[method-assign]
                {
                    "startMs": now_ms - 40_000 + k * 2000,
                    "endMs": now_ms - 40_000 + k * 2000 + 2000,
                    "camera": cam_name,
                    "energy": 4.5,
                }
                for k in range(14)
            ]
            svc.cut_clips_multi_dedup = lambda **kw: [{"fileName": "should_not_exist.mp4"}]  # type: ignore[method-assign]

            res = svc.auto_clip_recent(
                session_id="sess_blank",
                ex_name="Barbell Bench Press",
                set_at_ms=now_ms,
                set_id="set_blank",
                cameras=[cam_name],
                equip="bb",
                track_policy={"primary": "motion", "fallback": "none"},
            )
            self.assertTrue(res.get("skipped"))
            self.assertEqual(res.get("reason"), "no_set_detected")
        finally:
            if svc is not None:
                svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_clip_audit_flags_missing_and_bogus_and_serves_api(self) -> None:
        import cv2
        import numpy as np
        from server.armory_cam import nightly_clip_audit as nca

        tmp = Path(tempfile.mkdtemp(prefix="ac_clipaudit_"))
        svc: ac.ArmoryCamService | None = None
        try:
            bdir = tmp / "backup"
            bdir.mkdir(parents=True, exist_ok=True)
            clips_day = tmp / "clips" / "2026-12-07"
            clips_day.mkdir(parents=True, exist_ok=True)

            # Create a static empty MP4 (non-lift bogus clip)
            bogus_mp4 = clips_day / "Bench_bogus_120000_aaaaaa.mp4"
            vw = cv2.VideoWriter(str(bogus_mp4), cv2.VideoWriter_fourcc(*"mp4v"), 5.0, (160, 120))
            for _ in range(30):
                vw.write(np.zeros((120, 160, 3), dtype=np.uint8))
            vw.release()

            day_ms = int(datetime(2026, 12, 7, 18, 0, 0).timestamp() * 1000)
            backup_doc = {
                "sessions": [
                    {
                        "id": "sess_ca",
                        "name": "Upper 1",
                        "startMs": day_ms,
                        "exs": [
                            {
                                "exId": "barbell-bench-press",
                                "sets": [
                                    {"id": "s1", "kind": "n", "done": True, "vids": ["v1"]},
                                    {"id": "s2", "kind": "n", "done": True, "vids": []},
                                ],
                            }
                        ],
                    }
                ],
                "videos": [
                    {
                        "id": "v1",
                        "fileName": bogus_mp4.name,
                        "camera": "Rack Cam",
                        "lanUrl": f"/clips/2026-12-07/{bogus_mp4.name}",
                    }
                ],
            }
            (bdir / "armory-fit-latest.json").write_text(json.dumps(backup_doc), encoding="utf-8")

            rep = nca.run_clip_audit("2026-12-07", root=tmp, backup_dir=bdir)
            self.assertFalse(rep["skipped"])
            self.assertEqual(rep["scorecard"]["totalSets"], 2)
            self.assertEqual(rep["scorecard"]["bogus"], 1)
            self.assertEqual(rep["scorecard"]["missing"], 1)
            self.assertTrue((tmp / "audits" / "2026-12-07_clip_audit.json").is_file())
            self.assertTrue((tmp / "audits" / "clip_proofs" / f"2026-12-07_{bogus_mp4.stem}.jpg").is_file())

            svc = ac.ArmoryCamService(
                root_dir=tmp,
                drive_backup_dir="",
                voice_autostart=False,
                share_publish_enabled=False,
            )
            app = ac.create_app(svc)
            cli = app.test_client()
            r_list = cli.get("/api/clips/audits").get_json()
            self.assertTrue(r_list["ok"])
            self.assertEqual(len(r_list["audits"]), 1)
            self.assertEqual(r_list["audits"][0]["bogus"], 1)
            r_det = cli.get("/api/clips/audits/2026-12-07").get_json()
            self.assertTrue(r_det["ok"])
            self.assertEqual(len(r_det["report"]["sets"]), 2)
            self.assertEqual(r_det["review"]["sets"], {})
            r_page = cli.get("/clip-audit/2026-12-07")
            self.assertEqual(r_page.status_code, 200)
            self.assertIn("Daily Auto-Clip Ground Truth", r_page.get_data(as_text=True))

            # Persist a ground-truth review entry and verify reload + idempotent index
            set_key = r_det["report"]["sets"][0]["setKey"]
            post_res = cli.post(
                "/api/clips/audits/2026-12-07/review",
                json={
                    "setKey": set_key,
                    "entry": {
                        "reviewed": True,
                        "exId": "barbell-bench-press",
                        "exName": "Barbell Bench Press",
                        "setLabel": "Set 1",
                        "fileName": bogus_mp4.name,
                        "autoStatus": "BOGUS_NON_LIFT",
                        "trimStartSec": 1.5,
                        "trimEndSec": 5.0,
                        "origDurSec": 6.0,
                        "groundTruthReps": 8,
                        "verdicts": ["not_a_lift"],
                        "notes": "Wrong clip — walking by",
                    },
                },
            ).get_json()
            self.assertTrue(post_res["ok"])
            self.assertEqual(post_res["reviewedCount"], 1)

            r_det2 = cli.get("/api/clips/audits/2026-12-07").get_json()
            self.assertEqual(r_det2["review"]["sets"][set_key]["groundTruthReps"], 8)
            self.assertEqual(r_det2["review"]["sets"][set_key]["notes"], "Wrong clip — walking by")
            idx_data = json.loads((tmp / "audits" / "ground_truth_index.json").read_text(encoding="utf-8"))
            self.assertIn(f"2026-12-07|{set_key}", idx_data)
            r_list2 = cli.get("/api/clips/audits").get_json()
            self.assertEqual(r_list2["audits"][0]["reviewedCount"], 1)
        finally:
            if svc is not None:
                svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_clip_audit_latest_override_cut_short_and_overlap(self) -> None:
        from server.armory_cam import nightly_clip_audit as nca

        tmp = Path(tempfile.mkdtemp(prefix="ac_audit_hardening_"))
        try:
            bdir = tmp / "backup"
            bdir.mkdir(parents=True, exist_ok=True)
            stale = {
                "sessions": [{"id": "s1", "name": "Lower 2", "startMs": 1700000000000, "exs": []}],
                "videos": [{"id": "v_old", "fileName": "old.mp4"}],
            }
            latest = {
                "sessions": [{"id": "s1", "name": "Lower 2", "startMs": 1700000000000, "exs": [{"exId": "deadlift", "sets": []}]}],
                "videos": [{"id": "v_old", "fileName": "new_latest.mp4"}],
            }
            (bdir / "armory-fit-2026-12-07.json").write_text(json.dumps(stale), encoding="utf-8")
            (bdir / "armory-fit-latest.json").write_text(json.dumps(latest), encoding="utf-8")
            merged = nca._load_backup_doc(bdir, "2026-12-07")
            self.assertIsNotNone(merged)
            self.assertEqual(merged["videos"][0]["fileName"], "new_latest.mp4")

            # CUT_SHORT fires when rep deficit >= 2 AND boundary touched
            st_cut, bflags, msg = nca.check_cut_short_and_boundaries(
                status="OK",
                clip_dur_sec=20.0,
                suggest_start_sec=0.1,
                suggest_end_sec=18.0,
                reps_detected=4.0,
                logged_reps=6,
                is_unilateral=False,
            )
            self.assertEqual(st_cut, "CUT_SHORT")
            self.assertIn("touches_start", bflags)
            self.assertIn("4", msg or "")

            # Unilateral (Bulgarian Split Squat): 11 logged/leg => 22 expected; 21 detected must NOT cut-short
            st_uni, _, _ = nca.check_cut_short_and_boundaries(
                status="OK",
                clip_dur_sec=60.0,
                suggest_start_sec=0.1,
                suggest_end_sec=59.9,
                reps_detected=21.0,
                logged_reps=11,
                is_unilateral=True,
            )
            self.assertEqual(st_uni, "OK")

            # OVERLAP checks: duplicate fileName or >= 3s overlapping tape on same cam
            rows = [
                {
                    "sessionId": "s1",
                    "exName": "Deadlift",
                    "setLabel": "Set 1",
                    "status": "OK",
                    "fileName": "dl1.mp4",
                    "camera": "Rack Cam",
                    "clipStartMs": 100_000,
                    "clipEndMs": 130_000,
                    "warnings": [],
                },
                {
                    "sessionId": "s1",
                    "exName": "Deadlift",
                    "setLabel": "Set 2",
                    "status": "OK",
                    "fileName": "dl2.mp4",
                    "camera": "Rack Cam",
                    "clipStartMs": 120_000,
                    "clipEndMs": 150_000,
                    "warnings": [],
                },
            ]
            prom = nca.apply_overlap_checks(rows)
            self.assertEqual(prom, 2)
            self.assertEqual(rows[0]["status"], "OVERLAP")
            self.assertEqual(rows[1]["status"], "OVERLAP")
            self.assertIn("Deadlift Set 2", rows[0]["overlapWith"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_bar_tracker_adaptive_prom_phantom_prune_and_unilateral_split(self) -> None:
        from server.armory_cam import bar_tracker as bt

        # 1. Phantom rolling-median start edge pruned using non-detrended y_smooth
        times = np.arange(0.0, 20.0, 0.25, dtype=np.float64)
        y_smooth = np.zeros_like(times)
        # Real 5-rep oscillation from t=3.0..15.0s
        for idx, t in enumerate(times):
            if 3.0 <= t <= 15.0:
                y_smooth[idx] = 20.0 * (0.5 - 0.5 * np.cos(2.0 * np.pi * (t - 3.0) / 2.4))
        ext_with_phantom = [
            (0, -15.0, "max"),   # phantom rolling-median drop at t=0 where y_smooth=0
            (12, -10.0, "min"),  # t=3.0s
            (17, 15.0, "max"),
            (22, -10.0, "min"),
            (26, 15.0, "max"),
            (31, -10.0, "min"),
            (36, 15.0, "max"),
            (41, -10.0, "min"),
            (46, 15.0, "max"),
            (50, -10.0, "min"),
            (55, 15.0, "max"),
            (60, -10.0, "min"),
        ]
        # Force smooth signal values at extrema indices to match real 5-rep peaks/troughs
        for k, (idx, _, kind) in enumerate(ext_with_phantom):
            if k == 0:
                y_smooth[idx] = 0.0
            elif kind == "min":
                y_smooth[idx] = 0.0
            else:
                y_smooth[idx] = 20.0
        pruned = bt._prune_edge_and_phantom_extrema(ext_with_phantom, y_smooth, times)
        self.assertEqual(len(pruned), 11)
        self.assertEqual((len(pruned) - 1) // 2, 5)

        # 2. Unilateral split detection: 8/8 with 3.5s mid-set pause -> detected, single-leg 8 reps -> None
        uni_times = np.arange(0.0, 40.0, 0.2, dtype=np.float64)
        uni_ext: list[tuple[int, float, str]] = []
        t_cur = 1.0
        for rep in range(8):
            uni_ext.append((int(round(t_cur / 0.2)), -10.0, "min"))
            uni_ext.append((int(round((t_cur + 0.7) / 0.2)), 12.0, "max"))
            t_cur += 1.4
        uni_ext.append((int(round(t_cur / 0.2)), -10.0, "min"))
        # Foot switch pause of 3.6s
        t_cur += 3.6
        for rep in range(8):
            uni_ext.append((int(round(t_cur / 0.2)), 12.0, "max"))
            uni_ext.append((int(round((t_cur + 0.7) / 0.2)), -10.0, "min"))
            t_cur += 1.4
        sp = bt.detect_unilateral_split(uni_ext, uni_times)
        self.assertIsNotNone(sp)
        self.assertTrue(sp["detected"])
        self.assertEqual(sp["leg1Reps"], 8)
        self.assertEqual(sp["leg2Reps"], 8)
        self.assertEqual(sp["perLegReps"], 8)
        self.assertEqual(sp["totalReps"], 16)

        # Continuous single-leg 8 reps without pause -> None
        single_ext = uni_ext[:17]
        self.assertIsNone(bt.detect_unilateral_split(single_ext, uni_times))

        # 3. Smith head setup trim drops pre-set walk-in/unrack cycles and restores trailing floor return anchor
        import shutil
        import subprocess
        from types import SimpleNamespace
        from unittest import mock

        tmp_smith = Path(tempfile.mkdtemp(prefix="smith_head_trim_"))
        try:
            fps_s, fw_s, fh_s = 25.0, 320, 240
            n_fr_s = 250  # 10.0s
            p_vid = tmp_smith / "smith_setup.mp4"
            ff_bin = bt._resolve_ffmpeg_bin() or "ffmpeg"
            blank = np.zeros((fh_s, fw_s, 3), dtype=np.uint8)
            subprocess.run(
                [
                    ff_bin, "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{fw_s}x{fh_s}", "-r", f"{fps_s:.2f}", "-i", "-",
                    "-c:v", "libx264", "-preset", "ultrafast", "-crf", "20", "-pix_fmt", "yuv420p", str(p_vid),
                ],
                input=blank.tobytes() * n_fr_s,
                check=True,
            )
            times_s = np.arange(n_fr_s, dtype=np.float64) / fps_s
            ext_s = [
                (15, 0.0, "min"),   # 0.6s walk-in
                (35, 10.0, "max"),  # 1.4s unrack
                (75, 0.0, "min"),   # 3.0s settled rep 1
                (95, 10.0, "max"),
                (115, 0.0, "min"),
                (135, 10.0, "max"),
                (155, 0.0, "min"),
                (175, 10.0, "max"),
                (195, 0.0, "min"),
                (215, 10.0, "max"),  # ends even after head trim (len=8)
            ]

            def _make_batched_smith_model():
                class _Tensor:
                    def __init__(self, arr: np.ndarray) -> None:
                        self._arr = arr
                    def __len__(self) -> int:
                        return len(self._arr)
                    def cpu(self):
                        return self
                    def numpy(self) -> np.ndarray:
                        return self._arr

                def _predict(frames, **_kw):
                    # Walk-in/unrack in early frames (first ~6 head frames up to ~2.4s), then centered
                    out_res = []
                    for i in range(len(frames)):
                        is_head_setup = i < 4
                        cx_px = (0.78 if is_head_setup else 0.56) * fw_s
                        w_px = (0.20 if is_head_setup else 0.34) * fh_s
                        kpts = np.zeros((1, 17, 2), dtype=np.float32)
                        kpts[0, 5] = [cx_px - 12, 0.32 * fh_s]
                        kpts[0, 6] = [cx_px + 12, 0.32 * fh_s]
                        kpts[0, 11] = [cx_px - 10, 0.62 * fh_s]
                        kpts[0, 12] = [cx_px + 10, 0.62 * fh_s]
                        kpts[0, 9] = [cx_px - 14, w_px]
                        kpts[0, 10] = [cx_px + 14, w_px]
                        conf = np.ones((1, 17), dtype=np.float32) * 0.9
                        box = np.array([[cx_px - 30, 0.25 * fh_s, cx_px + 30, 0.85 * fh_s]], dtype=np.float32)
                        out_res.append(SimpleNamespace(
                            keypoints=SimpleNamespace(xy=_Tensor(kpts), conf=_Tensor(conf)),
                            boxes=SimpleNamespace(xyxy=_Tensor(box)),
                        ))
                    return out_res

                return SimpleNamespace(predict=_predict)

            with mock.patch.object(bt, "_get_pose_veto_model", return_value=(_make_batched_smith_model(), "cpu")):
                vetoed, trimmed_ext, head_settled, _tail_ex = bt._inspect_smith_pose_and_tail(p_vid, ext_s, times_s)
            self.assertFalse(vetoed)
            self.assertIsNotNone(head_settled)
            self.assertEqual(len(trimmed_ext), 8)
            self.assertGreaterEqual(times_s[trimmed_ext[0][0]], 2.5)

            # 4. Hanging-arms Smith lift (e.g. Smith RDL, med_w2s > 0.45) skips bar-on-traps w2s head/tail trim
            def _make_hanging_smith_model():
                class _Tensor:
                    def __init__(self, arr: np.ndarray) -> None:
                        self._arr = arr
                    def __len__(self) -> int:
                        return len(self._arr)
                    def cpu(self):
                        return self
                    def numpy(self) -> np.ndarray:
                        return self._arr

                def _predict(frames, **_kw):
                    out_res = []
                    for i in range(len(frames)):
                        is_head_setup = i < 4
                        cx_px = (0.76 if is_head_setup else 0.56) * fw_s
                        w_px = (0.34 if is_head_setup else 0.56) * fh_s  # med_w2s = (0.56-0.32)/0.30 = 0.80 > 0.45
                        kpts = np.zeros((1, 17, 2), dtype=np.float32)
                        kpts[0, 5] = [cx_px - 12, 0.32 * fh_s]
                        kpts[0, 6] = [cx_px + 12, 0.32 * fh_s]
                        kpts[0, 11] = [cx_px - 10, 0.62 * fh_s]
                        kpts[0, 12] = [cx_px + 10, 0.62 * fh_s]
                        kpts[0, 9] = [cx_px - 14, w_px]
                        kpts[0, 10] = [cx_px + 14, w_px]
                        conf = np.ones((1, 17), dtype=np.float32) * 0.9
                        box = np.array([[cx_px - 30, 0.25 * fh_s, cx_px + 30, 0.85 * fh_s]], dtype=np.float32)
                        out_res.append(SimpleNamespace(
                            keypoints=SimpleNamespace(xy=_Tensor(kpts), conf=_Tensor(conf)),
                            boxes=SimpleNamespace(xyxy=_Tensor(box)),
                        ))
                    return out_res

                return SimpleNamespace(predict=_predict)

            with mock.patch.object(bt, "_get_pose_veto_model", return_value=(_make_hanging_smith_model(), "cpu")):
                vetoed_h, trimmed_h, hs_h, te_h = bt._inspect_smith_pose_and_tail(p_vid, ext_s, times_s)
            self.assertFalse(vetoed_h)
            self.assertEqual(len(trimmed_h), len(ext_s))
            self.assertIsNone(hs_h)
            self.assertIsNone(te_h)
        finally:
            shutil.rmtree(tmp_smith, ignore_errors=True)

    def test_situp_pose_tracker_full_and_started_mid_rep(self) -> None:
        import math
        from server.armory_cam import lift_detector as ld

        def _mk_sit(t: float, sh_y: float, tang: float) -> ld.PoseFrame:
            return ld.PoseFrame(
                t=float(t),
                present=True,
                cx=0.58,
                cy=0.50,
                bw=0.35,
                bh=0.60,
                torso_ang=tang,
                sh_y=sh_y,
                hip_y=0.48,
                wrist_y=sh_y,
                wrist_to_sh_y=0.0,
                elbow_ang=120.0,
                knee_ang=120.0,
                ankle_x=0.55,
                ankle_y=0.72,
                torso_len=0.22,
                hip_ankle_dy=0.24,
            )

        # 1. 6s idle setup + 6 clean sit-up reps (6..21s) + 3s idle tail
        frames_full: list[ld.PoseFrame] = []
        t = 0.0
        while t <= 24.0:
            if 6.0 <= t <= 21.0:
                ph = 0.5 - 0.5 * math.cos(2.0 * math.pi * (t - 6.0) / 2.5)
                frames_full.append(_mk_sit(t, 0.26 + 0.15 * ph, 10.0 + 50.0 * ph))
            else:
                frames_full.append(_mk_sit(t, 0.27, 12.0))
            t += 0.2
        res_full = ld.detect_situp_pose_from_frames(frames_full, clip_dur_sec=24.0)
        self.assertIsNotNone(res_full)
        self.assertEqual(res_full["repCount"], 6)
        self.assertFalse(res_full["startedMidRep"])
        self.assertGreaterEqual(res_full["startSec"], 5.2)
        self.assertLessEqual(res_full["endSec"], 22.0)

        # 2. Clip starts mid-rep (already reclined at t=0.0s, finishes Rep 1 upright at 0.6s, + 5 more reps)
        frames_mid: list[ld.PoseFrame] = []
        t = 0.0
        while t <= 16.0:
            if t <= 13.6:
                ph = 0.5 - 0.5 * math.cos(2.0 * math.pi * (t + 1.0) / 2.5)
                frames_mid.append(_mk_sit(t, 0.26 + 0.15 * ph, 10.0 + 50.0 * ph))
            else:
                frames_mid.append(_mk_sit(t, 0.27, 10.0))
            t += 0.2
        res_mid = ld.detect_situp_pose_from_frames(frames_mid, clip_dur_sec=16.0)
        self.assertIsNotNone(res_mid)
        self.assertTrue(res_mid["startedMidRep"])
        self.assertEqual(res_mid["repCount"], 6)
        self.assertEqual(res_mid["startSec"], 0.0)

        # 3. Foreground standing passerby occlusion inside rep window + 2.0s upright sitting plateau -> inlier pass & snaps to ~1.6s
        frames_occ: list[ld.PoseFrame] = []
        t = 0.0
        while t <= 16.0:
            if t <= 2.0:
                frames_occ.append(_mk_sit(t, 0.27, 8.0))
            elif abs(t - 8.2) <= 0.25:
                # Standing foreground passerby temporarily selected
                frames_occ.append(
                    ld.PoseFrame(
                        t=float(t), present=True, cx=0.80, cy=0.55, bw=0.35, bh=0.88,
                        torso_ang=3.0, sh_y=0.38, hip_y=0.82, wrist_y=0.45, wrist_to_sh_y=0.2,
                        elbow_ang=150.0, knee_ang=165.0, ankle_x=0.78, ankle_y=0.92, torso_len=0.44, hip_ankle_dy=0.10,
                    )
                )
            elif 2.0 < t <= 14.5:
                ph = 0.5 - 0.5 * math.cos(2.0 * math.pi * (t - 2.0) / 2.5)
                frames_occ.append(_mk_sit(t, 0.26 + 0.15 * ph, 10.0 + 50.0 * ph))
            else:
                frames_occ.append(_mk_sit(t, 0.27, 10.0))
            t += 0.2
        res_occ = ld.detect_situp_pose_from_frames(frames_occ, clip_dur_sec=16.0)
        self.assertIsNotNone(res_occ)
        self.assertGreaterEqual(res_occ["startSec"], 1.3)
        self.assertLessEqual(res_occ["startSec"], 2.1)
        self.assertEqual(res_occ["repCount"], 5)

        # prefer_seated=True picks seated bench lifter over taller foreground passerby
        xyxy = np.array([[50.0, 10.0, 260.0, 450.0], [180.0, 140.0, 360.0, 400.0]], dtype=np.float32)
        confs = np.array([0.92, 0.85], dtype=np.float32)
        self.assertEqual(ld._pick_primary_person(xyxy, confs, 480, 480, None, None, prefer_seated=True), 1)

        # 4. Trailing forward-lean / bench-exit peak (cx jumps far forward) is trimmed off the tail
        def _mk_sit_cx(t: float, sh_y: float, tang: float, cx_v: float) -> ld.PoseFrame:
            return ld.PoseFrame(
                t=float(t), present=True, cx=cx_v, cy=0.50, bw=0.35, bh=0.60, torso_ang=tang,
                sh_y=sh_y, hip_y=0.48, wrist_y=sh_y, wrist_to_sh_y=0.0, elbow_ang=120.0, knee_ang=120.0,
                ankle_x=0.55, ankle_y=0.72, torso_len=0.22, hip_ankle_dy=0.24,
            )

        frames_tail: list[ld.PoseFrame] = []
        t = 0.0
        while t <= 16.0:
            if t <= 10.0:
                ph = 0.5 - 0.5 * math.cos(2.0 * math.pi * t / 2.5)
                frames_tail.append(_mk_sit_cx(t, 0.26 + 0.15 * ph, 10.0 + 50.0 * ph, 0.58 - 0.09 * ph))
            elif t <= 11.4:
                frames_tail.append(_mk_sit_cx(t, 0.26, 8.0, 0.60))
            elif t <= 13.0:
                # Forward bend to unhook ankles -> sh_y rises temporarily at far-forward cx=0.69
                frames_tail.append(_mk_sit_cx(t, 0.35, 34.0, 0.69))
            else:
                frames_tail.append(_mk_sit_cx(t, 0.32, 16.0, 0.70))
            t += 0.2
        res_tail = ld.detect_situp_pose_from_frames(frames_tail, clip_dur_sec=16.0)
        self.assertIsNotNone(res_tail)
        self.assertEqual(res_tail["repCount"], 4)
        self.assertLessEqual(res_tail["endSec"], 12.0)

    def test_clip_audit_plain_english_and_unilateral_modes(self) -> None:
        from server.armory_cam import nightly_clip_audit as nca

        # Clean boundary-touching set with matching reps must NOT trigger boundary spam
        st_ok, bflags, msg = nca.check_cut_short_and_boundaries(
            status="OK",
            clip_dur_sec=36.9,
            suggest_start_sec=0.0,
            suggest_end_sec=36.9,
            reps_detected=12,
            logged_reps=12,
            is_unilateral=False,
        )
        self.assertEqual(st_ok, "OK")
        self.assertIn("touches_start", bflags)
        self.assertIsNone(msg)

        # Single-leg unilateral set (11 detected vs 11 logged) stays OK
        st_single, _, msg_single = nca.check_cut_short_and_boundaries(
            status="OK",
            clip_dur_sec=30.0,
            suggest_start_sec=0.0,
            suggest_end_sec=29.0,
            reps_detected=11,
            logged_reps=11,
            is_unilateral=True,
            unilateral_mode="single_leg",
        )
        self.assertEqual(st_single, "OK")
        self.assertIsNone(msg_single)

        # Mid-rep start cut-off produces plain-English CUT_SHORT warning
        st_cut, _, msg_cut = nca.check_cut_short_and_boundaries(
            status="OK",
            clip_dur_sec=26.4,
            suggest_start_sec=0.0,
            suggest_end_sec=23.84,
            reps_detected=9,
            logged_reps=13,
            started_mid_rep=True,
            mid_rep_checked=True,
        )
        self.assertEqual(st_cut, "CUT_SHORT")
        self.assertIn("started mid-set", msg_cut or "")
        self.assertNotIn("touches_start", msg_cut or "")

        # 2-rep end-touching sit-up deficit (10 vs 12) flags CUT_SHORT; 11 vs 13 with start-touch only stays OK
        st_10, _, _ = nca.check_cut_short_and_boundaries(
            status="OK",
            clip_dur_sec=23.24,
            suggest_start_sec=2.0,
            suggest_end_sec=23.20,
            reps_detected=10,
            logged_reps=12,
            mid_rep_checked=True,
        )
        self.assertEqual(st_10, "CUT_SHORT")
        st_11, _, _ = nca.check_cut_short_and_boundaries(
            status="OK",
            clip_dur_sec=26.64,
            suggest_start_sec=0.0,
            suggest_end_sec=26.0,
            reps_detected=11,
            logged_reps=13,
            mid_rep_checked=True,
        )
        self.assertEqual(st_11, "OK")

        # Dumbbell lateral raises route to Rack Cam (D013), Fly Machine to Fly Machine Cam, and Review UI defaults cleanly
        from server.armory_cam import clip_audit_ui as cau
        self.assertEqual(nca._default_camera_for_ex("dumbbell-lateral-raise", "Dumbbell Lateral Raise"), "Rack Cam")
        self.assertEqual(nca._default_camera_for_ex("chest-fly-machine", "Chest Fly Machine"), "Fly Machine Cam")
        self.assertEqual(nca._default_camera_for_ex("rear-delt-fly", "Rear Delt Fly"), "Rack Cam")
        ui_html = cau.CLIP_AUDIT_HTML
        self.assertIn("hasExplicitIssue", ui_html)
        self.assertIn("autoDispReps", ui_html)
        self.assertIn("blind-mode", ui_html)
        self.assertIn("blindMode", ui_html)
        self.assertIn("fullClipCutoff", ui_html)
        self.assertIn("data-save-next-btn", ui_html)
        self.assertIn("card-body", ui_html)

    def test_auto_clip_fragment_merge_hard_floor_lookback_soft_trash_and_smart_batch(self) -> None:
        from unittest import mock

        tmp = Path(tempfile.mkdtemp(prefix="ac_live_hardening_"))
        svc: ac.ArmoryCamService | None = None
        try:
            svc = ac.ArmoryCamService(
                root_dir=tmp,
                drive_backup_dir="",
                voice_autostart=False,
                share_publish_enabled=False,
            )
            now_ms = int(time.time() * 1000)
            smith_cfg = svc._find_camera("Smith Cam") or svc.cameras[0]

            # 1. Same-set fragment merge (5.3s foot-switch gap <= 15s merges into 1 full window)
            scan_dummy = tmp / "scan.mp4"
            scan_dummy.write_bytes(b"mp4")
            with mock.patch.object(
                ac,
                "detect_station_sets_for_video",
                return_value=[
                    {"startSec": 5.0, "endSec": 32.0, "durationSec": 27.0, "repCount": 11},
                    {"startSec": 37.3, "endSec": 65.0, "durationSec": 27.7, "repCount": 11},
                ],
            ):
                merged_bounds = svc._detect_window_for_method(
                    "marker_bar",
                    session_id="s_merge",
                    cam_cfg=smith_cfg,
                    win_s=now_ms - 80_000,
                    win_e=now_ms + 3_000,
                    set_at_ms=now_ms,
                    equip="smith",
                    ex_name="Bulgarian Split Squat",
                    shared_scan_path=scan_dummy,
                )
            self.assertIsNotNone(merged_bounds)
            self.assertEqual(merged_bounds, (now_ms - 80_000 + 5_000, now_ms - 80_000 + 65_000))

            # 2. Per-camera hard-floor progressive lookback (forgotten checkmark 3 min late) + hard stop at last clip
            day_str = datetime.fromtimestamp(now_ms / 1000.0).strftime("%Y-%m-%d")
            day_dir = svc.clips_root / day_str
            day_dir.mkdir(parents=True, exist_ok=True)
            prev_fname = "Smith_prev_111111.mp4"
            (day_dir / prev_fname).write_bytes(b"old-mp4")
            prev_end_ms = now_ms - 260_000
            svc.clips_index_path.write_text(
                json.dumps({
                    "fileName": prev_fname,
                    "lanUrl": f"/clips/{day_str}/{prev_fname}",
                    "camera": smith_cfg.name,
                    "startMs": prev_end_ms - 35_000,
                    "endMs": prev_end_ms,
                }) + "\n",
                encoding="utf-8",
            )

            # A forgotten lift sits at [now - 200s .. now - 165s] (after prev_end_ms, before Pass 1's 105s window),
            # plus an older motion burst BEFORE prev_end_ms that MUST NEVER be grabbed.
            lift_s = now_ms - 200_000
            lift_e = now_ms - 165_000
            svc.session_samples = lambda sid: (  # type: ignore[method-assign]
                [{"startMs": prev_end_ms - 40_000, "endMs": prev_end_ms - 10_000, "camera": smith_cfg.name, "energy": 6.0}]
                + [
                    {"startMs": lift_s + k * 2000, "endMs": lift_s + k * 2000 + 2000, "camera": smith_cfg.name, "energy": 5.0}
                    for k in range(17)
                ]
            )

            def fake_encode(cam_cfg, sid, s_ms, e_ms, out_path, *, scan_fps=12.5):
                out_path.write_bytes(b"scan")
                return True

            def fake_cut(**kw):
                fn = f"Auto_{int(kw['start_ms']) % 100000}.mp4"
                p = day_dir / fn
                p.write_bytes(b"new-mp4")
                row = {
                    "ok": True,
                    "fileName": fn,
                    "lanUrl": f"/clips/{day_str}/{fn}",
                    "camera": kw["cameras"][0],
                    "startMs": kw["start_ms"],
                    "endMs": kw["end_ms"],
                    "durationSec": round((kw["end_ms"] - kw["start_ms"]) / 1000.0, 1),
                }
                with svc.clips_index_path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(row) + "\n")
                return [row]

            svc._encode_smart_scan_clip = fake_encode  # type: ignore[method-assign]
            svc.cut_clips_multi = fake_cut  # type: ignore[method-assign]

            with mock.patch.object(ac, "detect_station_sets_for_video", return_value=[]):
                with mock.patch.object(ac, "detect_lift_bounds_in_video", return_value=None):
                    res_lb = svc.auto_clip_recent(
                        session_id="sess_hard",
                        ex_name="Standing Calf Raise",
                        set_at_ms=now_ms,
                        set_id="calf_1",
                        cameras=[smith_cfg.name],
                        equip="smith",
                        track_policy={"primary": "marker_bar", "fallback": "pose_v2"},
                    )
            self.assertTrue(res_lb.get("autoClip"), f"Expected lookback autoClip, got {res_lb}")
            self.assertGreaterEqual(int(res_lb["startMs"]), prev_end_ms)
            self.assertLessEqual(int(res_lb["startMs"]), lift_s)
            self.assertGreaterEqual(int(res_lb["endMs"]), lift_e - 2000)

            # 3. Soft-trash restore on quick uncheck -> recheck + dedup cache eviction + smart batch_check
            saved_fn = str(res_lb["fileName"])
            saved_url = str(res_lb["lanUrl"])
            del_out = svc.delete_clip(lan_url=saved_url, file_name=saved_fn)
            self.assertTrue(del_out["localDeleted"])
            self.assertFalse((day_dir / saved_fn).exists())

            # Recheck 5s later (despite <15s prevSetAtMs): restores exact original clip instead of skipping/re-cutting!
            with mock.patch.object(svc, "cut_clips_multi", side_effect=AssertionError("Should restore from trash, not re-cut")):
                res_restored = svc.auto_clip_recent(
                    session_id="sess_hard",
                    ex_name="Standing Calf Raise",
                    set_at_ms=now_ms + 5_000,
                    prev_set_at_ms=now_ms,
                    set_id="calf_1",
                    cameras=[smith_cfg.name],
                    equip="smith",
                    track_policy={"primary": "marker_bar", "fallback": "pose_v2"},
                )
            self.assertTrue(res_restored.get("restoredFromTrash"))
            self.assertEqual(res_restored.get("fileName"), saved_fn)
            self.assertTrue((day_dir / saved_fn).exists())

            # Different exercise checked 6s after that restore must NOT be blocked by batch_check
            rack_cfg = svc._find_camera("Rack Cam") or svc.cameras[0]
            svc.session_samples = lambda sid: [  # type: ignore[method-assign]
                {"startMs": now_ms - 25_000, "endMs": now_ms - 5_000, "camera": rack_cfg.name, "energy": 5.0}
            ]
            with mock.patch.object(ac, "detect_station_sets_for_video", return_value=[]):
                with mock.patch.object(ac, "detect_lift_bounds_in_video", return_value=None):
                    res_cross = svc.auto_clip_recent(
                        session_id="sess_hard",
                        ex_name="Deadlift",
                        set_at_ms=now_ms + 11_000,
                        prev_set_at_ms=now_ms + 5_000,
                        set_id="dl_1",
                        cameras=[rack_cfg.name],
                        equip="bb",
                        track_policy={"primary": "marker_bar", "fallback": "pose_v2"},
                    )
            self.assertTrue(res_cross.get("autoClip"), f"Cross-exercise check should not batch_skip: {res_cross}")

            # Same exercise checked 6s later (non-restored) STILL skips as batch_check
            res_same_batch = svc.auto_clip_recent(
                session_id="sess_hard",
                ex_name="Deadlift",
                set_at_ms=now_ms + 17_000,
                prev_set_at_ms=now_ms + 11_000,
                set_id="dl_2",
                cameras=[rack_cfg.name],
                equip="bb",
                track_policy={"primary": "marker_bar", "fallback": "pose_v2"},
            )
            self.assertTrue(res_same_batch.get("skipped"))
            self.assertEqual(res_same_batch.get("reason"), "batch_check")

            # Checking a brand-new set on Smith Cam right now with NO lift since prev_end_ms must stop at hard_floor & skip
            svc.session_samples = lambda sid: [  # type: ignore[method-assign]
                {"startMs": prev_end_ms - 40_000, "endMs": prev_end_ms - 10_000, "camera": smith_cfg.name, "energy": 6.0}
            ]
            with mock.patch.object(ac, "detect_station_sets_for_video", return_value=[]):
                with mock.patch.object(ac, "detect_lift_bounds_in_video", return_value=None):
                    res_no_jump = svc.auto_clip_recent(
                        session_id="sess_hard",
                        ex_name="Standing Calf Raise",
                        set_at_ms=now_ms + 45_000,
                        prev_set_at_ms=now_ms + 11_000,
                        set_id="calf_2",
                        cameras=[smith_cfg.name],
                        equip="smith",
                        track_policy={"primary": "marker_bar", "fallback": "pose_v2"},
                    )
            self.assertTrue(res_no_jump.get("skipped"))
            self.assertEqual(res_no_jump.get("reason"), "no_set_detected")
        finally:
            if svc is not None:
                svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)


class TestTonightFixesRegression(unittest.TestCase):
    def test_remote_mic_wake_retries_transient_http_failure(self) -> None:
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        sr = 16_000
        t_sp = np.linspace(0.0, 0.9, int(0.9 * sr), endpoint=False, dtype=np.float32)
        tone = 0.25 * np.sin(2.0 * np.pi * 440.0 * t_sp)
        sil = np.zeros(int(1.0 * sr), dtype=np.float32)
        wav_bytes = rv.encode_pcm16_wav_bytes(np.concatenate([tone, sil]), sr=sr)
        attempts = {"n": 0}

        class _FlakyMicHandler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                attempts["n"] += 1
                if attempts["n"] == 1:
                    # Drop connection immediately before headers on first pull
                    self.connection.close()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Content-Length", str(len(wav_bytes)))
                self.end_headers()
                self.wfile.write(wav_bytes)

            def log_message(self, format: str, *args: object) -> None:
                return

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), _FlakyMicHandler)
        port = httpd.server_address[1]
        threading.Thread(target=httpd.serve_forever, daemon=True).start()

        tmp = Path(tempfile.mkdtemp(prefix="armory_retry_wake_"))
        svc: ac.ArmoryCamService | None = None
        try:
            svc = ac.ArmoryCamService(root_dir=tmp, voice_autostart=False)
            emitted: list[str] = []
            svc.voice._asr_transcribe_fn = lambda audio16, prompt, hotwords: "140 for 12"
            svc.voice._remote_silero_vad.score_frame = (  # type: ignore[method-assign]
                lambda frame, rms_gate=0.004: 0.92 if float(np.sqrt(np.mean(frame * frame))) >= 0.05 else 0.05
            )
            orig_emit = svc.voice._emit_transcript

            def _capture_emit(text: str, **kwargs: object) -> dict[str, object]:
                emitted.append(text)
                return orig_emit(text, **kwargs)

            svc.voice._emit_transcript = _capture_emit  # type: ignore[method-assign]
            res = svc.voice.trigger_remote_mic_wake(
                mic_url=f"http://127.0.0.1:{port}/api/mic/record?sec=3&gain=8",
                source="armoryclicker",
            )
            self.assertEqual(res["mode"], "remote_mic")
            deadline = time.monotonic() + 4.0
            while time.monotonic() < deadline and not emitted:
                time.sleep(0.05)
            self.assertGreaterEqual(attempts["n"], 2)
            self.assertEqual(len(emitted), 1)
            self.assertIn("140 for 12", emitted[0])
        finally:
            if svc is not None:
                svc.stop_background()
            httpd.shutdown()
            httpd.server_close()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_vad_ignores_initial_transient_and_music_floor(self) -> None:
        sr = 16_000
        # Simulate -33 dB steady music bed (amp ~ 0.032) + initial 150ms chime/duck transient,
        # then real speech (-12 dB, amp ~ 0.25) from 0.45s..1.45s, then 1.1s music bed.
        n_total = int(2.6 * sr)
        t = np.arange(n_total, dtype=np.float32) / float(sr)
        pcm = 0.032 * np.sin(2.0 * np.pi * 220.0 * t)
        # Initial transient in first 160ms
        pcm[: int(0.16 * sr)] += 0.20 * np.sin(2.0 * np.pi * 880.0 * t[: int(0.16 * sr)])
        # Real speech 0.45s..1.45s
        s0, s1 = int(0.45 * sr), int(1.45 * sr)
        pcm[s0:s1] += 0.25 * np.sin(2.0 * np.pi * 500.0 * t[s0:s1])

        frames = [pcm[i : i + 512] for i in range(0, len(pcm), 512)]
        fake_vad = mock.MagicMock()
        fake_vad._ensure_session.return_value = object()
        # Even if Silero scores 0.70 on everything (simulating vocal music), music_gate must keep
        # the -33 dB bed out and prevent premature cutoff before real speech finishes!
        fake_vad.score_frame.return_value = 0.70

        cut, st = rv._vad_cut_remote_pcm(iter(frames), sr=sr, vad=fake_vad)
        self.assertTrue(st["speech_detected"])
        self.assertEqual(st["stop_reason"], "vad_silence")
        self.assertGreaterEqual(st["speech_sec"], 0.80, f"Premature speech cut under music: {st}")
        self.assertGreaterEqual(float(len(cut)) / float(sr), 1.50)

    def test_idle_no_workout_speaks_prompt_for_high_conf_command(self) -> None:
        spoken: list[str] = []
        duck_events: list[str] = []
        svc_v = rv.RoomVoiceService(
            config=rv.RoomVoiceConfig(
                wake_word="hey jarvis",
                wake_engine="openwakeword",
                wake_threshold=0.46,
                speaker_readback=True,
                aec_enabled=True,
            ),
            speak_fn=lambda text: spoken.append(text) or True,
            on_fallback_transcript=lambda _txt: False,
            local_command_handler=lambda text: {"handled": True, "ackText": "ok", "speech": "ok"} if "close" in text.lower() else None,
            wake_duck_callbacks={
                "begin": lambda: duck_events.append("begin") or {"ducked": True, "dropDb": 5.0},
                "end": lambda: duck_events.append("end") or True,
            },
            allow_hardware_audio=False,
        )
        svc_v.context_active = False
        svc_v.wallboard_active = False
        svc_v._wake_duck_held = True

        r_cmd = svc_v._emit_transcript(
            "Hey Jarvis, 225 for 8.",
            latency_ms=140,
            from_oww=True,
            oww_score=0.95,
            aec_active_at_wake=True,
        )
        self.assertFalse(r_cmd["emitted"])
        self.assertTrue(r_cmd.get("idleDropped"))
        self.assertEqual(spoken, ["Start a workout first"])

        # Non-command TV chatter still drops completely silently
        spoken.clear()
        r_tv = svc_v._emit_transcript(
            "Hey Jarvis, turn off.",
            latency_ms=120,
            from_oww=True,
            oww_score=0.95,
            aec_active_at_wake=True,
        )
        self.assertFalse(r_tv["emitted"])
        self.assertEqual(spoken, [])

    def test_pass2_lookback_walks_past_empty_walkby_burst(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="ac_pass2_walkby_"))
        svc: ac.ArmoryCamService | None = None
        try:
            svc = ac.ArmoryCamService(
                root_dir=tmp,
                drive_backup_dir="",
                voice_autostart=False,
                share_publish_enabled=False,
            )
            now_ms = int(time.time() * 1000)
            rack_cfg = svc._find_camera("Rack Cam") or svc.cameras[0]
            # Real lift burst at [now-220s .. now-185s], followed by newer walk-by burst at [now-140s .. now-120s]
            lift_s, lift_e = now_ms - 220_000, now_ms - 185_000
            walk_s, walk_e = now_ms - 140_000, now_ms - 120_000
            svc.session_samples = lambda sid: (  # type: ignore[method-assign]
                [{"startMs": lift_s + k * 2000, "endMs": lift_s + k * 2000 + 2000, "camera": rack_cfg.name, "energy": 46.0} for k in range(17)]
                + [{"startMs": walk_s + k * 2000, "endMs": walk_s + k * 2000 + 2000, "camera": rack_cfg.name, "energy": 7.5} for k in range(10)]
            )

            def fake_encode(cam_cfg, sid, s_ms, e_ms, out_path, *, scan_fps=12.5):
                out_path.write_bytes(b"scan")
                return True

            svc._encode_smart_scan_clip = fake_encode  # type: ignore[method-assign]

            scanned_windows: list[tuple[int, int]] = []

            def fake_detect(method, *, session_id, cam_cfg, win_s, win_e, set_at_ms, hold_sec, equip, ex_name, shared_scan_path=None):
                if method == "marker_cable":
                    scanned_windows.append((win_s, win_e))
                    if win_s <= lift_e and win_e >= lift_s:
                        return (lift_s, lift_e)
                return None

            svc._detect_window_for_method = fake_detect  # type: ignore[method-assign]
            svc.cut_clips_multi_dedup = lambda **kw: [{  # type: ignore[method-assign]
                "fileName": "Lat_Pulldown_test.mp4",
                "lanUrl": "/clips/test/Lat_Pulldown_test.mp4",
                "camera": rack_cfg.name,
                "startMs": kw["start_ms"],
                "endMs": kw["end_ms"],
            }]

            res = svc.auto_clip_recent(
                session_id="sess_walkby",
                ex_name="Lat Pulldown",
                set_at_ms=now_ms,
                set_id="lat_1",
                cameras=[rack_cfg.name],
                equip="cable",
                track_policy={"primary": "marker_cable", "fallback": "pose_v2"},
            )
            self.assertTrue(res.get("autoClip"), f"Expected Pass 2 to recover earlier lift burst: {res}")
            self.assertEqual(res.get("startMs"), lift_s)
            self.assertEqual(res.get("endMs"), lift_e)
            self.assertGreaterEqual(len(scanned_windows), 2)
        finally:
            if svc is not None:
                svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_record_clicker_seen_auto_ota_only_on_boot_or_heartbeat(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="ac_clicker_ota_"))
        svc: ac.ArmoryCamService | None = None
        try:
            svc = ac.ArmoryCamService(root_dir=tmp, voice_autostart=False)
            ota_calls: list[tuple[str, str]] = []
            svc._push_clicker_ota_fn = lambda ip, fw: ota_calls.append((ip, fw.name)) or True  # type: ignore[method-assign]
            target_rev = svc._target_clicker_rev()
            self.assertRegex(str(target_rev), r"^Rev v\d+\.\d+\.\d+$")

            # Click event with old rev must NOT interrupt workout button press with OTA
            svc.record_clicker_seen({"source": "armoryclicker", "event": "click", "ip": "192.168.1.34", "rev": "Rev v3.4.3"})
            time.sleep(0.08)
            self.assertEqual(ota_calls, [])

            # Boot event with target rev must NOT trigger OTA
            svc.record_clicker_seen({"source": "armoryclicker", "event": "boot", "ip": "192.168.1.34", "rev": target_rev})
            time.sleep(0.08)
            self.assertEqual(ota_calls, [])

            # Heartbeat with old rev MUST trigger background OTA
            svc.record_clicker_seen({"source": "armoryclicker", "event": "heartbeat", "ip": "192.168.1.34", "rev": "Rev v3.4.3"})
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline and not ota_calls:
                time.sleep(0.02)
            self.assertEqual(ota_calls, [("192.168.1.34", "firmware.bin")])
        finally:
            if svc is not None:
                svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_utterance_priority_queue_jumps_and_purges_rescue_backlog(self) -> None:
        q = rv._UtterancePriorityQueue(maxsize=4)
        q.put_nowait(("lyric_1", False, True, 0.99))
        q.put_nowait(("lyric_2", False, True, 0.99))
        self.assertEqual(q.qsize(), 2)
        # Real OWW command arrives -> purges queued rescue song-lyric backlog and goes straight to front
        q.put_nowait(("hey_jarvis_cmd", True, False, 0.0, {"owwScore": 0.95}))
        self.assertEqual(q.qsize(), 1)
        # Subsequent rescue item cannot displace or jump ahead of high-priority item
        q.put_nowait(("lyric_3", False, True, 0.98))
        self.assertEqual(q.qsize(), 2)
        first = q.get(timeout=0.1)
        second = q.get(timeout=0.1)
        self.assertEqual(first[0], "hey_jarvis_cmd")
        self.assertEqual(second[0], "lyric_3")

    def test_subprocess_priority_kwargs_flags(self) -> None:
        if os.name == "nt":
            no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            hi = ac._subprocess_priority_kwargs("above_normal")["creationflags"]
            lo = ac._subprocess_priority_kwargs("below_normal")["creationflags"]
            self.assertTrue(hi & no_win)
            self.assertTrue(hi & 0x00008000)
            self.assertTrue(lo & no_win)
            self.assertTrue(lo & 0x00004000)
            self.assertTrue(ac._set_current_process_priority("below_normal"))
            self.assertTrue(ac._set_current_process_priority("normal"))

    def test_wallboard_tailscale_guard_standby_and_no_progress_autosleep(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_wb_guard_"))
        cmds: list[list[str]] = []
        ts_peer = {"cur_addr": ""}

        def fake_runner(cmd: list[str], timeout: float) -> tuple[int, str, str]:
            cmds.append(cmd[1:])
            args = cmd[1:]
            if args[:1] == ["connect"]:
                return 0, f"connected to {args[1]}", ""
            if args[:1] == ["devices"]:
                return 0, "List of devices attached\n192.168.1.99:5555\tdevice\n", ""
            if args[-2:] == ["getprop", "ro.product.model"]:
                return 0, "AFTR\n", ""
            return 0, "Status: ok\n", ""

        def fake_ts_status() -> dict[str, Any]:
            return {
                "Peer": {
                    "pixel": {
                        "HostName": "pixel-10-pro-xl",
                        "TailscaleIPs": ["100.92.106.102", "fd7a:115c:a1e0::4228:6a67"],
                        "CurAddr": ts_peer["cur_addr"],
                    }
                }
            }

        svc: ac.ArmoryCamService | None = None
        try:
            adb = ac.FireTvAdbController(adb_bin="adb.exe", runner=fake_runner, settle_sec=0.0)
            svc = ac.ArmoryCamService(
                root_dir=tmp,
                adb_controller=adb,
                voice_autostart=False,
                tailscale_status_fn=fake_ts_status,
            )
            svc.update_config(
                {
                    "wallboard": {
                        "enabled": True,
                        "fireTvHost": "192.168.1.99",
                        "adbPort": 5555,
                        "wakeOnStart": True,
                        "sleepOnStop": True,
                        "idleSleepSec": 600,
                    },
                    "displays": {"idleSleepSec": 3600},
                }
            )
            app = ac.create_app(svc)
            client = app.test_client()
            snap_lift = {
                "ts": 1_763_500_000_000,
                "mode": "lift",
                "hr": {"bpm": 0, "fresh": False, "zone": 0, "pctMax": 0, "readyLimitBpm": 130, "drop60": 0, "readiness": "idle"},
                "voice": {"enabled": True, "listening": True, "armed": False, "wakeWord": "hey jarvis", "banner": None},
                "lift": {
                    "title": "Upper 2",
                    "started": True,
                    "paused": False,
                    "elapsedSec": 10,
                    "sinceLastSetSec": 10,
                    "setsDone": 0,
                    "setsTotal": 6,
                    "volumeText": "0 lb",
                    "rest": {"active": False, "remainingSec": 0, "totalSec": 0, "label": "", "over": False},
                    "hold": None,
                    "stage": {"kind": "single", "kicker": "1", "stations": [], "onDeck": None},
                },
            }

            # 1. Away on Tailscale (DERP / cellular): auto-wake via state, wake(force=False), and replay(wake=True) are suppressed
            for away_cur in ("", "172.58.10.5:41234"):
                ts_peer["cur_addr"] = away_cur
                svc._ts_peer_cache.clear()
                cmds.clear()

                r_wk = client.post(
                    "/api/wallboard/wake",
                    json={"state": snap_lift, "force": False, "sync": True},
                    environ_base={"REMOTE_ADDR": "100.92.106.102"},
                ).get_json()
                self.assertTrue(r_wk["adb"]["skipped"])
                self.assertFalse(adb.tv_awake_requested)

                r_st = client.post(
                    "/api/wallboard/state",
                    json={"state": snap_lift, "workoutActive": True},
                    environ_base={"REMOTE_ADDR": "100.92.106.102"},
                ).get_json()
                self.assertTrue(r_st.get("suppressedAutoWake"))
                self.assertFalse(adb.tv_awake_requested)

                r_rep = client.post(
                    "/api/wallboard/replay",
                    json={"url": "/clips/test.mp4", "wake": True},
                    environ_base={"REMOTE_ADDR": "100.92.106.102"},
                ).get_json()
                self.assertTrue(r_rep["ok"])
                time.sleep(0.06)
                self.assertFalse(adb.tv_awake_requested)
                self.assertFalse(any("KEYCODE_WAKEUP" in " ".join(c) for c in cmds))

            # Standby schedule sync over away Tailscale STILL succeeds (never wakes TV)
            r_sb = client.post(
                "/api/wallboard/state",
                json={
                    "state": {
                        "mode": "standby",
                        "standby": {"weekLabel": "Wk 3 · Away Sync", "todayItems": [], "scheduleSynced": True},
                    },
                    "workoutActive": False,
                },
                environ_base={"REMOTE_ADDR": "100.92.106.102"},
            ).get_json()
            self.assertTrue(r_sb["ok"])
            self.assertEqual(client.get("/wallboard/state").get_json()["standby"]["weekLabel"], "Wk 3 · Away Sync")
            self.assertFalse(adb.tv_awake_requested)

            # Manual force=True wake over away Tailscale still succeeds
            r_force = client.post(
                "/api/wallboard/wake",
                json={"state": snap_lift, "force": True, "sync": True},
                environ_base={"REMOTE_ADDR": "100.92.106.102"},
            ).get_json()
            self.assertTrue(r_force["adb"]["ok"])
            self.assertTrue(adb.tv_awake_requested)
            adb.sleep_now(svc.wallboard_cfg, reason="workout_finished")
            self.assertFalse(adb.tv_awake_requested)

            # 2. Tailscale client with home-LAN CurAddr OR direct LAN IP wakes normally
            ts_peer["cur_addr"] = f"{ac.detect_lan_ip().rsplit('.', 1)[0]}.242:53534"
            svc._ts_peer_cache.clear()
            cmds.clear()
            r_ts_lan = client.post(
                "/api/wallboard/wake",
                json={"state": snap_lift, "force": False, "sync": True},
                environ_base={"REMOTE_ADDR": "100.92.106.102"},
            ).get_json()
            self.assertTrue(r_ts_lan["adb"]["ok"], f"Unexpected skip: {r_ts_lan}")
            self.assertFalse(r_ts_lan["adb"].get("skipped", False), f"Unexpected skip: {r_ts_lan}")
            self.assertTrue(adb.tv_awake_requested)
            adb.sleep_now(svc.wallboard_cfg, reason="workout_finished")

            r_lan = client.post(
                "/api/wallboard/wake",
                json={"state": snap_lift, "force": False, "sync": True},
                environ_base={"REMOTE_ADDR": "192.168.1.242"},
            ).get_json()
            self.assertTrue(r_lan["adb"]["ok"])
            self.assertTrue(adb.tv_awake_requested)
            self.assertFalse(adb.last_wake_was_manual)

            # 3. Standby idle auto-sleep: auto-wake sleeps at 600s; active replay defers; manual wake waits for 3600s
            base_ms = adb.last_wake_ms
            self.assertIsNone(
                adb.check_timers(svc.wallboard_cfg, base_ms, workout_active=False, now_ms=base_ms + 300_000, replay_active=False)
            )
            # Active replay resets standby timer
            self.assertIsNone(
                adb.check_timers(svc.wallboard_cfg, base_ms, workout_active=False, now_ms=base_ms + 650_000, replay_active=True)
            )
            # Clear replay and let 600s pass -> sleeps via standby_idle_timeout
            cmds.clear()
            res_sb_sleep = adb.check_timers(
                svc.wallboard_cfg,
                base_ms,
                workout_active=False,
                now_ms=base_ms + 650_000 + 601_000,
                replay_active=False,
            )
            self.assertIsNotNone(res_sb_sleep)
            self.assertFalse(adb.tv_awake_requested)
            self.assertIn("standby_idle_timeout", adb.last_action)
            self.assertTrue(any("KEYCODE_SLEEP" in " ".join(c) for c in cmds))

            # Manual wake (Open Gym / voice) respects manual_standby_sleep_sec=3600
            adb.wake_and_launch(svc.wallboard_cfg, "http://192.168.1.152:8766/wallboard", force=True)
            self.assertTrue(adb.last_wake_was_manual)
            m_ms = adb.last_wake_ms
            self.assertIsNone(
                adb.check_timers(
                    svc.wallboard_cfg, m_ms, workout_active=False, now_ms=m_ms + 700_000, manual_standby_sleep_sec=3600
                )
            )
            self.assertTrue(adb.tv_awake_requested)
            res_man_sleep = adb.check_timers(
                svc.wallboard_cfg, m_ms, workout_active=False, now_ms=m_ms + 3_605_000, manual_standby_sleep_sec=3600
            )
            self.assertIsNotNone(res_man_sleep)
            self.assertFalse(adb.tv_awake_requested)

            # 4. No-progress active workout heartbeat does NOT hold TV awake past active_no_progress_sec (1200s)
            adb.wake_and_launch(svc.wallboard_cfg, "http://192.168.1.152:8766/wallboard", force=False)
            svc.wallboard.update_state(snap_lift, workout_active=True)
            first_act_ms = svc.wallboard.last_meaningful_activity_ms
            self.assertGreater(first_act_ms, 0)
            time.sleep(0.02)
            # Tick only passive clocks (ts, elapsedSec, sinceLastSetSec) -> meaningful activity must NOT advance
            snap_tick = json.loads(json.dumps(snap_lift))
            snap_tick["ts"] += 5000
            snap_tick["lift"]["elapsedSec"] += 5
            snap_tick["lift"]["sinceLastSetSec"] += 5
            svc.wallboard.update_state(snap_tick, workout_active=True)
            self.assertEqual(svc.wallboard.last_meaningful_activity_ms, first_act_ms)

            # Even if last_active_push_ms is fresh, stale last_activity_ms triggers workout_no_progress_timeout at >=1200s
            adb.last_wake_ms = first_act_ms
            res_no_prog = adb.check_timers(
                svc.wallboard_cfg,
                last_active_push_ms=first_act_ms + 1_250_000,
                workout_active=True,
                now_ms=first_act_ms + 1_260_000,
                last_activity_ms=first_act_ms,
                active_no_progress_sec=1200,
            )
            self.assertIsNotNone(res_no_prog)
            self.assertIn("workout_no_progress_timeout", adb.last_action)
            self.assertFalse(adb.tv_awake_requested)

            # Meaningful changes (fresh HR, active rest, or setsDone change) DO advance last_meaningful_activity_ms
            time.sleep(0.02)
            snap_hr = json.loads(json.dumps(snap_tick))
            snap_hr["hr"]["fresh"] = True
            snap_hr["hr"]["bpm"] = 128
            svc.wallboard.update_state(snap_hr, workout_active=True)
            hr_act_ms = svc.wallboard.last_meaningful_activity_ms
            self.assertGreater(hr_act_ms, first_act_ms)

            time.sleep(0.02)
            snap_set = json.loads(json.dumps(snap_tick))
            snap_set["lift"]["setsDone"] = 1
            svc.wallboard.update_state(snap_set, workout_active=True)
            self.assertGreater(svc.wallboard.last_meaningful_activity_ms, hr_act_ms)
        finally:
            if svc is not None:
                svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_sse_per_subscriber_wake_word_isolation(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="ac_sse_wake_"))
        svc: ac.ArmoryCamService | None = None
        try:
            svc = ac.ArmoryCamService(root_dir=tmp, voice_autostart=False)
            svc.voice.update_config({"wakeWord": "hey jarvis", "wakeEngine": "openwakeword"})
            svc.voice.set_context(active=True, wake_word="hey pixel", readback=False)

            pixel_stream = svc.voice.subscribe_sse(client_wake="hey pixel")
            _init_frame = json.loads(next(pixel_stream).decode("utf-8").split("data: ", 1)[1])
            self.assertEqual(svc.voice.sse_clients, 1)

            # A second client or context update setting wakeWord="armory" must NOT overwrite openWakeWord or re-prefix SSE transcripts
            svc.voice.set_context(active=True, wake_word="armory")
            self.assertEqual(svc.voice.status_dict()["wakeWord"], "hey jarvis")

            armory_stream = svc.voice.subscribe_sse(client_wake="armory")
            _init_armory = next(armory_stream)
            with svc.voice.lock:
                self.assertEqual(svc.voice.sse_clients, 2)

            # Regardless of subscriber client_wake ("hey pixel" / "armory"), SSE emits the real wake word ("Hey Jarvis, done")
            svc.voice._emit_transcript("Hey Jarvis, done", latency_ms=40, from_oww=True, source="armoryclicker")

            pixel_ev = json.loads(next(pixel_stream).decode("utf-8").split("data: ", 1)[1])
            armory_ev = json.loads(next(armory_stream).decode("utf-8").split("data: ", 1)[1])
            self.assertEqual(pixel_ev["type"], "transcript")
            self.assertEqual(pixel_ev["transcript"], "Hey Jarvis, done")
            self.assertEqual(pixel_ev["wakeWord"], "hey jarvis")
            self.assertEqual(armory_ev["transcript"], "Hey Jarvis, done")
            self.assertEqual(armory_ev["wakeWord"], "hey jarvis")

            pixel_stream.close()
            armory_stream.close()
        finally:
            if svc is not None:
                svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_cancel_auto_clip_aborts_inflight_scan_without_missed_alert(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="ac_cancel_auto_"))
        svc: ac.ArmoryCamService | None = None
        try:
            svc = ac.ArmoryCamService(root_dir=tmp, voice_autostart=False)
            app = ac.create_app(svc)
            client = app.test_client()
            now_ms = int(time.time() * 1000)
            started_ev = threading.Event()
            release_ev = threading.Event()

            def slow_detect(*args: Any, **kwargs: Any) -> tuple[int, int] | None:
                started_ev.set()
                release_ev.wait(timeout=3.0)
                return None

            svc._detect_window_for_method = slow_detect  # type: ignore[method-assign]
            svc._encode_smart_scan_clip = lambda *a, **kw: False  # type: ignore[method-assign]

            res_holder: dict[str, Any] = {}

            def run_auto() -> None:
                res_holder["res"] = svc.auto_clip_recent(
                    session_id="sess_cancel",
                    ex_name="Chest Fly Machine",
                    set_at_ms=now_ms,
                    set_id="fly_set_1",
                    cameras=["Fly Machine Cam"],
                    equip="machine",
                    track_policy={"primary": "marker_machine", "fallback": "pose_v2"},
                )

            t = threading.Thread(target=run_auto, daemon=True)
            t.start()
            self.assertTrue(started_ev.wait(timeout=2.0))

            cancel_resp = client.post(
                "/api/clip/cancel",
                json={"sessionId": "sess_cancel", "setId": "fly_set_1"},
            )
            self.assertEqual(cancel_resp.status_code, 200)
            cancel_data = cancel_resp.get_json()
            self.assertTrue(cancel_data["ok"])
            self.assertTrue(cancel_data["autoCancelled"])

            release_ev.set()
            t.join(timeout=3.0)
            self.assertFalse(t.is_alive())
            self.assertEqual(res_holder.get("res"), {"ok": True, "skipped": True, "reason": "cancelled"})
            self.assertFalse((tmp / "audits" / "missed_autoclips.jsonl").exists())
        finally:
            if svc is not None:
                svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_auto_clip_recent_cancelled_during_dedup_never_returns_live_files(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="ac_cancel_dedup_"))
        svc: ac.ArmoryCamService | None = None
        try:
            svc = ac.ArmoryCamService(root_dir=tmp, voice_autostart=False, share_publish_enabled=False)
            app = ac.create_app(svc)
            client = app.test_client()
            now_ms = int(time.time() * 1000)

            svc._detect_window_for_method = lambda *a, **kw: (now_ms - 35_000, now_ms - 5_000)  # type: ignore[method-assign]
            svc._encode_smart_scan_clip = lambda *a, **kw: True  # type: ignore[method-assign]

            def cancel_mid_cut(**kw: Any) -> list[dict[str, Any]]:
                resp = client.post("/api/clip/cancel", json={"sessionId": "sess_cd", "setId": "set_cd"})
                self.assertEqual(resp.status_code, 200)
                self.assertTrue(resp.get_json()["autoCancelled"])
                return [{"ok": True, "fileName": "Dumbbell_Curl_live.mp4", "lanUrl": "/clips/2026-12-09/Dumbbell_Curl_live.mp4"}]

            svc.cut_clips_multi_dedup = cancel_mid_cut  # type: ignore[method-assign]
            res = svc.auto_clip_recent(
                session_id="sess_cd",
                ex_name="Dumbbell Curl",
                set_at_ms=now_ms,
                set_id="set_cd",
                cameras=["Rack Cam"],
                equip="db",
                track_policy={"primary": "pose_db", "fallback": "none"},
            )
            self.assertEqual(res, {"ok": True, "skipped": True, "reason": "cancelled"})
            self.assertEqual(svc._inflight_auto_cancels, {})
        finally:
            if svc is not None:
                svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_deflicker_skips_replace_if_clip_modified_or_deleted(self) -> None:
        from unittest import mock

        tmp = Path(tempfile.mkdtemp(prefix="ac_df_guard_"))
        try:
            mp4 = tmp / "sample.mp4"
            mp4.write_bytes(b"original-content")
            orig_st = mp4.stat()

            fake_frm = __import__("numpy").zeros((32, 32, 3), dtype=__import__("numpy").uint8)

            class FakeCap:
                def __init__(self, _p: str) -> None:
                    self._calls = 0

                def isOpened(self) -> bool:
                    return True

                def read(self) -> tuple[bool, Any]:
                    self._calls += 1
                    return (True, fake_frm) if self._calls <= 4 else (False, None)

                def release(self) -> None:
                    pass

            class FakeProc:
                def __init__(self, out_path: Path) -> None:
                    self.stdin = mock.Mock()
                    self.stderr = mock.Mock()
                    self.stderr.read.return_value = b""
                    self._out = out_path

                def poll(self) -> int:
                    return 0

                def wait(self, timeout: int | None = None) -> int:
                    # Simulate trim_clip overwriting mp4_path while deflicker was encoding
                    mp4.write_bytes(b"trimmed-by-user-shorter")
                    self._out.write_bytes(b"deflickered-old-data" * 100)
                    return 0

            with (
                mock.patch.object(ac, "measure_rolling_led_banding", return_value={"amp5Med": 1.2, "ledP2p": 5.0, "fps": 25.0, "fPeakHz": 5.0}),
                mock.patch.object(ac.cv2, "VideoCapture", side_effect=FakeCap),
                mock.patch.object(ac.subprocess, "Popen", side_effect=lambda cmd, **kw: FakeProc(Path(cmd[-1]))),
            ):
                res = ac.deflicker_rolling_led_mp4(mp4, "ffmpeg")

            self.assertFalse(res.get("filtered"))
            self.assertEqual(res.get("skipped"), "modified_during_deflicker")
            self.assertEqual(mp4.read_bytes(), b"trimmed-by-user-shorter")
            self.assertNotEqual(mp4.stat().st_size, orig_st.st_size)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_pose_db_prefers_pose_v2_and_clips_route_sets_no_store(self) -> None:
        from unittest import mock

        tmp = Path(tempfile.mkdtemp(prefix="ac_posedb_"))
        svc: ac.ArmoryCamService | None = None
        try:
            svc = ac.ArmoryCamService(root_dir=tmp, voice_autostart=False, share_publish_enabled=False)
            app = ac.create_app(svc)
            client = app.test_client()

            rack_cfg = svc._find_camera("Rack Cam") or svc.cameras[0]
            scan_dummy = tmp / "scan.mp4"
            scan_dummy.write_bytes(b"mp4")
            now_ms = int(time.time() * 1000)

            with (
                mock.patch.object(ac, "detect_lift_bounds_in_video", return_value={"startSec": 12.0, "endSec": 44.0}),
                mock.patch.object(ac, "detect_station_sets_for_video") as mock_station,
            ):
                b = svc._detect_window_for_method(
                    "pose_db",
                    session_id="s_pdb",
                    cam_cfg=rack_cfg,
                    win_s=now_ms - 80_000,
                    win_e=now_ms + 3_000,
                    set_at_ms=now_ms,
                    equip="db",
                    ex_name="Rear Delt Fly",
                    shared_scan_path=scan_dummy,
                )
            self.assertEqual(b, (now_ms - 80_000 + 12_000, now_ms - 80_000 + 44_000))
            mock_station.assert_not_called()

            # Verify /clips serves with Cache-Control: no-store
            day_dir = svc.clips_root / "2026-12-09"
            day_dir.mkdir(parents=True, exist_ok=True)
            (day_dir / "test_clip.mp4").write_bytes(b"mp4data")
            resp = client.get("/clips/2026-12-09/test_clip.mp4")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
            resp.close()
        finally:
            if svc is not None:
                svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_one_euro_smoothing_zero_phase_and_gap_isolation(self) -> None:
        import math
        from server.armory_cam import lift_detector as ld

        rng = np.random.default_rng(42)
        times = np.arange(0.0, 12.0, 0.2, dtype=np.float64)
        clean = 0.50 + 0.12 * np.sin(2.0 * math.pi * times / 2.4)
        noisy = clean + rng.normal(0.0, 0.025, size=len(times))
        smoothed = ld.one_euro_smooth_1d(noisy, times)

        # Jitter RMSE against underlying clean sine should drop noticeably without phase lag
        err_noisy = float(np.sqrt(np.mean((noisy - clean) ** 2)))
        err_smooth = float(np.sqrt(np.mean((smoothed - clean) ** 2)))
        self.assertLess(err_smooth, err_noisy * 0.85)

        peak_clean_t = float(times[int(np.argmax(clean[5:25])) + 5])
        peak_sm_t = float(times[int(np.argmax(smoothed[5:25])) + 5])
        self.assertLessEqual(abs(peak_sm_t - peak_clean_t), 0.25)

        # Gap isolation: two separated present islands must not bleed across present=False gap
        frames: list[ld.PoseFrame] = []
        for idx_t, t in enumerate(times[:20]):
            if 8 <= idx_t <= 11:
                frames.append(ld.PoseFrame(t=float(t), present=False))
            else:
                base_sh = 0.25 if idx_t < 8 else 0.75
                frames.append(ld.PoseFrame(
                    t=float(t),
                    present=True,
                    cx=0.5,
                    cy=0.5,
                    bw=0.3,
                    bh=0.5,
                    sh_y=base_sh + (0.02 if idx_t % 2 == 0 else -0.02),
                    hip_y=0.55,
                ))
        out = ld.smooth_pose_frames_one_euro(frames)
        self.assertFalse(out[9].present)
        self.assertLess(out[7].sh_y, 0.35)
        self.assertGreater(out[12].sh_y, 0.65)

    def test_logged_reps_prior_and_bogus_rejection(self) -> None:
        import math
        from server.armory_cam import lift_detector as ld

        def _mk_frame(t: float, sh_y: float, cx: float = 0.52) -> ld.PoseFrame:
            return ld.PoseFrame(
                t=float(t),
                present=True,
                cx=cx,
                cy=0.50,
                bw=0.32,
                bh=0.55,
                torso_ang=14.0,
                sh_y=sh_y,
                hip_y=0.54,
                wrist_y=sh_y + 0.04,
                wrist_to_sh_y=0.20,
                elbow_ang=150.0,
                knee_ang=125.0,
                ankle_x=cx,
                ankle_y=0.82,
                torso_len=0.22,
                hip_ankle_dy=0.28,
            )

        # 6 clean squat reps (t=2..14s, period 2.0s) + weak trailing 0.5-rep bobble at t=15.0s
        frames: list[ld.PoseFrame] = []
        t = 0.0
        while t <= 18.0:
            if 2.0 <= t <= 14.0:
                ph = 0.5 - 0.5 * math.cos(2.0 * math.pi * (t - 2.0) / 2.0)
                frames.append(_mk_frame(t, 0.28 + 0.14 * ph))
            elif 14.4 <= t <= 15.6:
                # Weak partial trailing movement (amp ~ 0.055 < 0.72 * 0.14)
                ph = math.sin(math.pi * (t - 14.4) / 1.2)
                frames.append(_mk_frame(t, 0.28 + 0.055 * ph))
            else:
                frames.append(_mk_frame(t, 0.28))
            t += 0.2

        cyc_no_prior = ld._detect_rep_cycles(frames, 0, len(frames) - 1, posture="dynamic")
        cyc_with_prior = ld._detect_rep_cycles(
            frames, 0, len(frames) - 1, posture="dynamic", expected_reps=6, is_unilateral=False
        )
        self.assertIsNotNone(cyc_no_prior)
        self.assertIsNotNone(cyc_with_prior)
        self.assertGreater(cyc_no_prior["repCount"], 6.0)
        self.assertEqual(cyc_with_prior["repCount"], 6.0)

        # Unilateral target candidates support both per-leg (8) and combined (16)
        self.assertEqual(ld._target_rep_candidates(8, is_unilateral=True), [8.0, 16.0])

        # Bogus walking clip must STILL be rejected even when expected_reps=6 is provided
        walk_frames = [_mk_frame(i * 0.25, 0.28 + 0.01 * math.sin(i), cx=0.20 + 0.02 * i) for i in range(40)]
        self.assertIsNone(
            ld._detect_rep_cycles(walk_frames, 0, len(walk_frames) - 1, posture="dynamic", expected_reps=6)
        )

    def test_pose_calibration_and_auto_recent_logged_reps(self) -> None:
        import math
        from unittest import mock
        from server.armory_cam import lift_detector as ld
        from server.armory_cam import pose_calibration as pc

        tmp = Path(tempfile.mkdtemp(prefix="ac_posecal_"))
        svc: ac.ArmoryCamService | None = None
        try:
            # Template NCC scoring distinguishes matching cycle wave (-cos from min->max->min)
            t = np.linspace(0.0, 1.0, 32)
            tpl = -np.cos(2.0 * math.pi * t)
            tpl = tpl / np.linalg.norm(tpl)
            cyc_vals = -np.cos(2.0 * math.pi * np.linspace(0.0, 1.0, 21))
            vals = np.concatenate([cyc_vals[:-1], cyc_vals])
            ext = [(0, -1.0, "min"), (10, 1.0, "max"), (20, -1.0, "min"), (30, 1.0, "max"), (40, -1.0, "min")]
            self.assertGreater(ld.score_cycles_against_template(vals, ext, tpl), 0.90)

            samples = [
                {
                    "key": "d1|s1", "date": "2026-12-01", "exId": "deadlift", "exName": "Deadlift",
                    "exSlug": "deadlift", "exNameSlug": "deadlift", "camera": "Rack Cam", "camSlug": "rack-cam",
                    "channel": "hip_y", "medAmp": 0.14, "channelAmps": {"hip_y": 0.16, "sh_y": 0.15},
                    "stationCx": 0.54, "medBh": 0.58, "repPeriodSec": 3.0, "leadOffsetSec": 1.1, "tailOffsetSec": 0.9,
                    "templateWave": [round(float(v), 4) for v in tpl],
                },
                {
                    "key": "d2|s2", "date": "2026-12-02", "exId": "deadlift", "exName": "Deadlift",
                    "exSlug": "deadlift", "exNameSlug": "deadlift", "camera": "Rack Cam", "camSlug": "rack-cam",
                    "channel": "hip_y", "medAmp": 0.15, "channelAmps": {"hip_y": 0.17, "sh_y": 0.15},
                    "stationCx": 0.55, "medBh": 0.59, "repPeriodSec": 3.2, "leadOffsetSec": 0.9, "tailOffsetSec": 1.1,
                    "templateWave": [round(float(v), 4) for v in tpl],
                },
            ]
            doc = pc.aggregate_golden_samples(samples, model_name="yolo11n-pose.pt")
            pc.save_pose_profiles(tmp, doc)
            loaded = pc.load_pose_profiles(tmp)
            prof = pc.lookup_pose_profile(loaded, ex_id="deadlift", camera="Rack Cam")
            self.assertIsNotNone(prof)
            self.assertTrue(prof["active"])
            self.assertEqual(prof["dominantChannels"][0], "hip_y")

            # LOO date exclusion filters out d2 cleanly
            doc_loo = pc.aggregate_golden_samples(samples, exclude_dates={"2026-12-02"}, model_name="yolo11n-pose.pt")
            self.assertIsNone(pc.lookup_pose_profile(doc_loo, ex_id="deadlift", camera="Rack Cam"))

            svc = ac.ArmoryCamService(root_dir=tmp, voice_autostart=False, share_publish_enabled=False)
            app = ac.create_app(svc)
            client = app.test_client()

            r_prof = client.get("/api/calibration/profiles")
            self.assertEqual(r_prof.status_code, 200)
            p_json = r_prof.get_json()
            self.assertTrue(p_json["ok"])
            self.assertEqual(p_json["calibratedExercises"], 1)
            self.assertEqual(p_json["goldenClips"], 2)

            st_json = svc.status_snapshot()
            self.assertEqual(st_json["calibration"]["calibratedExercises"], 1)
            self.assertIn("clipCount", st_json["calibration"])

            # /api/clip/auto-recent passes loggedReps; wallboard lookup fills it when omitted
            wb_payload = {
                "mode": "lift",
                "workoutActive": True,
                "lift": {
                    "allExercises": [{
                        "exId": "deadlift",
                        "name": "Deadlift",
                        "exType": "weight",
                        "sets": [{"id": "set_wb_1", "r": 7, "done": True}],
                    }]
                },
            }
            svc.wallboard.update_state(wb_payload, workout_active=True, source_url="http://127.0.0.1")
            self.assertEqual(svc._lookup_wallboard_logged_reps("set_wb_1", "Deadlift"), 7.0)

            with mock.patch.object(svc, "auto_clip_recent", return_value={"ok": True, "skipped": True}) as m_auto:
                resp = client.post("/api/clip/auto-recent", json={
                    "sessionId": "s1",
                    "exId": "deadlift",
                    "exName": "Deadlift",
                    "setId": "set_wb_1",
                    "loggedReps": 6,
                })
                self.assertEqual(resp.status_code, 200)
                self.assertEqual(m_auto.call_args.kwargs["logged_reps"], 6.0)
                self.assertEqual(m_auto.call_args.kwargs["ex_id"], "deadlift")
        finally:
            if svc is not None:
                svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_trim_clip_resets_av_start_time_and_first_pts(self) -> None:
        """trim_clip must pass -avoid_negative_ts make_zero and aresample=async=1:first_pts=0 so both streams align at t=0."""
        import subprocess
        import tempfile

        tmp = Path(tempfile.mkdtemp(prefix="armory_trim_sync_test_"))
        svc = None
        try:
            svc = ac.ArmoryCamService(root_dir=tmp, voice_autostart=False, share_publish_enabled=False)
            day_dir = svc.clips_root / "2026-12-10"
            day_dir.mkdir(parents=True, exist_ok=True)
            src_clip = day_dir / "Squat_Test_120000_ab12cd.mp4"
            res_gen = subprocess.run(
                [
                    svc.ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi", "-i", "color=c=black:s=64x64:r=25:d=4",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=4",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "96k",
                    str(src_clip),
                ],
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(res_gen.returncode, 0, res_gen.stderr)

            seen_cmds: list[list[str]] = []
            orig_run = subprocess.run

            def _spy_run(cmd, *args, **kwargs):
                if isinstance(cmd, (list, tuple)) and "setpts=PTS-STARTPTS" in cmd:
                    seen_cmds.append(list(cmd))
                return orig_run(cmd, *args, **kwargs)

            with mock.patch("armory_cam_server.subprocess.run", side_effect=_spy_run), \
                 mock.patch.object(svc, "mirror_clip_to_drive", return_value={}):
                out, code = svc.trim_clip(
                    lan_url="/clips/2026-12-10/Squat_Test_120000_ab12cd.mp4",
                    start_sec=0.83,
                    end_sec=3.17,
                )
            self.assertEqual(code, 200, out)
            self.assertTrue(seen_cmds, "Expected trim_clip FFmpeg command")
            cmd = seen_cmds[0]
            self.assertNotIn("-avoid_negative_ts", cmd)
            self.assertIn("aresample=async=1:first_pts=0,asetpts=PTS-STARTPTS", cmd)
            self.assertIn("setpts=PTS-STARTPTS", cmd)
            self.assertIn("-bf", cmd)
            self.assertEqual(cmd[cmd.index("-bf") + 1], "0")

            ffprobe = str(Path(svc.ffmpeg).with_name("ffprobe.exe"))
            if Path(ffprobe).is_file():
                pr = subprocess.check_output(
                    [ffprobe, "-v", "error", "-show_entries", "stream=codec_type,start_time", "-of", "json", str(src_clip)],
                    text=True, timeout=10,
                )
                streams = {s["codec_type"]: float(s["start_time"]) for s in json.loads(pr)["streams"]}
                self.assertAlmostEqual(streams["video"], 0.0, places=3)
                self.assertAlmostEqual(streams["audio"], 0.0, places=3)
        finally:
            if svc is not None:
                svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_rtsp_capture_generation_prevents_duplicate_ffmpeg_on_pause_resume(self) -> None:
        import io
        from unittest import mock

        tmp = Path(tempfile.mkdtemp(prefix="armory_rtsp_gen_"))
        svc: ac.ArmoryCamService | None = None
        try:
            svc = ac.ArmoryCamService(root_dir=tmp, voice_autostart=False)
            svc.cameras = [
                ac.CameraConfig(name="Rack Cam", slug="rack_cam", rtsp_url="rtsp://127.0.0.1/rack", enabled=True),
            ]
            svc._started = True
            svc.motion_record_247 = True

            spawned: list[object] = []
            spawn_lock = threading.Lock()
            first_exited = threading.Event()

            class _FakeProc:
                def __init__(self, pid: int, fail_fast: bool) -> None:
                    self.pid = pid
                    self._fail_fast = fail_fast
                    self._killed = threading.Event()
                    self.returncode: int | None = 1 if fail_fast else None
                    if fail_fast:
                        self.stdout = io.BytesIO(b"")
                    else:
                        class _WaitStdout:
                            def __init__(self, ev: threading.Event) -> None:
                                self._ev = ev
                            def read(self, _n: int = 8192) -> bytes:
                                self._ev.wait(timeout=3.0)
                                return b""
                        self.stdout = _WaitStdout(self._killed)
                    self.stderr = io.BytesIO(b"")

                def poll(self) -> int | None:
                    if self._fail_fast:
                        return 1
                    return 0 if self._killed.is_set() else None

                def terminate(self) -> None:
                    self._killed.set()
                    self.returncode = 0

                def kill(self) -> None:
                    self._killed.set()
                    self.returncode = -9

                def wait(self, timeout: float | None = None) -> int:
                    if not self._fail_fast:
                        self._killed.wait(timeout=timeout)
                    return self.returncode or 0

            def _fake_popen(*_args: object, **_kwargs: object) -> _FakeProc:
                with spawn_lock:
                    idx = len(spawned) + 1
                    # First proc exits immediately to put thread 1 into backoff; subsequent procs stay alive
                    p = _FakeProc(1000 + idx, fail_fast=(idx == 1))
                    spawned.append(p)
                    if idx == 1:
                        first_exited.set()
                    return p

            with mock.patch("armory_cam_server.subprocess.Popen", side_effect=_fake_popen), \
                 mock.patch("armory_cam_server._assign_child_to_job"), \
                 mock.patch.object(svc, "_probe_ffmpeg_cuda_hwaccel", return_value=False):
                with svc.lock:
                    svc._restart_capture_workers()
                self.assertTrue(first_exited.wait(timeout=2.0))
                time.sleep(0.15)  # thread 1 is now sleeping inside _stop_event.wait(backoff=2.0)

                # Simulate pause -> rapid resume while thread 1 is in backoff
                with svc.lock:
                    svc.motion_record_247 = False
                    svc._restart_capture_workers()
                with svc.lock:
                    svc.motion_record_247 = True
                    svc._restart_capture_workers()

                deadline = time.monotonic() + 3.0
                while time.monotonic() < deadline:
                    with svc.lock:
                        if "rack_cam" in svc._procs:
                            break
                    time.sleep(0.02)
                # Wait past thread 1's 2.0s backoff to prove it exits immediately instead of spawning a duplicate
                time.sleep(2.2)

                with svc.lock:
                    live = [p for p in spawned if p.poll() is None]
                    self.assertEqual(len(live), 1, f"Expected 1 live ffmpeg, got {len(live)} (total spawned={len(spawned)})")
                    self.assertEqual(len(spawned), 2)
        finally:
            if svc is not None:
                svc._stop_event.set()
                with svc.lock:
                    for p in list(svc._procs.values()):
                        try:
                            p.kill()
                        except Exception:
                            pass
                svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_remote_mic_wake_preserves_int16_alignment_across_odd_byte_tcp_chunks(self) -> None:
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        sr = 16_000
        t_sp = np.linspace(0.0, 0.85, int(0.85 * sr), endpoint=False, dtype=np.float32)
        tone = 0.25 * np.sin(2.0 * np.pi * 440.0 * t_sp)
        sil = np.zeros(int(0.85 * sr), dtype=np.float32)
        expected_f32 = np.concatenate([tone, sil])
        wav_bytes = rv.encode_pcm16_wav_bytes(expected_f32, sr=sr)

        class _OddChunkHandler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Content-Length", str(len(wav_bytes)))
                self.end_headers()
                # Send 44-byte WAV header, then odd-sized chunks (513 bytes) so every read splits an int16 sample
                self.wfile.write(wav_bytes[:44])
                self.wfile.flush()
                off = 44
                while off < len(wav_bytes):
                    end = min(len(wav_bytes), off + 513)
                    self.wfile.write(wav_bytes[off:end])
                    self.wfile.flush()
                    off = end

            def log_message(self, format: str, *args: object) -> None:
                return

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), _OddChunkHandler)
        port = httpd.server_address[1]
        threading.Thread(target=httpd.serve_forever, daemon=True).start()

        tmp = Path(tempfile.mkdtemp(prefix="armory_odd_pcm_"))
        try:
            svc = ac.ArmoryCamService(root_dir=tmp, voice_autostart=False)
            captured_audio: list[np.ndarray] = []

            def _asr(audio16: np.ndarray, prompt: str, hotwords: str) -> str:
                captured_audio.append(audio16.copy())
                self.assertIn("Last set was", prompt)
                return "Last set was 160 for 10"

            svc.voice._asr_transcribe_fn = _asr
            svc.voice._remote_silero_vad.score_frame = (  # type: ignore[method-assign]
                lambda frame, rms_gate=0.004: 0.92 if float(np.sqrt(np.mean(frame * frame))) >= 0.05 else 0.05
            )
            res = svc.voice.trigger_remote_mic_wake(
                mic_url=f"http://127.0.0.1:{port}/api/mic/record?sec=3&gain=8",
                source="armoryclicker",
                max_sec=3.0,
                silence_stop_sec=0.80,
            )
            self.assertTrue(res["ok"])

            deadline = time.monotonic() + 4.0
            while time.monotonic() < deadline and not captured_audio:
                time.sleep(0.05)

            self.assertEqual(len(captured_audio), 1)
            got = captured_audio[0]
            # Verify pure 440 Hz tone energy survived without byte-swap noise spikes
            n_cmp = min(int(0.80 * sr), len(got))
            expected_i16 = np.clip(np.round(expected_f32[:n_cmp] * 32767.0), -32768, 32767).astype(np.float32) / 32768.0
            max_err = float(np.max(np.abs(got[:n_cmp] - expected_i16)))
            self.assertLess(max_err, 1e-4, f"Int16 byte misalignment corrupted waveform (max_err={max_err})")
        finally:
            httpd.shutdown()
            httpd.server_close()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_phase1_pass2_budget_and_chest_fly_pose_first(self) -> None:
        from unittest import mock

        tmp = Path(tempfile.mkdtemp(prefix="armory_p1_route_"))
        svc: ac.ArmoryCamService | None = None
        try:
            svc = ac.ArmoryCamService(root_dir=tmp, voice_autostart=False, share_publish_enabled=False)
            rack_cfg = next(c for c in svc.cameras if c.name == "Rack Cam")
            fly_cfg = ac.CameraConfig(
                name="Fly Machine Cam",
                slug="fly-machine-cam",
                enabled=True,
                rtsp_url=rack_cfg.rtsp_url,
                motion_threshold=3.0,
            )
            svc.cameras.append(fly_cfg)

            now_ms = 1_800_000_000_000
            lift_s = now_ms - 220_000
            svc.session_samples = lambda sid: [  # type: ignore[method-assign]
                {
                    "startMs": lift_s + k * 2000,
                    "endMs": lift_s + k * 2000 + 2000,
                    "camera": rack_cfg.name,
                    "energy": 25.0,
                }
                for k in range(18)
            ]

            called_windows: list[tuple[str, int, int]] = []
            clock_val = [0.0]

            def fake_perf() -> float:
                return clock_val[0]

            def fake_encode(cam_cfg, sid, s_ms, e_ms, out_path, *, scan_fps=12.5):
                out_path.write_bytes(b"scan")
                return True

            def fake_cut(**kw):
                return [{
                    "ok": True,
                    "fileName": "Lat_Pulldown_test.mp4",
                    "lanUrl": "/clips/2026-12-11/Lat_Pulldown_test.mp4",
                    "camera": kw["cameras"][0],
                    "startMs": kw["start_ms"],
                    "endMs": kw["end_ms"],
                    "durationSec": round((kw["end_ms"] - kw["start_ms"]) / 1000.0, 1),
                }]

            svc._encode_smart_scan_clip = fake_encode  # type: ignore[method-assign]
            svc.cut_clips_multi = fake_cut  # type: ignore[method-assign]

            def fake_detect(meth, **kw):
                called_windows.append((meth, kw["win_s"], kw["win_e"]))
                # Pass 1 burns 55s (> old 40s cliff) and finds nothing; Pass 2 scans [lift_s..lift_s+36s] and hits on motion
                if kw["win_s"] > lift_s + 60_000:
                    clock_val[0] += 18.5
                    return None
                if meth == "motion":
                    return (lift_s, lift_s + 30_000)
                return None

            with mock.patch.object(ac.time, "perf_counter", side_effect=fake_perf):
                with mock.patch.object(svc, "_detect_window_for_method", side_effect=fake_detect):
                    res = svc.auto_clip_recent(
                        session_id="sess_p1",
                        ex_name="Lat Pulldown",
                        set_at_ms=now_ms,
                        set_id="lat_1",
                        cameras=[rack_cfg.name],
                        equip="cable",
                        track_policy={"primary": "marker_cable", "fallback": "pose_v2"},
                    )
            self.assertTrue(res.get("autoClip"), f"Pass 2 should survive 55s Pass 1: {res}")
            self.assertTrue(any(w_s <= lift_s + 5000 for _, w_s, _ in called_windows))

            # Chest Fly Machine routes pose_v2 ahead of marker_machine
            fly_methods: list[str] = []

            def fake_fly_detect(meth, **kw):
                fly_methods.append(meth)
                if meth == "pose_v2":
                    return (now_ms - 35_000, now_ms - 5_000)
                return None

            svc.last_set_at_ms = {}
            with mock.patch.object(svc, "_detect_window_for_method", side_effect=fake_fly_detect):
                res_fly = svc.auto_clip_recent(
                    session_id="sess_p1_fly",
                    ex_id="c-mwvo01568g9",
                    ex_name="Chest Fly Machine",
                    set_at_ms=now_ms,
                    set_id="fly_1",
                    cameras=[fly_cfg.name],
                    equip="machine",
                    track_policy={"primary": "marker_machine", "fallback": "pose_v2"},
                )
            self.assertTrue(res_fly.get("autoClip"))
            self.assertEqual(fly_methods[0], "pose_v2")
        finally:
            if svc is not None:
                svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_phase1_bar_tracker_chest_fly_and_smith_row_head_trim(self) -> None:
        from types import SimpleNamespace
        from unittest import mock
        from server.armory_cam import bar_tracker as bt

        # 1. Bent-over Smith Row head trim drops pre-pull strap-wrapping extrema while preserving upright Smith RDL
        fps_r = 25.0
        n_r = int(32.0 * fps_r)
        times_r = np.arange(n_r, dtype=np.float64) / fps_r
        # Ext: setup at t=1..10.5s (6 extrema), then 10 working reps t=12..30s
        ext_ts = [1.0, 2.5, 4.5, 6.5, 8.5, 10.5] + [12.0 + 0.9 * k for k in range(21)]
        row_ext = [(int(round(ts * fps_r)), (-10.0 if i % 2 == 0 else 10.0), ("min" if i % 2 == 0 else "max")) for i, ts in enumerate(ext_ts)]

        class _FakeTensor:
            def __init__(self, arr):
                self._arr = np.asarray(arr, dtype=np.float32)
            def __len__(self):
                return len(self._arr)
            def cpu(self):
                return self
            def numpy(self):
                return self._arr

        class _FakeKP:
            def __init__(self, xy_arr, cf_arr):
                self.xy = _FakeTensor([xy_arr])
                self.conf = _FakeTensor([cf_arr])

        class _FakeBoxes:
            def __init__(self, box):
                self.xyxy = _FakeTensor([box])

        def _make_pose_res(t_idx: int, *, mode: str):
            t_s = float(t_idx) / fps_r
            fw_t, fh_t = 320.0, 240.0
            kp_xy = np.zeros((17, 2), dtype=np.float32)
            kp_cf = np.zeros(17, dtype=np.float32)
            for j in (5, 6, 9, 10, 11, 12):
                kp_cf[j] = 0.95
            if mode == "row":
                # Bent-over wrapping until t=12.5s (bh=0.40, w2s=0.95), then pulls (bh=0.44, w2s=0.52)
                bh_n = 0.40 if t_s < 12.5 else 0.44
                w2s_n = 0.95 if t_s < 12.5 else 0.52
                sh_y, hip_y = 0.46, 0.58
            else:
                # Upright Smith RDL (bh=0.60, straight arms w2s=0.88 throughout)
                bh_n = 0.60
                w2s_n = 0.88
                sh_y, hip_y = 0.34, 0.56
            wr_y = sh_y + w2s_n * (hip_y - sh_y)
            kp_xy[5] = [0.54 * fw_t, sh_y * fh_t]
            kp_xy[6] = [0.58 * fw_t, sh_y * fh_t]
            kp_xy[11] = [0.54 * fw_t, hip_y * fh_t]
            kp_xy[12] = [0.58 * fw_t, hip_y * fh_t]
            kp_xy[9] = [0.54 * fw_t, wr_y * fh_t]
            kp_xy[10] = [0.58 * fw_t, wr_y * fh_t]
            y1 = 0.30 * fh_t
            y2 = y1 + bh_n * fh_t
            return SimpleNamespace(keypoints=_FakeKP(kp_xy, kp_cf), boxes=_FakeBoxes([0.42 * fw_t, y1, 0.68 * fw_t, y2]))

        class _FakeCap:
            def __init__(self):
                self._fi = 0
            def isOpened(self): return True
            def get(self, prop):
                if prop == cv2.CAP_PROP_FPS: return fps_r
                if prop == cv2.CAP_PROP_FRAME_WIDTH: return 320.0
                if prop == cv2.CAP_PROP_FRAME_HEIGHT: return 240.0
                if prop == cv2.CAP_PROP_FRAME_COUNT: return float(n_r)
                return 0.0
            def grab(self):
                if self._fi >= n_r:
                    return False
                self._fi += 1
                return True
            def retrieve(self):
                cur = self._fi - 1
                fr = np.full((240, 320, 3), int(cur % 256), dtype=np.uint8)
                fr[0, 0, 0] = cur & 255
                fr[0, 1, 0] = (cur >> 8) & 255
                return True, fr
            def release(self): return None

        for mode in ("row", "rdl"):
            fake_model = SimpleNamespace(
                predict=lambda frames_in, **kw: [_make_pose_res(int(fr[0, 0, 0]) | (int(fr[0, 1, 0]) << 8), mode=mode) for fr in frames_in]
            )
            with mock.patch.object(bt, "_get_pose_veto_model", return_value=(fake_model, "cpu")):
                with mock.patch.object(bt.cv2, "VideoCapture", return_value=_FakeCap()):
                    veto, pruned_ext, head_s, _tail = bt._inspect_smith_pose_and_tail(Path("dummy_row.mp4"), row_ext, times_r)
                    self.assertFalse(veto)
                    if mode == "row":
                        self.assertIsNotNone(head_s)
                        self.assertGreaterEqual(head_s, 10.0)
                        self.assertGreaterEqual(float(times_r[pruned_ext[0][0]]), 10.5)
                    else:
                        self.assertIsNone(head_s)
                        self.assertEqual(len(pruned_ext), len(row_ext))

        # 2. chest_fly_cam accepts 9.2px horizontal flow stroke while rejecting noise below 6.5px
        n = 120
        fps = 25.0
        t_arr = np.arange(n, dtype=np.float64) / fps
        # Sinusoidal vy producing ~11.5px peak-to-peak displacement at 0.5Hz (>=7px prom, <13.5px barbell floor)
        vy = [0.0] + [0.78 * np.cos(2.0 * np.pi * 0.5 * t) for t in t_arr[1:]]
        grays = [np.full((24, 32), 40, dtype=np.uint8) for _ in range(n)]
        with mock.patch.object(bt, "_probe_video_meta", return_value=(fps, 428, 552, n / fps)):
            with mock.patch.object(
                bt,
                "_stream_roi_pass",
                return_value=("cpu", 32, 24, grays, list(t_arr), vy, [None] * n),
            ):
                fake_clip = Path(tempfile.gettempdir()) / "dummy_chest_fly_test.mp4"
                fake_clip.write_bytes(b"0")
                try:
                    trk = bt.extract_equipment_track(fake_clip, station="chest_fly_cam", use_nvdec=False)
                    self.assertIsNotNone(trk)
                    self.assertGreaterEqual(trk["strokePx"], 6.5)
                    self.assertLess(trk["strokePx"], 13.5)
                finally:
                    fake_clip.unlink(missing_ok=True)

    def test_phase1_lift_detector_leading_stub_tight_pause_and_isometric_floor(self) -> None:
        import math
        from server.armory_cam import lift_detector as ld

        def _mk(t: float, *, cx: float = 0.52, bh: float = 0.62, wy: float = 0.45, elb: float = 110.0, w2s: float = 0.35, sh_y: float = 0.25, hip_y: float = 0.56, present: bool = True) -> ld.PoseFrame:
            return ld.PoseFrame(
                t=float(t), present=present, cx=cx, cy=0.50, bw=0.30, bh=bh, torso_ang=10.0,
                sh_y=sh_y, hip_y=hip_y, wrist_y=wy, wrist_to_sh_y=w2s, elbow_ang=elb,
                knee_ang=120.0, ankle_x=cx, ankle_y=0.84, torso_len=0.24, hip_ankle_dy=0.28,
            )

        # 1. Seated DB press style leading kick-up stub at t=4..6s followed by 7s gap then 5 clean reps t=13..23s
        press_frames: list[ld.PoseFrame] = []
        t = 0.0
        while t <= 26.0:
            if 4.0 <= t <= 6.0:
                ph = math.sin(math.pi * (t - 4.0) / 2.0)
                press_frames.append(_mk(t, elb=105.0 + 55.0 * ph, wy=0.40 - 0.14 * ph, w2s=0.15 - 0.14 * ph))
            elif 13.0 <= t <= 23.0:
                ph = 0.5 - 0.5 * math.cos(2.0 * math.pi * (t - 13.0) / 2.0)
                press_frames.append(_mk(t, elb=95.0 + 70.0 * ph, wy=0.35 - 0.20 * ph, w2s=0.10 - 0.20 * ph))
            else:
                press_frames.append(_mk(t, elb=95.0, wy=0.35, w2s=0.10))
            t += 0.2
        cyc = ld._detect_rep_cycles(press_frames, 0, len(press_frames) - 1, posture="dynamic")
        self.assertIsNotNone(cyc)
        self.assertGreaterEqual(press_frames[cyc["firstRepIdx"]].t, 12.5)
        self.assertAlmostEqual(cyc["repCount"], 5.0, delta=0.5)

        # 2. Isometric 45s hold with foreground passerby occlusion at t=40..55s must NOT cut at 39.5s when logged_hold_sec=45
        iso_frames: list[ld.PoseFrame] = []
        t = 0.0
        while t <= 58.0:
            if 10.0 <= t < 40.0:
                iso_frames.append(_mk(t, cx=0.62, bh=0.66, wy=0.48, w2s=0.54, elb=98.0, sh_y=0.30, hip_y=0.58))
            elif 40.0 <= t <= 55.6:
                # Occluder steps in front (large bh=0.94, shifted cx=0.49, high elbow)
                iso_frames.append(_mk(t, cx=0.49, bh=0.94, wy=0.61, w2s=0.87, elb=151.0, sh_y=0.22, hip_y=0.60))
            else:
                iso_frames.append(_mk(t, cx=0.62, bh=0.66, wy=0.58, w2s=0.88, elb=155.0, sh_y=0.30, hip_y=0.58))
            t += 0.4
        blk = ld.detect_lift_blocks_from_pose(
            iso_frames, clip_dur_sec=58.0, multi_block=False, logged_hold_sec=45.0
        )
        self.assertEqual(len(blk), 1)
        self.assertGreaterEqual(blk[0]["endSec"], 54.0, f"Iso hold cut early on occluder: {blk[0]}")

        # 3. Same-scale lifter dropping arms and walking out early (t=30..34s) STILL exits early despite logged_hold_sec=45
        early_frames: list[ld.PoseFrame] = []
        t = 0.0
        while t <= 58.0:
            if 10.0 <= t <= 30.0:
                early_frames.append(_mk(t, cx=0.62, bh=0.66, wy=0.48, w2s=0.54, elb=98.0, sh_y=0.30, hip_y=0.58))
            else:
                # Same scale (bh=0.66) but walks across room and drops arms for >= 2s
                early_frames.append(_mk(t, cx=0.30, bh=0.66, wy=0.62, w2s=0.88, elb=162.0, sh_y=0.30, hip_y=0.58))
            t += 0.4
        blk_early = ld.detect_lift_blocks_from_pose(
            early_frames, clip_dur_sec=58.0, multi_block=False, logged_hold_sec=45.0
        )
        self.assertEqual(len(blk_early), 1)
        self.assertLess(blk_early[0]["endSec"], 32.0)

        # 4. tight_pause (>4.8s gap) does NOT merge a brief 1.6s pre-set blip into a DB Lateral Raise working set
        lat_frames: list[ld.PoseFrame] = []
        t = 0.0
        while t <= 36.0:
            if 2.0 <= t <= 3.6:
                ph = 0.5 - 0.5 * math.cos(2.0 * math.pi * (t - 2.0) / 1.6)
                lat_frames.append(_mk(t, cx=0.80, bh=0.66, wy=0.50 - 0.16 * ph, elb=148.0 + 28.0 * ph, w2s=0.45 - 0.16 * ph, sh_y=0.25 - 0.05 * ph, hip_y=0.56))
            elif 14.0 <= t <= 34.0:
                ph = 0.5 - 0.5 * math.cos(2.0 * math.pi * (t - 14.0) / 2.0)
                lat_frames.append(_mk(t, cx=0.80, bh=0.66, wy=0.50 - 0.22 * ph, elb=148.0 + 28.0 * ph, w2s=0.45 - 0.22 * ph, sh_y=0.25 - 0.05 * ph, hip_y=0.56))
            else:
                lat_frames.append(_mk(t, cx=0.80, bh=0.66, wy=0.50, elb=148.0, w2s=0.45, sh_y=0.25, hip_y=0.56))
            t += 0.2
        blk_lat = ld.detect_lift_blocks_from_pose(lat_frames, clip_dur_sec=36.0, multi_block=False)
        self.assertEqual(len(blk_lat), 1)
        self.assertGreaterEqual(blk_lat[0]["startSec"], 10.5, f"Pre-set blip merged into lateral raise: {blk_lat[0]}")
        self.assertEqual(blk_lat[0]["repCount"], 10.0)

    def test_pose_v2_rejects_tiny_static_bench_ghost_and_prefers_real_dynamic_set(self) -> None:
        import math
        from server.armory_cam import lift_detector as ld

        def _mk(t: float, *, cx: float, cy: float, bw: float, bh: float, sh_y: float, hip_y: float, wy: float, elb: float, w2s: float, had: float = 0.25) -> ld.PoseFrame:
            return ld.PoseFrame(
                t=float(t), present=True, cx=cx, cy=cy, bw=bw, bh=bh, torso_ang=35.0,
                sh_y=sh_y, hip_y=hip_y, wrist_y=wy, wrist_to_sh_y=w2s, elbow_ang=elb,
                knee_ang=135.0, ankle_x=cx, ankle_y=min(0.95, hip_y + had), torso_len=0.22, hip_ankle_dy=had,
            )

        frames: list[ld.PoseFrame] = []
        grays: list[np.ndarray] = []
        t = 0.0
        while t <= 34.0:
            img = np.full((90, 80), 40, dtype=np.uint8)
            if 2.0 <= t <= 12.0:
                # Tiny static empty-room mirror/bench ghost (bh=0.16, static pixels, jittery elbow_ang)
                ph = 0.5 - 0.5 * math.cos(2.0 * math.pi * (t - 2.0) / 3.0)
                frames.append(_mk(t, cx=0.69, cy=0.55, bw=0.34, bh=0.16, sh_y=0.50, hip_y=0.54, wy=0.48, elb=90.0 + 55.0 * ph, w2s=0.1, had=0.10))
            elif 16.0 <= t <= 32.0:
                # Real dynamic bent-over row (bh=0.45, real moving pixels in lifter bbox, 8 reps wrist_y)
                ph = 0.5 - 0.5 * math.cos(2.0 * math.pi * (t - 16.0) / 2.0)
                frames.append(_mk(t, cx=0.57, cy=0.54, bw=0.31, bh=0.45, sh_y=0.44, hip_y=0.57, wy=0.62 - 0.14 * ph, elb=155.0 - 50.0 * ph, w2s=0.45 - 0.14 * ph, had=0.26))
                y_bar = int(round(48 - 10 * ph))
                cv2.rectangle(img, (26, y_bar), (60, y_bar + 12), 200, -1)
            else:
                frames.append(_mk(t, cx=0.57, cy=0.54, bw=0.31, bh=0.45, sh_y=0.44, hip_y=0.57, wy=0.62, elb=155.0, w2s=0.45, had=0.26))
            grays.append(img)
            t += 0.4

        blocks = ld.detect_lift_blocks_from_pose(
            frames,
            clip_dur_sec=34.0,
            multi_block=False,
            frames_gray=grays,
            expected_reps=8.0,
        )
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]["posture"], "dynamic")
        self.assertGreaterEqual(blocks[0]["startSec"], 13.0)
        self.assertGreaterEqual(blocks[0]["repCount"], 7.0)

    def test_bar_tracker_extract_equipment_track_scales_smoothing_with_fps(self) -> None:
        from server.armory_cam import bar_tracker as bt

        n = 125
        fps = 12.5
        t_arr = np.arange(n, dtype=np.float64) / fps
        vy = [0.0] + [2.2 * np.cos(2.0 * np.pi * 0.625 * t) for t in t_arr[1:]]
        grays = [np.full((24, 32), 40, dtype=np.uint8) for _ in range(n)]
        with mock.patch.object(bt, "_probe_video_meta", return_value=(fps, 428, 552, n / fps)):
            with mock.patch.object(
                bt,
                "_stream_roi_pass",
                return_value=("cpu", 32, 24, grays, list(t_arr), vy, [None] * n),
            ):
                with mock.patch.object(bt, "_boxcar_smooth", wraps=bt._boxcar_smooth) as spy_smooth:
                    fake_clip = Path(tempfile.gettempdir()) / "dummy_smith_fps_scale.mp4"
                    fake_clip.write_bytes(b"0")
                    try:
                        trk = bt.extract_equipment_track(fake_clip, station="smith_bar", use_nvdec=False)
                        self.assertIsNotNone(trk)
                        self.assertGreaterEqual(trk["strokePx"], 10.5)
                        self.assertGreaterEqual(trk["repCount"], 4.0)
                        self.assertEqual(spy_smooth.call_args.kwargs.get("win"), 3)
                    finally:
                        fake_clip.unlink(missing_ok=True)

    def test_active_session_persists_restores_across_restart_and_auto_clip_resumes(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_sess_persist_"))
        try:
            svc1 = ac.ArmoryCamService(root_dir=tmp)
            svc1.start_session("sess_live", "Upper 1 (Finish)")
            state_file = tmp / "active_session.json"
            self.assertTrue(state_file.is_file())
            saved = json.loads(state_file.read_text(encoding="utf-8"))
            self.assertEqual(saved["sessionId"], "sess_live")
            self.assertEqual(saved["name"], "Upper 1 (Finish)")
            self.assertTrue(saved["recording"])
            self.assertFalse(saved["paused"])

            # Fresh service simulates process restart -> automatically restores recording session
            svc2 = ac.ArmoryCamService(root_dir=tmp)
            self.assertTrue(svc2.recording)
            self.assertFalse(svc2.paused)
            self.assertEqual(svc2.active_session_id, "sess_live")
            self.assertEqual(svc2.active_session_name, "Upper 1 (Finish)")

            # stop_session removes active_session.json cleanly
            svc2.stop_session("sess_live")
            self.assertFalse(state_file.exists())
            svc3 = ac.ArmoryCamService(root_dir=tmp)
            self.assertFalse(svc3.recording)
            self.assertIsNone(svc3.active_session_id)

            # Stale active_session.json (> ORPHAN_RECORDING_TIMEOUT_SEC) is ignored and unlinked
            state_file.write_text(
                json.dumps({
                    "sessionId": "sess_old",
                    "name": "Old Workout",
                    "recording": True,
                    "paused": False,
                    "updatedAtMs": int((time.time() - 7200) * 1000),
                }),
                encoding="utf-8",
            )
            svc4 = ac.ArmoryCamService(root_dir=tmp)
            self.assertFalse(svc4.recording)
            self.assertFalse(state_file.exists())

            # auto_clip_recent self-heals when session.json exists on disk but server booted in standby
            sess_dir = tmp / "tapes" / "sess_live"
            sess_dir.mkdir(parents=True, exist_ok=True)
            (sess_dir / "session.json").write_text(
                json.dumps({"sessionId": "sess_live", "name": "Upper 1 (Finish)", "kind": "workout"}),
                encoding="utf-8",
            )
            self.assertFalse(svc4.recording)
            res = svc4.auto_clip_recent(
                session_id="sess_live",
                ex_name="Pull-Up",
                set_at_ms=int(time.time() * 1000),
                cameras=["Smith Cam"],
                track_policy={"primary": "pose_v2", "fallback": "motion"},
            )
            self.assertTrue(res.get("ok"))
            self.assertTrue(svc4.recording)
            self.assertEqual(svc4.active_session_id, "sess_live")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_open_gym_reports_timeout_name_and_primary_wol_retries_early(self) -> None:
        # 1. TimeoutError has empty str(exc) -> open_gym surfaces "TimeoutError" instead of ""
        def slow_tv(*_args: object) -> dict[str, object]:
            raise TimeoutError()

        ctrl = dc.GymDisplayController(
            config=dc.GymDisplaysConfig(
                primary=dc.PrimaryDisplayConfig(enabled=True, host="192.168.1.230", mac="bc:09:b9:e7:35:26"),
                spin=dc.SpinDisplayConfig(enabled=False, host=""),
                cube_host="",
            ),
            allow_network=False,
            sleep_fn=lambda _s: None,
        )
        with mock.patch.object(ctrl, "ensure_primary_hdmi_ready", side_effect=slow_tv):
            og = ctrl.execute("open_gym", "run")
        self.assertFalse(og["results"]["tv"]["ok"])
        self.assertEqual(og["results"]["tv"]["error"], "TimeoutError")
        self.assertIn("tv", og.get("failedTargets", []))

        # 2. Early WoL fires before adb connect when TCP :5555 is initially unreachable
        adb_calls: list[list[str]] = []
        wol_calls: list[str] = []

        def fake_default_runner(cmd: list[str], _to: float) -> tuple[int, str, str]:
            adb_calls.append(cmd)
            joined = " ".join(cmd)
            if "devices" in cmd:
                return 0, "List of devices attached\n192.168.1.230:5555\tdevice\n", ""
            if "dumpsys power" in joined:
                return 0, "mWakefulness=Awake\nDisplay Power: state=ON\n", ""
            if "dumpsys tv_input" in joined:
                return 0, "com.mediatek.tis/.HdmiInputService/HW2\ncom.mediatek.tis/.HdmiInputService/HW3\n  inputId: com.mediatek.tis/.HdmiInputService/HW3\n", ""
            return 0, "ok", ""

        fake_adb = ac.FireTvAdbController(adb_bin="adb.exe", runner=fake_default_runner, settle_sec=0.0)
        # Pretend runner IS _default_runner so real_net pre-WoL branch runs under mock
        fake_adb._default_runner = fake_default_runner  # type: ignore[method-assign]
        ctrl2 = dc.GymDisplayController(
            config=dc.GymDisplaysConfig(
                primary=dc.PrimaryDisplayConfig(enabled=True, host="192.168.1.230", mac="bc:09:b9:e7:35:26"),
                spin=dc.SpinDisplayConfig(enabled=False, host=""),
            ),
            adb_controller=fake_adb,
            wol_sender=lambda mac: (wol_calls.append(mac), [mac])[1],
            sleep_fn=lambda _s: None,
            allow_network=True,
        )
        with mock.patch.object(dc, "_tcp_port_reachable", side_effect=[False, False, True]):
            r_tv = ctrl2.ensure_primary_hdmi_ready("hdmi2")
        self.assertTrue(r_tv["ok"])
        self.assertTrue(r_tv["alreadyReady"])
        self.assertEqual(wol_calls, ["bc:09:b9:e7:35:26"])
        # Because reset_offline=True was passed on wake, disconnect ran before connect
        self.assertEqual(adb_calls[0][1:], ["disconnect", "192.168.1.230:5555"])

    def test_parse_and_evict_stale_adb_youtube_tasks(self) -> None:
        recents_sample = (
            "  * Recent #0: TaskRecord{71c4b82 #871 A=10210:com.amazon.firetv.youtube U=0 StackId=20 sz=1}\n"
            "    userId=0 effectiveUid=u0a210 mCallingUid=2000 mUserSetupComplete=true mCallingPackage=null\n"
            "    intent={act=android.intent.action.VIEW (has data) flg=0x10000000 pkg=com.amazon.firetv.youtube cmp=com.amazon.firetv.youtube/dev.cobalt.app.MainActivity}\n"
            "  * Recent #1: TaskRecord{76f2f06 #852 A=10150:com.amazon.tv.launcher.home U=0 StackId=0 sz=1}\n"
            "    userId=0 effectiveUid=u0a150 mCallingUid=0\n"
            "    intent={act=android.intent.action.MAIN cat=[android.intent.category.HOME] cmp=com.amazon.tv.launcher/.ui.HomeActivity_vNext}\n"
            "  * Recent #2: TaskRecord{aaaa111 #900 A=10210:com.amazon.firetv.youtube U=0 StackId=25 sz=1}\n"
            "    userId=0 effectiveUid=u0a210 mCallingUid=10150\n"
            "    intent={act=android.intent.action.MAIN cat=[android.intent.category.LEANBACK_LAUNCHER] pkg=com.amazon.firetv.youtube cmp=com.amazon.firetv.youtube/dev.cobalt.app.MainActivity}\n"
        )
        parsed = dc.parse_stale_adb_youtube_tasks(recents_sample)
        self.assertEqual(parsed, [{"taskId": 871, "stackId": 20}])

        cube_state = {"playing": True, "has_stale": True}
        adb_cmds: list[list[str]] = []

        def cube_runner(cmd: list[str], _to: float) -> tuple[int, str, str]:
            adb_cmds.append(cmd)
            joined = " ".join(cmd)
            if "devices" in cmd:
                return 0, "List of devices attached\n192.168.1.151:5555\tdevice\n", ""
            if "dumpsys media_session" in joined:
                st_code = "3" if cube_state["playing"] else "2"
                return 0, f"package=com.amazon.firetv.youtube\nactive=true\nPlaybackState {{state={st_code}, speed=1.0}}\n", ""
            if "dumpsys activity recents" in joined:
                return 0, (recents_sample if cube_state["has_stale"] else ""), ""
            if "dumpsys" in cmd and "power" in cmd:
                return 0, "mWakefulness=Awake\nDisplay Power: state=ON\n", ""
            if "am stack remove 20" in joined:
                cube_state["has_stale"] = False
            return 0, "ok", ""

        ctrl = dc.GymDisplayController(
            config=dc.GymDisplaysConfig(
                primary=dc.PrimaryDisplayConfig(enabled=False, host=""),
                spin=dc.SpinDisplayConfig(enabled=False, host=""),
                cube_host="192.168.1.151",
            ),
            adb_controller=ac.FireTvAdbController(adb_bin="adb.exe", runner=cube_runner, settle_sec=0.0),
            sleep_fn=lambda _s: None,
            allow_network=False,
        )

        # While media is actively playing, ensure_cube_awake & app:youtube MUST NOT interrupt YouTube
        res_awake_play = ctrl.ensure_cube_awake()
        self.assertTrue(res_awake_play["ok"])
        self.assertTrue(res_awake_play["youtubeCleanup"].get("skipped"))
        self.assertFalse(any("force-stop" in " ".join(c) for c in adb_cmds))

        # When Cube is idle (paused/stopped), ensure_cube_awake evicts task #871 / StackId 20
        adb_cmds.clear()
        cube_state["playing"] = False
        res_awake_idle = ctrl.ensure_cube_awake()
        self.assertTrue(res_awake_idle["ok"])
        self.assertTrue(res_awake_idle["youtubeCleanup"].get("cleared"))
        self.assertEqual(res_awake_idle["youtubeCleanup"].get("stackIds"), [20])
        self.assertTrue(any("am force-stop com.amazon.firetv.youtube" in " ".join(c) for c in adb_cmds))
        self.assertTrue(any("am stack remove 20" in " ".join(c) for c in adb_cmds))

        # On close_gym / cube off, stale task is evicted even if media had been playing before pause
        adb_cmds.clear()
        cube_state["playing"] = True
        cube_state["has_stale"] = True
        res_off = ctrl.execute("cube", "off")
        self.assertTrue(res_off["ok"])
        self.assertTrue(res_off["youtubeCleanup"].get("cleared"))
        flat = [" ".join(c) for c in adb_cmds]
        idx_pause = next(i for i, s in enumerate(flat) if "keyevent 127" in s)
        idx_rm = next(i for i, s in enumerate(flat) if "am stack remove 20" in s)
        idx_sleep = next(i for i, s in enumerate(flat) if "keyevent 223" in s)
        self.assertLess(idx_pause, idx_rm)
        self.assertLess(idx_rm, idx_sleep)

    def test_phase2_manual_trim_flywheel_and_incremental_cache(self) -> None:
        pc = ac.pc
        tmp = Path(tempfile.mkdtemp(prefix="armory_phase2_flywheel_"))
        try:
            (tmp / "clips" / "2026-12-11").mkdir(parents=True, exist_ok=True)
            (tmp / "audits").mkdir(parents=True, exist_ok=True)
            (tmp / "calibration").mkdir(parents=True, exist_ok=True)

            clip_bench = tmp / "clips" / "2026-12-11" / "Barbell_Bench_Press_120000_aaaaaa.mp4"
            clip_bench.write_bytes(b"fake_mp4_bench_clip")
            clip_blind = tmp / "clips" / "2026-12-11" / "Pull_Up_120500_bbbbbb.mp4"
            clip_blind.write_bytes(b"fake_mp4_blind_clip")

            # Existing human Blind Audit must NOT be overwritten by a manual trim promotion
            gt_path = tmp / "audits" / "ground_truth_index.json"
            gt_path.write_text(
                json.dumps(
                    {
                        "2026-12-11-upper-cal|Pull_Up_120500_bbbbbb.mp4": {
                            "slug": "2026-12-11-upper-cal",
                            "date": "2026-12-11",
                            "setKey": "s-blind",
                            "exId": "pull-up",
                            "exName": "Pull-Up",
                            "camera": "Smith Cam",
                            "fileName": "Pull_Up_120500_bbbbbb.mp4",
                            "autoStatus": "AUTO_OK",
                            "loggedReps": 10,
                            "trimStartSec": 1.5,
                            "trimEndSec": 19.0,
                            "origDurSec": 22.0,
                            "groundTruthReps": 10,
                            "verdicts": ["good_trim"],
                        }
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )

            blocked = pc.promote_manual_trim_to_ground_truth(
                tmp,
                file_name="Pull_Up_120500_bbbbbb.mp4",
                clip_path=clip_blind,
                date_str="2026-12-11",
                ex_id="pull-up",
                ex_name="Pull-Up",
                camera="Smith Cam",
                logged_reps=10,
                trim_start_sec=0.5,
                trim_end_sec=12.0,
                orig_dur_sec=22.0,
            )
            self.assertFalse(blocked)

            pc.record_manual_trim(
                tmp,
                file_name="Barbell_Bench_Press_120000_aaaaaa.mp4",
                clip_path=clip_bench,
                ex_id="barbell-bench-press",
                ex_name="Barbell Bench Press",
                camera="Rack Cam",
                logged_reps=8,
                trim_start_sec=2.0,
                trim_end_sec=18.5,
                orig_dur_sec=24.0,
                promote_gt=True,
            )
            gt_map = json.loads(gt_path.read_text(encoding="utf-8"))
            self.assertEqual(
                gt_map["2026-12-11-upper-cal|Pull_Up_120500_bbbbbb.mp4"]["groundTruthReps"],
                10,
            )
            man_entry = gt_map.get("manual_trim|Barbell_Bench_Press_120000_aaaaaa.mp4")
            self.assertIsNotNone(man_entry)
            self.assertEqual(man_entry["slug"], "manual_trim")
            self.assertIsNone(man_entry["groundTruthReps"])
            self.assertEqual(man_entry["trimStartSec"], 2.0)
            self.assertEqual(man_entry["trimEndSec"], 18.5)
            self.assertEqual(man_entry["exId"], "barbell-bench-press")

            # Sync is idempotent when nothing changed
            self.assertEqual(pc.sync_manual_trims_to_ground_truth(tmp), 0)

            # Incremental golden-sample cache avoids re-extracting unchanged videos
            calls = {"n": 0}

            def _fake_extract(video_path: Path, **kwargs: object) -> dict[str, object]:
                calls["n"] += 1
                return {
                    "channel": "wrist_y",
                    "medAmp": 0.22,
                    "channelAmps": {"wrist_y": 0.22},
                    "stationCx": 0.50,
                    "medBh": 0.58,
                    "medHipY": 0.55,
                    "medTorsoAng": 18.0,
                    "medW2s": 0.20,
                    "repPeriodSec": 2.2,
                    "leadOffsetSec": 1.0,
                    "tailOffsetSec": 1.0,
                    "templateWave": [round(1.0 / (32.0 ** 0.5), 4)] * 32,
                }

            with mock.patch.object(pc, "extract_golden_sample", side_effect=_fake_extract):
                s1 = pc.extract_all_golden_samples(tmp, model_path="yolo11n-pose.pt", use_cache=True)
                self.assertEqual(len(s1), 2)
                self.assertEqual(calls["n"], 2)
                self.assertTrue((tmp / "calibration" / "golden_samples_cache.json").is_file())

                s2 = pc.extract_all_golden_samples(tmp, model_path="yolo11n-pose.pt", use_cache=True)
                self.assertEqual(len(s2), 2)
                self.assertEqual(calls["n"], 2)

                # Changing a GT entry invalidates just that entry's cache key
                gt_map["manual_trim|Barbell_Bench_Press_120000_aaaaaa.mp4"]["trimEndSec"] = 19.0
                gt_path.write_text(json.dumps(gt_map, indent=2), encoding="utf-8")
                s3 = pc.extract_all_golden_samples(tmp, model_path="yolo11n-pose.pt", use_cache=True)
                self.assertEqual(len(s3), 2)
                self.assertEqual(calls["n"], 3)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_phase2_index_jsonl_persists_rep_telemetry(self) -> None:
        import math
        ld = ac.ld

        conf_hi = ld.compute_rep_confidence(
            rep_count=8.0,
            blind_reps=8.0,
            dts=[2.1, 2.2, 2.0, 2.1, 2.2, 2.0, 2.1],
            amps=[0.22] * 7,
            snr=4.0,
            cal_active=True,
        )
        conf_lo = ld.compute_rep_confidence(
            rep_count=10.0,
            blind_reps=5.0,
            dts=[1.0, 4.5, 1.2],
            amps=[0.04, 0.25, 0.05],
            snr=1.1,
            cal_active=False,
        )
        self.assertGreaterEqual(conf_hi, 0.85)
        self.assertLess(conf_lo, conf_hi)

        frames: list[ld.PoseFrame] = []
        t = 0.0
        while t <= 22.0:
            if 3.0 <= t <= 19.0:
                ph = 0.5 - 0.5 * math.cos(2.0 * math.pi * (t - 3.0) / 2.0)
                frames.append(
                    ld.PoseFrame(
                        t=float(t),
                        present=True,
                        cx=0.52,
                        cy=0.50,
                        bw=0.30,
                        bh=0.62,
                        torso_ang=10.0,
                        sh_y=0.25,
                        hip_y=0.56,
                        wrist_y=0.45 - 0.20 * ph,
                        wrist_to_sh_y=0.20 - 0.20 * ph,
                        elbow_ang=95.0 + 70.0 * ph,
                        knee_ang=120.0,
                        ankle_x=0.52,
                        ankle_y=0.84,
                        torso_len=0.24,
                        hip_ankle_dy=0.28,
                    )
                )
            else:
                frames.append(
                    ld.PoseFrame(
                        t=float(t),
                        present=True,
                        cx=0.52,
                        cy=0.50,
                        bw=0.30,
                        bh=0.62,
                        torso_ang=10.0,
                        sh_y=0.25,
                        hip_y=0.56,
                        wrist_y=0.45,
                        wrist_to_sh_y=0.20,
                        elbow_ang=95.0,
                        knee_ang=120.0,
                        ankle_x=0.52,
                        ankle_y=0.84,
                        torso_len=0.24,
                        hip_ankle_dy=0.28,
                    )
                )
            t += 0.2
        blks = ld.detect_lift_blocks_from_pose(frames, clip_dur_sec=22.0, multi_block=False, expected_reps=8)
        self.assertEqual(len(blks), 1)
        self.assertIn("blindRepCount", blks[0])
        self.assertIn("repConfidence", blks[0])
        self.assertIn("detectorMethod", blks[0])
        self.assertAlmostEqual(float(blks[0]["blindRepCount"]), 8.0, delta=1.0)
        self.assertTrue(str(blks[0]["detectorMethod"]).startswith("pose_v2:"))

        tmp = Path(tempfile.mkdtemp(prefix="armory_phase2_idx_"))
        svc: ac.ArmoryCamService | None = None
        try:
            svc = ac.ArmoryCamService(root_dir=tmp, voice_autostart=False)
            now_ms = int(time.time() * 1000)
            seg_path = tmp / "fake_seg.ts"
            seg_path.write_bytes(b"fake_ts_segment")
            fake_seg = ac.SegmentInfo(
                path=seg_path,
                start_ms=now_ms - 120_000,
                end_ms=now_ms + 5_000,
                energy=15.0,
                camera="Rack Cam",
            )

            def _fake_scan(_cam, _sid, _ws, _we, out_p: Path, scan_fps: float = 5.0) -> bool:
                out_p.parent.mkdir(parents=True, exist_ok=True)
                out_p.write_bytes(b"fake_scan_mp4_bytes")
                return True

            def _fake_encode(_segs, _cam, _sms, _ems, out_p: Path, **_kw) -> bool:
                out_p.parent.mkdir(parents=True, exist_ok=True)
                out_p.write_bytes(b"fake_final_clip_bytes")
                return True

            fake_blk = {
                "startSec": 10.0,
                "endSec": 34.0,
                "repCount": 10.0,
                "blindRepCount": 11.0,
                "repConfidence": 0.87,
                "detectorMethod": "pose_v2:wrist_y",
                "unilateralSplit": {"leftReps": 5.0, "rightReps": 6.0},
            }

            with (
                mock.patch.object(svc, "_encode_smart_scan_clip", side_effect=_fake_scan),
                mock.patch.object(ac, "detect_lift_bounds_in_video", return_value=fake_blk),
                mock.patch.object(svc, "find_segments", return_value=[fake_seg]),
                mock.patch.object(svc, "_encode_segments_mp4", side_effect=_fake_encode),
                mock.patch.object(svc, "_segment_has_audio", return_value=False),
                mock.patch.object(svc, "_probe_duration_sec", return_value=24),
                mock.patch.object(svc, "_postprocess_clip_bg", return_value=None),
                mock.patch.object(ac, "extract_video_thumb", return_value=""),
            ):
                res = svc.auto_clip_recent(
                    session_id="sess-phase2",
                    set_id="set-phase2-01",
                    ex_id="barbell-bench-press",
                    ex_name="Barbell Bench Press",
                    set_at_ms=now_ms,
                    logged_reps=10,
                    track_policy={"primary": "pose_v2", "fallback": "none"},
                    cameras=["Rack Cam"],
                    include_audio=False,
                )

            self.assertTrue(res.get("ok"))
            self.assertFalse(res.get("skipped"))
            rows = [
                json.loads(line)
                for line in svc.clips_index_path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            self.assertEqual(len(rows), 1)
            row = rows[0]
            self.assertEqual(row["exId"], "barbell-bench-press")
            self.assertEqual(row["setId"], "set-phase2-01")
            self.assertTrue(row["autoClip"])
            self.assertEqual(row["loggedReps"], 10.0)
            self.assertEqual(row["priorReps"], 10.0)
            self.assertEqual(row["blindReps"], 11.0)
            self.assertEqual(row["repConfidence"], 0.87)
            self.assertEqual(row["detectorMethod"], "pose_v2:wrist_y")
            self.assertEqual(row["unilateralSplit"], {"leftReps": 5.0, "rightReps": 6.0})
        finally:
            if svc is not None:
                svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_phase3_dual_mode_blind_auditor_unilateral_split_and_multidate_gt(self) -> None:
        import math
        from server.armory_cam import bench_pose_models as bm
        ld = ac.ld
        pc = ac.pc
        bt = ac.bt if hasattr(ac, "bt") else None
        if bt is None:
            from server.armory_cam import bar_tracker as bt  # type: ignore[no-redef]

        # 1. Multi-date clip resolution + _BAD_VERDICTS ("not_a_lift") filtering
        tmp = Path(tempfile.mkdtemp(prefix="armory_phase3_gt_"))
        try:
            old_day = tmp / "clips" / "2026-12-03"
            old_day.mkdir(parents=True, exist_ok=True)
            (tmp / "audits").mkdir(parents=True, exist_ok=True)
            (tmp / "calibration").mkdir(parents=True, exist_ok=True)

            good_mp4 = old_day / "Lat_Pulldown_101500_aaa111.mp4"
            bad_mp4 = old_day / "Lat_Pulldown_102000_bbb222.mp4"
            for mp in (good_mp4, bad_mp4):
                vw = cv2.VideoWriter(str(mp), cv2.VideoWriter_fourcc(*"mp4v"), 5.0, (64, 64))
                for _ in range(10):
                    vw.write(np.zeros((64, 64, 3), dtype=np.uint8))
                vw.release()

            gt_doc = {
                "2026-12-11-upper-cal|upper_cal:good": {
                    "slug": "2026-12-11-upper-cal",
                    "date": "2026-12-11",
                    "exId": "lat-pulldown",
                    "exName": "Lat Pulldown",
                    "camera": "Rack Cam",
                    "fileName": good_mp4.name,
                    "trimStartSec": 0.2,
                    "trimEndSec": 1.8,
                    "origDurSec": 2.0,
                    "loggedReps": 10,
                    "groundTruthReps": 10,
                    "verdicts": ["clean"],
                },
                "2026-12-11-upper-cal|upper_cal:bad": {
                    "slug": "2026-12-11-upper-cal",
                    "date": "2026-12-11",
                    "exId": "lat-pulldown",
                    "exName": "Lat Pulldown",
                    "camera": "Rack Cam",
                    "fileName": bad_mp4.name,
                    "trimStartSec": 0.0,
                    "trimEndSec": 2.0,
                    "origDurSec": 2.0,
                    "groundTruthReps": None,
                    "verdicts": ["not_a_lift"],
                },
            }
            (tmp / "audits" / "ground_truth_index.json").write_text(json.dumps(gt_doc), encoding="utf-8")

            resolved = bm._resolve_gt_entries(tmp)
            self.assertEqual(len(resolved), 2)
            by_fn = {r["fileName"]: r for r in resolved}
            self.assertEqual(by_fn[good_mp4.name]["date"], "2026-12-03")
            self.assertTrue(bm._is_usable_gt("", by_fn[good_mp4.name]["verdicts"]))
            self.assertFalse(bm._is_usable_gt("", by_fn[bad_mp4.name]["verdicts"]))

            seen_paths: list[str] = []

            def _fake_extract(video_path: Path, **kwargs: object) -> dict[str, object]:
                seen_paths.append(video_path.name)
                return {
                    "channel": "wrist_y",
                    "medAmp": 0.20,
                    "channelAmps": {"wrist_y": 0.20},
                    "stationCx": 0.50,
                    "medBh": 0.60,
                    "medHipY": 0.55,
                    "medTorsoAng": 10.0,
                    "medW2s": 0.20,
                    "repPeriodSec": 2.0,
                    "leadOffsetSec": 0.5,
                    "tailOffsetSec": 0.5,
                    "templateWave": [round(1.0 / (32.0 ** 0.5), 4)] * 32,
                }

            with mock.patch.object(pc, "extract_golden_sample", side_effect=_fake_extract):
                gs = pc.extract_all_golden_samples(tmp, model_path="yolo11n-pose.pt", use_cache=False)
            self.assertEqual(seen_paths, [good_mp4.name])
            self.assertEqual(len(gs), 1)
            self.assertEqual(gs[0]["date"], "2026-12-03")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

        # 2. Pass B keeps high blindConfidence (>= 0.85) on a crisp 12-rep set even when logged expected_reps=10
        def _mk_frame(t: float, *, wy: float, elb: float) -> ld.PoseFrame:
            return ld.PoseFrame(
                t=float(t),
                present=True,
                cx=0.52,
                cy=0.50,
                bw=0.30,
                bh=0.62,
                torso_ang=10.0,
                sh_y=0.25,
                hip_y=0.56,
                wrist_y=wy,
                wrist_to_sh_y=wy - 0.25,
                elbow_ang=elb,
                knee_ang=120.0,
                ankle_x=0.52,
                ankle_y=0.84,
                torso_len=0.24,
                hip_ankle_dy=0.28,
            )

        frames_12: list[ld.PoseFrame] = []
        t = 0.0
        while t <= 30.0:
            if 3.0 <= t <= 27.0:
                ph = 0.5 - 0.5 * math.cos(2.0 * math.pi * (t - 3.0) / 2.0)
                frames_12.append(_mk_frame(t, wy=0.45 - 0.22 * ph, elb=95.0 + 70.0 * ph))
            else:
                frames_12.append(_mk_frame(t, wy=0.45, elb=95.0))
            t += 0.2
        blks_12 = ld.detect_lift_blocks_from_pose(frames_12, clip_dur_sec=30.0, multi_block=False, expected_reps=10)
        self.assertEqual(len(blks_12), 1)
        self.assertGreaterEqual(float(blks_12[0]["blindRepCount"]), 11.5)
        self.assertGreaterEqual(float(blks_12[0]["blindConfidence"]), 0.85)

        # 3. Unilateral L/R split detection in both lift_detector and bar_tracker
        uni_frames: list[ld.PoseFrame] = []
        t = 0.0
        while t <= 38.0:
            if 2.0 <= t <= 16.0:
                ph = 0.5 - 0.5 * math.cos(2.0 * math.pi * (t - 2.0) / 2.0)
                uni_frames.append(_mk_frame(t, wy=0.48 - 0.22 * ph, elb=95.0 + 65.0 * ph))
            elif 21.0 <= t <= 31.0:
                ph = 0.5 - 0.5 * math.cos(2.0 * math.pi * (t - 21.0) / 2.0)
                uni_frames.append(_mk_frame(t, wy=0.48 - 0.22 * ph, elb=95.0 + 65.0 * ph))
            else:
                uni_frames.append(_mk_frame(t, wy=0.48, elb=95.0))
            t += 0.2
        blks_uni = ld.detect_lift_blocks_from_pose(
            uni_frames,
            clip_dur_sec=36.0,
            multi_block=False,
            expected_reps=6,
            is_unilateral=True,
        )
        self.assertEqual(len(blks_uni), 1)
        sp_pose = blks_uni[0].get("unilateralSplit")
        self.assertIsInstance(sp_pose, dict)
        self.assertTrue(sp_pose.get("detected"))
        self.assertEqual(sp_pose.get("side1Reps"), 6)
        self.assertEqual(sp_pose.get("side2Reps"), 5)
        self.assertEqual(sp_pose.get("imbalanceReps"), 1)

        # Bar-tracker unilateral split also exposes side1Reps/side2Reps/perSideReps/imbalanceReps
        bt_times = np.arange(0.0, 28.0, 1.0, dtype=np.float64)
        bt_ext = [
            (0, 0.0, "min"), (1, 1.0, "max"), (2, 0.0, "min"), (3, 1.0, "max"),
            (4, 0.0, "min"), (5, 1.0, "max"), (6, 0.0, "min"), (7, 1.0, "max"), (8, 0.0, "min"),
            # 5s foot-switch pause from t=8..13
            (13, 0.0, "min"), (14, 1.0, "max"), (15, 0.0, "min"), (16, 1.0, "max"),
            (17, 0.0, "min"), (18, 1.0, "max"), (19, 0.0, "min"), (20, 1.0, "max"), (21, 0.0, "min"),
        ]
        sp_bt = bt.detect_unilateral_split(bt_ext, bt_times)
        self.assertIsNotNone(sp_bt)
        self.assertEqual(sp_bt["side1Reps"], 4)
        self.assertEqual(sp_bt["side2Reps"], 4)
        self.assertEqual(sp_bt["perSideReps"], 4)
        self.assertEqual(sp_bt["imbalanceReps"], 0)

        # 4. _populate_det_meta forwards blindConfidence
        meta_out: dict[str, object] = {}
        ac.ArmoryCamService._populate_det_meta(
            meta_out,
            {
                "repCount": 10.0,
                "blindRepCount": 12.0,
                "repConfidence": 0.72,
                "blindConfidence": 0.91,
                "detectorMethod": "pose_v2:wrist_y",
            },
            "pose_v2",
        )
        self.assertEqual(meta_out["blindConfidence"], 0.91)
        self.assertEqual(meta_out["repConfidence"], 0.72)

    def test_phase3b_pullup_smith_ohp_situp_and_chest_fly_fixes(self) -> None:
        import math
        from server.armory_cam import nightly_clip_audit as nca
        ld = ac.ld

        def _mk_pu(t: float, *, bh: float, hip_y: float, sh_y: float, wy: float, w2s: float, elb: float, cx: float = 0.77) -> ld.PoseFrame:
            return ld.PoseFrame(
                t=float(t),
                present=True,
                cx=cx,
                cy=0.52,
                bw=0.22,
                bh=bh,
                torso_ang=6.0,
                sh_y=sh_y,
                hip_y=hip_y,
                wrist_y=wy,
                wrist_to_sh_y=w2s,
                elbow_ang=elb,
                knee_ang=162.0,
                ankle_x=cx,
                ankle_y=0.92,
                torso_len=max(0.15, hip_y - sh_y),
                hip_ankle_dy=max(0.15, 0.92 - hip_y),
            )

        # 1. Overhead-hanging Pull-Up (bh=0.81, hip_span=0.20, med_w2s=-0.65) is detected,
        # while a foreground walk (bh=0.84, med_w2s=+0.50, hip_span=0.15) is still rejected
        pu_frames: list[ld.PoseFrame] = []
        walk_frames: list[ld.PoseFrame] = []
        t = 0.0
        while t <= 22.0:
            if 2.0 <= t <= 18.0:
                ph = 0.5 - 0.5 * math.cos(2.0 * math.pi * (t - 2.0) / 2.0)
                pu_frames.append(_mk_pu(
                    t,
                    bh=0.81,
                    hip_y=0.67 - 0.20 * ph,
                    sh_y=0.41 - 0.19 * ph,
                    wy=0.14,
                    w2s=-0.65 - 0.20 * (1.0 - ph),
                    elb=168.0 - 130.0 * ph,
                ))
                walk_frames.append(_mk_pu(
                    t,
                    bh=0.84,
                    hip_y=0.60 - 0.15 * ph,
                    sh_y=0.35 - 0.10 * ph,
                    wy=0.49,
                    w2s=0.50,
                    elb=160.0 - 15.0 * ph,
                    cx=0.45 + 0.03 * ph,
                ))
            else:
                pu_frames.append(_mk_pu(t, bh=0.81, hip_y=0.67, sh_y=0.41, wy=0.14, w2s=-0.85, elb=168.0))
                walk_frames.append(_mk_pu(t, bh=0.84, hip_y=0.60, sh_y=0.35, wy=0.49, w2s=0.50, elb=160.0, cx=0.45))
            t += 0.4
        blks_pu = ld.detect_lift_blocks_from_pose(pu_frames, clip_dur_sec=22.0, multi_block=False)
        self.assertEqual(len(blks_pu), 1)
        self.assertGreaterEqual(float(blks_pu[0]["repCount"]), 7.5)
        blks_walk = ld.detect_lift_blocks_from_pose(walk_frames, clip_dur_sec=22.0, multi_block=False)
        self.assertEqual(blks_walk, [])

        # 2. Leg Machine Sit-Up with a 3.6s mid-set pause keeps all reps in one set
        su_frames: list[ld.PoseFrame] = []
        t = 0.0
        while t <= 31.0:
            if 2.0 <= t <= 12.0:
                ph = 0.5 - 0.5 * math.cos(2.0 * math.pi * (t - 2.0) / 2.0)
                sh_y = 0.24 + 0.15 * ph
                tang = 14.0 + 46.0 * ph
            elif 12.0 < t < 15.6:
                # 3.6s mid-set breather upright before continuing remaining reps
                sh_y = 0.24
                tang = 14.0
            elif 15.6 <= t <= 27.6:
                ph = 0.5 - 0.5 * math.cos(2.0 * math.pi * (t - 15.6) / 2.0)
                sh_y = 0.24 + 0.15 * ph
                tang = 14.0 + 46.0 * ph
            else:
                sh_y = 0.24
                tang = 14.0
            su_frames.append(
                ld.PoseFrame(
                    t=float(t),
                    present=True,
                    cx=0.46,
                    cy=0.55,
                    bw=0.34,
                    bh=0.52,
                    torso_ang=tang,
                    sh_y=sh_y,
                    hip_y=0.56,
                    wrist_y=sh_y + 0.05,
                    wrist_to_sh_y=0.22,
                    elbow_ang=110.0,
                    knee_ang=95.0,
                    ankle_x=0.72,
                    ankle_y=0.78,
                    torso_len=0.25,
                    hip_ankle_dy=0.22,
                )
            )
            t += 0.2
        su_res = ld.detect_situp_pose_from_frames(su_frames, clip_dur_sec=31.0)
        self.assertIsNotNone(su_res)
        self.assertGreaterEqual(int(su_res["repCount"]), 10)
        self.assertLessEqual(float(su_res["startSec"]), 3.0)

        # 3. Chest Fly prefers pose_v2 first and Seated Cable Row overrides weak (<18px) cable_stack flow
        tmp = Path(tempfile.mkdtemp(prefix="armory_phase3b_"))
        try:
            mp = tmp / "dummy.mp4"
            vw = cv2.VideoWriter(str(mp), cv2.VideoWriter_fourcc(*"mp4v"), 5.0, (64, 64))
            for _ in range(10):
                vw.write(np.zeros((64, 64, 3), dtype=np.uint8))
            vw.release()

            pose_good = {
                "startSec": 2.0,
                "endSec": 42.0,
                "durationSec": 40.0,
                "repCount": 15.0,
                "blindRepCount": 15.0,
                "repConfidence": 0.89,
                "blindConfidence": 0.89,
                "detectorMethod": "pose_v2:elbow_ang",
                "posture": "dynamic",
            }
            with (
                mock.patch.object(nca.bt, "detect_bar_lift_bounds", return_value={
                    "startSec": 40.0, "endSec": 50.0, "durationSec": 10.0,
                    "repCount": 4.0, "blindRepCount": 4.0, "strokePx": 11.9, "markerUsed": True,
                }) as bar_mock,
                mock.patch.object(nca.ld, "detect_lift_bounds_in_video", return_value=pose_good),
            ):
                fly_out = nca.audit_single_clip(mp, ex_id="chest-fly-machine", camera="Fly Machine Cam", ex_name="Chest Fly Machine", use_nvdec=False)
                self.assertEqual(bar_mock.call_count, 0)
                self.assertEqual(fly_out["detectorMethod"], "pose_v2:elbow_ang")
                self.assertEqual(fly_out["repsDetected"], 15)

                row_out = nca.audit_single_clip(mp, ex_id="seated-cable-row", camera="Rack Cam", ex_name="Seated Cable Row", use_nvdec=False)
                self.assertEqual(bar_mock.call_count, 1)
                self.assertEqual(row_out["detectorMethod"], "pose_v2:elbow_ang")
                self.assertEqual(row_out["repsDetected"], 15)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_merge_hybrid_audit_result_blends_reps_and_guards_start_and_end(self) -> None:
        from server.armory_cam import nightly_clip_audit as nca

        # 1. Standard blend: averages reps (14.5 + 15.0 -> 15), pulls earlier/tighter start, keeps 11n end
        n_res = {
            "status": "TRIM_LOOSE",
            "clipDurSec": 40.0,
            "suggestStartSec": 6.0,
            "suggestEndSec": 39.0,
            "suggestDurSec": 33.0,
            "leadDeadSec": 6.0,
            "tailDeadSec": 1.0,
            "repsDetected": 14.5,
            "blindReps": 14.5,
            "detector": "pose_v2:elbow_ang",
            "warnings": [],
            "boundaryFlags": [],
            "reason": "Extra idle footage: 6.0s idle before lift",
        }
        m_res = {
            "status": "OK",
            "clipDurSec": 40.0,
            "suggestStartSec": 2.4,
            "suggestEndSec": 38.0,
            "suggestDurSec": 35.6,
            "leadDeadSec": 2.4,
            "tailDeadSec": 2.0,
            "repsDetected": 15,
            "blindReps": 15,
            "detector": "pose_v2:elbow_ang",
            "warnings": [],
            "boundaryFlags": [],
            "reason": "Clean lift window",
        }
        merged = nca.merge_hybrid_audit_result(n_res, m_res, logged_reps=15)
        self.assertEqual(merged["repsDetected"], 15)
        self.assertEqual(merged["blindReps"], 15)
        self.assertEqual(merged["suggestStartSec"], 2.4)
        self.assertEqual(merged["suggestEndSec"], 39.0)  # keeps 11n end
        self.assertEqual(merged["status"], "OK")
        self.assertTrue(merged["hybrid"]["startApplied"])
        self.assertTrue(merged["hybrid"]["repsChanged"])
        self.assertFalse(merged["hybrid"]["guardBlocked"])

        # 2. Chop guard: blocks >4.0s late start jump by 11m and warns on >4s early end drop
        m_chop = {
            **m_res,
            "suggestStartSec": 18.5,
            "suggestEndSec": 26.0,
            "repsDetected": 8,
            "blindReps": 8,
        }
        guarded = nca.merge_hybrid_audit_result(n_res, m_chop, logged_reps=15)
        self.assertEqual(guarded["suggestStartSec"], 6.0)
        self.assertEqual(guarded["suggestEndSec"], 39.0)
        self.assertTrue(guarded["hybrid"]["guardBlocked"])
        self.assertFalse(guarded["hybrid"]["startApplied"])
        self.assertTrue(any("sanity guard blocked" in w for w in guarded["warnings"]))
        self.assertTrue(any("end sanity note" in w for w in guarded["warnings"]))

        # 3. Rescue: 11n missed (BOGUS_NON_LIFT / none) while 11m found valid lift
        n_miss = {
            "status": "BOGUS_NON_LIFT",
            "clipDurSec": 24.0,
            "repsDetected": 0.0,
            "detector": "none",
            "warnings": [],
            "boundaryFlags": [],
        }
        rescued = nca.merge_hybrid_audit_result(n_miss, m_res, logged_reps=15)
        self.assertEqual(rescued["status"], "OK")
        self.assertEqual(rescued["repsDetected"], 15)
        self.assertTrue(rescued["hybrid"]["rescuedByM"])

    def test_run_clip_audit_hybrid_two_pass_and_restores_default_model(self) -> None:
        from server.armory_cam import lift_detector as ld
        from server.armory_cam import nightly_clip_audit as nca

        tmp = Path(tempfile.mkdtemp(prefix="armory_hybrid_"))
        try:
            bdir = tmp / "backup"
            bdir.mkdir(parents=True, exist_ok=True)
            day_dir = tmp / "clips" / "2026-12-10"
            day_dir.mkdir(parents=True, exist_ok=True)
            clip_mp4 = day_dir / "Pull-Up_191957_test.mp4"
            vw = cv2.VideoWriter(str(clip_mp4), cv2.VideoWriter_fourcc(*"mp4v"), 5.0, (64, 64))
            for _ in range(30):
                vw.write(np.zeros((64, 64, 3), dtype=np.uint8))
            vw.release()

            # Create dummy second-pass weights file so resolve_pose_model_path().is_file() is True
            m_weights = tmp / "yolo11m-pose.pt"
            m_weights.write_bytes(b"stub")

            day_ms = int(datetime(2026, 12, 10, 18, 30, 0).timestamp() * 1000)
            backup_doc = {
                "sessions": [{
                    "id": "s1",
                    "name": "Pull",
                    "startMs": day_ms,
                    "exs": [{
                        "exId": "pull-up",
                        "sets": [{"id": "set1", "kind": "n", "done": True, "r": 8, "vids": ["v1"]}],
                    }],
                }],
                "videos": [{
                    "id": "v1",
                    "fileName": clip_mp4.name,
                    "camera": "Smith Cam",
                    "lanUrl": f"/clips/2026-12-10/{clip_mp4.name}",
                }],
            }
            (bdir / "armory-fit-latest.json").write_text(json.dumps(backup_doc), encoding="utf-8")

            seen_models: list[str] = []

            def _fake_audit(vpath, **kwargs):
                cur = ld.resolve_pose_model_path().name
                seen_models.append(cur)
                if "yolo11m" in cur:
                    return {
                        "status": "OK",
                        "clipDurSec": 6.0,
                        "suggestStartSec": 1.0,
                        "suggestEndSec": 5.5,
                        "suggestDurSec": 4.5,
                        "leadDeadSec": 1.0,
                        "tailDeadSec": 0.5,
                        "repsDetected": 8,
                        "blindReps": 8,
                        "detector": "pose_v2:elbow_ang",
                        "warnings": [],
                        "boundaryFlags": [],
                        "reason": "Clean lift window",
                    }
                return {
                    "status": "BOGUS_NON_LIFT",
                    "clipDurSec": 6.0,
                    "repsDetected": 0.0,
                    "detector": "none",
                    "warnings": [],
                    "boundaryFlags": [],
                    "reason": "No lifting reps detected",
                }

            orig_default = ld._RUNTIME_POSE_MODEL_OVERRIDE
            try:
                ld.set_default_pose_model(None)
                with mock.patch.object(nca, "audit_single_clip", side_effect=_fake_audit):
                    rep = nca.run_clip_audit(
                        "2026-12-10",
                        root=tmp,
                        backup_dir=bdir,
                        rebuild_profiles=False,
                        hybrid_model=m_weights,
                    )
            finally:
                ld._RUNTIME_POSE_MODEL_OVERRIDE = orig_default

            self.assertEqual(seen_models, ["yolo11n-pose.pt", "yolo11m-pose.pt"])
            self.assertEqual(ld.resolve_pose_model_path().name, "yolo11n-pose.pt")
            self.assertTrue(rep["hybrid"]["enabled"])
            self.assertEqual(rep["hybrid"]["rescuedByM"], 1)
            self.assertEqual(rep["scorecard"]["ok"], 1)
            self.assertEqual(rep["scorecard"]["bogus"], 0)
            self.assertEqual(rep["sets"][0]["repsDetected"], 8)
            md_txt = (tmp / "audits" / "2026-12-10_clip_audit.md").read_text(encoding="utf-8")
            self.assertIn("Overnight Hybrid (yolo11m-pose.pt)", md_txt)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_find_segments_fills_first_set_gap_from_backup247_raw_and_skips_when_covered(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="ac_raw247_gap_"))
        svc: ac.ArmoryCamService | None = None
        try:
            svc = ac.ArmoryCamService(root_dir=tmp, voice_autostart=False)
            svc.active_session_id = "sess_first_set"
            sess_dir = svc.tapes_root / "sess_first_set" / "rack_cam"
            sess_dir.mkdir(parents=True, exist_ok=True)
            (svc.tapes_root / "sess_first_set" / "session.json").write_text(
                json.dumps({"sessionId": "sess_first_set", "name": "Lower 2"}),
                encoding="utf-8",
            )

            # Set 1 logged at 18:33:30; session tape only starts at 18:33:32 (2s after set logged!)
            base_dt = datetime(2026, 12, 15, 18, 31, 30)
            raw_start_ms = int(base_dt.timestamp() * 1000)
            set_at_ms = raw_start_ms + 120_000  # 18:33:30
            win_s = set_at_ms - 105_000         # 18:31:45
            win_e = set_at_ms + 3_000           # 18:33:33

            late_seg = sess_dir / "seg_20261215_183332.ts"
            late_seg.write_bytes(b"\x47" * 2048)

            raw_dir = svc.backup247_root / "rack_cam"
            raw_dir.mkdir(parents=True, exist_ok=True)
            raw_chunk = raw_dir / "raw_20261215_183130.ts"
            raw_chunk.write_bytes(b"\x47" * 4096)
            os.utime(raw_chunk, (base_dt.timestamp() + 120.0, base_dt.timestamp() + 120.0))

            with mock.patch.object(svc, "_probe_duration_sec_float", return_value=120.0):
                segs = svc.find_segments("Rack Cam", "sess_first_set", win_s, win_e)

            kinds = {s.path.name: s.kind for s in segs}
            self.assertIn("raw_20261215_183130.ts", kinds)
            self.assertEqual(kinds["raw_20261215_183130.ts"], "r")
            self.assertEqual(segs[0].start_ms, raw_start_ms)
            self.assertEqual(segs[0].end_ms, raw_start_ms + 120_000)

            # When session tapes ALREADY cover the full window, raw_20261215_183130.ts must NOT be included
            covered_dir = svc.tapes_root / "sess_covered" / "rack_cam"
            covered_dir.mkdir(parents=True, exist_ok=True)
            (svc.tapes_root / "sess_covered" / "session.json").write_text(
                json.dumps({"sessionId": "sess_covered", "name": "Lower 2"}),
                encoding="utf-8",
            )
            motion_rows = []
            for sec_off in range(0, 120, 3):
                dt_seg = datetime.fromtimestamp((win_s - 3000) / 1000.0 + sec_off)
                fn = f"seg_{dt_seg.strftime('%Y%m%d_%H%M%S')}.ts"
                (covered_dir / fn).write_bytes(b"\x47" * 2048)
                s_seg = int(dt_seg.timestamp() * 1000)
                motion_rows.append(json.dumps({
                    "camera": "Rack Cam",
                    "slug": "rack_cam",
                    "file": fn,
                    "startMs": s_seg,
                    "endMs": s_seg + 3000,
                    "energy": 10.0,
                }))
            (svc.tapes_root / "sess_covered" / "motion.jsonl").write_text("\n".join(motion_rows) + "\n", encoding="utf-8")

            with mock.patch.object(svc, "_probe_duration_sec_float", return_value=120.0) as m_probe:
                cov_segs = svc.find_segments("Rack Cam", "sess_covered", win_s, win_e)

            self.assertGreater(len(cov_segs), 10)
            self.assertNotIn("raw_20261215_183130.ts", [s.path.name for s in cov_segs])
            m_probe.assert_not_called()
        finally:
            if svc is not None:
                svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_resample_to_mono_16k_no_scipy_torch_race_and_cffi_callback_shield(self) -> None:
        import sys
        import types

        # Simulate partially initialized `torch` module (no .Tensor attribute) during startup
        fake_torch = types.ModuleType("torch")
        orig_torch = sys.modules.get("torch")
        sys.modules["torch"] = fake_torch
        try:
            t48 = np.arange(48_000, dtype=np.float64) / 48_000.0
            sig48 = (0.5 * np.sin(2.0 * np.pi * 1000.0 * t48)).astype(np.float32)
            out48 = rv.resample_to_mono_16k(np.column_stack([sig48, sig48]), 48_000)
            self.assertEqual(out48.dtype, np.float32)
            self.assertEqual(out48.shape, (16_000,))

            t44 = np.arange(44_100, dtype=np.float64) / 44_100.0
            sig44 = (0.5 * np.sin(2.0 * np.pi * 1000.0 * t44)).astype(np.float32)
            out44 = rv.resample_to_mono_16k(sig44, 44_100)
            self.assertEqual(out44.dtype, np.float32)
            self.assertEqual(out44.shape, (16_000,))

            # Verify 1 kHz tone fidelity (>35 dB SNR on interior samples)
            t16 = np.arange(16_000, dtype=np.float64) / 16_000.0
            ref16 = 0.5 * np.sin(2.0 * np.pi * 1000.0 * t16)
            for name, out in (("48k", out48), ("44.1k", out44)):
                seg_out = out[200:-200].astype(np.float64)
                seg_ref = ref16[200:-200]
                sig_pow = float(np.mean(seg_ref ** 2))
                err_pow = float(np.mean((seg_out - seg_ref) ** 2))
                snr_db = 10.0 * np.log10(sig_pow / max(err_pow, 1e-12))
                self.assertGreater(snr_db, 35.0, f"{name} SNR too low: {snr_db:.1f} dB")
        finally:
            if orig_torch is None:
                sys.modules.pop("torch", None)
            else:
                sys.modules["torch"] = orig_torch

    def test_borderline_loud_music_oww_skips_duck_while_quiet_and_strong_wakes_proceed(self) -> None:
        duck_calls: list[str] = []
        chimes: list[str] = []
        vcfg = rv.RoomVoiceConfig(wake_word="hey jarvis", wake_engine="openwakeword", wake_threshold=0.46)
        svc = rv.RoomVoiceService(
            config=vcfg,
            allow_hardware_audio=False,
            wake_duck_callbacks={
                "begin": lambda: (duck_calls.append("begin"), {"ducked": True, "dropDb": 6.5, "fromDb": -14.5, "toDb": -21.0})[1],
                "end": lambda: (duck_calls.append("end"), {"restored": True})[1],
                "extend": lambda _s=6.0: duck_calls.append("extend"),
            },
        )
        svc._chime_fn = lambda kind: (chimes.append(kind), True)[1]
        svc.context_readback = True

        # 1. Borderline score (0.49) during loud music (lineInDb=-33.0) -> skips Denon duck & chime
        with mock.patch.object(svc._aec, "status_dict", return_value={"active": True, "erleDb": 15.0, "lineInDb": -33.0}):
            svc._on_oww_wake_detected(0.49, 0.46)
        self.assertEqual(duck_calls, [])
        self.assertEqual(chimes, [])
        self.assertFalse(svc._wake_duck_held)

        # 2. Same borderline score (0.463) in quiet room (lineInDb=-76.0) -> still wakes & ducks normally!
        with mock.patch.object(svc._aec, "status_dict", return_value={"active": False, "erleDb": 0.0, "lineInDb": -76.0}):
            svc._on_oww_wake_detected(0.463, 0.46)
        self.assertEqual(duck_calls, ["begin"])
        self.assertTrue(svc._wake_duck_held)

        # 3. Strong wake (0.66) even over loud music (lineInDb=-33.0) -> wakes & ducks normally!
        duck_calls.clear()
        with mock.patch.object(svc._aec, "status_dict", return_value={"active": True, "erleDb": 15.0, "lineInDb": -33.0}):
            svc._on_oww_wake_detected(0.66, 0.46)
        self.assertEqual(duck_calls, ["begin"])

    def test_auto_clip_recent_enqueues_pending_attach_when_slow(self) -> None:
        from server.armory_cam import backfill_manager as bm

        tmp = Path(tempfile.mkdtemp(prefix="ac_slow_enqueue_"))
        svc: ac.ArmoryCamService | None = None
        try:
            svc = ac.ArmoryCamService(
                root_dir=tmp,
                drive_backup_dir="",
                voice_autostart=False,
                share_publish_enabled=False,
            )
            now_ms = int(time.time() * 1000)
            rack_cfg = svc._find_camera("Rack Cam") or svc.cameras[0]
            svc._encode_smart_scan_clip = lambda cam_cfg, sid, s_ms, e_ms, out_path, *, scan_fps=12.5: (out_path.write_bytes(b"scan"), True)[1]  # type: ignore[method-assign]
            svc._detect_window_for_method = lambda meth, **kw: (now_ms - 30_000, now_ms - 5_000) if meth == "marker_bar" else None  # type: ignore[method-assign]

            t_val = [1000.0]

            def _slow_cut(**kw):
                t_val[0] += 115.0
                return [{
                    "ok": True,
                    "fileName": "Deadlift_slow_test.mp4",
                    "lanUrl": "/clips/2026-12-15/Deadlift_slow_test.mp4",
                    "camera": rack_cfg.name,
                    "startMs": kw["start_ms"],
                    "endMs": kw["end_ms"],
                    "durationSec": 25,
                    "bytes": 12_345_678,
                    "hasAudio": True,
                    "thumb": "data:image/jpeg;base64,abc",
                }]

            svc.cut_clips_multi_dedup = _slow_cut  # type: ignore[method-assign]
            with mock.patch.object(ac.time, "perf_counter", side_effect=lambda: t_val[0]):
                res = svc.auto_clip_recent(
                    session_id="sess_slow_1",
                    ex_name="Deadlift",
                    ex_id="deadlift",
                    set_at_ms=now_ms,
                    set_id="set_slow_1",
                    cameras=[rack_cfg.name],
                    logged_reps=6,
                    track_policy={"primary": "marker_bar", "fallback": "pose_v2"},
                )

            self.assertTrue(res.get("ok"))
            pend = bm.list_pending_phone_attachments(svc.root)
            self.assertEqual(len(pend["attachments"]), 1)
            att = pend["attachments"][0]
            self.assertEqual(att["sessionId"], "sess_slow_1")
            self.assertEqual(att["setId"], "set_slow_1")
            self.assertEqual(att["fileName"], "Deadlift_slow_test.mp4")
        finally:
            if svc is not None:
                svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_long_clip_deflicker_runs_in_background_and_short_clip_runs_inline(self) -> None:
        from unittest import mock

        tmp = Path(tempfile.mkdtemp(prefix="ac_bg_df_"))
        svc: ac.ArmoryCamService | None = None
        try:
            svc = ac.ArmoryCamService(
                root_dir=tmp,
                drive_backup_dir="",
                voice_autostart=False,
                share_publish_enabled=False,
            )
            fake_seg = ac.SegmentInfo(path=tmp / "seg.ts", start_ms=0, end_ms=120_000, energy=1.0, camera="Rack Cam")
            fake_seg.path.write_bytes(b"ts")
            enc_calls: list[dict[str, object]] = []
            bg_calls: list[dict[str, object]] = []
            bg_done = threading.Event()

            def fake_encode(segs, cam_cfg, s_ms, e_ms, out_path, **kw):
                enc_calls.append(dict(kw))
                Path(out_path).parent.mkdir(parents=True, exist_ok=True)
                Path(out_path).write_bytes(b"\x00" * 2048)
                return True

            def fake_bg(out_path, day_str, **kw):
                bg_calls.append(dict(kw))
                bg_done.set()

            with (
                mock.patch.object(svc, "find_segments", return_value=[fake_seg]),
                mock.patch.object(svc, "_encode_segments_mp4", side_effect=fake_encode),
                mock.patch.object(svc, "_postprocess_clip_bg", side_effect=fake_bg),
                mock.patch.object(ac, "extract_video_thumb", return_value=""),
                mock.patch.object(svc, "_probe_duration_sec", return_value=20),
            ):
                # Short 20s clip -> inline deflicker
                svc.cut_clip("sess_1", "Deadlift", 10_000, 30_000, camera_override="Rack Cam", include_audio=False)
                self.assertTrue(bg_done.wait(timeout=2.0))
                self.assertTrue(enc_calls[-1].get("deflicker"))
                self.assertTrue(bg_calls[-1].get("skip_deflicker"))

                # Long 65s clip -> background deflicker
                bg_done.clear()
                svc.cut_clip("sess_1", "Bulgarian", 10_000, 75_000, camera_override="Rack Cam", include_audio=False)
                self.assertTrue(bg_done.wait(timeout=2.0))
                self.assertFalse(enc_calls[-1].get("deflicker"))
                self.assertFalse(bg_calls[-1].get("skip_deflicker"))
        finally:
            if svc is not None:
                svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_auto_clip_recent_60s_enqueues_pending_attach_and_emits_sse(self) -> None:
        from server.armory_cam import backfill_manager as bm
        from unittest import mock

        tmp = Path(tempfile.mkdtemp(prefix="ac_60s_sse_"))
        svc: ac.ArmoryCamService | None = None
        try:
            svc = ac.ArmoryCamService(
                root_dir=tmp,
                drive_backup_dir="",
                voice_autostart=False,
                share_publish_enabled=False,
            )
            now_ms = int(time.time() * 1000)
            rack_cfg = svc._find_camera("Rack Cam") or svc.cameras[0]
            svc._encode_smart_scan_clip = lambda cam_cfg, sid, s_ms, e_ms, out_path, *, scan_fps=12.5: (out_path.write_bytes(b"scan"), True)[1]  # type: ignore[method-assign]
            svc._detect_window_for_method = lambda meth, **kw: (now_ms - 65_000, now_ms - 5_000) if meth == "marker_bar" else None  # type: ignore[method-assign]

            t_val = [2000.0]

            def _slow_cut(**kw):
                t_val[0] += 65.0
                return [{
                    "ok": True,
                    "fileName": "Bulgarian_65s_test.mp4",
                    "lanUrl": "/clips/2026-12-15/Bulgarian_65s_test.mp4",
                    "camera": rack_cfg.name,
                    "startMs": kw["start_ms"],
                    "endMs": kw["end_ms"],
                    "durationSec": 60,
                    "bytes": 12_345_678,
                    "hasAudio": True,
                    "thumb": "data:image/jpeg;base64,abc",
                }]

            svc.cut_clips_multi_dedup = _slow_cut  # type: ignore[method-assign]
            seq_before = svc.voice.seq
            with mock.patch.object(ac.time, "perf_counter", side_effect=lambda: t_val[0]):
                res = svc.auto_clip_recent(
                    session_id="sess_60s_1",
                    ex_name="Smith Machine Bulgarian Split Squat",
                    ex_id="smith-machine-bulgarian-split-squat",
                    set_at_ms=now_ms,
                    set_id="set_60s_1",
                    cameras=[rack_cfg.name],
                    logged_reps=15,
                    track_policy={"primary": "marker_bar", "fallback": "pose_v2"},
                )

            self.assertTrue(res.get("ok"))
            pend = bm.list_pending_phone_attachments(svc.root)
            self.assertEqual(len(pend["attachments"]), 1)
            self.assertEqual(pend["attachments"][0]["setId"], "set_60s_1")
            self.assertGreater(svc.voice.seq, seq_before)
            ev = svc.voice._events[-1]
            self.assertEqual(ev.get("type"), "pending_attach")
            self.assertEqual(ev.get("count"), 1)
        finally:
            if svc is not None:
                svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_wake_duck_not_blocked_by_slow_local_command(self) -> None:
        gate = threading.Event()
        cmd_entered = threading.Event()
        duck_begun = threading.Event()
        svc_v = rv.RoomVoiceService(
            config=rv.RoomVoiceConfig(
                enabled=False,
                wake_word="hey jarvis",
                wake_engine="openwakeword",
                wake_threshold=0.46,
                speaker_readback=False,
            ),
            speak_fn=lambda _txt: True,
            on_fallback_transcript=lambda _txt: False,
            wake_duck_callbacks={
                "begin": lambda: duck_begun.set() or {"ducked": True, "dropDb": 6.5, "fromDb": -14.5, "toDb": -21.0},
                "end": lambda: True,
            },
            allow_hardware_audio=False,
        )

        class _FakeOww:
            ready = True
            def push_samples(self, _pcm, *, now_mono=0.0, threshold_override=None):
                return True, 0.85
            def reset(self):
                return None

        svc_v._oww_spotter = _FakeOww()  # type: ignore[assignment]
        svc_v.start()
        try:
            assert svc_v._local_cmd_pool is not None
            svc_v._local_cmd_pool.submit(lambda: (cmd_entered.set(), gate.wait(timeout=3.0)))
            self.assertTrue(cmd_entered.wait(timeout=1.5))

            pcm = np.full(1280, 0.1, dtype=np.float32)
            svc_v._ingest_pcm16_inner(
                pcm,
                vad_in=None,
                aec_active=False,
                muted=False,
                now_ms=int(time.time() * 1000),
                cur_mono=time.monotonic(),
            )
            self.assertTrue(duck_begun.wait(timeout=1.0), "Wake duck should not wait behind slow local command")
        finally:
            gate.set()
            svc_v.stop()

    def test_tier1_oww_dropped_asr_logs_event(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="ac_asr_drop_log_"))
        log_path = tmp / "logs" / "voice_events.jsonl"
        svc_v = rv.RoomVoiceService(
            config=rv.RoomVoiceConfig(
                enabled=False,
                wake_word="hey jarvis",
                wake_engine="openwakeword",
                wake_threshold=0.46,
                speaker_readback=False,
            ),
            speak_fn=lambda _txt: True,
            on_fallback_transcript=lambda _txt: False,
            root_dir=tmp,
            allow_hardware_audio=False,
        )
        import types

        svc_v._parakeet = types.SimpleNamespace(ready=True, recognize=lambda _a: "Hey Johnny, how are you?")  # type: ignore[assignment]
        svc_v._fast_model = object()
        svc_v._model = object()
        svc_v._vocal = types.SimpleNamespace(ready=False)  # type: ignore[assignment]
        svc_v._transcribe_conf = lambda _a, **kw: ("Hey Jarvis, pull you.", -0.35) if kw.get("model_override") is not None else ("Hey Jarvis, close your.", -0.621)  # type: ignore[method-assign]

        svc_v.start()
        try:
            pcm = np.full(16000, 0.05, dtype=np.float32)
            svc_v._enqueue_utterance((pcm, True, False, 0.0, {"owwScore": 0.498, "aecActive": True}))
            deadline = time.monotonic() + 3.0
            rows = []
            while time.monotonic() < deadline:
                if log_path.is_file():
                    rows = [json.loads(ln) for ln in log_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
                    if any(r.get("asrDropped") for r in rows):
                        break
                time.sleep(0.05)
            dropped = [r for r in rows if r.get("asrDropped")]
            self.assertEqual(len(dropped), 1)
            self.assertEqual(dropped[0]["tier"], "tier1_oww")
            self.assertFalse(dropped[0]["emitted"])
            self.assertAlmostEqual(dropped[0]["owwScore"], 0.498, places=3)
            self.assertEqual(dropped[0]["reason"], "silence_guarded")
        finally:
            svc_v.stop()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_audit_never_labels_above_threshold_as_oww_below_threshold(self) -> None:
        import nightly_voice_audit as nva

        ts = 1797382825000
        summary_triggered = {
            "scorecard": {"totalCommands": 1, "landed": 0, "falseEmits": 0},
            "baselineSweep": {"wake_threshold": 0.46},
            "commands": [
                {
                    "ts_ms": ts,
                    "clock": "20:00:25",
                    "transcript": "Hey Jarvis, close the gym.",
                    "status": "MISSED",
                    "mic_db": -28.1,
                    "snr_db": 4.4,
                    "oww_peak": 0.992,
                }
            ],
            "anomalies": {},
            "tuning": {},
        }
        aa1 = nva.diagnose_audit_after_action(summary=summary_triggered, live_events=[])
        self.assertEqual(aa1["missAnalyses"][0]["category"], "oww_triggered_not_emitted")
        self.assertNotIn("below live wake threshold", aa1["missAnalyses"][0]["rootCause"])

        events_asr_drop = [
            {
                "kind": "utterance",
                "tier": "tier1_oww",
                "tsMs": ts + 1500,
                "utteranceTsMs": ts + 1500,
                "emitted": False,
                "asrDropped": True,
                "reason": "silence_guarded",
                "transcript": "Hey Jarvis, close your.",
                "owwScore": 0.70,
            }
        ]
        aa2 = nva.diagnose_audit_after_action(summary=summary_triggered, live_events=events_asr_drop)
        self.assertEqual(aa2["missAnalyses"][0]["category"], "oww_woke_asr_dropped")
        self.assertIn("silence_guarded", aa2["missAnalyses"][0]["rootCause"])

    def test_lift_detector_rejects_mirror_ghost_isometric_span(self) -> None:
        from server.armory_cam import lift_detector as ld

        def _mk(t: float, *, cx: float, bh: float, elb: float = 110.0, w2s: float = 0.20) -> ld.PoseFrame:
            return ld.PoseFrame(
                t=float(t), present=True, cx=cx, cy=0.50, bw=bh * 0.45, bh=bh, torso_ang=8.0,
                sh_y=0.28, hip_y=0.55, wrist_y=0.40, wrist_to_sh_y=w2s, elbow_ang=elb,
                knee_ang=170.0, ankle_x=cx, ankle_y=0.85, torso_len=0.27, hip_ankle_dy=0.30,
            )

        frames: list[ld.PoseFrame] = []
        t = 0.0
        while t <= 92.0:
            if t <= 53.0:
                # Tiny distant/mirror reflection (bh=0.10) standing still for 53s
                frames.append(_mk(t, cx=0.61, bh=0.10))
            elif t < 62.0:
                # Walking over to station
                frames.append(_mk(t, cx=0.45 + 0.02 * (t - 53.0), bh=0.45, w2s=0.60, elb=160.0))
            elif t <= 87.0:
                # Actual foreground standing calf raise / isometric stance (bh=0.63) for 25s
                frames.append(_mk(t, cx=0.54, bh=0.63))
            else:
                frames.append(_mk(t, cx=0.35, bh=0.45, w2s=0.60, elb=160.0))
            t += 0.4

        blk = ld.detect_lift_blocks_from_pose(frames, clip_dur_sec=92.0, multi_block=False)
        self.assertEqual(len(blk), 1)
        self.assertGreaterEqual(blk[0]["startSec"], 60.0, f"Picked mirror ghost instead of foreground lift: {blk[0]}")
        self.assertLessEqual(blk[0]["endSec"], 89.0)

    def test_pick_grooved_rep_start_and_suggest_rep_windows_grooved(self) -> None:
        import cv2
        import numpy as np

        # 1) Direct unilateral 30-rep test with a 5.1s foot-switch outlier at Rep 15 (index 14)
        uni_reps: list[dict[str, object]] = []
        cur = 2.0
        for idx in range(30):
            dur = 5.1 if idx == 14 else 1.8
            amp = 8.0 if idx == 14 else 22.0
            uni_reps.append({
                "num": idx + 1,
                "startSec": round(cur, 2),
                "midSec": round(cur + dur * 0.5, 2),
                "endSec": round(cur + dur, 2),
                "durSec": dur,
                "amp": amp,
                "halfRatio": 0.5,
            })
            cur += dur

        i1 = ac.ArmoryCamService._pick_grooved_rep_start(uni_reps, 1, is_unilateral=True)
        i2 = ac.ArmoryCamService._pick_grooved_rep_start(uni_reps, 2, is_unilateral=True)
        i3 = ac.ArmoryCamService._pick_grooved_rep_start(uni_reps, 3, is_unilateral=True)
        self.assertEqual(i2, i3)
        self.assertEqual(i1, i3 + 1)
        self.assertNotEqual(i1, 14)
        self.assertTrue(all(j != 14 for j in range(i3, i3 + 3)))
        self.assertLess(i3 + 2, 14)

        # 2) Bilateral 10-rep set with slow irregular reps at indices 4 and 5
        bi_reps: list[dict[str, object]] = []
        cur = 1.0
        for idx in range(10):
            dur = 4.2 if idx in (4, 5) else 1.8
            bi_reps.append({
                "num": idx + 1,
                "startSec": round(cur, 2),
                "midSec": round(cur + dur * 0.5, 2),
                "endSec": round(cur + dur, 2),
                "durSec": dur,
                "amp": 20.0,
                "halfRatio": 0.5,
            })
            cur += dur
        bi_i1 = ac.ArmoryCamService._pick_grooved_rep_start(bi_reps, 1, is_unilateral=False)
        bi_i2 = ac.ArmoryCamService._pick_grooved_rep_start(bi_reps, 2, is_unilateral=False)
        bi_i3 = ac.ArmoryCamService._pick_grooved_rep_start(bi_reps, 3, is_unilateral=False)
        self.assertEqual(bi_i2, bi_i3)
        self.assertEqual(bi_i1, bi_i3 + 1)
        self.assertNotIn(bi_i1, (4, 5))
        self.assertTrue(all(j not in (4, 5) for j in range(bi_i3, bi_i3 + 3)))

        # 3) HTTP suggest_rep_windows: BSS skips foot switch & center_fallback scales to repCount=1 (3.5s)
        tmp = Path(tempfile.mkdtemp(prefix="armory_grooved_"))
        svc: ac.ArmoryCamService | None = None
        try:
            svc = ac.ArmoryCamService(
                root_dir=tmp,
                drive_backup_dir="",
                voice_autostart=False,
                share_publish_enabled=False,
            )
            cdir = svc.clips_root / "2026-12-15"
            cdir.mkdir(parents=True, exist_ok=True)
            clip_bss = cdir / "Smith_Machine_Bulgarian_Split_Squat_191847_02731d.mp4"
            clip_est = cdir / "Mystery_Lift_194306_9be740.mp4"
            for clip_p in (clip_bss, clip_est):
                vw = cv2.VideoWriter(str(clip_p), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (160, 200))
                frame = np.zeros((200, 160, 3), dtype=np.uint8)
                for _ in range(600):
                    vw.write(frame)
                vw.release()

            # Build 61 extrema (30 reps) on 60s timeline where Rep 15 (idx 28..30) spans 26.0..31.1s
            times = np.linspace(0.0, 60.0, 601)
            ext: list[tuple[int, float, str]] = []
            t_cur = 2.0
            for r in range(30):
                d = 5.1 if r == 14 else 1.7
                ext.append((int(round(t_cur * 10)), -10.0, "min"))
                ext.append((int(round((t_cur + d * 0.5) * 10)), 10.0 if r != 14 else 2.0, "max"))
                t_cur += d
            ext.append((int(round(t_cur * 10)), -10.0, "min"))

            app = ac.create_app(svc)
            client = app.test_client()
            with mock.patch.object(ac.bt, "extract_equipment_track", return_value={"extrema": ext, "times": times}):
                r_bss = client.post("/api/clips/suggest_rep_windows", json={
                    "repCount": 1,
                    "items": [{
                        "key": "k-bss",
                        "exId": "smith-machine-bulgarian-split-squat",
                        "exName": "Smith Machine Bulgarian Split Squat",
                        "loggedReps": 15,
                        "camera": "Smith Cam",
                        "lanUrl": "/clips/2026-12-15/Smith_Machine_Bulgarian_Split_Squat_191847_02731d.mp4",
                    }],
                })
            self.assertEqual(r_bss.status_code, 200, r_bss.data)
            sug_bss = r_bss.get_json()["items"][0]["suggested"]
            self.assertNotEqual(sug_bss["startIdx"], 14)

            with mock.patch.object(ac.bt, "extract_equipment_track", return_value=None), \
                 mock.patch.object(ac.ld, "_detect_rep_cycles", return_value=None):
                r_est = client.post("/api/clips/suggest_rep_windows", json={
                    "repCount": 1,
                    "items": [{
                        "key": "k-est",
                        "exName": "Mystery Lift",
                        "camera": "Fly Machine Cam",
                        "lanUrl": "/clips/2026-12-15/Mystery_Lift_194306_9be740.mp4",
                    }],
                })
            self.assertEqual(r_est.status_code, 200, r_est.data)
            sug_est = r_est.get_json()["items"][0]["suggested"]
            self.assertEqual(sug_est["durSec"], 3.5)
        finally:
            if svc is not None:
                svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_auto_clip_recent_routes_standing_calf_raise_to_marker_bar_first(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="ac_calf_route_"))
        svc: ac.ArmoryCamService | None = None
        try:
            svc = ac.ArmoryCamService(
                root_dir=tmp,
                drive_backup_dir="",
                voice_autostart=False,
                share_publish_enabled=False,
            )
            now_ms = int(time.time() * 1000)
            smith_cam = next((c for c in svc.cameras if "smith" in c.name.lower()), None)
            if smith_cam is None:
                svc.cameras[0].name = "Smith Cam"
                smith_cam = svc.cameras[0]

            methods_tried: list[str] = []
            encode_fps: list[float] = []

            def fake_encode(cam_cfg, sid, s_ms, e_ms, out_path, *, scan_fps=12.5):
                encode_fps.append(float(scan_fps))
                out_path.write_bytes(b"fake_mp4")
                return True

            def fake_detect(method, **kw):
                methods_tried.append(method)
                if method == "marker_bar":
                    return (now_ms - 35_000, now_ms - 5_000)
                return None

            svc._encode_smart_scan_clip = fake_encode  # type: ignore[method-assign]
            svc._detect_window_for_method = fake_detect  # type: ignore[method-assign]
            svc.cut_clips_multi_dedup = lambda **kw: [{  # type: ignore[method-assign]
                "fileName": "Standing_Calf_Raise_test.mp4",
                "camera": smith_cam.name,
                "lanUrl": "/clips/2026-12-16/Standing_Calf_Raise_test.mp4",
                "startMs": kw["start_ms"],
                "endMs": kw["end_ms"],
                "durationSec": (kw["end_ms"] - kw["start_ms"]) / 1000.0,
            }]

            res = svc.auto_clip_recent(
                session_id="sess_calf",
                ex_id="standing-calf-raise",
                ex_name="Standing Calf Raise",
                set_at_ms=now_ms,
                set_id="calf1",
                cameras=[smith_cam.name],
                equip="smith",
                track_policy={"primary": "pose_v2", "fallback": "none", "audit": True},
            )
            self.assertTrue(res.get("autoClip"), res)
            self.assertEqual(methods_tried, ["marker_bar"])
            self.assertEqual(encode_fps, [24.0])
        finally:
            if svc is not None:
                svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_wallboard_stage_js_broad_pr_repeated_wake_cancel_and_show_preemption(self) -> None:
        # 1. WALLBOARD_STAGE_OVERLAY_SNIPPET JS must run cleanly in Node (no undefined q) and connect SSE + handle events
        node_bin = shutil.which("node")
        self.assertTrue(node_bin, "Node.js is required to runtime-verify WALLBOARD_STAGE_OVERLAY_SNIPPET")
        m_script = re.search(r"<script>([\s\S]*?)</script>", ac.WALLBOARD_STAGE_OVERLAY_SNIPPET)
        self.assertIsNotNone(m_script)
        stage_js = m_script.group(1)
        harness = r"""
const vm = require('vm');
const stageJs = process.argv[1];
const eventsOpened = [];
const fetches = [];
const boxEl = { style: { display: 'none' } };
const compEl = { style: { display: 'none' } };
const crestEl = { style: { display: 'none' } };
const eyeEl = { textContent: '' };
const headEl = { textContent: '', style: { opacity: '0', transform: '' } };
const footEl = { textContent: '', style: { opacity: '0' } };
const ringEl = { style: { borderColor: '', boxShadow: '', transform: '' } };
const vidEl = {
  muted: true, volume: 0, playbackRate: 1.0, currentTime: 0, paused: true, ended: false,
  style: { display: 'none' },
  _attrs: {},
  set src(v) { this._attrs.src = v; },
  getAttribute(k) { return this._attrs[k] || null; },
  removeAttribute(k) { delete this._attrs[k]; },
  pause() { this.paused = true; },
  play() { this.paused = false; return Promise.resolve(); },
  load() {},
};
const flashEl = { style: { opacity: '0', display: 'none' } };
let esInstance = null;
const ctx = {
  window: {},
  location: { search: '' },
  URLSearchParams,
  document: {
    getElementById(id) {
      if (id === 'armoryShowStage') return boxEl;
      if (id === 'armoryStageVid') return vidEl;
      if (id === 'armoryCompCanvas') return compEl;
      if (id === 'armoryStandbyCrest') return crestEl;
      if (id === 'armoryCompEye') return eyeEl;
      if (id === 'armoryCompHead') return headEl;
      if (id === 'armoryCompFoot') return footEl;
      if (id === 'armoryCompRing') return ringEl;
      if (id === 'armoryStageFlash') return flashEl;
      return null;
    }
  },
  EventSource: function(url) {
    eventsOpened.push(url);
    esInstance = this;
  },
  fetch: function(url) {
    fetches.push(url);
    return Promise.resolve({ json: () => Promise.resolve({ nowMs: Date.now() }) });
  },
  setTimeout: function(fn, ms) { return 1; },
  clearTimeout: function() {},
  setInterval: function() { return 1; },
  clearInterval: function() {},
  requestAnimationFrame: function() { return 1; },
  cancelAnimationFrame: function() {},
  Number, String, Array, Date, Math, JSON, encodeURIComponent,
};
ctx.window = ctx;
vm.runInNewContext(stageJs, ctx);
if (!esInstance || eventsOpened.length !== 1 || eventsOpened[0] !== '/api/shows/events?role=wallboard') {
  throw new Error('Expected wallboard SSE connection, got: ' + JSON.stringify(eventsOpened));
}
esInstance.onmessage({ data: JSON.stringify({
  type: 'stage_arm', runId: 42, showId: 'jenna_walkin',
  videoUrl: '/api/shows/jenna_walkin/show.mp4',
  companion: { eyebrow: 'HEADLINING', headline: 'JENNA', footer: 'THE ARMORY', dropAtSec: 13.67, companionUrl: '/api/shows/jenna_walkin/companion.mp4' },
  flashEvents: [{ atSec: 1.0, durSec: 0.2, offSec: 0.2, count: 1 }]
}) });
if (boxEl.style.display !== 'block' || crestEl.style.display !== 'flex' || vidEl.getAttribute('src') !== '/api/shows/jenna_walkin/companion.mp4') {
  throw new Error('stage_arm did not show crest standby or buffer companion loop (must NOT chase main show.mp4)');
}
if (headEl.textContent !== 'JENNA' || eyeEl.textContent !== 'HEADLINING') {
  throw new Error('stage_arm did not apply companion typography');
}
esInstance.onmessage({ data: JSON.stringify({ type: 'stage_play', runId: 42, startAtMs: Date.now(), totalDurationSec: 37 }) });
if (crestEl.style.display !== 'none' || compEl.style.display !== 'block' || vidEl.paused) {
  throw new Error('stage_play did not reveal companion canvas and start ambient loop');
}
esInstance.onmessage({ data: JSON.stringify({ type: 'stage_stop', runId: 42 }) });
if (boxEl.style.display !== 'none' || compEl.style.display !== 'none') {
  throw new Error('stage_stop did not hide box/companion');
}
console.log('OK');
"""
        proc = subprocess.run(
            [node_bin, "-e", harness, stage_js],
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(proc.returncode, 0, msg=f"Node stderr: {proc.stderr}\nstdout: {proc.stdout}")
        self.assertIn("OK", proc.stdout)

        # 2. Broad PR triggers (negations excluded), repeated-wake cancel, and show preemption
        tmp = Path(tempfile.mkdtemp(prefix="armory_preempt_"))
        svc = None
        try:
            sd_dir = sd.ShowDirector(root_dir=tmp, allow_network=False)
            for phrase in (
                "Hey Jarvis, I just did a PR. Hey Jarvis, Non-Time.",
                "Hey Jarvis, PR",
                "Hey Jarvis, PR time",
                "Hey Jarvis, that's a PR",
                "Hey Jarvis, made a PR",
                "Hey Jarvis, personal record baby",
            ):
                m = sd_dir.match_voice_command(phrase, wake_word="hey jarvis", workout_active=False)
                self.assertEqual(m, {"action": "fire", "showId": "pr", "showName": "PR"}, msg=phrase)

            for neg in (
                "Hey Jarvis, not a PR",
                "Hey Jarvis, didn't PR",
                "Hey Jarvis, almost a PR",
                "Hey Jarvis, no PR",
            ):
                self.assertIsNone(sd_dir.match_voice_command(neg, wake_word="hey jarvis", workout_active=False), msg=neg)

            # Repeated wake/filler around cancel/stop
            self.assertEqual(
                sd_dir.match_voice_command("Hey Jarvis, go Jarvis, cancel", wake_word="hey jarvis", workout_active=False),
                {"action": "stop"},
            )
            sd_dir._active_state["active"] = True
            self.assertEqual(
                sd_dir.match_voice_command("Hey Jarvis, go Jarvis, cancel", wake_word="hey jarvis", workout_active=True),
                {"action": "stop"},
            )
            self.assertEqual(
                sd_dir.match_voice_command("Hey Jarvis, Hey Jarvis, stop", wake_word="hey jarvis", workout_active=True),
                {"action": "stop"},
            )
            sd_dir._active_state["active"] = False
            self.assertIsNone(
                sd_dir.match_voice_command("Armory, cancel", wake_word="armory", workout_active=True)
            )

            # Preempting a 3-screen video show with an audio-only show broadcasts stage_stop
            stage_evts: list[tuple[str, dict[str, Any]]] = []
            sd_dir._broadcast_stage_event = lambda evt_type, **kw: stage_evts.append((evt_type, kw))  # type: ignore[method-assign]
            sd_dir._active_state["active"] = True
            sd_dir._active_run_id = 77
            with mock.patch.object(sd_dir, "_run_show_sequence", return_value={"ok": True}):
                res_p = sd_dir.fire_show("matt_walkin", async_run=False, source="voice", caller="test")
            self.assertTrue(res_p.get("ok"))
            self.assertTrue(any(et == "stage_stop" and kw.get("runId") == 77 for et, kw in stage_evts), stage_evts)

            # End-to-end ArmoryCamService local voice preemption vs suppression during active show
            svc = ac.ArmoryCamService(root_dir=tmp / "svc")
            svc.voice._allow_hardware_audio = False
            svc.voice.cfg.wake_word = "hey jarvis"
            svc.voice.cfg.wake_engine = "openwakeword"
            svc.voice.cfg.listen_mode = "always"
            svc.voice._speak_fn = lambda txt: True
            svc.voice._stop_event.clear()
            svc.shows._active_state["active"] = True
            with mock.patch.object(svc.shows, "fire_show", return_value={"ok": True, "showId": "matt_walkin", "showName": "Matt Walk-In"}) as m_fire, \
                 mock.patch.object(svc.displays, "execute", return_value={"ok": True}) as m_disp, \
                 mock.patch.object(svc.shows, "_fire_lights_state", return_value={"ok": True}) as m_lt:
                ev_show = svc.voice._emit_transcript("Hey Jarvis, Matt's here", latency_ms=100, from_oww=True)
                self.assertTrue(ev_show.get("emitted"))
                self.assertTrue(ev_show.get("localHandled"))
                m_fire.assert_called_once_with("matt_walkin", async_run=True, source="voice", caller="Hey Jarvis, Matt's here")

                # Non-show commands remain suppressed with zero side effects while show is active
                ev_gym = svc.voice._emit_transcript("Hey Jarvis, open the gym", latency_ms=100, from_oww=True)
                self.assertFalse(ev_gym.get("emitted"))
                self.assertTrue(ev_gym.get("suppressedDuringShow"))
                ev_lt = svc.voice._emit_transcript("Hey Jarvis, turn off lights", latency_ms=100, from_oww=True)
                self.assertFalse(ev_lt.get("emitted"))
                self.assertTrue(ev_lt.get("suppressedDuringShow"))
                ev_set = svc.voice._emit_transcript("Hey Jarvis, 185 for 8", latency_ms=100, from_oww=True)
                self.assertFalse(ev_set.get("emitted"))
                self.assertTrue(ev_set.get("suppressedDuringShow"))
                m_disp.assert_not_called()
                m_lt.assert_not_called()

                # Repeated-wake cancel stops active show
                with mock.patch.object(svc.shows, "stop_active_show", return_value={"ok": True, "stopped": True}) as m_stop:
                    ev_stop = svc.voice._emit_transcript("Hey Jarvis, go Jarvis, cancel", latency_ms=100, from_rescue=True, rescue_score=0.99)
                    self.assertTrue(ev_stop.get("emitted"))
                    self.assertTrue(ev_stop.get("localHandled"))
                    m_stop.assert_called_once_with(restore_wallboard=True)
        finally:
            if svc is not None:
                svc.stop_background()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_sphere_arm_fire_led_cues_companion_and_flow_inbox_baker(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_sphere_"))
        ffmpeg_bin = r"C:\Users\davef\Tools\ffmpeg\bin\ffmpeg.exe"
        has_ff = Path(ffmpeg_bin).is_file()
        try:
            # 1. SmartFxConfig RGB/WS URLs + extended cue normalization
            fx = sd.SmartFxConfig(theater_host="fx.local", lights_off_url="http://127.0.0.1:8787/off", lights_on_url="http://127.0.0.1:8787/on")
            self.assertEqual(fx.resolve_theater_rgb_url(255, 198, 75), "http://fx.local/api/rgb?r=255&g=198&b=75")
            self.assertEqual(fx.resolve_theater_rgb_url(300, -5, 42), "http://fx.local/api/rgb?r=255&g=0&b=42")
            self.assertEqual(fx.resolve_theater_ws_url(3, 255, 190, 65), "http://fx.local/api/ws?mode=3&r=255&g=190&b=65")
            self.assertEqual(fx.resolve_theater_ws_url(0, 100, 100, 100), "http://fx.local/api/ws?mode=0")

            norm = sd._normalize_fx_cues([
                {"id": "c1", "target": "intro", "atSec": 1.0, "type": "rgb", "r": 255, "g": 200, "b": 70},
                {"id": "c2", "target": "video", "atSec": 0.0, "type": "ws", "wsMode": 5, "r": 210, "g": 40, "b": 190},
                {"id": "c3", "target": "video", "atSec": 2.0, "type": "scene", "scene": "jenna", "durationSec": 12.0, "fogSec": 2.5},
            ])
            self.assertEqual([c["type"] for c in norm], ["rgb", "ws", "scene"])
            self.assertEqual((norm[0]["r"], norm[0]["g"], norm[0]["b"]), (255, 200, 70))
            self.assertEqual(norm[1]["wsMode"], 5)
            self.assertEqual(norm[2]["scene"], "jenna")
            self.assertEqual(norm[2]["fogSec"], 2.5)

            # 2. Verify default Jenna Sphere show spec & ARM -> ACK -> FIRE handoff + keepLightsOff
            hits: list[str] = []

            def fake_get(url: str, timeout: float) -> tuple[int, bytes]:
                hits.append(url)
                return 200, b"ok"

            d = sd.ShowDirector(
                root_dir=tmp / "director",
                ffmpeg_bin=ffmpeg_bin if has_ff else "",
                allow_network=False,
                http_get=fake_get,
                sleep_fn=lambda _s: None,
            )
            jenna = d.get_show("jenna_walkin")
            self.assertIsNotNone(jenna)
            assert jenna is not None
            self.assertTrue(jenna.keep_lights_off)
            self.assertAlmostEqual(jenna.dj_drop_sec, 13.67, places=2)
            self.assertEqual(jenna.companion_headline, "JENNA")
            self.assertTrue(any(c["type"] == "rgb" for c in jenna.fx_cues))
            self.assertTrue(any(c["type"] == "ws" for c in jenna.fx_cues))

            # Seed fake show.mp4 + meta for ARM/FIRE test
            fake_mp4 = d.show_mp4_path("jenna_walkin")
            fake_mp4.write_bytes(b"\x00" * 4096)
            d.show_meta_path("jenna_walkin").write_text(json.dumps({
                "ok": True,
                "showId": "jenna_walkin",
                "introDurationSec": 13.67,
                "totalDurationSec": 37.0,
                "hasSourceVideo": True,
            }), encoding="utf-8")
            d.update_fx_hooks({
                "theaterHost": "fx.local",
                "lightsOffUrl": "http://127.0.0.1:8787/off",
                "lightsOnUrl": "http://127.0.0.1:8787/on",
            })

            events: list[dict] = []
            sub_q = d.subscribe_events(role="wallboard")
            try:
                arm_res = d.arm_show("jenna_walkin")
                self.assertTrue(arm_res.get("ok"))
                self.assertTrue(arm_res.get("armed"))
                rid = int(arm_res["runId"])
                d.record_stage_ack(role="wallboard", run_id=rid, state="armed_ready")
                self.assertTrue(d.armed_status_dict()["ready"])

                # Disarm clears cleanly
                dis_res = d.disarm_show(restore_wallboard=False)
                self.assertTrue(dis_res.get("disarmed"))
                self.assertFalse(d.armed_status_dict()["armed"])

                # Re-arm and FIRE with armed handoff (must NOT emit stage_stop before stage_play!)
                while not sub_q.empty():
                    sub_q.get_nowait()
                arm2 = d.arm_show("jenna_walkin")
                rid2 = int(arm2["runId"])
                d.record_stage_ack(role="wallboard", run_id=rid2, state="armed_ready")
                hits.clear()
                fire_res = d.fire_show("jenna_walkin", async_run=False)
                self.assertTrue(fire_res.get("ok"))
                self.assertTrue(fire_res.get("armedHandoff"))
                while not sub_q.empty():
                    events.append(sub_q.get_nowait())
                types = [e.get("type") for e in events]
                self.assertIn("stage_arm", types)
                self.assertIn("stage_play", types)
                self.assertLess(types.index("stage_play"), types.index("stage_stop"))
                play_ev = next(e for e in events if e.get("type") == "stage_play")
                self.assertEqual(play_ev["companion"]["headline"], "JENNA")
                # Must fire lights_off, RGB, WS, and final cleanup stop/lights_on
                self.assertTrue(any("api/rgb" in u for u in hits))
                self.assertTrue(any("api/ws" in u for u in hits))
                self.assertTrue(any("api/stop" in u for u in hits))
                # keepLightsOff: lights_on MUST only happen once at final safety cleanup (NOT before mid-show)
                lights_on_cues = [e for e in events if e.get("type") == "cue" and e.get("tag") == "lights_on"]
                self.assertEqual(len(lights_on_cues), 1)
                self.assertIn("SAFETY", str(lights_on_cues[0].get("label") or ""))
            finally:
                d.unsubscribe_events(sub_q, role="wallboard")

            # 3. Flow Inbox scanner, take lock, and 1-click FFmpeg Sphere bake (when ffmpeg available)
            if has_ff:
                idir = d.inbox_dir_for("jenna_walkin")
                for nm, col in (("act1_tunnel.mp4", "0x180a22"), ("act2_build.mp4", "0x3c1248"), ("act3_drop.mp4", "0x664410"), ("companion.mp4", "0x12081c")):
                    subprocess.run([
                        ffmpeg_bin, "-y", "-f", "lavfi", "-i", f"color=c={col}:s=640x360:d=1.2:r=30",
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(idir / nm),
                    ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                subprocess.run([
                    ffmpeg_bin, "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=6.5",
                    "-ar", "48000", "-ac", "2", str(idir / "music.wav"),
                ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                t_dir = idir / "takes"
                t_dir.mkdir(exist_ok=True)
                shutil.copy2(idir / "music.wav", t_dir / "take1_test.wav")
                lock_r = d.lock_voice_take("jenna_walkin", "take1_test.wav")
                self.assertTrue(lock_r.get("ok"))
                self.assertEqual(lock_r.get("lockedFile"), "jenna_walkin_locked_intro.wav")

                scan = d.scan_show_inbox("jenna_walkin")
                self.assertTrue(scan.get("ok"))
                self.assertEqual(len(scan["clips"]), 3)
                self.assertIsNotNone(scan["companion"])
                self.assertEqual(len(scan["music"]), 1)

                bake = d.bake_show_from_inbox("jenna_walkin", preset="sphere_gold", drop_sec=2.5, total_sec=6.0)
                self.assertTrue(bake.get("ok"), bake)
                self.assertTrue(bake.get("companionReady"))
                self.assertTrue(d.companion_mp4_path("jenna_walkin").is_file())
                if bake.get("truePeakDbfs") is not None:
                    self.assertLessEqual(float(bake["truePeakDbfs"]), -0.9)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_ai_sphere_clip_generator_and_mismatched_timebase_bake(self) -> None:
        import base64
        import generate_show_clips as gsc

        tmp = Path(tempfile.mkdtemp(prefix="armory_clipgen_"))
        ffmpeg_bin = r"C:\Users\davef\Tools\ffmpeg\bin\ffmpeg.exe"
        has_ff = Path(ffmpeg_bin).is_file()
        try:
            # 1. Plan generation & secret sanitization
            jenna_plan = gsc.build_clip_plan("jenna_walkin", preset="sphere_gold")
            self.assertEqual([p.role for p in jenna_plan], ["act1", "act2", "act3", "companion"])
            self.assertEqual([p.duration_sec for p in jenna_plan], [9, 7, 15, 15])
            self.assertEqual(jenna_plan[2].extend_sec, 9)
            self.assertIn("champagne gold", jenna_plan[0].prompt)

            pink_plan = gsc.build_clip_plan("avenleigh_walkin", preset="pink_vip")
            self.assertIn("rose gold", pink_plan[0].prompt)
            self.assertEqual(
                gsc.sanitize_secret_text("https://example.com/v1?key=SECRET123&foo=bar"),
                "https://example.com/v1?key=***&foo=bar",
            )
            self.assertEqual(
                gsc._extract_error_message({"raw": [{"error": {"code": 400, "message": "API key not valid."}}]}),
                "API key not valid.",
            )
            self.assertFalse(gsc._should_fallback_from_4k("HTTP 400: API key not valid (API_KEY_INVALID, INVALID_ARGUMENT)"))
            self.assertFalse(gsc._should_fallback_from_4k("HTTP 403: PERMISSION_DENIED"))
            self.assertTrue(gsc._should_fallback_from_4k("HTTP 400: 4k resolution not supported"))

            # Build real tiny MP4 fixtures (different fps/timebases!) when ffmpeg is available, else valid ftyp stub
            def _make_mp4(name: str, dur: float, fps: int, col: str) -> bytes:
                if has_ff:
                    out_p = tmp / name
                    subprocess.run([
                        ffmpeg_bin, "-y", "-f", "lavfi", "-i", f"color=c={col}:s=320x180:d={dur}:r={fps}",
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                        "-video_track_timescale", str(fps * 1000),
                        str(out_p),
                    ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return out_p.read_bytes()
                return b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2" + (b"\x00" * 1024)

            mp4_24 = _make_mp4("fix24.mp4", 1.5, 24, "0x180a22")
            mp4_30 = _make_mp4("fix30.mp4", 1.5, 30, "0x3c1248")
            mp4_60 = _make_mp4("fix60.mp4", 2.0, 60, "0x664410")
            mp4_ext = _make_mp4("fixext.mp4", 5.0, 24, "0x885511")

            # 2. Fake HTTP client testing:
            #    - 4k -> 1080p automatic fallback on act1
            #    - inline base64 delivery on act1, act2, act3
            #    - deterministic URI download delivery on companion (verified via counter!)
            #    - Act 3 extend returning continuation chunk -> FFmpeg seamless stitch
            state_lock = threading.Lock()
            calls: list[dict] = []
            seq = {"n": 0}
            poll_counts: dict[str, int] = {}
            iid_roles: dict[str, str] = {}
            stats = {"uri_downloads": 0, "extend_calls": 0}

            def fake_http(method: str, url: str, body: dict | None, timeout: float) -> tuple[int, bytes, dict[str, str]]:
                with state_lock:
                    calls.append({"method": method, "url": url, "body": body})
                if method == "POST" and "/interactions" in url:
                    assert body is not None
                    rf = body.get("response_format") or {}
                    gc = (body.get("generation_config") or {}).get("video_config") or {}
                    prompt_low = str(body.get("input") or "").lower()
                    # Force 4k rejection on 9s act1 so we test automatic fallback to 1080p
                    if rf.get("duration") == "9s" and rf.get("resolution") == "4k" and not body.get("previous_interaction_id"):
                        return 400, json.dumps({"error": {"message": "4k resolution not supported for this request"}}).encode(), {}
                    if body.get("previous_interaction_id"):
                        # Ensure we never send video_config.task alongside previous_interaction_id
                        self.assertNotIn("generation_config", body)
                        task_tag = "extend"
                        role_tag = "act3_ext"
                        with state_lock:
                            stats["extend_calls"] += 1
                    else:
                        task_tag = gc.get("task", "t2v")
                        if "ambient loop" in prompt_low:
                            role_tag = "companion"
                        elif rf.get("duration") == "15s":
                            role_tag = "act3"
                        elif rf.get("duration") == "7s":
                            role_tag = "act2"
                        else:
                            role_tag = "act1"
                    with state_lock:
                        seq["n"] += 1
                        iid = f"inter_{seq['n']}_{task_tag}_{rf.get('duration', '')}"
                        iid_roles[iid] = role_tag
                    return 200, json.dumps({"id": iid, "status": "in_progress"}).encode(), {}
                if method == "GET" and "/interactions/" in url:
                    iid = url.split("/interactions/", 1)[1].split("?", 1)[0]
                    with state_lock:
                        poll_counts[iid] = poll_counts.get(iid, 0) + 1
                        pc = poll_counts[iid]
                        role_tag = iid_roles.get(iid, "act1")
                    if pc == 1:
                        return 200, json.dumps({"id": iid, "status": "in_progress"}).encode(), {}
                    if role_tag == "act3_ext":
                        b64 = base64.b64encode(mp4_ext).decode("ascii")
                        return 200, json.dumps({"id": iid, "status": "completed", "outputs": [{"type": "video", "mime_type": "video/mp4", "data": b64}]}).encode(), {}
                    if role_tag == "companion":
                        return 200, json.dumps({
                            "id": iid,
                            "status": "completed",
                            "steps": [{"content": [{"type": "video", "mime_type": "video/mp4", "uri": "https://generativelanguage.googleapis.com/v1beta/files/vid_comp"}]}],
                        }).encode(), {}
                    if role_tag == "act3":
                        b64 = base64.b64encode(mp4_60).decode("ascii")
                        return 200, json.dumps({"id": iid, "status": "completed", "outputs": [{"type": "video", "mime_type": "video/mp4", "data": b64}]}).encode(), {}
                    blob = mp4_24 if role_tag == "act1" else mp4_30
                    b64 = base64.b64encode(blob).decode("ascii")
                    return 200, json.dumps({"id": iid, "status": "completed", "outputs": [{"type": "video", "mime_type": "video/mp4", "data": b64}]}).encode(), {}
                if method == "GET" and "/files/vid_comp" in url:
                    self.assertIn("alt=media", url)
                    self.assertIn("key=TEST_KEY", url)
                    with state_lock:
                        stats["uri_downloads"] += 1
                    return 200, mp4_30, {"content-type": "video/mp4"}
                return 404, b"not found", {}

            client = gsc.GeminiVideoClient("TEST_KEY", http_request=fake_http, sleep_fn=lambda _s: None)
            d = sd.ShowDirector(
                root_dir=tmp / "director",
                ffmpeg_bin=ffmpeg_bin if has_ff else "",
                allow_network=False,
                sleep_fn=lambda _s: None,
            )

            # 3. Run ShowDirector.start_inbox_clips_job synchronously with injected fake client
            job = d.start_inbox_clips_job("jenna_walkin", preset="sphere_gold", resolution="4k", sync=True, client=client)
            self.assertTrue(job.get("ok"), job)
            self.assertEqual(job.get("status"), "completed")
            self.assertEqual(stats["uri_downloads"], 1, "Companion URI download branch must execute deterministically")
            self.assertEqual(stats["extend_calls"], 1, "Act 3 native extend call must execute")
            res = job.get("result") or {}
            self.assertEqual(len(res.get("clips") or []), 4)
            act1_res = next(c for c in res["clips"] if c["role"] == "act1")
            self.assertEqual(act1_res["resolution"], "1080p")  # fell back cleanly from 4k

            idir = d.inbox_dir_for("jenna_walkin")
            for fn in ("act1_tunnel.mp4", "act2_build.mp4", "act3_drop.mp4", "companion.mp4"):
                self.assertTrue((idir / fn).is_file(), f"Missing {fn}")

            # 4. Bake from mismatched-timebase clips (24fps + 30fps + 60fps stitched) — must succeed via settb=1/30!
            if has_ff:
                subprocess.run([
                    ffmpeg_bin, "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=6.5",
                    "-ar", "48000", "-ac", "2", str(idir / "music.wav"),
                ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                t_dir = idir / "takes"
                t_dir.mkdir(exist_ok=True)
                shutil.copy2(idir / "music.wav", t_dir / "take1_offline.wav")
                self.assertTrue(d.lock_voice_take("jenna_walkin", "take1_offline.wav").get("ok"))
                bake = d.bake_show_from_inbox("jenna_walkin", preset="sphere_gold", drop_sec=2.5, total_sec=6.0)
                self.assertTrue(bake.get("ok"), bake)
                self.assertTrue(bake.get("companionReady"))
                self.assertTrue(d.show_mp4_path("jenna_walkin").is_file())
                self.assertTrue(d.companion_mp4_path("jenna_walkin").is_file())

                # 4b. Verify CLI --dry-run + --bake and live --skip-existing --bake end-to-end
                import contextlib
                import io
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(
                        gsc.main(["--show", "avenleigh_walkin", "--preset", "pink_vip", "--bake", "--dry-run"]),
                        0,
                    )
                    (tmp / "fake_secrets.json").write_text(json.dumps({"geminiKey": "TEST_KEY"}), encoding="utf-8")
                    rc_bake = gsc.main([
                        "--show", "jenna_walkin",
                        "--preset", "sphere_gold",
                        "--root", str(tmp / "director"),
                        "--secrets", str(tmp / "fake_secrets.json"),
                        "--skip-existing",
                        "--bake",
                        "--drop-sec", "2.5",
                        "--total-sec", "6.0",
                    ])
                    self.assertEqual(rc_bake, 0)
                    self.assertEqual(gsc.main(["--show", "jenna_walkin", "--only", "bogus", "--dry-run"]), 2)

            # 5. Verify Flask /api/shows/<id>/inbox/generate validation, missing key, and duplicate-click guard
            svc = ac.ArmoryCamService(root_dir=tmp / "flask_svc")
            try:
                svc.voice._allow_hardware_audio = False
                app = ac.create_app(svc)
                tc = app.test_client()

                # Idle status + unknown show 404
                r_idle = tc.get("/api/shows/jenna_walkin/inbox/generate")
                self.assertEqual(r_idle.status_code, 200)
                self.assertEqual(r_idle.get_json().get("status"), "idle")
                self.assertEqual(tc.get("/api/shows/no_such_show/inbox/generate").status_code, 404)

                # Missing geminiKey -> 400
                r_nokey = tc.post("/api/shows/jenna_walkin/inbox/generate", json={"preset": "sphere_gold"})
                self.assertEqual(r_nokey.status_code, 400)
                self.assertIn("gemini api key", str(r_nokey.get_json().get("error") or "").lower())

                # Configure fake key and test upfront validation rejections (all must return 400 & stay idle!)
                svc.shows.tts_secrets_path.write_text(json.dumps({"geminiKey": "FAKE_KEY"}), encoding="utf-8")
                for bad_payload in (
                    {"only": ["bogus_role"]},
                    {"only": []},
                    {"only": 123},
                    {"resolution": "8k"},
                    {"preset": "not_a_preset"},
                ):
                    rb = tc.post("/api/shows/jenna_walkin/inbox/generate", json=bad_payload)
                    self.assertEqual(rb.status_code, 400, f"Expected 400 for {bad_payload}, got {rb.status_code}: {rb.get_json()}")
                    self.assertFalse(rb.get_json().get("ok"))
                self.assertEqual(tc.get("/api/shows/jenna_walkin/inbox/generate").get_json().get("status"), "idle")

                # Duplicate click while running returns same jobId without spawning a second generator
                gate = threading.Event()
                gen_calls = {"n": 0}

                def slow_gen(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
                    gen_calls["n"] += 1
                    gate.wait(timeout=5.0)
                    return {"ok": True, "clips": [{"role": "act1"}], "elapsedSec": 0.1}

                with mock.patch.object(svc.shows, "generate_inbox_clips", side_effect=slow_gen):
                    r_first = tc.post("/api/shows/jenna_walkin/inbox/generate", json={"preset": "sphere_gold", "only": ["act1"]})
                    self.assertEqual(r_first.status_code, 200)
                    j1 = r_first.get_json()
                    self.assertTrue(j1.get("running"))
                    r_dup = tc.post("/api/shows/jenna_walkin/inbox/generate", json={"preset": "sphere_gold", "only": ["act1"]})
                    self.assertEqual(r_dup.status_code, 200)
                    j2 = r_dup.get_json()
                    self.assertTrue(j2.get("running"))
                    self.assertEqual(j1.get("jobId"), j2.get("jobId"))
                    gate.set()
                    for _ in range(50):
                        st = tc.get("/api/shows/jenna_walkin/inbox/generate").get_json()
                        if not st.get("running"):
                            break
                        time.sleep(0.05)
                    self.assertEqual(gen_calls["n"], 1)
                    self.assertEqual(st.get("status"), "completed")
            finally:
                svc.stop_background()

            # 6. Verify Show Lab UI HTML contains 1-click AI Sphere Clips button & Flask routes exist
            self.assertIn("Generate AI Sphere Clips", ac.DASHBOARD_HTML)
            self.assertIn("/inbox/generate", ac.DASHBOARD_HTML)
            self.assertNotIn("0.40/s", ac.DASHBOARD_HTML)
            self.assertNotIn("per second", ac.DASHBOARD_HTML.lower())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
