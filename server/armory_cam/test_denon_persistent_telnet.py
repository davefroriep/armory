"""Unit & real-loopback socket tests for DenonAvrClient persistent Telnet daemon and fast volume lane."""

from __future__ import annotations

import socket
import threading
import time
import unittest
from pathlib import Path
import tempfile

from house_audio import DenonAvrClient, HouseAudioConfig
from armory_cam_server import ArmoryCamService, create_app


class FakeDenonTelnetServer:
    """Minimal Denon AVR-3313CI Telnet protocol server enforcing single-client connection semantics."""

    def __init__(self) -> None:
        self._srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._srv.bind(("127.0.0.1", 0))
        self._srv.listen(4)
        self.port = int(self._srv.getsockname()[1])
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._clients: list[socket.socket] = []
        self.total_accepts = 0
        self.active_clients = 0
        self.max_concurrent_clients = 0
        self.received_cmds: list[str] = []
        self.power = "ON"
        self.inp = "MPLAY"
        self.vol_code = "60"  # Vol 60 (-20.0 dB)
        self.mvmax_code = "80"
        self.muted = False
        self.surround = "MSDOLBY DIGITAL"
        self._thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._thread.start()

    def _accept_loop(self) -> None:
        self._srv.settimeout(0.15)
        while not self._stop.is_set():
            try:
                conn, _ = self._srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with self._lock:
                self.total_accepts += 1
                self.active_clients += 1
                self.max_concurrent_clients = max(self.max_concurrent_clients, self.active_clients)
                self._clients.append(conn)
            threading.Thread(target=self._client_loop, args=(conn,), daemon=True).start()

    def _send_tok(self, conn: socket.socket, tok: str) -> None:
        try:
            conn.sendall((tok + "\r").encode("ascii"))
        except OSError:
            pass

    def push_unsolicited(self, tok: str) -> None:
        with self._lock:
            conns = list(self._clients)
        for c in conns:
            self._send_tok(c, tok)

    def drop_all_clients(self) -> None:
        with self._lock:
            conns = list(self._clients)
        for c in conns:
            try:
                c.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                c.close()
            except OSError:
                pass

    def _client_loop(self, conn: socket.socket) -> None:
        conn.settimeout(0.2)
        buf = ""
        try:
            while not self._stop.is_set():
                try:
                    data = conn.recv(4096)
                except socket.timeout:
                    continue
                except OSError:
                    break
                if not data:
                    break
                buf += data.decode("ascii", errors="replace")
                while "\r" in buf:
                    raw_cmd, buf = buf.split("\r", 1)
                    cmd = raw_cmd.strip().upper()
                    if not cmd:
                        continue
                    with self._lock:
                        self.received_cmds.append(cmd)
                        if cmd == "PW?":
                            self._send_tok(conn, "PWON" if self.power == "ON" else "PWSTANDBY")
                        elif cmd == "SI?":
                            self._send_tok(conn, f"SI{self.inp}")
                        elif cmd == "MV?":
                            self._send_tok(conn, f"MV{self.vol_code}")
                            self._send_tok(conn, f"MVMAX {self.mvmax_code}")
                        elif cmd == "MU?":
                            self._send_tok(conn, "MUON" if self.muted else "MUOFF")
                        elif cmd == "MS?":
                            self._send_tok(conn, self.surround)
                            self._send_tok(conn, "PSDCO LOW")
                            self._send_tok(conn, "PSTONE CTRL ON")
                            self._send_tok(conn, "PSBAS 50")
                            self._send_tok(conn, "PSTRE 54")
                        elif cmd == "PSMODE: ?":
                            self._send_tok(conn, "PSMODE:CINEMA")
                        elif cmd == "PSCINEMA EQ. ?":
                            self._send_tok(conn, "PSCINEMA EQ.OFF")
                        elif cmd == "CV?":
                            for ch, v in (("CVFL", "50"), ("CVFR", "50"), ("CVC", "535"), ("CVSL", "50"), ("CVSR", "50")):
                                self._send_tok(conn, f"{ch} {v}")
                        elif cmd.startswith("MV") and cmd[2:].isdigit():
                            self.vol_code = cmd[2:]
                            self._send_tok(conn, f"MV{self.vol_code}")
                        elif cmd in ("MUON", "MUOFF"):
                            self.muted = (cmd == "MUON")
                            self._send_tok(conn, cmd)
                        elif cmd in ("PWON", "PWSTANDBY"):
                            self.power = "ON" if cmd == "PWON" else "STANDBY"
                            self._send_tok(conn, cmd)
                        elif cmd.startswith("MS"):
                            self.surround = cmd
                            self._send_tok(conn, cmd)
        finally:
            with self._lock:
                if conn in self._clients:
                    self._clients.remove(conn)
                self.active_clients = max(0, self.active_clients - 1)
            try:
                conn.close()
            except OSError:
                pass

    def close(self) -> None:
        self._stop.set()
        self.drop_all_clients()
        try:
            self._srv.close()
        except OSError:
            pass
        self._thread.join(timeout=1.0)


