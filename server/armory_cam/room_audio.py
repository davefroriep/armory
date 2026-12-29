"""Rolling 14-day PowerConf S330 room audio capture and on-demand window extraction.

Keeps saved workout clips silent by default (`-an`) while buffering PowerConf S330
room microphone audio into 10s mono AAC chunks (`audio_tapes/YYYY-MM-DD/aud_<startMs>_<endMs>.m4a`)
and a 35s RAM tail ring for sub-second clip responsiveness.
"""

from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta
import logging
from pathlib import Path
import queue
import re
import shutil
import struct
import subprocess
import threading
import time
from typing import Sequence
import uuid
import wave

import numpy as np


_SEG_NAME_RE = re.compile(r"^(raw_aud|aud|ref)_(\d+)_(\d+)\.m4a$")


def _m4a_audio_signature(path: Path) -> tuple[str, int, int] | None:
    """Fast (<0.1 ms) MP4/M4A AAC `(codec, channels, sample_rate)` signature via `mp4a` atom."""
    try:
        sz = path.stat().st_size
        if sz < 64:
            return None
        with path.open("rb") as fh:
            head = fh.read(16_384)
            idx = head.find(b"mp4a")
            buf = head
            if (idx < 4 or idx + 30 > len(head)) and sz > 16_384:
                fh.seek(max(0, sz - 16_384))
                buf = fh.read(16_384)
                idx = buf.find(b"mp4a")
            if idx >= 4 and idx + 30 <= len(buf):
                channels = struct.unpack(">H", buf[idx + 20 : idx + 22])[0]
                sample_rate = struct.unpack(">H", buf[idx + 28 : idx + 30])[0]
                if 1 <= channels <= 8 and 8000 <= sample_rate <= 96000:
                    return ("aac", int(channels), int(sample_rate))
    except Exception:
        return None
    return None


