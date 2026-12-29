"""USB Serial ESP-NOW Bridge (`ArmoryEspNowRx` <-> OptiPlex `ArmoryCamService`).

Decodes binary-framed packets from the XIAO ESP32-C6 USB receiver (`921600` baud),
reconstructs stateless 4:1 IMA-ADPCM voice frames (`16 kHz` mono), and dispatches
clicker gestures, battery telemetry, and streaming voice directly into `RoomVoiceService`.
"""

from __future__ import annotations

import json
import logging
import queue
import struct
import threading
import time
from typing import Any, Callable

import numpy as np

SER_SYNC0 = 0xAA
SER_SYNC1 = 0x55
SER_FRAME_BUTTON = 0x01
SER_FRAME_AUDIO = 0x02
SER_FRAME_AUDIO_END = 0x03
SER_FRAME_HELLO = 0x10
SER_CMD_PING = 0x20
SER_CMD_STOP_AUDIO = 0x21
SER_CMD_QUEUE_OTA = 0x22
SER_CMD_SET_MODE = 0x23
SER_CMD_SLEEP_NOW = 0x24

ESPNOW_HOT_STREAM_ID = 0xFFFE

ACTION_MAP = {
    1: "check",
    2: "record",
    3: "undo",
    4: "voice",
    6: "boot",
    7: "ping",
    8: "heartbeat",
    9: "sleep",
}

MODE_CODE_TO_STR = {
    1: "wifi",
    2: "espnow_ptt",
    3: "espnow_hot",
}

MODE_STR_TO_CODE = {
    "wifi": 1,
    "espnow": 2,
    "espnow_ptt": 2,
    "espnow_hot": 3,
}

GESTURE_MAP = {
    1: "single",
    2: "double",
    3: "triple",
    4: "long",
    5: "wake_single",
    6: "wake_double",
    7: "wake_triple",
    8: "wake_long",
}

_INDEX_TABLE = (-1, -1, -1, -1, 2, 4, 6, 8, -1, -1, -1, -1, 2, 4, 6, 8)
_STEP_TABLE = (
    7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45,
    50, 55, 60, 66, 73, 80, 88, 97, 107, 118, 130, 143, 157, 173, 190, 209, 230, 253, 279, 307,
    337, 371, 408, 449, 494, 544, 598, 658, 724, 796, 876, 963, 1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066,
    2272, 2499, 2749, 3024, 3327, 3660, 4026, 4428, 4871, 5358, 5894, 6484, 7132, 7845, 8630, 9493, 10442, 11487, 12635, 13899,
    15289, 16818, 18500, 20350, 22385, 24623, 27086, 29794, 32767,
)


def crc8(data: bytes) -> int:
    """CRC-8 (poly 0x07, init 0x00) matching `espnowCrc8` in `espnow_proto.h`."""
    c = 0
    for b in data:
        c ^= b
        for _ in range(8):
            c = ((c << 1) ^ 0x07) & 0xFF if (c & 0x80) else (c << 1) & 0xFF
    return c


def encode_serial_frame(frame_type: int, payload: bytes = b"") -> bytes:
    """Encode a binary frame `[0xAA, 0x55, type, len_lo, len_hi, payload..., crc8]`."""
    hdr = bytes([SER_SYNC0, SER_SYNC1, frame_type & 0xFF, len(payload) & 0xFF, (len(payload) >> 8) & 0xFF])
    chk = crc8(hdr[2:] + payload)
    return hdr + payload + bytes([chk])


def mv_to_batt_pct(mv: int) -> tuple[float, int]:
    """Convert raw LiPo millivolts to `(volts, pct)` matching clicker firmware curve."""
    if mv <= 0:
        return -1.0, 100
    volts = round(mv / 1000.0, 4)
    if volts >= 4.18:
        pct = 100
    elif volts >= 4.05:
        pct = int(85.0 + (volts - 4.05) * 15.0 / 0.13)
    elif volts >= 3.85:
        pct = int(55.0 + (volts - 3.85) * 30.0 / 0.20)
    elif volts >= 3.70:
        pct = int(20.0 + (volts - 3.70) * 35.0 / 0.15)
    elif volts > 3.30:
        pct = int((volts - 3.30) * 20.0 / 0.40)
    else:
        pct = 0
    return volts, max(0, min(100, pct))


