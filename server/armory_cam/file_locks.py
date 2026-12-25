"""Cross-process file locking, Windows atomic file replacement, and OS priority helpers.

Eliminates Windows `[WinError 5]` / `[WinError 32]` replace races and cross-process
read-modify-write clobbers on shared state files (`clips/index.jsonl`, `config.json`,
`active_session.json`, `clicker_state.json`, `workout_state.json`) across all discrete
Armory Fit OptiPlex services and nightly batch workers.
"""

from __future__ import annotations

import ctypes
import json
import os
from pathlib import Path
import random
import threading
import time
from typing import Any, Callable
import uuid

if os.name == "nt":
    import msvcrt
else:
    import fcntl  # type: ignore[import-not-found]


_PROC_LOCKS_GUARD = threading.Lock()
_PROC_LOCKS: dict[str, tuple[threading.RLock, list[Any]]] = {}


def _get_inproc_entry(norm_key: str) -> tuple[threading.RLock, list[Any]]:
    with _PROC_LOCKS_GUARD:
        ent = _PROC_LOCKS.get(norm_key)
        if ent is None:
            ent = (threading.RLock(), [0, None])
            _PROC_LOCKS[norm_key] = ent
        return ent


class InterProcessFileLock:
    """Re-entrant thread-safe AND OS-level cross-process byte lock (`msvcrt.locking` / `flock`).

    Safe to use as a drop-in replacement for `threading.RLock()` (`with lock:`):
    - Threads in the same process serialize on an in-process `RLock` (zero busy-wait).
    - Re-entrant `with lock:` calls on the same thread increment depth without re-locking OS fd.
    - Separate processes serialize via kernel file-handle byte lock (auto-released on crash/kill).
    """

    def __init__(self, lock_path: str | Path, timeout_sec: float = 20.0) -> None:
        self.lock_path = Path(lock_path).resolve()
        self.timeout_sec = max(0.2, float(timeout_sec))
        norm_key = os.path.normcase(str(self.lock_path))
        self._rlock, self._state_box = _get_inproc_entry(norm_key)

    def acquire(self, timeout_sec: float | None = None) -> bool:
        eff_timeout = self.timeout_sec if timeout_sec is None else max(0.05, float(timeout_sec))
        deadline = time.monotonic() + eff_timeout
        if not self._rlock.acquire(timeout=eff_timeout):
            raise TimeoutError(f"Timed out waiting for in-process lock: {self.lock_path}")

        if self._state_box[0] > 0:
            self._state_box[0] += 1
            return True

        fh = None
        try:
            self.lock_path.parent.mkdir(parents=True, exist_ok=True)
            fh = open(self.lock_path, "a+b")
            fh.seek(0, os.SEEK_END)
            if fh.tell() == 0:
                fh.write(b"\x00")
                fh.flush()
            fh.seek(0)

            while True:
                try:
                    if os.name == "nt":
                        fh.seek(0)
                        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"Timed out waiting for cross-process lock: {self.lock_path}")
                    time.sleep(0.006 + random.uniform(0.0, 0.016))

            self._state_box[1] = fh
            self._state_box[0] = 1
            return True
        except BaseException:
            if fh is not None:
                try:
                    fh.close()
                except OSError:
                    pass
            self._rlock.release()
            raise

    def release(self) -> None:
        if self._state_box[0] <= 0:
            self._rlock.release()
            return
        self._state_box[0] -= 1
        if self._state_box[0] == 0:
            fh = self._state_box[1]
            self._state_box[1] = None
            if fh is not None:
                try:
                    if os.name == "nt":
                        fh.seek(0)
                        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                except OSError:
                    pass
                try:
                    fh.close()
                except OSError:
                    pass
        self._rlock.release()

    def __enter__(self) -> InterProcessFileLock:
        self.acquire()
        return self

    def __exit__(self, _exc_type: Any, _exc_val: Any, _exc_tb: Any) -> None:
        self.release()


