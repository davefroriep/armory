"""Fire TV Cube YouTube DIAL + Lounge bridge & zero-auth YouTube Music search.

Allows the Armory Wallboard Music sidebar to search YouTube Music (via `ytmusicapi`),
launch YouTube on the Fire TV Cube over LAN DIAL (`:8009/apps/YouTube`), auto-pair via
`<screenId>` (zero manual TV pairing code), inspect live Now Playing + Queue
(`mdxExpandedReceiverVideoIdList`), and control playback/queue (`setPlaylist`,
`insertVideo`, `addVideo`, `removeVideo`, `clearPlaylist`, play/pause/skip/seek/skipAd).

Designed as a strictly fail-safe, on-demand companion:
  - Read-only DIAL probes never launch YouTube or pop toasts on the TV.
  - Lounge sessions connect only when YouTube is running and the sidebar is open
    (or when a play/queue action is issued), and auto-disconnect after idle timeout.
  - All external library imports (`pyytlounge`, `ytmusicapi`) are guarded so a missing
    package or YouTube protocol change never impacts Armory Hub or core gym playback.
"""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import queue
import re
import threading
import time
from typing import Any, Callable
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET


DIAL_PORT = 8009
DIAL_ORIGIN = "https://www.youtube.com"
DIAL_NS = {"d": "urn:dial-multiscreen-org:schemas:dial"}
DEFAULT_DEVICE_NAME = "Armory Wallboard"
DEFAULT_IDLE_DISCONNECT_SEC = 300.0
MAX_PLAYLIST_SEND = 100

_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,20}$")
_GOOGLE_THUMB_WH_RE = re.compile(r"=w\d+-h\d+(?=[-&]|$)")
_GOOGLE_THUMB_S_RE = re.compile(r"=s\d+(?=[-&]|$)")
_YTIMG_HQ_RE = re.compile(r"(https?://i\.ytimg\.com/vi/[^/?#]+/)hqdefault\.jpg(\?.*)?$", re.I)

_SEARCH_POOL_LOCK = threading.Lock()
_SEARCH_POOL: ThreadPoolExecutor | None = None


def resize_music_thumb(url: str, *, size: int = 226) -> str:
    """Downsize oversized Google/YouTube artwork URLs to match rendered TV/sidebar slots.

    Leaves non-Google/test URLs unchanged. For 40px rows (`size <= 160`) converts
    480x360 `hqdefault.jpg` to 320x180 16:9 `mqdefault.jpg` (zero black bars, ~3x fewer
    pixels) and shrinks `=w544-h544` / `=s576` Google CDN URLs (6x-32x fewer decoded px).
    """
    u = str(url or "").strip()
    if not u:
        return ""
    sz = max(64, min(544, int(size or 226)))
    low = u.lower()
    if "googleusercontent.com/" in low or "ggpht.com/" in low:
        if _GOOGLE_THUMB_WH_RE.search(u):
            return _GOOGLE_THUMB_WH_RE.sub(f"=w{sz}-h{sz}", u, count=1)
        if _GOOGLE_THUMB_S_RE.search(u):
            return _GOOGLE_THUMB_S_RE.sub(f"=s{sz}", u, count=1)
        return u
    if sz <= 240 and "i.ytimg.com/vi/" in low:
        return _YTIMG_HQ_RE.sub(r"\1mqdefault.jpg\2", u)
    return u


class _SharedYTMusicPool:
    """Process-wide thread-safe pool of warm `YTMusic()` clients sharing `X-Goog-Visitor-Id`.

    Werkzeug's `ThreadedWSGIServer` (HTTP/1.0) creates and destroys a thread per request,
    which gave the previous `threading.local()` cache a 0% hit rate and paid a ~750ms cold
    `music.youtube.com` visitor-ID + TLS handshake on every call. This pool checks out a
    warm `YTMusic()` instance from a bounded `LifoQueue` per method call, reuses its keep-alive
    `requests.Session`, and shares the resolved `base_headers` across concurrent workers.
    """

    _VISITOR_TTL_SEC = 6.0 * 3600.0

    def __init__(self, maxsize: int = 8) -> None:
        self._pool: queue.LifoQueue[Any] = queue.LifoQueue(maxsize=max(2, int(maxsize)))
        self._hdr_lock = threading.Lock()
        self._cached_headers: dict[str, str] | None = None
        self._headers_ts: float = 0.0

    def _make_client(self) -> Any:
        from ytmusicapi import YTMusic  # type: ignore[import-untyped]
        from requests.structures import CaseInsensitiveDict  # type: ignore[import-untyped]

        client = YTMusic()
        now = time.monotonic()
        with self._hdr_lock:
            if self._cached_headers is not None and (now - self._headers_ts) < self._VISITOR_TTL_SEC:
                client.__dict__["base_headers"] = CaseInsensitiveDict(self._cached_headers)
                return client
        # Resolve X-Goog-Visitor-Id once outside the lock, then cache for all workers.
        hdrs = dict(client.base_headers)
        with self._hdr_lock:
            self._cached_headers = hdrs
            self._headers_ts = time.monotonic()
        return client

    def checkout(self) -> Any:
        try:
            return self._pool.get_nowait()
        except queue.Empty:
            return self._make_client()

    def checkin(self, client: Any) -> None:
        if client is None:
            return
        try:
            self._pool.put_nowait(client)
        except queue.Full:
            try:
                sess = getattr(client, "_session", None)
                if sess is not None:
                    sess.close()
            except Exception:
                pass

    def reset(self) -> None:
        with self._hdr_lock:
            self._cached_headers = None
            self._headers_ts = 0.0
        while True:
            try:
                client = self._pool.get_nowait()
            except queue.Empty:
                break
            try:
                sess = getattr(client, "_session", None)
                if sess is not None:
                    sess.close()
            except Exception:
                pass


class _PooledYTMusicProxy:
    """Drop-in `YTMusic` proxy that checks out a warm pooled client per call."""

    def __init__(self, pool: _SharedYTMusicPool) -> None:
        self._pool = pool

    def __getattr__(self, name: str) -> Any:
        def _wrapped(*args: Any, **kwargs: Any) -> Any:
            client = self._pool.checkout()
            keep = True
            try:
                fn = getattr(client, name)
                return fn(*args, **kwargs)
            except Exception:
                keep = False
                raise
            finally:
                if keep:
                    self._pool.checkin(client)
                else:
                    try:
                        sess = getattr(client, "_session", None)
                        if sess is not None:
                            sess.close()
                    except Exception:
                        pass

        return _wrapped


_SHARED_YTM_POOL = _SharedYTMusicPool(maxsize=8)
_SHARED_YTM_PROXY = _PooledYTMusicProxy(_SHARED_YTM_POOL)


def get_shared_ytmusic() -> Any:
    """Return the process-wide pooled `YTMusic` proxy."""
    return _SHARED_YTM_PROXY


def reset_shared_ytmusic() -> None:
    """Clear pooled `YTMusic` sessions and cached visitor headers."""
    _SHARED_YTM_POOL.reset()


def _get_ytmusic() -> Any:
    return get_shared_ytmusic()


def _reset_ytmusic() -> None:
    reset_shared_ytmusic()


def _get_search_pool() -> ThreadPoolExecutor:
    global _SEARCH_POOL
    with _SEARCH_POOL_LOCK:
        if _SEARCH_POOL is None:
            _SEARCH_POOL = ThreadPoolExecutor(max_workers=6, thread_name_prefix="ytm-search")
        return _SEARCH_POOL