def decode_ima_adpcm_block(pred: int, step_idx: int, data: bytes) -> np.ndarray:
    """Decode one self-contained IMA-ADPCM packet (`pred` + `step_idx` + packed nibbles) to `int16`."""
    n_samples = 1 + 2 * len(data)
    out = np.empty(n_samples, dtype="<i2")
    p = max(-32768, min(32767, int(pred)))
    idx = max(0, min(88, int(step_idx)))
    out[0] = p
    pos = 1
    for byte in data:
        for code in (byte & 0x0F, (byte >> 4) & 0x0F):
            step = _STEP_TABLE[idx]
            vpdiff = step >> 3
            if code & 4:
                vpdiff += step
            if code & 2:
                vpdiff += step >> 1
            if code & 1:
                vpdiff += step >> 2
            p = (p - vpdiff) if (code & 8) else (p + vpdiff)
            if p > 32767:
                p = 32767
            elif p < -32768:
                p = -32768
            idx = max(0, min(88, idx + _INDEX_TABLE[code]))
            out[pos] = p
            pos += 1
    return out


class SerialFrameParser:
    """Streaming state-machine parser for `[0xAA, 0x55, type, len_lo, len_hi, payload, crc8]`."""

    def __init__(self) -> None:
        self._buf = bytearray()

    def feed(self, data: bytes) -> list[tuple[int, bytes]]:
        frames: list[tuple[int, bytes]] = []
        if data:
            self._buf.extend(data)
        buf = self._buf
        while len(buf) >= 6:
            if buf[0] != SER_SYNC0:
                idx = buf.find(bytes([SER_SYNC0]))
                if idx < 0:
                    buf.clear()
                    break
                del buf[:idx]
                if len(buf) < 6:
                    break
            if buf[1] != SER_SYNC1:
                del buf[:1]
                continue
            ftype = buf[2]
            plen = buf[3] | (buf[4] << 8)
            if plen > 512:
                del buf[:2]
                continue
            total = 5 + plen + 1
            if len(buf) < total:
                break
            payload = bytes(buf[5 : 5 + plen])
            chk = buf[5 + plen]
            del buf[:total]
            if crc8(bytes([ftype, plen & 0xFF, (plen >> 8) & 0xFF]) + payload) == chk:
                frames.append((ftype, payload))
        return frames