def clips_index_lock(clips_root: str | Path, timeout_sec: float = 20.0) -> InterProcessFileLock:
    """Canonical cross-process lock guarding `S:\\ArmoryCam\\clips\\index.jsonl`."""
    return InterProcessFileLock(Path(clips_root) / ".index.jsonl.lock", timeout_sec=timeout_sec)


def config_file_lock(root_dir: str | Path, timeout_sec: float = 15.0) -> InterProcessFileLock:
    """Canonical cross-process lock guarding `S:\\ArmoryCam\\config.json`."""
    return InterProcessFileLock(Path(root_dir) / ".config.json.lock", timeout_sec=timeout_sec)


def atomic_replace_with_retry(
    src: str | Path,
    dst: str | Path,
    *,
    retries: int = 12,
    base_delay_sec: float = 0.015,
) -> None:
    """Replace `dst` with `src`, retrying transient Windows `WinError 5` / `WinError 32` share locks."""
    src_p = Path(src)
    dst_p = Path(dst)
    attempts = max(1, int(retries))
    for attempt in range(attempts):
        try:
            os.replace(src_p, dst_p)
            return
        except PermissionError as exc:
            winerr = getattr(exc, "winerror", None)
            if attempt >= attempts - 1 or (os.name == "nt" and winerr not in (None, 5, 32)):
                raise
            time.sleep(base_delay_sec * (1.35 ** min(attempt, 6)) + random.uniform(0.0, 0.010))
        except OSError as exc:
            winerr = getattr(exc, "winerror", None)
            if attempt >= attempts - 1 or winerr not in (5, 32):
                raise
            time.sleep(base_delay_sec * (1.35 ** min(attempt, 6)) + random.uniform(0.0, 0.010))


