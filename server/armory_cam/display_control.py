"""Unified discrete IP & voice controller for The Armory gym displays, Denon AVR, and Cube Music.

Controls:
  - TV / Main TV (Hisense 43E6QF Fire TV, ADB + discrete KEYCODE_WAKEUP/SLEEP + HDMI 1/2 + Fire TV Home)
  - Wallboard (32" Fire TV Edition, delegated to FireTvAdbController)
  - SmartSpin TV (TCL Roku TV, discrete ECP PowerOn/PowerOff)
  - Denon AVR-3313CI (discrete PWON / PWSTANDBY / 4 presets / SIMPLAY Cube return on Music 5ch)
  - Fire TV Cube (discrete wake + Option B YouTube Lounge auto-mix on Open Gym, Lounge-first transport w/ ADB fallback)
"""

from __future__ import annotations

import concurrent.futures
import ctypes
from dataclasses import dataclass, field
import html as html_lib
import json
import logging
from pathlib import Path
import random
import re
import shlex
import socket
import sys
import threading
import time
from typing import Any, Callable, Sequence
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

try:
    from .adb_pool import AdbDevicePool, parse_serial_host_port, tcp_port_open, wait_for_tcp_port
except ImportError:  # pragma: no cover - script execution fallback
    from adb_pool import AdbDevicePool, parse_serial_host_port, tcp_port_open, wait_for_tcp_port  # type: ignore

log = logging.getLogger("armory-displays")


DEFAULT_PRIMARY_HOST = "192.168.1.230"
DEFAULT_PRIMARY_MAC = "bc:09:b9:e7:35:26"
DEFAULT_HDMI_OPTIPLEX_INPUT = "KEYCODE_TV_INPUT_HDMI_1"
DEFAULT_HDMI_DENON_INPUT = "KEYCODE_TV_INPUT_HDMI_2"
DEFAULT_CUBE_HOST = "192.168.1.151"
DEFAULT_OPEN_GYM_MUSIC_PROVIDER = "youtube"
DEFAULT_OPEN_GYM_MUSIC_QUERY = "workout music mix"
DEFAULT_DISPLAY_IDLE_SLEEP_SEC = 3600
AMAZON_MUSIC_PACKAGE = "com.amazon.bueller.music"
YOUTUBE_TV_PACKAGE = "com.amazon.firetv.youtube"

CUBE_APP_PACKAGES: dict[str, tuple[str, str]] = {
    "youtube": (YOUTUBE_TV_PACKAGE, "YouTube"),
    "amazon_music": (AMAZON_MUSIC_PACKAGE, "Amazon Music"),
    "netflix": ("com.netflix.ninja", "Netflix"),
    "hulu": ("com.hulu.plus", "Hulu"),
    "disney": ("com.disney.disneyplus", "Disney Plus"),
    "max": ("com.hbo.hbonow", "Max"),
}

DEFAULT_AMAZON_MUSIC_HITS_STATIONS: tuple[tuple[str, str], ...] = (
    ("All Hits Radio", "A3T0EGWSD7I0PD"),
    ("Classic Hits", "A102UKC71I5DU8"),
    ("Party Hits Radio", "A3BAS64NTQ5DZW"),
    ("Viral Hits Radio", "A1K5NTLSK1EYC3"),
    ("Hits Different Radio", "AGQVBAQ74Z7SY"),
    ("Alternative Hits Radio", "A390CW53E1P0G4"),
    ("Pop Culture Radio", "A3QXXOBP9MU5LY"),
    ("'80s Pop", "AVA4O27YBJZ05"),
    ("'90s Pop", "A1R9PO9D5RHM1U"),
    ("2000s Pop", "A2A33MVZVPQKHY"),
    ("2010s Pop", "A5AD7LJUQ6RGW"),
    ("Classic Rock Radio", "A2XEBUI9EJ55OK"),
)

_GENERIC_MUSIC_QUERIES = frozenset({
    "",
    "hits",
    "hit",
    "top hits",
    "all hits",
    "workout",
    "workout music",
    "workout music mix",
    "workout hits",
    "music",
    "radio",
    "random",
    "stations",
})


@dataclass
class PrimaryDisplayConfig:
    """Configuration for Main TV / Armory Primary Display (Hisense 43E6QF Fire TV)."""

    enabled: bool = True
    host: str = DEFAULT_PRIMARY_HOST
    mac: str = DEFAULT_PRIMARY_MAC
    adb_port: int = 5555
    hdmi_optiplex_input: str = DEFAULT_HDMI_OPTIPLEX_INPUT
    hdmi_denon_input: str = DEFAULT_HDMI_DENON_INPUT

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": bool(self.enabled),
            "host": self.host,
            "mac": self.mac,
            "adbPort": int(self.adb_port),
            "hdmiOptiplexInput": self.hdmi_optiplex_input,
            "hdmiDenonInput": self.hdmi_denon_input,
        }

    @classmethod
    def from_dict(cls, raw: Any) -> "PrimaryDisplayConfig":
        if not isinstance(raw, dict):
            return cls()
        try:
            adb_port = max(1, min(65535, int(raw.get("adbPort", 5555))))
        except (TypeError, ValueError):
            adb_port = 5555
        return cls(
            enabled=bool(raw.get("enabled", True)),
            host=str(raw.get("host", DEFAULT_PRIMARY_HOST) or "").strip(),
            mac=str(raw.get("mac", DEFAULT_PRIMARY_MAC) or "").strip(),
            adb_port=adb_port,
            hdmi_optiplex_input=str(raw.get("hdmiOptiplexInput", DEFAULT_HDMI_OPTIPLEX_INPUT) or "").strip(),
            hdmi_denon_input=str(raw.get("hdmiDenonInput", DEFAULT_HDMI_DENON_INPUT) or "").strip(),
        )


@dataclass
class SpinDisplayConfig:
    """Configuration for SmartSpin TV (TCL Roku TV)."""

    enabled: bool = True
    host: str = ""
    mac: str = ""
    ecp_port: int = 8060
    hdmi_input: str = "InputHDMI1"
    auto_denon_dual: bool = True
    primary_denon_monitor: str = "1"

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": bool(self.enabled),
            "host": self.host,
            "mac": self.mac,
            "ecpPort": int(self.ecp_port),
            "hdmiInput": self.hdmi_input,
            "autoDenonDual": bool(self.auto_denon_dual),
            "primaryDenonMonitor": self.primary_denon_monitor,
        }

    @classmethod
    def from_dict(cls, raw: Any) -> "SpinDisplayConfig":
        if not isinstance(raw, dict):
            return cls()
        try:
            ecp_port = max(1, min(65535, int(raw.get("ecpPort", 8060))))
        except (TypeError, ValueError):
            ecp_port = 8060
        mon = str(raw.get("primaryDenonMonitor", "1") or "1").strip()
        return cls(
            enabled=bool(raw.get("enabled", True)),
            host=str(raw.get("host", "") or "").strip(),
            mac=str(raw.get("mac", "") or "").strip(),
            ecp_port=ecp_port,
            hdmi_input=str(raw.get("hdmiInput", "InputHDMI1") or "InputHDMI1").strip(),
            auto_denon_dual=bool(raw.get("autoDenonDual", True)),
            primary_denon_monitor=mon if mon in ("1", "2") else "1",
        )


@dataclass
class GymDisplaysConfig:
    """Persistent configuration for Main TV, SmartSpin TV, and Open/Close Gym macro settings."""

    primary: PrimaryDisplayConfig = field(default_factory=PrimaryDisplayConfig)
    spin: SpinDisplayConfig = field(default_factory=SpinDisplayConfig)
    cube_host: str = DEFAULT_CUBE_HOST
    cube_adb_port: int = 5555
    open_gym_play_music: bool = True
    open_gym_music_provider: str = DEFAULT_OPEN_GYM_MUSIC_PROVIDER
    open_gym_music_url: str = ""
    open_gym_music_query: str = DEFAULT_OPEN_GYM_MUSIC_QUERY
    idle_sleep_sec: int = DEFAULT_DISPLAY_IDLE_SLEEP_SEC

    def to_dict(self) -> dict[str, Any]:
        return {
            "primary": self.primary.to_dict(),
            "spin": self.spin.to_dict(),
            "cubeHost": self.cube_host,
            "cubeAdbPort": int(self.cube_adb_port),
            "openGymPlayMusic": bool(self.open_gym_play_music),
            "openGymMusicProvider": self.open_gym_music_provider,
            "openGymMusicUrl": self.open_gym_music_url,
            "openGymMusicQuery": self.open_gym_music_query,
            "idleSleepSec": int(self.idle_sleep_sec),
        }

    @classmethod
    def from_dict(cls, raw: Any) -> "GymDisplaysConfig":
        if not isinstance(raw, dict):
            return cls()
        try:
            cube_adb_port = max(1, min(65535, int(raw.get("cubeAdbPort", 5555))))
        except (TypeError, ValueError):
            cube_adb_port = 5555
        raw_idle = raw.get("idleSleepSec", DEFAULT_DISPLAY_IDLE_SLEEP_SEC)
        if raw_idle is None or raw_idle == "":
            idle_sleep_sec = DEFAULT_DISPLAY_IDLE_SLEEP_SEC
        else:
            try:
                idle_val = int(raw_idle)
                idle_sleep_sec = 0 if idle_val <= 0 else max(300, min(28800, idle_val))
            except (TypeError, ValueError):
                idle_sleep_sec = DEFAULT_DISPLAY_IDLE_SLEEP_SEC
        provider_raw = str(raw.get("openGymMusicProvider", DEFAULT_OPEN_GYM_MUSIC_PROVIDER) or "").strip().lower()
        provider = provider_raw if provider_raw in ("amazon_music", "youtube") else DEFAULT_OPEN_GYM_MUSIC_PROVIDER
        query_raw = raw.get("openGymMusicQuery", DEFAULT_OPEN_GYM_MUSIC_QUERY)
        query_clean = str(DEFAULT_OPEN_GYM_MUSIC_QUERY if query_raw is None else query_raw).strip()
        return cls(
            primary=PrimaryDisplayConfig.from_dict(raw.get("primary")),
            spin=SpinDisplayConfig.from_dict(raw.get("spin")),
            cube_host=str(raw.get("cubeHost", DEFAULT_CUBE_HOST) or "").strip(),
            cube_adb_port=cube_adb_port,
            open_gym_play_music=bool(raw.get("openGymPlayMusic", True)),
            open_gym_music_provider=provider,
            open_gym_music_url=str(raw.get("openGymMusicUrl", "") or "").strip(),
            open_gym_music_query=query_clean or DEFAULT_OPEN_GYM_MUSIC_QUERY,
            idle_sleep_sec=idle_sleep_sec,
        )


def _normalize_station_text(text: str) -> str:
    return re.sub(r"[^a-z0-9\s]+", "", str(text or "").lower()).strip()


def normalize_amazon_music_url(url: str, *, autoplay: bool = True) -> str:
    """Normalize an Amazon Music station/playlist/URL and ensure `do=play` when requested."""
    raw = str(url or "").strip()
    if not raw:
        return ""
    if not autoplay:
        return raw
    parsed = urllib.parse.urlparse(raw)
    if not (parsed.scheme == "amznmp3" or "music.amazon." in parsed.netloc.lower() or "musicapp.amazon." in parsed.netloc.lower()):
        return raw
    q_pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    if any(k.lower() == "do" for k, _ in q_pairs):
        return raw
    q_pairs.append(("do", "play"))
    return urllib.parse.urlunparse(parsed._replace(query=urllib.parse.urlencode(q_pairs)))


def pick_amazon_music_station(
    query: str = "",
    exclude_id: str = "",
    rng: Any = None,
) -> tuple[str, str] | None:
    """Pick a random Amazon Music Hits station matching `query`, avoiding back-to-back repeats."""
    picker = rng if rng is not None else random
    norm_q = _normalize_station_text(query)
    if norm_q in _GENERIC_MUSIC_QUERIES:
        pool = list(DEFAULT_AMAZON_MUSIC_HITS_STATIONS)
    else:
        tokens = [t for t in norm_q.split() if t not in ("hits", "hit", "radio", "music", "station", "stations", "songs", "play", "some", "the")]
        if not tokens:
            pool = list(DEFAULT_AMAZON_MUSIC_HITS_STATIONS)
        else:
            pool = [
                (name, sid)
                for name, sid in DEFAULT_AMAZON_MUSIC_HITS_STATIONS
                if all(tok in _normalize_station_text(name) for tok in tokens)
            ]
            if not pool:
                return None
    if exclude_id and len(pool) > 1:
        filtered = [item for item in pool if item[1] != exclude_id]
        if filtered:
            pool = filtered
    return picker.choice(pool)


def normalize_youtube_tv_url(url: str) -> str:
    """Convert `music.youtube.com` links to `www.youtube.com` for Fire TV YouTube app intents."""
    raw = str(url or "").strip()
    if not raw:
        return ""
    return re.sub(r"^https?://music\.youtube\.com\b", "https://www.youtube.com", raw, flags=re.I)


def resolve_youtube_music_url(
    query: str,
    http_get: Callable[[str, float], tuple[int, bytes]] | None = None,
) -> str:
    """Look up top YouTube video ID for `query` and return an auto-playing Radio Mix URL."""
    q = str(query or "").strip() or DEFAULT_OPEN_GYM_MUSIC_QUERY
    search_url = f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(q)}"
    try:
        if http_get is not None:
            code, raw = http_get(search_url, 4.0)
        else:
            req = urllib.request.Request(
                search_url,
                headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                    "Accept-Language": "en-US,en;q=0.9",
                },
                method="GET",
            )
            with urllib.request.urlopen(req, timeout=4.5) as resp:
                code, raw = int(resp.status), resp.read()
        if code >= 400:
            return ""
        html = raw.decode("utf-8", errors="ignore")
        m = re.search(r'"videoId"\s*:\s*"([A-Za-z0-9_-]{11})"', html)
        if not m:
            return ""
        vid = m.group(1)
        return f"https://www.youtube.com/watch?v={vid}&list=RD{vid}"
    except Exception:
        return ""


_HDMI_INPUT_KEYCODES: dict[str, str] = {
    "keycode_tv_input_hdmi_1": "243",
    "hdmi1": "243",
    "hdmi 1": "243",
    "hdmi_1": "243",
    "/hw2": "243",
    "keycode_tv_input_hdmi_2": "244",
    "hdmi2": "244",
    "hdmi 2": "244",
    "hdmi_2": "244",
    "/hw3": "244",
    "keycode_tv_input_hdmi_3": "245",
    "hdmi3": "245",
    "hdmi 3": "245",
    "hdmi_3": "245",
    "/hw4": "245",
    "keycode_tv_input_hdmi_4": "246",
    "hdmi4": "246",
    "hdmi 4": "246",
    "hdmi_4": "246",
    "/hw5": "246",
}


def resolve_hdmi_keyevent(input_spec: str, fallback_keycode: str) -> str:
    """Resolve an HDMI keycode, shorthand, or legacy MediaTek TIF ID to an ADB keyevent code."""
    s = str(input_spec or "").strip().lower()
    if not s:
        return fallback_keycode
    if s.isdigit():
        return s
    for key, code in _HDMI_INPUT_KEYCODES.items():
        if key.startswith("/") and s.endswith(key):
            return code
        if s == key:
            return code
    return fallback_keycode


def _tcp_port_reachable(host: str, port: int, timeout: float = 0.45) -> bool:
    """Fast TCP probe to detect whether an ADB port is awake before burning seconds on `adb connect`."""
    clean_host = str(host or "").strip()
    if not clean_host or int(port or 0) <= 0:
        return False
    return tcp_port_open(clean_host, int(port), timeout=float(timeout))


_ORIG_TCP_PORT_REACHABLE = _tcp_port_reachable


def _parse_cube_media_playing(out: str) -> bool:
    """Parse `dumpsys media_session` output and return True when an active session is actively playing (state=3)."""
    if not out:
        return False
    cur_active = False
    for raw_line in out.splitlines():
        line = raw_line.strip()
        if line.startswith("package="):
            cur_active = False
        elif line.startswith("active="):
            cur_active = (line.split("=", 1)[1].strip().lower() == "true")
        elif cur_active and "PlaybackState" in line and "state=3" in line:
            m_spd = re.search(r"speed=([0-9.+-]+)", line)
            if m_spd is not None:
                try:
                    if float(m_spd.group(1)) <= 0.0:
                        continue
                except ValueError:
                    pass
            return True
    return False


def parse_stale_adb_youtube_tasks(recents_output: str) -> list[dict[str, int]]:
    """Find persisted ADB-launched YouTube ACTION_VIEW tasks (`mCallingUid=2000`) in `dumpsys activity recents`."""
    text = str(recents_output or "")
    if not text or YOUTUBE_TV_PACKAGE not in text:
        return []
    blocks: list[str] = []
    cur: list[str] = []
    for line in text.splitlines():
        if "TaskRecord{" in line:
            if cur:
                blocks.append("\n".join(cur))
            cur = [line]
        elif cur:
            cur.append(line)
    if cur:
        blocks.append("\n".join(cur))

    stale: list[dict[str, int]] = []
    for blk in blocks:
        if YOUTUBE_TV_PACKAGE not in blk:
            continue
        if "mCallingUid=2000" not in blk:
            continue
        if "act=android.intent.action.VIEW" not in blk:
            continue
        m_tid = re.search(r"TaskRecord\{[^\n]*?#(\d+)\b", blk)
        m_sid = re.search(r"\b[Ss]tackId=(\d+)\b", blk)
        task_id = int(m_tid.group(1)) if m_tid else 0
        stack_id = int(m_sid.group(1)) if m_sid else 0
        stale.append({"taskId": task_id, "stackId": stack_id})
    return stale


def _default_http_get(url: str, timeout: float = 1.5) -> tuple[int, bytes]:
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return int(resp.status), resp.read()


def _default_http_post(
    url: str,
    body: bytes = b"",
    headers: dict[str, str] | None = None,
    timeout: float = 2.0,
) -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=body, headers=headers or {}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return int(resp.status), resp.read()