class EspNowBridge:
    """Auto-discovers `ArmoryEspNowRx` USB serial dongle and bridges events/voice into ArmoryCam."""

    def __init__(
        self,
        *,
        on_button_action: Callable[[str, dict[str, Any]], Any] | None = None,
        on_voice_stream: Callable[[int, Any, dict[str, Any], Callable[[], None]], Any] | None = None,
        on_hot_mic_pcm: Callable[[np.ndarray, dict[str, Any]], Any] | None = None,
        on_telemetry: Callable[[str, dict[str, Any]], Any] | None = None,
        initial_desired_mode: str = "espnow_ptt",
        allow_hardware: bool = True,
        baud: int = 921600,
    ) -> None:
        self._on_button_cb = on_button_action
        self._on_voice_cb = on_voice_stream
        self._on_hot_mic_cb = on_hot_mic_pcm
        self._on_telemetry_cb = on_telemetry
        self._allow_hardware = bool(allow_hardware)
        self._baud = int(baud)
        self.log = logging.getLogger("armory-espnow")

        self._lock = threading.RLock()
        self._tx_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._ser: Any = None
        self._parser = SerialFrameParser()

        self.connected: bool = False
        self.port: str | None = None
        self.receiver_mac: str | None = None
        self.receiver_rev: str | None = None
        self.channel: int | None = None
        self.ota_queued: bool = False
        self.sleep_queued: bool = False
        norm_mode = str(initial_desired_mode or "espnow_ptt").strip().lower()
        if norm_mode == "espnow":
            norm_mode = "espnow_ptt"
        self.desired_mode: str = norm_mode if norm_mode in ("wifi", "espnow_ptt", "espnow_hot") else "espnow_ptt"
        self.clicker_mode: str | None = None
        self.last_rx_ms: int | None = None
        self.last_rssi: int | None = None
        self.last_error: str | None = None
        self.packets_rx: int = 0
        self.rx_drops: int = 0
        self.voice_streams: int = 0
        self.hot_mic_packets: int = 0
        self.hot_mic_last_rx_ms: int | None = None

        self._seen_keys: dict[str, tuple[int, int, int]] = {}
        self._peer_revs: dict[str, str] = {}
        self._streams: dict[tuple[str, int], queue.Queue[np.ndarray | None]] = {}
        self._stream_created_ms: dict[tuple[str, int], int] = {}
        self._last_stream_mac_by_id: dict[int, str] = {}
        self._port_backoff_until: dict[str, float] = {}
        self._non_dongle_backoff_sec: float = 60.0

    @staticmethod
    def _normalize_mac(mac: str | None) -> str:
        raw = str(mac or "").strip().upper().replace("-", ":")
        if len(raw) == 12 and all(c in "0123456789ABCDEF" for c in raw):
            return ":".join(raw[i : i + 2] for i in range(0, 12, 2))
        return raw

    @staticmethod
    def _mac_to_bytes(mac: str | None) -> bytes | None:
        norm = EspNowBridge._normalize_mac(mac)
        parts = norm.split(":")
        if len(parts) != 6:
            return None
        try:
            return bytes(int(p, 16) for p in parts)
        except ValueError:
            return None

    def set_peer_rev(self, mac: str | None, rev: str | None) -> None:
        """Record real firmware revision reported by a pod (keyed by MAC) for accurate OTA checks."""
        norm_mac = self._normalize_mac(mac)
        clean_rev = str(rev or "").strip()
        if not norm_mac or not clean_rev:
            return
        with self._lock:
            self._peer_revs[norm_mac] = clean_rev

    def get_peer_rev(self, mac: str | None) -> str | None:
        norm_mac = self._normalize_mac(mac)
        if not norm_mac:
            return None
        with self._lock:
            return self._peer_revs.get(norm_mac)

    def start(self) -> None:
        if not self._allow_hardware:
            return
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._run_loop, name="armory-espnow-bridge", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._close_serial()
        if self._thread is not None:
            self._thread.join(timeout=1.5)
            self._thread = None
        with self._lock:
            for q in self._streams.values():
                try:
                    q.put_nowait(None)
                except Exception:
                    pass
            self._streams.clear()
            self._stream_created_ms.clear()
            self._last_stream_mac_by_id.clear()

    def status_dict(self) -> dict[str, Any]:
        now_ms = int(time.time() * 1000)
        with self._lock:
            hot_live = bool(
                self.hot_mic_last_rx_ms is not None and (now_ms - int(self.hot_mic_last_rx_ms)) < 1500
            )
            return {
                "hardwareEnabled": self._allow_hardware,
                "connected": bool(self.connected),
                "port": self.port,
                "receiverMac": self.receiver_mac,
                "receiverRev": self.receiver_rev,
                "channel": self.channel,
                "otaQueued": bool(self.ota_queued),
                "sleepQueued": bool(self.sleep_queued),
                "desiredMode": self.desired_mode,
                "clickerMode": self.clicker_mode,
                "hotMicActive": hot_live,
                "hotMicPackets": int(self.hot_mic_packets),
                "hotMicLastRxMs": self.hot_mic_last_rx_ms,
                "lastRxMs": self.last_rx_ms,
                "lastRssi": self.last_rssi,
                "lastError": self.last_error,
                "packetsRx": int(self.packets_rx),
                "rxDrops": int(self.rx_drops),
                "voiceStreams": int(self.voice_streams),
                "peerRevs": dict(self._peer_revs),
            }

    def _write_cmd(self, cmd_type: int, payload: bytes = b"") -> bool:
        frame = encode_serial_frame(cmd_type, payload)
        with self._tx_lock:
            ser = self._ser
            if ser is None:
                return False
            try:
                ser.write(frame)
                ser.flush()
                return True
            except Exception as exc:
                self.log.debug("ESP-NOW serial write failed: %s", exc)
                return False

    def send_stop_audio(self, stream_id: int, mac: str | None = None) -> bool:
        payload = struct.pack("<H", int(stream_id) & 0xFFFF)
        mac_b = self._mac_to_bytes(mac)
        if mac_b is not None:
            payload += mac_b
        return self._write_cmd(SER_CMD_STOP_AUDIO, payload)

    def queue_ota(self, enabled: bool = True) -> dict[str, Any]:
        with self._lock:
            self.ota_queued = bool(enabled)
        sent = self._write_cmd(SER_CMD_QUEUE_OTA, bytes([1 if enabled else 0]))
        return {"ok": True, "otaQueued": bool(enabled), "sentToDongle": sent, **self.status_dict()}

    def queue_sleep(self, enabled: bool = True) -> dict[str, Any]:
        with self._lock:
            self.sleep_queued = bool(enabled)
        sent = self._write_cmd(SER_CMD_SLEEP_NOW, bytes([1 if enabled else 0]))
        return {"ok": True, "sleepQueued": bool(enabled), "sentToDongle": sent, **self.status_dict()}

    def set_desired_mode(self, mode: str) -> dict[str, Any]:
        clean = str(mode or "").strip().lower()
        if clean == "espnow":
            clean = "espnow_ptt"
        if clean not in MODE_STR_TO_CODE:
            raise ValueError(f"Unsupported ESP-NOW mode: {mode}")
        code = MODE_STR_TO_CODE[clean]
        with self._lock:
            self.desired_mode = clean
        sent = self._write_cmd(SER_CMD_SET_MODE, bytes([code]))
        return {"ok": True, "desiredMode": clean, "sentToDongle": sent, **self.status_dict()}

    def _close_serial(self) -> None:
        with self._tx_lock:
            ser = self._ser
            self._ser = None
        if ser is not None:
            try:
                ser.close()
            except Exception:
                pass
        with self._lock:
            self.connected = False

    def _probe_port(self, port_name: str) -> Any | None:
        import serial  # type: ignore

        ser = None
        try:
            # Deferred open with DTR/RTS cleared upfront prevents Windows from pulsing
            # ESP32-C6 USB-Serial/JTAG reset lines when a clicker is plugged in just to charge.
            ser = serial.Serial()
            ser.port = port_name
            ser.baudrate = self._baud
            ser.timeout = 0.08
            ser.write_timeout = 0.2
            try:
                ser.dsrdtr = False
                ser.rtscts = False
                ser.dtr = False
                ser.rts = False
            except Exception:
                pass
            ser.open()
            time.sleep(0.05)
            ser.reset_input_buffer()
            ser.write(encode_serial_frame(SER_CMD_PING))
            ser.flush()

            parser = SerialFrameParser()
            deadline = time.monotonic() + 0.55
            while time.monotonic() < deadline:
                chunk = ser.read(256)
                if chunk:
                    for ft, pl in parser.feed(chunk):
                        if ft == SER_FRAME_HELLO:
                            info = json.loads(pl.decode("utf-8", errors="replace"))
                            if info.get("device") == "ArmoryEspNowRx":
                                with self._lock:
                                    self.connected = True
                                    self.port = port_name
                                    self.receiver_mac = info.get("mac")
                                    self.receiver_rev = info.get("rev")
                                    self.channel = info.get("ch")
                                    if "rx_drops" in info:
                                        self.rx_drops = int(info.get("rx_drops") or 0)
                                    self.ota_queued = bool(info.get("ota_queued", False))
                                    self.last_error = None
                                return ser
                else:
                    time.sleep(0.02)
            ser.close()
        except Exception:
            if ser is not None:
                try:
                    ser.close()
                except Exception:
                    pass
        return None

    def _discover_dongle(self) -> Any | None:
        try:
            from serial.tools import list_ports  # type: ignore
        except Exception as exc:
            with self._lock:
                self.last_error = f"pyserial missing: {exc}"
            return None

        ports = list(list_ports.comports())
        present_keys = {str(getattr(p, "device", "") or "").upper() for p in ports}
        for stale_key in list(self._port_backoff_until.keys()):
            if stale_key not in present_keys:
                self._port_backoff_until.pop(stale_key, None)

        # Prefer Espressif USB-Serial-JTAG (VID 0x303A) or standard USB bridges first
        def _rank(p: Any) -> tuple[int, str]:
            vid = getattr(p, "vid", None)
            desc = str(getattr(p, "description", "") or "").lower()
            if vid == 0x303A:
                return (0, p.device)
            if any(k in desc for k in ("usb", "jtag", "cp210", "ch340", "serial")):
                return (1, p.device)
            return (2, p.device)

        now_m = time.monotonic()
        for p in sorted(ports, key=_rank):
            if self._stop_event.is_set():
                return None
            dev_key = str(p.device).upper()
            if dev_key == "COM1":
                continue
            if now_m < self._port_backoff_until.get(dev_key, 0.0):
                continue
            ser = self._probe_port(p.device)
            if ser is not None:
                self._port_backoff_until.pop(dev_key, None)
                self.log.info("ArmoryEspNowRx connected on %s (%s)", p.device, self.receiver_mac)
                return ser
            self._port_backoff_until[dev_key] = time.monotonic() + float(self._non_dongle_backoff_sec)
        return None

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            if self._ser is None:
                ser = self._discover_dongle()
                if ser is None:
                    self._stop_event.wait(3.0)
                    continue
                with self._tx_lock:
                    self._ser = ser
                if self.ota_queued:
                    self._write_cmd(SER_CMD_QUEUE_OTA, bytes([1]))
                if self.sleep_queued:
                    self._write_cmd(SER_CMD_SLEEP_NOW, bytes([1]))
                code = MODE_STR_TO_CODE.get(self.desired_mode)
                if code:
                    self._write_cmd(SER_CMD_SET_MODE, bytes([code]))

            try:
                chunk = self._ser.read(1024)
                if chunk:
                    for ft, pl in self._parser.feed(chunk):
                        self.feed_frame(ft, pl)
            except Exception as exc:
                self.log.warning("ESP-NOW dongle disconnected (%s): %s", self.port, exc)
                with self._lock:
                    self.last_error = str(exc)
                self._close_serial()
                self._stop_event.wait(1.5)

    def feed_frame(self, frame_type: int, payload: bytes) -> None:
        """Process one verified serial frame (called by serial loop or unit tests)."""
        now_ms = int(time.time() * 1000)
        if frame_type == SER_FRAME_HELLO:
            try:
                info = json.loads(payload.decode("utf-8", errors="replace"))
            except Exception:
                return
            with self._lock:
                self.receiver_mac = info.get("mac") or self.receiver_mac
                self.receiver_rev = info.get("rev") or self.receiver_rev
                self.channel = info.get("ch") if info.get("ch") is not None else self.channel
                if "rx_drops" in info:
                    self.rx_drops = int(info.get("rx_drops") or 0)
                if isinstance(info.get("peer_revs"), dict):
                    for pmac, prev_rev in info["peer_revs"].items():
                        nm = self._normalize_mac(str(pmac))
                        cr = str(prev_rev or "").strip()
                        if nm and cr:
                            self._peer_revs[nm] = cr
                if "ota_queued" in info:
                    self.ota_queued = bool(info.get("ota_queued"))
                if "sleep_queued" in info:
                    self.sleep_queued = bool(info.get("sleep_queued"))
                dm = str(info.get("desired_mode") or "").strip().lower()
                if dm in MODE_STR_TO_CODE:
                    self.desired_mode = "espnow_ptt" if dm == "espnow" else dm
            return

        if frame_type == SER_FRAME_BUTTON and len(payload) >= 27:
            mac_b = payload[:6]
            mac_str = ":".join(f"{b:02X}" for b in mac_b)
            rssi = struct.unpack("<b", payload[6:7])[0]
            pkt = payload[7:27]
            magic, ptype, seq, act_code, gest_code, flags, mode_code, batt_mv, awake_sec, boot_count, wake_ms, stream_id = struct.unpack(
                "<BBHBBBBHIHHH", pkt
            )
            if magic != 0xA9 or ptype != 0x01:
                return

            clicker_mode = MODE_CODE_TO_STR.get(mode_code)
            with self._lock:
                self.packets_rx += 1
                self.last_rx_ms = now_ms
                self.last_rssi = int(rssi)
                if clicker_mode:
                    self.clicker_mode = clicker_mode
                prev = self._seen_keys.get(mac_str)
                if prev is not None and prev[0] == boot_count and prev[1] == seq and (now_ms - prev[2]) < 3000:
                    return
                self._seen_keys[mac_str] = (boot_count, seq, now_ms)

            action = ACTION_MAP.get(act_code, "ping")
            gesture = GESTURE_MAP.get(gest_code, "single")
            adc_valid = bool(flags & 0x02)
            mic_ready = bool(flags & 0x04)
            hot_mic_flag = bool(flags & 0x08)
            true_ptt_flag = bool(flags & 0x10)
            batt_v, batt_pct = mv_to_batt_pct(batt_mv if adc_valid else 0)
            peer_rev = self.get_peer_rev(mac_str)
            meta: dict[str, Any] = {
                "source": "armoryclicker_espnow",
                "transport": clicker_mode or "espnow_ptt",
                "clicker_mode": clicker_mode,
                "hot_mic_active": hot_mic_flag,
                "ptt_mode": "true_ptt" if true_ptt_flag else "vad_latch",
                "mac": mac_str,
                "rssi": int(rssi),
                "seq": int(seq),
                "boot_count": int(boot_count),
                "wake_ms": int(wake_ms),
                "awake_sec": int(awake_sec),
                "gesture": gesture,
                "mic_ready": mic_ready,
                "batt_pct": batt_pct,
                "batt_source": "adc_a0" if (adc_valid and batt_v > 0) else "estimate",
                "usb_plugged": False,
            }
            if peer_rev:
                meta["rev"] = peer_rev
            if batt_v > 0:
                meta["batt_v"] = batt_v

            if action == "voice" and stream_id > 0:
                stream_key = (mac_str, int(stream_id))
                q: queue.Queue[np.ndarray | None] = queue.Queue(maxsize=240)
                with self._lock:
                    stale = [sk for sk, ts0 in self._stream_created_ms.items() if (now_ms - ts0) > 15_000]
                    for sk in stale:
                        old_q = self._streams.pop(sk, None)
                        self._stream_created_ms.pop(sk, None)
                        if self._last_stream_mac_by_id.get(sk[1]) == sk[0]:
                            self._last_stream_mac_by_id.pop(sk[1], None)
                        if old_q is not None:
                            try:
                                old_q.put_nowait(None)
                            except Exception:
                                pass
                    self._streams[stream_key] = q
                    self._stream_created_ms[stream_key] = now_ms
                    self._last_stream_mac_by_id[int(stream_id)] = mac_str
                    self.voice_streams += 1

                def _iter_pcm():
                    try:
                        while True:
                            try:
                                blk = q.get(timeout=1.2)
                            except queue.Empty:
                                return
                            if blk is None:
                                return
                            yield blk
                    finally:
                        with self._lock:
                            if self._streams.get(stream_key) is q:
                                self._streams.pop(stream_key, None)
                                self._stream_created_ms.pop(stream_key, None)
                            if self._last_stream_mac_by_id.get(int(stream_id)) == mac_str:
                                self._last_stream_mac_by_id.pop(int(stream_id), None)

                def _stop_cb(sid: int = stream_id, m: str = mac_str) -> None:
                    fn = self.send_stop_audio
                    if getattr(fn, "__func__", None) is EspNowBridge.send_stop_audio:
                        fn(sid, mac=m)
                    else:
                        fn(sid)

                cb_v = self._on_voice_cb
                if callable(cb_v):
                    try:
                        cb_v(stream_id, _iter_pcm(), meta, _stop_cb)
                    except Exception as exc:
                        self.log.warning("ESP-NOW voice dispatch failed: %s", exc)
            elif action in ("check", "record", "undo"):
                cb_b = self._on_button_cb
                if callable(cb_b):
                    try:
                        cb_b(action, meta)
                    except Exception as exc:
                        self.log.warning("ESP-NOW button dispatch failed: %s", exc)
            elif action in ("boot", "heartbeat", "sleep"):
                cb_t = self._on_telemetry_cb
                if callable(cb_t):
                    try:
                        cb_t(action, meta)
                    except Exception as exc:
                        self.log.warning("ESP-NOW telemetry dispatch failed (%s): %s", action, exc)
            return

        if frame_type == SER_FRAME_AUDIO and len(payload) >= 8:
            stream_id, _chunk_seq, pred, step_idx, n_bytes = struct.unpack("<HHhBB", payload[:8])
            data = payload[8 : 8 + n_bytes]
            mac_str = (
                ":".join(f"{b:02X}" for b in payload[8 + n_bytes : 8 + n_bytes + 6])
                if len(payload) >= (8 + n_bytes + 6)
                else ""
            )
            with self._lock:
                self.packets_rx += 1
                self.last_rx_ms = now_ms
                if stream_id == ESPNOW_HOT_STREAM_ID:
                    self.hot_mic_packets += 1
                    self.hot_mic_last_rx_ms = now_ms
                    self.clicker_mode = "espnow_hot"
                    q = None
                else:
                    q = None
                    if mac_str:
                        q = self._streams.get((mac_str, int(stream_id)))
                    else:
                        fallback_mac = self._last_stream_mac_by_id.get(int(stream_id))
                        if fallback_mac:
                            q = self._streams.get((fallback_mac, int(stream_id)))
                        if q is None:
                            for sk, cand_q in self._streams.items():
                                if sk[1] == int(stream_id):
                                    q = cand_q
                                    break
            if len(data) > 0:
                if stream_id == ESPNOW_HOT_STREAM_ID:
                    cb_h = self._on_hot_mic_cb
                    if callable(cb_h):
                        pcm = decode_ima_adpcm_block(pred, step_idx, data)
                        try:
                            hot_meta: dict[str, Any] = {
                                "source": "armoryclicker_hot",
                                "transport": "espnow_hot",
                                "tsMs": now_ms,
                                "rssi": self.last_rssi,
                            }
                            if mac_str:
                                hot_meta["mac"] = mac_str
                            cb_h(pcm, hot_meta)
                        except Exception as exc:
                            self.log.debug("ESP-NOW hot-mic dispatch failed: %s", exc)
                elif q is not None:
                    pcm = decode_ima_adpcm_block(pred, step_idx, data)
                    try:
                        q.put_nowait(pcm)
                    except queue.Full:
                        pass
            return

        if frame_type == SER_FRAME_AUDIO_END and len(payload) >= 7:
            stream_id, _total_chunks, _batt_mv, _reason = struct.unpack("<HHHB", payload[:7])
            mac_str = ":".join(f"{b:02X}" for b in payload[7:13]) if len(payload) >= 13 else ""
            with self._lock:
                self.packets_rx += 1
                self.last_rx_ms = now_ms
                target_key: tuple[str, int] | None = None
                if mac_str:
                    target_key = (mac_str, int(stream_id))
                else:
                    fallback_mac = self._last_stream_mac_by_id.get(int(stream_id))
                    if fallback_mac and (fallback_mac, int(stream_id)) in self._streams:
                        target_key = (fallback_mac, int(stream_id))
                    else:
                        for sk in list(self._streams.keys()):
                            if sk[1] == int(stream_id):
                                target_key = sk
                                break
                q = self._streams.pop(target_key, None) if target_key is not None else None
                if target_key is not None:
                    self._stream_created_ms.pop(target_key, None)
                    if self._last_stream_mac_by_id.get(int(stream_id)) == target_key[0]:
                        self._last_stream_mac_by_id.pop(int(stream_id), None)
            if q is not None:
                try:
                    q.put_nowait(None)
                except Exception:
                    pass
