"""Programmatic AI Vegas Sphere show clip generator via the Google Gemini Interactions API.

Generates all 4 show clips directly into a show's inbox directory:
  - act1_tunnel.mp4  (9s  — covers Act 1 + xfade with zero loop seam)
  - act2_build.mp4   (7s  — covers Act 2 + xfade with zero loop seam)
  - act3_drop.mp4    (15s + 9s extend = 24s continuous zero-loop drop)
  - companion.mp4    (15s — seamless ambient Wallboard/projector backdrop)

Usage:
  python server/armory_cam/generate_show_clips.py --show jenna_walkin
  python server/armory_cam/generate_show_clips.py --show jenna_walkin --only act1,act2
  python server/armory_cam/generate_show_clips.py --show avenleigh_walkin --preset pink_vip --bake
"""
from __future__ import annotations

import argparse
import base64
import concurrent.futures
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

DEFAULT_MODEL = "gemini-omni-1.2-flash"
VERTEX_VEO_MODEL = "veo-3.1-generate-001"
VERTEX_VEO_FAST_MODEL = "veo-3.1-fast-generate-001"
DEFAULT_VERTEX_PROJECT = "gen-lang-client-0475496610"
DEFAULT_VERTEX_LOCATION = "us-central1"
DEFAULT_VERTEX_SA_CANDIDATES = (
    Path(r"S:\ArmoryCam\gcp_vertex_sa.json"),
    Path(r"N:\ArmoryCam\gcp_vertex_sa.json"),
)
VALID_ENGINES = frozenset({"auto", "veo31", "veo31_fast", "omni"})
DEFAULT_VEO_NEGATIVE_PROMPT = (
    "text, words, letters, captions, watermark, logo, people, faces, hands, "
    "bright cluttered center, cartoon, anime, low quality, blurry, flickering"
)
DEFAULT_RESOLUTION = "1080p"
FALLBACK_RESOLUTION = "1080p"
VALID_ROLES = frozenset({"act1", "act2", "act3", "companion"})
VALID_RESOLUTIONS = frozenset({"720p", "1080p", "4k"})
INTERACTIONS_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
DEFAULT_FFMPEG = r"C:\Users\davef\Tools\ffmpeg\bin\ffmpeg.exe"
DEFAULT_FFPROBE = r"C:\Users\davef\Tools\ffmpeg\bin\ffprobe.exe"
DEFAULT_ARMORY_ROOT = Path(r"S:\ArmoryCam")
DEFAULT_SHOWS_ROOT = DEFAULT_ARMORY_ROOT / "shows"
DEFAULT_SECRETS_CANDIDATES = (
    Path(r"S:\ArmoryCam\tts_secrets.json"),
    Path(r"N:\ArmoryCam\tts_secrets.json"),
)


@dataclass(frozen=True)
class ClipPlan:
    role: str
    filename: str
    duration_sec: int
    prompt: str
    extend_sec: int = 0
    extend_prompt: str = ""


JENNA_SPHERE_CLIPS: tuple[ClipPlan, ...] = (
    ClipPlan(
        role="act1",
        filename="act1_tunnel.mp4",
        duration_sec=9,
        prompt=(
            "16:9 cinematic slow push-in down a vast obsidian-black Las Vegas Sphere concert tunnel "
            "filled with low rolling floor haze, distant twin beams of warm liquid champagne gold and "
            "deep ultraviolet light slicing gently through the smoke, ultra-minimal dark negative space "
            "in the center for typography, moody anamorphic lens flare, 4K film grain, no text, no people, no logos."
        ),
    ),
    ClipPlan(
        role="act2",
        filename="act2_build.mp4",
        duration_sec=7,
        prompt=(
            "16:9 cinematic camera accelerating forward through a curved futuristic dark concert dome, "
            "thin ribbons of glowing champagne gold and hot magenta light sweeping rhythmically overhead "
            "and converging toward the center horizon, volumetric fog catching pulsing ultraviolet spotlights, "
            "dramatic pre-drop tension, dark uncluttered center frame, realistic arena lighting, no text, no people."
        ),
    ),
    ClipPlan(
        role="act3",
        filename="act3_drop.mp4",
        duration_sec=15,
        prompt=(
            "16:9 explosive stadium concert drop inside the Las Vegas Sphere, vast curved LED dome erupting "
            "with sweeping golden starbursts, molten champagne gold light waves, electric hot magenta and "
            "ultraviolet laser beams radiating outward behind rolling concert fog, luxury high-fashion arena "
            "energy with a clean dark center glow for a title card, realistic cinema camera, no text, no people."
        ),
        extend_sec=9,
        extend_prompt=(
            "Seamless continuous continuation inside the same Las Vegas Sphere concert dome, golden starbursts "
            "and liquid champagne gold light waves soaring across the curved LED canopy, pulsing hot magenta "
            "and ultraviolet laser beams sweeping outward through rolling stage fog, clean dark center negative "
            "space preserved for typography, realistic cinema camera, no text, no people."
        ),
    ),
    ClipPlan(
        role="companion",
        filename="companion.mp4",
        duration_sec=15,
        prompt=(
            "16:9 seamless slow-motion dark ambient loop of velvet-black atmospheric concert haze with "
            "drifting champagne gold embers and faint sweeping ultraviolet spotlights across the edges of "
            "the frame, very dark empty center designed as a backdrop for a massive glowing name graphic, "
            "subtle hypnotic movement, no text, no people, no sudden flashes."
        ),
    ),
)

_PALETTE_STYLE: dict[str, dict[str, str]] = {
    "sphere_gold": {
        "primary": "warm liquid champagne gold",
        "secondary": "deep ultraviolet",
        "accent": "electric hot magenta",
        "embers": "champagne gold embers",
    },
    "pink_vip": {
        "primary": "luminous rose gold and electric hot pink",
        "secondary": "deep violet magenta",
        "accent": "crimson ruby and pearl white",
        "embers": "rose pink and pearl shimmer embers",
    },
    "prism": {
        "primary": "prismatic ice cyan and platinum silver",
        "secondary": "deep cobalt blue",
        "accent": "iridescent spectral violet",
        "embers": "prismatic silver light motes",
    },
}
VALID_PRESETS = frozenset(_PALETTE_STYLE.keys())


def validate_clip_request(
    *,
    preset: str = "",
    resolution: str = DEFAULT_RESOLUTION,
    only_roles: set[str] | None = None,
    engine: str = "auto",
) -> tuple[str | None, str, str, set[str] | None, str]:
    """Validate and normalize clip generation options.

    Returns `(error_message_or_none, clean_preset, clean_resolution, clean_roles, clean_engine)`.
    """
    clean_eng = str(engine or "auto").strip().lower() or "auto"
    if clean_eng not in VALID_ENGINES:
        return (
            f"Unsupported engine '{engine}' (expected one of: {', '.join(sorted(VALID_ENGINES))})",
            "",
            str(resolution or DEFAULT_RESOLUTION).strip().lower() or DEFAULT_RESOLUTION,
            None,
            clean_eng,
        )

    clean_res = str(resolution or DEFAULT_RESOLUTION).strip().lower() or DEFAULT_RESOLUTION
    if clean_res not in VALID_RESOLUTIONS:
        return (
            f"Unsupported resolution '{resolution}' (expected one of: {', '.join(sorted(VALID_RESOLUTIONS))})",
            "",
            clean_res,
            None,
            clean_eng,
        )

    clean_preset = str(preset or "").strip().lower()
    if clean_preset and clean_preset not in VALID_PRESETS:
        return (
            f"Unsupported preset '{preset}' (expected one of: {', '.join(sorted(VALID_PRESETS))})",
            clean_preset,
            clean_res,
            None,
            clean_eng,
        )

    clean_roles: set[str] | None = None
    if only_roles is not None:
        clean_roles = {str(r).strip().lower() for r in only_roles if str(r).strip()}
        if not clean_roles:
            return (
                f"No clip roles requested (expected subset of: {', '.join(sorted(VALID_ROLES))})",
                clean_preset,
                clean_res,
                None,
                clean_eng,
            )
        unknown = sorted(clean_roles - VALID_ROLES)
        if unknown:
            return (
                f"Unknown clip role(s): {', '.join(unknown)} (expected subset of: {', '.join(sorted(VALID_ROLES))})",
                clean_preset,
                clean_res,
                None,
                clean_eng,
            )

    return None, clean_preset, clean_res, clean_roles, clean_eng