def atomic_write_bytes(
    dst: str | Path,
    data: bytes,
    *,
    fsync: bool = False,
    retries: int = 12,
) -> None:
    """Write `data` to a unique sibling temp file and atomically replace `dst`."""
    dst_p = Path(dst)
    dst_p.parent.mkdir(parents=True, exist_ok=True)
    tmp_p = dst_p.with_name(f".{dst_p.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        with open(tmp_p, "wb") as fh:
            fh.write(data)
            fh.flush()
            if fsync:
                try:
                    os.fsync(fh.fileno())
                except OSError:
                    pass
        atomic_replace_with_retry(tmp_p, dst_p, retries=retries)
    finally:
        if tmp_p.exists():
            try:
                tmp_p.unlink()
            except OSError:
                pass


def atomic_write_text(
    dst: str | Path,
    text: str,
    *,
    encoding: str = "utf-8",
    fsync: bool = False,
    retries: int = 12,
) -> None:
    """Write UTF-8 `text` to a unique sibling temp file and atomically replace `dst`."""
    atomic_write_bytes(dst, text.encode(encoding), fsync=fsync, retries=retries)


def atomic_write_json(
    dst: str | Path,
    payload: Any,
    *,
    indent: int | None = 2,
    fsync: bool = False,
    retries: int = 12,
) -> None:
    """Serialize `payload` to JSON and atomically replace `dst`."""
    atomic_write_text(dst, json.dumps(payload, indent=indent), fsync=fsync, retries=retries)


def mutate_clips_index_locked(
    clips_root: str | Path,
    mutator_fn: Callable[[list[dict[str, Any]]], tuple[list[dict[str, Any]], Any]],
) -> Any:
    """Atomically read, mutate, and write `clips/index.jsonl` under `clips_index_lock`."""
    c_root = Path(clips_root)
    c_root.mkdir(parents=True, exist_ok=True)
    idx_path = c_root / "index.jsonl"
    with clips_index_lock(c_root):
        rows: list[dict[str, Any]] = []
        raw_unparsed: list[tuple[int, str]] = []
        if idx_path.is_file():
            for ln in idx_path.read_text(encoding="utf-8", errors="replace").splitlines():
                s = ln.strip()
                if not s:
                    continue
                try:
                    obj = json.loads(s)
                    if isinstance(obj, dict):
                        rows.append(obj)
                    else:
                        raw_unparsed.append((len(rows), s))
                except Exception:
                    raw_unparsed.append((len(rows), s))
        new_rows, result = mutator_fn(rows)
        out_lines = [json.dumps(r) for r in new_rows]
        for _, raw_s in raw_unparsed:
            out_lines.append(raw_s)
        content = ("\n".join(out_lines) + "\n") if out_lines else ""
        atomic_write_text(idx_path, content)
        return result


def set_process_priority(level: str = "normal", *, low_io: bool = False) -> bool:
    """Set Windows CPU priority class and optional `IoPriority = Low` for background daemons."""
    if os.name != "nt":
        return False
    classes = {
        "idle": 0x00000040,
        "below_normal": 0x00004000,
        "normal": 0x00000020,
        "above_normal": 0x00008000,
        "high": 0x00000080,
    }
    cls_val = classes.get(str(level or "normal").strip().lower())
    ok = False
    try:
        k32 = ctypes.windll.kernel32
        k32.GetCurrentProcess.restype = ctypes.c_void_p
        k32.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        k32.SetPriorityClass.restype = ctypes.c_int
        handle = k32.GetCurrentProcess()
        if cls_val is not None:
            ok = bool(k32.SetPriorityClass(handle, cls_val))
        if low_io:
            # ProcessIoPriority = 33, IoPriorityLow = 1
            ntdll = ctypes.windll.ntdll
            ntdll.NtSetInformationProcess.argtypes = [
                ctypes.c_void_p,
                ctypes.c_ulong,
                ctypes.c_void_p,
                ctypes.c_ulong,
            ]
            io_prio = ctypes.c_ulong(1)
            ntdll.NtSetInformationProcess(
                handle,
                33,
                ctypes.byref(io_prio),
                ctypes.sizeof(io_prio),
            )
    except Exception:
        pass
    return ok


def write_workout_runtime_state(
    root_dir: str | Path,
    *,
    workout_active: bool | None = None,
    recording: bool | None = None,
    mode: str | None = None,
) -> None:
    """Persist lightweight shared workout-activity heartbeat (`workout_runtime.json`) for low-priority guards."""
    p = Path(root_dir) / "workout_runtime.json"
    lock = InterProcessFileLock(Path(root_dir) / ".workout_runtime.lock", timeout_sec=3.0)
    try:
        with lock:
            cur: dict[str, Any] = {}
            if p.is_file():
                try:
                    loaded = json.loads(p.read_text(encoding="utf-8"))
                    if isinstance(loaded, dict):
                        cur = loaded
                except Exception:
                    cur = {}
            if workout_active is not None:
                cur["workoutActive"] = bool(workout_active)
            if recording is not None:
                cur["recording"] = bool(recording)
            if mode is not None:
                cur["mode"] = str(mode)
            cur["updatedAtMs"] = int(time.time() * 1000)
            atomic_write_json(p, cur, indent=None)
    except Exception:
        pass


def is_workout_active_on_disk(root_dir: str | Path = r"S:\ArmoryCam", max_stale_sec: float = 7200.0) -> bool:
    """Fast (<0.2 ms) disk probe checking if an Armory Fit workout or recording is currently active."""
    root = Path(root_dir)
    now_ms = int(time.time() * 1000)
    max_age_ms = int(max(60.0, float(max_stale_sec)) * 1000)

    active_sess = root / "active_session.json"
    if active_sess.is_file():
        try:
            doc = json.loads(active_sess.read_text(encoding="utf-8"))
            if isinstance(doc, dict) and doc.get("recording") and not doc.get("paused"):
                upd = int(doc.get("updatedAtMs") or doc.get("startedAtMs") or 0)
                if upd <= 0 or (now_ms - upd) <= max_age_ms:
                    return True
        except Exception:
            pass

    rt_path = root / "workout_runtime.json"
    if rt_path.is_file():
        try:
            doc = json.loads(rt_path.read_text(encoding="utf-8"))
            if isinstance(doc, dict) and (doc.get("workoutActive") or doc.get("recording")):
                upd = int(doc.get("updatedAtMs") or 0)
                if upd > 0 and (now_ms - upd) <= max_age_ms:
                    return True
        except Exception:
            pass
    return False
