"""Comprehensive multi-process contract, file-lock stress, and fault-isolation tests for the Armory discrete service architecture."""

from __future__ import annotations

import http.client
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request

THIS_DIR = Path(__file__).resolve().parent
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))

from file_locks import (  # noqa: E402
    InterProcessFileLock,
    clips_index_lock,
    is_workout_active_on_disk,
    mutate_clips_index_locked,
    write_workout_runtime_state,
)


def _find_free_ports(count: int) -> list[int]:
    socks: list[socket.socket] = []
    ports: list[int] = []
    try:
        for _ in range(count):
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.bind(("127.0.0.1", 0))
            ports.append(int(s.getsockname()[1]))
            socks.append(s)
    finally:
        for s in socks:
            s.close()
    return ports


def _http_req(
    port: int,
    method: str,
    path: str,
    *,
    body: dict | bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 5.0,
) -> tuple[int, dict[str, str], bytes]:
    hdrs = dict(headers or {})
    raw_body: bytes | None = None
    if isinstance(body, dict):
        raw_body = json.dumps(body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    elif isinstance(body, bytes):
        raw_body = body
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=raw_body,
        headers=hdrs,
        method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return (
                int(resp.status),
                {k.lower(): v for k, v in resp.headers.items()},
                resp.read(),
            )
    except urllib.error.HTTPError as exc:
        try:
            err_body = exc.read()
            err_hdrs = {k.lower(): v for k, v in exc.headers.items()}
            return (int(exc.code), err_hdrs, err_body)
        finally:
            exc.close()


_LOCK_WORKER_SNIPPET = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from file_locks import mutate_clips_index_locked

clips_root = Path(sys.argv[2])
worker_id = int(sys.argv[3])
iters = int(sys.argv[4])

for i in range(iters):
    fname = f"w{worker_id}_c{i}.mp4"
    def _mut(rows, fn=fname, wid=worker_id, idx=i):
        rows.append({"fileName": fn, "lanUrl": f"/clips/2026-12-25/{fn}", "worker": wid, "seq": idx})
        return rows, True
    mutate_clips_index_locked(clips_root, _mut)
"""


class TestFileLocksAndAtomicIndex(unittest.TestCase):
    def test_reentrant_thread_and_multi_instance_lock(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "test.lock"
            l1 = InterProcessFileLock(lp, timeout_sec=3.0)
            l2 = InterProcessFileLock(lp, timeout_sec=3.0)
            with l1:
                with l2:
                    self.assertTrue(lp.is_file())

    def test_cross_process_clips_index_no_lost_updates(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            clips_root = Path(td) / "clips"
            workers = 4
            iters = 20
            procs = [
                subprocess.Popen(
                    [sys.executable, "-c", _LOCK_WORKER_SNIPPET, str(THIS_DIR), str(clips_root), str(w), str(iters)],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                )
                for w in range(workers)
            ]
            for p in procs:
                out, err = p.communicate(timeout=30)
                self.assertEqual(p.returncode, 0, f"Worker failed: {err}\n{out}")

            idx_path = clips_root / "index.jsonl"
            self.assertTrue(idx_path.is_file())
            lines = [ln for ln in idx_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
            self.assertEqual(len(lines), workers * iters)
            names = {json.loads(ln)["fileName"] for ln in lines}
            self.assertEqual(len(names), workers * iters)

    def test_workout_active_disk_guard(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self.assertFalse(is_workout_active_on_disk(root))
            write_workout_runtime_state(root, workout_active=True, mode="lift")
            self.assertTrue(is_workout_active_on_disk(root))
            write_workout_runtime_state(root, workout_active=False, recording=False, mode="standby")
            self.assertFalse(is_workout_active_on_disk(root))


class TestDiscreteSupervisorCluster(unittest.TestCase):
    sup_proc: subprocess.Popen[str] | None = None
    tmp_dir: tempfile.TemporaryDirectory[str] | None = None
    ports: dict[str, int] = {}
    cam_root: Path = Path(".")

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp_dir = tempfile.TemporaryDirectory()
        cls.cam_root = Path(cls.tmp_dir.name) / "ArmoryCam"
        arch_root = Path(cls.tmp_dir.name) / "PhotoArchive"
        cls.cam_root.mkdir(parents=True, exist_ok=True)
        arch_root.mkdir(parents=True, exist_ok=True)

        # Seed a test public share bundle for Range 206 verification
        demo_share = cls.cam_root / "shares" / "2026-12-25-test"
        demo_share.mkdir(parents=True, exist_ok=True)
        (demo_share / "index.html").write_text("<!doctype html><title>Armory Share</title>", encoding="utf-8")
        (demo_share / "reel.mp4").write_bytes(b"0123456789" * 50)

        p = _find_free_ports(8)
        cls.ports = {
            "gateway": p[0],
            "voice": p[1],
            "clips": p[2],
            "recorder": p[3],
            "hub": p[4],
            "legacy": p[5],
            "photo_vault": p[6],
            "shares": p[7],
        }

        env = {
            **os.environ,
            "ARMORY_CAM_ROOT": str(cls.cam_root),
            "ARMORY_PHOTO_ARCHIVE_ROOT": str(arch_root),
            "ARMORY_PHOTO_PREWARM": "0",
            "ARMORY_VOICE_AUTOSTART": "0",
            "ARMORY_LOW_TIER_DELAY_MS": "0",
            "ARMORY_GATEWAY_HOST": "127.0.0.1",
            "ARMORY_GATEWAY_PORT": str(cls.ports["gateway"]),
            "ARMORY_VOICE_PORT": str(cls.ports["voice"]),
            "ARMORY_CLIPS_PORT": str(cls.ports["clips"]),
            "ARMORY_RECORDER_PORT": str(cls.ports["recorder"]),
            "ARMORY_HUB_PORT": str(cls.ports["hub"]),
            "ARMORY_LEGACY_PORT": str(cls.ports["legacy"]),
            "ARMORY_PHOTO_VAULT_PORT": str(cls.ports["photo_vault"]),
            "ARMORY_SHARES_PORT": str(cls.ports["shares"]),
            "ARMORY_PYTHON_BIN": sys.executable,
        }

        node_bin = r"C:\Program Files\nodejs\node.exe"
        if not Path(node_bin).is_file():
            node_bin = "node"

        cls.sup_proc = subprocess.Popen(
            [node_bin, str(THIS_DIR / "armory_supervisor.mjs")],
            cwd=str(THIS_DIR),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

        # Wait up to 25s for all 7 backend services to report up via gateway /api/services/health
        deadline = time.monotonic() + 25.0
        last_health = None
        while time.monotonic() < deadline:
            if cls.sup_proc.poll() is not None:
                out, err = cls.sup_proc.communicate(timeout=3)
                raise RuntimeError(f"Supervisor exited early ({cls.sup_proc.returncode}): {err}\n{out}")
            try:
                code, _, raw = _http_req(cls.ports["gateway"], "GET", "/api/services/health", timeout=2.0)
                last_health = json.loads(raw.decode("utf-8"))
                if code == 200 and last_health.get("allHealthy"):
                    return
            except Exception:
                pass
            time.sleep(0.35)
        raise TimeoutError(f"Cluster did not become allHealthy within 25s: {last_health}")

    @classmethod
    def tearDownClass(cls) -> None:
        if cls.sup_proc is not None and cls.sup_proc.poll() is None:
            try:
                cls.sup_proc.terminate()
                cls.sup_proc.wait(timeout=6)
            except Exception:
                if os.name == "nt":
                    subprocess.run(
                        ["taskkill.exe", "/PID", str(cls.sup_proc.pid), "/T", "/F"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
        if cls.tmp_dir is not None:
            for _ in range(5):
                try:
                    cls.tmp_dir.cleanup()
                    break
                except OSError:
                    time.sleep(0.3)

    def test_01_distinct_pids_and_internal_route_block(self) -> None:
        gw = self.ports["gateway"]
        code, _, raw = _http_req(gw, "GET", "/api/services/health")
        self.assertEqual(code, 200)
        doc = json.loads(raw.decode("utf-8"))
        self.assertTrue(doc["allHealthy"])
        self.assertTrue(doc["workoutCriticalHealthy"])
        pids = {svc["detail"]["pid"] for svc in doc["services"].values()}
        self.assertEqual(len(pids), 7, f"Expected 7 distinct Python service PIDs, got {pids}")

        # External access to /internal/* MUST return 403 at gateway
        b_code, _, _ = _http_req(gw, "GET", "/internal/health")
        self.assertEqual(b_code, 403)
        b_code2, _, _ = _http_req(gw, "GET", "/internal/recorder/state")
        self.assertEqual(b_code2, 403)

    def test_02_cors_origin_enforcement(self) -> None:
        gw = self.ports["gateway"]
        # Evil origin rejected on POST and not echoed on OPTIONS
        opt_code, opt_hdrs, _ = _http_req(gw, "OPTIONS", "/api/session/start", headers={"Origin": "https://evil.example"})
        self.assertEqual(opt_code, 204)
        self.assertNotIn("access-control-allow-origin", opt_hdrs)

        post_code, post_hdrs, _ = _http_req(
            gw,
            "POST",
            "/api/session/start",
            body={"sessionId": "evil"},
            headers={"Origin": "https://evil.example"},
        )
        self.assertEqual(post_code, 403)
        self.assertNotIn("access-control-allow-origin", post_hdrs)

        # Capacitor APK & LAN origin allowed
        cap_code, cap_hdrs, _ = _http_req(
            gw,
            "GET",
            "/api/ping",
            headers={"Origin": "capacitor://localhost"},
        )
        self.assertEqual(cap_code, 200)
        self.assertEqual(cap_hdrs.get("access-control-allow-origin"), "capacitor://localhost")

    def test_03_cross_service_workout_wallboard_clicker_and_sse(self) -> None:
        gw = self.ports["gateway"]

        # 1. Start session on Recorder -> verify Hub /api/status & /api/ping see recording=True
        code, hdrs, _ = _http_req(gw, "POST", "/api/session/start", body={"sessionId": "lower1_test", "name": "Lower 1"})
        self.assertEqual(code, 200)
        self.assertEqual(hdrs.get("x-armory-service"), "recorder")

        code_s, hdrs_s, raw_s = _http_req(gw, "GET", "/api/status")
        self.assertEqual(code_s, 200)
        self.assertEqual(hdrs_s.get("x-armory-service"), "hub")
        st_doc = json.loads(raw_s.decode("utf-8"))
        self.assertTrue(st_doc["recording"])

        # 2. Push Clicker telemetry to Voice -> verify Hub Wallboard state sees battery %
        code_ck, hdrs_ck, _ = _http_req(
            gw,
            "POST",
            "/api/clicker/telemetry",
            body={"event": "heartbeat", "batt_pct": 88, "batt_v": 4.06, "ip": "192.168.1.35"},
        )
        self.assertEqual(code_ck, 200)
        self.assertEqual(hdrs_ck.get("x-armory-service"), "voice")

        # 3. Push active lift state to Wallboard (Hub) -> verify Voice wallboardActive updates
        code_wb, hdrs_wb, _ = _http_req(
            gw,
            "POST",
            "/api/wallboard/state",
            body={"workoutActive": True, "state": {"mode": "lift", "title": "Lower 1"}},
        )
        self.assertEqual(code_wb, 200)
        self.assertEqual(hdrs_wb.get("x-armory-service"), "hub")

        time.sleep(0.25)
        code_wb_get, _, raw_wb = _http_req(gw, "GET", "/wallboard/state")
        self.assertEqual(code_wb_get, 200)
        wb_doc = json.loads(raw_wb.decode("utf-8"))
        self.assertEqual(wb_doc.get("clicker", {}).get("battPct"), 88)

        code_vx, hdrs_vx, raw_vx = _http_req(gw, "GET", "/api/voice/status")
        self.assertEqual(code_vx, 200)
        self.assertEqual(hdrs_vx.get("x-armory-service"), "voice")
        vx_doc = json.loads(raw_vx.decode("utf-8"))
        self.assertTrue(vx_doc.get("wallboardActive"))

        # 4. Verify real SSE streaming through gateway without buffering
        conn = http.client.HTTPConnection("127.0.0.1", gw, timeout=4.0)
        try:
            conn.request("GET", "/wallboard/events")
            resp = conn.getresponse()
            self.assertEqual(resp.status, 200)
            self.assertIn("text/event-stream", (resp.getheader("Content-Type") or "").lower())
            first_chunk = resp.readline().decode("utf-8", errors="replace")
            self.assertTrue(first_chunk.startswith(("data:", "event:", ":")), f"Unexpected SSE line: {first_chunk!r}")
        finally:
            conn.close()

        # Stop session cleanly
        code_stop, _, _ = _http_req(gw, "POST", "/api/session/stop", body={"sessionId": "lower1_test"})
        self.assertEqual(code_stop, 200)

    def test_04_shares_range_206_and_low_priority_routes(self) -> None:
        gw = self.ports["gateway"]

        # Public share HTML & Range 206 MP4
        c_html, h_html, b_html = _http_req(gw, "GET", "/shares/2026-12-25-test/")
        self.assertEqual(c_html, 200)
        self.assertEqual(h_html.get("x-armory-service"), "shares")
        self.assertIn(b"Armory Share", b_html)

        c_rng, h_rng, b_rng = _http_req(
            gw,
            "GET",
            "/shares/2026-12-25-test/reel.mp4",
            headers={"Range": "bytes=10-29"},
        )
        self.assertEqual(c_rng, 206)
        self.assertEqual(len(b_rng), 20)
        self.assertEqual(h_rng.get("content-range"), "bytes 10-29/500")

        # Invalid range returns 416
        c_inv, _, _ = _http_req(
            gw,
            "GET",
            "/shares/2026-12-25-test/reel.mp4",
            headers={"Range": "bytes=9999-10000"},
        )
        self.assertEqual(c_inv, 416)

        # Photo Vault & Legacy routes isolated to their own services
        c_pv, h_pv, _ = _http_req(gw, "GET", "/api/photo-vault/summary")
        self.assertEqual(c_pv, 200)
        self.assertEqual(h_pv.get("x-armory-service"), "photo_vault")

        c_leg, h_leg, _ = _http_req(gw, "GET", "/api/legacy/vault")
        self.assertEqual(c_leg, 200)
        self.assertEqual(h_leg.get("x-armory-service"), "legacy")

    def test_04b_cross_service_partial_config_merge_and_remote_bus(self) -> None:
        gw = self.ports["gateway"]
        # 1. Update preRollSec via Hub /api/config
        c1, h1, _ = _http_req(gw, "POST", "/api/config", body={"preRollSec": 180})
        self.assertEqual(c1, 200)
        self.assertEqual(h1.get("x-armory-service"), "hub")

        # 2. Update clicker longPressMs via Voice /api/clicker/config
        c2, h2, _ = _http_req(gw, "POST", "/api/clicker/config", body={"longPressMs": 325})
        self.assertEqual(c2, 200)
        self.assertEqual(h2.get("x-armory-service"), "voice")

        time.sleep(0.25)
        # 3. Verify Hub /api/config reflects BOTH without either service clobbering the other!
        c3, _, raw_cfg = _http_req(gw, "GET", "/api/config")
        self.assertEqual(c3, 200)
        cfg = json.loads(raw_cfg.decode("utf-8"))
        self.assertEqual(cfg["preRollSec"], 180)
        self.assertEqual(cfg["clicker"]["longPressMs"], 325)

        # 4. Verify /api/remote/state (Hub) and /api/remote/cmd (Voice SSE bus)
        cr_st, hr_st, raw_rst = _http_req(gw, "GET", "/api/remote/state")
        self.assertEqual(cr_st, 200)
        self.assertEqual(hr_st.get("x-armory-service"), "hub")
        self.assertIn("remoteMeta", json.loads(raw_rst.decode("utf-8")))

        cr_cmd, hr_cmd, raw_rcmd = _http_req(gw, "POST", "/api/remote/cmd", body={"action": "next_set"})
        self.assertEqual(cr_cmd, 503)
        self.assertEqual(hr_cmd.get("x-armory-service"), "voice")
        self.assertFalse(json.loads(raw_rcmd.decode("utf-8")).get("connected", True))

    def test_04c_tailscale_away_guard_and_client_ip_forwarding(self) -> None:
        gw = self.ports["gateway"]
        # Proxied Tailscale peer IP (100.101.102.103) arriving via local lan_gateway X-Forwarded-For
        # must propagate to service_hub.py and trigger away-guard auto-wake suppression!
        c_ts, _, raw_ts = _http_req(
            gw,
            "POST",
            "/api/wallboard/state",
            body={"workoutActive": True, "state": {"mode": "lift", "title": "Away Lift"}},
            headers={"X-Forwarded-For": "100.101.102.103", "X-Armory-Client-Ip": "192.168.1.50"},
        )
        self.assertEqual(c_ts, 200)
        ts_doc = json.loads(raw_ts.decode("utf-8"))
        self.assertTrue(ts_doc.get("suppressedAutoWake"), f"Tailscale away-guard bypassed behind gateway: {ts_doc}")

    def test_04d_voice_diagnostics_camera_arm_commit_and_replay_cancel(self) -> None:
        gw = self.ports["gateway"]
        hub_p = self.ports["hub"]
        clips_p = self.ports["clips"]

        # 1. Full diagnostics over /internal/hub/voice-local-cmd MUST NOT crash with 500 callable serialization!
        c_fdiag, _, raw_fdiag = _http_req(
            hub_p,
            "POST",
            "/internal/hub/voice-local-cmd",
            body={"transcript": "Hey Jarvis, run full diagnostics", "contextActive": False, "wallboardActive": False},
        )
        self.assertEqual(c_fdiag, 200)
        fdiag_doc = json.loads(raw_fdiag.decode("utf-8"))
        self.assertTrue(fdiag_doc.get("handled"))

        # 2. Quick diagnostics with Clicker source preserves "on the clicker" and via voice inject returns localHandled
        c_qdiag, _, raw_qdiag = _http_req(
            hub_p,
            "POST",
            "/internal/hub/voice-local-cmd",
            body={
                "transcript": "Hey Jarvis, voice test",
                "contextActive": False,
                "wallboardActive": False,
                "lastMeta": {"source": "armoryclicker"},
            },
        )
        self.assertEqual(c_qdiag, 200)
        qdiag_doc = json.loads(raw_qdiag.decode("utf-8"))
        self.assertIn("on the clicker", qdiag_doc.get("speech", ""))

        # Set production wake word ("hey jarvis") on Voice and verify full diagnostics + replay cancel end-to-end
        _http_req(gw, "POST", "/api/voice/config", body={"wakeWord": "hey jarvis"})

        c_inj_diag, _, raw_inj_diag = _http_req(
            gw,
            "POST",
            "/api/voice/inject",
            body={"transcript": "Hey Jarvis, run full diagnostics", "fromOww": True},
        )
        self.assertEqual(c_inj_diag, 200)
        self.assertTrue(json.loads(raw_inj_diag.decode("utf-8")).get("entry", {}).get("localHandled"))

        # 3. Armed server clip + "Hey Jarvis, done" with no phone session live immediately handles commit_done
        c_arm, _, raw_arm = _http_req(
            clips_p,
            "POST",
            "/internal/clips/voice-cam-cmd",
            body={"transcript": "Hey Jarvis, guest record rack cam", "wakeWord": "hey jarvis", "phoneSessionLive": False},
        )
        self.assertEqual(c_arm, 200)
        self.assertTrue(json.loads(raw_arm.decode("utf-8")).get("handled"))

        c_done, _, raw_done = _http_req(
            clips_p,
            "POST",
            "/internal/clips/voice-cam-cmd",
            body={"transcript": "Hey Jarvis, done", "wakeWord": "hey jarvis", "phoneSessionLive": False},
        )
        self.assertEqual(c_done, 200)
        done_doc = json.loads(raw_done.decode("utf-8"))
        self.assertTrue(done_doc.get("handled"), f"commit_done with no phone session should handle immediately: {done_doc}")
        self.assertEqual(done_doc.get("action"), "commit_done")

        # 4. Active Wallboard replay on Hub closed via "Hey Jarvis, cancel" on Voice
        c_rep, _, _ = _http_req(
            gw,
            "POST",
            "/api/wallboard/replay",
            body={"url": "/clips/test.mp4", "title": "Squat Replay", "wake": False},
        )
        self.assertEqual(c_rep, 200)
        c_inj_can, _, raw_can = _http_req(
            gw,
            "POST",
            "/api/voice/inject",
            body={"transcript": "Hey Jarvis, cancel", "fromOww": True},
        )
        self.assertEqual(c_inj_can, 200)
        self.assertTrue(json.loads(raw_can.decode("utf-8")).get("entry", {}).get("localHandled"))

    def test_04e_auto_clip_recent_delegates_resume_to_recorder_and_reads_hub_wallboard(self) -> None:
        gw = self.ports["gateway"]
        clips_p = self.ports["clips"]
        rec_p = self.ports["recorder"]

        # Start and pause session on Recorder, push live lift sets to Hub Wallboard
        _http_req(gw, "POST", "/api/session/start", body={"sessionId": "resume_test", "name": "Upper 1"})
        _http_req(gw, "POST", "/api/session/pause", body={"sessionId": "resume_test"})
        _http_req(
            gw,
            "POST",
            "/api/wallboard/state",
            body={
                "workoutActive": True,
                "state": {
                    "mode": "lift",
                    "lift": {
                        "allExercises": [
                            {"exName": "Barbell Bench Press", "sets": [{"id": "set_b1", "r": 8}]}
                        ]
                    },
                },
            },
        )

        # Trigger auto_clip_recent on Clips -> must resume Recorder via IPC without spawning capture workers in Clips!
        c_ac, h_ac, _ = _http_req(
            gw,
            "POST",
            "/api/clip/auto-recent",
            body={
                "sessionId": "resume_test",
                "exName": "Barbell Bench Press",
                "setId": "set_b1",
                "setAtMs": int(time.time() * 1000),
                "cameras": ["Rack Cam"],
                "trackPolicy": {"primary": "pose_v2", "fallback": "motion"},
            },
        )
        self.assertEqual(c_ac, 200)
        self.assertEqual(h_ac.get("x-armory-service"), "clips")

        _, _, raw_rec = _http_req(rec_p, "GET", "/internal/recorder/state")
        rec_doc = json.loads(raw_rec.decode("utf-8"))
        self.assertTrue(rec_doc.get("recording"))
        self.assertFalse(rec_doc.get("paused"))

        _, _, raw_clips_rec = _http_req(clips_p, "GET", "/internal/recorder/state")
        clips_rec_doc = json.loads(raw_clips_rec.decode("utf-8"))
        self.assertEqual(clips_rec_doc.get("capturingSlugs"), [])

        _http_req(gw, "POST", "/api/session/stop", body={"sessionId": "resume_test"})
        _http_req(gw, "POST", "/api/wallboard/sleep", body={"reason": "workout_finished"})

    def test_04f_clicker_telemetry_pushes_live_wallboard_sse_frame(self) -> None:
        gw = self.ports["gateway"]
        conn = http.client.HTTPConnection("127.0.0.1", gw, timeout=4.0)
        try:
            conn.request("GET", "/wallboard/events")
            resp = conn.getresponse()
            self.assertEqual(resp.status, 200)
            # Drain initial snapshot SSE frame
            initial_line = resp.readline().decode("utf-8", errors="replace")
            self.assertTrue(initial_line.startswith("data:"))
            _ = resp.readline()

            # Update Clicker battery on Voice -> Hub Wallboard SSE must emit updated battPct without phone push!
            _http_req(
                gw,
                "POST",
                "/api/clicker/telemetry",
                body={"event": "heartbeat", "batt_pct": 93, "batt_v": 4.11, "ip": "192.168.1.35"},
            )
            pushed_line = resp.readline().decode("utf-8", errors="replace")
            self.assertIn('"battPct": 93', pushed_line.replace('"battPct":93', '"battPct": 93'))
        finally:
            conn.close()

    def test_04g_cross_process_clip_cut_and_live_ram_ring_audio_mux(self) -> None:
        from datetime import datetime
        import shutil

        ff_bin = r"C:\Users\davef\Tools\ffmpeg\bin\ffmpeg.exe"
        fp_bin = r"C:\Users\davef\Tools\ffmpeg\bin\ffprobe.exe"
        if not Path(ff_bin).is_file():
            ff_bin = shutil.which("ffmpeg") or ""
            fp_bin = shutil.which("ffprobe") or ""
        if not ff_bin or not fp_bin:
            self.skipTest("ffmpeg/ffprobe not available")

        gw = self.ports["gateway"]
        voice_p = self.ports["voice"]

        # Align segment start timestamp to exact whole second (seg_YYYYMMDD_HHMMSS.ts)
        base_sec = int(time.time()) - 6
        start_ms = base_sec * 1000
        end_ms = start_ms + 4000
        seg_dt = datetime.fromtimestamp(base_sec)
        ring_dir = self.cam_root / "ring" / "rack_cam"
        ring_dir.mkdir(parents=True, exist_ok=True)
        seg_path = ring_dir / f"seg_{seg_dt.strftime('%Y%m%d_%H%M%S')}.ts"

        subprocess.run(
            [
                ff_bin,
                "-y",
                "-f",
                "lavfi",
                "-i",
                "testsrc=size=320x240:rate=24",
                "-t",
                "4.5",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-pix_fmt",
                "yuv420p",
                "-f",
                "mpegts",
                str(seg_path),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
        )

        # Push 5s of pure RAM-ring PCM into service_voice.py (zero .m4a flushed to disk!)
        _http_req(
            voice_p,
            "POST",
            "/internal/voice/notify",
            body={"action": "pushTestPcm", "sr": 16000, "durationSec": 5.0, "endEpochSec": base_sec + 4.5},
        )

        # Recorder /api/tape/angles must detect audioAvailable=True across processes from Voice's RAM ring!
        c_ang, h_ang, raw_ang = _http_req(
            gw,
            "GET",
            f"/api/tape/angles?startMs={start_ms}&endMs={end_ms}",
        )
        self.assertEqual(c_ang, 200)
        self.assertEqual(h_ang.get("x-armory-service"), "recorder")
        self.assertTrue(json.loads(raw_ang.decode("utf-8")).get("audioAvailable"))

        # Cut clip with includeAudio=True through gateway -> Clips cuts Recorder's .ts & muxes Voice's RAM-ring audio!
        c_cut, h_cut, raw_cut = _http_req(
            gw,
            "POST",
            "/api/clip",
            body={
                "camera": "Rack Cam",
                "exName": "Low Bar Squat",
                "startMs": start_ms,
                "endMs": end_ms,
                "includeAudio": True,
            },
            timeout=20.0,
        )
        self.assertEqual(c_cut, 200, f"Cross-process clip cut failed: {raw_cut!r}")
        self.assertEqual(h_cut.get("x-armory-service"), "clips")
        cut_doc = json.loads(raw_cut.decode("utf-8"))
        self.assertTrue(cut_doc.get("ok"))
        lan_url = str(cut_doc.get("lanUrl") or (cut_doc.get("clips") or [{}])[0].get("lanUrl") or "")
        self.assertTrue(lan_url.startswith("/clips/"), f"Unexpected lanUrl: {cut_doc}")

        mp4_rel = lan_url[len("/clips/") :]
        mp4_path = self.cam_root / "clips" / mp4_rel
        self.assertTrue(mp4_path.is_file())

        def _stream_types(p: Path) -> set[str]:
            pr = subprocess.run(
                [fp_bin, "-v", "error", "-show_entries", "stream=codec_type", "-of", "json", str(p)],
                capture_output=True,
                text=True,
                check=True,
            )
            pdoc = json.loads(pr.stdout)
            return {str(s.get("codec_type")) for s in (pdoc.get("streams") or [])}

        self.assertEqual(_stream_types(mp4_path), {"video", "audio"})

        # Strip audio via POST /api/clip/audio -> video only, then re-add from Voice RAM ring -> video + audio!
        c_mute, _, _ = _http_req(
            gw,
            "POST",
            "/api/clip/audio",
            body={"lanUrl": lan_url, "includeAudio": False},
            timeout=15.0,
        )
        self.assertEqual(c_mute, 200)
        self.assertEqual(_stream_types(mp4_path), {"video"})

        c_unmute, _, _ = _http_req(
            gw,
            "POST",
            "/api/clip/audio",
            body={"lanUrl": lan_url, "includeAudio": True},
            timeout=15.0,
        )
        self.assertEqual(c_unmute, 200)
        self.assertEqual(_stream_types(mp4_path), {"video", "audio"})

    def test_05_fault_isolation_and_supervisor_self_heal(self) -> None:
        gw = self.ports["gateway"]
        _, _, raw_h = _http_req(gw, "GET", "/api/services/health")
        h_before = json.loads(raw_h.decode("utf-8"))
        pv_pid = int(h_before["services"]["photo_vault"]["detail"]["pid"])

        # Hard-kill photo_vault process
        if os.name == "nt":
            subprocess.run(["taskkill.exe", "/PID", str(pv_pid), "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            os.kill(pv_pid, signal.SIGKILL)

        # Immediately probe workout-critical routes: MUST stay 200 OK with zero disruption!
        for path, expected_svc in (
            ("/api/status", "hub"),
            ("/api/voice/status", "voice"),
            ("/api/clips", "clips"),
            ("/api/tapes", "recorder"),
        ):
            c, hdrs, _ = _http_req(gw, "GET", path, timeout=2.0)
            self.assertEqual(c, 200, f"Workout route {path} failed when photo_vault died!")
            self.assertEqual(hdrs.get("x-armory-service"), expected_svc)

        # Verify supervisor automatically respawns photo_vault with a new PID
        deadline = time.monotonic() + 12.0
        respawned = False
        while time.monotonic() < deadline:
            time.sleep(0.4)
            c_h, _, r_h = _http_req(gw, "GET", "/api/services/health")
            doc = json.loads(r_h.decode("utf-8"))
            pv = doc["services"]["photo_vault"]
            if c_h == 200 and pv.get("up") and int(pv["detail"]["pid"]) != pv_pid:
                self.assertGreaterEqual(int(pv.get("supervisor", {}).get("restarts", 0)), 1)
                respawned = True
                break
        self.assertTrue(respawned, "Supervisor did not respawn photo_vault within 12s")


if __name__ == "__main__":
    unittest.main()
