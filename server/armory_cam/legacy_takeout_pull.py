"""Stage 1: Zero-photo-download Google Takeout Drive Range extractor & DCIM importer.

Creates an isolated legacy archive root at ``S:\\ArmoryCam\\legacy\\`` (never touching
live ``S:\\ArmoryCam\\clips\\``):
  - ``raw/dcim/``     Immutable copies of videos from ``J:\\My Drive\\Backups\\DCIM Backup``
  - ``raw/takeout/``  Video + sidecar JSON streams extracted from Drive Takeout ZIPs
  - ``trimmed/<YYYY-MM-DD>/``
  - ``crops/``
  - ``plate_refs/``
  - ``manifest.json`` Atomic checkpointed manifest

Features:
  - Reuses Antigravity's ``gdrive`` OAuth2 token with automatic silent refresh.
  - ``DriveRangeFile(io.RawIOBase)`` supports ZIP64 (> 4 GB) via 8 MB read-ahead HTTP
    ``206 Range`` requests so Python's ``zipfile.ZipFile`` reads only Central Directories
    across ALL Takeout ZIP parts (0 photo bytes downloaded, 0 ``C:\\`` DriveFS cache used).
  - Cross-ZIP sidecar matching handling Google Takeout's ``.supplemental-metadata.json``,
    46-char truncated ``.suppl*.json``, ``.json``, and duplicate ``foo(1).mp4`` names.
  - Filters out Motion Photo micro-clips (matching ``.MP.jpg`` stem or < 3s / < 3 MB)
    and skips ``.VB-01.COVER.mp4`` ONLY when a non-cover boosted MP4 exists.

Usage:
    python server/armory_cam/legacy_takeout_pull.py --check-takeout
    python server/armory_cam/legacy_takeout_pull.py --import-dcim
    python server/armory_cam/legacy_takeout_pull.py --pull-takeout
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import hashlib
import io
import json
import os
import random
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Callable

DEFAULT_LEGACY_ROOT = Path(r"S:\ArmoryCam\legacy")
DEFAULT_DCIM_DIR = Path(r"J:\My Drive\Backups\DCIM Backup")
DEFAULT_TOKEN_PATH = Path(r"C:\Users\davef\.gemini\antigravity\plugin_data\gdrive\token.json")
FFPROBE_CANDIDATES = (
    Path(r"C:\Users\davef\Tools\ffmpeg\bin\ffprobe.exe"),
    Path(r"C:\ffmpeg\bin\ffprobe.exe"),
)

VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".3gp", ".mkv", ".webm"}
RANGE_CHUNK_BYTES = 64 * 1024 * 1024  # 64 MB read-ahead buffer (keeps Range query count low)
RANGE_PACE_SEC = 1.0  # Caps Drive API query rate safely under shared RPM quota
DRIVE_API_BASE = "https://www.googleapis.com/drive/v3"
OAUTH_TOKEN_URL = "https://oauth2.googleapis.com/token"

_PXL_RE = re.compile(r"(?:PXL|VID|IMG)_(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})(\d{2})", re.IGNORECASE)
_DUP_SUFFIX_RE = re.compile(r"^(.+?)(\(\d+\))(\.[^.]+)$")
_VB_COVER_RE = re.compile(r"^(.+?)\.VB-\d+\.COVER(\.[^.]+)$", re.IGNORECASE)

_MANIFEST_LOCK = threading.Lock()


def ensure_legacy_dirs(root: Path = DEFAULT_LEGACY_ROOT) -> dict[str, Path]:
    dirs = {
        "root": root,
        "raw_dcim": root / "raw" / "dcim",
        "raw_takeout": root / "raw" / "takeout",
        "trimmed": root / "trimmed",
        "crops": root / "crops",
        "plate_refs": root / "plate_refs",
    }
    for p in dirs.values():
        p.mkdir(parents=True, exist_ok=True)
    return dirs


def manifest_path(root: Path = DEFAULT_LEGACY_ROOT) -> Path:
    return root / "manifest.json"


def load_manifest(root: Path = DEFAULT_LEGACY_ROOT) -> dict[str, Any]:
    mp = manifest_path(root)
    if mp.exists():
        try:
            data = json.loads(mp.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("clips"), dict):
                return data
        except Exception:
            bak = mp.with_suffix(".corrupt.json")
            try:
                shutil.copy2(mp, bak)
            except Exception:
                pass
    return {
        "version": 1,
        "updated_at": _utc_now_iso(),
        "clips": {},
        "skipped_takeout": [],
        "takeout_runs": [],
    }


def _replace_with_retry(src: Path, dst: Path, retries: int = 8) -> None:
    """Retry ``os.replace`` on transient Windows ``PermissionError`` (WinError 32/5)."""
    delays = (0.25, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 4.0)
    last_exc: Exception | None = None
    for attempt in range(retries):
        try:
            os.replace(src, dst)
            return
        except PermissionError as exc:
            last_exc = exc
            if attempt < retries - 1:
                time.sleep(delays[min(attempt, len(delays) - 1)])
    raise last_exc  # type: ignore[misc]


@contextlib.contextmanager
def _manifest_file_lock(root: Path = DEFAULT_LEGACY_ROOT, timeout_sec: float = 30.0):
    """Cross-process exclusive advisory lock guarding ``manifest.json`` updates."""
    root.mkdir(parents=True, exist_ok=True)
    lock_path = root / ".manifest.lock"
    f = open(lock_path, "a+b")
    locked = False
    try:
        f.seek(0, os.SEEK_END)
        if f.tell() == 0:
            f.write(b"0")
            f.flush()
        deadline = time.monotonic() + max(0.5, timeout_sec)
        delay = 0.05
        while True:
            try:
                f.seek(0)
                if os.name == "nt":
                    import msvcrt  # type: ignore

                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl  # type: ignore

                    fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
                break
            except (OSError, BlockingIOError):
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"Timed out waiting for manifest lock: {lock_path}")
                time.sleep(delay)
                delay = min(0.25, delay * 1.5)
        yield
    finally:
        if locked:
            try:
                f.seek(0)
                if os.name == "nt":
                    import msvcrt  # type: ignore

                    msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl  # type: ignore

                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        f.close()


def _write_manifest_file(doc: dict[str, Any], root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    doc["updated_at"] = _utc_now_iso()
    mp = manifest_path(root)
    tmp = mp.with_name(f".manifest.{os.getpid()}.{threading.get_ident()}.tmp")
    payload = json.dumps(doc, indent=2, sort_keys=False, ensure_ascii=False)
    tmp.write_text(payload, encoding="utf-8")
    _replace_with_retry(tmp, mp)


def save_manifest_atomic(doc: dict[str, Any], root: Path = DEFAULT_LEGACY_ROOT) -> None:
    """Atomically write ``manifest.json`` under thread + cross-process lock."""
    with _MANIFEST_LOCK:
        with _manifest_file_lock(root):
            _write_manifest_file(doc, root)


def update_manifest_atomic(mutator: Callable[[dict[str, Any]], Any], root: Path = DEFAULT_LEGACY_ROOT) -> Any:
    """Read-modify-write ``manifest.json`` safely across threads and processes."""
    with _MANIFEST_LOCK:
        with _manifest_file_lock(root):
            doc = load_manifest(root)
            result = mutator(doc)
            _write_manifest_file(doc, root)
            return result


def _merge_new_clips_into_manifest(
    root: Path,
    new_clips: dict[str, dict[str, Any]],
    *,
    run_rec: dict[str, Any] | None = None,
    skipped_key: str | None = None,
    skipped_items: list[dict[str, Any]] | None = None,
    overwrite_skipped: bool = False,
) -> dict[str, Any]:
    """Insert only brand-new clips into disk ``manifest.json`` without clobbering existing clips."""
    if not new_clips and run_rec is None and not skipped_items:
        return load_manifest(root)

    def _mutate(disk_doc: dict[str, Any]) -> None:
        clips = disk_doc.setdefault("clips", {})
        disk_hashes = {str(v.get("sha256")): k for k, v in clips.items() if isinstance(v, dict) and v.get("sha256")}
        for cid, rec in new_clips.items():
            sha = str(rec.get("sha256") or "")
            if cid in clips or (sha and sha in disk_hashes):
                continue
            clips[cid] = dict(rec)
            if sha:
                disk_hashes[sha] = cid
        if run_rec is not None:
            disk_doc.setdefault("takeout_runs", []).append(run_rec)
        if skipped_key and skipped_items is not None:
            if overwrite_skipped or skipped_key not in disk_doc:
                disk_doc[skipped_key] = skipped_items

    return update_manifest_atomic(lambda d: (_mutate(d), d)[1], root)


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def resolve_ffprobe() -> str | None:
    hit = shutil.which("ffprobe")
    if hit:
        return hit
    for cand in FFPROBE_CANDIDATES:
        if cand.exists():
            return str(cand)
    return None


def sha256_file(path: Path, chunk_size: int = 4 * 1024 * 1024) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            buf = f.read(chunk_size)
            if not buf:
                break
            h.update(buf)
    return h.hexdigest()


def probe_video_metadata(path: Path) -> dict[str, Any]:
    """Read duration, dimensions (rotation-adjusted), fps, and creation_time via ffprobe."""
    out: dict[str, Any] = {
        "duration_sec": 0.0,
        "width": 0,
        "height": 0,
        "fps": 0.0,
        "rotation": 0,
        "creation_time": None,
        "has_audio": False,
    }
    ffprobe = resolve_ffprobe()
    if not ffprobe or not path.exists():
        return out
    cmd = [
        ffprobe,
        "-v", "error",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=20, check=False)
        if res.returncode != 0 or not res.stdout.strip():
            return out
        info = json.loads(res.stdout)
    except Exception:
        return out

    fmt = info.get("format") or {}
    try:
        out["duration_sec"] = round(float(fmt.get("duration") or 0.0), 3)
    except (TypeError, ValueError):
        pass
    fmt_tags = {str(k).lower(): v for k, v in (fmt.get("tags") or {}).items()}
    if fmt_tags.get("creation_time"):
        out["creation_time"] = str(fmt_tags["creation_time"])

    for st in info.get("streams") or []:
        ctype = st.get("codec_type")
        if ctype == "audio":
            out["has_audio"] = True
        elif ctype == "video" and out["width"] == 0:
            w = int(st.get("width") or 0)
            h = int(st.get("height") or 0)
            rot = 0
            tags = {str(k).lower(): v for k, v in (st.get("tags") or {}).items()}
            if tags.get("rotate"):
                try:
                    rot = int(tags["rotate"])
                except (TypeError, ValueError):
                    rot = 0
            for sd in st.get("side_data_list") or []:
                if sd.get("rotation") is not None:
                    try:
                        rot = int(sd["rotation"])
                    except (TypeError, ValueError):
                        pass
            if not out["creation_time"] and tags.get("creation_time"):
                out["creation_time"] = str(tags["creation_time"])
            if abs(rot) % 180 == 90:
                w, h = h, w
            out["width"] = w
            out["height"] = h
            out["rotation"] = rot
            rfr = str(st.get("r_frame_rate") or st.get("avg_frame_rate") or "0/1")
            if "/" in rfr:
                num, den = rfr.split("/", 1)
                try:
                    if float(den) > 0:
                        out["fps"] = round(float(num) / float(den), 3)
                except (TypeError, ValueError):
                    pass
    return out


def _parse_iso_to_epoch_ms(val: str | None) -> int | None:
    if not val:
        return None
    s = str(val).strip()
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        parsed = dt.datetime.fromisoformat(s)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return int(parsed.timestamp() * 1000)
    except Exception:
        return None


def _parse_filename_epoch_ms(file_name: str) -> int | None:
    m = _PXL_RE.search(file_name)
    if not m:
        return None
    y, mo, d, hh, mm, ss = (int(g) for g in m.groups())
    try:
        # Pixel filenames use UTC for PXL_ and local time historically for VID_; treat as UTC if PXL_
        if file_name.upper().startswith("PXL_"):
            parsed = dt.datetime(y, mo, d, hh, mm, ss, tzinfo=dt.timezone.utc)
        else:
            parsed = dt.datetime(y, mo, d, hh, mm, ss).astimezone()
        return int(parsed.timestamp() * 1000)
    except ValueError:
        return None


def _extract_folder_year(rel_path: str | None) -> int | None:
    if not rel_path:
        return None
    m = re.search(r"Photos from (\d{4})", str(rel_path), re.IGNORECASE)
    if m:
        yr = int(m.group(1))
        if 1990 <= yr <= 2100:
            return yr
    return None


def resolve_capture_timestamp(
    file_name: str,
    sidecar_json: dict[str, Any] | None,
    probe_creation_time: str | None,
    file_mtime_sec: float | None = None,
    folder_year: int | None = None,
) -> tuple[int, str, str]:
    """Return ``(epoch_ms, local_date_yyyy_mm_dd, source_label)``.

    Priority:
      1. Google Takeout sidecar ``photoTakenTime.timestamp``
      2. ffprobe container/stream ``creation_time``
      3. ``PXL_YYYYMMDD_HHMMSS`` / ``VID_YYYYMMDD_HHMMSS`` filename regex
      4. Takeout folder year fallback (``Photos from YYYY``)
      5. File modification time
    """
    if isinstance(sidecar_json, dict):
        pt = sidecar_json.get("photoTakenTime") or sidecar_json.get("creationTime")
        if isinstance(pt, dict) and pt.get("timestamp") is not None:
            try:
                ts_ms = int(float(pt["timestamp"]) * 1000)
                if ts_ms > 0:
                    local_date = dt.datetime.fromtimestamp(ts_ms / 1000.0).astimezone().strftime("%Y-%m-%d")
                    return ts_ms, local_date, "sidecar"
            except (TypeError, ValueError):
                pass

    ts_ms = _parse_iso_to_epoch_ms(probe_creation_time)
    if ts_ms and ts_ms > 0:
        local_date = dt.datetime.fromtimestamp(ts_ms / 1000.0).astimezone().strftime("%Y-%m-%d")
        return ts_ms, local_date, "ffprobe"

    ts_ms = _parse_filename_epoch_ms(file_name)
    if ts_ms and ts_ms > 0:
        local_date = dt.datetime.fromtimestamp(ts_ms / 1000.0).astimezone().strftime("%Y-%m-%d")
        return ts_ms, local_date, "filename"

    if folder_year and 1990 <= int(folder_year) <= 2100:
        parsed = dt.datetime(int(folder_year), 1, 1, 12, 0, 0, tzinfo=dt.timezone.utc)
        return int(parsed.timestamp() * 1000), f"{int(folder_year):04d}-01-01", "folder_year"

    mt = float(file_mtime_sec) if file_mtime_sec is not None else time.time()
    ts_ms = int(mt * 1000)
    local_date = dt.datetime.fromtimestamp(mt).astimezone().strftime("%Y-%m-%d")
    return ts_ms, local_date, "mtime"


# ---------------------------------------------------------------------------
# Google Takeout cross-ZIP sidecar matching & Motion Photo / VB Cover filtering
# ---------------------------------------------------------------------------

def _norm_zip_rel(name: str) -> str:
    return name.replace("\\", "/").lstrip("/")


def is_video_entry(entry_name: str) -> bool:
    p = Path(entry_name)
    return p.suffix.lower() in VIDEO_EXTS and not p.name.startswith(".")


def is_json_entry(entry_name: str) -> bool:
    return entry_name.lower().endswith(".json") and not Path(entry_name).name.startswith(".")


def match_sidecar_entry(video_rel: str, json_entries_by_dir: dict[str, list[str]]) -> str | None:
    """Match a Google Takeout video path to its JSON sidecar across all ZIP parts.

    Handles:
      - ``foo.mp4.supplemental-metadata.json`` (2024+ Google Takeout)
      - ``foo.mp4.json`` (legacy Takeout)
      - 46-51 char truncated ``foo.mp4.supplemental-metad.json`` / ``foo.mp4.suppl.json``
      - Duplicate numbered files: ``foo(1).mp4`` -> ``foo.mp4.supplemental-metadata(1).json``
        or ``foo.mp4(1).json``
    """
    norm = _norm_zip_rel(video_rel)
    if "/" in norm:
        parent, fname = norm.rsplit("/", 1)
    else:
        parent, fname = "", norm
    candidates = json_entries_by_dir.get(parent, [])
    if not candidates:
        return None

    low_map = {Path(c).name.lower(): c for c in candidates}
    fn_low = fname.lower()

    # 1. Exact standard names
    for exact in (
        f"{fn_low}.supplemental-metadata.json",
        f"{fn_low}.json",
    ):
        if exact in low_map:
            return low_map[exact]

    # 2. Duplicate numbered pattern: foo(1).mp4 -> foo.mp4.*(1).json
    dup_m = _DUP_SUFFIX_RE.match(fn_low)
    if dup_m:
        base, dup_tok, ext = dup_m.group(1), dup_m.group(2), dup_m.group(3)
        orig_name = f"{base}{ext}"
        for exact_dup in (
            f"{orig_name}.supplemental-metadata{dup_tok}.json",
            f"{orig_name}{dup_tok}.json",
            f"{orig_name}.supp{dup_tok}.json",
        ):
            if exact_dup in low_map:
                return low_map[exact_dup]
        for c_low, c_full in low_map.items():
            if c_low.startswith(f"{orig_name}.") and dup_tok in c_low and c_low.endswith(".json"):
                return c_full
            if c_low.startswith(f"{orig_name}{dup_tok}") and c_low.endswith(".json"):
                return c_full

    # 3. 46-char truncated supplemental-metadata sidecars
    for c_low, c_full in low_map.items():
        if not c_low.endswith(".json"):
            continue
        if c_low.startswith(f"{fn_low}.sup"):
            return c_full
        # Truncated video filename itself + .supplemental-metadata.json (Takeout ~46-51 char cap)
        stem_no_json = c_low[:-5]
        if ".supplemental" in stem_no_json:
            prefix = stem_no_json.split(".supplemental", 1)[0]
        elif ".supp" in stem_no_json:
            prefix = stem_no_json.split(".supp", 1)[0]
        elif ".sup" in stem_no_json:
            prefix = stem_no_json.split(".sup", 1)[0]
        else:
            prefix = ""
        if prefix and len(prefix) >= 20 and fn_low.startswith(prefix):
            return c_full

    return None


def filter_video_candidates(entries: list[dict[str, Any]], all_non_video_stems: set[str]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Filter Motion Photo micro-clips & redundant ``.VB-01.COVER.mp4`` files.

    Each item in ``entries`` has ``name`` (basename), ``rel_path``, ``size``.
    Returns ``(kept, skipped)``. Never drops a ``.VB-01.COVER.mp4`` unless a matching
    non-cover boosted video exists in the same batch.
    """
    non_cover_bases: set[str] = set()
    for e in entries:
        nm = str(e["name"])
        if not _VB_COVER_RE.match(nm):
            p = Path(nm)
            stem_low = p.stem.lower()
            # Match either exact stem or VB-02/VB-01 boosted sibling stem (e.g. PXL_...VB-01.MAIN.mp4)
            non_cover_bases.add(stem_low)
            vb_split = re.split(r"\.vb-\d+", stem_low, maxsplit=1)[0]
            if vb_split:
                non_cover_bases.add(vb_split)

    kept: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for e in entries:
        nm = str(e["name"])
        stem_low = Path(nm).stem.lower()
        size = int(e.get("size") or 0)

        # Motion Photo companion micro-clip: matches a .MP.jpg / .MP.HEIC photo stem in Takeout
        mp_photo_key = f"{stem_low}.mp"
        if mp_photo_key in all_non_video_stems and size < 8 * 1024 * 1024:
            skipped.append({**e, "skip_reason": "motion_photo_companion"})
            continue

        # Explicit .MP.mp4 tiny motion photo clip (< 3 MB)
        if stem_low.endswith(".mp") and size < 3 * 1024 * 1024:
            skipped.append({**e, "skip_reason": "motion_photo_mp_ext"})
            continue

        # Video Boost cover duplicate ONLY when boosted non-cover sibling exists
        vb_m = _VB_COVER_RE.match(nm)
        if vb_m:
            base_low = vb_m.group(1).lower()
            if base_low in non_cover_bases:
                skipped.append({**e, "skip_reason": "vb_cover_duplicate"})
                continue
            e = {**e, "is_video_boost_cover": True}

        kept.append(e)
    return kept, skipped


