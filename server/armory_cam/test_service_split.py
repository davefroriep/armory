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

    def test_native_segfault_leaves_faulthandler_python_traceback(self) -> None:
        crash_snippet = """
import ctypes
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from service_common import enable_service_faulthandler

def trigger_deliberate_native_fault():
    ctypes.string_at(0)

enable_service_faulthandler(Path(sys.argv[2]), "crash_probe")
trigger_deliberate_native_fault()
"""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            res = subprocess.run(
                [sys.executable, "-c", crash_snippet, str(THIS_DIR), str(root)],
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertNotEqual(res.returncode, 0)
            fault_log = root / "logs" / "crash_probe_fault.log"
            self.assertTrue(fault_log.is_file())
            txt = fault_log.read_text(encoding="utf-8", errors="replace")
            self.assertIn("faulthandler armed for crash_probe", txt)
            self.assertIn("trigger_deliberate_native_fault", txt)

    def test_role_scoped_tts_and_config_side_effects_no_hub_leaks(self) -> None:
        from unittest import mock
        import numpy as np
        from armory_cam_server import ArmoryCamService

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            hub_svc = ArmoryCamService(root_dir=root, voice_autostart=False, role="hub")
            hub_svc._started = True

            # 1. play_house_audio_test on hub MUST synthesize via voice IPC, never hub_svc.voice.synthesize_tts_pcm
            fake_pcm = (0.2 * np.ones(2400, dtype=np.float32)).tobytes()
            with (
                mock.patch.object(
                    hub_svc.voice,
                    "synthesize_tts_pcm",
                    side_effect=AssertionError("hub leaked local TTS synthesis!"),
                ),
                mock.patch(
                    "armory_cam_server.MESH.post_json_bytes",
                    return_value=(200, {"x-audio-sample-rate": "24000"}, fake_pcm),
                ) as m_synth,
                mock.patch(
                    "armory_cam_server.MESH.post_bytes_json",
                    return_value={"ok": True},
                ) as m_play,
            ):
                res_tts = hub_svc.play_house_audio_test(
                    {"kind": "tts", "target": "s330", "text": "225 for 8"}
                )
                self.assertTrue(res_tts.get("ok"), f"Hub TTS test-play failed: {res_tts}")
                m_synth.assert_called_once()
                m_play.assert_called_once()

            # 2. update_config on hub MUST NOT run recorder/clips side effects locally
            drive_dir = root / "DriveClips"
            drive_dir.mkdir(parents=True, exist_ok=True)
            with (
                mock.patch("armory_cam_server.MESH.fire_and_forget_post"),
                mock.patch.object(hub_svc, "trigger_optiplex_config_backup_async"),
                mock.patch.object(
                    hub_svc.live_hub,
                    "stop_camera",
                    side_effect=AssertionError("hub leaked live_hub.stop_camera"),
                ),
                mock.patch.object(
                    hub_svc,
                    "backfill_drive_clips",
                    side_effect=AssertionError("hub leaked backfill_drive_clips"),
                ),
                mock.patch.object(
                    hub_svc,
                    "_purge_orphaned_thumb_dirs",
                    side_effect=AssertionError("hub leaked _purge_orphaned_thumb_dirs"),
                ),
                mock.patch.object(
                    hub_svc,
                    "capture_bump_baseline",
                    side_effect=AssertionError("hub leaked capture_bump_baseline"),
                ),
                mock.patch.object(
                    hub_svc,
                    "_trigger_preview_refresh_async",
                    side_effect=AssertionError("hub leaked _trigger_preview_refresh_async"),
                ),
            ):
                hub_svc.update_config(
                    {
                        "driveBackupDir": str(drive_dir),
                        "bumpAlertNtfy": True,
                        "cameras": [{"name": "Rack Cam", "rtspUrl": "rtsp://127.0.0.1:8554/new_rack", "enabled": True}],
                    }
                )

            # 3. Reloading that saved config on recorder & clips runs ONLY each role's owned side effects
            rec_svc = ArmoryCamService(root_dir=root, voice_autostart=False, role="recorder")
            rec_svc.drive_backup_dir = ""
            rec_svc._started = True
            with (
                mock.patch.object(rec_svc, "_restart_capture_workers") as m_rec_restart,
                mock.patch.object(rec_svc, "_purge_orphaned_thumb_dirs") as m_rec_purge,
                mock.patch.object(rec_svc, "capture_bump_baseline") as m_rec_bump,
                mock.patch.object(rec_svc, "_trigger_preview_refresh_async") as m_rec_prev,
                mock.patch.object(
                    rec_svc,
                    "backfill_drive_clips",
                    side_effect=AssertionError("recorder leaked backfill_drive_clips"),
                ),
            ):
                rec_svc.reload_config_from_disk(
                    edited_keys={"cameras", "driveBackupDir", "bumpAlertNtfy"},
                    force=True,
                )
                time.sleep(0.15)
                m_rec_restart.assert_called_once()
                m_rec_purge.assert_called_once()
                m_rec_bump.assert_called()
                m_rec_prev.assert_called_once()

            clips_svc = ArmoryCamService(root_dir=root, voice_autostart=False, role="clips")
            clips_svc.drive_backup_dir = ""
            clips_svc._started = True
            with (
                mock.patch.object(clips_svc, "backfill_drive_clips") as m_cl_backfill,
                mock.patch.object(
                    clips_svc,
                    "_purge_orphaned_thumb_dirs",
                    side_effect=AssertionError("clips leaked _purge_orphaned_thumb_dirs"),
                ),
                mock.patch.object(
                    clips_svc,
                    "_trigger_preview_refresh_async",
                    side_effect=AssertionError("clips leaked _trigger_preview_refresh_async"),
                ),
            ):
                clips_svc.reload_config_from_disk(edited_keys={"driveBackupDir"}, force=True)
                time.sleep(0.15)
                m_cl_backfill.assert_called_once()

            hub_svc.thumb_store.close_all()
            rec_svc.thumb_store.close_all()
            clips_svc.thumb_store.close_all()

    def test_concurrent_partial_subkey_config_no_clobber_and_hub_idle_watch_disk_guard(self) -> None:
        from unittest import mock
        from armory_cam_server import ArmoryCamService

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            voice_svc = ArmoryCamService(root_dir=root, voice_autostart=False, role="voice")
            hub_svc = ArmoryCamService(root_dir=root, voice_autostart=False, role="hub")
            try:
                # Simulate delayed/dropped async /internal/config/reload between services during simultaneous sub-key edits:
                with (
                    mock.patch("armory_cam_server.MESH.fire_and_forget_post"),
                    mock.patch.object(hub_svc, "trigger_optiplex_config_backup_async"),
                ):
                    voice_svc.voice_cfg = voice_svc.voice.update_config({"wakeThreshold": 0.44})
                    voice_svc.save_config(only_keys={"voice"})
                    voice_svc.update_clicker_config({"longPressMs": 345}, sync_pod=False)

                    # Hub immediately patches different sub-keys inside "voice" and "clicker" BEFORE receiving async reload
                    hub_svc.update_config(
                        {
                            "voice": {"speakerReadback": False},
                            "clicker": {"sleepMin": 45},
                        }
                    )

                saved = json.loads((root / "config.json").read_text(encoding="utf-8"))
                self.assertAlmostEqual(float(saved["voice"]["wakeThreshold"]), 0.44, places=3)
                self.assertFalse(saved["voice"]["speakerReadback"])
                self.assertEqual(int(saved["clicker"]["longPressMs"]), 345)
                self.assertEqual(int(saved["clicker"]["sleepMin"]), 45)

                # Also verify Hub's display idle-watch workout guard honors active recorder sessions on disk
                # even when hub_svc.wallboard.workout_active and hub_svc.recording are False!
                self.assertFalse(hub_svc.wallboard.workout_active)
                self.assertFalse(hub_svc.recording)
                write_workout_runtime_state(root, recording=True, workout_active=False, mode="lift")
                hub_workout_active = bool(
                    hub_svc.wallboard.workout_active
                    or hub_svc.recording
                    or (hub_svc.role != "all" and is_workout_active_on_disk(hub_svc.root))
                )
                self.assertTrue(hub_workout_active)
            finally:
                voice_svc.thumb_store.close_all()
                hub_svc.thumb_store.close_all()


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

        p = _find_free_ports(9)
        cls.ports = {
            "gateway": p[0],
            "voice": p[1],
            "clips": p[2],
            "recorder": p[3],
            "hub": p[4],
            "legacy": p[5],
            "photo_vault": p[6],
            "shares": p[7],
            "supervisor": p[8],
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
            "ARMORY_SUPERVISOR_PORT": str(cls.ports["supervisor"]),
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
        if cls.sup_proc is not None:
            if cls.sup_proc.poll() is None:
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
            for pipe in (cls.sup_proc.stdout, cls.sup_proc.stderr):
                if pipe is not None:
                    try:
                        pipe.close()
                    except Exception:
                        pass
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

        # Capacitor APK, Tailscale CGNAT (100.64/10), *.ts.net, and *.home.arpa origins allowed
        cap_code, cap_hdrs, _ = _http_req(
            gw,
            "GET",
            "/api/ping",
            headers={"Origin": "capacitor://localhost"},
        )
        self.assertEqual(cap_code, 200)
        self.assertEqual(cap_hdrs.get("access-control-allow-origin"), "capacitor://localhost")

        for allowed_origin in (
            "http://100.77.163.101:8766",
            "https://optiplex.tail985e99.ts.net",
            "http://photos.home.arpa",
        ):
            ts_code, ts_hdrs, _ = _http_req(
                gw,
                "POST",
                "/api/photo-vault/search",
                body={"smart": "", "limit": 1},
                headers={"Origin": allowed_origin},
            )
            self.assertNotEqual(ts_code, 403, f"Tailscale/LAN origin rejected: {allowed_origin}")
            self.assertEqual(ts_hdrs.get("access-control-allow-origin"), allowed_origin)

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

    def test_06_all_services_arm_faulthandler_logs(self) -> None:
        gw = self.ports["gateway"]
        c_h, _, r_h = _http_req(gw, "GET", "/api/services/health")
        self.assertEqual(c_h, 200)
        doc = json.loads(r_h.decode("utf-8"))
        for svc_name, svc_info in doc["services"].items():
            self.assertTrue(
                svc_info.get("detail", {}).get("faulthandlerEnabled"),
                f"{svc_name} did not report faulthandlerEnabled=True: {svc_info}",
            )
            f_log = self.cam_root / "logs" / f"{svc_name}_fault.log"
            self.assertTrue(f_log.is_file(), f"Missing fault log for {svc_name}: {f_log}")
            self.assertIn(f"faulthandler armed for {svc_name}", f_log.read_text(encoding="utf-8", errors="replace"))

    def test_07_timeline_ram_ring_audio_and_isolated_compactor_flushes_voice_ram(self) -> None:
        from datetime import datetime
        import shutil

        ff_bin = r"C:\Users\davef\Tools\ffmpeg\bin\ffmpeg.exe"
        if not Path(ff_bin).is_file():
            ff_bin = shutil.which("ffmpeg") or ""
        if not ff_bin:
            self.skipTest("ffmpeg not available")

        gw = self.ports["gateway"]
        voice_p = self.ports["voice"]

        # Create a 2-segment workout session tape on disk whose audio lives ONLY in service_voice.py's RAM ring!
        base_sec = int(time.time()) - 18
        seg1_dt = datetime.fromtimestamp(base_sec)
        seg2_dt = datetime.fromtimestamp(base_sec + 2)
        sess_id = "ram_ring_workout_tl"
        sess_dir = self.cam_root / "tapes" / sess_id
        cam_dir = sess_dir / "rack_cam"
        cam_dir.mkdir(parents=True, exist_ok=True)
        (sess_dir / "session.json").write_text(
            json.dumps({"sessionId": sess_id, "name": "Upper 2 RAM Audio", "kind": "workout", "startedMs": base_sec * 1000}),
            encoding="utf-8",
        )
        for sdt in (seg1_dt, seg2_dt):
            seg_p = cam_dir / f"seg_{sdt.strftime('%Y%m%d_%H%M%S')}.ts"
            subprocess.run(
                [
                    ff_bin,
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc=size=160x120:rate=12",
                    "-t",
                    "2.0",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "ultrafast",
                    "-pix_fmt",
                    "yuv420p",
                    "-f",
                    "mpegts",
                    str(seg_p),
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=True,
            )

        # Ensure zero .m4a files exist on disk for this timestamp window before pushing RAM-ring PCM
        aud_root = self.cam_root / "audio_tapes"
        if aud_root.is_dir():
            shutil.rmtree(aud_root, ignore_errors=True)

        _http_req(
            voice_p,
            "POST",
            "/internal/voice/notify",
            body={"action": "pushTestPcm", "sr": 16000, "durationSec": 6.0, "endEpochSec": base_sec + 5.0},
        )

        # 1. Recorder /api/tape/timeline MUST detect hasAudio=True and workoutEvents[0].audioSource=='powerconf' from Voice RAM ring!
        c_tl, h_tl, raw_tl = _http_req(
            gw,
            "GET",
            f"/api/tape/timeline?sessionId={sess_id}&camera=Rack%20Cam",
        )
        self.assertEqual(c_tl, 200)
        self.assertEqual(h_tl.get("x-armory-service"), "recorder")
        tl_doc = json.loads(raw_tl.decode("utf-8"))
        self.assertTrue(tl_doc.get("hasAudio"), f"tape_timeline missed Voice RAM-ring audio: {tl_doc}")
        w_evs = tl_doc.get("workoutEvents") or []
        self.assertTrue(any(ev.get("sessionId") == sess_id and ev.get("audioSource") == "powerconf" for ev in w_evs), f"workoutEvents missed RAM audio: {w_evs}")

        # 2. Recorder /api/backup247/compact MUST flush service_voice.py's RAM ring to disk AND run in isolated child subprocess!
        raw_cam_dir = self.cam_root / "raw247" / "rack_cam"
        raw_cam_dir.mkdir(parents=True, exist_ok=True)
        raw_dt = datetime.fromtimestamp(base_sec - 120)
        raw_chunk = raw_cam_dir / f"raw_{raw_dt.strftime('%Y%m%d_%H%M%S')}.ts"
        shutil.copy2(cam_dir / f"seg_{seg1_dt.strftime('%Y%m%d_%H%M%S')}.ts", raw_chunk)
        closed_mtime = time.time() - 30.0
        os.utime(raw_chunk, (closed_mtime, closed_mtime))

        c_cmp, h_cmp, raw_cmp = _http_req(gw, "POST", "/api/backup247/compact", body={"date": "today"}, timeout=10.0)
        self.assertEqual(c_cmp, 200)
        self.assertEqual(h_cmp.get("x-armory-service"), "recorder")
        self.assertTrue(json.loads(raw_cmp.decode("utf-8")).get("started"))

        deadline = time.monotonic() + 30.0
        last_b247 = None
        while time.monotonic() < deadline:
            time.sleep(0.35)
            c_st, _, raw_st = _http_req(gw, "GET", "/api/backup247/status")
            self.assertEqual(c_st, 200)
            last_b247 = json.loads(raw_st.decode("utf-8"))
            if not last_b247.get("compacting") and isinstance(last_b247.get("lastRun"), dict):
                break
        self.assertIsNotNone(last_b247)
        self.assertFalse(last_b247.get("compacting"), f"Compactor child did not finish: {last_b247}")
        self.assertTrue((last_b247.get("lastRun") or {}).get("ok"), f"Compactor child failed: {last_b247}")
        self.assertGreaterEqual(int((last_b247.get("lastRun") or {}).get("chunksScanned") or 0), 1)
        self.assertEqual(int((last_b247.get("progress") or {}).get("pct") or 0), 100)

        flushed_m4as = list(aud_root.rglob("aud_*.m4a")) if aud_root.is_dir() else []
        self.assertGreaterEqual(len(flushed_m4as), 1, "POST /api/backup247/compact did not flush service_voice.py RAM audio to disk!")

    def test_08_restart_dvr_cli_workout_guard_zero_disruption_and_voice_ram_drain(self) -> None:
        if os.name != "nt":
            self.skipTest("PowerShell restart_dvr.ps1 test requires Windows")

        import shutil

        pwsh_bin = shutil.which("pwsh") or shutil.which("powershell") or "powershell.exe"
        restart_script = THIS_DIR.parents[1] / "scripts" / "restart_dvr.ps1"
        self.assertTrue(restart_script.is_file())

        gw = self.ports["gateway"]
        sup = self.ports["supervisor"]
        voice_p = self.ports["voice"]

        def _run_cli(*extra_args: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [
                    pwsh_bin,
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(restart_script),
                    "-CamRoot",
                    str(self.cam_root),
                    "-SupervisorPort",
                    str(sup),
                    "-GatewayPort",
                    str(gw),
                    *extra_args,
                ],
                capture_output=True,
                text=True,
                timeout=35,
            )

        def _pids() -> dict[str, int]:
            c, _, raw = _http_req(gw, "GET", "/api/services/health")
            self.assertEqual(c, 200)
            doc = json.loads(raw.decode("utf-8"))
            out = {"gateway": int(doc["gatewayPid"])}
            for k, v in doc["services"].items():
                out[k] = int(v["detail"]["pid"])
            return out

        pids_0 = _pids()

        # Start an active workout recording on recorder
        c_start, _, _ = _http_req(gw, "POST", "/api/session/start", body={"sessionId": "guard_test", "name": "Lower 2"})
        self.assertEqual(c_start, 200)

        try:
            # 1. Attempting to restart Tier-1 'clips' during active workout WITHOUT -Force MUST fail (exit 2)
            r_blocked = _run_cli("clips")
            self.assertEqual(r_blocked.returncode, 2, f"Expected exit 2 blocked by workout, got {r_blocked.returncode}: {r_blocked.stderr}\n{r_blocked.stdout}")
            self.assertIn("BLOCKED", r_blocked.stderr)
            pids_1 = _pids()
            self.assertEqual(pids_1["clips"], pids_0["clips"])
            self.assertEqual(pids_1["voice"], pids_0["voice"])
            self.assertEqual(pids_1["recorder"], pids_0["recorder"])

            # 2. Restarting Tier-3 'photo_vault' mid-workout WITHOUT -Force MUST succeed with zero disruption!
            r_pv = _run_cli("photo_vault")
            self.assertEqual(r_pv.returncode, 0, f"Tier-3 photo_vault restart failed mid-workout: {r_pv.stderr}\n{r_pv.stdout}")
            pids_2 = _pids()
            self.assertNotEqual(pids_2["photo_vault"], pids_0["photo_vault"])
            self.assertEqual(pids_2["voice"], pids_0["voice"])
            self.assertEqual(pids_2["recorder"], pids_0["recorder"])
            self.assertEqual(pids_2["clips"], pids_0["clips"])
            self.assertEqual(pids_2["hub"], pids_0["hub"])

            # 3. Restarting 'clips,hub' WITH -Force bounces ONLY clips & hub while voice & recorder stay 100% uninterrupted!
            r_force = _run_cli("clips,hub", "-Force")
            self.assertEqual(r_force.returncode, 0, f"Forced clips,hub restart failed: {r_force.stderr}\n{r_force.stdout}")
            pids_3 = _pids()
            self.assertNotEqual(pids_3["clips"], pids_0["clips"])
            self.assertNotEqual(pids_3["hub"], pids_0["hub"])
            self.assertEqual(pids_3["voice"], pids_0["voice"], "Voice PID changed during clips,hub restart!")
            self.assertEqual(pids_3["recorder"], pids_0["recorder"], "Recorder PID changed during clips,hub restart!")

            # Verify recorder session remained continuously active
            c_rec, _, raw_rec = _http_req(self.ports["recorder"], "GET", "/internal/recorder/state")
            self.assertEqual(c_rec, 200)
            self.assertTrue(json.loads(raw_rec.decode("utf-8")).get("recording"))
        finally:
            _http_req(gw, "POST", "/api/session/stop", body={"sessionId": "guard_test"})

        # 4. Once workout is stopped, restarting 'voice' WITHOUT -Force succeeds AND drains/flushes RAM audio to disk first!
        ff_bin = r"C:\Users\davef\Tools\ffmpeg\bin\ffmpeg.exe"
        has_ff = Path(ff_bin).is_file() or bool(shutil.which("ffmpeg"))
        drain_sec = int(time.time()) - 45
        if has_ff:
            _http_req(
                voice_p,
                "POST",
                "/internal/voice/notify",
                body={"action": "pushTestPcm", "sr": 16000, "durationSec": 4.0, "endEpochSec": drain_sec + 4.0},
            )

        r_vx = _run_cli("voice")
        self.assertEqual(r_vx.returncode, 0, f"Post-workout voice restart failed: {r_vx.stderr}\n{r_vx.stdout}")
        pids_4 = _pids()
        self.assertNotEqual(pids_4["voice"], pids_0["voice"])
        self.assertEqual(pids_4["recorder"], pids_0["recorder"])

        if has_ff:
            c_av, _, raw_av = _http_req(
                gw,
                "GET",
                f"/api/audio/availability?startMs={drain_sec * 1000}&endMs={(drain_sec + 4) * 1000}",
            )
            self.assertEqual(c_av, 200)
            self.assertTrue(
                json.loads(raw_av.decode("utf-8")).get("available"),
                "Voice prepare-shutdown did not flush live RAM audio before restart!",
            )

    def test_09_armed_clip_live_phone_sse_commit_done_and_clip_that_session_sync(self) -> None:
        from datetime import datetime
        import shutil

        gw = self.ports["gateway"]
        rec_p = self.ports["recorder"]

        # 1. With a live phone /api/voice/events SSE listener + active workout context + armed server clip,
        #    "Hey Jarvis, done" MUST NOT be hijacked by Hub (where hub.voice.sse_clients == 0), and MUST
        #    stream over SSE to the phone app so the set checks off!
        _http_req(gw, "POST", "/api/voice/config", body={"wakeWord": "hey jarvis"})
        _http_req(gw, "POST", "/api/voice/context", body={"active": True, "exercises": [{"id": "sq", "name": "Squat"}]})

        sse_conn = http.client.HTTPConnection("127.0.0.1", gw, timeout=5.0)
        try:
            sse_conn.request("GET", "/api/voice/events")
            sse_resp = sse_conn.getresponse()
            self.assertEqual(sse_resp.status, 200)
            # Drain initial SSE hello/status frame
            first_ln = sse_resp.readline().decode("utf-8", errors="replace")
            self.assertTrue(first_ln.startswith(("data:", "event:", ":")))

            # Arm server clip via voice -> writes server_armed_clip.json on Clips
            c_arm, _, raw_arm = _http_req(
                gw,
                "POST",
                "/api/voice/inject",
                body={"transcript": "Hey Jarvis, record rack cam", "fromOww": True},
            )
            self.assertEqual(c_arm, 200)
            self.assertTrue((self.cam_root / "server_armed_clip.json").is_file())

            # Inject "Hey Jarvis, done" while phone SSE session is live -> must pass through (localHandled == False)
            c_done, _, raw_done = _http_req(
                gw,
                "POST",
                "/api/voice/inject",
                body={"transcript": "Hey Jarvis, done", "fromOww": True},
            )
            self.assertEqual(c_done, 200)
            done_entry = json.loads(raw_done.decode("utf-8")).get("entry", {})
            self.assertFalse(
                done_entry.get("localHandled"),
                f"Hub hijacked 'Hey Jarvis, done' during live phone SSE session: {done_entry}",
            )
            # Armed clip file must remain intact for phone / 4s fallback on Clips (not prematurely deleted by Hub!)
            self.assertTrue((self.cam_root / "server_armed_clip.json").is_file())

            # Verify the phone SSE stream actually receives the "Hey Jarvis, done" transcript event!
            saw_done_sse = False
            sse_deadline = time.monotonic() + 3.0
            while time.monotonic() < sse_deadline:
                ln = sse_resp.readline().decode("utf-8", errors="replace")
                if not ln:
                    break
                if "done" in ln.lower() and "transcript" in ln.lower():
                    saw_done_sse = True
                    break
            self.assertTrue(saw_done_sse, "Phone /api/voice/events SSE stream did not receive 'Hey Jarvis, done'!")
        finally:
            sse_conn.close()
            _http_req(gw, "POST", "/api/voice/context", body={"active": False})
            (self.cam_root / "server_armed_clip.json").unlink(missing_ok=True)

        # 2. On production motionRecord247=False, arming a guest server clip wakes Recorder on-demand camera demand!
        _http_req(gw, "POST", "/api/config", body={"motionRecord247": False})
        try:
            _http_req(
                gw,
                "POST",
                "/api/voice/inject",
                body={"transcript": "Hey Jarvis, guest record rack cam", "fromOww": True},
            )
            time.sleep(0.25)
            _, _, raw_rec_st = _http_req(rec_p, "GET", "/internal/recorder/state")
            rec_cams = json.loads(raw_rec_st.decode("utf-8")).get("cameras") or []
            rack_info = next((c for c in rec_cams if c.get("slug") == "rack_cam"), {})
            self.assertFalse(
                rack_info.get("standby", True),
                f"Recorder left Rack Cam in standby when server clip was armed under motionRecord247=False: {rack_info}",
            )
        finally:
            (self.cam_root / "server_armed_clip.json").unlink(missing_ok=True)
            _http_req(gw, "POST", "/api/config", body={"motionRecord247": True})

        # 3. Active workout session on Recorder + "Hey Jarvis, clip that" on Voice -> Clips MUST sync
        #    activeSessionId & activeSessionName from Recorder instead of falling back to motion_YYYY-MM-DD / Gym Clip!
        ff_bin = r"C:\Users\davef\Tools\ffmpeg\bin\ffmpeg.exe"
        if not Path(ff_bin).is_file():
            ff_bin = shutil.which("ffmpeg") or ""
        if not ff_bin:
            return

        now_sec = int(time.time()) - 4
        seg_dt = datetime.fromtimestamp(now_sec)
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
                "testsrc=size=160x120:rate=12",
                "-t",
                "3.5",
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

        _http_req(gw, "POST", "/api/session/start", body={"sessionId": "clip_that_sync_sid", "name": "Heavy Bench"})
        try:
            c_ct, _, raw_ct = _http_req(
                gw,
                "POST",
                "/api/voice/inject",
                body={"transcript": "Hey Jarvis, clip that", "fromOww": True},
                timeout=20.0,
            )
            self.assertEqual(c_ct, 200)
            ct_entry = json.loads(raw_ct.decode("utf-8")).get("entry", {})
            self.assertTrue(ct_entry.get("localHandled"), f"'clip that' not handled locally: {ct_entry}")

            _, _, raw_clips = _http_req(gw, "GET", "/api/clips?sessionId=clip_that_sync_sid")
            sess_clips = json.loads(raw_clips.decode("utf-8")).get("clips") or []
            self.assertGreaterEqual(
                len(sess_clips),
                1,
                f"'Hey Jarvis, clip that' did not tag clip with active Recorder sessionId 'clip_that_sync_sid': {sess_clips}",
            )
            self.assertEqual(sess_clips[0].get("exName"), "Heavy Bench")
        finally:
            _http_req(gw, "POST", "/api/session/stop", body={"sessionId": "clip_that_sync_sid"})


class TestLauncherCrashRecoveryAndMutex(unittest.TestCase):
    def test_launcher_os_mutex_supervisor_crash_recovery_and_clean_stop(self) -> None:
        if os.name != "nt":
            self.skipTest("Windows PowerShell launcher test")

        import shutil

        pwsh_bin = shutil.which("pwsh") or shutil.which("powershell") or "powershell.exe"
        launcher_ps1 = THIS_DIR / "start_armory_cam.ps1"
        restart_ps1 = THIS_DIR.parents[1] / "scripts" / "restart_dvr.ps1"

        with tempfile.TemporaryDirectory() as td:
            cam_root = Path(td) / "LauncherCam"
            cam_root.mkdir(parents=True, exist_ok=True)
            ports = _find_free_ports(3)
            gw_port, shares_port, sup_port = ports[0], ports[1], ports[2]

            env = {
                **os.environ,
                "ARMORY_CAM_ROOT": str(cam_root),
                "ARMORY_GATEWAY_HOST": "127.0.0.1",
                "ARMORY_GATEWAY_PORT": str(gw_port),
                "ARMORY_SHARES_PORT": str(shares_port),
                "ARMORY_SUPERVISOR_PORT": str(sup_port),
                "ARMORY_LOW_TIER_DELAY_MS": "0",
                "ARMORY_DISABLED_SERVICES": "recorder,voice,hub,clips,legacy,photo_vault",
                "ARMORY_PYTHON_BIN": sys.executable,
            }

            p1 = subprocess.Popen(
                [pwsh_bin, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(launcher_ps1)],
                cwd=str(THIS_DIR),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                # 1. Wait for supervisor control server & shares worker to come online
                sup_pid_1 = 0
                deadline = time.monotonic() + 15.0
                while time.monotonic() < deadline:
                    try:
                        c, _, raw = _http_req(sup_port, "GET", "/internal/supervisor/status", timeout=1.5)
                        if c == 200:
                            doc = json.loads(raw.decode("utf-8"))
                            if doc.get("workers", {}).get("shares", {}).get("pid"):
                                sup_pid_1 = int(doc["supervisorPid"])
                                break
                    except Exception:
                        pass
                    time.sleep(0.25)
                self.assertGreater(sup_pid_1, 0, "Launcher did not start supervisor within 15s")

                # 2. Simultaneous second launch MUST exit 0 immediately via OS named mutex without disturbing sup_pid_1!
                p_dup = subprocess.run(
                    [pwsh_bin, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(launcher_ps1)],
                    cwd=str(THIS_DIR),
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=8,
                )
                self.assertEqual(p_dup.returncode, 0)
                c_chk, _, raw_chk = _http_req(sup_port, "GET", "/internal/supervisor/status", timeout=1.5)
                self.assertEqual(c_chk, 200)
                self.assertEqual(int(json.loads(raw_chk.decode("utf-8"))["supervisorPid"]), sup_pid_1)

                # 3. Hard-kill armory_supervisor.mjs -> start_armory_cam.ps1 while($true) loop MUST respawn a new supervisor PID!
                subprocess.run(
                    ["taskkill.exe", "/PID", str(sup_pid_1), "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                sup_pid_2 = 0
                deadline_2 = time.monotonic() + 14.0
                while time.monotonic() < deadline_2:
                    time.sleep(0.35)
                    try:
                        c2, _, raw2 = _http_req(sup_port, "GET", "/internal/supervisor/status", timeout=1.5)
                        if c2 == 200:
                            doc2 = json.loads(raw2.decode("utf-8"))
                            cand = int(doc2.get("supervisorPid") or 0)
                            if cand > 0 and cand != sup_pid_1:
                                sup_pid_2 = cand
                                break
                    except Exception:
                        pass
                self.assertGreater(sup_pid_2, 0, "start_armory_cam.ps1 did not respawn supervisor after hard kill!")
                self.assertIsNone(p1.poll(), "Launcher exited instead of supervising crash recovery!")

                # 4. Hard-kill sup_pid_2 AND immediately invoke restart_dvr.ps1 -Stop DURING the launcher's crash-backoff
                #    window (:8771 offline while Local\ArmoryCamLauncher_<sha256> mutex is still held by p1)!
                #    -Stop MUST NOT delete supervisor.stop prematurely after 350ms; it must wait until p1 exits 0 & releases mutex!
                subprocess.run(
                    ["taskkill.exe", "/PID", str(sup_pid_2), "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                r_stop = subprocess.run(
                    [
                        pwsh_bin,
                        "-NoProfile",
                        "-ExecutionPolicy",
                        "Bypass",
                        "-File",
                        str(restart_ps1),
                        "-Stop",
                        "-CamRoot",
                        str(cam_root),
                        "-SupervisorPort",
                        str(sup_port),
                        "-GatewayPort",
                        str(gw_port),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
                self.assertEqual(r_stop.returncode, 0, f"restart_dvr.ps1 -Stop during backoff failed: {r_stop.stderr}\n{r_stop.stdout}")
                p1_rc = p1.wait(timeout=8)
                self.assertEqual(p1_rc, 0)
                time.sleep(0.6)
                with self.assertRaises(Exception):
                    _http_req(sup_port, "GET", "/internal/supervisor/status", timeout=0.6)
            finally:
                if p1.poll() is None:
                    subprocess.run(
                        ["taskkill.exe", "/PID", str(p1.pid), "/T", "/F"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                for pipe in (p1.stdout, p1.stderr):
                    if pipe is not None:
                        try:
                            pipe.close()
                        except Exception:
                            pass


if __name__ == "__main__":
    unittest.main()