def _parse_denon_video_form(html: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    form_m = re.search(r'<FORM\b[^>]*name=["\']video["\'][^>]*>(.*?)</FORM>', html, re.I | re.S)
    body = form_m.group(1) if form_m else html
    for m in re.finditer(r"<INPUT\b([^>]*)>", body, re.I):
        attrs = m.group(1)
        tp = re.search(r'type=["\']?([^"\'\s>]+)', attrs, re.I)
        nm = re.search(r'name=["\']?([^"\'\s>]+)', attrs, re.I)
        vl = re.search(r'value=["\']([^"\']*)["\']', attrs, re.I) or re.search(r"value=([^\s>]+)", attrs, re.I)
        if not nm:
            continue
        t = (tp.group(1) if tp else "").lower()
        name = nm.group(1)
        val = vl.group(1) if vl else ""
        if t in ("hidden", "text"):
            fields[name] = val
        elif t == "radio" and re.search(r"\bchecked\b", attrs, re.I):
            fields[name] = val
    for m in re.finditer(r'<SELECT\b[^>]*name=["\']?([^"\'\s>]+)[^>]*>(.*?)</SELECT>', body, re.I | re.S):
        name = m.group(1)
        sel = (
            re.search(r'<OPTION\b[^>]*selected[^>]*value=["\']([^"\']*)["\']', m.group(2), re.I)
            or re.search(r'<OPTION\b[^>]*value=["\']([^"\']*)["\'][^>]*selected', m.group(2), re.I)
        )
        if sel:
            fields[name] = sel.group(1)
    return fields


_IP_CTRL_UNSAFE_FIELD_RE = re.compile(
    r"(?:dhcp|ipaddr|ip_addr|subnet|netmask|gateway|dns|proxy|ssid|pass|wep|wpa|macaddr)",
    re.I,
)
_IP_CTRL_KEYWORD_RE = re.compile(
    r"(?:ip\s*control|network\s*(?:control|standby)|net\s*control|ipcontrol|netcontrol|standby)",
    re.I,
)


def _strip_html_label(raw: str, max_len: int = 120) -> str:
    txt = html_lib.unescape(re.sub(r"<[^>]+>", " ", raw or ""))
    return re.sub(r"\s+", " ", txt).strip()[:max_len]


def find_denon_ip_control_form(html: str) -> dict[str, Any] | None:
    """Detect a safe standalone Denon IP Control / Network Standby form without DHCP/IP fields."""
    if not html or "<form" not in html.lower():
        return None

    for fm in re.finditer(r"<FORM\b([^>]*)>(.*?)</FORM>", html, re.I | re.S):
        form_attrs, raw_body = fm.group(1), fm.group(2)
        act_m = re.search(r'\baction=["\']([^"\']*)["\']|\baction=([^\s>]+)', form_attrs, re.I)
        action_str = (act_m.group(1) if (act_m and act_m.group(1) is not None) else (act_m.group(2) if act_m else "")) or ""
        clean_body = re.sub(r"<!--.*?-->", " ", raw_body, flags=re.S)

        fields: dict[str, str] = {}
        all_names: list[str] = []
        text_inputs = 0
        radios: dict[str, list[tuple[str, str, bool]]] = {}
        selects: dict[str, list[tuple[str, str, bool]]] = {}

        for im in re.finditer(r"<INPUT\b([^>]*)>", clean_body, re.I):
            attrs = im.group(1)
            tp_m = re.search(r'\btype=["\']?([^"\'\s>]+)', attrs, re.I)
            nm_m = re.search(r'\bname=["\']?([^"\'\s>]+)', attrs, re.I)
            vl_m = re.search(r'\bvalue=["\']([^"\']*)["\']', attrs, re.I) or re.search(r"\bvalue=([^\s>]+)", attrs, re.I)
            if not nm_m:
                continue
            t = (tp_m.group(1) if tp_m else "text").lower()
            if t in ("submit", "button", "reset", "image"):
                continue
            name = nm_m.group(1)
            val = html_lib.unescape(vl_m.group(1)) if vl_m else ""
            is_checked = bool(re.search(r"\bchecked\b", attrs, re.I))
            all_names.append(name)
            if t == "text":
                text_inputs += 1
            if t in ("hidden", "text"):
                fields[name] = val
            elif t == "checkbox":
                if is_checked:
                    fields[name] = val or "on"
            elif t == "radio":
                if is_checked:
                    fields[name] = val
                tail = clean_body[im.end():]
                stop_m = re.search(r"<(?:input|select)\b|</(?:tr|p|li|form)\b", tail, re.I)
                snippet = tail[: stop_m.start()] if stop_m else tail[:240]
                radios.setdefault(name, []).append((val, _strip_html_label(snippet), is_checked))

        for sm in re.finditer(r"<SELECT\b([^>]*)>(.*?)</SELECT>", clean_body, re.I | re.S):
            s_attrs, s_body = sm.group(1), sm.group(2)
            nm_m = re.search(r'\bname=["\']?([^"\'\s>]+)', s_attrs, re.I)
            if not nm_m:
                continue
            name = nm_m.group(1)
            all_names.append(name)
            opts: list[tuple[str, str, bool]] = []
            for om in re.finditer(r"<OPTION\b([^>]*)>(.*?)(?=<OPTION\b|$)", s_body, re.I | re.S):
                o_attrs, o_raw_txt = om.group(1), om.group(2)
                lbl = _strip_html_label(o_raw_txt)
                vl_m = re.search(r'\bvalue=["\']([^"\']*)["\']', o_attrs, re.I) or re.search(r"\bvalue=([^\s>]+)", o_attrs, re.I)
                val = html_lib.unescape(vl_m.group(1)) if vl_m else lbl
                is_sel = bool(re.search(r"\bselected\b", o_attrs, re.I))
                if is_sel:
                    fields[name] = val
                opts.append((val, lbl, is_sel))
            if opts:
                if name not in fields:
                    fields[name] = opts[0][0]
                selects[name] = opts

        # Safety Guard 1: never submit a form with IP/DHCP/Wi-Fi settings or IPv4 octets
        if text_inputs >= 4 or any(_IP_CTRL_UNSAFE_FIELD_RE.search(nm) for nm in all_names):
            continue

        # Safety Guard 2: require IP/Network Control context and distinct Always On / Standby Off pair
        form_text = _strip_html_label(clean_body, max_len=4000)
        form_has_kw = bool(_IP_CTRL_KEYWORD_RE.search(form_text))
        candidates = sorted(
            [*radios.items(), *selects.items()],
            key=lambda kv: (0 if _IP_CTRL_KEYWORD_RE.search(kv[0]) else 1),
        )
        for ctrl_name, options in candidates:
            if not (form_has_kw or _IP_CTRL_KEYWORD_RE.search(ctrl_name)):
                continue
            always_on_val: str | None = None
            for val, lbl, _cur in options:
                if (
                    re.search(r"\balways\s*_?\s*on\b", lbl, re.I)
                    or re.search(r"\balways\s*_?\s*on\b", val, re.I)
                    or val.strip().upper() in ("ALWAYS", "ALWAYS_ON", "ALWAYSON")
                ):
                    always_on_val = val
                    break
            if always_on_val is None and any(
                re.search(r"off\s*in\s*standby|\bstandby\b", lbl, re.I) or re.search(r"standby", val, re.I)
                for val, lbl, _cur in options
            ):
                for val, lbl, _cur in options:
                    if re.match(r"^on$", lbl.strip(), re.I) or val.strip().upper() == "ON":
                        always_on_val = val
                        break
            if always_on_val is None:
                continue

            standby_off_val: str | None = None
            for val, lbl, _cur in options:
                if val == always_on_val:
                    continue
                if re.search(r"standby|\boff\b", lbl, re.I) or re.search(r"standby|\boff\b", val, re.I):
                    standby_off_val = val
                    break
            if standby_off_val is None:
                continue

            current_val = fields.get(ctrl_name, "")
            if not current_val:
                for val, _lbl, is_cur in options:
                    if is_cur:
                        current_val = val
                        break
            return {
                "action": action_str,
                "fieldName": ctrl_name,
                "alwaysOnValue": always_on_val,
                "standbyOffValue": standby_off_val,
                "currentValue": current_val,
                "alreadyAlwaysOn": current_val == always_on_val,
                "fields": fields,
            }
    return None


def parse_roku_device_info(xml_text: str) -> dict[str, Any]:
    """Parse Roku ECP `/query/device-info` XML into structured metadata."""
    text = (xml_text or "").strip()
    if not text:
        return {"ok": False, "error": "Empty Roku XML"}
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        return {"ok": False, "error": f"Roku XML parse error: {exc}"}

    def _txt(tag: str) -> str:
        el = root.find(tag)
        return (el.text or "").strip() if el is not None else ""

    return {
        "ok": True,
        "name": _txt("user-device-name") or _txt("friendly-device-name"),
        "location": _txt("user-device-location"),
        "model": _txt("friendly-model-name") or _txt("model-name"),
        "modelNumber": _txt("model-number"),
        "powerMode": _txt("power-mode"),
        "mac": _txt("wifi-mac") or _txt("ethernet-mac"),
    }


def parse_roku_active_app(xml_text: str) -> dict[str, Any]:
    """Parse Roku ECP `/query/active-app` XML into structured app ID and name."""
    text = (xml_text or "").strip()
    if not text:
        return {"ok": False, "error": "Empty Roku active-app XML"}
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        return {"ok": False, "error": f"Roku XML parse error: {exc}"}
    app_el = root.find("app")
    if app_el is None:
        return {"ok": True, "appId": "", "appType": "", "name": ""}
    return {
        "ok": True,
        "appId": str(app_el.attrib.get("id") or "").strip(),
        "appType": str(app_el.attrib.get("type") or "").strip(),
        "name": (app_el.text or "").strip(),
    }


def parse_roku_media_player(xml_text: str) -> dict[str, Any]:
    """Parse Roku ECP `/query/media-player` XML into structured playback state."""
    text = (xml_text or "").strip()
    if not text:
        return {"ok": False, "error": "Empty Roku media-player XML"}
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        return {"ok": False, "error": f"Roku XML parse error: {exc}"}
    state = str(root.attrib.get("state") or "").strip().lower()
    return {"ok": True, "state": state}


def _split_adb_sections(raw: str) -> dict[str, str]:
    sections: dict[str, str] = {}
    cur_key = ""
    buf: list[str] = []
    for line in (raw or "").splitlines():
        m = re.match(r"^---(PWR|TVIN|ACT|MS|AUD|REC)---\s*$", line.strip())
        if m:
            if cur_key:
                sections[cur_key] = "\n".join(buf)
            cur_key = m.group(1)
            buf = []
        elif cur_key:
            buf.append(line)
    if cur_key:
        sections[cur_key] = "\n".join(buf)
    return sections


def _parse_resumed_passthrough(act: str) -> tuple[bool, bool]:
    """Determine `(activity_known, passthrough_active)` from `dumpsys activity activities` output.

    Only inspects `mResumedActivity` / `topResumedActivity` lines when present so paused/stopped
    `PassthroughPlayerActivity` tasks lingering in the Fire TV backstack are never misread as active HDMI.
    Empty or non-activity output (e.g. error/stub text) returns `(False, False)` so callers fail safe.
    """
    text = str(act or "").strip()
    if not text:
        return False, False
    resumed_lines = [
        ln for ln in text.splitlines()
        if "mResumedActivity" in ln or "topResumedActivity" in ln
    ]
    if resumed_lines:
        return True, any("PassthroughPlayerActivity" in ln for ln in resumed_lines)
    if "PassthroughPlayerActivity" in text:
        return True, True
    if "Activity" in text or "activity" in text:
        return True, False
    return False, False


def parse_adb_activity_dump(raw: str) -> dict[str, Any]:
    """Parse combined `dumpsys power/tv_input/activity/media_session/audio` output."""
    sec = _split_adb_sections(raw)
    pwr = sec.get("PWR", raw or "")
    tvin = sec.get("TVIN", "")
    act = sec.get("ACT", "")
    ms = sec.get("MS", "")
    aud = sec.get("AUD", "")

    wake_m = re.search(r"mWakefulness=(\w+)", pwr)
    disp_m = re.search(r"Display Power:\s*state=(\w+)", pwr)
    wakefulness = wake_m.group(1) if wake_m else ""
    display_power = disp_m.group(1) if disp_m else ""
    awake = (wakefulness == "Awake") and (display_power == "ON")

    idle_m = re.search(r"mLastUserActivityTime=[^\n]*?\((\d+)\s*ms ago\)", pwr)
    user_idle_sec = (int(idle_m.group(1)) / 1000.0) if idle_m else None

    active_m = re.search(r"^\s*inputId:\s*(\S+)", tvin, re.M)
    active_input = active_m.group(1) if active_m else ""

    def _hw_num(item: str) -> int:
        m_hw = re.search(r"(\d+)$", item)
        return int(m_hw.group(1)) if m_hw else 0

    hdmi_inputs = sorted(
        set(re.findall(r"com\.mediatek\.tis/\.HdmiInputService/HW\d+", tvin)),
        key=_hw_num,
    )
    activity_known, passthrough_active = _parse_resumed_passthrough(act)

    playing = False
    in_active_session = False
    for line in ms.splitlines():
        if re.search(r"\bactive=true\b", line):
            in_active_session = True
            continue
        if re.search(r"\b(?:active=|package=)", line):
            in_active_session = False
            continue
        if in_active_session and re.search(r"PlaybackState\s*\{[^}]*\bstate=(?:3|6)\b", line):
            playing = True
            break

    if not playing:
        for line in aud.splitlines():
            if "AudioPlaybackConfiguration" in line and "state:started" in line:
                playing = True
                break

    return {
        "awake": awake,
        "wakefulness": wakefulness,
        "display_power": display_power,
        "user_idle_sec": user_idle_sec,
        "active_input": active_input,
        "hdmi_inputs": hdmi_inputs,
        "activity_known": activity_known,
        "passthrough_active": passthrough_active,
        "playing": playing,
    }


def get_windows_idle_sec() -> float | None:
    """Return seconds since last Windows keyboard/mouse input via Win32 GetLastInputInfo."""
    if sys.platform != "win32":
        return None
    try:
        class _LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

        lii = _LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(_LASTINPUTINFO)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
            return None
        tick = ctypes.windll.kernel32.GetTickCount()
        idle_ms = (tick - lii.dwTime) & 0xFFFFFFFF
        return max(0.0, idle_ms / 1000.0)
    except Exception:
        return None


def _strip_wake_prefix(text: str, wake_word: str = "armory") -> str:
    s = re.sub(r"(?<!\d)\.|\.(?!\d)|[^a-z0-9.\s]", " ", (text or "").lower())
    s = re.sub(r"\s+", " ", s).strip()
    wake_raw = (wake_word or "armory").strip().lower() or "armory"
    if "armory" in wake_raw or "armoury" in wake_raw:
        alts = [
            "hey armory fit",
            "hey armoryfit",
            "hey armourys",
            "hey armorys",
            "hey armoury",
            "hey armory",
            "hey amory",
            "hey army",
            "ok armory",
            "okay armory",
            "armory fit",
            "armoryfit",
            "armourys",
            "armorys",
            "armoury",
            "armory",
            "amory",
        ]
    elif "jarvis" in wake_raw:
        alts = [
            "hey jarvis",
            "ok jarvis",
            "okay jarvis",
            "hey jarvas",
            "hey jarvus",
            "hey jarves",
            "jarvis",
            "jarvas",
            "jarvus",
            "jarves",
            "jarvish",
        ]
    else:
        alts = [wake_raw]
    pat = r"^(?:(?:hey|ok|okay)\s+)?(?:" + "|".join(re.escape(a) for a in alts) + r")(?:\s+|$)"
    return re.sub(pat, "", s).strip()


_DISPLAY_SPEECH_LABELS = {
    "tv": "TV",
    "wallboard": "Wallboard",
    "spin": "SmartSpin TV",
    "cube": "Fire TV Cube",
    "avr": "Denon",
}


def _format_multi_speech(targets: Sequence[str], action: str) -> str:
    verb = "on" if action == "on" else "off"
    names = [_DISPLAY_SPEECH_LABELS.get(t, t) for t in targets]
    if not names:
        return f"Display {verb}"
    if len(names) == 1:
        return f"{names[0]} {verb}"
    if len(names) == 2:
        return f"{names[0]} and {names[1]} {verb}"
    return f"{', '.join(names[:-1])} and {names[-1]} {verb}"


_SPOKEN_ONES: dict[str, int] = {
    "zero": 0, "oh": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
    "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19,
}

_SPOKEN_TENS: dict[str, int] = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}


def _parse_spoken_number(raw: str) -> float | None:
    """Parse digits or spoken numbers (e.g. '50', '62.5', 'fifty five', 'thirty and a half')."""
    txt = str(raw or "").strip().lower()
    if not txt:
        return None
    txt = re.sub(r"\b(?:percent|decibels?|dbs?|level|volume)\b", " ", txt)
    txt = txt.replace("-", " ").replace("%", " ").strip()
    if not txt:
        return None
    if re.fullmatch(r"\d+(?:\.\d+)?", txt):
        try:
            return float(txt)
        except ValueError:
            return None

    half = 0.0
    m_half = re.search(r"\b(?:and\s+a\s+half|point\s+five)\b$", txt)
    if m_half:
        half = 0.5
        txt = txt[: m_half.start()].strip()
    elif re.search(r"\bpoint\s+(?:zero|oh)\b$", txt):
        txt = re.sub(r"\bpoint\s+(?:zero|oh)\b$", "", txt).strip()

    if not txt:
        return None
    if re.fullmatch(r"\d+(?:\.\d+)?", txt):
        try:
            return float(txt) + half
        except ValueError:
            return None

    tokens = [t for t in txt.split() if t]
    if len(tokens) == 1:
        tok = tokens[0]
        if tok in _SPOKEN_ONES:
            return float(_SPOKEN_ONES[tok]) + half
        if tok in _SPOKEN_TENS:
            return float(_SPOKEN_TENS[tok]) + half
        return None
    if len(tokens) == 2 and tokens[0] in _SPOKEN_TENS and tokens[1] in _SPOKEN_ONES and _SPOKEN_ONES[tokens[1]] < 10:
        return float(_SPOKEN_TENS[tokens[0]] + _SPOKEN_ONES[tokens[1]]) + half
    return None


def _fmt_vol_num(val: float) -> str:
    r = round(float(val) * 2.0) / 2.0
    return str(int(r)) if float(r).is_integer() else f"{r:.1f}"


def _extract_vol_delta(raw: str, default: float = 3.0) -> str:
    if raw:
        parsed = _parse_spoken_number(raw)
        if parsed is not None and 0.5 <= parsed <= 20.0:
            return _fmt_vol_num(parsed)
    return _fmt_vol_num(default)


