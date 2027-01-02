"""Isolated Buddy Phone-Cam upload, FFmpeg finalize, 1-worker FIFO GPU queue & TTL pruner.

Backed exclusively by `LocalDiskStore("S:/ArmoryCam/rackclip_sessions")` (or an injected
`StorageAdapter`) with every object key strictly inside `sessions/buddy-<id>/<clipId>/...`.

Hard isolation guarantees:
  - NEVER accepts `lanUrl` or `fileName` and NEVER imports/calls `_resolve_clip_file`.
  - NEVER reads or writes `S:\\ArmoryCam\\clips\\`, `clips/index.jsonl`, `audits/`,
    `calibration/pose_profiles.json`, Golden-Clip harvest, Drive mirrors, `plate_reader.py`,
    or Wallboard/Hub/Voice/Recorder state.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import hashlib
import hmac
import json
import logging
import math
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import threading
import time
from typing import Any, Callable

try:
    from . import clip_analytics as ca
    from . import lift_identifier as li
    from . import pose_backends as pb
    from . import rack_engine as re_mod
    from .storage_adapter import (
        DEFAULT_RACKCLIP_SESSIONS_ROOT,
        LocalDiskStore,
        normalize_storage_key,
        save_json_object,
    )
except ImportError:
    import clip_analytics as ca  # type: ignore[no-redef]
    import lift_identifier as li  # type: ignore[no-redef]
    import pose_backends as pb  # type: ignore[no-redef]
    import rack_engine as re_mod  # type: ignore[no-redef]
    from storage_adapter import (  # type: ignore[no-redef]
        DEFAULT_RACKCLIP_SESSIONS_ROOT,
        LocalDiskStore,
        normalize_storage_key,
        save_json_object,
    )

BUDDY_SESSION_SCHEMA = "rackclip.buddy.session.v1"
BUDDY_JOB_SCHEMA = "rackclip.buddy.job.v1"
BUDDY_URL_PREFIX = "/api/rackclip/buddy/files"
DEFAULT_BUDDY_POSE_BACKEND = "rfdetr_m+rtmpose-x"

BUDDY_SESSION_ID_RE = re.compile(r"^buddy-[A-Za-z0-9_-]{12,64}$")
BUDDY_CLIP_ID_RE = re.compile(r"^clip-[A-Za-z0-9_-]{8,64}$")
ALLOWED_BUDDY_ARTIFACTS = frozenset({"clip.mp4", "clip.json", "analytics.json", "load.json"})
FORBIDDEN_ARMORY_FIELDS = frozenset({"lanUrl", "fileName", "lan_url", "file_name"})

DEFAULT_TTL_SEC = int(os.environ.get("RACKCLIP_BUDDY_TTL_SEC", str(7 * 86400)))
DEFAULT_MAX_CHUNK_BYTES = int(os.environ.get("RACKCLIP_BUDDY_MAX_CHUNK_BYTES", str(8 * 1024 * 1024)))
DEFAULT_MAX_CLIP_BYTES = int(os.environ.get("RACKCLIP_BUDDY_MAX_CLIP_BYTES", str(120 * 1024 * 1024)))
DEFAULT_MAX_CHUNKS_PER_CLIP = int(os.environ.get("RACKCLIP_BUDDY_MAX_CHUNKS_PER_CLIP", "300"))
DEFAULT_MAX_CLIPS_PER_SESSION = int(os.environ.get("RACKCLIP_BUDDY_MAX_CLIPS_PER_SESSION", "40"))
DEFAULT_MAX_ACTIVE_SESSIONS = int(os.environ.get("RACKCLIP_BUDDY_MAX_ACTIVE_SESSIONS", "200"))
DEFAULT_SESSIONS_PER_IP_PER_HOUR = int(os.environ.get("RACKCLIP_BUDDY_SESSIONS_PER_IP_HR", "12"))
DEFAULT_CLIPS_PER_SESSION_PER_HOUR = int(os.environ.get("RACKCLIP_BUDDY_CLIPS_PER_SESSION_HR", "60"))
DEFAULT_CHUNKS_PER_SESSION_PER_MIN = int(os.environ.get("RACKCLIP_BUDDY_CHUNKS_PER_SESSION_MIN", "180"))
DEFAULT_FINALIZES_PER_SESSION_PER_HOUR = int(os.environ.get("RACKCLIP_BUDDY_FINALIZES_PER_SESSION_HR", "30"))
DEFAULT_TRANSCODE_TIMEOUT_SEC = 120


def _now_ms() -> int:
    return int(time.time() * 1000)


def _sha256_str(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _subprocess_no_window_kwargs() -> dict[str, Any]:
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
    return {}


def _resolve_ffmpeg_bin(explicit: str | None = None) -> str:
    exe = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    candidates = [
        explicit,
        os.environ.get("ARMORY_FFMPEG"),
        str(Path(r"C:\Users\davef\Tools\ffmpeg\bin") / exe),
        str(Path(os.path.expanduser("~")) / "Tools" / "ffmpeg" / "bin" / exe),
        shutil.which("ffmpeg"),
    ]
    for cand in candidates:
        if cand and str(cand).strip():
            p = Path(str(cand).strip())
            if p.is_file() or (cand == shutil.which("ffmpeg")):
                return str(cand).strip()
    return exe


def _resolve_ffprobe_bin(ffmpeg_bin: str) -> str | None:
    exe = "ffprobe.exe" if os.name == "nt" else "ffprobe"
    p = Path(ffmpeg_bin)
    if p.is_file():
        sib = p.with_name(exe)
        if sib.is_file():
            return str(sib)
    for cand in (
        os.environ.get("ARMORY_FFPROBE"),
        str(Path(r"C:\Users\davef\Tools\ffmpeg\bin") / exe),
        str(Path(os.path.expanduser("~")) / "Tools" / "ffmpeg" / "bin" / exe),
        shutil.which("ffprobe"),
    ):
        if cand and Path(str(cand)).is_file():
            return str(cand)
    return None


def _probe_nvenc_available(ffmpeg_bin: str) -> bool:
    try:
        try:
            from .armory_cam_server import probe_ffmpeg_h264_nvenc
        except ImportError:
            from armory_cam_server import probe_ffmpeg_h264_nvenc  # type: ignore[no-redef]
        return bool(probe_ffmpeg_h264_nvenc(ffmpeg_bin))
    except Exception:
        return False


def _probe_input_fps_and_audio(ffmpeg_bin: str, src_path: Path) -> tuple[float, bool]:
    """Return `(target_cfr_fps, has_audio)` clamped cleanly for VFR mobile WebM/MP4 inputs."""
    target_fps = 30.0
    has_audio = False
    ffprobe = _resolve_ffprobe_bin(ffmpeg_bin)
    if not ffprobe:
        return target_fps, True
    try:
        res = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-print_format",
                "json",
                "-show_streams",
                str(src_path),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            **_subprocess_no_window_kwargs(),
        )
        if res.returncode != 0 or not res.stdout.strip():
            return target_fps, True
        info = json.loads(res.stdout)
        for st in info.get("streams") or []:
            ctype = str(st.get("codec_type") or "").lower()
            if ctype == "audio":
                has_audio = True
            elif ctype == "video":
                for rate_key in ("avg_frame_rate", "r_frame_rate"):
                    raw_rate = str(st.get(rate_key) or "").strip()
                    if "/" in raw_rate:
                        num_s, den_s = raw_rate.split("/", 1)
                        try:
                            num = float(num_s)
                            den = float(den_s)
                            if den > 0 and num > 0:
                                val = num / den
                                if 12.0 <= val <= 60.5:
                                    target_fps = round(val, 3)
                                    break
                        except ValueError:
                            pass
    except Exception:
        return target_fps, True
    return target_fps, has_audio


def transcode_to_h264_faststart(
    src_path: Path,
    dst_path: Path,
    *,
    ffmpeg_bin: str | None = None,
    nvenc_sem: threading.Semaphore | None = None,
    force_cpu: bool = False,
    timeout_sec: int = DEFAULT_TRANSCODE_TIMEOUT_SEC,
) -> dict[str, Any]:
    """Transcode mobile MP4/WebM (H.264/VP8/VP9) to H.264 + AAC `+faststart` MP4.

    Tries `h264_nvenc` (sharing `nvenc_sem`) first and falls back cleanly to `libx264`.
    Guarantees even `yuv420p` dimensions and sane CFR timestamps for OpenCV/ONNX + Safari/Android.
    """
    ff = _resolve_ffmpeg_bin(ffmpeg_bin)
    t0 = time.monotonic()
    target_fps, has_audio = _probe_input_fps_and_audio(ff, src_path)

    # Normalize odd dimensions for yuv420p/NVENC and cap ultra-tall 4K mobile uploads at 1080p
    vf_filter = "scale='if(gt(iw,ih),min(1920,iw),-2)':'if(gt(iw,ih),-2,min(1920,ih))',scale=trunc(iw/2)*2:trunc(ih/2)*2"
    audio_args = (
        ["-map", "0:a:0?", "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2"]
        if has_audio
        else ["-an"]
    )
    common_tail = [
        *audio_args,
        "-movflags",
        "+faststart",
        "-f",
        "mp4",
        str(dst_path),
    ]

    def _run_encode(use_nvenc: bool) -> tuple[bool, str]:
        if use_nvenc:
            v_args = [
                "-c:v", "h264_nvenc",
                "-preset", "p4",
                "-rc", "vbr",
                "-cq", "22",
                "-b:v", "0",
                "-maxrate", "6500k",
                "-bufsize", "13000k",
                "-g", "30",
                "-bf", "0",
                "-pix_fmt", "yuv420p",
            ]
        else:
            v_args = [
                "-c:v", "libx264",
                "-preset", "veryfast",
                "-crf", "22",
                "-maxrate", "6500k",
                "-bufsize", "13000k",
                "-g", "30",
                "-bf", "0",
                "-pix_fmt", "yuv420p",
                "-threads", "4",
            ]
        cmd = [
            ff,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(src_path),
            "-map",
            "0:v:0",
            "-vf",
            vf_filter,
            "-fps_mode",
            "cfr",
            "-r",
            f"{target_fps:g}",
            *v_args,
            *common_tail,
        ]
        acquired = False
        try:
            if use_nvenc and nvenc_sem is not None:
                nvenc_sem.acquire()
                acquired = True
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=max(15, int(timeout_sec)),
                **_subprocess_no_window_kwargs(),
            )
            if res.returncode == 0 and dst_path.is_file() and dst_path.stat().st_size > 0:
                return True, ""
            err_tail = (res.stderr or res.stdout or f"ffmpeg exit {res.returncode}").strip()
            return False, err_tail[-500:]
        except subprocess.TimeoutExpired:
            return False, f"ffmpeg timed out after {timeout_sec}s"
        except Exception as exc:
            return False, str(exc)
        finally:
            if acquired and nvenc_sem is not None:
                nvenc_sem.release()

    use_nvenc = (not force_cpu) and _probe_nvenc_available(ff)
    codec_used = "h264_nvenc" if use_nvenc else "libx264"
    ok, err = _run_encode(use_nvenc)
    if not ok and use_nvenc:
        try:
            dst_path.unlink(missing_ok=True)
        except OSError:
            pass
        codec_used = "libx264"
        ok, err = _run_encode(False)
    if not ok:
        try:
            dst_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise RuntimeError(f"FFmpeg finalize failed: {err or 'unknown error'}")

    geom = re_mod._probe_video_geometry(dst_path)
    if geom.get("width", 0) <= 0 or geom.get("height", 0) <= 0:
        try:
            dst_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise RuntimeError("Finalized MP4 has no readable video stream")

    elapsed_ms = int(round((time.monotonic() - t0) * 1000))
    return {
        "codec": codec_used,
        "elapsedMs": elapsed_ms,
        "bytes": int(dst_path.stat().st_size),
        "hasAudio": has_audio,
        "fps": geom["fps"],
        "width": geom["width"],
        "height": geom["height"],
        "durationSec": geom["durationSec"],
    }


def compute_auto_trim_window(
    clip_doc: dict[str, Any],
    analytics_doc: dict[str, Any],
    *,
    pad_sec: float = 0.5,
    min_trim_saved_sec: float = 1.5,
    min_output_sec: float = 1.5,
) -> tuple[float, float] | None:
    """Return `(trim_start_sec, trim_end_sec)` when confident rep boundaries cut `>= 1.5 s` of dead space."""
    if not isinstance(clip_doc, dict) or not isinstance(analytics_doc, dict):
        return None
    if analytics_doc.get("mode") != "reps":
        return None
    det_reps = int(analytics_doc.get("detectedReps") or 0)
    method = str(analytics_doc.get("method") or "")
    conf = float(analytics_doc.get("confidence") or 0.0)
    if det_reps < 1 or method in ("", "none", "pose_v2:single_fallback") or conf < 0.60:
        return None
    first_s = analytics_doc.get("firstRepStartSec")
    last_e = analytics_doc.get("lastRepEndSec")
    if first_s is None or last_e is None:
        return None
    try:
        fs = float(first_s)
        le = float(last_e)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(fs) and math.isfinite(le)) or le <= fs:
        return None

    media = clip_doc.get("media") if isinstance(clip_doc.get("media"), dict) else {}
    orig_dur = float(media.get("durationSec") or analytics_doc.get("clipDurSec") or 0.0)
    if not math.isfinite(orig_dur) or orig_dur <= 0.0:
        return None

    t0 = max(0.0, fs - max(0.0, float(pad_sec)))
    t1 = min(orig_dur, le + max(0.0, float(pad_sec)))
    new_span = t1 - t0
    saved = t0 + max(0.0, orig_dur - t1)
    if saved < float(min_trim_saved_sec) or new_span < float(min_output_sec):
        return None
    return (round(t0, 3), round(t1, 3))


def trim_mp4_clean(
    src_path: Path,
    dst_path: Path,
    *,
    start_sec: float,
    duration_sec: float,
    ffmpeg_bin: str | None = None,
    nvenc_sem: threading.Semaphore | None = None,
    force_cpu: bool = False,
    timeout_sec: int = 60,
) -> dict[str, Any]:
    """Frame-accurately trim `src_path` to `[start_sec, start_sec + duration_sec]` (NVENC w/ libx264 fallback + `+faststart`)."""
    ff = _resolve_ffmpeg_bin(ffmpeg_bin)
    t0 = time.monotonic()
    target_fps, has_audio = _probe_input_fps_and_audio(ff, src_path)
    audio_args = (
        ["-map", "0:a:0?", "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2"]
        if has_audio
        else ["-an"]
    )

    def _run_trim(use_nvenc: bool) -> tuple[bool, str]:
        if use_nvenc:
            v_args = [
                "-c:v", "h264_nvenc",
                "-preset", "p4",
                "-rc", "vbr",
                "-cq", "21",
                "-b:v", "0",
                "-maxrate", "6500k",
                "-bufsize", "13000k",
                "-g", "30",
                "-bf", "0",
                "-pix_fmt", "yuv420p",
            ]
        else:
            v_args = [
                "-c:v", "libx264",
                "-preset", "veryfast",
                "-crf", "21",
                "-maxrate", "6500k",
                "-bufsize", "13000k",
                "-g", "30",
                "-bf", "0",
                "-pix_fmt", "yuv420p",
                "-threads", "4",
            ]
        # Place `-ss` after `-i` for exact frame-accurate 0.000 origin on short gym clips
        cmd = [
            ff,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(src_path),
            "-ss",
            f"{max(0.0, float(start_sec)):.3f}",
            "-t",
            f"{max(0.5, float(duration_sec)):.3f}",
            "-map",
            "0:v:0",
            "-fps_mode",
            "cfr",
            "-r",
            f"{target_fps:g}",
            *v_args,
            *audio_args,
            "-movflags",
            "+faststart",
            "-f",
            "mp4",
            str(dst_path),
        ]
        acquired = False
        try:
            if use_nvenc and nvenc_sem is not None:
                nvenc_sem.acquire()
                acquired = True
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=max(15, int(timeout_sec)),
                **_subprocess_no_window_kwargs(),
            )
            if res.returncode == 0 and dst_path.is_file() and dst_path.stat().st_size > 0:
                return True, ""
            err_tail = (res.stderr or res.stdout or f"ffmpeg exit {res.returncode}").strip()
            return False, err_tail[-500:]
        except subprocess.TimeoutExpired:
            return False, f"ffmpeg auto-trim timed out after {timeout_sec}s"
        except Exception as exc:
            return False, str(exc)
        finally:
            if acquired and nvenc_sem is not None:
                nvenc_sem.release()

    use_nvenc = (not force_cpu) and _probe_nvenc_available(ff)
    codec_used = "h264_nvenc" if use_nvenc else "libx264"
    ok, err = _run_trim(use_nvenc)
    if not ok and use_nvenc:
        try:
            dst_path.unlink(missing_ok=True)
        except OSError:
            pass
        codec_used = "libx264"
        ok, err = _run_trim(False)
    if not ok:
        try:
            dst_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise RuntimeError(f"FFmpeg auto-trim failed: {err or 'unknown error'}")

    geom = re_mod._probe_video_geometry(dst_path)
    if geom.get("width", 0) <= 0 or geom.get("height", 0) <= 0 or geom.get("durationSec", 0.0) <= 0.4:
        try:
            dst_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise RuntimeError("Auto-trimmed MP4 has invalid video stream")

    return {
        "codec": codec_used,
        "elapsedMs": int(round((time.monotonic() - t0) * 1000)),
        "bytes": int(dst_path.stat().st_size),
        "hasAudio": has_audio,
        "fps": geom["fps"],
        "width": geom["width"],
        "height": geom["height"],
        "durationSec": geom["durationSec"],
    }


def shift_sidecars_for_trim(
    clip_doc: dict[str, Any],
    analytics_doc: dict[str, Any],
    *,
    trim_start_sec: float,
    new_geom: dict[str, Any],
    mp4_path: Path | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Shift `RC` and `RA` timestamps in exact lockstep after trimming `clip.mp4` by `trim_start_sec`."""
    offset = max(0.0, float(trim_start_sec))
    new_dur = round(max(0.1, float(new_geom.get("durationSec") or 0.0)), 2)

    rc = json.loads(json.dumps(clip_doc))
    ra = json.loads(json.dumps(analytics_doc))

    ra["clipDurSec"] = new_dur
    if mp4_path is not None and mp4_path.is_file():
        st = mp4_path.stat()
        ra["clipMtimeNs"] = int(st.st_mtime_ns)
        ra["clipSize"] = int(st.st_size)

    reps_in = ra.get("reps")
    shifted_reps: list[dict[str, Any]] = []
    if isinstance(reps_in, list):
        for r in reps_in:
            if not isinstance(r, dict):
                continue
            rcopy = dict(r)
            s_new = round(max(0.0, min(new_dur, float(r.get("startSec") or 0.0) - offset)), 2)
            t_new = round(max(s_new, min(new_dur, float(r.get("turnSec") or s_new) - offset)), 2)
            e_new = round(max(t_new, min(new_dur, float(r.get("endSec") or t_new) - offset)), 2)
            rcopy["startSec"] = s_new
            rcopy["turnSec"] = t_new
            rcopy["endSec"] = e_new
            shifted_reps.append(rcopy)
        ra["reps"] = shifted_reps

    if shifted_reps:
        ra["firstRepStartSec"] = shifted_reps[0]["startSec"]
        ra["lastRepEndSec"] = shifted_reps[-1]["endSec"]
    else:
        if ra.get("firstRepStartSec") is not None:
            ra["firstRepStartSec"] = round(max(0.0, min(new_dur, float(ra["firstRepStartSec"]) - offset)), 2)
        if ra.get("lastRepEndSec") is not None:
            fs_ref = float(ra.get("firstRepStartSec") or 0.0)
            ra["lastRepEndSec"] = round(max(fs_ref, min(new_dur, float(ra["lastRepEndSec"]) - offset)), 2)

    bp_in = ra.get("barPath")
    if isinstance(bp_in, list) and bp_in:
        shifted_bp: list[dict[str, Any]] = []
        for pt in bp_in:
            if not isinstance(pt, dict):
                continue
            t_raw = float(pt.get("t") or 0.0) - offset
            if t_raw < -0.08 or t_raw > new_dur + 0.08:
                continue
            pt_copy = dict(pt)
            pt_copy["t"] = round(max(0.0, min(new_dur, t_raw)), 3)
            shifted_bp.append(pt_copy)
        if shifted_bp:
            ra["barPath"] = shifted_bp
        else:
            ra.pop("barPath", None)

    media = rc.setdefault("media", {})
    media["durationSec"] = new_dur
    if new_geom.get("bytes") is not None:
        media["bytes"] = max(0, int(new_geom["bytes"]))
    if new_geom.get("fps") is not None:
        media["fps"] = round(max(0.0, float(new_geom["fps"])), 3)
    if new_geom.get("width") is not None:
        media["width"] = max(0, int(new_geom["width"]))
    if new_geom.get("height") is not None:
        media["height"] = max(0, int(new_geom["height"]))

    win = rc.setdefault("window", {})
    win["trimStartSec"] = 0.0
    win["trimEndSec"] = new_dur
    win["unrackSec"] = ra.get("firstRepStartSec")
    win["rerackSec"] = ra.get("lastRepEndSec")

    return rc, ra


