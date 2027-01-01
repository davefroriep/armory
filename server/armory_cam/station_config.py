"""Externalized station geometry, camera roles, and bar tare configuration (`stations.json`).

Reads `S:\\ArmoryCam\\stations.json` (or `ARMORY_STATIONS_PATH` / `<ARMORY_CAM_ROOT>/stations.json`)
with thread-safe mtime caching and complete safe fallback defaults so missing, partial,
or unreadable config files never regress live basement Armory Fit behavior while allowing
RackClip deployments to supply custom gym station configs or run Zero-ROI.
"""

from __future__ import annotations

import copy
import json
import math
import os
from pathlib import Path
import re
import threading
from typing import Any

STATIONS_SCHEMA_ID = "armory.stations.v1"
STATIONS_SCHEMA_VERSION = 1
DEFAULT_CAM_ROOT = Path(r"S:\ArmoryCam")
DEFAULT_STATIONS_FILENAME = "stations.json"

DEFAULT_STATION_ROIS: dict[str, tuple[float, float, float, float]] = {
    "rack_barbell": (0.14, 0.25, 0.36, 0.82),
    "smith_bar": (0.68, 0.16, 0.94, 0.86),
    "cable_stack": (0.87, 0.30, 0.99, 0.80),
    "marcy_cable_stack": (0.70, 0.22, 0.81, 0.65),
    "marcy_cable_stack_leg": (0.01, 0.16, 0.14, 0.85),
    "chest_fly_cam": (0.14, 0.14, 0.34, 0.48),
    "leg_machine": (0.55, 0.52, 0.85, 0.90),
    "db_rack": (0.69, 0.61, 0.90, 0.69),
    "db_floor": (0.48, 0.54, 0.70, 0.69),
}

DEFAULT_STATION_FALLBACK_ROIS: dict[str, tuple[float, float, float, float]] = {
    "rack_barbell": (0.50, 0.25, 0.72, 0.82),
    "smith_bar": (0.02, 0.20, 0.28, 0.86),
    "chest_fly_cam": (0.62, 0.52, 0.73, 0.92),
    "cable_stack": (0.46, 0.12, 0.62, 0.48),
}

DEFAULT_BAR_TARE_WEIGHTS_LB: dict[str, float] = {
    "bb": 45.0,
    "rack_barbell": 45.0,
    "smith": 50.0,
    "smith_bar": 50.0,
    "ez_bar": 20.0,
    "trap_bar": 45.0,
    "db": 0.0,
    "cable": 0.0,
    "machine": 0.0,
    "bw": 0.0,
}

DEFAULT_STATION_CONFIG: dict[str, Any] = {
    "schema": STATIONS_SCHEMA_ID,
    "version": STATIONS_SCHEMA_VERSION,
    "defaultCamera": "Rack Cam",
    "fallbackCameras": ["Rack Cam", "Smith Cam"],
    "cameras": {
        "rack": {
            "name": "Rack Cam",
            "slug": "rack_cam",
            "aliases": ["rack", "rack cam"],
            "defaultStation": "rack_barbell",
            "cableStation": "cable_stack",
        },
        "smith": {
            "name": "Smith Cam",
            "slug": "smith_cam",
            "aliases": ["smith", "smith cam"],
            "defaultStation": "smith_bar",
            "cableStation": "marcy_cable_stack",
            "dbStation": "db_floor",
        },
        "fly": {
            "name": "Fly Machine Cam",
            "slug": "fly_machine_cam",
            "aliases": ["fly", "fly machine", "fly machine cam", "chest fly", "pec deck"],
            "defaultStation": "chest_fly_cam",
        },
        "leg": {
            "name": "Leg Machine Cam",
            "slug": "leg_machine_cam",
            "aliases": ["leg", "leg machine", "leg machine cam"],
            "defaultStation": "leg_machine",
            "cableStation": "marcy_cable_stack_leg",
        },
    },
    "stationRois": {k: list(v) for k, v in DEFAULT_STATION_ROIS.items()},
    "stationFallbackRois": {k: list(v) for k, v in DEFAULT_STATION_FALLBACK_ROIS.items()},
    "barTareWeightsLb": dict(DEFAULT_BAR_TARE_WEIGHTS_LB),
}

