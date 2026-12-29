"""Daily SQLite WAL thumbnail store for fast multi-range ArmoryCam timeline scrubbing.

Replaces hundreds of thousands of loose per-segment JPEG files with one SQLite
file per local calendar day (`thumbs/YYYY-MM-DD.db`). Only physical camera raw
frames (`raw720`) are stored at adaptive motion-gated intervals; virtual crops
(`Fly Machine Cam`, `Leg Machine Cam`) and arbitrary scrub widths
render in-memory from those cached physical frames.
"""

from __future__ import annotations

import bisect
from collections import OrderedDict
from datetime import date, datetime, timedelta
import os
from pathlib import Path
import re
import shutil
import sqlite3
import threading
from typing import Iterable


_SEG_STEM_RE = re.compile(r"seg_(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})(\d{2})")
_DB_DAY_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\.db$")


def day_and_ts_from_stem(seg_stem: str) -> tuple[str, int]:
    """Parse `seg_YYYYMMDD_HHMMSS` into `(YYYY-MM-DD, epoch_ms)`; fallback to now."""
    m = _SEG_STEM_RE.search(str(seg_stem or ""))
    if m:
        try:
            dt = datetime(
                int(m.group(1)),
                int(m.group(2)),
                int(m.group(3)),
                int(m.group(4)),
                int(m.group(5)),
                int(m.group(6)),
            )
            return dt.strftime("%Y-%m-%d"), int(round(dt.timestamp() * 1000.0))
        except ValueError:
            pass
    now_dt = datetime.now()
    return now_dt.strftime("%Y-%m-%d"), int(round(now_dt.timestamp() * 1000.0))


def day_str_from_ms(ts_ms: int) -> str:
    """Return local calendar `YYYY-MM-DD` string for an epoch millisecond timestamp."""
    return datetime.fromtimestamp(float(ts_ms) / 1000.0).strftime("%Y-%m-%d")