def parse_display_voice_command(
    transcript: str,
    wake_word: str = "armory",
    *,
    workout_active: bool = False,
) -> dict[str, Any] | None:
    """Parse natural-language TV, Wallboard, SmartSpin, Denon, Fire TV Cube, and Open/Close Gym commands."""
    cmd = _strip_wake_prefix(transcript, wake_word=wake_word)
    if not cmd:
        return None
    # Normalize common Whisper phonetic splits of brand name "Hisense" / "AirPlay"
    cmd = re.sub(r"\b(?:high|hi)\s+sense\b", "hisense", cmd)
    cmd = re.sub(r"\bair\s+play\b", "airplay", cmd)

    # 1. Open / Close Gym macros (never match when gym/armory modifies a specific device like "gym fan", "gym lights", "gym TV")
    _gym_subdev_guard = (
        r"(?!\s+(?:fans?|lights?|lamps?|tvs?|television|speakers?|music|audio|stereo|"
        r"denon|avr|wallboard|cams?|cameras?|fogger|heater|ac|plugs?|outlets?|switch(?:es)?|"
        r"treadmill|bike|spin|airbike|remote|clicker|mode)\b)"
    )
    if re.search(
        r"\b(?:open(?:\s+up)?|start|wake(?:\s+up)?|turn\s+on|power\s+on)\s+(?:(?:the|this)\s+)?(?:gym|jim|gem|armory|armoury)\b"
        + _gym_subdev_guard
        + r"|\b(?:gym|jim)\s+on$"
        r"|^(?:please\s+)?open(?:\s+(?:it\s+)?up)?(?:\s+(?:now|please))?$",
        cmd,
    ):
        return {
            "target": "open_gym",
            "targets": ["open_gym"],
            "action": "run",
            "speech": "",
            "silent": True,
        }
    if re.search(
        r"\b(?:close[ds]?|clothes?|cloze|flows|first|shut\s*(?:down|off)|power\s*(?:down|off)|turn\s+off)\s+(?:(?:the|this)\s+)?(?:gym|jim|gem)\b"
        + _gym_subdev_guard
        + r"|\b(?:gym|jim)\s+off$"
        r"|^(?:please\s+)?(?:shut\s*down|shutdown|power\s+down|close\s+up|close\s+(?:it\s+)?down)(?:\s+(?:now|please))?$",
        cmd,
    ):
        return {
            "target": "close_gym",
            "targets": ["close_gym"],
            "action": "run",
            "speech": "",
            "silent": True,
        }

    # 1b. Media playback commands on Fire TV Cube / Denon AVR (skip if user said clip/video/replay)
    if not re.search(r"\b(?:clip|video|replay)\b", cmd):
        # 5 Jarvis taste / queue / discovery commands (evaluated before generic `play ...` matchers)
        if re.search(
            r"\b(?:thumbs?\s+down(?:\s+(?:this|the|that)\s+(?:song|track|one))?"
            r"|never\s+play\s+(?:this|that)(?:\s+(?:song|track|one|again))?"
            r"|ban\s+(?:this|the|that)\s+(?:song|track|one)"
            r"|(?:i\s+)?hate\s+(?:this|that)\s+(?:song|track|one)"
            r"|dislike\s+(?:this|the|that)\s+(?:song|track|one))\b",
            cmd,
        ):
            return {"target": "music", "targets": ["music"], "action": "dislike", "speech": "Skipped and banned"}
        if re.search(
            r"\b(?:thumbs?\s+up(?:\s+(?:this|the|that)\s+(?:song|track|one))?"
            r"|save\s+(?:this|the|that)\s+(?:song|track|one)"
            r"|(?:i\s+)?(?:love|like)\s+(?:this|that)\s+(?:song|track|one))\b",
            cmd,
        ):
            return {"target": "music", "targets": ["music"], "action": "like", "speech": "Saved to Gym Bangers"}
        if re.search(
            r"\b(?:what\s+(?:song|track|tune)\s+is\s+(?:this|playing)"
            r"|what\s+is\s+(?:this\s+)?(?:song|track|tune)"
            r"|what(?:\s+is|\s*s)\s+playing(?:\s+(?:right\s+now|now))?"
            r"|who\s+(?:sings|is\s+singing|plays|is\s+playing|made)\s+(?:this|that)(?:\s+(?:song|track|one))?)\b",
            cmd,
        ):
            return {"target": "music", "targets": ["music"], "action": "now_playing", "speech": "Checking current track"}
        if re.search(
            r"\b(?:(?:play\s+)?(?:more|something|songs?|music|tracks?)\s+like\s+(?:this|that)(?:\s+(?:song|track|one))?"
            r"|play\s+similar(?:\s+(?:music|songs?|tracks?))?)\b",
            cmd,
        ):
            return {"target": "music", "targets": ["music"], "action": "similar", "speech": "Playing more like this"}
        q_next_m = (
            re.search(r"\b(?:queue(?:\s+up)?|cue(?:\s+up)?)\s+(.+?)\s+(?:up\s+)?next$", cmd)
            or re.search(r"\bplay\s+(.+?)\s+(?:up\s+)?next$", cmd)
            or re.search(r"\b(?:add|queue(?:\s+up)?|cue(?:\s+up)?)\s+(.+?)\s+to\s+(?:the\s+)?(?:music\s+)?queue$", cmd)
            or re.search(r"\b(?:queue(?:\s+up)?|cue(?:\s+up)?)\s+(.+)$", cmd)
        )
        if q_next_m:
            q_next_txt = re.sub(
                r"\b(?:on\s+(?:the\s+)?(?:cube|tv|fire\s*tv|youtube|amazon(?:\s+music)?|speakers))\b",
                "",
                str(q_next_m.group(1) or ""),
            ).strip()
            if (
                q_next_txt
                and q_next_txt not in ("it", "that", "this", "the", "a", "up", "next", "song", "track", "music")
                and not re.search(r"\b(?:workout|exercise|set|sets|timer|rest)\b", q_next_txt)
            ):
                return {
                    "target": "music",
                    "targets": ["music"],
                    "action": f"queue_next:{q_next_txt}",
                    "speech": f"Queued {q_next_txt} next",
                }

        if re.search(
            r"\b(?:play\s+(?:some\s+)?(?:music|songs?|tracks?|tunes|radio|playlist|mix)|(?:start|turn\s+on|put\s+on)\s+(?:some\s+|the\s+)?music)\b",
            cmd,
        ):
            return {"target": "music", "targets": ["music"], "action": "play", "speech": "Playing music"}
        if re.search(r"\b(?:restart|start\s+over|play\s+again)\s+(?:this\s+|the\s+)?(?:song|track|music)\b", cmd):
            return {"target": "music", "targets": ["music"], "action": "restart", "speech": "Restarting track"}
        q_m = re.search(
            r"\bplay\s+(?:some\s+)?(.+?)\s+(music|songs?|tracks?|tunes|radio|playlist|mix|on\s+youtube|on\s+amazon(?:\s+music)?|on\s+cube)\b",
            cmd,
        )
        if q_m:
            tail_kw = str(q_m.group(2) or "").strip().lower()
            query_txt = re.sub(r"\b(?:on\s+(?:the\s+)?(?:cube|tv|fire\s*tv|youtube|amazon(?:\s+music)?|speakers))\b", "", q_m.group(1)).strip()
            if tail_kw == "mix" and "bootie" in query_txt.lower() and "mix" not in query_txt.lower():
                query_txt = f"{query_txt} mix"
            if query_txt:
                return {
                    "target": "music",
                    "targets": ["music"],
                    "action": f"play:{query_txt}",
                    "speech": f"Playing {query_txt}",
                }
        if not re.search(r"\b(?:workout|exercise|set|timer|rest|show|walk\s*in|intro|last|previous|next)\b", cmd):
            q_free = re.search(r"\bplay\s+(?:some\s+)?([a-z0-9][a-z0-9\s'&.-]{2,64})$", cmd)
            if q_free:
                query_txt = re.sub(r"\b(?:on\s+(?:the\s+)?(?:cube|tv|fire\s*tv|youtube|amazon(?:\s+music)?|speakers))\b", "", q_free.group(1)).strip()
                if query_txt and query_txt not in ("it", "that", "this", "pause", "stop", "resume"):
                    return {
                        "target": "music",
                        "targets": ["music"],
                        "action": f"play:{query_txt}",
                        "speech": f"Playing {query_txt}",
                    }
        if re.search(
            r"\b(?:pause|stop)\s+(?:the\s+|this\s+)?(?:music|song|track|tunes)\b"
            + (r"|^(?:please\s+)?pause(?:\s+it)?(?:\s+(?:now|please))?$" if not workout_active else ""),
            cmd,
        ):
            return {"target": "music", "targets": ["music"], "action": "pause", "speech": "Music paused"}
        if not re.search(r"\b(?:workout|exercise|set|timer|rest)\b", cmd):
            if re.search(
                r"\b(?:pause\s+(?:the\s+|this\s+)?(?:tv|fire\s*tv(?:\s+cube)?|cube|show|movie)"
                r"|stop\s+(?:the\s+|this\s+)?(?:tv|fire\s*tv(?:\s+cube)?|cube|show|movie)"
                r"|(?:fire\s*tv(?:\s+cube)?|cube)\s+pause)\b",
                cmd,
            ):
                return {"target": "music", "targets": ["music"], "action": "pause", "speech": "Paused"}
            if re.search(r"\b(?:resume|unpause|continue)\s+(?:the\s+|this\s+)?(?:music|song|track|tunes)\b", cmd):
                return {"target": "music", "targets": ["music"], "action": "resume", "speech": "Resuming music"}
            if not workout_active and re.search(r"^(?:please\s+)?resume(?:\s+it)?(?:\s+(?:now|please))?$", cmd):
                return {"target": "music", "targets": ["music"], "action": "resume", "speech": "Resuming"}
            if re.search(
                r"^(?:please\s+)?(?:unpause(?:\s+(?:it|(?:the\s+)?(?:tv|fire\s*tv(?:\s+cube)?|cube|show|movie)))?"
                r"|(?:resume|continue)\s+(?:the\s+|this\s+)?(?:tv|fire\s*tv(?:\s+cube)?|cube|show|movie)"
                r"|(?:fire\s*tv(?:\s+cube)?|cube)\s+(?:resume|unpause|play))(?:\s+please)?$",
                cmd,
            ):
                return {"target": "music", "targets": ["music"], "action": "resume", "speech": "Resuming"}
        if re.search(
            r"\b(?:next|skip)\s+(?:this\s+|the\s+|that\s+)?(?:song|track|music|tune|one)\b"
            r"|^(?:please\s+)?skip(?:\s+(?:this|that|it))?(?:\s+please)?$"
            r"|\b(?:fire\s*tv(?:\s+cube)?|cube)\s+(?:next|skip)(?:\s+(?:song|track))?\b",
            cmd,
        ):
            return {"target": "music", "targets": ["music"], "action": "next", "speech": "Next track"}
        if re.search(
            r"\b(?:previous|last|go\s+back\s+a|back\s+a)\s+(?:the\s+)?(?:song|track|music|tune)\b"
            r"|\b(?:fire\s*tv(?:\s+cube)?|cube)\s+(?:previous|prev)(?:\s+(?:song|track))?\b",
            cmd,
        ):
            return {"target": "music", "targets": ["music"], "action": "prev", "speech": "Previous track"}
        if not re.search(r"\b(?:rest|exercise|set|sets)\b", cmd):
            if re.search(
                r"\b(?:rewind|skip\s+back|jump\s+back)(?:\s+(?:the\s+)?(?:tv|fire\s*tv(?:\s+cube)?|cube|music|song|track|show|movie|(?:\d+|ten|fifteen|thirty)\s*(?:seconds?|secs?)))?\b",
                cmd,
            ):
                return {"target": "music", "targets": ["music"], "action": "rewind", "speech": "Rewinding"}
            if re.search(
                r"\b(?:fast\s*forward|skip\s+(?:ahead|forward)|jump\s+(?:ahead|forward))(?:\s+(?:the\s+)?(?:tv|fire\s*tv(?:\s+cube)?|cube|music|song|track|show|movie|(?:\d+|ten|fifteen|thirty)\s*(?:seconds?|secs?)))?\b",
                cmd,
            ):
                return {"target": "music", "targets": ["music"], "action": "ffwd", "speech": "Fast forwarding"}

    # 1c. Denon AVR volume, mute, Night/Normal mode & sound modes (runs before display-noun gate)
    if re.search(
        r"\b(?:normal\s+mode|day\s+mode|full\s+blast|(?:turn\s+off|disable|exit|stop|end)\s+(?:night|quiet|incognito)\s+mode|(?:night|quiet|incognito)\s+mode\s+off)\b",
        cmd,
    ):
        return {"target": "avr", "targets": ["avr"], "action": "night_mode_off", "speech": "Normal mode"}
    if re.search(r"\b(?:(?:late\s+)?night\s+mode|quiet\s+mode|incognito\s+mode)\b", cmd):
        return {"target": "avr", "targets": ["avr"], "action": "night_mode_on", "speech": "Night mode on"}

    if not re.search(r"\b(?:clip|video|replay|mic|microphone)\b", cmd):
        if re.search(
            r"^(?:please\s+)?unmute(?:\s+(?:it|(?:the\s+)?(?:denon|avr|receiver|stereo|music|speakers|audio|volume|sound|tv)))?(?:\s+(?:now|please))?$",
            cmd,
        ):
            return {"target": "avr", "targets": ["avr"], "action": "unmute", "speech": "Unmuted"}
        if re.search(
            r"^(?:please\s+)?mute(?:\s+(?:it|(?:the\s+)?(?:denon|avr|receiver|stereo|music|speakers|audio|volume|sound|tv)))?(?:\s+(?:now|please))?$",
            cmd,
        ):
            return {"target": "avr", "targets": ["avr"], "action": "mute", "speech": "Muted"}

    if not re.search(r"\b(?:reps?|pounds?|lbs?|kg|rpe|sets|seconds?|minutes?)\b", cmd):
        m_vol_up = re.search(
            r"^(?:please\s+)?(?:"
            r"(?:(?:denon|avr|receiver|stereo|music)\s+)?(?:turn|crank|bump|bring|raise|increase)\s+(?:the\s+)?(?:(?:denon|avr|receiver|stereo|music|speaker|audio|master)\s+)?(?:volume|denon|avr|receiver|stereo|music|sound|it)\s+up"
            r"|(?:(?:denon|avr|receiver|stereo|music)\s+)?(?:turn|crank|bump)\s+up\s+(?:the\s+)?(?:(?:denon|avr|receiver|stereo|music|speaker|audio|master)\s+)?(?:volume|denon|avr|receiver|stereo|music|sound)"
            r"|(?:(?:denon|avr|receiver|stereo|music|speaker|audio|master)\s+)?volume\s+up"
            r"|(?:raise|increase|bump|crank)\s+(?:the\s+)?(?:(?:denon|avr|receiver|stereo|music)\s+)?volume"
            r"|(?:(?:make\s+it|a\s+little|a\s+bit|slightly)\s+)?louder"
            r")(?:\s+(?:by\s+)?(?P<num>[a-z0-9.\-\s]+?))?(?:\s+please)?$",
            cmd,
        )
        if m_vol_up:
            delta_str = _extract_vol_delta(m_vol_up.group("num") or "", default=3.0)
            return {"target": "avr", "targets": ["avr"], "action": f"vol_up:{delta_str}", "speech": "Volume up"}

        m_vol_dn = re.search(
            r"^(?:please\s+)?(?:"
            r"(?:(?:denon|avr|receiver|stereo|music)\s+)?(?:turn|bring|drop|lower|decrease)\s+(?:the\s+)?(?:(?:denon|avr|receiver|stereo|music|speaker|audio|master)\s+)?(?:volume|denon|avr|receiver|stereo|music|sound|it)\s+down"
            r"|(?:(?:denon|avr|receiver|stereo|music)\s+)?(?:turn|drop|lower|decrease)\s+down\s+(?:the\s+)?(?:(?:denon|avr|receiver|stereo|music|speaker|audio|master)\s+)?(?:volume|denon|avr|receiver|stereo|music|sound)"
            r"|(?:(?:denon|avr|receiver|stereo|music|speaker|audio|master)\s+)?volume\s+down"
            r"|(?:lower|decrease|drop)\s+(?:the\s+)?(?:(?:denon|avr|receiver|stereo|music)\s+)?volume"
            r"|(?:(?:make\s+it|a\s+little|a\s+bit|slightly)\s+)?(?:quieter|softer)"
            r")(?:\s+(?:by\s+)?(?P<num>[a-z0-9.\-\s]+?))?(?:\s+please)?$",
            cmd,
        )
        if m_vol_dn:
            delta_str = _extract_vol_delta(m_vol_dn.group("num") or "", default=3.0)
            return {"target": "avr", "targets": ["avr"], "action": f"vol_down:{delta_str}", "speech": "Volume down"}

        m_vol_set = re.search(
            r"^(?:please\s+)?(?:(?:denon|avr|receiver|stereo|music)\s+)?(?:"
            r"(?:set|put|change|turn)\s+(?:the\s+)?(?:(?:denon|avr|receiver|stereo|music|speaker|audio|master)\s+)?volume\s+(?:to|at|on)"
            r"|(?:set|put)\s+(?:the\s+)?(?:denon|avr|receiver|stereo|music)\s+(?:volume\s+)?(?:to|at|on)"
            r"|(?:(?:denon|avr|receiver|stereo|music|master)\s+)?volume(?:\s+(?:to|at|on))?"
            r")\s+(?P<num>[a-z0-9.\-\s]+?)(?:\s+please)?$",
            cmd,
        )
        if m_vol_set:
            val = _parse_spoken_number(m_vol_set.group("num"))
            if val is not None and 0.0 <= val <= 80.0:
                clamped = min(float(val), 80.0)
                vol_str = _fmt_vol_num(clamped)
                return {"target": "avr", "targets": ["avr"], "action": f"vol_set:{vol_str}", "speech": f"Volume {vol_str}"}

    if re.search(r"\b(?:(?:denon|avr|receiver)\s+)?(?:treadmill|running|ruck(?:ing)?)\s+mode\b", cmd):
        return {"target": "avr", "targets": ["avr"], "action": "treadmill_mode", "speech": "Treadmill mode"}
    if re.search(r"\b(?:(?:denon|avr|receiver)\s+)?(?:movie\s+mode|tv\s+mode|dolby\s+movie|dolby\s+5\.?1|dolby\s+digital|cinema\s+mode)\b", cmd):
        return {"target": "avr", "targets": ["avr"], "action": "movie_mode", "speech": "Movie mode"}
    if re.search(
        r"\b(?:(?:denon|avr|receiver)\s+)?(?:"
        r"music\s+(?:5\s*ch(?:annel)?\s+)?mode"
        r"|normal\s+mode"
        r"|5\s*ch(?:annel)?\s+(?:music|stereo)"
        r"|5ch\s+(?:music|stereo)"
        r"|multi\s*channel(?:\s+stereo)?"
        r"|multi\s*ch(?:\s+stereo)?"
        r"|all\s*channel(?:\s+stereo)?"
        r"|all\s*speakers(?:\s+stereo)?"
        r")\b",
        cmd,
    ):
        return {"target": "avr", "targets": ["avr"], "action": "music_mode", "speech": "Music mode"}

    # 1d. Fire TV Cube App Launchers (runs before display-noun gate)
    cube_app_patterns: tuple[tuple[str, str, str], ...] = (
        ("youtube", "YouTube", r"\b(?:open|launch|start)\s+(?:up\s+)?youtube(?!\s+music)(?:\s+on\s+(?:the\s+)?(?:tv|fire\s*tv(?:\s+cube)?|cube))?\b"),
        ("amazon_music", "Amazon Music", r"\b(?:open|launch|start)\s+(?:up\s+)?amazon\s+music(?:\s+on\s+(?:the\s+)?(?:tv|fire\s*tv(?:\s+cube)?|cube))?\b"),
        ("netflix", "Netflix", r"\b(?:open|launch|start)\s+(?:up\s+)?netflix(?:\s+on\s+(?:the\s+)?(?:tv|fire\s*tv(?:\s+cube)?|cube))?\b"),
        ("hulu", "Hulu", r"\b(?:open|launch|start)\s+(?:up\s+)?hulu(?:\s+on\s+(?:the\s+)?(?:tv|fire\s*tv(?:\s+cube)?|cube))?\b"),
        ("disney", "Disney Plus", r"\b(?:open|launch|start)\s+(?:up\s+)?disney(?:\s+plus|\+)?(?:\s+on\s+(?:the\s+)?(?:tv|fire\s*tv(?:\s+cube)?|cube))?\b"),
        ("max", "Max", r"\b(?:open|launch|start)\s+(?:up\s+)?(?:hbo(?:\s+max)?|max\s+on\s+(?:the\s+)?(?:tv|fire\s*tv(?:\s+cube)?|cube))\b"),
    )
    for app_key, app_label, pat in cube_app_patterns:
        if re.search(pat, cmd):
            return {"target": "cube", "targets": ["cube"], "action": f"app:{app_key}", "speech": f"Opening {app_label}"}

    # Ignore lifting/cardio cues outright if there are no display/TV/AVR/HDMI/AirPlay words
    if not re.search(
        r"\b(display|tv|tvs|screen|screens|hisense|primary|spin|smartspin|smart\s+spin|tcl|roku|bike|wallboard|wall\s+board|toshiba|denon|avr|stereo|receiver|speakers|hdmi|optiplex|pc|computer|desktop|fire\s*tv|cube|airplay|everything)\b",
        cmd,
    ):
        return None

    # 2. Explicit Denon Cube-input return (e.g., exiting AirPlay back to Fire TV Cube MPLAY)
    if not re.search(r"\b(?:hdmi|hisense|main\s+tv|primary\s+tv|smart\s*spin|wall\s*board)\b", cmd):
        if re.search(
            r"\b(?:denon|avr|receiver)\s+(?:(?:back\s+)?to\s+(?:the\s+)?)?(?:(?:fire\s*tv\s+)?cube|media\s+player|mplay)\b"
            r"|\b(?:switch|put|set|change|go)\s+(?:the\s+)?(?:denon|avr|receiver|audio|stereo|speakers|sound|input)\s+(?:back\s+)?to\s+(?:the\s+)?(?:(?:fire\s*tv\s+)?cube|media\s+player|mplay)\b"
            r"|\b(?:switch\s+|go\s+)?back\s+to\s+(?:the\s+)?(?:fire\s*tv\s+)?cube\b"
            r"|\b(?:exit|stop|end|leave|kill|turn\s+off|switch\s+off|get\s+off|back\s+from)\s+(?:the\s+)?airplay\b"
            r"|\bairplay\s+off\b"
            r"|\bswitch\s+(?:(?:the\s+)?(?:denon|avr|receiver|audio)\s+)?from\s+airplay\b",
            cmd,
        ):
            return {"target": "avr", "targets": ["avr"], "action": "input_cube", "speech": "Denon on Cube"}

    # 2b. Explicit HDMI / Home input switching on Main TV (Hisense)
    if re.search(r"\b(hdmi\s*1|hdmi\s*one|optiplex|pc|computer|desktop)\b", cmd) and re.search(
        r"\b(switch\s+(?!on\b|off\b)|set|change|put|show|go|to|input|hdmi|main|primary|hisense|tv|display)\b", cmd
    ):
        return {"target": "tv", "targets": ["tv"], "action": "hdmi1", "speech": "TV on PC"}

    if not re.search(r"\b(?:fire\s*tv|cube)\b", cmd) and (
        (re.search(r"\b(?:hisense|main\s+tv|primary\s+tv|tv)\b", cmd) and re.search(r"\bhome\b", cmd))
        or (
            re.search(r"\bhisense\b", cmd)
            and re.search(r"\b(?:switch\s+(?!on\b|off\b)|set|change|put|show|go|to|input)\b", cmd)
            and not re.search(r"\b(?:hdmi|optiplex|pc|computer|desktop|denon)\b", cmd)
        )
    ):
        return {"target": "tv", "targets": ["tv"], "action": "home", "speech": "TV home"}

    if re.search(r"\b(hdmi\s*2|hdmi\s*two|fire\s*tv|cube|denon)\b", cmd) and re.search(
        r"\b(switch\s+(?!on\b|off\b)|set|change|put|show|go|to|input|hdmi)\b", cmd
    ):
        return {"target": "tv", "targets": ["tv"], "action": "hdmi2", "speech": "TV on Fire TV"}

    # 3. Denon HDMI Monitor Out & Multi-Ch Stereo commands
    if re.search(r"\b(denon|avr|receiver)\b", cmd):
        if re.search(r"\bmonitor\s*(?:1|one)\b", cmd):
            return {"target": "avr", "targets": ["avr"], "action": "monitor1", "speech": "Denon monitor one"}
        if re.search(r"\bmonitor\s*(?:2|two)\b", cmd):
            return {"target": "avr", "targets": ["avr"], "action": "monitor2", "speech": "Denon monitor two"}
        if re.search(r"\b(?:monitor\s*auto|dual\s*monitor|both\s*monitors)\b", cmd):
            return {"target": "avr", "targets": ["avr"], "action": "monitor_auto", "speech": "Denon dual monitor"}

    # 3b. Fire TV Cube Home screen
    if re.search(r"\b(?:fire\s*tv(?:\s+cube)?|cube)\b", cmd) and re.search(r"\bhome\b", cmd):
        return {"target": "cube", "targets": ["cube"], "action": "home", "speech": "Fire TV Cube home"}

    # 4. Determine power action (on vs off)
    action: str | None = None
    if re.search(r"\b(turn\s+on|power\s+on|switch\s+on|wake(?:\s+up)?|boot(?:\s+up)?|start)\b", cmd) or re.search(
        r"\bon$", cmd
    ):
        action = "on"
    elif re.search(r"\b(turn\s+off|power\s+off|shut\s*(?:off|down)|switch\s+off|sleep|kill)\b", cmd) or re.search(
        r"\boff$", cmd
    ):
        action = "off"

    if action is None:
        # 4b. Fire TV Cube Navigation (only when no power on/off verb matched, e.g. "wake up Fire TV Cube")
        if re.search(r"\b(?:fire\s*tv(?:\s+cube)?|cube)\b", cmd):
            cube_nav_map: tuple[tuple[str, str, str], ...] = (
                ("back", "Cube back", r"\bback\b"),
                ("select", "Cube select", r"\b(?:select|ok|enter)\b"),
                ("up", "Cube up", r"\bup\b"),
                ("down", "Cube down", r"\bdown\b"),
                ("left", "Cube left", r"\bleft\b"),
                ("right", "Cube right", r"\bright\b"),
                ("menu", "Cube menu", r"\bmenu\b"),
                ("play_pause", "Play pause", r"\bplay\s*pause\b"),
            )
            for nav_act, nav_speech, pat in cube_nav_map:
                if re.search(pat, cmd):
                    return {"target": "cube", "targets": ["cube"], "action": nav_act, "speech": nav_speech}
        return None

    # 5. All TVs / Everything
    if re.search(r"\b(all\s+(?:(?:three|3)\s+)?(?:tvs|displays|screens)|armory\s+tvs|everything)\b", cmd):
        return {
            "target": "all_tvs",
            "targets": ["tv", "wallboard", "spin"],
            "action": action,
            "speech": "All TVs on" if action == "on" else "All TVs off",
        }

    # 6. Compound or single targets matched specific-first, blanking matched spans so "SmartSpin TV" != "TV"
    working = cmd
    found: list[tuple[int, str]] = []
    target_patterns = [
        (
            "spin",
            r"\b(?:smart\s*spin(?:\s+(?:tv|display|screen))?|spin(?:\s+bike)?(?:\s+(?:tv|display|screen))?|tcl(?:\s+tv)?|roku(?:\s+tv)?|bike\s+(?:tv|display|screen))\b",
        ),
        (
            "wallboard",
            r"\b(?:wall\s*board(?:\s+(?:tv|display|screen))?|32\s*(?:inch)?\s*tv|toshiba(?:\s+tv)?)\b",
        ),
        (
            "cube",
            r"\b(?:fire\s*tv(?:\s+cube)?|cube)\b",
        ),
        (
            "avr",
            r"\b(?:denon|avr|stereo|receiver|speakers)\b",
        ),
        (
            "tv",
            r"\b(?:(?:main|primary)\s+(?:tv|display|screen)|primary|hisense(?:\s+tv)?|tv)\b",
        ),
    ]
    for tgt_id, pat in target_patterns:
        for m in re.finditer(pat, working):
            found.append((m.start(), tgt_id))
        working = re.sub(pat, lambda m: " " * len(m.group(0)), working)

    if not found:
        return None

    found.sort(key=lambda pair: pair[0])
    ordered: list[str] = []
    for _pos, tgt_id in found:
        if tgt_id not in ordered:
            ordered.append(tgt_id)

    return {
        "target": ordered[0] if len(ordered) == 1 else "multi",
        "targets": ordered,
        "action": action,
        "speech": _format_multi_speech(ordered, action),
    }