class _SlidingWindowLimiter:
    """Thread-safe per-key sliding-window rate limiter."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._events: dict[str, deque[float]] = {}

    def allow(self, key: str, *, limit: int, window_sec: float, now: float | None = None) -> tuple[bool, float]:
        if limit <= 0:
            return True, 0.0
        t = time.monotonic() if now is None else float(now)
        cutoff = t - float(window_sec)
        with self._lock:
            q = self._events.get(key)
            if q is None:
                q = deque()
                self._events[key] = q
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= limit:
                retry_after = max(1.0, (q[0] + float(window_sec)) - t)
                return False, retry_after
            q.append(t)
            # Periodic cleanup of empty keys
            if len(self._events) > 2048:
                stale = [k for k, dq in self._events.items() if not dq or dq[-1] <= cutoff]
                for k in stale:
                    self._events.pop(k, None)
            return True, 0.0


def prune_expired_sessions(
    sessions_root: str | Path = DEFAULT_RACKCLIP_SESSIONS_ROOT,
    *,
    now_ms: int | None = None,
    default_ttl_sec: int = DEFAULT_TTL_SEC,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Delete expired `sessions/buddy-*` directories strictly inside `sessions_root`."""
    root = Path(sessions_root).resolve()
    sess_base = (root / "sessions").resolve()
    eff_now_ms = _now_ms() if now_ms is None else int(now_ms)
    removed: list[str] = []
    kept: list[str] = []
    errors: list[str] = []
    freed_bytes = 0

    if not sess_base.is_dir():
        return {
            "ok": True,
            "root": str(root),
            "scanned": 0,
            "removed": [],
            "kept": [],
            "freedBytes": 0,
            "errors": [],
            "dryRun": bool(dry_run),
        }

    for entry in sorted(sess_base.iterdir(), key=lambda p: p.name):
        if not entry.is_dir() or not entry.name.startswith("buddy-"):
            continue
        if not BUDDY_SESSION_ID_RE.match(entry.name):
            continue
        resolved = entry.resolve()
        if not resolved.is_relative_to(sess_base) or resolved == sess_base:
            continue

        expired = False
        meta_path = resolved / "session.json"
        if meta_path.is_file():
            try:
                doc = json.loads(meta_path.read_text(encoding="utf-8"))
                exp_ms = int(doc.get("expiresAtMs") or 0)
                if exp_ms > 0 and exp_ms <= eff_now_ms:
                    expired = True
            except Exception:
                try:
                    age_sec = (eff_now_ms / 1000.0) - meta_path.stat().st_mtime
                    expired = age_sec >= max(3600, int(default_ttl_sec))
                except OSError:
                    expired = False
        else:
            try:
                age_sec = (eff_now_ms / 1000.0) - resolved.stat().st_mtime
                expired = age_sec >= max(3600, int(default_ttl_sec))
            except OSError:
                expired = False

        if not expired:
            kept.append(entry.name)
            continue

        dir_bytes = 0
        try:
            for f in resolved.rglob("*"):
                if f.is_file():
                    try:
                        dir_bytes += f.stat().st_size
                    except OSError:
                        pass
            if not dry_run:
                shutil.rmtree(resolved)
            removed.append(entry.name)
            freed_bytes += dir_bytes
        except Exception as exc:
            errors.append(f"{entry.name}: {exc}")

    return {
        "ok": len(errors) == 0,
        "root": str(root),
        "scanned": len(removed) + len(kept) + len(errors),
        "removed": removed,
        "kept": kept,
        "freedBytes": freed_bytes,
        "errors": errors,
        "dryRun": bool(dry_run),
    }