_CACHE_LOCK = threading.Lock()
_CACHE: dict[str, tuple[int, int, dict[str, Any]]] = {}


def resolve_stations_path(path: str | Path | None = None) -> Path:
    """Resolve explicit stations.json path, env override, or default `S:\\ArmoryCam\\stations.json`."""
    if path is not None and str(path).strip():
        return Path(path)
    env_p = os.environ.get("ARMORY_STATIONS_PATH", "").strip()
    if env_p:
        return Path(env_p)
    env_root = os.environ.get("ARMORY_CAM_ROOT", "").strip()
    if env_root:
        return Path(env_root) / DEFAULT_STATIONS_FILENAME
    return DEFAULT_CAM_ROOT / DEFAULT_STATIONS_FILENAME


def _valid_roi_tuple(raw: Any) -> tuple[float, float, float, float] | None:
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        return None
    if any(isinstance(v, bool) for v in raw):
        return None
    try:
        x0, y0, x1, y1 = (float(raw[0]), float(raw[1]), float(raw[2]), float(raw[3]))
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in (x0, y0, x1, y1)):
        return None
    if not (0.0 <= x0 < x1 <= 1.0 and 0.0 <= y0 < y1 <= 1.0):
        return None
    return (x0, y0, x1, y1)


def _merge_with_defaults(raw: dict[str, Any] | None) -> dict[str, Any]:
    cfg = copy.deepcopy(DEFAULT_STATION_CONFIG)
    if not isinstance(raw, dict):
        return cfg

    if isinstance(raw.get("schema"), str) and raw["schema"].strip():
        cfg["schema"] = raw["schema"].strip()
    if not isinstance(raw.get("version"), bool) and isinstance(raw.get("version"), int) and raw["version"] >= 1:
        cfg["version"] = raw["version"]
    if isinstance(raw.get("defaultCamera"), str) and raw["defaultCamera"].strip():
        cfg["defaultCamera"] = raw["defaultCamera"].strip()
    if isinstance(raw.get("fallbackCameras"), list):
        fbs = [str(c).strip() for c in raw["fallbackCameras"] if str(c).strip()]
        if fbs:
            cfg["fallbackCameras"] = fbs

    if isinstance(raw.get("cameras"), dict):
        for role_k, cam_doc in raw["cameras"].items():
            rk = str(role_k).strip().lower()
            if not rk or not isinstance(cam_doc, dict):
                continue
            base = dict(cfg["cameras"].get(rk) or {})
            if isinstance(cam_doc.get("name"), str) and cam_doc["name"].strip():
                base["name"] = cam_doc["name"].strip()
            if isinstance(cam_doc.get("slug"), str) and cam_doc["slug"].strip():
                base["slug"] = cam_doc["slug"].strip()
            if isinstance(cam_doc.get("aliases"), list):
                al = [str(a).strip().lower() for a in cam_doc["aliases"] if str(a).strip()]
                if al:
                    base["aliases"] = al
            for st_key in ("defaultStation", "cableStation", "dbStation"):
                if st_key in cam_doc and (cam_doc[st_key] is None or str(cam_doc[st_key]).strip()):
                    base[st_key] = None if cam_doc[st_key] is None else str(cam_doc[st_key]).strip()
            if base.get("name"):
                cfg["cameras"][rk] = base

    if isinstance(raw.get("stationRois"), dict):
        for st_k, coords in raw["stationRois"].items():
            roi = _valid_roi_tuple(coords)
            if roi is not None and str(st_k).strip():
                cfg["stationRois"][str(st_k).strip()] = list(roi)

    if isinstance(raw.get("stationFallbackRois"), dict):
        for st_k, coords in raw["stationFallbackRois"].items():
            roi = _valid_roi_tuple(coords)
            if roi is not None and str(st_k).strip():
                cfg["stationFallbackRois"][str(st_k).strip()] = list(roi)

    if isinstance(raw.get("barTareWeightsLb"), dict):
        for eq_k, val in raw["barTareWeightsLb"].items():
            key = str(eq_k).strip().lower()
            if not key or isinstance(val, bool):
                continue
            try:
                fval = float(val)
                if math.isfinite(fval) and fval >= 0.0:
                    cfg["barTareWeightsLb"][key] = fval
            except (TypeError, ValueError):
                continue

    return cfg


