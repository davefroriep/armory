"""Armory Cam — OptiPlex LAN DVR, Live MJPEG Streamer, Motion-Burst Detector & Clip Server.

Listens on port 8766 (default) and serves the exact REST + HTTP 206 byte-range
contract consumed by Armory Fit (`src/lifts/gymCam.ts`), plus a real-time
web dashboard at `/` with interactive zoom/crop + rotate controls.

Configuration & media live in `ARMORY_CAM_ROOT` (default `S:\\ArmoryCam`),
outside the git workspace so RTSP credentials are never committed.
"""

from __future__ import annotations

import base64
import bisect
from collections import OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor
import copy
import csv
import ctypes
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
import glob
import hashlib
import html
import io
import ipaddress
import json
import logging
import logging.handlers
import math
import os
from pathlib import Path
import queue
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from typing import Any, Callable, Sequence
import urllib.error
import urllib.parse
import urllib.request
import uuid
import wave
import webbrowser

import cv2
from flask import Flask, Response, jsonify, request, send_file
import numpy as np
from werkzeug.exceptions import HTTPException
from werkzeug.serving import make_server

try:
    from .room_voice import ATLAS_VOICE_CATALOG, RoomVoiceConfig, RoomVoiceService, format_wake_display, strip_wake_word, wake_phrase_slug
except ImportError:
    from room_voice import ATLAS_VOICE_CATALOG, RoomVoiceConfig, RoomVoiceService, format_wake_display, strip_wake_word, wake_phrase_slug

try:
    from .espnow_bridge import EspNowBridge
except ImportError:
    from espnow_bridge import EspNowBridge

try:
    from .dual_mic_dsp import analyze_stereo_clip, summarize_ab_clips
except ImportError:
    from dual_mic_dsp import analyze_stereo_clip, summarize_ab_clips

try:
    from .room_audio import RoomAudioRecorder
except ImportError:
    from room_audio import RoomAudioRecorder

try:
    from . import bar_tracker as bt
    from .bar_tracker import detect_station_sets_for_video
except ImportError:
    import bar_tracker as bt
    from bar_tracker import detect_station_sets_for_video

try:
    from . import lift_detector as ld
    from .lift_detector import detect_lift_bounds_in_video, detect_situp_pose_bounds, resolve_pose_model_path
except ImportError:
    import lift_detector as ld
    from lift_detector import detect_lift_bounds_in_video, detect_situp_pose_bounds, resolve_pose_model_path

try:
    from . import pose_calibration as pc
except ImportError:
    import pose_calibration as pc

try:
    from . import clip_analytics as ca
except ImportError:
    import clip_analytics as ca

try:
    from .house_audio import (
        HouseAudioConfig,
        HouseAudioManager,
        detect_denon_active_preset,
        encode_mono_pcm_to_wav,
        normalize_denon_preset_id,
        validate_sfx_filename,
        vol_abs_to_denon_mv,
    )
except ImportError:
    from house_audio import (
        HouseAudioConfig,
        HouseAudioManager,
        detect_denon_active_preset,
        encode_mono_pcm_to_wav,
        normalize_denon_preset_id,
        validate_sfx_filename,
        vol_abs_to_denon_mv,
    )

try:
    from .yt_music import YtMusicManager
except ImportError:
    from yt_music import YtMusicManager

try:
    from .clip_audit_ui import CLIP_AUDIT_HTML
except ImportError:
    from clip_audit_ui import CLIP_AUDIT_HTML

try:
    from .backfill_manager import enqueue_phone_attachments, register_backfill_routes
except ImportError:
    from backfill_manager import enqueue_phone_attachments, register_backfill_routes

try:
    from . import lift_linker as lift_linker_mod
except ImportError:
    import lift_linker as lift_linker_mod

try:
    from .legacy_audit_ui import register_legacy_routes
except ImportError:
    from legacy_audit_ui import register_legacy_routes

try:
    from .photo_vault_ui import register_photo_vault_routes
except ImportError:
    from photo_vault_ui import register_photo_vault_routes

try:
    from .denon_remote_ui import DENON_REMOTE_HTML
except ImportError:
    from denon_remote_ui import DENON_REMOTE_HTML

try:
    from .workout_remote_ui import WORKOUT_REMOTE_HTML
except ImportError:
    from workout_remote_ui import WORKOUT_REMOTE_HTML

try:
    from .armory_calendar import ARMORY_CALENDAR_HTML, ArmoryCalendarStore
except ImportError:
    from armory_calendar import ARMORY_CALENDAR_HTML, ArmoryCalendarStore

try:
    from . import show_architect as _show_architect
except ImportError:
    import show_architect as _show_architect  # type: ignore[no-redef]

try:
    from .show_studio_ui import (
        SHOW_STUDIO_CSS,
        SHOW_STUDIO_EDITOR_HTML,
        SHOW_STUDIO_JS,
        SHOW_STUDIO_ROUTING_HTML,
        SHOW_STUDIO_SCREENS_HTML,
        SHOW_STUDIO_TIMELINE_HTML,
        SHOW_STUDIO_TOP_HTML,
    )
except ImportError:
    from show_studio_ui import (  # type: ignore[no-redef]
        SHOW_STUDIO_CSS,
        SHOW_STUDIO_EDITOR_HTML,
        SHOW_STUDIO_JS,
        SHOW_STUDIO_ROUTING_HTML,
        SHOW_STUDIO_SCREENS_HTML,
        SHOW_STUDIO_TIMELINE_HTML,
        SHOW_STUDIO_TOP_HTML,
    )

try:
    from .display_control import GymDisplayController, GymDisplaysConfig, parse_display_voice_command
except ImportError:
    from display_control import GymDisplayController, GymDisplaysConfig, parse_display_voice_command

try:
    from .show_director import ShowDirector
except ImportError:
    from show_director import ShowDirector

try:
    from .thumb_store import ThumbStore, day_and_ts_from_stem
except ImportError:
    from thumb_store import ThumbStore, day_and_ts_from_stem

try:
    from .cardio_nodes import CardioNodesMonitor, SPIN_PAGE_HTML
except ImportError:
    from cardio_nodes import CardioNodesMonitor, SPIN_PAGE_HTML

try:
    from .share_pages import render_peek_reel_html, render_share_page_html
except ImportError:
    from share_pages import render_peek_reel_html, render_share_page_html

DEFAULT_PORT = 8766
DEFAULT_RETENTION_DAYS = 14
DEFAULT_PRE_ROLL_SEC = 120
DEFAULT_MOTION_THRESHOLD = 2.2
DEFAULT_BACKUP247_ROOT = Path(r"S:\ArmoryCam_Raw247")
DEFAULT_BACKUP247_CHUNK_SEC = 300
DEFAULT_BACKUP247_MAX_RAW_GB = 160.0
DEFAULT_TAPES_MAX_GB = 100.0
DEFAULT_AUDIO_TAPES_MAX_GB = 12.0
DEFAULT_THUMBS_MAX_GB = 2.5
SHARE_RETENTION_DAYS = 7
SHARE_MAX_ACTIVE = 24
SHARE_PORTRAIT_W = 900
SHARE_PORTRAIT_H = 1124
SHARE_PEEK_W = 900
SHARE_PEEK_H = 1124
SHARE_PUBLIC_BASE_URL = (
    os.environ.get("ARMORY_SHARE_PUBLIC_BASE_URL")
    or "https://optiplex.tail985e99.ts.net:8443/shares"
).rstrip("/")
DEFAULT_ADB_PORT = 5555
DEFAULT_IDLE_SLEEP_SEC = 600
ORPHAN_RECORDING_TIMEOUT_SEC = 1800.0
ORPHAN_PAUSED_TIMEOUT_SEC = 14400.0
CLICKER_CONNECT_TIMEOUT_SEC = 600
DEFAULT_SCRUB_THUMB_W = 280
DEFAULT_SCRUB_THUMB_Q = 58
THUMB_RAW_MAX_W = 720
THUMB_RAW_QUALITY = 55
THUMB_RAW_KEY = "raw720"
THUMB_MOTION_ENERGY_MIN = 2.2
THUMB_STATIC_HEARTBEAT_SEC = 60.0
THUMB_VISUAL_DIFF_MIN = 3.5
MOTION_PRE_ROLL_SEC = 12
MOTION_POST_ROLL_SEC = 18
MOTION_RESCAN_VERSION = 2
MAX_STREAM_CONCURRENT = 4
TAPE_GAP_MS = 15_000
MIN_CROP_SPAN = 0.15
MIN_EXCL_SPAN = 0.04
MAX_EXCLUSIONS = 6
Quad = tuple[tuple[float, float], tuple[float, float], tuple[float, float], tuple[float, float]]
RING_KEEP_MIN_SEC = 300
PREVIEW_KEEP_SEC = 24 * 3600
PREVIEW_MAX_FILES = 120
BUMP_CHECK_INTERVAL_SEC = 600.0
BUMP_PX_THRESHOLD = 20.0
BUMP_DEG_THRESHOLD = 1.8
BUMP_NTFY_COOLDOWN_SEC = 6 * 3600.0
BUMP_REF_SIZE = (320, 180)
BUMP_LIVE_SIZE = (640, 360)
BUMP_OVERLAY_SIZE = (960, 540)
BUMP_ALIGNED_PX = 5.0
BUMP_ALIGNED_DEG = 0.4
BUMP_CLOSE_PX = 12.0
BUMP_CLOSE_DEG = 0.9
WYZE_V3_REF_W = 1920
WYZE_V3_REF_H = 1080
WYZE_V3_F_EQ = 965.0
PREVIEW_DRIVE_FILENAME = "Armory_Cam_Preview.jpg"
PREVIEW_DRIVE_INTERVAL_SEC = 1800.0
SEG_NAME_RE = re.compile(r"^seg_(\d{8})_(\d{6})\.ts$")
RAW_SEG_NAME_RE = re.compile(r"^raw_(\d{8})_(\d{6})\.ts$")

_WEB_DIR = Path(__file__).resolve().parent / "web"
_WEB_HTML_CACHE: dict[str, tuple[int, str]] = {}
_DASHBOARD_RENDER_CACHE: tuple[int, str] | None = None


def _load_web_html(filename: str) -> str:
    """Load an HTML template from ``server/armory_cam/web/`` with mtime caching for instant live-reload."""
    path = _WEB_DIR / filename
    mtime_ns = path.stat().st_mtime_ns
    cached = _WEB_HTML_CACHE.get(filename)
    if cached is not None and cached[0] == mtime_ns:
        return cached[1]
    text = path.read_text(encoding="utf-8")
    _WEB_HTML_CACHE[filename] = (mtime_ns, text)
    return text


def _render_dashboard_html() -> str:
    """Load ``web/dashboard.html`` (hot-reloaded on disk edit) and inject Show Studio fragments."""
    global _DASHBOARD_RENDER_CACHE
    path = _WEB_DIR / "dashboard.html"
    mtime_ns = path.stat().st_mtime_ns
    cached = _DASHBOARD_RENDER_CACHE
    if cached is not None and cached[0] == mtime_ns:
        return cached[1]
    rendered = (
        _load_web_html("dashboard.html")
        .replace("__SHOW_STUDIO_CSS__", SHOW_STUDIO_CSS)
        .replace("__SHOW_STUDIO_TOP_HTML__", SHOW_STUDIO_TOP_HTML)
        .replace("__SHOW_STUDIO_ROUTING_HTML__", SHOW_STUDIO_ROUTING_HTML)
        .replace("__SHOW_STUDIO_SCREENS_HTML__", SHOW_STUDIO_SCREENS_HTML)
        .replace("__SHOW_STUDIO_TIMELINE_HTML__", SHOW_STUDIO_TIMELINE_HTML)
        .replace("__SHOW_STUDIO_EDITOR_HTML__", SHOW_STUDIO_EDITOR_HTML)
        .replace("__SHOW_STUDIO_JS__", SHOW_STUDIO_JS)
    )
    _DASHBOARD_RENDER_CACHE = (mtime_ns, rendered)
    return rendered


FALLBACK_WALLBOARD_HTML = _load_web_html("fallback_wallboard.html")
STAGE_CLIENT_VER = "2026-12-24-fullcomp-v3"
WALLBOARD_STAGE_OVERLAY_SNIPPET = _load_web_html("wallboard_stage_overlay.html")
STAGE_PAGE_HTML = _load_web_html("stage.html")


def inject_wallboard_stage_overlay(html: str) -> str:
    """Inject muted SSE show-stage overlay into Wallboard HTML without modifying Android APK or src/."""
    if not isinstance(html, str) or 'id="armoryShowStage"' in html:
        return html
    snippet = _load_web_html("wallboard_stage_overlay.html")
    idx = html.lower().rfind("</body>")
    if idx >= 0:
        return html[:idx] + snippet + html[idx:]
    return html + snippet


DEFAULT_DRIVE_BACKUP_BASE = Path(r"J:\My Drive\Backups\ArmoryFit Backup")
DRIVE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{20,64}$")
CALIBRATION_MILESTONES = (5, 15, 50)
DEFAULT_NTFY_TOPIC = "FroriepAntigravity"


def send_ntfy_alert(topic: str, title: str, message: str, tags: str = "movie_camera,bell") -> bool:
    """Send a push notification via ntfy.sh (best-effort, non-blocking failure)."""
    clean = topic.strip()
    if not clean:
        return False
    req = urllib.request.Request(
        f"https://ntfy.sh/{urllib.parse.quote(clean)}",
        data=message.encode("utf-8"),
        headers={"Title": title, "Tags": tags, "Priority": "default"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=6.0) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


def default_root_dir() -> Path:
    env = os.environ.get("ARMORY_CAM_ROOT", "").strip()
    if env:
        return Path(env)
    return Path(r"S:\ArmoryCam")


def default_drive_backup_dir() -> str:
    env = os.environ.get("ARMORY_CAM_DRIVE_DIR", "").strip()
    if env:
        return env
    if DEFAULT_DRIVE_BACKUP_BASE.exists():
        return str(DEFAULT_DRIVE_BACKUP_BASE / "Clips")
    return ""


def read_google_drive_file_id(path: Path) -> str | None:
    """Read Windows Google Drive for Desktop `user.drive.id` NTFS stream, returning Drive file ID or None."""
    if os.name != "nt":
        return None
    try:
        with open(f"{path}:user.drive.id", "r", encoding="utf-8") as fh:
            fid = fh.read().strip()
        if fid and DRIVE_ID_RE.match(fid) and not fid.lower().startswith(("local", "tmp")):
            return fid
    except OSError:
        pass
    return None


def google_drive_view_url(file_id: str | None) -> str | None:
    if not file_id:
        return None
    return f"https://drive.google.com/file/d/{file_id}/view"


def resolve_tool_bin(tool_name: str, env_key: str) -> str:
    """Resolve `ffmpeg` / `ffprobe` binary from env, local portable Tools, or PATH."""
    env_val = os.environ.get(env_key, "").strip()
    if env_val and Path(env_val).exists():
        return env_val
    exe = f"{tool_name}.exe" if os.name == "nt" else tool_name
    candidates = [
        Path(r"C:\Users\davef\Tools\ffmpeg\bin") / exe,
        Path(os.path.expanduser("~")) / "Tools" / "ffmpeg" / "bin" / exe,
    ]
    for c in candidates:
        if c.exists():
            return str(c)
    found = shutil.which(tool_name)
    return found or exe


_NVENC_PROBE_LOCK = threading.Lock()
_NVENC_PROBE_CACHE: dict[str, bool] = {}


def probe_ffmpeg_h264_nvenc(ffmpeg_bin: str) -> bool:
    """Return True if `ffmpeg_bin` can encode `h264_nvenc` on the host GPU (cached per binary)."""
    key = str(ffmpeg_bin or "").strip() or "ffmpeg"
    with _NVENC_PROBE_LOCK:
        cached = _NVENC_PROBE_CACHE.get(key)
    if cached is not None:
        return cached
    ok = False
    try:
        res = subprocess.run(
            [
                key,
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc=duration=0.2:size=320x240:rate=25",
                "-c:v",
                "h264_nvenc",
                "-f",
                "null",
                "-",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            **_subprocess_no_window_kwargs(),
        )
        ok = res.returncode == 0
    except Exception:
        ok = False
    with _NVENC_PROBE_LOCK:
        _NVENC_PROBE_CACHE[key] = ok
    return ok


def build_h264_video_enc_args(
    ffmpeg_bin: str,
    *,
    quality: str = "best",
    max_threads: int = 0,
    force_cpu: bool = False,
) -> tuple[list[str], bool]:
    """Build hardware `h264_nvenc` args when supported, or clean `libx264` CPU fallback args."""
    mode = str(quality or "best").strip().lower()
    use_nvenc = (not force_cpu) and probe_ffmpeg_h264_nvenc(ffmpeg_bin)
    if use_nvenc:
        if mode == "share":
            return [
                "-c:v", "h264_nvenc", "-preset", "p7", "-rc", "vbr", "-cq", "17",
                "-b:v", "0", "-maxrate", "10000k", "-bufsize", "20000k", "-pix_fmt", "yuv420p",
            ], True
        if mode == "peek":
            return [
                "-c:v", "h264_nvenc", "-preset", "p7", "-rc", "vbr", "-cq", "17",
                "-b:v", "0", "-maxrate", "10000k", "-bufsize", "20000k", "-g", "24", "-bf", "0", "-pix_fmt", "yuv420p",
            ], True
        if mode == "live":
            return [
                "-c:v", "h264_nvenc", "-preset", "p3", "-tune", "ll", "-rc", "vbr", "-cq", "25",
                "-b:v", "0", "-g", "15", "-bf", "0", "-pix_fmt", "yuv420p",
            ], True
        if mode == "scan":
            return [
                "-c:v", "h264_nvenc", "-preset", "p3", "-rc", "vbr", "-cq", "28",
                "-b:v", "0", "-pix_fmt", "yuv420p",
            ], True
        if mode == "fast":
            return [
                "-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr", "-cq", "23",
                "-b:v", "0", "-g", "15", "-bf", "0", "-pix_fmt", "yuv420p",
            ], True
        if mode == "peekseg":
            # Near-lossless intermediate (temp/cache only) so the final peek-reel encode is the only visible generation.
            return [
                "-c:v", "h264_nvenc", "-preset", "p7", "-rc", "vbr", "-cq", "10",
                "-b:v", "0", "-g", "24", "-bf", "0", "-pix_fmt", "yuv420p",
            ], True
        return [
            "-c:v", "h264_nvenc", "-preset", "p7", "-rc", "vbr", "-cq", "15",
            "-b:v", "0", "-g", "15", "-bf", "0", "-pix_fmt", "yuv420p",
        ], True

    t_args = ["-threads", str(int(max_threads))] if max_threads > 0 else []
    if mode == "share":
        return [
            "-c:v", "libx264", "-preset", "medium", "-threads", str(int(max_threads) if max_threads > 0 else 4),
            "-crf", "18", "-maxrate", "10000k", "-bufsize", "20000k", "-pix_fmt", "yuv420p",
        ], False
    if mode == "peekseg":
        return [
            "-c:v", "libx264", "-preset", "medium", "-threads", str(int(max_threads) if max_threads > 0 else 4),
            "-crf", "12", "-g", "24", "-bf", "0", "-pix_fmt", "yuv420p",
        ], False
    if mode == "peek":
        return [
            "-c:v", "libx264", "-preset", "medium", "-threads", str(int(max_threads) if max_threads > 0 else 4),
            "-crf", "18", "-maxrate", "10000k", "-bufsize", "20000k", "-g", "24", "-bf", "0", "-pix_fmt", "yuv420p",
        ], False
    if mode == "live":
        return [
            "-c:v", "libx264", *t_args, "-preset", "ultrafast", "-tune", "zerolatency", "-g", "15",
            "-keyint_min", "15", "-sc_threshold", "0", "-bf", "0", "-crf", "25", "-pix_fmt", "yuv420p",
        ], False
    if mode == "scan":
        return [
            "-c:v", "libx264", *t_args, "-preset", "ultrafast", "-crf", "28", "-pix_fmt", "yuv420p",
        ], False
    crf = "25" if mode == "fast" else "18"
    return [
        "-c:v", "libx264", *t_args, "-preset", "superfast", "-g", "15",
        "-keyint_min", "15", "-sc_threshold", "0", "-bf", "0", "-crf", crf, "-pix_fmt", "yuv420p",
    ], False


def resolve_adb_bin() -> str | None:
    """Resolve `adb` binary from env, PATH, WinGet PlatformTools, or Android SDK."""
    env_val = os.environ.get("ARMORY_ADB", "").strip()
    if env_val and Path(env_val).exists():
        return env_val
    found = shutil.which("adb")
    if found:
        return found
    local_app = os.environ.get("LOCALAPPDATA", "")
    candidates: list[Path] = []
    if local_app:
        candidates.append(Path(local_app) / "Microsoft" / "WinGet" / "Links" / "adb.exe")
        winget_glob = glob.glob(
            str(Path(local_app) / "Microsoft" / "WinGet" / "Packages" / "Google.PlatformTools*" / "platform-tools" / "adb.exe")
        )
        candidates.extend(Path(p) for p in winget_glob)
        candidates.append(Path(local_app) / "Android" / "Sdk" / "platform-tools" / "adb.exe")
    candidates.append(Path(r"C:\Users\davef\Tools\platform-tools\adb.exe"))
    for c in candidates:
        if c.exists():
            return str(c)
    return None


def detect_lan_ip() -> str:
    """Best-effort LAN IPv4 lookup for building the static OptiPlex wallboard URL."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.168.1.1", 80))
            ip = sock.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except Exception:
        pass
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip and not ip.startswith("127."):
            return ip
    except Exception:
        pass
    return "192.168.1.152"


_TAILSCALE_V4_NET = ipaddress.ip_network("100.64.0.0/10")
_TAILSCALE_V6_NET = ipaddress.ip_network("fd7a:115c:a1e0::/48")


def _resolve_tailscale_bin() -> str | None:
    found = shutil.which("tailscale")
    if found:
        return found
    win_default = Path(r"C:\Program Files\Tailscale\tailscale.exe")
    return str(win_default) if win_default.is_file() else None


def _fetch_tailscale_status_json() -> dict[str, Any] | None:
    ts_bin = _resolve_tailscale_bin()
    if not ts_bin:
        return None
    try:
        res = subprocess.run(
            [ts_bin, "status", "--json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=2.5,
            **_subprocess_no_window_kwargs(),
        )
        if res.returncode != 0 or not res.stdout:
            return None
        parsed = json.loads(res.stdout)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def extract_wallboard_html_from_ts(ts_path: Path) -> str | None:
    """Extract literal `WALLBOARD_HTML` string from `src/wallboard/page.ts` if present."""
    if not ts_path.is_file():
        return None
    try:
        raw = ts_path.read_text(encoding="utf-8")
        marker = "export const WALLBOARD_HTML = `"
        start = raw.find(marker)
        if start < 0:
            return None
        start += len(marker)
        end = raw.rfind("`;")
        if end <= start:
            return None
        html_text = re.sub(r"\\([\\`$])", r"\1", raw[start:end])
        return html_text if "<!doctype html" in html_text[:200].lower() else None
    except Exception:
        return None


_WIN_PRIORITY_CLASSES: dict[str, int] = {
    "high": 0x00000080,
    "above_normal": 0x00008000,
    "normal": 0x00000020,
    "below_normal": 0x00004000,
    "idle": 0x00000040,
}


def _subprocess_no_window_kwargs() -> dict[str, Any]:
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
    return {}


def _subprocess_priority_kwargs(level: str = "normal") -> dict[str, Any]:
    if os.name == "nt":
        no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        prio = _WIN_PRIORITY_CLASSES.get(str(level or "").strip().lower(), 0x00000020)
        return {"creationflags": no_win | prio}
    return {}


def _set_current_process_priority(level: str) -> bool:
    if os.name != "nt":
        return False
    flag = _WIN_PRIORITY_CLASSES.get(str(level or "").strip().lower())
    if not flag:
        return False
    try:
        k32 = ctypes.windll.kernel32
        k32.GetCurrentProcess.restype = ctypes.c_void_p
        k32.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        k32.SetPriorityClass.restype = ctypes.c_int
        hproc = k32.GetCurrentProcess()
        return bool(k32.SetPriorityClass(hproc, flag))
    except Exception:
        return False


_WIN_JOB_LOCK = threading.Lock()
_WIN_JOB_HANDLE: int | None = None


def _ensure_windows_kill_on_close_job() -> int | None:
    """Create a process-wide Windows Job Object with KILL_ON_JOB_CLOSE so hard kills never orphan ffmpeg."""
    global _WIN_JOB_HANDLE
    if os.name != "nt":
        return None
    with _WIN_JOB_LOCK:
        if _WIN_JOB_HANDLE is not None:
            return _WIN_JOB_HANDLE or None
        try:
            k32 = ctypes.windll.kernel32
            k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
            k32.CreateJobObjectW.restype = ctypes.c_void_p
            k32.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
            k32.SetInformationJobObject.restype = ctypes.c_int
            k32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
            k32.AssignProcessToJobObject.restype = ctypes.c_int

            class _IO_COUNTERS(ctypes.Structure):
                _fields_ = [("r", ctypes.c_uint64 * 6)]

            class _BASIC(ctypes.Structure):
                _fields_ = [
                    ("PerProcessUserTimeLimit", ctypes.c_int64),
                    ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", ctypes.c_uint32),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", ctypes.c_uint32),
                    ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", ctypes.c_uint32),
                    ("SchedulingClass", ctypes.c_uint32),
                ]

            class _EXTENDED(ctypes.Structure):
                _fields_ = [
                    ("BasicLimitInformation", _BASIC),
                    ("IoInfo", _IO_COUNTERS),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t),
                ]

            hjob = k32.CreateJobObjectW(None, None)
            if not hjob:
                _WIN_JOB_HANDLE = 0
                return None
            info = _EXTENDED()
            info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            ok = k32.SetInformationJobObject(hjob, 9, ctypes.byref(info), ctypes.sizeof(info))
            if not ok:
                k32.CloseHandle(hjob)
                _WIN_JOB_HANDLE = 0
                return None
            _WIN_JOB_HANDLE = int(hjob)
            return _WIN_JOB_HANDLE
        except Exception:
            _WIN_JOB_HANDLE = 0
            return None


def _assign_child_to_job(proc: subprocess.Popen[Any]) -> None:
    if os.name != "nt" or proc is None:
        return
    hjob = _ensure_windows_kill_on_close_job()
    if not hjob:
        return
    handle = getattr(proc, "_handle", None)
    if not handle:
        return
    try:
        ctypes.windll.kernel32.AssignProcessToJobObject(ctypes.c_void_p(hjob), ctypes.c_void_p(int(handle)))
    except Exception:
        pass


def parse_segment_start_ms(file_name: str) -> int | None:
    """Parse local wall-clock epoch ms from FFmpeg `-strftime 1` name `seg_YYYYMMDD_HHMMSS.ts`."""
    m = SEG_NAME_RE.match(file_name)
    if not m:
        return None
    try:
        dt = datetime.strptime(f"{m.group(1)}_{m.group(2)}", "%Y%m%d_%H%M%S")
        return int(dt.timestamp() * 1000)
    except ValueError:
        return None


def parse_raw_segment_start_ms(file_name: str) -> int | None:
    """Parse local wall-clock epoch ms from 24/7 raw standby name `raw_YYYYMMDD_HHMMSS.ts`."""
    m = RAW_SEG_NAME_RE.match(file_name)
    if not m:
        return None
    try:
        dt = datetime.strptime(f"{m.group(1)}_{m.group(2)}", "%Y%m%d_%H%M%S")
        return int(dt.timestamp() * 1000)
    except ValueError:
        return None


def safe_slug(raw: str, fallback: str = "clip") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", raw.strip()).strip("._-")
    return cleaned[:48] or fallback


def normalize_crop(raw: Any) -> tuple[float, float, float, float]:
    """Clamp normalized `[x0, y0, x1, y1]` crop box to valid bounds with >= MIN_CROP_SPAN."""
    try:
        vals = [float(v) for v in raw]
        if len(vals) != 4 or any(not np.isfinite(v) for v in vals):
            return (0.0, 0.0, 1.0, 1.0)
        x0, y0, x1, y1 = vals
        if x1 < x0:
            x0, x1 = x1, x0
        if y1 < y0:
            y0, y1 = y1, y0
        x0 = max(0.0, min(1.0 - MIN_CROP_SPAN, x0))
        y0 = max(0.0, min(1.0 - MIN_CROP_SPAN, y0))
        x1 = max(x0 + MIN_CROP_SPAN, min(1.0, x1))
        y1 = max(y0 + MIN_CROP_SPAN, min(1.0, y1))
        return (round(x0, 4), round(y0, 4), round(x1, 4), round(y1, 4))
    except Exception:
        return (0.0, 0.0, 1.0, 1.0)


def _tri_area(a: tuple[float, float], b: tuple[float, float], c: tuple[float, float]) -> float:
    return 0.5 * abs((b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1]))


def normalize_excl_box(raw: Any) -> tuple[float, float, float, float] | None:
    """Clamp normalized `[x0, y0, x1, y1]` exclusion box with >= MIN_EXCL_SPAN, or None if invalid."""
    try:
        vals = [float(v) for v in raw]
        if len(vals) != 4 or any(not np.isfinite(v) for v in vals):
            return None
        x0, y0, x1, y1 = vals
        if x1 < x0:
            x0, x1 = x1, x0
        if y1 < y0:
            y0, y1 = y1, y0
        x0 = max(0.0, min(1.0 - MIN_EXCL_SPAN, x0))
        y0 = max(0.0, min(1.0 - MIN_EXCL_SPAN, y0))
        x1 = max(x0 + MIN_EXCL_SPAN, min(1.0, x1))
        y1 = max(y0 + MIN_EXCL_SPAN, min(1.0, y1))
        return (round(x0, 4), round(y0, 4), round(x1, 4), round(y1, 4))
    except Exception:
        return None


def normalize_excl_quad(raw: Any) -> Quad | None:
    """Normalize a 4-point quad `[[x,y], ...]` or legacy `[x0,y0,x1,y1]` rect to clamped 4-point Quad."""
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        return None
    if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in raw):
        box = normalize_excl_box(raw)
        if box is None:
            return None
        x0, y0, x1, y1 = box
        return ((x0, y0), (x1, y0), (x1, y1), (x0, y1))

    pts: list[tuple[float, float]] = []
    for item in raw:
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            return None
        px_raw, py_raw = item
        if (
            not isinstance(px_raw, (int, float))
            or isinstance(px_raw, bool)
            or not isinstance(py_raw, (int, float))
            or isinstance(py_raw, bool)
        ):
            return None
        px, py = float(px_raw), float(py_raw)
        if not np.isfinite(px) or not np.isfinite(py):
            return None
        pts.append((round(max(0.0, min(1.0, px)), 4), round(max(0.0, min(1.0, py)), 4)))

    p0, p1, p2, p3 = pts[0], pts[1], pts[2], pts[3]
    area = max(
        _tri_area(p0, p1, p2) + _tri_area(p0, p2, p3),
        _tri_area(p0, p1, p3) + _tri_area(p1, p2, p3),
    )
    if area < 1e-4:
        return None
    return (p0, p1, p2, p3)


def normalize_exclusions(raw: Any) -> list[Quad]:
    """Normalize up to MAX_EXCLUSIONS 4-point quad (or legacy rect) motion exclusion masks."""
    if not isinstance(raw, (list, tuple)):
        return []
    out: list[Quad] = []
    for item in raw:
        quad = normalize_excl_quad(item)
        if quad is not None:
            out.append(quad)
            if len(out) >= MAX_EXCLUSIONS:
                break
    return out


def normalize_rotate(raw: Any) -> int:
    try:
        v = int(raw) % 360
        return v if v in (0, 90, 180, 270) else 0
    except Exception:
        return 0


def normalize_tilt(raw: Any) -> float:
    try:
        v = float(raw)
    except Exception:
        return 0.0
    if not math.isfinite(v):
        return 0.0
    v = max(-45.0, min(45.0, round(v, 1)))
    return 0.0 if abs(v) < 0.05 else v


def tilted_frame_size(w: int, h: int, tilt: float) -> tuple[int, int]:
    t = normalize_tilt(tilt)
    if t == 0.0:
        return w, h
    rad = math.radians(t)
    ca, sa = abs(math.cos(rad)), abs(math.sin(rad))
    nw = max(2, int((w * ca + h * sa) // 2) * 2)
    nh = max(2, int((w * sa + h * ca) // 2) * 2)
    return nw, nh


_V360_REMAP_LOCK = threading.Lock()
_V360_REMAP_CACHE: OrderedDict[tuple[Any, ...], tuple[np.ndarray, np.ndarray]] = OrderedDict()


def _fisheye_pixel_to_ray(px: float, py: float, cx: float, cy: float, f_eq: float) -> np.ndarray:
    dx, dy = px - cx, py - cy
    r = math.hypot(dx, dy)
    if r < 1e-9:
        return np.array([0.0, 0.0, 1.0], dtype=np.float64)
    th = r / f_eq
    return np.array([math.sin(th) * (dx / r), math.sin(th) * (dy / r), math.cos(th)], dtype=np.float64)


def _fisheye_ray_to_pixel(ray: np.ndarray, cx: float, cy: float, f_eq: float) -> tuple[float, float]:
    rx, ry, rz = float(ray[0]), float(ray[1]), max(-1.0, min(1.0, float(ray[2])))
    th = math.acos(rz)
    rxy = math.hypot(rx, ry)
    if rxy < 1e-9:
        return cx - 0.5, cy - 0.5
    s = f_eq * th / rxy
    return cx - 0.5 + rx * s, cy - 0.5 + ry * s


def compute_v360_params(
    src_w: int,
    src_h: int,
    crop: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0),
    rotate: int = 0,
    tilt: float = 0.0,
) -> dict[str, Any]:
    """Compute Option 2 Virtual PTZ (`v360 fisheye -> flat`) parameters from normalized crop & tilt."""
    rot = normalize_rotate(rotate)
    rw, rh = (int(src_h), int(src_w)) if rot in (90, 270) else (int(src_w), int(src_h))
    rw = max(16, rw)
    rh = max(16, rh)
    ref_diag = math.hypot(WYZE_V3_REF_W, WYZE_V3_REF_H)
    f_eq = WYZE_V3_F_EQ * (math.hypot(rw, rh) / ref_diag)
    cx, cy = rw * 0.5, rh * 0.5
    ih_fov = 2.0 * math.degrees(cx / f_eq)
    iv_fov = 2.0 * math.degrees(cy / f_eq)

    tlt = normalize_tilt(tilt)
    M, fw, fh = view_transform_matrix(rw, rh, rotate=0, tilt=tlt)
    M_inv = np.linalg.inv(M)
    x0, y0, x1, y1 = normalize_crop(crop)

    def _to_raw(fx: float, fy: float) -> tuple[float, float]:
        pt = M_inv @ np.array([fx, fy, 1.0], dtype=np.float64)
        return float(pt[0]), float(pt[1])

    mcx, mcy = 0.5 * (x0 + x1) * fw, 0.5 * (y0 + y1) * fh
    rc = _fisheye_pixel_to_ray(*_to_raw(mcx, mcy), cx, cy, f_eq)
    yaw_deg = math.degrees(math.atan2(float(rc[0]), float(rc[2])))
    pitch_deg = -math.degrees(math.asin(max(-1.0, min(1.0, float(rc[1])))))
    roll_deg = -tlt

    yr, pr = math.radians(yaw_deg), math.radians(pitch_deg)
    Ry = np.array([[math.cos(yr), 0.0, math.sin(yr)], [0.0, 1.0, 0.0], [-math.sin(yr), 0.0, math.cos(yr)]])
    Rx = np.array([[1.0, 0.0, 0.0], [0.0, math.cos(pr), -math.sin(pr)], [0.0, math.sin(pr), math.cos(pr)]])
    R = Ry @ Rx

    edge_pts = [_to_raw(mcx, y0 * fh), _to_raw(mcx, y1 * fh), _to_raw(x0 * fw, mcy), _to_raw(x1 * fw, mcy)]
    uvs: list[tuple[float, float]] = []
    for px, py in edge_pts:
        rv = R.T @ _fisheye_pixel_to_ray(px, py, cx, cy, f_eq)
        rz = max(0.05, float(rv[2]))
        uvs.append((float(rv[0]) / rz, float(rv[1]) / rz))
    v_half = max(0.05, 0.5 * (abs(uvs[0][1]) + abs(uvs[1][1])))
    u_half = max(0.05, 0.5 * (abs(uvs[2][0]) + abs(uvs[3][0])))

    aspect = max(0.2, min(5.0, u_half / v_half))
    raw_cw = max(16.0, (x1 - x0) * fw)
    out_w = max(16, int(round(raw_cw / 2.0)) * 2)
    out_h = max(16, int(round((out_w / aspect) / 2.0)) * 2)
    v_half_eq = u_half * (out_h / out_w)

    rr = math.radians(roll_deg)
    Rz = np.array([[math.cos(rr), -math.sin(rr), 0.0], [math.sin(rr), math.cos(rr), 0.0], [0.0, 0.0, 1.0]])
    R_full = Ry @ Rx @ Rz

    pad_px = min(1.5, rw * 0.01)
    scale_fov = 1.0
    for _ in range(15):
        uh = u_half * scale_fov
        vh = v_half_eq * scale_fov
        xs_b = np.linspace(-uh, uh, 21)
        ys_b = np.linspace(-vh, vh, 21)
        border = (
            [(u, -vh, 1.0) for u in xs_b]
            + [(u, vh, 1.0) for u in xs_b]
            + [(-uh, v, 1.0) for v in ys_b]
            + [(uh, v, 1.0) for v in ys_b]
        )
        pxs = [_fisheye_ray_to_pixel(R_full @ (np.array(b) / math.sqrt(b[0] * b[0] + b[1] * b[1] + 1.0)), cx, cy, f_eq) for b in border]
        min_x = min(p[0] for p in pxs)
        max_x = max(p[0] for p in pxs)
        min_y = min(p[1] for p in pxs)
        max_y = max(p[1] for p in pxs)
        if min_x >= pad_px and max_x <= rw - 1.0 - pad_px and min_y >= pad_px and max_y <= rh - 1.0 - pad_px:
            break
        scale_fov *= 0.985

    u_half *= scale_fov
    v_half_eq = u_half * (out_h / out_w)
    return {
        "rw": rw,
        "rh": rh,
        "cx": cx,
        "cy": cy,
        "f_eq": f_eq,
        "ih_fov": ih_fov,
        "iv_fov": iv_fov,
        "out_w": out_w,
        "out_h": out_h,
        "u_half": u_half,
        "v_half_eq": v_half_eq,
        "hfov_deg": 2.0 * math.degrees(math.atan(u_half)),
        "vfov_deg": 2.0 * math.degrees(math.atan(v_half_eq)),
        "yaw_deg": yaw_deg,
        "pitch_deg": pitch_deg,
        "roll_deg": roll_deg,
        "R_full": R_full,
    }


def _get_v360_remap_maps(
    rw: int,
    rh: int,
    crop: tuple[float, float, float, float],
    tilt: float = 0.0,
) -> tuple[np.ndarray, np.ndarray]:
    x0, y0, x1, y1 = normalize_crop(crop)
    tlt = normalize_tilt(tilt)
    key = (int(rw), int(rh), round(x0, 4), round(y0, 4), round(x1, 4), round(y1, 4), tlt)
    with _V360_REMAP_LOCK:
        hit = _V360_REMAP_CACHE.get(key)
        if hit is not None:
            _V360_REMAP_CACHE.move_to_end(key)
            return hit

    p = compute_v360_params(rw, rh, crop=(x0, y0, x1, y1), rotate=0, tilt=tlt)
    ow, oh = int(p["out_w"]), int(p["out_h"])
    cx, cy, f_eq = float(p["cx"]), float(p["cy"]), float(p["f_eq"])
    uh, vh = float(p["u_half"]), float(p["v_half_eq"])
    R_full = p["R_full"]

    ys, xs = np.mgrid[0:oh, 0:ow].astype(np.float64)
    nx = ((xs + 0.5) / ow) * 2.0 - 1.0
    ny = ((ys + 0.5) / oh) * 2.0 - 1.0
    vx = nx * uh
    vy = ny * vh
    vz = np.ones_like(vx)
    inv_norm = 1.0 / np.sqrt(vx * vx + vy * vy + vz * vz)
    rays = np.stack([vx * inv_norm, vy * inv_norm, vz * inv_norm], axis=-1) @ R_full.T
    rx, ry, rz = rays[..., 0], rays[..., 1], np.clip(rays[..., 2], -1.0, 1.0)
    th = np.arccos(rz)
    rxy = np.hypot(rx, ry)
    scale = np.divide(f_eq * th, rxy, out=np.zeros_like(rxy), where=rxy > 1e-9)
    map_x = (cx - 0.5 + rx * scale).astype(np.float32)
    map_y = (cy - 0.5 + ry * scale).astype(np.float32)
    map1, map2 = cv2.convertMaps(map_x, map_y, cv2.CV_16SC2)

    with _V360_REMAP_LOCK:
        _V360_REMAP_CACHE[key] = (map1, map2)
        _V360_REMAP_CACHE.move_to_end(key)
        while len(_V360_REMAP_CACHE) > 32:
            _V360_REMAP_CACHE.popitem(last=False)
    return map1, map2


def build_ffmpeg_vf(
    crop: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0),
    rotate: int = 0,
    scale_w: int | None = None,
    fps: int | None = None,
    tilt: float = 0.0,
    defish: bool = False,
    src_size: tuple[int, int] = (WYZE_V3_REF_W, WYZE_V3_REF_H),
    fast_defish: bool = False,
    pre_fps: float | None = None,
    max_out_w: int | None = None,
) -> str | None:
    """Build ordered FFmpeg `-vf` chain (optional pre_fps -> rotate -> v360 PTZ or tilt+crop -> optional fps/scale)."""
    parts: list[str] = []
    if pre_fps and float(pre_fps) > 0:
        parts.append(f"fps={float(pre_fps):g}")
    rot = normalize_rotate(rotate)
    if rot == 90:
        parts.append("transpose=1")
    elif rot == 180:
        parts.append("hflip,vflip")
    elif rot == 270:
        parts.append("transpose=2")

    tlt = normalize_tilt(tilt)
    norm_crop = normalize_crop(crop)
    if defish:
        sw = max(16, int(src_size[0] or WYZE_V3_REF_W))
        sh = max(16, int(src_size[1] or WYZE_V3_REF_H))
        p = compute_v360_params(sw, sh, crop=norm_crop, rotate=rot, tilt=tlt)
        out_w, out_h = int(p["out_w"]), int(p["out_h"])
        if max_out_w and int(max_out_w) > 0 and out_w > int(max_out_w):
            out_w = max(2, int(max_out_w) & ~1)
            out_h = max(2, int(round(int(p["out_h"]) * (out_w / float(max(1, int(p["out_w"])))))) & ~1)
        interp_mode = "linear" if fast_defish else "cubic"
        parts.append(
            f"v360=input=fisheye:ih_fov={p['ih_fov']:.4f}:iv_fov={p['iv_fov']:.4f}:output=flat:"
            f"w={out_w}:h={out_h}:h_fov={p['hfov_deg']:.2f}:v_fov={p['vfov_deg']:.2f}:"
            f"yaw={p['yaw_deg']:.2f}:pitch={p['pitch_deg']:.2f}:roll={p['roll_deg']:.2f}:interp={interp_mode}"
        )
    else:
        if tlt != 0.0:
            rad = math.radians(tlt)
            parts.append(
                f"rotate={rad:.6f}:"
                f"ow=max(2\\,trunc(rotw({rad:.6f})/2)*2):"
                f"oh=max(2\\,trunc(roth({rad:.6f})/2)*2):"
                "fillcolor=black"
            )

        x0, y0, x1, y1 = norm_crop
        if (x0, y0, x1, y1) != (0.0, 0.0, 1.0, 1.0):
            w = max(MIN_CROP_SPAN, x1 - x0)
            h = max(MIN_CROP_SPAN, y1 - y0)
            parts.append(
                f"crop=max(2\\,trunc(iw*{w:.6f}/2)*2):max(2\\,trunc(ih*{h:.6f}/2)*2):"
                f"trunc(iw*{x0:.6f}/2)*2:trunc(ih*{y0:.6f}/2)*2"
            )

    if fps and int(fps) > 0:
        parts.append(f"fps={int(fps)}")
    if scale_w and int(scale_w) > 0:
        parts.append(f"scale={int(scale_w)}:-2")
    return ",".join(parts) if parts else None


def apply_frame_transform(
    frame: np.ndarray,
    crop: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0),
    rotate: int = 0,
    apply_crop: bool = True,
    tilt: float = 0.0,
    defish: bool = False,
) -> np.ndarray:
    """Apply OpenCV rotation + Option 2 v360 Virtual PTZ defish (or affine tilt + crop) matching `build_ffmpeg_vf`."""
    if frame is None or frame.size == 0:
        return frame
    out = frame
    rot = normalize_rotate(rotate)
    if rot == 90:
        out = cv2.rotate(out, cv2.ROTATE_90_CLOCKWISE)
    elif rot == 180:
        out = cv2.rotate(out, cv2.ROTATE_180)
    elif rot == 270:
        out = cv2.rotate(out, cv2.ROTATE_90_COUNTERCLOCKWISE)

    if defish and apply_crop:
        rh, rw = out.shape[:2]
        map1, map2 = _get_v360_remap_maps(rw, rh, normalize_crop(crop), normalize_tilt(tilt))
        return cv2.remap(out, map1, map2, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0))

    tlt = normalize_tilt(tilt)
    if tlt != 0.0:
        h0, w0 = out.shape[:2]
        nw, nh = tilted_frame_size(w0, h0, tlt)
        mat = cv2.getRotationMatrix2D((w0 / 2.0, h0 / 2.0), -tlt, 1.0)
        mat[0, 2] += (nw - w0) / 2.0
        mat[1, 2] += (nh - h0) / 2.0
        out = cv2.warpAffine(out, mat, (nw, nh), flags=cv2.INTER_LINEAR, borderValue=(0, 0, 0))

    if apply_crop:
        x0, y0, x1, y1 = normalize_crop(crop)
        if (x0, y0, x1, y1) != (0.0, 0.0, 1.0, 1.0):
            h, w = out.shape[:2]
            span_w = max(MIN_CROP_SPAN, x1 - x0)
            span_h = max(MIN_CROP_SPAN, y1 - y0)
            cw = max(2, min(w, int((w * span_w) // 2) * 2))
            ch = max(2, min(h, int((h * span_h) // 2) * 2))
            cx0 = max(0, min(w - cw, int((w * x0) // 2) * 2))
            cy0 = max(0, min(h - ch, int((h * y0) // 2) * 2))
            out = out[cy0 : cy0 + ch, cx0 : cx0 + cw]
    return out


def view_transform_matrix(
    w: int,
    h: int,
    rotate: int = 0,
    tilt: float = 0.0,
) -> tuple[np.ndarray, int, int]:
    """Return 3x3 affine matrix `(M, fw, fh)` matching `apply_frame_transform` from raw `(w, h)` pixels."""
    rot = normalize_rotate(rotate)
    if rot == 90:
        mat = np.array([[0.0, -1.0, float(h)], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)
        rw, rh = h, w
    elif rot == 180:
        mat = np.array([[-1.0, 0.0, float(w)], [0.0, -1.0, float(h)], [0.0, 0.0, 1.0]], dtype=np.float64)
        rw, rh = w, h
    elif rot == 270:
        mat = np.array([[0.0, 1.0, 0.0], [-1.0, 0.0, float(w)], [0.0, 0.0, 1.0]], dtype=np.float64)
        rw, rh = h, w
    else:
        mat = np.eye(3, dtype=np.float64)
        rw, rh = w, h

    tlt = normalize_tilt(tilt)
    if tlt != 0.0:
        nw, nh = tilted_frame_size(rw, rh, tlt)
        r2 = cv2.getRotationMatrix2D((rw / 2.0, rh / 2.0), -tlt, 1.0)
        r2[0, 2] += (nw - rw) / 2.0
        r2[1, 2] += (nh - rh) / 2.0
        mat = np.vstack([r2, [0.0, 0.0, 1.0]]) @ mat
        rw, rh = nw, nh
    return mat, rw, rh


_HANN_FULL = cv2.createHanningWindow(BUMP_REF_SIZE, cv2.CV_32F)
_HANN_HALF = cv2.createHanningWindow((BUMP_REF_SIZE[0] // 2, BUMP_REF_SIZE[1]), cv2.CV_32F)
_HANN_LIVE_FULL = cv2.createHanningWindow(BUMP_LIVE_SIZE, cv2.CV_32F)
_HANN_LIVE_HALF = cv2.createHanningWindow((BUMP_LIVE_SIZE[0] // 2, BUMP_LIVE_SIZE[1]), cv2.CV_32F)
_OVERLAY_COLORS_BGR: dict[str, tuple[int, int, int]] = {
    "cyan": (255, 238, 56),
    "lime": (105, 255, 92),
    "magenta": (245, 90, 255),
    "amber": (45, 200, 255),
}


def _bump_edge_map(gray_small: np.ndarray) -> np.ndarray:
    gx = cv2.Sobel(gray_small, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray_small, cv2.CV_32F, 0, 1, ksize=3)
    mag = cv2.magnitude(gx, gy)
    return mag - float(np.mean(mag))


_CLAHE_ALIGN = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))


def _ensure_gray_2d(img: np.ndarray) -> np.ndarray:
    """Coerce BGR, BGRA, or Ultralytics-monkeypatched `(H, W, 1)` image into clean 2D grayscale."""
    if img.ndim == 3:
        ch = int(img.shape[2])
        if ch == 1:
            return img[:, :, 0]
        if ch == 4:
            return cv2.cvtColor(img, cv2.COLOR_BGRA2GRAY)
        return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    return img


def estimate_rigid_alignment_orb(
    ref_gray: np.ndarray,
    cur_bgr: np.ndarray,
    *,
    work_size: tuple[int, int] = BUMP_LIVE_SIZE,
    nfeatures: int = 850,
    ref_width: float | None = None,
) -> dict[str, Any] | None:
    """Rotation- & occlusion-tolerant CLAHE+ORB+RANSAC rigid alignment (~18ms @ 640x360, ~60ms @ 960x540)."""
    if ref_gray is None or ref_gray.size == 0 or cur_bgr is None or cur_bgr.size == 0:
        return None
    ww, wh = int(work_size[0]), int(work_size[1])
    g_ref = _ensure_gray_2d(ref_gray)
    g_cur = _ensure_gray_2d(cur_bgr)
    if g_ref.shape != (wh, ww):
        g_ref = cv2.resize(g_ref, (ww, wh), interpolation=cv2.INTER_AREA)
    if g_cur.shape != (wh, ww):
        g_cur = cv2.resize(g_cur, (ww, wh), interpolation=cv2.INTER_AREA)
    if float(np.std(g_cur)) < 6.0 or float(np.std(g_ref)) < 6.0:
        return None

    r_eq = _CLAHE_ALIGN.apply(g_ref)
    c_eq = _CLAHE_ALIGN.apply(g_cur)
    mask = np.full((wh, ww), 255, dtype=np.uint8)
    mask[: max(24, int(round(wh * 0.075))), : max(140, int(round(ww * 0.27)))] = 0

    orb = cv2.ORB_create(nfeatures=int(nfeatures), fastThreshold=12)
    kp1, des1 = orb.detectAndCompute(r_eq, mask)
    kp2, des2 = orb.detectAndCompute(c_eq, mask)
    if des1 is None or des2 is None or len(kp1) < 12 or len(kp2) < 12:
        return None

    bf = cv2.BFMatcher(cv2.NORM_HAMMING)
    knn = bf.knnMatch(des1, des2, k=2)
    good = [pair[0] for pair in knn if len(pair) == 2 and pair[0].distance < 0.78 * pair[1].distance]
    if len(good) < 8:
        return None

    pts1 = np.float32([kp1[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
    pts2 = np.float32([kp2[m.trainIdx].pt for m in good]).reshape(-1, 1, 2)
    mat, inliers = cv2.estimateAffinePartial2D(
        pts1,
        pts2,
        method=cv2.RANSAC,
        ransacReprojThreshold=max(3.0, ww / 240.0),
        maxIters=2000,
    )
    if mat is None or inliers is None:
        return None
    n_inliers = int(inliers.sum())
    zoom = math.hypot(float(mat[0, 0]), float(mat[1, 0]))
    if n_inliers < 10 or not (0.93 <= zoom <= 1.07):
        return None

    cx, cy = ww / 2.0, wh / 2.0
    nx = float(mat[0, 0]) * cx + float(mat[0, 1]) * cy + float(mat[0, 2])
    ny = float(mat[1, 0]) * cx + float(mat[1, 1]) * cy + float(mat[1, 2])
    target_w = float(ref_width) if (ref_width is not None and ref_width > 0) else float(cur_bgr.shape[1])
    scale = target_w / float(ww)
    dx_px = (nx - cx) * scale
    dy_px = (ny - cy) * scale
    shift_px = math.hypot(dx_px, dy_px)
    d_angle = math.degrees(math.atan2(float(mat[1, 0]), float(mat[0, 0])))
    # Normalize matrix to BUMP_OVERLAY_SIZE (960x540) pixel coords for downstream view adaptation
    sx = BUMP_OVERLAY_SIZE[0] / float(ww)
    sy = BUMP_OVERLAY_SIZE[1] / float(wh)
    mat_960 = np.array(
        [
            [float(mat[0, 0]), float(mat[0, 1]) * (sx / sy), float(mat[0, 2]) * sx],
            [float(mat[1, 0]) * (sy / sx), float(mat[1, 1]), float(mat[1, 2]) * sy],
        ],
        dtype=np.float64,
    )
    # Map inlier strength to an intuitive 0.15..0.99 match confidence score
    resp = min(0.99, 0.18 + 0.81 * min(1.0, n_inliers / 160.0))
    return {
        "ok": True,
        "method": "orb",
        "dxPx": round(dx_px, 1),
        "dyPx": round(dy_px, 1),
        "shiftPx": round(shift_px, 1),
        "dAngle": round(d_angle, 2),
        "response": round(resp, 3),
        "inliers": n_inliers,
        "goodMatches": len(good),
        "zoom": round(zoom, 4),
        "matrix960": mat_960,
    }


def detect_camera_bump(
    ref_gray_small: np.ndarray,
    cur_bgr: np.ndarray,
    *,
    high_res: bool = False,
    ref_width: float | None = None,
) -> dict[str, Any]:
    """Camera bump & live realign estimator: 1.2ms phaseCorrelate in bg; rotation-proof ORB+RANSAC + 320p fallback in live mode."""
    if ref_gray_small is None or ref_gray_small.size == 0 or cur_bgr is None or cur_bgr.size == 0:
        return {
            "ok": False,
            "bumped": False,
            "dxPx": 0.0,
            "dyPx": 0.0,
            "shiftPx": 0.0,
            "dAngle": 0.0,
            "response": 0.0,
            "confident": False,
            "aligned": False,
            "close": False,
        }

    if high_res:
        orb_res = estimate_rigid_alignment_orb(
            ref_gray_small,
            cur_bgr,
            work_size=BUMP_LIVE_SIZE,
            nfeatures=850,
            ref_width=ref_width,
        )
        if orb_res is not None:
            shift_px = float(orb_res["shiftPx"])
            d_angle = float(orb_res["dAngle"])
            bumped = bool(shift_px >= BUMP_PX_THRESHOLD or abs(d_angle) >= BUMP_DEG_THRESHOLD)
            aligned = bool(shift_px <= BUMP_ALIGNED_PX and abs(d_angle) <= BUMP_ALIGNED_DEG)
            close = bool((not aligned) and shift_px <= BUMP_CLOSE_PX and abs(d_angle) <= BUMP_CLOSE_DEG)
            return {
                "ok": True,
                "method": "orb",
                "bumped": bumped,
                "dxPx": orb_res["dxPx"],
                "dyPx": orb_res["dyPx"],
                "shiftPx": orb_res["shiftPx"],
                "dAngle": orb_res["dAngle"],
                "response": orb_res["response"],
                "inliers": orb_res["inliers"],
                "confident": True,
                "aligned": aligned,
                "close": close,
            }

    # Always run phase correlation at robust 320x180 (coarse edges tolerate 2-3 deg roll & cross-lighting far better than 640x360)
    work_size = BUMP_REF_SIZE
    if ref_gray_small.shape[:2] != (work_size[1], work_size[0]):
        ref_small = cv2.resize(_ensure_gray_2d(ref_gray_small), work_size, interpolation=cv2.INTER_AREA)
    else:
        ref_small = _ensure_gray_2d(ref_gray_small)
    cur_gray = _ensure_gray_2d(cur_bgr)
    cur_small = cv2.resize(cur_gray, work_size, interpolation=cv2.INTER_AREA)

    if float(np.std(cur_small)) < 6.0 or float(np.std(ref_small)) < 6.0:
        return {
            "ok": False,
            "bumped": False,
            "dxPx": 0.0,
            "dyPx": 0.0,
            "shiftPx": 0.0,
            "dAngle": 0.0,
            "response": 0.0,
            "confident": False,
            "aligned": False,
            "close": False,
            "reason": "low_contrast",
        }

    e_ref = _bump_edge_map(ref_small)
    e_cur = _bump_edge_map(cur_small)
    (dx_s, dy_s), resp = cv2.phaseCorrelate(e_ref, e_cur, _HANN_FULL)
    target_w = float(ref_width) if (ref_width is not None and ref_width > 0) else float(cur_bgr.shape[1])
    scale = max(target_w / float(work_size[0]), 1.0)
    dx_px = float(dx_s) * scale
    dy_px = float(dy_s) * scale
    shift_px = math.hypot(dx_px, dy_px)

    half_w = work_size[0] // 2
    (_, dy_l), resp_l = cv2.phaseCorrelate(e_ref[:, :half_w], e_cur[:, :half_w], _HANN_HALF)
    (_, dy_r), resp_r = cv2.phaseCorrelate(e_ref[:, half_w:], e_cur[:, half_w:], _HANN_HALF)
    d_angle = (
        math.degrees(math.atan2(float(dy_r - dy_l), float(half_w)))
        if (resp_l >= 0.10 and resp_r >= 0.10)
        else 0.0
    )
    confident = bool(resp >= 0.10)
    bumped = bool(resp >= 0.10 and (shift_px >= BUMP_PX_THRESHOLD or abs(d_angle) >= BUMP_DEG_THRESHOLD))
    aligned = bool(confident and shift_px <= BUMP_ALIGNED_PX and abs(d_angle) <= BUMP_ALIGNED_DEG)
    close = bool(confident and not aligned and shift_px <= BUMP_CLOSE_PX and abs(d_angle) <= BUMP_CLOSE_DEG)
    return {
        "ok": True,
        "method": "phase",
        "bumped": bumped,
        "dxPx": round(dx_px, 1),
        "dyPx": round(dy_px, 1),
        "shiftPx": round(shift_px, 1),
        "dAngle": round(d_angle, 2),
        "response": round(float(resp), 3),
        "confident": confident,
        "aligned": aligned,
        "close": close,
    }


def render_bump_overlay_png(ref_gray: np.ndarray, mode: str = "edges", color: str = "cyan") -> bytes:
    """Render a 960x540 transparent landmark wireframe or grayscale ghost PNG from a saved bump baseline."""
    gray = _ensure_gray_2d(ref_gray)
    if gray.shape != (BUMP_OVERLAY_SIZE[1], BUMP_OVERLAY_SIZE[0]):
        interp = cv2.INTER_CUBIC if gray.shape[1] < BUMP_OVERLAY_SIZE[0] else cv2.INTER_AREA
        gray = cv2.resize(gray, BUMP_OVERLAY_SIZE, interpolation=interp)

    if mode == "ghost":
        ok, buf = cv2.imencode(".png", gray)
        return buf.tobytes() if ok else b""

    # Edge-preserving smooth kills wall texture/grain while keeping bold structural landmarks
    smooth = cv2.bilateralFilter(gray, d=7, sigmaColor=42, sigmaSpace=42)
    edges = cv2.Canny(smooth, 75, 175)
    # Mask top-left timestamp OSD box so changing clock digits don't clutter landmarks
    edges[:38, :255] = 0
    # Drop tiny speckle fragments (< 28 px) so only clean architectural/equipment outlines remain
    n_lbl, labels, stats, _ = cv2.connectedComponentsWithStats(edges, connectivity=8)
    clean = np.zeros_like(edges)
    for lbl in range(1, n_lbl):
        if stats[lbl, cv2.CC_STAT_AREA] >= 28:
            clean[labels == lbl] = 255
    if int(clean.any()) == 0:
        clean = edges

    k_halo = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    halo = cv2.dilate(clean, k_halo, iterations=1)
    rgba = np.zeros((BUMP_OVERLAY_SIZE[1], BUMP_OVERLAY_SIZE[0], 4), dtype=np.uint8)
    halo_m = halo > 0
    rgba[halo_m] = (0, 0, 0, 185)
    bgr = _OVERLAY_COLORS_BGR.get(color, _OVERLAY_COLORS_BGR["cyan"])
    edge_m = clean > 0
    rgba[edge_m] = (bgr[0], bgr[1], bgr[2], 255)
    ok, buf = cv2.imencode(".png", rgba)
    return buf.tobytes() if ok else b""


def compute_motion_energy_from_frames(
    frames: list[np.ndarray],
    roi: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0),
    exclusions: Sequence[Any] = (),
    prev_frame: np.ndarray | None = None,
) -> float:
    """Compute motion score v2 (0..100) across sampled BGR frames + optional prev_frame inside ROI minus exclusion quads."""
    all_frames = ([prev_frame] + list(frames)) if prev_frame is not None else list(frames)
    if len(all_frames) < 2:
        return 0.0
    x0, y0, x1, y1 = normalize_crop(roi)
    excl_list = normalize_exclusions(list(exclusions)) if exclusions else []

    prep_bgr: list[np.ndarray] = []
    prep_gray: list[np.ndarray] = []
    include_mask: np.ndarray | None = None
    for frm in all_frames:
        if frm is None or frm.size == 0:
            continue
        small = cv2.resize(frm, (240, 135), interpolation=cv2.INTER_AREA)
        h, w = small.shape[:2]
        cx0, cx1 = int(round(x0 * w)), int(round(x1 * w))
        cy0, cy1 = int(round(y0 * h)), int(round(y1 * h))
        rx0, ry0 = max(0, cx0), max(0, cy0)
        rx1, ry1 = min(w, max(rx0 + 2, cx1)), min(h, max(ry0 + 2, cy1))
        crop = small[ry0:ry1, rx0:rx1]
        if include_mask is None and excl_list:
            mask_u8 = np.ones((crop.shape[0], crop.shape[1]), dtype=np.uint8)
            shift = 4
            scale = 1 << shift
            for quad in excl_list:
                pts = np.array(
                    [
                        [int(round((px * w - rx0) * scale)), int(round((py * h - ry0) * scale))]
                        for px, py in quad
                    ],
                    dtype=np.int32,
                )
                cv2.fillPoly(mask_u8, [pts], 0, shift=shift)
            include_mask = mask_u8.astype(bool)
        blurred = cv2.GaussianBlur(crop, (3, 3), 0).astype(np.float32)
        gray = 0.114 * blurred[:, :, 0] + 0.587 * blurred[:, :, 1] + 0.299 * blurred[:, :, 2]
        prep_bgr.append(blurred)
        prep_gray.append(gray)

    if len(prep_gray) < 2:
        return 0.0
    if include_mask is not None and not np.any(include_mask):
        return 0.0

    def _score_diff(diff_arr: np.ndarray) -> float:
        vals = diff_arr[include_mask] if include_mask is not None else diff_arr
        mean_excess = float(np.mean(np.maximum(0.0, vals - 1.5)))
        active10 = float(np.mean(vals > 10.0)) * 100.0
        p98 = float(np.percentile(vals, 98))
        p98_bonus = max(0.0, p98 - 6.0) * 0.12
        return round(0.65 * mean_excess + 0.35 * active10 + p98_bonus, 3)

    pairs: list[tuple[int, int]] = [(i, i + 1) for i in range(len(prep_gray) - 1)]
    seg_start = 1 if prev_frame is not None else 0
    if len(prep_gray) - seg_start >= 3:
        pairs.append((seg_start, len(prep_gray) - 1))

    best = 0.0
    for idx_a, idx_b in pairs:
        raw_score = _score_diff(np.abs(prep_gray[idx_b] - prep_gray[idx_a]))
        if raw_score <= 0.0:
            score = 0.0
        else:
            # Per-channel BGR robust affine alignment cancels whole-room RGB LED / AWB channel hunting
            # while slope clamping [0.4, 2.5] preserves genuine light switches and localized motion.
            a_bgr = prep_bgr[idx_a]
            b_bgr = prep_bgr[idx_b]
            aligned = np.empty_like(a_bgr)
            for ch in range(3):
                xa = a_bgr[:, :, ch][include_mask] if include_mask is not None else a_bgr[:, :, ch].ravel()
                xb = b_bgr[:, :, ch][include_mask] if include_mask is not None else b_bgr[:, :, ch].ravel()
                ma = float(np.median(xa))
                mb = float(np.median(xb))
                da = xa - ma
                db = xb - mb
                denom = float(np.dot(da, da))
                slope = max(0.4, min(2.5, float(np.dot(da, db)) / denom if denom > 1e-3 else 1.0))
                # Bound intercept so mild LED/AWB jumps (up to ~+/-30 per channel) cancel out
                # while real room light switches or flashes still trigger strongly.
                intercept = max(-32.0, min(32.0, mb - slope * ma))
                aligned[:, :, ch] = np.clip(slope * a_bgr[:, :, ch] + intercept, 0.0, 255.0)
            ga_al = 0.114 * aligned[:, :, 0] + 0.587 * aligned[:, :, 1] + 0.299 * aligned[:, :, 2]
            aff_score = _score_diff(np.abs(prep_gray[idx_b] - ga_al))
            score = min(raw_score, aff_score)
        if score > best:
            best = score
    return min(100.0, best)


def extract_ts_sampled_frames_with_head(
    seg_path: Path, fallback_dur_ms: int = 2000, max_w: int = 480
) -> tuple[int, list[np.ndarray], np.ndarray | None]:
    """Read up to 4 downscaled BGR frames, duration (ms), and unshrunk opening frame in one sequential pass."""
    cap = cv2.VideoCapture(str(seg_path))
    if not cap.isOpened():
        return fallback_dur_ms, [], None
    try:
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        if not np.isfinite(fps) or fps <= 1.0 or fps > 120.0:
            fps = 20.0

        def _shrink(frm: np.ndarray) -> np.ndarray:
            if max_w > 0 and frm.shape[1] > max_w:
                h2 = max(2, int(round(frm.shape[0] * (float(max_w) / float(frm.shape[1])))))
                return cv2.resize(frm, (max_w, h2), interpolation=cv2.INTER_AREA)
            return frm

        frames: list[np.ndarray] = []
        first_full: np.ndarray | None = None
        if total >= 4:
            target_set = {0, total // 3, (2 * total) // 3, total - 1}
            for i in range(total):
                if not cap.grab():
                    break
                if i in target_set:
                    ok, frm = cap.retrieve()
                    if ok and frm is not None:
                        if first_full is None:
                            first_full = frm
                        frames.append(_shrink(frm))
        else:
            # No reliable frame count: sample sequentially up to 4 frames spread across the file
            all_read: list[np.ndarray] = []
            while len(all_read) < 120:
                ok, frm = cap.read()
                if not ok or frm is None:
                    break
                all_read.append(frm)
            if all_read:
                first_full = all_read[0]
            if len(all_read) >= 4:
                n = len(all_read)
                for idx in sorted({0, n // 3, (2 * n) // 3, n - 1}):
                    frames.append(_shrink(all_read[idx]))
            else:
                frames = [_shrink(f) for f in all_read]

        dur_ms = int(round((total / fps) * 1000)) if total >= 2 else fallback_dur_ms
        if dur_ms < 400 or dur_ms > 20_000:
            dur_ms = fallback_dur_ms
        return dur_ms, frames, first_full
    finally:
        cap.release()


def extract_ts_sampled_frames(seg_path: Path, fallback_dur_ms: int = 2000, max_w: int = 480) -> tuple[int, list[np.ndarray]]:
    """Read up to 4 downscaled BGR frames and duration (ms) from an MPEG-TS segment in one sequential pass."""
    dur_ms, frames, _ = extract_ts_sampled_frames_with_head(seg_path, fallback_dur_ms=fallback_dur_ms, max_w=max_w)
    return dur_ms, frames


def analyze_ts_segment(
    seg_path: Path,
    roi: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0),
    exclusions: Sequence[Any] = (),
    rotate: int = 0,
    fallback_dur_ms: int = 2000,
    tilt: float = 0.0,
) -> tuple[int, float]:
    """Read sampled frames from an MPEG-TS segment to get `(duration_ms, motion_energy)`."""
    dur_ms, raw_frames = extract_ts_sampled_frames(seg_path, fallback_dur_ms=fallback_dur_ms)
    if not raw_frames:
        return dur_ms, 0.0
    rot = normalize_rotate(rotate)
    tlt = normalize_tilt(tilt)
    frames = [apply_frame_transform(frm, rotate=rot, tilt=tlt, apply_crop=False) for frm in raw_frames]
    score = compute_motion_energy_from_frames(frames, roi=roi, exclusions=exclusions)
    return dur_ms, score


def encode_thumb_data_url(frame: np.ndarray, max_w: int = 200, quality: int = 65) -> str:
    if frame is None or frame.size == 0:
        return ""
    h, w = frame.shape[:2]
    tw = min(max_w, max(1, w))
    th = max(1, int(round(h * (tw / max(1, w)))))
    resized = cv2.resize(frame, (tw, th), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", resized, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
    if not ok:
        return ""
    return "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode("ascii")


def select_clip_thumbnail_frame(video_path: Path) -> np.ndarray | None:
    """Select the highest-motion mid-set frame (25%..75%), falling back to exact center frame for static holds."""
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return None
    try:
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if total < 8:
            mid = max(0, total // 2)
            if mid > 0:
                cap.set(cv2.CAP_PROP_POS_FRAMES, mid)
            ok, frm = cap.read()
            if (not ok or frm is None) and mid > 0:
                cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                ok, frm = cap.read()
            return frm if ok and frm is not None else None

        fracs = (0.25, 0.33, 0.42, 0.50, 0.58, 0.67, 0.75)
        sampled: list[tuple[float, np.ndarray, np.ndarray]] = []
        for frac in fracs:
            idx = max(0, min(total - 1, int(round(frac * (total - 1)))))
            cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            ok, frm = cap.read()
            if not ok or frm is None:
                continue
            small = cv2.resize(frm, (160, 90), interpolation=cv2.INTER_AREA)
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
            sampled.append((frac, frm, gray))

        if not sampled:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, frm = cap.read()
            return frm if ok and frm is not None else None

        best_idx = min(range(len(sampled)), key=lambda i: abs(sampled[i][0] - 0.50))
        if len(sampled) >= 2:
            best_diff = -1.0
            best_motion_idx = best_idx
            for i in range(len(sampled)):
                diffs: list[float] = []
                if i > 0:
                    diffs.append(float(np.mean(cv2.absdiff(sampled[i][2], sampled[i - 1][2]))))
                if i + 1 < len(sampled):
                    diffs.append(float(np.mean(cv2.absdiff(sampled[i][2], sampled[i + 1][2]))))
                score = max(diffs) if diffs else 0.0
                if score > best_diff:
                    best_diff = score
                    best_motion_idx = i
            if best_diff >= 3.0:
                best_idx = best_motion_idx
        return sampled[best_idx][1]
    finally:
        cap.release()


def extract_video_thumb(video_path: Path) -> str:
    frm = select_clip_thumbnail_frame(video_path)
    return encode_thumb_data_url(frm) if frm is not None else ""


def measure_rolling_led_banding(video_path: Path, max_frames: int = 75) -> dict[str, float]:
    """Scan a short middle slice of an MP4/TS clip for 5 Hz US-AC LED rolling-shutter banding.

    Uses per-scanline horizontal medians (ignoring localized lifters or TVs) and temporal FFT
    around the 5 Hz beat frequency (|120 Hz - 5*25 fps| = 5.0 Hz). Fast (~60 ms for 75 frames).
    """
    empty = {"frames": 0.0, "fps": 0.0, "fPeakHz": 0.0, "amp5Med": 0.0, "ledP2p": 0.0}
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return empty
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
        if not (12.0 <= fps <= 120.0):
            fps = 25.0
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if total > max_frames + 4:
            cap.set(cv2.CAP_PROP_POS_FRAMES, (total - max_frames) // 2)
        rows: list[np.ndarray] = []
        while len(rows) < max_frames:
            ok, frm = cap.read()
            if not ok or frm is None:
                break
            small = cv2.resize(frm, (160, 90), interpolation=cv2.INTER_AREA)
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).astype(np.float32)
            rows.append(np.median(gray, axis=1))
    finally:
        cap.release()

    n = len(rows)
    if n < 25:
        return {**empty, "frames": float(n), "fps": round(fps, 3)}
    mat = np.stack(rows, axis=0)  # (N, 90)
    dev = mat - np.median(mat, axis=0, keepdims=True)
    freqs = np.fft.rfftfreq(n, d=1.0 / fps)
    spec = np.abs(np.fft.rfft(dev, axis=0)) * (2.0 / n)
    idx5 = np.where((freqs >= 4.2) & (freqs <= 5.8))[0]
    if len(idx5) == 0:
        return {**empty, "frames": float(n), "fps": round(fps, 3)}
    bin_energy = spec[idx5].mean(axis=1)
    best_idx = int(idx5[int(np.argmax(bin_energy))])
    f_peak = float(freqs[best_idx])
    amp5_med = float(np.median(spec[best_idx]))
    t = np.arange(n, dtype=np.float32)
    ph = np.exp(-2j * np.pi * f_peak * t / fps)[:, None]
    c5 = (2.0 / n) * (dev * ph).sum(axis=0)
    wave = np.real(c5[None, :] * np.exp(2j * np.pi * f_peak * t[:, None] / fps))
    led_p2p = float(np.percentile(wave, 98) - np.percentile(wave, 2))
    return {
        "frames": float(n),
        "fps": round(fps, 3),
        "fPeakHz": round(f_peak, 3),
        "amp5Med": round(amp5_med, 4),
        "ledP2p": round(led_p2p, 3),
    }


def deflicker_rolling_led_mp4(
    mp4_path: Path,
    ffmpeg_bin: str,
    *,
    min_amp5: float = 0.12,
    min_p2p: float = 2.2,
    timeout_sec: int = 120,
    low_priority: bool = False,
    max_threads: int = 0,
) -> dict[str, Any]:
    """Automatically remove 5 Hz rolling-shutter LED horizontal bands with zero motion blur.

    Zero re-encode cost when the clip is already clean (returns immediately after a ~60 ms pre-scan).
    When triggered, performs a single-pass streaming exact-period row-median Y-channel notch filter
    directly in YUV420p (preserving chroma and sharpness) and atomically replaces `mp4_path`.
    """
    try:
        orig_st = mp4_path.stat()
    except OSError:
        return {"filtered": False, "before": {}, "error": "missing_file"}
    orig_size = orig_st.st_size
    orig_mtime_ns = orig_st.st_mtime_ns
    metrics = measure_rolling_led_banding(mp4_path)
    amp5 = float(metrics.get("amp5Med", 0.0))
    p2p = float(metrics.get("ledP2p", 0.0))
    fps = float(metrics.get("fps", 25.0))
    f_peak = float(metrics.get("fPeakHz", 5.0)) or 5.0
    if amp5 < min_amp5 or p2p < min_p2p or fps < 12.0:
        return {"filtered": False, "before": metrics}

    k = max(3, min(12, int(round(fps / f_peak))))
    half = k // 2
    cap = cv2.VideoCapture(str(mp4_path))
    if not cap.isOpened():
        return {"filtered": False, "before": metrics, "error": "open_failed"}

    tmp_out = mp4_path.with_name(f".{mp4_path.stem}.deflicker_{uuid.uuid4().hex[:6]}.mp4")
    proc: subprocess.Popen[bytes] | None = None
    try:
        ok, first_bgr = cap.read()
        if not ok or first_bgr is None:
            return {"filtered": False, "before": metrics, "error": "empty_video"}
        h, w = first_bgr.shape[:2]
        if w < 16 or h < 16 or (w % 2) != 0 or (h % 2) != 0:
            return {"filtered": False, "before": metrics, "error": "odd_dims"}

        ky = max(5, int(round(h * 0.03)) | 1)
        col_step = 4 if w >= 320 else 1
        enc_args, _ = build_h264_video_enc_args(
            ffmpeg_bin,
            quality="best",
            max_threads=max_threads,
            force_cpu=(w < 160 or h < 64),
        )
        cmd = [
            ffmpeg_bin,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "yuv420p",
            "-s",
            f"{w}x{h}",
            "-r",
            f"{fps:.6f}",
            "-i",
            "pipe:0",
            "-i",
            str(mp4_path),
            "-map",
            "0:v:0",
            "-map",
            "1:a?",
            *enc_args,
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            str(tmp_out),
        ]
        popen_kwargs: dict[str, Any] = {
            "stdin": subprocess.PIPE,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.PIPE,
        }
        if low_priority:
            popen_kwargs.update(_subprocess_priority_kwargs("below_normal"))
        else:
            popen_kwargs.update(_subprocess_no_window_kwargs())
        proc = subprocess.Popen(cmd, **popen_kwargs)
        assert proc.stdin is not None and proc.stderr is not None

        def emit_frame(yuv_buf: np.ndarray, rmed: np.ndarray, baseline: np.ndarray) -> None:
            band = (rmed - baseline).astype(np.float32)
            band = cv2.GaussianBlur(band.reshape(-1, 1), (1, ky), 0).ravel()
            np.clip(band, -20.0, 20.0, out=band)
            y_plane = yuv_buf[:h, :]
            y_corr = np.clip(y_plane.astype(np.float32) - band[:, None], 0.0, 255.0).astype(np.uint8)
            out_yuv = yuv_buf.copy()
            out_yuv[:h, :] = y_corr
            assert proc is not None and proc.stdin is not None
            proc.stdin.write(out_yuv.tobytes())

        buf: deque[tuple[np.ndarray, np.ndarray]] = deque()
        rmed_sum = np.zeros(h, dtype=np.float64)
        last_full_baseline: np.ndarray | None = None
        written = 0
        leading_flushed = False

        def push_bgr(bgr: np.ndarray) -> None:
            nonlocal leading_flushed, written, last_full_baseline
            yuv = cv2.cvtColor(bgr, cv2.COLOR_BGR2YUV_I420)
            rmed = np.median(yuv[:h, ::col_step], axis=1).astype(np.float32)
            buf.append((yuv, rmed))
            rmed_sum[:] += rmed
            if len(buf) == k:
                baseline = (rmed_sum / float(k)).astype(np.float32)
                last_full_baseline = baseline
                if not leading_flushed:
                    for idx in range(half + 1):
                        emit_frame(buf[idx][0], buf[idx][1], baseline)
                        written += 1
                    leading_flushed = True
                else:
                    emit_frame(buf[half][0], buf[half][1], baseline)
                    written += 1
                _, old_rmed = buf.popleft()
                rmed_sum[:] -= old_rmed

        push_bgr(first_bgr)
        while True:
            ok, frm = cap.read()
            if not ok or frm is None:
                break
            if frm.shape[0] != h or frm.shape[1] != w:
                frm = cv2.resize(frm, (w, h), interpolation=cv2.INTER_AREA)
            push_bgr(frm)
        cap.release()

        # Drain remaining buffered tail frames using the final exact-period k-frame baseline
        if buf:
            baseline = (
                last_full_baseline
                if last_full_baseline is not None
                else (rmed_sum / float(len(buf))).astype(np.float32)
            )
            start_idx = half if leading_flushed else 0
            for idx in range(start_idx, len(buf)):
                emit_frame(buf[idx][0], buf[idx][1], baseline)
                written += 1

        proc.stdin.close()
        err_bytes = proc.stderr.read()
        proc.stderr.close()
        rc = proc.wait(timeout=timeout_sec)
        if rc != 0 or not tmp_out.is_file() or tmp_out.stat().st_size < 1000:
            return {
                "filtered": False,
                "before": metrics,
                "error": err_bytes.decode("utf-8", "replace").strip() or f"ffmpeg_rc_{rc}",
            }
        for _attempt in range(12):
            try:
                cur_st = mp4_path.stat()
            except FileNotFoundError:
                return {"filtered": False, "before": metrics, "skipped": "modified_during_deflicker"}
            if cur_st.st_size != orig_size or cur_st.st_mtime_ns != orig_mtime_ns:
                return {"filtered": False, "before": metrics, "skipped": "modified_during_deflicker"}
            try:
                tmp_out.replace(mp4_path)
                break
            except PermissionError:
                # Clip may be mid-stream to the TV / phone; retry until the reader lets go.
                if _attempt == 11:
                    raise
                time.sleep(2.0)
        return {
            "filtered": True,
            "kFrames": k,
            "framesWritten": written,
            "before": metrics,
        }
    except Exception as exc:
        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
                proc.wait(timeout=5)
            except Exception:
                pass
        return {"filtered": False, "before": metrics, "error": str(exc)}
    finally:
        cap.release()
        tmp_out.unlink(missing_ok=True)


def cluster_motion_bursts(
    samples: list[dict[str, Any]],
    threshold: float = DEFAULT_MOTION_THRESHOLD,
    min_dur_ms: int = 4000,
    merge_gap_ms: int | None = None,
    pad_before_ms: int = 3000,
    pad_after_ms: int = 2000,
    camera: str | None = None,
    resolve_overlap: bool = True,
    min_raw_dur_ms: int | None = None,
) -> list[dict[str, Any]]:
    """Group active motion samples into padded bursts, optionally isolated to one camera and min duration."""
    cam_q = camera.strip().lower() if camera and camera.strip() else None
    base_gap = (3500 if min_dur_ms < 30_000 else 6000) if merge_gap_ms is None else int(merge_gap_ms)
    eff_merge_ms = max(base_gap, 6000) if min_dur_ms >= 30_000 else base_gap
    eff_min_raw = (
        min_raw_dur_ms
        if min_raw_dur_ms is not None
        else (max(4000, min_dur_ms - 10_000) if min_dur_ms >= 30_000 else min_dur_ms)
    )

    by_cam: dict[str, list[dict[str, Any]]] = {}
    for s in samples:
        if cam_q is not None:
            s_cam = str(s.get("camera", "")).strip().lower()
            s_slug = str(s.get("slug", "")).strip().lower()
            if s_cam != cam_q and s_slug != cam_q:
                continue
        if float(s.get("energy", 0.0)) >= threshold:
            by_cam.setdefault(str(s.get("camera", camera or "Rack Cam")), []).append(s)

    cam_bursts: list[dict[str, Any]] = []
    for cam, items in by_cam.items():
        ordered = sorted(items, key=lambda x: int(x["startMs"]))
        groups: list[list[dict[str, Any]]] = []
        for it in ordered:
            if not groups:
                groups.append([it])
                continue
            prev_end = int(groups[-1][-1]["endMs"])
            if int(it["startMs"]) - prev_end <= eff_merge_ms:
                groups[-1].append(it)
            else:
                groups.append([it])

        for grp in groups:
            raw_start = int(grp[0]["startMs"])
            raw_end = int(grp[-1]["endMs"])
            if raw_end - raw_start < eff_min_raw:
                continue
            b_start = max(0, raw_start - pad_before_ms)
            b_end = raw_end + pad_after_ms
            if b_end - b_start < min_dur_ms:
                continue
            energies = [float(x["energy"]) for x in grp]
            mean_e = sum(energies) / max(1, len(energies))
            peak_e = max(energies)
            cam_bursts.append(
                {
                    "id": f"{safe_slug(cam)}_{b_start}",
                    "camera": cam,
                    "startMs": b_start,
                    "endMs": b_end,
                    "rawStartMs": raw_start,
                    "rawEndMs": raw_end,
                    "durationSec": max(1, int(round((b_end - b_start) / 1000.0))),
                    "peakEnergy": round(peak_e, 2),
                    "meanEnergy": round(mean_e, 2),
                    "note": f"Motion peak {peak_e:.1f}" if cam_q or len(by_cam) <= 1 else f"Auto-picked {cam} (motion {peak_e:.1f})",
                }
            )

    if not resolve_overlap or cam_q is not None:
        return sorted(cam_bursts, key=lambda b: int(b["startMs"]))

    cam_bursts.sort(key=lambda b: (int(b["startMs"]), -float(b["meanEnergy"])))
    merged: list[dict[str, Any]] = []
    for b in cam_bursts:
        if not merged:
            merged.append(b)
            continue
        last = merged[-1]
        overlap = min(int(last["endMs"]), int(b["endMs"])) - max(int(last["startMs"]), int(b["startMs"]))
        if overlap > 0:
            if float(b["meanEnergy"]) > float(last["meanEnergy"]):
                merged[-1] = b
        else:
            merged.append(b)
    return merged


def select_camera_for_window(
    samples: list[dict[str, Any]],
    start_ms: int,
    end_ms: int,
    preferred_camera: str | None = None,
    fallback_camera: str = "Rack Cam",
) -> str:
    """Pick explicit `preferred_camera` or the camera with strongest motion inside `[start_ms, end_ms]`."""
    if preferred_camera and preferred_camera.strip():
        return preferred_camera.strip()
    totals: dict[str, list[float]] = {}
    for s in samples:
        s0 = int(s["startMs"])
        s1 = int(s["endMs"])
        if s1 >= start_ms and s0 <= end_ms:
            totals.setdefault(str(s["camera"]), []).append(float(s.get("energy", 0.0)))
    if not totals:
        return fallback_camera
    best_cam = max(totals.items(), key=lambda kv: (sum(kv[1]) / len(kv[1]), max(kv[1])))[0]
    return best_cam or fallback_camera


def select_pr_window(
    bursts: list[dict[str, Any]],
    set_at_ms: int,
    prev_set_at_ms: int | None = None,
) -> tuple[int, int, str | None]:
    """Align a PR completion tap with the preceding active lift burst."""
    floor_ms = prev_set_at_ms if prev_set_at_ms and prev_set_at_ms < set_at_ms else (set_at_ms - 180_000)
    ceiling_ms = set_at_ms + 5000
    candidates = [
        b
        for b in bursts
        if int(b["endMs"]) >= floor_ms and int(b["startMs"]) <= ceiling_ms
    ]
    if candidates:
        before_tap = [b for b in candidates if int(b["endMs"]) <= set_at_ms + 3500]
        picked = before_tap[-1] if before_tap else candidates[-1]
        return int(picked["startMs"]), int(picked["endMs"]), str(picked["camera"])
    fallback_start = max(floor_ms, set_at_ms - 35_000)
    return int(fallback_start), int(set_at_ms + 2000), None


@dataclass
class SegmentInfo:
    path: Path
    start_ms: int
    end_ms: int
    energy: float
    camera: str
    kind: str = ""
    session_id: str = ""


@dataclass
class CameraConfig:
    name: str
    slug: str
    rtsp_url: str = ""
    enabled: bool = True
    motion_threshold: float = DEFAULT_MOTION_THRESHOLD
    roi: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0)
    exclusions: list[Quad] = field(default_factory=list)
    crop: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0)
    rotate: int = 0
    tilt: float = 0.0
    defish: bool = True
    source_slug: str = ""

    def effective_roi(self) -> tuple[float, float, float, float]:
        if self.roi != (0.0, 0.0, 1.0, 1.0):
            return self.roi
        return self.crop

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "slug": self.slug,
            "rtspUrl": self.rtsp_url,
            "enabled": self.enabled,
            "motionThreshold": self.motion_threshold,
            "roi": list(self.roi),
            "exclusions": [[[pt[0], pt[1]] for pt in q] for q in self.exclusions],
            "crop": list(self.crop),
            "rotate": self.rotate,
            "tilt": self.tilt,
            "defish": self.defish,
            "sourceSlug": self.source_slug,
        }


@dataclass
class _LiveChannel:
    slug: str
    cond: threading.Condition = field(default_factory=threading.Condition)
    seq: int = 0
    latest_jpeg: bytes = b""
    latest_ts: float = 0.0
    stop_flag: bool = False
    recent_samples: deque[tuple[int, bytes]] = field(default_factory=lambda: deque(maxlen=16))
    last_sample_ms: int = 0


class LiveStreamHub:
    """Thread-safe per-camera frame broadcaster fed directly by the single RTSP capture worker."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._channels: dict[str, _LiveChannel] = {}

    def stop_all(self) -> None:
        with self._lock:
            slugs = list(self._channels.keys())
        for slug in slugs:
            self.stop_camera(slug)

    def stop_camera(self, slug: str) -> None:
        with self._lock:
            ch = self._channels.pop(slug, None)
        if not ch:
            return
        with ch.cond:
            ch.stop_flag = True
            ch.cond.notify_all()

    def get_channel(self, slug: str) -> _LiveChannel:
        with self._lock:
            ch = self._channels.get(slug)
            if not ch:
                ch = _LiveChannel(slug=slug)
                self._channels[slug] = ch
            return ch

    def publish_frame(self, slug: str, jpg: bytes) -> None:
        ch = self.get_channel(slug)
        now_s = time.time()
        now_ms = int(round(now_s * 1000.0))
        with ch.cond:
            ch.latest_jpeg = jpg
            ch.latest_ts = now_s
            ch.seq += 1
            if (now_ms - ch.last_sample_ms) >= 450:
                ch.recent_samples.append((now_ms, jpg))
                ch.last_sample_ms = now_ms
            ch.cond.notify_all()

    def sample_frames_for_window(
        self,
        slug: str,
        start_ms: int,
        end_ms: int,
        max_frames: int = 4,
    ) -> list[bytes]:
        """Return up to `max_frames` evenly spaced RAM JPEGs captured near `[start_ms, end_ms]`."""
        with self._lock:
            ch = self._channels.get(slug)
        if not ch:
            return []
        lo = int(start_ms) - 600
        hi = int(end_ms) + 600
        with ch.cond:
            cands = [jpg for ts, jpg in ch.recent_samples if lo <= ts <= hi]
        if not cands:
            return []
        limit = max(1, int(max_frames))
        if len(cands) <= limit:
            return cands
        last = len(cands) - 1
        return [cands[int(round((i * last) / (limit - 1)))] for i in range(limit)]

    def recent_frame(self, slug: str, max_age_sec: float = 2.0) -> bytes | None:
        with self._lock:
            ch = self._channels.get(slug)
        if not ch:
            return None
        with ch.cond:
            if ch.latest_jpeg and (time.time() - ch.latest_ts) <= max_age_sec:
                return ch.latest_jpeg
        return None


VALID_CLICKER_ACTIONS = ("check", "record", "voice", "undo", "none")


def _clamp_clicker_int(val: Any, lo: int, hi: int, default: int) -> int:
    try:
        iv = int(round(float(val)))
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, iv))


def _clean_clicker_action(val: Any, default: str) -> str:
    s = str(val or "").strip().lower()
    return s if s in VALID_CLICKER_ACTIONS else default


@dataclass
class ClickerConfig:
    enabled: bool = True
    long_press_ms: int = 300
    multi_tap_ms: int = 280
    sleep_min: int = 30
    ptt_mode: str = "vad_latch"  # "true_ptt" | "vad_latch"
    ptt_tail_ms: int = 150
    single_action: str = "check"
    double_action: str = "record"
    triple_action: str = "undo"
    long_action: str = "voice"

    def normalized(self) -> "ClickerConfig":
        pm_raw = str(self.ptt_mode or "vad_latch").strip().lower()
        pm = "true_ptt" if pm_raw in ("true_ptt", "ptt", "1", "true") else "vad_latch"
        return ClickerConfig(
            enabled=bool(self.enabled),
            long_press_ms=_clamp_clicker_int(self.long_press_ms, 250, 1500, 300),
            multi_tap_ms=_clamp_clicker_int(self.multi_tap_ms, 100, 650, 280),
            sleep_min=_clamp_clicker_int(self.sleep_min, 2, 60, 30),
            ptt_mode=pm,
            ptt_tail_ms=_clamp_clicker_int(self.ptt_tail_ms, 50, 400, 150),
            single_action=_clean_clicker_action(self.single_action, "check"),
            double_action=_clean_clicker_action(self.double_action, "record"),
            triple_action=_clean_clicker_action(self.triple_action, "undo"),
            long_action=_clean_clicker_action(self.long_action, "voice"),
        )

    def to_dict(self) -> dict[str, Any]:
        c = self.normalized()
        return {
            "enabled": c.enabled,
            "longPressMs": c.long_press_ms,
            "multiTapMs": c.multi_tap_ms,
            "sleepMin": c.sleep_min,
            "pttMode": c.ptt_mode,
            "pttTailMs": c.ptt_tail_ms,
            "singleAction": c.single_action,
            "doubleAction": c.double_action,
            "tripleAction": c.triple_action,
            "longAction": c.long_action,
        }

    @classmethod
    def from_dict(cls, raw: Any) -> "ClickerConfig":
        if not isinstance(raw, dict):
            return cls().normalized()
        lp = raw.get("longPressMs", raw.get("long_press_ms", raw.get("holdMs", raw.get("hold_ms", 300))))
        mt = raw.get("multiTapMs", raw.get("multi_tap_ms", raw.get("doubleTapMs", raw.get("double_tap_ms", 280))))
        sm = raw.get("sleepMin", raw.get("sleep_min", 30))
        pm = raw.get("pttMode", raw.get("ptt_mode", "vad_latch"))
        pt = raw.get("pttTailMs", raw.get("ptt_tail_ms", 150))
        return cls(
            enabled=bool(raw.get("enabled", True)),
            long_press_ms=_clamp_clicker_int(lp, 250, 1500, 300),
            multi_tap_ms=_clamp_clicker_int(mt, 100, 650, 280),
            sleep_min=_clamp_clicker_int(sm, 2, 60, 30),
            ptt_mode=str(pm or "vad_latch"),
            ptt_tail_ms=_clamp_clicker_int(pt, 50, 400, 150),
            single_action=_clean_clicker_action(raw.get("singleAction", raw.get("single_action", "check")), "check"),
            double_action=_clean_clicker_action(raw.get("doubleAction", raw.get("double_action", "record")), "record"),
            triple_action=_clean_clicker_action(raw.get("tripleAction", raw.get("triple_action", "undo")), "undo"),
            long_action=_clean_clicker_action(raw.get("longAction", raw.get("long_action", "voice")), "voice"),
        ).normalized()


@dataclass
class WallboardConfig:
    enabled: bool = True
    fire_tv_host: str = ""
    fire_tv_mac: str = ""
    adb_port: int = DEFAULT_ADB_PORT
    display_client: str = "silk"
    custom_component: str = ""
    wallboard_url: str = ""
    wake_on_start: bool = True
    sleep_on_stop: bool = True
    idle_sleep_sec: int = DEFAULT_IDLE_SLEEP_SEC
    suppress_screensaver: bool = True

    @classmethod
    def from_dict(cls, raw: Any) -> "WallboardConfig":
        if not isinstance(raw, dict):
            return cls()
        client = str(raw.get("displayClient", "silk")).strip().lower()
        if client not in ("armory", "silk", "fully", "custom"):
            client = "silk"
        try:
            adb_port = max(1, min(65535, int(raw.get("adbPort", DEFAULT_ADB_PORT))))
        except (TypeError, ValueError):
            adb_port = DEFAULT_ADB_PORT
        try:
            idle_sec = max(60, min(7200, int(raw.get("idleSleepSec", DEFAULT_IDLE_SLEEP_SEC))))
        except (TypeError, ValueError):
            idle_sec = DEFAULT_IDLE_SLEEP_SEC
        return cls(
            enabled=bool(raw.get("enabled", True)),
            fire_tv_host=str(raw.get("fireTvHost", "")).strip(),
            fire_tv_mac=str(raw.get("fireTvMac", "")).strip(),
            adb_port=adb_port,
            display_client=client,
            custom_component=str(raw.get("customComponent", "")).strip(),
            wallboard_url=str(raw.get("wallboardUrl", "")).strip(),
            wake_on_start=bool(raw.get("wakeOnStart", True)),
            sleep_on_stop=bool(raw.get("sleepOnStop", True)),
            idle_sleep_sec=idle_sec,
            suppress_screensaver=bool(raw.get("suppressScreensaver", True)),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "fireTvHost": self.fire_tv_host,
            "fireTvMac": self.fire_tv_mac,
            "adbPort": self.adb_port,
            "displayClient": self.display_client,
            "customComponent": self.custom_component,
            "wallboardUrl": self.wallboard_url,
            "wakeOnStart": self.wake_on_start,
            "sleepOnStop": self.sleep_on_stop,
            "idleSleepSec": self.idle_sleep_sec,
            "suppressScreensaver": self.suppress_screensaver,
        }


def send_wol_magic_packet(
    mac_str: str,
    broadcast_ips: tuple[str, ...] = ("255.255.255.255", "192.168.1.255"),
    port: int = 9,
) -> list[str]:
    """Send UDP Wake-on-LAN magic packets for each valid MAC in a comma/space-separated string."""
    sent: list[str] = []
    tokens = [tok for tok in re.split(r"[\s,;]+", (mac_str or "").strip()) if tok]
    if not tokens:
        return sent
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        ports = (port,) if port != 9 else (9, 7)
        for tok in tokens:
            clean = re.sub(r"[:-]", "", tok).lower()
            if len(clean) != 12 or not re.fullmatch(r"[0-9a-f]{12}", clean):
                continue
            packet = b"\xff" * 6 + bytes.fromhex(clean) * 16
            for bcast in broadcast_ips:
                for p_dst in ports:
                    try:
                        sock.sendto(packet, (bcast, p_dst))
                    except OSError:
                        pass
            sent.append(":".join(clean[i : i + 2] for i in range(0, 12, 2)))
    finally:
        sock.close()
    return sent


NO_DEEP_SLEEP_SHELL = (
    "settings put secure sleep_timeout 0; "
    "settings put system screen_off_timeout 2147460000; "
    "settings put global wifi_sleep_policy 2; "
    "settings put global wifi_wakeup_enabled 1; "
    "dumpsys deviceidle disable"
)


class FireTvAdbController:
    """Manages ADB-over-Wi-Fi wake, Silk/kiosk launch, screensaver suppression, and auto-sleep."""

    def __init__(
        self,
        adb_bin: str | None = None,
        runner: Callable[[list[str], float], tuple[int, str, str]] | None = None,
        settle_sec: float = 0.35,
        wol_sender: Callable[[str], list[str]] | None = None,
        wol_wait_sec: float = 2.0,
        wol_retries: int = 3,
    ) -> None:
        self.adb_bin = adb_bin if adb_bin is not None else resolve_adb_bin()
        self._runner = runner or self._default_runner
        self.settle_sec = max(0.0, float(settle_sec))
        self._wol_sender = wol_sender or send_wol_magic_packet
        self.wol_wait_sec = max(0.0, float(wol_wait_sec))
        self.wol_retries = max(1, int(wol_retries))
        self.state_lock = threading.RLock()
        self.lock = self.state_lock
        self.op_lock = threading.Lock()
        self.adb_state = "unconfigured"
        self.last_model = ""
        self.last_action = ""
        self.last_error = ""
        self.last_wake_ms = 0
        self.last_wake_was_manual = False
        self.standby_since_ms: int | None = None
        self.tv_awake_requested = False
        self.manual_sleep_active = False
        self.pending_sleep_at_ms: int | None = None
        self.pending_sleep_reason = ""
        self._wake_in_flight = False
        self._last_wake_fail_mono = 0.0
        self._sleep_retry_count = 0

    @staticmethod
    def _default_runner(cmd: list[str], timeout: float) -> tuple[int, str, str]:
        try:
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                **_subprocess_no_window_kwargs(),
            )
            return res.returncode, res.stdout or "", res.stderr or ""
        except subprocess.TimeoutExpired:
            return 124, "", f"ADB command timed out after {timeout:.0f}s"
        except Exception as exc:
            return 1, "", str(exc)

    def _run(self, args: list[str], timeout: float = 6.0) -> tuple[int, str, str]:
        if not self.adb_bin:
            return 127, "", "adb.exe not found on OptiPlex"
        return self._runner([self.adb_bin, *args], timeout)

    @staticmethod
    def serial(cfg: WallboardConfig) -> str:
        host = cfg.fire_tv_host.strip()
        if not host:
            return ""
        if ":" in host:
            return host
        return f"{host}:{cfg.adb_port}"

    def _evict_serial(self, serial: str) -> None:
        if not serial:
            return
        self._run(["disconnect", serial], timeout=3.0)
        self._run(["reconnect", "offline"], timeout=3.0)

    def disconnect_serial(self, serial: str) -> None:
        """Close idle ADB TCP socket cleanly so targets entering sleep do not wedge adbd."""
        if serial:
            self._run(["disconnect", serial], timeout=3.0)

    def _probe_tcp_adbd_locked(self, serial: str) -> bool:
        """Detect an awake Fire TV whose adbd slot is wedged (accepts TCP on :5555 then EOFs 0 bytes)."""
        if self._runner != self._default_runner or ":" not in serial:
            return False
        host, _, port_s = serial.rpartition(":")
        try:
            port = int(port_s)
        except ValueError:
            return False
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.settimeout(1.0)
            sock.connect((host, port))
            sock.settimeout(0.5)
            return sock.recv(16) == b""
        except Exception:
            return False
        finally:
            try:
                sock.close()
            except Exception:
                pass

    def apply_no_deep_sleep(self, ser: str, *, disable_screensaver: bool = False) -> tuple[bool, str]:
        """Keep Fire TV display/Wi-Fi out of deep sleep and Android Doze (never resets sleep_timeout)."""
        cmd = NO_DEEP_SLEEP_SHELL
        if disable_screensaver:
            cmd = f"settings put secure screensaver_enabled 0; {cmd}"
        rc, out, err = self._run(["-s", ser, "shell", cmd], timeout=6.0)
        return rc == 0, (err or out or "").strip()

    def _apply_wallboard_tv_settings(self, ser: str, *, suppress_screensaver: bool) -> None:
        """Disable Fire OS home-screen featured video/audio autoplay and lock out deep sleep."""
        cmds = [
            "settings put global com.amazon.tv.settings.featured_item_video_enabled 0",
            "settings put global com.amazon.tv.settings.featured_item_video_volume 0.0",
            NO_DEEP_SLEEP_SHELL,
        ]
        if suppress_screensaver:
            cmds.insert(2, "settings put secure screensaver_enabled 0")
        self._run(["-s", ser, "shell", "; ".join(cmds)], timeout=6.0)

    def _offline_diagnostic_message(self, ser: str, detail: str) -> str:
        if self._probe_tcp_adbd_locked(ser):
            return (
                f"Wallboard TV is awake on LAN ({ser} port open) but adbd is locked on a stale "
                "deep-sleep session — toggle ADB Debugging OFF/ON or reboot the 32\" TV once; "
                "future wakes now auto-disconnect cleanly."
            )
        return f"Fire TV unreachable at {ser}: {detail}"

    def _connect_and_status(self, serial: str, *, reset_offline: bool = False) -> tuple[str, str]:
        if reset_offline:
            self._evict_serial(serial)
        for attempt in range(2):
            rc_c, out_c, err_c = self._run(["connect", serial], timeout=6.0)
            rc_d, out_d, err_d = self._run(["devices"], timeout=5.0)
            combined_c = f"{out_c} {err_c}".strip()
            status: str | None = None
            detail = ""
            for line in out_d.splitlines():
                parts = line.strip().split()
                if len(parts) >= 2 and parts[0] == serial:
                    st = parts[1].lower()
                    if st in ("device", "unauthorized"):
                        return st, combined_c
                    status = "offline"
                    detail = f"{line.strip()} ({combined_c})".strip()
                    break
            if status is None:
                if "failed to authenticate" in combined_c.lower() or "unauthorized" in combined_c.lower():
                    return "unauthorized", combined_c
                status = "offline"
                detail = combined_c or err_d.strip() or out_d.strip() or f"rc={rc_c}/{rc_d}"
            if attempt == 0 and not reset_offline and "already connected" in combined_c.lower():
                self._evict_serial(serial)
                continue
            if rc_c == 124:
                self._evict_serial(serial)
            return status, detail
        return "offline", "ADB connect retry exhausted"

    def connect_and_probe(self, cfg: WallboardConfig) -> dict[str, Any]:
        with self.state_lock:
            ser = self.serial(cfg)
            if not ser:
                self.adb_state = "unconfigured"
                self.last_error = ""
                return {
                    "ok": False,
                    "configured": False,
                    "state": "unconfigured",
                    "serial": "",
                    "model": "",
                    "message": 'Enter the 32" Fire TV IP address first.',
                }
        with self.op_lock:
            st, detail = self._connect_and_status(ser)
            if st == "device":
                try:
                    rc_m, out_m, _ = self._run(["-s", ser, "shell", "getprop", "ro.product.model"], timeout=4.0)
                    model = out_m.strip().splitlines()[0] if rc_m == 0 and out_m.strip() else ""
                    self._apply_wallboard_tv_settings(ser, suppress_screensaver=False)
                finally:
                    self.disconnect_serial(ser)
                with self.state_lock:
                    self.adb_state = "ready"
                    if model:
                        self.last_model = model
                    self.last_error = ""
                    self.last_action = f"probe ({ser})"
                    cur_model = self.last_model
                return {
                    "ok": True,
                    "configured": True,
                    "state": "ready",
                    "serial": ser,
                    "model": cur_model,
                    "message": f"Connected ({cur_model or ser})",
                }
            if st == "unauthorized":
                msg = "Click 'Always allow from this computer' on the 32\" Fire TV screen, then retry."
                with self.state_lock:
                    self.adb_state = "unauthorized"
                    self.last_error = msg
                return {
                    "ok": False,
                    "configured": True,
                    "state": "unauthorized",
                    "serial": ser,
                    "model": "",
                    "message": msg,
                }
            self._evict_serial(ser)
            msg = self._offline_diagnostic_message(ser, detail)
            with self.state_lock:
                self.adb_state = "offline"
                self.last_error = msg
            return {
                "ok": False,
                "configured": True,
                "state": "offline",
                "serial": ser,
                "model": "",
                "message": msg,
            }

    @staticmethod
    def _launch_cmd(cfg: WallboardConfig, wallboard_url: str, ser: str) -> list[str]:
        safe_url = shlex.quote(wallboard_url)
        if cfg.display_client == "armory":
            return [
                "-s", ser, "shell", "am", "start", "-W", "-a", "android.intent.action.VIEW",
                "-d", safe_url, "-n", "com.froriep.armorywallboard/.WallboardActivity",
            ]
        if cfg.display_client == "fully":
            return [
                "-s", ser, "shell", "am", "start", "-a", "android.intent.action.VIEW",
                "-d", safe_url, "-n", "de.ozerov.fully/.MainActivity",
            ]
        if cfg.display_client == "custom":
            comp = cfg.custom_component.strip()
            if comp:
                return [
                    "-s", ser, "shell", "am", "start", "-a", "android.intent.action.VIEW",
                    "-d", safe_url, "-n", shlex.quote(comp),
                ]
            return ["-s", ser, "shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", safe_url]
        return [
            "-s", ser, "shell", "am", "start", "-W", "-a", "android.intent.action.VIEW",
            "-d", safe_url, "-n", "com.amazon.cloud9/.BrowserActivity",
        ]

    def ensure_awake_and_launched(self, cfg: WallboardConfig, wallboard_url: str) -> dict[str, Any]:
        """Wake and launch Wallboard only if it is not already awake with display ON and target app resumed."""
        ser = self.serial(cfg)
        if not cfg.enabled or not ser:
            return self.wake_and_launch(cfg, wallboard_url, force=True)

        expected_pkg = {
            "armory": "com.froriep.armorywallboard",
            "fully": "de.ozerov.fully",
            "silk": "com.amazon.cloud9",
        }.get(cfg.display_client, "")
        if cfg.display_client == "custom":
            expected_pkg = cfg.custom_component.strip().split("/", 1)[0].strip()

        already_ready = False
        with self.op_lock:
            st, _detail = self._connect_and_status(ser)
            if st == "device":
                try:
                    probe_cmd = (
                        "dumpsys power | grep -E 'mWakefulness|Display Power'; "
                        "echo '---ACT---'; "
                        "dumpsys activity activities | grep -E 'mResumedActivity|topResumedActivity'"
                    )
                    rc, out, _ = self._run(["-s", ser, "shell", probe_cmd], timeout=4.5)
                    if rc == 0 and out:
                        pwr_part, _, act_part = out.partition("---ACT---")
                        is_on = "Display Power: state=ON" in pwr_part and "mWakefulness=Awake" in pwr_part
                        pkg_ok = (not expected_pkg) or (expected_pkg in act_part)
                        if is_on and pkg_ok:
                            already_ready = True
                finally:
                    self.disconnect_serial(ser)

        if already_ready:
            now_ms = int(time.time() * 1000)
            with self.state_lock:
                self.pending_sleep_at_ms = None
                self.pending_sleep_reason = ""
                self._sleep_retry_count = 0
                self.manual_sleep_active = False
                self.tv_awake_requested = True
                self.last_wake_ms = now_ms
                self.adb_state = "ready"
                self.last_error = ""
                cur_model = self.last_model
            return {
                "ok": True,
                "alreadyReady": True,
                "switched": False,
                "configured": True,
                "state": "ready",
                "serial": ser,
                "model": cur_model,
                "message": "Wallboard already ON",
            }
        return self.wake_and_launch(cfg, wallboard_url, force=True)

    def wake_and_launch(self, cfg: WallboardConfig, wallboard_url: str, force: bool = False) -> dict[str, Any]:
        with self.state_lock:
            self.pending_sleep_at_ms = None
            self.pending_sleep_reason = ""
            self._sleep_retry_count = 0
            if force:
                self.manual_sleep_active = False
            ser = self.serial(cfg)
            if not cfg.enabled or not ser:
                self.adb_state = "disabled" if not cfg.enabled else "unconfigured"
                self.last_error = ""
                return {
                    "ok": False,
                    "configured": bool(ser),
                    "state": self.adb_state,
                    "serial": ser,
                    "model": self.last_model,
                    "message": "Fire TV IP not configured yet" if not ser else "Wallboard ADB disabled",
                }
            now_ms = int(time.time() * 1000)
            if self.tv_awake_requested and not force and (now_ms - self.last_wake_ms) < 20_000:
                return {
                    "ok": True,
                    "skipped": True,
                    "configured": True,
                    "state": self.adb_state,
                    "serial": ser,
                    "model": self.last_model,
                    "message": "Fire TV wake already active",
                }
            if self._wake_in_flight and not force:
                return {
                    "ok": True,
                    "skipped": True,
                    "configured": True,
                    "state": self.adb_state,
                    "serial": ser,
                    "model": self.last_model,
                    "message": "Fire TV wake already in progress",
                }
            self._wake_in_flight = True

        try:
            with self.op_lock:
                st, detail = self._connect_and_status(ser)
                if st == "offline" and cfg.fire_tv_mac.strip():
                    sent_macs = self._wol_sender(cfg.fire_tv_mac)
                    if sent_macs:
                        for _ in range(self.wol_retries):
                            if self.wol_wait_sec > 0:
                                time.sleep(self.wol_wait_sec)
                            st, detail = self._connect_and_status(ser, reset_offline=True)
                            if st != "offline":
                                break
                if st == "unauthorized":
                    msg = "Click 'Always allow from this computer' on the 32\" Fire TV screen, then retry."
                    with self.state_lock:
                        self.adb_state = "unauthorized"
                        self.last_error = msg
                        self._last_wake_fail_mono = time.monotonic()
                    return {"ok": False, "configured": True, "state": "unauthorized", "serial": ser, "message": msg}
                if st != "device":
                    self._evict_serial(ser)
                    msg = self._offline_diagnostic_message(ser, detail)
                    with self.state_lock:
                        self.adb_state = "offline"
                        self.last_error = msg
                        self._last_wake_fail_mono = time.monotonic()
                    return {"ok": False, "configured": True, "state": "offline", "serial": ser, "message": msg}

                try:
                    rc_w, out_w, err_w = self._run(["-s", ser, "shell", "input", "keyevent", "KEYCODE_WAKEUP"], timeout=5.0)
                    if rc_w != 0:
                        msg = f"Wake keyevent failed: {(err_w or out_w).strip()}"
                        with self.state_lock:
                            self.adb_state = "offline"
                            self.last_error = msg
                            self._last_wake_fail_mono = time.monotonic()
                        return {"ok": False, "configured": True, "state": "offline", "serial": ser, "message": msg}

                    if self.settle_sec > 0:
                        time.sleep(self.settle_sec)

                    self._apply_wallboard_tv_settings(ser, suppress_screensaver=cfg.suppress_screensaver)

                    rc_l, out_l, err_l = self._run(self._launch_cmd(cfg, wallboard_url, ser), timeout=8.0)
                    if cfg.display_client == "silk" and (rc_l != 0 or "Error" in f"{out_l}\n{err_l}"):
                        rc_l, out_l, err_l = self._run(
                            ["-s", ser, "shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", shlex.quote(wallboard_url), "-p", "com.amazon.cloud9"],
                            timeout=8.0,
                        )

                    if rc_l != 0:
                        msg = f"Awoke TV but browser launch failed: {(err_l or out_l).strip()}"
                        with self.state_lock:
                            self.adb_state = "ready"
                            self.last_error = msg
                            self._last_wake_fail_mono = time.monotonic()
                        return {"ok": False, "configured": True, "state": "ready", "serial": ser, "message": msg}

                    with self.state_lock:
                        self.tv_awake_requested = True
                        self.manual_sleep_active = False
                        self.last_wake_ms = int(time.time() * 1000)
                        self.last_wake_was_manual = bool(force)
                        self.standby_since_ms = None
                        self.adb_state = "awake"
                        self.last_action = f"wake -> {cfg.display_client}"
                        self.last_error = ""
                        self._last_wake_fail_mono = 0.0
                        cur_model = self.last_model
                    return {
                        "ok": True,
                        "configured": True,
                        "state": "awake",
                        "serial": ser,
                        "model": cur_model,
                        "message": f"Awoke {cur_model or ser} & opened {cfg.display_client}",
                    }
                finally:
                    self.disconnect_serial(ser)
        finally:
            with self.state_lock:
                self._wake_in_flight = False

    def schedule_sleep(self, cfg: WallboardConfig, delay_sec: float = 0.0, reason: str = "") -> dict[str, Any]:
        if delay_sec <= 0:
            return self.sleep_now(cfg, reason=reason)
        with self.state_lock:
            self.pending_sleep_at_ms = int(time.time() * 1000) + int(delay_sec * 1000)
            self.pending_sleep_reason = reason or "workout_end"
            self._sleep_retry_count = 0
            return {
                "ok": True,
                "scheduledDelaySec": delay_sec,
                "reason": self.pending_sleep_reason,
                "message": f"Sleep scheduled in {int(delay_sec)}s",
            }

    def sleep_now(self, cfg: WallboardConfig, reason: str = "", *, only_if_pending: bool = False) -> dict[str, Any]:
        is_manual_sleep = reason in ("display_off", "manual")
        with self.op_lock:
            with self.state_lock:
                if only_if_pending and self.pending_sleep_at_ms is None and not self.tv_awake_requested:
                    return {
                        "ok": True,
                        "skipped": True,
                        "state": self.adb_state,
                        "serial": self.serial(cfg),
                        "message": "Sleep canceled by active workout",
                    }
                if is_manual_sleep:
                    self.manual_sleep_active = True
                ser = self.serial(cfg)
                if not ser:
                    self.pending_sleep_at_ms = None
                    self.pending_sleep_reason = ""
                    self.tv_awake_requested = False
                    self.last_wake_ms = 0
                    self.last_wake_was_manual = False
                    self.standby_since_ms = None
                    self._sleep_retry_count = 0
                    self.adb_state = "unconfigured"
                    self.last_action = f"sleep skipped ({reason or 'unconfigured'})"
                    return {
                        "ok": False,
                        "configured": False,
                        "state": "unconfigured",
                        "serial": "",
                        "message": "Fire TV IP not configured yet",
                    }
            st, detail = self._connect_and_status(ser)
            if st != "device":
                self._evict_serial(ser)
                msg = self._offline_diagnostic_message(ser, detail) if st == "offline" else f"Sleep failed ({st}): {detail}"
                with self.state_lock:
                    self.adb_state = st
                    self.last_error = msg
                    if reason != "manual" and self._sleep_retry_count < 3:
                        self._sleep_retry_count += 1
                        backoff = (30, 60, 120)[self._sleep_retry_count - 1]
                        self.pending_sleep_at_ms = int(time.time() * 1000) + backoff * 1000
                        self.pending_sleep_reason = reason or "retry_sleep"
                    else:
                        self.pending_sleep_at_ms = None
                        self.pending_sleep_reason = ""
                        self.tv_awake_requested = False
                        self.last_wake_ms = 0
                        self.last_wake_was_manual = False
                        self.standby_since_ms = None
                        self._sleep_retry_count = 0
                return {"ok": False, "configured": True, "state": st, "serial": ser, "message": msg}
            try:
                self.apply_no_deep_sleep(ser, disable_screensaver=False)
                self._run(["-s", ser, "shell", "input", "keyevent", "KEYCODE_SLEEP"], timeout=5.0)
                if self.settle_sec > 0:
                    time.sleep(min(0.25, self.settle_sec))
            finally:
                self.disconnect_serial(ser)
            with self.state_lock:
                self.pending_sleep_at_ms = None
                self.pending_sleep_reason = ""
                self.tv_awake_requested = False
                self.last_wake_ms = 0
                self.last_wake_was_manual = False
                self.standby_since_ms = None
                self._sleep_retry_count = 0
                self.adb_state = "asleep"
                self.last_action = f"sleep ({reason or 'manual'})"
                self.last_error = ""
                cur_model = self.last_model
            return {
                "ok": True,
                "configured": True,
                "state": "asleep",
                "serial": ser,
                "model": cur_model,
                "message": f"Slept {cur_model or ser}",
            }

    def check_timers(
        self,
        cfg: WallboardConfig,
        last_active_push_ms: int,
        workout_active: bool,
        now_ms: int | None = None,
        *,
        last_activity_ms: int | None = None,
        active_no_progress_sec: int | None = None,
        manual_standby_sleep_sec: int = 3600,
        replay_active: bool = False,
        show_armed: bool = False,
    ) -> dict[str, Any] | None:
        cur_ms = now_ms if now_ms is not None else int(time.time() * 1000)
        reason_to_sleep: str | None = None
        with self.state_lock:
            if self.pending_sleep_at_ms is not None and cur_ms >= self.pending_sleep_at_ms:
                if show_armed:
                    # Never sleep Wallboard while a show is armed or actively playing
                    self.pending_sleep_at_ms = None
                    self.pending_sleep_reason = ""
                    self.standby_since_ms = cur_ms
                elif cfg.sleep_on_stop:
                    reason_to_sleep = self.pending_sleep_reason or "workout_end"
                else:
                    self.pending_sleep_at_ms = None
                    self.pending_sleep_reason = ""
            elif show_armed:
                # Hold Wallboard awake throughout armed show standby; restart standby countdown cleanly after disarm
                self.standby_since_ms = cur_ms
            elif self.tv_awake_requested and workout_active:
                self.standby_since_ms = None
                if (
                    cfg.idle_sleep_sec > 0
                    and last_active_push_ms > 0
                    and (cur_ms - max(last_active_push_ms, self.last_wake_ms)) >= cfg.idle_sleep_sec * 1000
                ):
                    reason_to_sleep = "idle_timeout"
                elif cfg.idle_sleep_sec > 0 and last_activity_ms is not None and last_activity_ms > 0:
                    no_prog_sec = max(
                        cfg.idle_sleep_sec,
                        int(active_no_progress_sec if active_no_progress_sec is not None else 1200),
                    )
                    if (cur_ms - max(last_activity_ms, self.last_wake_ms)) >= no_prog_sec * 1000:
                        reason_to_sleep = "workout_no_progress_timeout"
            elif self.tv_awake_requested and not workout_active:
                if replay_active:
                    self.standby_since_ms = cur_ms
                elif cfg.idle_sleep_sec > 0:
                    if self.standby_since_ms is None:
                        self.standby_since_ms = max(self.last_wake_ms, last_active_push_ms) or cur_ms
                    standby_timeout_sec = (
                        max(cfg.idle_sleep_sec, int(manual_standby_sleep_sec))
                        if self.last_wake_was_manual
                        else cfg.idle_sleep_sec
                    )
                    if standby_timeout_sec > 0 and (cur_ms - self.standby_since_ms) >= standby_timeout_sec * 1000:
                        reason_to_sleep = "standby_idle_timeout"
        if reason_to_sleep:
            return self.sleep_now(cfg, reason=reason_to_sleep, only_if_pending=True)
        return None

    def status_dict(self, cfg: WallboardConfig) -> dict[str, Any]:
        with self.lock:
            now_ms = int(time.time() * 1000)
            pending_sec = (
                max(0, int((self.pending_sleep_at_ms - now_ms) / 1000))
                if self.pending_sleep_at_ms is not None
                else 0
            )
            return {
                "adbBinFound": bool(self.adb_bin),
                "adbBin": self.adb_bin or "",
                "adbState": self.adb_state,
                "fireTvHost": cfg.fire_tv_host,
                "fireTvMac": cfg.fire_tv_mac,
                "adbPort": cfg.adb_port,
                "fireTvModel": self.last_model,
                "tvAwake": self.tv_awake_requested,
                "manualSleepActive": self.manual_sleep_active,
                "lastAction": self.last_action,
                "lastError": self.last_error,
                "pendingSleepSec": pending_sec,
            }


class WallboardRelay:
    """Thread-safe OptiPlex mirror of Pixel's live Wallboard state with SSE fan-out."""

    def __init__(
        self,
        root_dir: Path,
        clicker_state_fn: Callable[[int | None], dict[str, Any] | None] | None = None,
    ) -> None:
        self.root_dir = root_dir
        self._clicker_state_fn = clicker_state_fn
        self.cache_html_path = root_dir / "wallboard_cache.html"
        self.standby_cache_path = root_dir / "wallboard_standby.json"
        self.repo_page_ts_path = Path(__file__).resolve().parents[2] / "src" / "wallboard" / "page.ts"
        self.cond = threading.Condition()
        self._file_lock = threading.Lock()
        self.seq = 0
        self.latest_json = ""
        self.mode = "standby"
        self.workout_active = False
        self.last_push_ms = 0
        self.last_active_push_ms = 0
        self.last_meaningful_activity_ms = 0
        self._last_activity_sig = ""
        self.source_url = ""
        self.sse_clients = 0
        self.active_replay: dict[str, Any] | None = None
        self._replay_from_phone: bool = False
        self._dismissed_replay_key: tuple[str, int] | None = None
        self.saved_standby: dict[str, Any] | None = self._load_saved_standby()

    @staticmethod
    def _replay_key(rep: Any) -> tuple[str, int] | None:
        if not isinstance(rep, dict):
            return None
        ident = str(rep.get("url") or rep.get("clip") or "").strip()
        if not ident:
            return None
        return ident, int(rep.get("startedAtMs") or 0)

    def _inject_clicker(self, payload: dict[str, Any], now_ms: int) -> dict[str, Any]:
        if callable(self._clicker_state_fn) and "clicker" not in payload:
            ck = self._clicker_state_fn(now_ms)
            if isinstance(ck, dict):
                payload["clicker"] = ck
        return payload

    def bump_injected_state(self) -> None:
        now_ms = int(time.time() * 1000)
        with self.cond:
            if self.mode != "standby" and self.latest_json:
                try:
                    parsed = json.loads(self.latest_json)
                    if isinstance(parsed, dict):
                        if callable(self._clicker_state_fn):
                            ck = self._clicker_state_fn(now_ms)
                            if isinstance(ck, dict):
                                parsed["clicker"] = ck
                        self.latest_json = json.dumps(parsed, separators=(",", ":")).replace("\r", " ").replace("\n", " ")
                except Exception:
                    pass
            self.seq += 1
            self.cond.notify_all()

    def _load_saved_standby(self) -> dict[str, Any] | None:
        if not self.standby_cache_path.is_file():
            return None
        try:
            obj = json.loads(self.standby_cache_path.read_text(encoding="utf-8"))
        except Exception:
            return None
        if (
            isinstance(obj, dict)
            and isinstance(obj.get("ymd"), str)
            and isinstance(obj.get("todayItems"), list)
        ):
            rec: dict[str, Any] = {
                "ymd": obj["ymd"],
                "weekLabel": str(obj.get("weekLabel") or ""),
                "todayItems": list(obj["todayItems"]),
                "completedItems": list(obj.get("completedItems") or []) if isinstance(obj.get("completedItems"), list) else [],
                "nextUp": dict(obj["nextUp"]) if isinstance(obj.get("nextUp"), dict) else None,
                "upcomingDays": dict(obj["upcomingDays"]) if isinstance(obj.get("upcomingDays"), dict) else {},
            }
            if isinstance(obj.get("isRestDay"), bool):
                rec["isRestDay"] = obj["isRestDay"]
            if isinstance(obj.get("remote"), dict):
                rec["remote"] = dict(obj["remote"])
            return rec
        return None

    def _save_standby_schedule(
        self,
        ymd: str,
        week_label: str,
        today_items: list[Any],
        completed_items: list[Any] | None = None,
        next_up: dict[str, Any] | None = None,
        is_rest_day: bool | None = None,
        upcoming_days: dict[str, Any] | None = None,
        remote_data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        clean_upcoming: dict[str, Any] = {}
        if isinstance(upcoming_days, dict):
            for k, v in upcoming_days.items():
                if isinstance(k, str) and len(k) == 10 and isinstance(v, dict):
                    clean_upcoming[k] = {
                        "weekLabel": str(v.get("weekLabel") or ""),
                        "todayItems": list(v.get("todayItems") or []) if isinstance(v.get("todayItems"), list) else [],
                        "isRestDay": bool(v.get("isRestDay", False)),
                        "nextUp": dict(v["nextUp"]) if isinstance(v.get("nextUp"), dict) else None,
                    }
        rec: dict[str, Any] = {
            "ymd": ymd,
            "weekLabel": week_label,
            "todayItems": list(today_items),
            "completedItems": list(completed_items or []),
            "nextUp": dict(next_up) if isinstance(next_up, dict) else None,
            "upcomingDays": clean_upcoming,
        }
        if isinstance(is_rest_day, bool):
            rec["isRestDay"] = is_rest_day
        if isinstance(remote_data, dict):
            rec["remote"] = dict(remote_data)
        tmp = self.standby_cache_path.with_name(f".{self.standby_cache_path.name}.{uuid.uuid4().hex[:8]}.tmp")
        with self._file_lock:
            try:
                tmp.write_text(json.dumps(rec, indent=2), encoding="utf-8")
                for attempt in range(5):
                    try:
                        tmp.replace(self.standby_cache_path)
                        break
                    except PermissionError:
                        if attempt >= 4:
                            raise
                        time.sleep(0.04)
            finally:
                tmp.unlink(missing_ok=True)
        return rec

    def _raw_html_source(self) -> str:
        repo_html: str | None = None
        if self.repo_page_ts_path.is_file():
            repo_html = extract_wallboard_html_from_ts(self.repo_page_ts_path)
        cache_html: str | None = None
        if self.cache_html_path.is_file():
            try:
                txt = self.cache_html_path.read_text(encoding="utf-8")
                if "<!doctype html" in txt[:200].lower():
                    cache_html = txt
            except Exception:
                pass
        if repo_html:
            return repo_html
        if cache_html:
            return cache_html
        return _load_web_html("fallback_wallboard.html")

    def get_html_version(self) -> str:
        out = inject_wallboard_stage_overlay(self._raw_html_source())
        return hashlib.sha1(out.encode("utf-8", errors="ignore")).hexdigest()[:12]

    def get_html(self) -> str:
        out = inject_wallboard_stage_overlay(self._raw_html_source())
        ver = hashlib.sha1(out.encode("utf-8", errors="ignore")).hexdigest()[:12]
        ver_tag = f'<script>window.__WB_HTML_VER={json.dumps(ver)};</script>'
        idx = out.lower().rfind("</body>")
        if idx >= 0:
            return out[:idx] + ver_tag + out[idx:]
        return out + ver_tag

    def save_uploaded_html(self, html: str) -> bool:
        if not isinstance(html, str) or "<!doctype html" not in html[:200].lower():
            return False
        tmp = self.cache_html_path.with_name(f".{self.cache_html_path.name}.{uuid.uuid4().hex[:8]}.tmp")
        with self._file_lock:
            try:
                tmp.write_text(html, encoding="utf-8")
                for attempt in range(5):
                    try:
                        tmp.replace(self.cache_html_path)
                        break
                    except PermissionError:
                        if attempt >= 4:
                            raise
                        time.sleep(0.04)
            finally:
                tmp.unlink(missing_ok=True)
        return True

    def standby_state_dict(self, now_ms: int | None = None) -> dict[str, Any]:
        ts = now_ms if now_ms is not None else int(time.time() * 1000)
        dt = datetime.fromtimestamp(ts / 1000.0)
        hour12 = dt.strftime("%I").lstrip("0") or "12"
        ymd = dt.strftime("%Y-%m-%d")
        with self.cond:
            saved = dict(self.saved_standby) if self.saved_standby else None
        exact_sync = bool(saved and saved.get("ymd") == ymd)
        upcoming_day: dict[str, Any] | None = None
        if not exact_sync and saved and isinstance(saved.get("upcomingDays"), dict):
            cand = saved["upcomingDays"].get(ymd)
            if isinstance(cand, dict):
                upcoming_day = cand
        synced = bool(exact_sync or upcoming_day is not None)
        if exact_sync and saved:
            wk_lbl = str(saved.get("weekLabel") or "")
            t_items = list(saved.get("todayItems") or [])
            c_items = list(saved.get("completedItems") or [])
            nxt_up = dict(saved["nextUp"]) if isinstance(saved.get("nextUp"), dict) else None
            rest_flag = saved.get("isRestDay") if isinstance(saved.get("isRestDay"), bool) else None
        elif upcoming_day is not None:
            wk_lbl = str(upcoming_day.get("weekLabel") or "")
            t_items = list(upcoming_day.get("todayItems") or [])
            c_items = []
            nxt_up = dict(upcoming_day["nextUp"]) if isinstance(upcoming_day.get("nextUp"), dict) else None
            rest_flag = upcoming_day.get("isRestDay") if isinstance(upcoming_day.get("isRestDay"), bool) else None
        else:
            wk_lbl = ""
            t_items = []
            c_items = []
            nxt_up = None
            rest_flag = None
        payload = {
            "ts": ts,
            "htmlVersion": self.get_html_version(),
            "mode": "standby",
            "hr": {
                "bpm": 0,
                "fresh": False,
                "zone": 0,
                "pctMax": 0,
                "readyLimitBpm": 130,
                "drop60": 0,
                "readiness": "idle",
            },
            "voice": {
                "enabled": False,
                "listening": False,
                "armed": False,
                "wakeWord": "armory",
                "banner": None,
            },
            "standby": {
                "ymd": ymd,
                "dateLabel": dt.strftime("%a, %b ") + str(dt.day),
                "timeLabel": f"{hour12}:{dt.strftime('%M %p')}",
                "weekLabel": wk_lbl,
                "todayItems": t_items,
                "completedItems": c_items,
                "nextUp": nxt_up,
                **({"isRestDay": bool(rest_flag)} if isinstance(rest_flag, bool) else {}),
                "scheduleSynced": synced,
            },
            **(
                {"remote": dict(saved["remote"])}
                if exact_sync and saved and isinstance(saved.get("remote"), dict)
                else (
                    {"remote": {"todayStrength": [], "routines": list(saved["remote"].get("routines") or [])}}
                    if saved and isinstance(saved.get("remote"), dict)
                    else {}
                )
            ),
            **(
                {"replay": dict(self.active_replay)}
                if isinstance(self.active_replay, dict)
                and (now_ms - int(self.active_replay.get("startedAtMs") or 0)) < 600_000
                else {}
            ),
        }
        return self._inject_clicker(payload, ts)

    def current_state_json(self, stale_ms: int = 900_000) -> str:
        with self.cond:
            now_ms = int(time.time() * 1000)
            if (
                self.mode != "standby"
                and self.latest_json
                and self.last_push_ms > 0
                and (now_ms - self.last_push_ms) <= stale_ms
            ):
                if callable(self._clicker_state_fn):
                    try:
                        parsed = json.loads(self.latest_json)
                        if isinstance(parsed, dict):
                            ck = self._clicker_state_fn(now_ms)
                            if isinstance(ck, dict):
                                parsed["clicker"] = ck
                            return json.dumps(parsed, separators=(",", ":")).replace("\r", " ").replace("\n", " ")
                    except Exception:
                        pass
                return self.latest_json
        return json.dumps(self.standby_state_dict(now_ms), separators=(",", ":"))

    @staticmethod
    def _meaningful_activity_sig(payload: dict[str, Any]) -> tuple[str, bool]:
        """Return `(progress_signature, live_signal_active)` ignoring passive clock/poll fields."""
        hr = payload.get("hr") if isinstance(payload.get("hr"), dict) else {}
        cam = payload.get("camera") if isinstance(payload.get("camera"), dict) else {}
        voice = payload.get("voice") if isinstance(payload.get("voice"), dict) else {}
        mode = str(payload.get("mode") or "standby")
        lift = payload.get("lift") if isinstance(payload.get("lift"), dict) else {}
        cardio = payload.get("cardio") if isinstance(payload.get("cardio"), dict) else {}
        rep = payload.get("replay") if isinstance(payload.get("replay"), dict) else {}

        hr_live = bool(hr.get("fresh") and int(hr.get("bpm") or 0) > 0)
        cam_live = bool(cam.get("recording") or cam.get("saving"))
        voice_armed = bool(voice.get("armed"))
        rest_active = bool((lift.get("rest") or {}).get("active")) if isinstance(lift.get("rest"), dict) else False
        hold_active = bool((lift.get("hold") or {}).get("active")) if isinstance(lift.get("hold"), dict) else False
        always_active = hr_live or cam_live or voice_armed or (mode == "lift" and (rest_active or hold_active))

        sig_obj: dict[str, Any] = {"mode": mode}
        if mode == "cardio" and cardio:
            sig_obj["cardio"] = {
                "title": cardio.get("title"),
                "phase": cardio.get("phase"),
                "paused": cardio.get("paused"),
                "elapsedSec": cardio.get("elapsedSec"),
                "watts": cardio.get("watts"),
                "rpm": cardio.get("rpm"),
                "speedMph": cardio.get("speedMph"),
                "distMi": cardio.get("distMi"),
                "kcal": cardio.get("kcal"),
                "repText": cardio.get("repText"),
            }
        elif mode == "lift" and lift:
            cur = lift.get("current") if isinstance(lift.get("current"), dict) else {}
            stage = lift.get("stage") if isinstance(lift.get("stage"), dict) else {}
            stations_sig = []
            for st in stage.get("stations") or []:
                if not isinstance(st, dict):
                    continue
                stations_sig.append(
                    [
                        st.get("label"),
                        bool(st.get("isActive")),
                        [
                            [x.get("state"), x.get("weightVal"), x.get("repsVal"), x.get("rpeText"), bool(x.get("targeted"))]
                            for x in (st.get("sets") or [])
                            if isinstance(x, dict)
                        ],
                    ]
                )
            sig_obj["lift"] = {
                "title": lift.get("title"),
                "started": bool(lift.get("started")),
                "paused": bool(lift.get("paused")),
                "setsDone": lift.get("setsDone"),
                "setsTotal": lift.get("setsTotal"),
                "volumeText": lift.get("volumeText"),
                "current": {
                    "label": cur.get("label"),
                    "exName": cur.get("exName"),
                    "setNumber": cur.get("setNumber"),
                    "weightText": cur.get("weightText"),
                    "repsText": cur.get("repsText"),
                    "sets": cur.get("sets"),
                }
                if cur
                else None,
                "stageSets": stations_sig,
            }
        banner = voice.get("banner") if isinstance(voice.get("banner"), dict) else {}
        if banner.get("atMs"):
            sig_obj["voiceBannerAt"] = banner.get("atMs")
        if rep:
            cmp_obj = rep.get("compare") if isinstance(rep.get("compare"), dict) else {}
            sig_obj["replay"] = [rep.get("id"), rep.get("startedAtMs"), cmp_obj.get("rev")]
        return json.dumps(sig_obj, sort_keys=True, separators=(",", ":")), always_active

    def touch_meaningful_activity(self, now_ms: int | None = None) -> None:
        cur_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
        with self.cond:
            self.last_meaningful_activity_ms = cur_ms

    def update_state(
        self,
        state_obj: dict[str, Any] | None,
        workout_active: bool,
        source_url: str = "",
        *,
        _from_set_replay: bool = False,
    ) -> None:
        now_ms = int(time.time() * 1000)
        payload = dict(state_obj) if isinstance(state_obj, dict) else self.standby_state_dict(now_ms)
        payload["htmlVersion"] = self.get_html_version()
        self._inject_clicker(payload, now_ms)
        saved_rec: dict[str, Any] | None = None
        if payload.get("mode") == "standby" and isinstance(payload.get("standby"), dict):
            sb = dict(payload["standby"])
            if sb.get("scheduleSynced") is not False:
                ymd = datetime.fromtimestamp(now_ms / 1000.0).strftime("%Y-%m-%d")
                existing_up = (self.saved_standby or {}).get("upcomingDays") if isinstance(self.saved_standby, dict) else {}
                existing_remote = (self.saved_standby or {}).get("remote") if isinstance(self.saved_standby, dict) else None
                up_in = sb.get("upcomingDays") if isinstance(sb.get("upcomingDays"), dict) else existing_up
                remote_in = payload.get("remote") if isinstance(payload.get("remote"), dict) else existing_remote
                saved_rec = self._save_standby_schedule(
                    ymd,
                    str(sb.get("weekLabel") or ""),
                    list(sb.get("todayItems") or []),
                    list(sb.get("completedItems") or []) if isinstance(sb.get("completedItems"), list) else [],
                    dict(sb["nextUp"]) if isinstance(sb.get("nextUp"), dict) else None,
                    sb.get("isRestDay") if isinstance(sb.get("isRestDay"), bool) else None,
                    up_in if isinstance(up_in, dict) else None,
                    remote_in if isinstance(remote_in, dict) else None,
                )
                sb["ymd"] = ymd
                sb["scheduleSynced"] = True
                sb.pop("upcomingDays", None)
                payload["standby"] = sb
        with self.cond:
            if not _from_set_replay:
                incoming_rep = payload.get("replay")
                rep_key = self._replay_key(incoming_rep)
                if rep_key is not None:
                    if self._dismissed_replay_key is not None and rep_key == self._dismissed_replay_key:
                        payload.pop("replay", None)
                        self.active_replay = None
                        self._replay_from_phone = False
                    else:
                        rep_copy = dict(incoming_rep)
                        if not rep_copy.get("startedAtMs"):
                            rep_copy["startedAtMs"] = now_ms
                        payload["replay"] = rep_copy
                        self.active_replay = dict(rep_copy)
                        self._replay_from_phone = True
                        self._dismissed_replay_key = None
                else:
                    if self._replay_from_phone:
                        self.active_replay = None
                        self._replay_from_phone = False
                        self._dismissed_replay_key = None
                    elif (
                        isinstance(self.active_replay, dict)
                        and (now_ms - int(self.active_replay.get("startedAtMs") or 0)) < 600_000
                    ):
                        payload["replay"] = dict(self.active_replay)
            compact = json.dumps(payload, separators=(",", ":")).replace("\r", " ").replace("\n", " ")
            if saved_rec is not None:
                self.saved_standby = saved_rec
            prev_workout_active = bool(self.workout_active)
            self.latest_json = compact
            self.workout_active = bool(workout_active)
            self.mode = str(payload.get("mode") or ("lift" if workout_active else "standby"))
            self.last_push_ms = now_ms
            if workout_active:
                self.last_active_push_ms = now_ms
                act_sig, live_now = self._meaningful_activity_sig(payload)
                if (
                    live_now
                    or not prev_workout_active
                    or act_sig != self._last_activity_sig
                    or self.last_meaningful_activity_ms <= 0
                ):
                    self.last_meaningful_activity_ms = now_ms
                    self._last_activity_sig = act_sig
            else:
                self._last_activity_sig = ""
            if source_url and source_url.strip():
                self.source_url = source_url.strip().rstrip("/")
            self.seq += 1
            self.cond.notify_all()

    def has_active_replay(self) -> bool:
        now_ms = int(time.time() * 1000)
        with self.cond:
            return bool(
                isinstance(self.active_replay, dict)
                and (now_ms - int(self.active_replay.get("startedAtMs") or 0)) < 600_000
            )

    def set_replay(self, replay_obj: dict[str, Any] | None, *, dismiss: bool = False) -> dict[str, Any] | None:
        now_ms = int(time.time() * 1000)
        with self.cond:
            cur_raw = self.latest_json
            was_active = bool(self.workout_active)
            was_mode = self.mode
            source_url = self.source_url
            if replay_obj is None:
                if dismiss and isinstance(self.active_replay, dict):
                    self._dismissed_replay_key = self._replay_key(self.active_replay)
                elif not dismiss:
                    self._dismissed_replay_key = None
                self.active_replay = None
                self._replay_from_phone = False
                rep_copy: dict[str, Any] | None = None
            else:
                rep_copy = dict(replay_obj)
                if not rep_copy.get("startedAtMs"):
                    rep_copy["startedAtMs"] = now_ms
                self.active_replay = dict(rep_copy)
                self._replay_from_phone = False
                self._dismissed_replay_key = None
        payload: dict[str, Any]
        try:
            parsed = json.loads(cur_raw) if cur_raw else None
            payload = dict(parsed) if isinstance(parsed, dict) else self.standby_state_dict(now_ms)
        except Exception:
            payload = self.standby_state_dict(now_ms)
        if rep_copy is None:
            payload.pop("replay", None)
        else:
            payload["replay"] = dict(rep_copy)
        if not payload.get("mode"):
            payload["mode"] = was_mode or ("lift" if was_active else "standby")
        self.update_state(payload, workout_active=was_active, source_url=source_url, _from_set_replay=True)
        if rep_copy is not None:
            self.touch_meaningful_activity(now_ms)
        return payload.get("replay")

    def mark_active_wake(self, state_obj: dict[str, Any] | None = None, source_url: str = "") -> None:
        now_ms = int(time.time() * 1000)
        if isinstance(state_obj, dict):
            self.update_state(state_obj, workout_active=True, source_url=source_url)
            self.touch_meaningful_activity(now_ms)
            return
        with self.cond:
            self.workout_active = True
            self.last_push_ms = now_ms
            self.last_active_push_ms = now_ms
            self.last_meaningful_activity_ms = now_ms
            if source_url and source_url.strip():
                self.source_url = source_url.strip().rstrip("/")

    def clear_stale_active(self, idle_sleep_sec: int, now_ms: int | None = None, *, force: bool = False) -> bool:
        cur_ms = int(time.time() * 1000) if now_ms is None else now_ms
        stale_ms = max(60, int(idle_sleep_sec or DEFAULT_IDLE_SLEEP_SEC)) * 1000
        with self.cond:
            if not self.workout_active:
                return False
            if not force and self.last_active_push_ms > 0 and (cur_ms - self.last_active_push_ms) < stale_ms:
                return False
            standby_payload = self.standby_state_dict(cur_ms)
            self.latest_json = json.dumps(standby_payload, separators=(",", ":")).replace("\r", " ").replace("\n", " ")
            self.workout_active = False
            self.mode = "standby"
            self.last_active_push_ms = 0
            self._last_activity_sig = ""
            self.seq += 1
            self.cond.notify_all()
            return True

    def status_dict(self) -> dict[str, Any]:
        with self.cond:
            return {
                "clients": self.sse_clients,
                "mode": self.mode,
                "workoutActive": self.workout_active,
                "lastPushMs": self.last_push_ms,
                "lastActivePushMs": self.last_active_push_ms,
                "lastMeaningfulActivityMs": self.last_meaningful_activity_ms,
            }


WAKE_STUDIO_CATALOG: tuple[dict[str, str], ...] = (
    {"phrase": "hey jarvis", "slug": "hey_jarvis", "label": "Hey Jarvis", "kind": "stock"},
)
_WAKE_CLIP_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,80}\.wav$", re.IGNORECASE)


class WakeWordTrainerManager:
    """Manages Dave's personal S330 wake-word recordings and custom openWakeWord ONNX training."""

    def __init__(self, root_dir: Path, busy_check_fn: Callable[[], bool] | None = None) -> None:
        self.root = Path(root_dir)
        self.models_dir = self.root / "models" / "openwakeword"
        self.train_root = self.root / "oww_training"
        self._busy_check_fn = busy_check_fn
        self.lock = threading.Lock()
        self._running = False
        self._phrase = ""
        self._slug = ""
        self._stage = "Idle"
        self._progress_pct = 0
        self._started_ms = 0
        self._finished_ms = 0
        self._exit_code: int | None = None
        self._error: str | None = None
        self._logs: deque[str] = deque(maxlen=80)

    @staticmethod
    def resolve_entry(phrase_or_slug: str) -> dict[str, str] | None:
        q = re.sub(r"\s+", " ", str(phrase_or_slug or "").strip().lower())
        q_slug = wake_phrase_slug(q) if q else ""
        for item in WAKE_STUDIO_CATALOG:
            if q == item["phrase"] or q_slug == item["slug"]:
                return dict(item)
        return None

    @staticmethod
    def _clip_info(slug: str, wav_path: Path) -> dict[str, Any]:
        dur = 0.0
        try:
            with wave.open(str(wav_path), "rb") as wf:
                sr = max(1, int(wf.getframerate() or 16000))
                dur = round(float(wf.getnframes()) / float(sr), 2)
        except Exception:
            pass
        try:
            st = wav_path.stat()
            size_b = int(st.st_size)
            ts_ms = int(st.st_mtime * 1000)
        except OSError:
            size_b = 0
            ts_ms = 0
        return {
            "name": wav_path.name,
            "durationSec": dur,
            "sizeBytes": size_b,
            "tsMs": ts_ms,
            "url": f"/api/voice/wake-studio/clip/{slug}/{urllib.parse.quote(wav_path.name)}",
        }

    def user_dir_for(self, slug: str) -> Path:
        return self.train_root / slug / "user_positives"

    def studio_state(self, voice_svc: RoomVoiceService) -> dict[str, Any]:
        words: list[dict[str, Any]] = []
        active_phrase = str(voice_svc.cfg.wake_word or "").strip().lower()
        for item in WAKE_STUDIO_CATALOG:
            slug = item["slug"]
            onnx_p = self.models_dir / f"{slug}_v0.1.onnx"
            stock_p = self.models_dir / f"{slug}_v0.1.stock.onnx"
            tdir = self.train_root / slug
            udir = tdir / "user_positives"
            clips: list[dict[str, Any]] = []
            if udir.is_dir():
                wavs = sorted(
                    [p for p in udir.iterdir() if p.is_file() and _WAKE_CLIP_NAME_RE.match(p.name)],
                    key=lambda p: (p.stat().st_mtime, p.name),
                    reverse=True,
                )
                clips = [self._clip_info(slug, p) for p in wavs]
            metrics: dict[str, Any] | None = None
            mp = tdir / "metrics.json"
            if mp.is_file():
                try:
                    metrics = json.loads(mp.read_text(encoding="utf-8"))
                except Exception:
                    metrics = None
            words.append({
                **item,
                "active": active_phrase == item["phrase"],
                "modelExists": onnx_p.is_file(),
                "modelSizeKb": round(onnx_p.stat().st_size / 1024.0, 1) if onnx_p.is_file() else 0.0,
                "hasStockBackup": stock_p.is_file(),
                "synthCached": (tdir / "synth_pos_features.npy").is_file(),
                "clipCount": len(clips),
                "clips": clips,
                "metrics": metrics,
            })

        with self.lock:
            training = {
                "running": bool(self._running),
                "phrase": self._phrase,
                "slug": self._slug,
                "stage": self._stage,
                "progressPct": int(self._progress_pct),
                "startedMs": int(self._started_ms),
                "finishedMs": int(self._finished_ms),
                "exitCode": self._exit_code,
                "error": self._error,
                "logs": list(self._logs),
            }

        return {
            "activePhrase": active_phrase,
            "wakeEngine": voice_svc.cfg.wake_engine,
            "owwReady": bool(voice_svc._oww_spotter is not None and getattr(voice_svc._oww_spotter, "ready", False)),
            "enrollment": voice_svc.wake_enrollment_status(),
            "training": training,
            "words": words,
        }

    def delete_clip(self, slug: str, filename: str) -> bool:
        entry = self.resolve_entry(slug)
        if entry is None or not _WAKE_CLIP_NAME_RE.match(str(filename or "")):
            return False
        target = self.user_dir_for(entry["slug"]) / Path(filename).name
        if not target.is_file():
            return False
        target.unlink()
        return True

    def clear_clips(self, slug: str) -> int:
        entry = self.resolve_entry(slug)
        if entry is None:
            return 0
        udir = self.user_dir_for(entry["slug"])
        if not udir.is_dir():
            return 0
        removed = 0
        for p in list(udir.iterdir()):
            if p.is_file() and _WAKE_CLIP_NAME_RE.match(p.name):
                try:
                    p.unlink()
                    removed += 1
                except OSError:
                    pass
        return removed

    def restore_stock(self, phrase_or_slug: str, voice_svc: RoomVoiceService | None = None) -> tuple[bool, str]:
        entry = self.resolve_entry(phrase_or_slug)
        if entry is None:
            return False, "Unknown wake word"
        slug = entry["slug"]
        stock_p = self.models_dir / f"{slug}_v0.1.stock.onnx"
        onnx_p = self.models_dir / f"{slug}_v0.1.onnx"
        if not stock_p.is_file():
            return False, "No stock backup found"
        shutil.copy2(stock_p, onnx_p)
        if voice_svc is not None and str(voice_svc.cfg.wake_word or "").strip().lower() == entry["phrase"]:
            voice_svc.reload_oww_model(entry["phrase"])
        return True, f"Restored stock {entry['label']}"

    def start_training(
        self,
        phrase_or_slug: str,
        *,
        force_full: bool = False,
        voice_svc: RoomVoiceService | None = None,
    ) -> tuple[bool, str]:
        entry = self.resolve_entry(phrase_or_slug)
        if entry is None:
            return False, "Unsupported wake word"
        if callable(self._busy_check_fn):
            try:
                if self._busy_check_fn():
                    return False, "Finish active workout/recording before training ONNX"
            except Exception:
                pass
        if voice_svc is not None:
            voice_svc.stop_wake_enrollment()
        phrase = entry["phrase"]
        slug = entry["slug"]
        synth_cached = (self.train_root / slug / "synth_pos_features.npy").is_file()
        retrain_only = bool(synth_cached and not force_full)

        with self.lock:
            if self._running:
                return False, f"Already training '{self._phrase}'"
            self._running = True
            self._phrase = phrase
            self._slug = slug
            self._stage = "Retraining ONNX w/ your clips…" if retrain_only else "Synthesizing dataset & training…"
            self._progress_pct = 5
            self._started_ms = int(time.time() * 1000)
            self._finished_ms = 0
            self._exit_code = None
            self._error = None
            self._logs.clear()

        if slug == "hey_jarvis":
            onnx_p = self.models_dir / "hey_jarvis_v0.1.onnx"
            stock_p = self.models_dir / "hey_jarvis_v0.1.stock.onnx"
            if onnx_p.is_file() and not stock_p.is_file():
                try:
                    self.models_dir.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(onnx_p, stock_p)
                except OSError:
                    pass

        threading.Thread(
            target=self._run_worker,
            args=(phrase, slug, retrain_only, voice_svc),
            name=f"armory-oww-train-{slug}",
            daemon=True,
        ).start()
        return True, f"Training started for {entry['label']}"

    def _run_worker(
        self,
        phrase: str,
        slug: str,
        retrain_only: bool,
        voice_svc: RoomVoiceService | None,
    ) -> None:
        script_p = Path(__file__).resolve().parent / "train_wake_word.py"
        cmd = [sys.executable, str(script_p), "--phrase", phrase]
        if retrain_only:
            cmd.append("--retrain-only")
        env = {**os.environ, "PYTHONUNBUFFERED": "1"}
        rc = 1
        err_msg: str | None = None
        try:
            popen_kwargs = _subprocess_priority_kwargs("below_normal")
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                **popen_kwargs,
            )
            assert proc.stdout is not None
            for raw_line in proc.stdout:
                line = raw_line.rstrip("\r\n")
                if not line:
                    continue
                with self.lock:
                    self._logs.append(line)
                    if "[1/4]" in line:
                        self._stage, self._progress_pct = "Loading Kokoro voices…", 10
                    elif "[2/4]" in line:
                        self._stage, self._progress_pct = "Mining gym music backgrounds…", 20
                    elif "[3/4]" in line:
                        self._stage, self._progress_pct = "Synthesizing speakers & confusables…", 32
                    elif "[4/4]" in line:
                        self._stage, self._progress_pct = "Extracting ONNX embeddings…", 48
                    elif line.startswith("Training "):
                        self._stage, self._progress_pct = "Training wake MLP…", 55
                    elif "step " in line and "/" in line:
                        m_st = re.search(r"step\s+(\d+)/(\d+)", line)
                        if m_st:
                            cur_s = int(m_st.group(1))
                            tot_s = max(1, int(m_st.group(2)))
                            self._stage = f"Training MLP ({cur_s}/{tot_s})"
                            self._progress_pct = min(90, 55 + int(35.0 * cur_s / tot_s))
                    elif "Exported ONNX:" in line:
                        self._stage, self._progress_pct = "Exported ONNX model", 92
                    elif "BLIND GYM STRESS TEST" in line:
                        self._stage, self._progress_pct = "Running blind gym rock stress test…", 96
            rc = proc.wait()
            if rc != 0:
                err_msg = f"Trainer exited with code {rc}"
        except Exception as exc:
            err_msg = str(exc)
            with self.lock:
                self._logs.append(f"ERROR: {err_msg}")

        if rc == 0 and voice_svc is not None:
            if str(voice_svc.cfg.wake_word or "").strip().lower() == phrase:
                voice_svc.reload_oww_model(phrase)

        with self.lock:
            self._running = False
            self._finished_ms = int(time.time() * 1000)
            self._exit_code = int(rc)
            self._error = err_msg
            if rc == 0:
                self._stage = "Complete — ONNX deployed!"
                self._progress_pct = 100
            else:
                self._stage = f"Failed (code {rc})"


_ROAMING_DB_RE = re.compile(
    r"\b(?:db|dumbbell|rear\s+delt|lateral\s+raise|front\s+raise|hammer\s+curl|arnold\s+press|concentration\s+curl|kickback|goblet)\b",
    re.I,
)
_FIXED_STATION_RE = re.compile(
    r"\b(?:machine|cable|barbell|smith|pulldown|pushdown)\b",
    re.I,
)


def is_roaming_db_exercise(ex_name: str) -> bool:
    """True for free-standing/bench DB lifts whose bench position can drift toward Rack Cam's right border."""
    name = str(ex_name or "").strip()
    if not name or _FIXED_STATION_RE.search(name):
        return False
    return bool(_ROAMING_DB_RE.search(name))


def measure_rack_right_border_spill(
    seg_paths: Sequence[Path],
    rack_crop: Sequence[float],
    wide_crop: Sequence[float],
    *,
    n_samples: int = 16,
) -> dict[str, Any]:
    """Detect sustained lifter motion slicing across Rack Cam's 100% right edge into Smith Wide (~30 ms).

    Requires connected motion simultaneously straddling inside the right seam (`[rx1-6%, rx1]`) and
    spilling immediately outside (`[rx1, rx1+11%]`) across >= 40% of active frames so isolated passersby
    never trigger false switches.
    """
    rx0 = float(rack_crop[0]) if len(rack_crop) >= 4 else 0.312
    rx1 = float(rack_crop[2]) if len(rack_crop) >= 4 else 0.78
    wx1 = float(wide_crop[2]) if len(wide_crop) >= 4 else 0.9316
    empty = {
        "ok": False,
        "frames": 0,
        "activeFrames": 0,
        "connectedFrac": 0.0,
        "spillRatio": 0.0,
        "medSeamIn": 0.0,
        "medSpillOut": 0.0,
        "shouldFallback": False,
    }
    paths = [p for p in seg_paths if p.exists()]
    if not paths or wx1 <= rx1 + 0.04:
        return empty

    frames: list[np.ndarray] = []
    if len(paths) >= 4:
        idxs = np.linspace(0, len(paths) - 1, min(int(n_samples), len(paths))).astype(int)
        for i in idxs:
            cap = cv2.VideoCapture(str(paths[int(i)]))
            ok, fr = cap.read()
            cap.release()
            if ok and fr is not None:
                small = cv2.resize(fr, (160, 90), interpolation=cv2.INTER_AREA)
                frames.append(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).astype(np.float32))
    else:
        for p in paths:
            cap = cv2.VideoCapture(str(p))
            if not cap.isOpened():
                continue
            total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            want = max(2, int(n_samples) // len(paths))
            if total > want:
                for fi in np.linspace(0, total - 1, want).astype(int):
                    cap.set(cv2.CAP_PROP_POS_FRAMES, int(fi))
                    ok, fr = cap.read()
                    if ok and fr is not None:
                        small = cv2.resize(fr, (160, 90), interpolation=cv2.INTER_AREA)
                        frames.append(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).astype(np.float32))
            else:
                while len(frames) < n_samples:
                    ok, fr = cap.read()
                    if not ok or fr is None:
                        break
                    small = cv2.resize(fr, (160, 90), interpolation=cv2.INTER_AREA)
                    frames.append(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).astype(np.float32))
            cap.release()

    if len(frames) < 4:
        return {**empty, "frames": len(frames)}

    arr = np.stack(frames, axis=0)
    d = np.abs(np.diff(arr, axis=0))[:, 16:86, :]
    m = (d > 10.0).astype(np.float32)

    x_start = max(0, min(156, int(round(rx0 * 160))))
    x_border = max(x_start + 4, min(158, int(round(rx1 * 160))))
    x_seam_in = max(x_start, x_border - max(4, int(round(0.06 * 160))))
    x_spill_end = max(x_border + 2, min(160, int(round(min(wx1, rx1 + 0.11) * 160))))

    rack_px = m[:, :, x_start:x_border].sum(axis=(1, 2))
    seam_in_px = m[:, :, x_seam_in:x_border].sum(axis=(1, 2))
    spill_out_px = m[:, :, x_border:x_spill_end].sum(axis=(1, 2))
    tot_px = rack_px + spill_out_px
    active = tot_px >= 25.0
    n_act = int(active.sum())
    if n_act == 0:
        return {**empty, "ok": True, "frames": len(frames)}

    connected = (
        active
        & (seam_in_px >= 8.0)
        & (spill_out_px >= 12.0)
        & ((spill_out_px / np.maximum(1.0, tot_px)) >= 0.08)
    )
    conn_frac = float(connected.sum() / n_act)
    spill_ratio = float(spill_out_px[active].sum() / np.maximum(1.0, tot_px[active].sum()))
    med_seam = float(np.median(seam_in_px[active]))
    med_spill = float(np.median(spill_out_px[active]))
    should_fb = bool(n_act >= 4 and conn_frac >= 0.40 and spill_ratio >= 0.075 and med_spill >= 25.0)
    return {
        "ok": True,
        "frames": len(frames),
        "activeFrames": n_act,
        "connectedFrac": round(conn_frac, 3),
        "spillRatio": round(spill_ratio, 3),
        "medSeamIn": round(med_seam, 1),
        "medSpillOut": round(med_spill, 1),
        "shouldFallback": should_fb,
    }




class ArmoryCamService:
    """Core DVR manager: config persistence, FFmpeg RTSP ring capture, motion indexing & clip cutting."""

    def __init__(
        self,
        root_dir: Path | None = None,
        adb_controller: FireTvAdbController | None = None,
        drive_backup_dir: str | Path | None = None,
        ntfy_topic: str | None = None,
        voice_autostart: bool | None = None,
        share_publish_enabled: bool = True,
        share_public_base_url: str | None = None,
        tailscale_status_fn: Callable[[], dict[str, Any] | None] | None = None,
    ) -> None:
        self.root = (root_dir or default_root_dir()).resolve()
        self.ring_root = self.root / "ring"
        self.tapes_root = self.root / "tapes"
        self.clips_root = self.root / "clips"
        self.previews_root = self.root / "previews"
        self.thumbs_root = self.root / "thumbs"
        self.shares_root = self.root / "shares"
        self._share_publish_lock = threading.Lock()
        self._share_publish_enabled = bool(share_publish_enabled)
        self._share_public_base_url = (share_public_base_url or SHARE_PUBLIC_BASE_URL).rstrip("/")
        self._share_jobs: dict[str, dict[str, Any]] = {}
        self._share_jobs_lock = threading.Lock()
        self._rep_window_cache: dict[tuple[Any, ...], dict[str, Any]] = {}
        self._rep_window_lock = threading.Lock()
        self.bump_refs_root = self.root / "bump_refs"
        self.bump_state_path = self.bump_refs_root / "bump_state.json"
        self.logs_root = self.root / "logs"
        self.config_path = self.root / "config.json"
        self.clips_index_path = self.clips_root / "index.jsonl"
        self.cal_state_path = self.root / "calibration_state.json"
        self._pose_cal_lock = threading.Lock()
        self._pose_cal_cache: dict[str, Any] | None = None
        self._pose_cal_mtime: float = -1.0
        self._pose_cal_timer: threading.Timer | None = None
        self.preview_local_path = self.root / "preview_overview.jpg"
        for d in (
            self.root,
            self.ring_root,
            self.tapes_root,
            self.clips_root,
            self.previews_root,
            self.thumbs_root,
            self.shares_root,
            self.bump_refs_root,
            self.logs_root,
        ):
            d.mkdir(parents=True, exist_ok=True)
        self._cleanup_stale_share_temps()

        self.ffmpeg = resolve_tool_bin("ffmpeg", "ARMORY_CAM_FFMPEG")
        self.ffprobe = resolve_tool_bin("ffprobe", "ARMORY_CAM_FFPROBE")
        self.log = logging.getLogger("armory-cam")
        self.live_hub = LiveStreamHub()
        self.wallboard_cfg = WallboardConfig()
        self.clicker_state_path = self.root / "clicker_state.json"
        self.clicker_batt_log_path = self.root / "logs" / "clicker_battery.jsonl"
        self._clicker_lock = threading.Lock()
        self._last_clicker_cfg_push_mono: float = 0.0
        self._clicker_ota_in_flight: bool = False
        self._clicker_ota_last_try_mono: float = 0.0
        self._clicker_state: dict[str, Any] = self._load_clicker_state()
        self.wallboard = WallboardRelay(self.root, clicker_state_fn=self.get_clicker_wallboard_state)
        self.adb = adb_controller or FireTvAdbController()
        self._tailscale_status_fn = tailscale_status_fn or _fetch_tailscale_status_json
        self._ts_peer_cache: dict[str, tuple[float, bool, str]] = {}
        self._ts_cache_lock = threading.Lock()
        self._matter_bridge_cache: dict[str, Any] | None = None
        self._matter_bridge_mono: float = 0.0
        self._matter_bridge_lock = threading.Lock()
        self._matter_fetch_fn: Callable[[str, float], dict[str, Any]] | None = None
        self._matter_trigger_fn: Callable[[str, dict[str, Any]], bool] | None = None
        self._voice_autostart = (root_dir is None) if voice_autostart is None else bool(voice_autostart)
        self.house_audio_cfg = HouseAudioConfig()
        self.house_audio = HouseAudioManager(
            root_dir=self.root,
            config=self.house_audio_cfg,
            adb_controller=self.adb,
            allow_network=self._voice_autostart,
        )
        self.yt_music = YtMusicManager(root_dir=self.root)
        self.displays_cfg = GymDisplaysConfig()
        self.displays = GymDisplayController(
            config=self.displays_cfg,
            adb_controller=self.adb,
            denon_client=self.house_audio.denon,
            wake_wallboard_fn=self._wake_wallboard_sync,
            ensure_wallboard_fn=self._ensure_wallboard_sync,
            sleep_wallboard_fn=self._sleep_wallboard_sync,
            lights_on_fn=self._ensure_gym_lights_on,
            wol_sender=send_wol_magic_packet if self._voice_autostart else None,
            allow_network=self._voice_autostart,
            state_dir=self.root,
        )
        self.shows = ShowDirector(
            root_dir=self.root,
            house_audio=self.house_audio,
            displays=self.displays,
            adb_controller=self.adb,
            wallboard_cfg_fn=lambda: self.wallboard_cfg,
            stage_base_url_fn=lambda: self.effective_wallboard_url(),
            ffmpeg_bin=self.ffmpeg,
            allow_network=self._voice_autostart,
        )
        self.lock = threading.RLock()
        self._deflicker_sem = threading.Semaphore(1)
        self._fg_encode_sem = threading.Semaphore(2)
        self._fg_cuts_cond = threading.Condition()
        self._active_fg_cuts = 0
        self.port = DEFAULT_PORT
        self.retention_days = DEFAULT_RETENTION_DAYS
        self.tapes_max_gb = DEFAULT_TAPES_MAX_GB
        self.audio_tapes_max_gb = DEFAULT_AUDIO_TAPES_MAX_GB
        self.thumbs_max_gb = DEFAULT_THUMBS_MAX_GB
        self.audio_sync_offset_ms = -920
        self.room_audio = RoomAudioRecorder(
            self.root,
            ffmpeg_bin=self.ffmpeg,
            segment_sec=60.0,
            retention_days=self.retention_days,
            ram_tail_sec=75.0,
            sync_offset_ms=self.audio_sync_offset_ms,
            activity_gated=True,
            pre_roll_sec=15.0,
        )
        self.voice_cfg = RoomVoiceConfig()
        self.voice = RoomVoiceService(
            config=self.voice_cfg,
            on_fallback_transcript=self._forward_voice_to_wallboard_source,
            allow_hardware_audio=self._voice_autostart,
            root_dir=self.root,
            house_audio_router=self.house_audio.try_route_voice_pcm,
            local_command_handler=self._handle_local_voice_command,
            local_command_matcher=self._match_local_voice_command_key,
            on_pcm_chunk=self.room_audio.push_pcm,
            on_aec_ref_chunk=self.room_audio.push_ref_pcm,
            wake_duck_callbacks=self.house_audio.wake_duck_callbacks(),
            show_active_fn=self.shows.is_active,
            night_mode_active_fn=lambda: bool(self.house_audio.denon.get_night_mode_state().get("enabled")),
            replay_active_fn=self.wallboard.has_active_replay,
        )
        self.wake_trainer = WakeWordTrainerManager(
            self.root,
            busy_check_fn=lambda: bool(self.recording or self.wallboard.workout_active),
        )
        self.clicker_cfg = ClickerConfig()
        self._clicker_last_event: dict[str, Any] | None = None
        self._clicker_press_count: int = 0
        self._clicker_last_source: str | None = None
        self._push_clicker_config_fn: Callable[[str, dict[str, Any]], bool] | None = None
        self._push_clicker_ota_fn: Callable[[str, Path], bool] | None = None
        _repo_root = Path(__file__).resolve().parents[2]
        self._clicker_pins_cfg_path: Path = _repo_root / "hardware" / "armory_strap_button" / "PlatformIO" / "include" / "pins_config.h"
        self._clicker_fw_bin_path: Path = _repo_root / "hardware" / "armory_strap_button" / "PlatformIO" / ".pio" / "build" / "seeed_xiao_esp32c6" / "firmware.bin"
        self.espnow_bridge = EspNowBridge(
            on_button_action=self.execute_clicker_action,
            on_voice_stream=self.execute_espnow_voice_stream,
            on_hot_mic_pcm=self.execute_espnow_hot_mic_pcm,
            on_telemetry=self.execute_espnow_telemetry,
            initial_desired_mode=str(self._clicker_state.get("desiredTransport") or "espnow_ptt"),
            allow_hardware=self._voice_autostart,
        )
        self.pre_roll_sec = DEFAULT_PRE_ROLL_SEC
        if drive_backup_dir is not None:
            self.drive_backup_dir = str(drive_backup_dir).strip()
        elif root_dir is None:
            self.drive_backup_dir = default_drive_backup_dir()
        else:
            self.drive_backup_dir = ""
        if ntfy_topic is not None:
            self.ntfy_topic = ntfy_topic.strip()
        elif root_dir is None:
            self.ntfy_topic = DEFAULT_NTFY_TOPIC
        else:
            self.ntfy_topic = ""
        self.cameras: list[CameraConfig] = []
        self.bump_alert_ntfy: bool = True
        self.motion_record_247: bool = True
        self.backup247_enabled: bool = False
        self.backup247_root: Path = (
            DEFAULT_BACKUP247_ROOT if root_dir is None else (self.root / "raw247")
        )
        self.backup247_chunk_sec: int = DEFAULT_BACKUP247_CHUNK_SEC
        self.backup247_max_raw_gb: float = DEFAULT_BACKUP247_MAX_RAW_GB
        self._bump_strikes: dict[str, int] = {}
        self._bump_last_ntfy: dict[str, float] = {}
        self._bump_last_shift: dict[str, float] = {}
        self._bump_last_check: dict[str, float] = {}
        self._bump_overlay_cache: dict[tuple[str, int, str, str], bytes] = {}
        self._seg_dims_cache: dict[str, tuple[int, int]] = {}
        self._last_clicker_low_batt_mono: float = 0.0
        self._launch_url_fn: Callable[[str], bool] | None = None
        self.calendar_store = ArmoryCalendarStore(
            backup_dir=DEFAULT_DRIVE_BACKUP_BASE,
            repo_root=Path(__file__).resolve().parents[2],
        )
        self.cardio_nodes = CardioNodesMonitor(
            allow_network=self._voice_autostart,
            wallboard_state_fn=self._wallboard_spin_active,
        )

        self.active_session_id: str | None = None
        self.active_session_name: str = ""
        self.recording: bool = False
        self.paused: bool = False
        self._session_last_activity_mono: float = 0.0
        self._last_denon_workout_key: str | None = None
        self._inflight_denon_workout_key: str | None = None
        self._active_denon_workout_preset: str | None = None
        self.server_armed_clip: dict[str, Any] | None = None

        self.ring_segments: dict[str, list[SegmentInfo]] = {}
        self.seen_files: set[str] = set()
        self.latest_energy: dict[str, float] = {}
        self.cam_connected: dict[str, bool] = {}
        self._last_seg_frame: dict[tuple[str, int, float], tuple[int, np.ndarray]] = {}
        self._motion_archive_until_ms: int = 0
        self._motion_soft_streak: dict[str, int] = {}
        self._copied_session_keys: dict[str, set[tuple[str, str]]] = {}
        self._scan_lock = threading.Lock()
        self._scan_active: set[str] = set()
        self._scan_progress: dict[str, tuple[int, int]] = {}
        self._stream_lock = threading.Lock()
        self._stream_procs: dict[str, tuple[subprocess.Popen[bytes], float]] = {}
        self._interactive_busy_until: float = 0.0
        self._thumb_lock = threading.Lock()
        self._thumb_mem: OrderedDict[str, bytes] = OrderedDict()
        self.thumb_store = ThumbStore(self.thumbs_root)
        self._last_thumb_saved: dict[str, tuple[int, np.ndarray]] = {}
        self._preview_locks_guard = threading.Lock()
        self._preview_locks: dict[str, threading.Lock] = {}
        self._recut_locks_guard = threading.Lock()
        self._recut_locks: dict[str, threading.Lock] = {}
        self._recut_jobs_lock = threading.Lock()
        self._recut_jobs: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._preview_refresh_lock = threading.Lock()
        self._preview_last_refresh_s: float = 0.0
        self._preview_started_at_s: float = 0.0
        self._preview_updated_ms: int | None = None
        self._preview_drive_file_id: str | None = None
        self._preview_drive_url: str | None = None
        self._preview_drive_dest_str: str = ""

        self._procs: dict[str, subprocess.Popen[bytes]] = {}
        self._proc_urls: dict[str, str] = {}
        self._proc_started_mono: dict[str, float] = {}
        self._rtsp_gen: dict[str, int] = {}
        self._backup_procs: dict[str, subprocess.Popen[bytes]] = {}
        self._backup_proc_urls: dict[str, str] = {}
        self._backup_worker_by_slug: dict[str, threading.Thread] = {}
        self._backup_gen: dict[str, int] = {}
        self._seg_audio_cache: OrderedDict[str, bool] = OrderedDict()
        self._compact_lock = threading.Lock()
        self._compact_running: bool = False
        self._compact_progress: dict[str, Any] = {"stage": "", "pct": 0, "day": ""}
        self._last_frame_mono: dict[str, float] = {}
        self._last_seg_mono: dict[str, float] = {}
        self._cam_watchdog_restarts: dict[str, int] = {}
        self._worker_by_slug: dict[str, threading.Thread] = {}
        self._worker_threads: list[threading.Thread] = []
        self._clips_index_lock = threading.RLock()
        self._clip_dedup_lock = threading.Lock()
        self._clip_inflight: dict[str, tuple[threading.Event, dict[str, Any]]] = {}
        self._clip_recent: dict[str, tuple[float, list[dict[str, Any]]]] = {}
        self._soft_trash: dict[tuple[str, str], dict[str, Any]] = {}
        self._auto_clip_set_by_file: dict[str, tuple[str, str]] = {}
        self._last_auto_clip_info: dict[str, tuple[int, str, bool]] = {}
        self._inflight_auto_cancels: dict[tuple[str, str], list[threading.Event]] = {}
        self._backup_lock = threading.Lock()
        self._last_camera_ui_mono: float = 0.0
        self._live_demand_until_mono: float = 0.0
        self._camera_stop_grace_until_mono: float = 0.0
        self._cuda_hwaccel_ok: bool | None = None
        self._last_poll_ok_ms: int = 0
        self._cal_cache_sig: tuple[Any, ...] | None = None
        self._clips_cache_sig: tuple[int, int] | None = None
        self._clips_cache_rows: list[dict[str, Any]] = []
        self._tape_dir_cache: dict[str, tuple[tuple[Any, ...], dict[str, Any]]] = {}
        self._seg_list_cache: OrderedDict[tuple[str, str, str], tuple[tuple[Any, ...], list[SegmentInfo]]] = OrderedDict()
        self._day_entries_cache: OrderedDict[tuple[str, str], tuple[tuple[Any, ...], list[tuple[str, str]]]] = OrderedDict()
        self._timeline_cache: OrderedDict[tuple[str, str, int, str], tuple[tuple[Any, ...], list[tuple[str, str]], dict[str, Any]]] = OrderedDict()
        self._prewarm_inflight: set[tuple[str, str]] = set()
        self._drive_neg_cache: dict[str, float] = {}
        self._last_long_prune_mono: float = 0.0
        self._last_session_persist_mono: float = 0.0
        self._cut_err_tls = threading.local()
        self._stop_event = threading.Event()
        self._started = False

        self.load_or_init_config()
        self._load_bump_state()
        self._rehydrate_ring_index()
        self._restore_active_session_if_fresh()

    def _set_cut_error(self, code: str, message: str, status: int = 500) -> None:
        self._cut_err_tls.last = (str(code), str(message), int(status))

    def _get_cut_error(self) -> tuple[str, str, int] | None:
        err = getattr(self._cut_err_tls, "last", None)
        return tuple(err) if isinstance(err, tuple) and len(err) == 3 else None

    def _pop_cut_error(self) -> tuple[str, str, int] | None:
        err = self._get_cut_error()
        self._cut_err_tls.last = None
        return err

    @staticmethod
    def _build_camera_configs(
        raw_items: list[dict[str, Any]],
        prev_by_slug: dict[str, CameraConfig] | None = None,
    ) -> list[CameraConfig]:
        used_slugs: set[str] = set()
        cams: list[CameraConfig] = []
        for idx, item in enumerate(raw_items):
            if not isinstance(item, dict):
                continue
            name = str(item.get("name", "")).strip() or f"Camera {idx + 1}"
            base_slug = safe_slug(str(item.get("slug") or name).lower(), f"cam_{idx + 1}")
            slug = base_slug
            suffix = 2
            while slug in used_slugs:
                slug = f"{base_slug[:40]}_{suffix}"
                suffix += 1
            used_slugs.add(slug)

            old = prev_by_slug.get(slug) if prev_by_slug else None
            raw_src = str(
                item["sourceSlug"] if "sourceSlug" in item else (old.source_slug if old else "")
            ).strip()
            src_slug = safe_slug(raw_src.lower(), "") if raw_src else ""
            rtsp_url = str(item["rtspUrl"]).strip() if "rtspUrl" in item else (old.rtsp_url if old else "")
            enabled = bool(item["enabled"]) if "enabled" in item else (old.enabled if old else True)
            thresh = (
                float(item["motionThreshold"])
                if "motionThreshold" in item
                else (old.motion_threshold if old else DEFAULT_MOTION_THRESHOLD)
            )
            roi = normalize_crop(item["roi"]) if "roi" in item else (old.roi if old else (0.0, 0.0, 1.0, 1.0))
            exclusions = (
                normalize_exclusions(item["exclusions"])
                if "exclusions" in item
                else (list(old.exclusions) if old else [])
            )
            crop = normalize_crop(item["crop"]) if "crop" in item else (old.crop if old else (0.0, 0.0, 1.0, 1.0))
            rotate = normalize_rotate(item["rotate"]) if "rotate" in item else (old.rotate if old else 0)
            tilt = normalize_tilt(item["tilt"]) if "tilt" in item else (old.tilt if old else 0.0)
            defish = bool(item["defish"]) if "defish" in item else (old.defish if old else True)
            cams.append(
                CameraConfig(
                    name=name,
                    slug=slug,
                    rtsp_url=rtsp_url,
                    enabled=enabled,
                    motion_threshold=thresh,
                    roi=roi,
                    exclusions=exclusions,
                    crop=crop,
                    rotate=rotate,
                    tilt=tilt,
                    defish=defish,
                    source_slug=src_slug,
                )
            )

        by_slug = {c.slug: c for c in cams}
        for c in cams:
            if not c.source_slug or c.source_slug == c.slug or c.source_slug not in by_slug:
                c.source_slug = ""
                continue
            cur_slug = c.source_slug
            seen = {c.slug}
            for _ in range(3):
                parent = by_slug.get(cur_slug)
                if not parent or not parent.source_slug or parent.source_slug in seen or parent.source_slug not in by_slug:
                    break
                seen.add(cur_slug)
                cur_slug = parent.source_slug
            if cur_slug == c.slug or by_slug[cur_slug].source_slug:
                c.source_slug = ""
            else:
                c.source_slug = cur_slug
                c.rtsp_url = ""
        return cams

    def _source_slug_for(self, cam: CameraConfig) -> str:
        if not cam.source_slug or cam.source_slug == cam.slug:
            return cam.slug
        by_slug = {c.slug: c for c in self.cameras}
        cur = cam.source_slug
        seen = {cam.slug}
        for _ in range(3):
            parent = by_slug.get(cur)
            if not parent:
                return cam.slug
            if not parent.source_slug or parent.source_slug in seen:
                return parent.slug
            seen.add(cur)
            cur = parent.source_slug
        return cam.slug

    def _is_virtual(self, cam: CameraConfig) -> bool:
        return self._source_slug_for(cam) != cam.slug

    def _source_camera(self, cam: CameraConfig) -> CameraConfig:
        src_slug = self._source_slug_for(cam)
        for c in self.cameras:
            if c.slug == src_slug:
                return c
        return cam

    def _views_for_source(self, source_slug: str, enabled_only: bool = True) -> list[CameraConfig]:
        out: list[CameraConfig] = []
        for c in self.cameras:
            if self._source_slug_for(c) == source_slug and (not enabled_only or c.enabled):
                out.append(c)
        return out

    def _physical_cameras(self) -> list[CameraConfig]:
        return [c for c in self.cameras if not self._is_virtual(c)]

    def load_or_init_config(self) -> None:
        default_cams = [
            CameraConfig(name="Rack Cam", slug="rack_cam"),
            CameraConfig(name="Smith Cam", slug="smith_cam"),
        ]
        if not self.config_path.exists():
            self.cameras = default_cams
            self.wallboard_cfg = WallboardConfig()
            self.voice_cfg = RoomVoiceConfig()
            self.voice.update_config(self.voice_cfg.to_dict())
            self.clicker_cfg = ClickerConfig()
            self.house_audio_cfg = self.house_audio.update_config({})
            self.displays_cfg = self.displays.update_config({})
            self.save_config()
            return
        try:
            raw = json.loads(self.config_path.read_text(encoding="utf-8"))
            self.port = int(raw.get("port", DEFAULT_PORT))
            self.retention_days = max(1, int(raw.get("retentionDays", DEFAULT_RETENTION_DAYS)))
            self.room_audio.retention_days = self.retention_days
            if "audioSyncOffsetMs" in raw and raw.get("audioSyncOffsetMs") is not None:
                self.audio_sync_offset_ms = max(-3000, min(3000, int(raw.get("audioSyncOffsetMs"))))
            self.room_audio.sync_offset_ms = self.audio_sync_offset_ms
            self.pre_roll_sec = max(30, int(raw.get("preRollSec", DEFAULT_PRE_ROLL_SEC)))
            if "driveBackupDir" in raw:
                self.drive_backup_dir = str(raw.get("driveBackupDir") or "").strip()
            self.bump_alert_ntfy = bool(raw.get("bumpAlertNtfy", True))
            self.motion_record_247 = bool(raw.get("motionRecord247", True))
            self.backup247_enabled = bool(raw.get("backup247Enabled", False))
            raw_bdir = str(raw.get("backup247Root") or "").strip()
            if raw_bdir:
                self.backup247_root = Path(raw_bdir)
            if "backup247ChunkSec" in raw and raw.get("backup247ChunkSec") is not None:
                self.backup247_chunk_sec = max(30, min(1800, int(raw["backup247ChunkSec"])))
            if "backup247MaxRawGb" in raw and raw.get("backup247MaxRawGb") is not None:
                self.backup247_max_raw_gb = max(5.0, min(400.0, float(raw["backup247MaxRawGb"])))
            if "tapesMaxGb" in raw and raw.get("tapesMaxGb") is not None:
                self.tapes_max_gb = max(10.0, min(500.0, float(raw["tapesMaxGb"])))
            if "audioTapesMaxGb" in raw and raw.get("audioTapesMaxGb") is not None:
                self.audio_tapes_max_gb = max(1.0, min(100.0, float(raw["audioTapesMaxGb"])))
            if "thumbsMaxGb" in raw and raw.get("thumbsMaxGb") is not None:
                self.thumbs_max_gb = max(0.25, min(20.0, float(raw["thumbsMaxGb"])))
            self.wallboard_cfg = WallboardConfig.from_dict(raw.get("wallboard"))
            self.voice_cfg = RoomVoiceConfig.from_dict(raw.get("voice"))
            self.voice.update_config(self.voice_cfg.to_dict())
            ck_raw = raw.get("clicker") if isinstance(raw.get("clicker"), dict) else (raw.get("btButton") if isinstance(raw.get("btButton"), dict) else {})
            self.clicker_cfg = ClickerConfig.from_dict(ck_raw)
            with self._clicker_lock:
                nxt_ck = dict(self._clicker_state)
                nxt_ck["desiredLongPressMs"] = self.clicker_cfg.long_press_ms
                nxt_ck["desiredMultiTapMs"] = self.clicker_cfg.multi_tap_ms
                nxt_ck["desiredSleepMin"] = self.clicker_cfg.sleep_min
                self._clicker_state = nxt_ck
            ha_raw = raw.get("houseAudio") if isinstance(raw.get("houseAudio"), dict) else {}
            self.house_audio_cfg = self.house_audio.update_config(ha_raw)
            disp_raw = raw.get("displays") if isinstance(raw.get("displays"), dict) else {}
            self.displays_cfg = self.displays.update_config(disp_raw)
            raw_cams = [item for item in raw.get("cameras", []) if isinstance(item, dict) and str(item.get("name", "")).strip()]
            loaded = self._build_camera_configs(raw_cams) if raw_cams else []
            self.cameras = loaded or default_cams
        except Exception as exc:
            self.log.warning("Failed parsing config.json (%s); using defaults", exc)
            self.cameras = default_cams
        self._sync_room_audio_raw_root()

    def _sync_room_audio_raw_root(self) -> None:
        self.room_audio.set_raw_backup_root(
            (self.backup247_root / "s330_audio") if self.backup247_enabled else None
        )

    def save_config(self) -> None:
        payload = {
            "port": self.port,
            "retentionDays": self.retention_days,
            "audioSyncOffsetMs": self.audio_sync_offset_ms,
            "preRollSec": self.pre_roll_sec,
            "driveBackupDir": self.drive_backup_dir,
            "bumpAlertNtfy": self.bump_alert_ntfy,
            "motionRecord247": self.motion_record_247,
            "backup247Enabled": self.backup247_enabled,
            "backup247Root": str(self.backup247_root),
            "backup247ChunkSec": self.backup247_chunk_sec,
            "backup247MaxRawGb": self.backup247_max_raw_gb,
            "tapesMaxGb": self.tapes_max_gb,
            "audioTapesMaxGb": self.audio_tapes_max_gb,
            "thumbsMaxGb": self.thumbs_max_gb,
            "cameras": [c.to_dict() for c in self.cameras],
            "wallboard": self.wallboard_cfg.to_dict(),
            "voice": self.voice_cfg.to_dict(),
            "clicker": self.clicker_cfg.to_dict(),
            "houseAudio": self.house_audio_cfg.to_dict(),
            "displays": self.displays_cfg.to_dict(),
        }
        tmp = self.config_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(self.config_path)
        if self._started:
            self.trigger_optiplex_config_backup_async()

    def _optiplex_backup_dir(self) -> Path | None:
        raw = self.drive_backup_dir.strip()
        if not raw:
            return None
        p = Path(raw)
        base = p.parent if p.name.lower() == "clips" else p
        if not base.exists() and not base.parent.exists():
            return None
        return base / "OptiPlex"

    def backup_optiplex_configs(self) -> dict[str, Any]:
        """Mirror OptiPlex JSON configs & TTS API keys atomically to `<DriveBackupRoot>/OptiPlex/`."""
        bdir = self._optiplex_backup_dir()
        if bdir is None:
            return {"ok": False, "skipped": True, "error": "Drive backup directory unavailable"}
        names = (
            "config.json",
            "shows.json",
            "tts_secrets.json",
            "voice_ab_runs.json",
            "wallboard_standby.json",
        )
        copied: list[str] = []
        with self._backup_lock:
            bdir.mkdir(parents=True, exist_ok=True)
            for fname in names:
                src = self.root / fname
                if not src.is_file():
                    continue
                try:
                    data = src.read_bytes()
                    dst = bdir / fname
                    tmp = bdir / f".{fname}.{threading.get_ident()}.tmp"
                    tmp.write_bytes(data)
                    tmp.replace(dst)
                    copied.append(fname)
                except OSError as exc:
                    self.log.debug("OptiPlex backup skip %s: %s", fname, exc)
            now_iso = datetime.now().astimezone().isoformat(timespec="seconds")
            manifest = {"backedUpAt": now_iso, "host": socket.gethostname(), "files": copied}
            mtmp = bdir / f".manifest.{threading.get_ident()}.tmp"
            mtmp.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
            mtmp.replace(bdir / "manifest.json")
        return {"ok": True, "dir": str(bdir), "files": copied, "backedUpAt": now_iso}

    def trigger_optiplex_config_backup_async(self) -> None:
        if not self.drive_backup_dir.strip():
            return

        def _worker() -> None:
            try:
                self.backup_optiplex_configs()
            except Exception as exc:
                self.log.debug("OptiPlex config backup error: %s", exc)

        threading.Thread(target=_worker, name="optiplex-cfg-backup", daemon=True).start()

    def restore_optiplex_configs(self, overwrite: bool = False) -> dict[str, Any]:
        """Restore OptiPlex JSON configs & TTS secrets from `<DriveBackupRoot>/OptiPlex/` after backing up current."""
        bdir = self._optiplex_backup_dir()
        if bdir is None or not bdir.is_dir():
            return {"ok": False, "error": "OptiPlex Drive backup folder not found"}
        names = (
            "config.json",
            "shows.json",
            "tts_secrets.json",
            "voice_ab_runs.json",
            "wallboard_standby.json",
        )
        restored: list[str] = []
        skipped: list[str] = []
        pre_dir = self.root / f"_pre_restore_{int(time.time())}"
        with self._backup_lock:
            for fname in names:
                src = bdir / fname
                if not src.is_file():
                    continue
                dst = self.root / fname
                if dst.is_file() and not overwrite:
                    skipped.append(fname)
                    continue
                raw = src.read_text(encoding="utf-8")
                json.loads(raw)  # Validate JSON before touching live files
                if dst.is_file():
                    pre_dir.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(dst, pre_dir / fname)
                tmp = self.root / f".{fname}.restore.tmp"
                tmp.write_text(raw, encoding="utf-8")
                tmp.replace(dst)
                restored.append(fname)
        if "config.json" in restored:
            with self.lock:
                self.load_or_init_config()
                if self._started:
                    self._restart_capture_workers()
        if "shows.json" in restored or "tts_secrets.json" in restored:
            try:
                self.shows._load_or_init()
            except Exception:
                pass
        return {
            "ok": True,
            "restored": restored,
            "skipped": skipped,
            "preRestoreBackup": str(pre_dir) if pre_dir.exists() else "",
        }

    def _forward_voice_to_wallboard_source(self, transcript: str) -> bool:
        clean = str(transcript or "").strip()
        if not clean:
            return False
        self.room_audio.mark_activity(hold_sec=60.0)
        with self.wallboard.cond:
            target_base = self.wallboard.source_url
        if not target_base:
            return False
        req = urllib.request.Request(
            f"{target_base}/api/voice",
            data=json.dumps({"transcript": clean}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=2.0) as resp:
                return int(getattr(resp, "status", 200)) < 400
        except Exception:
            return False

    def is_remote_tailscale_client(self, remote_addr: str | None) -> tuple[bool, str]:
        """Return `(True, reason)` when `remote_addr` is a Tailscale peer NOT on the home LAN."""
        raw = str(remote_addr or "").strip()
        if not raw:
            return False, "empty"
        try:
            addr = ipaddress.ip_address(raw)
        except ValueError:
            return False, "unparsed"
        if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
            addr = addr.ipv4_mapped
        in_ts = (
            (addr in _TAILSCALE_V4_NET)
            if isinstance(addr, ipaddress.IPv4Address)
            else (addr in _TAILSCALE_V6_NET)
        )
        if not in_ts:
            return False, "lan"

        addr_str = str(addr)
        now_m = time.monotonic()
        with self._ts_cache_lock:
            cached = self._ts_peer_cache.get(addr_str)
            if cached and (now_m - cached[0]) < 15.0:
                return cached[1], cached[2]

        is_remote = True
        reason = "tailscale_remote:status_unavailable"
        try:
            st = self._tailscale_status_fn()
        except Exception:
            st = None
        if isinstance(st, dict):
            peers = st.get("Peer") if isinstance(st.get("Peer"), dict) else {}
            matched_peer: dict[str, Any] | None = None
            for peer in peers.values():
                if not isinstance(peer, dict):
                    continue
                ips = peer.get("TailscaleIPs") or []
                if any(str(x).strip() == addr_str for x in ips):
                    matched_peer = peer
                    break
            if matched_peer is None:
                reason = "tailscale_remote:unknown_peer"
            else:
                cur_addr = str(matched_peer.get("CurAddr") or "").strip()
                if not cur_addr:
                    reason = "tailscale_remote:derp"
                else:
                    cur_host = cur_addr
                    if cur_host.startswith("["):
                        cur_host = cur_host[1:].partition("]")[0]
                    elif cur_host.count(":") == 1:
                        cur_host = cur_host.rpartition(":")[0]
                    try:
                        cur_ip = ipaddress.ip_address(cur_host)
                        if isinstance(cur_ip, ipaddress.IPv6Address) and cur_ip.ipv4_mapped is not None:
                            cur_ip = cur_ip.ipv4_mapped
                        cur_in_ts = (
                            (cur_ip in _TAILSCALE_V4_NET)
                            if isinstance(cur_ip, ipaddress.IPv4Address)
                            else (cur_ip in _TAILSCALE_V6_NET)
                        )
                        lan_match = False
                        if isinstance(cur_ip, ipaddress.IPv4Address) and not cur_in_ts and not cur_ip.is_loopback:
                            try:
                                lan_ip = ipaddress.ip_address(detect_lan_ip())
                                if isinstance(lan_ip, ipaddress.IPv4Address) and not (lan_ip in _TAILSCALE_V4_NET):
                                    lan_match = cur_ip in ipaddress.ip_network(f"{lan_ip}/24", strict=False)
                                else:
                                    lan_match = cur_ip.is_private
                            except Exception:
                                lan_match = cur_ip.is_private
                        elif cur_ip.is_private and not cur_in_ts and not cur_ip.is_loopback:
                            lan_match = True
                        if lan_match:
                            is_remote = False
                            reason = f"tailscale_lan:{cur_addr}"
                        else:
                            reason = f"tailscale_remote:{cur_addr}"
                    except ValueError:
                        reason = f"tailscale_remote:{cur_addr}"

        with self._ts_cache_lock:
            self._ts_peer_cache[addr_str] = (now_m, is_remote, reason)
        return is_remote, reason

    def effective_wallboard_url(self) -> str:
        with self.lock:
            explicit = self.wallboard_cfg.wallboard_url.strip()
            port = self.port
        if explicit:
            return explicit
        return f"http://{detect_lan_ip()}:{port}/wallboard"

    def trigger_adb_wake_async(self, force: bool = False) -> None:
        with self.adb.state_lock:
            if not force:
                if self.adb._wake_in_flight:
                    return
                if self.adb._last_wake_fail_mono > 0.0 and (time.monotonic() - self.adb._last_wake_fail_mono) < 45.0:
                    return
        with self.lock:
            cfg = WallboardConfig.from_dict(self.wallboard_cfg.to_dict())
            url = self.effective_wallboard_url()

        def _worker() -> None:
            try:
                res = self.adb.wake_and_launch(cfg, url, force=force)
                if not res.get("skipped"):
                    self.log.info("Wallboard ADB wake: %s", res.get("message", res))
            except Exception as exc:
                self.adb.last_error = str(exc)

        threading.Thread(target=_worker, name="wallboard-adb-wake", daemon=True).start()

    def trigger_adb_sleep_async(self, reason: str = "", delay_sec: float = 0.0) -> None:
        with self.lock:
            cfg = WallboardConfig.from_dict(self.wallboard_cfg.to_dict())

        def _worker() -> None:
            try:
                res = self.adb.schedule_sleep(cfg, delay_sec=delay_sec, reason=reason)
                self.log.info("Wallboard ADB sleep: %s", res.get("message", res))
            except Exception as exc:
                self.adb.last_error = str(exc)

        threading.Thread(target=_worker, name="wallboard-adb-sleep", daemon=True).start()

    def update_config(self, raw: dict[str, Any]) -> None:
        with self.lock:
            prev_by_slug = {c.slug: c for c in self.cameras}
            if "retentionDays" in raw:
                self.retention_days = max(1, min(90, int(raw["retentionDays"])))
                self.room_audio.retention_days = self.retention_days
            if "audioSyncOffsetMs" in raw and raw["audioSyncOffsetMs"] is not None:
                self.audio_sync_offset_ms = max(-3000, min(3000, int(raw["audioSyncOffsetMs"])))
                self.room_audio.sync_offset_ms = self.audio_sync_offset_ms
            if "preRollSec" in raw:
                self.pre_roll_sec = max(30, min(600, int(raw["preRollSec"])))
            drive_changed = False
            if "driveBackupDir" in raw:
                next_dir = str(raw.get("driveBackupDir") or "").strip()
                drive_changed = next_dir != self.drive_backup_dir and bool(next_dir)
                self.drive_backup_dir = next_dir
            if "bumpAlertNtfy" in raw:
                self.bump_alert_ntfy = bool(raw.get("bumpAlertNtfy"))
            if "motionRecord247" in raw:
                self.motion_record_247 = bool(raw.get("motionRecord247"))
            if "backup247Enabled" in raw:
                self.backup247_enabled = bool(raw.get("backup247Enabled"))
            if "backup247Root" in raw and str(raw.get("backup247Root") or "").strip():
                self.backup247_root = Path(str(raw["backup247Root"]).strip())
            if "backup247ChunkSec" in raw and raw.get("backup247ChunkSec") is not None:
                self.backup247_chunk_sec = max(30, min(1800, int(raw["backup247ChunkSec"])))
            if "backup247MaxRawGb" in raw and raw.get("backup247MaxRawGb") is not None:
                self.backup247_max_raw_gb = max(5.0, min(400.0, float(raw["backup247MaxRawGb"])))
            if "tapesMaxGb" in raw and raw.get("tapesMaxGb") is not None:
                self.tapes_max_gb = max(10.0, min(500.0, float(raw["tapesMaxGb"])))
            if "audioTapesMaxGb" in raw and raw.get("audioTapesMaxGb") is not None:
                self.audio_tapes_max_gb = max(1.0, min(100.0, float(raw["audioTapesMaxGb"])))
            if "thumbsMaxGb" in raw and raw.get("thumbsMaxGb") is not None:
                self.thumbs_max_gb = max(0.25, min(20.0, float(raw["thumbsMaxGb"])))
            self._sync_room_audio_raw_root()
            if isinstance(raw.get("wallboard"), dict):
                merged = {**self.wallboard_cfg.to_dict(), **raw["wallboard"]}
                self.wallboard_cfg = WallboardConfig.from_dict(merged)
            if isinstance(raw.get("voice"), dict):
                self.voice_cfg = self.voice.update_config(raw["voice"])
            if isinstance(raw.get("clicker"), dict) or isinstance(raw.get("btButton"), dict):
                ck_patch = raw.get("clicker") if isinstance(raw.get("clicker"), dict) else raw["btButton"]
                self.clicker_cfg = ClickerConfig.from_dict({**self.clicker_cfg.to_dict(), **ck_patch})
                with self._clicker_lock:
                    nxt_ck = dict(self._clicker_state)
                    nxt_ck["desiredLongPressMs"] = self.clicker_cfg.long_press_ms
                    nxt_ck["desiredMultiTapMs"] = self.clicker_cfg.multi_tap_ms
                    nxt_ck["desiredSleepMin"] = self.clicker_cfg.sleep_min
                    self._clicker_state = nxt_ck
            if isinstance(raw.get("houseAudio"), dict):
                self.house_audio_cfg = self.house_audio.update_config(raw["houseAudio"])
            if isinstance(raw.get("displays"), dict):
                self.displays_cfg = self.displays.update_config(raw["displays"])
            if isinstance(raw.get("cameras"), list):
                next_cams = self._build_camera_configs(raw["cameras"], prev_by_slug=prev_by_slug)
                if next_cams:
                    self.cameras = next_cams
            for cam in self.cameras:
                media_slug = self._source_slug_for(cam)
                if media_slug != cam.slug and not self.ring_segments.get(cam.slug):
                    src_segs = self.ring_segments.get(media_slug, [])
                    if src_segs:
                        self.ring_segments[cam.slug] = [
                            SegmentInfo(
                                path=s.path,
                                start_ms=s.start_ms,
                                end_ms=s.end_ms,
                                energy=0.0,
                                camera=cam.name,
                            )
                            for s in src_segs
                        ]
            self.save_config()
            for slug, old in prev_by_slug.items():
                cur = next((c for c in self.cameras if c.slug == slug), None)
                has_enabled_views = bool(cur and not self._is_virtual(cur) and self._views_for_source(slug, enabled_only=True))
                if not cur or self._is_virtual(cur) or not has_enabled_views or cur.rtsp_url != old.rtsp_url:
                    self.live_hub.stop_camera(slug)
            if self._started:
                self._restart_capture_workers()
                if drive_changed:
                    threading.Thread(target=self.backfill_drive_clips, name="drive-clip-backfill", daemon=True).start()
            bump_refresh_slugs: list[str] = []
            if self.bump_alert_ntfy and ("cameras" in raw or "bumpAlertNtfy" in raw):
                for phys in self._physical_cameras():
                    if not phys.enabled:
                        continue
                    old_p = prev_by_slug.get(phys.slug)
                    ref_missing = not (self.bump_refs_root / f"{phys.slug}.png").is_file()
                    rtsp_changed = bool(old_p is None or old_p.rtsp_url != phys.rtsp_url)
                    if ref_missing or rtsp_changed:
                        bump_refresh_slugs.append(phys.slug)
                        self._bump_strikes.pop(phys.slug, None)
        if self._started and "cameras" in raw:
            threading.Thread(target=self._purge_orphaned_thumb_dirs, name="thumb-orphan-purge", daemon=True).start()
        if bump_refresh_slugs and self._started:
            def _refresh_missing_baselines(slugs: list[str] = bump_refresh_slugs) -> None:
                for sl in slugs:
                    self.capture_bump_baseline(sl)
            threading.Thread(target=_refresh_missing_baselines, name="bump-baseline-refresh", daemon=True).start()
        if self._started and ("cameras" in raw or "driveBackupDir" in raw):
            self._trigger_preview_refresh_async()

    def _rehydrate_ring_index(self) -> None:
        phys_segs: dict[str, list[SegmentInfo]] = {}
        for phys in self._physical_cameras():
            cdir = self.ring_root / phys.slug
            cdir.mkdir(parents=True, exist_ok=True)
            segs: list[SegmentInfo] = []
            for p in sorted(cdir.glob("seg_*.ts")):
                start_ms = parse_segment_start_ms(p.name)
                if start_ms is None:
                    continue
                self.seen_files.add(str(p))
                segs.append(SegmentInfo(path=p, start_ms=start_ms, end_ms=start_ms + 2000, energy=0.0, camera=phys.name))
            phys_segs[phys.slug] = segs
        for cam in self.cameras:
            src_slug = self._source_slug_for(cam)
            base_segs = phys_segs.get(src_slug, [])
            self.ring_segments[cam.slug] = [
                SegmentInfo(path=s.path, start_ms=s.start_ms, end_ms=s.end_ms, energy=0.0, camera=cam.name)
                for s in base_segs
            ]

    def start_background(self) -> None:
        with self.lock:
            if self._started:
                return
            self._started = True
            self._preview_started_at_s = time.time()
            self._stop_event.clear()
            self._restart_capture_workers()
            poll_t = threading.Thread(target=self._segment_poll_loop, name="armory-cam-poller", daemon=True)
            poll_t.start()
            adb_t = threading.Thread(target=self._adb_timer_loop, name="wallboard-adb-timers", daemon=True)
            adb_t.start()
            backfill_t = threading.Thread(target=self.backfill_drive_clips, name="drive-clip-backfill", daemon=True)
            backfill_t.start()
            purge_t = threading.Thread(target=self._purge_orphaned_thumb_dirs, name="thumb-orphan-purge", daemon=True)
            purge_t.start()
            share_prune_t = threading.Thread(target=self._share_prune_loop, name="share-expiry-prune", daemon=True)
            share_prune_t.start()
            self._worker_threads = [t for t in self._worker_threads if t.is_alive()]
            self._worker_threads.extend([poll_t, adb_t, backfill_t, purge_t, share_prune_t])
            self.room_audio.start()
            self.cardio_nodes.start()
            if self._voice_autostart:
                self.voice.start()
                self.espnow_bridge.start()
                denon_t = threading.Thread(
                    target=self._denon_ip_control_watch_loop,
                    name="denon-ip-control-watch",
                    daemon=True,
                )
                denon_t.start()
                self._worker_threads.append(denon_t)
                guard_t = threading.Thread(
                    target=self.house_audio.denon.restore_stale_volume_guard,
                    name="denon-vol-guard-restore",
                    daemon=True,
                )
                guard_t.start()
                self._worker_threads.append(guard_t)
                no_sleep_t = threading.Thread(
                    target=self._startup_enforce_no_deep_sleep,
                    name="firetv-no-deep-sleep",
                    daemon=True,
                )
                no_sleep_t.start()
                self._worker_threads.append(no_sleep_t)
                idle_t = threading.Thread(
                    target=self._display_idle_watch_loop,
                    name="display-idle-watch",
                    daemon=True,
                )
                idle_t.start()
                self._worker_threads.append(idle_t)
        self.trigger_optiplex_config_backup_async()

    def _share_prune_loop(self) -> None:
        """Periodically remove expired share bundles (>7d) and sync GitHub Pages orphan repo."""
        if self._stop_event.wait(45.0):
            return
        while not self._stop_event.is_set():
            try:
                res = self.prune_expired_shares()
                if res.get("removed"):
                    self.log.info("Pruned expired shares: %s", res["removed"])
            except Exception as exc:
                self.log.warning("Share expiry prune loop error: %s", exc)
            if self._stop_event.wait(6 * 3600.0):
                break

    def _startup_enforce_no_deep_sleep(self) -> None:
        if self._stop_event.wait(3.0):
            return
        try:
            self.displays.enforce_no_deep_sleep_all(self.wallboard_cfg)
        except Exception as exc:
            self.log.debug("Startup no-deep-sleep enforcement error: %s", exc)

    def _display_idle_watch_loop(self) -> None:
        """Poll SmartSpin Roku power every 4s for physical-remote Denon sync, and run 60s idle auto-sleep."""
        if self._stop_event.wait(4.0):
            return
        last_idle_check_mono = 0.0
        while not self._stop_event.is_set():
            try:
                sync_res = self.displays.poll_spin_power_sync(force_recheck_sec=60.0)
                den_res = sync_res.get("denon") if isinstance(sync_res, dict) else None
                if (
                    isinstance(den_res, dict)
                    and sync_res.get("ok")
                    and den_res.get("via") not in (None, "noop_already_set")
                ):
                    self.log.info(
                        "SmartSpin TV power %s -> synced Denon Monitor Out to %s",
                        "ON" if sync_res.get("spinOn") else "OFF",
                        den_res.get("monitorOut"),
                    )
                    self.house_audio.invalidate_probe_cache()
            except Exception as exc:
                self.log.debug("SmartSpin power watcher error: %s", exc)

            now_m = time.monotonic()
            if last_idle_check_mono <= 0.0 or (now_m - last_idle_check_mono) >= 60.0:
                last_idle_check_mono = now_m
                try:
                    self.shows.check_arm_expiry()
                    if self.shows.is_armed() and not self.shows.is_active():
                        self.shows.maintain_armed_screens()
                except Exception as exc:
                    self.log.debug("Show arm keep-alive check error: %s", exc)
                try:
                    workout_active = bool(self.wallboard.workout_active or self.recording)
                    show_active = bool(self.shows.is_active())
                    show_armed = bool(self.shows.is_armed())
                    res = self.displays.check_idle_sleep(
                        workout_active=workout_active,
                        show_active=show_active,
                        show_armed=show_armed,
                    )
                    if res.get("slept"):
                        self.log.info(
                            "Display idle auto-sleep put %s to sleep: %s",
                            ", ".join(str(x) for x in res["slept"]),
                            res,
                        )
                except Exception as exc:
                    self.log.debug("Display idle watch error: %s", exc)
            if self._stop_event.wait(4.0):
                return

    def _denon_ip_control_watch_loop(self) -> None:
        """Self-healing watcher: verify & enforce Denon IP Control = Always On periodically."""
        reverify_interval_sec = 6 * 3600.0
        delay_sec = 5.0
        while not self._stop_event.is_set():
            if self._stop_event.wait(delay_sec):
                return
            cur_state = self.displays.get_denon_ip_control_state()
            state_name = cur_state.get("state")
            if state_name == "needs_review":
                return
            if state_name == "verified_always_on":
                try:
                    age_ms = time.time() * 1000.0 - float(cur_state.get("updatedAtMs") or 0.0)
                    if 0.0 <= age_ms < reverify_interval_sec * 1000.0:
                        delay_sec = 300.0
                        continue
                except (TypeError, ValueError):
                    pass
                delay_sec = 60.0
            else:
                delay_sec = 30.0
            if not self.displays.is_denon_tcp_reachable(timeout=0.8):
                continue
            if self._stop_event.wait(2.0):
                return
            try:
                res = self.displays.ensure_denon_ip_control_always_on(max_age_sec=reverify_interval_sec)
            except Exception as exc:
                self.log.debug("Denon IP Control watcher error: %s", exc)
                delay_sec = 60.0
                continue
            state = res.get("state")
            if state == "verified_always_on":
                if res.get("changed"):
                    self.log.info("Denon AVR-3313CI IP Control verified Always On: %s", res)
                    if self.ntfy_topic:
                        send_ntfy_alert(
                            self.ntfy_topic,
                            "Denon IP Control Enabled",
                            "Denon AVR-3313CI IP Control is now verified Always On. Voice 'Open the gym' can wake the Denon!",
                            tags="white_check_mark,loud_sound",
                        )
                else:
                    self.log.debug("Denon AVR-3313CI IP Control re-verified Always On")
                delay_sec = 300.0
                continue
            if state == "needs_review":
                self.log.info("Denon network web pages captured for review: %s", res)
                if self.ntfy_topic:
                    send_ntfy_alert(
                        self.ntfy_topic,
                        "Denon Network Setup Captured",
                        "Denon came online and its Network web pages were saved safely to denon_network_dump.json "
                        "(nothing modified). Tell Antigravity to inspect it, or set Setup > Network > IP Control > Always On on the Denon remote.",
                        tags="information_source,loud_sound",
                    )
                return
            delay_sec = 60.0

    def stop_background(self) -> None:
        t0 = time.monotonic()
        self.log.info("Shutting down ArmoryCamService background workers...")
        self._stop_event.set()
        self.shows.stop_active_show()
        self.cardio_nodes.stop()
        self.espnow_bridge.stop()
        self.voice.stop()
        self.room_audio.stop()
        self.thumb_store.close_all()
        self.live_hub.stop_all()
        with self._stream_lock:
            s_procs = [p for p, _ in self._stream_procs.values()]
            self._stream_procs.clear()
        for sp in s_procs:
            try:
                sp.terminate()
            except Exception:
                pass
        with self.lock:
            procs = list(self._procs.values()) + list(self._backup_procs.values())
            self._procs.clear()
            self._proc_urls.clear()
            self._backup_procs.clear()
            self._backup_proc_urls.clear()
            self._started = False
        for proc in procs:
            try:
                proc.terminate()
            except Exception:
                pass
        deadline = time.monotonic() + 2.5
        for proc in procs:
            rem = max(0.05, deadline - time.monotonic())
            try:
                proc.wait(timeout=rem)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        self.log.info("ArmoryCamService stopped in %.2fs", time.monotonic() - t0)

    def _stop_proc(self, slug: str) -> None:
        self._rtsp_gen[slug] = self._rtsp_gen.get(slug, 0) + 1
        self._proc_urls.pop(slug, None)
        self._worker_by_slug.pop(slug, None)
        self._proc_started_mono.pop(slug, None)
        proc = self._procs.pop(slug, None)
        if not proc:
            return
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    def _stop_backup_proc(self, slug: str) -> None:
        self._backup_gen[slug] = self._backup_gen.get(slug, 0) + 1
        self._backup_proc_urls.pop(slug, None)
        self._backup_worker_by_slug.pop(slug, None)
        proc = self._backup_procs.pop(slug, None)
        if not proc:
            return
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    def _cameras_needed_locked(self, now_mono: float | None = None) -> bool:
        """Return True when physical RTSP cameras should be running (24/7, live workout, or UI demand)."""
        if self.motion_record_247:
            return True
        if self.recording and not self.paused and bool(self.active_session_id):
            return True
        now_m = time.monotonic() if now_mono is None else float(now_mono)
        if now_m < self._live_demand_until_mono:
            return True
        if now_m < self._camera_stop_grace_until_mono:
            return True
        return False

    def wake_cameras(self, hold_sec: float = 45.0) -> None:
        """Spin up on-demand RTSP cameras for live view, snapshot, or alignment checks."""
        until_m = time.monotonic() + max(1.0, float(hold_sec))
        with self.lock:
            self._last_camera_ui_mono = time.monotonic()
            if until_m > self._live_demand_until_mono:
                self._live_demand_until_mono = until_m
            started = self._started
            if started:
                self._restart_capture_workers()

    def _probe_ffmpeg_cuda_hwaccel(self) -> bool:
        if self._cuda_hwaccel_ok is not None:
            return self._cuda_hwaccel_ok
        try:
            res = subprocess.run(
                [self.ffmpeg, "-hide_banner", "-hwaccels"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=3,
                **_subprocess_no_window_kwargs(),
            )
            ok = (res.returncode == 0) and any(
                ln.strip().lower() == "cuda" for ln in (res.stdout or "").splitlines()
            )
        except Exception:
            ok = False
        self._cuda_hwaccel_ok = ok
        return ok

    def _restart_capture_workers(self) -> None:
        phys_by_slug = {c.slug: c for c in self._physical_cameras()}
        need_cams = self._cameras_needed_locked()
        want_backup = (not need_cams) and bool(self.backup247_enabled)

        # 1. Stop conflicting workers first so cameras never see dual concurrent /ch0 clients
        for slug in list(self._procs.keys()):
            cur = phys_by_slug.get(slug)
            has_views = bool(cur and self._views_for_source(slug, enabled_only=True))
            if (not need_cams) or (not cur) or (not has_views) or (not cur.rtsp_url) or self._proc_urls.get(slug) != cur.rtsp_url:
                self._stop_proc(slug)

        for slug in list(self._backup_procs.keys()):
            cur = phys_by_slug.get(slug)
            has_views = bool(cur and self._views_for_source(slug, enabled_only=True))
            if (not want_backup) or (not cur) or (not has_views) or (not cur.rtsp_url) or self._backup_proc_urls.get(slug) != cur.rtsp_url:
                self._stop_backup_proc(slug)

        for cam in self.cameras:
            self.ring_segments.setdefault(cam.slug, [])
        self._worker_threads = [t for t in self._worker_threads if t.is_alive()]

        for cam in self._physical_cameras():
            (self.ring_root / cam.slug).mkdir(parents=True, exist_ok=True)
            has_views = bool(self._views_for_source(cam.slug, enabled_only=True))
            if need_cams and has_views and cam.rtsp_url:
                existing_t = self._worker_by_slug.get(cam.slug)
                if existing_t and existing_t.is_alive() and self._proc_urls.get(cam.slug) == cam.rtsp_url:
                    continue
                self.cam_connected[cam.slug] = False
                self._proc_urls[cam.slug] = cam.rtsp_url
                gen = self._rtsp_gen.get(cam.slug, 0) + 1
                self._rtsp_gen[cam.slug] = gen
                t = threading.Thread(
                    target=self._rtsp_capture_loop,
                    args=(cam, gen),
                    name=f"rtsp-{cam.slug}",
                    daemon=True,
                )
                t.start()
                self._worker_by_slug[cam.slug] = t
                self._worker_threads.append(t)
            elif want_backup and has_views and cam.rtsp_url:
                self.cam_connected[cam.slug] = False
                existing_bt = self._backup_worker_by_slug.get(cam.slug)
                if existing_bt and existing_bt.is_alive() and self._backup_proc_urls.get(cam.slug) == cam.rtsp_url:
                    continue
                self._backup_proc_urls[cam.slug] = cam.rtsp_url
                bgen = self._backup_gen.get(cam.slug, 0) + 1
                self._backup_gen[cam.slug] = bgen
                bt = threading.Thread(
                    target=self._backup_capture_loop,
                    args=(cam, bgen),
                    name=f"backup247-{cam.slug}",
                    daemon=True,
                )
                bt.start()
                self._backup_worker_by_slug[cam.slug] = bt
                self._worker_threads.append(bt)
            else:
                self.cam_connected[cam.slug] = False

    def _backup_capture_loop(self, cam: CameraConfig, gen: int = 0) -> None:
        """Pure -c:v copy 24/7 raw backup loop writing 5-min .ts chunks directly to S: HDD."""
        out_dir = self.backup247_root / cam.slug
        out_dir.mkdir(parents=True, exist_ok=True)
        pattern = str(out_dir / "raw_%Y%m%d_%H%M%S.ts")
        backoff = 2.0
        while not self._stop_event.is_set():
            with self.lock:
                if gen and self._backup_gen.get(cam.slug) != gen:
                    return
                cur = next((c for c in self.cameras if c.slug == cam.slug), None)
                has_views = bool(cur and not self._is_virtual(cur) and self._views_for_source(cam.slug, enabled_only=True))
                want_backup = (not self._cameras_needed_locked()) and bool(self.backup247_enabled)
                if not want_backup or not cur or not has_views or cur.rtsp_url != cam.rtsp_url or not self._started:
                    return
                chunk_sec = int(self.backup247_chunk_sec)

            cmd = [
                self.ffmpeg,
                "-hide_banner",
                "-loglevel",
                "warning",
                "-rtsp_transport",
                "tcp",
                "-timeout",
                "10000000",
                "-fflags",
                "+genpts",
                "-i",
                cam.rtsp_url,
                "-map",
                "0:v:0",
                "-map",
                "0:a:0?",
                "-c:v",
                "copy",
                "-c:a",
                "copy",
                "-f",
                "segment",
                "-segment_time",
                str(chunk_sec),
                "-segment_format",
                "mpegts",
                "-reset_timestamps",
                "1",
                "-strftime",
                "1",
                pattern,
            ]
            t_start = time.time()
            proc = None
            err_lines: list[str] = []
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    **_subprocess_priority_kwargs("above_normal"),
                )
                _assign_child_to_job(proc)
                stale_proc = False
                prev_proc = None
                with self.lock:
                    want_backup_now = (not self._cameras_needed_locked()) and bool(self.backup247_enabled)
                    if (gen and self._backup_gen.get(cam.slug) != gen) or not want_backup_now or not self._started:
                        stale_proc = True
                    else:
                        prev = self._backup_procs.get(cam.slug)
                        if prev is not None and prev is not proc and prev.poll() is None:
                            prev_proc = prev
                        self._backup_procs[cam.slug] = proc
                if stale_proc:
                    try:
                        proc.terminate()
                        proc.wait(timeout=2)
                    except Exception:
                        try:
                            proc.kill()
                        except Exception:
                            pass
                    return
                if prev_proc is not None:
                    try:
                        prev_proc.terminate()
                        prev_proc.wait(timeout=2)
                    except Exception:
                        try:
                            prev_proc.kill()
                        except Exception:
                            pass
                if proc.stderr is not None:
                    for line in proc.stderr:
                        if self._stop_event.is_set():
                            break
                        txt = line.decode("utf-8", errors="ignore").strip()
                        if txt:
                            err_lines.append(txt)
                            if len(err_lines) > 6:
                                del err_lines[:-6]
                proc.wait(timeout=3)
                with self.lock:
                    if self._backup_procs.get(cam.slug) is proc:
                        self._backup_procs.pop(cam.slug, None)
                if self._stop_event.is_set():
                    return
                if err_lines and (time.time() - t_start) < 10.0:
                    self.log.warning("[%s] 24/7 backup FFmpeg exited (%s): %s", cam.name, proc.returncode, err_lines[-1])
            except Exception as exc:
                self.log.warning("[%s] 24/7 backup worker error: %s", cam.name, exc)
            finally:
                with self.lock:
                    if self._backup_procs.get(cam.slug) is proc:
                        self._backup_procs.pop(cam.slug, None)
                if proc and proc.poll() is None:
                    try:
                        proc.terminate()
                        proc.wait(timeout=2)
                    except Exception:
                        try:
                            proc.kill()
                        except Exception:
                            pass

            with self.lock:
                if gen and self._backup_gen.get(cam.slug) != gen:
                    return
            uptime = time.time() - t_start
            backoff = 2.0 if uptime > 20.0 else min(15.0, backoff * 1.5)
            self._stop_event.wait(backoff)

    def _rtsp_capture_loop(self, cam: CameraConfig, gen: int = 0) -> None:
        out_dir = self.ring_root / cam.slug
        out_dir.mkdir(parents=True, exist_ok=True)
        pattern = str(out_dir / "seg_%Y%m%d_%H%M%S.ts")
        backoff = 2.0
        use_cuda = self._probe_ffmpeg_cuda_hwaccel()
        while not self._stop_event.is_set():
            with self.lock:
                if gen and self._rtsp_gen.get(cam.slug) != gen:
                    return
                cur = next((c for c in self.cameras if c.slug == cam.slug), None)
                has_views = bool(cur and not self._is_virtual(cur) and self._views_for_source(cam.slug, enabled_only=True))
                need_cams = self._cameras_needed_locked()
                if not need_cams or not cur or not has_views or cur.rtsp_url != cam.rtsp_url or not self._started:
                    self.cam_connected[cam.slug] = False
                    return
            # Single RTSP connection outputting both 2s MPEG-TS ring segments AND 6fps MJPEG preview frames.
            cmd = [
                self.ffmpeg,
                "-hide_banner",
                "-loglevel",
                "warning",
                *(["-hwaccel", "cuda"] if use_cuda else []),
                "-rtsp_transport",
                "tcp",
                "-timeout",
                "10000000",
                "-fflags",
                "+genpts",
                "-i",
                cam.rtsp_url,
                "-map",
                "0:v:0",
                "-c:v",
                "copy",
                "-an",
                "-f",
                "segment",
                "-segment_time",
                "2",
                "-segment_format",
                "mpegts",
                "-reset_timestamps",
                "1",
                "-strftime",
                "1",
                pattern,
                "-map",
                "0:v:0",
                "-an",
                "-vf",
                "fps=6,scale=960:-2",
                "-q:v",
                "7",
                "-f",
                "mpjpeg",
                "pipe:1",
            ]
            t_start = time.time()
            proc = None
            err_lines: list[str] = []
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    **_subprocess_priority_kwargs("above_normal"),
                )
                _assign_child_to_job(proc)
                stale_proc = False
                prev_proc = None
                with self.lock:
                    if (gen and self._rtsp_gen.get(cam.slug) != gen) or not self._cameras_needed_locked() or not self._started:
                        stale_proc = True
                    else:
                        prev = self._procs.get(cam.slug)
                        if prev is not None and prev is not proc and prev.poll() is None:
                            prev_proc = prev
                        self._procs[cam.slug] = proc
                        self._proc_started_mono[cam.slug] = time.monotonic()
                        self._last_frame_mono[cam.slug] = 0.0
                        self._last_seg_mono[cam.slug] = 0.0
                if stale_proc:
                    try:
                        proc.terminate()
                        proc.wait(timeout=2)
                    except Exception:
                        try:
                            proc.kill()
                        except Exception:
                            pass
                    return
                if prev_proc is not None:
                    try:
                        prev_proc.terminate()
                        prev_proc.wait(timeout=2)
                    except Exception:
                        try:
                            prev_proc.kill()
                        except Exception:
                            pass

                def drain_stderr(pipe=proc.stderr, sink=err_lines):
                    if not pipe:
                        return
                    try:
                        for line in pipe:
                            txt = line.decode("utf-8", errors="ignore").strip()
                            if txt:
                                sink.append(txt)
                                if len(sink) > 6:
                                    del sink[:-6]
                    except Exception:
                        pass

                err_t = threading.Thread(target=drain_stderr, daemon=True)
                err_t.start()

                buf = bytearray()
                got_frame = False
                assert proc.stdout is not None
                while not self._stop_event.is_set():
                    chunk = proc.stdout.read(8192)
                    if not chunk:
                        break
                    buf.extend(chunk)
                    while True:
                        s = buf.find(b"\xff\xd8")
                        if s < 0:
                            if len(buf) > 65_536:
                                del buf[:-2]
                            break
                        e = buf.find(b"\xff\xd9", s + 2)
                        if e < 0:
                            if s > 0:
                                del buf[:s]
                            break
                        jpg = bytes(buf[s : e + 2])
                        del buf[: e + 2]
                        if not got_frame:
                            got_frame = True
                            self.cam_connected[cam.slug] = True
                        self._last_frame_mono[cam.slug] = time.monotonic()
                        self.live_hub.publish_frame(cam.slug, jpg)

                proc.wait(timeout=3)
                err_t.join(timeout=1)
                self.cam_connected[cam.slug] = False
                with self.lock:
                    if self._procs.get(cam.slug) is proc:
                        self._procs.pop(cam.slug, None)
                        self._proc_started_mono.pop(cam.slug, None)
                if self._stop_event.is_set():
                    return
                if err_lines:
                    self.log.warning("[%s] FFmpeg exited (%s): %s", cam.name, proc.returncode, err_lines[-1])
                if use_cuda and not got_frame and (time.time() - t_start) < 6.0 and proc.returncode not in (None, 0):
                    self.log.warning("[%s] Disabling -hwaccel cuda after fast failure; falling back to CPU decode", cam.name)
                    use_cuda = False
            except Exception as exc:
                self.cam_connected[cam.slug] = False
                self.log.warning("[%s] RTSP worker error: %s", cam.name, exc)
            finally:
                if proc and proc.poll() is None:
                    try:
                        proc.terminate()
                        proc.wait(timeout=2)
                    except Exception:
                        try:
                            proc.kill()
                        except Exception:
                            pass

            with self.lock:
                if gen and self._rtsp_gen.get(cam.slug) != gen:
                    return
            uptime = time.time() - t_start
            backoff = 2.0 if uptime > 20.0 else min(15.0, backoff * 1.5)
            self._stop_event.wait(backoff)

    def _adb_timer_loop(self) -> None:
        """Runs Wallboard idle/post-workout ADB sleep checks off the DVR segment poller thread."""
        while not self._stop_event.is_set():
            try:
                with self.lock:
                    wb_cfg = WallboardConfig.from_dict(self.wallboard_cfg.to_dict())
                    disp_idle = int(self.displays.get_config().idle_sleep_sec or 3600)
                if disp_idle <= 0:
                    disp_idle = 3600
                with self.wallboard.cond:
                    last_active_ms = self.wallboard.last_active_push_ms
                    last_activity_ms = self.wallboard.last_meaningful_activity_ms
                    workout_active = self.wallboard.workout_active
                replay_active = self.wallboard.has_active_replay()
                show_armed = bool(self.shows.is_armed() or self.shows.is_active())
                res = self.adb.check_timers(
                    wb_cfg,
                    last_active_ms,
                    workout_active,
                    last_activity_ms=last_activity_ms,
                    active_no_progress_sec=max(wb_cfg.idle_sleep_sec, 1200),
                    manual_standby_sleep_sec=disp_idle,
                    replay_active=replay_active,
                    show_armed=show_armed,
                )
                if isinstance(res, dict) and res.get("ok") and not res.get("skipped"):
                    self.log.info("Wallboard ADB auto-sleep: %s (%s)", res.get("message", res), self.adb.last_action)
                    force_clear = "workout_no_progress_timeout" in str(self.adb.last_action or "")
                    if self.wallboard.clear_stale_active(wb_cfg.idle_sleep_sec, force=force_clear):
                        self.voice.set_wallboard_active(False)
                        self._clear_denon_workout_audio_key(revert_cardio=True)
            except Exception as exc:
                self.log.debug("ADB timer loop error: %s", exc)
            self._stop_event.wait(2.0)

    def check_camera_stall_watchdog(
        self,
        now_mono: float | None = None,
        *,
        stall_sec: float = 20.0,
    ) -> list[str]:
        """Kill & trigger auto-reconnect for any physical camera whose FFmpeg process hung silently.

        Detects stalls where FFmpeg stays alive (blocking `proc.stdout.read`) without emitting
        either fresh MJPEG preview frames or non-empty `.ts` ring segments for `>= stall_sec`.
        """
        now_m = time.monotonic() if now_mono is None else float(now_mono)
        threshold = max(5.0, float(stall_sec))
        to_kill: list[tuple[CameraConfig, subprocess.Popen[bytes], float, float]] = []
        with self.lock:
            phys_cams = [c for c in self._physical_cameras() if c.enabled]
            for cam in phys_cams:
                proc = self._procs.get(cam.slug)
                started = float(self._proc_started_mono.get(cam.slug, 0.0) or 0.0)
                if proc is None or started <= 0.0:
                    continue
                try:
                    if proc.poll() is not None:
                        continue
                except Exception:
                    continue
                uptime = now_m - started
                if uptime < threshold:
                    continue
                last_frame = float(self._last_frame_mono.get(cam.slug, 0.0) or 0.0)
                last_seg = float(self._last_seg_mono.get(cam.slug, 0.0) or 0.0)
                frame_age = (now_m - last_frame) if last_frame > 0.0 else uptime
                seg_age = (now_m - last_seg) if last_seg > 0.0 else uptime
                if frame_age >= threshold or seg_age >= threshold:
                    self.cam_connected[cam.slug] = False
                    self._procs.pop(cam.slug, None)
                    self._proc_started_mono.pop(cam.slug, None)
                    self._cam_watchdog_restarts[cam.slug] = self._cam_watchdog_restarts.get(cam.slug, 0) + 1
                    to_kill.append((cam, proc, frame_age, seg_age))

        restarted: list[str] = []
        for cam, proc, frame_age, seg_age in to_kill:
            self.log.warning(
                "[%s] RTSP stall watchdog: killing hung FFmpeg PID=%s (frame_age=%.1fs, seg_age=%.1fs)",
                cam.name,
                getattr(proc, "pid", "?"),
                frame_age,
                seg_age,
            )
            try:
                proc.kill()
            except Exception:
                pass
            restarted.append(cam.slug)
        return restarted

    def _is_source_connected_locked(self, src_slug: str, now_mono: float | None = None) -> bool:
        """Return True only when the physical camera is connected AND its latest frame is fresh."""
        if not self.cam_connected.get(src_slug, False):
            return False
        last_frame = float(self._last_frame_mono.get(src_slug, 0.0) or 0.0)
        if last_frame > 0.0:
            now_m = time.monotonic() if now_mono is None else float(now_mono)
            if (now_m - last_frame) > 15.0:
                return False
        return True

    def _segment_poll_loop(self) -> None:
        last_prune = 0.0
        last_bump = 0.0
        while not self._stop_event.is_set():
            now = time.time()
            try:
                with self.lock:
                    if not self.motion_record_247:
                        self._restart_capture_workers()
                    need_cams = self._cameras_needed_locked()
                    phys_cams = self._physical_cameras() if need_cams else []
                for cam in phys_cams:
                    try:
                        self._ingest_closed_segments(cam, now, compute_energy=True)
                    except Exception as exc:
                        self.log.exception("[%s] Segment ingest error: %s", cam.name, exc)
                if need_cams:
                    try:
                        self.check_camera_stall_watchdog()
                    except Exception as exc:
                        self.log.debug("Camera stall watchdog error: %s", exc)
                    if now - last_bump > 30.0:
                        last_bump = now
                        try:
                            self.check_camera_bump_background(now)
                        except Exception as exc:
                            self.log.debug("Background bump check error: %s", exc)
                    enabled_phys_slugs = [c.slug for c in phys_cams if c.enabled]
                    should_refresh_preview = False
                    with self.lock:
                        if enabled_phys_slugs:
                            if self._preview_last_refresh_s == 0.0:
                                all_conn = all(self.cam_connected.get(s, False) for s in enabled_phys_slugs)
                                any_ready = any(
                                    self.cam_connected.get(s, False) or bool(self.ring_segments.get(s))
                                    for s in enabled_phys_slugs
                                )
                                if all_conn or (any_ready and (now - self._preview_started_at_s) >= 12.0):
                                    self._preview_last_refresh_s = now
                                    should_refresh_preview = True
                            elif (
                                (now - self._preview_last_refresh_s) >= PREVIEW_DRIVE_INTERVAL_SEC
                                and not (self.recording and not self.paused)
                            ):
                                self._preview_last_refresh_s = now
                                should_refresh_preview = True
                    if should_refresh_preview:
                        try:
                            self._trigger_preview_refresh_async()
                        except Exception as exc:
                            self.log.debug("Preview refresh trigger error: %s", exc)
                if now - last_prune > 60.0:
                    last_prune = now
                    try:
                        self._prune_storage(now)
                    except Exception as exc:
                        self.log.exception("Storage prune error: %s", exc)
                try:
                    self.check_orphaned_recording_watchdog()
                except Exception as exc:
                    self.log.debug("Orphaned recording watchdog error: %s", exc)
                self._last_poll_ok_ms = int(time.time() * 1000)
            except Exception as exc:
                self.log.exception("Segment poll loop unexpected error: %s", exc)
            self._stop_event.wait(0.8)

    def _ingest_closed_segments(
        self,
        cam: CameraConfig,
        now_s: float,
        *,
        compute_energy: bool = True,
    ) -> None:
        cdir = self.ring_root / cam.slug
        if not cdir.exists():
            return
        files = sorted(cdir.glob("seg_*.ts"))
        for p in files:
            key = str(p)
            if key in self.seen_files:
                continue
            try:
                st = p.stat()
            except FileNotFoundError:
                continue
            if st.st_size == 0 and (now_s - st.st_mtime) > 30.0:
                try:
                    p.unlink(missing_ok=True)
                except OSError:
                    pass
                continue
            if now_s - st.st_mtime < 0.7 or st.st_size < 1024:
                continue
            self._last_seg_mono[cam.slug] = time.monotonic()
            start_ms = parse_segment_start_ms(p.name)
            if start_ms is None:
                start_ms = int(st.st_mtime * 1000) - 2000
            with self.lock:
                views = self._views_for_source(cam.slug, enabled_only=True)
            if not views:
                with self.lock:
                    self.seen_files.add(key)
                continue

            if compute_energy:
                ram_jpgs = self.live_hub.sample_frames_for_window(cam.slug, start_ms, start_ms + 2000, max_frames=4)
                dur_ms = 2000
                raw_frames = []
                first_full = None
                if len(ram_jpgs) >= 2:
                    for jbytes in ram_jpgs:
                        dec = cv2.imdecode(np.frombuffer(jbytes, dtype=np.uint8), cv2.IMREAD_COLOR)
                        if dec is not None and dec.size > 0:
                            if first_full is None and not self._is_corrupted_h264_frame(dec):
                                first_full = dec
                            if dec.shape[1] > 480:
                                h2 = max(2, int(round(dec.shape[0] * (480.0 / float(dec.shape[1])))))
                                raw_frames.append(cv2.resize(dec, (480, h2), interpolation=cv2.INTER_AREA))
                            else:
                                raw_frames.append(dec)
                if len(raw_frames) < 2:
                    dur_ms, raw_frames, first_full = extract_ts_sampled_frames_with_head(p)
            else:
                dur_ms, raw_frames, first_full = 2000, [], None
            rot_cache: dict[tuple[int, float], list[np.ndarray]] = {}
            view_results: list[tuple[CameraConfig, SegmentInfo]] = []
            for v in views:
                if raw_frames:
                    rot_v = normalize_rotate(v.rotate)
                    tilt_v = normalize_tilt(v.tilt)
                    tkey = (rot_v, tilt_v)
                    if tkey not in rot_cache:
                        rot_cache[tkey] = (
                            [
                                apply_frame_transform(frm, rotate=rot_v, tilt=tilt_v, apply_crop=False)
                                for frm in raw_frames
                            ]
                            if tkey != (0, 0.0)
                            else raw_frames
                        )
                    tframes = rot_cache[tkey]
                    prev_entry = self._last_seg_frame.get((v.slug, rot_v, tilt_v))
                    prev_frm = (
                        prev_entry[1]
                        if prev_entry is not None and 0 < (start_ms - prev_entry[0]) <= 6000
                        else None
                    )
                    energy = (
                        compute_motion_energy_from_frames(
                            tframes, roi=v.effective_roi(), exclusions=v.exclusions, prev_frame=prev_frm
                        )
                        if tframes
                        else 0.0
                    )
                    if tframes:
                        self._last_seg_frame[(v.slug, rot_v, tilt_v)] = (start_ms + dur_ms, tframes[-1])
                else:
                    energy = 0.0
                info = SegmentInfo(
                    path=p,
                    start_ms=start_ms,
                    end_ms=start_ms + dur_ms,
                    energy=energy,
                    camera=v.name,
                )
                view_results.append((v, info))

            archived_views: list[tuple[CameraConfig, SegmentInfo]] = []
            with self.lock:
                self.seen_files.add(key)
                for v, info in view_results:
                    if compute_energy:
                        self.latest_energy[v.slug] = info.energy
                    bucket = self.ring_segments.setdefault(v.slug, [])
                    bucket.append(info)
                    if len(bucket) > 600:
                        del bucket[:-600]
                if self.recording and not self.paused and self.active_session_id:
                    for v, info in view_results:
                        self._copy_segment_to_session(self.active_session_id, v, info)
                    archived_views = list(view_results)
                elif self.motion_record_247 and compute_energy and view_results:
                    triggered = False
                    for v, info in view_results:
                        soft_th = max(1.0, float(v.motion_threshold) * 0.65)
                        hard_th = max(1.8, float(v.motion_threshold) * 0.95)
                        if info.energy >= soft_th:
                            self._motion_soft_streak[v.slug] = self._motion_soft_streak.get(v.slug, 0) + 1
                        else:
                            self._motion_soft_streak[v.slug] = 0
                        if info.energy >= hard_th or self._motion_soft_streak.get(v.slug, 0) >= 2:
                            triggered = True
                    seg_s0 = view_results[0][1].start_ms
                    seg_e0 = view_results[0][1].end_ms
                    if triggered:
                        motion_sid = f"motion_{datetime.fromtimestamp(seg_s0 / 1000.0).strftime('%Y-%m-%d')}"
                        self._ensure_motion_session_meta(motion_sid, seg_s0)
                        was_idle = seg_s0 > self._motion_archive_until_ms
                        self._motion_archive_until_ms = max(
                            self._motion_archive_until_ms, seg_e0 + MOTION_POST_ROLL_SEC * 1000
                        )
                        if was_idle:
                            pre_cutoff = seg_s0 - (MOTION_PRE_ROLL_SEC * 1000)
                            for c_all in self.cameras:
                                if not c_all.enabled:
                                    continue
                                for r_seg in self.ring_segments.get(c_all.slug, []):
                                    if r_seg.end_ms >= pre_cutoff and r_seg.start_ms <= seg_e0:
                                        self._copy_segment_to_session(motion_sid, c_all, r_seg)
                    if seg_s0 <= self._motion_archive_until_ms:
                        motion_sid = f"motion_{datetime.fromtimestamp(seg_s0 / 1000.0).strftime('%Y-%m-%d')}"
                        self._ensure_motion_session_meta(motion_sid, seg_s0)
                        for v, info in view_results:
                            self._copy_segment_to_session(motion_sid, v, info)
                        archived_views = list(view_results)

            # Pre-cache ONE adaptive raw720 key-thumb per physical camera (shared by all virtual crops).
            # Saves on motion, visual frame diff, >=60s static heartbeat, or first segment.
            if archived_views:
                self.room_audio.mark_activity(hold_sec=45.0)
                if first_full is not None and not self._is_corrupted_h264_frame(first_full):
                    seg_info = archived_views[0][1]
                    max_energy = max(info.energy for _, info in archived_views)
                    gray_small = cv2.cvtColor(
                        cv2.resize(first_full, (160, 90), interpolation=cv2.INTER_AREA),
                        cv2.COLOR_BGR2GRAY,
                    )
                    prev = self._last_thumb_saved.get(cam.slug)
                    should_save = prev is None
                    if not should_save and prev is not None:
                        prev_ms, prev_gray = prev
                        if (seg_info.start_ms - prev_ms) >= int(THUMB_STATIC_HEARTBEAT_SEC * 1000):
                            should_save = True
                        elif max_energy >= THUMB_MOTION_ENERGY_MIN:
                            should_save = True
                        else:
                            diff = float(np.mean(np.abs(gray_small.astype(np.float32) - prev_gray.astype(np.float32))))
                            if diff >= THUMB_VISUAL_DIFF_MIN:
                                should_save = True
                    if should_save:
                        raw_jpg = self._encode_raw_thumb_jpeg(first_full)
                        if raw_jpg:
                            try:
                                self.thumb_store.put(
                                    cam.slug,
                                    THUMB_RAW_KEY,
                                    seg_info.path.stem,
                                    seg_info.start_ms,
                                    raw_jpg,
                                )
                                self._last_thumb_saved[cam.slug] = (seg_info.start_ms, gray_small)
                            except Exception:
                                pass

    def _ensure_motion_session_meta(self, motion_sid: str, started_ms: int) -> None:
        sdir = self.tapes_root / safe_slug(motion_sid, "motion")
        sdir.mkdir(parents=True, exist_ok=True)
        meta_path = sdir / "session.json"
        if not meta_path.is_file():
            try:
                meta_path.write_text(
                    json.dumps(
                        {
                            "sessionId": motion_sid,
                            "name": "24/7 Motion",
                            "kind": "motion",
                            "startedMs": int(started_ms),
                        }
                    ),
                    encoding="utf-8",
                )
            except OSError:
                pass

    def _copy_segment_to_session(self, session_id: str, cam: CameraConfig, info: SegmentInfo) -> None:
        clean_id = safe_slug(session_id, "session")
        media_slug = self._source_slug_for(cam)
        sdir = self.tapes_root / clean_id / media_slug
        sdir.mkdir(parents=True, exist_ok=True)
        dst = sdir / info.path.name
        if not dst.exists() and info.path.exists():
            try:
                os.link(info.path, dst)
            except OSError:
                try:
                    shutil.copy2(info.path, dst)
                except OSError:
                    return
        motion_file = self.tapes_root / clean_id / "motion.jsonl"
        seen_set = self._copied_session_keys.get(clean_id)
        if seen_set is None:
            seen_set = set()
            if motion_file.is_file():
                try:
                    for line in motion_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                        if not line.strip():
                            continue
                        obj = json.loads(line)
                        seen_set.add((str(obj.get("slug") or obj.get("camera") or ""), str(obj.get("file") or "")))
                except Exception:
                    pass
            self._copied_session_keys[clean_id] = seen_set
        dedup_key = (cam.slug, info.path.name)
        if dedup_key in seen_set:
            return
        seen_set.add(dedup_key)
        sample = {
            "camera": cam.name,
            "slug": cam.slug,
            "file": info.path.name,
            "startMs": info.start_ms,
            "endMs": info.end_ms,
            "energy": info.energy,
            "v": MOTION_RESCAN_VERSION,
        }
        try:
            with motion_file.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(sample) + "\n")
        except OSError as exc:
            self.log.debug("Failed writing motion.jsonl: %s", exc)

    def _purge_orphaned_thumb_dirs(self) -> int:
        """Delete legacy loose-JPEG camera subdirectories under `thumbs_root`."""
        return self.thumb_store.purge_legacy_jpg_dirs()

    def _prune_ring(self, now_s: float) -> None:
        ring_cutoff = now_s - max(RING_KEEP_MIN_SEC, self.pre_roll_sec * 2)
        with self.lock:
            phys_cams = self._physical_cameras()
        live_paths: set[str] = set()
        for cam in phys_cams:
            cdir = self.ring_root / cam.slug
            if not cdir.is_dir():
                continue
            try:
                with os.scandir(cdir) as entries:
                    for ent in entries:
                        if not ent.name.startswith("seg_") or not ent.name.endswith(".ts"):
                            continue
                        try:
                            if ent.stat(follow_symlinks=False).st_mtime < ring_cutoff:
                                Path(ent.path).unlink(missing_ok=True)
                            else:
                                live_paths.add(ent.path)
                        except OSError:
                            pass
            except OSError:
                pass
        with self.lock:
            cutoff_ms = int(ring_cutoff * 1000)
            for slug, segs in self.ring_segments.items():
                self.ring_segments[slug] = [s for s in segs if s.end_ms >= cutoff_ms]
            self.seen_files.intersection_update(live_paths)

    def _prune_long_term(self, now_s: float) -> None:
        tape_cutoff = now_s - (self.retention_days * 86_400)
        active_slug = safe_slug(self.active_session_id, "session") if self.active_session_id else ""
        if self.tapes_root.is_dir():
            try:
                with os.scandir(self.tapes_root) as entries:
                    for ent in entries:
                        if not ent.is_dir(follow_symlinks=False) or ent.name == active_slug:
                            continue
                        try:
                            if ent.stat(follow_symlinks=False).st_mtime < tape_cutoff:
                                shutil.rmtree(ent.path, ignore_errors=True)
                        except OSError:
                            pass
            except OSError:
                pass

        # Tapes GB cap (oldest motion_* dirs pruned first before workout tapes; protects active + recent 2d motion)
        if self.tapes_root.is_dir() and self.tapes_max_gb > 0:
            try:
                cap_bytes = max(1 * (1024**3), int(float(self.tapes_max_gb) * (1024**3)))
                keep_motion = {
                    f"motion_{datetime.fromtimestamp(now_s).strftime('%Y-%m-%d')}",
                    f"motion_{datetime.fromtimestamp(now_s - 86_400).strftime('%Y-%m-%d')}",
                }
                tape_dirs: list[tuple[int, float, str, str, int]] = []
                total_tapes_bytes = 0
                with os.scandir(self.tapes_root) as entries:
                    for ent in entries:
                        if not ent.is_dir(follow_symlinks=False):
                            continue
                        dir_bytes = 0
                        for dp, _, fns in os.walk(ent.path):
                            for fn in fns:
                                try:
                                    dir_bytes += os.path.getsize(os.path.join(dp, fn))
                                except OSError:
                                    pass
                        total_tapes_bytes += dir_bytes
                        if ent.name == active_slug or ent.name in keep_motion:
                            continue
                        try:
                            mt = ent.stat(follow_symlinks=False).st_mtime
                        except OSError:
                            mt = 0.0
                        # Priority 0: motion_* security dirs (prune oldest first); Priority 1: workout session tapes
                        is_motion = ent.name.startswith("motion_")
                        prio = 0 if is_motion else 1
                        tape_dirs.append((prio, mt, ent.name, ent.path, dir_bytes))
                if total_tapes_bytes > cap_bytes:
                    tape_dirs.sort(key=lambda x: (x[0], x[2] if x[0] == 0 else "", x[1]))
                    for _, _, dname, spath, dbytes in tape_dirs:
                        if total_tapes_bytes <= cap_bytes:
                            break
                        shutil.rmtree(spath, ignore_errors=True)
                        total_tapes_bytes -= dbytes
                        self.log.info(
                            "Pruned tape dir %s (%.2f GB) to stay under %.1f GB cap",
                            dname,
                            dbytes / (1024**3),
                            self.tapes_max_gb,
                        )
            except OSError:
                pass

        # Free-disk safety trim (< 15 GB free -> prune oldest inactive tapes)
        try:
            min_free = 15 * (1024**3)
            if self.tapes_root.is_dir() and shutil.disk_usage(self.root).free < min_free:
                cands: list[tuple[float, str]] = []
                with os.scandir(self.tapes_root) as entries:
                    for ent in entries:
                        if ent.is_dir(follow_symlinks=False) and ent.name != active_slug:
                            try:
                                cands.append((ent.stat(follow_symlinks=False).st_mtime, ent.path))
                            except OSError:
                                pass
                cands.sort(key=lambda x: x[0])
                for _, spath in cands:
                    if shutil.disk_usage(self.root).free >= min_free:
                        break
                    shutil.rmtree(spath, ignore_errors=True)
        except OSError:
            pass

        self.thumb_store.prune(self.retention_days, now_s, max_gb=self.thumbs_max_gb)

        self.room_audio.prune(now_s, self.retention_days, max_gb=self.audio_tapes_max_gb)

        if self.backup247_enabled and self.backup247_root.is_dir():
            try:
                try:
                    from .nightly_motion_compactor import enforce_raw_storage_cap
                except ImportError:
                    from nightly_motion_compactor import enforce_raw_storage_cap
                enforce_raw_storage_cap(self.backup247_root, self.backup247_max_raw_gb)
            except Exception as exc:
                self.log.debug("Raw 24/7 storage cap check error: %s", exc)

        if self.previews_root.is_dir():
            prev_cutoff = now_s - PREVIEW_KEEP_SEC
            kept_previews: list[tuple[float, Path]] = []
            try:
                with os.scandir(self.previews_root) as entries:
                    for ent in entries:
                        if not ent.is_file(follow_symlinks=False):
                            continue
                        p = Path(ent.path)
                        if ent.name.startswith("."):
                            try:
                                if ent.stat(follow_symlinks=False).st_mtime < now_s - 300:
                                    p.unlink(missing_ok=True)
                            except OSError:
                                pass
                            continue
                        if not ent.name.endswith(".mp4"):
                            continue
                        try:
                            mtime = ent.stat(follow_symlinks=False).st_mtime
                        except OSError:
                            continue
                        if mtime < prev_cutoff:
                            try:
                                p.unlink(missing_ok=True)
                            except OSError:
                                pass
                        else:
                            kept_previews.append((mtime, p))
            except OSError:
                pass
            if len(kept_previews) > PREVIEW_MAX_FILES:
                kept_previews.sort(key=lambda item: item[0])
                for _, stale_p in kept_previews[: len(kept_previews) - PREVIEW_MAX_FILES]:
                    try:
                        stale_p.unlink(missing_ok=True)
                    except OSError:
                        pass

    def _prune_storage(self, now_s: float, *, force_long: bool = False) -> None:
        self._prune_ring(now_s)
        now_m = time.monotonic()
        if force_long or self._last_long_prune_mono == 0.0 or (now_m - self._last_long_prune_mono) >= 900.0:
            self._last_long_prune_mono = now_m
            self._prune_long_term(now_s)

    def _active_session_state_path(self) -> Path:
        return self.root / "active_session.json"

    def _persist_active_session_locked(self) -> None:
        state_path = self._active_session_state_path()
        try:
            if self.recording and self.active_session_id:
                payload = {
                    "sessionId": self.active_session_id,
                    "name": self.active_session_name,
                    "recording": True,
                    "paused": bool(self.paused),
                    "updatedAtMs": int(time.time() * 1000),
                }
                tmp = state_path.with_name(f".{state_path.name}.{uuid.uuid4().hex[:8]}.tmp")
                tmp.write_text(json.dumps(payload), encoding="utf-8")
                tmp.replace(state_path)
                self._last_session_persist_mono = time.monotonic()
            else:
                state_path.unlink(missing_ok=True)
                self._last_session_persist_mono = 0.0
        except OSError as exc:
            self.log.warning("Failed to persist active_session.json: %s", exc)

    def _restore_active_session_if_fresh(self) -> None:
        state_path = self._active_session_state_path()
        if not state_path.is_file():
            return
        try:
            raw = json.loads(state_path.read_text(encoding="utf-8"))
        except Exception as exc:
            self.log.warning("Ignoring unreadable active_session.json: %s", exc)
            try:
                state_path.unlink(missing_ok=True)
            except OSError:
                pass
            return
        if not isinstance(raw, dict) or not bool(raw.get("recording")):
            try:
                state_path.unlink(missing_ok=True)
            except OSError:
                pass
            return
        sid = str(raw.get("sessionId") or "").strip()
        clean_id = safe_slug(sid, "") if sid else ""
        if not clean_id:
            try:
                state_path.unlink(missing_ok=True)
            except OSError:
                pass
            return
        paused = bool(raw.get("paused", False))
        try:
            updated_ms = int(raw.get("updatedAtMs") or 0)
        except (TypeError, ValueError):
            updated_ms = 0
        now_ms = int(time.time() * 1000)
        age_sec = (now_ms - updated_ms) / 1000.0 if updated_ms > 0 else float("inf")
        max_age_sec = float(ORPHAN_PAUSED_TIMEOUT_SEC if paused else ORPHAN_RECORDING_TIMEOUT_SEC)
        if age_sec < -300.0 or age_sec > max_age_sec:
            self.log.info(
                "Skipping stale active_session.json for '%s' (age=%.0fs, max=%.0fs)",
                clean_id,
                age_sec,
                max_age_sec,
            )
            try:
                state_path.unlink(missing_ok=True)
            except OSError:
                pass
            return
        name = str(raw.get("name") or "").strip()
        if not name:
            meta_file = self.tapes_root / clean_id / "session.json"
            if meta_file.is_file():
                try:
                    meta_obj = json.loads(meta_file.read_text(encoding="utf-8"))
                    if isinstance(meta_obj, dict):
                        name = str(meta_obj.get("name") or "").strip()
                except Exception:
                    pass
        now_m = time.monotonic()
        with self.lock:
            self.active_session_id = clean_id
            self.active_session_name = name
            self.recording = True
            self.paused = paused
            self._session_last_activity_mono = now_m
            self._last_session_persist_mono = now_m
        self.log.info(
            "Restored active workout recording session '%s' (%s) after restart (age=%.0fs, paused=%s)",
            name or clean_id,
            clean_id,
            max(0.0, age_sec),
            paused,
        )

    def touch_active_session(self, now_mono: float | None = None) -> None:
        now_m = time.monotonic() if now_mono is None else float(now_mono)
        with self.lock:
            if self.recording:
                self._session_last_activity_mono = now_m
                if (now_m - self._last_session_persist_mono) >= 30.0:
                    self._persist_active_session_locked()

    def check_orphaned_recording_watchdog(
        self,
        now_mono: float | None = None,
        *,
        orphan_timeout_sec: float | None = None,
        paused_timeout_sec: float | None = None,
    ) -> bool:
        """Auto-stop an abandoned workout recording so 24/7 Security capture resumes."""
        now_m = time.monotonic() if now_mono is None else float(now_mono)
        act_lim = max(
            60.0,
            float(ORPHAN_RECORDING_TIMEOUT_SEC if orphan_timeout_sec is None else orphan_timeout_sec),
        )
        pause_lim = max(
            act_lim,
            float(ORPHAN_PAUSED_TIMEOUT_SEC if paused_timeout_sec is None else paused_timeout_sec),
        )
        with self.wallboard.cond:
            wb_active = bool(self.wallboard.workout_active)
            wb_last_ms = int(self.wallboard.last_active_push_ms or 0)
        with self.voice.lock:
            voice_connected = bool(self.voice.sse_clients > 0 and self.voice.context_active)
        with self.lock:
            if not self.recording:
                return False
            idle_sleep_sec = int(self.wallboard_cfg.idle_sleep_sec or DEFAULT_IDLE_SLEEP_SEC)
            wb_fresh_ms = max(120, idle_sleep_sec) * 1000
            now_ms = int(time.time() * 1000)
            wb_live = bool(wb_active and (wb_last_ms <= 0 or (now_ms - wb_last_ms) < wb_fresh_ms))
            if wb_live or voice_connected:
                self._session_last_activity_mono = now_m
                return False
            if self._session_last_activity_mono <= 0.0:
                self._session_last_activity_mono = now_m
                return False
            idle_sec = now_m - self._session_last_activity_mono
            limit = pause_lim if self.paused else act_lim
            if idle_sec < limit:
                return False
            sid = self.active_session_id
            sname = self.active_session_name
            was_paused = self.paused

        self.log.warning(
            "Orphaned workout recording watchdog: stopping '%s' (%s) after %.0fs idle (paused=%s); resuming 24/7 security",
            sname,
            sid,
            idle_sec,
            was_paused,
        )
        self.stop_session(sid, discard=False)
        return True

    def start_session(self, session_id: str, name: str = "") -> None:
        self.room_audio.mark_activity(hold_sec=60.0)
        clean_id = safe_slug(session_id, f"sess_{int(time.time())}")
        now_m = time.monotonic()
        with self.lock:
            self.active_session_id = clean_id
            self.active_session_name = name
            self.recording = True
            self.paused = False
            self._session_last_activity_mono = now_m
            sdir = self.tapes_root / clean_id
            sdir.mkdir(parents=True, exist_ok=True)
            (sdir / "session.json").write_text(
                json.dumps(
                    {
                        "sessionId": session_id,
                        "name": name,
                        "kind": "workout",
                        "startedMs": int(time.time() * 1000),
                    }
                ),
                encoding="utf-8",
            )
            pre_cutoff = int(time.time() * 1000) - (self.pre_roll_sec * 1000)
            for cam in self.cameras:
                for info in self.ring_segments.get(cam.slug, []):
                    if info.end_ms >= pre_cutoff:
                        self._copy_segment_to_session(clean_id, cam, info)
            if self._started:
                self._restart_capture_workers()
            self._persist_active_session_locked()
        if self._voice_autostart:
            self._ensure_denon_workout_preset_async(f"lift:{clean_id}", "music_5ch")

    @staticmethod
    def resolve_workout_denon_preset(state_obj: dict[str, Any] | None) -> tuple[str, str] | None:
        """Map an active indoor WallboardState to `(dedupe_key, denon_preset_id)` or `None` to skip."""
        if not isinstance(state_obj, dict):
            return None
        mode = str(state_obj.get("mode") or "").strip().lower()
        if mode == "lift":
            rem = state_obj.get("remote") if isinstance(state_obj.get("remote"), dict) else {}
            lift = state_obj.get("lift") if isinstance(state_obj.get("lift"), dict) else {}
            sid = str(rem.get("sessionId") or lift.get("title") or "lift").strip() or "lift"
            return (f"lift:{sid}", "music_5ch")
        if mode == "cardio":
            cardio = state_obj.get("cardio") if isinstance(state_obj.get("cardio"), dict) else {}
            ruck = cardio.get("ruck") if isinstance(cardio.get("ruck"), dict) else None
            if ruck is not None and str(ruck.get("mode") or "").strip().lower() == "outdoor":
                return None
            eq = str(cardio.get("equipment") or "").strip().lower()
            title = str(cardio.get("title") or eq or "cardio").strip() or "cardio"
            if eq == "treadmill":
                return (f"cardio:treadmill:{title}", "treadmill")
            if eq == "spin":
                return (f"cardio:spin:{title}", "tv_movie")
            if eq in ("airbike", "assault", "assaultbike"):
                return (f"cardio:airbike:{title}", "music_5ch")
            return None
        return None

    def _clear_denon_workout_audio_key(self, *, revert_cardio: bool = False) -> None:
        with self.lock:
            prev_preset = self._active_denon_workout_preset
            self._last_denon_workout_key = None
            self._active_denon_workout_preset = None
        if revert_cardio and self._voice_autostart and prev_preset in ("treadmill", "tv_movie"):
            self._revert_denon_post_workout_async(prev_preset)

    def _revert_denon_post_workout_sync(self, expected_preset: str) -> dict[str, Any]:
        """Return Denon to Music 5ch after Spin/Treadmill ends, unless standby, Night, or manually overridden."""
        exp = normalize_denon_preset_id(expected_preset)
        if exp not in ("treadmill", "tv_movie"):
            return {"ok": True, "skipped": True, "reason": "not_cardio_dialogue_preset"}
        with self.lock:
            if self._last_denon_workout_key is not None or self._inflight_denon_workout_key is not None:
                return {"ok": True, "skipped": True, "reason": "new_workout_active"}
        try:
            st = self.house_audio.denon.get_live_remote_state(force=True)
        except Exception as exc:
            self.log.debug("Workout end Denon revert skipped (%s): %s", exp, exc)
            return {"ok": False, "skipped": True, "reason": "probe_error", "error": str(exc)}
        if not isinstance(st, dict) or not st.get("ok"):
            return {"ok": False, "skipped": True, "reason": "denon_unavailable"}
        if str(st.get("power") or "").strip().upper() != "ON":
            return {"ok": True, "skipped": True, "reason": "denon_standby"}
        nm = st.get("nightMode")
        if isinstance(nm, dict) and nm.get("enabled"):
            return {"ok": True, "skipped": True, "reason": "night_mode_active"}
        active_preset = str(st.get("activePreset") or detect_denon_active_preset(st)).strip().lower()
        if active_preset == "music_5ch":
            return {"ok": True, "skipped": True, "reason": "already_music_5ch"}
        if active_preset != exp:
            return {"ok": True, "skipped": True, "reason": f"manual_override_{active_preset or 'unknown'}"}
        res = self.house_audio.denon.apply_audio_preset("music_5ch", blast_guard=True)
        if res.get("ok"):
            self.log.info(
                "Workout end (%s) -> Denon reverted to music_5ch%s",
                exp,
                " [blast-guarded]" if res.get("blastGuarded") else "",
            )
        else:
            self.log.warning("Workout end (%s) -> Denon revert to music_5ch failed: %s", exp, res.get("error"))
        return res

    def _revert_denon_post_workout_async(self, expected_preset: str) -> None:
        threading.Thread(
            target=self._revert_denon_post_workout_sync,
            args=(expected_preset,),
            name="armory-denon-revert",
            daemon=True,
        ).start()

    def _ensure_denon_workout_preset_sync(
        self,
        workout_key: str,
        preset_id: str,
        *,
        _claimed_inflight: bool = False,
    ) -> dict[str, Any]:
        """Ensure Denon AVR is in the target workout preset (if powered ON), deduplicated per workout."""
        clean_key = str(workout_key or "").strip()
        target = normalize_denon_preset_id(preset_id)
        if not target:
            if _claimed_inflight and clean_key:
                with self.lock:
                    if self._inflight_denon_workout_key == clean_key:
                        self._inflight_denon_workout_key = None
            return {"ok": False, "skipped": True, "reason": "unknown_preset"}
        with self.lock:
            if clean_key and self._last_denon_workout_key == clean_key:
                if _claimed_inflight and self._inflight_denon_workout_key == clean_key:
                    self._inflight_denon_workout_key = None
                return {"ok": True, "skipped": True, "reason": "already_applied_for_session"}
            if not _claimed_inflight and clean_key:
                if self._inflight_denon_workout_key == clean_key:
                    return {"ok": True, "skipped": True, "reason": "in_flight_for_session"}
                self._inflight_denon_workout_key = clean_key
        try:
            try:
                st = self.house_audio.denon.get_live_remote_state(force=True)
            except Exception as exc:
                self.log.debug("Workout start Denon check skipped (%s): %s", clean_key, exc)
                return {"ok": False, "skipped": True, "reason": "probe_error", "error": str(exc)}
            if not isinstance(st, dict) or not st.get("ok"):
                return {"ok": False, "skipped": True, "reason": "denon_unavailable"}
            power = str(st.get("power") or "").strip().upper()
            if power != "ON":
                with self.lock:
                    if clean_key:
                        self._last_denon_workout_key = clean_key
                return {"ok": True, "skipped": True, "reason": "denon_standby"}
            active_preset = str(st.get("activePreset") or detect_denon_active_preset(st)).strip().lower()
            nm = st.get("nightMode")
            night_on = bool(isinstance(nm, dict) and nm.get("enabled"))
            if active_preset == target and not night_on:
                with self.lock:
                    if clean_key:
                        self._last_denon_workout_key = clean_key
                    self._active_denon_workout_preset = target
                return {"ok": True, "skipped": True, "reason": f"already_{target}"}
            res = self.house_audio.denon.apply_audio_preset(target, blast_guard=True)
            if res.get("ok"):
                with self.lock:
                    if clean_key:
                        self._last_denon_workout_key = clean_key
                    self._active_denon_workout_preset = target
                self.log.info(
                    "Workout start (%s) -> Denon preset %s (was %s%s)%s",
                    clean_key or "?",
                    target,
                    active_preset or "?",
                    " + Night" if night_on else "",
                    " [blast-guarded]" if res.get("blastGuarded") else "",
                )
            else:
                self.log.warning(
                    "Workout start (%s) -> Denon preset %s failed: %s",
                    clean_key or "?",
                    target,
                    res.get("error"),
                )
            return res
        finally:
            if clean_key:
                with self.lock:
                    if self._inflight_denon_workout_key == clean_key:
                        self._inflight_denon_workout_key = None

    def _ensure_denon_workout_preset_async(self, workout_key: str, preset_id: str) -> None:
        clean_key = str(workout_key or "").strip()
        with self.lock:
            if clean_key and (
                self._last_denon_workout_key == clean_key
                or self._inflight_denon_workout_key == clean_key
            ):
                return
            if clean_key:
                self._inflight_denon_workout_key = clean_key
        threading.Thread(
            target=self._ensure_denon_workout_preset_sync,
            args=(clean_key, preset_id),
            kwargs={"_claimed_inflight": True},
            name="armory-denon-workout",
            daemon=True,
        ).start()

    def _maybe_apply_denon_for_wallboard_state(self, state_obj: dict[str, Any] | None) -> None:
        if not self._voice_autostart:
            return
        resolved = self.resolve_workout_denon_preset(state_obj)
        if resolved is None:
            return
        w_key, preset_id = resolved
        self._ensure_denon_workout_preset_async(w_key, preset_id)

    def _ensure_denon_strength_mode_sync(self, session_id: str) -> dict[str, Any]:
        clean_id = str(session_id or "").strip()
        return self._ensure_denon_workout_preset_sync(f"lift:{clean_id}" if clean_id else "lift", "music_5ch")

    def pause_session(self, session_id: str | None = None) -> None:
        now_m = time.monotonic()
        with self.lock:
            if session_id and self.active_session_id and safe_slug(session_id) != self.active_session_id:
                return
            self.paused = True
            self._session_last_activity_mono = now_m
            self._camera_stop_grace_until_mono = max(self._camera_stop_grace_until_mono, now_m + 8.0)
            self._persist_active_session_locked()

    def resume_session(self, session_id: str | None = None) -> None:
        now_m = time.monotonic()
        with self.lock:
            if session_id:
                clean_sid = safe_slug(session_id)
                if (not self.active_session_id) or (not self.recording):
                    self.active_session_id = clean_sid
            if self.active_session_id and not self.active_session_name:
                meta_file = self.tapes_root / self.active_session_id / "session.json"
                if meta_file.is_file():
                    try:
                        meta_obj = json.loads(meta_file.read_text(encoding="utf-8"))
                        if isinstance(meta_obj, dict):
                            self.active_session_name = str(meta_obj.get("name") or "").strip()
                    except Exception:
                        pass
            self.recording = True
            self.paused = False
            self._session_last_activity_mono = now_m
            if self._started:
                self._restart_capture_workers()
            self._persist_active_session_locked()

    def stop_session(self, session_id: str | None = None, discard: bool = False) -> None:
        with self.lock:
            target = safe_slug(session_id) if session_id else self.active_session_id
            self.recording = False
            self.paused = False
            self._session_last_activity_mono = 0.0
            self._camera_stop_grace_until_mono = max(self._camera_stop_grace_until_mono, time.monotonic() + 8.0)
            if target and target == self.active_session_id:
                self.active_session_id = None
            self.active_session_name = ""
            if discard and target:
                shutil.rmtree(self.tapes_root / target, ignore_errors=True)
            self._persist_active_session_locked()
            self._last_denon_workout_key = None
            self._active_denon_workout_preset = None

    @staticmethod
    def _normalize_source_filter(raw: str | None) -> str:
        val = str(raw or "").strip().lower()
        if val in ("workout", "workouts", "w"):
            return "workout"
        if val in ("motion", "247", "nonworkout", "m"):
            return "motion"
        return "all"

    def _tape_meta(self, clean_id: str) -> dict[str, Any]:
        sdir = self.tapes_root / clean_id
        default_kind = "motion" if clean_id.startswith("motion_") else "workout"
        meta_file = sdir / "session.json"
        if meta_file.is_file():
            try:
                obj = json.loads(meta_file.read_text(encoding="utf-8"))
                if isinstance(obj, dict):
                    kind = "motion" if (obj.get("kind") == "motion" or clean_id.startswith("motion_")) else "workout"
                    name = str(obj.get("name") or "").strip()
                    if not name:
                        name = "24/7 Motion" if kind == "motion" else clean_id
                    return {
                        "sessionId": str(obj.get("sessionId") or clean_id),
                        "name": name,
                        "kind": kind,
                        "startedMs": int(obj.get("startedMs") or 0),
                    }
            except Exception:
                pass
        return {
            "sessionId": clean_id,
            "name": "24/7 Motion" if default_kind == "motion" else clean_id,
            "kind": default_kind,
            "startedMs": 0,
        }

    def _tape_first_ts_ms(self, clean_id: str) -> int | None:
        sdir = self.tapes_root / clean_id
        if not sdir.is_dir():
            return None
        best: int | None = None
        try:
            for cam_ent in os.scandir(sdir):
                if not cam_ent.is_dir():
                    continue
                with os.scandir(cam_ent.path) as it:
                    for f_ent in it:
                        nm = f_ent.name
                        if not (nm.startswith("seg_") and nm.endswith(".ts")):
                            continue
                        ms = parse_segment_start_ms(nm)
                        if ms is not None and (best is None or ms < best):
                            best = ms
        except OSError:
            pass
        return best

    def _tape_span_ms(self, clean_id: str) -> tuple[int, int] | None:
        sdir = self.tapes_root / clean_id
        if not sdir.is_dir():
            return None
        min_name: str | None = None
        max_name: str | None = None
        try:
            with os.scandir(sdir) as sub_it:
                for sub in sub_it:
                    if not sub.is_dir():
                        continue
                    with os.scandir(sub.path) as seg_it:
                        for f_ent in seg_it:
                            nm = f_ent.name
                            if nm.startswith("seg_") and nm.endswith(".ts"):
                                if min_name is None or nm < min_name:
                                    min_name = nm
                                if max_name is None or nm > max_name:
                                    max_name = nm
        except OSError:
            return None
        if min_name is None or max_name is None:
            return None
        s_ms = parse_segment_start_ms(min_name)
        e_ms = parse_segment_start_ms(max_name)
        if s_ms is None or e_ms is None:
            return None
        return (s_ms, max(s_ms, e_ms) + 3000)

    def _resolve_session_entries(self, session_id: str | None, source_filter: str = "all") -> list[tuple[str, str]]:
        raw = str(session_id or "").strip()
        if not raw:
            return []
        sf = self._normalize_source_filter(source_filter)
        if raw.startswith("__day__:"):
            day_str = raw[len("__day__:") :].strip()[:10]
            if not day_str:
                return []
            day_compact = day_str.replace("-", "")
            entries: list[os.DirEntry[str]] = []
            sig_items: list[tuple[str, int, tuple[tuple[str, int], ...]]] = []
            root_mtime = 0
            if self.tapes_root.is_dir():
                try:
                    root_mtime = self.tapes_root.stat().st_mtime_ns
                    with os.scandir(self.tapes_root) as root_it:
                        entries = [e for e in root_it if e.is_dir()]
                except OSError:
                    entries = []
                entries.sort(key=lambda e: e.name)
                for ent in entries:
                    try:
                        d_mtime = ent.stat().st_mtime_ns
                        sub_sigs: list[tuple[str, int]] = []
                        with os.scandir(ent.path) as sub_it:
                            for sub in sub_it:
                                if sub.is_dir():
                                    sub_sigs.append((sub.name, sub.stat().st_mtime_ns))
                        sub_sigs.sort()
                        sig_items.append((ent.name, d_mtime, tuple(sub_sigs)))
                    except OSError:
                        continue
            root_sig = (root_mtime, tuple(sig_items))
            cache_key = (day_str, sf)
            with self._thumb_lock:
                cached = self._day_entries_cache.get(cache_key)
                if cached is not None and cached[0] == root_sig:
                    self._day_entries_cache.move_to_end(cache_key)
                    return list(cached[1])
            matched: list[tuple[int, str, str, bool]] = []
            if entries:
                for ent in entries:
                    cid = ent.name
                    meta = self._tape_meta(cid)
                    kind = meta["kind"]
                    if sf != "all" and kind != sf:
                        continue
                    belongs = cid == f"motion_{day_str}"
                    first_ms: int | None = None
                    ts_set: set[int] = set()
                    try:
                        with os.scandir(ent.path) as sub_it:
                            subs = list(sub_it)
                        for sub in subs:
                            if not sub.is_dir():
                                continue
                            with os.scandir(sub.path) as it:
                                for f_ent in it:
                                    nm = f_ent.name
                                    if not (nm.startswith("seg_") and nm.endswith(".ts")):
                                        continue
                                    ms = parse_segment_start_ms(nm)
                                    if ms is not None:
                                        ts_set.add(ms)
                                        if first_ms is None or ms < first_ms:
                                            first_ms = ms
                                    if nm.startswith(f"seg_{day_compact}_"):
                                        belongs = True
                                    if belongs and len(ts_set) >= 2 and first_ms is not None:
                                        break
                            if belongs and len(ts_set) >= 2 and first_ms is not None:
                                break
                    except OSError:
                        continue
                    if not belongs and meta.get("startedMs"):
                        try:
                            if datetime.fromtimestamp(meta["startedMs"] / 1000.0).strftime("%Y-%m-%d") == day_str:
                                belongs = True
                        except Exception:
                            pass
                    if belongs and first_ms is not None:
                        matched.append((first_ms, cid, kind, len(ts_set) <= 1))
            non_stubs = [m for m in matched if not m[3]]
            kept = non_stubs if non_stubs else matched
            kept.sort(key=lambda item: item[0])
            resolved = [(cid, kind) for _, cid, kind, _ in kept]
            with self._thumb_lock:
                self._day_entries_cache[cache_key] = (root_sig, list(resolved))
                self._day_entries_cache.move_to_end(cache_key)
                while len(self._day_entries_cache) > 64:
                    self._day_entries_cache.popitem(last=False)
            return resolved

        clean_id = safe_slug(raw, "session")
        meta = self._tape_meta(clean_id)
        if sf != "all" and meta["kind"] != sf:
            return []
        if sf == "all" and meta["kind"] == "workout" and (self.tapes_root / clean_id).is_dir():
            base_span = self._tape_span_ms(clean_id)
            if base_span is not None:
                siblings: list[tuple[int, int, str]] = []
                try:
                    with os.scandir(self.tapes_root) as root_it:
                        dirs = [e.name for e in root_it if e.is_dir()]
                except OSError:
                    dirs = []
                for cid in dirs:
                    if cid == clean_id or cid.startswith("motion_") or cid.startswith("__"):
                        continue
                    if self._tape_meta(cid)["kind"] != "workout":
                        continue
                    sp = self._tape_span_ms(cid)
                    if sp is not None:
                        siblings.append((sp[0], sp[1], cid))
                if siblings:
                    cur_s, cur_e = base_span
                    merged: list[tuple[int, str]] = [(base_span[0], clean_id)]
                    seen = {clean_id}
                    gap_ms = 300_000
                    changed = True
                    while changed:
                        changed = False
                        for o_s, o_e, cid in sorted(siblings):
                            if cid in seen:
                                continue
                            if o_s <= cur_e + gap_ms and o_e >= cur_s - gap_ms:
                                cur_s = min(cur_s, o_s)
                                cur_e = max(cur_e, o_e)
                                merged.append((o_s, cid))
                                seen.add(cid)
                                changed = True
                    if len(merged) > 1:
                        merged.sort(key=lambda item: item[0])
                        return [(cid, "workout") for _, cid in merged]
        return [(clean_id, meta["kind"])]

    def _load_motion_v2(self, clean_id: str) -> dict[str, Any]:
        p = self.tapes_root / clean_id / "motion_v2.json"
        if not p.is_file():
            return {}
        try:
            obj = json.loads(p.read_text(encoding="utf-8"))
            return obj if isinstance(obj, dict) and obj.get("version") == MOTION_RESCAN_VERSION else {}
        except Exception:
            return {}

    def _save_motion_v2(self, clean_id: str, payload: dict[str, Any]) -> None:
        sdir = self.tapes_root / clean_id
        if not sdir.is_dir():
            return
        p = sdir / "motion_v2.json"
        tmp = sdir / f".motion_v2.{threading.get_ident()}.tmp"
        try:
            tmp.write_text(json.dumps(payload), encoding="utf-8")
            tmp.replace(p)
        except OSError:
            tmp.unlink(missing_ok=True)

    def _read_first_ts_frame(self, seg_path: Path, max_w: int = 480) -> np.ndarray | None:
        cap = cv2.VideoCapture(str(seg_path))
        if not cap.isOpened():
            return None
        try:
            for _ in range(4):
                ok, frm = cap.read()
                if ok and frm is not None:
                    if max_w > 0 and frm.shape[1] > max_w:
                        h2 = max(2, int(round(frm.shape[0] * (float(max_w) / float(frm.shape[1])))))
                        return cv2.resize(frm, (max_w, h2), interpolation=cv2.INTER_AREA)
                    return frm
            return None
        finally:
            cap.release()

    def _rescan_session_motion(self, clean_id: str, force: bool = False) -> bool:
        sdir = self.tapes_root / clean_id
        if not sdir.is_dir():
            return False
        with self._scan_lock:
            if clean_id in self._scan_active:
                return False
            self._scan_active.add(clean_id)
        try:
            with self.lock:
                cams = [c for c in self.cameras if c.enabled]
            v2_doc = self._load_motion_v2(clean_id)
            views_doc: dict[str, Any] = dict(v2_doc.get("views") or {}) if isinstance(v2_doc, dict) else {}

            # Map existing motion.jsonl scores so intra-segment rapid motion is preserved via max(v1, v2)
            v1_scores: dict[tuple[str, str], float] = {}
            mf = sdir / "motion.jsonl"
            if mf.is_file():
                for line in mf.read_text(encoding="utf-8", errors="ignore").splitlines():
                    if not line.strip():
                        continue
                    try:
                        obj = json.loads(line)
                        fn = str(obj.get("file") or "")
                        eng = float(obj.get("energy", 0.0))
                        sl = str(obj.get("slug") or "")
                        cn = str(obj.get("camera") or "").lower()
                        if sl:
                            v1_scores[(sl, fn)] = max(v1_scores.get((sl, fn), 0.0), eng)
                        if cn:
                            v1_scores[(cn, fn)] = max(v1_scores.get((cn, fn), 0.0), eng)
                    except Exception:
                        continue

            by_source: dict[str, list[CameraConfig]] = {}
            for c in cams:
                src_slug = self._source_slug_for(c)
                if (sdir / src_slug).is_dir():
                    by_source.setdefault(src_slug, []).append(c)
                elif (sdir / c.slug).is_dir():
                    by_source.setdefault(c.slug, []).append(c)

            if not by_source:
                return False

            work_sources: list[tuple[str, list[Path], list[CameraConfig]]] = []
            total_segs = 0
            for src_slug, src_views in by_source.items():
                segs = sorted((sdir / src_slug).glob("seg_*.ts"))
                if not segs:
                    continue
                need_views: list[CameraConfig] = []
                for v in src_views:
                    ck = self._crop_cache_key(v)
                    existing = views_doc.get(v.slug)
                    if force or not isinstance(existing, dict) or existing.get("cropKey") != ck:
                        need_views.append(v)
                        continue
                    sc_map = existing.get("scores") or {}
                    covered = sum(1 for sp in segs if sp.name in sc_map)
                    if covered < int(len(segs) * 0.85):
                        need_views.append(v)
                if need_views:
                    work_sources.append((src_slug, segs, need_views))
                    total_segs += len(segs)

            if not work_sources:
                return False

            done_segs = 0
            with self._scan_lock:
                self._scan_progress[clean_id] = (0, max(1, total_segs))

            for src_slug, segs, need_views in work_sources:
                first_frames: list[np.ndarray | None] = []
                chunk_size = 8
                with ThreadPoolExecutor(max_workers=2) as pool:
                    for off in range(0, len(segs), chunk_size):
                        # Yield CPU immediately while streaming, or during any scrub/seek for auto-backfill
                        while not self._stop_event.is_set() and (
                            bool(self._stream_procs)
                            or (not force and time.monotonic() < self._interactive_busy_until)
                        ):
                            self._stop_event.wait(0.25)
                        if self._stop_event.is_set():
                            return False
                        batch = segs[off : off + chunk_size]
                        for frm in pool.map(self._read_first_ts_frame, batch):
                            first_frames.append(frm)
                            done_segs += 1
                            if done_segs % 25 == 0 or done_segs == total_segs:
                                with self._scan_lock:
                                    self._scan_progress[clean_id] = (done_segs, max(1, total_segs))

                seg_times = [parse_segment_start_ms(sp.name) or 0 for sp in segs]
                rot_cache: dict[tuple[int, float], list[np.ndarray | None]] = {}
                for v in need_views:
                    rot_v = normalize_rotate(v.rotate)
                    tilt_v = normalize_tilt(v.tilt)
                    tkey = (rot_v, tilt_v)
                    if tkey not in rot_cache:
                        if tkey == (0, 0.0):
                            rot_cache[tkey] = first_frames
                        else:
                            rot_cache[tkey] = [
                                apply_frame_transform(f, rotate=rot_v, tilt=tilt_v, apply_crop=False)
                                if f is not None
                                else None
                                for f in first_frames
                            ]
                    tframes = rot_cache[tkey]
                    roi_v = v.effective_roi()
                    excl_v = v.exclusions
                    scores: dict[str, float] = {}
                    for i, sp in enumerate(segs):
                        cur_f = tframes[i]
                        prev_f = (
                            tframes[i - 1]
                            if i > 0 and 0 < (seg_times[i] - seg_times[i - 1]) <= 8000
                            else None
                        )
                        inter_e = 0.0
                        if prev_f is not None and cur_f is not None:
                            inter_e = compute_motion_energy_from_frames(
                                [prev_f, cur_f], roi=roi_v, exclusions=excl_v
                            )
                        elif cur_f is not None:
                            # Isolated segment or start of a run: inspect within-segment frames
                            _, intra_raw = extract_ts_sampled_frames(sp)
                            if len(intra_raw) >= 2:
                                intra_t = (
                                    [
                                        apply_frame_transform(f, rotate=rot_v, tilt=tilt_v, apply_crop=False)
                                        for f in intra_raw
                                    ]
                                    if tkey != (0, 0.0)
                                    else intra_raw
                                )
                                inter_e = compute_motion_energy_from_frames(
                                    intra_t, roi=roi_v, exclusions=excl_v
                                )
                        old_v1 = max(
                            v1_scores.get((v.slug, sp.name), 0.0),
                            v1_scores.get((v.name.lower(), sp.name), 0.0),
                        )
                        scores[sp.name] = round(max(old_v1, inter_e), 2)
                    views_doc[v.slug] = {"cropKey": self._crop_cache_key(v), "scores": scores}

            self._save_motion_v2(clean_id, {"version": MOTION_RESCAN_VERSION, "views": views_doc})
            self._timeline_cache.clear()
            return True
        finally:
            with self._scan_lock:
                self._scan_active.discard(clean_id)
                self._scan_progress.pop(clean_id, None)

    def _trigger_session_rescan_async(self, clean_id: str, force: bool = False) -> bool:
        sdir = self.tapes_root / clean_id
        if not sdir.is_dir():
            return False
        with self._scan_lock:
            if clean_id in self._scan_active:
                return False

        def _worker() -> None:
            try:
                self._rescan_session_motion(clean_id, force=force)
            except Exception as exc:
                self.log.debug("Background motion v2 scan error (%s): %s", clean_id, exc)

        threading.Thread(target=_worker, name=f"motion-scan-{clean_id[:16]}", daemon=True).start()
        return True

    def rescan_tapes(self, session_id: str, force: bool = True, source_filter: str = "all") -> dict[str, Any]:
        entries = self._resolve_session_entries(session_id, source_filter)
        started = 0
        scanning = 0
        for cid, _kind in entries:
            with self._scan_lock:
                if cid in self._scan_active:
                    scanning += 1
                    continue
            if self._trigger_session_rescan_async(cid, force=force):
                started += 1
        return {
            "ok": True,
            "started": started,
            "scanning": started + scanning,
            "scanStatus": "scanning" if (started + scanning) > 0 else "ready",
        }

    def session_samples(self, session_id: str | None = None, source_filter: str = "all") -> list[dict[str, Any]]:
        samples: list[dict[str, Any]] = []
        seen_keys: set[tuple[str, str]] = set()
        with self.lock:
            active_slug = safe_slug(self.active_session_id, "session") if self.active_session_id else ""
            cams_by_slug = {c.slug: c for c in self.cameras}
            cams_by_name = {c.name.lower(): c for c in self.cameras}

        if session_id:
            entries = self._resolve_session_entries(session_id, source_filter)
            include_ring = False
            for clean_id, kind in entries:
                kind_ch = "m" if kind == "motion" else "w"
                if clean_id == active_slug:
                    include_ring = True
                v2_doc = self._load_motion_v2(clean_id)
                v2_views = v2_doc.get("views") if isinstance(v2_doc.get("views"), dict) else {}
                v2_score_by_slug: dict[str, dict[str, float]] = {}
                for v_slug, v_entry in v2_views.items():
                    if not isinstance(v_entry, dict):
                        continue
                    cfg_cam = cams_by_slug.get(v_slug)
                    if cfg_cam and v_entry.get("cropKey") and v_entry.get("cropKey") != self._crop_cache_key(cfg_cam):
                        continue
                    sc = v_entry.get("scores")
                    if isinstance(sc, dict):
                        v2_score_by_slug[v_slug] = sc

                motion_file = self.tapes_root / clean_id / "motion.jsonl"
                seen_in_session: set[tuple[str, str]] = set()
                if motion_file.exists():
                    for line in motion_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                        if not line.strip():
                            continue
                        try:
                            obj = json.loads(line)
                            fn = str(obj.get("file", ""))
                            cam_name = str(obj.get("camera", ""))
                            slug = str(obj.get("slug") or "")
                            if not slug and cam_name.lower() in cams_by_name:
                                slug = cams_by_name[cam_name.lower()].slug
                            k = (cam_name, fn)
                            v2_e = float(v2_score_by_slug.get(slug, {}).get(fn, 0.0))
                            eng = max(float(obj.get("energy", 0.0)), v2_e)
                            seen_in_session.add((slug or cam_name.lower(), fn))
                            if k not in seen_keys:
                                seen_keys.add(k)
                                samples.append(
                                    {
                                        **obj,
                                        "slug": slug or obj.get("slug", ""),
                                        "energy": round(eng, 3),
                                        "kind": kind_ch,
                                        "sid": clean_id,
                                    }
                                )
                        except json.JSONDecodeError:
                            continue

                # Emit samples for virtual/new views present in motion_v2.json that weren't in motion.jsonl
                for v_slug, sc_map in v2_score_by_slug.items():
                    cfg_cam = cams_by_slug.get(v_slug)
                    cam_name = cfg_cam.name if cfg_cam else v_slug
                    for fn, raw_e in sc_map.items():
                        if (v_slug, fn) in seen_in_session or (cam_name, fn) in seen_keys:
                            continue
                        s_ms = parse_segment_start_ms(fn)
                        if s_ms is None:
                            continue
                        seen_keys.add((cam_name, fn))
                        samples.append(
                            {
                                "camera": cam_name,
                                "slug": v_slug,
                                "file": fn,
                                "startMs": s_ms,
                                "endMs": s_ms + 3000,
                                "energy": round(float(raw_e), 3),
                                "kind": kind_ch,
                                "sid": clean_id,
                            }
                        )
        else:
            include_ring = True

        if include_ring:
            with self.lock:
                for cam in self.cameras:
                    for info in self.ring_segments.get(cam.slug, []):
                        k = (info.camera, info.path.name)
                        if k not in seen_keys:
                            seen_keys.add(k)
                            samples.append(
                                {
                                    "camera": info.camera,
                                    "slug": cam.slug,
                                    "file": info.path.name,
                                    "startMs": info.start_ms,
                                    "endMs": info.end_ms,
                                    "energy": info.energy,
                                    "kind": "l",
                                    "sid": "",
                                }
                            )
        samples.sort(key=lambda x: int(x["startMs"]))
        return samples

    def _scan_ring_disk_segments(
        self,
        media_slug: str,
        slug: str,
        canon_name: str,
        by_name: dict[str, SegmentInfo],
    ) -> set[str]:
        """Scan raw ring `.ts` files on disk so clip cutting never waits on ingest backlog."""
        inferred: set[str] = set()
        ring_dirs = [self.ring_root / media_slug]
        if slug != media_slug:
            ring_dirs.append(self.ring_root / slug)
        for ring_dir in ring_dirs:
            if not ring_dir.exists():
                continue
            for p in sorted(ring_dir.glob("seg_*.ts")):
                if p.name in by_name:
                    continue
                try:
                    st = p.stat()
                except OSError:
                    continue
                if st.st_size < 1024:
                    continue
                s_ms = parse_segment_start_ms(p.name)
                if s_ms is None:
                    s_ms = int(st.st_mtime * 1000) - 3000
                e_ms = max(s_ms + 3500, min(s_ms + 10_000, int(st.st_mtime * 1000)))
                by_name[p.name] = SegmentInfo(
                    path=p,
                    start_ms=s_ms,
                    end_ms=e_ms,
                    energy=0.0,
                    camera=canon_name,
                )
                inferred.add(p.name)
        return inferred

    @staticmethod
    def _reconcile_inferred_segments(
        ordered: list[SegmentInfo],
        inferred_names: set[str],
    ) -> list[SegmentInfo]:
        if not inferred_names or len(ordered) < 2:
            return ordered
        out: list[SegmentInfo] = []
        last_idx = len(ordered) - 1
        for idx, seg in enumerate(ordered):
            if idx < last_idx and seg.path.name in inferred_names:
                next_start = ordered[idx + 1].start_ms
                gap = next_start - seg.start_ms
                if 500 <= gap <= 12_000:
                    out.append(
                        SegmentInfo(
                            path=seg.path,
                            start_ms=seg.start_ms,
                            end_ms=next_start,
                            energy=seg.energy,
                            camera=seg.camera,
                            kind=seg.kind,
                            session_id=seg.session_id,
                        )
                    )
                    continue
            out.append(seg)
        return out

    def _scan_backup247_raw_segments(
        self,
        media_slug: str,
        slug: str,
        canon_name: str,
        start_ms: int,
        end_ms: int,
        by_key: dict[str, SegmentInfo],
    ) -> bool:
        """Fill missing segment gaps from 24/7 Raw Standby chunks (`S:\\ArmoryCam_Raw247`)."""
        if end_ms <= 0 or not self.backup247_root.is_dir():
            return False
        existing = [
            s for s in sorted(by_key.values(), key=lambda x: x.start_ms)
            if s.end_ms >= start_ms - 2500 and s.start_ms <= end_ms + 2500
        ]
        if existing and existing[0].start_ms <= start_ms + 4000 and existing[-1].end_ms >= end_ms - 4000:
            return False

        day_compacts: list[str] = []
        for ts_ms in (start_ms - 3_600_000, start_ms, end_ms):
            if ts_ms > 0:
                try:
                    dc = datetime.fromtimestamp(ts_ms / 1000.0).strftime("%Y%m%d")
                except (OSError, OverflowError, ValueError):
                    continue
                if dc not in day_compacts:
                    day_compacts.append(dc)
        if not day_compacts:
            return False

        raw_dirs = [self.backup247_root / media_slug]
        if slug != media_slug:
            raw_dirs.append(self.backup247_root / slug)

        chunk_cap_ms = (max(60, int(self.backup247_chunk_sec)) + 60) * 1000
        now_sec = time.time()
        added = False
        for raw_dir in raw_dirs:
            if not raw_dir.is_dir():
                continue
            for day_c in day_compacts:
                for p in sorted(raw_dir.glob(f"raw_{day_c}_*.ts")):
                    if p.name in by_key:
                        continue
                    s_ms = parse_raw_segment_start_ms(p.name)
                    if s_ms is None:
                        continue
                    try:
                        st = p.stat()
                    except OSError:
                        continue
                    if st.st_size < 1024:
                        continue
                    approx_end_ms = max(s_ms + 4000, min(s_ms + chunk_cap_ms, int(st.st_mtime * 1000)))
                    if approx_end_ms < start_ms - 5000 or s_ms > end_ms + 5000:
                        continue
                    e_ms = approx_end_ms
                    if (now_sec - st.st_mtime) >= 1.5:
                        dur_f = self._probe_duration_sec_float(p)
                        if dur_f > 0.5:
                            e_ms = s_ms + int(round(dur_f * 1000.0))
                    if e_ms < start_ms - 5000 or s_ms > end_ms + 5000:
                        continue
                    cov_s = max(s_ms, start_ms)
                    cov_e = min(e_ms, end_ms)
                    if cov_e > cov_s and any(ex.start_ms <= cov_s + 4000 and ex.end_ms >= cov_e - 4000 for ex in existing):
                        continue
                    by_key[p.name] = SegmentInfo(
                        path=p,
                        start_ms=s_ms,
                        end_ms=e_ms,
                        energy=0.0,
                        camera=canon_name,
                        kind="r",
                        session_id="",
                    )
                    added = True
        return added

    def _motion_scores_for_session(
        self,
        clean_id: str,
        slug: str,
        canon_name: str,
        cam: CameraConfig | None,
    ) -> dict[str, tuple[int, int, float]]:
        motion_map: dict[str, tuple[int, int, float]] = {}
        motion_file = self.tapes_root / clean_id / "motion.jsonl"
        if motion_file.exists():
            for line in motion_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                if not line.strip():
                    continue
                try:
                    obj = json.loads(line)
                    if obj.get("slug") == slug or str(obj.get("camera") or "").lower() == canon_name.lower():
                        fn = str(obj["file"])
                        prev = motion_map.get(fn)
                        eng = float(obj.get("energy", 0.0))
                        if prev is None or eng > prev[2]:
                            motion_map[fn] = (int(obj["startMs"]), int(obj["endMs"]), eng)
                except Exception:
                    continue

        v2_doc = self._load_motion_v2(clean_id)
        v2_views = v2_doc.get("views") if isinstance(v2_doc.get("views"), dict) else {}
        v2_entry = v2_views.get(slug) if isinstance(v2_views, dict) else None
        if isinstance(v2_entry, dict):
            ck_ok = (cam is None) or (not v2_entry.get("cropKey")) or (v2_entry.get("cropKey") == self._crop_cache_key(cam))
            if ck_ok and isinstance(v2_entry.get("scores"), dict):
                for fn, raw_e in v2_entry["scores"].items():
                    e_v2 = float(raw_e or 0.0)
                    prev = motion_map.get(fn)
                    if prev is not None:
                        if e_v2 > prev[2]:
                            motion_map[fn] = (prev[0], prev[1], e_v2)
                    else:
                        s_ms = parse_segment_start_ms(fn)
                        if s_ms is not None:
                            motion_map[fn] = (s_ms, s_ms + 3000, e_v2)
        return motion_map

    def find_segments(
        self,
        camera_name: str,
        session_id: str,
        start_ms: int,
        end_ms: int,
        source_filter: str = "all",
    ) -> list[SegmentInfo]:
        cam = self._find_camera(camera_name)
        slug = cam.slug if cam else safe_slug(camera_name.lower(), "rack_cam")
        media_slug = self._source_slug_for(cam) if cam else slug
        canon_name = cam.name if cam else camera_name

        by_key: dict[str, SegmentInfo] = {}
        inferred_names: set[str] = set()
        with self.lock:
            active_slug = safe_slug(self.active_session_id, "session") if self.active_session_id else ""

        entries = self._resolve_session_entries(session_id, source_filter)
        entry_ids = {cid for cid, _ in entries}
        any_dir_exists = any((self.tapes_root / cid).is_dir() for cid, _ in entries)
        include_ring = (
            (not session_id)
            or (active_slug in entry_ids)
            or (not any_dir_exists and not str(session_id or "").startswith("__day__:"))
        )
        seg_cache_key: tuple[str, str, str] | None = None
        seg_cache_sig: tuple[Any, ...] | None = None
        cached_ordered: list[SegmentInfo] | None = None
        if session_id and entries and not include_ring:
            sf_norm = self._normalize_source_filter(source_filter)
            sig_parts: list[Any] = [canon_name, media_slug, slug, sf_norm]
            for clean_id, kind in entries:
                sdir = self.tapes_root / clean_id
                try:
                    cdirs = [sdir / media_slug] + ([sdir / slug] if slug != media_slug else [])
                    d_mtimes = tuple(d.stat().st_mtime_ns if d.is_dir() else 0 for d in cdirs)
                    f_mtimes = tuple(
                        (sdir / fn).stat().st_mtime_ns if (sdir / fn).is_file() else 0
                        for fn in ("motion.jsonl", "motion_v2.json")
                    )
                    sig_parts.append((clean_id, kind, d_mtimes, f_mtimes))
                except OSError:
                    sig_parts = []
                    break
            if sig_parts:
                seg_cache_key = (canon_name, session_id, sf_norm)
                seg_cache_sig = tuple(sig_parts)
                with self._thumb_lock:
                    cached = self._seg_list_cache.get(seg_cache_key)
                    if cached is not None and cached[0] == seg_cache_sig:
                        self._seg_list_cache.move_to_end(seg_cache_key)
                        cached_ordered = list(cached[1])

        if cached_ordered is not None:
            ordered = cached_ordered
        else:
            for clean_id, kind in entries:
                kind_ch = "m" if kind == "motion" else "w"
                motion_map = self._motion_scores_for_session(clean_id, slug, canon_name, cam)
                tape_dirs = [self.tapes_root / clean_id / media_slug]
                if slug != media_slug:
                    tape_dirs.append(self.tapes_root / clean_id / slug)
                for tape_cam_dir in tape_dirs:
                    if tape_cam_dir.exists():
                        for p in sorted(tape_cam_dir.glob("seg_*.ts")):
                            prev = by_key.get(p.name)
                            if prev is not None and prev.kind == "w":
                                continue
                            m = motion_map.get(p.name)
                            s_ms = m[0] if m else (parse_segment_start_ms(p.name) or 0)
                            e_ms = m[1] if m else (s_ms + 3000)
                            eng = m[2] if m else 0.0
                            by_key[p.name] = SegmentInfo(
                                path=p,
                                start_ms=s_ms,
                                end_ms=e_ms,
                                energy=eng,
                                camera=canon_name,
                                kind=kind_ch,
                                session_id=clean_id,
                            )
                            if not m:
                                inferred_names.add(p.name)

            include_ring = (
                (not session_id)
                or (active_slug in entry_ids)
                or (not by_key and not str(session_id or "").startswith("__day__:") and not any_dir_exists)
            )
            if include_ring:
                with self.lock:
                    for info in self.ring_segments.get(slug, []):
                        if info.path.exists() and info.path.name not in by_key:
                            by_key[info.path.name] = replace(info, kind="l", session_id="")
                    if media_slug != slug:
                        for info in self.ring_segments.get(media_slug, []):
                            if info.path.exists() and info.path.name not in by_key:
                                by_key[info.path.name] = SegmentInfo(
                                    path=info.path,
                                    start_ms=info.start_ms,
                                    end_ms=info.end_ms,
                                    energy=0.0,
                                    camera=canon_name,
                                    kind="l",
                                    session_id="",
                                )

                inferred_names.update(self._scan_ring_disk_segments(media_slug, slug, canon_name, by_key))

            ordered = self._reconcile_inferred_segments(sorted(by_key.values(), key=lambda s: s.start_ms), inferred_names)
        matched = [s for s in ordered if s.end_ms >= start_ms - 2500 and s.start_ms <= end_ms + 2500]
        sf = self._normalize_source_filter(source_filter)
        is_day_query = str(session_id or "").startswith("__day__:")
        has_window_gap = (
            not matched
            or matched[0].start_ms > start_ms + 4000
            or matched[-1].end_ms < end_ms - 4000
        )
        if not is_day_query and sf == "all" and has_window_gap:
            if cached_ordered is not None and not by_key:
                by_key = {s.path.name: s for s in ordered}
            added_fallback = False
            if session_id:
                if not include_ring:
                    with self.lock:
                        for info in self.ring_segments.get(slug, []):
                            if info.path.exists() and info.path.name not in by_key:
                                by_key[info.path.name] = replace(info, kind="l", session_id="")
                                added_fallback = True
                        if media_slug != slug:
                            for info in self.ring_segments.get(media_slug, []):
                                if info.path.exists() and info.path.name not in by_key:
                                    by_key[info.path.name] = SegmentInfo(
                                        path=info.path,
                                        start_ms=info.start_ms,
                                        end_ms=info.end_ms,
                                        energy=0.0,
                                        camera=canon_name,
                                        kind="l",
                                        session_id="",
                                    )
                                    added_fallback = True
                    ring_inf = self._scan_ring_disk_segments(media_slug, slug, canon_name, by_key)
                    if ring_inf:
                        inferred_names.update(ring_inf)
                        added_fallback = True

                if active_slug and active_slug not in entry_ids and (self.tapes_root / active_slug).is_dir():
                    act_dir = self.tapes_root / active_slug
                    act_motion_map = self._motion_scores_for_session(active_slug, slug, canon_name, cam)
                    act_tape_dirs = [act_dir / media_slug]
                    if slug != media_slug:
                        act_tape_dirs.append(act_dir / slug)
                    for tape_cam_dir in act_tape_dirs:
                        if not tape_cam_dir.exists():
                            continue
                        for p in sorted(tape_cam_dir.glob("seg_*.ts")):
                            if p.name in by_key:
                                continue
                            m = act_motion_map.get(p.name)
                            s_ms = m[0] if m else (parse_segment_start_ms(p.name) or 0)
                            e_ms = m[1] if m else (s_ms + 3000)
                            if e_ms < start_ms - 5000 or s_ms > end_ms + 5000:
                                continue
                            eng = m[2] if m else 0.0
                            by_key[p.name] = SegmentInfo(
                                path=p,
                                start_ms=s_ms,
                                end_ms=e_ms,
                                energy=eng,
                                camera=canon_name,
                                kind="w",
                                session_id=active_slug,
                            )
                            if not m:
                                inferred_names.add(p.name)
                            added_fallback = True

                day_ids: list[str] = []
                day_compacts: set[str] = set()
                for ts_ms in (start_ms, end_ms):
                    if ts_ms > 0:
                        try:
                            dt_s = datetime.fromtimestamp(ts_ms / 1000.0).strftime("%Y-%m-%d")
                            m_id = f"motion_{dt_s}"
                        except (OSError, OverflowError, ValueError):
                            continue
                        day_compacts.add(dt_s.replace("-", ""))
                        if m_id not in day_ids and m_id not in entry_ids:
                            day_ids.append(m_id)
                for m_id in day_ids:
                    m_dir = self.tapes_root / m_id
                    if not m_dir.is_dir():
                        continue
                    m_motion_map = self._motion_scores_for_session(m_id, slug, canon_name, cam)
                    m_tape_dirs = [m_dir / media_slug]
                    if slug != media_slug:
                        m_tape_dirs.append(m_dir / slug)
                    for tape_cam_dir in m_tape_dirs:
                        if not tape_cam_dir.exists():
                            continue
                        for p in sorted(tape_cam_dir.glob("seg_*.ts")):
                            if p.name in by_key:
                                continue
                            m = m_motion_map.get(p.name)
                            s_ms = m[0] if m else (parse_segment_start_ms(p.name) or 0)
                            e_ms = m[1] if m else (s_ms + 3000)
                            if e_ms < start_ms - 5000 or s_ms > end_ms + 5000:
                                continue
                            eng = m[2] if m else 0.0
                            by_key[p.name] = SegmentInfo(
                                path=p,
                                start_ms=s_ms,
                                end_ms=e_ms,
                                energy=eng,
                                camera=canon_name,
                                kind="m",
                                session_id=m_id,
                            )
                            if not m:
                                inferred_names.add(p.name)
                            added_fallback = True

                if any_dir_exists and self.tapes_root.is_dir() and day_compacts:
                    skip_ids = set(entry_ids) | set(day_ids) | ({active_slug} if active_slug else set())
                    try:
                        other_dirs = [d for d in self.tapes_root.iterdir() if d.is_dir() and d.name not in skip_ids]
                    except OSError:
                        other_dirs = []
                    for o_dir in other_dirs:
                        o_tape_dirs = [o_dir / media_slug]
                        if slug != media_slug:
                            o_tape_dirs.append(o_dir / slug)
                        o_motion_map: dict[str, tuple[int, int, float]] | None = None
                        for tape_cam_dir in o_tape_dirs:
                            if not tape_cam_dir.exists():
                                continue
                            for day_c in day_compacts:
                                for p in sorted(tape_cam_dir.glob(f"seg_{day_c}_*.ts")):
                                    if p.name in by_key:
                                        continue
                                    if o_motion_map is None:
                                        o_motion_map = self._motion_scores_for_session(o_dir.name, slug, canon_name, cam)
                                    m = o_motion_map.get(p.name)
                                    s_ms = m[0] if m else (parse_segment_start_ms(p.name) or 0)
                                    e_ms = m[1] if m else (s_ms + 3000)
                                    if e_ms < start_ms - 5000 or s_ms > end_ms + 5000:
                                        continue
                                    eng = m[2] if m else 0.0
                                    by_key[p.name] = SegmentInfo(
                                        path=p,
                                        start_ms=s_ms,
                                        end_ms=e_ms,
                                        energy=eng,
                                        camera=canon_name,
                                        kind="w",
                                        session_id=o_dir.name,
                                    )
                                    if not m:
                                        inferred_names.add(p.name)
                                    added_fallback = True

            if self._scan_backup247_raw_segments(media_slug, slug, canon_name, start_ms, end_ms, by_key):
                added_fallback = True

            if added_fallback:
                ordered = self._reconcile_inferred_segments(sorted(by_key.values(), key=lambda s: s.start_ms), inferred_names)
                matched = [s for s in ordered if s.end_ms >= start_ms - 2500 and s.start_ms <= end_ms + 2500]

        return matched

    def _find_camera(self, name_or_slug: str | None) -> CameraConfig | None:
        if not name_or_slug:
            return self.cameras[0] if self.cameras else None
        q = name_or_slug.strip().lower()
        for c in self.cameras:
            if c.name.lower() == q or c.slug.lower() == q:
                return c
        q_slug = safe_slug(q, "")
        for c in self.cameras:
            short = c.name.lower().removesuffix(" cam").strip()
            if q == short or (q_slug and c.slug.lower().startswith(q_slug)):
                return c
        return self.cameras[0] if self.cameras else None

    def _find_camera_exact(self, name_or_slug: str | None) -> CameraConfig | None:
        if not name_or_slug:
            return None
        q = name_or_slug.strip().lower()
        if not q:
            return None
        with self.lock:
            cams = list(self.cameras)
        for c in cams:
            if c.name.lower() == q or c.slug.lower() == q:
                return c
        return None

    def _list_camera_segments(
        self,
        camera_name: str,
        session_id: str,
        source_filter: str = "all",
    ) -> list[SegmentInfo]:
        cam = self._find_camera(camera_name)
        slug = cam.slug if cam else safe_slug(camera_name.lower(), "rack_cam")
        media_slug = self._source_slug_for(cam) if cam else slug
        canon_name = cam.name if cam else camera_name
        by_name: dict[str, SegmentInfo] = {}
        inferred_names: set[str] = set()

        with self.lock:
            active_slug = safe_slug(self.active_session_id, "session") if self.active_session_id else ""

        entries = self._resolve_session_entries(session_id, source_filter)
        entry_ids = {cid for cid, _ in entries}
        any_dir_exists = any((self.tapes_root / cid).is_dir() for cid, _ in entries)
        include_ring = (
            (not session_id)
            or (active_slug in entry_ids)
            or (not any_dir_exists and not str(session_id or "").startswith("__day__:"))
        )
        seg_cache_key: tuple[str, str, str] | None = None
        seg_cache_sig: tuple[Any, ...] | None = None
        if session_id and entries and not include_ring:
            sf_norm = self._normalize_source_filter(source_filter)
            sig_parts: list[Any] = [canon_name, media_slug, slug, sf_norm]
            for clean_id, kind in entries:
                sdir = self.tapes_root / clean_id
                try:
                    cdirs = [sdir / media_slug] + ([sdir / slug] if slug != media_slug else [])
                    d_mtimes = tuple(d.stat().st_mtime_ns if d.is_dir() else 0 for d in cdirs)
                    f_mtimes = tuple(
                        (sdir / fn).stat().st_mtime_ns if (sdir / fn).is_file() else 0
                        for fn in ("motion.jsonl", "motion_v2.json")
                    )
                    sig_parts.append((clean_id, kind, d_mtimes, f_mtimes))
                except OSError:
                    sig_parts = []
                    break
            if sig_parts:
                seg_cache_key = (canon_name, session_id, sf_norm)
                seg_cache_sig = tuple(sig_parts)
                with self._thumb_lock:
                    cached = self._seg_list_cache.get(seg_cache_key)
                    if cached is not None and cached[0] == seg_cache_sig:
                        self._seg_list_cache.move_to_end(seg_cache_key)
                        return list(cached[1])

        for clean_id, kind in entries:
            kind_ch = "m" if kind == "motion" else "w"
            motion_map = self._motion_scores_for_session(clean_id, slug, canon_name, cam)
            tape_dirs = [self.tapes_root / clean_id / media_slug]
            if slug != media_slug:
                tape_dirs.append(self.tapes_root / clean_id / slug)
            for tape_cam_dir in tape_dirs:
                if tape_cam_dir.exists():
                    for p in sorted(tape_cam_dir.glob("seg_*.ts")):
                        prev = by_name.get(p.name)
                        if prev is not None and prev.kind == "w":
                            continue
                        m = motion_map.get(p.name)
                        s_ms = m[0] if m else parse_segment_start_ms(p.name)
                        if s_ms is None:
                            try:
                                s_ms = int(p.stat().st_mtime * 1000) - 3000
                            except OSError:
                                continue
                        e_ms = m[1] if m else (s_ms + 3000)
                        eng = m[2] if m else 0.0
                        by_name[p.name] = SegmentInfo(
                            path=p,
                            start_ms=s_ms,
                            end_ms=e_ms,
                            energy=eng,
                            camera=canon_name,
                            kind=kind_ch,
                            session_id=clean_id,
                        )
                        if not m:
                            inferred_names.add(p.name)

        include_ring = (
            (not session_id)
            or (active_slug in entry_ids)
            or (not by_name and not str(session_id or "").startswith("__day__:") and not any_dir_exists)
        )
        if include_ring:
            with self.lock:
                for info in self.ring_segments.get(slug, []):
                    if info.path.exists() and info.path.name not in by_name:
                        by_name[info.path.name] = replace(info, kind="l", session_id="")
                if media_slug != slug:
                    for info in self.ring_segments.get(media_slug, []):
                        if info.path.exists() and info.path.name not in by_name:
                            by_name[info.path.name] = SegmentInfo(
                                path=info.path,
                                start_ms=info.start_ms,
                                end_ms=info.end_ms,
                                energy=0.0,
                                camera=canon_name,
                                kind="l",
                                session_id="",
                            )

            inferred_names.update(self._scan_ring_disk_segments(media_slug, slug, canon_name, by_name))
        result = self._reconcile_inferred_segments(sorted(by_name.values(), key=lambda s: s.start_ms), inferred_names)
        if seg_cache_key is not None and seg_cache_sig is not None:
            with self._thumb_lock:
                self._seg_list_cache[seg_cache_key] = (seg_cache_sig, list(result))
                self._seg_list_cache.move_to_end(seg_cache_key)
                while len(self._seg_list_cache) > 32:
                    self._seg_list_cache.popitem(last=False)
        return result

    @staticmethod
    def _build_runs(segs: list[SegmentInfo], gap_ms: int = TAPE_GAP_MS) -> list[dict[str, Any]]:
        if not segs:
            return []
        runs: list[dict[str, Any]] = []
        cur_s = int(segs[0].start_ms)
        cur_e = int(segs[0].end_ms)
        cur_cnt = 1
        cur_max_e = float(segs[0].energy)
        cur_kinds: set[str] = {segs[0].kind or "w"}
        cur_sid = segs[0].session_id
        for s in segs[1:]:
            s0 = int(s.start_ms)
            s1 = int(s.end_ms)
            if s0 - cur_e > gap_ms:
                runs.append(
                    {
                        "startMs": cur_s,
                        "endMs": cur_e,
                        "durationSec": max(2, int(round((cur_e - cur_s) / 1000.0))),
                        "segmentCount": cur_cnt,
                        "maxEnergy": round(cur_max_e, 2),
                        "kind": "mixed" if len(cur_kinds) > 1 else next(iter(cur_kinds)),
                        "sid": cur_sid,
                    }
                )
                cur_s, cur_e, cur_cnt, cur_max_e = s0, s1, 1, float(s.energy)
                cur_kinds = {s.kind or "w"}
                cur_sid = s.session_id
            else:
                cur_e = max(cur_e, s1)
                cur_cnt += 1
                if float(s.energy) > cur_max_e:
                    cur_max_e = float(s.energy)
                cur_kinds.add(s.kind or "w")
        runs.append(
            {
                "startMs": cur_s,
                "endMs": cur_e,
                "durationSec": max(2, int(round((cur_e - cur_s) / 1000.0))),
                "segmentCount": cur_cnt,
                "maxEnergy": round(cur_max_e, 2),
                "kind": "mixed" if len(cur_kinds) > 1 else next(iter(cur_kinds)),
                "sid": cur_sid,
            }
        )
        return runs

    @staticmethod
    def _build_runs_from_timestamps(ts_list: list[int], gap_ms: int = TAPE_GAP_MS) -> list[dict[str, Any]]:
        if not ts_list:
            return []
        ordered = sorted(set(ts_list))
        runs: list[dict[str, Any]] = []
        r0 = ordered[0]
        r1 = r0 + 2500
        cnt = 1
        for ts in ordered[1:]:
            if ts - r1 > gap_ms:
                runs.append(
                    {
                        "startMs": r0,
                        "endMs": r1,
                        "durationSec": max(2, int(round((r1 - r0) / 1000.0))),
                        "segmentCount": cnt,
                    }
                )
                r0, r1, cnt = ts, ts + 2500, 1
            else:
                r1 = max(r1, ts + 2500)
                cnt += 1
        runs.append(
            {
                "startMs": r0,
                "endMs": r1,
                "durationSec": max(2, int(round((r1 - r0) / 1000.0))),
                "segmentCount": cnt,
            }
        )
        return runs

    def _check_session_scan_needed(self, entries: list[tuple[str, str]], cam: CameraConfig | None) -> tuple[str, int]:
        if not entries or cam is None:
            return "ready", 100
        ck = self._crop_cache_key(cam)
        src_slug = self._source_slug_for(cam)
        scanning_any = False
        done_sum = 0
        tot_sum = 0
        for cid, _ in entries:
            with self._scan_lock:
                if cid in self._scan_active:
                    scanning_any = True
                    d, t = self._scan_progress.get(cid, (0, 1))
                    done_sum += d
                    tot_sum += t
                    continue
            sdir = self.tapes_root / cid
            phys_dir = sdir / src_slug
            if not phys_dir.is_dir():
                phys_dir = sdir / cam.slug
            if not phys_dir.is_dir():
                continue
            seg_names = [f.name for f in phys_dir.glob("seg_*.ts")]
            if len(seg_names) < 2:
                continue
            v2_doc = self._load_motion_v2(cid)
            v2_entry = (v2_doc.get("views") or {}).get(cam.slug) if isinstance(v2_doc.get("views"), dict) else None
            needs_scan = True
            if isinstance(v2_entry, dict) and v2_entry.get("cropKey") in (ck, "full"):
                sc_map = v2_entry.get("scores") or {}
                covered = sum(1 for nm in seg_names if nm in sc_map)
                if covered >= int(len(seg_names) * 0.85):
                    needs_scan = False
            if needs_scan:
                self._trigger_session_rescan_async(cid, force=False)
                scanning_any = True
                tot_sum += len(seg_names)
        if scanning_any:
            pct = int(round((done_sum / max(1, tot_sum)) * 100))
            return "scanning", max(1, min(99, pct))
        return "ready", 100

    @staticmethod
    def _clip_display_name(row: dict[str, Any]) -> str:
        raw_ex = str(row.get("exName") or "").strip()
        if raw_ex and raw_ex.lower() not in ("lift", "scrub_clip", "clip"):
            return raw_ex.replace("_", " ").strip()
        fn = str(row.get("fileName") or "").strip()
        if fn:
            stem = Path(fn).stem
            stem = re.sub(r"_\d{6}_[0-9a-fA-F]+$", "", stem)
            cleaned = stem.replace("_", " ").strip()
            if cleaned:
                return cleaned
        return raw_ex or "Lift Set"

    def _clips_for_range(self, min_ms: int, max_ms: int) -> list[dict[str, Any]]:
        lo = int(min_ms) - 10_000
        hi = int(max_ms) + 10_000
        rows = self.recent_clips(200)
        out: list[dict[str, Any]] = []
        for r in rows:
            s_ms = int(r.get("startMs") or 0)
            dur = max(1, int(r.get("durationSec") or 1))
            e_ms = int(r.get("endMs") or (s_ms + dur * 1000))
            if s_ms <= 0 or e_ms < lo or s_ms > hi:
                continue
            out.append(
                {
                    "fileName": str(r.get("fileName") or ""),
                    "lanUrl": str(r.get("lanUrl") or ""),
                    "driveUrl": str(r.get("driveUrl") or ""),
                    "camera": str(r.get("camera") or ""),
                    "exName": self._clip_display_name(r),
                    "startMs": s_ms,
                    "endMs": e_ms,
                    "durationSec": dur,
                    "bytes": int(r.get("bytes") or 0),
                    "hasAudio": bool(r.get("hasAudio")),
                }
            )
        out.sort(key=lambda x: int(x["startMs"]))
        return out

    def _prewarm_workout_thumbs_async(
        self,
        session_id: str,
        cam: CameraConfig | None,
        segs: Sequence[SegmentInfo],
        bursts: Sequence[dict[str, Any]],
    ) -> None:
        if not session_id or cam is None or not segs or not bursts:
            return
        key = (session_id, cam.name)
        with self._scan_lock:
            if key in self._prewarm_inflight:
                return
            self._prewarm_inflight.add(key)

        seg_snap = list(segs)
        burst_snap = [
            int(b.get("peakMs") or ((int(b.get("startMs") or 0) + int(b.get("endMs") or 0)) // 2))
            for b in list(bursts)[:16]
        ]

        def _worker() -> None:
            try:
                for ts_ms in burst_snap:
                    best_seg: SegmentInfo | None = None
                    best_dist = 10_000_000
                    for s in seg_snap:
                        mid = (int(s.start_ms) + int(s.end_ms)) // 2
                        d = abs(mid - ts_ms)
                        if d < best_dist:
                            best_dist = d
                            best_seg = s
                    if best_seg is not None and best_dist <= 15_000:
                        self._get_or_create_seg_thumb(
                            best_seg.path,
                            cam,
                            seg_ts_ms=best_seg.start_ms,
                            max_w=DEFAULT_SCRUB_THUMB_W,
                        )
            except Exception:
                pass
            finally:
                with self._scan_lock:
                    self._prewarm_inflight.discard(key)

        threading.Thread(target=_worker, name=f"prewarm-{cam.slug[:12]}", daemon=True).start()

    def _timeline_signature(
        self,
        entries: Sequence[tuple[str, str]],
        canon: str,
        thresh: float,
        crop_key: str,
    ) -> tuple[Any, ...] | None:
        with self.lock:
            active_slug = safe_slug(self.active_session_id, "") if self.recording else ""
        if active_slug and any(cid == active_slug for cid, _ in entries):
            return None
        try:
            root_mtime = self.tapes_root.stat().st_mtime_ns if self.tapes_root.exists() else 0
        except OSError:
            return None
        parts: list[Any] = [canon, round(thresh, 2), crop_key, root_mtime]
        for cid, kind in entries:
            sdir = self.tapes_root / cid
            try:
                parts.append((cid, kind, sdir.stat().st_mtime_ns))
                for sub in sorted(os.scandir(sdir), key=lambda e: e.name):
                    if sub.is_dir():
                        parts.append((sub.name, sub.stat().st_mtime_ns))
                    elif sub.name in ("motion_v2.json", "motion_events.json", "motion.jsonl"):
                        parts.append((sub.name, sub.stat().st_mtime_ns))
            except OSError:
                return None
        try:
            cst = self.clips_index_path.stat()
            parts.append(("clips", cst.st_mtime_ns, cst.st_size))
        except OSError:
            parts.append(("clips", 0, 0))
        return tuple(parts)

    def tape_timeline(
        self,
        camera_name: str,
        session_id: str,
        buckets: int = 80,
        source_filter: str = "all",
    ) -> dict[str, Any]:
        cam = self._find_camera(camera_name)
        canon = cam.name if cam else (camera_name or "Rack Cam")
        thresh = float(cam.motion_threshold if cam else DEFAULT_MOTION_THRESHOLD)
        ck = self._crop_cache_key(cam) if cam else ""
        sf_norm = self._normalize_source_filter(source_filter)
        cache_key = (session_id, canon, int(buckets), sf_norm)
        if session_id:
            cached_tl = self._timeline_cache.get(cache_key)
            if cached_tl is not None:
                c_sig, c_entries, c_payload = cached_tl
                if c_entries and self._timeline_signature(c_entries, canon, thresh, ck) == c_sig:
                    self._timeline_cache.move_to_end(cache_key)
                    return dict(c_payload)
        entries = self._resolve_session_entries(session_id, source_filter) if session_id else []
        tl_sig = self._timeline_signature(entries, canon, thresh, ck) if (session_id and entries) else None
        if tl_sig is not None:
            cached_tl = self._timeline_cache.get(cache_key)
            if cached_tl is not None and cached_tl[0] == tl_sig:
                self._timeline_cache.move_to_end(cache_key)
                return dict(cached_tl[2])

        segs = self._list_camera_segments(canon, session_id, source_filter=source_filter)
        if not segs:
            return {
                "ok": True,
                "camera": canon,
                "minMs": 0,
                "maxMs": 0,
                "segmentCount": 0,
                "recordedSec": 0,
                "threshold": round(thresh, 2),
                "runs": [],
                "samples": [],
                "allCamSamples": [],
                "cameraNames": [],
                "cameraActivity": {},
                "hasAudio": False,
                "savedClips": [],
                "scanStatus": "ready",
                "scanPct": 100,
                "activity": [],
                "bursts": [],
                "bursts30": [],
            }

        scan_status, scan_pct = self._check_session_scan_needed(entries, cam)

        min_ms = int(segs[0].start_ms)
        max_ms = max(min_ms + 2000, max(int(s.end_ms) for s in segs))
        span = max(1, max_ms - min_ms)
        n_buckets = max(10, min(400, int(buckets)))
        bucket_max = [0.0] * n_buckets
        bucket_has_video = [False] * n_buckets

        for s in segs:
            bi0 = min(n_buckets - 1, max(0, int(((int(s.start_ms) - min_ms) / span) * n_buckets)))
            bi1 = min(n_buckets - 1, max(0, int(((max(int(s.start_ms), int(s.end_ms) - 1) - min_ms) / span) * n_buckets)))
            for bi in range(bi0, bi1 + 1):
                bucket_has_video[bi] = True

        all_samples = self.session_samples(session_id, source_filter=source_filter)
        cam_samples: list[dict[str, Any]] = []
        cam_l = canon.lower()
        slug_l = cam.slug.lower() if cam else ""
        sample_by_file: dict[str, float] = {}
        is_motion_only = self._normalize_source_filter(source_filter) == "motion"
        with self.lock:
            enabled_cams = [
                c for c in self.cameras
                if c.enabled and (not is_motion_only or not self._is_virtual(c))
            ]
        cam_names = [c.name for c in enabled_cams]
        if canon not in cam_names:
            cam_names.insert(0, canon)
        cam_idx_by_l = {c.name.lower(): idx for idx, c in enumerate(enabled_cams)}
        slug_idx_by_l = {c.slug.lower(): idx for idx, c in enumerate(enabled_cams)}
        cam_thresh_by_idx = {idx: float(c.motion_threshold) for idx, c in enumerate(enabled_cams)}
        cam_act: dict[str, dict[str, Any]] = {cn: {"activeSegs": 0, "maxE": 0.0} for cn in cam_names}
        all_cam_bins: dict[int, tuple[int, int, float, int, str]] = {}

        for s in all_samples:
            sc = str(s.get("camera", "")).strip().lower()
            ss = str(s.get("slug", "")).strip().lower()
            e = float(s.get("energy", 0.0))
            c_idx = slug_idx_by_l.get(ss) if ss in slug_idx_by_l else cam_idx_by_l.get(sc)
            if c_idx is not None:
                cn = enabled_cams[c_idx].name
                stat = cam_act[cn]
                if e >= max(1.0, cam_thresh_by_idx[c_idx] * 0.7):
                    stat["activeSegs"] += 1
                if e > stat["maxE"]:
                    stat["maxE"] = round(e, 2)
                s0 = int(s["startMs"])
                s1 = int(s["endMs"])
                k_bin = s0 // 2000
                cur_best = all_cam_bins.get(k_bin)
                k_ch = str(s.get("kind") or "w")
                if cur_best is None or e > cur_best[2]:
                    all_cam_bins[k_bin] = (s0, max(1000, s1 - s0), round(e, 2), c_idx, k_ch)

            if sc != cam_l and (not slug_l or ss != slug_l):
                continue
            cam_samples.append(s)
            fn = str(s.get("file") or "")
            if fn and e > sample_by_file.get(fn, -1.0):
                sample_by_file[fn] = e
            mid = (int(s["startMs"]) + int(s["endMs"])) // 2
            bi = min(n_buckets - 1, max(0, int(((mid - min_ms) / span) * n_buckets)))
            if e > bucket_max[bi]:
                bucket_max[bi] = e

        # Sync SegmentInfo energy with best sample energy
        enriched_segs: list[SegmentInfo] = []
        for s in segs:
            best_e = max(float(s.energy), sample_by_file.get(s.path.name, 0.0))
            enriched_segs.append(replace(s, energy=best_e))

        if not cam_samples:
            for s in enriched_segs:
                e = float(s.energy)
                cam_samples.append(
                    {
                        "camera": canon,
                        "slug": slug_l,
                        "startMs": int(s.start_ms),
                        "endMs": int(s.end_ms),
                        "energy": e,
                    }
                )
                mid = (int(s.start_ms) + int(s.end_ms)) // 2
                bi = min(n_buckets - 1, max(0, int(((mid - min_ms) / span) * n_buckets)))
                if e > bucket_max[bi]:
                    bucket_max[bi] = e

        runs = self._build_runs(enriched_segs)
        recorded_sec = sum(int(r["durationSec"]) for r in runs)
        compact_samples = [
            [
                int(s.start_ms),
                max(1000, int(s.end_ms - s.start_ms)),
                round(float(s.energy), 2),
                s.kind or "w",
            ]
            for s in enriched_segs
        ]
        all_cam_samples = [
            [row[0], row[1], row[2], row[3], row[4]]
            for _, row in sorted(all_cam_bins.items(), key=lambda kv: kv[0])
        ]

        activity = [
            {
                "tMs": int(min_ms + ((i + 0.5) / n_buckets) * span),
                "e": round(bucket_max[i], 2),
                "v": 1 if bucket_has_video[i] else 0,
            }
            for i in range(n_buckets)
        ]
        bursts = [
            {
                "startMs": b["startMs"],
                "endMs": b["endMs"],
                "durationSec": b["durationSec"],
                "peakEnergy": b.get("peakEnergy", 0.0),
            }
            for b in cluster_motion_bursts(
                cam_samples,
                threshold=thresh,
                min_dur_ms=8_000,
                camera=canon,
                resolve_overlap=False,
            )
        ]
        bursts30 = [
            {"startMs": b["startMs"], "endMs": b["endMs"], "durationSec": b["durationSec"]}
            for b in cluster_motion_bursts(
                cam_samples,
                threshold=thresh,
                min_dur_ms=30_000,
                camera=canon,
                resolve_overlap=False,
            )
        ]
        has_emb_aud = self._timeline_has_embedded_audio(entries, enriched_segs)
        saved_clips = self._clips_for_range(min_ms, max_ms) if sf_norm != "motion" else []
        workout_events = self._load_workout_blocks_for_entries(entries) if sf_norm != "motion" else []
        if sf_norm != "motion" and session_id and bursts:
            self._prewarm_workout_thumbs_async(session_id, cam, enriched_segs, bursts)
        payload = {
            "ok": True,
            "camera": canon,
            "minMs": min_ms,
            "maxMs": max_ms,
            "segmentCount": len(enriched_segs),
            "recordedSec": recorded_sec,
            "threshold": round(thresh, 2),
            "runs": runs,
            "samples": compact_samples,
            "allCamSamples": all_cam_samples,
            "cameraNames": cam_names,
            "cameraActivity": cam_act,
            "hasEmbeddedAudio": has_emb_aud,
            "hasAudio": bool(has_emb_aud or self.room_audio.has_audio(min_ms, max_ms)),
            "savedClips": saved_clips,
            "motionEvents": self._load_motion_events_for_entries(entries),
            "workoutEvents": workout_events,
            "scanStatus": scan_status,
            "scanPct": scan_pct,
            "activity": activity,
            "bursts": bursts,
            "bursts30": bursts30,
        }
        if tl_sig is not None and scan_status == "ready":
            self._timeline_cache[cache_key] = (tl_sig, list(entries), dict(payload))
            self._timeline_cache.move_to_end(cache_key)
            while len(self._timeline_cache) > 64:
                self._timeline_cache.popitem(last=False)
        return payload

    def _load_motion_events_for_entries(self, entries: Sequence[tuple[str, str]]) -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        for cid, kind in entries:
            if kind != "motion" and not cid.startswith("motion_"):
                continue
            ev_path = self.tapes_root / cid / "motion_events.json"
            if not ev_path.is_file():
                continue
            try:
                doc = json.loads(ev_path.read_text(encoding="utf-8"))
                rows = doc.get("events") if isinstance(doc, dict) else None
                if isinstance(rows, list):
                    for r in rows:
                        if isinstance(r, dict):
                            events.append(r)
            except Exception:
                pass
        events.sort(key=lambda x: int(x.get("startMs") or 0))
        return events

    def _load_workout_blocks_for_entries(self, entries: Sequence[tuple[str, str]]) -> list[dict[str, Any]]:
        """Summarize each workout tape in `entries` as one scrubbable Surveillance block."""
        phys_cams = [c for c in self._physical_cameras() if c.enabled]
        if not phys_cams:
            return []
        blocks: list[dict[str, Any]] = []
        seen_sids: set[str] = set()
        for cid, kind in entries:
            if not cid or cid in seen_sids or kind == "motion" or cid.startswith("motion_"):
                continue
            seen_sids.add(cid)
            sdir = self.tapes_root / cid
            if not sdir.is_dir():
                continue
            meta = self._tape_meta(cid)
            min_ms: int | None = None
            max_ms: int | None = None
            seg_count = 0
            trigger_cams: list[str] = []
            for pcam in phys_cams:
                cdir = sdir / pcam.slug
                if not cdir.is_dir():
                    continue
                cam_segs = 0
                try:
                    with os.scandir(cdir) as it:
                        for ent in it:
                            nm = ent.name
                            if not (nm.startswith("seg_") and nm.endswith(".ts") and ent.is_file()):
                                continue
                            s_ms = parse_segment_start_ms(nm)
                            if s_ms is None:
                                try:
                                    s_ms = int(ent.stat().st_mtime * 1000) - 2000
                                except OSError:
                                    continue
                            e_ms = s_ms + 2500
                            min_ms = s_ms if (min_ms is None or s_ms < min_ms) else min_ms
                            max_ms = e_ms if (max_ms is None or e_ms > max_ms) else max_ms
                            seg_count += 1
                            cam_segs += 1
                except OSError:
                    continue
                if cam_segs > 0:
                    trigger_cams.append(pcam.name)
            if seg_count < 2 or min_ms is None or max_ms is None:
                continue
            has_aud = bool(self.room_audio.has_audio(min_ms, max_ms))
            blocks.append(
                {
                    "kind": "workout",
                    "sessionId": cid,
                    "name": str(meta.get("name") or cid),
                    "startMs": int(min_ms),
                    "endMs": int(max_ms),
                    "durationSec": max(1, int(round((max_ms - min_ms) / 1000.0))),
                    "actionStartMs": int(min_ms),
                    "peakMs": int((min_ms + max_ms) // 2),
                    "peakEnergy": 0.0,
                    "triggerCameras": trigger_cams,
                    "personDetected": False,
                    "personCount": 0,
                    "personMaxConf": 0.0,
                    "personPeakMs": None,
                    "audioSource": "powerconf" if has_aud else "",
                }
            )
        blocks.sort(key=lambda x: int(x.get("startMs") or 0))
        return blocks

    def _timeline_has_embedded_audio(
        self,
        entries: Sequence[tuple[str, str]],
        segs: Sequence[SegmentInfo],
    ) -> bool:
        if not segs:
            return False
        if self._segment_has_audio(segs[0].path):
            return True
        for s in segs:
            if s.kind == "m":
                return self._segment_has_audio(s.path)
        for cid, kind in entries:
            if kind == "motion" or cid.startswith("motion_"):
                s_json = self.tapes_root / cid / "session.json"
                if s_json.is_file():
                    try:
                        obj = json.loads(s_json.read_text(encoding="utf-8"))
                        if isinstance(obj, dict) and obj.get("audioMuxed"):
                            return True
                    except Exception:
                        pass
        return False

    def _segment_has_audio(self, path: Path) -> bool:
        key = str(path)
        with self._thumb_lock:
            if key in self._seg_audio_cache:
                self._seg_audio_cache.move_to_end(key)
                return self._seg_audio_cache[key]
        has_a = False
        if path.is_file():
            try:
                res = subprocess.run(
                    [
                        self.ffprobe,
                        "-v",
                        "error",
                        "-select_streams",
                        "a:0",
                        "-show_entries",
                        "stream=codec_type",
                        "-of",
                        "csv=p=0",
                        str(path),
                    ],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=5,
                    **_subprocess_no_window_kwargs(),
                )
                has_a = res.returncode == 0 and ("audio" in (res.stdout or "").lower())
            except Exception:
                has_a = False
        with self._thumb_lock:
            self._seg_audio_cache[key] = has_a
            while len(self._seg_audio_cache) > 512:
                self._seg_audio_cache.popitem(last=False)
        return has_a

    def list_tapes(self, source_filter: str = "all") -> dict[str, Any]:
        """List rolling workout & 24/7 motion tapes grouped by local calendar day + live pre-roll ring buffer."""
        sf = self._normalize_source_filter(source_filter)
        with self.lock:
            cams = list(self.cameras)
            active_slug = safe_slug(self.active_session_id, "session") if self.active_session_id else ""
            ret_days = int(self.retention_days)
            ring_snapshot = {k: list(v) for k, v in self.ring_segments.items()}

        def _views_for_sources(phys_slugs: set[str], *, physical_only: bool = False) -> list[str]:
            if physical_only:
                views = [
                    c.name for c in cams
                    if c.enabled and not self._is_virtual(c) and c.slug in phys_slugs
                ]
                return views or [c.name for c in cams if c.enabled and not self._is_virtual(c)]
            views = [c.name for c in cams if c.enabled and self._source_slug_for(c) in phys_slugs]
            return views or [c.name for c in cams if c.enabled]

        tapes: list[dict[str, Any]] = []
        if self.tapes_root.exists():
            try:
                sess_entries = sorted(os.scandir(self.tapes_root), key=lambda e: e.name)
            except OSError:
                sess_entries = []
            for s_ent in sess_entries:
                if not s_ent.is_dir():
                    continue
                sid = s_ent.name
                meta = self._tape_meta(sid)
                kind = meta["kind"]
                if sf != "all" and kind != sf:
                    continue
                is_active = sid == active_slug
                try:
                    sub_entries = [sub for sub in os.scandir(s_ent.path) if sub.is_dir()]
                    sig_parts: list[Any] = [s_ent.stat().st_mtime_ns]
                    for sub in sorted(sub_entries, key=lambda x: x.name):
                        sig_parts.append((sub.name, sub.stat().st_mtime_ns))
                    ev_p = Path(s_ent.path) / "motion_events.json"
                    if ev_p.is_file():
                        sig_parts.append(("ev", ev_p.stat().st_mtime_ns))
                    sess_p = Path(s_ent.path) / "session.json"
                    if sess_p.is_file():
                        sig_parts.append(("sess", sess_p.stat().st_mtime_ns))
                    dir_sig = tuple(sig_parts)
                except OSError:
                    sub_entries = []
                    dir_sig = ()

                cached_rec = None if is_active else self._tape_dir_cache.get(sid)
                if cached_rec is not None and cached_rec[0] == dir_sig and dir_sig:
                    base_info = dict(cached_rec[1])
                else:
                    min_ms: int | None = None
                    max_ms: int | None = None
                    seg_count = 0
                    total_bytes = 0
                    phys_slugs: set[str] = set()
                    ts_set: set[int] = set()
                    for cam_ent in sub_entries:
                        cam_segs = 0
                        try:
                            with os.scandir(cam_ent.path) as it:
                                for f_ent in it:
                                    nm = f_ent.name
                                    if not (nm.startswith("seg_") and nm.endswith(".ts") and f_ent.is_file()):
                                        continue
                                    s_ms = parse_segment_start_ms(nm)
                                    try:
                                        st = f_ent.stat()
                                        sz = int(st.st_size)
                                        if s_ms is None:
                                            s_ms = int(st.st_mtime * 1000) - 2000
                                    except OSError:
                                        sz = 0
                                    if s_ms is None:
                                        continue
                                    ts_set.add(s_ms)
                                    e_ms = s_ms + 2500
                                    min_ms = s_ms if (min_ms is None or s_ms < min_ms) else min_ms
                                    max_ms = e_ms if (max_ms is None or e_ms > max_ms) else max_ms
                                    total_bytes += sz
                                    seg_count += 1
                                    cam_segs += 1
                        except OSError:
                            continue
                        if cam_segs > 0:
                            phys_slugs.add(cam_ent.name)

                    if seg_count == 0 or min_ms is None or max_ms is None:
                        continue
                    runs = self._build_runs_from_timestamps(sorted(ts_set))
                    recorded_sec = sum(int(r["durationSec"]) for r in runs) if runs else max(2, int(round((max_ms - min_ms) / 1000.0)))
                    span_sec = max(2, int(round((max_ms - min_ms) / 1000.0)))
                    dt = datetime.fromtimestamp(min_ms / 1000.0)
                    ev_count = 0
                    person_count = 0
                    if kind == "motion":
                        ev_path = Path(s_ent.path) / "motion_events.json"
                        if ev_path.is_file():
                            try:
                                ev_doc = json.loads(ev_path.read_text(encoding="utf-8"))
                                ev_rows = ev_doc.get("events") if isinstance(ev_doc, dict) else None
                                if isinstance(ev_rows, list):
                                    ev_count = len(ev_rows)
                                    person_count = sum(1 for r in ev_rows if isinstance(r, dict) and r.get("personDetected"))
                            except Exception:
                                pass
                    has_audio = (
                        True
                        if kind == "motion"
                        and (Path(s_ent.path) / "session.json").is_file()
                        and '"audioMuxed": true' in (Path(s_ent.path) / "session.json").read_text(encoding="utf-8", errors="ignore")
                        else self.room_audio.has_audio(min_ms, max_ms)
                    )
                    base_info = {
                        "sessionId": sid,
                        "name": meta["name"],
                        "kind": kind,
                        "isLive": False,
                        "isActive": is_active,
                        "isStub": len(ts_set) <= 1,
                        "date": dt.strftime("%Y-%m-%d"),
                        "startMs": min_ms,
                        "endMs": max_ms,
                        "durationSec": recorded_sec,
                        "recordedSec": recorded_sec,
                        "spanSec": span_sec,
                        "runs": runs,
                        "segmentCount": seg_count,
                        "sizeMb": round(total_bytes / (1024.0 * 1024.0), 1),
                        "physSlugs": sorted(phys_slugs),
                        "eventCount": ev_count,
                        "personCount": person_count,
                        "nonPersonCount": max(0, ev_count - person_count),
                        "hasAudio": bool(has_audio),
                    }
                    if not is_active and dir_sig:
                        self._tape_dir_cache[sid] = (dir_sig, dict(base_info))

                p_slugs = set(base_info.pop("physSlugs", []))
                base_info["isActive"] = is_active
                base_info["cameras"] = _views_for_sources(p_slugs, physical_only=(kind == "motion"))
                now_ms = int(time.time() * 1000)
                if is_active or (not base_info.get("hasAudio") and (now_ms - int(base_info.get("endMs") or 0)) < 600_000):
                    base_info["hasAudio"] = (
                        True
                        if kind == "motion"
                        and (Path(s_ent.path) / "session.json").is_file()
                        and '"audioMuxed": true' in (Path(s_ent.path) / "session.json").read_text(encoding="utf-8", errors="ignore")
                        else self.room_audio.has_audio(base_info["startMs"], base_info["endMs"])
                    )
                else:
                    base_info["hasAudio"] = bool(base_info.get("hasAudio", False))
                tapes.append(base_info)

        tapes.sort(key=lambda t: t["startMs"], reverse=True)

        # Group by date; filter out 1-chunk stubs on any day that already has real recordings
        tapes_by_day: dict[str, list[dict[str, Any]]] = {}
        for t in tapes:
            tapes_by_day.setdefault(t["date"], []).append(t)

        days: list[dict[str, Any]] = []
        for dkey in sorted(tapes_by_day.keys(), reverse=True):
            day_tapes = tapes_by_day[dkey]
            non_stubs = [t for t in day_tapes if not t.get("isStub")]
            kept = non_stubs if non_stubs else day_tapes
            dt = datetime.strptime(dkey, "%Y-%m-%d")
            w_tapes = [t for t in kept if t["kind"] == "workout"]
            m_tapes = [t for t in kept if t["kind"] == "motion"]
            rec_sec = sum(int(t["recordedSec"]) for t in kept)
            w_names = []
            for wt in w_tapes:
                nm = str(wt.get("name") or "").strip()
                if nm and nm != wt["sessionId"] and nm not in w_names:
                    w_names.append(nm)
            days.append(
                {
                    "date": dkey,
                    "label": f"{dt.strftime('%a %b')} {dt.day}",
                    "tapeCount": len(kept),
                    "totalDurationSec": rec_sec,
                    "recordedSec": rec_sec,
                    "workoutSec": sum(int(t["recordedSec"]) for t in w_tapes),
                    "motionSec": sum(int(t["recordedSec"]) for t in m_tapes),
                    "workoutCount": len(w_tapes),
                    "motionCount": len(m_tapes),
                    "eventCount": sum(int(t.get("eventCount") or 0) for t in m_tapes),
                    "personCount": sum(int(t.get("personCount") or 0) for t in m_tapes),
                    "nonPersonCount": sum(int(t.get("nonPersonCount") or 0) for t in m_tapes),
                    "workoutNames": w_names,
                    "totalMb": round(sum(float(t["sizeMb"]) for t in kept), 1),
                    "tapes": kept,
                }
            )

        # Live rolling ring entry (always present when physical ring has segments)
        live_min: int | None = None
        live_max: int | None = None
        live_segs = 0
        live_bytes = 0
        live_phys: set[str] = set()
        seen_paths: set[str] = set()
        if self.ring_root.exists():
            for cam in self._physical_cameras():
                cdir = self.ring_root / cam.slug
                if not cdir.is_dir():
                    continue
                cnt = 0
                try:
                    with os.scandir(cdir) as it:
                        for f_ent in it:
                            nm = f_ent.name
                            if not (nm.startswith("seg_") and nm.endswith(".ts") and f_ent.is_file()):
                                continue
                            s_ms = parse_segment_start_ms(nm)
                            try:
                                st = f_ent.stat()
                                sz = int(st.st_size)
                                if s_ms is None:
                                    s_ms = int(st.st_mtime * 1000) - 2000
                            except OSError:
                                sz = 0
                            if s_ms is None:
                                continue
                            seen_paths.add(f_ent.path)
                            e_ms = s_ms + 2500
                            live_min = s_ms if (live_min is None or s_ms < live_min) else live_min
                            live_max = e_ms if (live_max is None or e_ms > live_max) else live_max
                            live_bytes += sz
                            live_segs += 1
                            cnt += 1
                except OSError:
                    continue
                if cnt > 0:
                    live_phys.add(cam.slug)
        for slug_k, infos in ring_snapshot.items():
            for info in infos:
                p_str = str(info.path)
                if p_str in seen_paths or not info.path.exists():
                    continue
                seen_paths.add(p_str)
                try:
                    live_bytes += int(info.path.stat().st_size)
                except OSError:
                    pass
                live_min = info.start_ms if (live_min is None or info.start_ms < live_min) else live_min
                live_max = info.end_ms if (live_max is None or info.end_ms > live_max) else live_max
                live_segs += 1
                live_phys.add(slug_k)

        live_entry: dict[str, Any] | None = None
        if live_segs > 0 and live_min is not None and live_max is not None:
            dt_l = datetime.fromtimestamp(live_min / 1000.0)
            live_entry = {
                "sessionId": "",
                "isLive": True,
                "label": "Live Buffer",
                "date": dt_l.strftime("%Y-%m-%d"),
                "startMs": live_min,
                "endMs": live_max,
                "durationSec": max(2, int(round((live_max - live_min) / 1000.0))),
                "segmentCount": live_segs,
                "sizeMb": round(live_bytes / (1024.0 * 1024.0), 1),
                "cameras": _views_for_sources(live_phys),
                "hasAudio": self.room_audio.has_audio(live_min, live_max),
            }

        return {
            "ok": True,
            "retentionDays": ret_days,
            "live": live_entry,
            "days": days,
            "tapes": tapes,
        }

    @staticmethod
    def _is_corrupted_h264_frame(frm: np.ndarray | None) -> bool:
        """Detect 1D H.264 macroblock error-concealment smear (any rotation) or flat blank frames."""
        if frm is None or not hasattr(frm, "shape") or len(frm.shape) < 2:
            return True
        h, w = frm.shape[:2]
        if h < 16 or w < 16:
            return True
        step = 2 if max(h, w) > 480 else 1
        lo = frm[h // 2 :: step, ::step].astype(np.float32)
        hi = frm[: h // 2 : step, w // 2 :: step].astype(np.float32)
        if lo.shape[0] < 4 or lo.shape[1] < 4 or hi.shape[0] < 4 or hi.shape[1] < 4:
            return True
        for roi in (lo, hi):
            vd = float(np.mean(np.abs(np.diff(roi, axis=0))))
            hd = float(np.mean(np.abs(np.diff(roi, axis=1))))
            mn, mx = min(vd, hd), max(vd, hd)
            if mx >= 0.8 and (mn < 0.25 or (mn < 3.0 and (mn / (mx + 1e-6)) < 0.38)):
                return True
        return False

    @classmethod
    def _is_corrupted_h264_jpeg(cls, jpg: bytes | None) -> bool:
        if not jpg or len(jpg) <= 100:
            return True
        try:
            arr = np.frombuffer(jpg, dtype=np.uint8)
            img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            return cls._is_corrupted_h264_frame(img)
        except Exception:
            return True

    @staticmethod
    def _crop_cache_key(cam: CameraConfig) -> str:
        x0, y0, x1, y1 = cam.crop
        base = (
            f"r{cam.rotate}_{int(round(x0 * 1000))}_{int(round(y0 * 1000))}_"
            f"{int(round(x1 * 1000))}_{int(round(y1 * 1000))}"
        )
        tlt = normalize_tilt(cam.tilt)
        if tlt != 0.0:
            base = f"{base}_t{int(round(tlt * 10))}"
        return f"{base}_d1" if cam.defish else base

    def _render_segment_thumb_jpeg(
        self,
        seg_path: Path,
        cam: CameraConfig | None,
        max_w: int = DEFAULT_SCRUB_THUMB_W,
        quality: int = DEFAULT_SCRUB_THUMB_Q,
        predecoded_frame: np.ndarray | None = None,
    ) -> bytes | None:
        frm = predecoded_frame
        if frm is not None and self._is_corrupted_h264_frame(frm):
            frm = None
        if frm is None:
            cap = cv2.VideoCapture(str(seg_path))
            if not cap.isOpened():
                return None
            try:
                # Read sequentially from opening IDR keyframe and skip any corrupted/smeared frames.
                for _ in range(20):
                    ok0, f0 = cap.read()
                    if not ok0:
                        break
                    if f0 is not None and not self._is_corrupted_h264_frame(f0):
                        frm = f0
                        break
            finally:
                cap.release()
        if frm is None:
            return None
        if cam:
            frm = apply_frame_transform(frm, cam.crop, cam.rotate, apply_crop=True, tilt=cam.tilt, defish=cam.defish)
        if self._is_corrupted_h264_frame(frm):
            return None
        h, w = frm.shape[:2]
        tw = max(180, min(720, int(max_w)))
        if w > tw:
            th = max(1, int(round(h * (tw / max(1, w)))))
            frm = cv2.resize(frm, (tw, th), interpolation=cv2.INTER_AREA)
        ok_jpg, buf = cv2.imencode(".jpg", frm, [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)])
        return buf.tobytes() if ok_jpg else None

    def _put_mem_thumb(self, mem_key: str, jpg: bytes) -> None:
        with self._thumb_lock:
            self._thumb_mem[mem_key] = jpg
            self._thumb_mem.move_to_end(mem_key)
            while len(self._thumb_mem) > 1200:
                self._thumb_mem.popitem(last=False)

    def _encode_raw_thumb_jpeg(self, frame: np.ndarray) -> bytes | None:
        """Encode a clean physical opening frame at `THUMB_RAW_MAX_W` for shared multi-view storage."""
        if frame is None or frame.size == 0 or self._is_corrupted_h264_frame(frame):
            return None
        h, w = frame.shape[:2]
        frm = frame
        if w > THUMB_RAW_MAX_W:
            th = max(2, int(round(h * (THUMB_RAW_MAX_W / max(1, w)))) // 2 * 2)
            frm = cv2.resize(frm, (THUMB_RAW_MAX_W, th), interpolation=cv2.INTER_AREA)
        ok_jpg, buf = cv2.imencode(".jpg", frm, [int(cv2.IMWRITE_JPEG_QUALITY), THUMB_RAW_QUALITY])
        return buf.tobytes() if ok_jpg else None

    def _render_view_from_raw_jpg(
        self,
        raw_jpg: bytes,
        cam: CameraConfig | None,
        max_w: int = DEFAULT_SCRUB_THUMB_W,
        quality: int = DEFAULT_SCRUB_THUMB_Q,
    ) -> bytes | None:
        """Decode a cached physical raw JPEG and apply camera crop/tilt/defish + resize in memory."""
        if not raw_jpg:
            return None
        arr = np.frombuffer(raw_jpg, dtype=np.uint8)
        frm = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if frm is None or frm.size == 0:
            return None
        if cam:
            frm = apply_frame_transform(frm, cam.crop, cam.rotate, apply_crop=True, tilt=cam.tilt, defish=cam.defish)
        if self._is_corrupted_h264_frame(frm):
            return None
        h, w = frm.shape[:2]
        tw = max(180, min(720, int(max_w)))
        if w > tw:
            th = max(1, int(round(h * (tw / max(1, w)))))
            frm = cv2.resize(frm, (tw, th), interpolation=cv2.INTER_AREA)
        ok_jpg, buf = cv2.imencode(".jpg", frm, [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)])
        return buf.tobytes() if ok_jpg else None

    @staticmethod
    def _cam_for_raw_view(cam: CameraConfig | None, raw_view: bool) -> CameraConfig | None:
        if (not raw_view) or cam is None:
            return cam
        return replace(cam, crop=(0.0, 0.0, 1.0, 1.0), defish=False)

    def _get_or_create_seg_thumb(
        self,
        cam: CameraConfig | None,
        seg_path: Path,
        max_w: int = DEFAULT_SCRUB_THUMB_W,
        quality: int = DEFAULT_SCRUB_THUMB_Q,
        predecoded_frame: np.ndarray | None = None,
        seg_ts_ms: int | None = None,
        preloaded_raw_jpg: bytes | None = None,
        raw_view: bool = False,
    ) -> bytes | None:
        eff_cam = self._cam_for_raw_view(cam, raw_view)
        tw = max(180, min(720, int(max_w)))
        if eff_cam is None or tw > DEFAULT_SCRUB_THUMB_W:
            return self._render_segment_thumb_jpeg(
                seg_path, eff_cam, max_w=tw, quality=quality, predecoded_frame=predecoded_frame
            )
        ck = ("raw_" + self._crop_cache_key(eff_cam)) if raw_view else self._crop_cache_key(eff_cam)
        mem_key = f"{eff_cam.slug}/{ck}/{seg_path.stem}"
        with self._thumb_lock:
            hit = self._thumb_mem.get(mem_key)
            if hit is not None:
                if not self._is_corrupted_h264_jpeg(hit):
                    self._thumb_mem.move_to_end(mem_key)
                    return hit
                self._thumb_mem.pop(mem_key, None)

        phys_slug = self._source_slug_for(cam)
        ts_ms = int(seg_ts_ms) if seg_ts_ms is not None else day_and_ts_from_stem(seg_path.stem)[1]

        raw_jpg = preloaded_raw_jpg
        if not raw_jpg:
            raw_jpg = self.thumb_store.get_nearest(phys_slug, THUMB_RAW_KEY, ts_ms)

        if raw_jpg:
            jpg = self._render_view_from_raw_jpg(raw_jpg, cam, max_w=tw, quality=quality)
            if jpg:
                self._put_mem_thumb(mem_key, jpg)
                return jpg

        # Cache miss (e.g., pre-upgrade tape): decode clean opening frame from video, store raw once
        frm = predecoded_frame
        if frm is not None and self._is_corrupted_h264_frame(frm):
            frm = None
        if frm is None:
            cap = cv2.VideoCapture(str(seg_path))
            if cap.isOpened():
                try:
                    for _ in range(20):
                        ok0, f0 = cap.read()
                        if not ok0:
                            break
                        if f0 is not None and not self._is_corrupted_h264_frame(f0):
                            frm = f0
                            break
                finally:
                    cap.release()
        if frm is not None:
            raw_new = self._encode_raw_thumb_jpeg(frm)
            if raw_new:
                self.thumb_store.put(phys_slug, THUMB_RAW_KEY, seg_path.stem, ts_ms, raw_new)
                jpg = self._render_view_from_raw_jpg(raw_new, eff_cam, max_w=tw, quality=quality)
                if jpg:
                    self._put_mem_thumb(mem_key, jpg)
                    return jpg

        jpg = self._render_segment_thumb_jpeg(
            seg_path,
            eff_cam,
            max_w=tw,
            quality=quality,
            predecoded_frame=predecoded_frame,
        )
        if not jpg:
            return None
        self._put_mem_thumb(mem_key, jpg)
        return jpg

    def get_tape_frame_jpeg(
        self,
        camera_name: str,
        session_id: str,
        ts_ms: int,
        max_w: int = 480,
        max_gap_ms: int | None = None,
        source_filter: str = "all",
        raw_view: bool = False,
    ) -> bytes | None:
        self._interactive_busy_until = max(self._interactive_busy_until, time.monotonic() + 3.0)
        cam = self._cam_for_raw_view(self._find_camera(camera_name), raw_view)
        segs = self._list_camera_segments(camera_name, session_id, source_filter=source_filter)
        if not segs:
            self._set_cut_error("no_segments", "No matching video segments found", 404)
            return None

        starts = [s.start_ms for s in segs]
        idx = bisect.bisect_right(starts, ts_ms) - 1
        cands: list[tuple[int, SegmentInfo]] = []
        if idx >= 0:
            cands.append((idx, segs[idx]))
        if idx + 1 < len(segs):
            cands.append((idx + 1, segs[idx + 1]))
        if not cands:
            cands.append((0, segs[0]))
        best_idx, best = min(cands, key=lambda pair: abs(((pair[1].start_ms + pair[1].end_ms) // 2) - ts_ms))

        if max_gap_ms is not None:
            if best.start_ms <= ts_ms <= best.end_ms:
                dist = 0
            else:
                dist = min(abs(ts_ms - best.start_ms), abs(ts_ms - best.end_ms))
            if dist > int(max_gap_ms):
                return None

        candidate_indices = [best_idx]
        for delta in (-1, 1, -2, 2, -3, 3):
            ni = best_idx + delta
            if 0 <= ni < len(segs):
                candidate_indices.append(ni)

        for ci in candidate_indices:
            cand_seg = segs[ci]
            if cam and int(max_w) <= DEFAULT_SCRUB_THUMB_W:
                cached = self._get_or_create_seg_thumb(
                    cam, cand_seg.path, max_w=DEFAULT_SCRUB_THUMB_W, raw_view=raw_view
                )
                if cached:
                    return cached

            cap = cv2.VideoCapture(str(cand_seg.path))
            if not cap.isOpened():
                continue
            try:
                # Read sequentially from the opening IDR keyframe, skipping any corrupted frames.
                first_frm = None
                for _ in range(20):
                    ok0, f0 = cap.read()
                    if not ok0:
                        break
                    if f0 is not None and not self._is_corrupted_h264_frame(f0):
                        first_frm = f0
                        break
                if first_frm is None:
                    continue

                frm = first_frm
                offset_ms = ts_ms - cand_seg.start_ms
                if ci == best_idx and 600 <= offset_ms <= 1900:
                    grabs = min(20, max(1, int(offset_ms // 80)))
                    ok_g = True
                    for _ in range(grabs):
                        if not cap.grab():
                            ok_g = False
                            break
                    if ok_g:
                        ok_r, f_later = cap.retrieve()
                        if ok_r and f_later is not None and not self._is_corrupted_h264_frame(f_later):
                            frm = f_later

                if cam:
                    frm = apply_frame_transform(frm, cam.crop, cam.rotate, apply_crop=True, tilt=cam.tilt, defish=cam.defish)
                if self._is_corrupted_h264_frame(frm):
                    continue
                h, w = frm.shape[:2]
                tw = max(180, min(720, int(max_w)))
                if w > tw:
                    th = max(1, int(round(h * (tw / max(1, w)))))
                    frm = cv2.resize(frm, (tw, th), interpolation=cv2.INTER_AREA)
                ok_jpg, buf = cv2.imencode(".jpg", frm, [int(cv2.IMWRITE_JPEG_QUALITY), 72])
                if ok_jpg:
                    return buf.tobytes()
            finally:
                cap.release()
        return None

    def tape_frame_pack(
        self,
        camera_name: str,
        session_id: str,
        start_ms: int | None = None,
        end_ms: int | None = None,
        count: int = 80,
        max_w: int = DEFAULT_SCRUB_THUMB_W,
        source_filter: str = "all",
        raw_view: bool = False,
    ) -> dict[str, Any]:
        self._interactive_busy_until = max(self._interactive_busy_until, time.monotonic() + 3.0)
        cam = self._cam_for_raw_view(self._find_camera(camera_name), raw_view)
        canon = cam.name if cam else (camera_name or "Rack Cam")
        segs = self._list_camera_segments(canon, session_id, source_filter=source_filter)
        if not segs:
            return {
                "ok": True,
                "camera": canon,
                "minMs": 0,
                "maxMs": 0,
                "winStartMs": 0,
                "winEndMs": 0,
                "frames": [],
            }

        min_ms = int(segs[0].start_ms)
        max_ms = max(min_ms + 2000, max(int(s.end_ms) for s in segs))
        filtered = segs
        if start_ms is not None or end_ms is not None:
            w0 = int(start_ms) if start_ms is not None else min_ms
            w1 = int(end_ms) if end_ms is not None else max_ms
            sub = [s for s in segs if s.end_ms >= w0 - 2500 and s.start_ms <= w1 + 2500]
            if sub:
                filtered = sub

        n = max(1, min(180, int(count)))
        if len(filtered) <= n:
            picked_indices = list(range(len(filtered)))
        elif n == 1:
            picked_indices = [len(filtered) // 2]
        else:
            seen_idx: set[int] = set()
            picked_indices = []
            last = len(filtered) - 1
            for i in range(n):
                idx = int(round((i * last) / (n - 1)))
                if idx not in seen_idx:
                    seen_idx.add(idx)
                    picked_indices.append(idx)

        tw = max(180, min(720, int(max_w)))
        raw_map: dict[str, bytes] = {}
        if cam is not None and tw <= DEFAULT_SCRUB_THUMB_W:
            phys_slug = self._source_slug_for(cam)
            batch_items = [(filtered[fi].path.stem, int(filtered[fi].start_ms)) for fi in picked_indices]
            raw_map = self.thumb_store.get_batch_nearest(phys_slug, THUMB_RAW_KEY, batch_items)

        def _load_clean(filt_idx: int) -> bytes | None:
            seg_item = filtered[filt_idx]
            jpg = self._get_or_create_seg_thumb(
                cam,
                seg_item.path,
                max_w=tw,
                seg_ts_ms=int(seg_item.start_ms),
                preloaded_raw_jpg=raw_map.get(seg_item.path.stem),
                raw_view=raw_view,
            )
            if jpg:
                return jpg
            for delta in (-1, 1, -2, 2, -3, 3):
                ni = filt_idx + delta
                if 0 <= ni < len(filtered):
                    alt_seg = filtered[ni]
                    alt = self._get_or_create_seg_thumb(
                        cam,
                        alt_seg.path,
                        max_w=tw,
                        seg_ts_ms=int(alt_seg.start_ms),
                        preloaded_raw_jpg=raw_map.get(alt_seg.path.stem),
                        raw_view=raw_view,
                    )
                    if alt:
                        return alt
            return None

        if len(picked_indices) > 4:
            with ThreadPoolExecutor(max_workers=4) as pool:
                jpgs = list(pool.map(_load_clean, picked_indices))
        else:
            jpgs = [_load_clean(fi) for fi in picked_indices]

        frames: list[dict[str, Any]] = []
        for fi, jpg in zip(picked_indices, jpgs):
            seg = filtered[fi]
            if jpg:
                frames.append(
                    {
                        "tsMs": (int(seg.start_ms) + int(seg.end_ms)) // 2,
                        "jpg": base64.b64encode(jpg).decode("ascii"),
                    }
                )
        picked_segs = [filtered[fi] for fi in picked_indices]
        return {
            "ok": True,
            "camera": canon,
            "minMs": min_ms,
            "maxMs": max_ms,
            "winStartMs": int(picked_segs[0].start_ms),
            "winEndMs": int(picked_segs[-1].end_ms),
            "frames": frames,
        }

    def _attach_burst_thumbs(self, session_id: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Populate base64 midpoint thumbnails on burst/set items in parallel (max 4 workers)."""
        self._interactive_busy_until = max(self._interactive_busy_until, time.monotonic() + 3.0)
        if not items:
            return items
        segs_by_cam: dict[str, tuple[CameraConfig | None, list[SegmentInfo], list[int]]] = {}
        for b_item in items:
            cname = str(b_item.get("camera") or "")
            if cname and cname not in segs_by_cam:
                c_obj = self._find_camera(cname)
                c_segs = self._list_camera_segments(cname, session_id)
                segs_by_cam[cname] = (c_obj, c_segs, [s.start_ms for s in c_segs])

        def _load_burst_thumb(b_item: dict[str, Any]) -> str:
            cname = str(b_item.get("camera") or "")
            c_obj, c_segs, starts = segs_by_cam.get(cname, (None, [], []))
            if not c_segs:
                return ""
            mid_ms = (int(b_item["startMs"]) + int(b_item["endMs"])) // 2
            idx = bisect.bisect_right(starts, mid_ms) - 1
            cands: list[SegmentInfo] = []
            if idx >= 0:
                cands.append(c_segs[idx])
            if idx + 1 < len(c_segs):
                cands.append(c_segs[idx + 1])
            if not cands:
                cands.append(c_segs[0])
            best = min(cands, key=lambda s: abs(((s.start_ms + s.end_ms) // 2) - mid_ms))
            jpg = self._get_or_create_seg_thumb(c_obj, best.path, max_w=DEFAULT_SCRUB_THUMB_W)
            if not jpg:
                return ""
            return "data:image/jpeg;base64," + base64.b64encode(jpg).decode("ascii")

        if len(items) > 1:
            with ThreadPoolExecutor(max_workers=4) as pool:
                thumbs = list(pool.map(_load_burst_thumb, items))
            for b_item, th in zip(items, thumbs):
                b_item["thumb"] = th
        else:
            items[0]["thumb"] = _load_burst_thumb(items[0])
        return items

    def bursts_for_session(
        self,
        session_id: str,
        around_ms: int | None = None,
        camera: str | None = None,
        min_dur_sec: float | None = None,
    ) -> list[dict[str, Any]]:
        samples = self.session_samples(session_id)
        cam_cfg = self._find_camera(camera) if camera and camera.strip() else None
        thresh = (
            cam_cfg.motion_threshold
            if cam_cfg
            else min((c.motion_threshold for c in self.cameras), default=DEFAULT_MOTION_THRESHOLD)
        )
        min_dur_ms = int(round(max(1.0, min_dur_sec) * 1000)) if min_dur_sec is not None else 4000
        bursts = cluster_motion_bursts(
            samples,
            threshold=thresh,
            min_dur_ms=min_dur_ms,
            camera=(cam_cfg.name if cam_cfg else None),
            resolve_overlap=(cam_cfg is None),
        )
        limit = 20
        if around_ms is not None:
            bursts.sort(key=lambda b: abs(int(b["endMs"]) - around_ms))
            bursts = bursts[:limit]
            bursts.sort(key=lambda b: int(b["startMs"]))
        else:
            bursts = bursts[-limit:]
        return self._attach_burst_thumbs(session_id, bursts)

    @staticmethod
    def _map_smart_station(
        camera_name: str | None,
        equip: str | None = None,
        ex_name: str | None = None,
    ) -> str | None:
        cam = (camera_name or "").strip().lower()
        eq = (equip or "").strip().lower()
        ex = (ex_name or "").strip().lower()
        if eq == "db" or "dumbbell" in ex:
            if "smith cam" in cam:
                return "db_floor"
            return None
        if eq == "cable" or any(w in ex for w in ("pulldown", "pushdown", "cable", "face pull", "lat pull")):
            if "smith cam" in cam:
                return "marcy_cable_stack"
            if "leg machine" in cam:
                return "marcy_cable_stack_leg"
            if "rack cam" in cam or not cam:
                return "cable_stack"
        if "fly machine" in cam:
            return "chest_fly_cam"
        if "leg machine" in cam:
            return "leg_machine"
        if "smith cam" in cam:
            return "smith_bar"
        if "rack cam" in cam:
            return "rack_barbell"
        return None

    @staticmethod
    def _smart_set_label(source: str, station: str | None, rep_count: float | None, marker_used: bool) -> str:
        st = (station or "").lower()
        if source == "equipment":
            noun = "Stack" if "cable" in st else ("Machine" if ("fly" in st or "leg" in st) else "Bar")
            reps = f" · ~{int(round(rep_count))} reps" if rep_count and rep_count >= 2 else ""
            tag = " ★" if marker_used else ""
            return f"{noun}{reps}{tag}"
        if source in ("db_pose", "db_rack"):
            reps = f" · ~{int(round(rep_count))} reps" if rep_count and rep_count >= 2 else ""
            return f"DB Pose{reps}"
        return "Motion"

    @staticmethod
    def _ffmpeg_segs_input_args(
        segs: list[SegmentInfo],
        concat_path: Path,
        ss_sec: float,
        dur_sec: float,
    ) -> list[str]:
        if len(segs) == 1 and segs[0].kind == "r" and ss_sec > 6.0:
            pre_ss = max(0.0, ss_sec - 4.0)
            post_ss = max(0.0, ss_sec - pre_ss)
            return [
                "-ss", f"{pre_ss:.3f}",
                "-i", str(segs[0].path.resolve()),
                "-ss", f"{post_ss:.3f}",
                "-t", f"{dur_sec:.3f}",
            ]
        return [
            "-f", "concat",
            "-safe", "0",
            "-i", str(concat_path),
            "-ss", f"{ss_sec:.3f}",
            "-t", f"{dur_sec:.3f}",
        ]

    def _encode_smart_scan_clip(
        self,
        cam_cfg: CameraConfig,
        session_id: str,
        start_ms: int,
        end_ms: int,
        out_path: Path,
        *,
        scan_fps: float = 24.0,
    ) -> bool:
        """Encode a fast 480p silent temporary MP4 for Smart Set optical-flow/Pose scanning."""
        segs = self.find_segments(cam_cfg.name, session_id, start_ms, end_ms)
        if not segs:
            return False
        win_segs = [s for s in segs if s.end_ms >= start_ms - 4000 and s.start_ms <= end_ms + 4000]
        if win_segs:
            segs = win_segs
        src_size = self._probe_segment_dims(segs[0].path) if cam_cfg.defish else (WYZE_V3_REF_W, WYZE_V3_REF_H)
        vf_cam = build_ffmpeg_vf(
            cam_cfg.crop,
            cam_cfg.rotate,
            tilt=cam_cfg.tilt,
            defish=cam_cfg.defish,
            src_size=src_size,
            fast_defish=True,
            pre_fps=scan_fps,
            max_out_w=480,
        )
        if vf_cam:
            vf = vf_cam if cam_cfg.defish else f"{vf_cam},scale=480:-2"
        else:
            vf = f"fps={float(scan_fps):g},scale=480:-2"
        first_start_ms = segs[0].start_ms
        ss_sec = max(0.0, (start_ms - first_start_ms) / 1000.0)
        dur_sec = max(1.0, (end_ms - start_ms) / 1000.0)
        concat_path = out_path.with_name(f".scan_concat_{uuid.uuid4().hex[:8]}.txt")
        try:
            in_args = self._ffmpeg_segs_input_args(segs, concat_path, ss_sec, dur_sec)
            if not (len(segs) == 1 and segs[0].kind == "r" and ss_sec > 6.0):
                lines = [
                    f"file '{s.path.resolve().as_posix().replace(chr(39), r"'\''")}'"
                    for s in segs
                ]
                concat_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            cuda_ok = self._probe_ffmpeg_cuda_hwaccel()
            for force_cpu in (False, True):
                enc_args, used_nvenc = build_h264_video_enc_args(self.ffmpeg, quality="scan", force_cpu=force_cpu)
                use_hw = (not force_cpu) and used_nvenc and cuda_ok
                cmd = [
                    self.ffmpeg,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    *(["-hwaccel", "cuda"] if use_hw else []),
                    *in_args,
                    "-vf",
                    vf,
                    *enc_args,
                    "-an",
                    str(out_path),
                ]
                res = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=max(20, int(dur_sec * 0.5) + 15),
                    **_subprocess_priority_kwargs("above_normal"),
                )
                if res.returncode == 0 and out_path.is_file() and out_path.stat().st_size > 1000:
                    return True
                if not used_nvenc:
                    return False
                out_path.unlink(missing_ok=True)
            return False
        except Exception:
            return False
        finally:
            concat_path.unlink(missing_ok=True)

    def detect_smart_sets(
        self,
        session_id: str,
        *,
        camera: str | None = None,
        equip: str | None = None,
        ex_name: str | None = None,
        around_ms: int | None = None,
        window_start_ms: int | None = None,
        window_end_ms: int | None = None,
        min_dur_sec: float = 10.0,
    ) -> list[dict[str, Any]]:
        """3-layer Smart Set Detector: window scoping -> station/pose tracker -> tightened 10s motion fallback."""
        samples = self.session_samples(session_id)
        cam_cfg = self._find_camera(camera) if camera and camera.strip() else None
        cam_name = cam_cfg.name if cam_cfg else (camera.strip() if camera and camera.strip() else "Rack Cam")
        thresh = (
            cam_cfg.motion_threshold
            if cam_cfg
            else min((c.motion_threshold for c in self.cameras), default=DEFAULT_MOTION_THRESHOLD)
        )

        # Narrow samples to [window_start_ms, window_end_ms] or around_ms +- 20 min
        if window_start_ms is not None and window_end_ms is not None and window_end_ms > window_start_ms:
            win_s = max(0, int(window_start_ms) - 10_000)
            win_e = int(window_end_ms) + 10_000
        elif around_ms is not None:
            win_s = max(0, int(around_ms) - 1_200_000)
            win_e = int(around_ms) + 1_200_000
        else:
            win_s = None
            win_e = None

        scoped_samples = (
            [s for s in samples if int(s["endMs"]) >= win_s and int(s["startMs"]) <= win_e]
            if (win_s is not None and win_e is not None)
            else samples
        )
        if not scoped_samples and samples:
            scoped_samples = samples
            win_s = None
            win_e = None

        eff_min_ms = int(round(max(4.0, float(min_dur_sec)) * 1000))
        motion_fallback = cluster_motion_bursts(
            scoped_samples,
            threshold=thresh,
            min_dur_ms=eff_min_ms,
            merge_gap_ms=3500,
            pad_before_ms=2500,
            pad_after_ms=2000,
            camera=(cam_cfg.name if cam_cfg else None),
            resolve_overlap=(cam_cfg is None),
        )
        for m in motion_fallback:
            m["source"] = "motion"
            m["note"] = self._smart_set_label("motion", None, None, False)

        station = self._map_smart_station(cam_name, equip=equip, ex_name=ex_name)
        eq_results: list[dict[str, Any]] = []
        active_rois = cluster_motion_bursts(
            scoped_samples,
            threshold=thresh,
            min_dur_ms=8000,
            merge_gap_ms=(15_000 if station in ("db_rack", "db_floor") else 3500),
            pad_before_ms=3000,
            pad_after_ms=2500,
            camera=(cam_cfg.name if cam_cfg else None),
            resolve_overlap=(cam_cfg is None),
        )

        if station and cam_cfg and active_rois:
            # Tile any >120s continuous activity blob into overlapping <=120s sub-windows anchored around `around_ms`
            chunk_win_ms = 120_000
            chunk_step_ms = 105_000
            tiled_cands: list[dict[str, Any]] = []
            for b in active_rois:
                bs = int(b["startMs"])
                be = int(b["endMs"])
                if be - bs <= chunk_win_ms:
                    tiled_cands.append(b)
                    continue
                if around_ms is not None and bs <= int(around_ms) <= be:
                    c0 = max(bs, min(be - chunk_win_ms, int(around_ms) - chunk_win_ms // 2))
                    c1 = min(be, c0 + chunk_win_ms)
                    windows_ms: list[tuple[int, int]] = [(c0, c1)]
                    cur_e = c0 + (chunk_win_ms - chunk_step_ms)
                    while cur_e - 10_000 > bs and len(windows_ms) < 8:
                        w0 = max(bs, cur_e - chunk_win_ms)
                        windows_ms.append((w0, min(be, w0 + chunk_win_ms)))
                        if w0 <= bs:
                            break
                        cur_e = w0 + (chunk_win_ms - chunk_step_ms)
                    cur_s = c1 - (chunk_win_ms - chunk_step_ms)
                    while cur_s + 10_000 < be and len(windows_ms) < 8:
                        w1 = min(be, cur_s + chunk_win_ms)
                        windows_ms.append((max(bs, w1 - chunk_win_ms), w1))
                        if w1 >= be:
                            break
                        cur_s += chunk_step_ms
                else:
                    windows_ms = []
                    cur_s = bs
                    while cur_s < be and len(windows_ms) < 8:
                        w1 = min(be, cur_s + chunk_win_ms)
                        w0 = max(bs, w1 - chunk_win_ms) if w1 == be else cur_s
                        windows_ms.append((w0, w1))
                        if w1 >= be:
                            break
                        cur_s += chunk_step_ms
                for w0, w1 in windows_ms:
                    tiled_cands.append({**b, "startMs": w0, "endMs": w1})

            if around_ms is not None:
                a_ms = int(around_ms)
                tiled_cands.sort(
                    key=lambda b: (
                        0 if (int(b["startMs"]) <= a_ms <= int(b["endMs"])) else min(abs(a_ms - int(b["startMs"])), abs(a_ms - int(b["endMs"]))),
                        abs(((int(b["startMs"]) + int(b["endMs"])) // 2) - a_ms),
                    )
                )

            is_db_st = station in ("db_rack", "db_floor")
            max_chunks = 2 if is_db_st else 4
            max_tot_ms = 220_000 if is_db_st else 240_000
            picked: list[dict[str, Any]] = []
            tot_ms = 0
            for b in tiled_cands:
                if len(picked) >= max_chunks:
                    break
                dur_b = max(1000, int(b["endMs"]) - int(b["startMs"]))
                if picked and (tot_ms + dur_b) > max_tot_ms:
                    continue
                picked.append(b)
                tot_ms += dur_b

            segs = self._list_camera_segments(cam_cfg.name, session_id)
            clean_sid = safe_slug(session_id or "ring", "ring")
            cache_path = self.tapes_root / clean_sid / "smart_sets_v5.json"
            cache_doc: dict[str, Any] = {}
            if cache_path.is_file():
                try:
                    raw_c = json.loads(cache_path.read_text(encoding="utf-8"))
                    if isinstance(raw_c, dict):
                        cache_doc = raw_c
                except Exception:
                    cache_doc = {}

            # Key cache cleanly by (cam, station, win_bounds, picked_bounds, segment mtime signature)
            if segs and picked:
                min_p = min(int(b["startMs"]) for b in picked)
                max_p = max(int(b["endMs"]) for b in picked)
                rel_segs = [s for s in segs if s.end_ms >= min_p and s.start_ms <= max_p]
                mtime_sig = "|".join(
                    f"{s.path.name}:{s.end_ms}:{(s.path.stat().st_mtime_ns if s.path.exists() else 0)}"
                    for s in rel_segs[-12:]
                )
                ck = f"{cam_cfg.name}|{station}|{win_s}:{win_e}|{min_p}:{max_p}|{hashlib.sha1(mtime_sig.encode()).hexdigest()[:12]}"
            else:
                ck = ""

            if ck and isinstance(cache_doc.get(ck), list):
                eq_results = [dict(x) for x in cache_doc[ck]]
            elif ck:
                scan_fps = 5.0 if is_db_st else 25.0
                scan_t0 = time.monotonic()
                detected_all: list[dict[str, Any]] = []
                encode_failed = False
                for idx_b, b in enumerate(picked):
                    if idx_b > 0 and (time.monotonic() - scan_t0) > 10.0:
                        break
                    b_s = int(b["startMs"])
                    b_e = int(b["endMs"])
                    scan_tmp = self.previews_root / f".smart_scan_{clean_sid[:16]}_{uuid.uuid4().hex[:8]}.mp4"
                    try:
                        if not self._encode_smart_scan_clip(cam_cfg, session_id, b_s, b_e, scan_tmp, scan_fps=scan_fps):
                            encode_failed = True
                            continue
                        sets_in_chunk = detect_station_sets_for_video(scan_tmp, station, use_nvdec=True)
                    finally:
                        scan_tmp.unlink(missing_ok=True)
                    for item in sets_in_chunk:
                        s_ms = b_s + int(round(float(item["startSec"]) * 1000.0))
                        e_ms = b_s + int(round(float(item["endSec"]) * 1000.0))
                        if e_ms - s_ms < 4000:
                            continue
                        src = str(item.get("source") or "equipment")
                        reps = item.get("repCount")
                        mk = bool(item.get("markerUsed"))
                        detected_all.append({
                            "id": f"{safe_slug(cam_cfg.name)}_{s_ms}",
                            "camera": cam_cfg.name,
                            "startMs": s_ms,
                            "endMs": e_ms,
                            "rawStartMs": s_ms,
                            "rawEndMs": e_ms,
                            "durationSec": max(1, int(round((e_ms - s_ms) / 1000.0))),
                            "peakEnergy": float(b.get("peakEnergy") or thresh),
                            "meanEnergy": float(b.get("meanEnergy") or thresh),
                            "source": src,
                            "station": station,
                            "repCount": reps,
                            "markerUsed": mk,
                            "note": self._smart_set_label(src, station, reps, mk),
                        })
                    if is_db_st and around_ms is not None:
                        a_ms = int(around_ms)
                        if any(
                            x.get("source") == "db_pose"
                            and int(x["startMs"]) <= a_ms + 60_000
                            and int(x["endMs"]) >= a_ms - 60_000
                            for x in detected_all
                        ):
                            break
                detected_all.sort(key=lambda x: int(x["startMs"]))
                deduped: list[dict[str, Any]] = []
                for item in detected_all:
                    if deduped and int(item["startMs"]) <= int(deduped[-1]["endMs"]) + 2000 and item["source"] == deduped[-1]["source"]:
                        prev = deduped[-1]
                        u_s = min(int(prev["startMs"]), int(item["startMs"]))
                        u_e = max(int(prev["endMs"]), int(item["endMs"]))
                        p_rep = float(prev["repCount"]) if prev.get("repCount") is not None else -1.0
                        c_rep = float(item["repCount"]) if item.get("repCount") is not None else -1.0
                        best_reps = item.get("repCount") if c_rep > p_rep else prev.get("repCount")
                        best_mk = bool(prev.get("markerUsed")) or bool(item.get("markerUsed"))
                        prev.update({
                            "startMs": u_s,
                            "endMs": u_e,
                            "rawStartMs": u_s,
                            "rawEndMs": u_e,
                            "durationSec": max(1, int(round((u_e - u_s) / 1000.0))),
                            "repCount": best_reps,
                            "markerUsed": best_mk,
                            "note": self._smart_set_label(str(prev["source"]), station, best_reps, best_mk),
                        })
                    else:
                        deduped.append(item)
                eq_results = deduped
                if eq_results or not encode_failed:
                    try:
                        cache_path.parent.mkdir(parents=True, exist_ok=True)
                        cache_doc[ck] = eq_results
                        if len(cache_doc) > 32:
                            oldest = list(cache_doc.keys())[: len(cache_doc) - 32]
                            for k_old in oldest:
                                cache_doc.pop(k_old, None)
                        tmp_cp = cache_path.with_suffix(".tmp")
                        tmp_cp.write_text(json.dumps(cache_doc), encoding="utf-8")
                        tmp_cp.replace(cache_path)
                    except OSError:
                        pass

        # Merge equipment/pose detections with any large uncovered motion clusters (>=18s)
        combined: list[dict[str, Any]] = list(eq_results)
        for mf in motion_fallback:
            ms, me = int(mf["startMs"]), int(mf["endMs"])
            if eq_results:
                covered = any(min(me, int(eq["endMs"])) - max(ms, int(eq["startMs"])) > 3000 for eq in eq_results)
                if covered or (me - ms) < 18_000:
                    continue
            combined.append(mf)

        combined.sort(key=lambda b: int(b["startMs"]))
        if len(combined) > 20:
            if around_ms is not None:
                combined.sort(key=lambda b: abs(int(b["endMs"]) - int(around_ms)))
                combined = combined[:20]
                combined.sort(key=lambda b: int(b["startMs"]))
            else:
                combined = combined[-20:]
        return self._attach_burst_thumbs(session_id, combined)

    def _thumb_near_ms(
        self,
        camera_name: str,
        session_id: str,
        target_ms: int,
        max_w: int = DEFAULT_SCRUB_THUMB_W,
    ) -> str:
        jpg = self.get_tape_frame_jpeg(camera_name, session_id, target_ms, max_w=max_w)
        if not jpg:
            return ""
        return "data:image/jpeg;base64," + base64.b64encode(jpg).decode("ascii")

    def get_snapshot_jpeg(
        self,
        camera_name: str | None = None,
        raw: bool = False,
        hires: bool = False,
        rotate_override: int | None = None,
        tilt_override: float | None = None,
        crop_override: tuple[float, float, float, float] | None = None,
        defish_override: bool | None = None,
    ) -> bytes | None:
        cam = self._find_camera(camera_name)
        if not cam:
            return None
        eff_rot = normalize_rotate(rotate_override) if rotate_override is not None else cam.rotate
        eff_tilt = normalize_tilt(tilt_override) if tilt_override is not None else cam.tilt
        eff_crop = normalize_crop(crop_override) if crop_override is not None else cam.crop
        eff_defish = bool(defish_override) if defish_override is not None else cam.defish
        apply_defish = bool(eff_defish and not raw)
        media_slug = self._source_slug_for(cam)
        src_cam = self._source_camera(cam)

        if hires:
            with self.lock:
                segs = list(self.ring_segments.get(cam.slug) or self.ring_segments.get(media_slug, []))
            for seg in reversed(segs[-4:]):
                if seg.path.exists():
                    cap = cv2.VideoCapture(str(seg.path))
                    if cap.isOpened():
                        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
                        if total > 1:
                            cap.set(cv2.CAP_PROP_POS_FRAMES, total - 1)
                        ok, frm = cap.read()
                        if (not ok or frm is None) and total > 1:
                            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                            ok, frm = cap.read()
                        cap.release()
                        if ok and frm is not None:
                            frm = apply_frame_transform(
                                frm, eff_crop, eff_rot, apply_crop=not raw, tilt=eff_tilt, defish=apply_defish
                            )
                            ok_jpg, buf = cv2.imencode(".jpg", frm, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
                            if ok_jpg:
                                return buf.tobytes()

        live_jpg = self.live_hub.recent_frame(media_slug, max_age_sec=2.0)
        if not live_jpg and self._started and cam.enabled and src_cam.rtsp_url:
            deadline = time.monotonic() + 2.5
            while time.monotonic() < deadline:
                time.sleep(0.15)
                live_jpg = self.live_hub.recent_frame(media_slug, max_age_sec=2.0)
                if live_jpg:
                    break
        if live_jpg:
            if not raw and (eff_rot != 0 or eff_tilt != 0.0 or apply_defish or eff_crop != (0.0, 0.0, 1.0, 1.0)):
                img = cv2.imdecode(np.frombuffer(live_jpg, np.uint8), cv2.IMREAD_COLOR)
                if img is not None:
                    img = apply_frame_transform(img, eff_crop, eff_rot, apply_crop=True, tilt=eff_tilt, defish=apply_defish)
                    ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
                    if ok:
                        return buf.tobytes()
            elif eff_rot != 0 or eff_tilt != 0.0:
                img = cv2.imdecode(np.frombuffer(live_jpg, np.uint8), cv2.IMREAD_COLOR)
                if img is not None:
                    img = apply_frame_transform(img, eff_crop, eff_rot, apply_crop=False, tilt=eff_tilt)
                    ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
                    if ok:
                        return buf.tobytes()
            return live_jpg

        with self.lock:
            segs = list(self.ring_segments.get(cam.slug) or self.ring_segments.get(media_slug, []))
        for seg in reversed(segs[-4:]):
            if seg.path.exists():
                cap = cv2.VideoCapture(str(seg.path))
                if cap.isOpened():
                    ok, frm = cap.read()
                    cap.release()
                    if ok and frm is not None:
                        frm = apply_frame_transform(
                            frm, eff_crop, eff_rot, apply_crop=not raw, tilt=eff_tilt, defish=apply_defish
                        )
                        ok_jpg, buf = cv2.imencode(".jpg", frm, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
                        if ok_jpg:
                            return buf.tobytes()

        if cam.enabled and src_cam.rtsp_url:
            cmd = [
                self.ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-rtsp_transport",
                "tcp",
                "-i",
                src_cam.rtsp_url,
                "-frames:v",
                "1",
                "-f",
                "image2pipe",
                "-vcodec",
                "mjpeg",
                "pipe:1",
            ]
            try:
                res = subprocess.run(cmd, capture_output=True, timeout=5)
                if res.returncode == 0 and res.stdout.startswith(b"\xff\xd8"):
                    img = cv2.imdecode(np.frombuffer(res.stdout, np.uint8), cv2.IMREAD_COLOR)
                    if img is not None:
                        img = apply_frame_transform(
                            img, eff_crop, eff_rot, apply_crop=not raw, tilt=eff_tilt, defish=apply_defish
                        )
                        ok_jpg, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
                        if ok_jpg:
                            return buf.tobytes()
                    return res.stdout
            except Exception:
                pass
        return None

    def _probe_segment_dims(self, seg_path: Path) -> tuple[int, int]:
        key = str(seg_path.parent)
        cached = self._seg_dims_cache.get(key)
        if cached:
            return cached
        cap = cv2.VideoCapture(str(seg_path))
        if cap.isOpened():
            try:
                ok, frm = cap.read()
                if ok and frm is not None and frm.shape[1] > 0 and frm.shape[0] > 0:
                    dims = (int(frm.shape[1]), int(frm.shape[0]))
                    self._seg_dims_cache[key] = dims
                    return dims
            finally:
                cap.release()
        return (WYZE_V3_REF_W, WYZE_V3_REF_H)

    def _encode_segments_mp4(
        self,
        segs: list[SegmentInfo],
        cam_cfg: CameraConfig | None,
        start_ms: int,
        end_ms: int,
        out_path: Path,
        *,
        include_audio: bool = False,
        audio_path: Path | None = None,
        use_embedded_audio: bool = False,
        fast_defish: bool = False,
        deflicker: bool | None = None,
    ) -> bool:
        if not segs:
            return False
        win_segs = [s for s in segs if s.end_ms >= start_ms - 4000 and s.start_ms <= end_ms + 4000]
        if win_segs:
            segs = win_segs
        out_path.parent.mkdir(parents=True, exist_ok=True)
        src_size = self._probe_segment_dims(segs[0].path) if (cam_cfg and cam_cfg.defish) else (WYZE_V3_REF_W, WYZE_V3_REF_H)
        vf = (
            build_ffmpeg_vf(
                cam_cfg.crop,
                cam_cfg.rotate,
                tilt=cam_cfg.tilt,
                defish=cam_cfg.defish,
                src_size=src_size,
                fast_defish=fast_defish,
            )
            if cam_cfg
            else None
        )
        first_start_ms = segs[0].start_ms
        ss_sec = max(0.0, (start_ms - first_start_ms) / 1000.0)
        dur_sec = max(0.5, (end_ms - start_ms) / 1000.0)
        enc_timeout = max(120, int(dur_sec * 2.5) + 45)
        mux_timeout = max(60, int(dur_sec) + 45)
        tag = uuid.uuid4().hex[:8]
        concat_path = out_path.parent / f".concat_{tag}.txt"
        tmp_vid = out_path.with_name(f".{out_path.stem}.{tag}.vid.mp4")
        tmp_mux = out_path.with_name(f".{out_path.stem}.{tag}.mux.mp4")
        tmp_emb_aud = out_path.with_name(f".{out_path.stem}.{tag}.emb.m4a")
        try:
            in_args = self._ffmpeg_segs_input_args(segs, concat_path, ss_sec, dur_sec)
            if not (len(segs) == 1 and segs[0].kind == "r" and ss_sec > 6.0):
                lines = []
                for s in segs:
                    posix_p = s.path.resolve().as_posix().replace("'", r"'\''")
                    lines.append(f"file '{posix_p}'")
                concat_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

            if include_audio and audio_path is None and use_embedded_audio:
                emb_cmd = [
                    self.ffmpeg,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    *in_args,
                    "-vn",
                    "-c:a",
                    "aac",
                    "-ar",
                    "48000",
                    "-ac",
                    "1",
                    "-b:a",
                    "96k",
                    str(tmp_emb_aud),
                ]
                try:
                    eres = subprocess.run(
                        emb_cmd,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=mux_timeout,
                    )
                    if eres.returncode == 0 and tmp_emb_aud.is_file() and tmp_emb_aud.stat().st_size > 128:
                        audio_path = tmp_emb_aud
                except Exception:
                    pass

            # Always strip Wyze pinhole camera mic audio (-an); only mux PowerConf audio when explicitly requested
            enc_quality = "fast" if fast_defish else "best"
            fg_sem = getattr(self, "_fg_encode_sem", None)
            enc_kw = {
                "capture_output": True,
                "text": True,
                "encoding": "utf-8",
                "errors": "replace",
                "timeout": enc_timeout,
                **_subprocess_priority_kwargs("above_normal"),
            }
            res: subprocess.CompletedProcess[str] | None = None
            for force_cpu in (False, True):
                enc_args, used_nvenc = build_h264_video_enc_args(self.ffmpeg, quality=enc_quality, force_cpu=force_cpu)
                cmd = [
                    self.ffmpeg,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    *in_args,
                    *(["-vf", vf] if vf else []),
                    *enc_args,
                    "-an",
                    "-movflags",
                    "+faststart",
                    str(tmp_vid),
                ]
                try:
                    if fg_sem is not None:
                        with fg_sem:
                            res = subprocess.run(cmd, **enc_kw)
                    else:
                        res = subprocess.run(cmd, **enc_kw)
                except subprocess.TimeoutExpired:
                    self.log.warning("FFmpeg clip encode timed out after %ss", enc_timeout)
                    self._set_cut_error("encode_timeout", f"Clip encode timed out after {enc_timeout}s", 504)
                    tmp_vid.unlink(missing_ok=True)
                    return False
                if res.returncode == 0 and tmp_vid.exists() and tmp_vid.stat().st_size > 0:
                    break
                if not used_nvenc:
                    break
                self.log.warning("NVENC clip encode failed, retrying on CPU: %s", res.stderr.strip()[:160])
                tmp_vid.unlink(missing_ok=True)
            if res is None or res.returncode != 0 or not tmp_vid.exists() or tmp_vid.stat().st_size == 0:
                self.log.warning("FFmpeg clip failed: %s", res.stderr.strip() if res else "unknown")
                self._set_cut_error("encode_failed", "FFmpeg clip encode failed", 500)
                tmp_vid.unlink(missing_ok=True)
                return False

            do_deflicker = (not fast_defish) if deflicker is None else bool(deflicker)
            if do_deflicker:
                df_res = deflicker_rolling_led_mp4(tmp_vid, self.ffmpeg, timeout_sec=enc_timeout)
                if df_res.get("filtered"):
                    b = df_res.get("before") or {}
                    self.log.info(
                        "LED deflicker applied to %s (k=%s, amp5=%.2f, p2p=%.2f)",
                        out_path.name,
                        df_res.get("kFrames"),
                        float(b.get("amp5Med", 0.0)),
                        float(b.get("ledP2p", 0.0)),
                    )
                elif df_res.get("error"):
                    self.log.warning("LED deflicker skipped (%s): %s", out_path.name, df_res["error"])

            if include_audio and audio_path is not None and audio_path.is_file():
                mux_cmd = [
                    self.ffmpeg,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-i",
                    str(tmp_vid),
                    "-i",
                    str(audio_path),
                    "-map",
                    "0:v:0",
                    "-map",
                    "1:a:0",
                    "-c:v",
                    "copy",
                    "-c:a",
                    "copy",
                    "-shortest",
                    "-movflags",
                    "+faststart",
                    str(tmp_mux),
                ]
                try:
                    mres = subprocess.run(mux_cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=mux_timeout)
                except subprocess.TimeoutExpired:
                    self.log.warning("FFmpeg audio mux timed out after %ss", mux_timeout)
                    self._set_cut_error("mux_timeout", f"Audio mux timed out after {mux_timeout}s", 504)
                    tmp_mux.unlink(missing_ok=True)
                    return False
                if mres.returncode != 0 or not tmp_mux.exists() or tmp_mux.stat().st_size == 0:
                    self.log.warning("FFmpeg audio mux failed: %s", mres.stderr.strip())
                    self._set_cut_error("mux_failed", "Audio mux failed", 500)
                    tmp_mux.unlink(missing_ok=True)
                    return False
                tmp_mux.replace(out_path)
                return True

            tmp_vid.replace(out_path)
            return True
        finally:
            concat_path.unlink(missing_ok=True)
            tmp_vid.unlink(missing_ok=True)
            tmp_mux.unlink(missing_ok=True)
            tmp_emb_aud.unlink(missing_ok=True)

    def tape_angles_for_window(self, session_id: str, start_ms: int, end_ms: int) -> list[str]:
        norm_end = max(int(start_ms) + 1000, int(end_ms))
        with self.lock:
            cams = [c for c in self.cameras if c.enabled]
        avail: list[str] = []
        for cam in cams:
            segs = self.find_segments(cam.name, session_id, int(start_ms), norm_end)
            if any(s.end_ms > int(start_ms) and s.start_ms < norm_end for s in segs):
                avail.append(cam.name)
        return avail

    def stop_stream(self, stream_id: str = "") -> int:
        killed = 0
        with self._stream_lock:
            keys = [stream_id] if (stream_id and stream_id in self._stream_procs) else ([] if stream_id else list(self._stream_procs.keys()))
            targets = [self._stream_procs.pop(k)[0] for k in keys]
        for proc in targets:
            killed += 1
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        return killed

    def stream_tape_fmp4(
        self,
        camera_name: str,
        session_id: str,
        start_ms: int,
        *,
        source_filter: str = "all",
        max_sec: int = 600,
        stream_id: str = "",
        include_audio: bool = True,
        raw_view: bool = False,
    ) -> tuple[int, int, Any] | None:
        """Open a low-latency (~330ms TTFF) fragmented MP4 FFmpeg stream across a contiguous tape run."""
        self._interactive_busy_until = max(self._interactive_busy_until, time.monotonic() + 5.0)
        cam_cfg = self._cam_for_raw_view(self._find_camera(camera_name), raw_view)
        canon = cam_cfg.name if cam_cfg else (camera_name or "Rack Cam")
        segs = self._list_camera_segments(canon, session_id, source_filter=source_filter)
        if not segs:
            self._set_cut_error("no_segments", "No matching video segments found", 404)
            return None

        req_ms = int(start_ms)
        start_idx = -1
        for i, s in enumerate(segs):
            if s.end_ms > req_ms - 500:
                if s.start_ms <= req_ms + 10_000:
                    start_idx = i
                break
        if start_idx < 0:
            return None

        first_has_aud = self._segment_has_audio(segs[start_idx].path)
        dir_has_aud: dict[Path, bool] = {segs[start_idx].path.parent: first_has_aud}
        run_segs: list[SegmentInfo] = [segs[start_idx]]
        max_end_ms = max(req_ms, int(run_segs[0].start_ms)) + max(15, min(1800, int(max_sec))) * 1000
        for s in segs[start_idx + 1 :]:
            if s.start_ms - run_segs[-1].end_ms > 12_000:
                break
            pdir = s.path.parent
            s_has_aud = dir_has_aud.get(pdir)
            if s_has_aud is None:
                s_has_aud = self._segment_has_audio(s.path)
                dir_has_aud[pdir] = s_has_aud
            if s_has_aud != first_has_aud:
                break
            if s.start_ms >= max_end_ms or len(run_segs) >= 300:
                break
            run_segs.append(s)

        actual_start_ms = max(req_ms, int(run_segs[0].start_ms))
        run_end_ms = int(run_segs[-1].end_ms)
        ss_sec = max(0.0, (actual_start_ms - int(run_segs[0].start_ms)) / 1000.0)
        tag = uuid.uuid4().hex[:10]
        use_emb_aud = bool(include_audio and first_has_aud)
        use_ext_aud = False
        ext_aud_path: Path | None = None
        if include_audio and not first_has_aud:
            cand_aud = self.previews_root / f".stream_aud_{tag}.m4a"
            try:
                if (
                    self.room_audio.extract_window_m4a(int(run_segs[0].start_ms), run_end_ms, cand_aud)
                    and cand_aud.is_file()
                    and cand_aud.stat().st_size > 128
                ):
                    ext_aud_path = cand_aud
                    use_ext_aud = True
                else:
                    cand_aud.unlink(missing_ok=True)
            except Exception:
                cand_aud.unlink(missing_ok=True)

        src_size = self._probe_segment_dims(run_segs[0].path) if (cam_cfg and cam_cfg.defish) else (WYZE_V3_REF_W, WYZE_V3_REF_H)
        vf = (
            build_ffmpeg_vf(
                cam_cfg.crop,
                cam_cfg.rotate,
                tilt=cam_cfg.tilt,
                defish=cam_cfg.defish,
                src_size=src_size,
                fast_defish=True,
            )
            if cam_cfg
            else None
        )

        s_key = stream_id.strip() or f"anon_{tag}"
        concat_path = self.previews_root / f".stream_{tag}.txt"
        concat_lines = [
            "file '{}'".format(s.path.resolve().as_posix().replace("'", r"'\''"))
            for s in run_segs
        ]
        concat_path.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")

        if use_emb_aud:
            audio_args = ["-map", "0:v:0", "-map", "0:a:0?", "-c:a", "aac", "-ar", "48000", "-ac", "1", "-b:a", "96k"]
        elif use_ext_aud:
            audio_args = ["-map", "0:v:0", "-map", "1:a:0", "-c:a", "aac", "-ar", "48000", "-ac", "1", "-b:a", "96k", "-shortest"]
        else:
            audio_args = ["-map", "0:v:0", "-an"]

        live_enc_args, _live_nvenc = build_h264_video_enc_args(self.ffmpeg, quality="live")
        cmd = [
            self.ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_path),
            *(["-i", str(ext_aud_path)] if use_ext_aud and ext_aud_path else []),
            *(["-ss", f"{ss_sec:.3f}"] if ss_sec >= 0.08 else []),
            *(["-vf", vf] if vf else []),
            *live_enc_args,
            *audio_args,
            "-f",
            "mp4",
            "-frag_duration",
            "500000",
            "-movflags",
            "frag_keyframe+empty_moov+default_base_moof",
            "pipe:1",
        ]

        to_kill: list[subprocess.Popen[bytes]] = []
        with self._stream_lock:
            old = self._stream_procs.pop(s_key, None)
            if old is not None:
                to_kill.append(old[0])
            while len(self._stream_procs) >= MAX_STREAM_CONCURRENT:
                oldest_k = min(self._stream_procs.items(), key=lambda kv: kv[1][1])[0]
                to_kill.append(self._stream_procs.pop(oldest_k)[0])
        for old_p in to_kill:
            try:
                old_p.terminate()
            except Exception:
                pass

        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                **_subprocess_priority_kwargs("above_normal"),
            )
            _assign_child_to_job(proc)
        except Exception:
            concat_path.unlink(missing_ok=True)
            if ext_aud_path is not None:
                ext_aud_path.unlink(missing_ok=True)
            return None

        with self._stream_lock:
            self._stream_procs[s_key] = (proc, time.monotonic())

        def _gen():
            try:
                assert proc.stdout is not None
                while True:
                    chunk = proc.stdout.read(32_768)
                    if not chunk:
                        break
                    yield chunk
            finally:
                with self._stream_lock:
                    cur = self._stream_procs.get(s_key)
                    if cur is not None and cur[0] is proc:
                        self._stream_procs.pop(s_key, None)
                try:
                    if proc.stdout:
                        proc.stdout.close()
                except Exception:
                    pass
                try:
                    if proc.poll() is None:
                        proc.terminate()
                        proc.wait(timeout=1.5)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                concat_path.unlink(missing_ok=True)
                if ext_aud_path is not None:
                    ext_aud_path.unlink(missing_ok=True)

        setattr(_gen, "has_audio", use_emb_aud or use_ext_aud)
        return actual_start_ms, run_end_ms, _gen

    def cut_preview(
        self,
        session_id: str,
        start_ms: int,
        end_ms: int,
        camera_name: str,
        source_filter: str = "all",
    ) -> dict[str, Any] | None:
        cam_cfg = self._find_camera_exact(camera_name)
        if not cam_cfg:
            return None
        s_ms = int(start_ms)
        e_ms = min(s_ms + 180_000, max(s_ms + 1000, int(end_ms)))
        segs = self.find_segments(cam_cfg.name, session_id, s_ms, e_ms, source_filter=source_filter)
        if not any(s.end_ms > s_ms and s.start_ms < e_ms for s in segs):
            return None

        ck = self._crop_cache_key(cam_cfg)
        sid_slug = safe_slug(session_id or "ring", "ring")[:32]
        fname = f"{sid_slug}_{cam_cfg.slug}_{s_ms}_{e_ms}_{ck}.mp4"
        out_path = self.previews_root / fname

        with self._preview_locks_guard:
            p_lock = self._preview_locks.get(fname)
            if p_lock is None:
                p_lock = threading.Lock()
                self._preview_locks[fname] = p_lock

        with p_lock:
            if out_path.is_file() and out_path.stat().st_size > 1000:
                try:
                    os.utime(out_path, None)
                except OSError:
                    pass
                cached = True
            else:
                ok = self._encode_segments_mp4(segs, cam_cfg, s_ms, e_ms, out_path, fast_defish=True)
                if not ok:
                    return None
                cached = False

        actual_dur = self._probe_duration_sec(out_path) or max(1, int(round((e_ms - s_ms) / 1000.0)))
        return {
            "ok": True,
            "ephemeral": True,
            "cached": cached,
            "lanUrl": f"/previews/{fname}",
            "fileName": fname,
            "camera": cam_cfg.name,
            "durationSec": max(1, actual_dur),
            "startMs": s_ms,
            "endMs": e_ms,
            "bytes": out_path.stat().st_size,
        }

    def cut_clip(
        self,
        session_id: str,
        ex_name: str,
        start_ms: int,
        end_ms: int,
        camera_override: str | None = None,
        *,
        include_audio: bool = True,
        source_filter: str = "all",
        raw_view: bool = False,
        allow_wide_fallback: bool = False,
        extra_meta: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        t_cut_start = time.monotonic()
        self._cut_err_tls.last = None
        if end_ms <= start_ms:
            end_ms = start_ms + 5000

        samples = self.session_samples(session_id, source_filter=source_filter)
        fallback_cam = next(
            (c.name for c in self.cameras if c.enabled and c.name == "Rack Cam"),
            next((c.name for c in self.cameras if c.enabled), "Rack Cam"),
        )
        chosen_cam = select_camera_for_window(
            samples,
            start_ms,
            end_ms,
            preferred_camera=camera_override,
            fallback_camera=fallback_cam,
        )
        call_now_ms = int(time.time() * 1000)
        cam_cfg_probe = self._find_camera(chosen_cam)
        media_slug_probe = (
            self._source_slug_for(cam_cfg_probe)
            if cam_cfg_probe
            else safe_slug(chosen_cam.lower(), "rack_cam")
        )
        with self.lock:
            proc = self._procs.get(media_slug_probe)
            is_capturing = bool(proc is not None and proc.poll() is None)

        segs = self.find_segments(chosen_cam, session_id, start_ms, end_ms, source_filter=source_filter)
        if is_capturing and int(end_ms) >= call_now_ms - 5000:
            wait_target_ms = min(int(end_ms), call_now_ms)
            deadline = time.monotonic() + 4.2
            while time.monotonic() < deadline:
                segs = self.find_segments(chosen_cam, session_id, start_ms, end_ms, source_filter=source_filter)
                ready = False
                if segs:
                    last_seg = segs[-1]
                    if last_seg.start_ms >= wait_target_ms:
                        ready = True
                    elif last_seg.end_ms >= wait_target_ms:
                        try:
                            ready = (time.time() - last_seg.path.stat().st_mtime) >= 0.6
                        except OSError:
                            ready = False
                if ready:
                    break
                if self._stop_event.wait(0.35):
                    break

        if not segs and not camera_override:
            for alt in self.cameras:
                if alt.name != chosen_cam:
                    alt_segs = self.find_segments(alt.name, session_id, start_ms, end_ms, source_filter=source_filter)
                    if alt_segs:
                        chosen_cam = alt.name
                        segs = alt_segs
                        break
        if not segs:
            self._set_cut_error("no_segments", "No matching video segments found", 404)
            return None

        auto_wide_fallback = False

        cam_cfg = self._cam_for_raw_view(self._find_camera(chosen_cam), raw_view)
        dur_sec = max(0.5, (end_ms - start_ms) / 1000.0)

        day_str = datetime.fromtimestamp(start_ms / 1000.0).strftime("%Y-%m-%d")
        time_str = datetime.fromtimestamp(start_ms / 1000.0).strftime("%H%M%S")
        day_dir = self.clips_root / day_str
        day_dir.mkdir(parents=True, exist_ok=True)
        out_name = f"{safe_slug(ex_name or 'lift')}_{time_str}_{uuid.uuid4().hex[:6]}.mp4"
        out_path = day_dir / out_name

        tmp_aud: Path | None = None
        has_aud = False
        use_emb_aud = False
        with self._fg_cuts_cond:
            self._active_fg_cuts += 1
        try:
            if include_audio:
                if self._segment_has_audio(segs[0].path):
                    use_emb_aud = True
                    has_aud = True
                else:
                    tmp_aud = day_dir / f".aud_{out_path.stem}_{uuid.uuid4().hex[:6]}.m4a"
                    has_aud = self.room_audio.extract_window_m4a(int(start_ms), int(end_ms), tmp_aud)
                    if not has_aud:
                        tmp_aud.unlink(missing_ok=True)
                        tmp_aud = None
            # Short clips (<=45s) run inline LED deflicker so Yellow->Blue is already final;
            # longer clips (>45s) return immediately after NVENC encode and deflicker in the background.
            inline_deflicker = dur_sec <= 45.0
            if not self._encode_segments_mp4(
                segs,
                cam_cfg,
                int(start_ms),
                int(end_ms),
                out_path,
                include_audio=has_aud,
                audio_path=tmp_aud,
                use_embedded_audio=use_emb_aud,
                fast_defish=False,
                deflicker=inline_deflicker,
            ):
                return None
        finally:
            with self._fg_cuts_cond:
                self._active_fg_cuts = max(0, self._active_fg_cuts - 1)
                self._fg_cuts_cond.notify_all()
            if tmp_aud is not None:
                tmp_aud.unlink(missing_ok=True)

        t_enc_done = time.monotonic()
        bytes_len = out_path.stat().st_size
        thumb = extract_video_thumb(out_path)
        actual_dur = self._probe_duration_sec(out_path) or int(round(dur_sec))
        drive_info: dict[str, str] = {}
        self.log.info(
            "Clip ready (Best) %s (%.1fs of video) in %.1fs (%s); %s",
            out_name,
            dur_sec,
            t_enc_done - t_cut_start,
            "segment wait + encode + inline deflicker + thumb"
            if inline_deflicker
            else "segment wait + encode + thumb",
            "Drive mirror continues in background"
            if inline_deflicker
            else "bg deflicker + Drive mirror continue in background",
        )
        threading.Thread(
            target=self._postprocess_clip_bg,
            args=(out_path, day_str),
            kwargs={"skip_deflicker": inline_deflicker},
            name="armory-clip-post",
            daemon=True,
        ).start()
        rel_url = f"/clips/{day_str}/{out_name}"
        meta: dict[str, Any] = {}
        if isinstance(extra_meta, dict):
            _core_keys = {
                "ok", "lanUrl", "fileName", "camera", "thumb", "durationSec",
                "startMs", "endMs", "bytes", "hasAudio", "audioSource",
                "exName", "createdAtMs", "autoWideFallback", "driveFileId", "driveUrl",
            }
            for ek, ev in extra_meta.items():
                if ek not in _core_keys and ev is not None:
                    meta[ek] = ev
        meta.update({
            "ok": True,
            "lanUrl": rel_url,
            "fileName": out_name,
            "camera": chosen_cam,
            "thumb": thumb,
            "durationSec": max(1, actual_dur),
            "startMs": int(start_ms),
            "endMs": int(end_ms),
            "bytes": bytes_len,
            "hasAudio": bool(has_aud),
            "audioSource": "powerconf" if has_aud else "none",
            "exName": ex_name,
            "createdAtMs": int(time.time() * 1000),
            **({"autoWideFallback": True} if auto_wide_fallback else {}),
            **({"driveFileId": drive_info["driveFileId"]} if drive_info.get("driveFileId") else {}),
            **({"driveUrl": drive_info["driveUrl"]} if drive_info.get("driveUrl") else {}),
        })
        with self._clips_index_lock:
            with self.clips_index_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({k: v for k, v in meta.items() if k != "thumb"}) + "\n")
            self._clips_cache_sig = None
            self._cal_cache_sig = None
            self._timeline_cache.clear()
        return meta

    def _postprocess_clip_bg(self, out_path: Path, day_str: str, *, skip_deflicker: bool = False) -> None:
        """Serialize low-priority LED deflicker (yielding to live cuts), then mirror to Google Drive."""
        t0 = time.monotonic()
        df_skipped = False
        if not skip_deflicker:
            try:
                with self._deflicker_sem:
                    deadline = time.monotonic() + 90.0
                    with self._fg_cuts_cond:
                        while self._active_fg_cuts > 0:
                            rem = deadline - time.monotonic()
                            if rem <= 0:
                                break
                            self._fg_cuts_cond.wait(timeout=rem)
                    df_res = deflicker_rolling_led_mp4(
                        out_path,
                        self.ffmpeg,
                        timeout_sec=300,
                        low_priority=True,
                        max_threads=2,
                    )
                if df_res.get("skipped") == "modified_during_deflicker":
                    df_skipped = True
                    self.log.info("LED deflicker skipped (%s): modified or deleted while filtering", out_path.name)
                elif df_res.get("filtered"):
                    self.log.info("LED deflicker applied (background) to %s in %.1fs", out_path.name, time.monotonic() - t0)
                elif df_res.get("error"):
                    self.log.warning("LED deflicker skipped (%s): %s", out_path.name, df_res["error"])
            except Exception as exc:
                self.log.warning("Background deflicker failed for %s: %s", out_path.name, exc)
        if not df_skipped and out_path.is_file():
            try:
                self.mirror_clip_to_drive(out_path, day_str)
            except Exception as exc:
                self.log.warning("Background Drive mirror failed for %s: %s", out_path.name, exc)
            self._compute_clip_analytics_bg(out_path, day_str)

    def _compute_clip_analytics_bg(
        self,
        out_path: Path,
        day_str: str,
        *,
        idx_row_override: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """Compute `<clip>.analytics.json` sidecar post-Blue, mirror to Drive, and refresh cache."""
        if not out_path.is_file():
            return None
        try:
            # Yield to any active live Yellow cut so background analytics never delays live clips.
            deadline = time.monotonic() + 60.0
            with self._fg_cuts_cond:
                while self._active_fg_cuts > 0:
                    rem = deadline - time.monotonic()
                    if rem <= 0:
                        break
                    self._fg_cuts_cond.wait(timeout=rem)
            if not out_path.is_file():
                return None
            idx_row = idx_row_override if idx_row_override is not None else (self._find_clip_index_row(out_path.name) or {})
            ex_id = str(idx_row.get("exId") or "")
            ex_name = str(idx_row.get("exName") or "")
            camera = str(idx_row.get("camera") or "")
            ex_type = str(idx_row.get("exType") or "")
            raw_lr = idx_row.get("loggedReps")
            logged_reps: float | None = None
            if raw_lr is not None and raw_lr != "":
                try:
                    lv = float(raw_lr)
                    if math.isfinite(lv) and lv > 0:
                        logged_reps = lv
                except (TypeError, ValueError):
                    pass
            cal_prof = self.get_pose_profile(ex_id=ex_id, ex_name=ex_name, camera=camera)
            doc = ca.analyze_clip_file(
                out_path,
                ex_id=ex_id,
                ex_name=ex_name,
                camera=camera,
                ex_type=ex_type,
                logged_reps=logged_reps,
                cal_profile=cal_prof,
            )
            if not doc or not out_path.is_file():
                return None
            with self.lock:
                backup_dir = self.drive_backup_dir.strip() or None
            ca.save_clip_analytics(out_path, doc, drive_backup_dir=backup_dir)
            with self._rep_window_lock:
                self._rep_window_cache.clear()
            rel_url = f"/clips/{day_str}/{out_path.name}"
            if idx_row:
                updated = {
                    **idx_row,
                    "analyticsAtMs": int(doc.get("analyzedAtMs") or int(time.time() * 1000)),
                    "detectedReps": doc.get("detectedReps"),
                    **({"avgUpSec": doc["avgUpSec"]} if doc.get("avgUpSec") is not None else {}),
                    **({"slowdownPct": doc["slowdownPct"]} if doc.get("slowdownPct") is not None else {}),
                }
                self._update_clip_index_row(out_path.name, rel_url, updated)
            self.log.info(
                "Clip analytics ready %s: method=%s reps=%s avgUp=%s slowdown=%s%%",
                out_path.name,
                doc.get("method"),
                doc.get("detectedReps"),
                doc.get("avgUpSec"),
                doc.get("slowdownPct"),
            )
            return doc
        except Exception as exc:
            self.log.warning("Background clip analytics failed for %s: %s", out_path.name, exc)
            return None

    def _schedule_clip_analytics_bg(self, out_path: Path, day_str: str) -> None:
        threading.Thread(
            target=self._compute_clip_analytics_bg,
            args=(out_path, day_str),
            name="armory-clip-analytics",
            daemon=True,
        ).start()

    def cut_clips_multi(
        self,
        session_id: str,
        ex_name: str,
        start_ms: int,
        end_ms: int,
        cameras: Sequence[str],
        *,
        include_audio: bool = True,
        source_filter: str = "all",
        raw_view: bool = False,
        extra_meta: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        clean: list[str] = []
        seen: set[str] = set()
        for raw_cam in cameras:
            name = str(raw_cam or "").strip()
            if name and name.lower() not in seen:
                seen.add(name.lower())
                clean.append(name)
        if len(clean) <= 1:
            single_kw: dict[str, Any] = {
                "session_id": session_id,
                "ex_name": ex_name,
                "start_ms": start_ms,
                "end_ms": end_ms,
                "camera_override": (clean[0] if clean else None),
                "include_audio": include_audio,
                "source_filter": source_filter,
                "raw_view": raw_view,
            }
            if extra_meta is not None:
                single_kw["extra_meta"] = extra_meta
            single = self.cut_clip(**single_kw)
            return [single] if single else []

        with ThreadPoolExecutor(max_workers=min(4, len(clean))) as pool:
            def _worker(c_nm: str) -> tuple[dict[str, Any] | None, tuple[str, str, int] | None]:
                self._cut_err_tls.last = None
                cut_kw: dict[str, Any] = {
                    "include_audio": include_audio,
                    "source_filter": source_filter,
                    "raw_view": raw_view,
                    "allow_wide_fallback": False,
                }
                if extra_meta is not None:
                    cut_kw["extra_meta"] = extra_meta
                clip = self.cut_clip(
                    session_id,
                    ex_name,
                    start_ms,
                    end_ms,
                    c_nm,
                    **cut_kw,
                )
                return clip, self._get_cut_error()

            futs = [pool.submit(_worker, cam_name) for cam_name in clean]
            out: list[dict[str, Any]] = []
            first_err: tuple[str, str, int] | None = None
            for fut in futs:
                try:
                    clip, w_err = fut.result()
                    if clip:
                        out.append(clip)
                    elif first_err is None and w_err is not None:
                        first_err = w_err
                except Exception as exc:
                    self.log.warning("Multi-cam clip failed: %s", exc)
                    if first_err is None:
                        first_err = ("encode_failed", f"Multi-cam clip failed: {exc}", 500)
            if not out and first_err is not None:
                self._set_cut_error(*first_err)
            return out

    def cut_clips_multi_dedup(
        self,
        dedup_key: str,
        session_id: str,
        ex_name: str,
        start_ms: int,
        end_ms: int,
        cameras: Sequence[str],
        *,
        include_audio: bool = True,
        source_filter: str = "all",
        raw_view: bool = False,
        extra_meta: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Run `cut_clips_multi` idempotently so retries or concurrent duplicates reuse the same clip."""
        key = dedup_key.strip()
        if not key:
            mkw: dict[str, Any] = {
                "session_id": session_id,
                "ex_name": ex_name,
                "start_ms": start_ms,
                "end_ms": end_ms,
                "cameras": cameras,
                "include_audio": include_audio,
                "source_filter": source_filter,
                "raw_view": raw_view,
            }
            if extra_meta is not None:
                mkw["extra_meta"] = extra_meta
            return self.cut_clips_multi(**mkw)
        wait_ev: threading.Event | None = None
        wait_holder: dict[str, Any] | None = None
        with self._clip_dedup_lock:
            now_mono = time.monotonic()
            expired = [k for k, (ts, _) in self._clip_recent.items() if now_mono - ts > 180.0]
            for k in expired:
                self._clip_recent.pop(k, None)
            recent = self._clip_recent.get(key)
            if recent is not None:
                return [dict(c) for c in recent[1]]
            inflight = self._clip_inflight.get(key)
            if inflight is not None:
                wait_ev, wait_holder = inflight
            else:
                ev = threading.Event()
                holder: dict[str, Any] = {"clips": []}
                self._clip_inflight[key] = (ev, holder)
                wait_ev = None
                wait_holder = holder

        if wait_ev is not None:
            wait_ev.wait(timeout=150.0)
            wait_clips = [dict(c) for c in (wait_holder.get("clips") or [])]
            if not wait_clips and wait_holder.get("error"):
                self._set_cut_error(*wait_holder["error"])
            return wait_clips

        clips: list[dict[str, Any]] = []
        try:
            self._cut_err_tls.last = None
            dkw_multi: dict[str, Any] = {
                "session_id": session_id,
                "ex_name": ex_name,
                "start_ms": start_ms,
                "end_ms": end_ms,
                "cameras": cameras,
                "include_audio": include_audio,
                "source_filter": source_filter,
                "raw_view": raw_view,
            }
            if extra_meta is not None:
                dkw_multi["extra_meta"] = extra_meta
            clips = self.cut_clips_multi(**dkw_multi)
            if clips:
                with self._clip_dedup_lock:
                    self._clip_recent[key] = (time.monotonic(), [dict(c) for c in clips])
            elif wait_holder is not None:
                wait_holder["error"] = self._get_cut_error()
            if wait_holder is not None:
                wait_holder["clips"] = clips
            return clips
        finally:
            with self._clip_dedup_lock:
                pair = self._clip_inflight.pop(key, None)
            if pair is not None:
                pair[0].set()

    def _load_cached_pose_profiles(self) -> dict[str, Any]:
        p = self.root / "calibration" / "pose_profiles.json"
        with self._pose_cal_lock:
            if not p.is_file():
                self._pose_cal_cache = {"version": 1, "goldenClips": 0, "profiles": {}}
                self._pose_cal_mtime = -1.0
                return self._pose_cal_cache
            try:
                mt = float(p.stat().st_mtime)
            except OSError:
                mt = -1.0
            if self._pose_cal_cache is not None and mt == self._pose_cal_mtime:
                return self._pose_cal_cache
            doc = pc.load_pose_profiles(self.root)
            self._pose_cal_cache = doc
            self._pose_cal_mtime = mt
            return doc

    def get_pose_profile(
        self,
        *,
        ex_id: str = "",
        ex_name: str = "",
        camera: str = "",
    ) -> dict[str, Any] | None:
        doc = self._load_cached_pose_profiles()
        return pc.lookup_pose_profile(doc, ex_id=ex_id, ex_name=ex_name, camera=camera)

    def get_pose_profiles_summary(self) -> dict[str, Any]:
        doc = self._load_cached_pose_profiles()
        profs = doc.get("profiles") if isinstance(doc.get("profiles"), dict) else {}
        active_ex: set[str] = set()
        for k, v in profs.items():
            if isinstance(v, dict) and v.get("active"):
                active_ex.add(str(k).split("|", 1)[0])
        return {
            "ok": True,
            "poseModel": str(doc.get("poseModel") or resolve_pose_model_path().name),
            "goldenClips": int(doc.get("goldenClips") or 0),
            "calibratedExercises": len(active_ex),
            "updatedAt": str(doc.get("updatedAt") or ""),
            "profiles": profs,
        }

    def _schedule_pose_calibration_rebuild(self, delay_sec: float = 10.0) -> None:
        """Debounced low-priority background rebuild of Golden Clip pose profiles."""
        with self._pose_cal_lock:
            if self._pose_cal_timer is not None:
                try:
                    self._pose_cal_timer.cancel()
                except Exception:
                    pass

            def _run() -> None:
                try:
                    doc = pc.build_pose_profiles(self.root, save=True)
                    with self._pose_cal_lock:
                        self._pose_cal_cache = doc
                        p = self.root / "calibration" / "pose_profiles.json"
                        self._pose_cal_mtime = float(p.stat().st_mtime) if p.is_file() else -1.0
                except Exception as exc:
                    self.log.debug("pose calibration rebuild failed: %s", exc)

            t = threading.Timer(max(0.5, float(delay_sec)), _run)
            t.daemon = True
            self._pose_cal_timer = t
            t.start()

    def _lookup_wallboard_logged_reps(
        self,
        set_id: str | None = None,
        ex_name: str | None = None,
    ) -> float | None:
        """Fallback lookup of logged reps from live wallboard state when client omits `loggedReps`."""
        try:
            raw = self.wallboard.current_state_json()
            state = json.loads(raw) if raw else {}
        except Exception:
            return None
        lift = state.get("lift") if isinstance(state, dict) else None
        if not isinstance(lift, dict):
            return None

        clean_sid = (set_id or "").strip()
        if clean_sid:
            for ex in lift.get("allExercises") or []:
                if not isinstance(ex, dict) or ex.get("exType") == "time":
                    continue
                for st in ex.get("sets") or []:
                    if isinstance(st, dict) and str(st.get("id") or "").strip() == clean_sid:
                        r_val = st.get("r")
                        if isinstance(r_val, (int, float)) and 2.0 <= float(r_val) <= 100.0:
                            return float(r_val)

        ex_low = (ex_name or "").strip().lower()
        if ex_low:
            stage = lift.get("stage") if isinstance(lift.get("stage"), dict) else {}
            for station in stage.get("stations") or []:
                if not isinstance(station, dict) or station.get("exType") == "time":
                    continue
                if str(station.get("exName") or "").strip().lower() != ex_low:
                    continue
                done_reps: list[float] = []
                for st in station.get("sets") or []:
                    if not isinstance(st, dict) or st.get("state") != "done":
                        continue
                    rv = str(st.get("repsVal") or "")
                    m = re.search(r"(\d+(?:\.\d+)?)", rv)
                    if m:
                        val = float(m.group(1))
                        if 2.0 <= val <= 100.0:
                            done_reps.append(val)
                if done_reps:
                    return done_reps[-1]
        return None

    @staticmethod
    def _populate_det_meta(meta_out: dict[str, Any] | None, blk: dict[str, Any] | None, fallback_method: str) -> None:
        if meta_out is None:
            return
        meta_out.clear()
        if not isinstance(blk, dict):
            meta_out["detectorMethod"] = fallback_method
            return
        meta_out["detectorMethod"] = str(blk.get("detectorMethod") or fallback_method)
        meta_out["priorReps"] = blk.get("repCount")
        meta_out["blindReps"] = (
            blk.get("blindRepCount") if blk.get("blindRepCount") is not None else blk.get("repCount")
        )
        meta_out["repConfidence"] = blk.get("repConfidence")
        meta_out["blindConfidence"] = (
            blk.get("blindConfidence") if blk.get("blindConfidence") is not None else blk.get("repConfidence")
        )
        if blk.get("unilateralSplit") is not None:
            meta_out["unilateralSplit"] = blk.get("unilateralSplit")

    def _detect_window_for_method(
        self,
        method: str,
        *,
        session_id: str,
        cam_cfg: CameraConfig | None,
        win_s: int,
        win_e: int,
        set_at_ms: int,
        hold_sec: int | None = None,
        equip: str | None = None,
        ex_name: str | None = None,
        ex_id: str | None = None,
        logged_reps: float | None = None,
        shared_scan_path: Path | None = None,
        meta_out: dict[str, Any] | None = None,
        full_pose_checked: bool = False,
    ) -> tuple[int, int] | None:
        m = (method or "").strip().lower()
        if not m or m == "none":
            return None
        if m == "timer_window":
            dur_s = max(15, min(180, int(hold_sec or 45)))
            self._populate_det_meta(meta_out, {"detectorMethod": "timer_window"}, "timer_window")
            return (max(0, set_at_ms - (dur_s + 10) * 1000), set_at_ms + 2000)
        if cam_cfg is None:
            return None
        eff_hold_sec = (
            float(hold_sec)
            if (
                hold_sec is not None
                and float(hold_sec) >= 10.0
                and any(w in f"{ex_id or ''} {ex_name or ''}".lower() for w in ("isometric", "hold", "plank", "hang"))
            )
            else None
        )
        if m == "motion":
            samples = self.session_samples(session_id)
            lo_ms = max(0, win_s - 15_000)
            hi_ms = int(set_at_ms) + 3000
            sub_samples: list[dict[str, Any]] = []
            for sm in samples:
                if sm.get("camera") != cam_cfg.name:
                    continue
                sm_s = int(sm.get("startMs") or 0)
                sm_e = int(sm.get("endMs") or 0)
                if sm_e < lo_ms or sm_s > hi_ms:
                    continue
                if sm_e > hi_ms:
                    sm = {**sm, "endMs": hi_ms}
                sub_samples.append(sm)
            if not sub_samples:
                return None

            def _pick_motion_burst(thresh: float) -> dict[str, Any] | None:
                bursts = cluster_motion_bursts(
                    sub_samples,
                    threshold=thresh,
                    camera=cam_cfg.name,
                    resolve_overlap=False,
                )
                valid = [
                    b for b in bursts
                    if float(b.get("durationSec") or 0.0) >= 6.0
                    and int(b.get("endMs") or 0) >= win_s
                    and int(b.get("startMs") or 0) <= hi_ms
                ]
                return valid[-1] if valid else None

            last_b = _pick_motion_burst(cam_cfg.motion_threshold)
            if last_b is None:
                return None
            if float(last_b.get("durationSec") or 0.0) > 75.0:
                energies = sorted(float(sm.get("energy") or 0.0) for sm in sub_samples)
                for pct in (0.55, 0.65, 0.75):
                    idx = min(len(energies) - 1, int(len(energies) * pct))
                    cand_thr = max(float(cam_cfg.motion_threshold), energies[idx])
                    tight_b = _pick_motion_burst(cand_thr)
                    if tight_b is not None and 15.0 <= float(tight_b.get("durationSec") or 0.0) <= 75.0:
                        last_b = tight_b
                        break
            s_ms = max(win_s, int(last_b["startMs"]) - 2000)
            e_ms = min(hi_ms, int(last_b["endMs"]) + 2000)
            if e_ms - s_ms < 6000:
                return None
            # Reject bogus non-lift room motion (walking, sitting idle, typing at OptiPlex) and tighten real lifts via YOLO-Pose.
            # Skip redundant full-window YOLO if pose_v2/pose_db already checked the same span unless burst is <=70% of window.
            need_tight_rescan = bool(
                full_pose_checked
                and (e_ms - s_ms) <= 0.70 * max(1, win_e - win_s)
            )
            probe_scan = None if need_tight_rescan else shared_scan_path
            own_motion_scan = False
            if probe_scan is None:
                clean_sid = safe_slug(session_id or "ring", "ring")
                cand_p = self.previews_root / f".auto_mot_{clean_sid[:14]}_{uuid.uuid4().hex[:8]}.mp4"
                if self._encode_smart_scan_clip(cam_cfg, session_id, s_ms, e_ms, cand_p, scan_fps=5.0):
                    probe_scan = cand_p
                    own_motion_scan = True
            try:
                if probe_scan is not None and probe_scan.is_file() and probe_scan.stat().st_size > 1000:
                    if full_pose_checked and not own_motion_scan:
                        return None
                    meta_ok = False
                    try:
                        import cv2
                        cap_chk = cv2.VideoCapture(str(probe_scan))
                        meta_ok = bool(cap_chk.isOpened() and (cap_chk.get(cv2.CAP_PROP_FRAME_COUNT) or 0) >= 8)
                        cap_chk.release()
                    except Exception:
                        meta_ok = False
                    if meta_ok:
                        is_situp = (
                            "leg machine" in cam_cfg.name.lower()
                            or any(w in (ex_name or "").lower() for w in ("sit up", "sit-up", "situp", "crunch"))
                        )
                        is_unilat = any(
                            k in f"{ex_id or ''} {ex_name or ''}".lower()
                            for k in ("bulgarian", "split-squat", "split squat", "single-arm", "single-leg", "one-arm", "lunge")
                        )
                        cal_prof = self.get_pose_profile(
                            ex_id=ex_id or "",
                            ex_name=ex_name or "",
                            camera=cam_cfg.name,
                        )
                        blk = (
                            detect_situp_pose_bounds(
                                probe_scan,
                                expected_reps=logged_reps,
                                cal_profile=cal_prof,
                            )
                            if is_situp
                            else None
                        )
                        if not blk:
                            blk = detect_lift_bounds_in_video(
                                probe_scan,
                                sample_hz=2.5,
                                expected_reps=logged_reps,
                                is_unilateral=is_unilat,
                                cal_profile=cal_prof,
                                logged_hold_sec=eff_hold_sec,
                            )
                        if not blk:
                            return None
                        base_ms = s_ms if own_motion_scan else win_s
                        t_s = base_ms + int(round(float(blk["startSec"]) * 1000.0))
                        t_e = base_ms + int(round(float(blk["endSec"]) * 1000.0))
                        if t_e - t_s >= 6000:
                            self._populate_det_meta(meta_out, blk, "motion:pose")
                            return (max(win_s, t_s), min(hi_ms, t_e))
                        return None
            finally:
                if own_motion_scan and probe_scan is not None:
                    probe_scan.unlink(missing_ok=True)
            self._populate_det_meta(meta_out, {"detectorMethod": "motion"}, "motion")
            return (s_ms, e_ms)

        clean_sid = safe_slug(session_id or "ring", "ring")
        scan_fps = 5.0 if m in ("pose_v2", "pose_db") else 24.0
        own_scan = shared_scan_path is None
        scan_tmp = shared_scan_path or (self.previews_root / f".auto_recent_{clean_sid[:14]}_{uuid.uuid4().hex[:8]}.mp4")
        try:
            if own_scan and not self._encode_smart_scan_clip(cam_cfg, session_id, win_s, win_e, scan_tmp, scan_fps=scan_fps):
                return None
            if not scan_tmp.is_file():
                return None
            is_unilat = any(
                k in f"{ex_id or ''} {ex_name or ''}".lower()
                for k in ("bulgarian", "split-squat", "split squat", "single-arm", "single-leg", "one-arm", "lunge")
            )
            cal_prof = self.get_pose_profile(
                ex_id=ex_id or "",
                ex_name=ex_name or "",
                camera=cam_cfg.name,
            )
            if m == "pose_v2":
                is_situp = (
                    "leg machine" in cam_cfg.name.lower()
                    or any(w in (ex_name or "").lower() for w in ("sit up", "sit-up", "situp", "crunch"))
                )
                blk = (
                    detect_situp_pose_bounds(
                        scan_tmp,
                        expected_reps=logged_reps,
                        cal_profile=cal_prof,
                    )
                    if is_situp
                    else None
                )
                if not blk:
                    blk = detect_lift_bounds_in_video(
                        scan_tmp,
                        sample_hz=2.5,
                        expected_reps=logged_reps,
                        is_unilateral=is_unilat,
                        cal_profile=cal_prof,
                        logged_hold_sec=eff_hold_sec,
                    )
                if not blk:
                    return None
                s_ms = win_s + int(round(float(blk["startSec"]) * 1000.0))
                e_ms = win_s + int(round(float(blk["endSec"]) * 1000.0))
                if e_ms - s_ms >= 8000:
                    self._populate_det_meta(meta_out, blk, "pose_v2")
                    return (s_ms, e_ms)
                return None

            if m == "pose_db":
                blk = detect_lift_bounds_in_video(
                    scan_tmp,
                    sample_hz=2.5,
                    expected_reps=logged_reps,
                    is_unilateral=is_unilat,
                    cal_profile=cal_prof,
                    logged_hold_sec=eff_hold_sec,
                )
                if blk:
                    s_ms = win_s + int(round(float(blk["startSec"]) * 1000.0))
                    e_ms = win_s + int(round(float(blk["endSec"]) * 1000.0))
                    if e_ms - s_ms >= 8000 and e_ms <= set_at_ms + 5000:
                        self._populate_det_meta(meta_out, blk, "pose_db")
                        return (s_ms, e_ms)
                station = "db_rack" if "wide" in cam_cfg.name.lower() else "db_floor"
            else:
                station = self._map_smart_station(cam_cfg.name, equip=equip, ex_name=ex_name)
                if not station:
                    if m.startswith("marker_cable"):
                        station = "cable_stack"
                    elif m == "marker_machine":
                        station = "chest_fly_cam"
                    else:
                        station = "smith_bar" if "smith" in cam_cfg.name.lower() else "rack_barbell"

            # Dave's trim standard is ~0.5 s before the weight first moves and ~0.5 s after it settles.
            # Bar/stack motion detection fires a little after the true unrack, so pad generously
            # (cutting a tight trim later is easy; a clip that already lost the unrack cannot be extended).
            base_lead = 2.0 if (station == "rack_barbell" and "deadlift" in (ex_name or "").lower()) else 1.0
            base_tail = 0.75
            extra_lead, extra_tail = pc.lookup_station_pad_adjust(
                self._load_cached_pose_profiles(),
                ex_id=ex_id or "",
                ex_name=ex_name or "",
                camera=cam_cfg.name,
            )
            dl_lead = round(min(4.0, base_lead + extra_lead), 2)
            station_tail_pad = round(min(3.75, base_tail + extra_tail), 2)
            is_bench = "bench" in f"{ex_id or ''} {ex_name or ''}".lower()
            cands = detect_station_sets_for_video(
                scan_tmp,
                station,
                use_nvdec=True,
                pre_pad_sec=dl_lead,
                post_pad_sec=station_tail_pad,
                expected_reps=logged_reps,
                is_unilateral=is_unilat,
                is_bench=is_bench,
            )
            # Merge same-set fragments (<= 15s pause for unilateral lifts; tighter 8s merge for DB fallback)
            merge_gap_s = 8.0 if m == "pose_db" else 15.0
            merged_groups: list[tuple[float, float, list[dict[str, Any]]]] = []
            for item in sorted(cands or [], key=lambda it: float(it.get("startSec") or 0.0)):
                s_sec = float(item.get("startSec") or 0.0)
                e_sec = float(item.get("endSec") or 0.0)
                if e_sec <= s_sec:
                    continue
                if merged_groups and (s_sec - merged_groups[-1][1]) <= merge_gap_s:
                    ps, pe, pitems = merged_groups[-1]
                    pitems.append(item)
                    merged_groups[-1] = (ps, max(pe, e_sec), pitems)
                else:
                    merged_groups.append((s_sec, e_sec, [item]))
            min_dur = 8.0 if m == "marker_cable_hold" else 10.0
            valid: list[tuple[int, int, list[dict[str, Any]]]] = []
            for s_sec, e_sec, grp in merged_groups:
                if (e_sec - s_sec) < min_dur:
                    continue
                s_ms = win_s + int(round(s_sec * 1000.0))
                e_ms = win_s + int(round(e_sec * 1000.0))
                if e_ms <= set_at_ms + 5000 and e_ms - s_ms >= 4000:
                    valid.append((s_ms, e_ms, grp))
            if not valid:
                return None
            win_s_out, win_e_out, win_grp = valid[-1]
            if station == "cable_stack" and win_grp:
                top_spx = max((float(x["strokePx"]) for x in win_grp if x.get("strokePx") is not None), default=None)
                any_mk = any(bool(x.get("markerUsed")) for x in win_grp)
                if top_spx is not None and ((top_spx < 18.0 and not any_mk) or top_spx < 14.0):
                    return None
            if len(win_grp) == 1:
                self._populate_det_meta(meta_out, win_grp[0], f"{m}:{station}")
            else:
                priors = [float(x["repCount"]) for x in win_grp if x.get("repCount") is not None]
                blinds = [
                    float(x.get("blindRepCount") if x.get("blindRepCount") is not None else x["repCount"])
                    for x in win_grp
                    if (x.get("blindRepCount") is not None or x.get("repCount") is not None)
                ]
                confs = [float(x["repConfidence"]) for x in win_grp if x.get("repConfidence") is not None]
                bconfs = [
                    float(x.get("blindConfidence") if x.get("blindConfidence") is not None else x["repConfidence"])
                    for x in win_grp
                    if (x.get("blindConfidence") is not None or x.get("repConfidence") is not None)
                ]
                comb_blk: dict[str, Any] = {
                    "detectorMethod": str(win_grp[0].get("detectorMethod") or f"{m}:{station}"),
                    "repCount": round(sum(priors), 1) if priors else None,
                    "blindRepCount": round(sum(blinds), 1) if blinds else None,
                    "repConfidence": round(sum(confs) / len(confs), 3) if confs else None,
                    "blindConfidence": round(sum(bconfs) / len(bconfs), 3) if bconfs else None,
                }
                self._populate_det_meta(meta_out, comb_blk, f"{m}:{station}")
            return (win_s_out, win_e_out)
        finally:
            if own_scan:
                scan_tmp.unlink(missing_ok=True)

    def _record_missed_autoclip(
        self,
        *,
        session_id: str,
        set_id: str | None,
        ex_name: str,
        cameras: list[str],
        win_s: int,
        win_e: int,
        set_at_ms: int,
        prev_set_at_ms: int | None,
        methods: list[str],
        reason: str,
        elapsed_sec: float,
        scan_path: Path | None,
        cam_name: str | None,
    ) -> bool:
        """Persist scan clip + diagnostic JSONL and fire ntfy alert whenever an auto-clip is missed."""
        audits_dir = self.root / "audits"
        missed_dir = audits_dir / "missed_autoclips"
        missed_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        saved_scan = ""
        if scan_path is not None and scan_path.is_file():
            dst_name = f"missed_{stamp}_{safe_slug(ex_name)[:24]}_{safe_slug(set_id or 'set')[:14]}.mp4"
            dst_path = missed_dir / dst_name
            try:
                shutil.copy2(scan_path, dst_path)
                saved_scan = str(dst_path)
                old_scans = sorted(
                    missed_dir.glob("missed_*.mp4"),
                    key=lambda p: p.stat().st_mtime,
                    reverse=True,
                )
                for stale in old_scans[30:]:
                    stale.unlink(missing_ok=True)
            except Exception:
                saved_scan = ""

        lo_ms = max(0, win_s - 15_000)
        hi_ms = int(set_at_ms) + 3000
        motion_energies = [
            float(sm.get("energy") or 0.0)
            for sm in self.session_samples(session_id)
            if (not cam_name or sm.get("camera") == cam_name)
            and int(sm.get("endMs") or 0) >= lo_ms
            and int(sm.get("startMs") or 0) <= hi_ms
        ]
        row = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "sessionId": session_id,
            "setId": set_id or "",
            "exName": ex_name,
            "cameras": cameras,
            "winStartMs": win_s,
            "winEndMs": win_e,
            "setAtMs": set_at_ms,
            "prevSetAtMs": prev_set_at_ms,
            "methods": methods,
            "reason": reason,
            "elapsedSec": round(float(elapsed_sec), 2),
            "scanFile": saved_scan,
            "motionSampleCount": len(motion_energies),
            "motionMaxEnergy": round(max(motion_energies), 3) if motion_energies else 0.0,
        }
        with self.lock:
            with (audits_dir / "missed_autoclips.jsonl").open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row) + "\n")

        if self.ntfy_topic:
            cam_str = ", ".join(cameras) if cameras else (cam_name or "Rack Cam")
            hhmmss = datetime.fromtimestamp(set_at_ms / 1000.0).strftime("%H:%M:%S")
            msg = f"{ex_name} ({cam_str}) @ {hhmmss} — {reason}. Saved audit clip for inspection."
            threading.Thread(
                target=send_ntfy_alert,
                args=(self.ntfy_topic, "Armory Cam: Auto-Clip Missed", msg),
                kwargs={"tags": "warning,movie_camera"},
                daemon=True,
            ).start()
        return True

    def _last_saved_clip_end_ms(
        self,
        camera_name: str,
        before_ms: int,
        max_age_ms: int = 3_600_000,
    ) -> int | None:
        """Return latest `endMs` of a still-existing saved clip on `camera_name` before `before_ms`."""
        cam_l = (camera_name or "").strip().lower()
        if not cam_l or not self.clips_index_path.exists():
            return None
        best_end: int | None = None
        with self._clips_index_lock:
            try:
                lines = self.clips_index_path.read_text(encoding="utf-8").splitlines()
            except OSError:
                return None
            for line in lines:
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except Exception:
                    continue
                if str(row.get("camera") or "").strip().lower() != cam_l:
                    continue
                end_ms = row.get("endMs")
                if not isinstance(end_ms, (int, float)):
                    continue
                end_i = int(end_ms)
                if end_i > int(before_ms) + 3000 or (int(before_ms) - end_i) > max_age_ms:
                    continue
                _raw, _tname, _parts, cands = self._resolve_clip_candidates(
                    str(row.get("lanUrl") or ""),
                    str(row.get("fileName") or ""),
                )
                if any(c.is_file() for c in cands):
                    if best_end is None or end_i > best_end:
                        best_end = end_i
        return best_end

    def _purge_soft_trash_locked(self, max_age_sec: float = 600.0) -> None:
        """Remove expired soft-trash entries and their hidden `.trash/` MP4s."""
        now_mono = time.monotonic()
        expired = [
            k for k, v in self._soft_trash.items()
            if (now_mono - float(v.get("deletedAtMono") or 0.0)) > max_age_sec
        ]
        for k in expired:
            ent = self._soft_trash.pop(k, None) or {}
            for item in ent.get("items") or []:
                tp = Path(str(item.get("trashPath") or ""))
                if tp.is_file():
                    try:
                        tp.unlink()
                    except OSError:
                        pass
        trash_dir = self.clips_root / ".trash"
        if trash_dir.is_dir():
            now_wall = time.time()
            for p in trash_dir.iterdir():
                if p.is_file():
                    try:
                        if (now_wall - p.stat().st_mtime) > max_age_sec:
                            p.unlink()
                    except OSError:
                        pass

    def _restore_soft_trash(
        self,
        trash_key: tuple[str, str],
        set_at_ms: int,
        ex_name: str,
    ) -> dict[str, Any] | None:
        """Restore recently unchecked auto-clip(s) from `.trash/` back to `clips_root` and `index.jsonl`."""
        with self._clip_dedup_lock:
            self._purge_soft_trash_locked()
            ent = self._soft_trash.pop(trash_key, None)
        if not ent or not ent.get("items"):
            return None

        restored_clips: list[dict[str, Any]] = []
        with self._clips_index_lock:
            for item in ent["items"]:
                trash_path = Path(str(item.get("trashPath") or ""))
                day_str = str(item.get("dayStr") or "")
                fname = str(item.get("fileName") or "")
                if not trash_path.is_file() or not fname or not day_str:
                    continue
                dest_dir = self.clips_root / day_str
                dest_dir.mkdir(parents=True, exist_ok=True)
                dest_path = dest_dir / fname
                try:
                    shutil.move(str(trash_path), str(dest_path))
                except OSError:
                    continue
                row = dict(item.get("meta") or {})
                if not row:
                    row = {
                        "ok": True,
                        "lanUrl": f"/clips/{day_str}/{fname}",
                        "fileName": fname,
                        "camera": str(item.get("camera") or ""),
                        "exName": ex_name,
                    }
                row["ok"] = True
                try:
                    with self.clips_index_path.open("a", encoding="utf-8") as fh:
                        fh.write(json.dumps({k: v for k, v in row.items() if k != "thumb"}) + "\n")
                except OSError:
                    pass
                restored_clips.append(row)
                with self.lock:
                    has_drive = bool(self.drive_backup_dir.strip())
                if has_drive:
                    threading.Thread(
                        target=self.mirror_clip_to_drive,
                        args=(dest_path, day_str),
                        name="armory-trash-mirror",
                        daemon=True,
                    ).start()
            self._clips_cache_sig = None
            self._cal_cache_sig = None
            self._timeline_cache.clear()

        if not restored_clips:
            return None
        with self._clip_dedup_lock:
            for row in restored_clips:
                fn = str(row.get("fileName") or "").strip()
                if fn:
                    self._auto_clip_set_by_file[fn] = trash_key
            self._last_auto_clip_info[trash_key[0]] = (int(set_at_ms), ex_name.strip().lower(), True)
        method_used = str(ent.get("methodUsed") or "restored")
        return {
            **restored_clips[0],
            "clips": restored_clips,
            "autoClip": True,
            "restoredFromTrash": True,
            "methodUsed": method_used,
            "auditSuggested": method_used in ("pose_db", "pose_v2"),
        }

    def auto_clip_recent(
        self,
        *,
        session_id: str,
        ex_name: str,
        set_at_ms: int,
        prev_set_at_ms: int | None = None,
        set_id: str | None = None,
        cameras: Sequence[str] = (),
        equip: str | None = None,
        ex_type: str | None = None,
        hold_sec: int | None = None,
        include_audio: bool = True,
        track_policy: dict[str, Any] | None = None,
        ex_id: str | None = None,
        logged_reps: float | None = None,
    ) -> dict[str, Any]:
        """Track 3 unarmed set auto-clipper with <=15s fragment merge, hard-floor lookback, and soft-trash restore."""
        t0 = time.perf_counter()
        pol = track_policy if isinstance(track_policy, dict) else {}
        primary = str(pol.get("primary") or "marker_bar").strip().lower()
        fb_raw = str(pol.get("fallback") or ("none" if primary == "none" else "pose_v2")).strip().lower()
        audit = bool(pol.get("audit", False))
        if primary == "none":
            self.log.info("auto_clip_recent skipped sid=%s ex=%s reason=policy_none", session_id, ex_name)
            return {"ok": True, "skipped": True, "reason": "policy_none"}

        clean_req_sid = safe_slug(session_id, "") if session_id else ""
        if clean_req_sid:
            with self.lock:
                needs_resume = (not self.recording) or self.paused or (self.active_session_id != clean_req_sid)
            if needs_resume:
                with self.wallboard.cond:
                    wb_active_now = bool(self.wallboard.workout_active)
                has_session_dir = (self.tapes_root / clean_req_sid / "session.json").is_file()
                if has_session_dir or wb_active_now:
                    self.resume_session(session_id)
                    self.log.warning("auto_clip_recent auto-resumed standby workout session sid=%s", session_id)

        clean_set_id = (set_id or "").strip()
        trash_key = (session_id, clean_set_id) if (session_id and clean_set_id) else None
        trash_ent: dict[str, Any] | None = None
        with self._clip_dedup_lock:
            self._purge_soft_trash_locked()
            if trash_key is not None:
                trash_ent = self._soft_trash.get(trash_key)
            last_info = self._last_auto_clip_info.get(session_id)

        if (
            prev_set_at_ms is not None
            and 0 <= (set_at_ms - int(prev_set_at_ms)) < 15_000
            and trash_ent is None
        ):
            ex_norm = ex_name.strip().lower()
            same_ex_batch = (last_info is None) or ((not last_info[2]) and last_info[1] == ex_norm)
            if same_ex_batch:
                self.log.info("auto_clip_recent skipped sid=%s ex=%s reason=batch_check", session_id, ex_name)
                return {"ok": True, "skipped": True, "reason": "batch_check"}

        # Quick accidental uncheck -> recheck within 25s: restore exact deleted clip immediately
        if trash_key is not None and trash_ent is not None:
            dt_del = int(set_at_ms) - int(trash_ent.get("deletedAtMs") or 0)
            if 0 <= dt_del <= 25_000:
                restored = self._restore_soft_trash(trash_key, int(set_at_ms), ex_name)
                if restored is not None:
                    self.log.info(
                        "auto_clip_recent restored from trash sid=%s setId=%s ex=%s dt=%.1fs",
                        session_id,
                        clean_set_id,
                        ex_name,
                        dt_del / 1000.0,
                    )
                    return restored

        clean_cams = [
            str(c).strip()
            for c in cameras
            if isinstance(c, str) and str(c).strip() and str(c).strip().lower() != "smith wide"
        ]
        resolved_cam_cfgs: list[CameraConfig] = []
        seen_cam_names: set[str] = set()
        for cname in clean_cams:
            cand_cfg = self._find_camera(cname)
            if cand_cfg is not None and cand_cfg.enabled:
                ck = cand_cfg.name.lower()
                if ck not in seen_cam_names:
                    seen_cam_names.add(ck)
                    resolved_cam_cfgs.append(cand_cfg)
        cam_cfg = resolved_cam_cfgs[0] if resolved_cam_cfgs else None
        if cam_cfg is None:
            cam_cfg = next(
                (c for c in self.cameras if c.enabled and c.name == "Rack Cam"),
                next((c for c in self.cameras if c.enabled), None),
            )

        last_end_ms = self._last_saved_clip_end_ms(cam_cfg.name, int(set_at_ms)) if cam_cfg is not None else None
        hard_floor_ms = max(
            0,
            int(set_at_ms) - 600_000,
            (last_end_ms + 2_000) if last_end_ms is not None else 0,
        )
        if trash_ent is not None:
            hard_floor_ms = max(hard_floor_ms, int(trash_ent.get("deletedAtMs") or 0) - 5_000)

        win_e = int(set_at_ms) + 3000
        win_s = max(hard_floor_ms, int(set_at_ms) - 105_000)
        if win_e - win_s < 40_000 and hard_floor_ms < win_e - 40_000:
            win_s = max(hard_floor_ms, win_e - 60_000)

        methods: list[str] = [primary]
        if fb_raw and fb_raw != "none" and fb_raw not in methods:
            methods.append(fb_raw)
        if primary != "timer_window" and "motion" not in methods:
            methods.append("motion")
        if primary == "marker_machine" and (
            (cam_cfg is not None and "fly machine" in cam_cfg.name.lower())
            or "chest fly" in (ex_name or "").lower()
            or (ex_id or "").strip().lower() == "c-mwvo01568g9"
        ):
            methods = ["pose_v2"] + [m for m in methods if m != "pose_v2"]
        elif (
            ((ex_id or "").strip().lower() == "standing-calf-raise" or "calf raise" in (ex_name or "").lower())
            and cam_cfg is not None
            and "smith" in cam_cfg.name.lower()
        ):
            methods = ["marker_bar"] + [m for m in methods if m != "marker_bar"]

        cv_methods = [m for m in methods if m not in ("none", "timer_window", "motion")]
        can_use_shared_scan = getattr(self._detect_window_for_method, "__func__", None) is ArmoryCamService._detect_window_for_method
        eff_logged_reps = (
            float(logged_reps)
            if (logged_reps is not None and float(logged_reps) >= 2.0 and (ex_type or "") != "time")
            else (self._lookup_wallboard_logged_reps(clean_set_id, ex_name) if (ex_type or "") != "time" else None)
        )

        def _scan_window(w_s: int, w_e: int) -> tuple[tuple[int, int] | None, str, Path | None, dict[str, Any]]:
            if w_e - w_s < 4000:
                return None, "", None, {}
            scan_file: Path | None = None
            if cv_methods and cam_cfg is not None:
                clean_sid = safe_slug(session_id or "ring", "ring")
                scan_fps = 5.0 if all(m in ("pose_v2", "pose_db") for m in cv_methods) else 24.0
                cand_scan = self.previews_root / f".auto_recent_{clean_sid[:14]}_{uuid.uuid4().hex[:8]}.mp4"
                if self._encode_smart_scan_clip(cam_cfg, session_id, w_s, w_e, cand_scan, scan_fps=scan_fps):
                    scan_file = cand_scan
                else:
                    cand_scan.unlink(missing_ok=True)

            found_b: tuple[int, int] | None = None
            found_m = ""
            found_meta: dict[str, Any] = {}
            full_pose_checked = False
            for meth in methods:
                if meth in cv_methods and cam_cfg is None:
                    continue
                if meth in cv_methods and scan_file is None and can_use_shared_scan:
                    continue
                det_kw: dict[str, Any] = {
                    "session_id": session_id,
                    "cam_cfg": cam_cfg,
                    "win_s": w_s,
                    "win_e": w_e,
                    "set_at_ms": int(set_at_ms),
                    "hold_sec": hold_sec,
                    "equip": equip,
                    "ex_name": ex_name,
                    "shared_scan_path": scan_file,
                }
                cand_meta: dict[str, Any] = {}
                if can_use_shared_scan:
                    det_kw["ex_id"] = ex_id
                    det_kw["logged_reps"] = eff_logged_reps
                    det_kw["meta_out"] = cand_meta
                    if meth == "motion" and full_pose_checked:
                        det_kw["full_pose_checked"] = True
                cand_b = self._detect_window_for_method(meth, **det_kw)
                if cand_b is None and meth in ("pose_v2", "pose_db") and scan_file is not None:
                    full_pose_checked = True
                if cand_b is not None:
                    if cand_b[1] <= hard_floor_ms + 4_000 or cand_b[0] < max(0, hard_floor_ms - 3_000):
                        continue
                    found_b = cand_b
                    found_m = meth
                    found_meta = cand_meta
                    break
            return found_b, found_m, scan_file, found_meta

        bounds: tuple[int, int] | None = None
        method_used = ""
        det_meta: dict[str, Any] = {}
        shared_scan: Path | None = None
        lookback_scan: Path | None = None
        audit_saved = False
        cancel_ev = threading.Event()
        cancel_key = (session_id, clean_set_id) if (session_id and clean_set_id) else None
        if cancel_key is not None:
            with self._clip_dedup_lock:
                self._inflight_auto_cancels.setdefault(cancel_key, []).append(cancel_ev)

        def _cancelled_result() -> dict[str, Any]:
            self.log.info("auto_clip_recent cancelled sid=%s setId=%s ex=%s", session_id, clean_set_id, ex_name)
            return {"ok": True, "skipped": True, "reason": "cancelled"}

        try:
            try:
                if cam_cfg is not None and cv_methods and win_e >= int(time.time() * 1000) - 2500:
                    media_slug_w = self._source_slug_for(cam_cfg)
                    with self.lock:
                        proc_w = self._procs.get(media_slug_w)
                        is_cap = bool(proc_w is not None and proc_w.poll() is None)
                    if is_cap:
                        deadline_w = time.monotonic() + 4.2
                        while time.monotonic() < deadline_w and not cancel_ev.is_set():
                            cur_segs = self.find_segments(cam_cfg.name, session_id, win_s, win_e)
                            ready_w = False
                            if cur_segs:
                                last_s = cur_segs[-1]
                                if last_s.start_ms >= win_e:
                                    ready_w = True
                                elif last_s.end_ms >= win_e:
                                    try:
                                        ready_w = (time.time() - last_s.path.stat().st_mtime) >= 0.5
                                    except OSError:
                                        ready_w = False
                            if ready_w:
                                break
                            if self._stop_event.wait(0.35):
                                break
                        if cancel_ev.is_set():
                            return _cancelled_result()
                bounds, method_used, shared_scan, det_meta = _scan_window(win_s, win_e)
                if cancel_ev.is_set():
                    return _cancelled_result()

                # Pass 2: Hard-floor progressive lookback (forgotten checkmark / away from phone, stops at last saved clip)
                if bounds is None and cam_cfg is not None and hard_floor_ms < win_s - 8_000:
                    gap_samples = [
                        sm for sm in self.session_samples(session_id)
                        if str(sm.get("camera") or "") == cam_cfg.name
                        and int(sm.get("endMs") or 0) >= hard_floor_ms
                        and int(sm.get("startMs") or 0) <= win_s + 10_000
                    ]
                    if gap_samples:
                        bursts = cluster_motion_bursts(
                            gap_samples,
                            threshold=cam_cfg.motion_threshold,
                            min_dur_ms=5000,
                            merge_gap_ms=10_000,
                            pad_before_ms=0,
                            pad_after_ms=0,
                            camera=cam_cfg.name,
                            resolve_overlap=False,
                        )
                        valid_b = [b for b in bursts if int(b.get("endMs") or 0) > hard_floor_ms + 4_000]
                        if valid_b:
                            # Prioritize bursts that are not tiny walk-by/flicker while walking newest-first
                            def _burst_priority(b: dict[str, Any]) -> tuple[int, int]:
                                dur_b = int(b.get("endMs") or 0) - int(b.get("startMs") or 0)
                                peak_b = float(b.get("peakEnergy") or b.get("maxEnergy") or 0.0)
                                substantial = 1 if (dur_b >= 12_000 or peak_b >= max(12.0, cam_cfg.motion_threshold * 4.0)) else 0
                                return (substantial, int(b.get("endMs") or 0))

                            ordered_b = sorted(valid_b, key=_burst_priority, reverse=True)
                            cand_windows: list[tuple[int, int]] = []
                            for b in ordered_b:
                                ext_e = min(win_e, int(b["endMs"]) + 10_000)
                                ext_s = max(hard_floor_ms, int(b["startMs"]) - 12_000)
                                if ext_e - ext_s > 120_000:
                                    ext_s = max(hard_floor_ms, ext_e - 120_000)
                                if ext_e - ext_s < 10_000:
                                    continue
                                # Skip windows largely covered (>75%) by an already-queued candidate window
                                dup = False
                                for prev_s, prev_e in cand_windows:
                                    ov = max(0, min(ext_e, prev_e) - max(ext_s, prev_s))
                                    if ov >= 0.75 * max(1, ext_e - ext_s):
                                        dup = True
                                        break
                                if not dup:
                                    cand_windows.append((ext_s, ext_e))
                                    if len(cand_windows) >= 3:
                                        break
                            t_pass2 = time.perf_counter()
                            for ext_s, ext_e in cand_windows:
                                if cancel_ev.is_set():
                                    return _cancelled_result()
                                if (time.perf_counter() - t_pass2 > 35.0) or (time.perf_counter() - t0 > 95.0):
                                    break
                                cand_bounds, cand_method, cand_scan, cand_meta = _scan_window(ext_s, ext_e)
                                if cancel_ev.is_set():
                                    if cand_scan is not None:
                                        cand_scan.unlink(missing_ok=True)
                                    return _cancelled_result()
                                if cand_bounds is not None:
                                    bounds, method_used, lookback_scan, det_meta = cand_bounds, cand_method, cand_scan, cand_meta
                                    break
                                if cand_scan is not None:
                                    cand_scan.unlink(missing_ok=True)

                if cancel_ev.is_set():
                    return _cancelled_result()

                if bounds is None and trash_key is not None and trash_ent is not None:
                    restored = self._restore_soft_trash(trash_key, int(set_at_ms), ex_name)
                    if restored is not None:
                        self.log.info(
                            "auto_clip_recent restored from trash after empty scan sid=%s setId=%s ex=%s",
                            session_id,
                            clean_set_id,
                            ex_name,
                        )
                        return restored

                if bounds is None:
                    if cancel_ev.is_set():
                        return _cancelled_result()
                    audit_saved = self._record_missed_autoclip(
                        session_id=session_id,
                        set_id=set_id,
                        ex_name=ex_name,
                        cameras=clean_cams or ([cam_cfg.name] if cam_cfg else []),
                        win_s=win_s,
                        win_e=win_e,
                        set_at_ms=int(set_at_ms),
                        prev_set_at_ms=prev_set_at_ms,
                        methods=methods,
                        reason="no_set_detected",
                        elapsed_sec=time.perf_counter() - t0,
                        scan_path=shared_scan,
                        cam_name=cam_cfg.name if cam_cfg else None,
                    )
            finally:
                if shared_scan is not None:
                    shared_scan.unlink(missing_ok=True)
                if lookback_scan is not None:
                    lookback_scan.unlink(missing_ok=True)

            if cancel_ev.is_set():
                return _cancelled_result()

            if bounds is None:
                self.log.info(
                    "auto_clip_recent skipped sid=%s ex=%s cams=%s methods=%s elapsed=%.2fs reason=no_set_detected audit=%s",
                    session_id,
                    ex_name,
                    clean_cams or ([cam_cfg.name] if cam_cfg else []),
                    methods,
                    time.perf_counter() - t0,
                    audit_saved,
                )
                return {"ok": True, "skipped": True, "reason": "no_set_detected", "auditSaved": audit_saved}

            start_ms, end_ms = bounds
            target_cams = [c.name for c in resolved_cam_cfgs] or ([cam_cfg.name] if cam_cfg else [])
            dedup_key = f"auto_recent|{session_id}|{set_id or (int(set_at_ms) // 1000)}"
            if cancel_ev.is_set():
                return _cancelled_result()
            eff_ex_id = (ex_id or "").strip() or pc.normalize_slug(ex_name)
            clip_extra_meta: dict[str, Any] = {
                "exId": eff_ex_id,
                "setId": clean_set_id or None,
                "autoClip": True,
                "loggedReps": eff_logged_reps,
                "detectorMethod": det_meta.get("detectorMethod") or method_used,
                "priorReps": det_meta.get("priorReps"),
                "blindReps": det_meta.get("blindReps"),
                "repConfidence": det_meta.get("repConfidence"),
                "blindConfidence": det_meta.get("blindConfidence"),
            }
            if det_meta.get("unilateralSplit") is not None:
                clip_extra_meta["unilateralSplit"] = det_meta.get("unilateralSplit")
            clips = self.cut_clips_multi_dedup(
                dedup_key=dedup_key,
                session_id=session_id,
                ex_name=ex_name,
                start_ms=start_ms,
                end_ms=end_ms,
                cameras=target_cams,
                include_audio=include_audio,
                extra_meta=clip_extra_meta,
            )
            if cancel_ev.is_set():
                return _cancelled_result()
        finally:
            if cancel_key is not None:
                with self._clip_dedup_lock:
                    lst = self._inflight_auto_cancels.get(cancel_key)
                    if lst:
                        try:
                            lst.remove(cancel_ev)
                        except ValueError:
                            pass
                        if not lst:
                            self._inflight_auto_cancels.pop(cancel_key, None)
        if not clips:
            audit_saved = self._record_missed_autoclip(
                session_id=session_id,
                set_id=set_id,
                ex_name=ex_name,
                cameras=target_cams,
                win_s=win_s,
                win_e=win_e,
                set_at_ms=int(set_at_ms),
                prev_set_at_ms=prev_set_at_ms,
                methods=methods,
                reason="no_segments",
                elapsed_sec=time.perf_counter() - t0,
                scan_path=None,
                cam_name=cam_cfg.name if cam_cfg else None,
            )
            self.log.info(
                "auto_clip_recent skipped sid=%s ex=%s cams=%s method=%s elapsed=%.2fs reason=no_segments audit=%s",
                session_id,
                ex_name,
                target_cams,
                method_used,
                time.perf_counter() - t0,
                audit_saved,
            )
            return {"ok": True, "skipped": True, "reason": "no_segments", "auditSaved": audit_saved}

        with self._clip_dedup_lock:
            if trash_key is not None:
                old_trash = self._soft_trash.pop(trash_key, None) or {}
                for item in old_trash.get("items") or []:
                    tp = Path(str(item.get("trashPath") or ""))
                    if tp.is_file():
                        try:
                            tp.unlink()
                        except OSError:
                            pass
                for c in clips:
                    fn = str(c.get("fileName") or "").strip()
                    if fn:
                        self._auto_clip_set_by_file[fn] = trash_key
            if session_id:
                self._last_auto_clip_info[session_id] = (int(set_at_ms), ex_name.strip().lower(), False)

        elapsed_s = time.perf_counter() - t0
        if elapsed_s >= 60.0 and session_id and clean_set_id and clips:
            try:
                pending_entries = []
                for c in clips:
                    fn = str(c.get("fileName") or "").strip()
                    lu = str(c.get("lanUrl") or "").strip()
                    if not lu:
                        continue
                    pending_entries.append({
                        "id": f"auto_{clean_set_id}_{safe_slug(fn or 'clip', 'clip')}",
                        "sessionId": session_id,
                        "exId": eff_ex_id,
                        "setId": clean_set_id,
                        "camera": str(c.get("camera") or "Rack Cam"),
                        "fileName": fn,
                        "lanUrl": lu,
                        "durationSec": c.get("durationSec"),
                        "bytes": c.get("bytes"),
                        "clipStartMs": c.get("startMs"),
                        "clipEndMs": c.get("endMs"),
                        "hasAudio": bool(c.get("hasAudio")),
                        "thumb": str(c.get("thumb") or ""),
                        "ms": int(set_at_ms),
                    })
                if pending_entries:
                    enqueue_phone_attachments(self.root, pending_entries)
                    voice_svc = getattr(self, "voice", None)
                    if voice_svc is not None and hasattr(voice_svc, "notify_pending_attach"):
                        voice_svc.notify_pending_attach(len(pending_entries))
                    self.log.info(
                        "auto_clip_recent auto-enqueued %d slow clip(s) to pending-attach (elapsed=%.1fs, sid=%s, setId=%s)",
                        len(pending_entries),
                        elapsed_s,
                        session_id,
                        clean_set_id,
                    )
            except Exception as exc:  # noqa: BLE001
                self.log.warning("auto_clip_recent pending-attach enqueue failed: %s", exc)

        self.log.info(
            "auto_clip_recent saved %d clip(s) sid=%s ex=%s cams=%s method=%s elapsed=%.2fs files=%s",
            len(clips),
            session_id,
            ex_name,
            target_cams,
            method_used,
            elapsed_s,
            [c.get("fileName") for c in clips],
        )
        return {
            **clips[0],
            "clips": clips,
            "autoClip": True,
            "methodUsed": method_used,
            "auditSuggested": audit or method_used in ("pose_db", "pose_v2"),
        }

    def mirror_clip_to_drive(self, src_path: Path, day_str: str) -> dict[str, str]:
        """Copy an encoded MP4 into Google Drive backup folder and read Drive file ID if synced."""
        with self.lock:
            backup_dir = self.drive_backup_dir.strip()
        if not backup_dir or not src_path.is_file():
            return {}
        try:
            dest_root = Path(backup_dir)
            anchor = Path(dest_root.anchor) if dest_root.anchor else dest_root
            if dest_root.anchor and not anchor.exists():
                return {}
            dest_dir = dest_root / (day_str or datetime.now().strftime("%Y-%m-%d"))
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = dest_dir / src_path.name
            src_size = src_path.stat().st_size
            if not dest.exists() or dest.stat().st_size != src_size:
                shutil.copy2(src_path, dest)
            fid = read_google_drive_file_id(dest)
            url = google_drive_view_url(fid)
            out: dict[str, str] = {"drivePath": str(dest)}
            if fid and url:
                out["driveFileId"] = fid
                out["driveUrl"] = url
            return out
        except Exception as exc:
            self.log.warning("Google Drive clip mirror failed for %s: %s", src_path.name, exc)
            return {}

    def backfill_drive_clips(self) -> int:
        """Mirror any existing OptiPlex clips missing from Google Drive backup folder."""
        with self.lock:
            backup_dir = self.drive_backup_dir.strip()
        if not backup_dir or not self.clips_root.exists():
            return 0
        copied = 0
        for p in sorted(self.clips_root.glob("*/*.mp4")):
            if self._stop_event.is_set():
                break
            dest = Path(backup_dir) / p.parent.name / p.name
            try:
                need = not dest.exists() or dest.stat().st_size != p.stat().st_size
            except OSError:
                need = True
            if need and self.mirror_clip_to_drive(p, p.parent.name):
                copied += 1
        return copied

    def _drive_preview_path(self) -> Path | None:
        with self.lock:
            backup_dir = self.drive_backup_dir.strip()
        if not backup_dir:
            return None
        dest_root = Path(backup_dir)
        anchor = Path(dest_root.anchor) if dest_root.anchor else dest_root
        if dest_root.anchor and not anchor.exists():
            return None
        base_dir = dest_root.parent if dest_root.name.lower() == "clips" else dest_root
        return base_dir / PREVIEW_DRIVE_FILENAME

    def preview_drive_info(self) -> dict[str, Any]:
        dest = self._drive_preview_path()
        dest_str = str(dest) if dest is not None else ""
        if dest is not None and dest.is_file():
            if dest_str != self._preview_drive_dest_str or not self._preview_drive_file_id:
                fid = read_google_drive_file_id(dest)
                self._preview_drive_dest_str = dest_str
                if fid:
                    self._preview_drive_file_id = fid
                    self._preview_drive_url = google_drive_view_url(fid)
        elif dest_str != self._preview_drive_dest_str:
            self._preview_drive_dest_str = dest_str
            self._preview_drive_file_id = None
            self._preview_drive_url = None

        updated_ms = self._preview_updated_ms
        if updated_ms is None and dest is not None and dest.is_file():
            try:
                updated_ms = int(dest.stat().st_mtime * 1000)
            except OSError:
                pass
        if updated_ms is None and self.preview_local_path.is_file():
            try:
                updated_ms = int(self.preview_local_path.stat().st_mtime * 1000)
            except OSError:
                pass

        return {
            "fileName": PREVIEW_DRIVE_FILENAME,
            "driveFileId": self._preview_drive_file_id,
            "driveUrl": self._preview_drive_url,
            "updatedMs": updated_ms,
            "localUrl": "/api/preview.jpg",
        }

    def render_preview_overview_jpeg(self) -> tuple[bytes | None, int, int]:
        with self.lock:
            enabled_cams = [replace(c, exclusions=list(c.exclusions)) for c in self.cameras if c.enabled]
            phys_names = {c.slug: c.name for c in self.cameras if not self._is_virtual(c)}
        if not enabled_cams:
            return None, 0, 0

        frames: list[tuple[CameraConfig, np.ndarray | None]] = []
        live_count = 0
        for cam in enabled_cams:
            frm: np.ndarray | None = None
            try:
                jpg = self.get_snapshot_jpeg(cam.name, raw=False, hires=True)
                if jpg:
                    decoded = cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR)
                    if decoded is not None and decoded.size > 0:
                        frm = decoded
                        live_count += 1
            except Exception:
                frm = None
            frames.append((cam, frm))

        if live_count == 0:
            return None, len(enabled_cams), 0

        n = len(enabled_cams)
        cols = 1 if n == 1 else (2 if n <= 4 else 3)
        rows = math.ceil(n / cols)
        pad = 24
        header_h = 64
        tile_hdr = 42
        cell_w = 760
        cell_h = 460
        total_w = pad + cols * (cell_w + pad)
        total_h = header_h + pad + rows * (tile_hdr + cell_h + pad)
        canvas = np.full((total_h, total_w, 3), (28, 17, 11), dtype=np.uint8)

        def _ascii(txt: str) -> str:
            return txt.encode("ascii", "replace").decode("ascii")

        font = cv2.FONT_HERSHEY_SIMPLEX
        cv2.putText(canvas, "ARMORY CAM PREVIEW", (pad, 42), font, 0.85, (245, 248, 252), 2, cv2.LINE_AA)
        right_banner = _ascii(f"{live_count}/{n} views  |  {datetime.now().strftime('%Y-%m-%d %I:%M %p')}")
        (rw, _), _ = cv2.getTextSize(right_banner, font, 0.56, 1)
        cv2.putText(canvas, right_banner, (max(pad, total_w - pad - rw), 40), font, 0.56, (191, 162, 143), 1, cv2.LINE_AA)

        for idx, (cam, frm) in enumerate(frames):
            r, c = divmod(idx, cols)
            tx = pad + c * (cell_w + pad)
            ty = header_h + pad + r * (tile_hdr + cell_h + pad)
            cv2.rectangle(canvas, (tx, ty), (tx + cell_w - 1, ty + tile_hdr - 1), (43, 27, 18), -1)
            cv2.rectangle(canvas, (tx, ty + tile_hdr), (tx + cell_w - 1, ty + tile_hdr + cell_h - 1), (15, 9, 6), -1)
            cv2.rectangle(canvas, (tx, ty), (tx + cell_w - 1, ty + tile_hdr + cell_h - 1), (61, 43, 31), 1)

            title = _ascii(cam.name)
            cv2.putText(canvas, title, (tx + 12, ty + 27), font, 0.58, (245, 248, 252), 2, cv2.LINE_AA)

            meta_parts: list[str] = []
            if cam.source_slug:
                src_name = phys_names.get(cam.source_slug, cam.source_slug)
                meta_parts.append(f"via {src_name}")
            if cam.rotate:
                meta_parts.append(f"{cam.rotate} deg")
            if abs(cam.tilt) >= 0.05:
                meta_parts.append(f"{cam.tilt:+.1f} deg")
            if meta_parts:
                meta_txt = _ascii(" | ".join(meta_parts))
                (mw, _), _ = cv2.getTextSize(meta_txt, font, 0.45, 1)
                cv2.putText(
                    canvas,
                    meta_txt,
                    (max(tx + 12, tx + cell_w - 12 - mw), ty + 26),
                    font,
                    0.45,
                    (191, 162, 143),
                    1,
                    cv2.LINE_AA,
                )

            if frm is not None and frm.shape[0] > 0 and frm.shape[1] > 0:
                fh, fw = frm.shape[:2]
                scale = min(cell_w / fw, cell_h / fh)
                nw = max(1, min(cell_w, int(round(fw * scale))))
                nh = max(1, min(cell_h, int(round(fh * scale))))
                interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR
                resized = cv2.resize(frm, (nw, nh), interpolation=interp)
                ox = tx + (cell_w - nw) // 2
                oy = ty + tile_hdr + (cell_h - nh) // 2
                canvas[oy : oy + nh, ox : ox + nw] = resized
            else:
                off_txt = "Camera Offline"
                (ow, oh), _ = cv2.getTextSize(off_txt, font, 0.65, 2)
                ox = tx + (cell_w - ow) // 2
                oy = ty + tile_hdr + (cell_h + oh) // 2
                cv2.putText(canvas, off_txt, (ox, oy), font, 0.65, (11, 158, 245), 2, cv2.LINE_AA)

        ok_jpg, buf = cv2.imencode(".jpg", canvas, [int(cv2.IMWRITE_JPEG_QUALITY), 86])
        if not ok_jpg:
            return None, len(enabled_cams), live_count
        return buf.tobytes(), len(enabled_cams), live_count

    def refresh_drive_preview(self) -> dict[str, Any]:
        with self._preview_refresh_lock:
            jpg_bytes, total_views, live_views = self.render_preview_overview_jpeg()
            if not jpg_bytes:
                return {"ok": False, "error": "No live camera frames available", "views": total_views, "liveViews": 0}
            tmp_local = self.preview_local_path.with_suffix(".jpg.tmp")
            tmp_local.write_bytes(jpg_bytes)
            tmp_local.replace(self.preview_local_path)
            now_s = time.time()
            self._preview_last_refresh_s = now_s
            self._preview_updated_ms = int(now_s * 1000)

            dest = self._drive_preview_path()
            if dest is not None:
                try:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    # Write in-place so Google Drive for Desktop preserves the permanent file ID across revisions.
                    with open(dest, "wb") as fh:
                        fh.write(jpg_bytes)
                    fid = read_google_drive_file_id(dest)
                    self._preview_drive_dest_str = str(dest)
                    if fid:
                        self._preview_drive_file_id = fid
                        self._preview_drive_url = google_drive_view_url(fid)
                except Exception as exc:
                    self.log.warning("Failed writing Drive preview overview %s: %s", dest, exc)

            return {"ok": True, "views": total_views, "liveViews": live_views, **self.preview_drive_info()}

    def _trigger_preview_refresh_async(self) -> None:
        if self._preview_refresh_lock.locked():
            return

        def _worker() -> None:
            try:
                self.refresh_drive_preview()
            except Exception as exc:
                self.log.debug("Async preview refresh error: %s", exc)

        threading.Thread(target=_worker, name="drive-preview-refresh", daemon=True).start()

    def _probe_duration_sec_float(self, path: Path) -> float:
        try:
            res = subprocess.run(
                [
                    self.ffprobe,
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "default=noprint_wrappers=1:nokey=1",
                    str(path),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=8,
            )
            if res.returncode == 0 and res.stdout.strip():
                val = float(res.stdout.strip())
                return val if math.isfinite(val) and val > 0 else 0.0
        except Exception:
            pass
        return 0.0

    def _probe_duration_sec(self, path: Path) -> int:
        dur = self._probe_duration_sec_float(path)
        return max(1, int(round(dur))) if dur > 0.0 else 0

    def _probe_clip_video_info(self, path: Path) -> dict[str, Any]:
        info: dict[str, Any] = {
            "duration": 0.0,
            "size": int(path.stat().st_size) if path.is_file() else 0,
            "bit_rate": 0,
            "width": 0,
            "height": 0,
            "codec": "",
            "pix_fmt": "",
            "has_audio": False,
        }
        try:
            res = subprocess.run(
                [
                    self.ffprobe,
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration,size,bit_rate:stream=codec_type,codec_name,width,height,pix_fmt,bit_rate",
                    "-of",
                    "json",
                    str(path),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=8,
            )
            if res.returncode == 0 and res.stdout.strip():
                data = json.loads(res.stdout)
                fmt = data.get("format") or {}
                if fmt.get("duration"):
                    info["duration"] = float(fmt["duration"])
                if fmt.get("size"):
                    info["size"] = int(fmt["size"])
                if fmt.get("bit_rate"):
                    info["bit_rate"] = int(fmt["bit_rate"])
                for st in data.get("streams") or []:
                    ct = str(st.get("codec_type") or "").lower()
                    if ct == "video" and not info["codec"]:
                        info["codec"] = str(st.get("codec_name") or "").lower()
                        info["pix_fmt"] = str(st.get("pix_fmt") or "").lower()
                        info["width"] = int(st.get("width") or 0)
                        info["height"] = int(st.get("height") or 0)
                        if not info["bit_rate"] and st.get("bit_rate"):
                            info["bit_rate"] = int(st["bit_rate"])
                    elif ct == "audio":
                        info["has_audio"] = True
        except Exception:
            pass
        return info

    @staticmethod
    def _is_valid_clip_filename(name: str) -> bool:
        if not name or any(ch in name for ch in ("/", "\\", "*", "?", "[", "]", "\x00")):
            return False
        if ".." in name or name in (".", ".."):
            return False
        if not name.lower().endswith(".mp4"):
            return False
        return Path(name).name == name

    def recent_clips(self, limit: int = 20) -> list[dict[str, Any]]:
        if not self.clips_index_path.exists():
            return []
        with self.lock:
            backup_dir = self.drive_backup_dir.strip()
        with self._clips_index_lock:
            try:
                st = self.clips_index_path.stat()
                sig = (int(st.st_mtime_ns), int(st.st_size))
            except OSError:
                return []
            if sig != self._clips_cache_sig:
                parsed: list[dict[str, Any]] = []
                for line in reversed(self.clips_index_path.read_text(encoding="utf-8").splitlines()):
                    if not line.strip():
                        continue
                    try:
                        obj = json.loads(line)
                    except Exception:
                        continue
                    if isinstance(obj, dict):
                        parsed.append(obj)
                self._clips_cache_sig = sig
                self._clips_cache_rows = parsed
                self._drive_neg_cache.clear()
            rows = [dict(r) for r in self._clips_cache_rows[: max(0, int(limit))]]

        now_mono = time.monotonic()
        if backup_dir:
            b_path = Path(backup_dir)
            for item in rows:
                if item.get("driveUrl"):
                    continue
                fname = str(item.get("fileName") or "").strip()
                parts = [p for p in str(item.get("lanUrl") or "").split("/") if p]
                day_str = parts[1] if len(parts) >= 3 and parts[0] == "clips" else ""
                if not (fname and day_str and self._is_valid_clip_filename(fname)):
                    continue
                cache_key = f"{day_str}/{fname}"
                if self._drive_neg_cache.get(cache_key, 0.0) > now_mono:
                    continue
                fid = read_google_drive_file_id(b_path / day_str / fname)
                url = google_drive_view_url(fid)
                if fid and url:
                    item["driveFileId"] = fid
                    item["driveUrl"] = url
                    with self._clips_index_lock:
                        for cached_row in self._clips_cache_rows:
                            if cached_row.get("fileName") == fname:
                                cached_row["driveFileId"] = fid
                                cached_row["driveUrl"] = url
                else:
                    self._drive_neg_cache[cache_key] = now_mono + 60.0
        for item in rows:
            if not item.get("exName"):
                item["exName"] = self._clip_display_name(item)
        return rows

    def get_clip_thumb_jpeg(self, lan_url: str = "", file_name: str = "", width: int = 360, cache_only: bool = False) -> bytes | None:
        """Extract and cache a JPEG thumbnail for a saved MP4 clip."""
        tw = max(120, min(960, int(width)))
        base_resolved = self.clips_root.resolve()
        _raw_url, target_name, _parts, candidates = self._resolve_clip_candidates(lan_url, file_name)
        if not target_name:
            return None
        mp4_path: Path | None = None
        rel_str = ""
        for cand in candidates:
            try:
                resolved = cand.resolve()
                rel = resolved.relative_to(base_resolved)
            except Exception:
                continue
            if resolved.is_file():
                mp4_path = resolved
                rel_str = rel.as_posix()
                break
        if mp4_path is None:
            return None
        try:
            mtime_ns = int(mp4_path.stat().st_mtime_ns)
        except OSError:
            return None
        thumb_dir = self.clips_root / ".thumbs"
        thumb_dir.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha1(f"{rel_str}|{mtime_ns}|v2".encode("utf-8")).hexdigest()[:20]
        cache_path = thumb_dir / f"{digest}_{tw}.jpg"
        if cache_path.is_file():
            try:
                data = cache_path.read_bytes()
                if len(data) > 200:
                    return data
            except OSError:
                pass
        if cache_only:
            return None
        frm = select_clip_thumbnail_frame(mp4_path)
        if frm is not None and frm.size > 0:
            fh, fw = frm.shape[:2]
            if fw > tw:
                th = max(2, int(round(fh * (tw / max(1, fw)))) // 2 * 2)
                frm = cv2.resize(frm, (tw, th), interpolation=cv2.INTER_AREA)
            ok_jpg, buf = cv2.imencode(".jpg", frm, [int(cv2.IMWRITE_JPEG_QUALITY), 84])
            if ok_jpg and len(buf) > 200:
                jpg_bytes = buf.tobytes()
                try:
                    tmp_j = thumb_dir / f".{digest}_{tw}.{os.getpid()}.tmp"
                    tmp_j.write_bytes(jpg_bytes)
                    tmp_j.replace(cache_path)
                except OSError:
                    pass
                return jpg_bytes
        ffmpeg_bin = getattr(self, "ffmpeg", None)
        if not ffmpeg_bin:
            return None
        for ss_arg in ("1.5", "0"):
            cmd = [
                ffmpeg_bin,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-ss",
                ss_arg,
                "-i",
                str(mp4_path),
                "-frames:v",
                "1",
                "-vf",
                f"scale={tw}:-2",
                "-q:v",
                "4",
                "-f",
                "image2pipe",
                "-vcodec",
                "mjpeg",
                "pipe:1",
            ]
            try:
                res = subprocess.run(cmd, capture_output=True, timeout=8)
                if res.returncode == 0 and res.stdout and len(res.stdout) > 200:
                    tmp_j = thumb_dir / f".{digest}_{tw}.{os.getpid()}.tmp"
                    tmp_j.write_bytes(res.stdout)
                    tmp_j.replace(cache_path)
                    return res.stdout
            except Exception:
                continue
        return None

    def _resolve_clip_candidates(
        self, lan_url: str = "", file_name: str = ""
    ) -> tuple[str, str, list[str], list[Path]]:
        raw_url = str(lan_url or "").strip()
        raw_fname = str(file_name or "").strip()
        if raw_fname and not self._is_valid_clip_filename(raw_fname):
            return raw_url, "", [], []

        rel_path = ""
        if "/clips/" in raw_url:
            rel_path = raw_url.split("/clips/", 1)[1].split("?", 1)[0].strip("/")
        elif raw_url and not raw_fname:
            return raw_url, "", [], []

        parts = [p for p in rel_path.split("/") if p] if rel_path else []
        if any(p in (".", "..") or any(ch in p for ch in ("*", "?", "[", "]", "\\", "\x00")) for p in parts):
            return raw_url, "", [], []

        if parts:
            cand_name = parts[-1]
            if not self._is_valid_clip_filename(cand_name):
                return raw_url, "", [], []
            if len(parts) >= 2 and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", parts[-2]):
                return raw_url, "", [], []
            target_name = cand_name
        else:
            target_name = raw_fname

        if not self._is_valid_clip_filename(target_name):
            return raw_url, "", parts, []

        candidates: list[Path] = []
        if len(parts) >= 2:
            candidates.append(self.clips_root / parts[-2] / target_name)
        elif self.clips_root.is_dir():
            try:
                with os.scandir(self.clips_root) as it:
                    for ent in it:
                        if not ent.is_dir(follow_symlinks=False):
                            continue
                        cand = Path(ent.path) / target_name
                        if cand.is_file():
                            candidates.append(cand)
                            break
            except OSError:
                pass
        return raw_url, target_name, parts, candidates

    def _find_clip_index_row(self, target_name: str) -> dict[str, Any] | None:
        if not target_name or not self.clips_index_path.exists():
            return None
        with self._clips_index_lock:
            lines = self.clips_index_path.read_text(encoding="utf-8").splitlines()
        for line in reversed(lines):
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue
            fname = str(obj.get("fileName") or "")
            lurl = str(obj.get("lanUrl") or "")
            if fname == target_name or lurl.endswith(f"/{target_name}"):
                return obj
        return None

    def _resolve_clip_file(self, lan_url: str = "", file_name: str = "") -> tuple[Path | None, str, int]:
        """Resolve an existing saved clip MP4 safely inside `clips_root`."""
        base_resolved = self.clips_root.resolve()
        _raw_url, target_name, _parts, candidates = self._resolve_clip_candidates(lan_url, file_name)
        if not target_name:
            return None, "Invalid clip filename", 400
        for cand in candidates:
            try:
                resolved = cand.resolve()
                resolved.relative_to(base_resolved)
            except Exception:
                continue
            if resolved.is_file():
                return resolved, "", 200
        return None, "Clip file not found", 404

    def _update_clip_index_row(self, target_name: str, rel_url: str, updated: dict[str, Any]) -> None:
        """Atomically update or insert a metadata row inside `clips/index.jsonl` and clear caches."""
        with self._clips_index_lock:
            lines: list[str] = []
            replaced = False
            if self.clips_index_path.exists():
                for line in self.clips_index_path.read_text(encoding="utf-8").splitlines():
                    if not line.strip():
                        continue
                    try:
                        obj = json.loads(line)
                    except Exception:
                        lines.append(line)
                        continue
                    fname = str(obj.get("fileName") or "")
                    lurl = str(obj.get("lanUrl") or "")
                    if fname == target_name or lurl == rel_url or lurl.endswith(f"/{target_name}"):
                        if not replaced:
                            lines.append(json.dumps({k: v for k, v in updated.items() if k != "thumb"}))
                            replaced = True
                        continue
                    lines.append(line)
            if not replaced:
                lines.append(json.dumps({k: v for k, v in updated.items() if k != "thumb"}))
            tmp_idx = self.clips_index_path.with_suffix(".jsonl.tmp")
            tmp_idx.write_text("\n".join(lines) + "\n", encoding="utf-8")
            tmp_idx.replace(self.clips_index_path)
            self._clips_cache_sig = None
            self._cal_cache_sig = None
            self._timeline_cache.clear()

    def set_clip_audio(
        self,
        lan_url: str = "",
        file_name: str = "",
        start_ms: int | None = None,
        end_ms: int | None = None,
        *,
        include_audio: bool = False,
    ) -> tuple[dict[str, Any], int]:
        """Losslessly strip or mux 14-day PowerConf S330 room audio on an existing saved MP4 clip."""
        target, err_msg, err_code = self._resolve_clip_file(lan_url, file_name)
        if target is None:
            return {"ok": False, "error": err_msg}, err_code

        idx_row = self._find_clip_index_row(target.name) or {}
        if start_ms is None and idx_row.get("startMs") is not None:
            start_ms = int(idx_row["startMs"])
        if end_ms is None and idx_row.get("endMs") is not None:
            end_ms = int(idx_row["endMs"])

        day_str = target.parent.name
        rel_url = f"/clips/{day_str}/{target.name}"
        tag = uuid.uuid4().hex[:8]
        tmp_out = target.with_name(f".{target.stem}.{tag}.mp4")
        tmp_aud: Path | None = None
        try:
            if not include_audio:
                cmd = [
                    self.ffmpeg,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-i",
                    str(target),
                    "-map",
                    "0:v:0",
                    "-c:v",
                    "copy",
                    "-an",
                    "-movflags",
                    "+faststart",
                    str(tmp_out),
                ]
                res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=45)
                if res.returncode != 0 or not tmp_out.is_file() or tmp_out.stat().st_size == 0:
                    return {"ok": False, "error": res.stderr.strip() or "Failed to strip audio"}, 500
                tmp_out.replace(target)
                aud_src = "none"
            else:
                if start_ms is None or end_ms is None or int(end_ms) <= int(start_ms):
                    return {"ok": False, "error": "Clip timestamps unavailable for audio mux"}, 400
                tmp_aud = target.with_name(f".aud_{target.stem}_{tag}.m4a")
                if not self.room_audio.extract_window_m4a(int(start_ms), int(end_ms), tmp_aud):
                    return {"ok": False, "error": "Room audio unavailable or expired (>14d)"}, 404
                cmd = [
                    self.ffmpeg,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-i",
                    str(target),
                    "-i",
                    str(tmp_aud),
                    "-map",
                    "0:v:0",
                    "-map",
                    "1:a:0",
                    "-c:v",
                    "copy",
                    "-c:a",
                    "copy",
                    "-shortest",
                    "-movflags",
                    "+faststart",
                    str(tmp_out),
                ]
                res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=45)
                if res.returncode != 0 or not tmp_out.is_file() or tmp_out.stat().st_size == 0:
                    return {"ok": False, "error": res.stderr.strip() or "Failed to mux room audio"}, 500
                tmp_out.replace(target)
                aud_src = "powerconf"
        finally:
            tmp_out.unlink(missing_ok=True)
            if tmp_aud is not None:
                tmp_aud.unlink(missing_ok=True)

        self._seg_audio_cache.pop(str(target), None)
        bytes_len = target.stat().st_size
        drive_info = self.mirror_clip_to_drive(target, day_str)
        updated = {
            **idx_row,
            "ok": True,
            "lanUrl": rel_url,
            "fileName": target.name,
            "bytes": bytes_len,
            "hasAudio": bool(include_audio),
            "audioSource": aud_src,
            **({"driveFileId": drive_info["driveFileId"]} if drive_info.get("driveFileId") else {}),
            **({"driveUrl": drive_info["driveUrl"]} if drive_info.get("driveUrl") else {}),
        }
        self._update_clip_index_row(target.name, rel_url, updated)
        aud_dur = self._probe_duration_sec(target)
        self._record_manual_trim_and_rebuild(
            target,
            idx_row,
            trim_end_sec=(float(aud_dur) if aud_dur is not None else None),
            orig_dur_sec=(float(aud_dur) if aud_dur is not None else None),
        )
        return updated, 200

    def _record_manual_trim_and_rebuild(
        self,
        target: Path,
        idx_row: dict[str, Any],
        *,
        trim_start_sec: float = 0.0,
        trim_end_sec: float | None = None,
        orig_dur_sec: float | None = None,
    ) -> None:
        """Log verified manual trim, promote to GT, and trigger debounced calibration rebuild."""
        try:
            ex_name_v = str(idx_row.get("exName") or "")
            ex_id_v = str(idx_row.get("exId") or "").strip() or (
                pc.normalize_slug(ex_name_v) if ex_name_v.strip() else ""
            )
            pc.record_manual_trim(
                self.root,
                file_name=target.name,
                clip_path=target,
                ex_id=ex_id_v,
                ex_name=ex_name_v,
                camera=str(idx_row.get("camera") or ""),
                logged_reps=idx_row.get("loggedReps"),
                trim_start_sec=trim_start_sec,
                trim_end_sec=trim_end_sec,
                orig_dur_sec=orig_dur_sec,
            )
            self._schedule_pose_calibration_rebuild()
        except Exception:
            pass

    def trim_clip(
        self,
        lan_url: str = "",
        file_name: str = "",
        *,
        start_sec: float = 0.0,
        end_sec: float | None = None,
    ) -> tuple[dict[str, Any], int]:
        """Permanently trim a saved MP4 clip, update timestamps/thumb, mirror to Drive & rewrite index.jsonl."""
        target, err_msg, err_code = self._resolve_clip_file(lan_url, file_name)
        if target is None:
            return {"ok": False, "error": err_msg}, err_code

        cap = cv2.VideoCapture(str(target))
        exact_dur = 0.0
        if cap.isOpened():
            try:
                fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
                nf = float(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0)
                if fps > 1.0 and nf > 0.0:
                    exact_dur = nf / fps
            finally:
                cap.release()
        if exact_dur <= 0.0:
            exact_dur = float(self._probe_duration_sec(target) or 0.0)

        s_sec = max(0.0, float(start_sec))
        e_sec = float(end_sec) if end_sec is not None else exact_dur
        if exact_dur > 0.0:
            e_sec = min(exact_dur, e_sec)
        if e_sec - s_sec < 0.5:
            return {"ok": False, "error": "Trim span must be at least 0.5s"}, 400

        idx_row = self._find_clip_index_row(target.name) or {}
        self._seg_audio_cache.pop(str(target), None)
        has_aud = self._segment_has_audio(target)
        day_str = target.parent.name
        rel_url = f"/clips/{day_str}/{target.name}"
        tag = uuid.uuid4().hex[:8]
        tmp_out = target.with_name(f".{target.stem}.trim.{tag}.mp4")
        dur_req = max(0.5, e_sec - s_sec)
        aud_args = (
            ["-map", "0:a:0", "-af", "aresample=async=1:first_pts=0,asetpts=PTS-STARTPTS", "-c:a", "aac", "-b:a", "128k"]
            if has_aud
            else ["-an"]
        )
        try:
            fg_sem = getattr(self, "_fg_encode_sem", None)
            enc_kw = {
                "capture_output": True,
                "text": True,
                "encoding": "utf-8",
                "errors": "replace",
                "timeout": 90,
                **_subprocess_priority_kwargs("above_normal"),
            }
            res: subprocess.CompletedProcess[str] | None = None
            for force_cpu in (False, True):
                enc_args, used_nvenc = build_h264_video_enc_args(self.ffmpeg, quality="best", force_cpu=force_cpu)
                cmd = [
                    self.ffmpeg,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-ss",
                    f"{s_sec:.3f}",
                    "-i",
                    str(target),
                    "-t",
                    f"{dur_req:.3f}",
                    "-map",
                    "0:v:0",
                    "-vf",
                    "setpts=PTS-STARTPTS",
                    *enc_args,
                    *aud_args,
                    "-movflags",
                    "+faststart",
                    str(tmp_out),
                ]
                if fg_sem is not None:
                    with fg_sem:
                        res = subprocess.run(cmd, **enc_kw)
                else:
                    res = subprocess.run(cmd, **enc_kw)
                if res.returncode == 0 and tmp_out.is_file() and tmp_out.stat().st_size > 0:
                    break
                if not used_nvenc:
                    break
                self.log.warning("NVENC trim failed, retrying on CPU: %s", res.stderr.strip()[:160])
                tmp_out.unlink(missing_ok=True)
            if res is None or res.returncode != 0 or not tmp_out.is_file() or tmp_out.stat().st_size == 0:
                return {"ok": False, "error": (res.stderr.strip() if res else "") or "Failed to trim clip"}, 500
            for _attempt in range(10):
                try:
                    tmp_out.replace(target)
                    break
                except PermissionError:
                    if _attempt == 9:
                        raise
                    time.sleep(0.3)
        finally:
            tmp_out.unlink(missing_ok=True)

        self._seg_audio_cache.pop(str(target), None)
        bytes_len = target.stat().st_size
        thumb = extract_video_thumb(target)
        actual_dur = self._probe_duration_sec(target) or max(1, int(round(dur_req)))
        orig_start_ms = idx_row.get("startMs")
        new_start_ms = int(orig_start_ms) + int(round(s_sec * 1000)) if orig_start_ms is not None else None
        new_end_ms = (new_start_ms + int(round(dur_req * 1000))) if new_start_ms is not None else None
        drive_info = self.mirror_clip_to_drive(target, day_str)
        updated: dict[str, Any] = {
            **idx_row,
            "ok": True,
            "lanUrl": rel_url,
            "fileName": target.name,
            "bytes": bytes_len,
            "durationSec": max(1, actual_dur),
            "thumb": thumb,
            "hasAudio": bool(has_aud),
            **({"startMs": new_start_ms} if new_start_ms is not None else {}),
            **({"endMs": new_end_ms} if new_end_ms is not None else {}),
            **({"driveFileId": drive_info["driveFileId"]} if drive_info.get("driveFileId") else {}),
            **({"driveUrl": drive_info["driveUrl"]} if drive_info.get("driveUrl") else {}),
        }
        self._update_clip_index_row(target.name, rel_url, updated)
        # Keep Legacy Vault manifest trim bounds synced when trimming a promoted legacy clip inward from phone
        if idx_row.get("legacyArchive") and idx_row.get("legacyClipId"):
            try:
                try:
                    from . import legacy_takeout_pull as _ltp
                except ImportError:
                    import legacy_takeout_pull as _ltp  # type: ignore
                leg_cid = str(idx_row["legacyClipId"])

                def _sync_leg_trim(disk_doc: dict[str, Any]) -> None:
                    c_m = disk_doc.get("clips", {}).get(leg_cid)
                    if not c_m:
                        return
                    base_s = float(
                        c_m["final_start_sec"]
                        if c_m.get("final_start_sec") is not None
                        else (c_m["trim_start_sec"] if c_m.get("trim_start_sec") is not None else (c_m.get("start_sec") or 0.0))
                    )
                    dur_raw = float(c_m.get("duration_sec") or 0.0)
                    ns = max(0.0, base_s + s_sec)
                    ne = ns + float(actual_dur)
                    if dur_raw > 0.0:
                        ne = min(dur_raw, ne)
                    c_m["final_start_sec"] = round(ns, 3)
                    c_m["final_end_sec"] = round(ne, 3)
                    c_m["trim_start_sec"] = round(ns, 3)
                    c_m["trim_end_sec"] = round(ne, 3)
                    c_m["trimmed_duration_sec"] = round(float(actual_dur), 3)
                    c_m["trimmed_bytes"] = bytes_len
                    t_rel = c_m.get("trimmed_rel")
                    if t_rel:
                        t_dst = _ltp.DEFAULT_LEGACY_ROOT / str(t_rel)
                        if t_dst.parent.exists():
                            shutil.copy2(target, t_dst)

                _ltp.update_manifest_atomic(_sync_leg_trim, _ltp.DEFAULT_LEGACY_ROOT)
            except Exception:
                pass
        self._record_manual_trim_and_rebuild(
            target,
            idx_row,
            trim_start_sec=0.0,
            trim_end_sec=float(actual_dur),
            orig_dur_sec=float(actual_dur),
        )
        self._schedule_clip_analytics_bg(target, day_str)
        return updated, 200

    def recut_clip_from_tape(
        self,
        *,
        lan_url: str = "",
        file_name: str = "",
        session_id: str = "",
        camera_name: str = "",
        new_start_ms: int,
        new_end_ms: int,
    ) -> tuple[dict[str, Any], int]:
        """Re-cut an existing saved MP4 in place from raw DVR tape to restore cut-off start/end."""
        target, err_msg, err_code = self._resolve_clip_file(lan_url, file_name)
        if target is None:
            return {"ok": False, "error": err_msg}, err_code

        s_ms = int(new_start_ms)
        e_ms = int(new_end_ms)
        requested_dur = (e_ms - s_ms) / 1000.0
        if s_ms <= 0 or e_ms <= s_ms or requested_dur < 2.0 or requested_dur > 180.0:
            return {"ok": False, "error": f"Invalid recut window ({requested_dur:.2f}s)"}, 400

        with self._recut_locks_guard:
            r_lock = self._recut_locks.get(target.name)
            if r_lock is None:
                r_lock = threading.Lock()
                self._recut_locks[target.name] = r_lock

        with r_lock:
            idx_row = self._find_clip_index_row(target.name) or {}
            cam_name = str(camera_name or "").strip() or str(idx_row.get("camera") or "Rack Cam")
            cam_cfg = self._find_camera(cam_name)
            if cam_cfg is None:
                return {"ok": False, "error": f"Camera not found: {cam_name}"}, 404

            def _covers(s_list: list[Any]) -> bool:
                return (
                    bool(s_list)
                    and int(s_list[0].start_ms) <= s_ms + 3000
                    and int(s_list[-1].end_ms) >= e_ms - 3000
                )

            segs = self.find_segments(cam_cfg.name, session_id, s_ms, e_ms, source_filter="all")
            if not _covers(segs):
                day_sid = f"__day__:{datetime.fromtimestamp(s_ms / 1000.0).strftime('%Y-%m-%d')}"
                segs2 = self.find_segments(cam_cfg.name, day_sid, s_ms, e_ms, source_filter="all")
                if _covers(segs2):
                    segs = segs2
            if not _covers(segs):
                return {
                    "ok": False,
                    "skipped": True,
                    "error": "Raw DVR tape unavailable or incomplete for extended window",
                }, 404

            day_str = target.parent.name
            rel_url = f"/clips/{day_str}/{target.name}"
            tag = uuid.uuid4().hex[:8]
            tmp_out = target.with_name(f".{target.stem}.recut.{tag}.mp4")
            tmp_aud: Path | None = None
            include_audio = bool(idx_row.get("hasAudio", True))
            has_aud = False
            use_emb_aud = False
            inline_deflicker = requested_dur <= 45.0

            with self._fg_cuts_cond:
                self._active_fg_cuts += 1
            try:
                if include_audio:
                    if self._segment_has_audio(segs[0].path):
                        use_emb_aud = True
                        has_aud = True
                    else:
                        tmp_aud = target.with_name(f".aud_{target.stem}.recut.{tag}.m4a")
                        has_aud = self.room_audio.extract_window_m4a(s_ms, e_ms, tmp_aud)
                        if not has_aud:
                            tmp_aud.unlink(missing_ok=True)
                            tmp_aud = None
                if not self._encode_segments_mp4(
                    segs,
                    cam_cfg,
                    s_ms,
                    e_ms,
                    tmp_out,
                    include_audio=has_aud,
                    audio_path=tmp_aud,
                    use_embedded_audio=use_emb_aud,
                    fast_defish=False,
                    deflicker=inline_deflicker,
                ):
                    return {"ok": False, "error": "Failed to re-cut clip from raw DVR tape"}, 500
                if not tmp_out.is_file() or tmp_out.stat().st_size == 0:
                    return {"ok": False, "error": "Re-cut output file was empty"}, 500

                # Probe exact duration before touching original clip
                actual_dur_f = 0.0
                cap = cv2.VideoCapture(str(tmp_out))
                if cap.isOpened():
                    try:
                        fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
                        nf = float(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0)
                        if fps > 1.0 and nf > 0.0:
                            actual_dur_f = nf / fps
                    finally:
                        cap.release()
                if actual_dur_f <= 0.0:
                    actual_dur_f = float(self._probe_duration_sec(tmp_out) or 0.0)
                if actual_dur_f < max(1.5, requested_dur * 0.75):
                    return {
                        "ok": False,
                        "error": f"Re-cut duration too short ({actual_dur_f:.2f}s vs {requested_dur:.2f}s)",
                    }, 500

                for _attempt in range(10):
                    try:
                        tmp_out.replace(target)
                        break
                    except PermissionError:
                        if _attempt == 9:
                            raise
                        time.sleep(0.3)
            finally:
                with self._fg_cuts_cond:
                    self._active_fg_cuts = max(0, self._active_fg_cuts - 1)
                    self._fg_cuts_cond.notify_all()
                tmp_out.unlink(missing_ok=True)
                if tmp_aud is not None:
                    tmp_aud.unlink(missing_ok=True)

            self._seg_audio_cache.pop(str(target), None)
            bytes_len = target.stat().st_size
            thumb = extract_video_thumb(target)
            updated: dict[str, Any] = {
                **idx_row,
                "ok": True,
                "lanUrl": rel_url,
                "fileName": target.name,
                "bytes": bytes_len,
                "durationSec": max(1, int(round(actual_dur_f))),
                "thumb": thumb,
                "hasAudio": bool(has_aud),
                "audioSource": "powerconf" if has_aud else "none",
                "startMs": s_ms,
                "endMs": e_ms,
            }
            self._update_clip_index_row(target.name, rel_url, updated)
            threading.Thread(
                target=self._postprocess_clip_bg,
                args=(target, day_str),
                kwargs={"skip_deflicker": inline_deflicker},
                name="armory-clip-recut-post",
                daemon=True,
            ).start()
            return {
                "ok": True,
                "lanUrl": rel_url,
                "fileName": target.name,
                "newStartMs": s_ms,
                "newEndMs": e_ms,
                "newDurSec": round(float(actual_dur_f), 2),
                "bytes": bytes_len,
            }, 200

    @staticmethod
    def _detect_motion_bounds_fallback(video_path: Path, dur: float) -> tuple[float, float] | None:
        """Lightweight frame-diff activity span detector used if pose/bar trackers find no reps."""
        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            return None
        try:
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
            step = max(1, int(round(fps / 2.5)))
            samples: list[tuple[float, float]] = []
            prev_gray: np.ndarray | None = None
            fi = 0
            while True:
                ok = cap.grab()
                if not ok:
                    break
                if fi % step == 0:
                    ok2, fr = cap.retrieve()
                    if ok2 and fr is not None:
                        small = cv2.resize(cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY), (160, 90))
                        t_s = fi / max(1.0, fps)
                        if prev_gray is not None:
                            diff = float(np.mean(np.abs(small.astype(np.float32) - prev_gray.astype(np.float32))))
                            samples.append((t_s, diff))
                        prev_gray = small
                fi += 1
        finally:
            cap.release()
        if len(samples) < 4:
            return None
        diffs = np.array([d for _, d in samples], dtype=np.float32)
        peak = float(np.max(diffs))
        if peak < 1.5:
            return None
        base = float(np.percentile(diffs, 20))
        thr = max(base + 1.5, base + (peak - base) * 0.25)
        active = [t for t, d in samples if d >= thr]
        if not active:
            return None
        return float(active[0]), float(active[-1])

    def auto_trim_clip(
        self,
        lan_url: str = "",
        file_name: str = "",
        *,
        camera: str = "",
        equip: str = "",
        ex_name: str = "",
    ) -> tuple[dict[str, Any], int]:
        """Detect exact active lift `[startSec, endSec]` inside a saved MP4 (non-destructive suggestion)."""
        target, err_msg, err_code = self._resolve_clip_file(lan_url, file_name)
        if target is None:
            return {"ok": False, "error": err_msg}, err_code

        dur = 0.0
        cap = cv2.VideoCapture(str(target))
        if cap.isOpened():
            try:
                fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
                nf = float(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0)
                if fps > 1.0 and nf > 0.0:
                    dur = nf / fps
            finally:
                cap.release()
        if dur <= 0.0:
            dur = float(self._probe_duration_sec(target) or 0.0)
        if dur <= 1.5:
            return {
                "ok": True,
                "trimmed": False,
                "startSec": 0.0,
                "endSec": round(max(0.0, dur), 2),
                "durationSec": round(max(0.0, dur), 2),
                "method": "too_short",
            }, 200

        idx_row = self._find_clip_index_row(target.name) or {}
        cam_name = (camera or str(idx_row.get("camera") or "")).strip()
        ex_label = (ex_name or str(idx_row.get("exName") or "")).strip()
        cal_prof = self.get_pose_profile(
            ex_id=str(idx_row.get("exId") or ""),
            ex_name=ex_label,
            camera=cam_name,
        )

        raw_span: tuple[float, float] | None = None
        method = "none"
        rep_count: float | None = None

        station = self._map_smart_station(cam_name, equip=equip, ex_name=ex_label)
        is_situp_trim = (
            station == "leg_machine"
            or "leg machine" in cam_name.lower()
            or any(w in ex_label.lower() for w in ("sit up", "sit-up", "situp", "crunch"))
        )
        if is_situp_trim:
            try:
                sblk = detect_situp_pose_bounds(target, cal_profile=cal_prof)
                if sblk and float(sblk.get("endSec", 0.0)) - float(sblk.get("startSec", 0.0)) >= 2.0:
                    raw_span = (float(sblk["startSec"]), float(sblk["endSec"]))
                    method = "pose_situp"
                    if sblk.get("repCount") is not None:
                        rep_count = float(sblk["repCount"])
            except Exception as exc:
                self.log.debug("auto_trim situp detect failed: %s", exc)

        if raw_span is None and station and station != "leg_machine":
            try:
                cands = detect_station_sets_for_video(target, station, min_reps=1.5, use_nvdec=True)
                valid_cands = [c for c in (cands or []) if float(c.get("durationSec") or 0.0) >= 2.0]
                if valid_cands:
                    best = max(valid_cands, key=lambda c: float(c.get("durationSec") or 0.0))
                    raw_span = (float(best["startSec"]), float(best["endSec"]))
                    method = f"station:{station}"
                    if best.get("repCount") is not None:
                        rep_count = float(best["repCount"])
            except Exception as exc:
                self.log.debug("auto_trim station detect failed: %s", exc)

        if raw_span is None:
            try:
                blk = detect_lift_bounds_in_video(target, sample_hz=2.5, cal_profile=cal_prof)
                if blk and float(blk.get("endSec", 0.0)) - float(blk.get("startSec", 0.0)) >= 2.0:
                    raw_span = (float(blk["startSec"]), float(blk["endSec"]))
                    method = "pose_v2"
            except Exception as exc:
                self.log.debug("auto_trim pose detect failed: %s", exc)

        if raw_span is None:
            mot = self._detect_motion_bounds_fallback(target, dur)
            if mot and (mot[1] - mot[0]) >= 1.5:
                raw_span = mot
                method = "motion"

        if raw_span is None:
            return {
                "ok": True,
                "trimmed": False,
                "startSec": 0.0,
                "endSec": round(dur, 2),
                "durationSec": round(dur, 2),
                "method": "no_bounds",
            }, 200

        pre_pad = 2.0 if "deadlift" in ex_label.lower() else 1.2
        s_out = max(0.0, round(raw_span[0] - pre_pad, 2))
        e_out = min(round(dur, 2), round(raw_span[1] + 1.2, 2))
        if e_out - s_out < 1.5 or (dur - (e_out - s_out)) < 1.0:
            return {
                "ok": True,
                "trimmed": False,
                "startSec": 0.0,
                "endSec": round(dur, 2),
                "durationSec": round(dur, 2),
                "method": "already_tight",
                **({"repCount": rep_count} if rep_count is not None else {}),
            }, 200

        return {
            "ok": True,
            "trimmed": True,
            "startSec": s_out,
            "endSec": e_out,
            "durationSec": round(dur, 2),
            "method": method,
            **({"repCount": rep_count} if rep_count is not None else {}),
        }, 200

    @staticmethod
    def _extrema_to_rep_dicts(
        ext: Sequence[tuple[int, float, str]],
        times: Any,
        base_start: float,
        base_end: float,
    ) -> list[dict[str, Any]]:
        if not ext or len(ext) < 3:
            return []
        reps: list[dict[str, Any]] = []
        for k in range(0, len(ext) - 2, 2):
            t0 = round(float(times[ext[k][0]]), 2)
            tm = round(float(times[ext[k + 1][0]]), 2)
            t1 = round(float(times[ext[k + 2][0]]), 2)
            if t1 <= t0 + 0.15:
                continue
            if t1 < base_start - 0.5 or t0 > base_end + 0.5:
                continue
            v0 = float(ext[k][1])
            vm = float(ext[k + 1][1])
            v1 = float(ext[k + 2][1])
            amp1 = abs(vm - v0)
            amp2 = abs(v1 - vm)
            amp = round(0.5 * (amp1 + amp2), 3)
            amp_sym = round(min(amp1, amp2) / max(amp1, amp2, 1e-6), 3)
            half_ratio = round((tm - t0) / max(0.05, t1 - t0), 3)
            reps.append({
                "num": len(reps) + 1,
                "startSec": max(base_start, t0),
                "midSec": max(base_start, min(base_end, tm)),
                "endSec": min(base_end, t1),
                "durSec": round(min(base_end, t1) - max(base_start, t0), 2),
                "amp": amp,
                "ampSym": amp_sym,
                "halfRatio": half_ratio,
            })
        return reps

    @staticmethod
    def _pick_grooved_rep_start(
        reps: Sequence[dict[str, Any]],
        k: int,
        *,
        is_unilateral: bool = False,
    ) -> int:
        """Choose the most consistent, grooved k-rep starting index (skipping pauses, outliers, and foot switches)."""
        n = len(reps)
        if n <= k or k <= 0:
            return 0
        core = list(reps[1:-1]) if n >= 4 else list(reps)
        durs = [max(0.1, float(r.get("durSec") or 0.0)) for r in core]
        med_dur = float(np.median(durs)) if durs else 1.5
        amps = [float(r.get("amp") or 0.0) for r in core]
        has_amp = any(a > 1e-6 for a in amps)
        med_amp = float(np.median([a for a in amps if a > 1e-6])) if has_amp else 0.0
        ratios = [float(r.get("halfRatio") if r.get("halfRatio") is not None else 0.5) for r in core]
        med_ratio = float(np.median(ratios)) if ratios else 0.5

        outliers: list[bool] = []
        for r in reps:
            dur = float(r.get("durSec") or 0.0)
            amp = float(r.get("amp") or 0.0)
            bad_dur = (dur > max(med_dur * 1.55, med_dur + 1.2)) or (dur < med_dur * 0.45)
            bad_amp = bool(med_amp > 1e-6 and amp > 0.0 and amp < med_amp * 0.55)
            outliers.append(bad_dur or bad_amp)

        switch_idx: int | None = None
        if is_unilateral and n >= 6:
            lo = max(1, n // 3)
            hi = min(n - 2, (2 * n) // 3)
            best_sw_score = 0.0
            for j in range(lo, hi + 1):
                gap_prev = max(0.0, float(reps[j]["startSec"]) - float(reps[j - 1]["endSec"]))
                dur_j = float(reps[j].get("durSec") or 0.0)
                sw_score = (dur_j / max(0.25, med_dur)) + (gap_prev / max(0.25, med_dur))
                if (outliers[j] or gap_prev > 1.2) and sw_score > best_sw_score:
                    best_sw_score = sw_score
                    switch_idx = j
            if switch_idx is None:
                switch_idx = n // 2

        def _score_window(win_k: int) -> tuple[int, float, bool]:
            target_mid = (
                max(0, (switch_idx - win_k) // 2)
                if (is_unilateral and switch_idx is not None and switch_idx >= win_k)
                else max(0, (n - win_k) // 2)
            )
            best_i = target_mid
            best_cost = float("inf")
            best_clean = False
            for i in range(0, n - win_k + 1):
                win = reps[i : i + win_k]
                out_cnt = sum(1 for j in range(i, i + win_k) if outliers[j])
                cost = 10.0 * float(out_cnt)
                sw_hit = False
                if is_unilateral and switch_idx is not None:
                    crosses_gap = any(
                        (float(reps[j]["startSec"]) - float(reps[j - 1]["endSec"])) > 1.0
                        for j in range(i + 1, i + win_k)
                    )
                    if (i <= switch_idx <= i + win_k - 1) or crosses_gap:
                        cost += 8.0
                        sw_hit = True

                w_durs = [max(0.1, float(r.get("durSec") or 0.0)) for r in win]
                w_amps = [float(r.get("amp") or 0.0) for r in win]
                w_rats = [float(r.get("halfRatio") if r.get("halfRatio") is not None else 0.5) for r in win]
                cost += sum(abs(d - med_dur) / max(0.35, med_dur) for d in w_durs) / win_k
                if med_amp > 1e-6 and all(a > 0.0 for a in w_amps):
                    cost += 0.6 * (sum(abs(a - med_amp) / med_amp for a in w_amps) / win_k)
                cost += 0.8 * (sum(abs(rt - med_ratio) for rt in w_rats) / win_k)

                if win_k >= 2:
                    mean_wd = sum(w_durs) / win_k
                    std_wd = math.sqrt(sum((d - mean_wd) ** 2 for d in w_durs) / win_k)
                    cost += 1.2 * (std_wd / max(0.35, mean_wd))
                    if med_amp > 1e-6 and all(a > 0.0 for a in w_amps):
                        mean_wa = sum(w_amps) / win_k
                        std_wa = math.sqrt(sum((a - mean_wa) ** 2 for a in w_amps) / win_k)
                        cost += 0.6 * (std_wa / max(1e-3, mean_wa))
                    cost += 2.5 * sum(
                        max(0.0, float(reps[j]["startSec"]) - float(reps[j - 1]["endSec"]) - 0.6)
                        for j in range(i + 1, i + win_k)
                    )
                elif n >= 4:
                    if i == 0 or i == n - 1:
                        cost += 0.15
                    nbrs = [j for j in (i - 1, i + 1) if 0 <= j < n]
                    nbr_err = sum(abs(float(reps[j].get("durSec") or 0.0) - med_dur) / max(0.35, med_dur) for j in nbrs) / len(nbrs)
                    cost += 0.25 * nbr_err

                cost += 0.02 * (abs(i - target_mid) / max(1, n))
                if cost < best_cost - 1e-9:
                    best_cost = cost
                    best_i = i
                    best_clean = (out_cnt == 0) and (not sw_hit)
            return best_i, best_cost, best_clean

        if k in (1, 2) and n >= 3:
            s3, _c3, clean3 = _score_window(3)
            if clean3:
                return s3 if k == 2 else s3 + 1

        return _score_window(k)[0]

    @staticmethod
    def _build_rep_slice(
        reps: list[dict[str, Any]],
        i0: int,
        i1: int,
        base_start: float,
        base_end: float,
        *,
        pre_pad: float = 0.5,
        post_pad: float = 0.60,
    ) -> dict[str, Any]:
        n = len(reps)
        i0 = max(0, min(n - 1, i0))
        i1 = max(i0, min(n - 1, i1))
        eff_pre_pad = (
            min(pre_pad, 0.25)
            if (i0 > 0 and (float(reps[i0]["startSec"]) - float(reps[i0 - 1]["endSec"])) < 0.15)
            else pre_pad
        )
        s = max(base_start, round(float(reps[i0]["startSec"]) - eff_pre_pad, 2))
        e = min(base_end, round(float(reps[i1]["endSec"]) + post_pad, 2))
        if e <= s + 0.25:
            e = min(base_end, round(s + 1.0, 2))
        durs = [float(r["durSec"]) for r in reps[i0 : i1 + 1] if float(r.get("durSec") or 0) > 0]
        avg_rep = round(sum(durs) / len(durs), 1) if durs else None
        cadence_score: int | None = None
        if len(durs) >= 2:
            mean_d = sum(durs) / len(durs)
            if mean_d > 0.05:
                std_d = math.sqrt(sum((d - mean_d) ** 2 for d in durs) / len(durs))
                cadence_score = max(0, min(100, int(round(100.0 * (1.0 - (std_d / mean_d))))))
        return {
            "startIdx": i0,
            "endIdx": i1,
            "startSec": s,
            "endSec": e,
            "durSec": round(e - s, 2),
            "avgRepSec": avg_rep,
            "cadenceScore": cadence_score,
            "label": f"Rep {i0 + 1} of {n}" if i0 == i1 else f"Reps {i0 + 1}\u2013{i1 + 1} of {n}",
        }

    def _analyze_clip_rep_windows(self, item: dict[str, Any], rep_count: int) -> dict[str, Any]:
        key = str(item.get("key") or "").strip()
        lan_url = str(item.get("lanUrl") or "").strip()
        file_name = str(item.get("fileName") or "").strip()
        ex_name = str(item.get("exName") or "").strip()
        ex_id = str(item.get("exId") or "").strip()
        camera = str(item.get("camera") or "").strip()
        ex_type = str(item.get("exType") or "").strip().lower()

        logged_reps: float | None = None
        raw_lr = item.get("loggedReps")
        if raw_lr is not None and raw_lr != "":
            try:
                lv = float(raw_lr)
                if math.isfinite(lv) and lv > 0:
                    logged_reps = lv
            except (TypeError, ValueError):
                pass

        def _opt_f(v: Any) -> float | None:
            if v is None or v == "":
                return None
            try:
                fv = float(v)
                return fv if math.isfinite(fv) and fv >= 0.0 else None
            except (TypeError, ValueError):
                return None

        src, err_msg, _code = self._resolve_clip_file(lan_url, file_name)
        if src is None or not src.is_file():
            return {"ok": False, "key": key, "error": err_msg or "Clip not found"}

        dur = float(self._probe_duration_sec(src) or 0.0)
        if dur <= 0.1:
            cap_p = cv2.VideoCapture(str(src))
            if cap_p.isOpened():
                try:
                    fps_p = float(cap_p.get(cv2.CAP_PROP_FPS) or 24.0)
                    nfr_p = int(cap_p.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
                    if fps_p > 0 and nfr_p > 0:
                        dur = nfr_p / fps_p
                finally:
                    cap_p.release()
        dur = max(1.0, round(dur, 2))

        t_s_raw = _opt_f(item.get("trimStartSec")) or 0.0
        t_e_raw = _opt_f(item.get("trimEndSec"))
        base_start = max(0.0, min(dur - 0.5, round(t_s_raw, 2)))
        base_end = (
            min(dur, round(t_e_raw, 2))
            if (t_e_raw is not None and t_e_raw > base_start + 0.5)
            else dur
        )
        eff_dur = round(max(0.5, base_end - base_start), 2)

        st = src.stat()
        cache_key = (
            str(src.resolve()),
            st.st_mtime_ns,
            st.st_size,
            int(rep_count),
            logged_reps,
            ex_type,
            round(base_start, 2),
            round(base_end, 2),
        )
        with self._rep_window_lock:
            cached = self._rep_window_cache.get(cache_key)
        if cached is not None:
            return {**cached, "key": key, "cached": True}

        idx_row = self._find_clip_index_row(src.name) or {}
        cam_name = (camera or str(idx_row.get("camera") or "")).strip()
        ex_label = (ex_name or str(idx_row.get("exName") or "")).strip()
        resolved_ex_id = (ex_id or str(idx_row.get("exId") or "")).strip()
        cal_prof = self.get_pose_profile(ex_id=resolved_ex_id, ex_name=ex_label, camera=cam_name)

        ex_low = ex_label.lower()
        is_hold = ex_type == "time" or any(w in ex_low for w in ("isometric", "hold", "plank"))
        full_preset = {
            "startSec": base_start,
            "endSec": base_end,
            "durSec": eff_dur,
            "label": "Full clip",
        }

        result: dict[str, Any]
        if is_hold:
            w_dur = round(min(8.0, eff_dur), 2)
            mid = base_start + eff_dur * 0.5
            s_w = max(base_start, round(mid - w_dur * 0.5, 2))
            e_w = min(base_end, round(s_w + w_dur, 2))
            hold_slice = {
                "startSec": s_w,
                "endSec": e_w,
                "durSec": round(e_w - s_w, 2),
                "label": f"{int(round(e_w - s_w))}s hold peek",
            }
            result = {
                "ok": True,
                "clipDurSec": dur,
                "baseStartSec": base_start,
                "baseEndSec": base_end,
                "mode": "hold",
                "method": "hold_center",
                "totalReps": 0,
                "reps": [],
                "presets": {"full": full_preset},
                "suggested": hold_slice,
                "isEstimate": False,
            }
        elif (logged_reps is not None and 1.0 <= logged_reps <= float(rep_count)) or eff_dur <= 9.0:
            result = {
                "ok": True,
                "clipDurSec": dur,
                "baseStartSec": base_start,
                "baseEndSec": base_end,
                "mode": "full",
                "method": "short_set",
                "totalReps": int(round(logged_reps)) if logged_reps else 0,
                "reps": [],
                "presets": {"full": full_preset},
                "suggested": full_preset,
                "isEstimate": False,
            }
        else:
            reps: list[dict[str, Any]] = []
            method = "none"
            station = self._map_smart_station(cam_name, ex_name=ex_label)
            is_situp = (
                station == "leg_machine"
                or "leg machine" in cam_name.lower()
                or any(w in ex_low for w in ("sit up", "sit-up", "situp", "crunch"))
            )
            is_unilat = any(
                k in f"{resolved_ex_id} {ex_label}".lower()
                for k in ("bulgarian", "split-squat", "split squat", "single-arm", "single-leg", "one-arm", "lunge")
            )

            # Fast path: reuse precomputed `<clip>.analytics.json` sidecar (0s video decode!)
            try:
                sidecar_an = ca.load_clip_analytics(src, verify_fresh=True)
                if sidecar_an and sidecar_an.get("mode") == "reps" and isinstance(sidecar_an.get("reps"), list):
                    sc_reps: list[dict[str, Any]] = []
                    for r_raw in sidecar_an["reps"]:
                        if not isinstance(r_raw, dict):
                            continue
                        r_s = float(r_raw.get("startSec") or 0.0)
                        r_m = float(r_raw.get("turnSec") or r_raw.get("midSec") or r_s)
                        r_e = float(r_raw.get("endSec") or r_s)
                        if r_e <= r_s + 0.15 or r_e < base_start - 0.5 or r_s > base_end + 0.5:
                            continue
                        cs = max(base_start, round(r_s, 2))
                        cm = max(base_start, min(base_end, round(r_m, 2)))
                        ce = min(base_end, round(r_e, 2))
                        sc_reps.append({
                            "num": len(sc_reps) + 1,
                            "startSec": cs,
                            "midSec": cm,
                            "endSec": ce,
                            "durSec": round(float(r_raw.get("durSec") or (ce - cs)), 2),
                            "amp": float(r_raw.get("amp") or 0.0),
                            "ampSym": float(r_raw.get("ampSym") or 1.0),
                            "halfRatio": float(r_raw.get("halfRatio") if r_raw.get("halfRatio") is not None else 0.5),
                        })
                    if len(sc_reps) >= 2:
                        reps = sc_reps
                        method = f"sidecar:{sidecar_an.get('method') or 'analytics'}"
            except Exception as exc:
                self.log.debug("suggest_rep_windows sidecar read failed: %s", exc)

            def _read_pose_frames(sample_hz: float) -> tuple[list[Any], np.ndarray]:
                cap = cv2.VideoCapture(str(src))
                if not cap.isOpened():
                    return [], np.array([], dtype=np.float64)
                frames_t: list[tuple[float, np.ndarray]] = []
                try:
                    fps = float(cap.get(cv2.CAP_PROP_FPS) or 24.0)
                    if fps <= 1.0 or fps > 120.0:
                        fps = 24.0
                    step = max(1, int(round(fps / max(1.0, sample_hz))))
                    fi = 0
                    while True:
                        ok = cap.grab()
                        if not ok:
                            break
                        if fi % step == 0:
                            ok2, fr = cap.retrieve()
                            if ok2 and fr is not None:
                                frames_t.append((fi / fps, fr))
                        fi += 1
                finally:
                    cap.release()
                if not frames_t:
                    return [], np.array([], dtype=np.float64)
                pf = ld.extract_pose_frames(frames_t, imgsz=480, cal_profile=cal_prof)
                times = np.array([f.t for f in pf], dtype=np.float64)
                return pf, times

            if not reps and is_situp:
                try:
                    pf, times = _read_pose_frames(5.0)
                    pres = [f for f in pf if f.present]
                    if len(pres) >= 8:
                        p_times = np.array([f.t for f in pres], dtype=np.float64)
                        sh_sm = ld._binomial_smooth(
                            np.interp(times, p_times, [f.sh_y for f in pres]) if len(pres) < len(pf) else np.array([f.sh_y for f in pres], dtype=np.float64)
                        )
                        ext = ld._zigzag_extrema(sh_sm, times, 0.048, min_half_sec=0.35, max_half_sec=3.0)
                        amps = [abs(ext[k][1] - ext[k - 1][1]) for k in range(1, len(ext))]
                        if amps:
                            ap = max(0.048, 0.42 * float(np.median(amps)))
                            ext2 = ld._zigzag_extrema(sh_sm, times, ap, min_half_sec=0.35, max_half_sec=3.0)
                            if len(ext2) >= 5:
                                ext = ext2
                        targets = ld._target_rep_candidates(logged_reps, is_unilateral=False)
                        if targets:
                            ext = ld._prune_edge_extrema_to_target(ext, times, targets)
                        c_reps = self._extrema_to_rep_dicts(ext, times, base_start, base_end)
                        if len(c_reps) >= 2:
                            reps = c_reps
                            method = "pose_situp"
                except Exception as exc:
                    self.log.debug("suggest_rep_windows situp failed: %s", exc)
            if not reps and station in ("rack_barbell", "smith_bar"):
                try:
                    trk = bt.extract_equipment_track(src, station, use_nvdec=True)
                    if trk and trk.get("extrema"):
                        ext = list(trk["extrema"])
                        times = trk["times"]
                        targets = ld._target_rep_candidates(logged_reps, is_unilateral=is_unilat)
                        if targets:
                            ext = ld._prune_edge_extrema_to_target(ext, times, targets)
                        c_reps = self._extrema_to_rep_dicts(ext, times, base_start, base_end)
                        if len(c_reps) >= 2:
                            reps = c_reps
                            method = f"bar_tracker:{station}"
                except Exception as exc:
                    self.log.debug("suggest_rep_windows bar_tracker failed: %s", exc)

            if not reps:
                try:
                    pf, times = _read_pose_frames(4.0)
                    if pf:
                        cyc = ld._detect_rep_cycles(
                            pf,
                            0,
                            len(pf) - 1,
                            expected_reps=logged_reps,
                            is_unilateral=is_unilat,
                            cal_profile=cal_prof,
                        )
                        if cyc and cyc.get("extremaLocal"):
                            c_reps = self._extrema_to_rep_dicts(cyc["extremaLocal"], times, base_start, base_end)
                            if len(c_reps) >= 2:
                                reps = c_reps
                                method = f"pose_v2:{cyc.get('channel') or 'pose'}"
                except Exception as exc:
                    self.log.debug("suggest_rep_windows pose_v2 failed: %s", exc)

            if len(reps) >= 2:
                n = len(reps)
                k = min(rep_count, n)
                mid0 = self._pick_grooved_rep_start(reps, k, is_unilateral=is_unilat)
                first_s = self._build_rep_slice(reps, 0, k - 1, base_start, base_end)
                middle_s = self._build_rep_slice(reps, mid0, mid0 + k - 1, base_start, base_end)
                last_s = self._build_rep_slice(reps, n - k, n - 1, base_start, base_end)
                presets = {
                    "first": first_s,
                    "middle": middle_s,
                    "last": last_s,
                    "full": full_preset,
                }
                result = {
                    "ok": True,
                    "clipDurSec": dur,
                    "baseStartSec": base_start,
                    "baseEndSec": base_end,
                    "mode": "full" if n <= rep_count else "reps",
                    "method": method,
                    "totalReps": n,
                    "reps": reps,
                    "presets": presets,
                    "suggested": full_preset if n <= rep_count else middle_s,
                    "isEstimate": False,
                }
            else:
                target_est = {1: 3.5, 2: 6.0, 3: 8.5}.get(rep_count, min(12.0, round(rep_count * 2.8, 1)))
                w_dur = round(min(target_est, eff_dur), 2)
                mid = base_start + eff_dur * 0.5
                s_w = max(base_start, round(mid - w_dur * 0.5, 2))
                e_w = min(base_end, round(s_w + w_dur, 2))
                est_slice = {
                    "startSec": s_w,
                    "endSec": e_w,
                    "durSec": round(e_w - s_w, 2),
                    "label": f"Auto estimate · {int(round(e_w - s_w))}s",
                }
                result = {
                    "ok": True,
                    "clipDurSec": dur,
                    "baseStartSec": base_start,
                    "baseEndSec": base_end,
                    "mode": "estimate",
                    "method": "center_fallback",
                    "totalReps": 0,
                    "reps": [],
                    "presets": {"full": full_preset},
                    "suggested": est_slice,
                    "isEstimate": True,
                }

        with self._rep_window_lock:
            if len(self._rep_window_cache) >= 128:
                oldest_k = next(iter(self._rep_window_cache))
                self._rep_window_cache.pop(oldest_k, None)
            self._rep_window_cache[cache_key] = dict(result)
        return {**result, "key": key, "cached": False}

    def suggest_rep_windows(self, body: dict[str, Any]) -> tuple[dict[str, Any], int]:
        """Suggest lean 3-rep peek windows for selected share clips without mutating stored masters."""
        raw_items = body.get("items")
        if not isinstance(raw_items, list) or not raw_items:
            return {"ok": False, "error": "Provide at least one clip"}, 400
        try:
            rep_count = max(1, min(6, int(body.get("repCount") or 3)))
        except (TypeError, ValueError):
            rep_count = 3
        items = [it for it in raw_items if isinstance(it, dict)]
        if not items:
            return {"ok": False, "error": "Provide at least one clip"}, 400

        workers = max(1, min(3, len(items)))
        if workers == 1:
            results = [self._analyze_clip_rep_windows(items[0], rep_count)]
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                results = list(pool.map(lambda it: self._analyze_clip_rep_windows(it, rep_count), items))
        return {"ok": True, "repCount": rep_count, "items": results}, 200

    def sync_clip_analytics(self, body: dict[str, Any] | None = None) -> tuple[dict[str, Any], int]:
        """Return compact `<clip>.analytics.json` payloads + promoted Lifting Vault clips for phone sync."""
        req = body if isinstance(body, dict) else {}
        raw_names = req.get("fileNames")
        want_names: set[str] | None = None
        if isinstance(raw_names, list) and raw_names:
            want_names = {Path(str(x)).name for x in raw_names if str(x).strip()}
        try:
            since_ms = int(req.get("sinceMs") or 0)
        except (TypeError, ValueError):
            since_ms = 0
        include_legacy = bool(req.get("includeLegacyPromoted", True))
        include_legacy_thumbs = bool(req.get("includeLegacyThumbs", True))

        analytics_map: dict[str, dict[str, Any]] = {}
        if self.clips_root.is_dir():
            for day_dir in sorted(self.clips_root.iterdir()):
                if not day_dir.is_dir() or day_dir.name.startswith("."):
                    continue
                for sc in day_dir.glob(f"*{ca.ANALYTICS_SUFFIX}"):
                    mp4_name = sc.name[: -len(ca.ANALYTICS_SUFFIX)] + ".mp4"
                    if want_names is not None and mp4_name not in want_names:
                        continue
                    try:
                        doc = json.loads(sc.read_text(encoding="utf-8"))
                    except Exception:
                        continue
                    if not isinstance(doc, dict):
                        continue
                    an_ms = int(doc.get("analyzedAtMs") or 0)
                    if want_names is None and since_ms > 0 and an_ms <= since_ms:
                        continue
                    analytics_map[mp4_name] = ca.compact_for_phone(doc)

        legacy_clips: list[dict[str, Any]] = []
        if include_legacy and self.clips_index_path.is_file():
            with self._clips_index_lock:
                lines = self.clips_index_path.read_text(encoding="utf-8").splitlines()
            seen_legacy: dict[str, dict[str, Any]] = {}
            for line in lines:
                if not line.strip():
                    continue
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                if not isinstance(obj, dict) or not obj.get("legacyArchive"):
                    continue
                lid = str(obj.get("legacyClipId") or obj.get("fileName") or "").strip()
                if not lid:
                    continue
                seen_legacy[lid] = obj
            legacy_objs = list(seen_legacy.values())
            thumbs_by_fn: dict[str, str] = {}
            if include_legacy_thumbs and legacy_objs:
                missing_thumbs: list[tuple[str, str]] = []
                for item in legacy_objs:
                    fn_i = str(item.get("fileName") or "").strip()
                    lu_i = str(item.get("lanUrl") or "").strip()
                    if not fn_i and not lu_i:
                        continue
                    try:
                        jpg = self.get_clip_thumb_jpeg(lu_i, fn_i, width=200, cache_only=True)
                    except Exception:
                        jpg = None
                    if jpg:
                        thumbs_by_fn[fn_i] = "data:image/jpeg;base64," + base64.b64encode(jpg).decode("ascii")
                    else:
                        missing_thumbs.append((lu_i, fn_i))

                if 0 < len(missing_thumbs) <= 4:
                    def _warm_one(pair: tuple[str, str]) -> tuple[str, str]:
                        lu_w, fn_w = pair
                        try:
                            jpg_w = self.get_clip_thumb_jpeg(lu_w, fn_w, width=200, cache_only=False)
                        except Exception:
                            return fn_w, ""
                        if not jpg_w:
                            return fn_w, ""
                        return fn_w, "data:image/jpeg;base64," + base64.b64encode(jpg_w).decode("ascii")

                    with ThreadPoolExecutor(max_workers=2) as pool:
                        for fn_k, data_url in pool.map(_warm_one, missing_thumbs):
                            if fn_k and data_url:
                                thumbs_by_fn[fn_k] = data_url
                elif len(missing_thumbs) > 4:
                    def _warm_bg(pairs: list[tuple[str, str]]) -> None:
                        for lu_w, fn_w in pairs:
                            try:
                                self.get_clip_thumb_jpeg(lu_w, fn_w, width=200, cache_only=False)
                            except Exception:
                                pass

                    threading.Thread(
                        target=_warm_bg,
                        args=(missing_thumbs,),
                        name="legacy-thumb-warm",
                        daemon=True,
                    ).start()

            for obj in legacy_objs:
                fn = str(obj.get("fileName") or "").strip()
                lu = str(obj.get("lanUrl") or "").strip()
                an = analytics_map.get(fn)
                if an is None and fn and lu:
                    mp4_p, _, _ = self._resolve_clip_file(lu, fn)
                    if mp4_p is not None:
                        loaded = ca.load_clip_analytics(mp4_p, verify_fresh=False)
                        if loaded:
                            an = ca.compact_for_phone(loaded)
                thumb_url = thumbs_by_fn.get(fn, "")
                legacy_clips.append({
                    "legacyClipId": str(obj.get("legacyClipId") or fn),
                    "exId": str(obj.get("exId") or ""),
                    "date": str(obj.get("date") or ""),
                    "weightLb": obj.get("weightLb"),
                    "weightUnknown": bool(obj.get("weightUnknown")),
                    "loggedReps": obj.get("loggedReps"),
                    "setKind": str(obj.get("setKind") or "n"),
                    "lanUrl": lu,
                    "fileName": fn,
                    "camera": str(obj.get("camera") or "Phone Cam"),
                    "durationSec": obj.get("durationSec"),
                    "startMs": obj.get("startMs"),
                    "endMs": obj.get("endMs"),
                    "bytes": obj.get("bytes"),
                    **({"thumb": thumb_url} if thumb_url else {}),
                    **({"analytics": an} if an else {}),
                })

        return {
            "ok": True,
            "serverMs": int(time.time() * 1000),
            "count": len(analytics_map),
            "analytics": analytics_map,
            "legacyClips": legacy_clips,
        }, 200

    def recompute_clip_analytics(self, lan_url: str = "", file_name: str = "") -> tuple[dict[str, Any], int]:
        """Compute `<clip>.analytics.json` on demand for a single saved clip."""
        target, err_msg, err_code = self._resolve_clip_file(lan_url, file_name)
        if target is None:
            return {"ok": False, "error": err_msg}, err_code
        doc = self._compute_clip_analytics_bg(target, target.parent.name)
        if not doc:
            return {"ok": False, "error": "Analytics extraction returned empty"}, 500
        return {"ok": True, "fileName": target.name, "analytics": ca.compact_for_phone(doc)}, 200

    def delete_clip(self, lan_url: str = "", file_name: str = "") -> dict[str, Any]:
        """Delete a saved MP4 from local `clips_root`, Google Drive mirror, and `index.jsonl` (preserves raw tapes)."""
        base_resolved = self.clips_root.resolve()
        _raw_url, target_name, parts, candidates = self._resolve_clip_candidates(lan_url, file_name)
        if not target_name:
            return {
                "ok": False,
                "error": "Invalid clip filename",
                "fileName": "",
                "localDeleted": False,
                "driveDeleted": False,
            }

        local_deleted = False
        drive_deleted = False
        with self.lock:
            backup_dir = self.drive_backup_dir.strip()
        backup_resolved = Path(backup_dir).resolve() if backup_dir else None

        # Evict any cached cut_clips_multi_dedup entry referencing this deleted file
        with self._clip_dedup_lock:
            stale_keys = [
                k for k, (_ts, clip_list) in self._clip_recent.items()
                if any(str(item.get("fileName") or "") == target_name for item in clip_list)
            ]
            for k in stale_keys:
                self._clip_recent.pop(k, None)
            trash_key = self._auto_clip_set_by_file.get(target_name)
            self._purge_soft_trash_locked()

        stashed_trash_path: Path | None = None
        stashed_day_str = ""
        captured_meta: dict[str, Any] | None = None

        with self._clips_index_lock:
            if self.clips_index_path.exists():
                kept: list[str] = []
                for line in self.clips_index_path.read_text(encoding="utf-8").splitlines():
                    if not line.strip():
                        continue
                    try:
                        obj = json.loads(line)
                    except Exception:
                        kept.append(line)
                        continue
                    fname = str(obj.get("fileName") or "")
                    lurl = str(obj.get("lanUrl") or "")
                    if fname == target_name or lurl.endswith(f"/{target_name}"):
                        if captured_meta is None:
                            captured_meta = obj
                        continue
                    kept.append(line)
                tmp = self.clips_index_path.with_suffix(".jsonl.tmp")
                tmp.write_text(("\n".join(kept) + "\n") if kept else "", encoding="utf-8")
                tmp.replace(self.clips_index_path)

            for cand in candidates:
                try:
                    resolved = cand.resolve()
                    rel = resolved.relative_to(base_resolved)
                except Exception:
                    continue
                if resolved.is_file():
                    if (
                        trash_key is not None
                        and stashed_trash_path is None
                        and len(rel.parts) >= 2
                        and re.fullmatch(r"\d{4}-\d{2}-\d{2}", rel.parts[-2])
                    ):
                        try:
                            trash_dir = self.clips_root / ".trash"
                            trash_dir.mkdir(parents=True, exist_ok=True)
                            tp = trash_dir / target_name
                            shutil.copy2(resolved, tp)
                            stashed_trash_path = tp
                            stashed_day_str = rel.parts[-2]
                        except OSError:
                            stashed_trash_path = None
                    try:
                        resolved.unlink()
                        local_deleted = True
                    except OSError:
                        pass
                    ca.delete_clip_analytics(resolved, drive_backup_dir=backup_dir or None)
                if backup_resolved is not None and len(rel.parts) >= 2 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", rel.parts[-2]):
                    d_file = (backup_resolved / rel.parts[-2] / rel.parts[-1]).resolve()
                    try:
                        d_file.relative_to(backup_resolved)
                    except ValueError:
                        d_file = None  # type: ignore[assignment]
                    if d_file is not None and d_file.is_file():
                        try:
                            d_file.unlink()
                            drive_deleted = True
                        except OSError:
                            pass
            if (
                backup_resolved is not None
                and not drive_deleted
                and len(parts) >= 2
                and re.fullmatch(r"\d{4}-\d{2}-\d{2}", parts[-2])
            ):
                d_file = (backup_resolved / parts[-2] / target_name).resolve()
                try:
                    d_file.relative_to(backup_resolved)
                    ok_drive_rel = True
                except ValueError:
                    ok_drive_rel = False
                if ok_drive_rel and d_file.is_file():
                    try:
                        d_file.unlink()
                        drive_deleted = True
                    except OSError:
                        pass
            self._clips_cache_sig = None
            self._cal_cache_sig = None
            self._timeline_cache.clear()

        if trash_key is not None and stashed_trash_path is not None:
            with self._clip_dedup_lock:
                ent = self._soft_trash.setdefault(
                    trash_key,
                    {
                        "deletedAtMs": int(time.time() * 1000),
                        "deletedAtMono": time.monotonic(),
                        "methodUsed": "restored",
                        "items": [],
                    },
                )
                ent["deletedAtMs"] = int(time.time() * 1000)
                ent["deletedAtMono"] = time.monotonic()
                items_list = ent.setdefault("items", [])
                if not any(it.get("fileName") == target_name for it in items_list):
                    items_list.append({
                        "fileName": target_name,
                        "dayStr": stashed_day_str,
                        "trashPath": str(stashed_trash_path),
                        "camera": str((captured_meta or {}).get("camera") or ""),
                        "meta": captured_meta,
                    })

        return {
            "ok": True,
            "fileName": target_name,
            "localDeleted": local_deleted,
            "driveDeleted": drive_deleted,
        }

    @staticmethod
    def _sanitize_share_slug(raw: str, session_id: str = "") -> str:
        clean = re.sub(r"[^a-z0-9-]+", "-", str(raw or "").strip().lower()).strip("-")[:64]
        if clean:
            return clean
        fallback = re.sub(r"[^a-z0-9-]+", "-", str(session_id or "").strip().lower()).strip("-")[:24]
        return f"workout-{fallback}" if fallback else f"workout-{int(time.time())}"

    @staticmethod
    def _resolve_unique_share_slug(
        shares_base: Path,
        base_slug: str,
        *,
        overwrite: bool = False,
        force_unique: bool = False,
    ) -> str:
        if overwrite:
            return base_slug
        if not force_unique and not (shares_base / base_slug).exists():
            return base_slug
        prefix = (base_slug[:59].rstrip("-") or "workout")
        for _ in range(32):
            cand = f"{prefix}-{uuid.uuid4().hex[:4]}"
            if not (shares_base / cand).exists():
                return cand
        return f"{prefix[:52]}-{uuid.uuid4().hex[:8]}"

    def _shares_drive_dir(self) -> Path | None:
        with self.lock:
            backup_dir = self.drive_backup_dir.strip()
        if not backup_dir:
            return None
        b_path = Path(backup_dir)
        return (b_path.parent / "Shares") if b_path.name.lower() == "clips" else (b_path / "Shares")

    def _share_expires_at_ms(self, data: dict[str, Any]) -> int:
        exp = data.get("expiresAtMs")
        if exp is not None:
            try:
                return int(exp)
            except (TypeError, ValueError):
                pass
        created = int(data.get("createdAtMs") or 0)
        ret = int(data.get("retentionDays") or SHARE_RETENTION_DAYS)
        return (created + max(1, ret) * 86_400_000) if created > 0 else 0

    def _prune_expired_share_dirs_locked(self, now_ms: int | None = None) -> tuple[list[str], list[dict[str, Any]]]:
        """Remove expired share bundles (>7d) and excess shares beyond SHARE_MAX_ACTIVE (never touches source clips)."""
        cur_ms = int(now_ms if now_ms is not None else time.time() * 1000)
        removed: list[str] = []
        active: list[dict[str, Any]] = []
        drive_shares = self._shares_drive_dir()
        if self.shares_root.exists():
            for sub in list(self.shares_root.iterdir()):
                if not sub.is_dir() or sub.name.startswith("."):
                    continue
                mf = sub / "share.json"
                if not mf.is_file():
                    continue
                try:
                    data = json.loads(mf.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if not isinstance(data, dict):
                    continue
                exp_ms = self._share_expires_at_ms(data)
                if exp_ms > 0 and cur_ms >= exp_ms:
                    shutil.rmtree(sub, ignore_errors=True)
                    if drive_shares is not None:
                        d_sub = drive_shares / sub.name
                        if d_sub.exists():
                            shutil.rmtree(d_sub, ignore_errors=True)
                    removed.append(sub.name)
                else:
                    data["_dir"] = sub
                    active.append(data)
        active.sort(key=lambda r: int(r.get("createdAtMs") or 0), reverse=True)
        if len(active) > SHARE_MAX_ACTIVE:
            for extra in active[SHARE_MAX_ACTIVE:]:
                sub_dir = Path(extra["_dir"])
                shutil.rmtree(sub_dir, ignore_errors=True)
                if drive_shares is not None:
                    d_sub = drive_shares / sub_dir.name
                    if d_sub.exists():
                        shutil.rmtree(d_sub, ignore_errors=True)
                removed.append(sub_dir.name)
            active = active[:SHARE_MAX_ACTIVE]
        cache_dir = self.shares_root / ".cache"
        if cache_dir.is_dir():
            cutoff_sec = (cur_ms / 1000.0) - SHARE_RETENTION_DAYS * 86_400.0
            by_stem: dict[str, tuple[float, list[Path]]] = {}
            for cp in list(cache_dir.iterdir()):
                if not cp.is_file():
                    continue
                if cp.name.startswith(".tmp_"):
                    cp.unlink(missing_ok=True)
                    continue
                try:
                    mtime = cp.stat().st_mtime
                except OSError:
                    continue
                if mtime < cutoff_sec:
                    cp.unlink(missing_ok=True)
                    continue
                entry = by_stem.get(cp.stem)
                if entry is None:
                    by_stem[cp.stem] = (mtime, [cp])
                else:
                    by_stem[cp.stem] = (max(entry[0], mtime), entry[1] + [cp])
            ordered_stems = sorted(by_stem.values(), key=lambda x: x[0], reverse=True)
            for _mt, files in ordered_stems[40:]:
                for cp in files:
                    cp.unlink(missing_ok=True)
        return removed, active

    def prune_expired_shares(self, *, now_ms: int | None = None, push: bool | None = None) -> dict[str, Any]:
        """Delete expired local/Drive share bundles (>7d) and cap active shares at SHARE_MAX_ACTIVE."""
        _ = push  # retained for backward compatibility; Tailscale Funnel serves shares_root directly
        with self._share_publish_lock:
            removed, active = self._prune_expired_share_dirs_locked(now_ms=now_ms)
            return {
                "ok": True,
                "removed": removed,
                "activeCount": len(active),
            }

    def list_workout_shares(self) -> list[dict[str, Any]]:
        if not self.shares_root.exists():
            return []
        rows: list[dict[str, Any]] = []
        for sub in self.shares_root.iterdir():
            if not sub.is_dir() or sub.name.startswith("."):
                continue
            mf = sub / "share.json"
            if not mf.is_file():
                continue
            try:
                data = json.loads(mf.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    rows.append(data)
            except Exception:
                continue
        rows.sort(key=lambda r: int(r.get("createdAtMs") or 0), reverse=True)
        return rows

    def _cleanup_stale_share_temps(self) -> None:
        if not self.shares_root.exists():
            return
        for p in list(self.shares_root.iterdir()):
            if p.is_dir() and p.name.startswith(".tmp_"):
                shutil.rmtree(p, ignore_errors=True)

    def _build_peek_reel_mp4(
        self,
        *,
        processed: list[dict[str, Any]],
        clips_dir: Path,
        posters_dir: Path,
        include_audio: bool,
    ) -> dict[str, Any]:
        """Merge normalized 3-rep peek segments into one seamless fadeblack looping MP4."""
        n = len(processed)
        seg_paths = [Path(str(r["_clipPath"])) for r in processed]
        durs = [max(0.5, float(r.get("exactDurSec") or r.get("durSec") or 1.0)) for r in processed]

        trans_durs: list[float] = []
        offsets: list[float] = []
        cur_len = durs[0]
        for k in range(1, n):
            dk = round(min(0.35, 0.14 * min(durs[k - 1], durs[k])), 3)
            trans_durs.append(dk)
            off_k = round(max(0.05, cur_len - dk), 3)
            offsets.append(off_k)
            cur_len = round(cur_len + durs[k] - dk, 3)

        fade_in = round(min(0.25, 0.15 * cur_len), 3)
        fade_out = round(min(0.25, 0.15 * cur_len), 3)
        fade_out_st = round(max(0.0, cur_len - fade_out), 3)

        use_audio = bool(
            include_audio
            and all(bool(self._probe_clip_video_info(p).get("has_audio")) for p in seg_paths)
        )

        fc_parts: list[str] = []
        for i in range(n):
            fc_parts.append(f"[{i}:v]fps=24,settb=AVTB,format=yuv420p,setpts=PTS-STARTPTS[v{i}]")
        if n == 1:
            fc_parts.append(f"[v0]fade=t=in:st=0:d={fade_in:.3f},fade=t=out:st={fade_out_st:.3f}:d={fade_out:.3f}[vout]")
        else:
            prev_v = "v0"
            for k in range(1, n):
                out_v = f"vx{k}"
                fc_parts.append(
                    f"[{prev_v}][v{k}]xfade=transition=fadeblack:duration={trans_durs[k - 1]:.3f}:offset={offsets[k - 1]:.3f}[{out_v}]"
                )
                prev_v = out_v
            fc_parts.append(
                f"[{prev_v}]fade=t=in:st=0:d={fade_in:.3f},fade=t=out:st={fade_out_st:.3f}:d={fade_out:.3f}[vout]"
            )

        if use_audio:
            for i in range(n):
                fc_parts.append(
                    f"[{i}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=mono,asetpts=PTS-STARTPTS[a{i}]"
                )
            if n == 1:
                fc_parts.append(f"[a0]afade=t=in:st=0:d={fade_in:.3f},afade=t=out:st={fade_out_st:.3f}:d={fade_out:.3f}[aout]")
            else:
                prev_a = "a0"
                for k in range(1, n):
                    out_a = f"ax{k}"
                    fc_parts.append(f"[{prev_a}][a{k}]acrossfade=d={trans_durs[k - 1]:.3f}:c1=tri:c2=tri[{out_a}]")
                    prev_a = out_a
                fc_parts.append(
                    f"[{prev_a}]afade=t=in:st=0:d={fade_in:.3f},afade=t=out:st={fade_out_st:.3f}:d={fade_out:.3f}[aout]"
                )

        filter_complex = ";".join(fc_parts)
        reel_path = clips_dir / "peek_reel.mp4"
        in_args = [self.ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
        for p in seg_paths:
            in_args += ["-i", str(p)]

        enc = None
        for force_cpu in (False, True):
            enc_args, used_nvenc = build_h264_video_enc_args(self.ffmpeg, quality="peek", force_cpu=force_cpu)
            cmd = [*in_args, "-filter_complex", filter_complex, "-map", "[vout]"]
            if use_audio:
                cmd += ["-map", "[aout]", "-c:a", "aac", "-b:a", "128k", "-ac", "1"]
            else:
                cmd += ["-an"]
            cmd += [*enc_args, "-movflags", "+faststart", str(reel_path)]
            enc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240, **_subprocess_priority_kwargs("above_normal"))
            if enc.returncode == 0 and reel_path.is_file() and reel_path.stat().st_size > 0:
                break
            if not used_nvenc:
                break
            self.log.warning("NVENC peek reel merge failed, retrying on CPU: %s", enc.stderr.strip()[:160])
            reel_path.unlink(missing_ok=True)

        if enc is None or enc.returncode != 0 or not reel_path.is_file() or reel_path.stat().st_size == 0:
            raise RuntimeError(f"Peek reel merge failed: {(enc.stderr.strip() if enc else '')[:180]}")

        actual_dur = self._probe_duration_sec_float(reel_path) or cur_len
        poster_path = posters_dir / "peek_poster.jpg"
        poster_seek = f"{min(2.0, max(0.35, durs[0] * 0.45)):.2f}"
        subprocess.run(
            [self.ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-ss", poster_seek, "-i", str(reel_path), "-frames:v", "1", "-q:v", "4", str(poster_path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        poster_w = 0
        poster_h = 0
        if poster_path.is_file():
            try:
                img_bgr = cv2.imread(str(poster_path))
                if img_bgr is not None and img_bgr.shape[1] > 0:
                    poster_h, poster_w = int(img_bgr.shape[0]), int(img_bgr.shape[1])
            except Exception:
                pass

        for p in seg_paths:
            if p != reel_path:
                p.unlink(missing_ok=True)
        for jp in list(posters_dir.glob("*.jpg")):
            if jp != poster_path:
                jp.unlink(missing_ok=True)

        segments: list[dict[str, Any]] = []
        for k, r in enumerate(processed):
            seg_start = 0.0 if k == 0 else round(offsets[k - 1] + trans_durs[k - 1] * 0.5, 3)
            seg_end = round(actual_dur, 3) if k == n - 1 else round(offsets[k] + trans_durs[k] * 0.5, 3)
            if seg_end <= seg_start + 0.1:
                seg_end = round(seg_start + 0.5, 3)
            segments.append({
                "num": r.get("num") or f"{k + 1:02d}",
                "exName": r.get("exName") or "Lift",
                "subLabel": r.get("subLabel") or "",
                "loadLabel": r.get("loadLabel") or "",
                "rpe": r.get("rpe") or "",
                "prLabel": r.get("prLabel") or "",
                "peekLabel": r.get("peekLabel") or "",
                "startSec": seg_start,
                "endSec": seg_end,
            })

        return {
            "reelRel": "clips/peek_reel.mp4",
            "posterRel": "posters/peek_poster.jpg" if poster_path.is_file() else "",
            "posterW": poster_w,
            "posterH": poster_h,
            "durSec": round(actual_dur, 3),
            "bytes": int(reel_path.stat().st_size),
            "segments": segments,
        }

    def create_workout_share(
        self,
        body: dict[str, Any],
        *,
        progress_cb: Callable[[dict[str, Any]], None] | None = None,
    ) -> tuple[dict[str, Any], int]:
        """Build an Option-B mobile/desktop web highlights share page (720p clips + optional audio, zero monster MP4)."""
        raw_items = body.get("items")
        if not isinstance(raw_items, list) or not raw_items:
            return {"ok": False, "error": "Select at least one clip to share"}, 400

        session_id = str(body.get("sessionId") or "").strip()
        title = str(body.get("title") or "Workout Highlights").strip() or "Workout Highlights"
        date_label = str(body.get("dateLabel") or "").strip()
        summary_meta = str(body.get("summaryMeta") or "").strip()
        include_audio = bool(body.get("includeAudio", False))
        share_mode = "peek" if str(body.get("shareMode") or "").strip().lower() == "peek" else "highlights"
        try:
            peek_rep_count = max(1, min(6, int(body.get("peekRepCount") or 3)))
        except (TypeError, ValueError):
            peek_rep_count = 3
        overwrite = bool(body.get("overwrite", False))
        force_unique = bool(body.get("uniqueSlug", False))
        raw_wo_rows = body.get("workoutRows")
        workout_rows: list[dict[str, Any]] = []
        if isinstance(raw_wo_rows, list):
            for rw in raw_wo_rows:
                if not isinstance(rw, dict):
                    continue
                rn = str(rw.get("exName") or "").strip()
                rs = str(rw.get("summary") or "").strip()
                rp = str(rw.get("prLabel") or "").strip()
                if rn:
                    workout_rows.append({"exName": rn, "summary": rs, **({"prLabel": rp} if rp else {})})
        try:
            pr_count = max(0, int(body.get("prCount") or 0))
        except (TypeError, ValueError):
            pr_count = 0
        retention_days = max(1, min(30, int(body.get("retentionDays") or SHARE_RETENTION_DAYS)))
        publish = bool(body.get("publish", self._share_publish_enabled))
        base_slug = self._sanitize_share_slug(str(body.get("slug") or title), session_id)
        shares_base = self.shares_root.resolve()
        shares_base.mkdir(parents=True, exist_ok=True)
        with self._share_publish_lock:
            slug = self._resolve_unique_share_slug(
                shares_base,
                base_slug,
                overwrite=overwrite,
                force_unique=force_unique,
            )
        self.log.info(
            "Share build requested: slug=%s mode=%s items=%d includeAudio=%s publish=%s",
            slug, share_mode, len(raw_items), include_audio, publish,
        )

        share_dir = (shares_base / slug).resolve()
        try:
            share_dir.relative_to(shares_base)
        except ValueError:
            return {"ok": False, "error": "Invalid share slug"}, 400

        stage_dir = shares_base / f".tmp_{slug}_{uuid.uuid4().hex[:6]}"
        clips_dir = stage_dir / "clips"
        posters_dir = stage_dir / "posters"
        cache_dir = shares_base / ".cache"
        clips_dir.mkdir(parents=True, exist_ok=True)
        posters_dir.mkdir(parents=True, exist_ok=True)
        cache_dir.mkdir(parents=True, exist_ok=True)

        def _opt_sec(val: Any) -> float | None:
            if val is None or val == "":
                return None
            try:
                f = float(val)
                return f if math.isfinite(f) and f >= 0.0 else None
            except (TypeError, ValueError):
                return None

        jobs: list[dict[str, Any]] = []
        skipped = 0
        for item in raw_items:
            if not isinstance(item, dict):
                skipped += 1
                continue
            lan_url = str(item.get("lanUrl") or "").strip()
            file_name = str(item.get("fileName") or "").strip()
            src, _err, _code = self._resolve_clip_file(lan_url, file_name)
            if src is None or not src.is_file():
                skipped += 1
                continue
            t_start = _opt_sec(item.get("trimStartSec")) or 0.0
            t_end_raw = _opt_sec(item.get("trimEndSec"))
            t_end = t_end_raw if (t_end_raw is not None and t_end_raw > t_start + 0.25) else 0.0
            idx = len(jobs) + 1
            jobs.append({
                "idx": idx,
                "item": item,
                "lan_url": lan_url,
                "file_name": file_name,
                "src": src,
                "trim_start": t_start,
                "trim_end": t_end,
            })

        if not jobs:
            return {"ok": False, "error": "None of the selected clips exist on OptiPlex"}, 404

        is_peek = (share_mode == "peek")
        if is_peek:
            vf_portrait = (
                f"fps=24,scale={SHARE_PEEK_W}:{SHARE_PEEK_H}:force_original_aspect_ratio=increase:flags=lanczos,"
                f"crop={SHARE_PEEK_W}:{SHARE_PEEK_H}:(iw-{SHARE_PEEK_W})/2:(ih-{SHARE_PEEK_H})/2,setsar=1"
            )
        else:
            vf_portrait = (
                f"scale={SHARE_PORTRAIT_W}:{SHARE_PORTRAIT_H}:force_original_aspect_ratio=decrease:flags=lanczos,"
                f"pad={SHARE_PORTRAIT_W}:{SHARE_PORTRAIT_H}:(ow-iw)/2:(oh-ih)/2:color=#070b11,setsar=1"
            )
        total_items = len(jobs)
        done_lock = threading.Lock()
        done_count = 0
        if progress_cb:
            progress_cb({
                "stage": f"Preparing {total_items} clip{'s' if total_items != 1 else ''}…",
                "clipDone": 0,
                "clipTotal": total_items,
                "pct": 8,
            })

        def _process_one(job: dict[str, Any]) -> dict[str, Any]:
            nonlocal done_count
            idx = int(job["idx"])
            item = job["item"]
            src = Path(job["src"])
            lan_url = str(job["lan_url"])
            file_name = str(job["file_name"])
            trim_start = float(job["trim_start"])
            trim_end = float(job["trim_end"])
            has_trim = (trim_start > 0.05) or (trim_end > 0.0)

            ex_name = str(item.get("exName") or "Lift").strip() or "Lift"
            sub_label = str(item.get("subLabel") or f"Set {idx}").strip()
            load_label = str(item.get("loadLabel") or "").strip()
            rpe_label = str(item.get("rpe") or "").strip()
            pr_label = str(item.get("prLabel") or "").strip()
            peek_label = str(item.get("peekLabel") or "").strip()

            safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", src.stem).strip("_")[:48] or f"clip_{idx:02d}"
            out_name = f"{idx:02d}_{safe_stem}.mp4"
            poster_name = f"{idx:02d}_{safe_stem}.jpg"
            out_clip = clips_dir / out_name
            out_poster = posters_dir / poster_name

            src_st = src.stat()
            ckey = hashlib.sha1(
                f"{src.resolve()}|{src_st.st_mtime_ns}|{src_st.st_size}|{int(include_audio)}|{trim_start:.2f}|{trim_end:.2f}|{'peek900_' if is_peek else ''}v6_900x1124_peekseg_cq10_share_cq17_10M".encode("utf-8")
            ).hexdigest()[:16]
            cache_mp4 = cache_dir / f"{ckey}.mp4"
            cache_jpg = cache_dir / f"{ckey}.jpg"

            if cache_mp4.is_file() and cache_mp4.stat().st_size > 0:
                shutil.copy2(cache_mp4, out_clip)
            else:
                vinfo = self._probe_clip_video_info(src)
                can_copy = (
                    (not is_peek)
                    and (not has_trim)
                    and vinfo["codec"] == "h264"
                    and vinfo["pix_fmt"] == "yuv420p"
                    and vinfo["width"] == SHARE_PORTRAIT_W
                    and vinfo["height"] == SHARE_PORTRAIT_H
                    and 0 < vinfo["bit_rate"] <= 7_000_000
                )
                base_in = [self.ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
                if has_trim and trim_start > 0.05:
                    base_in += ["-ss", f"{trim_start:.3f}"]
                base_in += ["-i", str(src)]
                if has_trim and trim_end > 0.0:
                    base_in += ["-t", f"{max(0.25, trim_end - trim_start):.3f}"]
                if can_copy:
                    cmd = [*base_in, "-map", "0:v:0"]
                    if include_audio and vinfo["has_audio"]:
                        cmd += ["-map", "0:a:0?", "-c:a", "copy"]
                    else:
                        cmd += ["-an"]
                    cmd += ["-c:v", "copy", "-movflags", "+faststart", str(out_clip)]
                    enc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180, **_subprocess_priority_kwargs("above_normal"))
                else:
                    enc = None
                    cuda_ok = self._probe_ffmpeg_cuda_hwaccel()
                    for force_cpu in (False, True):
                        enc_args, used_nvenc = build_h264_video_enc_args(
                            self.ffmpeg, quality=("peekseg" if is_peek else "share"), force_cpu=force_cpu
                        )
                        use_hw = (not force_cpu) and used_nvenc and cuda_ok
                        hw_args = ["-hwaccel", "cuda"] if use_hw else []
                        enc_in = [self.ffmpeg, "-y", "-hide_banner", "-loglevel", "error", *hw_args]
                        if has_trim and trim_start > 0.05:
                            enc_in += ["-ss", f"{trim_start:.3f}"]
                        enc_in += ["-i", str(src)]
                        if has_trim and trim_end > 0.0:
                            enc_in += ["-t", f"{max(0.25, trim_end - trim_start):.3f}"]
                        if is_peek and include_audio and not vinfo["has_audio"]:
                            enc_in += ["-f", "lavfi", "-i", "anullsrc=channel_layout=mono:sample_rate=48000"]
                            cmd = [*enc_in, "-map", "0:v:0", "-map", "1:a:0", "-c:a", "aac", "-b:a", "128k", "-ac", "1", "-ar", "48000", "-shortest"]
                        else:
                            cmd = [*enc_in, "-map", "0:v:0"]
                            if include_audio:
                                cmd += ["-map", "0:a:0?", "-c:a", "aac", "-b:a", "128k", "-ac", "1", "-ar", "48000"]
                            else:
                                cmd += ["-an"]
                        cmd += ["-vf", vf_portrait, *enc_args, "-movflags", "+faststart", str(out_clip)]
                        enc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180, **_subprocess_priority_kwargs("above_normal"))
                        if enc.returncode == 0 and out_clip.is_file() and out_clip.stat().st_size > 0:
                            break
                        if not used_nvenc:
                            break
                        self.log.warning("NVENC share encode failed for %s, retrying on CPU: %s", src.name, enc.stderr.strip()[:160])
                        out_clip.unlink(missing_ok=True)
                if enc is None or enc.returncode != 0 or not out_clip.is_file() or out_clip.stat().st_size == 0:
                    raise RuntimeError(f"Video encode failed for {src.name}: {(enc.stderr.strip() if enc else '')[:160]}")
                try:
                    tmp_c = cache_dir / f".tmp_{ckey}_{uuid.uuid4().hex[:6]}.mp4"
                    shutil.copy2(out_clip, tmp_c)
                    tmp_c.replace(cache_mp4)
                except Exception:
                    pass

            exact_dur = self._probe_duration_sec_float(out_clip)
            dur_sec = (max(1, int(round(exact_dur))) if exact_dur > 0 else 0) or self._probe_duration_sec(out_clip) or max(1, int(round(float(item.get("durationSec") or 1))))
            if is_peek:
                # Skip per-clip poster decode when merging into one seamless reel
                thumb_data_url = ""
                poster_w = 0
                poster_h = 0
            else:
                if cache_jpg.is_file() and cache_jpg.stat().st_size > 0:
                    shutil.copy2(cache_jpg, out_poster)
                else:
                    reused_jpg: bytes | None = None
                    if not has_trim:
                        try:
                            reused_jpg = self.get_clip_thumb_jpeg(lan_url=lan_url, file_name=file_name, width=720)
                        except Exception:
                            reused_jpg = None
                    if reused_jpg:
                        out_poster.write_bytes(reused_jpg)
                    else:
                        seek_sec = f"{max(0.0, dur_sec * 0.45):.2f}" if dur_sec >= 2 else "0"
                        subprocess.run(
                            [self.ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                             "-ss", seek_sec, "-i", str(out_clip), "-frames:v", "1", "-q:v", "4", str(out_poster)],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
                        )
                    if out_poster.is_file() and out_poster.stat().st_size > 0:
                        try:
                            tmp_j = cache_dir / f".tmp_{ckey}_{uuid.uuid4().hex[:6]}.jpg"
                            shutil.copy2(out_poster, tmp_j)
                            tmp_j.replace(cache_jpg)
                        except Exception:
                            pass

                thumb_data_url = ""
                poster_w = 0
                poster_h = 0
                if out_poster.is_file():
                    try:
                        img_bgr = cv2.imread(str(out_poster))
                        if img_bgr is not None and img_bgr.shape[1] > 0:
                            poster_h, poster_w = int(img_bgr.shape[0]), int(img_bgr.shape[1])
                            if poster_w > 184:
                                nh = max(1, int(round(poster_h * (184.0 / poster_w))))
                                img_sm = cv2.resize(img_bgr, (184, nh), interpolation=cv2.INTER_AREA)
                            else:
                                img_sm = img_bgr
                            ok_enc, enc_buf = cv2.imencode(".jpg", img_sm, [int(cv2.IMWRITE_JPEG_QUALITY), 75])
                            if ok_enc:
                                thumb_data_url = f"data:image/jpeg;base64,{base64.b64encode(enc_buf.tobytes()).decode('ascii')}"
                    except Exception:
                        thumb_data_url = ""

            sz_bytes = out_clip.stat().st_size
            with done_lock:
                done_count += 1
                cur_done = done_count
            if progress_cb:
                progress_cb({
                    "stage": f"Prepared {cur_done} / {total_items} · {ex_name}",
                    "clipDone": cur_done,
                    "clipTotal": total_items,
                    "pct": min(84 if is_peek else 92, int(round(10 + (74 if is_peek else 82) * (cur_done / max(1, total_items))))),
                })
            return {
                "num": f"{idx:02d}",
                "exName": ex_name,
                "subLabel": sub_label,
                "loadLabel": load_label,
                "rpe": rpe_label,
                "prLabel": pr_label,
                **({"peekLabel": peek_label} if peek_label else {}),
                "srcRel": f"clips/{out_name}",
                "posterRel": f"posters/{poster_name}" if out_poster.is_file() else "",
                "posterW": poster_w,
                "posterH": poster_h,
                "thumbDataUrl": thumb_data_url,
                "durSec": int(dur_sec),
                "exactDurSec": round(exact_dur if exact_dur > 0 else float(dur_sec), 3),
                "_clipPath": str(out_clip),
                "bytes": int(sz_bytes),
                "mb": round(sz_bytes / (1024 * 1024), 2),
            }

        processed: list[dict[str, Any]] = []
        try:
            workers = max(1, min(3, total_items))
            if workers == 1:
                processed = [_process_one(jobs[0])]
            else:
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    processed = list(pool.map(_process_one, jobs))

            if not processed:
                return {"ok": False, "error": "None of the selected clips exist on OptiPlex"}, 404

            created_at_ms = int(time.time() * 1000)
            expires_at_ms = created_at_ms + retention_days * 86_400_000

            if is_peek:
                if progress_cb:
                    progress_cb({
                        "stage": "Merging seamless peek reel…",
                        "clipDone": done_count,
                        "clipTotal": total_items,
                        "pct": 88,
                    })
                reel_info = self._build_peek_reel_mp4(
                    processed=processed,
                    clips_dir=clips_dir,
                    posters_dir=posters_dir,
                    include_audio=include_audio,
                )
                reel_rel = str(reel_info["reelRel"])
                poster_rel = str(reel_info["posterRel"])
                poster_w = int(reel_info["posterW"])
                poster_h = int(reel_info["posterH"])
                segments = list(reel_info["segments"])
                total_bytes = int(reel_info["bytes"])
                total_mb = round(total_bytes / (1024 * 1024), 2)
                actual_dur = float(reel_info["durSec"])
                total_dur = max(1, int(round(actual_dur)))

                if progress_cb:
                    progress_cb({
                        "stage": "Publishing peek reel…",
                        "clipDone": done_count,
                        "clipTotal": total_items,
                        "pct": 95,
                    })

                clean_items = [
                    {k: v for k, v in it.items() if k not in ("thumbDataUrl", "posterW", "posterH", "_clipPath", "exactDurSec")}
                    for it in processed
                ]
                with self._share_publish_lock:
                    if not overwrite and share_dir.exists():
                        slug = self._resolve_unique_share_slug(shares_base, base_slug, overwrite=False, force_unique=True)
                        share_dir = (shares_base / slug).resolve()
                    public_url = f"{self._share_public_base_url}/{slug}/"
                    html_doc = render_peek_reel_html(
                        title=title,
                        date_label=date_label,
                        summary_meta=summary_meta,
                        include_audio=include_audio,
                        reel_rel=reel_rel,
                        poster_rel=poster_rel,
                        poster_w=poster_w,
                        poster_h=poster_h,
                        total_dur_sec=actual_dur,
                        total_mb=total_mb,
                        segments=segments,
                        workout_rows=workout_rows,
                        pr_count=pr_count,
                        peek_rep_count=peek_rep_count,
                        public_url=public_url,
                        expires_at_ms=expires_at_ms,
                    )
                    (stage_dir / "index.html").write_text(html_doc, encoding="utf-8")
                    manifest_disk = {
                        "ok": True,
                        "slug": slug,
                        "sessionId": session_id,
                        "title": title,
                        "dateLabel": date_label,
                        "summaryMeta": summary_meta,
                        "includeAudio": include_audio,
                        "shareMode": "peek",
                        "peekRepCount": peek_rep_count,
                        "reelRel": reel_rel,
                        "posterRel": poster_rel,
                        "segments": segments,
                        "workoutRows": workout_rows,
                        "prCount": pr_count,
                        "clipCount": len(segments),
                        "skippedCount": skipped,
                        "totalBytes": total_bytes,
                        "totalMb": total_mb,
                        "totalDurSec": total_dur,
                        "createdAtMs": created_at_ms,
                        "expiresAtMs": expires_at_ms,
                        "retentionDays": retention_days,
                        "shareUrl": f"/shares/{slug}/",
                        "publicUrl": public_url,
                        "items": clean_items,
                    }
                    (stage_dir / "share.json").write_text(json.dumps(manifest_disk, indent=2), encoding="utf-8")

                    if overwrite and share_dir.exists():
                        shutil.rmtree(share_dir, ignore_errors=True)
                    stage_dir.replace(share_dir)
                    self._prune_expired_share_dirs_locked(now_ms=created_at_ms)

                manifest = {
                    **manifest_disk,
                    "publicReady": bool(publish and self._share_public_base_url),
                }
            else:
                if progress_cb:
                    progress_cb({
                        "stage": "Publishing share page…",
                        "clipDone": done_count,
                        "clipTotal": total_items,
                        "pct": 95,
                    })

                total_bytes = sum(r["bytes"] for r in processed)
                total_mb = round(total_bytes / (1024 * 1024), 2)
                total_dur = sum(r["durSec"] for r in processed)
                disk_items = [{k: v for k, v in it.items() if k not in ("thumbDataUrl", "posterW", "posterH", "_clipPath", "exactDurSec")} for it in processed]
                ret_items = [{k: v for k, v in it.items() if k not in ("_clipPath", "exactDurSec")} for it in processed]

                with self._share_publish_lock:
                    if not overwrite and share_dir.exists():
                        slug = self._resolve_unique_share_slug(shares_base, base_slug, overwrite=False, force_unique=True)
                        share_dir = (shares_base / slug).resolve()
                    public_url = f"{self._share_public_base_url}/{slug}/"
                    html_doc = render_share_page_html(
                        title=title,
                        date_label=date_label,
                        summary_meta=summary_meta,
                        include_audio=include_audio,
                        share_mode=share_mode,
                        items=ret_items,
                        public_url=public_url,
                        expires_at_ms=expires_at_ms,
                        total_mb=total_mb,
                    )
                    (stage_dir / "index.html").write_text(html_doc, encoding="utf-8")
                    manifest_disk = {
                        "ok": True,
                        "slug": slug,
                        "sessionId": session_id,
                        "title": title,
                        "dateLabel": date_label,
                        "summaryMeta": summary_meta,
                        "includeAudio": include_audio,
                        "shareMode": share_mode,
                        "clipCount": len(processed),
                        "skippedCount": skipped,
                        "totalBytes": total_bytes,
                        "totalMb": total_mb,
                        "totalDurSec": total_dur,
                        "createdAtMs": created_at_ms,
                        "expiresAtMs": expires_at_ms,
                        "retentionDays": retention_days,
                        "shareUrl": f"/shares/{slug}/",
                        "publicUrl": public_url,
                        "items": disk_items,
                    }
                    (stage_dir / "share.json").write_text(json.dumps(manifest_disk, indent=2), encoding="utf-8")

                    if overwrite and share_dir.exists():
                        shutil.rmtree(share_dir, ignore_errors=True)
                    stage_dir.replace(share_dir)
                    self._prune_expired_share_dirs_locked(now_ms=created_at_ms)

                manifest = {
                    **manifest_disk,
                    "items": ret_items,
                    "publicReady": bool(publish and self._share_public_base_url),
                }

            self.log.info(
                "Share build complete: slug=%s clips=%d mb=%.2f publicReady=%s",
                slug, len(processed), total_mb, manifest.get("publicReady"),
            )
            return manifest, 200
        except Exception as exc:
            self.log.exception("create_workout_share failed: %s", exc)
            return {"ok": False, "error": str(exc)}, 500
        finally:
            if stage_dir.exists():
                shutil.rmtree(stage_dir, ignore_errors=True)

    def start_workout_share_job(self, body: dict[str, Any]) -> tuple[dict[str, Any], int]:
        """Run `create_workout_share` asynchronously so phone WebViews/proxies never drop long POSTs."""
        raw_items = body.get("items")
        if not isinstance(raw_items, list) or not raw_items:
            return {"ok": False, "error": "Select at least one clip to share"}, 400
        job_id = uuid.uuid4().hex[:12]
        now_ms = int(time.time() * 1000)
        init_state: dict[str, Any] = {
            "ok": True,
            "jobId": job_id,
            "status": "running",
            "stage": "Starting share build…",
            "clipDone": 0,
            "clipTotal": len(raw_items),
            "pct": 5,
            "createdAtMs": now_ms,
            "updatedAtMs": now_ms,
        }
        with self._share_jobs_lock:
            # Prune old completed jobs > 1h
            cutoff = now_ms - 3_600_000
            for jid in list(self._share_jobs):
                if int(self._share_jobs[jid].get("updatedAtMs") or 0) < cutoff and self._share_jobs[jid].get("status") != "running":
                    self._share_jobs.pop(jid, None)
            self._share_jobs[job_id] = dict(init_state)

        def _on_prog(patch: dict[str, Any]) -> None:
            with self._share_jobs_lock:
                st = self._share_jobs.get(job_id)
                if st and st.get("status") == "running":
                    st.update(patch)
                    st["updatedAtMs"] = int(time.time() * 1000)

        def _run() -> None:
            res, code = self.create_workout_share(body, progress_cb=_on_prog)
            with self._share_jobs_lock:
                st = self._share_jobs.get(job_id)
                if not st:
                    return
                st["updatedAtMs"] = int(time.time() * 1000)
                if code == 200 and res.get("ok"):
                    st["status"] = "done"
                    st["stage"] = "Ready"
                    st["clipDone"] = int(res.get("clipCount") or st.get("clipTotal") or 0)
                    st["pct"] = 100
                    st["result"] = res
                else:
                    st["status"] = "error"
                    st["error"] = str(res.get("error") or f"Share failed (HTTP {code})")
                    st["stage"] = st["error"]

        threading.Thread(target=_run, name=f"armory-share-{job_id[:6]}", daemon=True).start()
        return init_state, 202

    def get_workout_share_job(self, job_id: str) -> tuple[dict[str, Any], int]:
        with self._share_jobs_lock:
            st = self._share_jobs.get(str(job_id or "").strip())
            if st is None:
                return {"ok": False, "error": "Share job not found"}, 404
            return dict(st), 200

    def _get_raw_frame_bgr(self, source_slug: str, *, prefer_live: bool = False) -> np.ndarray | None:
        """Fetch latest uncropped/unrotated BGR frame for `source_slug` from live MJPEG hub or ring TS."""
        if prefer_live:
            live_jpg = self.live_hub.recent_frame(source_slug, max_age_sec=3.0)
            if live_jpg:
                img = cv2.imdecode(np.frombuffer(live_jpg, np.uint8), cv2.IMREAD_COLOR)
                if img is not None:
                    return img
        with self.lock:
            segs = list(self.ring_segments.get(source_slug, []))
        for seg in reversed(segs[-4:]):
            if seg.path.exists():
                cap = cv2.VideoCapture(str(seg.path))
                if cap.isOpened():
                    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
                    ok, frm = (False, None)
                    if total > 1:
                        cap.set(cv2.CAP_PROP_POS_FRAMES, total - 1)
                        ok, frm = cap.read()
                    if not ok or frm is None:
                        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                        ok, frm = cap.read()
                    cap.release()
                    if ok and frm is not None:
                        return frm
        if not prefer_live:
            live_jpg = self.live_hub.recent_frame(source_slug, max_age_sec=3.0)
            if live_jpg:
                img = cv2.imdecode(np.frombuffer(live_jpg, np.uint8), cv2.IMREAD_COLOR)
                if img is not None:
                    return img
        return None

    def _load_bump_state(self) -> None:
        """Restore persisted bump-alert cooldowns so restarts never re-spam recent bump alerts."""
        try:
            if not self.bump_state_path.is_file():
                return
            raw = json.loads(self.bump_state_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return
            last_ntfy = raw.get("lastNtfy")
            if isinstance(last_ntfy, dict):
                self._bump_last_ntfy = {
                    str(k): float(v) for k, v in last_ntfy.items() if isinstance(v, (int, float))
                }
            last_shift = raw.get("lastShiftPx")
            if isinstance(last_shift, dict):
                self._bump_last_shift = {
                    str(k): float(v) for k, v in last_shift.items() if isinstance(v, (int, float))
                }
        except Exception as exc:
            self.log.debug("Failed loading bump state: %s", exc)

    def _save_bump_state_locked(self) -> None:
        """Persist bump-alert cooldown timestamps & last alerted shift atomically."""
        try:
            payload = {
                "lastNtfy": {k: round(float(v), 3) for k, v in self._bump_last_ntfy.items()},
                "lastShiftPx": {k: round(float(v), 1) for k, v in self._bump_last_shift.items()},
            }
            tmp_p = self.bump_state_path.with_suffix(".tmp")
            tmp_p.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            os.replace(tmp_p, self.bump_state_path)
        except Exception as exc:
            self.log.debug("Failed saving bump state: %s", exc)

    def _bump_ref_candidates(self, phys_slug: str) -> list[tuple[Path, np.ndarray]]:
        """Load primary (`<slug>.png`) and optional opposite-lighting (`<slug>_alt.png`) bump baselines."""
        out: list[tuple[Path, np.ndarray]] = []
        for fname in (f"{phys_slug}.png", f"{phys_slug}_alt.png"):
            p = self.bump_refs_root / fname
            if p.is_file():
                im = cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)
                if im is not None and im.size > 0:
                    out.append((p, _ensure_gray_2d(im)))
        return out

    @staticmethod
    def _is_ir_frame(bgr: np.ndarray) -> bool:
        if bgr is None or bgr.ndim != 3 or bgr.shape[2] < 3:
            return True
        small = cv2.resize(bgr, (160, 90), interpolation=cv2.INTER_AREA)
        return float(np.mean(np.abs(small[:, :, 0].astype(np.float32) - small[:, :, 2].astype(np.float32)))) < 2.2

    def capture_bump_baseline(self, camera_name: str | None = None) -> dict[str, Any]:
        """Save crisp 960x540 grayscale baseline PNGs into `bump_refs/<slug>.png` for bump alerts & realign HUD."""
        with self.lock:
            if camera_name:
                target = self._find_camera(camera_name)
                if not target:
                    return {"ok": False, "error": f"Unknown camera: {camera_name}"}
                phys_list = [self._source_camera(target)]
            else:
                phys_list = [p for p in self._physical_cameras() if p.enabled]

        saved: list[str] = []
        for phys in phys_list:
            raw_bgr = self._get_raw_frame_bgr(phys.slug, prefer_live=True)
            if raw_bgr is None:
                continue
            gray = _ensure_gray_2d(raw_bgr)
            small = cv2.resize(gray, BUMP_OVERLAY_SIZE, interpolation=cv2.INTER_AREA)
            out_p = self.bump_refs_root / f"{phys.slug}.png"
            alt_p = self.bump_refs_root / f"{phys.slug}_alt.png"
            if cv2.imwrite(str(out_p), small):
                try:
                    if alt_p.is_file():
                        alt_p.unlink()
                except OSError:
                    pass
                with self.lock:
                    self._bump_strikes[phys.slug] = 0
                    self._bump_last_ntfy.pop(phys.slug, None)
                    self._bump_last_shift.pop(phys.slug, None)
                    self._bump_overlay_cache = {
                        k: v for k, v in self._bump_overlay_cache.items() if k[0] != phys.slug
                    }
                    self._save_bump_state_locked()
                saved.append(phys.slug)
        return {"ok": bool(saved), "saved": saved, "refDims": list(BUMP_OVERLAY_SIZE)}

    def live_bump_alignment(self, camera_name: str) -> dict[str, Any]:
        """Real-time alignment telemetry for the Realign Cam HUD (rotation-proof ORB+RANSAC + 320p fallback)."""
        with self.lock:
            target = self._find_camera(camera_name)
            if not target:
                return {"ok": False, "error": f"Unknown camera: {camera_name}"}
            phys = self._source_camera(target)
            segs = list(self.ring_segments.get(phys.slug, []))

        cands = self._bump_ref_candidates(phys.slug)
        if not cands:
            return {
                "ok": True,
                "slug": phys.slug,
                "name": phys.name,
                "hasRef": False,
                "confident": False,
                "aligned": False,
                "close": False,
                "bumped": False,
                "dxPx": 0.0,
                "dyPx": 0.0,
                "shiftPx": 0.0,
                "dAngle": 0.0,
                "response": 0.0,
                "guide": {"pitch": "ok", "yaw": "ok", "roll": "ok", "pitchPx": 0.0, "yawPx": 0.0, "rollDeg": 0.0},
            }

        primary_path, primary_gray = cands[0]
        ref_mtime_ms = int(primary_path.stat().st_mtime * 1000)
        cur_bgr = self._get_raw_frame_bgr(phys.slug, prefer_live=True)
        if cur_bgr is None:
            return {
                "ok": False,
                "slug": phys.slug,
                "name": phys.name,
                "hasRef": True,
                "refDims": [int(primary_gray.shape[1]), int(primary_gray.shape[0])],
                "refUpdatedMs": ref_mtime_ms,
                "error": "No live frame available",
            }

        native_w = float(self._probe_segment_dims(segs[-1].path)[0]) if (segs and segs[-1].path.exists()) else float(cur_bgr.shape[1])
        best_res: dict[str, Any] | None = None
        for _rp, r_gray in cands:
            cand_res = detect_camera_bump(r_gray, cur_bgr, high_res=True, ref_width=native_w)
            if best_res is None:
                best_res = cand_res
            else:
                b_key = (bool(best_res.get("confident")), best_res.get("method") == "orb", float(best_res.get("response", 0.0)))
                c_key = (bool(cand_res.get("confident")), cand_res.get("method") == "orb", float(cand_res.get("response", 0.0)))
                if c_key > b_key:
                    best_res = cand_res
        res = best_res or {"ok": False, "confident": False}
        dx_px = float(res.get("dxPx", 0.0))
        dy_px = float(res.get("dyPx", 0.0))
        d_ang = float(res.get("dAngle", 0.0))
        confident = bool(res.get("confident", False))
        # Physical camera correction directions (verified by synthetic warp & live landmarks):
        # dy < 0 -> scene moved UP -> camera tilted DOWN -> fix: tilt UP
        # dx < 0 -> scene moved LEFT -> camera panned RIGHT -> fix: pan LEFT
        # dAngle < 0 -> scene rotated CCW -> camera rolled CW -> fix: roll CCW
        pitch = "ok" if (not confident or abs(dy_px) < 4.0) else ("up" if dy_px < 0.0 else "down")
        yaw = "ok" if (not confident or abs(dx_px) < 4.0) else ("left" if dx_px < 0.0 else "right")
        roll = "ok" if (not confident or abs(d_ang) < 0.35) else ("ccw" if d_ang < 0.0 else "cw")
        return {
            **res,
            "slug": phys.slug,
            "name": phys.name,
            "hasRef": True,
            "refDims": [int(primary_gray.shape[1]), int(primary_gray.shape[0])],
            "refUpdatedMs": ref_mtime_ms,
            "guide": {
                "pitch": pitch,
                "yaw": yaw,
                "roll": roll,
                "pitchPx": round(abs(dy_px), 1),
                "yawPx": round(abs(dx_px), 1),
                "rollDeg": round(abs(d_ang), 2),
            },
        }

    def adapt_views_to_current_framing(self, camera_name: str) -> dict[str, Any]:
        """Auto-shift all crops, tilts, and mirror masks on `camera_name` to match its new position, then save baseline."""
        with self.lock:
            target = self._find_camera(camera_name)
            if not target:
                return {"ok": False, "error": f"Unknown camera: {camera_name}"}
            phys = self._source_camera(target)
            segs = list(self.ring_segments.get(phys.slug, []))

        cands = self._bump_ref_candidates(phys.slug)
        if not cands:
            return {"ok": False, "error": "No saved baseline reference to measure shift from"}

        cur_bgr = self._get_raw_frame_bgr(phys.slug, prefer_live=True)
        if cur_bgr is None:
            return {"ok": False, "error": "No live frame available"}
        native_w = float(self._probe_segment_dims(segs[-1].path)[0]) if (segs and segs[-1].path.exists()) else float(cur_bgr.shape[1])

        # High-precision 960x540 ORB+RANSAC across primary & optional alt lighting baselines
        best_orb: dict[str, Any] | None = None
        for _rp, r_gray in cands:
            cand = estimate_rigid_alignment_orb(
                r_gray,
                cur_bgr,
                work_size=BUMP_OVERLAY_SIZE,
                nfeatures=1500,
                ref_width=native_w,
            )
            if cand is not None and (best_orb is None or cand["inliers"] > best_orb["inliers"]):
                best_orb = cand

        w960, h540 = BUMP_OVERLAY_SIZE
        if best_orb is not None:
            mat_960 = best_orb["matrix960"]
            dx_px = float(best_orb["dxPx"])
            dy_px = float(best_orb["dyPx"])
            d_ang = float(best_orb["dAngle"])
            inliers = int(best_orb["inliers"])
            method = "orb"
        else:
            # Fallback: build rigid matrix from 320x180 phase correlation
            ph = detect_camera_bump(cands[0][1], cur_bgr, high_res=False, ref_width=native_w)
            if not ph.get("confident"):
                return {"ok": False, "error": "Camera view unclear or obstructed — step back and retry"}
            dx_px = float(ph["dxPx"])
            dy_px = float(ph["dyPx"])
            d_ang = float(ph["dAngle"])
            scale_to_960 = w960 / max(native_w, 1.0)
            rot_m = cv2.getRotationMatrix2D((w960 / 2.0, h540 / 2.0), -d_ang, 1.0)
            rot_m[0, 2] += dx_px * scale_to_960
            rot_m[1, 2] += dy_px * scale_to_960
            mat_960 = rot_m.astype(np.float64)
            inliers = 0
            method = "phase"

        mat_3 = np.vstack([mat_960, [0.0, 0.0, 1.0]])
        updated_views: list[dict[str, Any]] = []

        with self.lock:
            views = self._views_for_source(phys.slug, enabled_only=False)
            for v in views:
                old_crop = list(v.crop)
                old_tilt = float(v.tilt)
                old_excl = [[[pt[0], pt[1]] for pt in q] for q in v.exclusions]
                new_tilt = normalize_tilt(old_tilt - d_ang)

                r_old, old_fw, old_fh = view_transform_matrix(w960, h540, rotate=v.rotate, tilt=old_tilt)
                r_new, new_fw, new_fh = view_transform_matrix(w960, h540, rotate=v.rotate, tilt=new_tilt)
                comp = r_new @ mat_3 @ np.linalg.inv(r_old)

                def _map_norm(u: float, vv: float) -> tuple[float, float]:
                    vec = comp @ np.array([u * old_fw, vv * old_fh, 1.0], dtype=np.float64)
                    return (
                        max(0.0, min(1.0, float(vec[0]) / float(new_fw))),
                        max(0.0, min(1.0, float(vec[1]) / float(new_fh))),
                    )

                # Shift crop box via its center in exact tilted-view coordinates while preserving dimensions
                if tuple(old_crop) != (0.0, 0.0, 1.0, 1.0):
                    cx = (old_crop[0] + old_crop[2]) / 2.0
                    cy = (old_crop[1] + old_crop[3]) / 2.0
                    cw = old_crop[2] - old_crop[0]
                    ch = old_crop[3] - old_crop[1]
                    ncx, ncy = _map_norm(cx, cy)
                    nx0 = max(0.0, min(1.0 - cw, ncx - cw / 2.0))
                    ny0 = max(0.0, min(1.0 - ch, ncy - ch / 2.0))
                    # Preserve edge-pinned x0=0.0 (e.g. Fly Machine Cam) if still flush with left edge
                    if old_crop[0] <= 0.001 and nx0 <= 0.018:
                        nx0 = 0.0
                    nx1 = min(1.0, nx0 + cw)
                    ny1 = min(1.0, ny0 + ch)
                    v.crop = normalize_crop((round(nx0, 4), round(ny0, 4), round(nx1, 4), round(ny1, 4)))
                v.tilt = new_tilt

                if v.exclusions:
                    shifted_excls = []
                    for q in v.exclusions:
                        pts = [
                            (round(nu, 4), round(nv, 4))
                            for nu, nv in (_map_norm(pt[0], pt[1]) for pt in q)
                        ]
                        shifted_excls.append(pts)
                    v.exclusions = normalize_exclusions(shifted_excls)

                updated_views.append(
                    {
                        "name": v.name,
                        "slug": v.slug,
                        "oldCrop": old_crop,
                        "newCrop": list(v.crop),
                        "oldTilt": old_tilt,
                        "newTilt": float(v.tilt),
                        "exclusionsUpdated": len(old_excl),
                    }
                )
            self.save_config()

        # Refresh 960x540 baseline to current live frame (clears cooldown & stale alt ref)
        base_res = self.capture_bump_baseline(phys.slug)
        if self._started:
            self._trigger_preview_refresh_async()
        self.log.info(
            "Auto-adapted %d view(s) on %s (dx=%+.1fpx, dy=%+.1fpx, roll=%+.2fdeg, method=%s, inliers=%d)",
            len(updated_views),
            phys.name,
            dx_px,
            dy_px,
            d_ang,
            method,
            inliers,
        )
        return {
            "ok": True,
            "slug": phys.slug,
            "name": phys.name,
            "method": method,
            "inliers": inliers,
            "dxPx": round(dx_px, 1),
            "dyPx": round(dy_px, 1),
            "shiftPx": round(math.hypot(dx_px, dy_px), 1),
            "dAngle": round(d_ang, 2),
            "views": updated_views,
            "baselineSaved": bool(base_res.get("ok")),
        }

    def get_bump_overlay_png(self, camera_name: str, mode: str = "edges", color: str = "cyan") -> tuple[bytes | None, str]:
        """Return cached 960x540 transparent wireframe or grayscale ghost PNG for a physical camera baseline."""
        with self.lock:
            target = self._find_camera(camera_name)
            if not target:
                return None, f"Unknown camera: {camera_name}"
            phys = self._source_camera(target)

        ref_path = self.bump_refs_root / f"{phys.slug}.png"
        if not ref_path.is_file():
            return None, "No saved baseline reference"
        mtime_ns = int(ref_path.stat().st_mtime_ns)
        clean_mode = "ghost" if mode == "ghost" else "edges"
        clean_color = color if color in _OVERLAY_COLORS_BGR else "cyan"
        cache_key = (phys.slug, mtime_ns, clean_mode, clean_color)
        with self.lock:
            cached = self._bump_overlay_cache.get(cache_key)
        if cached is not None:
            return cached, ""

        ref_gray = cv2.imread(str(ref_path), cv2.IMREAD_GRAYSCALE)
        if ref_gray is None:
            return None, "Baseline unreadable"
        png_bytes = render_bump_overlay_png(_ensure_gray_2d(ref_gray), mode=clean_mode, color=clean_color)
        if not png_bytes:
            return None, "Failed rendering overlay"
        with self.lock:
            self._bump_overlay_cache = {
                k: v for k, v in self._bump_overlay_cache.items() if k[0] != phys.slug or k[1] == mtime_ns
            }
            self._bump_overlay_cache[cache_key] = png_bytes
        return png_bytes, ""

    def check_camera_bump_background(self, now_s: float) -> list[dict[str, Any]]:
        """Quiet-gym bump guard: 0ms when off; lazily saves baseline, confirms 2x, fires ntfy alert only."""
        with self.lock:
            if not self.bump_alert_ntfy or not self.ntfy_topic:
                return []
            if self.recording and not self.paused:
                return []
            phys_cams = [p for p in self._physical_cameras() if p.enabled]
            topic = self.ntfy_topic

        events: list[dict[str, Any]] = []
        for phys in phys_cams:
            with self.lock:
                views = self._views_for_source(phys.slug, enabled_only=True)
                quiet = all(self.latest_energy.get(v.slug, 0.0) < 1.0 for v in views)
                has_media = (
                    self.cam_connected.get(phys.slug, False)
                    or bool(self.ring_segments.get(phys.slug))
                    or (self.live_hub.recent_frame(phys.slug, max_age_sec=10.0) is not None)
                )
            if not quiet or not has_media:
                continue

            ref_path = self.bump_refs_root / f"{phys.slug}.png"
            if not ref_path.is_file():
                self.capture_bump_baseline(phys.slug)
                continue

            min_interval = 30.0 if self._bump_strikes.get(phys.slug, 0) == 1 else BUMP_CHECK_INTERVAL_SEC
            last_chk = self._bump_last_check.get(phys.slug)
            if last_chk is not None and (now_s - last_chk) < min_interval:
                continue
            self._bump_last_check[phys.slug] = now_s

            ref_gray = cv2.imread(str(ref_path), cv2.IMREAD_GRAYSCALE)
            cur_bgr = self._get_raw_frame_bgr(phys.slug)
            if ref_gray is None or cur_bgr is None:
                continue
            ref_gray = _ensure_gray_2d(ref_gray)

            cands = self._bump_ref_candidates(phys.slug)
            res: dict[str, Any] | None = None
            for _rp, rg in cands:
                cand_r = detect_camera_bump(rg, cur_bgr)
                if res is None or (bool(cand_r.get("ok")), float(cand_r.get("response", 0.0))) > (
                    bool(res.get("ok")),
                    float(res.get("response", 0.0)),
                ):
                    res = cand_r
            if not res or not res.get("ok"):
                continue
            if not res.get("bumped"):
                self._bump_strikes[phys.slug] = 0
                # Lazily capture opposite-lighting companion baseline (<slug>_alt.png) once aligned in a new lighting mode
                alt_path = self.bump_refs_root / f"{phys.slug}_alt.png"
                if (
                    not alt_path.is_file()
                    and float(res.get("shiftPx", 99.0)) <= 4.0
                    and abs(float(res.get("dAngle", 99.0))) <= 0.35
                    and 0.12 <= float(res.get("response", 0.0)) < 0.32
                ):
                    try:
                        g_cur = _ensure_gray_2d(cur_bgr)
                        cv2.imwrite(str(alt_path), cv2.resize(g_cur, BUMP_OVERLAY_SIZE, interpolation=cv2.INTER_AREA))
                    except Exception:
                        pass
                continue

            strikes = self._bump_strikes.get(phys.slug, 0) + 1
            self._bump_strikes[phys.slug] = strikes
            if strikes < 2:
                continue

            self._bump_strikes[phys.slug] = 0
            shift_px = float(res["shiftPx"])
            with self.lock:
                last_n = self._bump_last_ntfy.get(phys.slug)
                last_sh = self._bump_last_shift.get(phys.slug)
                in_cooldown = last_n is not None and 0.0 <= (now_s - last_n) < BUMP_NTFY_COOLDOWN_SEC
                escalated = bool(in_cooldown and last_sh is not None and shift_px >= (last_sh + BUMP_PX_THRESHOLD))
                can_ntfy = bool(topic and ((not in_cooldown) or escalated))
                if can_ntfy:
                    self._bump_last_ntfy[phys.slug] = now_s
                    self._bump_last_shift[phys.slug] = shift_px
                    self._save_bump_state_locked()
            self.log.info(
                "Camera bump detected on %s (%.1fpx, %+.1fdeg); notified=%s%s",
                phys.name,
                shift_px,
                float(res["dAngle"]),
                can_ntfy,
                " (escalated)" if escalated else ("" if can_ntfy else " (cooldown)"),
            )
            if can_ntfy:
                title = f"Armory Cam Bumped: {phys.name}"
                msg = (
                    f"{phys.name} appears bumped ({res['shiftPx']:.0f}px, {res['dAngle']:+.1f}°). "
                    f"Open http://{detect_lan_ip()}:{self.port}/#realign={phys.slug} to realign."
                )
                threading.Thread(
                    target=send_ntfy_alert,
                    args=(topic, title, msg),
                    kwargs={"tags": "movie_camera,warning"},
                    name="ntfy-cam-bump",
                    daemon=True,
                ).start()
            events.append({"slug": phys.slug, "shiftPx": res["shiftPx"], "dAngle": res["dAngle"], "notified": can_ntfy})
        return events

    def calibration_status(self) -> dict[str, Any]:
        """Return unique clean set count (skipping dotfiles & multi-cam duplicates) and milestones."""
        set_key_re = re.compile(r"^(.+_\d{6})_[0-9a-f]{6}\.mp4$", re.IGNORECASE)
        names: set[tuple[str, str]] = set()
        if self.clips_root.exists():
            try:
                with os.scandir(self.clips_root) as it:
                    for ent in it:
                        if not ent.is_dir(follow_symlinks=False):
                            continue
                        try:
                            with os.scandir(ent.path) as sub_it:
                                for f_ent in sub_it:
                                    nm = f_ent.name
                                    low = nm.lower()
                                    if nm.startswith(".") or low.endswith((".tmp", ".vid.mp4")) or not low.endswith(".mp4"):
                                        continue
                                    if f_ent.is_file(follow_symlinks=False):
                                        m = set_key_re.match(nm)
                                        key = m.group(1).lower() if m else low
                                        names.add((ent.name, key))
                        except OSError:
                            pass
            except OSError:
                pass
        clip_count = len(names)

        notified: list[int] = []
        with self._clips_index_lock:
            if self.cal_state_path.is_file():
                try:
                    raw = json.loads(self.cal_state_path.read_text(encoding="utf-8"))
                    notified = [int(x) for x in raw.get("notified", []) if isinstance(x, (int, float))]
                except Exception:
                    notified = []
        next_m = next((m for m in CALIBRATION_MILESTONES if clip_count < m), None)
        cal_sum = self.get_pose_profiles_summary()
        return {
            "clipCount": clip_count,
            "milestones": list(CALIBRATION_MILESTONES),
            "notified": sorted(set(notified)),
            "nextMilestone": next_m,
            "calibratedExercises": int(cal_sum.get("calibratedExercises") or 0),
            "goldenClips": int(cal_sum.get("goldenClips") or 0),
            "poseModel": str(cal_sum.get("poseModel") or resolve_pose_model_path().name),
        }

    def check_calibration_milestones(self) -> list[int]:
        """Retired legacy 5/15/50 clip milestone alert hook (kept no-op for API compatibility)."""
        return []

    def disk_stats(self) -> dict[str, Any]:
        usage = shutil.disk_usage(self.root)
        return {
            "root": str(self.root),
            "freeGb": round(usage.free / (1024**3), 1),
            "totalGb": round(usage.total / (1024**3), 1),
        }

    def backup247_status(self) -> dict[str, Any]:
        with self.lock:
            enabled = bool(self.backup247_enabled)
            raw_root = self.backup247_root
            chunk_sec = int(self.backup247_chunk_sec)
            max_raw_gb = float(self.backup247_max_raw_gb)
            active_cams = [
                slug
                for slug, p in self._backup_procs.items()
                if p is not None and p.poll() is None
            ]
        raw_bytes = 0
        raw_files = 0
        if raw_root.is_dir():
            try:
                for p in raw_root.rglob("*"):
                    if p.is_file() and (p.name.startswith("raw_") or p.name.startswith("raw_aud_")):
                        try:
                            raw_bytes += p.stat().st_size
                            raw_files += 1
                        except OSError:
                            pass
            except OSError:
                pass
        last_run: dict[str, Any] | None = None
        st_path = self.logs_root / "last_compact_status.json"
        if st_path.is_file():
            try:
                last_run = json.loads(st_path.read_text(encoding="utf-8"))
            except Exception:
                pass
        with self._compact_lock:
            compacting = bool(self._compact_running)
            progress = dict(self._compact_progress)
        return {
            "enabled": enabled,
            "rawRoot": str(raw_root),
            "chunkSec": chunk_sec,
            "maxRawGb": max_raw_gb,
            "rawBytes": raw_bytes,
            "rawGb": round(raw_bytes / (1024**3), 2),
            "rawFiles": raw_files,
            "activeBackupCams": sorted(active_cams),
            "compacting": compacting,
            "progress": progress,
            "lastRun": last_run,
        }

    def trigger_backup247_compact(
        self,
        target_date: str = "today",
        *,
        delete_raw: bool = False,
    ) -> dict[str, Any]:
        from datetime import timedelta

        today_str = datetime.now().strftime("%Y-%m-%d")
        raw_d = str(target_date or "today").strip().lower()
        if raw_d == "today":
            day_str = today_str
        elif raw_d == "yesterday":
            day_str = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
        else:
            day_str = str(target_date).strip()[:10]
        allow_delete = bool(delete_raw) and (day_str < today_str)

        with self._compact_lock:
            if self._compact_running:
                return {"ok": True, "alreadyRunning": True, "day": self._compact_progress.get("day", day_str)}
            self._compact_running = True
            self._compact_progress = {"stage": "Starting…", "pct": 2, "day": day_str}

        def _worker() -> None:
            try:
                try:
                    from .nightly_motion_compactor import compact_day
                except ImportError:
                    from nightly_motion_compactor import compact_day

                self.room_audio.flush_now(blocking=True)
                with self.lock:
                    cams = list(self.cameras)
                    raw_root = self.backup247_root

                def _cb(stage: str, pct: int) -> None:
                    with self._compact_lock:
                        self._compact_progress = {"stage": stage, "pct": int(pct), "day": day_str}

                compact_day(
                    self.root,
                    raw_root,
                    day_str,
                    cameras=cams,
                    room_audio=self.room_audio,
                    thumb_store=self.thumb_store,
                    ffmpeg_bin=self.ffmpeg,
                    ffprobe_bin=self.ffprobe,
                    delete_raw=allow_delete,
                    progress_cb=_cb,
                )
                self._tape_dir_cache.pop(f"motion_{day_str}", None)
                self._timeline_cache.clear()
            except Exception as exc:
                self.log.exception("On-demand 24/7 compact error (%s): %s", day_str, exc)
            finally:
                with self._compact_lock:
                    self._compact_running = False

        threading.Thread(target=_worker, name=f"compact-{day_str}", daemon=True).start()
        return {"ok": True, "started": True, "day": day_str, "deleteRaw": allow_delete}

    def status_snapshot(self) -> dict[str, Any]:
        with self.lock:
            cams = [
                {
                    "name": c.name,
                    "slug": c.slug,
                    "sourceSlug": c.source_slug,
                    "enabled": c.enabled,
                    "defish": c.defish,
                    "connected": self._is_source_connected_locked(self._source_slug_for(c)),
                    "standby": bool((not self.motion_record_247) and (not self._cameras_needed_locked())),
                    "backup247Active": bool(
                        (self._source_slug_for(c) in self._backup_procs)
                        and self._backup_procs[self._source_slug_for(c)].poll() is None
                    ),
                    "watchdogRestarts": int(self._cam_watchdog_restarts.get(self._source_slug_for(c), 0)),
                    "latestEnergy": float(self.latest_energy.get(c.slug, 0.0)),
                    "motionThreshold": c.motion_threshold,
                    "ringSegments": len(
                        self.ring_segments.get(c.slug) or self.ring_segments.get(self._source_slug_for(c), [])
                    ),
                }
                for c in self.cameras
            ]
            wb_cfg = WallboardConfig.from_dict(self.wallboard_cfg.to_dict())
            wb_url = self.effective_wallboard_url()
            rec = self.recording
            paused = self.paused
            bump_alert_ntfy = self.bump_alert_ntfy
            motion_record_247 = self.motion_record_247
            backup247_enabled = self.backup247_enabled
            last_poll_ok_ms = self._last_poll_ok_ms

        wb_status = {
            **self.adb.status_dict(wb_cfg),
            **self.wallboard.status_dict(),
            "wallboardUrl": wb_url,
            "wakeOnStart": wb_cfg.wake_on_start,
            "sleepOnStop": wb_cfg.sleep_on_stop,
            "idleSleepSec": wb_cfg.idle_sleep_sec,
            "displayClient": wb_cfg.display_client,
            "enabled": wb_cfg.enabled,
        }
        return {
            "service": "armory-cam",
            "serverEpochMs": int(time.time() * 1000),
            "lastPollOkMs": last_poll_ok_ms,
            "recording": rec,
            "paused": paused,
            "bumpAlertNtfy": bump_alert_ntfy,
            "motionRecord247": motion_record_247,
            "backup247Enabled": backup247_enabled,
            "backup247": self.backup247_status(),
            "disk": self.disk_stats(),
            "calibration": self.calibration_status(),
            "preview": self.preview_drive_info(),
            "armedClip": self.active_server_armed_clip(),
            "cameras": cams,
            "wallboard": wb_status,
            "voice": self.voice.status_dict(),
            "clickerConfig": self.clicker_config_status(),
            "houseAudio": self.house_audio.status_dict(live_probe=False),
            "displays": self.displays.status_dict(live_probe=False),
            "shows": self.shows.status_summary(),
            "cardioNodes": self.cardio_nodes.status_dict(),
        }

    def _wallboard_spin_active(self) -> dict[str, Any]:
        try:
            raw = self.wallboard.current_state_json()
            if not raw:
                return {"workoutActive": False}
            obj = json.loads(raw)
            if not isinstance(obj, dict):
                return {"workoutActive": False}
            return {
                "workoutActive": bool(obj.get("workoutActive") or self.wallboard.workout_active),
                "equipment": obj.get("equipment") or "",
                "mode": obj.get("mode") or "",
                "title": obj.get("title") or obj.get("programName") or "",
                "watts": obj.get("watts"),
                "rpm": obj.get("rpm") or obj.get("cadence"),
            }
        except Exception:
            return {"workoutActive": False}

    def _wake_wallboard_sync(self, force: bool = True) -> dict[str, Any]:
        with self.lock:
            cfg = WallboardConfig.from_dict(self.wallboard_cfg.to_dict())
            url = self.effective_wallboard_url()
        if self.wallboard.clear_stale_active(cfg.idle_sleep_sec):
            self.voice.set_wallboard_active(False)
        return self.adb.wake_and_launch(cfg, url, force=force)

    def _ensure_wallboard_sync(self) -> dict[str, Any]:
        with self.lock:
            cfg = WallboardConfig.from_dict(self.wallboard_cfg.to_dict())
            url = self.effective_wallboard_url()
        if self.wallboard.clear_stale_active(cfg.idle_sleep_sec):
            self.voice.set_wallboard_active(False)
        return self.adb.ensure_awake_and_launched(cfg, url)

    def _ensure_gym_lights_on(self) -> dict[str, Any]:
        res = self.shows._fire_lights_state(
            True,
            zone="all",
            tag="lights_on",
            label="(ALL LIGHTS ON)",
        )
        return {"target": "lights", "action": "on", **res}

    def _sleep_wallboard_sync(self) -> dict[str, Any]:
        with self.lock:
            cfg = WallboardConfig.from_dict(self.wallboard_cfg.to_dict())
        return self.adb.schedule_sleep(cfg, delay_sec=0.0, reason="display_off")

    def _fetch_matter_bridge_status(self, *, force: bool = False) -> dict[str, Any] | None:
        """Fetch Matter Bridge (:8787/api/status) with a short 2s cache for live Armory Lights/Fan states."""
        with self._matter_bridge_lock:
            now_m = time.monotonic()
            if not force and self._matter_bridge_cache is not None and (now_m - self._matter_bridge_mono) < 2.0:
                return copy.deepcopy(self._matter_bridge_cache)
        if self._matter_fetch_fn is None and not self._voice_autostart:
            return None
        url = "http://127.0.0.1:8787/api/status"
        try:
            if self._matter_fetch_fn is not None:
                data = self._matter_fetch_fn(url, 0.6)
            else:
                req = urllib.request.Request(url, method="GET")
                with urllib.request.urlopen(req, timeout=0.6) as resp:
                    data = json.loads(resp.read().decode("utf-8", errors="replace"))
            if isinstance(data, dict):
                with self._matter_bridge_lock:
                    self._matter_bridge_cache = copy.deepcopy(data)
                    self._matter_bridge_mono = time.monotonic()
                return data
        except Exception:
            pass
        return None

    def _enrich_denon_monitor_out(self, st: dict[str, Any]) -> dict[str, Any]:
        if isinstance(st, dict) and st.get("ok") and not st.get("monitorOut"):
            mon = str(getattr(self.displays, "last_denon_monitor_out", "") or "").strip().upper()
            st["monitorOut"] = mon or (
                "AUTO" if bool((self.displays.last_spin_info or {}).get("powerMode") == "PowerOn") else "1"
            )
        return st

    def get_room_state(self, *, force: bool = False) -> dict[str, Any]:
        """Return unified Armory Room state (Denon audio, Matter Bridge lights/fans, displays/wallboard)."""
        audio = self._enrich_denon_monitor_out(self.house_audio.denon.get_live_remote_state(force=force))
        mb = self._fetch_matter_bridge_status(force=force)

        lights_on: bool | None = None
        lights_available = bool(self.shows.fx_hooks.resolve_lights_urls(True, "all"))
        fans: list[dict[str, Any]] = []
        seen_fan_ids: set[str] = set()

        if isinstance(mb, dict):
            peers = mb.get("directPeers") if isinstance(mb.get("directPeers"), list) else []
            devices = mb.get("devices") if isinstance(mb.get("devices"), list) else []
            for peer in peers:
                if not isinstance(peer, dict):
                    continue
                pid = str(peer.get("id") or peer.get("peerId") or "").strip()
                pname = str(peer.get("productName") or pid).strip()
                if pid == "armory_lights":
                    lights_available = True
                    if peer.get("onOff") is not None:
                        lights_on = bool(peer.get("onOff"))
                elif "fan" in pid.lower() or "fan" in pname.lower():
                    if pid and pid not in seen_fan_ids:
                        seen_fan_ids.add(pid)
                        fans.append({
                            "id": pid,
                            "label": pname or pid,
                            "type": "toggle",
                            "on": bool(peer.get("onOff")) if peer.get("onOff") is not None else None,
                            "available": True,
                        })
            for dev in devices:
                if not isinstance(dev, dict):
                    continue
                did = str(dev.get("id") or "").strip()
                dname = str(dev.get("name") or did).strip()
                dgrp = str(dev.get("group") or "").strip().lower()
                if (
                    did
                    and did not in seen_fan_ids
                    and ("fan" in did.lower() or "fan" in dname.lower())
                    and dgrp in ("armory", "gym", "basement", "")
                ):
                    seen_fan_ids.add(did)
                    st_obj = dev.get("state") if isinstance(dev.get("state"), dict) else {}
                    levels = dev.get("levels") if isinstance(dev.get("levels"), list) else None
                    entry: dict[str, Any] = {
                        "id": did,
                        "label": dname,
                        "type": "levels" if levels else "toggle",
                        "on": bool(st_obj.get("on")) if st_obj.get("on") is not None else None,
                        "available": True,
                    }
                    if levels:
                        entry["levels"] = [str(x) for x in levels]
                        entry["level"] = str(st_obj.get("level") or "")
                    fans.append(entry)

        d_cfg = self.displays.get_config()
        hdmi_out = str(
            audio.get("monitorOut")
            or getattr(self.displays, "last_denon_monitor_out", "")
            or "AUTO"
        ).strip().upper()
        with self.lock:
            wb_cfg = WallboardConfig.from_dict(self.wallboard_cfg.to_dict())

        return {
            "ok": True,
            "audio": audio,
            "lights": [
                {
                    "id": "armory_lights",
                    "label": "Gym Lights",
                    "type": "toggle",
                    "on": lights_on,
                    "available": lights_available,
                }
            ],
            "fans": fans,
            "displays": {
                "hdmiOut": hdmi_out,
                "mainTv": {"label": "Main TV", "available": bool(d_cfg.primary.host)},
                "spinTv": {
                    "label": "Spin TV",
                    "available": bool(d_cfg.spin.host),
                    "power": str((self.displays.last_spin_info or {}).get("powerMode") or ""),
                },
                "wallboard": {
                    "label": "Wallboard",
                    "available": bool(wb_cfg.enabled and wb_cfg.fire_tv_host),
                },
            },
            "fullRemotePath": "/denon",
        }

    def execute_room_action(self, body: dict[str, Any]) -> tuple[dict[str, Any], int]:
        """Dispatch a unified Room action (audio, lights, displays, or fans) and return updated room state."""
        if not isinstance(body, dict):
            return {"ok": False, "error": "Invalid payload"}, 400
        domain = str(body.get("domain") or "").strip().lower()
        action = str(body.get("action") or "").strip().lower()
        if not domain or not action:
            return {"ok": False, "error": "Provide domain and action"}, 400

        res: dict[str, Any] = {"ok": False, "error": f"Unsupported action: {domain}:{action}"}
        code = 400

        if domain == "audio":
            denon = self.house_audio.denon
            if action == "preset":
                res = denon.apply_audio_preset(
                    str(body.get("preset") or ""),
                    blast_guard=bool(body.get("blastGuard", True)),
                )
                self.house_audio.invalidate_probe_cache()
                err = str(res.get("error") or "")
                code = 200 if res.get("ok") else (400 if "Unknown" in err else 502)
            elif action == "volume_set":
                try:
                    raw_val = float(body.get("value"))  # type: ignore[arg-type]
                except (TypeError, ValueError):
                    return {"ok": False, "error": "Invalid volume value"}, 400
                max_abs = float(getattr(denon, "_mvmax_abs", 80.0) or 80.0)
                clamped = round(max(20.0, min(max_abs, raw_val)) * 2.0) / 2.0
                res = denon.send_remote_commands([vol_abs_to_denon_mv(clamped)])
                self.house_audio.invalidate_probe_cache()
                res["message"] = f"Vol {int(clamped) if clamped.is_integer() else clamped}" if res.get("ok") else res.get("error")
                code = 200 if res.get("ok") else 502
            elif action == "volume_step":
                try:
                    delta = float(body.get("delta"))  # type: ignore[arg-type]
                except (TypeError, ValueError):
                    return {"ok": False, "error": "Invalid volume delta"}, 400
                base_raw = body.get("baseAbs")
                if base_raw is not None:
                    try:
                        cur_abs = float(base_raw)
                    except (TypeError, ValueError):
                        cur_abs = None
                else:
                    cur_abs = None
                if cur_abs is None:
                    live_st = denon.get_live_remote_state()
                    if not live_st.get("ok"):
                        return {"ok": False, "error": str(live_st.get("error") or "Denon unreachable")}, 502
                    raw_v = live_st.get("volumeAbs")
                    cur_abs = float(raw_v) if raw_v is not None else None
                if cur_abs is None:
                    return {"ok": False, "error": "Denon volume unknown"}, 400
                max_abs = float(getattr(denon, "_mvmax_abs", 80.0) or 80.0)
                nxt = round(max(20.0, min(max_abs, cur_abs + delta)) * 2.0) / 2.0
                res = denon.send_remote_commands([vol_abs_to_denon_mv(nxt)])
                self.house_audio.invalidate_probe_cache()
                res["message"] = f"Vol {int(nxt) if nxt.is_integer() else nxt}" if res.get("ok") else res.get("error")
                code = 200 if res.get("ok") else 502
            elif action == "mute":
                muted = bool(body.get("muted", True))
                res = denon.send_remote_commands(["MUON" if muted else "MUOFF"])
                self.house_audio.invalidate_probe_cache()
                res["message"] = "Muted" if muted else "Unmuted"
                code = 200 if res.get("ok") else 502
            elif action == "power":
                want_on = bool(body.get("on", True))
                res = denon.send_remote_commands(["PWON" if want_on else "PWSTANDBY"])
                self.house_audio.invalidate_probe_cache()
                res["message"] = "Denon Power ON" if want_on else "Denon Standby"
                code = 200 if res.get("ok") else 502

        elif domain == "lights":
            if action in ("on", "off", "toggle"):
                if action == "toggle":
                    cur = self.get_room_state(force=True)["lights"][0].get("on")
                    want_on = not bool(cur)
                else:
                    want_on = (action == "on")
                res = self.shows._fire_lights_state(
                    want_on,
                    zone="all",
                    tag=("lights_on" if want_on else "lights_off"),
                    label=("(LIGHTS ON)" if want_on else "(LIGHTS OFF)"),
                )
                if res.get("skipped") and (self._matter_trigger_fn is not None or self._voice_autostart):
                    fallback_url = f"http://127.0.0.1:8787/api/armory-lights?on={'1' if want_on else '0'}"
                    try:
                        if self._matter_trigger_fn is not None:
                            ok_fb = bool(self._matter_trigger_fn(fallback_url, {"on": want_on}))
                        else:
                            req = urllib.request.Request(fallback_url, method="POST", data=b"")
                            with urllib.request.urlopen(req, timeout=2.0) as resp:
                                ok_fb = resp.status < 400
                        res = {"ok": ok_fb, "zone": "all", "on": want_on, "fallbackUrl": fallback_url}
                    except Exception as exc:
                        res = {"ok": False, "zone": "all", "on": want_on, "error": str(exc)}
                with self._matter_bridge_lock:
                    self._matter_bridge_mono = 0.0
                res["message"] = "Gym Lights ON" if want_on else "Gym Lights OFF"
                code = 200 if res.get("ok") else 502

        elif domain == "displays":
            if action in ("monitor1", "monitor2", "monitor_auto"):
                res = self.displays.execute("avr", action)
                self.house_audio.invalidate_probe_cache()
                labels = {"monitor1": "HDMI: Main TV", "monitor2": "HDMI: Spin TV", "monitor_auto": "HDMI: Both"}
                res["message"] = labels.get(action, action) if res.get("ok") else res.get("error")
                code = 200 if res.get("ok") else 502
            elif action in ("wallboard_on", "wallboard_off"):
                sub = "on" if action == "wallboard_on" else "off"
                res = self.displays.execute("wallboard", sub)
                res["message"] = ("Wallboard waking" if sub == "on" else "Wallboard sleeping") if res.get("ok") else res.get("error")
                code = 200 if res.get("ok") else 502
            elif action in ("spin_on", "spin_off"):
                sub = "on" if action == "spin_on" else "off"
                res = self.displays.execute("spin", sub)
                code = 200 if res.get("ok") else 502
            elif action in ("tv_on", "tv_off"):
                sub = "on" if action == "tv_on" else "off"
                res = self.displays.execute("tv", sub)
                code = 200 if res.get("ok") else 502

        elif domain == "fans":
            fan_id = str(body.get("id") or "").strip()
            room_snap = self.get_room_state()
            fan_match = next((f for f in room_snap.get("fans", []) if f.get("id") == fan_id), None)
            if not fan_match:
                return {"ok": False, "error": f"Fan not configured: {fan_id}", "room": room_snap}, 400
            if self._matter_trigger_fn is not None or self._voice_autostart:
                payload: dict[str, Any] = {"id": fan_id}
                if action in ("on", "off"):
                    payload["on"] = (action == "on")
                elif action == "level":
                    payload["level"] = str(body.get("level") or "")
                try:
                    if self._matter_trigger_fn is not None:
                        ok_f = bool(self._matter_trigger_fn("http://127.0.0.1:8787/api/trigger", payload))
                    else:
                        req = urllib.request.Request(
                            "http://127.0.0.1:8787/api/trigger",
                            method="POST",
                            data=json.dumps(payload).encode("utf-8"),
                            headers={"Content-Type": "application/json"},
                        )
                        with urllib.request.urlopen(req, timeout=2.0) as resp:
                            ok_f = resp.status < 400
                    with self._matter_bridge_lock:
                        self._matter_bridge_mono = 0.0
                    res = {"ok": ok_f, "id": fan_id, "action": action, "message": f"{fan_match.get('label', fan_id)} updated"}
                    code = 200 if ok_f else 502
                except Exception as exc:
                    res = {"ok": False, "error": str(exc)}
                    code = 502

        room_state = self.get_room_state(force=(domain in ("lights", "fans")))
        out = {
            **res,
            "room": room_state,
        }
        return out, code

    def arm_server_clip(self, camera: str | None = None, guest: bool = False) -> dict[str, Any]:
        """Idempotently arm OptiPlex server-hosted clip recording, preserving the original start timestamp."""
        now_ms = int(time.time() * 1000)
        with self.lock:
            cur = self.server_armed_clip
            if (
                isinstance(cur, dict)
                and (now_ms - int(cur.get("armedAtMs") or 0)) < 300_000
                and bool(cur.get("guest")) == bool(guest)
            ):
                if camera:
                    cur["camera"] = camera
                return dict(cur)
            entry = {
                "armedAtMs": now_ms,
                "camera": camera,
                "guest": bool(guest),
                "sessionId": self.active_session_id or "",
            }
            self.server_armed_clip = entry
            if self.recording:
                self._session_last_activity_mono = time.monotonic()
            return dict(entry)

    def clear_server_armed_clip(self) -> dict[str, Any] | None:
        with self.lock:
            cur = self.server_armed_clip
            self.server_armed_clip = None
            return dict(cur) if isinstance(cur, dict) else None

    def cancel_auto_clip(self, session_id: str | None, set_id: str | None) -> bool:
        """Signal any in-flight `auto_clip_recent` scan for `(session_id, set_id)` to abort cleanly."""
        sid = str(session_id or "").strip()
        clean_set = str(set_id or "").strip()
        if not sid or not clean_set:
            return False
        with self._clip_dedup_lock:
            evs = list(self._inflight_auto_cancels.get((sid, clean_set)) or [])
            for ev in evs:
                ev.set()
            return bool(evs)

    def _schedule_armed_clip_fallback(
        self,
        *,
        armed_at_ms: int,
        camera: str | None = None,
        delay_sec: float = 4.0,
    ) -> None:
        """If phone misses 'done', auto-cut the armed clip on OptiPlex so footage is never lost."""
        def _fallback() -> None:
            if self._stop_event.is_set():
                return
            cur = self.active_server_armed_clip()
            if not cur or int(cur.get("armedAtMs") or 0) != int(armed_at_ms):
                return
            clips = self.cut_server_armed_or_recent_clip(mode="armed", camera=camera)
            if clips and self.voice.cfg.speaker_readback:
                self.voice.speak_confirmation("Clip saved")

        t = threading.Timer(max(0.5, float(delay_sec)), _fallback)
        t.daemon = True
        t.start()

    def active_server_armed_clip(self, max_age_ms: int = 300_000) -> dict[str, Any] | None:
        now_ms = int(time.time() * 1000)
        with self.lock:
            cur = self.server_armed_clip
            if not isinstance(cur, dict):
                return None
            if (now_ms - int(cur.get("armedAtMs") or 0)) >= max_age_ms:
                self.server_armed_clip = None
                return None
            return dict(cur)

    def cut_server_armed_or_recent_clip(self, *, mode: str = "armed", camera: str | None = None) -> list[dict[str, Any]]:
        """Cut a clip directly on OptiPlex when saving an armed clip or 'clip that' without the phone app."""
        now_ms = int(time.time() * 1000)
        armed = self.clear_server_armed_clip()
        with self.lock:
            enabled_cams = [c.name for c in self.cameras if c.enabled]
            active_sid = self.active_session_id or ""
            active_name = self.active_session_name or ""

        if mode == "armed":
            if not armed:
                return []
            start_ms = int(armed["armedAtMs"])
            end_ms = max(start_ms + 1000, now_ms)
            cam = camera or armed.get("camera")
            cams = [cam] if cam else (enabled_cams[:2] if enabled_cams else ["Rack Cam"])
            ex_name = "Guest Clip" if armed.get("guest") else (active_name or "Gym Clip")
            sid = str(armed.get("sessionId") or active_sid or f"motion_{datetime.now().strftime('%Y-%m-%d')}")
            return self.cut_clips_multi(
                session_id=sid,
                ex_name=ex_name,
                start_ms=start_ms,
                end_ms=end_ms,
                cameras=cams,
            )

        # mode == "clip_last"
        if armed and (now_ms - int(armed.get("armedAtMs") or 0)) >= 2000:
            start_ms = int(armed["armedAtMs"])
            end_ms = max(start_ms + 1000, now_ms)
            cam = camera or armed.get("camera")
            ex_name = "Guest Clip" if armed.get("guest") else (active_name or "Gym Clip")
            sid = str(armed.get("sessionId") or active_sid or f"motion_{datetime.now().strftime('%Y-%m-%d')}")
        else:
            start_ms = now_ms - 25_000
            end_ms = now_ms
            cam = camera
            ex_name = active_name or "Gym Clip"
            sid = active_sid or f"motion_{datetime.now().strftime('%Y-%m-%d')}"
        cams = [cam] if cam else ["Rack Cam"]
        return self.cut_clips_multi(
            session_id=sid,
            ex_name=ex_name,
            start_ms=start_ms,
            end_ms=end_ms,
            cameras=cams,
        )

    def _match_local_voice_command_key(self, transcript: str) -> str | None:
        """Pure read-only (<0.1 ms, zero side-effect) matcher for Stage-1 ASR local-command fast-path."""
        txt = str(transcript or "").strip()
        if not txt:
            return None
        wake = self.voice.cfg.wake_word
        workout_active = bool(self.voice.context_active or self.voice.wallboard_active)
        show_running = bool(self.shows.is_active())
        show_match = self.shows.match_voice_command(txt, wake_word=wake, workout_active=bool(self.voice.context_active))
        if show_match:
            act = str(show_match.get("action") or "fire")
            if act == "lights" and show_running:
                return None
            sid = str(show_match.get("showId") or show_match.get("zone") or "")
            return f"show:{act}:{sid}:{show_match.get('on', '')}"
        if show_running:
            return None
        ck_tail = " ".join(re.sub(r"[^a-z0-9\s]+", " ", strip_wake_word(txt, wake).lower()).split())
        if ck_tail in ("cancel", "cancel that", "cancel it") and self.wallboard.has_active_replay():
            return "wallboard:close_replay"
        if ck_tail and re.match(
            r"^(?:please\s+)?(?:launch|open|show|pull\s+up|bring\s+up|start)(?:\s+the)?\s+(?:armory\s+|workout\s+|lift(?:ing)?\s+)?remote(?:\s+(?:control|app|page|screen|ui))?(?:\s+(?:now|please))?$",
            ck_tail,
        ):
            return "remote:launch"
        if ck_tail and re.match(
            r"^(?:please\s+)?(?:sleep(?:\s+the)?\s+(?:armory\s+)?(?:clicker|button)|put(?:\s+the)?\s+(?:armory\s+)?(?:clicker|button)\s+to\s+sleep|(?:armory\s+)?(?:clicker|button)\s+(?:to\s+)?sleep|(?:turn|power|shut)\s+off(?:\s+the)?\s+(?:armory\s+)?(?:clicker|button)|(?:turn|power|shut)(?:\s+the)?\s+(?:armory\s+)?(?:clicker|button)\s+(?:off|down))(?:\s+(?:now|please))?$",
            ck_tail,
        ):
            return "clicker:sleep"
        diag_cmd = parse_diagnostic_voice_command(txt, wake_word=wake)
        if diag_cmd:
            return f"diag:{diag_cmd.get('mode', 'quick')}"
        parsed = parse_display_voice_command(txt, wake_word=wake, workout_active=workout_active)
        if parsed:
            return f"display:{parsed.get('target', '')}:{parsed.get('action', '')}"
        cam_cmd = parse_camera_voice_command(txt, wake_word=wake)
        if cam_cmd:
            act = str(cam_cmd.get("action") or "")
            if act == "commit_done" and self.active_server_armed_clip() is None:
                return None
            return f"cam:{act}:{cam_cmd.get('camera') or ''}"
        return None

    def _handle_local_voice_command(self, transcript: str) -> dict[str, Any] | None:
        self.room_audio.mark_activity(hold_sec=60.0)
        show_running = bool(self.shows.is_active())
        show_match = self.shows.match_voice_command(
            transcript,
            wake_word=self.voice.cfg.wake_word,
            workout_active=bool(self.voice.context_active),
        )
        if show_match:
            if show_match.get("action") == "stop":
                self.shows.stop_active_show(restore_wallboard=True)
                return {
                    "handled": True,
                    "ok": True,
                    "target": "show",
                    "action": "stop",
                    "speech": "Show stopped",
                    "ackText": "⏹ Show stopped",
                }
            if show_match.get("action") == "lights":
                if show_running:
                    return None
                zone = str(show_match.get("zone") or "all")
                want_on = bool(show_match.get("on", True))
                res = self.shows._fire_lights_state(
                    want_on,
                    zone=zone,
                    tag=("lights_on" if want_on else "lights_off"),
                    label=f"({zone.upper()} LIGHTS {'ON' if want_on else 'OFF'})",
                )
                z_label = {"rack": "Rack lights", "smith": "Smith lights"}.get(zone, "House lights")
                state_word = "on" if want_on else "off"
                if res.get("skipped"):
                    speech = f"{z_label} relay IP not configured"
                    ack = f"⚠ {speech}"
                    ok = False
                else:
                    ok = bool(res.get("ok"))
                    speech = f"{z_label} {state_word}" if ok else f"{z_label} command failed"
                    ack = f"💡 {speech}" if ok else f"✗ {speech}"
                return {
                    "handled": True,
                    "ok": ok,
                    "target": "lights",
                    "zone": zone,
                    "on": want_on,
                    "speech": speech,
                    "ackText": ack,
                    "result": res,
                }
            res = self.shows.fire_show(
                str(show_match.get("showId") or ""),
                async_run=True,
                source="voice",
                caller=transcript[:120],
            )
            ok = bool(res.get("ok"))
            return {
                "handled": True,
                "ok": ok,
                "target": "show",
                "showId": show_match.get("showId", ""),
                "action": "fire",
                "speech": "",  # Keep S330 TTS silent so drop-in audio hits uninterrupted
                "ackText": f"🔥 {show_match.get('showName', 'Show')}" if ok else f"✗ {res.get('error', 'Show failed')}",
                "result": res,
            }

        if show_running:
            return None

        ck_tail = " ".join(
            re.sub(r"[^a-z0-9\s]+", " ", strip_wake_word(transcript, self.voice.cfg.wake_word).lower()).split()
        )
        if ck_tail in ("cancel", "cancel that", "cancel it") and self.wallboard.has_active_replay():
            self.wallboard.set_replay(None, dismiss=True)
            return {
                "handled": True,
                "ok": True,
                "target": "wallboard",
                "action": "close_replay",
                "speech": "Closing video",
                "ackText": "Closing TV replay…",
            }
        if ck_tail and re.match(
            r"^(?:please\s+)?(?:launch|open|show|pull\s+up|bring\s+up|start)(?:\s+the)?\s+(?:armory\s+|workout\s+|lift(?:ing)?\s+)?remote(?:\s+(?:control|app|page|screen|ui))?(?:\s+(?:now|please))?$",
            ck_tail,
        ):
            res = self.launch_workout_remote(switch_tv=True)
            ok = bool(res.get("ok"))
            return {
                "handled": True,
                "ok": ok,
                "alwaysReadback": True,
                "target": "remote",
                "action": "launch",
                "speech": "Launching remote" if ok else "Could not launch remote",
                "ackText": "📱 Launching Workout Remote" if ok else "✗ Remote launch failed",
                "result": res,
            }
        if ck_tail and re.match(
            r"^(?:please\s+)?(?:sleep(?:\s+the)?\s+(?:armory\s+)?(?:clicker|button)|put(?:\s+the)?\s+(?:armory\s+)?(?:clicker|button)\s+to\s+sleep|(?:armory\s+)?(?:clicker|button)\s+(?:to\s+)?sleep|(?:turn|power|shut)\s+off(?:\s+the)?\s+(?:armory\s+)?(?:clicker|button)|(?:turn|power|shut)(?:\s+the)?\s+(?:armory\s+)?(?:clicker|button)\s+(?:off|down))(?:\s+(?:now|please))?$",
            ck_tail,
        ):
            self.trigger_clicker_sleep_async(reason="voice_command")
            return {
                "handled": True,
                "ok": True,
                "target": "clicker",
                "action": "sleep",
                "speech": "Clicker sleeping",
                "ackText": "🌙 Clicker sleeping",
            }

        diag_cmd = parse_diagnostic_voice_command(transcript, wake_word=self.voice.cfg.wake_word)
        if diag_cmd:
            diag_mode = str(diag_cmd.get("mode") or "quick")
            last_meta = self.voice.last_local_meta() if hasattr(self.voice, "last_local_meta") else {}
            heard_source = str(last_meta.get("source") or "")
            if diag_mode == "full":
                return {
                    "handled": True,
                    "ok": True,
                    "alwaysReadback": True,
                    "allowRepeat": True,
                    "target": "diagnostics",
                    "action": "full",
                    "speech": "Running quick diagnostics",
                    "ackText": "🩺 Running quick diagnostics…",
                    "followUpFn": lambda src=heard_source: self._build_voice_diagnostic_report(
                        mode="full",
                        source=src,
                        live_probe=True,
                    ),
                }
            rep = self._build_voice_diagnostic_report(mode="quick", source=heard_source, live_probe=False)
            return {
                "handled": True,
                "ok": bool(rep.get("ok", True)),
                "alwaysReadback": True,
                "allowRepeat": True,
                "target": "diagnostics",
                "action": "quick",
                "speech": str(rep.get("speech") or "Loud and clear."),
                "ackText": str(rep.get("ackText") or "🩺 Voice test OK"),
                "result": rep,
            }

        parsed = parse_display_voice_command(
            transcript,
            wake_word=self.voice.cfg.wake_word,
            workout_active=bool(self.voice.context_active or self.voice.wallboard_active),
        )
        if parsed:
            targets = parsed.get("targets") or [parsed["target"]]
            if parsed["target"] == "close_gym" or (parsed["target"] == "gym" and parsed["action"] == "off"):
                self.shows.disarm_show(restore_wallboard=False)
            if parsed["target"] == "multi" and isinstance(targets, list) and len(targets) > 1:
                res = self.displays.execute_many(targets, parsed["action"])
            else:
                res = self.displays.execute(parsed["target"], parsed["action"])
            if parsed["target"] == "avr" and res.get("ok"):
                self.house_audio.invalidate_probe_cache()
            if parsed["target"] in ("open_gym", "close_gym"):
                failed = list(res.get("failedTargets") or [])
                if not failed and isinstance(res.get("results"), dict):
                    failed = [
                        k for k, sub in res["results"].items()
                        if isinstance(sub, dict) and not sub.get("ok") and not sub.get("skipped")
                    ]
                if failed:
                    self.log.warning(
                        "Display macro %s partial failure (%s): %s",
                        parsed["target"],
                        ", ".join(failed),
                        res.get("results"),
                    )
            silent = bool(parsed.get("silent"))
            ok = bool(res.get("ok"))
            raw_speech = str(res.get("speech") or parsed.get("speech") or "").strip()
            err_msg = str(res.get("error") or "Display command failed").strip()
            speech = "" if silent else (raw_speech if ok else err_msg)
            ack_label = raw_speech or str(res.get("message") or "Done").strip()
            return {
                "handled": True,
                "ok": ok,
                "target": parsed["target"],
                "targets": targets,
                "action": parsed["action"],
                "speech": speech,
                "ackText": f"✓ {ack_label}" if ok else f"✗ {err_msg}",
                "result": res,
            }

        cam_cmd = parse_camera_voice_command(transcript, wake_word=self.voice.cfg.wake_word)
        if cam_cmd:
            with self.voice.lock:
                phone_session_live = bool(
                    self.voice.sse_clients > 0 and (self.voice.context_active or self.voice.wallboard_active)
                )
            act = cam_cmd.get("action")
            cam = cam_cmd.get("camera")
            short_cam = re.sub(r"\s+cam$", "", cam, flags=re.IGNORECASE) if cam else ""
            if act == "arm":
                is_guest = bool(cam_cmd.get("guest"))
                armed_info = self.arm_server_clip(camera=cam, guest=is_guest)
                lbl = (
                    f"Guest recording {short_cam}".strip()
                    if is_guest
                    else (f"Recording {short_cam}" if short_cam else "Recording")
                )
                return {
                    "handled": True,
                    "alsoEmitSse": True,
                    "alwaysReadback": True,
                    "ok": True,
                    "target": "camera",
                    "action": "arm",
                    "cue": "record_chime",
                    "speech": "",
                    "ackText": f"🎥 {lbl}…",
                    "armedClip": armed_info,
                }
            if act in ("stop", "clip_last"):
                clips = self.cut_server_armed_or_recent_clip(
                    mode="clip_last" if act == "clip_last" else "armed",
                    camera=cam,
                )
                ok = bool(clips)
                speech = "Clip saved" if ok else "Could not save clip"
                return {
                    "handled": True,
                    "alsoEmitSse": True,
                    "alwaysReadback": True,
                    "ok": ok,
                    "target": "camera",
                    "action": act,
                    "speech": speech,
                    "ackText": "✓ Clip saved on OptiPlex" if ok else "✗ No matching video segments",
                    "clips": clips,
                }
            armed_cur = self.active_server_armed_clip()
            if act == "commit_done" and armed_cur is not None:
                if not phone_session_live:
                    clips = self.cut_server_armed_or_recent_clip(mode="armed", camera=cam)
                    ok = bool(clips)
                    speech = "Clip saved" if ok else "Could not save clip"
                    return {
                        "handled": True,
                        "alwaysReadback": True,
                        "ok": ok,
                        "target": "camera",
                        "action": act,
                        "speech": speech,
                        "ackText": "✓ Clip saved on OptiPlex" if ok else "✗ No matching video segments",
                        "clips": clips,
                    }
                self._schedule_armed_clip_fallback(
                    armed_at_ms=int(armed_cur.get("armedAtMs") or 0),
                    camera=cam,
                    delay_sec=4.0,
                )
        return None

    def _probe_clicker_live_diag(self, timeout_sec: float = 0.9) -> dict[str, Any]:
        """Fast bounded HTTP probe of ArmoryClicker `/api/status` (+ stereo L/R on dual-mic pod)."""
        ip = self._safe_clicker_ip()
        out: dict[str, Any] = {"reachable": False, "ip": ip}
        if not ip.startswith(("192.168.", "127.0.0.1")):
            return out
        try:
            with urllib.request.urlopen(f"http://{ip}/api/status", timeout=timeout_sec) as resp:
                st = json.loads(resp.read().decode("utf-8", errors="replace"))
            if isinstance(st, dict):
                out["reachable"] = True
                out["battPct"] = self._coerce_opt_int(st.get("batt_pct"), lo=0, hi=100)
                out["rssi"] = self._coerce_opt_int(st.get("rssi"), lo=-120, hi=0)
                out["pod"] = str(st.get("pod") or "").strip().lower()
                out["rev"] = str(st.get("rev") or "").strip()
                if out["pod"] == "d2_dual_mic":
                    try:
                        with urllib.request.urlopen(
                            f"http://{ip}/api/mic/stereo-level",
                            timeout=min(0.8, timeout_sec),
                        ) as sresp:
                            st_mic = json.loads(sresp.read().decode("utf-8", errors="replace"))
                        if isinstance(st_mic, dict):
                            out["leftOk"] = bool(st_mic.get("left_ok"))
                            out["rightOk"] = bool(st_mic.get("right_ok"))
                    except Exception:
                        pass
        except Exception:
            pass
        return out

    def _build_voice_diagnostic_report(
        self,
        *,
        mode: str = "quick",
        source: str = "",
        live_probe: bool = False,
    ) -> dict[str, Any]:
        """Assemble a concise, natural spoken health summary for Jarvis test & diagnostic commands."""
        src_low = str(source or "").strip().lower()
        from_clicker = src_low.startswith(("armoryclicker", "clicker", "bt_button"))
        mic_label = "on the clicker" if from_clicker else "on the room mic"

        # 1. Deduplicated physical enabled cameras
        phys_seen: set[str] = set()
        cam_total = 0
        cam_online = 0
        cam_standby = 0
        cam_offline_names: list[str] = []
        with self.lock:
            cams_needed = self._cameras_needed_locked()
            for c in self.cameras:
                if not c.enabled or c.source_slug:
                    continue
                s_slug = self._source_slug_for(c)
                if s_slug in phys_seen:
                    continue
                phys_seen.add(s_slug)
                cam_total += 1
                if self._is_source_connected_locked(s_slug):
                    cam_online += 1
                elif (not self.motion_record_247) and (not cams_needed):
                    cam_standby += 1
                else:
                    cam_offline_names.append(c.name)

        # 2. Clicker telemetry (+ optional bounded live HTTP probe in full mode)
        ck = self.get_clicker_wallboard_state()
        ck_connected = bool(ck.get("connected")) or from_clicker
        ck_batt = self._coerce_opt_int(ck.get("battPct"), lo=0, hi=100)
        ck_sleeping = (not ck_connected) and (str(ck.get("lastEvent") or "").strip().lower() == "sleep")
        dual_mic_note = ""
        live_ck: dict[str, Any] = {}
        if live_probe and self._voice_autostart:
            live_ck = self._probe_clicker_live_diag(timeout_sec=0.9)
            if live_ck.get("reachable"):
                ck_connected = True
                ck_sleeping = False
                if live_ck.get("battPct") is not None:
                    ck_batt = live_ck["battPct"]
                if "leftOk" in live_ck and "rightOk" in live_ck:
                    if live_ck["leftOk"] and live_ck["rightOk"]:
                        dual_mic_note = "dual mics good"
                    elif not live_ck["leftOk"] and not live_ck["rightOk"]:
                        dual_mic_note = "both clicker mics offline"
                    elif not live_ck["leftOk"]:
                        dual_mic_note = "left clicker mic offline"
                    else:
                        dual_mic_note = "right clicker mic offline"

        # 3. Line-In AEC reference & Denon AVR health
        voice_st = self.voice.status_dict() if hasattr(self.voice, "status_dict") else {}
        ref_veto = voice_st.get("refVeto") if isinstance(voice_st, dict) else {}
        aec_issue = bool(
            getattr(self.voice, "listening", False)
            and isinstance(ref_veto, dict)
            and ref_veto.get("enabled")
            and not ref_veto.get("ready")
        )

        do_denon_live = bool(live_probe and self._voice_autostart)
        ha_st = self.house_audio.status_dict(live_probe=do_denon_live) if hasattr(self.house_audio, "status_dict") else {}
        denon_st = ha_st.get("denon") if isinstance(ha_st, dict) else {}
        denon_ok = denon_st.get("ok") if isinstance(denon_st, dict) else None
        denon_err = str(denon_st.get("error") or "").strip().lower() if isinstance(denon_st, dict) else ""
        denon_unpolled = denon_err in ("not polled yet", "disabled", "unconfigured") or bool(
            isinstance(denon_st, dict) and denon_st.get("unconfigured")
        )

        # 4. Issues list
        issues: list[str] = []
        for cname in cam_offline_names:
            issues.append(f"{cname} offline")
        if ck_connected and ck_batt is not None and ck_batt <= 20:
            issues.append(f"clicker battery low at {ck_batt} percent")
        if dual_mic_note and "offline" in dual_mic_note:
            issues.append(dual_mic_note)
        if aec_issue:
            issues.append("line-in reference offline")
        if denon_ok is False and not denon_unpolled:
            issues.append("Denon unreachable")

        # 5. Cardio nodes (full diagnostics mode)
        cardio_online = 0
        cardio_total = 0
        cardio_offline_names: list[str] = []
        if mode == "full" and hasattr(self, "cardio_nodes"):
            c_nodes = (self.cardio_nodes.status_dict() or {}).get("nodes") or {}
            pretty_node = {"air": "AirBike", "spin": "Spin", "tread": "Treadmill"}
            for nid, info in c_nodes.items():
                if not isinstance(info, dict):
                    continue
                cardio_total += 1
                if info.get("online"):
                    cardio_online += 1
                else:
                    cardio_offline_names.append(pretty_node.get(str(nid).lower(), str(info.get("label") or nid)))
            for nname in cardio_offline_names:
                issues.append(f"{nname} offline")

        # 6. Compose concise, calm-baritone spoken report
        parts: list[str] = []
        if mode == "full":
            if ck_connected and ck_batt is not None:
                ck_str = f"Clicker online at {ck_batt} percent"
                if dual_mic_note == "dual mics good":
                    ck_str += ", dual mics good"
                parts.append(ck_str)
            elif ck_connected:
                parts.append("Clicker online")
            elif ck_sleeping:
                parts.append("Clicker sleeping")
            else:
                parts.append("Clicker offline")

            if cam_total > 0:
                if not cam_offline_names and cam_online == cam_total:
                    parts.append(f"{cam_online} camera{'s' if cam_online != 1 else ''} online")
                elif cam_standby == cam_total:
                    parts.append("cameras in standby")
                elif cam_online > 0:
                    parts.append(f"{cam_online} of {cam_total} cameras online")

            if denon_ok is True:
                parts.append("Denon ready")
            if cardio_total > 0 and not cardio_offline_names:
                parts.append(f"{cardio_online} cardio sensor{'s' if cardio_online != 1 else ''} online")

            summary = ", ".join(parts)
            if not issues:
                speech = f"Diagnostics complete. {summary}. All systems nominal." if summary else "Diagnostics complete. All systems nominal."
            else:
                issue_str = ", ".join(issues)
                speech = f"Diagnostics complete. {summary}. Heads up: {issue_str}." if summary else f"Diagnostics complete. Heads up: {issue_str}."
            ack_text = f"🩺 {speech}"
        else:
            if from_clicker:
                if ck_batt is not None and ck_batt > 20:
                    parts.append(f"Battery {ck_batt} percent")
            else:
                if ck_connected and ck_batt is not None and ck_batt > 20:
                    parts.append(f"Clicker at {ck_batt} percent")
                elif ck_connected:
                    parts.append("Clicker online")
                elif ck_sleeping:
                    parts.append("Clicker sleeping")
                else:
                    parts.append("Clicker offline")

            if cam_total > 0:
                if not cam_offline_names and cam_online == cam_total:
                    parts.append(f"{cam_online} camera{'s' if cam_online != 1 else ''} online")
                elif cam_standby == cam_total:
                    parts.append("cameras in standby")

            summary = ", ".join(parts)
            if not issues:
                speech = (
                    f"Loud and clear {mic_label}. {summary}. All systems nominal."
                    if summary
                    else f"Loud and clear {mic_label}. All systems nominal."
                )
            else:
                issue_str = ", ".join(issues)
                speech = (
                    f"Loud and clear {mic_label}. {summary}. Heads up: {issue_str}."
                    if summary
                    else f"Loud and clear {mic_label}. Heads up: {issue_str}."
                )
            ack_text = f"🩺 {speech}"

        return {
            "ok": len(issues) == 0,
            "mode": mode,
            "source": src_low or ("clicker" if from_clicker else "room_mic"),
            "speech": speech,
            "ackText": ack_text,
            "issues": issues,
            "camerasOnline": cam_online,
            "camerasTotal": cam_total,
            "clickerConnected": ck_connected,
            "clickerBattPct": ck_batt,
            "cardioOnline": cardio_online,
            "cardioTotal": cardio_total,
        }

    def _load_clicker_state(self) -> dict[str, Any]:
        base: dict[str, Any] = {
            "lastSeenMs": None,
            "timeoutSec": CLICKER_CONNECT_TIMEOUT_SEC,
            "desiredSleepMin": 30,
            "desiredLongPressMs": 300,
            "desiredMultiTapMs": 280,
            "podLongPressMs": None,
            "podMultiTapMs": None,
            "cfgSyncPending": False,
            "lastCfgSyncMs": None,
            "desiredTransport": "espnow_ptt",
            "ip": "192.168.1.34",
            "battPct": None,
            "battV": None,
            "source": "armoryclicker",
            "usbPlugged": None,
            "lastEvent": None,
            "lastSleepMs": None,
            "awakeSec": None,
            "rev": None,
        }
        if not self.clicker_state_path.is_file():
            return base
        try:
            raw = json.loads(self.clicker_state_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return base
            if raw.get("lastSeenMs") is not None:
                base["lastSeenMs"] = int(raw["lastSeenMs"])
            if raw.get("timeoutSec") is not None:
                base["timeoutSec"] = max(60, min(3600, int(raw["timeoutSec"])))
            if raw.get("desiredSleepMin") is not None:
                base["desiredSleepMin"] = max(2, min(60, int(raw["desiredSleepMin"])))
            if raw.get("desiredLongPressMs") is not None:
                base["desiredLongPressMs"] = max(250, min(1500, int(raw["desiredLongPressMs"])))
            if raw.get("desiredMultiTapMs") is not None:
                base["desiredMultiTapMs"] = max(100, min(650, int(raw["desiredMultiTapMs"])))
            if raw.get("podLongPressMs") is not None:
                base["podLongPressMs"] = max(250, min(1500, int(raw["podLongPressMs"])))
            if raw.get("podMultiTapMs") is not None:
                base["podMultiTapMs"] = max(100, min(650, int(raw["podMultiTapMs"])))
            if isinstance(raw.get("cfgSyncPending"), bool):
                base["cfgSyncPending"] = raw["cfgSyncPending"]
            if raw.get("lastCfgSyncMs") is not None:
                base["lastCfgSyncMs"] = int(raw["lastCfgSyncMs"])
            raw_tx = str(raw.get("desiredTransport") or "").strip().lower()
            if raw_tx == "espnow":
                raw_tx = "espnow_ptt"
            if raw_tx in ("wifi", "espnow_ptt", "espnow_hot"):
                base["desiredTransport"] = raw_tx
            raw_ip = str(raw.get("ip") or "").strip()
            if raw_ip.startswith(("192.168.", "127.0.0.1")):
                base["ip"] = raw_ip
            if raw.get("battPct") is not None:
                base["battPct"] = max(0, min(100, int(round(float(raw["battPct"])))))
            if raw.get("battV") is not None:
                bv = float(raw["battV"])
                if bv > 0:
                    base["battV"] = round(bv, 4)
            if raw.get("source"):
                base["source"] = str(raw["source"]).strip() or "armoryclicker"
            if isinstance(raw.get("usbPlugged"), bool):
                base["usbPlugged"] = raw["usbPlugged"]
            if raw.get("lastEvent"):
                base["lastEvent"] = str(raw["lastEvent"]).strip()
            if raw.get("lastSleepMs") is not None:
                base["lastSleepMs"] = int(raw["lastSleepMs"])
            if raw.get("awakeSec") is not None:
                base["awakeSec"] = max(0, int(raw["awakeSec"]))
            if raw.get("rev"):
                base["rev"] = str(raw["rev"]).strip()
        except Exception:
            pass
        return base

    def _save_clicker_state(self, state: dict[str, Any]) -> None:
        try:
            tmp = self.clicker_state_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
            tmp.replace(self.clicker_state_path)
        except OSError:
            pass

    @staticmethod
    def _coerce_opt_int(val: Any, *, lo: int | None = None, hi: int | None = None) -> int | None:
        if val is None or isinstance(val, bool):
            return None
        try:
            iv = int(round(float(val)))
        except (TypeError, ValueError):
            return None
        if lo is not None and iv < lo:
            return None
        if hi is not None and iv > hi:
            return None
        return iv

    @staticmethod
    def _coerce_opt_float(val: Any, *, gt_zero: bool = False, digits: int = 4) -> float | None:
        if val is None or isinstance(val, bool):
            return None
        try:
            fv = float(val)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(fv) or (gt_zero and fv <= 0.0):
            return None
        return round(fv, digits)

    @staticmethod
    def _infer_clicker_pod_id(info: dict[str, Any]) -> str | None:
        if not isinstance(info, dict):
            return None
        ip = str(info.get("ip") or info.get("mic_ip") or "").strip()
        pod_raw = str(info.get("pod") or "").strip().lower()
        mic_url = str(info.get("mic_url") or "").strip().lower()
        if ip == "192.168.1.35" or "d2" in pod_raw or "pod2" in pod_raw or "ch=2" in mic_url:
            return "pod2"
        if ip == "192.168.1.34" or "single" in pod_raw or "pod1" in pod_raw:
            return "pod1"
        awk = info.get("awake_sec", info.get("awakeSec"))
        try:
            if awk is not None and int(awk) >= 0:
                return "pod1" if int(awk) >= 100_000 else "pod2"
        except (TypeError, ValueError):
            pass
        return None

    def record_clicker_battery_sample(self, event_type: str, info: dict[str, Any]) -> dict[str, Any] | None:
        """Append one normalized ArmoryClicker battery/power telemetry row to logs/clicker_battery.jsonl."""
        if not isinstance(info, dict):
            return None
        batt_pct = self._coerce_opt_int(info.get("batt_pct", info.get("battPct")), lo=0, hi=100)
        batt_v = self._coerce_opt_float(info.get("batt_v", info.get("battV")), gt_zero=True, digits=4)
        if batt_pct is None and batt_v is None:
            return None

        now_ms = int(time.time() * 1000)
        ts_raw = self._coerce_opt_int(info.get("tsMs"), lo=1_000_000_000_000)
        ts_ms = ts_raw if ts_raw is not None else now_ms
        ts_iso = datetime.fromtimestamp(ts_ms / 1000.0).strftime("%Y-%m-%d %H:%M:%S")
        evt = str(event_type or info.get("event") or "click").strip().lower() or "click"

        usb_raw = info.get("usb_plugged", info.get("usbPlugged"))
        usb_plugged: bool | None = bool(usb_raw) if isinstance(usb_raw, bool) else None
        ip = str(info.get("ip") or info.get("mic_ip") or "").strip() or None
        pod_id = self._infer_clicker_pod_id(info)

        entry: dict[str, Any] = {
            "tsMs": ts_ms,
            "tsIso": ts_iso,
            "event": evt,
            "source": str(info.get("source") or "armoryclicker").strip() or "armoryclicker",
            "ip": ip,
            "pod": pod_id,
            "battPct": batt_pct,
            "battV": batt_v,
            "battSource": str(info.get("batt_source") or info.get("battSource") or "").strip() or None,
            "wakeRestV": self._coerce_opt_float(info.get("wake_rest_v", info.get("wakeRestV")), gt_zero=True, digits=4),
            "prevSleepRestV": self._coerce_opt_float(info.get("prev_sleep_rest_v", info.get("prevSleepRestV")), gt_zero=True, digits=4),
            "prevSleepAwakeSec": self._coerce_opt_int(info.get("prev_sleep_awake_sec", info.get("prevSleepAwakeSec")), lo=0),
            "usbPlugged": usb_plugged,
            "awakeSec": self._coerce_opt_int(info.get("awake_sec", info.get("awakeSec")), lo=0),
            "uptimeSec": self._coerce_opt_int(info.get("uptime_sec", info.get("uptimeSec")), lo=0),
            "bootCount": self._coerce_opt_int(info.get("boot_count", info.get("bootCount")), lo=0),
            "sleepCount": self._coerce_opt_int(info.get("sleep_count", info.get("sleepCount")), lo=0),
            "panicCount": self._coerce_opt_int(info.get("panic_count", info.get("panicCount")), lo=0),
            "resetReason": str(info.get("reset_reason") or info.get("resetReason") or "").strip() or None,
            "rssi": self._coerce_opt_int(info.get("rssi"), lo=-120, hi=0),
            "wifiMs": self._coerce_opt_int(info.get("wifi_ms", info.get("wifiMs")), lo=0),
            "sleepInSec": self._coerce_opt_int(info.get("sleep_in_sec", info.get("sleepInSec")), lo=0),
            "sleepMin": self._coerce_opt_int(info.get("sleep_min", info.get("sleepMin")), lo=1, hi=120),
            "action": str(info.get("action") or "").strip() or None,
            "gesture": str(info.get("gesture") or "").strip() or None,
            "rev": str(info.get("rev") or "").strip() or None,
            "note": str(info.get("note") or "").strip() or None,
        }
        compact = {k: v for k, v in entry.items() if v is not None}

        with self._clicker_lock:
            try:
                self.clicker_batt_log_path.parent.mkdir(parents=True, exist_ok=True)
                if self.clicker_batt_log_path.is_file() and self.clicker_batt_log_path.stat().st_size > 2_000_000:
                    bak = self.clicker_batt_log_path.with_name(self.clicker_batt_log_path.name + ".1")
                    if bak.is_file():
                        bak.unlink()
                    self.clicker_batt_log_path.replace(bak)
                with self.clicker_batt_log_path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(compact, separators=(",", ":")) + "\n")
            except OSError as exc:
                self.log.debug("Failed appending clicker_battery.jsonl: %s", exc)
        return compact

    def _push_clicker_config_to_pod(self, ip: str, payload: dict[str, Any]) -> bool:
        """Push timing settings directly to ArmoryClicker /api/config over Wi-Fi."""
        clean_ip = str(ip or "").strip()
        if not clean_ip.startswith(("192.168.", "127.0.0.1")):
            return False
        pushed = False
        if callable(self._push_clicker_config_fn):
            try:
                pushed = bool(self._push_clicker_config_fn(clean_ip, dict(payload)))
            except Exception as exc:
                self.log.debug("Clicker config push hook failed (%s): %s", clean_ip, exc)
                pushed = False
        else:
            if not self._voice_autostart:
                return False
            url = f"http://{clean_ip}/api/config"
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=1.5) as resp:
                    pushed = 200 <= int(getattr(resp, "status", 0) or 0) < 300
            except Exception as exc:
                self.log.debug("Clicker config push skipped (%s): %s", clean_ip, exc)
                pushed = False
        if not pushed:
            return False
        now_ms = int(time.time() * 1000)
        with self._clicker_lock:
            nxt = dict(self._clicker_state)
            if "long_press_ms" in payload:
                nxt["podLongPressMs"] = int(payload["long_press_ms"])
            if "multi_tap_ms" in payload:
                nxt["podMultiTapMs"] = int(payload["multi_tap_ms"])
            if "sleep_min" in payload:
                nxt["timeoutSec"] = int(payload["sleep_min"]) * 60
            if "ptt_mode" in payload:
                nxt["podPttMode"] = str(payload["ptt_mode"])
            if "ptt_tail_ms" in payload:
                nxt["podPttTailMs"] = int(payload["ptt_tail_ms"])
            nxt["cfgSyncPending"] = False
            nxt["lastCfgSyncMs"] = now_ms
            self._clicker_state = nxt
        self._save_clicker_state(nxt)
        self.wallboard.bump_injected_state()
        self.log.info("Synced ArmoryClicker config %s (%s)", payload, clean_ip)
        return True

    def _maybe_sync_clicker_config_async(
        self, *, ip: str, payload: dict[str, Any], urgent: bool = False
    ) -> bool:
        """Push desired ArmoryClicker timings asynchronously while the pod is awake."""
        if not self._voice_autostart and not callable(self._push_clicker_config_fn):
            return False
        clean_ip = str(ip or "").strip()
        if not clean_ip.startswith(("192.168.", "127.0.0.1")):
            return False
        cooldown = 15.0 if urgent else 60.0
        now_m = time.monotonic()
        with self._clicker_lock:
            if self._last_clicker_cfg_push_mono > 0.0 and (now_m - self._last_clicker_cfg_push_mono) < cooldown:
                return False
            self._last_clicker_cfg_push_mono = now_m

        threading.Thread(
            target=lambda: self._push_clicker_config_to_pod(clean_ip, dict(payload)),
            name="armory-clicker-cfg",
            daemon=True,
        ).start()
        return True

    def update_clicker_config(self, patch: dict[str, Any] | None, *, sync_pod: bool = True) -> dict[str, Any]:
        clean_patch = patch if isinstance(patch, dict) else {}
        timing_keys = (
            "longPressMs", "long_press_ms", "holdMs", "hold_ms",
            "multiTapMs", "multi_tap_ms", "doubleTapMs", "double_tap_ms",
            "sleepMin", "sleep_min",
            "pttMode", "ptt_mode",
            "pttTailMs", "ptt_tail_ms",
        )
        with self.lock:
            prev_cfg = self.clicker_cfg.to_dict()
            merged = {**prev_cfg, **clean_patch}
            self.clicker_cfg = ClickerConfig.from_dict(merged)
            cfg = self.clicker_cfg
            self.save_config()

        with self._clicker_lock:
            nxt = dict(self._clicker_state)
            timings_touched = any(k in clean_patch for k in timing_keys)
            pod_differs = (
                nxt.get("podLongPressMs") != cfg.long_press_ms
                or nxt.get("podMultiTapMs") != cfg.multi_tap_ms
                or int(nxt.get("timeoutSec") or 1800) != cfg.sleep_min * 60
                or (nxt.get("podPttMode") is not None and nxt.get("podPttMode") != cfg.ptt_mode)
                or (nxt.get("podPttTailMs") is not None and nxt.get("podPttTailMs") != cfg.ptt_tail_ms)
            )
            ptt_touched = any(k in clean_patch for k in ("pttMode", "ptt_mode", "pttTailMs", "ptt_tail_ms"))
            ptt_differs = (
                (nxt.get("podPttMode") is not None and nxt.get("podPttMode") != cfg.ptt_mode)
                or (nxt.get("podPttTailMs") is not None and nxt.get("podPttTailMs") != cfg.ptt_tail_ms)
            )
            nxt["desiredLongPressMs"] = cfg.long_press_ms
            nxt["desiredMultiTapMs"] = cfg.multi_tap_ms
            nxt["desiredSleepMin"] = cfg.sleep_min
            nxt["desiredPttMode"] = cfg.ptt_mode
            nxt["desiredPttTailMs"] = cfg.ptt_tail_ms
            if timings_touched or pod_differs:
                nxt["cfgSyncPending"] = True
            clean_ip = str(nxt.get("ip") or "192.168.1.34").strip() or "192.168.1.34"
            self._clicker_state = nxt
        self._save_clicker_state(nxt)

        synced_now = False
        if sync_pod:
            payload: dict[str, Any] = {
                "long_press_ms": cfg.long_press_ms,
                "multi_tap_ms": cfg.multi_tap_ms,
                "sleep_min": cfg.sleep_min,
            }
            if ptt_touched or ptt_differs:
                payload["ptt_mode"] = cfg.ptt_mode
                payload["ptt_tail_ms"] = cfg.ptt_tail_ms
            synced_now = self._push_clicker_config_to_pod(clean_ip, payload)
        status = self.clicker_config_status()
        return {
            "ok": True,
            "syncedNow": bool(synced_now),
            "syncStatus": "synced" if not status.get("cfgSyncPending") else "pending_wake",
            "config": cfg.to_dict(),
            "clickerConfig": status,
        }

    def _target_clicker_rev(self) -> str:
        try:
            if self._clicker_pins_cfg_path.is_file():
                txt = self._clicker_pins_cfg_path.read_text(encoding="utf-8", errors="replace")
                m = re.search(r'FW_REVISION\s*=\s*"([^"]+)"', txt)
                if m and m.group(1).strip():
                    return m.group(1).strip()
        except Exception:
            pass
        return "Rev v3.4.6"

    def push_clicker_ota(self, ip: str | None = None) -> dict[str, Any]:
        """Upload compiled firmware.bin to ArmoryClicker /update endpoint over Wi-Fi."""
        clean_ip = str(ip or self._safe_clicker_ip() or "192.168.1.34").strip()
        if not clean_ip.startswith(("192.168.", "127.0.0.1")):
            return {"ok": False, "error": f"Invalid clicker IP: {clean_ip}"}
        fw_path = self._clicker_fw_bin_path
        has_hook = callable(self._push_clicker_ota_fn)
        if not has_hook and not fw_path.is_file():
            return {"ok": False, "error": f"Firmware binary not found: {fw_path}"}
        with self._clicker_lock:
            if self._clicker_ota_in_flight:
                return {"ok": False, "error": "OTA already in flight", "inFlight": True}
            self._clicker_ota_in_flight = True
            self._clicker_ota_last_try_mono = time.monotonic()
        target_rev = self._target_clicker_rev()
        try:
            pushed = False
            err_msg = ""
            if has_hook and self._push_clicker_ota_fn is not None:
                try:
                    pushed = bool(self._push_clicker_ota_fn(clean_ip, fw_path))
                except Exception as exc:
                    err_msg = str(exc)
                    pushed = False
            else:
                if not self._voice_autostart:
                    return {"ok": False, "error": "Network OTA disabled in test mode"}
                fw_bytes = fw_path.read_bytes()
                boundary = f"----ArmoryOta{uuid.uuid4().hex}"
                head = (
                    f"--{boundary}\r\n"
                    f'Content-Disposition: form-data; name="update"; filename="firmware.bin"\r\n'
                    f"Content-Type: application/octet-stream\r\n\r\n"
                ).encode("utf-8")
                tail = f"\r\n--{boundary}--\r\n".encode("utf-8")
                body_bytes = head + fw_bytes + tail
                req = urllib.request.Request(
                    f"http://{clean_ip}/update",
                    data=body_bytes,
                    headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
                    method="POST",
                )
                try:
                    with urllib.request.urlopen(req, timeout=90.0) as resp:
                        raw = resp.read().decode("utf-8", "replace")
                        status = int(getattr(resp, "status", 0) or 0)
                        if 200 <= status < 300:
                            try:
                                parsed = json.loads(raw)
                                pushed = bool(parsed.get("ok", True))
                            except Exception:
                                pushed = True
                except Exception as exc:
                    err_msg = str(exc)
                    pushed = False
            if pushed:
                self.log.info("Pushed ArmoryClicker OTA %s (%s)", target_rev, clean_ip)
                return {"ok": True, "ip": clean_ip, "targetRev": target_rev}
            self.log.warning("ArmoryClicker OTA failed (%s -> %s): %s", clean_ip, target_rev, err_msg or "upload failed")
            return {"ok": False, "ip": clean_ip, "targetRev": target_rev, "error": err_msg or "upload failed"}
        finally:
            with self._clicker_lock:
                self._clicker_ota_in_flight = False

    def _maybe_ota_clicker_async(self, *, ip: str, reported_rev: str) -> bool:
        """Queue background OTA to targetRev when pod reports an older firmware on boot/heartbeat."""
        if not self._voice_autostart and not callable(self._push_clicker_ota_fn):
            return False
        clean_ip = str(ip or "").strip()
        if not clean_ip.startswith(("192.168.", "127.0.0.1")):
            return False
        clean_rev = str(reported_rev or "").strip()
        target_rev = self._target_clicker_rev()
        if not clean_rev or clean_rev == target_rev:
            return False
        if not callable(self._push_clicker_ota_fn) and not self._clicker_fw_bin_path.is_file():
            return False
        now_m = time.monotonic()
        with self._clicker_lock:
            if self._clicker_ota_in_flight:
                return False
            if self._clicker_ota_last_try_mono > 0.0 and (now_m - self._clicker_ota_last_try_mono) < 120.0:
                return False
        threading.Thread(
            target=lambda: self.push_clicker_ota(clean_ip),
            name="armory-clicker-ota",
            daemon=True,
        ).start()
        return True

    def clicker_config_status(self) -> dict[str, Any]:
        with self.lock:
            cfg_dict = self.clicker_cfg.to_dict()
            last_ev = dict(self._clicker_last_event) if isinstance(self._clicker_last_event, dict) else None
            press_cnt = int(self._clicker_press_count)
            last_src = self._clicker_last_source
        with self._clicker_lock:
            st = dict(self._clicker_state)
            ota_in_flight = bool(self._clicker_ota_in_flight)
        timeout_sec = max(60, int(st.get("timeoutSec") or CLICKER_CONNECT_TIMEOUT_SEC))
        target_rev = self._target_clicker_rev()
        pod_rev = str(st.get("rev") or (last_ev.get("rev") if isinstance(last_ev, dict) else "") or "").strip()
        ota_avail = bool(self._clicker_fw_bin_path.is_file() or callable(self._push_clicker_ota_fn))
        return {
            **cfg_dict,
            "ip": str(st.get("ip") or "192.168.1.34"),
            "podLongPressMs": st.get("podLongPressMs"),
            "podMultiTapMs": st.get("podMultiTapMs"),
            "podSleepMin": int(round(timeout_sec / 60.0)),
            "cfgSyncPending": bool(st.get("cfgSyncPending")),
            "lastCfgSyncMs": st.get("lastCfgSyncMs"),
            "lastSource": last_src,
            "pressCount": press_cnt,
            "lastEvent": last_ev,
            "espnow": self.espnow_bridge.status_dict(),
            "targetRev": target_rev,
            "otaAvailable": ota_avail,
            "otaNeeded": bool(pod_rev and pod_rev != target_rev),
            "otaInFlight": ota_in_flight,
        }

    def trigger_clicker_sleep_async(self, *, reason: str = "workout_finished") -> bool:
        """Send deep-sleep to ArmoryClicker via ESP-NOW queue (if dongle connected) and HTTP fallback."""
        espnow_queued = False
        if self.espnow_bridge.connected:
            try:
                self.espnow_bridge.queue_sleep(True)
                espnow_queued = True
            except Exception:
                pass
        if not self._voice_autostart:
            return espnow_queued
        with self._clicker_lock:
            clean_ip = str(self._clicker_state.get("ip") or "192.168.1.34").strip() or "192.168.1.34"
        if not clean_ip.startswith(("192.168.", "127.0.0.1")):
            return espnow_queued

        def _sleep_pod() -> None:
            url = f"http://{clean_ip}/api/sleep"
            req = urllib.request.Request(
                url,
                data=b"{}",
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=2.5) as resp:
                    self.log.info(
                        "ArmoryClicker deep-sleep triggered (%s, http=%s)",
                        reason,
                        getattr(resp, "status", 200),
                    )
            except Exception as exc:
                self.log.debug("ArmoryClicker sleep call skipped (%s): %s", reason, exc)

        threading.Thread(target=_sleep_pod, name="armory-clicker-sleep", daemon=True).start()
        return True

    def record_clicker_seen(self, info: dict[str, Any]) -> bool:
        if not isinstance(info, dict):
            return False
        src = str(info.get("source") or "").strip().lower()
        if src != "armoryclicker" and "batt_pct" not in info and "batt_v" not in info:
            return False
        now_ms = int(time.time() * 1000)
        ts_raw = info.get("tsMs")
        try:
            seen_ms = int(ts_raw) if ts_raw is not None and int(ts_raw) > 0 else now_ms
        except (TypeError, ValueError):
            seen_ms = now_ms
        evt_name = str(info.get("event") or "click").strip().lower() or "click"
        sync_ip: str | None = None
        sync_payload: dict[str, Any] | None = None
        sync_urgent = False
        with self.lock:
            cfg = self.clicker_cfg
        with self._clicker_lock:
            nxt = dict(self._clicker_state)
            nxt["source"] = str(info.get("source") or nxt.get("source") or "armoryclicker").strip() or "armoryclicker"
            nxt["lastEvent"] = evt_name
            cand_ip = str(info.get("mic_ip") or info.get("ip") or "").strip()
            if cand_ip.startswith(("192.168.", "127.0.0.1")):
                nxt["ip"] = cand_ip
            raw_sm = self._coerce_opt_int(info.get("sleep_min", info.get("sleepMin")), lo=2, hi=60)
            if raw_sm is not None:
                nxt["timeoutSec"] = raw_sm * 60
            raw_lp = self._coerce_opt_int(info.get("long_press_ms", info.get("longPressMs")), lo=250, hi=1500)
            if raw_lp is not None:
                nxt["podLongPressMs"] = raw_lp
            raw_mt = self._coerce_opt_int(info.get("multi_tap_ms", info.get("multiTapMs")), lo=100, hi=650)
            if raw_mt is not None:
                nxt["podMultiTapMs"] = raw_mt
            raw_pm = info.get("ptt_mode", info.get("pttMode"))
            if raw_pm is not None:
                nxt["podPttMode"] = "vad_latch" if str(raw_pm).strip().lower() in ("vad_latch", "latch", "0", "false") else "true_ptt"
            raw_pt = self._coerce_opt_int(info.get("ptt_tail_ms", info.get("pttTailMs")), lo=50, hi=400)
            if raw_pt is not None:
                nxt["podPttTailMs"] = raw_pt
            usb_raw = info.get("usb_plugged", info.get("usbPlugged"))
            if isinstance(usb_raw, bool):
                nxt["usbPlugged"] = usb_raw
            raw_sis = self._coerce_opt_int(info.get("sleep_in_sec", info.get("sleepInSec")), lo=0)
            if evt_name == "heartbeat" and raw_sis is not None and nxt.get("usbPlugged") is not True:
                eff_timeout_sec = max(60, int(nxt.get("timeoutSec") or CLICKER_CONNECT_TIMEOUT_SEC))
                elapsed_idle_sec = max(0, eff_timeout_sec - raw_sis)
                nxt["lastSeenMs"] = max(0, seen_ms - elapsed_idle_sec * 1000)
            else:
                nxt["lastSeenMs"] = seen_ms
            if evt_name == "sleep":
                nxt["lastSleepMs"] = seen_ms
            else:
                nxt["lastSleepMs"] = None
            raw_pct = info.get("batt_pct", info.get("battPct"))
            if raw_pct is not None:
                pct = self._coerce_opt_int(raw_pct, lo=0, hi=100)
                if pct is not None:
                    nxt["battPct"] = pct
            bv = self._coerce_opt_float(info.get("batt_v", info.get("battV")), gt_zero=True, digits=4)
            if bv is not None:
                nxt["battV"] = bv
            awk = self._coerce_opt_int(info.get("awake_sec", info.get("awakeSec")), lo=0)
            if awk is not None:
                nxt["awakeSec"] = awk
            if info.get("rev"):
                nxt["rev"] = str(info["rev"]).strip()
            drift_sm = raw_sm is not None and raw_sm != cfg.sleep_min
            drift_lp = raw_lp is not None and raw_lp != cfg.long_press_ms
            drift_mt = raw_mt is not None and raw_mt != cfg.multi_tap_ms
            drift_pm = raw_pm is not None and nxt.get("podPttMode") != cfg.ptt_mode
            drift_pt = raw_pt is not None and raw_pt != cfg.ptt_tail_ms
            pending = bool(nxt.get("cfgSyncPending"))
            if evt_name != "sleep" and (pending or drift_sm or drift_lp or drift_mt or drift_pm or drift_pt):
                sync_ip = str(nxt.get("ip") or "192.168.1.34")
                sync_payload = {
                    "long_press_ms": cfg.long_press_ms,
                    "multi_tap_ms": cfg.multi_tap_ms,
                    "sleep_min": cfg.sleep_min,
                }
                if drift_pm or drift_pt or nxt.get("podPttMode") is not None:
                    if drift_pm or drift_pt or (pending and nxt.get("podPttMode") != cfg.ptt_mode):
                        sync_payload["ptt_mode"] = cfg.ptt_mode
                        sync_payload["ptt_tail_ms"] = cfg.ptt_tail_ms
                sync_urgent = pending
            elif pending and not (drift_sm or drift_lp or drift_mt or drift_pm or drift_pt):
                if raw_sm is not None and raw_lp is not None and raw_mt is not None:
                    nxt["cfgSyncPending"] = False
            self._clicker_state = nxt
        self._save_clicker_state(nxt)
        if not info.get("_skip_batt_log"):
            self.record_clicker_battery_sample(evt_name, {**info, "tsMs": seen_ms})
        if sync_ip and sync_payload is not None:
            self._maybe_sync_clicker_config_async(ip=sync_ip, payload=sync_payload, urgent=sync_urgent)
        if evt_name in ("boot", "heartbeat") and nxt.get("rev"):
            self._maybe_ota_clicker_async(
                ip=str(nxt.get("ip") or "192.168.1.34"),
                reported_rev=str(nxt.get("rev") or ""),
            )
        self.wallboard.bump_injected_state()
        return True

    def get_clicker_wallboard_state(self, now_ms: int | None = None) -> dict[str, Any]:
        cur_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
        with self._clicker_lock:
            st = dict(self._clicker_state)
        timeout_sec = max(60, int(st.get("timeoutSec") or CLICKER_CONNECT_TIMEOUT_SEC))
        last_seen = st.get("lastSeenMs")
        last_sleep = st.get("lastSleepMs")
        sleeping = bool(last_sleep is not None and (last_seen is None or int(last_sleep) >= int(last_seen)))
        connected = bool(not sleeping and last_seen is not None and (cur_ms - int(last_seen)) < timeout_sec * 1000)
        return {
            "connected": connected,
            "lastSeenMs": None if sleeping else last_seen,
            "timeoutSec": timeout_sec,
            "battPct": st.get("battPct"),
            "battV": st.get("battV"),
            "source": st.get("source") or "armoryclicker",
            "usbPlugged": st.get("usbPlugged"),
            "lastEvent": st.get("lastEvent"),
            "lastSleepMs": last_sleep,
            "awakeSec": st.get("awakeSec"),
            "rev": st.get("rev"),
        }

    def ingest_clicker_telemetry(self, info: dict[str, Any]) -> dict[str, Any]:
        """Ingest ArmoryClicker lifecycle telemetry (boot, heartbeat, sleep, usb_plug, usb_unplug)."""
        body = dict(info) if isinstance(info, dict) else {}
        evt = str(body.get("event") or "heartbeat").strip().lower() or "heartbeat"
        body["event"] = evt
        body["source"] = str(body.get("source") or "armoryclicker").strip() or "armoryclicker"
        now_ms = int(time.time() * 1000)
        ts_raw = self._coerce_opt_int(body.get("tsMs"), lo=1_000_000_000_000)
        if ts_raw is None:
            body["tsMs"] = now_ms
        self.record_clicker_seen({**body, "_skip_batt_log": True})
        entry = self.record_clicker_battery_sample(evt, body)
        if not body.get("usb_plugged") and evt != "sleep":
            self._maybe_warn_clicker_low_battery(body)
        return {"ok": True, "entry": entry, "clicker": self.get_clicker_wallboard_state()}

    @staticmethod
    def _classify_clicker_interval(prev: dict[str, Any], curr: dict[str, Any]) -> str:
        """Classify the interval (prev -> curr) into charging, deep_sleep, stuck_awake, or awake."""
        dt_ms = int(curr["tsMs"]) - int(prev["tsMs"])
        prev_usb = prev.get("usbPlugged")
        curr_usb = curr.get("usbPlugged")
        prev_v = prev.get("battV")
        curr_v = curr.get("battV")
        v_rise = (float(curr_v) - float(prev_v)) if (prev_v is not None and curr_v is not None) else 0.0

        if prev_usb is True or (curr_usb is True and prev.get("event") != "sleep" and dt_ms <= 900_000):
            return "charging"
        if v_rise >= 0.08 and prev.get("event") != "sleep":
            return "charging"
        if curr_usb is True and prev_usb is None and v_rise >= 0.03:
            return "charging"

        if prev.get("event") == "sleep" and dt_ms >= 5_000:
            return "deep_sleep"

        if dt_ms > 900_000:
            wall_sec = dt_ms / 1000.0
            p_awk = prev.get("awakeSec")
            c_awk = curr.get("awakeSec")
            if p_awk is not None and c_awk is not None:
                delta_awk = int(c_awk) - int(p_awk)
                if delta_awk >= 0:
                    return "deep_sleep" if delta_awk < 0.5 * wall_sec else "stuck_awake"
            if curr.get("event") == "boot" and str(curr.get("resetReason") or "").upper() == "DEEPSLEEP":
                return "deep_sleep"
            return "stuck_awake"

        return "awake"

    @staticmethod
    def _build_clicker_session(
        kind: str,
        pts: list[dict[str, Any]],
        *,
        pod_id: str | None = None,
        wake_boot: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        s0, s1 = pts[0], pts[-1]
        end_pt = wake_boot if (kind == "deep_sleep" and wake_boot is not None) else s1
        dur_ms = max(0, int(end_pt["tsMs"]) - int(s0["tsMs"]))
        dur_min = round(dur_ms / 60_000.0, 1)
        dur_hr = dur_ms / 3_600_000.0
        p0, p1 = s0.get("battPct"), end_pt.get("battPct")

        if kind == "deep_sleep":
            prev_sleep_awk = end_pt.get("prevSleepAwakeSec")
            s0_awk = s0.get("awakeSec")
            use_prev_rest = (
                end_pt.get("prevSleepRestV") is not None
                and (
                    prev_sleep_awk is None
                    or s0_awk is None
                    or abs(int(prev_sleep_awk) - int(s0_awk)) <= 15
                )
            )
            v0 = end_pt.get("prevSleepRestV") if use_prev_rest else s0.get("battV")
            v1 = end_pt.get("wakeRestV") if end_pt.get("wakeRestV") is not None else end_pt.get("battV")
        else:
            v0, v1 = s0.get("battV"), end_pt.get("battV")

        drop_pct = (int(p0) - int(p1)) if (p0 is not None and p1 is not None) else None
        drop_mv = round((float(v0) - float(v1)) * 1000.0, 1) if (v0 is not None and v1 is not None) else None
        a0, a1 = s0.get("awakeSec"), end_pt.get("awakeSec")
        awk_delta = (int(a1) - int(a0)) if (a0 is not None and a1 is not None and int(a1) >= int(a0)) else None
        end_uptime = int(end_pt.get("uptimeSec") or 0)
        hidden_awake_sec = max(0, awk_delta - max(end_uptime, 5)) if (kind == "deep_sleep" and awk_delta is not None) else 0
        contaminated = bool(kind == "deep_sleep" and hidden_awake_sec >= 30)
        clicks = sum(1 for p in pts if p.get("event") == "click")
        return {
            "pod": pod_id or s0.get("pod") or end_pt.get("pod") or "pod1",
            "kind": kind,
            "startMs": int(s0["tsMs"]),
            "endMs": int(end_pt["tsMs"]),
            "startIso": s0.get("tsIso") or "",
            "endIso": end_pt.get("tsIso") or "",
            "durationMin": dur_min,
            "sampleCount": len(pts),
            "clicks": clicks,
            "startPct": p0,
            "endPct": p1,
            "startV": v0,
            "endV": v1,
            "dropPct": drop_pct,
            "dropMv": drop_mv,
            "drainPctPerHr": round(drop_pct / dur_hr, 2) if (drop_pct is not None and dur_hr >= (1.0 / 60.0)) else None,
            "drainMvPerHr": round(drop_mv / dur_hr, 1) if (drop_mv is not None and dur_hr >= (1.0 / 60.0)) else None,
            "awakeDeltaSec": awk_delta,
            "hiddenAwakeSec": hidden_awake_sec,
            "contaminatedByHiddenWake": contaminated,
            "endedInSleep": s1.get("event") == "sleep",
        }

    @classmethod
    def _build_pod_sessions(cls, pod_id: str, pod_entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
        sessions: list[dict[str, Any]] = []
        if len(pod_entries) < 2:
            return sessions

        def _find_wake_boot(end_idx: int) -> dict[str, Any] | None:
            s1 = pod_entries[end_idx]
            if s1.get("event") != "click":
                return None
            if end_idx + 1 >= len(pod_entries):
                return None
            nxt = pod_entries[end_idx + 1]
            dt = int(nxt["tsMs"]) - int(s1["tsMs"])
            if 0 <= dt <= 5000 and nxt.get("event") == "boot":
                b1, b2 = s1.get("bootCount"), nxt.get("bootCount")
                if b1 is None or b2 is None or b1 == b2:
                    return nxt
            return None

        cur_kind: str | None = None
        cur_pts: list[dict[str, Any]] = []
        cur_end_idx = 0
        for idx in range(1, len(pod_entries)):
            prev_e, curr_e = pod_entries[idx - 1], pod_entries[idx]
            iv_kind = cls._classify_clicker_interval(prev_e, curr_e)
            if (
                cur_kind == "deep_sleep"
                and prev_e.get("event") == "click"
                and curr_e.get("event") == "boot"
                and 0 <= (int(curr_e["tsMs"]) - int(prev_e["tsMs"])) <= 5000
                and (prev_e.get("bootCount") is None or curr_e.get("bootCount") is None or prev_e.get("bootCount") == curr_e.get("bootCount"))
            ):
                cur_pts.append(curr_e)
                cur_end_idx = idx
                continue
            if cur_kind is None:
                cur_kind = iv_kind
                cur_pts = [prev_e, curr_e]
                cur_end_idx = idx
            elif iv_kind == cur_kind:
                cur_pts.append(curr_e)
                cur_end_idx = idx
            else:
                wb = _find_wake_boot(cur_end_idx) if cur_kind == "deep_sleep" else None
                sessions.append(cls._build_clicker_session(cur_kind, cur_pts, pod_id=pod_id, wake_boot=wb))
                cur_kind = iv_kind
                cur_pts = [prev_e, curr_e]
                cur_end_idx = idx
        if cur_kind is not None and len(cur_pts) >= 2:
            wb = _find_wake_boot(cur_end_idx) if cur_kind == "deep_sleep" else None
            sessions.append(cls._build_clicker_session(cur_kind, cur_pts, pod_id=pod_id, wake_boot=wb))
        return sessions

    @staticmethod
    def _summarize_clicker_sessions(sessions: list[dict[str, Any]]) -> dict[str, Any]:
        def _weighted_drain(
            kinds: tuple[str, ...],
            min_dur_min: float,
            *,
            skip_contaminated: bool = False,
        ) -> tuple[float | None, float | None, float]:
            tot_hr = 0.0
            tot_pct = 0.0
            tot_mv = 0.0
            has_mv = False
            tot_min = 0.0
            for s in sessions:
                if s["kind"] not in kinds:
                    continue
                if skip_contaminated and s.get("contaminatedByHiddenWake"):
                    continue
                tot_min += float(s["durationMin"])
                if s["durationMin"] < min_dur_min:
                    continue
                if s["startV"] is not None and s["endV"] is not None and (float(s["endV"]) - float(s["startV"])) >= 0.08:
                    continue
                if s["dropPct"] is None:
                    continue
                dur_hr = max(1e-6, (s["endMs"] - s["startMs"]) / 3_600_000.0)
                tot_hr += dur_hr
                tot_pct += float(s["dropPct"])
                if s["dropMv"] is not None:
                    tot_mv += float(s["dropMv"])
                    has_mv = True
            if tot_hr <= 0.0:
                return None, None, round(tot_min, 1)
            pct_hr = round(max(0.0, tot_pct / tot_hr), 2)
            mv_hr = round(max(0.0, tot_mv / tot_hr), 1) if has_mv else None
            return pct_hr, mv_hr, round(tot_min, 1)

        active_pct_hr, active_mv_hr, awake_sample_min = _weighted_drain(("awake", "stuck_awake"), 5.0)
        clean_sleep_pct_hr, clean_sleep_mv_hr, clean_sleep_min = _weighted_drain(("deep_sleep",), 15.0, skip_contaminated=True)
        raw_sleep_pct_hr, raw_sleep_mv_hr, raw_sleep_min = _weighted_drain(("deep_sleep",), 15.0, skip_contaminated=False)
        if clean_sleep_pct_hr is not None:
            sleep_pct_hr, sleep_mv_hr, sleep_sample_min = clean_sleep_pct_hr, clean_sleep_mv_hr, clean_sleep_min
        else:
            sleep_pct_hr, sleep_mv_hr, sleep_sample_min = raw_sleep_pct_hr, raw_sleep_mv_hr, raw_sleep_min
        stuck_min = round(sum(float(s["durationMin"]) for s in sessions if s["kind"] == "stuck_awake"), 1)
        est_hours_awake = round(100.0 / active_pct_hr, 1) if (active_pct_hr is not None and active_pct_hr > 0.05) else None
        return {
            "activeDrainPctPerHr": active_pct_hr,
            "activeDrainMvPerHr": active_mv_hr,
            "sleepDrainPctPerHr": sleep_pct_hr,
            "sleepDrainMvPerHr": sleep_mv_hr,
            "cleanSleepDrainPctPerHr": clean_sleep_pct_hr,
            "cleanSleepDrainMvPerHr": clean_sleep_mv_hr,
            "rawSleepDrainPctPerHr": raw_sleep_pct_hr,
            "rawSleepDrainMvPerHr": raw_sleep_mv_hr,
            "estimatedHoursAwake": est_hours_awake,
            "estimatedWorkoutsPerCharge": est_hours_awake,
            "awakeSampleMin": awake_sample_min,
            "sleepSampleMin": sleep_sample_min,
            "cleanSleepSampleMin": clean_sleep_min,
            "rawSleepSampleMin": raw_sleep_min,
            "stuckAwakeMin": stuck_min,
        }

    def get_clicker_battery_log(
        self,
        *,
        hours: float = 168.0,
        limit: int = 1000,
        pod: str | None = None,
    ) -> dict[str, Any]:
        """Return historical battery telemetry entries, per-pod segmented sessions, and drain-rate analytics."""
        now_ms = int(time.time() * 1000)
        cutoff_ms = (now_ms - int(hours * 3_600_000)) if hours > 0 else 0
        pod_filter = str(pod or "").strip().lower() or None
        raw_entries: list[dict[str, Any]] = []

        with self._clicker_lock:
            paths = [
                self.clicker_batt_log_path.with_name(self.clicker_batt_log_path.name + ".1"),
                self.clicker_batt_log_path,
            ]
            for p in paths:
                if not p.is_file():
                    continue
                try:
                    with p.open("r", encoding="utf-8") as fh:
                        for line in fh:
                            line = line.strip()
                            if not line:
                                continue
                            try:
                                obj = json.loads(line)
                            except json.JSONDecodeError:
                                continue
                            if not isinstance(obj, dict) or obj.get("tsMs") is None:
                                continue
                            if cutoff_ms > 0 and int(obj["tsMs"]) < cutoff_ms:
                                continue
                            obj["pod"] = obj.get("pod") or self._infer_clicker_pod_id(obj) or "pod1"
                            if pod_filter and str(obj["pod"]).lower() != pod_filter:
                                continue
                            raw_entries.append(obj)
                except OSError:
                    continue

        raw_entries.sort(key=lambda e: int(e["tsMs"]))
        total_matching = len(raw_entries)
        entries = raw_entries[-max(1, int(limit)):] if raw_entries else []

        pod_buckets: dict[str, list[dict[str, Any]]] = {}
        for e in entries:
            pid = str(e.get("pod") or "pod1")
            pod_buckets.setdefault(pid, []).append(e)

        sessions: list[dict[str, Any]] = []
        by_pod: dict[str, Any] = {}
        for pid, pod_ents in sorted(pod_buckets.items()):
            pod_sess = self._build_pod_sessions(pid, pod_ents)
            sessions.extend(pod_sess)
            by_pod[pid] = {
                "entryCount": len(pod_ents),
                "sessionCount": len(pod_sess),
                "latest": pod_ents[-1],
                "summary": self._summarize_clicker_sessions(pod_sess),
                "sessions": pod_sess,
            }
        sessions.sort(key=lambda s: int(s["startMs"]))

        return {
            "ok": True,
            "windowHours": hours,
            "totalEntries": total_matching,
            "returnedEntries": len(entries),
            "latest": entries[-1] if entries else None,
            "clicker": self.get_clicker_wallboard_state(now_ms),
            "entries": entries,
            "sessions": sessions,
            "summary": self._summarize_clicker_sessions(sessions),
            "byPod": by_pod,
        }

    def clicker_battery_log_csv(self, *, hours: float = 168.0, limit: int = 5000, pod: str | None = None) -> str:
        """Render the ArmoryClicker battery log window as CSV."""
        data = self.get_clicker_battery_log(hours=hours, limit=limit, pod=pod)
        cols = [
            "tsMs", "tsIso", "pod", "ip", "event", "source", "action", "gesture",
            "battPct", "battV", "battSource", "wakeRestV", "prevSleepRestV", "prevSleepAwakeSec",
            "usbPlugged", "awakeSec", "uptimeSec", "bootCount", "sleepCount", "panicCount",
            "resetReason", "rssi", "wifiMs", "sleepInSec", "sleepMin", "rev", "note",
        ]
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
        writer.writeheader()
        for row in data["entries"]:
            writer.writerow(row)
        return buf.getvalue()

    def clear_clicker_battery_log(self) -> dict[str, Any]:
        """Clear ArmoryClicker battery log files under lock."""
        removed = 0
        with self._clicker_lock:
            for p in (
                self.clicker_batt_log_path,
                self.clicker_batt_log_path.with_name(self.clicker_batt_log_path.name + ".1"),
            ):
                if p.is_file():
                    try:
                        p.unlink()
                        removed += 1
                    except OSError:
                        pass
        return {"ok": True, "removedFiles": removed}

    def _maybe_warn_clicker_low_battery(self, info: dict[str, Any], *, delay_sec: float = 3.0) -> bool:
        """Announce a rate-limited (once per 30 min) voice alert when ArmoryClicker reports <= 25% battery."""
        if str(info.get("source") or "").strip().lower() != "armoryclicker":
            return False
        raw_pct = info.get("batt_pct")
        try:
            pct = int(float(raw_pct)) if raw_pct is not None else -1
        except (TypeError, ValueError):
            return False
        if pct <= 0 or pct > 25:
            return False
        now_m = time.monotonic()
        if self._last_clicker_low_batt_mono > 0.0 and (now_m - self._last_clicker_low_batt_mono) < 1800.0:
            return False
        self._last_clicker_low_batt_mono = now_m
        self.log.warning("ArmoryClicker battery low (%d%%)", pct)

        def _speak_low_batt() -> None:
            if delay_sec > 0:
                time.sleep(delay_sec)
            try:
                self.play_house_audio_test({
                    "kind": "tts",
                    "target": "auto",
                    "text": f"Armory Clicker battery low, {pct} percent.",
                })
            except Exception as exc:
                self.log.debug("Low-battery TTS skipped: %s", exc)

        threading.Thread(target=_speak_low_batt, name="armory-clicker-low-batt", daemon=True).start()
        return True

    def execute_espnow_hot_mic_pcm(self, pcm_int16: Any, meta: dict[str, Any] | None = None) -> None:
        """Route continuous Always-Hot ESP-NOW chest-mic PCM into RoomVoiceService."""
        self.voice.feed_hot_mic_pcm(pcm_int16, meta)

    def execute_espnow_telemetry(self, event_name: str, meta: dict[str, Any] | None = None) -> dict[str, Any]:
        """Persist ESP-NOW boot, 5-min heartbeat, and sleep telemetry into clicker_battery.jsonl."""
        info = dict(meta) if isinstance(meta, dict) else {}
        info["event"] = str(event_name or "heartbeat").strip().lower() or "heartbeat"
        return self.ingest_clicker_telemetry(info)

    def set_clicker_transport_mode(
        self,
        mode: str,
        *,
        apply_wifi: bool = True,
    ) -> dict[str, Any]:
        """Persist and propagate clicker operating mode (`wifi` | `espnow_ptt` | `espnow_hot`)."""
        clean = str(mode or "").strip().lower()
        if clean == "espnow":
            clean = "espnow_ptt"
        if clean not in ("wifi", "espnow_ptt", "espnow_hot"):
            raise ValueError(f"Invalid clicker transport mode: {mode}")

        with self._clicker_lock:
            nxt = dict(self._clicker_state)
            nxt["desiredTransport"] = clean
            self._clicker_state = nxt
            clean_ip = str(nxt.get("ip") or "192.168.1.34").strip() or "192.168.1.34"
        self._save_clicker_state(nxt)

        res = self.espnow_bridge.set_desired_mode(clean)
        wifi_pushed = False
        wifi_skip_reason: str | None = None

        if clean != "wifi" and not self.espnow_bridge.connected:
            wifi_skip_reason = "dongle_not_connected"
        elif apply_wifi and self._voice_autostart and clean_ip.startswith(("192.168.", "127.0.0.1")):
            cfg_body: dict[str, Any] = {"transport": clean}
            if self.espnow_bridge.receiver_mac:
                cfg_body["rx_mac"] = self.espnow_bridge.receiver_mac
            try:
                req = urllib.request.Request(
                    f"http://{clean_ip}/api/config",
                    data=json.dumps(cfg_body).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=1.2) as r1:
                    if 200 <= int(getattr(r1, "status", 0) or 0) < 300:
                        req2 = urllib.request.Request(
                            f"http://{clean_ip}/api/reboot",
                            data=b"{}",
                            headers={"Content-Type": "application/json"},
                            method="POST",
                        )
                        try:
                            with urllib.request.urlopen(req2, timeout=1.2):
                                pass
                        except Exception:
                            pass
                        wifi_pushed = True
            except Exception:
                wifi_skip_reason = "clicker_not_on_wifi"
        elif not self._voice_autostart:
            wifi_skip_reason = "hardware_disabled"

        res["wifiPushed"] = wifi_pushed
        if wifi_skip_reason:
            res["wifiPushSkipped"] = wifi_skip_reason
        return res

    @property
    def dual_mic_ab_dir(self) -> Path:
        p = self.clicker_state_path.parent / "dual_mic_ab"
        p.mkdir(parents=True, exist_ok=True)
        return p

    def _safe_clicker_ip(self) -> str:
        with self._clicker_lock:
            ip = str(self._clicker_state.get("ip") or "192.168.1.34").strip() or "192.168.1.34"
        return ip

    @staticmethod
    def _validate_ab_wav_name(filename: str) -> str:
        clean = str(filename or "").strip()
        if not clean or Path(clean).name != clean or not re.match(r"^[A-Za-z0-9._-]+\.wav$", clean):
            raise ValueError(f"Invalid dual-mic clip filename: {filename}")
        return clean

    def dual_mic_check(self) -> dict[str, Any]:
        """Query `/api/mic/stereo-level` on ArmoryClicker over Wi-Fi (`3.5 s` timeout)."""
        ip = self._safe_clicker_ip()
        url = f"http://{ip}/api/mic/stereo-level"
        try:
            with urllib.request.urlopen(url, timeout=3.5) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            data["clickerIp"] = ip
            return data
        except Exception as exc:
            return {
                "ok": False,
                "ready": False,
                "left_ok": False,
                "right_ok": False,
                "status": "unreachable",
                "clickerIp": ip,
                "error": f"Clicker unreachable at {ip} ({exc}) — switch clicker to Wi-Fi for L/R check",
            }

    def dual_mic_capture(
        self,
        *,
        lid: str = "d1",
        condition: str = "music_voice",
        sec: int = 8,
        gain: int = 8,
    ) -> dict[str, Any]:
        """Capture a 2-channel 16 kHz stereo WAV from `/api/mic/record?ch=2`, run NLMS + metrics, and save."""
        clean_lid = str(lid or "d1").strip().lower()
        if clean_lid not in ("d1", "d2", "d3", "single", "custom"):
            raise ValueError(f"Unsupported lid code: {lid}")
        clean_cond = str(condition or "music_voice").strip().lower()
        if clean_cond not in ("music_voice", "music_only", "voice_only"):
            raise ValueError(f"Unsupported condition: {condition}")
        dur = max(3, min(15, int(sec)))
        g_val = max(2, min(12, int(gain)))
        ip = self._safe_clicker_ip()
        url = f"http://{ip}/api/mic/record?sec={dur}&ch=2&gain={g_val}"
        try:
            with urllib.request.urlopen(url, timeout=float(dur) + 8.0) as resp:
                wav_bytes = resp.read()
        except Exception as exc:
            raise RuntimeError(
                f"Stereo capture failed from {ip} ({exc}) — confirm clicker is in Wi-Fi mode (Rev v3.4.1+)"
            ) from exc

        if len(wav_bytes) < 44 or wav_bytes[:4] != b"RIFF" or wav_bytes[8:12] != b"WAVE":
            raise RuntimeError(f"Invalid WAV response from clicker ({len(wav_bytes)} bytes)")
        n_ch = int.from_bytes(wav_bytes[22:24], "little")
        if n_ch != 2:
            raise RuntimeError(
                f"Clicker returned {n_ch}-channel WAV (expected 2-ch stereo — flash Rev v3.4.1 first)"
            )

        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        stem = f"{ts}_{clean_lid}_{clean_cond}"
        ab_dir = self.dual_mic_ab_dir
        raw_path = ab_dir / f"{stem}.wav"
        raw_path.write_bytes(wav_bytes)

        stats = analyze_stereo_clip(
            raw_path,
            condition=clean_cond,
            lid=clean_lid,
            write_cleaned_wav=True,
        )
        stats["capturedAt"] = datetime.now().isoformat(timespec="seconds")
        stats["gain"] = g_val
        meta_path = ab_dir / f"{stem}.json"
        meta_path.write_text(json.dumps(stats, indent=2), encoding="utf-8")
        return {"ok": True, "clip": stats, **self.dual_mic_list_clips()}

    def dual_mic_list_clips(self) -> dict[str, Any]:
        """List saved dual-mic A/B stereo test clips (newest first) + per-lid summary."""
        ab_dir = self.dual_mic_ab_dir
        clips: list[dict[str, Any]] = []
        meta_files = sorted(ab_dir.glob("*.json"), key=lambda p: p.name, reverse=True)
        for mp in meta_files[:60]:
            try:
                data = json.loads(mp.read_text(encoding="utf-8"))
                wav_name = str(data.get("file") or mp.with_suffix(".wav").name)
                if not (ab_dir / wav_name).is_file():
                    continue
                clips.append(data)
            except Exception:
                continue
        return {
            "ok": True,
            "dir": str(ab_dir),
            "clips": clips,
            "summary": summarize_ab_clips(clips),
        }

    def dual_mic_delete_clip(self, filename: str) -> dict[str, Any]:
        """Delete a saved dual-mic A/B clip and its companion `_nlms.wav` & `.json`."""
        clean = self._validate_ab_wav_name(filename)
        ab_dir = self.dual_mic_ab_dir.resolve()
        target = (ab_dir / clean).resolve()
        if target.parent != ab_dir:
            raise ValueError("Invalid path")
        stem = target.stem[:-5] if target.stem.endswith("_nlms") else target.stem
        deleted: list[str] = []
        for cand in (ab_dir / f"{stem}.wav", ab_dir / f"{stem}_nlms.wav", ab_dir / f"{stem}.json"):
            if cand.is_file():
                cand.unlink()
                deleted.append(cand.name)
        return {"ok": True, "deleted": deleted, **self.dual_mic_list_clips()}

    def execute_espnow_voice_stream(
        self,
        stream_id: int,
        frame_iter: Any,
        meta: dict[str, Any],
        on_stop: Callable[[], None],
    ) -> dict[str, Any]:
        """Handle an incoming Pure ESP-NOW clicker voice hold stream (buttons/telemetry/VAD/ASR)."""
        info = meta if isinstance(meta, dict) else {}
        self.record_clicker_seen(info)
        self._maybe_warn_clicker_low_battery(info)
        src = str(info.get("source") or "armoryclicker_espnow").strip() or "armoryclicker_espnow"
        is_true_ptt = str(info.get("ptt_mode") or "").strip().lower() == "true_ptt"
        return self.voice.trigger_remote_mic_stream(
            frame_iter=frame_iter,
            source=src,
            max_sec=(6.0 if is_true_ptt else 4.5),
            silence_stop_sec=0.40,
            ptt_mode=is_true_ptt,
            on_stop=on_stop,
        )

    def launch_workout_remote(self, *, switch_tv: bool = True) -> dict[str, Any]:
        """Open `/remote` on the OptiPlex desktop browser and switch Main TV to HDMI 1 (PC)."""
        url = f"http://127.0.0.1:{int(self.port or DEFAULT_PORT)}/remote"
        opened = False
        err = ""
        try:
            if callable(self._launch_url_fn):
                opened = bool(self._launch_url_fn(url))
            else:
                opened = bool(webbrowser.open(url, new=0, autoraise=True))
                if not opened and sys.platform == "win32" and hasattr(os, "startfile"):
                    os.startfile(url)  # type: ignore[attr-defined]
                    opened = True
        except Exception as exc:
            err = str(exc)
            if sys.platform == "win32" and hasattr(os, "startfile") and not callable(self._launch_url_fn):
                try:
                    os.startfile(url)  # type: ignore[attr-defined]
                    opened = True
                    err = ""
                except Exception as exc2:
                    err = str(exc2)
        if switch_tv:
            def _switch_bg() -> None:
                try:
                    self.displays.execute("tv", "pc")
                except Exception as exc_tv:
                    self.log.debug("launch_workout_remote TV switch failed: %s", exc_tv)
            threading.Thread(target=_switch_bg, name="armory-remote-tv-pc", daemon=True).start()
        return {"ok": opened, "url": url, "switchTv": bool(switch_tv), **({"error": err} if err else {})}

    def trigger_clicker_action(self, action: str, meta: dict[str, Any] | None = None) -> dict[str, Any]:
        """Validate, gesture-map, record, and dispatch an ArmoryClicker button trigger or UI test."""
        clean = str(action or "").strip().lower()
        if clean not in VALID_CLICKER_ACTIONS:
            raise ValueError(f"Unsupported button action '{action}'")
        extra = dict(meta) if isinstance(meta, dict) else {}
        src = str(extra.get("source") or "test").strip() or "test"
        gesture = str(extra.get("gesture") or "test").strip().lower() or "test"

        with self.lock:
            cfg = self.clicker_cfg
        eff_action = clean
        if src != "test" and gesture != "test":
            if not cfg.enabled:
                self.record_clicker_seen(extra)
                return {"ok": True, "ignored": True, "reason": "disabled", "action": clean}
            gesture_map = {
                "single": cfg.single_action,
                "wake_single": cfg.single_action,
                "double": cfg.double_action,
                "wake_double": cfg.double_action,
                "triple": cfg.triple_action,
                "wake_triple": cfg.triple_action,
                "long": cfg.long_action,
                "wake_long": cfg.long_action,
                "hold": cfg.long_action,
            }
            if gesture in gesture_map:
                eff_action = gesture_map[gesture]

        ev_meta: dict[str, Any] = {
            **extra,
            "gesture": gesture,
            "source": src,
            "action": eff_action,
            "tsMs": int(extra.get("tsMs") or (time.time() * 1000)),
        }
        with self.lock:
            self._clicker_last_event = dict(ev_meta)
            self._clicker_last_source = src
            self._clicker_press_count += 1
        result = self.execute_clicker_action(eff_action, ev_meta)
        return {"ok": True, "action": eff_action, "event": ev_meta, "result": result}

    def execute_clicker_action(self, action: str, meta: dict[str, Any] | None = None) -> dict[str, Any]:
        """Execute an ArmoryClicker chest-strap button action on OptiPlex."""
        clean = str(action or "").strip().lower()
        info = meta if isinstance(meta, dict) else {}
        self.record_clicker_seen(info)
        self._maybe_warn_clicker_low_battery(info)
        if clean == "none":
            return {"ok": True, "action": "none", "ignored": True}
        wake_disp = format_wake_display(str(self.voice.cfg.wake_word or "hey jarvis"))
        if clean == "voice":
            src = str(info.get("source") or "armoryclicker").strip() or "armoryclicker"
            mic_ready = bool(info.get("mic_ready"))
            mic_url = str(info.get("mic_url") or "").strip()
            if mic_ready and (mic_url.startswith("http://192.168.") or mic_url.startswith("http://127.0.0.1")):
                is_true_ptt = (str(info.get("ptt_mode") or "").strip().lower() == "true_ptt") or ("ptt=1" in mic_url)
                return self.voice.trigger_remote_mic_wake(
                    mic_url=mic_url,
                    source=src,
                    max_sec=(6.0 if is_true_ptt else 4.5),
                    silence_stop_sec=0.40,
                    lead_delay_ms=0,
                    ptt_mode=is_true_ptt,
                )
            return self.voice.trigger_manual_wake(source=src, arm_window_ms=4_500)
        if clean == "check":
            entry = self.voice._emit_transcript(f"{wake_disp}, done", latency_ms=0, from_oww=True, source="armoryclicker")
            return {"ok": True, "action": "check", "entry": entry}
        if clean == "record":
            armed = self.active_server_armed_clip()
            phrase = f"{wake_disp}, stop recording" if armed is not None else f"{wake_disp}, record this"
            entry = self.voice._emit_transcript(phrase, latency_ms=0, from_oww=True, source="armoryclicker")
            return {"ok": True, "action": "record", "wasArmed": armed is not None, "entry": entry}
        if clean == "undo":
            entry = self.voice._emit_transcript(f"{wake_disp}, uncheck", latency_ms=0, from_oww=True, source="armoryclicker")
            return {"ok": True, "action": "undo", "voiceIntent": "uncheck", "entry": entry}
        return {"ok": False, "error": f"Unknown button action: {action}"}

    def play_house_audio_test(self, params: dict[str, Any]) -> dict[str, Any]:
        """Execute an explicit House Audio / Mode Test Bench cue with direct S330 fallback support."""
        def _play_s330(pcm: np.ndarray, sr: int, kind: str) -> bool:
            return self.voice._play_pcm_blocking(
                pcm, sr, lead_ms=160, tail_ms=120, target_peak=0.84, kind=kind, allow_router=False
            )

        return self.house_audio.test_play(
            kind=str(params.get("kind") or "chime"),
            mode=params.get("mode"),
            usage=params.get("usage"),
            gain=params.get("gain"),
            target=str(params.get("target") or "auto"),
            text=str(params.get("text") or "225 for 8, got it"),
            sfx_file=str(params.get("sfxFile") or ""),
            with_denon_duck=bool(params.get("withDenonDuck", False)),
            synthesize_tts_fn=self.voice.synthesize_tts_pcm,
            play_s330_fn=_play_s330,
        )


DASHBOARD_HTML = _render_dashboard_html()


def parse_http_range(range_header: str | None, file_size: int) -> tuple[int, int] | None | str:
    """Parse HTTP `Range: bytes=start-end`; returns `(start, end)`, `None` (no range), or `'invalid'`."""
    if not range_header:
        return None
    val = range_header.strip()
    if not val.startswith("bytes="):
        return "invalid"
    spec = val[len("bytes=") :].split(",")[0].strip()
    if "-" not in spec:
        return "invalid"
    left, right = spec.split("-", 1)
    try:
        if left == "":
            suffix = int(right)
            if suffix <= 0:
                return "invalid"
            start = max(0, file_size - suffix)
            end = file_size - 1
        elif right == "":
            start = int(left)
            end = file_size - 1
        else:
            start = int(left)
            end = min(int(right), file_size - 1)
    except ValueError:
        return "invalid"
    if start < 0 or end < start or start >= file_size:
        return "invalid"
    return (start, end)


def _is_allowed_origin(origin: str) -> bool:
    raw = str(origin or "").strip()
    if not raw:
        return True
    if raw in ("capacitor://localhost", "ionic://localhost"):
        return True
    try:
        u = urllib.parse.urlparse(raw)
    except Exception:
        return False
    if u.scheme not in ("http", "https") or not u.hostname:
        return False
    host = u.hostname.lower().rstrip(".")
    if host in ("localhost", "127.0.0.1", "::1") or host.endswith(".local"):
        return True
    parts = host.split(".")
    if len(parts) == 4 and all(p.isdigit() for p in parts):
        a, b = int(parts[0]), int(parts[1])
        if a == 10 or (a == 192 and b == 168) or (a == 172 and 16 <= b <= 31):
            return True
    return False


def _parse_num(val: Any, default: Any, lo: float, hi: float, *, as_int: bool = False) -> Any:
    if val is None or val == "":
        return default
    try:
        n = float(val)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(n):
        return default
    clamped = max(lo, min(hi, n))
    return int(round(clamped)) if as_int else clamped


_VOICE_AUDITIONS_HTML = _load_web_html("voice_auditions.html")


_VOICE_AUDIT_SLUG_RE = re.compile(r"^[A-Za-z0-9_-]{4,64}$")


def _import_voice_audit_mod():
    try:
        import nightly_voice_audit as nva  # type: ignore
        return nva
    except ImportError:
        from . import nightly_voice_audit as nva  # type: ignore
        return nva


_VOICE_AUDIT_HTML = _load_web_html("voice_audit.html")


def create_app(service: ArmoryCamService) -> Flask:
    app = Flask("armory-cam")
    app.config["MAX_CONTENT_LENGTH"] = 260 * 1024 * 1024

    @app.before_request
    def check_mutating_origin() -> Response | None:
        origin = (request.headers.get("Origin") or "").strip()
        if request.method in ("POST", "PUT", "DELETE", "PATCH") and origin and not _is_allowed_origin(origin):
            return jsonify({"ok": False, "error": "Origin not allowed"}), 403
        return None

    @app.after_request
    def add_cors(resp: Response) -> Response:
        origin = (request.headers.get("Origin") or "").strip()
        if origin:
            if _is_allowed_origin(origin):
                resp.headers["Access-Control-Allow-Origin"] = origin
                resp.headers["Vary"] = "Origin"
        else:
            resp.headers["Access-Control-Allow-Origin"] = "*"
        resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        resp.headers["Access-Control-Allow-Headers"] = "Content-Type, Range"
        resp.headers["Access-Control-Expose-Headers"] = "Content-Length, Content-Range, Accept-Ranges, X-Stream-Start-Ms, X-Stream-End-Ms"
        return resp

    @app.errorhandler(Exception)
    def handle_app_exception(exc: Exception) -> tuple[Response, int] | Response:
        if isinstance(exc, HTTPException):
            code = int(exc.code or 500)
            return jsonify({"ok": False, "error": str(exc.description or exc.name)}), code
        service.log.exception("Unhandled HTTP route error: %s", exc)
        return jsonify({"ok": False, "error": "Internal server error"}), 500

    @app.route("/<path:dummy>", methods=["OPTIONS"])
    @app.route("/", methods=["OPTIONS"])
    def handle_options(dummy: str = "") -> Response:
        return Response(status=204)

    @app.get("/favicon.ico")
    def favicon() -> Response:
        return Response(status=204)

    @app.get("/")
    def index() -> Response:
        resp = Response(_render_dashboard_html(), mimetype="text/html; charset=utf-8")
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/ping")
    def api_ping() -> Response:
        with service.lock:
            cams = [c.name for c in service.cameras if c.enabled]
            rec = service.recording
            paused = service.paused
            ret_days = service.retention_days
        prev = service.preview_drive_info()
        vx = service.voice.status_dict()
        payload: dict[str, Any] = {
            "service": "armory-cam",
            "serverEpochMs": int(time.time() * 1000),
            "recording": rec,
            "paused": paused,
            "retentionDays": ret_days,
            "cameras": cams,
            "armedClip": service.active_server_armed_clip(),
            "voice": {
                "enabled": vx["enabled"],
                "ready": vx["ready"],
                "listening": vx["listening"],
                "device": vx["device"],
            },
        }
        if prev.get("driveUrl"):
            payload["previewDriveUrl"] = prev["driveUrl"]
        if prev.get("updatedMs") is not None:
            payload["previewUpdatedMs"] = prev["updatedMs"]
        return jsonify(payload)

    @app.get("/api/preview.jpg")
    def api_preview_jpg() -> Response:
        if not service.preview_local_path.is_file():
            service.refresh_drive_preview()
        if not service.preview_local_path.is_file():
            return jsonify({"ok": False, "error": "Preview unavailable"}), 503
        resp = Response(service.preview_local_path.read_bytes(), mimetype="image/jpeg")
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/preview/refresh")
    def api_preview_refresh() -> Response:
        service.wake_cameras(hold_sec=45.0)
        res = service.refresh_drive_preview()
        return jsonify(res), (200 if res.get("ok") else 503)

    @app.get("/api/bump/live")
    def api_bump_live() -> Response:
        cam_name = request.args.get("camera") or ""
        if not cam_name:
            return jsonify({"ok": False, "error": "Missing camera parameter"}), 400
        service.wake_cameras(hold_sec=45.0)
        res = service.live_bump_alignment(cam_name)
        resp = jsonify(res)
        resp.headers["Cache-Control"] = "no-store"
        return resp, (200 if res.get("ok") else 404)

    @app.get("/api/bump/overlay.png")
    def api_bump_overlay_png() -> Response:
        cam_name = request.args.get("camera") or ""
        mode = request.args.get("mode") or "edges"
        color = request.args.get("color") or "cyan"
        if not cam_name:
            return jsonify({"ok": False, "error": "Missing camera parameter"}), 400
        png_bytes, err = service.get_bump_overlay_png(cam_name, mode=mode, color=color)
        if not png_bytes:
            return jsonify({"ok": False, "error": err or "Overlay unavailable"}), 404
        resp = Response(png_bytes, mimetype="image/png")
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/bump/baseline")
    def api_bump_baseline() -> Response:
        body = request.get_json(silent=True) or {}
        cam_name = str(body.get("camera") or "").strip() or None
        res = service.capture_bump_baseline(cam_name)
        return jsonify(res), (200 if res.get("ok") else 400)

    @app.post("/api/bump/adapt_views")
    def api_bump_adapt_views() -> Response:
        body = request.get_json(silent=True) or {}
        cam_name = str(body.get("camera") or "").strip()
        if not cam_name:
            return jsonify({"ok": False, "error": "Missing camera parameter"}), 400
        res = service.adapt_views_to_current_framing(cam_name)
        return jsonify(res), (200 if res.get("ok") else 400)

    @app.get("/api/status")
    def api_status() -> Response:
        return jsonify(service.status_snapshot())

    @app.get("/api/calibration/profiles")
    def api_calibration_profiles() -> Response:
        return jsonify(service.get_pose_profiles_summary())

    @app.post("/api/calibration/rebuild")
    def api_calibration_rebuild() -> Response:
        doc = pc.build_pose_profiles(service.root, save=True)
        with service._pose_cal_lock:
            service._pose_cal_cache = doc
            p = service.root / "calibration" / "pose_profiles.json"
            service._pose_cal_mtime = float(p.stat().st_mtime) if p.is_file() else -1.0
        return jsonify(service.get_pose_profiles_summary())

    @app.get("/api/config")
    def api_get_config() -> Response:
        with service.lock:
            cams = [
                {
                    **c.to_dict(),
                    "connected": bool(service.cam_connected.get(service._source_slug_for(c), False)),
                    "latestEnergy": float(service.latest_energy.get(c.slug, 0.0)),
                }
                for c in service.cameras
            ]
            payload = {
                "port": service.port,
                "retentionDays": service.retention_days,
                "audioSyncOffsetMs": service.audio_sync_offset_ms,
                "preRollSec": service.pre_roll_sec,
                "driveBackupDir": service.drive_backup_dir,
                "bumpAlertNtfy": service.bump_alert_ntfy,
                "motionRecord247": service.motion_record_247,
                "backup247Enabled": service.backup247_enabled,
                "backup247Root": str(service.backup247_root),
                "backup247ChunkSec": service.backup247_chunk_sec,
                "backup247MaxRawGb": service.backup247_max_raw_gb,
                "cameras": cams,
                "wallboard": service.wallboard_cfg.to_dict(),
                "voice": service.voice_cfg.to_dict(),
                "clicker": service.clicker_cfg.to_dict(),
                "houseAudio": service.house_audio_cfg.to_dict(),
                "displays": service.displays_cfg.to_dict(),
                "disk": service.disk_stats(),
            }
        return jsonify(payload)

    @app.post("/api/config")
    def api_post_config() -> Response:
        body = request.get_json(silent=True) or {}
        service.update_config(body)
        return jsonify({"ok": True})

    @app.post("/api/config/backup")
    def api_config_backup() -> Response:
        res = service.backup_optiplex_configs()
        return jsonify(res), (200 if res.get("ok") else 500)

    @app.post("/api/config/restore")
    def api_config_restore() -> Response:
        body = request.get_json(silent=True) or {}
        overwrite = bool(body.get("overwrite", False)) if isinstance(body, dict) else False
        res = service.restore_optiplex_configs(overwrite=overwrite)
        return jsonify(res), (200 if res.get("ok") else 404)

    @app.get("/wallboard")
    @app.get("/wallboard/")
    def wallboard_page() -> Response:
        resp = Response(service.wallboard.get_html(), mimetype="text/html; charset=utf-8")
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/wallboard/state")
    def wallboard_state() -> Response:
        resp = Response(service.wallboard.current_state_json(), mimetype="application/json")
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/wallboard/events")
    def wallboard_events() -> Response:
        def generate():
            with service.wallboard.cond:
                service.wallboard.sse_clients += 1
                last_seq = service.wallboard.seq
            try:
                last_ymd = datetime.now().strftime("%Y-%m-%d")
                initial = service.wallboard.current_state_json()
                yield f"data: {initial}\n\n".encode("utf-8")
                while not service._stop_event.is_set():
                    payload = None
                    with service.wallboard.cond:
                        if service.wallboard.seq == last_seq:
                            service.wallboard.cond.wait(timeout=15.0)
                        if service.wallboard.seq != last_seq:
                            last_seq = service.wallboard.seq
                            payload = service.wallboard.latest_json or service.wallboard.current_state_json()
                    cur_ymd = datetime.now().strftime("%Y-%m-%d")
                    if payload is None and cur_ymd != last_ymd:
                        last_ymd = cur_ymd
                        if service.wallboard.mode == "standby":
                            payload = service.wallboard.current_state_json()
                    elif payload is not None:
                        last_ymd = cur_ymd
                    if payload:
                        yield f"data: {payload}\n\n".encode("utf-8")
                    else:
                        yield b": ping\n\n"
            finally:
                with service.wallboard.cond:
                    service.wallboard.sse_clients = max(0, service.wallboard.sse_clients - 1)

        resp = Response(generate(), mimetype="text/event-stream")
        resp.headers["Cache-Control"] = "no-cache"
        resp.headers["X-Accel-Buffering"] = "no"
        return resp

    @app.post("/wallboard/voice")
    def wallboard_voice() -> Response:
        body = request.get_json(silent=True) or {}
        transcript = str(body.get("transcript") or "").strip()
        if not transcript:
            return jsonify({"ok": False, "error": "Empty transcript"}), 400
        with service.wallboard.cond:
            target_base = service.wallboard.source_url
        if not target_base:
            return jsonify({"ok": False, "error": "No active Pixel wallboard source URL"}), 503
        req = urllib.request.Request(
            f"{target_base}/api/voice",
            data=json.dumps({"transcript": transcript}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=2.0) as resp:
                raw = resp.read()
                return Response(raw or b'{"ok":true}', status=resp.status, mimetype="application/json")
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)}), 502

    @app.post("/api/wallboard/html")
    def api_wallboard_html() -> Response:
        body = request.get_json(silent=True) or {}
        html = body.get("html")
        if not isinstance(html, str) or not service.wallboard.save_uploaded_html(html):
            return jsonify({"ok": False, "error": "Invalid HTML"}), 400
        return jsonify({"ok": True})

    @app.post("/api/wallboard/state")
    def api_wallboard_state() -> Response:
        body = request.get_json(silent=True) or {}
        state_obj = body.get("state") if isinstance(body.get("state"), dict) else None
        workout_active = bool(body.get("workoutActive", False))
        source_url = str(body.get("sourceUrl") or "")
        remote_ts, ts_detail = service.is_remote_tailscale_client(request.remote_addr)
        if workout_active and remote_ts:
            return jsonify(
                {
                    "ok": True,
                    "armedClip": service.active_server_armed_clip(),
                    "suppressedAutoWake": True,
                    "reason": ts_detail,
                }
            )
        service.wallboard.update_state(state_obj, workout_active=workout_active, source_url=source_url)
        service.voice.set_wallboard_active(bool(workout_active and isinstance(state_obj, dict) and state_obj.get("mode") == "lift"))
        with service.lock:
            cfg = WallboardConfig.from_dict(service.wallboard_cfg.to_dict())
        if workout_active:
            service.touch_active_session()
            service._maybe_apply_denon_for_wallboard_state(state_obj)
            with service.adb.lock:
                service.adb.pending_sleep_at_ms = None
                service.adb.pending_sleep_reason = ""
                should_wake = (
                    cfg.enabled
                    and cfg.wake_on_start
                    and bool(service.adb.serial(cfg))
                    and not service.adb.tv_awake_requested
                    and not service.adb.manual_sleep_active
                )
            if should_wake:
                service.trigger_adb_wake_async(force=False)
        else:
            mode_str = str(state_obj.get("mode") or "standby") if isinstance(state_obj, dict) else "standby"
            if mode_str == "standby":
                service._clear_denon_workout_audio_key(revert_cardio=True)
                with service.adb.lock:
                    service.adb.manual_sleep_active = False
        return jsonify({"ok": True, "armedClip": service.active_server_armed_clip()})

    @app.post("/api/wallboard/wake")
    def api_wallboard_wake() -> Response:
        body = request.get_json(silent=True) or {}
        state_obj = body.get("state") if isinstance(body.get("state"), dict) else None
        source_url = str(body.get("sourceUrl") or "")
        force = bool(body.get("force", False))
        sync_flag = bool(body.get("sync", False))
        with service.lock:
            cfg = WallboardConfig.from_dict(service.wallboard_cfg.to_dict())
            url = service.effective_wallboard_url()
        if not force:
            remote_ts, ts_detail = service.is_remote_tailscale_client(request.remote_addr)
            if remote_ts:
                service.log.info("Wallboard ADB auto-wake suppressed (%s)", ts_detail)
                return jsonify(
                    {
                        "ok": True,
                        "wallboardUrl": url,
                        "fireTvHost": cfg.fire_tv_host,
                        "adb": {
                            "ok": True,
                            "skipped": True,
                            "state": service.adb.adb_state,
                            "message": f"Auto-wake suppressed for away Tailscale client ({ts_detail})",
                        },
                    }
                )
        service.wallboard.mark_active_wake(state_obj=state_obj, source_url=source_url)
        service.touch_active_session()
        service._maybe_apply_denon_for_wallboard_state(state_obj)
        if isinstance(state_obj, dict):
            service.voice.set_wallboard_active(state_obj.get("mode") == "lift")
        with service.adb.lock:
            blocked_by_manual_sleep = bool(not force and service.adb.manual_sleep_active)
        if not (cfg.enabled and cfg.wake_on_start) and not force:
            adb_res: dict[str, Any] = {"ok": False, "skipped": True, "message": "Wake on workout start disabled"}
        elif blocked_by_manual_sleep:
            adb_res = {
                "ok": True,
                "skipped": True,
                "state": service.adb.adb_state,
                "message": "Wallboard manually closed — say 'open the gym' or finish workout to re-enable auto-wake",
            }
        elif sync_flag:
            adb_res = service.adb.wake_and_launch(cfg, url, force=force)
        else:
            service.trigger_adb_wake_async(force=force)
            adb_res = {"queued": True, "state": service.adb.adb_state, "message": "Wake queued on OptiPlex"}
        return jsonify(
            {
                "ok": True,
                "wallboardUrl": url,
                "fireTvHost": cfg.fire_tv_host,
                "adb": adb_res,
            }
        )

    @app.post("/api/wallboard/replay")
    def api_wallboard_replay() -> Response:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Invalid replay payload"}), 400
        if bool(body.get("clear", False)):
            service.wallboard.set_replay(None)
            return jsonify({"ok": True, "replay": None})
        rep_url = str(body.get("url") or "").strip()
        if not rep_url:
            return jsonify({"ok": False, "error": "Missing clip/preview url"}), 400
        rate = float(_parse_num(body.get("rate"), 1.0, 0.1, 4.0))
        t0 = float(_parse_num(body.get("trimStartSec"), 0.0, 0.0, 3600.0))
        t1 = float(_parse_num(body.get("trimEndSec"), 0.0, 0.0, 3600.0))
        replay_obj = {
            "id": f"desk_{uuid.uuid4().hex[:8]}",
            "startedAtMs": int(time.time() * 1000),
            "url": rep_url,
            "title": str(body.get("title") or "Form Replay").strip(),
            "subtitle": str(body.get("subtitle") or "").strip(),
            "camera": str(body.get("camera") or "").strip(),
            "rate": rate,
            "trimStartSec": t0,
            "trimEndSec": t1,
        }
        saved = service.wallboard.set_replay(replay_obj)
        if bool(body.get("wake", True)):
            remote_ts, _ = service.is_remote_tailscale_client(request.remote_addr)
            if not remote_ts:
                with service.lock:
                    wcfg = WallboardConfig.from_dict(service.wallboard_cfg.to_dict())
                if wcfg.enabled and service.adb.serial(wcfg):
                    service.trigger_adb_wake_async(force=False)
        return jsonify({"ok": True, "replay": saved})

    @app.post("/api/wallboard/sleep")
    def api_wallboard_sleep() -> Response:
        body = request.get_json(silent=True) or {}
        state_obj = body.get("state") if isinstance(body.get("state"), dict) else None
        reason = str(body.get("reason") or "workout_finished")
        delay_sec = float(_parse_num(body.get("delaySec"), 0.0, 0.0, 86400.0))
        sync_flag = bool(body.get("sync", False))
        service.wallboard.update_state(state_obj, workout_active=False)
        service.voice.set_wallboard_active(False)
        if reason in ("workout_finished", "workout_end"):
            service._clear_denon_workout_audio_key(revert_cardio=True)
            service.trigger_clicker_sleep_async(reason=reason)
            with service.adb.lock:
                service.adb.manual_sleep_active = False
        with service.lock:
            cfg = WallboardConfig.from_dict(service.wallboard_cfg.to_dict())
        if reason != "manual" and (service.shows.is_armed() or service.shows.is_active()):
            return jsonify(
                {
                    "ok": True,
                    "scheduledDelaySec": 0,
                    "adb": {"ok": True, "skipped": True, "message": "Wallboard kept awake for armed/active show"},
                }
            )
        if reason != "manual" and not cfg.sleep_on_stop:
            return jsonify(
                {
                    "ok": True,
                    "scheduledDelaySec": 0,
                    "adb": {"ok": False, "skipped": True, "message": "Auto-sleep disabled"},
                }
            )
        if delay_sec == 0 and sync_flag:
            adb_res = service.adb.sleep_now(cfg, reason=reason)
        elif delay_sec > 0:
            adb_res = service.adb.schedule_sleep(cfg, delay_sec=delay_sec, reason=reason)
        else:
            service.trigger_adb_sleep_async(reason=reason, delay_sec=0.0)
            adb_res = {"queued": True, "state": service.adb.adb_state, "message": "Sleep queued on OptiPlex"}
        return jsonify({"ok": True, "scheduledDelaySec": delay_sec, "adb": adb_res})

    @app.post("/api/wallboard/adb/test")
    def api_wallboard_adb_test() -> Response:
        with service.lock:
            cfg = WallboardConfig.from_dict(service.wallboard_cfg.to_dict())
        res = service.adb.connect_and_probe(cfg)
        return jsonify(res)

    @app.get("/api/clicker/status")
    @app.get("/api/clicker/config")
    def api_clicker_status() -> Response:
        resp = jsonify(service.clicker_config_status())
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/espnow/status")
    def api_espnow_status() -> Response:
        resp = jsonify(service.espnow_bridge.status_dict())
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/espnow/queue-ota")
    def api_espnow_queue_ota() -> Response:
        body = request.get_json(silent=True) or {}
        enabled = bool(body.get("enabled", True))
        return jsonify(service.espnow_bridge.queue_ota(enabled))

    @app.post("/api/espnow/mode")
    def api_espnow_mode() -> Response:
        body = request.get_json(silent=True) or {}
        raw_mode = str(body.get("mode") or "").strip().lower()
        apply_wifi = bool(body.get("applyWifi", True))
        try:
            res = service.set_clicker_transport_mode(raw_mode, apply_wifi=apply_wifi)
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        return jsonify(res)

    @app.get("/api/clicker/dual-mic/check")
    def api_clicker_dual_mic_check() -> Response:
        res = service.dual_mic_check()
        resp = jsonify(res)
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/clicker/dual-mic/clips")
    def api_clicker_dual_mic_clips() -> Response:
        resp = jsonify(service.dual_mic_list_clips())
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/clicker/dual-mic/capture")
    def api_clicker_dual_mic_capture() -> Response:
        body = request.get_json(silent=True) or {}
        try:
            res = service.dual_mic_capture(
                lid=str(body.get("lid") or "d1"),
                condition=str(body.get("condition") or "music_voice"),
                sec=int(body.get("sec") or 8),
                gain=int(body.get("gain") or 8),
            )
            return jsonify(res)
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)}), 502

    @app.get("/api/clicker/dual-mic/audio/<path:filename>")
    def api_clicker_dual_mic_audio(filename: str) -> Response:
        try:
            clean = service._validate_ab_wav_name(filename)
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        ab_dir = service.dual_mic_ab_dir.resolve()
        target = (ab_dir / clean).resolve()
        if target.parent != ab_dir or not target.is_file():
            return jsonify({"ok": False, "error": "Clip not found"}), 404
        return send_file(target, mimetype="audio/wav", as_attachment=False, download_name=clean)

    @app.delete("/api/clicker/dual-mic/clips/<path:filename>")
    def api_clicker_dual_mic_delete(filename: str) -> Response:
        try:
            return jsonify(service.dual_mic_delete_clip(filename))
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.post("/api/clicker/config")
    def api_clicker_config() -> Response:
        body = request.get_json(silent=True) or {}
        res = service.update_clicker_config(body, sync_pod=True)
        return jsonify(res)

    @app.post("/api/clicker/trigger")
    @app.post("/api/bt-button/trigger")
    def api_clicker_trigger() -> Response:
        body = request.get_json(silent=True) or {}
        act = str(body.get("action") or "").strip().lower()
        src = str(body.get("source") or "test").strip() or "test"
        try:
            res = service.trigger_clicker_action(act, {**body, "source": src})
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        return jsonify({**res, "clickerConfig": service.clicker_config_status()})

    @app.post("/api/clicker/telemetry")
    def api_clicker_telemetry() -> Response:
        body = request.get_json(silent=True) or {}
        res = service.ingest_clicker_telemetry(body)
        return jsonify(res)

    @app.get("/api/clicker/battery-log")
    def api_clicker_battery_log() -> Response:
        raw_hours = request.args.get("hours", "168")
        try:
            hours = float(raw_hours)
        except (TypeError, ValueError):
            hours = 168.0
        hours = max(0.0, min(8760.0, hours))
        raw_limit = request.args.get("limit", "1000")
        try:
            limit = int(raw_limit)
        except (TypeError, ValueError):
            limit = 1000
        limit = max(1, min(5000, limit))
        fmt = str(request.args.get("format") or "json").strip().lower()
        pod_arg = str(request.args.get("pod") or "").strip().lower() or None
        if fmt == "csv":
            csv_txt = service.clicker_battery_log_csv(hours=hours, limit=limit, pod=pod_arg)
            resp = Response(csv_txt, mimetype="text/csv; charset=utf-8")
            resp.headers["Content-Disposition"] = 'attachment; filename="clicker_battery_log.csv"'
            resp.headers["Cache-Control"] = "no-store"
            return resp
        resp = jsonify(service.get_clicker_battery_log(hours=hours, limit=limit, pod=pod_arg))
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/clicker/battery-log/clear")
    def api_clicker_battery_log_clear() -> Response:
        return jsonify(service.clear_clicker_battery_log())

    @app.post("/api/clicker/sleep")
    def api_clicker_sleep() -> Response:
        queued = service.trigger_clicker_sleep_async(reason="manual_api")
        return jsonify({"ok": True, "queued": queued})

    @app.post("/api/clicker/ota")
    def api_clicker_ota() -> Response:
        body = request.get_json(silent=True) or {}
        ip_arg = str(body.get("ip") or "").strip() or None
        res = service.push_clicker_ota(ip=ip_arg)
        code = 200 if res.get("ok") else 502
        return jsonify({**res, "clickerConfig": service.clicker_config_status()}), code

    @app.get("/api/voice/status")
    def api_voice_status() -> Response:
        resp = jsonify(service.voice.status_dict(include_devices=True))
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/voice/events")
    def api_voice_events() -> Response:
        wake_arg = request.args.get("wake")
        clean_wake = str(wake_arg).strip() if wake_arg is not None else ""
        if clean_wake:
            with service.voice.lock:
                should_set_global = service.voice.sse_clients == 0 and service.voice.cfg.wake_engine != "openwakeword"
            if should_set_global:
                service.voice.set_context(wake_word=clean_wake)
        after_raw = request.args.get("afterId")
        after_id = int(after_raw) if after_raw and after_raw.isdigit() else None
        resp = Response(
            service.voice.subscribe_sse(after_id=after_id),
            mimetype="text/event-stream",
        )
        resp.headers["Cache-Control"] = "no-cache"
        resp.headers["X-Accel-Buffering"] = "no"
        return resp

    @app.get("/api/voice/meter/stream")
    def api_voice_meter_stream() -> Response:
        resp = Response(service.voice.subscribe_meter_sse(), mimetype="text/event-stream")
        resp.headers["Cache-Control"] = "no-cache"
        resp.headers["X-Accel-Buffering"] = "no"
        return resp

    @app.post("/api/voice/context")
    def api_voice_context() -> Response:
        body = request.get_json(silent=True) or {}
        active_arg = bool(body["active"]) if "active" in body else None
        wake_arg = str(body["wakeWord"]) if "wakeWord" in body else None
        bias_arg = body.get("biasPhrases") if isinstance(body.get("biasPhrases"), list) else None
        rb_arg = bool(body["readback"]) if "readback" in body else None
        active_set_arg = body.get("activeSet") if isinstance(body.get("activeSet"), dict) else None
        st = service.voice.set_context(
            active=active_arg,
            wake_word=wake_arg,
            bias_phrases=bias_arg,
            readback=rb_arg,
            active_set=active_set_arg,
        )
        return jsonify({"ok": True, "status": st})

    @app.post("/api/voice/ack")
    def api_voice_ack() -> Response:
        body = request.get_json(silent=True) or {}
        armed_arg = bool(body["armed"]) if "armed" in body and body["armed"] is not None else None
        speech_arg = str(body.get("speech") or "")
        text_arg = str(body.get("text") or "")
        kind_arg = str(body.get("kind") or "")
        commit_mode_arg = str(body.get("setCommitMode") or "").strip().lower() or None
        res = service.voice.handle_ack(
            armed=armed_arg,
            speech=speech_arg,
            text=text_arg,
            kind=kind_arg,
            set_commit_mode=commit_mode_arg,
        )
        return jsonify(res)

    @app.post("/api/voice/config")
    def api_voice_config() -> Response:
        body = request.get_json(silent=True) or {}
        with service.lock:
            service.voice_cfg = service.voice.update_config(body)
            service.save_config()
            cfg_dict = service.voice_cfg.to_dict()
        return jsonify({"ok": True, "config": cfg_dict, "status": service.voice.status_dict()})

    @app.post("/api/voice/ref-veto/purge")
    def api_voice_ref_veto_purge() -> Response:
        body = request.get_json(silent=True) or {}
        res = service.voice.purge_ref_song_bank(all_profiles=bool(body.get("allProfiles")))
        return jsonify({**res, "status": service.voice.status_dict()})

    @app.post("/api/voice/test-listen")
    def api_voice_test_listen() -> Response:
        body = request.get_json(silent=True) or {}
        if body.get("active") is False:
            sec = 0.0
        else:
            sec = float(body.get("seconds", 60) or 0)
        st = service.voice.start_test_listen(sec)
        return jsonify({"ok": True, "status": st})

    @app.post("/api/voice/test-speak")
    def api_voice_test_speak() -> Response:
        body = request.get_json(silent=True) or {}
        text = str(body.get("text") or "Armory room mic ready").strip()
        spoke = service.voice.speak_confirmation(text)
        return jsonify({"ok": True, "spoke": spoke, "text": text})

    @app.get("/api/voice/wake-studio")
    def api_voice_wake_studio() -> Response:
        resp = jsonify({"ok": True, **service.wake_trainer.studio_state(service.voice)})
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/voice/wake-studio/enroll")
    def api_voice_wake_studio_enroll() -> Response:
        body = request.get_json(silent=True) or {}
        action = str(body.get("action") or "start").strip().lower()
        if action == "stop":
            enr = service.voice.stop_wake_enrollment()
            return jsonify({"ok": True, "enrollment": enr, "studio": service.wake_trainer.studio_state(service.voice)})
        entry = WakeWordTrainerManager.resolve_entry(str(body.get("phrase") or ""))
        if entry is None:
            return jsonify({"ok": False, "error": "Unsupported wake word"}), 400
        target_reps = int(_parse_num(body.get("targetReps"), 20, 1, 60))
        enr = service.voice.start_wake_enrollment(entry["phrase"], target_reps=target_reps)
        return jsonify({"ok": True, "enrollment": enr, "studio": service.wake_trainer.studio_state(service.voice)})

    @app.get("/api/voice/wake-studio/clip/<slug>/<filename>")
    def api_voice_wake_studio_clip_get(slug: str, filename: str) -> Response:
        entry = WakeWordTrainerManager.resolve_entry(slug)
        if entry is None or not _WAKE_CLIP_NAME_RE.match(str(filename or "")):
            return Response(status=404)
        wav_p = service.wake_trainer.user_dir_for(entry["slug"]) / Path(filename).name
        if not wav_p.is_file():
            return Response(status=404)
        resp = Response(wav_p.read_bytes(), mimetype="audio/wav")
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.delete("/api/voice/wake-studio/clip/<slug>/<filename>")
    def api_voice_wake_studio_clip_del(slug: str, filename: str) -> Response:
        if not service.wake_trainer.delete_clip(slug, filename):
            return jsonify({"ok": False, "error": "Clip not found"}), 404
        return jsonify({"ok": True, "studio": service.wake_trainer.studio_state(service.voice)})

    @app.post("/api/voice/wake-studio/clips/clear")
    def api_voice_wake_studio_clips_clear() -> Response:
        body = request.get_json(silent=True) or {}
        entry = WakeWordTrainerManager.resolve_entry(str(body.get("slug") or body.get("phrase") or ""))
        if entry is None:
            return jsonify({"ok": False, "error": "Unsupported wake word"}), 400
        removed = service.wake_trainer.clear_clips(entry["slug"])
        return jsonify({"ok": True, "removed": removed, "studio": service.wake_trainer.studio_state(service.voice)})

    @app.post("/api/voice/wake-studio/train")
    def api_voice_wake_studio_train() -> Response:
        body = request.get_json(silent=True) or {}
        phrase = str(body.get("phrase") or "").strip()
        force_full = bool(body.get("forceFull", False))
        ok, msg = service.wake_trainer.start_training(phrase, force_full=force_full, voice_svc=service.voice)
        if not ok:
            code = 409 if ("Already training" in msg or "active workout" in msg.lower()) else 400
            return jsonify({"ok": False, "error": msg, "studio": service.wake_trainer.studio_state(service.voice)}), code
        return jsonify({"ok": True, "message": msg, "studio": service.wake_trainer.studio_state(service.voice)}), 202

    @app.post("/api/voice/wake-studio/restore-stock")
    def api_voice_wake_studio_restore() -> Response:
        body = request.get_json(silent=True) or {}
        phrase = str(body.get("phrase") or "hey jarvis").strip()
        ok, msg = service.wake_trainer.restore_stock(phrase, voice_svc=service.voice)
        if not ok:
            return jsonify({"ok": False, "error": msg}), 400
        return jsonify({"ok": True, "message": msg, "studio": service.wake_trainer.studio_state(service.voice)})

    @app.post("/api/voice/wake-studio/activate")
    def api_voice_wake_studio_activate() -> Response:
        body = request.get_json(silent=True) or {}
        entry = WakeWordTrainerManager.resolve_entry(str(body.get("phrase") or ""))
        if entry is None:
            return jsonify({"ok": False, "error": "Unsupported wake word"}), 400
        with service.lock:
            service.voice_cfg = service.voice.update_config({"wakeWord": entry["phrase"], "wakeEngine": "openwakeword"})
            service.save_config()
            cfg_dict = service.voice_cfg.to_dict()
        service.voice.reload_oww_model(entry["phrase"])
        return jsonify({"ok": True, "config": cfg_dict, "studio": service.wake_trainer.studio_state(service.voice)})

    _AUDITION_DEFAULT_TEXT = "Atlas online. 225 for 8, locked in. Recording Rack Cam. App not connected."
    _AUDITION_BY_SLUG = {v["slug"]: v for v in ATLAS_VOICE_CATALOG}
    _AUDITION_BY_ID = {v["id"]: v for v in ATLAS_VOICE_CATALOG}

    @app.get("/voice-auditions")
    def voice_auditions_page() -> Response:
        resp = Response(_load_web_html("voice_auditions.html"), mimetype="text/html; charset=utf-8")
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/voice-audit")
    @app.get("/voice-audit/<slug>")
    def voice_audit_page(slug: str | None = None) -> Response:
        if slug is not None and not _VOICE_AUDIT_SLUG_RE.match(str(slug)):
            return Response("Invalid audit report slug", status=400, mimetype="text/plain")
        resp = Response(_load_web_html("voice_audit.html"), mimetype="text/html; charset=utf-8")
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/voice/audits")
    def api_voice_audits() -> Response:
        audits_dir = service.root / "audits"
        items: list[dict[str, Any]] = []
        if audits_dir.is_dir():
            files = sorted(audits_dir.glob("*_voice_audit.json"), key=lambda p: p.name, reverse=True)
            for p in files:
                slug = p.stem[:-len("_voice_audit")] if p.stem.endswith("_voice_audit") else p.stem
                if not _VOICE_AUDIT_SLUG_RE.match(slug):
                    continue
                try:
                    data = json.loads(p.read_text(encoding="utf-8"))
                except Exception:
                    continue
                date_str = str(data.get("date") or slug[:10])
                sc = data.get("scorecard") or {}
                anom = data.get("anomalies") or {}
                rev_p = audits_dir / f"reviewed_{date_str}.json"
                rev_data: dict[str, Any] = {}
                if rev_p.is_file():
                    try:
                        rev_data = json.loads(rev_p.read_text(encoding="utf-8"))
                    except Exception:
                        rev_data = {}
                items.append({
                    "slug": slug,
                    "date": date_str,
                    "generatedAt": data.get("generatedAt", ""),
                    "totalCommands": int(sc.get("totalCommands") or 0),
                    "landed": int(sc.get("landed") or 0),
                    "missed": int(sc.get("missed") or 0),
                    "falseDucks": int(sc.get("falseDucks") or 0),
                    "falseEmits": int(sc.get("falseEmits") or 0),
                    "hitRatePct": float(sc.get("hitRatePct") or 0.0),
                    "needsReview": bool(anom.get("needsReview")),
                    "reviewed": bool(rev_data.get("reviewed")),
                    "verdictTitle": str(rev_data.get("verdictTitle") or ""),
                })
        resp = jsonify({"ok": True, "audits": items})
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/voice/audits/<slug>")
    def api_voice_audit_detail(slug: str) -> Response:
        clean_slug = str(slug or "").strip()
        if not _VOICE_AUDIT_SLUG_RE.match(clean_slug):
            return jsonify({"ok": False, "error": "Invalid audit slug"}), 400
        audits_dir = service.root / "audits"
        json_p = audits_dir / f"{clean_slug}_voice_audit.json"
        if not json_p.is_file():
            return jsonify({"ok": False, "error": f"Audit {clean_slug} not found"}), 404
        try:
            summary = json.loads(json_p.read_text(encoding="utf-8"))
        except Exception as exc:
            return jsonify({"ok": False, "error": f"Failed to parse audit JSON: {exc}"}), 500

        date_str = str(summary.get("date") or clean_slug[:10])
        if not summary.get("afterAction"):
            try:
                nva = _import_voice_audit_mod()
                s_ms, e_ms = nva._day_bounds_ms(date_str)
                evs = nva.load_voice_events(service.root, s_ms, e_ms)
                summary["afterAction"] = nva.diagnose_audit_after_action(summary, evs)
            except Exception:
                summary["afterAction"] = {}

        md_p = audits_dir / f"{clean_slug}_voice_audit.md"
        markdown = md_p.read_text(encoding="utf-8", errors="replace") if md_p.is_file() else ""

        review: dict[str, Any] | None = None
        rev_p = audits_dir / f"reviewed_{date_str}.json"
        if rev_p.is_file():
            try:
                review = json.loads(rev_p.read_text(encoding="utf-8"))
            except Exception:
                review = None

        resp = jsonify({
            "ok": True,
            "slug": clean_slug,
            "summary": summary,
            "markdown": markdown,
            "review": review,
        })
        resp.headers["Cache-Control"] = "no-store"
        return resp

    def _load_clip_review_doc(slug: str) -> dict[str, Any]:
        rev_p = service.root / "audits" / "reviews" / f"{slug}_clip_review.json"
        if not rev_p.is_file():
            return {"slug": slug, "sets": {}}
        try:
            data = json.loads(rev_p.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("sets"), dict):
                return data
        except Exception:
            pass
        return {"slug": slug, "sets": {}}

    @app.get("/clip-audit")
    @app.get("/clip-audit/<slug>")
    def clip_audit_page(slug: str | None = None) -> Response:
        if slug is not None and not _VOICE_AUDIT_SLUG_RE.match(str(slug)):
            return Response("Invalid clip audit slug", status=400, mimetype="text/plain")
        resp = Response(CLIP_AUDIT_HTML, mimetype="text/html; charset=utf-8")
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/clips/audits")
    def api_clips_audits() -> Response:
        audits_dir = service.root / "audits"
        items: list[dict[str, Any]] = []
        if audits_dir.is_dir():
            files = sorted(audits_dir.glob("*_clip_audit.json"), key=lambda p: p.name, reverse=True)
            for p in files:
                slug = p.stem[:-len("_clip_audit")] if p.stem.endswith("_clip_audit") else p.stem
                if not _VOICE_AUDIT_SLUG_RE.match(slug):
                    continue
                try:
                    data = json.loads(p.read_text(encoding="utf-8"))
                except Exception:
                    continue
                sc = data.get("scorecard") or {}
                rev_doc = _load_clip_review_doc(slug)
                rev_sets = rev_doc.get("sets") or {}
                rev_count = sum(1 for v in rev_sets.values() if isinstance(v, dict) and v.get("reviewed"))
                items.append({
                    "slug": slug,
                    "date": str(data.get("date") or slug[:10]),
                    "generatedAt": str(data.get("generatedAt") or ""),
                    "totalSets": int(sc.get("totalSets") or 0),
                    "ok": int(sc.get("ok") or 0),
                    "trimLoose": int(sc.get("trimLoose") or 0),
                    "cutShort": int(sc.get("cutShort") or 0),
                    "overlap": int(sc.get("overlap") or 0),
                    "bogus": int(sc.get("bogus") or 0),
                    "missing": int(sc.get("missing") or 0),
                    "cleanRatePct": float(sc.get("cleanRatePct") or 0.0),
                    "reclaimableDeadSec": float(sc.get("reclaimableDeadSec") or 0.0),
                    "needsReview": bool(data.get("needsReview")),
                    "reviewedCount": rev_count,
                })
        resp = jsonify({"ok": True, "audits": items})
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/clips/audits/<slug>")
    def api_clips_audit_detail(slug: str) -> Response:
        clean_slug = str(slug or "").strip()
        if not _VOICE_AUDIT_SLUG_RE.match(clean_slug):
            return jsonify({"ok": False, "error": "Invalid audit slug"}), 400
        audits_dir = service.root / "audits"
        json_p = audits_dir / f"{clean_slug}_clip_audit.json"
        if not json_p.is_file():
            return jsonify({"ok": False, "error": f"Clip audit {clean_slug} not found"}), 404
        try:
            report = json.loads(json_p.read_text(encoding="utf-8"))
        except Exception as exc:
            return jsonify({"ok": False, "error": f"Failed to parse clip audit JSON: {exc}"}), 500
        md_p = audits_dir / f"{clean_slug}_clip_audit.md"
        markdown = md_p.read_text(encoding="utf-8", errors="replace") if md_p.is_file() else ""
        review_doc = _load_clip_review_doc(clean_slug)
        resp = jsonify({
            "ok": True,
            "slug": clean_slug,
            "report": report,
            "markdown": markdown,
            "review": review_doc,
        })
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/clips/audits/<slug>/review")
    def api_clips_audit_save_review(slug: str) -> Response:
        clean_slug = str(slug or "").strip()
        if not _VOICE_AUDIT_SLUG_RE.match(clean_slug):
            return jsonify({"ok": False, "error": "Invalid audit slug"}), 400
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Expected JSON body"}), 400

        audits_dir = service.root / "audits"
        reviews_dir = audits_dir / "reviews"
        reviews_dir.mkdir(parents=True, exist_ok=True)
        audit_json = audits_dir / f"{clean_slug}_clip_audit.json"
        audit_date = clean_slug[:10]
        if audit_json.is_file():
            try:
                audit_date = str(json.loads(audit_json.read_text(encoding="utf-8")).get("date") or audit_date)
            except Exception:
                pass

        with service.lock:
            rev_doc = _load_clip_review_doc(clean_slug)
            sets_map = rev_doc.setdefault("sets", {})
            updated_keys: list[str] = []

            if isinstance(body.get("sets"), dict):
                for k, v in body["sets"].items():
                    sk = str(k or "").strip()
                    if sk and isinstance(v, dict):
                        sets_map[sk] = v
                        updated_keys.append(sk)
            elif body.get("setKey") and isinstance(body.get("entry"), dict):
                sk = str(body["setKey"]).strip()
                if not sk:
                    return jsonify({"ok": False, "error": "Empty setKey"}), 400
                sets_map[sk] = body["entry"]
                updated_keys.append(sk)
            else:
                return jsonify({"ok": False, "error": "Provide {setKey, entry} or {sets}"}), 400

            now_iso = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            rev_doc["slug"] = clean_slug
            rev_doc["date"] = audit_date
            rev_doc["updatedAt"] = now_iso

            rev_path = reviews_dir / f"{clean_slug}_clip_review.json"
            tmp_rev = reviews_dir / f".{clean_slug}_clip_review.tmp"
            tmp_rev.write_text(json.dumps(rev_doc, indent=2), encoding="utf-8")
            os.replace(tmp_rev, rev_path)

            idx_path = audits_dir / "ground_truth_index.json"
            idx_map: dict[str, Any] = {}
            if idx_path.is_file():
                try:
                    loaded = json.loads(idx_path.read_text(encoding="utf-8"))
                    if isinstance(loaded, dict):
                        idx_map = loaded
                except Exception:
                    idx_map = {}
            for sk in updated_keys:
                ent = sets_map[sk]
                lan_parts = [p for p in str(ent.get("lanUrl") or "").split("/") if p]
                clip_date = (
                    lan_parts[1]
                    if len(lan_parts) >= 3 and lan_parts[0] == "clips" and len(lan_parts[1]) == 10 and lan_parts[1][4] == "-"
                    else audit_date
                )
                idx_map[f"{clean_slug}|{sk}"] = {
                    "slug": clean_slug,
                    "date": clip_date,
                    "setKey": sk,
                    "exId": ent.get("exId"),
                    "exName": ent.get("exName"),
                    "camera": ent.get("camera"),
                    "setLabel": ent.get("setLabel"),
                    "fileName": ent.get("fileName"),
                    "autoStatus": ent.get("autoStatus"),
                    "autoReps": ent.get("autoReps"),
                    "loggedReps": ent.get("loggedReps"),
                    "trimStartSec": ent.get("trimStartSec"),
                    "trimEndSec": ent.get("trimEndSec"),
                    "origDurSec": ent.get("origDurSec"),
                    **(
                        {"origStartExtendSec": ent.get("origStartExtendSec")}
                        if ent.get("origStartExtendSec") is not None
                        else {}
                    ),
                    **(
                        {"origEndExtendSec": ent.get("origEndExtendSec")}
                        if ent.get("origEndExtendSec") is not None
                        else {}
                    ),
                    **(
                        {"recutFromTape": ent.get("recutFromTape")}
                        if isinstance(ent.get("recutFromTape"), dict)
                        else {}
                    ),
                    "groundTruthReps": ent.get("groundTruthReps"),
                    "verdicts": ent.get("verdicts"),
                    "notes": ent.get("notes"),
                    "updatedAt": now_iso,
                }
            tmp_idx = audits_dir / ".ground_truth_index.tmp"
            tmp_idx.write_text(json.dumps(idx_map, indent=2), encoding="utf-8")
            os.replace(tmp_idx, idx_path)

            rev_count = sum(1 for v in sets_map.values() if isinstance(v, dict) and v.get("reviewed"))

        recut_job_id: str | None = None
        if body.get("setKey") and isinstance(body.get("entry"), dict):
            sk_single = str(body["setKey"]).strip()
            ent_single = body["entry"]
            try:
                ts_f = float(ent_single.get("trimStartSec"))
                te_f = float(ent_single.get("trimEndSec"))
                od_f = float(ent_single.get("origDurSec") or 0.0)
            except (TypeError, ValueError):
                ts_f, te_f, od_f = 0.0, 0.0, 0.0
            verdicts_low = {str(v).strip().lower() for v in (ent_single.get("verdicts") or [])}
            is_bogus_v = bool(
                verdicts_low & {"not_a_lift", "bogus", "non_lift", "wrong_exercise", "wrong_camera", "bad_video"}
            )
            is_extended = (od_f > 0.0) and ((ts_f < -0.15) or (te_f > od_f + 0.15)) and (not is_bogus_v)
            if is_extended:
                audit_set_meta: dict[str, Any] = {}
                if audit_json.is_file():
                    try:
                        adoc = json.loads(audit_json.read_text(encoding="utf-8"))
                        for item in (adoc.get("sets") or []):
                            if isinstance(item, dict) and str(item.get("setKey") or "") == sk_single:
                                audit_set_meta = item
                                break
                    except Exception:
                        audit_set_meta = {}
                r_sid = str(ent_single.get("sessionId") or audit_set_meta.get("sessionId") or "").strip()
                r_cam = str(ent_single.get("camera") or audit_set_meta.get("camera") or "").strip()
                r_lan = str(ent_single.get("lanUrl") or audit_set_meta.get("lanUrl") or "").strip()
                r_fn = str(ent_single.get("fileName") or audit_set_meta.get("fileName") or "").strip()
                try:
                    c_start_ms = int(ent_single.get("clipStartMs") or audit_set_meta.get("clipStartMs") or 0)
                    c_end_ms = int(ent_single.get("clipEndMs") or audit_set_meta.get("clipEndMs") or 0)
                except (TypeError, ValueError):
                    c_start_ms, c_end_ms = 0, 0
                if c_start_ms > 0 and (r_lan or r_fn):
                    new_s_ms = int(round(c_start_ms + ts_f * 1000.0))
                    new_e_ms = int(round(c_start_ms + te_f * 1000.0))
                    start_ext = max(0.0, -ts_f)
                    end_ext = max(0.0, te_f - od_f)
                    prev_ent = sets_map.get(sk_single) if isinstance(sets_map.get(sk_single), dict) else {}
                    try:
                        prev_se = float(prev_ent.get("origStartExtendSec") or 0.0)
                    except (TypeError, ValueError):
                        prev_se = 0.0
                    try:
                        prev_ee = float(prev_ent.get("origEndExtendSec") or 0.0)
                    except (TypeError, ValueError):
                        prev_ee = 0.0
                    acc_se = round(min(15.0, prev_se + start_ext), 3)
                    acc_ee = round(min(15.0, prev_ee + end_ext), 3)
                    job_id = uuid.uuid4().hex[:12]
                    recut_job_id = job_id
                    with service._recut_jobs_lock:
                        service._recut_jobs[job_id] = {
                            "ok": True,
                            "jobId": job_id,
                            "status": "running",
                            "slug": clean_slug,
                            "setKey": sk_single,
                            "fileName": r_fn,
                            "lanUrl": r_lan,
                            "startedAt": now_iso,
                        }
                        while len(service._recut_jobs) > 64:
                            service._recut_jobs.popitem(last=False)

                    def _run_audit_recut_job(
                        _jid: str = job_id,
                        _slug: str = clean_slug,
                        _sk: str = sk_single,
                        _sid: str = r_sid,
                        _cam: str = r_cam,
                        _lan: str = r_lan,
                        _fn: str = r_fn,
                        _cs: int = c_start_ms,
                        _ce: int = c_end_ms,
                        _ns: int = new_s_ms,
                        _ne: int = new_e_ms,
                        _se: float = start_ext,
                        _ee: float = end_ext,
                        _ase: float = acc_se,
                        _aee: float = acc_ee,
                    ) -> None:
                        try:
                            res, code = service.recut_clip_from_tape(
                                lan_url=_lan,
                                file_name=_fn,
                                session_id=_sid,
                                camera_name=_cam,
                                new_start_ms=_ns,
                                new_end_ms=_ne,
                            )
                            if code == 200 and res.get("ok"):
                                done_iso = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                                new_dur = float(res["newDurSec"])
                                recut_meta = {
                                    "appliedAt": done_iso,
                                    "origStartMs": _cs,
                                    "origEndMs": _ce,
                                    "newStartMs": int(res["newStartMs"]),
                                    "newEndMs": int(res["newEndMs"]),
                                    "newDurSec": new_dur,
                                }
                                with service.lock:
                                    # Update audit report timestamps/duration
                                    aj_p = audits_dir / f"{_slug}_clip_audit.json"
                                    if aj_p.is_file():
                                        try:
                                            adoc_u = json.loads(aj_p.read_text(encoding="utf-8"))
                                            changed = False
                                            for it in (adoc_u.get("sets") or []):
                                                if isinstance(it, dict) and str(it.get("setKey") or "") == _sk:
                                                    it["clipStartMs"] = int(res["newStartMs"])
                                                    it["clipEndMs"] = int(res["newEndMs"])
                                                    it["clipDurSec"] = new_dur
                                                    changed = True
                                                    break
                                            if changed:
                                                tmp_aj = audits_dir / f".{_slug}_clip_audit.tmp"
                                                tmp_aj.write_text(json.dumps(adoc_u, indent=2), encoding="utf-8")
                                                os.replace(tmp_aj, aj_p)
                                        except Exception:
                                            pass
                                    # Update review JSON + ground truth index while keeping shortfall
                                    rv_u = _load_clip_review_doc(_slug)
                                    rv_sets = rv_u.setdefault("sets", {})
                                    ent_u = rv_sets.get(_sk)
                                    if isinstance(ent_u, dict):
                                        ent_u["trimStartSec"] = 0.0
                                        ent_u["trimEndSec"] = new_dur
                                        ent_u["origDurSec"] = new_dur
                                        ent_u["origStartExtendSec"] = _ase
                                        ent_u["origEndExtendSec"] = _aee
                                        ent_u["expandedTape"] = False
                                        ent_u["tapeOffsetSec"] = 0
                                        ent_u["clipStartMs"] = int(res["newStartMs"])
                                        ent_u["clipEndMs"] = int(res["newEndMs"])
                                        ent_u["recutFromTape"] = recut_meta
                                        cur_vs = [str(v) for v in (ent_u.get("verdicts") or [])]
                                        if _se > 0.15:
                                            cur_vs = [v for v in cur_vs if v.lower() != "start_cut_off"]
                                        if _ee > 0.15:
                                            cur_vs = [v for v in cur_vs if v.lower() != "end_cut_off"]
                                        if not cur_vs:
                                            cur_vs = ["clean"]
                                        ent_u["verdicts"] = cur_vs
                                        ent_u["fullClipCutoff"] = {
                                            "start": "start_cut_off" in {v.lower() for v in cur_vs},
                                            "end": "end_cut_off" in {v.lower() for v in cur_vs},
                                        }
                                        rv_u["updatedAt"] = done_iso
                                        rv_p = reviews_dir / f"{_slug}_clip_review.json"
                                        tmp_rv = reviews_dir / f".{_slug}_clip_review.tmp"
                                        tmp_rv.write_text(json.dumps(rv_u, indent=2), encoding="utf-8")
                                        os.replace(tmp_rv, rv_p)

                                        gt_p = audits_dir / "ground_truth_index.json"
                                        gt_u: dict[str, Any] = {}
                                        if gt_p.is_file():
                                            try:
                                                ld_gt = json.loads(gt_p.read_text(encoding="utf-8"))
                                                if isinstance(ld_gt, dict):
                                                    gt_u = ld_gt
                                            except Exception:
                                                gt_u = {}
                                        gt_k = f"{_slug}|{_sk}"
                                        gt_row = gt_u.get(gt_k) if isinstance(gt_u.get(gt_k), dict) else {}
                                        gt_row.update({
                                            "trimStartSec": 0.0,
                                            "trimEndSec": new_dur,
                                            "origDurSec": new_dur,
                                            "origStartExtendSec": _ase,
                                            "origEndExtendSec": _aee,
                                            "verdicts": cur_vs,
                                            "recutFromTape": recut_meta,
                                            "updatedAt": done_iso,
                                        })
                                        gt_u[gt_k] = gt_row
                                        tmp_gt = audits_dir / ".ground_truth_index.tmp"
                                        tmp_gt.write_text(json.dumps(gt_u, indent=2), encoding="utf-8")
                                        os.replace(tmp_gt, gt_p)
                                try:
                                    service._schedule_pose_calibration_rebuild()
                                except Exception:
                                    pass
                                with service._recut_jobs_lock:
                                    service._recut_jobs[_jid] = {
                                        "ok": True,
                                        "jobId": _jid,
                                        "status": "done",
                                        "slug": _slug,
                                        "setKey": _sk,
                                        "lanUrl": res.get("lanUrl"),
                                        "fileName": res.get("fileName"),
                                        "newStartMs": int(res["newStartMs"]),
                                        "newEndMs": int(res["newEndMs"]),
                                        "newDurSec": new_dur,
                                        "recutFromTape": recut_meta,
                                        "finishedAt": done_iso,
                                    }
                            elif res.get("skipped"):
                                with service._recut_jobs_lock:
                                    service._recut_jobs[_jid] = {
                                        "ok": False,
                                        "jobId": _jid,
                                        "status": "skipped",
                                        "slug": _slug,
                                        "setKey": _sk,
                                        "error": str(res.get("error") or "Raw DVR tape unavailable"),
                                    }
                            else:
                                with service._recut_jobs_lock:
                                    service._recut_jobs[_jid] = {
                                        "ok": False,
                                        "jobId": _jid,
                                        "status": "error",
                                        "slug": _slug,
                                        "setKey": _sk,
                                        "error": str(res.get("error") or "Re-cut failed"),
                                    }
                        except Exception as exc:
                            with service._recut_jobs_lock:
                                service._recut_jobs[_jid] = {
                                    "ok": False,
                                    "jobId": _jid,
                                    "status": "error",
                                    "slug": _slug,
                                    "setKey": _sk,
                                    "error": str(exc),
                                }

                    threading.Thread(
                        target=_run_audit_recut_job,
                        name=f"armory-audit-recut-{job_id}",
                        daemon=True,
                    ).start()

        try:
            service._schedule_pose_calibration_rebuild()
        except Exception:
            pass

        payload_out: dict[str, Any] = {
            "ok": True,
            "reviewedCount": rev_count,
            "review": rev_doc,
        }
        if recut_job_id:
            payload_out["recutJobId"] = recut_job_id
        resp = jsonify(payload_out)
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/clips/audits/recut/<job_id>")
    def api_clips_audit_recut_status(job_id: str) -> Response:
        jid = str(job_id or "").strip()
        with service._recut_jobs_lock:
            job = dict(service._recut_jobs[jid]) if jid in service._recut_jobs else None
        if job is None:
            return jsonify({"ok": False, "error": "Recut job not found"}), 404
        resp = jsonify(job)
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/clips/audits/context")
    def api_clips_audit_context() -> Response:
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Expected JSON body"}), 400
        sid = str(body.get("sessionId") or "").strip()
        cam = str(body.get("camera") or "Rack Cam").strip()
        try:
            s_ms = int(body.get("clipStartMs") or 0)
            e_ms = int(body.get("clipEndMs") or 0)
            pad_sec = max(5, min(30, int(body.get("padSec") or 15)))
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "Invalid timestamps or padSec"}), 400
        if not sid or s_ms <= 0 or e_ms <= s_ms:
            return jsonify({"ok": False, "error": "Missing sessionId or clipStartMs/clipEndMs"}), 400

        pad_ms = pad_sec * 1000
        prev = service.cut_preview(sid, max(0, s_ms - pad_ms), e_ms + pad_ms, cam)
        if not prev or not prev.get("lanUrl"):
            return jsonify({"ok": False, "error": f"DVR tape segments unavailable for {cam}"}), 404
        actual_offset = max(0.0, (s_ms - int(prev.get("startMs") or max(0, s_ms - pad_ms))) / 1000.0)
        resp = jsonify({
            "ok": True,
            "url": prev["lanUrl"],
            "offsetSec": round(actual_offset, 2),
            "durationSec": prev.get("durationSec"),
        })
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/clips/audits/review-clip/<path:relpath>")
    def api_clips_audit_review_clip(relpath: str) -> Response:
        clean = relpath.strip("/\\")
        if not clean:
            return Response(status=400)
        return _serve_mp4_from_root(service.root / "audits" / "review_clips", clean)

    @app.get("/api/clips/audits/proof/<filename>")
    def api_clips_audit_proof(filename: str) -> Response:
        safe_name = Path(str(filename or "")).name
        if not safe_name or not safe_name.lower().endswith(".jpg"):
            return Response("Invalid proof image", status=400, mimetype="text/plain")
        p = service.root / "audits" / "clip_proofs" / safe_name
        if not p.is_file():
            return Response("Not found", status=404, mimetype="text/plain")
        resp = send_file(p, mimetype="image/jpeg")
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/voice/auditions")
    def api_voice_auditions() -> Response:
        has_el = bool(service.voice._tts._load_elevenlabs_key())
        aud_dir = service.root / "voice_auditions"
        voices_out: list[dict[str, Any]] = []
        for item in ATLAS_VOICE_CATALOG:
            if item["tier"] == "elevenlabs" and not has_el:
                continue
            wav_p = aud_dir / f"{item['slug']}.wav"
            voices_out.append({
                **item,
                "cached": wav_p.is_file() and wav_p.stat().st_size > 1000,
                "url": f"/api/voice/auditions/{item['slug']}.wav",
            })
        resp = jsonify({
            "ok": True,
            "activeVoice": service.voice.cfg.tts_voice,
            "defaultText": _AUDITION_DEFAULT_TEXT,
            "hasElevenlabsKey": has_el,
            "voices": voices_out,
        })
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/voice/auditions/<slug>.wav")
    def api_voice_audition_wav(slug: str) -> Response:
        meta = _AUDITION_BY_SLUG.get(str(slug or "").strip())
        if meta is None:
            return Response(status=404)
        custom_text = str(request.args.get("text") or "").strip()
        use_default = not custom_text or custom_text == _AUDITION_DEFAULT_TEXT
        aud_dir = service.root / "voice_auditions"
        wav_p = aud_dir / f"{meta['slug']}.wav"
        if use_default and wav_p.is_file() and wav_p.stat().st_size > 1000:
            resp = Response(wav_p.read_bytes(), mimetype="audio/wav")
            resp.headers["Cache-Control"] = "no-cache"
            return resp
        phrase = custom_text if custom_text else _AUDITION_DEFAULT_TEXT
        rendered = service.voice.synthesize_tts_pcm(phrase, voice=meta["id"])
        if rendered is None:
            return jsonify({"ok": False, "error": f"Could not synthesize {meta['name']}"}), 500
        wav_bytes = encode_mono_pcm_to_wav(rendered[0], rendered[1])
        if use_default:
            try:
                aud_dir.mkdir(parents=True, exist_ok=True)
                tmp_p = wav_p.with_suffix(".wav.tmp")
                tmp_p.write_bytes(wav_bytes)
                tmp_p.replace(wav_p)
            except OSError:
                pass
        resp = Response(wav_bytes, mimetype="audio/wav")
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/voice/auditions/play-gym")
    def api_voice_audition_play_gym() -> Response:
        body = request.get_json(silent=True) or {}
        voice_id = str(body.get("voiceId") or "").strip()
        if voice_id not in _AUDITION_BY_ID:
            return jsonify({"ok": False, "error": "Unknown voice"}), 400
        phrase = str(body.get("text") or _AUDITION_DEFAULT_TEXT).strip() or _AUDITION_DEFAULT_TEXT
        rendered = service.voice.synthesize_tts_pcm(phrase, voice=voice_id)
        if rendered is None:
            return jsonify({"ok": False, "error": "Synthesis failed"}), 500
        ok = service.voice._play_pcm_blocking(rendered[0], rendered[1], lead_ms=160, tail_ms=120, target_peak=0.84, kind="tts")
        return jsonify({"ok": bool(ok), "voiceId": voice_id})

    @app.post("/api/voice/inject")
    def api_voice_inject() -> Response:
        body = request.get_json(silent=True) or {}
        transcript = str(body.get("transcript") or "").strip()
        if not transcript:
            return jsonify({"ok": False, "error": "Empty transcript"}), 400
        entry = service.voice.inject_transcript(transcript)
        return jsonify({"ok": True, "entry": entry})

    @app.get("/api/voice/ab")
    def api_voice_ab() -> Response:
        resp = jsonify(service.voice.ab.snapshot_dict())
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/voice/ab/sample")
    def api_voice_ab_sample() -> Response:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Invalid sample"}), 400
        with service.voice.lock:
            raw_recent = list(service.voice.recent_transcripts)
        trial, summary = service.voice.ab.record_sample(body, raw_room_recent=raw_recent)
        return jsonify({"ok": True, "trial": trial, "summary": summary})

    @app.post("/api/voice/ab/resolve")
    def api_voice_ab_resolve() -> Response:
        body = request.get_json(silent=True) or {}
        tid = str(body.get("trialId") or "").strip()
        winner = body.get("winner")
        summary = service.voice.ab.resolve_trial(tid, str(winner) if winner else None)
        if summary is None:
            return jsonify({"ok": False, "error": "Trial not found"}), 404
        return jsonify({"ok": True, "summary": summary})

    @app.post("/api/voice/ab/run")
    def api_voice_ab_run() -> Response:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Invalid run payload"}), 400
        run = service.voice.ab.save_run(body)
        return jsonify({"ok": True, "run": run, "runs": service.voice.ab.snapshot_dict()["runs"]})

    @app.post("/api/voice/ab/reset")
    def api_voice_ab_reset() -> Response:
        body = request.get_json(silent=True) or {}
        clear_runs = bool(body.get("clearRuns", False))
        summary = service.voice.ab.reset(clear_runs=clear_runs)
        return jsonify({"ok": True, "summary": summary})

    @app.get("/api/audio/status")
    def api_audio_status() -> Response:
        fresh = request.args.get("fresh") in ("1", "true", "yes")
        resp = jsonify(service.house_audio.status_dict(live_probe=True, force_probe=fresh))
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/audio/config")
    def api_audio_config() -> Response:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Invalid config payload"}), 400
        with service.lock:
            service.house_audio_cfg = service.house_audio.update_config(body)
            service.save_config()
            cfg_dict = service.house_audio_cfg.to_dict()
        service.house_audio.invalidate_probe_cache()
        return jsonify({"ok": True, "config": cfg_dict, "status": service.house_audio.status_dict(live_probe=True, force_probe=True)})

    @app.post("/api/audio/denon/test-duck")
    def api_audio_denon_test_duck() -> Response:
        body = request.get_json(silent=True) or {}
        hold_sec = float(_parse_num(body.get("holdSec"), 1.2, 0.3, 5.0))
        drop_raw = body.get("dropDb")
        drop_db = _parse_num(drop_raw, None, 1.0, 30.0) if drop_raw is not None else None
        stage = "listen" if str(body.get("stage") or "").strip().lower() == "listen" else "output"
        force_flag = bool(body.get("force", True))
        with service.house_audio.denon.duck_context(drop_db=drop_db, force=force_flag, stage=stage) as duck_info:
            if duck_info.get("ducked"):
                service.house_audio.denon._sleep(hold_sec)
        service.house_audio.invalidate_probe_cache()
        return jsonify({
            "ok": bool(duck_info.get("ducked")),
            "stage": stage,
            "duck": duck_info,
            "denon": service.house_audio.denon.get_status(),
        })

    @app.get("/denon")
    @app.get("/denon/")
    def denon_remote_page() -> Response:
        resp = Response(DENON_REMOTE_HTML, mimetype="text/html; charset=utf-8")
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/remote")
    @app.get("/remote/")
    def workout_remote_page() -> Response:
        resp = Response(WORKOUT_REMOTE_HTML, mimetype="text/html; charset=utf-8")
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/remote/state")
    def api_remote_state() -> Response:
        raw_json = service.wallboard.current_state_json()
        try:
            payload = json.loads(raw_json)
            if not isinstance(payload, dict):
                payload = {}
        except Exception:
            payload = {}
        with service.voice.lock:
            sse_clients = int(service.voice.sse_clients)
            ctx_active = bool(service.voice.context_active)
            wb_active = bool(service.voice.wallboard_active)
            vx_listening = bool(service.voice.listening)
            wake_word = str(service.voice._effective_wake_word_locked())
        with service.wallboard.cond:
            last_push_ms = int(service.wallboard.last_push_ms)
        payload["remoteMeta"] = {
            "phoneConnected": sse_clients > 0,
            "sseClients": sse_clients,
            "contextActive": ctx_active,
            "wallboardActive": wb_active,
            "lastPushMs": last_push_ms,
            "voiceListening": vx_listening,
            "wakeWord": wake_word,
        }
        resp = jsonify(payload)
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/remote/cmd")
    def api_remote_cmd() -> Response:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Invalid JSON payload"}), 400
        action = str(body.get("action") or "").strip()
        if not action:
            return jsonify({"ok": False, "error": "Missing command action"}), 400
        payload = body.get("payload") if isinstance(body.get("payload"), dict) else {}
        res = service.voice.enqueue_remote_cmd(action, payload, timeout_sec=3.0)
        if not res.get("connected"):
            return jsonify(res), 503
        if res.get("timeout"):
            return jsonify(res), 504
        if res.get("needsConfirm"):
            return jsonify(res), 200
        return jsonify(res), (200 if res.get("ok") else 400)

    @app.post("/api/remote/ack")
    def api_remote_ack() -> Response:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Invalid JSON payload"}), 400
        cmd_id = str(body.get("cmdId") or "").strip()
        if not cmd_id:
            return jsonify({"ok": False, "error": "Missing cmdId"}), 400
        res = {k: v for k, v in body.items() if k != "cmdId"}
        matched = service.voice.resolve_remote_ack(cmd_id, res)
        return jsonify({"ok": True, "matched": matched})

    @app.post("/api/remote/launch")
    def api_remote_launch() -> Response:
        body = request.get_json(silent=True) or {}
        switch_tv = bool(body.get("switchTv", True)) if isinstance(body, dict) else True
        res = service.launch_workout_remote(switch_tv=switch_tv)
        return jsonify(res), (200 if res.get("ok") else 500)

    @app.get("/calendar")
    @app.get("/calendar/")
    def armory_calendar_page() -> Response:
        resp = Response(ARMORY_CALENDAR_HTML, mimetype="text/html; charset=utf-8")
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/spin")
    @app.get("/spin/")
    def spin_esp32_page() -> Response:
        resp = Response(SPIN_PAGE_HTML, mimetype="text/html; charset=utf-8")
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/cardio/status")
    def api_cardio_status() -> Response:
        resp = jsonify(service.cardio_nodes.status_dict())
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/cardio/refresh")
    def api_cardio_refresh() -> Response:
        resp = jsonify(service.cardio_nodes.refresh_now())
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/spin/probe")
    def api_spin_probe() -> Response:
        res = service.cardio_nodes.probe_spin_telemetry()
        return jsonify(res), (200 if res.get("ok") else 503)

    @app.post("/api/spin/cmd")
    def api_spin_cmd() -> Response:
        body = request.get_json(silent=True) or {}
        cmd = str(body.get("cmd") or "").strip() if isinstance(body, dict) else ""
        res = service.cardio_nodes.send_spin_command(cmd)
        status_code = 200 if res.get("ok") else (400 if "Unsupported" in str(res.get("error", "")) or "must be" in str(res.get("error", "")) else 503)
        return jsonify(res), status_code

    @app.get("/api/calendar/state")
    def api_calendar_state() -> Response:
        raw_json = service.wallboard.current_state_json()
        with service.voice.lock:
            sse_clients = int(service.voice.sse_clients)
            ctx_active = bool(service.voice.context_active)
            wb_active = bool(service.voice.wallboard_active)
        remote_meta = {
            "phoneConnected": sse_clients > 0,
            "sseClients": sse_clients,
            "contextActive": ctx_active,
            "wallboardActive": wb_active,
        }
        dvr_days: list[str] = []
        try:
            tapes = service.list_tapes("workout")
            dvr_days = [str(d.get("date")) for d in (tapes.get("days") or []) if d.get("date")]
        except Exception:
            dvr_days = []
        payload = service.calendar_store.get_state(
            live_wallboard=raw_json,
            remote_meta=remote_meta,
            dvr_days=dvr_days,
        )
        resp = jsonify(payload)
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/audio/denon/live")
    def api_audio_denon_live() -> Response:
        st = service._enrich_denon_monitor_out(service.house_audio.denon.get_live_remote_state())
        resp = jsonify(st)
        resp.headers["Cache-Control"] = "no-store"
        return resp, (200 if st.get("ok") else 502)

    @app.post("/api/audio/denon/preset")
    def api_audio_denon_preset() -> Response:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Invalid payload"}), 400
        preset_raw = str(body.get("preset") or "").strip()
        blast_guard = bool(body.get("blastGuard", True))
        res = service.house_audio.denon.apply_audio_preset(preset_raw, blast_guard=blast_guard)
        if res.get("ok"):
            service.house_audio.invalidate_probe_cache()
            st = res.get("state")
            if isinstance(st, dict):
                service._enrich_denon_monitor_out(st)
            return jsonify(res), 200
        err = str(res.get("error") or "")
        code = 400 if "Unknown" in err else 502
        return jsonify(res), code

    @app.get("/api/room/state")
    def api_room_state() -> Response:
        force = (request.args.get("force") or "").strip().lower() in ("1", "true", "yes")
        st = service.get_room_state(force=force)
        resp = jsonify(st)
        resp.headers["Cache-Control"] = "no-store"
        return resp, 200

    @app.post("/api/room/action")
    def api_room_action() -> Response:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Invalid payload"}), 400
        res, code = service.execute_room_action(body)
        resp = jsonify(res)
        resp.headers["Cache-Control"] = "no-store"
        return resp, code

    def _music_json(res: dict[str, Any], code: int | None = None) -> tuple[Response, int]:
        resp = jsonify(res)
        resp.headers["Cache-Control"] = "no-store"
        if code is not None:
            return resp, code
        if res.get("ok"):
            return resp, 200
        err = str(res.get("error") or "").lower()
        if "not found" in err:
            return resp, 404
        if "required" in err or "empty" in err or "invalid" in err or "unknown" in err or "no tracks" in err or "no song" in err or "enter a" in err:
            return resp, 400
        return resp, 502

    @app.get("/api/music/state")
    def api_music_state() -> tuple[Response, int]:
        return _music_json(service.yt_music.get_state(), 200)

    @app.post("/api/music/control")
    def api_music_control() -> tuple[Response, int]:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return _music_json({"ok": False, "error": "Invalid payload"}, 400)
        return _music_json(service.yt_music.control(str(body.get("action") or ""), body))

    @app.post("/api/music/search")
    def api_music_search() -> tuple[Response, int]:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return _music_json({"ok": False, "error": "Invalid payload"}, 400)
        try:
            limit = max(1, min(25, int(body.get("limit") or 12)))
        except (TypeError, ValueError):
            limit = 12
        return _music_json(service.yt_music.search(str(body.get("query") or ""), limit=limit))

    @app.post("/api/music/play")
    def api_music_play() -> tuple[Response, int]:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return _music_json({"ok": False, "error": "Invalid payload"}, 400)
        return _music_json(service.yt_music.play_video(str(body.get("videoId") or ""), str(body.get("mode") or "now")))

    @app.get("/api/music/playlists")
    def api_music_playlists_get() -> tuple[Response, int]:
        return _music_json({"ok": True, "playlists": service.yt_music.list_playlists()}, 200)

    @app.post("/api/music/playlists")
    def api_music_playlists_create() -> tuple[Response, int]:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return _music_json({"ok": False, "error": "Invalid payload"}, 400)
        tracks = body.get("tracks") if isinstance(body.get("tracks"), list) else None
        return _music_json(service.yt_music.create_playlist(str(body.get("name") or ""), prompt=str(body.get("prompt") or ""), tracks=tracks))

    @app.patch("/api/music/playlists/<pid>")
    def api_music_playlists_rename(pid: str) -> tuple[Response, int]:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return _music_json({"ok": False, "error": "Invalid payload"}, 400)
        return _music_json(service.yt_music.rename_playlist(pid, str(body.get("name") or "")))

    @app.delete("/api/music/playlists/<pid>")
    def api_music_playlists_delete(pid: str) -> tuple[Response, int]:
        return _music_json(service.yt_music.delete_playlist(pid))

    @app.post("/api/music/playlists/<pid>/play")
    def api_music_playlists_play(pid: str) -> tuple[Response, int]:
        body = request.get_json(silent=True) or {}
        shuf = bool(body.get("shuffle", False)) if isinstance(body, dict) else False
        return _music_json(service.yt_music.play_playlist(pid, shuffle=shuf))

    @app.post("/api/music/playlists/<pid>/tracks")
    def api_music_playlists_add_track(pid: str) -> tuple[Response, int]:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return _music_json({"ok": False, "error": "Invalid payload"}, 400)
        current = bool(body.get("current", False))
        trk = body.get("track") if isinstance(body.get("track"), dict) else body
        return _music_json(service.yt_music.add_track(pid, trk, current=current))

    @app.delete("/api/music/playlists/<pid>/tracks/<vid>")
    def api_music_playlists_remove_track(pid: str, vid: str) -> tuple[Response, int]:
        return _music_json(service.yt_music.remove_track(pid, vid))

    @app.post("/api/music/ai-playlist")
    def api_music_ai_playlist() -> tuple[Response, int]:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return _music_json({"ok": False, "error": "Invalid payload"}, 400)
        try:
            cnt = max(5, min(25, int(body.get("count") or 15)))
        except (TypeError, ValueError):
            cnt = 15
        auto_play = bool(body.get("autoPlay", True))
        return _music_json(service.yt_music.generate_ai_playlist(str(body.get("prompt") or ""), count=cnt, auto_play=auto_play))

    @app.post("/api/music/launch")
    def api_music_launch() -> tuple[Response, int]:
        return _music_json(service.yt_music.launch_app())

    @app.post("/api/audio/denon/cmd")
    def api_audio_denon_cmd() -> Response:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Invalid payload"}), 400
        cmds = body.get("commands")
        if not isinstance(cmds, list):
            single = body.get("command")
            cmds = [single] if isinstance(single, str) and single.strip() else []
        res = service.house_audio.denon.send_remote_commands(cmds)
        if res.get("ok"):
            service.house_audio.invalidate_probe_cache()
            st = res.get("state")
            if isinstance(st, dict) and st.get("ok") and not st.get("monitorOut"):
                mon = str(getattr(service.displays, "last_denon_monitor_out", "") or "").strip().upper()
                st["monitorOut"] = mon or "1"
            return jsonify(res), 200
        err = str(res.get("error") or "")
        code = 400 if ("Unsupported" in err or "No commands" in err) else 502
        return jsonify(res), code

    @app.get("/api/audio/night-mode")
    @app.get("/api/house-audio/night-mode")
    def api_audio_night_mode_get() -> Response:
        st = service.house_audio.denon.get_night_mode_state()
        resp = jsonify({"ok": True, **st})
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/audio/night-mode")
    @app.post("/api/house-audio/night-mode")
    def api_audio_night_mode_post() -> Response:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Invalid payload"}), 400
        cur_enabled = bool(service.house_audio.denon.get_night_mode_state().get("enabled"))
        want = (not cur_enabled) if body.get("enabled") is None else bool(body.get("enabled"))
        overrides = body.get("overrides") if isinstance(body.get("overrides"), dict) else None
        res = service.house_audio.denon.set_night_mode(want, overrides=overrides)
        service.house_audio.invalidate_probe_cache()
        return jsonify(res), (200 if res.get("ok") else 502)

    @app.post("/api/audio/cube/probe")
    def api_audio_cube_probe() -> Response:
        body = request.get_json(silent=True) or {}
        cfg = service.house_audio.get_config()
        host = str(body.get("host") or cfg.cube_host or "").strip()
        adb_port = int(_parse_num(body.get("adbPort"), cfg.cube_adb_port, 1, 65535, as_int=True))
        res = service.house_audio.cube.adb_probe_and_audit(service.adb, host, adb_port, cfg.cube_port)
        return jsonify(res)

    @app.post("/api/audio/cube/revive")
    def api_audio_cube_revive() -> Response:
        body = request.get_json(silent=True) or {}
        cfg = service.house_audio.get_config()
        host = str(body.get("host") or cfg.cube_host or "").strip()
        adb_port = int(_parse_num(body.get("adbPort"), cfg.cube_adb_port, 1, 65535, as_int=True))
        res = service.house_audio.cube.adb_ensure_service(service.adb, host, adb_port, cfg.cube_port)
        service.house_audio.invalidate_probe_cache()
        return jsonify(res)

    @app.post("/api/audio/test-play")
    def api_audio_test_play() -> Response:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Invalid payload"}), 400
        res = service.play_house_audio_test(body)
        return jsonify(res), (200 if res.get("ok") else 400)

    @app.post("/api/audio/stop")
    def api_audio_stop() -> Response:
        cfg = service.house_audio.get_config()
        res = service.house_audio.cube.stop(cfg.cube_host, cfg.cube_port) if cfg.cube_host else {"ok": True, "stopped": False}
        service.voice.stop_s330_playback()
        return jsonify(res)

    @app.get("/api/audio/sfx/<path:filename>")
    def api_audio_sfx_file(filename: str) -> Response:
        valid = validate_sfx_filename(filename)
        if not valid or service.house_audio.sfx_dir is None:
            return Response(status=400)
        base = service.house_audio.sfx_dir.resolve()
        target = (base / valid).resolve()
        if target.parent != base:
            return Response(status=400)
        if not target.is_file():
            return Response(status=404)
        mime = {
            ".wav": "audio/wav",
            ".mp3": "audio/mpeg",
            ".ogg": "audio/ogg",
            ".m4a": "audio/mp4",
        }.get(target.suffix.lower(), "application/octet-stream")
        resp = Response(target.read_bytes(), mimetype=mime)
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/audio/matrix")
    def api_audio_get_matrix() -> Response:
        resp = jsonify({"ok": True, "matrix": service.house_audio.matrix.snapshot_dict()})
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/audio/matrix")
    def api_audio_post_matrix() -> Response:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Invalid matrix payload"}), 400
        if body.get("reset"):
            return jsonify({"ok": True, "matrix": service.house_audio.matrix.reset()})
        try:
            snap = service.house_audio.matrix.record(
                str(body.get("app") or ""),
                str(body.get("mode") or ""),
                status=str(body.get("status") or "untested"),
                behavior=str(body.get("behavior") or ""),
                notes=str(body.get("notes") or ""),
            )
            return jsonify({"ok": True, "matrix": snap})
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.get("/api/displays/status")
    def api_displays_status() -> Response:
        probe_raw = (request.args.get("probe") or "").strip().lower()
        if probe_raw == "cube":
            service.displays.probe_cube()
        elif probe_raw in ("primary", "tv"):
            service.displays.probe_primary()
        elif probe_raw in ("1", "true", "yes"):
            service.displays.probe_primary()
            service.displays.probe_cube()
        resp = jsonify(service.displays.status_dict(live_probe=(probe_raw in ("1", "true", "yes"))))
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/displays/config")
    def api_displays_config() -> Response:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Invalid display config"}), 400
        with service.lock:
            service.displays_cfg = service.displays.update_config(body)
            service.save_config()
            cfg_dict = service.displays_cfg.to_dict()
        return jsonify({"ok": True, "config": cfg_dict, "status": service.displays.status_dict(live_probe=False)})

    @app.post("/api/displays/action")
    def api_displays_action() -> Response:
        body = request.get_json(silent=True) or {}
        action = str(body.get("action") or "").strip()
        targets = body.get("targets")
        target = str(body.get("target") or "").strip()
        if isinstance(targets, list) and targets:
            if not action:
                return jsonify({"ok": False, "error": "Provide action"}), 400
            res = service.displays.execute_many([str(t) for t in targets], action)
            service.house_audio.invalidate_probe_cache()
            return jsonify(res), (200 if res.get("ok") else 400)
        if not target or not action:
            return jsonify({"ok": False, "error": "Provide target and action"}), 400
        if target == "close_gym" or (target == "gym" and action == "off"):
            service.shows.disarm_show(restore_wallboard=False)
        res = service.displays.execute(target, action)
        if target in ("avr", "cube", "gym", "open_gym", "close_gym", "spin", "music"):
            service.house_audio.invalidate_probe_cache()
        return jsonify(res), (200 if res.get("ok") else 400)

    @app.post("/api/displays/discover-roku")
    def api_displays_discover_roku() -> Response:
        devices = service.displays.discover_roku_tvs()
        return jsonify({"ok": True, "devices": devices})

    @app.get("/stage")
    @app.get("/stage/")
    def stage_page() -> Response:
        resp = Response(_load_web_html("stage.html"), mimetype="text/html; charset=utf-8")
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/shows")
    def api_shows_list() -> Response:
        resp = jsonify({"ok": True, **service.shows.status_dict()})
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/shows/time")
    def api_shows_time() -> Response:
        resp = jsonify({"nowMs": int(time.time() * 1000)})
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/shows/stage/ack")
    def api_shows_stage_ack() -> Response:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Invalid ACK payload"}), 400
        try:
            res = service.shows.record_stage_ack(
                role=str(body.get("role") or ""),
                run_id=int(body.get("runId") or 0),
                state=str(body.get("state") or ""),
            )
            return jsonify(res), (200 if res.get("ok") else 400)
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.get("/api/shows/voices")
    def api_shows_voices() -> Response:
        resp = jsonify(service.shows.list_voices())
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.route("/api/shows/tts-providers", methods=["GET", "POST"])
    def api_shows_tts_providers() -> Response:
        if request.method == "POST":
            body = request.get_json(silent=True) or {}
            try:
                status = service.shows.update_tts_secrets(body)
                service.trigger_optiplex_config_backup_async()
                return jsonify({"ok": True, **status, **service.shows.list_voices()})
            except Exception as exc:
                return jsonify({"ok": False, "error": str(exc)}), 400
        resp = jsonify({"ok": True, **service.shows.tts_secrets_status(), **service.shows.list_voices()})
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/shows/audition-voice")
    def api_shows_audition_voice() -> Response:
        body = request.get_json(silent=True)
        if body is None:
            body = {}
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Invalid payload"}), 400
        try:
            rev_raw = body.get("voiceReverbWet")
            boost_raw = body.get("voiceBoostDb")
            wav_bytes, dur_sec = service.shows.audition_voice(
                text=str(body.get("text") or ""),
                voice=str(body.get("voice") or ""),
                voice_style=str(body.get("voiceStyle") or ""),
                reverb_wet=float(rev_raw) if rev_raw not in (None, "") else 0.06,
                boost_db=float(boost_raw) if boost_raw not in (None, "") else 2.0,
                with_fx=bool(body.get("withFx", False)),
                slot=str(body.get("slot") or "intro"),
            )
        except (ValueError, RuntimeError) as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)}), 500
        resp = Response(wav_bytes, mimetype="audio/wav")
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["X-Armory-Duration-Sec"] = f"{dur_sec:.2f}"
        return resp

    @app.post("/api/shows/<show_id>/upload-voice")
    def api_show_upload_voice(show_id: str) -> Response:
        spec = service.shows.get_show(show_id)
        if spec is None:
            return jsonify({"ok": False, "error": f"Unknown show: {show_id}"}), 404
        slot = str(request.args.get("slot") or (request.form.get("slot") if request.form else "") or "intro").strip().lower()
        if "file" in request.files:
            up = request.files["file"]
            raw_name = str(up.filename or "voice.wav")
            file_bytes = up.read()
        else:
            raw_name = str(request.args.get("filename") or request.headers.get("X-Filename") or "voice.wav")
            file_bytes = request.get_data() or b""
        try:
            res = service.shows.save_uploaded_voice_clip(spec.id, slot, raw_name, file_bytes)
            return jsonify(res)
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)}), 500

    @app.get("/api/shows/events")
    def api_shows_events() -> Response:
        role = str(request.args.get("role") or "dashboard").strip().lower() or "dashboard"
        q = service.shows.subscribe_events(role=role)

        def generate():
            try:
                init_ev = json.dumps({"type": "hello", "stageClientVer": STAGE_CLIENT_VER, **service.shows.list_voices()})
                yield f"data: {init_ev}\n\n"
                cur_stage = service.shows.current_stage_state()
                if cur_stage.get("type") in ("stage_arm", "stage_prepare", "stage_play") and cur_stage.get("videoUrl"):
                    yield f"data: {json.dumps(cur_stage)}\n\n"
                elif cur_stage.get("type") == "stage_stop":
                    yield f"data: {json.dumps(cur_stage)}\n\n"
                while True:
                    try:
                        ev = q.get(timeout=15.0)
                        yield f"data: {json.dumps(ev)}\n\n"
                    except queue.Empty:
                        yield ": keepalive\n\n"
            finally:
                service.shows.unsubscribe_events(q, role=role)

        resp = Response(generate(), mimetype="text/event-stream")
        resp.headers["Cache-Control"] = "no-cache"
        resp.headers["X-Accel-Buffering"] = "no"
        return resp

    @app.get("/api/shows/<show_id>/preview.wav")
    def api_show_preview_wav(show_id: str) -> Response:
        spec = service.shows.get_show(show_id)
        if spec is None:
            return jsonify({"ok": False, "error": f"Unknown show: {show_id}"}), 404
        p_wav = service.shows.preview_wav_path(spec.id)
        if not p_wav.is_file() or p_wav.stat().st_size < 100:
            res = service.shows.build_show_preview(spec.id, force=True)
            if not res.get("ok") or not p_wav.is_file():
                return jsonify({"ok": False, "error": res.get("error") or "Preview build failed"}), 500
        resp = Response(p_wav.read_bytes(), mimetype="audio/wav")
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/shows/<show_id>/overlay.wav")
    def api_show_overlay_wav(show_id: str) -> Response:
        spec = service.shows.get_show(show_id)
        if spec is None or not spec.overlay_text:
            return jsonify({"ok": False, "error": f"No overlay audio for show: {show_id}"}), 404
        o_wav = service.shows.overlay_wav_path(spec.id)
        if not o_wav.is_file() or o_wav.stat().st_size < 100:
            res = service.shows.build_show_overlay(spec.id, force=True)
            if not res.get("ok") or not o_wav.is_file():
                return jsonify({"ok": False, "error": res.get("error") or "Overlay build failed"}), 500
        resp = Response(o_wav.read_bytes(), mimetype="audio/wav")
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/shows/<show_id>/show.mp4")
    def api_show_mp4(show_id: str) -> Response:
        spec = service.shows.get_show(show_id)
        if spec is None:
            return jsonify({"ok": False, "error": f"Unknown show: {show_id}"}), 404
        mp4 = service.shows.show_mp4_path(spec.id)
        if not mp4.is_file() or mp4.stat().st_size < 1000:
            res = service.shows.build_show_multimedia(spec.id, force=True)
            if not res.get("ok") or not mp4.is_file():
                return jsonify({"ok": False, "error": res.get("error") or "Show MP4 build failed"}), 500
        resp = _serve_mp4_from_root(service.shows.rendered_dir, f"{spec.id}_show.mp4")
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/shows/<show_id>/companion.mp4")
    def api_show_companion_mp4(show_id: str) -> Response:
        spec = service.shows.get_show(show_id)
        if spec is None:
            return jsonify({"ok": False, "error": f"Unknown show: {show_id}"}), 404
        c_mp4 = service.shows.companion_mp4_path(spec.id)
        if c_mp4.is_file() and c_mp4.stat().st_size > 1000:
            resp = _serve_mp4_from_root(service.shows.rendered_dir, c_mp4.name)
            resp.headers["Cache-Control"] = "no-store"
            return resp
        if spec.companion_video_file:
            s_mp4 = service.shows.sources_dir / spec.companion_video_file
            if s_mp4.is_file() and s_mp4.stat().st_size > 1000:
                resp = _serve_mp4_from_root(service.shows.sources_dir, s_mp4.name)
                resp.headers["Cache-Control"] = "no-store"
                return resp
        return jsonify({"ok": False, "error": "No companion video for show"}), 404

    @app.post("/api/shows/<show_id>/arm")
    def api_show_arm(show_id: str) -> Response:
        body = request.get_json(silent=True) or {}
        excl = bool(body["excludeMainTv"]) if isinstance(body, dict) and "excludeMainTv" in body else None
        res = service.shows.arm_show(show_id, exclude_main_tv=excl)
        return jsonify(res), (200 if res.get("ok") else 400)

    @app.post("/api/shows/disarm")
    def api_shows_disarm() -> Response:
        res = service.shows.disarm_show(restore_wallboard=True)
        return jsonify(res)

    @app.get("/api/shows/<show_id>/inbox")
    def api_show_inbox(show_id: str) -> Response:
        res = service.shows.scan_show_inbox(show_id)
        return jsonify(res), (200 if res.get("ok") else 404)

    @app.get("/api/shows/<show_id>/inbox/takes/<path:filename>")
    def api_show_inbox_take_wav(show_id: str, filename: str) -> Response:
        spec = service.shows.get_show(show_id)
        if spec is None:
            return jsonify({"ok": False, "error": f"Unknown show: {show_id}"}), 404
        raw = str(filename or "").strip()
        if not raw or "/" in raw or "\\" in raw or ".." in raw or not raw.lower().endswith(".wav"):
            return jsonify({"ok": False, "error": "Invalid take filename"}), 400
        p = service.shows.inbox_dir_for(spec.id) / "takes" / raw
        if not p.is_file():
            return jsonify({"ok": False, "error": "Take not found"}), 404
        resp = Response(p.read_bytes(), mimetype="audio/wav")
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/shows/<show_id>/inbox/drops/<path:filename>")
    def api_show_inbox_drop_audio(show_id: str, filename: str) -> Response:
        spec = service.shows.get_show(show_id)
        if spec is None:
            return jsonify({"ok": False, "error": f"Unknown show: {show_id}"}), 404
        raw = str(filename or "").strip()
        mime_map = {".wav": "audio/wav", ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".ogg": "audio/ogg"}
        ext = Path(raw).suffix.lower()
        if not raw or "/" in raw or "\\" in raw or ".." in raw or ext not in mime_map:
            return jsonify({"ok": False, "error": "Invalid drop audio filename"}), 400
        p = service.shows.inbox_dir_for(spec.id) / "drops" / raw
        if not p.is_file():
            return jsonify({"ok": False, "error": "Drop audio not found"}), 404
        resp = Response(p.read_bytes(), mimetype=mime_map.get(ext, "application/octet-stream"))
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/shows/<show_id>/inbox/generate")
    def api_show_inbox_gen_clips_status(show_id: str) -> Response:
        res = service.shows.get_inbox_clips_job(show_id)
        return jsonify(res), (200 if res.get("ok") else 404)

    @app.post("/api/shows/<show_id>/inbox/generate")
    def api_show_inbox_gen_clips(show_id: str) -> Response:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            body = {}
        only_raw = body.get("only")
        only_roles: set[str] | None = None
        if only_raw is not None:
            if isinstance(only_raw, list):
                only_roles = {str(x).strip().lower() for x in only_raw if str(x).strip()}
            elif isinstance(only_raw, str):
                only_roles = {x.strip().lower() for x in only_raw.split(",") if x.strip()}
            else:
                return jsonify({"ok": False, "error": "Invalid 'only' field (expected list or comma-separated string)"}), 400
            if not only_roles:
                only_roles = set()
        custom_prompts = body.get("prompts") if isinstance(body.get("prompts"), dict) else None
        res = service.shows.start_inbox_clips_job(
            show_id,
            preset=str(body.get("preset") or ""),
            resolution=str(body.get("resolution") or "1080p"),
            engine=str(body.get("engine") or "auto"),
            only_roles=only_roles,
            custom_prompts=custom_prompts,
            overwrite=bool(body.get("overwrite", True)),
            auto_bake=bool(body.get("autoBake", False)),
            sync=bool(body.get("sync", False)),
        )
        code = 200 if (res.get("ok") or res.get("running")) else 400
        return jsonify(res), code

    @app.post("/api/shows/<show_id>/inbox/takes")
    def api_show_inbox_gen_takes(show_id: str) -> Response:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Invalid payload"}), 400
        res = service.shows.generate_voice_takes(
            show_id,
            text=str(body.get("text") or ""),
            voice_style=str(body.get("voiceStyle") or ""),
            engine=str(body.get("engine") or "gemini"),
            voice_id=str(body.get("voice") or ""),
        )
        return jsonify(res), (200 if res.get("ok") else 400)

    @app.post("/api/shows/<show_id>/inbox/lock-take")
    def api_show_inbox_lock_take(show_id: str) -> Response:
        body = request.get_json(silent=True) or {}
        fname = str(body.get("filename") or "") if isinstance(body, dict) else ""
        res = service.shows.lock_voice_take(show_id, fname)
        if res.get("ok"):
            service.trigger_optiplex_config_backup_async()
        return jsonify(res), (200 if res.get("ok") else 400)

    @app.post("/api/shows/<show_id>/inbox/bake")
    def api_show_inbox_bake(show_id: str) -> Response:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            body = {}
        drop_raw = body.get("dropSec")
        tot_raw = body.get("totalSec")
        res = service.shows.bake_show_from_inbox(
            show_id,
            preset=str(body.get("preset") or "sphere_gold"),
            drop_sec=float(drop_raw) if drop_raw not in (None, "") else None,
            total_sec=float(tot_raw) if tot_raw not in (None, "") else None,
            overlay_title=bool(body.get("overlayTitle", True)),
            include_music=bool(body.get("includeMusic", True)),
            force=bool(body.get("force", True)),
        )
        if res.get("ok"):
            service.trigger_optiplex_config_backup_async()
        return jsonify(res), (200 if res.get("ok") else 400)

    @app.post("/api/shows")
    def api_show_create() -> Response:
        body = request.get_json(silent=True) or {}
        res = service.shows.create_show(body)
        if res.get("ok"):
            service.trigger_optiplex_config_backup_async()
        return jsonify(res), (201 if res.get("ok") else 400)

    @app.post("/api/shows/<show_id>/clone")
    def api_show_clone(show_id: str) -> Response:
        body = request.get_json(silent=True) or {}
        res = service.shows.clone_show(
            show_id,
            new_id=str(body.get("id") or "") if isinstance(body, dict) else "",
            new_name=str(body.get("name") or "") if isinstance(body, dict) else "",
        )
        if res.get("ok"):
            service.trigger_optiplex_config_backup_async()
        return jsonify(res), (201 if res.get("ok") else 400)

    @app.delete("/api/shows/<show_id>")
    def api_show_delete(show_id: str) -> Response:
        res = service.shows.delete_show(show_id)
        if res.get("ok"):
            service.trigger_optiplex_config_backup_async()
        code = 200 if res.get("ok") else (404 if "Unknown show" in str(res.get("error") or "") else 400)
        return jsonify(res), code

    @app.get("/api/shows/<show_id>/waveform")
    def api_show_waveform(show_id: str) -> Response:
        force = str(request.args.get("force") or "").lower() in ("1", "true", "yes")
        res = _show_architect.get_or_build_show_waveform(service.shows, show_id, force=force)
        return jsonify(res), (200 if res.get("ok") else 404)

    @app.get("/api/shows/companions")
    def api_show_companions_list() -> Response:
        return jsonify({"ok": True, "companions": service.shows.list_companion_library()})

    @app.get("/api/shows/companions/<path:filename>")
    def api_show_companion_file(filename: str) -> Response:
        raw = str(filename or "").strip()
        if not raw or ".." in raw or "/" in raw or "\\" in raw:
            return jsonify({"ok": False, "error": "Invalid companion filename"}), 400
        p = service.shows.companions_dir / raw
        if not p.is_file():
            return jsonify({"ok": False, "error": "Companion clip not found"}), 404
        resp = _serve_mp4_from_root(service.shows.companions_dir, raw)
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/shows/<show_id>/companion/apply")
    def api_show_companion_apply(show_id: str) -> Response:
        body = request.get_json(silent=True) or {}
        fname = str(body.get("filename") or "") if isinstance(body, dict) else ""
        res = service.shows.apply_companion_from_library(show_id, fname)
        if res.get("ok"):
            service.trigger_optiplex_config_backup_async()
        return jsonify(res), (200 if res.get("ok") else 400)

    @app.get("/api/shows/<show_id>/companion_audio.mp4")
    def api_show_companion_audio_mp4(show_id: str) -> Response:
        spec = service.shows.get_show(show_id)
        if spec is None:
            return jsonify({"ok": False, "error": f"Unknown show: {show_id}"}), 404
        ca = service.shows.ensure_companion_audio_mp4(spec.id)
        if ca is None or not ca.is_file():
            return jsonify({"ok": False, "error": "Could not build companion audio MP4"}), 404
        resp = _serve_mp4_from_root(service.shows.rendered_dir, ca.name)
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/shows/<show_id>/inbox/upload")
    def api_show_inbox_upload(show_id: str) -> Response:
        f = request.files.get("file")
        if f is None or not f.filename:
            return jsonify({"ok": False, "error": "No file uploaded"}), 400
        role = str(request.form.get("role") or "auto")
        data = f.read()
        try:
            res = service.shows.save_inbox_upload(show_id, f.filename, data, role=role)
        except Exception as exc:
            service.log.exception("Show inbox upload failed for %s", show_id)
            return jsonify({"ok": False, "error": f"Upload could not be saved: {exc}"}), 500
        return jsonify(res), (200 if res.get("ok") else 400)

    @app.get("/api/shows/<show_id>/inbox/file/<path:filename>")
    def api_show_inbox_file(show_id: str, filename: str) -> Response:
        p = service.shows.inbox_file_path(show_id, filename)
        if p is None:
            return jsonify({"ok": False, "error": "Inbox file not found"}), 404
        mime = {
            ".mp4": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm", ".mkv": "video/x-matroska",
            ".wav": "audio/wav", ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".ogg": "audio/ogg",
        }.get(p.suffix.lower(), "application/octet-stream")
        return _serve_mp4_from_root(p.parent, p.name, mimetype=mime)

    @app.post("/api/shows/<show_id>/inbox/remove")
    def api_show_inbox_remove(show_id: str) -> Response:
        body = request.get_json(silent=True) or {}
        fname = str(body.get("filename") or "") if isinstance(body, dict) else ""
        res = service.shows.remove_inbox_file(show_id, fname)
        return jsonify(res), (200 if res.get("ok") else 400)

    @app.post("/api/shows/ai-architect")
    def api_show_ai_architect() -> Response:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Invalid JSON body"}), 400
        res = _show_architect.ai_architect_show(
            guest_name=str(body.get("guestName") or ""),
            vibe=str(body.get("vibe") or ""),
            song_hint=str(body.get("songHint") or ""),
            director_brief=str(body.get("directorBrief") or ""),
            profile=str(body.get("profile") or ""),
                fast=(bool(body.get("fast")) if body.get("fast") is not None else None),
            duration_sec=float(body.get("durationSec") or 37.0),
            drop_sec=float(body.get("dropSec") or 13.67),
        )
        if not res.get("ok"):
            return jsonify(res), 400
        out = dict(res)
        if body.get("createNow", True):
            plan = dict(res["plan"])
            # Ensure unique id if guest show already exists
            base_id = str(plan.get("id") or "custom_show")
            cand = base_id
            n = 2
            while service.shows.get_show(cand) is not None:
                cand = f"{base_id}_{n}"
                n += 1
            plan["id"] = cand
            cr = service.shows.create_show(plan)
            if cr.get("ok"):
                out["show"] = cr["show"]
                service.trigger_optiplex_config_backup_async()
            else:
                return jsonify(cr), 400
        return jsonify(out), 200

    @app.post("/api/shows/<show_id>/ai-tweak")
    def api_show_ai_tweak(show_id: str) -> Response:
        spec = service.shows.get_show(show_id)
        if spec is None:
            return jsonify({"ok": False, "error": f"Unknown show: {show_id}"}), 404
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Invalid JSON body"}), 400
        wf = _show_architect.get_or_build_show_waveform(service.shows, spec.id)
        res = _show_architect.ai_tweak_show_cues(
            instruction=str(body.get("instruction") or ""),
            spec_dict=spec.to_dict(),
            audio_analysis=wf if wf.get("ok") else None,
            profile=str(body.get("profile") or ""),
                fast=(bool(body.get("fast")) if body.get("fast") is not None else None),
        )
        if not res.get("ok"):
            return jsonify(res), 400
        out = dict(res)
        if body.get("apply", True):
            upd = service.shows.update_show(spec.id, res["patch"], rebuild=False)
            out["show"] = upd.get("show")
            service.trigger_optiplex_config_backup_async()
        return jsonify(out), 200

    @app.post("/api/shows/<show_id>/auto-fx")
    def api_show_auto_fx(show_id: str) -> Response:
        spec = service.shows.get_show(show_id)
        if spec is None:
            return jsonify({"ok": False, "error": f"Unknown show: {show_id}"}), 404
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            body = {}
        mp4 = service.shows.show_mp4_path(spec.id)
        if not mp4.is_file():
            scan = service.shows.scan_show_inbox(spec.id)
            full_c = next((c for c in (scan.get("clips") or []) if c.get("role") == "full"), None)
            if full_c:
                mp4 = service.shows.inbox_dir_for(spec.id) / full_c["name"]
        if not mp4.is_file():
            return jsonify({"ok": False, "error": "No show.mp4 or full_show.* video available to analyze"}), 404
        wf = _show_architect.get_or_build_show_waveform(service.shows, spec.id)
        res = _show_architect.auto_fx_from_video(
            mp4,
            audio_analysis=wf if wf.get("ok") else None,
            spec_dict=spec.to_dict(),
            ffmpeg_bin=str(service.shows.ffmpeg_bin or ""),
            profile=str(body.get("profile") or ""),
                fast=(bool(body.get("fast")) if body.get("fast") is not None else None),
        )
        if not res.get("ok"):
            return jsonify(res), 400
        out = dict(res)
        if body.get("apply", True):
            upd = service.shows.update_show(spec.id, {"fxCues": res["fxCues"]}, rebuild=False)
            out["show"] = upd.get("show")
            service.trigger_optiplex_config_backup_async()
        return jsonify(out), 200

    @app.post("/api/shows/<show_id>/rebuild")
    def api_show_rebuild(show_id: str) -> Response:
        spec = service.shows.get_show(show_id)
        if spec is None:
            return jsonify({"ok": False, "error": f"Unknown show: {show_id}"}), 404
        res = service.shows.build_show_preview(spec.id, force=True)
        if res.get("ok") and spec.three_screen_video and service.shows.ffmpeg_bin:
            res["multimedia"] = service.shows.build_show_multimedia(spec.id, force=True)
        return jsonify({**res, "status": service.shows.status_dict()}), (200 if res.get("ok") else 500)

    @app.post("/api/shows/<show_id>/fetch-video")
    def api_show_fetch_video(show_id: str) -> Response:
        res = service.shows.fetch_youtube_video_source(show_id)
        return jsonify(res), (200 if res.get("ok") else 400)

    @app.post("/api/shows/<show_id>/upload-video")
    def api_show_upload_video(show_id: str) -> Response:
        spec = service.shows.get_show(show_id)
        if spec is None:
            return jsonify({"ok": False, "error": f"Unknown show: {show_id}"}), 404
        if "file" in request.files:
            up = request.files["file"]
            raw_name = str(up.filename or request.form.get("filename") or "entrance.mp4")
            file_bytes = up.read()
        else:
            raw_name = str(request.args.get("filename") or request.headers.get("X-Filename") or "")
            file_bytes = request.get_data() or b""
        try:
            res = service.shows.save_uploaded_video(spec.id, raw_name, file_bytes)
            return jsonify(res)
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)}), 500

    @app.post("/api/shows/<show_id>/config")
    def api_show_config(show_id: str) -> Response:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Invalid show payload"}), 400
        rebuild_raw = body.get("rebuild", True)
        rebuild: bool | str = "auto" if str(rebuild_raw).strip().lower() == "auto" else bool(rebuild_raw)
        try:
            res = service.shows.update_show(show_id, body, rebuild=rebuild)
            service.trigger_optiplex_config_backup_async()
            return jsonify(res)
        except KeyError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 404
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.post("/api/shows/<show_id>/upload")
    def api_show_upload(show_id: str) -> Response:
        spec = service.shows.get_show(show_id)
        if spec is None:
            return jsonify({"ok": False, "error": f"Unknown show: {show_id}"}), 404

        raw_name = ""
        file_bytes = b""
        song_start: float | None = None
        song_dur: float | None = None
        trim_sil: bool | None = None

        def _opt_float(val: Any) -> float | None:
            if val is None or val == "":
                return None
            return float(val)

        if "file" in request.files:
            up = request.files["file"]
            raw_name = str(up.filename or request.form.get("filename") or "track.mp3")
            file_bytes = up.read()
            song_start = _opt_float(request.form.get("songStartSec") or request.args.get("songStartSec"))
            song_dur = _opt_float(request.form.get("songDurationSec") or request.args.get("songDurationSec"))
            if "trimLeadingSilence" in request.form:
                trim_sil = str(request.form.get("trimLeadingSilence")).lower() not in ("0", "false", "no")
        else:
            raw_name = str(request.args.get("filename") or request.headers.get("X-Filename") or "")
            file_bytes = request.get_data() or b""
            song_start = _opt_float(request.args.get("songStartSec"))
            song_dur = _opt_float(request.args.get("songDurationSec"))
            if "trimLeadingSilence" in request.args:
                trim_sil = str(request.args.get("trimLeadingSilence")).lower() not in ("0", "false", "no")

        try:
            res = service.shows.save_uploaded_song(
                spec.id,
                raw_name,
                file_bytes,
                song_start_sec=song_start,
                song_duration_sec=song_dur,
                trim_leading_silence=trim_sil,
            )
            return jsonify(res)
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)}), 500

    @app.post("/api/shows/<show_id>/fire")
    def api_show_fire(show_id: str) -> Response:
        body = request.get_json(silent=True)
        excl = bool(body["excludeMainTv"]) if isinstance(body, dict) and "excludeMainTv" in body else None
        ua = str(request.headers.get("User-Agent") or "").strip()[:80]
        ref = str(request.headers.get("Referer") or "").strip()[:60]
        caller = f"{request.remote_addr or '?'} | {ua}" + (f" | ref={ref}" if ref else "")
        res = service.shows.fire_show(show_id, async_run=True, exclude_main_tv=excl, source="http", caller=caller)
        return jsonify(res), (200 if res.get("ok") else 400)

    @app.post("/api/shows/stop")
    def api_shows_stop() -> Response:
        res = service.shows.stop_active_show(restore_wallboard=True)
        return jsonify({**res, "status": service.shows.status_dict()})

    @app.post("/api/shows/fx-hooks")
    def api_shows_fx_hooks() -> Response:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Invalid FX payload"}), 400
        res = service.shows.update_fx_hooks(body)
        test_kind = str(body.get("test") or "").strip().lower()
        if test_kind == "lights_flash":
            service.shows._flash_lights(2, zone="all")
            res["tested"] = "lights_flash"
        elif test_kind == "lights_alt_flash":
            service.shows._flash_lights(4, zone="alternate")
            res["tested"] = "lights_alt_flash"
        elif test_kind in ("rack_on", "rack_off", "smith_on", "smith_off", "all_on", "all_off"):
            zone, state = test_kind.split("_", 1)
            want_on = state == "on"
            res["tested"] = test_kind
            res["hookResult"] = service.shows._fire_lights_state(
                want_on,
                zone=zone,
                tag=("lights_on" if want_on else "lights_off"),
                label=f"({zone.upper()} LIGHTS {'ON' if want_on else 'OFF'})",
            )
        elif test_kind == "fog":
            fog_url = service.shows.fx_hooks.resolve_fog_url()
            res["tested"] = "fog"
            res["hookResult"] = service.shows._fire_http_hook(fog_url) if fog_url else {"ok": False, "error": "Fog IP/URL not set"}
        elif test_kind == "theater_scene":
            test_sc = str(body.get("testScene") or "jenna").strip().lower()
            t_url = service.shows.fx_hooks.resolve_theater_scene_url(test_sc, duration_ms=12000, fog_ms=0)
            res["tested"] = f"theater_scene:{test_sc}"
            res["hookResult"] = (
                service.shows._fire_http_hook(t_url)
                if t_url
                else {"ok": False, "skipped": True, "error": "Smart Fogger v3.1 IP not set"}
            )
        elif test_kind == "theater_stop":
            s_url = service.shows.fx_hooks.resolve_theater_stop_url()
            res["tested"] = "theater_stop"
            res["hookResult"] = (
                service.shows._fire_http_hook(s_url)
                if s_url
                else {"ok": False, "skipped": True, "error": "Smart Fogger v3.1 IP not set"}
            )
        service.trigger_optiplex_config_backup_async()
        return jsonify(res)

    @app.get("/api/clips")
    def api_clips() -> Response:
        limit = int(_parse_num(request.args.get("limit"), 60, 1, 200, as_int=True))
        return jsonify({"clips": service.recent_clips(limit)})

    @app.get("/api/clip/thumb")
    def api_clip_thumb() -> Response:
        lan_url = str(request.args.get("lanUrl") or "")
        file_name = str(request.args.get("file") or "")
        w = int(_parse_num(request.args.get("w"), 360, 120, 960, as_int=True))
        jpg = service.get_clip_thumb_jpeg(lan_url=lan_url, file_name=file_name, width=w)
        if not jpg:
            return Response(b"", status=404)
        resp = Response(jpg, mimetype="image/jpeg")
        resp.headers["Cache-Control"] = "public, max-age=86400"
        return resp

    @app.post("/api/clip/delete")
    def api_clip_delete() -> Response:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Invalid delete payload"}), 400
        res = service.delete_clip(
            lan_url=str(body.get("lanUrl") or ""),
            file_name=str(body.get("fileName") or ""),
        )
        return jsonify(res), (200 if res.get("ok") else 400)

    @app.get("/api/snapshot")
    def api_snapshot() -> Response:
        cam = request.args.get("camera")
        raw = request.args.get("raw") in ("1", "true", "yes")
        hires = request.args.get("hires") in ("1", "true", "yes")
        rot_arg = request.args.get("rotate")
        tilt_arg = request.args.get("tilt")
        crop_arg = request.args.get("crop")
        defish_arg = request.args.get("defish")
        rot_ov: int | None = None
        if rot_arg is not None:
            rot_ov = normalize_rotate(rot_arg)
        tilt_ov: float | None = None
        if tilt_arg is not None:
            tilt_ov = normalize_tilt(tilt_arg)
        crop_ov: tuple[float, float, float, float] | None = None
        if crop_arg is not None:
            parts = [p.strip() for p in crop_arg.split(",") if p.strip()]
            if len(parts) == 4:
                try:
                    crop_ov = normalize_crop([float(p) for p in parts])
                except Exception:
                    crop_ov = None
        defish_ov: bool | None = None
        if defish_arg is not None:
            defish_ov = defish_arg in ("1", "true", "yes")
        service.wake_cameras(hold_sec=45.0)
        jpg = service.get_snapshot_jpeg(
            cam,
            raw=raw,
            hires=hires,
            rotate_override=rot_ov,
            tilt_override=tilt_ov,
            crop_override=crop_ov,
            defish_override=defish_ov,
        )
        if not jpg:
            return Response(status=404)
        resp = Response(jpg, mimetype="image/jpeg")
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/stream")
    def api_stream() -> Response:
        cam_name = request.args.get("camera")
        cropped = request.args.get("cropped") in ("1", "true", "yes")
        raw = request.args.get("raw") in ("1", "true", "yes")
        with service.lock:
            cam = service._find_camera(cam_name)
            if not cam or not cam.enabled:
                return Response(status=404)
            media_slug = service._source_slug_for(cam)
            src_cam = service._source_camera(cam)
            if not src_cam.rtsp_url:
                return Response(status=404)
        slug = cam.slug
        ch = service.live_hub.get_channel(media_slug)
        service.wake_cameras(hold_sec=45.0)

        def generate():
            last_seq = 0
            last_frame_at = time.time()
            while True:
                with ch.cond:
                    if ch.seq == last_seq:
                        ch.cond.wait(timeout=1.5)
                    if ch.stop_flag:
                        break
                    if ch.seq == last_seq:
                        if time.time() - last_frame_at > 12.0:
                            break
                        continue
                    last_seq = ch.seq
                    raw_jpg = ch.latest_jpeg
                last_frame_at = time.time()
                service.wake_cameras(hold_sec=30.0)

                payload = raw_jpg
                if not raw:
                    with service.lock:
                        cur = service._find_camera(slug) or cam
                        rot = cur.rotate
                        tilt = cur.tilt
                        crop = cur.crop
                        defish = cur.defish
                    if rot != 0 or tilt != 0.0 or (cropped and (defish or crop != (0.0, 0.0, 1.0, 1.0))):
                        img = cv2.imdecode(np.frombuffer(raw_jpg, np.uint8), cv2.IMREAD_COLOR)
                        if img is not None:
                            img = apply_frame_transform(img, crop, rot, apply_crop=cropped, tilt=tilt, defish=bool(defish and cropped))
                            ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 78])
                            if ok:
                                payload = buf.tobytes()

                yield (
                    b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                    + str(len(payload)).encode("ascii")
                    + b"\r\n\r\n"
                    + payload
                    + b"\r\n"
                )

        resp = Response(generate(), mimetype="multipart/x-mixed-replace; boundary=frame")
        resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
        return resp

    @app.post("/api/session/start")
    def api_session_start() -> Response:
        body = request.get_json(silent=True) or {}
        sid = str(body.get("sessionId") or f"sess_{int(time.time())}")
        name = str(body.get("name") or "")
        service.start_session(sid, name)
        return jsonify({"ok": True})

    @app.post("/api/session/pause")
    def api_session_pause() -> Response:
        body = request.get_json(silent=True) or {}
        service.pause_session(body.get("sessionId"))
        return jsonify({"ok": True})

    @app.post("/api/session/resume")
    def api_session_resume() -> Response:
        body = request.get_json(silent=True) or {}
        service.resume_session(body.get("sessionId"))
        return jsonify({"ok": True})

    @app.post("/api/session/stop")
    def api_session_stop() -> Response:
        body = request.get_json(silent=True) or {}
        service.stop_session(body.get("sessionId"), discard=bool(body.get("discard", False)))
        return jsonify({"ok": True})

    @app.get("/api/bursts")
    def api_bursts() -> Response:
        sid = request.args.get("sessionId", "")
        around_ms = _parse_num(request.args.get("aroundMs"), None, 0, 9_000_000_000_000, as_int=True)
        cam = request.args.get("camera")
        min_dur_sec = _parse_num(request.args.get("minDurSec"), None, 0.1, 3600.0)
        bursts = service.bursts_for_session(sid, around_ms=around_ms, camera=cam, min_dur_sec=min_dur_sec)
        return jsonify({"bursts": bursts})

    @app.route("/api/sets/detect", methods=["GET", "POST"])
    def api_sets_detect() -> Response:
        service.touch_active_session()
        if request.method == "POST":
            body = request.get_json(silent=True) or {}
            sid = str(body.get("sessionId") or "")
            cam = body.get("camera")
            equip = body.get("equip")
            ex_id = body.get("exId")
            ex_name = body.get("exName")
            ex_type = str(body.get("exType") or "weight")
            target_reps = _parse_num(body.get("targetReps"), None, 1.0, 200.0)
            target_weight_lb = _parse_num(body.get("targetWeightLb"), None, 0.0, 2000.0)
            around_ms = _parse_num(body.get("aroundMs"), None, 0, 9_000_000_000_000, as_int=True)
            win_start_ms = _parse_num(body.get("windowStartMs"), None, 0, 9_000_000_000_000, as_int=True)
            win_end_ms = _parse_num(body.get("windowEndMs"), None, 0, 9_000_000_000_000, as_int=True)
            max_start_ms = _parse_num(body.get("maxStartMs"), None, 0, 9_000_000_000_000, as_int=True)
            min_dur_sec = float(_parse_num(body.get("minDurSec"), 5.0, 2.0, 300.0) or 5.0)
            claimed_spans = body.get("claimedSpans") or []
            verified_only = bool(body.get("verifiedOnly", True))
        else:
            sid = request.args.get("sessionId", "")
            cam = request.args.get("camera")
            equip = request.args.get("equip")
            ex_id = request.args.get("exId")
            ex_name = request.args.get("exName")
            ex_type = str(request.args.get("exType") or "weight")
            target_reps = _parse_num(request.args.get("targetReps"), None, 1.0, 200.0)
            target_weight_lb = _parse_num(request.args.get("targetWeightLb"), None, 0.0, 2000.0)
            around_ms = _parse_num(request.args.get("aroundMs"), None, 0, 9_000_000_000_000, as_int=True)
            win_start_ms = _parse_num(request.args.get("windowStartMs"), None, 0, 9_000_000_000_000, as_int=True)
            win_end_ms = _parse_num(request.args.get("windowEndMs"), None, 0, 9_000_000_000_000, as_int=True)
            max_start_ms = _parse_num(request.args.get("maxStartMs"), None, 0, 9_000_000_000_000, as_int=True)
            min_dur_sec = float(_parse_num(request.args.get("minDurSec"), 10.0, 2.0, 300.0) or 10.0)
            claimed_spans = []
            raw_vo = request.args.get("verifiedOnly")
            verified_only = raw_vo in ("1", "true", "yes") if raw_vo is not None else False

        if verified_only and cam:
            sets = lift_linker_mod.detect_unclaimed_lifts_on_tape(
                service,
                sid,
                str(cam),
                claimed_spans=claimed_spans,
                equip=equip,
                ex_id=ex_id,
                ex_name=ex_name,
                ex_type=ex_type,
                target_reps=target_reps,
                target_weight_lb=target_weight_lb,
                around_ms=around_ms,
                window_start_ms=win_start_ms,
                window_end_ms=win_end_ms,
                max_start_ms=max_start_ms,
            )
            return jsonify({"ok": True, "sets": sets, "bursts": sets, "verifiedOnly": True})

        sets = service.detect_smart_sets(
            sid,
            camera=cam,
            equip=equip,
            ex_name=ex_name,
            around_ms=around_ms,
            window_start_ms=win_start_ms,
            window_end_ms=win_end_ms,
            min_dur_sec=min_dur_sec,
        )
        return jsonify({"sets": sets, "bursts": sets})

    @app.post("/api/sets/identify")
    def api_sets_identify() -> Response:
        service.touch_active_session()
        body = request.get_json(silent=True) or {}
        sid = str(body.get("sessionId") or "").strip()
        cam = str(body.get("camera") or "Rack Cam").strip()
        cands = list(body.get("candidates") or [])
        workout_exs = list(body.get("workoutExercises") or [])
        target_set = body.get("targetSet") if isinstance(body.get("targetSet"), dict) else None
        if not sid or not cands:
            return jsonify({"ok": False, "quotaPaused": False, "error": "Missing sessionId or candidates", "results": []}), 400
        res = lift_linker_mod.identify_candidates_5frame_strip(
            service,
            sid,
            cam,
            cands,
            workout_exercises=workout_exs,
            target_set=target_set,
        )
        return jsonify(res)

    @app.post("/api/session/reconcile")
    def api_session_reconcile() -> Response:
        body = request.get_json(silent=True) or {}
        sid = str(body.get("sessionId") or "").strip()
        if not sid:
            return jsonify({"ok": False, "error": "Missing sessionId"}), 400
        if not hasattr(service, "_reconcile_lock"):
            service._reconcile_lock = threading.Lock()
            service._reconcile_inflight = set()
        with service._reconcile_lock:
            if sid in service._reconcile_inflight:
                return jsonify({"ok": True, "queued": False, "alreadyRunning": True})
            service._reconcile_inflight.add(sid)

        def _bg_reconcile() -> None:
            try:
                res = lift_linker_mod.reconcile_session_missing_sets(service, body)
                service.log.info("session reconcile sid=%s result=%s", sid, res)
            except Exception as exc:  # noqa: BLE001
                service.log.warning("session reconcile failed sid=%s: %s", sid, exc)
            finally:
                with service._reconcile_lock:
                    service._reconcile_inflight.discard(sid)

        threading.Thread(target=_bg_reconcile, name=f"reconcile-{sid[:10]}", daemon=True).start()
        return jsonify({"ok": True, "queued": True})

    @app.get("/api/gemini/usage")
    def api_gemini_usage() -> Response:
        d_str = request.args.get("date") or None
        return jsonify({"ok": True, **lift_linker_mod.summarize_gemini_usage(service.root, date_str=d_str)})

    @app.get("/api/tapes")
    def api_tapes() -> Response:
        src = request.args.get("source", "all")
        resp = jsonify(service.list_tapes(source_filter=src))
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/tape/timeline")
    def api_tape_timeline() -> Response:
        sid = request.args.get("sessionId", "")
        cam = request.args.get("camera", "Rack Cam")
        src = request.args.get("source", "all")
        buckets = int(_parse_num(request.args.get("buckets"), 80, 10, 400, as_int=True))
        resp = jsonify(service.tape_timeline(cam, sid, buckets=buckets, source_filter=src))
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/tape/rescan")
    def api_tape_rescan() -> Response:
        body = request.get_json(silent=True) or {}
        sid = str(body.get("sessionId") or "")
        src = str(body.get("source") or "all")
        force = bool(body.get("force", True))
        return jsonify(service.rescan_tapes(sid, force=force, source_filter=src))

    @app.get("/api/tape/pack")
    def api_tape_pack() -> Response:
        sid = request.args.get("sessionId", "")
        cam = request.args.get("camera", "Rack Cam")
        src = request.args.get("source", "all")
        raw_view = request.args.get("raw") in ("1", "true", "yes")
        start_ms = _parse_num(request.args.get("startMs"), None, 0, 9_000_000_000_000, as_int=True)
        end_ms = _parse_num(request.args.get("endMs"), None, 0, 9_000_000_000_000, as_int=True)
        count = int(_parse_num(request.args.get("count"), 80, 1, 240, as_int=True))
        max_w = int(_parse_num(request.args.get("w"), DEFAULT_SCRUB_THUMB_W, 80, 1920, as_int=True))
        resp = jsonify(
            service.tape_frame_pack(
                cam,
                sid,
                start_ms=start_ms,
                end_ms=end_ms,
                count=count,
                max_w=max_w,
                source_filter=src,
                raw_view=raw_view,
            )
        )
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/tape/frame")
    def api_tape_frame() -> Response:
        sid = request.args.get("sessionId", "")
        cam = request.args.get("camera", "Rack Cam")
        src = request.args.get("source", "all")
        raw_view = request.args.get("raw") in ("1", "true", "yes")
        now_ms = int(time.time() * 1000)
        ts_ms = int(_parse_num(request.args.get("tsMs"), now_ms, 0, 9_000_000_000_000, as_int=True))
        max_w = int(_parse_num(request.args.get("w"), 480, 80, 1920, as_int=True))
        max_gap_ms = _parse_num(request.args.get("maxGapMs"), None, 500, 3_600_000, as_int=True)
        jpg = service.get_tape_frame_jpeg(
            cam, sid, ts_ms, max_w=max_w, max_gap_ms=max_gap_ms, source_filter=src, raw_view=raw_view
        )
        if not jpg:
            if max_gap_ms is not None:
                return Response(status=204)
            return Response(status=404)
        resp = Response(jpg, mimetype="image/jpeg")
        resp.headers["Cache-Control"] = "public, max-age=300"
        return resp

    @app.get("/api/backup247/status")
    def api_backup247_status() -> Response:
        resp = jsonify(service.backup247_status())
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/backup247/compact")
    def api_backup247_compact() -> Response:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Invalid payload"}), 400
        target_date = str(body.get("date") or "today").strip()
        delete_raw = bool(body.get("deleteRaw", False))
        return jsonify(service.trigger_backup247_compact(target_date, delete_raw=delete_raw))

    @app.get("/api/tape/stream.mp4")
    def api_tape_stream() -> Response:
        sid = request.args.get("sessionId", "")
        cam = request.args.get("camera", "Rack Cam")
        src = request.args.get("source", "all")
        raw_view = request.args.get("raw") in ("1", "true", "yes")
        stream_id = request.args.get("streamId", "")
        audio_raw = str(request.args.get("audio", "1")).strip().lower()
        include_audio = audio_raw not in ("0", "false", "no", "off")
        now_ms = int(time.time() * 1000)
        start_ms = int(_parse_num(request.args.get("startMs"), now_ms - 10_000, 0, 9_000_000_000_000, as_int=True))
        max_sec = int(_parse_num(request.args.get("maxSec"), 600, 15, 1800, as_int=True))
        res = service.stream_tape_fmp4(
            cam,
            sid,
            start_ms,
            source_filter=src,
            max_sec=max_sec,
            stream_id=stream_id,
            include_audio=include_audio,
            raw_view=raw_view,
        )
        if res is None:
            return jsonify({"ok": False, "gap": True, "error": "No recording at this timestamp"}), 404
        actual_s, actual_e, gen_fn = res
        resp = Response(gen_fn(), mimetype="video/mp4", direct_passthrough=True)
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["Accept-Ranges"] = "none"
        resp.headers["X-Stream-Start-Ms"] = str(actual_s)
        resp.headers["X-Stream-End-Ms"] = str(actual_e)
        resp.headers["X-Stream-Has-Audio"] = "1" if getattr(gen_fn, "has_audio", False) else "0"
        return resp

    @app.post("/api/tape/stream/stop")
    def api_tape_stream_stop() -> Response:
        body = request.get_json(silent=True) or {}
        stream_id = str(body.get("streamId") or "")
        return jsonify({"ok": True, "stopped": service.stop_stream(stream_id)})

    @app.get("/api/tape/angles")
    def api_tape_angles() -> Response:
        sid = request.args.get("sessionId", "")
        s_raw = request.args.get("startMs")
        e_raw = request.args.get("endMs")
        try:
            if s_raw is None or s_raw == "":
                raise ValueError("missing startMs")
            start_ms = int(float(s_raw))
            end_ms = int(float(e_raw)) if e_raw is not None and e_raw != "" else start_ms + 5000
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "Invalid startMs/endMs"}), 400
        cams = service.tape_angles_for_window(sid, start_ms, end_ms)
        with service.lock:
            ret_days = service.retention_days
        audio_avail = service.room_audio.has_audio(start_ms, end_ms)
        resp = jsonify({"ok": True, "retentionDays": ret_days, "cameras": cams, "audioAvailable": audio_avail})
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/audio/availability")
    def api_audio_availability() -> Response:
        s_raw = request.args.get("startMs")
        e_raw = request.args.get("endMs")
        try:
            if s_raw is None or s_raw == "":
                raise ValueError("missing startMs")
            start_ms = int(float(s_raw))
            end_ms = int(float(e_raw)) if e_raw is not None and e_raw != "" else start_ms + 5000
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "Invalid startMs/endMs"}), 400
        with service.lock:
            ret_days = service.retention_days
        resp = jsonify({
            "ok": True,
            "available": service.room_audio.has_audio(start_ms, end_ms),
            "source": "powerconf",
            "retentionDays": ret_days,
        })
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/audio/clip")
    def api_audio_clip() -> Response:
        s_raw = request.args.get("startMs")
        e_raw = request.args.get("endMs")
        try:
            if s_raw is None or s_raw == "":
                raise ValueError("missing startMs")
            s_ms = int(float(s_raw))
            e_ms = min(s_ms + 300_000, max(s_ms + 500, int(float(e_raw)) if e_raw is not None and e_raw != "" else s_ms + 5000))
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "Invalid startMs/endMs"}), 400
        fname = f"aud_{s_ms}_{e_ms}.m4a"
        out_path = service.previews_root / fname
        if not out_path.is_file() or out_path.stat().st_size < 128:
            if not service.room_audio.extract_window_m4a(s_ms, e_ms, out_path):
                return jsonify({"ok": False, "error": "Room audio unavailable for this timestamp"}), 404
        resp = _serve_mp4_from_root(service.previews_root, fname, mimetype="audio/mp4")
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/tape/preview")
    def api_tape_preview() -> Response:
        body = request.get_json(silent=True) or {}
        sid = str(body.get("sessionId") or "")
        cam = str(body.get("camera") or "").strip()
        s_raw = body.get("startMs")
        e_raw = body.get("endMs")
        try:
            if not cam or s_raw is None or s_raw == "":
                raise ValueError("missing camera or startMs")
            start_ms = int(float(s_raw))
            end_ms = int(float(e_raw)) if e_raw is not None and e_raw != "" else start_ms + 5000
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "Invalid camera or startMs/endMs"}), 400
        src = str(body.get("source") or "all")
        prev = service.cut_preview(sid, start_ms, end_ms, cam, source_filter=src)
        if not prev:
            return jsonify({"ok": False, "error": "No alternate camera tape for this timestamp"}), 404
        return jsonify(prev)

    @app.post("/api/clip")
    def api_clip() -> Response:
        service.touch_active_session()
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Invalid clip payload"}), 400
        sid = str(body.get("sessionId") or "")
        ex_name = str(body.get("exName") or body.get("exId") or "lift")
        now_ms = int(time.time() * 1000)
        start_ms = int(_parse_num(body.get("startMs"), now_ms - 20_000, 0, 9_000_000_000_000, as_int=True))
        end_ms = int(_parse_num(body.get("endMs"), now_ms, 0, 9_000_000_000_000, as_int=True))
        cam_override = body.get("camera")
        cams_raw = body.get("cameras")
        cams_list = (
            [str(x).strip() for x in cams_raw if isinstance(x, str) and str(x).strip()]
            if isinstance(cams_raw, list)
            else []
        )
        if not cams_list and cam_override:
            s_cam = str(cam_override).strip()
            if s_cam:
                cams_list = [s_cam]
        include_audio = bool(body.get("includeAudio", True))
        raw_view = bool(body.get("rawView", False))
        src = str(body.get("source") or "all")
        request_id = str(body.get("requestId") or "").strip()
        dedup_key = request_id or (
            f"{sid}|{start_ms // 1000}|{end_ms // 1000}|"
            f"{','.join(sorted(c.lower() for c in cams_list))}|{int(include_audio)}|{int(raw_view)}|{src}"
        )
        service.clear_server_armed_clip()
        clips = service.cut_clips_multi_dedup(
            dedup_key=dedup_key,
            session_id=sid,
            ex_name=ex_name,
            start_ms=start_ms,
            end_ms=end_ms,
            cameras=cams_list,
            include_audio=include_audio,
            source_filter=src,
            raw_view=raw_view,
        )
        if not clips:
            err = service._pop_cut_error() or ("no_segments", "No matching video segments found", 404)
            service.log.warning(
                "POST /api/clip %d (%s): sid=%s ex=%s cams=%s window=%s..%s src=%s",
                err[2], err[0], sid, ex_name, cams_list, start_ms, end_ms, src,
            )
            return jsonify({"ok": False, "error": err[1], "errorCode": err[0]}), err[2]
        service.log.info(
            "POST /api/clip saved %d clip(s): sid=%s ex=%s files=%s",
            len(clips), sid, ex_name, [c.get("fileName") for c in clips],
        )
        service.clear_server_armed_clip()
        return jsonify({**clips[0], "clips": clips})

    @app.post("/api/clip/auto-pr")
    def api_clip_auto_pr() -> Response:
        service.touch_active_session()
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Invalid auto-PR payload"}), 400
        sid = str(body.get("sessionId") or "")
        ex_name = str(body.get("exName") or body.get("exId") or "PR")
        now_ms = int(time.time() * 1000)
        set_at_ms = int(_parse_num(body.get("setAtMs"), now_ms, 0, 9_000_000_000_000, as_int=True))
        prev_ms = _parse_num(body.get("prevSetAtMs"), None, 0, 9_000_000_000_000, as_int=True)
        cam_raw = body.get("camera")
        cam_override = str(cam_raw).strip() if cam_raw else None
        cams_raw = body.get("cameras")
        cams_list = (
            [str(x).strip() for x in cams_raw if isinstance(x, str) and str(x).strip()]
            if isinstance(cams_raw, list)
            else []
        )
        if not cams_list and cam_override:
            cams_list = [cam_override]

        samples = service.session_samples(sid)
        if cams_list:
            allowed = set(cams_list)
            sub_samples = [s for s in samples if s.get("camera") in allowed]
            if sub_samples:
                samples = sub_samples
        min_thresh = min((c.motion_threshold for c in service.cameras), default=DEFAULT_MOTION_THRESHOLD)
        single_cam = cams_list[0] if len(cams_list) == 1 else None
        bursts = cluster_motion_bursts(
            samples,
            threshold=min_thresh,
            camera=single_cam,
            resolve_overlap=(single_cam is None),
        )
        start_ms, end_ms, detected_cam = select_pr_window(bursts, set_at_ms=set_at_ms, prev_set_at_ms=prev_ms)
        include_audio = bool(body.get("includeAudio", True))
        target_cams = cams_list or ([detected_cam] if detected_cam else [])
        clips = service.cut_clips_multi(
            session_id=sid,
            ex_name=f"{ex_name}_PR",
            start_ms=start_ms,
            end_ms=end_ms,
            cameras=target_cams,
            include_audio=include_audio,
        )
        if not clips:
            return jsonify({"ok": False, "error": "No PR video segments found"}), 404
        return jsonify({**clips[0], "clips": clips})

    @app.post("/api/clip/auto-recent")
    def api_clip_auto_recent() -> Response:
        service.touch_active_session()
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Invalid auto-recent payload"}), 400
        sid = str(body.get("sessionId") or "")
        ex_name = str(body.get("exName") or body.get("exId") or "lift")
        now_ms = int(time.time() * 1000)
        set_at_ms = int(_parse_num(body.get("setAtMs"), now_ms, 0, 9_000_000_000_000, as_int=True))
        prev_ms = _parse_num(body.get("prevSetAtMs"), None, 0, 9_000_000_000_000, as_int=True)
        cam_raw = body.get("camera")
        cam_override = str(cam_raw).strip() if cam_raw else None
        cams_raw = body.get("cameras")
        cams_list = (
            [str(x).strip() for x in cams_raw if isinstance(x, str) and str(x).strip()]
            if isinstance(cams_raw, list)
            else []
        )
        if not cams_list and cam_override:
            cams_list = [cam_override]
        hold_raw = body.get("holdSec")
        hold_sec = int(_parse_num(hold_raw, 45, 1, 600, as_int=True)) if hold_raw is not None else None
        raw_lr = body.get("loggedReps") if body.get("loggedReps") is not None else body.get("reps")
        logged_reps = float(_parse_num(raw_lr, 0.0, 1.0, 100.0, as_int=False)) if raw_lr is not None else None
        if logged_reps is not None and logged_reps < 1.0:
            logged_reps = None
        ex_id = str(body.get("exId") or "").strip() or None
        res = service.auto_clip_recent(
            session_id=sid,
            ex_name=ex_name,
            set_at_ms=set_at_ms,
            prev_set_at_ms=(int(prev_ms) if prev_ms is not None else None),
            set_id=(str(body.get("setId")).strip() if body.get("setId") else None),
            cameras=cams_list,
            equip=(str(body.get("equip")).strip() if body.get("equip") else None),
            ex_type=(str(body.get("exType")).strip() if body.get("exType") else None),
            hold_sec=hold_sec,
            include_audio=bool(body.get("includeAudio", True)),
            track_policy=(body.get("trackPolicy") if isinstance(body.get("trackPolicy"), dict) else None),
            ex_id=ex_id,
            logged_reps=logged_reps,
        )
        return jsonify(res)

    @app.post("/api/clip/trim")
    def api_clip_trim() -> Response:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Invalid trim payload"}), 400
        lan_url = str(body.get("lanUrl") or "")
        file_name = str(body.get("fileName") or "")
        s_raw = body.get("startSec")
        e_raw = body.get("endSec")
        try:
            start_sec = float(s_raw) if s_raw is not None else 0.0
            end_sec = float(e_raw) if e_raw is not None else None
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "Invalid startSec/endSec"}), 400
        payload, status_code = service.trim_clip(
            lan_url=lan_url,
            file_name=file_name,
            start_sec=start_sec,
            end_sec=end_sec,
        )
        return jsonify(payload), status_code

    @app.post("/api/clip/auto-trim")
    def api_clip_auto_trim() -> Response:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Invalid auto-trim payload"}), 400
        payload, status_code = service.auto_trim_clip(
            lan_url=str(body.get("lanUrl") or ""),
            file_name=str(body.get("fileName") or ""),
            camera=str(body.get("camera") or ""),
            equip=str(body.get("equip") or ""),
            ex_name=str(body.get("exName") or ""),
        )
        return jsonify(payload), status_code

    @app.post("/api/clips/suggest_rep_windows")
    def api_clips_suggest_rep_windows() -> Response:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Invalid suggest_rep_windows payload"}), 400
        payload, status_code = service.suggest_rep_windows(body)
        return jsonify(payload), status_code

    @app.route("/api/clips/analytics/sync", methods=["GET", "POST"])
    def api_clips_analytics_sync() -> Response:
        if request.method == "POST":
            body = request.get_json(silent=True) or {}
            if not isinstance(body, dict):
                return jsonify({"ok": False, "error": "Invalid analytics sync payload"}), 400
        else:
            body = {
                "sinceMs": request.args.get("sinceMs"),
                "includeLegacyPromoted": request.args.get("includeLegacyPromoted", "1") not in ("0", "false", "False"),
            }
            raw_fn = request.args.get("fileNames")
            if raw_fn:
                body["fileNames"] = [x.strip() for x in raw_fn.split(",") if x.strip()]
        payload, status_code = service.sync_clip_analytics(body)
        resp = jsonify(payload)
        resp.headers["Cache-Control"] = "no-store"
        return resp, status_code

    @app.post("/api/clips/analytics/recompute")
    def api_clips_analytics_recompute() -> Response:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Invalid recompute payload"}), 400
        payload, status_code = service.recompute_clip_analytics(
            lan_url=str(body.get("lanUrl") or ""),
            file_name=str(body.get("fileName") or ""),
        )
        return jsonify(payload), status_code

    @app.post("/api/clip/cancel")
    def api_clip_cancel() -> Response:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            body = {}
        session_id = str(body.get("sessionId") or "").strip()
        set_id = str(body.get("setId") or "").strip()
        clear_armed = bool(body.get("clearArmed", not (session_id and set_id)))
        cleared = service.clear_server_armed_clip() if clear_armed else None
        auto_cancelled = service.cancel_auto_clip(session_id, set_id) if (session_id and set_id) else False
        return jsonify({"ok": True, "cleared": bool(cleared), "autoCancelled": bool(auto_cancelled)})

    @app.post("/api/clip/audio")
    def api_clip_audio() -> Response:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Invalid clip audio payload"}), 400
        lan_url = str(body.get("lanUrl") or "")
        file_name = str(body.get("fileName") or "")
        include_audio = bool(body.get("includeAudio", False))
        start_ms = _parse_num(body.get("startMs"), None, 0, 9_000_000_000_000, as_int=True)
        end_ms = _parse_num(body.get("endMs"), None, 0, 9_000_000_000_000, as_int=True)
        payload, status_code = service.set_clip_audio(
            lan_url=lan_url,
            file_name=file_name,
            start_ms=start_ms,
            end_ms=end_ms,
            include_audio=include_audio,
        )
        return jsonify(payload), status_code

    @app.get("/api/shares")
    def api_shares_list() -> Response:
        return jsonify({"ok": True, "shares": service.list_workout_shares()})

    @app.post("/api/shares/create")
    def api_shares_create() -> Response:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Invalid share payload"}), 400
        payload, status_code = service.create_workout_share(body)
        return jsonify(payload), status_code

    @app.post("/api/shares/start")
    def api_shares_start() -> Response:
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Invalid share payload"}), 400
        payload, status_code = service.start_workout_share_job(body)
        return jsonify(payload), status_code

    @app.get("/api/shares/job/<job_id>")
    def api_shares_job(job_id: str) -> Response:
        payload, status_code = service.get_workout_share_job(job_id)
        return jsonify(payload), status_code

    @app.post("/api/shares/prune")
    def api_shares_prune() -> Response:
        body = request.get_json(silent=True) or {}
        now_ms = _parse_num(body.get("nowMs") if isinstance(body, dict) else None, None, 0, 9_000_000_000_000, as_int=True)
        return jsonify(service.prune_expired_shares(now_ms=now_ms))

    def _serve_mp4_from_root(root: Path, relpath: str, mimetype: str = "video/mp4") -> Response:
        base = root.resolve()
        target = (base / relpath).resolve()
        try:
            target.relative_to(base)
        except ValueError:
            return Response(status=403)
        if not target.is_file():
            return Response(status=404)

        size = target.stat().st_size
        parsed = parse_http_range(request.headers.get("Range"), size)
        if parsed == "invalid":
            resp = Response(status=416)
            resp.headers["Content-Range"] = f"bytes */{size}"
            resp.headers["Accept-Ranges"] = "bytes"
            return resp

        start, end = (0, size - 1) if parsed is None else parsed
        length = end - start + 1

        def generate():
            remaining = length
            with target.open("rb") as fh:
                fh.seek(start)
                while remaining > 0:
                    chunk = fh.read(min(65_536, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                    yield chunk

        status = 200 if parsed is None else 206
        resp = Response(generate(), status=status, mimetype=mimetype, direct_passthrough=True)
        resp.headers["Accept-Ranges"] = "bytes"
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["Content-Length"] = str(length)
        if parsed is not None:
            resp.headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        return resp

    register_backfill_routes(app, service, _serve_mp4_from_root)
    register_legacy_routes(app)
    register_photo_vault_routes(app)

    @app.get("/clips/<path:relpath>")
    def serve_clip(relpath: str) -> Response:
        clean = relpath.strip("/")
        base = service.clips_root.resolve()
        direct = (base / clean).resolve()
        try:
            direct.relative_to(base)
        except ValueError:
            return Response(status=403)
        if direct.is_file():
            return _serve_mp4_from_root(service.clips_root, clean)
        resolved, _err, code = service._resolve_clip_file(lan_url=f"/clips/{clean}", file_name=Path(clean).name)
        if resolved is None or not resolved.is_file():
            return Response(status=code if code in (400, 403, 404) else 404)
        rel_safe = resolved.relative_to(base).as_posix()
        return _serve_mp4_from_root(service.clips_root, rel_safe)

    @app.get("/previews/<path:relpath>")
    def serve_preview(relpath: str) -> Response:
        return _serve_mp4_from_root(service.previews_root, relpath)

    _SHARE_MIME = {
        ".html": "text/html; charset=utf-8",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".css": "text/css; charset=utf-8",
        ".js": "application/javascript; charset=utf-8",
        ".json": "application/json; charset=utf-8",
    }

    @app.get("/shares/<slug>/")
    def serve_share_index(slug: str) -> Response:
        return serve_share_asset(f"{slug}/index.html")

    @app.get("/shares/<path:relpath>")
    def serve_share_asset(relpath: str) -> Response:
        clean = relpath.strip("/")
        if not clean:
            return Response(status=404)
        base = service.shares_root.resolve()
        target = (base / clean).resolve()
        try:
            target.relative_to(base)
        except ValueError:
            return Response(status=403)
        if target.is_dir():
            target = (target / "index.html").resolve()
        if not target.is_file():
            return Response(status=404)
        ext = target.suffix.lower()
        if ext == ".mp4":
            rel_safe = target.relative_to(base).as_posix()
            return _serve_mp4_from_root(service.shares_root, rel_safe)
        mime = _SHARE_MIME.get(ext, "application/octet-stream")
        return Response(target.read_bytes(), status=200, mimetype=mime)

    return app


_CAM_VOICE_TOK_RE = r"fly\s+machine|chest\s+fly|pec\s+deck|leg\s+machine|rack|smith|fly|leg"
_CAM_VOICE_MAP = {
    "rack": "Rack Cam",
    "smith": "Smith Cam",
    "fly": "Fly Machine Cam",
    "fly machine": "Fly Machine Cam",
    "chest fly": "Fly Machine Cam",
    "pec deck": "Fly Machine Cam",
    "leg": "Leg Machine Cam",
    "leg machine": "Leg Machine Cam",
}


def _map_camera_voice_tok(tok: str | None) -> str | None:
    clean = re.sub(r"\s+", " ", str(tok or "").strip().lower())
    return _CAM_VOICE_MAP.get(clean)


def parse_camera_voice_command(transcript: str, wake_word: str = "hey armory") -> dict[str, Any] | None:
    """Parse camera arm/stop/clip/done voice triggers for OptiPlex-hosted fallback and server timestamp latching."""
    tail = strip_wake_word(transcript, wake_word).strip().lower()
    tail = re.sub(r"[—–\-/,]+", " ", tail)
    tail = re.sub(r"['’]", "", tail)
    tail = re.sub(r"^[.,!?:;\s]+|[.,!?:;\s]+$", "", tail)
    tail = re.sub(r"\s+", " ", tail).strip()
    if not tail:
        return None
    tail = re.sub(r"^(?:please|uh|um|hey|ok|okay|alright|go\s+ahead(?:\s+and)?)\s+", "", tail)
    tail = re.sub(r"\s+(?:please|thanks|thank\s+you|now|alright|okay|ok|yeah|yep|lets\s+go)$", "", tail).strip()
    if not tail:
        return None

    m_stop = re.match(
        rf"^(?:stop|end|finish)\s+(?:recording|camera|cam|guest(?:\s+clip|\s+recording)?)(?:\s+(?:on\s+)?(?:the\s+)?({_CAM_VOICE_TOK_RE})(?:\s+cam(?:era)?)?)?$",
        tail,
    )
    if m_stop:
        return {"action": "stop", "camera": _map_camera_voice_tok(m_stop.group(1))}

    m_guest_a = re.match(
        rf"^(?:guest\s+(?:record|camera|cam|clip)|(?:record|start|arm)\s+guest(?:\s+clip|\s+set|\s+cam(?:era)?)?)(?:\s+(?:on\s+)?(?:the\s+)?({_CAM_VOICE_TOK_RE})(?:\s+cam(?:era)?)?)?$",
        tail,
    )
    if m_guest_a:
        return {"action": "arm", "guest": True, "camera": _map_camera_voice_tok(m_guest_a.group(1))}

    m_guest_b = re.match(rf"^guest\s+({_CAM_VOICE_TOK_RE})(?:\s+cam(?:era)?)?$", tail)
    if m_guest_b:
        return {"action": "arm", "guest": True, "camera": _map_camera_voice_tok(m_guest_b.group(1))}

    m_arm_a = re.match(
        rf"^(?:({_CAM_VOICE_TOK_RE})\s+)?(?:camera|cam|(?:record|film)(?:\s+(?:me|this(?:\s+set)?|my\s+set|that|set))?|(?:start|arm)\s+(?:camera|recording))(?:\s+(?:on\s+)?(?:the\s+)?({_CAM_VOICE_TOK_RE})(?:\s+cam(?:era)?)?)?$",
        tail,
    )
    if m_arm_a:
        cam = _map_camera_voice_tok(m_arm_a.group(1) or m_arm_a.group(2))
        return {"action": "arm", "guest": False, "camera": cam}

    m_arm_b = re.match(
        rf"^(?:start|arm|record|film|camera)\s+(?:on\s+)?(?:the\s+)?({_CAM_VOICE_TOK_RE})(?:\s+cam(?:era)?)?$",
        tail,
    )
    if m_arm_b:
        return {"action": "arm", "guest": False, "camera": _map_camera_voice_tok(m_arm_b.group(1))}

    m_clip_a = re.match(
        rf"^(?:clip\s+that|save\s+clip|clip\s+last(?:\s+set)?|clip\s+set)(?:\s+(?:on\s+|from\s+)?(?:the\s+)?({_CAM_VOICE_TOK_RE})(?:\s+cam(?:era)?)?)?$",
        tail,
    )
    if m_clip_a:
        return {"action": "clip_last", "camera": _map_camera_voice_tok(m_clip_a.group(1))}

    m_clip_b = re.match(rf"^clip\s+(?:on\s+|from\s+)?(?:the\s+)?({_CAM_VOICE_TOK_RE})(?:\s+cam(?:era)?)?$", tail)
    if m_clip_b:
        return {"action": "clip_last", "camera": _map_camera_voice_tok(m_clip_b.group(1))}

    if re.match(r"^(?:check|check\s+it|check\s+set|log|log\s+it|log\s+set|done|got\s+it|crushed\s+it|nailed\s+it)$", tail):
        return {"action": "commit_done", "camera": None}

    return None


def parse_diagnostic_voice_command(transcript: str, wake_word: str = "hey jarvis") -> dict[str, Any] | None:
    """Parse Jarvis voice test ('this is a test', 'testing testing', 'mic check') and diagnostic requests."""
    tail = strip_wake_word(transcript, wake_word).strip().lower()
    tail = re.sub(r"[—–\-/,?!:;]+", " ", tail)
    tail = re.sub(r"['’]", "", tail)
    tail = re.sub(r"^[.\s]+|[.\s]+$", "", tail)
    tail = re.sub(r"\.+", " ", tail)
    tail = re.sub(r"\s+", " ", tail).strip()
    if not tail:
        return None
    for _ in range(2):
        nxt = re.sub(
            r"^(?:(?:hey|ok|okay)\s+)?(?:jarvis|armory|apollo)\s+",
            "",
            tail,
        ).strip()
        if nxt == tail:
            break
        tail = nxt
    tail = re.sub(r"^(?:please|uh|um|hey|ok|okay|alright|go\s+ahead(?:\s+and)?)\s+", "", tail)
    tail = re.sub(r"\s+(?:please|thanks|thank\s+you|now|jarvis|armory)$", "", tail).strip()
    if not tail:
        return None

    if re.match(
        r"^(?:(?:run|do|start|give\s+me)\s+)?(?:a\s+)?(?:quick\s+|full\s+|system\s+)?diagnostics?$",
        tail,
    ) or re.match(
        r"^(?:(?:run|do|give\s+me)\s+)?(?:a\s+)?(?:system\s+(?:check|status|report)|health\s+check|status\s+(?:check|report))$",
        tail,
    ) or re.match(r"^how(?:\s+is|s)\s+everything(?:\s+looking)?$", tail):
        return {"mode": "full"}

    if (
        re.match(r"^(?:test|testing)(?:\s+(?:test|testing)){0,3}$", tail)
        or re.match(r"^(?:test|testing|check)\s+(?:1|one)\s+(?:2|two)(?:\s+(?:3|three))?(?:\s+(?:test|testing))?$", tail)
        or re.match(r"^(?:this\s+is\s+(?:just\s+)?a\s+|just\s+a\s+|doing\s+a\s+|quick\s+|just\s+)?(?:test|testing)$", tail)
        or re.match(
            r"^(?:mic|microphone|sound|voice|audio|clicker)\s+(?:test|check)(?:\s+(?:1|one)\s+(?:2|two)(?:\s+(?:3|three))?)?$",
            tail,
        )
        or re.match(r"^(?:can|do)\s+you\s+hear\s+me$", tail)
        or re.match(r"^(?:are\s+)?you\s+there$", tail)
    ):
        return {"mode": "quick"}

    return None


def run_server(root_dir: Path | None = None, port_override: int | None = None) -> None:
    eff_root = Path(root_dir) if root_dir is not None else default_root_dir()
    logs_root = eff_root / "logs"
    logs_root.mkdir(parents=True, exist_ok=True)
    log_file = logs_root / "server.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.handlers.RotatingFileHandler(
                log_file,
                maxBytes=5 * 1024 * 1024,
                backupCount=5,
                encoding="utf-8",
            ),
            logging.StreamHandler(sys.stdout),
        ],
        force=True,
    )
    logging.getLogger("werkzeug").setLevel(logging.WARNING)
    if _set_current_process_priority("high"):
        logging.info("Process priority set to HIGH_PRIORITY_CLASS")

    def _log_sys_exc(exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            return
        logging.critical("Uncaught exception", exc_info=(exc_type, exc_val, exc_tb))

    def _log_thread_exc(args: Any) -> None:
        logging.critical(
            "Uncaught thread exception in %s",
            getattr(getattr(args, "thread", None), "name", "?"),
            exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
        )

    sys.excepthook = _log_sys_exc
    threading.excepthook = _log_thread_exc

    svc = ArmoryCamService(root_dir=root_dir)
    port = port_override or svc.port
    app = create_app(svc)
    svc.start_background()
    server = make_server("0.0.0.0", port, app, threaded=True)

    def _request_shutdown(signum: int, _frame: Any) -> None:
        logging.info("Received signal %s; shutting down cleanly...", signum)
        threading.Thread(target=server.shutdown, name="http-shutdown", daemon=True).start()

    for sig_name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        sig_obj = getattr(signal, sig_name, None)
        if sig_obj is not None:
            try:
                signal.signal(sig_obj, _request_shutdown)
            except (OSError, ValueError):
                pass

    logging.info("Armory Cam listening on http://0.0.0.0:%d (root=%s, ffmpeg=%s)", port, svc.root, svc.ffmpeg)
    try:
        server.serve_forever()
    finally:
        svc.stop_background()


if __name__ == "__main__":
    p_arg = int(os.environ["ARMORY_CAM_PORT"]) if os.environ.get("ARMORY_CAM_PORT") else None
    run_server(port_override=p_arg)
