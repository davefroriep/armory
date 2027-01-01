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
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Callable

DEFAULT_YT_MUSIC_URL = "http://127.0.0.1:26538"
DEFAULT_YT_MUSIC_EXE = Path(r"C:\Users\davef\Tools\YouTubeMusic\app\YouTube Music.exe")
DEFAULT_SECRETS_PATH = Path(r"S:\ArmoryCam\tts_secrets.json")
DEFAULT_GEMINI_MODEL = "gemini-flash-latest"
VALID_MUSIC_TARGETS = ("cube", "pc")
VALID_SEARCH_FILTERS = ("all", "videos", "songs", "artists", "albums", "playlists")
FEATURED_BROWSE_PRIORITY = (
    "workout",
    "energize",
    "hip-hop",
    "rock",
    "pop",
    "dance & electronic",
    "decades",
    "metal",
    "party",
    "feel good",
    "country & americana",
    "chill",
    "r&b & soul",
    "indie & alternative",
    "k-pop",
    "focus",
)

try:
    from .cube_youtube import CubeYouTubeClient, _get_search_pool, get_shared_ytmusic, resize_music_thumb
except ImportError:
    from cube_youtube import CubeYouTubeClient, _get_search_pool, get_shared_ytmusic, resize_music_thumb

_MIX_QUERY_RE = re.compile(r"\b(?:mix|bootie|live|concert|set|remix|mashup|full album|dj|hour)\b", re.I)
_NOVELTY_RE = re.compile(r"\b(?:instrumental|soundfont|karaoke|clean version|mario|8[- ]?bit|midi|slowed|reverb|sped up|nightcore|reaction|review|podcast|bootleg)\b", re.I)
_PROMO_RE = re.compile(r"\b(?:concert\s+premiere|is\s+coming|teaser|trailer|rejects?\s+from|news|announcement)\b", re.I)
_FAN_JUNK_RE = re.compile(
    r"(?:\b(?:legendado|subtitulad[ao]|tradu[çc][ãa]o|sub\s+espa[ñn]ol|letra|lyrics?|lyric\s+video|color\s+coded|dance\s+practice|mirrored|8d\s+audio|10d\s+audio|amv|sample\s+chops?|music\s*reaction|ai\s*cover|bardcore|studio\s+remake|vocal\s+version|backing\s+track|originally\s+performed\s+by|as\s+made\s+famous\s+by|car\s+music|dance\s*challenge|bass\s+boosted)\b|#shorts\b|#musicreaction\b|#aicover\b|삽입곡|한글자막|가사|해석|번역|和訳|歌詞|на\s+русском|перевод)",
    re.I,
)
# Stylized fake bold/italic Unicode fonts used by spam uploaders (e.g. '𝐄𝐦𝐢𝐧𝐞𝐦')
_STYLIZED_SPAM_RE = re.compile(r"[\U0001D400-\U0001D7FF]")
# Real non-Latin scripts (Hangul, CJK, Kana, Cyrillic, Arabic, Hebrew, Thai, Devanagari)
_NON_LATIN_RE = re.compile(
    r"[\u0400-\u04FF\u0590-\u05FF\u0600-\u06FF\u0900-\u097F\u0E00-\u0E7F\u1100-\u11FF\u3040-\u30FF\u3130-\u318F\u3400-\u4DBF\u4E00-\u9FFF\uAC00-\uD7AF]"
)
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
    {"id": "surprise", "label": "Surprise Gym Mix", "icon": "🔥", "query": "", "kind": "ai_mix", "desc": "Fresh 12-video AI mix", "playlistId": ""},
    {"id": "big_bootie", "label": "Big Bootie Mix", "icon": "🎉", "query": "Big Bootie Mix", "kind": "search", "desc": "Official Two Friends drop", "playlistId": ""},
    {"id": "rock_metal", "label": "Rock & Metal", "icon": "🎸", "query": "high energy gym rock alternative and metal lifting anthems", "kind": "ai_mix", "desc": "12 lifting rock videos", "playlistId": ""},
    {"id": "hiphop_90s", "label": "90s / 00s Hip-Hop", "icon": "🎤", "query": "90s and 2000s hip hop rap gym workout bangers", "kind": "ai_mix", "desc": "12 classic rap videos", "playlistId": ""},
    {"id": "edm_mashups", "label": "EDM & Mashups", "icon": "⚡", "query": "high tempo EDM festival dance workout mashups", "kind": "ai_mix", "desc": "12 high-tempo videos", "playlistId": ""},
    {"id": "classic_rock", "label": "Stadium Rock", "icon": "🏟️", "query": "classic stadium rock and iconic live concert anthems", "kind": "ai_mix", "desc": "12 classic & live cuts", "playlistId": ""},
)

TASTE_DECK: tuple[dict[str, str], ...] = (
    # Rock / Alt (5)
    {"id": "linkin_park", "name": "Linkin Park", "genre": "Rock/Alt", "icon": "🎸", "sample": "Numb / Encore · Faint · Bleed It Out"},
    {"id": "foo_fighters", "name": "Foo Fighters", "genre": "Rock/Alt", "icon": "🔥", "sample": "Everlong · The Pretender · My Hero"},
    {"id": "ratm", "name": "Rage Against the Machine", "genre": "Rock/Alt", "icon": "⚡", "sample": "Killing in the Name · Bulls on Parade"},
    {"id": "audioslave", "name": "Audioslave", "genre": "Rock/Alt", "icon": "🤘", "sample": "Show Me How to Live · Cochise"},
    {"id": "rhcp", "name": "Red Hot Chili Peppers", "genre": "Rock/Alt", "icon": "🌶️", "sample": "Can't Stop · Give It Away · Dani California"},
    # Classic / Stadium Rock (5)
    {"id": "acdc", "name": "AC/DC", "genre": "Classic/Stadium Rock", "icon": "⚡", "sample": "Thunderstruck · Back in Black · Shoot to Thrill"},
    {"id": "queen", "name": "Queen", "genre": "Classic/Stadium Rock", "icon": "👑", "sample": "We Will Rock You · Don't Stop Me Now"},
    {"id": "gnr", "name": "Guns N' Roses", "genre": "Classic/Stadium Rock", "icon": "🌹", "sample": "Welcome to the Jungle · Paradise City"},
    {"id": "journey", "name": "Journey", "genre": "Classic/Stadium Rock", "icon": "🏟️", "sample": "Separate Ways · Don't Stop Believin'"},
    {"id": "led_zeppelin", "name": "Led Zeppelin", "genre": "Classic/Stadium Rock", "icon": "🥁", "sample": "Immigrant Song · Whole Lotta Love"},
    # 90s / 00s Hip-Hop (5)
    {"id": "eminem", "name": "Eminem", "genre": "90s/00s Hip-Hop", "icon": "🎤", "sample": "Till I Collapse · Lose Yourself · Cinderella Man"},
    {"id": "jay_z", "name": "Jay-Z", "genre": "90s/00s Hip-Hop", "icon": "💎", "sample": "99 Problems · Encore · Public Service Announcement"},
    {"id": "dmx", "name": "DMX", "genre": "90s/00s Hip-Hop", "icon": "🐕", "sample": "X Gon' Give It to Ya · Ruff Ryders' Anthem"},
    {"id": "50_cent", "name": "50 Cent", "genre": "90s/00s Hip-Hop", "icon": "💰", "sample": "In Da Club · Many Men · Patiently Waiting"},
    {"id": "dre_snoop", "name": "Dr. Dre & Snoop Dogg", "genre": "90s/00s Hip-Hop", "icon": "🎧", "sample": "Still D.R.E. · The Next Episode · Forgot About Dre"},
    # Modern Rap (4)
    {"id": "kendrick", "name": "Kendrick Lamar", "genre": "Modern Rap", "icon": "🏆", "sample": "HUMBLE. · DNA. · Not Like Us"},
    {"id": "travis_scott", "name": "Travis Scott", "genre": "Modern Rap", "icon": "🚀", "sample": "SICKO MODE · FE!N · goosebumps"},
    {"id": "drake", "name": "Drake", "genre": "Modern Rap", "icon": "🦉", "sample": "Nonstop · Energy · Knife Talk"},
    {"id": "future_metro", "name": "Future & Metro Boomin", "genre": "Modern Rap", "icon": "🦅", "sample": "Like That · Superhero · Mask Off"},
    # EDM / Mashups (5)
    {"id": "two_friends", "name": "Two Friends / Big Bootie Mix", "genre": "EDM/Mashups", "icon": "🎉", "sample": "Big Bootie Mix Vol. 21–27 · High-Energy Mashups"},
    {"id": "fred_again", "name": "Fred again..", "genre": "EDM/Mashups", "icon": "🎛️", "sample": "Rumble · Turn On The Lights again.. · leavemealone"},
    {"id": "calvin_harris", "name": "Calvin Harris", "genre": "EDM/Mashups", "icon": "⚡", "sample": "Summer · Feel So Close · Miracle"},
    {"id": "tiesto", "name": "Tiësto", "genre": "EDM/Mashups", "icon": "🔊", "sample": "The Business · Red Lights · 10:35"},
    {"id": "skrillex", "name": "Skrillex", "genre": "EDM/Mashups", "icon": "💥", "sample": "Bangarang · Rumble · Make It Bun Dem"},
    # Metal (4)
    {"id": "metallica", "name": "Metallica", "genre": "Metal", "icon": "🤘", "sample": "Enter Sandman · Master of Puppets · Fuel"},
    {"id": "soad", "name": "System of a Down", "genre": "Metal", "icon": "🔥", "sample": "Chop Suey! · B.Y.O.B. · Toxicity"},
    {"id": "disturbed", "name": "Disturbed", "genre": "Metal", "icon": "⛓️", "sample": "Down with the Sickness · Indestructible · Stricken"},
    {"id": "slipknot", "name": "Slipknot", "genre": "Metal", "icon": "🎭", "sample": "Duality · Psychosocial · Before I Forget"},
    # Country (3)
    {"id": "morgan_wallen", "name": "Morgan Wallen", "genre": "Country", "icon": "🤠", "sample": "Whiskey Glasses · Up Down · Last Night"},
    {"id": "luke_combs", "name": "Luke Combs", "genre": "Country", "icon": "🍺", "sample": "Beer Never Broke My Heart · When It Rains It Pours"},
    {"id": "chris_stapleton", "name": "Chris Stapleton", "genre": "Country", "icon": "🎸", "sample": "Parachute · White Horse · Tennessee Whiskey"},
    # Pop-Punk (3)
    {"id": "blink_182", "name": "Blink-182", "genre": "Pop-Punk", "icon": "🛹", "sample": "All The Small Things · Dammit · First Date"},
    {"id": "green_day", "name": "Green Day", "genre": "Pop-Punk", "icon": "💣", "sample": "American Idiot · Basket Case · Holiday"},
    {"id": "fall_out_boy", "name": "Fall Out Boy", "genre": "Pop-Punk", "icon": "🔥", "sample": "Centuries · Sugar, We're Goin Down · My Songs Know"},
    # Live Anthems (2)
    {"id": "phil_collins_live", "name": "Phil Collins (Live)", "genre": "Live Anthems", "icon": "🥁", "sample": "In The Air Tonight (Live) · Sussudio (Live)"},
    {"id": "mumford_live", "name": "Mumford & Sons (Live)", "genre": "Live Anthems", "icon": "🎻", "sample": "I Will Wait (Live) · Little Lion Man (Live)"},
)

_PLAYLIST_ID_RAW_RE = re.compile(r"^(?:(?:PL|RD|OLAK|UU|FL|WL|LL|LM)[A-Za-z0-9_-]{4,96}|[A-Za-z0-9_-]{12,100})$")


def extract_youtube_playlist_id(url_or_id: str) -> str:
    """Extract a YouTube `list=` playlist ID from a URL or validate a raw playlist ID."""
    raw = str(url_or_id or "").strip()
    if not raw:
        return ""
    if "list=" in raw or raw.lower().startswith(("http://", "https://")) or "youtube.com" in raw.lower() or "youtu.be" in raw.lower():
        try:
            candidate = raw if "://" in raw else f"https://{raw}"
            parsed = urllib.parse.urlparse(candidate)
            qs = urllib.parse.parse_qs(parsed.query)
            vals = qs.get("list") or []
            if vals:
                pid = str(vals[0] or "").strip()
                if re.fullmatch(r"[A-Za-z0-9_-]{2,100}", pid):
                    return pid
        except Exception:
            pass
        m = re.search(r"[?&]list=([A-Za-z0-9_-]{2,100})", raw)
        if m:
            return m.group(1)
        return ""
    if _PLAYLIST_ID_RAW_RE.fullmatch(raw):
        return raw
    return ""


def _get_ytmusic() -> Any:
    """Return the process-wide pooled YTMusic proxy to avoid cold visitor-ID + TLS handshakes."""
    return get_shared_ytmusic()


def _default_ytm_factory() -> Any:
    return _get_ytmusic()


def _default_ytm_playlist_loader(playlist_id: str, limit: int = 50) -> dict[str, Any]:
    return _default_ytm_factory().get_playlist(playlist_id, limit=max(1, min(50, int(limit or 50))))