@dataclass
class BuddyLimits:
    ttl_sec: int = DEFAULT_TTL_SEC
    max_chunk_bytes: int = DEFAULT_MAX_CHUNK_BYTES
    max_clip_bytes: int = DEFAULT_MAX_CLIP_BYTES
    max_chunks_per_clip: int = DEFAULT_MAX_CHUNKS_PER_CLIP
    max_clips_per_session: int = DEFAULT_MAX_CLIPS_PER_SESSION
    max_active_sessions: int = DEFAULT_MAX_ACTIVE_SESSIONS
    sessions_per_ip_per_hour: int = DEFAULT_SESSIONS_PER_IP_PER_HOUR
    clips_per_session_per_hour: int = DEFAULT_CLIPS_PER_SESSION_PER_HOUR
    chunks_per_session_per_min: int = DEFAULT_CHUNKS_PER_SESSION_PER_MIN
    finalizes_per_session_per_hour: int = DEFAULT_FINALIZES_PER_SESSION_PER_HOUR

    def to_public_dict(self) -> dict[str, int]:
        return {
            "maxChunkBytes": int(self.max_chunk_bytes),
            "maxClipBytes": int(self.max_clip_bytes),
            "maxChunksPerClip": int(self.max_chunks_per_clip),
            "maxClipsPerSession": int(self.max_clips_per_session),
            "ttlSec": int(self.ttl_sec),
        }


class BuddyError(Exception):
    """Structured HTTP-mapped error raised by `BuddyService`."""

    def __init__(self, status: int, message: string_or_str, *, extra: dict[str, Any] | None = None) -> None:
        super().__init__(str(message))
        self.status = int(status)
        self.message = str(message)
        self.extra = dict(extra or {})


string_or_str = str


