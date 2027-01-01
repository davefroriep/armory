"""Minimal 3-method `StorageAdapter` + `LocalDiskStore` for isolated RackClip sessions.

Intentionally keeps the storage contract to 3 methods (`save_file`, `get_url`, `delete_file`)
so Step 3 (Buddy Phone-Cam Streaming Web Beta) runs isolated inside
`S:\\ArmoryCam\\rackclip_sessions` (never touching Dave's personal `S:\\ArmoryCam\\clips\\`)
and can swap to Cloudflare R2 / S3 later in ~20 lines without changing `RackEngine`.
"""

from __future__ import annotations

import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import tempfile
import threading
import time
from typing import Any, BinaryIO, Protocol, runtime_checkable
from urllib.parse import quote

DEFAULT_RACKCLIP_SESSIONS_ROOT = Path(
    os.environ.get("RACKCLIP_SESSIONS_ROOT", r"S:\ArmoryCam\rackclip_sessions")
)
DEFAULT_RACKCLIP_URL_PREFIX = "/api/clips/rackengine/files"

_DRIVE_PREFIX_RE = re.compile(r"^[A-Za-z]:")
_WIN_RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)

_ROOT_LOCKS_GUARD = threading.Lock()
_ROOT_LOCKS: dict[str, threading.RLock] = {}


def _strip_win_extended_prefix(path: Path) -> Path:
    """Normalize Windows `\\\\?\\` extended-path prefixes so `resolve()` comparisons stay consistent."""
    if os.name != "nt":
        return path
    s = str(path)
    if s.startswith("\\\\?\\UNC\\"):
        return Path("\\\\" + s[8:])
    if s.startswith("\\\\?\\"):
        return Path(s[4:])
    return path


def _get_root_lock(root_dir: Path) -> threading.RLock:
    """Return a shared reentrant lock per canonical `root_dir` across all `LocalDiskStore` instances."""
    lock_key = os.path.normcase(str(root_dir))
    with _ROOT_LOCKS_GUARD:
        lock = _ROOT_LOCKS.get(lock_key)
        if lock is None:
            lock = threading.RLock()
            _ROOT_LOCKS[lock_key] = lock
        return lock


@runtime_checkable
class StorageAdapter(Protocol):
    """Minimal 3-method object storage contract (LocalDiskStore now, Cloudflare R2 later)."""

    def save_file(
        self,
        key: str,
        data: bytes | bytearray | memoryview | Path | str | BinaryIO,
        *,
        content_type: str | None = None,
    ) -> str:
        """Persist `data` under normalized relative object `key` and return the normalized key."""
        ...

    def get_url(self, key: str, *, expires_sec: int | None = None) -> str:
        """Return a retrievable HTTP/HTTPS URL (or relative route) for `key`."""
        ...

    def delete_file(self, key: str) -> bool:
        """Delete object at `key`. Return True if deleted, False if already absent."""
        ...


def normalize_storage_key(key: str) -> str:
    """Validate and normalize a relative POSIX object key, rejecting path traversal."""
    raw = str(key or "").strip()
    if not raw or "\x00" in raw:
        raise ValueError("Storage key must be a non-empty relative path without null bytes")
    if raw.startswith(("/", "\\")) or _DRIVE_PREFIX_RE.match(raw):
        raise ValueError(f"Absolute storage keys are not allowed: {raw!r}")
    norm = raw.replace("\\", "/")
    parts = [p for p in norm.split("/") if p]
    if not parts:
        raise ValueError("Storage key must contain at least one path segment")
    for seg in parts:
        if (
            seg in (".", "..")
            or ":" in seg
            or seg.endswith((".", " "))
            or seg.split(".", 1)[0].upper() in _WIN_RESERVED_NAMES
        ):
            raise ValueError(f"Unsafe path segment in storage key: {raw!r}")
    return PurePosixPath(*parts).as_posix()


class LocalDiskStore:
    """Local filesystem implementation of `StorageAdapter` rooted at `S:\\ArmoryCam\\rackclip_sessions`."""

    def __init__(
        self,
        root_dir: str | Path = DEFAULT_RACKCLIP_SESSIONS_ROOT,
        *,
        url_prefix: str = DEFAULT_RACKCLIP_URL_PREFIX,
        create_root: bool = True,
    ) -> None:
        self.root_dir = _strip_win_extended_prefix(Path(root_dir).resolve())
        self.url_prefix = str(url_prefix or DEFAULT_RACKCLIP_URL_PREFIX).rstrip("/")
        self._lock = _get_root_lock(self.root_dir)
        if create_root:
            with self._lock:
                self.root_dir.mkdir(parents=True, exist_ok=True)

    def resolve_local_path(self, key: str) -> Path:
        """Resolve validated relative `key` to an absolute local path strictly under `root_dir`."""
        norm = normalize_storage_key(key)
        dest = _strip_win_extended_prefix((self.root_dir / Path(*norm.split("/"))).resolve())
        if not dest.is_relative_to(self.root_dir):
            raise ValueError(f"Storage key escapes root directory: {key!r}")
        return dest

    def save_file(
        self,
        key: str,
        data: bytes | bytearray | memoryview | Path | str | BinaryIO,
        *,
        content_type: str | None = None,
    ) -> str:
        norm = normalize_storage_key(key)
        with self._lock:
            dest = self.resolve_local_path(norm)
            dest.parent.mkdir(parents=True, exist_ok=True)

            fd, tmp_name = tempfile.mkstemp(prefix=f".{dest.name}.", suffix=".tmp", dir=str(dest.parent))
            tmp_path = Path(tmp_name)
            try:
                if isinstance(data, (bytes, bytearray, memoryview)):
                    with os.fdopen(fd, "wb") as fh:
                        fh.write(data)
                elif isinstance(data, (Path, str)):
                    os.close(fd)
                    src = Path(data)
                    if not src.is_file():
                        raise FileNotFoundError(f"Source file does not exist: {src}")
                    shutil.copyfile(src, tmp_path)
                elif hasattr(data, "read"):
                    with os.fdopen(fd, "wb") as fh:
                        shutil.copyfileobj(data, fh, length=1024 * 1024)
                else:
                    os.close(fd)
                    raise TypeError(f"Unsupported data type for save_file: {type(data).__name__}")
                for attempt in range(6):
                    try:
                        os.replace(tmp_path, dest)
                        break
                    except PermissionError:
                        if attempt >= 5:
                            raise
                        time.sleep(0.01 * (attempt + 1))
            except Exception:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
                raise
        return norm

    def get_url(self, key: str, *, expires_sec: int | None = None) -> str:
        norm = normalize_storage_key(key)
        encoded = "/".join(quote(seg, safe="") for seg in norm.split("/"))
        return f"{self.url_prefix}/{encoded}"

    def delete_file(self, key: str) -> bool:
        with self._lock:
            dest = self.resolve_local_path(key)
            if not dest.exists():
                return False
            if dest.is_dir():
                raise IsADirectoryError(f"Refusing to delete directory via delete_file: {key!r}")
            try:
                dest.unlink()
            except FileNotFoundError:
                return False
            parent = dest.parent
            while parent != self.root_dir and parent.is_relative_to(self.root_dir):
                try:
                    parent.rmdir()
                except OSError:
                    break
                parent = parent.parent
            return True


def save_json_object(store: StorageAdapter, key: str, doc: dict[str, Any]) -> str:
    """Serialize `doc` as strict RFC-8259 UTF-8 JSON and persist via `StorageAdapter.save_file`."""
    raw = (json.dumps(doc, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    return store.save_file(key, raw, content_type="application/json")
