"""Live status monitor & dedicated ESP32 bridge for Tread, Spin, and Air cardio nodes."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import re
import subprocess
import threading
import time
from typing import Any, Callable
import urllib.request

TREAD_DEFAULT_IP = "192.168.1.9"
TREAD_MAC = "58-e6-c5-19-b7-b4"

AIR_DEFAULT_IP = "192.168.1.240"
AIR_MAC = "58-e6-c5-19-a6-84"

SPIN_BLE_NAME = "SS2K_Tuner"
SPIN_BLE_MAC = "6C:C8:40:64:75:CA"
SPIN_WIFI_MAC = "6c-c8-40-64-75-c8"

NUS_SERVICE_UUID = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
NUS_RX_UUID = "6e400002-b5a3-f393-e0a9-e50e24dcca9e"
NUS_TX_UUID = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"

_ARP_LINE_RE = re.compile(r"^\s*(192\.168\.1\.\d+)\s+([0-9a-fA-F:-]{17})\s+", re.M)


def _norm_mac(mac: str) -> str:
    return re.sub(r"[^0-9a-f]", "", str(mac or "").lower())


def parse_arp_table(raw_text: str) -> dict[str, str]:
    """Return mapping of normalized 12-hex MAC -> IPv4 string from `arp -a` output."""
    out: dict[str, str] = {}
    for m in _ARP_LINE_RE.finditer(raw_text or ""):
        ip = m.group(1)
        mac = _norm_mac(m.group(2))
        if len(mac) == 12:
            out[mac] = ip
    return out


def _read_arp_mac_map() -> dict[str, str]:
    try:
        res = subprocess.run(
            ["arp", "-a"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=2.5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return parse_arp_table(res.stdout)
    except Exception:
        return {}


def _http_get_json(url: str, timeout: float = 2.0) -> dict[str, Any]:
    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            req = urllib.request.Request(url, headers={"Connection": "close", "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError("Expected JSON object")
            return data
        except ConnectionResetError as exc:
            last_exc = exc
            if attempt == 0:
                time.sleep(0.25)
                continue
            raise
    assert last_exc is not None
    raise last_exc


def _http_get_text(url: str, timeout: float = 1.4) -> str:
    req = urllib.request.Request(url, headers={"Connection": "close"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(2048).decode("utf-8", errors="replace")


def _ble_passive_scan_sync(timeout: float = 3.0) -> dict[str, Any] | None:
    """Passive non-connecting BLE scan for SS2K_Tuner. Returns {'address','name','rssi'} or None."""
    from bleak import BleakScanner

    target_mac = _norm_mac(SPIN_BLE_MAC)

    async def _scan() -> dict[str, Any] | None:
        found = await BleakScanner.discover(timeout=timeout, return_adv=True)
        for dev, adv in found.values():
            name = (getattr(dev, "name", None) or getattr(adv, "local_name", None) or "").strip()
            addr = str(getattr(dev, "address", "") or "")
            if name == SPIN_BLE_NAME or _norm_mac(addr) == target_mac:
                rssi = getattr(adv, "rssi", None)
                if rssi is None:
                    rssi = getattr(dev, "rssi", None)
                return {"address": addr or SPIN_BLE_MAC, "name": name or SPIN_BLE_NAME, "rssi": rssi}
        return None

    return asyncio.run(_scan())


def _ble_probe_telemetry_sync(timeout: float = 8.0) -> dict[str, Any]:
    """Short-lived BLE GATT connect to read 1 JSON telemetry packet and immediately disconnect."""
    from bleak import BleakClient

    async def _run() -> dict[str, Any]:
        buf = bytearray()
        got: dict[str, Any] | None = None
        evt = asyncio.Event()

        def on_tx(_char: Any, data: bytearray) -> None:
            nonlocal got
            buf.extend(data)
            while b"\n" in buf:
                idx = buf.index(b"\n")
                line = bytes(buf[:idx]).decode("utf-8", errors="replace").strip()
                del buf[: idx + 1]
                if line.startswith("{") and line.endswith("}"):
                    try:
                        parsed = json.loads(line)
                        if isinstance(parsed, dict):
                            got = parsed
                            evt.set()
                            return
                    except Exception:
                        pass

        async with BleakClient(SPIN_BLE_MAC, timeout=timeout) as client:
            await client.start_notify(NUS_TX_UUID, on_tx)
            try:
                await asyncio.wait_for(evt.wait(), timeout=3.5)
            finally:
                try:
                    await client.stop_notify(NUS_TX_UUID)
                except Exception:
                    pass
        if got is None:
            raise TimeoutError("Connected to SS2K_Tuner but received no telemetry line within 3.5s")
        return got

    return asyncio.run(_run())


def _ble_send_cmd_sync(cmd: str, timeout: float = 8.0) -> dict[str, Any] | None:
    """Short-lived BLE GATT connect to write a command and optionally read 1 telemetry frame."""
    from bleak import BleakClient

    expect_telem = cmd not in ("REBOOT", "OTA_MODE")

    async def _run() -> dict[str, Any] | None:
        buf = bytearray()
        got: dict[str, Any] | None = None
        evt = asyncio.Event()

        def on_tx(_char: Any, data: bytearray) -> None:
            nonlocal got
            buf.extend(data)
            while b"\n" in buf:
                idx = buf.index(b"\n")
                line = bytes(buf[:idx]).decode("utf-8", errors="replace").strip()
                del buf[: idx + 1]
                if line.startswith("{") and line.endswith("}"):
                    try:
                        parsed = json.loads(line)
                        if isinstance(parsed, dict):
                            got = parsed
                            evt.set()
                            return
                    except Exception:
                        pass

        async with BleakClient(SPIN_BLE_MAC, timeout=timeout) as client:
            if expect_telem:
                await client.start_notify(NUS_TX_UUID, on_tx)
            await client.write_gatt_char(NUS_RX_UUID, (cmd + "\n").encode("utf-8"), response=False)
            if expect_telem:
                try:
                    await asyncio.wait_for(evt.wait(), timeout=2.5)
                except asyncio.TimeoutError:
                    pass
                try:
                    await client.stop_notify(NUS_TX_UUID)
                except Exception:
                    pass
            else:
                await asyncio.sleep(0.25)
        return got

    return asyncio.run(_run())


def validate_spin_command(raw_cmd: str) -> str:
    """Validate and normalize an SS2K NUS command against a strict safe allowlist."""
    cmd = str(raw_cmd or "").strip().upper()
    if cmd in ("STOP", "UNWEDGE", "REBOOT", "OTA_MODE"):
        return cmd
    if cmd.startswith("SET_LEVEL:"):
        val = int(cmd.split(":", 1)[1])
        if 3 <= val <= 85:
            return f"SET_LEVEL:{val}"
        raise ValueError("SET_LEVEL must be 3..85")
    if cmd.startswith("SET_MODE:"):
        val = int(cmd.split(":", 1)[1])
        if val in (0, 1):
            return f"SET_MODE:{val}"
        raise ValueError("SET_MODE must be 0 or 1")
    if cmd.startswith("SET_WATTS:"):
        val = int(cmd.split(":", 1)[1])
        if 0 <= val <= 800:
            return f"SET_WATTS:{val}"
        raise ValueError("SET_WATTS must be 0..800")
    raise ValueError(f"Unsupported SS2K command: {cmd or '(empty)'}")


class CardioNodesMonitor:
    """Background monitor + on-demand Spin BLE bridge for Tread, Spin, and Air ESP32s."""

    def __init__(
        self,
        *,
        allow_network: bool = True,
        wallboard_state_fn: Callable[[], dict[str, Any]] | None = None,
        http_get_json_fn: Callable[[str, float], dict[str, Any]] | None = None,
        http_get_text_fn: Callable[[str, float], str] | None = None,
        arp_map_fn: Callable[[], dict[str, str]] | None = None,
        ble_scan_fn: Callable[[float], dict[str, Any] | None] | None = None,
        ble_probe_fn: Callable[[float], dict[str, Any]] | None = None,
        ble_cmd_fn: Callable[[str, float], dict[str, Any] | None] | None = None,
        http_poll_sec: float = 10.0,
        spin_poll_sec: float = 25.0,
    ) -> None:
        self._allow_network = bool(allow_network)
        self._wallboard_state_fn = wallboard_state_fn
        self._http_get_json = http_get_json_fn or _http_get_json
        self._http_get_text = http_get_text_fn or _http_get_text
        self._arp_map = arp_map_fn or _read_arp_mac_map
        self._ble_scan = ble_scan_fn or _ble_passive_scan_sync
        self._ble_probe = ble_probe_fn or _ble_probe_telemetry_sync
        self._ble_cmd = ble_cmd_fn or _ble_send_cmd_sync
        self._http_poll_sec = max(2.0, float(http_poll_sec))
        self._spin_poll_sec = max(5.0, float(spin_poll_sec))

        self._lock = threading.RLock()
        self._ble_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: threading.Thread | None = None

        self._checked_at_ms: int = 0
        self._miss_counts: dict[str, int] = {"tread": 0, "spin": 0, "air": 0}
        self._spin_ota_requested_ms: int = 0
        self._spin_cached_ota_ip: str | None = None
        self._nodes: dict[str, dict[str, Any]] = {
            "tread": {
                "id": "tread",
                "label": "Tread",
                "online": False,
                "state": "checking",
                "url": f"http://{TREAD_DEFAULT_IP}/",
                "ip": TREAD_DEFAULT_IP,
                "mac": TREAD_MAC,
                "transport": "wifi",
                "bleConnected": False,
                "rssi": None,
                "uptimeSec": None,
                "summary": "Checking…",
                "detail": f"Horizon T101 Pod · http://{TREAD_DEFAULT_IP}/",
                "lastSeenMs": 0,
                "telemetry": None,
            },
            "spin": {
                "id": "spin",
                "label": "Spin",
                "online": False,
                "state": "checking",
                "url": "/spin",
                "ip": None,
                "otaUrl": None,
                "mac": SPIN_BLE_MAC,
                "wifiMac": SPIN_WIFI_MAC,
                "transport": "ble",
                "bleConnected": False,
                "rssi": None,
                "summary": "Checking…",
                "detail": f"SS2K_Tuner ({SPIN_BLE_MAC}) · BLE passive scan",
                "lastSeenMs": 0,
                "lastProbe": None,
            },
            "air": {
                "id": "air",
                "label": "Air",
                "online": False,
                "state": "checking",
                "url": f"http://{AIR_DEFAULT_IP}/",
                "ip": AIR_DEFAULT_IP,
                "mac": AIR_MAC,
                "transport": "wifi",
                "bleConnected": False,
                "bleSleeping": False,
                "uptimeSec": None,
                "summary": "Checking…",
                "detail": f"AssaultBike · http://{AIR_DEFAULT_IP}/",
                "lastSeenMs": 0,
                "telemetry": None,
            },
        }

    def start(self) -> None:
        if not self._allow_network:
            return
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._loop, name="cardio-nodes-mon", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
        t = self._thread
        if t and t.is_alive():
            t.join(timeout=1.5)

    def status_dict(self) -> dict[str, Any]:
        with self._lock:
            return {
                "checkedAtMs": self._checked_at_ms,
                "nodes": {k: dict(v) for k, v in self._nodes.items()},
            }

    def _loop(self) -> None:
        last_http = 0.0
        last_spin = 0.0
        while not self._stop_event.is_set():
            now = time.monotonic()
            do_http = (now - last_http) >= self._http_poll_sec or last_http == 0.0
            do_spin = (now - last_spin) >= self._spin_poll_sec or last_spin == 0.0
            if do_http or do_spin:
                try:
                    self._run_probes(http=do_http, spin=do_spin, strict=False)
                except Exception:
                    pass
                if do_http:
                    last_http = time.monotonic()
                if do_spin:
                    last_spin = time.monotonic()
            self._wake_event.wait(timeout=1.0)
            self._wake_event.clear()

    def refresh_now(self) -> dict[str, Any]:
        self._run_probes(http=True, spin=True, strict=True)
        return self.status_dict()

    def _run_probes(self, *, http: bool, spin: bool, strict: bool) -> None:
        with ThreadPoolExecutor(max_workers=3) as pool:
            futs = []
            if http:
                futs.append(pool.submit(self._probe_http_node, "tread", strict))
                futs.append(pool.submit(self._probe_http_node, "air", strict))
            if spin:
                futs.append(pool.submit(self._probe_spin_node, strict))
            for f in futs:
                try:
                    f.result()
                except Exception:
                    pass
        with self._lock:
            self._checked_at_ms = int(time.time() * 1000)

    def _probe_http_node(self, node_id: str, strict: bool) -> None:
        with self._lock:
            cur = dict(self._nodes[node_id])
        ip = str(cur.get("ip") or (TREAD_DEFAULT_IP if node_id == "tread" else AIR_DEFAULT_IP))
        mac = _norm_mac(cur.get("mac") or (TREAD_MAC if node_id == "tread" else AIR_MAC))
        data: dict[str, Any] | None = None
        used_ip = ip

        try:
            data = self._http_get_json(f"http://{ip}/api/telemetry", 2.0)
        except Exception:
            arp = self._arp_map()
            alt_ip = arp.get(mac)
            if alt_ip and alt_ip != ip:
                try:
                    data = self._http_get_json(f"http://{alt_ip}/api/telemetry", 2.0)
                    used_ip = alt_ip
                except Exception:
                    data = None

        now_ms = int(time.time() * 1000)
        with self._lock:
            node = self._nodes[node_id]
            if data is not None:
                self._miss_counts[node_id] = 0
                node["ip"] = used_ip
                node["url"] = f"http://{used_ip}/"
                node["online"] = True
                node["lastSeenMs"] = now_ms
                node["telemetry"] = data
                if node_id == "tread":
                    spd = float(data.get("speed_mph") or 0.0)
                    inc = float(data.get("incline_pct") or 0.0)
                    ble_on = bool(data.get("ble_connected", False))
                    rssi = data.get("rssi")
                    up = data.get("uptime_sec")
                    node["bleConnected"] = ble_on
                    node["rssi"] = int(rssi) if isinstance(rssi, (int, float)) else None
                    node["uptimeSec"] = int(up) if isinstance(up, (int, float)) else None
                    if spd >= 0.3:
                        node["state"] = "active"
                        node["summary"] = f"{spd:.1f} mph"
                    else:
                        node["state"] = "up"
                        node["summary"] = "UP"
                    ble_lbl = "BLE connected" if ble_on else "BLE ready"
                    rssi_lbl = f" · {node['rssi']} dBm" if node["rssi"] else ""
                    node["detail"] = f"Horizon T101 Pod ({used_ip}) · {spd:.1f} mph · {inc:.1f}% · {ble_lbl}{rssi_lbl}"
                else:
                    watts = float(data.get("watts") or 0.0)
                    rpm = float(data.get("cadence_rpm") or 0.0)
                    ble_on = bool(data.get("ble_connected", False))
                    ble_slp = bool(data.get("ble_sleeping", False))
                    up = data.get("uptime_s")
                    node["bleConnected"] = ble_on
                    node["bleSleeping"] = ble_slp
                    node["uptimeSec"] = int(up) if isinstance(up, (int, float)) else None
                    if rpm >= 5.0 or watts >= 5.0:
                        node["state"] = "active"
                        node["summary"] = f"{int(round(watts))} W"
                    else:
                        node["state"] = "up"
                        node["summary"] = "UP"
                    ble_lbl = "BLE sleep" if ble_slp else ("BLE connected" if ble_on else "BLE ready")
                    node["detail"] = f"AssaultBike ({used_ip}) · {int(round(watts))} W · {rpm:.0f} RPM · {ble_lbl}"
                return

            self._miss_counts[node_id] = self._miss_counts.get(node_id, 0) + 1
            was_online = bool(node.get("online"))
            if was_online and not strict and self._miss_counts[node_id] < 2:
                return
            node["online"] = False
            node["state"] = "down"
            node["summary"] = "OFF"
            lbl = "Horizon T101 Pod" if node_id == "tread" else "AssaultBike"
            node["detail"] = f"{lbl} ({used_ip}) unreachable"

    def _check_spin_wallboard_active(self) -> tuple[bool, str]:
        if not callable(self._wallboard_state_fn):
            return False, ""
        try:
            wb = self._wallboard_state_fn() or {}
        except Exception:
            return False, ""
        if not wb.get("workoutActive"):
            return False, ""
        equip = str(wb.get("equipment") or wb.get("mode") or wb.get("title") or "").lower()
        if "spin" in equip or "ss2k" in equip or "c7" in equip:
            watts = wb.get("watts")
            rpm = wb.get("rpm") or wb.get("cadence")
            extra = ""
            if isinstance(watts, (int, float)) and watts > 0:
                extra = f"{int(round(watts))} W"
            elif isinstance(rpm, (int, float)) and rpm > 0:
                extra = f"{int(round(rpm))} RPM"
            return True, extra
        return False, ""

    def _probe_spin_node(self, strict: bool) -> None:
        now_ms = int(time.time() * 1000)

        # 1. Check if Spin is currently in Boot/OTA Wi-Fi window
        arp = self._arp_map()
        ota_ip = arp.get(_norm_mac(SPIN_WIFI_MAC)) or self._spin_cached_ota_ip
        if ota_ip:
            try:
                html_head = self._http_get_text(f"http://{ota_ip}/", 1.2)
                if "SS2K" in html_head:
                    with self._lock:
                        self._miss_counts["spin"] = 0
                        self._spin_cached_ota_ip = ota_ip
                        node = self._nodes["spin"]
                        node["online"] = True
                        node["state"] = "ota"
                        node["ip"] = ota_ip
                        node["otaUrl"] = f"http://{ota_ip}/"
                        node["transport"] = "wifi-ota"
                        node["summary"] = "OTA"
                        node["lastSeenMs"] = now_ms
                        node["detail"] = f"SS2K-Tuner Wi-Fi OTA active at http://{ota_ip}/"
                    return
            except Exception:
                self._spin_cached_ota_ip = None

        # 2. If Wallboard confirms Spin workout active, it's up & BLE-connected to phone
        wb_spin, wb_metric = self._check_spin_wallboard_active()
        if wb_spin:
            with self._lock:
                self._miss_counts["spin"] = 0
                node = self._nodes["spin"]
                node["online"] = True
                node["state"] = "active"
                node["otaUrl"] = None
                node["ip"] = None
                node["transport"] = "ble-in-use"
                node["bleConnected"] = True
                node["summary"] = wb_metric or "LIVE"
                node["lastSeenMs"] = now_ms
                node["detail"] = f"SS2K_Tuner connected to Armory Fit ({wb_metric or 'active workout'})"
            return

        # 3. Passive non-connecting BLE scan
        ble_hit: dict[str, Any] | None = None
        if self._ble_lock.acquire(timeout=4.0):
            try:
                ble_hit = self._ble_scan(3.0)
            except Exception:
                ble_hit = None
            finally:
                self._ble_lock.release()

        with self._lock:
            node = self._nodes["spin"]
            if ble_hit is not None:
                self._miss_counts["spin"] = 0
                rssi = ble_hit.get("rssi")
                node["online"] = True
                node["state"] = "up"
                node["otaUrl"] = None
                node["ip"] = None
                node["transport"] = "ble"
                node["bleConnected"] = False
                node["rssi"] = int(rssi) if isinstance(rssi, (int, float)) else node.get("rssi")
                node["summary"] = "UP"
                node["lastSeenMs"] = now_ms
                rssi_lbl = f" · {node['rssi']} dBm" if node.get("rssi") is not None else ""
                node["detail"] = f"SS2K_Tuner ({SPIN_BLE_MAC}) BLE advertising{rssi_lbl}"
                return

            self._miss_counts["spin"] = self._miss_counts.get("spin", 0) + 1
            was_online = bool(node.get("online"))
            recently_seen = (now_ms - int(node.get("lastSeenMs") or 0)) < 75_000
            if was_online and not strict and (self._miss_counts["spin"] < 2 or recently_seen):
                return
            node["online"] = False
            node["state"] = "down"
            node["otaUrl"] = None
            node["ip"] = None
            node["bleConnected"] = False
            node["summary"] = "OFF"
            node["detail"] = f"SS2K_Tuner ({SPIN_BLE_MAC}) not seen in passive BLE scan"

    def probe_spin_telemetry(self) -> dict[str, Any]:
        """Connect briefly via BLE GATT to read one live SS2K telemetry packet, then release."""
        wb_spin, _ = self._check_spin_wallboard_active()
        if wb_spin:
            return {
                "ok": False,
                "error": "Spin workout is active on your phone — BLE is held by Armory Fit.",
                "status": self.status_dict()["nodes"]["spin"],
            }
        with self._ble_lock:
            try:
                data = self._ble_probe(8.0)
            except Exception as exc:
                return {"ok": False, "error": f"BLE probe failed: {exc}"}
        now_ms = int(time.time() * 1000)
        with self._lock:
            node = self._nodes["spin"]
            node["online"] = True
            node["state"] = "active" if float(data.get("cad") or 0) >= 5.0 else "up"
            node["lastSeenMs"] = now_ms
            node["lastProbe"] = {**data, "probedAtMs": now_ms}
            if float(data.get("cad") or 0) >= 5.0:
                node["summary"] = f"{int(round(float(data.get('w') or 0)))} W"
            else:
                node["summary"] = "UP"
            node["detail"] = (
                f"SS2K_Tuner ({SPIN_BLE_MAC}) · Lvl {data.get('lvl', '?')} · "
                f"{data.get('cad', 0)} RPM · {data.get('w', 0)} W"
            )
            snap = dict(node)
        return {"ok": True, "telemetry": data, "status": snap}

    def send_spin_command(self, raw_cmd: str) -> dict[str, Any]:
        """Send one validated command to SS2K_Tuner over BLE NUS and release immediately."""
        try:
            cmd = validate_spin_command(raw_cmd)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        wb_spin, _ = self._check_spin_wallboard_active()
        if wb_spin:
            return {
                "ok": False,
                "error": "Spin workout is active on your phone — pause/finish on phone before sending OptiPlex BLE commands.",
            }
        with self._ble_lock:
            try:
                data = self._ble_cmd(cmd, 8.0)
            except Exception as exc:
                return {"ok": False, "error": f"BLE command failed: {exc}"}
        now_ms = int(time.time() * 1000)
        with self._lock:
            node = self._nodes["spin"]
            node["lastSeenMs"] = now_ms
            if cmd == "OTA_MODE":
                self._spin_ota_requested_ms = now_ms
                node["state"] = "ota"
                node["summary"] = "OTA"
                node["detail"] = "SS2K_Tuner rebooting into 120s Wi-Fi OTA window…"
            elif data:
                node["online"] = True
                node["lastProbe"] = {**data, "probedAtMs": now_ms}
            snap = dict(node)
        if cmd == "OTA_MODE":
            self._wake_event.set()
        return {"ok": True, "command": cmd, "telemetry": data, "status": snap}


SPIN_PAGE_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>SS2K Spin Bike ESP32 · Armory Mission Control</title>
<style>
  :root{--bg:#080c12;--card:#111824;--inset:#0b1018;--line:#223044;--fg:#eef4fb;--mut:#8ca0b8;--blue:#2ea0ff;--green:#22c55e;--amber:#f59e0b;--red:#ef4444;--cyan:#38bdf8}
  *{box-sizing:border-box}
  body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.45 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;padding-bottom:36px}
  a{color:inherit;text-decoration:none}
  .head{position:sticky;top:0;z-index:30;background:rgba(8,12,18,.94);backdrop-filter:blur(10px);border-bottom:1px solid var(--line);padding:10px 16px;display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
  .head-l{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
  .head-r{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
  .brand{font-weight:950;font-size:16px;letter-spacing:.03em;color:#fff}
  .pill{display:inline-flex;align-items:center;gap:6px;padding:4px 10px;border-radius:999px;font-size:11px;font-weight:800;letter-spacing:.04em;background:#182232;color:var(--mut);border:1px solid var(--line)}
  .pill.up{background:rgba(34,197,94,.16);border-color:rgba(34,197,94,.45);color:#86efac}
  .pill.active{background:rgba(56,189,248,.18);border-color:rgba(56,189,248,.5);color:#7dd3fc}
  .pill.ota{background:rgba(245,158,11,.18);border-color:rgba(245,158,11,.5);color:#fde68a}
  .pill.down{background:rgba(239,68,68,.16);border-color:rgba(239,68,68,.45);color:#fca5a5}
  .btn{border:1px solid var(--line);background:#162233;color:var(--fg);font:700 13px/1.2 inherit;border-radius:10px;padding:8px 12px;cursor:pointer;display:inline-flex;align-items:center;justify-content:center;gap:6px;transition:border-color .14s,background .14s}
  .btn:hover{border-color:#3a5273;background:#1c2b40}
  .btn:disabled{opacity:.48;cursor:not-allowed}
  .btn.sm{padding:6px 10px;font-size:12px;border-radius:8px}
  .btn.pri{background:rgba(46,160,255,.2);border-color:rgba(46,160,255,.55);color:#e0f2fe}
  .btn.ok{background:rgba(34,197,94,.18);border-color:rgba(34,197,94,.5);color:#bbf7d0}
  .btn.amber{background:rgba(245,158,11,.18);border-color:rgba(245,158,11,.5);color:#fde68a}
  .btn.red{background:rgba(239,68,68,.16);border-color:rgba(239,68,68,.5);color:#fecaca}
  .wrap{max-width:960px;margin:0 auto;padding:16px}
  .banner{background:rgba(245,158,11,.14);border:1px solid rgba(245,158,11,.5);color:#fde68a;border-radius:12px;padding:12px 14px;margin-bottom:14px;display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
  .banner[hidden]{display:none!important}
  .card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:15px;margin-bottom:14px}
  .card-hd{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:10px}
  .card h2{margin:0;font-size:15px;font-weight:900;color:#fff}
  .sub{font-size:12px;color:var(--mut)}
  .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(135px,1fr));gap:10px}
  .stat{background:var(--inset);border:1px solid var(--line);border-radius:11px;padding:10px 12px}
  .stat .k{font-size:10.5px;font-weight:800;text-transform:uppercase;letter-spacing:.06em;color:var(--mut)}
  .stat .v{font-size:22px;font-weight:900;margin-top:4px;font-variant-numeric:tabular-nums;color:#f8fafc}
  .stat .s{font-size:11px;color:var(--mut);margin-top:2px}
  .row{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
  input[type=number]{background:var(--inset);color:var(--fg);border:1px solid var(--line);border-radius:8px;padding:7px 9px;width:86px;font:700 13px inherit}
  .msg{font-size:12px;color:#93c5fd;margin-top:8px;min-height:18px}
  .msg.err{color:#fca5a5}
  .note{background:var(--inset);border:1px solid var(--line);border-radius:10px;padding:10px 12px;font-size:12px;color:var(--mut);line-height:1.5}
</style>
</head>
<body>
<header class="head">
  <div class="head-l">
    <a class="btn sm" href="/">&larr; Mission Control</a>
    <span class="brand">SS2K Spin Bike ESP32</span>
    <span id="spinPill" class="pill">Checking&hellip;</span>
  </div>
  <div class="head-r">
    <button id="refreshBtn" class="btn sm" type="button" onclick="refreshStatus()">&#8635; Refresh</button>
  </div>
</header>

<main class="wrap">
  <div id="otaBanner" class="banner" hidden>
    <div>
      <b>Wi-Fi Boot OTA Window Active</b>
      <div class="sub" id="otaSub" style="color:#fef3c7">SS2K-Tuner web uploader is listening on LAN</div>
    </div>
    <a id="otaOpenLink" class="btn sm amber" href="#" target="_blank">Open ESP32 OTA Page &rarr;</a>
  </div>

  <section class="card">
    <div class="card-hd">
      <div>
        <h2>Hardware &amp; Radio Status</h2>
        <div id="detailLine" class="sub">SS2K_Tuner &middot; ESP32-WROOM-32</div>
      </div>
      <span id="lastSeenTxt" class="sub">Last seen: &mdash;</span>
    </div>
    <div class="grid">
      <div class="stat"><div class="k">Transport</div><div class="v" id="stTransport" style="font-size:16px">BLE NUS</div><div class="s">MAC 6C:C8:40:64:75:CA</div></div>
      <div class="stat"><div class="k">BLE RSSI</div><div class="v" id="stRssi">&mdash;</div><div class="s">Passive scan (non-blocking)</div></div>
      <div class="stat"><div class="k">Wi-Fi Mode</div><div class="v" id="stWifi" style="font-size:16px">Boot OTA Only</div><div class="s">Off in run mode (ADC2 GPIO15)</div></div>
      <div class="stat"><div class="k">Bowflex C7 Ratio</div><div class="v" id="stRatio">4.557</div><div class="s">Target Z2: 128&ndash;130 W</div></div>
    </div>
    <div class="note" style="margin-top:10px">
      Why this page lives on OptiPlex: the Bowflex C7 resistance potentiometer uses <b>GPIO 15 (ADC2_CH3)</b>, which ESP32 hardware cannot read while Wi-Fi is active. After its 10s boot OTA window, <code>SS2K_Tuner</code> switches to pure 24/7 BLE so OptiPlex passively monitors it without stealing the BLE connection from your phone.
    </div>
  </section>

  <section class="card">
    <div class="card-hd">
      <div>
        <h2>On-Demand Live ESP32 Telemetry</h2>
        <div class="sub">Connects ~2s via OptiPlex BLE, reads 1 live frame, then immediately releases BLE</div>
      </div>
      <button id="probeBtn" class="btn pri sm" type="button" onclick="probeTelemetry()">&#9889; Read Live Telemetry</button>
    </div>
    <div class="grid">
      <div class="stat"><div class="k">Power</div><div class="v" id="tWatts" style="color:var(--green)">&mdash;</div><div class="s" id="tMode">Mode: &mdash;</div></div>
      <div class="stat"><div class="k">Cadence</div><div class="v" id="tCad" style="color:var(--cyan)">&mdash;</div><div class="s">RPM</div></div>
      <div class="stat"><div class="k">Resistance Lvl</div><div class="v" id="tLvl" style="color:var(--amber)">&mdash;</div><div class="s" id="tTgtLvl">Target: &mdash;</div></div>
      <div class="stat"><div class="k">Pot ADC / Pos</div><div class="v" id="tPot" style="font-size:18px">&mdash;</div><div class="s" id="tPos">Stepper pos: &mdash;</div></div>
      <div class="stat"><div class="k">TMC2209 SG / mA</div><div class="v" id="tSg" style="font-size:18px">&mdash;</div><div class="s" id="tMa">Current: &mdash;</div></div>
    </div>
    <div id="probeMsg" class="msg"></div>
  </section>

  <section class="card">
    <div class="card-hd">
      <div>
        <h2>Quick ESP32 Controls</h2>
        <div class="sub">Each command connects briefly over BLE NUS and disconnects immediately</div>
      </div>
    </div>
    <div class="row">
      <button class="btn sm" type="button" onclick="stepLevel(-5)">Lvl -5</button>
      <button class="btn sm" type="button" onclick="stepLevel(-1)">Lvl -1</button>
      <input id="lvlInput" type="number" min="3" max="85" value="15" aria-label="Gear level">
      <button class="btn ok sm" type="button" onclick="setLevel()">Set Level</button>
      <button class="btn sm" type="button" onclick="stepLevel(1)">Lvl +1</button>
      <button class="btn sm" type="button" onclick="stepLevel(5)">Lvl +5</button>
      <button class="btn sm" type="button" onclick="sendCmd('UNWEDGE')">Unwedge</button>
      <button class="btn red sm" type="button" onclick="sendCmd('STOP')">Stop Motor</button>
    </div>
    <div class="row" style="margin-top:10px">
      <button class="btn amber sm" type="button" onclick="confirmCmd('OTA_MODE','Reboot SS2K_Tuner into its 120-second Wi-Fi OTA web window?')">Enter 120s Wi-Fi OTA Mode</button>
      <button class="btn red sm" type="button" onclick="confirmCmd('REBOOT','Reboot SS2K_Tuner ESP32 now?')">Reboot ESP32</button>
    </div>
    <div id="cmdMsg" class="msg"></div>
  </section>

  <section class="card">
    <div class="card-hd">
      <div>
        <h2>HTTPS Web-Bluetooth Dashboards</h2>
        <div class="sub">Open on Chrome/Android to stream continuous 5 Hz BLE directly in the browser</div>
      </div>
    </div>
    <div class="row">
      <a class="btn pri" href="https://davefroriep.github.io/workout-cockpit/" target="_blank">SS2K Smart Cockpit &#8599;</a>
      <a class="btn" href="https://davefroriep.github.io/workout-cockpit/tuner.html" target="_blank">Live Stepper Tuner &#8599;</a>
      <a class="btn" href="https://davefroriep.github.io/workout-cockpit/calibrate.html" target="_blank">C7 Calibration Cockpit &#8599;</a>
    </div>
  </section>
</main>

<script>
const $ = id => document.getElementById(id);
let curLevel = 15;

function fmtAgo(ms) {
  if (!ms) return 'never';
  const s = Math.max(0, Math.round((Date.now() - ms) / 1000));
  if (s < 5) return 'just now';
  if (s < 60) return s + 's ago';
  return Math.round(s / 60) + 'm ago';
}

function applyTelemetry(d) {
  if (!d) return;
  if (typeof d.lvl === 'number') {
    curLevel = Math.round(d.lvl);
    $('lvlInput').value = Math.max(3, Math.min(85, curLevel));
    $('tLvl').textContent = Number(d.lvl).toFixed(1);
  }
  $('tWatts').textContent = (d.w ?? '—') + (d.w !== undefined ? ' W' : '');
  $('tCad').textContent = d.cad !== undefined ? Number(d.cad).toFixed(1) : '—';
  $('tMode').textContent = d.mode === 1 ? ('Mode: ERG (' + (d.tgt_w || 0) + ' W)') : 'Mode: Gear';
  $('tTgtLvl').textContent = 'Target: ' + (d.tlvl ?? '—');
  $('tPot').textContent = d.pot ?? '—';
  $('tPos').textContent = 'Stepper pos: ' + (d.pos ?? '—');
  $('tSg').textContent = d.sg ?? '—';
  $('tMa').textContent = 'Current: ' + (d.ma ?? '—') + ' mA';
  if (d.ratio) $('stRatio').textContent = Number(d.ratio).toFixed(3);
}

function renderStatus(node) {
  if (!node) return;
  const pill = $('spinPill');
  const st = node.state || 'checking';
  pill.className = 'pill ' + st;
  const labels = {
    up: 'ONLINE · BLE',
    active: 'IN WORKOUT · ' + (node.summary || 'LIVE'),
    ota: 'WIFI OTA MODE',
    down: 'OFFLINE',
    checking: 'CHECKING…'
  };
  pill.textContent = labels[st] || st.toUpperCase();
  $('detailLine').textContent = node.detail || 'SS2K_Tuner';
  $('lastSeenTxt').textContent = 'Last seen: ' + fmtAgo(node.lastSeenMs);
  $('stTransport').textContent = node.transport === 'wifi-ota' ? 'Wi-Fi OTA' : (node.transport === 'ble-in-use' ? 'BLE (Phone)' : 'BLE NUS');
  $('stRssi').textContent = node.rssi !== null && node.rssi !== undefined ? (node.rssi + ' dBm') : '—';
  $('stWifi').textContent = node.otaUrl ? ('OTA ' + (node.ip || '')) : 'Boot OTA Only';
  const ban = $('otaBanner');
  if (node.otaUrl) {
    ban.hidden = false;
    $('otaOpenLink').href = node.otaUrl;
    $('otaSub').textContent = 'SS2K-Tuner Web OTA is ready at ' + node.otaUrl;
  } else {
    ban.hidden = true;
  }
  if (node.lastProbe) applyTelemetry(node.lastProbe);
}

async function loadStatus() {
  try {
    const r = await fetch('/api/cardio/status', { cache: 'no-store' });
    const j = await r.json();
    renderStatus(j && j.nodes && j.nodes.spin);
  } catch (e) {}
}

async function refreshStatus() {
  const btn = $('refreshBtn');
  btn.disabled = true;
  try {
    const r = await fetch('/api/cardio/refresh', { method: 'POST' });
    const j = await r.json();
    renderStatus(j && j.nodes && j.nodes.spin);
  } finally {
    btn.disabled = false;
  }
}

async function probeTelemetry() {
  const btn = $('probeBtn');
  const msg = $('probeMsg');
  btn.disabled = true;
  msg.className = 'msg';
  msg.textContent = 'Connecting briefly to SS2K_Tuner via OptiPlex BLE…';
  try {
    const r = await fetch('/api/spin/probe', { method: 'POST' });
    const j = await r.json();
    if (!j.ok) {
      msg.className = 'msg err';
      msg.textContent = j.error || 'Probe failed';
    } else {
      applyTelemetry(j.telemetry);
      if (j.status) renderStatus(j.status);
      msg.textContent = 'Read live telemetry and released BLE.';
    }
  } catch (e) {
    msg.className = 'msg err';
    msg.textContent = 'Request failed: ' + e;
  } finally {
    btn.disabled = false;
  }
}

async function sendCmd(cmd) {
  const msg = $('cmdMsg');
  msg.className = 'msg';
  msg.textContent = 'Sending ' + cmd + ' over BLE…';
  try {
    const r = await fetch('/api/spin/cmd', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ cmd })
    });
    const j = await r.json();
    if (!j.ok) {
      msg.className = 'msg err';
      msg.textContent = j.error || 'Command failed';
    } else {
      if (j.telemetry) applyTelemetry(j.telemetry);
      if (j.status) renderStatus(j.status);
      msg.textContent = 'Sent ' + j.command + ' (BLE released).';
    }
  } catch (e) {
    msg.className = 'msg err';
    msg.textContent = 'Request failed: ' + e;
  }
}

function setLevel() {
  const v = Math.max(3, Math.min(85, parseInt($('lvlInput').value, 10) || 15));
  $('lvlInput').value = v;
  sendCmd('SET_LEVEL:' + v);
}

function stepLevel(delta) {
  const base = parseInt($('lvlInput').value, 10) || curLevel || 15;
  const v = Math.max(3, Math.min(85, base + delta));
  $('lvlInput').value = v;
  sendCmd('SET_LEVEL:' + v);
}

function confirmCmd(cmd, text) {
  if (confirm(text)) sendCmd(cmd);
}

loadStatus();
setInterval(loadStatus, 10000);
</script>
</body>
</html>
"""