class GymDisplayController:
    """Discrete power/input controller across TV, SmartSpin TV, Wallboard, Denon AVR & Open/Close Gym."""

    def __init__(
        self,
        *,
        config: GymDisplaysConfig | None = None,
        adb_controller: Any = None,
        denon_client: Any = None,
        wake_wallboard_fn: Callable[[bool], dict[str, Any]] | None = None,
        ensure_wallboard_fn: Callable[[], dict[str, Any]] | None = None,
        sleep_wallboard_fn: Callable[[], dict[str, Any]] | None = None,
        lights_on_fn: Callable[[], dict[str, Any]] | None = None,
        wol_sender: Callable[[str], list[str]] | None = None,
        http_get: Callable[[str, float], tuple[int, bytes]] | None = None,
        http_post: Callable[[str, bytes, dict[str, str] | None, float], tuple[int, bytes]] | None = None,
        sleep_fn: Callable[[float], None] | None = None,
        allow_network: bool = True,
        state_dir: Path | None = None,
        pc_idle_fn: Callable[[], float | None] | None = None,
        yt_music: Any = None,
    ) -> None:
        self._lock = threading.RLock()
        self.cfg = config or GymDisplaysConfig()
        self.adb = adb_controller
        self.denon = denon_client
        self.yt_music = yt_music
        self._wake_wallboard_fn = wake_wallboard_fn
        self._ensure_wallboard_fn = ensure_wallboard_fn
        self._sleep_wallboard_fn = sleep_wallboard_fn
        self._lights_on_fn = lights_on_fn
        self._wol_sender = wol_sender
        self._http_get = http_get
        self._http_post = http_post
        self._sleep = sleep_fn or time.sleep
        self._allow_network = bool(allow_network)
        self._pc_idle_fn = pc_idle_fn or get_windows_idle_sec
        self.last_primary_probe: dict[str, Any] = {}
        self.last_cube_probe: dict[str, Any] = {}
        self.last_spin_info: dict[str, Any] = {}
        self._primary_last_cmd_ms: int = 0
        self._primary_idle_since_ms: int | None = None
        self._primary_idle_polls: int = 0
        self._primary_last_autosleep_ms: int = 0
        self._primary_idle_state: dict[str, Any] = {}
        self._spin_last_cmd_ms: int = 0
        self._spin_idle_since_ms: int | None = None
        self._spin_last_sig: tuple[str, str] | None = None
        self._spin_last_autosleep_ms: int = 0
        self._spin_idle_state: dict[str, Any] = {}
        self._spin_last_power_on: bool | None = None
        self._spin_last_sync_mono: float = 0.0
        self._spin_last_blind_mono: float = 0.0
        self._close_gym_until_mono: float = 0.0
        self.last_denon_monitor_out: str = ""
        self._denon_monitor_confirmed_mono: float = 0.0
        self.last_primary_input: str = ""
        self.last_primary_power: str = ""
        self._adb_pool: AdbDevicePool = getattr(adb_controller, "pool", None) or AdbDevicePool()
        self._last_music_station_id: str = ""
        self._state_dir = Path(state_dir) if state_dir is not None else None
        self._ip_ctrl_state_path = (self._state_dir / "denon_ip_control_state.json") if self._state_dir else None
        self._ip_ctrl_dump_path = (self._state_dir / "denon_network_dump.json") if self._state_dir else None
        self._denon_ip_ctrl_state: dict[str, Any] = self._load_denon_ip_control_state()
        if self.yt_music is not None and hasattr(self.yt_music, "set_adb_fallback") and self.adb is not None:
            try:
                self.yt_music.set_adb_fallback(
                    lambda act: self._cube_media_keyevent(
                        "126" if str(act or "").strip().lower() == "play" else "85",
                        "Fire TV Cube media play" if str(act or "").strip().lower() == "play" else "Fire TV Cube media toggle",
                    )
                )
            except Exception:
                pass

    def _get_adb_pool(self) -> AdbDevicePool:
        pool = getattr(self.adb, "pool", None)
        return pool if isinstance(pool, AdbDevicePool) else self._adb_pool

    def _adb_disconnect_fn(self, ser: str) -> None:
        if self.adb is not None and hasattr(self.adb, "disconnect_serial"):
            try:
                self.adb.disconnect_serial(ser)
            except Exception:
                pass

    def _load_denon_ip_control_state(self) -> dict[str, Any]:
        if self._ip_ctrl_state_path is not None and self._ip_ctrl_state_path.is_file():
            try:
                raw = json.loads(self._ip_ctrl_state_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and raw.get("state"):
                    return raw
            except Exception:
                pass
        return {"state": "pending"}

    def get_denon_ip_control_state(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._denon_ip_ctrl_state)

    def _save_denon_ip_control_state(self, data: dict[str, Any]) -> None:
        snap = dict(data)
        with self._lock:
            self._denon_ip_ctrl_state = snap
            path = self._ip_ctrl_state_path
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(snap, indent=2), encoding="utf-8")
            tmp.replace(path)

    def _save_denon_network_dump(self, captured_pages: dict[str, str]) -> None:
        if self._ip_ctrl_dump_path is None or not captured_pages:
            return
        payload = {
            "savedAtMs": int(time.time() * 1000),
            "pages": captured_pages,
        }
        self._ip_ctrl_dump_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._ip_ctrl_dump_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(self._ip_ctrl_dump_path)

    def is_denon_tcp_reachable(self, timeout: float = 0.8) -> bool:
        """Fast TCP check to see whether the Denon AVR web interface is currently awake."""
        if self.denon is None:
            return False
        dcfg = self.denon._get_cfg()
        if not getattr(dcfg, "denon_enabled", False):
            return False
        raw_host = str(getattr(dcfg, "denon_host", "") or "").strip()
        if not raw_host:
            return False
        if self._http_get is not None:
            return True
        if not self._allow_network:
            return False
        port = int(getattr(dcfg, "denon_port", 80) or 80)
        host = raw_host
        if ":" in raw_host and not raw_host.startswith("["):
            h_part, _, p_part = raw_host.rpartition(":")
            if p_part.isdigit():
                host = h_part
                port = int(p_part)
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            return False

    def _denon_refresh_setup_page(self, page_url: str) -> None:
        """Fetch sibling `r_*.asp` before `d_*.asp` so Denon BridgeCo refreshes live AVR MCU state."""
        try:
            parsed = urllib.parse.urlparse(page_url)
            parts = parsed.path.rsplit("/", 1)
            fname = parts[-1]
            if not fname.lower().startswith("d_"):
                return
            r_fname = ("r_" if fname.startswith("d_") else "R_") + fname[2:]
            r_path = f"{parts[0]}/{r_fname}" if len(parts) == 2 else r_fname
            r_url = urllib.parse.urlunparse(parsed._replace(path=r_path))
            code, _ = self._do_get(r_url, 2.5)
            if code < 400:
                self._sleep(0.35)
        except Exception:
            pass

    def ensure_denon_ip_control_always_on(self, *, force: bool = False, max_age_sec: float | None = None) -> dict[str, Any]:
        """Crawl Denon `/SETUP/NETWORK/`, verify or set IP Control = Always On, else safely dump HTML."""
        if not force:
            cur = self.get_denon_ip_control_state()
            if cur.get("state") == "verified_always_on":
                if max_age_sec is None:
                    return {**cur, "ok": True}
                try:
                    age_ms = time.time() * 1000.0 - float(cur.get("updatedAtMs") or 0.0)
                    if 0.0 <= age_ms < float(max_age_sec) * 1000.0:
                        return {**cur, "ok": True}
                except (TypeError, ValueError):
                    pass

        if self.denon is None:
            return {"ok": False, "state": "pending", "error": "Denon client unavailable"}
        dcfg = self.denon._get_cfg()
        base = self.denon._base_url(dcfg)
        if not getattr(dcfg, "denon_enabled", False) or not base:
            return {"ok": False, "state": "pending", "error": "Denon disabled or unconfigured"}

        base_netloc = urllib.parse.urlparse(base).netloc.lower()
        seed_paths = (
            "/SETUP/NETWORK/IPCONTROL/d_ipcontrol.asp",
            "/SETUP/NETWORK/d_ipcontrol.asp",
            "/SETUP/NETWORK/NETCONTROL/d_netcontrol.asp",
            "/SETUP/NETWORK/d_netcontrol.asp",
            "/SETUP/NETWORK/d_network.asp",
            "/SETUP/NETWORK/f_network.asp",
            "/SETUP/NETWORK/l_network.asp",
            "/SETUP/l_menu.asp",
            "/SETUP/l_setup.asp",
            "/SETUP/f_setup.asp",
        )
        queue: list[str] = [urllib.parse.urljoin(base + "/", p) for p in seed_paths]
        seen: set[str] = set()
        captured_pages: dict[str, str] = {}
        reachable_any = False

        while queue and len(seen) < 20:
            url = queue.pop(0)
            if url in seen:
                continue
            seen.add(url)
            try:
                self._denon_refresh_setup_page(url)
                code, raw = self._do_get(url, 3.0)
            except Exception:
                continue
            if code < 500:
                reachable_any = True
            if not (200 <= code < 300):
                continue
            html_txt = raw.decode("utf-8", errors="ignore")
            path_key = urllib.parse.urlparse(url).path or url
            captured_pages[path_key] = html_txt[:32000]

            for link_m in re.finditer(
                r'(?:href|src)\s*=\s*["\']([^"\']+)["\']|["\']([^"\']*\.(?:asp|html?)(?:\?[^"\']*)?)["\']',
                html_txt,
                re.I,
            ):
                cand = (link_m.group(1) or link_m.group(2) or "").strip()
                if not cand or cand.startswith(("#", "javascript:", "mailto:")):
                    continue
                joined = urllib.parse.urljoin(url, cand).split("#", 1)[0]
                parsed_j = urllib.parse.urlparse(joined)
                if parsed_j.netloc.lower() != base_netloc or joined in seen:
                    continue
                upper_p = parsed_j.path.upper()
                fname_low = parsed_j.path.rsplit("/", 1)[-1].lower()
                if fname_low.startswith("s_"):
                    continue
                if (
                    any(tok in upper_p for tok in ("NETWORK", "IPCONTROL", "NETCONTROL", "STANDBY"))
                    or upper_p.startswith(("/SETUP/L_", "/SETUP/F_"))
                ):
                    queue.append(joined)

        if not reachable_any:
            return {
                "ok": False,
                "state": "pending",
                "reachable": False,
                "error": "Denon unreachable (in standby)",
            }

        self._save_denon_network_dump(captured_pages)

        for path_key, page_html in captured_pages.items():
            page_url = urllib.parse.urljoin(base + "/", path_key)
            match = find_denon_ip_control_form(page_html)
            if not match:
                continue

            if match["alreadyAlwaysOn"]:
                res = {
                    "ok": True,
                    "state": "verified_always_on",
                    "changed": False,
                    "page": page_url,
                    "field": match["fieldName"],
                    "value": match["alwaysOnValue"],
                    "updatedAtMs": int(time.time() * 1000),
                }
                self._save_denon_ip_control_state(res)
                return res

            action_rel = str(match.get("action") or "").strip()
            if action_rel:
                post_url = urllib.parse.urljoin(page_url, action_rel)
            else:
                parsed_p = urllib.parse.urlparse(page_url)
                parts = parsed_p.path.rsplit("/", 1)
                fname = parts[-1]
                if not fname.lower().startswith("d_"):
                    res = {
                        "ok": False,
                        "state": "needs_review",
                        "changed": False,
                        "page": page_url,
                        "dumpPath": str(self._ip_ctrl_dump_path or ""),
                        "error": f"No safe POST target for {path_key}",
                        "updatedAtMs": int(time.time() * 1000),
                    }
                    self._save_denon_ip_control_state(res)
                    return res
                new_fname = ("s_" if fname.startswith("d_") else "S_") + fname[2:]
                new_path = f"{parts[0]}/{new_fname}" if len(parts) == 2 else new_fname
                post_url = urllib.parse.urlunparse(parsed_p._replace(path=new_path))

            post_fields = dict(match["fields"])
            post_fields[match["fieldName"]] = match["alwaysOnValue"]
            encoded = urllib.parse.urlencode(post_fields).encode("ascii")
            try:
                pcode, _ = self._do_post(
                    post_url,
                    encoded,
                    {"Content-Type": "application/x-www-form-urlencoded"},
                    3.5,
                )
            except Exception as exc:
                res = {
                    "ok": False,
                    "state": "needs_review",
                    "changed": False,
                    "page": page_url,
                    "postUrl": post_url,
                    "dumpPath": str(self._ip_ctrl_dump_path or ""),
                    "error": f"Denon POST failed: {exc}",
                    "updatedAtMs": int(time.time() * 1000),
                }
                self._save_denon_ip_control_state(res)
                return res

            if pcode >= 400:
                res = {
                    "ok": False,
                    "state": "needs_review",
                    "changed": False,
                    "page": page_url,
                    "postUrl": post_url,
                    "dumpPath": str(self._ip_ctrl_dump_path or ""),
                    "error": f"Denon POST returned HTTP {pcode}",
                    "updatedAtMs": int(time.time() * 1000),
                }
                self._save_denon_ip_control_state(res)
                return res

            self._sleep(1.0)
            try:
                self._denon_refresh_setup_page(page_url)
                vcode, vraw = self._do_get(page_url, 3.0)
            except Exception as exc:
                res = {
                    "ok": False,
                    "state": "needs_review",
                    "changed": False,
                    "page": page_url,
                    "postUrl": post_url,
                    "dumpPath": str(self._ip_ctrl_dump_path or ""),
                    "error": f"Denon verify GET failed: {exc}",
                    "updatedAtMs": int(time.time() * 1000),
                }
                self._save_denon_ip_control_state(res)
                return res

            v_match = find_denon_ip_control_form(vraw.decode("utf-8", errors="ignore")) if vcode < 400 else None
            if v_match and v_match["alreadyAlwaysOn"]:
                res = {
                    "ok": True,
                    "state": "verified_always_on",
                    "changed": True,
                    "page": page_url,
                    "postUrl": post_url,
                    "field": v_match["fieldName"],
                    "value": v_match["alwaysOnValue"],
                    "updatedAtMs": int(time.time() * 1000),
                }
                self._save_denon_ip_control_state(res)
                return res

            res = {
                "ok": False,
                "state": "needs_review",
                "changed": False,
                "page": page_url,
                "postUrl": post_url,
                "dumpPath": str(self._ip_ctrl_dump_path or ""),
                "error": "POST succeeded but re-read did not confirm Always On",
                "updatedAtMs": int(time.time() * 1000),
            }
            self._save_denon_ip_control_state(res)
            return res

        res = {
            "ok": False,
            "state": "needs_review",
            "changed": False,
            "capturedPages": sorted(captured_pages.keys()),
            "dumpPath": str(self._ip_ctrl_dump_path or ""),
            "message": "Denon web pages captured; no safe standalone IP Control form matched (zero settings modified)",
            "updatedAtMs": int(time.time() * 1000),
        }
        self._save_denon_ip_control_state(res)
        return res

    def get_config(self) -> GymDisplaysConfig:
        with self._lock:
            return self.cfg

    def update_config(self, raw: dict[str, Any]) -> GymDisplaysConfig:
        with self._lock:
            cur = self.cfg.to_dict()
            if isinstance(raw, dict):
                if isinstance(raw.get("primary"), dict):
                    cur["primary"] = {**cur["primary"], **raw["primary"]}
                if isinstance(raw.get("spin"), dict):
                    cur["spin"] = {**cur["spin"], **raw["spin"]}
                for k in (
                    "cubeHost",
                    "cubeAdbPort",
                    "openGymPlayMusic",
                    "openGymMusicProvider",
                    "openGymMusicUrl",
                    "openGymMusicQuery",
                    "idleSleepSec",
                ):
                    if k in raw:
                        cur[k] = raw[k]
            self.cfg = GymDisplaysConfig.from_dict(cur)
            return self.cfg

    def _do_get(self, url: str, timeout: float = 1.5) -> tuple[int, bytes]:
        if self._http_get is not None:
            return self._http_get(url, timeout)
        if not self._allow_network:
            raise RuntimeError("Network I/O disabled in offline mode")
        return _default_http_get(url, timeout)

    def _do_post(
        self,
        url: str,
        body: bytes = b"",
        headers: dict[str, str] | None = None,
        timeout: float = 2.0,
    ) -> tuple[int, bytes]:
        if self._http_post is not None:
            return self._http_post(url, body, headers, timeout)
        if not self._allow_network:
            raise RuntimeError("Network I/O disabled in offline mode")
        return _default_http_post(url, body, headers, timeout)

    @staticmethod
    def _adb_serial(host: str, port: int) -> str:
        clean = str(host or "").strip()
        if not clean:
            return ""
        return clean if ":" in clean else f"{clean}:{int(port)}"

    def set_denon_monitor_out(self, mode: str, *, allow_blind_fallback: bool = True) -> dict[str, Any]:
        """Switch Denon AVR-3313CI HDMI Monitor Out (`AUTO`, `1`, or `2`) safely via read-before-write."""
        m = str(mode or "").strip().upper()
        if m not in ("AUTO", "1", "2"):
            return {"ok": False, "error": f"Invalid monitor mode: {mode}"}
        if self.denon is None:
            return {"ok": False, "error": "Denon client unavailable"}
        dcfg = self.denon._get_cfg()
        base = self.denon._base_url(dcfg)
        if not dcfg.denon_enabled or not base:
            return {"ok": False, "error": "Denon disabled or unconfigured"}

        try:
            video_url = f"{base}/SETUP/VIDEO/d_video.asp"
            self._denon_refresh_setup_page(video_url)
            code, raw = self._do_get(video_url, 3.5)
            if code < 400:
                fields = _parse_denon_video_form(raw.decode("utf-8", errors="ignore"))
                if "radioMonitorOut" in fields:
                    if str(fields.get("radioMonitorOut") or "").strip().upper() == m:
                        self.last_denon_monitor_out = m
                        self._denon_monitor_confirmed_mono = time.monotonic()
                        return {"ok": True, "monitorOut": m, "via": "noop_already_set"}
                    fields["radioMonitorOut"] = m
                    encoded = urllib.parse.urlencode(fields).encode("ascii")
                    pcode, _ = self._do_post(
                        f"{base}/SETUP/VIDEO/s_video.asp",
                        encoded,
                        {"Content-Type": "application/x-www-form-urlencoded"},
                        3.5,
                    )
                    if pcode < 400:
                        self.last_denon_monitor_out = m
                        self._denon_monitor_confirmed_mono = time.monotonic()
                        return {"ok": True, "monitorOut": m, "via": "s_video.asp"}
        except Exception:
            pass

        if not allow_blind_fallback:
            # Never blindly blast VSMONI* over Telnet on a transient HTTP read hiccup during
            # steady-state polling — Denon AVR-3313CI re-handshakes HDMI (blacking out Spin TV
            # and briefly clipping audio) whenever VSMONI* is sent redundantly.
            return {"ok": False, "monitorOut": m, "via": "read_failed_skipped", "skipped": True}

        cmd = "VSMONIAUTO" if m == "AUTO" else f"VSMONI{m}"
        res = self.denon.send_command(cmd)
        if res.get("ok"):
            self.last_denon_monitor_out = m
            self._denon_monitor_confirmed_mono = time.monotonic()
        return {**res, "monitorOut": m, "via": "direct"}

    def sync_denon_monitor_for_spin(
        self,
        *,
        spin_expected_on: bool | None = None,
        allow_blind_fallback: bool = True,
    ) -> dict[str, Any]:
        """Keep Denon on single sink when TCL SmartSpin is OFF so Hisense never blacks out."""
        cfg = self.get_config().spin
        if not cfg.auto_denon_dual or self.denon is None:
            return {"ok": True, "skipped": True}
        if spin_expected_on is not None:
            spin_on = bool(spin_expected_on)
        elif cfg.host:
            info = self.get_roku_info(cfg.host, cfg.ecp_port)
            spin_on = bool(info.get("ok") and info.get("powerMode") == "PowerOn")
        else:
            spin_on = False
        target = "AUTO" if spin_on else (cfg.primary_denon_monitor if cfg.primary_denon_monitor in ("1", "2") else "1")
        if (
            self._allow_network
            and self.last_denon_monitor_out == target
            and (time.monotonic() - self._denon_monitor_confirmed_mono) < 15.0
        ):
            return {"ok": True, "monitorOut": target, "via": "cached_noop"}
        return self.set_denon_monitor_out(target, allow_blind_fallback=allow_blind_fallback)

    def poll_spin_power_sync(self, *, force_recheck_sec: float = 300.0) -> dict[str, Any]:
        """Watch TCL SmartSpin Roku power state so physical-remote ON/OFF keeps Denon Monitor Out synced."""
        cfg = self.get_config().spin
        if not cfg.enabled or not cfg.host or not cfg.auto_denon_dual or self.denon is None:
            return {"ok": True, "skipped": True, "reason": "disabled"}
        now_m = time.monotonic()
        with self._lock:
            if now_m < self._close_gym_until_mono:
                return {"ok": True, "skipped": True, "reason": "close_gym_cooldown"}
        info = self.get_roku_info(cfg.host, cfg.ecp_port)
        if not info.get("ok"):
            return {"ok": False, "skipped": True, "reason": "roku_unreachable"}
        spin_on = info.get("powerMode") == "PowerOn"
        target = "AUTO" if spin_on else (cfg.primary_denon_monitor if cfg.primary_denon_monitor in ("1", "2") else "1")
        with self._lock:
            prev = self._spin_last_power_on
            last_sync = self._spin_last_sync_mono
            last_blind = self._spin_last_blind_mono
            confirmed_mono = self._denon_monitor_confirmed_mono
            self._spin_last_power_on = spin_on
        state_changed = (prev is None or prev != spin_on)
        if not state_changed and (now_m - last_sync) < float(force_recheck_sec):
            return {"ok": True, "changed": False, "spinOn": spin_on}
        if (
            not state_changed
            and float(force_recheck_sec) > 0.0
            and self.last_denon_monitor_out == target
            and confirmed_mono > 0.0
            and (now_m - confirmed_mono) < float(force_recheck_sec)
        ):
            with self._lock:
                self._spin_last_sync_mono = now_m
            return {
                "ok": True,
                "changed": False,
                "prevSpinOn": prev,
                "spinOn": spin_on,
                "denon": {"ok": True, "monitorOut": target, "via": "noop_already_set", "cached": True},
            }

        st = self.denon.get_status()
        if not st.get("ok") or st.get("power") != "ON":
            with self._lock:
                self.last_denon_monitor_out = ""
            return {
                "ok": True,
                "changed": (prev is not None and prev != spin_on),
                "prevSpinOn": prev,
                "spinOn": spin_on,
                "skipped": True,
                "reason": "denon_standby",
            }
        # Only allow blind VSMONI* fallback on an actual observed Spin TV power transition
        # (OFF <-> ON), never on startup or steady-state background rechecks, and rate-limit
        # consecutive blind writes.
        allow_blind = (
            (prev is not None and prev != spin_on)
            and (self.last_denon_monitor_out != target)
            and (last_blind <= 0.0 or (now_m - last_blind) >= 30.0 or not self._allow_network)
        )
        res = self.sync_denon_monitor_for_spin(spin_expected_on=spin_on, allow_blind_fallback=allow_blind)
        if isinstance(res, dict) and res.get("via") == "cached_noop":
            res = {**res, "via": "noop_already_set", "cached": True}
        if isinstance(res, dict) and res.get("via") == "direct":
            with self._lock:
                self._spin_last_blind_mono = now_m
        if res.get("ok") or res.get("via") == "read_failed_skipped":
            with self._lock:
                self._spin_last_sync_mono = now_m
        return {
            "ok": bool(res.get("ok")),
            "changed": (prev is not None and prev != spin_on),
            "prevSpinOn": prev,
            "spinOn": spin_on,
            "denon": res,
        }

    def probe_primary(self) -> dict[str, Any]:
        cfg = self.get_config().primary
        ser = self._adb_serial(cfg.host, cfg.adb_port)
        if not ser:
            return {"ok": False, "state": "unconfigured", "message": "Main TV IP not set."}
        if self.adb is None:
            return {"ok": False, "state": "error", "serial": ser, "message": "ADB controller unavailable."}
        with self._get_adb_pool().session(ser, disconnect_fn=self._adb_disconnect_fn, idle_disconnect_sec=0.0):
            st, detail = self.adb._connect_and_status(ser)
            if st != "device":
                res = {"ok": False, "state": st, "serial": ser, "message": f"ADB {st}: {detail}"}
                self.last_primary_probe = res
                return res

            def _sh(*args: str) -> str:
                rc, out, _ = self.adb._run(["-s", ser, "shell", *args], timeout=4.5)
                return out.strip() if rc == 0 else ""

            model = (_sh("getprop", "ro.product.model").splitlines() or [""])[0].strip()
            pwr = _sh("dumpsys", "power")
            wake_m = re.search(r"mWakefulness=(\w+)", pwr)
            disp_m = re.search(r"Display Power:\s*state=(\w+)", pwr)
            tvin = _sh("dumpsys", "tv_input")
            active_inp = re.search(r"^\s*inputId:\s*(\S+)", tvin, re.M)
            hdmi_ids = sorted(set(re.findall(r"com\.mediatek\.tis/\.HdmiInputService/HW\d+", tvin)))
            res = {
                "ok": True,
                "state": "device",
                "serial": ser,
                "model": model,
                "wakefulness": wake_m.group(1) if wake_m else "",
                "displayPower": disp_m.group(1) if disp_m else "",
                "activeInput": active_inp.group(1) if active_inp else "",
                "hdmiInputs": hdmi_ids,
                "message": f"{model or ser} · {disp_m.group(1) if disp_m else '?'} · {active_inp.group(1) if active_inp else '?'}",
            }
            self.last_primary_probe = res
            return res

    def probe_cube(self) -> dict[str, Any]:
        """Probe Fire TV Cube ADB wakefulness & display power state without waking the device."""
        cfg = self.get_config()
        ser = self._adb_serial(cfg.cube_host, cfg.cube_adb_port)
        if not ser:
            res = {"ok": False, "state": "unconfigured", "message": "Fire TV Cube IP not set."}
            self.last_cube_probe = res
            return res
        if self.adb is None:
            res = {"ok": False, "state": "error", "serial": ser, "message": "ADB controller unavailable."}
            self.last_cube_probe = res
            return res
        with self._get_adb_pool().session(ser):
            st, detail = self.adb._connect_and_status(ser)
            if st != "device":
                res = {"ok": False, "state": st, "serial": ser, "message": f"ADB {st}: {detail}"}
                self.last_cube_probe = res
                return res

            def _sh(*args: str) -> str:
                rc, out, _ = self.adb._run(["-s", ser, "shell", *args], timeout=4.5)
                return out.strip() if rc == 0 else ""

            model = (_sh("getprop", "ro.product.model").splitlines() or [""])[0].strip()
            pwr = _sh("dumpsys", "power")
            wake_m = re.search(r"mWakefulness=(\w+)", pwr)
            disp_m = re.search(r"Display Power:\s*state=(\w+)", pwr)
            wakefulness = wake_m.group(1) if wake_m else ""
            display_power = disp_m.group(1) if disp_m else ""
            res = {
                "ok": True,
                "state": "device",
                "serial": ser,
                "model": model,
                "wakefulness": wakefulness,
                "displayPower": display_power,
                "message": f"{model or ser} · {wakefulness or '?'} · Display {display_power or '?'}",
            }
            self.last_cube_probe = res
            return res

    def _ensure_no_deep_sleep(self, ser: str) -> None:
        if self.adb is not None and hasattr(self.adb, "apply_no_deep_sleep"):
            try:
                self.adb.apply_no_deep_sleep(ser)
            except Exception:
                pass

    def enforce_no_deep_sleep_all(self, wallboard_cfg: Any | None = None) -> dict[str, Any]:
        """Connect briefly to Wallboard, Main TV, and Fire TV Cube to lock out deep sleep & Doze."""
        if self.adb is None:
            return {"ok": False, "error": "ADB controller unavailable"}
        cfg = self.get_config()
        targets: list[tuple[str, str, bool]] = []
        if wallboard_cfg is not None and getattr(wallboard_cfg, "enabled", True):
            wb_ser = self._adb_serial(getattr(wallboard_cfg, "fire_tv_host", ""), int(getattr(wallboard_cfg, "adb_port", 5555) or 5555))
            if wb_ser:
                targets.append(("wallboard", wb_ser, True))
        if cfg.primary.enabled and cfg.primary.host:
            p_ser = self._adb_serial(cfg.primary.host, cfg.primary.adb_port)
            if p_ser:
                targets.append(("primary", p_ser, True))
        if cfg.cube_host:
            c_ser = self._adb_serial(cfg.cube_host, cfg.cube_adb_port)
            if c_ser:
                targets.append(("cube", c_ser, False))

        pool = self._get_adb_pool()
        results: dict[str, Any] = {}
        for key, ser, should_disconnect in targets:
            try:
                with pool.session(
                    ser,
                    disconnect_fn=self._adb_disconnect_fn if should_disconnect else None,
                    idle_disconnect_sec=0.0 if should_disconnect else None,
                ):
                    st, detail = self.adb._connect_and_status(ser)
                    if st != "device":
                        results[key] = {"ok": False, "serial": ser, "state": st, "detail": detail}
                        continue
                    ok, msg = (
                        self.adb.apply_no_deep_sleep(ser)
                        if hasattr(self.adb, "apply_no_deep_sleep")
                        else (True, "")
                    )
                    results[key] = {"ok": bool(ok), "serial": ser, "message": msg}
            except Exception as exc:
                results[key] = {"ok": False, "serial": ser, "error": str(exc)}
        return {"ok": any(bool(v.get("ok")) for v in results.values()), "results": results}

    def _is_real_adb_net(self) -> bool:
        return bool(
            self._allow_network
            and self.adb is not None
            and getattr(self.adb, "_runner", None) == getattr(self.adb, "_default_runner", None)
        )

    def _sync_denon_monitor_for_spin_async(
        self,
        *,
        spin_expected_on: bool | None = None,
        allow_blind_fallback: bool = True,
    ) -> dict[str, Any]:
        if not self._allow_network:
            return self.sync_denon_monitor_for_spin(
                spin_expected_on=spin_expected_on,
                allow_blind_fallback=allow_blind_fallback,
            )
        threading.Thread(
            target=self.sync_denon_monitor_for_spin,
            kwargs={
                "spin_expected_on": spin_expected_on,
                "allow_blind_fallback": allow_blind_fallback,
            },
            name="armory-denon-mon-sync",
            daemon=True,
        ).start()
        return {"ok": True, "queued": True}

    def _wait_wol_tcp_port(self, host: str, port: int, *, timeout_sec: float = 3.6, interval_sec: float = 0.25) -> bool:
        """Poll TCP reachability at short 250 ms intervals after WoL instead of blind 1.2 s sleeps."""
        if _tcp_port_reachable is _ORIG_TCP_PORT_REACHABLE:
            return wait_for_tcp_port(
                host,
                int(port),
                timeout_sec=timeout_sec,
                interval_sec=interval_sec,
                probe_timeout=0.45,
            )
        steps = max(1, int(round(timeout_sec / max(0.05, interval_sec))))
        for _ in range(steps):
            self._sleep(interval_sec)
            if _tcp_port_reachable(host, port, 0.45):
                return True
        return False

    def _connect_primary_fast(self, cfg: Any, ser: str) -> tuple[str, str, bool]:
        """Connect to Hisense ADB with fast 450 ms TCP pre-check so cold standby fires WoL immediately."""
        real_net = self._is_real_adb_net()
        wol_sent = False
        if real_net and cfg.mac and self._wol_sender is not None and not _tcp_port_reachable(cfg.host, cfg.adb_port, 0.45):
            self._wol_sender(cfg.mac)
            wol_sent = True
            self._wait_wol_tcp_port(cfg.host, cfg.adb_port, timeout_sec=3.0, interval_sec=0.25)
        st, detail = self._connect_adb_status(ser, reset_offline=wol_sent)
        if st != "device" and cfg.mac and self._wol_sender is not None:
            self._wol_sender(cfg.mac)
            wol_sent = True
            self._sleep(0.8)
            st, detail = self._connect_adb_status(ser, reset_offline=True)
        return st, detail, wol_sent

    def _control_primary(self, action: str) -> dict[str, Any]:
        cfg = self.get_config().primary
        if not cfg.enabled:
            return {"ok": False, "target": "tv", "action": action, "error": "Main TV disabled"}
        ser = self._adb_serial(cfg.host, cfg.adb_port)
        if not ser or self.adb is None:
            return {"ok": False, "target": "tv", "action": action, "error": "Main TV IP or ADB missing"}

        real_net = self._is_real_adb_net()
        pool = self._get_adb_pool()
        if action == "off":
            with pool.session(ser, disconnect_fn=self._adb_disconnect_fn, idle_disconnect_sec=0.0):
                if real_net and not _tcp_port_reachable(cfg.host, cfg.adb_port, 0.45):
                    with self._lock:
                        self._primary_idle_since_ms = None
                        self._primary_idle_polls = 0
                        self.last_primary_power = "off"
                    return {
                        "ok": True,
                        "target": "tv",
                        "action": "off",
                        "serial": ser,
                        "alreadyAsleep": True,
                        "message": "TV already asleep",
                    }
                st, detail = self.adb._connect_and_status(ser)
                if st != "device":
                    return {"ok": False, "target": "tv", "action": action, "state": st, "error": f"ADB {st}: {detail}"}
                if real_net:
                    rc, out, err = self.adb._run(
                        ["-s", ser, "shell", "nohup input keyevent 223 >/dev/null 2>&1 &"],
                        timeout=2.5,
                    )
                else:
                    rc, out, err = self.adb._run(["-s", ser, "shell", "input", "keyevent", "223"], timeout=4.0)
                if rc == 0:
                    with self._lock:
                        self._primary_idle_since_ms = None
                        self._primary_idle_polls = 0
                        self.last_primary_power = "off"
                    self._sleep(0.15)
                return {
                    "ok": rc == 0,
                    "target": "tv",
                    "action": "off",
                    "serial": ser,
                    "message": "TV put to sleep (discrete KEYCODE_SLEEP)" if rc == 0 else (err or out).strip(),
                }

        with pool.session(
            ser,
            disconnect_fn=self._adb_disconnect_fn if real_net else None,
            idle_disconnect_sec=25.0 if real_net else None,
        ):
            if action == "on":
                st, detail, _ = self._connect_primary_fast(cfg, ser)
                if st != "device":
                    return {"ok": False, "target": "tv", "action": action, "state": st, "error": f"ADB {st}: {detail}"}
                self._ensure_no_deep_sleep(ser)
                if real_net:
                    rc, out, err = self.adb._run(
                        ["-s", ser, "shell", "nohup input keyevent 224 >/dev/null 2>&1 &"],
                        timeout=3.0,
                    )
                else:
                    rc, out, err = self.adb._run(["-s", ser, "shell", "input", "keyevent", "224"], timeout=4.0)
                if rc == 0:
                    with self._lock:
                        self._primary_last_cmd_ms = int(time.time() * 1000)
                        self._primary_idle_since_ms = None
                        self._primary_idle_polls = 0
                        self.last_primary_power = "on"
                return {
                    "ok": rc == 0,
                    "target": "tv",
                    "action": "on",
                    "serial": ser,
                    "message": "TV woken (discrete KEYCODE_WAKEUP)" if rc == 0 else (err or out).strip(),
                }

            if action in ("home", "hisense"):
                st, detail, wol_sent = self._connect_primary_fast(cfg, ser)
                if st != "device":
                    return {"ok": False, "target": "tv", "action": "home", "state": st, "error": f"ADB {st}: {detail}"}
                now_ms = int(time.time() * 1000)
                with self._lock:
                    recently_active = (now_ms - self._primary_last_cmd_ms) < 1_200_000 and self._primary_last_cmd_ms > 0
                if wol_sent or not recently_active:
                    if real_net:
                        self.adb._run(["-s", ser, "shell", "nohup input keyevent 224 >/dev/null 2>&1 &"], timeout=3.0)
                    else:
                        self.adb._run(["-s", ser, "shell", "input", "keyevent", "224"], timeout=4.0)
                    self._sleep(0.2)
                if real_net:
                    rc, out, err = self.adb._run(
                        ["-s", ser, "shell", "am start -a android.intent.action.MAIN -c android.intent.category.HOME"],
                        timeout=3.0,
                    )
                    if rc != 0:
                        rc, out, err = self.adb._run(
                            ["-s", ser, "shell", "nohup input keyevent 3 >/dev/null 2>&1 &"],
                            timeout=3.0,
                        )
                else:
                    rc, out, err = self.adb._run(
                        ["-s", ser, "shell", "input", "keyevent", "3"],
                        timeout=4.0,
                    )
                if rc == 0:
                    with self._lock:
                        self._primary_last_cmd_ms = int(time.time() * 1000)
                        self._primary_idle_since_ms = None
                        self._primary_idle_polls = 0
                        self.last_primary_input = "home"
                        self.last_primary_power = "on"
                return {
                    "ok": rc == 0,
                    "target": "tv",
                    "action": "home",
                    "keycode": "3",
                    "message": "Switched TV to Hisense Home (KEYCODE_HOME)" if rc == 0 else (err or out).strip(),
                }

            if action in ("hdmi1", "pc", "hdmi2", "firetv"):
                is_hdmi1 = action in ("hdmi1", "pc")
                input_id = cfg.hdmi_optiplex_input if is_hdmi1 else cfg.hdmi_denon_input
                if not input_id:
                    return {"ok": False, "target": "tv", "action": action, "error": "HDMI input ID not configured"}
                keycode = resolve_hdmi_keyevent(input_id, "243" if is_hdmi1 else "244")
                st, detail, wol_sent = self._connect_primary_fast(cfg, ser)
                if st != "device":
                    return {"ok": False, "target": "tv", "action": action, "state": st, "error": f"ADB {st}: {detail}"}
                now_ms = int(time.time() * 1000)
                with self._lock:
                    recently_active = (now_ms - self._primary_last_cmd_ms) < 1_200_000 and self._primary_last_cmd_ms > 0
                if wol_sent or not recently_active:
                    if real_net:
                        self.adb._run(["-s", ser, "shell", "nohup input keyevent 224 >/dev/null 2>&1 &"], timeout=3.0)
                    else:
                        self.adb._run(["-s", ser, "shell", "input", "keyevent", "224"], timeout=4.0)
                    self._sleep(0.2)
                if real_net:
                    rc, out, err = self.adb._run(
                        ["-s", ser, "shell", f"nohup input keyevent {keycode} >/dev/null 2>&1 &"],
                        timeout=3.0,
                    )
                else:
                    rc, out, err = self.adb._run(
                        ["-s", ser, "shell", "input", "keyevent", keycode],
                        timeout=4.0,
                    )
                if rc == 0:
                    with self._lock:
                        self._primary_last_cmd_ms = int(time.time() * 1000)
                        self._primary_idle_since_ms = None
                        self._primary_idle_polls = 0
                        self.last_primary_input = "hdmi1" if is_hdmi1 else "hdmi2"
                        self.last_primary_power = "on"
                denon_res = self._sync_denon_monitor_for_spin_async() if (rc == 0 and not is_hdmi1) else None
                return {
                    "ok": rc == 0,
                    "target": "tv",
                    "action": action,
                    "keycode": keycode,
                    "inputId": input_id,
                    **({"denonMonitor": denon_res} if denon_res is not None else {}),
                    "message": (
                        f"Switched TV to {'HDMI 1 (PC)' if is_hdmi1 else 'HDMI 2 (Fire TV)'} (keyevent {keycode})"
                        if rc == 0
                        else (err or out).strip()
                    ),
                }

        return {"ok": False, "target": "tv", "action": action, "error": f"Unsupported action: {action}"}

    def _connect_adb_status(self, ser: str, *, reset_offline: bool = False) -> tuple[str, str]:
        if self.adb is None:
            return "offline", "ADB controller unavailable"
        if reset_offline:
            try:
                return self.adb._connect_and_status(ser, reset_offline=True)
            except TypeError:
                pass
        return self.adb._connect_and_status(ser)

    def _evict_stale_adb_youtube_tasks(self, ser: str, stale: list[dict[str, int]]) -> dict[str, Any]:
        if not stale:
            return {"ok": True, "cleared": False, "tasks": []}
        rc_fs, out_fs, err_fs = self.adb._run(
            ["-s", ser, "shell", "am", "force-stop", YOUTUBE_TV_PACKAGE],
            timeout=4.0,
        )
        stack_ids = sorted({int(t["stackId"]) for t in stale if int(t.get("stackId") or 0) > 0})
        removed_stacks: list[int] = []
        for sid in stack_ids:
            rc_rm, _out_rm, _err_rm = self.adb._run(
                ["-s", ser, "shell", "am", "stack", "remove", str(sid)],
                timeout=4.0,
            )
            if rc_rm == 0:
                removed_stacks.append(sid)
        return {
            "ok": rc_fs == 0,
            "cleared": True,
            "tasks": stale,
            "stackIds": stack_ids,
            "removedStackIds": removed_stacks,
            **({"error": (err_fs or out_fs).strip() or f"force-stop rc={rc_fs}"} if rc_fs != 0 else {}),
        }

    def _clear_stale_adb_youtube_task(self, ser: str, *, only_if_not_playing: bool = True) -> dict[str, Any]:
        """Evict persisted ADB `ACTION_VIEW` YouTube tasks without touching user logins or active playback."""
        if not ser or self.adb is None:
            return {"ok": False, "skipped": True, "error": "Fire TV Cube ADB missing"}
        if only_if_not_playing and self._cube_is_media_playing(ser):
            return {"ok": True, "skipped": True, "reason": "media_playing"}
        rc, out, err = self.adb._run(["-s", ser, "shell", "dumpsys", "activity", "recents"], timeout=4.5)
        if rc != 0:
            return {"ok": False, "error": (err or out).strip() or f"dumpsys activity recents rc={rc}"}
        return self._evict_stale_adb_youtube_tasks(ser, parse_stale_adb_youtube_tasks(out))

    def ensure_primary_hdmi_ready(self, action: str = "hdmi2") -> dict[str, Any]:
        """Ensure Hisense primary TV is ON and on the requested HDMI port without Denon monitor flips."""
        cfg = self.get_config().primary
        if not cfg.enabled:
            return {"ok": False, "target": "tv", "action": action, "error": "Main TV disabled"}
        ser = self._adb_serial(cfg.host, cfg.adb_port)
        if not ser or self.adb is None:
            return {"ok": False, "target": "tv", "action": action, "error": "Main TV IP or ADB missing"}

        is_hdmi1 = str(action or "hdmi2").strip().lower() in ("hdmi1", "pc")
        input_id = cfg.hdmi_optiplex_input if is_hdmi1 else cfg.hdmi_denon_input
        if not input_id:
            return {"ok": False, "target": "tv", "action": action, "error": "HDMI input ID not configured"}
        keycode = resolve_hdmi_keyevent(input_id, "243" if is_hdmi1 else "244")

        real_net = self._is_real_adb_net()
        with self._get_adb_pool().session(
            ser,
            disconnect_fn=self._adb_disconnect_fn,
            idle_disconnect_sec=25.0 if real_net else 0.0,
        ):
            wol_sent_early = False
            if real_net and cfg.mac and self._wol_sender is not None and not _tcp_port_reachable(cfg.host, cfg.adb_port, 0.45):
                self._wol_sender(cfg.mac)
                wol_sent_early = True
                self._wait_wol_tcp_port(cfg.host, cfg.adb_port, timeout_sec=3.6, interval_sec=0.25)

            st, detail = self._connect_adb_status(ser, reset_offline=wol_sent_early)
            if st != "device" and cfg.mac and self._wol_sender is not None:
                self._wol_sender(cfg.mac)
                self._sleep(0.8)
                st, detail = self._connect_adb_status(ser, reset_offline=True)
            if st != "device":
                return {"ok": False, "target": "tv", "action": action, "state": st, "error": f"ADB {st}: {detail}"}

            def _sh(*args: str) -> str:
                rc, out, _ = self.adb._run(["-s", ser, "shell", *args], timeout=4.5)
                return out.strip() if rc == 0 else ""

            if real_net:
                batch_cmd = (
                    "echo '---PWR---'; dumpsys power | grep -E 'mWakefulness|Display Power'; "
                    "echo '---TVIN---'; dumpsys tv_input; "
                    "echo '---ACT---'; dumpsys activity activities | grep -E 'mResumedActivity|topResumedActivity'"
                )
                batch_out = _sh(batch_cmd)
                sec = _split_adb_sections(batch_out)
                if "TVIN" in sec:
                    pwr = sec.get("PWR", "")
                    tvin = sec.get("TVIN", "")
                    act_dump = sec.get("ACT", "")
                else:
                    pwr = batch_out if ("Display Power:" in batch_out or "mWakefulness=" in batch_out) else _sh("dumpsys", "power")
                    tvin = _sh("dumpsys", "tv_input")
                    act_dump = _sh("dumpsys activity activities | grep -E 'mResumedActivity|topResumedActivity'")
            else:
                pwr = _sh("dumpsys", "power")
                tvin = _sh("dumpsys", "tv_input")
                act_dump = _sh("dumpsys activity activities | grep -E 'mResumedActivity|topResumedActivity'")

            disp_m = re.search(r"Display Power:\s*state=(\w+)", pwr)
            display_power = disp_m.group(1) if disp_m else ""

            active_m = re.search(r"^\s*inputId:\s*(\S+)", tvin, re.M)
            active_input = active_m.group(1) if active_m else ""
            raw_hdmi_ids = set(re.findall(r"com\.mediatek\.tis/\.HdmiInputService/HW\d+", tvin))

            def _hw_num(item: str) -> int:
                m_hw = re.search(r"(\d+)$", item)
                return int(m_hw.group(1)) if m_hw else 0

            hdmi_ids = sorted(raw_hdmi_ids, key=_hw_num)
            port_idx = {"243": 0, "244": 1, "245": 2, "246": 3}.get(keycode, 1)
            target_hw = hdmi_ids[port_idx] if port_idx < len(hdmi_ids) else ""

            act_known, passthrough = _parse_resumed_passthrough(act_dump)
            in_passthrough = (not act_known) or passthrough

            if display_power == "ON" and target_hw and active_input == target_hw and in_passthrough:
                with self._lock:
                    self.last_primary_input = "hdmi1" if is_hdmi1 else "hdmi2"
                return {
                    "ok": True,
                    "target": "tv",
                    "action": action,
                    "alreadyReady": True,
                    "switched": False,
                    "displayPower": display_power,
                    "activeInput": active_input,
                    "targetInput": target_hw,
                    "message": f"Main TV already ON on {target_hw}",
                }

            self._ensure_no_deep_sleep(ser)
            switched = False
            if display_power != "ON":
                if real_net:
                    self.adb._run(["-s", ser, "shell", "nohup input keyevent 224 >/dev/null 2>&1 &"], timeout=3.0)
                else:
                    self.adb._run(["-s", ser, "shell", "input", "keyevent", "224"], timeout=4.0)
                self._sleep(0.35)
                switched = True
            if real_net:
                rc, out, err = self.adb._run(
                    ["-s", ser, "shell", f"nohup input keyevent {keycode} >/dev/null 2>&1 &"],
                    timeout=3.0,
                )
            else:
                rc, out, err = self.adb._run(["-s", ser, "shell", "input", "keyevent", keycode], timeout=4.0)
            if rc == 0 and (not target_hw or active_input != target_hw or not in_passthrough):
                switched = True
            if rc == 0:
                with self._lock:
                    if switched:
                        self._primary_last_cmd_ms = int(time.time() * 1000)
                        self._primary_idle_since_ms = None
                        self._primary_idle_polls = 0
                    self.last_primary_input = "hdmi1" if is_hdmi1 else "hdmi2"
            err_msg = (err or out).strip() or (f"adb keyevent {keycode} rc={rc}" if rc != 0 else "")
            res_tv: dict[str, Any] = {
                "ok": rc == 0,
                "target": "tv",
                "action": action,
                "alreadyReady": False,
                "switched": switched,
                "keycode": keycode,
                "displayPower": display_power,
                "activeInput": active_input,
                "targetInput": target_hw,
                "message": (
                    f"Pre-staged Main TV ({'HDMI 1' if is_hdmi1 else 'HDMI 2'})"
                    if rc == 0
                    else err_msg
                ),
            }
            if rc != 0:
                res_tv["error"] = err_msg
            return res_tv

    def _launch_cube_amazon_music(self, *, url_override: str = "", query_override: str = "") -> dict[str, Any]:
        cfg = self.get_config()
        ser = self._adb_serial(cfg.cube_host, cfg.cube_adb_port)
        if not ser or self.adb is None:
            return {"ok": False, "provider": "amazon_music", "error": "Fire TV Cube IP or ADB missing"}
        with self._get_adb_pool().session(ser):
            st, detail = self.adb._connect_and_status(ser)
            if st != "device":
                return {"ok": False, "provider": "amazon_music", "state": st, "error": f"Cube ADB {st}: {detail}"}
            self._ensure_no_deep_sleep(ser)
            self.adb._run(["-s", ser, "shell", "input", "keyevent", "224"], timeout=4.0)

            url_clean = str(url_override or "").strip()
            if url_clean:
                amz_url = normalize_amazon_music_url(url_clean, autoplay=True)
                shell_cmd = f"am start -a android.intent.action.VIEW -d {shlex.quote(amz_url)} {AMAZON_MUSIC_PACKAGE}"
                rc, out, err = self.adb._run(["-s", ser, "shell", shell_cmd], timeout=6.0)
                return {
                    "ok": rc == 0,
                    "provider": "amazon_music",
                    "mode": "url",
                    "url": amz_url,
                    "message": "Launched Amazon Music on Cube" if rc == 0 else (err or out).strip(),
                }

            query = str(query_override or "").strip() or cfg.open_gym_music_query or DEFAULT_OPEN_GYM_MUSIC_QUERY
            with self._lock:
                last_id = self._last_music_station_id
            picked = pick_amazon_music_station(query, exclude_id=last_id)
            if picked is not None:
                station_name, station_id = picked
                with self._lock:
                    self._last_music_station_id = station_id
                amz_url = f"https://music.amazon.com/stations/{station_id}?do=play"
                shell_cmd = f"am start -a android.intent.action.VIEW -d {shlex.quote(amz_url)} {AMAZON_MUSIC_PACKAGE}"
                rc, out, err = self.adb._run(["-s", ser, "shell", shell_cmd], timeout=6.0)
                return {
                    "ok": rc == 0,
                    "provider": "amazon_music",
                    "mode": "station",
                    "query": query,
                    "stationId": station_id,
                    "stationName": station_name,
                    "url": amz_url,
                    "message": f"Playing Amazon Music ({station_name}) on Cube" if rc == 0 else (err or out).strip(),
                }

            search_url = f"https://music.amazon.com/search/{urllib.parse.quote(query)}"
            shell_cmd = f"am start -a android.intent.action.VIEW -d {shlex.quote(search_url)} {AMAZON_MUSIC_PACKAGE}"
            rc, out, err = self.adb._run(["-s", ser, "shell", shell_cmd], timeout=6.0)
            return {
                "ok": rc == 0,
                "provider": "amazon_music",
                "mode": "search",
                "query": query,
                "url": search_url,
                "message": f"Launched Amazon Music search ({query}) on Cube" if rc == 0 else (err or out).strip(),
            }

    def _launch_cube_youtube_music(self, query_override: str | None = None) -> dict[str, Any]:
        cfg = self.get_config()
        ser = self._adb_serial(cfg.cube_host, cfg.cube_adb_port)
        if not ser or self.adb is None:
            return {"ok": False, "provider": "youtube", "error": "Fire TV Cube IP or ADB missing"}
        with self._get_adb_pool().session(ser):
            st, detail = self.adb._connect_and_status(ser)
            if st != "device":
                return {"ok": False, "provider": "youtube", "state": st, "error": f"Cube ADB {st}: {detail}"}
            self._ensure_no_deep_sleep(ser)
            self.adb._run(["-s", ser, "shell", "input", "keyevent", "224"], timeout=4.0)
            q_over = str(query_override or "").strip()
            if not q_over and cfg.open_gym_music_url:
                yt_url = normalize_youtube_tv_url(cfg.open_gym_music_url)
                shell_cmd = f"am start -a android.intent.action.VIEW -d {shlex.quote(yt_url)} {YOUTUBE_TV_PACKAGE}"
                rc, out, err = self.adb._run(["-s", ser, "shell", shell_cmd], timeout=6.0)
                return {
                    "ok": rc == 0,
                    "provider": "youtube",
                    "mode": "url",
                    "url": yt_url,
                    "message": "Launched YouTube playlist on Cube" if rc == 0 else (err or out).strip(),
                }
            query = q_over or cfg.open_gym_music_query or DEFAULT_OPEN_GYM_MUSIC_QUERY
            yt_url = (
                resolve_youtube_music_url(query, http_get=self._http_get)
                if (self._allow_network or self._http_get is not None)
                else ""
            )
            if yt_url:
                shell_cmd = f"am start -a android.intent.action.VIEW -d {shlex.quote(yt_url)} {YOUTUBE_TV_PACKAGE}"
                rc, out, err = self.adb._run(["-s", ser, "shell", shell_cmd], timeout=6.0)
                return {
                    "ok": rc == 0,
                    "provider": "youtube",
                    "mode": "mix_url",
                    "query": query,
                    "url": yt_url,
                    "message": f"Playing YouTube mix ({query}) on Cube" if rc == 0 else (err or out).strip(),
                }
            shell_cmd = (
                f"am start -a android.media.action.MEDIA_PLAY_FROM_SEARCH -d 'youtube://search' "
                f"-e query {shlex.quote(query)} {YOUTUBE_TV_PACKAGE}"
            )
            rc, out, err = self.adb._run(["-s", ser, "shell", shell_cmd], timeout=6.0)
            return {
                "ok": rc == 0,
                "provider": "youtube",
                "mode": "search",
                "query": query,
                "message": f"Launched YouTube search ({query}) on Cube" if rc == 0 else (err or out).strip(),
            }

    def _launch_cube_music(self, query_override: str | None = None) -> dict[str, Any]:
        cfg = self.get_config()
        q_over = str(query_override or "").strip()
        if not q_over and cfg.open_gym_music_url:
            url_low = cfg.open_gym_music_url.lower()
            if "music.amazon." in url_low or "musicapp.amazon." in url_low or url_low.startswith("amznmp3:"):
                return self._launch_cube_amazon_music(url_override=cfg.open_gym_music_url)
            return self._launch_cube_youtube_music()
        if cfg.open_gym_music_provider == "youtube":
            if self.yt_music is not None and hasattr(self.yt_music, "play_gym_mix"):
                res = self.yt_music.play_gym_mix(q_over or None)
                if res.get("ok"):
                    return res
            return self._launch_cube_youtube_music(query_override=q_over or None)
        return self._launch_cube_amazon_music(query_override=q_over)

    def _cube_media_keyevent(self, keycode: str, label: str) -> dict[str, Any]:
        cfg = self.get_config()
        ser = self._adb_serial(cfg.cube_host, cfg.cube_adb_port)
        if not ser or self.adb is None:
            return {"ok": False, "skipped": True, "error": "Fire TV Cube IP or ADB missing"}
        with self._get_adb_pool().session(ser):
            st, detail = self.adb._connect_and_status(ser)
            if st != "device":
                return {"ok": False, "state": st, "error": f"Cube ADB {st}: {detail}"}
            rc, out, err = self.adb._run(["-s", ser, "shell", "input", "keyevent", keycode], timeout=4.0)
            return {
                "ok": rc == 0,
                "keycode": keycode,
                "message": label if rc == 0 else (err or out).strip(),
            }

    def _cube_is_media_playing(self, ser: str) -> bool:
        """Return True when a Fire TV Cube media session is actively playing (PlaybackState.STATE_PLAYING == 3)."""
        if not ser or self.adb is None:
            return False
        rc, out, _err = self.adb._run(["-s", ser, "shell", "dumpsys media_session"], timeout=4.0)
        if rc != 0 or not out:
            return False
        return _parse_cube_media_playing(out)

    def _resume_cube_media(self) -> dict[str, Any]:
        """Wake Fire TV Cube if asleep, send discrete KEYCODE_MEDIA_PLAY, and verify playback started."""
        cfg = self.get_config()
        ser = self._adb_serial(cfg.cube_host, cfg.cube_adb_port)
        if not ser or self.adb is None:
            return {"ok": False, "skipped": True, "error": "Fire TV Cube IP or ADB missing"}
        with self._get_adb_pool().session(ser):
            st, detail = self.adb._connect_and_status(ser)
            if st != "device":
                return {"ok": False, "state": st, "error": f"Cube ADB {st}: {detail}"}

            self._ensure_no_deep_sleep(ser)
            woke = False
            rc_p, pwr_out, _ = self.adb._run(
                ["-s", ser, "shell", "dumpsys power | grep -E 'mWakefulness|Display Power'"],
                timeout=4.0,
            )
            pwr_txt = pwr_out or ""
            if rc_p == 0 and (
                "mWakefulness=Asleep" in pwr_txt
                or "mWakefulness=Dozing" in pwr_txt
                or "Display Power: state=OFF" in pwr_txt
                or ("mWakefulness=" in pwr_txt and "mWakefulness=Awake" not in pwr_txt)
            ):
                self.adb._run(["-s", ser, "shell", "input", "keyevent", "224"], timeout=4.0)
                self._sleep(0.65)
                woke = True

            attempts = 1
            last_kc = "126"
            rc, out, err = self.adb._run(["-s", ser, "shell", "input", "keyevent", "126"], timeout=4.0)
            self._sleep(0.65)
            playing = self._cube_is_media_playing(ser) if rc == 0 else False

            if rc == 0 and not playing:
                attempts = 2
                last_kc = "85"
                rc, out, err = self.adb._run(["-s", ser, "shell", "input", "keyevent", "85"], timeout=4.0)
                self._sleep(0.65)
                playing = self._cube_is_media_playing(ser) if rc == 0 else False

            if rc == 0 and not playing:
                attempts = 3
                last_kc = "126"
                rc, out, err = self.adb._run(["-s", ser, "shell", "input", "keyevent", "126"], timeout=4.0)

            return {
                "ok": rc == 0,
                "keycode": last_kc,
                "woke": woke,
                "attempts": attempts,
                "verifiedPlaying": playing,
                "message": "Resuming music" if rc == 0 else (err or out).strip(),
            }

    def _pause_cube_media(self) -> dict[str, Any]:
        return self._cube_media_keyevent("127", "Paused Fire TV Cube media")

    def ensure_cube_awake(self) -> dict[str, Any]:
        """Wake Fire TV Cube only if it is not already awake with display power ON."""
        cfg = self.get_config()
        ser = self._adb_serial(cfg.cube_host, cfg.cube_adb_port)
        if not ser or self.adb is None:
            return {"ok": False, "target": "cube", "action": "on", "error": "Fire TV Cube IP or ADB missing"}
        real_net = self._is_real_adb_net()
        with self._get_adb_pool().session(ser):
            st, detail = self.adb._connect_and_status(ser)
            if st != "device":
                return {"ok": False, "target": "cube", "action": "on", "state": st, "error": f"Cube ADB {st}: {detail}"}

            self._ensure_no_deep_sleep(ser)
            already_playing = False
            yt_cleanup: dict[str, Any]
            pwr_out = ""
            if real_net:
                batch_cmd = (
                    "echo '---PWR---'; dumpsys power | grep -E 'mWakefulness|Display Power'; "
                    "echo '---MS---'; dumpsys media_session; "
                    "echo '---REC---'; dumpsys activity recents"
                )
                rc_b, out_b, _ = self.adb._run(["-s", ser, "shell", batch_cmd], timeout=5.0)
                sec = _split_adb_sections(out_b) if rc_b == 0 else {}
                if "MS" in sec:
                    pwr_out = sec.get("PWR", "")
                    already_playing = _parse_cube_media_playing(sec.get("MS", ""))
                    if already_playing:
                        yt_cleanup = {"ok": True, "skipped": True, "reason": "media_playing"}
                    else:
                        yt_cleanup = self._evict_stale_adb_youtube_tasks(
                            ser, parse_stale_adb_youtube_tasks(sec.get("REC", ""))
                        )
                else:
                    already_playing = self._cube_is_media_playing(ser)
                    if already_playing:
                        yt_cleanup = {"ok": True, "skipped": True, "reason": "media_playing"}
                    else:
                        yt_cleanup = self._clear_stale_adb_youtube_task(ser, only_if_not_playing=False)
                    rc_p, pwr_out, _ = self.adb._run(["-s", ser, "shell", "dumpsys", "power"], timeout=4.0)
                    if rc_p != 0:
                        pwr_out = ""
            else:
                already_playing = self._cube_is_media_playing(ser)
                if already_playing:
                    yt_cleanup = {"ok": True, "skipped": True, "reason": "media_playing"}
                else:
                    yt_cleanup = self._clear_stale_adb_youtube_task(ser, only_if_not_playing=False)
                rc_p, pwr_out, _ = self.adb._run(["-s", ser, "shell", "dumpsys", "power"], timeout=4.0)
                if rc_p != 0:
                    pwr_out = ""

            wake_m = re.search(r"mWakefulness=(\w+)", pwr_out or "")
            disp_m = re.search(r"Display Power:\s*state=(\w+)", pwr_out or "")
            wakefulness = wake_m.group(1) if wake_m else ""
            display_power = disp_m.group(1) if disp_m else ""

            if wakefulness == "Awake" and display_power == "ON":
                return {
                    "ok": True,
                    "target": "cube",
                    "action": "on",
                    "alreadyReady": True,
                    "alreadyPlaying": already_playing,
                    "switched": False,
                    "serial": ser,
                    "wakefulness": wakefulness,
                    "displayPower": display_power,
                    "youtubeCleanup": yt_cleanup,
                    "message": "Fire TV Cube already ON",
                }

            if real_net:
                rc, out, err = self.adb._run(
                    ["-s", ser, "shell", "nohup input keyevent 224 >/dev/null 2>&1 &"],
                    timeout=3.0,
                )
            else:
                rc, out, err = self.adb._run(["-s", ser, "shell", "input", "keyevent", "224"], timeout=4.0)
            return {
                "ok": rc == 0,
                "target": "cube",
                "action": "on",
                "alreadyReady": False,
                "alreadyPlaying": already_playing,
                "switched": rc == 0,
                "serial": ser,
                "wakefulness": wakefulness,
                "displayPower": display_power,
                "youtubeCleanup": yt_cleanup,
                "message": "Fire TV Cube woken (discrete KEYCODE_WAKEUP)" if rc == 0 else (err or out).strip(),
            }

    def _control_cube(self, action: str) -> dict[str, Any]:
        cfg = self.get_config()
        ser = self._adb_serial(cfg.cube_host, cfg.cube_adb_port)
        if not ser or self.adb is None:
            return {"ok": False, "target": "cube", "action": action, "error": "Fire TV Cube IP or ADB missing"}
        with self._get_adb_pool().session(ser):
            st, detail = self.adb._connect_and_status(ser)
            if st != "device":
                return {"ok": False, "target": "cube", "action": action, "state": st, "error": f"Cube ADB {st}: {detail}"}

            if action == "on":
                self._ensure_no_deep_sleep(ser)
                rc, out, err = self.adb._run(["-s", ser, "shell", "input", "keyevent", "224"], timeout=4.0)
                return {
                    "ok": rc == 0,
                    "target": "cube",
                    "action": "on",
                    "serial": ser,
                    "message": "Fire TV Cube woken (discrete KEYCODE_WAKEUP)" if rc == 0 else (err or out).strip(),
                }

            if action == "off":
                # Combine pause + YouTube force-stop + sleep (preserves login, prevents CEC auto-resume).
                if self._is_real_adb_net():
                    yt_cleanup = self._clear_stale_adb_youtube_task(ser, only_if_not_playing=False)
                    rc, out, err = self.adb._run(
                        [
                            "-s",
                            ser,
                            "shell",
                            f"input keyevent 127; am force-stop {YOUTUBE_TV_PACKAGE}; input keyevent 223",
                        ],
                        timeout=5.0,
                    )
                else:
                    self.adb._run(["-s", ser, "shell", "input", "keyevent", "127"], timeout=4.0)
                    self._sleep(0.15)
                    yt_cleanup = self._clear_stale_adb_youtube_task(ser, only_if_not_playing=False)
                    if not yt_cleanup.get("cleared"):
                        self.adb._run(["-s", ser, "shell", "am", "force-stop", YOUTUBE_TV_PACKAGE], timeout=4.0)
                    rc, out, err = self.adb._run(["-s", ser, "shell", "input", "keyevent", "223"], timeout=4.0)
                return {
                    "ok": rc == 0,
                    "target": "cube",
                    "action": "off",
                    "serial": ser,
                    "youtubeCleanup": yt_cleanup,
                    "message": "Fire TV Cube put to sleep (discrete KEYCODE_SLEEP)" if rc == 0 else (err or out).strip(),
                }

            if action == "home":
                self._ensure_no_deep_sleep(ser)
                self.adb._run(["-s", ser, "shell", "input", "keyevent", "224"], timeout=4.0)
                self._sleep(0.2)
                rc, out, err = self.adb._run(["-s", ser, "shell", "input", "keyevent", "3"], timeout=4.0)
                return {
                    "ok": rc == 0,
                    "target": "cube",
                    "action": "home",
                    "serial": ser,
                    "message": "Fire TV Cube Home (KEYCODE_HOME)" if rc == 0 else (err or out).strip(),
                }

            nav_keys = {
                "back": ("4", "KEYCODE_BACK"),
                "select": ("23", "KEYCODE_DPAD_CENTER"),
                "up": ("19", "KEYCODE_DPAD_UP"),
                "down": ("20", "KEYCODE_DPAD_DOWN"),
                "left": ("21", "KEYCODE_DPAD_LEFT"),
                "right": ("22", "KEYCODE_DPAD_RIGHT"),
                "menu": ("82", "KEYCODE_MENU"),
                "play_pause": ("85", "KEYCODE_MEDIA_PLAY_PAUSE"),
            }
            if action in nav_keys:
                kc, kc_name = nav_keys[action]
                rc, out, err = self.adb._run(["-s", ser, "shell", "input", "keyevent", kc], timeout=4.0)
                return {
                    "ok": rc == 0,
                    "target": "cube",
                    "action": action,
                    "keycode": kc,
                    "serial": ser,
                    "message": f"Fire TV Cube {action} ({kc_name})" if rc == 0 else (err or out).strip(),
                }

            if action.startswith("app:"):
                app_key = action.split(":", 1)[1].strip().lower()
                pkg_info = CUBE_APP_PACKAGES.get(app_key)
                if not pkg_info:
                    return {"ok": False, "target": "cube", "action": action, "error": f"Unknown Fire TV app: {app_key}"}
                pkg, label = pkg_info
                self._ensure_no_deep_sleep(ser)
                self.adb._run(["-s", ser, "shell", "input", "keyevent", "224"], timeout=4.0)
                self._sleep(0.15)
                if app_key == "youtube":
                    self._clear_stale_adb_youtube_task(ser, only_if_not_playing=True)
                shell_cmd = f"monkey -p {shlex.quote(pkg)} -c android.intent.category.LAUNCHER 1"
                rc, out, err = self.adb._run(["-s", ser, "shell", shell_cmd], timeout=6.0)
                if rc == 0:
                    now_ms = int(time.time() * 1000)
                    with self._lock:
                        self._primary_last_cmd_ms = now_ms
                        self._primary_idle_since_ms = None
                        self._primary_idle_polls = 0
                        self._spin_last_cmd_ms = now_ms
                        self._spin_idle_since_ms = None
                return {
                    "ok": rc == 0,
                    "target": "cube",
                    "action": action,
                    "package": pkg,
                    "serial": ser,
                    "speech": f"Opening {label}" if rc == 0 else f"Failed opening {label}",
                    "message": f"Launched {label} on Cube" if rc == 0 else (err or out).strip(),
                }

        return {"ok": False, "target": "cube", "action": action, "error": f"Unsupported Cube action: {action}"}

    def _has_usable_adb(self) -> bool:
        if self.adb is None:
            return False
        if self._allow_network:
            return True
        runner = getattr(self.adb, "_runner", None)
        default_runner = getattr(self.adb, "_default_runner", None)
        return runner is not None and runner != default_runner

    def _infer_primary_input(self, p_act: dict[str, Any]) -> str:
        cfg = self.get_config().primary
        if p_act.get("activity_known") is False:
            return ""
        if not p_act.get("passthrough_active"):
            return "home"
        active_input = str(p_act.get("active_input") or "")
        hdmi_inputs = list(p_act.get("hdmi_inputs") or [])
        opti_kc = resolve_hdmi_keyevent(cfg.hdmi_optiplex_input, "243")
        denon_kc = resolve_hdmi_keyevent(cfg.hdmi_denon_input, "244")
        port_idx_map = {"243": 0, "244": 1, "245": 2, "246": 3}
        opti_idx = port_idx_map.get(opti_kc, 0)
        denon_idx = port_idx_map.get(denon_kc, 1)
        opti_hw = hdmi_inputs[opti_idx] if opti_idx < len(hdmi_inputs) else ""
        denon_hw = hdmi_inputs[denon_idx] if denon_idx < len(hdmi_inputs) else ""
        if opti_hw and active_input == opti_hw:
            return "hdmi1"
        if denon_hw and active_input == denon_hw:
            return "hdmi2"
        return ""

    def switch_primary_to_cube_if_not_pc(self, *, wake_if_asleep: bool = False) -> dict[str, Any]:
        """Switch Hisense Main TV from native Home/apps to HDMI 2 (Fire TV Cube), preserving OptiPlex HDMI 1."""
        cfg = self.get_config().primary
        if not cfg.enabled or not cfg.host or not self._has_usable_adb():
            return {"ok": True, "skipped": True, "reason": "unconfigured"}
        p_act = self._probe_primary_activity()
        if not p_act.get("ok"):
            if wake_if_asleep:
                return self._control_primary("hdmi2")
            return {"ok": True, "skipped": True, "reason": "tv_unreachable", "state": p_act.get("state", "")}
        if not p_act.get("awake"):
            if wake_if_asleep:
                return self._control_primary("hdmi2")
            return {"ok": True, "skipped": True, "reason": "tv_asleep"}
        cur = self._infer_primary_input(p_act)
        if cur == "hdmi1":
            return {"ok": True, "skipped": True, "reason": "on_optiplex_hdmi1", "input": "hdmi1"}
        if cur == "hdmi2":
            return {"ok": True, "skipped": True, "reason": "already_hdmi2", "input": "hdmi2"}
        if cur != "home":
            # Fail-safe: never switch away from an active/unconfirmed HDMI passthrough (may be OptiPlex HDMI 1)
            return {"ok": True, "skipped": True, "reason": "unknown_primary_input", "input": ""}
        return self._control_primary("hdmi2")

    def _control_music(self, action: str) -> dict[str, Any]:
        raw_act = str(action or "").strip()
        low = raw_act.lower()
        if low.startswith("queue_next:"):
            q = raw_act.split(":", 1)[1].strip()
            if self.yt_music is None or not hasattr(self.yt_music, "queue_search_next"):
                return {"ok": False, "target": "music", "action": raw_act, "error": "Music controller unavailable"}
            res = self.yt_music.queue_search_next(q)
            if res.get("ok"):
                title = str(res.get("title") or q).strip()
                speech = f"Queued {title} next"
                return {**res, "target": "music", "action": raw_act, "speech": speech, "message": speech}
            return {**res, "target": "music", "action": raw_act}

        if low == "now_playing":
            cur: dict[str, Any] | None = None
            if self.yt_music is not None:
                if hasattr(self.yt_music, "get_current_track"):
                    cur = self.yt_music.get_current_track()
                elif hasattr(self.yt_music, "get_state"):
                    st = self.yt_music.get_state()
                    s = st.get("song") if isinstance(st, dict) else None
                    cur = dict(s) if isinstance(s, dict) and s.get("title") else None
            if cur and str(cur.get("title") or "").strip():
                title = str(cur.get("title") or "").strip()
                artist = str(cur.get("artist") or "").strip()
                if artist and artist.lower() != "fire tv youtube":
                    speech = f"{title} by {artist}"
                else:
                    speech = title
                return {
                    "ok": True,
                    "target": "music",
                    "action": "now_playing",
                    "playing": True,
                    "song": cur,
                    "speech": speech,
                    "message": speech,
                }
            msg = "Nothing is playing right now"
            return {
                "ok": True,
                "target": "music",
                "action": "now_playing",
                "playing": False,
                "song": None,
                "speech": msg,
                "message": msg,
            }

        if low == "dislike":
            if self.yt_music is None or not hasattr(self.yt_music, "dislike_track"):
                return {"ok": False, "target": "music", "action": "dislike", "error": "Music controller unavailable"}
            res = self.yt_music.dislike_track(skip=True)
            if res.get("ok"):
                trk = res.get("track") if isinstance(res.get("track"), dict) else {}
                title = str(trk.get("title") or "track").strip()
                speech = f"Skipped and banned {title}"
                return {**res, "target": "music", "action": "dislike", "speech": speech, "message": speech}
            return {**res, "target": "music", "action": "dislike"}

        if low == "like":
            if self.yt_music is None or not hasattr(self.yt_music, "like_track"):
                return {"ok": False, "target": "music", "action": "like", "error": "Music controller unavailable"}
            res = self.yt_music.like_track()
            if res.get("ok"):
                trk = res.get("track") if isinstance(res.get("track"), dict) else {}
                title = str(trk.get("title") or "track").strip()
                speech = f"Saved {title} to Gym Bangers" if res.get("liked", True) else f"Removed like on {title}"
                return {**res, "target": "music", "action": "like", "speech": speech, "message": speech}
            return {**res, "target": "music", "action": "like"}

        if low == "similar":
            if self.yt_music is None or not hasattr(self.yt_music, "play_similar_to_current"):
                return {"ok": False, "target": "music", "action": "similar", "error": "Music controller unavailable"}
            res = self.yt_music.play_similar_to_current(10)
            if res.get("ok"):
                seed_title = str(res.get("seedTitle") or "this").strip()
                speech = f"Playing more like {seed_title}"
                now_ms = int(time.time() * 1000)
                with self._lock:
                    self._primary_last_cmd_ms = now_ms
                    self._primary_idle_since_ms = None
                    self._primary_idle_polls = 0
                    self._spin_last_cmd_ms = now_ms
                    self._spin_idle_since_ms = None
                return {**res, "target": "music", "action": "similar", "speech": speech, "message": speech}
            return {**res, "target": "music", "action": "similar"}

        if low == "play" or low.startswith("play:"):
            q_over = raw_act.split(":", 1)[1].strip() if ":" in raw_act else ""
            if self.denon is not None:
                def _prep_denon_music() -> None:
                    try:
                        self._control_avr("on")
                        self._apply_music_5ch(blast_guard=True)
                        self._sync_denon_monitor_for_spin_async()
                    except Exception:
                        pass

                if self._allow_network:
                    t_avr = threading.Thread(target=_prep_denon_music, name="armory-play-denon", daemon=True)
                    t_avr.start()
                    res = self._launch_cube_music(query_override=q_over or None)
                    t_avr.join(timeout=3.0)
                else:
                    _prep_denon_music()
                    res = self._launch_cube_music(query_override=q_over or None)
            else:
                res = self._launch_cube_music(query_override=q_over or None)
            if res.get("ok"):
                now_ms = int(time.time() * 1000)
                with self._lock:
                    self._primary_last_cmd_ms = now_ms
                    self._primary_idle_since_ms = None
                    self._primary_idle_polls = 0
                    self._spin_last_cmd_ms = now_ms
                    self._spin_idle_since_ms = None
            return {**res, "target": "music", "action": raw_act}

        lounge_messages = {
            "pause": "Music paused",
            "resume": "Resuming music",
            "next": "Next track",
            "prev": "Previous track",
            "restart": "Restarting track",
        }
        if low in lounge_messages and self.yt_music is not None and hasattr(self.yt_music, "control_cube_transport"):
            l_res = self.yt_music.control_cube_transport(low)
            if isinstance(l_res, dict) and l_res.get("ok"):
                if low in ("resume", "next", "prev", "restart"):
                    now_ms = int(time.time() * 1000)
                    with self._lock:
                        self._primary_last_cmd_ms = now_ms
                        self._primary_idle_since_ms = None
                        self._primary_idle_polls = 0
                        self._spin_last_cmd_ms = now_ms
                        self._spin_idle_since_ms = None
                return {
                    **l_res,
                    "target": "music",
                    "action": low,
                    "via": str(l_res.get("via") or "youtube_lounge"),
                    "message": lounge_messages[low],
                }

        if low == "resume":
            res = self._resume_cube_media()
            if res.get("ok"):
                now_ms = int(time.time() * 1000)
                with self._lock:
                    self._primary_last_cmd_ms = now_ms
                    self._primary_idle_since_ms = None
                    self._primary_idle_polls = 0
                    self._spin_last_cmd_ms = now_ms
                    self._spin_idle_since_ms = None
            return {**res, "target": "music", "action": low, "via": "adb"}
        key_map = {
            "pause": ("127", "Music paused"),
            "next": ("87", "Next track"),
            "prev": ("88", "Previous track"),
            "restart": ("88", "Restarting track"),
            "rewind": ("89", "Rewinding"),
            "ffwd": ("90", "Fast forwarding"),
        }
        if low in key_map:
            kc, msg = key_map[low]
            res = self._cube_media_keyevent(kc, msg)
            if res.get("ok") and low in ("resume", "next", "prev", "restart", "rewind", "ffwd"):
                now_ms = int(time.time() * 1000)
                with self._lock:
                    self._primary_last_cmd_ms = now_ms
                    self._primary_idle_since_ms = None
                    self._primary_idle_polls = 0
                    self._spin_last_cmd_ms = now_ms
                    self._spin_idle_since_ms = None
            return {**res, "target": "music", "action": low, "via": "adb"}
        return {"ok": False, "target": "music", "action": raw_act, "error": f"Unsupported music action: {raw_act}"}

    def _roku_post(self, host: str, port: int, path: str, timeout: float = 2.0) -> tuple[int, bytes]:
        clean = str(host or "").strip()
        if self._allow_network and self._http_post is None and not tcp_port_open(clean, int(port), timeout=0.30):
            raise OSError(f"Roku TCP :{int(port)} unreachable")
        return self._do_post(f"http://{clean}:{int(port)}{path}", b"", {}, timeout)

    def get_roku_info(self, host: str, port: int = 8060) -> dict[str, Any]:
        clean = str(host or "").strip()
        if not clean:
            return {"ok": False, "unconfigured": True, "error": "SmartSpin TV IP not set"}
        if self._allow_network and self._http_get is None and not tcp_port_open(clean, int(port), timeout=0.30):
            res = {"ok": False, "host": clean, "error": f"Roku TCP :{int(port)} unreachable"}
            self.last_spin_info = res
            return res
        try:
            code, raw = self._do_get(f"http://{clean}:{int(port)}/query/device-info", 1.2)
            if code >= 400:
                res = {"ok": False, "host": clean, "error": f"HTTP {code}"}
            else:
                res = {**parse_roku_device_info(raw.decode("utf-8", errors="ignore")), "host": clean, "port": int(port)}
        except Exception as exc:
            res = {"ok": False, "host": clean, "error": str(exc)}
        self.last_spin_info = res
        return res

    def get_roku_active_app(self, host: str, port: int = 8060) -> dict[str, Any]:
        """Query Roku ECP `/query/active-app` to inspect the active HDMI/app ID."""
        clean = str(host or "").strip()
        if not clean:
            return {"ok": False, "unconfigured": True, "error": "SmartSpin TV IP not set"}
        if self._allow_network and self._http_get is None and not tcp_port_open(clean, int(port), timeout=0.30):
            return {"ok": False, "host": clean, "error": f"Roku TCP :{int(port)} unreachable"}
        try:
            code, raw = self._do_get(f"http://{clean}:{int(port)}/query/active-app", 1.2)
            if code >= 400:
                return {"ok": False, "host": clean, "error": f"HTTP {code}"}
            return {**parse_roku_active_app(raw.decode("utf-8", errors="ignore")), "host": clean, "port": int(port)}
        except Exception as exc:
            return {"ok": False, "host": clean, "error": str(exc)}

    def get_roku_media_player(self, host: str, port: int = 8060) -> dict[str, Any]:
        """Query Roku ECP `/query/media-player` to check active playback state."""
        clean = str(host or "").strip()
        if not clean:
            return {"ok": False, "unconfigured": True, "error": "SmartSpin TV IP not set"}
        if self._allow_network and self._http_get is None and not tcp_port_open(clean, int(port), timeout=0.30):
            return {"ok": False, "host": clean, "error": f"Roku TCP :{int(port)} unreachable"}
        try:
            code, raw = self._do_get(f"http://{clean}:{int(port)}/query/media-player", 1.2)
            if code >= 400:
                return {"ok": False, "host": clean, "error": f"HTTP {code}"}
            return {**parse_roku_media_player(raw.decode("utf-8", errors="ignore")), "host": clean, "port": int(port)}
        except Exception as exc:
            return {"ok": False, "host": clean, "error": str(exc)}

    def discover_roku_tvs(self, subnet_prefix: str = "192.168.1") -> list[dict[str, Any]]:
        """Fast LAN scan of `:8060/query/device-info` to discover Roku TVs (e.g. SmartSpin TV)."""
        if not self._allow_network and self._http_get is None:
            return []

        def _probe(ip: str) -> dict[str, Any] | None:
            if self._http_get is None:
                if not tcp_port_open(ip, 8060, timeout=0.25):
                    return None
            info = self.get_roku_info(ip, 8060)
            return info if info.get("ok") else None

        ips = [f"{subnet_prefix}.{n}" for n in range(1, 255)]
        found: list[dict[str, Any]] = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=64) as ex:
            for item in ex.map(_probe, ips):
                if item:
                    found.append(item)
        return found

    def _control_spin(self, action: str, *, sync_denon: bool = True) -> dict[str, Any]:
        cfg = self.get_config().spin
        if not cfg.enabled:
            return {"ok": False, "target": "spin", "action": action, "error": "SmartSpin TV disabled"}
        host = str(cfg.host or "").strip()
        if not host:
            return {
                "ok": False,
                "target": "spin",
                "action": action,
                "error": "SmartSpin TV IP not configured yet. Click Find Roku on :8766/.",
            }
        ecp_port = int(cfg.ecp_port)
        if action == "on":
            m_hdmi = re.search(r"hdmi\s*([1-4])", cfg.hdmi_input or "", re.I)
            expected_id = f"tvinput.hdmi{m_hdmi.group(1)}" if m_hdmi else "tvinput.hdmi1"
            info = self.get_roku_info(host, ecp_port)
            power_mode = str(info.get("powerMode") or "") if info.get("ok") else ""
            active_id = ""
            if info.get("ok") and power_mode == "PowerOn":
                app = self.get_roku_active_app(host, ecp_port)
                active_id = str(app.get("appId") or "") if app.get("ok") else ""
            already_on_hdmi = bool(
                info.get("ok")
                and power_mode == "PowerOn"
                and (not cfg.hdmi_input or active_id == expected_id)
            )
            if not already_on_hdmi and not info.get("ok") and cfg.mac and self._wol_sender is not None:
                self._wol_sender(cfg.mac)
                if self._allow_network and self._http_post is None:
                    wait_for_tcp_port(host, ecp_port, timeout_sec=1.5, interval_sec=0.25, probe_timeout=0.30)
            try:
                if not already_on_hdmi:
                    sent_power_on = False
                    if power_mode != "PowerOn":
                        code, _ = self._roku_post(host, ecp_port, "/keypress/PowerOn", 2.0)
                        if code >= 400:
                            return {"ok": False, "target": "spin", "action": "on", "error": f"HTTP {code}"}
                        sent_power_on = True
                    if cfg.hdmi_input and active_id != expected_id:
                        if sent_power_on:
                            self._sleep(0.5)
                        self._roku_post(host, ecp_port, f"/keypress/{urllib.parse.quote(cfg.hdmi_input, safe='')}", 2.0)
                with self._lock:
                    self._spin_last_cmd_ms = int(time.time() * 1000)
                    self._spin_idle_since_ms = None
                    self._spin_last_sig = None
                    self._spin_last_power_on = True
                    self.last_spin_info = {**(self.last_spin_info or {}), "ok": True, "powerMode": "PowerOn"}
                    if sync_denon:
                        self._spin_last_sync_mono = time.monotonic()
                denon_res = (
                    self._sync_denon_monitor_for_spin_async(spin_expected_on=True)
                    if sync_denon
                    else {"ok": True, "skipped": True, "reason": "Skipped Denon monitor sync"}
                )
                return {
                    "ok": True,
                    "target": "spin",
                    "action": "on",
                    "alreadyReady": already_on_hdmi,
                    "denonMonitor": denon_res,
                    "message": (
                        f"SmartSpin TV already ON ({cfg.hdmi_input or 'PowerOn'})"
                        if already_on_hdmi
                        else f"SmartSpin TV ON ({cfg.hdmi_input or 'PowerOn'})"
                    ),
                }
            except Exception as exc:
                return {"ok": False, "target": "spin", "action": "on", "error": str(exc)}

        if action == "off":
            try:
                code, _ = self._roku_post(host, ecp_port, "/keypress/PowerOff", 2.0)
                if code >= 400:
                    return {"ok": False, "target": "spin", "action": "off", "error": f"HTTP {code}"}
                with self._lock:
                    self._spin_idle_since_ms = None
                    self._spin_last_sig = None
                    self._spin_last_power_on = False
                    self.last_spin_info = {**(self.last_spin_info or {}), "ok": True, "powerMode": "PowerOff"}
                    self._spin_last_sync_mono = time.monotonic()
                denon_res = (
                    self._sync_denon_monitor_for_spin_async(spin_expected_on=False)
                    if sync_denon
                    else {"ok": True, "skipped": True, "reason": "Skipped during gym shutdown"}
                )
                return {
                    "ok": True,
                    "target": "spin",
                    "action": "off",
                    "denonMonitor": denon_res,
                    "message": "SmartSpin TV OFF",
                }
            except Exception as exc:
                return {"ok": False, "target": "spin", "action": "off", "error": str(exc)}

        return {"ok": False, "target": "spin", "action": action, "error": f"Unsupported action: {action}"}

    def ensure_spin_hdmi_ready(self) -> dict[str, Any]:
        """Ensure TCL SmartSpin Roku TV is powered ON and on its Denon HDMI input without flipping Denon."""
        cfg = self.get_config().spin
        if not cfg.enabled:
            return {"ok": False, "target": "spin", "error": "SmartSpin TV disabled"}
        host = str(cfg.host or "").strip()
        if not host:
            return {"ok": True, "target": "spin", "skipped": True, "alreadyReady": True, "switched": False}

        ecp_port = int(cfg.ecp_port)
        m_hdmi = re.search(r"hdmi\s*([1-4])", cfg.hdmi_input or "", re.I)
        expected_id = f"tvinput.hdmi{m_hdmi.group(1)}" if m_hdmi else "tvinput.hdmi1"

        info = self.get_roku_info(host, ecp_port)
        power_mode = str(info.get("powerMode") or "") if info.get("ok") else ""
        app = self.get_roku_active_app(host, ecp_port) if info.get("ok") else {}
        active_id = str(app.get("appId") or "") if app.get("ok") else ""
        if info.get("ok") and power_mode == "PowerOn" and app.get("ok") and active_id == expected_id:
            return {
                "ok": True,
                "target": "spin",
                "alreadyReady": True,
                "switched": False,
                "powerMode": power_mode,
                "activeAppId": active_id,
                "message": f"SmartSpin TV already ON on {active_id}",
            }

        if cfg.mac and self._wol_sender is not None and not info.get("ok"):
            self._wol_sender(cfg.mac)
            if self._allow_network and self._http_post is None:
                wait_for_tcp_port(host, ecp_port, timeout_sec=1.5, interval_sec=0.25, probe_timeout=0.30)
            else:
                self._sleep(0.5)
        try:
            switched = False
            if power_mode != "PowerOn":
                code, _ = self._roku_post(host, ecp_port, "/keypress/PowerOn", 2.0)
                if code >= 400:
                    return {"ok": False, "target": "spin", "error": f"HTTP {code}"}
                switched = True
            if cfg.hdmi_input and active_id != expected_id:
                self._sleep(0.5 if switched else 0.1)
                self._roku_post(host, ecp_port, f"/keypress/{urllib.parse.quote(cfg.hdmi_input, safe='')}", 2.0)
                switched = True
            if switched:
                with self._lock:
                    self._spin_last_cmd_ms = int(time.time() * 1000)
                    self._spin_idle_since_ms = None
                    self._spin_last_sig = None
            return {
                "ok": True,
                "target": "spin",
                "alreadyReady": False,
                "switched": switched,
                "expectedAppId": expected_id,
                "previousAppId": active_id,
                "message": f"Pre-staged SmartSpin TV ({cfg.hdmi_input or 'PowerOn'})",
            }
        except Exception as exc:
            return {"ok": False, "target": "spin", "error": str(exc)}

    def _apply_music_5ch(self, *, blast_guard: bool = True) -> dict[str, Any]:
        """Apply canonical Music 5ch preset, falling back to raw MSMCH STEREO only if Telnet unavailable."""
        if self.denon is None:
            return {"ok": False, "error": "Denon client unavailable"}
        apply_fn = getattr(self.denon, "apply_audio_preset", None)
        if callable(apply_fn):
            r1 = apply_fn("music_5ch", blast_guard=blast_guard)
            if r1.get("ok"):
                return r1
        return self.denon.send_command("MSMCH STEREO")

    def _control_avr(self, action: str) -> dict[str, Any]:
        if self.denon is None:
            return {"ok": False, "target": "avr", "action": action, "error": "Denon client unavailable"}
        if action == "on":
            r1 = self.denon.send_command("PWON")
            if r1.get("ok"):
                self._sleep(0.25)
                self.denon.send_command("SIMPLAY")
            msg = (
                "Denon AVR powered on (Media Player)"
                if r1.get("ok")
                else f"Denon AVR on failed: {r1.get('error', 'unreachable')}"
            )
            return {**r1, "target": "avr", "action": "on", "message": msg}
        if action == "off":
            r1 = self.denon.send_command("PWSTANDBY")
            msg = (
                "Denon AVR standby"
                if r1.get("ok")
                else f"Denon AVR off failed: {r1.get('error', 'unreachable')}"
            )
            return {**r1, "target": "avr", "action": "off", "message": msg}
        if action == "input_cube":
            st: dict[str, Any] = {}
            if hasattr(self.denon, "get_live_remote_state"):
                try:
                    st = self.denon.get_live_remote_state(force=False) or {}
                except Exception:
                    st = {}
            if not (isinstance(st, dict) and st.get("ok")) and hasattr(self.denon, "get_status"):
                st = self.denon.get_status() or {}
            if not (isinstance(st, dict) and st.get("ok") and str(st.get("power") or "").upper() == "ON"):
                r_on = (
                    self.denon.send_remote_commands(["PWON"])
                    if hasattr(self.denon, "send_remote_commands")
                    else self.denon.send_command("PWON")
                )
                if not r_on.get("ok"):
                    r_on = self.denon.send_command("PWON")
                if not r_on.get("ok"):
                    return {**r_on, "target": "avr", "action": "input_cube", "message": f"Denon Cube switch failed: {r_on.get('error', 'unreachable')}"}
                self._sleep(0.35)
            r1 = self._apply_music_5ch(blast_guard=True)
            if r1.get("ok") and not r1.get("switchedInput"):
                cur_in = str(((r1.get("state") or {}) if isinstance(r1.get("state"), dict) else {}).get("input") or "").upper()
                if cur_in not in ("MPLAY", "MEDIA PLAYER"):
                    # Only hits if _apply_music_5ch fell back to HTTP send_command (no state dict)
                    self.denon.send_command("SIMPLAY")
                    self._sleep(0.4)
                    self.denon.send_command("MSMCH STEREO")
            return {
                **r1,
                "target": "avr",
                "action": "input_cube",
                "message": "Denon switched to Fire TV Cube (Music 5ch)" if r1.get("ok") else f"Denon Cube switch failed: {r1.get('error', 'unreachable')}",
            }
        if action in ("mch_stereo", "music_mode"):
            r1 = self._apply_music_5ch(blast_guard=True)
            return {
                **r1,
                "target": "avr",
                "action": action,
                "message": r1.get("message") or ("Denon Music 5ch" if r1.get("ok") else f"Denon {action} failed: {r1.get('error', 'unreachable')}"),
            }
        if action == "treadmill_mode":
            r1 = self.denon.apply_audio_preset("treadmill")
            return {
                **r1,
                "target": "avr",
                "action": "treadmill_mode",
                "message": r1.get("message") or ("Denon Treadmill mode" if r1.get("ok") else f"Denon treadmill_mode failed: {r1.get('error', 'unreachable')}"),
            }
        if action == "movie_mode":
            r1 = self.denon.apply_audio_preset("tv_movie")
            return {
                **r1,
                "target": "avr",
                "action": "movie_mode",
                "message": r1.get("message") or ("Denon TV / Movie mode" if r1.get("ok") else f"Denon movie_mode failed: {r1.get('error', 'unreachable')}"),
            }
        if action.startswith("vol_set:"):
            try:
                val = float(action.split(":", 1)[1])
            except ValueError:
                return {"ok": False, "target": "avr", "action": action, "error": f"Invalid volume: {action}"}
            return {**self.denon.set_volume_abs(val), "target": "avr", "action": action}
        if action == "vol_up" or action.startswith("vol_up:"):
            delta = 3.0
            if ":" in action:
                try:
                    delta = float(action.split(":", 1)[1])
                except ValueError:
                    delta = 3.0
            return {**self.denon.adjust_volume_abs(abs(delta)), "target": "avr", "action": action}
        if action == "vol_down" or action.startswith("vol_down:"):
            delta = 3.0
            if ":" in action:
                try:
                    delta = float(action.split(":", 1)[1])
                except ValueError:
                    delta = 3.0
            return {**self.denon.adjust_volume_abs(-abs(delta)), "target": "avr", "action": action}
        if action == "mute":
            return {**self.denon.set_mute(True), "target": "avr", "action": "mute"}
        if action == "unmute":
            return {**self.denon.set_mute(False), "target": "avr", "action": "unmute"}
        if action == "night_mode_on":
            r1 = self.denon.set_night_mode(True)
            msg = r1.get("message") or ("Denon Night Mode ON" if r1.get("ok") else f"Denon Night Mode failed: {r1.get('error', 'unreachable')}")
            return {**r1, "target": "avr", "action": "night_mode_on", "message": msg}
        if action == "night_mode_off":
            r1 = self.denon.set_night_mode(False)
            msg = r1.get("message") or ("Denon Normal Mode" if r1.get("ok") else f"Denon Normal Mode failed: {r1.get('error', 'unreachable')}")
            return {**r1, "target": "avr", "action": "night_mode_off", "message": msg}
        if action == "monitor1":
            return {**self.set_denon_monitor_out("1"), "target": "avr", "action": "monitor1"}
        if action == "monitor2":
            return {**self.set_denon_monitor_out("2"), "target": "avr", "action": "monitor2"}
        if action == "monitor_auto":
            return {**self.set_denon_monitor_out("AUTO"), "target": "avr", "action": "monitor_auto"}
        if action == "ip_control_on":
            return {**self.ensure_denon_ip_control_always_on(force=True), "target": "avr", "action": "ip_control_on"}
        return {"ok": False, "target": "avr", "action": action, "error": f"Unsupported AVR action: {action}"}

    def execute_many(self, targets: Sequence[str], action: str, *, skip_unconfigured_spin: bool = False) -> dict[str, Any]:
        """Run a discrete action across multiple targets in order and aggregate results."""
        act = str(action or "").strip().lower()
        ordered: list[str] = []
        for raw_t in targets:
            t = str(raw_t or "").strip().lower()
            if t == "primary":
                t = "tv"
            elif t in ("firetv", "fire_tv", "fire_tv_cube"):
                t = "cube"
            if t and t not in ordered:
                ordered.append(t)
        if not ordered:
            return {"ok": False, "action": act, "error": "No targets specified"}

        results: dict[str, Any] = {}
        ok_any = False
        run_targets: list[str] = []
        for t in ordered:
            if t == "spin" and skip_unconfigured_spin and not self.get_config().spin.host:
                results["spin"] = {"ok": True, "skipped": True, "reason": "SmartSpin TV IP not set"}
                continue
            run_targets.append(t)
        if len(run_targets) == 1:
            t0 = run_targets[0]
            r = self.execute(t0, act)
            results[t0] = r
            if r.get("ok"):
                ok_any = True
        elif len(run_targets) > 1:
            with concurrent.futures.ThreadPoolExecutor(max_workers=len(run_targets)) as pool:
                futs = {t: pool.submit(self.execute, t, act) for t in run_targets}
                for t in run_targets:
                    try:
                        r = futs[t].result(timeout=15.0)
                    except Exception as exc:
                        r = {"ok": False, "target": t, "action": act, "error": str(exc) or type(exc).__name__}
                    results[t] = r
                    if r.get("ok"):
                        ok_any = True

        label = _format_multi_speech(ordered, act) if act in ("on", "off") else f"{', '.join(ordered)} {act}"
        return {"ok": ok_any, "target": "multi", "targets": ordered, "action": act, "results": results, "message": label}

    def execute(self, target: str, action: str) -> dict[str, Any]:
        """Run a discrete action against `tv`/`primary`, `spin`, `wallboard`, `avr`, `all_tvs`, `open_gym`, `close_gym`, or `gym`."""
        tgt = str(target or "").strip().lower()
        act = str(action or "").strip().lower()

        if tgt in ("primary", "tv"):
            return self._control_primary(act)
        if tgt in ("cube", "firetv", "fire_tv", "fire_tv_cube"):
            return self._control_cube(act)
        if tgt == "spin":
            return self._control_spin(act)
        if tgt == "avr":
            return self._control_avr(act)
        if tgt == "music":
            return self._control_music(str(action or "").strip())
        if tgt == "wallboard":
            if act == "on":
                if self._wake_wallboard_fn is None:
                    return {"ok": False, "target": "wallboard", "action": "on", "error": "Wallboard wake unavailable"}
                res = self._wake_wallboard_fn(True)
                ok = bool(res.get("ok", True))
                out = {"ok": ok, "target": "wallboard", "action": "on", "adb": res, "message": res.get("message", "Wallboard wake sent")}
                if not ok:
                    out["error"] = res.get("message") or res.get("error") or "Wallboard wake failed"
                return out
            if act == "off":
                if self._sleep_wallboard_fn is None:
                    return {"ok": False, "target": "wallboard", "action": "off", "error": "Wallboard sleep unavailable"}
                res = self._sleep_wallboard_fn()
                ok = bool(res.get("ok", True))
                out = {"ok": ok, "target": "wallboard", "action": "off", "adb": res, "message": res.get("message", "Wallboard sleep sent")}
                if not ok:
                    out["error"] = res.get("message") or res.get("error") or "Wallboard sleep failed"
                return out
            return {"ok": False, "target": "wallboard", "action": act, "error": f"Unsupported wallboard action: {act}"}
        if tgt == "all_tvs":
            return self.execute_many(["tv", "wallboard", "spin"], act, skip_unconfigured_spin=True)
        if tgt == "open_gym":
            t_macro0 = time.monotonic()
            with self._lock:
                self._close_gym_until_mono = 0.0
            cfg = self.get_config()
            results: dict[str, Any] = {}
            task_ms: dict[str, int] = {}

            def _open_avr_chain() -> dict[str, Any]:
                out: dict[str, Any] = {}
                if self.denon is None:
                    out["avr"] = self._control_avr("on")
                    return out
                st = self.denon.get_status()
                spin_exp: bool | None = True if (cfg.spin.enabled and cfg.spin.host) else None
                if st.get("ok") and str(st.get("power") or "").upper() == "ON":
                    out["avr"] = {
                        "ok": True,
                        "target": "avr",
                        "action": "on",
                        "alreadyReady": True,
                        "switched": False,
                        "power": "ON",
                        "input": str(st.get("input") or ""),
                        "message": "Denon AVR already ON",
                    }
                    out["avr_monitor"] = self._sync_denon_monitor_for_spin_async(
                        spin_expected_on=spin_exp,
                        allow_blind_fallback=False,
                    )
                    return out

                avr_res = self._control_avr("on")
                out["avr"] = avr_res
                if avr_res.get("ok"):
                    out["avr_mode"] = self._apply_music_5ch(blast_guard=bool(cfg.open_gym_play_music and self.yt_music is not None))
                    out["avr_monitor"] = self.sync_denon_monitor_for_spin(
                        spin_expected_on=spin_exp,
                        allow_blind_fallback=False,
                    )
                return out

            def _open_cube_chain() -> dict[str, Any]:
                cube_res = self.ensure_cube_awake()
                out: dict[str, Any] = {"cube": cube_res}
                if not cube_res.get("ok"):
                    return out
                if cfg.open_gym_play_music and self.yt_music is not None and cfg.open_gym_music_provider == "youtube":
                    open_mix = "surprise"
                    settings_obj: dict[str, Any] = {}
                    if hasattr(self.yt_music, "get_settings"):
                        try:
                            raw_s = self.yt_music.get_settings()
                            if isinstance(raw_s, dict):
                                settings_obj = raw_s
                                open_mix = str(raw_s.get("openGymMix") or "surprise").strip()
                        except Exception:
                            open_mix = "surprise"
                    open_mix_low = open_mix.lower()
                    if open_mix_low == "off":
                        out["music"] = {
                            "ok": True,
                            "skipped": True,
                            "reason": "open_gym_mix_off",
                            "provider": "youtube_cube",
                            "message": "Open Gym music off",
                        }
                        return out
                    if "alreadyPlaying" in cube_res:
                        already_playing = bool(cube_res.get("alreadyPlaying"))
                    else:
                        ser = self._adb_serial(cfg.cube_host, cfg.cube_adb_port)
                        already_playing = bool(ser and self._cube_is_media_playing(ser))
                    if already_playing:
                        out["music"] = {"ok": True, "alreadyPlaying": True, "provider": "youtube_cube", "message": "Cube media already playing"}
                    elif open_mix_low.startswith("playlist:"):
                        pid = open_mix.split(":", 1)[1].strip()
                        def _start_open_music() -> dict[str, Any]:
                            if pid and hasattr(self.yt_music, "play_playlist"):
                                return self.yt_music.play_playlist(pid, shuffle=True)
                            if hasattr(self.yt_music, "play_gym_mix"):
                                return self.yt_music.play_gym_mix()
                            return {"ok": True, "skipped": True}
                        if self._allow_network:
                            threading.Thread(target=_start_open_music, name="armory-open-music", daemon=True).start()
                            out["music"] = {"ok": True, "queued": True, "provider": "youtube_cube", "message": "Music starting"}
                        else:
                            out["music"] = _start_open_music()
                    elif open_mix_low == "surprise":
                        q_mixes = settings_obj.get("quickMixes") if isinstance(settings_obj.get("quickMixes"), list) else []
                        s_preset = next((m for m in q_mixes if isinstance(m, dict) and str(m.get("id") or "").lower() == "surprise"), None)
                        has_custom_surprise = bool(
                            s_preset and (str(s_preset.get("playlistId") or "").strip() or str(s_preset.get("query") or "").strip())
                        )
                        def _start_surprise() -> dict[str, Any]:
                            if has_custom_surprise and hasattr(self.yt_music, "play_quick_mix"):
                                return self.yt_music.play_quick_mix("surprise")
                            if hasattr(self.yt_music, "play_gym_mix"):
                                return self.yt_music.play_gym_mix()
                            return {"ok": True, "skipped": True}
                        if self._allow_network:
                            threading.Thread(target=_start_surprise, name="armory-open-music", daemon=True).start()
                            out["music"] = {"ok": True, "queued": True, "provider": "youtube_cube", "message": "Music starting"}
                        else:
                            out["music"] = _start_surprise()
                    elif hasattr(self.yt_music, "play_quick_mix"):
                        def _start_qm() -> dict[str, Any]:
                            qm_res = self.yt_music.play_quick_mix(open_mix)
                            if qm_res.get("ok") or "unknown quick mix" not in str(qm_res.get("error") or "").lower():
                                return qm_res
                            if hasattr(self.yt_music, "play_gym_mix"):
                                return self.yt_music.play_gym_mix()
                            return qm_res
                        if self._allow_network:
                            threading.Thread(target=_start_qm, name="armory-open-music", daemon=True).start()
                            out["music"] = {"ok": True, "queued": True, "provider": "youtube_cube", "message": "Music starting"}
                        else:
                            out["music"] = _start_qm()
                    elif hasattr(self.yt_music, "play_gym_mix"):
                        if self._allow_network:
                            threading.Thread(target=self.yt_music.play_gym_mix, name="armory-open-music", daemon=True).start()
                            out["music"] = {"ok": True, "queued": True, "provider": "youtube_cube", "message": "Music starting"}
                        else:
                            out["music"] = self.yt_music.play_gym_mix()
                return out

            open_tasks: dict[str, Callable[[], dict[str, Any]]] = {
                "tv": lambda: {"tv": self.ensure_primary_hdmi_ready("hdmi2")},
                "avr_chain": _open_avr_chain,
            }
            if cfg.spin.enabled and cfg.spin.host:
                open_tasks["spin"] = lambda: {"spin": self.ensure_spin_hdmi_ready()}
            if self._ensure_wallboard_fn is not None:
                ensure_wb_fn = self._ensure_wallboard_fn
                open_tasks["wallboard"] = lambda: {"wallboard": ensure_wb_fn()}
            elif self._wake_wallboard_fn is not None:
                wake_fn = self._wake_wallboard_fn
                open_tasks["wallboard"] = lambda: {"wallboard": wake_fn(True)}
            if cfg.cube_host:
                open_tasks["cube"] = _open_cube_chain
            if self._lights_on_fn is not None:
                lights_fn = self._lights_on_fn
                open_tasks["lights"] = lambda: {"lights": lights_fn()}

            def _timed_open(key: str, fn: Callable[[], dict[str, Any]]) -> dict[str, Any]:
                t0 = time.monotonic()
                try:
                    return fn()
                finally:
                    task_ms[key] = int(round((time.monotonic() - t0) * 1000))

            pool = concurrent.futures.ThreadPoolExecutor(max_workers=len(open_tasks))
            try:
                futs = {key: pool.submit(_timed_open, key, fn) for key, fn in open_tasks.items()}
                deadline = time.monotonic() + 18.0
                for key, fut in futs.items():
                    try:
                        results.update(fut.result(timeout=max(0.1, deadline - time.monotonic())))
                    except Exception as exc:
                        err_key = "avr" if key == "avr_chain" else key
                        results[err_key] = {"ok": False, "target": err_key, "error": str(exc) or type(exc).__name__}
                        if key not in task_ms:
                            task_ms[key] = int(round((time.monotonic() - t_macro0) * 1000))
            finally:
                pool.shutdown(wait=False, cancel_futures=True)

            timings_ms = {
                "tvMs": int(task_ms.get("tv", 0)),
                "spinMs": int(task_ms.get("spin", 0)),
                "wallboardMs": int(task_ms.get("wallboard", 0)),
                "cubeMs": int(task_ms.get("cube", 0)),
                "avrMs": int(task_ms.get("avr_chain", 0)),
                "totalMs": int(round((time.monotonic() - t_macro0) * 1000)),
            }
            if "lights" in task_ms:
                timings_ms["lightsMs"] = int(task_ms["lights"])

            labels = {
                "tv": "Main TV",
                "spin": "SmartSpin TV",
                "wallboard": "Wallboard",
                "cube": "Fire TV Cube",
                "avr": "Denon",
                "lights": "Lights",
            }
            failed_targets: list[str] = []
            for k in ("tv", "spin", "wallboard", "cube", "avr", "lights"):
                r = results.get(k)
                if isinstance(r, dict) and not r.get("ok") and not r.get("skipped"):
                    failed_targets.append(k)
            ok = any(bool(r.get("ok")) for r in results.values() if isinstance(r, dict))
            lights_res = results.get("lights")
            lights_ran = isinstance(lights_res, dict) and bool(lights_res.get("ok")) and not bool(lights_res.get("skipped"))
            if not failed_targets:
                msg = "Gym opened (TVs, Fire TV, Denon, Lights)" if lights_ran else "Gym opened (TVs, Fire TV, Denon)"
                silent = True
                speech = ""
            else:
                names = ", ".join(labels.get(k, k) for k in failed_targets)
                msg = "Gym opened (Denon unreachable)" if failed_targets == ["avr"] else f"Gym opened (failed: {names})"
                silent = False
                speech = f"Gym opened, except {names}"
            log.info(
                "open_gym ok=%s failed=%s tvMs=%d spinMs=%d wallboardMs=%d cubeMs=%d avrMs=%d totalMs=%d",
                ok,
                failed_targets,
                timings_ms["tvMs"],
                timings_ms["spinMs"],
                timings_ms["wallboardMs"],
                timings_ms["cubeMs"],
                timings_ms["avrMs"],
                timings_ms["totalMs"],
            )
            out_res: dict[str, Any] = {
                "ok": ok,
                "target": "open_gym",
                "action": "run",
                "results": results,
                "message": msg,
                "silent": silent,
                "speech": speech,
                "timingsMs": timings_ms,
            }
            if failed_targets:
                out_res["failedTargets"] = failed_targets
            return out_res
        if tgt == "close_gym":
            t_macro0 = time.monotonic()
            # Immediately suppress SmartSpin->Denon monitor-sync polling for 30s and mark
            # SmartSpin OFF so the 4s background watcher cannot fire s_video.asp/VSMONI1
            # right after PWSTANDBY and HDMI-CEC wake the Denon + Fire TV Cube back up.
            now_m = time.monotonic()
            with self._lock:
                self._close_gym_until_mono = now_m + 30.0
                self._spin_last_power_on = False
                self.last_spin_info = {**(self.last_spin_info or {}), "powerMode": "PowerOff"}
                self.last_primary_power = "off"
                self._spin_last_sync_mono = now_m
                self.last_denon_monitor_out = ""
            results = {}
            task_ms = {}
            close_tasks: dict[str, Callable[[], dict[str, Any]]] = {
                "cube": lambda: self._control_cube("off"),
                "tv": lambda: self._control_primary("off"),
                "avr": lambda: self._control_avr("off"),
            }
            if self.yt_music is not None and hasattr(self.yt_music, "disconnect_cube"):
                yt_m = self.yt_music
                close_tasks["music_lounge"] = lambda: yt_m.disconnect_cube()
            if self._sleep_wallboard_fn is not None:
                sleep_fn = self._sleep_wallboard_fn
                close_tasks["wallboard"] = sleep_fn
            if self.get_config().spin.host:
                close_tasks["spin"] = lambda: self._control_spin("off", sync_denon=False)

            def _timed_close(key: str, fn: Callable[[], dict[str, Any]]) -> dict[str, Any]:
                t0 = time.monotonic()
                try:
                    return fn()
                finally:
                    task_ms[key] = int(round((time.monotonic() - t0) * 1000))

            pool = concurrent.futures.ThreadPoolExecutor(max_workers=len(close_tasks))
            try:
                futs = {key: pool.submit(_timed_close, key, fn) for key, fn in close_tasks.items()}
                deadline = time.monotonic() + 12.0
                for key, fut in futs.items():
                    try:
                        results[key] = fut.result(timeout=max(0.1, deadline - time.monotonic()))
                    except Exception as exc:
                        results[key] = {"ok": False, "target": key, "error": str(exc) or type(exc).__name__}
                        if key not in task_ms:
                            task_ms[key] = int(round((time.monotonic() - t_macro0) * 1000))
            finally:
                pool.shutdown(wait=False, cancel_futures=True)
            results["media_pause"] = results["cube"]
            timings_ms = {
                "tvMs": int(task_ms.get("tv", 0)),
                "spinMs": int(task_ms.get("spin", 0)),
                "wallboardMs": int(task_ms.get("wallboard", 0)),
                "cubeMs": int(task_ms.get("cube", 0)),
                "avrMs": int(task_ms.get("avr", 0)),
                "totalMs": int(round((time.monotonic() - t_macro0) * 1000)),
            }
            labels = {
                "tv": "Main TV",
                "spin": "SmartSpin TV",
                "wallboard": "Wallboard",
                "cube": "Fire TV Cube",
                "avr": "Denon",
            }
            failed_targets = []
            for k in ("tv", "spin", "wallboard", "cube", "avr"):
                r = results.get(k)
                if isinstance(r, dict) and not r.get("ok") and not r.get("skipped"):
                    failed_targets.append(k)
            ok = any(bool(r.get("ok")) for r in results.values() if isinstance(r, dict) and not r.get("skipped"))
            if not failed_targets:
                msg = "Gym closed"
                silent = True
                speech = ""
            else:
                names = ", ".join(labels.get(k, k) for k in failed_targets)
                msg = f"Gym closed (failed: {names})"
                silent = False
                speech = f"Gym closed, except {names}"
            log.info(
                "close_gym ok=%s failed=%s tvMs=%d spinMs=%d wallboardMs=%d cubeMs=%d avrMs=%d totalMs=%d",
                ok,
                failed_targets,
                timings_ms["tvMs"],
                timings_ms["spinMs"],
                timings_ms["wallboardMs"],
                timings_ms["cubeMs"],
                timings_ms["avrMs"],
                timings_ms["totalMs"],
            )
            out_close: dict[str, Any] = {
                "ok": ok,
                "target": "close_gym",
                "action": "run",
                "results": results,
                "message": msg,
                "silent": silent,
                "speech": speech,
                "timingsMs": timings_ms,
            }
            if failed_targets:
                out_close["failedTargets"] = failed_targets
            return out_close
        if tgt == "gym":
            if act == "on":
                return self.execute("open_gym", "run")
            if act == "off":
                return self.execute("close_gym", "run")
            return {"ok": False, "target": "gym", "action": act, "error": f"Unsupported gym action: {act}"}

        return {"ok": False, "target": tgt, "action": act, "error": f"Unknown target: {tgt}"}

    def _probe_denon_power(self) -> bool | None:
        if self.denon is None:
            return None
        dcfg = self.denon._get_cfg()
        base = self.denon._base_url(dcfg)
        if not getattr(dcfg, "denon_enabled", False) or not base:
            return False
        try:
            code, raw = self._do_get(f"{base}/goform/formMainZone_MainZoneXml.xml", 1.5)
            if code >= 400:
                return False
            root = ET.fromstring(raw.decode("utf-8", errors="ignore"))
            for tag in ("Power", "ZonePower"):
                el = root.find(f".//{tag}/value")
                if el is not None and (el.text or "").strip():
                    val = (el.text or "").strip().upper()
                    return val == "ON"
            return False
        except Exception:
            return False

    def _probe_primary_activity(self) -> dict[str, Any]:
        cfg = self.get_config().primary
        if not cfg.enabled or not cfg.host or self.adb is None:
            return {"ok": False, "state": "unconfigured"}
        ser = self._adb_serial(cfg.host, cfg.adb_port)
        pool = self._get_adb_pool()
        lk = pool.lock_for(ser)
        if not lk.acquire(blocking=False):
            return {"ok": False, "state": "busy"}
        try:
            with pool.session(ser, disconnect_fn=self._adb_disconnect_fn, idle_disconnect_sec=0.0):
                if self._is_real_adb_net() and not _tcp_port_reachable(cfg.host, cfg.adb_port, 0.45):
                    return {"ok": False, "state": "offline", "detail": "TCP :5555 unreachable"}
                st, detail = self.adb._connect_and_status(ser)
                if st != "device":
                    return {"ok": False, "state": st, "detail": detail}
                cmd = (
                    "echo '---PWR---'; dumpsys power; "
                    "echo '---TVIN---'; dumpsys tv_input; "
                    "echo '---ACT---'; dumpsys activity activities | grep -E 'mResumedActivity|topResumedActivity'; "
                    "echo '---MS---'; dumpsys media_session; "
                    "echo '---AUD---'; dumpsys audio"
                )
                rc, out, err = self.adb._run(["-s", ser, "shell", cmd], timeout=6.0)
                if rc != 0:
                    return {"ok": False, "state": "error", "detail": (err or out).strip()}
                parsed = parse_adb_activity_dump(out)
                if parsed.get("awake"):
                    inferred = self._infer_primary_input(parsed)
                    if inferred:
                        with self._lock:
                            self.last_primary_input = inferred
                return {"ok": True, "serial": ser, **parsed}
        finally:
            lk.release()

    def _probe_cube_activity(self) -> dict[str, Any]:
        cfg = self.get_config()
        if not cfg.cube_host or self.adb is None:
            return {"ok": False, "state": "unconfigured"}
        ser = self._adb_serial(cfg.cube_host, cfg.cube_adb_port)
        with self._get_adb_pool().session(ser):
            st, detail = self.adb._connect_and_status(ser)
            if st != "device":
                return {"ok": False, "state": st, "detail": detail}
            cmd = (
                "echo '---PWR---'; dumpsys power; "
                "echo '---MS---'; dumpsys media_session; "
                "echo '---AUD---'; dumpsys audio"
            )
            rc, out, err = self.adb._run(["-s", ser, "shell", cmd], timeout=6.0)
            if rc != 0:
                return {"ok": False, "state": "error", "detail": (err or out).strip()}
            parsed = parse_adb_activity_dump(out)
            return {"ok": True, "serial": ser, **parsed}

    def touch_primary_activity(self, now_ms: int | None = None) -> None:
        """Reset Main TV (Hisense) inactivity counters (e.g., when native show stage wakes/keeps it alive)."""
        cur_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
        with self._lock:
            self._primary_last_cmd_ms = cur_ms
            self._primary_idle_since_ms = None
            self._primary_idle_polls = 0

    def check_idle_sleep(
        self,
        *,
        now_ms: int | None = None,
        workout_active: bool = False,
        show_active: bool = False,
        show_armed: bool = False,
        pc_idle_sec: float | None = None,
    ) -> dict[str, Any]:
        """Auto-sleep Main TV (Hisense) and SmartSpin TV (Roku) after configurable inactivity."""
        cur_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
        cfg = self.get_config()
        idle_sec = int(cfg.idle_sleep_sec)
        if idle_sec <= 0:
            with self._lock:
                self._primary_idle_since_ms = None
                self._primary_idle_polls = 0
                self._spin_idle_since_ms = None
                self._spin_last_sig = None
                self._primary_idle_state = {"state": "disabled"}
                self._spin_idle_state = {"state": "disabled"}
            return {"ok": True, "enabled": False, "idleSleepSec": 0, "slept": []}

        if workout_active or show_active or show_armed:
            busy_reason = (
                "workout_active"
                if workout_active
                else ("show_active" if show_active else "show_armed")
            )
            with self._lock:
                self._primary_idle_since_ms = None
                self._primary_idle_polls = 0
                self._spin_idle_since_ms = None
                if show_armed or show_active:
                    self._primary_last_cmd_ms = cur_ms
                    self._spin_last_cmd_ms = cur_ms
                self._primary_idle_state = {"state": "active", "reason": busy_reason, "checkedAtMs": cur_ms}
                self._spin_idle_state = {"state": "active", "reason": busy_reason, "checkedAtMs": cur_ms}
            return {
                "ok": True,
                "enabled": True,
                "idleSleepSec": idle_sec,
                "slept": [],
                "primary": dict(self._primary_idle_state),
                "spin": dict(self._spin_idle_state),
            }

        idle_ms = idle_sec * 1000
        slept: list[str] = []
        denon_cache: dict[str, Any] = {}
        cube_cache: dict[str, Any] = {}

        def _get_denon_on() -> bool:
            if "on" not in denon_cache:
                denon_cache["on"] = bool(self._probe_denon_power())
            return bool(denon_cache["on"])

        def _get_cube_active() -> tuple[bool, dict[str, Any]]:
            if "act" not in cube_cache:
                cube_cache["act"] = self._probe_cube_activity()
            c_act = cube_cache["act"]
            c_active = bool(
                c_act.get("ok")
                and c_act.get("awake")
                and (
                    c_act.get("playing")
                    or (c_act.get("user_idle_sec") is not None and float(c_act["user_idle_sec"]) < idle_sec)
                )
            )
            return c_active, c_act

        # 1. Main TV (Hisense)
        prim_state: dict[str, Any]
        if not cfg.primary.enabled or not cfg.primary.host:
            prim_state = {"state": "unconfigured", "checkedAtMs": cur_ms}
        else:
            p_act = self._probe_primary_activity()
            if not p_act.get("ok"):
                with self._lock:
                    self._primary_idle_since_ms = None
                    self._primary_idle_polls = 0
                prim_state = {"state": str(p_act.get("state") or "offline"), "checkedAtMs": cur_ms}
            elif not p_act.get("awake"):
                with self._lock:
                    self._primary_idle_since_ms = None
                    self._primary_idle_polls = 0
                prim_state = {
                    "state": "asleep",
                    "wakefulness": p_act.get("wakefulness", ""),
                    "displayPower": p_act.get("display_power", ""),
                    "checkedAtMs": cur_ms,
                }
            else:
                user_idle = p_act.get("user_idle_sec")
                active_input = str(p_act.get("active_input") or "")
                hdmi_inputs = list(p_act.get("hdmi_inputs") or [])
                passthrough_active = bool(p_act.get("passthrough_active"))

                opti_kc = resolve_hdmi_keyevent(cfg.primary.hdmi_optiplex_input, "243")
                denon_kc = resolve_hdmi_keyevent(cfg.primary.hdmi_denon_input, "244")
                port_idx_map = {"243": 0, "244": 1, "245": 2, "246": 3}
                opti_idx = port_idx_map.get(opti_kc, 0)
                denon_idx = port_idx_map.get(denon_kc, 1)
                opti_hw = hdmi_inputs[opti_idx] if opti_idx < len(hdmi_inputs) else ""
                denon_hw = hdmi_inputs[denon_idx] if denon_idx < len(hdmi_inputs) else ""

                active_reason = ""
                pc_idle_val: float | None = None
                denon_on_val: bool | None = None
                cube_active_val: bool | None = None

                with self._lock:
                    last_cmd_ms = self._primary_last_cmd_ms

                if last_cmd_ms > 0 and (cur_ms - last_cmd_ms) < idle_ms:
                    active_reason = "recent_cmd"
                elif user_idle is not None and float(user_idle) < idle_sec:
                    active_reason = "tv_remote"
                elif p_act.get("playing"):
                    active_reason = "tv_media"
                elif passthrough_active:
                    if opti_hw and active_input == opti_hw:
                        pc_idle_val = pc_idle_sec if pc_idle_sec is not None else self._pc_idle_fn()
                        if pc_idle_val is not None and float(pc_idle_val) < idle_sec:
                            active_reason = "pc_input"
                    elif denon_hw and active_input == denon_hw:
                        denon_on_val = _get_denon_on()
                        if denon_on_val:
                            cube_active_val, c_act = _get_cube_active()
                            if cube_active_val:
                                active_reason = "cube_media" if c_act.get("playing") else "cube_remote"

                if active_reason:
                    with self._lock:
                        self._primary_idle_since_ms = None
                        self._primary_idle_polls = 0
                    prim_state = {
                        "state": "active",
                        "reason": active_reason,
                        "activeInput": active_input,
                        "userIdleSec": user_idle,
                        **({"pcIdleSec": round(float(pc_idle_val), 1)} if pc_idle_val is not None else {}),
                        "checkedAtMs": cur_ms,
                    }
                else:
                    with self._lock:
                        self._primary_idle_polls += 1
                        polls = self._primary_idle_polls
                        if self._primary_idle_since_ms is None:
                            self._primary_idle_since_ms = cur_ms
                        idle_since = self._primary_idle_since_ms
                    elapsed_ms = max(0, cur_ms - idle_since)
                    hw_confirmed_idle = False
                    if polls >= 2 and user_idle is not None and float(user_idle) >= idle_sec:
                        if passthrough_active and opti_hw and active_input == opti_hw:
                            hw_confirmed_idle = pc_idle_val is not None and float(pc_idle_val) >= idle_sec
                        elif passthrough_active and denon_hw and active_input == denon_hw:
                            hw_confirmed_idle = (not denon_on_val) or (not cube_active_val)
                        else:
                            hw_confirmed_idle = True
                    if elapsed_ms >= idle_ms or hw_confirmed_idle:
                        sleep_res = self._control_primary("off")
                        if sleep_res.get("ok"):
                            with self._lock:
                                self._primary_last_autosleep_ms = cur_ms
                                self._primary_idle_since_ms = None
                                self._primary_idle_polls = 0
                            slept.append("tv")
                            prim_state = {
                                "state": "slept",
                                "reason": "hw_idle" if hw_confirmed_idle and elapsed_ms < idle_ms else "idle_timeout",
                                "activeInput": active_input,
                                "checkedAtMs": cur_ms,
                            }
                        else:
                            prim_state = {
                                "state": "idle_sleep_failed",
                                "error": sleep_res.get("error", ""),
                                "idleForSec": round(elapsed_ms / 1000.0, 1),
                                "checkedAtMs": cur_ms,
                            }
                    else:
                        prim_state = {
                            "state": "idle",
                            "activeInput": active_input,
                            "idleForSec": round(elapsed_ms / 1000.0, 1),
                            "remainingSec": round(max(0, idle_ms - elapsed_ms) / 1000.0, 1),
                            "polls": polls,
                            "checkedAtMs": cur_ms,
                        }

        # 2. SmartSpin TV (TCL Roku)
        spin_state: dict[str, Any]
        if not cfg.spin.enabled or not cfg.spin.host:
            spin_state = {"state": "unconfigured", "checkedAtMs": cur_ms}
        else:
            r_info = self.get_roku_info(cfg.spin.host, cfg.spin.ecp_port)
            if not r_info.get("ok"):
                with self._lock:
                    self._spin_idle_since_ms = None
                    self._spin_last_sig = None
                spin_state = {"state": "offline", "error": r_info.get("error", ""), "checkedAtMs": cur_ms}
            elif r_info.get("powerMode") != "PowerOn":
                with self._lock:
                    self._spin_idle_since_ms = None
                    self._spin_last_sig = None
                spin_state = {"state": "asleep", "powerMode": r_info.get("powerMode", ""), "checkedAtMs": cur_ms}
            else:
                r_app = self.get_roku_active_app(cfg.spin.host, cfg.spin.ecp_port)
                r_mp = self.get_roku_media_player(cfg.spin.host, cfg.spin.ecp_port)
                app_id = str(r_app.get("appId") or "")
                app_type = str(r_app.get("appType") or "")
                player_state = str(r_mp.get("state") or "")
                sig = (app_id, player_state)

                with self._lock:
                    prev_sig = self._spin_last_sig
                    if prev_sig is not None and sig != prev_sig:
                        self._spin_idle_since_ms = cur_ms
                    self._spin_last_sig = sig
                    last_spin_cmd_ms = self._spin_last_cmd_ms

                m_hdmi = re.search(r"hdmi\s*([1-4])", cfg.spin.hdmi_input or "", re.I)
                expected_hdmi_id = f"tvinput.hdmi{m_hdmi.group(1)}" if m_hdmi else "tvinput.hdmi1"

                spin_active_reason = ""
                if last_spin_cmd_ms > 0 and (cur_ms - last_spin_cmd_ms) < idle_ms:
                    spin_active_reason = "recent_cmd"
                elif app_type != "tvin" and player_state in ("play", "buffer"):
                    spin_active_reason = "roku_media"
                elif app_id == expected_hdmi_id:
                    if _get_denon_on():
                        c_active, c_act = _get_cube_active()
                        if c_active:
                            spin_active_reason = "cube_media" if c_act.get("playing") else "cube_remote"

                if spin_active_reason:
                    with self._lock:
                        self._spin_idle_since_ms = None
                    spin_state = {
                        "state": "active",
                        "reason": spin_active_reason,
                        "appId": app_id,
                        "playerState": player_state,
                        "checkedAtMs": cur_ms,
                    }
                else:
                    with self._lock:
                        if self._spin_idle_since_ms is None:
                            self._spin_idle_since_ms = cur_ms
                        s_idle_since = self._spin_idle_since_ms
                    s_elapsed_ms = max(0, cur_ms - s_idle_since)
                    if s_elapsed_ms >= idle_ms:
                        sync_denon = _get_denon_on()
                        sleep_res = self._control_spin("off", sync_denon=sync_denon)
                        if sleep_res.get("ok"):
                            with self._lock:
                                self._spin_last_autosleep_ms = cur_ms
                                self._spin_idle_since_ms = None
                                self._spin_last_sig = None
                            slept.append("spin")
                            spin_state = {
                                "state": "slept",
                                "reason": "idle_timeout",
                                "appId": app_id,
                                "checkedAtMs": cur_ms,
                            }
                        else:
                            spin_state = {
                                "state": "idle_sleep_failed",
                                "error": sleep_res.get("error", ""),
                                "idleForSec": round(s_elapsed_ms / 1000.0, 1),
                                "checkedAtMs": cur_ms,
                            }
                    else:
                        spin_state = {
                            "state": "idle",
                            "appId": app_id,
                            "playerState": player_state,
                            "idleForSec": round(s_elapsed_ms / 1000.0, 1),
                            "remainingSec": round(max(0, idle_ms - s_elapsed_ms) / 1000.0, 1),
                            "checkedAtMs": cur_ms,
                        }

        with self._lock:
            self._primary_idle_state = prim_state
            self._spin_idle_state = spin_state

        return {
            "ok": True,
            "enabled": True,
            "idleSleepSec": idle_sec,
            "slept": slept,
            "primary": prim_state,
            "spin": spin_state,
        }

    def status_dict(self, *, live_probe: bool = False) -> dict[str, Any]:
        cfg = self.get_config()
        spin_info = self.get_roku_info(cfg.spin.host, cfg.spin.ecp_port) if (live_probe and cfg.spin.host) else (
            {"ok": False, "unconfigured": True, "error": "SmartSpin TV IP not set"} if not cfg.spin.host else self.last_spin_info
        )
        with self._lock:
            idle_snap = {
                "enabled": int(cfg.idle_sleep_sec) > 0,
                "idleSleepSec": int(cfg.idle_sleep_sec),
                "primary": dict(self._primary_idle_state),
                "spin": dict(self._spin_idle_state),
            }
        return {
            "config": cfg.to_dict(),
            "primary": {
                "host": cfg.primary.host,
                "mac": cfg.primary.mac,
                "probe": self.last_primary_probe,
            },
            "cube": {
                "host": cfg.cube_host,
                "adbPort": int(cfg.cube_adb_port),
                "probe": self.last_cube_probe,
            },
            "spin": spin_info,
            "denonIpControl": self.get_denon_ip_control_state(),
            "idleSleep": idle_snap,
        }