def load_station_config(
    path: str | Path | None = None,
    *,
    force_reload: bool = False,
) -> dict[str, Any]:
    """Load merged station config with mtime caching and safe defaults on missing/bad JSON."""
    target = resolve_stations_path(path)
    cache_key = str(target)
    try:
        st = target.stat()
        mtime_ns = int(st.st_mtime_ns)
        size = int(st.st_size)
    except OSError:
        mtime_ns = -1
        size = -1

    with _CACHE_LOCK:
        cached = _CACHE.get(cache_key)
        if not force_reload and cached is not None and cached[0] == mtime_ns and cached[1] == size:
            return copy.deepcopy(cached[2])

    raw: dict[str, Any] | None = None
    if mtime_ns >= 0:
        try:
            loaded = json.loads(target.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                raw = loaded
        except Exception:
            raw = None

    merged = _merge_with_defaults(raw)
    with _CACHE_LOCK:
        _CACHE[cache_key] = (mtime_ns, size, merged)
    return copy.deepcopy(merged)


def reload_station_config(path: str | Path | None = None) -> dict[str, Any]:
    """Force-reload `stations.json` from disk and refresh the cache."""
    return load_station_config(path, force_reload=True)


def clear_station_config_cache() -> None:
    """Clear in-memory `stations.json` cache (useful in tests)."""
    with _CACHE_LOCK:
        _CACHE.clear()


def get_station_rois(path: str | Path | None = None) -> dict[str, tuple[float, float, float, float]]:
    cfg = load_station_config(path)
    out: dict[str, tuple[float, float, float, float]] = {}
    for k, v in (cfg.get("stationRois") or {}).items():
        roi = _valid_roi_tuple(v)
        if roi is not None:
            out[str(k)] = roi
    return out


def get_station_fallback_rois(path: str | Path | None = None) -> dict[str, tuple[float, float, float, float]]:
    cfg = load_station_config(path)
    out: dict[str, tuple[float, float, float, float]] = {}
    for k, v in (cfg.get("stationFallbackRois") or {}).items():
        roi = _valid_roi_tuple(v)
        if roi is not None:
            out[str(k)] = roi
    return out


def get_default_camera(path: str | Path | None = None) -> str:
    cfg = load_station_config(path)
    return str(cfg.get("defaultCamera") or "Rack Cam")


def get_fallback_cameras(path: str | Path | None = None) -> list[str]:
    cfg = load_station_config(path)
    cams = [str(c).strip() for c in (cfg.get("fallbackCameras") or []) if str(c).strip()]
    return cams or [get_default_camera(path)]


def get_camera_name(role_key: str, path: str | Path | None = None) -> str:
    """Resolve canonical display name for a camera role (`'rack' | 'smith' | 'fly' | 'leg'`)."""
    rk = (role_key or "").strip().lower()
    cfg = load_station_config(path)
    cam = (cfg.get("cameras") or {}).get(rk)
    if isinstance(cam, dict) and cam.get("name"):
        return str(cam["name"])
    return get_default_camera(path)


def get_camera_aliases(path: str | Path | None = None) -> dict[str, str]:
    """Return lowercase alias -> canonical camera name map."""
    cfg = load_station_config(path)
    out: dict[str, str] = {}
    for rk, cam in (cfg.get("cameras") or {}).items():
        if not isinstance(cam, dict) or not cam.get("name"):
            continue
        name = str(cam["name"])
        out[rk.lower()] = name
        out[name.lower()] = name
        for al in cam.get("aliases") or []:
            s = str(al).strip().lower()
            if s:
                out[s] = name
    return out


def get_bar_tare_lb(
    equip_or_station: str | None,
    *,
    default: float = 0.0,
    path: str | Path | None = None,
) -> float:
    """Return configured unloaded bar tare weight (lb) for an equipment type or station."""
    key = (equip_or_station or "").strip().lower()
    if not key:
        return float(default)
    cfg = load_station_config(path)
    tares = cfg.get("barTareWeightsLb") or {}
    if key in tares:
        return float(tares[key])
    if "smith" in key:
        return float(tares.get("smith", 50.0))
    if key in ("barbell", "olympic", "bb") or "barbell" in key:
        return float(tares.get("bb", 45.0))
    return float(default)


def _match_camera_role(
    camera: str,
    cfg: dict[str, Any],
    *,
    allow_short_substring: bool = False,
) -> tuple[str | None, dict[str, Any] | None]:
    cam = (camera or "").strip().lower()
    if not cam or "smith wide" in cam:
        return None, None
    cams = cfg.get("cameras") or {}
    # Exact name/slug/alias match first
    for rk, doc in cams.items():
        if not isinstance(doc, dict):
            continue
        cname = str(doc.get("name") or "").strip().lower()
        cslug = str(doc.get("slug") or "").strip().lower()
        aliases = [str(a).strip().lower() for a in (doc.get("aliases") or [])]
        if cam == cname or cam == cslug or cam in aliases:
            return str(rk), doc
    # Substring match on full camera name or multi-word aliases (e.g. "fly machine", "leg machine")
    for rk, doc in cams.items():
        if not isinstance(doc, dict):
            continue
        cname = str(doc.get("name") or "").strip().lower()
        if cname and cname in cam:
            return str(rk), doc
        for al in doc.get("aliases") or []:
            tok = str(al).strip().lower()
            if tok and (" " in tok or "_" in tok) and tok in cam:
                return str(rk), doc
    if allow_short_substring:
        for rk, doc in cams.items():
            if not isinstance(doc, dict):
                continue
            for tok in (str(rk).lower(), *(str(a).strip().lower() for a in (doc.get("aliases") or []))):
                if tok and len(tok) >= 3 and tok in cam:
                    return str(rk), doc
    return None, None


def resolve_default_camera_for_exercise(
    ex_id: str = "",
    ex_name: str = "",
    *,
    path: str | Path | None = None,
) -> str:
    """Resolve canonical camera for an exercise using configured basement camera names."""
    ex_low = f"{ex_id} {ex_name}".lower()
    if any(k in ex_low for k in ("rear-delt", "rear delt", "reverse-pec", "reverse pec")):
        return get_camera_name("rack", path)
    if "chest-fly" in ex_low or "fly machine" in ex_low or (
        ("pec-deck" in ex_low or "pec deck" in ex_low or re.search(r"\bfly\b", ex_low))
        and "cable" not in ex_low
        and "dumbbell" not in ex_low
        and "machine" in ex_low
    ):
        return get_camera_name("fly", path)
    if any(
        k in ex_low
        for k in (
            "c-mwvgpumaysu",
            "leg-machine",
            "leg machine",
            "leg-extension",
            "leg extension",
            "leg-curl",
            "leg curl",
        )
    ):
        return get_camera_name("leg", path)
    if any(
        k in ex_low
        for k in (
            "pull-up",
            "pull up",
            "pullup",
            "chin-up",
            "chin up",
            "chinup",
            "standing-calf-raise",
            "standing calf",
            "smith",
        )
    ):
        return get_camera_name("smith", path)
    return get_camera_name("rack", path)


def resolve_station_for_camera(
    camera: str = "",
    ex_id: str = "",
    ex_name: str = "",
    equip: str = "",
    *,
    mode: str = "analytics",
    path: str | Path | None = None,
) -> str | None:
    """Map `(camera, exercise, equip)` to a configured station key (None for phone/free cams).

    Modes preserve exact legacy semantics across subsystems:
    - ``"analytics"``: matches `clip_analytics.map_station_for_clip`
    - ``"smart"``: matches `ArmoryCamService._map_smart_station`
    - ``"audit"``: matches `nightly_clip_audit._station_for_clip`
    """
    cfg = load_station_config(path)
    cam_low = (camera or "").strip().lower()
    ex_low = f"{ex_id} {ex_name}".strip().lower()
    eq_low = (equip or "").strip().lower()
    role, cam_doc = _match_camera_role(cam_low, cfg, allow_short_substring=(mode == "analytics"))
    rack_doc = (cfg.get("cameras") or {}).get("rack") or {}

    if mode == "analytics":
        if not cam_low or "phone" in cam_low or "pixel" in cam_low:
            return None
        if role == "fly" or "chest-fly" in ex_low or "chest fly" in ex_low:
            return str(((cfg.get("cameras") or {}).get("fly") or {}).get("defaultStation") or "chest_fly_cam")
        if role == "leg":
            return str((cam_doc or {}).get("defaultStation") or "leg_machine")
        if role == "smith":
            if any(k in ex_low for k in ("pull-up", "pull up", "pullup", "chin-up", "chin up", "chinup")):
                return None
            if any(k in ex_low for k in ("dumbbell", "db ")):
                return None
            if any(k in ex_low for k in ("cable", "pulldown", "pull-down", "pushdown", "face-pull")):
                return str((cam_doc or {}).get("cableStation") or "marcy_cable_stack")
            return str((cam_doc or {}).get("defaultStation") or "smith_bar")
        if role == "rack":
            if any(k in ex_low for k in ("cable", "pulldown", "pull-down", "pushdown", "face-pull", "crunch")):
                return str((cam_doc or {}).get("cableStation") or "cable_stack")
            if any(
                k in ex_low
                for k in (
                    "dumbbell",
                    "db ",
                    "rear-delt",
                    "rear delt",
                    "lateral-raise",
                    "lateral raise",
                    "curl",
                    "pull-up",
                    "pull up",
                )
            ):
                return None
            return str((cam_doc or {}).get("defaultStation") or "rack_barbell")
        return None

    if mode == "smart":
        if eq_low == "db" or "dumbbell" in ex_low:
            if role == "smith":
                return str((cam_doc or {}).get("dbStation") or "db_floor")
            return None
        if eq_low == "cable" or any(w in ex_low for w in ("pulldown", "pushdown", "cable", "face pull", "lat pull")):
            if role == "smith":
                return str((cam_doc or {}).get("cableStation") or "marcy_cable_stack")
            if role == "leg":
                return str((cam_doc or {}).get("cableStation") or "marcy_cable_stack_leg")
            if role == "rack" or not cam_low:
                return str(rack_doc.get("cableStation") or "cable_stack")
        if role == "fly":
            return str((cam_doc or {}).get("defaultStation") or "chest_fly_cam")
        if role == "leg":
            return str((cam_doc or {}).get("defaultStation") or "leg_machine")
        if role == "smith":
            return str((cam_doc or {}).get("defaultStation") or "smith_bar")
        if role == "rack":
            return str((cam_doc or {}).get("defaultStation") or "rack_barbell")
        return None

    if mode == "audit":
        if role == "fly":
            return str((cam_doc or {}).get("defaultStation") or "chest_fly_cam")
        if role == "leg":
            return str((cam_doc or {}).get("defaultStation") or "leg_machine")
        if any(k in ex_low for k in ("pulldown", "pushdown", "cable", "face-pull", "crunch")):
            if role == "smith":
                return str((cam_doc or {}).get("cableStation") or "marcy_cable_stack")
            if role == "leg":
                return str((cam_doc or {}).get("cableStation") or "marcy_cable_stack_leg")
            if role == "rack" or not cam_low:
                return str(rack_doc.get("cableStation") or "cable_stack")
        if "smith" in ex_low or "calf-raise" in ex_low or "bulgarian" in ex_low:
            if role == "smith":
                return str((cam_doc or {}).get("defaultStation") or "smith_bar")
        if any(k in ex_low for k in ("deadlift", "squat", "bench-press", "row", "overhead-press")):
            if role == "smith":
                return str((cam_doc or {}).get("defaultStation") or "smith_bar")
            if role == "rack":
                return str((cam_doc or {}).get("defaultStation") or "rack_barbell")
        return None

    raise ValueError(f"Unknown station resolution mode: {mode}")