def build_clip_plan(
    show_id: str,
    *,
    preset: str = "sphere_gold",
    custom_prompts: dict[str, str] | None = None,
) -> list[ClipPlan]:
    """Return the 4-clip generation plan for a given show and palette preset."""
    sid = re.sub(r"[^a-zA-Z0-9_-]", "", str(show_id or "")).lower()
    overrides = custom_prompts or {}
    if sid == "jenna_walkin" and not preset_differs_from_gold(preset):
        base = list(JENNA_SPHERE_CLIPS)
    else:
        st = _PALETTE_STYLE.get(str(preset or "sphere_gold").lower(), _PALETTE_STYLE["sphere_gold"])
        base = [
            ClipPlan(
                role="act1",
                filename="act1_tunnel.mp4",
                duration_sec=9,
                prompt=(
                    f"16:9 cinematic slow push-in down a vast obsidian-black Las Vegas Sphere concert tunnel "
                    f"filled with low rolling floor haze, distant twin beams of {st['primary']} and "
                    f"{st['secondary']} light slicing gently through the smoke, ultra-minimal dark negative "
                    f"space in the center for typography, moody anamorphic lens flare, 4K film grain, "
                    f"no text, no people, no logos."
                ),
            ),
            ClipPlan(
                role="act2",
                filename="act2_build.mp4",
                duration_sec=7,
                prompt=(
                    f"16:9 cinematic camera accelerating forward through a curved futuristic dark concert dome, "
                    f"thin ribbons of glowing {st['primary']} and {st['accent']} light sweeping rhythmically "
                    f"overhead and converging toward the center horizon, volumetric fog catching pulsing "
                    f"{st['secondary']} spotlights, dramatic pre-drop tension, dark uncluttered center frame, "
                    f"realistic arena lighting, no text, no people."
                ),
            ),
            ClipPlan(
                role="act3",
                filename="act3_drop.mp4",
                duration_sec=15,
                prompt=(
                    f"16:9 explosive stadium concert drop inside the Las Vegas Sphere, vast curved LED dome "
                    f"erupting with sweeping {st['primary']} starbursts and light waves, {st['accent']} and "
                    f"{st['secondary']} laser beams radiating outward behind rolling concert fog, luxury "
                    f"high-fashion arena energy with a clean dark center glow for a title card, realistic "
                    f"cinema camera, no text, no people."
                ),
                extend_sec=9,
                extend_prompt=(
                    f"Seamless continuous continuation inside the same Las Vegas Sphere concert dome, "
                    f"sweeping {st['primary']} light waves soaring across the curved LED canopy, pulsing "
                    f"{st['accent']} and {st['secondary']} laser beams sweeping outward through rolling stage "
                    f"fog, clean dark center negative space preserved for typography, realistic cinema camera, "
                    f"no text, no people."
                ),
            ),
            ClipPlan(
                role="companion",
                filename="companion.mp4",
                duration_sec=15,
                prompt=(
                    f"16:9 seamless slow-motion dark ambient loop of velvet-black atmospheric concert haze "
                    f"with drifting {st['embers']} and faint sweeping {st['secondary']} spotlights across "
                    f"the edges of the frame, very dark empty center designed as a backdrop for a massive "
                    f"glowing name graphic, subtle hypnotic movement, no text, no people, no sudden flashes."
                ),
            ),
        ]

    out: list[ClipPlan] = []
    for cp in base:
        if cp.role in overrides and str(overrides[cp.role]).strip():
            out.append(
                ClipPlan(
                    role=cp.role,
                    filename=cp.filename,
                    duration_sec=cp.duration_sec,
                    prompt=str(overrides[cp.role]).strip(),
                    extend_sec=cp.extend_sec,
                    extend_prompt=cp.extend_prompt,
                )
            )
        else:
            out.append(cp)
    return out


def preset_differs_from_gold(preset: str | None) -> bool:
    p = str(preset or "").strip().lower()
    return bool(p) and p != "sphere_gold"


def sanitize_secret_text(text: str) -> str:
    return re.sub(r"([?&]key=)[^&\s\"']+", r"\1***", str(text or ""))


def _no_window_kwargs() -> dict[str, Any]:
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
    return {}


