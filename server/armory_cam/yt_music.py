"""YouTube Music Desktop (`th-ch/youtube-music` / Pear Desktop :26538) controller & AI playlist store.

Provides zero-auth localhost control for playback, queue editing, smart search ranking,
local Armory playlists (`music_playlists.json`), and Gemini-curated instant AI playlists.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
import random
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Callable

DEFAULT_YT_MUSIC_URL = "http://127.0.0.1:26538"
DEFAULT_YT_MUSIC_EXE = Path(r"C:\Users\davef\Tools\YouTubeMusic\app\YouTube Music.exe")
DEFAULT_SECRETS_PATH = Path(r"S:\ArmoryCam\tts_secrets.json")
DEFAULT_GEMINI_MODEL = "gemini-flash-latest"
VALID_MUSIC_TARGETS = ("cube", "pc")

try:
    from .cube_youtube import CubeYouTubeClient
except ImportError:
    from cube_youtube import CubeYouTubeClient

_MIX_QUERY_RE = re.compile(r"\b(?:mix|bootie|live|concert|set|remix|mashup|full album|dj|hour)\b", re.I)
_NOVELTY_RE = re.compile(r"\b(?:instrumental|soundfont|karaoke|clean version|mario|8[- ]?bit|midi|slowed|reverb|sped up|nightcore|reaction|review|podcast)\b", re.I)
_PROMO_RE = re.compile(r"\b(?:concert\s+premiere|is\s+coming|teaser|trailer|rejects?\s+from|news|announcement)\b", re.I)
_VIBE_QUERY_RE = re.compile(
    r"\b(?:workout|gym|lifting|cardio|pump(?:\s*up)?|hype|energy|energetic|throwback|party|hits|rock|metal|hip\s*hop|rap|edm|electronic|dance|pop|country|80s|90s|2000s|00s|classic|modern|upbeat|mix\s+of)\b",
    re.I,
)
_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,20}$")

DEFAULT_GYM_MIX_VIBES: tuple[str, ...] = (
    "high-energy gym rock, alternative anthems, and stadium bangers with great official music videos",
    "90s and 2000s hip-hop, rap, and crossover workout bangers with high energy",
    "upbeat EDM, dance-pop, and festival mashup workout anthems",
    "classic rock, arena rock, and hard rock lifting anthems with iconic official or live music videos",
    "modern high-tempo pop-rock, hip-hop, and pump-up gym hits",
)
FALLBACK_GYM_SEARCHES: tuple[str, ...] = (
    "Two Friends Big Bootie Mix",
    "Linkin Park Numb Encore",
    "AC DC Thunderstruck",
    "Eminem Till I Collapse",
    "Mumford and Sons I Will Wait live",
    "Phil Collins In The Air Tonight live",
)

QUICK_MIX_PRESETS: tuple[dict[str, str], ...] = (
    {"id": "surprise", "label": "Surprise Gym Mix", "icon": "🔥", "query": "", "kind": "ai_mix", "desc": "Fresh 12-video AI mix"},
    {"id": "big_bootie", "label": "Big Bootie Mix", "icon": "🎉", "query": "Big Bootie Mix", "kind": "search", "desc": "Official Two Friends drop"},
    {"id": "rock_metal", "label": "Rock & Metal", "icon": "🎸", "query": "high energy gym rock alternative and metal lifting anthems", "kind": "ai_mix", "desc": "12 lifting rock videos"},
    {"id": "hiphop_90s", "label": "90s / 00s Hip-Hop", "icon": "🎤", "query": "90s and 2000s hip hop rap gym workout bangers", "kind": "ai_mix", "desc": "12 classic rap videos"},
    {"id": "edm_mashups", "label": "EDM & Mashups", "icon": "⚡", "query": "high tempo EDM festival dance workout mashups", "kind": "ai_mix", "desc": "12 high-tempo videos"},
    {"id": "classic_rock", "label": "Stadium Rock", "icon": "🏟️", "query": "classic stadium rock and iconic live concert anthems", "kind": "ai_mix", "desc": "12 classic & live cuts"},
)


def _default_http_req(
    method: str,
    url: str,
    body: dict[str, Any] | None = None,
    timeout: float = 2.0,
) -> tuple[int, str]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return int(resp.status), raw
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read().decode("utf-8", errors="replace")
        except Exception:
            raw = ""
        return int(exc.code), raw


def _load_gemini_key(secrets_path: Path | None = None) -> str:
    env_key = str(os.environ.get("GEMINI_API_KEY") or "").strip()
    if env_key:
        return env_key
    cand = secrets_path or DEFAULT_SECRETS_PATH
    try:
        if cand.is_file():
            raw = json.loads(cand.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return str(raw.get("geminiKey") or "").strip()
    except Exception:
        pass
    return ""


def _default_ai_generate(prompt: str, count: int, secrets_path: Path | None = None) -> dict[str, Any]:
    api_key = _load_gemini_key(secrets_path)
    if not api_key:
        raise RuntimeError("Missing Gemini API key (tts_secrets.json / GEMINI_API_KEY)")
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{DEFAULT_GEMINI_MODEL}:generateContent?key={api_key}"
    )
    sys_prompt = (
        f"Create a cohesive music playlist of exactly {int(count)} real, popular, well-known tracks "
        f"matching the user's request. Prefer energetic studio tracks suitable for a gym unless the "
        f"user asks otherwise. Avoid duplicates. Return strictly JSON with shape: "
        f'{{"name": "Short Playlist Name", "tracks": [{{"title": "Song Title", "artist": "Artist Name"}}]}}'
    )
    payload = {
        "systemInstruction": {"parts": [{"text": sys_prompt}]},
        "contents": [{"role": "user", "parts": [{"text": str(prompt).strip()}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "temperature": 0.7,
        },
    }
    code, raw = _default_http_req("POST", url, payload, timeout=25.0)
    if code >= 400:
        raise RuntimeError(f"Gemini request failed (HTTP {code})")
    outer = json.loads(raw or "{}")
    text = (
        outer.get("candidates", [{}])[0]
        .get("content", {})
        .get("parts", [{}])[0]
        .get("text", "")
    )
    if not text:
        raise RuntimeError("Gemini returned empty playlist")
    return json.loads(text)


def _default_launch_app(exe_path: Path) -> bool:
    if not exe_path.is_file():
        return False
    if os.name == "nt":
        flags = (
            getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        )
        subprocess.Popen([str(exe_path)], creationflags=flags, close_fds=True)
    else:
        subprocess.Popen([str(exe_path)], start_new_session=True, close_fds=True)
    return True


def _runs_text(node: Any) -> str:
    if not isinstance(node, dict):
        return ""
    runs = node.get("runs")
    if not isinstance(runs, list):
        return ""
    return "".join(str(r.get("text") or "") for r in runs if isinstance(r, dict)).strip()


def _best_thumb(node: Any) -> str:
    if not isinstance(node, dict):
        return ""
    thumbs = node.get("thumbnails")
    if not isinstance(thumbs, list):
        thumbs = (node.get("musicThumbnailRenderer") or {}).get("thumbnail", {}).get("thumbnails", [])
    if not isinstance(thumbs, list) or not thumbs:
        return ""
    url = str(thumbs[-1].get("url") or "").strip()
    return url


def _parse_duration_sec(dur_text: str) -> int:
    s = str(dur_text or "").strip()
    if not re.match(r"^\d+:\d{2}(?::\d{2})?$", s):
        return 0
    parts = [int(p) for p in s.split(":")]
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    return parts[0] * 3600 + parts[1] * 60 + parts[2]


def parse_view_count(text: str) -> int:
    """Parse view/play strings like `'80M'`, `'4.8M views'`, `'35K'`, `'251'` into integer views."""
    s = str(text or "").strip().upper().replace(",", "")
    if not s:
        return 0
    m = re.search(r"(\d+(?:\.\d+)?)\s*([KMB])?\b", s)
    if not m:
        return 0
    try:
        val = float(m.group(1))
    except ValueError:
        return 0
    mult = {"K": 1_000, "M": 1_000_000, "B": 1_000_000_000}.get(m.group(2) or "", 1)
    return max(0, int(round(val * mult)))


def parse_queue_items(queue_payload: Any) -> list[dict[str, Any]]:
    """Parse `/api/v1/queue` JSON payload into normalized queue rows."""
    if not isinstance(queue_payload, dict):
        return []
    raw_items = queue_payload.get("items")
    if not isinstance(raw_items, list):
        return []
    out: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_items):
        if not isinstance(item, dict):
            continue
        r = item.get("playlistPanelVideoRenderer")
        if not isinstance(r, dict):
            wrap = item.get("playlistPanelVideoWrapperRenderer")
            if isinstance(wrap, dict):
                r = (wrap.get("primaryRenderer") or {}).get("playlistPanelVideoRenderer")
        if not isinstance(r, dict):
            continue
        vid = str(r.get("videoId") or "").strip()
        if not vid:
            continue
        title = _runs_text(r.get("title")) or vid
        byline = _runs_text(r.get("shortBylineText")) or _runs_text(r.get("longBylineText"))
        artist = byline.split("•", 1)[0].strip() if byline else ""
        dur_text = _runs_text(r.get("lengthText"))
        thumb = _best_thumb(r.get("thumbnail"))
        out.append({
            "index": idx,
            "videoId": vid,
            "title": title,
            "artist": artist,
            "duration": dur_text,
            "durationSec": _parse_duration_sec(dur_text),
            "thumb": thumb,
            "selected": bool(r.get("selected", False)),
        })
    return out


def _extract_search_candidates(data: Any) -> list[dict[str, Any]]:
    """Extract track/video candidates from YouTube Music `/api/v1/search` Innertube JSON."""
    out: list[dict[str, Any]] = []

    def _walk(obj: Any) -> None:
        if isinstance(obj, dict):
            if "musicCardShelfRenderer" in obj and isinstance(obj["musicCardShelfRenderer"], dict):
                c = obj["musicCardShelfRenderer"]
                runs = (c.get("title") or {}).get("runs") or []
                vid = ""
                for run in runs:
                    v = ((run.get("navigationEndpoint") or {}).get("watchEndpoint") or {}).get("videoId")
                    if v:
                        vid = str(v)
                        break
                if not vid:
                    for btn in c.get("buttons") or []:
                        v = (((btn.get("buttonRenderer") or {}).get("command") or {}).get("watchEndpoint") or {}).get("videoId")
                        if v:
                            vid = str(v)
                            break
                if vid:
                    title = _runs_text(c.get("title"))
                    sub = _runs_text(c.get("subtitle"))
                    parts = [p.strip() for p in sub.split("•") if p.strip()]
                    kind = parts[0] if parts else "Song"
                    artist = parts[1] if len(parts) > 1 else ""
                    plays = parts[2] if len(parts) > 2 else ""
                    out.append({
                        "videoId": vid,
                        "title": title,
                        "artist": artist,
                        "kind": kind,
                        "duration": "",
                        "plays": plays,
                        "thumb": _best_thumb(c.get("thumbnail")),
                        "isTopCard": True,
                        "_rawSub": sub,
                    })

            if "musicResponsiveListItemRenderer" in obj and isinstance(obj["musicResponsiveListItemRenderer"], dict):
                it = obj["musicResponsiveListItemRenderer"]
                cols: list[str] = []
                vid = ""
                for fc in it.get("flexColumns") or []:
                    if not isinstance(fc, dict):
                        continue
                    fcr = fc.get("musicResponsiveListItemFlexColumnRenderer") or {}
                    runs = (fcr.get("text") or {}).get("runs") or []
                    cols.append("".join(str(r.get("text") or "") for r in runs if isinstance(r, dict)).strip())
                    if not vid:
                        for run in runs:
                            v = ((run.get("navigationEndpoint") or {}).get("watchEndpoint") or {}).get("videoId")
                            if v:
                                vid = str(v)
                                break
                if not vid:
                    vid = str(
                        (
                            (
                                (it.get("overlay") or {})
                                .get("musicItemThumbnailOverlayRenderer", {})
                                .get("content", {})
                                .get("musicPlayButtonRenderer", {})
                                .get("playNavigationEndpoint", {})
                                .get("watchEndpoint", {})
                            ).get("videoId")
                        )
                        or ""
                    ).strip()
                if vid and cols and cols[0]:
                    title = cols[0]
                    sub = " • ".join(c for c in cols[1:] if c)
                    parts = [p.strip() for p in sub.split("•") if p.strip()]
                    kind = ""
                    artist = ""
                    duration = ""
                    plays = ""
                    for p in parts:
                        pl = p.lower()
                        if pl in ("song", "video", "episode", "podcast", "single"):
                            kind = p
                        elif re.match(r"^\d+:\d{2}(?::\d{2})?$", p):
                            duration = p
                        elif "play" in pl or "view" in pl:
                            plays = p
                        elif not artist:
                            artist = p
                    out.append({
                        "videoId": vid,
                        "title": title,
                        "artist": artist,
                        "kind": kind or "Song",
                        "duration": duration,
                        "plays": plays,
                        "thumb": _best_thumb(it.get("thumbnail")),
                        "isTopCard": False,
                        "_rawSub": sub,
                    })

            for val in obj.values():
                _walk(val)
        elif isinstance(obj, list):
            for el in obj:
                _walk(el)

    _walk(data)
    return out


def rank_search_results(
    query: str,
    candidates: list[dict[str, Any]],
    limit: int = 12,
    *,
    prefer_video: bool = False,
) -> list[dict[str, Any]]:
    """Deduplicate and rank YouTube Music search results cleanly for songs vs mixes."""
    q_low = str(query or "").strip().lower()
    want_mix = bool(_MIX_QUERY_RE.search(q_low))
    q_tokens = [t for t in re.findall(r"[a-z0-9]+", q_low) if len(t) >= 2]
    user_wants_novelty = bool(_NOVELTY_RE.search(q_low))
    user_wants_promo = bool(_PROMO_RE.search(q_low))

    dedup: dict[str, dict[str, Any]] = {}
    for idx, raw in enumerate(candidates):
        vid = str(raw.get("videoId") or "").strip()
        if not vid or not _VIDEO_ID_RE.match(vid):
            continue
        if vid in dedup:
            continue
        title = str(raw.get("title") or "").strip()
        artist = str(raw.get("artist") or "").strip()
        kind = str(raw.get("kind") or "Song").strip()
        raw_sub = str(raw.get("_rawSub") or "").lower()
        kl = kind.lower()

        if kl in ("episode", "podcast"):
            score = -40.0
        else:
            score = 0.0

        if raw.get("isTopCard"):
            score += 6.0

        if prefer_video:
            if kl == "video":
                score += 10.0 if want_mix else 8.5
            elif kl == "song":
                score += 2.0 if want_mix else 5.0
        else:
            if kl == "song":
                score += 2.0 if want_mix else 10.0
            elif kl == "video":
                score += 9.0 if want_mix else 1.5

        hay = f"{title} {artist} {raw_sub}".lower()
        title_artist_low = f"{title} {artist}".lower()
        title_low = title.lower()
        if q_tokens:
            hit_ta = sum(1 for t in q_tokens if t in title_artist_low)
            hit_title = sum(1 for t in q_tokens if t in title_low)
            hit_any = sum(1 for t in q_tokens if t in hay)
            score += hit_ta * 4.0 + hit_title * 0.5 + hit_any * 1.0

        if not user_wants_novelty and _NOVELTY_RE.search(title):
            score -= 18.0
        if not user_wants_promo and _PROMO_RE.search(title):
            score -= 10.0

        dur_text = str(raw.get("duration") or "")
        dur_sec = _parse_duration_sec(dur_text)
        if want_mix and 0 < dur_sec < 65:
            score -= 8.0

        # Gentle logarithmic view-count tie-breaker (rewards viral official & live bangers; neutral when omitted)
        views = parse_view_count(str(raw.get("plays") or ""))
        if views >= 10_000:
            score += min(4.5, 0.75 * max(0.0, math.log10(float(views)) - 4.0))
        elif 0 < views < 5_000:
            score -= 3.0

        # Preserve slight preference for original YouTube Music ranking order on ties
        score -= idx * 0.08

        dedup[vid] = {
            "videoId": vid,
            "title": title,
            "artist": artist,
            "kind": kind,
            "duration": dur_text,
            "durationSec": dur_sec,
            "plays": str(raw.get("plays") or ""),
            "thumb": str(raw.get("thumb") or ""),
            "_score": score,
        }

    ranked = sorted(dedup.values(), key=lambda x: x["_score"], reverse=True)
    out: list[dict[str, Any]] = []
    for item in ranked[: max(1, int(limit))]:
        clean = {k: v for k, v in item.items() if k != "_score"}
        out.append(clean)
    return out


class YtMusicManager:
    """Thread-safe controller for Fire TV Cube YouTube Lounge & PC `th-ch/youtube-music` (:26538)."""

    def __init__(
        self,
        *,
        root_dir: Path | None = None,
        base_url: str = DEFAULT_YT_MUSIC_URL,
        app_exe: Path | None = None,
        secrets_path: Path | None = None,
        http_req: Callable[[str, str, dict[str, Any] | None, float], tuple[int, str]] | None = None,
        ai_generate: Callable[[str, int], dict[str, Any]] | None = None,
        launch_fn: Callable[[Path], bool] | None = None,
        cube_host_fn: Callable[[], str] | None = None,
        cube_client: Any | None = None,
        keep_alive_fn: Callable[[], bool] | None = None,
        allow_network: bool = True,
        default_target: str | None = None,
    ) -> None:
        self.base_url = str(base_url or DEFAULT_YT_MUSIC_URL).rstrip("/")
        self.root_dir = Path(root_dir) if root_dir is not None else None
        self.playlists_path = (self.root_dir / "music_playlists.json") if self.root_dir is not None else None
        self.target_path = (self.root_dir / "music_target.json") if self.root_dir is not None else None
        self.recent_path = (self.root_dir / "music_recent_openers.json") if self.root_dir is not None else None
        self.app_exe = Path(app_exe) if app_exe is not None else DEFAULT_YT_MUSIC_EXE
        self._secrets_path = secrets_path or DEFAULT_SECRETS_PATH
        self._http_req = http_req or _default_http_req
        self._ai_generate = ai_generate
        self._launch_fn = launch_fn or _default_launch_app
        self._lock = threading.RLock()
        self._playlists: list[dict[str, Any]] = []
        self._building: dict[str, dict[str, Any]] = {}
        self._recent_openers: list[str] = []
        self._vibe_idx: int = 0
        self._mix_inflight: bool = False
        self._last_mix_ts: float = 0.0
        self._last_mix_res: dict[str, Any] | None = None

        if cube_client is not None:
            self._cube: Any | None = cube_client
        elif cube_host_fn is not None:
            cache_p = (self.root_dir / "music_video_meta_cache.json") if self.root_dir is not None else None
            hist_p = (self.root_dir / "music_recent_history.json") if self.root_dir is not None else None
            self._cube = CubeYouTubeClient(
                host_fn=cube_host_fn,
                cache_path=cache_p,
                history_path=hist_p,
                keep_alive_fn=keep_alive_fn,
                allow_network=allow_network,
            )
        else:
            self._cube = None

        init_target = str(default_target or ("cube" if self._cube is not None else "pc")).strip().lower()
        if init_target not in VALID_MUSIC_TARGETS or (init_target == "cube" and self._cube is None):
            init_target = "pc"
        self._target: str = init_target

        self._load_target()
        self._load_recent_openers()
        self._load_playlists()
        self._seed_cube_meta_from_playlists()

    def _load_recent_openers(self) -> None:
        if self.recent_path is None or not self.recent_path.is_file():
            return
        try:
            raw = json.loads(self.recent_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                vids = raw.get("videoIds")
                if isinstance(vids, list):
                    with self._lock:
                        self._recent_openers = [str(v) for v in vids if isinstance(v, str) and _VIDEO_ID_RE.match(v)][-25:]
                        self._vibe_idx = int(raw.get("vibeIndex") or 0)
        except Exception:
            pass

    def _record_opener(self, video_id: str) -> None:
        vid = str(video_id or "").strip()
        if not vid or not _VIDEO_ID_RE.match(vid):
            return
        with self._lock:
            self._recent_openers = [v for v in self._recent_openers if v != vid]
            self._recent_openers.append(vid)
            self._recent_openers = self._recent_openers[-25:]
            if self.recent_path is not None:
                try:
                    self.recent_path.parent.mkdir(parents=True, exist_ok=True)
                    tmp = self.recent_path.with_suffix(".json.tmp")
                    tmp.write_text(
                        json.dumps({"videoIds": self._recent_openers, "vibeIndex": self._vibe_idx}, indent=2),
                        encoding="utf-8",
                    )
                    tmp.replace(self.recent_path)
                except Exception:
                    pass

    def disconnect_cube(self) -> dict[str, Any]:
        if self._cube is None or not hasattr(self._cube, "disconnect"):
            return {"ok": True, "skipped": True}
        return self._cube.disconnect()

    def control_cube_transport(self, action: str) -> dict[str, Any] | None:
        """Try YouTube Lounge transport on Fire TV Cube (regardless of sidebar target); return None to fall back to ADB."""
        if self._cube is None or not hasattr(self._cube, "try_transport"):
            return None
        try:
            res = self._cube.try_transport(action)
            if isinstance(res, dict) and res.get("ok"):
                return res
        except Exception:
            return None
        return None

    def _load_target(self) -> None:
        if self.target_path is None or not self.target_path.is_file():
            return
        try:
            raw = json.loads(self.target_path.read_text(encoding="utf-8"))
            t = str((raw.get("target") if isinstance(raw, dict) else "") or "").strip().lower()
            if t in VALID_MUSIC_TARGETS and (t != "cube" or self._cube is not None):
                self._target = t
        except Exception:
            pass

    def _save_target_locked(self) -> None:
        if self.target_path is None:
            return
        try:
            self.target_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.target_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps({"target": self._target}, indent=2), encoding="utf-8")
            tmp.replace(self.target_path)
        except Exception:
            pass

    def _seed_cube_meta_from_playlists(self) -> None:
        if self._cube is None or not hasattr(self._cube, "remember_tracks"):
            return
        all_tracks: list[dict[str, Any]] = []
        with self._lock:
            for pl in self._playlists:
                for t in pl.get("tracks") or []:
                    if isinstance(t, dict):
                        all_tracks.append(t)
        if all_tracks:
            try:
                self._cube.remember_tracks(all_tracks)
            except Exception:
                pass

    def get_target(self) -> str:
        with self._lock:
            return self._target

    def available_targets(self) -> list[str]:
        return ["cube", "pc"] if self._cube is not None else ["pc"]

    def set_target(self, target: str) -> dict[str, Any]:
        t = str(target or "").strip().lower()
        if t not in VALID_MUSIC_TARGETS:
            return {"ok": False, "error": f"Invalid target: {t}"}
        if t == "cube" and self._cube is None:
            return {"ok": False, "error": "Fire TV Cube backend is not configured"}
        with self._lock:
            self._target = t
            self._save_target_locked()
        return {"ok": True, "target": t, "availableTargets": self.available_targets()}

    def _call(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        timeout: float = 1.6,
    ) -> tuple[int, str]:
        return self._http_req(method, f"{self.base_url}{path}", body, timeout)

    def _load_playlists(self) -> None:
        if self.playlists_path is None or not self.playlists_path.is_file():
            return
        try:
            raw = json.loads(self.playlists_path.read_text(encoding="utf-8"))
            items = raw.get("playlists") if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
            if isinstance(items, list):
                with self._lock:
                    self._playlists = [p for p in items if isinstance(p, dict) and p.get("id")]
        except Exception:
            pass

    def _save_playlists_locked(self) -> None:
        if self.playlists_path is None:
            return
        self.playlists_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"version": 1, "playlists": self._playlists}
        tmp = self.playlists_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(self.playlists_path)

    def _find_playlist_locked(self, pid: str) -> dict[str, Any] | None:
        target = str(pid or "").strip()
        for pl in self._playlists:
            if str(pl.get("id")) == target:
                return pl
        return None

    def _norm_track(self, raw: dict[str, Any]) -> dict[str, Any] | None:
        vid = str(raw.get("videoId") or "").strip()
        if not vid or not _VIDEO_ID_RE.match(vid):
            return None
        dur_text = str(raw.get("duration") or "").strip()
        if not dur_text and raw.get("songDuration"):
            sec = max(0, int(raw.get("songDuration") or 0))
            if sec > 0:
                m, s = divmod(sec, 60)
                h, m = divmod(m, 60)
                dur_text = f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"
        return {
            "videoId": vid,
            "title": str(raw.get("title") or vid).strip()[:160],
            "artist": str(raw.get("artist") or "").strip()[:120],
            "duration": dur_text,
            "thumb": str(raw.get("thumb") or raw.get("imageSrc") or "").strip(),
        }

    def _recent_snapshot(self) -> list[dict[str, Any]]:
        if self._cube is not None and hasattr(self._cube, "get_recent_history"):
            try:
                return list(self._cube.get_recent_history(limit=15))
            except Exception:
                return []
        return []

    def get_state(self) -> dict[str, Any]:
        """Fetch live playback + queue state for active target (`cube` or `pc`)."""
        if self.get_target() == "cube" and self._cube is not None:
            st = dict(self._cube.get_state())
            st["target"] = "cube"
            st["availableTargets"] = self.available_targets()
            st["playlists"] = self.list_playlists()
            st["building"] = self._building_snapshot()
            st["quickMixes"] = [dict(m) for m in QUICK_MIX_PRESETS]
            st["recent"] = self._recent_snapshot()
            return st

        try:
            st_song, raw_song = self._call("GET", "/api/v1/song", timeout=1.2)
        except Exception as exc:
            return {
                "ok": True,
                "target": "pc",
                "availableTargets": self.available_targets(),
                "online": False,
                "error": str(exc),
                "song": None,
                "volume": 50,
                "likeState": None,
                "shuffle": False,
                "queue": [],
                "playlists": self.list_playlists(),
                "building": self._building_snapshot(),
                "quickMixes": [dict(m) for m in QUICK_MIX_PRESETS],
                "recent": self._recent_snapshot(),
            }

        song: dict[str, Any] | None = None
        if st_song == 200 and raw_song:
            try:
                s = json.loads(raw_song)
                if isinstance(s, dict):
                    song = {
                        "videoId": str(s.get("videoId") or ""),
                        "title": str(s.get("title") or ""),
                        "artist": str(s.get("artist") or ""),
                        "isPaused": bool(s.get("isPaused", False)),
                        "songDuration": int(s.get("songDuration") or 0),
                        "elapsedSeconds": int(s.get("elapsedSeconds") or 0),
                        "imageSrc": str(s.get("imageSrc") or ""),
                        "url": str(s.get("url") or ""),
                    }
            except Exception:
                song = None

        volume = 50
        like_state: str | None = None
        shuffle = False
        queue: list[dict[str, Any]] = []

        try:
            sv, rv = self._call("GET", "/api/v1/volume", timeout=1.0)
            if sv == 200 and rv:
                dv = json.loads(rv)
                if isinstance(dv, dict) and dv.get("state") is not None:
                    volume = max(0, min(100, int(dv["state"])))
        except Exception:
            pass

        try:
            sl, rl = self._call("GET", "/api/v1/like-state", timeout=1.0)
            if sl == 200 and rl:
                dl = json.loads(rl)
                if isinstance(dl, dict):
                    like_state = dl.get("state")
        except Exception:
            pass

        try:
            ss, rs = self._call("GET", "/api/v1/shuffle", timeout=1.0)
            if ss == 200 and rs:
                ds = json.loads(rs)
                if isinstance(ds, dict):
                    shuffle = bool(ds.get("state", False))
        except Exception:
            pass

        try:
            sq, rq = self._call("GET", "/api/v1/queue", timeout=1.5)
            if sq == 200 and rq:
                queue = parse_queue_items(json.loads(rq))
        except Exception:
            pass

        return {
            "ok": True,
            "target": "pc",
            "availableTargets": self.available_targets(),
            "online": True,
            "song": song,
            "volume": volume,
            "likeState": like_state,
            "shuffle": shuffle,
            "queue": queue,
            "playlists": self.list_playlists(),
            "building": self._building_snapshot(),
            "quickMixes": [dict(m) for m in QUICK_MIX_PRESETS],
            "recent": self._recent_snapshot(),
        }

    def _building_snapshot(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(v) for v in self._building.values()]

    def control(self, action: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """Dispatch a playback or queue control command to active target."""
        if self.get_target() == "cube" and self._cube is not None:
            act_low = str(action or "").strip().lower()
            if act_low in ("toggle", "play"):
                cur_st = self._cube.get_state()
                if not cur_st.get("online") or not cur_st.get("song"):
                    return self.play_gym_mix(force=True)
            return self._cube.control(action, payload)
        act = str(action or "").strip().lower()
        body = payload if isinstance(payload, dict) else {}
        try:
            if act == "toggle":
                code, _ = self._call("POST", "/api/v1/toggle-play")
            elif act == "play":
                code, _ = self._call("POST", "/api/v1/play")
            elif act == "pause":
                code, _ = self._call("POST", "/api/v1/pause")
            elif act == "next":
                code, _ = self._call("POST", "/api/v1/next")
            elif act == "previous":
                code, _ = self._call("POST", "/api/v1/previous")
            elif act == "like":
                code, _ = self._call("POST", "/api/v1/like")
            elif act == "dislike":
                code, _ = self._call("POST", "/api/v1/dislike")
            elif act == "shuffle":
                code, _ = self._call("POST", "/api/v1/shuffle")
            elif act == "volume":
                vol = max(0, min(100, int(round(float(body.get("volume", 50))))))
                code, _ = self._call("POST", "/api/v1/volume", {"volume": vol})
            elif act == "seek":
                sec = max(0.0, float(body.get("seconds", 0.0)))
                code, _ = self._call("POST", "/api/v1/seek-to", {"seconds": sec})
            elif act == "jump":
                idx = max(0, int(body.get("index", 0)))
                code, _ = self._call("PATCH", "/api/v1/queue", {"index": idx})
                if code < 400:
                    self._call("POST", "/api/v1/play")
            elif act == "remove":
                idx = max(0, int(body.get("index", 0)))
                code, _ = self._call("DELETE", f"/api/v1/queue/{idx}")
            elif act == "move":
                idx = max(0, int(body.get("index", 0)))
                to_idx = max(0, int(body.get("toIndex", idx)))
                code, _ = self._call("PATCH", f"/api/v1/queue/{idx}", {"toIndex": to_idx})
            elif act == "clear":
                code, _ = self._call("DELETE", "/api/v1/queue")
            else:
                return {"ok": False, "error": f"Unknown music action: {act}"}
            return {"ok": code < 400, "status": code, "action": act}
        except Exception as exc:
            return {"ok": False, "online": False, "error": str(exc)}

    def search(self, query: str, limit: int = 12) -> dict[str, Any]:
        q = str(query or "").strip()
        if not q:
            return {"ok": False, "error": "Empty query", "results": []}
        if self.get_target() == "cube" and self._cube is not None:
            try:
                cands = self._cube.search(q, limit=limit)
                ranked = rank_search_results(q, cands, limit=limit, prefer_video=True)
                if hasattr(self._cube, "remember_tracks"):
                    self._cube.remember_tracks(ranked)
                return {"ok": True, "query": q, "target": "cube", "results": ranked}
            except Exception as exc:
                return {"ok": False, "target": "cube", "error": str(exc), "results": []}
        try:
            code, raw = self._call("POST", "/api/v1/search", {"query": q}, timeout=8.0)
            if code >= 400:
                return {"ok": False, "error": f"Search failed (HTTP {code})", "results": []}
            data = json.loads(raw or "{}")
            cands = _extract_search_candidates(data)
            ranked = rank_search_results(q, cands, limit=limit)
            return {"ok": True, "query": q, "target": "pc", "results": ranked}
        except Exception as exc:
            return {"ok": False, "online": False, "error": str(exc), "results": []}

    def play_video(self, video_id: str, mode: str = "now") -> dict[str, Any]:
        vid = str(video_id or "").strip()
        if not vid or not _VIDEO_ID_RE.match(vid):
            return {"ok": False, "error": "Invalid videoId"}
        m = str(mode or "now").strip().lower()
        if m not in ("now", "next", "end"):
            m = "now"
        if self.get_target() == "cube" and self._cube is not None:
            return self._cube.play_video(vid, mode=m)
        try:
            if m == "end":
                code, _ = self._call(
                    "POST",
                    "/api/v1/queue",
                    {"videoId": vid, "insertPosition": "INSERT_AT_END"},
                    timeout=3.0,
                )
                return {"ok": code < 400, "videoId": vid, "mode": m, "status": code}

            code, _ = self._call(
                "POST",
                "/api/v1/queue",
                {"videoId": vid, "insertPosition": "INSERT_AFTER_CURRENT_VIDEO"},
                timeout=3.0,
            )
            if code >= 400:
                return {"ok": False, "videoId": vid, "mode": m, "status": code}
            if m == "next":
                return {"ok": True, "videoId": vid, "mode": m, "status": code}

            # mode == "now": locate the inserted videoId (preferring after currently selected row) and jump to it
            target_idx: int | None = None
            sq, rq = self._call("GET", "/api/v1/queue", timeout=2.5)
            if sq == 200 and rq:
                items = parse_queue_items(json.loads(rq))
                sel_idx = next((it["index"] for it in items if it.get("selected")), -1)
                after = [it["index"] for it in items if it["videoId"] == vid and it["index"] > sel_idx]
                any_match = [it["index"] for it in items if it["videoId"] == vid]
                if after:
                    target_idx = after[0]
                elif any_match:
                    target_idx = any_match[0]

            if target_idx is not None:
                self._call("PATCH", "/api/v1/queue", {"index": target_idx}, timeout=2.5)
            self._call("POST", "/api/v1/play", timeout=2.0)
            return {"ok": True, "videoId": vid, "mode": m, "index": target_idx}
        except Exception as exc:
            return {"ok": False, "online": False, "error": str(exc)}

    def list_playlists(self) -> list[dict[str, Any]]:
        with self._lock:
            return [json.loads(json.dumps(pl)) for pl in self._playlists]

    def create_playlist(self, name: str, *, prompt: str = "", tracks: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        clean_name = str(name or "").strip()[:80]
        if not clean_name:
            return {"ok": False, "error": "Playlist name is required"}
        now_ms = int(time.time() * 1000)
        norm_tracks: list[dict[str, Any]] = []
        seen: set[str] = set()
        for t in tracks or []:
            if isinstance(t, dict):
                nt = self._norm_track(t)
                if nt and nt["videoId"] not in seen:
                    seen.add(nt["videoId"])
                    norm_tracks.append(nt)
        pl = {
            "id": f"pl_{uuid.uuid4().hex[:10]}",
            "name": clean_name,
            "prompt": str(prompt or "").strip()[:240],
            "createdAtMs": now_ms,
            "updatedAtMs": now_ms,
            "tracks": norm_tracks,
        }
        with self._lock:
            self._playlists.insert(0, pl)
            self._save_playlists_locked()
            return {"ok": True, "playlist": json.loads(json.dumps(pl))}

    def rename_playlist(self, pid: str, name: str) -> dict[str, Any]:
        clean_name = str(name or "").strip()[:80]
        if not clean_name:
            return {"ok": False, "error": "Playlist name is required"}
        with self._lock:
            pl = self._find_playlist_locked(pid)
            if pl is None:
                return {"ok": False, "error": "Playlist not found"}
            pl["name"] = clean_name
            pl["updatedAtMs"] = int(time.time() * 1000)
            self._save_playlists_locked()
            return {"ok": True, "playlist": json.loads(json.dumps(pl))}

    def delete_playlist(self, pid: str) -> dict[str, Any]:
        with self._lock:
            before = len(self._playlists)
            self._playlists = [p for p in self._playlists if str(p.get("id")) != str(pid or "").strip()]
            if len(self._playlists) == before:
                return {"ok": False, "error": "Playlist not found"}
            self._save_playlists_locked()
            return {"ok": True, "deleted": pid}

    def add_track(self, pid: str, track: dict[str, Any] | None = None, *, current: bool = False) -> dict[str, Any]:
        src = dict(track) if isinstance(track, dict) else {}
        if current:
            if self.get_target() == "cube" and self._cube is not None:
                st = self._cube.get_state()
                s = st.get("song") if isinstance(st, dict) else None
                if not isinstance(s, dict) or not s.get("videoId"):
                    return {"ok": False, "error": "No song currently playing on Fire TV Cube"}
                src = dict(s)
            else:
                try:
                    sc, rc = self._call("GET", "/api/v1/song", timeout=1.5)
                    if sc != 200 or not rc:
                        return {"ok": False, "error": "No song currently playing"}
                    src = json.loads(rc)
                except Exception as exc:
                    return {"ok": False, "online": False, "error": str(exc)}
        nt = self._norm_track(src)
        if nt is None:
            return {"ok": False, "error": "Invalid track"}
        if self._cube is not None and hasattr(self._cube, "remember_tracks"):
            try:
                self._cube.remember_tracks([nt])
            except Exception:
                pass
        with self._lock:
            pl = self._find_playlist_locked(pid)
            if pl is None:
                return {"ok": False, "error": "Playlist not found"}
            tracks = pl.setdefault("tracks", [])
            if any(t.get("videoId") == nt["videoId"] for t in tracks):
                return {"ok": True, "duplicate": True, "playlist": json.loads(json.dumps(pl))}
            tracks.append(nt)
            pl["updatedAtMs"] = int(time.time() * 1000)
            self._save_playlists_locked()
            return {"ok": True, "added": nt, "playlist": json.loads(json.dumps(pl))}

    def remove_track(self, pid: str, video_id: str) -> dict[str, Any]:
        vid = str(video_id or "").strip()
        with self._lock:
            pl = self._find_playlist_locked(pid)
            if pl is None:
                return {"ok": False, "error": "Playlist not found"}
            tracks = pl.get("tracks") or []
            new_tracks = [t for t in tracks if str(t.get("videoId")) != vid]
            if len(new_tracks) == len(tracks):
                return {"ok": False, "error": "Track not found"}
            pl["tracks"] = new_tracks
            pl["updatedAtMs"] = int(time.time() * 1000)
            self._save_playlists_locked()
            return {"ok": True, "playlist": json.loads(json.dumps(pl))}

    def _queue_remaining_ordered(self, video_ids: list[str]) -> None:
        # Insert in reverse order with INSERT_AFTER_CURRENT_VIDEO so index order stays [t1, t2, t3, ...]
        for vid in reversed(video_ids):
            try:
                self._call(
                    "POST",
                    "/api/v1/queue",
                    {"videoId": vid, "insertPosition": "INSERT_AFTER_CURRENT_VIDEO"},
                    timeout=3.0,
                )
            except Exception:
                break

    def play_playlist(self, pid: str, *, shuffle: bool = False, async_queue: bool = True) -> dict[str, Any]:
        with self._lock:
            pl = self._find_playlist_locked(pid)
            if pl is None:
                return {"ok": False, "error": "Playlist not found"}
            tracks = [str(t.get("videoId") or "") for t in pl.get("tracks") or [] if t.get("videoId")]
            name = str(pl.get("name") or "")
        if not tracks:
            return {"ok": False, "error": "Playlist has no tracks"}
        ordered = list(tracks)
        if shuffle:
            random.shuffle(ordered)
        if self.get_target() == "cube" and self._cube is not None:
            res = self._cube.play_playlist(ordered)
            if not res.get("ok"):
                return res
            return {"ok": True, "playlistId": pid, "name": name, "started": ordered[0], "total": len(ordered), "shuffle": shuffle, "target": "cube"}
        first = self.play_video(ordered[0], mode="now")
        if not first.get("ok"):
            return first
        rest = ordered[1:]
        if rest:
            if async_queue:
                threading.Thread(
                    target=self._queue_remaining_ordered,
                    args=(rest,),
                    name="yt-music-queue-pl",
                    daemon=True,
                ).start()
            else:
                self._queue_remaining_ordered(rest)
        return {"ok": True, "playlistId": pid, "name": name, "started": ordered[0], "total": len(ordered), "shuffle": shuffle}

    def generate_ai_playlist(
        self,
        prompt: str,
        *,
        count: int = 15,
        auto_play: bool = True,
        async_fill: bool = True,
    ) -> dict[str, Any]:
        clean_prompt = str(prompt or "").strip()
        if not clean_prompt:
            return {"ok": False, "error": "Enter a mood, genre, or workout vibe"}
        eff_count = max(5, min(25, int(count or 15)))
        ai_fn = self._ai_generate or (lambda p, c: _default_ai_generate(p, c, self._secrets_path))
        try:
            ai_res = ai_fn(clean_prompt, eff_count)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        if not isinstance(ai_res, dict):
            return {"ok": False, "error": "Invalid AI playlist response"}
        raw_tracks = ai_res.get("tracks") or []
        if not isinstance(raw_tracks, list) or not raw_tracks:
            return {"ok": False, "error": "AI returned no tracks"}
        pl_name = str(ai_res.get("name") or clean_prompt[:48]).strip()[:80]

        specs: list[tuple[str, str]] = []
        for rt in raw_tracks[:eff_count]:
            if isinstance(rt, dict):
                t = str(rt.get("title") or "").strip()
                a = str(rt.get("artist") or "").strip()
                if t:
                    specs.append((t, a))
            elif isinstance(rt, str) and rt.strip():
                specs.append((rt.strip(), ""))
        if not specs:
            return {"ok": False, "error": "AI returned no usable track titles"}

        start_target = self.get_target()
        if start_target == "cube" and self._cube is not None:
            # Resolve all specs in parallel (~1s) so Cube receives ONE atomic setPlaylist (zero 'Video added' toast spam)
            vids, _first_title, resolved_tracks = self._resolve_specs_parallel(specs, recent=set(), max_tracks=eff_count)
            created = self.create_playlist(pl_name, prompt=clean_prompt, tracks=resolved_tracks)
            if not created.get("ok"):
                return created
            pl = created["playlist"]
            if auto_play and vids:
                self._cube.play_playlist(vids)
            return {
                "ok": True,
                "playlist": pl,
                "started": vids[0] if (auto_play and vids) else None,
                "filling": False,
                "totalRequested": len(specs),
            }

        # Resolve first 2 tracks immediately so playback starts fast (PC YTM mode)
        initial_tracks: list[dict[str, Any]] = []
        seen_vids: set[str] = set()
        for t, a in specs[:2]:
            q = f"{t} {a}".strip()
            sr = self.search(q, limit=3)
            for cand in sr.get("results") or []:
                nt = self._norm_track(cand)
                if nt and nt["videoId"] not in seen_vids:
                    seen_vids.add(nt["videoId"])
                    initial_tracks.append(nt)
                    break

        created = self.create_playlist(pl_name, prompt=clean_prompt, tracks=initial_tracks)
        if not created.get("ok"):
            return created
        pl = created["playlist"]
        pid = pl["id"]

        if auto_play and initial_tracks:
            self.play_video(initial_tracks[0]["videoId"], mode="now")
            if len(initial_tracks) > 1:
                self._queue_remaining_ordered([initial_tracks[1]["videoId"]])

        remaining_specs = specs[2:]

        def _fill_remaining() -> None:
            with self._lock:
                self._building[pid] = {
                    "id": pid,
                    "name": pl_name,
                    "done": len(initial_tracks),
                    "total": len(specs),
                }
            queued_vids: list[str] = []
            try:
                for t, a in remaining_specs:
                    q = f"{t} {a}".strip()
                    sr = self.search(q, limit=3)
                    picked: dict[str, Any] | None = None
                    for cand in sr.get("results") or []:
                        nt = self._norm_track(cand)
                        if nt and nt["videoId"] not in seen_vids:
                            seen_vids.add(nt["videoId"])
                            picked = nt
                            break
                    if picked is not None:
                        self.add_track(pid, picked)
                        queued_vids.append(picked["videoId"])
                    with self._lock:
                        if pid in self._building:
                            self._building[pid]["done"] += 1
                if auto_play and queued_vids:
                    # If track 0 started playing before fill completed, append remaining tracks at end cleanly
                    for vid in queued_vids:
                        try:
                            if start_target == "cube" and self._cube is not None:
                                self._cube.play_video(vid, mode="end")
                            else:
                                self._call(
                                    "POST",
                                    "/api/v1/queue",
                                    {"videoId": vid, "insertPosition": "INSERT_AT_END"},
                                    timeout=3.0,
                                )
                        except Exception:
                            break
            finally:
                with self._lock:
                    self._building.pop(pid, None)

        if remaining_specs:
            if async_fill:
                threading.Thread(
                    target=_fill_remaining,
                    name=f"yt-ai-pl-{pid}",
                    daemon=True,
                ).start()
            else:
                _fill_remaining()
                with self._lock:
                    found = self._find_playlist_locked(pid)
                    if found is not None:
                        pl = json.loads(json.dumps(found))

        return {
            "ok": True,
            "playlist": pl,
            "started": initial_tracks[0]["videoId"] if (auto_play and initial_tracks) else None,
            "filling": bool(remaining_specs and async_fill),
            "totalRequested": len(specs),
        }

    def launch_app(self) -> dict[str, Any]:
        if self.get_target() == "cube" and self._cube is not None:
            return self._cube.launch_app()
        if not self.app_exe.is_file():
            return {"ok": False, "error": f"Executable not found: {self.app_exe}"}
        try:
            ok = bool(self._launch_fn(self.app_exe))
            return {"ok": ok, "exe": str(self.app_exe), "target": "pc"}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def _is_vibe_or_generic_query(self, query: str) -> bool:
        q = str(query or "").strip().lower()
        if not q or q in ("music", "workout", "workout music", "workout music mix", "gym", "gym music", "gym mix", "songs", "tunes", "random", "mix"):
            return True
        if "bootie" in q:
            return False
        tokens = re.findall(r"[a-z0-9]+", q)
        if len(tokens) <= 5 and _VIBE_QUERY_RE.search(q) and not re.search(r"\b(?:live|vol\.?|volume|feat|ft\.?)\b", q):
            return True
        return False

    def play_quick_mix(self, mix_id: str) -> dict[str, Any]:
        key = str(mix_id or "").strip().lower()
        preset = next((m for m in QUICK_MIX_PRESETS if m["id"] == key), None)
        if preset is None:
            return {"ok": False, "error": f"Unknown quick mix: {mix_id}"}
        if self.get_target() == "pc":
            if preset.get("kind") == "search" and preset.get("query"):
                sr = self.search(preset["query"], limit=6)
                res_list = sr.get("results") or []
                if not res_list:
                    return {"ok": False, "error": f"No results for {preset['label']}"}
                return self.play_video(res_list[0]["videoId"], mode="now")
            return self.generate_ai_playlist(preset["query"] or DEFAULT_GYM_MIX_VIBES[0], count=12, auto_play=True)
        return self.play_gym_mix(
            preset["query"] or None,
            count=12,
            force=True,
            force_ai_mix=(preset.get("kind") == "ai_mix"),
        )

    def _resolve_specs_parallel(
        self,
        specs: list[tuple[str, str]],
        *,
        recent: set[str],
        max_tracks: int = 12,
    ) -> tuple[list[str], str, list[dict[str, Any]]]:
        """Resolve Gemini track specs into YouTube video IDs in parallel (~0.8s total) for a single setPlaylist."""
        if not specs or self._cube is None:
            return [], "", []

        def _lookup(pair: tuple[str, str]) -> list[dict[str, Any]]:
            t_s, a_s = pair
            q_trk = f"{t_s} {a_s}".strip()
            try:
                cands = self._cube.search(q_trk, limit=4)
                return rank_search_results(q_trk, cands, limit=4, prefer_video=True)
            except Exception:
                return []

        pool_sz = max(1, min(6, len(specs)))
        with ThreadPoolExecutor(max_workers=pool_sz, thread_name_prefix="cube-mix-res") as pool:
            results = list(pool.map(_lookup, specs))

        vids: list[str] = []
        picked_tracks: list[dict[str, Any]] = []
        first_title = ""
        seen: set[str] = set()
        for (t_s, _a_s), ranked in zip(specs, results):
            for cand in ranked:
                vid = cand["videoId"]
                if vid in seen:
                    continue
                seen.add(vid)
                vids.append(vid)
                nt = self._norm_track(cand)
                if nt is not None:
                    picked_tracks.append(nt)
                if not first_title:
                    first_title = str(cand.get("title") or t_s)
                break
            if len(vids) >= max_tracks:
                break
        if vids and vids[0] in recent:
            fresh_idx = next((i for i, v in enumerate(vids) if v not in recent), None)
            if fresh_idx is not None and fresh_idx > 0:
                vids.insert(0, vids.pop(fresh_idx))
                if fresh_idx < len(picked_tracks):
                    picked_tracks.insert(0, picked_tracks.pop(fresh_idx))
                    first_title = str(picked_tracks[0].get("title") or first_title)
        if picked_tracks and hasattr(self._cube, "remember_tracks"):
            try:
                self._cube.remember_tracks(picked_tracks)
            except Exception:
                pass
        return vids, first_title, picked_tracks

    def play_gym_mix(
        self,
        query: str | None = None,
        *,
        count: int = 12,
        async_fill: bool = True,
        force: bool = False,
        force_ai_mix: bool = False,
    ) -> dict[str, Any]:
        """Start varied, zero-repeat YouTube Premium music videos directly on Fire TV Cube via DIAL + Lounge.

        - Deduplicates automatic/empty triggers within 20s so double-fired Open Gym never stomps track 1.
        - Resolves all AI mix tracks in parallel and loads them in ONE atomic `setPlaylist` (zero 'Video added' spam).
        """
        if self._cube is None:
            return {"ok": False, "provider": "youtube_cube", "error": "Fire TV Cube YouTube backend not configured"}

        clean_q = str(query or "").strip()
        q_low = clean_q.lower()
        now_mono = time.monotonic()
        with self._lock:
            if not force and not clean_q:
                if self._mix_inflight:
                    return {"ok": True, "provider": "youtube_cube", "deduped": True, "message": "Gym mix already starting"}
                if self._last_mix_res and (now_mono - self._last_mix_ts) < 20.0:
                    return {**self._last_mix_res, "deduped": True}
            self._mix_inflight = True
            recent = set(self._recent_openers)

        try:
            # 1) Check saved Armory playlists by name when a query is supplied
            if clean_q and not force_ai_mix:
                matched_pl: dict[str, Any] | None = None
                with self._lock:
                    for pl in self._playlists:
                        pname = str(pl.get("name") or "").strip().lower()
                        if pname and (pname == q_low or q_low in pname or pname in q_low) and (pl.get("tracks") or []):
                            matched_pl = json.loads(json.dumps(pl))
                            break
                if matched_pl is not None:
                    vids = [str(t.get("videoId") or "") for t in matched_pl.get("tracks") or [] if t.get("videoId")]
                    if vids:
                        random.shuffle(vids)
                        fresh = [v for v in vids if v not in recent]
                        if fresh and vids[0] in recent:
                            vids.remove(fresh[0])
                            vids.insert(0, fresh[0])
                        res = self._cube.play_playlist(vids)
                        if res.get("ok"):
                            self._record_opener(vids[0])
                            out = {
                                "ok": True,
                                "provider": "youtube_cube",
                                "mode": "saved_playlist",
                                "playlistName": matched_pl.get("name"),
                                "videoId": vids[0],
                                "total": len(vids),
                                "message": f"Playing {matched_pl.get('name')} on Cube YouTube",
                            }
                            with self._lock:
                                self._last_mix_ts = time.monotonic()
                                self._last_mix_res = dict(out)
                            return out
                        return {**res, "provider": "youtube_cube"}

            # 2) Specific song / artist / series search (e.g. Big Bootie Mix, Phil Collins In The Air Tonight live)
            if clean_q and not force_ai_mix and not self._is_vibe_or_generic_query(clean_q):
                cands = self._cube.search(clean_q, limit=12)
                ranked = rank_search_results(clean_q, cands, limit=12, prefer_video=True)
                if not ranked:
                    return {"ok": False, "provider": "youtube_cube", "query": clean_q, "error": f"No YouTube results for '{clean_q}'"}
                if hasattr(self._cube, "remember_tracks"):
                    try:
                        self._cube.remember_tracks(ranked[:8])
                    except Exception:
                        pass
                picked = ranked[0]
                if "bootie" in q_low and not re.search(r"\b\d+\b", q_low):
                    top_fresh = [r for r in ranked[:6] if r["videoId"] not in recent]
                    if top_fresh:
                        picked = top_fresh[0]
                queue_vids = [picked["videoId"]]
                for extra in ranked:
                    evid = extra["videoId"]
                    if evid not in queue_vids and len(queue_vids) < 6:
                        queue_vids.append(evid)
                res = self._cube.play_playlist(queue_vids)
                if res.get("ok"):
                    self._record_opener(picked["videoId"])
                    out = {
                        "ok": True,
                        "provider": "youtube_cube",
                        "mode": "search_video",
                        "query": clean_q,
                        "videoId": picked["videoId"],
                        "title": picked.get("title", ""),
                        "total": len(queue_vids),
                        "message": f"Playing {picked.get('title') or clean_q} on Cube YouTube",
                    }
                    with self._lock:
                        self._last_mix_ts = time.monotonic()
                        self._last_mix_res = dict(out)
                    return out
                return {**res, "provider": "youtube_cube"}

            # 3) Empty / Open Gym Option B / Generic workout vibe -> fresh varied Gemini mix in ONE atomic setPlaylist
            with self._lock:
                vibe_idx = self._vibe_idx
                self._vibe_idx = (self._vibe_idx + 1) % len(DEFAULT_GYM_MIX_VIBES)
            if clean_q and clean_q.lower() not in ("music", "workout", "workout music", "workout music mix", "gym", "gym music", "gym mix"):
                vibe_prompt = f"{clean_q} — high-energy gym workout songs with great official or iconic live music videos"
            else:
                vibe_prompt = DEFAULT_GYM_MIX_VIBES[vibe_idx]

            eff_count = max(6, min(20, int(count or 12)))
            specs: list[tuple[str, str]] = []
            ai_fn = self._ai_generate or (lambda p, c: _default_ai_generate(p, c, self._secrets_path))
            try:
                ai_res = ai_fn(vibe_prompt, eff_count)
                raw_tracks = (ai_res.get("tracks") if isinstance(ai_res, dict) else None) or []
                for rt in raw_tracks[:eff_count]:
                    if isinstance(rt, dict) and str(rt.get("title") or "").strip():
                        specs.append((str(rt.get("title") or "").strip(), str(rt.get("artist") or "").strip()))
                random.shuffle(specs)
            except Exception:
                specs = []

            all_vids, initial_title, _ = self._resolve_specs_parallel(specs, recent=recent, max_tracks=eff_count)

            # Bulletproof fallback if Gemini failed or returned no playable videos
            if not all_vids:
                fb_list = list(FALLBACK_GYM_SEARCHES)
                random.shuffle(fb_list)
                fb_specs = [(q_s, "") for q_s in fb_list]
                all_vids, initial_title, _ = self._resolve_specs_parallel(fb_specs, recent=recent, max_tracks=6)

            if not all_vids:
                return {"ok": False, "provider": "youtube_cube", "error": "Could not resolve any YouTube tracks"}

            # ONE single setPlaylist call loads the whole queue atomically -> zero "Video added" corner toasts!
            start_res = self._cube.play_playlist(all_vids)
            if not start_res.get("ok"):
                return {**start_res, "provider": "youtube_cube"}
            self._record_opener(all_vids[0])
            out = {
                "ok": True,
                "provider": "youtube_cube",
                "mode": "ai_mix" if specs else "fallback_mix",
                "videoId": all_vids[0],
                "title": initial_title,
                "total": len(all_vids),
                "message": f"Playing {initial_title} mix on Cube YouTube",
            }
            with self._lock:
                self._last_mix_ts = time.monotonic()
                self._last_mix_res = dict(out)
            return out
        finally:
            with self._lock:
                self._mix_inflight = False