def _fmt_sec_to_dur(sec: Any) -> str:
    try:
        s = max(0, int(round(float(sec or 0))))
    except (TypeError, ValueError):
        return ""
    if s <= 0:
        return ""
    m, r = divmod(s, 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{r:02d}" if h else f"{m}:{r:02d}"


def _extract_ytm_artists(node: Any) -> tuple[str, str]:
    if isinstance(node, list):
        names: list[str] = []
        first_id = ""
        for a in node:
            if isinstance(a, dict):
                nm = str(a.get("name") or "").strip()
                if nm:
                    names.append(nm)
                if not first_id and a.get("id"):
                    first_id = str(a.get("id") or "").strip()
        return ", ".join(names), first_id
    if isinstance(node, str):
        return node.strip(), ""
    return "", ""


def _extract_ytm_thumb(node: Any, fallback_vid: str = "", *, size: int = 226) -> str:
    thumbs = node.get("thumbnails") if isinstance(node, dict) else node
    if isinstance(thumbs, list) and thumbs:
        last = thumbs[-1]
        if isinstance(last, dict) and last.get("url"):
            return resize_music_thumb(str(last.get("url") or "").strip(), size=size)
    if fallback_vid:
        return f"https://i.ytimg.com/vi/{fallback_vid}/mqdefault.jpg"
    return ""


def build_taste_prompt_notes(taste: dict[str, Any] | None) -> str:
    """Build concise, clean listener taste guidance for Gemini playlist prompts."""
    if not isinstance(taste, dict):
        return ""
    parts: list[str] = []
    liked_artists = [str(a).strip() for a in (taste.get("likedArtists") or []) if str(a).strip()][:18]
    if liked_artists:
        parts.append(f"Favorite artists/vibes: {', '.join(liked_artists)}.")
    liked_vids = [v for v in (taste.get("likedVideos") or []) if isinstance(v, dict) and v.get("title")][-8:]
    if liked_vids:
        fav_songs = [
            f"{str(v.get('title') or '').strip()} - {str(v.get('artist') or '').strip()}".strip(" -")
            for v in liked_vids
        ]
        parts.append(f"Recent favorites: {'; '.join(fav_songs)}.")
    custom_inc = str(taste.get("customInclude") or "").strip()[:240]
    if custom_inc:
        parts.append(f"Always welcome / include vibes: {custom_inc}.")
    banned_artists = [str(a).strip() for a in (taste.get("bannedArtists") or []) if str(a).strip()][:25]
    if banned_artists:
        parts.append(f"NEVER include these banned artists: {', '.join(banned_artists)}.")
    banned_vids = [v for v in (taste.get("bannedVideos") or []) if isinstance(v, dict) and v.get("title")][-15:]
    if banned_vids:
        ban_titles = [str(v.get("title") or "").strip() for v in banned_vids if str(v.get("title") or "").strip()]
        if ban_titles:
            parts.append(f"NEVER include these banned tracks: {'; '.join(ban_titles)}.")
    custom_exc = str(taste.get("customExclude") or "").strip()[:240]
    if custom_exc:
        parts.append(f"Strictly avoid: {custom_exc}.")
    if not parts:
        return ""
    return "Listener taste preferences: " + " ".join(parts)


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


def _default_ai_generate(
    prompt: str,
    count: int,
    secrets_path: Path | None = None,
    taste: dict[str, Any] | None = None,
) -> dict[str, Any]:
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
    taste_notes = build_taste_prompt_notes(taste)
    if taste_notes:
        sys_prompt = f"{sys_prompt}\n{taste_notes}"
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


def _best_thumb(node: Any, *, size: int = 96) -> str:
    if not isinstance(node, dict):
        return ""
    thumbs = node.get("thumbnails")
    if not isinstance(thumbs, list):
        thumbs = (node.get("musicThumbnailRenderer") or {}).get("thumbnail", {}).get("thumbnails", [])
    if not isinstance(thumbs, list) or not thumbs:
        return ""
    url = str(thumbs[-1].get("url") or "").strip()
    return resize_music_thumb(url, size=size)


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


def is_foreign_or_fan_junk(
    title: str,
    artist: str = "",
    *,
    query: str = "",
    views: int = 0,
    is_top_card: bool = False,
    is_official_song: bool = False,
) -> tuple[bool, bool]:
    """Return (has_unverified_foreign_rip, has_fan_reupload_junk).

    Mainstream K-pop / international hits (e.g. ROSÉ & Bruno Mars, BLACKPINK, PSY,
    KPop Demon Hunters) with >= 1M views, Top Result status, or official label Song
    metadata are NEVER penalized for Korean/non-Latin characters — only low-view
    fan rips, subtitle uploads, and stylized spam fonts are flagged.
    """
    q = str(query or "").strip()
    t = str(title or "")
    a = str(artist or "")
    q_has_non_latin = bool(q and _NON_LATIN_RE.search(q))
    has_stylized_spam = bool(_STYLIZED_SPAM_RE.search(t) or _STYLIZED_SPAM_RE.search(a))
    user_wants_junk = bool(q and (_FAN_JUNK_RE.search(q) or _NOVELTY_RE.search(q)))
    has_junk = has_stylized_spam or ((not user_wants_junk) and bool(_FAN_JUNK_RE.search(t) or _NOVELTY_RE.search(t)))

    has_non_latin = bool(_NON_LATIN_RE.search(t) or _NON_LATIN_RE.search(a))
    mainstream_legit = is_top_card or views >= 1_000_000 or is_official_song
    has_foreign_rip = (not q_has_non_latin) and has_non_latin and (not mainstream_legit)
    return has_foreign_rip, has_junk


def rank_search_results(
    query: str,
    candidates: list[dict[str, Any]],
    limit: int = 12,
    *,
    prefer_video: bool = False,
) -> list[dict[str, Any]]:
    """Deduplicate and rank YouTube Music search results cleanly by relevance, hygiene, and views."""
    q_low = str(query or "").strip().lower()
    want_mix = bool(_MIX_QUERY_RE.search(q_low))
    q_tokens = [t for t in re.findall(r"[a-z0-9]+", q_low) if len(t) >= 2]
    user_wants_novelty = bool(_NOVELTY_RE.search(q_low))
    user_wants_promo = bool(_PROMO_RE.search(q_low))
    user_wants_junk = bool(_FAN_JUNK_RE.search(q_low))

    dedup: dict[str, dict[str, Any]] = {}
    for idx, raw in enumerate(candidates):
        vid = str(raw.get("videoId") or "").strip()
        if not vid or not _VIDEO_ID_RE.match(vid):
            continue
        title = str(raw.get("title") or "").strip()
        artist = str(raw.get("artist") or "").strip()
        album = str(raw.get("album") or "").strip()
        kind = str(raw.get("kind") or "Song").strip()
        raw_sub = str(raw.get("_rawSub") or "").lower()
        kl = kind.lower()
        is_top = bool(raw.get("isTopCard"))
        views = parse_view_count(str(raw.get("plays") or ""))
        is_official_song = (kl == "song" and bool(album or raw.get("albumId")))

        if kl in ("episode", "podcast"):
            score = -40.0
        else:
            score = 0.0

        if is_top:
            score += 14.0

        if prefer_video:
            if kl == "video":
                score += 10.0 if want_mix else 6.5
            elif kl == "song":
                score += 2.0 if want_mix else 4.5
        else:
            if kl == "song":
                score += 2.0 if want_mix else 9.0
            elif kl == "video":
                score += 9.0 if want_mix else 2.0

        hay = f"{title} {artist} {album} {raw_sub}".lower()
        title_artist_low = f"{title} {artist} {album}".lower()
        if q_tokens:
            hit_ta = sum(1 for t in q_tokens if t in title_artist_low)
            hit_any = sum(1 for t in q_tokens if t in hay)
            score += hit_ta * 5.0 + hit_any * 1.0
            if hit_ta == len(q_tokens):
                score += 10.0
            elif hit_ta * 2 < len(q_tokens):
                # Soundtrack/franchise queries (e.g. "KPop Demon Hunters" -> "Golden" 3.3B)
                # return massive official YouTube Music hits whose title omits the movie name.
                score -= 3.0 if (views >= 50_000_000 and idx < 10) else 12.0

        if not user_wants_novelty and _NOVELTY_RE.search(title):
            score -= 22.0
        if not user_wants_promo and _PROMO_RE.search(title):
            score -= 14.0
        if not user_wants_junk and _FAN_JUNK_RE.search(title):
            score -= 24.0
        if _STYLIZED_SPAM_RE.search(title) or _STYLIZED_SPAM_RE.search(artist):
            score -= 24.0
        has_foreign_rip, _ = is_foreign_or_fan_junk(
            title,
            artist,
            query=query,
            views=views,
            is_top_card=is_top,
            is_official_song=is_official_song,
        )
        if has_foreign_rip:
            score -= 32.0
        if title.count("#") >= 2:
            score -= 10.0

        dur_text = str(raw.get("duration") or "")
        dur_sec = _parse_duration_sec(dur_text)
        if want_mix and 0 < dur_sec < 65:
            score -= 8.0

        # Strong logarithmic view-count ranking among matching results (official 50M-1B tracks rise cleanly)
        if views >= 1_000:
            score += min(14.0, 2.2 * max(0.0, math.log10(float(views)) - 3.0))
        elif 0 < views < 5_000:
            score -= 5.0

        # Preserve slight preference for original YouTube Music ranking order on ties
        score -= idx * 0.08

        cand_entry = {
            "resultType": "track",
            "videoId": vid,
            "title": title,
            "artist": artist,
            "artistId": str(raw.get("artistId") or "").strip(),
            "album": str(raw.get("album") or "").strip(),
            "albumId": str(raw.get("albumId") or "").strip(),
            "kind": kind,
            "duration": dur_text,
            "durationSec": dur_sec,
            "plays": str(raw.get("plays") or ""),
            "year": str(raw.get("year") or "").strip(),
            "thumb": str(raw.get("thumb") or ""),
            "_score": score,
        }
        prev = dedup.get(vid)
        if prev is None or score > prev["_score"]:
            if prev is not None:
                if not cand_entry["plays"] and prev.get("plays"):
                    cand_entry["plays"] = prev["plays"]
                if not cand_entry["year"] and prev.get("year"):
                    cand_entry["year"] = prev["year"]
            dedup[vid] = cand_entry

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
        playlist_loader: Callable[[str, int], dict[str, Any]] | None = None,
        ytm_factory: Callable[[], Any] | None = None,
        adb_keyevent_fn: Callable[[str], dict[str, Any]] | None = None,
    ) -> None:
        self.base_url = str(base_url or DEFAULT_YT_MUSIC_URL).rstrip("/")
        self.root_dir = Path(root_dir) if root_dir is not None else None
        self.playlists_path = (self.root_dir / "music_playlists.json") if self.root_dir is not None else None
        self.target_path = (self.root_dir / "music_target.json") if self.root_dir is not None else None
        self.recent_path = (self.root_dir / "music_recent_openers.json") if self.root_dir is not None else None
        self.taste_path = (self.root_dir / "music_taste.json") if self.root_dir is not None else None
        self.settings_path = (self.root_dir / "music_settings.json") if self.root_dir is not None else None
        self.prebaked_path = (self.root_dir / "music_prebaked_mix.json") if self.root_dir is not None else None
        self.app_exe = Path(app_exe) if app_exe is not None else DEFAULT_YT_MUSIC_EXE
        self._secrets_path = secrets_path or DEFAULT_SECRETS_PATH
        self._http_req = http_req or _default_http_req
        self._ai_generate = ai_generate
        self._launch_fn = launch_fn or _default_launch_app
        self._playlist_loader = playlist_loader or _default_ytm_playlist_loader
        self._ytm_factory = ytm_factory or _default_ytm_factory
        self._has_custom_ytm = ytm_factory is not None
        self._adb_keyevent_fn = adb_keyevent_fn
        self._allow_radio_autofill = bool(allow_network)
        self._browse_cache: dict[str, tuple[float, Any]] = {}
        self._browse_prewarm_inflight: bool = False
        self._lock = threading.RLock()
        self._playlists: list[dict[str, Any]] = []
        self._building: dict[str, dict[str, Any]] = {}
        self._recent_openers: list[str] = []
        self._vibe_idx: int = 0
        self._mix_inflight: bool = False
        self._last_mix_ts: float = 0.0
        self._last_mix_res: dict[str, Any] | None = None
        self._prebaked_mix: dict[str, Any] | None = None
        self._prebake_inflight: bool = False
        self._autofill_inflight: bool = False
        self._radio_pad_inflight: bool = False
        self._last_autofill_ts: float = 0.0
        self._cleared_queue_ts: float = 0.0
        self._taste: dict[str, Any] = self._default_taste()
        self._settings: dict[str, Any] = self._default_settings()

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
        self._load_prebaked_mix()
        if allow_network and self._cube is not None:
            self._schedule_prebake_gym_mix(delay_sec=18.0)
        if allow_network and not self._has_custom_ytm:
            self._schedule_prewarm_browse_home(delay_sec=2.5)
        self._load_taste()
        self._load_settings()
        self._seed_cube_meta_from_playlists()

    @staticmethod
    def _default_taste() -> dict[str, Any]:
        return {
            "likedVideos": [],
            "bannedVideos": [],
            "likedArtists": [],
            "bannedArtists": [],
            "customInclude": "",
            "customExclude": "",
        }

    @staticmethod
    def _default_settings() -> dict[str, Any]:
        return {
            "openGymMix": "surprise",
            "autoHideSec": 10,
            "showTargetToggle": False,
            "showWallboardNowPlaying": True,
            "quickMixes": [dict(m) for m in QUICK_MIX_PRESETS],
        }

    @staticmethod
    def _dedup_str_list(items: Any, *, limit: int = 120) -> list[str]:
        if not isinstance(items, (list, tuple)):
            return []
        out: list[str] = []
        seen: set[str] = set()
        for raw in items:
            s = re.sub(r"\s+", " ", str(raw or "")).strip()[:120]
            if not s:
                continue
            key = s.lower()
            if key in seen:
                continue
            seen.add(key)
            out.append(s)
            if len(out) >= limit:
                break
        return out

    @staticmethod
    def _normalize_quick_mixes(raw_list: Any) -> list[dict[str, Any]]:
        if not isinstance(raw_list, list):
            return [dict(m) for m in QUICK_MIX_PRESETS]
        out: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        for idx, item in enumerate(raw_list[:6]):
            if not isinstance(item, dict):
                continue
            label = str(item.get("label") or "").strip()[:48]
            if not label:
                continue
            raw_id = re.sub(r"[^a-z0-9_-]+", "_", str(item.get("id") or label).strip().lower()).strip("_")[:40]
            mid = raw_id or f"mix_{idx + 1}"
            if mid in seen_ids:
                mid = f"{mid[:34]}_{idx + 1}"
            seen_ids.add(mid)
            playlist_id = str(item.get("playlistId") or "").strip()[:48]
            raw_kind = str(item.get("kind") or ("playlist" if playlist_id else "ai_mix")).strip().lower()
            kind = raw_kind if raw_kind in ("ai_mix", "search", "playlist") else ("playlist" if playlist_id else "ai_mix")
            out.append({
                "id": mid,
                "label": label,
                "icon": (str(item.get("icon") or "🎵").strip()[:8] or "🎵"),
                "query": str(item.get("query") or "").strip()[:200],
                "kind": kind,
                "desc": str(item.get("desc") or "").strip()[:80],
                "playlistId": playlist_id,
            })
        return out if out else [dict(m) for m in QUICK_MIX_PRESETS]

    def _load_taste(self) -> None:
        if self.taste_path is None or not self.taste_path.is_file():
            return
        try:
            raw = json.loads(self.taste_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return
            liked_vids: list[dict[str, Any]] = []
            seen_l: set[str] = set()
            for v in raw.get("likedVideos") or []:
                if not isinstance(v, dict):
                    continue
                vid = str(v.get("videoId") or "").strip()
                if not vid or not _VIDEO_ID_RE.match(vid) or vid in seen_l:
                    continue
                seen_l.add(vid)
                liked_vids.append({
                    "videoId": vid,
                    "title": str(v.get("title") or vid).strip()[:160],
                    "artist": str(v.get("artist") or "").strip()[:120],
                    "thumb": str(v.get("thumb") or "").strip(),
                    "addedAtMs": int(v.get("addedAtMs") or 0),
                })
            banned_vids: list[dict[str, Any]] = []
            seen_b: set[str] = set()
            for v in raw.get("bannedVideos") or []:
                if not isinstance(v, dict):
                    continue
                vid = str(v.get("videoId") or "").strip()
                if not vid or not _VIDEO_ID_RE.match(vid) or vid in seen_b:
                    continue
                seen_b.add(vid)
                banned_vids.append({
                    "videoId": vid,
                    "title": str(v.get("title") or vid).strip()[:160],
                    "artist": str(v.get("artist") or "").strip()[:120],
                    "bannedAtMs": int(v.get("bannedAtMs") or 0),
                })
            with self._lock:
                self._taste = {
                    "likedVideos": liked_vids,
                    "bannedVideos": banned_vids,
                    "likedArtists": self._dedup_str_list(raw.get("likedArtists")),
                    "bannedArtists": self._dedup_str_list(raw.get("bannedArtists")),
                    "customInclude": str(raw.get("customInclude") or "").strip()[:400],
                    "customExclude": str(raw.get("customExclude") or "").strip()[:400],
                }
        except Exception:
            pass

    def _save_taste_locked(self) -> None:
        if self.taste_path is None:
            return
        try:
            self.taste_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.taste_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(self._taste, indent=2), encoding="utf-8")
            tmp.replace(self.taste_path)
        except Exception:
            pass

    def _load_settings(self) -> None:
        if self.settings_path is None or not self.settings_path.is_file():
            return
        try:
            raw = json.loads(self.settings_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return
            base = self._default_settings()
            ogm = str(raw.get("openGymMix") or base["openGymMix"]).strip()[:80]
            try:
                ah = max(0, min(600, int(round(float(raw.get("autoHideSec", base["autoHideSec"]))))))
            except (TypeError, ValueError):
                ah = base["autoHideSec"]
            with self._lock:
                self._settings = {
                    "openGymMix": ogm or "surprise",
                    "autoHideSec": ah,
                    "showTargetToggle": bool(raw.get("showTargetToggle", base["showTargetToggle"])),
                    "showWallboardNowPlaying": bool(raw.get("showWallboardNowPlaying", base["showWallboardNowPlaying"])),
                    "quickMixes": self._normalize_quick_mixes(raw.get("quickMixes")),
                }
        except Exception:
            pass

    def _save_settings_locked(self) -> None:
        if self.settings_path is None:
            return
        try:
            self.settings_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.settings_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(self._settings, indent=2), encoding="utf-8")
            tmp.replace(self.settings_path)
        except Exception:
            pass

    def get_settings(self) -> dict[str, Any]:
        with self._lock:
            return json.loads(json.dumps(self._settings))

    def update_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(patch, dict):
            return {"ok": False, "error": "Invalid settings payload"}
        with self._lock:
            cur = json.loads(json.dumps(self._settings))
            if "openGymMix" in patch:
                ogm = str(patch.get("openGymMix") or "").strip()[:80]
                cur["openGymMix"] = ogm or "surprise"
            if "autoHideSec" in patch:
                try:
                    raw_ah = float(patch.get("autoHideSec"))  # type: ignore[arg-type]
                except (TypeError, ValueError):
                    return {"ok": False, "error": "Invalid autoHideSec value"}
                cur["autoHideSec"] = max(0, min(600, int(round(raw_ah))))
            if "showTargetToggle" in patch:
                cur["showTargetToggle"] = bool(patch.get("showTargetToggle"))
            if "showWallboardNowPlaying" in patch:
                cur["showWallboardNowPlaying"] = bool(patch.get("showWallboardNowPlaying"))
            if bool(patch.get("resetQuickMixes")):
                cur["quickMixes"] = [dict(m) for m in QUICK_MIX_PRESETS]
            elif "quickMixes" in patch:
                if not isinstance(patch.get("quickMixes"), list):
                    return {"ok": False, "error": "Invalid quickMixes list"}
                cur["quickMixes"] = self._normalize_quick_mixes(patch.get("quickMixes"))
            self._settings = cur
            self._save_settings_locked()
            return {"ok": True, "settings": json.loads(json.dumps(self._settings))}

    def _is_video_liked(self, video_id: str) -> bool:
        vid = str(video_id or "").strip()
        if not vid:
            return False
        with self._lock:
            return any(str(v.get("videoId")) == vid for v in self._taste.get("likedVideos") or [])

    def _is_spec_banned(self, title: str, artist: str) -> bool:
        t_low = str(title or "").strip().lower()
        a_low = str(artist or "").strip().lower()
        hay = f"{a_low} {t_low}".strip()
        with self._lock:
            banned_artists = [str(a).strip().lower() for a in (self._taste.get("bannedArtists") or []) if len(str(a).strip()) >= 2]
        for ba in banned_artists:
            if ba in a_low or (hay and re.search(rf"\b{re.escape(ba)}\b", hay)):
                return True
        return False

    def _is_track_banned(self, cand: dict[str, Any]) -> bool:
        if not isinstance(cand, dict):
            return False
        vid = str(cand.get("videoId") or "").strip()
        with self._lock:
            if vid and any(str(v.get("videoId")) == vid for v in self._taste.get("bannedVideos") or []):
                return True
        return self._is_spec_banned(str(cand.get("title") or ""), str(cand.get("artist") or ""))

    def _taste_summary(self, current_video_id: str = "") -> dict[str, Any]:
        with self._lock:
            liked_vids = list(self._taste.get("likedVideos") or [])
            banned_vids = [dict(v) for v in (self._taste.get("bannedVideos") or [])]
            liked_artists = list(self._taste.get("likedArtists") or [])
            banned_artists = list(self._taste.get("bannedArtists") or [])
        cur = str(current_video_id or "").strip()
        return {
            "currentLiked": bool(cur and any(str(v.get("videoId")) == cur for v in liked_vids)),
            "likedCount": len(liked_vids),
            "bannedCount": len(banned_vids),
            "likedArtists": liked_artists,
            "bannedArtists": banned_artists,
            "bannedVideos": banned_vids,
        }

    def get_taste(self) -> dict[str, Any]:
        with self._lock:
            snap = json.loads(json.dumps(self._taste))
        return {
            "ok": True,
            **snap,
            "deck": [dict(d) for d in TASTE_DECK],
        }

    def save_taste(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            return {"ok": False, "error": "Invalid taste payload"}
        action = str(payload.get("action") or "").strip().lower()
        if not action and any(k in payload for k in ("likedArtists", "bannedArtists", "customInclude", "customExclude")):
            action = "set_lists"
        with self._lock:
            if action == "save_round":
                add_liked = self._dedup_str_list(payload.get("likedArtists"))
                add_banned = self._dedup_str_list(payload.get("bannedArtists"))
                add_liked_low = {a.lower() for a in add_liked}
                add_banned_low = {a.lower() for a in add_banned}
                cur_liked = [a for a in self._taste["likedArtists"] if a.lower() not in add_banned_low]
                cur_banned = [a for a in self._taste["bannedArtists"] if a.lower() not in add_liked_low]
                self._taste["likedArtists"] = self._dedup_str_list([*cur_liked, *add_liked])
                self._taste["bannedArtists"] = self._dedup_str_list([*cur_banned, *add_banned])
                if "customInclude" in payload:
                    self._taste["customInclude"] = str(payload.get("customInclude") or "").strip()[:400]
                if "customExclude" in payload:
                    self._taste["customExclude"] = str(payload.get("customExclude") or "").strip()[:400]
            elif action == "unban_video":
                vid = str(payload.get("videoId") or "").strip()
                if not vid:
                    return {"ok": False, "error": "videoId is required"}
                self._taste["bannedVideos"] = [
                    v for v in self._taste["bannedVideos"] if str(v.get("videoId")) != vid
                ]
            elif action == "unban_artist":
                artist = str(payload.get("artist") or "").strip().lower()
                if not artist:
                    return {"ok": False, "error": "artist is required"}
                self._taste["bannedArtists"] = [
                    a for a in self._taste["bannedArtists"] if str(a).strip().lower() != artist
                ]
            elif action == "set_lists":
                if "likedArtists" in payload:
                    self._taste["likedArtists"] = self._dedup_str_list(payload.get("likedArtists"))
                if "bannedArtists" in payload:
                    self._taste["bannedArtists"] = self._dedup_str_list(payload.get("bannedArtists"))
                banned_low = {a.lower() for a in self._taste["bannedArtists"]}
                self._taste["likedArtists"] = [a for a in self._taste["likedArtists"] if a.lower() not in banned_low]
                if "customInclude" in payload:
                    self._taste["customInclude"] = str(payload.get("customInclude") or "").strip()[:400]
                if "customExclude" in payload:
                    self._taste["customExclude"] = str(payload.get("customExclude") or "").strip()[:400]
            elif action == "reset":
                self._taste = self._default_taste()
            else:
                return {"ok": False, "error": f"Unknown taste action: {action}"}
            self._save_taste_locked()
            snap = json.loads(json.dumps(self._taste))
        taste_full = {"ok": True, **snap, "deck": [dict(d) for d in TASTE_DECK]}
        return {"ok": True, "action": action, **snap, "taste": taste_full}

    def get_current_track(self) -> dict[str, Any] | None:
        """Read currently playing song on active target (`cube` or `pc`), returning normalized track or None."""
        if self.get_target() == "cube" and self._cube is not None:
            try:
                st = self._cube.get_state()
                s = st.get("song") if isinstance(st, dict) else None
                if isinstance(s, dict) and s.get("videoId"):
                    return self._norm_track(s)
            except Exception:
                return None
            return None
        try:
            sc, rc = self._call("GET", "/api/v1/song", timeout=1.5)
            if sc == 200 and rc:
                s = json.loads(rc)
                if isinstance(s, dict) and s.get("videoId"):
                    return self._norm_track(s)
        except Exception:
            pass
        return None

    def _ensure_gym_bangers_playlist_locked(self) -> dict[str, Any]:
        for pl in self._playlists:
            if str(pl.get("name") or "").strip().lower() == "gym bangers":
                return pl
        now_ms = int(time.time() * 1000)
        pl = {
            "id": f"pl_{uuid.uuid4().hex[:10]}",
            "name": "Gym Bangers",
            "prompt": "Auto-saved liked gym tracks",
            "createdAtMs": now_ms,
            "updatedAtMs": now_ms,
            "tracks": [],
        }
        self._playlists.insert(0, pl)
        self._save_playlists_locked()
        return pl

    def like_track(self, track: dict[str, Any] | None = None) -> dict[str, Any]:
        """Toggle like on current (or supplied) track; auto-adds newly liked Cube tracks to 'Gym Bangers'."""
        nt = self._norm_track(track) if isinstance(track, dict) else self.get_current_track()
        if nt is None:
            return {"ok": False, "error": "No song currently playing"}
        vid = nt["videoId"]
        now_ms = int(time.time() * 1000)
        target = self.get_target()

        if target == "pc":
            try:
                self._call("POST", "/api/v1/like", timeout=1.6)
            except Exception:
                pass

        with self._lock:
            existing = [v for v in self._taste["likedVideos"] if str(v.get("videoId")) == vid]
            if existing:
                self._taste["likedVideos"] = [v for v in self._taste["likedVideos"] if str(v.get("videoId")) != vid]
                liked = False
            else:
                self._taste["likedVideos"].append({
                    "videoId": vid,
                    "title": nt["title"],
                    "artist": nt["artist"],
                    "thumb": nt["thumb"],
                    "addedAtMs": now_ms,
                })
                self._taste["bannedVideos"] = [v for v in self._taste["bannedVideos"] if str(v.get("videoId")) != vid]
                liked = True
            self._save_taste_locked()

            if liked and target == "cube":
                gb = self._ensure_gym_bangers_playlist_locked()
                tracks = gb.setdefault("tracks", [])
                if not any(str(t.get("videoId")) == vid for t in tracks):
                    tracks.append(dict(nt))
                    gb["updatedAtMs"] = now_ms
                    self._save_playlists_locked()

        if liked and self._cube is not None and hasattr(self._cube, "remember_tracks"):
            try:
                self._cube.remember_tracks([nt])
            except Exception:
                pass

        return {
            "ok": True,
            "liked": liked,
            "track": nt,
            "taste": self.get_taste(),
        }

    def dislike_track(self, track: dict[str, Any] | None = None, *, skip: bool = True) -> dict[str, Any]:
        """Ban current (or supplied) track from AI/search picks, remove from likes, and optionally skip immediately."""
        nt = self._norm_track(track) if isinstance(track, dict) else self.get_current_track()
        if nt is None:
            return {"ok": False, "error": "No song currently playing"}
        vid = nt["videoId"]
        now_ms = int(time.time() * 1000)

        with self._lock:
            self._taste["likedVideos"] = [v for v in self._taste["likedVideos"] if str(v.get("videoId")) != vid]
            self._taste["bannedVideos"] = [v for v in self._taste["bannedVideos"] if str(v.get("videoId")) != vid]
            self._taste["bannedVideos"].append({
                "videoId": vid,
                "title": nt["title"],
                "artist": nt["artist"],
                "bannedAtMs": now_ms,
            })
            self._save_taste_locked()

        if self.get_target() == "pc":
            try:
                self._call("POST", "/api/v1/dislike", timeout=1.6)
            except Exception:
                pass

        skipped = False
        if skip:
            try:
                nxt_res = self.control("next")
                skipped = bool(nxt_res.get("ok"))
            except Exception:
                skipped = False

        return {
            "ok": True,
            "banned": True,
            "skipped": skipped,
            "track": nt,
            "taste": self.get_taste(),
        }

    def _run_ai_generate(self, prompt: str, count: int) -> dict[str, Any]:
        with self._lock:
            taste_snap = json.loads(json.dumps(self._taste))
        if self._ai_generate is None:
            return _default_ai_generate(prompt, count, self._secrets_path, taste=taste_snap)
        notes = build_taste_prompt_notes(taste_snap)
        eff_prompt = f"{prompt}\n\n{notes}" if notes else prompt
        return self._ai_generate(eff_prompt, count)

    def get_compact_room_music(self, *, timeout: float = 0.5) -> dict[str, Any]:
        """Fast, non-blocking compact music snapshot for `/api/room/state` (never blocks >1s)."""
        target = self.get_target()
        online = False
        title = ""
        artist = ""
        vid = ""
        is_paused = True

        if target == "cube" and self._cube is not None:
            if isinstance(self._cube, CubeYouTubeClient):
                # Read live Lounge-event state directly under lock (0 network latency)
                with self._cube._lock:
                    online = bool(self._cube._connected)
                    cur_vid = self._cube._video_id if online else ""
                    is_paused = (self._cube._play_state != 1) if online else True
                if cur_vid:
                    meta = self._cube._meta_for(cur_vid)
                    vid = cur_vid
                    title = str(meta.get("title") or "")
                    artist = str(meta.get("artist") or "")
            else:
                try:
                    st = self._cube.get_state()
                    online = bool(st.get("online"))
                    s = st.get("song") if isinstance(st, dict) else None
                    if isinstance(s, dict):
                        vid = str(s.get("videoId") or "")
                        title = str(s.get("title") or "")
                        artist = str(s.get("artist") or "")
                        is_paused = bool(s.get("isPaused", False))
                except Exception:
                    online = False
        else:
            try:
                sc, rc = self._call("GET", "/api/v1/song", timeout=max(0.15, min(0.8, float(timeout))))
                if sc == 200 and rc:
                    online = True
                    s = json.loads(rc)
                    if isinstance(s, dict):
                        vid = str(s.get("videoId") or "")
                        title = str(s.get("title") or "")
                        artist = str(s.get("artist") or "")
                        is_paused = bool(s.get("isPaused", False))
            except Exception:
                online = False

        return {
            "available": True,
            "target": target,
            "online": online,
            "title": title,
            "artist": artist,
            "videoId": vid,
            "isPaused": is_paused,
            "liked": self._is_video_liked(vid),
        }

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

    def set_adb_fallback(self, fn: Callable[[str], dict[str, Any]] | None) -> None:
        """Register an ADB media keyevent fallback used during transient Cube Lounge drops."""
        with self._lock:
            self._adb_keyevent_fn = fn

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
        settings = self.get_settings()
        quick_mixes = list(settings.get("quickMixes") or [])
        if self.get_target() == "cube" and self._cube is not None:
            st = dict(self._cube.get_state())
            cur_vid = str(((st.get("song") or {}) if isinstance(st.get("song"), dict) else {}).get("videoId") or "")
            is_paused = bool(((st.get("song") or {}) if isinstance(st.get("song"), dict) else {}).get("isPaused", True))
            q_list = st.get("queue") if isinstance(st.get("queue"), list) else []
            sel_i = next((i for i, it in enumerate(q_list) if isinstance(it, dict) and it.get("selected")), 0)
            upcoming_cnt = max(0, len(q_list) - sel_i)
            if st.get("online") and cur_vid and not is_paused and 1 <= upcoming_cnt < 18:
                self._maybe_bg_autofill_queue()
            st["target"] = "cube"
            st["availableTargets"] = self.available_targets()
            st["playlists"] = self.list_playlists()
            st["building"] = self._building_snapshot()
            st["quickMixes"] = quick_mixes
            st["settings"] = settings
            st["taste"] = self._taste_summary(cur_vid)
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
                "quickMixes": quick_mixes,
                "settings": settings,
                "taste": self._taste_summary(""),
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

        cur_vid = str((song or {}).get("videoId") or "")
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
            "quickMixes": quick_mixes,
            "settings": settings,
            "taste": self._taste_summary(cur_vid),
            "recent": self._recent_snapshot(),
        }

    def _building_snapshot(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(v) for v in self._building.values()]

    def control(self, action: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """Dispatch a playback or queue control command to active target."""
        act_low = str(action or "").strip().lower()
        if act_low == "clear":
            with self._lock:
                self._cleared_queue_ts = time.monotonic()
        if self.get_target() == "cube" and self._cube is not None:
            if act_low in ("toggle", "play"):
                cur_st = self._cube.get_state()
                if not cur_st.get("online"):
                    # Check DIAL before assuming YouTube is stopped: never hijack an active song
                    # into play_gym_mix(force=True) during a transient Lounge drop!
                    dial_running = False
                    if hasattr(self._cube, "probe_dial"):
                        try:
                            dial = self._cube.probe_dial(force=True)
                            dial_running = bool(isinstance(dial, dict) and dial.get("running"))
                        except Exception:
                            dial_running = False
                    elif str(cur_st.get("cubeState") or "").lower() == "running":
                        dial_running = True
                    if dial_running:
                        reconnected = False
                        if hasattr(self._cube, "ensure_connected"):
                            try:
                                conn = self._cube.ensure_connected(auto_launch=False)
                                reconnected = bool(isinstance(conn, dict) and conn.get("ok"))
                            except Exception:
                                reconnected = False
                        if reconnected:
                            if (
                                isinstance(self._cube, CubeYouTubeClient)
                                and self._cube._loop is not None
                                and self._cube._loop.is_running()
                            ):
                                deadline = time.monotonic() + 0.45
                                while time.monotonic() < deadline:
                                    with self._cube._lock:
                                        if self._cube._video_id or self._cube._play_state in (1, 2, 3):
                                            break
                                    time.sleep(0.05)
                            st2 = self._cube.get_state()
                            if st2.get("online") and st2.get("song"):
                                return self._cube.control(action, payload)
                        adb_fb = self._adb_keyevent_fn
                        if callable(adb_fb):
                            try:
                                fb_res = adb_fb(act_low)
                                if isinstance(fb_res, dict) and fb_res.get("ok"):
                                    return {**fb_res, "action": act_low, "via": "adb_media_keyevent", "target": "cube"}
                            except Exception:
                                pass
                        if reconnected:
                            return self._cube.control(action, payload)
                        return {
                            "ok": False,
                            "target": "cube",
                            "action": act_low,
                            "error": "YouTube is running on Cube; Lounge reconnecting",
                        }
                    return self.play_gym_mix(force=True)
                if not cur_st.get("song"):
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

    def _cache_get(self, key: str, ttl_sec: float) -> Any | None:
        now = time.monotonic()
        with self._lock:
            hit = self._browse_cache.get(key)
            if hit is not None and (now - hit[0]) < ttl_sec:
                return json.loads(json.dumps(hit[1]))
        return None

    def _cache_set(self, key: str, val: Any) -> None:
        now = time.monotonic()
        with self._lock:
            if len(self._browse_cache) > 120:
                oldest = sorted(self._browse_cache.items(), key=lambda kv: kv[1][0])[:40]
                for k, _ in oldest:
                    self._browse_cache.pop(k, None)
            self._browse_cache[key] = (now, json.loads(json.dumps(val)))

    def get_suggestions(self, query: str, limit: int = 8) -> dict[str, Any]:
        """Instant YouTube Music autocomplete suggestions (zero-auth, cached)."""
        q = str(query or "").strip()
        if len(q) < 2:
            return {"ok": True, "query": q, "suggestions": []}
        eff_lim = max(1, min(12, int(limit or 8)))
        ckey = f"sug:{q.lower()}:{eff_lim}"
        cached = self._cache_get(ckey, 180.0)
        if cached is not None:
            return cached
        try:
            ytm = self._ytm_factory()
            raw = ytm.get_search_suggestions(q)
            out: list[str] = []
            seen: set[str] = set()
            for item in raw if isinstance(raw, list) else []:
                s = str(item.get("text") if isinstance(item, dict) else item or "").strip()
                if not s:
                    continue
                k = s.lower()
                if k in seen:
                    continue
                seen.add(k)
                out.append(s)
                if len(out) >= eff_lim:
                    break
            res = {"ok": True, "query": q, "suggestions": out}
            self._cache_set(ckey, res)
            return res
        except Exception as exc:
            return {"ok": False, "query": q, "suggestions": [], "error": str(exc)}

    def search(self, query: str, limit: int = 12, search_filter: str = "all") -> dict[str, Any]:
        q = str(query or "").strip()
        if not q:
            return {"ok": False, "error": "Empty query", "results": []}
        filt = str(search_filter or "all").strip().lower()
        if filt not in VALID_SEARCH_FILTERS:
            filt = "all"

        # Entity browse filters (Artists / Albums / Public Playlists) work cookie-free for both Cube & PC
        if filt in ("artists", "albums", "playlists"):
            ytm_filt = "community_playlists" if filt == "playlists" else filt
            try:
                ytm = self._ytm_factory()
                rows = ytm.search(q, filter=ytm_filt, limit=max(1, min(25, int(limit or 12))))
                items: list[dict[str, Any]] = []
                seen_ids: set[str] = set()
                for row in rows if isinstance(rows, list) else []:
                    if not isinstance(row, dict):
                        continue
                    bid = str(row.get("browseId") or "").strip()
                    if not bid or bid in seen_ids:
                        continue
                    seen_ids.add(bid)
                    thumb = _extract_ytm_thumb(row)
                    if filt == "artists":
                        name = str(row.get("artist") or row.get("name") or row.get("title") or "").strip()
                        if not name:
                            continue
                        items.append({
                            "resultType": "artist",
                            "browseId": bid,
                            "name": name,
                            "title": name,
                            "subscribers": str(row.get("subscribers") or "").strip(),
                            "thumb": thumb,
                        })
                    elif filt == "albums":
                        title = str(row.get("title") or "").strip()
                        if not title:
                            continue
                        art_name, art_id = _extract_ytm_artists(row.get("artists"))
                        items.append({
                            "resultType": "album",
                            "browseId": bid,
                            "title": title,
                            "artist": art_name,
                            "artistId": art_id,
                            "year": str(row.get("year") or "").strip(),
                            "albumType": str(row.get("type") or "Album").strip(),
                            "thumb": thumb,
                        })
                    else:
                        title = str(row.get("title") or "").strip()
                        if not title:
                            continue
                        pl_id = bid[2:] if bid.startswith("VL") and len(bid) > 4 else bid
                        items.append({
                            "resultType": "playlist",
                            "browseId": bid,
                            "playlistId": pl_id,
                            "title": title,
                            "author": str(row.get("author") or "").strip(),
                            "itemCount": str(row.get("itemCount") or "").strip(),
                            "thumb": thumb,
                        })
                return {"ok": True, "query": q, "filter": filt, "target": self.get_target(), "results": items[: max(1, int(limit or 12))]}
            except Exception as exc:
                return {"ok": False, "query": q, "filter": filt, "target": self.get_target(), "error": str(exc), "results": []}

        if self.get_target() == "cube" and self._cube is not None:
            try:
                try:
                    cands = self._cube.search(q, limit=limit, search_filter=filt)
                except TypeError:
                    cands = self._cube.search(q, limit=limit)
                if filt == "videos":
                    v_only = [c for c in cands if str(c.get("kind") or "").lower() == "video"]
                    if v_only:
                        cands = v_only
                elif filt == "songs":
                    s_only = [c for c in cands if str(c.get("kind") or "").lower() == "song"]
                    if s_only:
                        cands = s_only
                ranked = rank_search_results(q, cands, limit=limit, prefer_video=(filt != "songs"))
                if hasattr(self._cube, "remember_tracks"):
                    self._cube.remember_tracks(ranked)
                if hasattr(self._cube, "enrich_tracks_from_cache"):
                    self._cube.enrich_tracks_from_cache(ranked)
                if hasattr(self._cube, "_ensure_song_details_bg"):
                    self._cube._ensure_song_details_bg([r["videoId"] for r in ranked[:5]], max_batch=3)
                return {"ok": True, "query": q, "filter": filt, "target": "cube", "results": ranked}
            except Exception as exc:
                return {"ok": False, "filter": filt, "target": "cube", "error": str(exc), "results": []}
        try:
            code, raw = self._call("POST", "/api/v1/search", {"query": q}, timeout=8.0)
            if code >= 400:
                return {"ok": False, "error": f"Search failed (HTTP {code})", "results": []}
            data = json.loads(raw or "{}")
            cands = _extract_search_candidates(data)
            if filt == "videos":
                v_only = [c for c in cands if str(c.get("kind") or "").lower() == "video"]
                if v_only:
                    cands = v_only
            elif filt == "songs":
                s_only = [c for c in cands if str(c.get("kind") or "").lower() == "song"]
                if s_only:
                    cands = s_only
            ranked = rank_search_results(q, cands, limit=limit, prefer_video=(filt == "videos"))
            return {"ok": True, "query": q, "filter": filt, "target": "pc", "results": ranked}
        except Exception as exc:
            return {"ok": False, "online": False, "error": str(exc), "results": []}

    def _norm_ytm_track_row(self, row: dict[str, Any], *, default_artist: str = "", default_artist_id: str = "", default_thumb: str = "") -> dict[str, Any] | None:
        if not isinstance(row, dict):
            return None
        vid = str(row.get("videoId") or "").strip()
        if not vid or not _VIDEO_ID_RE.match(vid):
            return None
        title = str(row.get("title") or vid).strip()[:160]
        art_name, art_id = _extract_ytm_artists(row.get("artists"))
        if not art_name:
            art_name = str(row.get("artist") or default_artist or "").strip()
        if not art_id:
            art_id = default_artist_id
        album_node = row.get("album")
        album_name = str(album_node.get("name") or "").strip() if isinstance(album_node, dict) else ""
        album_id = str(album_node.get("id") or "").strip() if isinstance(album_node, dict) else ""
        dur = str(row.get("duration") or "").strip()
        if not dur and (row.get("duration_seconds") or row.get("songDuration")):
            dur = _fmt_sec_to_dur(row.get("duration_seconds") or row.get("songDuration"))
        thumb = (
            _extract_ytm_thumb(row, fallback_vid="", size=96)
            or resize_music_thumb(default_thumb, size=96)
            or f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg"
        )
        return {
            "resultType": "track",
            "videoId": vid,
            "title": title,
            "artist": art_name[:120],
            "artistId": art_id,
            "album": album_name,
            "albumId": album_id,
            "duration": dur,
            "plays": str(row.get("views") or "").strip(),
            "thumb": thumb,
        }

    def get_artist_page(self, ref: str) -> dict[str, Any]:
        """Fetch an Artist browse page by `UC...` browseId or artist name string."""
        raw_ref = str(ref or "").strip()
        if not raw_ref:
            return {"ok": False, "error": "Artist reference is required"}
        ckey = f"artist:{raw_ref.lower()}"
        cached = self._cache_get(ckey, 300.0)
        if cached is not None:
            return cached
        try:
            ytm = self._ytm_factory()
            browse_id = raw_ref
            if not re.match(r"^(?:UC|FE|MP)[A-Za-z0-9_-]{8,}$", browse_id):
                # Resolve artist name to top channel browseId
                lookup = ytm.search(raw_ref, filter="artists", limit=3)
                found_id = ""
                for a in lookup if isinstance(lookup, list) else []:
                    if isinstance(a, dict) and a.get("browseId"):
                        found_id = str(a.get("browseId") or "").strip()
                        break
                if not found_id:
                    return {"ok": False, "error": f"Artist not found: {raw_ref}"}
                browse_id = found_id

            data = ytm.get_artist(browse_id)
            if not isinstance(data, dict) or not (data.get("name") or data.get("songs") or data.get("videos")):
                return {"ok": False, "error": f"Artist not found: {raw_ref}"}
            artist_name = str(data.get("name") or raw_ref).strip()
            artist_thumb = _extract_ytm_thumb(data)

            def _norm_tracks(sec_key: str, lim: int) -> list[dict[str, Any]]:
                sec = data.get(sec_key)
                rows = sec.get("results") if isinstance(sec, dict) else []
                out: list[dict[str, Any]] = []
                seen: set[str] = set()
                for r in rows if isinstance(rows, list) else []:
                    nt = self._norm_ytm_track_row(r, default_artist=artist_name, default_artist_id=browse_id)
                    if nt and nt["videoId"] not in seen:
                        seen.add(nt["videoId"])
                        out.append(nt)
                    if len(out) >= lim:
                        break
                return out

            def _norm_releases(sec_key: str, lim: int) -> list[dict[str, Any]]:
                sec = data.get(sec_key)
                rows = sec.get("results") if isinstance(sec, dict) else []
                out: list[dict[str, Any]] = []
                seen: set[str] = set()
                for r in rows if isinstance(rows, list) else []:
                    if not isinstance(r, dict):
                        continue
                    bid = str(r.get("browseId") or "").strip()
                    title = str(r.get("title") or "").strip()
                    if not bid or not title or bid in seen:
                        continue
                    seen.add(bid)
                    out.append({
                        "resultType": "album",
                        "browseId": bid,
                        "title": title,
                        "artist": artist_name,
                        "artistId": browse_id,
                        "year": str(r.get("year") or "").strip(),
                        "albumType": str(r.get("type") or ("Single" if sec_key == "singles" else "Album")).strip(),
                        "thumb": _extract_ytm_thumb(r),
                    })
                    if len(out) >= lim:
                        break
                return out

            songs = _norm_tracks("songs", 10)
            videos = _norm_tracks("videos", 12)
            albums = _norm_releases("albums", 10)
            singles = _norm_releases("singles", 8)

            related: list[dict[str, Any]] = []
            rel_sec = data.get("related")
            rel_rows = rel_sec.get("results") if isinstance(rel_sec, dict) else []
            for r in rel_rows if isinstance(rel_rows, list) else []:
                if not isinstance(r, dict):
                    continue
                rbid = str(r.get("browseId") or "").strip()
                rname = str(r.get("title") or r.get("artist") or r.get("name") or "").strip()
                if rbid and rname:
                    related.append({
                        "resultType": "artist",
                        "browseId": rbid,
                        "name": rname,
                        "subscribers": str(r.get("subscribers") or "").strip(),
                        "thumb": _extract_ytm_thumb(r),
                    })
                if len(related) >= 8:
                    break

            all_tracks = videos + songs if self.get_target() == "cube" else songs + videos
            shuffle_ids: list[str] = []
            seen_s: set[str] = set()
            for t in all_tracks:
                if t["videoId"] not in seen_s and not self._is_track_banned(t):
                    seen_s.add(t["videoId"])
                    shuffle_ids.append(t["videoId"])
            if all_tracks and self._cube is not None and hasattr(self._cube, "remember_tracks"):
                try:
                    self._cube.remember_tracks(all_tracks)
                except Exception:
                    pass

            res = {
                "ok": True,
                "browseId": browse_id,
                "name": artist_name,
                "subscribers": str(data.get("subscribers") or "").strip(),
                "monthlyListeners": str(data.get("monthlyListeners") or "").strip(),
                "thumb": artist_thumb,
                "songs": songs,
                "videos": videos,
                "albums": albums,
                "singles": singles,
                "related": related,
                "shuffleVideoIds": shuffle_ids,
            }
            self._cache_set(ckey, res)
            self._cache_set(f"artist:{browse_id.lower()}", res)
            return res
        except Exception as exc:
            return {"ok": False, "error": f"Could not load artist: {exc}"}

    def get_album_page(self, browse_id: str) -> dict[str, Any]:
        """Fetch an Album / Single tracklist page by `MPRE...` browseId."""
        bid = str(browse_id or "").strip()
        if not bid:
            return {"ok": False, "error": "Album browseId is required"}
        ckey = f"album:{bid}"
        cached = self._cache_get(ckey, 300.0)
        if cached is not None:
            return cached
        try:
            ytm = self._ytm_factory()
            data = ytm.get_album(bid)
            if not isinstance(data, dict) or not data.get("title"):
                return {"ok": False, "error": f"Album not found: {bid}"}
            title = str(data.get("title") or "").strip()
            art_name, art_id = _extract_ytm_artists(data.get("artists"))
            alb_thumb = _extract_ytm_thumb(data)
            tracks: list[dict[str, Any]] = []
            seen: set[str] = set()
            for r in data.get("tracks") or []:
                nt = self._norm_ytm_track_row(
                    r,
                    default_artist=art_name,
                    default_artist_id=art_id,
                    default_thumb=alb_thumb,
                )
                if nt and nt["videoId"] not in seen:
                    seen.add(nt["videoId"])
                    tracks.append(nt)
                if len(tracks) >= 60:
                    break
            if tracks and self._cube is not None and hasattr(self._cube, "remember_tracks"):
                try:
                    self._cube.remember_tracks(tracks)
                except Exception:
                    pass
            res = {
                "ok": True,
                "browseId": bid,
                "title": title,
                "artist": art_name,
                "artistId": art_id,
                "year": str(data.get("year") or "").strip(),
                "albumType": str(data.get("type") or "Album").strip(),
                "duration": str(data.get("duration") or "").strip(),
                "trackCount": int(data.get("trackCount") or len(tracks)),
                "thumb": alb_thumb,
                "tracks": tracks,
            }
            self._cache_set(ckey, res)
            return res
        except Exception as exc:
            return {"ok": False, "error": f"Could not load album: {exc}"}

    def get_public_playlist_page(self, playlist_id: str) -> dict[str, Any]:
        """Fetch tracks from a public YouTube / YouTube Music playlist without saving it locally."""
        raw_pid = str(playlist_id or "").strip()
        if raw_pid.startswith("VL") and len(raw_pid) > 4:
            raw_pid = raw_pid[2:]
        pid = extract_youtube_playlist_id(raw_pid)
        if not pid:
            return {"ok": False, "error": "Invalid YouTube playlist ID"}
        ckey = f"pubpl:{pid}"
        cached = self._cache_get(ckey, 300.0)
        if cached is not None:
            return cached
        try:
            raw_pl = self._playlist_loader(pid, 50)
            if not isinstance(raw_pl, dict):
                return {"ok": False, "error": "Playlist not found"}
            title = str(raw_pl.get("title") or f"Playlist {pid[:10]}").strip()
            author_node = raw_pl.get("author")
            author = str(author_node.get("name") if isinstance(author_node, dict) else author_node or "").strip()
            pl_thumb = _extract_ytm_thumb(raw_pl)
            tracks: list[dict[str, Any]] = []
            seen: set[str] = set()
            for r in raw_pl.get("tracks") or []:
                nt = self._norm_ytm_track_row(r)
                if nt and nt["videoId"] not in seen:
                    seen.add(nt["videoId"])
                    tracks.append(nt)
                if len(tracks) >= 50:
                    break
            if tracks and self._cube is not None and hasattr(self._cube, "remember_tracks"):
                try:
                    self._cube.remember_tracks(tracks)
                except Exception:
                    pass
            res = {
                "ok": True,
                "playlistId": pid,
                "title": title,
                "author": author,
                "thumb": pl_thumb or (tracks[0]["thumb"] if tracks else ""),
                "tracks": tracks,
            }
            self._cache_set(ckey, res)
            return res
        except Exception as exc:
            return {"ok": False, "error": f"Could not load playlist: {exc}"}

    @staticmethod
    def _norm_browse_playlist(raw: Any, *, default_sub: str = "") -> dict[str, Any] | None:
        if not isinstance(raw, dict):
            return None
        raw_pid = str(raw.get("playlistId") or raw.get("browseId") or "").strip()
        if raw_pid.startswith("VL") and len(raw_pid) > 4:
            raw_pid = raw_pid[2:]
        pid = extract_youtube_playlist_id(raw_pid)
        if not pid:
            return None
        title = str(raw.get("title") or "").strip()
        if not title:
            return None
        author_node = raw.get("author")
        author = str(author_node.get("name") if isinstance(author_node, dict) else author_node or "").strip()
        desc = str(raw.get("description") or "").strip()
        sub = desc or author or default_sub
        if sub.lower().startswith("playlist • "):
            sub = sub[len("playlist • "):].strip()
        return {
            "title": title,
            "playlistId": pid,
            "thumb": _extract_ytm_thumb(raw),
            "subtitle": sub[:80],
        }

    @classmethod
    def _norm_charts_payload(cls, raw: Any) -> dict[str, list[dict[str, Any]]]:
        data = raw if isinstance(raw, dict) else {}
        trending_videos: list[dict[str, Any]] = []
        seen_v: set[str] = set()
        raw_vids = data.get("videos")
        vid_items = raw_vids.get("items") if isinstance(raw_vids, dict) else raw_vids
        for r in vid_items or []:
            np = cls._norm_browse_playlist(r, default_sub="US Video Chart")
            if np and np["playlistId"] not in seen_v:
                seen_v.add(np["playlistId"])
                trending_videos.append(np)

        genre_charts: list[dict[str, Any]] = []
        seen_g: set[str] = set()
        raw_gen = data.get("genres")
        gen_items = raw_gen.get("items") if isinstance(raw_gen, dict) else raw_gen
        for r in gen_items or []:
            np = cls._norm_browse_playlist(r, default_sub="US Top 50 Videos")
            if np and np["playlistId"] not in seen_g:
                seen_g.add(np["playlistId"])
                genre_charts.append(np)

        top_albums: list[dict[str, Any]] = []
        top_artists: list[dict[str, Any]] = []
        seen_al: set[str] = set()
        seen_ar: set[str] = set()
        raw_art = data.get("artists")
        art_items = raw_art.get("items") if isinstance(raw_art, dict) else raw_art
        for r in art_items or []:
            if not isinstance(r, dict):
                continue
            bid = str(r.get("browseId") or "").strip()
            title = str(r.get("title") or r.get("artist") or "").strip()
            if not bid or not title:
                continue
            thumb = _extract_ytm_thumb(r)
            sub = str(r.get("subscribers") or "").strip()
            if bid.startswith("MPRE"):
                if bid not in seen_al and len(top_albums) < 16:
                    seen_al.add(bid)
                    top_albums.append({"title": title, "browseId": bid, "thumb": thumb, "subtitle": sub})
            elif bid not in seen_ar and len(top_artists) < 16:
                seen_ar.add(bid)
                top_artists.append({"name": title, "browseId": bid, "thumb": thumb, "subscribers": sub})

        return {
            "trendingVideos": trending_videos,
            "genreCharts": genre_charts,
            "topAlbums": top_albums,
            "topArtists": top_artists,
        }

    def _build_for_you_snapshot(self) -> dict[str, Any]:
        skip_art = {"fire tv youtube", "youtube music", "youtube", "various artists", ""}
        recent = self._recent_snapshot()
        with self._lock:
            taste = json.loads(json.dumps(self._taste))
        artists: list[str] = []
        seen_a: set[str] = set()

        def _clean_artist_name(raw_s: str, *, trusted: bool = False) -> str:
            s = re.sub(r"\s+", " ", str(raw_s or "")).strip()[:64]
            if not s:
                return ""
            s = re.sub(r"\s*[-–—]\s*Topic$", "", s, flags=re.I).strip()
            s = re.sub(r"\s+(?:Official(?:\s+(?:Channel|Music|Video|Artist))?|TV|VEVO)$", "", s, flags=re.I).strip()
            if not trusted:
                # Reject glued YouTube uploader handles (e.g. 'fosterthepeopleVEVO', 'ROLEMODELVEVO', 'hema9qt')
                if re.search(r"vevo$", s, flags=re.I):
                    return ""
                if re.search(r"[a-z]\d+[a-z]", s, flags=re.I):
                    return ""
                # Reject emojis or foreign fan-rip channel names from passive Cube history
                if re.search(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", s):
                    return ""
                if _NON_LATIN_RE.search(s):
                    return ""
            return s

        def _add_artist(raw_a: Any, *, trusted: bool = False) -> None:
            for part in re.split(r",|\bfeat\.?\b|\bft\.?\b", str(raw_a or ""), flags=re.I):
                a = _clean_artist_name(part, trusted=trusted)
                if not a:
                    continue
                low = a.lower()
                if low in skip_art or low in seen_a or len(a) < 2:
                    continue
                seen_a.add(low)
                artists.append(a)
                if len(artists) >= 16:
                    return

        for a in taste.get("likedArtists") or []:
            _add_artist(a, trusted=True)
            if len(artists) >= 16:
                break
        if len(artists) < 16:
            for v in reversed(taste.get("likedVideos") or []):
                if isinstance(v, dict):
                    _add_artist(v.get("artist"), trusted=True)
                if len(artists) >= 16:
                    break
        if len(artists) < 16:
            for r in recent:
                if isinstance(r, dict):
                    _add_artist(r.get("artist"), trusted=False)
                if len(artists) >= 16:
                    break

        liked_tracks: list[dict[str, Any]] = []
        for v in reversed(taste.get("likedVideos") or []):
            if not isinstance(v, dict) or not v.get("videoId"):
                continue
            vid = str(v["videoId"])
            liked_tracks.append({
                "videoId": vid,
                "title": str(v.get("title") or vid),
                "artist": str(v.get("artist") or ""),
                "thumb": resize_music_thumb(str(v.get("thumb") or f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg"), size=96),
            })
            if len(liked_tracks) >= 24:
                break

        return {
            "artists": artists,
            "likedTracks": liked_tracks,
            "tasteStats": {
                "likedCount": len(taste.get("likedVideos") or []),
                "likedArtistsCount": len(taste.get("likedArtists") or []),
                "bannedCount": len(taste.get("bannedVideos") or []) + len(taste.get("bannedArtists") or []),
            },
        }

    def _schedule_prewarm_browse_home(self, *, delay_sec: float = 2.5, country: str = "US") -> None:
        with self._lock:
            if self._browse_prewarm_inflight:
                return
            self._browse_prewarm_inflight = True

        def _worker() -> None:
            try:
                if delay_sec > 0:
                    time.sleep(float(delay_sec))
                self.get_browse_home(country=country, _force_refresh=True)
            except Exception:
                pass
            finally:
                with self._lock:
                    self._browse_prewarm_inflight = False

        threading.Thread(target=_worker, name="ytm-browse-prewarm", daemon=True).start()

    def get_browse_home(self, *, country: str = "US", _force_refresh: bool = False) -> dict[str, Any]:
        """Return live zero-auth YouTube Music Discover payload (Moods, Genres, Workout shelf, US Charts) + local For You."""
        cc = re.sub(r"[^A-Za-z]", "", str(country or "US")).upper()[:2] or "US"
        ckey = f"browse:home:{cc}"
        base = None if _force_refresh else self._cache_get(ckey, 1200.0)
        if base is None and not _force_refresh:
            stale = self._cache_get(ckey, 3600.0)
            if stale is not None:
                base = stale
                if self._allow_radio_autofill and not self._has_custom_ytm:
                    self._schedule_prewarm_browse_home(delay_sec=0.0, country=cc)
        if base is None:
            try:
                def _fetch_cats() -> dict[str, Any]:
                    return self._ytm_factory().get_mood_categories() or {}

                def _fetch_charts() -> dict[str, Any]:
                    return self._ytm_factory().get_charts(cc) or {}

                pool = _get_search_pool()
                fut_cats = pool.submit(_fetch_cats)
                fut_charts = pool.submit(_fetch_charts)
                raw_cats = fut_cats.result(timeout=10.0)
                raw_charts = fut_charts.result(timeout=10.0)

                moods: list[dict[str, Any]] = []
                genres: list[dict[str, Any]] = []
                all_by_low: dict[str, dict[str, Any]] = {}

                if isinstance(raw_cats, dict):
                    for sec_name, sec_items in raw_cats.items():
                        is_genre = "genre" in str(sec_name).lower()
                        bucket = genres if is_genre else moods
                        for item in sec_items or []:
                            if not isinstance(item, dict):
                                continue
                            t = str(item.get("title") or "").strip()
                            p = str(item.get("params") or "").strip()
                            if not t or not p:
                                continue
                            entry = {"title": t, "params": p, "group": "genre" if is_genre else "mood"}
                            bucket.append(entry)
                            all_by_low.setdefault(t.lower(), entry)

                featured: list[dict[str, Any]] = []
                seen_f: set[str] = set()
                for key in FEATURED_BROWSE_PRIORITY:
                    hit = all_by_low.get(key)
                    if hit and hit["params"] not in seen_f:
                        seen_f.add(hit["params"])
                        featured.append(hit)
                for entry in moods + genres:
                    if len(featured) >= 14:
                        break
                    if entry["params"] not in seen_f:
                        seen_f.add(entry["params"])
                        featured.append(entry)

                workout_playlists: list[dict[str, Any]] = []
                wk = all_by_low.get("workout") or (featured[0] if featured else None)
                if wk and wk.get("params"):
                    try:
                        raw_wk = self._ytm_factory().get_mood_playlists(wk["params"]) or []
                        seen_wp: set[str] = set()
                        for r in raw_wk:
                            np = self._norm_browse_playlist(r, default_sub="YouTube Music")
                            if np and np["playlistId"] not in seen_wp:
                                seen_wp.add(np["playlistId"])
                                workout_playlists.append(np)
                            if len(workout_playlists) >= 12:
                                break
                    except Exception:
                        pass

                charts_norm = self._norm_charts_payload(raw_charts)
                base = {
                    "ok": True,
                    "country": cc,
                    "featuredMoods": featured,
                    "moods": moods,
                    "genres": genres,
                    "workoutParams": wk["params"] if wk else "",
                    "workoutPlaylists": workout_playlists,
                    "trendingVideos": charts_norm["trendingVideos"],
                    "genreCharts": charts_norm["genreCharts"],
                    "topAlbums": charts_norm["topAlbums"],
                    "topArtists": charts_norm["topArtists"],
                }
                if moods or genres or workout_playlists or charts_norm["trendingVideos"]:
                    self._cache_set(ckey, base)
            except Exception as exc:
                return {
                    "ok": False,
                    "error": f"Could not load YouTube Music browse: {exc}",
                    "forYou": self._build_for_you_snapshot(),
                }
        out = dict(base)
        out["forYou"] = self._build_for_you_snapshot()
        return out

    def get_browse_category(self, params: str, *, title: str = "") -> dict[str, Any]:
        """Fetch live curated YouTube Music playlists for a Mood or Genre category."""
        clean_p = str(params or "").strip()
        if not clean_p or len(clean_p) > 240:
            return {"ok": False, "error": "Category params are required"}
        ckey = f"browse:cat:{clean_p}"
        cached = self._cache_get(ckey, 1800.0)
        if cached is not None:
            res = dict(cached)
            if title:
                res["title"] = str(title).strip()
            return res
        try:
            raw_list = self._ytm_factory().get_mood_playlists(clean_p) or []
            playlists: list[dict[str, Any]] = []
            seen: set[str] = set()
            for r in raw_list:
                np = self._norm_browse_playlist(r, default_sub="YouTube Music")
                if np and np["playlistId"] not in seen:
                    seen.add(np["playlistId"])
                    playlists.append(np)
                if len(playlists) >= 48:
                    break
            res = {
                "ok": True,
                "params": clean_p,
                "title": str(title or "").strip() or "Category",
                "playlists": playlists,
            }
            if playlists:
                self._cache_set(ckey, res)
            return res
        except Exception as exc:
            return {"ok": False, "error": f"Could not load category: {exc}"}

    def get_browse_charts(self, *, country: str = "US") -> dict[str, Any]:
        """Fetch live YouTube Music charts (US Music Videos, Genre Top 50 Videos, Top Albums/Artists)."""
        cc = re.sub(r"[^A-Za-z]", "", str(country or "US")).upper()[:2] or "US"
        ckey = f"browse:charts:{cc}"
        cached = self._cache_get(ckey, 1800.0)
        if cached is not None:
            return cached
        try:
            raw = self._ytm_factory().get_charts(cc) or {}
            norm = self._norm_charts_payload(raw)
            res = {"ok": True, "country": cc, **norm}
            if norm["trendingVideos"] or norm["genreCharts"] or norm["topAlbums"]:
                self._cache_set(ckey, res)
            return res
        except Exception as exc:
            return {"ok": False, "error": f"Could not load charts: {exc}"}

    def play_public_playlist(self, playlist_id: str, *, shuffle: bool = True) -> dict[str, Any]:
        """Load a public YouTube Music playlist and start playing its videos atomically."""
        page = self.get_public_playlist_page(playlist_id)
        if not page.get("ok"):
            return page
        tracks = page.get("tracks") or []
        vids = [str(t.get("videoId") or "") for t in tracks if isinstance(t, dict) and t.get("videoId")]
        if not vids:
            return {"ok": False, "error": "Playlist has no playable tracks"}
        res = self.play_videos(vids, shuffle=shuffle, tracks=tracks)
        if res.get("ok"):
            res["title"] = page.get("title") or ""
            res["playlistId"] = page.get("playlistId") or ""
        return res

    def play_videos(
        self,
        video_ids: list[str],
        *,
        shuffle: bool = False,
        tracks: list[dict[str, Any]] | None = None,
        async_queue: bool = True,
    ) -> dict[str, Any]:
        """Play an explicit list of video IDs atomically (used by Artist / Album / Public Playlist Play All & Shuffle)."""
        clean: list[str] = []
        seen: set[str] = set()
        for raw_v in video_ids or []:
            vid = str(raw_v or "").strip()
            if vid and _VIDEO_ID_RE.match(vid) and vid not in seen:
                seen.add(vid)
                clean.append(vid)
            if len(clean) >= 50:
                break
        if not clean:
            return {"ok": False, "error": "No valid videoIds supplied"}
        if tracks and self._cube is not None and hasattr(self._cube, "remember_tracks"):
            try:
                norm_t = [nt for t in tracks if isinstance(t, dict) and (nt := self._norm_track(t)) is not None]
                if norm_t:
                    self._cube.remember_tracks(norm_t)
            except Exception:
                pass
        ordered = list(clean)
        if shuffle and len(ordered) > 1:
            random.shuffle(ordered)
        if self.get_target() == "cube" and self._cube is not None:
            res = self._cube.play_playlist(ordered)
            if not res.get("ok"):
                return res
            self._record_opener(ordered[0])
            return {"ok": True, "started": ordered[0], "total": len(ordered), "shuffle": shuffle, "target": "cube"}
        first = self.play_video(ordered[0], mode="now")
        if not first.get("ok"):
            return first
        rest = ordered[1:]
        if rest:
            if async_queue:
                threading.Thread(
                    target=self._queue_remaining_ordered,
                    args=(rest,),
                    name="yt-music-play-list",
                    daemon=True,
                ).start()
            else:
                self._queue_remaining_ordered(rest)
        return {"ok": True, "started": ordered[0], "total": len(ordered), "shuffle": shuffle, "target": "pc"}

    def _can_radio_autofill(self) -> bool:
        if self._has_custom_ytm:
            return True
        if not self._allow_radio_autofill:
            return False
        if self._cube is not None and not isinstance(self._cube, CubeYouTubeClient):
            return False
        return True

    def _fetch_radio_tracks(
        self,
        seed_video_id: str,
        *,
        limit: int = 60,
        exclude: set[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch cookie-free YouTube Music Watch Radio tracks (`RDAMVM...`) for deep scrollable Up Next queues."""
        seed = str(seed_video_id or "").strip()
        if not seed or not _VIDEO_ID_RE.match(seed) or not self._can_radio_autofill():
            return []
        try:
            ytm = self._ytm_factory()
            if not hasattr(ytm, "get_watch_playlist"):
                return []
            wp = ytm.get_watch_playlist(videoId=seed, limit=max(10, min(100, int(limit or 60))), radio=True)
            rows = wp.get("tracks") if isinstance(wp, dict) else []
        except Exception:
            return []
        seen = set(exclude or ())
        out: list[dict[str, Any]] = []
        for r in rows if isinstance(rows, list) else []:
            if not isinstance(r, dict):
                continue
            vid = str(r.get("videoId") or "").strip()
            if not vid or not _VIDEO_ID_RE.match(vid) or vid in seen:
                continue
            art_name, art_id = _extract_ytm_artists(r.get("artists"))
            title = str(r.get("title") or vid).strip()[:160]
            dur = str(r.get("length") or r.get("duration") or "").strip()
            # Prefer smaller first thumbnail to stay light on 941 MB Fire TV WebView RAM
            thumbs = r.get("thumbnail") or r.get("thumbnails")
            thumb = ""
            if isinstance(thumbs, list) and thumbs and isinstance(thumbs[0], dict):
                thumb = resize_music_thumb(str(thumbs[0].get("url") or "").strip(), size=96)
            if not thumb:
                thumb = f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg"
            cand = {
                "videoId": vid,
                "title": title,
                "artist": art_name[:120],
                "artistId": art_id,
                "duration": dur,
                "plays": str(r.get("views") or "").strip(),
                "year": str(r.get("year") or "").strip(),
                "thumb": thumb,
            }
            if self._is_track_banned(cand):
                continue
            r_views = parse_view_count(cand["plays"])
            vtype = str(r.get("videoType") or "").upper()
            has_foreign_rip, has_junk = is_foreign_or_fan_junk(
                title,
                art_name,
                views=r_views,
                is_official_song=(vtype == "MUSIC_VIDEO_TYPE_ATV"),
            )
            if has_foreign_rip or has_junk:
                continue
            seen.add(vid)
            out.append(cand)
            if len(out) >= limit:
                break
        if out and self._cube is not None and hasattr(self._cube, "remember_tracks"):
            try:
                self._cube.remember_tracks(out)
            except Exception:
                pass
        return out

    def _maybe_bg_autofill_queue(self) -> None:
        if not self._can_radio_autofill():
            return
        now = time.monotonic()
        with self._lock:
            if self._autofill_inflight or self._radio_pad_inflight:
                return
            if (now - self._last_autofill_ts) < 35.0:
                return
            if (now - self._cleared_queue_ts) < 60.0:
                return
            self._autofill_inflight = True
            self._last_autofill_ts = now

        def _worker() -> None:
            try:
                self.expand_queue(count=30)
            except Exception:
                pass
            finally:
                with self._lock:
                    self._autofill_inflight = False

        threading.Thread(target=_worker, name="yt-queue-autofill", daemon=True).start()

    def expand_queue(self, count: int = 25) -> dict[str, Any]:
        """Append `count` fresh unbanned radio tracks onto the end of Up Next for endless scrolling."""
        eff = max(5, min(60, int(count or 25)))
        target = self.get_target()
        cur_vid = ""
        existing_ids: list[str] = []
        if target == "cube" and self._cube is not None:
            st = self._cube.get_state()
            s = st.get("song") if isinstance(st, dict) else None
            if isinstance(s, dict):
                cur_vid = str(s.get("videoId") or "").strip()
            q = st.get("queue") if isinstance(st, dict) else []
            existing_ids = [str(it.get("videoId") or "") for it in (q or []) if isinstance(it, dict) and it.get("videoId")]
        else:
            cur_t = self.get_current_track()
            cur_vid = str((cur_t or {}).get("videoId") or "").strip()
            try:
                sq, rq = self._call("GET", "/api/v1/queue", timeout=2.0)
                if sq == 200 and rq:
                    existing_ids = [it["videoId"] for it in parse_queue_items(json.loads(rq))]
            except Exception:
                existing_ids = []

        seed = existing_ids[-1] if existing_ids else cur_vid
        if not seed:
            return {"ok": False, "error": "No song playing to expand queue from"}
        exclude = set(existing_ids)
        if cur_vid:
            exclude.add(cur_vid)
        tracks = self._fetch_radio_tracks(seed, limit=max(eff + 15, 45), exclude=exclude)[:eff]
        if not tracks and cur_vid and seed != cur_vid:
            tracks = self._fetch_radio_tracks(cur_vid, limit=max(eff + 15, 45), exclude=exclude)[:eff]
        if not tracks:
            return {"ok": False, "error": "No additional radio tracks available"}
        new_vids = [t["videoId"] for t in tracks]

        if target == "cube" and self._cube is not None:
            if hasattr(self._cube, "append_videos"):
                res = self._cube.append_videos(new_vids)
                if not res.get("ok"):
                    return res
                return {"ok": True, "added": int(res.get("added", len(new_vids))), "total": int(res.get("total", len(existing_ids) + len(new_vids))), "target": "cube"}
            merged = (existing_ids or ([cur_vid] if cur_vid else [])) + new_vids
            res = self._cube.play_playlist(merged[:100])
            return {"ok": bool(res.get("ok")), "added": len(new_vids), "total": min(100, len(merged)), "target": "cube"}

        added = 0
        for vid in new_vids:
            try:
                code, _ = self._call("POST", "/api/v1/queue", {"videoId": vid, "insertPosition": "INSERT_AT_END"}, timeout=3.0)
                if code < 400:
                    added += 1
            except Exception:
                break
        return {"ok": added > 0, "added": added, "total": len(existing_ids) + added, "target": "pc"}

    def play_video(self, video_id: str, mode: str = "now") -> dict[str, Any]:
        vid = str(video_id or "").strip()
        if not vid or not _VIDEO_ID_RE.match(vid):
            return {"ok": False, "error": "Invalid videoId"}
        m = str(mode or "now").strip().lower()
        if m not in ("now", "next", "end"):
            m = "now"
        if self.get_target() == "cube" and self._cube is not None:
            if m == "now" and self._can_radio_autofill():
                if hasattr(self._cube, "append_videos"):
                    # Start track 1 immediately on Cube, then fetch Watch Radio asynchronously
                    # and atomically replace Up Next off the new song (zero pre-play delay,
                    # zero carryover from any previous queue, and guarded against autofill race).
                    with self._lock:
                        self._radio_pad_inflight = True
                        self._last_autofill_ts = time.monotonic()
                    res = self._cube.play_playlist([vid])
                    if res.get("ok"):
                        self._record_opener(vid)
                        exp_gen = getattr(self._cube, "_playlist_gen", None)

                        def _bg_video_radio() -> None:
                            try:
                                radio = self._fetch_radio_tracks(vid, limit=49, exclude={vid})
                                add_ids = [t["videoId"] for t in radio[:49] if t.get("videoId")]
                                if not add_ids:
                                    return
                                if isinstance(self._cube, CubeYouTubeClient):
                                    with self._cube._lock:
                                        cur_v = self._cube._video_id
                                        cur_g = self._cube._playlist_gen
                                    if (cur_v and cur_v != vid) or (exp_gen is not None and cur_g != exp_gen):
                                        return
                                    self._cube.append_videos(
                                        add_ids,
                                        replace_queue=True,
                                        expected_vid=vid,
                                        expected_gen=exp_gen,
                                    )
                                else:
                                    self._cube.append_videos(add_ids)
                            except Exception:
                                pass
                            finally:
                                with self._lock:
                                    self._radio_pad_inflight = False
                                    self._last_autofill_ts = time.monotonic()

                        threading.Thread(
                            target=_bg_video_radio,
                            name="armory-video-radio-pad",
                            daemon=True,
                        ).start()
                        return {**res, "videoId": vid, "mode": m, "radioAsync": True}
                    with self._lock:
                        self._radio_pad_inflight = False
                    return {**res, "videoId": vid, "mode": m}
                try:
                    # Synchronous fallback for backends without append_videos
                    radio = self._fetch_radio_tracks(vid, limit=49, exclude={vid})
                    if radio:
                        vids = [vid] + [t["videoId"] for t in radio[:49]]
                        res = self._cube.play_playlist(vids)
                        if res.get("ok"):
                            return {**res, "videoId": vid, "mode": m, "radioPadded": len(vids) - 1}
                except Exception:
                    pass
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
        try:
            ai_res = self._run_ai_generate(clean_prompt, eff_count)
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
            vids, _first_title, resolved_tracks = self._resolve_specs_parallel(specs, recent=set(), max_tracks=eff_count, prefer_cube=True)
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
            if self._is_spec_banned(t, a):
                continue
            q = f"{t} {a}".strip()
            sr = self.search(q, limit=4)
            for cand in sr.get("results") or []:
                if self._is_track_banned(cand):
                    continue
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
                    if not self._is_spec_banned(t, a):
                        q = f"{t} {a}".strip()
                        sr = self.search(q, limit=4)
                        picked: dict[str, Any] | None = None
                        for cand in sr.get("results") or []:
                            if self._is_track_banned(cand):
                                continue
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
        active_mixes = self.get_settings().get("quickMixes") or []
        preset = next((m for m in active_mixes if str(m.get("id") or "").lower() == key), None)
        if preset is None:
            return {"ok": False, "error": f"Unknown quick mix: {mix_id}"}
        playlist_id = str(preset.get("playlistId") or "").strip()
        if playlist_id:
            return self.play_playlist(playlist_id, shuffle=True)
        if self.get_target() == "pc":
            if preset.get("kind") == "search" and preset.get("query"):
                sr = self.search(preset["query"], limit=8)
                res_list = [r for r in (sr.get("results") or []) if not self._is_track_banned(r)]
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
        exclude_video_ids: set[str] | None = None,
        prefer_cube: bool | None = None,
    ) -> tuple[list[str], str, list[dict[str, Any]]]:
        """Resolve Gemini track specs into YouTube video IDs in parallel (~0.8s total) for a single setPlaylist."""
        use_cube = (self._cube is not None) if prefer_cube is True else (
            False if prefer_cube is False else (self.get_target() == "cube" and self._cube is not None)
        )
        if not specs:
            return [], "", []

        filtered_specs = [(t_s, a_s) for (t_s, a_s) in specs if not self._is_spec_banned(t_s, a_s)]
        if not filtered_specs:
            return [], "", []

        def _lookup(pair: tuple[str, str]) -> list[dict[str, Any]]:
            t_s, a_s = pair
            q_trk = f"{t_s} {a_s}".strip()
            try:
                if use_cube and self._cube is not None:
                    cands = self._cube.search(q_trk, limit=5)
                    return rank_search_results(q_trk, cands, limit=5, prefer_video=True)
                sr = self.search(q_trk, limit=5)
                return list(sr.get("results") or [])
            except Exception:
                return []

        pool_sz = max(1, min(6, len(filtered_specs)))
        with ThreadPoolExecutor(max_workers=pool_sz, thread_name_prefix="cube-mix-res") as pool:
            results = list(pool.map(_lookup, filtered_specs))

        excluded = set(exclude_video_ids or ())
        vids: list[str] = []
        picked_tracks: list[dict[str, Any]] = []
        first_title = ""
        seen: set[str] = set()
        for (t_s, _a_s), ranked in zip(filtered_specs, results):
            for cand in ranked:
                vid = str(cand.get("videoId") or "").strip()
                if not vid or vid in seen or vid in excluded or self._is_track_banned(cand):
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
        if picked_tracks and self._cube is not None and hasattr(self._cube, "remember_tracks"):
            try:
                self._cube.remember_tracks(picked_tracks)
            except Exception:
                pass
        return vids, first_title, picked_tracks

    def play_similar_to_current(self, count: int = 10) -> dict[str, Any]:
        """Generate a fresh AI mix matching the energy/genre/vibe of the currently playing song."""
        cur = self.get_current_track()
        if cur is None:
            return {"ok": False, "error": "No song currently playing"}
        seed_vid = cur["videoId"]
        seed_title = str(cur.get("title") or seed_vid).strip()
        seed_artist = str(cur.get("artist") or "").strip()
        eff_count = max(4, min(25, int(count or 10)))

        by_clause = f" by {seed_artist}" if (seed_artist and seed_artist.lower() != "fire tv youtube") else ""
        sim_prompt = (
            f"Create a fresh gym playlist of tracks very similar in energy, genre, tempo, and vibe to "
            f"'{seed_title}'{by_clause}. Do NOT include '{seed_title}' itself."
        )
        try:
            ai_res = self._run_ai_generate(sim_prompt, eff_count)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        raw_tracks = (ai_res.get("tracks") if isinstance(ai_res, dict) else None) or []
        specs: list[tuple[str, str]] = []
        for rt in raw_tracks[:eff_count]:
            if isinstance(rt, dict) and str(rt.get("title") or "").strip():
                specs.append((str(rt.get("title") or "").strip(), str(rt.get("artist") or "").strip()))
            elif isinstance(rt, str) and rt.strip():
                specs.append((rt.strip(), ""))
        if not specs:
            return {"ok": False, "error": "AI returned no similar tracks"}

        with self._lock:
            recent = set(self._recent_openers)
        vids, first_title, _picked = self._resolve_specs_parallel(
            specs,
            recent=recent,
            max_tracks=eff_count,
            exclude_video_ids={seed_vid},
        )
        if not vids:
            return {"ok": False, "error": f"Could not resolve similar tracks for '{seed_title}'"}

        target = self.get_target()
        if target == "cube" and self._cube is not None:
            start_res = self._cube.play_playlist(vids)
            if not start_res.get("ok"):
                return {**start_res, "seedTitle": seed_title}
        else:
            first_res = self.play_video(vids[0], mode="now")
            if not first_res.get("ok"):
                return {**first_res, "seedTitle": seed_title}
            if len(vids) > 1:
                self._queue_remaining_ordered(vids[1:])

        self._record_opener(vids[0])
        return {
            "ok": True,
            "seedTitle": seed_title,
            "seedArtist": seed_artist,
            "seedVideoId": seed_vid,
            "videoId": vids[0],
            "title": first_title or vids[0],
            "total": len(vids),
            "target": target,
            "message": f"Playing more like {seed_title}",
        }

    def import_youtube_playlist(self, url_or_id: str, name: str = "") -> dict[str, Any]:
        """Import up to 50 tracks from a public YouTube / YouTube Music playlist URL or ID."""
        pid = extract_youtube_playlist_id(url_or_id)
        if not pid:
            return {"ok": False, "error": "Invalid YouTube playlist URL or ID"}
        try:
            raw_pl = self._playlist_loader(pid, 50)
        except Exception as exc:
            return {"ok": False, "error": f"Could not load YouTube playlist: {exc}"}
        if not isinstance(raw_pl, dict):
            return {"ok": False, "error": "Invalid playlist response from YouTube"}
        raw_tracks = raw_pl.get("tracks")
        if not isinstance(raw_tracks, list) or not raw_tracks:
            return {"ok": False, "error": "Playlist has no tracks"}

        norm_tracks: list[dict[str, Any]] = []
        seen: set[str] = set()
        for row in raw_tracks:
            if not isinstance(row, dict):
                continue
            vid = str(row.get("videoId") or "").strip()
            if not vid or not _VIDEO_ID_RE.match(vid) or vid in seen:
                continue
            artists_val = row.get("artists")
            artist = str(row.get("artist") or "").strip()
            if not artist and isinstance(artists_val, list):
                artist = ", ".join(
                    str(a.get("name") or "").strip()
                    for a in artists_val
                    if isinstance(a, dict) and a.get("name")
                )
            elif not artist and isinstance(artists_val, str):
                artist = artists_val.strip()
            thumb = str(row.get("thumb") or row.get("imageSrc") or "").strip()
            if not thumb:
                thumbs = row.get("thumbnails")
                if isinstance(thumbs, list) and thumbs and isinstance(thumbs[-1], dict):
                    thumb = str(thumbs[-1].get("url") or "").strip()
            dur = str(row.get("duration") or "").strip()
            nt = self._norm_track({
                "videoId": vid,
                "title": str(row.get("title") or vid).strip(),
                "artist": artist,
                "duration": dur,
                "songDuration": row.get("duration_seconds") or row.get("songDuration") or 0,
                "thumb": thumb,
            })
            if nt is not None:
                seen.add(vid)
                norm_tracks.append(nt)
            if len(norm_tracks) >= 50:
                break

        if not norm_tracks:
            return {"ok": False, "error": "Playlist has no tracks"}

        pl_name = str(name or "").strip()[:80] or str(raw_pl.get("title") or "").strip()[:80] or f"YouTube Playlist {pid[:12]}"
        created = self.create_playlist(pl_name, prompt=f"Imported YouTube playlist {pid}", tracks=norm_tracks)
        if not created.get("ok"):
            return created
        if self._cube is not None and hasattr(self._cube, "remember_tracks"):
            try:
                self._cube.remember_tracks(norm_tracks)
            except Exception:
                pass
        pl = created["playlist"]
        return {
            "ok": True,
            "playlist": pl,
            "importedCount": len(pl.get("tracks") or []),
            "sourcePlaylistId": pid,
        }

    def queue_search_next(self, query: str) -> dict[str, Any]:
        """Search for a track/artist (excluding banned tracks) and queue top result up next."""
        q = str(query or "").strip()
        if not q:
            return {"ok": False, "error": "Empty query"}
        sr = self.search(q, limit=10)
        if not sr.get("ok"):
            return sr
        results = [r for r in (sr.get("results") or []) if not self._is_track_banned(r)]
        if not results:
            return {"ok": False, "error": f"No unbanned results for '{q}'"}
        top = results[0]
        vid = str(top.get("videoId") or "").strip()
        title = str(top.get("title") or q).strip()
        artist = str(top.get("artist") or "").strip()
        if self._cube is not None and hasattr(self._cube, "remember_tracks"):
            try:
                self._cube.remember_tracks([top])
            except Exception:
                pass
        pv = self.play_video(vid, mode="next")
        if not pv.get("ok"):
            return {**pv, "videoId": vid, "title": title, "artist": artist}
        return {
            "ok": True,
            "videoId": vid,
            "title": title,
            "artist": artist,
            "target": self.get_target(),
            "message": f"Queued {title} next",
        }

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
                    vids = [
                        str(t.get("videoId") or "")
                        for t in matched_pl.get("tracks") or []
                        if t.get("videoId") and not self._is_track_banned(t)
                    ]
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
                ranked = [
                    r for r in rank_search_results(clean_q, cands, limit=12, prefer_video=True)
                    if not self._is_track_banned(r)
                ]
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

            # 3) Empty / Open Gym / Generic workout vibe -> consume instant pre-baked mix when available!
            is_generic_mix = (
                not clean_q
                or clean_q.lower() in ("music", "workout", "workout music", "workout music mix", "gym", "gym music", "gym mix")
            )
            if is_generic_mix and not force_ai_mix:
                pre = self._pop_fresh_prebaked_mix()
                if pre is not None:
                    pre_vids = list(pre.get("vids") or [])
                    pre_title = str(pre.get("title") or "Gym Mix")
                    start_res = self._cube.play_playlist(pre_vids)
                    if start_res.get("ok"):
                        self._record_opener(pre_vids[0])
                        self._schedule_prebake_gym_mix(delay_sec=4.0)
                        out = {
                            "ok": True,
                            "provider": "youtube_cube",
                            "mode": "prebaked_mix",
                            "videoId": pre_vids[0],
                            "title": pre_title,
                            "total": len(pre_vids),
                            "message": f"Playing {pre_title} mix on Cube YouTube",
                        }
                        with self._lock:
                            self._last_mix_ts = time.monotonic()
                            self._last_mix_res = dict(out)
                        return out
                    return {**start_res, "provider": "youtube_cube"}

            with self._lock:
                vibe_idx = self._vibe_idx
                self._vibe_idx = (self._vibe_idx + 1) % len(DEFAULT_GYM_MIX_VIBES)
            if not is_generic_mix:
                vibe_prompt = f"{clean_q} — high-energy gym workout songs with great official or iconic live music videos"
            else:
                vibe_prompt = DEFAULT_GYM_MIX_VIBES[vibe_idx]

            eff_count = max(6, min(20, int(count or 12)))
            specs: list[tuple[str, str]] = []
            try:
                ai_res = self._run_ai_generate(vibe_prompt, eff_count)
                raw_tracks = (ai_res.get("tracks") if isinstance(ai_res, dict) else None) or []
                for rt in raw_tracks[:eff_count]:
                    if isinstance(rt, dict) and str(rt.get("title") or "").strip():
                        specs.append((str(rt.get("title") or "").strip(), str(rt.get("artist") or "").strip()))
                random.shuffle(specs)
            except Exception:
                specs = []

            all_vids, initial_title, _ = self._resolve_specs_parallel(specs, recent=recent, max_tracks=eff_count, prefer_cube=True)

            # Bulletproof fallback if Gemini failed or returned no playable videos
            if not all_vids:
                fb_list = list(FALLBACK_GYM_SEARCHES)
                random.shuffle(fb_list)
                fb_specs = [(q_s, "") for q_s in fb_list]
                all_vids, initial_title, _ = self._resolve_specs_parallel(fb_specs, recent=recent, max_tracks=6, prefer_cube=True)

            if not all_vids:
                return {"ok": False, "provider": "youtube_cube", "error": "Could not resolve any YouTube tracks"}

            # Fast start: launch initial 12 AI tracks immediately and append Watch Radio tracks in background
            # when async_fill=True and Cube supports atomic append_videos (saves 1-2 s before track 1 plays!).
            can_async_radio = bool(
                async_fill
                and len(all_vids) < 50
                and self._can_radio_autofill()
                and hasattr(self._cube, "append_videos")
            )
            if not can_async_radio and len(all_vids) < 50 and self._can_radio_autofill():
                radio_extra = self._fetch_radio_tracks(all_vids[0], limit=60, exclude=set(all_vids))
                for rt in radio_extra:
                    if len(all_vids) >= 50:
                        break
                    all_vids.append(rt["videoId"])

            # ONE single setPlaylist call loads the initial queue atomically -> zero "Video added" corner toasts!
            start_res = self._cube.play_playlist(all_vids)
            if not start_res.get("ok"):
                return {**start_res, "provider": "youtube_cube"}
            self._record_opener(all_vids[0])
            if can_async_radio:
                seed_vid = all_vids[0]
                excl_vids = set(all_vids)
                need_n = max(0, 50 - len(all_vids))

                def _bg_radio_pad() -> None:
                    try:
                        extra = self._fetch_radio_tracks(seed_vid, limit=60, exclude=excl_vids)
                        add_ids = [rt["videoId"] for rt in extra[:need_n] if rt.get("videoId")]
                        if add_ids:
                            self._cube.append_videos(add_ids)
                    except Exception:
                        pass

                threading.Thread(target=_bg_radio_pad, name="armory-music-radio-pad", daemon=True).start()
            if is_generic_mix:
                self._schedule_prebake_gym_mix(delay_sec=8.0)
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

    def _load_prebaked_mix(self) -> None:
        if self.prebaked_path is None or not self.prebaked_path.is_file():
            return
        try:
            raw = json.loads(self.prebaked_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("vids"), list) and len(raw["vids"]) >= 4:
                if (time.time() - float(raw.get("builtAt") or 0)) < 86400.0:
                    with self._lock:
                        self._prebaked_mix = raw
        except Exception:
            pass

    def _save_prebaked_mix(self, rec: dict[str, Any] | None) -> None:
        if self.prebaked_path is None:
            return
        try:
            if rec is None:
                self.prebaked_path.unlink(missing_ok=True)
            else:
                self.prebaked_path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.prebaked_path.with_suffix(".tmp")
                tmp.write_text(json.dumps(rec, indent=2), encoding="utf-8")
                tmp.replace(self.prebaked_path)
        except Exception:
            pass

    def _pop_fresh_prebaked_mix(self) -> dict[str, Any] | None:
        with self._lock:
            rec = self._prebaked_mix
            if not isinstance(rec, dict):
                return None
            if (time.time() - float(rec.get("builtAt") or 0)) >= 86400.0:
                self._prebaked_mix = None
                return None
            vids = [str(v) for v in (rec.get("vids") or []) if str(v).strip()]
            if len(vids) < 4:
                self._prebaked_mix = None
                return None
            self._prebaked_mix = None
        self._save_prebaked_mix(None)
        return {**rec, "vids": vids}

    def _prebake_gym_mix_sync(self) -> dict[str, Any] | None:
        if self._cube is None or not self._allow_radio_autofill:
            return None
        with self._lock:
            if self._prebake_inflight:
                return None
            if (
                isinstance(self._prebaked_mix, dict)
                and (time.time() - float(self._prebaked_mix.get("builtAt") or 0)) < 43200.0
                and len(self._prebaked_mix.get("vids") or []) >= 6
            ):
                return self._prebaked_mix
            self._prebake_inflight = True
            vibe_idx = self._vibe_idx
            self._vibe_idx = (self._vibe_idx + 1) % len(DEFAULT_GYM_MIX_VIBES)
            recent = set(self._recent_openers)
        try:
            vibe_prompt = DEFAULT_GYM_MIX_VIBES[vibe_idx]
            specs: list[tuple[str, str]] = []
            try:
                ai_res = self._run_ai_generate(vibe_prompt, 12)
                raw_tracks = (ai_res.get("tracks") if isinstance(ai_res, dict) else None) or []
                for rt in raw_tracks[:12]:
                    if isinstance(rt, dict) and str(rt.get("title") or "").strip():
                        specs.append((str(rt.get("title") or "").strip(), str(rt.get("artist") or "").strip()))
                random.shuffle(specs)
            except Exception:
                specs = []
            all_vids, initial_title, _ = self._resolve_specs_parallel(specs, recent=recent, max_tracks=12, prefer_cube=True)
            if not all_vids:
                fb_list = list(FALLBACK_GYM_SEARCHES)
                random.shuffle(fb_list)
                all_vids, initial_title, _ = self._resolve_specs_parallel(
                    [(q_s, "") for q_s in fb_list], recent=recent, max_tracks=6, prefer_cube=True
                )
            if not all_vids:
                return None
            if len(all_vids) < 50 and self._can_radio_autofill():
                radio_extra = self._fetch_radio_tracks(all_vids[0], limit=60, exclude=set(all_vids))
                for rt in radio_extra:
                    if len(all_vids) >= 50:
                        break
                    all_vids.append(rt["videoId"])
            rec = {
                "vids": all_vids,
                "title": initial_title or "Gym Mix",
                "builtAt": time.time(),
            }
            with self._lock:
                self._prebaked_mix = rec
            self._save_prebaked_mix(rec)
            return rec
        except Exception:
            return None
        finally:
            with self._lock:
                self._prebake_inflight = False

    def _schedule_prebake_gym_mix(self, delay_sec: float = 10.0) -> None:
        if self._cube is None or not self._allow_radio_autofill:
            return

        def _run() -> None:
            if delay_sec > 0:
                time.sleep(delay_sec)
            self._prebake_gym_mix_sync()

        threading.Thread(target=_run, name="armory-music-prebake", daemon=True).start()
