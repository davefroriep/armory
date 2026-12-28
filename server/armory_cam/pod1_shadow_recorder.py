#!/usr/bin/env python3
"""Continuous shadow audio recorder for ArmoryClicker Pod 1 (INMP441).

Pulls consecutive mono 16 kHz / 16-bit PCM WAV chunks from Pod 1's HTTP
endpoint (`/api/mic/record`), zero-pads small inter-chunk reconnect gaps so
each flushed segment stays wall-clock aligned alongside `audio_tapes/` and
`clicker_clips/`, tracks battery/RSSI telemetry, and writes atomic status.
"""

from __future__ import annotations

import argparse
import array
from datetime import datetime
import json
import logging
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from typing import Any
import urllib.error
import urllib.request
import wave


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _local_day(ts_ms: int) -> str:
    return datetime.fromtimestamp(ts_ms / 1000.0).strftime("%Y-%m-%d")


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    _atomic_write_text(path, json.dumps(payload, indent=2) + "\n")


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            res = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                capture_output=True,
                text=True,
                timeout=4,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            out = (res.stdout or "").strip()
            if not out or out.upper().startswith("INFO:"):
                return False
            return f'"{pid}"' in out
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _setup_logging(log_file: Path) -> logging.Logger:
    log_file.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("pod1_shadow_recorder")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    fh = logging.FileHandler(str(log_file), encoding="utf-8")
    fh.setFormatter(fmt)
    logger.addHandler(fh)
    if sys.stderr is not None:
        try:
            sh = logging.StreamHandler(sys.stderr)
            sh.setFormatter(fmt)
            logger.addHandler(sh)
        except Exception:
            pass
    return logger


def _parse_wav_header(hdr: bytes) -> tuple[int, int]:
    """Return (channels, sample_rate) from a 44-byte RIFF/WAVE header."""
    if len(hdr) < 44 or hdr[:4] != b"RIFF" or hdr[8:12] != b"WAVE":
        raise ValueError(f"Invalid WAV header ({len(hdr)} bytes, magic={hdr[:4]!r})")
    channels = int.from_bytes(hdr[22:24], "little") or 1
    sample_rate = int.from_bytes(hdr[24:28], "little") or 16000
    bits = int.from_bytes(hdr[34:36], "little") or 16
    if bits != 16:
        raise ValueError(f"Unsupported WAV bit depth: {bits}")
    return channels, sample_rate


