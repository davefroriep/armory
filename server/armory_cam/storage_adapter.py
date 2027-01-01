"""Minimal 3-method `StorageAdapter` + `LocalDiskStore` for isolated RackClip sessions.

Intentionally keeps the storage contract to 3 methods (`save_file`, `get_url`, `delete_file`)
so Step 3 (Buddy Phone-Cam Streaming Web Beta) runs isolated inside
`S:\\ArmoryCam\\rackclip_sessions` (never touching Dave's personal `S:\\ArmoryCam\\clips\\`)
and can swap to Cloudflare R2 / S3 later in ~20 lines without changing `RackEngine`.
"""

from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import tempfile
import threading
import time
from typing import Any, BinaryIO, Iterator, Protocol, runtime_checkable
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


class R2Store:
    """Cloudflare R2 / S3 swap seam conforming to the 3-method `StorageAdapter` contract.

    Unenabled by default (`LocalDiskStore` remains active on OptiPlex). Lazily imports `boto3`
    unless a prebuilt `s3_client` is injected (e.g. unit tests). When analyzing remote R2 videos,
    pair with `download_to_temp_file()` so `RackEngine.analyze_clip()` operates on a local temp
    file that is guaranteed to be deleted in `finally:`.
    """

    def __init__(
        self,
        bucket: str,
        account_id: str = "",
        *,
        access_key_id: str | None = None,
        secret_access_key: str | None = None,
        endpoint_url: str | None = None,
        default_expires_sec: int = 3600,
        s3_client: Any = None,
    ) -> None:
        self.bucket = str(bucket or "").strip()
        if not self.bucket:
            raise ValueError("R2Store requires a non-empty bucket name")
        self.account_id = str(account_id or "").strip()
        self.endpoint_url = (
            str(endpoint_url).strip()
            if endpoint_url
            else (f"https://{self.account_id}.r2.cloudflarestorage.com" if self.account_id else "")
        )
        self.default_expires_sec = max(60, int(default_expires_sec))
        if s3_client is not None:
            self._s3 = s3_client
        else:
            if not self.endpoint_url:
                raise ValueError("R2Store requires account_id or endpoint_url when s3_client is not injected")
            try:
                import boto3  # type: ignore[import-not-found]
            except ImportError as exc:
                raise RuntimeError("boto3 is required to instantiate a live R2Store") from exc
            self._s3 = boto3.client(
                "s3",
                endpoint_url=self.endpoint_url,
                aws_access_key_id=access_key_id,
                aws_secret_access_key=secret_access_key,
                region_name="auto",
            )

    def save_file(
        self,
        key: str,
        data: bytes | bytearray | memoryview | Path | str | BinaryIO,
        *,
        content_type: str | None = None,
    ) -> str:
        norm = normalize_storage_key(key)
        extra: dict[str, Any] = {"ContentType": content_type} if content_type else {}
        if isinstance(data, (bytes, bytearray, memoryview)):
            self._s3.put_object(Bucket=self.bucket, Key=norm, Body=bytes(data), **extra)
        elif isinstance(data, (Path, str)):
            src = Path(data)
            if not src.is_file():
                raise FileNotFoundError(f"Source file does not exist: {src}")
            with src.open("rb") as fh:
                self._s3.put_object(Bucket=self.bucket, Key=norm, Body=fh, **extra)
        elif hasattr(data, "read"):
            self._s3.put_object(Bucket=self.bucket, Key=norm, Body=data, **extra)
        else:
            raise TypeError(f"Unsupported data type for save_file: {type(data).__name__}")
        return norm

    def get_url(self, key: str, *, expires_sec: int | None = None) -> str:
        norm = normalize_storage_key(key)
        ttl = max(60, int(expires_sec if expires_sec is not None else self.default_expires_sec))
        return str(
            self._s3.generate_presigned_url(
                "get_object",
                Params={"Bucket": self.bucket, "Key": norm},
                ExpiresIn=ttl,
            )
        )

    def delete_file(self, key: str) -> bool:
        norm = normalize_storage_key(key)
        try:
            self._s3.head_object(Bucket=self.bucket, Key=norm)
        except Exception as exc:
            code = str(getattr(exc, "response", {}).get("Error", {}).get("Code", "") or "")
            status = getattr(exc, "response", {}).get("ResponseMetadata", {}).get("HTTPStatusCode")
            if code in ("404", "NoSuchKey", "NotFound") or status == 404 or isinstance(exc, FileNotFoundError):
                return False
            raise
        self._s3.delete_object(Bucket=self.bucket, Key=norm)
        return True

    @contextmanager
    def download_to_temp_file(self, key: str, *, suffix: str = ".mp4") -> Iterator[Path]:
        """Download remote object to a local temp file for `RackEngine.analyze_clip()`, deleting on exit."""
        norm = normalize_storage_key(key)
        fd, tmp_name = tempfile.mkstemp(prefix="rackclip_r2_", suffix=suffix)
        os.close(fd)
        tmp_path = Path(tmp_name)
        try:
            if hasattr(self._s3, "download_file"):
                self._s3.download_file(self.bucket, norm, str(tmp_path))
            else:
                obj = self._s3.get_object(Bucket=self.bucket, Key=norm)
                body = obj["Body"]
                with tmp_path.open("wb") as fh:
                    shutil.copyfileobj(body, fh, length=1024 * 1024)
            yield tmp_path
        finally:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