def _parse_dur_sec(text: str) -> int:
    s = str(text or "").strip()
    if not re.match(r"^\d+:\d{2}(?::\d{2})?$", s):
        return 0
    parts = [int(p) for p in s.split(":")]
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    return parts[0] * 3600 + parts[1] * 60 + parts[2]


def _fmt_dur_sec(sec: float | int) -> str:
    s = max(0, int(round(float(sec or 0))))
    if s <= 0:
        return ""
    m, r = divmod(s, 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{r:02d}" if h else f"{m}:{r:02d}"


def _fmt_views_compact(val: Any) -> str:
    """Format numeric view counts like 567638805 into compact '567M' / '1.5M' / '43K'."""
    if val is None:
        return ""
    s = str(val).strip()
    if not s:
        return ""
    if any(ch in s.upper() for ch in ("K", "M", "B")):
        return re.sub(r"\s*(?:views?|plays?)\b", "", s, flags=re.I).strip()
    digits = re.sub(r"[^\d]", "", s)
    if not digits:
        return ""
    n = int(digits)
    if n <= 0:
        return ""
    if n >= 1_000_000_000:
        v = n / 1_000_000_000.0
        return f"{v:.1f}B".replace(".0B", "B")
    if n >= 1_000_000:
        v = n / 1_000_000.0
        return f"{v:.0f}M" if v >= 10 else f"{v:.1f}M".replace(".0M", "M")
    if n >= 1_000:
        v = n / 1_000.0
        return f"{v:.0f}K" if v >= 10 else f"{v:.1f}K".replace(".0K", "K")
    return str(n)


def _yt_thumb(video_id: str) -> str:
    vid = str(video_id or "").strip()
    return f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg" if vid else ""


def parse_dial_youtube_xml(xml_text: str) -> dict[str, Any]:
    """Parse DIAL `/apps/YouTube` XML into `{state, screenId, model, brand}`."""
    out: dict[str, Any] = {
        "ok": False,
        "state": "unknown",
        "running": False,
        "screenId": "",
        "model": "",
        "brand": "",
    }
    raw = str(xml_text or "").strip()
    if not raw:
        return out
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return out
    state = (root.findtext("d:state", default="", namespaces=DIAL_NS) or "").strip().lower()
    if not state:
        for el in root.iter():
            if el.tag.endswith("state") and el.text:
                state = el.text.strip().lower()
                break
    screen_id = ""
    model = ""
    brand = ""
    for el in root.iter():
        tag = el.tag.rsplit("}", 1)[-1]
        txt = (el.text or "").strip()
        if tag == "screenId" and txt and not screen_id:
            screen_id = txt
        elif tag == "model" and txt and not model:
            model = txt
        elif tag == "brand" and txt and not brand:
            brand = txt
    out.update({
        "ok": True,
        "state": state or "unknown",
        "running": state == "running",
        "screenId": screen_id,
        "model": model,
        "brand": brand,
    })
    return out


def _default_dial_req(method: str, url: str, timeout: float = 2.5) -> tuple[int, str]:
    data = b"" if method.upper() == "POST" else None
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Origin": DIAL_ORIGIN},
        method=method.upper(),
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return int(resp.status), resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read().decode("utf-8", errors="replace")
        except Exception:
            body = ""
        return int(exc.code), body


def _default_oembed_fetch(video_id: str, timeout: float = 3.0) -> dict[str, Any] | None:
    vid = str(video_id or "").strip()
    if not vid or not _VIDEO_ID_RE.match(vid):
        return None
    qs = urllib.parse.urlencode({"url": f"https://www.youtube.com/watch?v={vid}", "format": "json"})
    url = f"https://www.youtube.com/oembed?{qs}"
    req = urllib.request.Request(url, headers={"User-Agent": "ArmoryWallboard/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if int(resp.status) != 200:
                return None
            data = json.loads(resp.read().decode("utf-8", errors="replace") or "{}")
            if not isinstance(data, dict) or not data.get("title"):
                return None
            return {
                "videoId": vid,
                "title": str(data.get("title") or "").strip()[:160],
                "artist": str(data.get("author_name") or "").strip()[:120],
                "thumb": resize_music_thumb(str(data.get("thumbnail_url") or _yt_thumb(vid)).strip(), size=160),
            }
    except Exception:
        return None


def _convert_ytmusicapi_row(row: dict[str, Any], default_kind: str) -> dict[str, Any] | None:
    if not isinstance(row, dict):
        return None
    vid = str(row.get("videoId") or "").strip()
    if not vid or not _VIDEO_ID_RE.match(vid):
        return None
    rt = str(row.get("resultType") or default_kind or "video").strip().lower()
    if rt in ("episode", "podcast"):
        kind = "Podcast"
    elif rt == "song":
        kind = "Song"
    else:
        kind = "Video"
    title = str(row.get("title") or "").strip()
    if not title:
        return None
    artists = row.get("artists")
    artist = ""
    artist_id = ""
    if isinstance(artists, list):
        names = [str(a.get("name") or "").strip() for a in artists if isinstance(a, dict) and a.get("name")]
        artist = ", ".join(names)
        for a in artists:
            if isinstance(a, dict) and a.get("id"):
                artist_id = str(a.get("id") or "").strip()
                break
    elif isinstance(artists, str):
        artist = artists.strip()
    album_node = row.get("album")
    album_name = str(album_node.get("name") or "").strip() if isinstance(album_node, dict) else ""
    album_id = str(album_node.get("id") or "").strip() if isinstance(album_node, dict) else ""
    dur_text = str(row.get("duration") or "").strip()
    if not dur_text and row.get("duration_seconds"):
        dur_text = _fmt_dur_sec(row.get("duration_seconds"))
    thumbs = row.get("thumbnails")
    thumb = ""
    if isinstance(thumbs, list) and thumbs:
        last = thumbs[-1]
        if isinstance(last, dict):
            thumb = resize_music_thumb(str(last.get("url") or "").strip(), size=96)
    if not thumb:
        thumb = _yt_thumb(vid)
    views = _fmt_views_compact(row.get("views") or "")
    year = str(row.get("year") or "").strip()
    if year and not re.match(r"^\d{4}$", year):
        ym = re.search(r"\b(19\d{2}|20\d{2})\b", year)
        year = ym.group(1) if ym else ""
    cat = str(row.get("category") or "").strip().lower()
    is_top = (cat == "top result")
    return {
        "resultType": "track",
        "videoId": vid,
        "title": title,
        "artist": artist,
        "artistId": artist_id,
        "album": album_name,
        "albumId": album_id,
        "kind": kind,
        "duration": dur_text,
        "durationSec": _parse_dur_sec(dur_text),
        "plays": views,
        "year": year,
        "thumb": thumb,
        "isTopCard": is_top,
        "_rawSub": f"{kind} • {artist} • {views}",
    }


def search_ytmusic_standalone(query: str, limit: int = 12, search_filter: str = "all") -> list[dict[str, Any]]:
    """Zero-auth YouTube Music search combining unfiltered Top Results + Video/Song filters."""
    q = str(query or "").strip()
    if not q:
        return []

    def _run_unfiltered(want_kind: str | None) -> list[dict[str, Any]]:
        try:
            ytm = _get_ytmusic()
            rows = ytm.search(q, limit=12)
            if not isinstance(rows, list):
                return []
            out: list[dict[str, Any]] = []
            for r in rows:
                if not isinstance(r, dict):
                    continue
                rt = str(r.get("resultType") or "").strip().lower()
                if rt not in ("video", "song"):
                    continue
                if want_kind and rt != want_kind:
                    continue
                c = _convert_ytmusicapi_row(r, rt)
                if c is not None:
                    out.append(c)
            return out
        except Exception:
            _reset_ytmusic()
            return []

    def _run_filter(filt: str, lim: int) -> list[dict[str, Any]]:
        try:
            ytm = _get_ytmusic()
            rows = ytm.search(q, filter=filt, limit=lim)
            if not isinstance(rows, list):
                return []
            dk = "video" if filt == "videos" else "song"
            out: list[dict[str, Any]] = []
            for r in rows:
                c = _convert_ytmusicapi_row(r, dk)
                if c is not None:
                    out.append(c)
            return out
        except Exception:
            _reset_ytmusic()
            return []

    filt_norm = str(search_filter or "all").strip().lower()
    want = max(8, min(20, int(limit or 12)))
    if filt_norm == "songs":
        return _run_filter("songs", want)
    pool = _get_search_pool()
    if filt_norm == "videos":
        # Unfiltered search captures YouTube Music's official 'Top result' music videos
        # that filter='videos' frequently drops in favor of fan/lyrics re-uploads.
        f_top = pool.submit(_run_unfiltered, "video")
        f_vid = pool.submit(_run_filter, "videos", want)
        tops = f_top.result(timeout=12.0)
        vids = f_vid.result(timeout=12.0)
        return tops + vids

    f_top = pool.submit(_run_unfiltered, None)
    f_vid = pool.submit(_run_filter, "videos", want)
    f_song = pool.submit(_run_filter, "songs", max(8, want))
    tops = f_top.result(timeout=12.0)
    vids = f_vid.result(timeout=12.0)
    songs = f_song.result(timeout=12.0)
    # Place unfiltered Top Results first, then interleave songs and videos
    merged: list[dict[str, Any]] = list(tops)
    for i in range(max(len(vids), len(songs))):
        if i < len(songs):
            merged.append(songs[i])
        if i < len(vids):
            merged.append(vids[i])
    return merged


class CubeYouTubeClient:
    """Thread-safe Fire TV Cube YouTube DIAL + Lounge controller."""

    def __init__(
        self,
        *,
        host_fn: Callable[[], str],
        cache_path: Path | None = None,
        history_path: Path | None = None,
        device_name: str = DEFAULT_DEVICE_NAME,
        idle_disconnect_sec: float = DEFAULT_IDLE_DISCONNECT_SEC,
        keep_alive_fn: Callable[[], bool] | None = None,
        allow_network: bool = True,
        dial_req: Callable[[str, str, float], tuple[int, str]] | None = None,
        oembed_fetch: Callable[[str], dict[str, Any] | None] | None = None,
        search_fn: Callable[[str, int], list[dict[str, Any]]] | None = None,
    ) -> None:
        self._host_fn = host_fn
        self._cache_path = cache_path
        self._history_path = history_path
        self._device_name = str(device_name or DEFAULT_DEVICE_NAME)
        self._idle_disconnect_sec = max(30.0, float(idle_disconnect_sec))
        self._keep_alive_fn = keep_alive_fn
        self._allow_network = bool(allow_network)
        self._dial_req = dial_req or _default_dial_req
        self._oembed_fetch = oembed_fetch or _default_oembed_fetch
        self._search_fn = search_fn or search_ytmusic_standalone

        self._lock = threading.RLock()
        self._meta_cache: dict[str, dict[str, Any]] = {}
        self._recent_history: list[dict[str, Any]] = []
        self._oembed_inflight: set[str] = set()
        self._detail_inflight: set[str] = set()
        self._detail_attempted: set[str] = set()
        self._load_meta_cache()
        self._load_recent_history()

        # Live DIAL & Lounge snapshot
        self._dial_cache: tuple[float, dict[str, Any]] = (0.0, {})
        self._last_activity_ts: float = 0.0
        self._connected: bool = False
        self._connecting: bool = False
        self._screen_id: str = ""
        self._screen_name: str = ""
        self._last_error: str = ""

        # Playback state mirrored from Lounge events
        self._video_id: str = ""
        self._list_id: str = ""
        self._queue_ids: list[str] = []
        self._playlist_gen: int = 0
        self._pending_play_vid: str = ""
        self._pending_play_ts: float = 0.0
        self._play_state: int = -1  # 1=playing, 2=paused, 3=buffering, 0=ended
        self._base_time_sec: float = 0.0
        self._base_time_ts: float = 0.0
        self._duration_sec: float = 0.0
        self._volume: int = 100
        self._ad_playing: bool = False

        # Background asyncio loop for pyytlounge
        self._loop: asyncio.AbstractEventLoop | None = None
        self._loop_thread: threading.Thread | None = None
        self._api: Any = None
        self._sub_task: asyncio.Task[Any] | None = None
        self._idle_task: asyncio.Task[Any] | None = None
        self._connect_lock: asyncio.Lock | None = None

    def _host(self) -> str:
        try:
            return str(self._host_fn() or "").strip()
        except Exception:
            return ""

    def _dial_url(self) -> str:
        h = self._host()
        return f"http://{h}:{DIAL_PORT}/apps/YouTube" if h else ""

    def _load_meta_cache(self) -> None:
        if self._cache_path is None or not self._cache_path.is_file():
            return
        try:
            raw = json.loads(self._cache_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                with self._lock:
                    for k, v in raw.items():
                        if isinstance(k, str) and isinstance(v, dict) and _VIDEO_ID_RE.match(k):
                            self._meta_cache[k] = dict(v)
        except Exception:
            pass

    def _load_recent_history(self) -> None:
        if self._history_path is None or not self._history_path.is_file():
            return
        try:
            raw = json.loads(self._history_path.read_text(encoding="utf-8"))
            items = raw.get("items") if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
            if isinstance(items, list):
                clean: list[dict[str, Any]] = []
                seen: set[str] = set()
                for it in items:
                    if not isinstance(it, dict):
                        continue
                    vid = str(it.get("videoId") or "").strip()
                    if not vid or not _VIDEO_ID_RE.match(vid) or vid in seen:
                        continue
                    seen.add(vid)
                    clean.append({"videoId": vid, "playedAtMs": int(it.get("playedAtMs") or 0)})
                with self._lock:
                    self._recent_history = clean[:25]
        except Exception:
            pass

    def _record_played_locked(self, video_id: str) -> None:
        vid = str(video_id or "").strip()
        if not vid or not _VIDEO_ID_RE.match(vid):
            return
        if self._recent_history and self._recent_history[0].get("videoId") == vid:
            return
        now_ms = int(time.time() * 1000)
        self._recent_history = [x for x in self._recent_history if x.get("videoId") != vid]
        self._recent_history.insert(0, {"videoId": vid, "playedAtMs": now_ms})
        self._recent_history = self._recent_history[:25]
        if self._history_path is not None:
            try:
                self._history_path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self._history_path.with_suffix(".json.tmp")
                tmp.write_text(json.dumps({"items": self._recent_history}, indent=2), encoding="utf-8")
                tmp.replace(self._history_path)
            except Exception:
                pass

    def get_recent_history(self, limit: int = 15) -> list[dict[str, Any]]:
        with self._lock:
            rows = list(self._recent_history[: max(1, int(limit or 15))])
        out: list[dict[str, Any]] = []
        missing: list[str] = []
        for r in rows:
            vid = str(r.get("videoId") or "")
            if not vid:
                continue
            m = self._meta_for(vid)
            if m["title"] == vid:
                missing.append(vid)
            out.append({**m, "playedAtMs": int(r.get("playedAtMs") or 0)})
        if missing:
            self._ensure_meta_bg(missing)
        return out

    def _save_meta_cache_locked(self) -> None:
        if self._cache_path is None:
            return
        try:
            self._cache_path.parent.mkdir(parents=True, exist_ok=True)
            # Cap disk cache at most recent 600 entries
            if len(self._meta_cache) > 600:
                keys = list(self._meta_cache.keys())[-600:]
                self._meta_cache = {k: self._meta_cache[k] for k in keys}
            tmp = self._cache_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(self._meta_cache, indent=2), encoding="utf-8")
            tmp.replace(self._cache_path)
        except Exception:
            pass

    def remember_tracks(self, tracks: list[dict[str, Any]]) -> None:
        changed = False
        with self._lock:
            for t in tracks or []:
                if not isinstance(t, dict):
                    continue
                vid = str(t.get("videoId") or "").strip()
                title = str(t.get("title") or "").strip()
                if not vid or not _VIDEO_ID_RE.match(vid) or not title:
                    continue
                prev = self._meta_cache.get(vid) or {}
                dur_text = str(t.get("duration") or prev.get("duration") or "").strip()
                dur_sec = int(t.get("durationSec") or t.get("songDuration") or prev.get("durationSec") or _parse_dur_sec(dur_text) or 0)
                if not dur_text and dur_sec > 0:
                    dur_text = _fmt_dur_sec(dur_sec)
                plays_val = _fmt_views_compact(t.get("plays") or t.get("views") or prev.get("plays") or "")
                year_raw = str(t.get("year") or prev.get("year") or "").strip()
                if year_raw and not re.match(r"^\d{4}$", year_raw):
                    ym = re.search(r"\b(19\d{2}|20\d{2})\b", year_raw)
                    year_raw = ym.group(1) if ym else ""
                entry = {
                    "videoId": vid,
                    "title": title[:160],
                    "artist": str(t.get("artist") or prev.get("artist") or "").strip()[:120],
                    "duration": dur_text,
                    "durationSec": dur_sec,
                    "plays": plays_val,
                    "year": year_raw,
                    "thumb": resize_music_thumb(str(t.get("thumb") or t.get("imageSrc") or prev.get("thumb") or _yt_thumb(vid)).strip(), size=120),
                }
                if prev != entry:
                    self._meta_cache[vid] = entry
                    changed = True
            if changed:
                self._save_meta_cache_locked()

    def enrich_tracks_from_cache(self, tracks: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Attach already-cached plays/year onto search/browse rows in O(1) without blocking."""
        if not tracks:
            return tracks
        with self._lock:
            for t in tracks:
                if not isinstance(t, dict):
                    continue
                vid = str(t.get("videoId") or "").strip()
                hit = self._meta_cache.get(vid)
                if not hit:
                    continue
                if not t.get("plays") and hit.get("plays"):
                    t["plays"] = hit["plays"]
                if not t.get("year") and hit.get("year"):
                    t["year"] = hit["year"]
        return tracks

    def _ensure_song_details_bg(self, video_ids: list[str], *, max_batch: int = 4) -> None:
        """Background-hydrate missing `year` and `plays` via ytmusicapi.get_song() (cached on disk)."""
        if not self._allow_network or self._search_fn is not search_ytmusic_standalone:
            return
        todo: list[str] = []
        with self._lock:
            for vid in video_ids:
                if len(todo) >= max_batch:
                    break
                if not vid or not _VIDEO_ID_RE.match(vid):
                    continue
                if vid in self._detail_inflight or vid in self._detail_attempted:
                    continue
                hit = self._meta_cache.get(vid) or {}
                if hit.get("year") and hit.get("plays"):
                    continue
                self._detail_inflight.add(vid)
                self._detail_attempted.add(vid)
                todo.append(vid)
        if not todo:
            return

        def _worker() -> None:
            updates: list[dict[str, Any]] = []
            try:
                ytm = _get_ytmusic()
                for vid in todo:
                    try:
                        data = ytm.get_song(vid)
                        if not isinstance(data, dict):
                            continue
                        vd = data.get("videoDetails") or {}
                        mf = (data.get("microformat") or {}).get("microformatDataRenderer") or {}
                        pub = str(mf.get("publishDate") or mf.get("uploadDate") or "").strip()
                        ym = re.search(r"\b(19\d{2}|20\d{2})\b", pub)
                        year = ym.group(1) if ym else ""
                        plays = _fmt_views_compact(vd.get("viewCount") or "")
                        with self._lock:
                            prev = self._meta_cache.get(vid) or {}
                        title = str(prev.get("title") or vd.get("title") or "").strip()
                        if title == vid and vd.get("title"):
                            title = str(vd.get("title") or "").strip()
                        artist = str(prev.get("artist") or vd.get("author") or "").strip()
                        if artist in ("", "Fire TV YouTube") and vd.get("author"):
                            artist = str(vd.get("author") or "").strip()
                        dur_sec = int(prev.get("durationSec") or vd.get("lengthSeconds") or 0)
                        if title and (plays or year):
                            updates.append({
                                "videoId": vid,
                                "title": title,
                                "artist": artist,
                                "durationSec": dur_sec,
                                "plays": plays,
                                "year": year,
                            })
                    except Exception:
                        continue
            except Exception:
                pass
            finally:
                with self._lock:
                    for vid in todo:
                        self._detail_inflight.discard(vid)
            if updates:
                self.remember_tracks(updates)

        threading.Thread(target=_worker, name="cube-yt-details", daemon=True).start()

    def _ensure_meta_bg(self, video_ids: list[str]) -> None:
        if not self._allow_network:
            return
        missing: list[str] = []
        with self._lock:
            for vid in video_ids[:15]:
                if not vid or not _VIDEO_ID_RE.match(vid):
                    continue
                if vid in self._meta_cache or vid in self._oembed_inflight:
                    continue
                self._oembed_inflight.add(vid)
                missing.append(vid)
        if not missing:
            return

        def _worker() -> None:
            fetched: list[dict[str, Any]] = []
            try:
                for vid in missing:
                    info = self._oembed_fetch(vid)
                    if info:
                        fetched.append(info)
            finally:
                with self._lock:
                    for vid in missing:
                        self._oembed_inflight.discard(vid)
            if fetched:
                self.remember_tracks(fetched)

        threading.Thread(target=_worker, name="cube-yt-oembed", daemon=True).start()

    def _meta_for(self, video_id: str) -> dict[str, Any]:
        with self._lock:
            hit = self._meta_cache.get(video_id)
            if hit:
                d = dict(hit)
                d.setdefault("plays", "")
                d.setdefault("year", "")
                if d.get("thumb"):
                    d["thumb"] = resize_music_thumb(str(d["thumb"]), size=120)
                return d
        return {
            "videoId": video_id,
            "title": video_id,
            "artist": "Fire TV YouTube",
            "duration": "",
            "durationSec": 0,
            "plays": "",
            "year": "",
            "thumb": _yt_thumb(video_id),
        }

    def probe_dial(self, *, force: bool = False) -> dict[str, Any]:
        url = self._dial_url()
        if not url:
            return {"ok": False, "state": "unconfigured", "running": False, "screenId": "", "error": "Fire TV Cube host not configured"}
        now = time.monotonic()
        with self._lock:
            ts, cached = self._dial_cache
            if not force and cached and (now - ts) < 2.0:
                return dict(cached)
        if not self._allow_network and self._dial_req is _default_dial_req:
            return {"ok": False, "state": "offline", "running": False, "screenId": "", "error": "Network disabled"}
        try:
            code, raw = self._dial_req("GET", url, 1.8)
            if code != 200:
                res = {"ok": False, "state": "unreachable", "running": False, "screenId": "", "error": f"DIAL HTTP {code}"}
            else:
                res = parse_dial_youtube_xml(raw)
        except Exception as exc:
            res = {"ok": False, "state": "unreachable", "running": False, "screenId": "", "error": str(exc)}
        with self._lock:
            self._dial_cache = (now, dict(res))
        return res

    def _ensure_loop(self) -> asyncio.AbstractEventLoop:
        with self._lock:
            if self._loop is not None and self._loop.is_running():
                return self._loop
            ready = threading.Event()

            def _runner() -> None:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                self._loop = loop
                self._connect_lock = asyncio.Lock()
                ready.set()
                loop.run_forever()

            self._loop_thread = threading.Thread(target=_runner, name="cube-yt-lounge", daemon=True)
            self._loop_thread.start()
        ready.wait(timeout=3.0)
        assert self._loop is not None
        return self._loop

    def _run_coro(self, coro: Any, timeout: float = 12.0) -> Any:
        loop = self._ensure_loop()
        fut = asyncio.run_coroutine_threadsafe(coro, loop)
        return fut.result(timeout=timeout)

    def _handle_lounge_event(self, event_type: str, args: list[Any]) -> None:
        now = time.monotonic()
        payload = args[0] if (args and isinstance(args[0], dict)) else {}
        with self._lock:
            if event_type == "nowPlaying":
                vid = str(payload.get("videoId") or "").strip()
                # Ignore stale in-flight nowPlaying events from the previous track right after setPlaylist
                if (
                    vid
                    and self._pending_play_vid
                    and (now - self._pending_play_ts) < 6.0
                    and vid != self._pending_play_vid
                ):
                    return
                if vid and vid == self._pending_play_vid:
                    self._pending_play_vid = ""
                if vid:
                    self._video_id = vid
                    self._record_played_locked(vid)
                elif "videoId" in payload:
                    self._video_id = ""
                lid = str(payload.get("listId") or "").strip()
                if lid:
                    self._list_id = lid
                raw_ids = str(payload.get("mdxExpandedReceiverVideoIdList") or "").strip()
                if raw_ids:
                    parsed = [x.strip() for x in raw_ids.split(",") if x.strip() and _VIDEO_ID_RE.match(x.strip())]
                    if parsed:
                        # Guard against a delayed old-queue list right after replacing the playlist
                        if (now - self._pending_play_ts) < 4.0 and vid and vid not in parsed:
                            pass
                        else:
                            self._queue_ids = parsed
                elif vid and (not self._queue_ids or vid not in self._queue_ids):
                    self._queue_ids = [vid]
                if "state" in payload:
                    try:
                        self._play_state = int(payload["state"])
                    except (TypeError, ValueError):
                        pass
                if "currentTime" in payload:
                    try:
                        self._base_time_sec = max(0.0, float(payload["currentTime"]))
                        self._base_time_ts = now
                    except (TypeError, ValueError):
                        pass
                if "duration" in payload:
                    try:
                        d = float(payload["duration"])
                        if d > 0:
                            self._duration_sec = d
                    except (TypeError, ValueError):
                        pass
                self._ad_playing = False
                need_meta = ([self._video_id] if self._video_id else []) + list(self._queue_ids)
                if need_meta:
                    self._ensure_meta_bg(need_meta)
            elif event_type == "onStateChange":
                if "state" in payload:
                    try:
                        self._play_state = int(payload["state"])
                    except (TypeError, ValueError):
                        pass
                if "currentTime" in payload:
                    try:
                        self._base_time_sec = max(0.0, float(payload["currentTime"]))
                        self._base_time_ts = now
                    except (TypeError, ValueError):
                        pass
                if "duration" in payload:
                    try:
                        d = float(payload["duration"])
                        if d > 0:
                            self._duration_sec = d
                    except (TypeError, ValueError):
                        pass
            elif event_type == "playlistModified":
                lid = str(payload.get("listId") or "").strip()
                if lid:
                    self._list_id = lid
                if not payload.get("videoId") and not payload.get("firstVideoId"):
                    # Don't blank the queue mid-transition right after our own setPlaylist
                    if (now - self._pending_play_ts) >= 3.5:
                        self._queue_ids = []
            elif event_type == "onVolumeChanged":
                if "volume" in payload:
                    try:
                        self._volume = max(0, min(100, int(payload["volume"])))
                    except (TypeError, ValueError):
                        pass
            elif event_type == "adPlaying":
                self._ad_playing = True
            elif event_type == "onAdStateChange":
                try:
                    st = int(payload.get("adState", -1))
                    self._ad_playing = st in (1, 2, 3)
                except (TypeError, ValueError):
                    pass
            elif event_type == "loungeScreenDisconnected":
                self._connected = False
                self._ad_playing = False

    async def _close_api_async(self) -> None:
        """Close our local Lounge HTTP client WITHOUT sending TYPE=terminate to the Cube.

        Sending `api.disconnect()` (`MDX_SESSION_DISCONNECT_REASON_DISCONNECTED_BY_USER`)
        causes Fire TV YouTube launched via DIAL to abort playback and jump back to the
        'Who's watching?' profile picker. Dropping only the local HTTP session keeps
        Cube playback uninterrupted.
        """
        if self._sub_task is not None:
            self._sub_task.cancel()
            try:
                await self._sub_task
            except BaseException:
                pass
            self._sub_task = None
        if self._api is not None:
            try:
                await self._api.close()
            except Exception:
                pass
            self._api = None
        with self._lock:
            self._connected = False
            self._connecting = False
            self._ad_playing = False
            self._video_id = ""
            self._list_id = ""
            self._queue_ids = []
            self._playlist_gen += 1
            self._pending_play_vid = ""
            self._pending_play_ts = 0.0
            self._play_state = -1
            self._base_time_sec = 0.0
            self._base_time_ts = 0.0
            self._duration_sec = 0.0

    async def _idle_watchdog_async(self) -> None:
        try:
            standby_since: float | None = None
            while True:
                await asyncio.sleep(20.0)
                with self._lock:
                    connected = self._connected
                    idle_for = time.monotonic() - self._last_activity_ts
                if not connected:
                    return
                if self._keep_alive_fn is not None:
                    try:
                        keep = bool(self._keep_alive_fn())
                    except Exception:
                        keep = False
                    if keep:
                        standby_since = None
                        continue
                    now = time.monotonic()
                    if standby_since is None:
                        standby_since = now
                        continue
                    if (now - standby_since) >= 45.0:
                        await self._close_api_async()
                        return
                elif idle_for >= self._idle_disconnect_sec:
                    await self._close_api_async()
                    return
        except asyncio.CancelledError:
            return

    def disconnect(self) -> dict[str, Any]:
        """Cleanly disconnect an active YouTube Lounge session (e.g., on Close Gym)."""
        if self._loop is not None and self._loop.is_running():
            try:
                fut = asyncio.run_coroutine_threadsafe(self._close_api_async(), self._loop)
                fut.result(timeout=4.0)
            except Exception:
                pass
        with self._lock:
            self._connected = False
            self._connecting = False
            self._ad_playing = False
            self._video_id = ""
            self._list_id = ""
            self._queue_ids = []
            self._playlist_gen += 1
            self._pending_play_vid = ""
            self._pending_play_ts = 0.0
            self._play_state = -1
            self._base_time_sec = 0.0
            self._base_time_ts = 0.0
            self._duration_sec = 0.0
        return {"ok": True, "disconnected": True, "target": "cube"}

    async def _connect_with_screen_id_async(self, screen_id: str) -> bool:
        assert self._connect_lock is not None
        async with self._connect_lock:
            with self._lock:
                if self._connected and self._screen_id == screen_id and self._api is not None and self._api.connected():
                    return True
                self._connecting = True
                self._last_error = ""
            await self._close_api_async()
            try:
                from pyytlounge import YtLoungeApi  # type: ignore[import-untyped]

                parent = self

                class _ArmoryLoungeApi(YtLoungeApi):
                    async def _process_event(self, event_type: str, args: list[Any]) -> None:
                        parent._handle_lounge_event(event_type, args)
                        await super()._process_event(event_type, args)

                api = _ArmoryLoungeApi(self._device_name)
                await api.__aenter__()
                ok_pair = await api.pair_with_screen_id(screen_id, "Armory Fire TV Cube")
                if not ok_pair:
                    await api.close()
                    with self._lock:
                        self._connecting = False
                        self._last_error = "YouTube Lounge pairing failed"
                    return False
                ok_conn = await api.connect()
                if not ok_conn:
                    await api.close()
                    with self._lock:
                        self._connecting = False
                        self._last_error = "YouTube Lounge connect failed"
                    return False

                self._api = api
                with self._lock:
                    self._connected = True
                    self._connecting = False
                    self._screen_id = screen_id
                    self._screen_name = str(api.screen_name or "Fire TV Cube")
                    self._last_error = ""

                async def _sub_runner() -> None:
                    try:
                        # YouTube's bc/bind long-poll closes cleanly every ~5 min while SID stays valid;
                        # keep re-subscribing seamlessly as long as api.connected() remains True.
                        while self._api is api and api.connected():
                            await api.subscribe()
                            if self._api is not api or not api.connected():
                                break
                            await asyncio.sleep(0.25)
                    except asyncio.CancelledError:
                        return
                    except Exception as exc:
                        with self._lock:
                            self._last_error = str(exc)
                    finally:
                        with self._lock:
                            if self._api is api:
                                self._connected = False

                self._sub_task = asyncio.create_task(_sub_runner())
                if self._idle_task is None or self._idle_task.done():
                    self._idle_task = asyncio.create_task(self._idle_watchdog_async())
                try:
                    await api.get_now_playing()
                except Exception:
                    pass
                return True
            except Exception as exc:
                with self._lock:
                    self._connected = False
                    self._connecting = False
                    self._last_error = str(exc)
                return False

    def _trigger_bg_connect(self, screen_id: str) -> None:
        with self._lock:
            if self._connecting or (self._connected and self._screen_id == screen_id):
                return
            self._connecting = True
        loop = self._ensure_loop()
        asyncio.run_coroutine_threadsafe(self._connect_with_screen_id_async(screen_id), loop)

    def launch_app(self, *, wait_sec: float = 10.0) -> dict[str, Any]:
        """Launch YouTube on the Fire TV Cube via DIAL and connect Lounge."""
        with self._lock:
            self._last_activity_ts = time.monotonic()
        url = self._dial_url()
        if not url:
            return {"ok": False, "error": "Fire TV Cube host not configured"}
        dial = self.probe_dial(force=True)
        screen_id = str(dial.get("screenId") or "")
        if not (dial.get("running") and screen_id):
            try:
                code, _ = self._dial_req("POST", url, 4.0)
                if code >= 400:
                    return {"ok": False, "error": f"DIAL launch failed (HTTP {code})"}
            except Exception as exc:
                return {"ok": False, "error": f"Unable to reach Fire TV Cube DIAL: {exc}"}
            deadline = time.monotonic() + max(2.0, float(wait_sec))
            poll_delay = 0.25
            while time.monotonic() < deadline:
                time.sleep(min(poll_delay, max(0.05, deadline - time.monotonic())))
                dial = self.probe_dial(force=True)
                screen_id = str(dial.get("screenId") or "")
                if dial.get("running") and screen_id:
                    break
                poll_delay = min(0.75, poll_delay * 1.4)
        if not screen_id:
            return {"ok": False, "error": "YouTube launched on Cube, but screenId did not appear yet — try again in a moment"}
        try:
            ok = bool(self._run_coro(self._connect_with_screen_id_async(screen_id), timeout=8.0))
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": ok, "target": "cube", "screenId": screen_id, "error": "" if ok else self._last_error}

    def ensure_connected(self, *, auto_launch: bool = True) -> dict[str, Any]:
        with self._lock:
            self._last_activity_ts = time.monotonic()
            if self._connected and self._api is not None and self._api.connected():
                return {"ok": True, "screenId": self._screen_id}
        dial = self.probe_dial(force=True)
        if dial.get("running") and dial.get("screenId"):
            ok = bool(self._run_coro(self._connect_with_screen_id_async(str(dial["screenId"])), timeout=8.0))
            if ok:
                return {"ok": True, "screenId": str(dial["screenId"])}
            return {"ok": False, "error": self._last_error or "Could not connect to Fire TV Cube YouTube"}
        if auto_launch:
            return self.launch_app(wait_sec=10.0)
        return {"ok": False, "error": "YouTube is not open on Fire TV Cube"}

    def _current_elapsed_locked(self) -> int:
        if not self._video_id:
            return 0
        el = self._base_time_sec
        if self._play_state == 1 and self._base_time_ts > 0:
            el += max(0.0, time.monotonic() - self._base_time_ts)
        if self._duration_sec > 0:
            el = min(el, self._duration_sec)
        return max(0, int(round(el)))

    def get_state(self) -> dict[str, Any]:
        with self._lock:
            self._last_activity_ts = time.monotonic()
        dial = self.probe_dial(force=False)
        running = bool(dial.get("running"))
        screen_id = str(dial.get("screenId") or "")

        if running and screen_id:
            with self._lock:
                need_conn = (not self._connected) or (self._screen_id != screen_id)
            if need_conn:
                self._trigger_bg_connect(screen_id)
        elif not running:
            with self._lock:
                was_conn = self._connected
            if was_conn and self._loop is not None and self._loop.is_running():
                asyncio.run_coroutine_threadsafe(self._close_api_async(), self._loop)

        with self._lock:
            online = bool(running and self._connected)
            connecting = bool(running and self._connecting and not self._connected)
            cur_vid = self._video_id if online else ""
            q_ids = list(self._queue_ids) if online else []
            ad_playing = bool(self._ad_playing and online)
            vol = int(self._volume)
            dur_sec = int(round(self._duration_sec))
            elapsed = self._current_elapsed_locked() if online else 0
            is_paused = self._play_state != 1
            err = self._last_error if not online else ""

        song: dict[str, Any] | None = None
        hydrate_vids: list[str] = []
        if cur_vid:
            meta = self._meta_for(cur_vid)
            eff_dur = dur_sec or int(meta.get("durationSec") or 0)
            if not meta.get("year") or not meta.get("plays"):
                hydrate_vids.append(cur_vid)
            song = {
                "videoId": cur_vid,
                "title": meta["title"],
                "artist": meta["artist"],
                "plays": meta.get("plays") or "",
                "year": meta.get("year") or "",
                "isPaused": is_paused,
                "songDuration": eff_dur,
                "elapsedSeconds": elapsed,
                "imageSrc": meta["thumb"],
                "url": f"https://www.youtube.com/watch?v={cur_vid}",
            }

        queue: list[dict[str, Any]] = []
        cur_pos = q_ids.index(cur_vid) if (cur_vid and cur_vid in q_ids) else 0
        for idx, qvid in enumerate(q_ids):
            m = self._meta_for(qvid)
            if idx >= cur_pos and (not m.get("year") or not m.get("plays")) and len(hydrate_vids) < 12:
                hydrate_vids.append(qvid)
            queue.append({
                "index": idx,
                "videoId": qvid,
                "title": m["title"],
                "artist": m["artist"],
                "duration": m["duration"],
                "durationSec": m["durationSec"],
                "plays": m.get("plays") or "",
                "year": m.get("year") or "",
                "thumb": m["thumb"],
                "selected": bool(cur_vid and qvid == cur_vid),
            })
        if hydrate_vids:
            self._ensure_song_details_bg(hydrate_vids, max_batch=3)

        return {
            "ok": True,
            "target": "cube",
            "online": online,
            "connecting": connecting,
            "cubeState": str(dial.get("state") or "unknown"),
            "screenName": self._screen_name or "Fire TV Cube",
            "adPlaying": ad_playing,
            "error": err or (str(dial.get("error") or "") if not dial.get("ok") else ""),
            "song": song,
            "volume": vol,
            "likeState": None,
            "shuffle": False,
            "queue": queue,
        }

    def search(self, query: str, limit: int = 12, search_filter: str = "all") -> list[dict[str, Any]]:
        if self._search_fn is search_ytmusic_standalone:
            cands = search_ytmusic_standalone(query, limit, search_filter=search_filter)
        else:
            cands = self._search_fn(query, limit)
        if cands:
            self.remember_tracks(cands)
        return cands

    async def _send_cmd_async(self, command: str, params: dict[str, Any] | None = None) -> bool:
        if self._api is None or not self._api.connected():
            return False
        return bool(await self._api._command(command, params))

    def play_video(self, video_id: str, mode: str = "now") -> dict[str, Any]:
        vid = str(video_id or "").strip()
        if not vid or not _VIDEO_ID_RE.match(vid):
            return {"ok": False, "error": "Invalid videoId"}
        m = str(mode or "now").strip().lower()
        if m not in ("now", "next", "end"):
            m = "now"
        conn = self.ensure_connected(auto_launch=True)
        if not conn.get("ok"):
            return conn
        with self._lock:
            cur_vid = self._video_id
            q_ids = list(self._queue_ids)
        try:
            if m == "end":
                if cur_vid:
                    ok = bool(self._run_coro(self._send_cmd_async("addVideo", {"videoId": vid}), timeout=6.0))
                else:
                    ok = bool(self._run_coro(self._send_cmd_async("setPlaylist", {"videoId": vid, "videoIds": vid, "currentIndex": "0"}), timeout=6.0))
                return {"ok": ok, "videoId": vid, "mode": m, "target": "cube"}

            if m == "next":
                if cur_vid:
                    ok = bool(self._run_coro(self._send_cmd_async("insertVideo", {"videoId": vid}), timeout=6.0))
                else:
                    ok = bool(self._run_coro(self._send_cmd_async("setPlaylist", {"videoId": vid, "videoIds": vid, "currentIndex": "0"}), timeout=6.0))
                return {"ok": ok, "videoId": vid, "mode": m, "target": "cube"}

            # mode == "now": start fresh on the requested track (replacing any prior unrelated queue)
            ok = bool(self._run_coro(
                self._send_cmd_async("setPlaylist", {"videoId": vid, "videoIds": vid, "currentIndex": "0"}),
                timeout=6.0,
            ))
            if ok:
                now_t = time.monotonic()
                with self._lock:
                    self._video_id = vid
                    self._queue_ids = [vid]
                    self._play_state = 1
                    self._base_time_sec = 0.0
                    self._base_time_ts = now_t
                    self._playlist_gen += 1
                    self._pending_play_vid = vid
                    self._pending_play_ts = now_t
                    self._record_played_locked(vid)
                self._ensure_meta_bg([vid])
            return {"ok": ok, "videoId": vid, "mode": m, "index": 0, "target": "cube"}
        except Exception as exc:
            return {"ok": False, "error": str(exc), "target": "cube"}

    def play_playlist(self, video_ids: list[str]) -> dict[str, Any]:
        clean = [str(v).strip() for v in (video_ids or []) if _VIDEO_ID_RE.match(str(v).strip())][:MAX_PLAYLIST_SEND]
        if not clean:
            return {"ok": False, "error": "Playlist has no valid tracks"}
        conn = self.ensure_connected(auto_launch=True)
        if not conn.get("ok"):
            return conn
        try:
            ok = bool(self._run_coro(
                self._send_cmd_async(
                    "setPlaylist",
                    {"videoId": clean[0], "videoIds": ",".join(clean), "currentIndex": "0"},
                ),
                timeout=8.0,
            ))
            if ok:
                now_t = time.monotonic()
                with self._lock:
                    self._video_id = clean[0]
                    self._queue_ids = list(clean)
                    self._play_state = 1
                    self._base_time_sec = 0.0
                    self._base_time_ts = now_t
                    self._playlist_gen += 1
                    self._pending_play_vid = clean[0]
                    self._pending_play_ts = now_t
                    self._record_played_locked(clean[0])
                self._ensure_meta_bg(clean)
            return {"ok": ok, "started": clean[0], "total": len(clean), "target": "cube"}
        except Exception as exc:
            return {"ok": False, "error": str(exc), "target": "cube"}

    def append_videos(
        self,
        video_ids: list[str],
        *,
        replace_queue: bool = False,
        expected_vid: str = "",
        expected_gen: int | None = None,
    ) -> dict[str, Any]:
        """Atomically append (or replace upcoming) tracks on the Cube queue preserving currentTime."""
        incoming = [str(v).strip() for v in (video_ids or []) if _VIDEO_ID_RE.match(str(v).strip())]
        if not incoming:
            return {"ok": False, "error": "No valid videoIds to append"}
        conn = self.ensure_connected(auto_launch=False)
        if not conn.get("ok"):
            return conn
        with self._lock:
            if expected_gen is not None and self._playlist_gen != expected_gen:
                return {"ok": False, "stale": True, "error": "Playlist changed before queue update", "target": "cube"}
            if expected_vid and self._video_id and self._video_id != expected_vid:
                return {"ok": False, "stale": True, "error": "Track changed before queue update", "target": "cube"}
            cur_vid = self._video_id or expected_vid
            q_ids = list(self._queue_ids)
            elapsed = self._current_elapsed_locked()
        if not cur_vid:
            return self.play_playlist(incoming)
        if replace_queue:
            # Fresh radio queue for the newly started track — never carry over prior unrelated tracks
            tail = [cur_vid]
        elif cur_vid in q_ids:
            tail = list(q_ids[q_ids.index(cur_vid):])
        else:
            # Current track is not in the cached queue list — do not prepend it onto stale unrelated items
            tail = [cur_vid]
        seen = set(tail)
        added = 0
        for v in incoming:
            if len(tail) >= MAX_PLAYLIST_SEND:
                break
            if v not in seen:
                seen.add(v)
                tail.append(v)
                added += 1
        if added == 0:
            return {"ok": True, "added": 0, "total": len(tail), "target": "cube"}
        params: dict[str, str] = {
            "videoId": cur_vid,
            "videoIds": ",".join(tail[:MAX_PLAYLIST_SEND]),
            "currentIndex": "0",
        }
        if elapsed > 0:
            params["currentTime"] = str(elapsed)
        try:
            ok = bool(self._run_coro(self._send_cmd_async("setPlaylist", params), timeout=8.0))
            if ok:
                now_t = time.monotonic()
                with self._lock:
                    # Guard against a concurrent track switch completing while setPlaylist was in flight
                    if (expected_gen is None or self._playlist_gen == expected_gen) and (not expected_vid or self._video_id == expected_vid):
                        self._queue_ids = tail[:MAX_PLAYLIST_SEND]
                        self._playlist_gen += 1
                        self._pending_play_vid = cur_vid
                        self._pending_play_ts = now_t
            return {"ok": ok, "added": added, "total": len(tail), "target": "cube"}
        except Exception as exc:
            return {"ok": False, "error": str(exc), "target": "cube"}

    def try_transport(self, action: str) -> dict[str, Any] | None:
        """Send transport command (`next`/`prev`/`pause`/`resume`/`restart`) via YouTube Lounge ONLY if YouTube is active.

        Returns a result dict with `ok=True, via='youtube_lounge'` on success, or `None` so the caller
        can fall back cleanly to ADB media keyevents for Netflix/Prime/Spotify/Amazon Music.
        """
        raw = str(action or "").strip().lower()
        cmd_map: dict[str, tuple[str, dict[str, Any] | None]] = {
            "next": ("next", None),
            "prev": ("previous", None),
            "previous": ("previous", None),
            "pause": ("pause", None),
            "resume": ("play", None),
            "play": ("play", None),
            "restart": ("seek", {"seconds": 0.0}),
        }
        mapped = cmd_map.get(raw)
        if mapped is None:
            return None

        with self._lock:
            already_conn = bool(self._connected and self._api is not None and self._api.connected())
            has_video = bool(self._video_id)
            play_state = int(self._play_state)

        can_probe_dial = bool(self._allow_network or self._dial_req is not _default_dial_req)
        if already_conn:
            if can_probe_dial:
                # Fresh LAN DIAL check (~15 ms) so switching from YouTube to Netflix/Prime/Spotify
                # is caught immediately instead of hitting the 2 s DIAL cache.
                dial = self.probe_dial(force=True)
                if dial.get("ok") and not dial.get("running"):
                    self.disconnect()
                    return None
            # If Lounge is connected on an idle browse screen with no active video, let ADB handle other apps
            if not has_video and play_state not in (1, 2, 3):
                return None
        else:
            if not can_probe_dial:
                return None
            dial = self.probe_dial(force=True)
            if not (dial.get("running") and dial.get("screenId")):
                return None
            conn = self.ensure_connected(auto_launch=False)
            if not conn.get("ok"):
                return None
            # Wait briefly for initial nowPlaying event after cold connect before deciding YouTube is active
            if self._loop is not None and self._loop.is_running():
                deadline = time.monotonic() + 0.45
                while time.monotonic() < deadline:
                    with self._lock:
                        if self._video_id or self._play_state in (1, 2, 3):
                            break
                    time.sleep(0.05)
            with self._lock:
                has_video = bool(self._video_id)
                play_state = int(self._play_state)
            if not has_video and play_state not in (1, 2, 3):
                return None

        act_name, payload = mapped
        res = self.control(act_name, payload)
        if isinstance(res, dict) and res.get("ok"):
            return {**res, "via": "youtube_lounge"}
        return None

    def control(self, action: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        act = str(action or "").strip().lower()
        body = payload if isinstance(payload, dict) else {}
        conn = self.ensure_connected(auto_launch=False)
        if not conn.get("ok"):
            return conn
        with self._lock:
            is_paused = self._play_state != 1
            cur_vid = self._video_id
            q_ids = list(self._queue_ids)
            elapsed = self._current_elapsed_locked()
        try:
            if act == "toggle":
                ok = bool(self._run_coro(self._api.play() if is_paused else self._api.pause(), timeout=6.0))
            elif act == "play":
                ok = bool(self._run_coro(self._api.play(), timeout=6.0))
            elif act == "pause":
                ok = bool(self._run_coro(self._api.pause(), timeout=6.0))
            elif act == "next":
                ok = bool(self._run_coro(self._api.next(), timeout=6.0))
            elif act == "previous":
                ok = bool(self._run_coro(self._api.previous(), timeout=6.0))
            elif act == "skip_ad":
                ok = bool(self._run_coro(self._api.skip_ad(), timeout=6.0))
            elif act == "seek":
                sec = max(0.0, float(body.get("seconds", 0.0)))
                ok = bool(self._run_coro(self._api.seek_to(sec), timeout=6.0))
            elif act == "volume":
                vol = max(0, min(100, int(round(float(body.get("volume", 100))))))
                ok = bool(self._run_coro(self._api.set_volume(vol), timeout=6.0))
            elif act == "jump":
                idx = max(0, int(body.get("index", 0)))
                if not q_ids or idx >= len(q_ids):
                    return {"ok": False, "error": "Queue index out of range"}
                ok = bool(self._run_coro(
                    self._send_cmd_async(
                        "setPlaylist",
                        {"videoId": q_ids[idx], "videoIds": ",".join(q_ids), "currentIndex": str(idx)},
                    ),
                    timeout=6.0,
                ))
                if ok:
                    now_t = time.monotonic()
                    with self._lock:
                        self._video_id = q_ids[idx]
                        self._play_state = 1
                        self._base_time_sec = 0.0
                        self._base_time_ts = now_t
                        self._playlist_gen += 1
                        self._pending_play_vid = q_ids[idx]
                        self._pending_play_ts = now_t
            elif act == "remove":
                idx = max(0, int(body.get("index", 0)))
                if not q_ids or idx >= len(q_ids):
                    return {"ok": False, "error": "Queue index out of range"}
                ok = bool(self._run_coro(self._send_cmd_async("removeVideo", {"videoId": q_ids[idx]}), timeout=6.0))
            elif act == "move":
                idx = max(0, int(body.get("index", 0)))
                to_idx = max(0, int(body.get("toIndex", idx)))
                if not q_ids or idx >= len(q_ids) or to_idx >= len(q_ids) or idx == to_idx:
                    return {"ok": True, "action": act, "target": "cube"}
                new_q = list(q_ids)
                item = new_q.pop(idx)
                new_q.insert(to_idx, item)
                new_cur = new_q.index(cur_vid) if cur_vid in new_q else 0
                params = {
                    "videoId": new_q[new_cur],
                    "videoIds": ",".join(new_q),
                    "currentIndex": str(new_cur),
                }
                if cur_vid and cur_vid == new_q[new_cur] and elapsed > 0:
                    params["currentTime"] = str(elapsed)
                ok = bool(self._run_coro(self._send_cmd_async("setPlaylist", params), timeout=6.0))
                if ok:
                    with self._lock:
                        self._queue_ids = new_q
                        self._playlist_gen += 1
            elif act == "clear":
                ok = bool(self._run_coro(self._send_cmd_async("clearPlaylist"), timeout=6.0))
                if ok:
                    with self._lock:
                        self._queue_ids = []
                        self._playlist_gen += 1
                        self._pending_play_vid = ""
                        self._pending_play_ts = 0.0
            elif act in ("like", "dislike", "shuffle"):
                return {"ok": False, "error": f"{act.title()} is not supported on Fire TV YouTube remote control"}
            else:
                return {"ok": False, "error": f"Unknown music action: {act}"}
            return {"ok": ok, "action": act, "target": "cube"}
        except Exception as exc:
            return {"ok": False, "error": str(exc), "target": "cube"}

    def shutdown(self) -> None:
        if self._loop is not None and self._loop.is_running():
            try:
                fut = asyncio.run_coroutine_threadsafe(self._close_api_async(), self._loop)
                fut.result(timeout=3.0)
            except Exception:
                pass
            try:
                self._loop.call_soon_threadsafe(self._loop.stop)
            except Exception:
                pass