class ThumbStore:
    """Thread-safe daily-sharded SQLite BLOB store for scrubber key-thumbnails."""

    def __init__(self, thumbs_root: Path, max_open_dbs: int = 6) -> None:
        self.root = Path(thumbs_root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._max_open_dbs = max(2, int(max_open_dbs))
        self._lock = threading.RLock()
        self._conns: OrderedDict[str, sqlite3.Connection] = OrderedDict()

    def _db_path(self, day_str: str) -> Path:
        return self.root / f"{day_str}.db"

    def _get_conn(self, day_str: str, *, create: bool = True) -> sqlite3.Connection | None:
        with self._lock:
            hit = self._conns.get(day_str)
            if hit is not None:
                self._conns.move_to_end(day_str)
                return hit
            db_path = self._db_path(day_str)
            if not create and not db_path.is_file():
                return None
            self.root.mkdir(parents=True, exist_ok=True)
            con = sqlite3.connect(str(db_path), timeout=5.0, check_same_thread=False)
            con.execute("PRAGMA journal_mode=WAL;")
            con.execute("PRAGMA synchronous=NORMAL;")
            con.execute("PRAGMA busy_timeout=5000;")
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS thumbs (
                    cam_slug TEXT NOT NULL,
                    crop_key TEXT NOT NULL,
                    seg_stem TEXT NOT NULL,
                    ts_ms    INTEGER NOT NULL,
                    jpg      BLOB NOT NULL,
                    PRIMARY KEY (cam_slug, crop_key, seg_stem)
                )
                """
            )
            con.execute(
                "CREATE INDEX IF NOT EXISTS idx_thumbs_ts ON thumbs (cam_slug, crop_key, ts_ms)"
            )
            con.commit()
            while len(self._conns) >= self._max_open_dbs:
                _old_day, old_con = self._conns.popitem(last=False)
                try:
                    old_con.close()
                except Exception:
                    pass
            self._conns[day_str] = con
            return con

    def _close_day_locked(self, day_str: str) -> None:
        con = self._conns.pop(day_str, None)
        if con is not None:
            try:
                con.close()
            except Exception:
                pass

    def close_all(self) -> None:
        """Close all open SQLite connections cleanly."""
        with self._lock:
            for con in list(self._conns.values()):
                try:
                    con.close()
                except Exception:
                    pass
            self._conns.clear()

    def put(self, cam_slug: str, crop_key: str, seg_stem: str, ts_ms: int, jpg: bytes) -> None:
        """Insert or replace one thumbnail BLOB in its daily SQLite database."""
        if not jpg:
            return
        t_ms = int(ts_ms) if ts_ms else day_and_ts_from_stem(seg_stem)[1]
        day_str = day_str_from_ms(t_ms)
        with self._lock:
            con = self._get_conn(day_str, create=True)
            assert con is not None
            con.execute(
                """
                INSERT OR REPLACE INTO thumbs (cam_slug, crop_key, seg_stem, ts_ms, jpg)
                VALUES (?, ?, ?, ?, ?)
                """,
                (str(cam_slug), str(crop_key), str(seg_stem), t_ms, sqlite3.Binary(jpg)),
            )
            con.commit()

    def _flush_day_batch(
        self,
        day_str: str,
        batch: list[tuple[str, str, str, int, sqlite3.Binary]],
    ) -> int:
        if not batch:
            return 0
        with self._lock:
            con = self._get_conn(day_str, create=True)
            assert con is not None
            with con:
                con.executemany(
                    """
                    INSERT OR REPLACE INTO thumbs (cam_slug, crop_key, seg_stem, ts_ms, jpg)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    batch,
                )
        return len(batch)

    def put_many(
        self,
        rows: Iterable[tuple[str, str, str, int, bytes]],
        *,
        batch_size: int = 200,
    ) -> int:
        """Batch insert/replace thumbnail BLOBs inside chunked daily SQLite transactions."""
        chunk_sz = max(1, int(batch_size))
        by_day: dict[str, list[tuple[str, str, str, int, sqlite3.Binary]]] = {}
        total = 0
        for row in rows:
            cam_slug, crop_key, seg_stem, ts_ms, jpg = row
            if not jpg:
                continue
            t_ms = int(ts_ms) if ts_ms else day_and_ts_from_stem(seg_stem)[1]
            day_str = day_str_from_ms(t_ms)
            bucket = by_day.setdefault(day_str, [])
            bucket.append((str(cam_slug), str(crop_key), str(seg_stem), t_ms, sqlite3.Binary(jpg)))
            if len(bucket) >= chunk_sz:
                total += self._flush_day_batch(day_str, bucket)
                bucket.clear()
        for day_str, bucket in by_day.items():
            if bucket:
                total += self._flush_day_batch(day_str, bucket)
                bucket.clear()
        return total

    def get_exact(
        self,
        cam_slug: str,
        crop_key: str,
        seg_stem: str,
        ts_ms: int | None = None,
    ) -> bytes | None:
        """Fetch an exact thumbnail row by `(cam_slug, crop_key, seg_stem)` if present."""
        day_str = day_str_from_ms(int(ts_ms)) if ts_ms is not None else day_and_ts_from_stem(seg_stem)[0]
        with self._lock:
            con = self._get_conn(day_str, create=False)
            if con is None:
                return None
            row = con.execute(
                "SELECT jpg FROM thumbs WHERE cam_slug=? AND crop_key=? AND seg_stem=? LIMIT 1",
                (str(cam_slug), str(crop_key), str(seg_stem)),
            ).fetchone()
            return bytes(row[0]) if row and row[0] is not None else None

    @staticmethod
    def _candidate_days(min_ms: int, max_ms: int) -> list[str]:
        d0 = datetime.fromtimestamp(max(0, min_ms) / 1000.0).date()
        d1 = datetime.fromtimestamp(max(0, max_ms) / 1000.0).date()
        out: list[str] = []
        cur = d0
        while cur <= d1:
            out.append(cur.strftime("%Y-%m-%d"))
            cur += timedelta(days=1)
        return out

    def get_nearest(
        self,
        cam_slug: str,
        crop_key: str,
        ts_ms: int,
        max_back_ms: int = 90_000,
        max_fwd_ms: int = 6_000,
    ) -> bytes | None:
        """Return newest key-thumb <= `ts_ms` within `max_back_ms`, else earliest <= `ts_ms + max_fwd_ms`."""
        t_ms = int(ts_ms)
        days = self._candidate_days(t_ms - max(0, int(max_back_ms)), t_ms + max(0, int(max_fwd_ms)))
        best_back: tuple[int, bytes] | None = None
        best_fwd: tuple[int, bytes] | None = None
        with self._lock:
            for day_str in days:
                con = self._get_conn(day_str, create=False)
                if con is None:
                    continue
                row = con.execute(
                    """
                    SELECT ts_ms, jpg FROM thumbs
                    WHERE cam_slug=? AND crop_key=? AND ts_ms BETWEEN ? AND ?
                    ORDER BY ts_ms DESC LIMIT 1
                    """,
                    (str(cam_slug), str(crop_key), t_ms - max(0, int(max_back_ms)), t_ms),
                ).fetchone()
                if row and row[1] is not None:
                    r_ts = int(row[0])
                    if best_back is None or r_ts > best_back[0]:
                        best_back = (r_ts, bytes(row[1]))
            if best_back is not None:
                return best_back[1]

            for day_str in days:
                con = self._get_conn(day_str, create=False)
                if con is None:
                    continue
                row = con.execute(
                    """
                    SELECT ts_ms, jpg FROM thumbs
                    WHERE cam_slug=? AND crop_key=? AND ts_ms BETWEEN ? AND ?
                    ORDER BY ts_ms ASC LIMIT 1
                    """,
                    (str(cam_slug), str(crop_key), t_ms + 1, t_ms + max(0, int(max_fwd_ms))),
                ).fetchone()
                if row and row[1] is not None:
                    r_ts = int(row[0])
                    if best_fwd is None or r_ts < best_fwd[0]:
                        best_fwd = (r_ts, bytes(row[1]))
        return best_fwd[1] if best_fwd is not None else None

    def get_batch_nearest(
        self,
        cam_slug: str,
        crop_key: str,
        items: list[tuple[str, int]],
        max_back_ms: int = 90_000,
        max_fwd_ms: int = 6_000,
    ) -> dict[str, bytes]:
        """Resolve up to N requested `(seg_stem, ts_ms)` pairs in 1 index scan + 1 BLOB fetch per touched day."""
        if not items:
            return {}
        back = max(0, int(max_back_ms))
        fwd = max(0, int(max_fwd_ms))
        min_t = min(int(ts) for _, ts in items) - back
        max_t = max(int(ts) for _, ts in items) + fwd
        days = self._candidate_days(min_t, max_t)

        # 1. Index-only scan (zero BLOBs loaded into RAM)
        entries: list[tuple[int, str, str]] = []
        with self._lock:
            for day_str in days:
                con = self._get_conn(day_str, create=False)
                if con is None:
                    continue
                rows = con.execute(
                    """
                    SELECT ts_ms, seg_stem FROM thumbs
                    WHERE cam_slug=? AND crop_key=? AND ts_ms BETWEEN ? AND ?
                    ORDER BY ts_ms ASC
                    """,
                    (str(cam_slug), str(crop_key), min_t, max_t),
                ).fetchall()
                for r_ts, r_stem in rows:
                    entries.append((int(r_ts), day_str, str(r_stem)))

        if not entries:
            return {}
        entries.sort(key=lambda x: x[0])
        ts_list = [e[0] for e in entries]

        # 2. Match each request via bisect_right
        req_to_match: dict[str, tuple[str, str]] = {}
        needed_by_day: dict[str, set[str]] = {}
        for req_stem, req_ts_raw in items:
            req_ts = int(req_ts_raw)
            idx = bisect.bisect_right(ts_list, req_ts) - 1
            matched: tuple[int, str, str] | None = None
            if idx >= 0 and (req_ts - ts_list[idx]) <= back:
                matched = entries[idx]
            elif idx + 1 < len(entries) and (ts_list[idx + 1] - req_ts) <= fwd:
                matched = entries[idx + 1]
            if matched is not None:
                _mts, m_day, m_stem = matched
                req_to_match[req_stem] = (m_day, m_stem)
                needed_by_day.setdefault(m_day, set()).add(m_stem)

        if not needed_by_day:
            return {}

        # 3. Fetch ONLY the matched BLOBs (one SQL query per touched day)
        blob_cache: dict[tuple[str, str], bytes] = {}
        with self._lock:
            for m_day, stems in needed_by_day.items():
                con = self._get_conn(m_day, create=False)
                if con is None:
                    continue
                stem_list = list(stems)
                for chunk_start in range(0, len(stem_list), 200):
                    chunk = stem_list[chunk_start : chunk_start + 200]
                    placeholders = ",".join("?" for _ in chunk)
                    sql = (
                        f"SELECT seg_stem, jpg FROM thumbs "
                        f"WHERE cam_slug=? AND crop_key=? AND seg_stem IN ({placeholders})"
                    )
                    rows = con.execute(sql, [str(cam_slug), str(crop_key), *chunk]).fetchall()
                    for r_stem, r_jpg in rows:
                        if r_jpg is not None:
                            blob_cache[(m_day, str(r_stem))] = bytes(r_jpg)

        out: dict[str, bytes] = {}
        for req_stem, key_pair in req_to_match.items():
            blob = blob_cache.get(key_pair)
            if blob:
                out[req_stem] = blob
        return out

    def prune(self, retention_days: int, now_s: float, *, max_gb: float | None = None) -> int:
        """Remove daily `.db` files older than `retention_days` and enforce optional `max_gb` cap."""
        days = max(1, int(retention_days))
        cutoff_s = float(now_s) - (days * 86_400)
        today_date = datetime.fromtimestamp(float(now_s)).date()
        keep_recent_date = date.fromordinal(max(1, today_date.toordinal() - 1))
        cutoff_date = datetime.fromtimestamp(cutoff_s).date()
        removed = 0
        if not self.root.is_dir():
            return 0

        def _delete_day_db_locked(day_str: str, base_name: str) -> int:
            self._close_day_locked(day_str)
            cnt = 0
            for suffix in ("", "-wal", "-shm"):
                p = self.root / f"{base_name}{suffix}"
                try:
                    if p.exists():
                        p.unlink(missing_ok=True)
                        cnt += 1
                except OSError:
                    pass
            return cnt

        with self._lock:
            kept_dbs: list[tuple[date, str, str, int]] = []
            for ent in list(self.root.iterdir()):
                if not ent.is_file():
                    continue
                m = _DB_DAY_RE.match(ent.name)
                if not m:
                    continue
                try:
                    db_day = date.fromisoformat(m.group(1))
                except ValueError:
                    continue
                if db_day < cutoff_date:
                    removed += _delete_day_db_locked(m.group(1), ent.name)
                else:
                    sz = 0
                    for suffix in ("", "-wal", "-shm"):
                        sp = self.root / f"{ent.name}{suffix}"
                        try:
                            if sp.is_file():
                                sz += sp.stat().st_size
                        except OSError:
                            pass
                    kept_dbs.append((db_day, m.group(1), ent.name, sz))

            if max_gb is not None and max_gb > 0:
                cap_bytes = max(64 * (1024**2), int(float(max_gb) * (1024**3)))
                total_bytes = sum(x[3] for x in kept_dbs)
                if total_bytes > cap_bytes:
                    kept_dbs.sort(key=lambda x: x[0])  # oldest first
                    for db_day, day_str, base_name, sz in kept_dbs:
                        if total_bytes <= cap_bytes:
                            break
                        if db_day >= keep_recent_date:
                            continue
                        removed += _delete_day_db_locked(day_str, base_name)
                        total_bytes -= sz

        # Clean any legacy expired loose .jpg files if present
        stack = [d for d in self.root.iterdir() if d.is_dir()]
        dirs_bottom_up: list[Path] = list(stack)
        while stack:
            cur_dir = stack.pop()
            try:
                with os.scandir(cur_dir) as entries:
                    for ent in entries:
                        if ent.is_dir(follow_symlinks=False):
                            sub = Path(ent.path)
                            stack.append(sub)
                            dirs_bottom_up.append(sub)
                        elif ent.name.endswith(".jpg"):
                            try:
                                if ent.stat(follow_symlinks=False).st_mtime < cutoff_s:
                                    Path(ent.path).unlink(missing_ok=True)
                                    removed += 1
                            except OSError:
                                pass
            except OSError:
                pass
        for dir_p in reversed(dirs_bottom_up):
            try:
                with os.scandir(dir_p) as sub_it:
                    if next(sub_it, None) is None:
                        dir_p.rmdir()
            except OSError:
                pass
        return removed

    def purge_legacy_jpg_dirs(self) -> int:
        """Delete legacy loose-JPEG camera subdirectories under `thumbs_root` without touching `.db` files."""
        if not self.root.is_dir():
            return 0
        removed = 0
        for ent in list(self.root.iterdir()):
            if ent.is_dir():
                shutil.rmtree(ent, ignore_errors=True)
                removed += 1
        return removed

    def stats(self) -> dict[str, int]:
        """Return count of daily `.db` files and total byte size on disk."""
        if not self.root.is_dir():
            return {"dbFiles": 0, "totalBytes": 0}
        db_files = 0
        total_bytes = 0
        for ent in self.root.iterdir():
            if not ent.is_file():
                continue
            if ent.name.endswith(".db"):
                db_files += 1
            if ".db" in ent.name:
                try:
                    total_bytes += ent.stat().st_size
                except OSError:
                    pass
        return {"dbFiles": db_files, "totalBytes": total_bytes}