def load_gemini_api_key(secrets_path: Path | str | None = None) -> str:
    """Load `geminiKey` from `tts_secrets.json` (or `GEMINI_API_KEY` / `GOOGLE_API_KEY` env)."""
    candidates: list[Path] = []
    if secrets_path:
        candidates.append(Path(secrets_path))
    candidates.extend(DEFAULT_SECRETS_CANDIDATES)
    for cand in candidates:
        try:
            if cand.is_file():
                raw = json.loads(cand.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    k = str(raw.get("geminiKey") or "").strip()
                    if k:
                        return k
        except Exception:
            continue
    return str(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()


def resolve_vertex_sa_path(sa_path: Path | str | None = None) -> Path | None:
    """Locate GCP Service Account JSON for Vertex AI Veo 3.1 (never logs secret contents)."""
    candidates: list[Path] = []
    if sa_path:
        candidates.append(Path(sa_path))
    env_sa = str(os.environ.get("GOOGLE_APPLICATION_CREDENTIALS") or "").strip()
    if env_sa:
        candidates.append(Path(env_sa))
    candidates.extend(DEFAULT_VERTEX_SA_CANDIDATES)
    for cand in candidates:
        try:
            if cand.is_file() and cand.stat().st_size > 100:
                raw = json.loads(cand.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and raw.get("type") == "service_account" and raw.get("client_email"):
                    return cand
        except Exception:
            continue
    return None


def load_vertex_sa_info(sa_path: Path | str | None = None) -> tuple[Path | None, str]:
    """Return `(resolved_sa_path, project_id)` safely without reading/returning `private_key`."""
    p = resolve_vertex_sa_path(sa_path)
    if p is None:
        return None, ""
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        proj = str(raw.get("project_id") or DEFAULT_VERTEX_PROJECT).strip()
        return p, proj
    except Exception:
        return p, DEFAULT_VERTEX_PROJECT


def resolve_ffmpeg_bins(ffmpeg_bin: str = "") -> tuple[str, str]:
    ff = str(ffmpeg_bin or "").strip()
    if not ff:
        if Path(DEFAULT_FFMPEG).is_file():
            ff = DEFAULT_FFMPEG
        else:
            ff = shutil.which("ffmpeg") or ""
    fp = ""
    if ff:
        cand = Path(ff).with_name("ffprobe.exe" if os.name == "nt" else "ffprobe")
        if cand.is_file():
            fp = str(cand)
    if not fp:
        if Path(DEFAULT_FFPROBE).is_file():
            fp = DEFAULT_FFPROBE
        else:
            fp = shutil.which("ffprobe") or ""
    return ff, fp


def probe_video_info(video_path: Path, ffprobe_bin: str = "") -> dict[str, Any]:
    """Inspect duration, resolution, fps, codec, and size of a video file."""
    info: dict[str, Any] = {
        "exists": video_path.is_file(),
        "sizeBytes": int(video_path.stat().st_size) if video_path.is_file() else 0,
        "sizeMb": round(video_path.stat().st_size / (1024.0 * 1024.0), 2) if video_path.is_file() else 0.0,
        "durationSec": 0.0,
        "width": 0,
        "height": 0,
        "fps": "",
        "codec": "",
    }
    if not video_path.is_file() or info["sizeBytes"] < 512:
        return info
    _, fp = resolve_ffmpeg_bins()
    fp = ffprobe_bin or fp
    if not fp:
        return info
    try:
        proc = subprocess.run(
            [
                fp,
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "format=duration:stream=codec_name,width,height,r_frame_rate,avg_frame_rate",
                "-of",
                "json",
                str(video_path),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=20,
            **_no_window_kwargs(),
        )
        if proc.returncode != 0:
            return info
        parsed = json.loads((proc.stdout or b"{}").decode("utf-8", errors="ignore"))
        fmt = parsed.get("format") or {}
        if fmt.get("duration") not in (None, "", "N/A"):
            info["durationSec"] = round(float(fmt["duration"]), 2)
        streams = parsed.get("streams") or []
        if streams:
            st = streams[0]
            info["width"] = int(st.get("width") or 0)
            info["height"] = int(st.get("height") or 0)
            info["codec"] = str(st.get("codec_name") or "")
            info["fps"] = str(st.get("avg_frame_rate") or st.get("r_frame_rate") or "")
    except Exception:
        pass
    return info


def is_valid_mp4_bytes(blob: bytes) -> bool:
    if not blob or len(blob) < 512:
        return False
    head = blob[:64]
    return b"ftyp" in head or b"moov" in head or b"mdat" in head


def _extract_video_asset(payload: Any) -> dict[str, str] | None:
    """Recursively locate an inline base64 video or download URI in an Interactions response."""
    if isinstance(payload, list):
        for item in payload:
            found = _extract_video_asset(item)
            if found:
                return found
        return None
    if not isinstance(payload, dict):
        return None

    t_val = str(payload.get("type") or "").lower()
    mime = str(payload.get("mime_type") or payload.get("mimeType") or "").lower()
    is_video_node = (t_val == "video") or mime.startswith("video/")

    if is_video_node:
        for key in ("data", "bytes", "bytesBase64Encoded", "videoBytes"):
            raw = payload.get(key)
            if isinstance(raw, str) and len(raw) > 256:
                return {"kind": "base64", "data": raw, "mime": mime or "video/mp4"}
        for key in ("uri", "file_uri", "fileUri", "url", "downloadUri", "download_uri"):
            raw = payload.get(key)
            if isinstance(raw, str) and raw.strip():
                return {"kind": "uri", "uri": raw.strip(), "mime": mime or "video/mp4"}
        for nested in ("inlineData", "inline_data", "video", "fileData", "file_data"):
            sub = payload.get(nested)
            if isinstance(sub, dict):
                found = _extract_video_asset({**sub, "mime_type": sub.get("mime_type") or sub.get("mimeType") or mime or "video/mp4"})
                if found:
                    return found

    # Check common containers in priority order
    for container_key in ("outputs", "steps", "content", "parts", "candidates", "result", "response", "video", "generatedVideos", "generated_videos"):
        if container_key in payload and payload[container_key] is not None:
            found = _extract_video_asset(payload[container_key])
            if found:
                return found

    # Fallback scan of remaining dict values
    for k, v in payload.items():
        if k in ("outputs", "steps", "content", "parts", "candidates", "result", "response", "video", "generatedVideos", "generated_videos"):
            continue
        if isinstance(v, (dict, list)):
            found = _extract_video_asset(v)
            if found:
                return found
    return None


def _extract_interaction_id(resp: dict[str, Any]) -> str:
    raw = str(resp.get("id") or resp.get("name") or "").strip()
    if raw.startswith("interactions/"):
        raw = raw.split("interactions/", 1)[1]
    return raw


def _extract_status(resp: dict[str, Any]) -> str:
    raw = str(resp.get("status") or resp.get("state") or "").strip().lower()
    if raw:
        return raw
    if resp.get("done") is True:
        return "failed" if resp.get("error") else "completed"
    return "in_progress"


def _extract_error_message(resp: dict[str, Any]) -> str:
    if isinstance(resp.get("raw"), list) and resp["raw"] and isinstance(resp["raw"][0], dict):
        nested = _extract_error_message(resp["raw"][0])
        if nested:
            return nested
    err = resp.get("error")
    if isinstance(err, dict):
        msg = err.get("message") or err.get("status") or json.dumps(err)
        return sanitize_secret_text(str(msg))
    if isinstance(err, str) and err.strip():
        return sanitize_secret_text(err.strip())
    return ""


def _should_fallback_from_4k(err_text: str) -> bool:
    low = str(err_text or "").lower()
    if any(
        bad in low
        for bad in (
            "api_key",
            "api key",
            "unauthenticated",
            "permission_denied",
            "permission denied",
            "forbidden",
            "quota",
            "billing",
            "resource_exhausted",
            "http 401",
            "http 403",
            "http 429",
        )
    ):
        return False
    return any(tok in low for tok in ("4k", "resolution", "unsupported", "invalid_argument", "invalid argument", "format", "extend", "not supported"))


class GeminiVideoClient:
    """Thin, zero-dependency HTTP client for the Gemini Interactions video API."""

    def __init__(
        self,
        api_key: str,
        *,
        model: str = DEFAULT_MODEL,
        base_url: str = INTERACTIONS_BASE_URL,
        http_request: Callable[[str, str, dict[str, Any] | None, float], tuple[int, bytes, dict[str, str]]] | None = None,
        sleep_fn: Callable[[float], None] | None = None,
    ) -> None:
        self.api_key = str(api_key or "").strip()
        self.model = str(model or DEFAULT_MODEL).strip()
        self.base_url = str(base_url or INTERACTIONS_BASE_URL).rstrip("/")
        self._http_request = http_request or self._default_http_request
        self._sleep = sleep_fn or time.sleep

    def _default_http_request(
        self,
        method: str,
        url: str,
        json_body: dict[str, Any] | None,
        timeout: float,
    ) -> tuple[int, bytes, dict[str, str]]:
        is_media_download = (method.upper() == "GET") and (
            "alt=media" in url or ":download" in url or "/interactions" not in url
        )
        headers = {"Accept": "*/*" if is_media_download else "application/json"}
        data_bytes: bytes | None = None
        if json_body is not None:
            data_bytes = json.dumps(json_body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                hdrs = {k.lower(): v for k, v in resp.headers.items()}
                return int(resp.status), resp.read(), hdrs
        except urllib.error.HTTPError as he:
            try:
                body = he.read() if he.fp else b""
                hdrs = {k.lower(): v for k, v in (he.headers.items() if he.headers else [])}
                return int(he.code), body, hdrs
            finally:
                try:
                    he.close()
                except Exception:
                    pass

    def _with_key(self, url: str) -> str:
        if not self.api_key:
            return url
        parsed = urllib.parse.urlsplit(url)
        qs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
        if not any(k == "key" for k, _ in qs):
            qs.append(("key", self.api_key))
        return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urllib.parse.urlencode(qs), parsed.fragment))

    def create_video_interaction(
        self,
        *,
        prompt: str,
        duration_sec: int,
        resolution: str = DEFAULT_RESOLUTION,
        aspect_ratio: str = "16:9",
        task: str = "text_to_video",
        previous_interaction_id: str = "",
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model,
            "input": prompt,
            "background": True,
            "response_modalities": ["video"],
            "response_format": {
                "type": "video",
                "aspect_ratio": aspect_ratio,
                "resolution": resolution,
                "duration": f"{int(duration_sec)}s",
            },
        }
        if previous_interaction_id:
            # Interactions API forbids setting video_config.task alongside previous_interaction_id
            payload["previous_interaction_id"] = previous_interaction_id
        elif task:
            payload["generation_config"] = {
                "video_config": {
                    "task": task,
                }
            }

        url = self._with_key(self.base_url)
        status, body, _ = self._http_request("POST", url, payload, 60.0)
        parsed = _safe_json_loads(body)
        if status >= 400:
            err = _extract_error_message(parsed) or sanitize_secret_text(body.decode("utf-8", errors="ignore")[:400])
            raise RuntimeError(f"HTTP {status}: {err}")
        return parsed

    def get_interaction(self, interaction_id: str) -> dict[str, Any]:
        clean_id = str(interaction_id or "").strip()
        if clean_id.startswith("interactions/"):
            clean_id = clean_id.split("interactions/", 1)[1]
        url = self._with_key(f"{self.base_url}/{urllib.parse.quote(clean_id, safe='')}")
        status, body, _ = self._http_request("GET", url, None, 60.0)
        parsed = _safe_json_loads(body)
        if status >= 400:
            err = _extract_error_message(parsed) or sanitize_secret_text(body.decode("utf-8", errors="ignore")[:400])
            raise RuntimeError(f"HTTP {status}: {err}")
        return parsed

    def download_video_bytes(self, resp: dict[str, Any]) -> bytes:
        asset = _extract_video_asset(resp)
        if not asset:
            keys_preview = list(resp.keys())[:12]
            raise RuntimeError(f"Completed interaction returned no video asset (top keys: {keys_preview})")

        if asset["kind"] == "base64":
            raw_b64 = asset["data"]
            if "," in raw_b64[:64] and raw_b64.startswith("data:"):
                raw_b64 = raw_b64.split(",", 1)[1]
            blob = base64.b64decode(raw_b64)
            if not is_valid_mp4_bytes(blob):
                raise RuntimeError(f"Decoded inline video payload is not valid MP4 ({len(blob)} bytes)")
            return blob

        uri = asset["uri"]
        if uri.startswith("/"):
            uri = f"https://generativelanguage.googleapis.com{uri}"
        dl_url = uri
        if "generativelanguage.googleapis.com" in dl_url:
            if "/files/" in dl_url and ":download" not in dl_url and "alt=media" not in dl_url:
                sep = "&" if "?" in dl_url else "?"
                dl_url = f"{dl_url}{sep}alt=media"
            dl_url = self._with_key(dl_url)

        status, blob, _ = self._http_request("GET", dl_url, None, 180.0)
        if status >= 400:
            err_txt = sanitize_secret_text(blob.decode("utf-8", errors="ignore")[:300])
            raise RuntimeError(f"Video download failed (HTTP {status}): {err_txt}")
        if not is_valid_mp4_bytes(blob):
            preview = sanitize_secret_text(blob[:200].decode("utf-8", errors="ignore"))
            raise RuntimeError(f"Downloaded asset is not valid MP4 ({len(blob)} bytes): {preview}")
        return blob

    def generate_and_wait(
        self,
        *,
        prompt: str,
        duration_sec: int,
        resolution: str = DEFAULT_RESOLUTION,
        task: str = "text_to_video",
        previous_interaction_id: str = "",
        timeout_sec: float = 600.0,
        poll_interval_sec: float = 5.0,
        progress_cb: Callable[[str], None] | None = None,
    ) -> tuple[bytes, str, str]:
        """Submit video generation, poll until done, return (mp4_bytes, interaction_id, actual_resolution)."""
        res_attempts = [resolution]
        if resolution.lower() == "4k":
            res_attempts.append(FALLBACK_RESOLUTION)

        last_err: Exception | None = None
        for idx, res_try in enumerate(res_attempts):
            try:
                if progress_cb:
                    progress_cb(f"submitting ({task}, {duration_sec}s @ {res_try})")
                created = self.create_video_interaction(
                    prompt=prompt,
                    duration_sec=duration_sec,
                    resolution=res_try,
                    task=task,
                    previous_interaction_id=previous_interaction_id,
                )
                iid = _extract_interaction_id(created)
                if not iid:
                    # Synchronous completion check
                    st_now = _extract_status(created)
                    if st_now == "completed":
                        return self.download_video_bytes(created), "", res_try
                    raise RuntimeError(f"Interaction response missing id: {list(created.keys())}")

                t0 = time.monotonic()
                poll_step = float(poll_interval_sec)
                last_state = _extract_status(created)
                cur = created
                while last_state not in ("completed", "succeeded", "failed", "cancelled", "canceled", "expired"):
                    elapsed = time.monotonic() - t0
                    if elapsed > timeout_sec:
                        raise TimeoutError(f"Timed out after {int(elapsed)}s waiting for interaction {iid}")
                    if progress_cb:
                        progress_cb(f"{last_state} ({int(elapsed)}s, {res_try})")
                    self._sleep(poll_step)
                    poll_step = min(10.0, poll_step + 1.0)
                    cur = self.get_interaction(iid)
                    last_state = _extract_status(cur)

                if last_state not in ("completed", "succeeded"):
                    err_msg = _extract_error_message(cur) or f"status={last_state}"
                    raise RuntimeError(f"Generation failed ({res_try}): {err_msg}")

                if progress_cb:
                    progress_cb(f"downloading ({res_try})")
                blob = self.download_video_bytes(cur)
                return blob, iid, res_try
            except Exception as exc:
                last_err = exc
                if idx == 0 and len(res_attempts) > 1 and _should_fallback_from_4k(str(exc)):
                    if progress_cb:
                        progress_cb(f"4k rejected, falling back to {FALLBACK_RESOLUTION}")
                    continue
                raise
        raise RuntimeError(str(last_err or "Video generation failed"))


class VertexVeoVideoClient:
    """Direct REST client for Vertex AI `veo-3.1-generate-001` / `veo-3.1-fast-generate-001` using google-auth SA credentials."""

    engine_kind = "vertex_veo"

    def __init__(
        self,
        sa_path: Path | str,
        *,
        project: str = "",
        location: str = DEFAULT_VERTEX_LOCATION,
        model: str = VERTEX_VEO_MODEL,
        http_request: Callable[[str, str, dict[str, Any] | None, dict[str, str], float], tuple[int, bytes, dict[str, str]]] | None = None,
        token_fn: Callable[[], str] | None = None,
        sleep_fn: Callable[[float], None] | None = None,
    ) -> None:
        self.sa_path = Path(sa_path)
        self.location = str(location or DEFAULT_VERTEX_LOCATION).strip() or DEFAULT_VERTEX_LOCATION
        self.model = str(model or VERTEX_VEO_MODEL).strip() or VERTEX_VEO_MODEL
        self._creds: Any = None
        self._token_fn = token_fn
        self._http_request = http_request or self._default_http_request
        self._sleep = sleep_fn or time.sleep
        proj_clean = str(project or "").strip()
        if not proj_clean and self.sa_path.is_file():
            try:
                raw = json.loads(self.sa_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    proj_clean = str(raw.get("project_id") or "").strip()
            except Exception:
                pass
        self.project = proj_clean or DEFAULT_VERTEX_PROJECT

    def _get_credentials(self) -> Any:
        if self._creds is None:
            from google.oauth2 import service_account  # type: ignore[import-untyped]
            self._creds = service_account.Credentials.from_service_account_file(
                str(self.sa_path),
                scopes=["https://www.googleapis.com/auth/cloud-platform"],
            )
        return self._creds

    def _get_access_token(self) -> str:
        if self._token_fn is not None:
            return str(self._token_fn()).strip()
        from google.auth.transport.requests import Request as GoogleAuthRequest  # type: ignore[import-untyped]
        creds = self._get_credentials()
        if not creds.valid or not creds.token:
            creds.refresh(GoogleAuthRequest())
        return str(creds.token)

    def _default_http_request(
        self,
        method: str,
        url: str,
        json_body: dict[str, Any] | None,
        headers: dict[str, str],
        timeout: float,
    ) -> tuple[int, bytes, dict[str, str]]:
        hdrs = dict(headers)
        hdrs.setdefault("Accept", "application/json")
        data_bytes: bytes | None = None
        if json_body is not None:
            data_bytes = json.dumps(json_body).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data_bytes, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                rh = {k.lower(): v for k, v in resp.headers.items()}
                return int(resp.status), resp.read(), rh
        except urllib.error.HTTPError as he:
            try:
                body = he.read() if he.fp else b""
                rh = {k.lower(): v for k, v in (he.headers.items() if he.headers else [])}
                return int(he.code), body, rh
            finally:
                try:
                    he.close()
                except Exception:
                    pass

    @staticmethod
    def _clamp_veo_duration(duration_sec: int) -> int:
        d = int(duration_sec or 8)
        if d <= 4:
            return 4
        if d <= 6:
            return 6
        return 8

    def _endpoint_base(self) -> str:
        host = f"{self.location}-aiplatform.googleapis.com" if self.location != "global" else "aiplatform.googleapis.com"
        return (
            f"https://{host}/v1/projects/{urllib.parse.quote(self.project, safe='')}"
            f"/locations/{urllib.parse.quote(self.location, safe='')}"
            f"/publishers/google/models/{urllib.parse.quote(self.model, safe='')}"
        )

    def _download_gcs_uri(self, gcs_uri: str) -> bytes:
        m = re.match(r"^gs://([^/]+)/(.+)$", gcs_uri.strip())
        if not m:
            raise RuntimeError(f"Invalid GCS URI: {gcs_uri}")
        bucket_name, blob_name = m.group(1), m.group(2)
        from google.cloud import storage  # type: ignore[import-untyped]
        client = storage.Client(project=self.project, credentials=self._get_credentials())
        return client.bucket(bucket_name).blob(blob_name).download_as_bytes()

    def _extract_veo_bytes(self, resp: dict[str, Any]) -> bytes:
        r_body = resp.get("response") if isinstance(resp.get("response"), dict) else resp
        candidates: list[dict[str, Any]] = []
        for k in ("videos", "predictions", "generatedVideos"):
            arr = r_body.get(k)
            if isinstance(arr, list):
                for item in arr:
                    if isinstance(item, dict):
                        candidates.append(item)
        for item in candidates:
            b64 = item.get("bytesBase64Encoded") or item.get("videoBytes")
            if isinstance(b64, str) and len(b64) > 256:
                blob = base64.b64decode(b64)
                if is_valid_mp4_bytes(blob):
                    return blob
            gcs_u = str(item.get("gcsUri") or item.get("uri") or "").strip()
            if gcs_u.startswith("gs://"):
                blob = self._download_gcs_uri(gcs_u)
                if is_valid_mp4_bytes(blob):
                    return blob
        # Fallback to recursive extractor
        asset = _extract_video_asset(resp)
        if asset and asset.get("kind") == "base64":
            blob = base64.b64decode(asset["data"])
            if is_valid_mp4_bytes(blob):
                return blob
        if asset and asset.get("kind") == "uri" and asset["uri"].startswith("gs://"):
            blob = self._download_gcs_uri(asset["uri"])
            if is_valid_mp4_bytes(blob):
                return blob
        raise RuntimeError(f"Vertex Veo completed with no video payload (keys: {list(r_body.keys())[:10]})")

    def generate_and_wait(
        self,
        *,
        prompt: str,
        duration_sec: int = 8,
        aspect_ratio: str = "16:9",
        resolution: str = "1080p",
        task: str = "text_to_video",
        previous_interaction_id: str = "",
        start_image_bytes: bytes | None = None,
        negative_prompt: str = DEFAULT_VEO_NEGATIVE_PROMPT,
        generate_audio: bool = False,
        timeout_sec: float = 600.0,
        poll_interval_sec: float = 5.0,
        progress_cb: Callable[[str], None] | None = None,
    ) -> tuple[bytes, str, str]:
        veo_dur = self._clamp_veo_duration(duration_sec)
        res_attempts = [str(resolution or "1080p").lower()]
        if res_attempts[0] == "4k":
            res_attempts.append(FALLBACK_RESOLUTION)

        last_err: Exception | None = None
        for idx, res_try in enumerate(res_attempts):
            try:
                token = self._get_access_token()
                auth_hdrs = {"Authorization": f"Bearer {token}"}
                inst: dict[str, Any] = {"prompt": prompt}
                if start_image_bytes:
                    inst["image"] = {
                        "bytesBase64Encoded": base64.b64encode(start_image_bytes).decode("ascii"),
                        "mimeType": "image/jpeg",
                    }
                params: dict[str, Any] = {
                    "aspectRatio": aspect_ratio,
                    "resolution": res_try,
                    "durationSeconds": veo_dur,
                    "generateAudio": bool(generate_audio),
                    "sampleCount": 1,
                }
                if negative_prompt:
                    params["negativePrompt"] = negative_prompt

                url = f"{self._endpoint_base()}:predictLongRunning"
                if progress_cb:
                    progress_cb(f"submitting Vertex {self.model} ({veo_dur}s @ {res_try}, audio={generate_audio})")
                status, body, _ = self._http_request("POST", url, {"instances": [inst], "parameters": params}, auth_hdrs, 60.0)
                parsed = _safe_json_loads(body)
                if status >= 400:
                    err = _extract_error_message(parsed) or sanitize_secret_text(body.decode("utf-8", errors="ignore")[:400])
                    raise RuntimeError(f"HTTP {status}: {err}")

                op_name = str(parsed.get("name") or "").strip()
                if not op_name:
                    if parsed.get("done") is True:
                        return self._extract_veo_bytes(parsed), "", res_try
                    raise RuntimeError(f"Vertex predictLongRunning missing operation name (keys: {list(parsed.keys())})")

                poll_url = f"{self._endpoint_base()}:fetchPredictOperation"
                t0 = time.monotonic()
                poll_step = float(poll_interval_sec)
                cur = parsed
                while not cur.get("done"):
                    elapsed = time.monotonic() - t0
                    if elapsed > timeout_sec:
                        raise TimeoutError(f"Timed out after {int(elapsed)}s waiting for Vertex op {op_name}")
                    if progress_cb:
                        progress_cb(f"running ({int(elapsed)}s, {res_try})")
                    self._sleep(poll_step)
                    poll_step = min(10.0, poll_step + 1.0)
                    p_status, p_body, _ = self._http_request(
                        "POST", poll_url, {"operationName": op_name}, auth_hdrs, 60.0
                    )
                    cur = _safe_json_loads(p_body)
                    if p_status >= 400:
                        err = _extract_error_message(cur) or sanitize_secret_text(p_body.decode("utf-8", errors="ignore")[:400])
                        raise RuntimeError(f"HTTP {p_status}: {err}")

                if cur.get("error"):
                    raise RuntimeError(f"Vertex generation failed ({res_try}): {_extract_error_message(cur)}")
                if progress_cb:
                    progress_cb(f"downloading ({res_try})")
                blob = self._extract_veo_bytes(cur)
                return blob, op_name, res_try
            except Exception as exc:
                last_err = exc
                if idx == 0 and len(res_attempts) > 1 and _should_fallback_from_4k(str(exc)):
                    if progress_cb:
                        progress_cb(f"4k rejected, falling back to {FALLBACK_RESOLUTION}")
                    continue
                raise
        raise RuntimeError(str(last_err or "Vertex Veo generation failed"))


def _extract_last_frame_jpeg(mp4_path: Path, out_jpg: Path, *, ffmpeg_bin: str) -> bytes:
    """Extract the final clean frame as JPEG for last-frame Veo 3.1 chaining."""
    proc = subprocess.run(
        [
            ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
            "-sseof", "-0.12", "-i", str(mp4_path),
            "-vframes", "1", "-q:v", "2", str(out_jpg),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        timeout=30,
        **_no_window_kwargs(),
    )
    if proc.returncode != 0 or not out_jpg.is_file() or out_jpg.stat().st_size < 1000:
        err = (proc.stderr or b"").decode("utf-8", errors="ignore")[-240:]
        raise RuntimeError(f"Failed extracting last frame: {err}")
    return out_jpg.read_bytes()


def _stretch_video_duration(
    in_mp4: Path,
    out_mp4: Path,
    target_sec: float,
    *,
    ffmpeg_bin: str,
    ffprobe_bin: str,
) -> None:
    """Gently slow-stretch a clip (zero loop seam) to cover `target_sec` at 1080p 30fps."""
    info = probe_video_info(in_mp4, ffprobe_bin)
    cur_dur = max(0.5, float(info.get("durationSec") or 8.0))
    factor = max(1.0, float(target_sec) / cur_dur)
    if _has_nvenc(ffmpeg_bin):
        enc = ["-c:v", "h264_nvenc", "-preset", "p5", "-profile:v", "high", "-pix_fmt", "yuv420p", "-b:v", "12M", "-maxrate", "16M", "-bufsize", "24M"]
    else:
        enc = ["-c:v", "libx264", "-preset", "fast", "-crf", "16", "-pix_fmt", "yuv420p"]
    tmp_out = out_mp4.with_name(f".{out_mp4.stem}.stretch.{os.getpid()}.{threading.get_ident()}.tmp.mp4")
    vf = (
        f"setpts={factor:.5f}*PTS,"
        "scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,"
        "setsar=1,fps=30,format=yuv420p"
    )
    cmd = [
        ffmpeg_bin, "-y", "-i", str(in_mp4), "-an", "-vf", vf,
        *enc, "-t", f"{target_sec:.2f}", "-movflags", "+faststart", str(tmp_out),
    ]
    try:
        proc = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=180, **_no_window_kwargs())
        if proc.returncode != 0 or not tmp_out.is_file() or tmp_out.stat().st_size < 1024:
            err = (proc.stderr or b"").decode("utf-8", errors="ignore")[-300:]
            raise RuntimeError(f"FFmpeg stretch failed: {err}")
        tmp_out.replace(out_mp4)
    finally:
        tmp_out.unlink(missing_ok=True)


def _stitch_clips_list(
    parts: list[Path],
    out_mp4: Path,
    *,
    ffmpeg_bin: str,
    ffprobe_bin: str,
    xfade_sec: float = 0.25,
) -> None:
    """Stitch 2+ clips seamlessly with normalized 1080p 30fps timebase."""
    if not parts:
        raise ValueError("No parts to stitch")
    if len(parts) == 1:
        shutil.copy2(parts[0], out_mp4)
        return
    if len(parts) == 2:
        _stitch_two_clips_smoothly(parts[0], parts[1], out_mp4, ffmpeg_bin=ffmpeg_bin, ffprobe_bin=ffprobe_bin, xfade_sec=xfade_sec)
        return
    tmp_dir = Path(tempfile.mkdtemp(prefix="armory_stitch_"))
    try:
        cur = parts[0]
        for idx in range(1, len(parts)):
            target = out_mp4 if idx == len(parts) - 1 else (tmp_dir / f"step_{idx}.mp4")
            _stitch_two_clips_smoothly(cur, parts[idx], target, ffmpeg_bin=ffmpeg_bin, ffprobe_bin=ffprobe_bin, xfade_sec=xfade_sec)
            cur = target
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _safe_json_loads(raw: bytes) -> dict[str, Any]:
    try:
        val = json.loads((raw or b"{}").decode("utf-8", errors="ignore"))
        return val if isinstance(val, dict) else {"raw": val}
    except Exception:
        return {}


def _has_nvenc(ffmpeg_bin: str) -> bool:
    if not ffmpeg_bin:
        return False
    try:
        proc = subprocess.run(
            [
                ffmpeg_bin,
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=black:s=256x256:d=0.1:r=30",
                "-c:v",
                "h264_nvenc",
                "-preset",
                "p4",
                "-f",
                "null",
                "-",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=8,
            **_no_window_kwargs(),
        )
        return proc.returncode == 0
    except Exception:
        return False


def _stitch_two_clips_smoothly(
    part1: Path,
    part2: Path,
    out_mp4: Path,
    *,
    ffmpeg_bin: str,
    ffprobe_bin: str,
    xfade_sec: float = 0.35,
) -> None:
    """Combine two clips seamlessly into one 1080p 30fps MP4 with normalized timebase."""
    info1 = probe_video_info(part1, ffprobe_bin)
    dur1 = float(info1.get("durationSec") or 15.0)
    xf = max(0.05, min(float(xfade_sec), max(0.05, dur1 * 0.4)))
    offset = max(0.05, dur1 - xf)

    fc = (
        "[0:v]scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,"
        "setsar=1,fps=30,settb=1/30,setpts=PTS-STARTPTS,format=yuv420p[v0];"
        "[1:v]scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,"
        "setsar=1,fps=30,settb=1/30,setpts=PTS-STARTPTS,format=yuv420p[v1];"
        f"[v0][v1]xfade=transition=fade:duration={xf:.2f}:offset={offset:.3f},format=yuv420p[vout]"
    )
    if _has_nvenc(ffmpeg_bin):
        enc = ["-c:v", "h264_nvenc", "-preset", "p5", "-profile:v", "high", "-pix_fmt", "yuv420p", "-b:v", "12M", "-maxrate", "16M", "-bufsize", "24M"]
    else:
        enc = ["-c:v", "libx264", "-preset", "fast", "-crf", "16", "-pix_fmt", "yuv420p"]

    tmp_out = out_mp4.with_name(f".{out_mp4.stem}.stitch.{os.getpid()}.{threading.get_ident()}.tmp.mp4")
    cmd = [
        ffmpeg_bin,
        "-y",
        "-i",
        str(part1),
        "-i",
        str(part2),
        "-filter_complex",
        fc,
        "-map",
        "[vout]",
        "-an",
        *enc,
        "-movflags",
        "+faststart",
        str(tmp_out),
    ]
    try:
        proc = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=180, **_no_window_kwargs())
        if proc.returncode != 0 or not tmp_out.is_file() or tmp_out.stat().st_size < 1024:
            err = (proc.stderr or b"").decode("utf-8", errors="ignore")[-360:]
            raise RuntimeError(f"FFmpeg Act 3 stitch failed: {err}")
        tmp_out.replace(out_mp4)
    finally:
        tmp_out.unlink(missing_ok=True)


def _write_atomic(dest: Path, blob: bytes) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.stem}.{threading.get_ident()}.{int(time.time() * 1000)}.tmp{dest.suffix}")
    try:
        tmp.write_bytes(blob)
        tmp.replace(dest)
    finally:
        tmp.unlink(missing_ok=True)


def _generate_single_clip_vertex_veo(
    client: VertexVeoVideoClient,
    plan: ClipPlan,
    dest: Path,
    *,
    resolution: str,
    ffmpeg_bin: str,
    ffprobe_bin: str,
    timeout_sec: float,
    poll_interval_sec: float,
    emit: Callable[[str, str], None],
) -> dict[str, Any]:
    """Generate zero-loop Vegas Sphere clips via Vertex AI Veo 3.1 (8s base, last-frame Act 3 chaining)."""
    tmp_dir = Path(tempfile.mkdtemp(prefix=f"armory_veo_{plan.role}_"))
    try:
        if plan.role in ("act1", "companion"):
            blob, op_id, actual_res = client.generate_and_wait(
                prompt=plan.prompt,
                duration_sec=8,
                resolution=resolution,
                generate_audio=False,
                timeout_sec=timeout_sec,
                poll_interval_sec=poll_interval_sec,
                progress_cb=lambda msg: emit("generating", msg),
            )
            raw_p = tmp_dir / "raw.mp4"
            raw_p.write_bytes(blob)
            target_s = 9.0 if plan.role == "act1" else 15.0
            if ffmpeg_bin:
                emit("stretching", f"slow-stretching 8s -> {target_s:.1f}s (zero loop seam)")
                _stretch_video_duration(raw_p, dest, target_s, ffmpeg_bin=ffmpeg_bin, ffprobe_bin=ffprobe_bin)
            else:
                _write_atomic(dest, blob)
            info = probe_video_info(dest, ffprobe_bin)
            emit("done", f"{info['durationSec']}s · {info['width']}x{info['height']} · {info['sizeMb']} MB (veo31)")
            return {
                "ok": True, "role": plan.role, "filename": plan.filename, "path": str(dest),
                "engine": client.model, "operationName": op_id, "resolution": actual_res,
                "extended": False, **info,
            }

        if plan.role == "act2":
            blob, op_id, actual_res = client.generate_and_wait(
                prompt=plan.prompt,
                duration_sec=8,
                resolution=resolution,
                generate_audio=False,
                timeout_sec=timeout_sec,
                poll_interval_sec=poll_interval_sec,
                progress_cb=lambda msg: emit("generating", msg),
            )
            _write_atomic(dest, blob)
            info = probe_video_info(dest, ffprobe_bin)
            emit("done", f"{info['durationSec']}s · {info['width']}x{info['height']} · {info['sizeMb']} MB (veo31)")
            return {
                "ok": True, "role": plan.role, "filename": plan.filename, "path": str(dest),
                "engine": client.model, "operationName": op_id, "resolution": actual_res,
                "extended": False, **info,
            }

        # act3: 3-part 8s chain conditioned on previous part's final frame -> ~23.5s continuous Sphere drop!
        parts: list[Path] = []
        op_ids: list[str] = []
        actual_res = resolution
        prev_last_jpg: bytes | None = None
        part_prompts = [
            plan.prompt,
            plan.extend_prompt or plan.prompt,
            plan.extend_prompt or plan.prompt,
        ]
        for idx, p_txt in enumerate(part_prompts, 1):
            emit("generating" if idx == 1 else "extending", f"Veo 3.1 part {idx}/3 (8s @ {actual_res})")
            try:
                blob_p, op_p, actual_res = client.generate_and_wait(
                    prompt=p_txt,
                    duration_sec=8,
                    resolution=actual_res,
                    start_image_bytes=prev_last_jpg,
                    generate_audio=False,
                    timeout_sec=timeout_sec,
                    poll_interval_sec=poll_interval_sec,
                    progress_cb=lambda msg, i=idx: emit("generating" if i == 1 else "extending", f"part {i}/3: {msg}"),
                )
            except Exception:
                if prev_last_jpg is None:
                    raise
                emit("extending", f"part {idx}/3 image conditioning rejected; retrying text-only")
                blob_p, op_p, actual_res = client.generate_and_wait(
                    prompt=p_txt,
                    duration_sec=8,
                    resolution=actual_res,
                    start_image_bytes=None,
                    generate_audio=False,
                    timeout_sec=timeout_sec,
                    poll_interval_sec=poll_interval_sec,
                    progress_cb=lambda msg, i=idx: emit("extending", f"part {i}/3 text: {msg}"),
                )
            pp = tmp_dir / f"part{idx}.mp4"
            pp.write_bytes(blob_p)
            parts.append(pp)
            op_ids.append(op_p)
            if idx < len(part_prompts) and ffmpeg_bin:
                try:
                    prev_last_jpg = _extract_last_frame_jpeg(pp, tmp_dir / f"last{idx}.jpg", ffmpeg_bin=ffmpeg_bin)
                except Exception:
                    prev_last_jpg = None

        if not ffmpeg_bin:
            raise RuntimeError("FFmpeg required to stitch 3-part Veo 3.1 Act 3 drop")
        emit("stitching", "stitching 3x8s Veo 3.1 Act 3 parts seamlessly")
        _stitch_clips_list(parts, dest, ffmpeg_bin=ffmpeg_bin, ffprobe_bin=ffprobe_bin, xfade_sec=0.25)
        final_info = probe_video_info(dest, ffprobe_bin)
        emit("done", f"{final_info['durationSec']}s · {final_info['width']}x{final_info['height']} · {final_info['sizeMb']} MB (veo31_3part)")
        return {
            "ok": True, "role": plan.role, "filename": plan.filename, "path": str(dest),
            "engine": client.model, "operationNames": op_ids, "resolution": actual_res,
            "extended": True, "extendMode": "veo31_last_frame_chain", **final_info,
        }
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def generate_single_clip(
    client: Any,
    plan: ClipPlan,
    inbox_dir: Path,
    *,
    resolution: str = DEFAULT_RESOLUTION,
    overwrite: bool = True,
    ffmpeg_bin: str = "",
    ffprobe_bin: str = "",
    timeout_sec: float = 600.0,
    poll_interval_sec: float = 5.0,
    progress_cb: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Generate one clip (including Act 3 extend + fallback) into `inbox_dir / plan.filename`."""
    dest = inbox_dir / plan.filename
    t0 = time.monotonic()

    def _emit(stage: str, detail: str = "") -> None:
        if progress_cb:
            progress_cb({
                "role": plan.role,
                "filename": plan.filename,
                "stage": stage,
                "detail": detail,
                "elapsedSec": round(time.monotonic() - t0, 1),
            })

    ff, fp = resolve_ffmpeg_bins(ffmpeg_bin)
    fp = ffprobe_bin or fp

    if not overwrite and dest.is_file() and dest.stat().st_size > 1024:
        info = probe_video_info(dest, fp)
        if float(info.get("durationSec") or 0.0) > 0.1 or (not fp and dest.stat().st_size > 10_000):
            _emit("skipped", f"exists ({info['durationSec']}s)")
            return {
                "ok": True,
                "role": plan.role,
                "filename": plan.filename,
                "path": str(dest),
                "skipped": True,
                **info,
            }

    if isinstance(client, VertexVeoVideoClient) or getattr(client, "engine_kind", "") == "vertex_veo":
        eff_res = "720p" if (plan.role == "companion" and str(resolution).lower() == "1080p") else resolution
        return _generate_single_clip_vertex_veo(
            client,
            plan,
            dest,
            resolution=eff_res,
            ffmpeg_bin=ff,
            ffprobe_bin=fp,
            timeout_sec=timeout_sec,
            poll_interval_sec=poll_interval_sec,
            emit=_emit,
        )

    eff_res = "720p" if (plan.role == "companion" and str(resolution).lower() == "1080p") else resolution
    blob1, iid1, actual_res = client.generate_and_wait(
        prompt=plan.prompt,
        duration_sec=plan.duration_sec,
        resolution=eff_res,
        task="text_to_video",
        timeout_sec=timeout_sec,
        poll_interval_sec=poll_interval_sec,
        progress_cb=lambda msg: _emit("generating", msg),
    )

    if plan.extend_sec <= 0:
        _write_atomic(dest, blob1)
        info = probe_video_info(dest, fp)
        _emit("done", f"{info['durationSec']}s · {info['width']}x{info['height']} · {info['sizeMb']} MB")
        return {
            "ok": True,
            "role": plan.role,
            "filename": plan.filename,
            "path": str(dest),
            "interactionId": iid1,
            "resolution": actual_res,
            "extended": False,
            **info,
        }

    # Act 3 continuous extension (15s + 9s -> ~24s)
    tmp_dir = Path(tempfile.mkdtemp(prefix=f"armory_clip_{plan.role}_"))
    try:
        p1 = tmp_dir / "part1.mp4"
        p1.write_bytes(blob1)
        info1 = probe_video_info(p1, fp)
        ext_mode = "native_extend"
        ext_iid = ""
        ext_note = ""

        try:
            if not iid1:
                raise RuntimeError("Initial clip returned no interaction_id for extend")
            _emit("extending", f"requesting +{plan.extend_sec}s native extend")
            blob2, ext_iid, actual_res_ext = client.generate_and_wait(
                prompt=plan.extend_prompt or plan.prompt,
                duration_sec=plan.extend_sec,
                resolution=actual_res,
                task="extend",
                previous_interaction_id=iid1,
                timeout_sec=timeout_sec,
                poll_interval_sec=poll_interval_sec,
                progress_cb=lambda msg: _emit("extending", msg),
            )
            p2 = tmp_dir / "part2_ext.mp4"
            p2.write_bytes(blob2)
            info2 = probe_video_info(p2, fp)
            dur1 = float(info1.get("durationSec") or 0.0)
            dur2 = float(info2.get("durationSec") or 0.0)
            target_min = float(plan.duration_sec + plan.extend_sec) - 3.5

            if dur2 >= target_min:
                # API returned the full continuous extended video directly
                _write_atomic(dest, blob2)
                ext_note = f"full continuous extend ({dur2:.1f}s @ {actual_res_ext})"
            elif dur2 >= 4.0 and ff:
                # API returned only the continuation segment — stitch seamlessly
                _emit("stitching", f"joining {dur1:.1f}s + {dur2:.1f}s continuation")
                _stitch_two_clips_smoothly(p1, p2, dest, ffmpeg_bin=ff, ffprobe_bin=fp, xfade_sec=0.30)
                ext_mode = "extend_stitched"
                ext_note = f"stitched {dur1:.1f}s + {dur2:.1f}s"
            else:
                raise RuntimeError(f"Extended clip too short ({dur2:.1f}s)")
        except Exception as ext_exc:
            # Clean fallback: generate matching continuation clip and crossfade seamlessly
            ext_mode = "fallback_crossfade"
            ext_note = f"extend fallback ({sanitize_secret_text(str(ext_exc))[:120]})"
            _emit("extending", "native extend unavailable; generating seamless continuation clip")
            fallback_dur = max(plan.extend_sec + 2, 10)
            blob_fb, ext_iid, _ = client.generate_and_wait(
                prompt=plan.extend_prompt or plan.prompt,
                duration_sec=fallback_dur,
                resolution=actual_res,
                task="text_to_video",
                timeout_sec=timeout_sec,
                poll_interval_sec=poll_interval_sec,
                progress_cb=lambda msg: _emit("extending", f"continuation: {msg}"),
            )
            p_fb = tmp_dir / "part2_fb.mp4"
            p_fb.write_bytes(blob_fb)
            if not ff:
                raise RuntimeError("FFmpeg required to crossfade fallback Act 3 continuation clip")
            _emit("stitching", "crossfading Act 3 continuation")
            _stitch_two_clips_smoothly(p1, p_fb, dest, ffmpeg_bin=ff, ffprobe_bin=fp, xfade_sec=0.60)

        final_info = probe_video_info(dest, fp)
        _emit("done", f"{final_info['durationSec']}s · {final_info['width']}x{final_info['height']} · {final_info['sizeMb']} MB ({ext_mode})")
        return {
            "ok": True,
            "role": plan.role,
            "filename": plan.filename,
            "path": str(dest),
            "interactionId": iid1,
            "extendInteractionId": ext_iid,
            "resolution": actual_res,
            "extended": True,
            "extendMode": ext_mode,
            "extendNote": ext_note,
            **final_info,
        }
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def generate_show_clips(
    show_id: str,
    inbox_dir: Path | str,
    *,
    api_key: str = "",
    secrets_path: Path | str | None = None,
    engine: str = "auto",
    vertex_sa_path: Path | str | None = None,
    vertex_project: str = "",
    vertex_location: str = DEFAULT_VERTEX_LOCATION,
    preset: str = "sphere_gold",
    model: str = "",
    resolution: str = DEFAULT_RESOLUTION,
    only_roles: set[str] | None = None,
    custom_prompts: dict[str, str] | None = None,
    overwrite: bool = True,
    max_workers: int = 4,
    ffmpeg_bin: str = "",
    ffprobe_bin: str = "",
    timeout_sec: float = 600.0,
    poll_interval_sec: float = 5.0,
    client: Any = None,
    progress_cb: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Generate all requested AI Sphere clips for `show_id` into `inbox_dir` concurrently."""
    sid = re.sub(r"[^a-zA-Z0-9_-]", "", str(show_id or ""))
    if not sid:
        return {"ok": False, "error": "Invalid show_id"}

    val_err, clean_preset, clean_res, clean_roles, clean_eng = validate_clip_request(
        preset=preset,
        resolution=resolution,
        only_roles=only_roles,
        engine=engine,
    )
    if val_err:
        return {"ok": False, "error": val_err}
    eff_preset = clean_preset or "sphere_gold"

    idir = Path(inbox_dir)
    idir.mkdir(parents=True, exist_ok=True)

    resolved_eng = clean_eng
    if client is None:
        if resolved_eng == "auto":
            resolved_eng = "veo31" if resolve_vertex_sa_path(vertex_sa_path) is not None else "omni"
        if resolved_eng in ("veo31", "veo31_fast"):
            sa_p = resolve_vertex_sa_path(vertex_sa_path)
            if sa_p is None:
                return {"ok": False, "error": f"Vertex AI Service Account JSON not found (expected {DEFAULT_VERTEX_SA_CANDIDATES[0]})"}
            v_model = str(model or (VERTEX_VEO_FAST_MODEL if resolved_eng == "veo31_fast" else VERTEX_VEO_MODEL)).strip()
            client = VertexVeoVideoClient(
                sa_p,
                project=vertex_project,
                location=vertex_location,
                model=v_model,
            )
            if clean_res == "4k" and resolved_eng == "veo31_fast":
                clean_res = "1080p"
        else:
            key = str(api_key or "").strip() or load_gemini_api_key(secrets_path)
            if not key:
                return {"ok": False, "error": "Missing geminiKey in tts_secrets.json (or GEMINI_API_KEY env var)"}
            client = GeminiVideoClient(key, model=str(model or DEFAULT_MODEL).strip())
    else:
        if resolved_eng == "auto":
            resolved_eng = "veo31" if getattr(client, "engine_kind", "") == "vertex_veo" else "omni"

    plans = build_clip_plan(sid, preset=eff_preset, custom_prompts=custom_prompts)
    if clean_roles is not None:
        plans = [p for p in plans if p.role in clean_roles]
    if not plans:
        return {"ok": False, "error": "No matching clip roles requested"}

    t0 = time.monotonic()
    results: dict[str, dict[str, Any]] = {}
    errors: dict[str, str] = {}
    workers = max(1, min(int(max_workers or 1), len(plans)))

    def _run_one(cp: ClipPlan) -> tuple[str, dict[str, Any]]:
        try:
            res = generate_single_clip(
                client,
                cp,
                idir,
                resolution=clean_res,
                overwrite=overwrite,
                ffmpeg_bin=ffmpeg_bin,
                ffprobe_bin=ffprobe_bin,
                timeout_sec=timeout_sec,
                poll_interval_sec=poll_interval_sec,
                progress_cb=progress_cb,
            )
            return cp.role, res
        except Exception as exc:
            err_msg = sanitize_secret_text(str(exc))
            if progress_cb:
                progress_cb({
                    "role": cp.role,
                    "filename": cp.filename,
                    "stage": "error",
                    "detail": err_msg,
                    "elapsedSec": round(time.monotonic() - t0, 1),
                })
            return cp.role, {"ok": False, "role": cp.role, "filename": cp.filename, "error": err_msg}

    if workers == 1:
        for cp in plans:
            role, res = _run_one(cp)
            results[role] = res
            if not res.get("ok"):
                errors[role] = str(res.get("error") or "Failed")
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
            futs = [ex.submit(_run_one, cp) for cp in plans]
            for fut in concurrent.futures.as_completed(futs):
                role, res = fut.result()
                results[role] = res
                if not res.get("ok"):
                    errors[role] = str(res.get("error") or "Failed")

    ordered_clips = [results[cp.role] for cp in plans if cp.role in results]
    ok = len(errors) == 0 and len(ordered_clips) == len(plans)
    return {
        "ok": ok,
        "showId": sid,
        "inboxPath": str(idir),
        "engine": resolved_eng,
        "model": client.model,
        "preset": preset,
        "elapsedSec": round(time.monotonic() - t0, 1),
        "clips": ordered_clips,
        "errors": errors,
        **({"error": "; ".join(f"{k}: {v}" for k, v in errors.items())} if errors else {}),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate photorealistic AI Vegas Sphere clips into ArmoryCam show inbox.")
    parser.add_argument("--show", default="jenna_walkin", help="Show ID (default: jenna_walkin)")
    parser.add_argument("--preset", default="sphere_gold", choices=sorted(VALID_PRESETS), help="Visual palette preset")
    parser.add_argument("--engine", default="auto", choices=sorted(VALID_ENGINES), help="Video engine: auto (veo31 if SA JSON present), veo31, veo31_fast, or omni")
    parser.add_argument("--model", default="", help="Override model ID (defaults per engine)")
    parser.add_argument("--vertex-sa", default="", help="Path to GCP Vertex AI Service Account JSON key")
    parser.add_argument("--vertex-project", default="", help="Override GCP project ID for Vertex AI")
    parser.add_argument("--vertex-location", default=DEFAULT_VERTEX_LOCATION, help="Vertex AI region (default: us-central1)")
    parser.add_argument("--resolution", default=DEFAULT_RESOLUTION, choices=sorted(VALID_RESOLUTIONS), help="Target resolution (falls back to 1080p if needed)")
    parser.add_argument("--root", default="", help=f"Override ArmoryCam root directory (default: {DEFAULT_ARMORY_ROOT})")
    parser.add_argument("--inbox", default="", help="Override output inbox directory (default: <root>\\shows\\inbox\\<show>)")
    parser.add_argument("--secrets", default="", help="Path to tts_secrets.json")
    parser.add_argument("--only", default="", help="Comma-separated roles to generate: act1,act2,act3,companion")
    parser.add_argument("--skip-existing", action="store_true", help="Skip clips that already exist in inbox")
    parser.add_argument("--sequential", action="store_true", help="Generate clips one by one instead of in parallel")
    parser.add_argument("--bake", action="store_true", help="Automatically bake master show + companion MP4s after clips succeed")
    parser.add_argument("--drop-sec", type=float, default=None, help="Optional drop timestamp (seconds) when --bake is set")
    parser.add_argument("--total-sec", type=float, default=None, help="Optional total show duration (seconds) when --bake is set")
    parser.add_argument("--timeout", type=float, default=600.0, help="Per-clip poll timeout in seconds")
    parser.add_argument("--dry-run", action="store_true", help="Print clip plan and exit without API calls")
    args = parser.parse_args(argv)

    sid = re.sub(r"[^a-zA-Z0-9_-]", "", str(args.show or ""))
    armory_root = Path(args.root) if args.root else DEFAULT_ARMORY_ROOT
    inbox_dir = Path(args.inbox) if args.inbox else (armory_root / "shows" / "inbox" / sid)
    only_roles = {x.strip().lower() for x in args.only.split(",") if x.strip()} if args.only else None

    val_err, _, _, clean_roles, clean_eng = validate_clip_request(
        preset=args.preset,
        resolution=args.resolution,
        only_roles=only_roles,
        engine=args.engine,
    )
    if val_err:
        print(json.dumps({"ok": False, "error": val_err}, indent=2), flush=True)
        return 2

    if args.dry_run:
        eff_eng = clean_eng
        if eff_eng == "auto":
            eff_eng = "veo31" if resolve_vertex_sa_path(args.vertex_sa or None) is not None else "omni"
        eff_model = args.model or (
            VERTEX_VEO_MODEL if eff_eng == "veo31"
            else VERTEX_VEO_FAST_MODEL if eff_eng == "veo31_fast"
            else DEFAULT_MODEL
        )
        plans = build_clip_plan(sid, preset=args.preset)
        if clean_roles is not None:
            plans = [p for p in plans if p.role in clean_roles]
        print(json.dumps({
            "showId": sid,
            "rootDir": str(armory_root),
            "inboxPath": str(inbox_dir),
            "engine": eff_eng,
            "model": eff_model,
            "resolution": args.resolution,
            "bake": bool(args.bake),
            "plans": [
                {
                    "role": p.role,
                    "filename": p.filename,
                    "durationSec": p.duration_sec,
                    "extendSec": p.extend_sec,
                    "prompt": p.prompt,
                }
                for p in plans
            ],
        }, indent=2))
        return 0

    print_lock = threading.Lock()

    def _on_prog(ev: dict[str, Any]) -> None:
        with print_lock:
            print(
                f"[{ev.get('elapsedSec', 0):5.1f}s] {ev.get('role', '?'):9s} | "
                f"{ev.get('stage', '?'):10s} | {ev.get('detail', '')}",
                flush=True,
            )

    res = generate_show_clips(
        sid,
        inbox_dir,
        secrets_path=args.secrets or None,
        engine=clean_eng,
        vertex_sa_path=args.vertex_sa or None,
        vertex_project=args.vertex_project,
        vertex_location=args.vertex_location,
        preset=args.preset,
        model=args.model,
        resolution=args.resolution,
        only_roles=clean_roles,
        overwrite=not args.skip_existing,
        max_workers=1 if args.sequential else 4,
        timeout_sec=args.timeout,
        progress_cb=_on_prog,
    )

    if res.get("ok") and args.bake:
        ff, _ = resolve_ffmpeg_bins()
        try:
            try:
                import show_director as sd  # type: ignore[import-not-found]
            except Exception:
                from server.armory_cam import show_director as sd
            director = sd.ShowDirector(root_dir=armory_root, ffmpeg_bin=ff, allow_network=False)
            bake_res = director.bake_show_from_inbox(
                sid,
                preset=args.preset,
                drop_sec=args.drop_sec,
                total_sec=args.total_sec,
            )
            bake_summary = {k: v for k, v in bake_res.items() if k != "status"}
            res["bake"] = bake_summary
            if not bake_res.get("ok"):
                res["ok"] = False
                res["bakeError"] = str(bake_res.get("error") or "Bake failed")
                res["error"] = res.get("error") or res["bakeError"]
        except Exception as exc:
            res["ok"] = False
            res["bakeError"] = sanitize_secret_text(str(exc))
            res["error"] = res.get("error") or res["bakeError"]

    print(json.dumps(res, indent=2), flush=True)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
