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
