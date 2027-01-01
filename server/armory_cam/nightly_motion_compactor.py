"""Nightly 1:00 AM motion + YOLO person-tag compactor with baked-in room audio.

Scans 24/7 low-drain raw Matroska chunks (`S:\\ArmoryCam_Raw247\\<slug>\\raw_*.mkv`),
detects motion windows across all enabled physical + virtual views (using CUDA
keyframe-only decoding when available, with CPU fallback), subtracts already-recorded
workout intervals, tags each kept motion window with `yolo11n-pose.pt` person
detection (WITHOUT ever dropping non-person events like leaks, fire, or broken cables),
muxes wall-clock-aligned PowerConf S330 room audio (with camera audio fallback)
into single self-contained 2-second MPEG-TS segments inside `tapes/motion_YYYY-MM-DD`,
populates `thumbs/YYYY-MM-DD.db`, and cleans up completed past-day raw buffers.
"""

from __future__ import annotations

import argparse
import bisect
import csv
from datetime import date, datetime, timedelta
import json
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Callable, Sequence
import uuid

import cv2
import numpy as np

try:
    from .file_locks import InterProcessFileLock
    from .room_audio import RoomAudioRecorder
    from .thumb_store import ThumbStore
except ImportError:
    from file_locks import InterProcessFileLock
    from room_audio import RoomAudioRecorder
    from thumb_store import ThumbStore


_RAW_CHUNK_RE = re.compile(r"^raw_(\d{8})_(\d{6})\.(mkv|mp4|ts)$")
_SEG_TS_RE = re.compile(r"^seg_(\d{8})_(\d{6})\.ts$")
_DAY_DIR_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

SCAN_FRAME_W = 480
SCAN_FRAME_H = 270
DEFAULT_RAW_CHUNK_SEC = 300.0
DEFAULT_PRE_ROLL_SEC = 12
DEFAULT_POST_ROLL_SEC = 18
DEFAULT_MERGE_GAP_SEC = 10
MIN_WINDOW_MS = 4_000
MAX_WINDOW_MS = 300_000

_YOLO_CACHE: dict[str, Any] = {"loaded_path": "", "model": None, "device": "cpu"}
_YOLO_LOCK = threading.Lock()


def _server_helpers():
    """Lazy import shared transform/motion/slug helpers from armory_cam_server."""
    try:
        from . import armory_cam_server as ac
    except ImportError:
        import armory_cam_server as ac
    return ac


def parse_raw_chunk_start_ms(path: Path | str) -> int | None:
    """Parse `raw_YYYYMMDD_HHMMSS.mkv` filename into epoch milliseconds."""
    name = Path(path).name
    m = _RAW_CHUNK_RE.match(name)
    if not m:
        return None
    try:
        dt = datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
        return int(round(dt.timestamp() * 1000.0))
    except ValueError:
        return None