# ---------------------------------------------------------------------------
# Drive OAuth2 Token Auto-Refresh & ZIP64 HTTP 206 Range Reader
# ---------------------------------------------------------------------------

class DriveAuthClient:
    """Thread-safe Google Drive v3 client reusing gdrive plugin OAuth2 token.json."""

    def __init__(self, token_path: Path = DEFAULT_TOKEN_PATH):
        self.token_path = Path(token_path)
        self._lock = threading.Lock()
        self._data: dict[str, Any] = {}
        self._load()

    def _load(self) -> None:
        if not self.token_path.exists():
            raise FileNotFoundError(f"Drive OAuth token not found at {self.token_path}")
        self._data = json.loads(self.token_path.read_text(encoding="utf-8"))

    def _is_expiring(self) -> bool:
        tok = self._data.get("token") or {}
        if not tok.get("access_token"):
            return True
        exp = tok.get("expiry")
        if not exp:
            return False
        exp_ms = _parse_iso_to_epoch_ms(str(exp))
        if not exp_ms:
            return False
        return (exp_ms / 1000.0) <= (time.time() + 120.0)

    def refresh_token(self, force: bool = False) -> str:
        with self._lock:
            self._load()
            if not force and not self._is_expiring():
                return str(self._data["token"]["access_token"])
            tok = self._data.get("token") or {}
            refresh = tok.get("refresh_token")
            cid = self._data.get("client_id")
            csec = self._data.get("client_secret")
            if not (refresh and cid and csec):
                raise RuntimeError("Drive token.json is missing refresh_token/client_id/client_secret")
            body = urllib.parse.urlencode({
                "client_id": cid,
                "client_secret": csec,
                "refresh_token": refresh,
                "grant_type": "refresh_token",
            }).encode("utf-8")
            req = urllib.request.Request(
                OAUTH_TOKEN_URL,
                data=body,
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=20) as resp:
                new_tok = json.loads(resp.read().decode("utf-8"))
            access = str(new_tok["access_token"])
            expires_in = int(new_tok.get("expires_in") or 3600)
            expiry_iso = dt.datetime.fromtimestamp(time.time() + expires_in, tz=dt.timezone.utc).isoformat().replace("+00:00", "Z")
            tok["access_token"] = access
            tok["expires_in"] = expires_in
            tok["expiry"] = expiry_iso
            self._data["token"] = tok
            self._data["updated_at"] = _utc_now_iso()
            tmp = self.token_path.with_name(f".token.{os.getpid()}.tmp")
            tmp.write_text(json.dumps(self._data, indent=2), encoding="utf-8")
            os.replace(tmp, self.token_path)
            return access

    def request(self, url: str, headers: dict[str, str] | None = None, timeout: int = 60) -> urllib.response.addinfourl:
        tok = self.refresh_token(force=False)
        hdrs = dict(headers or {})
        hdrs["Authorization"] = f"Bearer {tok}"
        req = urllib.request.Request(url, headers=hdrs)
        try:
            return urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            if e.code == 401:
                tok = self.refresh_token(force=True)
                hdrs["Authorization"] = f"Bearer {tok}"
                req2 = urllib.request.Request(url, headers=hdrs)
                return urllib.request.urlopen(req2, timeout=timeout)
            raise

    def list_takeout_zips(self) -> list[dict[str, Any]]:
        """List non-trashed Takeout ZIP files in My Drive/Takeout/ or matching takeout-*.zip."""
        zip_mime = "(mimeType = 'application/zip' or mimeType = 'application/x-zip' or mimeType = 'application/x-zip-compressed')"
        q = urllib.parse.quote(f"{zip_mime} and trashed = false and name contains 'takeout'")
        url = (
            f"{DRIVE_API_BASE}/files?q={q}"
            "&fields=files(id,name,mimeType,size,modifiedTime,parents,md5Checksum)"
            "&orderBy=name&pageSize=100"
        )
        with self.request(url, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        files = [f for f in (data.get("files") or []) if str(f.get("name") or "").lower().endswith(".zip")]
        # Also catch ZIPs sitting inside a folder named Takeout regardless of filename
        fq = urllib.parse.quote("mimeType = 'application/vnd.google-apps.folder' and name = 'Takeout' and trashed = false")
        furl = f"{DRIVE_API_BASE}/files?q={fq}&fields=files(id,name)&pageSize=20"
        seen_ids = {str(f["id"]) for f in files}
        try:
            with self.request(furl, timeout=20) as resp:
                folders = json.loads(resp.read().decode("utf-8")).get("files") or []
            for fld in folders:
                fid = str(fld["id"])
                cq = urllib.parse.quote(f"'{fid}' in parents and {zip_mime} and trashed = false")
                curl = f"{DRIVE_API_BASE}/files?q={cq}&fields=files(id,name,mimeType,size,modifiedTime,parents,md5Checksum)&pageSize=100"
                with self.request(curl, timeout=20) as cresp:
                    for f in json.loads(cresp.read().decode("utf-8")).get("files") or []:
                        if str(f["id"]) not in seen_ids and str(f.get("name") or "").lower().endswith(".zip"):
                            files.append(f)
                            seen_ids.add(str(f["id"]))
        except Exception:
            pass
        files.sort(key=lambda x: str(x.get("name") or ""))
        return files


class DriveRangeFile(io.RawIOBase):
    """Seekable read-only file over Google Drive HTTP 206 Range requests (ZIP64 safe).

    Uses an 8 MB read-ahead buffer so sequential video extraction runs fast while
    central-directory seeks fetch only the exact tail bytes required.
    """

    def __init__(self, drive: DriveAuthClient, file_id: str, total_size: int, chunk_size: int = RANGE_CHUNK_BYTES):
        super().__init__()
        self.drive = drive
        self.file_id = file_id
        self.total_size = int(total_size)
        self.chunk_size = max(64 * 1024, int(chunk_size))
        self._pos = 0
        self._buf_start = -1
        self._buf = b""
        self.range_requests = 0
        self.bytes_fetched = 0

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._pos

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        if whence == io.SEEK_SET:
            target = offset
        elif whence == io.SEEK_CUR:
            target = self._pos + offset
        elif whence == io.SEEK_END:
            target = self.total_size + offset
        else:
            raise ValueError(f"Invalid whence: {whence}")
        if target < 0:
            raise ValueError(f"Negative seek offset: {target}")
        self._pos = min(target, self.total_size)
        return self._pos

    def _fetch_range(self, start: int, end_inclusive: int) -> bytes:
        url = f"{DRIVE_API_BASE}/files/{urllib.parse.quote(self.file_id)}?alt=media"
        backoffs = (10.0, 20.0, 35.0, 60.0, 75.0, 90.0)
        last_exc: Exception | None = None
        last_reason = ""
        for attempt in range(7):
            if self.range_requests > 0:
                time.sleep(RANGE_PACE_SEC)
            try:
                with self.drive.request(url, headers={"Range": f"bytes={start}-{end_inclusive}"}, timeout=180) as resp:
                    data = resp.read()
                self.range_requests += 1
                self.bytes_fetched += len(data)
                return data
            except urllib.error.HTTPError as exc:
                last_exc = exc
                body = ""
                try:
                    body = exc.read().decode("utf-8", errors="replace")[:400]
                except Exception:
                    pass
                low = body.lower()
                last_reason = f"HTTP {exc.code} {body.replace(chr(10), ' ')[:220]}"
                if exc.code == 403 and ("downloadquotaexceeded" in low or "insufficientpermissions" in low):
                    raise RuntimeError(f"Drive Range fatal 403 for bytes {start}-{end_inclusive}: {last_reason}") from exc
                if exc.code not in (403, 429, 500, 502, 503, 504):
                    raise RuntimeError(f"Drive Range HTTP {exc.code} for bytes {start}-{end_inclusive}: {last_reason}") from exc
                if attempt < len(backoffs):
                    wait = backoffs[attempt] + random.uniform(0.2, 1.5)
                    print(f"[DriveRange] retry {attempt + 1}/6 after {wait:.1f}s ({last_reason})", flush=True)
                    time.sleep(wait)
            except Exception as exc:
                last_exc = exc
                last_reason = f"{type(exc).__name__}: {exc}"
                if attempt < len(backoffs):
                    wait = backoffs[attempt] + random.uniform(0.2, 1.5)
                    print(f"[DriveRange] retry {attempt + 1}/6 after {wait:.1f}s ({last_reason})", flush=True)
                    time.sleep(wait)
        raise RuntimeError(f"Drive Range fetch failed for bytes {start}-{end_inclusive}: {last_reason or last_exc}") from last_exc

    def read(self, size: int = -1) -> bytes:
        if self._pos >= self.total_size:
            return b""
        if size is None or size < 0:
            size = self.total_size - self._pos
        end_pos = min(self.total_size, self._pos + int(size))
        out = bytearray()
        while self._pos < end_pos:
            buf_end = self._buf_start + len(self._buf)
            if self._buf_start >= 0 and self._buf_start <= self._pos < buf_end:
                off = self._pos - self._buf_start
                take = min(end_pos - self._pos, len(self._buf) - off)
                out.extend(self._buf[off:off + take])
                self._pos += take
            else:
                req_len = max(self.chunk_size, min(end_pos - self._pos, self.chunk_size))
                # For tiny metadata seeks (<= 256 KB near EOF), fetch exact modest window to keep header scans tiny
                if end_pos - self._pos <= 256 * 1024 and self._pos >= max(0, self.total_size - 2 * 1024 * 1024):
                    req_len = max(64 * 1024, end_pos - self._pos)
                fetch_end = min(self.total_size - 1, self._pos + req_len - 1)
                self._buf_start = self._pos
                self._buf = self._fetch_range(self._pos, fetch_end)
                if not self._buf:
                    break
        return bytes(out)

    def readinto(self, b: Any) -> int:
        data = self.read(len(b))
        n = len(data)
        b[:n] = data
        return n


# ---------------------------------------------------------------------------
# Import / Pull Routines
# ---------------------------------------------------------------------------

def _make_clip_id(source: str, file_name: str, sha256_hex: str) -> str:
    safe_stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", Path(file_name).stem).strip("_")[:36] or "clip"
    return f"{source}_{safe_stem}_{sha256_hex[:8]}"


def _register_video_in_manifest(
    doc: dict[str, Any],
    *,
    source: str,
    raw_path: Path,
    original_name: str,
    sidecar_json: dict[str, Any] | None,
    sha: str,
    existing_hashes: dict[str, str],
    extra: dict[str, Any] | None = None,
) -> tuple[str | None, bool]:
    """Add video to manifest if SHA-256 is not already present. Returns ``(clip_id, added)``."""
    if sha in existing_hashes:
        return existing_hashes[sha], False
    stat = raw_path.stat()
    probe = probe_video_metadata(raw_path)
    ts_ms, local_date, ts_source = resolve_capture_timestamp(
        original_name,
        sidecar_json,
        probe.get("creation_time"),
        stat.st_mtime,
        folder_year=_extract_folder_year((extra or {}).get("takeout_rel")),
    )
    clip_id = _make_clip_id(source, original_name, sha)
    rec: dict[str, Any] = {
        "clip_id": clip_id,
        "source": source,
        "original_name": original_name,
        "raw_path": str(raw_path),
        "raw_rel": raw_path.relative_to(DEFAULT_LEGACY_ROOT).as_posix() if str(raw_path).startswith(str(DEFAULT_LEGACY_ROOT)) else str(raw_path),
        "sha256": sha,
        "bytes": stat.st_size,
        "captured_ms": ts_ms,
        "date": local_date,
        "timestamp_source": ts_source,
        "duration_sec": probe["duration_sec"],
        "width": probe["width"],
        "height": probe["height"],
        "fps": probe["fps"],
        "rotation": probe["rotation"],
        "has_audio": probe["has_audio"],
        "stage2_status": "pending",
        "stage3_status": "pending",
        "review_status": "pending",
        "is_lift": None,
        "venue": "unknown",
    }
    if sidecar_json:
        rec["sidecar_title"] = sidecar_json.get("title")
        if isinstance(sidecar_json.get("geoData"), dict):
            gd = sidecar_json["geoData"]
            if gd.get("latitude") or gd.get("longitude"):
                rec["geo"] = {"lat": gd.get("latitude"), "lon": gd.get("longitude")}
    if extra:
        rec.update(extra)
    doc["clips"][clip_id] = rec
    existing_hashes[sha] = clip_id
    return clip_id, True


def import_dcim_backup(
    dcim_dir: Path = DEFAULT_DCIM_DIR,
    root: Path = DEFAULT_LEGACY_ROOT,
    progress_cb: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    dirs = ensure_legacy_dirs(root)
    doc = load_manifest(root)
    existing_hashes = {str(v.get("sha256")): k for k, v in doc["clips"].items() if v.get("sha256")}

    if not dcim_dir.exists():
        raise FileNotFoundError(f"DCIM Backup folder not found: {dcim_dir}")

    all_files = sorted([p for p in dcim_dir.iterdir() if p.is_file()])
    mp_stems = {p.stem.lower() for p in all_files if p.suffix.lower() in {".jpg", ".jpeg", ".heic", ".png"}}
    video_files = [p for p in all_files if p.suffix.lower() in VIDEO_EXTS]

    entries = [{"name": p.name, "rel_path": p.name, "size": p.stat().st_size, "src_path": p} for p in video_files]
    kept, skipped = filter_video_candidates(entries, mp_stems)

    added = 0
    deduped = 0
    pending_new_clips: dict[str, dict[str, Any]] = {}
    for idx, item in enumerate(kept, 1):
        src: Path = item["src_path"]
        dst = dirs["raw_dcim"] / src.name
        if not dst.exists() or dst.stat().st_size != src.stat().st_size:
            shutil.copy2(src, dst)
        sha = sha256_file(dst)
        extra = {}
        if item.get("is_video_boost_cover"):
            extra["is_video_boost_cover"] = True
        clip_id, is_new = _register_video_in_manifest(
            doc,
            source="dcim",
            raw_path=dst,
            original_name=src.name,
            sidecar_json=None,
            sha=sha,
            existing_hashes=existing_hashes,
            extra=extra,
        )
        if is_new:
            added += 1
            pending_new_clips[clip_id] = dict(doc["clips"][clip_id])
            _merge_new_clips_into_manifest(root, pending_new_clips)
            pending_new_clips.clear()
        else:
            deduped += 1
        if progress_cb and (idx == 1 or idx % 10 == 0 or idx == len(kept)):
            progress_cb(f"[DCIM {idx}/{len(kept)}] added={added} deduped={deduped} last={src.name}")

    skipped_list = [{"name": s["name"], "reason": s["skip_reason"]} for s in skipped]
    if skipped_list:
        doc = _merge_new_clips_into_manifest(
            root,
            pending_new_clips,
            skipped_key="skipped_dcim",
            skipped_items=skipped_list,
            overwrite_skipped=False,
        )
    else:
        doc = load_manifest(root)
    summary = {
        "source": str(dcim_dir),
        "found_videos": len(video_files),
        "kept": len(kept),
        "skipped": len(skipped),
        "skipped_items": skipped_list,
        "added": added,
        "deduped": deduped,
        "total_manifest_clips": len(doc["clips"]),
    }
    return summary


def download_zip_resumable(
    drive: DriveAuthClient,
    zmeta: dict[str, Any],
    dst_path: Path,
    progress_cb: Callable[[str], None] | None = None,
) -> Path:
    """Download a full Drive Takeout ZIP via a single streaming GET (resumable via Range)."""
    expected_size = int(zmeta.get("size") or 0)
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    if dst_path.exists() and expected_size > 0 and dst_path.stat().st_size == expected_size:
        if progress_cb:
            progress_cb(f"[ZIP] Already downloaded {dst_path.name} ({expected_size / 1e9:.2f} GB)")
        return dst_path

    part_path = dst_path.with_suffix(dst_path.suffix + ".part")
    url = f"{DRIVE_API_BASE}/files/{urllib.parse.quote(str(zmeta['id']))}?alt=media"
    backoffs = (10.0, 20.0, 35.0, 60.0, 75.0, 90.0)
    t0 = time.time()
    bytes_this_run = 0
    last_log_bytes = 0

    for attempt in range(7):
        cur_size = part_path.stat().st_size if part_path.exists() else 0
        if expected_size > 0 and cur_size > expected_size:
            part_path.unlink(missing_ok=True)
            cur_size = 0
        if expected_size > 0 and cur_size == expected_size:
            _replace_with_retry(part_path, dst_path)
            return dst_path

        hdrs: dict[str, str] = {}
        mode = "wb"
        if cur_size > 0:
            hdrs["Range"] = f"bytes={cur_size}-"
            mode = "ab"
        try:
            with drive.request(url, headers=hdrs, timeout=300) as resp:
                status = getattr(resp, "status", 200)
                if cur_size > 0 and status == 200:
                    # Server ignored Range and restarted from 0
                    cur_size = 0
                    mode = "wb"
                with part_path.open(mode) as out_f:
                    while True:
                        chunk = resp.read(4 * 1024 * 1024)
                        if not chunk:
                            break
                        out_f.write(chunk)
                        cur_size += len(chunk)
                        bytes_this_run += len(chunk)
                        if progress_cb and (bytes_this_run - last_log_bytes) >= 512 * 1024 * 1024:
                            last_log_bytes = bytes_this_run
                            elapsed = max(0.1, time.time() - t0)
                            mbps = (bytes_this_run / 1e6) / elapsed
                            pct = (cur_size * 100.0 / expected_size) if expected_size > 0 else 0.0
                            progress_cb(
                                f"[ZIP {dst_path.name}] {cur_size / 1e9:.2f}/{expected_size / 1e9:.2f} GB "
                                f"({pct:.1f}%) @ {mbps:.1f} MB/s"
                            )
            if expected_size == 0 or cur_size == expected_size:
                _replace_with_retry(part_path, dst_path)
                if progress_cb:
                    progress_cb(f"[ZIP] Finished {dst_path.name} ({cur_size / 1e9:.2f} GB)")
                return dst_path
            raise RuntimeError(f"Incomplete download for {dst_path.name}: {cur_size}/{expected_size} bytes")
        except urllib.error.HTTPError as exc:
            body = ""
            try:
                body = exc.read().decode("utf-8", errors="replace")[:400]
            except Exception:
                pass
            low = body.lower()
            reason = f"HTTP {exc.code} {body.replace(chr(10), ' ')[:220]}"
            if exc.code == 403 and ("downloadquotaexceeded" in low or "insufficientpermissions" in low):
                raise RuntimeError(f"Fatal Drive 403 downloading {dst_path.name}: {reason}") from exc
            if exc.code not in (403, 429, 500, 502, 503, 504):
                raise RuntimeError(f"Drive download HTTP {exc.code} for {dst_path.name}: {reason}") from exc
            if attempt < len(backoffs):
                wait = backoffs[attempt] + random.uniform(0.2, 1.5)
                if progress_cb:
                    progress_cb(f"[ZIP retry {attempt + 1}/6] {dst_path.name} after {wait:.1f}s ({reason})")
                time.sleep(wait)
            else:
                raise RuntimeError(f"Failed downloading {dst_path.name}: {reason}") from exc
        except Exception as exc:
            if attempt < len(backoffs):
                wait = backoffs[attempt] + random.uniform(0.2, 1.5)
                if progress_cb:
                    progress_cb(f"[ZIP retry {attempt + 1}/6] {dst_path.name} after {wait:.1f}s ({type(exc).__name__}: {exc})")
                time.sleep(wait)
            else:
                raise RuntimeError(f"Failed downloading {dst_path.name}: {exc}") from exc
    raise RuntimeError(f"Exhausted retries downloading {dst_path.name}")


def extract_videos_from_local_zips(
    zip_paths: list[Path],
    root: Path = DEFAULT_LEGACY_ROOT,
    progress_cb: Callable[[str], None] | None = None,
    overwrite_skipped: bool = False,
) -> dict[str, Any]:
    """Extract only new videos + matched cross-ZIP JSON sidecars from local Takeout ZIPs."""
    dirs = ensure_legacy_dirs(root)
    doc = load_manifest(root)
    existing_hashes = {str(v.get("sha256")): k for k, v in doc["clips"].items() if v.get("sha256")}
    existing_rels = {
        str(v.get("takeout_rel"))
        for v in doc["clips"].values()
        if v.get("takeout_rel") and Path(str(v.get("raw_path") or "")).exists()
    }
    existing_name_size = {
        (str(v.get("original_name") or "").lower(), int(v.get("bytes") or 0))
        for v in doc["clips"].values()
        if v.get("original_name") and int(v.get("bytes") or 0) > 0
    }

    open_zips: list[tuple[Path, zipfile.ZipFile]] = []
    video_entries: list[dict[str, Any]] = []
    json_entries_by_dir: dict[str, list[str]] = {}
    json_location: dict[str, tuple[int, str]] = {}
    non_video_stems: set[str] = set()
    try:
        for zidx, zp in enumerate(zip_paths):
            zf = zipfile.ZipFile(zp, mode="r")
            open_zips.append((zp, zf))
            for zi in zf.infolist():
                if zi.is_dir():
                    continue
                rel = _norm_zip_rel(zi.filename)
                if is_json_entry(rel):
                    parent = rel.rsplit("/", 1)[0] if "/" in rel else ""
                    json_entries_by_dir.setdefault(parent, []).append(rel)
                    json_location[rel] = (zidx, zi.filename)
                elif is_video_entry(rel):
                    video_entries.append({
                        "zidx": zidx,
                        "zip_name": zp.name,
                        "zip_entry": zi.filename,
                        "rel_path": rel,
                        "name": Path(rel).name,
                        "size": zi.file_size,
                    })
                else:
                    non_video_stems.add(Path(rel).stem.lower())

        kept, skipped = filter_video_candidates(video_entries, non_video_stems)
        todo_kept: list[dict[str, Any]] = []
        resumed_skipped = 0
        for item in kept:
            rel_p = str(item["rel_path"])
            key_ns = (str(item["name"]).lower(), int(item["size"]))
            if rel_p in existing_rels or key_ns in existing_name_size:
                resumed_skipped += 1
            else:
                todo_kept.append(item)

        if progress_cb:
            progress_cb(
                f"Local extract plan: {len(todo_kept)} new video(s) from {len(zip_paths)} ZIP(s), "
                f"{resumed_skipped} already staged, {len(skipped)} filtered."
            )

        added = 0
        deduped = resumed_skipped
        extracted_bytes = 0
        dirty_since_save = 0
        pending_new_clips: dict[str, dict[str, Any]] = {}
        try:
            for idx, item in enumerate(todo_kept, 1):
                zidx = int(item["zidx"])
                _, zf = open_zips[zidx]
                orig_name = str(item["name"])
                rel_path = str(item["rel_path"])

                sc_rel = match_sidecar_entry(rel_path, json_entries_by_dir)
                sc_bytes: bytes | None = None
                sc_json: dict[str, Any] | None = None
                if sc_rel and sc_rel in json_location:
                    sc_zidx, sc_raw_entry = json_location[sc_rel]
                    try:
                        sc_bytes = open_zips[sc_zidx][1].read(sc_raw_entry)
                        sc_json = json.loads(sc_bytes.decode("utf-8", errors="replace"))
                    except Exception:
                        sc_json = None

                safe_sub = hashlib.sha1(rel_path.encode("utf-8")).hexdigest()[:6]
                dst = dirs["raw_takeout"] / orig_name
                if dst.exists() and dst.stat().st_size != int(item["size"]):
                    dst = dirs["raw_takeout"] / f"{dst.stem}_{safe_sub}{dst.suffix}"

                h = hashlib.sha256()
                tmp_dst = dst.with_suffix(dst.suffix + ".part")
                with zf.open(item["zip_entry"], "r") as src_f, tmp_dst.open("wb") as out_f:
                    while True:
                        chunk = src_f.read(4 * 1024 * 1024)
                        if not chunk:
                            break
                        out_f.write(chunk)
                        h.update(chunk)
                        extracted_bytes += len(chunk)
                sha = h.hexdigest()

                if sha in existing_hashes:
                    tmp_dst.unlink(missing_ok=True)
                    deduped += 1
                else:
                    _replace_with_retry(tmp_dst, dst)
                    if sc_bytes:
                        dst.with_name(f"{dst.name}.json").write_bytes(sc_bytes)
                    extra: dict[str, Any] = {
                        "takeout_zip": item["zip_name"],
                        "takeout_rel": rel_path,
                    }
                    if sc_rel:
                        extra["takeout_sidecar_rel"] = sc_rel
                    if item.get("is_video_boost_cover"):
                        extra["is_video_boost_cover"] = True
                    cid, is_new = _register_video_in_manifest(
                        doc,
                        source="takeout",
                        raw_path=dst,
                        original_name=orig_name,
                        sidecar_json=sc_json,
                        sha=sha,
                        existing_hashes=existing_hashes,
                        extra=extra,
                    )
                    if is_new:
                        added += 1
                        dirty_since_save += 1
                        pending_new_clips[cid] = dict(doc["clips"][cid])

                if dirty_since_save >= 25:
                    _merge_new_clips_into_manifest(root, pending_new_clips)
                    pending_new_clips.clear()
                    dirty_since_save = 0

                if progress_cb and (idx == 1 or idx % 25 == 0 or idx == len(todo_kept)):
                    progress_cb(
                        f"[LocalExtract {idx}/{len(todo_kept)}] added={added} deduped={deduped} "
                        f"extracted={extracted_bytes / 1e9:.2f} GB"
                    )
        finally:
            if pending_new_clips:
                _merge_new_clips_into_manifest(root, pending_new_clips)
                pending_new_clips.clear()

        run_rec = {
            "at": _utc_now_iso(),
            "mode": "direct_zip_temp",
            "zips": [{"name": zp.name, "size": zp.stat().st_size} for zp in zip_paths],
            "video_candidates": len(video_entries),
            "kept": len(kept),
            "resumed_skipped": resumed_skipped,
            "skipped": len(skipped),
            "added": added,
            "deduped": deduped,
            "streamed_bytes": extracted_bytes,
        }
        skipped_list = [{"name": s["name"], "rel": s["rel_path"], "reason": s["skip_reason"]} for s in skipped]
        doc = _merge_new_clips_into_manifest(
            root,
            pending_new_clips,
            run_rec=run_rec,
            skipped_key="skipped_takeout",
            skipped_items=skipped_list,
            overwrite_skipped=overwrite_skipped,
        )
        return {"status": "complete", **run_rec, "total_manifest_clips": len(doc["clips"])}
    finally:
        for _, zf in open_zips:
            try:
                zf.close()
            except Exception:
                pass


def pull_takeout_zips(
    root: Path = DEFAULT_LEGACY_ROOT,
    token_path: Path = DEFAULT_TOKEN_PATH,
    trash_zips: bool = False,
    fetch_sidecars: bool = False,
    direct_zip_temp: bool = False,
    progress_cb: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    dirs = ensure_legacy_dirs(root)
    doc = load_manifest(root)
    existing_hashes = {str(v.get("sha256")): k for k, v in doc["clips"].items() if v.get("sha256")}

    drive = DriveAuthClient(token_path)
    zips = drive.list_takeout_zips()
    if not zips:
        return {"status": "waiting_for_takeout", "zips": [], "added": 0, "deduped": 0}

    if direct_zip_temp:
        tmp_dir = root / "tmp_zips"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        local_paths: list[Path] = []
        for zmeta in zips:
            zp = download_zip_resumable(drive, zmeta, tmp_dir / str(zmeta["name"]), progress_cb=progress_cb)
            local_paths.append(zp)
        res = extract_videos_from_local_zips(local_paths, root=root, progress_cb=progress_cb)
        # Clean up temp ZIPs after successful video-only extraction (Drive originals untouched)
        shutil.rmtree(tmp_dir, ignore_errors=True)
        if progress_cb:
            progress_cb(f"Cleaned up temporary ZIP folder {tmp_dir}")
        if trash_zips:
            for zmeta in zips:
                url = f"{DRIVE_API_BASE}/files/{urllib.parse.quote(str(zmeta['id']))}"
                req = urllib.request.Request(
                    url,
                    data=json.dumps({"trashed": True}).encode("utf-8"),
                    headers={"Authorization": f"Bearer {drive.refresh_token()}", "Content-Type": "application/json"},
                    method="PATCH",
                )
                urllib.request.urlopen(req, timeout=20).close()
        return res

    # Open all ZIP parts via HTTP 206 Range and build unified cross-ZIP index
    open_zips: list[tuple[dict[str, Any], DriveRangeFile, zipfile.ZipFile]] = []
    video_entries: list[dict[str, Any]] = []
    json_entries_by_dir: dict[str, list[str]] = {}
    json_location: dict[str, tuple[int, int, str]] = {}
    non_video_stems: set[str] = set()
    total_dir_bytes = 0

    try:
        for zidx, zmeta in enumerate(zips):
            rf = DriveRangeFile(drive, str(zmeta["id"]), int(zmeta.get("size") or 0))
            zf = zipfile.ZipFile(rf, mode="r")
            open_zips.append((zmeta, rf, zf))
            for zi in zf.infolist():
                if zi.is_dir():
                    continue
                rel = _norm_zip_rel(zi.filename)
                if is_json_entry(rel):
                    parent = rel.rsplit("/", 1)[0] if "/" in rel else ""
                    json_entries_by_dir.setdefault(parent, []).append(rel)
                    json_location[rel] = (zidx, int(zi.header_offset), zi.filename)
                elif is_video_entry(rel):
                    video_entries.append({
                        "zidx": zidx,
                        "header_offset": int(zi.header_offset),
                        "zip_name": zmeta["name"],
                        "zip_entry": zi.filename,
                        "rel_path": rel,
                        "name": Path(rel).name,
                        "size": zi.file_size,
                    })
                else:
                    non_video_stems.add(Path(rel).stem.lower())
            total_dir_bytes += rf.bytes_fetched

        if progress_cb:
            progress_cb(
                f"Indexed {len(zips)} Takeout ZIP(s) using {total_dir_bytes / 1024:.1f} KB "
                f"(found {len(video_entries)} video candidates, 0 photo bytes fetched)"
            )

        kept, skipped = filter_video_candidates(video_entries, non_video_stems)

        # Build instant resume sets so already-extracted videos issue 0 Drive HTTP requests
        existing_rels = {
            str(v.get("takeout_rel"))
            for v in doc["clips"].values()
            if v.get("takeout_rel") and Path(str(v.get("raw_path") or "")).exists()
        }
        existing_name_size = {
            (str(v.get("original_name") or "").lower(), int(v.get("bytes") or 0))
            for v in doc["clips"].values()
            if v.get("original_name") and int(v.get("bytes") or 0) > 0
        }

        todo_kept: list[dict[str, Any]] = []
        resumed_skipped = 0
        for item in kept:
            rel_p = str(item["rel_path"])
            key_ns = (str(item["name"]).lower(), int(item["size"]))
            if rel_p in existing_rels or key_ns in existing_name_size:
                resumed_skipped += 1
            else:
                todo_kept.append(item)

        # Sort strictly forward by (zidx, header_offset) so Range buffers stream linearly
        todo_kept.sort(key=lambda e: (int(e["zidx"]), int(e.get("header_offset") or 0)))
        if progress_cb:
            todo_gb = sum(int(e["size"]) for e in todo_kept) / 1e9
            progress_cb(
                f"Resume plan: {len(todo_kept)} video(s) to stream ({todo_gb:.2f} GB), "
                f"{resumed_skipped} already on disk/manifest (0 HTTP calls), {len(skipped)} filtered."
            )

        # Match JSON sidecars strictly in memory (0 Drive HTTP calls) so manifest keeps lazy references.
        # Only perform HTTP sidecar batch reads if explicitly requested (fetch_sidecars=True).
        matched_sidecars: dict[str, str] = {}
        sidecar_jobs: list[tuple[int, int, str, str]] = []
        for item in todo_kept:
            sc_rel = match_sidecar_entry(str(item["rel_path"]), json_entries_by_dir)
            if sc_rel and sc_rel in json_location:
                sc_zidx, sc_off, sc_raw_entry = json_location[sc_rel]
                matched_sidecars[str(item["rel_path"])] = sc_rel
                if fetch_sidecars:
                    sidecar_jobs.append((sc_zidx, sc_off, sc_rel, sc_raw_entry))

        sidecar_cache: dict[str, bytes] = {}
        if fetch_sidecars and sidecar_jobs:
            sidecar_jobs.sort(key=lambda t: (t[0], t[1]))
            sc_readers: dict[int, tuple[DriveRangeFile, zipfile.ZipFile]] = {}
            try:
                seen_sc: set[str] = set()
                for sc_zidx, _sc_off, sc_rel, sc_raw_entry in sidecar_jobs:
                    if sc_rel in seen_sc:
                        continue
                    seen_sc.add(sc_rel)
                    if sc_zidx not in sc_readers:
                        zm = zips[sc_zidx]
                        sc_rf = DriveRangeFile(drive, str(zm["id"]), int(zm.get("size") or 0), chunk_size=256 * 1024)
                        sc_zf = zipfile.ZipFile(sc_rf, mode="r")
                        sc_readers[sc_zidx] = (sc_rf, sc_zf)
                    try:
                        sidecar_cache[sc_rel] = sc_readers[sc_zidx][1].read(sc_raw_entry)
                    except Exception:
                        pass
            finally:
                for sc_rf, sc_zf in sc_readers.values():
                    try:
                        sc_zf.close()
                    except Exception:
                        pass
                    try:
                        sc_rf.close()
                    except Exception:
                        pass
            if progress_cb:
                progress_cb(f"Cached {len(sidecar_cache)} JSON sidecar(s) before sequential video sweep.")
        elif progress_cb:
            progress_cb(
                f"Matched {len(matched_sidecars)} JSON sidecar ref(s) in memory (0 extra Drive calls; "
                "using ffprobe/filename/folder_year timestamps during sweep)."
            )

        added = 0
        deduped = resumed_skipped
        extracted_bytes = 0
        dirty_since_save = 0
        pending_new_clips: dict[str, dict[str, Any]] = {}

        try:
            for idx, item in enumerate(todo_kept, 1):
                zidx = int(item["zidx"])
                _, _, zf = open_zips[zidx]
                orig_name = str(item["name"])
                rel_path = str(item["rel_path"])

                sc_rel = matched_sidecars.get(rel_path)
                sc_bytes = sidecar_cache.get(sc_rel) if sc_rel else None
                sc_json: dict[str, Any] | None = None
                if sc_bytes:
                    try:
                        sc_json = json.loads(sc_bytes.decode("utf-8", errors="replace"))
                    except Exception:
                        sc_json = None

                # Preserve uniqueness if two different Takeout folders have the same filename
                safe_sub = hashlib.sha1(rel_path.encode("utf-8")).hexdigest()[:6]
                dst = dirs["raw_takeout"] / orig_name
                if dst.exists() and dst.stat().st_size != int(item["size"]):
                    dst = dirs["raw_takeout"] / f"{dst.stem}_{safe_sub}{dst.suffix}"

                h = hashlib.sha256()
                tmp_dst = dst.with_suffix(dst.suffix + ".part")
                with zf.open(item["zip_entry"], "r") as src_f, tmp_dst.open("wb") as out_f:
                    while True:
                        chunk = src_f.read(4 * 1024 * 1024)
                        if not chunk:
                            break
                        out_f.write(chunk)
                        h.update(chunk)
                        extracted_bytes += len(chunk)
                sha = h.hexdigest()

                if sha in existing_hashes:
                    tmp_dst.unlink(missing_ok=True)
                    deduped += 1
                else:
                    _replace_with_retry(tmp_dst, dst)
                    if sc_bytes:
                        sc_out = dst.with_name(f"{dst.name}.json")
                        sc_out.write_bytes(sc_bytes)
                    extra: dict[str, Any] = {
                        "takeout_zip": item["zip_name"],
                        "takeout_rel": rel_path,
                    }
                    if sc_rel and sc_rel in json_location:
                        sc_zidx_ref = json_location[sc_rel][0]
                        extra["takeout_sidecar_rel"] = sc_rel
                        extra["takeout_sidecar_zip_id"] = str(zips[sc_zidx_ref]["id"])
                    if item.get("is_video_boost_cover"):
                        extra["is_video_boost_cover"] = True
                    cid, is_new = _register_video_in_manifest(
                        doc,
                        source="takeout",
                        raw_path=dst,
                        original_name=orig_name,
                        sidecar_json=sc_json,
                        sha=sha,
                        existing_hashes=existing_hashes,
                        extra=extra,
                    )
                    if is_new:
                        added += 1
                        dirty_since_save += 1
                        pending_new_clips[cid] = dict(doc["clips"][cid])

                if dirty_since_save >= 10:
                    _merge_new_clips_into_manifest(root, pending_new_clips)
                    pending_new_clips.clear()
                    dirty_since_save = 0

                if progress_cb and (idx == 1 or idx % 10 == 0 or idx == len(todo_kept)):
                    progress_cb(
                        f"[Takeout {idx}/{len(todo_kept)}] added={added} deduped={deduped} "
                        f"streamed={extracted_bytes / 1e9:.2f} GB"
                    )
        finally:
            if pending_new_clips:
                _merge_new_clips_into_manifest(root, pending_new_clips)
                pending_new_clips.clear()

        run_rec = {
            "at": _utc_now_iso(),
            "zips": [{"id": z["id"], "name": z["name"], "size": int(z.get("size") or 0)} for z in zips],
            "video_candidates": len(video_entries),
            "kept": len(kept),
            "resumed_skipped": resumed_skipped,
            "skipped": len(skipped),
            "added": added,
            "deduped": deduped,
            "index_bytes": total_dir_bytes,
            "streamed_bytes": extracted_bytes,
        }
        skipped_list = [{"name": s["name"], "rel": s["rel_path"], "reason": s["skip_reason"]} for s in skipped]
        doc = _merge_new_clips_into_manifest(
            root,
            pending_new_clips,
            run_rec=run_rec,
            skipped_key="skipped_takeout",
            skipped_items=skipped_list,
            overwrite_skipped=overwrite_skipped,
        )

        if trash_zips:
            for zmeta in zips:
                url = f"{DRIVE_API_BASE}/files/{urllib.parse.quote(str(zmeta['id']))}"
                req = urllib.request.Request(
                    url,
                    data=json.dumps({"trashed": True}).encode("utf-8"),
                    headers={
                        "Authorization": f"Bearer {drive.refresh_token()}",
                        "Content-Type": "application/json",
                    },
                    method="PATCH",
                )
                urllib.request.urlopen(req, timeout=20).close()

        return {"status": "complete", **run_rec, "total_manifest_clips": len(doc["clips"])}
    finally:
        for _, rf, zf in open_zips:
            try:
                zf.close()
            except Exception:
                pass
            try:
                rf.close()
            except Exception:
                pass


def main() -> int:
    ap = argparse.ArgumentParser(description="Stage 1 Legacy Video Archive Importer & Drive Range Takeout Puller")
    ap.add_argument("--root", type=Path, default=DEFAULT_LEGACY_ROOT)
    ap.add_argument("--token-path", type=Path, default=DEFAULT_TOKEN_PATH)
    ap.add_argument("--check-takeout", action="store_true", help="List available Takeout ZIPs in Google Drive")
    ap.add_argument("--pull-takeout", action="store_true", help="Stream only videos+sidecars from Drive Takeout ZIPs")
    ap.add_argument("--direct-zip-temp", action="store_true", help="Download full Takeout ZIPs to tmp_zips/, extract videos locally, then delete tmp_zips/")
    ap.add_argument("--trash-zips", action="store_true", help="Move Drive Takeout ZIPs to Trash after pull (default OFF)")
    ap.add_argument("--import-dcim", nargs="?", const=str(DEFAULT_DCIM_DIR), default=None, help="Import videos from DCIM Backup")
    args = ap.parse_args()

    ensure_legacy_dirs(args.root)
    if args.check_takeout:
        drive = DriveAuthClient(args.token_path)
        zips = drive.list_takeout_zips()
        print(json.dumps({"status": "ready" if zips else "waiting", "count": len(zips), "zips": zips}, indent=2))
    if args.import_dcim is not None:
        res = import_dcim_backup(Path(args.import_dcim), args.root, progress_cb=lambda m: print(m, flush=True))
        print(json.dumps(res, indent=2))
    if args.pull_takeout:
        res = pull_takeout_zips(
            args.root,
            args.token_path,
            trash_zips=args.trash_zips,
            direct_zip_temp=args.direct_zip_temp,
            progress_cb=lambda m: print(m, flush=True),
        )
        print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