def _pcm_levels_dbfs(pcm_bytes: bytes) -> tuple[float, float, int]:
    """Return (rms_dbfs, peak_dbfs, sample_count) for little-endian int16 PCM."""
    usable = (len(pcm_bytes) // 2) * 2
    if usable <= 0:
        return -96.0, -96.0, 0
    samples = array.array("h")
    samples.frombytes(pcm_bytes[:usable])
    if sys.byteorder != "little":
        samples.byteswap()
    n = len(samples)
    if n == 0:
        return -96.0, -96.0, 0
    sum_sq = 0.0
    peak = 0
    for s in samples:
        a = -s if s < 0 else s
        if a > peak:
            peak = a
        sum_sq += float(s) * float(s)
    rms = math.sqrt(sum_sq / n) / 32768.0
    pk = peak / 32768.0
    rms_db = round(20.0 * math.log10(max(rms, 1e-6)), 1)
    peak_db = round(20.0 * math.log10(max(pk, 1e-6)), 1)
    return rms_db, peak_db, n


def _fetch_pod_status(ip: str, timeout: float = 2.5) -> dict[str, Any] | None:
    url = f"http://{ip}/api/status"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return None


def _fetch_wav_chunk(ip: str, chunk_sec: int, gain: float) -> dict[str, Any]:
    gain_str = f"{gain:g}"
    url = f"http://{ip}/api/mic/record?sec={chunk_sec}&gain={gain_str}"
    timeout = float(chunk_sec) + 6.0
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        if resp.status != 200:
            raise RuntimeError(f"HTTP {resp.status} from {url}")
        hdr = b""
        while len(hdr) < 44:
            part = resp.read(44 - len(hdr))
            if not part:
                break
            hdr += part
        channels, sample_rate = _parse_wav_header(hdr)
        t_start_ms = int(time.time() * 1000)

        parts: list[bytes] = []
        while True:
            buf = resp.read(4096)
            if not buf:
                break
            parts.append(buf)
        t_end_ms = int(time.time() * 1000)

    pcm = b"".join(parts)
    frame_bytes = 2 * channels
    aligned_len = (len(pcm) // frame_bytes) * frame_bytes
    if aligned_len <= 0:
        raise RuntimeError("Received empty PCM payload from Pod 1")
    if aligned_len != len(pcm):
        pcm = pcm[:aligned_len]

    if channels > 1:
        # Down-select left channel if Pod ever returns stereo
        all_s = array.array("h")
        all_s.frombytes(pcm)
        if sys.byteorder != "little":
            all_s.byteswap()
        mono = all_s[0::channels]
        if sys.byteorder != "little":
            mono.byteswap()
        pcm = mono.tobytes()
        channels = 1

    rms_db, peak_db, n_samples = _pcm_levels_dbfs(pcm)
    return {
        "pcm": pcm,
        "sampleRate": sample_rate,
        "channels": channels,
        "samples": n_samples,
        "startMs": t_start_ms,
        "endMs": t_end_ms,
        "durationSec": round(n_samples / float(sample_rate), 3),
        "rmsDbfs": rms_db,
        "peakDbfs": peak_db,
    }


def _flush_segment(
    out_dir: Path,
    seg_day: str,
    seg_start_ms: int,
    seg_end_ms: int,
    seg_sr: int,
    pcm_chunks: list[bytes],
    chunk_entries: list[dict[str, Any]],
    logger: logging.Logger,
) -> str | None:
    if not pcm_chunks or seg_start_ms <= 0:
        return None
    day_dir = out_dir / seg_day
    day_dir.mkdir(parents=True, exist_ok=True)
    seg_name = f"pod1_{seg_start_ms}_{seg_end_ms}.wav"
    seg_path = day_dir / seg_name
    tmp_path = day_dir / f".{seg_name}.tmp"
    payload = b"".join(pcm_chunks)

    with wave.open(str(tmp_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(seg_sr)
        wf.writeframes(payload)
    os.replace(tmp_path, seg_path)

    manifest_path = day_dir / "manifest.jsonl"
    lines: list[str] = []
    for entry in chunk_entries:
        row = dict(entry)
        row["segmentFile"] = f"{seg_day}/{seg_name}"
        lines.append(json.dumps(row, separators=(",", ":")))
    if lines:
        with manifest_path.open("a", encoding="utf-8") as mf:
            mf.write("\n".join(lines) + "\n")

    dur_s = round((len(payload) / 2.0) / float(seg_sr), 2)
    logger.info(
        "Flushed %s/%s (%.2fs, %d chunks, %d bytes)",
        seg_day,
        seg_name,
        dur_s,
        len(chunk_entries),
        len(payload) + 44,
    )
    return f"{seg_day}/{seg_name}"


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Continuous shadow audio recorder for ArmoryClicker Pod 1.")
    p.add_argument("--ip", default="192.168.1.34", help="Pod 1 IP address")
    p.add_argument("--gain", type=float, default=8.0, help="Mic gain (1.0..16.0)")
    p.add_argument("--chunk-sec", type=int, default=6, help="Seconds per HTTP WAV request (1..6)")
    p.add_argument("--flush-sec", type=float, default=60.0, help="Seconds per flushed WAV segment")
    p.add_argument("--out-dir", default=r"S:\ArmoryCam\pod1_shadow", help="Output root directory")
    p.add_argument("--log-file", default=r"S:\ArmoryCam\logs\pod1_shadow_recorder.log", help="Log file path")
    p.add_argument("--min-batt", type=int, default=18, help="Stop automatically when batt_pct <= min_batt (on battery)")
    p.add_argument("--max-minutes", type=float, default=150.0, help="Maximum runtime cap in minutes")
    p.add_argument("--once", action="store_true", help="Capture a single chunk, flush immediately, print JSON, exit")
    return p


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    gain = max(1.0, min(16.0, float(args.gain)))
    chunk_sec = max(1, min(6, int(args.chunk_sec)))
    flush_sec = max(1.0, float(args.flush_sec))
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    log_file = Path(args.log_file)
    logger = _setup_logging(log_file)

    pid_path = out_dir / "recorder.pid"
    status_path = out_dir / "status.json"

    if not args.once and pid_path.exists():
        try:
            existing_pid = int(pid_path.read_text(encoding="utf-8").strip())
        except Exception:
            existing_pid = 0
        if existing_pid > 0 and existing_pid != os.getpid() and _pid_alive(existing_pid):
            msg = f"Pod 1 shadow recorder already running (pid={existing_pid}); exiting."
            logger.info(msg)
            print(msg)
            return 0

    stop_flag = {"stop": False, "reason": ""}

    def _handle_sig(signum: int, _frame: Any) -> None:
        stop_flag["stop"] = True
        stop_flag["reason"] = f"signal_{signum}"

    for sig_name in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                signal.signal(sig, _handle_sig)
            except Exception:
                pass

    if not args.once:
        _atomic_write_text(pid_path, f"{os.getpid()}\n")

    started_at = _now_iso()
    started_mono = time.monotonic()
    max_sec = max(1.0, float(args.max_minutes) * 60.0)

    pod_health: dict[str, Any] = {
        "battPct": None,
        "battV": None,
        "rssi": None,
        "usbPlugged": None,
        "sleepInSec": None,
        "rev": None,
    }
    last_status_poll_mono = 0.0

    def _refresh_health(force: bool = False) -> None:
        nonlocal last_status_poll_mono
        now_m = time.monotonic()
        if not force and (now_m - last_status_poll_mono) < 120.0:
            return
        last_status_poll_mono = now_m
        st = _fetch_pod_status(args.ip, timeout=2.5)
        if isinstance(st, dict):
            pod_health["battPct"] = st.get("batt_pct")
            pod_health["battV"] = round(float(st["batt_v"]), 3) if st.get("batt_v") is not None else None
            pod_health["rssi"] = st.get("rssi")
            pod_health["usbPlugged"] = bool(st.get("usb_plugged")) if st.get("usb_plugged") is not None else None
            pod_health["sleepInSec"] = st.get("sleep_in_sec")
            pod_health["rev"] = st.get("rev")
            logger.info(
                "Pod 1 status: batt=%s%% (%sV) rssi=%s usb=%s sleep_in=%ss rev=%s",
                pod_health["battPct"],
                pod_health["battV"],
                pod_health["rssi"],
                pod_health["usbPlugged"],
                pod_health["sleepInSec"],
                pod_health["rev"],
            )

    state: dict[str, Any] = {
        "running": True,
        "pid": os.getpid(),
        "startedAt": started_at,
        "updatedAt": started_at,
        "ip": args.ip,
        "gain": gain,
        "chunkSec": chunk_sec,
        "flushSec": flush_sec,
        "chunks": 0,
        "segmentsFlushed": 0,
        "totalAudioSec": 0.0,
        "lastRmsDbfs": None,
        "lastPeakDbfs": None,
        "lastGapMs": 0,
        "consecutiveErrors": 0,
        "battPct": None,
        "battV": None,
        "rssi": None,
        "usbPlugged": None,
        "sleepInSec": None,
        "rev": None,
        "lastSegment": None,
        "outDir": str(out_dir),
    }

    seg_day = ""
    seg_start_ms = 0
    seg_end_ms = 0
    seg_sr = 16000
    seg_pcm_chunks: list[bytes] = []
    seg_entries: list[dict[str, Any]] = []
    last_chunk_end_ms: int | None = None
    last_summary: dict[str, Any] | None = None

    def _sync_health_into_state() -> None:
        state["battPct"] = pod_health["battPct"]
        state["battV"] = pod_health["battV"]
        state["rssi"] = pod_health["rssi"]
        state["usbPlugged"] = pod_health["usbPlugged"]
        state["sleepInSec"] = pod_health["sleepInSec"]
        state["rev"] = pod_health["rev"]

    def _do_flush() -> str | None:
        nonlocal seg_day, seg_start_ms, seg_end_ms, seg_pcm_chunks, seg_entries
        if not seg_pcm_chunks:
            return None
        seg_rel = _flush_segment(
            out_dir, seg_day, seg_start_ms, seg_end_ms, seg_sr, seg_pcm_chunks, seg_entries, logger
        )
        seg_pcm_chunks = []
        seg_entries = []
        seg_day = ""
        seg_start_ms = 0
        seg_end_ms = 0
        if seg_rel:
            state["segmentsFlushed"] += 1
            state["lastSegment"] = seg_rel
        return seg_rel

    def _write_status(running: bool = True, stop_reason: str | None = None) -> None:
        state["running"] = running
        state["updatedAt"] = _now_iso()
        _sync_health_into_state()
        if stop_reason is not None:
            state["stopReason"] = stop_reason
        _atomic_write_json(status_path, state)

    exit_code = 0
    try:
        logger.info(
            "Starting Pod 1 shadow recorder: ip=%s gain=%g chunk=%ds flush=%.0fs min_batt=%d%% max_min=%.0f once=%s out=%s",
            args.ip,
            gain,
            chunk_sec,
            flush_sec,
            args.min_batt,
            args.max_minutes,
            args.once,
            out_dir,
        )
        _refresh_health(force=True)
        _write_status(running=True)

        while not stop_flag["stop"]:
            if not args.once and (time.monotonic() - started_mono) >= max_sec:
                stop_flag["reason"] = "max_minutes_reached"
                break

            if (
                not args.once
                and pod_health["battPct"] is not None
                and int(pod_health["battPct"]) <= int(args.min_batt)
                and not bool(pod_health["usbPlugged"])
            ):
                stop_flag["reason"] = f"min_batt_reached_{pod_health['battPct']}pct"
                logger.warning("Battery floor reached (%s%% <= %d%%); stopping cleanly.", pod_health["battPct"], args.min_batt)
                break

            _refresh_health(force=False)
            if (
                not args.once
                and pod_health["battPct"] is not None
                and int(pod_health["battPct"]) <= int(args.min_batt)
                and not bool(pod_health["usbPlugged"])
            ):
                stop_flag["reason"] = f"min_batt_reached_{pod_health['battPct']}pct"
                logger.warning("Battery floor reached (%s%% <= %d%%); stopping cleanly.", pod_health["battPct"], args.min_batt)
                break

            try:
                chunk = _fetch_wav_chunk(args.ip, chunk_sec, gain)
            except Exception as exc:
                state["consecutiveErrors"] += 1
                err_n = int(state["consecutiveErrors"])
                logger.warning("Chunk pull error (#%d): %s", err_n, exc)
                _write_status(running=True)
                if args.once:
                    stop_flag["reason"] = f"fetch_error: {exc}"
                    exit_code = 1
                    break
                if err_n > 30:
                    stop_flag["reason"] = "too_many_consecutive_errors"
                    logger.error("Exceeded 30 consecutive failures; stopping cleanly.")
                    exit_code = 1
                    break
                backoff = min(10.0, 1.0 + err_n * 0.5)
                deadline = time.monotonic() + backoff
                while not stop_flag["stop"] and time.monotonic() < deadline:
                    time.sleep(0.25)
                continue

            state["consecutiveErrors"] = 0
            c_start = int(chunk["startMs"])
            c_end = int(chunk["endMs"])
            c_sr = int(chunk["sampleRate"])
            c_day = _local_day(c_start)

            gap_ms = 0
            if last_chunk_end_ms is not None:
                raw_gap = c_start - last_chunk_end_ms
                if raw_gap > 1500 or (seg_day and c_day != seg_day) or (seg_pcm_chunks and c_sr != seg_sr):
                    _do_flush()
                    gap_ms = max(0, raw_gap)
                elif raw_gap > 0:
                    gap_ms = raw_gap
                    pad_samples = int(round(gap_ms * c_sr / 1000.0))
                    if pad_samples > 0:
                        seg_pcm_chunks.append(b"\x00\x00" * pad_samples)
                else:
                    gap_ms = 0

            if not seg_pcm_chunks:
                seg_day = c_day
                seg_start_ms = c_start
                seg_sr = c_sr
            seg_pcm_chunks.append(chunk["pcm"])
            seg_end_ms = c_end
            last_chunk_end_ms = c_end

            entry = {
                "tsIso": datetime.fromtimestamp(c_start / 1000.0).astimezone().isoformat(timespec="milliseconds"),
                "startMs": c_start,
                "endMs": c_end,
                "durationSec": chunk["durationSec"],
                "samples": chunk["samples"],
                "gapMs": gap_ms,
                "rmsDbfs": chunk["rmsDbfs"],
                "peakDbfs": chunk["peakDbfs"],
                "segmentFile": None,
                "battPct": pod_health["battPct"],
                "battV": pod_health["battV"],
                "rssi": pod_health["rssi"],
            }
            seg_entries.append(entry)

            state["chunks"] += 1
            state["totalAudioSec"] = round(float(state["totalAudioSec"]) + float(chunk["durationSec"]), 3)
            state["lastRmsDbfs"] = chunk["rmsDbfs"]
            state["lastPeakDbfs"] = chunk["peakDbfs"]
            state["lastGapMs"] = gap_ms
            last_summary = dict(entry)

            if args.once:
                seg_rel = _do_flush()
                last_summary["segmentFile"] = seg_rel
                stop_flag["reason"] = "once_complete"
                break

            if ((seg_end_ms - seg_start_ms) / 1000.0) >= flush_sec:
                _do_flush()

            _write_status(running=True)

        # Final flush before exit
        _do_flush()
        reason = stop_flag["reason"] or "stopped"
        _write_status(running=False, stop_reason=reason)
        logger.info("Stopped Pod 1 shadow recorder: reason=%s chunks=%d segments=%d audio_s=%.1f", reason, state["chunks"], state["segmentsFlushed"], state["totalAudioSec"])

        if args.once and last_summary is not None:
            print(json.dumps({"ok": exit_code == 0, **last_summary, "status": state}, indent=2))
        elif args.once:
            print(json.dumps({"ok": False, "reason": reason, "status": state}, indent=2))
    finally:
        if not args.once and pid_path.exists():
            try:
                cur = int(pid_path.read_text(encoding="utf-8").strip())
                if cur == os.getpid():
                    pid_path.unlink(missing_ok=True)
            except Exception:
                pass

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