class BuddyService:
    """Isolated Buddy Phone-Cam session, chunk upload, transcode, and 1-worker FIFO queue manager."""

    def __init__(
        self,
        *,
        store: LocalDiskStore | None = None,
        engine: re_mod.RackEngine | None = None,
        ffmpeg_bin: str | None = None,
        nvenc_sem: threading.Semaphore | None = None,
        is_live_cut_active_fn: Callable[[], bool] | None = None,
        is_workout_active_fn: Callable[[], bool] | None = None,
        defer_whole_workout: bool | None = None,
        default_pose_backend: str = DEFAULT_BUDDY_POSE_BACKEND,
        limits: BuddyLimits | None = None,
        defer_poll_sec: float = 0.5,
        force_cpu_transcode: bool = False,
        usage_root: str | Path | None = None,
        enable_auto_identify: bool = True,
        identify_timeout_sec: float = li.DEFAULT_IDENTIFY_TIMEOUT_SEC,
        identify_fn: Callable[..., dict[str, Any]] | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self.store = (
            store
            if store is not None
            else LocalDiskStore(DEFAULT_RACKCLIP_SESSIONS_ROOT, url_prefix=BUDDY_URL_PREFIX)
        )
        self.engine = (
            engine
            if engine is not None
            else re_mod.RackEngine(storage=self.store, pose_backend=default_pose_backend)
        )
        self.ffmpeg_bin = _resolve_ffmpeg_bin(ffmpeg_bin)
        self.nvenc_sem = nvenc_sem
        self._is_live_cut_active_fn = is_live_cut_active_fn or (lambda: False)
        self._is_workout_active_fn = is_workout_active_fn or (lambda: False)
        if defer_whole_workout is None:
            self.defer_whole_workout = os.environ.get("RACKCLIP_BUDDY_DEFER_WHOLE_WORKOUT", "0").strip().lower() in (
                "1", "true", "yes", "on",
            )
        else:
            self.defer_whole_workout = bool(defer_whole_workout)
        self.default_pose_backend = pb.normalize_backend_name(default_pose_backend)
        self.limits = limits or BuddyLimits()
        self.defer_poll_sec = max(0.02, float(defer_poll_sec))
        self.force_cpu_transcode = bool(force_cpu_transcode)
        self.usage_root = Path(usage_root) if usage_root is not None else None
        self.enable_auto_identify = bool(enable_auto_identify)
        self.identify_timeout_sec = max(0.2, float(identify_timeout_sec))
        self._identify_fn = identify_fn or li.identify_clip_from_strip
        self.log = logger or logging.getLogger("rackclip.buddy")

        self._meta_lock = threading.RLock()
        self._rate = _SlidingWindowLimiter()

        # 1-worker FIFO GPU queue
        self._queue_cond = threading.Condition()
        self._queue: deque[tuple[str, str]] = deque()
        self._queued_set: set[tuple[str, str]] = set()
        self._cancelled: set[tuple[str, str]] = set()
        self._jobs: dict[tuple[str, str], dict[str, Any]] = {}
        # Finalizes actually running in THIS process. A persisted `status == "finalizing"` without an entry here is
        # stale (service restarted / crashed mid-transcode) and must not 409 the clip forever.
        self._finalizing_inflight: set[tuple[str, str]] = set()
        self._stop_event = threading.Event()
        self._worker_thread: threading.Thread | None = None

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start(self, *, recover_pending: bool = True) -> None:
        with self._queue_cond:
            self._stop_event.clear()
            if self._worker_thread is None or not self._worker_thread.is_alive():
                t = threading.Thread(
                    target=self._worker_loop,
                    name="buddy-rackengine-worker",
                    daemon=True,
                )
                t.start()
                self._worker_thread = t
        if recover_pending:
            self._recover_pending_jobs()

    def stop(self, *, timeout_sec: float = 3.0) -> None:
        self._stop_event.set()
        with self._queue_cond:
            self._queue_cond.notify_all()
            t = self._worker_thread
        if t is not None and t.is_alive():
            t.join(timeout=max(0.2, float(timeout_sec)))

    def _ensure_worker_started(self) -> None:
        if self._worker_thread is None or not self._worker_thread.is_alive():
            self.start(recover_pending=False)

    def _recover_pending_jobs(self) -> None:
        """Re-enqueue unfinished clips that already have `clip.mp4` on disk after a restart."""
        sess_base = self.store.root_dir / "sessions"
        if not sess_base.is_dir():
            return
        now = _now_ms()
        for entry in sorted(sess_base.iterdir(), key=lambda p: p.name):
            if not entry.is_dir() or not BUDDY_SESSION_ID_RE.match(entry.name):
                continue
            doc = self._load_session_raw(entry.name)
            if not doc or int(doc.get("expiresAtMs") or 0) <= now:
                continue
            clips = doc.get("clips")
            if not isinstance(clips, dict):
                continue
            for cid, cmeta in clips.items():
                if not isinstance(cmeta, dict) or not BUDDY_CLIP_ID_RE.match(str(cid)):
                    continue
                st = str(cmeta.get("status") or "")
                if st not in ("queued", "running"):
                    continue
                mp4_key = f"sessions/{entry.name}/{cid}/clip.mp4"
                try:
                    mp4_path = self.store.resolve_local_path(mp4_key)
                except ValueError:
                    continue
                if not mp4_path.is_file():
                    continue
                self._enqueue_job(entry.name, cid, cmeta)

    # ------------------------------------------------------------------
    # Validation & Persistence Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _reject_forbidden_fields(body: dict[str, Any]) -> None:
        bad = [k for k in body.keys() if k in FORBIDDEN_ARMORY_FIELDS and body.get(k) not in (None, "")]
        if bad:
            raise BuddyError(400, f"Buddy endpoints do not accept Armory clip references ({', '.join(sorted(bad))})")

    @staticmethod
    def _validate_session_id(session_id: str) -> str:
        sid = str(session_id or "").strip()
        if not BUDDY_SESSION_ID_RE.match(sid):
            raise BuddyError(400, "Invalid buddy sessionId")
        return sid

    @staticmethod
    def _validate_clip_id(clip_id: str) -> str:
        cid = str(clip_id or "").strip()
        if not BUDDY_CLIP_ID_RE.match(cid):
            raise BuddyError(400, "Invalid buddy clipId")
        return cid

    def _session_key(self, sid: str) -> str:
        return f"sessions/{sid}/session.json"

    def _job_key(self, sid: str, cid: str) -> str:
        return f"sessions/{sid}/{cid}/job.json"

    def _chunk_key(self, sid: str, cid: str, index: int) -> str:
        return f"sessions/{sid}/{cid}/_chunks/{int(index):06d}.part"

    def _load_session_raw(self, sid: str) -> dict[str, Any] | None:
        try:
            p = self.store.resolve_local_path(self._session_key(sid))
        except ValueError:
            return None
        if not p.is_file():
            return None
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
            return doc if isinstance(doc, dict) else None
        except Exception:
            return None

    def _save_session_raw(self, sid: str, doc: dict[str, Any]) -> None:
        save_json_object(self.store, self._session_key(sid), doc)

    def _save_job_disk(self, sid: str, cid: str, job_doc: dict[str, Any]) -> None:
        # Store compact job snapshot on disk (avoid duplicating full RC/RA/RR JSON inside job.json)
        compact = {
            "schema": BUDDY_JOB_SCHEMA,
            "v": 1,
            "sessionId": sid,
            "clipId": cid,
            "state": job_doc.get("state"),
            "deferredForWorkout": bool(job_doc.get("deferredForWorkout")),
            "pct": int(job_doc.get("pct") or 0),
            "createdAtMs": job_doc.get("createdAtMs"),
            "startedAtMs": job_doc.get("startedAtMs"),
            "finishedAtMs": job_doc.get("finishedAtMs"),
            "transcodeCodec": job_doc.get("transcodeCodec"),
            "transcodeMs": job_doc.get("transcodeMs"),
            "analyzeMs": job_doc.get("analyzeMs"),
            "error": job_doc.get("error"),
        }
        save_json_object(self.store, self._job_key(sid, cid), compact)

    def _load_job_disk(self, sid: str, cid: str) -> dict[str, Any] | None:
        try:
            p = self.store.resolve_local_path(self._job_key(sid, cid))
        except ValueError:
            return None
        if not p.is_file():
            return None
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
            return doc if isinstance(doc, dict) else None
        except Exception:
            return None

    def _load_result_from_disk(self, sid: str, cid: str) -> dict[str, Any] | None:
        prefix = f"sessions/{sid}/{cid}"
        try:
            c_path = self.store.resolve_local_path(f"{prefix}/clip.json")
            a_path = self.store.resolve_local_path(f"{prefix}/analytics.json")
            l_path = self.store.resolve_local_path(f"{prefix}/load.json")
            v_path = self.store.resolve_local_path(f"{prefix}/clip.mp4")
        except ValueError:
            return None
        if not (c_path.is_file() and a_path.is_file()):
            return None
        try:
            clip_doc = json.loads(c_path.read_text(encoding="utf-8"))
            analytics_doc = json.loads(a_path.read_text(encoding="utf-8"))
            load_doc = json.loads(l_path.read_text(encoding="utf-8")) if l_path.is_file() else None
        except Exception:
            return None
        urls: dict[str, str] = {}
        if v_path.is_file():
            urls["video"] = self.store.get_url(f"{prefix}/clip.mp4")
        urls["clip"] = self.store.get_url(f"{prefix}/clip.json")
        urls["analytics"] = self.store.get_url(f"{prefix}/analytics.json")
        if l_path.is_file():
            urls["load"] = self.store.get_url(f"{prefix}/load.json")
        return {
            "clip": clip_doc,
            "analytics": analytics_doc,
            "load": load_doc,
            "urls": urls,
        }

    def authenticate(self, session_id: str, token: str | None) -> dict[str, Any]:
        """Validate session ID, bearer token, and TTL. Raises `BuddyError(400|401|403|404|410)`."""
        sid = self._validate_session_id(session_id)
        tok = str(token or "").strip()
        if not tok:
            raise BuddyError(401, "Missing session token")
        with self._meta_lock:
            doc = self._load_session_raw(sid)
        if doc is None:
            raise BuddyError(404, "Buddy session not found")
        expected_hash = str(doc.get("tokenHash") or "")
        if not expected_hash or not hmac.compare_digest(_sha256_str(tok), expected_hash):
            raise BuddyError(403, "Invalid session token")
        if int(doc.get("expiresAtMs") or 0) <= _now_ms():
            raise BuddyError(410, "Buddy session has expired")
        return doc

    def _count_active_sessions(self) -> int:
        sess_base = self.store.root_dir / "sessions"
        if not sess_base.is_dir():
            return 0
        count = 0
        for entry in sess_base.iterdir():
            if entry.is_dir() and BUDDY_SESSION_ID_RE.match(entry.name):
                count += 1
        return count

    @staticmethod
    def _parse_optional_lift_fields(body: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k in ("exId", "exName", "exType", "mime", "label"):
            if k in body and body[k] is not None:
                if not isinstance(body[k], str):
                    raise BuddyError(400, f"{k} must be a string")
                out[k] = body[k].strip()[:120]
        if "equipment" in body and body["equipment"] is not None:
            eq = str(body["equipment"]).strip()
            if eq and eq not in re_mod.VALID_EQUIPMENT:
                raise BuddyError(400, f"equipment must be one of {', '.join(re_mod.VALID_EQUIPMENT)}")
            if eq:
                out["equipment"] = eq
        if "loggedReps" in body and body["loggedReps"] is not None:
            try:
                v = re_mod._parse_optional_finite_float(body["loggedReps"], "loggedReps", allow_zero=False)
            except ValueError as exc:
                raise BuddyError(400, str(exc)) from exc
            if v is not None:
                out["loggedReps"] = v
        if "loggedWeightLb" in body and body["loggedWeightLb"] is not None:
            try:
                v = re_mod._parse_optional_finite_float(body["loggedWeightLb"], "loggedWeightLb", allow_zero=True)
            except ValueError as exc:
                raise BuddyError(400, str(exc)) from exc
            if v is not None:
                out["loggedWeightLb"] = v
        if "poseBackend" in body and body["poseBackend"] is not None and str(body["poseBackend"]).strip():
            raw_b = str(body["poseBackend"]).strip()
            if not pb.is_registered_backend(raw_b):
                raise BuddyError(
                    400,
                    f"Unknown poseBackend: {raw_b!r}",
                    extra={"allowedBackends": sorted(pb.BACKEND_REGISTRY.keys())},
                )
            out["poseBackend"] = pb.normalize_backend_name(raw_b)
        if "autoTrim" in body and body["autoTrim"] is not None:
            if not isinstance(body["autoTrim"], bool):
                raise BuddyError(400, "autoTrim must be a boolean")
            out["autoTrim"] = body["autoTrim"]
        return out

    # ------------------------------------------------------------------
    # Public API Operations
    # ------------------------------------------------------------------

    def create_session(self, *, client_ip: str = "127.0.0.1", body: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = body if isinstance(body, dict) else {}
        self._reject_forbidden_fields(payload)
        allowed, retry_after = self._rate.allow(
            f"create_sess:{client_ip}",
            limit=self.limits.sessions_per_ip_per_hour,
            window_sec=3600.0,
        )
        if not allowed:
            raise BuddyError(429, "Too many buddy sessions created recently; try again later", extra={"retryAfterSec": int(math.ceil(retry_after))})

        with self._meta_lock:
            if self._count_active_sessions() >= self.limits.max_active_sessions:
                prune_expired_sessions(self.store.root_dir, default_ttl_sec=self.limits.ttl_sec)
                if self._count_active_sessions() >= self.limits.max_active_sessions:
                    raise BuddyError(429, "Active buddy session capacity reached; try again later")

            now = _now_ms()
            expires_ms = now + int(self.limits.ttl_sec) * 1000
            sid = f"buddy-{secrets.token_urlsafe(16)}"
            token = secrets.token_urlsafe(32)
            label = str(payload.get("label") or "").strip()[:80]
            doc = {
                "schema": BUDDY_SESSION_SCHEMA,
                "v": 1,
                "sessionId": sid,
                "tokenHash": _sha256_str(token),
                "createdAtMs": now,
                "expiresAtMs": expires_ms,
                "label": label,
                "clips": {},
            }
            self._save_session_raw(sid, doc)

        return {
            "ok": True,
            "sessionId": sid,
            "token": token,
            "createdAtMs": now,
            "expiresAtMs": expires_ms,
            "ttlSec": int(self.limits.ttl_sec),
            "limits": self.limits.to_public_dict(),
        }

    def list_session(self, session_id: str, token: str | None) -> dict[str, Any]:
        doc = self.authenticate(session_id, token)
        sid = doc["sessionId"]
        clips_map = doc.get("clips") if isinstance(doc.get("clips"), dict) else {}
        items: list[dict[str, Any]] = []
        for cid, cmeta in sorted(clips_map.items(), key=lambda kv: int((kv[1] or {}).get("createdAtMs") or 0)):
            if not isinstance(cmeta, dict):
                continue
            job_view = self._build_job_view(sid, cid, cmeta, include_result=False)
            clip_rc = None
            urls: dict[str, str] = {}
            prefix = f"sessions/{sid}/{cid}"
            try:
                c_path = self.store.resolve_local_path(f"{prefix}/clip.json")
                if c_path.is_file():
                    clip_rc = json.loads(c_path.read_text(encoding="utf-8"))
                    urls["clip"] = self.store.get_url(f"{prefix}/clip.json")
                if self.store.resolve_local_path(f"{prefix}/clip.mp4").is_file():
                    urls["video"] = self.store.get_url(f"{prefix}/clip.mp4")
                if self.store.resolve_local_path(f"{prefix}/analytics.json").is_file():
                    urls["analytics"] = self.store.get_url(f"{prefix}/analytics.json")
                if self.store.resolve_local_path(f"{prefix}/load.json").is_file():
                    urls["load"] = self.store.get_url(f"{prefix}/load.json")
            except Exception:
                pass
            raw_status = str(cmeta.get("status") or "uploading")
            if raw_status == "finalizing" and (sid, cid) not in self._finalizing_inflight:
                raw_status = "uploading"  # stale (restart mid-transcode): chunks are intact, client can re-finalize
            items.append({
                "clipId": cid,
                "status": job_view["state"] if job_view else raw_status,
                "createdAtMs": int(cmeta.get("createdAtMs") or 0),
                "mime": str(cmeta.get("mime") or ""),
                "totalBytes": int(cmeta.get("totalBytes") or 0),
                "chunkCount": len(cmeta.get("chunks") or {}),
                "clip": clip_rc,
                "job": job_view,
                "urls": urls,
            })
        return {
            "ok": True,
            "sessionId": sid,
            "createdAtMs": int(doc.get("createdAtMs") or 0),
            "expiresAtMs": int(doc.get("expiresAtMs") or 0),
            "label": str(doc.get("label") or ""),
            "limits": self.limits.to_public_dict(),
            "clips": items,
        }

    def create_clip(
        self,
        session_id: str,
        token: str | None,
        *,
        body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        doc = self.authenticate(session_id, token)
        sid = doc["sessionId"]
        payload = body if isinstance(body, dict) else {}
        self._reject_forbidden_fields(payload)
        lift_fields = self._parse_optional_lift_fields(payload)

        allowed, retry_after = self._rate.allow(
            f"create_clip:{sid}",
            limit=self.limits.clips_per_session_per_hour,
            window_sec=3600.0,
        )
        if not allowed:
            raise BuddyError(429, "Clip creation rate limit exceeded for this session", extra={"retryAfterSec": int(math.ceil(retry_after))})

        with self._meta_lock:
            doc = self.authenticate(sid, token)
            clips = doc.setdefault("clips", {})
            if len(clips) >= self.limits.max_clips_per_session:
                raise BuddyError(429, f"Session clip limit reached ({self.limits.max_clips_per_session})")
            cid = f"clip-{secrets.token_hex(8)}"
            now = _now_ms()
            clips[cid] = {
                "clipId": cid,
                "createdAtMs": now,
                "status": "uploading",
                "mime": lift_fields.get("mime", ""),
                "exId": lift_fields.get("exId", ""),
                "exName": lift_fields.get("exName", ""),
                "exType": lift_fields.get("exType", ""),
                "equipment": lift_fields.get("equipment", "other"),
                "loggedReps": lift_fields.get("loggedReps"),
                "loggedWeightLb": lift_fields.get("loggedWeightLb"),
                "poseBackend": lift_fields.get("poseBackend", self.default_pose_backend),
                "autoTrim": lift_fields.get("autoTrim", True),
                "chunks": {},
                "totalBytes": 0,
                "finalizedAtMs": None,
            }
            self._save_session_raw(sid, doc)

        base_clip_route = f"/api/rackclip/buddy/sessions/{sid}/clips/{cid}"
        return {
            "ok": True,
            "sessionId": sid,
            "clipId": cid,
            "chunkUrl": f"{base_clip_route}/chunks/{{n}}",
            "finalizeUrl": f"{base_clip_route}/finalize",
            "jobUrl": f"{base_clip_route}/job",
            "maxChunkBytes": int(self.limits.max_chunk_bytes),
            "maxClipBytes": int(self.limits.max_clip_bytes),
            "maxChunksPerClip": int(self.limits.max_chunks_per_clip),
        }

    def put_chunk(
        self,
        session_id: str,
        token: str | None,
        clip_id: str,
        chunk_index: int,
        data: bytes,
        *,
        content_type: str | None = None,
    ) -> dict[str, Any]:
        doc = self.authenticate(session_id, token)
        sid = doc["sessionId"]
        cid = self._validate_clip_id(clip_id)

        if isinstance(chunk_index, bool) or not isinstance(chunk_index, int) or chunk_index < 0:
            raise BuddyError(400, "Chunk index must be an integer >= 0")
        if chunk_index >= self.limits.max_chunks_per_clip:
            raise BuddyError(400, f"Chunk index exceeds maxChunksPerClip ({self.limits.max_chunks_per_clip})")

        allowed, retry_after = self._rate.allow(
            f"put_chunk:{sid}",
            limit=self.limits.chunks_per_session_per_min,
            window_sec=60.0,
        )
        if not allowed:
            raise BuddyError(429, "Chunk upload rate limit exceeded; back off briefly", extra={"retryAfterSec": int(math.ceil(retry_after))})

        if not data:
            raise BuddyError(400, "Chunk payload must not be empty")
        chunk_len = len(data)
        if chunk_len > self.limits.max_chunk_bytes:
            raise BuddyError(413, f"Chunk exceeds maxChunkBytes ({self.limits.max_chunk_bytes})")

        digest = _sha256_bytes(data)
        idx_key = str(chunk_index)

        with self._meta_lock:
            doc = self.authenticate(sid, token)
            clips = doc.get("clips") if isinstance(doc.get("clips"), dict) else {}
            cmeta = clips.get(cid)
            if not isinstance(cmeta, dict):
                raise BuddyError(404, "Buddy clip not found")
            if cmeta.get("status") != "uploading":
                raise BuddyError(409, f"Clip is no longer accepting chunks (status={cmeta.get('status')})")

            chunks = cmeta.setdefault("chunks", {})
            prev = chunks.get(idx_key)
            if isinstance(prev, dict) and prev.get("sha256") == digest and int(prev.get("bytes") or 0) == chunk_len:
                # Verify chunk file still exists on disk before treating as duplicate
                c_path = self.store.resolve_local_path(self._chunk_key(sid, cid, chunk_index))
                if c_path.is_file():
                    return {
                        "ok": True,
                        "sessionId": sid,
                        "clipId": cid,
                        "index": chunk_index,
                        "bytes": chunk_len,
                        "sha256": digest,
                        "duplicate": True,
                        "totalBytes": int(cmeta.get("totalBytes") or 0),
                        "chunkCount": len(chunks),
                    }

            prev_bytes = int(prev.get("bytes") or 0) if isinstance(prev, dict) else 0
            cur_total = int(cmeta.get("totalBytes") or 0)
            new_total = cur_total - prev_bytes + chunk_len
            if new_total > self.limits.max_clip_bytes:
                raise BuddyError(413, f"Clip exceeds maxClipBytes ({self.limits.max_clip_bytes})")

            self.store.save_file(
                self._chunk_key(sid, cid, chunk_index),
                data,
                content_type=content_type or "application/octet-stream",
            )
            chunks[idx_key] = {"bytes": chunk_len, "sha256": digest}
            cmeta["totalBytes"] = new_total
            if content_type and not cmeta.get("mime") and content_type != "application/octet-stream":
                cmeta["mime"] = str(content_type).split(";", 1)[0].strip()
            self._save_session_raw(sid, doc)

        return {
            "ok": True,
            "sessionId": sid,
            "clipId": cid,
            "index": chunk_index,
            "bytes": chunk_len,
            "sha256": digest,
            "duplicate": False,
            "totalBytes": new_total,
            "chunkCount": len(chunks),
        }

    def finalize_clip(
        self,
        session_id: str,
        token: str | None,
        clip_id: str,
        *,
        body: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], int]:
        doc = self.authenticate(session_id, token)
        sid = doc["sessionId"]
        cid = self._validate_clip_id(clip_id)
        payload = body if isinstance(body, dict) else {}
        self._reject_forbidden_fields(payload)
        lift_fields = self._parse_optional_lift_fields(payload)

        total_chunks_req = payload.get("totalChunks")
        truncate = payload.get("truncate")
        if truncate is not None and not isinstance(truncate, bool):
            raise BuddyError(400, "truncate must be a boolean")
        truncate = bool(truncate)
        if total_chunks_req is not None:
            if isinstance(total_chunks_req, bool) or not isinstance(total_chunks_req, int) or total_chunks_req < 1:
                raise BuddyError(400, "totalChunks must be an integer >= 1")
            if total_chunks_req > self.limits.max_chunks_per_clip:
                raise BuddyError(400, f"totalChunks exceeds maxChunksPerClip ({self.limits.max_chunks_per_clip})")

        # Snapshot & mark finalizing atomically
        with self._meta_lock:
            doc = self.authenticate(sid, token)
            clips = doc.get("clips") if isinstance(doc.get("clips"), dict) else {}
            cmeta = clips.get(cid)
            if not isinstance(cmeta, dict):
                raise BuddyError(404, "Buddy clip not found")

            cur_status = str(cmeta.get("status") or "uploading")
            if cur_status in ("queued", "running", "done"):
                existing_job = self._build_job_view(sid, cid, cmeta, include_result=(cur_status == "done"))
                vkey = f"sessions/{sid}/{cid}/clip.mp4"
                return {
                    "ok": True,
                    "sessionId": sid,
                    "clipId": cid,
                    "alreadyFinalized": True,
                    "storageKey": vkey,
                    "videoUrl": self.store.get_url(vkey),
                    "job": existing_job,
                }, 200
            if cur_status == "finalizing":
                if (sid, cid) in self._finalizing_inflight:
                    raise BuddyError(409, "Clip is currently finalizing")
                self.log.warning("Buddy clip %s/%s was stuck in 'finalizing' (no live transcode) — re-finalizing", sid, cid)
                cmeta["status"] = "uploading"
                cur_status = "uploading"

            allowed, retry_after = self._rate.allow(
                f"finalize:{sid}",
                limit=self.limits.finalizes_per_session_per_hour,
                window_sec=3600.0,
            )
            if not allowed:
                raise BuddyError(429, "Finalize rate limit exceeded for this session", extra={"retryAfterSec": int(math.ceil(retry_after))})

            chunks_map = cmeta.get("chunks") if isinstance(cmeta.get("chunks"), dict) else {}
            if not chunks_map:
                raise BuddyError(400, "No chunks uploaded for this clip")

            uploaded_indices = sorted(int(k) for k in chunks_map.keys())
            expected_n = total_chunks_req if total_chunks_req is not None else (uploaded_indices[-1] + 1)
            missing = [i for i in range(expected_n) if str(i) not in chunks_map]
            extra = [i for i in uploaded_indices if i >= expected_n]
            if truncate and total_chunks_req is None:
                raise BuddyError(400, "truncate requires totalChunks")
            if missing or (extra and not truncate):
                raise BuddyError(
                    400,
                    "Uploaded chunks are not contiguous",
                    extra={"missingChunks": missing[:64], "unexpectedChunks": extra[:64], "expectedChunks": expected_n},
                )
            # `truncate`: reload / lost-chunk recovery keeps the intact head and drops chunks stranded past a gap
            stranded_chunks = list(extra) if truncate else []

            # Merge any finalize-time metadata overrides
            for k in ("mime", "exId", "exName", "exType", "equipment", "loggedReps", "loggedWeightLb", "poseBackend", "autoTrim"):
                if k in lift_fields:
                    cmeta[k] = lift_fields[k]
            cmeta["status"] = "finalizing"
            self._finalizing_inflight.add((sid, cid))
            self._save_session_raw(sid, doc)
            chunk_count = expected_n
            mime_hint = str(cmeta.get("mime") or "").lower()
            clip_meta_copy = dict(cmeta)

        # Concatenate chunks and transcode outside `_meta_lock` so other requests don't stall
        work_rel = f"sessions/{sid}/{cid}/_work"
        work_dir = self.store.resolve_local_path(work_rel)
        raw_ext = ".mp4" if ("mp4" in mime_hint or "quicktime" in mime_hint) else ".webm"
        raw_concat = work_dir / f"concat{raw_ext}"
        out_mp4 = work_dir / "final.mp4"
        video_key = f"sessions/{sid}/{cid}/clip.mp4"

        try:
            work_dir.mkdir(parents=True, exist_ok=True)
            total_written = 0
            with raw_concat.open("wb") as out_fh:
                for idx in range(chunk_count):
                    c_path = self.store.resolve_local_path(self._chunk_key(sid, cid, idx))
                    if not c_path.is_file():
                        raise BuddyError(400, f"Missing chunk file on disk: {idx}", extra={"missingChunks": [idx]})
                    with c_path.open("rb") as in_fh:
                        while True:
                            buf = in_fh.read(1024 * 1024)
                            if not buf:
                                break
                            total_written += len(buf)
                            if total_written > self.limits.max_clip_bytes:
                                raise BuddyError(413, f"Clip exceeds maxClipBytes ({self.limits.max_clip_bytes})")
                            out_fh.write(buf)

            tc = transcode_to_h264_faststart(
                raw_concat,
                out_mp4,
                ffmpeg_bin=self.ffmpeg_bin,
                nvenc_sem=self.nvenc_sem,
                force_cpu=self.force_cpu_transcode,
            )

            # Check if clip was deleted while transcoding
            with self._meta_lock:
                doc_check = self._load_session_raw(sid)
                if not doc_check or cid not in (doc_check.get("clips") or {}):
                    raise BuddyError(404, "Buddy clip was deleted during finalize")

            self.store.save_file(video_key, out_mp4, content_type="video/mp4")
        except BuddyError:
            with self._meta_lock:
                doc_err = self._load_session_raw(sid)
                if doc_err and cid in (doc_err.get("clips") or {}):
                    doc_err["clips"][cid]["status"] = "uploading"
                    self._save_session_raw(sid, doc_err)
            raise
        except Exception as exc:
            self.log.warning("Buddy finalize failed for %s/%s: %s", sid, cid, exc)
            with self._meta_lock:
                doc_err = self._load_session_raw(sid)
                if doc_err and cid in (doc_err.get("clips") or {}):
                    doc_err["clips"][cid]["status"] = "error"
                    doc_err["clips"][cid]["error"] = str(exc)
                    self._save_session_raw(sid, doc_err)
            raise BuddyError(422, str(exc)) from exc
        finally:
            with self._meta_lock:
                self._finalizing_inflight.discard((sid, cid))
            try:
                if work_dir.exists():
                    shutil.rmtree(work_dir, ignore_errors=True)
            except OSError:
                pass

        # Clean up temporary chunk files now that clip.mp4 is durably saved
        for idx in list(range(chunk_count)) + stranded_chunks:
            try:
                self.store.delete_file(self._chunk_key(sid, cid, idx))
            except Exception:
                pass

        now = _now_ms()
        with self._meta_lock:
            doc = self.authenticate(sid, token)
            cmeta = (doc.get("clips") or {}).get(cid)
            if not isinstance(cmeta, dict):
                try:
                    self.store.delete_file(video_key)
                except Exception:
                    pass
                raise BuddyError(404, "Buddy clip not found")
            cmeta["status"] = "queued"
            cmeta["chunks"] = {}
            cmeta["finalizedAtMs"] = now
            cmeta["transcodeCodec"] = tc["codec"]
            cmeta["transcodeMs"] = tc["elapsedMs"]
            cmeta["finalBytes"] = tc["bytes"]
            self._save_session_raw(sid, doc)
            clip_meta_copy = dict(cmeta)

        job_view = self._enqueue_job(sid, cid, clip_meta_copy)
        return {
            "ok": True,
            "sessionId": sid,
            "clipId": cid,
            "alreadyFinalized": False,
            "storageKey": video_key,
            "videoUrl": self.store.get_url(video_key),
            "transcodeCodec": tc["codec"],
            "transcodeMs": tc["elapsedMs"],
            "job": job_view,
        }, 202

    def get_job(self, session_id: str, token: str | None, clip_id: str) -> dict[str, Any]:
        doc = self.authenticate(session_id, token)
        sid = doc["sessionId"]
        cid = self._validate_clip_id(clip_id)
        clips = doc.get("clips") if isinstance(doc.get("clips"), dict) else {}
        cmeta = clips.get(cid)
        if not isinstance(cmeta, dict):
            raise BuddyError(404, "Buddy clip not found")
        job_view = self._build_job_view(sid, cid, cmeta, include_result=True)
        if job_view is None:
            raise BuddyError(409, f"Clip has not been finalized yet (status={cmeta.get('status')})")
        return {"ok": True, **job_view}

    def delete_clip(self, session_id: str, token: str | None, clip_id: str) -> dict[str, Any]:
        doc = self.authenticate(session_id, token)
        sid = doc["sessionId"]
        cid = self._validate_clip_id(clip_id)

        with self._queue_cond:
            self._cancelled.add((sid, cid))
            self._jobs.pop((sid, cid), None)

        with self._meta_lock:
            doc = self.authenticate(sid, token)
            clips = doc.get("clips") if isinstance(doc.get("clips"), dict) else {}
            cmeta = clips.pop(cid, None)
            if cmeta is None:
                raise BuddyError(404, "Buddy clip not found")
            self._save_session_raw(sid, doc)

        deleted: dict[str, bool] = {"clip.mp4": False, "clip.json": False, "analytics.json": False, "load.json": False}
        for attempt in range(4):
            try:
                cur = self.engine.delete_clip_artifacts(sid, cid)
                for k_art, val in cur.items():
                    deleted[k_art] = deleted.get(k_art, False) or bool(val)
                break
            except PermissionError:
                # On Windows NTFS, OpenCV/FFmpeg in `_run_single_job` may briefly hold `clip.mp4`;
                # `_run_single_job`'s `finally:` checks `self._cancelled` and cleans up as soon as the handle closes.
                if attempt < 3:
                    time.sleep(0.06)
        try:
            self.store.delete_file(self._job_key(sid, cid))
        except Exception:
            pass

        # Clean up any leftover chunk files and work dirs strictly inside sessions/<sid>/<cid>
        chunks_removed = 0
        try:
            chunks_dir = self.store.resolve_local_path(f"sessions/{sid}/{cid}/_chunks")
            if chunks_dir.is_dir():
                for f in list(chunks_dir.iterdir()):
                    if f.is_file():
                        rel = f.relative_to(self.store.root_dir).as_posix()
                        if self.store.delete_file(rel):
                            chunks_removed += 1
        except Exception:
            pass
        try:
            work_dir = self.store.resolve_local_path(f"sessions/{sid}/{cid}/_work")
            if work_dir.is_dir():
                shutil.rmtree(work_dir, ignore_errors=True)
        except Exception:
            pass
        try:
            clip_dir = self.store.resolve_local_path(f"sessions/{sid}/{cid}")
            if clip_dir.is_dir():
                clip_dir.rmdir()
        except OSError:
            pass

        return {
            "ok": True,
            "sessionId": sid,
            "clipId": cid,
            "deleted": {**deleted, "chunks": chunks_removed},
        }

    def resolve_authorized_file(
        self,
        relpath: str,
        token: str | None,
    ) -> tuple[Path, str]:
        """Authorize a Buddy artifact path `sessions/buddy-<sid>/<cid>/<artifact>` strictly."""
        try:
            norm = normalize_storage_key(relpath)
        except ValueError as exc:
            raise BuddyError(403, str(exc)) from exc
        parts = norm.split("/")
        if len(parts) != 4 or parts[0] != "sessions":
            raise BuddyError(403, "Invalid buddy file path")
        _sess_dir, sid, cid, fname = parts
        if not BUDDY_SESSION_ID_RE.match(sid) or not BUDDY_CLIP_ID_RE.match(cid):
            raise BuddyError(403, "Invalid buddy file path")
        if fname not in ALLOWED_BUDDY_ARTIFACTS:
            raise BuddyError(403, "Artifact not accessible")

        self.authenticate(sid, token)
        target = self.store.resolve_local_path(norm)
        if not target.is_file():
            raise BuddyError(404, "Artifact not found")
        return target, norm

    # ------------------------------------------------------------------
    # 1-Worker FIFO Queue + Live-DVR Yield Guard
    # ------------------------------------------------------------------

    def _should_defer_for_live(self) -> bool:
        try:
            if self._is_live_cut_active_fn():
                return True
        except Exception:
            pass
        if self.defer_whole_workout:
            try:
                if self._is_workout_active_fn():
                    return True
            except Exception:
                pass
        return False

    def _enqueue_job(self, sid: str, cid: str, cmeta: dict[str, Any]) -> dict[str, Any]:
        self._ensure_worker_started()
        now = _now_ms()
        key = (sid, cid)
        deferred = self._should_defer_for_live()
        job = {
            "sessionId": sid,
            "clipId": cid,
            "state": "queued",
            "deferredForWorkout": bool(deferred),
            "pct": 0,
            "createdAtMs": int(cmeta.get("finalizedAtMs") or now),
            "startedAtMs": None,
            "finishedAtMs": None,
            "transcodeCodec": cmeta.get("transcodeCodec"),
            "transcodeMs": cmeta.get("transcodeMs"),
            "analyzeMs": None,
            "error": None,
            "result": None,
            "_meta": {
                "exId": str(cmeta.get("exId") or ""),
                "exName": str(cmeta.get("exName") or ""),
                "exType": str(cmeta.get("exType") or ""),
                "equipment": str(cmeta.get("equipment") or "other"),
                "loggedReps": cmeta.get("loggedReps"),
                "loggedWeightLb": cmeta.get("loggedWeightLb"),
                "poseBackend": str(cmeta.get("poseBackend") or self.default_pose_backend),
                "autoTrim": bool(cmeta.get("autoTrim", True)),
            },
        }
        with self._queue_cond:
            self._cancelled.discard(key)
            self._jobs[key] = job
            if key not in self._queued_set:
                self._queue.append(key)
                self._queued_set.add(key)
            q_pos = self._queue_position_locked(key)
            self._save_job_disk(sid, cid, job)
            self._queue_cond.notify_all()
        return self._format_job_public(job, queue_position=q_pos, include_result=False)

    def _queue_position_locked(self, key: tuple[str, str]) -> int | None:
        try:
            return list(self._queue).index(key) + 1
        except ValueError:
            return None

    def _format_job_public(
        self,
        job: dict[str, Any],
        *,
        queue_position: int | None = None,
        include_result: bool = True,
    ) -> dict[str, Any]:
        out: dict[str, Any] = {
            "sessionId": job["sessionId"],
            "clipId": job["clipId"],
            "state": job["state"],
            "deferredForWorkout": bool(job.get("deferredForWorkout")),
            "pct": int(job.get("pct") or 0),
            "createdAtMs": job.get("createdAtMs"),
            "startedAtMs": job.get("startedAtMs"),
            "finishedAtMs": job.get("finishedAtMs"),
            "transcodeCodec": job.get("transcodeCodec"),
            "transcodeMs": job.get("transcodeMs"),
            "analyzeMs": job.get("analyzeMs"),
        }
        if queue_position is not None and job["state"] == "queued":
            out["queuePosition"] = queue_position
        if job.get("error"):
            out["error"] = str(job["error"])
        if include_result and job["state"] == "done" and job.get("result") is not None:
            out["result"] = job["result"]
        return out

    def _build_job_view(
        self,
        sid: str,
        cid: str,
        cmeta: dict[str, Any],
        *,
        include_result: bool,
    ) -> dict[str, Any] | None:
        key = (sid, cid)
        with self._queue_cond:
            mem_job = self._jobs.get(key)
            if mem_job is not None:
                q_pos = self._queue_position_locked(key) if mem_job["state"] == "queued" else None
                if include_result and mem_job["state"] == "done" and mem_job.get("result") is None:
                    mem_job["result"] = self._load_result_from_disk(sid, cid)
                return self._format_job_public(mem_job, queue_position=q_pos, include_result=include_result)

        # Fallback to disk snapshot (survives service_clips restarts)
        disk_job = self._load_job_disk(sid, cid)
        if disk_job is not None:
            res = self._load_result_from_disk(sid, cid) if (include_result and disk_job.get("state") == "done") else None
            disk_job["result"] = res
            return self._format_job_public(disk_job, include_result=include_result)

        st = str(cmeta.get("status") or "")
        if st in ("queued", "running", "done", "error"):
            res = self._load_result_from_disk(sid, cid) if (include_result and st == "done") else None
            return {
                "sessionId": sid,
                "clipId": cid,
                "state": st,
                "deferredForWorkout": False,
                "pct": 100 if st == "done" else 0,
                "createdAtMs": cmeta.get("finalizedAtMs") or cmeta.get("createdAtMs"),
                "transcodeCodec": cmeta.get("transcodeCodec"),
                "transcodeMs": cmeta.get("transcodeMs"),
                **({"error": str(cmeta["error"])} if cmeta.get("error") else {}),
                **({"result": res} if res is not None else {}),
            }
        return None

    def _worker_loop(self) -> None:
        while not self._stop_event.is_set():
            with self._queue_cond:
                while not self._queue and not self._stop_event.is_set():
                    self._queue_cond.wait(timeout=1.0)
                if self._stop_event.is_set():
                    return
                key = self._queue[0]
                if key in self._cancelled:
                    self._queue.popleft()
                    self._queued_set.discard(key)
                    continue
                job = self._jobs.get(key)
                if job is None:
                    self._queue.popleft()
                    self._queued_set.discard(key)
                    continue

                meta = job.get("_meta") or {}
                is_hold = ca.is_hold_exercise(
                    str(meta.get("exId") or ""),
                    str(meta.get("exName") or ""),
                    str(meta.get("exType") or ""),
                )

                if not is_hold and self._should_defer_for_live():
                    if not job.get("deferredForWorkout"):
                        job["deferredForWorkout"] = True
                        try:
                            self._save_job_disk(key[0], key[1], job)
                        except Exception:
                            pass
                    self._queue_cond.wait(timeout=self.defer_poll_sec)
                    continue

                self._queue.popleft()
                self._queued_set.discard(key)
                job["state"] = "running"
                job["deferredForWorkout"] = False
                job["pct"] = 15
                job["startedAtMs"] = _now_ms()
                try:
                    self._save_job_disk(key[0], key[1], job)
                except Exception:
                    pass

            self._run_single_job(key[0], key[1], job)

    def _run_single_job(self, sid: str, cid: str, job: dict[str, Any]) -> None:
        key = (sid, cid)
        t0 = time.monotonic()
        meta = job.get("_meta") or {}
        video_key = f"sessions/{sid}/{cid}/clip.mp4"
        try:
            with self._meta_lock:
                doc = self._load_session_raw(sid)
                if doc and cid in (doc.get("clips") or {}):
                    doc["clips"][cid]["status"] = "running"
                    self._save_session_raw(sid, doc)

            mp4_path = self.store.resolve_local_path(video_key)
            if not mp4_path.is_file():
                raise FileNotFoundError("Finalized clip.mp4 not found")

            with self._queue_cond:
                if key in self._cancelled:
                    return

            # Start Gemini 5-frame exercise identification concurrently with GPU pose analysis on untagged clips
            # so stop->Ready latency stays bounded (<= ~18-20 s). If the full-clip strip misses a lift tucked inside
            # a long setup/walkout, we fall back to a targeted [unrackSec .. rerackSec] strip after pose finishes.
            pre_tagged_name = str(meta.get("exName") or "").strip()
            need_identify = self.enable_auto_identify and not pre_tagged_name
            id_thread: threading.Thread | None = None
            id_box: dict[str, Any] = {}
            if need_identify:
                try:
                    pre_geom = re_mod._probe_video_geometry(mp4_path)
                    pre_dur = float(pre_geom.get("durationSec") or 0.0)
                    pre_strip = li.build_clip_5frame_strip_jpeg(mp4_path)
                except Exception as exc:
                    self.log.debug("Buddy pre-strip build skipped for %s/%s: %s", sid, cid, exc)
                    pre_dur = 0.0
                    pre_strip = None
                if pre_strip:
                    def _run_pre_identify(strip_bytes: bytes = pre_strip, dur_val: float = pre_dur) -> None:
                        try:
                            id_box["res"] = self._identify_fn(
                                strip_bytes,
                                usage_root=self.usage_root,
                                duration_sec=dur_val,
                                timeout_sec=self.identify_timeout_sec,
                                caller="buddy_strip",
                            )
                        except Exception as exc:
                            id_box["res"] = {"ok": False, "error": str(exc)[:200]}

                    id_thread = threading.Thread(target=_run_pre_identify, name=f"buddy-id-{cid[:10]}", daemon=True)
                    id_thread.start()

            pose_artifacts: dict[str, Any] = {}
            res = self.engine.analyze_clip(
                mp4_path,
                clip_id=cid,
                session_id=sid,
                source_kind="phone_stream",
                camera="",
                ex_id=str(meta.get("exId") or ""),
                ex_name=pre_tagged_name,
                ex_type=str(meta.get("exType") or ""),
                equipment=str(meta.get("equipment") or "other"),
                logged_reps=meta.get("loggedReps"),
                logged_weight_lb=meta.get("loggedWeightLb"),
                zero_roi=True,
                pose_backend=str(meta.get("poseBackend") or self.default_pose_backend),
                include_bar_path=True,
                include_load_seam=True,
                persist=True,
                copy_video_to_store=False,
                storage_key=video_key,
                media_url=self.store.get_url(video_key),
                out_artifacts=pose_artifacts,
            )

            # Guard against clip deletion while analysis was running
            with self._queue_cond:
                was_cancelled = key in self._cancelled
            if was_cancelled:
                try:
                    self.engine.delete_clip_artifacts(sid, cid)
                    self.store.delete_file(self._job_key(sid, cid))
                except Exception:
                    pass
                return

            clip_doc = res["clip"]
            analytics_doc = res["analytics"]
            load_doc = res.get("load")
            sidecars_dirty = False

            if id_thread is not None:
                id_thread.join(timeout=max(0.5, self.identify_timeout_sec + 1.0))
            id_res: dict[str, Any] | None = id_box.get("res")

            # Targeted [unrackSec .. rerackSec] strip fallback if full-clip strip missed a lift inside long dead space
            tagged_after = pre_tagged_name or str((clip_doc.get("lift") or {}).get("exName") or "").strip()
            win_doc = clip_doc.get("window") or {}
            ur_s = win_doc.get("unrackSec")
            rr_s = win_doc.get("rerackSec")
            orig_dur = float((clip_doc.get("media") or {}).get("durationSec") or 0.0)
            id_has_name = bool(isinstance(id_res, dict) and id_res.get("ok") and str(id_res.get("exName") or "").strip())
            id_skipped_budget = bool(isinstance(id_res, dict) and (id_res.get("skipped") in ("daily_cap", "no_key") or id_res.get("quotaPaused")))
            if (
                self.enable_auto_identify
                and not tagged_after
                and not id_has_name
                and not id_skipped_budget
                and ur_s is not None
                and rr_s is not None
                and orig_dur > 0.0
                and (float(rr_s) - float(ur_s)) >= 0.8
                and (id_res is None or (float(rr_s) - float(ur_s)) < orig_dur * 0.70)
            ):
                try:
                    win_strip = li.build_clip_5frame_strip_jpeg(mp4_path, start_sec=float(ur_s), end_sec=float(rr_s))
                    if win_strip:
                        id_res = self._identify_fn(
                            win_strip,
                            usage_root=self.usage_root,
                            duration_sec=orig_dur,
                            timeout_sec=self.identify_timeout_sec,
                            caller="buddy_strip",
                        )
                except Exception as exc:
                    self.log.debug("Buddy targeted strip identify skipped for %s/%s: %s", sid, cid, exc)

            reclassified_hold = False
            if isinstance(id_res, dict) and id_res.get("ok") and not tagged_after:
                id_name = str(id_res.get("exName") or "").strip()
                id_slug = str(id_res.get("exId") or "").strip()
                id_eq = str(id_res.get("equipment") or "other").strip()
                id_hold = bool(id_res.get("isHold"))
                if id_name:
                    lift_sec = clip_doc.setdefault("lift", {})
                    lift_sec["exName"] = id_name
                    if id_slug and str(lift_sec.get("exId") or "").strip() in ("", "clip"):
                        lift_sec["exId"] = id_slug
                        analytics_doc["exId"] = id_slug
                    if str(lift_sec.get("equipment") or "other") == "other" and id_eq in re_mod.VALID_EQUIPMENT:
                        lift_sec["equipment"] = id_eq
                        if isinstance(load_doc, dict) and str(load_doc.get("equipment") or "other") == "other":
                            load_doc["equipment"] = id_eq
                    sidecars_dirty = True

                det_reps_now = int(analytics_doc.get("detectedReps") or 0)
                det_meth_now = str(analytics_doc.get("method") or "")
                if id_hold and (det_reps_now == 0 or det_meth_now in ("", "none", "pose_v2:single_fallback")):
                    reclassified_hold = True
                    clip_doc.setdefault("detection", {})["isHold"] = True
                    clip_doc["detection"]["repCount"] = 0.0
                    clip_doc["detection"]["lowRepVerified"] = False
                    analytics_doc["mode"] = "hold"
                    analytics_doc["detectedReps"] = 0
                    analytics_doc["reps"] = []
                    analytics_doc["workDurSec"] = round(orig_dur, 2)
                    analytics_doc.pop("barPath", None)
                    sidecars_dirty = True
                elif id_name and analytics_doc.get("mode") != "hold":
                    # Fast (<5 ms CPU) Pose-v3.1 recount using the Gemini-identified exercise's biomechanical channels
                    # & stationary-posture anchor — zero extra GPU pass!
                    v3_tracks = pose_artifacts.get("pose_v3_tracks")
                    eff_ex_id = str((clip_doc.get("lift") or {}).get("exId") or "")
                    if v3_tracks is not None:
                        try:
                            from . import rep_counter as rc_mod  # type: ignore
                        except ImportError:
                            import rep_counter as rc_mod  # type: ignore
                        try:
                            tracks_t, times_t, fw_t, fh_t = v3_tracks
                            recount_art: dict[str, Any] = {}
                            rec_reps, rec_meth, rec_conf = rc_mod.count_pose_v3_from_tracks(
                                tracks_t,
                                times_t,
                                fw_t,
                                fh_t,
                                ex_id=eff_ex_id,
                                ex_name=id_name,
                                camera="",
                                logged_reps=meta.get("loggedReps"),
                                is_unilat=ca.is_unilateral_exercise(eff_ex_id, id_name),
                                clip_dur=orig_dur,
                                zero_roi=True,
                                out_artifacts=recount_art,
                            )
                            if rec_reps:
                                if recount_art.get("pose_frames"):
                                    pose_artifacts["pose_frames"] = recount_art["pose_frames"]
                                raw_rec = ca.summarize_reps_payload(
                                    rec_reps,
                                    clip_path=mp4_path,
                                    clip_dur_sec=orig_dur,
                                    ex_id=eff_ex_id,
                                    ex_name=id_name,
                                    camera="",
                                    method=rec_meth,
                                    confidence=rec_conf,
                                    logged_reps=meta.get("loggedReps"),
                                )
                                analytics_doc = re_mod.build_analytics_sidecar(
                                    raw_rec,
                                    clip_id=cid,
                                    pose_backend=str(analytics_doc.get("poseBackend") or meta.get("poseBackend") or self.default_pose_backend),
                                    bar_path=analytics_doc.get("barPath"),
                                )
                                det_meth_now = rec_meth
                                det_sec = clip_doc.setdefault("detection", {})
                                det_sec["detector"] = rec_meth
                                det_sec["confidence"] = round(max(0.0, min(1.0, float(rec_conf))), 3)
                                det_sec["repCount"] = float(len(rec_reps))
                                det_sec["lowRepVerified"] = (1 <= len(rec_reps) <= 2)
                                det_sec["isUnilateral"] = bool(analytics_doc.get("unilateral"))
                                win_s = clip_doc.setdefault("window", {})
                                if analytics_doc.get("firstRepStartSec") is not None:
                                    win_s["unrackSec"] = round(float(analytics_doc["firstRepStartSec"]), 2)
                                if analytics_doc.get("lastRepEndSec") is not None:
                                    win_s["rerackSec"] = round(float(analytics_doc["lastRepEndSec"]), 2)
                                sidecars_dirty = True
                        except Exception as exc:
                            self.log.debug("PhoneClip Pose-v3.1 recount skipped for %s/%s: %s", sid, cid, exc)

                    if pose_artifacts.get("pose_frames"):
                        pf = pose_artifacts["pose_frames"]
                        pref_ch = re_mod.select_pose_bar_path_channel(
                            pf,
                            ex_id=eff_ex_id,
                            ex_name=id_name,
                            equipment=str((clip_doc.get("lift") or {}).get("equipment") or "other"),
                            detected_method=det_meth_now,
                        )
                        cur_bp = analytics_doc.get("barPath")
                        cur_src = str(cur_bp[0].get("source") or "") if (isinstance(cur_bp, list) and cur_bp) else ""
                        if cur_src != pref_ch or sidecars_dirty:
                            alt_ch = "wrist" if pref_ch == "hip" else "hip"
                            new_bp = re_mod.extract_bar_path_from_pose(pf, channel=pref_ch) or re_mod.extract_bar_path_from_pose(pf, channel=alt_ch)
                            if new_bp:
                                analytics_doc["barPath"] = new_bp
                                sidecars_dirty = True

            # Optional Auto-Trim: trim dead lead-in / walkout when confident rep bounds save >= 1.5 s
            auto_trim_enabled = bool(meta.get("autoTrim", True))
            trim_win = compute_auto_trim_window(clip_doc, analytics_doc) if (auto_trim_enabled and not reclassified_hold) else None
            if trim_win is not None:
                t_start, t_end = trim_win
                trim_tmp = mp4_path.with_name(f".trim_{secrets.token_hex(4)}.mp4")
                try:
                    trim_info = trim_mp4_clean(
                        mp4_path,
                        trim_tmp,
                        start_sec=t_start,
                        duration_sec=max(0.5, t_end - t_start),
                        ffmpeg_bin=self.ffmpeg_bin,
                        nvenc_sem=self.nvenc_sem,
                        force_cpu=self.force_cpu_transcode,
                    )
                    # Check cancellation before replacing clip.mp4
                    with self._queue_cond:
                        was_cancelled = key in self._cancelled
                    if was_cancelled:
                        try:
                            trim_tmp.unlink(missing_ok=True)
                            self.engine.delete_clip_artifacts(sid, cid)
                            self.store.delete_file(self._job_key(sid, cid))
                        except Exception:
                            pass
                        return
                    self.store.save_file(video_key, trim_tmp, content_type="video/mp4")
                    clip_doc, analytics_doc = shift_sidecars_for_trim(
                        clip_doc,
                        analytics_doc,
                        trim_start_sec=t_start,
                        new_geom=trim_info,
                        mp4_path=mp4_path,
                    )
                    sidecars_dirty = True
                except Exception as exc:
                    self.log.warning("Buddy auto-trim skipped for %s/%s: %s", sid, cid, exc)
                finally:
                    try:
                        trim_tmp.unlink(missing_ok=True)
                    except OSError:
                        pass

            if sidecars_dirty:
                urls = self.engine.save_sidecars(
                    sid,
                    cid,
                    clip_doc=clip_doc,
                    analytics_doc=analytics_doc,
                    load_doc=load_doc,
                )
                res = {
                    "clip": clip_doc,
                    "analytics": analytics_doc,
                    "load": load_doc,
                    "urls": urls,
                }

            elapsed_ms = int(round((time.monotonic() - t0) * 1000))
            now = _now_ms()
            with self._queue_cond:
                job["state"] = "done"
                job["deferredForWorkout"] = False
                job["pct"] = 100
                job["finishedAtMs"] = now
                job["analyzeMs"] = elapsed_ms
                job["result"] = res
                job["error"] = None
                self._save_job_disk(sid, cid, job)

            with self._meta_lock:
                doc = self._load_session_raw(sid)
                if doc and cid in (doc.get("clips") or {}):
                    doc["clips"][cid]["status"] = "done"
                    doc["clips"][cid]["analyzeMs"] = elapsed_ms
                    self._save_session_raw(sid, doc)
        except Exception as exc:
            self.log.exception("Buddy RackEngine job failed for %s/%s", sid, cid)
            elapsed_ms = int(round((time.monotonic() - t0) * 1000))
            now = _now_ms()
            with self._queue_cond:
                if key in self._cancelled:
                    return
                job["state"] = "error"
                job["deferredForWorkout"] = False
                job["pct"] = 100
                job["finishedAtMs"] = now
                job["analyzeMs"] = elapsed_ms
                job["error"] = str(exc)
                try:
                    self._save_job_disk(sid, cid, job)
                except Exception:
                    pass
            with self._meta_lock:
                doc = self._load_session_raw(sid)
                if doc and cid in (doc.get("clips") or {}):
                    doc["clips"][cid]["status"] = "error"
                    doc["clips"][cid]["error"] = str(exc)
                    self._save_session_raw(sid, doc)
        finally:
            with self._queue_cond:
                was_cancelled_end = key in self._cancelled
            if was_cancelled_end:
                try:
                    self.engine.delete_clip_artifacts(sid, cid)
                except Exception:
                    pass
                try:
                    self.store.delete_file(self._job_key(sid, cid))
                except Exception:
                    pass
                try:
                    clip_dir = self.store.resolve_local_path(f"sessions/{sid}/{cid}")
                    if clip_dir.is_dir():
                        clip_dir.rmdir()
                except OSError:
                    pass