class PersistentDenonTelnetTests(unittest.TestCase):
    def setUp(self) -> None:
        self.srv = FakeDenonTelnetServer()
        self.cfg = HouseAudioConfig(denon_enabled=True, denon_host="127.0.0.1", denon_port=80)
        self.client = DenonAvrClient(
            lambda: self.cfg,
            allow_network=True,
            telnet_port=self.srv.port,
        )
        self.assertTrue(self.client.start_telnet_daemon())
        # Wait up to 2s for initial bootstrap hydration
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            info = self.client.get_telnet_daemon_info()
            if info["connected"] and info["hydrated"]:
                st = self.client.get_live_remote_state(force=False)
                if st.get("ok") and st.get("volumeAbs") == 60.0:
                    break
            time.sleep(0.02)

    def tearDown(self) -> None:
        self.client.stop_telnet_daemon()
        self.srv.close()

    def test_bootstrap_ram_hit_and_unsolicited_push(self) -> None:
        st0 = self.client.get_live_remote_state(force=False)
        self.assertTrue(st0["ok"])
        self.assertEqual(st0["power"], "ON")
        self.assertEqual(st0["volumeAbs"], 60.0)
        self.assertEqual(st0["activePreset"], "treadmill")
        self.assertEqual(self.srv.total_accepts, 1)

        # Unsolicited AVR push (e.g. physical front dial or IR remote) updates RAM immediately
        self.srv.push_unsolicited("MV545")
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            st1 = self.client.get_live_remote_state(force=False)
            if st1.get("volumeAbs") == 54.5:
                break
            time.sleep(0.01)
        self.assertEqual(self.client.get_live_remote_state(force=False)["volumeAbs"], 54.5)
        self.assertEqual(self.client.get_status()["volumeAbs"], 54.5)
        # Still single socket — zero extra accepts!
        self.assertEqual(self.srv.total_accepts, 1)

    def test_rapid_volume_burst_stays_fast_and_single_socket(self) -> None:
        t0 = time.perf_counter()
        for target in (57.0, 54.0, 51.0, 48.0, 45.0, 42.0):
            res = self.client.fast_set_volume_abs(target)
            self.assertTrue(res["ok"])
            self.assertEqual(res["via"], "telnet_persistent")
            self.assertTrue(res["confirmed"])
            self.assertEqual(res["volumeAbs"], target)
        dt_ms = (time.perf_counter() - t0) * 1000.0
        self.assertLess(dt_ms, 500.0, f"6 rapid volume changes took too long: {dt_ms:.1f} ms")
        self.assertEqual(self.srv.max_concurrent_clients, 1)
        self.assertEqual(self.srv.total_accepts, 1)

        # Relative step from live RAM state
        step_res = self.client.fast_step_volume_abs(-3.0)
        self.assertTrue(step_res["ok"])
        self.assertEqual(step_res["volumeAbs"], 39.0)

        # Fast mute / unmute
        m1 = self.client.fast_set_mute(True)
        self.assertTrue(m1["ok"] and m1["muted"] is True)
        m2 = self.client.fast_set_mute(False)
        self.assertTrue(m2["ok"] and m2["muted"] is False)
        self.assertEqual(self.srv.total_accepts, 1)

    def test_preset_switch_reuses_same_socket_and_reconnects_after_drop(self) -> None:
        # Multi-command preset switch must reuse the single persistent socket (never open a 2nd!)
        p_res = self.client.apply_audio_preset("music_5ch", blast_guard=False)
        self.assertTrue(p_res["ok"])
        self.assertEqual(self.srv.max_concurrent_clients, 1)
        self.assertEqual(self.srv.total_accepts, 1)

        # Simulate Denon dropping the socket -> daemon must self-heal and reconnect cleanly
        self.srv.drop_all_clients()
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            info = self.client.get_telnet_daemon_info()
            if self.srv.total_accepts >= 2 and info["connected"] and info["hydrated"]:
                break
            time.sleep(0.05)
        self.assertGreaterEqual(self.srv.total_accepts, 2)
        self.assertTrue(self.client.is_telnet_daemon_connected())
        res = self.client.fast_set_volume_abs(58.0)
        self.assertTrue(res["ok"])
        self.assertEqual(res["volumeAbs"], 58.0)

    def test_api_audio_vol_endpoint(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            svc = ArmoryCamService(root_dir=Path(td), voice_autostart=False, role="hub")
            svc.house_audio.denon = self.client
            app = create_app(svc)
            tc = app.test_client()

            r_get = tc.get("/api/audio/vol")
            self.assertEqual(r_get.status_code, 200)
            d_get = r_get.get_json()
            self.assertTrue(d_get["ok"])
            self.assertEqual(d_get["volumeAbs"], 60.0)
            self.assertTrue(d_get["telnet"]["connected"])

            r_post = tc.post("/api/audio/vol", json={"delta": -3})
            self.assertEqual(r_post.status_code, 200)
            d_post = r_post.get_json()
            self.assertTrue(d_post["ok"])
            self.assertEqual(d_post["volumeAbs"], 57.0)
            self.assertEqual(d_post["via"], "telnet_persistent")

            r_set = tc.post("/api/audio/vol", json={"value": 52.5})
            self.assertEqual(r_set.status_code, 200)
            self.assertEqual(r_set.get_json()["volumeAbs"], 52.5)


if __name__ == "__main__":
    unittest.main()