class RoomAudioRecorder:
    """Thread-safe rolling room audio recorder, extractor, and 14-day retention pruner."""

    def __init__(
        self,
        root_dir: Path,
        ffmpeg_bin: str = "ffmpeg",
        segment_sec: float = 10.0,
        retention_days: int = 14,
        bitrate: str = "96k",
        ram_tail_sec: float = 35.0,
        sync_offset_ms: int = 0,
        ref_active_rms: float = 0.00025,
        activity_gated: bool = False,
        pre_roll_sec: float = 15.0,
        mic_active_rms: float = 0.04,
        min_segment_ms: int = 500,
        raw_backup_root: Path | str | None = None,
        raw_segment_sec: float = 60.0,
        raw_bitrate: str = "64k",
    ) -> None:
        self.root = Path(root_dir).resolve()
        self.audio_tapes_root = self.root / "audio_tapes"
        self.previews_root = self.root / "previews"
        self.audio_tapes_root.mkdir(parents=True, exist_ok=True)
        self.previews_root.mkdir(parents=True, exist_ok=True)

        self.ffmpeg = str(ffmpeg_bin or "ffmpeg")
        self.segment_sec = max(2.0, float(segment_sec))
        self.retention_days = max(1, int(retention_days))
        self.bitrate = str(bitrate or "96k")
        self.ram_tail_ms = max(10_000, int(round(ram_tail_sec * 1000.0)))
        self.sync_offset_ms = max(-3000, min(3000, int(sync_offset_ms)))
        self.ref_active_rms = float(ref_active_rms)
        self.activity_gated = bool(activity_gated)
        self.pre_roll_ms = max(0, int(round(pre_roll_sec * 1000.0)))
        self.mic_active_rms = float(mic_active_rms)
        self.min_segment_ms = max(0, int(min_segment_ms))
        self.raw_segment_sec = max(5.0, float(raw_segment_sec))
        self.raw_bitrate = str(raw_bitrate or "64k")
        self._raw_backup_root: Path | None = (
            Path(raw_backup_root).resolve() if raw_backup_root else None
        )
        self.log = logging.getLogger("armory-room-audio")

        self._lock = threading.Lock()
        self._recent_blocks: deque[tuple[int, int, int, bytes]] = deque()
        self._cur_chunks: list[bytes] = []
        self._cur_start_ms: int = 0
        self._cur_end_ms: int = 0
        self._cur_sr: int = 0
        self._cur_samples: int = 0
        self._activity_hold_until_ms: int = 0
        self._was_active: bool = False

        # Continuous raw 24/7 audio buffer (written to S:\ArmoryCam_Raw247\s330_audio when enabled)
        self._raw_chunks: list[bytes] = []
        self._raw_start_ms: int = 0
        self._raw_end_ms: int = 0
        self._raw_sr: int = 0
        self._raw_samples: int = 0

        # Secondary paired Denon Line-In reference archiver (writes ref_*.m4a ONLY when music is playing)
        self._ref_chunks: list[bytes] = []
        self._ref_start_ms: int = 0
        self._ref_end_ms: int = 0
        self._ref_sr: int = 0
        self._ref_samples: int = 0
        self._ref_hold_until_ms: int = 0

        self._write_q: queue.Queue[tuple[int, int, int, bytes, str] | None] = queue.Queue(maxsize=48)
        self._stop_event = threading.Event()
        self._worker: threading.Thread | None = None
        self._started = False

    def start(self) -> None:
        with self._lock:
            if self._started:
                return
            self._started = True
            self._stop_event.clear()
            self._worker = threading.Thread(target=self._writer_loop, name="armory-room-audio", daemon=True)
            self._worker.start()

    def stop(self) -> None:
        self.flush_now(blocking=False)
        with self._lock:
            if not self._started:
                return
            self._started = False
            self._stop_event.set()
            w = self._worker
            self._worker = None
        try:
            self._write_q.put_nowait(None)
        except queue.Full:
            pass
        if w is not None:
            w.join(timeout=3.0)

    def _enqueue_locked(self, block: tuple[int, int, int, bytes, str]) -> None:
        if not self._started:
            return
        try:
            self._write_q.put_nowait(block)
        except queue.Full:
            try:
                _ = self._write_q.get_nowait()
            except queue.Empty:
                pass
            try:
                self._write_q.put_nowait(block)
            except queue.Full:
                pass

    def _pop_pending_locked(self, *, allow_short: bool = False) -> tuple[int, int, int, bytes, str] | None:
        if not self._cur_chunks or self._cur_samples <= 0 or self._cur_sr <= 0:
            self._cur_chunks.clear()
            self._cur_samples = 0
            return None
        wall_dur_ms = max(0, self._cur_end_ms - self._cur_start_ms)
        sample_dur_ms = int(round((self._cur_samples * 1000.0) / float(self._cur_sr)))
        raw = b"".join(self._cur_chunks)
        block = (self._cur_start_ms, self._cur_end_ms, self._cur_sr, raw, "aud")
        self._cur_chunks.clear()
        self._cur_samples = 0
        self._cur_start_ms = 0
        self._cur_end_ms = 0
        if (not allow_short) and self.min_segment_ms > 0 and max(wall_dur_ms, sample_dur_ms) < self.min_segment_ms:
            return None
        return block

    def set_raw_backup_root(self, raw_backup_root: Path | str | None) -> None:
        """Enable or update the continuous 24/7 raw audio destination directory."""
        next_root = Path(raw_backup_root).resolve() if raw_backup_root else None
        pending: tuple[int, int, int, bytes, str] | None = None
        prev_root: Path | None = None
        with self._lock:
            prev_root = self._raw_backup_root
            if prev_root == next_root:
                return
            if self._raw_chunks and prev_root is not None:
                pending = self._pop_pending_raw_locked(allow_short=True)
            else:
                self._raw_chunks.clear()
                self._raw_samples = 0
                self._raw_start_ms = 0
                self._raw_end_ms = 0
            self._raw_backup_root = next_root
        if pending is not None and prev_root is not None:
            self._write_block_to_disk(pending, root_override=prev_root)

    def _pop_pending_raw_locked(self, *, allow_short: bool = False) -> tuple[int, int, int, bytes, str] | None:
        if not self._raw_chunks or self._raw_samples <= 0 or self._raw_sr <= 0:
            self._raw_chunks.clear()
            self._raw_samples = 0
            return None
        wall_dur_ms = max(0, self._raw_end_ms - self._raw_start_ms)
        sample_dur_ms = int(round((self._raw_samples * 1000.0) / float(self._raw_sr)))
        raw = b"".join(self._raw_chunks)
        block = (self._raw_start_ms, self._raw_end_ms, self._raw_sr, raw, "raw_aud")
        self._raw_chunks.clear()
        self._raw_samples = 0
        self._raw_start_ms = 0
        self._raw_end_ms = 0
        if (not allow_short) and self.min_segment_ms > 0 and max(wall_dur_ms, sample_dur_ms) < self.min_segment_ms:
            return None
        return block

    def _pop_pending_ref_locked(self, *, allow_short: bool = False) -> tuple[int, int, int, bytes, str] | None:
        if not self._ref_chunks or self._ref_samples <= 0 or self._ref_sr <= 0:
            self._ref_chunks.clear()
            self._ref_samples = 0
            return None
        wall_dur_ms = max(0, self._ref_end_ms - self._ref_start_ms)
        sample_dur_ms = int(round((self._ref_samples * 1000.0) / float(self._ref_sr)))
        raw = b"".join(self._ref_chunks)
        block = (self._ref_start_ms, self._ref_end_ms, self._ref_sr, raw, "ref")
        self._ref_chunks.clear()
        self._ref_samples = 0
        self._ref_start_ms = 0
        self._ref_end_ms = 0
        if (not allow_short) and self.min_segment_ms > 0 and max(wall_dur_ms, sample_dur_ms) < self.min_segment_ms:
            return None
        return block

    def push_ref_pcm(self, mono_f32: np.ndarray, sr: int, wall_end_s: float | None = None) -> None:
        """Archive paired Denon Line-In mono PCM (`ref_*.m4a`) ONLY while music is actively playing."""
        arr = np.asarray(mono_f32, dtype=np.float32).reshape(-1)
        if arr.size == 0 or sr <= 0:
            return
        now_s = time.time() if wall_end_s is None else float(wall_end_s)
        end_ms = int(round(now_s * 1000.0))
        dur_ms = max(1, int(round((arr.size * 1000.0) / float(sr))))
        start_ms = end_ms - dur_ms
        rms = float(np.sqrt(np.mean(arr * arr)))

        completed: tuple[int, int, int, bytes, str] | None = None
        with self._lock:
            if rms >= self.ref_active_rms:
                self._ref_hold_until_ms = end_ms + 3_000
            if end_ms > self._ref_hold_until_ms:
                if self._ref_chunks:
                    completed = self._pop_pending_ref_locked()
                    if completed is not None:
                        self._enqueue_locked(completed)
                return

            pcm_i16 = np.round(np.clip(arr, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
            if self._ref_chunks and (self._ref_sr != int(sr) or abs(start_ms - self._ref_end_ms) > 1500):
                completed = self._pop_pending_ref_locked()
            if not self._ref_chunks:
                self._ref_start_ms = start_ms
                self._ref_sr = int(sr)
            self._ref_end_ms = end_ms
            self._ref_samples += int(arr.size)
            self._ref_chunks.append(pcm_i16)
            if completed is None and (self._ref_samples / float(self._ref_sr)) >= self.segment_sec:
                completed = self._pop_pending_ref_locked()
            if completed is not None:
                self._enqueue_locked(completed)

    def mark_activity(self, hold_sec: float = 45.0, now_s: float | None = None) -> None:
        """Keep disk archiving active for `hold_sec` (used by motion, workouts, music, and voice)."""
        now_ms = int(round((time.time() if now_s is None else float(now_s)) * 1000.0))
        until_ms = now_ms + int(round(max(1.0, float(hold_sec)) * 1000.0))
        with self._lock:
            if until_ms > self._activity_hold_until_ms:
                self._activity_hold_until_ms = until_ms

    def push_pcm(self, mono_f32: np.ndarray, sr: int, wall_end_s: float | None = None) -> None:
        """Append mono float32 microphone samples into the RAM tail & activity-gated disk segmenter."""
        arr = np.asarray(mono_f32, dtype=np.float32).reshape(-1)
        if arr.size == 0 or sr <= 0:
            return
        now_s = time.time() if wall_end_s is None else float(wall_end_s)
        end_ms = int(round(now_s * 1000.0))
        dur_ms = max(1, int(round((arr.size * 1000.0) / float(sr))))
        start_ms = end_ms - dur_ms
        rms = float(np.sqrt(np.mean(arr * arr)))
        pcm_i16 = np.round(np.clip(arr, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()

        completed: tuple[int, int, int, bytes, str] | None = None
        raw_completed: tuple[int, int, int, bytes, str] | None = None
        with self._lock:
            self._recent_blocks.append((start_ms, end_ms, int(sr), pcm_i16))
            cutoff_ms = end_ms - self.ram_tail_ms
            while self._recent_blocks and self._recent_blocks[0][1] < cutoff_ms:
                self._recent_blocks.popleft()

            if self._raw_backup_root is not None:
                if self._raw_chunks and (self._raw_sr != int(sr) or abs(start_ms - self._raw_end_ms) > 1500):
                    raw_completed = self._pop_pending_raw_locked()
                if not self._raw_chunks:
                    self._raw_start_ms = start_ms
                    self._raw_sr = int(sr)
                self._raw_end_ms = end_ms
                self._raw_samples += int(arr.size)
                self._raw_chunks.append(pcm_i16)
                if raw_completed is None and (self._raw_samples / float(self._raw_sr)) >= self.raw_segment_sec:
                    raw_completed = self._pop_pending_raw_locked()
                if raw_completed is not None:
                    self._enqueue_locked(raw_completed)

            was_active = self._was_active
            if self.activity_gated:
                if rms >= self.mic_active_rms and (end_ms + 45_000) > self._activity_hold_until_ms:
                    self._activity_hold_until_ms = end_ms + 45_000
                is_active = (end_ms <= self._activity_hold_until_ms) or (end_ms <= self._ref_hold_until_ms)
                if not is_active:
                    self._was_active = False
                    if self._cur_chunks:
                        completed = self._pop_pending_locked()
                        if completed is not None:
                            self._enqueue_locked(completed)
                    return
                self._was_active = True

            if self._cur_chunks and (self._cur_sr != int(sr) or abs(start_ms - self._cur_end_ms) > 1500):
                completed = self._pop_pending_locked()

            if (not was_active) and (not self._cur_chunks) and self.activity_gated and self.pre_roll_ms > 0:
                pre_cut = start_ms - self.pre_roll_ms
                for bs, be, bsr, bpcm in self._recent_blocks:
                    if bsr != int(sr) or be <= pre_cut or be > start_ms:
                        continue
                    if self._cur_chunks and abs(bs - self._cur_end_ms) > 1500:
                        self._cur_chunks.clear()
                        self._cur_samples = 0
                    if not self._cur_chunks:
                        self._cur_start_ms = bs
                        self._cur_sr = int(bsr)
                    self._cur_end_ms = be
                    self._cur_samples += len(bpcm) // 2
                    self._cur_chunks.append(bpcm)

            if not self._cur_chunks:
                self._cur_start_ms = start_ms
                self._cur_sr = int(sr)
            self._cur_end_ms = end_ms
            self._cur_samples += int(arr.size)
            self._cur_chunks.append(pcm_i16)

            if completed is None and (self._cur_samples / float(self._cur_sr)) >= self.segment_sec:
                completed = self._pop_pending_locked()

            if completed is not None:
                self._enqueue_locked(completed)

    def flush_now(self, *, blocking: bool = True) -> Path | None:
        """Flush any buffered samples cleanly to disk (optionally synchronously)."""
        with self._lock:
            block = self._pop_pending_locked(allow_short=True)
            ref_block = self._pop_pending_ref_locked(allow_short=True)
            raw_block = self._pop_pending_raw_locked(allow_short=True) if self._raw_backup_root is not None else None
        out_p: Path | None = None
        if block is not None:
            if blocking:
                out_p = self._write_block_to_disk(block)
            else:
                with self._lock:
                    self._enqueue_locked(block)
        if ref_block is not None:
            if blocking:
                self._write_block_to_disk(ref_block)
            else:
                with self._lock:
                    self._enqueue_locked(ref_block)
        if raw_block is not None:
            if blocking:
                self._write_block_to_disk(raw_block)
            else:
                with self._lock:
                    self._enqueue_locked(raw_block)
        return out_p

    def _write_block_to_disk(
        self,
        block: tuple[int, int, int, bytes] | tuple[int, int, int, bytes, str],
        *,
        root_override: Path | None = None,
    ) -> Path | None:
        if len(block) >= 5:
            start_ms, end_ms, sr, pcm_bytes, prefix = block[0], block[1], block[2], block[3], block[4]
        else:
            start_ms, end_ms, sr, pcm_bytes = block[0], block[1], block[2], block[3]
            prefix = "aud"
        if not pcm_bytes or end_ms <= start_ms or sr <= 0:
            return None
        day_str = datetime.fromtimestamp(start_ms / 1000.0).strftime("%Y-%m-%d")
        if prefix == "raw_aud":
            with self._lock:
                raw_root = root_override or self._raw_backup_root
            if raw_root is None:
                return None
            day_dir = raw_root / day_str
            enc_bitrate = self.raw_bitrate
        else:
            day_dir = self.audio_tapes_root / day_str
            enc_bitrate = self.bitrate
        day_dir.mkdir(parents=True, exist_ok=True)
        out_path = day_dir / f"{prefix}_{start_ms}_{end_ms}.m4a"
        tmp_path = day_dir / f".tmp_{prefix}_{start_ms}_{end_ms}_{uuid.uuid4().hex[:6]}.m4a"
        cmd = [
            self.ffmpeg,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "s16le",
            "-ar",
            str(sr),
            "-ac",
            "1",
            "-i",
            "pipe:0",
            "-c:a",
            "aac",
            "-b:a",
            enc_bitrate,
            "-movflags",
            "+faststart",
            str(tmp_path),
        ]
        try:
            res = subprocess.run(cmd, input=pcm_bytes, capture_output=True, timeout=30)
            if res.returncode != 0 or not tmp_path.is_file() or tmp_path.stat().st_size == 0:
                self.log.warning("RoomAudio encode failed: %s", res.stderr.decode("utf-8", errors="ignore").strip())
                tmp_path.unlink(missing_ok=True)
                return None
            tmp_path.replace(out_path)
            return out_path
        except Exception as exc:
            self.log.warning("RoomAudio write error: %s", exc)
            tmp_path.unlink(missing_ok=True)
            return None

    def _writer_loop(self) -> None:
        while not self._stop_event.is_set() or not self._write_q.empty():
            try:
                item = self._write_q.get(timeout=0.5)
            except queue.Empty:
                continue
            if item is None:
                continue
            self._write_block_to_disk(item)

    def _find_disk_segments(
        self,
        start_ms: int,
        end_ms: int,
        extra_roots: Sequence[Path | str] | None = None,
    ) -> list[tuple[int, int, Path]]:
        if end_ms <= start_ms:
            return []
        roots: list[tuple[Path, tuple[str, ...], int]] = []
        if self.audio_tapes_root.exists():
            roots.append((self.audio_tapes_root, ("aud_*.m4a",), 0))
        seen_roots = {self.audio_tapes_root.resolve()} if self.audio_tapes_root.exists() else set()
        candidate_extras: list[Path] = []
        if extra_roots:
            for r in extra_roots:
                if r:
                    candidate_extras.append(Path(r).resolve())
        with self._lock:
            if self._raw_backup_root is not None:
                candidate_extras.append(self._raw_backup_root)
        for er in candidate_extras:
            if er in seen_roots or not er.exists():
                continue
            seen_roots.add(er)
            roots.append((er, ("aud_*.m4a", "raw_aud_*.m4a"), 1))
        if not roots:
            return []

        d0 = datetime.fromtimestamp(max(0, start_ms - 60_000) / 1000.0).date()
        d1 = datetime.fromtimestamp(max(0, end_ms + 60_000) / 1000.0).date()
        found: list[tuple[int, int, int, Path]] = []
        cur = d0
        while cur <= d1:
            day_str = cur.strftime("%Y-%m-%d")
            for root_p, patterns, prio in roots:
                day_dir = root_p / day_str
                if not day_dir.is_dir():
                    continue
                for pat in patterns:
                    for p in day_dir.glob(pat):
                        m = _SEG_NAME_RE.match(p.name)
                        if not m or m.group(1) not in ("aud", "raw_aud"):
                            continue
                        s_ms = int(m.group(2))
                        e_ms = int(m.group(3))
                        try:
                            sz = p.stat().st_size
                        except OSError:
                            continue
                        if e_ms > start_ms and s_ms < end_ms and sz > 128:
                            found.append((s_ms, e_ms, prio, p))
            cur += timedelta(days=1)
        # Prefer primary aud_* (prio=0) over raw_aud_* (prio=1) when intervals overlap
        found.sort(key=lambda item: (item[0], item[2], -item[1]))
        return [(s, e, p) for s, e, _prio, p in found]

    def _snapshot_ram_blocks(self, start_ms: int, end_ms: int) -> list[tuple[int, int, int, bytes]]:
        with self._lock:
            return [
                blk
                for blk in self._recent_blocks
                if blk[1] > start_ms and blk[0] < end_ms
            ]

    def has_audio(
        self,
        start_ms: int,
        end_ms: int,
        extra_roots: Sequence[Path | str] | None = None,
    ) -> bool:
        """Return True if disk segments or RAM tail cover >= 300ms within `[start_ms, end_ms]`."""
        s_ms = int(start_ms)
        e_ms = int(end_ms)
        if e_ms <= s_ms:
            return False
        overlap_ms = 0
        disk_segs = (
            self._find_disk_segments(s_ms, e_ms, extra_roots=extra_roots)
            if extra_roots is not None
            else self._find_disk_segments(s_ms, e_ms)
        )
        for ds, de, _p in disk_segs:
            overlap_ms += max(0, min(e_ms, de) - max(s_ms, ds))
            if overlap_ms >= 300:
                return True
        covered_until = max((de for _ds, de, _p in disk_segs), default=s_ms)
        for rs, re_ms, _sr, _raw in self._snapshot_ram_blocks(covered_until, e_ms):
            overlap_ms += max(0, min(e_ms, re_ms) - max(s_ms, rs))
            if overlap_ms >= 300:
                return True
        return False

    def extract_window_m4a(
        self,
        start_ms: int,
        end_ms: int,
        out_path: Path,
        *,
        apply_sync_offset: bool = True,
        sync_offset_ms_override: int | None = None,
        extra_roots: Sequence[Path | str] | None = None,
    ) -> bool:
        """Extract wall-clock aligned `[start_ms, end_ms]` PowerConf S330 AAC audio to `out_path`.

        Sign convention matches FFmpeg/VLC: negative `sync_offset_ms` (e.g. `-570`) shifts
        audio EARLIER relative to video by seeking forward (`start_ms - sync_offset_ms`) in
        the audio tape, compensating for RTSP video buffer lead vs room mic latency.
        """
        if apply_sync_offset:
            offset = int(sync_offset_ms_override) if sync_offset_ms_override is not None else int(self.sync_offset_ms)
        else:
            offset = 0
        s_ms = int(start_ms) - offset
        e_ms = max(s_ms + 500, int(end_ms) - offset)
        dur_sec = max(0.5, (e_ms - s_ms) / 1000.0)

        disk_segs = (
            self._find_disk_segments(s_ms, e_ms, extra_roots=extra_roots)
            if extra_roots is not None
            else self._find_disk_segments(s_ms, e_ms)
        )
        covered_until = max((seg[1] for seg in disk_segs), default=s_ms)
        ram_blocks = self._snapshot_ram_blocks(covered_until, e_ms)
        if not disk_segs and not ram_blocks:
            return False

        out_path.parent.mkdir(parents=True, exist_ok=True)
        uid = uuid.uuid4().hex[:8]
        tmp_wav: Path | None = None
        tmp_parts: list[tuple[int, int, Path]] = list(disk_segs)

        try:
            if ram_blocks:
                target_sr = ram_blocks[0][2]
                same_sr_chunks = [b[3] for b in ram_blocks if b[2] == target_sr]
                if same_sr_chunks:
                    ram_s = ram_blocks[0][0]
                    ram_e = max(b[1] for b in ram_blocks if b[2] == target_sr)
                    tmp_wav = out_path.with_name(f".ram_{uid}.wav")
                    with wave.open(str(tmp_wav), "wb") as wf:
                        wf.setnchannels(1)
                        wf.setsampwidth(2)
                        wf.setframerate(target_sr)
                        wf.writeframes(b"".join(same_sr_chunks))
                    tmp_parts.append((ram_s, ram_e, tmp_wav))

            if not tmp_parts:
                return False
            tmp_parts.sort(key=lambda item: (item[0], -item[1]))

            # Build strictly non-overlapping, gap-accurate timeline slices covering [s_ms, e_ms]
            # Tuple: (kind, seek_sec, take_sec, path, file_span_sec)
            timeline_ops: list[tuple[str, float, float, Path | None, float]] = []
            cur_ms = s_ms
            for ps, pe, p in tmp_parts:
                if cur_ms >= e_ms - 40:
                    break
                if pe <= cur_ms + 40:
                    continue
                if ps > cur_ms + 40:
                    gap_ms = min(e_ms, ps) - cur_ms
                    if gap_ms >= 40:
                        timeline_ops.append(("gap", 0.0, gap_ms / 1000.0, None, 0.0))
                        cur_ms += gap_ms
                if cur_ms >= e_ms - 40:
                    break
                seg_seek_s = max(0.0, (cur_ms - ps) / 1000.0)
                seg_take_ms = min(pe, e_ms) - cur_ms
                if seg_take_ms >= 40:
                    file_span_s = max(0.0, (pe - ps) / 1000.0)
                    timeline_ops.append(("seg", seg_seek_s, seg_take_ms / 1000.0, p, file_span_s))
                    cur_ms += seg_take_ms

            if not any(op[0] == "seg" for op in timeline_ops):
                return False

            tmp_out = out_path.with_name(f".aud_{uid}.m4a")
            concat_txt: Path | None = None
            try:
                # Fast path (CM-8): stream-copy via FFmpeg concat demuxer when all slices are
                # gap-free .m4a chunks sharing identical AAC codec, channel count, and sample rate.
                has_trailing_gap = cur_ms < (e_ms - 250)
                all_m4a_segs = (
                    not has_trailing_gap
                    and all(
                        op_kind == "seg" and op_path is not None and op_path.suffix.lower() == ".m4a"
                        for op_kind, _os, _od, op_path, _fs in timeline_ops
                    )
                )
                if all_m4a_segs:
                    sigs = {
                        _m4a_audio_signature(op_path)
                        for _ok, _os, _od, op_path, _fs in timeline_ops
                        if op_path is not None
                    }
                    if len(sigs) == 1 and None not in sigs:
                        concat_txt = out_path.with_name(f".cat_{uid}.txt")
                        cat_lines: list[str] = []
                        for _ok, op_seek, op_dur, op_path, file_span_s in timeline_ops:
                            assert op_path is not None
                            esc_p = op_path.resolve().as_posix().replace("'", r"'\''")
                            cat_lines.append(f"file '{esc_p}'")
                            if op_seek > 0.04:
                                cat_lines.append(f"inpoint {op_seek:.3f}")
                            if file_span_s > 0.1 and (op_seek + op_dur) < (file_span_s - 0.05):
                                cat_lines.append(f"outpoint {op_seek + op_dur:.3f}")
                        concat_txt.write_text("\n".join(cat_lines) + "\n", encoding="utf-8")
                        copy_cmd = [
                            self.ffmpeg,
                            "-y",
                            "-hide_banner",
                            "-loglevel",
                            "error",
                            "-f",
                            "concat",
                            "-safe",
                            "0",
                            "-i",
                            str(concat_txt),
                            "-vn",
                            "-c:a",
                            "copy",
                            "-t",
                            f"{dur_sec:.3f}",
                            "-movflags",
                            "+faststart",
                            str(tmp_out),
                        ]
                        c_res = subprocess.run(
                            copy_cmd,
                            capture_output=True,
                            text=True,
                            encoding="utf-8",
                            errors="replace",
                            timeout=30,
                        )
                        if c_res.returncode == 0 and tmp_out.is_file() and tmp_out.stat().st_size > 128:
                            tmp_out.replace(out_path)
                            return True
                        self.log.debug(
                            "RoomAudio concat stream-copy fallback (%d chunks): %s",
                            len(timeline_ops),
                            c_res.stderr.strip(),
                        )
                        tmp_out.unlink(missing_ok=True)

                is_simple_contiguous = (
                    len(timeline_ops) == 1 and timeline_ops[0][0] == "seg"
                )
                if is_simple_contiguous:
                    _kind, seg_seek_s, _seg_take_s, p, _fs = timeline_ops[0]
                    assert p is not None
                    cmd = [
                        self.ffmpeg,
                        "-y",
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        "-i",
                        str(p),
                        *(["-ss", f"{seg_seek_s:.3f}"] if seg_seek_s > 0.04 else []),
                        "-af",
                        "aresample=48000,apad",
                        "-t",
                        f"{dur_sec:.3f}",
                        "-ac",
                        "1",
                        "-ar",
                        "48000",
                        "-c:a",
                        "aac",
                        "-b:a",
                        self.bitrate,
                        "-movflags",
                        "+faststart",
                        str(tmp_out),
                    ]
                else:
                    inp_args: list[str] = []
                    fc_parts: list[str] = []
                    concat_labels: list[str] = []
                    in_idx = 0
                    for op_i, (op_kind, op_seek, op_dur, op_path, _fs) in enumerate(timeline_ops):
                        lbl = f"a{op_i}"
                        if op_kind == "gap":
                            fc_parts.append(
                                f"anullsrc=channel_layout=mono:sample_rate=48000:d={op_dur:.3f}[{lbl}]"
                            )
                        else:
                            assert op_path is not None
                            if op_seek > 0.04:
                                inp_args.extend(["-ss", f"{op_seek:.3f}"])
                            inp_args.extend(["-t", f"{op_dur:.3f}", "-i", str(op_path)])
                            fc_parts.append(
                                f"[{in_idx}:a:0]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=mono,asetpts=PTS-STARTPTS[{lbl}]"
                            )
                            in_idx += 1
                        concat_labels.append(f"[{lbl}]")
                    fc_parts.append(
                        f"{''.join(concat_labels)}concat=n={len(concat_labels)}:v=0:a=1,apad[aout]"
                    )
                    cmd = [
                        self.ffmpeg,
                        "-y",
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        *inp_args,
                        "-filter_complex",
                        ";".join(fc_parts),
                        "-map",
                        "[aout]",
                        "-t",
                        f"{dur_sec:.3f}",
                        "-ac",
                        "1",
                        "-ar",
                        "48000",
                        "-c:a",
                        "aac",
                        "-b:a",
                        self.bitrate,
                        "-movflags",
                        "+faststart",
                        str(tmp_out),
                    ]
                res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=45)
                if res.returncode != 0 or not tmp_out.is_file() or tmp_out.stat().st_size == 0:
                    self.log.warning("RoomAudio extract failed: %s", res.stderr.strip())
                    tmp_out.unlink(missing_ok=True)
                    return False
                tmp_out.replace(out_path)
                return True
            finally:
                tmp_out.unlink(missing_ok=True)
                if concat_txt is not None:
                    concat_txt.unlink(missing_ok=True)
        finally:
            if tmp_wav is not None:
                tmp_wav.unlink(missing_ok=True)

    def prune(self, now_s: float, retention_days: int | None = None, *, max_gb: float | None = None) -> None:
        """Remove audio tape segments older than `retention_days` and enforce optional `max_gb` cap."""
        days = max(1, int(retention_days if retention_days is not None else self.retention_days))
        cutoff_s = float(now_s) - (days * 86_400)
        cutoff_ms = int(cutoff_s * 1000.0)
        if self.audio_tapes_root.exists():
            for pat in ("aud_*.m4a", "ref_*.m4a"):
                for p in list(self.audio_tapes_root.rglob(pat)):
                    try:
                        m = _SEG_NAME_RE.match(p.name)
                        expired = (int(m.group(3)) < cutoff_ms) if m else (p.stat().st_mtime < cutoff_s)
                        if expired:
                            p.unlink(missing_ok=True)
                    except OSError:
                        pass
            for p in list(self.audio_tapes_root.rglob(".tmp_*")):
                try:
                    if p.stat().st_mtime < float(now_s) - 300:
                        p.unlink(missing_ok=True)
                except OSError:
                    pass
            if max_gb is not None and max_gb > 0:
                cap_bytes = max(256 * (1024**2), int(float(max_gb) * (1024**3)))
                keep_recent = {
                    datetime.fromtimestamp(float(now_s)).strftime("%Y-%m-%d"),
                    datetime.fromtimestamp(float(now_s) - 86_400).strftime("%Y-%m-%d"),
                }
                day_dirs: list[tuple[str, Path, int]] = []
                for d in sorted(self.audio_tapes_root.iterdir()):
                    if not d.is_dir():
                        continue
                    sz = 0
                    for f in d.rglob("*"):
                        if f.is_file():
                            try:
                                sz += f.stat().st_size
                            except OSError:
                                pass
                    day_dirs.append((d.name, d, sz))
                total_bytes = sum(x[2] for x in day_dirs)
                for day_name, dpath, sz in day_dirs:
                    if total_bytes <= cap_bytes:
                        break
                    if day_name in keep_recent:
                        continue
                    shutil.rmtree(dpath, ignore_errors=True)
                    total_bytes -= sz
            for d in sorted(self.audio_tapes_root.iterdir(), reverse=True):
                if d.is_dir():
                    try:
                        if not any(d.iterdir()):
                            d.rmdir()
                    except OSError:
                        pass

        if self.previews_root.exists():
            prev_cutoff_s = float(now_s) - (24 * 3600)
            for p in list(self.previews_root.glob("aud_*.m4a")):
                try:
                    if p.stat().st_mtime < prev_cutoff_s:
                        p.unlink(missing_ok=True)
                except OSError:
                    pass