def probe_media_info(path: Path, ffprobe_bin: str = "ffprobe") -> dict[str, Any]:
    """Return `durationSec`, `startTimeSec`, `hasAudio`, `width`, and `height` for a media file."""
    out = {"durationSec": 0.0, "startTimeSec": 0.0, "hasAudio": False, "width": 0, "height": 0}
    if not path.is_file():
        return out
    try:
        raw = subprocess.check_output(
            [
                ffprobe_bin,
                "-v",
                "error",
                "-show_entries",
                "format=duration,start_time:stream=codec_type,width,height,start_time,duration",
                "-of",
                "json",
                str(path),
            ],
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        obj = json.loads(raw or "{}")
        fmt = obj.get("format") or {}
        dur = float(fmt.get("duration") or 0.0)
        if np.isfinite(dur) and dur > 0:
            out["durationSec"] = dur
        fmt_st: float | None = None
        if fmt.get("start_time") is not None:
            try:
                v = float(fmt["start_time"])
                if np.isfinite(v):
                    fmt_st = v
            except (TypeError, ValueError):
                pass
        vid_st: float | None = None
        seen_video = False
        for st in obj.get("streams") or []:
            ctype = str(st.get("codec_type") or "")
            if ctype == "audio":
                out["hasAudio"] = True
            elif ctype == "video" and not seen_video:
                seen_video = True
                out["width"] = int(st.get("width") or 0)
                out["height"] = int(st.get("height") or 0)
                if st.get("start_time") is not None:
                    try:
                        sv = float(st["start_time"])
                        if np.isfinite(sv):
                            vid_st = sv
                    except (TypeError, ValueError):
                        pass
                if out["durationSec"] <= 0 and st.get("duration") is not None:
                    try:
                        sd = float(st["duration"])
                        if np.isfinite(sd) and sd > 0:
                            out["durationSec"] = sd
                    except (TypeError, ValueError):
                        pass
        if vid_st is not None:
            out["startTimeSec"] = vid_st
        elif fmt_st is not None:
            out["startTimeSec"] = fmt_st
    except Exception:
        pass
    return out


def _load_raw247_audio_sync_offset_ms(root_dir: Path, default: int = 0) -> int:
    """Read offline `raw247AudioSyncOffsetMs` from `config.json` (defaults to `0`, not live-ring `-920`)."""
    cfg_path = Path(root_dir) / "config.json"
    if cfg_path.is_file():
        try:
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and raw.get("raw247AudioSyncOffsetMs") is not None:
                return max(-3000, min(3000, int(raw["raw247AudioSyncOffsetMs"])))
        except Exception:
            pass
    return max(-3000, min(3000, int(default)))


def _probe_ffmpeg_cuda(ffmpeg_bin: str) -> bool:
    try:
        res = subprocess.run(
            [ffmpeg_bin, "-hide_banner", "-hwaccels"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=4,
        )
        return res.returncode == 0 and any(
            ln.strip().lower() == "cuda" for ln in (res.stdout or "").splitlines()
        )
    except Exception:
        return False


def _find_pose_model(root_dir: Path) -> Path | None:
    candidates = [
        root_dir / "models" / "pose" / "yolo11n-pose.pt",
        Path(r"S:\ArmoryCam\models\pose\yolo11n-pose.pt"),
        Path(__file__).resolve().parents[2] / "yolo11n-pose.pt",
    ]
    for p in candidates:
        try:
            if p.is_file():
                return p
        except OSError:
            continue
    return None


def _get_yolo_model(model_path: Path | None) -> tuple[Any | None, str]:
    if model_path is None or not model_path.is_file():
        return None, "cpu"
    key = str(model_path.resolve())
    with _YOLO_LOCK:
        if _YOLO_CACHE["loaded_path"] == key and _YOLO_CACHE["model"] is not None:
            return _YOLO_CACHE["model"], str(_YOLO_CACHE["device"])
        try:
            import torch
            from ultralytics import YOLO

            dev = "cuda:0" if torch.cuda.is_available() else "cpu"
            mdl = YOLO(key)
            _YOLO_CACHE["loaded_path"] = key
            _YOLO_CACHE["model"] = mdl
            _YOLO_CACHE["device"] = dev
            return mdl, dev
        except Exception as exc:
            logging.getLogger("armory-compactor").warning("YOLO load skipped (%s): %s", model_path, exc)
            return None, "cpu"


def _merge_intervals(intervals: list[tuple[int, int]], gap_ms: int = 0) -> list[tuple[int, int]]:
    if not intervals:
        return []
    ordered = sorted((int(a), int(b)) for a, b in intervals if int(b) > int(a))
    if not ordered:
        return []
    merged: list[list[int]] = [[ordered[0][0], ordered[0][1]]]
    for s, e in ordered[1:]:
        if s <= merged[-1][1] + gap_ms:
            if e > merged[-1][1]:
                merged[-1][1] = e
        else:
            merged.append([s, e])
    return [(a, b) for a, b in merged]


def _subtract_intervals(
    intervals: list[tuple[int, int]],
    subtract: list[tuple[int, int]],
    min_len_ms: int = MIN_WINDOW_MS,
) -> list[tuple[int, int]]:
    if not intervals:
        return []
    if not subtract:
        return [(a, b) for a, b in intervals if (b - a) >= min_len_ms]
    sub = _merge_intervals(subtract, gap_ms=0)
    out: list[tuple[int, int]] = []
    for a, b in intervals:
        cur_parts = [(int(a), int(b))]
        for sa, sb in sub:
            next_parts: list[tuple[int, int]] = []
            for pa, pb in cur_parts:
                if sb <= pa or sa >= pb:
                    next_parts.append((pa, pb))
                else:
                    if pa < sa:
                        next_parts.append((pa, sa))
                    if pb > sb:
                        next_parts.append((sb, pb))
            cur_parts = next_parts
            if not cur_parts:
                break
        for pa, pb in cur_parts:
            if (pb - pa) >= min_len_ms:
                out.append((pa, pb))
    return out


def load_workout_intervals_for_day(tapes_root: Path, day_str: str) -> list[tuple[int, int]]:
    """Return merged `[startMs, endMs]` intervals already captured by workout tapes on `day_str`."""
    if not tapes_root.is_dir():
        return []
    ac = _server_helpers()
    day_compact = day_str.replace("-", "")
    raw_spans: list[tuple[int, int]] = []
    try:
        day_start_ms = int(datetime.strptime(day_str, "%Y-%m-%d").timestamp() * 1000.0)
    except ValueError:
        return []
    day_end_ms = day_start_ms + 86_400_000

    for sess_dir in tapes_root.iterdir():
        if not sess_dir.is_dir() or sess_dir.name.startswith("motion_"):
            continue
        meta_path = sess_dir / "session.json"
        if meta_path.is_file():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                if isinstance(meta, dict) and meta.get("kind") == "motion":
                    continue
            except Exception:
                pass
        for cam_dir in sess_dir.iterdir():
            if not cam_dir.is_dir():
                continue
            for p in cam_dir.glob("seg_*.ts"):
                if f"_{day_compact}_" not in p.name:
                    s_ms = ac.parse_segment_start_ms(p.name)
                    if s_ms is None or s_ms >= day_end_ms or (s_ms + 3000) <= day_start_ms:
                        continue
                else:
                    s_ms = ac.parse_segment_start_ms(p.name)
                    if s_ms is None:
                        continue
                raw_spans.append((s_ms, s_ms + 2500))
    return _merge_intervals(raw_spans, gap_ms=15_000)


def heal_workout_tape_gaps_from_raw(
    tapes_root: Path,
    raw_backup_root: Path,
    day_str: str,
    phys_cams: Sequence[Any],
    *,
    ffmpeg_bin: str = "ffmpeg",
    ffprobe_bin: str = "ffprobe",
    chunks_by_slug: dict[str, list[dict[str, Any]]] | None = None,
) -> int:
    """Splice missing >10s workout tape gaps from Raw247 before 1:00 AM cleanup."""
    if not tapes_root.is_dir() or not raw_backup_root.is_dir():
        return 0
    ac = _server_helpers()
    try:
        day_dt = datetime.strptime(day_str, "%Y-%m-%d")
    except ValueError:
        return 0
    day_start_ms = int(day_dt.timestamp() * 1000.0)
    day_end_ms = day_start_ms + 86_400_000
    max_sess_ms = 4 * 3600 * 1000

    healed_total = 0
    for sess_dir in sorted(tapes_root.iterdir()):
        if not sess_dir.is_dir() or sess_dir.name.startswith("motion_"):
            continue
        meta_path = sess_dir / "session.json"
        meta: dict[str, Any] = {}
        if meta_path.is_file():
            try:
                loaded = json.loads(meta_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    meta = loaded
            except Exception:
                meta = {}
        if meta.get("kind") == "motion":
            continue
        started_ms = int(meta["startedMs"]) if isinstance(meta.get("startedMs"), (int, float)) else None
        ended_ms = int(meta["endedMs"]) if isinstance(meta.get("endedMs"), (int, float)) else None

        for pc in phys_cams:
            cam_dir = sess_dir / pc.slug
            existing_ms: list[int] = []
            if cam_dir.is_dir():
                for p in sorted(cam_dir.glob("seg_*.ts")):
                    s_ms = ac.parse_segment_start_ms(p.name)
                    if s_ms is not None:
                        existing_ms.append(s_ms)
            existing_ms.sort()

            in_day = False
            if started_ms is not None and day_start_ms <= started_ms < day_end_ms:
                in_day = True
            elif any(day_start_ms <= ts < day_end_ms for ts in existing_ms):
                in_day = True
            if not in_day:
                continue

            if existing_ms:
                sess_s = min(started_ms, existing_ms[0]) if started_ms is not None else existing_ms[0]
                sess_e = max(existing_ms[-1] + 2000, ended_ms or 0)
            elif started_ms is not None and ended_ms is not None and ended_ms > started_ms + 10_000:
                sess_s, sess_e = started_ms, ended_ms
            else:
                continue
            sess_e = min(sess_e, sess_s + max_sess_ms)
            if sess_e <= sess_s + 10_000:
                continue

            gaps: list[tuple[int, int]] = []
            if not existing_ms:
                gaps.append((sess_s, sess_e))
            else:
                if (existing_ms[0] - sess_s) > 10_000:
                    gaps.append((sess_s, existing_ms[0]))
                for i in range(1, len(existing_ms)):
                    if (existing_ms[i] - existing_ms[i - 1]) > 10_000:
                        gaps.append((existing_ms[i - 1], existing_ms[i]))
                if (sess_e - existing_ms[-1]) > 10_000:
                    gaps.append((existing_ms[-1], sess_e))
            if not gaps:
                continue

            raw_chunks = (
                chunks_by_slug.get(pc.slug, [])
                if chunks_by_slug is not None
                else list_raw_chunks_for_day(raw_backup_root, pc.slug, day_str, ffprobe_bin=ffprobe_bin)
            )
            if not raw_chunks:
                continue

            overlapping_chunks = [
                ch for ch in raw_chunks
                if any(int(ch["endMs"]) > gs and int(ch["startMs"]) < ge for gs, ge in gaps)
            ]
            if not overlapping_chunks:
                continue

            cam_dir.mkdir(parents=True, exist_ok=True)
            tmp_dir = Path(tempfile.mkdtemp(prefix=f"armory_heal_{pc.slug}_"))
            try:
                for idx, ch in enumerate(overlapping_chunks):
                    c_path = Path(ch["path"])
                    c_start_ms = int(ch["startMs"])
                    sub = tmp_dir / f"c_{idx}"
                    sub.mkdir(parents=True, exist_ok=True)
                    csv_path = sub / "segs.csv"
                    out_pat = sub / "part_%05d.ts"
                    cmd = [
                        ffmpeg_bin,
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        "-y",
                        "-i",
                        str(c_path),
                        "-c",
                        "copy",
                        "-f",
                        "segment",
                        "-segment_time",
                        "2",
                        "-reset_timestamps",
                        "1",
                        "-segment_list",
                        str(csv_path),
                        "-segment_list_type",
                        "csv",
                        str(out_pat),
                    ]
                    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
                    if res.returncode != 0 or not csv_path.is_file():
                        continue
                    with csv_path.open("r", encoding="utf-8") as cf:
                        rows = list(csv.reader(cf))
                    if not rows:
                        continue
                    base_pts = float(rows[0][1])
                    for part_name, start_s, _end_s in rows:
                        rel_sec = max(0.0, float(start_s) - base_pts)
                        seg_ms = c_start_ms + int(round(rel_sec * 1000.0))
                        if not any((gs - 2000) <= seg_ms <= (ge + 2000) for gs, ge in gaps):
                            continue
                        seg_dt = datetime.fromtimestamp(round(seg_ms / 1000.0))
                        seg_name = f"seg_{seg_dt.strftime('%Y%m%d_%H%M%S')}.ts"
                        dest_path = cam_dir / seg_name
                        part_path = sub / part_name
                        if not part_path.is_file() or dest_path.exists():
                            continue
                        shutil.move(str(part_path), str(dest_path))
                        healed_total += 1
            except Exception as exc:
                logging.getLogger("armory.compactor").warning(
                    "Gap heal failed for %s/%s (%s): %s",
                    sess_dir.name,
                    pc.slug,
                    day_str,
                    exc,
                )
            finally:
                shutil.rmtree(tmp_dir, ignore_errors=True)
    return healed_total


def list_raw_chunks_for_day(
    raw_backup_root: Path,
    cam_slug: str,
    day_str: str,
    ffprobe_bin: str = "ffprobe",
) -> list[dict[str, Any]]:
    """Return sorted raw chunk descriptors overlapping local calendar `day_str`."""
    cdir = raw_backup_root / cam_slug
    if not cdir.is_dir():
        return []
    try:
        day_dt = datetime.strptime(day_str, "%Y-%m-%d")
    except ValueError:
        return []
    day_start_ms = int(day_dt.timestamp() * 1000.0)
    day_end_ms = day_start_ms + 86_400_000
    prev_compact = (day_dt - timedelta(days=1)).strftime("%Y%m%d")
    day_compact = day_dt.strftime("%Y%m%d")

    cands: list[tuple[Path, int, os.stat_result]] = []
    now_s = time.time()
    for p in sorted(cdir.glob("raw_*")):
        if not p.is_file():
            continue
        m = _RAW_CHUNK_RE.match(p.name)
        if not m:
            continue
        date_part = m.group(1)
        if date_part not in (prev_compact, day_compact):
            continue
        s_ms = parse_raw_chunk_start_ms(p)
        if s_ms is None:
            continue
        try:
            st = p.stat()
        except OSError:
            continue
        if st.st_size < 4096:
            continue
        # Skip actively growing chunk (<10s since last write) when scanning today live
        if (now_s - st.st_mtime) < 10.0 and day_str == date.today().strftime("%Y-%m-%d"):
            continue
        cands.append((p, s_ms, st))

    cands.sort(key=lambda item: item[1])
    items: list[dict[str, Any]] = []
    cam_has_audio: bool | None = None
    for idx, (p, s_ms, st) in enumerate(cands):
        next_s_ms = cands[idx + 1][1] if idx + 1 < len(cands) else None
        est = (st.st_mtime * 1000.0 - float(s_ms)) / 1000.0
        if next_s_ms is not None and 5.0 <= ((next_s_ms - s_ms) / 1000.0) <= 1200.0:
            max_est = ((next_s_ms - s_ms) / 1000.0) + 1.5
            if est > max_est:
                est = max_est
        is_ts = p.suffix.lower() == ".ts"
        if is_ts and 5.0 <= est <= 1200.0:
            if cam_has_audio is None:
                info0 = probe_media_info(p, ffprobe_bin)
                cam_has_audio = bool(info0.get("hasAudio"))
                d0 = float(info0.get("durationSec") or 0.0)
                dur_sec = d0 if d0 > 0.2 else est
            else:
                dur_sec = est
            has_aud = bool(cam_has_audio)
        else:
            info = probe_media_info(p, ffprobe_bin)
            dur_sec = float(info.get("durationSec") or 0.0)
            if dur_sec <= 0.2:
                if 1.0 <= est <= 1800.0:
                    dur_sec = est
                else:
                    continue
            has_aud = bool(info.get("hasAudio"))
            if cam_has_audio is None:
                cam_has_audio = has_aud
        e_ms = s_ms + int(round(dur_sec * 1000.0))
        if e_ms <= day_start_ms or s_ms >= day_end_ms:
            continue
        items.append(
            {
                "path": p,
                "startMs": s_ms,
                "endMs": e_ms,
                "durationSec": dur_sec,
                "hasAudio": has_aud,
            }
        )
    items.sort(key=lambda x: int(x["startMs"]))
    return items


def _decode_chunk_keyframes(
    chunk_path: Path,
    ffmpeg_bin: str,
    *,
    use_cuda: bool,
    timeout_sec: float = 90.0,
) -> list[np.ndarray]:
    frame_bytes = SCAN_FRAME_W * SCAN_FRAME_H * 3
    # NVDEC (-hwaccel cuda) combined with -skip_frame nokey corrupts H.264 reference surfaces
    # and injects 20-100+ energy macroblock glitches across empty-room chunks; CPU software H.264 is clean.
    attempts = [False]
    log = logging.getLogger("armory-compactor")
    for try_cuda in attempts:
        cmd = [
            ffmpeg_bin,
            "-hide_banner",
            "-loglevel",
            "error",
            *(["-hwaccel", "cuda"] if try_cuda else ["-threads", "2"]),
            "-skip_frame",
            "nokey",
            "-i",
            str(chunk_path),
            "-an",
            "-fps_mode",
            "passthrough",
            "-vf",
            f"scale={SCAN_FRAME_W}:{SCAN_FRAME_H}",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "bgr24",
            "pipe:1",
        ]
        frames: list[np.ndarray] = []
        proc = None
        timer: threading.Timer | None = None
        timed_out = [False]
        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )

            def _kill_stalled() -> None:
                timed_out[0] = True
                try:
                    if proc is not None and proc.poll() is None:
                        proc.kill()
                except Exception:
                    pass

            timer = threading.Timer(max(1.0, float(timeout_sec)), _kill_stalled)
            timer.daemon = True
            timer.start()

            assert proc.stdout is not None
            buf = bytearray()
            ac = _server_helpers()
            while True:
                chunk = proc.stdout.read(frame_bytes * 8)
                if not chunk:
                    break
                buf.extend(chunk)
                while len(buf) >= frame_bytes:
                    arr = np.frombuffer(bytes(buf[:frame_bytes]), dtype=np.uint8).reshape(
                        (SCAN_FRAME_H, SCAN_FRAME_W, 3)
                    ).copy()
                    del buf[:frame_bytes]
                    if not ac.is_corrupt_h264_frame(arr):
                        frames.append(arr)
            proc.wait(timeout=15)
            if timed_out[0]:
                if try_cuda:
                    log.warning("CUDA keyframe decode timed out on %s; retrying on CPU", chunk_path.name)
                    continue
                log.warning("CPU keyframe decode timed out on %s (kept %d frame(s))", chunk_path.name, len(frames))
                return frames
            if frames or not try_cuda:
                return frames
        except Exception as exc:
            if try_cuda:
                log.warning("CUDA keyframe decode error on %s (%s); retrying on CPU", chunk_path.name, exc)
                continue
            return []
        finally:
            if timer is not None:
                timer.cancel()
            if proc is not None:
                if proc.poll() is None:
                    try:
                        proc.kill()
                        proc.wait(timeout=5)
                    except Exception:
                        pass
                if proc.stdout is not None:
                    try:
                        proc.stdout.close()
                    except Exception:
                        pass
    return []


def _score_chunk_frames(
    chunk: dict[str, Any],
    frames: Sequence[np.ndarray],
    views: Sequence[Any],
    *,
    prev_by_view: dict[tuple[str, int, float], tuple[int, np.ndarray]] | None = None,
    full_frame_only: bool = False,
    frame_cache: dict[str, list[tuple[int, int, bytes]]] | None = None,
) -> list[dict[str, Any]]:
    """Score motion across `views` in 2s bins from already-decoded keyframes."""
    if not frames:
        return []
    ac = _server_helpers()
    chunk_s_ms = int(chunk["startMs"])
    dur_ms = max(1000, int(chunk["endMs"]) - chunk_s_ms)
    n = len(frames)
    step_ms = max(250.0, dur_ms / float(n))

    # Group keyframes into 2000ms timeline bins so motion scoring matches live DVR cadence
    bins: dict[int, list[np.ndarray]] = {}
    for idx, frm in enumerate(frames):
        t_off_ms = int(round(idx * step_ms))
        bin_idx = max(0, t_off_ms // 2000)
        bins.setdefault(bin_idx, []).append(frm)

    if prev_by_view is None:
        prev_by_view = {}
    samples: list[dict[str, Any]] = []
    for bin_idx in sorted(bins.keys()):
        b_frames = bins[bin_idx]
        b_start_ms = chunk_s_ms + bin_idx * 2000
        b_end_ms = min(int(chunk["endMs"]), b_start_ms + 2000)
        if b_end_ms <= b_start_ms:
            b_end_ms = b_start_ms + 1000
        rot_cache: dict[tuple[int, float], list[np.ndarray]] = {}
        cached_bin = False
        for v in views:
            rot_v = ac.normalize_rotate(v.rotate)
            tilt_v = ac.normalize_tilt(v.tilt)
            tkey = (rot_v, tilt_v)
            if tkey not in rot_cache:
                rot_cache[tkey] = (
                    [
                        ac.apply_frame_transform(f, rotate=rot_v, tilt=tilt_v, apply_crop=False)
                        for f in b_frames
                    ]
                    if tkey != (0, 0.0)
                    else list(b_frames)
                )
            tframes = rot_cache[tkey]
            pkey = (v.slug, rot_v, tilt_v)
            prev_entry = prev_by_view.get(pkey)
            prev_frm = (
                prev_entry[1]
                if prev_entry is not None and -2000 <= (b_start_ms - prev_entry[0]) <= 6000
                else None
            )
            roi = (0.0, 0.0, 1.0, 1.0) if full_frame_only else v.effective_roi()
            energy = ac.compute_motion_energy_from_frames(
                tframes,
                roi=roi,
                exclusions=v.exclusions,
                prev_frame=prev_frm,
            )
            if tframes:
                prev_by_view[pkey] = (b_end_ms, tframes[-1])
            src_slug = ac.safe_slug(v.source_slug or v.slug, v.slug)
            if (
                frame_cache is not None
                and not cached_bin
                and b_frames
                and (energy >= max(1.0, float(v.motion_threshold) * 0.55) or (bin_idx % 15 == 0))
            ):
                bucket = frame_cache.setdefault(src_slug, [])
                if len(bucket) < 3500:
                    ok_j, j_buf = cv2.imencode(
                        ".jpg",
                        b_frames[len(b_frames) // 2],
                        [int(cv2.IMWRITE_JPEG_QUALITY), 75],
                    )
                    if ok_j:
                        bucket.append((b_start_ms, b_end_ms, j_buf.tobytes()))
                        cached_bin = True
            samples.append(
                {
                    "camera": v.name,
                    "slug": v.slug,
                    "sourceSlug": src_slug,
                    "startMs": b_start_ms,
                    "endMs": b_end_ms,
                    "energy": round(float(energy), 3),
                    "threshold": float(v.motion_threshold),
                    "_bin_idx": bin_idx,
                }
            )
    if full_frame_only and len(bins) >= 4:
        sorted_bins = sorted(bins.keys())
        first_bin, last_bin = sorted_bins[0], sorted_bins[-1]
        interior_first = sorted_bins[1]
        interior_last = sorted_bins[-2]
        interior_first2 = sorted_bins[2] if len(sorted_bins) >= 5 else interior_first
        interior_last2 = sorted_bins[-3] if len(sorted_bins) >= 5 else interior_last
        by_slug: dict[str, dict[int, dict[str, Any]]] = {}
        for row in samples:
            by_slug.setdefault(str(row["slug"]), {})[int(row["_bin_idx"])] = row
        for bmap in by_slug.values():
            for edge_b, nb1_b, nb2_b in (
                (first_bin, interior_first, interior_first2),
                (last_bin, interior_last, interior_last2),
            ):
                erow = bmap.get(edge_b)
                nrow = bmap.get(nb1_b)
                n2row = bmap.get(nb2_b)
                if erow is not None and nrow is not None:
                    ee = float(erow["energy"])
                    ne = float(nrow["energy"])
                    ne2 = float(n2row["energy"]) if n2row is not None else ne
                    # On real multi-minute raw chunks (>=10 bins), any isolated 1-bin spike strictly
                    # on the 5-min .ts boundary with quiet interior neighbors is a seam decode glitch.
                    if len(sorted_bins) >= 10 and ee >= 1.35 and ne < 0.65 and ne2 < 0.65:
                        erow["energy"] = round(ne, 3)
                    elif 1.35 <= ee <= 2.4 and ne < 0.75:
                        erow["energy"] = round(ne, 3)
    for row in samples:
        row.pop("_bin_idx", None)
    return samples


def scan_chunk_keyframes(
    chunk: dict[str, Any],
    views: Sequence[Any],
    ffmpeg_bin: str,
    *,
    use_cuda: bool = True,
    prev_by_view: dict[tuple[str, int, float], tuple[int, np.ndarray]] | None = None,
    full_frame_only: bool = False,
    frame_cache: dict[str, list[tuple[int, int, bytes]]] | None = None,
) -> list[dict[str, Any]]:
    """Decode keyframes from one raw chunk and score motion across views in 2s bins."""
    frames = _decode_chunk_keyframes(Path(chunk["path"]), ffmpeg_bin, use_cuda=use_cuda)
    if not frames:
        return []
    return _score_chunk_frames(
        chunk,
        frames,
        views,
        prev_by_view=prev_by_view,
        full_frame_only=full_frame_only,
        frame_cache=frame_cache,
    )


def build_motion_windows(
    samples: Sequence[dict[str, Any]],
    workout_intervals: Sequence[tuple[int, int]],
    *,
    day_start_ms: int,
    day_end_ms: int,
    pre_roll_sec: int = DEFAULT_PRE_ROLL_SEC,
    post_roll_sec: int = DEFAULT_POST_ROLL_SEC,
    merge_gap_sec: int = DEFAULT_MERGE_GAP_SEC,
) -> list[dict[str, Any]]:
    """Cluster triggered motion samples into non-workout windows (keeping ALL motion types)."""
    if not samples:
        return []
    ordered = sorted(samples, key=lambda x: int(x["startMs"]))
    soft_streak: dict[str, int] = {}
    triggered_hits: list[tuple[int, int, str, str, float]] = []

    for s in ordered:
        slug = str(s["slug"])
        thresh = float(s.get("threshold") or 2.2)
        eng = float(s.get("energy") or 0.0)
        soft_th = max(1.0, thresh * 0.65)
        hard_th = max(1.8, thresh * 0.95)
        if eng >= soft_th:
            soft_streak[slug] = soft_streak.get(slug, 0) + 1
        else:
            soft_streak[slug] = 0
        if eng >= hard_th or soft_streak.get(slug, 0) >= 2:
            triggered_hits.append(
                (
                    int(s["startMs"]),
                    int(s["endMs"]),
                    str(s.get("sourceSlug") or slug),
                    str(s.get("camera") or slug),
                    eng,
                )
            )

    if not triggered_hits:
        return []

    pre_ms = max(0, int(pre_roll_sec) * 1000)
    post_ms = max(0, int(post_roll_sec) * 1000)
    gap_ms = max(0, int(merge_gap_sec) * 1000)

    expanded = [
        (max(day_start_ms, s0 - pre_ms), min(day_end_ms, s1 + post_ms))
        for s0, s1, _src, _cam, _eng in triggered_hits
    ]
    merged = _merge_intervals(expanded, gap_ms=gap_ms)
    filtered = _subtract_intervals(merged, list(workout_intervals), min_len_ms=MIN_WINDOW_MS)

    # Split windows exceeding MAX_WINDOW_MS into clean 5-min sub-windows so FFmpeg concat stays fast
    chunked: list[tuple[int, int]] = []
    for ws, we in filtered:
        cur = ws
        while cur < we:
            nxt = min(we, cur + MAX_WINDOW_MS)
            if (nxt - cur) >= MIN_WINDOW_MS:
                chunked.append((cur, nxt))
            cur = nxt

    windows: list[dict[str, Any]] = []
    for ws, we in chunked:
        overlapping = [h for h in triggered_hits if h[1] > ws and h[0] < we]
        peak_hit = max(overlapping, key=lambda h: h[4], default=None)
        peak_ms = (peak_hit[0] + peak_hit[1]) // 2 if peak_hit else (ws + we) // 2
        action_start_ms = min((max(ws, int(h[0])) for h in overlapping), default=ws)
        peak_energy = float(peak_hit[4]) if peak_hit else 0.0
        trig_cams = sorted({h[3] for h in overlapping})
        trig_sources = sorted({h[2] for h in overlapping})
        windows.append(
            {
                "startMs": ws,
                "endMs": we,
                "actionStartMs": action_start_ms,
                "peakMs": peak_ms,
                "peakEnergy": round(peak_energy, 2),
                "triggerCameras": trig_cams,
                "triggerSources": trig_sources,
                "personDetected": False,
                "personCount": 0,
                "personMaxConf": 0.0,
                "personPeakMs": None,
                "personTimestampsMs": [],
            }
        )
    return windows


def _extract_frame_at_ms(
    chunks: Sequence[dict[str, Any]],
    target_ms: int,
    ffmpeg_bin: str,
) -> np.ndarray | None:
    hit = next((c for c in chunks if int(c["startMs"]) <= target_ms <= int(c["endMs"])), None)
    if hit is None:
        return None
    off_sec = max(0.0, (target_ms - int(hit["startMs"])) / 1000.0)
    try:
        res = subprocess.run(
            [
                ffmpeg_bin,
                "-hide_banner",
                "-loglevel",
                "error",
                "-ss",
                f"{off_sec:.3f}",
                "-i",
                str(hit["path"]),
                "-frames:v",
                "1",
                "-f",
                "image2pipe",
                "-vcodec",
                "mjpeg",
                "pipe:1",
            ],
            capture_output=True,
            timeout=10,
        )
        if res.returncode != 0 or not res.stdout:
            return None
        return cv2.imdecode(np.frombuffer(res.stdout, dtype=np.uint8), cv2.IMREAD_COLOR)
    except Exception:
        return None


def _lookup_cached_frame(
    entries: Sequence[tuple[int, int, bytes]],
    starts: Sequence[int],
    target_ms: int,
    max_dist_ms: int = 2500,
) -> np.ndarray | None:
    if not entries:
        return None
    idx = bisect.bisect_right(starts, int(target_ms))
    best_dist = max_dist_ms + 1
    best_bytes: bytes | None = None
    for cand in (idx - 1, idx):
        if 0 <= cand < len(entries):
            s_ms, e_ms, jpg = entries[cand]
            mid = (s_ms + e_ms) // 2
            d = 0 if s_ms <= target_ms <= e_ms else abs(target_ms - mid)
            if d < best_dist:
                best_dist = d
                best_bytes = jpg
    if not best_bytes:
        return None
    return cv2.imdecode(np.frombuffer(best_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)


def detect_persons_in_windows(
    windows: list[dict[str, Any]],
    chunks_by_slug: dict[str, list[dict[str, Any]]],
    ffmpeg_bin: str,
    model_path: Path | None,
    *,
    frame_cache: dict[str, list[tuple[int, int, bytes]]] | None = None,
) -> None:
    """Tag each motion window with YOLO11n-Pose person metadata without dropping non-person windows."""
    if not windows:
        return
    mdl, dev = _get_yolo_model(model_path)
    if mdl is None:
        return
    cache_starts: dict[str, list[int]] = {}
    if frame_cache:
        for sl, rows in frame_cache.items():
            rows.sort(key=lambda r: r[0])
            cache_starts[sl] = [r[0] for r in rows]
    try:
        for win in windows:
            ws, we = int(win["startMs"]), int(win["endMs"])
            dur = max(1000, we - ws)
            n_samples = min(10, max(3, int(round(dur / 4500.0)) + 2))
            ts_points = [
                int(round(ws + (i + 0.5) * (dur / float(n_samples))))
                for i in range(n_samples)
            ]
            # Prioritize triggering source cameras, then any remaining physical cameras
            src_order = list(win.get("triggerSources") or []) + [
                s for s in chunks_by_slug.keys() if s not in (win.get("triggerSources") or [])
            ]
            batch_imgs: list[np.ndarray] = []
            batch_ts: list[int] = []
            for t_ms in ts_points:
                frm: np.ndarray | None = None
                if frame_cache:
                    for slug in src_order:
                        frm = _lookup_cached_frame(
                            frame_cache.get(slug, ()),
                            cache_starts.get(slug, ()),
                            t_ms,
                        )
                        if frm is not None and frm.size > 0:
                            break
                if frm is None:
                    for slug in src_order:
                        frm = _extract_frame_at_ms(chunks_by_slug.get(slug, ()), t_ms, ffmpeg_bin)
                        if frm is not None and frm.size > 0:
                            break
                if frm is not None and frm.size > 0 and not _server_helpers().is_corrupt_h264_frame(frm):
                    batch_imgs.append(frm)
                    batch_ts.append(t_ms)

            if not batch_imgs:
                continue
            preds = mdl.predict(batch_imgs, device=dev, imgsz=640, conf=0.42, batch=16, verbose=False)
            max_people = 0
            max_conf = 0.0
            max_score = 0.0
            best_ts: int | None = None
            pos_ts: list[int] = []
            for img, t_ms, pred in zip(batch_imgs, batch_ts, preds):
                ih, iw = img.shape[:2]
                img_area = max(1.0, float(ih * iw))
                boxes = getattr(pred, "boxes", None)
                kpts = getattr(pred, "keypoints", None)
                if boxes is None or len(boxes) == 0:
                    continue
                xyxy = boxes.xyxy.cpu().numpy()
                confs = boxes.conf.cpu().numpy()
                kp_conf = kpts.conf.cpu().numpy() if (kpts is not None and kpts.conf is not None) else None
                valid_count = 0
                frame_best_conf = 0.0
                frame_best_score = 0.0
                for b_idx in range(len(xyxy)):
                    x0, y0, x1, y1 = xyxy[b_idx]
                    area_frac = max(0.0, float((x1 - x0) * (y1 - y0))) / img_area
                    b_conf = float(confs[b_idx])
                    good_kps = int(np.sum(kp_conf[b_idx] >= 0.38)) if (kp_conf is not None and b_idx < len(kp_conf)) else 0
                    if area_frac >= 0.005 and (b_conf >= 0.62 or (b_conf >= 0.48 and good_kps >= 5)):
                        valid_count += 1
                        f_score = b_conf * (0.45 + 0.55 * min(1.0, area_frac / 0.08))
                        if f_score > frame_best_score:
                            frame_best_score = f_score
                        if b_conf > frame_best_conf:
                            frame_best_conf = b_conf
                if valid_count > 0:
                    pos_ts.append(t_ms)
                    if valid_count > max_people or (valid_count == max_people and frame_best_score > max_score):
                        max_people = valid_count
                        max_conf = max(max_conf, frame_best_conf)
                        max_score = frame_best_score
                        best_ts = t_ms
                    elif frame_best_conf > max_conf:
                        max_conf = frame_best_conf
            # Require either >=0.62 peak confidence or >=2 positive frames so single-frame purple-LED rack ghosts never tag Person
            if max_people > 0 and (max_conf >= 0.62 or len(pos_ts) >= 2):
                win["personDetected"] = True
                win["personCount"] = int(max_people)
                win["personMaxConf"] = round(float(max_conf), 3)
                win["personPeakMs"] = best_ts
                win["actionStartMs"] = int(pos_ts[0])
                win["personTimestampsMs"] = pos_ts
    finally:
        try:
            import torch

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass


def _split_chunks_contiguous(
    chunks: Sequence[dict[str, Any]],
    win_start_ms: int,
    win_end_ms: int,
    max_gap_ms: int = 8_000,
) -> list[tuple[int, int, list[dict[str, Any]]]]:
    overlapping = [
        c for c in chunks if int(c["endMs"]) > win_start_ms and int(c["startMs"]) < win_end_ms
    ]
    if not overlapping:
        return []
    groups: list[list[dict[str, Any]]] = [[overlapping[0]]]
    for c in overlapping[1:]:
        if int(c["startMs"]) - int(groups[-1][-1]["endMs"]) <= max_gap_ms:
            groups[-1].append(c)
        else:
            groups.append([c])
    out: list[tuple[int, int, list[dict[str, Any]]]] = []
    for grp in groups:
        g_s = max(win_start_ms, int(grp[0]["startMs"]))
        g_e = min(win_end_ms, int(grp[-1]["endMs"]))
        if g_e - g_s >= 1500:
            out.append((g_s, g_e, grp))
    return out


_SEG_OVERLAP_TOLERANCE_MS = 1200
_TS_PROBE_OFFSET_SEC = 60.0


def _load_existing_seg_timestamps(out_dir: Path) -> list[int]:
    """Return sorted epoch-ms timestamps for all existing `seg_*.ts` files in `out_dir`."""
    if not out_dir.is_dir():
        return []
    ac = _server_helpers()
    ts_list: list[int] = []
    for p in out_dir.glob("seg_*.ts"):
        s_ms = ac.parse_segment_start_ms(p.name)
        if s_ms is not None:
            ts_list.append(int(s_ms))
    ts_list.sort()
    return ts_list


def _has_nearby_seg(
    sorted_ms: Sequence[int],
    target_ms: int,
    tolerance_ms: int = _SEG_OVERLAP_TOLERANCE_MS,
) -> bool:
    if not sorted_ms:
        return False
    idx = bisect.bisect_left(sorted_ms, int(target_ms))
    if idx < len(sorted_ms) and abs(int(sorted_ms[idx]) - int(target_ms)) <= tolerance_ms:
        return True
    if idx > 0 and abs(int(sorted_ms[idx - 1]) - int(target_ms)) <= tolerance_ms:
        return True
    return False


def _resolve_seg_path_checked(
    out_dir: Path,
    start_ms: int,
    existing_ms: Sequence[int],
    tolerance_ms: int = _SEG_OVERLAP_TOLERANCE_MS,
) -> tuple[Path | None, int]:
    """Return `(dest_path, used_ms)` if no existing segment is within `±tolerance_ms`, else `(None, used_ms)`."""
    used_sec = int(round(float(start_ms) / 1000.0))
    used_ms = used_sec * 1000
    if _has_nearby_seg(existing_ms, int(start_ms), tolerance_ms) or _has_nearby_seg(
        existing_ms, used_ms, tolerance_ms
    ):
        return None, used_ms
    dt = datetime.fromtimestamp(used_sec)
    cand = out_dir / f"seg_{dt.strftime('%Y%m%d_%H%M%S')}.ts"
    if cand.exists():
        return None, used_ms
    return cand, used_ms


def materialize_window_segments(
    win: dict[str, Any],
    cam_slug: str,
    raw_chunks: Sequence[dict[str, Any]],
    out_cam_dir: Path,
    room_audio: RoomAudioRecorder | None,
    extra_audio_roots: Sequence[Path],
    ffmpeg_bin: str,
    ffprobe_bin: str,
    *,
    audio_sync_offset_ms: int = 0,
) -> tuple[list[dict[str, Any]], str]:
    """Slice raw chunks (`-c:v copy`) + mux aligned S330/cam audio into 2s MPEG-TS segments."""
    ws, we = int(win["startMs"]), int(win["endMs"])
    spans = _split_chunks_contiguous(raw_chunks, ws, we)
    if not spans:
        return [], "none"

    out_cam_dir.mkdir(parents=True, exist_ok=True)
    existing_seg_ms = _load_existing_seg_timestamps(out_cam_dir)
    created: list[dict[str, Any]] = []
    audio_source_used = "none"

    for span_s, span_e, grp in spans:
        # CM-2: Probe exact stream duration & start_time on the 1-2 chunks in `grp` so dropped RTSP
        # seconds or stale mtime estimates never shift slice offsets or S330 audio alignment.
        probed_grp: list[dict[str, Any]] = []
        for ch in grp:
            c_path = Path(ch["path"])
            c_s_ms = int(ch["startMs"])
            p_info = probe_media_info(c_path, ffprobe_bin)
            c_dur_sec = float(p_info.get("durationSec") or ch.get("durationSec") or 0.0)
            if c_dur_sec <= 0.2:
                c_dur_sec = max(0.0, (int(ch["endMs"]) - c_s_ms) / 1000.0)
            if c_dur_sec <= 0.2:
                continue
            c_real_end_ms = c_s_ms + int(round(c_dur_sec * 1000.0))
            if c_real_end_ms <= span_s + 200 or c_s_ms >= span_e - 200:
                continue
            probed_grp.append(
                {
                    "path": c_path,
                    "startMs": c_s_ms,
                    "realEndMs": c_real_end_ms,
                    "durationSec": c_dur_sec,
                    "startTimeSec": float(p_info.get("startTimeSec") or 0.0),
                    "hasAudio": bool(p_info.get("hasAudio")) or bool(ch.get("hasAudio")),
                }
            )
        if not probed_grp:
            continue

        eff_span_s = max(span_s, int(probed_grp[0]["startMs"]))
        eff_span_e = min(span_e, int(probed_grp[-1]["realEndMs"]))
        if eff_span_e - eff_span_s < 1000:
            continue

        with tempfile.TemporaryDirectory(prefix="armory_compact_") as td_raw:
            td = Path(td_raw)
            first_c = probed_grp[0]
            last_c = probed_grp[-1]
            first_s_ms = int(first_c["startMs"])
            last_s_ms = int(last_c["startMs"])
            first_st = float(first_c["startTimeSec"])
            last_st = float(last_c["startTimeSec"])
            first_dur = float(first_c["durationSec"])
            last_dur = float(last_c["durationSec"])

            ss_sec = max(0.0, (eff_span_s - first_s_ms) / 1000.0)
            tail_sec = max(0.5, min(last_dur, (eff_span_e - last_s_ms) / 1000.0))
            dur_sec = max(1.0, (eff_span_e - eff_span_s) / 1000.0)

            # CM-1: Slice via FFmpeg concat demuxer `inpoint`/`outpoint` (in absolute stream PTS)
            # and OMIT input-side `-ss` and `-t` on both `v_cmd` and camera-audio `mux_cmd`.
            concat_txt = td / "concat.txt"
            cat_lines: list[str] = []
            for idx, c in enumerate(probed_grp):
                esc_p = c["path"].resolve().as_posix().replace("'", r"'\''")
                cat_lines.append(f"file '{esc_p}'")
                if idx == 0 and ss_sec > 0.05:
                    cat_lines.append(f"inpoint {first_st + ss_sec:.3f}")
                if idx == len(probed_grp) - 1 and tail_sec < (last_dur - 0.1):
                    cat_lines.append(f"outpoint {last_st + tail_sec:.3f}")
            concat_txt.write_text("\n".join(cat_lines) + "\n", encoding="utf-8")

            tmp_vid = td / "vid.ts"
            # Preserve exact keyframe snap delta (signed: negative on mkv, positive on ts) via
            # `-copyts -muxdelay 0 -muxpreload 0 -output_ts_offset 60` so MPEG-TS never clamps negative deltas.
            v_cmd = [
                ffmpeg_bin,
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
                "-map",
                "0:v:0",
                "-c:v",
                "copy",
                "-an",
                "-copyts",
                "-muxdelay",
                "0",
                "-muxpreload",
                "0",
                "-output_ts_offset",
                f"{_TS_PROBE_OFFSET_SEC:.3f}",
                str(tmp_vid),
            ]
            vres = subprocess.run(v_cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
            if vres.returncode != 0 or not tmp_vid.is_file() or tmp_vid.stat().st_size < 1024:
                continue

            # CM-2: Compute true slice start FORWARD from chunk 0's real keyframe PTS (never backward from span_e!)
            v_info = probe_media_info(tmp_vid, ffprobe_bin)
            vid_first_pts = float(v_info.get("startTimeSec") or 0.0)
            if vid_first_pts >= 5.0 and abs(vid_first_pts - _TS_PROBE_OFFSET_SEC) <= 15.0:
                kf_delta_sec = vid_first_pts - _TS_PROBE_OFFSET_SEC
            else:
                kf_delta_sec = 0.0
            actual_ss_sec = max(0.0, min(first_dur, ss_sec + kf_delta_sec))
            actual_s_ms = first_s_ms + int(round(actual_ss_sec * 1000.0))
            actual_dur_ms = int(round(float(v_info.get("durationSec") or dur_sec) * 1000.0))
            audio_end_ms = max(eff_span_e, actual_s_ms + actual_dur_ms + 500)

            # Align S330 audio to the true keyframe-aligned video start using raw247AudioSyncOffsetMs (default 0)
            s330_m4a = td / "s330.m4a"
            has_s330 = False
            if room_audio is not None:
                try:
                    eff_offset = int(audio_sync_offset_ms)
                    if eff_offset == 0:
                        has_s330 = room_audio.extract_window_m4a(
                            actual_s_ms,
                            audio_end_ms,
                            s330_m4a,
                            apply_sync_offset=False,
                            extra_roots=extra_audio_roots,
                        )
                    else:
                        has_s330 = room_audio.extract_window_m4a(
                            actual_s_ms,
                            audio_end_ms,
                            s330_m4a,
                            apply_sync_offset=True,
                            sync_offset_ms_override=eff_offset,
                            extra_roots=extra_audio_roots,
                        )
                except Exception:
                    has_s330 = False

            seg_dir = td / "segs"
            seg_dir.mkdir(exist_ok=True)
            seg_pat = str(seg_dir / "part_%05d.ts")
            seg_csv = td / "segs.csv"

            if has_s330 and s330_m4a.is_file() and s330_m4a.stat().st_size > 128:
                audio_source_used = "powerconf"
                mux_cmd = [
                    ffmpeg_bin,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-fflags",
                    "+genpts",
                    "-i",
                    str(tmp_vid),
                    "-i",
                    str(s330_m4a),
                    "-map",
                    "0:v:0",
                    "-map",
                    "1:a:0",
                    "-c:v",
                    "copy",
                    "-c:a",
                    "copy",
                    "-avoid_negative_ts",
                    "make_zero",
                    "-shortest",
                    "-f",
                    "segment",
                    "-segment_time",
                    "2",
                    "-segment_time_delta",
                    "0.15",
                    "-segment_format",
                    "mpegts",
                    "-segment_list",
                    str(seg_csv),
                    "-segment_list_type",
                    "csv",
                    "-reset_timestamps",
                    "1",
                    seg_pat,
                ]
            elif any(c["hasAudio"] for c in probed_grp):
                audio_source_used = "camera"
                mux_cmd = [
                    ffmpeg_bin,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-fflags",
                    "+genpts",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    str(concat_txt),
                    "-map",
                    "0:v:0",
                    "-map",
                    "0:a:0?",
                    "-c:v",
                    "copy",
                    "-c:a",
                    "aac",
                    "-ar",
                    "48000",
                    "-ac",
                    "1",
                    "-b:a",
                    "96k",
                    "-avoid_negative_ts",
                    "make_zero",
                    "-f",
                    "segment",
                    "-segment_time",
                    "2",
                    "-segment_time_delta",
                    "0.15",
                    "-segment_format",
                    "mpegts",
                    "-segment_list",
                    str(seg_csv),
                    "-segment_list_type",
                    "csv",
                    "-reset_timestamps",
                    "1",
                    seg_pat,
                ]
            else:
                mux_cmd = [
                    ffmpeg_bin,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-fflags",
                    "+genpts",
                    "-i",
                    str(tmp_vid),
                    "-map",
                    "0:v:0",
                    "-c:v",
                    "copy",
                    "-an",
                    "-avoid_negative_ts",
                    "make_zero",
                    "-f",
                    "segment",
                    "-segment_time",
                    "2",
                    "-segment_time_delta",
                    "0.15",
                    "-segment_format",
                    "mpegts",
                    "-segment_list",
                    str(seg_csv),
                    "-segment_list_type",
                    "csv",
                    "-reset_timestamps",
                    "1",
                    seg_pat,
                ]

            mres = subprocess.run(mux_cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
            parts = sorted(seg_dir.glob("part_*.ts"))
            if mres.returncode != 0 or not parts:
                continue

            dur_by_name: dict[str, int] = {}
            if seg_csv.is_file():
                try:
                    with seg_csv.open("r", encoding="utf-8", errors="ignore") as cfh:
                        for row in csv.reader(cfh):
                            if len(row) >= 3:
                                d_ms = int(round(max(0.5, float(row[2]) - float(row[1])) * 1000.0))
                                dur_by_name[Path(row[0].strip()).name] = d_ms
                except Exception:
                    pass

            cur_ms = actual_s_ms
            for part in parts:
                if not part.is_file() or part.stat().st_size < 1024:
                    continue
                p_dur_ms = dur_by_name.get(part.name)
                if not p_dur_ms:
                    p_info = probe_media_info(part, ffprobe_bin)
                    p_dur_ms = max(500, int(round(float(p_info.get("durationSec") or 2.0) * 1000.0)))
                dst_path, used_ms = _resolve_seg_path_checked(out_cam_dir, cur_ms, existing_seg_ms)
                if dst_path is None:
                    cur_ms += p_dur_ms
                    continue
                shutil.move(str(part), str(dst_path))
                bisect.insort(existing_seg_ms, used_ms)
                created.append(
                    {
                        "path": dst_path,
                        "file": dst_path.name,
                        "startMs": used_ms,
                        "endMs": used_ms + p_dur_ms,
                    }
                )
                cur_ms += p_dur_ms

    return created, audio_source_used


def populate_thumbs_for_segments(
    cam_slug: str,
    seg_records: Sequence[dict[str, Any]],
    thumb_store: ThumbStore,
    forced_ts_ms: Sequence[int] = (),
    *,
    cached_frames: Sequence[tuple[int, int, bytes]] | None = None,
    batch_buffer: list[tuple[str, str, str, int, bytes]] | None = None,
    batch_size: int = 200,
) -> int:
    """Populate daily SQLite `raw720` scrub thumbnails for compacted 2s segments in batched transactions."""
    if not seg_records:
        return 0
    ac = _server_helpers()
    saved = 0
    last_saved_ms = 0
    prev_gray: np.ndarray | None = None
    forced_set = [int(t) for t in forced_ts_ms if t]
    c_entries = sorted(cached_frames, key=lambda r: r[0]) if cached_frames else []
    c_starts = [r[0] for r in c_entries]
    flush_sz = max(1, int(batch_size))
    pending = batch_buffer if batch_buffer is not None else []

    for seg in seg_records:
        s_ms = int(seg["startMs"])
        e_ms = int(seg["endMs"])
        seg_path = Path(seg["path"])
        is_forced = any(s_ms - 1500 <= ft <= e_ms + 1500 for ft in forced_set)
        is_heartbeat = (last_saved_ms == 0) or ((s_ms - last_saved_ms) >= int(ac.THUMB_STATIC_HEARTBEAT_SEC * 1000))
        eng = float(seg.get("energy") or 0.0)
        if not (is_forced or is_heartbeat or eng >= ac.THUMB_MOTION_ENERGY_MIN):
            continue

        frame: np.ndarray | None = None
        if not is_forced and c_entries:
            frame = _lookup_cached_frame(c_entries, c_starts, (s_ms + e_ms) // 2, max_dist_ms=2500)
        if frame is None:
            cap = cv2.VideoCapture(str(seg_path))
            if cap.isOpened():
                try:
                    for _ in range(4):
                        ok, frm = cap.read()
                        if ok and frm is not None and frm.size > 0:
                            frame = frm
                            break
                finally:
                    cap.release()
        if frame is None:
            continue

        gray_small = cv2.cvtColor(
            cv2.resize(frame, (160, 90), interpolation=cv2.INTER_AREA),
            cv2.COLOR_BGR2GRAY,
        )
        if not (is_forced or is_heartbeat or eng >= ac.THUMB_MOTION_ENERGY_MIN):
            if prev_gray is not None:
                diff = float(np.mean(np.abs(gray_small.astype(np.float32) - prev_gray.astype(np.float32))))
                if diff < ac.THUMB_VISUAL_DIFF_MIN:
                    continue

        h, w = frame.shape[:2]
        if w > ac.THUMB_RAW_MAX_W:
            nh = max(2, int(round(h * (float(ac.THUMB_RAW_MAX_W) / float(w)))))
            frame = cv2.resize(frame, (ac.THUMB_RAW_MAX_W, nh), interpolation=cv2.INTER_AREA)
        ok_jpg, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), ac.THUMB_RAW_QUALITY])
        if ok_jpg:
            pending.append((cam_slug, ac.THUMB_RAW_KEY, seg_path.stem, s_ms, buf.tobytes()))
            saved += 1
            last_saved_ms = s_ms
            prev_gray = gray_small
            if len(pending) >= flush_sz:
                thumb_store.put_many(pending, batch_size=flush_sz)
                pending.clear()
    if batch_buffer is None and pending:
        thumb_store.put_many(pending, batch_size=flush_sz)
        pending.clear()
    return saved


def enforce_raw_storage_cap(raw_backup_root: Path, max_gb: float = 160.0) -> int:
    """Delete oldest raw `.mkv` and `raw_aud_*.m4a` files when raw buffer exceeds `max_gb`."""
    if not raw_backup_root.is_dir():
        return 0
    cap_bytes = max(1 * (1024**3), int(float(max_gb) * (1024**3)))
    files: list[tuple[float, int, Path]] = []
    total = 0
    for p in raw_backup_root.rglob("*"):
        if not p.is_file():
            continue
        if not (_RAW_CHUNK_RE.match(p.name) or p.name.startswith("raw_aud_")):
            continue
        try:
            st = p.stat()
        except OSError:
            continue
        total += st.st_size
        files.append((st.st_mtime, st.st_size, p))
    if total <= cap_bytes:
        return 0
    files.sort(key=lambda x: x[0])
    removed = 0
    # Never delete the newest 2 files (may be actively recording)
    for _mt, sz, p in files[:-2]:
        if total <= cap_bytes:
            break
        try:
            p.unlink(missing_ok=True)
            total -= sz
            removed += 1
        except OSError:
            pass
    return removed


def _delete_raw_for_day(raw_backup_root: Path, day_str: str) -> int:
    day_compact = day_str.replace("-", "")
    removed = 0
    if not raw_backup_root.is_dir():
        return 0
    for sub in raw_backup_root.iterdir():
        if not sub.is_dir():
            continue
        if sub.name == "s330_audio":
            aud_day = sub / day_str
            if aud_day.is_dir():
                for pat in ("raw_aud_*.m4a", ".tmp_raw_aud_*.m4a"):
                    for p in list(aud_day.glob(pat)):
                        try:
                            p.unlink(missing_ok=True)
                            removed += 1
                        except OSError:
                            pass
                try:
                    if not any(aud_day.iterdir()):
                        aud_day.rmdir()
                except OSError:
                    pass
            continue
        for p in list(sub.glob(f"raw_{day_compact}_*")):
            if _RAW_CHUNK_RE.match(p.name):
                try:
                    p.unlink(missing_ok=True)
                    removed += 1
                except OSError:
                    pass
    return removed


def _score_created_segments(
    created: Sequence[dict[str, Any]],
    views: Sequence[Any],
    raw_samples: Sequence[dict[str, Any]],
    person_ts_ms: Sequence[int],
) -> tuple[list[dict[str, Any]], dict[str, dict[str, float]]]:
    """Attach motion energy and person flags to materialized `.ts` segments."""
    by_view: dict[str, list[dict[str, Any]]] = {}
    for s in raw_samples:
        by_view.setdefault(str(s["slug"]), []).append(s)

    motion_rows: list[dict[str, Any]] = []
    v2_scores: dict[str, dict[str, float]] = {v.slug: {} for v in views}
    for seg in created:
        s0, s1 = int(seg["startMs"]), int(seg["endMs"])
        seg["energy"] = 0.0
        has_person = any((s0 - 2000) <= pt <= (s1 + 2000) for pt in person_ts_ms)
        for v in views:
            hits = [
                float(x["energy"])
                for x in by_view.get(v.slug, ())
                if int(x["endMs"]) > s0 and int(x["startMs"]) < s1
            ]
            e = max(hits) if hits else 0.0
            if e > seg["energy"]:
                seg["energy"] = e
            v2_scores[v.slug][seg["file"]] = round(e, 3)
            motion_rows.append(
                {
                    "camera": v.name,
                    "slug": v.slug,
                    "file": seg["file"],
                    "startMs": s0,
                    "endMs": s1,
                    "energy": round(e, 3),
                    "person": 1 if has_person else 0,
                    "v": 2,
                }
            )
    return motion_rows, v2_scores


def compact_day(
    root_dir: Path,
    raw_backup_root: Path,
    day_str: str,
    *,
    cameras: Sequence[Any],
    room_audio: RoomAudioRecorder | None = None,
    thumb_store: ThumbStore | None = None,
    ffmpeg_bin: str = "ffmpeg",
    ffprobe_bin: str = "ffprobe",
    model_path: Path | None = None,
    delete_raw: bool = True,
    pre_roll_sec: int = DEFAULT_PRE_ROLL_SEC,
    post_roll_sec: int = DEFAULT_POST_ROLL_SEC,
    merge_gap_sec: int = DEFAULT_MERGE_GAP_SEC,
    progress_cb: Callable[[str, int], None] | None = None,
    raw247_audio_sync_offset_ms: int | None = None,
    lock_timeout_sec: float = 10.0,
) -> dict[str, Any]:
    """Compact raw 24/7 chunks on `S:` for `day_str` into `motion_YYYY-MM-DD` with baked-in audio."""
    t0 = time.perf_counter()
    ac = _server_helpers()
    root = Path(root_dir).resolve()
    raw_root = Path(raw_backup_root).resolve()
    tapes_root = root / "tapes"
    thumbs_root = root / "thumbs"
    logs_root = root / "logs"
    logs_root.mkdir(parents=True, exist_ok=True)

    # CM-4: OS-level cross-process lock prevents on-demand compaction from racing the 01:00 task.
    compact_lock = InterProcessFileLock(root / "runtime" / "compact.lock", timeout_sec=lock_timeout_sec)
    try:
        compact_lock.acquire()
    except TimeoutError:
        logging.getLogger("armory-compactor").warning(
            "Compaction lock busy (%s); skipping concurrent compact_day(%s)",
            compact_lock.lock_path,
            day_str,
        )
        return {
            "ok": False,
            "day": day_str,
            "locked": True,
            "alreadyRunning": True,
            "error": "Another compaction process is already running",
        }

    try:
        eff_raw_audio_offset_ms = (
            max(-3000, min(3000, int(raw247_audio_sync_offset_ms)))
            if raw247_audio_sync_offset_ms is not None
            else _load_raw247_audio_sync_offset_ms(root, default=0)
        )
        today_str = date.today().strftime("%Y-%m-%d")
        allow_delete = bool(delete_raw) and (day_str < today_str)

        def _prog(stage: str, pct: int) -> None:
            if progress_cb is not None:
                try:
                    progress_cb(stage, pct)
                except Exception:
                    pass

        _prog("Scanning workout overlap", 5)
        try:
            day_dt = datetime.strptime(day_str, "%Y-%m-%d")
        except ValueError:
            return {"ok": False, "day": day_str, "error": "Invalid YYYY-MM-DD date"}
        day_start_ms = int(day_dt.timestamp() * 1000.0)
        day_end_ms = day_start_ms + 86_400_000

        phys_cams = [c for c in cameras if c.enabled and not str(c.source_slug or "").strip()]

        chunks_by_slug: dict[str, list[dict[str, Any]]] = {}
        total_chunks = 0
        for pc in phys_cams:
            c_list = list_raw_chunks_for_day(raw_root, pc.slug, day_str, ffprobe_bin=ffprobe_bin)
            chunks_by_slug[pc.slug] = c_list
            total_chunks += len(c_list)

        if total_chunks == 0:
            summary = {
                "ok": True,
                "day": day_str,
                "chunksScanned": 0,
                "windowsKept": 0,
                "personWindows": 0,
                "nonPersonWindows": 0,
                "segmentsCreated": 0,
                "rawDeleted": 0,
                "elapsedSec": round(time.perf_counter() - t0, 2),
            }
            _prog("No raw chunks for day", 100)
            return summary

        healed_workout_segs = heal_workout_tape_gaps_from_raw(
            tapes_root,
            raw_root,
            day_str,
            phys_cams,
            ffmpeg_bin=ffmpeg_bin,
            ffprobe_bin=ffprobe_bin,
            chunks_by_slug=chunks_by_slug,
        )
        use_cuda = _probe_ffmpeg_cuda(ffmpeg_bin)
        workout_intervals = load_workout_intervals_for_day(tapes_root, day_str)

        # Also skip intervals already compacted in motion_YYYY-MM-DD (idempotent same-day re-runs)
        motion_sid = f"motion_{day_str}"
        sess_dir = tapes_root / motion_sid
        existing_intervals: list[tuple[int, int]] = []
        if sess_dir.is_dir():
            for cam_d in sess_dir.iterdir():
                if not cam_d.is_dir():
                    continue
                for p in cam_d.glob("seg_*.ts"):
                    s_ms = ac.parse_segment_start_ms(p.name)
                    if s_ms is not None:
                        existing_intervals.append((s_ms, s_ms + 2500))
        skip_intervals = _merge_intervals(workout_intervals + _merge_intervals(existing_intervals, gap_ms=6000), gap_ms=6000)

        from concurrent.futures import ThreadPoolExecutor

        all_samples: list[dict[str, Any]] = []
        frame_cache: dict[str, list[tuple[int, int, bytes]]] = {}

        def _chunk_fully_skipped(ch: dict[str, Any]) -> bool:
            cs = int(ch["startMs"])
            ce = int(ch["endMs"])
            for sa, sb in skip_intervals:
                if sa <= cs and ce <= sb:
                    return True
            return False

        work_plan: list[tuple[Any, list[dict[str, Any]]]] = []
        scan_total = 0
        for pc in phys_cams:
            pc_chunks = [c for c in chunks_by_slug.get(pc.slug, ()) if not _chunk_fully_skipped(c)]
            work_plan.append((pc, pc_chunks))
            scan_total += len(pc_chunks)

        scanned = 0
        if scan_total > 0:
            # CM-4: max_workers=2 keeps sequential-friendly reads on mechanical S: HDD (avoids 35s seek-thrash timeouts).
            with ThreadPoolExecutor(max_workers=2) as pool:
                for pc, pc_chunks in work_plan:
                    # 24/7 Surveillance scans ONLY the 2 physical cameras full-frame (never 5 virtual workout crops)
                    prev_by_view: dict[tuple[str, int, float], tuple[int, np.ndarray]] = {}
                    for b_start in range(0, len(pc_chunks), 4):
                        batch = pc_chunks[b_start : b_start + 4]
                        futs = [
                            pool.submit(
                                _decode_chunk_keyframes,
                                Path(ch["path"]),
                                ffmpeg_bin,
                                use_cuda=use_cuda,
                            )
                            for ch in batch
                        ]
                        for ch, fut in zip(batch, futs):
                            _prog(f"Scanning {pc.name}", 10 + int(45 * scanned / max(1, scan_total)))
                            try:
                                frames = fut.result()
                            except Exception:
                                frames = []
                            if frames:
                                all_samples.extend(
                                    _score_chunk_frames(
                                        ch,
                                        frames,
                                        [pc],
                                        prev_by_view=prev_by_view,
                                        full_frame_only=True,
                                        frame_cache=frame_cache,
                                    )
                                )
                            scanned += 1

        _prog("Clustering motion windows", 58)
        windows = build_motion_windows(
            all_samples,
            skip_intervals,
            day_start_ms=day_start_ms,
            day_end_ms=day_end_ms,
            pre_roll_sec=pre_roll_sec,
            post_roll_sec=post_roll_sec,
            merge_gap_sec=merge_gap_sec,
        )

        _prog("Tagging person presence (YOLO)", 64)
        pose_model = model_path if model_path is not None else _find_pose_model(root)
        detect_persons_in_windows(
            windows,
            chunks_by_slug,
            ffmpeg_bin,
            pose_model,
            frame_cache=frame_cache,
        )

        own_thumb = thumb_store is None
        t_store = thumb_store or ThumbStore(thumbs_root)
        extra_audio_roots = [raw_root / "s330_audio"]

        new_motion_rows: list[dict[str, Any]] = []
        new_v2_scores: dict[str, dict[str, float]] = {}
        pending_thumbs: list[tuple[str, str, str, int, bytes]] = []
        segments_created = 0
        thumbs_saved = 0
        audio_sources_seen: set[str] = set()

        try:
            if windows:
                sess_dir.mkdir(parents=True, exist_ok=True)
                meta_path = sess_dir / "session.json"
                if not meta_path.is_file():
                    meta_path.write_text(
                        json.dumps(
                            {
                                "sessionId": motion_sid,
                                "name": "24/7 Motion",
                                "kind": "motion",
                                "startedMs": int(windows[0]["startMs"]),
                                "audioMuxed": True,
                            },
                            indent=2,
                        ),
                        encoding="utf-8",
                    )

            total_ops = max(1, len(windows) * max(1, len(phys_cams)))
            op_i = 0
            for win in windows:
                win_audio_src = "none"
                for pc in phys_cams:
                    _prog("Muxing video + room audio", 72 + int(24 * op_i / total_ops))
                    op_i += 1
                    raw_chunks = chunks_by_slug.get(pc.slug, [])
                    if not raw_chunks:
                        continue
                    created, a_src = materialize_window_segments(
                        win,
                        pc.slug,
                        raw_chunks,
                        sess_dir / pc.slug,
                        room_audio,
                        extra_audio_roots,
                        ffmpeg_bin,
                        ffprobe_bin,
                        audio_sync_offset_ms=eff_raw_audio_offset_ms,
                    )
                    if a_src != "none":
                        win_audio_src = a_src
                        audio_sources_seen.add(a_src)
                    if not created:
                        continue
                    segments_created += len(created)
                    m_rows, v2_sc = _score_created_segments(
                        created,
                        [pc],
                        all_samples,
                        win.get("personTimestampsMs") or [],
                    )
                    new_motion_rows.extend(m_rows)
                    for v_slug, sc_map in v2_sc.items():
                        new_v2_scores.setdefault(v_slug, {}).update(sc_map)

                    forced_peaks = [int(win["peakMs"])]
                    if win.get("personPeakMs"):
                        forced_peaks.append(int(win["personPeakMs"]))
                    thumbs_saved += populate_thumbs_for_segments(
                        pc.slug,
                        created,
                        t_store,
                        forced_ts_ms=forced_peaks,
                        cached_frames=frame_cache.get(pc.slug),
                        batch_buffer=pending_thumbs,
                        batch_size=200,
                    )
                win["audioSource"] = win_audio_src

            if pending_thumbs:
                t_store.put_many(pending_thumbs, batch_size=200)
                pending_thumbs.clear()

            if windows and segments_created > 0:
                # Append motion.jsonl cleanly
                motion_jsonl = sess_dir / "motion.jsonl"
                existing_keys: set[tuple[str, str]] = set()
                if motion_jsonl.is_file():
                    for ln in motion_jsonl.read_text(encoding="utf-8", errors="ignore").splitlines():
                        if not ln.strip():
                            continue
                        try:
                            obj = json.loads(ln)
                            existing_keys.add((str(obj.get("slug") or ""), str(obj.get("file") or "")))
                        except json.JSONDecodeError:
                            pass
                with motion_jsonl.open("a", encoding="utf-8") as fh:
                    for row in new_motion_rows:
                        dk = (str(row["slug"]), str(row["file"]))
                        if dk not in existing_keys:
                            existing_keys.add(dk)
                            fh.write(json.dumps(row) + "\n")

                # Merge motion_v2.json
                v2_path = sess_dir / "motion_v2.json"
                v2_doc: dict[str, Any] = {"version": ac.MOTION_RESCAN_VERSION, "views": {}}
                if v2_path.is_file():
                    try:
                        loaded = json.loads(v2_path.read_text(encoding="utf-8"))
                        if isinstance(loaded, dict) and isinstance(loaded.get("views"), dict):
                            v2_doc = loaded
                    except Exception:
                        pass
                views_map = v2_doc.setdefault("views", {})
                for v_slug, sc_map in new_v2_scores.items():
                    entry = views_map.setdefault(v_slug, {"cropKey": "full", "scores": {}})
                    entry["cropKey"] = "full"
                    if isinstance(entry.get("scores"), dict):
                        entry["scores"].update(sc_map)
                v2_tmp = sess_dir / f".motion_v2.{os.getpid()}.tmp"
                v2_tmp.write_text(json.dumps(v2_doc), encoding="utf-8")
                v2_tmp.replace(v2_path)

                # Merge motion_events.json (rich YOLO + audio event metadata)
                ev_path = sess_dir / "motion_events.json"
                prev_events: list[dict[str, Any]] = []
                if ev_path.is_file():
                    try:
                        old_ev = json.loads(ev_path.read_text(encoding="utf-8"))
                        if isinstance(old_ev, dict) and isinstance(old_ev.get("events"), list):
                            prev_events = old_ev["events"]
                    except Exception:
                        pass
                merged_events = prev_events + [
                    {
                        "startMs": int(w["startMs"]),
                        "endMs": int(w["endMs"]),
                        "durationSec": max(1, int(round((int(w["endMs"]) - int(w["startMs"])) / 1000.0))),
                        "actionStartMs": int(w.get("actionStartMs") or w["startMs"]),
                        "peakMs": int(w["peakMs"]),
                        "peakEnergy": float(w["peakEnergy"]),
                        "triggerCameras": w["triggerCameras"],
                        "personDetected": bool(w["personDetected"]),
                        "personCount": int(w["personCount"]),
                        "personMaxConf": float(w["personMaxConf"]),
                        "personPeakMs": w["personPeakMs"],
                        "audioSource": w.get("audioSource", "none"),
                    }
                    for w in windows
                ]
                merged_events.sort(key=lambda e: int(e["startMs"]))
                ev_tmp = sess_dir / f".motion_events.{os.getpid()}.tmp"
                ev_tmp.write_text(json.dumps({"version": 1, "events": merged_events}, indent=2), encoding="utf-8")
                ev_tmp.replace(ev_path)
        finally:
            if pending_thumbs:
                try:
                    t_store.put_many(pending_thumbs, batch_size=200)
                    pending_thumbs.clear()
                except Exception:
                    pass
            if own_thumb:
                t_store.close_all()

        raw_deleted = 0
        if allow_delete:
            _prog("Cleaning yesterday raw buffer", 97)
            raw_deleted = _delete_raw_for_day(raw_root, day_str)

        person_wins = sum(1 for w in windows if w["personDetected"])
        summary = {
            "ok": True,
            "day": day_str,
            "chunksScanned": total_chunks,
            "windowsKept": len(windows),
            "personWindows": person_wins,
            "nonPersonWindows": len(windows) - person_wins,
            "segmentsCreated": segments_created,
            "thumbsSaved": thumbs_saved,
            "audioSources": sorted(audio_sources_seen),
            "workoutGapSegmentsHealed": healed_workout_segs,
            "rawDeleted": raw_deleted,
            "usedCuda": use_cuda,
            "elapsedSec": round(time.perf_counter() - t0, 2),
            "finishedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
        }
        try:
            st_path = logs_root / "last_compact_status.json"
            st_tmp = logs_root / f".last_compact.{os.getpid()}.tmp"
            st_tmp.write_text(json.dumps(summary, indent=2), encoding="utf-8")
            st_tmp.replace(st_path)
        except OSError:
            pass
        _prog("Done", 100)
        return summary
    finally:
        compact_lock.release()


def find_pending_past_days(raw_backup_root: Path, today_str: str | None = None) -> list[str]:
    """Return sorted `YYYY-MM-DD` past dates that still have raw chunks or raw audio."""
    today = today_str or date.today().strftime("%Y-%m-%d")
    today_compact = today.replace("-", "")
    days: set[str] = set()
    if not raw_backup_root.is_dir():
        return []
    for sub in raw_backup_root.iterdir():
        if not sub.is_dir():
            continue
        if sub.name == "s330_audio":
            for d in sub.iterdir():
                if d.is_dir() and _DAY_DIR_RE.match(d.name) and d.name < today and any(d.glob("raw_aud_*.m4a")):
                    days.add(d.name)
            continue
        for p in sub.glob("raw_*"):
            m = _RAW_CHUNK_RE.match(p.name)
            if m and m.group(1) < today_compact:
                d_s = f"{m.group(1)[:4]}-{m.group(1)[4:6]}-{m.group(1)[6:8]}"
                days.add(d_s)
    return sorted(days)


def main(argv: Sequence[str] | None = None) -> int:
    if os.name == "nt":
        try:
            import ctypes as _ct
            _k32 = _ct.windll.kernel32
            _k32.GetCurrentProcess.restype = _ct.c_void_p
            _k32.SetPriorityClass.argtypes = [_ct.c_void_p, _ct.c_uint32]
            _k32.SetPriorityClass.restype = _ct.c_int
            _k32.SetPriorityClass(_k32.GetCurrentProcess(), 0x00004000)
        except Exception:
            pass
    parser = argparse.ArgumentParser(description="ArmoryCam 1 AM motion + YOLO compactor")
    parser.add_argument("--date", default="all-past", help="'today', 'yesterday', 'all-past', or YYYY-MM-DD")
    parser.add_argument("--root", default="", help="ArmoryCam root (default: S:\\ArmoryCam or ARMORY_CAM_ROOT)")
    parser.add_argument("--raw-root", default="", help="Raw 24/7 backup root (default: config backup247Root)")
    parser.add_argument("--no-delete", action="store_true", help="Keep raw chunks after compaction")
    parser.add_argument("--emit-progress", action="store_true", help="Emit __COMPACT_PROGRESS__ JSON lines on stdout")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    ac = _server_helpers()
    svc = ac.ArmoryCamService(
        root_dir=Path(args.root) if args.root else None,
        voice_autostart=False,
    )
    try:
        raw_root = Path(args.raw_root) if args.raw_root else svc.backup247_root
        today_str = date.today().strftime("%Y-%m-%d")
        if args.date == "today":
            target_days = [today_str]
        elif args.date == "yesterday":
            target_days = [(date.today() - timedelta(days=1)).strftime("%Y-%m-%d")]
        elif args.date in ("all-past", "--all-past"):
            target_days = find_pending_past_days(raw_root, today_str=today_str)
            yest = (date.today() - timedelta(days=1)).strftime("%Y-%m-%d")
            if not target_days:
                target_days = [yest]
        else:
            target_days = [args.date]

        had_error = False
        log = logging.getLogger("armory-compactor")
        for d_str in target_days:
            try:
                prog_cb = None
                if args.emit_progress:
                    def _emit_prog(stage: str, pct: int, _day: str = d_str) -> None:
                        print(
                            "__COMPACT_PROGRESS__" + json.dumps({"stage": stage, "pct": int(pct), "day": _day}),
                            flush=True,
                        )

                    prog_cb = _emit_prog
                res = compact_day(
                    svc.root,
                    raw_root,
                    d_str,
                    cameras=svc.cameras,
                    room_audio=svc.room_audio,
                    thumb_store=svc.thumb_store,
                    ffmpeg_bin=svc.ffmpeg,
                    ffprobe_bin=svc.ffprobe,
                    delete_raw=(not args.no_delete) and (d_str < today_str),
                    progress_cb=prog_cb,
                )
                print(json.dumps(res), flush=True)
            except Exception as exc:
                had_error = True
                log.exception("compact_day(%s) failed: %s", d_str, exc)
                print(json.dumps({"ok": False, "day": d_str, "error": str(exc)}), flush=True)
        removed_cap = enforce_raw_storage_cap(raw_root, svc.backup247_max_raw_gb)
        if removed_cap:
            log.info("Raw cap trimmed %d old files", removed_cap)
    finally:
        svc.thumb_store.close_all()
    return 1 if had_error else 0


if __name__ == "__main__":
    raise SystemExit(main())
